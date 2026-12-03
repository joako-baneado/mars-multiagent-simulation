"""Independent coverage accounting with hand-computable vision footprints."""

import unittest

from tests.fixtures import make_perception, make_unit
from verification.coverage import CoverageObserver


class CoverageTests(unittest.TestCase):
    def test_clipped_vision_counts_all_roles_and_exclusive_exploration(self):
        observer = CoverageObserver((30, 30))
        observer.observe(make_unit(pos=(0, 0)), 10)
        first = observer.result("A", 10)
        self.assertEqual(first["total_cells"], 36)  # 6x6 at a corner.
        observer.observe(make_unit("A_expl_5", tipo="dron_explorador", pos=(0, 0)), 11)
        result = observer.result("A", 11)
        self.assertEqual(result["total_cells"], 100)
        self.assertEqual(result["exclusive_explorer_cells"], 64)
        self.assertEqual(result["first_discoveries_by_role"]["dron_explorador"], 64)
        observer.observe(make_unit("A_rec_5", tipo="dron_recarga", pos=(0, 0)), 12)
        result = observer.result("A", 12)
        self.assertEqual(result["exclusive_explorer_cells"], 36)  # Explorer's 10x10 minus 8x8.
        self.assertEqual(result["cells_by_role"]["dron_recarga"], 64)
        self.assertEqual(sum(result["first_discoveries_by_role"].values()), 100)

    def test_revisit_adds_redundancy_refreshes_age_and_preserves_unique_count(self):
        observer = CoverageObserver((30, 30))
        unit = make_unit(pos=(0, 0))
        observer.observe(unit, 10)
        aged = observer.result("A", 50)
        self.assertEqual(aged["fresh_cells_30_ticks"], 0)
        self.assertEqual(aged["mean_age_ticks"], 40)
        observer.observe(unit, 50)
        result = observer.result("A", 50)
        self.assertEqual(result["total_cells"], 36)
        self.assertEqual(result["observation_cell_visits"], 72)
        self.assertEqual(result["redundancy_fraction"], .5)
        self.assertEqual(result["mean_age_ticks"], 0)
        self.assertEqual(result["fresh_cells_30_ticks"], 36)

    def test_exclusive_explorer_coverage_is_independent_of_decision_order(self):
        units = [make_unit(pos=(0, 0)),
                 make_unit("A_expl_5", tipo="dron_explorador", pos=(0, 0))]
        results = []
        for order in (units, units[::-1]):
            observer = CoverageObserver((30, 30))
            for unit in order:
                observer.observe(unit, 100)
            results.append(observer.result("A", 100))
        for key in ("total_cells", "exclusive_explorer_cells", "cells_by_role"):
            self.assertEqual(results[0][key], results[1][key])

    def test_curve_samples_are_bounded_and_same_tick_is_replaced(self):
        observer = CoverageObserver((30, 30), sample_interval=2, max_samples=3)
        for tick in range(20):
            observer.observe(make_unit(pos=(0, 0)), tick)
            observer.sample(tick)
            observer.sample(tick)
        result = observer.result("A", 19)
        self.assertEqual([p["tick"] for p in result["curve"]], [14, 16, 18])
        self.assertEqual(len(observer.teams["A"]["last"]), 36)

    def test_wrapper_preserves_actions_and_does_not_supply_observer_state(self):
        class Team:
            def decidir_unidad(self, unit, perception, api):
                self.seen = (unit, perception, api)
                return ("mover", 1, 0)
        team = Team()
        observer = CoverageObserver()
        observer.wrap(team)
        unit, perception, api = make_unit(), make_perception(), object()
        self.assertEqual(team.decidir_unidad(unit, perception, api), ("mover", 1, 0))
        self.assertEqual(team.seen, (unit, perception, api))
        self.assertNotIn("coverage", team.__dict__)

    def test_factions_remain_separate_and_dead_units_add_no_coverage(self):
        observer = CoverageObserver()
        observer.observe(make_unit(estado="muerto"), 10)
        self.assertEqual(observer.result("A", 10)["total_cells"], 0)

        observer.observe(make_unit("B_rover_5", pos=(0, 0)), 10)
        self.assertEqual(observer.result("B", 10)["total_cells"], 36)
        self.assertEqual(observer.result("A", 10)["total_cells"], 0)

    def test_both_benchmarks_export_observed_curves(self):
        from benchmark_torneo import ejecutar_partida_4way
        from benchmark_equipoP import ejecutar_simulacion
        tournament = ejecutar_partida_4way(seed=100, max_ticks=4)
        self.assertEqual(len(tournament["por_nombre"]), 4)
        for faction in tournament["por_nombre"].values():
            coverage = faction["coverage"]
            self.assertGreater(coverage["total_cells"], 0)
            self.assertEqual(coverage["curve"][-1]["tick"], 4)
            self.assertGreater(coverage["cells_by_role"]["dron_explorador"], 0)
        reference = ejecutar_simulacion(seed=100, max_ticks=4)
        self.assertEqual(reference["cobertura_por_tick"][4], reference["coverage"]["total_cells"])

    def test_bulk_updates_match_naive_dates_and_attribution(self):
        observer = CoverageObserver((20, 20))
        last, roles = {}, {r: {} for r in observer.RADII}
        first = {r: 0 for r in roles}
        sightings = 0
        sequence = [(8, 8, "rover", 5), (8, 8, "rover", 5),
                    (9, 8, "dron_explorador", 6), (7, 8, "rover", 3),
                    (8, 8, "dron_recarga", 2), (8, 8, "rover", 10)]
        for x, y, role, tick in sequence:
            unit = make_unit(pos=(x, y), tipo=role)
            radius = observer.RADII[role]
            for cx in range(max(0, x-radius), min(20, x+radius+1)):
                for cy in range(max(0, y-radius), min(20, y+radius+1)):
                    cell = cx, cy
                    if cell not in last:
                        first[role] += 1
                    last[cell] = max(last.get(cell, tick), tick)
                    roles[role][cell] = max(roles[role].get(cell, tick), tick)
                    sightings += 1
            observer.observe(unit, tick)
            state = observer.teams["A"]
            self.assertEqual(state["last"], last)
            self.assertEqual(state["roles"], roles)
            self.assertEqual(state["new_by_role"], first)
            self.assertEqual(state["sightings"], sightings)
