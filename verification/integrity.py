"""Check source bytes against a fixed, independently verified template manifest."""

import argparse
import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MANIFEST = Path(__file__).with_name("official_templates.json")


def hashes(data):
    """Preserve raw evidence and tolerate only platform newline conversion."""
    return {
        "raw_sha256": hashlib.sha256(data).hexdigest(),
        "lf_sha256": hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest(),
    }


def verify_templates(root=ROOT, reference_dir=None):
    """Compare with pinned digests, optionally also checking supplied originals.

    Neither the files nor the manifest are regenerated. A previously modified
    file fails even if it remains unchanged throughout a simulation.
    """
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    report = {"ok": True, "provenance": manifest["provenance"], "files": {}}
    for name, expected in manifest["files"].items():
        path = Path(root) / name
        item = {"expected": expected, "ok": False}
        if not path.is_file():
            item["error"] = "Missing template"
        else:
            item["actual"] = hashes(path.read_bytes())
            item["ok"] = item["actual"]["lf_sha256"] == expected["lf_sha256"]
        if reference_dir is not None:
            reference = Path(reference_dir) / name
            if not reference.is_file():
                item["reference_error"] = "Missing supplied original"
                item["ok"] = False
            else:
                item["reference"] = hashes(reference.read_bytes())
                reference_ok = (
                    item["reference"]["lf_sha256"] == expected["lf_sha256"]
                )
                item["reference_ok"] = reference_ok
                item["ok"] = item["ok"] and reference_ok
        report["files"][name] = item
        report["ok"] = report["ok"] and item["ok"]
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--reference-dir", type=Path)
    args = parser.parse_args()
    report = verify_templates(args.root, args.reference_dir)
    print(json.dumps(report, indent=2, ensure_ascii=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
