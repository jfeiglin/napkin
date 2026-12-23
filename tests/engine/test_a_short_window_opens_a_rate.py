"""A condition that opens a rate for a short time is found, however short that time is.

The condition is a curve in the time, `(t - 1.2503 h)² < (w / 2)²`, so it is true for `w` hours about
1.2503 h and false at each other time, and its two changes are between two reads of a step. Outside the
window the rate holds and nothing that it reads moves. The segment there is still no line to the
horizon (`Sparse._line`): a line has no guard of its rates (`rate_guard`), and its reads of the
condition are half an hour apart.

The rate is 10 L/h in the window and 0 L/h outside it, so the level at the end is `10 w` L.

A window over a level has no such proof. The steps of the solver find one of 0.1 h, and a shorter one
can pass between two reads (docs/audit/README.md, 3.2).
"""

import pytest

from napkin.engine import read
from napkin.engine.timeline.record import key_of
from napkin.model.compile import compile_text
from tests.engine.differential import name_of, records

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}
HEAD = 'scenario "A short window"\n    horizon 2 h\nyard:\n    water: L = 0 L scale 1 L\n'
RATE = '10 L/h if {open} else 0 L/h'
SHAPES = {
    'a request': f"""    flow fill: SOURCE -> this.water
        request = formula({RATE})
""",
    'a capacity': f"""    flow fill: SOURCE -> this.water
        request = 20 L/h
        capacity = formula({RATE})
""",
    'a request that names the condition': f"""    is_open = formula({{open}})
    flow fill: SOURCE -> this.water
        request = formula({RATE.format(open='this.is_open')})
""",
    'a request that reads the rate of a flow with no stock': f"""    flow meter: SOURCE -> SINK
        request = formula({RATE})
        capacity = 1000 L/h
    flow fill: SOURCE -> this.water
        request = formula(this.meter.actual_rate)
""",
}
OVER_A_LEVEL = f"""    clock: L = 0 L scale 1 L
    flow tick: SOURCE -> this.clock
        request = 1 L/h
    flow fill: SOURCE -> this.water
        request = formula({RATE})
"""


def levels(shape, width, unit, reads):
    """The level at the end on each method that can hold the set."""
    opened = (
        f'({reads} - 1.2503 {unit}) * ({reads} - 1.2503 {unit}) < {(width / 2) ** 2:.12f} {unit} * (1 {unit})'
    )
    model = compile_text(HEAD + shape.format(open=opened), UNITS)
    key = key_of(model.program, 'yard.water')
    for method, record in records(model.program, model.configuration).items():
        assert record.failure is None, name_of(method)
        (found,) = read(record, model.program, [key], [2.0])
        yield name_of(method), found.values[0]


@pytest.mark.parametrize('width', [0.4, 0.1, 0.01, 0.001])
@pytest.mark.parametrize('shape', SHAPES)
def test_a_window_of_the_time_of_any_length_opens_the_rate(shape, width):
    for method, level in levels(SHAPES[shape], width, 'h', 't'):
        assert level == pytest.approx(10 * width, abs=1e-7), method


@pytest.mark.parametrize('width', [0.4, 0.1])
def test_a_window_of_a_level_opens_the_rate(width):
    for method, level in levels(OVER_A_LEVEL, width, 'L', 'this.clock'):
        assert level == pytest.approx(10 * width, abs=1e-6), method
