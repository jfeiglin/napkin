"""Local sharing at an instant: the one rule that gives the values of the flows of a part (`share`).

A **part** is flows that `share` answers together. A part of an instant of a network
(`timeline/network.py`, `Instant`) is a coupled part (`Part`: the flows of a store that rests on a
bound that they meet, and of an endpoint of two connections or more that has a capacity or a request),
or flows that nothing couples (`Alone`). Two methods give parts of their own: the groups of the stores
of Lines that a moment reaches (`Downstream`), and a row of the family (`Single`). `share(part)` gives
the value of each flow of a part: a rate, a route's signed rate, or a served fraction.

The rule is the rule of local sharing that `network.py` states: the claims and their order
(`network.claim_order`), the rows of the stores at their bounds, and the selection order without
objectives, which the **general path** answers (`general`). Where the structure of a part proves a
closed form, a **fast path** gives the values that the general path gives, without a program (R-A3-09:
a proportional group alone and a priority order are exact closed forms). The path of a coupled part
depends on the structure of its instant only (`prepare`), so an instant keeps the path of each part of
a structure (`network.Instant.values`). The fast paths:

- **one flow** that nothing couples (`alone`): a directed flow's request within its capacities, raised
  to the largest request of an endpoint that it alone serves (a request is soft: `lone_ends`); a
  route's signed request within the capacities of its legs; a flow with legs at the largest fraction,
  up to one, that its legs' capacities allow;
- **a single directed flow between its stores** (`single`, a row of the family): what it asks, and
  nothing while its source rests on its lower bound or its sink on its upper bound;
- **one inlet and one outlet** of one store at a bound, with only their own claims (`paired`):
  fulfilling one request never competes with fulfilling the other, so each takes its request within its
  capacity, and the stock between them raises its partner only as far as conservation requires;
- **groups in supply order** (`groups`, `grouped`), for a part of directed flows and flows with legs.
  A group is the outflow of a store at its lower bound, which shares what flows in, or an endpoint of
  two flows or more with a capacity. A flow with legs meets the groups through one leg at most: the
  leg's capacity is the flow's fraction of its request that its legs allow, and its other legs carry
  the fraction that its group gives that leg. The form holds when each flow is in one group at most, no
  store of the part rests on its upper bound with inflows, no endpoint of two flows makes a request,
  every directed flow into a store at its lower bound is rigid (its capacity at most its request), so
  that nothing later raises it, and no flow with legs in a group supplies a store at its lower bound
  (its fraction would be known only after its group). A leg is rigid: its fraction is at most one. The
  groups go upstream first, and each fills its claims tier by tier within what it has: equal served
  fractions within the capacities (water-filling, `water`);
- **the groups downstream of stores** (`downstream`), for the sets of Lines whose flows are directed and
  rigid and whose endpoints have no setting, while no store rests on its upper bound with inflows: the
  outflows of each store at its lower bound share what flows in, and every other flow carries its
  request within its capacity. A flow's rate then depends only on what is upstream of it, so the groups
  of the stores that a moment reaches give, from what the other flows carry, the rates that the whole
  part gives.

A flow from a store into itself that a bound holds carries nothing as a `Single`; as a coupled part of
a network it is a ring of one store, which local sharing does not answer (`network.supply_depths`).
"""

from __future__ import annotations

import math

import numpy as np

from .failures import SimulationError
from .numerics import SHARING_ROW
from .solve import DROPPED, SolveFailure, Solver
from .timeline import network


class Part:
    """Flows of an instant (`network.Instant`) that `share` answers together: a coupled part of the
    instant (`Instant.parts`), its flows in the order of their numbers. `how` is the path that answers
    it and what the path reads besides the part (`prepare`), None to find it."""

    __slots__ = ('flows', 'how', 'instant')

    def __init__(self, instant, flows, how=None):
        self.instant, self.flows, self.how = instant, flows, how


class Alone(Part):
    """Flows of an instant that nothing couples, each a part of its own (`alone`)."""

    __slots__ = ()

    def __init__(self, instant, flows):
        super().__init__(instant, flows, (alone,))


class Downstream(Part):
    """The outflows of the stores `stores` of an instant of Lines, from `known`, the value of each flow
    before them (`downstream`)."""

    __slots__ = ('known',)

    def __init__(self, instant, stores, known):
        outflows = instant.net.ends[network.OUT]
        super().__init__(instant, [f for s in stores for f in outflows.of(s).tolist()], (downstream, stores))
        self.known = known


class Single:
    """A single directed flow between its stores, which no other flow and no setting of an endpoint
    meets (a row of the family, `timeline/family.py`): what it asks (its request within its capacity),
    and whether its source rests on its lower bound (`empty`) and its sink on its upper bound (`full`)."""

    __slots__ = ('asked', 'empty', 'full', 'how')

    def __init__(self, asked, empty, full):
        self.asked, self.empty, self.full, self.how = asked, empty, full, (single,)


def share(part):
    """The value of each flow of a part, in the order of its flows (the one number of a `Single`): by
    the path of the part, or by the path that `prepare` finds for it."""
    how, *arguments = part.how if part.how is not None else prepare(part)
    return how(part, *arguments)


def prepare(part):
    """The path of a coupled part, from the structure of its instant only (see the module): `alone`
    for one flow that nothing couples, else the closed form of groups where it holds (`groups`), else
    the general path."""
    instant, flows = part.instant, part.flows
    if len(flows) == 1 and not instant.coupled(flows[0]):
        return (alone,)
    found = None if (instant.net.kinds[flows] == network.ROUTE).any() else groups(part)
    return (general,) if found is None else found


def lone_ends(net, asked):
    """The capacity of each connection within those of the endpoints that it alone meets, and the
    largest request of those endpoints (`network.Instant`: `capacity`, `extra`): an endpoint of one
    connection shares with no other. A pipe that meets no endpoint has no competing claim, not even one
    of zero (-inf)."""
    capacity = asked.capacity.astype(float)
    extra = np.zeros(len(net.source))
    extra[net.free_pipe] = -math.inf
    for side, (only, stores) in enumerate(net.lone):
        capacity[only] = np.minimum(capacity[only], asked.end_capacity[side][stores])
        extra[only] = np.maximum(extra[only], asked.end_request[side][stores])
    return capacity, extra


# ---- one flow -----------------------------------------------------------------------------------


def alone(part):
    """The values of flows that nothing couples (see the module)."""
    instant = part.instant
    net, asked = instant.net, instant.asked
    flows = np.asarray(part.flows, dtype=np.int64)
    first = flows if net.plain else net.first[flows]
    values = np.minimum(instant.capacity[first], np.maximum(asked.request[first], instant.extra[first]))
    if net.plain:
        return values
    for k in np.flatnonzero(net.kinds[flows] != network.DIRECTED).tolist():
        f = int(flows[k])
        mine = net.conns.of(f)
        if net.kinds[f] == network.ROUTE:
            forward, backward = mine.tolist()
            _refuse_request(instant, f)
            signed = asked.request[forward] - asked.request[backward]
            values[k] = min(max(signed, -instant.capacity[backward]), instant.capacity[forward])
        else:
            values[k] = _fraction(instant, mine)
    return values


def _fraction(instant, legs):
    """The served fraction of a flow with legs that no other flow couples: the largest, up to one,
    that the capacities of its legs allow; zero when no leg asks anything."""
    request, capacity = instant.asked.request[legs], instant.capacity[legs]
    asking = request > 0
    if not asking.any():
        return 0.0
    return float(min(1.0, (capacity[asking] / request[asking]).min()))


def _refuse_request(instant, f):
    """A route at an endpoint that makes a request: local sharing has no answer (`network.no_request`)."""
    net, asked = instant.net, instant.asked
    for c in net.conns.of(f).tolist():
        for side, s in ((network.OUT, net.source[c]), (network.IN, net.sink[c])):
            if s >= 0 and asked.end_request[side][s] > 0:
                raise SimulationError(
                    network.no_request(net, side, s, f, 'local sharing'), kind='sharing_undefined'
                )


def single(part):
    """The rate of a single directed flow between its stores (`Single`): what it asks, unless a bound
    holds it."""
    return 0.0 if part.empty or part.full else float(part.asked)


# ---- one inlet and one outlet -------------------------------------------------------------------


def paired_rates(inward, outward, inlet_capacity, outlet_capacity, lower, upper):
    """One inlet and one outlet, with only their own claims and one stock between them.
    Fulfilling one request never competes with fulfilling the other. Raise its partner
    only as far as conservation requires, cutting both at the limiting capacity."""
    incoming, outgoing = min(inward, inlet_capacity), min(outward, outlet_capacity)
    if lower and outgoing > incoming:
        incoming = outgoing = min(outgoing, inlet_capacity)
    elif upper and incoming > outgoing:
        incoming = outgoing = min(incoming, outlet_capacity)
    return incoming, outgoing


def paired(part, connections, inlet, outlet, s):
    """The rates of one inlet and one outlet of a store (`paired_rates`), in the order of the
    `connections` of the part."""
    instant = part.instant
    request, capacity = instant.asked.request, instant.capacity
    incoming, outgoing = paired_rates(
        request[inlet], request[outlet], capacity[inlet], capacity[outlet], instant.lower[s], instant.upper[s]
    )
    return np.array([incoming if c == inlet else outgoing for c in connections])


# ---- groups in supply order ---------------------------------------------------------------------


def groups(part):
    """The path of a part of directed flows and flows with legs by groups in supply order (see the
    module), or None where that form does not hold: one inlet and one outlet of a store of directed
    flows (`paired`), or the groups in their order (`grouped`). It reads connections: a directed flow
    is one, and a flow with legs meets the groups through one leg at most, which a group holds; its
    other legs carry its fraction of their requests. A flow with legs that a group holds supplies no
    store at its lower bound: its fraction is known only after its group, and the depths that order
    the groups follow connections, not flows."""
    instant = part.instant
    net, asked, lower, upper = instant.net, instant.asked, instant.lower, instant.upper
    request, capacity = asked.request, instant.capacity
    OUT, IN, LEG = network.OUT, network.IN, network.LEG
    flows = [int(f) for f in part.flows]
    directed = bool((net.kinds[flows] == network.DIRECTED).all())
    connections = [c for f in flows for c in instant._connections(f)]
    if (instant.extra[connections] > 0).any():
        return None  # a flow with a claim of its own endpoint beside its own claim
    stores = sorted({int(s) for f in connections for s in (net.source[f], net.sink[f]) if s >= 0})
    if (
        directed
        and len(connections) == 2
        and not any(request[c] > 0 and not network.is_claim(request[c]) for c in connections)
    ):
        constrained = [
            s for s in stores if (lower[s] and net.counts[OUT][s]) or (upper[s] and net.counts[IN][s])
        ]
        if len(constrained) == 1 and not any(
            net.counts[side][s] > 1
            and (
                asked.end_request[side][s] > 0
                or math.isfinite(asked.end_capacity[side][s])
                or (side, s) in net.classes
            )
            for s in stores
            for side in (IN, OUT)
        ):
            s = constrained[0]
            ins, outs = net.ends[IN].of(s), net.ends[OUT].of(s)
            if len(ins) == len(outs) == 1 and {ins[0], outs[0]} == set(connections):
                return (paired, connections, int(ins[0]), int(outs[0]), s)
    found, member = [], {}
    for s in stores:
        outs, ins = net.ends[OUT].of(s), net.ends[IN].of(s)
        if upper[s] and len(ins):
            return None  # a full store passes room upstream
        if any(len(here) >= 2 and asked.end_request[side][s] > 0 for side, here in ((OUT, outs), (IN, ins))):
            return None  # an aggregate request
        if lower[s] and len(outs):
            # A leg carries at most its request: its flow's fraction is at most one.
            if not all(
                net.roles[g] == LEG or capacity[g] <= request[g] or capacity[g] == 0 for g in ins.tolist()
            ):
                return None  # a flow into an empty store that a later claim could raise
            found.append(('supply', s, outs))
        elif len(outs) >= 2 and math.isfinite(asked.end_capacity[OUT][s]):
            found.append(('out', s, outs))
        if len(ins) >= 2 and math.isfinite(asked.end_capacity[IN][s]):
            found.append(('in', s, ins))
    for k, (_, _, members) in enumerate(found):
        for f in members.tolist():
            if f in member:
                return None  # a flow in two groups
            member[f] = k
    held = {}  # the leg of each flow with legs that a group holds
    for c in member:
        if net.roles[c] == LEG:
            if int(net.of[c]) in held or (request[c] > 0 and not network.is_claim(request[c])):
                return None  # two legs of one flow in groups, or a leg that asks less than a claim
            held[int(net.of[c])] = c
    if held and any(
        int(net.of[g]) in held for kind, s, _ in found if kind == 'supply' for g in net.ends[IN].of(s)
    ):
        return None  # a flow with legs in a group that supplies a store at its lower bound
    depth = network.supply_depths(net, lower, instant.carries)
    order = []
    for k, (kind, s, members) in enumerate(found):
        claimed = bool((request[members] > 0).any())
        order.append((0 if kind != 'supply' or not claimed else depth(s), k))
    steps = []
    for _, k in sorted(order):
        kind, s, members = found[k]
        members = members.tolist()
        # What flows in through a connection that can carry flow (a closed one brings nothing, and the
        # depths that order the groups do not read it).
        supplied = (
            [g for g in net.ends[IN].of(s).tolist() if instant.carries[g]] if kind == 'supply' else None
        )
        steps.append((members, IN if kind == 'in' else OUT, s, supplied, _tiers(instant, members)))
    free = [c for c in connections if c not in member and int(net.of[c]) not in held]
    # What each flow reads: a directed flow its connection's rate, and a flow with legs the fraction
    # of the request of its leg that a group holds (-1: none).
    reads = [
        (int(net.first[f]), None) if directed or net.kinds[f] == network.DIRECTED else (held.get(f, -1), f)
        for f in flows
    ]
    return (grouped, reads, free, steps)


def grouped(part, reads, free, steps):
    """The values of a part by its groups in order (`groups`): each connection in no group at its
    request within its capacity, and each group by its fill. A leg's capacity is its flow's fraction
    of its request, as far as its legs allow (`_fraction`); a flow with legs serves what its group
    gives its leg, as a fraction of the leg's request, or else that fraction."""
    instant = part.instant
    net, request, capacity = instant.net, instant.asked.request, instant.capacity
    fractions = {}
    for _, f in reads:
        if f is not None:
            if not fractions:
                capacity = capacity.copy()
            mine = net.conns.of(f)
            fractions[f] = _fraction(instant, mine)
            capacity[mine] = fractions[f] * request[mine]
    rates = {f: float(min(request[f], capacity[f])) for f in free}
    for members, side, s, supplied, tiers in steps:
        for f in members:
            rates[f] = 0.0  # a member that flows into its own store brings nothing
        rates.update(_fill(instant, tiers, members, side, s, rates.__getitem__, supplied, capacity))
    return np.array(
        [
            rates[c]
            if f is None
            else rates[c] / request[c]
            if c >= 0 and network.is_claim(request[c])
            else fractions[f]
            for c, f in reads
        ]
    )


def _tiers(instant, members):
    """The claims of `members` (`network.is_claim`), tier by tier by layer: an array of connections
    each."""
    net, request = instant.net, instant.asked.request
    claims = [f for f in members if network.is_claim(request[f])]
    return [
        np.array([f for f in claims if instant.layer[net.of[f]] == layer], dtype=np.int64)
        for layer in sorted({int(instant.layer[net.of[f]]) for f in claims})
    ]


def _fill(instant, tiers, members, side, s, rate_of, supplied, capacity):
    """The rates of the connections `members` of one group at the endpoint (side, s): its claims tier
    by tier (`_tiers`) within what the endpoint's capacity allows and, for the outflow of a store at its
    lower bound, within what its inflows `supplied` bring (`rate_of` gives their rates), each tier by
    equal served fractions within the `capacity` of each connection (`water`). A member that asks
    nothing gets nothing; when none asks, what flows in does not matter."""
    asked = instant.asked
    request = asked.request
    rates = dict.fromkeys(members, 0.0)
    if not tiers:
        return rates
    available = float(asked.end_capacity[side][s])
    if supplied is not None:
        available = min(available, sum(rate_of(g) for g in supplied))
    for tier in tiers:
        given = water(request[tier], capacity[tier], available)
        for f, rate in zip(tier.tolist(), given.tolist()):
            rates[f] = rate
        available = max(0.0, available - float(given.sum()))
    return rates


def water(requests, capacities, available):
    """Equal served fractions within capacities: each rate min(phi * request, capacity), with the
    rates adding up to `available`; each min(request, capacity) when those fit."""
    full = np.minimum(requests, capacities)
    if full.sum() <= available:
        return full
    rates = np.empty(len(requests))
    pending, remaining = np.arange(len(requests)), max(0.0, float(available))
    while True:
        fraction = remaining / float(requests[pending].sum())
        capped = pending[capacities[pending] <= fraction * requests[pending]]
        if not len(capped):
            rates[pending] = fraction * requests[pending]
            return rates
        rates[capped] = capacities[capped]
        remaining = max(0.0, remaining - float(capacities[capped].sum()))
        pending = np.setdiff1d(pending, capped)


def downstream(part, stores):
    """The rates of the outflows of the stores `stores` (`Downstream`), store by store in supply order:
    the outflows of a store at its lower bound share what flows in (`_fill`), and the other outflows
    carry their requests within their capacities. What flows in is the rate given here of an outflow
    of a store before it, else the value of the flow in `part.known`."""
    instant, known = part.instant, part.known
    net, request, lower = instant.net, instant.asked.request, instant.lower
    OUT, IN = network.OUT, network.IN
    depth = network.supply_depths(net, lower, instant.carries)
    order = []
    for s in stores:
        outs = net.ends[OUT].of(s)
        claimed = bool(lower[s] and len(outs) and (request[outs] > 0).any())
        order.append((depth(s) if claimed else 0, s))
    rates = {}

    def rate_of(g):
        return rates[g] if g in rates else known[g]

    for _, s in sorted(order):
        outs = net.ends[OUT].of(s).tolist()
        if lower[s]:
            supplied = net.ends[IN].of(s).tolist()
            found = _fill(instant, _tiers(instant, outs), outs, OUT, s, rate_of, supplied, instant.capacity)
        else:
            found = {f: float(min(request[f], instant.capacity[f])) for f in outs}
        rates.update(found)
    return np.array([rates[f] for f in part.flows])


# ---- the general path ---------------------------------------------------------------------------


def general(part):
    """The values of a part by the selection order: the program of the declared solvers' builder
    without constraints and objectives (`former.Sharing`) on the part's flows, the endpoints whose
    connections are all in it and the stores that couple their connections, solved by the solve
    library on a solver of its own and published as it is, as a declared solver's answer is: it holds
    each row that it rests on to the roundoff of its terms (`solve.exact`). So the answer is a function
    of the numbers of the program alone, and the network keeps the answers of the programs that it met
    by their numbers (`_numbers`), whatever the names of their flows and stores: the parts of a large
    network repeat. A program with a term that HiGHS would drop stops the run by name
    (`solve.scaled.dropped`, the kind `sharing_scale`)."""
    from .timeline.former import Sharing

    instant, flows = part.instant, part.flows
    instant.selected += 1
    net, asked, lower, upper = instant.net, instant.asked, instant.lower, instant.upper
    request = asked.request
    mine = {f: instant._connections(f) for f in flows}
    connections = [c for f in flows for c in mine[f]]
    stores = sorted({int(s) for c in connections for s in (net.source[c], net.sink[c]) if s >= 0})
    if not (request[connections] > 0).any() and not (asked.end_request[:, stores] > 0).any():
        # Nothing is asked (no request in a part is below zero: `lines.asked_of`), so there is no
        # claim, every bound and row holds at the targets, and the selection order gives them.
        for c in connections:
            instant.rate_errors.pop(c, None)
        return np.array(
            [
                float(request[mine[f][0]] - request[mine[f][1]])
                if net.kinds[f] == network.ROUTE
                else 0.0
                if net.kinds[f] == network.LEGS
                else request[mine[f][0]]
                for f in flows
            ],
            dtype=float,
        )
    inside, ends = set(connections), {}
    for s in stores:
        for side in (network.OUT, network.IN):
            here = net.ends[side].of(s).tolist()
            wanted, cap = float(asked.end_request[side][s]), float(asked.end_capacity[side][s])
            if here and inside.issuperset(here) and (wanted > 0 or math.isfinite(cap)):
                ends[(side, s)] = (wanted, cap)
    capacity = dict(
        zip(
            connections,
            network.physical_capacities(net, asked.capacity, connections, lower, upper).tolist(),
        )
    )
    coupling = [s for s in stores if instant.couples(s)]
    try:
        problem = Sharing(net).program(
            flows, request, capacity, instant.carries, ends, coupling, lower, upper
        )
        arrays = problem.arrays()
        key = _numbers(arrays)
        found = net.answers.get(key)
        if found is None:
            found = Solver().solve(problem).x
            if len(net.answers) > 4096:
                net.answers.clear()
            net.answers[key] = found
    except (SolveFailure, ValueError) as failure:
        if isinstance(failure, SolveFailure) and failure.name == DROPPED:
            term = failure.reached['term']
            raise SimulationError(
                f'local sharing: a program with a term of {term:g} of its row, which HiGHS drops',
                kind='sharing_scale',
            ) from None
        raise SimulationError(
            f'local sharing cannot answer: {failure}; {_described(instant, flows)}',
            kind='sharing_failed',
        ) from None
    except SimulationError as problem:
        raise SimulationError(
            f'{problem}; {_described(instant, flows)}', kind=problem.kind, details=problem.details
        ) from None
    n = len(flows)
    values = found[:n]
    low, high, target = arrays.lower[:n], arrays.upper[:n], arrays.target[:n]
    # A rate of local sharing is known to SHARING_ROW of itself at best: a net rate at a store within
    # the sum of these is no departure (`network.Instant.face_rate`).
    for k, flow in enumerate(flows):
        for c in mine[flow]:
            instant.rate_errors.pop(c, None)
            if values[k] in (low[k], high[k], target[k]):
                continue
            uncertainty = max(
                math.ulp(float(values[k])),
                SHARING_ROW * max(abs(float(values[k])), abs(float(target[k]))),
            )
            instant.rate_errors[c] = uncertainty * (request[c] if net.roles[c] == network.LEG else 1.0)
    return values.copy()


def _described(instant, flows):
    """The stores and the flows of a part that can carry flow at the instant, for a diagnostic. A
    closed connection is no part of the structure of sharing (`network.carrying`), so it changes no
    message either."""
    net, carries = instant.net, instant.carries
    named = [f for f in flows if carries is None or any(carries[c] for c in instant._connections(f))]
    if not named:  # no flow of the part can carry: name all of them
        named, carries = list(flows), None
    stores = sorted(
        {
            int(s)
            for f in named
            for c in instant._connections(f)
            if carries is None or carries[c]
            for s in (net.source[c], net.sink[c])
            if s >= 0
        }
    )
    return (
        f'the part: the stores {", ".join(net.stores[s] for s in stores)} and the flows '
        f'{", ".join(net.flows[f] for f in named)}'
    )


def _numbers(arrays):
    """What the answer of a program of local sharing reads (`solve.problem.Arrays`): its numbers and
    the kinds of its keys, without the names of its flows and stores."""
    parts = [
        tuple(key[0] for key in arrays.keys),
        tuple(key[0] for key in arrays.row_keys),
        arrays.lower,
        arrays.upper,
        arrays.scale,
        arrays.target,
        arrays.kind,
        arrays.row_lower,
        arrays.row_upper,
        arrays.A.data,
        arrays.A.indices,
        arrays.A.indptr,
        arrays.request,
        arrays.tier,
        arrays.F.data,
        arrays.F.indices,
        arrays.F.indptr,
    ]
    for columns, matrix, constants in arrays.positive:
        parts += [columns, matrix.data, matrix.indices, matrix.indptr, constants]
    return tuple(part if isinstance(part, tuple) else np.asarray(part).tobytes() for part in parts)
