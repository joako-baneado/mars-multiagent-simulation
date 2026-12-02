"""Population, lifecycle, provisional reporting and balanced rotation acceptance."""

import contextlib
import copy
import io
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

from equipo_base import EquipoBase
from simulador import DURACION_FASE_FINAL, RestosSim, SimuladorMarte, TICK_DT
from verification.lifecycle import LifecycleObserver
from verification.populations import (COMPOSITION_200, COMPOSITION_400,
    Simulador400, SimuladorEvaluacion200, validate_population)
from verification.tournament import (_evaluate, _instanciar_equipos_rotados,
    ejecutar_partida_4way, summarize_block)


def world(cls=Simulador400):
    random.seed(100)
    with contextlib.redirect_stdout(io.StringIO()):
        return cls()


class WaitTeam(EquipoBase):
    def decidir_unidad(self, *args):
        return ("esperar",)


class PopulationEvaluationTests(unittest.TestCase):
    def test_exact_population_initial_energy_cargo_and_role_cadence(self):
        for cls, composition, total in ((Simulador400, COMPOSITION_400, 400),
                                        (SimuladorEvaluacion200, COMPOSITION_200, 200)):
            sim = world(cls)
            self.assertEqual(len(sim.unidades), total)
            self.assertEqual(validate_population(sim, composition), {k: composition for k in "ABCD"})
            self.assertEqual(len(sim.unidades_por_id), total)
            self.assertTrue(all(u.carga == 0 for u in sim.unidades))

    def test_population_validation_rejects_role_or_index_corruption(self):
        sim = world()
        sim.unidades[0].tipo = "dron_explorador"
        with self.assertRaises(ValueError):
            validate_population(sim, COMPOSITION_400)
        sim = world()
        sim.unidades_por_id[sim.unidades[0].id] = sim.unidades[1]
        with self.assertRaises(ValueError):
            validate_population(sim, COMPOSITION_400)

    def test_correct_dead_counts_for_all_four_factions_and_same_native_scoring(self):
        sim = world()
        native = SimuladorMarte.obtener_ranking(sim)
        self.assertTrue(all(row["muertas"] == -50 for row in native))
        for letter in "ABCD":
            sim._matar_unidad(sim.unidades_por_id[f"{letter}_rover_0"])
            sim.stats_equipo[letter]["recursos_en_base"] = 10
            sim.stats_equipo[letter]["bateria_usada"] = 100
        corrected = sim.obtener_ranking()
        for row in corrected:
            self.assertEqual((row["total"], row["activas"], row["muertas"]), (100, 99, 1))
            self.assertEqual(row["ratio"], .1)
        self.assertEqual([r["letra"] for r in corrected],
                         [r["letra"] for r in SimuladorMarte.obtener_ranking(sim)])

    def test_restart_keeps_population_exact_and_inherits_original_physics(self):
        sim = world()
        sim.reiniciar()
        validate_population(sim, COMPOSITION_400)
        for method in ("actualizar", "_tick_logico", "_ejecutar_accion", "_procesar_consumo_restos"):
            self.assertIs(getattr(Simulador400, method), getattr(SimuladorMarte, method))

    def test_native_depletion_then_full_final_phase_and_idempotent_end(self):
        sim = world()
        sim.equipos = {k: WaitTeam() for k in "ABCD"}
        keeper = sim.unidades[0]
        for unit in sim.unidades[1:]:
            sim._matar_unidad(unit)
        sim.hielo = {keeper.pos: 1}  # Controlled final-vein fixture, not a competition result.
        observer = LifecycleObserver()
        observer.advance(sim)
        self.assertFalse(sim.fase_final)
        self.assertEqual(observer.result(sim)["stop_reason"], "safety_tick_limit")
        sim._ejecutar_accion(keeper, ("extraer",))
        self.assertFalse(sim.hielo)
        initial_storms = len(sim.tormentas)
        observer.advance(sim)
        self.assertTrue(sim.fase_final)
        self.assertEqual(len(sim.tormentas), initial_storms + 2)
        self.assertFalse(sim.simulacion_terminada)
        for _ in range(260):
            if sim.simulacion_terminada:
                break
            observer.advance(sim)
        report = observer.result(sim)
        self.assertTrue(report["complete"])
        self.assertEqual(report["remaining_seconds"], 0)
        self.assertGreaterEqual(report["observed_final_update_seconds"], DURACION_FASE_FINAL - 1e-8)
        before = copy.deepcopy(report)
        observer.advance(sim)
        self.assertEqual(observer.result(sim), before)

    def test_false_finished_flag_without_phase_evidence_is_rejected(self):
        sim = world()
        sim.simulacion_terminada = True
        with self.assertRaises(ValueError):
            LifecycleObserver().result(sim)

    def test_incomplete_run_cannot_publish_a_final_ranking_or_position(self):
        for use400, total in ((True, 400), (False, 200)):
            report = ejecutar_partida_4way(100, max_ticks=1, usar_400=use400)
            self.assertEqual(report["population"], total)
            self.assertEqual(report["status"], "incomplete")
            self.assertIsNone(report["ranking"])
            self.assertTrue(all(r["caracter"] == "provisional" for r in report["ranking_provisional"]))
            self.assertTrue(all(t["posicion"] is None for t in report["por_nombre"].values()))
            self.assertFalse(report["official_external_tournament"])

    def test_completed_controlled_fixture_publishes_only_local_final_result(self):
        # Empty initial ice is intentionally synthetic; only test report classification.
        sim = world(SimuladorEvaluacion200)
        sim.hielo.clear()
        report = _evaluate(sim, 100, 0, 260, False)
        self.assertEqual(report["status"], "complete")
        self.assertIsNone(report["ranking_provisional"])
        self.assertEqual(len(report["ranking"]), 4)
        self.assertTrue(all(r["caracter"] == "final_local" for r in report["ranking"]))
        self.assertFalse(report["official_external_tournament"])

    def test_rotation_block_has_same_world_each_faction_each_corner_and_no_cutoff_wins(self):
        matches = [ejecutar_partida_4way(100, r, 1) for r in range(4)]
        report = summarize_block(matches)
        self.assertEqual(len({m["initial_world_sha256"] for m in matches}), 1)
        self.assertTrue(all(sorted(v) == list("ABCD") for v in report["exposure_by_faction"].values()))
        self.assertEqual(report["incomplete_matches"], 4)
        self.assertIsNone(report["final_local_standings"])
        for bad in (matches[:3], [matches[0]] * 4):
            with self.assertRaises(ValueError):
                summarize_block(bad)
        wrong = copy.deepcopy(matches)
        wrong[0]["seed"] = 101
        with self.assertRaises(ValueError):
            summarize_block(wrong)
        wrong = copy.deepcopy(matches)
        wrong[0]["initial_world_sha256"] = "different"
        with self.assertRaises(ValueError):
            summarize_block(wrong)

    def test_native_letter_d_hook_is_observed_without_fixing_or_moving_it(self):
        sim = world()
        keep = {"A_rover_0", "D_rover_0"}
        for unit in sim.unidades:
            if unit.id not in keep:
                sim._matar_unidad(unit)
        sim.tormentas.clear()
        sim.restos.clear()
        sim.hielo = {(59, 0): 1}
        sim.equipos = {k: WaitTeam() for k in "ABCD"}
        observer = LifecycleObserver()
        for letter, team in sim.equipos.items():
            observer.wrap(team, letter)
        actor, rival = [sim.unidades_por_id[k] for k in ("D_rover_0", "A_rover_0")]
        actor.pos = rival.pos = (25, 20)
        sim.restos["fuel"] = RestosSim("fuel", actor.pos, "A", "rover", 20)
        sim._ejecutar_accion(actor, ("consumir_restos", "fuel", "propia"))
        observer.advance(sim)
        observer.advance(sim)
        hook = observer.result(sim)["native_hook"]
        self.assertEqual(hook["consuming_callbacks_by_letter"], {"D": 1})
        self.assertEqual(hook["frozen_consumption_ticks_by_letter"], {"D": 1})
        self.assertEqual(actor.consumo_ticks, 4)
        sim._matar_unidad(rival)
        observer.advance(sim)
        observer.advance(sim)
        self.assertEqual(actor.consumo_ticks, 3)

    def test_invalid_rotation_and_safety_limit_are_rejected(self):
        for rotation in (-1, 4, True):
            with self.assertRaises(ValueError):
                _instanciar_equipos_rotados(rotation)
        for cap in (0, -1, True):
            with self.assertRaises(ValueError):
                ejecutar_partida_4way(100, max_ticks=cap)

    def test_full_cli_runs_all_rotations_and_returns_incomplete_exit_code(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "block.json"
            result = subprocess.run([sys.executable, "benchmark_torneo.py", "--full",
                "--max-ticks", "1", "--output", str(output)],
                capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 2, result.stderr)
            data = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(data["complete_blocks"], 0)
            self.assertEqual(len(data["blocks"][0]["matches"]), 4)
            self.assertEqual(len(list(Path(directory).glob("block_seed100_rot*.json"))), 4)


if __name__ == "__main__":
    unittest.main()
