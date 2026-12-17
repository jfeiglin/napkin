"""The record of a rate next to a point where its slope has no bound holds the accuracy that the docs
give it, on each method that can carry such a rate, and a method that cannot carry it stops the run by
name.

A tank moves at 1 L/h and meets 1000 L at 1000 h (`test_a_moment_keeps_the_side_of_a_switch`). A flow
fills a box at a power below 1 of the gap between the level and 1000 L: `1 L/h * sqrt(gap / 1 L)`,
`1 L/h * (gap / 1 L) ** 0.5` and `1 L/h * (gap / 1 L) ** 0.25`, behind the switch at 1000 L or, for the
square root, with no switch. Before the root, each asks (1000 - t) ** p L/h at the time t, and its slope
grows without a bound toward the root. A stage half a band before the root writes a mark that no rate
reads, or the stage comes after the horizon. The record gives the actual rate of the flow at 1 to 1000
half bands before the root, against the exact rate at 40 digits:

- On the integration loop (Sparse, Component, and the default method, which is Component: a closed
  form holds only constant rates or a linear system of compartments, docs/engine/methods.md,
  "Component"), the piece of a flow over a step is the cubic through what local sharing gave at the
  step's start and at its three collocation nodes, so it has the precision of the integration, not of
  a separate fit (docs/engine/README.md, "The record"): between the nodes it misses the rate by the
  step's interpolation error, a small rate by a few percent of itself (docs/design/decisions.md,
  change 34). The bound is that error: the cubic through the exact rate at the step's start and nodes,
  and the rounding of the level that the rate reads, which its slope magnifies.
- A moving declared solver (MovingDeclared) fits its answers over each segment, within the tolerance
  of its fit (docs/engine/methods.md, "MovingDeclared": "The tolerance of the fit of an answer ... is
  the larger of two values"): `HIGHS_FEASIBILITY` times the larger of the own scale of the answer
  (1 L/h) and its size at the start of the fit, which is at most the largest answer of the run, the
  rate at 0 h; the tolerance of the record for the actual rate is smaller.
- Lines and the family hold rates that do not move, and Declared a problem that reads nothing that
  moves (docs/engine/methods.md): a configuration that names one of them for this set stops the run at
  its start with the kind `method_cannot_hold`.

A square root with no switch stops the run just after the root, with the kind `evaluation`
(test_a_branch_with_no_value_past_its_switch.py); the record before the stop holds the same bound."""

import math
from dataclasses import replace
from decimal import Decimal, localcontext
from fractions import Fraction

import pytest

from napkin.engine import read
from napkin.engine.numerics import HIGHS_FEASIBILITY
from napkin.engine.timeline import Plan, Run
from napkin.engine.timeline.plan import COMPONENT, DECLARED, FAMILY, LINES, MOVING_DECLARED, SPARSE
from napkin.program.build import (
    SINK,
    SOURCE,
    Builder,
    after,
    assign,
    constraint,
    event,
    flow,
    given,
    ifelse,
    local,
    maximize,
    named,
    q,
    solve_for,
    solver,
    sqrt,
    start,
    this,
    value,
)
from napkin.program.config import Configuration, Request
from napkin.program.record import Key
from tests.engine.test_a_branch_with_no_value_past_its_switch import STAGES, model
from tests.engine.test_a_moment_keeps_the_side_of_a_switch import FALLING, HALF, RISING, ROOT, UNITS

ACTUAL = Key('box', ('add', 'actual_rate'))
# The times at which the record gives the rate: 1 to 1000 half bands before the root.
HALF_BANDS = (1, 2, 3, 5, 10, 20, 50, 100, 200, 500, 1000)
TIMES = tuple(float(ROOT - k * HALF) for k in HALF_BANDS)
TOP = Decimal(int(ROOT))  # the time of the root, in the decimals of the exact rate
# id: the power of the gap, and whether the switch at 1000 L guards it.
RATES = {
    'sqrt': (Fraction(1, 2), True),
    'sqrt-no-switch': (Fraction(1, 2), False),
    'power-0.5': (Fraction(1, 2), True),
    'power-0.25': (Fraction(1, 4), True),
}
LOOP = {'default': None, 'sparse': SPARSE, 'component': COMPONENT}
MOVES = {'falling': FALLING, 'rising': RISING}
# The level of 1000 L that the rate reads holds its value to a few units of its last place, and the rate
# magnifies that rounding by its slope; the cubic of a step can magnify it again by its Lebesgue constant
# on the step, below 2 at its points.
ROUNDING = 16 * math.ulp(1000.0)
# Radau's three collocation nodes on a step of length 1.
with localcontext() as _context:
    _context.prec = 40
    NODES = ((4 - Decimal(6).sqrt()) / 10, (4 + Decimal(6).sqrt()) / 10, Decimal(1))


def written(name, direction):
    """The rate of `name` (`RATES`) in the model's text: the falling tank reads the level less 1000 L,
    the rising one 1000 L less the level."""
    power, guarded = RATES[name]
    gap = '(tank.level - 1000 L)' if direction == 'falling' else '(1000 L - tank.level)'
    rate = (
        f'1 L/h * sqrt({gap} / 1 L)'
        if name.startswith('sqrt')
        else f'1 L/h * ({gap} / 1 L) ** {float(power)}'
    )
    if not guarded:
        return rate
    switch = 'tank.level >= 1000 L' if direction == 'falling' else 'tank.level <= 1000 L'
    return f'({rate} if {switch} else 0 L/h)'


def exact(power, t):
    """The rate that the flow asks at the time t before the root, (1000 - t) ** p L/h, at 40 digits."""
    with localcontext() as context:
        context.prec = 40
        return (TOP - Decimal(t)) ** Decimal(float(power))


def slope(power, t):
    """The size of the rate's slope in the level at the time t before the root, p (1000 - t) ** (p - 1)."""
    with localcontext() as context:
        context.prec = 40
        return Decimal(float(power)) * (TOP - Decimal(t)) ** (Decimal(float(power)) - 1)


def lagrange(xs, ys, x):
    """The polynomial through the points (xs, ys) at x, at 40 digits."""
    with localcontext() as context:
        context.prec = 40
        total = Decimal(0)
        for i, (xi, yi) in enumerate(zip(xs, ys, strict=True)):
            term = yi
            for j, xj in enumerate(xs):
                if j != i:
                    term *= (x - xj) / (xi - xj)
            total += term
        return total


def found_rates(record, program):
    (found,) = read(record, program, [ACTUAL], list(TIMES))
    return found.values


def stops_after_the_root_or_completes(record, guarded):
    """A guarded rate completes; a square root with no switch stops just after the root, where it has no
    value, with the kind `evaluation`."""
    failure = record.failure
    if guarded:
        assert failure is None, failure.detail('message')
    else:
        assert failure is not None and failure.detail('kind') == 'evaluation'
        assert failure.t >= float(ROOT)


@pytest.mark.parametrize('stage', ['before-the-root', 'no-stage'])
@pytest.mark.parametrize('method', LOOP.values(), ids=LOOP)
@pytest.mark.parametrize('name', RATES)
@pytest.mark.parametrize('direction', ['falling', 'rising'])
def test_a_rate_on_the_integration_loop_misses_by_the_interpolation_error_of_its_step(
    direction, name, method, stage
):
    """The recorded rate at each time is the exact rate to within the error of the cubic through the
    exact rate at the start and the collocation nodes of its step (the piece of the record that holds
    the time), and the rounding of the level that it reads."""
    power, guarded = RATES[name]
    program, configuration = model(written(name, direction), MOVES[direction], stage, 'none', method)
    machine = Run(Plan.of(program, configuration))
    record = machine.run()
    assert machine.ways.instance_of('box.add').method == (method or COMPONENT)
    stops_after_the_root_or_completes(record, guarded)
    pieces = record.history(ACTUAL).pieces
    for found, t in zip(found_rates(record, program), TIMES, strict=True):
        (piece,) = [each for each in pieces if each.t <= t][-1:]
        assert piece.curve is not None, (t, piece)
        with localcontext() as context:
            context.prec = 40
            start, length = Decimal(float(piece.t)), Decimal(float(piece.curve.length))
            xs = [start, *(start + node * length for node in NODES)]
            assert xs[-1] < TOP, (t, piece)  # each point of the step is before the root
            interpolation = abs(lagrange(xs, [exact(power, x) for x in xs], Decimal(t)) - exact(power, t))
            rounding = 2 * Decimal(ROUNDING) * max(slope(power, x) for x in xs)
            assert abs(Decimal(found) - exact(power, t)) <= interpolation + rounding, (t, found)


def solved(name, direction, stage):
    """The tank falls from 2000 L (or rises from 0 L) at 1 L/h and meets 1000 L at 1000 h. A declared solver
    gives the flow into `box` its greatest rate under the power of the gap (`RATES`); the stage at
    `stage` writes a mark."""
    power, guarded = RATES[name]
    b = Builder(UNITS)
    falls = direction == 'falling'
    ends = (this.level, SINK) if falls else (SOURCE, this.level)
    b.entity(
        'tank', value('level', 'L', 2000 if falls else 0, lower=0), flow('fill', *ends, request=q(1, 'L/h'))
    )
    level = named('tank').level
    gap = ((level - q(1000, 'L')) if falls else (q(1000, 'L') - level)) / q(1, 'L')
    rate = q(1, 'L/h') * (sqrt(gap) if name.startswith('sqrt') else gap ** float(power))
    if guarded:
        rate = ifelse(level >= q(1000, 'L') if falls else level <= q(1000, 'L'), rate, q(0, 'L/h'))
    share = solver(
        'share',
        given('feed', named('box').add),
        solve_for(local.feed.actual_rate),
        constraint(local.feed.actual_rate <= rate),
        maximize(local.feed.actual_rate),
    )
    b.entity(
        'box', value('total', 'L', 0, lower=0), flow('add', SOURCE, this.total, request=q(4, 'L/h')), share
    )
    look = event('look', after(q(float(STAGES[stage]), 'h'), assign(this.mark, 1)))
    b.entity('ops', value('mark', '', 0), look)
    b.setup(start(named('ops').look))
    return b.finish(), Configuration(Request(1001))


@pytest.mark.parametrize('stage', ['before-the-root', 'no-stage'])
@pytest.mark.parametrize('name', RATES)
@pytest.mark.parametrize('direction', ['falling', 'rising'])
def test_a_rate_of_a_moving_solver_holds_the_precision_of_its_answer(direction, name, stage):
    """The recorded answer at each time is the exact rate to within the tolerance of the fit
    (docs/engine/methods.md, "MovingDeclared"): `HIGHS_FEASIBILITY` times the larger of the own scale of
    the rate, 1 L/h, and its size at the start of the fit, at most the rate at 0 h, 1000 ** p L/h."""
    power, guarded = RATES[name]
    program, configuration = solved(name, direction, stage)
    machine = Run(Plan.of(program, configuration))
    record = machine.run()
    assert machine.ways.instance_of('box.add').method == MOVING_DECLARED
    stops_after_the_root_or_completes(record, guarded)
    allowed = Decimal(HIGHS_FEASIBILITY) * max(Decimal(1), exact(power, 0.0))
    for found, t in zip(found_rates(record, program), TIMES, strict=True):
        assert abs(Decimal(found) - exact(power, t)) <= allowed, (t, found)


def held(method, direction):
    """The square root behind its switch on a method that holds its rates: the flow into the box on Lines or
    the family, or the declared solver on Declared."""
    if method == DECLARED:
        program, configuration = solved('sqrt', direction, 'no-stage')
        return program, replace(configuration, method=method)
    return model(written('sqrt', direction), MOVES[direction], 'no-stage', 'none', method)


HELD = {'lines': LINES, 'family': FAMILY, 'declared': DECLARED}


@pytest.mark.parametrize('method', HELD)
@pytest.mark.parametrize('direction', ['falling', 'rising'])
def test_a_method_that_holds_its_rates_does_not_carry_a_rate_that_moves(direction, method):
    """A configuration that names Lines, the family or Declared for the set of the tank and the box stops
    the run at its start, by the kind `method_cannot_hold`: the record holds no rate of the flow that
    it does not carry."""
    program, configuration = held(HELD[method], direction)
    record = Run(Plan.of(program, configuration)).run()
    failure = record.failure
    assert failure is not None and failure.detail('kind') == 'method_cannot_hold'
    assert failure.t == 0.0
