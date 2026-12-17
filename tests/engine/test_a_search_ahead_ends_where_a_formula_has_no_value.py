"""A search of the engine that reads a formula at a time ahead of the run takes a time at which the formula
has no value as the end of what it sees: it gives the first change before the first time at which the
formula has no value, and else that time. So the step ends there or before, the run arrives there, and
the run stops with the kind `evaluation` only at a time that it reaches (docs/engine/methods.md,
"Branches and the comparison band": "A search of the engine reads formulas at times ahead of the run";
docs/language/numerics.md, "The band rule": "the same square root with no switch stops the run just after
the root", and "Where a change is placed"; `locate.first_change`).

A tank moves at 1 L/h and meets 1000 L at 1000 h (`test_a_moment_keeps_the_side_of_a_switch`). A pipe from
SOURCE to SINK, with a capacity of 1000 L/h, asks `1 L/h * sqrt((tank.level - 1000 L) / 1 L)` while the
tank falls, or `1 L/h * sqrt((1000 L - tank.level) / 1 L)` while it rises: no switch guards the square
root, which has no value past the root. The set of the pipe has no store, so no solver makes its step:
the search of its switch, the request against the capacity (`Triggers.switching_time`), reads the request
at the end of its window, past the root. That read had no value, and the run stopped at the start of the
step: at 0 h, at the stage half a band before the root, or at a step of the tank on Sparse. Now it stops
just after the root, to within the crossing tolerance, on each method that can hold the pipe: the default
(Sparse, with the tank on its line) and Sparse (the tank on Sparse too). Component cannot hold it.

One program for each other search that can read a formula with no value ahead of the run:

- a switch inside the request of the pipe whose side has no value past the root, `1 L/h if
  sqrt(...) >= 0 else 2 L/h` (the search of a switch on a curve, `integrate.switch_time`);
- a pipe whose capacity equals its request, so that the switch holds its band, and whose capacity has no
  value past the root (the search of the exit of a band, `integrate.switch_time` with the side 0);
- a pipe that asks the price of a keyed read of one tier at 1000 L by the level of the tank, which has no
  member past the root (W28): a line on the default method (`Triggers.switching_time`, the read at the
  end of the window), and the walk of a curve on Sparse (`Triggers._contact`, the read at the horizon).
  The oracle (tests/reference) reads it, and stops at the root: each value that the record has before it
  is the oracle's;
- the same switch in the rate of a declared solver (`MovingDeclared._switches`) and in the request of a
  flow into a store (`Sparse._changes`, which a read with no value ends at a band exit already);
- the locator itself (`locate.first_change`), on each form of its search: a root, the band rule by the
  ends of a step, an exit placed `OUTSIDE`, a change placed to the crossing tolerance and the walk of a
  bound on the motion. A read that has no value at the start of a search is a failure where the run
  stands.

The oracle computes in fractions and has no square root, so the values of the square root come from the
rule, by arithmetic, at 40 digits (`check_asked`)."""

import math
from dataclasses import replace

import pytest

from napkin.core.errors import ExpressionError
from napkin.engine import read, run
from napkin.engine.continuous import dense
from napkin.engine.locate import CROSSING as PLACED_TO_THE_CROSSING
from napkin.engine.locate import OUTSIDE, first_change, rule
from napkin.engine.timeline.plan import COMPONENT, MOVING_DECLARED, SPARSE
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
from napkin.program.record import Key, Unavailable
from tests.engine.test_a_branch_with_no_value_past_its_switch import (
    ACTUAL,
    BEFORE,
    CROSSING,
    FROM,
    REQUEST,
    STAGES,
    TIER,
    TOTAL,
    UNGUARDED,
    check_asked,
    tolerance,
)
from tests.engine.test_a_moment_keeps_the_side_of_a_switch import (
    MODEL,
    MOVES,
    PIPE,
    ROOT,
    STORE,
    UNITS,
    decimal,
    methods_at_the_horizon,
)
from tests.reference.from_program import run_of, values_at

LEVEL = Key('tank', ('level',))
# The methods that can hold the pipe: the default, and Sparse. Component refuses it.
METHODS = {'default': None, 'sparse': SPARSE}
STAGED = ['before-the-root', 'no-stage']
# What has no value past the root, as the tank falls and as it rises.
GAPS = {'falling': '(tank.level - 1000 L) / 1 L', 'rising': '(1000 L - tank.level) / 1 L'}
# A switch inside the request whose side has no value past the root.
SWITCHED = '(1 L/h if sqrt({gap}) >= 0 else 2 L/h)'
# A pipe whose capacity equals its request: the switch of the two holds its band.
BAND = """box:
    flow add: SOURCE -> SINK
        request = 1 L/h
        capacity = formula(1 L/h + 0 * {rate})
"""
# The price of the one tier at 1000 L, read by the level of the tank: no member past the root.
KEYED = {
    'falling': 'Tier.instances.by(threshold).at(tank.level).price * 1 L/h',
    'rising': 'Tier.instances.by(threshold).at(2000 L - tank.level).price * 1 L/h',
}


def compiled(direction, stage, box, members='', method=None):
    """The program and the configuration of `MODEL` with the box `box`; the stage writes a mark that no
    rate reads."""
    _, (level, ends) = UNGUARDED[direction]
    text = MODEL.format(
        members=members,
        start=level,
        fill=MOVES.format(ends=ends, stop=0),
        box=box,
        look=decimal(STAGES[stage]),
        target='mark',
        value='1 L',
        starts='',
    )
    found = compile_text(text, UNITS)
    return found.program, replace(found.configuration, method=method)


def pipes(name, direction):
    """The box of each pipe of a set with no store, and the rate that it asks before the root."""
    rate = UNGUARDED[direction][0]
    return {
        'request': PIPE.format(rate=rate),
        'switch': PIPE.format(rate=SWITCHED.format(gap=GAPS[direction])),
        'band': BAND.format(rate=rate),
    }[name]


def rates(record, program, key, times):
    (found,) = read(record, program, [key], [float(t) for t in times])
    return list(found.values)


def stops_just_after_the_root(record):
    """The run stops with the kind `evaluation` at the first time past the root at which the formula has
    no value, to within the crossing tolerance, and the record ends there."""
    failure = record.failure
    assert failure is not None and failure.detail('kind') == 'evaluation', failure
    assert float(ROOT) <= failure.t <= float(ROOT) + CROSSING, failure.t
    assert record.end == failure.t


def has_none_after(record, program, *keys):
    for key in keys:
        assert all(isinstance(each, Unavailable) for each in rates(record, program, key, FROM)), key


# ---- a pipe whose request has no value past a root ---------------------------------------------------------


@pytest.mark.parametrize('method', METHODS.values(), ids=METHODS)
@pytest.mark.parametrize('stage', STAGED)
@pytest.mark.parametrize('direction', UNGUARDED)
def test_a_pipe_whose_request_has_no_value_past_a_root_stops_just_after_it(direction, stage, method):
    """The square root with no switch: the run stops just after the root. Before it, the pipe asks and
    carries sqrt(1000 - t) L/h at the time t; after it, the record has no value."""
    program, configuration = compiled(direction, stage, pipes('request', direction), method=method)
    record = run(program, configuration)
    stops_just_after_the_root(record)
    for key in (REQUEST, ACTUAL):
        check_asked(record, program, stage, 'none', key)
    has_none_after(record, program, REQUEST, ACTUAL, LEVEL)
    assert methods_at_the_horizon(program, configuration, 'box.add') == [SPARSE]


@pytest.mark.parametrize('direction', UNGUARDED)
def test_component_cannot_hold_the_pipe(direction):
    program, configuration = compiled(direction, 'no-stage', pipes('request', direction), method=COMPONENT)
    failure = run(program, configuration).failure
    assert failure is not None and failure.detail('kind') == 'method_cannot_hold' and failure.t == 0


@pytest.mark.parametrize('method', METHODS.values(), ids=METHODS)
@pytest.mark.parametrize('stage', STAGED)
@pytest.mark.parametrize('direction', UNGUARDED)
@pytest.mark.parametrize('name', ['switch', 'band'])
def test_a_switch_of_a_pipe_whose_side_has_no_value_past_a_root_stops_just_after_it(
    name, direction, stage, method
):
    """A switch inside the request whose side has no value past the root (a switch on a curve), and a
    capacity that equals the request and has no value past the root (the switch holds its band): the run
    stops just after the root, and the pipe carries 1 L/h before it."""
    program, configuration = compiled(direction, stage, pipes(name, direction), method=method)
    record = run(program, configuration)
    stops_just_after_the_root(record)
    assert rates(record, program, ACTUAL, BEFORE) == [1.0] * len(BEFORE)
    has_none_after(record, program, ACTUAL, LEVEL)


# ---- a pipe whose keyed read has no member past a root, against the oracle --------------------------------


@pytest.mark.parametrize('method', METHODS.values(), ids=METHODS)
@pytest.mark.parametrize('stage', STAGED)
@pytest.mark.parametrize('direction', UNGUARDED)
def test_a_pipe_whose_keyed_read_has_no_member_past_a_root_stops_at_the_root_as_the_oracle_does(
    direction, stage, method
):
    """The price of the tier at 1000 L, read by the level: the read has no member past the root, and the
    run stops at the root, to within the crossing tolerance. The oracle stops at the root, and each value
    that the record has before it is the oracle's."""
    box = PIPE.format(rate=KEYED[direction])
    program, configuration = compiled(direction, stage, box, members=TIER, method=method)
    record = run(program, configuration)
    failure = record.failure
    assert failure is not None and failure.detail('kind') == 'evaluation'
    assert abs(failure.t - float(ROOT)) <= CROSSING, failure.t
    assert record.end == failure.t
    has_none_after(record, program, REQUEST, ACTUAL, LEVEL)
    oracle, stop = run_of(program, configuration)
    assert stop is not None and oracle.view.t == ROOT
    exact = values_at(oracle, program, [REQUEST, ACTUAL, LEVEL], BEFORE)
    for key in (REQUEST, ACTUAL, LEVEL):
        assert rates(record, program, key, BEFORE) == [float(each) for each in exact[key]], key


# ---- the switch of a declared solver, and the switch of a flow into a store -------------------------------


def solved(direction, stage):
    """`tank` moves through 1000 L at 1000 h; a declared solver gives the flow into `box` its greatest
    rate under `1 L/h if sqrt(...) >= 0 else 2 L/h`, whose side has no value past the root."""
    b = Builder(UNITS)
    falls = direction == 'falling'
    ends = (this.level, SINK) if falls else (SOURCE, this.level)
    b.entity(
        'tank', value('level', 'L', 2000 if falls else 0, lower=0), flow('fill', *ends, request=q(1, 'L/h'))
    )
    level = named('tank').level
    gap = (level - q(1000, 'L')) if falls else (q(1000, 'L') - level)
    limit = ifelse(sqrt(gap / q(1, 'L')) >= 0, q(1, 'L/h'), q(2, 'L/h'))
    share = solver(
        'share',
        given('feed', named('box').add),
        solve_for(local.feed.actual_rate),
        constraint(local.feed.actual_rate <= limit),
        maximize(local.feed.actual_rate),
    )
    b.entity(
        'box', value('total', 'L', 0, lower=0), flow('add', SOURCE, this.total, request=q(4, 'L/h')), share
    )
    look = event('look', after(q(float(STAGES[stage]), 'h'), assign(this.mark, 1)))
    b.entity('ops', value('factor', '', 1), value('mark', '', 0), look)
    b.setup(start(named('ops').look))
    return b.finish(), Configuration(Request(1001))


@pytest.mark.parametrize('stage', STAGED)
@pytest.mark.parametrize('direction', UNGUARDED)
def test_a_switch_of_a_declared_solver_whose_side_has_no_value_past_a_root_stops_just_after_it(
    direction, stage
):
    program, configuration = solved(direction, stage)
    assert methods_at_the_horizon(program, configuration, 'box.add') == [MOVING_DECLARED]
    record = run(program, configuration)
    stops_just_after_the_root(record)
    assert rates(record, program, ACTUAL, BEFORE[:1]) == [pytest.approx(1.0, rel=1e-6)]
    has_none_after(record, program, ACTUAL, TOTAL, LEVEL)


@pytest.mark.parametrize('method', METHODS.values(), ids=METHODS)
@pytest.mark.parametrize('stage', STAGED)
@pytest.mark.parametrize('direction', UNGUARDED)
def test_a_switch_of_a_flow_into_a_store_whose_side_has_no_value_past_a_root_stops_just_after_it(
    direction, stage, method
):
    """The reads of the step of the store find the side with no value past the root, and end the step at
    a band exit there (`Sparse._changes`): the box holds 1 L for each hour before it."""
    box = STORE.format(rate=SWITCHED.format(gap=GAPS[direction]))
    program, configuration = compiled(direction, stage, box, method=method)
    record = run(program, configuration)
    stops_just_after_the_root(record)
    assert rates(record, program, REQUEST, BEFORE) == [1.0] * len(BEFORE)
    for found, at in zip(rates(record, program, TOTAL, BEFORE), BEFORE, strict=True):
        assert found == pytest.approx(float(at), abs=tolerance(float(at))), at
    has_none_after(record, program, REQUEST, TOTAL, LEVEL)


# ---- the locator -------------------------------------------------------------------------------------------

# g has a value up to SEEN and none past it: the first float time past SEEN is the first with none.
SEEN = 7.0
BLIND = math.nextafter(SEEN, math.inf)


def ending(root):
    """g = root - t up to SEEN, and no value past it (the error of a read of a formula there)."""

    def g(t):
        if t > SEEN:
            raise ExpressionError(f'no value at {t} h')
        return root - t

    return g


@pytest.mark.parametrize(
    'search',
    [
        lambda g: first_change(g, 0.0, 10.0, held=None, side=1),
        lambda g: first_change(g, 0.0, 10.0),
        lambda g: first_change(g, 0.0, 10.0, place=OUTSIDE),
        lambda g: first_change(g, 0.0, 10.0, place=PLACED_TO_THE_CROSSING, crossing=1e-8),
        lambda g: first_change(g, 0.0, 10.0, held=None, side=1, accepted=(g(0.0), -1.0)),
    ],
    ids=['root', 'ends', 'outside', 'crossing', 'accepted'],
)
def test_the_locator_ends_its_search_at_the_first_time_at_which_g_has_no_value(search):
    """With no change before that time, the search gives it; with one, the change. Of a caller that read
    the end itself (`accepted`), the reads between the ends."""
    assert search(ending(9.0)) == BLIND
    found = search(ending(5.0))
    assert found is not None and found != BLIND and abs(found - 5.0) <= 1e-8, found


def test_the_walk_of_a_bound_on_the_motion_ends_at_the_first_time_at_which_g_has_no_value():
    """A walk that halves past SEEN (the bound says that g can reach its edge there) meets no value; one
    with a change before it gives the change."""
    early = {}

    def motion(s, e):
        return dense.line(9.0 - s, -1.0, e - s)

    edges = rule(1, 9.0, 0.0, 0.0)
    assert first_change(ending(9.0), 0.0, 10.0, motion, edges=edges, early=early) == BLIND
    assert early.get(None) == -math.inf
    assert abs(first_change(ending(5.0), 0.0, 10.0, motion, edges=edges) - 5.0) <= 1e-8


def test_a_read_with_no_value_at_the_start_of_a_search_is_a_failure_where_the_run_stands():
    with pytest.raises(ExpressionError):
        first_change(ending(9.0), SEEN + 1, 10.0)
