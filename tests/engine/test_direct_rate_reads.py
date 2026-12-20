"""Reading a direct flow's actual rate uses its allocation, even inside a stock field."""

import math

import pytest

from napkin.engine import read
from napkin.engine.timeline import dumps, loads
from napkin.program.checkpoint import Breakpoint
from napkin.program.config import Configuration, Request
from napkin.session import Session
from tests.engine.test_rate_method_parity import FREE_METHODS, simulate

FEED_SOLVER = """    share = solver:
        solve_for:
            this.feed.actual_rate
"""


@pytest.mark.parametrize('method', FREE_METHODS)
def test_a_stock_reads_the_current_meter_allocation_at_each_settlement(method):
    source = """plant:
    water: L = 0 L
    flow meter: SOURCE -> SINK
        request = 1 L/h
        capacity = 3 L/h
    flow feed: SOURCE -> this.water
        request = formula(this.meter.actual_rate + 2 L/h)
"""
    if method in ('declared', 'moving_declared'):
        source += FEED_SOLVER
    source += """    raise_meter = event():
        after 1 h:
            this.meter.request = 2 L/h
        after 1 h:
            this.meter.request = 8 L/h
plant.raise_meter.start()
"""
    program, straight = simulate(source, method, 3)
    live = Session(
        program, Configuration(Request(3), method=method), [Breakpoint('plant.raise_meter.step[0]')]
    )
    checkpoint = live.advance()
    assert checkpoint.stop.t == 1
    restored = Session.restored(program, loads(dumps(checkpoint)))
    assert live.advance() is None
    assert restored.advance() is None
    paths = ['meter.request', 'meter.actual_rate', 'feed.request', 'feed.actual_rate', 'water']
    for record in (straight, live.record, restored.record):
        assert record.failure is None
        raw, meter, request, feed, water = read(
            record, program, [f'plant.{key}' for key in paths], [0, 1, 2, 3]
        )
        assert raw.values == (1, 2, 8, 8)
        assert meter.values == (1, 2, 3, 3)
        assert request.values == feed.values == (3, 4, 5, 5)
        assert water.values == pytest.approx((0, 3, 7, 12))


@pytest.mark.parametrize('method', [None, 'family', 'lines', 'sparse'])
def test_a_meter_chain_supplies_both_another_pipe_and_a_stock_through_an_alias(method):
    program, record = simulate(
        """plant:
    water: L = 0 L
    flow meter: SOURCE -> SINK
        request = 1 L/h
    flow relay: SOURCE -> SINK
        request = formula(this.meter.actual_rate + 1 L/h)
        capacity = 5 L/h
    amount = formula(this.relay.actual_rate)
    flow feed: SOURCE -> this.water
        request = 8 L/h
        capacity = formula(this.amount + 2 L/h)
""",
        method,
        1,
    )
    assert record.failure is None
    paths = ['relay.actual_rate', 'feed.capacity', 'feed.actual_rate', 'water']
    relay, cap, feed, water = read(record, program, [f'plant.{key}' for key in paths], [0, 1])
    assert relay.values == (2, 2)
    assert cap.values == feed.values == (4, 4)
    assert water.values == pytest.approx((0, 4))


@pytest.mark.parametrize('method', ['family', 'lines'])
def test_a_column_reads_each_rows_meter_in_the_current_allocation(method):
    program, record = simulate(
        """Plant:
    input rate: L/h = 1 L/h
    water: L = 0 L
    flow meter: SOURCE -> SINK
        request = this.rate
        capacity = 3 L/h
    flow feed: SOURCE -> this.water
        request = formula(this.meter.actual_rate + 2 L/h)
first: Plant
second: Plant
    rate = 8 L/h
""",
        method,
        1,
    )
    assert record.failure is None
    first, second = read(record, program, ['first.water', 'second.water'], [1])
    assert first.values == (3,)
    assert second.values == (5,)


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
        source += FEED_SOLVER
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


@pytest.mark.parametrize('method', [None, 'sparse', 'moving_declared'])
@pytest.mark.parametrize('slope', ['2 * t / (1 h) - 1', '1 - 2 * t / (1 h)'])
def test_a_meter_clips_to_both_limits_even_when_the_entire_bend_is_in_band(method, slope):
    """The request crosses zero and a 1e-10 ceiling. Clipping each raw reading gives
    4/9 h at the ceiling and a 1/18 h triangle, in either direction."""
    source = f"""plant:
    amplitude: L/h = 0.0000000009 L/h
    water: L = 0 L
    flow meter: SOURCE -> SINK
        request = formula(this.amplitude * ({slope}))
        capacity = 0.0000000001 L/h
    flow feed: SOURCE -> this.water
        request = formula(this.meter.actual_rate * 1000000000 + 2 L/h)
"""
    if method == 'moving_declared':
        source += FEED_SOLVER
    program, record = simulate(source, method, 1)
    assert record.failure is None
    # A cubic through samples on both sides of a bend can give nearly the right
    # amount over the hour while missing the delivered rate at the bend itself.
    bends = [at + offset for at in (4 / 9, 0.5, 5 / 9) for offset in (-1e-5, 0, 1e-5)]
    times = sorted([0, 0.1, 0.4, 0.47, 0.53, 0.6, 0.9, 1, *bends])
    paths = ['meter.request', 'meter.actual_rate', 'feed.actual_rate', 'water']
    raw, meter, feed, water = read(record, program, [f'plant.{key}' for key in paths], times)
    expected = [max(0, min(1e-10, value)) for value in raw.values]
    assert water.values[-1] == pytest.approx(2 + 0.1 * (4 / 9 + 1 / 36), abs=1e-8)
    assert meter.values == pytest.approx(expected, abs=1e-24)
    assert feed.values == pytest.approx([2 + 1e9 * rate for rate in expected], abs=1e-7)


@pytest.mark.parametrize('method', ['sparse', 'moving_declared'])
@pytest.mark.parametrize('capped', [True, False])
def test_an_ordinary_capacity_contact_keeps_the_incoming_stock_field(method, capped):
    source = """plant:
    water: L = 0 L
    flow meter: SOURCE -> SINK
        request = 1 L/h
"""
    if capped:
        source += '        capacity = 1.4 L/h\n'
    source += """    flow feed: SOURCE -> this.water
        request = formula(this.meter.actual_rate)
"""
    if method == 'moving_declared':
        source += FEED_SOLVER
    source += """    install = event():
        after 0 h:
            this.meter.request = formula(1 L/h + t * (1 L/h/h))
plant.install.start()
"""
    program, record = simulate(source, method, 1)
    assert record.failure is None
    times = [0, 0.3, 0.4, 0.45, 0.9, 1]
    paths = ['plant.meter.actual_rate', 'plant.feed.actual_rate', 'plant.water']
    meter, feed, water = read(record, program, paths, times)
    expected = [min(1.4, 1 + t) if capped else 1 + t for t in times]
    assert meter.values == pytest.approx(expected, abs=1e-13)
    assert feed.values == pytest.approx(expected, abs=1e-13)
    assert water.values[-1] == pytest.approx(1.32 if capped else 1.5, abs=1e-13)
