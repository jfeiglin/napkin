"""The rest of a component on surfaces: what it is on them, and the shares that keep it there.

A **surface** is where the rates of a component jump: the switch of a condition, the bound of a stock, or the place
where the keys of two ranks are equal. Where each side of a surface moves the state onto it, the state stays on it.
The rates are then between those of the sides, by unknown **shares**. The shares are the solution of one system: no
surface moves (`Rests.solve`).

- `Rest`: a switch or a bound, with two sides. Its share is the weight of its lower side (change 38). A **corner** is
  one choice of a side for each rest. The rates of a sharing are the average of its rates at the corners, each with
  the product of the weights of its sides (change 53). What reads a rate of another set reads its average.
- `Block`: members of a `priority(...)` whose keys are equal (change 52). Each member gets its share of what an end has
  for them (`allocate.Rank`). So a block of n members has n shares, whose sum is one, and n - 1 keys that stay equal to
  the first.

A rest ends where a share leaves its range: 0 to 1 for a rest, and for a member what it can carry.

**The corners that count.** n rests have 2ⁿ corners, and two rules leave out those that say nothing:

- The sides of two rests matter together only for flows that a limit joins, where the limit can bind at one of their
  corners. An end that no corner brings to its limit joins no flows (`Rests.uncoupled`).
- A sharing does not see which of its flows is which. So of rests that change alike flows it sees only how many are on
  each side (a `Wheel`): n of them have n + 1 corners. Their shares can differ.

What is left needs its corners. n flows with n different requests meet one capacity C, and the others get what is
left. Their average holds the chance that the sum of the requests that are on is at most C. To count the choices of n
things whose sum is at most C is #P-complete: the work of every known exact way grows as a power of 2 in n. So past
`CORNERS` the core refuses.
"""

from __future__ import annotations

import math

import numpy as np

from napkin.core.union_find import UnionFind
from napkin.engine.failures import SimulationError

from . import NotCovered
from .allocate import LEGS, ROUTE
from .guards import Program, Quantity

TURNS = 30  # of the solution of the shares
CLOSED = 1e-13  # the part of the gross motion of a surface that is the rounding of its motion
SINGULAR = 1e6  # the condition number past which shares are not determined (docs/language/numerics.md)
CORNERS = 256  # the most corners of the rests that one sharing reads: eight rests of which no two are alike


class Rest:
    """A surface with two sides. `what` is 'side' or 'bound'.

    A side: `choices` holds (item, number of the gap, place in S, the value there on the lower side, on the upper
    side) of each choice that turns on this surface. A bound: `stock` is held by the sides `held` on the lower side
    of the rest, and free on the upper. `share` is that of the last decision, from which a
    solution starts. `label` tells it apart from other rests of its wheel, where their flows are not alike."""

    __slots__ = ('choices', 'held', 'label', 'share', 'stock', 'what')

    def __init__(self, what, choices=(), stock=None, held=0):
        self.what, self.choices, self.stock, self.held = what, list(choices), stock, held
        self.label, self.share = (), 0.5

    @property
    def key(self):
        if self.what == 'bound':
            return ('bound', self.stock)
        return ('side', tuple(sorted((item.slot, place) for item, _, place, _, _ in self.choices)))


class Block:
    """Members with one rank: `members` are their entries (a slot of a key, or a tuple of a number). `shares` is None
    where they share in proportion, else the share of each while they rest, and `start` those of the last decision.
    `ranks`: (number of a set of flows, the `allocate.Rank` there)."""

    __slots__ = ('members', 'ranks', 'shares', 'start')

    def __init__(self, members, shares=None):
        self.members, self.shares, self.start, self.ranks = list(members), shares, shares and dict(shares), []


class Ladder:
    """The order of keys of which some move, for each endpoint that ranks by them. `blocks` are the ranks, the first
    first. `instant`: a key reads a rate that the order sets, so that the shares hold its value and not its motion."""

    __slots__ = ('blocks', 'entries', 'instant')

    def __init__(self, entries):
        self.entries, self.blocks, self.instant = list(entries), [], False


class Wheel:
    """Rests of which a sharing sees only how many are on each side. A corner turns the first of them to their upper
    side, as many as the digit of the wheel in its number says: `radix` is the base of the digit, `stride` its worth."""

    __slots__ = ('radix', 'rests', 'stride')

    def __init__(self, rests):
        self.rests, self.stride, self.radix = rests, 1, 0

    def uppers(self, number):
        """How many of the rests are on their upper side at a corner."""
        return min(number // self.stride % self.radix, len(self.rests))


class Mix:
    """The corners of one set of flows (their numbers). `chain`: the items to evaluate at each. `joints`: its flows, by
    the rests that they read together."""

    __slots__ = ('chain', 'corners', 'joints')


class Joint:
    """Flows that a sharing joins, and the `wheels` of the rests that they read. `rows` gives the row of each choice of
    the digits of the wheels among the corners of the set. The columns are the connections of the set and then its
    flows: `columns` those of the joint, `own` (the number of a wheel, the columns of each of its rests) of a wheel of
    several rests, and `plain` all the others."""

    def __init__(self, made, flows, wheels, reads):
        self.flows, self.wheels = flows, wheels
        self.js = [j for k in flows for j in made.groups[k]]
        wide = len(made.requests)
        self.columns, self.own = [*self.js, *(wide + k for k in flows)], []
        self.slots = {}  # {the number of a wheel of several rests: the slots of the amounts of each}
        for w, wheel in enumerate(wheels):
            if len(wheel.rests) > 1:
                mine = [[k for k in flows if n in reads[k]] for n in wheel.rests]
                self.slots[w] = [
                    [made.requests[j] for k in ks for j in made.groups[k]]
                    + [made.capacities[j] for k in ks for j in made.groups[k]]
                    for ks in mine
                ]
                self.own.append(
                    (
                        w,
                        np.array(
                            [
                                [*(j for k in ks for j in made.groups[k]), *(wide + k for k in ks)]
                                for ks in mine
                            ]
                        ),
                    )
                )
        owned = {c for _, columns in self.own for c in columns.ravel().tolist()}
        self.plain = np.array([c for c in self.columns if c not in owned], dtype=int)

    def numbers(self):
        """The number of the corner of each choice of the digits."""
        found = np.zeros([len(wheel.rests) + 1 for wheel in self.wheels], dtype=int)
        for w, wheel in enumerate(self.wheels):
            found += (
                np.arange(found.shape[w]).reshape([-1 if v == w else 1 for v in range(found.ndim)])
                * wheel.stride
            )
        return found

    def average(self, table, shares):
        """(the columns, the average of each over the corners, {a rest: how its share pushes each average}, the weight
        of each corner) for a table with a row for each corner of the set."""
        lower = [shares[wheel.rests] for wheel in self.wheels]
        chances = [chance(a) for a in lower]
        less = [without(p, a) for p, a in zip(chances, lower)]
        turned = [q - after(q) for q in less]  # how the share of each rest changes the chances
        table = table[self.rows]
        found, pushes = [], [[] for _ in range(sum(len(a) for a in lower))]
        starts = np.cumsum([0, *map(len, lower)]).tolist()
        # The flows that see each rest by its side alone.
        found.append(contracted(table[..., self.plain], chances))
        for w, turns in enumerate(turned):
            rest = contracted(table[..., self.plain], chances, w)
            for m, row in enumerate(turns @ rest):
                pushes[starts[w] + m].append(row)
        # Those of a rest of a wheel: at a corner they are as those of another of its rests on the same side.
        for w, columns in self.own:
            a, q = lower[w][:, None], less[w]
            on, off = after(q) * (1 - a), q * a
            up, low = table[..., columns[0]], table[..., columns[-1]]
            each = contracted(low, chances, w), contracted(up, chances, w)
            found.append((off @ each[0] + on @ each[1]).ravel())
            both = without(q, lower[w])  # without this rest and without that
            both = both - after(both)
            for m in range(len(q)):
                push = (both[:, m] * a) @ each[0] + (after(both[:, m]) * (1 - a)) @ each[1]
                push[m] = q[m] @ each[0] - after(q[m]) @ each[1]
                pushes[starts[w] + m].append(push.ravel())
            for v, turns in enumerate(turned):
                if v != w:
                    ways = [turns if u == v else p for u, p in enumerate(chances)]
                    parts = (contracted(some, ways, w, v) for some in (low, up))
                    for m, (one, other) in enumerate(zip(*parts)):
                        pushes[starts[v] + m].append((off @ one + on @ other).ravel())
        columns = np.concatenate([self.plain, *(columns.ravel() for _, columns in self.own)])
        weights = chances[0]
        for p in chances[1:]:
            weights = np.multiply.outer(weights, p)
        rests = [n for wheel in self.wheels for n in wheel.rests]
        return columns, np.concatenate(found), dict(zip(rests, map(np.concatenate, pushes))), weights


def chance(lower):
    """The chance of each number of rests on their upper side, for the share of each on its lower side."""
    found = np.ones(1)
    for a in lower.tolist():
        found = np.convolve(found, (a, 1.0 - a))
    return found


def without(found, lower):
    """A row for each rest: `chance` without it, with a zero at the end; or such rows for each row of chances. The
    larger of the two parts of the rest divides, so an error does not grow."""
    found, size, down = found[..., None], found.shape[-1], lower < 0.5
    big, small = np.where(down, 1.0 - lower, lower), np.where(down, lower, 1.0 - lower)
    rows = np.zeros((*found.shape[:-2], len(lower), size))
    for way in (False, True):  # from the first number of rests on, or from the last back
        last = 0.0
        for k in range(size - 1):
            last = (found[..., size - 1 - k if way else k, :] - small * last) / big
            rows[..., size - 2 - k if way else k] += np.where(down == way, last, 0.0)
    return rows


def after(rows):
    """The chances where one more rest is on its upper side."""
    found = np.zeros_like(rows)
    found[..., 1:] = rows[..., :-1]
    return found


def contracted(table, chances, *kept):
    """The sum of a table over the digits of its wheels by their chances, but over those that are `kept`, which come
    first. The second of two has a row of chances for each of its rests, and its rests come first of all."""
    for w in reversed(range(len(chances))):
        if w not in kept:
            table = np.tensordot(chances[w], table, (0, w))
    if len(kept) == 2:
        table = np.tensordot(chances[kept[1]], table, (1, 1 if kept[0] < kept[1] else 0))
    return table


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
    saves (`rests`, `ladders`, `corners`, `coupled`); all here follows from it."""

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
        self.shares = [u[1].share if u[0] == 'rest' else u[2].start[u[3]] for u in self.unknowns]
        blended = {i for made in self.mixes for i in made.outputs}
        self.linked = (
            any(u[0] == 'member' for u in self.unknowns)
            or any(blended.intersection(item.moves) for item in c.items if item.slot not in c.ranking)
            or any(blended.intersection(made.more()) for made in c.deciders)
        )
        self.curved = self.linked or any(
            len(joint.wheels) > 1 or joint.own for mix in self.mixes.values() for joint in mix.joints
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
        """The corners of each set: the wheels of its rests, and the digit of each in the number of a corner. Two wheels
        that one sharing reads have two digits, so the rates at a corner are those of every sharing at once. An end
        whose limit no corner reaches does not join the flows that meet it. The component notes those that do
        (`coupled`)."""
        c = self.c
        self.varied = self.reads_of()
        if not c.rests:
            return
        if any(i in self.varied for i in c.ranking):
            raise NotCovered('a key that a rest on a switch moves')
        groups = [(made, *one) for made in c.sets for one in self.joined(made)]
        meet = [0] * len(c.rests)  # how many groups read each rest
        for _, _, mine, *_ in groups:
            for n in mine:
                meet[n] += 1
        alone, turning = [Wheel([n]) for n in range(len(c.rests))], []
        for made, flows, mine, reads, *ends in groups:
            alike = {}
            for n in mine:
                seen = self.seen_as(made, n, flows, reads, *ends) if meet[n] == 1 else None
                alike.setdefault(('alone', n) if seen is None else seen, []).append(n)
            wheels = [alone[some[0]] if len(some) == 1 else Wheel(some) for some in alike.values()]
            turning.append((made, flows, wheels, reads))
        # The digits: a wheel takes the first that no other wheel of its groups has.
        near, digits = {}, []
        for _, _, wheels, _ in turning:
            for wheel in wheels:
                near.setdefault(wheel, set()).update(wheels)
        place = {}
        for wheel, others in near.items():
            taken = {place[other] for other in others if other in place}
            place[wheel] = d = next(d for d in range(len(near)) if d not in taken)
            digits += [1] * (d + 1 - len(digits))
            digits[d] = max(digits[d], len(wheel.rests) + 1)
        wanted = math.prod(digits)
        if wanted > CORNERS:
            raise NotCovered(f'more than {CORNERS} corners of the rests that one sharing reads')
        for wheel, d in place.items():
            wheel.radix, wheel.stride = digits[d], math.prod(digits[:d])
        if len(c.corners) != wanted:
            c.corners = [(list(c.S), list(c.H)) for _ in range(wanted)]
        for number, (S, H) in enumerate(c.corners):
            for wheel in near:
                uppers = wheel.uppers(number)
                for k, n in enumerate(wheel.rests):
                    rest, upper = c.rests[n], k < uppers
                    for _, _, spot, low, high in rest.choices:
                        S[spot] = high if upper else low
                    if rest.what == 'bound':
                        H[rest.stock] = 0 if upper else rest.held
        self.seen = [{} for _ in c.corners]
        for made in dict.fromkeys(made for made, _, wheels, _ in turning if wheels):
            mix = self.mixes[made] = Mix()
            mix.joints = [Joint(*one) for one in turning if one[0] is made]
            mix.corners = sorted({0}.union(*(joint.numbers().ravel().tolist() for joint in mix.joints)))
            for joint in mix.joints:
                joint.rows = np.searchsorted(mix.corners, joint.numbers())
            slots, waiting = set(), list(made.settings())
            while waiting:
                i = waiting.pop()
                if i in self.varied and i not in slots:
                    slots.add(i)
                    waiting += self.moves[i]
            mix.chain = [item for item in c.items if item.slot in slots]

    def joined(self, made):
        """The groups of the flows of a set that its sharing joins: (the flows, the rests that they read, those that
        each flow of the set reads by its own settings, the ends that join flows, the rests that an end reads)."""
        c, joined, owner, sides = (
            self.c,
            UnionFind(range(len(made.flows))),
            made.sharing.owner,
            made.sharing.at,
        )
        bounds = {rest.stock: n for n, rest in enumerate(c.rests) if rest.what == 'bound'}
        if made.decides and (
            any(i in self.varied for i in (*made.settings(), *made.more()))
            or any(s in bounds for s in made.stocks)
        ):
            raise NotCovered('a rest that a declared solver reads')
        reads = [
            set().union(*(self.varied.get(i, ()) for j in js for i in (made.requests[j], made.capacities[j])))
            for js in made.groups
        ]
        points = [
            ((end,), js, self.varied.get(i, ()))
            for end, i, js in (*made.limits, *made.wants)
            if end in c.coupled
        ]
        for s in made.stocks:
            if c.H[s]:
                ends = [end for end in ((0, s), (1, s)) if end in sides]
                points.append(
                    (ends, [j for end in ends for j in sides[end]], [bounds[s]] if s in bounds else ())
                )
        for _, js, _ in points:
            for j in js:
                joined.join(owner[js[0]], owner[j])
        groups = {}
        for k in range(len(made.flows)):
            flows, mine = groups.setdefault(joined.find(k), ([], set()))
            flows.append(k)
            mine |= reads[k]
        fixed, meeting = set(), set()
        for ends, js, some in points:
            meeting.update(ends)
            fixed.update(some)
            groups[joined.find(owner[js[0]])][1].update(some)
        return [(flows, sorted(mine), reads, meeting, fixed) for flows, mine in groups.values()]

    def seen_as(self, made, n, flows, reads, meeting, fixed):
        """What a sharing sees of a rest, but for the amounts of its flows (`apart`): the kinds of its flows and the
        ends that join them to others. None where an end or another rest makes it a rest of its own."""
        found = [self.c.rests[n].label]
        for k in flows if n not in fixed else ():
            if n not in reads[k]:
                continue
            if len(reads[k]) > 1:
                return None
            for j in made.groups[k]:
                ends = [end for end in ((0, made.source[j]), (1, made.sink[j])) if end in meeting]
                tiers = [
                    next((m for m, tier in enumerate(made.sharing.tiers.get(end, ())) if j in tier), -1)
                    for end in ends
                ]
                if any(rank.end in ends for rank in made.sharing.ranks):
                    return None
                found.append((made.kinds[k], made.backward[j], made.capacities[j] is None, *ends, *tiers))
            found.append(None)
        return tuple(found) if len(found) > 1 else None

    def apart(self, part, mix, number):
        """Whether two rests of a wheel do not change alike flows here: the amounts of their flows on one side are not
        the same numbers. Then the rests get labels, and the corners are found again."""
        c, V, seen = self.c, self.c.cells.V, self.seen[number]
        for joint in mix.joints:
            for w, _ in joint.own:
                wheel, turned = joint.wheels[w], False
                rows = [tuple(seen.get(i, V[i]) for i in slots if i is not None) for slots in joint.slots[w]]
                k = wheel.uppers(number)
                for some in (range(k), range(k, len(rows))):
                    if len({rows[p] for p in some}) > 1:
                        turned = True
                        for p in some:
                            rest = c.rests[wheel.rests[p]]
                            rest.label = (*rest.label, rows[p])
                if turned:
                    return True
        return False

    def keep(self):
        """The shares found last are those of a decision, from which the steps start."""
        self.shares = self.found.tolist()
        for (what, *where), share in zip(self.unknowns, self.shares):
            if what == 'rest':
                where[0].share = share
            else:
                where[1].start[where[2]] = share

    def show(self, number):
        """Write the values of the items at a corner in V."""
        V = self.c.cells.V
        for i, v in self.seen[number].items():
            V[i] = v

    def uncoupled(self, made, rows):
        """Whether an end that joins no flows here can reach its limit at a corner of its flows."""
        c, V = self.c, self.c.cells.V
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
            if len(what) == 3:  # the rounding of a share of nothing can be below zero, and a rate is not
                what[1].shares[what[2]] = share if abs(share) > CLOSED else 0.0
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
                weights = [{0: 1.0}] * len(part.outputs)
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
                    if any(self.apart(part, mix, number) for number in mix.corners) or self.uncoupled(
                        part, [rates for rates, _ in rows]
                    ):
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
        """The averages of a set over its corners, and how each share of a rest pushes the rates. The weight of each
        corner for each flow."""
        rows = dict(zip(mix.corners, self.cached[part]))
        x, values = list(rows[0][0]), list(rows[0][1])
        wide, weights, table = len(x), [None] * len(values), None
        for joint in mix.joints:
            if not joint.wheels:
                mine = {0: 1.0}
            elif len(joint.wheels) == 1 and not joint.own:  # the sum below, for one rest
                (wheel,) = joint.wheels
                (n,), upper = wheel.rests, wheel.stride
                a, push, seen = shares[n], self.pushes[n], self.values[n]
                mine = {0: abs(a), upper: abs(1.0 - a)}
                (one, seen_one), (other, seen_other) = rows[0], rows[upper]
                for j in joint.js:
                    u, v = one[j], other[j]
                    x[j], push[first + j] = u * a + v * (1.0 - a), u - v
                for k in joint.flows:
                    u, v = seen_one[k], seen_other[k]
                    values[k], seen[part.outputs[k]] = u * a + v * (1.0 - a), u - v
            else:
                if table is None:
                    table = np.array([[*rates, *seen] for rates, seen in self.cached[part]])
                columns, found, pushes, chances = joint.average(table, np.array(shares))
                mine = dict(zip(joint.numbers().ravel().tolist(), np.abs(chances).ravel().tolist()))
                places = columns.tolist()
                for at, v in zip(places, found.tolist()):
                    if at < wide:
                        x[at] = v
                    else:
                        values[at - wide] = v
                for n, row in pushes.items():
                    push, seen = self.pushes[n], self.values[n]
                    for at, v in zip(places, row.tolist()):
                        if at < wide:
                            push[first + at] = v
                        else:
                            seen[part.outputs[at - wide]] = v
            for k in joint.flows:
                weights[k] = mine
        self.write(part, values)
        return x, weights

    def push_members(self, part, first, weights, members):
        """How the share of each member of a block pushes the rates: at each end that limits the block, by what the end
        has for them. What an end divides is the whole of it, so more for one is less for the others there."""
        for rank in part.sharing.ranks:
            here = weights[part.sharing.owner[rank.js[0]]]
            for number, w in here.items() if rank.block.shares is not None else ():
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
        c, shares = self.c, np.array(self.shares)
        last, inside = None, self.curved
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
            if last is not None and not off.max() <= last[3]:
                # The shares meet their surfaces by a curve that can be flat, as where a limit binds at most corners.
                step, before, was, best = last
                step = 0.5 * step
                shares, last = shares - step, (step, before, was, best)
                continue
            if last is not None and self.linked:  # what the matrix leaves out is in the last step (Broyden)
                step, before, was, _ = last
                matrix = was + np.outer(F - before - was @ step, step) / (step @ step)
            step = self.stepped(matrix, F, size)
            if step is None:
                self.found = shares
                return None
            if inside:  # a sum of products can be zero outside the range of the shares too
                part = self.within(shares, step)
                inside = part > 0
                step = part * step if inside else step
            last = step, F, matrix, off.max()
            shares = shares + step
        self.failed = 'their shares have no solution'
        self.found = shares
        return None

    def within(self, shares, step):
        """The part of a step that leaves the share of each rest in its range."""
        n = len(self.c.rests)
        now, more = shares[:n], step[:n]
        with np.errstate(divide='ignore', invalid='ignore'):
            room = np.where(more > 0, (1.0 - now) / more, np.where(more < 0, -now / more, 1.0))
        return float(min(1.0, room.min(initial=1.0)))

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
                self.moved = [(n, F[n] > 0)]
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
            # No share moves this sum of the surfaces. Where it moves, no shares hold them, and they are left together.
            whole = np.linalg.svd(a)[0][:, -1]
            drift, some = whole @ (F / top), np.flatnonzero(np.abs(whole) > 1 / SINGULAR)
            if abs(drift) > 100 * CLOSED * (np.abs(whole) @ (size / top)) and some[-1] < len(self.c.rests):
                self.moved = [(int(n), whole[n] * drift > 0) for n in some]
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
