"""The trial core: closed forms where a step could pass over something, agreement with the present engine on random
programs, the same bytes after a stop at each stage, and a name for each thing that it does not hold."""

from __future__ import annotations

import itertools
import math

import pytest

from napkin.engine import run as engine_run
from napkin.model.compile import compile_text
from napkin.program.canonical import value_bytes
from napkin.program.checkpoint import Breakpoint
from tests.engine.random_programs import UNITS, random_program
from tests.engine.relations.running import stages, stopped
from tests.engine.relations.runs import Answer, Case, Engine, differences
from trial import NotCovered, door


def reading(text, path, times):
    """The values of a path of the model `text` at some times."""
    model = compile_text(text, UNITS)
    record = door.run(model.program, model.configuration)
    assert record.failure is None, record.failure
    (found,) = door.read(record, model.program, [path], times)
    return found.values


HUMP = """scenario "a request that is above a capacity for a short time"
    horizon 6 h
p:
    a: L = {a!r} L
    b: L = {b!r} L
    out: L = 0 L in [0 L,]
    flow a_in: SOURCE -> this.a
        request = formula(3 L/h + this.b / (1 h))
    flow a_out: this.a -> SINK
        request = 3 L/h
    flow b_in: SOURCE -> this.b
        request = 3 L/h
    flow b_out: this.b -> SINK
        request = formula(3 L/h + this.a / (1 h))
    flow f: SOURCE -> this.out
        request = formula(2 L/h + this.a / (1 h))
        capacity = {cap!r} L/h
"""


@pytest.mark.parametrize('phase', [0.0, 0.4, 0.8, 1.2])
@pytest.mark.parametrize('height', [1e-2, 1e-3, 1e-4])
def test_a_step_does_not_pass_over_a_capacity(phase, height):
    """`a` is sin(t + phase), and its request passes the capacity 3 - height around the peak only."""
    text = HUMP.format(a=math.sin(phase), b=math.cos(phase), cap=3 - height)
    peak, half = math.pi / 2 - phase, math.acos(1 - height)
    over = 2 * math.sin(half) - 2 * half * (1 - height) if peak > half else None
    assert over is not None
    want = 2 * 6 + math.cos(phase) - math.cos(6 + phase) - over
    assert reading(text, 'p.out', [6.0])[0] == pytest.approx(want, abs=2e-8)


def test_a_member_at_exactly_the_asked_key_is_read():
    """`at(key)` reads the member at or below the key, so also one whose key is the asked zero."""
    text = """scenario "a key at zero"
    horizon 2 h
Row:
    place = 0
    rate: L/h = 1 L/h
low: Row
high: Row
    place = 1
    rate = 3 L/h
tank:
    level: L = 0 L in [0 L,]
    flow fill: SOURCE -> this.level
        request = formula(Row.instances.by(place).at(t / (1 h)).rate)
"""
    assert reading(text, 'tank.level', [0.5, 1.0, 2.0]) == pytest.approx((0.5, 1.0, 4.0), rel=1e-9)


@pytest.mark.parametrize(
    ('name', 'body'),
    [
        (
            'a rest that a declared solver reads',
            """    flow fill: SOURCE -> this.level
        request = formula(3 L/h if this.level <= 2 L else 0 L/h)
    flow use: this.level -> SINK
        request = 1 L/h
    plan = solver:
        solve_for:
            this.fill.actual_rate
        objective:
            minimize(max(0 L/h, this.fill.request - this.fill.actual_rate))
""",
        ),
    ],
)
def test_what_the_core_does_not_hold_has_a_name(name, body):
    text = f'scenario "x"\n    horizon 20 h\ntank:\n    level: L = 0 L in [0 L,]\n{body}'
    model = compile_text(text, UNITS)
    with pytest.raises(NotCovered, match=name):
        door.run(model.program, model.configuration)


SEEDS = range(40)


def answered(seed):
    """(the case, the record of the trial core), or None for a program that it refuses."""
    made = random_program(seed)
    try:
        return Case(made.text, {}, made=made), door.run(made.program, made.configuration)
    except NotCovered:
        return None


def test_random_programs_agree_with_the_engine():
    asked, count = Engine(), 0
    for seed in SEEDS:
        found = answered(seed)
        if found is not None:
            case, record = found
            other = engine_run(case.program, case.configuration)
            assert not differences(Answer(asked, case, other), Answer(asked, case, record)), seed
            count += 1
    assert count > len(SEEDS) / 2


def test_a_stop_at_each_stage_changes_no_byte():
    asked, count = Engine(door), 0
    for seed in SEEDS:
        found = answered(seed)
        if found is None:
            continue
        case, record = found
        checkpoints, resumed = stopped(case, asked, [Breakpoint(origin) for origin in stages(case.program)])
        assert value_bytes(resumed) == value_bytes(record), seed
        count += len(checkpoints)
    assert count > 0


PEAK = """scenario "a rate that is high only for a short time"
    horizon {length!r} h
k:
    a: L = 0 L in [0 L,]
    b: L = 100 L in [0 L,]
    flow i: SOURCE -> this.a
        request = 1 L/h
    flow f: this.b -> SINK
        request = formula({high!r} L/h * {shape})
"""
SHAPES = {
    'clock': 'exp(-((t - {at!r} h) / ({w!r} h)) ** 2)',
    'level': 'exp(-((this.a - {at!r} L) / ({w!r} L)) ** 2)',
    'both': 'exp(-((this.a - {at!r} L) / ({w!r} L)) ** 2) * exp(-((t - {at!r} h) / ({w!r} h)) ** 2)',
}


@pytest.mark.parametrize('length', [10.0, 1000.0, 100000.0])
@pytest.mark.parametrize('by', SHAPES)
def test_a_step_does_not_pass_over_a_narrow_peak(by, length):
    """The level `a` is the time, so each peak takes a known amount out of `b`, however long the steps are."""
    w, at = 0.01, 0.531 * length
    shape = SHAPES[by].format(at=at, w=w)
    text = PEAK.format(length=length, high=5 / w, shape=shape)
    want = 100 - 5 * math.sqrt(math.pi / (2 if by == 'both' else 1))
    assert reading(text, 'k.b', [length])[0] == pytest.approx(want, abs=1e-6)


def test_a_step_does_not_pass_over_a_peak_of_its_own_level():
    """b' = 1 + 99 for b in a narrow bell: the time to reach a level is an integral with no peak in it."""
    from scipy.integrate import quad

    bell = 'exp(-((this.b - 5 L) / (0.01 L)) ** 2)'
    text = 'scenario "p"\n    horizon 10 h\nk:\n    b: L = 0 L in [0 L,]\n    flow f: SOURCE -> this.b\n'
    text += f'        request = formula(1 L/h + 99 L/h * {bell})\n'
    (level,) = reading(text, 'k.b', [10.0])

    def slow(b):
        return 1 / (1 + 99 * math.exp(-(((b - 5) / 0.01) ** 2)))

    places = [0, 4.9, 4.95, 5, 5.05, 5.1, level]
    assert sum(quad(slow, a, b, epsabs=1e-12)[0] for a, b in itertools.pairwise(places)) == pytest.approx(
        10, abs=1e-7
    )


def test_the_rate_of_a_leg_stays_in_force_in_the_stage_that_writes_its_request():
    text = """scenario "legs"
    horizon 2 h
k:
    seen: L/h = 0 L/h
    b: L = 0 L in [0 L,]
    flow f:
        flow one: SOURCE -> this.b
            request = 3 L/h
        flow two: SOURCE -> SINK
            request = 1 L/h
    change = event():
        when t >= 1 h:
            this.change.start()
        after 0 h:
            this.f.one.request = 2 L/h
            this.seen = this.f.one.actual_rate
"""
    assert reading(text, 'k.seen', [2.0])[0] == 3.0
    assert reading(text, 'k.b', [2.0])[0] == pytest.approx(5.0)


@pytest.mark.parametrize('fault', [TypeError, ValueError, ZeroDivisionError])
def test_a_mistake_of_the_core_leaves_the_run(monkeypatch, fault):
    """Only the arithmetic of an authored expression gives the failure `evaluation`."""
    from trial.component import Component

    def wrong(*_):
        raise fault('a mistake')

    text = 'scenario "x"\n    horizon 1 h\nk:\n    b: L = 0 L in [0 L,]\n    flow f: SOURCE -> this.b\n'
    monkeypatch.setattr(Component, 'net', wrong)
    model = compile_text(text + '        request = 1 L/h\n', UNITS)
    with pytest.raises(fault, match='a mistake'):
        door.run(model.program, model.configuration)


def test_the_arithmetic_of_a_program_gives_a_failure():
    text = 'scenario "x"\n    horizon 9 h\nk:\n    b: L = 9 L in [0 L,]\n    flow f: SOURCE -> this.b\n'
    text += '        request = formula(1 L/h / (this.b / (1 L) - 9))\n'
    model = compile_text(text, UNITS)
    record = door.run(model.program, model.configuration)
    assert record.failure is not None and record.failure.detail('kind') == 'evaluation'


def test_a_restart_keeps_the_method():
    """A stiff pair, with an event each hour that changes a rate: the change to the stiff method is made once."""
    text = """scenario "stiff"
    horizon 100 h
k:
    pace = 1.0
    a: L = 1 L in [0 L,]
    b: L = 1 L in [0 L,]
    flow i: SOURCE -> this.a
        request = formula(this.pace * 1 L/h)
    flow f: this.a -> this.b
        request = formula(this.pace * this.a * this.a / (0.001 L * h))
    flow o: this.b -> SINK
        request = formula(this.b * this.b / (10 L * h))
    turn = event():
        when t >= 1 h:
            this.turn.start()
            reset after 1 h
        after 0 h:
            this.pace = 2.5 - this.pace
"""
    model = compile_text(text, UNITS)
    run = door.started(model.program, model.configuration)
    run.go()
    assert run.log.failure is None
    assert run.count['starts'] > 90
    assert run.count['stiff'] == 1


SHOP = """scenario "a read of all the earlier occurrences, in each of them"
    horizon {length!r} h
shop:
    got: L = 0 L in [0 L,]
    job = event():
        size: L = 1 L
        flow draw: SOURCE -> shop.got
            request = formula({read})
        when t >= 0.5 h:
            this.job.start()
            reset after 0.5 h
        after 0.7 h
"""


@pytest.mark.parametrize(
    'read',
    [
        'sum(this.job.occurrences.size) * t / (1 h) / (1 h)',
        'this.job.occurrences.by(size).at((t + 1 h) * 1 L/h).size / (1 h)',
    ],
)
def test_an_occurrence_enters_no_collection_twice(monkeypatch, read):
    """The members that a run makes grow with its occurrences, and not with their square."""
    from trial import cells

    made, make = [], cells.Member
    monkeypatch.setattr(cells, 'Member', lambda *parts: made.append(1) or make(*parts))
    asked, counts = Engine(), []
    for length in (10.25, 20.25):
        model = compile_text(SHOP.format(length=length, read=read), UNITS)
        record = door.run(model.program, model.configuration)
        other = engine_run(model.program, model.configuration)
        case = Case(SHOP, {}, made=model)
        assert record.failure is None
        assert not differences(Answer(asked, case, other), Answer(asked, case, record))
        counts.append(len(made))
        made.clear()
    assert counts[1] == 2 * counts[0]


def test_a_stock_of_which_nothing_asks_is_held_from_the_time_on_at_which_something_does():
    """The empty stock gives nothing to its leg, so the other leg carries nothing either. The request of the first leg
    grows from zero, and a level within the band of the bound would let the second one run for an hour."""
    text = """scenario "idle"
    horizon 2 h
a:
    empty: L = 0 L in [0 L, 10 L]
    fed: L = 0 L in [0 L, 10 L]
    sink: L = 0 L in [0 L, 10 L]
    flow both:
        flow one: this.empty -> this.sink
            request = formula(1e-8 L/h * (t / (1 h)))
        flow two: SOURCE -> this.fed
            request = 1 L/h
"""
    assert reading(text, 'a.fed', [1.0, 2.0]) == pytest.approx([0.0, 0.0], abs=1e-9)


@pytest.mark.parametrize(
    ('condition', 'want'),
    [('K.instances.by(a).at(t / (2 h)).lure >= 1.25', 1.25), ('(1 if t >= 1.25 h else 0) >= 0.5', 1.25)],
)
def test_a_condition_on_a_value_that_jumps_changes_at_the_jump(condition, want):
    """The comparison reads the member of a key, or a branch: it has its new side at the time at which these change."""
    text = f"""scenario "jump"
    horizon 2 h
p:
    tick = event():
        when {condition}:
            this.tick.start()
        after 0.25 h
K:
    a = 0
    lure = 1
x: K
y: K
    a = 0.625
    lure = 1.714
"""
    model = compile_text(text, UNITS)
    record = door.run(model.program, model.configuration)
    (fire,) = [entry for entry in record.trace if entry.kind == 'fire']
    assert float(fire.t) == pytest.approx(want, abs=1e-9)


@pytest.mark.parametrize('second', ['0.5', '0.5000000002', '0.4999999998'])
@pytest.mark.parametrize(
    ('start', 'feed', 'above', 'at', 'want'),
    [
        # Falls by 3 - 0.5 to 0.5 L at 0.2 h, then by 1 - 0.5: 0.5 - 0.3 * 0.5.
        (1.0, 0.5, 3.0, 0.5, 0.35),
        # Rises by 2 - 1 to 0.5 L at 0.2 h, then by 2 - 1.5: 0.5 + 0.8 * 0.5.
        (0.3, 2.0, 1.5, 1.0, 0.9),
    ],
)
def test_equal_keys_are_one_key_where_the_asked_one_crosses_them(start, feed, above, at, want, second):
    """Of two members with one key a read finds the one that is created later, on each side of the crossing. The other,
    whose value would turn the level back, is not in force at any time."""
    text = f"""scenario "equal keys"
    horizon 1 h
Box:
    input k = 0
    input v = 1
low: Box
two: Box
    k = 0.5
    v = 0.2
three: Box
    k = {second}
    v = {above}
a:
    tank: L = {start} L in [0 L, 10 L]
    flow feed: SOURCE -> this.tank
        request = {feed} L/h
    flow out: this.tank -> SINK
        request = formula(Box.instances.by(k).at(this.tank / (1 L)).v * (1 L/h))
"""
    assert reading(text, 'a.tank', [at])[0] == pytest.approx(want, abs=1e-8)
