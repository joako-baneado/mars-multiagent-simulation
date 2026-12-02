"""Observe original end conditions and the letter-D hook without changing simulation."""

from collections import Counter
from functools import wraps

from simulador import DURACION_FASE_FINAL, TICK_DT


class LifecycleObserver:
    def __init__(self):
        self.events = []
        self.final_updates = 0
        self.consuming_callbacks = Counter()
        self.frozen_consumption_ticks = Counter()
        self.callback_units = set()

    def wrap(self, team, letter):
        decide = team.decidir_unidad

        @wraps(decide)
        def observed(unit, perception, api):
            if unit.estado == "consumiendo":
                self.consuming_callbacks[letter] += 1
                self.callback_units.add(unit.id)
            return decide(unit, perception, api)

        team.decidir_unidad = observed

    def advance(self, sim):
        before_phase, before_end = sim.fase_final, sim.simulacion_terminada
        if before_end:
            return
        consuming = {u.id: u.consumo_ticks for u in sim.unidades if u.estado == "consumiendo"}
        self.callback_units.clear()
        sim.actualizar(TICK_DT)  # Original physics, turn order, depletion and 30-second timer.
        for uid in self.callback_units:
            unit = sim.unidades_por_id[uid]
            if unit.estado == "consumiendo" and unit.consumo_ticks == consuming.get(uid):
                self.frozen_consumption_ticks[unit.equipo] += 1
        if sim.fase_final:
            self.final_updates += 1
        if sim.fase_final and not before_phase:
            self.events.append({"event": "final_phase_started", "tick": sim.tick_count,
                "time": sim.tiempo_sim, "ice_left": sum(sim.hielo.values()),
                "storms": len(sim.tormentas), "remaining_seconds": sim.tiempo_final_restante})
        if sim.simulacion_terminada and not before_end:
            self.events.append({"event": "native_end", "tick": sim.tick_count,
                "time": sim.tiempo_sim, "remaining_seconds": sim.tiempo_final_restante})

    def result(self, sim):
        complete = sim.simulacion_terminada
        elapsed = self.final_updates * TICK_DT
        if complete and not (sim.fase_final and sum(sim.hielo.values()) == 0
                             and sim.tiempo_final_restante == 0
                             and DURACION_FASE_FINAL - 1e-8 <= elapsed <= DURACION_FASE_FINAL + TICK_DT + 1e-8
                             and [e["event"] for e in self.events] == ["final_phase_started", "native_end"]):
            raise ValueError("Native completion has no valid depletion/final-phase evidence")
        return {"complete": complete,
                "stop_reason": "native_final_phase_completed" if complete else "safety_tick_limit",
                "native_finished": sim.simulacion_terminada, "final_phase": sim.fase_final,
                "remaining_seconds": sim.tiempo_final_restante,
                "required_final_seconds": DURACION_FASE_FINAL,
                "observed_final_updates": self.final_updates,
                "observed_final_update_seconds": elapsed, "events": list(self.events),
                "native_hook": {"letter": "D", "unchanged": True,
                    "consuming_callbacks_by_letter": dict(self.consuming_callbacks),
                    "frozen_consumption_ticks_by_letter": dict(self.frozen_consumption_ticks),
                    "note": "The original D-letter branch may continue before decrementing consumption. Rotations balance exposure; they do not remove this bias or native unit ordering."}}
