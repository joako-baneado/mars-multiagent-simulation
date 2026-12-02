"""Read-only decision observation; never supplies knowledge to a strategy."""

from collections import deque
from functools import wraps


class CoverageObserver:
    """Chebyshev vision, revisits, per-role coverage and age of last observation.

    Stores at most three grid maps and 512 curve samples per faction. Attribution
    of first discovery follows engine decision order; exclusive explorer coverage
    is the order-independent difference of cumulative role footprints.
    """

    RADII = {"rover": 5, "dron_explorador": 9, "dron_recarga": 7}

    def __init__(self, grid_size=(60, 45), sample_interval=10, max_samples=512):
        if sample_interval < 1 or max_samples < 1:
            raise ValueError("Sampling interval and capacity must be positive")
        self.grid_size = grid_size
        self.sample_interval = sample_interval
        self.max_samples = max_samples
        self.teams = {}

    def observe(self, unit, tick):
        if unit.estado == "muerto":
            return
        state = self.teams.setdefault(unit.equipo, {
            "roles": {r: {} for r in self.RADII}, "last": {},
            "new_by_role": {r: 0 for r in self.RADII}, "sightings": 0,
            "curve": deque(maxlen=self.max_samples),
        })
        radius = self.RADII[unit.tipo]
        w, h = self.grid_size
        for x in range(max(0, unit.pos[0] - radius), min(w, unit.pos[0] + radius + 1)):
            for y in range(max(0, unit.pos[1] - radius), min(h, unit.pos[1] + radius + 1)):
                cell = (x, y)
                if cell not in state["last"]:
                    state["new_by_role"][unit.tipo] += 1
                state["last"][cell] = max(tick, state["last"].get(cell, tick))
                roles = state["roles"][unit.tipo]
                roles[cell] = max(tick, roles.get(cell, tick))
                state["sightings"] += 1

    def wrap(self, team):
        decide = team.decidir_unidad

        @wraps(decide)
        def observed(unit, perception, api):
            self.observe(unit, perception.tick)
            return decide(unit, perception, api)

        team.decidir_unidad = observed

    def _snapshot(self, state, tick):
        roles = state["roles"]
        explorers = set(roles["dron_explorador"])
        others = set(roles["rover"]) | set(roles["dron_recarga"])
        ages = sorted(max(0, tick - seen) for seen in state["last"].values())
        total = len(ages)
        sightings = state["sightings"]
        return {
            "tick": tick, "total_cells": total,
            "total_fraction": total / (self.grid_size[0] * self.grid_size[1]),
            "cells_by_role": {r: len(cells) for r, cells in roles.items()},
            "exclusive_explorer_cells": len(explorers - others),
            "first_discoveries_by_role": dict(state["new_by_role"]),
            "observation_cell_visits": sightings,
            "redundancy_fraction": 1 - total / sightings if sightings else 0,
            "fresh_cells_30_ticks": sum(age <= 30 for age in ages),
            "mean_age_ticks": sum(ages) / total if total else 0,
            "p95_age_ticks": ages[int(.95 * (total - 1))] if total else 0,
        }

    def sample(self, tick, force=False):
        if not force and tick % self.sample_interval:
            return
        for state in self.teams.values():
            snap = self._snapshot(state, tick)
            if state["curve"] and state["curve"][-1]["tick"] == tick:
                state["curve"][-1] = snap
            else:
                state["curve"].append(snap)

    def result(self, letter, tick):
        state = self.teams.get(letter)
        if state is None:
            return {"tick": tick, "total_cells": 0, "curve": []}
        return {**self._snapshot(state, tick), "curve": list(state["curve"]),
                "sample_interval_ticks": self.sample_interval,
                "max_samples": self.max_samples}
