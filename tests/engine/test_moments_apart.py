"""A comparison that the rounds of a moment read within its band gives no new contact until its
difference leaves its band.

The window of a moment holds the times to the crossing tolerance (`Numerics.crossing`) on each side
of it, both ends included, and the run tells apart from the moment only the times past it, from the
first float time past its end (`Clock.reach`, `Clock.apart`; docs/python-api.md, "The time between two
moments"). A contact in that window joins the moment where the difference of its comparison is within
its band there (docs/language/numerics.md, "Contacts and placement"). A search places the physical crossing of a comparison on a curve where its
difference is within the band of its operands (`locate.first_change`), which can be a rounding before
the root of the difference as the run reads it, and a stage near a crossing reads the difference
within its band too. The moment reads the condition within its band and acts on it: a trigger fires.
Before, the prediction made at the end of that moment found the root of the difference after it, a
rounding or a band later, and the run made a moment there at which nothing was due and the answer of
the comparison did not change; a line in the same position made none, and gave no moment either where
its difference left its band at an edge at which its answer changes. Now a line and a curve have one
rule (`Triggers._banded`): no contact until the difference leaves its band, and where its answer
changes there, the exit is its contact; else the next contact is searched from there.

Two moments within the crossing tolerance of each other are made by a documented rule only: a contact
that cannot join a later moment that the run knows (a stage, a timer, a key time or the horizon) is a
moment of its own before it, and the known moment stays (`Run._group`, `Clock.separate`); a contact
that a moment did not read within its band keeps its true time after it, where its trigger fires
(docs/language/numerics.md, "Contacts and placement").

The programs:

- `near` (tests/engine/test_kept_predictions.py): a tank on the sparse integrator fills at 2 L/h from
  0 L, a trigger watches `water >= 0.999999995 L + t * 1 L/h`, which holds from 0.999999995 h, `n`
  ticks come at 0.1 h to n/10 h, and a clock at 1 h. The search from the moment before places the
  crossing at 0.9999999950000018 h, where the difference reads -2.2e-16 L, within its band; with two
  ticks or more the prediction of the fire found the root of the difference at 0.999999995000002 h.
- `filling`: the tank of `near` with the threshold `level + t * 1 L/h`, on each method of the timeline
  that runs it, with no clock.
- the cases of `NEARBY` (tests/engine/test_contact_group_distance.py): a stock crosses a threshold that
  reads the time or a second stock near the stage of a clock at 1 h, on each method. Before, on the
  sparse integrator and on a moving solver, the stage at 1 h fired the trigger of a stock whose
  difference was within its band there, and the prediction made at its end found the root of the
  difference 5e-9 h later and made a moment there; and a moving solver placed the crossing of
  `clock-early` at 0.9999999950000009 h and made a moment at the root found again at
  0.9999999950000018 h. With the second stock, the band of the comparison is about 1e-6 L on a
  difference that moves at 1 L/h: the trigger fires where the difference enters its band, about
  1e-6 h before its root and before the window of the stage (W18, `nearby_fire`).
- the programs of the engine tests that `tests/engine/test_decisions_at_one_door.py` gathers (the
  checkpoint tests, the reads that only read and the decisions at one door), those of
  `tests/engine/test_kept_predictions.py`, a guard on the rate of a meter that reads a stock
  (`measured_rate`, tests/engine/test_contact_group_distance.py) and two targets of a stock that
  meet at 1 h (`TIE`, tests/engine/test_threshold_transfer_placement.py). Before, the stage at 1 h of
  the meter fired the guard on the rate alone, 2 L/h, within its band of 2.0000000001 L/h, and a
  moment came at its root 5e-11 h later; and the tie fired both targets at 0.9999999999 h and a
  moment came at the root of the lower one 1e-10 h later, on the sparse integrator and on a moving
  solver.
- `banded_stage`: a stock moves at 0.02, 0.005 or 0.001 L/h toward or away from 1 L, and the stage of
  a clock at 1 h reads it half a band (5e-10 L) from 1 L, on the side from which it comes, with
  each comparison that the language has on a moving value, on each method. Before, on the sparse
  integrator and on a moving solver, the prediction at the end of the stage found the root of the
  difference 2.5e-8 h to 5e-7 h later and made a moment there, at which a trigger whose rearm the
  stage read just after it fired again; on the other methods the stage made no moment after it, and
  none either where the difference left its band at an edge at which its answer changes.
- `two_comparisons`: a trigger watches `x >= 1 L or y >= 1 L`; x falls slowly through 1 L at 1 h and
  leaves its band 2e-6 h later, past the window of the moment at 1 h; y reaches 1 L at 2 h. Before, on the methods whose stores move on lines, no moment came where x left
  its band, so the trigger did not rearm and did not fire at 2 h.
- `edge`: a stock falls at 1 L/h and the stage of a clock at 1 h reads it half a band above 1 L, where
  a trigger watches `stock >= 1 L`; its difference leaves its band 1.5e-9 h later, in the window of
  the moment. A second event has a stage at 1.00000001 h, the end of that window. Before, that stage
  was due at 1 h (`Clock.due`), and on the sparse integrator and on a moving solver the search read
  the exit at the first time that the run told apart from 1 h, which was the same time: one run
  treated one time as in the window of the moment and apart from it.
"""

from __future__ import annotations

import math
from dataclasses import replace
from fractions import Fraction
from itertools import pairwise

import pytest

from napkin.engine import run
from napkin.engine.timeline.plan import LINES, SPARSE, Plan
from napkin.engine.timeline.run import Run
from napkin.engine.timeline.triggers import Triggers
from napkin.program.build import SOURCE, Builder, flow, formula, named, q, start, t, this, value
from napkin.program.canonical import value_bytes
from napkin.program.config import Configuration, Request
from tests.engine.test_checkpoints import UNITS, alarm, ticks
from tests.engine.test_contact_group_distance import (
    METHODS,
    NEARBY,
    measured_rate,
    mixed_model,
    nearby_fire,
    nearby_stage,
)
from tests.engine.test_decisions_at_one_door import CASES as DECIDING
from tests.engine.test_kept_predictions import PROGRAMS as KEPT
from tests.engine.test_threshold_transfer_placement import TIE, use_method

NEAR, CONFIGURATION, _ = KEPT['near']
FIRE = 0.9999999950000018  # the fire of `near`: where the search from the moment before places it
CLOCK = 1.0  # the stage of the clock of `near`
# The thresholds of `filling`, in L: each holds from its own number of hours.
LEVELS = (0.123456789, 0.3, 0.55555555555, 0.7, 0.9, 0.999999991)


def filling(n, level, method):
    """A tank fills at 2 L/h from 0 L; a trigger watches `water >= level + t * 1 L/h`, which holds from
    `level` hours; `n` ticks come at 0.1 h to n/10 h. On Sparse the request reads the tank, times zero,
    so its level is a curve."""
    ask = q(2, 'L/h')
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
            request=formula(ask + 0 * this.water / q(1, 'h')) if method == SPARSE else ask,
            capacity=ask,
        ),
        ticks(*(k / 10 for k in range(1, n + 1))),
        alarm(this.water >= q(level, 'L') + t * q(1, 'L/h')),
    )
    b.setup(start(named('tank').tick))
    return b.finish()


def moments(program, configuration):
    """The record of a run and its moments: (time, the moment that the run proposed first where it made
    a contact that cannot join it a moment of its own before it (`Run._group`), else None), from the
    start of the run."""
    found, proposed = [(0.0, None)], []
    group, plain = Run._group, Run.next_moment

    def grouping(self, moment, independent):
        made = group(self, moment, independent)
        proposed.append(made[-1] if made[0] < made[-1] else None)
        return made

    def next_moment(self):
        proposed.clear()
        arrival = plain(self)
        found.append((arrival.at, proposed[-1] if arrival.arrives and proposed else None))
        return arrival

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Run, '_group', grouping)
        patch.setattr(Run, 'next_moment', next_moment)
        record = run(program, configuration)
    return record, found


def together(found, crossing, fired=()):
    """Each two moments within the crossing tolerance of each other (the later at most `crossing` after
    the earlier, `Clock.due`) that no documented rule makes: a contact that is a moment of its own before
    a moment that the run knows, which stays; a contact that the earlier moment did not read within its
    band, at which a trigger fires (`fired`)."""
    return [
        (earlier, later)
        for (earlier, separate), (later, _) in pairwise(found)
        if later <= earlier + crossing and later != separate and later not in fired
    ]


def fires(record):
    return [entry.t for entry in record.trace if entry.kind == 'fire']


@pytest.mark.parametrize('n', range(10))
def test_near_has_one_moment_at_its_fire_and_none_after_it_in_its_band(n, monkeypatch):
    record, found = moments(NEAR(n), CONFIGURATION)
    crossing = CONFIGURATION.numerics.crossing
    times = [time for time, _ in found]
    assert record.failure is None and fires(record) == [FIRE]
    # The fire, then the clock at 1 h: the fire is a contact that cannot join the stage of the clock, a
    # moment of its own before it (`Run._group`). No moment comes between them.
    assert [time for time in times if FIRE <= time <= FIRE + crossing] == [FIRE, CLOCK]
    assert dict(found)[FIRE] == CLOCK and together(found, crossing) == []
    # The run whose predictions take the root within the band for a new contact, as before, has a moment at
    # 0.999999995000002 h with two ticks or more. It is the only difference of the records: a moment is
    # a time at which the record checks its fits (`Manifest.check_times`).
    monkeypatch.setattr(Triggers, '_banded', lambda self, *args: False)
    again, before = moments(NEAR(n), CONFIGURATION)
    went = [time for time, _ in before if FIRE < time < CLOCK]
    assert went == ([] if n < 2 else [0.999999995000002])
    assert again.manifest.check_times == tuple(sorted((*record.manifest.check_times, *went)))
    checked = replace(record, manifest=replace(record.manifest, check_times=again.manifest.check_times))
    assert value_bytes(checked) == value_bytes(again)


@pytest.mark.parametrize('method', [SPARSE, LINES])
@pytest.mark.parametrize('level', LEVELS)
def test_a_trigger_that_fires_at_its_crossing_makes_one_moment_there(method, level):
    """With each number of ticks: one fire, at the crossing, and no two moments within the crossing
    tolerance of each other."""
    configuration = Configuration(Request(1.1), method=method)
    crossing = configuration.numerics.crossing
    for n in range(10):
        record, found = moments(filling(n, level, method), configuration)
        assert record.failure is None
        (fire,) = fires(record)
        assert fire == pytest.approx(level, rel=0, abs=crossing)
        assert together(found, crossing) == [], n


@pytest.mark.parametrize('method', METHODS)
@pytest.mark.parametrize('case', list(NEARBY))
@pytest.mark.parametrize('extra', [False, True], ids=['alone', 'extra'])
def test_a_contact_near_a_stage_is_a_moment_with_it_or_one_of_its_own_and_no_other(case, method, extra):
    """Where the trigger fires at the stage of the clock at 1 h, the window of the stage has one moment;
    where it fires in that window, the fire and the stage, and the fire is a moment of its own before
    the stage where it comes before it; where it fires at a band entry before that window (the two
    stocks, `nearby_fire`), the stage alone. `extra`: with a stage at 0.5 h too, from which the search
    of the crossing starts."""
    threshold, second_stock, reset, expected = NEARBY[case]
    made = mixed_model(nearby_stage(threshold, second_stock, reset, extra), method)
    crossing = made.configuration.numerics.crossing
    earliest, latest = nearby_fire(threshold, second_stock, expected, made.configuration.numerics)
    record, found = moments(made.program, made.configuration)
    assert record.failure is None
    (fire,) = fires(record)
    assert earliest - 3e-12 <= fire <= latest + 3e-12
    band = [time for time, _ in found if CLOCK - crossing <= time <= CLOCK + crossing]
    if fire == CLOCK:
        assert band == [CLOCK]
    elif CLOCK - crossing <= fire:
        assert band == sorted([fire, CLOCK])
        assert fire > CLOCK or dict(found)[fire] == CLOCK
    else:
        assert band == [CLOCK] and fire in dict(found)
    assert together(found, crossing, (fire,)) == []


def model(compiled):
    return compiled.program, compiled.configuration


PROGRAMS = {
    **DECIDING,
    **{
        f'kept_{name}': (lambda make=make, made=made: (make(5), made))
        for name, (make, made, _) in KEPT.items()
    },
    **{
        f'measured_{reads}_{method}': lambda read_stock=read_stock, method=method: model(
            mixed_model(measured_rate(read_stock), method)
        )
        for read_stock, reads in ((True, 'stock_and_rate'), (False, 'rate'))
        for method in ('sparse', 'declared', 'moving_declared')
    },
    **{f'tie_{method}': lambda method=method: model(use_method(TIE, method, 'ab')) for method in METHODS},
}


@pytest.mark.parametrize('name', sorted(PROGRAMS))
def test_no_two_moments_of_a_run_are_within_the_crossing_tolerance_but_by_a_documented_rule(name):
    program, configuration = PROGRAMS[name]()
    record, found = moments(program, configuration)
    assert together(found, configuration.numerics.crossing, fires(record)) == []


# The band of the stock of `banded_stage` (1e-9 L, its scale 1 L), and its rates, in L/h.
BAND = Fraction(1, 10**9)
RATES = (Fraction(1, 50), Fraction(1, 200), Fraction(1, 1000))
# A comparison of the language on a moving value -> (its condition; whether its answer changes where a
# rising difference leaves its band; where a falling one leaves it): `>=` holds from 1 L less the band,
# `<=` up to 1 L and the band, `==` within the band (docs/language/numerics.md, "The comparison band").
CLOSED = {
    '>=': ('this.stock >= 1 L', False, True),
    '<=': ('this.stock <= 1 L', True, False),
    '==': ('this.stock == 1 L', True, True),
    'not <': ('not (this.stock < 1 L)', False, True),
    'not >': ('not (this.stock > 1 L)', True, False),
}
# A strict comparison on a moving value has no first instant: the run stops (`strict_threshold`).
STRICT = {'>': 'this.stock > 1 L', '<': 'this.stock < 1 L', '!=': 'this.stock != 1 L'}


def decimal(x):
    """The decimal that writes a fraction whose denominator divides a power of ten."""
    places = 0
    while (x * 10**places).denominator != 1:
        places += 1
    text = str(abs((x * 10**places).numerator)).rjust(places + 1, '0')
    return ('-' if x < 0 else '') + (f'{text[:-places]}.{text[-places:]}' if places else text)


def banded_stage(condition, rising, rate):
    """A stock moves at `rate` L/h, rising or falling, and the stage of a clock at 1 h reads it half a
    band from 1 L, on the side from which it comes; a trigger with `condition` starts an event."""
    at_stage = 1 - BAND / 2 if rising else 1 + BAND / 2
    pipe = 'SOURCE -> this.stock' if rising else 'this.stock -> SINK'
    return f"""scenario "A slow stock near its level at a stage"
    horizon 2 h
yard:
    stock: L = {decimal(at_stage - rate if rising else at_stage + rate)} L scale 1 L
    flow fill: {pipe}
        request = {decimal(rate)} L/h
        capacity = {decimal(rate)} L/h
    watch = event():
        when {condition}:
            this.watch.start()
        after 0 h
    clock = event():
        after 1 h
yard.clock.start()
"""


@pytest.mark.parametrize('method', METHODS)
@pytest.mark.parametrize('rate', RATES, ids=str)
@pytest.mark.parametrize('rising', [True, False], ids=['rise', 'fall'])
@pytest.mark.parametrize('name', list(CLOSED))
def test_a_comparison_that_a_stage_reads_within_its_band_makes_a_moment_only_where_it_leaves_it_and_changes(
    name, rising, rate, method
):
    """The difference reaches zero half a band after the stage and leaves its band one band and a half
    after it. Up to that exit and a crossing tolerance more, the run has one moment, at the exit, where
    the answer of the comparison changes there, and else none; and no trigger fires after the stage."""
    condition, up, down = CLOSED[name]
    made = mixed_model(banded_stage(condition, rising, rate), method)
    crossing = made.configuration.numerics.crossing
    record, found = moments(made.program, made.configuration)
    assert record.failure is None
    leaves = CLOCK + float(Fraction(3, 2) * BAND / rate)
    after = [time for time, _ in found if CLOCK < time <= leaves + crossing]
    if up if rising else down:
        assert len(after) == 1 and abs(after[0] - leaves) <= crossing
    else:
        assert after == []
    assert [fire for fire in fires(record) if fire > CLOCK] == []
    assert together(found, crossing) == []


@pytest.mark.parametrize('method', METHODS)
@pytest.mark.parametrize('rising', [True, False], ids=['rise', 'fall'])
@pytest.mark.parametrize('name', list(STRICT))
def test_a_strict_comparison_that_a_stage_reads_within_its_band_stops_the_run(name, rising, method):
    made = mixed_model(banded_stage(STRICT[name], rising, RATES[0]), method)
    record = run(made.program, made.configuration)
    assert record.failure is not None and record.failure.detail('kind') == 'strict_threshold'


TWO_COMPARISONS = """scenario "Two comparisons of one condition"
    horizon 3 h
yard:
    x: L = 1.0005 L scale 1 L
    y: L = 0 L scale 1 L
    flow drain: this.x -> SINK
        request = 0.0005 L/h
        capacity = 0.0005 L/h
    flow fill: SOURCE -> this.y
        request = 0.5 L/h
        capacity = 0.5 L/h
    watch = event():
        when this.x >= 1 L or this.y >= 1 L:
            this.watch.start()
        after 0 h
"""


@pytest.mark.parametrize('method', METHODS)
def test_where_a_comparison_read_within_its_band_leaves_it_and_its_condition_changes_is_a_moment(method):
    """x reaches 1 L at 1 h, a moment that reads `x >= 1 L` within its band, and leaves its band 2e-6 h
    later: the condition is false from there to 2 h, where y reaches 1 L. So the trigger, which fired
    at the start, rearms at that exit and fires again at 2 h."""
    record, found = moments(*model(use_method(TWO_COMPARISONS, method, 'drain')))
    assert record.failure is None
    assert fires(record) == [0.0, pytest.approx(2.0, rel=0, abs=1e-9)]
    leaves = [time for time, _ in found if 1 < time < 2]
    assert len(leaves) == 1 and leaves[0] == pytest.approx(1 + 2e-6, rel=0, abs=1e-8)


EDGE = """scenario "A change and a stage at the end of the window of a moment"
    horizon 2 h
yard:
    stock: L = 2.0000000005 L scale 1 L
    seen: h = 0 h
    flow fill: this.stock -> SINK
        request = 1 L/h
        capacity = 1 L/h
    watch = event():
        when this.stock >= 1 L:
            this.watch.start()
        after 0 h
    clock = event():
        after 1 h
    late = event():
        after 1.00000001 h:
            this.seen = t
yard.clock.start()
yard.late.start()
"""


@pytest.mark.parametrize('time', (0.0, 0.3, 1.0, 1.00000001, 1234.5678))
def test_the_end_of_the_window_of_a_moment_is_in_it_and_the_first_time_told_apart_is_past_it(time):
    """One rule for the edge of the window of a moment, with one home (`Clock.reach`): the time
    tolerance after the moment is in its window, due at it and joined to it, and the first time that
    the run tells apart from the moment is the first float time past it."""
    clock = Run(Plan.of(*model(use_method(EDGE, 'sparse', 'fill')))).clock
    end = clock.reach(time)
    assert end == time + clock.crossing
    assert clock.within(end, time) and clock.due(end, time)
    assert clock.within(time - clock.crossing, time)
    assert clock.apart(time) == math.nextafter(end, math.inf)
    assert not clock.within(clock.apart(time), time) and not clock.due(clock.apart(time), time)


@pytest.mark.parametrize('method', METHODS)
def test_a_time_at_the_end_of_the_window_of_a_moment_is_due_there_and_a_change_in_it_is_read_past_it(method):
    """The stage at 1.00000001 h, the end of the window of the moment at 1 h, commits at 1 h. The exit
    of `stock >= 1 L` from its band, 1.5e-9 h after 1 h, changes its answer: it is read at the first
    time that the run tells apart from 1 h, past the stage, and is the one moment between 1 h and the
    horizon."""
    program, configuration = model(use_method(EDGE, method, 'fill'))
    record, found = moments(program, configuration)
    assert record.failure is None
    assert [entry.t for entry in record.trace if entry.kind == 'commit' and entry.t > 0] == [1.0, 1.0]
    end = 1.0 + configuration.numerics.crossing
    assert end == 1.00000001
    assert [time for time, _ in found if 1 < time < 2] == [math.nextafter(end, math.inf)]
