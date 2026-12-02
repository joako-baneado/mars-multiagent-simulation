"""Distributed task ownership with real paid messages and engine observations."""

import copy
import unittest

from equipoA import EquipoA
from equipoB import EquipoB
from equipoC import EquipoC
from equipoD import EquipoD
from simulador import RestosSim
from tests.contract_fixtures import ContractScenario
from tests.fixtures import InstrumentedAPI, make_unit, make_world
from tests.rescue_fixtures import RescueScenario


TEAMS = ((EquipoA, "A"), (EquipoB, "B"), (EquipoC, "C"), (EquipoD, "D"))


def local_scenario(cls, letter, battery=100):
    s = RescueScenario(cls, letter, with_drone=False, battery=battery)
    first = s.unit(s.rover_id)
    first.estado, first.pos = "activo", s.pos(4, 4)
    second = s.add_rover(letter + "_rover_6")
    second.estado, second.bateria, second.pos = "activo", battery, first.pos
    s.sim.hielo = {s.pos(6, 4): 1}
    return s, first.id, second.id


class ReservationTests(unittest.TestCase):
    def test_small_vein_tie_has_one_target_owner_in_both_call_orders(self):
        for cls, letter in TEAMS:
            for reverse in (False, True):
                with self.subTest(team=letter, reverse=reverse):
                    s, first, second = local_scenario(cls, letter)
                    for uid in ([second, first] if reverse else [first, second]):
                        s.step(uid, 100)
                    self.assertEqual(s.memory(first).objetivo_hielo, s.pos(6, 4))
                    self.assertNotEqual(s.memory(second).objetivo_hielo, s.pos(6, 4))
                    lease = s.memory(first).reservas_tareas[("hielo", s.pos(6, 4))]
                    self.assertEqual(lease["titular"], first)

    def test_coincident_rovers_do_not_both_extract_or_consume(self):
        for cls, letter in TEAMS:
            for remains in (False, True):
                with self.subTest(team=letter, remains=remains):
                    s, first, second = local_scenario(cls, letter, battery=65)
                    if remains:
                        s.sim.hielo.clear()
                        s.sim.restos["fuel"] = RestosSim("fuel", s.pos(4, 4), "Z", "rover", 20)
                    else:
                        for uid in (first, second):
                            s.unit(uid).pos = s.pos(6, 4)
                    actions = [s.step(uid, 100) for uid in (second, first)]
                    kind = "consumir_restos" if remains else "extraer"
                    self.assertEqual(sum(a[0] == kind for a in actions), 1)

    def test_lease_of_dead_local_owner_expires_and_another_rover_can_work(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s, first, second = local_scenario(cls, letter)
                s.step(first, 100)
                s.step(second, 101)
                deadline = s.memory(first).reserva_local["hasta"]
                s.sim._matar_unidad(s.unit(first))
                s.step(second, deadline + 1)
                self.assertEqual(s.memory(second).objetivo_hielo, s.pos(6, 4))
                self.assertEqual(s.memory(second).reserva_local["titular"], second)

    def test_returning_owner_releases_task_without_waiting_for_timeout(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s, first, second = local_scenario(cls, letter)
                s.step(first, 100)
                s.step(second, 101)
                s.unit(first).carga = 5
                s.step(first, 102, apply=True)
                s.step(second, 103)
                lease = s.memory(second).reservas_tareas.get(("hielo", s.pos(6, 4)))
                self.assertTrue(lease is None or lease["titular"] != first)

    def test_delayed_release_cannot_erase_a_renewed_version(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s, first, second = local_scenario(cls, letter)
                s.step(first, 100)
                s.step(second, 101)
                old = copy.deepcopy(s.memory(first).reserva_local)
                mem = s.memory(first)
                mem.tick_reservas = 104
                s.team._enviar_reserva(InstrumentedAPI(s.sim, first), mem, old,
                                       liberar=True, destinos=(second,))
                delayed = s.unit(second).bandeja_mensajes.pop()
                s.step(first, 108)
                s.step(second, 109)
                s.unit(second).bandeja_mensajes.append(delayed)
                s.step(second, 110)
                lease = s.memory(second).reservas_tareas[("hielo", s.pos(6, 4))]
                self.assertEqual(lease["version"], 108)
                self.assertEqual(lease["titular"], first)

    def test_released_claim_replay_does_not_resurrect_it(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s, first, second = local_scenario(cls, letter)
                s.step(first, 100)
                old_packet = copy.deepcopy(s.unit(second).bandeja_mensajes[-1])
                s.step(second, 101)
                s.unit(first).carga = 5
                s.step(first, 102, apply=True)
                s.step(second, 103)
                s.unit(second).bandeja_mensajes.append(old_packet)
                s.step(second, 104)
                lease = s.memory(second).reservas_tareas.get(("hielo", s.pos(6, 4)))
                self.assertTrue(lease is None or lease["titular"] != first)

    def test_overlapping_same_manager_auctions_are_not_opened(self):
        for cls, letter in TEAMS:
            if letter == "B":
                continue
            with self.subTest(team=letter):
                s = ContractScenario(cls, letter)
                self.assertTrue(s.start_auction())
                self.assertFalse(s.start_auction())
                self.assertEqual(len(s.manager.subastas_activas), 1)

    def test_true_send_without_delivery_never_confirms_assignment(self):
        for cls, letter in TEAMS:
            if letter == "B":
                continue
            with self.subTest(team=letter):
                s = ContractScenario(cls, letter)
                s.start_auction()
                s.decide(100)
                s.worker.bateria = 0.25  # Engine returns True, but the recipient dies.
                s.decide_manager(101)
                self.assertEqual(s.worker.estado, "muerto")
                self.assertEqual(len(s.manager.adjudicaciones_contrato), 1)
                award = next(iter(s.manager.adjudicaciones_contrato.values()))
                self.assertFalse(award["confirmada"])
                self.assertNotIn(("hielo", s.target), s.manager.reservas_tareas)
                s.decide_manager(108)
                self.assertFalse(s.manager.adjudicaciones_contrato)
                self.assertTrue(s.team._subasta_reservable(s.manager, (("hielo", s.target),)))

    def test_ack_confirms_assignment_and_failure_releases_exact_lease(self):
        for cls, letter in TEAMS:
            if letter == "B":
                continue
            with self.subTest(team=letter):
                s = ContractScenario(cls, letter)
                s.start_auction()
                s.decide(100)
                s.decide_manager(101)
                s.decide(102)
                s.decide_manager(103)
                award = next(iter(s.manager.adjudicaciones_contrato.values()))
                self.assertTrue(award["confirmada"])
                s.worker.pos = s.target
                s.sim.hielo.clear()
                s.decide(104)
                s.decide_manager(105)
                self.assertFalse(s.manager.adjudicaciones_contrato)
                self.assertNotIn(("hielo", s.target), s.manager.reservas_tareas)

    def test_two_managers_converge_to_one_holder_after_crossed_awards(self):
        for cls, letter in TEAMS:
            if letter == "B":
                continue
            with self.subTest(team=letter):
                s = ContractScenario(cls, letter)
                manager_one, worker_one = s.manager_id, s.worker_id
                manager_two, worker_two = letter + "_expl_6", letter + "_rover_6"
                for view in (
                    make_unit(manager_two, tipo="dron_explorador", capacidad=0, pos=s.pos(12, 11)),
                    make_unit(worker_two, pos=s.pos(3, 3)),
                ):
                    unit = make_world(view).unidades[0]
                    s.sim.unidades.append(unit)
                    s.sim.unidades_por_id[unit.id] = unit
                self.assertTrue(s.start_auction())
                s.manager_id, s.worker_id = manager_two, worker_two
                s.manager = s.team._obtener_memoria(s.view(manager_two))
                self.assertTrue(s.start_auction())
                for uid in (worker_one, worker_two):
                    s.worker_id = uid
                    s.decide(100)
                for uid in (manager_one, manager_two):
                    s.manager_id = uid
                    s.decide_manager(101)
                # Worse-priority manager acts first: a conflict is temporarily possible.
                for uid in (worker_two, worker_one):
                    s.worker_id = uid
                    s.decide(102)
                s.worker_id = worker_two
                s.decide(104)
                self.assertIsNone(s.team._agentes[worker_two].contrato_actual)
                self.assertIsNotNone(s.team._agentes[worker_one].contrato_actual)
                replica = s.team._agentes[worker_two].reservas_tareas[("hielo", s.target)]
                self.assertEqual(replica["titular"], worker_one)

    def test_colmena_bundle_conflict_is_atomic(self):
        s = ContractScenario(EquipoC, "C")
        second, third = s.pos(21, 20), s.pos(22, 20)
        s.data["lote"] = [{"pos": s.target, "cantidad": 1}, {"pos": second, "cantidad": 1}]
        s.sim.hielo = {s.target: 1, second: 1, third: 1}
        s.offer()
        s.award()
        first = copy.deepcopy(s.memory.contrato_actual["reserva"])
        conflicting = {**first, "gestor": "C_expl_9", "titular": "C_rover_9",
                       "conversacion": "conflicting", "claves": (("hielo", second),
                                                                   ("hielo", third))}
        issuer = make_world(make_unit("C_expl_9", tipo="dron_explorador", capacidad=0,
                                     pos=s.pos(12, 11))).unidades[0]
        s.sim.unidades.append(issuer)
        s.sim.unidades_por_id[issuer.id] = issuer
        InstrumentedAPI(s.sim, issuer.id).enviar_mensaje(s.worker_id, "claim", {
            "performative": "INFORM", "ontology": "task-reservations",
            "content": {"evento": "reservar", "evento_tick": 102, "reserva": conflicting},
        })
        s.decide(104)
        self.assertNotIn(("hielo", third), s.memory.reservas_tareas)
        self.assertEqual(s.memory.reservas_tareas[("hielo", second)]["titular"], s.worker_id)

    def test_failed_winner_send_tries_the_next_bidder(self):
        for cls, letter in TEAMS:
            if letter == "B":
                continue
            with self.subTest(team=letter):
                s = ContractScenario(cls, letter)
                other_id = letter + "_rover_6"
                other = make_world(make_unit(other_id, pos=s.worker.pos)).unidades[0]
                s.sim.unidades.append(other)
                s.sim.unidades_por_id[other.id] = other
                s.manager.contactos_rovers[other.id] = (other.pos, 100, "activo", 100)
                self.assertTrue(s.start_auction())
                s.decide(100)
                original = s.worker_id
                s.worker_id = other.id
                s.decide(100)
                s.sim._matar_unidad(s.sim.unidades_por_id[original])
                s.decide_manager(101)
                self.assertEqual(len(s.manager.adjudicaciones_contrato), 1)
                award = next(iter(s.manager.adjudicaciones_contrato.values()))
                self.assertEqual(award["postor"], other.id)
                stats = getattr(s.team, "stats_vickrey", None) or s.team.stats_cnp
                self.assertEqual(stats["accept_enviados"], 1)

    def test_lost_receipt_ack_cancels_orphan_and_late_ack_cannot_revive_it(self):
        for cls, letter in TEAMS:
            if letter == "B":
                continue
            with self.subTest(team=letter):
                s = ContractScenario(cls, letter)
                s.start_auction()
                s.decide(100)
                s.decide_manager(101)
                s.decide(102)
                inbox = s.sim.unidades_por_id[s.manager_id].bandeja_mensajes
                delayed = next(m for m in inbox if m["datos"]["ontology"] == "task-reservations")
                inbox.remove(delayed)
                s.decide_manager(108)
                self.assertFalse(s.manager.adjudicaciones_contrato)
                s.decide(109)
                self.assertIsNone(s.memory.contrato_actual)
                inbox.append(delayed)
                s.decide_manager(110)
                self.assertNotIn(("hielo", s.target), s.manager.reservas_tareas)
                self.assertFalse(s.manager.adjudicaciones_contrato)

    def test_receipt_ack_after_deadline_is_not_confirmed_before_expiry_cleanup(self):
        for cls, letter in TEAMS:
            if letter == "B":
                continue
            with self.subTest(team=letter):
                s = ContractScenario(cls, letter)
                s.start_auction()
                s.decide(100)
                s.decide_manager(101)
                s.decide(102)
                # ACK is queued but the controller is silent past its six-tick window.
                s.decide_manager(108)
                self.assertFalse(s.manager.adjudicaciones_contrato)
                self.assertNotIn(("hielo", s.target), s.manager.reservas_tareas)
                s.decide(109)
                self.assertIsNone(s.memory.contrato_actual)

    def test_unrelated_sender_cannot_release_another_units_lease(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s, first, second = local_scenario(cls, letter)
                third = s.add_rover(letter + "_rover_9")
                third.estado, third.bateria = "activo", 100
                s.step(first, 100)
                s.step(second, 101)
                lease = copy.deepcopy(s.memory(first).reserva_local)
                InstrumentedAPI(s.sim, third.id).enviar_mensaje(second, "release", {
                    "performative": "INFORM", "ontology": "task-reservations",
                    "content": {"evento": "liberar", "evento_tick": 101, "reserva": lease},
                })
                s.step(second, 102)
                self.assertEqual(s.memory(second).reservas_tareas[
                    ("hielo", s.pos(6, 4))]["titular"], first)

    def test_direct_rescue_observes_another_drones_reservation(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = RescueScenario(cls, letter)
                if hasattr(s.team, "disable_cnp"):
                    s.team.disable_cnp = True
                other_id = letter + "_rec_6"
                s.add_drone(other_id, pos=s.pos(2, 1))
                s.step(s.rover_id, 100)
                request = copy.deepcopy(s.unit(s.drone_id).bandeja_mensajes[-1])
                s.step(s.drone_id, 101)
                InstrumentedAPI(s.sim, s.rover_id).enviar_mensaje(
                    other_id, request["asunto"], request["datos"],
                )
                s.step(other_id, 102)
                self.assertIsNone(s.memory(other_id).rescate_actual)
                self.assertIsNotNone(s.memory(s.drone_id).rescate_actual)

    def test_relay_preserves_original_version_and_resolves_an_unseen_claimant(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s, first, second = local_scenario(cls, letter)
                relay_id, claimant_id = letter + "_expl_9", letter + "_rover_9"
                relay = make_world(make_unit(relay_id, tipo="dron_explorador", capacidad=0,
                                            pos=s.pos(8, 4))).unidades[0]
                s.sim.unidades.append(relay)
                s.sim.unidades_por_id[relay.id] = relay
                claimant = s.add_rover(claimant_id)
                claimant.estado, claimant.bateria, claimant.pos = "activo", 100, s.pos(12, 4)
                s.step(first, 100)
                s.step(relay_id, 101)
                s.step(claimant_id, 102)
                mem = s.memory(claimant_id)
                claim = s.team._crear_reserva(mem, (("hielo", s.pos(6, 4)),), claimant_id,
                                              "unseen-claim", "local")
                s.team._enviar_reserva(InstrumentedAPI(s.sim, claimant_id), mem, claim,
                                       destinos=(relay_id,))
                s.step(relay_id, 103)
                s.step(claimant_id, 104)
                known = s.memory(claimant_id).reservas_tareas[("hielo", s.pos(6, 4))]
                self.assertEqual(known["titular"], first)
                self.assertEqual(known["version"], 100)
                self.assertEqual(known["hasta"], 112)
