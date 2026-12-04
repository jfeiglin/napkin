"""A run whose rates switch back and forth at a condition stops with `chattering`
(`napkin/engine/continuous/loop.py`, `stalled`, and the message of the method, `Sparse._failed`, for
Sparse and for a component).

The model: a tank whose two outflows are cut off when it is empty (`... if tank > 0 else 0`), with
an inflow that is less than what they ask. Above zero the tank falls; at zero the outflows stop and
the tank rises. The oracles: the closed form of the time at which the tank empties, and the closed
form of the same tank without the condition, whose outflows get what comes in when it is empty.

A segment whose first event is at its start does not chatter: it stops with `no_progress`, and the
message of `Sparse._failed` names that event.
"""

import math
from types import SimpleNamespace

import pytest

from napkin.engine import locate, read, run
from napkin.engine.continuous.loop import stalled
from napkin.engine.numerics import STALLED_STEPS
from napkin.program.build import (
    SOURCE,
    Builder,
    call,
    endpoint,
    flow,
    formula,
    ifelse,
    input_,
    q,
    t,
    this,
    value,
)
from napkin.program.config import Configuration, Numerics, Request
from napkin.program.record import Key
from tests.audit.repro import ran

DEMAND = 1e5  # people/h
SHARES = (1 / 3, 2 / 7)
FILL = 0.9  # the inflow, as a part of what the outflows ask
HORIZON = 40.0
METHODS = ['component', 'sparse']  # the ids of the methods of a moving set without a solver
UNITS = {'h': {'time': 1}, 'people': {'people': 1}}


def tank(level, cut):
    """The program of a tank that starts at `level`; with `cut`, each outflow is cut off when the
    tank is empty. The inflow carries no more than it asks."""
    asked = [this.demand * share for share in SHARES]
    fill = (asked[0] + asked[1]) * FILL
    parts = [
        input_('demand', 'people/h', DEMAND, lower=0, upper=1e12),
        value('tank', 'people', level, lower=0, outflow=endpoint(capacity=q(1e15, 'people/h'))),
        *(value(f'used{k}', 'people', 0, lower=0) for k in range(len(SHARES))),
        flow('fill', SOURCE, this.tank, request=formula(fill), capacity=formula(fill)),
    ]
    for k, rate in enumerate(asked):
        request = formula(ifelse(this.tank > q(0, 'people'), rate, q(0, 'people/h'))) if cut else rate
        parts.append(flow(f'out{k}', this.tank, getattr(this, f'used{k}'), request=request))
    b = Builder(UNITS)
    b.entity('s', *parts)
    return b.finish()


def stopped(program, numerics=None, method=None):
    """The failure of the run of `program`, which must stop."""
    configuration = Configuration(Request(HORIZON), numerics=numerics or Numerics(), method=method)
    record = run(program, configuration)
    assert record.failure is not None
    return record.failure


def test_a_tank_that_starts_empty_on_its_condition_stops_with_chattering():
    """The tank starts at zero, at the switch of its condition: the run stops with `chattering`,
    and names the tank and its two outflows."""
    failure = stopped(tank(0, cut=True))
    message = failure.detail('message')
    assert 'chattering' in message and 's.tank' in message
    assert 's.out0' in message and 's.out1' in message
    assert 0 <= failure.t < HORIZON


def test_a_tank_that_empties_stops_with_chattering_at_the_time_that_it_empties():
    """The tank empties at level / (what goes out - what comes in); there its condition switches
    back and forth, and the run stops there with `chattering`."""
    level = 5e4
    asked = DEMAND * sum(SHARES)
    empty = level / (asked * (1 - FILL))
    # The hand-built tank has no random seed. Its exact emptying time is 105/13 hours.
    assert empty == pytest.approx(105 / 13)
    failure = stopped(tank(level, cut=True))
    message = failure.detail('message')
    assert all(name in message for name in ('chattering', 's.tank', 's.out0', 's.out1'))
    assert failure.t == pytest.approx(105 / 13, rel=1e-9)


def test_the_tank_without_the_condition_gives_its_outflows_what_comes_in_when_it_is_empty():
    """The advice of the diagnostic: without the condition, the tank empties at the same time, and
    after it each outflow gets its share of the inflow."""
    level = 5e4
    asked = DEMAND * sum(SHARES)
    empty = level / (asked * (1 - FILL))
    program = tank(level, cut=False)
    record = run(program, Configuration(Request(HORIZON)))
    assert record.failure is None
    keys = [Key('s', ('tank',)), *(Key('s', (f'used{k}',)) for k in range(len(SHARES)))]
    end = [reading.values[0] for reading in read(record, program, keys, [HORIZON])]
    assert end[0] == pytest.approx(0.0, abs=1e-6)
    for k, share in enumerate(SHARES):
        expected = DEMAND * share * empty + DEMAND * share * FILL * (HORIZON - empty)
        assert end[1 + k] == pytest.approx(expected, rel=1e-9)


def stalled_run(method):
    """The failure of a run whose steps are each too short to tell apart: a stock grows as exp(t), and
    with a relative tolerance of 1e-12 each step of the solver is a few hundredths of an hour, shorter
    than a crossing tolerance of a whole hour; there are more than `STALLED_STEPS` of them in 40 h."""
    growth = q(DEMAND, 'people/h') * call('exp', t * q(1, '1/h'))
    b = Builder(UNITS)
    b.entity('s', value('stock', 'people', 0), flow('grow', SOURCE, this.stock, request=formula(growth)))
    return stopped(b.finish(), Numerics(rtol=1e-12, crossing=1.0), method=method)


@pytest.mark.parametrize('method', [None, 'sparse'], ids=METHODS)
def test_a_run_of_steps_too_short_to_tell_apart_stops_the_run_as_stalled(method):
    """After `STALLED_STEPS` steps in a row that are each shorter than the time between two moments
    that the run tells apart, the run stops with `chattering`, from the start of the first of them."""
    failure = stalled_run(method)
    assert failure.detail('kind') == 'chattering'
    assert f'shorter than 1 h for {STALLED_STEPS} steps in a row, from t = 0 h' in failure.detail('message')


@pytest.mark.parametrize('method', [None, 'sparse'], ids=METHODS)
def test_a_stalled_run_stops_where_it_stalls(method):
    """The failure of a stalled run is where its message says that the run stops, at its last accepted
    steps, and not at the start of its segment."""
    failure = stalled_run(method)
    stop = float(failure.detail('message').removeprefix('The run stops at t = ').split(' h: ')[0])
    assert 0 < stop < HORIZON
    assert failure.t == pytest.approx(stop, abs=0.01)


def test_a_segment_is_stalled_after_so_many_accepted_steps_in_a_row_that_are_too_short():
    moment = Numerics().crossing
    short = moment / 2
    counter = SimpleNamespace(brief=0, brief_from=None)
    t = 3.0
    for _ in range(STALLED_STEPS - 1):
        assert not stalled(counter, t, t + short, moment)
        t += short
    assert stalled(counter, t, t + short, moment)
    assert counter.brief_from == 3.0
    # A longer step starts the count again.
    counter = SimpleNamespace(brief=0, brief_from=None)
    for _ in range(STALLED_STEPS - 1):
        stalled(counter, t, t + short, moment)
        t += short
    assert not stalled(counter, t, t + 2 * moment, moment)
    t += 2 * moment
    for _ in range(STALLED_STEPS - 1):
        assert not stalled(counter, t, t + short, moment)
        t += short
    assert stalled(counter, t, t + short, moment)


def test_a_segment_whose_first_event_is_at_its_start_stops_with_no_progress_and_names_the_event(monkeypatch):
    """A segment whose first event is at its start stops the run with `no_progress`. The message says
    what the solver did: the event, its stock, and the level of the stock against its bound and its
    band. It does not list the conditions of the set. tank.level of tangent.scn (audit 4.3) leaves its
    bound at 1000/sqrt(2) h. Here a step that starts on its bound has an event at its start, the rule
    before the band: a row of a Radau step that starts in the band of its face, at it or past it,
    changes at the start of the step (`locate._on_cubic`)."""
    on_cubic = locate._on_cubic

    def before_the_band(cubic, band):
        direction = cubic.direction
        gap, start = locate._signed(
            cubic.initial,
            cubic.level,
            direction,
            cubic.c * direction,
            cubic.b * direction,
            cubic.a * direction,
        )
        outward = start if cubic.start == 0 else gap(cubic.start)
        return cubic.start if 0 <= outward < band else on_cubic(cubic, band)

    monkeypatch.setattr(locate, '_on_cubic', before_the_band)
    _, record = ran('tangent')
    failure = record.failure
    assert failure.detail('kind') == 'no_progress'
    assert failure.t == pytest.approx(1000 / math.sqrt(2), rel=1e-9)
    message = failure.detail('message')
    assert 'Integration made no progress: the segment ends at its start' in message
    assert 'a lower bound event of tank.level, whose level 1.0 is 0.0 from its lower bound 1.0' in message
    assert 'against a band of 1e-09' in message
    assert 'chattering' not in message
