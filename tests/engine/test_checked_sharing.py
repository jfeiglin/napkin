"""The fast paths of local sharing against rule E, and the checked run that compares them with the
general path (`failures.FAST_PATHS_CHECKED`, `sharing._checked`).

A request at or below the claim floor, the smallest normal float, is no claim (`network.is_claim`),
but rule E gives its connection up to its request, as any other. A part with such a request has no
closed form of groups or of a pair: the general path answers it, in each shape of the fast paths
(`sharing._unclaimed`). Before W20 a group of directed flows gave such a request nothing, while a pair
and a leg in a group went to the general path, and the groups downstream of the stores of Lines gave
it nothing too.

The checked run compares a fast answer with the answer of the general path within the band of the part
(`sharing._band`): SHARING_AGREE of the size of the part, the largest finite number that its values
are made of or that they are, and the roundoff of the products and quotients that underflow, the least
subnormal for each connection of the part (`numerics.UNDERFLOW_ROUNDOFF`), over the request of its leg
for a served fraction. Two parts here need one term each: the last bits of shares of normal numbers need
the size, and the served fractions of requests near the claim floor, of a supply of a few subnormals,
need the roundoff of the underflow. A share of a subnormal supply among normal requests is within
each. Before W20 the band was SHARING_AGREE of the largest answer only, so the check stopped the part
of the underflow and the part of the served fractions. The check still stops a fast path that is wrong
by a part in a million.
"""

import math
from fractions import Fraction

import numpy as np
import pytest

from napkin.engine import failures, sharing
from napkin.engine.failures import InternalFault
from napkin.engine.timeline.network import DIRECT, DIRECTED, LEG, LEGS, Asked, Instant, Network
from tests.reference.sharing import Stock, endpoint, leg, legs, problem, solve
from tests.reference.sharing import directed as directed_flow

INF = math.inf
LEAST = 5e-324  # the least subnormal float
BUDGET = 10**5


def instant(connections, end_capacity, lower=False):
    """An instant of one store `s` (0) and the outside (-1). `connections`: (flow, its kind, source, sink,
    request, capacity) each; the store at its lower bound where `lower`, and `end_capacity` the
    capacities of its outflow and its inflow."""
    names = list(dict.fromkeys(flow for flow, *_ in connections))
    kinds = {flow: kind for flow, kind, *_ in connections}
    network = Network(
        names,
        ['s'],
        [source for _, _, source, *_ in connections],
        [sink for _, _, _, sink, *_ in connections],
        {},
        np.zeros(len(connections)),
        np.zeros(1),
        of=[names.index(flow) for flow, *_ in connections],
        roles=np.array([LEG if kind == LEGS else DIRECT for _, kind, *_ in connections]),
        kinds=np.array([kinds[flow] for flow in names]),
        connections=[f'{flow}.{k}' for k, (flow, *_) in enumerate(connections)],
    )
    asked = Asked(
        np.array([request for *_, request, _ in connections], dtype=float),
        np.array([capacity for *_, capacity in connections], dtype=float),
        np.zeros((2, 1)),
        np.array(end_capacity, dtype=float).reshape(2, 1),
    )
    return Instant(network, asked, np.array([lower]), np.array([False]))


def pipe(name, source, sink, request, capacity=INF):
    return (name, DIRECTED, source, sink, request, capacity)


def legged(name, source, sink, request, capacity=INF):
    """A flow with one leg."""
    return (name, LEGS, source, sink, request, capacity)


# The parts that have a fast path: each request is a claim.


def underflow():
    """The store at its lower bound gets the least subnormal from a pipe that asks 1 within that
    capacity, and two pipes that ask 6 and 1.5 share it within the capacity 1 of its outflow: rule E
    gives them 4/5 and 1/5 of the least subnormal, which the exact search rounds to the least subnormal
    and zero. The groups divide the supply by the requests, 7.5, which is zero in floats. The size of
    the part, 6, holds the difference, and so does the roundoff of the underflow."""
    return instant(
        [pipe('a', 0, -1, 6.0), pipe('b', 0, -1, 1.5), pipe('in', -1, 0, 1.0, LEAST)],
        [[1.0], [INF]],
        lower=True,
    )


def roundoff():
    """The store at its lower bound gets 0.5 from a pipe at its capacity, and three pipes that ask 0.1,
    0.2 and 0.3 share it within the capacity 10 of its outflow. The groups and the exact search round
    the shares of rule E in other ways: they differ in the last bit of the values. Only the size of the
    part holds that."""
    return instant(
        [pipe('a', 0, -1, 0.1), pipe('b', 0, -1, 0.2), pipe('c', 0, -1, 0.3), pipe('in', -1, 0, 1.0, 0.5)],
        [[10.0], [INF]],
        lower=True,
    )


def fractions():
    """Two flows with legs that ask claims near the claim floor, 2.5e-308 and 7.5e-308, share the least
    subnormal that a pipe brings to the store at its lower bound, within the capacity 1e-307 of its
    outflow: each number of the part is below 1e-306. Rule E serves both the same fraction, the supply
    over the requests. The groups make the rate of each leg in floats, which rounds to a multiple of the
    least subnormal, and divide it by the request of the leg. Only the roundoff of the underflow, over
    the request of each leg, holds the difference."""
    return instant(
        [legged('t', 0, -1, 2.5e-308), legged('u', 0, -1, 7.5e-308), pipe('in', -1, 0, 3e-308, LEAST)],
        [[1e-307], [INF]],
        lower=True,
    )


FAST = {'underflow': underflow, 'roundoff': roundoff, 'fractions': fractions}


# The parts with a request that is no claim, in each shape of the fast paths.


def group():
    """Two pipes into the store share the capacity 2 of its inflow: one asks the least subnormal, one
    asks nothing. Rule E gives each its request."""
    return instant([pipe('a', -1, 0, LEAST), pipe('b', -1, 0, 0.0)], [[INF], [2.0]])


def subnormal_group():
    """Three pipes that ask the least subnormal share the capacity of two least subnormals of the
    inflow of the store: rule E gives each 2/3 of the least subnormal, which rounds to it."""
    return instant([pipe(name, -1, 0, LEAST) for name in 'abc'], [[INF], [2 * LEAST]])


def pair():
    """One inlet that asks the least subnormal and one outlet that asks 1, of the store at its lower
    bound: the pull of the store raises the inlet to 1."""
    return instant([pipe('in', -1, 0, LEAST), pipe('out', 0, -1, 1.0)], [[INF], [INF]], lower=True)


def held_leg():
    """The store at its lower bound gets 1 from a pipe at its capacity, and shares it between a pipe
    that asks 1 and the leg of a flow that asks the least subnormal."""
    return instant(
        [pipe('in', -1, 0, 1.0, 1.0), pipe('out', 0, -1, 1.0), legged('t', 0, -1, LEAST)],
        [[INF], [INF]],
        lower=True,
    )


UNCLAIMED = {'group': group, 'subnormal_group': subnormal_group, 'pair': pair, 'held_leg': held_leg}


def exact_values(instant):
    """The values of the one fixed point of rule E of the instant, from the reference, each number the
    exact fraction of its float (`tests/reference/sharing.py`), rounded to the nearest float."""
    net, asked = instant.net, instant.asked

    def end(s):
        return None if s < 0 else net.stores[s]

    def number(x):
        return None if math.isinf(x) else Fraction(float(x))

    flows = []
    for f, name in enumerate(net.flows):
        (c,) = net.conns.of(f).tolist()
        source, sink = end(net.source[c]), end(net.sink[c])
        request, capacity = Fraction(float(asked.request[c])), number(asked.capacity[c])
        if net.kinds[f] == LEGS:
            flows.append(legs(name, leg('one', source, sink, request, capacity)))
        else:
            flows.append(directed_flow(name, source, sink, request, capacity))
    ends = [
        endpoint('s', side, number(asked.end_capacity[k][0]))
        for k, side in enumerate(('outflow', 'inflow'))
        if math.isfinite(asked.end_capacity[k][0])
    ]
    solution = solve(problem(flows, [Stock('s', bool(instant.lower[0]), False)], ends), BUDGET)
    return [float(solution.unique[name]) for name in net.flows]


def paths(instant):
    """The one coupled part of the instant, and the path that answers it (`sharing.prepare`)."""
    (flows,) = instant.parts(instant._seeds())
    part = sharing.Part(instant, flows)
    how, *arguments = sharing.prepare(part)
    return flows, part, how, arguments


@pytest.mark.parametrize('name', sorted(UNCLAIMED))
def test_a_part_with_a_request_that_is_no_claim_takes_the_general_path_and_gives_rule_e(name):
    flows, _, how, _ = paths(UNCLAIMED[name]())
    assert how is sharing.general
    assert UNCLAIMED[name]().values()[flows].tolist() == exact_values(UNCLAIMED[name]())


def test_the_groups_downstream_of_a_store_leave_a_request_that_is_no_claim_to_the_whole_part():
    """The store at its lower bound gets 1 from a pipe at its capacity, and shares it between a pipe that
    asks 1 and a pipe that asks the least subnormal (`sharing.Downstream`, the groups of Lines)."""
    shared = instant(
        [pipe('in', -1, 0, 1.0, 1.0), pipe('out', 0, -1, 1.0), pipe('low', 0, -1, LEAST)],
        [[INF], [INF]],
        lower=True,
    )
    assert sharing.share(sharing.Downstream(shared, [0], np.array([1.0, 0.0, 0.0]))) is None
    assert shared.values().tolist() == exact_values(shared) == [1.0, 1.0, LEAST]


@pytest.mark.parametrize('name', sorted(FAST))
def test_a_fast_answer_within_the_roundoff_of_its_part_passes_the_check(name, monkeypatch):
    flows, part, how, arguments = paths(FAST[name]())
    assert how is not sharing.general
    fast, general = how(part, *arguments), sharing.general(sharing.Part(part.instant, flows))
    assert (fast != general).any()
    assert general.tolist() == exact_values(FAST[name]())  # rule E, rounded
    monkeypatch.setattr(failures, 'FAST_PATHS_CHECKED', True, raising=False)
    assert FAST[name]().values()[flows].tolist() == fast.tolist()  # the run keeps the fast answer


@pytest.mark.parametrize('name', sorted(FAST))
def test_the_check_stops_a_fast_path_that_is_wrong_by_a_part_in_a_million(name, monkeypatch):
    """A fast path that gives each value that is not zero a part in a million less, or zero 1e-6 more,
    stops the run."""
    monkeypatch.setattr(failures, 'FAST_PATHS_CHECKED', True, raising=False)
    real = sharing.grouped

    def short(part, *arguments):
        found = real(part, *arguments)
        return np.where(found > 0, found * (1 - 1e-6), 1e-6)

    monkeypatch.setattr(sharing, 'grouped', short)
    with pytest.raises(InternalFault):
        FAST[name]().values()
