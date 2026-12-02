"""Small rescue worlds using original perception, messaging and action methods."""

from dataclasses import fields

from equipo_base import UnidadVista
from simulador import BASES_EQUIPO
from tests.fixtures import InstrumentedAPI, make_unit, make_world


class RescueScenario:
    def __init__(self, cls, letter, with_drone=True, battery=20, drone_battery=100):
        self.team = cls()
        self.letter = letter
        self.base = BASES_EQUIPO[letter]
        self.team.inicializar(letter, self.base, (60, 45))
        self.rover_id = letter + "_rover_5"
        self.drone_id = letter + "_rec_5"
        rover = make_unit(self.rover_id, pos=self.pos(3, 3), bateria=battery,
                          estado="esperando_recarga")
        self.sim = make_world(rover)
        self.sim.hielo = {}
        self.sim.tormentas = []
        self.sim.fase_final = False
        self.sim.tiempo_final_restante = 0.0
        self.sim.tiempo_sim = 0.0
        self.sim.huellas_rovers = []
        self.sim.restos_consumidos = []
        self.apis = {}
        if with_drone:
            self.add_drone(battery=drone_battery)

    def pos(self, x, y):
        bx, by = self.base
        return bx + (x if bx == 0 else -x), by + (y if by == 0 else -y)

    def add_drone(self, uid=None, pos=None, battery=100):
        uid = uid or self.drone_id
        view = make_unit(uid, tipo="dron_recarga", capacidad=0, carga_recarga=1,
                         pos=pos or self.pos(1, 1), bateria=battery)
        unit = make_world(view).unidades[0]
        self.sim.unidades.append(unit)
        self.sim.unidades_por_id[uid] = unit
        return unit

    def add_rover(self, uid):
        view = make_unit(uid, pos=self.pos(4, 3), bateria=20, estado="esperando_recarga")
        unit = make_world(view).unidades[0]
        self.sim.unidades.append(unit)
        self.sim.unidades_por_id[uid] = unit
        return unit

    def memory(self, uid):
        return self.team._agentes[uid]

    def unit(self, uid):
        return self.sim.unidades_por_id[uid]

    def step(self, uid, tick, apply=False, api_class=InstrumentedAPI):
        self.sim.tick_count = tick
        unit = self.unit(uid)
        view = UnidadVista(**{f.name: getattr(unit, f.name) for f in fields(UnidadVista)})
        api = api_class(self.sim, uid)
        self.apis.setdefault(uid, []).append(api)
        action = self.team.decidir_unidad(view, self.sim._construir_percepcion(unit), api)
        if apply:
            self.sim._ejecutar_accion(unit, action)
        return action

    def helper_attempts(self):
        return [attempt for api in self.apis.get(self.rover_id, [])
                for attempt in api.attempts
                if attempt.method == "enviar_a_recargador_cercano"]


class LostAgreeAPI(InstrumentedAPI):
    """Lose ACKs after charging real send/receipt costs, not via free fake sends."""

    def enviar_mensaje(self, dest_id, asunto, datos):
        result = super().enviar_mensaje(dest_id, asunto, datos)
        if result and datos.get("performative") == "AGREE":
            self._sim.unidades_por_id[dest_id].bandeja_mensajes.pop()
        return result
