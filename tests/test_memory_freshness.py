"""Observation dates and depletion through paid messages and original perception."""

import unittest

from equipoA import EquipoA
from equipoB import EquipoB
from equipoC import EquipoC
from equipoD import EquipoD
from tests.contract_fixtures import ContractScenario
from tests.fixtures import InstrumentedAPI


TEAMS = ((EquipoA, "A"), (EquipoB, "B"), (EquipoC, "C"), (EquipoD, "D"))


def report(s, data, tick, receiver=None, sender=None):
    sender = sender or s.manager_id
    mem = s.team._obtener_memoria(s.view(sender))
    mem.tick_frescura = mem.tick_contrato = tick
    mem.saldo_auxilio = s.sim.unidades_por_id[sender].bateria
    s.sim.tick_count = tick
    return s.team._enviar_acl(InstrumentedAPI(s.sim, sender), mem,
        receiver or s.worker_id, "INFORM", s.team._ontologia_recurso,
        f"resource-{sender}-{tick}", data)


def resource_data(s, date, depleted=False):
    data = {"pos": s.target, "tick_obs": date}
    if s.kind == "restos":
        data.update(id=s.data["id"], combustible=s.data["combustible"])
    else:
        data["cantidad"] = 5
    if depleted:
        data["status"] = "depleted"
    return data


class FreshMemoryTests(unittest.TestCase):
    def test_report_date_survives_delivery_replay_and_forwarding(self):
        for cls, letter in TEAMS:
            for kind in ("hielo", "restos"):
                with self.subTest(team=letter, resource=kind):
                    s = ContractScenario(cls, letter, kind, battery=75)
                    data = resource_data(s, 90)
                    self.assertTrue(report(s, data, 100))
                    s.decide(101)
                    cr = s.memory.hielo[s.target] if kind == "hielo" else s.memory.restos[s.data["id"]]
                    self.assertEqual(cr.tick_obs, 90)
                    report(s, data, 102)
                    s.decide(103)
                    self.assertEqual(cr.tick_obs, 90)
                    # A relay reconstructing content from its belief must keep tick 90.
                    outgoing = resource_data(s, 90)
                    outgoing.pop("tick_obs")
                    report(s, outgoing, 104, receiver=s.manager_id, sender=s.worker_id)
                    packet = next(m for m in s.sim.unidades_por_id[s.manager_id].bandeja_mensajes
                                  if m["datos"].get("ontology") == s.team._ontologia_recurso)
                    self.assertEqual(packet["datos"]["content"]["tick_obs"], 90)

    def test_depletion_blocks_delayed_positive_reports_and_clears_targets(self):
        for cls, letter in TEAMS:
            for kind in ("hielo", "restos"):
                with self.subTest(team=letter, resource=kind):
                    s = ContractScenario(cls, letter, kind, battery=75)
                    old = resource_data(s, 90)
                    report(s, old, 100)
                    s.decide(101)
                    report(s, resource_data(s, 102, depleted=True), 102)
                    s.decide(103)
                    report(s, old, 104)
                    s.decide(105)
                    if kind == "hielo":
                        self.assertNotIn(s.target, s.memory.hielo)
                        self.assertNotEqual(s.memory.objetivo_hielo, s.target)
                        if letter == "C":
                            self.assertNotIn(s.target, s.memory.ruta_lote)
                            self.assertNotIn(s.target, s.memory.buffer_lote)
                    else:
                        self.assertNotIn(s.data["id"], s.memory.restos)
                        self.assertIsNone(s.memory.objetivo_restos)

    def test_old_depletion_cannot_erase_newer_observation_and_revisit_is_fresh(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = ContractScenario(cls, letter)
                report(s, resource_data(s, 100), 100)
                s.decide(101)
                report(s, resource_data(s, 90, depleted=True), 102)
                s.decide(103)
                self.assertEqual(s.memory.hielo[s.target].tick_obs, 100)
                s.worker.pos = s.target
                s.decide(106)
                self.assertEqual(s.memory.hielo[s.target].tick_obs, 106)
                report(s, resource_data(s, 106, depleted=True), 106)
                s.decide(107)
                self.assertEqual(s.memory.hielo[s.target].tick_obs, 107)

    def test_local_absence_sends_paid_selective_invalidation_back_to_source(self):
        for cls, letter in TEAMS:
            for kind in ("hielo", "restos"):
                with self.subTest(team=letter, resource=kind):
                    s = ContractScenario(cls, letter, kind, battery=75)
                    report(s, resource_data(s, 90), 100)
                    s.decide(101)
                    s.worker.pos = s.target
                    if kind == "hielo":
                        s.sim.hielo.clear()
                    else:
                        s.sim.restos.clear()
                    before = s.sim.stats_equipo[letter]["bateria_usada"]
                    s.decide(103)
                    packets = [m for m in s.sim.unidades_por_id[s.manager_id].bandeja_mensajes
                               if m["datos"].get("content", {}).get("status") == "depleted"]
                    self.assertEqual(len(packets), 1)
                    self.assertEqual(packets[0]["datos"]["content"]["tick_obs"], 103)
                    self.assertGreaterEqual(s.sim.stats_equipo[letter]["bateria_usada"] - before, 1)
                    s.decide_manager(104)
                    if kind == "hielo":
                        self.assertNotIn(s.target, s.manager.hielo)
                    else:
                        self.assertNotIn(s.data["id"], s.manager.restos)

    def test_missing_future_and_expired_dates_are_not_accepted(self):
        for cls, letter in TEAMS:
            for kind in ("hielo", "restos"):
                for date in (None, 200, 0):
                    with self.subTest(team=letter, resource=kind, date=date):
                        s = ContractScenario(cls, letter, kind)
                        data = resource_data(s, 90)
                        report(s, data, 100)
                        # Simulate malformed/old wire data after the genuine paid send.
                        content = s.worker.bandeja_mensajes[-1]["datos"]["content"]
                        if date is None:
                            content.pop("tick_obs")
                        else:
                            content["tick_obs"] = date
                        s.decide(150)
                        self.assertFalse(s.memory.hielo if kind == "hielo" else s.memory.restos)

    def test_remains_ten_twenty_and_invalid_fuel(self):
        for cls, letter in TEAMS:
            for fuel in (10, 20, 15):
                with self.subTest(team=letter, fuel=fuel):
                    s = ContractScenario(cls, letter, "restos", battery=75)
                    data = resource_data(s, 90)
                    data["combustible"] = fuel
                    report(s, data, 100)
                    s.decide(101)
                    self.assertEqual(s.data["id"] in s.memory.restos, fuel in (10, 20))

    def test_accepted_contract_keeps_cfp_observation_date(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = ContractScenario(cls, letter)
                if letter == "C":
                    s.data["lote"][0]["tick_obs"] = 90
                else:
                    s.data["tick_obs"] = 90
                s.offer()
                s.award()
                self.assertEqual(s.memory.hielo[s.target].tick_obs, 90)
                report(s, resource_data(s, 80), 103)
                s.decide(104)
                self.assertEqual(s.memory.hielo[s.target].tick_obs, 90)

    def test_resource_ttl_expires_without_falsely_announcing_depletion(self):
        for cls, letter in TEAMS:
            for kind in ("hielo", "restos"):
                with self.subTest(team=letter, resource=kind):
                    s = ContractScenario(cls, letter, kind, battery=75)
                    report(s, resource_data(s, 90), 100)
                    s.decide(101)
                    s.decide(230)
                    self.assertFalse(s.memory.hielo if kind == "hielo" else s.memory.restos)
                    self.assertFalse(s.memory.alertas_recurso)
                    # Expiry is uncertainty, not proof that the remote resource disappeared.
                    self.assertFalse(any(m["datos"].get("content", {}).get("status") == "depleted"
                        for m in s.sim.unidades_por_id[s.manager_id].bandeja_mensajes))

    def test_actual_rover_and_drone_corpses_yield_twenty_and_ten_then_disappear(self):
        from tests.fixtures import make_unit, make_world
        for cls, letter in TEAMS:
            for tipo, fuel in (("rover", 20), ("dron_explorador", 10)):
                with self.subTest(team=letter, corpse=tipo):
                    s = ContractScenario(cls, letter, battery=65)
                    victim = make_world(make_unit(letter + "_victim_9", tipo=tipo,
                                                  pos=s.worker.pos)).unidades[0]
                    s.sim.unidades.append(victim)
                    s.sim.unidades_por_id[victim.id] = victim
                    s.sim._matar_unidad(victim)
                    rid = next(iter(s.sim.restos))
                    s.decide(100)
                    self.assertEqual(s.memory.restos[rid].combustible, fuel)
                    before = s.worker.bateria
                    s.sim._ejecutar_accion(s.worker, ("consumir_restos", rid, "propia"))
                    for _ in range(4):
                        s.sim._procesar_consumo_restos(s.worker)
                    self.assertEqual(s.worker.bateria, min(100, before + fuel))
                    s.decide(102)
                    self.assertNotIn(rid, s.memory.restos)
                    self.assertTrue(s.memory.versiones_recurso[("restos", rid)][1])

    def test_depleted_resource_cannot_be_resurrected_by_delayed_accept(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = ContractScenario(cls, letter)
                if letter == "C":
                    s.data["lote"][0]["tick_obs"] = 100
                else:
                    s.data["tick_obs"] = 100
                s.offer()
                report(s, resource_data(s, 101, depleted=True), 101)
                s.decide(101)
                s.award(tick=102)
                self.assertIsNone(s.memory.contrato_actual)
                self.assertNotIn(s.target, s.memory.hielo)

    def test_storm_prediction_uses_raw_anchor_and_revisit_estimates_actual_velocity(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = ContractScenario(cls, letter)
                s.sim.tormentas = []
                mem = s.team._obtener_memoria(s.view(s.worker_id))
                from tests.fixtures import make_perception
                for tick, storms in ((100, [(10., 10., 3.)]), (102, [(12., 10., 3.)]),
                                     (104, []), (106, []), (108, [(18., 10., 3.)])):
                    s.team._actualizar_tormentas_frescas(make_perception(tick, tormentas_visible=storms), mem)
                    if tick in (104, 106):
                        self.assertEqual(mem.tormentas[0].fx, tick - 90)
                        self.assertEqual(mem.tormentas[0].tick_obs, 102)
                self.assertEqual(mem.tormentas[0].vx, 1)
                self.assertEqual(mem.tormentas[0].tick_obs, 108)
                s.team._actualizar_tormentas_frescas(make_perception(130), mem)
                self.assertFalse(mem.tormentas)

    def test_storm_relay_keeps_original_date_and_drops_expired_or_legacy_traces(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = ContractScenario(cls, letter)
                report(s, {"tormentas": []}, 100)
                data = s.worker.bandeja_mensajes[-1]["datos"]["content"]
                data["tormentas"] = [[10., 10., 1., 0., 3., 95],
                                     [50., 40., 0., 0., 3., 0], [20., 20., 0., 0., 3.]]
                s.decide(101)
                self.assertEqual(len(s.memory.observaciones_tormentas), 1)
                self.assertEqual(s.memory.tormentas[0].tick_obs, 95)
                report(s, {"tormentas": []}, 102, receiver=s.manager_id, sender=s.worker_id)
                packet = next(m for m in s.sim.unidades_por_id[s.manager_id].bandeja_mensajes
                              if m["datos"].get("ontology") == s.team._ontologia_recurso)
                self.assertEqual(packet["datos"]["content"]["tormentas"][0][5], 95)

    def test_long_run_bookkeeping_is_bounded_and_cooldowns_expire(self):
        for cls, letter in TEAMS:
            with self.subTest(team=letter):
                s = ContractScenario(cls, letter)
                s.decide(100)
                mem = s.memory
                mem.cooldowns = {("old", i): 0 for i in range(5000)}
                mem.cooldowns.update({("recent", i): 100 for i in range(3000)})
                mem.contratos_cerrados = {("uid", str(i)): {"tick": 100} for i in range(3000)}
                s.decide(110)
                self.assertLessEqual(len(mem.cooldowns), 2048)
                self.assertLessEqual(len(mem.contratos_cerrados), 2048)
                s.decide(800)
                self.assertFalse(mem.cooldowns)
                self.assertFalse(mem.contratos_cerrados)


if __name__ == "__main__":
    unittest.main()
