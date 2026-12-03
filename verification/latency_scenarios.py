"""Sequential, uncensored strict latency experiments with the original 400-unit engine."""

import argparse
import contextlib
import gc
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import random
import subprocess
import sys
import tempfile
import time

import pygame

from verification.integrity import ROOT, verify_templates
from verification.latency import LatencyObserver, StageObserver
from verification.populations import Simulador400
from verification.tournament import _evaluate


SOURCE_FILES = ("simulador.py", "equipo_base.py", "equipoA.py", "equipoB.py", "equipoC.py", "equipoD.py",
    "verification/latency.py", "verification/latency_scenarios.py", "verification/coverage.py",
    "verification/policy.py", "verification/tournament.py", "verification/populations.py", "verification/lifecycle.py")


def source_fingerprints():
    return {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in SOURCE_FILES}


IMPORTED_SOURCE = source_fingerprints()


def run(seed, rotation, ticks, metrics=True, warmup=20, profile_stages=False, thread_cpu=False,
        final_fixture=False, progress=None):
    if type(ticks) is not int or ticks < 1:
        raise ValueError("Use a positive tick limit")
    if not verify_templates()["ok"]:
        raise ValueError("Official template integrity failed")
    if source_fingerprints() != IMPORTED_SOURCE:
        raise RuntimeError("Source changed after import; restart the experiment")
    random.seed(seed)
    with contextlib.redirect_stdout(io.StringIO()):
        sim = Simulador400()
    if final_fixture:
        sim.hielo.clear()  # Explicit synthetic depletion fixture, never a tournament result.
        sim.hielo_inicial = 0
    observer = LatencyObserver(warmup_ticks=warmup, cpu_clock=time.thread_time_ns if thread_cpu else None)
    stages = StageObserver() if profile_stages else None
    started = time.perf_counter()
    report = _evaluate(sim, seed, rotation, ticks, True, progress=progress, latency_observer=observer,
                       observe_metrics=metrics, stage_observer=stages)
    timing = {team["faccion"]: team["latency_detailed"] for team in report["por_nombre"].values()}
    for team in report["por_nombre"].values():
        team.pop("latency_detailed")
    if not verify_templates()["ok"]:
        raise ValueError("Official templates changed")
    if source_fingerprints() != IMPORTED_SOURCE:
        raise RuntimeError("Source changed during the experiment; refusing timing evidence")
    return {"seed": seed, "rotation": rotation, "ticks": sim.tick_count,
            "source_sha256": IMPORTED_SOURCE, "synthetic_final_phase_fixture": final_fixture, "population": len(sim.unidades),
            "evaluation_observers_enabled": metrics, "elapsed_wall_seconds": time.perf_counter() - started,
            "warmup_included_in_verdict": True, "timing": timing,
            "stage_profile": stages.result() if stages else None,
            "passed": (not profile_stages and len(timing) == 4 and all(t["passed"] for t in timing.values())
                       and (not final_fixture or report["status"] == "complete")),
            "simulation": report}


def environment():
    return {"python": platform.python_version(), "pygame": pygame.version.ver,
            "platform": platform.platform(), "processor": platform.processor(),
            "processor_identifier": os.environ.get("PROCESSOR_IDENTIFIER", ""),
            "logical_cpus": os.cpu_count(), "gc_enabled": gc.isenabled(),
            "optional_modules_loaded": {name: name in sys.modules for name in ("numpy", "pkg_resources", "setuptools")},
            "gc_threshold": gc.get_threshold(), "workers": 1,
            "parallel_evaluations": False, "priority_or_affinity_modified": False,
            "clock": vars(time.get_clock_info("perf_counter")),
            "host_load": "No other experiment or test launched by this command; desktop/OS load is not controlled."}


def isolated_run(seed, rotation, ticks, metrics, *, profile_stages=False, thread_cpu=False,
                 final_fixture=False, progress=None):
    """Fresh sequential process; retain all cold decisions and default GC policy."""
    with tempfile.TemporaryDirectory(prefix="mars-latency-") as directory:
        output = Path(directory) / "case.json"
        command = [sys.executable, "-m", "verification.latency_scenarios", "--seeds", str(seed),
                   "--rotations", str(rotation), "--ticks", str(ticks), "--metrics",
                   "full" if metrics else "minimal", "--output", str(output)]
        for enabled, flag in ((profile_stages, "--profile-stages"), (thread_cpu, "--thread-cpu"),
                              (final_fixture, "--final-fixture")):
            if enabled:
                command.append(flag)
        completed = subprocess.run(command, cwd=ROOT, check=False)
        if completed.returncode not in (0, 1) or not output.exists():
            raise RuntimeError("Isolated case failed before producing evidence")
        payload = json.loads(output.read_text(encoding="utf-8"))
        if not payload["complete"] or payload["runs_completed"] != 1:
            raise RuntimeError("Isolated case produced an incomplete checkpoint")
        result = payload["results"][0]
        if payload["source_sha256"] != source_fingerprints():
            raise RuntimeError("Isolated process used different sources")
        result["environment"] = payload["environment"]
        result["fresh_process"] = True
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=int, nargs="+", default=[100, 117])
    parser.add_argument("--rotations", type=int, nargs="+", default=[0, 1])
    parser.add_argument("--ticks", type=int, default=600)
    parser.add_argument("--metrics", choices=("full", "minimal", "both"), default="both")
    parser.add_argument("--final-fixture", action="store_true", help="Agotamiento inicial sintetico para medir fase final con 400 unidades")
    parser.add_argument("--thread-cpu", action="store_true", help="Diagnostico opcional de CPU; no sustituye tiempo de pared")
    parser.add_argument("--profile-stages", action="store_true", help="Diagnostico inclusivo; nunca acredita el limite")
    parser.add_argument("--isolate-cases", action="store_true", help="Un proceso nuevo por caso, en serie, sin cambiar GC ni excluir calentamiento")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.ticks < 1 or len(args.seeds) != len(args.rotations) or any(r not in range(4) for r in args.rotations):
        parser.error("Use positive ticks, one rotation per seed and rotations 0..3")
    modes = (True, False) if args.metrics == "both" else (args.metrics == "full",)
    def progress(event):
        print(json.dumps({"progress": event}), flush=True)
    results = []
    expected = len(args.seeds) * len(modes)
    for seed, rotation in zip(args.seeds, args.rotations):
        for metrics in modes:
            runner = isolated_run if args.isolate_cases else run
            result = runner(seed, rotation, args.ticks, metrics, profile_stages=args.profile_stages, thread_cpu=args.thread_cpu,
                         final_fixture=args.final_fixture, progress=progress)
            if results and result.get("source_sha256") != results[0].get("source_sha256"):
                raise RuntimeError("Runs do not use the same candidate sources")
            results.append(result)
            print(json.dumps({"seed": seed, "rotation": rotation, "metrics": metrics, "passed": result["passed"],
                "max_outer_ms": {f: t["outer_team_tick"]["max_ms"] for f, t in result["timing"].items()}}), flush=True)
            payload = {"schema": "strict-latency-v1", "environment": environment(), "threshold_ms": 40.,
                "no_removed_agent_features": True, "fresh_process_per_case": args.isolate_cases, "results": results,
                "runs_expected": expected, "runs_completed": len(results), "complete": len(results) == expected,
                "passed": len(results) == expected and all(r["passed"] for r in results),
                "source_sha256": source_fingerprints()}
            args.output.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return 0 if all(r["passed"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
