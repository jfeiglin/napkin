"""Declared solvers in the trial core: closed forms where the answer follows its settings, the kind and the time of a
solver that has no answer, agreement with the present engine, and the same bytes after a stop at each stage."""

from __future__ import annotations

import math
from collections import Counter

import pytest

from napkin.engine import run as engine_run
from napkin.model.compile import compile_text
from napkin.program.canonical import value_bytes
from napkin.program.checkpoint import Breakpoint
from tests.engine.language import programs
from tests.engine.random_programs import UNITS
from tests.engine.relations.running import stages, stopped
from tests.engine.relations.runs import Answer, Case, Engine, differences
from trial import NotCovered, door

# Where the present engine gives no answer.
ENGINE_ONLY = 'contact_uncertified', 'moving_read', 'chattering', 'method_cannot_hold'
FOLLOWED = (400,)  # its order follows keys that move (change 52), which the present engine does not do

TANK = """scenario "a solver that fills a tank"
    horizon 6 h
p:
    a: L = {a} L in [0 L, 40 L]
    b: L = 0 L in [0 L,]
    flow fa: SOURCE -> this.a
        request = 3 L/h
    flow ua: this.a -> SINK
        request = 1 L/h
    flow fb: SOURCE -> this.b
        request = formula(p.fa.actual_rate / 2)
    plan = solver:
        solve_for:
            p.fa.actual_rate
{extra}"""


def ran(text):
    """The run of a program, its record and its model."""
    model = compile_text(text, UNITS)
    run = door.started(model.program, model.configuration)
    run.go()
    return run, door.record(run), model


def level(text, path, t):
    _, record, model = ran(text)
    assert record.failure is None, record.failure
    (found,) = door.read(record, model.program, [path], [t])
    return found.values[0]


def test_a_rate_reads_a_result_that_moves():
    """The solver gives fa = a / 10, so a' = a / 10 - 1 from 8, and fb is half of fa."""
    text = TANK.format(a=8, extra='        constraints:\n            p.fa.actual_rate <= p.a / (10 h)\n')
    grown = math.exp(0.6)
    assert level(text, 'p.a', 6.0) == pytest.approx(10 - 2 * grown, abs=1e-8)
    assert level(text, 'p.b', 6.0) == pytest.approx(0.5 * (6 - 2 * (grown - 1)), abs=1e-8)


def test_a_whole_solve_only_where_a_certificate_ends():
    """fa is the request up to a = 15 at 3.5 h, and a / 5 after it: two answers, and no solve inside a step."""
    text = TANK.format(a=8, extra='        constraints:\n            p.fa.actual_rate >= p.a / (5 h)\n')
    run, record, model = ran(text)
    (found,) = door.read(record, model.program, ['p.a'], [3.0, 6.0])
    assert found.values == pytest.approx([14.0, 5 + 10 * math.exp(0.5)], abs=1e-8)
    assert run.count['solves'] <= 6 < run.count['followed']


@pytest.mark.parametrize(
    'low, high, at, name',
    [('p.a / (5 h)', '3.2 L/h', 3.5 + 5 * math.log(1.1), None), ('9 L/h', '8 L/h', 0.0, 'infeasible')],
)
def test_a_solver_with_no_answer_stops_where_it_begins(low, high, at, name):
    rows = f'        constraints:\n            p.fa.actual_rate >= {low}\n            p.fa.actual_rate <= {high}\n'
    failure = ran(TANK.format(a=8, extra=rows))[1].failure
    assert failure.detail('kind') == 'solve_failed'
    assert float(failure.t) == pytest.approx(at, abs=1e-6)
    assert name in (None, failure.detail('solve'))


def test_an_objective_with_no_end_stops_where_it_begins():
    """The limit of `more` is gone once a is 12, at 2 h."""
    text = TANK.format(
        a=8,
        extra='            more: L/h = 0 L/h scale 1 L/h\n        constraints:\n'
        '            p.plan.more * max(0, (12 L - p.a) / (1 L)) <= 1 L/h\n'
        '        objective:\n            maximize(p.plan.more)\n',
    )
    failure = ran(text)[1].failure
    assert (failure.detail('kind'), failure.detail('solve')) == ('solve_failed', 'unbounded')
    assert float(failure.t) == pytest.approx(2.0, abs=1e-6)


PRICE = """scenario "a coefficient that moves"
    horizon 6 h
p:
    a: L = {a} L in [0 L, 20 L]
    b: L = 5 L in [0 L, 20 L]
    flow fa: SOURCE -> this.a
        request = 3 L/h
    flow fb: SOURCE -> this.b
        request = 4 L/h
    flow ua: this.a -> SINK
        request = formula(this.a / (4 h))
    cost = formula(this.a / (10 L) + 0.2)
    plan = solver:
        solve_for:
            p.fa.actual_rate
            p.fb.actual_rate
        constraints:
            p.fa.actual_rate * p.cost + p.fb.actual_rate <= 4 L/h
        objective:
            {aim}
"""


def test_the_ranks_hold_while_a_coefficient_moves():
    """fa is served in full, so a = 12 - 4 exp(-t / 4), and fb gets what is left: 4 - 3 (a / 10 + 0.2)."""
    text = PRICE.format(a=8, aim='minimize(max(0 L/h, p.fa.request - p.fa.actual_rate))')
    left = 1 - math.exp(-1.5)
    assert level(text, 'p.a', 6.0) == pytest.approx(12 - 4 * math.exp(-1.5), abs=1e-8)
    assert level(text, 'p.b', 6.0) == pytest.approx(5 + 6 * (4 - 3.6 - 0.6) + 0.3 * 16 * left, abs=1e-8)


KEYS = """scenario "keys that cross at an end of a solver"
    horizon 1 h
Place:
    input at0: L = 1 L
    input by: L/h = 1 L/h
    far: L = this.at0 in [0 L, 90 L]
    got: L = 0 L in [0 L, 90 L]
    flow drift: SOURCE -> this.far
        request = this.by
    flow fill: tank.water -> this.got
        request = 5 L/h
tank:
    water: L = 40 L in [0 L, 60 L]
        outflow.capacity = 6 L/h
        outflow.allocation = priority(Place.instances.by({key}).fill)
p:
    share = solver:
        inputs:
            places = Place.instances
        solve_for:
            places.fill.actual_rate
a: Place
    at0 = 1 L
    by = 4 L/h
b: Place
    at0 = 2 L
    by = 2 L/h
"""


def test_the_order_follows_keys_that_the_solver_does_not_move():
    """`far` of a and of b meet at 0.5 h: the first gets its 5 L/h, the other the 1 L/h that is left."""
    _, record, model = ran(KEYS.format(key='far'))
    assert record.failure is None, record.failure
    found = door.read(record, model.program, ['a.got', 'b.got'], [0.5, 1.0])
    assert [v for one in found for v in one.values] == pytest.approx([2.5, 3.0, 0.5, 3.0], abs=1e-8)


def test_equal_keys_that_the_solver_moves_are_refused_by_name():
    with pytest.raises(NotCovered, match='equal keys at an end of a declared solver'):
        ran(KEYS.format(key='got'))


def test_two_bounds_that_hold_one_unknown():
    """`high` is at its upper bound and on a row that keeps it there: the distance presses on one of the two."""
    extra = """            low: 1 = 1 in [-2, 2]
            high: 1 = 1 in [0, 2]
        constraints:
            p.fa.actual_rate <= p.a / (10 h)
            p.plan.low <= 0.5 * p.plan.high + 1
        objective:
            maximize(p.plan.low)
"""
    assert level(TANK.format(a=8, extra=extra), 'p.a', 6.0) == pytest.approx(10 - 2 * math.exp(0.6), abs=1e-8)


def test_each_rank_that_ends_costs_one_solve():
    """Each of three places reaches the limit of its own at another time: one solve a time, and two at the start."""
    text = """scenario "three limits"
    horizon 6 h
Place:
    input at0: L = 1 L
    a: L = this.at0 in [0 L, 90 L]
    flow fill: SOURCE -> this.a
        request = 3 L/h
    flow use: this.a -> SINK
        request = 1 L/h
    limit = formula(this.fill.actual_rate <= max(0 L/h, (20 L - this.a) / (4 h)))
{places}
p:
    plan = solver:
        inputs:
            places = Place.instances
        solve_for:
            places.fill.actual_rate
        constraints:
            all(places.limit)
"""
    starts = 1, 2, 4
    places = '\n'.join(f'x{n}: Place\n    at0 = {n} L' for n in starts)
    run, record, model = ran(text.replace('{places}', places))
    assert record.failure is None and run.count['solves'] <= 5
    for n in starts:  # a rises by 2 L/h to 8 L, and then goes to 16 L
        (found,) = door.read(record, model.program, [f'x{n}.a'], [6.0])
        assert found.values[0] == pytest.approx(16 - 8 * math.exp(-(6 - (8 - n) / 2) / 4), abs=1e-7)


@pytest.mark.parametrize('count', [3, 9])
def test_each_member_of_a_collection_limits_the_solver(count):
    """Place k gets 0.4 L/h until k h and then all that it asks, (50 L - a) / 10 h; so does place 0 from the start. Each
    change of `on` makes the read of the places out of date, and none of them may lose its limit by it."""
    text = """scenario "places with a limit each"
    horizon 6 h
Place:
    input stop_at: h = 0 h
    on: bool = true
    a: L = 10 L in [0 L, 50 L]
    flow fill: SOURCE -> this.a
        request = formula((50 L - this.a) / (10 h))
    kept = formula(this.fill.actual_rate <= (0.4 L/h if this.on else 5 L/h))
    turn = event():
        when t >= this.stop_at:
            this.turn.start()
        after 0 h:
            this.on = false
{places}
p:
    plan = solver:
        inputs:
            places = Place.instances
        solve_for:
            places.fill.actual_rate
        constraints:
            all(places.kept)
"""
    places = '\n'.join(f'x{n}: Place\n    stop_at = {n} h' for n in range(count))
    _, record, model = ran(text.replace('{places}', places))
    assert record.failure is None
    for n in range(count):
        (found,) = door.read(record, model.program, [f'x{n}.a'], [6.0])
        begun = min(n, 6)
        value = 50 - (40 - 0.4 * begun) * math.exp((begun - 6) / 10)
        assert found.values[0] == pytest.approx(value, abs=1e-7)


def test_answers_that_drive_one_another_back_end_by_name():
    """More of a makes fb the better of the two, and then a falls and fa is the better one again."""
    text = PRICE.format(a=8, aim='maximize(p.fa.actual_rate + 1.05 * p.cost * p.fb.actual_rate)')
    run, record, _ = ran(text)
    assert record.failure.detail('kind') == 'chattering'
    assert run.count['solves'] < 30


@pytest.mark.parametrize('seed', [seed for seed in range(400, 430) if seed not in FOLLOWED])
def test_agrees_with_the_present_engine(seed):
    text = programs.program(seed, want=['solver'])
    model = programs.compiled(text, None)
    case = Case(text, {}, made=model)
    try:
        record = door.run(model.program, model.configuration)
    except NotCovered:
        pytest.skip('refused by name')
    other = engine_run(model.program, model.configuration)
    if other.failure is not None and other.failure.detail('kind') in ENGINE_ONLY:
        pytest.skip('the present engine gives no answer')
    engine = Engine()
    assert not differences(Answer(engine, case, other), Answer(engine, case, record))


def test_the_same_bytes_after_a_stop_at_each_stage():
    found = Counter()
    for seed in range(430, 460):
        text = programs.program(seed, want=['solver', 'solver that moves'])
        model = programs.compiled(text, None)
        case = Case(text, {}, made=model)
        origins = stages(model.program)
        if not origins:
            continue
        try:
            whole = door.run(model.program, model.configuration)
            stops, record = stopped(case, Engine(door), [Breakpoint(origin) for origin in origins])
        except NotCovered:
            continue
        found[bool(stops)] += 1
        if stops:
            assert value_bytes(record) == value_bytes(whole)
    assert found[True] >= 5
