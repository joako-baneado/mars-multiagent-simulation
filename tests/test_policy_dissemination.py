"""Paid, bounded policy delivery to non-council members through the public API."""

import copy
from collections import Counter
from dataclasses import asdict
import unittest

from simulador import UnidadSim
from tests.fixtures import InstrumentedAPI, make_unit
from tests.test_governance import GovernanceWorld, TEAMS


class PolicyAPI(InstrumentedAPI):
    def __init__(self, world, sender):
        super().__init__(world.sim, sender)
        self.world, self.sender = world, sender

    def enviar_mensaje(self, destination, subject, data):
        before = self.world.sim.stats_equipo[self.world.letter]["bateria_usada"]
        result = super().enviar_mensaje(destination, subject, data)
        content = data.get("content", {})
        self.world.frames.append({"tick": self.world.sim.tick_count, "sender": self.sender,
            "destination": destination, "data": copy.deepcopy(data), "result": result,
            "energy": self.world.sim.stats_equipo[self.world.letter]["bateria_usada"] - before})
        if result and self.world.partition and self.world.partition(self.sender, destination):
            inbox = self.world.unit(destination).bandeja_mensajes
            if inbox and inbox[-1]["datos"] is data:
                inbox.pop()
        return result


class PolicyWorld(GovernanceWorld):
    def __init__(self, cls, letter="A"):
        super().__init__(cls, letter)
        for role, count in (("rover", 30), ("expl", 15), ("rec", 5)):
            for index in range(count):
                uid = f"{letter}_{role}_{index}"
                if uid in self.sim.unidades_por_id:
                    continue
                kind = "rover" if role == "rover" else "dron_explorador" if role == "expl" else "dron_recarga"
                view = make_unit(uid, tipo=kind, pos=self.base,
                    capacidad=5 if role == "rover" else 0, carga_recarga=1 if role == "rec" else 0)
                unit = UnidadSim(**asdict(view), prev_pos=view.pos)
                self.sim.unidades.append(unit)
                self.sim.unidades_por_id[uid] = unit
        self.all_ids = tuple(self.sim.unidades_por_id)

    def step(self, uid, tick):
        self.sim.tick_count = tick
        unit = self.unit(uid)
        if unit.estado != "muerto":
            return self.team.decidir_unidad(self.view(uid), self.sim._construir_percepcion(unit),
                                            PolicyAPI(self, uid))

    def run(self, first, last, only=None):
        super().run(first, last, only or self.all_ids)

    def policy_frames(self):
        return [f for f in self.frames if f["data"].get("ontology") == self.team._ontologia_difusion]

    def deliver(self, sender, destination, payload, tick):
        self.sim.tick_count = tick
        mem = self.memory(sender)
        mem.saldo_auxilio = self.unit(sender).bateria
        return self.team._enviar_acl(PolicyAPI(self, sender), mem, destination, "INFORM",
            self.team._ontologia_difusion, "policy-test", copy.deepcopy(payload))


class PolicyDisseminationTests(unittest.TestCase):
    def test_all_fifty_members_and_roles_adopt_through_paid_messages(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = PolicyWorld(cls)
                s.run(1, 90)
                # Isolate dissemination of one version from the next election's rollout.
                s.memory(s.members[0]).gobierno["proxima_eleccion"] = 10000
                s.run(91, 160)
                latest = s.elected()[-1]
                version = (*latest["term"], latest["ronda"])
                self.assertEqual({s.memory(uid).gobierno["version"] for uid in s.all_ids}, {version})
                for uid in s.all_ids:
                    self.assertEqual(s.memory(uid).politica_actual.value, latest["ganadora"])
                    d = s.memory(uid).gobierno["difusion"]
                    self.assertIsNotNone(d["certificado"])
                    self.assertLessEqual(d["adoptado_tick"] - d["certificado"]["emitido_tick"], 100)
                frames = s.policy_frames()
                self.assertTrue(any(f["result"] and f["energy"] == 1 for f in frames))
                counts = Counter((f["sender"], f["tick"]) for f in frames)
                self.assertLessEqual(max(counts.values()), 1)

    def test_partition_uses_safe_policy_and_recovers_without_free_adoption(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = PolicyWorld(cls)
                isolated = "A_rover_29"
                s.partition = lambda a, b: isolated in (a, b)
                s.run(1, 120)
                mem = s.memory(isolated)
                self.assertIsNone(mem.gobierno["version"])
                safe = tuple(s.team._tipo_politica_gobierno)[s.team._indices_gobierno[1]]
                self.assertEqual(mem.politica_actual, safe)
                s.partition = None
                s.run(121, 160)
                self.assertIsNotNone(mem.gobierno["version"])
                self.assertTrue(any(f["result"] and f["destination"] == isolated
                                    and f["tick"] > 120 for f in s.frames))

    def test_late_joiner_queries_replicas_after_primary_death(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = PolicyWorld(cls)
                late = "A_rover_29"
                s.run(1, 90, [uid for uid in s.all_ids if uid != late])
                s.unit(late).bandeja_mensajes.clear()  # Absent unit missed earlier deliveries.
                s.kill(s.members[0])
                s.run(91, 150)
                self.assertIsNotNone(s.memory(late).gobierno["version"])
                self.assertTrue(any(f["destination"] == late and f["sender"] != s.members[0]
                                    and f["tick"] >= 91 and f["result"] for f in s.policy_frames()))

    def test_old_certificates_and_duplicates_never_refresh_expiry_or_roll_back(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = PolicyWorld(cls)
                s.run(1, 100)
                peer = "A_rover_29"
                mem = s.memory(peer)
                old = copy.deepcopy(mem.gobierno["difusion"]["certificado"])
                adopted = mem.gobierno["difusion"]["adoptado_tick"]
                payload = {"evento": "POLITICA", "emitido_tick": 102, "saltos": 1, "certificado": old}
                s.deliver(s.members[1], peer, payload, 102)
                s.step(peer, 102)
                self.assertEqual(mem.gobierno["difusion"]["adoptado_tick"], adopted)
                s.run(103, 150)
                current = mem.gobierno["version"]
                payload["emitido_tick"] = 152
                s.deliver(s.members[1], peer, payload, 152)
                s.step(peer, 152)
                self.assertEqual(mem.gobierno["version"], current)
                authority = {"term": (mem.gobierno["autoridad"]["term"][0] + 1, s.members[1]),
                             "emitido_tick": 154, "hasta": 218}
                s.send(s.members[1], peer, {"evento": "AUTORIDAD", "autoridad": authority,
                       "emitido_tick": 154}, 154)
                s.step(peer, 154)
                payload["emitido_tick"] = 156
                s.deliver(s.members[1], peer, payload, 156)
                s.step(peer, 156)
                self.assertEqual(mem.gobierno["autoridad"]["term"], authority["term"])
                self.assertEqual(mem.gobierno["version"], current)
                expiry = old["emitido_tick"] + s.team._ttl_politica + 1
                payload["emitido_tick"] = expiry
                self.assertIsNone(s.team._validar_certificado_politica(old, expiry))

    def test_hop_limit_and_tampered_or_foreign_certificates_are_rejected(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = PolicyWorld(cls)
                s.run(1, 100)
                target = "A_rover_29"
                mem = s.memory(target)
                certificate = copy.deepcopy(mem.gobierno["difusion"]["certificado"])
                before = mem.gobierno["version"], mem.gobierno["difusion"]["adoptado_tick"]
                perception = s.sim._construir_percepcion(s.unit(target))
                payload = {"evento": "POLITICA", "emitido_tick": 100, "saltos": 4, "certificado": certificate}
                rejected = mem.gobierno["difusion"]["rechazados"]
                s.team._recibir_politica(s.view(target), perception, mem, s.members[1], payload)
                payload["saltos"] = 1
                certificate["ganadora"] = "inventada"
                s.team._recibir_politica(s.view(target), perception, mem, s.members[1], payload)
                s.team._recibir_politica(s.view(target), perception, mem, "B_rover_1", payload)
                self.assertEqual(mem.gobierno["difusion"]["rechazados"], rejected + 3)
                self.assertEqual((mem.gobierno["version"], mem.gobierno["difusion"]["adoptado_tick"]), before)
                d = mem.gobierno["difusion"]
                d["saltos"] = 3
                self.assertIsNone(s.team._marco_politica(mem, 100))

    def test_piggyback_keeps_existing_payload_and_pays_only_one_api_message(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = PolicyWorld(cls)
                s.run(1, 90)
                sender, target = s.members[0], "A_rover_29"
                mem = s.memory(sender)
                mem.saldo_auxilio = s.unit(sender).bateria
                mem.tick_reservas = 92
                content = {"pos": (10, 10), "cantidad": 3, "tick_obs": 92}
                before = s.sim.stats_equipo["A"]["bateria_usada"]
                self.assertTrue(s.team._enviar_acl(PolicyAPI(s, sender), mem, target, "INFORM",
                    s.team._ontologia_recurso, "discovery-test", content))
                frame = s.frames[-1]
                self.assertEqual(s.sim.stats_equipo["A"]["bateria_usada"] - before, 1)
                self.assertEqual(frame["data"]["content"]["cantidad"], 3)
                self.assertIn("_politica", frame["data"]["content"])
                self.assertNotIn("_politica", content)
                s.team._enviar_acl(PolicyAPI(s, sender), mem, target, "INFORM",
                    s.team._ontologia_recurso, "discovery-duplicate", content)
                self.assertNotIn("_politica", s.frames[-1]["data"]["content"])
                self.assertLessEqual(len(mem.gobierno["difusion"]["piggy_destinos"]), 64)
                s.step(target, 92)
                self.assertEqual(s.memory(target).hielo[(10, 10)].cantidad, 3)

    def test_non_council_b_changes_weights_and_cooldowns_after_delivery(self):
        s = PolicyWorld(TEAMS[1])
        target = "A_rover_29"
        mem = s.memory(target)
        before = s.team._pesos_energia(mem)
        for uid in s.members[1:]:
            s.unit(uid).bateria = 35
        s.run(1, 130, [*s.members, target])
        self.assertEqual(mem.politica_actual.value, "AHORRO_ENERGETICO")
        self.assertNotEqual(s.team._pesos_energia(mem), before)
        mem.cooldowns.clear()
        self.assertTrue(s.team._puede_emitir(mem, ("hielo", (10, 10)), 200, 24))
        self.assertFalse(s.team._puede_emitir(mem, ("hielo", (10, 10)), 230, 24))

    def test_full_response_queue_survives_rover_cadence_and_query_priority(self):
        s = PolicyWorld(TEAMS[0])
        s.run(1, 90)
        holder = s.members[0]
        mem = s.memory(holder)
        mem.gobierno["proxima_eleccion"] = 10000
        s.unit(holder).bateria = 100  # Fixture starts the queue test with a full energy reserve.
        mem.saldo_auxilio = 100
        mem.gobierno["difusion"]["respuestas"] = []
        requesters = [uid for uid in s.all_ids if uid != holder and s.unit(uid).tipo != "dron_recarga"][:32]
        for uid in requesters:
            self.assertTrue(s.deliver(uid, holder,
                {"evento": "CONSULTA", "emitido_tick": 92, "version": None}, 92))
        s.run(92, 166, [holder])
        answered = {f["destination"] for f in s.policy_frames()
                    if f["sender"] == holder and f["tick"] >= 92
                    and f["data"]["content"].get("evento") == "POLITICA" and f["result"]}
        self.assertTrue(set(requesters) <= answered)
        self.assertLessEqual(len(mem.gobierno["difusion"]["respuestas"]), 32)

    def test_rotation_reaches_last_surviving_replica_within_bounded_cycle(self):
        # Only expl_1 retains a certificate; all earlier query destinations are dead.
        s = PolicyWorld(TEAMS[0])
        s.run(1, 90, s.members)
        holder, target = s.members[4], "A_rover_29"
        for uid in s.members:
            if uid != holder:
                s.kill(uid)
        s.unit(target).bandeja_mensajes.clear()
        # A terminal gossip replica can still answer a paid explicit query.
        s.memory(holder).gobierno["difusion"]["saltos"] = 3
        s.run(100, 296, [holder, target])
        d = s.memory(target).gobierno["difusion"]
        self.assertIsNotNone(d["certificado"])
        self.assertLessEqual(d["adoptado_tick"] - 100, 8 * 24 + 4)
        self.assertTrue(any(f["sender"] == holder and f["destination"] == target
                            and f["data"]["content"].get("evento") == "POLITICA"
                            and f["result"] for f in s.policy_frames()))

    def test_policy_expiry_and_final_phase_override_cached_results(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = PolicyWorld(cls)
                s.run(1, 100)
                target = "A_rover_29"
                mem = s.memory(target)
                expiry = mem.gobierno["difusion"]["certificado"]["emitido_tick"] + s.team._ttl_politica + 1
                s.unit(target).bandeja_mensajes.clear()
                s.step(target, expiry)
                safe = tuple(s.team._tipo_politica_gobierno)[s.team._indices_gobierno[1]]
                self.assertEqual(mem.politica_actual, safe)
                s.sim.fase_final, s.sim.tiempo_final_restante = True, 10
                s.step(target, expiry + 2)
                self.assertEqual(mem.politica_actual, tuple(s.team._tipo_politica_gobierno)[-1])


if __name__ == "__main__":
    unittest.main()
