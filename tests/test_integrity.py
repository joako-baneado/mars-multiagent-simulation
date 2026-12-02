"""A pinned reference must reject edits made before a test starts."""

import tempfile
import unittest
from pathlib import Path

from verification.integrity import ROOT, hashes, verify_templates


class IntegrityTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for name in ("simulador.py", "equipo_base.py"):
            data = (ROOT / name).read_bytes().replace(b"\r\n", b"\n")
            (self.root / name).write_bytes(data)

    def test_repository_matches_pinned_originals(self):
        self.assertTrue(verify_templates()["ok"])

    def test_lf_and_crlf_match_but_raw_hashes_are_preserved(self):
        lf = (self.root / "equipo_base.py").read_bytes()
        crlf = lf.replace(b"\n", b"\r\n")
        (self.root / "equipo_base.py").write_bytes(crlf)
        self.assertTrue(verify_templates(self.root)["ok"])
        self.assertNotEqual(hashes(lf)["raw_sha256"], hashes(crlf)["raw_sha256"])
        self.assertEqual(hashes(lf)["lf_sha256"], hashes(crlf)["lf_sha256"])

    def test_preexisting_edit_fails(self):
        path = self.root / "simulador.py"
        path.write_bytes(path.read_bytes() + b"\n# preexisting alteration\n")
        self.assertFalse(verify_templates(self.root)["ok"])

    def test_missing_template_fails(self):
        (self.root / "equipo_base.py").unlink()
        self.assertFalse(verify_templates(self.root)["ok"])

    def test_supplied_originals_are_also_pinned(self):
        self.assertTrue(verify_templates(ROOT, self.root)["ok"])
        path = self.root / "equipo_base.py"
        path.write_bytes(path.read_bytes() + b"\n# changed reference\n")
        self.assertFalse(verify_templates(ROOT, self.root)["ok"])

    def test_missing_supplied_original_fails(self):
        (self.root / "simulador.py").unlink()
        self.assertFalse(verify_templates(ROOT, self.root)["ok"])
