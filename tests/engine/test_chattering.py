"""A run whose rates switch back and forth at a condition rests on it (docs/design/decisions.md, change
38: `napkin/engine/surfaces.py`), and a run whose steps stay too short to tell apart stops with
`chattering` (`napkin/engine/continuous/loop.py`, `stalled`).

The model: a tank whose two outflows are cut off when it is at or below a mark (`... if tank > mark
else 0`), with an inflow that is less than what they ask. Above the mark the tank falls; at the mark
the outflows stop and the tank rises: each side moves it onto the mark, so it rests there, with
α = σ+ / (σ+ - σ−) of the rates on the closed side (σ−, the inflow) and on the open side (σ+, the
inflow less what the outflows ask), 1 - FILL. Each outflow gets 1 - α = FILL of what it asks, which is
its share of what comes in. With the mark at zero, the empty bound of the tank holds the open side:
held there, the outflows share what comes in and the tank stays (σ+ = 0), so the open side holds and
nothing rests, with the same rates. The oracles: the closed form of the time at which the tank reaches
its mark, and the closed form of the same tank without the condition, whose outflows get what comes
in when it is empty.

A segment whose first event is at its start stops with `no_progress`, and the message of
`Sparse._failed` names that event.
"""

from types import SimpleNamespace

import pytest

from napkin.engine import locate, read, run
from napkin.engine.continuous import loop
from napkin.engine.continuous.loop import stalled
from napkin.engine.numerics import STALLED_STEPS
from napkin.engine.timeline import sparse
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

DEMAND = 1e5  # people/h
SHARES = (1 / 3, 2 / 7)
FILL = 0.9  # the inflow, as a part of what the outflows ask
HORIZON = 40.0
MARK = 1e4  # people: the level at and below which the outflows are cut off, where the tank rests
METHODS = ['component', 'sparse']  # the ids of the methods of a moving set without a solver
UNITS = {'h': {'time': 1}, 'people': {'people': 1}}


def tank(level, cut, mark=0.0):
    """The program of a tank that starts at `level`; with `cut`, each outflow is cut off when the
    tank is at or below `mark`. The inflow carries no more than it asks."""
    asked = [this.demand * share for share in SHARES]
    fill = (asked[0] + asked[1]) * FILL
    parts = [
        input_('demand', 'people/h', DEMAND, lower=0, upper=1e12),
        value('tank', 'people', level, lower=0, outflow=endpoint(capacity=q(1e15, 'people/h'))),
        *(value(f'used{k}', 'people', 0, lower=0) for k in range(len(SHARES))),
        flow('fill', SOURCE, this.tank, request=formula(fill), capacity=formula(fill)),
    ]
    for k, rate in enumerate(asked):
        request = formula(ifelse(this.tank > q(mark, 'people'), rate, q(0, 'people/h'))) if cut else rate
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


def ends(level, cut, mark, method=None):
    """The record of the run of the tank, which must complete, and the time at which the tank reaches
    its mark; the end of the tank and of each outflow, against their closed forms: each outflow gets
    what it asks until then, and FILL of it after."""
    asked = DEMAND * sum(SHARES)
    reached = (level - mark) / (asked * (1 - FILL))
    program = tank(level, cut, mark)
    record = run(program, Configuration(Request(HORIZON), method=method))
    assert record.failure is None
    keys = [Key('s', ('tank',)), *(Key('s', (f'used{k}',)) for k in range(len(SHARES)))]
    end = [reading.values[0] for reading in read(record, program, keys, [HORIZON])]
    assert end[0] == pytest.approx(mark, abs=1e-6)
    for k, share in enumerate(SHARES):
        expected = DEMAND * share * reached + DEMAND * share * FILL * (HORIZON - reached)
        assert end[1 + k] == pytest.approx(expected, rel=1e-9)
    return record, reached


def rested(level, method):
    """The run of the tank cut off at MARK that starts at `level`, which must rest on its switch from
    the time that it reaches it: its trace entry of the rest."""
    asked = DEMAND * sum(SHARES)
    record, reached = ends(level, True, MARK, method)
    (entry,) = [entry for entry in record.trace if entry.kind in ('rest', 'repel')]
    details = dict(entry.details)
    assert (entry.kind, entry.part, details['flows']) == (
        'rest',
        's.tank against 10000.0 people',
        ('s.out0', 's.out1'),
    )
    assert entry.t == pytest.approx(reached, rel=1e-9, abs=1e-12)
    # σ− is the inflow, FILL of what the outflows ask; σ+ is the inflow less what they ask.
    assert details['sides'] == pytest.approx((FILL * asked, -(1 - FILL) * asked), rel=1e-12)
    assert details['alpha'] == pytest.approx(1 - FILL, rel=1e-12)


@pytest.mark.parametrize('method', [None, 'sparse'], ids=METHODS)
def test_a_tank_that_starts_on_its_condition_rests_on_it(method):
    """The tank starts at its mark, at the switch of its condition: it rests there from the start, and
    each outflow gets its share of what comes in."""
    rested(MARK, method)


@pytest.mark.parametrize('method', [None, 'sparse'], ids=METHODS)
def test_a_tank_that_reaches_its_condition_rests_on_it_from_the_time_that_it_reaches_it(method):
    """The tank reaches its mark at (level - mark) / (what goes out - what comes in), the exact time
    84/13 hours; it rests on its condition from there."""
    level = 5e4
    assert (level - MARK) / (DEMAND * sum(SHARES) * (1 - FILL)) == pytest.approx(84 / 13)
    rested(level, method)


@pytest.mark.parametrize('level', [0, 5e4], ids=['empty', 'emptying'])
@pytest.mark.parametrize('method', [None, 'sparse'], ids=METHODS)
def test_a_tank_whose_condition_is_at_its_empty_bound_holds_its_open_side_there(method, level):
    """With the mark at zero, the tank that starts empty, or that empties at the exact time 105/13 hours,
    stays on its empty bound with its outflows open, each at its share of what comes in: no switch
    rests and none repels."""
    record, _ = ends(level, True, 0.0, method)
    assert [entry for entry in record.trace if entry.kind in ('rest', 'repel')] == []


def test_the_tank_without_the_condition_gives_its_outflows_what_comes_in_when_it_is_empty():
    """Without the condition, the tank empties at the same time, and after it each outflow gets its
    share of the inflow."""
    ends(5e4, False, 0.0)


def stalled_run(method, monkeypatch):
    """The failure of a run whose steps are each too short to tell apart, and each stall that the stall
    rule finds (`loop.stalled`): the start of the first short step and the end of the last. A stock
    grows as exp(t), and with a relative tolerance of 1e-12 each step of the solver is a few hundredths
    of an hour, shorter than a crossing tolerance of a whole hour; there are more than `STALLED_STEPS`
    of them in 40 h."""
    stalls = []

    def counted(counter, start, end, crossing):
        found = stalled(counter, start, end, crossing)
        if found:
            stalls.append((counter.brief_from, float(end)))
        return found

    monkeypatch.setattr(loop, 'stalled', counted)
    growth = q(DEMAND, 'people/h') * call('exp', t * q(1, '1/h'))
    b = Builder(UNITS)
    b.entity('s', value('stock', 'people', 0), flow('grow', SOURCE, this.stock, request=formula(growth)))
    return stopped(b.finish(), Numerics(rtol=1e-12, crossing=1.0), method=method), stalls


@pytest.mark.parametrize('method', [None, 'sparse'], ids=METHODS)
def test_a_run_of_steps_too_short_to_tell_apart_stops_the_run_as_stalled(method, monkeypatch):
    """After `STALLED_STEPS` steps in a row that are each shorter than the time between two moments
    that the run tells apart, the run stops with `chattering`, from the start of the first of them; its
    message is the stall rule's (`loop.stall_reason`) at the end of the last of them."""
    failure, [(first, end)] = stalled_run(method, monkeypatch)
    assert failure.detail('kind') == 'chattering'
    assert first == 0
    assert failure.detail('message') == loop.stopped(end, loop.stall_reason(1.0, first))


@pytest.mark.parametrize('method', [None, 'sparse'], ids=METHODS)
def test_a_stalled_run_stops_where_it_stalls(method, monkeypatch):
    """The failure of a stalled run is where the stall rule stops it, at its last accepted steps, and
    not at the start of its segment."""
    failure, [(_, end)] = stalled_run(method, monkeypatch)
    assert 0 < end < HORIZON
    assert failure.t == pytest.approx(end, abs=0.01)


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
    """A segment whose first event is at its start stops the run with `no_progress`. The message of the
    method (`Sparse._failed`) is given what the solver did, each event there, and names its stock. Here
    a stock starts empty, on its bound, and fills as exp(t); its first step starts on its bound and has
    an event at its start, by the rule before the band: a row of a Radau step that starts in the band
    of its face, at it or past it, changes at the start of the step (`locate._on_cubic`)."""
    on_cubic = locate._on_cubic
    failed, said = sparse.Sparse._failed, []

    def named(self, at, why, events=None):
        said.extend(
            (float(each), self.stores[name], kind, float(self.y[name])) for each, name, kind in events or ()
        )
        return failed(self, at, why, events)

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
    monkeypatch.setattr(sparse.Sparse, '_failed', named)
    growth = q(DEMAND, 'people/h') * call('exp', t * q(1, '1/h'))
    b = Builder(UNITS)
    b.entity(
        's', value('stock', 'people', 0, lower=0), flow('grow', SOURCE, this.stock, request=formula(growth))
    )
    failure = stopped(b.finish(), method='sparse')
    assert failure.detail('kind') == 'no_progress'
    assert failure.t == 0
    assert said == [(0.0, 's.stock', 'lower bound', 0.0)]
    assert 's.stock' in failure.detail('message')
