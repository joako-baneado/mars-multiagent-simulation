"""Development-only energy scenarios; independent engine assertions live in test_energy.py.

No optimizer, tournament claims, or automatic changes to strategy weights. Emit
the decomposed decisions before choosing weights, then freeze them before tests.
"""

import json
import math
import os

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

from equipoA import EquipoA
from equipoB import EquipoB
from equipoC import EquipoC
from equipoD import EquipoD
from simulador import TormentaSim
from tests.fixtures import make_unit, make_world
from tests.test_roles import RoleWorld


CALIBRATION_SCENARIOS = (
    {"id": "dev-small-near", "battery": 100, "load": 0, "position": (4, 4),
     "target": (6, 5), "quantity": 1},
    {"id": "dev-rich-far", "battery": 100, "load": 0, "position": (4, 4),
     "target": (19, 17), "quantity": 5},
    {"id": "dev-partial-detour", "battery": 55, "load": 3, "position": (14, 12),
     "target": (24, 18), "quantity": 4},
    {"id": "dev-return-margin", "battery": 32, "load": 0, "position": (4, 4),
     "target": (12, 9), "quantity": 5},
    {"id": "dev-fuel-near", "battery": 58, "load": 0, "position": (4, 4),
     "target": (5, 5), "fuel": 20},
    {"id": "dev-donor-thin-margin", "battery": 29, "load": 0, "position": (4, 4),
     "target": (5, 5), "fuel": 20, "ally_battery": 20},
    {"id": "dev-storm-corridor", "battery": 100, "load": 0, "position": (6, 6),
     "target": (16, 6), "quantity": 5, "storm": (11, 6, 2)},
)


def evaluate_calibration():
    rows = []
    for cls in (EquipoA, EquipoB, EquipoC, EquipoD):
        for case in CALIBRATION_SCENARIOS:
            scenario = RoleWorld(cls, "A", "rover", case["battery"])
            scenario.unit.pos = case["position"]
            scenario.unit.carga = case["load"]
            scenario.sim.tick_count = 100
            if "storm" in case:
                x, y, radius = case["storm"]
                scenario.sim.tormentas = [TormentaSim("dev", "aleatorio", x, y, radio=radius)]
            if "ally_battery" in case:
                ally = make_world(make_unit("A_rover_7", pos=case["target"],
                    bateria=case["ally_battery"], estado="esperando_recarga")).unidades[0]
                scenario.sim.unidades.append(ally)
                scenario.sim.unidades_por_id[ally.id] = ally
            perception = scenario.sim._construir_percepcion(scenario.unit)
            memory = scenario.memory
            update = getattr(scenario.team, "_actualizar_percepcion_y_olvido", None) or scenario.team._actualizar_percepcion
            update(scenario.view(), perception, memory)
            memory.saldo_auxilio = scenario.unit.bateria
            task = ({"tipo": "restos", "id": "dev-fuel", "pos": case["target"], "combustible": case["fuel"]}
                    if "fuel" in case else
                    {"tipo": "hielo", "objetivos": ((case["target"], case["quantity"]),)})
            value = scenario.team._evaluar_tarea_energia(scenario.view(), perception, memory, task)
            rows.append({"strategy": cls.__name__, "scenario": case["id"], "split": "calibration",
                         **{key: (None if isinstance(v, float) and not math.isfinite(v) else v)
                            for key, v in value.items()}})
    return rows


if __name__ == "__main__":
    print(json.dumps(evaluate_calibration(), indent=2, allow_nan=False))
