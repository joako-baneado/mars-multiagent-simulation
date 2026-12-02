"""Load each standalone submission in a fresh isolated Python process."""

import ast
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from verification.integrity import ROOT, verify_templates


PROBE = r'''
import contextlib
import io
import json
from pathlib import Path
import random
import sys

root = Path.cwd().resolve()
sys.path.insert(0, str(root))
letter = sys.argv[1]
expected = {"simulador.py", "equipo_base.py", "equipo" + letter + ".py"}
assert {p.name for p in root.iterdir()} == expected, "Unexpected isolation files"
assert sys.dont_write_bytecode and sys.flags.isolated
random.seed(100)
with contextlib.redirect_stdout(io.StringIO()):
    from equipo_base import EquipoBase, Percepcion, UnidadVista
    from simulador import BASES_EQUIPO, SimuladorMarte, TICK_DT
    sim = SimuladorMarte()

team = sim.equipos[letter]
assert isinstance(team, EquipoBase) and type(team) is not EquipoBase
assert type(team).__name__ == "Equipo" + letter, "Silent loader fallback"
assert type(team).__module__ == "equipo" + letter
assert team.nombre == {
    "A": "LA AGENCIA", "B": "RAVAGERS", "C": "COLMENA", "D": "CUERVO",
}[letter]
assert Path(sys.modules[type(team).__module__].__file__).parent.resolve() == root
other_modules = {"equipo" + value for value in "ABCD" if value != letter}
assert not (other_modules & sys.modules.keys()), "Imported another faction"
assert not ({"tests", "verification", "benchmark_torneo", "benchmark_equipoP"}
            & sys.modules.keys()), "Imported evaluation code"

def valid_action(action):
    assert isinstance(action, tuple) and action
    kind = action[0]
    if kind == "mover":
        assert len(action) == 3 and all(type(v) is int and v in (-1, 0, 1)
                                        for v in action[1:])
    elif kind in {"extraer", "depositar", "solicitar_recarga",
                  "recargar_en_base", "esperar"}:
        assert len(action) == 1
    elif kind == "recargar_aliado":
        assert len(action) == 2 and isinstance(action[1], str)
    elif kind == "consumir_restos":
        assert len(action) == 3 and isinstance(action[1], str)
        assert action[2] == "propia" or (
            isinstance(action[2], tuple) and len(action[2]) == 2
            and action[2][0] == "transferir" and isinstance(action[2][1], str))
    else:
        raise AssertionError("Unsupported action: " + repr(action))

roles = set()
decisions = 0
original = team.decidir_unidad
def checked(view, perception, api):
    global decisions
    action = original(view, perception, api)
    valid_action(action)
    roles.add(view.tipo)
    decisions += 1
    return action

team.decidir_unidad = checked
for _ in range(12):
    sim.actualizar(TICK_DT)
assert sim.tick_count == 12
assert roles == {"rover", "dron_explorador", "dron_recarga"}
assert decisions > 0
assert {p.name for p in root.iterdir()} == expected
print(json.dumps({"letter": letter, "class": type(team).__name__,
                  "ticks": sim.tick_count, "decisions": decisions,
                  "roles": sorted(roles)}))
'''


def run_isolated(root, letter):
    """Ignore PYTHONPATH/user packages, disable pyc, and cap hung submissions."""
    env = dict(os.environ)
    env.update(SDL_VIDEODRIVER="dummy", PYGAME_HIDE_SUPPORT_PROMPT="1")
    return subprocess.run(
        [sys.executable, "-I", "-B", "-c", PROBE, letter],
        cwd=root, env=env, capture_output=True, text=True, timeout=30,
    )


class IsolatedIntegrationTests(unittest.TestCase):
    def copy_submission(self, root, letter):
        for name in ("simulador.py", "equipo_base.py", f"equipo{letter}.py"):
            shutil.copyfile(ROOT / name, root / name)

    def test_declared_team_imports_need_only_stdlib_and_base(self):
        allowed = sys.stdlib_module_names | {"equipo_base"}
        for letter in "ABCD":
            with self.subTest(letter=letter):
                path = ROOT / f"equipo{letter}.py"
                tree = ast.parse(path.read_text(encoding="utf-8"))
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        modules = [alias.name for alias in node.names]
                    elif isinstance(node, ast.ImportFrom):
                        self.assertEqual(node.level, 0, "Relative dependency")
                        modules = [node.module or ""]
                    else:
                        continue
                    for module in modules:
                        self.assertIn(module.split(".")[0], allowed)

    def test_all_four_teams_run_with_only_original_templates(self):
        self.assertTrue(verify_templates()["ok"])
        for letter in "ABCD":
            with self.subTest(letter=letter), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                self.copy_submission(root, letter)
                before = {path.name: path.read_bytes() for path in root.iterdir()}
                process = run_isolated(root, letter)
                self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
                result = json.loads(process.stdout)
                self.assertEqual(result["class"], f"Equipo{letter}")
                self.assertEqual(result["ticks"], 12)
                after = {path.name: path.read_bytes() for path in root.iterdir()}
                self.assertEqual(before, after, "Submission modified sandbox files")

    def test_unavailable_cross_team_import_is_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.copy_submission(root, "A")
            with (root / "equipoA.py").open("a", encoding="utf-8") as stream:
                stream.write("\nimport equipoB  # deliberate forbidden dependency\n")
            process = run_isolated(root, "A")
            self.assertNotEqual(process.returncode, 0, "Fallback must fail validation")
            self.assertIn("AssertionError", process.stderr)
