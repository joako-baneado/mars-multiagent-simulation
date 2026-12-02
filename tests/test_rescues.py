"""Rescue reliability, correlation and energy budgets for all four factions."""

import copy
import unittest

from equipoA import EquipoA
from equipoB import EquipoB
from equipoC import EquipoC
from equipoD import EquipoD
from tests.fixtures import InstrumentedAPI
from tests.rescue_fixtures import LostAgreeAPI, RescueScenario


TEAMS = ((EquipoA, "A"), (EquipoB, "B"), (EquipoC, "C"), (EquipoD, "D"))


class RescueTests(unittest.TestCase):
    def test_missing_recipient_does_not_lock_retries(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = RescueScenario(cls, letter, with_drone=False)
                for tick in (100, 140, 200):
                    s.step(s.rover_id, tick)
                self.assertEqual(len(s.helper_attempts()), 3)
                self.assertEqual(s.memory(s.rover_id).auxilio["estado"], "pendiente")
                self.assertEqual(s.unit(s.rover_id).bateria, 20)

    def test_later_recipient_is_contacted_and_real_charge_restores_rover(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = RescueScenario(cls, letter, with_drone=False)
                s.step(s.rover_id, 100)
                s.add_drone()
                s.step(s.rover_id, 124)
                s.step(s.drone_id, 125, apply=True)
                s.step(s.rover_id, 126)
                self.assertEqual(s.memory(s.rover_id).auxilio["estado"], "confirmado")
                self.assertEqual(s.step(s.drone_id, 127, apply=True)[0], "recargar_aliado")
                s.step(s.rover_id, 128)
                self.assertFalse(s.memory(s.rover_id).auxilio)
                self.assertEqual(s.unit(s.rover_id).bateria, 100)
                self.assertEqual(s.step(s.drone_id, 129)[0], "recargar_en_base")

    def test_waiting_for_ack_times_out_and_retries_after_cooldown(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = RescueScenario(cls, letter)
                s.step(s.rover_id, 100)
                first = s.memory(s.rover_id).auxilio["conversation_id"]
                s.step(s.rover_id, 118)
                self.assertEqual(len(s.helper_attempts()), 1)
                s.step(s.rover_id, 124)
                self.assertEqual(len(s.helper_attempts()), 2)
                self.assertNotEqual(first, s.memory(s.rover_id).auxilio["conversation_id"])

    def test_lost_ack_rebinds_same_mission_without_extending_it(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = RescueScenario(cls, letter)
                s.step(s.rover_id, 100)
                s.step(s.drone_id, 101, api_class=LostAgreeAPI)
                deadline = s.memory(s.drone_id).rescate_actual["hasta"]
                s.step(s.rover_id, 124)
                second = s.memory(s.rover_id).auxilio["conversation_id"]
                s.step(s.drone_id, 125)
                s.step(s.rover_id, 126)
                self.assertEqual(s.memory(s.rover_id).auxilio["estado"], "confirmado")
                mission = s.memory(s.drone_id).rescate_actual
                self.assertEqual(mission["conversation_id"], second)
                self.assertEqual(mission["hasta"], deadline)

    def test_duplicate_ack_does_not_extend_confirmed_wait(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = RescueScenario(cls, letter)
                s.step(s.rover_id, 100)
                s.step(s.drone_id, 101)
                ack = copy.deepcopy(next(m for m in s.unit(s.rover_id).bandeja_mensajes
                                              if m["datos"]["performative"] == "AGREE"))
                s.step(s.rover_id, 102)
                deadline = s.memory(s.rover_id).auxilio["hasta"]
                # Even a later declared deadline cannot renew an already accepted ACK.
                ack["datos"]["content"]["vence_rescate"] += 4
                InstrumentedAPI(s.sim, s.drone_id).enviar_mensaje(
                    s.rover_id, ack["asunto"], ack["datos"],
                )
                s.step(s.rover_id, 106)
                self.assertEqual(s.memory(s.rover_id).auxilio["hasta"], deadline)

    def test_wrong_attempt_incident_or_sender_cannot_confirm(self):
        for cls, letter in TEAMS:
            for field in ("conversation_id", "incidente", "emisor_id"):
                with self.subTest(team=letter, field=field):
                    s = RescueScenario(cls, letter)
                    s.step(s.rover_id, 100)
                    s.step(s.drone_id, 101)
                    ack = next(m for m in s.unit(s.rover_id).bandeja_mensajes
                               if m["datos"]["performative"] == "AGREE")
                    if field == "conversation_id":
                        ack["datos"][field] = "old-attempt"
                    elif field == "incidente":
                        ack["datos"]["content"][field] = "old-incident"
                    else:
                        ack[field] = letter + "_rec_99"
                    s.step(s.rover_id, 102)
                    self.assertEqual(s.memory(s.rover_id).auxilio["estado"], "esperando_agree")

    def test_busy_drone_rejects_second_rover_without_replacing_first(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = RescueScenario(cls, letter)
                second = letter + "_rover_6"
                s.add_rover(second)
                s.step(s.rover_id, 100)
                s.step(second, 100)
                s.step(s.drone_id, 101)
                self.assertEqual(s.memory(s.drone_id).rescate_actual["rover_id"], s.rover_id)
                s.step(second, 102)
                self.assertEqual(s.memory(second).auxilio["estado"], "pendiente")
                self.assertEqual(s.memory(second).auxilio["motivo"], "failure")

    def test_infeasible_rescue_is_not_accepted(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = RescueScenario(cls, letter, drone_battery=70)
                s.unit(s.rover_id).pos = s.pos(40, 30)
                s.step(s.rover_id, 100)
                s.step(s.drone_id, 101)
                self.assertIsNone(s.memory(s.drone_id).rescate_actual)
                s.step(s.rover_id, 102)
                self.assertEqual(s.memory(s.rover_id).auxilio["estado"], "pendiente")

    def test_explicit_busy_reply_routes_next_attempt_to_known_alternative(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = RescueScenario(cls, letter)
                if hasattr(s.team, "disable_cnp"):
                    s.team.disable_cnp = True  # Exercise REQUEST, CNP is tested separately.
                other_rover = letter + "_rover_6"
                other_drone = letter + "_rec_6"
                s.add_rover(other_rover)
                s.add_drone(other_drone, pos=s.pos(7, 1))
                s.step(other_rover, 100)
                s.step(s.drone_id, 101)
                s.step(s.rover_id, 102)
                s.step(s.drone_id, 103)
                s.step(s.rover_id, 104)
                self.assertEqual(s.memory(s.rover_id).auxilio["estado"], "pendiente")
                s.step(s.rover_id, 126)
                s.step(other_drone, 127)
                s.step(s.rover_id, 128)
                aux = s.memory(s.rover_id).auxilio
                self.assertEqual(aux["estado"], "confirmado")
                self.assertEqual(aux["rescatador"], other_drone)
                self.assertEqual(aux["envios"], 2)
                self.assertEqual(len(s.helper_attempts()), 1)

    def test_duplicate_request_does_not_dispatch_or_ack_twice(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = RescueScenario(cls, letter)
                s.step(s.rover_id, 100)
                request = copy.deepcopy(s.unit(s.drone_id).bandeja_mensajes[-1])
                s.step(s.drone_id, 101)
                self.assertEqual(sum(m["datos"]["performative"] == "AGREE"
                                     for m in s.unit(s.rover_id).bandeja_mensajes), 1)
                InstrumentedAPI(s.sim, s.rover_id).enviar_mensaje(
                    s.drone_id, request["asunto"], request["datos"],
                )
                s.step(s.drone_id, 103)
                self.assertEqual(sum(m["datos"]["performative"] == "AGREE"
                                     for m in s.unit(s.rover_id).bandeja_mensajes), 1)
                self.assertEqual(s.memory(s.drone_id).rescate_actual["agree_tick"], 101)

    def test_stale_failure_does_not_cancel_current_confirmation(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = RescueScenario(cls, letter)
                s.step(s.rover_id, 100)
                s.step(s.drone_id, 101)
                s.step(s.rover_id, 102)
                aux = s.memory(s.rover_id).auxilio
                payload = {
                    "performative": "FAILURE", "sender": s.drone_id,
                    "conversation_id": "old-attempt", "ontology": s.team._ontologia_auxilio,
                    "content": {"rover_id": s.rover_id, "incidente": aux["incidente"]},
                }
                InstrumentedAPI(s.sim, s.drone_id).enviar_mensaje(s.rover_id, "failure", payload)
                s.step(s.rover_id, 104)
                self.assertEqual(s.memory(s.rover_id).auxilio["estado"], "confirmado")

    def test_expired_request_does_not_create_a_mission(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = RescueScenario(cls, letter)
                s.step(s.rover_id, 100)
                s.step(s.drone_id, 221)
                self.assertIsNone(s.memory(s.drone_id).rescate_actual)

    def test_failed_ack_send_does_not_leave_an_orphan_mission(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = RescueScenario(cls, letter)
                s.step(s.rover_id, 100)
                s.sim._matar_unidad(s.unit(s.rover_id))
                s.step(s.drone_id, 101)
                self.assertIsNone(s.memory(s.drone_id).rescate_actual)

    def test_reply_batch_preserves_critical_drone_energy(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = RescueScenario(cls, letter, drone_battery=5)
                rovers = [s.rover_id]
                for index in range(6, 11):
                    uid = letter + "_rover_" + str(index)
                    s.add_rover(uid)
                    rovers.append(uid)
                for uid in rovers:
                    s.step(uid, 100)
                self.assertEqual(s.unit(s.drone_id).bateria, 2)
                s.step(s.drone_id, 101)
                self.assertEqual(s.unit(s.drone_id).bateria, 1.5)
                self.assertNotEqual(s.unit(s.drone_id).estado, "muerto")

    def test_cnp_recipient_failure_releases_the_requester(self):
        for cls, letter in TEAMS:
            if letter == "B":
                continue
            with self.subTest(team=letter):
                s = RescueScenario(cls, letter)
                other = letter + "_rec_6"
                s.add_drone(other, pos=s.pos(2, 1))
                s.unit(s.rover_id).carga = 2
                s.step(s.rover_id, 100)
                s.step(s.drone_id, 101)
                s.step(other, 101)
                s.step(s.rover_id, 102)
                peer = s.memory(s.rover_id).auxilio["rescatador"]
                s.unit(peer).bateria = 20
                s.step(peer, 103)
                s.step(s.rover_id, 104)
                self.assertEqual(s.memory(s.rover_id).auxilio["estado"], "pendiente")

    def test_visible_death_and_remote_silence_both_release_confirmation(self):
        for cls, letter in TEAMS:
            for visible in (True, False):
                with self.subTest(team=letter, visible=visible):
                    s = RescueScenario(cls, letter)
                    s.step(s.rover_id, 100)
                    s.step(s.drone_id, 101)
                    s.step(s.rover_id, 102)
                    if not visible:
                        s.unit(s.drone_id).pos = s.pos(40, 30)
                    deadline = s.memory(s.rover_id).auxilio["hasta"]
                    s.sim._matar_unidad(s.unit(s.drone_id))
                    s.step(s.rover_id, 104 if visible else deadline + 1)
                    self.assertEqual(s.memory(s.rover_id).auxilio["estado"], "pendiente")

    def test_six_successful_requests_cap_real_sender_energy_at_three_percent(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = RescueScenario(cls, letter)
                for tick in range(100, 341, 24):
                    s.step(s.rover_id, tick)
                self.assertEqual(len(s.helper_attempts()), 6)
                self.assertEqual(s.memory(s.rover_id).auxilio["estado"], "sin_presupuesto")
                self.assertEqual(s.unit(s.rover_id).bateria, 17)
                self.assertEqual(s.sim.stats_equipo[letter]["bateria_usada"], 6)

    def test_critical_energy_does_not_trigger_a_lethal_request(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = RescueScenario(cls, letter, battery=1.5)
                s.step(s.rover_id, 100)
                self.assertFalse(s.helper_attempts())
                self.assertEqual(s.unit(s.rover_id).bateria, 1.5)

    def test_cnp_winner_confirms_matching_request_and_spends_four_sends(self):
        for cls, letter in TEAMS:
            if letter == "B":
                continue  # No CNP in B until its separate implementation plan.
            with self.subTest(team=letter):
                s = RescueScenario(cls, letter)
                other = letter + "_rec_6"
                s.add_drone(other, pos=s.pos(2, 1))
                s.unit(s.rover_id).carga = 2
                s.step(s.rover_id, 100)
                aux = s.memory(s.rover_id).auxilio
                self.assertEqual(aux["envios"], 2)
                s.step(s.drone_id, 101)
                s.step(other, 101)
                s.step(s.rover_id, 102)
                peer = s.memory(s.rover_id).auxilio["rescatador"]
                self.assertIn(peer, (s.drone_id, other))
                s.step(peer, 103)
                s.step(s.rover_id, 104)
                aux = s.memory(s.rover_id).auxilio
                self.assertEqual(aux["estado"], "confirmado")
                self.assertEqual(aux["envios"], 4)
                self.assertEqual(s.sim.stats_equipo[letter]["bateria_usada"], 9)
