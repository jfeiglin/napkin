"""The flows of a run, the endpoints that they meet, and the components that integrate them.

`Network.relink` finds again what moves between moments, and makes again the components that a change of structure
reaches: a flow that joins or leaves, a definition, an allocation. All the other components stay as they are, so the
work of an event does not grow with the independent parts of the model.
"""

from __future__ import annotations

from napkin.core.union_find import UnionFind
from napkin.engine.timeline.network import _cycles as cycles

from . import Mutual, NotCovered
from .allocate import LEGS
from .cells import Linked
from .component import Component
from .decide import SOLVER, allocated
from .flows import Connection, Flow
from .pools import FLOWS, Pool

SIDE = {'outflow': 0, 'inflow': 1}


class FlowRule(Linked):
    """A flow of the plan as each frame of a kind makes it: its name, its kind and its connections, by places."""

    def __init__(self, cells, flow, kind):
        cells.enter(self)
        self.cells, self.flow, self.kind = cells, flow, kind
        self.primary = cells.place(flow.primary, kind)
        self.ends = []
        for c in flow.connections:
            places = [
                None if n is None else cells.place(n, kind) for n in (c.source, c.sink, c.request, c.capacity)
            ]
            # The rate of a leg is a part of its request: a formula, which reads the request.
            leg = cells.place(f'{c.name}.actual_rate', kind) if flow.kind == LEGS else None
            self.ends.append((c, places, leg))

    def make(self, b, name):
        """The flow in the frame b, with the name `name`; its connections get their numbers when it joins."""

        def at(place):
            return None if place is None else b + place[1] if place[0] else place[1]

        flow = Flow()
        flow.name, flow.kind, flow.primary = name, self.flow.kind, at(self.primary)
        flow.connections, flow.component, flow.outputs = [], None, (flow.primary,)
        for c, places, leg in self.ends:
            one = Connection()
            one.leg = at(leg)
            one.name, one.point = name + c.name[len(self.flow.name) :], ('flow', c.name)
            one.kind, one.base, one.flow, one.folds = self.kind, b, flow, []
            one.source, one.sink, one.request, one.capacity = map(at, places)
            one.backward, one.number = c.role == 'backward', None
            flow.connections.append(one)
        return flow


class Network:
    """The flows of a run (see the module). `ends` gives the slots of the request and the capacity of each endpoint
    that has a setting, by its side (0 the outflow) and the slot of its stock; `ranks` the allocation of each
    endpoint that ranks."""

    def __init__(self, cells, settings):
        self.cells, self.settings = cells, settings
        self.ends, self.ranks, self.met = {}, {}, set()
        self.components, self.made = {}, 0  # {component: None}, how many were made
        self.pools, self.whole = (
            {},
            set(),
        )  # {stock: `pools.Pool`}, the stocks whose bound was too near for one
        self.new, self.left, self.count = [], [], 0

    # ---- flows and endpoints

    def join(self, flow):
        """A flow starts: it meets the stocks at its ends. A declared solver joins as a flow that meets none."""
        cells = self.cells
        self.new.append(flow)
        cells.rates.update(flow.outputs)
        cells.touched.update(dict.fromkeys(flow.outputs))
        flow.number = self.count
        if not flow.connections:
            self.count += 1
        for c in flow.connections:
            c.number, self.count = self.count, self.count + 1
            if c.leg is not None:
                cells.legs[c.leg] = flow.primary
            for side, e in ((0, c.source), (1, c.sink)):
                if e is not None:
                    self.met.add(e)
                    cells.meet.setdefault((side, e), {})[c.number] = c
                    cells.touched[e] = None
                    for fold in list(cells.folds.get(('flows', side, e), ())):
                        fold.enter(c)

    def leave(self, flow):
        """A flow ends."""
        cells = self.cells
        self.left.append(flow)
        cells.touched[flow.primary] = None
        for c in flow.connections:
            for side, e in ((0, c.source), (1, c.sink)):
                if e is not None:
                    del cells.meet[side, e][c.number]
                    cells.touched[e] = None
            for fold, number in c.folds:
                fold.leave(number)
            c.folds = []
            cells.legs.pop(c.leg, None)

    def rank(self, side, e, items):
        """The endpoint has another allocation from now on (`ranking` gives its items)."""
        for component in list(self.cells.users.get(e, ())):
            component.bring()
        self.ranks[side, e] = items
        self.cells.touched[e] = None

    def ranking(self, items, kind, b, owner):
        """The items of an allocation in a frame: ('one', the name of a connection), or ('keyed', pairs of a key and
        a name), where a key is a slot or a tuple of one number."""

        def named(n):
            return owner + n[len(kind.id) :] if kind is not None and n.startswith(kind.id + '.') else n

        found = []
        for how, what in items:
            if how == 'one':
                found.append(('one', named(what)))
            elif how == 'kept':
                raise NotCovered('a priority of the members that a where keeps')
            else:
                found.append(
                    (
                        'keyed',
                        [
                            (self.cells.slot_of(k, kind, b) if isinstance(k, str) else (float(k),), named(n))
                            for k, n in what
                        ],
                    )
                )
        return found

    def ranked(self, flows, place):
        """{the end, by the place of its stock: its items}, of each end of the flows that ranks. An item is ('one', the
        place of a connection or None), or ('keyed', pairs of a key and the place of a connection): a key is a slot
        or a tuple of a number."""
        meet, found = {}, {}
        for j, c in enumerate(c for flow in flows for c in flow.connections):
            for side, e in ((0, c.source), (1, c.sink)):
                if (side, e) in self.ranks:
                    meet.setdefault((side, e), {})[c.name] = j
        for (side, e), here in meet.items():
            found[side, place[e]] = [
                (how, here.get(what) if how == 'one' else [(k, here[n]) for k, n in what if n in here])
                for how, what in self.ranks[side, e]
            ]
        return found

    def keys(self, flows):
        """The slots of the keys that rank these flows."""
        ends = {
            (side, e) for flow in flows for c in flow.connections for side, e in ((0, c.source), (1, c.sink))
        }
        return [
            k
            for end in sorted((end for end in ends if end in self.ranks), key=lambda end: (end[0], end[1]))
            for how, what in self.ranks[end]
            if how == 'keyed'
            for k, _ in what
            if isinstance(k, int)
        ]

    def by_key(self, rows):
        """The tiers of the pairs (key, connection) of an item whose keys hold: one for each distinct key, the lower
        keys first."""
        V, side_of, tiers, last = self.cells.V, self.cells.tools.side, [], None
        for k, _ in rows:
            if isinstance(k, int):
                self.cells.pull(k)
        rows = [(float(V[k]) if isinstance(k, int) else k[0], j) for k, j in rows]
        for k, j in sorted(rows, key=lambda row: row[0]):
            if last is None or side_of(k, last, 0.0) > 0:
                tiers.append([])
                last = k
            tiers[-1].append(j)
        return tiers

    # ---- the components

    def allocated(self, flows, place, names):
        """The allocations of a connected set of flows (`decide.allocated`)."""
        return allocated(self.cells, flows, place, self, names)

    def relink(self):
        """Find again what moves, and make the components that the changes since the last call reach. The new
        components."""
        cells = self.cells
        moving, users = cells.moving, cells.users
        touched, cells.touched = cells.touched, {}
        new, self.new, left, self.left = self.new, [], self.left, []
        gone, region = {id(flow) for flow in left}, {}

        def reach(i):
            region.update(users.get(i, ()))
            if i in self.pools and not self.can_part(i):
                region.update(self.pools[i].parts)

        for flow in left:
            if flow.component is not None:
                region[flow.component] = None
        for i in touched:
            reach(i)
        for component in region:
            component.bring()
        for flow in left:
            cells.home.pop(flow.primary, None)
            cells.write(flow.primary, 0.0)
        outputs = {i for flow in new if id(flow) not in gone for i in flow.outputs}
        waiting = list(touched)
        while waiting:
            i = waiting.pop()
            found = cells.cell.get(i)
            if found is not None:
                moves = cells.moved(i)
            elif i in cells.rates:
                moves = i in outputs or i in cells.home
            else:
                moves = i == 0 or bool(cells.meet.get((0, i)) or cells.meet.get((1, i)))
            if moves != moving[i]:
                cells.moves(i, moves)
                reach(i)
                waiting += cells.readers.get(i, ())
                if not moves:
                    if found is not None:
                        cells.mark(i)
                    else:
                        cells.home.pop(i, None)
        flows = {flow: None for flow in new if id(flow) not in gone}

        def drop(component):
            component.close()
            del self.components[component]
            for i in component.slots():
                users[i].pop(component, None)
            for pool in component.pools.values():
                if not pool.parts:
                    pool.level()
                    del self.pools[pool.slot]
                    cells.home.pop(pool.slot, None)
            for flow in component.flows:
                if id(flow) not in gone:
                    flows[flow] = None

        for component in region:
            drop(component)
        while flows:
            sets, before, outside, parted = self.sets(list(flows))
            if not outside:
                for e, count in parted.items():
                    if e not in self.pools:
                        self.pools[e] = cells.home[e] = Pool(cells, e, count)
                return self.make(sets, before)
            for component in outside:
                drop(component)
        return []

    def sets(self, flows):
        """(the connected sets of some flows: lists that settle together, as {number: flows}; the sets whose rates each
        reads, and the group of each; the other components that they read; {a stock of a pool: its parts})."""
        cells = self.cells
        flows.sort(key=lambda flow: flow.number)
        joined, meet = UnionFind(), {}
        for flow in flows:
            joined.join(flow.primary, flow.primary)
            for c in flow.connections:
                for e in (c.source, c.sink):
                    if e is not None:
                        meet.setdefault(e, {})[flow] = None
            if flow.kind == SOLVER:  # the flows that it names are of its set
                for i in (*flow.outputs, *flow.statement.flows):
                    joined.join(flow.primary, i)
        apart = self.apart(flows, meet)
        for e, some in meet.items():
            if e not in apart:
                for flow in some:
                    joined.join(flow.primary, e)
        parted = self.parted(joined, meet, apart)
        sets, at, outside = {}, {}, {}
        for e in meet:
            if e in self.pools and e not in parted:
                outside.update(self.pools[e].parts)
        for flow in flows:
            root = joined.find(flow.primary)
            sets.setdefault(root, []).append(flow)
        order = {root: n for n, root in enumerate(sets)}
        for i in joined:
            at[i] = order[joined.find(i)]
        together, reads = UnionFind(len(sets)), [{} for _ in sets]
        for n, mine in enumerate(sets.values()):
            waiting, seen = [], set()
            for flow in mine:
                for c in flow.connections:
                    waiting += [c.request, c.capacity]
                    waiting += [*self.ends.get((0, c.source), ()), *self.ends.get((1, c.sink), ())]
                if flow.kind == SOLVER:
                    waiting += flow.statement.scan()
            while waiting:
                i = waiting.pop()
                if i is None or i in seen or not cells.moving[i]:
                    continue
                seen.add(i)
                if i in cells.cell:
                    waiting += cells.cell[i][2]
                elif i == 0:
                    continue
                elif i not in at:
                    outside.update(dict.fromkeys(cells.home[i].components))
                elif at[i] != n:
                    together.join(at[i], n)
                    if i in cells.rates:
                        reads[n][at[i]] = None
            waiting, seen = (
                self.keys(mine),
                set(),
            )  # the same steps give a key that moves its place in the order
            while waiting:
                i = waiting.pop()
                if i in seen or not cells.moving[i]:
                    continue
                seen.add(i)
                if i in cells.cell:
                    waiting += cells.cell[i][2]
                elif i and i not in at:
                    outside.update(dict.fromkeys(cells.home[i].components))
                elif i and at[i] != n:
                    together.join(at[i], n)
        return list(sets.values()), (reads, together), outside, parted

    # ---- the pools (`pools.py`)

    def can_part(self, e):
        """Whether a stock has no setting of its own that couples its flows, and is not too near to a bound."""
        if e in self.whole or (0, e) in self.ranks or (1, e) in self.ranks:
            return False
        for request, capacity in (self.ends[end] for end in ((0, e), (1, e)) if end in self.ends):
            if capacity is not None or request in self.cells.cell or self.cells.V[request] != 0:
                return False
        return True

    def apart(self, flows, meet):
        """The stocks that can be pools: with many flows, and with a level that no setting of a flow reads."""
        cells, found = self.cells, set()
        for e, some in meet.items():
            if (e in self.pools or len(some) >= FLOWS) and self.can_part(e):
                low, high = cells.bounds[e]
                near = 1e6 * cells.tools.factor * max(cells.scales[e], abs(cells.V[e]))
                if e in self.pools or low + near < cells.V[e] < high - near:
                    found.add(e)
        if not found:
            return found
        waiting, seen = self.keys(flows), set()
        for flow in flows:
            for c in flow.connections:
                waiting += [c.request, c.capacity]
                waiting += [*self.ends.get((0, c.source), ()), *self.ends.get((1, c.sink), ())]
            if flow.kind == SOLVER:
                waiting += flow.statement.scan()
                named = {*flow.outputs, *flow.statement.flows}
                found.difference_update(
                    e for e, some in meet.items() if any(f.primary in named for f in some)
                )
        while waiting:
            i = waiting.pop()
            if i is not None and i not in seen and cells.moving[i]:
                seen.add(i)
                found.discard(i)
                if i in cells.cell:
                    waiting += cells.cell[i][2]
        return found

    def parted(self, joined, meet, apart):
        """{a stock that is a pool: how many parts it has}: where many groups of flows with rates that move meet only
        there. The others join their flows."""
        moving, found = self.cells.moving, {}
        moves = {
            joined.find(flow.primary)
            for some in meet.values()
            for flow in some
            if any(i is not None and moving[i] for c in flow.connections for i in (c.request, c.capacity))
        }
        for e in sorted(apart, key=lambda e: -len(meet[e])):
            groups = {joined.find(flow.primary) for flow in meet[e]}
            if e in self.pools or len(groups & moves) >= FLOWS:
                found[e] = len(groups)
                continue
            for flow in meet[e]:
                joined.join(flow.primary, e)
            if groups & moves:
                moves.add(joined.find(e))
        return found

    def written(self, slots):
        """A moment wrote these slots: a pool among them has another level, or one gets a setting of its own."""
        for e, pool in self.pools.items():
            if e in slots and not pool.write():
                self.whole.add(e)
            if not self.can_part(e):
                self.cells.touched[e] = None

    def spent(self, component):
        """Whether the present step of a component ends where its part of a pool has no more allowance: then a moment
        there joins what meets at the stock."""
        found = False
        for k in component.landed:
            pool = component.pools.get(k)
            if pool is None or component.end >= self.settings.horizon:
                continue
            side = 0 if component.at(component.end)[k] < 0 else 1
            if not pool.more(component, side, component.end):
                self.whole.add(pool.slot)
                self.cells.touched[pool.slot] = None
                found = True
        return found

    def make(self, sets, read):
        """The components of some sets: those that read each other are one, each set after those whose rates it
        reads."""
        cells, (reads, together) = self.cells, read
        after = [[] for _ in sets]
        for n, others in enumerate(reads):
            for k in others:
                after[k].append((n, 0))
        groups = {}
        for block in cycles(len(sets), after):
            if len(block) > 1:
                raise Mutual
            groups.setdefault(together.find(block[0]), []).append(sets[block[0]])
        made = []
        for mine in sorted(groups.values(), key=lambda group: min(f[0].number for f in group)):
            component = Component(cells, mine, self, self.settings, self.made)
            self.made += 1
            self.components[component] = None
            made.append(component)
            for i in component.slots():
                cells.users.setdefault(i, {})[component] = None
            for i in (*component.own, *component.outputs):
                cells.home[i] = component
                cells.stamp[i] = cells.epoch
            for flow in component.flows:
                flow.component = component
        return made
