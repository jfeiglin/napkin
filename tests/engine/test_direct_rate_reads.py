"""Reading a direct flow's actual rate uses its allocation, even inside a stock field."""

import math

import pytest

from napkin.engine import read
from tests.engine.test_rate_method_parity import FREE_METHODS, simulate


@pytest.mark.parametrize('method', FREE_METHODS)
@pytest.mark.parametrize('setting', ['request', 'capacity'])
def test_inside_the_band_a_reader_of_a_meter_sees_zero(method, setting):
    settings = {'request': '3 L/h', 'capacity': '3 L/h', setting: '-0.000000001 L/h'}
    source = """plant:
    water: L = 0 L
    flow meter: SOURCE -> SINK
        request = {request}
        capacity = {capacity}
    flow feed: SOURCE -> this.water
        request = formula(this.meter.actual_rate * 1000000000 + 2 L/h)
""".format(**settings)
    if method in ('declared', 'moving_declared'):
        source += """    share = solver:
        solve_for:
            this.feed.actual_rate
"""
    program, record = simulate(source, method, 2)
    assert record.failure is None
    paths = [f'meter.{setting}', 'meter.actual_rate', 'feed.request', 'feed.actual_rate', 'water']
    raw, meter, request, feed, water = read(record, program, [f'plant.{key}' for key in paths], [0, 1, 2])
    assert raw.values == (-1e-9,) * 3
    assert meter.values == (0,) * 3
    assert request.values == feed.values == (2,) * 3
    assert water.values == pytest.approx((0, 2, 4))


def compartment(method, amount, coefficient):
    source = f"""plant:
    water: L = 1 L
    flow meter: SOURCE -> SINK
        request = {amount}
    flow drain: this.water -> SINK
        request = formula(({coefficient}) * this.water / (1 L))
"""
    if method == 'moving_declared':
        source += """    share = solver:
        solve_for:
            this.drain.actual_rate
"""
    return simulate(source, method, 1)


def test_a_compartment_reads_the_allocation_of_an_uncapped_meter():
    program, record = compartment(None, '-0.000000001 L/h', 'this.meter.actual_rate * 1000000000 + 2 L/h')
    assert record.failure is None
    (water,) = read(record, program, ['plant.water'], [0, 0.5, 1])
    assert water.values == pytest.approx((1, math.exp(-1), math.exp(-2)))


@pytest.mark.parametrize('setting', ['request', 'capacity'])
def test_a_sampled_meter_splits_its_rate_history_where_clipping_starts(setting):
    settings = {
        'request': '5 L/h',
        'capacity': '5 L/h',
        setting: 'formula(this.amplitude * (1 - 2 * t / (1 h)))',
    }
    program, record = simulate(
        """plant:
    amplitude: L/h = 0.0000000009 L/h
    flow meter: SOURCE -> SINK
        request = {request}
        capacity = {capacity}
""".format(**settings),
        'sparse',
        1,
    )
    assert record.failure is None
    times = [0, 0.25, 0.5, 0.55, 0.75, 1]
    raw, rate = read(record, program, [f'plant.meter.{setting}', 'plant.meter.actual_rate'], times)
    assert raw.values == pytest.approx([9e-10 * (1 - 2 * t) for t in times], abs=1e-24)
    assert rate.values == pytest.approx([9e-10, 4.5e-10, 0, 0, 0, 0], abs=1e-24)
