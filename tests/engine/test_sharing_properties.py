"""Properties of local sharing under rule E (decision D1) on random networks of at most 4 stocks and 6
flows, with random allocations, requests, capacities and bounds: the fixed points that the exact
reference finds hold its definition (`tests/reference/sharing.py`), and the engine gives the rates
of the one fixed point where there is one.

The engine holds rule T until package E2 changes it to rule E, so the comparison with the engine is
an expected failure until then. `engine_values` is the one place that reads the engine: E2 switches
the comparison on by removing `UNTIL_RULE_E`.
"""

import math

import numpy as np
import pytest
from hypothesis import HealthCheck, Phase, given, settings
from hypothesis import strategies as st

from napkin.engine.failures import SimulationError
from napkin.engine.timeline.network import (
    BACKWARD,
    DIRECT,
    DIRECTED,
    FORWARD,
    IN,
    LEG,
    LEGS,
    OUT,
    ROUTE,
    Asked,
    Instant,
    Network,
)
from tests.reference.sharing import INFLOW, OUTFLOW, Stock, TooLarge, check, endpoint, problem, solve
from tests.reference.sharing import directed as directed_flow
from tests.reference.sharing import leg as one_leg
from tests.reference.sharing import legs as flow_with_legs
from tests.reference.sharing import route as route_flow

UNTIL_RULE_E = pytest.mark.xfail(strict=False, reason='the engine holds rule T until package E2 (audit 7.6)')
BUDGET = 50_000  # regimes of the search for one part: far more than these networks need
STOCKS = ('s0', 's1', 's2', 's3')
REQUESTS = st.sampled_from([0, 0, 1, 2, 3, '1/2'])
CAPACITIES = st.sampled_from([None, None, None, 0, 1, 2, 3])


@st.composite
def networks(draw):
    """A sharing problem: up to 4 stocks, each free, empty, full or a junction; up to 6 flows, most of
    them directed, some with two legs, some routes; endpoints with a capacity, a request and a
    priority of some of their connections."""
    stocks = STOCKS[: draw(st.integers(1, 4))]
    places = (None, *stocks)  # None: the boundary
    ends = st.sampled_from(places).flatmap(
        lambda source: st.tuples(st.just(source), st.sampled_from([end for end in places if end != source]))
    )
    flows, connections = [], []  # connections: (name, source, sink)
    for k in range(draw(st.integers(1, 6))):
        kind = draw(st.sampled_from(['directed'] * 6 + ['legs', 'route']))
        if kind == 'route' and len(stocks) >= 2:
            first, second = draw(st.permutations(stocks))[:2]
            name = f'r{k}'
            flows.append(
                route_flow(name, first, second, draw(st.sampled_from([-2, -1, 0, 1, 2])), draw(CAPACITIES))
            )
            connections += [(f'{name}.forward', first, second), (f'{name}.backward', second, first)]
        elif kind == 'legs':
            parts = []
            for m in range(2):
                source, sink = draw(ends)
                parts.append(one_leg(f'l{m}', source, sink, draw(REQUESTS), draw(CAPACITIES)))
                connections.append((f'x{k}.l{m}', source, sink))
            flows.append(flow_with_legs(f'x{k}', *parts))
        else:
            source, sink = draw(ends)
            flows.append(directed_flow(f'f{k}', source, sink, draw(REQUESTS), draw(CAPACITIES)))
            connections.append((f'f{k}', source, sink))
    endpoints = []
    for stock in stocks:
        for side, at in ((OUTFLOW, 1), (INFLOW, 2)):
            mine = [each[0] for each in connections if each[at] == stock]
            if not mine or not draw(st.booleans()):
                continue
            capacity = draw(st.sampled_from([None, 1, 2, 3]))
            request = draw(st.sampled_from([0, 0, 0, 2]))
            ranked = draw(st.lists(st.sampled_from(mine), unique=True, max_size=len(mine)))
            endpoints.append(endpoint(stock, side, capacity, request, ranked))
    bounds = [
        draw(st.sampled_from([(False, False), (True, False), (False, True), (True, True)])) for _ in stocks
    ]
    return problem(flows, [Stock(name, *bound) for name, bound in zip(stocks, bounds)], endpoints)


def solved(made):
    """The fixed points of a problem, or None when the search is past its budget."""
    try:
        return solve(made, BUDGET)
    except TooLarge:
        return None


def engine_values(made):
    """The values that the engine's local sharing gives a problem at its instant (`Instant.values`),
    by flow name: a rate, the signed rate of a route, the served fraction of a flow with legs."""
    stocks = sorted(
        {
            end
            for flow in made.flows
            for each in (flow.legs or (flow,))
            for end in (each.source, each.sink)
            if end is not None
        }
    )
    index = {name: n for n, name in enumerate(stocks)}
    names, of, roles, kinds, source, sink, request, capacity = [], [], [], [], [], [], [], []

    def connect(f, start, end, role, name, asked, limit):
        names.append(name)
        of.append(f)
        roles.append(role)
        source.append(-1 if start is None else index[start])
        sink.append(-1 if end is None else index[end])
        request.append(float(asked))
        capacity.append(math.inf if limit is None else float(limit))

    for f, flow in enumerate(made.flows):
        if flow.legs:
            kinds.append(LEGS)
            for each in flow.legs:
                connect(
                    f, each.source, each.sink, LEG, f'{flow.name}.{each.name}', each.request, each.capacity
                )
        elif flow.route:
            kinds.append(ROUTE)
            ahead, back = max(flow.request, 0), max(-flow.request, 0)
            connect(f, flow.source, flow.sink, FORWARD, f'{flow.name}.forward', ahead, flow.capacity)
            connect(f, flow.sink, flow.source, BACKWARD, f'{flow.name}.backward', back, flow.capacity)
        else:
            kinds.append(DIRECTED)
            connect(f, flow.source, flow.sink, DIRECT, flow.name, flow.request, flow.capacity)
    count = len(stocks)
    end_request, end_capacity = np.zeros((2, count)), np.full((2, count), math.inf)
    classes = {}
    for each in made.endpoints:
        side = OUT if each.side == OUTFLOW else IN
        s = index[each.stock]
        end_request[side, s] = float(each.request)
        end_capacity[side, s] = math.inf if each.capacity is None else float(each.capacity)
        if each.priority:
            ends = source if side == OUT else sink
            mine = [c for c in range(len(names)) if ends[c] == s]
            ranked = [tuple(c for c in mine if names[c] in group) for group in each.priority]
            rest = tuple(c for c in mine if not any(c in group for group in ranked))
            classes[side, s] = tuple(group for group in (*ranked, rest) if group)
    network = Network(
        [flow.name for flow in made.flows],
        stocks,
        source,
        sink,
        classes,
        np.zeros(len(names)),
        np.zeros(count),
        of=of,
        roles=np.array(roles),
        kinds=np.array(kinds),
        connections=names,
    )
    asked = Asked(np.array(request), np.array(capacity), end_request, end_capacity)
    bounds = {each.name: each for each in made.stocks}
    lower = np.array([bool(bounds.get(name) and bounds[name].lower) for name in stocks])
    upper = np.array([bool(bounds.get(name) and bounds[name].upper) for name in stocks])
    values = Instant(network, asked, lower, upper).values()
    return {flow.name: float(value) for flow, value in zip(made.flows, values)}


def holds_the_definition(made):
    solution = solved(made)
    if solution is None:
        return
    found = solution.fixed()
    assert found, 'a problem with no fixed point'
    for fixed in found:
        assert check(made, fixed) == [], fixed


EVERYDAY = settings(max_examples=200, deadline=None, suppress_health_check=[HealthCheck.too_slow])
DEEP = settings(max_examples=5000, deadline=None, suppress_health_check=[HealthCheck.too_slow])


@EVERYDAY
@given(networks())
def test_the_fixed_points_hold_the_definition(made):
    """Each fixed point that the reference finds holds each condition of the definition (`check`),
    and each problem has one at least."""
    holds_the_definition(made)


@pytest.mark.deep
@DEEP
@given(networks())
def test_the_fixed_points_hold_the_definition_deep(made):
    holds_the_definition(made)


def matches_the_engine(made):
    solution = solved(made)
    if solution is None or solution.unique is None:
        return
    try:
        found = engine_values(made)
    except SimulationError as error:
        if error.kind == 'sharing_undefined':
            return  # the spec gives no answer: a ring of stocks on a bound, a route at a requesting endpoint
        raise
    expected = {name: float(value) for name, value in solution.unique.items()}
    assert found == pytest.approx(expected, rel=1e-9, abs=1e-9)


# The first failure is the answer: no shrinking, which an expected failure would only slow down.
FIRST = (Phase.explicit, Phase.reuse, Phase.generate)


@UNTIL_RULE_E
@settings(EVERYDAY, phases=FIRST)
@given(networks())
def test_the_engine_gives_the_one_fixed_point(made):
    """Where a problem has exactly one fixed point, the engine's local sharing gives its values."""
    matches_the_engine(made)


@pytest.mark.deep
@UNTIL_RULE_E
@settings(DEEP, phases=FIRST)
@given(networks())
def test_the_engine_gives_the_one_fixed_point_deep(made):
    matches_the_engine(made)
