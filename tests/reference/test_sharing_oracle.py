"""The exact reference of local sharing under rule E (`sharing.py`): the values worked by hand for the
models of the audit and the examples of the spec, closed forms of one point, a chain and a junction,
and the uniqueness of the fixed point: one for a group with one tier, several for the smallest
problems that the reference finds with more than one."""

import random
from fractions import Fraction

import pytest

from napkin.engine.timeline import Plan, Run
from tests.audit.repro import compiled
from tests.reference.sharing import (
    INFLOW,
    OUTFLOW,
    Stock,
    check,
    directed,
    endpoint,
    leg,
    legs,
    problem,
    problem_at,
    route,
    solve,
)


def unique(made):
    """The values of the one fixed point of a problem, after the check of each fixed point."""
    solution = solve(made)
    for fixed in solution.fixed():
        assert check(made, fixed) == []
    assert solution.unique is not None, solution.fixed()
    return solution.unique


def every(made):
    """The values of each fixed point that the reference finds, and whether it found a continuum."""
    solution = solve(made)
    for fixed in solution.fixed():
        assert check(made, fixed) == []
    return [fixed.values for fixed in solution.fixed()], solution.continuum


# ---- the values worked by hand ------------------------------------------------------------------


@pytest.mark.parametrize(
    ('name', 'time', 'expected'),
    [
        # The queue is empty: from_queue gets what fill brings, 1 L/h; the sink takes 2 L/h, so the
        # rival gets the rest, 1 L/h.
        ('slide', 0, {'queue.fill': 1, 'sink.from_queue': 1, 'sink.rival': 1}),
        # tanks.y is full: its room is what g takes, 1 L/h, shared by k and f2 as 5 : 1. The outflow
        # capacity of src.s, 1 L/h, gives f1 the rest.
        (
            'order_one_tank',
            0,
            {'src.f1': Fraction(5, 6), 'src.f2': Fraction(1, 6), 'tanks.k': Fraction(5, 6), 'tanks.g': 1},
        ),
        (
            'order_two_tanks',
            0,
            {
                'src.f1': Fraction(5, 6),
                'src.f2': Fraction(1, 6),
                'tanks.k': Fraction(5, 6),
                'tanks.g': 1,
                'tanks.h': 1,
            },
        ),
        # D15: the empty stock raises fill to what drain asks.
        ('soft_request', 0, {'tank.fill': 3, 'tank.drain': 3}),
        # The empty pool splits what supply brings, 1 L/h, between rival and the leg burn of make
        # by their requests: 1/2 each. make runs at 1/2, and the empty stock `made` passes what take
        # brings to ship. This is the value of V3's test (tests/audit/test_repro_models.py).
        (
            'tier',
            1,
            {
                'pool.supply': 1,
                'pool.rival': Fraction(1, 2),
                'line.make': Fraction(1, 2),
                'line.ship': Fraction(1, 2),
            },
        ),
    ],
)
def test_the_models_of_the_audit_have_the_values_worked_by_hand(name, time, expected):
    """docs/audit/repro: each model at an instant, from what it declares and its record holds."""
    model = compiled(name)
    record = Run(Plan.of(model.program, model.configuration)).run()
    assert unique(problem_at(model, record, time)) == expected


def test_a_junction_shares_what_it_passes_by_its_own_allocation():
    """The spec, "Sharing is local": the first junction sends half down each pipe; A gets 1/2 L/h,
    and B and C 1/4 L/h each."""
    made = problem(
        [
            directed('feed', None, 'first', capacity=1),
            directed('to_a', 'first', None, 1),
            directed('onward', 'first', 'second', 1),
            directed('to_b', 'second', None, 1),
            directed('to_c', 'second', None, 1),
        ],
        [Stock('first', True, True), Stock('second', True, True)],
    )
    half, quarter = Fraction(1, 2), Fraction(1, 4)
    assert unique(made) == {'feed': 1, 'to_a': half, 'onward': half, 'to_b': quarter, 'to_c': quarter}


@pytest.mark.parametrize(('capacity', 'rate'), [(None, 10), (7, 7)])
def test_a_pipe_carries_the_least_rate_that_serves_three_requests(capacity, rate):
    """The spec, "Request, capacity and actual rate": the outflow of the source asks 10 L/h, the
    inflow of the sink 6 L/h and the pipe 8 L/h, so the pipe carries 10 L/h; 7 L/h with a capacity of
    7 L/h."""
    made = problem(
        [directed('carry', 'source', 'sink', 8, capacity)],
        endpoints=[endpoint('source', OUTFLOW, request=10), endpoint('sink', INFLOW, request=6)],
    )
    assert unique(made) == {'carry': rate}


@pytest.mark.parametrize(('priority', 'rates'), [((), (4, 6)), (('hospital', 'garden'), (8, 2))])
def test_a_reservoir_shares_its_capacity_by_its_allocation(priority, rates):
    """The spec, "Local allocation": 10 L/h among requests of 8 and 12 L/h."""
    made = problem(
        [directed('hospital', 'reservoir', None, 8), directed('garden', 'reservoir', None, 12)],
        endpoints=[endpoint('reservoir', OUTFLOW, capacity=10, priority=priority)],
    )
    assert unique(made) == dict(zip(('hospital', 'garden'), rates))


def test_a_sink_request_raises_its_first_class_first():
    """The spec, "The rules of an allocation": a request of 6 L/h on the inflow of the clinic, main
    (at most 4 L/h) first: 4 and 2 L/h."""
    made = problem(
        [directed('main', 'supply', 'clinic', capacity=4), directed('backup', 'supply', 'clinic')],
        endpoints=[endpoint('clinic', INFLOW, request=6, priority=['main'])],
    )
    assert unique(made) == {'main': 4, 'backup': 2}


def test_an_endpoint_request_with_priority_counts_the_total():
    """The choice of this reference: the first class is raised until the total of the endpoint is the
    request. a asks 1 and b 3; the outflow asks 6: a gets 3 (rule T would raise a to 6)."""
    made = problem(
        [directed('a', 'tank', None, 1), directed('b', 'tank', None, 3)],
        endpoints=[endpoint('tank', OUTFLOW, request=6, priority=['a', 'b'])],
    )
    assert unique(made) == {'a': 3, 'b': 3}


def test_a_flow_with_legs_runs_at_the_least_offer_of_its_legs():
    """The spec, "Flows with legs": labor limited to 2 crew_h/h gives the fraction 0.5."""
    made = problem(
        [legs('restore', leg('labor', 'hours', 'used', 4), leg('work', 'work', 'done', 8))],
        endpoints=[endpoint('hours', OUTFLOW, capacity=2)],
    )
    assert unique(made) == {'restore': Fraction(1, 2)}


# ---- closed forms -----------------------------------------------------------------------------------


def water_filling(requests, capacities, available):
    """Weighted max-min fairness of one sum: the fraction f with the sum of min(f r, c, r) equal to
    `available` (or each min(c, r) when they fit), by trying each flow as the last that its own bound
    holds."""
    own = [min(r, c) for r, c in zip(requests, capacities)]
    if sum(own) <= available:
        return own
    order = sorted(range(len(requests)), key=lambda j: own[j] / requests[j])
    for held in range(len(order)):
        kept, free = order[:held], order[held:]
        f = (available - sum(own[j] for j in kept)) / sum(requests[j] for j in free)
        if all(own[j] <= requests[j] * f for j in kept) and all(own[j] >= requests[j] * f for j in free):
            return [own[j] if j in kept else requests[j] * f for j in range(len(requests))]
    raise AssertionError('no fraction')


@pytest.mark.parametrize('seed', range(6))
def test_one_proportional_point_is_weighted_max_min_fairness(seed):
    """An endpoint capacity alone, shared by `proportional()`: each flow gets the same fraction of its
    request within its own capacity, and what a capped flow cannot use goes to the others."""
    rng = random.Random(20261203 + seed)
    for _ in range(20):
        count = rng.randint(1, 5)
        requests = [Fraction(rng.randint(1, 12), 2) for _ in range(count)]
        capacities = [Fraction(rng.randint(0, 12), 2) if rng.random() < 0.5 else None for _ in range(count)]
        available = Fraction(rng.randint(0, 30), 2)
        made = problem(
            [directed(f'f{k}', 'tank', None, r, c) for k, (r, c) in enumerate(zip(requests, capacities))],
            endpoints=[endpoint('tank', OUTFLOW, capacity=available)],
        )
        bounds = [c if c is not None else r for r, c in zip(requests, capacities)]
        expected = water_filling(requests, bounds, available)
        assert unique(made) == {f'f{k}': value for k, value in enumerate(expected)}


@pytest.mark.parametrize('seed', range(6))
def test_a_chain_of_empty_stocks_pulls_requests_up_and_passes_what_arrives(seed):
    """SOURCE -> s1 -> ... -> sn -> SINK through empty stocks: the pull of each stock raises the flow
    into it to what the flow out of it wants, within its capacity (w_k = min(u_k, max(r_k, w_k+1))),
    and each flow carries no more than the flow before it brings (v_k = min(w_k, v_k-1)). A stock
    fills where the flow into it carries more."""
    rng = random.Random(7 + seed)
    for _ in range(10):
        count = rng.randint(1, 4)
        stocks = [f's{k}' for k in range(count)]
        ends = [None, *stocks, None]
        requests = [Fraction(rng.randint(0, 8), 2) for _ in range(count + 1)]
        capacities = [
            Fraction(rng.randint(0, 8), 2) if rng.random() < 0.4 else None for _ in range(count + 1)
        ]
        made = problem(
            [directed(f'f{k}', ends[k], ends[k + 1], requests[k], capacities[k]) for k in range(count + 1)],
            [Stock(name, lower=True) for name in stocks],
        )
        wants = [Fraction(0)] * (count + 1)
        after = Fraction(0)
        for k in reversed(range(count + 1)):
            wants[k] = after = min(x for x in (capacities[k], max(requests[k], after)) if x is not None)
        values = [wants[0]]
        for k in range(1, count + 1):
            values.append(min(wants[k], values[-1]))
        assert unique(made) == {f'f{k}': value for k, value in enumerate(values)}


@pytest.mark.parametrize('seed', range(6))
def test_a_junction_passes_the_larger_side_and_shares_it(seed):
    """A junction with one inflow and several outflows: it passes the larger of the requests of its
    two sides, within the capacity of the inflow. The outflows share a shortage in proportion to
    their requests, and an excess in equal increments (the push). The mirror holds for one outflow
    and several inflows (the pull)."""
    rng = random.Random(99 + seed)
    for _ in range(10):
        count = rng.randint(1, 3)
        one_request, one_capacity = Fraction(rng.randint(0, 8), 2), Fraction(rng.randint(0, 8), 2)
        requests = [Fraction(rng.randint(1, 6), 2) for _ in range(count)]
        through = min(one_capacity, max(one_request, sum(requests)))
        excess = through - sum(requests)
        if excess >= 0:
            shares = {f'm{k}': r + excess / count for k, r in enumerate(requests)}
        else:
            shares = {f'm{k}': through * r / sum(requests) for k, r in enumerate(requests)}
        for pull in (True, False):
            one = ('one', None, 'j') if pull else ('one', 'j', None)
            many = [(f'm{k}', 'j', None) if pull else (f'm{k}', None, 'j') for k in range(count)]
            made = problem(
                [
                    directed(*one, one_request, one_capacity),
                    *(directed(*each, r) for each, r in zip(many, requests)),
                ],
                [Stock('j', True, True)],
            )
            assert unique(made) == {'one': through, **shares}


# ---- uniqueness ----------------------------------------------------------------------------------


@pytest.mark.parametrize('seed', range(4))
def test_a_group_with_one_tier_has_one_fixed_point(seed):
    """Endpoint capacities that share by `proportional()`, with no stock on a bound and no endpoint
    request, give each point one tier: each problem has exactly one fixed point."""
    rng = random.Random(31 + seed)
    stocks = ['a', 'b', 'c']
    for _ in range(25):
        flows = []
        for k in range(rng.randint(1, 6)):
            source, sink = rng.sample([None, *stocks], 2)
            flows.append(directed(f'f{k}', source, sink, rng.randint(0, 4), rng.choice([None, 1, 2, 3])))
        endpoints = [
            endpoint(stock, side, capacity=rng.randint(0, 4))
            for stock in stocks
            for side in (OUTFLOW, INFLOW)
            if rng.random() < 0.6
        ]
        made = problem(flows, endpoints=endpoints)
        solution = solve(made)
        assert not solution.continuum
        assert [len(found) for found in solution.parts] == [1] * len(solution.parts)


def test_ranks_in_a_cycle_have_a_continuum_of_fixed_points():
    """The smallest problem with several fixed points: x serves a before b, y serves b before a, and
    a and b pass both, each asking 1 of a capacity of 1. Each split (t, 1 - t) is a fixed point."""
    made = problem(
        [directed('a', 'x', 'y', 1), directed('b', 'x', 'y', 1)],
        endpoints=[
            endpoint('x', OUTFLOW, capacity=1, priority=['a', 'b']),
            endpoint('y', INFLOW, capacity=1, priority=['b', 'a']),
        ],
    )
    found, continuum = every(made)
    assert continuum
    assert {(each['a'], each['b']) for each in found} >= {(1, 0), (0, 1)}
    assert all(each['a'] + each['b'] == 1 for each in found)


def test_a_ring_of_empty_stocks_has_a_continuum_of_fixed_points():
    """Two empty stocks that feed each other: each passes what the other gives, so each common rate
    from 0 to the capacity of 1 is a fixed point. (Today the engine refuses such a ring.)"""
    made = problem(
        [directed('a', 's', 'r', 1, 1), directed('b', 'r', 's', 1, 1)],
        [Stock('s', lower=True), Stock('r', lower=True)],
    )
    found, continuum = every(made)
    assert continuum
    assert {(each['a'], each['b']) for each in found} >= {(0, 0), (1, 1)}
    assert all(each['a'] == each['b'] for each in found)


def test_a_route_that_asks_nothing_moves_where_a_pull_takes_it():
    """A route between two empty stocks that asks nothing: the pull of `east` raises it to what drain
    asks. At rate zero it would have to hold in both directions, and forward the pull asks it to move."""
    made = problem(
        [
            directed('feed', None, 'west', 1, 1),
            route('link', 'west', 'east'),
            directed('drain', 'east', None, 1),
        ],
        [Stock('west', lower=True), Stock('east', lower=True)],
    )
    assert unique(made) == {'feed': 1, 'link': 1, 'drain': 1}


def test_a_push_moves_a_route_against_its_request():
    """A full stock with an inflow that asks 1 L/h, and a route that asks 1 L/h into it: the route
    cannot move forward into a full stock, and the push of the stock moves it backward to make room
    for the inflow. The request of a route asks in its own direction only."""
    made = problem(
        [directed('fill', None, 'tank', 1), route('link', 'yard', 'tank', 1, 3)],
        [Stock('tank', upper=True), Stock('yard')],
    )
    assert unique(made) == {'fill': 1, 'link': -1}


def test_a_route_that_two_pulls_ask_for_has_a_fixed_point_in_each_direction():
    """A route between two empty stocks, each with a drain and a feed that asks nothing: the pull of
    each stock shares its want between its feed and the route in equal increments, so the route
    carries half a drain in either direction."""
    made = problem(
        [
            directed('feed_west', None, 'west'),
            directed('drain_west', 'west', None, 1),
            route('link', 'west', 'east'),
            directed('feed_east', None, 'east'),
            directed('drain_east', 'east', None, 1),
        ],
        [Stock('west', lower=True), Stock('east', lower=True)],
    )
    found, continuum = every(made)
    assert not continuum
    assert sorted(each['link'] for each in found) == [Fraction(-1, 2), Fraction(1, 2)]


def test_a_pull_round_a_ring_of_junctions_makes_a_circulation():
    """A unique fixed point that rule T does not give: j1 splits its pull equally between feed and the
    flow b that comes back from j2, so b carries 1 L/h round the ring and a carries 2 L/h. (Rule T
    gives b = 0, the least distance to the requests.)"""
    made = problem(
        [
            directed('feed', None, 'j1'),
            directed('a', 'j1', 'j2'),
            directed('b', 'j2', 'j1'),
            directed('drain', 'j2', None, 1),
        ],
        [Stock('j1', True, True), Stock('j2', True, True)],
    )
    assert unique(made) == {'feed': 1, 'a': 2, 'b': 1, 'drain': 1}


def test_a_flow_with_legs_counts_by_its_net_rate_at_a_stock():
    """A flow with legs that fills and drains an empty stock at the same rate takes nothing from it:
    its capacity alone limits it. One that drains it faster than it fills it, with nothing else to
    fill it, cannot run."""
    balanced = problem(
        [legs('cycle', leg('fill', None, 'tank', 2), leg('drain', 'tank', None, 2, 1))],
        [Stock('tank', lower=True)],
    )
    assert unique(balanced) == {'cycle': Fraction(1, 2)}
    draining = problem(
        [legs('cycle', leg('fill', None, 'tank', 1), leg('drain', 'tank', None, 2))],
        [Stock('tank', lower=True)],
    )
    assert unique(draining) == {'cycle': 0}
