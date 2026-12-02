"""Contract acceptance through paid messages, followed by original engine actions."""

from dataclasses import fields

from equipo_base import UnidadVista, distancia_chebyshev
from equipoA import EquipoA
from equipoB import EquipoB
from equipoC import EquipoC
from equipoD import EquipoD
from simulador import BASES_EQUIPO, RestosSim
from tests.fixtures import InstrumentedAPI, make_unit, make_world


class ContractScenario:
    def __init__(self, cls, letter, kind="hielo", battery=100):
        self.letter = letter
        self.base = BASES_EQUIPO[letter]
        self.team = cls()
        self.team.inicializar(letter, self.base, (60, 45))
        self.manager_id = letter + "_expl_5"
        self.worker_id = letter + ("_rec_5" if kind == "rescate" else "_rover_5")
        self.kind = kind
        self.target = self.pos(12, 12) if kind == "restos" else self.pos(20, 20)
        manager = make_unit(self.manager_id, tipo="dron_explorador", capacidad=0,
                            pos=self.pos(11, 11))
        worker = make_unit(self.worker_id, pos=self.pos(3, 3), bateria=battery)
        if kind == "rescate":
            worker.tipo, worker.capacidad, worker.carga_recarga = "dron_recarga", 0, 1
        self.sim = make_world(manager, worker)
        self.sim.hielo = {self.target: 5} if kind == "hielo" else {}
        self.sim.tormentas = []
        self.sim.fase_final = False
        self.sim.tiempo_final_restante = 0.0
        self.sim.tiempo_sim = 0.0
        self.sim.huellas_rovers = []
        self.sim.restos_consumidos = []
        self.data = self.task_data()
        self.manager = self.team._obtener_memoria(manager)
        self.api = InstrumentedAPI(self.sim, self.manager_id)

    def pos(self, x, y):
        bx, by = self.base
        return (bx + (x if bx == 0 else -x), by + (y if by == 0 else -y))

    def task_data(self):
        team = self.letter
        if self.kind == "hielo":
            if team == "C":
                return {"tipo_sub": "lote_hielo", "pos": self.target,
                        "lote": [{"pos": self.target, "cantidad": 5}]}
            return {"tipo_tarea": "hielo" if team in ("A", "B") else "hielo_sigilo",
                    "pos": self.target, "cantidad": 5}
        if self.kind == "restos":
            self.sim.restos["restos_audit"] = RestosSim(
                "restos_audit", self.target, "B", "rover", 20,
            )
            return {self.team._campo_contrato: ("restos" if team in ("A", "B", "C") else "soporte_carrona"),
                    "pos": self.target, "id": "restos_audit", "combustible": 20}
        rover = make_unit(team + "_rover_7", pos=self.target, bateria=20,
                          estado="esperando_recarga")
        extra = make_world(rover).unidades[0]
        self.sim.unidades.append(extra)
        self.sim.unidades_por_id[extra.id] = extra
        return {self.team._campo_contrato: "rescate", "pos": self.target,
                "rover_id": extra.id}

    @property
    def worker(self):
        return self.sim.unidades_por_id[self.worker_id]

    @property
    def memory(self):
        return self.team._agentes[self.worker_id]

    def view(self, uid):
        unit = self.sim.unidades_por_id[uid]
        return UnidadVista(**{f.name: getattr(unit, f.name) for f in fields(UnidadVista)})

    def decide(self, tick, apply=False):
        self.sim.tick_count = tick
        action = self.team.decidir_unidad(
            self.view(self.worker_id), self.sim._construir_percepcion(self.worker),
            InstrumentedAPI(self.sim, self.worker_id),
        )
        if apply:
            self.sim._ejecutar_accion(self.worker, action)
        return action

    def decide_manager(self, tick):
        self.sim.tick_count = tick
        unit = self.sim.unidades_por_id[self.manager_id]
        return self.team.decidir_unidad(
            self.view(self.manager_id), self.sim._construir_percepcion(unit), self.api,
        )

    def start_auction(self):
        self.sim.tick_count = 100
        view = self.view(self.manager_id)
        perception = self.sim._construir_percepcion(
            self.sim.unidades_por_id[self.manager_id])
        self.team._preparar_auxilio(view, perception, self.api, self.manager)
        self.team._preparar_reservas(view, perception, self.api, self.manager)
        self.team._preparar_contratos(view, perception, self.api, self.manager)
        self.manager.contactos_rovers[self.worker_id] = (
            self.worker.pos, self.worker.bateria, self.worker.estado, 100,
        )
        if self.letter == "C" and self.kind == "restos":
            return self.team._iniciar_subasta_cnp_restos(
                view, perception, self.api, self.manager, self.data)
        if self.letter == "C":
            return self.team._iniciar_subasta_cnp_lote(
                view, perception, self.api, self.manager, self.data["lote"],
            )
        return self.team._iniciar_subasta_cnp(
            view, perception, self.api, self.manager, self.data["tipo_tarea"],
            (("restos", self.data["id"]) if self.kind == "restos"
             else ("rescate", self.data["rover_id"]) if self.kind == "rescate"
             else ("hielo", self.target)), self.data,
        )

    def send(self, perf, conv="audit-contract", data=None, tick=100, sender=None):
        uid = sender or self.manager_id
        unit = self.sim.unidades_por_id[uid]
        mem = self.team._obtener_memoria(self.view(uid))
        self.sim.tick_count = tick
        self.team._preparar_auxilio(
            self.view(uid), self.sim._construir_percepcion(unit),
            InstrumentedAPI(self.sim, uid), mem,
        )
        self.team._preparar_reservas(
            self.view(uid), self.sim._construir_percepcion(unit),
            InstrumentedAPI(self.sim, uid), mem,
        )
        self.team._preparar_contratos(
            self.view(uid), self.sim._construir_percepcion(unit),
            InstrumentedAPI(self.sim, uid), mem,
        )
        return self.team._enviar_acl(
            InstrumentedAPI(self.sim, uid), mem, self.worker_id, perf,
            self.team._ontologia_contrato, conv, data or self.data,
        )

    def offer(self, conv="audit-contract", tick=100):
        self.send("CFP", conv, tick=tick)
        self.decide(tick)
        return self.sim.unidades_por_id[self.manager_id].bandeja_mensajes[-1]

    def award(self, conv="audit-contract", tick=102):
        self.send("ACCEPT_PROPOSAL", conv, tick=tick)
        return self.decide(tick)
