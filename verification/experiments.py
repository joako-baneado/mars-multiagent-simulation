"""Generate reproducible 400-unit P13 diagnostics and summaries of full tournaments."""

import argparse
import contextlib
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import random
from statistics import mean, stdev
import subprocess
import time

from verification.experiment_observer import ExperimentSimulation, SCENARIOS, TARGETS, VARIANTS
from verification.integrity import ROOT, verify_templates
from verification.latency_scenarios import SOURCE_FILES, environment
from verification.tournament import CLASSES, _evaluate


CALIBRATION_SEEDS = {11, 22, 33, 44}
P13_SOURCES = (*SOURCE_FILES, "verification/experiment_observer.py", "verification/experiments.py")


def write_json(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def fingerprints():
    return {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in P13_SOURCES}


def run_case(seed, rotation, ticks, variant, scenario, target="EquipoA"):
    started = time.perf_counter()
    random.seed(seed)
    with contextlib.redirect_stdout(io.StringIO()):
        sim = ExperimentSimulation(variant, scenario, target)
    match = _evaluate(sim, seed, rotation, ticks, True)
    match.update(variant=variant, scenario=scenario, target_faction=target, observations=sim.observations(),
                 elapsed_seconds=time.perf_counter() - started)
    return match


def table(path, rows):
    if not rows:
        return
    with path.open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def faction_rows(cases):
    for case in cases:
        for team in sorted(case["por_nombre"].values(), key=lambda item: item["faccion"]):
            letter = team["letra"]
            obs = case.get("observations", {})
            action = obs.get("action_metrics_by_letter", {}).get(letter)
            energy = obs.get("acl_energy_by_letter_and_ontology", {}).get(letter)
            coverage = team["coverage"]
            yield {
                "seed": case["seed"], "rotation": case["rotacion"],
                "scenario": case.get("scenario", "normal"), "variant": case.get("variant", "base"),
                "status": case["status"], "ticks": case["ticks"], "ice_left": case["hielo_restante"],
                "faction": team["faccion"], "name": team["nombre"], "letter": letter,
                "final_position": team["posicion"], "observed_position": team["posicion_provisional"],
                "resources": team["recursos"], "energy": team["bateria"], "ratio": team["ratio"],
                "live_rovers": case["live_rovers_by_letter"][letter],
                "ice_extracted": action.get("ice_extracted", 0) if action is not None else None,
                "acl_energy": sum(energy.values()) if energy is not None else None,
                "rover_distance": action.get("rover_movement_cells", 0) if action is not None else None,
                "ice_overlap_steps": action.get("hielo_concurrent_extra_steps", 0) if action is not None else None,
                "salvage_overlap_steps": action.get("restos_concurrent_extra_steps", 0) if action is not None else None,
                "rescues": action.get("rescues_completed", 0) if action is not None else None,
                "coverage": coverage.get("total_fraction"),
                "explorer_only_cells": coverage.get("exclusive_explorer_cells"),
                "policy_latest_adopted": team["policy_adoption"].get("adopted_latest"),
            }


DELTA_METRICS = ("ratio", "resources", "energy", "ice_extracted", "acl_energy",
                 "rover_distance", "ice_overlap_steps", "salvage_overlap_steps", "rescues")


def comparisons(cases, rows, target="EquipoA"):
    worlds = {(case["seed"], case["rotacion"], case["scenario"], case["variant"]): case for case in cases}
    selected = {(row["seed"], row["rotation"], row["scenario"], row["variant"]): row
                for row in rows if row["faction"] == target}
    for key, row in sorted(selected.items()):
        if row["variant"] == "base":
            continue
        base_key = (*key[:3], "base")
        reference = selected[base_key]
        if worlds[key]["initial_world_sha256"] != worlds[base_key]["initial_world_sha256"]:
            raise ValueError("An ablation must start from the same world as its reference")
        both_final = row["status"] == reference["status"] == "complete"
        if not both_final and row["ticks"] != reference["ticks"]:
            continue  # A terminal state and a different cutoff are not a fixed-horizon pair.
        yield {name: row[name] for name in ("seed", "rotation", "scenario", "variant", "ticks")} | {
            "endpoint": "both_final" if both_final else "fixed_horizon_diagnostic",
            **{f"delta_{metric}": row[metric] - reference[metric] for metric in DELTA_METRICS},
        }


def aggregate_pairs(pairs):
    groups = {}
    for pair in pairs:
        key = (pair["scenario"], pair["variant"], pair["endpoint"])
        groups.setdefault(key, []).append(pair)
    for (scenario, variant, endpoint), group in sorted(groups.items()):
        for metric in DELTA_METRICS:
            values = [pair[f"delta_{metric}"] for pair in group]
            yield {"scenario": scenario, "variant": variant, "endpoint": endpoint,
                   "metric": metric, "pairs": len(values), "mean": mean(values),
                   "stdev": stdev(values) if len(values) > 1 else None,
                   "minimum": min(values), "maximum": max(values)}


def figures(output, cases, pairs):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(8, 4.4), layout="constrained")
    ax.set(xlabel="Tick", ylabel="Hielo restante (u.)")
    for case in cases:
        obs = case.get("observations", {})
        series = [{"tick": 0, "ice": case["hielo_inicial"]}, *obs.get("ice_curve", ()),
                  {"tick": case["ticks"], "ice": case["hielo_restante"]}]
        ax.plot([p["tick"] for p in series], [p["ice"] for p in series],
                label=f"{case['seed']}/{case['rotacion']} {case.get('scenario', 'normal')}/{case.get('variant', 'base')}")
    if len(cases) <= 16:
        ax.legend(fontsize=7, ncol=2)
    fig.savefig(output / "hielo.png", dpi=160)
    plt.close(fig)

    if pairs:
        fig, ax = plt.subplots(figsize=(8, 4.4), layout="constrained")
        keys = list(dict.fromkeys((p["scenario"], p["variant"], p["endpoint"]) for p in pairs))
        for i, (scenario, variant, endpoint) in enumerate(keys):
            values = [p["delta_ratio"] for p in pairs if (p["scenario"], p["variant"], p["endpoint"])
                      == (scenario, variant, endpoint)]
            marker = "o" if endpoint == "both_final" else "x"
            ax.scatter(values, [i] * len(values), marker=marker)
        ax.set_yticks(range(len(keys)), [f"{s} / {v} / {e}" for s, v, e in keys])
        ax.axvline(0, color="#444444", linewidth=1)
        ax.set_xlabel("Diferencia de Ratio (variante − control)")
        fig.savefig(output / "ablaciones_ratio.png", dpi=160)
        plt.close(fig)


def generate(output, cases, paired, plot, target="EquipoA"):
    rows = list(faction_rows(cases))
    pairs = list(comparisons(cases, rows, target)) if paired else []
    table(output / "facciones.csv", rows)
    table(output / "pares.csv", pairs)
    table(output / "resumen_pares.csv", list(aggregate_pairs(pairs)))
    if paired and plot:
        figures(output, cases, pairs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=int, nargs="+", default=[100, 117])
    parser.add_argument("--rotations", type=int, nargs="+", choices=range(4), default=[0])
    parser.add_argument("--ticks", type=int, default=400)
    parser.add_argument("--scenarios", nargs="+", choices=SCENARIOS, default=list(SCENARIOS))
    parser.add_argument("--target", choices=TARGETS, default="EquipoA")
    parser.add_argument("--calibration", action="store_true", help="Require reserved calibration seeds")
    parser.add_argument("--variants", nargs="+", choices=VARIANTS)
    parser.add_argument("--from-tournament", type=Path, help="Generate tables from existing benchmark_torneo --full JSON")
    parser.add_argument("--from-experiment", type=Path, help="Regenerate tables and figures from an experiment JSON")
    parser.add_argument("--no-figures", action="store_true", help="Use the simulation-only environment")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    allowed = ("base", "sin_cnp", "sin_gobernanza",
               "sin_filtros" if args.target == "EquipoA" else "sin_cooldown")
    if args.calibration:
        allowed = ("base", "riesgo_menor", "riesgo_mayor") if args.target == "EquipoD" else ()
        valid_seeds = set(args.seeds) <= CALIBRATION_SEEDS
    else:
        valid_seeds = not (set(args.seeds) & CALIBRATION_SEEDS)
    args.variants = args.variants or list(allowed)
    if (args.ticks < 1 or not valid_seeds or not args.variants or args.variants[0] != "base"
            or not set(args.variants) <= set(allowed)
            or any(len(values) != len(set(values))
                   for values in (args.seeds, args.rotations, args.scenarios, args.variants))):
        parser.error("Use unique parameters, a positive limit, and compatible seeds and variants beginning with base")
    if args.from_experiment and args.from_tournament:
        parser.error("Choose one source")
    args.output.mkdir(parents=True, exist_ok=True)
    if args.from_tournament:
        tournament = json.loads(args.from_tournament.read_text(encoding="utf-8"))
        generate(args.output, [match for block in tournament["blocks"] for match in block["matches"]], False, False)
        return
    if args.from_experiment:
        evidence = json.loads(args.from_experiment.read_text(encoding="utf-8"))
        generate(args.output, [json.loads((args.from_experiment.parent / name).read_text(encoding="utf-8"))
                               for name in evidence["cases"]], True, not args.no_figures,
                 evidence.get("target_faction", "EquipoA"))
        return
    if not verify_templates()["ok"]:
        raise RuntimeError("Official templates differ from pinned references")
    sources = fingerprints()
    env = environment()
    env.pop("host_load")
    evidence = {
        "schema": "experiments-p13-v1", "official_external_tournament": False,
        "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "source_sha256": sources, "faction_a_parameters": CLASSES[0]().params,
        "calibration_run": args.calibration,
        "calibration_seeds": sorted(CALIBRATION_SEEDS), "seeds": args.seeds,
        "rotations": args.rotations, "max_ticks": args.ticks, "scenarios": args.scenarios,
        "variants": args.variants, "environment": env, "python_hash_seed": os.getenv("PYTHONHASHSEED"),
        "target_faction": args.target, "cases": [], "experiment_complete": False,
    }
    report_path = args.output / "experimentos.json"
    write_json(report_path, evidence)
    cases = []
    for scenario in args.scenarios:
        for seed in args.seeds:
            for rotation in args.rotations:
                for variant in args.variants:
                    match = run_case(seed, rotation, args.ticks, variant, scenario, args.target)
                    if fingerprints() != sources or not verify_templates()["ok"]:
                        raise RuntimeError("Sources changed during evaluation")
                    filename = f"{scenario}_{seed}_{rotation}_{variant}.json"
                    write_json(args.output / filename, match)
                    cases.append(match)
                    evidence["cases"].append(filename)
                    write_json(report_path, evidence)
                    print(f"{filename}  {match['status']}  hielo={match['hielo_restante']}", flush=True)
    generate(args.output, cases, True, not args.no_figures, args.target)
    evidence["experiment_complete"] = True
    write_json(report_path, evidence)


if __name__ == "__main__":
    main()
