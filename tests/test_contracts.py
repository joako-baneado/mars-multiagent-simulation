"""Contract execution regressions against the original engine."""

import unittest

from equipo_base import distancia_chebyshev
from equipoA import EquipoA
from equipoB import EquipoB
from equipoC import EquipoC
from equipoD import EquipoD
from tests.contract_fixtures import ContractScenario


TEAMS = ((EquipoA, "A"), (EquipoB, "B"), (EquipoC, "C"), (EquipoD, "D"))


class ContractTests(unittest.TestCase):
    def test_real_auction_closes_into_an_executable_contract(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = ContractScenario(cls, letter)
                self.assertTrue(s.start_auction())
                s.decide(100)
                s.decide_manager(101)
                self.assertEqual(s.decide(102)[0], "mover")
                self.assertIn(s.target, s.memory.hielo)
                self.assertIsNotNone(s.memory.contrato_actual)

    def test_remote_award_is_remembered_and_executed_for_all_teams(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = ContractScenario(cls, letter)
                proposal = s.offer()
                self.assertEqual(proposal["datos"]["performative"], "PROPOSE")
                action = s.award()
                self.assertIn(s.target, s.memory.hielo)
                self.assertEqual(s.memory.contrato_actual["estado"], "ejecutando")
                old_distance = distancia_chebyshev(s.worker.pos, s.target)
                self.assertEqual(action[0], "mover")
                s.sim._ejecutar_accion(s.worker, action)
                self.assertLess(distancia_chebyshev(s.worker.pos, s.target), old_distance)

    def test_unoffered_wrong_receiver_and_altered_tasks_are_ignored(self):
        for cls, letter in TEAMS:
            for variant in ("unoffered", "receiver", "task", "manager", "expired"):
                with self.subTest(team=letter, variant=variant):
                    s = ContractScenario(cls, letter)
                    if variant != "unoffered":
                        s.offer()
                    s.send("ACCEPT_PROPOSAL", tick=102)
                    message = s.worker.bandeja_mensajes[-1]
                    content = message["datos"]["content"]
                    if variant == "receiver":
                        content["destinatario"] = letter + "_rover_99"
                    elif variant == "task":
                        if letter == "C":
                            content["lote"] = [{"pos": s.pos(21, 21), "cantidad": 5}]
                        else:
                            content["pos"] = s.pos(21, 21)
                    elif variant == "manager":
                        message["emisor_id"] = letter + "_expl_99"
                    elif variant == "expired":
                        content["vence_tick"] = 101
                    s.decide(102)
                    self.assertIsNone(s.memory.contrato_actual)

    def test_duplicate_award_does_not_renew_or_reopen_a_contract(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = ContractScenario(cls, letter)
                s.offer()
                s.award()
                deadline = s.memory.contrato_actual["hasta"]
                s.send("ACCEPT_PROPOSAL", tick=104)
                s.decide(104)
                self.assertEqual(s.memory.contrato_actual["hasta"], deadline)
                s.decide(deadline + 1)
                self.assertIsNone(s.memory.contrato_actual)
                state = s.memory.contratos_cerrados[(s.manager_id, "audit-contract")]
                self.assertEqual(state["estado"], "expirado")
                s.send("ACCEPT_PROPOSAL", tick=deadline + 2)
                s.decide(deadline + 2)
                self.assertIsNone(s.memory.contrato_actual)

    def test_expired_proposal_cannot_be_awarded(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = ContractScenario(cls, letter)
                s.offer()
                s.award(tick=114)
                self.assertIsNone(s.memory.contrato_actual)

    def test_second_award_does_not_replace_active_contract(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = ContractScenario(cls, letter)
                s.offer("first")
                s.offer("second")
                s.award("first")
                s.award("second", tick=104)
                self.assertEqual(s.memory.contrato_actual["clave"], (s.manager_id, "first"))
                self.assertEqual(s.memory.contratos_cerrados[
                    (s.manager_id, "second")]["estado"], "fallido")

    def test_rejected_conversation_cannot_be_reactivated(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = ContractScenario(cls, letter)
                s.offer()
                s.send("REJECT_PROPOSAL", tick=102)
                s.decide(102)
                s.award(tick=104)
                self.assertIsNone(s.memory.contrato_actual)

    def test_failed_proposal_send_does_not_authorize_award(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = ContractScenario(cls, letter)
                s.send("CFP")
                manager = s.sim.unidades_por_id[s.manager_id]
                manager.estado = "muerto"
                s.decide(100)
                self.assertFalse(s.memory.propuestas_contrato)
                manager.estado, manager.bateria = "activo", 100
                s.award()
                self.assertIsNone(s.memory.contrato_actual)

    def test_low_battery_and_final_phase_preempt_contracts(self):
        for cls, letter in TEAMS:
            for reason in ("battery", "final"):
                with self.subTest(team=letter, reason=reason):
                    s = ContractScenario(cls, letter)
                    s.offer()
                    s.award()
                    if reason == "battery":
                        s.worker.bateria = 25.0
                    else:
                        s.sim.fase_final = True
                        s.worker.carga = 2
                    action = s.decide(104)
                    self.assertIsNone(s.memory.contrato_actual)
                    if reason == "battery":
                        self.assertEqual(action, ("solicitar_recarga",))
                    else:
                        self.assertEqual(action[0], "mover")
                        self.assertLess(distancia_chebyshev(
                            (s.worker.pos[0] + action[1], s.worker.pos[1] + action[2]),
                            s.base), distancia_chebyshev(s.worker.pos, s.base))

    def test_award_does_not_resurrect_a_locally_empty_cell(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = ContractScenario(cls, letter)
                s.offer()
                s.worker.pos = s.target
                s.sim.hielo.clear()
                s.award()
                self.assertNotIn(s.target, s.memory.hielo)
                self.assertIsNone(s.memory.contrato_actual)

    def test_partial_extraction_is_not_reported_as_full_completion(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = ContractScenario(cls, letter)
                s.offer()
                s.award()
                s.worker.pos = s.target
                s.decide(104, apply=True)
                s.sim.hielo.clear()
                s.decide(106)
                self.assertEqual(s.worker.carga, 1)
                self.assertEqual(s.memory.contratos_cerrados[
                    (s.manager_id, "audit-contract")]["estado"], "fallido")

    def test_colmena_finishes_the_awarded_bundle(self):
        s = ContractScenario(EquipoC, "C")
        second = s.pos(21, 20)
        s.data["lote"] = [{"pos": s.target, "cantidad": 1},
                          {"pos": second, "cantidad": 1}]
        s.sim.hielo = {s.target: 1, second: 1}
        s.offer()
        s.award()
        s.worker.pos = s.target
        self.assertEqual(s.decide(104, apply=True), ("extraer",))
        self.assertEqual(s.decide(106, apply=True)[0], "mover")
        self.assertEqual(s.worker.pos, second)
        self.assertEqual(s.decide(108, apply=True), ("extraer",))
        s.decide(110)
        self.assertEqual(s.worker.carga, 2)
        self.assertEqual(s.memory.contratos_cerrados[
            (s.manager_id, "audit-contract")]["estado"], "completado")

    def test_contract_beats_an_unrelated_visible_vein(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = ContractScenario(cls, letter)
                s.offer()
                s.award()
                alternative = s.pos(3, 4)
                s.sim.hielo[alternative] = 5
                s.decide(104)
                self.assertEqual(s.memory.objetivo_hielo, s.target)

    def test_empty_target_reports_failure_once_and_releases_manager_record(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = ContractScenario(cls, letter)
                s.offer()
                s.award()
                s.worker.pos = s.target
                s.sim.hielo.clear()
                s.decide(104)
                self.assertIsNone(s.memory.contrato_actual)
                inbox = s.sim.unidades_por_id[s.manager_id].bandeja_mensajes
                failures = [m for m in inbox if m["datos"]["performative"] == "FAILURE"]
                self.assertEqual(len(failures), 1)
                s.decide(106)
                self.assertEqual(len([m for m in inbox
                                     if m["datos"]["performative"] == "FAILURE"]), 1)
                self.assertIn("audit-contract", s.manager.adjudicaciones_contrato)
                s.manager.reservas_ajenas[("hielo", s.target)] = 222
                s.decide_manager(107)
                self.assertNotIn("audit-contract", s.manager.adjudicaciones_contrato)
                self.assertNotIn(("hielo", s.target), s.manager.reservas_ajenas)

    def test_extraction_completes_using_real_engine_cargo(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = ContractScenario(cls, letter)
                s.offer()
                s.award()
                s.worker.pos = s.target
                for tick in range(104, 114, 2):
                    self.assertEqual(s.decide(tick, apply=True), ("extraer",))
                s.decide(114)
                self.assertEqual(s.worker.carga, 5)
                self.assertEqual(s.memory.contratos_cerrados[
                    (s.manager_id, "audit-contract")]["estado"], "completado")

    def test_remote_remains_contract_moves_and_consumes(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = ContractScenario(cls, letter, kind="restos", battery=65)
                s.offer()
                self.assertEqual(s.award()[0], "mover")
                self.assertIn("restos_audit", s.memory.restos)
                s.worker.pos = s.target
                action = s.decide(104, apply=True)
                self.assertEqual(action, ("consumir_restos", "restos_audit", "propia"))
                for _ in range(4):
                    s.sim._procesar_consumo_restos(s.worker)
                s.decide(114)
                self.assertEqual(s.memory.contratos_cerrados[
                    (s.manager_id, "audit-contract")]["estado"], "completado")

    def test_rescue_contract_is_executed_and_confirmed_by_charge_use(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = ContractScenario(cls, letter, kind="rescate")
                s.offer()
                self.assertEqual(s.award()[0], "mover")
                s.worker.pos = s.target
                self.assertEqual(s.decide(104, apply=True)[0], "recargar_aliado")
                s.decide(106)
                self.assertEqual(s.memory.contratos_cerrados[
                    (s.manager_id, "audit-contract")]["estado"], "completado")
