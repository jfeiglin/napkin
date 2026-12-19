"""Sharing at an endpoint under the rules of local sharing (`engine/sharing.py`).

An endpoint with a capacity shares it among its flows by its allocation: `proportional()` gives equal
served fractions within the flows' own capacities (water-filling, the exact max-min of one sum row
with bounds), and `priority(...)` serves its classes in order, a class of equal ranks sharing as a
proportional group, the unlisted flows sharing the rest. A flow in two binding groups is shared by
max-min over both, never one group after another (R-A3-09). A store at its lower bound shares what
flows in by its outflow's allocation; a request is soft, so a flow with no capacity is raised to
serve a claim downstream, and an aggregate request of an endpoint is carried by its first class
first. The expected values are worked by hand or with exact fractions.
"""

import math
import random
from fractions import Fraction

import numpy as np
import pytest

from napkin.engine import read, run, sharing
from napkin.engine.sharing import water
from napkin.engine.timeline.network import IN, OUT, Asked, Instant, Network
from napkin.model.compile import compile_text

INF = math.inf


def exact_water(requests, capacities, available):
    """Water-filling in fractions: the fraction f with the sum of min(request * f, capacity) equal
    to `available`, found by trying each flow as the last one that its capacity holds."""
    if sum(min(r, c) for r, c in zip(requests, capacities)) <= available:
        return [min(r, c) for r, c in zip(requests, capacities)]
    ordered = sorted(range(len(requests)), key=lambda j: capacities[j] / requests[j])
    for held in range(len(ordered)):
        kept, free = ordered[:held], ordered[held:]
        f = (available - sum(capacities[j] for j in kept)) / sum(requests[j] for j in free)
        if all(capacities[j] <= requests[j] * f for j in kept) and all(
            capacities[j] > requests[j] * f for j in free
        ):
            found = {**{j: capacities[j] for j in kept}, **{j: requests[j] * f for j in free}}
            return [found[j] for j in range(len(requests))]
    raise AssertionError('no fraction')


@pytest.mark.parametrize('seed', range(8))
def test_water_filling_gives_equal_fractions_within_the_capacities(seed):
    rng = random.Random(20261119 + seed)
    for _ in range(200):
        count = rng.randint(1, 6)
        requests = [Fraction(rng.randint(1, 40), 4) for _ in range(count)]
        capacities = [
            Fraction(rng.randint(0, 40), 4) if rng.random() < 0.5 else Fraction(10**6) for _ in range(count)
        ]
        available = Fraction(rng.randint(0, 60), 4)
        got = water(np.array(requests, dtype=float), np.array(capacities, dtype=float), float(available))
        expected = exact_water(requests, capacities, available)
        assert got.tolist() == pytest.approx([float(x) for x in expected], rel=1e-12, abs=1e-12)


@pytest.mark.parametrize('available', [math.nextafter(1.89, 0), 1.89, math.nextafter(1.89, INF)])
def test_every_flow_can_reach_its_capacity_in_the_last_round(available):
    # 3 * 0.63 rounds above 1.89, yet 1.89 / 3 rounds to 0.63. Include
    # a zero weight so it cannot be left as the only remaining request.
    requests = np.array([1.0, 1.0, 1.0, 0.0])
    capacities = np.array([0.63, 0.63, 0.63, 1.0])
    rate = min(Fraction(available) / 3, Fraction(63, 100))
    assert water(requests, capacities, available).tolist() == [float(rate)] * 3 + [0.0]


def decimal_tank(demand='1 L/h'):
    return compile_text(
        f"""scenario "Decimal capacity"
    horizon 1 h

tank:
    divisor: 1 = 0
    water: L = 5 in [0,]
    flow a: this.water -> SINK
        request = {demand}
        capacity = 0.63 L/h
    flow b: this.water -> SINK
        request = 1 L/h
        capacity = 0.63 L/h
    flow c: this.water -> SINK
        request = 1 L/h
        capacity = 0.63 L/h

tank.water.outflow.capacity = 1.89 L/h
""",
        {'L': {'volume': 1}, 'h': {'time': 1}},
    )


@pytest.mark.parametrize('general', [False, True])
def test_equal_decimal_caps_leave_the_same_balance_on_both_paths(general, monkeypatch):
    if general:
        monkeypatch.setattr(sharing, 'groups', lambda part: None)
    model = decimal_tank()
    record = run(model.program, model.configuration)
    assert record.failure is None
    keys = [f'tank.{name}.actual_rate' for name in 'abc'] + ['tank.water']
    a, b, c, stock = read(record, model.program, keys, [0, 1])
    assert a.values == b.values == c.values == (0.63, 0.63)
    assert stock.values == (5, 3.11)


def test_allocation_arithmetic_and_a_failed_request_have_different_failures(monkeypatch):
    def broken(*args):
        raise ZeroDivisionError('broken water filling')

    monkeypatch.setattr(sharing, 'water', broken)
    model = decimal_tank()
    fault = run(model.program, model.configuration).failure
    assert fault.detail('kind') == 'internal'
    model = decimal_tank('formula(1 L/h / this.divisor)')
    assert run(model.program, model.configuration).failure.detail('kind') == 'evaluation'


def shared(flows, stores, asked, ends=None, classes=None, lower=(), upper=()):
    """The rates of a small network: `flows` as (source, sink) store numbers (-1 outside), each
    flow's (request, capacity), the endpoints' {(side, store): (request, capacity)}, the priority
    classes {(side, store): classes}, and the stores at their lower and upper bounds."""
    count = len(stores)
    network = Network(
        [f'f{k}' for k in range(len(flows))],
        stores,
        [a for a, _ in flows],
        [b for _, b in flows],
        classes or {},
        np.zeros(len(flows)),
        np.zeros(count),
    )
    end_request, end_capacity = np.zeros((2, count)), np.full((2, count), INF)
    for (side, store), (request, capacity) in (ends or {}).items():
        end_request[side, store], end_capacity[side, store] = request, capacity
    request = np.array([r for r, _ in asked], dtype=float)
    capacity = np.array([INF if c is None else c for _, c in asked], dtype=float)
    flags = [np.isin(np.arange(count), list(chosen)) for chosen in (lower, upper)]
    instant = Instant(network, Asked(request, capacity, end_request, end_capacity), *flags)
    return network.carried(instant.values(), instant.asked).tolist()


def test_a_capacity_is_shared_in_proportion_or_by_priority():
    """Spec, "Local allocation": a reservoir limited to 10 L/h and requests of 8 and 12 L/h give
    4 and 6 by default, 8 and 2 with priority."""
    flows, asked, ends = [(0, -1), (0, -1)], [(8, None), (12, None)], {(OUT, 0): (0, 10)}
    assert shared(flows, ['tank'], asked, ends) == [4, 6]
    assert shared(flows, ['tank'], asked, ends, {(OUT, 0): ((0,), (1,))}) == [8, 2]


def test_equal_ranks_share_and_unlisted_flows_share_the_rest():
    """Requests 4, 6 and 5 from a limit of 7: a class of the first two shares 7 as 2.8 and 4.2, and
    the third gets nothing. With only the first listed, the other two share the 3 left in proportion
    to their requests: 18/11 and 15/11."""
    flows, asked = [(0, -1)] * 3, [(4, None), (6, None), (5, None)]
    ends = {(OUT, 0): (0, 7)}
    assert shared(flows, ['tank'], asked, ends, {(OUT, 0): ((0, 1), (2,))}) == pytest.approx([2.8, 4.2, 0])
    assert shared(flows, ['tank'], asked, ends, {(OUT, 0): ((0,), (1, 2))}) == pytest.approx(
        [4, 18 / 11, 15 / 11]
    )


@pytest.mark.parametrize(('wanted', 'capacity'), [(13, INF), (13, 13), (15, 13)])
def test_an_equal_increment_for_the_tied_class_after_the_first_one_caps(wanted, capacity):
    # Whether the request or the capacity binds, 13 leaves 5 above the four
    # requests. The first pipe can take 1 more. The next two get 2 more each.
    flows = [(-1, 0)] * 4
    asked = [(1, 2), (2, None), (4, None), (1, None)]
    ends = {(IN, 0): (wanted, capacity)}
    classes = {(IN, 0): ((0,), (1, 2), (3,))}
    assert shared(flows, ['tank'], asked, ends, classes) == [2, 4, 6, 1]


def test_a_flow_in_two_binding_groups_is_shared_by_max_min_over_both():
    """R-A3-09: two flows ask 2 L/h each from a limit of 3 L/h: 1.5 each. When the first also passes
    an inflow limited to 1 L/h, max-min gives 1 and 2; one group after another would give 1 and 1.5."""
    flows, asked = [(0, -1), (0, -1)], [(2, None), (2, None)]
    assert shared(flows, ['tank'], asked, {(OUT, 0): (0, 3)}) == [1.5, 1.5]
    flows = [(0, 1), (0, -1), (-1, 1)]
    asked = [(2, None), (2, None), (0, None)]
    ends = {(OUT, 0): (0, 3), (IN, 1): (0, 1)}
    assert shared(flows, ['tank', 'basin'], asked, ends) == pytest.approx([1, 2, 0], abs=1e-12)


def test_an_empty_store_shares_what_flows_in_by_its_allocation():
    """3 L/h reach an empty store through a pipe that carries no more than it asks; its two outflows
    ask 2 each: 1.5 each, or 2 and 1 with the second first."""
    flows, asked = [(-1, 0), (0, -1), (0, -1)], [(3, 3), (2, None), (2, None)]
    assert shared(flows, ['tank'], asked, lower=[0]) == [3, 1.5, 1.5]
    classes = {(OUT, 0): ((2,), (1,))}
    assert shared(flows, ['tank'], asked, classes=classes, lower=[0]) == [3, 1, 2]


def test_an_empty_store_passes_on_the_sum_of_the_decimal_capacities():
    flows = [(-1, 0)] + [(0, -1)] * 3
    asked = [(1.89, 1.89)] + [(1, 0.63)] * 3
    assert shared(flows, ['tank'], asked, lower=[0]) == [1.89, 0.63, 0.63, 0.63]


def test_a_request_is_soft_where_another_claim_needs_more():
    """An empty store fed by a pipe that asks 1 L/h and has no capacity: its outflow asks 3 L/h, so
    the pipe carries 3 (D15). A common sink that asks 6 L/h of `main` (at most 4) and `backup`, with
    `main` first, gets 4 and 2."""
    assert shared([(-1, 0), (0, -1)], ['tank'], [(1, None), (3, None)], lower=[0]) == pytest.approx([3, 3])
    ends = {(IN, 0): (6, INF)}
    found = shared([(-1, 0), (-1, 0)], ['clinic'], [(0, 4), (0, None)], ends, {(IN, 0): ((0,), (1,))})
    assert found == pytest.approx([4, 2])
