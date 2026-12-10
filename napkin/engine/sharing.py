"""Local sharing at an instant: rule E, the one rule that gives the values of the flows of a part
(`share`).

A **part** is flows that `share` answers together. A part of an instant of a network
(`timeline/network.py`, `Instant`) is a coupled part (`Part`: the flows of a store that rests on a
bound that they meet, and of an endpoint of two connections or more that has a capacity or a request),
or flows that nothing couples (`Alone`). Only the connections that can carry flow at the instant
(`network.carrying`) couple flows and count at their endpoints: a connection that cannot carry (a
capacity of zero, of its own or of an endpoint that it meets; a leg that asks nothing) is in no part
and no point, and carries nothing. Two methods give parts of their own: the groups of the stores of
Lines that a moment reaches (`Downstream`), and a row of the family (`Single`). `share(part)` gives the
value of each flow of a part: a rate, a route's signed rate, or a served fraction.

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
values of the fixed point where there is exactly one; where there are several, the greatest, where each
flow carries at least as much as in every other and no flow has both signs (the ruling R2 under change
36); else the fixed point that one class at each endpoint gives, where it is one of them. The trace
notes each of these two (`Instant.notes`). Else the run stops by name (`sharing_undetermined`).

The **general path** (`general`) finds the fixed points of a part in one of two ways. Where the part
has no route, and its points and the flows that they share make no cycle (`_Model.forest`), one fixed
point holds, and sweeps of the responses of the points reach it. From the values that it reads, a point
gives one response in closed form: progressive filling of its tiers up to its supply or its target
(`_level`). A store gives the responses of its points as one (`_Model._stock`): its pull comes before the
share of its outflows, so that its inflows bring what its outflows want, within their limits. For a
store on both bounds, the side that wants more decides, and the raising point of the other side is
inactive: the least raise that balances the store (the ruling R1 under change 36). The points respond in
sweeps until no response moves (`_Model.run`).

Each other part goes to the **exact search** (`_Search`, the search of the oracle): each flow takes each
term that can be its value, and each leaf solves the levels of the tiers in exact fractions of the
numbers of the instant, and keeps the fixed points of the definition. It searches each direction of each
route (`_fixed_points`). The search of one part has a limit (SHARING_SEARCH): past it, the part takes the
state that its sweeps reach, where each point agrees with it within the band (`_swept`), with a note that
the answer is one state of rule E, not proven to be the only one or the greatest; where the sweeps reach
none, the run stops by name.

Before the search of the whole part, the search tries the **groups** of the part (`_groups_of`): a flow
whose capacity is zero carries nothing at each fixed point, nor does a flow out of an empty stock that
nothing fills or into a full stock that nothing drains, and a capacity that its members cannot fill
limits nothing, so they leave the part, and the flows that are left make groups that no point joins. The
fixed points of the part are those of its groups together, with zero for each flow that left. So where
each group has one fixed point, or one group has none, that is the answer of the part (`_by_groups`).
Else the search of the whole part gives it: the groups have the same fixed points, but a continuum of
them can show other corners there.

Where the structure of a part proves a closed form, a **fast path** gives the values of the general
path without its sweeps. With `NAPKIN_VERIFY_FAST_PATHS=1` in the environment, `share` finds each fast
answer again by the general path, and the run stops where the two differ by more than the band of the
part (`failures.FAST_PATHS_CHECKED`, `_checked`): SHARING_AGREE of the largest finite number that its
values are made of or are, and the roundoff of the operations that underflow on the way to a value
(`_band`). A part with a request that is no claim (`network.is_claim`) has no closed form of groups or
of a pair: the general path gives it rule E (`_unclaimed`). The fast paths:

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
  fractions within the capacities (water-filling, `water`). A flow into its own store, and a part
  with a request that is no claim (`_unclaimed`), go to the general path;
- **the groups downstream of stores** (`downstream`), for the sets of Lines whose flows are directed and
  rigid and whose endpoints have no setting, while no store rests on its upper bound with inflows and
  no outflow of the stores asks less than a claim: the outflows of each store at its lower bound share
  what flows in, and every other flow carries its request within its capacity. A flow's rate then
  depends only on what is upstream of it, so the groups of the stores that a moment reaches give, from
  what the other flows carry, the rates that the whole part gives.

A request at or below the claim floor, the smallest normal float, is no claim (`network.is_claim`),
but it is a request of rule E as any other: the general path gives its connection up to its request.
The groups share by served fractions, and a share of such a request has fewer bits than a float
(`numerics.CLAIM_FLOOR`), so a part with one has no closed form of groups or of a pair: the general
path answers it (`_unclaimed`, the one test of it on the fast paths). A flow alone and a `Single` give
such a connection its request within its capacities, as rule E does.

A flow from a store into itself counts by its net connection at its store, which is none: no bound of
the store holds it.

**The decision** of an answer is which of its limits bind (`Limits`): the capacity, the request or the
floor of a flow, and the capacity or the request of an endpoint that several flows meet, which the
values meet to the roundoff of their sum. The values are continuous in what the flows and endpoints
ask; where the decision changes, they have a kink, and an integrator ends its step there
(`timeline/sparse.py`, `Sparse._kinks`). The shares do not read the decision.
"""

from __future__ import annotations

import math
from fractions import Fraction
from itertools import combinations, product

import numpy as np

from . import failures
from .failures import InternalFault, SearchTooLarge, SimulationError
from .numerics import (
    OPEN_DIRECTION_STEP,
    SHARING_AGREE,
    SHARING_EXACT_PART,
    SHARING_SEARCH,
    SHARING_SETTLED,
    SHARING_SWEEPS,
    SUM_ROUNDOFF,
    UNDERFLOW_ROUNDOFF,
)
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
    """The outflows of the stores `stores` of an instant of Lines that can carry flow, from `known`, the
    value of each flow before them (`downstream`)."""

    __slots__ = ('known',)

    def __init__(self, instant, stores, known):
        outflows = [f for s in stores for f in instant.ends_of(network.OUT, s).tolist()]
        super().__init__(instant, outflows, (downstream, stores))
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
    if failures.FAST_PATHS_CHECKED and how is not general and found is not None:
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


def lone_ends(net, asked, carries=None, counts=None):
    """The capacity of each connection within those of the endpoints that it alone meets, and the
    largest request of those endpoints (`network.Instant`: `capacity`, `extra`): an endpoint of one
    connection shares with no other. A pipe that meets no endpoint has no competing claim, not even one
    of zero (-inf). With `carries`, the connections that can carry flow at the instant and their
    `counts` at each endpoint (`network.carrying`): a connection that cannot carry has a capacity of
    zero at most, and an endpoint of one connection that can carry is that connection's alone. A pipe
    that meets no endpoint keeps a capacity below zero, the only one that a run accepts: its rate is
    the least of its request and its capacity."""
    capacity = asked.capacity.astype(float)
    extra = np.zeros(len(net.source))
    extra[net.free_pipe] = -math.inf
    lone = net.lone
    if carries is not None:
        capacity[~carries] = np.minimum(capacity[~carries], 0.0)
        lone = []
        for side, (met, ends) in enumerate(net.met):
            live = carries[met]
            flows, stores = met[live], ends[live]
            only = counts[side][stores] == 1
            lone.append((flows[only], stores[only]))
    for side, (only, stores) in enumerate(lone):
        capacity[only] = np.minimum(capacity[only], asked.end_capacity[side][stores])
        extra[only] = np.maximum(extra[only], asked.end_request[side][stores])
    return capacity, extra


class Limits:
    """The limits of rule E that decide the values of the flows of a network (see the module), in one
    order: the capacity of each connection within those of the endpoints that it alone meets, its
    request, and its floor, the largest request of those endpoints and zero (`lone_ends`); then the
    capacity and the request of each endpoint of `ends` ((side, store) each, an endpoint of two
    connections or more). A limit binds at an answer where the rates of the connections meet it: the
    rate of a connection is its capacity, its request or its floor, or the rates of the connections of
    an endpoint add up to its capacity or to its request. Which limits bind is the decision of the
    sharing at an instant, which the shares do not read: where it changes, the values of the flows have
    a kink (`Sparse._kinks`). The limits follow the connections that can carry at each instant
    (`network.Instant.carries`, `counts`): an endpoint of `ends` with fewer than two of them there is
    the alone endpoint of the one that can carry, whose capacity and floor hold its limits
    (`lone_ends`), and is no limit of its own there, so no limit is read twice. `scale` gives the scale
    of the rate of each connection, for the comparison band of each limit (`margins`); that of an
    endpoint is the largest of its connections."""

    def __init__(self, net, ends, scale):
        self.net, self.ends = net, tuple(ends)
        members = [net.ends[side].of(s) for side, s in self.ends]
        self.columns = np.concatenate(members) if members else np.zeros(0, dtype=np.int64)
        # Where the connections of each endpoint start in `columns`, for the sums of their rates.
        self.starts = np.cumsum([0, *(len(found) for found in members[:-1])], dtype=np.int64)
        self.at = (
            np.array([side for side, _ in self.ends], dtype=np.int64),
            np.array([s for _, s in self.ends], dtype=np.int64),
        )
        scale = np.asarray(scale, dtype=float)
        ending = np.array([scale[found].max() for found in members], dtype=float)
        self.scale = np.concatenate((scale, scale, scale, ending, ending))

    def margins(self, instants, carried, factor):
        """(slack, roundoff, band) of each limit (a column) at each of the `instants` (a row), where the
        connections carry the rates of `carried` (a row of each instant): how far the rates are from the
        limit; the roundoff of that difference, SUM_ROUNDOFF of the sum of what it compares; and the
        comparison band of the rates there, `factor` times the larger of the scale and of what it
        compares. A limit binds where its slack is within its roundoff. A limit that an instant does not
        set (a capacity of inf, an endpoint request of zero, a limit of an endpoint with fewer than two
        connections that can carry there) is inf from the rates there, with no roundoff and a band of
        inf: it neither binds nor leaves its band."""
        carried = np.array(carried, dtype=float)
        limits = [
            np.array([instant.capacity for instant in instants], dtype=float),
            np.array([instant.asked.request for instant in instants], dtype=float),
            np.maximum(np.array([instant.extra for instant in instants], dtype=float), 0.0),
        ]
        values = [carried, carried, carried]
        if self.ends:
            total = np.add.reduceat(carried[:, self.columns], self.starts, axis=1)
            shared = np.array([instant.counts[self.at] for instant in instants]) >= 2
            capacity = np.array([instant.asked.end_capacity[self.at] for instant in instants], dtype=float)
            request = np.array([instant.asked.end_request[self.at] for instant in instants], dtype=float)
            limits += [
                np.where(shared, capacity, math.inf),
                np.where(shared & (request > 0), request, math.inf),
            ]
            values += [total, total]
        limit, value = np.concatenate(limits, axis=1), np.concatenate(values, axis=1)
        finite = np.isfinite(limit)
        size = np.where(finite, np.maximum(np.abs(limit), np.abs(value)), math.inf)
        roundoff = np.where(finite, SUM_ROUNDOFF * (np.abs(limit) + np.abs(value)), 0.0)
        return np.abs(limit - value), roundoff, factor * np.maximum(self.scale, size)

    def name(self, k):
        """The name of the limit k, for the trace and the messages of a run."""
        count = len(self.net.source)
        if k < 3 * count:
            which, c = divmod(k, count)
            return f'the {("capacity", "request", "floor")[which]} of {self.net.connections[c]}'
        which, e = divmod(k - 3 * count, len(self.ends))
        side, s = self.ends[e]
        return f'the {network.SIDES[side]} {("capacity", "request")[which]} of {self.net.stores[s]}'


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
    store at its lower bound: its fraction is known only after its group. The structure is that of the
    connections that can carry flow (`network.carrying`): the others carry nothing."""
    instant = part.instant
    net, asked, lower, upper = instant.net, instant.asked, instant.lower, instant.upper
    request, capacity, counts = asked.request, instant.capacity, instant.counts
    OUT, IN, LEG = network.OUT, network.IN, network.LEG
    flows = [int(f) for f in part.flows]
    directed = bool((net.kinds[flows] == network.DIRECTED).all())
    connections = [c for f in flows for c in instant._connections(f)]
    if _unclaimed(instant, connections):
        return None  # a request that is no claim: the general path gives it rule E
    if (instant.extra[connections] > 0).any():
        return None  # a flow with a claim of its own endpoint beside its own claim
    live = [c for c in connections if instant.carries[c]]
    if any(net.source[c] == net.sink[c] >= 0 for c in live):
        return None  # a flow into its own store
    stores = sorted({int(s) for c in live for s in (net.source[c], net.sink[c]) if s >= 0})
    if directed and len(connections) == 2:
        constrained = [s for s in stores if (lower[s] and counts[OUT][s]) or (upper[s] and counts[IN][s])]
        if len(constrained) == 1 and not any(
            counts[side][s] > 1
            and (
                asked.end_request[side][s] > 0
                or math.isfinite(asked.end_capacity[side][s])
                or (side, s) in net.classes
            )
            for s in stores
            for side in (IN, OUT)
        ):
            s = constrained[0]
            ins, outs = instant.ends_of(IN, s), instant.ends_of(OUT, s)
            if len(ins) == len(outs) == 1 and {ins[0], outs[0]} == set(connections):
                return (paired, connections, int(ins[0]), int(outs[0]), s)
    found, member = [], {}
    for s in stores:
        outs, ins = instant.ends_of(OUT, s), instant.ends_of(IN, s)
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
            if int(net.of[c]) in held:
                return None  # two legs of one flow in groups
            held[int(net.of[c])] = c
    if held and any(
        int(net.of[g]) in held for kind, s, _ in found if kind == 'supply' for g in instant.ends_of(IN, s)
    ):
        return None  # a flow with legs in a group that supplies a store at its lower bound
    # What flows in through a connection that can carry flow (a closed one brings nothing).
    supplies = [instant.ends_of(IN, s).tolist() if kind == 'supply' else None for kind, s, _ in found]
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


def _unclaimed(instant, connections):
    """Whether a connection of `connections` asks less than a claim: a request above zero and at or
    below the claim floor (`network.is_claim`). The one test of such a request on the fast paths (see
    the module): a part with one has no closed form of groups or of a pair (`groups`, `downstream`),
    and the general path gives it rule E."""
    request = instant.asked.request[np.asarray(connections, dtype=np.int64)]
    return bool(((request > 0) & ~network.is_claim(request)).any())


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
            rates[c] if f is None else rates[c] / request[c] if c >= 0 and request[c] > 0 else fractions[f]
            for c, f in reads
        ]
    )


def _tiers(instant, members, side, s):
    """The members that ask (each a claim: a part with a request that is no claim has no closed form,
    `_unclaimed`), connections of the endpoint (side, s), class by class of the allocation of the
    endpoint (its priority classes, `Network.classes`; one class without them): an array of
    connections each. Each point shares by its own allocation."""
    net, request = instant.net, instant.asked.request
    claims = [c for c in members if request[c] > 0]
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
    """The rates of the outflows of the stores `stores` that can carry flow (`Downstream`), store by
    store upstream first: the outflows of a store at its lower bound share what flows in (`_fill`), and
    the other outflows carry their requests within their capacities. What flows in is the rate given
    here of an outflow of a store before it, else the value of the flow in `part.known`. None where the
    stores at their lower bound pass supply around a ring (or a flow into its own store), or where an
    outflow asks less than a claim (`_unclaimed`): the whole parts answer then."""
    instant, known = part.instant, part.known
    net, request, lower = instant.net, instant.asked.request, instant.lower
    OUT, IN = network.OUT, network.IN
    if _unclaimed(instant, part.flows):
        return None
    place = {s: k for k, s in enumerate(stores)}
    needs = [
        [place[int(net.source[g])] for g in instant.ends_of(IN, s).tolist() if net.source[g] in place]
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
        outs = instant.ends_of(OUT, s).tolist()
        if lower[s]:
            supplied = instant.ends_of(IN, s).tolist()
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
# What the general path says of an answer that is not the one fixed point of rule E (a note of the
# instant, which the trace shows), and why a part has no answer (the message of the stop).
GREATEST_NOTE = (
    'rule E has more than one answer: the greatest, where each flow carries at least as much as in every '
    'other'
)
ONE_CLASS_NOTE = (
    'rule E has more than one answer and none is the greatest: one class at each endpoint chose one'
)
LARGE_NOTE = (
    'rule E has a part too large for its exact search: the answer is the state of rule E that its sweeps '
    'reach, not proven to be the only one or the greatest'
)
MANY = (
    'rule E has more than one answer here, none of them the greatest, and one class at each endpoint '
    'gives none'
)
NONE = 'rule E has no answer here'
UNSWEPT = 'rule E has a part too large for its exact search here, and its sweeps reach no state of rule E'
UNSETTLED = 'rule E has no answer here that the sweeps of the part reach'


def general(part):
    """The values of a part by rule E (see the module): its one fixed point; else its greatest, with a
    note; else the fixed point that one class at each endpoint gives, with a note (`Instant.notes`, which
    the trace shows). The answer is a function of the numbers of the part alone, so the network keeps the
    answers of the parts that it met by their numbers (`_numbers`), whatever the names of their flows and
    stores: the parts of a large network repeat. A route at an endpoint that makes a request stops the run
    by name (`network.no_request`); so does a part that has none of these answers (`sharing_undetermined`)."""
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
    values, words = found
    if values is None:
        raise SimulationError(
            f'local sharing: {words}; {_described(instant, flows)}', kind='sharing_undetermined'
        )
    if words is not None:
        instant.notes.append((int(flows[0]), f'{words}; {_described(instant, flows)}'))
    return values.copy()


def _solved(instant, flows, routes):
    """(the values of a part, the note of the answer or None), or (None, why the part has no answer). A
    part without a route whose points and flows make no cycle (`_Model.forest`) has one fixed point, which
    the sweeps from the natural responses reach (`_Model.run`). The exact search finds the fixed points of
    each other part (`_searched`). Where that search is too large (SHARING_SEARCH), the part takes the
    values that its sweeps reach, where each point agrees with them (`_swept`), with a note."""
    if not routes:
        model = _Model(instant, flows, {})
        if model.forest:
            values = model.run()
            return (None, UNSETTLED) if values is None else (np.array(values, dtype=float), None)
    try:
        return _searched(instant, flows, routes)
    except SearchTooLarge:
        values = _swept(instant, flows, routes)
        return (None, UNSWEPT) if values is None else (values, LARGE_NOTE)


def _searched(instant, flows, routes):
    """(values, note) or (None, why) of a part from its fixed points (`_fixed_points`), by the rules in
    their order: its one fixed point; else its greatest (`_greatest`), with a note; else, where a point has
    more than one class, the one fixed point of the part with one class at each point, where it is a fixed
    point of the part, with a note; else none. Each of the two searches has its own limit."""
    found, continuum, endless, ranked = _fixed_points(instant, flows, routes, False, [0])
    if len(found) == 1 and not continuum:
        return _floats(next(iter(found))), None
    best = _greatest(found, endless)
    if best is not None:
        return _floats(best), GREATEST_NOTE
    many = continuum or len(found) > 1
    if many and ranked:
        single, broad, _, _ = _fixed_points(instant, flows, routes, True, [0])
        if len(single) == 1 and not broad and next(iter(single)) in found:
            return _floats(next(iter(single))), ONE_CLASS_NOTE
    return None, MANY if many else NONE


def _fixed_points(instant, flows, routes, one, count):
    """The fixed points of a part, with one class at each point where `one` is set, by the exact search
    (`_Search`): the set of their values (each a tuple of fractions, a route by its signed rate), whether
    the search found a continuum of them, whether one continuum has values without end, and whether a
    point has more than one class. The search takes each direction of each route; a fixed point where a
    route has rate zero is one only where each direction of that route gives it (2 of the definition).
    `count` holds the steps of the search of the whole part, in the directions where its groups do not
    decide (`_by_groups`)."""
    searched, broad, endless, ranked = {}, set(), False, False
    for directions in product((1, -1), repeat=len(routes)):
        model = _Model(instant, flows, dict(zip(routes, directions)), one, exact=True)
        ranked = ranked or any(point.classes > 1 for point in model.points)
        found = _by_groups(model)
        if found is None:
            search = _Search(model, count)
            search.run()
            found = search.found
            if search.continuum:
                broad.add(directions)
            endless = endless or search.endless
        signed = set()
        for each in found:
            values = list(each)
            for k, d in zip(routes, directions):
                values[k] *= d
            signed.add(tuple(values))
        searched[directions] = signed
    found, continuum = set(), False
    for directions, fixed in searched.items():
        for values in fixed:
            still = [n for n, k in enumerate(routes) if values[k] == 0]
            if values not in found and all(values in searched[other] for other in _flips(directions, still)):
                found.add(values)
                continuum = continuum or directions in broad
    return found, continuum, endless, ranked


def _flips(directions, still):
    """Each direction of the routes at the places `still` of `directions`, with the others as they are."""
    for flips in product((1, -1), repeat=len(still)):
        other = list(directions)
        for n, d in zip(still, flips):
            other[n] = d
        yield tuple(other)


def _by_groups(model):
    """The fixed points of a model in exact numbers (`_Model`) where its groups (`_groups_of`) decide them:
    where each group has one fixed point, the model has one, with zero for each flow that left the
    groups; where a group has none, the model has none. The searches of the groups share one limit
    (SHARING_SEARCH). None where the groups do not decide: the model is one group as it is, a group has
    more than one fixed point, or its search is past the limit."""
    groups = _groups_of(model)
    if groups is None:
        return None
    tol = _tolerance(model)
    count, values = [0], [_exact(0)] * len(model.flows)
    try:
        for group, numbers in groups:
            search = _Search(group, count, tol=tol)
            search.run()
            if search.continuum or len(search.found) > 1:
                return None
            if not search.found:
                return set()
            for k, value in zip(numbers, next(iter(search.found))):
                values[k] = value
    except SearchTooLarge:
        return None
    return {tuple(values)}


def _groups_of(model):
    """The groups of a model in exact numbers (`_by_groups`): each a `_Group`, with the numbers of its
    flows in the model. None where the model is one group as it is.

    A flow whose capacity is zero carries nothing at each fixed point where no offer to it and no
    request of it is below zero: its L is zero, and its D is not below zero. Its zero adds nothing to a
    sum, a supply or a target, and it holds its terms (8) and the rules of the stocks (11) at each
    state of its points. So the flow leaves the points. So does each such member of a face whose other
    side has no flow left (an empty stock that nothing fills, a full one that nothing drains): the face
    shares nothing (S = 0, 9), so its members carry nothing at each fixed point, and the face at the
    first level of its first class offers each of them zero. A capacity whose members cannot fill it, each
    at its own capacity, is free at each fixed point, or full with each member at its capacity, where
    its offers limit no member: it leaves too. So does each limiting point and each request that has no
    member left, and the pull and the push of a stock where neither has a member left. A pull or a push
    without members stays where the other one has members: the stock balances by both (11). Where a
    flow leaves the last member of a class, the states of the point with that class and without it
    match one to one, with the same offers and asks to each other member. So the fixed points of the
    model are those of its groups together, and each fixed point of the groups so is one of the model."""
    points, size = model.points, len(model.flows)
    quiet = [
        (model.want[k] is None or model.want[k] >= 0)
        and all(points[p].weight[i] >= 0 for p, i in model.places[k] if points[p].limiting)
        for k in range(size)
    ]
    idle = {k for k in range(size) if model.cap[k] == 0 and quiet[k]}
    faces = [point for point in points if point.kind in (EMPTY, FULL)]
    grown = True
    while grown:  # a face whose other side has no flow left shares nothing
        grown = False
        for point in faces:
            if all(k in idle for k, _ in point.other):
                more = {k for k in point.flow if quiet[k]} - idle
                grown = grown or bool(more)
                idle |= more
    kept = {}  # point: (members, other) without the idle flows
    for p, point in enumerate(points):
        members = [
            each for each in zip(point.flow, point.scale, point.weight, point.cls) if each[0] not in idle
        ]
        other = [(k, s) for k, s in point.other if k not in idle]
        if point.kind == CAPACITY and sum(s * model.cap[k] for k, s, _, _ in members) <= point.amount:
            continue
        if not members and point.kind in (CAPACITY, EMPTY, FULL, REQUEST):
            continue
        kept[p] = members, other
    for unit in model.units:
        raising = [p for p in unit[2:] if p in kept] if len(unit) == 4 else []
        if not any(kept[p][0] for p in raising):
            for p in raising:
                del kept[p]
    parent = list(range(size))

    def root(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    for members, other in kept.values():
        joined = [k for k, *_ in members] + [k for k, _ in other]
        for k in joined[1:]:
            parent[root(k)] = root(joined[0])
    found = {}
    for k in range(size):
        if k not in idle:
            found.setdefault(root(k), []).append(k)
    if not idle and len(kept) == len(points) and len(found) == 1:
        return None
    return [(_Group(model, numbers, kept), numbers) for numbers in found.values()]


def _greatest(found, endless):
    """The greatest fixed point (the ruling R2 under change 36): each flow carries at least as much as in
    every other, and no flow has both signs among them. None where there is none, or where a continuum of
    them has values without end. The greatest point of a continuum with an end is one of its corners,
    which the search keeps (`_Search._leaf`)."""
    if not found or endless:
        return None
    points = list(found)
    for k in range(len(points[0])):
        if any(each[k] > 0 for each in points) and any(each[k] < 0 for each in points):
            return None
    return next(
        (each for each in points if all(abs(x) >= abs(y) for other in points for x, y in zip(each, other))),
        None,
    )


def _floats(values):
    return np.array([float(v) for v in values], dtype=float)


def _swept(instant, flows, routes):
    """The values of a part too large for the exact search: those that the sweeps from the natural
    responses reach in each direction of the routes, where each point agrees with them
    (`_Model.agrees`), each made exact where the exact search finds one fixed point near them (`_near`).
    Values that leave a route at rate zero hold only where the exact search near them finds them with
    each direction of that route too (2 of the definition). None unless exactly one answer is left.
    The exact search near the same values in the same direction runs once (`near`): the sweeps of
    each direction can reach the values of another."""
    kept, size, searched = [], 0.0, {}

    def near(directions, values):
        key = (directions, tuple(values))
        if key not in searched:
            searched[key] = _near(instant, flows, dict(zip(routes, directions)), values)
        return None if searched[key] is None else list(searched[key])

    for directions in product((1, -1), repeat=len(routes)):
        model = _Model(instant, flows, dict(zip(routes, directions)))
        values = model.run()
        if values is None or not model.agrees():
            continue
        size = max(size, model.size)
        exact = near(directions, values)
        values = values if exact is None else exact
        still = [n for n, k in enumerate(routes) if values[k] == 0]
        if any(near(other, values) != values for other in _flips(directions, still) if other != directions):
            continue
        for k, d in zip(routes, directions):
            values[k] *= d
        if not any(_agree(values, each, SHARING_AGREE, size) for each in kept):
            kept.append(values)
    return np.array(kept[0], dtype=float) if len(kept) == 1 else None


def _near(instant, flows, directions, values):
    """The one fixed point of a part in one direction of its routes that the exact search finds within
    its tolerance of `values` (`_Search` with `near`), in floats: so a value that the sweeps bring near
    zero is zero. None where it finds none or more than one."""
    search = _Search(_Model(instant, flows, directions, exact=True), [0], values)
    try:
        search.run()
    except SearchTooLarge:
        return None
    if len(search.found) == 1 and not search.continuum:
        return [float(v) for v in next(iter(search.found))]
    return None


def _agree(a, b, part, size=0.0, least=None):
    """Whether two lists of values are one: each two differ by no more than `part` of their largest
    finite size, or of `size` where that is larger, and the absolute error of each value in `least`
    (none where it is None). The sweeps give the size of their values (`_Model.size`); the checked run
    gives the band of a part (`_band`)."""
    scale = max((abs(x) for x in (*a, *b) if abs(x) < math.inf), default=0.0)
    scale = max(scale, size)
    least = [0.0] * len(a) if least is None else least
    return all(x == y or abs(x - y) <= part * scale + e for x, y, e in zip(a, b, least))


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

    def start(self):
        """The natural response, from which the sweeps start (`_Model.run`): no limit from a limiting
        point, and each raising point inactive."""
        self.response = [math.inf] * len(self.flow) if self.limiting else list(self.weight)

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
    of each point in one class. With `exact`, each number of the instant is the exact fraction of its
    float (`_exact`), for the exact search (`_Search`); the responses and the sweeps are of floats."""

    def __init__(self, instant, flows, directions, one=False, exact=False):
        net, asked = instant.net, instant.asked
        request, capacity, extra = asked.request, instant.capacity, instant.extra
        number = _exact if exact else float
        unit, nothing = number(1), number(0)
        size = len(flows)
        self.instant, self.flows, self.directions = instant, flows, directions
        self.cap, self.want = [nothing] * size, [nothing] * size
        ends = {}  # (side, store): [(flow number, connection, scale, weight)]
        for k, f in enumerate(flows):
            mine = instant._connections(f)
            kind = net.kinds[f]
            if kind == network.LEGS:
                found = [(c, number(request[c])) for c in mine if request[c] > 0]
                # The fraction is at most one, and each leg's capacity holds its rate: zero when no leg
                # asks anything.
                self.cap[k] = min([unit, *(number(capacity[c]) / r for c, r in found)]) if found else nothing
                self.want[k] = None
            else:
                c = mine[0] if kind == network.DIRECTED or directions[k] > 0 else mine[1]
                found = [(c, unit)]
                self.cap[k] = number(capacity[c])
                self.want[k] = max(number(request[c]), number(extra[c]))
            for c, sigma in found:
                if not instant.carries[c]:
                    continue  # it carries nothing, and it is no member of a point (`network.carrying`)
                for side, s in ((network.OUT, net.source[c]), (network.IN, net.sink[c])):
                    if s >= 0:
                        ends.setdefault((side, int(s)), []).append((k, int(c), sigma, number(request[c])))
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
            if instant.counts[side][s] < 2:
                continue  # the settings of an endpoint of one connection are its own (`lone_ends`)
            members = [(k, sigma, w, rank(side, s, c)) for k, c, sigma, w in here]
            if math.isfinite(asked.end_capacity[side][s]):
                units.append((add(CAPACITY, members, number(asked.end_capacity[side][s])),))
            if asked.end_request[side][s] > 0:
                units.append((add(REQUEST, members, number(asked.end_request[side][s])),))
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

    @staticmethod
    def _nets(ends, s, rank):
        """The members of the faces of store s: each flow by its net connection there (its outflows less
        its inflows), (flow number, scale, weight, class), as net outflows and net inflows; a flow whose
        connections balance at the store is in neither."""
        found = {}
        for side, sign in ((network.OUT, 1), (network.IN, -1)):
            for k, c, sigma, w in ends.get((side, s), ()):
                at = found.setdefault(k, [0, 0, {}])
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
        """Whether the units and the flows that they read make no cycle (then one fixed point holds). Two
        points of one unit that limit and raise the same two flows or more (the full face and the pull of a
        junction, its empty face and its push) are a cycle too: each stops at its own level on one sum, so
        a member raised by another point can take what the other members leave."""
        points = self.points
        for unit in self.units:
            held = [p for p in unit if p is not None]
            for p in held:
                for q in held:
                    if (
                        points[p].limiting
                        and not points[q].limiting
                        and len(set(points[p].flow)) > 1
                        and set(points[p].flow) == set(points[q].flow)
                    ):
                        return False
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
        limit = self.cap[k]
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

    def run(self):
        """The values after sweeps of the units from the natural responses (`_Point.start`), in turn
        forward and backward, until no response and no value moves by more than SHARING_SETTLED of the
        largest finite value that the sweeps have given (`size`): None where they do not settle in
        SHARING_SWEEPS sweeps, or settle at a value without a limit. The size is of the values alone: an
        offer or an ask, and a value at the start, can be as large as a capacity that limits nothing
        until the points that it reads respond."""
        for point in self.points:
            point.start()
        before = self.state() + self.values()
        count = len(self.flows)
        size, units = 0.0, self.units
        for sweep in range(SHARING_SWEEPS):
            for unit in units if sweep % 2 == 0 else units[::-1]:
                self._respond(unit)
            after = self.state() + self.values()
            values = after[len(after) - count :]
            size = max(size, max((abs(v) for v in values if abs(v) < math.inf), default=0.0))
            if _agree(before, after, SHARING_SETTLED, size):
                self.size = size
                return None if any(abs(v) == math.inf for v in values) else values
            before = after
        return None

    def agrees(self):
        """Whether each point agrees with the state of the last sweeps (`run`): one more response of
        each unit moves no response and no value by more than SHARING_AGREE of their size."""
        before = self.state() + self.values()
        for unit in self.units:
            self._respond(unit)
        return _agree(before, self.state() + self.values(), SHARING_AGREE, self.size)


class _Group:
    """A group of the flows of a model in exact numbers (`_groups_of`), by their numbers in the model, with
    the points that stay among them (`kept`: each point of the model with its members and its other
    flows that stay): what the search reads of a model (`_Search`)."""

    def __init__(self, model, numbers, kept):
        index = {k: n for n, k in enumerate(numbers)}
        self.flows = [model.flows[k] for k in numbers]
        self.cap = [model.cap[k] for k in numbers]
        self.want = [model.want[k] for k in numbers]
        self.points, placed = [], {}
        for p, (members, other) in kept.items():
            if (members[0][0] if members else other[0][0]) not in index:
                continue
            placed[p] = len(self.points)
            point = model.points[p]
            self.points.append(
                _Point(
                    point.kind,
                    [(index[k], s, w, c) for k, s, w, c in members],
                    point.amount,
                    [(index[k], s) for k, s in other],
                )
            )
        self.units = []
        for unit in model.units:
            mapped = tuple(placed.get(p) for p in unit)
            if any(p is not None for p in mapped):
                self.units.append(mapped)
        self.places = [[] for _ in numbers]
        for p, point in enumerate(self.points):
            for i, k in enumerate(point.flow):
                self.places[k].append((p, i))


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


# ---- the exact search of rule E ------------------------------------------------------------------


def _exact(x):
    """A number of the instant as the exact fraction of its float; an infinity stays a float."""
    x = float(x)
    return x if math.isinf(x) else Fraction(x)


class _State:
    """A node of the search (`_Search`): the state of each point (None until a flow takes a term of it),
    the term of each flow as an affine form of the levels in floats and its reason, the bounds of the
    level of each point that stops in a tier, the constraints of several levels (form ≤ 0), and the
    flags of the stocks: (`cut_out`, `cut_in`, `pushed` or `pulled`, stock)."""

    __slots__ = ('flags', 'hi', 'lo', 'multi', 'reason', 'regime', 'value')

    def __init__(self, regime, value, reason, lo, hi, multi, flags):
        self.regime, self.value, self.reason = regime, value, reason
        self.lo, self.hi, self.multi, self.flags = lo, hi, multi, flags

    def copy(self):
        return _State(
            list(self.regime),
            list(self.value),
            list(self.reason),
            dict(self.lo),
            dict(self.hi),
            list(self.multi),
            set(self.flags),
        )


def _tolerance(model):
    """The tolerance of the search of a model in exact numbers in floats (`_Search`): a part in 1e9 of
    the sum of its numbers."""
    numbers = [x for x in (*model.cap, *model.want) if x is not None and x < math.inf]
    for p in model.points:
        numbers += [abs(w) for w in p.weight] + ([p.amount] if p.amount is not None else [])
    return SHARING_EXACT_PART * float(1 + sum(numbers))


class _Search:
    """The fixed points of rule E of a model in exact numbers (`_Model` with `exact`), by the search of
    the oracle (`tests/reference/sharing.py`, `_Search`), which this follows. Each flow in turn takes
    each term that can be its value: its capacity, its request, the offer of one of its limiting points
    or the ask of one of its raising points. A point without a state takes the state of the term that a
    flow takes: a tier, whose level is a variable. The terms of the flows (8), the conditions of the
    points (9) and the rules of the stocks (10, 11) bound the levels. At a leaf each flow has its term:
    the leaf solves its levels exactly, and keeps the values where the states are a fixed point by the
    definition (`_check`). The search prunes in floats, within `tol` of the size of the part
    (`_tolerance`; a group of a part keeps that of the part): by the bounds of the levels, by the
    condition of each point whose flows do not all have a term yet, with each other flow within its
    bounds (`_partial`), and so by the balance of each set of junctions that flows join (`_balances`).
    The leaves are exact. `found` holds the values of each fixed point (a tuple of
    fractions), `continuum` whether a leaf holds more than one, and `endless` whether the values of such
    a leaf have no end. Each step (a term that a flow tries, a solve of the levels of a leaf) counts in
    `count`: past SHARING_SEARCH, `SearchTooLarge`. With `near`, a value of each flow, the search keeps
    each term within `tol` of it (`_swept`)."""

    def __init__(self, model, count, near=None, tol=None):
        self.model, self.count, self.near = model, count, near
        points, size = model.points, len(model.flows)
        self.legs = [model.want[k] is None for k in range(size)]
        self.fcap = [float(x) for x in model.cap]
        self.fwant = [None if x is None else float(x) for x in model.want]
        self.members = [list(zip(p.flow, p.scale, p.weight, p.cls)) for p in points]
        self.fmembers = [[(k, float(s), float(w), c) for k, s, w, c in each] for each in self.members]
        self.fother = [[(k, float(s)) for k, s in p.other] for p in points]
        self.famount = [None if p.amount is None else float(p.amount) for p in points]
        # The stock of each point of a store, and the points of each stock: (empty, full, pull, push).
        self.stocks = [unit for unit in model.units if len(unit) == 4]
        self.stock = [None] * len(points)
        for n, unit in enumerate(self.stocks):
            for p in unit:
                if p is not None:
                    self.stock[p] = n
        self.tol = _tolerance(model) if tol is None else tol
        # A flow is limitable when it has a limit of its own or a limiting point; it is raised by its
        # raising points, and raisable where it can take more than its request: a raising point raises
        # it, or an endpoint that it alone serves asks more (`lone_ends`). A flow with legs is neither.
        self.limitable = [model.cap[k] < math.inf for k in range(size)]
        self.raised = [False] * size
        self.raisable = [False] * size
        for k in range(size):
            for p, i in model.places[k]:
                if points[p].limiting:
                    self.limitable[k] = True
                elif not self.legs[k]:
                    self.raised[k] = self.raisable[k] = True
                if not self.legs[k] and points[p].weight[i] < model.want[k]:
                    self.raisable[k] = True
        # The bounds of the value of each flow at each fixed point: its request where nothing limits it,
        # and at most its capacity, and its request where nothing raises it.
        self.low = [self.fwant[k] if not self.limitable[k] and not self.legs[k] else 0.0 for k in range(size)]
        self.high = [
            self.fcap[k] if self.legs[k] or self.raised[k] else min(self.fcap[k], self.fwant[k])
            for k in range(size)
        ]
        self.order = self._order()
        position = {k: n for n, k in enumerate(self.order)}
        self.position = position
        # The points whose flows all have terms once the flow at each place of the order has one (their
        # conditions hold from there on), and the points that the flow at each place meets before then.
        self.complete = [[] for _ in self.order]
        self.touched = [[] for _ in self.order]
        for p in range(len(points)):
            places = {position[k] for k in self._flows_of(p)}
            last = max(places)
            self.complete[last].append(p)
            for n in places - {last}:
                self.touched[n].append(p)
        self.balances = self._balances()
        self.found = set()
        self.continuum = False
        self.endless = False

    def _flows_of(self, p):
        return {k for k, *_ in self.members[p]} | {k for k, _ in self.model.points[p].other}

    def _balances(self):
        """The sum of the balances of each set of two junctions or more that flows join (stocks on both
        bounds, with both faces): {flow: its net outflow from the set, in floats}. A junction passes what
        it takes in at each fixed point (its empty face: what flows out is at most what flows in; its full
        face: the mirror), so each sum is zero there. The flows between the junctions of a set cancel in
        the sum: flows without a limit that go round two junctions leave each face's condition alone
        without a bound, and the sum bounds what the set takes in and gives out (`_balanced`)."""
        nets = []
        for empty, full, _, _ in self.stocks:
            if empty is not None and full is not None:
                net = {}
                for k, sigma, _, _ in self.members[empty]:
                    net[k] = net.get(k, 0) + sigma
                for k, sigma in self.model.points[empty].other:
                    net[k] = net.get(k, 0) - sigma
                nets.append(net)
        sets = []  # (the flows, the nets of the junctions) of each set that flows join
        for net in nets:
            flows, joined = set(net), [net]
            for other in [each for each in sets if each[0] & flows]:
                sets.remove(other)
                flows |= other[0]
                joined += other[1]
            sets.append((flows, joined))
        found = []
        for _, joined in sets:
            if len(joined) > 1:
                total = {}
                for net in joined:
                    for k, sigma in net.items():
                        total[k] = total.get(k, 0) + sigma
                found.append({k: float(sigma) for k, sigma in total.items() if sigma != 0})
        return found

    def _order(self):
        """The flows in the order of the search: from the flow with the most points, through the flows
        that share a point with one already in it."""
        model = self.model
        near = [set() for _ in model.flows]
        for p in range(len(model.points)):
            flows = self._flows_of(p)
            for k in flows:
                near[k] |= flows - {k}
        left, found = set(range(len(model.flows))), []
        while left:
            start = max(sorted(left), key=lambda k: len(model.places[k]))
            queue = [start]
            left.discard(start)
            while queue:
                k = queue.pop(0)
                found.append(k)
                for g in sorted(near[k]):
                    if g in left:
                        left.discard(g)
                        queue.append(g)
        return found

    def _step(self, steps=1):
        self.count[0] += steps
        if self.count[0] > SHARING_SEARCH:
            raise SearchTooLarge

    def run(self):
        points, flows = len(self.model.points), len(self.model.flows)
        self._visit(0, _State([None] * points, [None] * flows, [None] * flows, {}, {}, [], set()))

    # -- the bounds of the levels, in floats

    def _require(self, state, form):
        """Add form ≤ 0 (within `tol`); False where no level can hold it."""
        tol = self.tol
        variables = [v for v in form if v is not None]
        if not variables:
            return form[None] <= tol
        if len(variables) == 1:
            v = variables[0]
            a = form[v]
            bound = (tol - form[None]) / a
            if a > 0:
                if bound < state.hi[v]:
                    state.hi[v] = bound
            elif bound > state.lo[v]:
                state.lo[v] = bound
            return state.lo[v] <= state.hi[v]
        state.multi.append(form)
        return self._propagate(state)

    def _propagate(self, state):
        """Tighten the bounds of the levels by the constraints of several levels (a few rounds)."""
        tol, lo, hi = self.tol, state.lo, state.hi
        for _ in range(3):
            changed = False
            for form in state.multi:
                parts, rest, unbounded = [], form[None], 0
                for v, a in form.items():
                    if v is None:
                        continue
                    least = a * lo[v] if a > 0 else (-math.inf if hi[v] == math.inf else a * hi[v])
                    if least == -math.inf:
                        unbounded += 1
                    else:
                        rest += least
                    parts.append((v, a, least))
                if unbounded == 0 and rest > tol:
                    return False
                for v, a, least in parts:
                    if unbounded > (1 if least == -math.inf else 0):
                        continue
                    bound = (tol - rest + (least if least != -math.inf else 0.0)) / a
                    if a > 0 and bound < hi[v]:
                        hi[v], changed = bound, True
                    elif a < 0 and bound > lo[v]:
                        lo[v], changed = bound, True
                    if lo[v] > hi[v]:
                        return False
            if not changed:
                return True
        return True

    def _at_most(self, state, x, y):
        """Require x ≤ y for terms (None: no limit)."""
        if y is None:
            return True
        if x is None:
            return False
        return self._require(state, _plus(x, y, -1))

    # -- the rules of the stocks (10, 11)

    def _rules(self, state, stock):
        """Whether the flags of a stock and the states of its raising points hold the rules of the
        stocks: its two faces do not both cut a flow; a cut face saturates the raising point of the other
        side, and a flow at the ask of a raising point leaves the other one inactive. A raising point
        without a state takes one at the leaf (`_settle`): where a face cuts a flow, none of the members
        of the raising point of the other side is at a term of its D."""
        flags = state.flags
        _, _, pull, push = self.stocks[stock]
        cut_out, cut_in = ('cut_out', stock) in flags, ('cut_in', stock) in flags
        if cut_out and cut_in:
            return False
        for p, cut, other in ((pull, cut_out, 'pushed'), (push, cut_in, 'pulled')):
            if p is None:
                continue
            regime = state.regime[p]
            if regime is None:
                if cut and any(self._demanded(state, k) for k, *_ in self.members[p]):
                    return False
                continue
            if cut and regime[0] != 'saturated':
                return False
            if (other, stock) in flags and regime[0] != 'inactive':
                return False
        return True

    def _demanded(self, state, k):
        """Whether flow k is at a term of its D."""
        reason = state.reason[k]
        return reason is not None and not self.legs[k] and reason[0] in ('request', 'ask')

    # -- the search over the flows

    def _visit(self, n, state):
        if n == len(self.order):
            self._leaf(state)
            return
        self._reasons(n, self.order[n], state)

    def _set(self, state, p, regime):
        """Point p takes a state. The flows that have terms hold its offers (each is at most its offer)
        or its asks (a flow at a term of its D takes at least each ask)."""
        point = self.model.points[p]
        state.regime[p] = regime
        if regime[0] in ('own', 'excess'):
            state.lo[p] = 0.0
            state.hi[p] = 1.0 if regime[0] == 'own' else math.inf
        for k, sigma, w, j in self.fmembers[p]:
            if state.value[k] is None:
                continue
            if point.limiting:
                if not self._at_most(state, state.value[k], _form(_offer(regime, j, w, True), p, sigma)):
                    return False
            elif self._demanded(state, k) and not self._at_most(
                state, _form(_ask(regime, j, w, True), p, sigma), state.value[k]
            ):
                return False
        return point.kind not in (PULL, PUSH) or self._rules(state, self.stock[p])

    def _terms(self, k, state):
        """The terms of L and of D of flow k from its own limit and request and from its points that
        have a state, as forms of the levels (None: no limit). D is None for a flow with legs."""
        points = self.model.points
        limits = [] if self.fcap[k] == math.inf else [{None: self.fcap[k]}]
        demands = None if self.legs[k] else [{None: self.fwant[k]}]
        for p, i in self.model.places[k]:
            regime = state.regime[p]
            if regime is None:
                continue
            _, sigma, w, j = self.fmembers[p][i]
            if points[p].limiting:
                offer = _offer(regime, j, w, True)
                if offer is not None:
                    limits.append(_form(offer, p, sigma))
            elif demands is not None:
                demands.append(_form(_ask(regime, j, w, True), p, sigma))
        return limits, demands

    def _reasons(self, n, k, state):
        """Flow k takes each term that can be its value: its own limit or request, or the offer or the
        ask of one of its points, which takes a state for it where it has none."""
        points = self.model.points
        raised = self.raised[k]
        if self.fcap[k] < math.inf:
            self._try(n, k, ('cap',), {None: self.fcap[k]}, state, None, raised)
        if not self.legs[k]:
            self._try(n, k, ('request',), {None: self.fwant[k]}, state, None, raised)
        for p, i in self.model.places[k]:
            point, regime = points[p], state.regime[p]
            _, sigma, w, j = self.fmembers[p][i]
            if point.limiting:
                if regime is not None:
                    options = [regime]
                else:
                    options = [('own', m) for m in range(point.classes)]
                    options += [('excess', m) for m in range(j + 1) if self._excess(p, m)]
                for option in options:
                    offer = _offer(option, j, w, True)
                    if offer is not None:
                        setting = None if regime else (p, option)
                        self._try(n, k, ('offer', p, i), _form(offer, p, sigma), state, setting, raised)
            elif not self.legs[k]:
                option = ('excess', j)
                if (regime is not None and regime != option) or (regime is None and not self._raise(p, j)):
                    continue
                form = _form(_ask(option, j, w, True), p, sigma)
                self._try(n, k, ('ask', p, i), form, state, None if regime else (p, option), raised)

    def _excess(self, p, j):
        """Whether limiting point p can stop in excess(Cj): a member of Cj can take more than its weight
        (else the point is free or stops in an own tier)."""
        return any(self.raisable[k] for k, _, _, c in self.members[p] if c == j)

    def _raise(self, p, j):
        """Whether raising point p can stop in excess(Cj): each member of a class before Cj, which it
        asks without limit, has a limit."""
        return all(self.limitable[k] for k, _, _, c in self.members[p] if c < j)

    def _try(self, n, k, label, form, state, setting, raised):
        """Flow k takes `form`: it is at most each term of its L, and at a term of its D, at least each
        other one; at a term of its L, at most its request where nothing raises it."""
        self._step()
        branch = state.copy()
        if setting is not None and not self._set(branch, *setting):
            return
        limits, demands = self._terms(k, branch)
        if not all(self._at_most(branch, form, other) for other in limits):
            return
        if label[0] in ('request', 'ask'):
            if not all(self._at_most(branch, other, form) for other in demands):
                return
        elif demands is not None and not raised and not self._at_most(branch, form, demands[0]):
            return
        if self.near is not None:
            x = self.near[k]
            if not (
                self._require(branch, _plus(form, {None: -x}))
                and self._require(branch, _plus({None: x}, form, -1))
            ):
                return
        self._chosen(n, k, label, form, branch)

    def _chosen(self, n, k, label, form, state):
        """Flow k takes the term `form` (its reason `label`); the rules of the stocks and the conditions
        of the points follow."""
        points = self.model.points
        state.value[k], state.reason[k] = form, label
        if self._demanded(state, k):
            for p, _ in self.model.places[k]:
                if points[p].kind in (PULL, PUSH) and not self._rules(state, self.stock[p]):
                    return
        if label[0] in ('offer', 'ask'):
            p = label[1]
            flag = {EMPTY: 'cut_out', FULL: 'cut_in', PUSH: 'pushed', PULL: 'pulled'}.get(points[p].kind)
            if flag is not None:
                state.flags.add((flag, self.stock[p]))
                if not self._rules(state, self.stock[p]):
                    return
        for p in self.complete[n]:
            condition = self._condition(state, p)
            if condition is None:
                continue
            equal, gap = condition
            if not self._require(state, gap):
                return
            if equal and not self._require(state, _plus({None: 0.0}, gap, -1)):
                return
        for p in self.touched[n]:
            if not self._partial(state, p, n):
                return
        if not all(self._balanced(state, total, n) for total in self.balances):
            return
        self._visit(n + 1, state)

    # -- the conditions of the points (9)

    def _condition(self, state, p, values=None):
        """The condition of point p in its state: (True, form) for form = 0, (False, form) for form ≤ 0,
        or None where it adds nothing here (an inactive pull or push: the face of its stock holds it; a
        saturated one whose stock cuts a flow: the cut holds it; a raising point without a state: the leaf
        gives it one). A limiting point without a state is free. In floats, or exact with `values`, the
        exact forms of the terms of the flows."""
        point = self.model.points[p]
        regime = state.regime[p]
        if regime is None and not point.limiting:
            return None
        kind = 'free' if regime is None else regime[0]
        if values is None:
            values, members, other = state.value, self.fmembers[p], self.fother[p]
            amount = self.famount[p]
        else:
            members, other, amount = self.members[p], point.other, point.amount
        sigma = {None: 0}
        for k, s, _, _ in members:
            sigma = _plus(sigma, values[k], s)
        if point.kind in (CAPACITY, REQUEST):
            gap = _plus(sigma, {None: amount}, -1)
        else:
            gap = sigma
            for k, s in other:
                gap = _plus(gap, values[k], -s)
        if kind in ('own', 'excess'):
            return True, gap
        if kind == 'free':
            return False, gap
        if point.kind == REQUEST:
            return False, (_plus({None: 0}, gap, -1) if kind == 'inactive' else gap)
        cut = ('cut_out' if point.kind == PULL else 'cut_in', self.stock[p])
        if kind == 'saturated' and cut not in state.flags:
            return False, gap
        return None

    def _partial(self, state, p, n):
        """The condition of point p while some of its flows have no term yet (after place n of the
        order): each of those within its bounds (`low`, `_high`)."""
        point = self.model.points[p]
        regime = state.regime[p]
        if regime is None and not point.limiting:
            return True
        kind = 'free' if regime is None else regime[0]
        if kind in ('own', 'excess'):
            at_most, at_least = True, True
        elif kind == 'free':
            at_most, at_least = True, False
        elif point.kind == REQUEST:
            at_most, at_least = kind == 'saturated', kind == 'inactive'
        elif (
            kind == 'saturated'
            and ('cut_out' if point.kind == PULL else 'cut_in', self.stock[p]) not in state.flags
        ):
            at_most, at_least = True, False
        else:
            return True
        position = self.position
        # The sum of the members (sigma) less the supply or the target (other), with the flows that have
        # terms as forms and the others between their bounds.
        known, least, most = {None: 0.0}, 0.0, 0.0
        for k, s, _, _ in self.fmembers[p]:
            if position[k] <= n:
                known = _plus(known, state.value[k], s)
            else:
                least += s * self.low[k]
                most += s * self._high(state, k)
        if point.kind in (CAPACITY, REQUEST):
            known = _plus(known, {None: self.famount[p]}, -1)
        else:
            for k, s in self.fother[p]:
                if position[k] <= n:
                    known = _plus(known, state.value[k], -s)
                else:
                    least -= s * self._high(state, k)
                    most -= s * self.low[k]
        if at_most and least > -math.inf and not self._require(state, _plus(known, {None: least})):
            return False
        return not (
            at_least and most < math.inf and not self._require(state, _plus({None: -most}, known, -1))
        )

    def _balanced(self, state, total, n):
        """Whether the sum of the balances of a set of junctions (`_balances`) can be zero after place n of
        the order, with each flow that has no term yet within its bounds (`low`, `_high`)."""
        known, least, most = {None: 0.0}, 0.0, 0.0
        for k, c in total.items():
            if self.position[k] <= n:
                known = _plus(known, state.value[k], c)
            elif c > 0:
                least += c * self.low[k]
                most += c * self._high(state, k)
            else:
                least += c * self._high(state, k)
                most += c * self.low[k]
        if least > -math.inf and not self._require(state, _plus(known, {None: least})):
            return False
        return most == math.inf or self._require(state, _plus({None: -most}, known, -1))

    def _high(self, state, k):
        """A bound of the value of flow k (no term yet) at the states of the points so far: its own bound,
        and the most that each limiting point with a state offers it within the bounds of its level."""
        high = self.high[k]
        points = self.model.points
        for p, i in self.model.places[k]:
            regime = state.regime[p]
            if regime is None or not points[p].limiting:
                continue
            _, sigma, w, j = self.fmembers[p][i]
            offer = _offer(regime, j, w, True)
            if offer is not None:
                slope, base = offer
                high = min(high, (base if not slope else slope * state.hi[p] + base) / sigma)
        return high

    # -- a leaf, exactly

    def _exact_form(self, state, k):
        """The term of flow k at a leaf as an exact form of the levels."""
        label = state.reason[k]
        if label[0] == 'cap':
            return {None: self.model.cap[k]}
        if label[0] == 'request':
            return {None: self.model.want[k]}
        p, i = label[1], label[2]
        _, sigma, w, j = self.members[p][i]
        return _form((_offer if label[0] == 'offer' else _ask)(state.regime[p], j, w, True), p, sigma)

    def _leaf(self, state):
        """Each flow has its term: the levels that hold the terms (8) and the conditions (9) exactly, and
        the fixed points among them (`_fixed`, `_check`). Where the levels can move, the corners of
        their set, its middle and points out along its open directions are tried (`_points`, `_rays`)."""
        model = self.model
        points = model.points
        forms = [self._exact_form(state, k) for k in range(len(model.flows))]
        equations, constraints = [], []
        for k, form in enumerate(forms):
            demanded = self._demanded(state, k)
            if model.cap[k] < math.inf:
                constraints.append(_plus(form, {None: model.cap[k]}, -1))
            if demanded:
                constraints.append(_plus({None: model.want[k]}, form, -1))
            elif not self.legs[k] and not self.raised[k]:
                constraints.append(_plus(form, {None: model.want[k]}, -1))
            for p, i in model.places[k]:
                regime = state.regime[p]
                if regime is None:
                    continue
                _, sigma, w, j = self.members[p][i]
                if points[p].limiting:
                    offer = _offer(regime, j, w, True)
                    if offer is not None:
                        constraints.append(_plus(form, _form(offer, p, sigma), -1))
                elif demanded:
                    ask = _ask(regime, j, w, True)
                    if ask is None:
                        return
                    constraints.append(_plus(_form(ask, p, sigma), form, -1))
        for p in range(len(points)):
            condition = self._condition(state, p, forms)
            if condition is not None:
                (equations if condition[0] else constraints).append(condition[1])
        levels = sorted(state.lo)
        self._step()
        solved = _solve_linear(equations, levels)
        if solved is None:
            return
        start, basis = solved
        if not basis and tuple(_value(form, start) for form in forms) in self.found:
            return  # the one point of the leaf is a fixed point that another leaf holds
        for v in levels:
            constraints.append({v: Fraction(-1), None: Fraction(0)})
            if state.regime[v][0] == 'own':
                constraints.append({v: Fraction(1), None: Fraction(-1)})
        rows = _rows(constraints, start, basis)
        if rows is None:
            return
        d = len(basis)
        self._step(math.comb(len(rows), d) if d > 1 else 1)
        corners = _points(rows, d)
        distinct = {}
        for theta in corners:
            at = dict(start)
            for t, direction in zip(theta, basis):
                for v, c in direction.items():
                    at[v] += t * c
            values = tuple(_value(form, at) for form in forms)
            if values in distinct:
                continue
            if values in self.found:  # a fixed point that another leaf holds: no need to test it again
                distinct[values] = None
                continue
            states = self._fixed(state, values, at)
            if states is not None and not self._check(values, states):
                distinct[values] = states
        if len(distinct) > 1:
            self.continuum = True
            self._step(math.comb(len(rows), d - 1) if d > 1 else 1)
            for ray in _rays(rows, d):
                moved = {
                    v: sum((t * direction[v] for t, direction in zip(ray, basis)), Fraction(0))
                    for v in levels
                }
                if any(c * moved.get(v, 0) for form in forms for v, c in form.items() if v is not None):
                    self.endless = True
        self.found.update(distinct)

    def _fixed(self, state, values, levels):
        """The states of the points of a leaf at the levels, or None: a raising point that no flow is at
        the ask of takes the state of its sums (`_settle`)."""
        points = self.model.points
        states, unset = [], []
        for p, point in enumerate(points):
            regime = state.regime[p]
            if regime is None:
                states.append(('free',) if point.limiting else ('inactive',))
                if not point.limiting:
                    unset.append(p)
            else:
                states.append((*regime, levels[p]))
        # A target reads the states of the others, so the raising points settle in rounds.
        for _ in range(len(unset) + 2):
            changed = False
            for p in unset:
                regime = self._settle(state, p, values, states)
                if regime is None:
                    return None
                if regime != states[p]:
                    states[p], changed = regime, True
            if not changed:
                break
        return tuple(states)

    def _settle(self, state, p, values, states):
        """The state of a raising point that no flow is at the ask of: inactive where its sum is above its
        target, saturated where below; at the target, the state that asks the most of the flows at a
        limit (excess(Cj) at 0, with each class before Cj at a limit) and no more than each other flow
        takes. The rules of its stock come first (10, 11)."""
        point = self.model.points[p]
        held, counts = [0] * point.classes, [0] * point.classes
        for k, _, _, j in self.members[p]:
            counts[j] += 1
            if not self._demanded(state, k):
                held[j] += 1
        reach = 0  # the classes before Cj are all at a limit for each j ≤ reach
        while reach < point.classes and held[reach] == counts[reach]:
            reach += 1
        best = ('saturated',) if reach == point.classes else ('excess', reach, Fraction(0))
        if point.kind in (PULL, PUSH):
            cut, other = ('cut_out', 'pushed') if point.kind == PULL else ('cut_in', 'pulled')
            if (cut, self.stock[p]) in state.flags:
                return ('saturated',) if reach == point.classes else None
            if (other, self.stock[p]) in state.flags:
                return ('inactive',)
        target = self._target(values, states, p)
        sigma = sum((s * values[k] for k, s, _, _ in self.members[p]), Fraction(0))
        if sigma > target:
            return ('inactive',)
        if sigma < target:
            return ('saturated',) if reach == point.classes else None
        return best if reach > 0 else ('inactive',)

    # -- the definition (8 to 11)

    def _bounds(self, states, k, without=()):
        """L and D of flow k (8) at the states of the points, with their levels, without the points
        `without`."""
        model = self.model
        limit = model.cap[k]
        demand = math.inf if self.legs[k] else model.want[k]
        for p, i in model.places[k]:
            if p in without:
                continue
            _, sigma, w, j = self.members[p][i]
            if model.points[p].limiting:
                offer = _offer(states[p], j, w, False)
                if offer is not None:
                    limit = min(limit, offer[1] / sigma)
            elif not self.legs[k]:
                ask = _ask(states[p], j, w, False)
                demand = max(demand, math.inf if ask is None else ask[1] / sigma)
        return limit, demand

    def _target(self, values, states, p):
        """The target T of raising point p (3, 10): its request, or what the other side of its stock wants
        without the opposite face and the opposite raising point of the same stock."""
        point = self.model.points[p]
        if point.kind == REQUEST:
            return point.amount
        empty, full, pull, push = self.stocks[self.stock[p]]
        exclude = (empty, push) if point.kind == PULL else (full, pull)
        target = Fraction(0)
        for k, s in point.other:
            want = min(self._bounds(states, k, exclude))
            if want == math.inf:
                return math.inf
            target += s * want
        return target

    def _check(self, values, states):
        """Whether the values and the states break the definition (8 to 11): False for a fixed point."""
        model = self.model
        points = model.points
        for state in states:
            if state[0] == 'own' and not 0 <= state[2] <= 1:
                return True
            if state[0] == 'excess' and state[2] < 0:
                return True
        for k in range(len(model.flows)):
            if values[k] < 0 or min(self._bounds(states, k)) != values[k]:
                return True
        for p, point in enumerate(points):
            sigma = sum((s * values[k] for k, s, _, _ in self.members[p]), Fraction(0))
            if point.limiting:
                supply = (
                    point.amount
                    if point.kind == CAPACITY
                    else sum((s * values[k] for k, s in point.other), Fraction(0))
                )
                if sigma > supply or (states[p][0] != 'free' and sigma != supply):
                    return True
                continue
            target = self._target(values, states, p)
            kind = states[p][0]
            if (kind == 'inactive' and sigma < target) or (kind == 'excess' and sigma != target):
                return True
            if kind == 'saturated' and sigma > target:
                return True
        # 11: a stock decides its balance as one.
        for empty, full, pull, push in self.stocks:
            for face, other_face in ((empty, full), (full, empty)):
                if face is None:
                    continue
                cut = any(values[k] < min(self._bounds(states, k, (face,))) for k, *_ in self.members[face])
                if not cut:
                    continue
                faces = (face,) if other_face is None else (face, other_face)
                # The flows of the other side of the face: the inflows of an empty face, the outflows of a
                # full one.
                for k, _ in points[face].other:
                    if values[k] != self._bounds(states, k, faces)[0]:
                        return True
            if pull is None or push is None:
                continue
            idle = push if self._target(values, states, pull) >= self._target(values, states, push) else pull
            for k, *_ in self.members[idle]:
                if values[k] != min(self._bounds(states, k, (idle,))):
                    return True
        return False


def _offer(regime, cls, weight, level):
    """The offer of a limiting point in `regime` to a member of class `cls` and weight `weight`: None for
    no limit, else (slope, base) of its level with `level`, or (0, the offer at the level of the regime)."""
    kind = regime[0]
    if kind == 'free':
        return None
    j, zero = regime[1], weight * 0
    if kind == 'own':
        if cls < j:
            return (zero, weight)
        if cls == j:
            return (weight, zero) if level else (zero, weight * regime[2])
        return (zero, zero)
    if cls < j:
        return None
    if cls == j:
        return (zero + 1, weight) if level else (zero, weight + regime[2])
    return (zero, weight)


def _ask(regime, cls, weight, level):
    """The ask of a raising point in `regime` to a member (as `_offer`)."""
    kind = regime[0]
    zero = weight * 0
    if kind == 'inactive':
        return (zero, weight)
    if kind == 'saturated':
        return None
    j = regime[1]
    if cls < j:
        return None
    if cls == j:
        return (zero + 1, weight) if level else (zero, weight + regime[2])
    return (zero, weight)


def _plus(a, b, k=1):
    """The affine form a + k b of the levels ({point: coefficient, None: constant})."""
    found = dict(a)
    for v, c in b.items():
        found[v] = found.get(v, 0) + k * c
        if v is not None and found[v] == 0:
            del found[v]
    return found


def _form(term, p, scale):
    """The form of a term (slope, base) of the level of point p, over `scale`; None (no limit) stays."""
    if term is None:
        return None
    slope, base = term
    found = {None: base / scale}
    if slope:
        found[p] = slope / scale
    return found


def _value(form, levels):
    return form[None] + sum((c * levels[v] for v, c in form.items() if v is not None), Fraction(0))


# ---- linear algebra, exactly (the oracle's) ---------------------------------------------------------


def _solve_linear(equations, variables):
    """The solutions of equations (forms = 0) in `variables`: (one solution, a basis of the directions in
    which it can move), or None."""
    rows = [[row.get(v, Fraction(0)) for v in variables] + [-row[None]] for row in equations]
    pivots, r = [], 0
    for col in range(len(variables)):
        pivot = next((i for i in range(r, len(rows)) if rows[i][col] != 0), None)
        if pivot is None:
            continue
        rows[r], rows[pivot] = rows[pivot], rows[r]
        lead = rows[r][col]
        rows[r] = [x / lead for x in rows[r]]
        for i in range(len(rows)):
            if i != r and rows[i][col] != 0:
                factor = rows[i][col]
                rows[i] = [a - factor * b for a, b in zip(rows[i], rows[r])]
        pivots.append(col)
        r += 1
    if any(row[-1] != 0 for row in rows[r:]):
        return None
    start = {v: Fraction(0) for v in variables}
    for i, col in enumerate(pivots):
        start[variables[col]] = rows[i][-1]
    basis = []
    for free in (c for c in range(len(variables)) if c not in pivots):
        direction = {v: Fraction(0) for v in variables}
        direction[variables[free]] = Fraction(1)
        for i, col in enumerate(pivots):
            direction[variables[col]] = -rows[i][free]
        basis.append(direction)
    return start, basis


def _rows(constraints, start, basis):
    """The constraints (forms ≤ 0) on the free directions `basis` from `start`: (slopes, constant) rows,
    or None where one with no slope does not hold."""
    rows = set()
    for form in constraints:
        constant = _value(form, start)
        slopes = tuple(
            sum((form.get(v, 0) * c for v, c in direction.items()), Fraction(0)) for direction in basis
        )
        if not any(slopes):
            if constant > 0:
                return None
            continue
        rows.add((slopes, constant))
    return sorted(rows)


def _points(rows, d):
    """Points of the set {theta: each row holds} in d dimensions: its corners, their middle, and points
    out along its open directions; none where it is empty."""

    def holds(theta):
        return all(
            sum((s * t for s, t in zip(slopes, theta)), Fraction(0)) + constant <= 0
            for slopes, constant in rows
        )

    if d == 0:
        return [()] if holds(()) else []
    if d == 1:
        lo, hi = -math.inf, math.inf
        for (slope,), constant in rows:
            if slope > 0:
                hi = min(hi, -constant / slope)
            elif slope < 0:
                lo = max(lo, -constant / slope)
        if lo > hi:
            return []
        if lo == -math.inf and hi == math.inf:
            return [(Fraction(0),), (Fraction(1),)]
        if lo == -math.inf:
            return [(hi,), (hi - 1,)]
        if hi == math.inf:
            return [(lo,), (lo + 1,)]
        return [(lo,), ((lo + hi) / 2,), (hi,)]
    found = []
    for chosen in combinations(range(len(rows)), d):
        equations = [{**{n: rows[c][0][n] for n in range(d)}, None: rows[c][1]} for c in chosen]
        solved = _solve_linear(equations, list(range(d)))
        if solved is None or solved[1]:
            continue
        theta = tuple(solved[0][n] for n in range(d))
        if holds(theta) and theta not in found:
            found.append(theta)
    if found:
        middle = tuple(sum(each[n] for each in found) / len(found) for n in range(d))
        found.append(middle)
        for n in range(d):
            for step in (1, -1):
                moved = tuple(middle[m] + (step * OPEN_DIRECTION_STEP if m == n else 0) for m in range(d))
                if holds(moved):
                    found.append(moved)
    elif holds(tuple(Fraction(0) for _ in range(d))):
        found.append(tuple(Fraction(0) for _ in range(d)))
    return found


def _rays(rows, d):
    """The open directions of the set of `_points` (it holds each point plus any multiple of one)."""
    if d == 0:
        return []
    slopes = [each for each, _ in rows]

    def homogeneous(chosen):
        return _solve_linear(
            [{**dict(enumerate(slopes[c])), None: Fraction(0)} for c in chosen], list(range(d))
        )[1]

    def direction(each):
        return tuple(each[n] for n in range(d))

    lines = homogeneous(range(len(slopes)))
    if lines:
        return [direction(each) for each in lines] + [tuple(-x for x in direction(each)) for each in lines]
    found = []
    for chosen in combinations(range(len(slopes)), d - 1):
        basis = homogeneous(chosen)
        if len(basis) != 1:
            continue
        for sign in (1, -1):
            ray = tuple(sign * x for x in direction(basis[0]))
            if ray not in found and all(
                sum((s * t for s, t in zip(row, ray)), Fraction(0)) <= 0 for row in slopes
            ):
                found.append(ray)
    return found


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
        instant.counts[:, stores] >= 2,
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
    """Stop where the general path gives a part other values than a fast path, by more than the band of
    the part (`_band`; `failures.FAST_PATHS_CHECKED`). Each part is checked on its own: a `Single` is a
    part of one flow and its two stores; of `Alone` flows, each that nothing couples is a part of its
    own; a `Downstream` part is checked within the coupled parts that hold its flows. The check leaves
    no mark on the instant: its count of solves and its notes stay as they were."""
    if isinstance(part, Single):
        instant, fast, parts = _single_twin(part), {0: found}, [[0]]
    else:
        instant = part.instant
        fast = dict(zip(np.asarray(part.flows).tolist(), np.asarray(found).tolist()))
        if isinstance(part, Alone):
            parts = [[f] for f in fast if not instant.coupled(f)]
        elif isinstance(part, Downstream):
            parts = instant.parts(list(fast))
        else:
            parts = [list(fast)]
    selected, notes = instant.selected, len(instant.notes)
    for flows in parts:
        expected = dict(zip(flows, general(Part(instant, flows)).tolist()))
        size, least = _band(instant, flows)
        mine = [k for k, f in enumerate(flows) if f in fast]
        given = [float(fast[flows[k]]) for k in mine]
        wanted = [expected[flows[k]] for k in mine]
        if not _agree(given, wanted, SHARING_AGREE, size, [least[k] for k in mine]):
            raise InternalFault(f'local sharing: a fast path gives {given}, the general path {wanted}')
    instant.selected = selected
    del instant.notes[notes:]


def _band(instant, flows):
    """(size, least) of a part, the flows `flows` of an instant: two answers of the part are one where
    each two values differ by no more than SHARING_AGREE of the size and the error `least` of the value
    of the flow (`_agree`, `_checked`).

    The size. A value of rule E is a capacity, a request or an extra request of its flow, or a share of
    a supply or of a target of a point by the requests of its members: the capacity or the request of
    an endpoint, or the sum of the values of the flows of the other side of a store. Each operation
    rounds to a part of the size of what it reads. So the size of the part is the largest finite size
    of the requests, the capacities and the extra requests of its connections, and of the capacities
    and the requests of the endpoints that they meet; `_agree` adds the size of the values, which can
    be a sum.

    The error of the underflow (`least`), from the standard model of floats
    (`numerics.UNDERFLOW_ROUNDOFF`): a product or a quotient whose result is subnormal is off by half the
    least subnormal at most, and no other operation is off by more than its relative error. A fast path
    makes a share in a group as the fraction of the supply (one quotient) times the request (one
    product): the error of the quotient, times the request, is within the size, and the product is off
    by half the least subnormal. A min or a max makes no error. The supply of a group is the sum of the
    values upstream of it, made in the same way, and the shares pass on what they hold of its error, in
    parts of one at most. So each rate of a fast path is off by half the least subnormal for each
    connection of the part, at most. So is each rate of the general path: the exact search rounds each
    value once, and the sweeps make the same quotients and products at the points of the part, upstream
    first. For the two answers: the least subnormal for each connection of the part. The value of a
    flow with legs is a served fraction, a rate over the request of its leg (`grouped`), so its error
    is that over its least request, where that is below one. A part with a request that is no claim has
    no closed form of groups (`_unclaimed`), so that request is the smallest normal float at least, and
    the error of a served fraction is the machine epsilon (the least subnormal over the smallest normal
    float) for each connection of the part at most."""
    net, asked = instant.net, instant.asked
    flows = np.asarray(flows, dtype=np.int64)
    mine = [np.asarray([f]) if net.plain else net.conns.of(f) for f in flows.tolist()]
    connections = np.concatenate(mine) if mine else np.zeros(0, dtype=np.int64)
    source, sink = net.source[connections], net.sink[connections]
    numbers = np.abs(
        np.concatenate(
            (
                asked.request[connections],
                instant.capacity[connections],
                instant.extra[connections],
                asked.end_capacity[network.OUT][source[source >= 0]],
                asked.end_request[network.OUT][source[source >= 0]],
                asked.end_capacity[network.IN][sink[sink >= 0]],
                asked.end_request[network.IN][sink[sink >= 0]],
            )
        )
    )
    numbers = numbers[np.isfinite(numbers)]
    rounding = UNDERFLOW_ROUNDOFF * len(connections)
    least = []
    for f, legs in zip(flows.tolist(), mine):
        requests = asked.request[legs]
        requests = requests[requests > 0]
        fraction = net.kinds[f] == network.LEGS and len(requests) > 0
        least.append(rounding / min(1.0, requests.min()) if fraction else rounding)
    return float(numbers.max(initial=0.0)), least


def _single_twin(part):
    """The instant of a `Single` (`_checked`): one directed flow between two stores of no other flow,
    on the bounds that the part gives."""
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
    return network.Instant(net, asked, lower, upper)
