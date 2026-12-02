"""Real paid ballots, failure recovery and reconstructable social choice."""

import copy
from dataclasses import fields
import unittest

from equipoA import EquipoA
from equipoB import EquipoB, PoliticaRavager
from equipoC import EquipoC
from equipoD import EquipoD
from equipo_base import UnidadVista
from simulador import BASES_EQUIPO
from tests.fixtures import InstrumentedAPI, make_unit, make_world


TEAMS = (EquipoA, EquipoB, EquipoC, EquipoD)


class GovernanceAPI(InstrumentedAPI):
    def __init__(self, world, sender):
        super().__init__(world.sim, sender)
        self.world, self.sender = world, sender

    def enviar_mensaje(self, destination, subject, data):
        result = super().enviar_mensaje(destination, subject, data)
        if data.get("ontology") == self.world.team._ontologia_gobierno:
            self.world.frames.append({"tick": self.world.sim.tick_count, "sender": self.sender,
                "destination": destination, "data": copy.deepcopy(data), "result": result})
            if result and self.world.partition and self.world.partition(self.sender, destination):
                inbox = self.world.sim.unidades_por_id[destination].bandeja_mensajes
                if inbox and inbox[-1]["datos"] is data:
                    inbox.pop()  # Loss after real sender and recipient charges.
        return result


class GovernanceWorld:
    def __init__(self, cls, letter="A"):
        self.team = cls()
        self.letter = letter
        self.base = BASES_EQUIPO[letter]
        self.team.inicializar(letter, self.base, (60, 45))
        self.members = self.team._consejo_gobierno()
        views = []
        for i, uid in enumerate(self.members):
            role = "dron_explorador" if "_expl_" in uid else "dron_recarga" if "_rec_" in uid else "rover"
            x, y = (25, 20) if i == 0 else (2, 2)
            bx, by = self.base
            pos = (bx + (x if bx == 0 else -x), by + (y if by == 0 else -y))
            views.append(make_unit(uid, tipo=role, pos=pos, capacidad=5 if role == "rover" else 0,
                                   carga_recarga=1 if role == "dron_recarga" else 0))
        self.sim = make_world(*views)
        self.sim.hielo, self.sim.tormentas = {}, []
        self.sim.fase_final, self.sim.tiempo_final_restante = False, 0
        self.sim.tiempo_sim = 0
        self.sim.huellas_rovers, self.sim.restos_consumidos = [], []
        self.frames, self.partition = [], None

    def unit(self, uid):
        return self.sim.unidades_por_id[uid]

    def view(self, uid):
        unit = self.unit(uid)
        return UnidadVista(**{f.name: getattr(unit, f.name) for f in fields(UnidadVista)})

    def memory(self, uid):
        return self.team._obtener_memoria(self.view(uid))

    def step(self, uid, tick):
        self.sim.tick_count = tick
        unit = self.unit(uid)
        if unit.estado != "muerto":
            # Focus on coordination: physical moves are not applied; API debits are real.
            return self.team.decidir_unidad(self.view(uid), self.sim._construir_percepcion(unit),
                                            GovernanceAPI(self, uid))

    def run(self, first, last, only=None):
        for tick in range(first, last + 1):
            for uid in only or self.members:
                if self.unit(uid).tipo == "rover" and tick % 2:
                    continue
                self.step(uid, tick)

    def kill(self, uid):
        self.sim._matar_unidad(self.unit(uid))

    def elected(self):
        return [t for t in self.team._historial_gobierno_eval if t["estado"] == "elegida"]

    def send(self, sender, destination, data, tick, ontology=None):
        self.sim.tick_count = tick
        memory = self.memory(sender)
        memory.saldo_auxilio = self.unit(sender).bateria
        return self.team._enviar_acl(GovernanceAPI(self, sender), memory, destination, "INFORM",
            ontology or self.team._ontologia_gobierno, "test-frame", copy.deepcopy(data))


class GovernanceTests(unittest.TestCase):
    def test_dead_primary_before_first_round_does_not_prevent_real_elections(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = GovernanceWorld(cls)
                s.kill(s.members[0])
                s.run(1, 150)
                self.assertTrue(s.elected())
                for trace in s.elected():
                    self.assertNotEqual(trace["lider"], s.members[0])
                    self.assertGreaterEqual(trace["quorum"], 2)
                    ids = [v["votante"] for v in trace["boletas"]]
                    self.assertEqual(len(ids), len(set(ids)))
                    delivered = {(f["sender"], f["data"]["content"].get("ronda"),
                                  f["data"]["content"].get("fase")) for f in s.frames
                                 if f["result"] and f["data"]["content"]["evento"] == "BOLETA"}
                    for vote in trace["boletas"]:
                        if vote["votante"] != trace["lider"]:
                            self.assertIn((vote["votante"], trace["ronda"], trace["fase"]), delivered)
                self.assertGreater(s.sim.stats_equipo["A"]["bateria_usada"], 0)

    def test_leader_death_after_election_recovers_with_a_new_term(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = GovernanceWorld(cls)
                s.run(1, 90)
                self.assertTrue(s.elected())
                first = s.elected()[0]
                s.kill(first["lider"])
                s.run(91, 250)
                later = [t for t in s.elected() if t["tick"] > 90 and t["lider"] != first["lider"]]
                self.assertTrue(later)
                self.assertGreater(later[0]["term"][0], first["term"][0])

    def test_missing_representatives_use_surviving_roles_without_inventing_votes(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = GovernanceWorld(cls)
                for uid in (s.members[1], s.members[3], s.members[6]):
                    s.kill(uid)
                s.run(1, 100)
                self.assertTrue(s.elected())
                votes = s.elected()[0]["boletas"]
                self.assertIn(s.members[4], [v["votante"] for v in votes])
                self.assertNotIn("seguridad", [v["rol"] for v in votes])
                self.assertTrue(all(s.unit(v["votante"]).estado != "muerto" for v in votes))

    def test_no_quorum_keeps_previous_policy_and_records_the_failed_round(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = GovernanceWorld(cls)
                for uid in s.members[1:]:
                    s.kill(uid)
                initial = s.memory(s.members[0]).politica_actual
                s.run(1, 90)  # P10 enters safe fallback after tick 96 without a certificate.
                self.assertFalse(s.elected())
                self.assertEqual(s.memory(s.members[0]).politica_actual, initial)
                self.assertTrue(s.team._historial_gobierno_eval)
                self.assertTrue(all(t["quorum"] == 1 for t in s.team._historial_gobierno_eval))

    def test_partitioned_authorities_converge_after_delivery_is_restored(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = GovernanceWorld(cls)
                group = {s.members[i] for i in (0, 2, 3)}
                s.partition = lambda a, b: (a in group) != (b in group)
                s.run(1, 95)
                leaders = {t["lider"] for t in s.elected()}
                self.assertGreaterEqual(len(leaders), 2)
                s.partition = None
                s.run(96, 140)
                known = {s.memory(uid).gobierno["autoridad"]["term"][1] for uid in s.members}
                self.assertEqual(known, {s.members[0]})

    def test_b_elects_energy_saving_and_changes_real_weights_and_message_cooldown(self):
        s = GovernanceWorld(EquipoB)
        for uid in s.members[1:]:
            s.unit(uid).bateria = 35
        primary = s.memory(s.members[0])
        before = s.team._pesos_energia(primary)
        s.run(1, 80)
        self.assertTrue(s.elected())
        self.assertEqual(primary.politica_actual, PoliticaRavager.AHORRO_ENERGETICO)
        self.assertNotEqual(s.team._pesos_energia(primary), before)
        key = ("hielo", (10, 10))
        primary.cooldowns.clear()
        self.assertTrue(s.team._puede_emitir(primary, key, 100, 24))
        self.assertFalse(s.team._puede_emitir(primary, key, 130, 24))
        untouched = s.team._obtener_memoria(make_unit("A_rover_5"))
        self.assertEqual(untouched.politica_actual, PoliticaRavager.EXPANSION_AGRESIVA)
        self.assertTrue(s.team._puede_emitir(untouched, key, 100, 24))
        self.assertTrue(s.team._puede_emitir(untouched, key, 130, 24))

    def test_condorcet_cycles_and_ties_have_deterministic_reconstructable_results(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = GovernanceWorld(cls)
                p = tuple(v.value for v in s.team._tipo_politica_gobierno)
                profiles = ([p[0], p[1], p[2], p[3]], [p[1], p[2], p[0], p[3]],
                            [p[2], p[0], p[1], p[3]])
                votes = {role: {"ranking": rank, "aprobadas": rank[:2],
                               "evidencia": {"bateria": 100, "tormentas": 0}}
                         for role, rank in zip(("moderacion", "logistica", "seguridad"), profiles)}
                result = s.team._resolver_gobierno(votes)
                self.assertIsNone(result["condorcet"])
                self.assertEqual(result["ganadora"], p[0])
                self.assertEqual(result["copeland"][p[0]], result["copeland"][p[1]])
                self.assertEqual(s.team._resolver_gobierno(votes), result)

    def test_a_uses_two_actual_ballot_rounds_and_other_teams_use_one(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = GovernanceWorld(cls)
                s.run(1, 90)
                self.assertTrue(s.elected())
                trace = s.elected()[0]
                self.assertEqual(trace["fase"], 2 if cls is EquipoA else 1)
                if cls is EquipoA:
                    self.assertGreaterEqual(len(trace["primera_fase"]), 2)
                    self.assertTrue(any(f["data"]["content"]["evento"] == "BOLETA"
                                        and f["data"]["content"]["fase"] == 2 for f in s.frames))

    def test_results_are_recomputed_and_legacy_epoch_piggyback_is_ignored(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = GovernanceWorld(cls)
                s.run(1, 80)
                peer = s.members[2]
                memory = s.memory(peer)
                before = memory.politica_actual, memory.gobierno["version"]
                policies = tuple(v.value for v in s.team._tipo_politica_gobierno)
                wrong = next(p for p in policies if p != memory.politica_actual.value)
                self.assertTrue(s.send(s.members[1], peer,
                    {"_gov": {"politica": wrong, "epoch": 999999}}, 82, "resource-discovery"))
                s.step(peer, 82)
                self.assertEqual((memory.politica_actual, memory.gobierno["version"]), before)
                frame = next(f for f in s.frames if f["data"]["content"]["evento"] == "RESULTADO")
                data = copy.deepcopy(frame["data"]["content"])
                data["ganadora"] = wrong
                s.send(s.members[0], peer, data, 84)
                s.step(peer, 84)
                self.assertEqual((memory.politica_actual, memory.gobierno["version"]), before)

    def test_delayed_moderator_discards_expired_evidence(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = GovernanceWorld(cls)
                s.run(1, 58)
                s.step(s.members[0], 94)
                self.assertFalse(s.elected())
                self.assertEqual(s.team._historial_gobierno_eval[-1]["estado"], "sin_quorum")

    def test_ballot_validation_rejects_duplicates_stale_and_wrong_sources(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = GovernanceWorld(cls)
                s.run(1, 52)
                leader, voter = s.members[:2]
                memory = s.memory(leader)
                election = memory.gobierno["eleccion"]
                original = copy.deepcopy(election["boletas"][voter])
                validate = lambda v, uid=voter: s.team._validar_boleta(
                    v, uid, election["ronda"], election["fase"], leader, 54)
                self.assertIsNotNone(validate(original))
                self.assertIsNone(validate(original, s.members[2]))
                for field, value in (("ranking", [original["ranking"][0]] * 4),
                                     ("ronda", -1), ("fase", True)):
                    bad = copy.deepcopy(original)
                    bad[field] = value
                    self.assertIsNone(validate(bad))
                for field, value in (("tick_obs", 0), ("bateria", float("nan")),
                                     ("tormentas", 17)):
                    bad = copy.deepcopy(original)
                    bad["evidencia"][field] = value
                    self.assertIsNone(validate(bad))
                payload = {"evento": "BOLETA", "autoridad": memory.gobierno["autoridad"],
                           "emitido_tick": 54, "ronda": election["ronda"],
                           "fase": election["fase"], "voto": original}
                before = copy.deepcopy(election["boletas"])
                payload["voto"]["ranking"].reverse()
                self.assertTrue(s.send(voter, leader, payload, 54))
                s.step(leader, 54)
                self.assertEqual(election["boletas"], before)

    def test_final_phase_cannot_be_overridden_by_valid_result(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = GovernanceWorld(cls)
                s.run(1, 80)
                frame = next(f for f in s.frames if f["data"]["content"]["evento"] == "RESULTADO")
                s.sim.fase_final = True
                s.sim.tiempo_final_restante = 10
                peer = s.members[2]
                s.send(s.members[0], peer, frame["data"]["content"], 82)
                s.step(peer, 82)
                self.assertEqual(s.memory(peer).politica_actual, tuple(s.team._tipo_politica_gobierno)[-1])

    def test_version_order_and_old_lease_cannot_rollback_new_authority(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = GovernanceWorld(cls)
                s.run(1, 80)
                mem = s.memory(s.members[2])
                g = mem.gobierno
                old = copy.deepcopy(g["autoridad"])
                renewed = dict(old, emitido_tick=82, hasta=146)
                self.assertTrue(s.team._adoptar_autoridad(g, renewed))
                self.assertTrue(s.team._adoptar_autoridad(g, old))
                self.assertEqual(g["autoridad"]["hasta"], 146)
                result = s.elected()[0]
                before = mem.politica_actual, g["version"]
                perception = s.sim._construir_percepcion(s.unit(s.members[2]))
                self.assertFalse(s.team._aplicar_resultado_gobierno(
                    mem, old, result["ronda"], result, perception))
                self.assertEqual((mem.politica_actual, g["version"]), before)
                newer = {"term": (old["term"][0] + 1, s.members[1]),
                         "emitido_tick": 82, "hasta": 146}
                self.assertTrue(s.team._adoptar_autoridad(g, newer))
                self.assertFalse(s.team._adoptar_autoridad(g, renewed))
                self.assertEqual(g["autoridad"], newer)

    def test_outbound_governance_has_two_attempts_per_decision_and_bounded_state(self):
        from collections import Counter
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = GovernanceWorld(cls)
                s.run(1, 130)
                counts = Counter((f["sender"], f["tick"]) for f in s.frames)
                self.assertLessEqual(max(counts.values()), 2)
                for uid in s.members:
                    g = s.memory(uid).gobierno
                    self.assertLessEqual(len(g["pendientes"]), 48)
                    self.assertLessEqual(len(g["votos_emitidos"]), 16)
                    self.assertLessEqual(len(g["historial"]), 16)


if __name__ == "__main__":
    unittest.main()
