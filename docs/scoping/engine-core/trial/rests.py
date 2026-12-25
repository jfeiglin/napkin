"""The rest of a component on surfaces: what it is on them, and the shares that keep it there.

A **surface** is where the rates of a component jump: the switch of a condition, the bound of a stock, or the place
where the keys of two ranks are equal. Where each side of a surface moves the state onto it, the state stays on it.
The rates are then between those of the sides, by unknown **shares**. The shares are the solution of one system: no
surface moves (`Rests.solve`).

- `Rest`: a switch or a bound, with two sides. Its share is the weight of its lower side (change 38). A **corner** is
  one choice of a side for each rest. The rates of a sharing are the average of its rates at the corners, each with
  the product of the weights of its sides. Only the rests that a sharing reads count for it, and what reads a rate
  of another set reads its average.
- `Block`: members of a `priority(...)` whose keys are equal (change 52). Each member gets its share of what an end has
  for them (`allocate.Rank`). So a block of n members has n shares, whose sum is one, and n - 1 keys that stay equal to
  the first.

A rest ends where a share leaves its range: 0 to 1 for a rest, and for a member what it can carry.
"""

from __future__ import annotations

import math

import numpy as np

from napkin.core.union_find import UnionFind
from napkin.engine.failures import SimulationError

from . import NotCovered
from .allocate import LEGS, ROUTE
from .guards import Program, Quantity

TURNS = 14  # of the solution of the shares
CLOSED = 1e-13  # the part of the gross motion of a surface that is the rounding of its motion
SINGULAR = 1e6  # the condition number past which shares are not determined (docs/language/numerics.md)
COLORS = 8  # the most rests that one sharing can read: it has two corners for each


class Rest:
    """A surface with two sides. `what` is 'side' or 'bound'.

    A side: `choices` holds (item, number of the gap, place in S, the value there on the lower side, on the upper
    side) of each choice that turns on this surface. A bound: `stock` is held by the sides `held` on the lower side
    of the rest, and free on the upper. `color` is the bit of its side in the number of a corner (set: upper)."""

    __slots__ = ('choices', 'color', 'held', 'stock', 'what')

    def __init__(self, what, choices=(), stock=None, held=0):
        self.what, self.choices, self.stock, self.held, self.color = what, list(choices), stock, held, 0

    @property
    def key(self):
        if self.what == 'bound':
            return ('bound', self.stock)
        return ('side', tuple(sorted((item.slot, place) for item, _, place, _, _ in self.choices)))


class Block:
    """Members with one rank: `members` are their entries (a slot of a key, or a tuple of a number). `shares` is None
    where they share in proportion, else the share of each while they rest. `ranks`: (number of a set of flows, the
    `allocate.Rank` there)."""

    __slots__ = ('members', 'ranks', 'shares')

    def __init__(self, members, shares=None):
        self.members, self.shares, self.ranks = list(members), shares, []


class Ladder:
    """The order of keys of which some move, for each endpoint that ranks by them. `blocks` are the ranks, the first
    first. `instant`: a key reads a rate that the order sets, so that the shares hold its value and not its motion."""

    __slots__ = ('blocks', 'entries', 'instant')

    def __init__(self, entries):
        self.entries, self.blocks, self.instant = list(entries), [], False


class Mix:
    """The corners of one set of flows. `chain`: the items to evaluate at each. `classes`: (the flows, the rests that
    they read together, for each corner that counts its number and the side of each of these rests)."""

    __slots__ = ('chain', 'classes', 'corners')


class Slope:
    """How a quantity moves: its weight for the time, for each stock (by its place) and for each rate (by its
    slot). The weights of a curved quantity are those at the present state."""

    __slots__ = ('leaves', 'program', 'quantity', 'weights')

    def __init__(self, quantity):
        if quantity is None:
            raise NotCovered('a rest on a surface without a gap')
        self.quantity, self.program, self.weights = quantity, None, None
        if quantity.nodes:
            self.program = Program([quantity])
            self.leaves = list(dict.fromkeys(i for q in self.program.inputs if q for i in q.weights))
        else:
            self.weights = {i: w for i, w in quantity.weights.items() if w}

    def at(self, V):
        """The weights at the state in V."""
        if self.weights is not None:
            return self.weights
        found = {}
        for leaf in self.leaves:
            jet = self.jet(V, leaf)
            if jet is None:
                raise SimulationError('a switch on which the state rests has no value', kind='evaluation')
            low, high = jet[2], jet[3]
            if not high - low <= 1e-9 * max(abs(low), abs(high)):
                raise NotCovered('a rest on a surface with a bend')
            if low or high:
                found[leaf] = 0.5 * (low + high)
        return found

    def jet(self, V, leaf=None):
        """The jet of the quantity at one state, where only `leaf` moves, at one unit in an hour."""
        ranges = []
        for q in self.program.inputs:
            v, s = math.nan, 0.0
            if q is not None:
                v = q.rest + sum(w * V[i] for i, w in q.weights.items())
                s = q.weights.get(leaf, 0.0)
            ranges.append((v, v, s, s, 0.0, 0.0))
        return self.program(ranges)[0]

    def value(self, V):
        """The quantity at the state in V."""
        if self.weights is not None:
            return self.quantity.rest + math.fsum(w * V[i] for i, w in self.weights.items())
        jet = self.jet(V)
        return math.nan if jet is None else 0.5 * (jet[0] + jet[1])


def key_of(c, entry, found):
    """The quantity of an entry of a ladder."""
    if isinstance(entry, tuple):
        return Quantity({}, entry[0])
    return found[entry] if c.cells.moving[entry] else Quantity({}, float(c.cells.V[entry]))


def push(c, part, first, j, amount, pushes, values):
    """Add to `pushes` the change of each rate, and to `values` that of the flow, where the connection j of a set (its
    first one has the place `first`) gets `amount` more."""
    k, V = part.sharing.owner[j], c.cells.V
    i = part.outputs[k]
    if part.kinds[k] == LEGS:
        asked = V[part.requests[j]]
        if asked > 0:
            for other in part.groups[k]:
                more = amount * V[part.requests[other]] / asked
                pushes[first + other] = pushes.get(first + other, 0.0) + more
            values[i] = values.get(i, 0.0) + amount / asked
        return
    pushes[first + j] = pushes.get(first + j, 0.0) + amount
    sign = -1.0 if part.kinds[k] == ROUTE and part.backward[j] else 1.0
    values[i] = values.get(i, 0.0) + sign * amount


def alike(row, other, level, size):
    """Whether two gaps are those of one comparison: their rows (weights) are the same up to the sign, and so are their
    operands on the surface (`level` and `size`)."""
    top = max(row, key=lambda i: abs(row[i]), default=None)
    if top is None or top not in other or abs(level - size) > 1e-9 * abs(size):
        return False
    k = 1 if row[top] * other[top] > 0 else -1
    return all(abs(row.get(i, 0.0) - k * other.get(i, 0.0)) <= 1e-9 * abs(row[top]) for i in {**row, **other})


def together(rows, levels):
    """The groups of gaps that are one switch: [(their numbers, the sign of each)]. Other comparisons of one surface
    are switches of their own, and their shares are not determined (change 38)."""
    found = []
    for n, row in enumerate(rows):
        if row is None:
            raise NotCovered('a rest on a surface without a gap')
        for group in found:
            first = group[0][0]
            if alike(row, rows[first], levels[n], levels[first]):
                top = max(row, key=lambda i: abs(row[i]))
                group.append((n, 1 if row[top] * rows[first][top] > 0 else -1))
                break
        else:
            found.append([(n, 1)])
    return found


class Rests:
    """The rests of one component: the shares, the corners and the equations. The component holds what a stop
    saves (`rests`, `ladders`, `corners`, `shares`, `coupled`); all here follows from it."""

    def __init__(self, component):
        self.c = c = component
        self.unknowns = [('rest', rest) for rest in c.rests]
        for ladder in c.ladders:
            for block in ladder.blocks:
                if block.shares is not None:
                    self.unknowns += [('member', ladder, block, m) for m in block.members]
        self.varied, self.mixes, self.seen = {}, {}, [{} for _ in c.corners]
        self.moves = {item.slot: item.moves for item in c.items}
        self.slopes = None
        self.arranged()
        if len(c.shares) != len(self.unknowns):
            c.shares = [0.5 if u[0] == 'rest' else u[2].shares[u[3]] for u in self.unknowns]
        blended = {i for made in self.mixes for i in made.outputs}
        self.linked = (
            any(u[0] == 'member' for u in self.unknowns)
            or any(blended.intersection(item.moves) for item in c.items if item.slot not in c.ranking)
            or any(blended.intersection(made.more()) for made in c.deciders)
        )
        self.cached, self.pushes, self.found = {}, [], None

    # ---- the corners

    def reads_of(self):
        """{the slot of an item: the rests that its value reads}."""
        found, own = {}, {}
        for n, rest in enumerate(self.c.rests):
            for item, *_ in rest.choices:
                own.setdefault(item.slot, set()).add(n)
        for item in self.c.items:
            reads = set(own.get(item.slot, ()))
            for i in item.moves:
                reads |= found.get(i, set())
            if reads:
                found[item.slot] = reads
        return found

    def arranged(self):
        """The corners of each set, and the color of each rest: two rests that one sharing reads have two colors, so
        the rates at a corner are those of every sharing at once. An end whose limit no corner reaches does not
        join the flows that meet it. The component notes the ends that do (`coupled`)."""
        c = self.c
        self.varied = self.reads_of()
        if not c.rests:
            return
        if any(i in self.varied for i in c.ranking):
            raise NotCovered('a key that a rest on a switch moves')
        bounds = {rest.stock: n for n, rest in enumerate(c.rests) if rest.what == 'bound'}
        sharings, everything = [], len(c.rests) <= 3  # three rests have few corners, whatever they join
        for made in c.sets:
            if made.decides and (
                any(i in self.varied for i in (*made.settings(), *made.more()))
                or any(s in bounds for s in made.stocks)
            ):
                raise NotCovered('a rest that a declared solver reads')
            joined, reads = UnionFind(), [set() for _ in made.flows]
            for k, js in enumerate(made.groups):
                joined.join(k, k)
                for j in js:
                    for i in (made.requests[j], made.capacities[j]):
                        reads[k] |= self.varied.get(i, set())
            owner = made.sharing.owner
            for (side, s), i, js in (*made.limits, *made.wants):
                if everything or (side, s) in c.coupled:
                    for j in js:
                        joined.join(owner[js[0]], owner[j])
                    reads[owner[js[0]]] |= self.varied.get(i, set())
            for s in made.stocks:
                if c.H[s]:
                    js = [j for side in (0, 1) for j in made.sharing.at.get((side, s), ())]
                    for j in js:
                        joined.join(owner[js[0]], owner[j])
                    if s in bounds:
                        reads[owner[js[0]]].add(bounds[s])
            groups = {}
            for k in range(len(made.flows)):
                flows, mine = groups.setdefault(joined.find(k), ([], set()))
                flows.append(k)
                mine |= reads[k]
            sharings.append((made, [(flows, sorted(mine)) for flows, mine in groups.values()]))
        colors = {}
        for n in range(len(c.rests)):
            taken = {
                colors[m]
                for _, groups in sharings
                for _, mine in groups
                if n in mine
                for m in mine
                if m in colors
            }
            colors[n] = next(color for color in range(len(c.rests)) if color not in taken)
            if colors[n] >= COLORS:
                raise NotCovered(f'more than {COLORS} rests that one sharing reads')
            c.rests[n].color = colors[n]
        wanted = 1 << (1 + max(colors.values()))
        if len(c.corners) != wanted:
            c.corners = [(list(c.S), list(c.H)) for _ in range(wanted)]
        for number, (S, H) in enumerate(c.corners):
            for rest in c.rests:
                upper = number >> rest.color & 1
                for _, _, place, low, high in rest.choices:
                    S[place] = high if upper else low
                if rest.what == 'bound':
                    H[rest.stock] = 0 if upper else rest.held
        self.seen = [{} for _ in c.corners]
        for made, groups in sharings:
            if not any(mine for _, mine in groups):
                continue
            mix = self.mixes[made] = Mix()
            mix.classes, numbers = [], {0}
            for flows, mine in groups:
                ways = []
                for sides in range(1 << len(mine)):
                    bits = [sides >> k & 1 for k in range(len(mine))]
                    number = sum(bit << c.rests[n].color for bit, n in zip(bits, mine))
                    ways.append((number, bits))
                    numbers.add(number)
                js = [j for k in flows for j in made.groups[k]]
                mix.classes.append((flows, js, mine, ways))
            mix.corners = sorted(numbers)
            slots, waiting = set(), list(made.settings())
            while waiting:
                i = waiting.pop()
                if i in self.varied and i not in slots:
                    slots.add(i)
                    waiting += self.moves[i]
            mix.chain = [item for item in c.items if item.slot in slots]

    def show(self, number):
        """Write the values of the items at a corner in V."""
        V = self.c.cells.V
        for i, v in self.seen[number].items():
            V[i] = v

    def uncoupled(self, made, rows):
        """Whether an end that joins no flows here can reach its limit at a corner of its flows."""
        c, V = self.c, self.c.cells.V
        if len(c.rests) <= 3:
            return False
        for ends, limits in ((made.limits, True), (made.wants, False)):
            extreme = [(max if limits else min)(column) for column in zip(*rows)] if ends else ()
            for end, i, js in ends:
                if end in c.coupled:
                    continue
                total = sum(extreme[j] for j in js)
                if total >= V[i] * (1 - 1e-9) if limits else total <= V[i] * (1 + 1e-9) and V[i] > 0:
                    c.coupled[end] = None
                    return True
        return False

    # ---- the average rates for some shares

    def rates(self, shares, fresh, instant):
        """The average rate of each connection for these shares, or None where one has no value; the averages of the
        flows are in V. `fresh`: evaluate the corners, and not only their averages."""
        c = self.c
        for (_, *what), share in zip(self.unknowns, shares):
            if len(what) == 3:
                what[1].shares[what[2]] = share
        x, first, members = [], 0, {}
        self.pushes, self.values = ([{} for _ in shares] for _ in range(2))
        for n, u in enumerate(self.unknowns):
            if u[0] == 'member':
                members[id(u[2]), u[3]] = n
        for part in c.parts:
            if part not in self.mixes:
                if not hasattr(part, 'sharing'):
                    if fresh and part.slot not in self.varied:
                        c.evaluate_item(part, c.S)
                    continue
                if fresh:
                    found = self.corner(part, 0, (), instant)
                    if found is None:
                        return None
                    self.cached[part] = [found]
                ((rates, values),) = self.cached[part]
                weights = [1.0]
                self.write(part, values)
            else:
                mix = self.mixes[part]
                if fresh:
                    rows = []
                    for number in mix.corners:
                        found = self.corner(part, number, mix.chain, instant)
                        if found is None:
                            return None
                        rows.append(found)
                    self.cached[part] = rows
                    if self.uncoupled(part, [rates for rates, _ in rows]):
                        c.again = True
                        return None
                rates, weights = self.average(part, mix, shares, first)
            if members:
                self.push_members(part, first, weights, members)
            x += rates
            first += len(part.requests)
        if fresh:
            for item in c.items:
                if item.slot in c.ranking:
                    c.evaluate_item(item, c.S)
        self.show(0)
        return x

    def write(self, part, values):
        V = self.c.cells.V
        for i, v in zip(part.outputs, values):
            V[i] = v

    def corner(self, part, number, chain, instant):
        """(the rates, the values of the flows) of a set at a corner, or None."""
        c = self.c
        S, H = c.corners[number]
        seen = self.seen[number]
        for item in chain:
            c.evaluate_item(item, S)
            seen[item.slot] = c.cells.V[item.slot]
        found = c.shared(part, H, instant, number)
        return None if found is None else (found, [c.cells.V[i] for i in part.outputs])

    def average(self, part, mix, shares, first):
        """The averages of a set over its corners, and how each share of a rest pushes the rates."""
        rows = dict(zip(mix.corners, self.cached[part]))
        x, values = list(rows[0][0]), list(rows[0][1])
        weights = dict.fromkeys(mix.corners, 0.0)
        for flows, js, mine, ways in mix.classes:
            if not mine:
                continue
            if len(mine) == 1:  # the sum below, for one rest
                ((lower, _), (upper, _)), n = ways, mine[0]
                a, push, seen = shares[n], self.pushes[n], self.values[n]
                weights[lower] = max(weights[lower], abs(a))
                weights[upper] = max(weights[upper], abs(1.0 - a))
                (one, seen_one), (other, seen_other) = rows[lower], rows[upper]
                for j in js:
                    u, v = one[j], other[j]
                    x[j], push[first + j] = u * a + v * (1.0 - a), u - v
                for k in flows:
                    u, v = seen_one[k], seen_other[k]
                    values[k], seen[part.outputs[k]] = u * a + v * (1.0 - a), u - v
                continue
            parts = []
            for number, bits in ways:
                each = [1.0 - shares[n] if bit else shares[n] for n, bit in zip(mine, bits)]
                parts.append((rows[number], bits, each, math.prod(each)))
                weights[number] = max(weights[number], abs(parts[-1][3]))
            for j in js:
                x[j] = sum(row[0][j] * w for row, _, _, w in parts)
            for k in flows:
                values[k] = sum(row[1][k] * w for row, _, _, w in parts)
            for a, n in enumerate(mine):
                push, seen = self.pushes[n], self.values[n]
                for row, bits, each, _ in parts:
                    w = math.prod(each[:a] + each[a + 1 :]) * (-1 if bits[a] else 1)
                    for j in js:
                        push[first + j] = push.get(first + j, 0.0) + w * row[0][j]
                    for k in flows:
                        i = part.outputs[k]
                        seen[i] = seen.get(i, 0.0) + w * row[1][k]
        self.write(part, values)
        return x, [weights[number] for number in mix.corners]

    def push_members(self, part, first, weights, members):
        """How the share of each member of a block pushes the rates: at each end that limits the block, by what the end
        has for them. What an end divides is the whole of it, so more for one is less for the others there."""
        corners = self.mixes[part].corners if part in self.mixes else [0]
        for rank in part.sharing.ranks:
            for number, w in zip(corners, weights) if rank.block.shares is not None else ():
                if not rank.pinned.get(number) or not w or number not in rank.levels:
                    continue
                self.c.show(number)
                level, parts = w * rank.levels[number], rank.parts[number]
                for entry, j in zip(rank.entries, rank.js):
                    n = members[id(rank.block), entry]
                    push(self.c, part, first, j, level * parts[j], self.pushes[n], self.values[n])
                if len({*rank.entries}) == len(rank.block.members):
                    continue  # the shares of an end have the sum one, as an equation says
                given, total = rank.given(number), math.fsum(rank.block.shares[e] for e in {*rank.entries})
                for entry in {*rank.entries} if total > 0 else ():
                    n = members[id(rank.block), entry]
                    for j, v in given.items():
                        push(self.c, part, first, j, -w * v / total, self.pushes[n], self.values[n])

    # ---- the equations

    def surfaces(self):
        """The slope of each surface, by the sides that hold now: of each rest, and of the key of each member."""
        c = self.c
        views = [c.quantities(number) for number in range(len(c.corners))] if c.rests else [c.quantities(0)]
        self.slopes, c.still = [], [bool(h) for h in c.H]
        for u in self.unknowns:
            if u[0] == 'member':
                self.slopes.append(Slope(key_of(c, u[3], views[0][0])))
                continue
            rest = u[1]
            if rest.what == 'bound':
                self.slopes.append(None)
                continue
            item, j, place, low, _ = rest.choices[0]
            found = None
            for number, (_, compared) in enumerate(views):
                if number and item.slot not in self.varied:
                    break
                if compared[item.slot][j][0] is None:  # the choice does not count there
                    continue
                if c.corners[number][0][place] != low:
                    continue
                q = compared[item.slot][j][0]
                if found is not None and (q is None or not same(found, q)):
                    raise NotCovered('a rest on a switch that another rest moves')
                found = q
            slope = Slope(found)
            self.slopes.append(slope)
            if any(i in c.output_place for i in slope.weights or slope.leaves):
                raise NotCovered('a rest on a switch that reads a rate')
            if slope.weights is not None and len(slope.weights) == 1 and 0 not in slope.weights:
                c.still[c.place[next(iter(slope.weights))]] = True
        for ladder in c.ladders:
            keys = [key_of(c, m, views[0][0]) for m in ladder.entries]
            ladder.instant = any(q is not None and any(i in c.output_place for i in leaves(q)) for q in keys)

    def rows(self, x):
        """The motion of each surface, its size, and how the shares push it: the equations at these shares."""
        c, V, n = self.c, self.c.cells.V, len(self.unknowns)
        if self.slopes is None:
            self.surfaces()
        d, gross = c.net(x)
        F, size, matrix, uses = np.zeros(n), np.full(n, 1e-300), np.zeros((n, n)), {}
        held = c.H

        def use(row, i, w, sign=1.0):
            """The row reads the leaf i with a weight."""
            if i == 0:
                F[row] += sign * w
                size[row] += abs(w)
            elif i in c.place:
                k = c.place[i]
                if not held[k]:
                    F[row] += sign * w * d[k]
                    size[row] += abs(w) * gross[k]
                    uses.setdefault(k, []).append((row, sign * w))

        rated, row = {}, 0
        while row < n:
            u, slope = self.unknowns[row], self.slopes[row]
            if u[0] == 'rest':
                if slope is None:
                    k = u[1].stock
                    F[row], size[row] = d[k], gross[k]
                    uses.setdefault(k, []).append((row, 1.0))
                else:
                    for i, w in slope.at(V).items():
                        use(row, i, w)
                row += 1
                continue
            _, ladder, block, _ = u
            count = len(block.members)
            matrix[row, row : row + count] = 1.0
            F[row], size[row] = math.fsum(block.shares.values()) - 1.0, 1.0
            weights = [s.at(V) for s in self.slopes[row : row + count]]
            still = [m for m in range(count) if self.unmoved(row + m, weights[m], ladder)]
            for m in range(1, count):
                at = row + m
                if (
                    m in still and m != still[0]
                ):  # nothing drives these two together: they share in proportion
                    a, b = block.members[still[0]], block.members[m]
                    one, other = self.asked(block, a), self.asked(block, b)
                    F[at] = block.shares[b] * one - block.shares[a] * other
                    size[at] = one + other
                    matrix[at, row + still[0]], matrix[at, at] = -other, one
                    continue
                for w, sign, s in ((weights[m], 1.0, self.slopes[at]), (weights[0], -1.0, self.slopes[row])):
                    if ladder.instant:
                        v = s.value(V)
                        F[at] += sign * v
                        size[at] += abs(v)
                        for i, z in w.items():
                            if i in c.output_place:
                                rated.setdefault(i, []).append((at, sign * z))
                    else:
                        for i, z in w.items():
                            use(at, i, z, sign)
            row += count
        for column, push in enumerate(self.pushes):
            for k, v in c.net_of(push).items():
                for row, w in uses.get(k, ()):
                    matrix[row, column] += w * v
            for i, v in self.values[column].items() if rated else ():
                for row, w in rated.get(i, ()):
                    matrix[row, column] += w * v
        return F, size, matrix

    def unmoved(self, column, weights, ladder):
        """Whether the share of a member does not move its own key."""
        c = self.c
        if ladder.instant:
            return not any(self.values[column].get(i) and w for i, w in weights.items())
        push = c.net_of(self.pushes[column])
        return not any(
            i in c.place and not c.H[c.place[i]] and push.get(c.place[i]) and w for i, w in weights.items()
        )

    def asked(self, block, member):
        """What a member asks for at the ends that rank it."""
        V = self.c.cells.V
        return sum(
            abs(V[made.requests[j]])
            for n, rank in block.ranks
            for made in [self.c.sets[n]]
            for m, j in zip(rank.entries, rank.js)
            if m == member
        )

    # ---- the solution

    def solve(self, instant):
        """The rates with the shares that hold each surface, or None where a rate has no value or no shares do."""
        c, shares = self.c, np.array(self.c.shares)
        last = None
        self.failed, self.moved, checked = None, None, not instant
        for turn in range(TURNS):
            c.cells.run.count['mixes'] += 1
            x = self.rates(shares.tolist(), turn == 0 or self.linked, instant)
            if x is None:
                return None
            try:
                F, size, matrix = self.rows(x)
            except SimulationError:  # past the end of a formula, which shortens a step
                if instant:
                    raise
                return None
            off = np.abs(F) / size
            if not (off > CLOSED).any() or (turn > 3 and not (off > 100 * CLOSED).any()):
                self.found = shares
                if (
                    not checked and self.stepped(matrix, F, size) is None
                ):  # other shares hold the surfaces too
                    return None
                return x
            if last is not None and self.linked:  # what the matrix leaves out is in the last step (Broyden)
                step, before, was = last
                matrix = was + np.outer(F - before - was @ step, step) / (step @ step)
            step = self.stepped(matrix, F, size)
            if step is None:
                self.found = shares
                return None
            last = step, F, matrix
            shares = shares + step
        self.failed = 'their shares have no solution'
        self.found = shares
        return None

    def stepped(self, matrix, F, size):
        """The step of Newton, or None where the shares are not determined."""
        if not np.isfinite(matrix).all() or not np.isfinite(F).all():
            self.failed = 'a rate has no value'
            return None
        top = np.abs(matrix).max(axis=1)  # a surface has a unit of its own, and a share has none
        if (top <= 1e-12 * size).any():
            self.failed = 'no share moves one of the surfaces'
            n = int(np.argmax(np.where(top <= 1e-12 * size, np.abs(F) / size, 0.0)))
            if n < len(self.c.rests) and abs(F[n]) > CLOSED * size[n]:
                self.moved = n, F[n] > 0
            return None
        own = matrix.diagonal()
        if (
            np.count_nonzero(matrix) == np.count_nonzero(own) == len(F)
        ):  # each share moves its own surface alone
            return -F / own
        a = matrix / top[:, None]
        condition = np.linalg.cond(a)
        if not condition <= SINGULAR * 10:
            self.failed = f'the condition number of the matrix of their shares is {condition:.3g}'
            return None
        return np.linalg.solve(a, -F / top)


def leaves(q):
    """The leaves of a quantity, through its curved parts."""
    found = dict.fromkeys(q.weights)
    if q.nodes:
        for one in Program([q]).inputs:
            if one is not None:
                found.update(dict.fromkeys(one.weights))
    return found


def same(one, other):
    """Whether two affine quantities are one, or two curved ones read the same leaves in the same way."""
    if bool(one.nodes) != bool(other.nodes) or one.rest != other.rest:
        return False
    a, b = ({i: w for i, w in q.weights.items() if w} for q in (one, other))
    return a == b and (not one.nodes or leaves(one).keys() == leaves(other).keys())
