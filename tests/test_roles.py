"""Role priorities, committed states and original-engine behavior under rotation."""

from dataclasses import fields
import unittest

from equipoA import EquipoA
from equipoB import EquipoB
from equipoC import EquipoC
from equipoD import EquipoD
from equipo_base import UnidadVista, distancia_chebyshev
from simulador import BASES_EQUIPO, RestosSim
from tests.contract_fixtures import ContractScenario
from tests.fixtures import InstrumentedAPI, make_unit, make_world
from tests.rescue_fixtures import RescueScenario


TEAMS = (EquipoA, EquipoB, EquipoC, EquipoD)
ROLES = ("rover", "dron_explorador", "dron_recarga")


class RoleWorld:
    def __init__(self, cls, letter, role, battery=100):
        self.letter = letter
        self.base = BASES_EQUIPO[letter]
        self.team = cls()
        self.team.inicializar(letter, self.base, (60, 45))
        prefix = {"rover": "rover", "dron_explorador": "expl", "dron_recarga": "rec"}[role]
        self.uid = f"{letter}_{prefix}_5"
        view = make_unit(self.uid, tipo=role, pos=self.pos(8, 8), bateria=battery,
                         capacidad=5 if role == "rover" else 0,
                         carga_recarga=1 if role == "dron_recarga" else 0)
        self.sim = make_world(view)
        self.unit = self.sim.unidades[0]
        self.sim.hielo = {}
        self.sim.tormentas = []
        self.sim.fase_final = False
        self.sim.tiempo_final_restante = 0
        self.sim.tiempo_sim = 0
        self.sim.huellas_rovers = []
        self.sim.restos_consumidos = []
        self.apis = []

    def pos(self, x, y):
        bx, by = self.base
        return bx + (x if bx == 0 else -x), by + (y if by == 0 else -y)

    def view(self):
        return UnidadVista(**{f.name: getattr(self.unit, f.name) for f in fields(UnidadVista)})

    @property
    def memory(self):
        return self.team._obtener_memoria(self.view())

    def step(self, tick, apply=False):
        self.sim.tick_count = tick
        api = InstrumentedAPI(self.sim, self.uid)
        self.apis.append(api)
        action = self.team.decidir_unidad(self.view(), self.sim._construir_percepcion(self.unit), api)
        if apply:
            self.sim._ejecutar_accion(self.unit, action)
        return action


class RoleTests(unittest.TestCase):
    def test_empty_rovers_keep_searching_long_after_old_timeouts_under_every_letter(self):
        for cls in TEAMS:
            for letter in "ABCD":
                with self.subTest(strategy=cls.__name__, letter=letter):
                    s = RoleWorld(cls, letter, "rover")
                    positions = set()
                    for tick in range(500, 580, 2):
                        action = s.step(tick, apply=True)
                        self.assertEqual(action[0], "mover")
                        self.assertNotEqual(action, ("mover", 0, 0))
                        self.assertEqual(s.memory.estado_fsm, "EXPLORANDO")
                        positions.add(s.unit.pos)
                    self.assertGreater(len(positions), 15)

    def test_completed_explorer_patrols_repeat_and_return_to_reload_under_every_letter(self):
        for cls in TEAMS:
            for letter in "ABCD":
                with self.subTest(strategy=cls.__name__, letter=letter):
                    s = RoleWorld(cls, letter, "dron_explorador")
                    mem = s.memory
                    mem.waypoints = [s.pos(9, 9), s.pos(13, 13)]
                    mem.ciclo_patrulla_completo = True
                    if cls is EquipoC:
                        mem.anillo_waypoints = 1
                        mem.ciclo_anillo_completo = True
                    states = set()
                    for tick in range(500, 610):
                        action = s.step(tick, apply=True)
                        self.assertIn(action[0], ("mover", "recargar_en_base"))
                        self.assertNotEqual(action, ("mover", 0, 0))
                        states.add(mem.estado_fsm)
                    self.assertTrue({"PATRULLANDO", "RETORNANDO_BASE", "RECARGANDO_BASE"} <= states)

    def test_twenty_five_and_twenty_four_point_five_preempt_other_work(self):
        for cls in TEAMS:
            for letter in "ABCD":
                for role in ROLES:
                    for battery in (25, 24.5):
                        with self.subTest(strategy=cls.__name__, letter=letter, role=role, battery=battery):
                            s = RoleWorld(cls, letter, role, battery)
                            s.sim.hielo[s.unit.pos] = 5
                            old = distancia_chebyshev(s.unit.pos, s.base)
                            action = s.step(100, apply=True)
                            if role == "rover":
                                self.assertEqual(action, ("solicitar_recarga",))
                                self.assertEqual(s.unit.estado, "esperando_recarga")
                                self.assertEqual(s.memory.estado_fsm, "ESPERANDO_RECARGA")
                            else:
                                self.assertEqual(action[0], "mover")
                                self.assertLess(distancia_chebyshev(s.unit.pos, s.base), old)
                                self.assertEqual(s.memory.estado_fsm, "RETORNANDO_BASE")

    def test_drone_return_is_latched_until_actual_base_recharge(self):
        for cls in TEAMS:
            for role in ("dron_explorador", "dron_recarga"):
                with self.subTest(strategy=cls.__name__, role=role):
                    s = RoleWorld(cls, "A", role, 30)
                    s.step(100, apply=True)
                    # Leaving the critical threshold does not cancel an unfinished return.
                    s.unit.bateria = 60
                    self.assertEqual(s.step(101)[0], "mover")
                    self.assertEqual(s.memory.estado_fsm, "RETORNANDO_BASE")
                    s.unit.pos = s.base
                    self.assertEqual(s.step(102, apply=True), ("recargar_en_base",))
                    self.assertEqual(s.unit.bateria, 100)
                    self.assertEqual(s.memory.estado_fsm, "RECARGANDO_BASE")
                    action = s.step(103)
                    expected = "PATRULLANDO" if role == "dron_explorador" else "EN_ESPERA"
                    self.assertEqual(s.memory.estado_fsm, expected)
                    self.assertEqual(action[0], "mover" if role == "dron_explorador" else "esperar")

    def test_final_phase_returns_loaded_rovers_and_drones_and_waits_with_empty_rovers(self):
        for cls in TEAMS:
            for letter in "ABCD":
                for role in ROLES:
                    with self.subTest(strategy=cls.__name__, letter=letter, role=role):
                        s = RoleWorld(cls, letter, role)
                        s.sim.fase_final = True
                        if role == "rover":
                            s.unit.carga = 2
                        old = distancia_chebyshev(s.unit.pos, s.base)
                        self.assertEqual(s.step(100, apply=True)[0], "mover")
                        self.assertLess(distancia_chebyshev(s.unit.pos, s.base), old)
                        s.unit.pos = s.base
                        action = s.step(102, apply=True)
                        if role == "rover":
                            self.assertEqual(action, ("depositar",))
                            self.assertEqual(s.unit.carga, 0)
                            self.assertEqual(s.memory.estado_fsm, "DEPOSITANDO")
                            self.assertEqual(s.step(104), ("esperar",))
                            self.assertEqual(s.memory.estado_fsm, "ESPERA_FINAL")
                        else:
                            self.assertIn(action[0], ("recargar_en_base", "esperar"))

    def test_rescue_completion_returns_then_replenishes_charge(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = RescueScenario(cls, "A")
                s.unit(s.rover_id).pos = s.pos(8, 8)
                s.unit(s.drone_id).pos = s.pos(7, 7)
                s.step(s.rover_id, 100)
                self.assertEqual(s.step(s.drone_id, 101, apply=True)[0], "recargar_aliado")
                self.assertEqual(s.memory(s.drone_id).estado_fsm, "EN_RESCATE")
                self.assertEqual(s.unit(s.drone_id).carga_recarga, 0)
                self.assertEqual(s.step(s.drone_id, 102, apply=True)[0], "mover")
                self.assertEqual(s.memory(s.drone_id).estado_fsm, "RETORNANDO_BASE")
                s.unit(s.drone_id).pos = s.base
                self.assertEqual(s.step(s.drone_id, 103, apply=True), ("recargar_en_base",))
                self.assertEqual(s.unit(s.drone_id).carga_recarga, 1)
                self.assertEqual(s.step(s.drone_id, 104), ("esperar",))
                self.assertEqual(s.memory(s.drone_id).estado_fsm, "EN_ESPERA")

    def test_contract_travel_extraction_and_consumption_have_distinct_states(self):
        for cls, letter in zip(TEAMS, "ABCD"):
            for kind in ("hielo", "restos"):
                with self.subTest(strategy=cls.__name__, task=kind):
                    s = ContractScenario(cls, letter, kind, battery=75)
                    s.offer()
                    self.assertEqual(s.award()[0], "mover")
                    self.assertEqual(s.memory.estado_fsm, "YENDO_HIELO" if kind == "hielo" else "YENDO_RESTOS")
                    s.worker.pos = s.target
                    s.decide(104, apply=True)
                    self.assertEqual(s.memory.estado_fsm, "RECOLECTANDO" if kind == "hielo" else "CONSUMIENDO_CARRONA")

    def test_active_contract_cannot_override_low_battery_even_on_visible_ice(self):
        for cls, letter in zip(TEAMS, "ABCD"):
            with self.subTest(strategy=cls.__name__):
                s = ContractScenario(cls, letter)
                s.offer()
                s.award()
                s.worker.pos, s.worker.bateria = s.target, 25
                self.assertEqual(s.decide(104), ("solicitar_recarga",))
                self.assertIsNone(s.memory.contrato_actual)
                self.assertEqual(s.memory.estado_fsm, "ESPERANDO_RECARGA")

    def test_actual_rescue_effect_is_completed_before_final_phase_cancellation(self):
        for cls, letter in zip(TEAMS, "ABCD"):
            with self.subTest(strategy=cls.__name__):
                s = ContractScenario(cls, letter, "rescate")
                s.offer()
                s.award()
                s.worker.pos = s.target
                self.assertEqual(s.decide(104, apply=True)[0], "recargar_aliado")
                s.sim.fase_final = True
                s.decide(106)
                self.assertEqual(s.memory.contratos_cerrados[(s.manager_id, "audit-contract")]["estado"],
                                 "completado")

    def test_optional_communications_preserve_the_low_battery_margin(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = RoleWorld(cls, "A", "rover", 26)
                peer = make_world(make_unit("A_rover_6", pos=s.unit.pos)).unidades[0]
                s.sim.unidades.append(peer)
                s.sim.unidades_por_id[peer.id] = peer
                mem = s.memory
                mem.saldo_auxilio = 26
                api = InstrumentedAPI(s.sim, s.uid)
                self.assertTrue(s.team._enviar_acl(api, mem, peer.id, "INFORM", "resource-discovery", "first", {}))
                self.assertFalse(s.team._enviar_acl(api, mem, peer.id, "INFORM", "resource-discovery", "second", {}))
                self.assertEqual(s.unit.bateria, 25.5)
                self.assertEqual(mem.saldo_auxilio, 25.5)

    def test_full_cargo_returns_before_optional_consumption(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = RoleWorld(cls, "A", "rover", 75)
                s.unit.carga = 5
                s.sim.restos["fuel"] = RestosSim("fuel", s.unit.pos, "Z", "rover", 20)
                self.assertEqual(s.step(100)[0], "mover")
                self.assertEqual(s.memory.estado_fsm, "RETORNANDO")
                s.unit.pos = s.base
                self.assertEqual(s.step(102, apply=True), ("depositar",))
                self.assertEqual(s.unit.carga, 0)

    def test_actual_terminal_sends_cannot_leave_an_action_using_stale_battery(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = RoleWorld(cls, "A", "rover", 26)
                s.sim.hielo[s.unit.pos] = 5
                peer = make_world(make_unit("A_rover_6", pos=s.unit.pos)).unidades[0]
                s.sim.unidades.append(peer)
                s.sim.unidades_por_id[peer.id] = peer
                view = s.view()
                perception = s.sim._construir_percepcion(s.unit)
                mem, api = s.memory, InstrumentedAPI(s.sim, s.uid)
                s.team._preparar_auxilio(view, perception, api, mem)
                s.team._preparar_roles(view, perception, mem)
                for conv in ("one", "two"):
                    self.assertTrue(s.team._enviar_acl(api, mem, peer.id, "FAILURE",
                        s.team._ontologia_contrato, conv,
                        {"tipo": "resultado_contrato", "estado": "fallido"}))
                self.assertEqual(view.bateria, 26)
                self.assertEqual(s.unit.bateria, 25)
                action = s.team._accion_reservada(view, perception, api, mem, ("extraer",))
                self.assertEqual(action, ("solicitar_recarga",))
                s.sim._ejecutar_accion(s.unit, action)
                self.assertEqual(s.unit.carga, 0)
                self.assertEqual(mem.estado_fsm, "ESPERANDO_RECARGA")

    def test_helper_sends_use_the_same_effective_battery_accounting(self):
        for cls in (EquipoA, EquipoC, EquipoD):
            with self.subTest(strategy=cls.__name__):
                s = RoleWorld(cls, "A", "dron_explorador")
                peer = make_world(make_unit("A_rover_6", pos=s.unit.pos)).unidades[0]
                s.sim.unidades.append(peer)
                s.sim.unidades_por_id[peer.id] = peer
                helper = getattr(s.team, "_enviar_acl_por_helper", None) or s.team._enviar_acl_helper
                mem = s.memory
                self.assertEqual(helper(InstrumentedAPI(s.sim, s.uid), mem, "rover", "INFORM",
                    s.team._ontologia_recurso, "helper", {}, asunto_legado="resource",
                    pos_ref=peer.pos), 1)
                self.assertEqual(mem.saldo_auxilio, s.unit.bateria)
                self.assertEqual(mem.saldo_auxilio, 99.5)

    def test_cuervo_makes_tactical_choice_before_consumption_under_all_letters(self):
        for letter in "ABCD":
            with self.subTest(letter=letter):
                s = RoleWorld(EquipoD, letter, "rover", 75)
                s.sim.restos["fuel"] = RestosSim("fuel", s.unit.pos, "Z", "rover", 20)
                other = next(k for k in "ABCD" if k != letter)
                enemy = make_world(make_unit(other + "_rover_5", pos=s.pos(13, 13))).unidades[0]
                s.sim.unidades.append(enemy)
                s.sim.unidades_por_id[enemy.id] = enemy
                s.sim.hielo[s.pos(7, 7)] = 5
                action = s.step(100, apply=True)
                self.assertEqual(action[0], "mover")
                self.assertEqual(s.unit.estado, "activo")
                self.assertEqual(s.memory.estado_fsm, "YENDO_HIELO")
                self.assertEqual(s.team.stats_tactica["vetas_priorizadas"], 1)

    def test_cuervo_does_not_tactically_interrupt_an_ongoing_consumption(self):
        for letter in "ABCD":
            with self.subTest(letter=letter):
                s = RoleWorld(EquipoD, letter, "rover", 75)
                s.unit.estado = "consumiendo"
                other = next(k for k in "ABCD" if k != letter)
                enemy = make_world(make_unit(other + "_rover_5", pos=s.pos(9, 9))).unidades[0]
                s.sim.unidades.append(enemy)
                s.sim.unidades_por_id[enemy.id] = enemy
                self.assertEqual(s.step(100), ("esperar",))
                self.assertEqual(s.memory.estado_fsm, "CONSUMIENDO_CARRONA")
                self.assertEqual(sum(s.team.stats_tactica.values()), 0)

    def test_official_letter_d_consumption_bias_is_explicitly_reproduced(self):
        class WaitTeam:
            def decidir_unidad(self, *args):
                return ("esperar",)
        remaining = {}
        for letter in "ABCD":
            s = RoleWorld(EquipoD, letter, "rover", 75)
            s.sim.restos["fuel"] = RestosSim("fuel", s.unit.pos, "Z", "rover", 20)
            other = next(k for k in "ABCD" if k != letter)
            enemy = make_world(make_unit(other + "_rover_5", pos=s.pos(9, 9))).unidades[0]
            s.sim.unidades.append(enemy)
            s.sim.unidades_por_id[enemy.id] = enemy
            s.sim.equipos = {k: WaitTeam() for k in "ABCD"}
            s.sim.equipos[letter] = s.team
            s.sim._ejecutar_accion(s.unit, ("consumir_restos", "fuel", "propia"))
            before = s.unit.consumo_ticks
            s.sim.tick_count = 101
            s.sim._tick_logico()
            remaining[letter] = before - s.unit.consumo_ticks
        # The immutable template's D branch continues before decrementing consumption.
        self.assertEqual(remaining, {"A": 1, "B": 1, "C": 1, "D": 0})
