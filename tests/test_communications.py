"""Check actual delivery, return values and energy/death edge cases."""

import unittest

from tests.fixtures import InstrumentedAPI, make_perception, make_unit, make_world


class CommunicationTests(unittest.TestCase):
    def world(self, *peers, sender=None):
        sender = sender or make_unit("A_expl_5", tipo="dron_explorador", capacidad=0)
        sim = make_world(sender, *peers)
        return sim, InstrumentedAPI(sim, sender.id)

    def test_factories_have_independent_mutable_fields(self):
        first, second = make_perception(), make_perception()
        first.hielo_visible.append((1, 2, 3))
        first.mensajes.append({"asunto": "test"})
        self.assertEqual(second.hielo_visible, [])
        self.assertEqual(second.mensajes, [])

    def test_unicast_debits_both_units_and_preserves_envelope(self):
        sim, api = self.world(make_unit())
        payload = {"performative": "INFORM", "content": {"cantidad": 3}}
        self.assertIs(api.enviar_mensaje("A_rover_5", "hielo", payload), True)
        record = api.attempts[-1]
        self.assertEqual(record.energy_used, {"A_expl_5": 0.5, "A_rover_5": 0.5})
        self.assertEqual(record.deliveries, {"A_rover_5": 1})
        self.assertEqual(sim.stats_equipo["A"]["bateria_usada"], 1.0)
        self.assertEqual(sim.unidades_por_id["A_rover_5"].bandeja_mensajes, [{
            "emisor_id": "A_expl_5", "asunto": "hielo", "datos": payload,
        }])

    def test_missing_or_dead_recipient_costs_nothing(self):
        sim, api = self.world(make_unit(estado="muerto", bateria=0.0))
        for recipient in ("missing", "A_rover_5"):
            self.assertIs(api.enviar_mensaje(recipient, "test", {}), False)
            self.assertEqual(api.attempts[-1].energy_used, {})
            self.assertEqual(api.attempts[-1].deliveries, {})
        self.assertEqual(sim.stats_equipo["A"]["bateria_usada"], 0.0)

    def test_dead_sender_cannot_send(self):
        sender = make_unit("A_expl_5", estado="muerto", bateria=0.0)
        _, api = self.world(make_unit(), sender=sender)
        self.assertIs(api.enviar_mensaje("A_rover_5", "test", {}), False)
        self.assertEqual(api.attempts[-1].energy_used, {})

    def test_self_message_charges_both_sides_as_the_engine_does(self):
        sim, api = self.world()
        self.assertIs(api.enviar_mensaje("A_expl_5", "test", {}), True)
        self.assertEqual(api.attempts[-1].energy_used, {"A_expl_5": 1.0})
        self.assertEqual(api.attempts[-1].deliveries, {"A_expl_5": 1})
        self.assertEqual(sim.stats_equipo["A"]["bateria_usada"], 1.0)

    def test_recipient_can_die_on_receipt_without_delivery(self):
        sim, api = self.world(make_unit(bateria=0.25))
        self.assertIs(api.enviar_mensaje("A_rover_5", "test", {}), True)
        self.assertEqual(api.attempts[-1].energy_used["A_rover_5"], 0.25)
        self.assertEqual(api.attempts[-1].deliveries, {})
        self.assertEqual(sim.unidades_por_id["A_rover_5"].estado, "muerto")
        self.assertEqual(next(iter(sim.restos.values())).combustible, 20)
        self.assertEqual(sim.stats_equipo["A"]["bateria_usada"], 0.75)

    def test_sender_can_die_on_send_and_message_still_arrives(self):
        sender = make_unit("A_expl_5", tipo="dron_explorador", bateria=0.25)
        sim, api = self.world(make_unit(), sender=sender)
        self.assertIs(api.enviar_mensaje("A_rover_5", "test", {}), True)
        self.assertEqual(sim.unidades_por_id[sender.id].estado, "muerto")
        self.assertEqual(next(iter(sim.restos.values())).combustible, 10)
        self.assertEqual(api.attempts[-1].deliveries, {"A_rover_5": 1})

    def test_missing_helpers_return_none_without_energy_use(self):
        _, api = self.world()
        self.assertIsNone(api.enviar_a_recargador_cercano("test", {}))
        self.assertIsNone(api.enviar_a_rover_ocioso_cercano("test", {}))
        self.assertEqual(api.enviar_a_aliados_cercanos(8, "test", {}), 0)
        self.assertTrue(all(not attempt.energy_used for attempt in api.attempts))

    def test_recharger_helper_prefers_loaded_then_nearest(self):
        peers = [
            make_unit("A_rec_1", tipo="dron_recarga", pos=(20, 20), carga_recarga=0),
            make_unit("A_rec_2", tipo="dron_recarga", pos=(25, 25), carga_recarga=1),
            make_unit("A_rec_3", tipo="dron_recarga", pos=(22, 22), carga_recarga=1),
            make_unit("B_rec_1", tipo="dron_recarga", pos=(20, 20), carga_recarga=1),
        ]
        _, api = self.world(*peers)
        self.assertEqual(api.enviar_a_recargador_cercano("test", {}), "A_rec_3")
        self.assertEqual(api.attempts[-1].deliveries, {"A_rec_3": 1})

    def test_rover_helper_prefers_empty_and_uses_pos_ref(self):
        _, api = self.world(
            make_unit("A_rover_1", carga=1, pos=(20, 20)),
            make_unit("A_rover_2", pos=(25, 25)),
            make_unit("A_rover_3", pos=(40, 40)),
            make_unit("A_rover_4", estado="esperando_recarga", pos=(40, 40)),
        )
        recipient = api.enviar_a_rover_ocioso_cercano("test", {}, pos_ref=(40, 40))
        self.assertEqual(recipient, "A_rover_3")

    def test_multicast_is_selective_and_charges_per_recipient(self):
        sim, api = self.world(
            make_unit("A_rover_1", pos=(21, 20)),
            make_unit("A_rover_2", pos=(22, 20)),
            make_unit("A_rover_3", pos=(23, 20)),
            make_unit("A_rover_4", pos=(40, 40)),
            make_unit("B_rover_1", pos=(20, 20)),
        )
        self.assertEqual(api.enviar_a_aliados_cercanos(3, "test", {}, max_dest=2), 2)
        self.assertEqual(api.attempts[-1].deliveries, {"A_rover_1": 1, "A_rover_2": 1})
        self.assertEqual(api.attempts[-1].energy_used["A_expl_5"], 1.0)
        self.assertEqual(sim.stats_equipo["A"]["bateria_usada"], 2.0)

    def test_multicast_stops_at_sender_energy_guard(self):
        sender = make_unit("A_expl_5", bateria=1.0)
        _, api = self.world(
            make_unit("A_rover_1"), make_unit("A_rover_2"), sender=sender,
        )
        self.assertEqual(api.enviar_a_aliados_cercanos(3, "test", {}, max_dest=2), 1)
        self.assertEqual(api.attempts[-1].energy_used[sender.id], 0.5)
