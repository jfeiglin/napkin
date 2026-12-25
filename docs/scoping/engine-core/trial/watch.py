"""The search for the time at which a watched condition changes: of a trigger, a gate, a reset or a check.

A condition changes only where a comparison under it changes its side. A `Watch` holds the side of each (-1, 0 for
equal within the band, 1) and finds the first time at which one changes, over the present steps of the components
that the condition reads: a certified walk of each gap (`guards.entry`; change 46: at the band, or at the root where
that is within the tolerance of a contact). It costs nothing between the changes of what it reads.
"""

from __future__ import annotations

from napkin.engine.failures import SimulationError

from . import jets
from .emit import FAULTS, MISSING
from .flows import needed
from .guards import ULP, Program, Sums, compared, entry, first, side_at


class Watch:
    """A condition: the slot of its value, `what` it is for (`test`, `reset`, `gate`, `check`) and `which` one, and
    its number, the order of its creation.

    `clear` is the time to which no side changes, and `hit` the time of a change that the run waits for."""

    def __init__(self, cells, slot, what, which, number):
        self.cells, self.slot, self.what, self.which, self.number = cells, slot, what, which, number
        self.items, self.S, self.version = None, [], 0
        self.leaves, self.components = {}, {}
        self.clear, self.hit, self.crossed, self.checks, self.placed = 0.0, None, None, None, False

    def reset(self, now):
        """What the condition reads changed: it is searched again from now on."""
        for component in self.components:
            component.watches.pop(self, None)
        self.items, self.components, self.checks = None, {}, None
        self.clear, self.hit, self.crossed, self.placed = now, None, None, False
        self.version += 1

    def close(self):
        """Nothing waits for the condition any more."""
        self.reset(self.clear)
        self.version = -1

    def open(self):
        """Find the definitions that move under the condition, and the components that move them."""
        cells = self.cells
        self.leaves, self.items = {}, []
        self.items = needed(cells, [self.slot], {0}, {}, leaves=self.leaves)
        self.components = {c: None for i in self.leaves for c in cells.home[i].components}
        for component in self.components:
            component.watches[self] = None
        self.S = [0] * sum(item.held.count for item in self.items)
        cells.pull(self.slot)
        for item in self.items:
            if item.held.tied:
                try:
                    item.held.start(cells.V, item.b, self.S, item.c)
                except FAULTS:
                    self.S[item.c] = -1
            elif self.what != 'check' and any(side.strict for side in item.held.sides):
                raise SimulationError(
                    f'{cells.names[item.slot] or "a condition"}: a strict threshold on a value that moves has no first '
                    'instant',
                    kind='strict_threshold',
                )

    def compare(self):
        """The comparisons that count on the present sides: (the item, the number of its gap, the evaluation of the
        gap and its operands, the reading of the walk)."""
        cells = self.cells
        sums, self.checks = Sums([0, *self.leaves]), []
        for item in self.items:
            held = item.held
            sums.found[item.slot], parts = held.outputs(sums, cells.V, item.b, self.S, item.c, item.moves)
            for j, part in enumerate(parts):
                if part[0] is not None:
                    program = Program(list(part))
                    reading = compared(program, held.widths[j], cells.tools.factor)
                    self.checks.append((item, j, program, reading))

    def pieces(self, a, b):
        """The coefficients of each leaf over the times from a to b."""
        found = {0: (a + jets.RAMP * (b - a)).tolist()}
        for i in self.leaves:
            found[i] = self.cells.home[i].part(i, a, b)
        return found

    def place(self, leaves):
        """Set each side to that of the start of a piece; whether one changed. The side that the search has just
        crossed stays: the start of the piece is within a rounding of it."""
        changed = False
        for _ in range(len(self.S) + 2):
            turned = False
            if self.checks is None:
                self.compare()
            for item, j, program, read in self.checks:
                now = side_at(read, program.polynomials(leaves), 0)
                held = item.held.side_of(self.S, item.c)[j]
                if now is None or (item.slot, j) == self.crossed:
                    continue
                if item.held.tied:
                    now = 1 if now >= 0 else -1
                if now != held:
                    item.held.turn(self.S, item.c, j, now)
                    turned = changed = True
                    if item.held.tied:
                        break
            if not turned:
                break
            self.checks = None
        return changed

    def search(self, limit, crossing):
        """The first change of a side in (`clear`, `limit`], which the sides then have: its time, or None. The
        components have a step that covers these times."""
        a = self.clear
        leaves = self.pieces(a, limit)
        placed, self.placed = self.placed, True
        if self.place(leaves) and placed:
            return a  # what the condition reads jumps where a step begins
        best = None
        for item, j, program, read in self.checks:
            pieces, side = program.polynomials(leaves), item.held.side_of(self.S, item.c)[j]
            if item.held.tied and j == 0:  # the key in force stays while the asked key is on its band
                found = first(read, pieces, a, limit, -1, None, True, ULP * (1 + limit))
                found = found and (found[0], -1)
            else:
                found = entry(read, pieces, a, limit, side, crossing)
            if found is not None and (best is None or found[0] < best[0]):
                best = found[0], found[1], item, j
        self.crossed = None
        if best is None:
            self.clear = limit
            return None
        t, side, item, j = best
        if side is None:
            side = 0  # no value from here on: the read of the condition says so
        item.held.turn(self.S, item.c, j, side)
        self.clear, self.checks, self.crossed = t, None, (item.slot, j)
        if len(self.S) > 1:  # what the other comparisons read can jump there
            self.place(self.pieces(t, limit))
        return t

    def held(self):
        """The answer of the condition on the present sides, at the levels that the slots hold."""
        V = self.cells.V
        for item in self.items:
            try:
                V[item.slot] = item.held.value(V, item.b, self.S, item.c)
            except FAULTS:
                V[item.slot] = MISSING
        return V[self.slot]
