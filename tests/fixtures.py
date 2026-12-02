"""Small deterministic scenarios backed by the original communication engine."""

from dataclasses import asdict, dataclass
from typing import Any

from equipo_base import Percepcion, UnidadVista
from simulador import CommsAPI, SimuladorMarte, UnidadSim


def make_unit(uid="A_rover_5", **overrides):
    """Create a fresh decision view; mutable test data is never shared."""
    data = dict(
        id=uid, equipo=uid[0], tipo="rover", pos=(20, 20), bateria=100.0,
        carga=0, capacidad=5, estado="activo", en_tormenta=False,
    )
    data.update(overrides)
    return UnidadVista(**data)


def make_perception(tick=100, **overrides):
    """Create a local perception without exposing hidden world state."""
    data = dict(
        tick=tick, base_pos=(0, 0), grid_size=(60, 45), fase_final=False,
        tiempo_final_restante=0.0, base_aliada_cerca=False,
    )
    data.update(overrides)
    return Percepcion(**data)


def make_world(*views):
    """Initialize just the state needed by the real CommsAPI and death rules.

    Avoid generating random ice, teams or a graphical window. Communication,
    energy accounting and conversion to remains are original engine methods.
    These fields do not provide a substitute for full simulation tests.
    """
    sim = SimuladorMarte.__new__(SimuladorMarte)
    sim.unidades = []
    sim.unidades_por_id = {}
    sim.stats_equipo = {
        letter: {"recursos_en_base": 0.0, "bateria_usada": 0.0}
        for letter in "ABCD"
    }
    sim.restos = {}
    sim.tick_count = 100
    for view in views:
        data = asdict(view)
        unit = UnidadSim(**data, prev_pos=view.pos)
        sim.unidades.append(unit)
        sim.unidades_por_id[unit.id] = unit
    return sim


@dataclass
class CommunicationAttempt:
    """Observed helper result, actual battery deltas and newly delivered messages."""

    method: str
    result: Any
    energy_used: dict
    deliveries: dict


class InstrumentedAPI:
    """Record real CommsAPI effects, including None/False and lethal sends.

    Only tests/evaluation may inspect records or world state. Production teams
    receive this object solely through the existing API-shaped interface.
    """

    def __init__(self, sim, sender_id):
        self._sim = sim
        self._api = CommsAPI(sim, sim.unidades_por_id[sender_id])
        self.attempts = []

    def _call(self, method, *args, **kwargs):
        before = {u.id: u.bateria for u in self._sim.unidades}
        inboxes = {u.id: len(u.bandeja_mensajes) for u in self._sim.unidades}
        result = getattr(self._api, method)(*args, **kwargs)
        self.attempts.append(CommunicationAttempt(
            method=method,
            result=result,
            energy_used={
                u.id: before[u.id] - u.bateria for u in self._sim.unidades
                if before[u.id] != u.bateria
            },
            deliveries={
                u.id: len(u.bandeja_mensajes) - inboxes[u.id]
                for u in self._sim.unidades
                if len(u.bandeja_mensajes) != inboxes[u.id]
            },
        ))
        return result

    def enviar_mensaje(self, dest_id, asunto, datos):
        return self._call("enviar_mensaje", dest_id, asunto, datos)

    def enviar_a_recargador_cercano(self, asunto, datos):
        return self._call("enviar_a_recargador_cercano", asunto, datos)

    def enviar_a_rover_ocioso_cercano(self, asunto, datos, pos_ref=None):
        return self._call(
            "enviar_a_rover_ocioso_cercano", asunto, datos, pos_ref=pos_ref,
        )

    def enviar_a_aliados_cercanos(self, radio, asunto, datos, max_dest=2):
        return self._call(
            "enviar_a_aliados_cercanos", radio, asunto, datos, max_dest=max_dest,
        )
