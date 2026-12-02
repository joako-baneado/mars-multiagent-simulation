"""Observe pending audit defects; these diagnostics are NOT passing regressions.

    python -m verification.audit_scenarios

Exit 0 means the diagnostic ran, not that the rubric is satisfied. Each scenario
reports whether its specific historical symptom is still observable.
"""

import argparse
import json
import os
from pathlib import Path

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

from equipoA import EquipoA
from equipoB import EquipoB
from equipoC import EquipoC
from equipoD import EquipoD
from tests.fixtures import InstrumentedAPI, make_perception, make_unit, make_world
from verification.integrity import verify_templates


def rescue_without_recipient():
    observations = {}
    for cls, letter in ((EquipoA, "A"), (EquipoB, "B"), (EquipoC, "C"), (EquipoD, "D")):
        eq = cls()
        eq.inicializar(letter, (0, 0), (60, 45))
        unit = make_unit(f"{letter}_rover_5", bateria=20, estado="esperando_recarga")
        sim = make_world(unit)
        api = InstrumentedAPI(sim, unit.id)
        actions = [eq.decidir_unidad(unit, make_perception(tick), api)
                   for tick in (100, 140, 200)]
        requests = [a for a in api.attempts
                    if a.method == "enviar_a_recargador_cercano"]
        observations[letter] = {
            "attempts": len(requests), "actions": actions,
            "state": eq._agentes[unit.id].auxilio["estado"],
            "historical_symptom_observed": len(requests) == 1,
        }
    return observations


def accepted_remote_ice():
    # P02 correlates awards with successful proposals. Exercise a real auction;
    # an unsolicited ACCEPT is now correctly ignored, not proof of the old bug.
    from tests.contract_fixtures import ContractScenario

    scenario = ContractScenario(EquipoA, "A")
    scenario.start_auction()
    scenario.decide(100)
    scenario.decide_manager(101)
    action = scenario.decide(102)
    mem, target = scenario.memory, scenario.target
    return {
        "protocol": "CFP -> PROPOSE -> ACCEPT_PROPOSAL",
        "action": action, "target": mem.objetivo_hielo,
        "known_ice": list(mem.hielo),
        "historical_symptom_observed": action == ("esperar",) and target not in mem.hielo,
    }


def small_vein_tie():
    eq = EquipoA()
    eq.inicializar("A", (0, 0), (60, 45))
    units = [make_unit(f"A_rover_{index}", pos=(4, 4)) for index in (5, 6)]
    allies = [{"id": unit.id, "pos": unit.pos, "tipo": unit.tipo,
               "estado": unit.estado, "bateria": unit.bateria} for unit in units]
    sim = make_world(*units)
    actions = [eq.decidir_unidad(
        unit, make_perception(hielo_visible=[(6, 4, 1)], aliados_visible=allies),
        InstrumentedAPI(sim, unit.id),
    ) for unit in units]
    owners = [unit.id for unit in units if eq._agentes[unit.id].objetivo_hielo == (6, 4)]
    return {
        "actions": actions,
        "target_owners": owners,
        "historical_symptom_observed": len(owners) > 1,
    }


def stress_observations():
    """Preserve the original slow audit without certifying latency or a tournament.

    Reuse the existing benchmark fixture unchanged. This optional observation
    will be replaced by regulatory evaluation and profiling in P11/P12.
    """
    from collections import Counter
    import contextlib
    import io
    import random

    from benchmark_torneo import Simulador400, _instanciar_equipos_rotados
    from simulador import TICK_DT

    random.seed(100)
    with contextlib.redirect_stdout(io.StringIO()):
        sim = Simulador400()
    sim.equipos.update(_instanciar_equipos_rotados(0))
    snapshots = {}
    while not sim.simulacion_terminada and sim.tick_count < 1200:
        sim.actualizar(TICK_DT)
        if sim.tick_count not in (100, 300, 500):
            continue
        snapshot = {}
        for letter, team in sim.equipos.items():
            memories = team._agentes
            policies = Counter(
                str(getattr(memories.get(u.id), "politica_actual", "none"))
                for u in sim.unidades
                if u.equipo == letter and u.estado != "muerto"
            )
            votes = getattr(
                team, "historial_consenso", getattr(team, "historial_votaciones", []),
            )
            snapshot[letter] = {
                "live_policies": dict(policies),
                "votes": sum(t.get("estado") == "elegida" for t in votes),
                "failed_rounds": sum(t.get("estado") == "sin_quorum" for t in votes),
                "observed_authorities": sorted({
                    tuple(m.gobierno["autoridad"]["term"])
                    for uid, m in memories.items()
                    if sim.unidades_por_id[uid].estado != "muerto"
                    and m.gobierno.get("autoridad")
                }),
                "primary_status": sim.unidades_por_id[f"{letter}_rover_0"].estado,
            }
        snapshots[sim.tick_count] = snapshot
    return {
        "seed": 100, "ticks": sim.tick_count,
        "finished": sim.simulacion_terminada, "final_phase": sim.fase_final,
        "ice_left": sum(sim.hielo.values()), "snapshots": snapshots,
        "profiling_observed": {
            letter: team.obtener_resumen_profiling()
            for letter, team in sim.equipos.items()
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--stress400", action="store_true",
        help="Also observe governance and latency with the existing slow fixture",
    )
    args = parser.parse_args()
    before = verify_templates()
    if not before["ok"]:
        print(json.dumps(before, indent=2))
        return 1
    report = {
        "purpose": "Pending defect observations, not rubric acceptance",
        "P02_remote_contract": accepted_remote_ice(),
        "P03_rescue_retry": rescue_without_recipient(),
        "P04_small_vein_tie": small_vein_tie(),
        "templates_ok": verify_templates()["ok"],
    }
    if args.stress400:
        report["P09_P10_P12_stress_observations"] = stress_observations()
        report["templates_ok"] = verify_templates()["ok"]
    text = json.dumps(report, indent=2, ensure_ascii=True)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if report["templates_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
