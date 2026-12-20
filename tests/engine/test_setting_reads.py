"""The order of setting reads, and which values are checked, clipped and recorded."""

import numpy as np
import pytest

from napkin.engine import read
from napkin.engine.timeline import Plan, Run
from napkin.engine.timeline.family import Columns
from napkin.model.compile import compile_text
from napkin.program.config import Configuration, Request
from tests.engine.test_rate_method_parity import UNITS, simulate

DECLARED = ('declared', 'moving_declared')
NETWORKS = ('lines', 'sparse', *DECLARED)
SOLVER = """    share = solver:
        solve_for:
            this.feed.actual_rate
"""


@pytest.mark.parametrize('method', DECLARED)
def test_a_solve_reads_the_endpoint_again_after_a_stage(method):
    program, record = simulate(
        """plant:
    water: L = 10 L in [0,]
    flow feed: SOURCE -> this.water
        request = 8 L/h
"""
        + SOLVER
        + """    change = event():
        after 1 h:
            this.water.inflow.capacity = 3 L/h
plant.change.start()
""",
        method,
        2,
    )
    assert record.failure is None
    rate, stock = read(record, program, ['plant.feed.actual_rate', 'plant.water'], [0, 1, 2])
    assert rate.values == (8, 3, 3)
    assert stock.values == pytest.approx((10, 18, 21))


@pytest.mark.parametrize('method', NETWORKS)
def test_a_bad_capacity_precedes_an_unreadable_endpoint_on_a_lazy_read(method):
    text = """plant:
    divisor: h = 0 h
    water: L = 10 L in [0,]
        inflow.request = formula(1 L / this.divisor)
    flow feed: SOURCE -> this.water
        request = 8 L/h
        capacity = -1 L/h
"""
    _, record = simulate(text + (SOLVER if method in DECLARED else ''), method, 1)
    assert record.failure.t == 0
    assert record.failure.detail('kind') == ('evaluation' if method == 'sparse' else 'bad_setting')


@pytest.mark.parametrize('method', ('family', *NETWORKS))
def test_a_bad_request_precedes_an_unreadable_capacity_on_a_lazy_read(method):
    text = """plant:
    divisor: h = 0 h
    water: L = 10 L in [0,]
    flow feed: SOURCE -> this.water
        request = -1 L/h
        capacity = formula(1 L / this.divisor)
"""
    _, record = simulate(text + (SOLVER if method in DECLARED else ''), method, 1)
    assert record.failure.t == 0
    together = method in ('family', 'sparse')
    assert record.failure.detail('kind') == ('evaluation' if together else 'bad_setting')


def test_family_records_the_raw_columns_in_one_read_before_clipping(monkeypatch):
    calls = []
    original = Columns.at

    def counted(self, names, t):
        calls.append((tuple(names), t))
        return original(self, names, t)

    monkeypatch.setattr(Columns, 'at', counted)
    program, record = simulate(
        """plant:
    water: L = 10 L in [0,]
    flow feed: SOURCE -> this.water
        request = formula(8 L/h)
        capacity = formula(3 L/h)
""",
        'family',
        1,
    )
    assert record.failure is None
    columns = ('plant.feed.request', 'plant.feed.capacity')
    assert calls == [(columns, 0)]
    request, capacity, rate = read(record, program, [*columns, 'plant.feed.actual_rate'], [0, 1])
    assert request.values == (8, 8)
    assert capacity.values == rate.values == (3, 3)


@pytest.mark.parametrize('method', NETWORKS)
def test_a_signed_route_is_limited_in_the_reverse_direction(method):
    text = """plant:
    water: L = 10 L in [0,]
    other: L = 10 L in [0,]
    flow feed: this.water <-> this.other
        request = -8 L/h
        capacity = 3 L/h
"""
    program, record = simulate(text + (SOLVER if method in DECLARED else ''), method, 2)
    assert record.failure is None
    request, rate, stock = read(
        record, program, ['plant.feed.request', 'plant.feed.actual_rate', 'plant.water'], [0, 2]
    )
    assert request.values == (-8, -8)
    assert rate.values == (-3, -3)
    assert stock.values == pytest.approx((10, 16))


def test_a_probe_past_the_switch_checks_the_authored_request_and_capacity():
    program = compile_text(
        """plant:
    water: L = 10 L in [0,]
    flow feed: SOURCE -> this.water
        request = formula((this.water - 3 L) / (1 h) if this.water > 3 L else 0 L/h)
        capacity = formula((this.water - 3 L) / (2 h) if this.water > 3 L else 0 L/h)
""",
        UNITS,
    ).program
    machine = Run(Plan.of(program, Configuration(Request(0.1), method='sparse')))
    assert machine.run().failure is None
    way = machine.ways.instance_of('plant.feed')
    # A probe at 2 L continues the held branch through the switch at 3 L.
    y = np.array([2.0])
    for accepted in (False, True):
        assert tuple(way.settings(0.1, y)[:2]) == (-1, -0.5)
        asked = way.asked(0.1, y, accepted=accepted)
        assert asked.request[0] == asked.capacity[0] == 0
        assert way.below


@pytest.mark.parametrize('method', NETWORKS)
def test_one_allocation_publishes_signed_rates_legs_and_totals(method):
    text = """plant:
    water: L = 10 L in [0,]
    other: L = 10 L in [0,]
    flow feed: this.water <-> this.other
        request = -8 L/h
        capacity = 3 L/h
    flow refill: SOURCE -> this.water
        request = 2 L/h
"""
    program = compile_text(text + (SOLVER if method in DECLARED else ''), UNITS).program
    machine = Run(Plan.of(program, Configuration(Request(1), method=method)))
    record = machine.run()
    assert record.failure is None
    # The reverse leg and the refill both enter water. The signed rate is never added to the total.
    expected = {
        'plant.feed.actual_rate': -3,
        'plant.feed.forward.actual_rate': 0,
        'plant.feed.backward.actual_rate': 3,
        'plant.refill.actual_rate': 2,
        'plant.water.inflow.actual_rate': 5,
        'plant.other.outflow.actual_rate': 3,
    }
    assert {name: machine.published[name] for name in expected} == expected
    water, other = read(record, program, ['plant.water', 'plant.other'], [1])
    assert water.values + other.values == pytest.approx((15, 7))
