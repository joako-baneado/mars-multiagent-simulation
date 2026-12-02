"""Paid multi-bidder CNP, observable execution and failure recovery in all teams."""

import unittest

from equipoA import EquipoA
from equipoB import EquipoB
from equipoC import EquipoC
from equipoD import EquipoD
from tests.contract_fixtures import ContractScenario
from tests.fixtures import InstrumentedAPI, make_unit, make_world
from tests.rescue_fixtures import RescueScenario


TEAMS = ((EquipoA, "A"), (EquipoB, "B"), (EquipoC, "C"), (EquipoD, "D"))


def resource_round(cls, letter, kind):
    s = ContractScenario(cls, letter, kind, battery=75 if kind == "restos" else 100)
    second = letter + "_rover_6"
    peer = make_world(make_unit(second, pos=s.worker.pos, bateria=s.worker.bateria)).unidades[0]
    s.sim.unidades.append(peer)
    s.sim.unidades_por_id[second] = peer
    s.manager.contactos_rovers[second] = (peer.pos, peer.bateria, peer.estado, 100)
    return s, [s.worker_id, second]


def proposals(s, workers):
    for uid in workers:
        s.worker_id = uid
        s.decide(100)


class AuctionTests(unittest.TestCase):
    def test_resource_matrix_full_cycle_winner_executes_and_loser_obeys(self):
        for cls, letter in TEAMS:
            for kind in ("hielo", "restos"):
                with self.subTest(team=letter, task=kind):
                    s, workers = resource_round(cls, letter, kind)
                    self.assertTrue(s.start_auction())
                    conv = next(iter(s.manager.subastas_activas))
                    for uid in workers:
                        self.assertTrue(any(m["datos"].get("performative") == "CFP"
                                            for m in s.sim.unidades_por_id[uid].bandeja_mensajes))
                    proposals(s, workers)
                    self.assertEqual(sum(m["datos"].get("performative") == "PROPOSE"
                                         for m in s.sim.unidades_por_id[s.manager_id].bandeja_mensajes), 2)
                    s.decide_manager(101)
                    winner = s.manager.adjudicaciones_contrato[conv]["postor"]
                    self.assertEqual(winner, min(workers))  # Equal score, battery, then ID.
                    loser = next(uid for uid in workers if uid != winner)
                    for uid, perf in ((winner, "ACCEPT_PROPOSAL"), (loser, "REJECT_PROPOSAL")):
                        self.assertTrue(any(m["datos"].get("performative") == perf
                                            for m in s.sim.unidades_por_id[uid].bandeja_mensajes))
                    s.worker_id = loser
                    s.decide(102)
                    self.assertEqual(s.memory.contratos_cerrados[(s.manager_id, conv)]["estado"],
                                     "rechazado")
                    self.assertIsNone(s.memory.contrato_actual)
                    key = ("hielo", s.target) if kind == "hielo" else ("restos", s.data["id"])
                    self.assertEqual(s.memory.reservas_tareas[key]["titular"], winner)
                    s.worker_id = winner
                    self.assertEqual(s.decide(102, apply=True)[0], "mover")
                    s.decide_manager(103)
                    self.assertTrue(s.manager.adjudicaciones_contrato[conv]["confirmada"])
                    # Execute the remaining route and resource actions in the original engine.
                    for tick in range(104, 210, 2):
                        if s.memory.contrato_actual is None:
                            break
                        s.decide(tick, apply=True)
                        if s.worker.estado == "consumiendo":
                            for _ in range(4):
                                s.sim._procesar_consumo_restos(s.worker)
                    self.assertEqual(s.memory.contratos_cerrados[(s.manager_id, conv)]["estado"],
                                     "completado")
                    if kind == "hielo":
                        self.assertEqual(s.worker.carga, 5)
                    else:
                        self.assertNotIn(s.data["id"], s.sim.restos)
                    self.assertGreater(s.sim.stats_equipo[letter]["bateria_usada"], 6)

    def test_rescue_matrix_empty_rover_full_cycle_and_actual_recharge(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = RescueScenario(cls, letter)
                other = letter + "_rec_6"
                s.add_drone(other, pos=s.unit(s.drone_id).pos)
                self.assertEqual(s.unit(s.rover_id).carga, 0)
                s.step(s.rover_id, 100)
                mem = s.memory(s.rover_id)
                self.assertEqual(len(mem.subastas_activas), 1)
                conv = next(iter(mem.subastas_activas))
                for uid in (s.drone_id, other):
                    self.assertTrue(any(m["datos"].get("performative") == "CFP"
                                        for m in s.unit(uid).bandeja_mensajes))
                    s.step(uid, 101)
                self.assertEqual(sum(m["datos"].get("performative") == "PROPOSE"
                                     for m in s.unit(s.rover_id).bandeja_mensajes), 2)
                s.step(s.rover_id, 102)
                winner = mem.adjudicaciones_contrato[conv]["postor"]
                loser = other if winner == s.drone_id else s.drone_id
                self.assertEqual(winner, min(s.drone_id, other))
                self.assertTrue(any(m["datos"].get("performative") == "REJECT_PROPOSAL"
                                    for m in s.unit(loser).bandeja_mensajes))
                s.step(loser, 103)
                self.assertEqual(s.memory(loser).contratos_cerrados[
                    (s.rover_id, conv)]["estado"], "rechazado")
                self.assertIsNone(s.memory(loser).rescate_actual)
                for tick in range(103, 120, 2):
                    s.step(winner, tick, apply=True)
                    if s.unit(winner).carga_recarga == 0:
                        break
                self.assertEqual(s.unit(winner).carga_recarga, 0)
                self.assertGreater(s.unit(s.rover_id).bateria, 25)
                s.step(winner, 121)
                self.assertEqual(s.memory(winner).contratos_cerrados[
                    (s.rover_id, conv)]["estado"], "completado")
                self.assertGreater(s.sim.stats_equipo[letter]["bateria_usada"], 6)

    def test_resource_matrix_dead_winner_falls_back_to_other_bidder(self):
        for cls, letter in TEAMS:
            for kind in ("hielo", "restos"):
                with self.subTest(team=letter, task=kind):
                    s, workers = resource_round(cls, letter, kind)
                    self.assertTrue(s.start_auction())
                    proposals(s, workers)
                    s.sim._matar_unidad(s.sim.unidades_por_id[min(workers)])
                    s.decide_manager(101)
                    award = next(iter(s.manager.adjudicaciones_contrato.values()))
                    self.assertEqual(award["postor"], max(workers))
                    s.worker_id = max(workers)
                    self.assertEqual(s.decide(102)[0], "mover")

    def test_rescue_matrix_failed_winner_send_uses_other_recargador(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = RescueScenario(cls, letter)
                other = letter + "_rec_6"
                s.add_drone(other, pos=s.unit(s.drone_id).pos)
                s.step(s.rover_id, 100)
                for uid in (s.drone_id, other):
                    s.step(uid, 101)
                s.sim._matar_unidad(s.unit(s.drone_id))
                s.step(s.rover_id, 102)
                award = next(iter(s.memory(s.rover_id).adjudicaciones_contrato.values()))
                self.assertEqual(award["postor"], other)
                s.step(other, 103)
                self.assertIsNotNone(s.memory(other).contrato_actual)
                s.step(s.rover_id, 104)
                self.assertEqual(s.memory(s.rover_id).auxilio["estado"], "confirmado")

    def test_rescue_matrix_missing_receipt_cancels_orphan_assignment(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = RescueScenario(cls, letter)
                other = letter + "_rec_6"
                s.add_drone(other, pos=s.unit(s.drone_id).pos)
                s.step(s.rover_id, 100)
                for uid in (s.drone_id, other):
                    s.step(uid, 101)
                s.step(s.rover_id, 102)
                conv, award = next(iter(s.memory(s.rover_id).adjudicaciones_contrato.items()))
                winner = award["postor"]
                s.step(winner, 103)
                # The real engine already charged delivery; now simulate message loss.
                s.unit(s.rover_id).bandeja_mensajes.clear()
                s.step(s.rover_id, 110)
                self.assertNotIn(conv, s.memory(s.rover_id).adjudicaciones_contrato)
                s.step(winner, 111)
                self.assertIsNone(s.memory(winner).contrato_actual)
                self.assertIsNone(s.memory(winner).rescate_actual)

    def test_rescue_matrix_no_proposals_times_out_without_confirming_service(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = RescueScenario(cls, letter)
                s.add_drone(letter + "_rec_6", pos=s.unit(s.drone_id).pos)
                s.step(s.rover_id, 100)
                conv = next(iter(s.memory(s.rover_id).subastas_activas))
                s.step(s.rover_id, 104)
                mem = s.memory(s.rover_id)
                self.assertNotIn(conv, mem.subastas_activas)
                self.assertFalse(mem.adjudicaciones_contrato)
                self.assertNotEqual(mem.auxilio["estado"], "confirmado")
                s.step(s.rover_id, 124)
                self.assertLessEqual(mem.auxilio["envios"], 6)
                self.assertNotEqual(mem.auxilio["estado"], "confirmado")

    def test_resource_matrix_timeout_keeps_only_on_time_proposal(self):
        for cls, letter in TEAMS:
            for kind in ("hielo", "restos"):
                with self.subTest(team=letter, task=kind):
                    s, workers = resource_round(cls, letter, kind)
                    self.assertTrue(s.start_auction())
                    s.worker_id = workers[0]
                    s.decide(100)
                    s.decide_manager(101)
                    self.assertFalse(s.manager.adjudicaciones_contrato)
                    s.decide_manager(105)
                    self.assertEqual(next(iter(s.manager.adjudicaciones_contrato.values()))[
                        "postor"], workers[0])
                    self.assertFalse(s.manager.subastas_activas)
                    s.worker_id = workers[1]
                    s.decide(106)  # Late bidder cannot reopen the closed round.
                    s.decide_manager(107)
                    self.assertEqual(len(s.manager.adjudicaciones_contrato), 1)

    def test_resource_matrix_empty_round_expires_without_inventing_a_winner(self):
        for cls, letter in TEAMS:
            for kind in ("hielo", "restos"):
                with self.subTest(team=letter, task=kind):
                    s, _ = resource_round(cls, letter, kind)
                    self.assertTrue(s.start_auction())
                    conv = next(iter(s.manager.subastas_activas))
                    s.decide_manager(105)
                    self.assertNotIn(conv, s.manager.subastas_activas)
                    self.assertFalse(s.manager.adjudicaciones_contrato)

    def test_resource_matrix_rejects_wrong_score_field_and_nonfinite_bid(self):
        for cls, letter in TEAMS:
            for kind in ("hielo", "restos"):
                for invalid in ("field", "nan", "battery"):
                    with self.subTest(team=letter, task=kind, invalid=invalid):
                        s, workers = resource_round(cls, letter, kind)
                        self.assertTrue(s.start_auction())
                        s.worker_id = workers[0]
                        s.decide(100)
                        inbox = s.sim.unidades_por_id[s.manager_id].bandeja_mensajes
                        msg = next(m for m in inbox if m["datos"].get("performative") == "PROPOSE")
                        data = msg["datos"]["content"]
                        score = "cost" if letter == "C" else "bid"
                        if invalid == "field":
                            data["bid" if score == "cost" else "cost"] = data.pop(score)
                        elif invalid == "nan":
                            data[score] = float("nan")
                        else:
                            data["bateria"] = 1000
                        s.decide_manager(101)
                        self.assertFalse(next(iter(s.manager.subastas_activas.values())).propuestas)
                        s.decide_manager(105)
                        self.assertFalse(s.manager.adjudicaciones_contrato)

    def test_b_and_c_real_discovery_starts_cfp_without_direct_assignment(self):
        for cls, letter in ((EquipoB, "B"), (EquipoC, "C")):
            for kind in ("hielo", "restos"):
                with self.subTest(team=letter, task=kind):
                    s, workers = resource_round(cls, letter, kind)
                    s.sim.unidades_por_id[s.manager_id].pos = s.target
                    # Provide only locally visible addresses through real perception.
                    for uid in workers:
                        s.sim.unidades_por_id[uid].pos = s.pos(10, 10) if kind == "restos" else s.pos(18, 18)
                    for tick in (100, 106, 112):
                        s.decide_manager(tick)
                        if any(m["datos"].get("performative") == "CFP"
                               for uid in workers for m in s.sim.unidades_por_id[uid].bandeja_mensajes):
                            break
                    self.assertTrue(any(m["datos"].get("performative") == "CFP"
                                        for uid in workers for m in s.sim.unidades_por_id[uid].bandeja_mensajes))
                    self.assertFalse(s.manager.adjudicaciones_contrato)

    def test_candidate_selection_is_bounded_and_ignores_stale_contacts(self):
        for cls, letter in TEAMS:
            for kind in ("hielo", "restos"):
                with self.subTest(team=letter, task=kind):
                    s, workers = resource_round(cls, letter, kind)
                    stale = s.manager.contactos_rovers[workers[1]]
                    s.manager.contactos_rovers[workers[1]] = (*stale[:3], 50)
                    for suffix in (7, 8, 9):
                        uid = f"{letter}_rover_{suffix}"
                        peer = make_world(make_unit(uid, pos=s.worker.pos,
                                                    bateria=s.worker.bateria)).unidades[0]
                        s.sim.unidades.append(peer)
                        s.sim.unidades_por_id[uid] = peer
                        s.manager.contactos_rovers[uid] = (peer.pos, peer.bateria, peer.estado, 100)
                    self.assertTrue(s.start_auction())
                    sub = next(iter(s.manager.subastas_activas.values()))
                    self.assertEqual(len(sub.candidatos_enviados), 2)
                    self.assertNotIn(workers[1], sub.candidatos_enviados)
                    self.assertEqual(sub.candidatos_enviados, [workers[0], f"{letter}_rover_7"])

    def test_distinct_same_tick_tasks_preserve_both_rounds(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s, _ = resource_round(cls, letter, "hielo")
                self.assertTrue(s.start_auction())
                original = next(iter(s.manager.subastas_activas))
                target = s.pos(21, 20)
                s.data = dict(s.data)
                if letter == "C":
                    s.data["lote"] = [{"pos": target, "cantidad": 3}]
                s.data["pos"] = s.target = target
                self.assertTrue(s.start_auction())
                self.assertEqual(len(s.manager.subastas_activas), 2)
                self.assertIn(original, s.manager.subastas_activas)


if __name__ == "__main__":
    unittest.main()
