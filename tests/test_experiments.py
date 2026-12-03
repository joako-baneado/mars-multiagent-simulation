"""Regression coverage for P13 measurement and comparison semantics."""

import contextlib
import io
import random
import unittest
from unittest.mock import patch

from verification.experiment_observer import ExperimentSimulation
from verification.experiments import comparisons, faction_rows, run_case
from verification.populations import Simulador400
from verification.tournament import _instanciar_equipos_rotados, ejecutar_partida_4way


class ExperimentTests(unittest.TestCase):
    def test_read_only_observation_preserves_native_outcome(self):
        plain = ejecutar_partida_4way(100, rotacion=1, max_ticks=16)
        measured = run_case(100, 1, 16, "base", "normal")
        for key in ("initial_world_sha256", "hielo_restante", "live_rovers_by_letter",
                    "ranking_provisional", "lifecycle"):
            self.assertEqual(plain[key], measured[key])
        extracted = sum(stats["ice_extracted"] for stats in
                        measured["observations"]["action_metrics_by_letter"].values()
                        if "ice_extracted" in stats)
        self.assertEqual(extracted, measured["hielo_inicial"] - measured["hielo_restante"])

    def test_message_energy_measures_actual_debit_even_for_dying_recipient(self):
        random.seed(100)
        with contextlib.redirect_stdout(io.StringIO()):
            sim = ExperimentSimulation("base", "normal")
        sender, recipient = sim.unidades[:2]
        recipient.bateria = 0.25
        self.assertTrue(sim.enviar_mensaje_unidad(sender, recipient.id, "test", {}))
        self.assertFalse(sim.enviar_mensaje_unidad(sender, recipient.id, "test", {}))
        self.assertEqual(sim.message_energy[sender.equipo]["test"], 0.75)
        self.assertEqual(sim.metrics[sender.equipo]["acl_paid"], 1)

    def test_ablations_keep_an_incomplete_pair_provisional(self):
        baseline = run_case(100, 0, 4, "base", "normal")
        variant = run_case(100, 0, 4, "sin_cnp", "normal")
        cases = [baseline, variant]
        pair, = comparisons(cases, list(faction_rows(cases)))
        self.assertEqual(pair["endpoint"], "fixed_horizon_diagnostic")
        self.assertEqual(pair["ticks"], 4)

    def test_cooldown_ablation_tracks_cuervo_when_rotated(self):
        random.seed(100)
        with contextlib.redirect_stdout(io.StringIO()):
            sim = ExperimentSimulation("sin_cooldown", "normal", "EquipoD")
        sim.equipos = _instanciar_equipos_rotados(1)
        cuervo = next(team for team in sim.equipos.values() if type(team).__name__ == "EquipoD")
        agency = next(team for team in sim.equipos.values() if type(team).__name__ == "EquipoA")
        self.assertNotEqual(cuervo.letra, "D")
        with patch.object(Simulador400, "actualizar"):
            sim.actualizar(0)
        self.assertTrue(cuervo._pasa_filtro(None, "report", 1, cooldown=360))
        self.assertFalse(cuervo.disable_cnp)
        self.assertFalse(agency.unthrottled_comms)

    def test_comparison_selects_the_measured_faction(self):
        baseline = run_case(100, 1, 4, "base", "normal", "EquipoD")
        variant = run_case(100, 1, 4, "sin_cnp", "normal", "EquipoD")
        cases = [baseline, variant]
        rows = list(faction_rows(cases))
        for row in rows:
            if row["faction"] == "EquipoD" and row["variant"] == "sin_cnp":
                row["resources"] += 7
        pair, = comparisons(cases, rows, "EquipoD")
        self.assertEqual(pair["delta_resources"], 7)

    def test_no_result_for_different_cutoffs(self):
        baseline = run_case(100, 0, 4, "base", "normal")
        variant = run_case(100, 0, 6, "sin_cnp", "normal")
        cases = [baseline, variant]
        self.assertEqual(list(comparisons(cases, list(faction_rows(cases)))), [])


if __name__ == "__main__":
    unittest.main()
