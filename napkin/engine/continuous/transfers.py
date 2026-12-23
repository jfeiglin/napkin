"""Integrals of physical-leg rates on a method's accepted trajectory.

Radau already integrates each store's incidence-weighted sum of leg rates. For a
single leg meeting a store alone its dense polynomial holds the leg's integral
as increments, before adding the starting inventory. When flows overlap, use
the same three collocation nodes for each physical rate. A cut integrates that
polynomial only to the accepted time. Solver/Jacobian trials never post.
"""

from __future__ import annotations

from fractions import Fraction
from functools import lru_cache

import numpy as np
from numpy.polynomial import Polynomial
from numpy.polynomial.legendre import leggauss
from numpy.polynomial.polynomial import polyval
from scipy.integrate import quad

from ...core import expr as nodes
from ...core.errors import digits
from ...core.fold import walked
from ...core.literals import Literals, node_parts
from ...core.units import rational
from ..failures import InternalFault, SimulationError
from ..numerics import (
    EXACT_POWER_MOST,
    GAUSS_EXACT_DEGREE,
    GAUSS_POINTS,
    QUADRATURE_PIECES,
    QUADRATURE_RELATIVE,
)
from .scipy_adapter import C, newton_norm, newton_tolerance, watch_rates


def _clock_polynomial(node, values, literals):
    """Coefficients of a polynomial in t, in canonical units. Fold constant subexpressions with
    the literal evaluator. Stop expanding past the degree to which the Gauss rule used for the
    remaining rates is exact (`GAUSS_EXACT_DEGREE`, of `GAUSS_POINTS` points), and at a power above
    `EXACT_POWER_MOST`; high powers can otherwise expand exponentially."""
    if isinstance(node, nodes.Ref) and isinstance(values.get(node.name), Polynomial):
        return values[node.name]
    op, args, data = node_parts(node)
    if op in ('add', 'sub', 'mul', 'div', 'pow', 'sum', 'q', 'neg', 'pos') and args:
        terms = []
        for arg in args:
            term = yield _clock_polynomial(arg, values, literals)
            if term is None:
                return None
            terms.append(term)
        first = terms[0]
        if op in ('sum', 'add'):
            return sum(terms)
        if op == 'sub':
            return first - terms[1]
        if op == 'mul':
            return first * terms[1] if first.degree() + terms[1].degree() <= GAUSS_EXACT_DEGREE else None
        if op == 'q':
            return first * literals.scale(data)
        if op in ('neg', 'pos'):
            return -first if op == 'neg' else first
        if terms[1].degree() == 0:
            scalar = terms[1].coef[0]
            if op == 'div' and scalar:
                return first / scalar
            exact = first.degree() * scalar <= GAUSS_EXACT_DEGREE
            if op == 'pow' and scalar.denominator == 1 and scalar >= 0 and exact:
                if scalar > EXACT_POWER_MOST:
                    return None
                if not first.degree() or not scalar:
                    return Polynomial([Fraction(first.coef[0]) ** int(scalar)])
                return first ** int(scalar)
    constant = literals.value(node)
    return Polynomial([constant]) if isinstance(constant, Fraction) else None


def direct_clock_primitive(flow, plan):
    """An uncapped pipe whose request is polynomial in the clock alone. A method
    must separately certify that local sharing actually gives it this request."""
    if flow.capacity is not None:
        return None
    expression = plan.expanded(flow.request)
    if not expression.time or expression.leaves or expression.stepped:
        return None
    ends = ((flow.source, 'outflow'), (flow.sink, 'inflow'))
    if any(key in plan.ends and plan.settled(plan.ends[key]) for key in ends):
        return None
    return clock_primitive(nodes.ref(flow.request), plan, expression)


def clock_primitive(node, plan, expression=None):
    """An exact antiderivative for a named polynomial in the model's clock."""
    if expression is None:
        expression = plan.expansion(node)
        if not expression.time or expression.leaves or expression.stepped:
            return None
    literals = Literals(node_parts, plan.units.exact_scale, plan.units.comparisons.factor)
    values = {'t': Polynomial([Fraction(0), Fraction(1)])}
    for name in plan.ordered(expression.formulas):
        definition = plan.values[name].node
        values[name] = walked(_clock_polynomial(definition, values, literals))
        if values[name] is None:
            return None
    poly = walked(_clock_polynomial(node, values, literals))
    if poly is not None:
        return (Fraction(0), *(Fraction(c) / (k + 1) for k, c in enumerate(poly.coef)))
    return None


def polynomial_amount(primitive, a, b):
    return polyval(rational(b), primitive) - polyval(rational(a), primitive) if a != b else 0


@lru_cache(maxsize=1)
def _gauss_rule():
    """Positive Gauss weights on [0, 1], normalized to sum exactly to one."""
    points, weights = leggauss(GAUSS_POINTS)
    denominator = sum(map(rational, weights))
    return [((1 + rational(x)) / 2, rational(w) / denominator) for x, w in zip(points, weights)]


def certified_amount(rate, a, b, label, points=()):
    """Measure a curved rate on QUADPACK's accepted subintervals, accumulating all weights and
    durations before rounding. Neither the numerical error estimate nor the number of intervals
    increases the physical allowance. `points` are the times inside (a, b) where the rate has a
    corner: the ends of the steps of a solver, whose dense output is a polynomial between them
    (`Way.breaks`). The rate is measured on each part, so a corner costs no subdivisions."""
    inner = sorted({float(at) for at in points if a < at < b})
    if inner:
        answer = quad(
            rate,
            a,
            b,
            epsabs=0,
            epsrel=QUADRATURE_RELATIVE,
            full_output=True,
            points=inner,
            limit=QUADRATURE_PIECES + 2 * len(inner),
        )
    else:
        answer = quad(rate, a, b, epsabs=0, epsrel=QUADRATURE_RELATIVE, full_output=True)
    if len(answer) > 3:
        raise SimulationError(f'{label}: {answer[3]}', kind='transfer_uncertified')
    parts = answer[2]
    total = Fraction(0)
    for lo, hi in zip(parts['alist'][: parts['last']], parts['blist'][: parts['last']]):
        start = rational(lo)
        duration = rational(hi) - start
        total += duration * sum(w * rational(rate(float(start + x * duration))) for x, w in _gauss_rule())
    return total


class ClockLeg:
    """The cumulative amount for a pipe whose uncapped request has an exact primitive.

    Only the region changes and reads of this leg evaluate its primitive. When a
    constrained endpoint may alter the allocation, use the numerical leg's accepted
    cumulative increments until the request is again known to be delivered.
    """

    REQUEST, STOPPED, ALLOCATED = range(3)

    def __init__(self, polynomial, start, source, sink, feeds_source, drains_sink):
        self.polynomial = polynomial
        self.source, self.sink = source, sink
        self.feeds_source, self.drains_sink = feeds_source, drains_sink
        self.mode, self.start, self.closed, self.origin = self.REQUEST, start, 0, 0

    @classmethod
    def of(cls, polynomial, start, flow, places, plan):
        return cls(
            polynomial,
            start,
            places.get(flow.source),
            places.get(flow.sink),
            bool(flow.source and plan.incident(flow.source, 'inflow')),
            bool(flow.sink and plan.incident(flow.sink, 'outflow')),
        )

    def selection(self, lower, upper):
        source, sink = self.source, self.sink
        supply = source is not None and lower(source)
        room = sink is not None and upper(sink)
        if (supply and not self.feeds_source) or (room and not self.drains_sink):
            return self.STOPPED
        if supply or room or (self.feeds_source and upper(source)) or (self.drains_sink and lower(sink)):
            return self.ALLOCATED
        return self.REQUEST

    def integral(self, a, b):
        return polynomial_amount(self.polynomial, a, b)

    def amount(self, t, numerical):
        if self.mode == self.ALLOCATED:
            return self.closed + numerical - self.origin
        if self.mode == self.REQUEST:
            return self.closed + self.integral(self.start, t)
        return self.closed

    def change(self, t, mode, numerical):
        self.closed = self.amount(t, numerical)
        self.mode, self.start = mode, t
        self.origin = numerical if mode == self.ALLOCATED else 0


@lru_cache(maxsize=128, typed=True)
def held_elapsed(start, end):
    """Held legs in a generation use the same exact difference of accepted clock values."""
    return rational(end) - rational(start)


class HeldAmounts:
    """The amount of each leg of a way whose rates hold between moments, in floats: the rate of each
    interval times its length, summed. The amounts are for the record and the residues of the books
    (`timeline/books.py`): they never make a level.

    One pending rate rectangle per changed row; untouched rows remain empty. Closing a row for the
    first time only retains the rectangle. A later change folds its predecessor into that row's
    subtotal. A read or checkpoint also evaluates the pending rectangle, without changing it. Work and
    storage per row remain bounded over arbitrarily many changes.
    """

    def __init__(self, start, size):
        self.start = start
        self.rows = [None] * size

    def amount(self, row, t, rate):
        held = self.rows[row]
        start, subtotal = self.start, 0.0
        if held is not None:
            left, start, old_rate, subtotal = held
            subtotal += old_rate * (start - left)
        if t < start:
            raise InternalFault('transfer requested before its current held interval')
        return subtotal + rate * (t - start)

    def change(self, row, t, previous_rate):
        held = self.rows[row]
        if held is None:
            if t != self.start:
                self.rows[row] = self.start, t, float(previous_rate), 0.0
            return
        left, start, old_rate, subtotal = held
        if t != start:
            self.rows[row] = start, t, float(previous_rate), subtotal + old_rate * (start - left)

    def closed(self):
        for row, held in enumerate(self.rows):
            if held is not None:
                left, right, rate, subtotal = held
                yield row, right, subtotal + rate * (right - left)

    def restore(self, row, t, amount):
        self.rows[row] = t, t, 0.0, float(amount)


class CollocationRates:
    """Capture physical rates alongside Newton's scalar RHS. Finite-difference
    Jacobian probes use SciPy's separate vectorized function. On acceptance keep
    the last solve's two interior rates and its converged endpoint rate.

    `read_rates` gives a sample at each evaluation, and `legs` the physical rates of a sample (the
    sample itself by default). A method that records what it computed passes `start`, its sample at
    the solver's first state (`Radau.__init__` evaluates there before any step): each step then has
    `samples`, its sample at its start and at its three nodes (`record.collocated`), and
    `start_rates`. A step's start is the end node of the step before, the same state (SciPy evaluates
    its rates at the accepted state, `f_new`), never the sample that a rejected step's error
    estimate left at that time.

    With `again` and `missed`, a step books the rates of the state that it accepts (`settle`): its
    samples at the interior nodes are those of the stage values that it accepted wherever the samples
    of Newton's last iteration would make its books miss its change by more than the tolerance of that
    iteration, and `loop.accept_step` takes the step again where those still miss it. `settle` takes
    the solver of the step: the capture keeps none, as it outlives its solver (the rest of a kept step,
    a trial that a way restores) and a checkpoint copies it (`saved.at_stop`)."""

    def __init__(self, solver, read_rates, start=None, legs=None, again=None, missed=None):
        self.samples = {}
        self.previous = None
        self.last = start
        self.legs = (lambda sample: sample) if legs is None else legs
        self.again, self.missed = again, missed

        def taken(t):
            self.samples[t] = read_rates()

        watch_rates(solver, taken)

    def settle(self, solver, step):
        """Whether the books of the `step` that `solver` accepted hold its change of the stores to the
        tolerance of Newton's iteration (`newton_tolerance`, in its norm `newton_norm` from the state at
        the start of the step), with the samples at its interior nodes that they read: those of Newton's
        last iteration where they hold it, else those of the step's own stage values (its solution at
        those nodes; `again(t, y)` gives a sample). `missed(change, amounts)` gives what the books of
        each store miss: its change less what the amounts of its legs give it, beyond the roundoff of
        that sum.

        The samples of the last iteration are of the stage values before its last correction, which
        the state takes. The iteration stops where that correction times the rate of convergence over
        one less that rate is below the tolerance, so after a cold start (the first step of a solver),
        a change of the step size or a kink the correction itself can be large, and the books miss the
        change by about h J times it. With the samples of the accepted stage values the books miss the
        change by the defect of the collocation equations there: the next correction times the matrix
        of the iteration (I - h A J). The iteration's test holds that correction below the tolerance,
        not the defect, which can stay above it: such a step is taken again (`loop.accept_step`).
        Raises what an evaluation raises (`loop.FAILED`): a stage value is a state that the solver
        tried."""
        if self.again is None:
            return True
        tolerance = newton_tolerance(solver)
        nodes = (*(step.t_old + step.h * C[:2]), step.t)
        if self._missed(solver, step, nodes) <= tolerance:
            return True
        for at in nodes[:2]:
            self.samples[at] = self.again(at, step(at))
        return self._missed(solver, step, nodes) <= tolerance

    def line(self, step):
        """The samples of a step on the line of the rates at its start (`loop._line`): the sample at its
        start, at each of its nodes. The rates of its legs hold through it, as the rates of its stores do,
        so its books hold its change. The evaluations on the line that found where the rates have a value
        are no samples of it."""
        start = self.last[1]
        for at in (*(step.t_old + step.h * C[:2]), step.t):
            self.samples[at] = start

    def stops(self, step, cut):
        """Whether a leg whose rate is not zero at the start of `step` (its sample there: `start`, or
        the end node of the step before) has a rate of zero at a node of it past the time `cut`: there
        the step read a field of another kind than before `cut`, as a trial state counts a request
        below zero as zero (`engine.requests`). A switch, a key and a held comparison keep their side
        through a segment, so the nodes past an event read them as before it."""
        moving = self.legs(self.last[1]) != 0
        nodes = (*(step.t_old + step.h * C[:2]), step.t)
        return any(np.any(moving & (self.legs(self.samples[at]) == 0)) for at in nodes if at > cut)

    def _missed(self, solver, step, nodes):
        """What the books of `step` with the samples at `nodes` miss of its change, in Newton's norm."""
        a, b, c = (self.legs(self.samples[at]) for at in nodes)
        amounts = step.h * (_FULL[0] * a + _FULL[1] * b + _FULL[2] * c)
        return newton_norm(solver, step.y_old, self.missed(step.Q.sum(axis=1), amounts))

    def finish(self, step):
        first, second = step.t_old + step.h * C[:2]
        nodes = self.samples[first], self.samples[second], self.samples[step.t]
        step.leg_rates = tuple(map(self.legs, nodes))
        step.prior_rates = None
        if self.previous is not None and self.previous[0] == step.t_old:
            step.prior_rates = self.previous[1:]
        step.start_rates = step.samples = None
        if self.last is not None:
            at, start = self.last
            if at != step.t_old:
                raise InternalFault(
                    f'the rates of a step from {digits(step.t_old)} h, after a step that ended at '
                    f'{digits(at)} h'
                )
            step.start_rates, step.samples = self.legs(start), (start, *nodes)
            self.last = step.t, nodes[2]
        self.previous = step.t, step.h, step.leg_rates
        self.samples.clear()


# Integral from 0 to x of the three Lagrange basis functions on Radau's nodes.
# At x=1 use the fifth-order collocation quadrature weights.
_WEIGHTS = np.linalg.inv(np.vander(C, increasing=True))
_FULL = (np.array([1.0, 0.5, 1 / 3]) @ _WEIGHTS).tolist()


def _interval_moments(start, end, width, degree):
    """Integrals of 1, x, ... on a subinterval without subtracting nearly equal powers."""
    powers = [1.0]
    for n in range(1, degree + 1):
        powers.append(end**n + start * powers[-1])
    return width * np.array(powers) / np.arange(1, degree + 2)


def hold_samples(step, sample, legs):
    """The samples of a step on the line of its rates (`loop.line_step`), as `CollocationRates.finish`
    gives those of a step of the solver: `sample`, what its field read at its start, at each node too, and
    the rates `legs` of its legs."""
    step.samples, step.leg_rates = (sample,) * 4, (legs,) * 3
    step.start_rates, step.prior_rates = legs, None


def radau_amount(step, end, single, *, start=None):
    if step.rates is not None:  # a line: its rates times the time
        elapsed = end - (step.t_old if start is None else start)
        if single is None:
            return step.leg_rates[0] * elapsed
        row, sign = single
        return sign * step.rates[row] * elapsed
    x = (end - step.t_old) / step.h
    if start is not None and start != step.t_old:
        a = (start - step.t_old) / step.h
        width = (end - start) / step.h
        if single is not None:
            row, sign = single
            q0, q1, q2 = step.Q[row]
            return sign * width * (q0 + (x + a) * q1 + (x * x + x * a + a * a) * q2)
        weights = _interval_moments(a, x, width, 2) @ _WEIGHTS
        return step.h * sum(w * rate for w, rate in zip(weights, step.leg_rates))
    if single is not None:
        row, sign = single
        q0, q1, q2 = step.Q[row]
        return sign * x * (q0 + x * (q1 + x * q2))
    weights = _FULL if x == 1 else (np.array([x, x * x / 2, x**3 / 3]) @ _WEIGHTS)
    a, b, c = step.leg_rates
    return step.h * (weights[0] * a + weights[1] * b + weights[2] * c)


class MovingAmounts:
    """Accumulate only the local batch whose interval the timeline accepts."""

    def __init__(self, rows, start, single):
        self.single = single
        self.start = start
        self.clocks = {}
        self.all_clock = False
        self.absolute_rates = None
        self.through = start
        self.total = 0.0 if single is not None else np.zeros(rows)
        self.remainder = 0.0 if single is not None else np.zeros(rows)

    def tolerances(self, run, names):
        if self.absolute_rates is None:
            self.absolute_rates = np.array(
                [run.plan.numerics.atol_factor * run.own_scale(name) for name in names]
            )
        return self.absolute_rates

    def clock_legs(self, names, places, plan, values):
        for row, name in enumerate(names):
            flow = plan.flows.get(name)
            if flow is None or flow.kind != 'directed' or name in plan.solved_flows:
                continue
            polynomial = direct_clock_primitive(flow, plan)
            if polynomial is None and flow.capacity is None and flow.request in values:
                ends = (flow.source, 'outflow'), (flow.sink, 'inflow')
                if plan.values[flow.request].kind == 'capture' and not any(
                    key in plan.ends and plan.settled(plan.ends[key]) for key in ends
                ):
                    polynomial = (0, rational(values[flow.request]))
            if polynomial is not None:
                self.clocks[row] = ClockLeg.of(polynomial, self.through, flow, places, plan)
        self.all_clock = bool(self.clocks) and len(self.clocks) == len(names)

    def held_solution(self, rates, t):
        """The installed solver has a fixed problem between bound changes. Use its
        actual delivered rates, including every binding capacity and declared relation."""
        for row, rate in enumerate(rates):
            polynomial = (0, rational(rate))
            previous = self.clocks.get(row)
            if (
                previous is not None
                and previous.source is None
                and previous.sink is None
                and previous.polynomial == polynomial
            ):
                continue
            total = self.amount(row)
            leg = self.clocks[row] = ClockLeg(polynomial, t, None, None, False, False)
            leg.closed = total
        self.all_clock = bool(self.clocks)

    def select_clocks(self, lower, upper):
        for row, leg in self.clocks.items():
            mode = leg.selection(lower, upper)
            if leg.mode != mode:
                leg.change(self.through, mode, self.numerical(row))

    def amount(self, row):
        leg = self.clocks.get(row)
        if leg is not None:
            return leg.amount(self.through, self.numerical(row) if leg.mode == leg.ALLOCATED else 0)
        return self.numerical(row)

    def prefix(self, row, end, mode, interval):
        leg = self.clocks.get(row)
        if leg is None:
            return self.numerical(row, interval())
        previous = self.amount(row)
        if mode == leg.REQUEST:
            return previous + leg.integral(self.through, end)
        if mode == leg.STOPPED:
            return previous
        return previous + (self.numerical(row, interval()) - self.numerical(row))

    def accept(self, start, end, amount):
        if start != self.through or end < start:
            raise InternalFault(
                f'cannot accept transferred amounts over [{start}, {end}] after {self.through}'
            )
        corrected = amount - self.remainder
        total = self.total + corrected
        self.remainder = (total - self.total) - corrected
        self.total, self.through = total, end

    def numerical(self, row, prefix=0):
        total, remainder = self.total, self.remainder
        if self.single is None:
            total, remainder = total[row], remainder[row]
        if prefix:
            corrected = prefix - remainder
            new = total + corrected
            remainder = (new - total) - corrected
            total = new
        return Fraction.from_float(float(total)) - Fraction.from_float(float(remainder))
