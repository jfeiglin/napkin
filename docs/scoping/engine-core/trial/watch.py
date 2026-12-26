"""The search for the time at which a watched condition changes: of a trigger, a gate, a reset or a check.

A condition changes only where a comparison under it changes its side. A `Watch` holds the side of each (-1, 0 for
equal within the band, 1) and finds the first time at which one changes, over the present steps of the components
that the condition reads: a certified walk of each gap (`guards.entry`; change 46: at the band, or at the root where
that is within the tolerance of a contact). It costs nothing between the changes of what it reads.

**No first instant.** The run waits for the first instant at which a trigger, a gate or a reset holds. A comparison that
moves holds from its band on where it is `<=`, `>=` or `==` (closed), and only past its band where it is `<`, `>` or
`!=` (open); under a `not` it is the other way round. So by the ways of the whole condition (`emit.Writer.ways`), a
comparison can make it true only past the band: then no first instant is there, and the run stops by name as soon as
that comparison counts and moves (`strict`). A number that jumps where a closed comparison ends is no such place: the
change is at the first time past the band.
"""

from __future__ import annotations

from contextlib import contextmanager

from . import jets
from .emit import FAULTS, MISSING, along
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
        self.opens, self.halts = (
            False,
            False,
        )  # whether a comparison has no first instant; one counts now, and moves

    def reset(self, now):
        """What the condition reads changed: it is searched again from now on."""
        for component in self.components:
            component.watches.pop(self, None)
        self.items, self.components, self.checks = None, {}, None
        self.clear, self.hit, self.crossed, self.placed, self.halts = now, None, None, False, False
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
        self.opens = self.what != 'check' and bool(self.strict(lambda item: item.held.ways))

    def strict(self, counting):
        """The comparisons, as (slot of the item, number), that can make the condition true only past their band, among
        the ways that `counting` gives for an item (None: it rises with all that it reads)."""
        found, ways = set(), {self.slot: {1}}
        for item in reversed(self.items):
            mine = ways.get(item.slot)
            rows = counting(item) if mine else ()
            for what, k, way in [('read', k, 1) for k in range(len(item.moves))] if rows is None else rows:
                if what == 'read':
                    ways.setdefault(item.moves[k], set()).update(along(way, w) for w in mine)
                elif any(way * w > 0 if what == 'open' else way * w == -1 for w in mine):
                    found.add((item.slot, k))
        return found

    def halted(self, leaves):
        """Whether a comparison that has no first instant counts at the start of a piece, and moves on it."""
        with self.sided() as V:
            strict = self.strict(lambda item: item.held.counting(V, item.b, self.S, item.c))
        for item, j, program, _ in self.checks:
            if (item.slot, j) in strict and not program.inputs[program.first].holds:
                rows = program.polynomials(leaves)
                size = 1e-14 * max(abs(v) for c in rows for v in c)  # what rounding moves holds
                if any(max(c) - min(c) > size for c in rows):
                    return True
        return False

    def compare(self):
        """The comparisons that count on the present sides: (the item, the number of its gap, the evaluation of the
        gap and its operands, the reading of the walk)."""
        factor, sums, self.checks = self.cells.tools.factor, Sums([0, *self.leaves]), []
        with self.sided() as V:
            for item in self.items:
                held = item.held
                sums.found[item.slot], parts = held.outputs(sums, V, item.b, self.S, item.c, item.moves)
                for j, part in enumerate(parts):
                    if part[0] is not None:
                        program = Program(list(part))
                        reading = compared(program, held.widths[j], factor)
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
        if self.opens and self.halted(leaves):
            self.halts = True
            return a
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

    @contextmanager
    def sided(self):
        """The slots, while those of the definitions under the condition have their answers on the present sides: a
        number that jumps with a yes/no reads it there."""
        V = self.cells.V
        saved = [(item.slot, V[item.slot]) for item in self.items]
        self.held()
        yield V
        for slot, v in saved:
            V[slot] = v

    def held(self):
        """The answer of the condition on the present sides, at the levels that the slots hold."""
        V = self.cells.V
        for item in self.items:
            try:
                V[item.slot] = item.held.value(V, item.b, self.S, item.c)
            except FAULTS:
                V[item.slot] = MISSING
        return V[self.slot]
