"""What the answer of a solve rests on, as data of its problem: `Answer.account`.

Each rank of the selection order narrows the face by equalities (`ranked`, `fair`), and each equality comes from the
program of a rank and stands at a number of the problem. An `Account` names these: so a reader can say for how long
the answer rests on the same, and give it again by equations, where the numbers of the problem move.

An **item** is what an equality stands on: `('l', j)` or `('u', j)`, the lower or the upper bound of column j;
`('L', i)` or `('U', i)`, a bound of row i; `('s', c)`, claim c served in full; `('z', c)`, claim c not served; and
`('t', c, a)`, claims c and a served in one part of their requests. The programs of a solve have the numbers 1, 2 and
so on, in their order; what a program gives counts for those after it.
"""

from __future__ import annotations

from typing import NamedTuple

import numpy as np

from .kept import BASIC


class Level(NamedTuple):
    """The claims of a part that a program of fair sharing holds at one level: the number of the program, and the
    number in `Account.levels` of the level that the part had reached before (`above`, or -1). A claim whose columns
    the programs up to that number fix has a level of its own (`fixed`)."""

    claims: list
    above: int
    program: int
    fixed: bool


class Account:
    """What the answer of a solve rests on (see the module).

    - `pins`: pairs of an item and the number of the program whose dual made it an equality for every later rank; an
      item whose two sides are one number has a dual of either sign, and the item is the side of that sign;
    - `objectives`: the number of the program of each objective;
    - `levels`: the `Level`s of fair sharing;
    - `served`: the claims that are served in full;
    - `unserved`: {a claim that no answer serves: (the number of the last program before the one that says so, the
      optimum of that one as a sum over items, pairs of an item and its multiplier in author units)}.

    A claim whose columns the ranks before its tier fix is in none of these: it follows from the pins."""

    def __init__(self, w):
        self.w, self.programs, self.objectives, self.levels, self.served, self.unserved = w, 0, [], [], [], {}
        self.pins, self.rows = [], []  # `rows`: the item of each row that fair sharing added
        self.low, self.high = {}, {}  # what gave a bound of a column of the face
        self.sides = {}  # the item of each row that a pin made an equality
        self.columns_done, self.rows_done = np.zeros(w.n, dtype=bool), np.zeros(w.m, dtype=bool)

    def column(self, j, upper):
        """The item that gives column j of the face its upper or its lower bound."""
        return (self.high if upper else self.low).get(j, ('u' if upper else 'l', j))

    def row(self, i, upper):
        """The item of row i of the face."""
        if i in self.sides:
            return self.sides[i]
        return self.rows[i - self.w.m] if i >= self.w.m else ('U' if upper else 'L', i)

    def join(self, items):
        """The face has these rows more; one of two claims with one level is an equality."""
        self.rows += items
        self.rows_done = np.r_[self.rows_done, [item[0] == 't' for item in items]]

    def pin(self, run, least):
        """The columns and the rows of the face that rest with a dual above `least` in `run` are equalities from now
        on, on the side of the sign of the dual. A later dual of either sign is one of that side."""
        for done, status, dual, item, sides in (
            (self.columns_done, run.columns, run.d, self.column, (self.low, self.high)),
            (self.rows_done, run.rows, run.y, self.row, (self.sides,)),
        ):
            n = len(done)
            there = np.flatnonzero((status[:n] != BASIC) & (np.abs(dual[:n]) > least) & ~done)
            items = {i: item(i, dual[i] < 0) for i in there.tolist()}
            self.pins += [(one, self.programs) for one in items.values()]
            for side in sides:
                side.update(items)
            done[there] = True

    def held(self, claims, above, fixed=False):
        """These claims have a level after the present program; the number of the level."""
        self.levels.append(Level(claims, above, self.programs, fixed))
        return len(self.levels) - 1

    def no_service(self, claim, kept, run, least):
        """No answer serves a claim: `run`, of the instance `kept`, maximizes its service."""
        w, terms = self.w, []
        for j in np.flatnonzero(np.abs(run.d) > least).tolist():
            item, by = self.column(j, run.d[j] < 0), run.d[j] / w.scale[j]
            if item[0] in 'sz':  # a claim of this one column
                by /= w.arrays.F.data[w.arrays.F.indptr[item[1]]]
            terms.append((item, float(by)))
        for i in np.flatnonzero(np.abs(run.y) > least).tolist():
            item, by = self.row(i, run.y[i] < 0), run.y[i]
            if i < w.m:
                by *= w.row_scale[i]
            elif item[0] == 's':
                by *= kept.row_lower[i] / w.request[item[1]]
            terms.append((item, float(by)))
        self.unserved[claim] = self.programs, terms
