"""A rate becomes available only after a successful first settling."""

import pytest

from napkin.engine import read
from napkin.program.record import Unavailable
from tests.engine.test_rate_method_parity import FREE_METHODS, FREE_SOLVER, HELD, simulate

METER = """    flow meter: SOURCE -> SINK
        request = 2 L/h
"""


@pytest.mark.parametrize('method', FREE_METHODS)
@pytest.mark.parametrize('meter_first', [False, True])
@pytest.mark.parametrize('stocked', [False, True])
def test_another_invalid_flow_leaves_no_partial_first_allocation(method, meter_first, stocked):
    drain = f"""    flow drain: {'this.water' if stocked else 'SOURCE'} -> SINK
        request = -1 L/h
"""
    source = 'plant:\n    water: L = 1 L in [0 L,]\n' + (METER + drain if meter_first else drain + METER)
    if method in ('declared', 'moving_declared'):
        source += FREE_SOLVER
    program, record = simulate(source, method, 1)
    assert record.failure.detail('kind') == 'bad_setting'
    assert record.end == record.failure.t == 0
    paths = ['meter.request', 'drain.request', 'meter.actual_rate', 'drain.actual_rate']
    meter, drain, *rates = read(record, program, [f'plant.{name}' for name in paths], [0])
    assert meter.values == (2,)
    assert drain.values == (-1,)
    assert all(isinstance(rate.values[0], Unavailable) for rate in rates)


@pytest.mark.parametrize('method', HELD)
@pytest.mark.parametrize('overwrite', [False, True])
def test_a_stocked_flow_must_settle_before_the_first_stage_or_step(method, overwrite):
    source = """plant:
    water: L = 1 L
    flow drain: this.water -> SINK
        request = -1 L/h
"""
    if overwrite:
        source += """    change = event():
        after 0 h:
            this.drain.request = 1 L/h
plant.change.start()
"""
    program, record = simulate(source, method, 1 if overwrite else 0)
    assert record.failure is not None and record.failure.detail('kind') == 'bad_setting'
    assert record.end == record.failure.t == 0
    request, rate = read(record, program, ['plant.drain.request', 'plant.drain.actual_rate'], [0])
    assert request.values == (-1,)
    assert isinstance(rate.values[0], Unavailable)


@pytest.mark.parametrize('method', FREE_METHODS)
def test_a_failed_second_settling_at_zero_keeps_the_first_allocation(method):
    source = (
        'plant:\n'
        + METER
        + """    flow other: SOURCE -> SINK
        request = 3 L/h
    change = event():
        after 0 h:
            this.meter.request = 4 L/h
            this.other.request = -1 L/h
"""
    )
    if method in ('declared', 'moving_declared'):
        source += FREE_SOLVER
    program, record = simulate(source + 'plant.change.start()\n', method, 1)
    assert record.failure.detail('kind') == 'bad_setting'
    assert record.end == record.failure.t == 0
    request, meter, other = read(
        record, program, ['plant.meter.request', 'plant.meter.actual_rate', 'plant.other.actual_rate'], [0]
    )
    assert request.values == (4,)
    assert meter.values == (2,)
    assert other.values == (3,)


@pytest.mark.parametrize('method', HELD)
def test_a_failed_stage_at_zero_keeps_the_prior_stocked_rate_before_any_step(method):
    program, record = simulate(
        """plant:
    water: L = 1 L
    flow drain: this.water -> SINK
        request = 2 L/h
    change = event():
        after 0 h:
            this.drain.request = -1 L/h
plant.change.start()
""",
        method,
        0,
    )
    assert record.failure is not None and record.failure.detail('kind') == 'bad_setting'
    request, rate = read(record, program, ['plant.drain.request', 'plant.drain.actual_rate'], [0])
    assert request.values == (-1,)
    assert rate.values == (2,)
