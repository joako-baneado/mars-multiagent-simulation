"""Strict aggregate timing and observationally legal geometry caches."""

import unittest
from unittest.mock import patch
import contextlib
import io
import json
from pathlib import Path
import tempfile
import gc

from simulador import RestosSim, TormentaSim
from tests.fixtures import InstrumentedAPI, make_perception, make_unit, make_world
from tests.test_energy import observe
from tests.test_roles import RoleWorld, TEAMS
from verification.coverage import CoverageObserver
from verification.latency import LatencyObserver, StageObserver, distribution


class TimedTeam:
    def __init__(self, inner=1., fail=False):
        self.latencias_turno_ms = {}
        self.inner, self.fail = inner, fail

    def decidir_unidad(self, unit, perception, api):
        self.seen = unit, perception, api
        self.latencias_turno_ms[perception.tick] = self.latencias_turno_ms.get(perception.tick, 0.) + self.inner
        if self.fail:
            raise RuntimeError("controlled failure")
        return ("mover", 1, 0)


def clock(*values):
    sequence = iter(values)
    return lambda: next(sequence)


class LatencyTests(unittest.TestCase):
    def test_maximum_and_exact_threshold_cannot_be_hidden_by_p99(self):
        stats = distribution([1.] * 100 + [50.])
        self.assertEqual(stats["p99_ms"], 1.)
        self.assertEqual(stats["max_ms"], 50.)
        self.assertEqual(stats["at_or_above_limit"], 1)
        self.assertFalse(stats["strictly_below_limit"])
        self.assertFalse(distribution([40.])["strictly_below_limit"])
        self.assertFalse(distribution([])["strictly_below_limit"])
        self.assertFalse(distribution([float("nan")])["strictly_below_limit"])

    def test_budget_applies_to_sum_of_all_calls_by_team_and_tick(self):
        team = TimedTeam(inner=10)
        observer = LatencyObserver(clock=clock(0, 25_000_000, 25_000_000, 50_000_000))
        observer.wrap(team, "A")
        perception = make_perception(tick=2)
        team.decidir_unidad(make_unit(), perception, object())
        team.decidir_unidad(make_unit("A_expl_0", tipo="dron_explorador"), perception, object())
        result = observer.result("A", 2)
        self.assertEqual(result["outer_team_tick"]["max_ms"], 50)
        self.assertEqual(result["inner_team_tick"]["max_ms"], 20)
        self.assertEqual(result["calls"], 2)
        self.assertEqual(result["slowest_ticks"][0]["roles"], {"rover": 1, "dron_explorador": 1})
        self.assertFalse(result["passed"])

    def test_warmup_is_reported_but_remains_in_hard_verdict(self):
        team = TimedTeam()
        observer = LatencyObserver(warmup_ticks=1, clock=clock(0, 41_000_000, 41_000_000, 42_000_000))
        observer.wrap(team, "A")
        for tick in (1, 2):
            team.decidir_unidad(make_unit(), make_perception(tick=tick, fase_final=tick == 2), None)
        result = observer.result("A", 2)
        self.assertTrue(result["groups"]["steady"]["outer"]["strictly_below_limit"])
        self.assertEqual(result["groups"]["final_phase"]["outer"]["samples"], 1)
        self.assertFalse(result["passed"])

    def test_wrapper_preserves_inputs_actions_and_separates_teams(self):
        observer = LatencyObserver(clock=clock(0, 1_000_000, 1_000_000, 3_000_000))
        teams = [TimedTeam(), TimedTeam()]
        unit, perception, api = make_unit(), make_perception(tick=1), object()
        for letter, team in zip("AB", teams):
            observer.wrap(team, letter)
            self.assertEqual(team.decidir_unidad(unit, perception, api), ("mover", 1, 0))
            self.assertEqual(team.seen, (unit, perception, api))
        self.assertEqual(observer.result("A", 1)["outer_team_tick"]["max_ms"], 1)
        self.assertEqual(observer.result("B", 1)["outer_team_tick"]["max_ms"], 2)
        self.assertTrue(observer.result("A", 1)["passed"])
        self.assertFalse(observer.result("C", 1)["passed"])

    def test_exception_is_counted_and_propagated(self):
        team = TimedTeam(fail=True)
        observer = LatencyObserver(clock=clock(0, 1_000_000))
        observer.wrap(team, "A")
        with self.assertRaises(RuntimeError):
            team.decidir_unidad(make_unit(), make_perception(tick=1), None)
        self.assertEqual(observer.result("A", 1)["failures"], 1)
        self.assertFalse(observer.result("A", 1)["passed"])

    def test_cached_known_geometry_matches_original_engine_every_cell(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = RoleWorld(cls, "A", "rover")
                s.unit.pos = (10, 10)
                s.sim.tormentas = [TormentaSim(str(i), "aleatorio", x, y, radio=r)
                    for i, (x, y, r) in enumerate(((12, 9, 2), (14.5, 11.5, 3), (8, 8.5, 1.5)))]
                observe(s)
                known = s.team._tormentas_energia(s.memory, 100)
                for x in range(60):
                    for y in range(45):
                        self.assertEqual(s.team._dentro_tormenta((x, y), known), s.sim._en_tormenta((x, y)))
                self.assertLessEqual(len(known.celdas), 60 * 45)
                other = s.team._obtener_memoria(make_unit("A_rover_7"))
                self.assertIsNot(s.team._tormentas_energia(other, 100), known)
                self.assertEqual(len(s.team._tormentas_energia(other, 100)), 0)

    def test_new_paid_observation_invalidates_geometry_and_route_same_tick(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = RoleWorld(cls, "A", "rover")
                s.unit.pos = (10, 10)
                s.sim.tormentas = [TormentaSim("known", "aleatorio", 12, 10, radio=2)]
                observe(s)
                s.team._ruta_energia(s.unit.pos, (18, 10), s.memory, 101)
                before = s.team._tormentas_energia(s.memory, 101)
                self.assertFalse(s.team._dentro_tormenta((15, 10), before))
                # Parsed observation fixture; transport charging is covered by API regressions.
                s.team._recibir_tormentas_frescas(s.memory, [[12, 10, 0, 0, 5, 101]], 101)
                self.assertFalse(s.memory.rutas_energia)
                after = s.team._tormentas_energia(s.memory, 101)
                self.assertIsNot(before, after)
                self.assertTrue(s.team._dentro_tormenta((15, 10), after))

    def test_empty_repeated_frames_do_not_replan_but_new_geometry_does(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = RoleWorld(cls, "A", "rover")
                observe(s)
                plan = s.team._ruta_energia(s.unit.pos, (18, 10), s.memory, 100)
                for _ in range(8):
                    s.team._recibir_tormentas_frescas(s.memory, [], 100)
                self.assertIs(s.team._ruta_energia(s.unit.pos, (18, 10), s.memory, 100), plan)

    def test_clear_shortest_route_uses_no_astar_even_when_box_intersects_storm(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = RoleWorld(cls, "A", "rover")
                observe(s)
                s.memory.observaciones_tormentas = [(0, 10, 0, 0, 1, 100)]
                s.team._proyectar_tormentas(s.memory, 100)
                plan = s.team._ruta_energia((0, 0), (10, 10), s.memory, 100)
                self.assertEqual((plan["movimiento"], plan["pasos_expuestos"], plan["expansiones"]), (10, 0, 0))
                self.assertEqual(plan["ruta"][-1], (10, 10))

    def test_dense_planning_visits_every_candidate_within_four_rover_decisions(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = RoleWorld(cls, "A", "rover")
                s.unit.pos = (8, 5)
                s.sim.hielo = {(9, 5): 1, (10, 6): 5, (11, 6): 3}
                for i in range(40, 60):
                    peer = make_world(make_unit(f"A_rover_{i}", pos=(6, 3))).unidades[0]
                    s.sim.unidades.append(peer)
                    s.sim.unidades_por_id[peer.id] = peer
                seen, actions = set(), []
                original = s.team._evaluar_tarea_energia
                def record(unit, perception, memory, task, confidence=1.):
                    seen.update(p for p, _ in task.get("objetivos", ()))
                    return original(unit, perception, memory, task, confidence)
                with patch.object(s.team, "_evaluar_tarea_energia", side_effect=record):
                    for tick in (100, 102, 104, 106):
                        perception = observe(s, tick)
                        s.team._preparar_reservas(s.view(), perception, InstrumentedAPI(s.sim, s.uid), s.memory)
                        actions.append(s.team._decision_rover_energia(s.view(), perception, s.memory))
                self.assertEqual(seen, set(s.sim.hielo))
                self.assertTrue(all(action[0] == "mover" for action in actions))

    def test_dense_schedule_never_defers_immediate_extraction(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = RoleWorld(cls, "A", "rover")
                s.unit.pos = (8, 5)
                s.sim.hielo = {s.unit.pos: 2}
                perception = observe(s)
                s.memory.competidores_reserva = [(f"A_rover_{i}", (6, 3)) for i in range(40, 60)]
                self.assertEqual(s.team._decision_rover_energia(s.view(), perception, s.memory), ("extraer",))

    def test_neighbor_summary_preserves_ties_and_is_rebuilt_after_consumption(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = RoleWorld(cls, "A", "rover")
                allies = [dict(id=uid, tipo="rover", pos=pos, bateria=100, estado="activo") for uid, pos in
                          (("A_rover_9", s.unit.pos), ("A_rover_1", (12, 12)), ("A_rover_2", (12, 12)))]
                perception = make_perception(aliados_visible=allies)
                s.team._resumir_vecinos(s.view(), perception, s.memory, actualizar_agendas=True)
                expected = sorted(allies, key=lambda a: (max(abs(a["pos"][i] - s.unit.pos[i]) for i in (0, 1)), a["id"]))
                self.assertEqual(s.memory.contactos_reserva, [a["id"] for a in expected[:2]])
                api = InstrumentedAPI(s.sim, s.uid)
                s.team._preparar_reservas(s.view(), perception, api, s.memory)
                self.assertIsNone(s.memory._vecinos_para_reservas)
                perception.aliados_visible = [dict(id="A_rover_0", tipo="rover", pos=s.unit.pos, bateria=100, estado="activo")]
                s.team._preparar_reservas(s.view(), perception, api, s.memory)
                self.assertEqual(s.memory.contactos_reserva, ["A_rover_0"])

    def test_nominal_pruning_avoids_impossible_plans_but_keeps_self_refueling(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = RoleWorld(cls, "A", "rover", 31)
                s.unit.pos = (24, 0)
                perception = observe(s)
                with patch.object(s.team, "_ruta_energia", side_effect=AssertionError("impossible trip was planned")):
                    result = s.team._evaluar_tarea_energia(s.view(), perception, s.memory,
                        {"tipo": "hielo", "objetivos": (((50, 40), 5),)})
                    self.assertFalse(result["viable"])
                result = s.team._evaluar_tarea_energia(s.view(), perception, s.memory,
                    {"tipo": "restos", "pos": (24, 1), "id": "fuel", "combustible": 20})
                self.assertTrue(result["viable"])
                self.assertEqual(result["modo"], "propia")

    def test_stage_diagnostics_preserve_actions_and_declare_inclusive_cost(self):
        plain, instrumented = RoleWorld(TEAMS[0], "A", "rover"), RoleWorld(TEAMS[0], "A", "rover")
        observer = StageObserver()
        observer.wrap(instrumented.team, "A")
        self.assertEqual(plain.step(100), instrumented.step(100))
        result = observer.result()
        self.assertTrue(result["diagnostic_only"])
        self.assertTrue(result["inclusive_do_not_sum_nested_stages"])
        self.assertTrue(any(row["stage"] == "_actualizar_percepcion_y_olvido" for row in result["rows"]))

    def test_gc_observation_is_read_only_and_attributes_pause_to_current_call(self):
        class CollectingTeam(TimedTeam):
            def decidir_unidad(self, unit, perception, api):
                gc.collect(0)
                return super().decidir_unidad(unit, perception, api)
        before = list(gc.callbacks)
        enabled, thresholds = gc.isenabled(), gc.get_threshold()
        team = CollectingTeam()
        observer = LatencyObserver(clock=clock(0, 1_000_000))
        observer.wrap(team, "A")
        observer.start_gc_observation()
        try:
            team.decidir_unidad(make_unit(), make_perception(tick=1), None)
        finally:
            observer.stop_gc_observation()
        self.assertEqual(gc.callbacks, before)
        self.assertEqual((gc.isenabled(), gc.get_threshold()), (enabled, thresholds))
        self.assertTrue(any(e["call"] and e["call"]["uid"] == "A_rover_5" for e in observer.gc_events))

    def test_refresh_reuses_own_beliefs_without_sharing_storm_occupancy(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = RoleWorld(cls, "A", "rover")
                s.sim.hielo = {s.unit.pos: 3}
                observe(s)
                original = s.memory.hielo[s.unit.pos]
                s.sim.hielo[s.unit.pos] = 1
                observe(s, 102)
                self.assertIs(s.memory.hielo[s.unit.pos], original)
                self.assertEqual((original.cantidad, original.tick_obs), (1, 102))
                s.sim.restos["fuel"] = RestosSim("fuel", s.unit.pos, "Z", "rover", 20)
                observe(s, 104)
                previous_rest = s.memory.restos["fuel"]
                s.sim.restos["fuel"].combustible = 10
                observe(s, 106)
                self.assertIs(s.memory.restos["fuel"], previous_rest)
                self.assertEqual(previous_rest.combustible, 10)
                self.assertEqual(s.memory.restos_vistos, {"fuel"})
                board = s.team._tablero_energia()
                self.assertIsInstance(board, tuple)
                self.assertIsInstance(board[0], tuple)
                self.assertEqual(board[20][20], (20, 20))
                other = s.team._obtener_memoria(make_unit("A_rover_7"))
                s.memory.observaciones_tormentas = [(12, 10, 0, 0, 2, 102)]
                other.observaciones_tormentas = [(12, 10, 0, 0, 2, 102)]
                s.team._proyectar_tormentas(s.memory, 102)
                s.team._proyectar_tormentas(other, 102)
                one = s.team._tormentas_energia(s.memory, 102)
                two = s.team._tormentas_energia(other, 102)
                self.assertIsInstance(one.celdas, bytes)
                self.assertFalse(gc.is_tracked(one.celdas))
                self.assertEqual(len(one.celdas), 60 * 45)
                self.assertEqual(one.celdas, two.celdas)
                self.assertIsNot(one.celdas, two.celdas)

    def test_evaluation_removes_wrappers_and_gc_callbacks_after_run(self):
        from verification.populations import Simulador400
        from verification.tournament import _evaluate
        before = list(gc.callbacks)
        with contextlib.redirect_stdout(io.StringIO()):
            sim = Simulador400()
        stages = StageObserver()
        _evaluate(sim, 100, 0, 1, True, stage_observer=stages)
        self.assertEqual(gc.callbacks, before)
        self.assertTrue(all("decidir_unidad" not in team.__dict__ for team in sim.equipos.values()))
        self.assertTrue(all("_preparar_roles" not in team.__dict__ for team in sim.equipos.values()))

    def test_balance_snapshot_reuses_unchanged_view_and_copies_paid_balance(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                world = RoleWorld(cls, "A", "rover")
                unit, mem = make_unit(bateria=80), world.memory
                mem.saldo_auxilio = unit.bateria
                self.assertIs(world.team._vista_saldo_rol(unit, mem), unit)
                mem.saldo_auxilio = unit.bateria - 2
                paid = world.team._vista_saldo_rol(unit, mem)
                self.assertIsNot(paid, unit)
                self.assertEqual(paid.bateria, unit.bateria - 2)
                self.assertEqual(unit.bateria, 80)
                for key, value in vars(unit).items():
                    if key != "bateria":
                        self.assertEqual(getattr(paid, key), value)

    def test_bookkeeping_keeps_boundary_and_stable_eviction_order(self):
        from types import SimpleNamespace
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                team = cls()
                # Expire only strictly older entries, even if insertion dates differ.
                mem = SimpleNamespace(cooldowns={"old": 89, "boundary": 90, "new": 91})
                team._limitar_memoria(mem, "cooldowns", 10, None, 10, 100)
                self.assertEqual(mem.cooldowns, {"boundary": 90, "new": 91})
                mem.contratos_cerrados = {"a": {"tick": 90}, "b": {"tick": 90}, "c": {"tick": 91}}
                team._limitar_memoria(mem, "contratos_cerrados", 2, "tick", 10, 100)
                self.assertEqual(list(mem.contratos_cerrados), ["b", "c"])
                mem.reservas_cerradas = {"expired": (0, 99), "valid": (0, 100)}
                team._limitar_memoria(mem, "reservas_cerradas", 10, 1, 0, 100)
                self.assertEqual(mem.reservas_cerradas, {"valid": (0, 100)})

    def test_policy_wrapper_does_not_retain_world_after_removal(self):
        import weakref
        from verification.policy import PolicyObserver
        class World:
            pass
        class Team:
            def decidir_unidad(self, *args):
                pass
        team, world = Team(), World()
        reference = weakref.ref(world)
        enabled = gc.isenabled()
        gc.disable()  # Test-only: expose reference cycles without collecting them away.
        try:
            PolicyObserver().wrap(team, world)
            del team.decidir_unidad
            del world
            self.assertIsNone(reference())
        finally:
            if enabled:
                gc.enable()

    def test_truncated_final_fixture_cannot_pass_even_if_timers_pass(self):
        from verification import latency_scenarios
        with patch.object(LatencyObserver, "result", return_value={"passed": True}):
            result = latency_scenarios.run(100, 0, 1, metrics=False, final_fixture=True)
        self.assertEqual(result["simulation"]["status"], "incomplete")
        self.assertFalse(result["passed"])

    def test_fresh_process_preserves_cold_ticks_and_incomplete_verdict(self):
        from verification.latency_scenarios import isolated_run, source_fingerprints
        result = isolated_run(100, 0, 1, False, final_fixture=True)
        self.assertTrue(result["fresh_process"])
        self.assertEqual(result["source_sha256"], source_fingerprints())
        self.assertEqual(result["ticks"], 1)
        self.assertFalse(result["passed"])
        self.assertTrue(result["warmup_included_in_verdict"])
        for timing in result["timing"].values():
            self.assertEqual(timing["groups"]["warmup"]["outer"]["samples"], 1)
            self.assertGreater(timing["calls"], 0)

    def test_role_samples_are_unboxed_and_exact(self):
        from array import array
        observer = LatencyObserver(clock=clock(0, 1_000_000))
        team = TimedTeam(inner=.5)
        observer.wrap(team, "A")
        team.decidir_unidad(make_unit(), make_perception(tick=1), None)
        values = observer.roles[("A", "rover")]
        self.assertIsInstance(values["samples"], array)
        self.assertEqual(list(values["samples"]), [1.])
        self.assertEqual(observer.result("A", 1)["per_role_call"]["rover"]["inner"]["mean_ms"], .5)

    def test_partial_multi_run_checkpoint_cannot_claim_pass(self):
        from verification import latency_scenarios
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "timing.json"
            calls = []
            def fake_run(*args, **kwargs):
                if calls:
                    previous = json.loads(output.read_text())
                    self.assertFalse(previous["complete"])
                    self.assertFalse(previous["passed"])
                calls.append(args)
                return {"passed": True, "timing": {f"Equipo{c}": {"outer_team_tick": {"max_ms": 1}}
                                                    for c in "ABCD"}}
            argv = ["latency", "--seeds", "100", "117", "--rotations", "0", "1", "--ticks", "1",
                    "--metrics", "minimal", "--output", str(output)]
            with patch("sys.argv", argv), patch.object(latency_scenarios, "run", side_effect=fake_run), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(latency_scenarios.main(), 0)
            final = json.loads(output.read_text())
            self.assertEqual((final["runs_completed"], final["runs_expected"]), (2, 2))
            self.assertTrue(final["complete"] and final["passed"])

    def test_coverage_geometry_cache_is_bounded_and_preserves_latest_observation(self):
        observer = CoverageObserver((30, 30))
        for x in range(30):
            for y in range(10):
                observer.observe(make_unit(pos=(x, y)), 100)
        self.assertLessEqual(len(observer.footprints), 256)
        before = observer.result("A", 110)
        observer.observe(make_unit(pos=(0, 0)), 1)
        after = observer.result("A", 110)
        self.assertEqual(before["total_cells"], after["total_cells"])
        self.assertEqual(before["mean_age_ticks"], after["mean_age_ticks"])
        self.assertGreater(after["observation_cell_visits"], before["observation_cell_visits"])


if __name__ == "__main__":
    unittest.main()
