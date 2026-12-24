"""The engine against the judge (`tests/reference/judge.py`, `judged`) on programs that the exact mode of the
reference does not cover: a level that feeds back on its own rate, limits that move, a moving order.

`disagreements` (`tests/engine/differential.py`) adds the error that the judge estimates of itself to what a
comparison allows. `SEEDS` are random programs that the exact mode refuses. They are the ones that the
judge answers in a few seconds.

`KNOWN` holds today's disagreements, each with the arithmetic that shows which answer is right. Each is a
strict xfail: the repair of the engine deletes its row.
"""

import pytest

from napkin.engine import run
from napkin.engine.timeline.record import key_of
from napkin.model.compile import compile_text
from tests.engine.differential import answer, disagreements
from tests.engine.random_programs import random_program
from tests.reference.judge import judged

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}
SEEDS = (6, 9, 11, 101, 130, 134)
DECAY = """scenario "c"
    horizon 4 h
plant:
    s: L = 20 L in [0 L,]
    flow f: this.s -> SINK
        request = formula(this.s / ({hours} h))
"""
KNOWN = {
    # The source has 0.5 L/h for f, which asks 2 L/h, and g, which asks 2 (t - 1.2)^2 L/h. They share it in
    # proportion: f gets 0.5 / (1 + (t - 1.2)^2) L/h, so 0.4 L/h at 0.7 h.
    'the rates of two flows that share a constant total': (
        """scenario "c"
    horizon 1 h
plant:
    s: L = 9 L in [0 L,]
        outflow.capacity = 0.5 L/h
    flow f: this.s -> SINK
        request = 2 L/h
    flow g: this.s -> SINK
        request = formula(((t - 1.2 h) / (1 h)) * ((t - 1.2 h) / (1 h)) * (2 L/h))
""",
        'plant.f.actual_rate',
        0.7,
        0.4,
    ),
    # a gets 3 L/h until it holds 4 L at 1 h, as b does. Then each gets 1.5 L/h: 4 + 9 * 1.5 L at 10 h.
    'an order by a level that moves': (
        """scenario "c"
    horizon 10 h
Tank:
    s: L = 4 L in [0 L,]
    flow fill: plant.w -> this.s
        request = 100 L/h
a: Tank
    s = 1 L
b: Tank
plant:
    w: L = 100 L in [0 L,]
        outflow.capacity = 3 L/h
        outflow.allocation = priority(Tank.instances.by(s).fill)
""",
        'a.s',
        10.0,
        17.5,
    ),
}


def compiled(text):
    return compile_text(text, UNITS)


def test_the_judge_gives_its_error_to_the_comparison():
    """A run with another time constant disagrees, and the run of the same program agrees."""
    model, other = compiled(DECAY.format(hours=2)), compiled(DECAY.format(hours=2.001))
    found = judged(model.program, model.configuration)
    keys, times = [key_of(model.program, 'plant.s')], [1.0, 3.0]
    known = answer(found, model.program)
    assert known.name == 'the judge'
    assert known.late == found.late
    assert 0 < max(known.error(keys, times)[keys[0]]) < 1e-9
    for made, agrees in ((model, True), (other, False)):
        record = run(made.program, made.configuration)
        assert (not disagreements(record, found, model.program, model.configuration, keys, times)) is agrees


@pytest.mark.parametrize('seed', SEEDS)
def test_the_engine_agrees_with_the_judge_on_a_program_that_the_exact_mode_refuses(seed):
    drawn = random_program(seed)
    found = judged(drawn.program, drawn.configuration)
    assert not found.exact
    record = run(drawn.program, drawn.configuration)
    keys = (*drawn.keys, *drawn.settings)
    times = [float(time) + 1e-5 for time in drawn.times[:-1]]
    assert disagreements(record, found, drawn.program, drawn.configuration, keys, times) == []


@pytest.mark.parametrize('name', KNOWN)
def test_the_judge_gives_the_value_worked_by_hand(name):
    text, path, time, value = KNOWN[name]
    model = compiled(text)
    key = key_of(model.program, path)
    (found,) = judged(model.program, model.configuration).values([key], [time])[key]
    assert float(found) == pytest.approx(value, abs=1e-9)


@pytest.mark.xfail(strict=True, reason='a fault of the engine (KNOWN)')
@pytest.mark.parametrize('name', KNOWN)
def test_the_engine_gives_the_value_worked_by_hand(name):
    text, path, time, _ = KNOWN[name]
    model = compiled(text)
    record, found = run(model.program, model.configuration), judged(model.program, model.configuration)
    assert (
        disagreements(
            record, found, model.program, model.configuration, [key_of(model.program, path)], [time]
        )
        == []
    )
