"""Controlled energy checks against the immutable engine; not tuning scenarios."""

import unittest

from simulador import RestosSim, TormentaSim
from tests.contract_fixtures import ContractScenario
from tests.fixtures import InstrumentedAPI, make_unit, make_world
from tests.test_roles import RoleWorld, TEAMS


def observe(s, tick=100):
    s.sim.tick_count = tick
    perception = s.sim._construir_percepcion(s.unit)
    update = getattr(s.team, "_actualizar_percepcion_y_olvido", None) or s.team._actualizar_percepcion
    update(s.view(), perception, s.memory)
    s.team._preparar_auxilio(s.view(), perception, InstrumentedAPI(s.sim, s.uid), s.memory)
    return perception


class EnergyTests(unittest.TestCase):
    def test_normal_entry_exit_overlap_and_zero_step_match_engine_debits(self):
        cases = (([], (10, 10), (11, 10), 1),
                 ([(13, 10, 1)], (11, 10), (12, 10), 5),
                 ([(13, 10, 1)], (12, 10), (11, 10), 5),
                 ([(13, 10, 1), (13, 10, 2)], (12, 10), (13, 10), 5),
                 ([(13, 10, 2)], (13, 10), (13, 10), 0))
        for cls in TEAMS:
            for storms, origin, destination, expected in cases:
                with self.subTest(strategy=cls.__name__, origin=origin, destination=destination):
                    s = RoleWorld(cls, "A", "rover")
                    s.unit.pos = origin
                    s.sim.tormentas = [TormentaSim(str(i), "aleatorio", x, y, radio=r)
                                      for i, (x, y, r) in enumerate(storms)]
                    observe(s)
                    predicted = s.team._costo_paso_energia(origin, destination,
                                                         s.team._tormentas_energia(s.memory, 100))
                    s.sim._ejecutar_accion(s.unit, ("mover", destination[0] - origin[0], destination[1] - origin[1]))
                    self.assertEqual(predicted, expected)
                    self.assertEqual(100 - s.unit.bateria, expected)

    def test_safe_route_and_selected_step_have_the_same_model_and_actual_cost(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = RoleWorld(cls, "A", "rover")
                s.unit.pos = (10, 10)
                s.sim.tormentas = [TormentaSim("known", "aleatorio", 13, 10, radio=1.5)]
                observe(s)
                plan = s.team._ruta_energia(s.unit.pos, (16, 10), s.memory, 100)
                self.assertLessEqual(plan["expansiones"], 24)
                self.assertLessEqual(len(plan["ruta"]), 83)
                first = s.team._paso_seguro(s.unit.pos, (16, 10), s.memory, 100)
                self.assertEqual(first, (plan["ruta"][0][0] - 10, plan["ruta"][0][1] - 10))
                self.assertTrue(all(not s.sim._en_tormenta(pos) for pos in plan["ruta"]))
                direct_cost = 0
                previous = s.unit.pos
                for pos in s.team._cola_directa_energia(previous, (16, 10)):
                    direct_cost += s.team._costo_paso_energia(previous, pos, s.memory.tormentas)
                    previous = pos
                self.assertLess(plan["movimiento"], direct_cost)
                for pos in plan["ruta"]:
                    s.sim._ejecutar_accion(s.unit, ("mover", pos[0] - s.unit.pos[0], pos[1] - s.unit.pos[1]))
                self.assertEqual(s.unit.pos, (16, 10))
                self.assertEqual(100 - s.unit.bateria, plan["movimiento"])

    def test_pulse_is_three_and_push_one_cell_but_risk_is_separate_from_movement(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = RoleWorld(cls, "A", "rover")
                s.unit.pos = (10, 10)
                s.sim.tormentas = [TormentaSim("one", "aleatorio", 9, 10, radio=3),
                                  TormentaSim("two", "aleatorio", 9, 10, radio=3)]
                observe(s)
                estimate = s.team._trayecto_energia(s.unit.pos, s.unit.pos, s.memory, 100,
                                                   "rover", quieto=8)
                self.assertEqual(estimate["movimiento"], 0)
                self.assertGreater(estimate["pulso_estimado"], 0)
                self.assertAlmostEqual(estimate["pulso_estimado"], 3 * 8 * .12 / .85)
                self.assertAlmostEqual(estimate["total_estimado"],
                                       estimate["pulso_estimado"] + estimate["margen_empuje"])
                s.sim._aplicar_pulso_tormentas()
                self.assertEqual(s.unit.bateria, 97)
                self.assertEqual(s.unit.pos, (11, 10))  # No stacking across overlapping storms.

    def test_visible_ice_is_rejected_when_round_trip_cannot_preserve_reserve(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = RoleWorld(cls, "A", "rover", 35)
                s.sim.hielo[(10, 8)] = 5
                perception = observe(s)
                value = s.team._evaluar_tarea_energia(s.view(), perception, s.memory,
                    {"tipo": "hielo", "objetivos": (((10, 8), 5),)})
                self.assertFalse(value["viable"])
                s.step(102)
                self.assertIsNone(s.memory.objetivo_hielo)

    def test_partial_cargo_returns_early_instead_of_an_infeasible_detour(self):
        for cls, letter in zip(TEAMS, "ABCD"):
            with self.subTest(strategy=cls.__name__):
                s = ContractScenario(cls, letter, battery=45)
                s.worker.pos = s.pos(15, 15)
                s.worker.carga = 2
                action = s.decide(100)
                self.assertEqual(action, ("mover", 1 if s.base[0] else -1, 1 if s.base[1] else -1))
                self.assertEqual(s.memory.estado_fsm, "RETORNANDO")

    def test_nearby_remains_win_when_their_usable_energy_exceeds_ice_opportunity(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = RoleWorld(cls, "A", "rover", 40)
                s.sim.restos["fuel"] = RestosSim("fuel", s.unit.pos, "Z", "rover", 20)
                s.sim.hielo[(11, 11)] = 1
                action = s.step(100, apply=True)
                self.assertEqual(action, ("consumir_restos", "fuel", "propia"))
                before = s.unit.bateria
                for _ in range(4):
                    s.sim._procesar_consumo_restos(s.unit)
                self.assertEqual(s.unit.bateria, before + 20)

    def test_critical_ally_receives_fuel_only_if_donor_can_return_without_it(self):
        for cls in TEAMS:
            for battery in (31, 85):
                with self.subTest(strategy=cls.__name__, donor_battery=battery):
                    s = RoleWorld(cls, "A", "rover", battery)
                    s.sim.restos["fuel"] = RestosSim("fuel", s.unit.pos, "Z", "rover", 20)
                    ally = make_world(make_unit("A_rover_7", pos=(8, 9), bateria=20,
                                                estado="esperando_recarga")).unidades[0]
                    s.sim.unidades.append(ally)
                    s.sim.unidades_por_id[ally.id] = ally
                    action = s.step(100, apply=True)
                    expected_mode = ("transferir", ally.id) if battery == 85 else "propia"
                    self.assertEqual(action, ("consumir_restos", "fuel", expected_mode))
                    before = s.unit.bateria
                    ally_before = ally.bateria  # El anuncio de reserva ya pago recepcion.
                    for _ in range(4):
                        s.sim._procesar_consumo_restos(s.unit)
                    self.assertEqual(ally.bateria, ally_before + 20 if battery == 85 else ally_before)
                    self.assertEqual(s.unit.bateria, before if battery == 85 else before + 20)
                    if battery == 85:
                        self.assertEqual(ally.estado, "activo")

    def test_bundle_gain_and_route_stop_at_the_available_capacity(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = RoleWorld(cls, "A", "rover")
                s.unit.carga = 4
                perception = observe(s)
                near = ((10, 8), 5)
                far = ((45, 30), 5)
                bundle = s.team._evaluar_tarea_energia(s.view(), perception, s.memory,
                    {"tipo": "hielo", "objetivos": (near, far)})
                single = s.team._evaluar_tarea_energia(s.view(), perception, s.memory,
                    {"tipo": "hielo", "objetivos": ((near[0], 1),)})
                self.assertTrue(bundle["viable"])
                self.assertEqual(bundle["ganancia_hielo"], 1)
                self.assertEqual(bundle["movimiento"], single["movimiento"])
                self.assertEqual(bundle["utilidad"], single["utilidad"])

    def test_return_discount_is_only_for_an_existing_return_obligation(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = RoleWorld(cls, "A", "rover")
                perception = observe(s)
                task = {"tipo": "hielo", "objetivos": (((10, 8), 2),)}
                empty = s.team._evaluar_tarea_energia(s.view(), perception, s.memory, task)
                s.unit.carga = 1
                loaded = s.team._evaluar_tarea_energia(s.view(), perception, s.memory, task)
                direct = s.team._retorno_energia(s.unit.pos, perception, s.memory, "rover")
                self.assertEqual(empty["desvio_movimiento"], empty["movimiento"])
                self.assertEqual(loaded["desvio_movimiento"], loaded["movimiento"] - direct["movimiento"])
                self.assertEqual(empty["ida_estimada"], loaded["ida_estimada"])
                self.assertEqual(empty["vuelta_estimada"], loaded["vuelta_estimada"])

    def test_consumption_and_rescue_approach_plan_adjacency_without_phantom_step(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = RoleWorld(cls, "A", "rover", 75)
                perception = observe(s)
                value = s.team._evaluar_tarea_energia(s.view(), perception, s.memory,
                    {"tipo": "restos", "pos": (9, 8), "id": "fuel", "combustible": 20})
                self.assertEqual(value["destino"], s.unit.pos)
                self.assertEqual(value["ida_estimada"], 0)

    def test_new_storm_observation_invalidates_same_tick_cached_route(self):
        from tests.fixtures import make_perception
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = RoleWorld(cls, "A", "rover")
                s.unit.pos = (10, 10)
                observe(s)
                before = s.team._ruta_energia(s.unit.pos, (16, 10), s.memory, 100)
                s.team._actualizar_tormentas_frescas(
                    make_perception(100, tormentas_visible=[(13., 10., 1.5)]), s.memory)
                after = s.team._ruta_energia(s.unit.pos, (16, 10), s.memory, 100)
                self.assertNotEqual(before["ruta"], after["ruta"])
                self.assertLessEqual(after["expansiones"], 24)

    def test_contract_rechecks_energy_when_a_new_storm_changes_the_route(self):
        for cls, letter in zip(TEAMS, "ABCD"):
            with self.subTest(strategy=cls.__name__):
                s = ContractScenario(cls, letter, battery=80)
                s.offer()
                s.award()
                self.assertIsNotNone(s.memory.contrato_actual)
                s.sim.tormentas = [TormentaSim("new", "aleatorio", *s.worker.pos, radio=5)]
                s.decide(104)
                self.assertIsNone(s.memory.contrato_actual)
                self.assertEqual(s.memory.contratos_cerrados[(s.manager_id, "audit-contract")]["motivo"],
                                 "energia_insuficiente")

    def test_contract_transfer_is_confirmed_from_visible_recipient_energy(self):
        for cls, letter in zip(TEAMS, "ABCD"):
            with self.subTest(strategy=cls.__name__):
                s = ContractScenario(cls, letter, "restos", battery=75)
                s.offer()
                s.award()
                s.worker.pos = s.target
                ally = make_world(make_unit(letter + "_rover_7", pos=s.target, bateria=20,
                                            estado="esperando_recarga")).unidades[0]
                s.sim.unidades.append(ally)
                s.sim.unidades_por_id[ally.id] = ally
                action = s.decide(104, apply=True)
                self.assertEqual(action, ("consumir_restos", s.data["id"], ("transferir", ally.id)))
                for _ in range(4):
                    s.sim._procesar_consumo_restos(s.worker)
                self.assertEqual(ally.bateria, 40)
                s.decide(106)
                self.assertEqual(s.memory.contratos_cerrados[(s.manager_id, "audit-contract")]["estado"],
                                 "completado")

    def test_route_cache_has_a_fixed_capacity_and_expires_each_decision_tick(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = RoleWorld(cls, "A", "rover")
                observe(s)
                for x in range(1, 59):
                    for y in (10, 20):
                        s.team._ruta_energia(s.unit.pos, (x, y), s.memory, 100)
                self.assertLessEqual(len(s.memory.rutas_energia), 64)
                s.team._ruta_energia(s.unit.pos, (20, 20), s.memory, 101)
                self.assertEqual(len(s.memory.rutas_energia), 1)

    def test_bundle_execution_uses_the_same_position_tie_break_as_its_budget(self):
        from equipoC import EquipoC
        s = ContractScenario(EquipoC, "C")
        low, high = s.pos(20, 20), s.pos(20, 19)
        s.data["lote"] = [{"pos": high, "cantidad": 1}, {"pos": low, "cantidad": 1}]
        s.sim.hielo = {low: 1, high: 1}
        s.offer()
        s.award()
        self.assertEqual(s.memory.objetivo_hielo, min(low, high))

    def test_all_routes_share_one_astar_budget_per_agent_tick(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = RoleWorld(cls, "A", "rover")
                s.unit.pos = (10, 10)
                s.sim.tormentas = [TormentaSim("known", "aleatorio", 13, 10, radio=2)]
                observe(s)
                expansions = 0
                for x in range(16, 30):
                    for y in (9, 11):
                        plan = s.team._ruta_energia(s.unit.pos, (x, y), s.memory, 100)
                        expansions += plan["expansiones"]
                        self.assertEqual(plan["ruta"][-1], (x, y))
                        self.assertLessEqual(len(plan["ruta"]), 83)
                self.assertLessEqual(expansions, 24)
                self.assertEqual(expansions, s.memory.expansiones_energia_tick)
                next_plan = s.team._ruta_energia(s.unit.pos, (17, 10), s.memory, 101)
                self.assertEqual(s.memory.expansiones_energia_tick, next_plan["expansiones"])

    def test_rescue_bid_retains_priority_for_cargo_in_the_same_request_snapshot(self):
        for cls in TEAMS:
            with self.subTest(strategy=cls.__name__):
                s = RoleWorld(cls, "A", "dron_recarga")
                perception = observe(s)
                data = {s.team._campo_contrato: "rescate", "pos": (10, 10),
                        "rover_id": "A_rover_7", "carga_rover": 0}
                cost = s.team._campo_contrato == "tipo_sub"
                empty = s.team._puja_energia(s.view(), perception, s.memory, data, costo=cost)
                loaded = s.team._puja_energia(s.view(), perception, s.memory,
                                              {**data, "carga_rover": 5}, costo=cost)
                self.assertLess(loaded, empty) if cost else self.assertGreater(loaded, empty)


if __name__ == "__main__":
    unittest.main()
