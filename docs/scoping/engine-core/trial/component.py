"""The flows that integrate together: their rates at a state, their steps, and what a step holds.

A **component** is one or more connected sets of flows with their stocks, and the definitions that their settings
read. It has a mode, which holds during its steps:

- `H`: for each stock, the bounds on which it is held (1 the lower, 2 the upper, 3 both);
- `S`: the held choices of its definitions (`emit.py`).

`decide` finds the mode just after a time. `hold` finds what each guard compares in that mode (`guards.py`), and a
step ends where the first guard is passed. There the component decides again. During a step each set also holds the
arm of its sharing, which says what sets each rate (`arms.py`): so the rates are smooth, and go on past the end of the
arm and past the bounds of the stocks. The exact search of the states of rule E never runs inside a step.

The parts of the component are in files of their own: `flows.py` (the flows as slots), `settle.py` (the mode), `steps.py`
(the steps), `lines.py` (those of rates that hold) and `holds.py` (what must hold in a step). Here is what they share: the rates at a state, and what the
run reads."""

from __future__ import annotations

import math

import numpy as np

from napkin.engine.failures import SimulationError

from . import NotCovered, jets
from .allocate import LEGS, ROUTE, Unproved
from .emit import FAULTS, MISSING, NoValue
from .flows import Item, needed
from .holds import Holding
from .jets import INF
from .lines import Straight
from .orders import give_tiers, ladders
from .rests import Rests
from .settle import Settling
from .steps import Stepping


class Component(Settling, Stepping, Straight, Holding):
    """See the module. `cells` are the slots of the run, `sets` the flows of each connected set, each set after
    those whose rates it reads."""

    def __init__(self, cells, sets, network, settings, number):
        self.cells, self.numerics, self.network, self.number = cells, settings, network, number
        V, moving = cells.V, cells.moving
        self.flows = [flow for flows in sets for flow in flows]
        self.stocks = sorted(
            {e for flow in self.flows for c in flow.connections for e in (c.source, c.sink) if e is not None}
        )
        self.place = {i: k for k, i in enumerate(self.stocks)}
        self.low = [float(cells.bounds[i][0]) for i in self.stocks]
        self.high = [float(cells.bounds[i][1]) for i in self.stocks]
        self.scale = np.array([cells.scales[i] for i in self.stocks], dtype=float)
        # The stocks of which it has a part only (`pools.py`). The levels are then those of the part.
        self.pools = {k: network.pools[i] for i, k in self.place.items() if i in network.pools}
        for k, pool in self.pools.items():
            self.low[k], self.high[k] = pool.join(self, k)
            self.scale[k] /= pool.count  # so all parts together are as exact as the whole
        F = cells.tools.factor
        self.near_bounds = [  # a level up to the one, or from the other on, is on its bound within the band
            (
                low + F * max(size, abs(low)) if low > -INF else -INF,
                high - F * max(size, abs(high)) if high < INF else INF,
            )
            for low, high, size in zip(self.low, self.high, self.scale.tolist())
        ]
        for k in self.pools:  # a part is never on a bound
            self.near_bounds[k] = -INF, INF
        self.reads, done = {}, {*self.stocks, 0}
        self.parts, self.items, self.sets, self.keys, size = [], [], [], [], 0
        self.ordered = []  # of each set, what ranks at its ends (`network.Network.ranked`)
        names = [cells.names[i] for i in self.stocks]
        for flows in sets:
            for made in network.allocated(flows, self.place, names):
                self.ordered.append(network.ranked(made.flows, self.place))
                made.bands = [cells.least(i) for i in made.requests]
                new = needed(cells, [*made.settings(), *made.more()], done, self.reads, start=size)
                size += sum(item.held.count for item in new)
                self.sets.append(made)
                self.items += new
                self.parts += [*new, made]
                done.update(made.outputs)
                if not made.counts:
                    moves = any(moving[i] for i in made.settings())
                    for i in made.outputs:
                        cells.moves(i, moves)
        keys = [
            k
            for items in self.ordered
            for item in items.values()
            for how, rows in item
            if how == 'keyed'
            for k, _ in rows
            if isinstance(k, int)
        ]
        self.keys = [i for i in keys if not moving[i]]
        self.reads.update(dict.fromkeys(self.keys))
        new = needed(cells, keys, done, self.reads, start=size)
        size += sum(item.held.count for item in new)
        self.items += new
        self.parts += new
        self.ranking = {item.slot for item in new}  # what only the keys of ranks read
        # Each set with the definitions that come before it and after the set before.
        self.blocks, items = [], []
        for part in self.parts:
            if part.__class__ is Item:
                items.append(part)
            else:
                self.blocks.append((items, part))
                items = []
        self.rankers = items
        self.ladders = ladders(self.ordered, moving)
        for i in self.reads:
            cells.pull(i)
        self.outputs = [i for made in self.sets for i in made.outputs]
        self.output_place = {i: k for k, i in enumerate(self.outputs)}
        self.deciders = [made for made in self.sets if made.decides and made.moves(moving)]
        self.source = [s if made.counts else -1 for made in self.sets for s in made.source]
        self.sink = [s if made.counts else -1 for made in self.sets for s in made.sink]
        self.set_of = {s: n for n, made in enumerate(self.sets) if made.counts for s in made.stocks}
        self.asks = [[] for _ in self.stocks]  # of each stock, the requests that touch it
        for made in self.sets:
            for i, *ends in zip(made.requests, made.source, made.sink):
                for s in {*ends} - {-1}:
                    self.asks[s].append(i)
            for (_, s), i, _ in made.wants:
                self.asks[s].append(i)
        self.choosing = [item for item in self.items if item.held.count]
        self.H = [0] * len(self.stocks)
        # The rests, the choices and the held bounds of each corner of them, and the ends that join flows there.
        self.rests, self.corners, self.coupled = [], [([0] * size, list(self.H))], {}
        self.still = [False] * len(self.stocks)  # the levels that do not move
        self.ready = (
            None  # the rests with their corners (`rests.Rests`), made again after each change of them
        )
        self.again, self.met = False, ()
        asked = {i: made for made in self.sets for i in made.settings()}
        routed = {c.request for flow in self.flows if flow.kind == ROUTE for c in flow.connections}
        more = [i for made in self.sets for i in made.more()]
        self.settings = [i for i in dict.fromkeys((*asked, *more)) if moving[i]]
        # Of each setting that moves, the stocks of its rates, as (stock, None, None). A leg gives its flow one part of
        # each request, so an error of its request reaches the stock of another leg by the ratio of the two requests:
        # (stock, the request there, the request here).
        self.touched = {i: {} for i in self.settings}
        for made in self.sets:
            whole = {j: js for kind, js in zip(made.kinds, made.groups) if kind == LEGS for j in js}
            groups = [(i, (j,)) for slots in (made.requests, made.capacities) for j, i in enumerate(slots)]
            groups += [(i, js) for _, i, js in (*made.limits, *made.wants)]
            groups += [(i, range(len(made.source))) for i in made.more()]
            for i, js in groups:
                rows = self.touched.get(i)
                for j in js if rows is not None else ():
                    rows[made.source[j], None, None] = rows[made.sink[j], None, None] = None
                    for k in whole.get(j, ()):
                        if k != j:
                            ratio = made.requests[k], made.requests[j]
                            rows[made.source[k], *ratio] = rows[made.sink[k], *ratio] = None
        for i, rows in self.touched.items():
            self.touched[i] = {row: None for row in rows if row[0] >= 0}
        self.bending = [
            made for made in self.sets if not made.decides and any(moving[i] for i in made.settings())
        ]
        self.signed = [(i, cells.band(i)) for i in asked if i not in routed]
        self.moves = bool(self.items) or bool(self.settings) or bool(self.ladders)
        self.bands = np.array([cells.least(i) for i in self.outputs])
        self.legs = [c.leg for flow in self.flows for c in flow.connections if c.leg is not None]
        self.legged_at = None  # the epoch in which the legs have their values
        # The largest size since the component began, of each rate and of each setting that moves.
        self.tops, self.crests = np.zeros(len(self.outputs)), np.zeros(len(self.settings))
        self.watches = {}  # the conditions that read its levels or rates
        now = cells.now
        # Of the step; of its polynomials; of the step of the solver; of the record.
        self.start = self.end = self.full = self.reach = self.kept = now
        self.solver, self.line, self.sol = None, None, None
        self.y0, self.begun = [0.0 if k in self.pools else V[i] for k, i in enumerate(self.stocks)], now
        self.logged = [(i, self.number) if k in self.pools else i for k, i in enumerate(self.stocks)]
        self.pending, self.decided, self.version = True, False, 0
        self.landed, self.turned, self.edges = (), (), {}
        # What a new solver takes over from the last one, also from those of the components that this one replaces:
        # the method, the steps since the last look at the stiffness, and the length of a step where the error limits it.
        before = {cells.home.get(i): None for k, i in enumerate(self.stocks) if k not in self.pools}
        before.pop(None, None)
        self.stiff = any(c.stiff for c in before)
        self.tried = max((c.tried for c in before), default=0)
        self.held = max((c.held for c in before), default=0)
        self.stride = min((c.stride for c in before), default=INF)
        self.ended, self.short, self.unproved, self.asleep, self.refusal = None, 0, None, False, None
        self.levels = self.values = None  # the polynomials of the present step
        self.margins = self.moved = None  # its margins, and the net and gross rates at its last read
        self.pace = 0.0  # the length of the last step of its solver
        self.guards, self.born = [], now
        self.proof = None  # that of the settings in the present mode (`unseen`)
        give_tiers(self)

    def slots(self):
        """Every slot that it reads, integrates or finds."""
        return dict.fromkeys((*self.reads, *self.own, *(item.slot for item in self.items), *self.outputs))

    @property
    def own(self):
        """The stocks of which it has the whole level."""
        return [i for k, i in enumerate(self.stocks) if k not in self.pools]

    @property
    def components(self):
        """What integrates a stock, a pool or a component, as components."""
        return (self,)

    def allow(self, k, side, bound):
        """The part of a pool can go to another bound from now on, also in the steps after the present one."""
        (self.low if side == 0 else self.high)[k] = bound
        if self.guards:
            self.guards.move(('bound', (k, 1 - 2 * side)), bound)

    # ---- the rates at a state

    def evaluate(self, t, y, instant=False):
        """Every definition and rate at a state, in V; the rate of each connection, or None where a setting has no
        value. `instant`: by the rule at this state, where a level past its bound reads as the bound; else by
        what the step holds, which goes on past the bounds (but for a rounding): a solver that reads there sees
        no bend."""
        V, x, run = self.cells.V, [], self.cells.run
        run.count['evaluations'] += 1
        if run.count['evaluations'] > run.configuration.numerics.max_evaluations:
            raise NotCovered('a run past its budget of evaluations')
        V[0], self.refusal = t, None
        for i, v, low, high, (a, b) in zip(self.stocks, y, self.low, self.high, self.near_bounds):
            V[i] = v
            if v < low and (instant or v >= low - (a - low)):
                V[i] = low
            elif v > high and (instant or v <= high + (high - b)):
                V[i] = high
        if self.rests or any(block.shares is not None for ladder in self.ladders for block in ladder.blocks):
            if self.ready is None:
                self.ready = Rests(self)
            return self.ready.solve(instant)
        for items, part in self.blocks:
            self.evaluate_items(items, self.S, instant)
            found = self.shared(part, self.H, instant)
            if found is None:
                x = None
            elif x is not None:
                x += found
        self.evaluate_items(self.rankers, self.S, instant)
        return x

    def evaluate_items(self, items, S, instant=False):
        """Write the values of definitions on the sides S. `instant`: a definition has a value only where each number
        that it compares has one, also the one that its side does not take, as the operand `1 L / x` of a `min`
        where x is zero."""
        V = self.cells.V
        for item in items:
            try:
                v = item.held.value(V, item.b, S, item.c)
                if instant and any(gap != gap for gap in item.held.gaps(V, item.b, S, item.c)):
                    v = MISSING
                V[item.slot] = MISSING if v.__class__ is float and v - v != 0 else v
            except FAULTS:
                V[item.slot] = MISSING

    def evaluate_item(self, item, S, instant=False):
        self.evaluate_items((item,), S, instant)

    def shared(self, part, H, instant, number=0):
        """The rate of each connection of a set at a corner, or None; the values of its flows are in V."""
        V, found = self.cells.V, None
        part.turn(number)
        try:
            found = part.rates(V, H, instant)
        except Unproved as error:
            self.unproved = error.what
        except SimulationError as error:
            if not instant:
                raise
            self.refusal = error  # it counts where the sides are right (`settle`)
        except NoValue:  # a setting has none
            pass
        if found is None:
            for i in part.outputs:
                V[i] = MISSING
        return found

    def net(self, x):
        """The net and the gross rate of each stock."""
        d, gross = [0.0] * len(self.stocks), [0.0] * len(self.stocks)
        for a, b, v in zip(self.source, self.sink, x):
            if a >= 0:
                d[a] -= v
                gross[a] += v
            if b >= 0:
                d[b] += v
                gross[b] += v
        return d, gross

    def net_of(self, push):
        """The net rate of each stock that these rates of connections ({its place: its rate}) move."""
        found = {}
        for j, v in push.items():
            a, b = self.source[j], self.sink[j]
            if a >= 0:
                found[a] = found.get(a, 0.0) - v
            if b >= 0:
                found[b] = found.get(b, 0.0) + v
        return found

    def field(self, t, y):
        """The rates of the stocks for the solver; NaN where one has no value, which shortens the step."""
        if self.asleep:  # a solver is made from its saved state (`state.py`)
            return np.zeros(len(y))
        x = self.evaluate(t, y.tolist())
        if x is None:
            return np.full(len(y), math.nan)
        d = self.net(x)[0]
        return np.array([0.0 if h else v for h, v in zip(self.still, d)] or [0.0])

    def fixed(self):
        """The choices on whose surfaces the component rests: (slot, number of the gap, number of the corner)."""
        return {
            (item.slot, j, number)
            for rest in self.rests
            for item, k, _, _, _ in rest.choices
            for j in range(item.held.count)
            for number in range(len(self.corners))
            if item.held.rests(j, k) or (self.ready is not None and (item.slot, j, number) in self.ready.same)
        }

    def views(self):
        """The corners whose choices count: (its number, its sides, its held bounds, the items that differ there)."""
        if not self.rests or self.ready is None or len(self.corners) == 1:
            return [(0, self.S, self.H, self.items)]
        varied = [item for item in self.items if item.slot in self.ready.varied]
        return [(n, S, H, varied if n else self.items) for n, (S, H) in enumerate(self.corners)]

    def show(self, number):
        """Write the values of the definitions at a corner in V."""
        if self.rests and self.ready is not None:
            self.ready.show(number)

    def gaps(self):
        """(the gap, the held side, the width of the band, whether a tie counts as past, the item, its number, its
        corner) of each choice, after `evaluate`. The choices of the rests are not there."""
        fixed = self.fixed() if self.rests else ()
        for number, S, _, items in self.views():
            self.show(number)
            for gap in self.gaps_of([item for item in items if item.held.count], S):
                if (gap[4].slot, gap[5], number) not in fixed:
                    yield *gap, number
        self.show(0)

    def gaps_of(self, items, S):
        V = self.cells.V
        for item in items:
            held, sides = item.held, item.held.side_of(S, item.c)
            try:
                gaps = held.gaps(V, item.b, S, item.c)
            except FAULTS:
                gaps = [None] * held.count
            for j, (gap, side) in enumerate(zip(gaps, sides)):
                yield None if gap is None or gap != gap else gap, side, held.widths[j], held.tied, item, j

    # ---- what the run reads of it

    def at(self, t):
        """The levels at a time of the present step."""
        if self.sol is None or self.end <= self.start:
            return list(self.y0) if self.sol is None else self.sol(t).tolist()[: len(self.stocks)]
        if self.line is not None:
            found = self.sol(t).tolist()
            if t >= self.end:
                for k in self.landed:
                    found[k] = self.line.edge[k]
            return found
        return self.sol(t).tolist()[: len(self.stocks)]

    def part(self, i, a, b):
        """The coefficients of one of its levels or rates over the times from a to b of the present step."""
        k = self.place.get(i)
        if self.line is not None:
            if k is None:
                return [self.line.rates[i]] * (jets.DEGREE + 1)
            return (self.line.level(k, a) + jets.RAMP * (self.line.d[k] * (b - a))).tolist()
        column = self.values[:, self.output_place[i]] if k is None else self.levels[:, k]
        length = self.full - self.start
        u, v = (a - self.start) / length, (b - self.start) / length
        if u <= 0 and v >= 1:
            return column.tolist()
        return jets.restricted(column[:, None], max(u, 0.0), min(v, 1.0))[:, 0].tolist()

    def level(self, rates=True):
        """Write the levels, and the rates where asked, at the present time of the run, once for each moment."""
        cells = self.cells
        V, stamp, epoch = cells.V, cells.stamp, cells.epoch
        own = self.own if self.pools else self.stocks
        if own and stamp[own[0]] != epoch:
            for k, (i, v) in enumerate(zip(self.stocks, self.at(cells.now))):
                if k not in self.pools:
                    V[i] = v
                    stamp[i] = epoch
        if rates and stamp[self.outputs[0]] != epoch:
            if self.decided:
                y = [V[i] for i in self.stocks]
                self.evaluate(cells.now, self.at(cells.now))
                for i, v in zip(self.stocks, y):
                    V[i] = v
            for i in self.outputs:
                stamp[i] = epoch

    def bring(self):
        """What the component reads is about to change: write its levels and rates by the mode that ends. The rates of
        the legs of a flow are formulas over their requests, so they get their values here too, once for each time that
        their flows change (`Cells.mark`)."""
        self.level()
        if self.legs and self.legged_at != self.cells.epoch:
            self.legged_at = self.cells.epoch
            for i in self.legs:
                self.cells.pull(i)

    def joins(self, t):
        """Whether the contact at the end of the present step is one of the moment at t (change 27): it is within the
        tolerance of a contact from there, and each stock is then as near to its level at the contact as a comparison
        can tell."""
        if not self.pending or abs(self.end - t) > self.numerics.crossing:
            return False
        if self.sol is None or self.end == t:
            return True
        F = self.cells.tools.factor
        there, here = self.sol(self.end).tolist(), self.sol(t).tolist()
        return all(abs(a - b) <= F * max(s, abs(a)) for a, b, s in zip(there, here, self.scale))

    def restart(self):
        """Decide again at the present time: a moment changed what the component reads, or a contact is now."""
        cells, t = self.cells, self.cells.now
        V = cells.V
        self.level()
        y = [V[i] for i in self.stocks]
        there = self.at(t)
        for k in self.pools:
            y[k] = there[k]
        going = self.decided and self.end > self.born and y == there
        if self.end > t + self.numerics.crossing:
            self.landed = self.turned = self.met = ()  # the step ends at a contact that it does not reach
            self.edges = {}
        self.edges = {k: v for k, v in self.edges.items() if y[k] == there[k]}  # a moment wrote the others
        if self.keys:
            give_tiers(self)
        if self.ready is not None:  # a value that a surface reads can be another one
            self.ready.slopes = None
        self.version += 1
        self.begin(t, y, going)
        for i, v in zip(self.stocks, self.y0):
            V[i] = v
        self.evaluate(t, self.y0)
        for k in self.pools:  # the slot of a pool holds the whole level, when something reads it
            cells.stamp[self.stocks[k]] = -1

    def close(self):
        """The component ends at the present time: others integrate its flows from there on, or none does."""
        cells = self.cells
        self.level()
        self.record(cells.now)
        for i in self.own:
            cells.run.log.write(i, cells.now, cells.V[i])
        for k, pool in self.pools.items():
            pool.leave(self)
            cells.run.log.put(self.logged[k], (cells.now, 0.0))
            cells.run.log.put(pool.slot, (cells.now, pool.rest))
        self.version = -1

    def record(self, t):
        """Keep the present step up to t. Where the field ended a step has no length, and what held before goes on."""
        if t > self.kept and (self.line is not None or self.levels is not None):
            self.cells.run.log.step(self, self.kept, t)
            self.kept = t
