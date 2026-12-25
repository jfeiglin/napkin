"""What a step must not pass: the one guard object, and the one walk that finds where it is passed.

A **quantity** is a sum over the leaves of a step (the levels, the time, the rates that sharing gives) and over the
curved outputs of the formulas that read them. Over a step each leaf is a polynomial (`jets.py`), so an affine
quantity is one too, and a curved one has bounds of its value, its slope and its bend over any piece.

A **guard** is a quantity with a low and a high edge. `Guard.passed` gives the first time in a step at which the
quantity is past an edge. It is certified: the walk halves the step until the bounds clear each piece, or show one
crossing in it, which it places. A walk that needs more than `HALVINGS` pieces stops the run by name
(`contact_uncertified`): it never says "nothing" without a proof.

The edges of a guard are its own: a bound, a switch or a sign that the step moves toward is met at its root (change
47); a watched condition changes at its band (change 46, `entry`).
"""

from __future__ import annotations

import math

import numpy as np

from napkin.engine.failures import SimulationError

from . import jets
from .jets import INF

HALVINGS = 4096
ULP = 4 * 2.2e-16  # of a time: the least width of a crossing


class Quantity:
    """`rest`, plus each leaf times its weight, plus each curved output times its weight. A leaf is the number of a
    slot; an output is (node, place). The same output in two parts has one weight, so what cancels is gone."""

    __slots__ = ('nodes', 'rest', 'weights')

    def __init__(self, weights, rest, nodes=()):
        if len(nodes) > 1:
            total = {}
            for output, w in nodes:
                total[output] = total.get(output, 0.0) + w
            nodes = tuple((output, w) for output, w in total.items() if w)
        self.weights, self.rest, self.nodes = weights, rest, nodes

    @property
    def holds(self):
        """Whether it is a number."""
        return not self.weights and not self.nodes

    @property
    def reaching(self):
        """Whether it is not affine, and `quiet.py` can bound it."""
        return bool(self.nodes) and all(node.reaches for (node, _), _ in self.nodes)

    def polynomial(self, leaves):
        """The coefficients of its affine part over the piece of `leaves` ({slot: coefficients})."""
        found = [self.rest] * (jets.DEGREE + 1)
        for leaf, w in self.weights.items():
            if w:
                found = [a + w * b for a, b in zip(found, leaves[leaf])]
        return found


def add(parts, signs=None):
    """The sum of quantities, or None where one has no value."""
    weights, rest, nodes = {}, 0.0, []
    for q, s in zip(parts, signs or [1.0] * len(parts)):
        if q is None:
            return None
        for leaf, w in q.weights.items():
            weights[leaf] = weights.get(leaf, 0.0) + s * w
        rest += s * q.rest
        nodes += [(output, s * w) for output, w in q.nodes]
    return Quantity(weights, rest, tuple(nodes))


class Node:
    """A formula that is not affine, during a step: the quantities that it reads, the tests that choose its
    branches, and the functions from the jets of the first to the jets of its outputs, and from their reaches
    (`quiet.py`; None for a formula that no setting reads)."""

    __slots__ = ('inputs', 'jets', 'reaches', 'tests')

    def __init__(self, inputs, tests, function, reaches=None):
        self.inputs, self.tests, self.jets, self.reaches = inputs, tests, function, reaches


class Sums:
    """The quantities of the moving values of a component or of a condition while a step holds its sides."""

    def __init__(self, leaves):
        self.found = {leaf: Quantity({leaf: 1.0}, 0.0) for leaf in leaves}  # {slot: its quantity, None: none}

    def combined(self, weights, rest, reads):
        """The quantity of a row over the slots `reads`, or None where it has no value."""
        if rest != rest:
            return None
        total, nodes = {}, []
        for w, slot in zip(weights, reads):
            if w != w:
                return None
            q = self.found.get(slot)
            if q is None:
                return None
            for leaf, v in q.weights.items():
                total[leaf] = total.get(leaf, 0.0) + w * v
            rest += w * q.rest
            nodes += [(output, w * v) for output, v in q.nodes]
        return Quantity(total, rest, tuple(nodes))

    def outputs(self, held, rows, tests, slots):
        """The quantities of the outputs of a formula from its rows (`emit.Held`): `slots` are its reads."""
        rows = [
            None if row is None else self.combined(row[0], row[1], [slots[k] for k in reads])
            for row, reads in zip(rows, held.row_reads)
        ]
        node = Node(rows, tests, held.jets, held.reaches) if held.curved else None

        made = {}

        def output(place):
            """The quantity of an output. A picked branch, a sum and a product with a factor that holds are made of the
            quantities of their parts, so what is the same in two of them cancels."""
            if place is None:
                return None
            if place[0] == 'row':
                return rows[place[1]]
            _, k, form = place
            if k not in made:
                made[k] = formed(form) or Quantity({}, 0.0, (((node, k), 1.0),))
            return made[k]

        def formed(form):
            if form is None:
                return None
            if form[0] == 'pick':
                return output(form[2] if tests[form[1]] else form[3])
            if form[0] == 'sum':
                return add([output(p) for _, p in form[1]], [s for s, _ in form[1]])
            one, other = output(form[1]), output(form[2])
            if one is None or other is None:
                return None
            if other.holds and (form[0] == 'mul' or other.rest):
                return add([one], [other.rest if form[0] == 'mul' else 1.0 / other.rest])
            return add([other], [one.rest]) if form[0] == 'mul' and one.holds else None

        return output(held.out), [tuple(map(output, places)) for places in held.side_out]


class Program:
    """The evaluation of some quantities over any piece of a step, from polynomials: `inputs` are the quantities
    whose affine parts it needs, each curved formula after those that it reads."""

    def __init__(self, quantities):
        self.order, self.place, self.inputs = [], {}, []
        waiting = [output[0] for q in quantities for output, _ in q.nodes]
        while waiting:
            node = waiting[-1]
            if node in self.place:
                waiting.pop()
                continue
            more = [
                output[0]
                for q in node.inputs
                if q is not None
                for output, _ in q.nodes
                if output[0] not in self.place
            ]
            if more:
                waiting += more
                continue
            waiting.pop()
            self.place[node] = len(self.order)
            first = len(self.inputs)
            self.inputs += node.inputs
            self.order.append((node, first, len(self.inputs)))
        self.first = len(self.inputs)
        self.inputs += quantities

    def polynomials(self, leaves):
        """The affine part of each input over the piece of `leaves`; NaN for one that has no value."""
        none = [math.nan] * (jets.DEGREE + 1)
        return [none if q is None else q.polynomial(leaves) for q in self.inputs]

    def __call__(self, ranges):
        """The jet of each quantity, from the jets of the affine parts."""
        done = []

        def whole(k):
            q, found = self.inputs[k], ranges[k]
            if q is None or found[0] != found[0]:
                return None
            for (node, place), w in q.nodes:
                part = done[self.place[node]][place]
                if part is None:
                    return None
                found = jets.add(found, part if w == 1.0 else jets.mul(part, jets.constant(w)))
            return found

        for node, a, b in self.order:
            done.append(node.jets([whole(k) for k in range(a, b)], node.tests))
        return [whole(k) for k in range(self.first, len(self.inputs))]


class Hull:
    """The jets of quantities over one whole piece, given by the coefficients of its leaves. Each curved formula has
    its jets once, for all the quantities that read it."""

    def __init__(self, leaves, length):
        self.leaves, self.length, self.done = leaves, length, {}

    def __call__(self, q):
        """The jet of a quantity over the piece, or None where it has no value."""
        waiting = [output[0] for output, _ in q.nodes]
        while waiting:
            node = waiting[-1]
            if node not in self.done:
                inputs = [i for i in node.inputs if i is not None]
                more = [output[0] for i in inputs for output, _ in i.nodes if output[0] not in self.done]
                if more:
                    waiting += more
                    continue
                self.done[node] = node.jets([i and self.whole(i) for i in node.inputs], node.tests)
            waiting.pop()
        return self.whole(q)

    def whole(self, q):
        """The jet of a quantity whose formulas have theirs."""
        found = jets.ranged(q.polynomial(self.leaves), self.length)
        if found[0] != found[0]:
            return None
        for (node, place), w in q.nodes:
            part = self.done[node][place]
            if part is None:
                return None
            found = jets.add(found, part if w == 1.0 else jets.mul(part, jets.constant(w)))
        return found


def simple(program):
    """The reading of the walk for one quantity whose edges are numbers: (its jet, 1, 1, 0) or None."""

    def read(ranges):
        (found,) = program(ranges)
        return None if found is None else (found, 1.0, 1.0, 0.0)

    return read


def compared(program, width, factor):
    """The reading of the walk for the gap of a comparison, whose edges are parts of its band: (the jet of the
    gap, the least and the largest band over the piece, the most that the band changes in an hour) or None."""

    def least(j):
        return 0.0 if j[0] <= 0 <= j[1] else min(abs(j[0]), abs(j[1]))

    def read(ranges):
        gap, a, b = program(ranges)
        if gap is None or a is None or b is None:
            return None
        low = max(width, factor * least(a), factor * least(b))
        high = max(width, factor * max(abs(a[0]), abs(a[1]), abs(b[0]), abs(b[1])))
        return gap, low, high, factor * max(abs(a[2]), abs(a[3]), abs(b[2]), abs(b[3]))

    return read


def at(read, polynomials, x):
    """The reading at the part `x` of the piece."""
    return read([jets.constant(jets.value(c, x)) for c in polynomials])


def first(read, polynomials, start, end, low, high, strict, tolerance, last=INF):
    """The first time in (start, end] at which a quantity is past an edge, and the edge (-1 or 1); or None.

    The edges are `low` and `high` times the band of the reading, None for no edge. A quantity on its edge is past
    it unless `strict`. A crossing on a piece that starts after `last` does not count. A piece where the quantity has no value ends at the first time that has none, with the
    edge 0."""
    walked = 0

    def past(q, side):
        edge = low if side < 0 else high
        if edge is None:
            return False
        beyond = (q[0][0] - edge * q[1]) * side
        return beyond > 0 or (beyond == 0 and not strict)

    stack = [(polynomials, start, end, None, None)]
    while stack:
        pieces, start, end, opening, closing = stack.pop()
        if start > last:
            return None
        length = end - start
        found = read([jets.ranged(c, length) for c in pieces])
        clear_low = clear_high = False
        if found is not None:
            jet, least, most, change = found
            pad = 1e-15 * max(abs(jet[0]), abs(jet[1])) if jet[0] > -INF and jet[1] < INF else 0.0
            floor = None if low is None else max(low * least, low * most)
            ceiling = None if high is None else min(high * least, high * most)
            clear_low = low is None or jet[0] - pad > floor
            clear_high = high is None or jet[1] + pad < ceiling
            if clear_low and clear_high:
                continue
        closing = closing or at(read, pieces, 1)
        opening = opening or at(read, pieces, 0)
        if found is not None and opening is not None and closing is not None:
            rising, falling = jet[2] >= change, jet[3] <= -change  # past the change of the band
            a, b, arc = opening[0][0], closing[0][0], length * length / 8
            if not clear_low:
                clear_low = (
                    (rising and not past(opening, -1))
                    or (falling and not past(closing, -1))
                    or min(a, b) - max(0.0, jet[5]) * arc - pad > floor
                )
            if not clear_high:
                clear_high = (
                    (falling and not past(opening, 1))
                    or (rising and not past(closing, 1))
                    or max(a, b) + max(0.0, -jet[4]) * arc + pad < ceiling
                )
            if clear_low and clear_high:
                continue
            side = 1 if clear_low else -1
            if (clear_low or clear_high) and past(closing, side) and (falling if side < 0 else rising):
                edge = low if side < 0 else high
                x = _placed(read, pieces, length, edge, side, past, opening, closing, tolerance)
                return min(start + x * length, end), side
        if length <= tolerance:
            if closing is None or past(closing, -1) or past(closing, 1):
                return end, 0 if closing is None else -1 if past(closing, -1) else 1
            continue
        walked += 1
        if walked > HALVINGS:
            raise SimulationError(
                f'no bound shows where a condition changes near {start} h', kind='contact_uncertified'
            )
        middle = start + 0.5 * length
        halves = [jets.halves(c) for c in pieces]
        right = [h[1] for h in halves]
        between = at(read, right, 0)
        stack.append((right, middle, end, between, closing))
        stack.append(([h[0] for h in halves], start, middle, opening, between))
    return None


def _placed(read, pieces, length, edge, side, past, opening, closing, tolerance):
    """The part of a piece at which a quantity that moves one way passes an edge: the end of a bracket of the
    width `tolerance`, from the side that is past it (the Illinois rule, with a halving each fifth turn)."""

    def beyond(q):
        return (q[0][0] - edge * q[1]) * side

    low, high, f, g, last = 0.0, 1.0, beyond(opening), beyond(closing), 0
    for turn in range(1, 200):
        if (high - low) * length <= tolerance:
            break
        x = low - f * (high - low) / (g - f) if g != f and turn % 5 else 0.5 * (low + high)
        margin = 0.4 * tolerance / length
        x = min(max(x, low + margin), high - margin)
        if not low < x < high:
            break
        q = at(read, pieces, x)
        if q is None:
            return x
        if past(q, side):
            high, g, f = x, beyond(q), f / 2 if last == 1 else f
            last = 1
        else:
            low, f, g = x, beyond(q), g / 2 if last == -1 else g
            last = -1
    return high


class Guard:
    """A quantity of a component that a step must not take past an edge.

    `back`: the quantity starts on the wrong side of its edge by a rounding, and `back` is the side of its own way.
    Then the edges are the band around it: past the band on the other side it is a crossing, and past the band on
    its own side the edge is `root` from there on. `what` and `key` name what the guard stands for: a bound of a
    stock, a side of a formula, a setting that must not be below zero, a held stock that is set free, or the bend
    where a capacity takes over from a request."""

    __slots__ = ('back', 'high', 'key', 'low', 'quantity', 'root', 'strict', 'what')

    def __init__(self, what, key, quantity, low, high, back=0, root=0.0, strict=False):
        self.what, self.key, self.quantity, self.low, self.high = what, key, quantity, low, high
        self.back, self.root, self.strict = back, root, strict

    def doubt(self, model):
        """The first part of the step at which the quantity can be past an edge by its `model` (`passed`), or None."""
        if model is None or not model[1] < INF:
            return 0.0
        strict = self.strict or self.back != 0
        return next((u for u, _ in doubts(padded(model), 0.0, self.low, self.high, strict)), None)

    def passed(self, hull, start, end, last=INF, model=None):
        """The first time in (start, end] at which the quantity is past an edge, or None. `hull` is that of the
        step. A time after `last` does not count: the step ends there. `model` is a polynomial of a quantity that is not
        affine, and how far the quantity can be from it (`quiet.py`)."""
        if model is None or not model[1] < INF:
            model, whole = None, hull(self.quantity)
            if whole is not None and whole[0] > -INF and whole[1] < INF:
                pad = 1e-15 * max(abs(whole[0]), abs(whole[1]))
                if whole[0] - pad > self.low and whole[1] + pad < self.high:
                    return None
        else:
            model = padded(model)
        low = None if self.low == -INF else self.low
        high = None if self.high == INF else self.high
        search = Search(self.quantity, hull.leaves, model, start, end, last)
        found = None
        if self.back and model and (model[0][0] - (high if self.back > 0 else low)) * self.back > model[1]:
            found = start, self.back
        found = found or search(0.0, low, high, self.strict or self.back != 0)
        if found is None or found[1] != self.back or not self.back:
            return found and found[0]
        part = (found[0] - start) / (end - start)
        if part >= 1:
            return None
        low, high = (self.root, None) if self.back > 0 else (None, self.root)
        found = search(part, low, high, False)
        return found and found[0]


class Search:
    """The search of a quantity over one step for its first time past an edge. The `model` (a polynomial and how far the
    quantity can be from it) clears what it can, and the walk looks at the formulas only where it does not."""

    def __init__(self, quantity, leaves, model, start, end, last):
        program = Program([quantity])
        self.read, self.pieces, self.model = simple(program), program.polynomials(leaves), model
        self.start, self.end, self.last = start, end, last

    def __call__(self, part, low, high, strict):
        """What `first` finds from a part of the step on."""
        length, tolerance = self.end - self.start, ULP * (1 + self.end)
        for u, v in doubts(self.model, part, low, high, strict) if self.model else ((part, 1.0),):
            pieces = self.pieces
            if (u, v) != (0.0, 1.0):
                pieces = jets.restricted(np.array(pieces).T, u, v).T.tolist()
            a, b = self.start + u * length, self.end if v == 1 else self.start + v * length
            if a > self.last:
                return None
            found = first(self.read, pieces, a, b, low, high, strict, tolerance, self.last)
            if found is not None:
                return found
        return None


def padded(model):
    """A model with the rounding of its reads."""
    return model[0], model[1] + 1e-14 * max(map(abs, model[0]))


def doubts(model, part, low, high, strict):
    """The parts of the step, from `part` on, in which a quantity can be past an edge, or come to it. On its edge it is
    past it unless `strict`."""
    c, miss = model
    low, high = -INF if low is None else low, INF if high is None else high
    if part > 0:
        c = jets.restricted(np.array([c]).T, part, 1.0)[:, 0].tolist()
    stack, open_ = [(c, part, 1.0)], None
    while stack:
        c, u, v = stack.pop()
        least, most = min(c), max(c)
        below, above = low - (least - miss), most + miss - high  # how far past each edge it can be
        if (below <= 0 and above <= 0) if strict else (below < 0 and above < 0):
            if open_ is not None:
                yield open_, u
                open_ = None
        elif v - u < 1e-3 or most - least <= miss or most + miss < low or least - miss > high:
            open_ = u if open_ is None else open_
            if most + miss < low or least - miss > high:  # it is past an edge
                yield open_, v
                return
        else:
            middle = 0.5 * (u + v)
            left, right = jets.halves(c)
            stack += [(right, middle, v), (left, u, middle)]
    if open_ is not None:
        yield open_, 1.0


def toward(what, key, quantity, now, side, width, root=0.0):
    """The guard of a quantity that must stay on the side `side` of `root`, and is at `now`."""
    gap = (now - root) * side
    if gap > 0:
        return Guard(what, key, quantity, *((root, INF) if side > 0 else (-INF, root)), root=root)
    away = max(width, width - gap)
    low, high = (root - away, root + width) if side > 0 else (root - width, root + away)
    return Guard(what, key, quantity, low, high, side, root)


def entry(read, pieces, start, end, side, crossing):
    """The first change of the side of a watched comparison in (start, end]: (its time, the new side) or None. The
    side changes at the band. Where the gap changes its sign within the tolerance `crossing` after that, the change
    is at the root instead (change 46)."""
    tolerance = ULP * (1 + end)
    if side == 0:
        found = first(read, pieces, start, end, -1, 1, True, tolerance)
    elif side > 0:
        found = first(read, pieces, start, end, 1, None, False, tolerance)
    else:
        found = first(read, pieces, start, end, None, -1, False, tolerance)
    if found is None:
        return None
    t, length = found[0], end - start
    if side:
        low, high = (t - start) / length, min((t + crossing - start) / length, 1.0)
        q = at(read, pieces, high)
        if q is not None and q[0][0] * side <= 0:
            while (high - low) * length > tolerance:
                x = 0.5 * (low + high)
                if not low < x < high:
                    break
                q = at(read, pieces, x)
                if q is None or q[0][0] * side <= 0:
                    high = x
                else:
                    low = x
            t = start + high * length
    return t, side_at(read, pieces, min((t - start) / length, 1.0))


def side_at(read, pieces, x):
    """The side of a comparison at a part of a piece: -1, 0, 1, or None where it has no value."""
    q = at(read, pieces, x)
    if q is None:
        return None
    gap, band = q[0][0], q[1]
    return 0 if abs(gap) <= band else 1 if gap > 0 else -1


class Guards:
    """The guards of a mode. Those of one leaf, as the bounds of stocks are, get their look at a step together."""

    def __init__(self, guards):
        one = [g for g in guards if len(g.quantity.weights) == 1 and not g.quantity.nodes]
        self.one, self.others = one, [g for g in guards if len(g.quantity.weights) != 1 or g.quantity.nodes]
        self.leaves = [next(iter(g.quantity.weights)) for g in one]
        self.weights = np.array([[w] for g in one for w in g.quantity.weights.values()], dtype=float)
        self.rests, self.lows, self.highs = (
            np.array([[getattr(place, name)] for place in places], dtype=float)
            for name, places in (('rest', [g.quantity for g in one]), ('low', one), ('high', one))
        )

    def __iter__(self):
        return iter([*self.one, *self.others])

    def move(self, name, bound):
        """The guard of a bound, by what it is and its key, is at another place from now on."""
        for n, guard in enumerate(self.one):
            if (guard.what, guard.key) == name:
                guard.root = bound
                guard.low, guard.high = (bound, INF) if guard.key[1] > 0 else (-INF, bound)
                self.lows[n], self.highs[n] = guard.low, guard.high

    def near(self, leaves):
        """The guards that the coefficients of the leaves do not clear for the whole step."""
        if not self.one:
            return self.others
        values = np.array([leaves[leaf] for leaf in self.leaves]) * self.weights + self.rests
        pad = 1e-15 * np.abs(values).max(axis=1, keepdims=True)
        clear = ((values - pad > self.lows) & (values + pad < self.highs)).all(axis=1)
        return [*(self.one[k] for k in np.flatnonzero(~clear)), *self.others]
