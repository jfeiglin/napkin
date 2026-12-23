"""A prediction is made again only where what it read changed or what it found came.

Between two moments, each watched condition gives the first time after now at which one of its
comparisons on moving values can change its answer (`Triggers.predict`). What a prediction gives is
a function of the condition, of the steps of the ways that move what it reads, of the values that it
reads and of the time from which it searches. The run keeps each prediction (`Triggers.forecasts`)
with what it read: the stamp of each name (`Run.stamps`) and the course of each set of the ways
(`Way.course_of`), which grows where what the set gives can change. At a moment that changes none
of these and at which nothing that the prediction found came, the prediction holds, and its search
does not run again. Where a search places a crossing depends on its window: at a moment before which
no other moment that the run knows comes before a time that the prediction found, the prediction is
made again in the window to that moment (`Triggers._of_the_moment`), so that each contact that the
run acts on is placed as the run that makes each prediction at each moment places it; a prediction
whose comparisons are lines and curves with the window of that search, only where a search from now
can place one of its changes in the band of the earliest contact (`Triggers._later`, `Triggers._due`,
tests/engine/test_searches_of_the_moment.py, tests/engine/test_two_searches_of_one_change.py). A
checkpoint holds each kept prediction whole (its condition, what it read and what it found), so that
a run that resumes, in its process or in another, keeps what the run that did not stop keeps, and
finds what it found, bit for bit.

The programs:

- `tank`: a tank fills on one line at 0.7 L/h from 0 L, and a trigger watches `water >= 50 L`,
  which the line reaches at 50/0.7 h. It enters the band of 50 L (5e-8 L) 7.1e-8 h before, more than
  the crossing tolerance, and the trigger fires there (`entered`). A tick adds one to `ticks` at each
  hour: each tick is a moment, at which the line goes on as it is, and the trigger reads nothing that
  a tick writes.
- `curve`: a tank of 100 L drains at 2 sqrt(water / 1 L) L/h on the sparse integrator, so it holds
  (10 - t)^2 L, and a trigger watches `water <= 1 L`, which it reaches at 9 h. Ticks come at `n`
  even times before 8.5 h: a step of the integrator spans several of them, and its prediction is
  made once for each step.
- `pair`: a tank `a` fills at 0.7 L/h from 0 L and a tank `b` drains at 0.5 L/h from 60 L. A trigger
  watches `a.water >= 50 L or b.water <= 10 L` (true first at 50/0.7 h), and an assertion
  `a.water <= b.water + 100 L and b.water <= a.water + 70 L` reads two moving sides in each of its
  comparisons, so its search chooses the sides of the band of each one (`_assertion_choice`). The
  difference a - b is 1.2 t - 60 L, so the assertion holds to the horizon. The trigger fires where
  `a` enters the band of 50 L, as in `tank`.
- `counted`: the tank of `tank`, whose trigger watches `water + ticks * 1 L >= 50 L`. Each tick
  writes what the condition reads, so its prediction is made again at each tick. After the last of
  `n` ticks the line reaches the threshold where 0.7 t + n = 50, and enters its band (5e-8 L), where
  the trigger fires, 7.1e-8 h before.
- `draining`: a tank holds 50 L, and at 2 h an occurrence starts that drains it through a flow of
  its own at `rate` for 10 h, then finishes, and its flow leaves. A trigger watches `water <= 20 L`.
  At 4 L/h the tank reaches 20 L at 9.5 h. At 2 L/h it holds 30 L from 12 h: the prediction that the
  start made (20 L at 17 h) is no answer after the finish, which makes it again.
- `band`: a line that enters the comparison band of its threshold two hours before its root (`band`):
  its comparison changes there, and the run has a moment there.
- `near`: a crossing on the dense output of the sparse integrator that a search places a few roundings
  apart in a longer window (`near`).

Each program runs three ways: keeping its predictions, making each prediction again at each moment
(as the run did before), and with the checked run (`failures.FAST_PATHS_CHECKED`), which makes each
kept prediction again and stops with an `InternalFault` where the two differ.
"""

from __future__ import annotations

import math
from collections import Counter
from fractions import Fraction

import pytest

from napkin.core import expr as nodes
from napkin.engine import failures, run
from napkin.engine.failures import InternalFault
from napkin.engine.timeline import Plan, Run, dumps, loads, resume
from napkin.engine.timeline.plan import SPARSE
from napkin.engine.timeline.run import Run as RunOf
from napkin.engine.timeline.saved import decoded
from napkin.engine.timeline.triggers import Triggers
from napkin.program.build import (
    SINK,
    SOURCE,
    Builder,
    after,
    assertion,
    endpoint,
    event,
    flow,
    formula,
    named,
    q,
    sqrt,
    start,
    t,
    this,
    value,
)
from napkin.program.canonical import value_bytes
from napkin.program.checkpoint import Breakpoint, Checkpoint
from napkin.program.config import Configuration, Request
from tests.comparison_bands import changes_between
from tests.engine.test_checkpoints import UNITS, alarm, in_a_fresh_process, stages, ticks
from tests.engine.test_decisions_at_one_door import PROGRAMS as DECIDING
from tests.engine.test_decisions_at_one_door import STAGED

WATCHED = "tank.water >= q(50, 'L')"
CONTACT = 50 / 0.7  # the root of the line of `tank`


def entered(rate, start=0, level=50):
    """Where a line that rises at `rate` L/h from `start` L at 0 h enters the band of `level` L below
    it: (the earliest time, the latest time) at which a trigger on `>= level` fires there
    (`changes_between`). Below the level the larger side is the level, so the band is
    `comparison_factor` times the level (docs/language/numerics.md, "The comparison band"), and
    `x >= 5 L` holds from 5 L less the band ("The band rule")."""
    return changes_between(level, rate, CONFIGURATION.numerics, start=start)


def fired_at(record, rate, start=0):
    """Whether the record has one fire, of the alarm, where its line enters its band (`entered`)."""
    earliest, latest = entered(rate, start)
    ((part, at),) = fires(record)
    return part == 'tank.alarm.when[0]' and earliest <= at <= latest


def _tank(n, test):
    b = Builder(UNITS)
    b.entity(
        'tank',
        value('water', 'L', 0, lower=0, upper=100),
        value('ticks', '', 0),
        value('alarms', '', 0),
        flow('fill', SOURCE, this.water, request=q(0.7, 'L/h')),
        ticks(*range(1, n + 1)),
        alarm(test),
    )
    b.setup(start(named('tank').tick))
    return b.finish()


def tank(n):
    """The tank with `n` ticks, at 1 h to `n` h."""
    return _tank(n, this.water >= q(50, 'L'))


def counted(n, each=None):
    """The tank whose condition reads what each of its `n` ticks writes: `each` (1 L) per tick."""
    return _tank(n, this.water + this.ticks * (q(1, 'L') if each is None else each) >= q(50, 'L'))


def curve(n):
    """The tank on the sparse integrator, with `n` ticks before 8.5 h."""
    b = Builder(UNITS)
    b.entity(
        'tank',
        value('water', 'L', 100, lower=0, outflow=endpoint(capacity=q(50, 'L/h'))),
        value('ticks', '', 0),
        value('alarms', '', 0),
        flow('drain', this.water, SINK, request=formula(sqrt(this.water / q(1, 'L')) * q(2, 'L/h'))),
        ticks(*(k * 8.5 / (n + 1) for k in range(1, n + 1))),
        alarm(this.water <= q(1, 'L')),
    )
    b.setup(start(named('tank').tick))
    return b.finish()


def pair(n):
    """The two tanks, with `n` ticks at 1 h to `n` h."""
    b = Builder(UNITS)
    b.entity('a', value('water', 'L', 0, lower=0), flow('fill', SOURCE, this.water, request=q(0.7, 'L/h')))
    b.entity('b', value('water', 'L', 60, lower=0), flow('drain', this.water, SINK, request=q(0.5, 'L/h')))
    a, b_ = named('a').water, named('b').water
    b.entity(
        'tank',
        value('ticks', '', 0),
        value('alarms', '', 0),
        ticks(*range(1, n + 1)),
        alarm((a >= q(50, 'L')) | (b_ <= q(10, 'L'))),
        assertion((a <= b_ + q(100, 'L')) & (b_ <= a + q(70, 'L'))),
    )
    b.setup(start(named('tank').tick))
    return b.finish()


def draining(rate, n=20):
    """The tank that an occurrence drains at `rate` (L/h) from 2 h to 12 h, with `n` ticks."""
    b = Builder(UNITS)
    b.entity(
        'tank',
        value('water', 'L', 50, lower=0),
        value('ticks', '', 0),
        value('alarms', '', 0),
        event('drain', flow('out', this.water, SINK, request=q(rate, 'L/h')), after(q(10, 'h'))),
        event('open', after(q(2, 'h'), start(this.drain))),
        ticks(*range(1, n + 1)),
        alarm(this.water <= q(20, 'L')),
    )
    b.setup(start(named('tank').tick), start(named('tank').open))
    return b.finish()


def band(n=8):
    """A tank `a` drains at 1e-9 L/h from 2 L + 6e-9 L, so its difference to 2 L enters the comparison
    band of 2 L (2e-9 L) at 4 h and its line reaches 2 L at 6 h, and a tank `b` fills from 0 L at
    1 L/h. A trigger watches `a.water <= 2 L and b.water <= -1 L`, which stays false. Ticks come at
    0.5 h to `n` - 0.5 h, so no tick is at 6 h."""
    b = Builder(UNITS)
    b.entity(
        'a', value('water', 'L', 2 + 6e-9, lower=0), flow('drain', this.water, SINK, request=q(1e-9, 'L/h'))
    )
    b.entity('b', value('water', 'L', 0, lower=0), flow('fill', SOURCE, this.water, request=q(1, 'L/h')))
    b.entity(
        'tank',
        value('ticks', '', 0),
        value('alarms', '', 0),
        ticks(*(k + 0.5 for k in range(n))),
        alarm((named('a').water <= q(2, 'L')) & (named('b').water <= q(-1, 'L'))),
    )
    b.setup(start(named('tank').tick))
    return b.finish()


def near(n):
    """A tank on the sparse integrator fills at 2 L/h from 0 L, and a trigger watches `water >=
    0.999999995 L + t * 1 L/h`, which holds from 0.999999995 h; `n` ticks come at 0.1 h to `n`/10 h.
    The request reads the tank, times zero, so a solver steps the tank and its level is a curve.
    The search over the window to the horizon (1.1 h) places the crossing on the dense output two
    roundings before the search over the window to the next moment (the clock at 1 h) does. Either
    places it where the difference reads -2.2e-16 L, within its band: the moment there reads the
    condition within its band, and the root of the difference a rounding or two later is no new
    contact, as its difference leaves its band past it (`Triggers._banded`,
    `tests/engine/test_moments_apart.py`)."""
    b = Builder(UNITS)
    b.entity(
        'tank',
        value('water', 'L', 0, scale=q(1, 'L')),
        value('ticks', '', 0),
        value('alarms', '', 0),
        flow(
            'fill',
            SOURCE,
            this.water,
            request=formula(q(2, 'L/h') + 0 * this.water / q(1, 'h')),
            capacity=q(2, 'L/h'),
        ),
        ticks(*(k / 10 for k in range(1, n + 1))),
        event('clock', after(q(1, 'h'))),
        alarm(this.water >= q(0.999999995, 'L') + t * q(1, 'L/h')),
    )
    b.setup(start(named('tank').tick), start(named('tank').clock))
    return b.finish()


CONFIGURATION = Configuration(Request(80))
# Each program, by name: (the program for a count of ticks, its configuration, the root of its first
# contact).
PROGRAMS = {
    'tank': (tank, CONFIGURATION, CONTACT),
    'curve': (curve, Configuration(Request(10), method=SPARSE), 9.0),
    'pair': (pair, CONFIGURATION, CONTACT),
    'counted': (counted, CONFIGURATION, None),
    'draining': (lambda n: draining(4, n), Configuration(Request(25)), 9.5),
    'band': (band, Configuration(Request(10)), None),
    'near': (near, Configuration(Request(1.1), method=SPARSE), 0.999999995),
}


def as_before(patch):
    """The run as it was before A1: each prediction made at each moment, in the window to the next
    moment that the run knows (`Triggers._window`), and none kept."""
    patch.setattr(Triggers, '_kept_forecast', lambda self, key, node: None)
    patch.setattr(
        Triggers, '_predicted', lambda self, node, strict=True: self._next(node, strict, clipped=True)
    )


def searched(program, configuration, before):
    """Each search of the next contact of a condition before the time `before` (`Triggers._next`: the
    search that the run keeps and the search of a moment), by the text of the condition; the moments
    before it (`Run.ahead` after a moment); the steps of each instance of the sparse integrator that
    the predictions read, as (start, end), and the times at which the run predicts (after a moment,
    and after an event that settles in its instance); and the record."""
    found, moments, steps, refreshes = Counter(), [], set(), []
    search, ahead = Triggers._next, RunOf.ahead

    def counting(self, node, *args, **kwargs):
        if self.run.now < before:
            found[nodes.text(node)] += 1
        return search(self, node, *args, **kwargs)

    def seeing(self, changed=None):
        ahead(self, changed)
        if self.now < before:
            refreshes.append(self.now)
            if changed is None:
                moments.append(self.now)
            for connected, instance in self.ways.sets.values():
                if connected.method == SPARSE and instance.pending is not None:
                    steps.add((float(instance.pending.start), float(instance.pending.end)))

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Triggers, '_next', counting)
        patch.setattr(RunOf, 'ahead', seeing)
        record = run(program, configuration)
    return found, moments, (steps, refreshes), record


def fires(record):
    return [(entry.part, entry.t) for entry in record.trace if entry.kind == 'fire']


@pytest.mark.parametrize('n', [5, 20])
def test_the_contact_of_an_unchanged_condition_is_searched_twice_whatever_the_number_of_moments(n):
    """Once at the start, which the run keeps, and once at the last tick, after which the next moment
    that the run knows is the horizon, after the contact: the search of that moment. The contact is
    where the line enters its band (`entered`)."""
    found, moments, _, record = searched(tank(n), CONFIGURATION, entered(0.7)[0])
    assert record.failure is None
    assert fired_at(record, 0.7)
    assert len(moments) == n + 1 and found[WATCHED] == 2


def test_a_condition_on_a_curve_is_searched_once_for_each_step_of_its_way():
    counts = []
    for n in (3, 12, 30):
        found, moments, (steps, _), record = searched(curve(n), *PROGRAMS['curve'][1:])
        assert record.failure is None
        assert fires(record) == [('tank.alarm.when[0]', pytest.approx(9.0, rel=1e-9))]
        assert len(moments) == n + 1
        # One search for each step of the integrator that the predictions read: the end of a step is
        # an event of the way, after which the run predicts again, and a tick is none. The prediction
        # made at the start of the step that holds the contact (9 h), after the last tick, searched in
        # the window to the next moment that the run knows: it is the search of that moment.
        assert found["tank.water <= q(1, 'L')"] == len(steps)
        counts.append((len(steps), len(moments)))
    assert counts[-1][0] < counts[-1][1]  # 30 ticks: fewer steps than moments


def test_each_comparison_of_a_condition_and_of_an_assertion_holds_whatever_the_number_of_moments():
    counts = []
    for n in (5, 20):
        found, moments, _, record = searched(pair(n), CONFIGURATION, entered(0.7)[0])
        assert record.failure is None
        assert fired_at(record, 0.7)
        assert len(moments) == n + 1
        counts.append(found)
    assert counts[0] == counts[1] and len(counts[0]) == 2  # the trigger and the assertion
    # The trigger at the start and at the last tick (the search of that moment), the assertion, which
    # holds to the horizon, at the start.
    assert counts[0]["a.water >= q(50, 'L') or b.water <= q(10, 'L')"] == 2
    assert counts[0]["a.water <= b.water + q(100, 'L') and b.water <= a.water + q(70, 'L')"] == 1
    # Each comparison of the assertion reads two moving sides: the search chose the sides of its band
    # for each one, and the run keeps each choice.
    made = Run(Plan.of(pair(5), CONFIGURATION), stages('tank.tick', 1))
    assert isinstance(made.run(), Checkpoint)
    (asserted,) = [forecast for key, forecast in made.triggers.forecasts.items() if key[0] == 'assert']
    assert len(asserted.atoms) == 2 and all(atom.choice is not None for atom in asserted.atoms)


@pytest.mark.parametrize('n', [5, 20])
def test_a_condition_that_reads_what_a_moment_writes_is_searched_again_at_that_moment(n):
    found, moments, _, record = searched(counted(n), CONFIGURATION, entered(0.7, n)[0])
    assert record.failure is None
    assert fired_at(record, 0.7, n)
    assert len(moments) == n + 1
    # At the start and at each tick. After the last tick the next moment that the run knows is the
    # horizon, and the prediction made there in the window to it is the search of that moment.
    assert found["tank.water + tank.ticks * q(1, 'L') >= q(50, 'L')"] == n + 1


def test_a_start_and_a_finish_of_an_occurrence_make_the_prediction_again():
    watched = "tank.water <= q(20, 'L')"
    found, moments, _, record = searched(draining(4), Configuration(Request(25)), 9.5)
    assert record.failure is None
    assert fires(record) == [('tank.alarm.when[0]', pytest.approx(9.5, rel=1e-12))]
    # At the start of the run, where the flow joins, and at the tick of 9 h (the search of that moment).
    assert found[watched] == 3 < len(moments)
    found, moments, _, record = searched(draining(2), Configuration(Request(25)), 25)
    assert record.failure is None and fires(record) == []
    # Where the flow joins, and where it leaves: the tank holds 30 L from 12 h.
    assert found[watched] == 3 < len(moments)


def test_a_line_that_enters_its_band_between_two_moments_is_predicted_again_there(monkeypatch):
    """The prediction of `band` from 0 h finds the root of the line of `a` at 6 h, and before it, at
    4 h, where its difference enters its band at the edge at which the answer of `<=` changes: that
    entry is its contact (`Triggers._entry`). The entry comes before the tick of 4.5 h, so the tick of
    3.5 h makes the prediction again in its window (the search of that moment,
    `Triggers._of_the_moment`), and the run has a moment at the entry. That moment reads the
    comparison within its band, so the prediction made there finds no new contact until the
    difference leaves its band, at 8 h, below it, where the answer of `<=` does not change
    (`Triggers._banded`): no moment at 6 h. The run keeps that prediction to the last tick, at 7.5 h,
    as the difference stays within its band: the run is the run that makes each prediction at each
    moment, bit for bit.

    The level of `a` is a float near 2 L, which moves 1e-9 L/h: a rounding of it (16 units of the
    float epsilon of 2 L) is 7e-6 h. The entry is where a - 2 L is `comparison_factor` times a (the
    larger side), at a = 2 L / (1 - factor)."""
    found, moments, _, kept = searched(band(), Configuration(Request(10)), 10)
    assert kept.failure is None and fires(kept) == []
    # At 0 h, at the tick of 3.5 h and at the entry, two: the prediction made there and the search of
    # that moment. The line is within a rounding of the edge of its band there, and moves away from it,
    # so a search from a time near the entry can read it past that edge (`Triggers._due`,
    # `_Atom.stretch`). The ticks after it are past that stretch.
    assert found["a.water <= q(2, 'L') and b.water <= q(-1, 'L')"] == 4
    factor = Fraction(CONFIGURATION.numerics.comparison_factor)
    rate = Fraction(1, 10**9)
    entry = (Fraction(2 + 6e-9) - 2 / (1 - factor)) / rate
    rounding = 16 * math.ulp(2.0) / rate
    assert moments[:5] + moments[6:] == [0, 0.5, 1.5, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5]
    assert entry - rounding <= moments[5] <= entry + rounding
    as_before(monkeypatch)
    assert value_bytes(run(band(), Configuration(Request(10)))) == value_bytes(kept)


@pytest.mark.parametrize('name', sorted(PROGRAMS))
def test_a_run_that_keeps_its_predictions_is_the_run_that_makes_each_again(name, monkeypatch):
    """Where a search places a crossing depends on its window, so each contact that the run acts on is
    placed by the search from the moment before it, in the window to the next moment, as the run
    that makes each prediction at each moment places it (`Triggers._of_the_moment`): the run is that
    run, bit for bit."""
    make, configuration, _ = PROGRAMS[name]
    kept = run(make(5), configuration)
    as_before(monkeypatch)
    assert value_bytes(run(make(5), configuration)) == value_bytes(kept)


@pytest.mark.parametrize('name', sorted(PROGRAMS))
def test_the_checked_run_makes_each_kept_prediction_again_and_gives_the_same_record(name, monkeypatch):
    make, configuration, _ = PROGRAMS[name]
    kept, _, _, straight = searched(make(5), configuration, 100)
    monkeypatch.setattr(failures, 'FAST_PATHS_CHECKED', True, raising=False)
    again, _, _, checked = searched(make(5), configuration, 100)
    assert straight.failure is None
    assert value_bytes(checked) == value_bytes(straight)
    # The checked run makes each kept prediction again: `counted` keeps none, as each tick writes what
    # its condition reads, and its reset is watched after the last tick.
    assert sum(again.values()) > sum(kept.values()) or (name == 'counted' and again == kept)


def test_the_checked_run_refuses_a_kept_prediction_that_differs_from_one_made_again(monkeypatch):
    """A prediction kept where what it read changed (as a missed change of a course or of a stamp
    would keep it) differs from the one made again, and the checked run stops there. In `counted`
    with ticks of 49 L, the tick at 1 h moves the contact to where 0.7 t + 49 L enters the band of
    50 L, 7.1e-8 h before 1 + 0.3/0.7 h and before the tick at 2 h: the stale prediction (at 50/0.7 h
    less the same) gives nothing before that tick, and the trigger fires at 2 h."""
    right = run(counted(5, q(49, 'L')), CONFIGURATION)
    assert fired_at(right, 0.7, 49)
    monkeypatch.setattr(Triggers, '_unchanged', lambda self, forecast: True)
    assert fires(run(counted(5, q(49, 'L')), CONFIGURATION)) == [('tank.alarm.when[0]', 2)]  # stale
    monkeypatch.setattr(failures, 'FAST_PATHS_CHECKED', True, raising=False)
    failure = run(counted(5, q(49, 'L')), CONFIGURATION).failure
    assert failure is not None and failure.detail('kind') == InternalFault.kind and failure.t == 1


@pytest.mark.parametrize('name', sorted(PROGRAMS))
def test_a_run_that_stops_at_each_moment_and_resumes_is_the_run_straight_through_bit_for_bit(name, tmp_path):
    make, configuration, _ = PROGRAMS[name]
    n = 5
    program = make(n)
    straight = run(program, configuration)
    made = Run(Plan.of(program, configuration), stages('tank.tick', n))
    found, stops = made.run(), []
    while isinstance(found, Checkpoint):
        stops.append(found)
        found = made.resume()
    assert len(stops) == n
    assert value_bytes(found) == value_bytes(straight)
    expected = [*stops[1:], found]
    for stop, then in zip(stops, expected, strict=True):
        again = resume(program, loads(dumps(stop)))
        if isinstance(then, Checkpoint):
            assert dumps(again) == dumps(then)
        else:
            assert value_bytes(again) == value_bytes(then)
    for then, fresh in zip(expected, in_a_fresh_process(program, stops, tmp_path), strict=True):
        if isinstance(then, Checkpoint):
            assert dumps(fresh) == dumps(then)
        else:
            assert value_bytes(fresh) == value_bytes(then)
    # The checkpoints hold the predictions that the run keeps.
    assert any(dict(decoded(stop.saved))['predictions'] for stop in stops)


@pytest.mark.parametrize('program', STAGED)
def test_a_way_that_decides_again_in_a_restore_keeps_its_course(program):
    """A checkpoint holds the course of each way and the course at which it last decided
    (`decision_course`), not what it decided. A stop after the cut of its arrival makes each way that
    has no step decide again in the restore, at its door (`Sparse.decide`): at the same course, so the
    predictions that the checkpoint holds hold in the restored run. The programs are those of the
    door (`tests/engine/test_decisions_at_one_door.py`), stopped at each stage."""
    made, configuration = DECIDING[program]()
    straight = run(made, configuration)
    decided = 0
    for stage in [entry.part for entry in straight.trace if entry.kind == 'commit']:
        stopped = Run(Plan.of(made, configuration), (Breakpoint(stage),))
        found = stopped.run()
        assert isinstance(found, Checkpoint)
        again = Run.restored(Plan.of(made, configuration), loads(dumps(found)))
        assert [way.course for way in again.ways.instances] == [way.course for way in stopped.ways.instances]
        decided += sum(way.decided for way in again.ways.instances if way.method == SPARSE)
    assert decided  # a way decided again in a restore


@pytest.mark.parametrize('n', [0, 5])
def test_a_contact_that_the_run_acts_on_is_the_one_that_the_run_that_makes_each_again_places(n, monkeypatch):
    """The run of `near` keeps the prediction of its trigger from a moment before the last tick (as no
    tick writes what it reads), in the window to the horizon. It fires at the contact that the run that
    makes each prediction at each moment places, two roundings after the place that the kept search
    gives, and has the moments of that run: one moment at the contact, as the moment there reads the
    condition within its band, and the root of the difference a rounding later is no new contact
    (`Triggers._banded`)."""
    make, configuration, contact = PROGRAMS['near']
    _, moments, _, record = searched(make(n), configuration, 2)
    as_before(monkeypatch)
    _, before, _, then = searched(make(n), configuration, 2)
    assert fires(record) == fires(then) == [('tank.alarm.when[0]', pytest.approx(contact, rel=0, abs=1e-12))]
    assert moments == before
    assert [time for time in moments if abs(time - contact) < 1e-12] == [fires(record)[0][1]]
