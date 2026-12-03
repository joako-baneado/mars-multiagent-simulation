"""P13 measurements at native execution points, with optional experimental fixtures."""

from collections import Counter, defaultdict
from math import hypot

from simulador import TormentaSim
from verification.populations import Simulador400


VARIANTS = ("base", "sin_filtros", "sin_cnp", "sin_gobernanza", "sin_cooldown",
            "riesgo_menor", "riesgo_mayor")
TARGETS = ("EquipoA", "EquipoD")
SCENARIOS = ("normal", "tormentas", "mortalidad")
CNP = {"CFP", "PROPOSE", "ACCEPT_PROPOSAL", "REJECT_PROPOSAL"}


class ExperimentSimulation(Simulador400):
    """Keep native scoring, actions and end condition for every experiment."""

    def __init__(self, variant, scenario, target="EquipoA"):
        self.target = target
        self.variant = variant
        self.scenario = scenario
        self.configured = False
        self.metrics = {letter: Counter() for letter in "ABCD"}
        self.message_energy = {letter: Counter() for letter in "ABCD"}
        self.recent_ice = {}
        self.ice_samples = []
        self.duplicate_steps = defaultdict(list)
        self.trace = []
        self.injected_deaths = []
        self.last_extraction = None
        super().__init__()
        if scenario == "tormentas":
            for i, (x, y) in enumerate(((10, 10), (49, 10), (10, 34), (49, 34))):
                self.tormentas.append(TormentaSim(f"Stress{i}", "aleatorio", x, y, vx=3.5))

    def actualizar(self, dt):
        if not self.configured:
            self.configured = True
            faction = next(team for team in self.equipos.values() if type(team).__name__ == self.target)
            if self.variant == "sin_filtros":
                faction.unthrottled_comms = True
            elif self.variant == "sin_cooldown":
                faction._pasa_filtro = lambda *args, **kwargs: True
            elif self.variant in ("riesgo_menor", "riesgo_mayor"):
                weights = faction._pesos_dinamicos
                scale = 0.8 if self.variant == "riesgo_menor" else 1.2

                def change_storm_weight(memory):
                    ice, distance, salvage, storm, pressure = weights(memory)
                    return ice, distance, salvage, storm * scale, pressure

                faction._pesos_dinamicos = change_storm_weight
            elif self.variant == "sin_cnp":
                faction.disable_cnp = True
            elif self.variant == "sin_gobernanza":
                # Base policy by role, with mandatory final retreat still supplied by native FSM.
                faction._paso_gobierno = lambda *args: None
                faction._paso_difusion = lambda *args: None
        if self.scenario == "mortalidad" and self.tick_count == 120:
            for letter in "ABCD":
                candidates = [u for u in self.unidades if u.equipo == letter
                              and u.tipo == "rover" and u.estado != "muerto"]
                for unit in candidates[:10]:
                    self.injected_deaths.append(unit.id)
                    self._consumir_bateria(unit, unit.bateria)
        super().actualizar(dt)
        if self.tick_count % 2 == 0:
            self._finish_collision_window()
        if self.tick_count % 100 == 0 or self.simulacion_terminada:
            self.ice_samples.append({"tick": self.tick_count, "ice": sum(self.hielo.values())})

    def _finish_collision_window(self):
        for (letter, kind, _), distances in self.duplicate_steps.items():
            if len(distances) > 1:
                stats = self.metrics[letter]
                stats[f"{kind}_concurrent_groups"] += 1
                stats[f"{kind}_concurrent_extra_steps"] += len(distances) - 1
                # Observed overlap only. Retain the shortest step when calculating excess.
                stats[f"{kind}_concurrent_extra_cells"] += sum(distances) - min(distances)
        self.duplicate_steps.clear()

    def _remember_approach(self, unit, distance):
        team = self.equipos[unit.equipo]
        mem = team._agentes.get(unit.id)
        if mem is None or mem.estado_fsm not in ("YENDO_HIELO", "YENDO_RESTOS"):
            return
        if mem.estado_fsm == "YENDO_HIELO":
            target = mem.objetivo_hielo
            if target is None:
                return
            kind = "hielo"
            use_overlap = self.recent_ice.get(target, self.hielo.get(target)) == 1
        else:
            if not mem.objetivo_restos:
                return
            target = mem.objetivo_restos["id"]
            kind = "restos"
            use_overlap = target in self.restos
        self.metrics[unit.equipo][f"{kind}_approach_cells"] += distance
        if use_overlap:
            self.duplicate_steps[unit.equipo, kind, target].append(distance)

    def _tick_logico(self):
        self.recent_ice = self.hielo.copy() if self.tick_count % 2 == 1 else {}
        super()._tick_logico()

    def _ejecutar_accion(self, unit, action):
        before = unit.pos, unit.carga, unit.carga_recarga, unit.estado
        super()._ejecutar_accion(unit, action)
        if not action or before[3] == "muerto":
            return
        stats = self.metrics[unit.equipo]
        kind = action[0]
        if kind == "mover":
            distance = hypot(unit.pos[0] - before[0][0], unit.pos[1] - before[0][1])
            if distance:
                stats[f"{unit.tipo}_movement_cells"] += distance
                stats[f"{unit.tipo}_accepted_steps"] += 1
                if unit.tipo == "rover":
                    self._remember_approach(unit, distance)
            else:
                stats[f"{unit.tipo}_failed_steps"] += 1
        elif kind == "extraer":
            extracted = unit.carga - before[1]
            stats["ice_extracted"] += extracted
            stats["ice_failed_attempts"] += not extracted
            if extracted:
                self.last_extraction = self.tick_count
        elif kind == "recargar_aliado":
            stats["rescues_completed" if unit.carga_recarga < before[2] else "rescue_failed_attempts"] += 1
        elif kind == "consumir_restos":
            started = unit.estado == "consumiendo" and before[3] != "consumiendo"
            stats["salvage_started" if started else "salvage_failed_attempts"] += 1

    def _procesar_consumo_restos(self, unit):
        completed_before = len(self.restos_consumidos)
        super()._procesar_consumo_restos(unit)
        if len(self.restos_consumidos) > completed_before:
            self.metrics[unit.equipo]["salvage_completed"] += 1

    def enviar_mensaje_unidad(self, sender, target_id, subject, data):
        target = self.unidades_por_id.get(target_id)
        energy_before = self.stats_equipo[sender.equipo]["bateria_usada"]
        remote_before = (self.stats_equipo[target.equipo]["bateria_usada"]
                         if target is not None and target.equipo != sender.equipo else None)
        paid = super().enviar_mensaje_unidad(sender, target_id, subject, data)
        perf, ontology = data.get("performative"), data.get("ontology") or subject
        if paid:
            self.message_energy[sender.equipo][ontology] += (
                self.stats_equipo[sender.equipo]["bateria_usada"] - energy_before)
            if remote_before is not None:
                self.message_energy[target.equipo][ontology] += (
                    self.stats_equipo[target.equipo]["bateria_usada"] - remote_before)
        self.metrics[sender.equipo]["acl_attempts"] += 1
        self.metrics[sender.equipo]["acl_paid"] += paid
        content = data.get("content", {})
        if perf in CNP or (isinstance(content, dict) and content.get("tipo") == "resultado_contrato"):
            self.trace.append({"tick": self.tick_count, "sender": sender.id, "recipient": target_id,
                               "ontology": ontology, "performative": perf,
                               "conversation_id": data.get("conversation_id"),
                               "content": content, "api_success": paid})
        return paid

    def observations(self):
        return {
            "action_metrics_by_letter": {k: dict(v) for k, v in self.metrics.items()},
            "acl_energy_by_letter_and_ontology": {k: dict(v) for k, v in self.message_energy.items()},
            "last_extraction_tick": self.last_extraction,
            "ice_curve": self.ice_samples,
            "injected_deaths": self.injected_deaths,
            "rover_status_at_stop": {
                letter: dict(Counter(u.estado for u in self.unidades
                                     if u.equipo == letter and u.tipo == "rover"))
                for letter in "ABCD"
            },
            "acl_task_trace": self.trace,
        }
