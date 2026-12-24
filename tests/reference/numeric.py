"""The numerical mode of the reference: the timeline of `run.py` with another way to move between moments.

The exact mode (`network.py`) holds each moving value as a polynomial with fractions as coefficients. It
refuses a motion that no such polynomial states. This mode goes forward in steps. On a step each moving
value is a `Curve` (`curve.py`): the polynomial of degree 6 through its values at 7 nodes. The moments, the
stages, the triggers, the bands, the kept sides and the contacts are those of the exact mode: the same code
reads a curve as it reads a polynomial. This module adds four things.

**A step** (`NumericRun._solved`). The levels at the nodes solve `level = start + the integral of the net rate`,
where the net rate at a node is what the reference's own evaluator and its own sharing give for the levels at
that node (`_rates`): rule E of `sharing.py`, or the selection order of `order.py` in fractions for a declared
solver. So a limit or a coefficient that moves needs no rule of its own. This is the implicit method of
Radau of order 11, which is stable for a stiff set. A step holds one branch of each comparison of a rate, also
past the time where the comparison changes: each function of a step is smooth, and the run goes only to the
first change.

**The length of a step.** No step is longer than `step`, which the caller gives: a method that chooses its own
steps can pass over a narrow peak and never see it. A step is made shorter until, also at times between its
nodes, the slope of each level is its net rate and each rate is on its polynomial (`_missed`), and until
each watched condition is resolved.

**The sides at a moment** (`_settle`). A comparison of a rate whose two sides are equal at the moment starts as
equal, and then takes the side to which the motion of the last answer moves it, until no side changes. So
a value crosses its switch, or leaves a switch that both sides push away from on the side that holds at
equality. Where the sides come round again, no side holds and the state rests on the switch
(docs/design/decisions.md, change 38): the rates are the average of the rates of the two sides, with the
weight at each node that keeps the difference at zero (`Rest`). Members of a `priority(...)` whose moving keys
are equal rest in the same way (change 52), with one unknown less than members. Where more than one answer
holds, the run is not covered.

**What a step cannot pass.** A rate can have no value past a switch, or a slope without end as a stock runs
empty (a square root). The steps then get shorter and shorter toward that time. Inside the band of the
comparison or of the bound, the run counts as there (`_arrivals`).

`judge.py` runs a program with two lengths of the step, and gives the difference as the error.
"""

import itertools
import math
from dataclasses import dataclass, field
from fractions import Fraction
from statistics import NormalDist

import numpy as np
from scipy import special

from . import network
from .curve import CHECK, INTEGRAL, RADAU, START, STEP, Curve, Grid, N, Short, known, sampled
from .errors import Diagnostic, NotCovered, RunFailed
from .evaluate import FUNCTIONS, Ev, _rate_setting, label
from .poly import Poly, plain, poly
from .run import Entry, Run

TINY = Fraction(1, 1000)  # of a band: a difference this small at a moment is zero
ARRIVED = 1e-8  # h: a step that must be shorter than this ends at what stops it (`_arrivals`)
LEAST = 1e-9  # h: a step this short passes over a kink of the rates
ROUNDING = 1e-15  # the relative size of the rounding of a level
SOLVED = 1e-13  # the relative change of the last iteration of a step
RESOLVED = 1e-9  # the largest error of a curve whose root the run looks for, as a part of its size
SETTLED = 40  # the most sides that a settling tries one after the other
MIXES = 64  # the most combinations of sides and rests that a settling tries
MEMBERS = 5  # the most members of a rest of equal keys
UNSTABLE = 1e6  # the largest condition number of a rest with one answer (numerics.md)
ARRAYS = {
    'exp': np.exp,
    'expm1': np.expm1,
    'ln': np.log,
    'log1p': np.log1p,
    'sqrt': np.sqrt,
    'erf': special.erf,
    'pow': np.power,
}


class NoStep(Exception):
    """The iteration of a step does not converge."""


class Unanswered(NotCovered):
    """The sides and the rests that a settling tries have no answer. Another choice of them can have one."""


class Arrived(Exception):
    """The run counts as at a bound or a switch that its steps approach: the moment settles again."""


class NumericEv(Ev):
    """The evaluator of the numerical mode. In the mode 'germ' a moving value is a `Curve` on the step that the
    run tries. The side of a comparison of a rate comes from the run (`hold`): one step never mixes two
    branches."""

    numeric = True

    def __init__(self, *args, **options):
        super().__init__(*args, **options)
        if not hasattr(self.shared, 'settings'):
            self.shared.settings = {}  # the settings that this assembly has read, each a curve or a number
            self.shared.node = None  # the node at which an assembly takes them
            self.shared.moved = False  # whether one of them moves
            self.shared.direct = 0  # inside a reading of the motion itself (`natural`)

    # --- values ------------------------------------------------------------------------------------

    def setting(self, c):
        if self.unknowns is None:
            return super().setting(c)
        if c not in self.shared.settings:
            self.shared.settings[c] = super().setting(c)
        return self.shared.settings[c]

    def now(self, x):
        """A value at the node of the assembly."""
        if not isinstance(x, Poly) or self.shared.node is None:
            return x
        self.shared.moved = True
        if isinstance(x, Curve):
            return Fraction(float(x.v[self.shared.node]))
        return x(Fraction(float(self.run.grid.tau[self.shared.node])))

    def same_kind(self, x, y, sym=None):
        """A coefficient of a solve that moves has its value at the node. A product or a quotient of two values
        that move is a curve; a sum keeps an exact line of the time, whose root is exact."""
        numbers = [isinstance(v, (Poly, Fraction, int)) for v in (x, y)]
        if isinstance(x, Poly) != isinstance(y, Poly) and not all(numbers):
            return self.now(x), self.now(y)
        if isinstance(y, Poly) and (sym == '/' or (sym == '*' and isinstance(x, Poly))):
            self.run.curved = True
            y = sampled(y, self.run.grid)
        return x, y

    def smooth(self, name, values):
        """A function whose value is no fraction (`FUNCTIONS`)."""
        what = (
            f'{name}({", ".join(str(float(v)) if isinstance(v, (Fraction, int)) else "..." for v in values)})'
        )
        if not all(isinstance(v, (Fraction, int, Poly)) for v in values):
            raise NotCovered(f'the function {name} of an unknown of a solve')
        try:
            if not any(isinstance(v, Poly) for v in values):
                return Fraction(FUNCTIONS[name](*(float(v) for v in values)))
            self.run.curved = True
            curves = [sampled(v, self.run.grid) for v in values]
            with np.errstate(all='ignore'):
                v = ARRAYS[name](*(curve.v for curve in curves))
            known(v, self.run.grid, what)
        except (ArithmeticError, ValueError):
            raise RunFailed(f'{what} has no value') from None
        largest = float(np.abs(v).max())
        return Curve(self.run.grid, v, largest * (1 + (curves[0].size if name == 'exp' else 0)))

    def nonnegative(self, cell, number, what):
        """A request or a capacity by the rule of its sign (docs/design/decisions.md, changes 48, 50 and 51): zero
        where it is below zero inside its band; past it the run stops, at the time where it leaves its band,
        which is a stop of the motion."""
        edge = self.band(cell, Fraction(0), Fraction(0), Fraction(0))
        value = self.shared.settings.get(cell)
        if self.shared.node == 0:
            if isinstance(value, Poly) and (root := (value + edge).first_root()) is not None:
                self.run.passable = min(self.run.passable, root)
            falls = not isinstance(value, Poly) or value.sign_after() < 0
            if number < -edge * (1 + TINY) or (number < 0 and falls and number <= -edge * (1 - TINY)):
                raise RunFailed(f'{what}: a {cell.name} below zero')
            if self.run.noting and isinstance(value, Poly):
                breach = (value + edge).first_root()
                if breach is not None:
                    self.shared.stops.append(breach)
                    self.run.breaches.add(breach)
        return max(number, Fraction(0))

    def cell(self, c):
        """A rate that something else reads while a switch rests: its average (`Rest`)."""
        run = self.run
        if not (run.resting and run.corner is None and self.mode == 'germ' and _rate_setting(c)):
            return super().cell(c)
        total, read = Fraction(0), run.read_rests
        for picks in itertools.product(*(range(len(rest.corners)) for rest in run.resting)):
            run.corner, run.read_rests = run.merged(picks), set()
            try:
                value = super().cell(c)
                if not run.read_rests:
                    return value
            finally:
                run.corner, run.read_rests = None, read
            total = total + value * run.weight(picks)
        return total

    def band(self, a, b, x, y):
        """The band of a comparison. Its floor is the same for the whole run, once the setup has made the model."""
        run, key = self.run, (*self.contact_key((a, b)), 'band')
        if run.declared_formulas is None:
            return super().band(a, b, x, y)
        if key not in run.floors:
            run.floors[key] = super().band(a, b, Fraction(0), Fraction(0))
        return max(run.floors[key], run.factor * abs(x), run.factor * abs(y))

    # --- the sides of comparisons ----------------------------------------------------------------------

    def _of_rate(self):
        """Whether what is read is a rate of the step, whose sides the run holds."""
        return self.mode == 'germ' and not self.shared.watched and not self.shared.direct

    def sided(self, x, y, operands, edges=()):
        if self._of_rate() and self.shared.rate_sides is None:
            return self.hold(self.contact_key(operands), x, y, operands)
        return super().sided(x, y, operands, edges)

    def order(self, x, y, operands, edges=(), kept=0):
        if self._of_rate():
            return self.hold(('==', *self.contact_key(operands)), x, y, operands)
        return self.natural(x, y, operands, edges, kept)

    def ranked(self, c):
        """The classes of a keyed projection, with the pairs of its members as the run holds them."""
        if not c.key_field or not self._of_rate():
            return super().ranked(c)
        for _, member, connection in c.items:
            ranked = self.run.ranks.setdefault(self.attr(member, c.key_field), set())
            ranked.add(('rate', self.deref(connection)))
        return self.classes(c, self.pair_side)

    def pair_side(self, one, other):
        """The order of the keys of two members, the same for each endpoint that ranks them."""
        (x, a), (y, b) = one, other
        turn = -1 if label(b) < label(a) else 1
        if turn < 0:
            x, y, a, b = y, x, b, a
        return turn * self.hold(('order', a, b), x, y, (a, b))

    def hold(self, key, x, y, operands):
        """The side of a comparison of a rate in the step that the run tries: the one that the corner of a rest
        gives, else the one that the settling chose, else, at its first read, the side on which it is, and
        zero inside its band but where the step before held a side. While the run notes the changes of the
        step, the read also gives the side to which the motion moves it (`natural`)."""
        run = self.run
        difference = plain(poly(x) - poly(y))
        run.differences[key] = difference
        if run.corner is not None and key in run.corner and not isinstance(difference, Poly):
            run.widths[key] = self.band(*operands, Fraction(0), Fraction(0)) * TINY
        if run.corner is not None and key in run.corner:
            run.read_rests.add(run.rest_of[key])
            return run.corner[key]
        a, b = poly(x).c[0], poly(y).c[0]
        side = run.frozen.get(key)
        initial, width = a - b, self.band(*operands, a, b)
        run.within[key] = abs(initial) <= width
        if side is None:
            if abs(initial) > width:
                side = 1 if initial > 0 else -1
            else:
                kept = run.kept_sides.get(key)
                near = kept is not None and kept.at == run.view.t and abs(kept.gap - initial) <= width * TINY
                zero = abs(initial) <= width * TINY or run.met.get(key) == run.view.t
                side = kept.side if near and not zero else 0
                run.loose[key] = zero
            run.frozen[key] = side
        if run.noting and key not in run.sides_read:
            goes_on = side if run.silent else self.kept_side(key, x, y, operands)
            run.sides_read[key] = side, difference, lambda tau: self.motion(x, y, operands, tau)
            run.natural[key] = self.natural(x, y, operands, (), goes_on, run.met.get(key) == run.view.t)
            run.watch(difference, width)
        return side

    def natural(self, x, y, operands, edges, kept, met=False):
        """The side of a comparison just after the start of the step by the motion of its two sides, by the rules
        of the exact mode (`Ev.order`), which notes where it changes. A difference that is only rounding, at
        a root that the run located, is zero, and so is one that the run counts as `met` (`_arrivals`)."""
        a, b = poly(x), poly(y)
        initial = a.c[0] - b.c[0]
        width = self.band(*operands, a.c[0], b.c[0])
        if initial and (abs(initial) <= width * TINY or met):
            y = y + initial
        self.shared.direct += 1
        try:
            return super().order(x, y, operands, edges, kept)
        finally:
            self.shared.direct -= 1

    def sign(self, d, operands=None):
        """The sign of a difference (`min`, `max`, `abs`, `clip`): in a rate, a side that the step holds, as each
        comparison of it does. Its two sides give the same rate where they are equal."""
        d = plain(d)
        if self.shared.direct or not isinstance(d, Poly) or operands is None or not self._of_rate():
            if isinstance(d, Curve) and self.shared.watched:
                self.run.watch(d, self.band(*operands, Fraction(0), Fraction(0)) if operands else 0)
            return super().sign(d, operands)
        key = ('kink', *self.contact_key(operands))
        run = self.run
        initial = d.c[0]
        tiny = abs(initial) <= self.band(*operands, Fraction(0), Fraction(0)) * TINY
        side = run.frozen.get(key)
        if side is None:
            side = run.frozen[key] = 0 if tiny else 1 if initial > 0 else -1
            if tiny:
                run.loose[key] = True
        if run.noting and key not in run.natural:
            run.watch(d, self.band(*operands, Fraction(0), Fraction(0)))
            run.natural[key] = super().sign(d - initial if tiny else d, operands)
        return side

    def entry(self, sym, x, y, operands, d):
        if isinstance(d, Curve):
            self.run.watch(d, self.band(*operands, Fraction(0), Fraction(0)))
        return super().entry(sym, x, y, operands, d)

    def kept_side(self, key, x, y, operands):
        kept = self.run.kept_sides.get(key)
        if kept is None or kept.at != self.run.view.t:
            return 0
        a, b = poly(x).c[0], poly(y).c[0]
        if abs(kept.gap - (a - b)) > self.band(*operands, a, b) * TINY:
            return 0
        return kept.side if self.motion(x, y, operands, 0) == kept.direction else 0

    def outgoing(self, d, operands):
        if self.mode == 'germ' and operands is not None:
            kept = self.run.departures.get(self.contact_key(operands))
            initial = d.c[0] if isinstance(d, Poly) else d
            if (
                kept is not None
                and abs(kept.gap - initial) <= self.band(*operands, Fraction(0), Fraction(0)) * TINY
            ):
                kept.gap = initial
        return super().outgoing(d, operands)


@dataclass
class Rest:
    """Comparisons that rest at zero. `corners` are the sides that a rest averages, each a mapping from the keys of
    the comparisons to a side: the two sides of a switch, or orders of the members of equal keys. The rates
    are the average of the rates of the corners, with weights whose sum is one: the unknown weights of all
    but the last, one for each difference of `zero` that stays at zero.

    Of n members, the orders are the n turns of one order: each member is first in one of them. `served` gives
    for each corner beyond the first n its first members: for n > 3, not each set of members is first in a
    turn, and the corner has no weight (`NumericRun._slacks`)."""

    corners: list
    zero: list
    members: tuple = ()
    orders: list = field(default_factory=list)

    @staticmethod
    def switch(key):
        return Rest([{key: -1}, {key: 1}], [key])

    @staticmethod
    def equal(members):
        """The rest of members of a `priority(...)` whose keys are equal, each named by the cell of its key."""
        n = len(members)
        orders = [members[i:] + members[:i] for i in range(n)]
        first = {frozenset(order[:k]) for order in orders for k in range(1, n)}
        for k in range(2, n):
            for chosen in itertools.combinations(members, k):
                if frozenset(chosen) not in first:
                    first.add(frozenset(chosen))
                    orders.append((*chosen, *(m for m in members if m not in chosen)))
        corners = [
            {pair_key(a, b): pair_turn(a, b) * -1 for a, b in itertools.combinations(order, 2)}
            for order in orders
        ]
        return Rest(corners, [pair_key(a, members[-1]) for a in members[:-1]], members, orders)


def pair_key(a, b):
    """The key of the order of two members, by the cells of their keys (`NumericEv.pair_side`)."""
    return ('order', b, a) if label(b) < label(a) else ('order', a, b)


def pair_turn(a, b):
    """1 where the key of the pair names `a` first, else -1."""
    return -1 if label(b) < label(a) else 1


def partitions(members):
    """Each order of the members in which some are equal: tuples of blocks, first to last."""
    if not members:
        yield ()
        return
    for size in range(1, len(members) + 1):
        for block in itertools.combinations(members, size):
            rest = tuple(m for m in members if m not in block)
            for after in partitions(rest):
                yield (block, *after)


@dataclass
class Step:
    """A solved step: its grid, the values at its nodes (levels by store, weights of the rests), and what the
    sharing gave: the rates by the unknown, and the net and gross rate of each store."""

    grid: Grid
    levels: dict
    weights: np.ndarray
    rates: dict


class NumericRun(Run):
    """One run of a model in the numerical mode. `step` is the longest step, in hours. `accuracy` is the largest
    error of the rates of a step between its nodes, relative to the sizes of the stores and the rates."""

    Ev = NumericEv

    def __init__(self, model, config=None, *, step, accuracy=1e-11):
        self.cap, self.accuracy = float(step), accuracy
        self.grid, self.step = Grid(self.cap), None
        self.next_h = self.cap
        self.resting, self.rest_of, self.corner, self.read_rests = [], {}, None, set()
        self.frozen, self.loose, self.natural, self.differences = {}, {}, {}, {}
        self.widths = {}  # how near zero a constant difference that rests is at zero (`_apart`)
        self.within = {}  # whether each comparison of a rate is inside its band at the start of the step
        self.met = {}  # the comparisons that the run counts as at their root, with the time (`_arrivals`)
        self.noting, self.silent, self.coarse = False, False, False
        self.noted = ([], [])
        self.weights, self.values, self.answers = [], {}, {}
        self.ranks = {}  # the cell of the key of a ranked member -> its connections
        self.curved = False  # whether the step read a curve, which says nothing past the step
        self.steps = 0
        self.passable = math.inf  # the time in the step at which a request or a capacity goes below zero
        self.floors = {}  # the smallest band of each comparison (`NumericEv.band`)
        super().__init__(model, config)
        self.factor = max(self.config.rtol, self.config.atol_factor)

    # --- the rates at the nodes ----------------------------------------------------------------------

    def merged(self, picks):
        """The sides of one corner of each rest."""
        return {key: side for rest, i in zip(self.resting, picks) for key, side in rest.corners[i].items()}

    def weight(self, picks):
        """The weight of one corner of each rest, a curve or a number."""
        total = Fraction(1)
        for rest, i in zip(self.weights, picks):
            total = total * rest[i]
        return total

    def _rates(self, grid, levels, weights):
        """The rates at the nodes of `grid` where the stores have the values `levels` there and the rests the
        `weights`: fills the view, and gives {unknown: values at the nodes}, where ('net', store) and
        ('gross', store) are the net rate of a store and the sum of what enters and leaves it."""
        view = self.view
        self.grid = grid
        view.levels = {cell: Curve(grid, v) for cell, v in levels.items()}
        view.rates, view.results = {}, {}
        self.answers = {}
        self.weights, at = [], 0
        for rest in self.resting:
            own = [Curve(grid, v) for v in weights[at : at + len(rest.zero)]]
            at += len(own)
            last = Fraction(1)
            for curve in own:
                last = last - curve
            self.weights.append([*own, last, *[Fraction(0)] * (len(rest.corners) - len(own) - 1)])
        self.differences, self.widths, self.within, self.values = {}, {}, {}, {}
        self._each()
        return self.values

    def _each(self):
        """Each calculation, one that another reads before it (`pull`)."""
        self.carried = True
        for comp in self.components:
            comp.done = comp.busy = False
        self.settling = True
        try:
            for comp in self.components:
                if not comp.done:
                    self.pull_component(comp)
        finally:
            self.settling = None

    def pull(self, var):
        comp = self.component_of.get(var)
        if comp is None or comp.done:
            return
        if comp.busy:
            raise Diagnostic(f'{label(var)} depends on its own solve through another computed result')
        self.pull_component(comp)

    def pull_component(self, comp):
        """The rates of one calculation, averaged over the corners of the rests that it reads."""
        comp.busy = True
        answers, read = {}, set()
        while True:
            wanted = [
                picks
                for picks in itertools.product(
                    *(range(len(rest.corners)) if i in read else (0,) for i, rest in enumerate(self.resting))
                )
                if picks not in answers
            ]
            if not wanted:
                break
            for picks in wanted:
                self.corner, self.read_rests = self.merged(picks), set()
                try:
                    answers[picks] = self._answers(comp)
                    read |= self.read_rests
                finally:
                    self.corner = None
        if self.noting:
            comp.busy, comp.done = False, True
            return
        if not read:
            ((picks, values),) = answers.items()
        else:
            if comp.sols:
                raise NotCovered('a declared solver that would rest on a switch')
            values = {}
            for picks, found in answers.items():
                weight = self.weight(picks)
                shares = weight.v if isinstance(weight, Curve) else float(weight)
                for var, v in found.items():
                    values[var] = values.get(var, 0.0) + shares * np.asarray(v, dtype=float)
        self.answers[comp.key] = answers
        for var, v in values.items():
            self.values[var] = v
            if var[0] in ('net', 'gross'):
                continue
            moves = isinstance(v, np.ndarray)
            if moves:
                self.view.rates[var] = Curve(self.grid, v)
            self.view.results[var] = Fraction(float(v[0])) if moves else v
        comp.busy, comp.done = False, True

    def _answers(self, comp):
        """The answer of one calculation at each node: exact numbers where nothing that it reads moves."""
        ev = self.Ev(self, self.view, None, mode='germ', unknowns=set(comp.vars))
        rows = []
        for node, x in enumerate(self.grid.nodes.x):
            ev.shared.node = node
            try:
                problem = network.assemble(self, comp, ev)
                answer = network._select(self, comp, problem)
            except RunFailed as e:
                if node:
                    raise Short(x, str(e)) from None
                raise
            for leg, request in problem['leg_request'].items():
                answer['rate', leg] = answer['frac', leg.flow] * request
            for cell, net in problem['nets'].items():
                answer['net', cell] = net.at(answer)
                answer['gross', cell] = sum(
                    (side.at(answer) for side in problem['traffic'].get(cell, ())), Fraction(0)
                )
            rows.append(answer)
            if node == 0:
                comp.signature = problem['signature']
                if self.noting:
                    self.noted[0].extend(ev.shared.stops)
                    self.noted[1].extend(ev.shared.contacts)
                    return answer
                if not ev.shared.moved:
                    return answer
        return {var: np.array([float(row[var]) for row in rows]) for var in rows[0]}

    # --- one step ------------------------------------------------------------------------------------

    def _held(self):
        """The stores on a bound that the sharing holds there."""
        return {cell for comp in self.components for cell, _ in comp.faces - comp.released}

    def _free(self):
        """The stores that a flow can move."""
        held = self._held()
        cells = {cell for comp in self.components for f in comp.flows for cell in network.stores_of(f)}
        return sorted(cells - held, key=label)

    def _solved(self, h):
        """The step of the length `h` from the state of the moment, or `NoStep` or `Short`. First by iteration of
        the integral, which needs no slopes; where that does not converge fast, by the method of Newton."""
        cells, grid = self._free(), Grid(h)
        n, m = len(cells), sum(len(rest.zero) for rest in self.resting)
        start = np.array([float(self.view.cells[c]) for c in cells])
        sizes = np.maximum(np.abs(start), [float(self.own_scales[c]) for c in cells])
        y = np.repeat(start[:, None], N + 1, axis=1)
        z = np.full((m, N + 1), 0.5 if m == 1 else 1 / (m + 1))

        def both(y, z):
            values = self._rates(grid, dict(zip(cells, y)), z)
            net = np.array([np.broadcast_to(np.asarray(values['net', c], dtype=float), N + 1) for c in cells])
            zero = [self._apart(key) for rest in self.resting for key in rest.zero]
            return net.reshape(n, N + 1), np.array(zero).reshape(m, N + 1)

        before, newton, slopes = math.inf, m > 0, None
        steep = False  # whether a rate has no value a little off the levels, which leaves the first method
        for turn in range(40):
            net, zero = both(y, z)
            moved = start[:, None] + h * net[:, 1:] @ INTEGRAL.T
            if newton and slopes is None:
                try:
                    slopes = self._slopes(both, y, z, sizes, net, zero)
                except (Short, RunFailed):
                    if m:
                        raise
                    newton, steep = False, True
                if m:
                    self._one_answer(slopes, net)
            if not newton:
                change = float((np.abs(moved - y) / sizes[:, None]).max(initial=0.0))
                y = moved
                newton = turn > 0 and change > max(0.02 * before, ROUNDING) and not steep
                done = change <= SOLVED and not newton
            else:
                dy, dz = _newton(slopes, h, moved - y, zero, net)
                y, z = y + dy, z + dz
                change = float((np.abs(dy) / sizes[:, None]).max(initial=0.0))
                change = max(change, 1e-3 * float(np.abs(dz).max(initial=0.0)))
                if change > 0.1 * before:
                    slopes = None
                done = change <= SOLVED or (change <= 1e3 * SOLVED and change > 0.5 * before)
            if not math.isfinite(change) or change > 1e12:
                raise NoStep()
            if done:
                break
            before = change
        else:
            raise NoStep()
        both(y, z)
        return Step(grid, dict(zip(cells, y)), z, dict(self.values))

    def _apart(self, key):
        """The values at the nodes of a difference that a rest keeps at zero. A constant one that is near zero is
        where the rest began: nothing moves it, and its size is the rounding of its two sides."""
        difference, width = self.differences.get(key, Fraction(0)), self.widths.get(key, 0)
        if isinstance(difference, Fraction) and abs(difference) <= width:
            return np.zeros(len(self.grid.tau))
        return sampled(difference, self.grid).v

    def _slopes(self, both, y, z, sizes, net, zero):
        """The slopes of the net rates and of the differences of the rests at each node, by a small change of each
        level and of each weight: arrays (value, unknown, node)."""
        n, m = len(y), len(z)
        found = np.empty((n + m, n + m, y.shape[1]))
        for j in range(n + m):
            small = 1e-7 * (sizes[j] if j < n else 1.0)
            for way in (1, -1):
                changed = np.vstack([y, z])
                changed[j] += way * small
                try:
                    there = both(changed[:n], changed[n:])
                    break
                except (Short, RunFailed):
                    if way < 0:
                        raise
            found[:, j] = (np.vstack(there) - np.vstack([net, zero])) / (way * small)
        return found, n

    def _one_answer(self, slopes, net):
        """A rest has one answer where the weights move the differences apart: the matrix of the slopes of the rates
        of the differences by the weights is well conditioned (docs/language/numerics.md). Else no weight keeps
        the differences at zero, or many do."""
        found, n = slopes
        moves = found[n:, :n, 1] @ found[:n, n:, 1]
        sizes = np.linalg.svd(moves, compute_uv=False)
        if sizes[-1] * UNSTABLE > sizes[0]:
            return
        drift = found[n:, :n, 1] @ net[:, 1]
        left = drift - moves @ np.linalg.lstsq(moves, drift, rcond=1 / UNSTABLE)[0]
        if len(moves) == 1 or np.abs(left).max() > 1e-6 * np.abs(drift).max(initial=0.0):
            raise Unanswered('no average of the sides keeps the state on its switches')
        raise NotCovered('several switches rest, and their average rates have no unique answer')

    def _missed(self, step):
        """How far a step is from the rates at the times between its nodes, as a part of `accuracy`: the slope of the
        polynomial of each level from the net rate that the levels give there, and the polynomial of each
        rate from the rate. A rate whose slope has no end (a square root near zero) magnifies the rounding of its
        level as the steps shrink: a short step allows for that."""
        h, grid = step.grid.h, Grid(step.grid.h, CHECK)

        def between(v):
            return np.array([STEP.at(v, x) for x in CHECK.x])

        weights = np.array([between(v) for v in step.weights]).reshape(len(step.weights), len(CHECK.x))
        found = self._rates(grid, {cell: between(v) for cell, v in step.levels.items()}, weights)
        worst = 0.0
        for var, v in step.rates.items():
            there = found[var]
            if not isinstance(v, np.ndarray) and not isinstance(there, np.ndarray):
                continue
            here = between(np.broadcast_to(np.asarray(v, dtype=float), N + 1))
            error = np.abs(here - np.asarray(there, dtype=float))
            if var[0] == 'net' and var[1] in step.levels:
                slope = np.array([RADAU.at(np.broadcast_to(v, N + 1)[1:], x) for x in CHECK.x])
                error = np.abs(slope - there)  # the slope of the level less the rate that the level gives
                size = max(float(self.own_scales[var[1]]), float(np.abs(step.levels[var[1]]).max()))
                worst = max(worst, h * float(error.max()) / size)
            elif var[0] not in ('net', 'gross'):
                size = max(1.0, float(np.abs(here).max()))
                worst = max(worst, float(error.max()) / size / max(1.0, 1e-13 / h / self.accuracy))
        return worst / self.accuracy

    def _step(self, limit=None):
        """The longest step up to the largest one whose polynomials agree with the rates (`_missed`)."""
        h = min(self.cap, self.next_h) if limit is None else limit
        while True:
            again, self.passable = 0.3, math.inf
            try:
                step = self._solved(h)
                missed = self._missed(step)
                if missed <= 1 or h <= LEAST:
                    self.next_h = min(self.cap, h * (4 if missed < 1e-4 else 1.5 if missed < 0.1 else 1))
                    self.steps += 1
                    return step
                again = min(0.7, max(0.1, 0.8 * missed ** (-1 / N)))
                reason = None
            except Short as e:
                again, reason = max(0.1, min(0.5, 0.9 * e.x)), e
            except NoStep as e:
                reason = e
            except RunFailed:
                if self._arrivals():  # a value that is past its last one by its rounding
                    raise Arrived() from None
                raise
            # A request goes below zero in the step, where the run ends or a switch comes first.
            h = float(self.passable) if h * again < self.passable < 0.999 * h else h * again
            if h < ARRIVED and self._arrivals():
                self.next_h = self.cap
                raise Arrived()
            if h < LEAST / 10:
                self.next_h = self.cap
                if isinstance(reason, Short):
                    raise RunFailed(f'{reason} just after t = {float(self.view.t)} h')
                raise NotCovered(f'no step from t = {float(self.view.t)} h: the rates do not settle')
            h = max(h, LEAST) if reason is None else h

    def _arrivals(self):
        """Where the steps get too short to go on: each free store inside the band of a bound goes on it, and each
        comparison of a rate inside its band is at its root, whether or not the motion ever gets there."""
        found = False
        view = self.view
        for cell in self._free():
            for bound in view.bounds.get(cell, ()):
                level = view.cells[cell]
                if level != bound and self.on_stock_target(cell, level, bound):
                    self.ledger.append(('residue', view.t, cell, bound - level))
                    view.cells[cell] = bound
                    found = True
        for key, within in self.within.items():
            if within and self.differences.get(key) and self.met.get(key) != view.t:
                self.met[key] = view.t
                found = True
        return found

    # --- the sides just after a moment -------------------------------------------------------------------

    def _settle(self):
        """The rates that hold just after the moment, and the first step from there (see the module)."""
        previous = self.view.results
        self.components = network.structure(self)
        self.component_of = {v: c for c in self.components for v in c.vars}
        self.solved_cells = {v[1] for c in self.components for v in c.vars if v[0] == 'cell'}
        self.silent = False
        try:
            while True:
                try:
                    self._decide()
                    break
                except Arrived:
                    self.components = network.structure(self)
                    self.component_of = {v: c for c in self.components for v in c.vars}
        except (RunFailed, NotCovered):
            self.view.results = previous
            raise
        finally:
            self.view.levels, self.view.rates = {}, {}
        for comp in self.components:
            if self.cache.get(comp.key) != comp.signature:
                self.cache[comp.key] = comp.signature
                name = label(comp.sols[0][0]) if comp.sols else 'network'
                self._note('solve', name, origin=comp.sols[0][1].origin if comp.sols else '')
        for rest in self.resting:
            self.trace.append(Entry('rest', self.view.t, ', '.join(_named(key) for key in rest.zero)))

    def _decide(self):
        """Find the sides that hold: from equal sides, follow the motion of each answer."""
        self.frozen, self.loose, self.resting, self.rest_of = {}, {}, [], {}
        seen, left = [], set()
        while True:
            changes = self._trial()
            changes = {
                key: side
                for key, side in changes.items()
                if side or key not in left  # a side that holds the state on the switch
            }
            if not changes:
                break
            left |= {key for key in changes if self.frozen[key] == 0}
            state = {key: self.frozen[key] for key in self.loose}
            self.frozen.update(changes)
            for key in changes:
                self.loose.setdefault(key, False)
            seen.append(state)
            now = {key: self.frozen[key] for key in self.loose}
            if now in seen:
                turned = seen[seen.index(now) :]
                turns = [key for key in now if len({state.get(key) for state in turned}) > 1]
                if all(key[0] == 'kink' for key in turns):
                    break  # the two sides give the same rates
                self._rest(turns)
                return
            if len(seen) > SETTLED:
                raise NotCovered('the sides of the comparisons of the rates do not settle')
        self._alone()

    def _trial(self, free=False):
        """The step with the sides held now: gives the comparisons that its motion moves to another side. A store on
        a bound is held there; the bounds that the answer moves off are released (`network.solve`)."""
        going = {}
        for comp in self.components:
            comp.released = frozenset()
            lows = {
                (cell, which)
                for f in comp.flows
                for cell in network.stores_of(f)
                for which, bound in zip(('lo', 'hi'), self.view.bounds.get(cell, (None, None)))
                if self.on_stock_target(cell, self.view.cells[cell], bound)
            }
            going[comp.key] = {face for face in lows if self.approaching(*face)}
            comp.faces = frozenset(lows - going[comp.key])
            if free:
                comp.released = frozenset(
                    f for f in comp.faces if not any(f[0] == o[0] and f != o for o in comp.faces)
                )
        while True:
            self.step = self._step()
            self._note_step()
            if not self._released(going):
                break
        return {key: side for key, side in self.natural.items() if side != self.frozen[key]}

    def _outward(self, cell, which):
        """The net rate of a store past a bound of it, a curve or a constant."""
        rates, grid = self.step.rates, self.step.grid
        net, gross = rates['net', cell], rates['gross', cell]
        if isinstance(net, np.ndarray):
            net = Curve(grid, net, float(np.abs(np.asarray(gross, dtype=float)).max()))
        return poly(net) * (-1 if which == 'lo' else 1)

    def _departing(self, cell, which, way=-1):
        """The rate of a store off its bound beyond the part of its gross rates that counts as rest; with `way` 1,
        its rate past the bound."""
        gross = self.step.rates['gross', cell]
        gross = Curve(self.step.grid, gross) if isinstance(gross, np.ndarray) else poly(gross)
        return self._outward(cell, which) * (way * 10**12) - gross

    def _released(self, going):
        """Release each store that the answer moves off its bound, and hold each store inside the band of a bound
        that the answer no longer moves toward it. Whether one changed."""
        changed = False
        for comp in self.components:
            held = comp.faces - comp.released
            leaving = {
                (cell, which)
                for cell, which in held
                if len({w for c, w in held if c == cell}) == 1 and _soon(self._departing(cell, which)) > 0
            }
            stopped = {
                (cell, which)
                for cell, which in going[comp.key]
                if self._outward(cell, which).c[0]
                <= self.rests(cell, self.view.bounds[cell][0 if which == 'lo' else 1])
            }
            for cell, which in comp.released:
                if _soon(self._departing(cell, which, 1)) > 0:
                    raise Unanswered(
                        f'{label(cell)}: held at its bound, the rates move it off, and free, back past it'
                    )
            comp.released |= leaving
            going[comp.key] -= stopped
            comp.faces |= stopped
            changed = changed or bool(leaving or stopped)
        return changed

    def _alone(self):
        """Refuse sides that are one of several answers, where two switches or more decide together: each other
        choice of their sides that holds changes them one at a time."""
        hard = [key for key, zero in self.loose.items() if zero and self._steps(key)]
        if len(hard) < 2:
            return
        if 2 ** len(hard) > MIXES:
            raise NotCovered('too many switches at one moment')
        chosen, found = dict(self.frozen), []
        for sides in itertools.product((-1, 1), repeat=len(hard)):
            self.frozen = {**chosen, **dict(zip(hard, sides))}
            try:
                if not self._trial():
                    found.append(sides)
            except (RunFailed, Unanswered, Arrived):
                continue
        options = [sorted({sides[i] for sides in found}) for i in range(len(hard))]
        if len(found) > 1 and len(found) != math.prod(len(each) for each in options):
            raise NotCovered('two choices of the sides of several switches hold')
        self.frozen = chosen
        self._trial()

    def _steps(self, key):
        """Whether a comparison is a switch whose sides can give other rates, and it moves."""
        return key[0] not in ('kink', 'order') and not isinstance(
            self.differences.get(key), (Fraction, int, type(None))
        )

    # --- rests ---------------------------------------------------------------------------------------

    def _rest(self, turns):
        """The state rests: try each choice of a side or a rest for the switches that turn, and each order with
        equal members for the keys that turn, and take the one that holds."""
        pairs = [key for key in turns if key[0] == 'order']
        switches = [key for key in turns if key[0] not in ('order', 'kink')]
        groups = _groups(pairs, [key for key, zero in self.loose.items() if key[0] == 'order' and zero])
        if any(len(group) > MEMBERS for group in groups):
            raise NotCovered(f'more than {MEMBERS} members whose moving keys are equal')
        alone = len(switches) == 1 and not groups
        choices = [[(key, 0)] if alone else [(key, 0), (key, -1), (key, 1)] for key in switches]
        choices += [[(None, blocks) for blocks in partitions(group)] for group in groups]
        if math.prod(len(each) for each in choices) > 4 * MIXES:
            raise NotCovered('too many switches at one moment')
        base, found = dict(self.frozen), []
        for mix in itertools.product(*choices):
            sides, rests = _mixed(mix)
            for free in (False, True) if rests and any(comp.faces for comp in self.components) else (False,):
                try:
                    if self._try(base, sides, rests, free):
                        found.append((sides, rests, free, {**self.view.results}))
                        break
                except (RunFailed, Unanswered, Arrived):
                    continue
        different = [each for each in found if not _same(each[-1], found[0][-1])]
        if not found or different:
            what = ', '.join(_named(key) for key in turns)
            raise NotCovered(f'the state rests on {what}: {"several answers" if found else "no answer"}')
        self._try(base, *found[0][:-1])

    def _try(self, base, sides, rests, free):
        """Whether the step with these sides and rests holds. The bounds of the stores hold them first, as in each
        settling. A rest that moves the stores off their bounds has no answer so: then each is `free`."""
        self.frozen, self.resting = {**base, **sides}, rests
        self.rest_of = {key: i for i, rest in enumerate(rests) for key in rest.corners[0]}
        for key in self.rest_of:
            self.frozen.pop(key, None)
        for _ in range(SETTLED):
            changes = {key: side for key, side in self._trial(free).items() if side or not self.frozen[key]}
            if not changes:
                return all(_opens(slack) for slack in self._slacks())
            if changes.keys() & sides.keys():
                return False
            self.frozen.update(changes)  # a comparison that turns with these rests, and not without them
        return False

    def _slacks(self):
        """What stays at least zero while each rest holds, as curves: the weights of a rest of one unknown. With more
        members, for each set of them that is first in a corner, what the set gets there less what it gets."""
        found, at = [], 0
        for i, rest in enumerate(self.resting):
            own = [Curve(self.step.grid, v) for v in self.step.weights[at : at + len(rest.zero)]]
            at += len(own)
            if len(own) == 1:
                found += [own[0], 1 - own[0]]
                continue
            for order, corner in zip(rest.orders, range(len(rest.corners))):
                for k in range(1, len(order)):
                    here = self._share(order[:k])
                    there = self._share(order[:k], i, corner)
                    found.append(there - here)
        return found

    def _share(self, members, rest=None, corner=None):
        """What the members of a ranked endpoint get together, a curve: now, or in a corner of a rest."""
        total = sampled(0, self.step.grid)
        for cell in members:
            for var in self.ranks[cell]:
                if rest is None:
                    v = self.step.rates[var]
                else:
                    v = next(
                        found[var]
                        for answers in self.answers.values()
                        for picks, found in answers.items()
                        if picks[rest] == corner and var in found
                    )
                total = total + (Curve(self.step.grid, v) if isinstance(v, np.ndarray) else v)
        return total

    # --- what the timeline asks --------------------------------------------------------------------------

    def _note_step(self):
        """Read the rates on the solved step, and each comparison of them once more: note where it changes."""
        self.noted = ([], [])
        self.sides_read, self.natural, self.breaches = {}, {}, set()
        self.curved = False
        step = self.step
        step.rates = self._rates(step.grid, step.levels, step.weights)
        self.noting = True
        try:
            self._each()
        finally:
            self.noting = False

    def _motion(self):
        """The motion of the step, and the first time of each change of a rate or a contact with a bound."""
        view, step = self.view, self.step
        self.grid = step.grid
        view.levels = {cell: Curve(step.grid, v) for cell, v in step.levels.items()}
        view.rates = {
            var: Curve(step.grid, v)
            for var, v in step.rates.items()
            if isinstance(v, np.ndarray) and var[0] not in ('net', 'gross')
        }
        view.held_drifts = set()
        stops, self.switch_contacts = list(self.noted[0]), list(self.noted[1])
        self.bound_contacts = []
        for cell, level in view.levels.items():
            for bound, inward in zip(view.bounds.get(cell, (None, None)), (1, -1)):
                if bound is None:
                    continue
                gap = (level - bound) * inward
                root = self._meets(gap, self.band_of(cell, bound))
                if root is not None:
                    stops.append(root)
                    self.bound_contacts.append((root, cell, bound))
        for comp in self.components:
            for cell, which in comp.faces - comp.released:
                stops.append(_turns_positive(self._departing(cell, which)))
        for slack in self._slacks():
            opened = slack - slack.c[0] if abs(slack.c[0]) <= Fraction(1, 10**9) else slack
            stops.append(opened.first_root())
        self.moving = [
            each
            for f in view.live
            for each in (
                [(leg.src, leg.dst, self._rate_of(leg), leg.label) for leg in f.legs.values()]
                if f.kind == 'legs'
                else [(f.src, f.dst, self._rate_of(f), f.label)]
            )
        ]
        return [stop for stop in stops if stop is not None]

    def _meets(self, gap, band):
        """The first time in the step at which a free store meets a bound. `gap` is how far inside it is. A store
        that goes past the bound by less than a part of its `band`, and comes back, does not meet it: that is
        the error of the curve, which `watch` keeps smaller."""
        if abs(gap.c[0]) <= band * TINY:
            gap = gap - gap.c[0]
        self.coarse = self.coarse or gap.tail > max(float(band) / 8, float(gap.v.min()) / 100)
        roots = gap.roots()
        ends = [Fraction(0), *roots, Fraction(self.step.grid.h)]
        for start, end in itertools.pairwise(ends):
            if min(gap((start + end) / 2), gap(end)) < -band / 4:
                return start or Fraction(LEAST)
        return ends[-2] if roots and gap(ends[-1]) <= 0 else None

    def band_of(self, cell, bound):
        """The comparison band of a store at a bound."""
        factor = max(self.config.rtol, self.config.atol_factor)
        return factor * max(self.own_scales[cell], abs(bound))

    def _rate_of(self, connection):
        var = 'rate', connection
        return self.view.rates.get(var) or poly(self.view.results.get(var, Fraction(0)))

    def watch(self, difference, band=0):
        """Note a difference that the nodes of the step do not resolve, whose root would be a guess."""
        if isinstance(difference, Curve):
            enough = max(RESOLVED * difference.size, float(band * TINY))
            self.coarse = self.coarse or difference.tail > enough

    def _stops(self):
        while True:
            self.coarse = False
            stops = super()._stops()
            h = self.step.grid.h
            if not self.coarse or h <= ARRIVED:
                return stops
            silent = self.silent
            self.silent = True  # the sides stay
            self.step = self._step(h / 2)
            self._note_step()
            self.silent = silent

    def _next_time(self, horizon):
        nxt = super()._next_time(horizon)
        h = self.step.grid.h
        if h > 100 * float(self.config.crossing):
            h -= 2 * float(self.config.crossing)  # a contact in the window of a moment is in the step
        end = self.view.t + Fraction(h)
        still = not (self.view.levels or self.view.rates or self.curved)  # only the clock moves
        self.silent = nxt is not None and nxt > end and not still
        if self.silent:
            self.contact_targets = {}
            return end
        if nxt is not None and not self.contact_targets:
            self._grouped(nxt)
        return nxt

    def _grouped(self, moment):
        """The contacts of a moment in the step. A step that ends before it does not know them."""
        still = not (self.view.levels or self.view.rates)
        return (still or moment - self.view.t <= self.step.grid.h) and super()._grouped(moment)

    def _advance(self, nxt):
        held = {cell: self.view.cells[cell] for cell in self._held()}
        super()._advance(nxt)
        for cell, level in held.items():
            drift = level - self.view.cells[cell]
            if drift:
                self.ledger.append(('residue', nxt, cell, drift))
                self.view.cells[cell] = level

    def _arrive(self):
        """A step that ends where nothing changes goes on with the same sides."""
        if not self.silent:
            self._moment()
            return
        try:
            self.step = self._step()
            self._note_step()
            self.stops = self._stops()
        except Arrived:
            self.silent = False
            self._moment()
            return
        self.settled_at = self.view.t
        self.view.sides = {key: side for key, (side, _, _) in self.sides_read.items()}
        self.frames.append(self.view.copy())

    def state_at(self, at):
        """The level of each store and the rate of each flow at a recorded time, by name, each with the size of
        its floor."""
        frame = self._reading_frame(at)
        levels = {
            label(cell): (frame.cells[cell], self.own_scales[cell])
            for cell in self.stores & frame.cells.keys()
        }
        rates = {label(var): (rate, 1) for var, rate in frame.results.items() if isinstance(rate, Fraction)}
        return levels | rates

    # --- distributions -------------------------------------------------------------------------------------

    def draw(self, dist, node, ev, eligible=None):
        if self.config.mode != 'median' and dist.kind in QUANTILES:
            key = self._key(node, ev)
            if key not in self.kept_draws:
                self.kept_draws[key] = Fraction(
                    QUANTILES[dist.kind](*map(float, dist.params), float(self._uniform(key)))
                )
                self.draws.append((key, self.kept_draws[key]))
                self._note('draw', self._owner(ev), origin=self._site(node))
        return super().draw(dist, node, ev, eligible)

    def describe(self, dist, name):
        if name == 'median' and dist.kind in QUANTILES:
            return Fraction(QUANTILES[dist.kind](*map(float, dist.params), 0.5))
        return super().describe(dist, name)


def _newton(slopes, h, short, zero, net):
    """The change of the levels and of the weights that solves the linear form of a step: `short` is what each
    level is below its integral, `zero` each difference that must be zero, `net` the net rates.

    No integral reads a weight at the start of the step. It is the one that gives the differences there the
    rate that the integral has: the rate of its polynomial through the other nodes."""
    found, n = slopes
    size, m = found.shape[0], found.shape[0] - n
    matrix = np.zeros((size * N, size * N))
    for a in range(N):
        for b in range(N):
            block = np.zeros((size, size))
            if a == b:
                block[:n, :n] += np.eye(n)
                block[n:] = found[n:, :, a + 1]
            block[:n] -= h * INTEGRAL[a + 1, b] * found[:n, :, b + 1]
            matrix[a * size : (a + 1) * size, b * size : (b + 1) * size] = block
    right = np.concatenate([np.concatenate([short[:, a + 1], -zero[:, a + 1]]) for a in range(N)])
    try:
        change = np.linalg.solve(matrix, right).reshape(N, size).T
    except np.linalg.LinAlgError:
        raise NoStep() from None
    dy = np.hstack([np.zeros((n, 1)), change[:n]])
    dz = np.hstack([np.zeros((m, 1)), change[n:]])
    if m:
        moves, off = found[n:, :n, 0], net[:, 0] - net[:, 1:] @ START
        dz[:, 0] = np.linalg.lstsq(moves @ found[:n, n:, 0], -moves @ off, rcond=None)[0]
    return dy, dz


def _named(key):
    """A comparison or a pair of keys, for a message."""
    if key[0] == 'order':
        return f'{label(key[1])} == {label(key[2])}'
    return ' and '.join(str(part) for part in key[3:5]) if key[0] != '==' else str(key[4:])


def _groups(turning, equal):
    """The members of the pairs that turn, with each member whose key is equal to one of them, in groups."""
    groups = []
    for _, a, b in turning:
        groups = _joined(groups, {a, b})
    while True:
        near = [{a, b} for _, a, b in equal if any(len(group & {a, b}) == 1 for group in groups)]
        if not near:
            return [tuple(sorted(group, key=label)) for group in groups]
        groups = _joined(groups, near[0])


def _joined(groups, pair):
    """Groups with the members of a pair in one of them, with all that is in a group with either."""
    apart = [group for group in groups if not group & pair]
    return [*apart, pair.union(*(group for group in groups if group & pair))]


def _mixed(mix):
    """The sides and the rests of one choice for each switch and each group."""
    sides, rests = {}, []
    for key, choice in mix:
        if key is not None:
            if choice:
                sides[key] = choice
            else:
                rests.append(Rest.switch(key))
            continue
        for one, other in itertools.combinations(choice, 2):
            sides.update({pair_key(a, b): -pair_turn(a, b) for a in one for b in other})
        rests += [Rest.equal(block) for block in choice if len(block) > 1]
    return sides, rests


def _soon(value):
    """The sign of a value at the start of a step, or, where it is zero there, at the first node after it. A curve
    that grows by many powers of ten over the step has no slope at its start beyond its rounding, and its
    values at the nodes are right."""
    if not isinstance(value, Curve):
        return value.sign_after()
    first = float(value.v[0] or value.v[1])
    return (first > 0) - (first < 0)


def _turns_positive(value):
    """The first time in a step at which a value that is not positive at its start is positive, by its nodes."""
    if not isinstance(value, Curve):
        return value.first_root()
    positive = np.flatnonzero(value.v > 0)
    if not len(positive) or positive[0] == 0:
        return None
    before, after = (Fraction(float(value.grid.tau[k])) for k in (positive[0] - 1, positive[0]))
    return next((root for root in value.roots() if before < root <= after), before or after)


def _opens(slack):
    """Whether what must stay at least zero does so just after the moment."""
    first = slack.c[0]
    if abs(first) > Fraction(1, 10**9):
        return first > 0
    return (slack - first).sign_after() >= 0


def _same(a, b):
    """Whether two answers give the same rates."""
    return a.keys() == b.keys() and all(
        abs(float(a[var]) - float(b[var])) <= 1e-9 * max(1.0, abs(float(a[var]))) for var in a
    )


# --- quantiles of the distributions that no fraction states ----------------------------------------------


def _triangular(low, mode, high, u):
    if u * (high - low) < mode - low:
        return low + math.sqrt(u * (high - low) * (mode - low))
    return high - math.sqrt((1 - u) * (high - low) * (high - mode))


def _pert(low, mode, high, u):
    a, b = 1 + 4 * (mode - low) / (high - low), 1 + 4 * (high - mode) / (high - low)
    return low + (high - low) * float(special.betaincinv(a, b, u))


def _cut_normal(mean, sd, low, high, u):
    normal = NormalDist(mean, sd)
    a, b = normal.cdf(low), normal.cdf(high)
    return min(max(normal.inv_cdf(a + u * (b - a)), low), high)


def _lognormal(median, spread, *rest):
    *bounds, u = rest
    mean, sd = math.log(median), math.log(spread)
    if not bounds:
        return math.exp(NormalDist(mean, sd).inv_cdf(u))
    return math.exp(_cut_normal(mean, sd, *map(math.log, bounds), u))


QUANTILES = {
    'triangular': _triangular,
    'pert': _pert,
    'loguniform': lambda low, high, u: low * (high / low) ** u,
    'cut normal': _cut_normal,
    'lognormal': _lognormal,
}
