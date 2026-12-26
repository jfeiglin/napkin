"""Rates that read rates: the core answers where no rate depends on itself, and stops by name where one does."""

from __future__ import annotations

import math

import pytest

from napkin.model.compile import compile_text
from tests.engine.test_answers_the_core_must_give import ANSWERS, UNITS
from trial import door

HEAD = """scenario "rates that read rates"
    horizon 10 h
m:
    y: L = 0 L in [0 L,]
    z: L = 5 L in [0 L,]
"""


@pytest.mark.parametrize('name', ANSWERS)
def test_the_core_gives_the_answers_that_the_engine_does_not(name):
    answer = ANSWERS[name]
    model = compile_text(answer.text, UNITS)
    record = door.run(model.program, model.configuration)
    assert record.failure is None, record.failure
    (found,) = door.read(record, model.program, [answer.path], [answer.at])
    assert found.values[0] == pytest.approx(answer.value, rel=1e-8, abs=1e-9)


def test_a_rate_and_a_level_of_another_set_meet_in_one_request():
    """y' = z + y and z' = -y, from 0 and 5 L, so y'' = y' - y and y = 5 exp(t / 2) sin(w t) / w with w = sqrt(3) / 2.
    z is empty where w t = pi / 3, and y then keeps 5 exp(pi / (6 w))."""
    text = f"""{HEAD}    flow f: SOURCE -> this.y
        request = formula(this.z / (1 h) + this.g.actual_rate)
    flow g: this.z -> SINK
        request = formula(this.y / (1 h))
"""
    model = compile_text(text, UNITS)
    record = door.run(model.program, model.configuration)
    w = math.sqrt(3) / 2
    (y, z) = door.read(record, model.program, ['m.y', 'm.z'], [1, 10])
    assert y.values == pytest.approx(
        [5 * math.exp(0.5) * math.sin(w) / w, 5 * math.exp(math.pi / (6 * w))], rel=1e-7
    )
    assert z.values[1] == 0


@pytest.mark.parametrize(
    'flow',
    [
        'request = formula(1 L/h + 0.5 * this.f.actual_rate)',
        'request = 1 L/h\n        capacity = formula(1 L/h + 0.5 * this.f.actual_rate)',
        'request = formula(1 L/h + 0.5 * sum(this.y.inflow.flows.actual_rate))',
    ],
)
def test_a_rate_that_depends_on_itself_stops_the_run(flow):
    text = f'{HEAD}    flow f: SOURCE -> this.y\n        {flow}\n'
    model = compile_text(text, UNITS)
    assert door.run(model.program, model.configuration).failure.detail('kind') == 'rate_relation'
