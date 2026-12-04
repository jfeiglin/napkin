"""Local sharing at an instant: rule E, the one rule that gives the values of the flows of a part
(`share`).

A **part** is flows that `share` answers together. A part of an instant of a network
(`timeline/network.py`, `Instant`) is a coupled part (`Part`: the flows of a store that rests on a
bound that they meet, and of an endpoint of two connections or more that has a capacity or a request),
or flows that nothing couples (`Alone`). Two methods give parts of their own: the groups of the stores
of Lines that a moment reaches (`Downstream`), and a row of the family (`Single`). `share(part)` gives
the value of each flow of a part: a rate, a route's signed rate, or a served fraction.

**Rule E** (decision D1 of the audit of December 2026; `docs/language/flows-and-solvers.md`, "Sharing
is local"). Its exact reference is `tests/reference/sharing.py`, and this module follows the
definition there. Each **point** shares by its own allocation, from the values that it reads:

- a **limiting** point shares a supply among its members: an endpoint with a capacity (its connections
  share the capacity), a store on its lower bound (its outflows share what flows in), and a store on
  its upper bound (its inflows share what flows out);
- a **raising** point raises its members to a target: an endpoint with a request (its connections, to
  the request), a store on its lower bound (the pull: its inflows, to what its outflows want), and a
  store on its upper bound (the push: its outflows, to what its inflows want). A store does not raise
  itself: what its outflows want leaves out the points of the store.

The allocation of the endpoint of a point puts its members in classes, first to last (`priority(...)`;
`proportional()` is one class). A limiting point serves the own tier of each class (each member the
same fraction of its request), then the excess tier of each class (each member its request and the
same increment). A raising point has the excess tiers only. The value of a flow is min(L, D): L is the
least of its own limits and of the offers of its limiting points, and D is the greatest of its request
and of the asks of its raising points. A flow with legs has no D: it takes the fraction, up to one,
that its limits allow. At a store on a bound, a flow with legs counts by its net connection there. A
store decides its balance as one: where its face cuts an outflow, each inflow is at a limit other than
the faces of the store. A route is one connection in the direction of its rate, and a route at rate
zero holds in both directions. A **fixed point** holds the condition of each point. Rule E gives the
values of the fixed point where there is exactly one.

The **general path** (`general`) finds the fixed point from the responses of the points. From the
values that it reads, a point gives one response in closed form: progressive filling of its tiers up
to its supply or its target (`_level`). A store gives the responses of its points as one
(`_Model._stock`): its pull comes before the share of its outflows, so that its inflows bring what its
outflows want, within their limits. For a store on both bounds, the side that wants more decides, and
the raising point of the other side is inactive. The points respond in sweeps until no response moves
(`_Model.run`). Where the points and the flows that they share make no cycle, one fixed point holds,
and the sweeps reach it. Else the sweeps from the least and from the greatest responses must reach one
answer. Where they do not, the part has more than one fixed point, or none that the sweeps reach. Then,
where the part with one class at each point has one fixed point by the same test, and it is a fixed
point of the part, it is the answer, with a note (`Instant.notes`, which the trace shows); else the
run stops by name (`sharing_undetermined`). Each direction of each route of a part is solved
(`_solved`). The test is no proof where a ring of stores at their bounds, or a route, has fixed points
that no sweep reaches: there the two starts can agree on one of several fixed points. Nor is it where
the inactive raising point of a store on both bounds could move a share between the flows of the side
that wants more: there rule E has more fixed points than the one of the sweeps (`docs/known-issues.md`).

Where the structure of a part proves a closed form, a **fast path** gives the values of the general
path without its sweeps. With `NAPKIN_VERIFY_FAST_PATHS=1` in the environment, `share` finds each fast
answer again by the general path, and the run stops where the two differ (`FAST_PATHS_CHECKED`):

- **one flow** that nothing couples (`alone`): a directed flow's request within its capacities, raised
  to the largest request of an endpoint that it alone serves (`lone_ends`); a route's signed request
  within the capacities of its legs; a flow with legs at the largest fraction, up to one, that its
  legs' capacities allow;
- **a single directed flow between its stores** (`single`, a row of the family): what it asks, and
  nothing while its source rests on its lower bound or its sink on its upper bound;
- **one inlet and one outlet** of one store at a bound, with only their own claims (`paired`): the
  pull or the push of the store raises the partner only as far as conservation requires, within its
  capacity;
- **groups in supply order** (`groups`, `grouped`), for a part of directed flows and flows with legs.
  A group is the outflow of a store at its lower bound, which shares what flows in, or an endpoint of
  two flows or more with a capacity. A flow with legs meets the groups through one leg at most: the
  leg's capacity is the flow's fraction of its request that its legs allow, and its other legs carry
  the fraction that its group gives that leg. The form holds when each flow is in one group at most, no
  store of the part rests on its upper bound with inflows, no endpoint of two flows makes a request,
  every directed flow into a store at its lower bound is rigid (its capacity at most its request), so
  that no pull raises it, no flow with legs in a group supplies a store at its lower bound (its
  fraction would be known only after its group), and the groups have an order upstream first: no ring
  of stores at their lower bound passes supply around. A leg is rigid: its fraction is at most one.
  Each group fills the classes of its endpoint, own tier by own tier, within what it has: equal served
  fractions within the capacities (water-filling, `water`). A flow into its own store goes to the
  general path;
- **the groups downstream of stores** (`downstream`), for the sets of Lines whose flows are directed and
  rigid and whose endpoints have no setting, while no store rests on its upper bound with inflows: the
  outflows of each store at its lower bound share what flows in, and every other flow carries its
  request within its capacity. A flow's rate then depends only on what is upstream of it, so the groups
  of the stores that a moment reaches give, from what the other flows carry, the rates that the whole
  part gives.

A flow from a store into itself counts by its net connection at its store, which is none: no bound of
the store holds it.
"""

from __future__ import annotations

import math
import os
from itertools import product

import numpy as np

from .failures import SimulationError
from .numerics import SHARING_AGREE, SHARING_SETTLED, SHARING_SWEEPS
from .timeline import network

# Whether `share` finds each fast answer again by the general path (see the module).
FAST_PATHS_CHECKED = os.environ.get('NAPKIN_VERIFY_FAST_PATHS') == '1'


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
    whether its source rests on its lower bound (`empty`) and its sink on its upper bound (`full`), and
    whether it flows from a store into itself (`loop`)."""

    __slots__ = ('asked', 'empty', 'full', 'how', 'loop')

    def __init__(self, asked, empty, full, loop):
        self.asked, self.empty, self.full, self.loop, self.how = asked, empty, full, loop, (single,)


def share(part):
    """The value of each flow of a part, in the order of its flows (the one number of a `Single`): by
    the path of the part, or by the path that `prepare` finds for it."""
    how, *arguments = part.how if part.how is not None else prepare(part)
    found = how(part, *arguments)
    if FAST_PATHS_CHECKED and how is not general and found is not None:
        _checked(part, found)
    return found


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
    holds it. A flow from a store into itself is no member of the points of its store."""
    return float(part.asked) if part.loop or not (part.empty or part.full) else 0.0


# ---- one inlet and one outlet -------------------------------------------------------------------


def paired_rates(inward, outward, inlet_capacity, outlet_capacity, lower, upper):
    """One inlet and one outlet, with only their own claims and one stock between them.
    Fulfilling one request never competes with fulfilling the other. The pull or the push of the
    stock raises its partner only as far as conservation requires, within the limiting capacity."""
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
    store at its lower bound: its fraction is known only after its group."""
    instant = part.instant
    net, asked, lower, upper = instant.net, instant.asked, instant.lower, instant.upper
    request, capacity = asked.request, instant.capacity
    OUT, IN, LEG = network.OUT, network.IN, network.LEG
    flows = [int(f) for f in part.flows]
    directed = bool((net.kinds[flows] == network.DIRECTED).all())
    connections = [c for f in flows for c in instant._connections(f)]
    if (instant.extra[connections] > 0).any():
        return None  # a flow with a claim of its own endpoint beside its own claim
    if any(net.source[c] == net.sink[c] >= 0 for c in connections):
        return None  # a flow into its own store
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
                return None  # a flow into an empty store that a pull could raise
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
    # What flows in through a connection that can carry flow (a closed one brings nothing).
    supplies = [
        [g for g in net.ends[IN].of(s).tolist() if instant.carries[g]] if kind == 'supply' else None
        for kind, s, _ in found
    ]
    order = _upstream_first([[member[g] for g in mine if g in member] if mine else [] for mine in supplies])
    if order is None:
        return None  # a ring of stores at their lower bound passes supply around
    steps = []
    for k in order:
        kind, s, members = found[k]
        members = members.tolist()
        side = IN if kind == 'in' else OUT
        steps.append((members, side, s, supplies[k], _tiers(instant, members, side, s)))
    free = [c for c in connections if c not in member and int(net.of[c]) not in held]
    # What each flow reads: a directed flow its connection's rate, and a flow with legs the fraction
    # of the request of its leg that a group holds (-1: none).
    reads = [
        (int(net.first[f]), None) if directed or net.kinds[f] == network.DIRECTED else (held.get(f, -1), f)
        for f in flows
    ]
    return (grouped, reads, free, steps)


def _upstream_first(needs):
    """An order of groups in which each comes after the groups that it reads (`needs[k]`: the groups
    whose members supply group k), or None where they read one another in a ring."""
    order, state = [], [0] * len(needs)  # 1: on the path, 2: placed
    for root in range(len(needs)):
        if state[root]:
            continue
        stack = [(root, iter(needs[root]))]
        state[root] = 1
        while stack:
            k, pending = stack[-1]
            for g in pending:
                if state[g] == 1:
                    return None
                if not state[g]:
                    state[g] = 1
                    stack.append((g, iter(needs[g])))
                    break
            else:
                stack.pop()
                state[k] = 2
                order.append(k)
    return order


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


def _tiers(instant, members, side, s):
    """The claims of `members` (`network.is_claim`), connections of the endpoint (side, s), class by
    class of the allocation of the endpoint (its priority classes, `Network.classes`; one class without
    them): an array of connections each. Each point shares by its own allocation."""
    net, request = instant.net, instant.asked.request
    claims = [c for c in members if network.is_claim(request[c])]
    classes = net.classes.get((side, s))
    if not classes:
        return [np.array(claims, dtype=np.int64)] if claims else []
    rank = {c: j for j, mine in enumerate(classes) for c in mine}
    last = len(classes)
    return [
        np.array([c for c in claims if rank.get(c, last) == j], dtype=np.int64)
        for j in sorted({rank.get(c, last) for c in claims})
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
    """The rates of the outflows of the stores `stores` (`Downstream`), store by store upstream first:
    the outflows of a store at its lower bound share what flows in (`_fill`), and the other outflows
    carry their requests within their capacities. What flows in is the rate given here of an outflow
    of a store before it, else the value of the flow in `part.known`. None where the stores at their
    lower bound pass supply around a ring (or a flow into its own store): the whole parts answer then."""
    instant, known = part.instant, part.known
    net, request, lower, carries = instant.net, instant.asked.request, instant.lower, instant.carries
    OUT, IN = network.OUT, network.IN
    place = {s: k for k, s in enumerate(stores)}
    needs = [
        [
            place[int(net.source[g])]
            for g in net.ends[IN].of(s).tolist()
            if carries[g] and net.source[g] in place
        ]
        if lower[s]
        else []
        for s in stores
    ]
    order = _upstream_first(needs)
    if order is None:
        return None
    rates = {}

    def rate_of(g):
        return rates[g] if g in rates else known[g]

    for k in order:
        s = stores[k]
        outs = net.ends[OUT].of(s).tolist()
        if lower[s]:
            supplied = net.ends[IN].of(s).tolist()
            tiers = _tiers(instant, outs, OUT, s)
            found = _fill(instant, tiers, outs, OUT, s, rate_of, supplied, instant.capacity)
        else:
            found = {f: float(min(request[f], instant.capacity[f])) for f in outs}
        rates.update(found)
    return np.array([rates[f] for f in part.flows])


# ---- the general path: rule E -------------------------------------------------------------------

# The kinds of a point (the names of `tests/reference/sharing.py`): three limiting, three raising.
CAPACITY, EMPTY, FULL, REQUEST, PULL, PUSH = 'capacity', 'empty', 'full', 'request', 'pull', 'push'
LIMITING = (CAPACITY, EMPTY, FULL)
# The responses that the sweeps of a part start from (`_Model.run`): each limiting point without a
# limit and each raising point inactive; the least responses (each offer zero, each point inactive);
# and the greatest (no limit, each raising point saturated).
NATURAL, LEAST, GREATEST = 'natural', 'least', 'greatest'


def general(part):
    """The values of a part by rule E (see the module), as a fixed point of its points. The answer is a
    function of the numbers of the part alone, so the network keeps the answers of the parts that it
    met by their numbers (`_numbers`), whatever the names of their flows and stores: the parts of a
    large network repeat. A route at an endpoint that makes a request stops the run by name
    (`network.no_request`); so does a part whose rule E has no one fixed point that the general path
    can find, and none that one class at each point gives (`sharing_undetermined`)."""
    instant, flows = part.instant, part.flows
    instant.selected += 1
    net = instant.net
    routes = [k for k, f in enumerate(flows) if net.kinds[f] == network.ROUTE]
    for k in routes:
        _refuse_request(instant, flows[k])
    key = _numbers(instant, flows)
    found = net.answers.get(key)
    if found is None:
        found = _solved(instant, flows, routes)
        if len(net.answers) > 4096:
            net.answers.clear()
        net.answers[key] = found
    values, chosen = found
    if values is None:
        raise SimulationError(
            f'local sharing: rule E has more than one answer here, or none that it finds, and one class at '
            f'each endpoint gives none; {_described(instant, flows)}',
            kind='sharing_undetermined',
        )
    if chosen:
        instant.notes.append(
            (
                int(flows[0]),
                f'rule E has more than one answer: one class at each endpoint chose one; '
                f'{_described(instant, flows)}',
            )
        )
    return values.copy()


def _solved(instant, flows, routes):
    """(the values of a part, whether one class at each point chose them), or (None, False) where rule
    E gives none (see `general`). Each route takes each direction: the values of a fixed point where a
    route has rate zero hold with the route in each direction (the fixed point that each direction
    gives is the same). Directions whose sweeps do not agree give no values, but each of their fixed
    points that leaves a route at rate zero must hold with the route in the other direction too: where
    that direction has one fixed point and it moves the route, they have none."""
    found, undecided, size = {}, {}, 0.0
    for directions in product((1, -1), repeat=len(routes)):
        model = _Model(instant, flows, dict(zip(routes, directions)))
        values, chosen = model.fixed()
        if values is None:
            undecided[directions] = [n for n, k in enumerate(routes) if k in model.zero]
            continue
        size = max(size, model.size)
        for k, d in zip(routes, directions):
            values[k] *= d
        found[directions] = (values, chosen)
    for directions, still in undecided.items():
        others = [found.get((*directions[:n], -directions[n], *directions[n + 1 :])) for n in still]
        if not any(o is not None and not o[1] and o[0][routes[n]] != 0 for n, o in zip(still, others)):
            return None, False
    kept = []
    for directions, (values, chosen) in found.items():
        still = [n for n, k in enumerate(routes) if values[k] == 0]
        others = []
        for flips in product((1, -1), repeat=len(still)):
            other = list(directions)
            for n, d in zip(still, flips):
                other[n] = d
            others.append(found.get(tuple(other)))
        # Values that must hold in a direction that has none (above) hold in none.
        holds = all(other is not None and _agree(values, other[0], SHARING_AGREE, size) for other in others)
        if holds and not any(_agree(values, each, SHARING_AGREE, size) for each, _ in kept):
            kept.append((values, chosen))
    if len(kept) != 1:
        return None, False
    return np.array(kept[0][0], dtype=float), kept[0][1]


def _agree(a, b, part, size=0.0):
    """Whether two lists of values are one, to `part` of their largest finite size, or of `size` where
    that is larger (the size of the values of the sweeps that gave them, `_Model.size`)."""
    scale = max((abs(x) for x in (*a, *b) if abs(x) < math.inf), default=0.0)
    scale = max(scale, size)
    return all(x == y or abs(x - y) <= part * scale for x, y in zip(a, b))


class _Point:
    """A point of rule E (see the module): its kind, its members (each a connection: the number of its
    flow in the part, its scale, its weight and its class), its amount (K of a capacity, R of a
    request), the flows of the other side of its store with their scales (S of a face, T of a pull or
    a push), and its response: the offer or the ask to each member (inf for no limit). `shares` holds
    each flow of its members with the numbers of its members."""

    __slots__ = (
        'amount',
        'classes',
        'cls',
        'flow',
        'kind',
        'limiting',
        'other',
        'response',
        'scale',
        'shares',
        'weight',
    )

    def __init__(self, kind, members, amount=None, other=()):
        self.kind, self.limiting = kind, kind in LIMITING
        self.flow = [k for k, _, _, _ in members]
        self.scale = [sigma for _, sigma, _, _ in members]
        self.weight = [w for _, _, w, _ in members]
        used = sorted({j for _, _, _, j in members})
        self.cls = [used.index(j) for _, _, _, j in members]
        self.classes = len(used)
        self.amount, self.other = amount, list(other)
        shares = {}
        for i, k in enumerate(self.flow):
            shares.setdefault(k, []).append(i)
        self.shares = list(shares.items())
        self.response = []

    def start(self, start, top=math.inf):
        """The response from which the sweeps start (`_Model.run`); `top` is the greatest."""
        if self.limiting:
            offer = 0.0 if start == LEAST else top
            self.response = [offer] * len(self.flow)
        else:
            self.response = list(self.weight) if start != GREATEST else [top] * len(self.flow)

    def offers(self, phase, j, level):
        """Set the response of a limiting point that stops in the own tier (`phase` 0) or the excess
        tier (1) of class j at `level` (see `tests/reference/sharing.py`, 6)."""
        inf = math.inf
        if phase == 0:
            self.response = [
                w if c < j else w * level if c == j else 0.0 for w, c in zip(self.weight, self.cls)
            ]
        else:
            self.response = [
                inf if c < j else w + level if c == j else w for w, c in zip(self.weight, self.cls)
            ]

    def asks(self, j, level):
        """Set the response of a raising point that stops in the excess tier of class j at `level` (7)."""
        inf = math.inf
        self.response = [inf if c < j else w + level if c == j else w for w, c in zip(self.weight, self.cls)]


class _Model:
    """The points of rule E of a part (see the module), with one direction for each route
    (`directions`, by the number of the flow in the part), and their responses. `one` puts the members
    of each point in one class."""

    def __init__(self, instant, flows, directions, one=False):
        net, asked = instant.net, instant.asked
        request, capacity, extra = asked.request, instant.capacity, instant.extra
        size = len(flows)
        self.instant, self.flows, self.directions = instant, flows, directions
        self.cap, self.want = [0.0] * size, [0.0] * size
        ends = {}  # (side, store): [(flow number, connection, scale, weight)]
        for k, f in enumerate(flows):
            mine = instant._connections(f)
            kind = net.kinds[f]
            if kind == network.LEGS:
                found = [(c, float(request[c])) for c in mine if request[c] > 0]
                # The fraction is at most one, and each leg's capacity holds its rate: zero when no leg
                # asks anything.
                self.cap[k] = min([1.0, *(float(capacity[c]) / r for c, r in found)]) if found else 0.0
                self.want[k] = None
            else:
                c = mine[0] if kind == network.DIRECTED or directions[k] > 0 else mine[1]
                found = [(c, 1.0)]
                self.cap[k] = float(capacity[c])
                self.want[k] = max(float(request[c]), float(extra[c]))
            for c, sigma in found:
                for side, s in ((network.OUT, net.source[c]), (network.IN, net.sink[c])):
                    if s >= 0:
                        ends.setdefault((side, int(s)), []).append((k, int(c), sigma, float(request[c])))
        points, units = [], []

        def rank(side, s, c):
            if one:
                return 0
            classes = net.classes.get((side, s))
            if not classes:
                return 0
            return next((j for j, mine in enumerate(classes) if c in mine), len(classes))

        def add(kind, members, amount=None, other=()):
            points.append(_Point(kind, members, amount, other))
            return len(points) - 1

        for (side, s), here in sorted(ends.items()):
            if net.counts[side][s] < 2:
                continue  # the settings of an endpoint of one connection are its own (`lone_ends`)
            members = [(k, sigma, w, rank(side, s, c)) for k, c, sigma, w in here]
            if math.isfinite(asked.end_capacity[side][s]):
                units.append((add(CAPACITY, members, float(asked.end_capacity[side][s])),))
            if asked.end_request[side][s] > 0:
                units.append((add(REQUEST, members, float(asked.end_request[side][s])),))
        for s in sorted({s for _, s in ends}):
            if not (instant.lower[s] or instant.upper[s]):
                continue
            outs, ins = self._nets(ends, s, rank)
            other_in = [(k, sigma) for k, sigma, _, _ in ins]
            other_out = [(k, sigma) for k, sigma, _, _ in outs]
            empty = add(EMPTY, outs, other=other_in) if instant.lower[s] and outs else None
            full = add(FULL, ins, other=other_out) if instant.upper[s] and ins else None
            both = bool(outs and ins)
            pull = add(PULL, ins, other=other_out) if instant.lower[s] and both else None
            push = add(PUSH, outs, other=other_in) if instant.upper[s] and both else None
            if empty is not None or full is not None:
                units.append((empty, full, pull, push))
        self.points, self.units = points, units
        self.places = [[] for _ in range(size)]
        for p, point in enumerate(points):
            for i, k in enumerate(point.flow):
                self.places[k].append((p, i))
        self.forest = self._forest()
        self.size = 0.0  # the largest finite value of the last sweeps (`run`)
        self.moved = 0.0  # the most that their last sweep moved one
        self.noise = 0.0  # their distance from their limit (`run`)
        self.zero = set()  # the flows at zero at each start of sweeps that do not agree (`unique`)
        self.unbounded = False  # whether they settled at a value without a limit
        self.ceiling = math.inf  # a capacity of each flow while the sweeps start from a finite top

    @staticmethod
    def _nets(ends, s, rank):
        """The members of the faces of store s: each flow by its net connection there (its outflows less
        its inflows), (flow number, scale, weight, class), as net outflows and net inflows; a flow whose
        connections balance at the store is in neither."""
        found = {}
        for side, sign in ((network.OUT, 1.0), (network.IN, -1.0)):
            for k, c, sigma, w in ends.get((side, s), ()):
                at = found.setdefault(k, [0.0, 0.0, {}])
                at[0] += sign * sigma
                at[1] += sign * w
                at[2].setdefault(side, c)
        outs, ins = [], []
        for k, (sigma, w, first) in found.items():
            if sigma > 0:
                outs.append((k, sigma, w, rank(network.OUT, s, first[network.OUT])))
            elif sigma < 0:
                ins.append((k, -sigma, -w, rank(network.IN, s, first[network.IN])))
        return outs, ins

    def _forest(self):
        """Whether the units and the flows that they read make no cycle (then one fixed point holds)."""
        parent = {}

        def root(x):
            while parent.setdefault(x, x) != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for u, unit in enumerate(self.units):
            flows = {k for p in unit if p is not None for k in self.points[p].flow}
            for k in flows:
                a, b = root(('unit', u)), root(('flow', k))
                if a == b:
                    return False
                parent[a] = b
        return True

    # ---- the values of the flows

    def bounds(self, k, skip=()):
        """L and D of flow k (see the module) from the responses of its points, without the points
        `skip`."""
        limit = min(self.cap[k], self.ceiling)
        demand = self.want[k]
        for p, i in self.places[k]:
            if p in skip:
                continue
            point = self.points[p]
            if point.limiting:
                limit = min(limit, point.response[i] / point.scale[i])
            elif demand is not None:
                demand = max(demand, point.response[i] / point.scale[i])
        return limit, math.inf if demand is None else demand

    def values(self):
        return [min(self.bounds(k)) for k in range(len(self.flows))]

    def _total(self, other, skip=None):
        """What the flows `other` carry: each at its value, or with `skip`, at what it wants without
        those points (`tests/reference/sharing.py`, 10)."""
        if skip is None:
            return sum(sigma * min(self.bounds(k)) for k, sigma in other)
        return sum(sigma * min(self.bounds(k, skip)) for k, sigma in other)

    # ---- the responses

    def _limit(self, p, supply):
        """The response of a limiting point p that shares `supply` among its members: free where their
        flows take no more than it, else progressive filling of its tiers own(C1) ... own(Cm),
        excess(C1) ... excess(Cm) up to the supply (`_level`)."""
        point = self.points[p]
        outside = [(k, min(self.bounds(k, (p,))), mine) for k, mine in point.shares]
        scales = [sum(point.scale[i] for i in mine) for _, _, mine in outside]
        if sum(s * u for s, (_, u, _) in zip(scales, outside)) <= supply:
            point.response = [math.inf] * len(point.flow)
            return
        weight, scale, cls = point.weight, point.scale, point.cls
        last = 2 * point.classes - 1
        for n in range(last + 1):
            # The own tier of class j (phase 0: each member of the class t w, of a class before it w,
            # of a class after it 0), then its excess tier (phase 1: w + λ, no limit, w), as a limit of
            # each flow, the least over its members.
            phase, j = divmod(n, point.classes)
            base, terms = 0.0, []
            for s, (_, u, mine) in zip(scales, outside):
                cap, line = u, None
                for i in mine:
                    c = cls[i]
                    if c == j:
                        here = (
                            (0.0, weight[i] / scale[i])
                            if phase == 0
                            else (weight[i] / scale[i], 1.0 / scale[i])
                        )
                        line = here if line is None else min(line, here)
                    elif phase == 0:
                        cap = min(cap, weight[i] / scale[i] if c < j else 0.0)
                    elif c > j:
                        cap = min(cap, weight[i] / scale[i])
                if line is None or line[1] == 0.0:
                    base += s * (cap if line is None else min(cap, line[0]))
                else:
                    terms.append((s, line[0], line[1], -math.inf, cap))
            top = 1.0 if phase == 0 else math.inf
            if n == last or base + sum(s * min(hi, a + b * top) for s, a, b, _, hi in terms) >= supply:
                point.offers(phase, j, _level(terms, base, supply, top))
                return

    def _raise(self, p, target):
        """The response of a raising point p that raises its members to `target`: inactive where their
        flows carry that, saturated where they cannot carry it at their limits, else progressive
        filling of its excess tiers up to the target (`_level`). A flow with legs is not raised."""
        point = self.points[p]
        flows = []
        for k, mine in point.shares:
            limit, demand = self.bounds(k, (p,))
            flows.append((sum(point.scale[i] for i in mine), limit, demand, self.want[k] is None, mine))
        if target >= math.inf:
            point.response = [math.inf] * len(point.flow)
            return
        if sum(s * min(limit, demand) for s, limit, demand, _, _ in flows) >= target:
            point.response = list(point.weight)
            return
        if sum(s * limit for s, limit, _, _, _ in flows) <= target:
            point.response = [math.inf] * len(point.flow)
            return
        weight, cls = point.weight, point.cls
        for j in range(point.classes):
            base, terms = 0.0, []
            for s, limit, demand, legs, mine in flows:
                i = mine[0]
                if legs or cls[i] < j:
                    base += s * limit
                elif cls[i] > j:
                    base += s * min(limit, demand)
                else:
                    terms.append((s, weight[i], 1.0, demand, limit))
            if j == point.classes - 1 or base + sum(s * hi for s, _, _, _, hi in terms) >= target:
                point.asks(j, _level(terms, base, target, math.inf))
                return

    def _stock(self, empty, full, pull, push):
        """The responses of the points of one store as one: the pull before the share of the outflows,
        so that the inflows bring what the outflows want within their limits, and the push before the
        share of the inflows. A store on both bounds with both sides passes what the side that wants
        more asks, within what the other side can carry: the other face is free and the other raising
        point inactive."""
        points = self.points
        if pull is not None and push is not None:
            wanted = self._total(points[pull].other, (empty, push))
            offered = self._total(points[push].other, (full, pull))
            if wanted >= offered:
                points[full].response = [math.inf] * len(points[full].flow)
                points[push].response = list(points[push].weight)
                push = full = None
            else:
                points[empty].response = [math.inf] * len(points[empty].flow)
                points[pull].response = list(points[pull].weight)
                pull = empty = None
        if pull is not None:
            self._raise(pull, self._total(points[pull].other, (empty,)))
        if empty is not None:
            self._limit(empty, self._total(points[empty].other))
        if push is not None:
            self._raise(push, self._total(points[push].other, (full,)))
        if full is not None:
            self._limit(full, self._total(points[full].other))

    def _respond(self, unit):
        if len(unit) == 4:
            self._stock(*unit)
            return
        (p,) = unit
        point = self.points[p]
        if point.limiting:
            self._limit(p, point.amount)
        else:
            self._raise(p, point.amount)

    # ---- the sweeps

    def state(self):
        return [x for point in self.points for x in point.response]

    def unique(self):
        """The values of the one fixed point of the model, or None where the sweeps do not prove one:
        a forest has one, which the sweeps from the natural responses reach; else the sweeps from the
        least and from the greatest responses must reach the same values. Where the fixed point is the
        limit of the sweeps of one start, which they reach only geometrically (a ring whose fixed point
        carries nothing gives the greatest responses less at each sweep, and never nothing), the other
        start may reach it: the answer is that of the start whose last sweep moved less, and a value
        within the distance of the sweeps from their limit (`noise`) is zero."""
        if self.forest:
            return self.run(NATURAL)
        least = self.run(LEAST)
        size, moved, noise = self.size, self.moved, self.noise
        greatest = self.run(GREATEST)
        if greatest is None and self.unbounded:
            # The greatest responses without a limit make a ring of flows without a capacity carry
            # no limit, which no fixed point is: from a finite top, as a capacity of each flow, the
            # sweeps find the greatest fixed point below it; one that the top limits is none.
            self.ceiling = top = self._top()
            greatest = self.run(GREATEST, top)
            self.ceiling = math.inf
            if greatest is not None and max(greatest) >= top:
                greatest = None
        self.size = max(size, self.size)
        if least is None or greatest is None:
            return None
        if not _agree(least, greatest, SHARING_AGREE, self.size):
            # Each fixed point is between the two: a flow at zero at each is at zero at each (`_solved`).
            self.zero = {
                k for k, (a, b) in enumerate(zip(least, greatest)) if abs(a) <= noise and abs(b) <= self.noise
            }
            return None
        found, noise = (least, noise) if moved < self.moved else (greatest, self.noise)
        return [0.0 if abs(v) <= noise else v for v in found]

    def _top(self):
        """A greatest response that is finite: above what a flow of the part carries where its own
        numbers bound it (`unique`)."""
        total = 1.0 + sum(c for c in self.cap if c < math.inf)
        total += sum(w for w in self.want if w is not None and w < math.inf)
        for point in self.points:
            total += sum(point.weight) + (point.amount if point.amount is not None else 0.0)
        return 2.0 * total

    def run(self, start=None, top=math.inf):
        """The values after sweeps of the units from the responses `start` (`NATURAL`, `LEAST`,
        `GREATEST` up to `top`; None: from the responses that the points hold), in turn forward and
        backward, until no response and no value moves by more than SHARING_SETTLED of the largest
        finite value that the sweeps have given (`size`): None where they do not settle in
        SHARING_SWEEPS sweeps, or settle at a value without a limit (then `unbounded`). The size is of
        the values alone: an offer or an ask, and a value at the start, can be as large as a capacity
        that limits nothing until the points that it reads respond. `moved` is the most that the last
        sweep moved a finite value, and `noise` the distance of the values from their limit."""
        self.unbounded = False
        if start is not None:
            for point in self.points:
                point.start(start, top)
        before = self.state() + self.values()
        count = len(self.flows)
        size, units, last = 0.0, self.units, math.inf
        for sweep in range(SHARING_SWEEPS):
            for unit in units if sweep % 2 == 0 else units[::-1]:
                self._respond(unit)
            after = self.state() + self.values()
            values, earlier = after[len(after) - count :], before[len(before) - count :]
            size = max(size, max((abs(v) for v in values if abs(v) < math.inf), default=0.0))
            moved = max(
                (abs(x - y) for x, y in zip(earlier, values) if abs(x) < math.inf and abs(y) < math.inf),
                default=0.0,
            )
            if _agree(before, after, SHARING_SETTLED, size):
                # The sweeps near their limit geometrically, by the ratio of their last two moves: the
                # distance from it is about the last move over one less that ratio.
                ratio = min(moved / last, 0.999) if last > 0 else 0.0
                self.size, self.moved = size, moved
                self.noise = SHARING_SETTLED * size + moved / (1.0 - ratio)
                self.unbounded = any(abs(v) == math.inf for v in values)
                return None if self.unbounded else values
            before, last = after, moved
        return None

    def fixed(self):
        """(the values of the fixed point of the model, whether one class at each point chose them), or
        (None, False) (see the module)."""
        found = self.unique()
        if found is not None or all(point.classes == 1 for point in self.points):
            return found, False
        one = _Model(self.instant, self.flows, self.directions, one=True)
        chosen = one.unique()
        if chosen is None:
            return None, False
        for point, mine in zip(self.points, one.points):
            point.response = list(mine.response)
        again = self.run()
        self.size = max(self.size, one.size)
        if again is None or not _agree(chosen, again, SHARING_AGREE, self.size):
            return None, False
        return chosen, True


def _level(terms, base, target, top):
    """The least x in [0, top] at which base + the sum of s * clip(a + b x, lo, hi) over `terms` (each
    (s, a, b, lo, hi), b > 0) reaches `target`: progressive filling in closed form. Each term rises
    from lo, at x = (lo - a) / b, to hi, at x = (hi - a) / b."""
    total, slope, events = base, 0.0, []
    for s, a, b, lo, hi in terms:
        if hi <= lo or hi <= a:
            total += s * hi
            continue
        if a >= lo:
            total += s * a
            slope += s * b
        else:
            total += s * lo
            events.append(((lo - a) / b, s * b))
        events.append(((hi - a) / b, -s * b))
    events.sort()
    x = 0.0
    for at, change in events:
        if at >= top:
            break
        reach = total + slope * (at - x)
        if reach >= target:
            break
        total, x = reach, at
        slope += change
    if slope <= 0.0:
        return x
    return min(top, x + max(0.0, target - total) / slope)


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


def _numbers(instant, flows):
    """What the answer of a part reads (`general`): the kinds of its flows, the roles and the ends of
    its connections (its stores by their order in the part), each number of rule E, the flags of the
    stores, the endpoints of one connection, and the classes of the endpoints; not the names of its
    flows and stores."""
    net, asked = instant.net, instant.asked
    flows = np.asarray(flows, dtype=np.int64)
    if net.plain:
        connections, counts = flows, np.ones(len(flows), dtype=np.int64)
    else:
        connections = np.concatenate([net.conns.of(f) for f in flows.tolist()])
        counts = net.conns.start[flows + 1] - net.conns.start[flows]
    ends = np.concatenate([net.source[connections], net.sink[connections]])
    stores = np.unique(ends[ends >= 0])
    local = np.where(ends >= 0, np.searchsorted(stores, ends), -1)
    parts = [
        net.kinds[flows],
        counts,
        net.roles[connections],
        local,
        asked.request[connections],
        instant.capacity[connections],
        instant.extra[connections],
        instant.lower[stores],
        instant.upper[stores],
        asked.end_request[:, stores],
        asked.end_capacity[:, stores],
        net.counts[:, stores] >= 2,
    ]
    found = tuple(np.ascontiguousarray(part).tobytes() for part in parts)
    if net.classes:
        position = {int(c): n for n, c in enumerate(connections.tolist())}
        ranked = []
        for (side, s), classes in sorted(net.classes.items()):
            n = int(np.searchsorted(stores, s))
            if n < len(stores) and stores[n] == s:
                mine = tuple(tuple(position[c] for c in members if c in position) for members in classes)
                ranked.append((side, n, mine))
        found += (tuple(ranked),)
    return found


def _checked(part, found):
    """Stop where the general path gives a part other values than a fast path (`FAST_PATHS_CHECKED`).
    A `Single` is a part of one flow and its two stores; of `Alone` flows, each that nothing couples is
    a part of its own; a `Downstream` part is checked within the coupled parts that hold its flows. The
    check leaves no mark on the instant: its count of solves and its notes stay as they were."""
    if isinstance(part, Single):
        expected, found = [_single_twin(part)], [found]
    else:
        instant = part.instant
        selected, notes = instant.selected, len(instant.notes)
        expected, found = _general_twin(part, found)
        instant.selected = selected
        del instant.notes[notes:]
    if not _agree(list(found), list(expected), SHARING_AGREE):
        raise SimulationError(
            f'local sharing: a fast path gives {list(found)}, the general path {list(expected)}',
            kind='internal',
        )


def _general_twin(part, found):
    """The values that the general path gives the flows of a part of an instant, and those that a fast
    path found for them (`_checked`)."""
    if isinstance(part, Alone):
        instant = part.instant
        alone_flows = [k for k, f in enumerate(part.flows) if not instant.coupled(f)]
        return [float(general(Part(instant, [part.flows[k]]))[0]) for k in alone_flows], [
            found[k] for k in alone_flows
        ]
    if isinstance(part, Downstream):
        instant, values = part.instant, {}
        for flows in instant.parts(part.flows):
            values.update(zip(flows, general(Part(instant, flows)).tolist()))
        return [values[f] for f in part.flows], found
    return general(Part(part.instant, part.flows)), found


def _single_twin(part):
    """The value that the general path gives a `Single`: one directed flow between two stores of no
    other flow, on the bounds that the part gives."""
    source, sink = (0, 0) if part.loop else (0, 1)
    count = 1 if part.loop else 2
    net = network.Network(['f'], [f's{n}' for n in range(count)], [source], [sink], {}, [0], [0] * count)
    asked = network.Asked(
        np.array([float(part.asked)]),
        np.array([math.inf]),
        np.zeros((2, count)),
        np.full((2, count), math.inf),
    )
    lower, upper = np.zeros(count, dtype=bool), np.zeros(count, dtype=bool)
    lower[source] = part.empty
    upper[sink] = upper[sink] or part.full
    instant = network.Instant(net, asked, lower, upper)
    return float(general(Part(instant, [0]))[0])
