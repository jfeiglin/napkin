"""Conditions that a run watches: which have a first instant, over which reads they can stand, and where they change."""

from __future__ import annotations

import math
from dataclasses import replace

import pytest

from napkin.model.compile import compile_text
from napkin.program.canonical import value_bytes
from napkin.program.checkpoint import Breakpoint, CheckpointError
from tests.engine.random_programs import UNITS
from tests.engine.relations.running import stages, stopped
from tests.engine.relations.runs import Case, Engine
from trial import NotCovered, door

MOVING = """scenario "a condition on what moves"
    horizon 10 h
m:
    up: L = 0 L in [0 L,]
    down: L = 4 L in [0 L,]
    n = 0
    flag: bool = false
    full = formula(this.down > 2 L)
    flow f: SOURCE -> this.up
        request = 1 L/h
    flow g: this.down -> SINK
        request = 1 L/h
    e = event():
        {how}
        after 0 h:  @fixture
            this.n += 1
    s = event():
        after 5 h:  @fixture
            this.flag = true
m.s.start()
{more}
record fixture: assumption "x"
"""


def ran(text):
    model = compile_text(text, UNITS)
    return door.run(model.program, model.configuration)


def outcome(condition):
    """The kind and the time of the stop of a run with a trigger, or the times at which it fired."""
    record = ran(MOVING.format(how=f'when {condition}:  @fixture\n            this.e.start()', more=''))
    fired = [float(e.t) for e in record.trace if e.kind == 'fire']
    if record.failure is None:
        return fired
    return record.failure.detail('kind'), float(record.failure.t)


@pytest.mark.parametrize(
    ('condition', 'at'),
    [
        ('not (this.down > 2 L)', 2),
        ('not this.full', 2),
        ('this.full == false', 2),
        ('false if this.full else true', 2),
        ('not this.full or this.down <= 1 L', 2),
        ('not (this.full and t < 9 h)', 2),
        ('not (this.up != 3 L)', 3),
        ('(1 if this.full else 3) >= 2', 2),
        ('this.up >= (3 L if this.down <= 2 L else 1 L)', 1),
        ('this.g.actual_rate < 1 L/h', 4),  # the tank is empty: the rate jumps, so its first instant is there
    ],
)
def test_a_comparison_that_holds_from_its_band_on_has_a_first_instant(condition, at):
    """`down` is 4 L - t and `up` is t. Under a `not`, `>` is the inclusive `<=`."""
    assert outcome(condition)[0] == pytest.approx(at, abs=2e-8)


@pytest.mark.parametrize(
    ('condition', 'at'),
    [
        ('this.up > 2 L', 0),
        ('not (this.up <= 2 L)', 0),
        ('not (this.up in [0 L, 2 L])', 0),
        ('this.down != 4 L', 0),
        ('not (this.up == 3 L)', 0),
        ('not (t <= 2 h)', 0),
        ('not (this.up <= 2 L and this.down >= 1 L)', 0),
        ('(1 if this.up > 2 L else 0) >= 1', 0),
        ('this.up >= 1 L and not (this.up >= 2 L)', 1),
        ('t >= 1 h and this.up > 2 L', 1),  # the comparison counts from then on
        ('this.flag and this.up > 2 L', 5),
    ],
)
def test_a_comparison_that_holds_past_its_band_has_no_first_instant(condition, at):
    kind, t = outcome(condition)
    assert kind == 'strict_threshold'
    assert t == pytest.approx(at, abs=2e-8)


TANKS = """T:
    s: L = 5 L in [0 L,]
    low = formula(this.s <= 3 L)
    input r: L/h = 1 L/h
    flow p: this.s -> SINK
        request = formula(this.r)
""" + '\n'.join(f'a{k}: T\n    r = {k} L/h  @fixture' for k in range(1, 10))


@pytest.mark.parametrize(
    ('condition', 'at'),
    [
        ('any(T.instances.low)', 2 / 9),
        ('all(T.instances.low)', 2),
        ('count(T.instances.low) >= 4', 2 / 6),
        ('min(T.instances.s) <= 1 L', 4 / 9),
        ('max(T.instances.s) <= 1 L', 4),
        ('sum(T.instances.p.actual_rate) <= 6 L/h', 5 / 4),  # those of 4 L/h and more are empty
        ('sum(T.instances.s) <= 22.5 L', 0.5),
    ],
)
def test_a_condition_reads_a_collection_of_many_members(condition, at):
    """Nine tanks of 5 L drain at 1 to 9 L/h, so tank k is at 3 L at 2/k h, and all of them lose 45 L/h."""
    text = MOVING.format(how=f'until {condition}', more=f'{TANKS}\nm.e.start()\n')
    model = compile_text(text, UNITS)
    record = door.run(model.program, model.configuration)
    assert record.failure is None, record.failure
    found = [float(e.t) for e in record.trace if e.kind == 'finish' and e.owner.startswith('m.e')]
    assert found == [pytest.approx(at, abs=2e-8)]


def test_a_condition_reads_the_occurrences_of_an_event():
    """One occurrence of 3 L loses 1 L/h, so 1 L is left at 2 h."""
    text = """scenario "a gate on a sum over occurrences"
    horizon 10 h
m:
    n = 0
    o = event(v: L):
        b: L = v
        flow q: b -> SINK
            request = 1 L/h
        until b <= 0 L
    g = event():
        until sum(m.o.occurrences.b) <= 1 L
        after 0 h:  @fixture
            this.n += 1
m.o.start(3 L)
m.g.start()
record fixture: assumption "x"
"""
    record = ran(text)
    assert record.failure is None, record.failure
    (found,) = [float(e.t) for e in record.trace if e.kind == 'finish' and e.owner.startswith('m.g')]
    assert found == pytest.approx(2, abs=1e-8)


def test_a_count_in_a_condition_changes_at_the_contact():
    """Tanks lose 2/9 and 1/3 of their level in an hour. All that lose 2/9 are at 3 of 5 L at 4.5 ln(5/3) h, and
    there the count reaches 4: not a width of the band of the count later. A resumed run says the same."""
    text = """scenario "a count of conditions"
    horizon 10 h
T:
    input k = 1
    s: L = 5 L in [0,]
    low = formula(this.s <= 3 L)
    flow p: this.s -> SINK
        request = formula(this.k * this.s / (9 h))
""" + ''.join(f'a{n}: T\n    k = {k}  @fixture\n' for n, k in ((1, 2), (2, 3), (4, 2), (5, 3)))
    text += """m:
    n = 0
    e = event(z: number):
        when any(T.instances.low):  @fixture
            this.e.start(2)
        when count(T.instances.low) >= 4:  @fixture
            this.e.start(3)
        after 0 h:  @fixture
            this.n = this.n * 10 + z
record fixture: assumption "x"
"""
    case = Case(text, UNITS)
    record = door.run(case.program, case.configuration)
    fired = [float(e.t) for e in record.trace if e.kind == 'fire']
    assert fired == [
        pytest.approx(3 * math.log(5 / 3), abs=2e-9),
        pytest.approx(4.5 * math.log(5 / 3), abs=2e-9),
    ]
    _, resumed = stopped(case, Engine(door), [Breakpoint(o) for o in stages(case.program)])
    assert value_bytes(resumed) == value_bytes(record)


EDITED = """scenario "edits"
    horizon 10 h
input cap: L/h = 1 L/h
m:
    x: L = 5 L in [0 L, 8 L]
    mode: enum[A, B] = A
    flow f: this.x -> SINK
        request = 0.5 L/h
    e = event(amt: L):
        after 1 h:  @fixture
            this.x += amt
m.e.start(1 L)
record fixture: assumption "x"
"""


@pytest.mark.parametrize(
    ('target', 'value', 'why'),
    [
        ('m.x', 9.0, 'outside its range'),
        ('m.mode', 'C', 'takes a member of A, B'),
        ('m.e#0.amt', 3.0, 'a parameter or a built-in field'),
        ('cap', 3.0, 'a value of kind input'),
        ('m.f.request', 2.0, 'a value of kind capture'),
        ('m.x', 8.0, None),
    ],
)
def test_an_edit_obeys_the_rules_of_a_stored_value(target, value, why):
    model = compile_text(EDITED, UNITS)
    stop = door.run(model.program, model.configuration, (Breakpoint('m.e.step[0]'),)).edit(target, value)
    if why is None:  # 8 L are full, so the next litre goes past the range
        assert door.resume(model.program, stop).failure.detail('kind') == 'outside_range'
        return
    with pytest.raises(CheckpointError, match=why):
        door.resume(model.program, stop)


@pytest.mark.parametrize('budget', ['pieces', 'max_evaluations'])
def test_a_budget_that_the_core_does_not_keep_is_refused_by_name(budget):
    text = MOVING.format(how='when this.up >= 3 L:  @fixture\n            this.e.start()', more='').replace(
        'request = 1 L/h', 'request = formula(1 L/h * exp(-t / (3 h)))'
    )
    model = compile_text(text, UNITS)
    part = 'request' if budget == 'pieces' else 'numerics'
    small = replace(model.configuration, **{part: replace(getattr(model.configuration, part), **{budget: 5})})
    with pytest.raises(NotCovered, match='budget'):
        door.run(model.program, small)
    assert door.run(model.program, model.configuration).failure is None
