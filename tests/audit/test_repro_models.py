"""The models of the audit of December 2026 whose right answers are closed forms: sharing (D1, rule E),
the level of a stock (D2), a stock on its bound between moving rates (3.3, D15) and a stock that
leaves its bound at a tangent (4.3).

Each model runs with the method that the plan chooses. A test that fails today is a strict xfail that
names the section of the audit and the package of the repair that changes its answer.
"""

import math

import pytest

from tests.audit.repro import CLOSE, message, ran, values

# Rates that local sharing gives as constants: right to roundoff.
EXACT = {'rel': 1e-12, 'abs': 1e-12}


def xfail(reason):
    return pytest.mark.xfail(strict=True, reason=reason)


@xfail('audit 4.1; package E2')
def test_a_queue_and_a_rival_share_the_inflow_capacity_of_their_sink():
    """slide.scn (D1, rule E). The queue is empty, so from_queue gets what fill brings in, 1 L/h. The
    inflow capacity of the sink, 2 L/h, gives the rest to the rival: 1 L/h, below its request of
    1.5 L/h."""
    program, record = ran('slide')
    assert record.failure is None, message(record)
    for path in ('queue.fill.actual_rate', 'sink.from_queue.actual_rate', 'sink.rival.actual_rate'):
        assert values(program, record, path, [0, 1]) == pytest.approx([1, 1], **EXACT), path
    assert values(program, record, 'queue.stock', [1, 2]) == pytest.approx([0, 0], **EXACT)
    assert values(program, record, 'sink.stock', [1, 2]) == pytest.approx([2, 4], **EXACT)


@pytest.mark.parametrize(
    'name', ['order_one_tank', pytest.param('order_two_tanks', marks=xfail('audit 4.4; package E2'))]
)
def test_two_flows_share_an_outflow_capacity_by_the_room_of_a_full_tank(name):
    """D1, rule E. tanks.y is full: its room is what g takes out, 1 L/h, and y splits it in proportion
    to the requests of k (5 L/h) and f2 (1 L/h), so f2 gets 1/6 L/h. The outflow capacity of src.s,
    1 L/h, gives the rest to f1: 5/6 L/h. A second full tank behind the first passes the same 1 L/h,
    so the answer is the same."""
    program, record = ran(name)
    assert record.failure is None, message(record)
    assert values(program, record, 'src.f1.actual_rate', [0, 1]) == pytest.approx([5 / 6, 5 / 6], **EXACT)
    assert values(program, record, 'src.f2.actual_rate', [0, 1]) == pytest.approx([1 / 6, 1 / 6], **EXACT)


@xfail('audit 3.7; package D2b')
def test_a_stock_held_on_its_bound_reads_its_bound():
    """tier.scn. pool.stock is declared in [0 L,] and is empty for the whole run: it reads 0 L, not a
    residue below its bound that grows with time."""
    program, record = ran('tier')
    assert record.failure is None, message(record)
    assert values(program, record, 'pool.stock', [1, 10, 100]) == [0, 0, 0]


@xfail('audit 4.4; package E2')
def test_claims_that_share_no_endpoint_are_served_by_their_own_endpoints():
    """tier.scn (D1, rule E). The empty pool splits what supply brings in, 1 L/h, in proportion to the
    requests of rival and of the leg burn of make: 1/2 L/h each. make moves its legs at one served
    fraction, the least offer of its endpoints: 1/2. The empty stock `made` passes what take brings in
    to ship: 1/2 L/h. No served fraction is made equal across the claims (rule T goes)."""
    program, record = ran('tier')
    assert record.failure is None, message(record)
    for path in ('pool.rival.actual_rate', 'line.make.served_fraction', 'line.ship.actual_rate'):
        assert values(program, record, path, [1, 10, 100]) == pytest.approx([0.5, 0.5, 0.5], **EXACT), path


@pytest.mark.parametrize(
    'name', [pytest.param('big_legs', marks=xfail('audit 4.2; package D2b')), 'big_legs_scaled']
)
def test_a_large_stock_that_a_flow_with_two_legs_empties(name):
    """D2: one float level, and a residue of roundoff at the contact does not stop the run. water is
    empty at 1e8 / 30000000.7 h. Then the flow stops, and hours keeps that value. The level is 0 to
    the comparison band of a stock of 1e8 L (the declared scale of big_legs_scaled), and the time is
    right to the crossing tolerance."""
    program, record = ran(name)
    assert record.failure is None, message(record)
    rate = 30000000.7
    water = values(program, record, 'tank.water', [0, 3, 5])
    assert water[:2] == pytest.approx([1e8, 1e8 - 3 * rate], **EXACT)
    assert abs(water[2]) <= 1e-9 * 1e8
    assert values(program, record, 'tank.hours', [3, 5]) == pytest.approx([3, 1e8 / rate], abs=1e-8)


@pytest.mark.parametrize(
    ('name', 'share'),
    [
        pytest.param('refuse', 0.3, marks=xfail('audit 3.3; package L3')),
        pytest.param('remedy_formula', 0.1, marks=xfail('audit 3.3; package L3')),
        ('remedy_copy', 0.1),
    ],
)
def test_an_empty_stock_between_two_flows_whose_requests_move(name, share):
    """side.pool = 10 e^(-t/2) L, and tank.level stays empty. Without capacities, local sharing raises
    fill to what drain asks, 0.3 of the pool (D15). A capacity at each request holds fill at 0.1 of the
    pool, and drain takes what fill brings in. The capacity can repeat the text of the request or read
    the request (flows-and-solvers.md, D15): the answer is the same."""
    program, record = ran(name)
    assert record.failure is None, message(record)
    times = [0, 1, 4]
    expected = [share * 10 * math.exp(-time / 2) for time in times]
    for path in ('tank.fill.actual_rate', 'tank.drain.actual_rate'):
        assert values(program, record, path, times) == pytest.approx(expected, **CLOSE), path
    assert values(program, record, 'tank.level', times) == pytest.approx([0, 0, 0], **CLOSE)


def test_an_empty_stock_raises_its_inflow_to_what_its_outflow_asks():
    """soft_request.scn, by design (D15, "A request is soft"): fill asks 1 L/h and gets 3 L/h, what
    drain asks."""
    program, record = ran('soft_request')
    assert record.failure is None, message(record)
    for path in ('tank.fill.actual_rate', 'tank.drain.actual_rate'):
        assert values(program, record, path, [0, 4]) == pytest.approx([3, 3], **EXACT), path
    assert values(program, record, 'tank.level', [0, 4]) == pytest.approx([0, 0], **EXACT)


@xfail('audit 4.3; package N2')
def test_a_stock_that_leaves_its_bound_at_a_tangent_completes_its_horizon():
    """tangent.scn. tank.signal = t^2 / 10^6 h^2 reaches 0.5 at t1 = 1000 / sqrt(2) h. Up to t1, tank.level
    rests on its bound of 1 L. After t1, u = level - 1 L follows u' = (g - u) / L, with g = a t^2 - 2 L,
    a = 4e-6 L/h^2 and L = 1000 h, from u(t1) = 0. g grows, so u stays below it and the branch of grow
    stays on: u = p(t) - p(t1) e^(-(t - t1) / L), with the particular solution
    p(t) = a t^2 - 2 a L t + 2 a L^2 - 2 L."""
    program, record = ran('tangent')
    assert record.failure is None, message(record)
    a, lag, t1 = 4e-6, 1000.0, 1000 / math.sqrt(2)

    def p(t):
        return a * t * t - 2 * a * lag * t + 2 * a * lag * lag - 2

    times = [500, 700, 750, 800, 900, 1000]
    expected = [1 + (p(t) - p(t1) * math.exp(-(t - t1) / lag) if t > t1 else 0) for t in times]
    assert values(program, record, 'tank.level', times) == pytest.approx(expected, **CLOSE)
