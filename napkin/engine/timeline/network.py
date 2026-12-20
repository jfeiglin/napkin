"""The flow network of connected sets, and local sharing at an instant.

`Network` holds the flows and the stores of one or more connected sets as arrays. A flow is one
unknown of local sharing, of one of three kinds (`kinds`): a directed flow has its rate, a
reversible route its one signed rate (positive from its first end to its second), and a flow with
legs its one served fraction. What meets the stores are the flows' **connections**: a directed flow
is one; a route has two, its legs `forward` (from its first end to its second) and `backward`, each
of which carries the positive part of the signed rate in its direction; a flow with legs has one for
each leg, which carries the fraction times the leg's request. Each connection has its two ends (a
store, or -1 for SOURCE and SINK); the incident connections of each store by side are a `Csr`, and
an endpoint (`store.outflow`, `store.inflow`) that ranks its connections has its priority classes.
What the connections and the endpoints ask at an instant is an `Asked`: each connection's request
and capacity, both nonnegative (a route's signed request is its forward leg's request less its
backward leg's, and its capacity, on the magnitude, is the capacity of both legs). The stores that
rest on a bound are two arrays of flags. `Instant` gives the value of each flow that follows, and
`carried` the rate of each connection.

**Local sharing** (spec, "Local allocation") is rule E, which `sharing.py` holds (`sharing.share`):
each endpoint and each store on a bound shares among its own connections by its own allocation, and a
flow takes the least offer of its points. The flows that share no point are independent, so an
instant cuts the flows into **coupled parts**: a store at its lower bound with outflows, or at its
upper bound with inflows, couples the flows of its connections, and so does an endpoint of two
connections or more that has a capacity or a request. A part is solved alone (`Instant.values`).
The structure of local sharing is that of the connections that can carry flow at the instant
(`carrying`). A connection that cannot carry (a capacity of zero, of its own or of an endpoint that it
meets; a leg that asks nothing) carries nothing: it couples no flow, it is in no part, it is no
member of a point and it does not count at its endpoints (an endpoint of one connection that can carry
and some that cannot shares with no other). So a closed pipe changes no part and no value of the
other flows.

The capacity of an endpoint that a leg of a route meets holds the positive part of the route's rate.
The request of such an endpoint has no answer (`no_request`): the run stops with a failure that names
the endpoint and the route, in local sharing as in a declared solver.

**Just after the instant.** The rates of a moment are those of the state just after it, whether or
not a moment falls there (`Instant.settle`, which lines read; the sparse integrator holds its flags the
same way): a store rests on a bound while its sharing keeps it there. Under rule E one solve with each
store held on its bounds decides: a store whose net rate leaves its bound is free just after, with the
same values, and every other store stays held.

**The tiers of a declared solver** (`solver_layers`), which its builder reads (`former.py`): each
claim of a flow that the solver names is in the tier of its layer.

- The **layer** orders the flows that the solver names, by two kinds of edge, in one graph. A rank:
  an endpoint's `priority(a, b)` (which names connections: a leg ranks its flow) puts a flow in a
  later layer than every flow ranked ahead of it. A pass: a store at its lower bound whose
  connections are all of flows that the solver names (a junction of the solver's own) puts each of
  its outflows in no earlier layer than each of its inflows. So what a pipe that an endpoint ranks
  after another serves through such stores waits with that pipe, and the ranks among the junction's
  outflows stay. The flows of a cycle of edges share a layer: a cycle that holds a rank is a
  contradiction (R-A2-12). Every other flow is in the earliest layer that keeps its edges.
- An endpoint claims its request in each layer of the flows that the solver names there: in layer
  L, over its flows of layer L or earlier, with the flows that the solver does not name at their
  fixed rates (ruling R5 of change 36). Its last claim is the whole claim. So a flow that it ranks
  last does not hold back its claim for the flows that it ranks ahead.

The layers read the connections that can carry flow at the instant (`carrying`): a closed pipe
passes no layer and takes no place in a priority.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from itertools import pairwise

import numpy as np

from .. import sharing
from ..numerics import CLAIM_FLOOR, REQUEST_MOST
from ..requests import breach, requests, within_band, zero_or_more
from ..surfaces import held_net
from . import plan as plans
from .pools import Csr

OUT, IN = 0, 1  # the two sides of a store: its outflow and its inflow
SIDES = ('outflow', 'inflow')
DIRECTED, ROUTE, LEGS = 0, 1, 2  # the kinds of a flow
DIRECT, FORWARD, BACKWARD, LEG = 0, 1, 2, 3  # the roles of a connection
PASSED, INTO, OUT_OF = 'passed', 'into', 'out of'  # the edges of the layers of a solver


def is_claim(request):
    """Whether a request (a number, or each of an array's) is a claim of the selection order: above
    `CLAIM_FLOOR`. The one test of it, for local sharing and for a declared solver."""
    return request > CLAIM_FLOOR


@dataclass(frozen=True)
class Asked:
    """What the connections and the endpoints ask at an instant: each connection's request and
    capacity (inf for none), and each endpoint's request (0 for none) and capacity, by side and
    store."""

    request: np.ndarray
    capacity: np.ndarray
    end_request: np.ndarray  # shape (2, stores)
    end_capacity: np.ndarray  # shape (2, stores)


def carrying(net, request, capacity, end_capacity):
    """Whether each connection can carry flow at the instant: its capacity and the capacity of each
    endpoint that it meets are above zero, and a leg asks something (it carries its request times
    its flow's fraction). The structure of sharing is that of these connections, found again at each
    instant (re-audit row 05): the coupled parts of local sharing and the points of rule E (`Instant`),
    and the priority classes and layers of a declared solver (`Network.ranking`, `solver_layers`). A
    closed valve is in no part, passes no layer and takes no place in a priority."""
    found = np.asarray(capacity, dtype=float) > 0
    if end_capacity is not None:
        for side, (met, stores) in enumerate(net.met):
            found[met] &= end_capacity[side][stores] > 0
    found[net.legs] &= request[net.legs] > 0
    return found


def _counts(net, carries):
    """The connections that can carry flow (`carries`) at each endpoint, by side and store, as
    `Network.counts` counts them all."""
    count = len(net.stores)
    return np.stack(
        [np.bincount(ends[carries & (ends >= 0)], minlength=count) for ends in (net.source, net.sink)]
    )


def physical_capacities(net, capacity, rows, lower, upper):
    """A directed pipe cannot draw from a lower face without an inlet or fill an upper
    face without an outlet. Those incidence rows imply an exact zero upper bound,
    independent of the rate's units or the solver's feasibility tolerance."""
    limits = capacity[rows]
    if not len(net.stores):
        return limits
    source, sink = net.source[rows], net.sink[rows]
    closed = ((source >= 0) & lower[source] & (net.counts[IN][source] == 0)) | (
        (sink >= 0) & upper[sink] & (net.counts[OUT][sink] == 0)
    )
    return np.where((net.roles[rows] == DIRECT) & closed, 0.0, limits)


def no_request(net, side, s, f, where):
    """The words of the failure of a request at an endpoint that the route f meets, in `where`. The
    claim of the request holds the positive part of the route's signed rate in its direction, and
    fair sharing would maximize it: a maximized positive part is not convex
    (docs/language/flows-and-solvers.md, "The language of a solver": `nonlinear`), and the oracle
    covers no such request either. So the selection order has no answer, and the run stops by name:
    one rule in local sharing (`sharing_undefined`) and in a declared solver (`solver_language`)."""
    return (
        f'{net.stores[s]}.{SIDES[side]}: a request at an endpoint that the route {net.flows[f]} meets, in '
        f'{where}: its claim would maximize the positive part of a signed rate, which is not convex'
    )


def solver_layers(net, named, lower, carries):
    """The layer of each flow in the problem of a declared solver (see the module), among the
    connections that can carry flow (`carrying`) of the flows that the solver names (`named`, a flag of
    each flow). Two orders hold, as edges between the flows: the classes of each endpoint's
    `priority(...)` put a flow in a later layer than each flow that they rank ahead of it (an edge
    of one layer), and a store at its lower bound whose connections that can carry flow are all of
    flows that the solver names puts each flow that leaves it in no earlier layer than each flow that
    arrives in it (an edge of no layer). The flows of a cycle of edges share a layer: a cycle that holds
    a rank is a contradiction (R-A2-12). Each other flow takes the earliest layer that keeps every edge
    into it. A class and a store pass their edges through a node of their own, so that the edges grow
    with the connections, not with their pairs."""
    count = len(net.flows)
    ranked = net.ranking(carries & named[net.of])
    if not any(len(classes) > 1 for classes in ranked.values()):
        return np.ones(count, dtype=np.int64)  # no rank: each edge left is of no layer
    # The flows are the nodes 0..count-1; the node of a pair of classes, and of a store, come after.
    edges = []  # (from, to, kind): PASSED (no layer), INTO a pair of classes, OUT of it (one layer)
    nodes = count
    for classes in ranked.values():
        for ahead, behind in pairwise(classes):
            edges += [(int(net.of[c]), nodes, INTO) for c in ahead]
            edges += [(nodes, int(net.of[c]), OUT_OF) for c in behind]
            nodes += 1
    for s in np.flatnonzero(lower).tolist():
        live = [c for side in (OUT, IN) for c in net.ends[side].of(s).tolist() if carries[c]]
        inflows = [c for c in net.ends[IN].of(s).tolist() if carries[c]]
        if inflows and all(named[int(net.of[c])] for c in live):
            edges += [(int(net.of[c]), nodes, PASSED) for c in inflows]
            edges += [(nodes, int(net.of[c]), PASSED) for c in live if int(net.source[c]) == s]
            nodes += 1
    after = [[] for _ in range(nodes)]
    for start, end, kind in edges:
        after[start].append((end, kind))
    cycles = _cycles(nodes, after)
    size = np.ones(nodes, dtype=np.int64)
    for cycle in cycles:
        size[cycle] = len(cycle)
    layer = np.ones(nodes, dtype=np.int64)
    # Each cycle comes after every cycle that has an edge into it. The node of a pair of classes is in
    # the layer of the class ahead, and the class behind is one layer later; where that node is in a
    # cycle, it takes the layer of the cycle, so each edge into it from outside is one layer.
    for cycle in cycles:
        mine = set(cycle)
        top = max((layer[node] for node in cycle), default=1)
        for node in cycle:
            for end, kind in after[node]:
                step = int(kind == OUT_OF or (kind == INTO and size[end] > 1))
                if end not in mine and layer[end] < top + step:
                    layer[end] = top + step
        layer[cycle] = top
    return layer[:count]


def _cycles(count, after):
    """The strongly connected components of a graph of `count` nodes (`after`: the edges out of each,
    (node, weight)), each a list, every one after each component that has an edge into it (Tarjan's
    algorithm, without recursion, which gives them in the reverse of that order)."""
    index, low, on, stack, found = [-1] * count, [0] * count, [False] * count, [], []
    counter = 0
    for root in range(count):
        if index[root] >= 0:
            continue
        work = [(root, 0)]
        while work:
            node, k = work.pop()
            if k == 0:
                index[node] = low[node] = counter
                counter += 1
                stack.append(node)
                on[node] = True
            if k < len(after[node]):
                work.append((node, k + 1))
                end = after[node][k][0]
                if index[end] < 0:
                    work.append((end, 0))
                elif on[end]:
                    low[node] = min(low[node], index[end])
                continue
            if low[node] == index[node]:
                cycle = []
                while True:
                    top = stack.pop()
                    on[top] = False
                    cycle.append(top)
                    if top == node:
                        break
                found.append(cycle)
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
    return found[::-1]


class Network:
    """The flows and stores of connected sets as arrays (see the module). `flows` are the names of
    the flows. `source`, `sink` and `flow_sets` are of the connections, each in the connected set
    `flow_sets` gives; `store_sets` gives the set of each store; `classes` the priority classes of
    each ranking endpoint, {(side, store): classes of connection numbers, first to last, with its
    unranked connections last}, which `ranking` reads among the connections that can
    carry flow at an instant. Without `of`, each flow is directed and is its one connection;
    else `of`, `roles` and `connections` give the flow, the role and the name of each connection,
    and `kinds` the kind of each flow, whose connections are in the order of their numbers."""

    def __init__(
        self,
        flows,
        stores,
        source,
        sink,
        classes,
        flow_sets,
        store_sets,
        *,
        of=None,
        roles=None,
        kinds=None,
        connections=None,
    ):
        self.flows, self.stores = tuple(flows), tuple(stores)
        count = len(self.stores)
        self.source = np.asarray(source, dtype=np.int64).reshape(-1)
        self.sink = np.asarray(sink, dtype=np.int64).reshape(-1)
        size = len(self.source)
        self.plain = of is None
        self.of = np.arange(size, dtype=np.int64) if of is None else np.asarray(of, dtype=np.int64)
        self.roles = np.full(size, DIRECT, dtype=np.int64) if roles is None else np.asarray(roles)
        self.kinds = (
            np.full(len(self.flows), DIRECTED, dtype=np.int64) if kinds is None else np.asarray(kinds)
        )
        self.connections = self.flows if connections is None else tuple(connections)
        self.conns = Csr(self.of, len(self.flows))  # the connections of each flow
        self.first = self.conns.items[self.conns.start[:-1]] if size else np.zeros(0, dtype=np.int64)
        self.ends = (Csr(self.source, count), Csr(self.sink, count))
        self.counts = np.stack(
            [
                np.bincount(self.source[self.source >= 0], minlength=count),
                np.bincount(self.sink[self.sink >= 0], minlength=count),
            ]
        )
        # For each side: the connections that meet an endpoint, and those that alone meet theirs,
        # each with the stores (`carrying`, `Instant`).
        self.met, self.lone = [], []
        for side, ends in ((OUT, self.source), (IN, self.sink)):
            met = np.flatnonzero(ends >= 0)
            lone = met[self.counts[side][ends[met]] == 1]
            self.met.append((met, ends[met]))
            self.lone.append((lone, ends[lone]))
        self.legs = np.flatnonzero(self.roles == LEG)
        self.classes = dict(classes)
        self.plans = {}  # the plans of local sharing, one for each structure (`Instant.values`)
        self.answers = {}  # the answers of its programs, by their numbers (`sharing.general`)
        self.flow_sets = np.asarray(flow_sets, dtype=np.int64)
        self.store_sets = np.asarray(store_sets, dtype=np.int64)

    def ranking(self, carries=None):
        """The priority classes of each ranking endpoint among its connections that can carry flow
        (`carrying`; all of them when `carries` is None): a closed connection is not eligible (spec:
        "`priority(a, b)` gives `a` first access when both are eligible"), and a class left empty
        is none."""
        if carries is None:
            return self.classes
        found = {}
        for end, classes in self.classes.items():
            kept = [
                members for members in ([c for c in members if carries[c]] for members in classes) if members
            ]
            if kept:
                found[end] = tuple(tuple(members) for members in kept)
        return found

    def carried(self, values, asked, which=None):
        """The rate of each connection (or of the connections `which`) from the value of each flow:
        a directed flow's rate, the positive part of a route's rate in the direction of each leg, and
        each leg of a flow with legs at its fraction of its request."""
        which = np.arange(len(self.source)) if which is None else np.asarray(which, dtype=np.int64)
        if self.plain:
            return np.array(values[which], dtype=float)
        found, roles = values[self.of[which]], self.roles[which]
        found = np.where(roles == FORWARD, np.maximum(found, 0.0), found)
        found = np.where(roles == BACKWARD, np.maximum(-found, 0.0), found)
        return np.where(roles == LEG, found * asked.request[which], found)


KINDS = {plans.DIRECTED: DIRECTED, plans.ROUTE: ROUTE, plans.LEGS: LEGS}
ROLES = {plans.DIRECT: DIRECT, plans.FORWARD: FORWARD, plans.BACKWARD: BACKWARD, plans.LEG: LEG}


def _endpoints(plan, place, *, settled=False):
    """Endpoint columns in plan order. A solver reads current settled requests before capacities."""
    rows, configured = [], False
    for (store, side), end in plan.ends.items():
        if store not in place:
            continue
        if plan.settled(end):
            configured = True
        elif settled:
            continue
        key = SIDES.index(side), place[store]
        rows.append((key, True, end.request))
        if end.capacity is not None:
            rows.append((key, False, end.capacity))
    if settled:
        rows.sort(key=lambda row: not row[1])
    return configured, rows


def _upper(ends, capacities=0):
    """Only endpoint requests require a finite upper bound."""
    upper = np.full(capacities + len(ends), math.inf)
    for k, (_, wanted, _) in enumerate(ends, capacities):
        if wanted:
            upper[k] = REQUEST_MOST
    return upper


class ConnectionSettings:
    """The request and capacity columns shared by the vectorised family and network methods."""

    def __init__(self, plan, connections, roles=None):
        self.comparisons = plan.units.comparisons
        self.connections = tuple(c.name for c in connections)
        self.requests = tuple(c.request for c in connections)
        self.capped = np.array(
            [k for k, c in enumerate(connections) if c.capacity is not None], dtype=np.intp
        )
        self.capacities = tuple(connections[k].capacity for k in self.capped)
        self.names = self.requests + self.capacities
        self.exempt = None if roles is None else (roles == FORWARD) | (roles == BACKWARD)
        self.roles = roles
        self.within = within_band(self.comparisons, self.requests)

    def asked(self, raw, t, *, trial=None, authored=None):
        """Check each request in its own band before clipping or splitting signed routes."""
        request = requests(
            raw,
            t,
            self.connections,
            trial=trial,
            within=self.within,
            exempt=self.exempt,
            authored=authored,
        )
        if self.roles is not None:
            forward, backward = self.roles == FORWARD, self.roles == BACKWARD
            request[forward] = np.maximum(raw[forward], 0.0)
            request[backward] = np.maximum(-raw[backward], 0.0)
        return request

    def _capacities(self, raw, t):
        return zero_or_more(
            raw,
            t,
            self.capacities,
            within=within_band(self.comparisons, self.capacities),
        )

    def direct(self, raw, t):
        """One independent connection per row, without constructing a network."""
        size = len(self.requests)
        asked = self.asked(raw[:size], t)
        if len(self.capped):
            asked[self.capped] = np.minimum(asked[self.capped], self._capacities(raw[size:], t))
        return asked


class Settings(ConnectionSettings):
    """A network also reads the request and optional capacity of each endpoint."""

    def __init__(self, plan, net, connections, place):
        super().__init__(plan, connections, None if net.plain else net.roles)
        self.net, self.place = net, place
        self.configured, ends = _endpoints(plan, place)
        self.ends = tuple((*key, wanted) for key, wanted, _ in ends)
        self.limits = self.capacities + tuple(name for _, _, name in ends)
        self.names = self.requests + self.limits
        self.upper = _upper(ends, len(self.capped))
        self.limit_within = within_band(self.comparisons, self.limits)

    def breach(self, raw):
        """First held setting outside its band, in the order used to check an accepted state."""
        size = len(self.requests)
        k = breach(raw[:size], within=self.within, exempt=self.exempt)
        if k is not None:
            return self.connections[k]
        if self.limits:
            k = breach(raw[size:], within=self.limit_within)
            if k is not None:
                return self.limits[k]
        return None

    def levels(self, levels):
        """Each setting takes the level of its connection's set or its endpoint's store's set."""
        found = [levels[k] for k in self.net.flow_sets.tolist()]
        found.extend(found[k] for k in self.capped)
        found.extend(levels[self.net.store_sets[s]] for _, s, _ in self.ends)
        return found

    def capacity(self, values):
        capacity = np.full(len(self.requests), math.inf)
        if len(self.capped):
            capacity[self.capped] = values
        return capacity

    def _read_ends(self, read, t, names, upper):
        if not names:
            return ()
        return zero_or_more(
            read(names, t), t, names, within=within_band(self.comparisons, names), upper=upper
        )

    def declared_limits(self, plan, t, read):
        """Resolve the current endpoints afresh, through the solver's logged read."""
        capacities = self._capacities(read(self.capacities, t), t) if self.capacities else ()
        capacity = self.capacity(capacities)
        _, ends = _endpoints(plan, self.place, settled=True)
        if not ends:
            return capacity, {}
        names = [name for _, _, name in ends]
        values = self._read_ends(read, t, names, _upper(ends)).tolist()
        found = {}
        for (key, wanted, _), number in zip(ends, values, strict=True):
            found[key] = (number, None) if wanted else (found[key][0], number)
        return capacity, found

    def checked(self, raw, t, *, read=None, trial=None, authored=None):
        """Check and pack network settings. Lines needs each group checked before reading the
        next. A moving field has evaluated the whole vector, including any trial corrections."""
        size, n = len(self.requests), len(self.capped)
        request = self.asked(raw[:size], t, trial=trial, authored=authored)
        if read is None:
            limits = zero_or_more(
                raw[size:],
                t,
                self.limits,
                within=self.limit_within,
                upper=self.upper,
                authored=None if authored is None else lambda k: authored(size + k),
            )
            capacities, ends = limits[:n], limits[n:]
        else:
            capacities = self._capacities(read(self.capacities, t), t) if n else ()
            ends = self._read_ends(read, t, self.limits[n:], self.upper[n:])
        shape = (2, len(self.net.stores))
        end_request, end_capacity = np.zeros(shape), np.full(shape, math.inf)
        for (side, s, wanted), number in zip(self.ends, ends, strict=True):
            (end_request if wanted else end_capacity)[side, s] = number
        return Asked(request, self.capacity(capacities), end_request, end_capacity)


def network_of(run, sets, stores):
    """The network of connected sets of a run's plan (`plan.Connected`), its stores in the order of
    `stores`: (the `Network`, the `Settings` of its connections and endpoints, and the engine name
    under which the run records what the network gives of each flow: its actual rate, or its served
    fraction)."""
    plan = run.plan
    flows = [name for connected in sets for name in connected.flows]
    place = {name: k for k, name in enumerate(stores)}
    groups = [plan.flows[flow].connections for flow in flows]
    connections = [connection for group in groups for connection in group]
    number = {connection.name: k for k, connection in enumerate(connections)}
    source = [place[connection.source] if connection.source else -1 for connection in connections]
    sink = [place[connection.sink] if connection.sink else -1 for connection in connections]
    owners = [k for k, connected in enumerate(sets) for _ in connected.flows]
    flow_sets = [owner for owner, group in zip(owners, groups) for _ in group]
    store_sets = [k for k, connected in enumerate(sets) for _ in connected.stores]
    classes = {}
    for (store, side), items in plan.rankings.items():
        if store in place:
            classes[(SIDES.index(side), place[store])] = run.classes_of(store, side, items, number)
    extra = {}
    if any(plan.flows[flow].kind != plans.DIRECTED for flow in flows):
        extra = {
            'of': [k for k, group in enumerate(groups) for _ in group],
            'roles': [ROLES[connection.role] for connection in connections],
            'kinds': [KINDS[plan.flows[flow].kind] for flow in flows],
            'connections': [connection.name for connection in connections],
        }
    recorded = [
        f'{flow}.served_fraction' if plan.flows[flow].kind == plans.LEGS else f'{flow}.actual_rate'
        for flow in flows
    ]
    network = Network(flows, stores, source, sink, classes, flow_sets, store_sets, **extra)
    return network, Settings(plan, network, connections, place), recorded


class Instant:
    """The values of the flows of a network at one instant: what is asked, and the stores at their
    lower and upper bounds (flags, which the caller may change between calls of `parts` and
    `solve`)."""

    def __init__(self, network, asked, lower, upper):
        self.net, self.asked = network, asked
        self.lower, self.upper = lower, upper
        net = network
        # The connections that can carry flow at the instant (`carrying`): the structure of local
        # sharing is theirs. A connection that cannot carry is in no part and no point of rule E.
        self.carries = carrying(net, asked.request, asked.capacity, asked.end_capacity)
        self.every = bool(self.carries.all())
        # The connections that can carry flow at each endpoint, by side and store.
        self.counts = net.counts if self.every else _counts(net, self.carries)
        # A connection's capacity within those of the endpoints that it alone serves, and the
        # largest request of those endpoints; zero at most where it cannot carry.
        self.capacity, self.extra = (
            sharing.lone_ends(net, asked)
            if self.every
            else sharing.lone_ends(net, asked, self.carries, self.counts)
        )
        self.selected = 0  # the parts that the general path of sharing solved, not a closed form
        # (a flow, the words) of each part whose answer is not the one state of rule E (`sharing.general`),
        # which the trace shows (`Lines._noted`, `Sparse._noted_sharing`, `DeclaredWay._trace_answer`)
        self.notes = []
        self._full = None  # the value of each flow, for the nets of a part's stores (`_nets`)

    # ---- the coupled parts ----------------------------------------------------------------------

    def ends_of(self, side, s):
        """The connections of the endpoint (side, s) that can carry flow at the instant (`carrying`)."""
        found = self.net.ends[side].of(s)
        return found if self.every else found[self.carries[found]]

    def couples(self, s):
        """Whether store s couples all of its connections: it rests on a bound that they meet."""
        counts = self.counts
        return bool((self.lower[s] and counts[OUT][s]) or (self.upper[s] and counts[IN][s]))

    def end_couples(self, side, s):
        """Whether an endpoint couples its connections: two or more, with a capacity or a request."""
        asked = self.asked
        return bool(
            self.counts[side][s] >= 2
            and (math.isfinite(asked.end_capacity[side][s]) or asked.end_request[side][s] > 0)
        )

    def _connections(self, f):
        net = self.net
        return [int(f)] if net.plain else net.conns.of(f).tolist()

    def coupled(self, f):
        """Whether flow f shares a row or a claim with another flow, or meets a store at its bound,
        through a connection that can carry flow."""
        net, carries = self.net, self.carries
        for c in self._connections(f):
            if not carries[c]:
                continue
            for side, s in ((OUT, net.source[c]), (IN, net.sink[c])):
                if s >= 0 and (self.couples(s) or self.end_couples(side, s)):
                    return True
        return False

    def part(self, seed):
        """The coupled part that holds flow `seed`, as sorted flow numbers. Each store that couples
        its connections, and each endpoint that couples its own, is gone through once, by the
        connections that can carry flow: a flow that cannot carry is a part of its own."""
        net, carries = self.net, self.carries
        seen, stack, through = {int(seed)}, [int(seed)], set()
        while stack:
            f = stack.pop()
            for c in self._connections(f):
                if not carries[c]:
                    continue
                for side, s in ((OUT, int(net.source[c])), (IN, int(net.sink[c]))):
                    if s < 0 or (2, s) in through or (side, s) in through:
                        continue
                    if self.couples(s):
                        through.add((2, s))
                        near = np.concatenate([self.ends_of(OUT, s), self.ends_of(IN, s)])
                    elif self.end_couples(side, s):
                        through.add((side, s))
                        near = self.ends_of(side, s)
                    else:
                        continue
                    for g in (near if net.plain else net.of[near]).tolist():
                        if g not in seen:
                            seen.add(g)
                            stack.append(g)
        return sorted(seen)

    def parts(self, seeds):
        """The coupled parts that hold the flows `seeds`, each once."""
        found, placed = [], set()
        for f in seeds:
            if int(f) not in placed:
                part = self.part(f)
                placed.update(part)
                found.append(part)
        return found

    def values(self, after=False):
        """The value of every flow: a rate, a signed rate or a served fraction; with `after`, as they
        hold just after the instant (`settle`). A flow that nothing couples is a part of its own
        (`sharing.Alone`), and each coupled part is solved alone (`sharing.share`).

        The parts and the path of each depend only on the structure of the instant (`_structure`),
        which stays the same over most evaluations of a network, so the network keeps them, one plan
        for each structure (`Network.plans`). A plan is kept only when each of its parts is solved: a
        part that fails fails again at the next instant of the same structure."""
        net = self.net
        values = sharing.share(sharing.Alone(self, np.arange(len(net.flows))))
        if after:
            for part in self.parts(self._seeds()):
                values[part] = self.settle(part)  # the flags change as it settles
            return values
        key = self._structure()
        plan = net.plans.get(key)
        if plan is not None:
            for flows, how in plan:
                values[flows] = sharing.share(sharing.Part(self, flows, how))
            return values
        plan = []
        for flows in self.parts(self._seeds()):
            part = sharing.Part(self, flows)
            part.how = sharing.prepare(part)
            plan.append((flows, part.how))
            values[flows] = sharing.share(part)
        if len(net.plans) > 64:
            net.plans.clear()
        net.plans[key] = plan
        return values

    def _seeds(self):
        """A flow of each store that couples its connections and of each endpoint that couples its own:
        the coupled parts hold these (`parts`)."""
        net, asked, counts = self.net, self.asked, self.counts
        stores = np.flatnonzero((self.lower & (counts[OUT] > 0)) | (self.upper & (counts[IN] > 0)))
        ends = (counts >= 2) & (np.isfinite(asked.end_capacity) | (asked.end_request > 0))
        seeds = [
            int(net.of[c]) for s in stores.tolist() for side in (OUT, IN) for c in self.ends_of(side, s)[:1]
        ]
        for side, s in np.argwhere(ends).tolist():
            seeds.append(int(net.of[self.ends_of(side, s)[0]]))
        return seeds

    def _structure(self):
        """What the parts of the instant and how each is solved read of it, other than the network:
        the stores at their bounds, the connections that can carry flow, which requests are above
        zero and which are claims, which endpoints ask and which have a capacity, and which
        connections carry no more than they ask (`sharing.groups`). A general part reads more, and
        solves from the values at each instant (`sharing.general`)."""
        asked, capacity = self.asked, self.capacity
        return np.concatenate(
            (
                self.lower,
                self.upper,
                self.carries,
                asked.request > 0,
                is_claim(asked.request),
                (asked.end_request > 0).ravel(),
                np.isfinite(asked.end_capacity).ravel(),
                (capacity <= asked.request) | (capacity == 0),
            )
        ).tobytes()

    def settle(self, part):
        """The values of the flows of one coupled part as they hold just after the instant (the rule
        of every moment: the rates over the interval after a moment are those of the state just after
        it), and the flags of its stores then. One solve with each store held on its bounds decides (a
        sign test): a store held on one bound whose net rate moves it off (`surfaces.held_net`: by more than
        the roundoff of its flows) is free just after, and its flag is cleared; every other store stays
        held. The values are the same with the store free: under rule E, the face of a store that its
        net rate leaves limits nothing, and its pull or push raises nothing (an empty store whose
        outflows take less than what flows in: they take what they want, and its inflows carry more
        than that). A store on both bounds stays: its two faces hold its net rate at zero."""
        found = self.solve(part)
        for s, net in self._nets(part, found):
            if (self.lower[s] and net > 0) or (self.upper[s] and net < 0):
                self.lower[s] = self.upper[s] = False
        return found

    def _nets(self, part, values, stores=None):
        """(store, net rate) of each store of a part that its bound couples, held at one bound only
        (or of `stores`): what flows in less what flows out at the part's `values`, 0 within the
        roundoff of its flows. Every connection of such a store that can carry flow is in the part
        (`part`), and the others carry nothing, so the values of the other flows, which a buffer of
        the instant holds at zero, are not read."""
        net, carries = self.net, self.carries
        if self._full is None:
            self._full = np.zeros(len(net.flows))
        full = self._full
        full[part] = values
        if stores is None:
            ends = {
                int(e)
                for f in part
                for c in self._connections(f)
                if carries[c]
                for e in (net.source[c], net.sink[c])
                if e >= 0
            }
            stores = [s for s in sorted(ends) if self.lower[s] != self.upper[s] and self.couples(s)]
        found = []
        for s in stores:
            incoming = net.carried(full, self.asked, net.ends[IN].of(s))
            outgoing = net.carried(full, self.asked, net.ends[OUT].of(s))
            inflow, outflow = float(incoming.sum()), float(outgoing.sum())
            found.append((s, held_net(inflow - outflow, inflow + outflow, lambda: (incoming, outgoing))))
        full[part] = 0.0
        return found

    # ---- one part ----------------------------------------------------------------------------------

    def solve(self, part):
        """The values of the flows of one coupled part, in its order (`sharing.share`)."""
        return sharing.share(sharing.Part(self, part))

    def local(self, flows):
        """The value of each flow of `flows` by local sharing, as `values` gives it, from the coupled
        parts that hold them alone: a declared solver fixes the flows that it does not name there
        (`former.Former`), and the parts of its own flows have no answer to give."""
        values = sharing.share(sharing.Alone(self, np.arange(len(self.net.flows))))
        for part in self.parts(flows):
            values[part] = self.solve(part)
        return values[np.asarray(flows, dtype=np.int64)]
