"""The flows that a component integrates, as slots and places in place of names: what a flow draws and gives, the
rates of a connected set of flows (`FlowSet`), and the definitions that its settings read (`needed`).
"""

from __future__ import annotations

from napkin.engine.failures import SimulationError

from . import Mutual, NotCovered
from .allocate import LEGS, ROUTE, Sharing, Unproved
from .arms import Arm
from .jets import INF


class Connection:
    """What a flow draws from or gives to a stock: the slots of its two ends (None: outside), of its request and of
    its capacity (None: none). `backward` is the leg of a route against its direction. `leg` is the slot of the
    rate of a leg, None for another connection."""

    __slots__ = (
        'backward', 'base', 'capacity', 'flow', 'folds', 'kind', 'leg', 'name', 'number', 'point', 'request', 'sink',
        'source',
    )  # fmt: skip


class Flow:
    """A flow: its connections, the slot of its value (`primary`; `outputs` are all the slots that it gives), its
    number in the order of the flows, and the component that integrates it."""

    __slots__ = ('component', 'connections', 'kind', 'name', 'number', 'outputs', 'primary')


class FlowSet:
    """The flows of one connected set as a component reads them: slots and places in place of names.

    `counts`: the stocks change by its rates. A set whose flows a declared solver decides has their shares without
    the solver too, for the flows that the solver does not name, and those change nothing. `decides`: a declared
    solver gives the rates (`decide.DecidedSet`)."""

    counts, decides = True, False

    def __init__(self, flows, place, ends, names):
        self.flows, self.kinds = flows, [flow.kind for flow in flows]
        self.connections = [c for flow in flows for c in flow.connections]
        numbers = iter(range(len(self.connections)))
        self.groups = [[next(numbers) for _ in flow.connections] for flow in flows]
        self.requests = [c.request for c in self.connections]
        self.capacities = [c.capacity for c in self.connections]
        self.backward = [c.backward for c in self.connections]
        self.outputs = [flow.primary for flow in flows]
        self.source = [place.get(c.source, -1) for c in self.connections]
        self.sink = [place.get(c.sink, -1) for c in self.connections]
        self.meet = {}
        for j, c in enumerate(self.connections):
            for side, e in ((0, c.source), (1, c.sink)):
                if e is not None:
                    self.meet.setdefault((side, e), []).append(j)
        self.limits, self.wants = [], []  # (the end by the place of its stock, a slot, its connections)
        for (side, e), js in self.meet.items():
            request, capacity = ends.get((side, e), (None, None))
            if capacity is not None:
                self.limits.append(((side, place[e]), capacity, js))
            if request is not None:
                self.wants.append(((side, place[e]), request, js))
        self.amounts = [i for _, i, _ in (*self.limits, *self.wants)]
        self.barred = [
            i for _, i, js in self.wants if any(self.connections[j].flow.kind == ROUTE for j in js)
        ]
        self.stocks = sorted({place[e] for _, e in self.meet})
        # `held`: at each corner of the rests (`rests.py`) what a step holds, an arm or (the rates, the values of the
        # flows) that hold. `corner` is the present one, and `state` the last state of the rule with its corner.
        self.held, self.state, self.corner = {}, (0, None), 0
        self.asked = None  # what the set asks while its rates hold, for `turned`
        self.sharing = Sharing(
            [flow.name for flow in flows], names, self.kinds, self.groups, self.source, self.sink, {}
        )

    def settings(self):
        """The slots of what the set asks: requests, then capacities and the settings of the endpoints."""
        slots = (*self.requests, *self.capacities, *(i for _, i, _ in (*self.limits, *self.wants)))
        return [i for i in slots if i is not None]

    def more(self):
        """The other slots that its rates follow from: none."""
        return []

    def ranked(self):
        """The priorities of its endpoints may be others."""

    def rates(self, V, H, instant):
        """The rate of each connection in V, where the value of each flow goes too. `instant`: the state of rule E
        there; else what the step holds, in which a request goes on below zero."""
        held = None if instant else self.held[self.corner]
        if held.__class__ is tuple:
            x, values = held
            for i, v in zip(self.outputs, values):
                V[i] = v
            return x
        requests, capacities = self.wished(V)
        if instant:
            requests, capacities = map(positive, (requests, capacities))
            x, values = self.now(V, H, requests, capacities)
        else:
            amounts = [V[i] for i in self.amounts]
            sum(requests) + sum(capacities) + sum(amounts)  # each has a value, or this has none
            ranks = self.sharing.ranks
            x, values = held.rates(
                requests, capacities, amounts, self.sharing.shares(requests) if ranks else {}
            )
            for n, u, js in held.tied:
                ranks[n].levels[self.corner], ranks[n].open[self.corner] = held.last[1][u], js
        for i, v in zip(self.outputs, values):
            V[i] = v
        return x

    def wished(self, V):
        """The request and the capacity of each connection in V, where a step can be past the time of a zero."""
        requests = [-V[i] if backward else V[i] for i, backward in zip(self.requests, self.backward)]
        return requests, [INF if i is None else V[i] for i in self.capacities]

    def now(self, V, H, requests, capacities):
        """(the rate of each connection, the value of each flow) by rule E at the state in V."""
        x, values, state = [0.0] * len(requests), [], None
        for kind, js in zip(self.kinds, self.groups):
            if kind == LEGS:
                part = 1.0 if any(requests[j] > 0 for j in js) else 0.0
                for j in js:
                    if capacities[j] < requests[j] * part:
                        part = capacities[j] / requests[j]
                for j in js:
                    x[j] = part * requests[j]
                values.append(part)
                continue
            for j in js:
                x[j] = requests[j] if requests[j] <= capacities[j] else capacities[j]
            values.append(x[js[0]] - x[js[1]] if kind == ROUTE else x[js[0]])
        for i in self.barred:
            if V[i] > 0:
                raise SimulationError(
                    'a request at an endpoint that a route meets has no answer', kind='sharing_undefined'
                )
        if (
            self.sharing.ranks
            or any(H[s] for s in self.stocks)
            or any(sum(x[j] for j in js) > V[i] for _, i, js in self.limits)
            or any(V[i] > sum(x[j] for j in js) for _, i, js in self.wants)
        ):
            state = self.sharing.solve(requests, capacities, *self.bounds(V, H))
            values = state.values
            for k, v in enumerate(values):
                self.carry(x, k, v, requests)
        else:
            self.sharing.settings = None  # its last solution is not that of these bounds
        self.state = self.corner, state
        return x, values

    def carry(self, x, k, v, requests):
        """Write the rates of the connections of a flow with the value v."""
        kind, js = self.kinds[k], self.groups[k]
        if kind == LEGS:
            for j in js:
                x[j] = v * requests[j]
        elif kind == ROUTE:
            x[js[0]], x[js[1]] = max(v, 0.0), max(-v, 0.0)
        else:
            x[js[0]] = v

    def turned(self, V, H, stocks):
        """Share again the rates that hold, where only the bounds of some stocks are others; the flows that change."""
        x, values = self.held[0]
        if self.asked is None:
            self.asked = *map(positive, self.wished(V)), *self.bounds(V, H)[:2]
        requests, capacities, *_ = self.asked
        found = self.sharing.turn(self.asked, {s: H[s] for s in stocks})
        if found is None:
            _, new = self.now(V, H, requests, capacities)
            found = {k: v for k, (v, old) in enumerate(zip(new, values)) if v != old}
        for k, v in found.items():
            values[k] = v
            self.carry(x, k, v, requests)
        return found

    def net(self, s):
        """(the net rate, the gross rate) of a stock by the rates that hold."""
        x = self.held[0][0]
        out, into = (sum([x[j] for j in self.sharing.at.get((side, s), ())]) for side in (0, 1))
        return into - out, into + out

    def bounds(self, V, H):
        """The amounts of the endpoints that have one, and the stocks on each bound."""
        limits, wants = ({end: float(V[i]) for end, i, _ in ends} for ends in (self.limits, self.wants))
        return limits, wants, [s for s in self.stocks if H[s] & 1], [s for s in self.stocks if H[s] & 2]

    def raises(self, V, end):
        """Whether the request of an endpoint raises its flows at the state in V: they carry what it asks, and it asks
        for more than they do."""
        i, js = next((i, js) for e, i, js in self.wants if e == end)
        carried = asked = 0.0
        for j in js:
            k, v = self.sharing.owner[j], abs(V[self.requests[j]])
            value = V[self.outputs[k]]
            carried += value * v if self.kinds[k] == LEGS else max(-value if self.backward[j] else value, 0.0)
            asked += v
        return V[i] > asked and carried >= V[i] * (1 - 1e-9)

    def keep(self, V, H):
        """The arm that the state in V has, which `now` has just found."""
        requests, capacities = self.wished(V)
        asked, bounds = positive(requests), self.bounds(V, H)
        corner, state = self.state  # the parts of a state say what the last one found
        if (
            corner != self.corner or state is None or state.islands is None
        ):  # nothing binds, or a part was solved
            state = self.sharing.solve(asked, capacities, *bounds, whole=True)
            self.state = self.corner, state  # what is solved now takes the parts of the last state
        if state.islands is None:
            raise NotCovered(Unproved.what)
        factors = self.sharing.shares(requests) if self.sharing.ranks else {}
        settings, (turns, ways) = (requests, capacities, *bounds, factors), state.turns
        others, share = [], self.sharing.local
        for how in ways[1:]:
            others.append(self.arm(share(asked, capacities, *bounds, how), asked, settings, turns))
        if others:  # the units say what they said last
            state = share(asked, capacities, *bounds, ways[0])
        return self.arm(state, asked, settings, turns, others)

    def arm(self, state, asked, settings, turns, others=()):
        """The arm of a state, with the facts by which there is no other one."""
        facts = self.sharing.single(state, asked, *settings[1:-1])
        return Arm(self.sharing, state, *settings, facts, turns, others)

    def turn(self, number):
        """The set is at another corner of the rests from now on."""
        self.corner = number
        self.sharing.corner(number)


def positive(amounts):
    """Amounts that are not below zero, each a float: the record tells an integer 0 from 0.0."""
    return [float(v) if v > 0 else 0.0 for v in amounts]


class Item:
    """A definition of a component that moves: its slot, its frame, how a step holds it, the place `c` of its
    choices in `S`, and the slots of its reads that move."""

    __slots__ = ('b', 'c', 'definition', 'held', 'moves', 'slot')

    def __init__(self, slot, definition, b, held, c, moves):
        self.slot, self.definition, self.b, self.held, self.c, self.moves = (
            slot,
            definition,
            b,
            held,
            c,
            moves,
        )


def needed(cells, roots, done, reads, start=0, leaves=None):
    """The items of the definitions that move and that `roots` read, each after those that it reads. `done` holds
    the slots that are leaves or have an item; `reads` gets the slots that hold. No recursion: a chain of formulas
    can be long. With `leaves`, a watched condition asks: it gets the stocks and the rates that the condition reads,
    and the definitions hold the sides of the bands."""
    items, waiting, moving = [], list(roots), cells.moving
    while waiting:
        i = waiting[-1]
        if i in done or not moving[i]:
            if i not in done:
                reads[i] = None
            waiting.pop()
            continue
        if i not in cells.cell and leaves is not None:
            leaves[i] = None
            done.add(i)
            continue
        if i not in cells.cell:
            raise Mutual
        definition, b, all_reads = cells.cell[i]
        more = [r for r in all_reads if moving[r] and r not in done]
        if more:
            if len(waiting) > 5 * len(moving) + 100:
                raise SimulationError(f'{cells.names[i]}: a formula that reads itself', kind='reads_itself')
            waiting += more
            continue
        waiting.pop()
        done.add(i)
        moves = tuple(moving[r] for r in all_reads)
        reads.update((r, None) for r, m in zip(all_reads, moves) if not m)
        held = definition.held(moves, leaves is not None)
        items.append(Item(i, definition, b, held, start, [r for r, m in zip(all_reads, moves) if m]))
        start += held.count
    return items
