"""Reproduce controlled 50-member policy delivery and recovery with paid API calls.

Positions stay fixed: this isolates protocol behavior, not full motor performance.
For real movement, benchmark_torneo.ejecutar_partida_4way exports policy_adoption.
"""

import argparse
import json
from pathlib import Path

from tests.test_governance import TEAMS
from tests.test_policy_dissemination import PolicyWorld
from verification.policy import PolicyObserver


def scenario(cls, partition=False):
    world = PolicyWorld(cls)
    world.sim.equipos = {"A": world.team}
    observer = PolicyObserver()
    observer.wrap(world.team, world.sim)
    if partition:
        world.partition = lambda a, b: "A_rover_29" in (a, b)
    world.run(1, 90)
    # Freeze further elections to measure delivery of one fixed winning version.
    world.memory(world.members[0]).gobierno["proxima_eleccion"] = 10000
    world.run(91, 120)
    isolated = observer.result(world.sim, "A")
    world.partition = None
    world.run(121, 180)
    return {"strategy": cls.__name__, "fixed_positions": True, "partition_until": 120 if partition else None,
            "snapshot_120": isolated, "snapshot_180": observer.result(world.sim, "A")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = {"purpose": "Protocol evaluation; not tournament or 400-unit acceptance",
              "scenarios": [scenario(cls, partition) for cls in TEAMS for partition in (False, True)]}
    text = json.dumps(report, ensure_ascii=True, indent=2)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
