"""Academic 400-unit evaluation, complete rotation blocks and explicit incomplete runs."""

import contextlib
import hashlib
import io
import json
import platform
import random

from equipo_base import GRID_H, GRID_W
from equipoA import EquipoA
from equipoB import EquipoB
from equipoC import EquipoC
from equipoD import EquipoD
from simulador import BASES_EQUIPO
from verification.coverage import CoverageObserver
from verification.integrity import ROOT, verify_templates
from verification.lifecycle import LifecycleObserver
from verification.latency import LatencyObserver
from verification.policy import PolicyObserver
from verification.populations import (COMPOSITION_200, COMPOSITION_400,
    Simulador400, SimuladorEvaluacion200, validate_population)


CLASSES = (EquipoA, EquipoB, EquipoC, EquipoD)


def _instanciar_equipos_rotados(rotacion):
    if type(rotacion) is not int or not 0 <= rotacion < 4:
        raise ValueError("Rotation must be an integer from 0 to 3")
    teams = {}
    for index, letter in enumerate("ABCD"):
        team = CLASSES[(index + rotacion) % 4]()
        team.inicializar(letter, BASES_EQUIPO[letter], (GRID_W, GRID_H))
        teams[letter] = team
    return teams


def initial_world_signature(sim):
    data = {"ice": sorted((x, y, n) for (x, y), n in sim.hielo.items()),
            "units": [(u.id, u.tipo, u.pos, u.bateria) for u in sim.unidades],
            "storms": [vars(t) for t in sim.tormentas]}
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def _evaluate(sim, seed, rotacion, max_ticks, usar_400, progress=None, *, latency_observer=None, observe_metrics=True, stage_observer=None):
    latency_observer = latency_observer or LatencyObserver()
    composition = COMPOSITION_400 if usar_400 else COMPOSITION_200
    counts = validate_population(sim, composition)
    signature = initial_world_signature(sim)
    teams = _instanciar_equipos_rotados(rotacion)
    coverage, policies, lifecycle = CoverageObserver((GRID_W, GRID_H)), PolicyObserver(), LifecycleObserver()
    originales = [(team, "decidir_unidad" in team.__dict__, team.__dict__.get("decidir_unidad")) for team in teams.values()]
    try:
        for letter, team in teams.items():
            sim.equipos[letter] = team
            if stage_observer is not None:
                stage_observer.wrap(team, letter)
            if observe_metrics:
                coverage.wrap(team)
                policies.wrap(team, sim)
            lifecycle.wrap(team, letter)
            if latency_observer is not None:
                latency_observer.wrap(team, letter)
        latency_observer.start_gc_observation()
        while not sim.simulacion_terminada and sim.tick_count < max_ticks:
            lifecycle.advance(sim)
            coverage.sample(sim.tick_count)
            if progress and sim.tick_count % 250 == 0:
                progress({"seed": seed, "rotation": rotacion, "tick": sim.tick_count,
                          "ice_left": sum(sim.hielo.values()), "final_phase": sim.fase_final})
        latency_observer.stop_gc_observation()
        coverage.sample(sim.tick_count, force=True)
        state = lifecycle.result(sim)
        complete = state["complete"]
        ranking, by_name = sim.obtener_ranking(), {}
        for position, row in enumerate(ranking, 1):
            letter, team = row["letra"], sim.equipos[row["letra"]]
            identity = type(team).__name__
            row.update(faccion=identity, esquina=list(BASES_EQUIPO[letter]),
                       caracter="final_local" if complete else "provisional")
            by_name[team.nombre] = {
                "faccion": identity, "nombre": team.nombre, "letra": letter,
                "esquina": list(BASES_EQUIPO[letter]),
                "posicion": position if complete else None, "posicion_provisional": position,
                "ratio": row["ratio"], "recursos": row["recursos"], "bateria": row["bateria"],
                "activas": row["activas"], "muertas": row["muertas"], "total": row["total"],
                "profiling": team.obtener_resumen_profiling(),
                "coverage": coverage.result(letter, sim.tick_count) if observe_metrics else {"enabled": False},
                "policy_adoption": policies.result(sim, letter) if observe_metrics else {"enabled": False},
                "latency_detailed": latency_observer.result(letter, sim.tick_count) if latency_observer else None,
                "compartidos_vacios": not (team.hielo_conocido or team.restos_conocidos or team.solicitudes_recarga)}
        return {"schema": "academic-evaluation-v1", "seed": seed, "rotacion": rotacion,
                "population": len(sim.unidades), "composition_by_letter": counts,
                "evaluation_observers_enabled": observe_metrics,
                "purpose": "academic_local_400" if usar_400 else "template_compatibility_200",
                "official_external_tournament": False, "initial_world_sha256": signature,
                "source_sha256": {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
                    for name in ("simulador.py", "equipo_base.py", "equipoA.py", "equipoB.py", "equipoC.py", "equipoD.py",
                                 "benchmark_torneo.py", "verification/populations.py", "verification/lifecycle.py", "verification/tournament.py")},
                "max_ticks": max_ticks, "ticks": sim.tick_count, "fase_final": sim.fase_final,
                "hielo_inicial": sim.hielo_inicial, "hielo_restante": sum(sim.hielo.values()),
                "live_rovers_by_letter": {letter: sum(u.equipo == letter and u.tipo == "rover" and u.estado != "muerto"
                                                      for u in sim.unidades) for letter in "ABCD"},
                "status": "complete" if complete else "incomplete", "lifecycle": state,
                "ranking": ranking if complete else None,
                "ranking_provisional": None if complete else ranking, "por_nombre": by_name,
                "latency": {"threshold_ms": 40, "metric": "paired_inner_outer_team_tick_max_ms",
                    "all_four_observed_maxima_below_threshold": all(t["latency_detailed"]["passed"] for t in by_name.values()),
                    "certified": False, "note": "Single-run observation; strict multi-run verdict is produced by verification.latency_scenarios."}}
    finally:
        latency_observer.stop_gc_observation()
        for team, present, previous in originales:
            if present:
                team.decidir_unidad = previous
            else:
                team.__dict__.pop("decidir_unidad", None)
        if stage_observer is not None:
            stage_observer.close()


def ejecutar_partida_4way(seed, rotacion=0, max_ticks=1200, usar_400=True, *, progress=None):
    if type(max_ticks) is not int or max_ticks < 1:
        raise ValueError("Safety limit must be a positive integer")
    if type(seed) is not int or type(usar_400) is not bool:
        raise ValueError("Expected an integer seed and boolean population selector")
    if type(rotacion) is not int or not 0 <= rotacion < 4:
        raise ValueError("Rotation must be an integer from 0 to 3")
    before = verify_templates()
    if not before["ok"]:
        raise ValueError("Official templates differ from pinned reference")
    random.seed(seed)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            sim = Simulador400() if usar_400 else SimuladorEvaluacion200()
        return _evaluate(sim, seed, rotacion, max_ticks, usar_400, progress)
    finally:
        if not verify_templates()["ok"]:
            raise ValueError("Official templates changed during evaluation")


def summarize_block(matches):
    if len(matches) != 4 or {m["rotacion"] for m in matches} != set(range(4)):
        raise ValueError("A rotation block must contain each of the four rotations exactly once")
    if len({m["seed"] for m in matches}) != 1 or len({m["population"] for m in matches}) != 1:
        raise ValueError("A block must use one seed and one population")
    if len({m["initial_world_sha256"] for m in matches}) != 1:
        raise ValueError("Rotations must start from the same generated world")
    exposures = {}
    for match in matches:
        for team in match["por_nombre"].values():
            exposures.setdefault(team["faccion"], []).append(team["letra"])
    if len(exposures) != 4 or any(sorted(letters) != list("ABCD") for letters in exposures.values()):
        raise ValueError("Every faction must occupy every corner exactly once")
    complete = all(m["status"] == "complete" for m in matches)
    standings = None
    if complete:
        standings = {identity: {"wins": sum(t["posicion"] == 1 for m in matches for t in m["por_nombre"].values() if t["faccion"] == identity),
            "mean_position": sum(t["posicion"] for m in matches for t in m["por_nombre"].values() if t["faccion"] == identity) / 4}
            for identity in sorted(exposures)}
    return {"seed": matches[0]["seed"], "population": matches[0]["population"],
            "rotations": [0, 1, 2, 3], "exposure_by_faction": exposures,
            "status": "complete" if complete else "incomplete",
            "incomplete_matches": sum(m["status"] != "complete" for m in matches),
            "final_local_standings": standings, "matches": matches,
            "bias_note": "Each faction receives the D-letter hook once; native order and hook remain unchanged. This is a local benchmark, not the external official tournament."}


def run_blocks(seeds, max_ticks=1200, usar_400=True, *, progress=None, on_match=None):
    if not seeds or len(set(seeds)) != len(seeds) or any(type(s) is not int for s in seeds):
        raise ValueError("Use a nonempty list of distinct integer seeds")
    blocks = []
    for seed in seeds:
        matches = []
        for rotation in range(4):
            match = ejecutar_partida_4way(seed, rotation, max_ticks, usar_400, progress=progress)
            matches.append(match)
            if on_match:
                on_match(match)
        blocks.append(summarize_block(matches))
    return {"schema": "academic-blocks-v1", "execution": "sequential", "workers": 1,
            "python": platform.python_version(), "platform": platform.platform(),
            "purpose": "academic_local_400" if usar_400 else "template_compatibility_200",
            "official_external_tournament": False, "complete_blocks": sum(b["status"] == "complete" for b in blocks),
            "blocks": blocks, "templates_ok": verify_templates()["ok"]}
