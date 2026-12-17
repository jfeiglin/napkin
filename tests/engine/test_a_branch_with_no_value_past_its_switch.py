"""A branch of a rate that has no value past its switch does not stop the run: the run goes on to the root
of the switch, and the switch changes there (docs/engine/README.md, "When a run stops"; docs/engine/methods.md,
"Branches and the comparison band"; docs/language/numerics.md, "The band rule").

A tank moves at 1 L/h and meets 1000 L at 1000 h (`test_a_moment_keeps_the_side_of_a_switch`). A flow fills
a box at `1 L/h * sqrt((tank.level - 1000 L) / 1 L)` while the tank falls above 1000 L, and at 0 L/h below
it; or, the mirror, at `1 L/h * sqrt((1000 L - tank.level) / 1 L)` while the tank rises below 1000 L, and at
0 L/h above it. Before the root, each asks sqrt(1000 - t) L/h at the time t. Past the root, the square root
has no value. A step of the solver reads the branch that its segment holds at each of its trial states,
also past the root, where that evaluation fails. The run stopped there, a little before the root: a trial
state that the run does not reach stopped it. The rule (`loop.accept_step`): the step is made again
shorter; the last piece, no longer than the crossing tolerance, goes on the line of the rates at its start,
to the first time on that line at which the rates have no value, and the root of the switch ends it as an
event. At the root, the switch takes the side to which the motion goes: the side that has no value past
the root has no rate of change there, and the other side moves the state away from the switch
(`MovingTransfers._cases`). A difference of the Jacobian next to such a state takes the side that has a
value (`scipy_adapter`).

A rate that has no value past the root, and no switch to leave it, stops the run just after the root, at
the first time at which it has no value: the run reaches that time, and the record has each value before
it and none after it. A tank that stops inside the band below 1000 L counts as on the threshold (rule 3 of
change 29): `>=` holds there, and the square root reads the actual level, so the run stops by name at the
time of that rest.

The stage of `MODEL` comes half a band before the root, a fifth of a band past it, or after the horizon
(none). It writes the factor of the flow, its own value or 2, or a mark that no rate reads. The oracle
(tests/reference) computes in fractions and has no square root, so the expected values come from the rule,
by arithmetic, at 40 digits. A keyed read of one tier from 1000 L has no member, and so no value, below
that key, and a membership in a range from 1000 L to the level has no value where that range is
reversed, as the square root has none past its root: the oracle reads them, and the tests of these
rates compare the engine with the oracle. The range is reversed only where its lower end is above its
upper end by more than their band (docs/language/numerics.md, "Intervals and bounds"): with no switch,
the run stops one band past the root, not at it."""

import math
from dataclasses import replace
from decimal import localcontext
from fractions import Fraction

import pytest

from napkin.engine import read, run
from napkin.engine.timeline import Plan, Run, dumps, loads, resume
from napkin.engine.timeline.plan import COMPONENT, DECLARED, FAMILY, LINES, MOVING_DECLARED, SPARSE
from napkin.model.compile import compile_text
from napkin.program.build import (
    SINK,
    SOURCE,
    Builder,
    after,
    assign,
    constraint,
    event,
    flow,
    formula,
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
from napkin.program.checkpoint import Breakpoint, Checkpoint
from napkin.program.config import Configuration, Request
from napkin.program.record import Key, Unavailable
from tests.comparison_bands import setting
from tests.engine.test_a_moment_keeps_the_side_of_a_switch import (
    FALLING,
    HALF,
    MODEL,
    MOVES,
    RISING,
    ROOT,
    ROUNDOFF,
    STOPS,
    STORE,
    UNITS,
    WRITES,
    decimal,
    methods_at_the_horizon,
)
from tests.reference.from_program import run_of, values_at

TOTAL = Key('box', ('total',))
REQUEST = Key('box', ('add', 'request'))
ACTUAL = Key('box', ('add', 'actual_rate'))
# The rate of the flow and how the tank moves: the tank falls from 2000 L, or rises from 0 L (the mirror).
GUARDED = {
    'falling': ('(1 L/h * sqrt((tank.level - 1000 L) / 1 L) if tank.level >= 1000 L else 0 L/h)', FALLING),
    'rising': ('(1 L/h * sqrt((1000 L - tank.level) / 1 L) if tank.level <= 1000 L else 0 L/h)', RISING),
}
UNGUARDED = {
    'falling': ('1 L/h * sqrt((tank.level - 1000 L) / 1 L)', FALLING),
    'rising': ('1 L/h * sqrt((1000 L - tank.level) / 1 L)', RISING),
}
# The time of the stage: half a band before the root, a fifth of a band past it (a band is 2 * HALF), or
# after the horizon.
STAGES = {'before-the-root': ROOT - HALF, 'past-the-root': ROOT + 2 * HALF / 5, 'no-stage': Fraction(2000)}
CASES = [(stage, write) for stage in STAGES for write in WRITES if stage != 'no-stage' or write == 'none']
METHODS = {'default': None, 'sparse': SPARSE, 'component': COMPONENT}
# The time to which the run places a change (`Numerics.crossing`).
CROSSING = Configuration(Request(1)).numerics.crossing
# Times before the root, and from it on, at which the record gives the rate.
BEFORE = (ROOT - 1, ROOT - 3 * HALF, ROOT - HALF / 5)
FROM = (ROOT + HALF / 5, ROOT + 3 * HALF, ROOT + Fraction(1, 2))


def model(rate, moves, stage, write, method=None):
    """The program and the configuration: the tank moves through the root at 1 L/h; the flow fills the box
    at `rate` times the factor; the stage at `stage` writes the factor or the mark (`WRITES`)."""
    level, ends = moves
    target, written, _ = WRITES[write]
    text = MODEL.format(
        members='',
        start=level,
        fill=MOVES.format(ends=ends, stop=0),
        box=STORE.format(rate=rate),
        look=decimal(STAGES[stage]),
        target=target,
        value=written,
        starts='',
    )
    found = compile_text(text, UNITS)
    return found.program, replace(found.configuration, method=method)


def filled(stage, write, end=ROOT):
    """The box at the time `end` (no later than the root): the integral of what the flow asks from 0,
    (2/3) ((1000 h)^(3/2) - (1000 h - end)^(3/2)), with the factor from the stage. At 40 digits."""
    with localcontext() as context:
        context.prec = 40

        def primitive(t):  # the integral of sqrt(1000 - s) from s = t to 1000 h
            left = decimal(ROOT - t)
            return 2 * left * left.sqrt() / 3

        look = min(STAGES[stage], end)
        factor = WRITES[write][2]
        total = primitive(Fraction(0)) - primitive(look) + factor * (primitive(look) - primitive(end))
        return float(total)


def tolerance(total):
    """The error of the box that the solver allows: its relative tolerance (`Numerics.rtol`) of the
    amount, with a margin of 10."""
    return 10 * Configuration(Request(1)).numerics.rtol * total


def rates(record, program, times, key=REQUEST):
    (found,) = read(record, program, [key], [float(t) for t in times])
    return found.values


def check_asked(record, program, stage, write, key=REQUEST, times=BEFORE):
    """The rate `key` that the record gives at each of `times`, before the root, is what the flow asks
    there, sqrt(1000 - t) L/h at the time t, times the factor, which is 2 from a stage that writes 2: the
    gap under the square root, the square of the rate over the factor, is 1000 - t to a millionth, or to 16 units of the last place of 1000, the roundoff of a level of 1000 L, which the
    square root magnifies next to the root."""
    for found, t in zip(rates(record, program, times, key), times, strict=True):
        factor = WRITES[write][2] if t >= STAGES[stage] else 1
        gap = float(ROOT - t)
        assert abs((found / factor) ** 2 - gap) <= 1e-6 * gap + 16 * math.ulp(1000.0), (t, found)


def check_guarded(record, program, stage, write, key=REQUEST, times=BEFORE):
    """The run completes; the flow asks the square root before the root and 0 L/h from it; the box holds
    the integral of the square root to the root, and nothing more."""
    assert record.failure is None
    check_asked(record, program, stage, write, key, times)
    assert list(rates(record, program, FROM, key)) == [0.0] * len(FROM)
    total = filled(stage, write)
    (found,) = read(record, program, [TOTAL], [1001])[0].values
    assert found == pytest.approx(total, abs=tolerance(total))
    (at_root,) = read(record, program, [TOTAL], [float(ROOT + HALF)])[0].values
    assert at_root == found


@pytest.mark.parametrize('method', METHODS.values(), ids=METHODS)
@pytest.mark.parametrize(('stage', 'write'), CASES)
@pytest.mark.parametrize('direction', GUARDED)
def test_a_branch_with_no_value_past_its_switch_changes_at_the_root(direction, stage, write, method):
    program, configuration = model(*GUARDED[direction], stage, write, method)
    record = run(program, configuration)
    check_guarded(record, program, stage, write)
    if method is not None:
        assert methods_at_the_horizon(program, configuration, 'box.add') == [method]


def test_the_default_method_of_the_box_is_the_closed_form_of_component():
    program, configuration = model(*GUARDED['falling'], 'no-stage', 'none')
    assert methods_at_the_horizon(program, configuration, 'box.add') == [COMPONENT]


def stops_just_after_the_root(record, program, stage, write, key=REQUEST, times=BEFORE):
    """The run stops with the kind `evaluation` at the first time past the root at which the rate has no
    value, to within the crossing tolerance; the record gives each value before it and none after it."""
    failure = record.failure
    assert failure is not None and failure.detail('kind') == 'evaluation'
    assert float(ROOT) <= failure.t <= float(ROOT) + CROSSING
    assert record.end == failure.t
    check_asked(record, program, stage, write, key, times)
    (found,) = read(record, program, [TOTAL], [float(BEFORE[-1])])[0].values
    total = filled(stage, write, BEFORE[-1])
    assert found == pytest.approx(total, abs=tolerance(total))
    for key in (REQUEST, TOTAL, Key('tank', ('level',))):
        (after_stop,) = read(record, program, [key], [float(t) for t in FROM])
        assert all(isinstance(each, Unavailable) for each in after_stop.values), key


@pytest.mark.parametrize('method', METHODS.values(), ids=METHODS)
@pytest.mark.parametrize('stage', ['before-the-root', 'no-stage'])
@pytest.mark.parametrize('direction', UNGUARDED)
def test_a_rate_with_no_value_past_a_root_stops_the_run_just_after_it(direction, stage, method):
    program, configuration = model(*UNGUARDED[direction], stage, 'none', method)
    stops_just_after_the_root(run(program, configuration), program, stage, 'none')


# ---- a branch of rational values with none past its switch, against the oracle ---------------------------

# One tier from 1000 L: a keyed read below that key has no member, and so no value. The flow reads it at
# the level of the falling tank, or at 2000 L less the level of the rising one, behind the switch at 1000 L.
TIER = """Tier:
    input threshold: L = 0 L
    input price = 1
k1: Tier
    threshold = 1000 L
    price = 1
"""
# id: the rate behind the switch at 1000 L, the members that it reads, how the tank moves, and what the
# box holds at the root with no stage beyond the time of the root (L): the keyed read asks 1 L/h; the
# membership asks 2 L/h while 1500 L (500 L) is in the range from 1000 L to the level of the falling tank
# (from the level of the rising one to 1000 L), up to 500 h, and 1 L/h after. Past the root that range is
# reversed, and has no value.
RATIONAL = {
    'keyed-falling': (
        '(Tier.instances.by(threshold).at(tank.level).price * 1 L/h if tank.level >= 1000 L else 0 L/h)',
        TIER,
        FALLING,
        0,
    ),
    'keyed-rising': (
        '(Tier.instances.by(threshold).at(2000 L - tank.level).price * 1 L/h if tank.level <= 1000 L else 0 L/h)',
        TIER,
        RISING,
        0,
    ),
    'within-falling': (
        '(1 L/h * (2 if 1500 L in [1000 L, tank.level] else 1) if tank.level >= 1000 L else 0 L/h)',
        '',
        FALLING,
        500,
    ),
    'within-rising': (
        '(1 L/h * (2 if 500 L in [tank.level, 1000 L] else 1) if tank.level <= 1000 L else 0 L/h)',
        '',
        RISING,
        500,
    ),
}


def rational(name, stage, write, method=None):
    """`model` with the rate of `RATIONAL`: the flow asks 1 L/h just before the root, times the factor."""
    rate, members, (level, ends), _ = RATIONAL[name]
    target, written, _ = WRITES[write]
    text = MODEL.format(
        members=members,
        start=level,
        fill=MOVES.format(ends=ends, stop=0),
        box=STORE.format(rate=rate),
        look=decimal(STAGES[stage]),
        target=target,
        value=written,
        starts='',
    )
    found = compile_text(text, UNITS)
    return found.program, replace(found.configuration, method=method)


@pytest.mark.parametrize('method', [None, SPARSE], ids=['default', 'sparse'])
@pytest.mark.parametrize(('stage', 'write'), CASES)
@pytest.mark.parametrize('name', RATIONAL)
def test_a_rational_branch_with_no_value_past_its_switch_changes_at_the_root_as_the_oracle_does(
    name, stage, write, method
):
    """The oracle (tests/reference) computes in fractions and has the rule too: the run completes, the box
    holds what the flow asks up to the root, with the factor from the stage, and the engine gives what
    the oracle gives, to the roundoff of its floats."""
    program, configuration = rational(name, stage, write, method)
    record = run(program, configuration)
    assert record.failure is None
    (found,) = read(record, program, [TOTAL], [1001])[0].values
    oracle, failure = run_of(program, configuration)
    assert failure is None
    answer = values_at(oracle, program, [TOTAL], [Fraction(1001)])[TOTAL][0]
    look = min(STAGES[stage], ROOT)
    assert answer == RATIONAL[name][3] + look + WRITES[write][2] * (ROOT - look)
    assert abs(Fraction(found) - answer) <= ROUNDOFF, (found, float(answer))
    assert list(rates(record, program, FROM)) == [0.0] * len(FROM)


# ---- a range whose ends cross, with no switch, against the oracle ----------------------------------------

# The memberships of `RATIONAL` with no switch, and the time at which their range is reversed: its lower
# end is above its upper end by more than their band (docs/language/numerics.md, "Intervals and bounds").
# The band is the comparison factor times the larger of the floor of the level (1 L) and the size of the
# two ends. The falling tank is at 2000 L - t, so [1000 L, tank.level] is reversed by t - 1000 L, and its
# band is 1000 L times the factor: it is reversed from 1000 h + that band. The rising tank is at t, so
# [tank.level, 1000 L] is reversed by t - 1000 L, and its band is t times the factor: it is reversed from
# 1000 h / (1 - the factor). At the root, the two ends are equal, and the range holds 1000 L.
FACTOR = setting(Configuration(Request(1)).numerics.comparison_factor)
CROSSED = {
    'falling': ('1 L/h * (2 if 1500 L in [1000 L, tank.level] else 1)', FALLING, ROOT + FACTOR * ROOT),
    'rising': ('1 L/h * (2 if 500 L in [tank.level, 1000 L] else 1)', RISING, ROOT / (1 - FACTOR)),
}


def crossed(direction, stage, method):
    """`model` with the rate of `CROSSED`, and the stage that writes the mark."""
    rate, moves, _ = CROSSED[direction]
    return model(rate, moves, stage, 'none', method)


@pytest.mark.parametrize('method', [None, SPARSE], ids=['default', 'sparse'])
@pytest.mark.parametrize('stage', ['before-the-root', 'no-stage'])
@pytest.mark.parametrize('direction', CROSSED)
def test_a_range_whose_ends_cross_is_reversed_one_band_past_the_root_on_the_engine_and_the_oracle(
    direction, stage, method
):
    """The range is not reversed at the root, nor inside its band past the root. The oracle stops at the
    exact time from which it is reversed, and the engine stops there to within the crossing tolerance,
    with the kind `evaluation`; the record ends at the stop."""
    program, configuration = crossed(direction, stage, method)
    reversed_from = CROSSED[direction][2]
    oracle, failure = run_of(program, configuration)
    assert failure is not None
    assert oracle.view.t == reversed_from
    record = run(program, configuration)
    stopped = record.failure
    assert stopped is not None and stopped.detail('kind') == 'evaluation'
    assert abs(Fraction(stopped.t) - reversed_from) <= CROSSING
    assert record.end == stopped.t


# ---- a declared solver whose limit has no value past its switch ------------------------------------------

# The times at which the record gives the rate that the solver finds, as the record holds it: on the
# collocation of the steps, which next to the root, where the square root bends most, holds it only to
# the tolerance of the step.
SOLVED = BEFORE[:1]


def solved(direction, stage, write, guarded=True):
    """`s` falls from 2000 L (or rises from 0 L) at 1 L/h and meets 1000 L at 1000 h. A declared solver gives
    the flow into `box` its greatest rate under the square root of the module (behind its switch, or with
    none), times `ops.factor`; the stage at `stage` writes the factor or a mark."""
    b = Builder(UNITS)
    falls = direction == 'falling'
    ends = (this.level, SINK) if falls else (SOURCE, this.level)
    b.entity(
        'tank', value('level', 'L', 2000 if falls else 0, lower=0), flow('fill', *ends, request=q(1, 'L/h'))
    )
    level = named('tank').level
    gap = (level - q(1000, 'L')) if falls else (q(1000, 'L') - level)
    root = q(1, 'L/h') * sqrt(gap / q(1, 'L'))
    if guarded:
        root = ifelse(level >= q(1000, 'L') if falls else level <= q(1000, 'L'), root, q(0, 'L/h'))
    share = solver(
        'share',
        given('feed', named('box').add),
        solve_for(local.feed.actual_rate),
        constraint(local.feed.actual_rate <= root * named('ops').factor),
        maximize(local.feed.actual_rate),
    )
    b.entity(
        'box', value('total', 'L', 0, lower=0), flow('add', SOURCE, this.total, request=q(4, 'L/h')), share
    )
    target, _, factor = WRITES[write]
    look = event('look', after(q(float(STAGES[stage]), 'h'), assign(getattr(this, target), factor)))
    b.entity('ops', value('factor', '', 1), value('mark', '', 0), look)
    b.setup(start(named('ops').look))
    return b.finish(), Configuration(Request(1001))


@pytest.mark.parametrize(('stage', 'write'), CASES)
@pytest.mark.parametrize('direction', GUARDED)
def test_a_moving_solver_whose_limit_has_no_value_past_its_switch_changes_at_the_root(
    direction, stage, write
):
    program, configuration = solved(direction, stage, write)
    assert methods_at_the_horizon(program, configuration, 'box.add') == [MOVING_DECLARED]
    record = run(program, configuration)
    check_guarded(record, program, stage, write, ACTUAL, SOLVED)


@pytest.mark.parametrize('stage', ['before-the-root', 'no-stage'])
@pytest.mark.parametrize('direction', UNGUARDED)
def test_a_moving_solver_whose_limit_has_no_value_past_a_root_stops_just_after_it(direction, stage):
    program, configuration = solved(direction, stage, 'none', guarded=False)
    stops_just_after_the_root(run(program, configuration), program, stage, 'none', ACTUAL, SOLVED)


# ---- a level at rest inside the band below the threshold -------------------------------------------------

RESTS = STAGES['past-the-root']  # the tank rests from there at 1000 L less a fifth of a band


def resting(method):
    """The tank falls from 2000 L by the flow of an event that ends a fifth of a band past the root: from
    there, it rests at 1000 L less a fifth of a band, inside the band of the switch, below it. The flow
    fills the box at the square root behind its switch; the stage comes after the horizon."""
    rate, (level, ends) = GUARDED['falling']
    text = MODEL.format(
        members='',
        start=level,
        fill=STOPS.format(ends=ends, stop=decimal(RESTS)),
        box=STORE.format(rate=rate),
        look=decimal(STAGES['no-stage']),
        target='mark',
        value='1 L',
        starts='tank.fill.start()\n',
    )
    found = compile_text(text, UNITS)
    return found.program, replace(found.configuration, method=method)


def held(kind):
    """`resting` on a held method: the box drains at 0.5 L/h, so that its set is one of the lines (`lines`),
    or a declared solver gives the flow into the box its greatest rate under the square root behind its
    switch (`declared`)."""
    b = Builder(UNITS)
    fill = event('fill', flow('pipe', this.level, SINK, request=q(1, 'L/h')), after(q(float(RESTS), 'h')))
    b.entity('tank', value('level', 'L', 2000, lower=0), fill)
    level = named('tank').level
    root = ifelse(level >= q(1000, 'L'), q(1, 'L/h') * sqrt((level - q(1000, 'L')) / q(1, 'L')), q(0, 'L/h'))
    if kind == 'lines':
        b.entity(
            'box',
            value('total', 'L', 1000, lower=0),
            flow('add', SOURCE, this.total, request=formula(root)),
            flow('out', this.total, SINK, request=q(0.5, 'L/h')),
        )
    else:
        share = solver(
            'share',
            given('feed', named('box').add),
            solve_for(local.feed.actual_rate),
            constraint(local.feed.actual_rate <= root),
            maximize(local.feed.actual_rate),
        )
        b.entity(
            'box',
            value('total', 'L', 0, lower=0),
            flow('add', SOURCE, this.total, request=q(4, 'L/h')),
            share,
        )
    b.setup(start(named('tank').fill))
    return b.finish(), Configuration(Request(1001))


RESTING = {
    'default': (lambda: resting(None), FAMILY),
    'sparse': (lambda: resting(SPARSE), SPARSE),
    'component': (lambda: resting(COMPONENT), COMPONENT),
    'lines': (lambda: held('lines'), LINES),
    'declared': (lambda: held('declared'), DECLARED),
}


@pytest.mark.parametrize('case', RESTING)
def test_a_level_at_rest_inside_the_band_below_the_threshold_stops_the_run_where_it_rests(case):
    """At rest inside the band, the tank counts as on the threshold, so `>=` holds and the flow asks the
    square root of the actual level, which is below 1000 L: the rate has no value at the time at which
    the tank comes to rest, a time that the run reaches, and the run stops there by name, on the method
    of the box there (by default, the family)."""
    made, method = RESTING[case]
    program, configuration = made()
    machine = Run(Plan.of(program, configuration))
    record = machine.run()
    failure = record.failure
    assert failure is not None and failure.detail('kind') == 'evaluation'
    assert failure.t == float(RESTS)
    assert machine.ways.instance_of('box.add').method == method
    check_asked(record, program, 'no-stage', 'none', *((ACTUAL, SOLVED) if case == 'declared' else ()))


# ---- a run stopped near the root -------------------------------------------------------------------------


RESUMED = [
    (direction, stage, write, guarded)
    for direction in GUARDED
    for stage in ('before-the-root', 'past-the-root')
    for write in ('same', 'double')
    for guarded in (True, False)
    if guarded or stage == 'before-the-root'  # a run that stops just after the root has no stage past it
]


@pytest.mark.parametrize(('direction', 'stage', 'write', 'guarded'), RESUMED)
def test_a_run_stopped_near_the_root_resumes_to_the_record_of_the_run_that_did_not_stop(
    direction, stage, write, guarded
):
    """The run stops at the stage, half a band before the root or a fifth of a band past it, and resumes
    from its checkpoint file or in place: the record is that of the run that did not stop, bit for bit."""
    program, configuration = model(*(GUARDED if guarded else UNGUARDED)[direction], stage, write)
    straight = run(program, configuration)
    machine = Run(Plan.of(program, configuration), (Breakpoint('ops.look.step[0]'),))
    stopped = machine.run()
    assert isinstance(stopped, Checkpoint)
    assert stopped.stop.t == float(STAGES[stage])
    assert resume(program, loads(dumps(stopped))) == straight
    assert machine.resume() == straight
