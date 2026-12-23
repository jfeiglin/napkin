"""A trigger's condition changes where the difference of its sides enters or leaves its band, on a
line and on a curve alike, and a trigger with no reset rearms where its answer changes back.

docs/language/numerics.md, "The band rule": a trigger's condition changes where the difference of its
sides enters or leaves its band, so `x >= 5 L` holds from `5 L` less the band; "Where a change is
placed": the engine places a change of a trigger's condition to the crossing tolerance, at the first
time read past the change. docs/language/events.md: a trigger with no reset can fire again after its
condition is false.

Before, a band entry had two rules. A curve (the sparse integrator, a moving solver) fired at its band
entry only where the end of a window (a stage) came between the entry and the root, else at its root; a
line (Lines, Declared) had no band entry: it fired at its root, or at a stage that read it
within its band. A trigger with no reset rearmed at a moment where its condition was false 1e-6 h later
(`numerics.JUST_AFTER`). Where the band ends sooner, it rearmed though its answer did not change, and a
stage later in the band fired it again.

The programs: a stock with the scale 1 L, so that its band near 1 L is 1e-9 L, moves at `rate` L/h. A
second stock `other` drains from 5 L at 0.5 L/h, far from 1 L, for the conditions with `and` and
`or`.

- `passing`: the stock reaches 1 L at 1 h, rising or falling. `alone`: no other moment near 1 h.
  `staged`: the stages of two clocks read it half a band from 1 L, one on each side.
- `there_and_back`: the stock reaches 1 L at 1 h, rising or falling, a stage at 2 h puts it back
  where it was at 0 h, and it reaches 1 L again at 3 h; the stages of clocks read it half a band from
  1 L on each side, on each pass.

At 1 L/h the band of the stock lasts 2e-9 h, less than the crossing tolerance (1e-8 h). At 0.02 and
0.005 L/h it lasts 1e-7 and 4e-7 h, less than 1e-6 h, and at 0.0002 L/h 1e-5 h, more.

The entry of a line whose root is exact into its band is the float of its entry in exact arithmetic
(`Triggers._line_entry`). Exact ratios of integers give it, from what the root read of the sides
(`triggers._band_entry`, `triggers._ratios`). Before, exact fractions gave the time at which the
distance meets each of the five lines of the band, at each entry, and the sides were found again in
exact arithmetic after the root had found them (`_exact_root`). The checked run finds the entry in
fractions too, and stops where the two differ.
"""

from __future__ import annotations

import math
import random
from collections import Counter
from dataclasses import replace
from fractions import Fraction

import pytest

from napkin.core.units import rational
from napkin.engine import failures, run
from napkin.engine.failures import InternalFault
from napkin.engine.timeline import triggers
from napkin.engine.timeline.triggers import Triggers
from napkin.program.canonical import value_bytes
from tests.engine.test_contact_group_distance import METHODS, mixed_model
from tests.engine.test_kept_predictions import as_before
from tests.engine.test_moments_apart import decimal, fires, moments

# The band of the stock near 1 L (1e-9 of its scale, 1 L), and its rates, in L/h.
BAND = Fraction(1, 10**9)
RATES = (Fraction(1), Fraction(1, 50), Fraction(1, 200), Fraction(1, 5000))
# A condition -> (its text; its answer above the band of the stock, in it, below it), by the band rule
# (docs/language/numerics.md, "The comparison band"): `>=` holds from 1 L less the band, `<=` up to
# 1 L and the band, `==` within the band. `other` holds from 5 L to 4 L, far from 1 L.
CONDITIONS = {
    '>=': ('this.stock >= 1 L', (True, True, False)),
    '<=': ('this.stock <= 1 L', (False, True, True)),
    '==': ('this.stock == 1 L', (False, True, False)),
    'not <': ('not (this.stock < 1 L)', (True, True, False)),
    'not >': ('not (this.stock > 1 L)', (False, True, True)),
    'not !=': ('not (this.stock != 1 L)', (False, True, False)),
    '>= and': ('this.stock >= 1 L and this.other >= 1 L', (True, True, False)),
    '<= or': ('this.stock <= 1 L or this.other <= 1 L', (False, True, True)),
    '== or': ('this.other <= 1 L or this.stock == 1 L', (False, True, False)),
}


def program(condition, rising, rate, passes, staged):
    """A stock that reaches 1 L at each hour of `passes` at `rate` L/h, rising or falling; a trigger
    with `condition` starts an event. One hour before each pass after the first, a stage puts the
    stock back where it was one hour before the first. `staged`: a clock reads the stock half a band
    from 1 L on each side of each pass."""
    start = 1 - rate if rising else 1 + rate
    clocks = [at + side * BAND / (2 * rate) for at in passes for side in (-1, 1)] if staged else []
    text = f"""scenario "A stock passes through the band of its level"
    horizon {passes[-1] + 1} h
yard:
    stock: L = {decimal(start)} L scale 1 L
    other: L = 5 L scale 1 L
    flow fill: {'SOURCE -> this.stock' if rising else 'this.stock -> SINK'}
        request = {decimal(rate)} L/h
        capacity = {decimal(rate)} L/h
    flow spend: this.other -> SINK
        request = 0.5 L/h
    watch = event():
        when {condition}:
            this.watch.start()
        after 0 h
"""
    for k, at in enumerate(clocks):
        text += f"""    clock{k} = event():
        after {decimal(at)} h
"""
    for k, at in enumerate(passes[1:]):
        text += f"""    back{k} = event():
        after {at - 1} h:
            this.stock = {decimal(start)} L
"""
    for k in range(len(clocks)):
        text += f'yard.clock{k}.start()\n'
    for k in range(len(passes) - 1):
        text += f'yard.back{k}.start()\n'
    return text


def passing(condition, rising, rate, staged):
    return program(condition, rising, rate, (1,), staged)


def there_and_back(condition, rising, rate):
    return program(condition, rising, rate, (1, 3), True)


def changes(answers, rising, passes, rate):
    """What the band rule gives a trigger with no reset whose condition has `answers` (above the band,
    in it, below it) on the stock of `program`: (the times at which it fires, the times at which it
    rearms), each the time of the change, at which it is due to the crossing tolerance."""
    above, inside, below = answers
    before, after = (below, above) if rising else (above, below)
    width = BAND / rate
    regions = []
    for k, at in enumerate(passes):
        regions += [(Fraction(at - 1 if k else 0), before), (at - width, inside), (at + width, after)]
    fired, rearmed, armed, was = [], [], True, False
    for at, answer in regions:
        if answer and not was and armed:
            fired.append(at)
            armed = False
        elif was and not answer and not armed:
            rearmed.append(at)
            armed = True
        was = answer
    return fired, rearmed


def placed(found, expected, crossing, rate):
    """Whether each time found is the time expected to the crossing tolerance after it (and to the
    rounding of a level of the stock, 16 units of the float epsilon of 1 L, before it): a change is
    placed at the first time read past it."""
    rounding = 16 * 2.0**-52 / float(rate)
    return len(found) == len(expected) and all(
        float(at) - rounding <= time <= float(at) + crossing for time, at in zip(found, expected, strict=True)
    )


def made(text, method):
    compiled = mixed_model(text, method)
    return compiled.program, compiled.configuration


def rearms(program, configuration):
    """The record of a run, its moments (`moments`), and each rearm of its trigger: (time, whether its
    condition holds there, as the rounds read it)."""
    found, plain = [], Triggers._read_round

    def reading(self, t):
        before = [state.armed for state in self.states]
        read = plain(self, t)
        found.extend(
            (t, self.holds(state.plan.test))
            for state, armed in zip(self.states, before, strict=True)
            if state.armed and not armed
        )
        return read

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Triggers, '_read_round', reading)
        record, times = moments(program, configuration)
    return record, times, found


@pytest.mark.parametrize('method', METHODS)
@pytest.mark.parametrize('staged', [False, True], ids=['alone', 'staged'])
@pytest.mark.parametrize('rate', RATES, ids=str)
@pytest.mark.parametrize('rising', [True, False], ids=['rise', 'fall'])
@pytest.mark.parametrize('name', list(CONDITIONS))
def test_a_trigger_fires_where_its_difference_enters_its_band(name, rising, rate, staged, method):
    """It fires at 0 h where its condition holds there, and where the difference enters its band at
    an edge at which its answer changes, to the crossing tolerance; nowhere else. Where the root is in
    the crossing tolerance after the entry, as at 1 L/h, the root is that place."""
    condition, answers = CONDITIONS[name]
    program, configuration = made(passing(condition, rising, rate, staged), method)
    record, _ = moments(program, configuration)
    assert record.failure is None
    expected, _ = changes(answers, rising, (1,), rate)
    assert placed(fires(record), expected, configuration.numerics.crossing, rate), fires(record)


@pytest.mark.parametrize('staged', [False, True], ids=['alone', 'staged'])
@pytest.mark.parametrize('rate', RATES, ids=str)
@pytest.mark.parametrize('rising', [True, False], ids=['rise', 'fall'])
@pytest.mark.parametrize('name', list(CONDITIONS))
def test_a_line_and_a_curve_with_the_same_values_have_the_same_moments_and_fires(name, rising, rate, staged):
    """Each method has the fires of the first (Lines), and its moments from the band entry to the band
    exit, to the crossing tolerance."""
    condition, _ = CONDITIONS[name]
    found = {}
    for method in METHODS:
        program, configuration = made(passing(condition, rising, rate, staged), method)
        crossing = configuration.numerics.crossing
        record, times = moments(program, configuration)
        assert record.failure is None
        span = float(BAND / rate) + 2 * crossing
        found[method] = fires(record), [time for time, _ in times if abs(time - 1) <= span]
    first, *others = METHODS
    for method in others:
        for one, other in zip(found[first], found[method], strict=True):
            assert len(one) == len(other) and all(abs(a - b) <= crossing for a, b in zip(one, other)), (
                method,
                found[first],
                found[method],
            )


@pytest.mark.parametrize('method', METHODS)
@pytest.mark.parametrize('rate', RATES, ids=str)
@pytest.mark.parametrize('rising', [True, False], ids=['rise', 'fall'])
@pytest.mark.parametrize('name', list(CONDITIONS))
def test_a_trigger_rearms_where_its_answer_changes_back_and_nowhere_else(name, rising, rate, method):
    """On `there_and_back` with its stages: the trigger fires where its answer changes to true, rearms
    where it changes back to false, each to the crossing tolerance, and reads its condition false
    where it rearms. No trigger fires twice with no change of its answer between the fires."""
    condition, answers = CONDITIONS[name]
    program, configuration = made(there_and_back(condition, rising, rate), method)
    record, _, found = rearms(program, configuration)
    assert record.failure is None
    crossing = configuration.numerics.crossing
    expected_fires, expected_rearms = changes(answers, rising, (1, 3), rate)
    assert placed(fires(record), expected_fires, crossing, rate), fires(record)
    assert placed([time for time, _ in found], expected_rearms, crossing, rate), found
    assert not any(holds for _, holds in found), found


@pytest.mark.parametrize('method', METHODS)
@pytest.mark.parametrize('rate', (RATES[0], RATES[1], RATES[-1]), ids=str)
@pytest.mark.parametrize('rising', [True, False], ids=['rise', 'fall'])
@pytest.mark.parametrize('name', list(CONDITIONS))
def test_a_run_through_band_entries_is_the_run_that_makes_each_prediction_again(
    name, rising, rate, method, monkeypatch
):
    """Bit for bit: the run that keeps its predictions, the run that makes each prediction at each
    moment, and the checked run (`failures.FAST_PATHS_CHECKED`)."""
    text = there_and_back(CONDITIONS[name][0], rising, rate)
    kept = run(*made(text, method))
    assert kept.failure is None
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(failures, 'FAST_PATHS_CHECKED', True, raising=False)
        assert value_bytes(run(*made(text, method))) == value_bytes(kept)
    as_before(monkeypatch)
    assert value_bytes(run(*made(text, method))) == value_bytes(kept)


def exact_entry(sides, sign, factor, floor, after, until):
    """The entry of a line into its band in exact arithmetic, from all five lines of its band, as the
    checked run finds it (`Triggers._entry_lines`): the floor, and the factor times each side and its
    negative, each as (its value at 0 h, its rate)."""
    (a0, a1), (b0, b1) = triggers._exact_sides(sides)
    times = [time for time in met(0, (a0, a1), (b0, b1), sign, factor, floor) if time is not None]
    return min(max(float(min(times)), after), until) if times else None


def met(at, left, right, sign, factor, floor):
    """The time at which the distance of the difference of two sides to zero (the difference times
    `sign`) meets each line of their band, in the order of `Triggers._entry_lines`, in exact arithmetic:
    `at` plus the time from there; None for a line that the distance does not come to."""
    (l0, l1), (r0, r1) = left, right
    exact = Fraction(str(factor))
    lines = [(exact * Fraction(str(floor)), 0)]
    lines += [(scale * value, scale * rate) for value, rate in (left, right) for scale in (exact, -exact)]
    d0, d1 = sign * (l0 - r0), sign * (l1 - r1)
    return [at + (p0 - d0) / (d1 - p1) if d1 < p1 else None for p0, p1 in lines]


def entries(seed, count):
    """`count` entries of a line into its band, from a seed. The sides meet at a time after now: of the
    time, each side now and an hour later, in exact arithmetic; of a store on its line against what
    holds, in floats. Sizes from 1e-40 to 1e40 and zero, the comparison factor of a run or none, a
    floor, a distance that comes to its band or goes away from it, and windows that start now or
    nearer the root and end before, near or after it."""
    draw = random.Random(seed)
    found = []
    for _ in range(count):
        size = 10.0 ** draw.choice((-40, -9, 0, 0, 0, 3, 40))

        def number(size=size):
            return draw.choice((0.0, draw.uniform(-size, size), draw.uniform(-size, size)))

        now = draw.choice((0.0, draw.uniform(0, 100), draw.uniform(0, 1e6)))
        root = max(now + draw.uniform(1e-12, 1) * draw.choice((1e-9, 1, 1e3)), math.nextafter(now, math.inf))
        left_rate, right_rate = draw.choice((1.0, number())), draw.choice((0.0, number()))
        if draw.random() < 0.5:
            begin = rational(now)
            left_rate, right_rate, left = rational(left_rate), rational(right_rate), rational(number())
            right = left + (left_rate - right_rate) * (rational(root) - begin)
            sides = ('time', begin, [left, right, left + left_rate, right + right_rate])
            start = float(left - right)
        else:
            value, held = number(), number()
            slope = (held - value) / (root - now) if draw.random() < 0.8 else left_rate
            sides = ('store', draw.random() < 0.5, (value, slope, now), held)
            start = (value - held) if sides[1] else (held - value)
        sign = (1 if start > 0 else -1) * draw.choice((1, 1, 1, -1))
        origin = draw.choice((now, now + (root - now) * draw.random()))
        until = draw.choice((math.inf, root, root * (1 + draw.uniform(-1e-6, 1e-6)), origin + 1e-9))
        until = max(until, math.nextafter(origin, math.inf))
        factor = draw.choice((1e-9, 1e-9, 1e-6, 0.0))
        floor = draw.choice((1.0, 0.0, 1e-3, abs(number())))
        found.append((sides, sign, factor, floor, math.nextafter(origin, math.inf), until))
    return found


def test_ratios_of_integers_give_the_entry_of_a_line_into_its_band_as_fractions_do():
    """The entry of a line whose root is exact into its band (`Triggers._line_entry`) in exact ratios
    of integers (`triggers._band_entry`): of 4000 entries, of the time and of a store on its line, each
    is the entry in exact fractions from all five lines of the band, and the distance comes to no line
    of the band in some of them."""
    found = Counter()
    for entry in entries(12, 4000):
        exact = exact_entry(*entry)
        assert triggers._band_entry(*entry) == exact
        found[exact is None] += 1
    assert found[True] and found[False]


@pytest.mark.parametrize('method', ('lines', 'sparse', 'declared'))
def test_the_checked_run_stops_where_the_entry_in_ratios_is_not_the_entry_in_fractions(method, monkeypatch):
    """An entry in ratios of integers one float later than the entry in fractions, as a fault in the
    arithmetic of the ratios would give, is a fault of the engine: the checked run stops there. The
    stock on a line of these methods enters the band of 1 L at 0.0002 L/h from a root that is exact."""
    text = passing(CONDITIONS['>='][0], True, RATES[-1], False)
    plain = triggers._band_entry

    def later(*arguments):
        at = plain(*arguments)
        return None if at is None else math.nextafter(at, math.inf)

    monkeypatch.setattr(triggers, '_band_entry', later)
    monkeypatch.setattr(failures, 'FAST_PATHS_CHECKED', False, raising=False)
    # The model of Lines on Sparse too, whose stock is then on a line (`mixed_model` gives it a curve).
    program, configuration = made(text, 'lines' if method == 'sparse' else method)
    configuration = replace(configuration, method=method)
    assert run(program, configuration).failure is None
    monkeypatch.setattr(failures, 'FAST_PATHS_CHECKED', True, raising=False)
    failure = run(program, configuration).failure
    assert failure is not None and failure.detail('kind') == InternalFault.kind
