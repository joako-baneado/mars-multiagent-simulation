"""Strict per-team/tick timing outside decisions, paired with native inner timers."""

from collections import Counter
from array import array
from functools import wraps
import math
import gc
import heapq
import time


def distribution(values, threshold=40.0):
    ordered = sorted(values)
    n = len(ordered)
    if not n:
        return {"samples": 0, "mean_ms": 0., "p95_ms": 0., "p99_ms": 0., "max_ms": 0.,
                "at_or_above_limit": 0, "strictly_below_limit": False}
    return {"samples": n, "mean_ms": sum(ordered) / n,
            "p95_ms": ordered[int(.95 * (n - 1))], "p99_ms": ordered[int(.99 * (n - 1))],
            "max_ms": ordered[-1], "at_or_above_limit": sum(v >= threshold for v in ordered),
            "strictly_below_limit": all(math.isfinite(v) and 0 <= v < threshold for v in ordered)}


class LatencyObserver:
    """No information is supplied to agents. Warmup remains in the strict verdict."""

    def __init__(self, threshold_ms=40., warmup_ticks=20, clock=time.perf_counter_ns, cpu_clock=None):
        if not math.isfinite(threshold_ms) or threshold_ms <= 0 or warmup_ticks < 0:
            raise ValueError("Use a positive finite threshold and nonnegative warmup")
        self.threshold_ms, self.warmup_ticks, self.clock = threshold_ms, warmup_ticks, clock
        self.cpu_clock = cpu_clock
        self.rows, self.roles = {}, {}
        self.identities = {}
        self.gc_events, self._gc_started, self._active = [], None, None
        self._gc_registered = self._gc_observed = False
        self.slowest_calls, self._call_sequence = {}, 0

    def wrap(self, team, letter):
        decide = team.decidir_unidad
        self.identities[letter] = type(team).__name__

        @wraps(decide)
        def observed(unit, perception, api):
            key = letter, perception.tick
            before = team.latencias_turno_ms.get(perception.tick, 0.)
            cpu_start = self.cpu_clock() if self.cpu_clock else None
            previous_call = self._active
            if self._gc_registered:
                self._active = (letter, perception.tick, unit.id, unit.tipo)
            start = self.clock()
            failed = False
            try:
                return decide(unit, perception, api)
            except BaseException:
                failed = True
                raise
            finally:
                outer = (self.clock() - start) / 1e6
                self._active = previous_call
                cpu = (self.cpu_clock() - cpu_start) / 1e6 if self.cpu_clock else None
                inner = team.latencias_turno_ms.get(perception.tick, 0.) - before
                row = self.rows.get(key)
                if row is None:
                    row = self.rows[key] = {"tick": perception.tick, "outer_ms": 0., "inner_ms": 0., "thread_cpu_ms": 0.,
                        "calls": 0, "failures": 0, "messages": 0, "visible_storms": 0, "roles": Counter(),
                        "final_phase": False}
                row["outer_ms"] += outer
                if cpu is not None:
                    row["thread_cpu_ms"] += cpu
                row["inner_ms"] += inner
                row["calls"] += 1
                row["failures"] += failed
                row["messages"] += len(perception.mensajes)
                row["visible_storms"] += len(perception.tormentas_visible)
                row["roles"][unit.tipo] += 1
                row["final_phase"] |= bool(perception.fase_final)
                role_key = letter, unit.tipo
                role = self.roles.get(role_key)
                if role is None:
                    role = self.roles[role_key] = {"samples": array("d"), "inner": array("d")}
                role["samples"].append(outer)
                role["inner"].append(inner)
                slow = self.slowest_calls.get(letter)
                if slow is None:
                    slow = self.slowest_calls[letter] = []
                if len(slow) < 20 or outer > slow[0][0]:
                    self._call_sequence += 1
                    sample = {"tick": perception.tick, "uid": unit.id, "role": unit.tipo,
                              "outer_ms": outer, "inner_ms": inner, "messages": len(perception.mensajes)}
                    entry = outer, self._call_sequence, sample
                    if len(slow) < 20:
                        heapq.heappush(slow, entry)
                    else:
                        heapq.heapreplace(slow, entry)

        team.decidir_unidad = observed

    def _record_gc(self, phase, info):
        if phase == "start":
            self._gc_started = (time.perf_counter_ns(), info.get("generation"), self._active)
        elif phase == "stop" and self._gc_started is not None:
            start, generation, active = self._gc_started
            self._gc_started = None
            duration = (time.perf_counter_ns() - start) / 1e6
            self.gc_events.append({"generation": generation, "duration_ms": duration,
                "collected": info.get("collected"), "uncollectable": info.get("uncollectable"),
                "call": dict(zip(("letter", "tick", "uid", "role"), active)) if active else None})

    def start_gc_observation(self):
        if not self._gc_registered:
            gc.callbacks.append(self._record_gc)
            self._gc_registered = self._gc_observed = True

    def stop_gc_observation(self):
        if self._gc_registered:
            try:
                gc.callbacks.remove(self._record_gc)
            except ValueError:
                pass
            self._gc_registered = False

    def result(self, letter, ticks):
        rows = []
        for tick in range(1, ticks + 1):
            row = self.rows.get((letter, tick), {"tick": tick, "outer_ms": 0., "inner_ms": 0., "thread_cpu_ms": 0.,
                "calls": 0, "failures": 0, "messages": 0, "visible_storms": 0,
                "roles": {}, "final_phase": False})
            rows.append({**row, "roles": dict(row["roles"])})
        threshold = self.threshold_ms
        stats = lambda subset, field: distribution([r[field] for r in subset], threshold)
        return {"faction": self.identities.get(letter), "letter": letter,
            "threshold_ms": threshold, "warmup_ticks": self.warmup_ticks,
            "outer_team_tick": stats(rows, "outer_ms"), "inner_team_tick": stats(rows, "inner_ms"),
            "thread_cpu_team_tick": {"measured": True, **stats(rows, "thread_cpu_ms")} if self.cpu_clock else {"measured": False},
            "groups": {name: {"outer": stats(subset, "outer_ms"), "inner": stats(subset, "inner_ms")}
                       for name, subset in (
                           ("warmup", [r for r in rows if r["tick"] <= self.warmup_ticks]),
                           ("steady", [r for r in rows if r["tick"] > self.warmup_ticks]),
                           ("even_rover_and_drone", [r for r in rows if r["tick"] % 2 == 0]),
                           ("odd_drone", [r for r in rows if r["tick"] % 2]),
                           ("final_phase", [r for r in rows if r["final_phase"]]))},
            "per_role_call": {role: {"outer": distribution(values["samples"], threshold),
                                     "inner": distribution(values["inner"], threshold)}
                              for (owner, role), values in self.roles.items() if owner == letter},
            "gc_observation_enabled": self._gc_observed,
            "gc_events_during_calls": [e for e in self.gc_events if e["call"] and e["call"]["letter"] == letter],
            "slowest_calls": [entry[2] for entry in sorted(self.slowest_calls.get(letter, []), reverse=True)],
            "slowest_ticks": sorted(rows, key=lambda r: r["outer_ms"], reverse=True)[:10],
            "calls": sum(r["calls"] for r in rows), "failures": sum(r["failures"] for r in rows),
            "rows": rows,
            "passed": bool(rows and sum(r["calls"] for r in rows) and not sum(r["failures"] for r in rows)
                           and stats(rows, "outer_ms")["strictly_below_limit"]
                           and stats(rows, "inner_ms")["strictly_below_limit"])}


class StageObserver:
    """Optional inclusive stage diagnostics; never used to certify timing."""

    METHODS = ("_actualizar_percepcion_y_olvido", "_actualizar_percepcion", "_preparar_auxilio",
        "_preparar_roles", "_preparar_reservas", "_preparar_contratos", "_procesar_mensajes_acl",
        "_procesar_mensajes", "_avisar_y_acotar_memoria", "_adjudicar_subastas_cnp", "_paso_gobierno",
        "_paso_difusion", "_prioridad_rol", "_accion_contrato", "_evaluar_restos_y_reportar",
        "_reportar_y_evaluar_restos", "_decidir_rover", "_decidir_rover_p", "_decidir_explorador",
        "_decidir_dron_explorador_p", "_decidir_dron_explorador", "_decidir_recargador",
        "_decidir_dron_recarga_p", "_decidir_dron_recarga", "_accion_reservada")

    def __init__(self):
        self.rows = {}
        self._wrapped = []

    def wrap(self, team, letter):
        for name in self.METHODS:
            original = getattr(team, name, None)
            if original is None:
                continue

            self._wrapped.append((team, name, name in team.__dict__, team.__dict__.get(name)))
            @wraps(original)
            def observed(*args, _original=original, _name=name, **kwargs):
                started = time.perf_counter_ns()
                try:
                    return _original(*args, **kwargs)
                finally:
                    duration = (time.perf_counter_ns() - started) / 1e6
                    tick = args[1].tick
                    key = letter, tick, _name
                    row = self.rows.get(key)
                    if row is None:
                        row = self.rows[key] = {"letter": letter, "tick": tick,
                            "stage": _name, "inclusive_ms": 0., "calls": 0}
                    row["inclusive_ms"] += duration
                    row["calls"] += 1
            setattr(team, name, observed)

    def close(self):
        for team, name, present, previous in reversed(self._wrapped):
            if present:
                setattr(team, name, previous)
            else:
                team.__dict__.pop(name, None)
        self._wrapped.clear()

    def result(self):
        return {"diagnostic_only": True, "inclusive_do_not_sum_nested_stages": True,
                "rows": list(self.rows.values()),
                "slowest_stage_ticks": sorted(self.rows.values(), key=lambda r: r["inclusive_ms"], reverse=True)[:40]}
