"""The exact reference of local sharing under rule E: every fixed point of the sharing problem of one
instant, in fractions (decision D1 of the audit of December 2026; `docs/language/flows-and-solvers.md`,
"Sharing is local"; change 2 of `docs/design/decisions.md`).

Rule E: each point shares by its own allocation, with the values that it reads, and a claim gets the
least offer of its points. No order of the claims goes across a coupled part: that is rule T, which
`network.py` and `order.py` of this folder hold. This module is a test oracle. Its search is simple
and slow on purpose: it tries each regime of each point and of each flow, solves each regime exactly,
and keeps the solutions that hold every condition of the definition (`check`, which tests a solution
against the definition alone).

The problem
===========

`Problem` holds the flows (`Flow`, `Leg`), the stocks on their bounds (`Stock`) and the endpoints that
have a capacity, a request or a `priority(...)` (`Endpoint`). `problem_at` makes the problem of a run
of a compiled model at a time, from what the model declares and the record holds.

The definition
==============

1. Values. Each flow has one value: a directed flow its rate x ≥ 0, a flow with legs its served
   fraction φ in [0, 1], a route its signed rate.
2. Connections. A directed flow is one connection, with the rate x. Each leg with a request r > 0 is
   one connection, with the rate φ·r. A leg that asks for nothing carries nothing and is in no point.
   When no leg asks for anything, φ = 0. A route is one connection in the direction of its rate.
   At rate zero, a route holds in both directions: the conditions hold with the route as a
   connection in each direction, each with its own states of the points. The weight w of a
   connection is its request (of a route, the part of its request in that direction, else zero).
   At a stock on a bound, a flow counts by its net connection there: a flow with legs that fills
   and drains the stock is a net inflow or a net outflow (rate and weight the difference of those
   of its legs), or no member where its legs balance. A connection with a capacity of zero, its own
   or that of an endpoint that it meets, cannot carry: it carries nothing (its capacity, or the zero
   of that endpoint, is a limit of its flow, 8), and it is in no point. The points of the endpoints
   (L1, R1) count each connection that can carry. An endpoint of one connection that can carry (each
   leg that asks for something and each direction of a route counts) shares with no other, so it is
   no point: its capacity K is a limit of the connection (K, of a leg K / r), and its request R is a
   request of the flow (D, 8), not its weight. A flow with legs takes no request of an endpoint. Only
   a connection that can carry joins flows in a part (`split`), and rule E holds part by part: so a
   closed pipe changes the answer of no part.
3. Points. A point has members (connections) and a rule:
   - capacity (L1): an endpoint with a capacity K. Its connections share S = K.
   - empty (L2): a stock on its lower bound. Its outflows share S = the sum of its inflow rates.
   - full (L3): a stock on its upper bound. Its inflows share S = the sum of its outflow rates.
   - request (R1): an endpoint with a request R > 0. Its connections are raised to T = R.
   - pull (R2): a stock on its lower bound. Its inflows are raised to T = what its outflows want (10).
   - push (R3): a stock on its upper bound. Its outflows are raised to T = what its inflows want (10).
   A stock on both bounds (a junction) has the four points of a stock. L1, L2 and L3 are limiting
   points. R1, R2 and R3 are raising points.
4. Classes. The allocation of an endpoint puts its connections in classes C1, ..., Cm, first to last.
   `proportional()` gives one class. `priority(...)` gives one class for each item (members with equal
   ranks are one class), then one class of the connections that it does not name. The points whose
   members are the outflows of a stock (L2, R3, and L1 and R1 of the outflow) use the allocation of
   its outflow. The points whose members are its inflows use the allocation of its inflow.
5. Tiers. A limiting point serves the tiers own(C1), ..., own(Cm), excess(C1), ..., excess(Cm), in this
   order. In own(Cj), each member of Cj gets the same fraction t in [0, 1] of its weight: t·w. In
   excess(Cj), each member of Cj gets its weight and the same increment λ ≥ 0: w + λ. A raising point
   has only the excess tiers.
6. Offers. A limiting point is free, or it stops in one tier at one level. It offers each member:

   | The point                    | a class before Cj | Cj       | a class after Cj |
   | ---------------------------- | ----------------- | -------- | ---------------- |
   | free                         | no limit          | no limit | no limit         |
   | stops in own(Cj) at t        | w                 | t·w      | 0                |
   | stops in excess(Cj) at λ     | no limit          | w + λ    | w                |

7. Asks. A raising point is inactive or saturated, or it stops in one excess tier. It asks each
   member for:

   | The point                    | a class before Cj | Cj       | a class after Cj |
   | ---------------------------- | ----------------- | -------- | ---------------- |
   | inactive                     | w                 | w        | w                |
   | stops in excess(Cj) at λ     | no limit          | w + λ    | w                |
   | saturated                    | no limit          | no limit | no limit         |

8. The value of a flow is min(L, D). L is the least of: the capacity of the flow (of a leg: its
   capacity / r), 1 for a flow with legs, and the offers of the points of its connections (an offer
   o to a leg of request r gives o / r). D is the greatest of: the request of the flow and the asks
   of the points of its connection. A flow with legs has no D: it takes all that its limits allow.
9. Conditions. Σ is the sum of the rates of the members of a point.
   - A limiting point: Σ ≤ S. When it stops in a tier: Σ = S.
   - A raising point: inactive: Σ ≥ T. When it stops in a tier: Σ = T. Saturated: Σ ≤ T.
10. Wants. The target T of the pull of a stock is the sum, over its outflows, of min(L, D) where L
    leaves out the offer of L2 of the stock and D leaves out the ask of R3 of the stock: what each
    outflow takes when the stock gives all that it asks, without the push of the same stock. The
    target of the push is the mirror (inflows, L3, R2).
11. A stock decides its balance as one. An outflow of a stock is cut at L2 when its value is less
    than min(L, D) with L without the offer of L2. When an outflow is cut at L2, each inflow of the
    stock is at a limit other than the faces (L2 and L3) of the same stock: its value is its L
    without the offers of L2 and L3 of that stock. The mirror holds for an inflow cut at L3.
    A pull or a push makes the least raise that balances its stock (the ruling R1 under change 36):
    at a stock on both bounds, only the side that asks less is raised. When the target of the pull
    is at least the target of the push, the push raises no outflow: the value of each outflow is
    min(L, D) with D without the ask of R3. Else the pull raises no inflow (the mirror).

A fixed point is a set of values, with a state and a level of each point, that holds 1 to 11. Rule E
gives the values of the fixed point where there is exactly one. Where there are several, it gives the
greatest of them, where one is (`Solution.greatest`; the ruling R2 under change 36): in it, each flow
carries at least as much as in every other, and each flow has one sign in all of them.

The choices of this definition
==============================

Where the spec and the ruling say nothing, this definition chooses, for these reasons:

- The excess of a class goes in equal increments (5). The spec splits the request of an endpoint
  equally among flows that make no claim ("The rules of an allocation"). At one point, equal
  increments give the least distance to the requests, as rule T does.
- The excess tiers come after all the own tiers (the ruling: "never above a capacity", "after a
  point's own tiers").
- An endpoint request with `priority(...)` raises its first class until the total of the endpoint
  is R, then the next class. A request needs no excess where the total serves it. Rule T raises the
  sum of the first class alone to R.
- The request of a route asks only in its own direction, so a push or a pull can move a route
  against its request, as rule T does. A route at rate zero holds in both directions (2): else a
  route that a pull asks to move would stay at zero with the other direction chosen.
- A stock does not raise itself (10): else a junction whose flows ask for nothing would carry any
  rate, its pull and its push each raising the other side.
- 11: else the two faces of a junction would limit each other at any rate, down to zero. And the
  least raise (R1): else the push of a junction could raise an outflow that asks for nothing while
  the other outflows ask more than what comes in, at any rate up to a share of what comes in.
- A flow with legs counts by its net rate at a stock on a bound (2): else a flow that fills and
  drains one empty stock at the same rate would limit itself at any fraction.

More than one fixed point
=========================

Some problems have several fixed points (`Solution.fixed`), or a continuum (`Solution.continuum`;
`Solution.endless` where its values have no end, which `_rays` finds exactly):
- ranks in a cycle: one endpoint serves a before b, another serves b before a, and a and b pass
  both (`test_sharing_oracle.py`);
- a ring of stocks on their lower bounds: each passes what the other gives, at any common rate;
- a ring of pulls whose flows ask for nothing and have no capacity: any circulation;
- a route that a raising point asks to move in one direction, where its request or another raising
  point holds it in the other: one fixed point for each direction (the engine stops with
  `sharing_undefined` where a route meets an endpoint with a request).
Where a pull goes round a ring of junctions, rule E can make a circulation that rule T does not:
`feed -> j1`, `a: j1 -> j2`, `b: j2 -> j1`, `drain: j2 -> SINK` (request 1) gives b = 1 and a = 2,
because j1 splits its pull equally between feed and b (rule T gives b = 0).
"""

import functools
import math
from collections import defaultdict
from dataclasses import dataclass, field
from fractions import Fraction
from itertools import combinations, product

INF = math.inf
OUTFLOW, INFLOW = 'outflow', 'inflow'
LIMITING = ('capacity', 'empty', 'full')
RAISING = ('request', 'pull', 'push')
# The most regimes that one search of a part tries (`solve`); a test can set a smaller one.
BUDGET = 200_000
# The most problems whose solutions `solve` keeps (`_solved`).
SOLVED = 1024


# ---- the problem -------------------------------------------------------------------------------


def exact(value):
    """A number as a fraction (None and infinity as None: no capacity). A float becomes the fraction of
    its shortest text, or a simple fraction within 1e-12 of it (0.1 is 1/10, 1/3. is 1/3)."""
    if value is None or isinstance(value, Fraction):
        return value
    if isinstance(value, int):
        return Fraction(value)
    if isinstance(value, str):
        return Fraction(value)
    value = float(value)
    if not math.isfinite(value):
        return None
    found = Fraction(repr(value))
    simple = found.limit_denominator(10**6)
    return simple if abs(simple - found) <= Fraction(1, 10**12) * max(1, abs(found)) else found


@dataclass(frozen=True)
class Leg:
    """A leg of a flow with legs: its name in the flow, its ends (a stock, or None for SOURCE or SINK),
    its request (its rate at full service) and its capacity (None for none)."""

    name: str
    source: str | None
    sink: str | None
    request: Fraction
    capacity: Fraction | None = None


@dataclass(frozen=True)
class Flow:
    """A flow: a directed flow (`source` -> `sink`), a route (`route`: `source` <-> `sink`, whose request
    is signed: positive from source to sink) or a flow with legs (`legs`). The ends are stocks, or None
    for SOURCE and SINK."""

    name: str
    source: str | None = None
    sink: str | None = None
    request: Fraction = Fraction(0)
    capacity: Fraction | None = None
    route: bool = False
    legs: tuple = ()


@dataclass(frozen=True)
class Endpoint:
    """The endpoint `stock.side` (`outflow` or `inflow`): its capacity (None for none), its request (0
    for none) and its `priority(...)`: classes of connection names, first to last (a connection is the
    name of a directed flow, `flow.leg` of a leg, `route.forward` or `route.backward`). The others
    come after them, as one class. No priority is `proportional()`."""

    stock: str
    side: str
    capacity: Fraction | None = None
    request: Fraction = Fraction(0)
    priority: tuple = ()


@dataclass(frozen=True)
class Stock:
    """A stock and the bounds that it is on: `lower` (empty), `upper` (full), or both (a junction)."""

    name: str
    lower: bool = False
    upper: bool = False


@dataclass(frozen=True)
class Problem:
    """The sharing problem of one instant."""

    flows: tuple
    stocks: tuple = ()
    endpoints: tuple = ()


def directed(name, source, sink, request=0, capacity=None):
    """A directed flow; `source` and `sink` are stocks, or None for SOURCE and SINK."""
    return Flow(name, source, sink, exact(request), exact(capacity))


def route(name, first, second, request=0, capacity=None):
    """A route between two stocks, with a signed request (positive from `first` to `second`)."""
    return Flow(name, first, second, exact(request), exact(capacity), route=True)


def legs(name, *parts):
    """A flow with legs (`leg`)."""
    return Flow(name, legs=tuple(parts))


def leg(name, source, sink, request, capacity=None):
    """A leg of a flow with legs."""
    return Leg(name, source, sink, exact(request), exact(capacity))


def endpoint(stock, side, capacity=None, request=0, priority=()):
    """An endpoint with its settings; `priority` is a sequence of classes, each a name or a tuple."""
    classes = tuple((item,) if isinstance(item, str) else tuple(item) for item in priority)
    return Endpoint(stock, side, exact(capacity), exact(request), classes)


def problem(flows, stocks=(), endpoints=()):
    """A `Problem`; a stock may be given as `Stock` or as (name, lower, upper)."""
    made = tuple(each if isinstance(each, Stock) else Stock(*each) for each in stocks)
    return Problem(tuple(flows), made, tuple(endpoints))


# ---- the points of a problem (the definition, 2 to 4) -------------------------------------------


@dataclass(frozen=True)
class _Connection:
    name: str
    flow: int
    source: str | None
    sink: str | None
    weight: Fraction  # its request
    scale: Fraction  # its rate is scale times the value of its flow


@dataclass(frozen=True)
class _Point:
    kind: str
    key: tuple
    stock: str
    members: tuple  # (connection, class)
    classes: int
    amount: Fraction | None  # K of a capacity, R of a request
    other: tuple  # the connections of the other side of its stock: S of L2 and L3, T of R2 and R3

    @property
    def limiting(self):
        return self.kind in LIMITING


def _carries(problem, capacity, source, sink):
    """Whether a connection with the capacity `capacity` (None for none) from `source` to `sink` can carry
    (2): neither its capacity nor that of an endpoint of the problem that it meets is zero."""
    return capacity != 0 and not any(
        each.capacity == 0
        for each in problem.endpoints
        if (each.stock, each.side) in ((source, OUTFLOW), (sink, INFLOW))
    )


class _Model:
    """A problem, with one direction for each route: its connections and its points."""

    def __init__(self, problem, directions):
        self.problem = problem
        self.flows = problem.flows
        self.kinds, self.caps, self.requests, self.connections = [], [], [], []
        self.zero = set()  # flows with legs that ask for nothing
        carries = []  # whether each connection can carry (2)
        for i, flow in enumerate(self.flows):
            if flow.legs:
                self.kinds.append('legs')
                caps = [(('one',), Fraction(1))]
                asking = [each for each in flow.legs if each.request > 0]
                if not asking:
                    self.zero.add(i)
                for each in asking:
                    self.connections.append(
                        _Connection(
                            f'{flow.name}.{each.name}', i, each.source, each.sink, each.request, each.request
                        )
                    )
                    carries.append(_carries(problem, each.capacity, each.source, each.sink))
                    if each.capacity is not None:
                        caps.append((('capacity', each.name), each.capacity / each.request))
                    if not carries[-1] and each.capacity != 0:
                        caps.append((('closed', each.name), Fraction(0)))  # an endpoint of capacity zero
                self.caps.append(caps)
                self.requests.append(None)
                continue
            caps = [] if flow.capacity is None else [(('capacity',), flow.capacity)]
            self.caps.append(caps)
            if flow.route:
                self.kinds.append('route')
                forward = directions[flow.name] > 0
                size = flow.request if forward else -flow.request
                weight = max(size, Fraction(0))
                ends = (flow.source, flow.sink) if forward else (flow.sink, flow.source)
                role = 'forward' if forward else 'backward'
                self.connections.append(_Connection(f'{flow.name}.{role}', i, *ends, weight, Fraction(1)))
                self.requests.append(weight)
            else:
                self.kinds.append('directed')
                self.connections.append(
                    _Connection(flow.name, i, flow.source, flow.sink, flow.request, Fraction(1))
                )
                self.requests.append(flow.request)
            connection = self.connections[-1]
            carries.append(_carries(problem, flow.capacity, connection.source, connection.sink))
            if not carries[-1] and flow.capacity != 0:
                caps.append((('closed',), Fraction(0)))  # an endpoint of capacity zero
        self.of_flow = defaultdict(list)
        at = defaultdict(list)
        for k, connection in enumerate(self.connections):
            self.of_flow[connection.flow].append(k)
            if not carries[k]:
                continue  # it carries nothing, and it is in no point (2)
            if connection.source is not None:
                at[connection.source, OUTFLOW].append(k)
            if connection.sink is not None:
                at[connection.sink, INFLOW].append(k)
        self.at = at
        # At a stock on a bound, each flow counts by its net rate there (2): a flow with legs that
        # fills and drains the stock is one net inflow or outflow, or nothing where it balances. A
        # connection that cannot carry counts nowhere.
        self.net = defaultdict(list)
        for stock in sorted({each.name for each in problem.stocks if each.lower or each.upper}):
            for i in range(len(self.flows)):
                mine = [k for k in self.of_flow[i] if carries[k]]
                out = [self.connections[k] for k in mine if self.connections[k].source == stock]
                into = [self.connections[k] for k in mine if self.connections[k].sink == stock]
                scale = sum((c.scale for c in out), Fraction(0)) - sum((c.scale for c in into), Fraction(0))
                weight = sum((c.weight for c in out), Fraction(0)) - sum(
                    (c.weight for c in into), Fraction(0)
                )
                if scale > 0:
                    made, side = _Connection(out[0].name, i, stock, None, weight, scale), OUTFLOW
                elif scale < 0:
                    made, side = _Connection(into[0].name, i, None, stock, -weight, -scale), INFLOW
                else:
                    continue
                self.net[stock, side].append(len(self.connections))
                self.connections.append(made)
        ends = {(each.stock, each.side): each for each in problem.endpoints}
        # An endpoint of one connection that can carry is no point (2): its capacity and its request
        # are the connection's own.
        count = defaultdict(int)
        for flow in self.flows:
            for each in flow.legs or (flow,):
                pairs = [(each.source, each.sink)] + ([(each.sink, each.source)] if flow.route else [])
                for source, sink in pairs:
                    if (flow.legs and each.request <= 0) or not _carries(
                        problem, each.capacity, source, sink
                    ):
                        continue
                    count[source, OUTFLOW] += source is not None
                    count[sink, INFLOW] += sink is not None
        lone = {key for key, n in count.items() if n == 1}
        for (stock, side), each in ends.items():
            if (stock, side) not in lone:
                continue
            for k in at.get((stock, side), ()):
                connection = self.connections[k]
                i = connection.flow
                if each.capacity is not None:
                    self.caps[i].append((('endpoint', stock, side), each.capacity / connection.scale))
                if each.request > 0 and self.kinds[i] != 'legs':
                    self.requests[i] = max(self.requests[i], each.request)
        self.points = []

        def add(kind, key, stock, side, amount=None, other=()):
            members = (self.net if kind in ('empty', 'full', 'pull', 'push') else at).get((stock, side), [])
            if not members or (kind in ('pull', 'push') and not other):
                return
            ranks = {}
            settings = ends.get((stock, side))
            for j, names in enumerate(settings.priority if settings else ()):
                for name in names:
                    ranks.setdefault(name, j)
            raw = [ranks.get(self.connections[k].name, INF) for k in members]
            used = sorted(set(raw))
            ranked = tuple((k, used.index(rank)) for k, rank in zip(members, raw))
            self.points.append(_Point(kind, key, stock, ranked, len(used), amount, tuple(other)))

        for each in problem.endpoints:
            if each.capacity is not None and (each.stock, each.side) not in lone:
                add('capacity', ('capacity', each.stock, each.side), each.stock, each.side, each.capacity)
        net = self.net
        for each in problem.stocks:
            if each.lower:
                add('empty', ('empty', each.name), each.name, OUTFLOW, other=net.get((each.name, INFLOW), ()))
            if each.upper:
                add('full', ('full', each.name), each.name, INFLOW, other=net.get((each.name, OUTFLOW), ()))
        for each in problem.endpoints:
            if each.request > 0 and (each.stock, each.side) not in lone:
                add('request', ('request', each.stock, each.side), each.stock, each.side, each.request)
        for each in problem.stocks:
            if each.lower:
                add('pull', ('pull', each.name), each.name, INFLOW, other=net.get((each.name, OUTFLOW), ()))
            if each.upper:
                add('push', ('push', each.name), each.name, OUTFLOW, other=net.get((each.name, INFLOW), ()))
        self.find = {point.key: p for p, point in enumerate(self.points)}
        self.of_point = [dict(point.members) for point in self.points]
        # (point, connection, class) of each flow
        self.places = defaultdict(list)
        for p, point in enumerate(self.points):
            for k, j in point.members:
                self.places[self.connections[k].flow].append((p, k, j))

    def point(self, kind, stock):
        return self.find.get((kind, stock))

    def order(self):
        """The flows in the order of the search: from the flow with the most points, through the
        flows that share a point with one already in it."""
        near = defaultdict(set)
        for point in self.points:
            flows = {self.connections[k].flow for k, _ in point.members}
            flows |= {self.connections[k].flow for k in point.other}
            for f in flows:
                near[f] |= flows - {f}
        left = set(range(len(self.flows)))
        found = []
        while left:
            start = max(sorted(left), key=lambda f: len(self.places[f]))
            queue = [start]
            left.discard(start)
            while queue:
                f = queue.pop(0)
                found.append(f)
                for g in sorted(near[f]):
                    if g in left:
                        left.discard(g)
                        queue.append(g)
        return found


# ---- offers and asks (the definition, 5 to 7) ----------------------------------------------------


def _offer(regime, cls, weight, level):
    """The offer of a limiting point to a member of class `cls`: a number, `level` (a function of the
    level of the point, `(slope, base)`), or None for no limit."""
    kind = regime[0]
    if kind == 'free':
        return None
    j = regime[1]
    if kind == 'own':
        if cls < j:
            return (Fraction(0), weight)
        if cls == j:
            return (weight, Fraction(0)) if level else (Fraction(0), weight * regime[2])
        return (Fraction(0), Fraction(0))
    if cls < j:
        return None
    if cls == j:
        return (Fraction(1), weight) if level else (Fraction(0), weight + regime[2])
    return (Fraction(0), weight)


def _ask(regime, cls, weight, level):
    """The ask of a raising point to a member of class `cls` (as `_offer`)."""
    kind = regime[0]
    if kind == 'inactive':
        return (Fraction(0), weight)
    if kind == 'saturated':
        return None
    j = regime[1]
    if cls < j:
        return None
    if cls == j:
        return (Fraction(1), weight) if level else (Fraction(0), weight + regime[2])
    return (Fraction(0), weight)


# ---- the check of a solution against the definition ---------------------------------------------


@dataclass(frozen=True)
class Fixed:
    """A fixed point: the value of each flow by its name (a rate, the signed rate of a route, the
    served fraction of a flow with legs), the state of each point by its key (`free`, `inactive`,
    `saturated`, or (`own` or `excess`, class, level)), and the direction of each route (+1, -1).
    A route at rate zero holds in both directions (2): `alternatives` holds the same values with the
    other directions of those routes, each with its own states."""

    values: dict
    states: dict = field(default_factory=dict)
    directions: dict = field(default_factory=dict)
    alternatives: tuple = ()


def check(problem, fixed):
    """The conditions of the definition that `fixed` breaks, as texts: none for a fixed point. It reads
    only the problem and the fixed point, not the search."""
    found = []
    still = [flow.name for flow in problem.flows if flow.route and fixed.values[flow.name] == 0]
    shown = set()
    for each in (fixed, *fixed.alternatives):
        if each.values != fixed.values:
            found.append('an alternative of a fixed point has other values')
            continue
        shown.add(tuple(each.directions.get(name, 1) for name in still))
        found += _check(problem, each)
    for directions in product((1, -1), repeat=len(still)):
        if directions not in shown:
            moved = ', '.join(f'{name} {d:+d}' for name, d in zip(still, directions))
            found.append(f'a route at rate zero does not hold in each direction: none for {moved}')
    return found


def _check(problem, fixed):
    """The conditions of the definition that `fixed` breaks, with its routes in its directions."""
    found = []
    directions = {}
    for flow in problem.flows:
        if not flow.route:
            continue
        value = fixed.values[flow.name]
        directions[flow.name] = 1 if value > 0 else -1 if value < 0 else fixed.directions.get(flow.name, 1)
    model = _Model(problem, directions)
    values = []
    for flow in model.flows:
        value = fixed.values[flow.name]
        values.append(abs(value) if flow.route else value)
    states = []
    for point in model.points:
        state = fixed.states.get(point.key, ('free',) if point.limiting else ('inactive',))
        states.append(state)
        if state[0] not in (
            ('free', 'own', 'excess') if point.limiting else ('inactive', 'excess', 'saturated')
        ):
            found.append(f'{point.key}: no state {state[0]}')
            return found
        if state[0] in ('own', 'excess') and not 0 <= state[1] < point.classes:
            found.append(f'{point.key}: no class {state[1]}')
            return found
        if state[0] == 'own' and not 0 <= state[2] <= 1:
            found.append(f'{point.key}: fraction {state[2]} out of [0, 1]')
        if state[0] == 'excess' and state[2] < 0:
            found.append(f'{point.key}: increment {state[2]} below zero')
    for i, flow in enumerate(model.flows):
        if values[i] < 0:
            found.append(f'{flow.name}: value {values[i]} below zero')
        if i in model.zero:
            if values[i] != 0:
                found.append(f'{flow.name}: no leg asks for anything, so its fraction is 0')
            continue
        limit, demand = _bounds(model, states, i)
        if min(limit, demand) != values[i]:
            found.append(f'{flow.name}: value {values[i]}, but min(L, D) = min({limit}, {demand})')
    for p, point in enumerate(model.points):
        state = states[p]
        sigma = _total(model, values, (k for k, _ in point.members))
        if point.limiting:
            supply = point.amount if point.kind == 'capacity' else _total(model, values, point.other)
            if sigma > supply or (state[0] != 'free' and sigma != supply):
                found.append(f'{point.key}: {state[0]} with the sum {sigma} and the supply {supply}')
            continue
        target = _target(model, values, states, p)
        holds = {'inactive': sigma >= target, 'excess': sigma == target, 'saturated': sigma <= target}
        if not holds[state[0]]:
            found.append(f'{point.key}: {state[0]} with the sum {sigma} and the target {target}')
    # 11: a stock decides its balance as one.
    for stock in problem.stocks:
        for face, other_face in (('empty', 'full'), ('full', 'empty')):
            p = model.point(face, stock.name)
            if p is None:
                continue
            cut = False
            for k, _ in model.points[p].members:
                i = model.connections[k].flow
                limit, demand = _bounds(model, states, i, (p,))
                cut = cut or values[i] < min(limit, demand)
            if not cut:
                continue
            faces = (
                (p,)
                if model.point(other_face, stock.name) is None
                else (p, model.point(other_face, stock.name))
            )
            side = INFLOW if face == 'empty' else OUTFLOW
            for k in model.net.get((stock.name, side), ()):
                i = model.connections[k].flow
                limit, _ = _bounds(model, states, i, faces)
                if values[i] != limit:
                    found.append(
                        f'{stock.name}: a flow is cut at its {face} face, but {model.flows[i].name} is not at a '
                        f'limit of its own ({values[i]} < {limit})'
                    )
        # 11: the least raise. At a stock on both bounds, only the side that asks less is raised.
        pull, push = model.point('pull', stock.name), model.point('push', stock.name)
        if pull is None or push is None:
            continue
        idle = push if _target(model, values, states, pull) >= _target(model, values, states, push) else pull
        for k, _ in model.points[idle].members:
            i = model.connections[k].flow
            if values[i] != min(_bounds(model, states, i, (idle,))):
                found.append(
                    f'{stock.name}: its {model.points[idle].kind} raises {model.flows[i].name}, but the other '
                    'side asks more'
                )
    return found


def _bounds(model, states, i, without=()):
    """L and D of flow i (8) at the states of the points (with their levels), without the points
    `without`."""
    limit = min([value for _, value in model.caps[i]], default=INF)
    demand = INF if model.kinds[i] == 'legs' else model.requests[i]
    for p, k, j in model.places[i]:
        if p in without:
            continue
        point, connection = model.points[p], model.connections[k]
        if point.limiting:
            offer = _offer(states[p], j, connection.weight, False)
            if offer is not None:
                limit = min(limit, offer[1] / connection.scale)
        elif model.kinds[i] != 'legs':
            ask = _ask(states[p], j, connection.weight, False)
            demand = max(demand, INF if ask is None else ask[1] / connection.scale)
    return limit, demand


def _total(model, values, connections):
    """The sum of the rates of connections."""
    return sum(
        (model.connections[k].scale * values[model.connections[k].flow] for k in connections), Fraction(0)
    )


def _target(model, values, states, p):
    """The target T of raising point p (3, 10): its request, or what the other side of its stock wants
    without the opposite face and the opposite raising point of the same stock."""
    point = model.points[p]
    if point.kind == 'request':
        return point.amount
    if point.kind == 'pull':
        exclude = (model.point('empty', point.stock), model.point('push', point.stock))
    else:
        exclude = (model.point('full', point.stock), model.point('pull', point.stock))
    target = Fraction(0)
    for k in point.other:
        connection = model.connections[k]
        want = min(_bounds(model, states, connection.flow, exclude))
        if want == INF:
            return INF
        target += connection.scale * want
    return target


# ---- the search -----------------------------------------------------------------------------------


class TooLarge(Exception):
    """The search went past its budget of regimes."""


def _plus(a, b, k=1):
    """The affine form a + k b ({level: coefficient, None: constant})."""
    found = dict(a)
    for v, c in b.items():
        found[v] = found.get(v, Fraction(0)) + k * c
        if v is not None and found[v] == 0:
            del found[v]
    return found


def _form(term, p, scale):
    """The affine form of a term `(slope, base)` of the level of point p, divided by `scale`; None (no
    limit) stays None."""
    if term is None:
        return None
    slope, base = term
    found = {None: base / scale}
    if slope:
        found[p] = slope / scale
    return found


def _value(form, levels):
    return form[None] + sum((c * levels[v] for v, c in form.items() if v is not None), Fraction(0))


@dataclass
class _State:
    regime: list  # of each point: None until a flow takes a term of it
    value: list  # of each flow: the affine form of its value
    reason: list  # of each flow: the label of the term that it takes
    lo: dict  # the bounds of the level of each point that stops in a tier
    hi: dict
    multi: list  # constraints (form ≤ 0) of several levels
    flags: set  # (cut_out | cut_in | pushed | pulled, stock)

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


class _Search:
    def __init__(self, model, budget):
        self.model, self.budget, self.nodes = model, budget, 0
        self.order = model.order()
        self.found = {}  # values -> Fixed
        self.continuum = False
        self.endless = False  # a continuum whose values have no end (`_corners`)
        position = {f: n for n, f in enumerate(self.order)}
        # The points whose flows (members and the other side) all have values once the flow at each
        # position has one: their conditions hold from there on.
        self.complete = defaultdict(list)
        for p, point in enumerate(model.points):
            flows = {model.connections[k].flow for k, _ in point.members}
            flows |= {model.connections[k].flow for k in point.other}
            self.complete[max(position[f] for f in flows)].append(p)
        # A flow is limitable when it has a limit of its own or a limiting point, and raisable when a
        # raising point can raise it, or the request of an endpoint of its one connection is above its
        # weight (a flow with legs never goes above its requests).
        self.limitable = [bool(model.caps[i]) for i in range(len(model.flows))]
        self.raisable = [False] * len(model.flows)
        for i in range(len(model.flows)):
            if model.kinds[i] != 'legs' and any(
                model.requests[i] > model.connections[k].weight for k in model.of_flow[i]
            ):
                self.raisable[i] = True
            for p, _, _ in model.places[i]:
                if model.points[p].limiting:
                    self.limitable[i] = True
                elif model.kinds[i] != 'legs':
                    self.raisable[i] = True

    def run(self):
        points, flows = len(self.model.points), len(self.model.flows)
        self._visit(0, _State([None] * points, [None] * flows, [None] * flows, {}, {}, [], set()))

    # -- constraints on the levels

    def _require(self, state, form):
        """Add form ≤ 0; False when no level can hold it."""
        variables = [v for v in form if v is not None]
        if not variables:
            return form[None] <= 0
        if len(variables) == 1:
            v = variables[0]
            a, bound = form[v], -form[None] / form[v]
            if a > 0:
                state.hi[v] = min(state.hi[v], bound)
            else:
                state.lo[v] = max(state.lo[v], bound)
            return state.lo[v] <= state.hi[v]
        state.multi.append(form)
        return self._propagate(state)

    def _propagate(self, state):
        """Tighten the bounds of the levels with the constraints of several levels (a few rounds)."""
        for _ in range(3):
            changed = False
            for form in state.multi:
                parts = []
                for v, a in form.items():
                    if v is None:
                        continue
                    least = a * state.lo[v] if a > 0 else (-INF if state.hi[v] == INF else a * state.hi[v])
                    parts.append((v, a, least))
                finite = [least for _, _, least in parts if least != -INF]
                unbounded = len(parts) - len(finite)
                rest = form[None] + sum(finite, Fraction(0))
                if unbounded == 0 and rest > 0:
                    return False
                for v, a, least in parts:
                    if unbounded > (1 if least == -INF else 0):
                        continue
                    others = rest - (least if least != -INF else 0)
                    bound = -others / a
                    if a > 0 and bound < state.hi[v]:
                        state.hi[v], changed = bound, True
                    elif a < 0 and bound > state.lo[v]:
                        state.lo[v], changed = bound, True
                    if state.lo[v] > state.hi[v]:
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
        flags, model = state.flags, self.model
        if ('cut_out', stock) in flags and ('cut_in', stock) in flags:
            return False
        pull, push = model.point('pull', stock), model.point('push', stock)
        if pull is not None and state.regime[pull] is not None:
            kind = state.regime[pull][0]
            if ('cut_out', stock) in flags and kind != 'saturated':
                return False
            if ('pushed', stock) in flags and kind != 'inactive':
                return False
        if push is not None and state.regime[push] is not None:
            kind = state.regime[push][0]
            if ('cut_in', stock) in flags and kind != 'saturated':
                return False
            if ('pulled', stock) in flags and kind != 'inactive':
                return False
        return True

    # -- the search over the flows

    def _visit(self, n, state):
        self.nodes += 1
        if self.nodes > self.budget:
            raise TooLarge(f'more than {self.budget} regimes')
        if n == len(self.order):
            self._leaf(state)
            return
        self._reasons(n, self.order[n], state)

    def _set(self, state, p, regime):
        """Point p takes a state. The flows that have values hold its offers (each value is at most
        its offer) or its asks (a flow at a term of its D takes at least each ask)."""
        model = self.model
        point = model.points[p]
        state.regime[p] = regime
        if regime[0] in ('own', 'excess'):
            state.lo[p] = Fraction(0)
            state.hi[p] = Fraction(1) if regime[0] == 'own' else INF
        for k, j in point.members:
            connection = model.connections[k]
            f = connection.flow
            if state.value[f] is None:
                continue
            if point.limiting:
                offer = _form(_offer(regime, j, connection.weight, True), p, connection.scale)
                if not self._at_most(state, state.value[f], offer):
                    return False
            elif model.kinds[f] != 'legs' and state.reason[f][0] in ('request', 'ask'):
                ask = _form(_ask(regime, j, connection.weight, True), p, connection.scale)
                if not self._at_most(state, ask, state.value[f]):
                    return False
        return point.kind not in ('pull', 'push') or self._rules(state, point.stock)

    def _terms(self, i, state):
        """The L and D terms of flow i from its own limit and request and from its points that have
        a state, as affine forms of the levels (None: no limit). D is None for a flow with legs."""
        model = self.model
        limits = [{None: value} for _, value in model.caps[i]]
        demands = None if model.kinds[i] == 'legs' else [{None: model.requests[i]}]
        for p, k, j in model.places[i]:
            regime = state.regime[p]
            if regime is None:
                continue
            point, connection = model.points[p], model.connections[k]
            if point.limiting:
                offer = _offer(regime, j, connection.weight, True)
                if offer is not None:
                    limits.append(_form(offer, p, connection.scale))
            elif demands is not None:
                demands.append(_form(_ask(regime, j, connection.weight, True), p, connection.scale))
        return limits, demands

    def _reasons(self, n, i, state):
        """Flow i takes each term that can be its value: its own limit or request, or the offer or
        the ask of one of its points (which takes a state for it, if it has none)."""
        model = self.model
        if i in model.zero:
            self._chosen(n, i, ('zero',), {None: Fraction(0)}, state.copy())
            return
        legs = model.kinds[i] == 'legs'
        raised = any(not model.points[p].limiting for p, _, _ in model.places[i])
        for label, value in model.caps[i]:
            self._try(n, i, label, {None: value}, state, None, raised)
        if not legs:
            self._try(n, i, ('request',), {None: model.requests[i]}, state, None, raised)
        for p, k, j in model.places[i]:
            point, connection, regime = model.points[p], model.connections[k], state.regime[p]
            if point.limiting:
                if regime is not None:
                    options = [regime]
                else:
                    options = [('own', m) for m in range(point.classes)]
                    options += [('excess', m) for m in range(j + 1) if self._excess(p, m)]
                for option in options:
                    offer = _offer(option, j, connection.weight, True)
                    if offer is not None:
                        form = _form(offer, p, connection.scale)
                        self._try(n, i, ('offer', p, k), form, state, None if regime else (p, option), raised)
            elif not legs:
                option = ('excess', j)
                if (regime is not None and regime != option) or (regime is None and not self._raise(p, j)):
                    continue
                form = _form(_ask(option, j, connection.weight, True), p, connection.scale)
                self._try(n, i, ('ask', p, k), form, state, None if regime else (p, option), raised)

    def _excess(self, p, j):
        """Whether limiting point p can stop in excess(Cj): a member of Cj can be raised (else its
        offers limit no member of Cj, and the point is free or stops in an own tier)."""
        model = self.model
        return any(self.raisable[model.connections[k].flow] for k, c in model.points[p].members if c == j)

    def _raise(self, p, j):
        """Whether raising point p can stop in excess(Cj): each member of a class before Cj, which it
        asks without limit, has a limit."""
        model = self.model
        return all(self.limitable[model.connections[k].flow] for k, c in model.points[p].members if c < j)

    def _try(self, n, i, label, form, state, setting, raised):
        """Flow i takes `form`: it is at most each term of its L, and at a term of its D, at least each
        other one; at a term of its L, at most its request when that is its only D term."""
        branch = state.copy()
        if setting is not None and not self._set(branch, *setting):
            return
        limits, demands = self._terms(i, branch)
        if not all(self._at_most(branch, form, other) for other in limits):
            return
        if label[0] in ('request', 'ask'):
            if not all(self._at_most(branch, other, form) for other in demands):
                return
        elif demands is not None and not raised and not self._at_most(branch, form, demands[0]):
            return
        self._chosen(n, i, label, form, branch)

    def _chosen(self, n, i, label, form, state):
        """Flow i takes the term `form` (its reason `label`); the rules of the stocks follow."""
        state.value[i], state.reason[i] = form, label
        if label[0] in ('offer', 'ask'):
            model = self.model
            point = model.points[label[1]]
            flag = {'empty': 'cut_out', 'full': 'cut_in', 'push': 'pushed', 'pull': 'pulled'}.get(point.kind)
            if flag is not None:
                state.flags.add((flag, point.stock))
                if not self._rules(state, point.stock):
                    return
        # The conditions of the points whose flows all have values now.
        for p in self.complete[n]:
            condition = self._condition(state, p)
            if condition is None:
                continue
            equal, form = condition
            if not self._require(state, form):
                return
            if equal and not self._require(state, _plus({None: Fraction(0)}, form, -1)):
                return
        self._visit(n + 1, state)

    # -- the conditions of the points (9)

    def _sum(self, state, connections):
        found = {None: Fraction(0)}
        for k in connections:
            connection = self.model.connections[k]
            found = _plus(found, state.value[connection.flow], connection.scale)
        return found

    def _condition(self, state, p):
        """The condition of point p in its state: (True, form) for form = 0, (False, form) for
        form ≤ 0, or None when it adds nothing here (an inactive pull or push: the face of its stock
        holds it; a saturated one whose stock cuts a flow: the cut holds it; a raising point with no
        state: the leaf gives it one). A limiting point with no state is free."""
        point = self.model.points[p]
        regime = state.regime[p]
        if regime is None and not point.limiting:
            return None
        kind = 'free' if regime is None else regime[0]
        sigma = self._sum(state, [k for k, _ in point.members])
        other = (
            {None: point.amount} if point.kind in ('capacity', 'request') else self._sum(state, point.other)
        )
        gap = _plus(sigma, other, -1)
        if kind in ('own', 'excess'):
            return True, gap
        if kind == 'free':
            return False, gap
        if point.kind == 'request':
            return False, (_plus({None: Fraction(0)}, gap, -1) if kind == 'inactive' else gap)
        cut = ('cut_out' if point.kind == 'pull' else 'cut_in', point.stock)
        if kind == 'saturated' and cut not in state.flags:
            return False, gap
        return None

    # -- a leaf: every flow has its reason

    def _leaf(self, state):
        model = self.model
        equations, constraints = [], list(state.multi)
        for p in range(len(model.points)):
            condition = self._condition(state, p)
            if condition is not None:
                (equations if condition[0] else constraints).append(condition[1])
        levels = sorted(set(state.lo))
        solved = _solve_linear(equations, levels)
        if solved is None:
            return
        start, basis = solved
        for v in levels:
            constraints.append({v: Fraction(-1), None: state.lo[v]})
            if state.hi[v] != INF:
                constraints.append({v: Fraction(1), None: -state.hi[v]})
        passing = []
        points, rays = _corners(constraints, start, basis)
        for theta in points:
            at = dict(start)
            for t, direction in zip(theta, basis):
                for v, c in direction.items():
                    at[v] += t * c
            fixed = self._fixed(state, at)
            if fixed is not None and not _check(model.problem, fixed):
                passing.append(fixed)
        distinct = {tuple(sorted(each.values.items())): each for each in passing}
        if len(distinct) > 1:
            self.continuum = True
            # A direction without end of the levels that moves a value: the values have no end.
            for ray in rays:
                moved = {
                    v: sum((t * direction[v] for t, direction in zip(ray, basis)), Fraction(0))
                    for v in levels
                }
                if any(
                    any(c * moved.get(v, 0) for v, c in form.items() if v is not None) for form in state.value
                ):
                    self.endless = True
        for key, each in distinct.items():
            self.found.setdefault(key, each)

    def _fixed(self, state, levels):
        """The fixed point of a leaf at the levels, or None: a raising point that no flow is at the
        ask of takes the state of its sums (`_settle`)."""
        model = self.model
        values, directions = {}, {}
        magnitudes = [_value(state.value[i], levels) for i in range(len(model.flows))]
        for i, flow in enumerate(model.flows):
            value = magnitudes[i]
            if flow.route:
                sign = 1 if model.connections[model.of_flow[i][0]].name.endswith('.forward') else -1
                directions[flow.name] = sign
                value = sign * value
            values[flow.name] = value
        states, unset = [], []
        for p, point in enumerate(model.points):
            regime = state.regime[p]
            if regime is None:
                states.append(('free',) if point.limiting else ('inactive',))
                if not point.limiting:
                    unset.append(p)
            else:
                states.append((*regime, levels[p]))
        # The raising points that no flow is at the ask of take the states of their sums; a target
        # reads the states of the others, so they settle in rounds.
        for _ in range(len(unset) + 2):
            changed = False
            for p in unset:
                regime = self._settle(state, p, magnitudes, states)
                if regime is None:
                    return None
                if regime != states[p]:
                    states[p], changed = regime, True
            if not changed:
                break
        return Fixed(values, {point.key: states[p] for p, point in enumerate(model.points)}, directions)

    def _settle(self, state, p, values, states):
        """The state of a raising point that no flow is at the ask of: inactive when its sum is above
        its target, saturated when below; at the target, the state that asks the most of the flows
        at a limit (stops in excess(Cj) at 0, with each class before Cj at a limit) and no more than
        each other flow takes. The rules of its stock come first (10, 11)."""
        model = self.model
        point = model.points[p]
        held = [0] * point.classes
        for k, j in point.members:
            f = model.connections[k].flow
            if model.kinds[f] == 'legs' or state.reason[f][0] not in ('request', 'ask'):
                held[j] += 1
        counts = [0] * point.classes
        for _, j in point.members:
            counts[j] += 1
        reach = 0  # the classes before Cj are all at a limit for each j ≤ reach
        while reach < point.classes and held[reach] == counts[reach]:
            reach += 1
        best = ('saturated',) if reach == point.classes else ('excess', reach, Fraction(0))
        if point.kind in ('pull', 'push'):
            cut, pushed = ('cut_out', 'pushed') if point.kind == 'pull' else ('cut_in', 'pulled')
            if (cut, point.stock) in state.flags:
                return ('saturated',) if reach == point.classes else None
            if (pushed, point.stock) in state.flags:
                return ('inactive',)
        target = _target(model, values, states, p)
        sigma = _total(model, values, (k for k, _ in point.members))
        if sigma > target:
            return ('inactive',)
        if sigma < target:
            return ('saturated',) if reach == point.classes else None
        return best if reach > 0 else ('inactive',)


def _solve_linear(equations, variables):
    """The solutions of equations (affine forms = 0) in `variables`: (a solution, a basis of the
    directions in which it can move), or None."""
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


def _corners(constraints, start, basis):
    """Points θ of {θ: each constraint ≤ 0 at start + Σ θ basis}: none when it is empty; else its
    corners, their middle, and a point out along each open direction (one point when it has no free
    direction). Gives (the points, the directions without end of the set: `_rays`)."""
    rows = _rows(constraints, start, basis)
    if rows is None:
        return [], []
    points = _points(rows, len(basis))
    return points, (_rays(rows, len(basis)) if points else [])


def _rows(constraints, start, basis):
    """The constraints as (slopes in θ, constant), without those that no θ moves; None when one of
    those does not hold."""
    rows = set()
    for form in constraints:
        constant = _value(form, start) if any(v is not None for v in form) else form[None]
        slopes = tuple(
            sum((form.get(v, Fraction(0)) * c for v, c in direction.items()), Fraction(0))
            for direction in basis
        )
        if not any(slopes):
            if constant > 0:
                return None
            continue
        rows.add((slopes, constant))
    return sorted(rows)


def _points(rows, d):
    """The points of `_corners` in θ, of d dimensions."""

    def holds(theta):
        return all(
            sum((s * t for s, t in zip(slopes, theta)), Fraction(0)) + constant <= 0
            for slopes, constant in rows
        )

    if d == 0:
        return [()] if holds(()) else []
    if d == 1:
        lo, hi = -INF, INF
        for (slope,), constant in rows:
            if slope > 0:
                hi = min(hi, -constant / slope)
            elif slope < 0:
                lo = max(lo, -constant / slope)
            elif constant > 0:
                return []
        if lo > hi:
            return []
        if lo == -INF and hi == INF:
            return [(Fraction(0),), (Fraction(1),)]
        if lo == -INF:
            return [(hi,), (hi - 1,)]
        if hi == INF:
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
                moved = tuple(middle[m] + (step * 1000 if m == n else 0) for m in range(d))
                if holds(moved):
                    found.append(moved)
    elif holds(tuple(Fraction(0) for _ in range(d))):
        found.append(tuple(Fraction(0) for _ in range(d)))
    return found


def _rays(rows, d):
    """The directions without end of {θ: each row ≤ 0}, exactly: each θ ≠ 0 with slopes·θ ≤ 0 for each
    row is a sum of them. They are the lines of the set (both ways), else the edges of its cone, each on
    d - 1 rows held at equality. Where the set holds a line, the lines alone stand for its directions,
    and each of them moves the set without end."""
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


# ---- the solution of a problem ------------------------------------------------------------------


@dataclass
class Solution:
    """The fixed points of a problem. Each part of the problem (a set of flows that share a point) has
    its own: `parts` lists, for each, its distinct fixed points (where a part has a continuum, some of
    its points: the corners of each of its sets, their middle, and points out along their open
    directions), `continua` whether each part has a continuum, and `endless` whether each part has one
    whose values have no end. `part(n)` is the solution of part n alone. `fixed` gives the fixed points of
    the whole problem (at most `limit` of them)."""

    parts: list
    continua: list
    endless: list

    @property
    def continuum(self):
        """Whether a part has a continuum of fixed points."""
        return any(self.continua)

    def part(self, n):
        return Solution([self.parts[n]], [self.continua[n]], [self.endless[n]])

    @property
    def unique(self):
        """The values of the one fixed point, or None where there are several (or none)."""
        if self.continuum or any(len(found) != 1 for found in self.parts):
            return None
        return self.fixed()[0].values

    @property
    def greatest(self):
        """The values of the greatest fixed point (the ruling R2 under change 36): in each part, the fixed
        point where each flow carries at least as much as in every other, where each flow has one sign
        in all of them. None where a part has no fixed point, no such one, or a continuum whose values
        have no end. The greatest point of a set of fixed points that has an end is one of its corners,
        so the corners that `parts` holds decide."""
        values = {}
        for found, endless in zip(self.parts, self.endless):
            if not found or endless:
                return None
            names = list(found[0].values)
            for name in names:
                if any(each.values[name] > 0 for each in found) and any(
                    each.values[name] < 0 for each in found
                ):
                    return None
            best = next(
                (
                    each
                    for each in found
                    if all(
                        abs(each.values[name]) >= abs(other.values[name]) for other in found for name in names
                    )
                ),
                None,
            )
            if best is None:
                return None
            values.update(best.values)
        return values

    def fixed(self, limit=64):
        found = []
        for chosen in product(*self.parts):
            merged = []
            for each in product(*[(one, *one.alternatives) for one in chosen]):
                values, states, directions = {}, {}, {}
                for one in each:
                    values.update(one.values)
                    states.update(one.states)
                    directions.update(one.directions)
                merged.append(Fixed(values, states, directions))
            found.append(Fixed(merged[0].values, merged[0].states, merged[0].directions, tuple(merged[1:])))
            if len(found) >= limit:
                break
        return found


def split(problem):
    """The problem in parts: sets of flows that share a point, each with its stocks and endpoints. Only
    a connection that can carry joins flows (2, `_carries`; a leg that asks for nothing carries nothing
    too), as in the engine (`network.carrying`): so a closed pipe joins no two parts."""
    stocks = {each.name: each for each in problem.stocks}
    ends = {(each.stock, each.side): each for each in problem.endpoints}
    parent = list(range(len(problem.flows)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    meets = defaultdict(list)
    for i, flow in enumerate(problem.flows):
        if flow.legs:
            ends_of = [
                (each.source, each.sink)
                for each in flow.legs
                if each.request > 0 and _carries(problem, each.capacity, each.source, each.sink)
            ]
        else:
            ends_of = [(flow.source, flow.sink)] + ([(flow.sink, flow.source)] if flow.route else [])
            ends_of = [
                (source, sink) for source, sink in ends_of if _carries(problem, flow.capacity, source, sink)
            ]
        for source, sink in ends_of:
            for stock, side in ((source, OUTFLOW), (sink, INFLOW)):
                if stock is None:
                    continue
                on = stocks.get(stock)
                if on is not None and (on.lower or on.upper):
                    meets[('stock', stock)].append(i)
                settings = ends.get((stock, side))
                if settings is not None and (settings.capacity is not None or settings.request > 0):
                    meets[('end', stock, side)].append(i)
    for flows in meets.values():
        for i in flows[1:]:
            parent[root(i)] = root(flows[0])
    groups = defaultdict(list)
    for i in range(len(problem.flows)):
        groups[root(i)].append(i)
    found = []
    for members in groups.values():
        flows = tuple(problem.flows[i] for i in members)
        names = set()
        for flow in flows:
            for each in flow.legs or (flow,):
                names.update(name for name in (each.source, each.sink) if name is not None)
        found.append(
            Problem(
                flows,
                tuple(each for each in problem.stocks if each.name in names),
                tuple(each for each in problem.endpoints if each.stock in names),
            )
        )
    return found


def solve(problem, budget=None):
    """Every fixed point of a problem (`Solution`). A part whose search tries more than `budget`
    regimes (BUDGET where None) raises `TooLarge`.

    Each part is searched with each direction of each of its routes. A fixed point where a route has
    rate zero is kept only where the same values are a fixed point with each direction of each such
    route (2); it carries those as its `alternatives`.

    A run of the oracle asks for the same problem at each moment where its sharing does not change, so
    `solve` keeps the solutions of the last SOLVED problems with their budgets (`_solved`) and gives
    the same `Solution` again. No caller changes a `Solution`."""
    return _solved(problem, BUDGET if budget is None else budget)


@functools.lru_cache(maxsize=SOLVED)
def _solved(problem, budget):
    """The solution of a problem with a budget (`solve`)."""
    parts, continua, endless = [], [], []
    for part in split(problem):
        names = [flow.name for flow in part.flows if flow.route]
        searched = {}  # directions -> {values: Fixed}
        broad = set()  # the directions whose search has a continuum
        endless_part = False  # a search of the part has a continuum whose values have no end
        for chosen in product((1, -1), repeat=len(names)):
            search = _Search(_Model(part, dict(zip(names, chosen))), budget)
            search.run()
            searched[chosen] = search.found
            if search.continuum:
                broad.add(chosen)
            endless_part = endless_part or search.endless
        found, continuum = {}, False
        for chosen, fixed_points in searched.items():
            for key, each in fixed_points.items():
                if key in found:
                    continue
                still = [n for n, name in enumerate(names) if each.values[name] == 0]
                others = []
                for flips in product((1, -1), repeat=len(still)):
                    other = list(chosen)
                    for n, d in zip(still, flips):
                        other[n] = d
                    other = tuple(other)
                    if other != chosen:
                        others.append(searched[other].get(key))
                if all(other is not None for other in others):
                    found[key] = Fixed(each.values, each.states, each.directions, tuple(others))
                    continuum = continuum or chosen in broad
        parts.append(list(found.values()))
        continua.append(continuum)
        endless.append(endless_part)
    return Solution(parts, continua, endless)


def fixed_points(problem, budget=None):
    """The values of each fixed point of a problem (for a continuum, some of them)."""
    return [each.values for each in solve(problem, budget).fixed()]


# ---- the problem of a compiled model at a time ---------------------------------------------------


def problem_at(model, record, t):
    """The sharing problem of a run of a compiled model (`compile_text`) at time t: its flows, its
    endpoints and their allocations (`priority(...)` of connections; a projection ranks by the keys
    that the record holds at t), the requests, capacities and levels that the record holds at t, and
    the declared constant bounds of its stocks (a level within the comparison band of the run of a
    bound is on it)."""
    from napkin.engine import read
    from napkin.engine.timeline import Plan
    from napkin.engine.timeline.plan import DIRECTED, ROUTE
    from napkin.engine.timeline.record import Reader, declaration, key_of
    from napkin.expressions import evaluate

    program = model.program
    plan = Plan.of(program, model.configuration)
    reader = Reader(record, program)
    cache = {}

    def number(path):
        if path is None:
            return None
        if path not in cache:
            (reading,) = read(record, program, [path], [float(t)])
            value = reading.values[0]
            cache[path] = (
                exact(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None
            )
        return cache[path]

    flows, stores = [], set()
    for name, flow in plan.flows.items():
        if flow.kind == DIRECTED:
            flows.append(
                directed(name, flow.source, flow.sink, number(flow.request) or 0, number(flow.capacity))
            )
        elif flow.kind == ROUTE:
            flows.append(
                route(name, flow.source, flow.sink, number(flow.request) or 0, number(flow.capacity))
            )
        else:
            parts = []
            for each in flow.legs:
                short = each.name[len(name) + 1 :] if each.name.startswith(f'{name}.') else each.name
                parts.append(
                    leg(short, each.source, each.sink, number(each.request) or 0, number(each.capacity))
                )
            flows.append(legs(name, *parts))
        for connection in flow.connections:
            stores.update(store for store in (connection.source, connection.sink) if store is not None)
    endpoints = []
    for (store, side), end in plan.ends.items():
        classes = []
        for item in plan.rankings.get((store, side), ()):
            if item[0] == 'one':
                classes.append((item[1],))
            else:
                keyed = defaultdict(list)
                for key, connection in item[1]:
                    keyed[number(key) if isinstance(key, str) else key].append(connection)
                classes.extend(tuple(keyed[key]) for key in sorted(keyed))
        capacity, request = number(end.capacity), number(end.request) or Fraction(0)
        if capacity is not None or request > 0 or classes:
            endpoints.append(endpoint(store, side, capacity, request, classes))
    factor = Fraction(repr(float(record.manifest.numerics.comparison_factor)))
    scales = dict(record.manifest.comparison_scales)
    stocks = []
    for store in sorted(stores):
        key = key_of(program, store)
        level = number(store)
        declared = declaration(program, key)
        scale = abs(exact(float(scales.get(str(key)) or reader.checked(key)[1])))
        on = []
        for side in (declared.part.lower, declared.part.upper):
            if side is None or side.reads or level is None:
                on.append(False)
                continue
            bound = exact(float(evaluate(side.node, {}, reader.units)))
            on.append(abs(level - bound) <= factor * max(scale, abs(level), abs(bound)))
        if any(on):
            stocks.append(Stock(store, *on))
    return Problem(tuple(flows), tuple(stocks), tuple(endpoints))
