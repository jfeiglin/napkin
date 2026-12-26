"""What holds until a number comes to zero: the margins of a step, from all that the mode rests on.

Some parts of a mode hold while numbers of theirs are not below zero, and no formula gives these numbers over a step:

- a **held stock** leaves its bound where its net rate moves it off;
- a **rest** ends where the share of a side comes to its end;
- an **arm** of a sharing ends where one of its rows fails (`arms.py`);
- the **answer of a declared solver** has another basis where a number of its certificate fails (`decide.py`).

Each such **holder** gives its margins from a state, and a step reads them with its rates. From there on they are one
list, and each is a guard like the bounds and the switches (`guards.py`): one walk finds the first guard that is
passed. There is one rule for what happens: the time is placed by the margin itself, not by the polynomial of its
reads, the step ends there, and the component decides again.

A margin comes with two sizes: how far below zero its rounding can bring it, and how far the polynomial of its reads
may be from it. Where it may be near zero and the polynomial is not so near to it, a shorter part of the step is read.

The proof that a step has seen each of its settings (`quiet.py`) is no margin. It bounds what lies between the reads,
so no number at the reads shows where it fails, and it says nothing about the mode.
"""

from __future__ import annotations

import numpy as np

from . import jets
from .guards import Guard, Quantity
from .jets import INF

PAST = 10  # the sizes by which a margin is clear of zero: a step ends where one is just past its own size
ROUGH = 1e-7  # the part of its size that the polynomial of a rate may differ from it


class Holder:
    """What holds while its margins do. `state()` is what they need of the state last read; `margins(states)` gives a
    row for each state and a column for each margin, and the two sizes of each column. `met` is what the component is
    told of the end of a column: {column: [(what, key)]}. `known`: the state is made of the margins already, so to look
    at them at each read costs nothing."""

    __slots__ = ('known', 'margins', 'met', 'state')

    def __init__(self, state, margins, met=(), known=False):
        self.state, self.margins, self.met, self.known = state, margins, dict(met), known


class Margins:
    """The margins of a part of a step."""

    def __init__(self, holders):
        self.holders, self.states = holders, [[] for _ in holders]

    def read(self):
        """Read the state of each holder."""
        for holder, states in zip(self.holders, self.states):
            states.append(holder.state())

    def passed(self):
        """Whether a margin that is known, and that held at the first read, is past its edge at the last one, however
        near to it the polynomial is: then it ends before, and what comes later says nothing of the step."""
        for holder, states in zip(self.holders, self.states):
            if holder.known and len(states) > 1:
                (first, last), _, rough = holder.margins([states[0], states[-1]])
                if (last < np.minimum(-rough, 2 * first)).any():
                    return True
        return False

    def clear(self):
        """Fit the polynomials. Whether each of them says where its margin ends."""
        found = [holder.margins(states) for holder, states in zip(self.holders, self.states)]
        self.firsts = np.cumsum([0, *(len(near) for _, near, _ in found)])
        if not self.firsts[-1]:
            return True
        values, near, rough = (np.hstack(part) for part in zip(*found))
        self.fits, self.loose = jets.fitted(values), 4 * jets.missed(values)
        # What is past its edge at the start is on its way back, or stays so. A margin that is known held when it was
        # made, but for `PAST` sizes: past by more, and never back at its edge, it was lost before the first read.
        first = np.minimum(values[0], self.fits[0])
        known = np.repeat([holder.known for holder in self.holders], np.diff(self.firsts))
        lost = known & (values.max(axis=0) < -near)
        back = np.where(lost, np.minimum(-2 * first, 2 * PAST * near), -2 * first)
        self.edges = np.maximum(near, back) + 1e-300
        return not ((self.fits.min(axis=0) <= self.loose) & (self.loose > rough)).any()

    def guards(self):
        """([the guard of each margin that may end in the step], {its leaf: the coefficients})."""
        if not self.firsts[-1]:
            return [], {}
        edges = np.maximum(self.edges, self.loose)
        ends = np.flatnonzero((self.fits < -edges).any(axis=0)).tolist()
        leaves = {('read', n): self.fits[:, n].tolist() for n in ends}
        guards = [
            Guard('margin', n, Quantity({leaf: 1.0}, 0.0), -edges[n], INF, strict=True)
            for n, leaf in zip(ends, leaves)
        ]
        return guards, leaves

    def left(self, columns):
        """How far each of some margins is from its end at the state last read, in parts of its edge: below zero it is
        past it."""
        found, of = np.empty(len(columns)), np.searchsorted(self.firsts, columns, side='right') - 1
        for h in set(of.tolist()):
            mine = columns[of == h]
            values, _, _ = self.holders[h].margins([self.holders[h].state()])
            with np.errstate(over='ignore'):
                found[of == h] = 1 + values[0, mine - self.firsts[h]] / self.edges[mine]
        return found

    def met(self, columns):
        """What the component is told of the end of some margins."""
        found = []
        for n in columns:
            h = int(np.searchsorted(self.firsts, n, side='right')) - 1
            found += self.holders[h].met.get(n - int(self.firsts[h]), ())
        return found
