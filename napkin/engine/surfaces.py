"""The switches of the rates of a moving set: how a segment meets one, and the rest on it
(docs/language/numerics.md, "Contacts and placement"; docs/design/decisions.md, change 38).

A switch is a pair of operands whose order selects a piece of a rate (`integrate.surfaces_of`), for
example `3 L/h if this.stock <= 10 L else 0 L/h`: g = left - right, with the comparison band of the two
(docs/language/numerics.md, "The comparison band"). Off its band, a segment takes the side where g is.
At a contact, the rates of change of g decide (`case`): σ− along the field with the switch on its lower
side (g < 0), σ+ with it on its upper side, each read as the change of g over a short time h after the
contact (`leaving`). To the second order, that change is h times the mean of σ at the contact and h
later: σ and h/2 times the second derivative of g. So where σ is in its band, or the second derivative
turns it within h, the second derivative decides (a tangent). A switch of `min`, `max`, `clip` or `abs`
is at a contact anywhere in its band. A switch at which a rate steps (`stepping`) is at a contact only
on the switch: where its two sides are equal to their roundoff (`on_switch`), where the method located
it, or where the method rests on it. Elsewhere in its band, it keeps the side that the steps up to
that time held, where nothing at that time changed what it reads and its g goes on moving in the
direction in which it moved at their end (`Run.held_side`, `motion`); else it holds its band, as its
comparison does there, to its first exit (the band rule, docs/language/numerics.md).

| Case | σ− and σ+ | What the segment does |
| --- | --- | --- |
| crossing | the same sign | takes the side toward which both move |
| sliding | σ− > 0 > σ+ | rests on the switch (`Rest`) |
| repelling | σ− < 0 < σ+ | the side rule: the side of the threshold, with a trace entry (`REPEL`) |
| tangent | σ in its band | the sign of the second derivative of g on that side; where it is zero too, of the first derivative that is not, to the fourth |

The side of the threshold is the side that its comparison takes at equality (the band of the switch,
sign 0: `this.stock <= 10 L` holds at 10 L). Where one side moves the state away and the other along
the switch, or where a tangent makes the case a rest or a repelling switch, the segment takes the side
of the threshold, and the step leaves its band where the first derivatives decide. A switch of `min`,
`max`, `clip` or `abs` has one rate on its two sides at the surface: a contact takes the side to which
it moves the state, or its band where it moves to neither (`stepping` names the switches whose rates
step).

σ is the derivative of g along the field (`Slope`): the chain rule through the formulas that g reads
(`core/derivatives.py`), or, where g reads a value whose derivative the engine does not have (a rate of
another set, a keyed read, the level of another way), a one-sided difference along the field
(`difference`). Its band is the comparison factor of what it adds: each store's part of the traffic of
the store.

**The rest** (change 38: the solution of Filippov). Where each side moves the state onto the switch, the
state rests on it. Each rate is α times its rate on the lower side plus 1 - α times its rate on the
upper side, α = σ+ / (σ+ - σ−), so that g stays at zero; α is found again at each evaluation of the rates.
Several switches that rest at once: corner 0 of the rest puts every switch on its upper side and corner
j puts switch j on its lower side, and α solves the equivalent control A α + b = 0, where b_i is σ_i at
corner 0 and A_ij is σ_i at corner j less b_i (`control`). The answer is unique where A is well
conditioned and α is in [0, 1]^k; else the run stops (`sliding_undetermined`). The rest ends where an α
reaches 0, where the upper side no longer moves the state onto its switch and the segment leaves on it,
or 1, on the lower side.

**The bound of a stock** is a surface with one side: the inside of the range of the stock, the only side
that its level takes. A store on its bound (`numerics.on_bound`, `StockFaces.flags`) is held there,
unless its net rate moves it inside by more than RELEASE_FACTOR of the gross traffic at the store
(`released`; in the roundoff of that test, its individual rates before cancellation decide,
`released_exactly`). A held store moves at the net rate that the test leaves it (`held_net`, `held_nets`:
zero where it stays). Every method takes the flags of its stores just after an instant by one rule
(`held_flags`; docs/design/decisions.md, change 10).
"""

from __future__ import annotations

import itertools
import math
import weakref
from functools import partial

import numpy as np

from ..core import expr as nodes
from ..core.derivatives import ONE, TABLE, ZERO
from ..core.errors import digits
from ..core.fold import PARTS, fold
from ..core.units import rational
from ..expressions import names_in
from .continuous.integrate import comparison_side, steps, switched
from .continuous.loop import stopped
from .failures import UNREAD, SimulationError
from .numerics import (
    DIFFERENCE_OPERANDS_ROUNDOFF,
    DIFFERENCE_STEP,
    EPSILON,
    LEAVING_STEP,
    RELEASE_EXACT_FACTOR,
    RELEASE_FACTOR,
    SLIDING_CONDITION,
    SLOPE_ROUNDOFF,
    SUM_ROUNDOFF,
)

# The cases of a switch at a contact that are not a side (`classify`).
REST, REPEL = 'rest', 'repel'
# What `meaning` gives for a value whose derivative the engine does not have (`gradient`).
UNKNOWN = object()


def case(lower, upper):
    """The case of a switch at a contact (see the module) from what `leaving` gives on its lower side and
    on its upper side: a side (-1, 1, or 0 for the side of the threshold), `REST` or `REPEL`. A rest or a
    repelling switch where a σ at the contact is in its band or has the other sign (a tangent) is the side
    of the threshold."""
    (down, (minus, low)), (up, (plus, high)) = lower, upper
    found = classify(down, up)
    if found in (REST, REPEL) and (sign(minus, low), sign(plus, high)) != (down, up):
        return 0
    return found


def classify(lower, upper):
    """The case of the signs of σ− and σ+ (see the module)."""
    if lower == upper:
        return lower  # crossing, or along the switch on both sides
    if lower > 0 > upper:
        return REST
    if lower < 0 < upper:
        return REPEL
    if lower > 0:
        return 1  # the lower side moves the state onto the switch, the upper side along it
    if upper < 0:
        return -1
    return 0  # one side moves the state away, the other along the switch


def sign(value, band):
    """The sign of a value beyond its band, else 0."""
    return 1 if value > band else -1 if value < -band else 0


def on_switch(pair, values, comparisons):
    """Whether a state is on a switch: its two sides (`values`) are equal to the roundoff of their size,
    SUM_ROUNDOFF of the size that sets their comparison band (its floor, or the larger side), as two
    sums that are equal in exact arithmetic are."""
    gap, band = comparisons.gap_band(*pair, *values)
    return abs(gap) * comparisons.factor <= SUM_ROUNDOFF * band


def leaving(slopes, rates, t, y, first):
    """For each switch of `slopes`, the sign of the change of its g over a short time h after time t, from
    the state y along the field `rates(t, y)` (the rate of each store; `first`, the rates at t and y), and
    (σ, its band) at t: a slope `slope(t, y, rates)` gives (σ, its band) at a time and a state along the
    rates there, read right after them. The switches share the evaluations of the field. h is the step
    of a difference of the time (`difference`). To the second order the change is h times the mean of σ
    at t and at t + h on the state that a step along `first` reaches. Where that mean is in its band, σ
    at t + h on the state of a step of the classical Runge-Kutta method decides: the sign of the first
    derivative of g that is not zero, to the fourth; and where a field is the same at the middle and at
    the end of the step, the state moves on the line. 0 where that is in its band too."""
    here = [slope(t, y, first) for slope in slopes]
    h = LEAVING_STEP * max(1.0, abs(t))
    line = y + h * first
    end = rates(t + h, line)
    later = [slope(t + h, line, end) for slope in slopes]
    found = [sign(a[0] + b[0], a[1] + b[1]) for a, b in zip(here, later, strict=True)]
    if all(found):
        return list(zip(found, here, strict=True))
    middle = rates(t + h / 2, y + h / 2 * first)
    if not (np.array_equal(middle, first) and np.array_equal(end, first)):
        third = rates(t + h / 2, y + h / 2 * middle)
        last = rates(t + h, y + h * third)
        there = y + h / 6 * (first + 2 * middle + 2 * third + last)
        at = rates(t + h, there)
        found = [way or sign(*slope(t + h, there, at)) for way, slope in zip(found, slopes, strict=True)]
    return list(zip(found, here, strict=True))


def stepping(sources, formulas, keyed=()):
    """The switches at which a rate steps: those of the operations whose value is a yes/no (`integrate.steps`:
    a comparison, a membership) in some expressions and in the formulas that they read (`formulas`: a
    name -> its node), and the switches of keyed reads (`keyed`: their keys and their filters), where the
    row that a read selects changes. The corners of an operation made of pieces (`min`, `max`, `clip`,
    `abs`) do not step."""
    found, seen, pending = set(keyed), set(), list(sources)
    while pending:
        source = pending.pop()
        if source in seen:
            continue
        seen.add(source)
        pending += [formulas[name] for name in names_in(source) if name in formulas]
        for node in nodes.breadth_first(source):
            found.update(steps(node))
    return frozenset(found)


def gradient(pair, place, meaning):
    """The derivative of g = left - right of a switch by each store that it reads and by the time, as
    nodes ({the row of the store, or 't': its node}), through the formulas that it reads: `meaning(name)`
    gives the node of a formula, None for a value that holds through the segment, or `UNKNOWN`. None
    where g reads a value whose derivative is unknown."""
    g = nodes.binary('sub', *pair)
    reads, seen, pending = set(), set(), [g]
    while pending:
        for name in nodes.names(pending.pop()):
            if name in seen:
                continue
            seen.add(name)
            if name == 't' or name in place:
                reads.add(name)
                continue
            found = meaning(name)
            if found is UNKNOWN:
                return None
            if found is not None:
                pending.append(found)

    def known(by):
        def value(part):
            if isinstance(part, nodes.Const):
                return ZERO
            if isinstance(part, nodes.Ref):
                if part.name == by:
                    return ONE
                if part.name == 't' or part.name in place:
                    return ZERO
                found = meaning(part.name)
                return ZERO if found is None else _through(found)
            return PARTS

        return value

    return {
        ('t' if name == 't' else place[name]): fold(g, TABLE, known(name), name) for name in sorted(reads)
    }


def _through(node):
    """The derivative of a formula is the derivative of its node (`fold` sends it)."""
    return (yield node)


class Slope:
    """The rate of change of g = left - right of a switch along a field (`along`), from the derivative of
    g by the stores and the time (`gradient`); `nodes` is None where it has none, and the rate of change
    is a difference along the field (`difference`). With `parts`, the nodes that it reads read their
    large parts by their names (`Parts`)."""

    def __init__(self, pair, place, meaning, parts=None):
        self.pair = pair
        found = gradient(pair, place, meaning)
        self.nodes = found
        if found is not None:
            named = (lambda node: node) if parts is None else parts.named
            self.rows = np.array([key for key in found if key != 't'], dtype=np.int64)
            self.by_rows = [named(found[key]) for key in found if key != 't']
            self.by_time = None if 't' not in found else named(found['t'])

    def same(self, place, meaning):
        """Whether the derivative of its switch, found again from nothing, is the one that it holds: the
        check of a slope that an instance takes from another of the same structure (`Sparse._slope`)."""
        return gradient(self.pair, place, meaning) == self.nodes

    def along(self, read, rates, traffic, factor):
        """(σ, its band) at a time and a state: `read(node)` gives the value of a node there, `rates` the
        rate of each store along the field, `traffic` the gross traffic at each store (what flows in and
        out), whose comparison factor is the band of a store's part."""
        by_rows = np.array([_value(read, node) for node in self.by_rows], dtype=float)
        by_time = 0.0 if self.by_time is None else _value(read, self.by_time)
        parts = by_rows * rates[self.rows]
        sigma = float(np.sum(parts)) + by_time
        band = factor * (float(np.sum(np.abs(by_rows) * traffic[self.rows])) + abs(by_time))
        return sigma, band + SLOPE_ROUNDOFF * (float(np.sum(np.abs(parts))) + abs(by_time))


def _value(read, node):
    if isinstance(node, nodes.Const) and type(node.value) in (int, float):
        return float(node.value)
    return float(read(node))


# The size of a part of a derivative of a switch, written out (each node of it each time that it
# appears), from which the part is read by a name of its own (`Parts`).
PART_SIZE = 32
# The name of each part that a reader reads by its name (`Parts`), while its node lives: the names of a
# model have no spaces and no angle brackets.
_NAMES = weakref.WeakKeyDictionary()
_COUNT = itertools.count()


class Parts:
    """The large parts of the derivatives of the switches of a set (`Slope`), each read by a name of its
    own.

    The derivative of a switch goes through the formulas that it reads (`gradient`), and the chain rule
    writes a part that it needs in several places (a factor and its derivative) in each of them: the node
    of a derivative is small, but its code (`core.evaluation`), which writes each part where it appears,
    can have hundreds of thousands of characters for a deep chain of formulas, which take a tenth of a
    second to compile. `named(node)` gives a node with each part that has at least PART_SIZE nodes
    written out read by a name of its own, and `nodes` the node of each such name, which reads its own
    large parts by their names. A reader reads a name once at a time and state (`Sparse._side`), where
    the code first gets to it: a part is compiled once and computed once there, with the arithmetic that
    it has in place, so the derivative has the same value, and a failure is where it was (a choice reads
    only the side that it takes).

    Three kinds of parts stay in place. The operands of a switch (of a comparison, `abs`, `min`, `max`,
    `clip` and `within`) keep their nodes, so that the branches of a segment find their switch
    (`integrate.branch_expression`). A test (a comparison, `and`, `or`, `not`) stays where the branches
    decide it. A part whose value is a literal (`literal(node)` is not None: `Comparisons.literal_value`)
    stays, as a sum of literals rounds to its exact value (`Comparisons.literal_sum`) and a name is no
    literal."""

    def __init__(self, literal):
        self.literal = literal
        self.nodes = {}  # a name -> the node of its part
        self._sizes = {}  # a node -> its size written out
        self._made = {}  # a node -> the node that reads its large parts by their names

    def named(self, root):
        """`root` with each of its large parts read by its name (see the class)."""
        self._size(root)
        made, stack = self._made, [(root, False)]
        while stack:
            node, ready = stack.pop()
            if node in made:
                continue
            if isinstance(node, (nodes.Ref, nodes.Const, nodes.Compare)) or (
                isinstance(node, nodes.Call) and switched(node)
            ):
                made[node] = node
            elif not ready:
                stack.append((node, True))
                stack.extend((child, False) for child in node.children if child not in made)
            else:
                made[node] = _rebuilt(node, [self._read(child) for child in node.children])
        return made[root]

    def _read(self, part):
        """A part of a node where it appears: its name, for a large part (see the class), else its node."""
        node = self._made[part]
        if (
            self._sizes[part] < PART_SIZE
            or isinstance(part, (nodes.Compare, nodes.BoolOp))
            or (isinstance(part, nodes.Unary) and part.op == 'not')
            or not nodes.names(part)
            or self.literal(part) is not None
        ):
            return node
        name = _NAMES.get(node)
        if name is None:
            name = _NAMES[node] = f'<part {next(_COUNT)} of a derivative>'
        self.nodes[name] = node
        return nodes.ref(name)

    def _size(self, root):
        sizes, stack = self._sizes, [(root, False)]
        while stack:
            node, ready = stack.pop()
            if node in sizes:
                continue
            if not ready:
                stack.append((node, True))
                stack.extend((child, False) for child in node.children if child not in sizes)
            else:
                sizes[node] = 1 + sum(sizes[child] for child in node.children)


def _rebuilt(node, children):
    """The node of the kind and the operation of `node`, with `children` (in the order of its own)."""
    if isinstance(node, nodes.Binary):
        return nodes.binary(node.op, *children)
    if isinstance(node, nodes.Unary):
        return nodes.unary(node.op, *children)
    if isinstance(node, nodes.IfElse):
        return nodes.if_else(*children)
    if isinstance(node, nodes.BoolOp):
        return nodes.boolean(node.op, children)
    return nodes.call(node.function, children)


def _changes(pair, side_at, t, y, rates):
    """(the change of each operand of `pair` times 2h, the roundoff of those changes times 2h, h) by a
    one-sided difference along the field `rates` from the state y at time t (`side_at(t, y)`: a reader of
    the values of nodes), of the second order: each operand at t, t + h and t + 2h on the line of the
    field, with h the cube root of ε times the time (at least one hour), where the errors of the
    difference and of the roundoff of the operands are about the same."""
    h = DIFFERENCE_STEP * max(1.0, abs(t))
    reads = [side_at(t + k * h, y + k * h * rates) for k in range(3)]
    a = [read(pair[0]) for read in reads]
    b = [read(pair[1]) for read in reads]
    left = 4 * (a[1] - a[0]) - (a[2] - a[0])
    right = 4 * (b[1] - b[0]) - (b[2] - b[0])
    roundoff = DIFFERENCE_OPERANDS_ROUNDOFF * sum(
        w * (abs(x) + abs(z)) for w, x, z in zip((3, 4, 1), a, b, strict=True)
    )
    return (left, right), roundoff, h


def difference(pair, side_at, t, y, rates, factor):
    """(σ, its band) by a one-sided difference of g along the field `rates` from the state y at time t
    (`side_at(t, y)`: a reader of the values of nodes), of the second order (`_changes`). Its band is the
    comparison factor of the change of each operand and the roundoff of the operands."""
    (left, right), roundoff, h = _changes(pair, side_at, t, y, rates)
    return (left - right) / (2 * h), (factor * (abs(left) + abs(right)) + roundoff) / (2 * h)


def motion(pair, side_at, t, y, rates, comparisons):
    """The direction in which g = left - right of a switch moves at time t from the state y along the
    field `rates` (the rate of each store at t and y; `side_at(t, y)`: a reader of the values of nodes):
    1 or -1, or 0 where it is at rest. The rate of each side is a one-sided difference along the field,
    of the second order (`_changes`), as in `difference`. g is at rest where the two rates differ by no
    more than their comparison band (docs/language/numerics.md, "The comparison band"): the comparison
    factor times the largest of the floor of the comparison, per hour, and the two rates; and no more
    than the roundoff of the difference, from that of the operands. So a rate that a rebuild moves by
    its roundoff gives the same direction."""
    (left, right), roundoff, h = _changes(pair, side_at, t, y, rates)
    left, right = left / (2 * h), right / (2 * h)
    band = comparisons.factor * max(comparisons.floor(*pair), abs(left), abs(right))
    return sign(left - right, max(band, roundoff / (2 * h)))


def departing(pair, t, y, side_at, rates, comparisons, located=False, held=None):
    """The side of a comparison of two values that move at time t and the state y: off its band, the side
    where it is; on the switch (`on_switch`, or `located`: the step before located it), the sign of its
    change over a short time along the field `rates(t, y)` (`leaving`, by differences: `difference`), 0
    where that is in its band too; elsewhere in its band, the side that the steps through t held where
    its gap moves on in the direction in which it moved at their end (`held(gap)`: the side and that
    direction, `Run.held_side`; `motion`), else 0: the two values are equal there, to the first exit
    from the band (the band rule). None where the state cannot read it."""
    side = side_at(t, y)
    factor = comparisons.factor

    def slope(at, state, field):
        return difference(pair, side_at, at, state, field, factor)

    try:
        values = side(pair[0]), side(pair[1])
        found = comparison_side(pair, side, comparisons, values)
        if found:
            return found
        if not (located or on_switch(pair, values, comparisons)):
            kept, direction = held(comparisons.gap_band(*pair, *values)[0]) if held is not None else (0, 0)
            if kept and motion(pair, side_at, t, y, rates(t, y), comparisons) == direction:
                return kept
            return 0
        ((way, _),) = leaving((slope,), rates, t, y, rates(t, y))
        return way
    except UNREAD:
        return None


class Rest:
    """The switches `pairs` at rest (see the module) on the other sides `signs`: its corners, the sides
    of the switches at each (corner 0, every switch on its upper side; corner j, switch j on its lower
    side), and α at the last state where its equivalent control has an answer (`update`)."""

    def __init__(self, pairs, signs):
        self.pairs = tuple(pairs)
        upper = {**signs, **dict.fromkeys(self.pairs, 1)}
        self.corners = (upper, *({**upper, pair: -1} for pair in self.pairs))
        self.alpha = np.full(len(self.pairs), 0.5)

    def update(self, sides):
        """α at a state, each in [0, 1], from σ_i at each corner there (`sides`: switches by corners). A
        state where the control has no answer (a trial state of the solver) keeps α of the last."""
        found = control(sides)
        if found is not None:
            self.alpha = np.clip(found, 0.0, 1.0)
        return self.alpha

    def blend(self, values):
        """The values at rest from their values at each corner (corner 0 first): corner 0 and α_j times
        the change of each corner j from it, which is α times the lower side and 1 - α times the upper
        side for one switch."""
        upper = values[0]
        return upper + sum(a * (value - upper) for a, value in zip(self.alpha, values[1:], strict=True))


def control(sides):
    """α of the equivalent control A α + b = 0 (see the module) from σ_i at each corner (`sides`:
    switches by corners), or None where A is singular."""
    b = sides[:, 0]
    a = sides[:, 1:] - b[:, None]
    if not np.all(np.isfinite(a)) or not np.all(np.isfinite(b)):
        return None
    try:
        return np.linalg.solve(a, -b)
    except np.linalg.LinAlgError:
        return None


def equivalent_control(sides, at, pairs):
    """α of the rest that starts at time `at` on the switches `pairs` (`control`): the run stops by name
    where it is not unique, where A is not well conditioned (`numerics.SLIDING_CONDITION`) or α is not in
    [0, 1]^k (docs/design/decisions.md, change 38)."""
    b = sides[:, 0]
    a = sides[:, 1:] - b[:, None]
    condition = np.linalg.cond(a) if np.all(np.isfinite(a)) and np.all(np.isfinite(b)) else math.inf
    found = control(sides) if condition <= SLIDING_CONDITION else None
    if found is None or not np.all((found >= 0) & (found <= 1)):
        names = ', '.join(map(text, pairs))
        if found is not None:
            said = (
                f'their alphas would be {", ".join(digits(x) for x in found)}, and each must be from 0 to 1'
            )
        elif condition * EPSILON < 1:
            said = (
                f'the condition number of the matrix of their equivalent control is {digits(condition)}, above '
                f'{digits(SLIDING_CONDITION)}'
            )
        else:
            said = 'the matrix of their equivalent control is singular'
        raise SimulationError(
            stopped(
                at,
                f'the state rests on the switches {names} at once, and their average rates have no unique '
                f'answer ({said}): change the model so that the switches rest one at a time',
            ),
            kind='sliding_undetermined',
        )
    return found


def text(pair):
    """The name of a switch in the trace and in a failure: its two sides, as the program writes them."""
    return f'{nodes.notation(pair[0])} against {nodes.notation(pair[1])}'


# ---- the bound of a stock -----------------------------------------------------------------------------


def released(away, traffic, precision=0.0):
    """The one test of a release (see the module): whether the net rate `away` from a bound (positive away
    from it) releases its stock, that is, whether it is above RELEASE_FACTOR of the gross `traffic` at the
    stock. 1 where it is above, -1 where it is not, and 0 where the test cannot tell: the rate is in the
    roundoff of a sum of the rates (SUM_ROUNDOFF of the traffic) of the edge, or, with `precision`, not
    below the edge by that roundoff and in `precision` of the traffic of zero (the precision of the rates
    of a solver). Then the individual rates decide (`released_exactly`), or rates found again. Also for
    arrays."""
    gap = away - RELEASE_FACTOR * traffic
    near = (
        (traffic != 0)
        & (gap >= -SUM_ROUNDOFF * traffic)
        & ((abs(gap) <= SUM_ROUNDOFF * traffic) | (abs(away) <= precision * traffic))
    )
    return ((gap > 0) * 2 - 1) * (1 - near)


def released_exactly(incoming, outgoing, uncertainty=0):
    """(the net rate of a store on its bound, and whether it is unresolved) from its individual accepted
    rates `incoming` and `outgoing`, compared exactly before cancellation: the net where it is above
    RELEASE_FACTOR of their sum, else 0. Where the numerical `uncertainty` of the rates still spans that
    edge, the store keeps its face, with a net of 0, and the tie is unresolved."""
    inward = sum(map(rational, incoming))
    outward = sum(map(rational, outgoing))
    net, gross = inward - outward, inward + outward
    excess = abs(net) - gross * RELEASE_EXACT_FACTOR
    unresolved = bool(uncertainty and abs(excess) <= rational(uncertainty))
    return (float(net) if excess > 0 and not unresolved else 0.0), unresolved


def held_net(net, traffic, terms):
    """The net rate of one store on its bound after the test of a release (`released`): `net` where it
    releases the store, 0 where it holds it, and where the test cannot tell, what its individual rates
    give (`terms()`: incoming, outgoing; `released_exactly`)."""
    found = released(abs(net), traffic)
    if not found:
        return released_exactly(*terms())[0]
    return net if found > 0 else 0.0


def held_nets(net, traffic, held, terms):
    """`held_net` of each store of the mask `held`, for arrays: the individual rates of a store
    (`terms(i)`) are read only where the test cannot tell; the net of another store is as it is."""
    result = net.copy()
    for i in np.flatnonzero(held).tolist():
        result[i] = held_net(float(net[i]), float(traffic[i]), partial(terms, i))
    return result


def held_flags(
    low,
    high,
    nets,
    name,
    who='local sharing has no rates that hold',
    moves='its sharing',
    going=None,
    rests=None,
):
    """The flags of the stores that stay on their bounds just after an instant: the one rule of
    every method (docs/design/decisions.md, change 10). A store rests on a bound while its rates keep
    it there. Where its rates with it held move it off, it is free just after: its flag is cleared,
    and the rates are found again. Where its rates with it free move it back past the bound that it
    left, no rates hold just after the instant (held, they move it off; free, back past it), and the
    run stops, naming the store.

    `low` and `high` flag the stores held on their lower and upper bounds: the stores on them by the
    one test of a stock on its bound (`numerics.on_bound`, `StockFaces.flags`). `nets(low, high, watched)`
    gives the net rate into each store (what flows in less what flows out) with those flags, after
    the test of a release (`held_nets`, or `released_exactly` with the measured uncertainty of the rates)
    for each store of `watched`: a net within it is zero. The values of other stores are not read.
    `name(i)` names a store. Each bound is left on its own: a store on both of its bounds (lower and
    upper equal) that a net rate moves up leaves its lower bound and stays on its upper. Gives the
    flags that hold.

    A store that the instant finds inside the band of one bound, off it, where the steps through the
    instant moved it toward that bound (`going`, of each store: 1 toward its upper bound, -1 toward its
    lower, else 0; `Run.approaching`), is free first. Where its net rate with it free moves it on toward
    that bound by more than its comparison band (`rests`, of each store: `StockFaces.rests`), it stays
    free, and the method finds where it meets the bound, at its root. Else the instant stops it or turns
    it there, and it counts as on the bound (docs/language/numerics.md, "The band rule")."""
    low, high = np.array(low, dtype=bool), np.array(high, dtype=bool)
    on = np.zeros(low.size, dtype=bool)
    if going is not None:
        on = (high & ~low & (going > 0)) | (low & ~high & (going < 0))
        low, high = low & ~on, high & ~on
    while True:
        low, high, net = _releases(low, high, nets, name, who, moves, on)
        stopped = on & ~(going * net > rests) if on.any() else on
        if not stopped.any():
            return low, high
        on = on & ~stopped
        low, high = low | (stopped & (going < 0)), high | (stopped & (going > 0))


def _releases(low, high, nets, name, who, moves, on):
    """The release of `held_flags`, from the flags `low` and `high`, with the net of each store of `on`
    after the test of a release too: (the flags that hold, the net rate into each store with them)."""
    net = nets(low, high, low | high | on)
    for _ in range(2 * low.size + 1):
        from_low, from_high = low & (net > 0), high & (net < 0)
        if not (from_low | from_high).any():
            break
        low, high = low & ~from_low, high & ~from_high
        free = (from_low | from_high) & ~(low | high)
        net = nets(low, high, low | high | free | on)
        back = (free & from_low & (net < 0)) | (free & from_high & (net > 0))
        if back.any():
            i = int(np.flatnonzero(back)[0])
            raise SimulationError(no_rates(name(i), bool(from_low[i]), who, moves), kind='chattering')
    return low, high, net


def no_rates(store, lower, who='local sharing has no rates that hold', moves='its sharing'):
    """The failure of a store that no rates hold just after an instant (`held_flags`)."""
    return (
        f'{store}: {who} just after the moment: held at its {"lower" if lower else "upper"} '
        f'bound, {moves} moves it off, and free, back past it; the rates switch back and forth at its bound'
    )


def record_tie(recorder, t, store, net, traffic, error):
    """Publish an unresolved decision once at its accepted stock and moment."""
    for entry in reversed(recorder.trace):
        if entry.t != t:
            break
        if entry.part == store and entry.detail('departure') is not None:
            return
    band = RELEASE_FACTOR * traffic
    recorder.entry(
        t,
        'settle',
        store,
        near=((store, 'stock departure', abs(float(net)) - float(band), float(error)),),
        departure=(float(net), float(traffic), float(band), float(error)),
    )
