"""Adoption denominators and transport costs remain evaluation-only."""

import unittest

from equipoA import EquipoA
from tests.test_governance import GovernanceWorld
from verification.policy import PolicyObserver


class PolicyObserverTests(unittest.TestCase):
    def test_real_transport_cost_and_live_denominator(self):
        world = GovernanceWorld(EquipoA)
        world.sim.equipos = {"A": world.team}
        observer = PolicyObserver()
        observer.wrap(world.team, world.sim)
        world.run(1, 90)
        report = observer.result(world.sim, "A")
        self.assertEqual(report["live"], 8)
        self.assertEqual(report["adopted_latest"], 8)
        transport = report["transport"]
        self.assertGreater(transport["dedicated_api_true"], 0)
        self.assertEqual(transport["dedicated_frame_energy"], transport["dedicated_api_true"])
        world.kill(world.members[0])
        report = observer.result(world.sim, "A")
        self.assertEqual(report["live"], 7)
        self.assertEqual(sum(row["live"] for row in report["by_role"].values()), 7)
        self.assertEqual(len(report["units"]), 7)

    def test_missing_memories_are_counted_as_unreached(self):
        world = GovernanceWorld(EquipoA)
        world.sim.equipos = {"A": world.team}
        report = PolicyObserver().result(world.sim, "A")
        self.assertEqual(report["live"], 8)
        self.assertEqual(report["adopted_latest"], 0)
        self.assertEqual(report["unreached_latest_fraction"], 1)
        self.assertEqual(report["versions"], {"none": 8})
        self.assertFalse(world.team._agentes)


if __name__ == "__main__":
    unittest.main()
