"""Rates that hold: each level goes on a line to the next contact with a bound.

Where no setting of a component moves, its rates change only at a contact. Such a component needs no solver of motion. A
contact changes the bounds that hold a few stocks, so it is decided from there (`Straight.contact`): the shares that this
changes (`allocate.Web`), and then the stocks that these flows meet. Each other stock goes on along its line. So the
work of a contact follows what it changes, and not the size of the component.

The rule for a level on its bound is that of `settle.py`, for the stocks that a contact reaches: a held stock is free
where its net rate moves it off its bound, and a free one is held where its rate moves it on. Where the same stock turns
twice, the component is decided as a whole, as at any other time.
"""

from __future__ import annotations

import heapq
import math

import numpy as np

from napkin.engine.failures import SimulationError

from . import NotCovered
from .allocate import Unproved
from .guards import ULP
from .holds import OFF
from .jets import INF


class Lines:
    """The levels of a component while its rates hold: of each stock the time `since` which it goes on its present
    line, its level `y` then, its net rate `d`, and the time `until` which it can go on to the bound `edge`. `ends`
    orders these times; one of a line that is no more does not count. `rates` gives the rate of each flow by its slot.
    The log does not have the lines `new` yet, nor the rates `turned`. The bounds are those of the `component`, which a
    pool can change."""

    def __init__(self, t, y, d, rates, component):
        self.rates, self.component = rates, component
        self.since, self.y, self.d, self.until = [t] * len(y), list(y), list(d), [INF] * len(y)
        self.edge = [INF] * len(y)
        self.ends, self.new, self.turned = [], {}, dict.fromkeys(rates)
        for k, (v, rate) in enumerate(zip(y, d)):
            self.turn(k, t, v, rate)

    def __call__(self, t):
        return np.array([v + d * (t - since) for v, d, since in zip(self.y, self.d, self.since)])

    def level(self, k, t):
        return self.y[k] + self.d[k] * (t - self.since[k])

    def turn(self, k, t, y, d):
        """Stock k goes on another line from t on."""
        self.since[k], self.y[k], self.d[k], self.until[k], self.new[k] = t, y, d, INF, None
        edge = self.component.low[k] if d < 0 else self.component.high[k] if d > 0 else INF
        self.edge[k] = edge
        if abs(edge) < INF:
            self.until[k] = max(t + (edge - y) / d, math.nextafter(t, INF))
            heapq.heappush(self.ends, (self.until[k], k))

    def first(self, horizon):
        """(the time of the next contact, the stocks that come to a bound there), or (the horizon, none)."""
        ends, found = self.ends, []
        while ends:
            t, k = ends[0]
            if t == self.until[k]:
                end = found[0][0] if found else t
                if t >= horizon or t > end + ULP * (1 + end):
                    break
                found.append((t, k))
            heapq.heappop(ends)
        return (found[0][0], tuple(k for _, k in found)) if found else (horizon, ())


class Straight:
    """The part of a component whose rates hold (see the module)."""

    def straight(self, horizon):
        """The step to the next contact, whose stocks reach their bounds exactly."""
        line = self.line
        self.start = self.end
        self.end, self.landed = line.first(horizon)
        self.full = self.reach = self.end
        self.sol, self.levels, self.pending = line, None, self.end < horizon

    def contact(self):
        """Go on from the contact at the end of the present step. False where the component must be decided as a whole."""
        if self.rests or any(made.decides for made in self.sets):
            return False
        t, line, H, was, moved = self.end, self.line, self.H, {}, dict.fromkeys(self.landed)
        levels = {k: line.edge[k] for k in self.landed}  # a pool can give a part more room since (`pools.py`)
        changes = {k: self.on_bound(k, v) for k, v in levels.items()}
        nets, turned = {}, {}
        try:
            while changes:
                if not changes.keys().isdisjoint(was):
                    raise Unproved
                was.update((k, H[k]) for k in changes)
                self.hold_at(changes)
                for made, stocks in self.by_set(changes):
                    flows = made.turned(self.cells.V, H, stocks)
                    turned.update((made.outputs[k], made.held[0][1][k]) for k in flows)
                    for j in (j for k in flows for j in made.groups[k]):
                        moved.update((s, None) for s in (made.source[j], made.sink[j]) if s >= 0)
                changes = {}
                for made, stocks in self.by_set(moved):
                    for k in stocks:
                        d, gross = nets[k] = made.net(k)
                        level = levels.get(k)
                        if level is None:
                            level = levels[k] = min(max(line.level(k, t), self.low[k]), self.high[k])
                        if H[k]:
                            if (H[k] == 1 and d > OFF * gross) or (H[k] == 2 and d < -OFF * gross):
                                changes[k] = 0
                        elif (level == self.low[k] and d < -OFF * gross) or (
                            level == self.high[k] and d > OFF * gross
                        ):
                            changes[k] = self.on_bound(k, level)
        except (Unproved, SimulationError, NotCovered):
            self.hold_at(was)
            return False
        self.cells.run.count['contacts'] += 1
        for k in moved:
            d = 0.0 if H[k] else nets[k][0]
            if k in self.landed or d != line.d[k]:
                line.turn(k, t, levels[k], d)
        line.rates.update(turned)
        line.turned.update(dict.fromkeys(turned))
        return True

    def by_set(self, stocks):
        """[(a set, its stocks among these)]."""
        found = {}
        for k in stocks:
            found.setdefault(self.set_of[k], []).append(k)
        return [(self.sets[n], mine) for n, mine in found.items()]
