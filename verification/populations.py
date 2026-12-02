"""Evaluation-only population fixtures; official physics and action order are inherited."""

from typing import Tuple
from collections import Counter
import random

from equipo_base import CAPACIDAD_ROVER, GRID_H, GRID_W, clamp
from simulador import BASES_EQUIPO, TICK_DT, SimuladorMarte, UnidadSim


COMPOSITION_400 = {"rover": 60, "dron_explorador": 30, "dron_recarga": 10}
COMPOSITION_200 = {"rover": 30, "dron_explorador": 15, "dron_recarga": 5}


class _RankingEvaluado:
    """Correct only evaluation counts; leave native scoring and tie order intact."""

    def obtener_ranking(self):
        rows = super().obtener_ranking()
        totals = Counter(u.equipo for u in self.unidades)
        for row in rows:
            row["muertas"] = totals[row["letra"]] - row["activas"]
            row["total"] = totals[row["letra"]]
        return rows


class SimuladorEvaluacion200(_RankingEvaluado, SimuladorMarte):
    """Template-sized compatibility diagnostic; not the academic population."""


class Simulador400(_RankingEvaluado, SimuladorMarte):
    """Población académica de 400 unidades, sin cambiar mecánicas del motor."""

    def _generar_unidades(self) -> None:
        for letra in ("A", "B", "C", "D"):
            bx, by = BASES_EQUIPO[letra]

            def pos_spawn(radio_max: int) -> Tuple[int, int]:
                dx = random.randint(-radio_max, radio_max)
                dy = random.randint(-radio_max, radio_max)
                return (
                    int(clamp(bx + dx, 0, GRID_W - 1)),
                    int(clamp(by + dy, 0, GRID_H - 1)),
                )

            for i in range(60):
                p = pos_spawn(4)
                uid = f"{letra}_rover_{i}"
                u = UnidadSim(
                    id=uid,
                    equipo=letra,
                    tipo="rover",
                    pos=p,
                    prev_pos=p,
                    bateria=100.0,
                    carga=0,
                    capacidad=CAPACIDAD_ROVER,
                    move_interval=TICK_DT * 2.0,
                    interp_dur=TICK_DT * 2.0,
                )
                self.unidades.append(u)
                self.unidades_por_id[uid] = u

            for i in range(30):
                p = pos_spawn(3)
                uid = f"{letra}_expl_{i}"
                u = UnidadSim(
                    id=uid,
                    equipo=letra,
                    tipo="dron_explorador",
                    pos=p,
                    prev_pos=p,
                    bateria=100.0,
                    carga=0,
                    capacidad=0,
                    move_interval=TICK_DT,
                    interp_dur=TICK_DT,
                )
                self.unidades.append(u)
                self.unidades_por_id[uid] = u

            for i in range(10):
                p = pos_spawn(1)
                uid = f"{letra}_rec_{i}"
                u = UnidadSim(
                    id=uid,
                    equipo=letra,
                    tipo="dron_recarga",
                    pos=p,
                    prev_pos=p,
                    bateria=100.0,
                    carga=0,
                    capacidad=0,
                    carga_recarga=1,
                    move_interval=TICK_DT,
                    interp_dur=TICK_DT,
                )
                self.unidades.append(u)
                self.unidades_por_id[uid] = u


def validate_population(sim, expected):
    """Fail on missing/duplicate IDs, wrong role counts or invalid initial energy/cadence."""
    ids = [u.id for u in sim.unidades]
    if len(ids) != len(set(ids)) or set(ids) != set(sim.unidades_por_id):
        raise ValueError("Inconsistent unit IDs")
    prefixes = {"rover": "rover", "dron_explorador": "expl", "dron_recarga": "rec"}
    canonical = {f"{letter}_{prefixes[role]}_{i}": (letter, role)
                 for letter in "ABCD" for role, count in expected.items() for i in range(count)}
    if set(ids) != set(canonical):
        raise ValueError("Unexpected unit addresses for the selected population")
    for u in sim.unidades:
        if canonical[u.id] != (u.equipo, u.tipo):
            raise ValueError("Unit identity does not match its faction and role")
        if sim.unidades_por_id[u.id] is not u:
            raise ValueError("Unit index does not reference its original instance")
        if u.bateria != 100 or u.estado != "activo":
            raise ValueError("Population validation requires the initial state")
        interval = TICK_DT * (2 if u.tipo == "rover" else 1)
        if u.move_interval != interval:
            raise ValueError("Unexpected role cadence")
        if u.capacidad != (CAPACIDAD_ROVER if u.tipo == "rover" else 0):
            raise ValueError("Unexpected cargo capacity")
        if u.tipo == "dron_recarga" and u.carga_recarga != 1:
            raise ValueError("Recharge drone must start with one charge")
        if u.equipo not in "ABCD" or not (0 <= u.pos[0] < GRID_W and 0 <= u.pos[1] < GRID_H):
            raise ValueError("Invalid faction or spawn")
    counts = {}
    for letter in "ABCD":
        counts[letter] = dict(Counter(u.tipo for u in sim.unidades if u.equipo == letter))
        if counts[letter] != expected:
            raise ValueError(f"Unexpected composition for {letter}: {counts[letter]}")
    return counts
