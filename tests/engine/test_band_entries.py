"""A trigger's condition changes where the difference of its sides enters or leaves its band, on a
line and on a curve alike, and a trigger with no reset rearms where its answer changes back.

docs/language/numerics.md, "The band rule": a trigger's condition changes where the difference of its
sides enters or leaves its band, so `x >= 5 L` holds from `5 L` less the band; "Where a change is
placed": the engine places a change of a trigger's condition to the crossing tolerance, at the first
time read past the change. docs/language/events.md: a trigger with no reset can fire again after its
condition is false.

Before, a band entry had two rules. A curve (the sparse integrator, a moving solver) fired at its band
entry only where the end of a window (a stage) came between the entry and the root, else at its root;
a line (Family, Lines, Component, Declared) had no band entry: it fired at its root, or at a stage that
read it within its band. A trigger with no reset rearmed at a moment where its condition was false
1e-6 h later (`numerics.JUST_AFTER`). Where the band ends sooner, it rearmed though its answer did not
change, and a stage later in the band fired it again.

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
"""

from __future__ import annotations

from fractions import Fraction

import pytest

from napkin.engine import failures, run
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
    """Each method has the fires of the first (Family), and its moments from the band entry to the band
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
