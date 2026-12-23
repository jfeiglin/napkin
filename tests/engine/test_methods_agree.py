"""Small random programs (`tests/engine/random_programs.py`), each on the engine's own choice of methods, on
each method that holds it and on the reference interpreter where that covers it: one answer.

`tests/engine/differential.py` compares two answers: the failure and its time, the decisions, and the values
at each quarter of an hour and off that grid. The comparison here adds five rules.

**A jump that is no decision** (a contact with a bound, a crossing of a switch) has a time that each method
finds within its own rounding. A grid time at such a jump is read just after it alone (`times_of`), and each
other grid time also just after it.

**At the stop** of two runs that stop, the values agree as well (`at_the_stop`): the record holds what the
stages of the last moment committed, and the rates of the last complete sharing (docs/engine/README.md,
"When a run stops").

**No setting below zero in a run that goes on** (`unseen`): the first breach of the sign of a setting stops
the run (docs/language/flows-and-solvers.md), so before the end of a record each setting that it holds is at
least zero, within its band. The reference interpreter does not cover a capacity that moves, so this rule
finds a short dip that each method misses.

**A watched rate** (`uncertified`): a condition on the rate of a set whose rates move stops the run by name
(docs/language/events.md, "When the engine reads a condition"). The generator watches rates that hold, so the
engine's own choice never stops so. A method that moves each set that it runs does, and gives no answer then.

**The checked run** (`failures.FAST_PATHS_CHECKED`) of each fourth program finds again each answer that the
engine keeps, and has the record of the plain run.

`SMALL` has a small program of each of some rare states, with a value by hand.
"""

from __future__ import annotations

from collections import Counter
from contextlib import suppress

import pytest

from napkin.engine import failures, read, run
from napkin.engine.timeline.record import key_of
from napkin.model.compile import compile_text
from napkin.program.config import METHODS
from tests.engine.differential import answer, disagreements, name_of, records, tolerance
from tests.engine.random_programs import UNITS, random_program
from tests.reference.errors import NotCovered, RunFailed
from tests.reference.from_program import run_of, value_at
from tools.verify import DECISIONS, MOVED, moved

BATCHES, SEEDS = 4, 50  # the parts of the test, and the programs of each
# The least number of programs of a batch that each method answers, that the reference interpreter answers,
# and that stop and that finish on the engine's own choice.
METHOD, REFERENCE, STOPS, FINISHES = 2, 15, 12, 12
CHECKED = 4  # each program of which this divides the seed is also a checked run
BAND = 4e-9  # L/h: more than the band of a setting at zero (`random_programs.GAPS`)
AHEAD = 2e-7  # h: how long before a switch to look at the line of a dip, before the dip

DRAINED = """scenario "c"
    horizon 1 h
plant:
    a: L = 5 L in [0 L,]
    flow f: this.a -> SINK
        request = 1 L/h
"""
# {what the record holds at its end: (the program, the path of the value, the value)}
SMALL = {
    'a level that a stage writes at the horizon, where a timer of a trigger ends': (
        f"""{DRAINED}    tick = event():
        when t >= 0 h:
            this.tick.start()
            reset after 1 h
        after 0 h:
            this.a = 2 L
""",
        'plant.a',
        2,
    ),
    'a capacity past its switch, of a flow that asks for nothing': (
        """scenario "c"
    horizon 1 h
plant:
    a: L = 5 L in [0 L,]
    flow f: this.a -> SINK
        request = 0 L/h
        capacity = formula(1 L/h if t < 0.5 h else 2 L/h)
""",
        'plant.f.capacity',
        2,
    ),
    'the rate of a leg at the last sharing, where the request of a later stage stops the run': (
        """scenario "c"
    horizon 1 h
plant:
    a: L = 5 L in [0 L,]
    flow f:
        flow one: this.a -> SINK
            request = 2 L/h
        flow two: SOURCE -> this.a
            request = 1 L/h
    fail = event():
        after 0.5 h:
            this.f.one.request = -1 L/h
plant.fail.start()
""",
        'plant.f.one.actual_rate',
        2,
    ),
    'a level that a stage writes with the request that stops the run': (
        f"""{DRAINED}    fail = event():
        after 0.5 h:
            this.a = 2 L
            this.f.request = -1 L/h
plant.fail.start()
""",
        'plant.a',
        2,
    ),
    'a request that is a number, then a formula, then the same number': (
        f"""{DRAINED}    tick = event():
        after 0 h:
            this.f.request = formula(2 L/h)
        after 0.5 h:
            this.f.request = 1 L/h
plant.tick.start()
""",
        'plant.f.request',
        1,
    ),
    'the level of a stock that fills from two, of which one is empty at a switch by the level of the other': (
        """scenario "c"
    horizon 1.5 h
plant:
    a: L = 1 L in [0 L,]
    b: L = 3 L in [0 L,]
    c: L = 0 L in [0 L,]
    flow f: this.a -> this.c
        request = 1 L/h
    flow g: this.b -> this.c
        request = 1 L/h
    flow p: SOURCE -> SINK
        request = formula(1 L/h if this.b > 2 L else 2 L/h)
        capacity = 9 L/h
""",
        'plant.c',
        2.5,
    ),
    'the rate of a request that reads a level and jumps over its capacity at a switch by the clock': (
        """scenario "c"
    horizon 1 h
plant:
    a: L = 1 L in [0 L,]
    flow f: this.a -> SINK
        request = 0 L/h
    flow p: SOURCE -> SINK
        request = formula(this.a / (1 h) if t < 0.5 h else 3 L/h)
        capacity = 2 L/h
""",
        'plant.p.actual_rate',
        2,
    ),
    'a request that reads the level of the stage at 0 h that stops the run': (
        f"""{DRAINED}    flow g: this.a -> SINK
        request = formula(0.5 L/h if this.a > 5.5 L else 1 L/h)
    fail = event():
        after 0 h:
            this.a = 6 L
            this.f.request = -1 L/h
plant.fail.start()
""",
        'plant.g.request',
        0.5,
    ),
    'a request that switches at a stored time, which the stage that stops the run at 0.5 h moves to 0.6 h': (
        """scenario "c"
    horizon 1 h
plant:
    c: h = 0.1 h
    flow f: SOURCE -> SINK
        request = 1 L/h
    flow g: SOURCE -> SINK
        request = formula(2 L/h if t < this.c else 1 L/h)
        capacity = 9 L/h
    fail = event():
        after 0.5 h:
            this.c = 0.6 h
            this.f.request = -1 L/h
plant.fail.start()
""",
        'plant.g.request',
        2,
    ),
}
# A capacity falls through the rate of a solver and is below zero just before a switch: its largest number is
# 2 L/h, so it passes its band of 2e-9 L/h at 3e-9 h before the switch.
STOPPED = """scenario "c"
    horizon 1 h
plant:
    a: L = 0 L in [0 L,]
    flow f: SOURCE -> this.a
        request = 0.5 L/h
        capacity = formula(((0.931812 h - t) / (1 h) - 0.000000005) * (1 L/h) if t < 0.931812 h else 2 L/h)
    share = solver:
        solve_for:
            this.f.actual_rate
"""


@pytest.mark.parametrize('name', SMALL)
def test_each_method_and_the_reference_give_the_value_by_hand(name):
    text, path, value = SMALL[name]
    model = compile_text(text, UNITS)
    key = key_of(model.program, path)
    oracle, _ = run_of(model.program, model.configuration)
    assert value_at(oracle, model.program, key, oracle.view.t) == value
    for method, record in records(model.program, model.configuration).items():
        (found,) = read(record, model.program, [key], [record.end])
        assert found.values[0] == pytest.approx(value), name_of(method)


def test_a_capacity_below_zero_just_before_a_switch_stops_a_solver_there():
    model = compile_text(STOPPED, UNITS)
    stop = run(model.program, model.configuration).failure
    assert stop is not None
    assert (stop.detail('kind'), stop.t) == ('bad_setting', pytest.approx(0.931812 - 3e-9, abs=1e-14))


def number(value):
    """The number that an answer reads, or None where it reads none."""
    return None if isinstance(value, bool) or not hasattr(value, '__float__') else float(value)


def uncertified(record, drawn):
    """Whether a method that the configuration forces has no answer because the program watches a rate."""
    stop = record.failure
    return stop is not None and stop.detail('kind') == 'contact_uncertified' and 'when rate' in drawn.features


def times_of(found, drawn):
    """The times at which to compare the values of records (see the module)."""
    jumps = {float(p.t) for record in found for history in record.histories for p in history.pieces}
    decided = {float(entry.t) for record in found for entry in record.trace if entry.kind in DECISIONS}
    times = {min(float(time) + 5 * MOVED, float(drawn.times[-1])) for time in drawn.times}
    for time in map(float, drawn.times):
        if all(moved(at, time) for at in jumps) or not all(moved(at, time) for at in decided):
            times.add(time)
    return sorted(times)


def at_the_stop(record, other, drawn):
    """The differences at the stop of a record and of another answer that stops at the same time."""
    first, second = answer(record, drawn.program), answer(other, drawn.program)
    if None in (first.stop, second.stop) or first.excused or second.excused:
        return []
    at, there = first.stop[1], second.stop[1]
    if moved(at, there):
        return []
    there = other[0].view.t if isinstance(other, tuple) else there  # the exact time of the reference
    slack = 10 * MOVED * (at != there)  # what a rate moves a level by, or the clock a setting
    tol, found = tolerance(record, drawn.program, drawn.configuration), []

    def value(answered, key, time):
        try:
            return number(answered.reading([key], [time])[key][0])
        except RunFailed:  # the reference: its first sharing is the one that fails
            return None

    for key in (*drawn.keys, *drawn.settings):
        x, y = value(first, key, at), value(second, key, there)
        if x != y and (None in (x, y) or abs(x - y) > 2 * tol(key, x, y) + slack):
            found.append(f'{key} at the stop at {at} h: {first.name} {x}, {second.name} {y}')
    return found


def unseen(record, drawn):
    """The settings that go below zero before the end of the record: one that it reads so at a dip, and one
    that it reads on the falling line of a dip before a switch (`random_programs.Draw.setting`). That line
    falls by 1 L/h in an hour, so it is below the band within 4e-9 h."""
    end, gap, texts = float(record.end), drawn.gap, []
    dips = [time for time in drawn.looks if time < end - 1e-9]
    lines = [time - AHEAD for time in drawn.looks if gap and time - gap + BAND < end]
    if not drawn.settings or not (dips or lines):
        return []
    found = answer(record, drawn.program)
    values = found.reading(drawn.settings, dips + lines)
    for key in drawn.settings:
        for k, (at, value) in enumerate(zip(dips + lines, map(number, values[key]), strict=True)):
            falls = k >= len(dips) and value is not None and abs(value - (AHEAD - gap)) < 1e-12
            if falls or (value or 0) < -BAND:
                texts.append(f'{key} is {value} at {at} h in {found.name}, which goes on to {end!r} h')
    return texts


def checked(record, drawn, monkeypatch):
    """The difference between a record and that of the checked run of its program."""
    with monkeypatch.context() as patch:
        patch.setattr(failures, 'FAST_PATHS_CHECKED', True)
        found = run(drawn.program, drawn.configuration)
    same = (found.histories, found.trace, found.failure) == (record.histories, record.trace, record.failure)
    return [] if same else [f'the checked run has another record; it stops with {found.failure}']


def differences(drawn, met):
    """The differences between the answers to a program, as texts. `met` counts what ran."""
    found, reference = records(drawn.program, drawn.configuration), None
    found = {method: x for method, x in found.items() if method is None or not uncertified(x, drawn)}
    for method, record in found.items():
        met[name_of(method)] += not answer(record, drawn.program).excused
    with suppress(NotCovered):
        reference = run_of(drawn.program, drawn.configuration)
        met['the reference'] += 1
    first, times, texts = found[None], times_of(found.values(), drawn), []
    met['stops' if first.failure is not None else 'finishes'] += 1
    keys = (*drawn.keys, *drawn.settings)
    for method, record in found.items():
        others = [] if reference is None else [reference]
        if method is not None:
            if (record.histories, record.trace) == (first.histories, first.trace):
                continue  # one answer already
            others.append(first)
        for other in others:
            texts += disagreements(record, other, drawn.program, drawn.configuration, keys, times)
            texts += at_the_stop(record, other, drawn)
        texts += unseen(record, drawn)
    return list(dict.fromkeys(texts)), first


@pytest.mark.parametrize('batch', range(BATCHES))
def test_each_method_and_the_reference_give_one_answer(batch, monkeypatch):
    met, failed = Counter(), []
    for seed in range(batch * SEEDS, (batch + 1) * SEEDS):
        drawn = random_program(seed)
        texts, record = differences(drawn, met)
        if seed % CHECKED == 0:
            texts += checked(record, drawn, monkeypatch)
            met['checked'] += 1
        if texts:
            failed.append('\n'.join([f'seed {seed}', drawn.text, *texts]))
    print(f'{SEEDS} programs:', ', '.join(f'{name} {n}' for name, n in sorted(met.items())))
    assert not failed, f'{len(failed)} programs have more than one answer\n\n' + '\n\n'.join(failed[:5])
    floors = dict.fromkeys(METHODS, METHOD) | {
        'the reference': REFERENCE,
        'stops': STOPS,
        'finishes': FINISHES,
    }
    low = {name: met[name] for name, least in floors.items() if met[name] < least}
    assert not low, f'too few programs of the batch reach these: {low}'
