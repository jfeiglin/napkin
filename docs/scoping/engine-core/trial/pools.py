"""A stock that joins its flows by its level only, and how the components of these flows have it in common.

A stock couples the rates of its flows where one of its ends has a capacity, a request or an order, where a rate reads
its level, or where it is on a bound. Without these the flows change one level and nothing else. Then many flows that
meet at one large stock are independent, and a contact of the one must not cost the work of all. Such a stock is a
**pool**: each component integrates the part of the level that its own flows make, from zero on.

**The proof that no bound binds.** The room between the level and a bound is divided. Each part has an **allowance**
of its own, how far it can go to each side, and the pool keeps the rest. While each part is within its allowance, the
level is within its bounds. The allowance is a pair of bounds of the part, so the guards of its component find the
time at which it is used up (`holds.py`). Then the pool gives more, from its rest, or from what the others do not need
in their present steps (`Pool.gather`). This changes no level and starts no other component again. Where too little is
left, the bound can bind soon: a moment joins all these flows in one component (`network.Network.spent`).
"""

from __future__ import annotations

import math

import numpy as np

from . import jets
from .jets import INF

LITTLE = 1 / 1024  # the part of the room that the pool once had, from which on its bound counts as near
FLOWS = 4  # the fewest groups of flows whose rates move, for which parts cost less than what they save


class Pool:
    """The stock at `slot`: its level is `rest` and the sum of its parts. `parts` gives the place of the stock in each
    of the components. `room` is what no part has of the room below and above, and `most` the largest that it was."""

    __slots__ = ('cells', 'count', 'most', 'parts', 'rest', 'room', 'slot')

    def __init__(self, cells, slot, count):
        low, high = cells.bounds[slot]
        v = float(cells.V[slot])
        self.cells, self.slot, self.count, self.parts = cells, slot, count, {}
        self.rest, self.room = v, [v - low, high - v]
        self.most = list(self.room)

    @property
    def components(self):
        return self.parts

    # ---- the parts

    def join(self, component, k):
        """The allowance of a new part, down and up, as bounds."""
        self.parts[component] = k
        share = [0.5 * room / max(self.count, len(self.parts)) for room in self.room]
        self.take(share)
        return -share[0], share[1]

    def take(self, amounts):
        self.room = [room - amount if room < INF else INF for room, amount in zip(self.room, amounts)]

    def leave(self, component):
        """A component ends: its part is in the rest from now on."""
        k = self.parts.pop(component)
        z = component.at(self.cells.now)[k]
        self.rest += z
        self.take([component.low[k] - z, z - component.high[k]])

    def more(self, component, side, t):
        """Give a part more allowance to a side (0 down, 1 up) at t: as much again as it had, where the pool has it.
        False where the bound is near."""
        k = self.parts[component]
        had = abs((component.low if side == 0 else component.high)[k])
        if self.room[side] < 2 * had:
            self.gather(side, t)
        if not self.room[side] > LITTLE * self.most[side]:
            return False
        more = min(had, 0.5 * self.room[side])
        self.take([more, 0.0] if side == 0 else [0.0, more])
        component.allow(k, side, (component.low[k] - more) if side == 0 else (component.high[k] + more))
        return True

    def gather(self, side, t):
        """Take back what no part needs in the rest of its present step, and give each a small allowance anew."""
        way, moving = (1.0, -1.0)[side], []
        for component, k in self.parts.items():
            if component.line is None and component.sol is not None and component.end > t:
                ahead = component.part(self.slot, t, component.end)
                near = min(ahead) if side == 0 else max(ahead)
                bound = (component.low if side == 0 else component.high)[k]
                self.room[side] += way * (near - bound)
                moving.append((component, k, near))
        share = 0.25 * self.room[side] / max(self.count, len(self.parts))
        for component, k, near in moving:
            self.room[side] -= share
            component.allow(k, side, near - way * share)

    def write(self):
        """A moment wrote the level: the rest takes the difference. False where the room for it is gone."""
        v = float(self.cells.V[self.slot])
        by = v - self.sum()
        if by:
            self.rest += by
            self.take([-by, by])
            self.most = [max(a, b) for a, b in zip(self.most, self.room)]
        self.cells.run.log.put(self.slot, (self.cells.now, self.rest))
        return all(room > LITTLE * most for room, most in zip(self.room, self.most))

    # ---- what the run reads of it, as of a component

    def sum(self):
        now = self.cells.now
        return math.fsum((self.rest, *(c.at(now)[k] for c, k in self.parts.items())))

    def level(self, rates=True):
        self.cells.V[self.slot] = self.sum()
        self.cells.stamp[self.slot] = self.cells.epoch

    def part(self, i, a, b):
        """The coefficients of the level over the times from a to b."""
        found = np.sum([c.part(i, a, b) for c in self.parts], axis=0)
        return (found + self.rest).tolist()


def summed(own, parts, end):
    """The rows of the level of a stock from its own rows in the log and those of its parts (`state.Log`), which count
    from their first time on."""
    times = np.unique([row[0] for rows in (own, *parts) for row in rows])
    ends = np.append(times[1:], max(end, times[-1]))
    length = np.maximum(ends - times, 0.0)
    reads = times[:, None] + length[:, None] * jets.READS
    total, bent = np.zeros((len(times), jets.DEGREE + 1)), np.zeros(len(times), dtype=bool)
    slope, first = np.zeros(len(times)), np.zeros(len(times))
    for rows in (own, *parts):
        starts = np.array([row[0] for row in rows])
        at = np.searchsorted(starts, times, side='right') - 1
        for n in np.unique(at[at >= 0]).tolist():
            here, row = slice(*np.searchsorted(at, (n, n + 1))), rows[n]
            first[here] += row[1]
            if len(row) == 2:
                continue
            if len(row) == 3:
                slope[here] += row[2]
                first[here] += row[2] * (times[here] - row[0])
                continue
            t, _, whole, series = row
            u = np.append(
                2.0 * (reads[here] - t) / whole - 1.0, 2.0 * (times[here, None] - t) / whole - 1.0, axis=1
            )
            v = np.polynomial.chebyshev.chebval(u, series) - np.polynomial.chebyshev.chebval(-1.0, series)
            total[here] += v[:, :-1] - v[:, -1:]
            first[here] += v[:, -1]
            bent[here] = True
    total += slope[:, None] * (reads - times[:, None])
    series = (jets.SERIES @ jets.fitted(total.T)).T
    found = []
    for t, v, d, curved, whole, row in zip(
        *(x.tolist() for x in (times, first, slope, bent, length, series))
    ):
        found.append((t, v, whole, tuple(row)) if curved and whole else (t, v, d) if d else (t, v))
    return found
