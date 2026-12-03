"""Read-only decision observation; never supplies knowledge to a strategy."""

from collections import deque
from functools import wraps
from itertools import chain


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
        self.footprints = {}
        self.geometry = tuple(tuple((x, y) for y in range(grid_size[1])) for x in range(grid_size[0]))

    def observe(self, unit, tick):
        if unit.estado == "muerto":
            return
        state = self.teams.get(unit.equipo)
        if state is None:
            state = self.teams[unit.equipo] = {
                "roles": {r: {} for r in self.RADII}, "last": {},
                "new_by_role": {r: 0 for r in self.RADII}, "sightings": 0,
                "curve": deque(maxlen=self.max_samples), "latest_tick": None, "seen_footprints": {}}
        radius = self.RADII[unit.tipo]
        key = unit.pos, radius
        cells = self.footprints.get(key)
        if cells is None:
            w, h = self.grid_size
            y0, y1 = max(0, unit.pos[1] - radius), min(h, unit.pos[1] + radius + 1)
            x0, x1 = max(0, unit.pos[0] - radius), min(w, unit.pos[0] + radius + 1)
            cells = (tuple(chain.from_iterable(column[y0:y1] for column in self.geometry[x0:x1]))
                     if x1 > x0 and y1 > y0 else ())
            if len(self.footprints) >= 256:
                del self.footprints[next(iter(self.footprints))]
            self.footprints[key] = cells  # Static geometry only; never sent to a strategy.
        seen = state["seen_footprints"]
        seen_key = (unit.tipo, key)
        previous_tick = seen.get(seen_key)
        if previous_tick is not None and tick <= previous_tick:
            state["sightings"] += len(cells)
            return  # Every cell/role already has this or a newer timestamp.
        last, role = state["last"], state["roles"][unit.tipo]
        latest = state["latest_tick"]
        if latest is None or tick >= latest:
            # Monotone native decisions: C-level bulk updates preserve exact dates.
            before = len(last)
            updates = dict.fromkeys(cells, tick)
            last.update(updates)
            role.update(updates)
            discoveries = len(last) - before
            state["latest_tick"] = tick
        else:
            # Keep the same max-date semantics for diagnostic out-of-order input.
            discoveries = 0
            for cell in cells:
                previous = last.get(cell)
                if previous is None:
                    discoveries += 1
                    last[cell] = tick
                elif tick > previous:
                    last[cell] = tick
                previous_role = role.get(cell)
                if previous_role is None or tick > previous_role:
                    role[cell] = tick
        state["new_by_role"][unit.tipo] += discoveries
        state["sightings"] += len(cells)
        if len(seen) >= 256 and seen_key not in seen:
            del seen[next(iter(seen))]
        seen[seen_key] = tick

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
