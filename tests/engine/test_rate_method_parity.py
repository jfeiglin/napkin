"""The method chosen for a flow must preserve the request, its sign and the stock bounds."""

import math

import numpy as np
import pytest
from scipy.linalg import expm

from napkin.engine import read, run
from napkin.engine.failures import SimulationError
from napkin.engine.numerics import REQUEST_MOST
from napkin.engine.requests import requests, zero_or_more
from napkin.engine.timeline import Plan, Run
from napkin.model.compile import compile_text
from napkin.program.config import Configuration, Request

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}
HELD = (None, 'family', 'lines', 'component', 'sparse')
MOVING = (None, 'component', 'sparse')


def simulate(text, method, horizon):
    program = compile_text(text, UNITS).program
    return program, run(program, Configuration(Request(horizon), method=method))


@pytest.mark.parametrize('value', [math.nan, math.inf, -math.inf])
def test_a_capacity_may_be_unlimited_but_a_request_must_be_finite(value):
    def within(k, number):
        pytest.fail('A nonfinite setting cannot be inside the band of zero')

    with pytest.raises(SimulationError) as flow:
        requests([value], 0, ['fill'], accepted=True, within=within)
    with pytest.raises(SimulationError) as end:
        zero_or_more([value], 0, ['inflow.request'], within=within, upper=REQUEST_MOST)
    assert flow.value.kind == end.value.kind == 'bad_setting'
    if value == math.inf:
        assert zero_or_more([value], 0, ['fill.capacity'], within=within)[0] == math.inf
    else:
        with pytest.raises(SimulationError) as capacity:
            zero_or_more([value], 0, ['fill.capacity'], within=within)
        assert capacity.value.kind == 'bad_setting'


@pytest.mark.parametrize('method', HELD)
@pytest.mark.parametrize(('ask', 'scale', 'fails'), [('-0.0009', 1, True), ('-0.0009', 1000000, False)])
def test_a_capacity_cannot_change_the_band_of_a_request(method, ask, scale, fails):
    program, record = simulate(
        f"""plant:
    water: L = 1 L in [0,]
    ask: L/h = {ask} L/h scale {scale} L/h
    cap: L/h = 1 L/h scale 1000000 L/h
    flow drain: this.water -> SINK
        request = formula(this.ask)
        capacity = formula(this.cap)
""",
        method,
        1,
    )
    if fails:
        assert record.failure is not None and record.failure.detail('kind') == 'bad_setting'
        assert record.failure.t == 0
    else:
        assert record.failure is None
        request, capacity, rate = read(
            record,
            program,
            ['plant.drain.request', 'plant.drain.capacity', 'plant.drain.actual_rate'],
            [0, 1],
        )
        assert request.values == (float(ask),) * 2
        assert capacity.values == (1, 1)
        assert rate.values == (0, 0)


FREE_METHODS = (None, 'family', 'lines', 'sparse', 'declared', 'moving_declared')
FREE_SOLVER = """    plan = solver:
        solve_for:
            this.meter.actual_rate
        constraints:
            this.meter.actual_rate <= 3 L/h
"""


def free_pipe(method, request, capacity):
    text = f"""plant:
    flow meter: SOURCE -> SINK
        request = {request}
        capacity = {capacity}
"""
    if method in ('declared', 'moving_declared'):
        text += FREE_SOLVER
    return compile_text(text, UNITS).program


@pytest.mark.parametrize('method', FREE_METHODS)
@pytest.mark.parametrize(('ask', 'cap'), [(-1, 2), (2, -1)])
def test_the_known_split_on_signed_free_pipe_settings(method, ask, cap):
    program = free_pipe(method, f'{ask} L/h', f'{cap} L/h')
    record = run(program, Configuration(Request(1), method=method))
    declared = method in ('declared', 'moving_declared')
    if declared and cap < 0:
        assert record.failure is not None and record.failure.detail('kind') == 'bad_setting'
        assert record.failure.t == 0
        return
    assert record.failure is None
    (rate,) = read(record, program, ['plant.meter.actual_rate'], [0, 1])
    assert rate.values == ((0, 0) if declared else (-1, -1))


@pytest.mark.parametrize('method', MOVING)
@pytest.mark.parametrize('bounds', ['', ' in [-4 L,]'])
def test_a_driver_on_a_line_can_cross_zero_inside_a_compartment_segment(method, bounds):
    """A positive coefficient times a negative driver cannot be a directed inflow."""
    program, record = simulate(
        f"""plant:
    driver: L = 2 L{bounds}
    water: L = 0 L in [0,]
    flow drain: this.driver -> SINK
        request = 1 L/h
    flow fill: SOURCE -> this.water
        request = formula(this.driver / (1 h))
""",
        method,
        5,
    )
    assert record.failure is not None and record.failure.detail('kind') == 'bad_setting'
    assert record.failure.t == pytest.approx(2 + 1e-9, abs=1e-8)
    (water,) = read(record, program, ['plant.water'], [1, 2])
    assert water.values == pytest.approx([1.5, 2])


@pytest.mark.parametrize('method', MOVING)
def test_a_small_outward_rate_does_not_prove_a_positive_compartment(method):
    program, record = simulate(
        """plant:
    water: L = 1 L in [0,] scale 100000000 L
    flow drain: this.water -> SINK
        request = formula(0.009 L/h + this.water / (100 h))
""",
        method,
        240,
    )
    assert record.failure is None
    water, rate = read(record, program, ['plant.water', 'plant.drain.actual_rate'], [120, 240])
    assert water.values == (0, 0)
    assert rate.values == (0, 0)


@pytest.mark.parametrize('initial', [100000, 70000])
def test_a_large_source_column_preserves_equilibrium_and_approach_to_it(initial):
    text = f"""plant:
    water: L = {initial} L in [0,]
    flow supply: SOURCE -> this.water
        request = 100000 L/h
    flow drain: this.water -> SINK
        request = formula(this.water / (1 h))
"""
    times = [0, 0.5, 1]
    expected = [100000 + (initial - 100000) * math.exp(-t) for t in times]
    for method in ('component', 'sparse'):
        program, record = simulate(text, method, 1)
        assert record.failure is None
        water, rate = read(record, program, ['plant.water', 'plant.drain.actual_rate'], times)
        for values in (water.values, rate.values):
            assert values == pytest.approx(expected, rel=1e-8)
            if initial == 100000:
                assert values == tuple(expected)


@pytest.mark.parametrize('duration', [1, 10**12])
def test_a_long_compartment_step_preserves_both_levels_and_integrated_flows(duration):
    """Rescale all rates and the horizon together. Both runs have the same solution."""
    program = compile_text(
        f"""plant:
    a: L = 1 L in [0,]
    b: L = 0 L in [0,]
    flow fill: SOURCE -> this.a
        request = formula(1 L / ({duration} h))
    flow ab: this.a -> this.b
        request = formula(this.a / ({duration} h))
    flow ba: this.b -> this.a
        request = formula(this.b / ({duration} h))
    flow drain: this.b -> SINK
        request = formula(this.b / ({duration} h))
""",
        UNITS,
    ).program
    machine = Run(Plan.of(program, Configuration(Request(duration), method='component')))
    record = machine.run()
    assert record.failure is None
    a, b = read(record, program, ['plant.a', 'plant.b'], [duration])
    matrix = np.array([[-1, 1, 1], [1, -2, 0], [0, 0, 0]])
    expected = expm(matrix) @ [1, 0, 1]
    assert (a.values[0], b.values[0]) == pytest.approx(expected[:-1], rel=1e-9)
    drain = 2 - expected[0] - expected[1]
    way = machine.ways.instance_of('plant.ab')
    for name, amount in [('plant.ab', expected[1] + 2 * drain), ('plant.ba', drain), ('plant.drain', drain)]:
        assert way.transferred(name, duration) == pytest.approx(amount, rel=1e-9)


@pytest.mark.parametrize('method', (*MOVING, 'moving_declared'))
@pytest.mark.parametrize('setting', ['request', 'capacity'])
@pytest.mark.parametrize('test', ['t >= 24 h', 'this.gate', 'this.opened'])
def test_a_clock_switch_has_the_same_rate_behind_boolean_formulas(method, setting, test):
    request = '' if setting == 'request' else 'request = 9 L/h\n        '
    text = f"""plant:
    gate = formula(t >= 24 h)
    before = formula(t < 24 h)
    opened = formula(this.gate and not this.before)
    water: L = 0 L in [0,]
    flow fill: SOURCE -> this.water
        {request}{setting} = formula(8 L/h if {test} else 1 L/h)
"""
    if method == 'moving_declared':
        text += """owner:
    share = solver:
        inputs:
            pipe = plant.fill
        solve_for:
            pipe.actual_rate
"""
    program, record = simulate(text, method, 48)
    assert record.failure is None
    assert not tuple(record.entries('rate_unresolved'))
    water, rate = read(record, program, ['plant.water', 'plant.fill.actual_rate'], [12, 24, 36, 48])
    assert water.values == pytest.approx([12, 24, 120, 216])
    assert rate.values == pytest.approx([1, 8, 8, 8])


@pytest.mark.parametrize('drain', ['0 L/h', 'formula(this.outlet / (1 h))'])
def test_a_constant_feed_stops_on_the_same_bound_with_a_moving_outlet(drain):
    """The feed empties at 2 h in both closed forms. The outlet then receives nothing."""
    program, record = simulate(
        f"""plant:
    feed: L = 2 L in [0,]
    outlet: L = 0 L in [0,]
    flow supply: this.feed -> this.outlet
        request = 1 L/h
    flow drain: this.outlet -> SINK
        request = {drain}
""",
        'component',
        3,
    )
    assert record.failure is None
    times = (1, 2, 3)
    feed, outlet = read(record, program, ['plant.feed', 'plant.outlet'], times)
    assert feed.values == pytest.approx((1, 0, 0))
    expected = (
        (1, 2, 2)
        if drain == '0 L/h'
        else (
            1 - math.exp(-1),
            1 - math.exp(-2),
            (1 - math.exp(-2)) * math.exp(-1),
        )
    )
    assert outlet.values == pytest.approx(expected)


@pytest.mark.parametrize('method', ['lines', 'component', 'sparse', 'declared', 'moving_declared'])
@pytest.mark.parametrize('capacity', [5, 7])
def test_a_capped_connection_among_uncapped_ones_keeps_both_endpoint_limits(method, capacity):
    text = f"""plant:
    water: L = 10 L in [0,]
        inflow.request = 2 L/h
        inflow.capacity = 6 L/h
        outflow.request = 4 L/h
        outflow.capacity = 9 L/h
    flow drain: this.water -> SINK
        request = 0 L/h
    flow feed: SOURCE -> this.water
        request = 8 L/h
        capacity = {capacity} L/h
"""
    if method in ('declared', 'moving_declared'):
        text += """    share = solver:
        solve_for:
            this.feed.actual_rate
            this.drain.actual_rate
"""
    program, record = simulate(text, method, 1)
    assert record.failure is None
    feed, drain, water = read(
        record, program, ['plant.feed.actual_rate', 'plant.drain.actual_rate', 'plant.water'], [0, 1]
    )
    incoming = min(capacity, 6)
    assert feed.values == pytest.approx([incoming, incoming])
    assert drain.values == pytest.approx([4, 4])
    assert water.values == pytest.approx([10, 10 + incoming - 4])
