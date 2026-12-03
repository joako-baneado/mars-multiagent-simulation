"""Read-only policy adoption and paid-transport instrumentation for evaluation."""

from collections import Counter
from functools import wraps


class _ObservedAPI:
    __slots__ = ("api", "letter", "sim", "observer")

    def __init__(self, api, letter, sim, observer):
        self.api, self.letter, self.sim, self.observer = api, letter, sim, observer

    def __getattr__(self, name):
        return getattr(self.api, name)

    def enviar_mensaje(self, dest_id, subject, data):
        ontology = data.get("ontology")
        content = data.get("content", {})
        dedicated = ontology == "policy-dissemination"
        attached = isinstance(content, dict) and "_politica" in content
        before = self.sim.stats_equipo[self.letter]["bateria_usada"]
        result = self.api.enviar_mensaje(dest_id, subject, data)
        if dedicated or attached:
            state = self.observer.transport.get(self.letter)
            if state is None:
                state = self.observer.transport[self.letter] = Counter()
            kind = "dedicated" if dedicated else "attached"
            state[kind + "_attempts"] += 1
            state[kind + "_api_true"] += bool(result)
            state[kind + "_frame_energy"] += self.sim.stats_equipo[self.letter]["bateria_usada"] - before
            state["queries" if content.get("evento") == "CONSULTA" else "certificate_frames"] += 1
        return result


class PolicyObserver:
    """World state is visible only here, never passed to agent decisions."""

    def __init__(self):
        self.transport = {}

    def wrap(self, team, sim):
        decide = team.decidir_unidad
        observer = self

        @wraps(decide)
        def observed(unit, perception, api):
            return decide(unit, perception, _ObservedAPI(api, unit.equipo, sim, observer))

        team.decidir_unidad = observed

    def result(self, sim, letter):
        team = sim.equipos[letter]
        traces = [t for t in team._historial_gobierno_eval if t["estado"] == "elegida"]
        latest = max(traces, key=lambda t: (*team._orden_autoridad(t["term"]), t["ronda"]), default=None)
        version = (*latest["term"], latest["ronda"]) if latest else None
        versions, roles, delays, units = Counter(), {}, [], []
        for unit in sim.unidades:
            if unit.equipo != letter or unit.estado == "muerto":
                continue
            mem = team._agentes.get(unit.id)
            g = mem.gobierno if mem else {}
            d = g.get("difusion", {})
            cert = d.get("certificado")
            fresh = bool(cert and 0 <= sim.tick_count - cert["emitido_tick"] <= team._ttl_politica)
            known = g.get("version")
            adopted = bool(fresh and known == version and version is not None)
            key = ":".join(map(str, known)) if known else "none"
            versions[key] += 1
            role = roles.setdefault(unit.tipo, {"live": 0, "latest": 0, "without_fresh_certificate": 0})
            role["live"] += 1
            role["latest"] += adopted
            role["without_fresh_certificate"] += not fresh
            delay = d.get("adoptado_tick") - cert["emitido_tick"] if cert and d.get("adoptado_tick") is not None else None
            if delay is not None:
                delays.append(delay)
            units.append({"id": unit.id, "role": unit.tipo, "version": known,
                          "fresh": fresh, "latest": adopted, "delay_ticks": delay,
                          "battery": unit.bateria,
                          "policy": mem.politica_actual.value if mem else None})
        total = len(units)
        adopted = sum(u["latest"] for u in units)
        return {"tick": sim.tick_count, "latest_elected_version": version,
                "live": total, "adopted_latest": adopted,
                "unreached_latest_fraction": (total - adopted) / total if total else 0,
                "versions": dict(versions), "by_role": roles,
                "max_observed_adoption_delay_ticks": max(delays, default=None),
                "transport": dict(self.transport.get(letter, {})), "units": units,
                "energy_note": "Attached frame energy is the existing message cost, not incremental policy energy. API True does not prove recipient survival/delivery."}
