"""Rule E at one state: what each flow of a set carries where a bound, a capacity or a request of an endpoint
couples them (docs/language/flows-and-solvers.md, "Local sharing").

The unknowns are the values of the flows: a rate, or the served fraction of a flow with legs. Each flow has a limit
`L` and a wish `D` of its own, and carries the smaller of the two. A **unit** is a point that couples flows: an
endpoint whose capacity binds or whose request asks more, or a stock on a bound. A unit **offers** each flow that it
limits a rate, and **asks** each flow that it raises for one. The state is where each flow carries the least of its
limit, its offers, and the largest of its wish and what is asked of it.

`Sharing.solve` finds the state, block by block, each unit after the units that set the flows that it reads. The
units of a block answer in turn; now and then the levels at which they stop are solved together, so that a ring of
units needs no long row of answers (`Block.jump`).

**Why a state is the only one** (`Sharing.proved`). A block has one state in these cases:

- `tree`: its units and flows make no cycle.
- `common`: each flow has one level at all of its units: the weighted max-min share.
- `network`: its flows are pipes, each out of one endpoint and into one, and at each end the ranks do not mix a
  unit that raises with one that limits. Then the determinant of the levels is zero or above for each choice of
  what sets each flow. **The levels** of the units that bind solve `J level = b`, one balance for each unit. `J` is a
  sum over the flows, so its determinant is a sum over the choices of one flow for each unit: a product of weights,
  times the determinant of a part of the incidence matrix of the pipes, in which each row takes the sign that makes
  its own flow positive. In that part each column has two entries of size 1 at most, so it is 1, or 0 where the
  chosen flows make a cycle. (A stock on a bound and the capacity of one of its endpoints have rows whose
  difference is the row of the other endpoint, so the two together are the two ends of the stock.) So the map from
  the values to their answers, made smaller by any part, has one fixed point, by its degree; and in the limit the
  states of the block are one connected set. A state whose own `J` has an inverse is alone near itself, so it is the
  only one.
- `signs`: the determinants of all these choices are computed, and none is below zero. This holds for flows with
  legs too: the argument needs the signs only. A leg counts by its request, so a sign can depend on them.

**A tie of ranks that move** (`Rank`, change 52). Where the shares of a rest divide what an end has among members with
equal keys, each member counts by its request times a factor, in place of its request. So they are a tier as any
other: the proofs need no more of the weights than that they are not below zero, but for `common`, which needs one
weight of a flow at all of its units.

A block with no proof goes to the exact search of the engine (`Sharing.searched`), which finds all the states of an
instant and applies the rules of the language for several. A search says nothing about the next instant. So where the
rates move, such a block has no arm (`arms.py`), and the component stops with `NotCovered`.
"""

from __future__ import annotations

import math
from itertools import pairwise, product

import numpy as np

from napkin.core.union_find import UnionFind
from napkin.engine.timeline import network
from napkin.engine.timeline.network import _cycles as cycles

from . import NotCovered
from .jets import INF

TURNS = 60  # of the responses of a block
KEPT = 256  # the patterns of points whose blocks are kept
CHOICES = 20000  # the most determinants of a proof by signs: past it, no proof
REGULAR = 1e-9  # the least determinant of the levels, as a part of the product of its diagonal
DIRECTED, ROUTE, LEGS = 'directed', 'route', 'legs'
TREE, COMMON, NETWORK, SIGNS = 'tree', 'common', 'network', 'signs'  # the proofs
NEAR = 1e-9  # the part of its size within which a value is a tie of two things that can set it
NOTHING = 1e-13  # a level that is only what the rounding of the responses leaves of zero
TIED = 64  # the most ways to set the flows of a block whose values are ties
OWN, EXCESS, FULL = (
    'own',
    'excess',
    'full',
)  # where a unit stops: up to the weights, beyond them, or not at all


class Unproved(ArithmeticError):
    """A block with no proof that it has one state, where the rates move."""

    what = 'moving rates under a sharing limit without a proof of one state'


class Rank:
    """The connections `js` of one end that have one rank by keys that move, each with the entry of its key. `block`
    holds the entries and, while their keys stay equal by their shares, the share of each (`rests.py`). It is a tier of
    the end.

    By the number of a corner: `pinned`, whether the shares divide what the end has for the rank, also past what a
    member can carry, so that a step can see that it is past; `most`, what each connection can carry; `binds`, what the
    members get in all, where the end cannot give them more; `levels`, what the end gives for a share of one, and
    `parts`, the part of each connection in the share of its entry. `raised`: an end asks its members for more. `ladder` is the number of its ladder."""

    __slots__ = (
        'binds', 'block', 'corner', 'end', 'entries', 'js', 'ladder', 'levels', 'most', 'parts', 'pinned',
        'raised',
    )  # fmt: skip

    def __init__(self, ladder, block, end, entries, js, pinned):
        self.ladder = ladder
        self.block, self.end, self.entries, self.js, self.pinned = block, end, entries, js, pinned
        self.corner, self.binds, self.levels, self.most, self.parts, self.raised = 0, {}, {}, {}, {}, False

    def __iter__(self):
        return iter(self.js)

    def __len__(self):
        return len(self.js)

    @property
    def divides(self):
        """Whether the shares divide what the end has."""
        return self.block.shares is not None and self.pinned.get(self.corner, False)

    def factors(self, requests):
        """{connection: the factor of its request}, which makes the weights of each entry its share. The members of an
        entry share by their requests; one that asks nothing gets nothing."""
        total = dict.fromkeys(self.entries, 0.0)
        for entry, j in zip(self.entries, self.js):
            total[entry] += requests[j]
        shares, pairs = self.block.shares, list(zip(self.entries, self.js))
        self.parts[self.corner] = {j: requests[j] / total[e] if total[e] > 0 else 1.0 for e, j in pairs}
        return {j: shares[e] / total[e] if total[e] > 0 else 0.0 for e, j in pairs}

    def given(self, corner):
        """{connection: what its share gives it at a corner}, or None where no share says it."""
        level = self.levels.get(corner)
        if level is None or not self.pinned.get(corner):
            return None
        shares, parts = self.block.shares, self.parts[corner]
        return {j: level * shares[e] * parts[j] for e, j in zip(self.entries, self.js)}


class Tier(list):
    """The places of the members of a point that are one `rank`, and the connection of each (`js`)."""

    def __init__(self, places, rank, js):
        super().__init__(places)
        self.rank, self.js = rank, js


def divided(tier):
    """Whether shares divide what a point has for a tier."""
    return tier.__class__ is Tier and tier.rank.divides


# ---- the two closed forms ---------------------------------------------------------------------------------------


def offers(carried, weights, supply, tiers):
    """What a point with `supply` offers each member, which would carry `carried`, and where it stops (OWN or EXCESS,
    the tier, the level); None where all fit.

    The tiers have the supply in their order: first each up to its weight (its request), then each beyond it. In
    the tier where the supply ends, each member gets the same part of its weight, or the same amount beyond it. The
    supply always ends at a tier that shares divide; a weight there can be below zero while the shares are not found."""
    if sum(carried) <= supply:
        return None
    rest, found = supply, [0.0] * len(carried)
    for n, tier in enumerate(tiers):
        need = sum(min(weights[i], carried[i]) for i in tier)
        if need <= rest and not divided(tier):
            rest -= need
            for i in tier:
                found[i] = weights[i]
            continue
        members = sorted((carried[i] / weights[i], weights[i], carried[i]) for i in tier if weights[i] > 0)
        total, level = math.fsum(weights[i] for i in tier), 1.0
        for at, w, u in members:
            if total <= 0:
                break
            level = rest / total
            if at >= level:
                break
            rest -= u
            total -= w
        for i in tier:
            found[i] = level * weights[i]
        return found, (OWN, n, level)
    level = 0.0
    for k, tier in enumerate(tiers):
        room = sum(max(carried[i] - weights[i], 0.0) for i in tier)
        if room <= rest and k < len(tiers) - 1:
            rest -= room
            for i in tier:
                found[i] = INF
            continue
        above = sorted(carried[i] - weights[i] for i in tier if carried[i] > weights[i])
        level = above[-1] if above else 0.0
        for n, h in enumerate(above):
            if h * (len(above) - n) >= rest:
                level = rest / (len(above) - n)
                break
            rest -= h
        for i in tier:
            found[i] = weights[i] + level
        return found, (EXCESS, k, level)
    return None  # no members


def asks(limits, wishes, weights, target, tiers, legs):
    """What a point that wants `target` asks of each member, and where it stops; None where the members carry it
    already. A member with legs is not raised."""
    if any(map(divided, tiers)):
        raise NotCovered('a tie of moving keys at an end that asks for more than its flows')
    base = [min(a, b) for a, b in zip(limits, wishes)]
    need = target - sum(base)
    if need <= 0:
        return None
    total = sum(limits)
    if total <= target:
        return [max(target - (total - a), a) for a in limits], (FULL, 0, 0.0)
    found = list(weights)
    for k, tier in enumerate(tiers):
        turns, room = [], 0.0
        for i in tier:
            if limits[i] > base[i] and not legs[i]:
                room += limits[i] - base[i]
                turns += [(base[i] - weights[i], 1), (limits[i] - weights[i], -1)]
        if room < need and k < len(tiers) - 1:
            need -= room
            for i in tier:
                found[i] = INF
            continue
        turns.sort()
        at, slope = 0.0, 0
        for x, change in turns:
            if slope and (x - at) * slope >= need:
                break
            need -= (x - at) * slope if slope else 0.0
            at, slope = x, slope + change
        level = at + need / slope if slope else at
        for i in tier:
            found[i] = weights[i] + level
        return found, (EXCESS, k, level)
    return None


# ---- the units --------------------------------------------------------------------------------------------------


class Members:
    """The flows at one side of a unit: their numbers, the connections by which each meets it (pairs of a sign and a
    connection, whose sum is the net rate of the flow there), their tiers."""

    def __init__(self, flows, tiers, legs):
        self.flows, self.connections = [k for k, _ in flows], [js for _, js in flows]
        self.tiers, self.legs = tiers, [legs[k] for k in self.flows]
        self.tier = [0] * len(self.flows)
        for n, tier in enumerate(tiers):
            for i in tier:
                self.tier[i] = n

    def weights(self, requests):
        """The request of each flow at the unit: its weight there."""
        return [sum(s * requests[j] for s, j in js) for js in self.connections]

    def shared(self, weights, factors):
        """The weights by which the tiers share: those of a tier that shares divide have their factors."""
        if not factors:
            return weights
        found = list(weights)
        for tier in self.tiers:
            if divided(tier):
                for i, js in zip(tier, tier.js):
                    if len(js) > 1:
                        raise NotCovered('two connections of one flow in a tie of moving keys')
                    found[i] *= factors[js[0]]
        return found


def formed(form, requests):
    """The value of a form: the sum of a number times some requests."""
    return sum(d * math.prod(requests[j] for j in js) for d, js in form)


class Unit:
    """A point that couples flows. `limited` and `raised` are the members on each side that it limits and raises.

    An endpoint has one side: with `amount` it offers (a capacity) or asks (a request). A stock on its lower bound
    offers its outflows what flows in, and on its upper bound asks them to carry it; and the other way round."""

    def __init__(self, sides, place=None, capacity=False, lower=False, upper=False, stock=None):
        self.sides, self.place, self.capacity, self.lower, self.upper = sides, place, capacity, lower, upper
        self.flows = [k for side in sides for k in side.flows]
        self.stock = stock

        self.touched = self._touched()

    def _touched(self):
        """(flow, whether the unit limits it, whether it raises it) for each flow."""
        if self.place is not None:
            (side,) = self.sides
            return [
                (k, self.capacity, not self.capacity and not leg) for k, leg in zip(side.flows, side.legs)
            ]
        outflows, inflows = self.sides
        both = bool(outflows.flows and inflows.flows)
        return [
            *(
                (k, self.lower, self.upper and both and not leg)
                for k, leg in zip(outflows.flows, outflows.legs)
            ),
            *(
                (k, self.upper, self.lower and both and not leg)
                for k, leg in zip(inflows.flows, inflows.legs)
            ),
        ]

    def answer(self, limits, wishes, weights, amounts):
        """[(what it offers, where it stops) or None, (what it asks, where) or None] for each side, from the limits
        and the wishes at each side (in rates)."""
        if self.place is not None:
            (side,), (low,), (want,), (w,) = self.sides, limits, wishes, weights
            if self.capacity:
                carried = [min(a, b) for a, b in zip(low, want)]
                return [[offers(carried, w, amounts[self.place], side.tiers), None]]
            return [[None, asks(low, want, w, amounts[self.place], side.tiers, side.legs)]]
        outs, ins = self.sides
        out, into = ([min(a, b) for a, b in zip(limits[k], wishes[k])] for k in (0, 1))
        drawn, given = sum(out), sum(into)
        found = [[None, None], [None, None]]
        both = bool(outs.flows and ins.flows)
        if self.lower and self.upper and not both:
            for k, (side, carried) in enumerate(((outs, out), (ins, into))):
                if side.flows:
                    found[k][0] = offers(carried, weights[k], 0.0, side.tiers)
            return found
        # `a` is the side that a pull or a push raises to what the side `b` wants, and that `b` shares.
        a = 0 if not self.lower or (self.upper and drawn < given) else 1
        b, carried, wanted = 1 - a, (out, into)[1 - a], (drawn, given)[1 - a]
        brought = (drawn, given)[a]
        if both:
            raised = asks(limits[a], wishes[a], weights[a], wanted, self.sides[a].tiers, self.sides[a].legs)
            found[a][1] = raised
            if raised is None or raised[1][0] != FULL:
                return found  # the target is met, so the face shares all that is wanted: it limits nothing
            brought = sum(min(x, max(y, q)) for x, y, q in zip(limits[a], wishes[a], raised[0]))
        if self.sides[b].flows:
            found[b][0] = offers(carried, weights[b], brought, self.sides[b].tiers)
        return found


class Block:
    """Units that settle together, and the flows whose values they set; `proof` says why it has one state, or None,
    and `forms` the numbers that must not be below zero for it (`Sharing._signed`).
    `said` holds what each unit answered last."""

    def __init__(self, units, flows, proof, forms):
        self.units, self.flows, self.proof, self.forms, self.said = units, flows, proof, forms, None
        mine = set(flows)
        self.mine = [[[k in mine for k in side.flows] for side in unit.sides] for unit in units]
        met = [k for unit in units for k in unit.flows]
        self.whole = (
            len(met) == len(mine) and mine == {*met} and not any(any(s.legs) for u in units for s in u.sides)
        )

    def settle_one(self, limits, wishes, values, requests, amounts, factors):
        """The state of a block of one unit that sets each of its flows, none of them with legs."""
        (unit,) = self.units
        weights = [side.shared(side.weights(requests), factors) for side in unit.sides]
        low = [[limits[k] for k in side.flows] for side in unit.sides]
        want = [[wishes[k] for k in side.flows] for side in unit.sides]
        self.said = [unit.answer(low, want, weights, amounts)]
        for side, (offer, ask) in zip(unit.sides, self.said[0]):
            for i, k in enumerate(side.flows):
                v = wishes[k] if ask is None else max(wishes[k], ask[0][i])
                values[k] = min(limits[k], v if offer is None else min(v, offer[0][i]))

    def settle(self, limits, wishes, values, requests, amounts, legs, factors):
        """Change `values` to the state of the block, given the values of the flows that others set.

        Each unit answers in turn, from the limits and the wishes that the other units leave to its members, until
        no answer moves. In a block of one unit the first answer is the state."""
        if len(self.units) == 1 and self.whole:
            self.settle_one(limits, wishes, values, requests, amounts, factors)
            return
        self.said = [None] * len(self.units)
        boxes, weights, scales = {}, [], []  # {flow: [offer, ask] of each of its units}
        for unit in self.units:
            w = [side.weights(requests) for side in unit.sides]
            weights.append([side.shared(v, factors) for v, side in zip(w, unit.sides)])
            scales.append(
                [[a if leg else 1.0 for a, leg in zip(v, side.legs)] for v, side in zip(w, unit.sides)]
            )
        mine = []
        for unit in self.units:
            mine.append([[[INF, 0.0] for _ in side.flows] for side in unit.sides])
            for side, own in zip(unit.sides, mine[-1]):
                for k, box in zip(side.flows, own):
                    boxes.setdefault(k, []).append(box)

        def outside(k, box):
            """The limit and the wish of a flow for one unit: its own, with what its other units say."""
            low, want = limits[k], wishes[k]
            for other in boxes[k]:
                if other is not box:
                    low, want = min(low, other[0]), max(want, other[1])
            return low, want

        def respond(n):
            unit, low, want = self.units[n], [], []
            for side, own, scale, sets in zip(unit.sides, mine[n], scales[n], self.mine[n]):
                pairs = [
                    outside(k, box) if m else (values[k], values[k])
                    for k, box, m in zip(side.flows, own, sets)
                ]
                low.append([a * z for (a, _), z in zip(pairs, scale)])
                want.append([b * z if b < INF else INF for (_, b), z in zip(pairs, scale)])
            self.said[n] = unit.answer(low, want, weights[n], amounts)
            for own, scale, pair in zip(mine[n], scales[n], self.said[n]):
                for i, answer in enumerate(pair):
                    none = 0.0 if i else INF
                    for j, box in enumerate(own):
                        box[i] = none if answer is None else answer[0][j] / scale[j] if scale[j] else none

        def settled():
            return [
                min(*(b[0] for b in boxes[k]), limits[k], max(wishes[k], *(b[1] for b in boxes[k])))
                for k in self.flows
            ]

        order, last, jump, size = list(range(len(self.units))), None, 2, 1e-300
        for turn in range(2 * TURNS):
            if turn == TURNS:  # units that raise each other without end: begin with nothing that comes
                last, jump = None, turn + 2
                for box in (box for own in mine for side in own for box in side):
                    box[:] = 0.0, 0.0
            for n in order if turn % 2 == 0 else reversed(order):
                respond(n)
            said = [v for own in mine for side in own for box in side for v in box]
            size = max([size, *(abs(v) for v in said if v < INF)])
            # Where all that is wanted cannot come, a unit can want more in each turn, and this changes nothing.
            more = [
                i == 1 and pair[1] is not None and pair[1][1][0] == FULL
                for own, pairs in zip(mine, self.said)
                for side, pair in zip(own, pairs)
                for _ in side
                for i in (0, 1)
            ]
            still = last and all(
                a == b or abs(a - b) <= 1e-14 * size or (free and a > b)
                for a, b, free in zip(said, last, more)
            )
            if len(order) == 1 or still:
                found = dict(zip(self.flows, settled()))
                if self.proof in (NETWORK, SIGNS) and not self.alone(
                    limits, wishes, found, values, weights, scales, mine, amounts
                ):
                    raise Unproved('a state that is not alone')
                for k, v in found.items():
                    values[k] = v
                return
            last = said
            if turn == jump:
                jump = turn + 3
                self.jump(limits, wishes, values, weights, scales, mine, amounts)
        raise Unproved('responses that do not settle')

    def sources(self, limits, wishes, weights, scales, mine):
        """For each flow the ways to set its value: {flow: ((value, how) of each limit, the same of each wish)}. A way
        is None for the flow's own amount, else (unit, side, place, 0 for an offer and 1 for an ask)."""
        found = {k: ([(limits[k], None)], [(wishes[k], None)]) for k in self.flows}
        for n, unit in enumerate(self.units):
            for h, side in enumerate(unit.sides):
                for i, k in enumerate(side.flows):
                    if k in found:
                        offer, ask = mine[n][h][i]
                        if offer < INF:
                            found[k][0].append((offer, (n, h, i, 0)))
                        if ask > 0:
                            found[k][1].append((ask, (n, h, i, 1)))
        return found

    def follows(self, how, weights, scales):
        """(the unit whose level the way `how` follows, the rate of the flow at level 0, its slope); None and zeros
        where it holds while the level moves."""
        if how is not None:
            n, h, i, which = how
            kind, tier, _ = self.said[n][h][which][1]
            w, scale = weights[n][h][i], scales[n][h][i]
            if kind != FULL and self.units[n].sides[h].tier[i] == tier and scale:
                return (n, 0.0, w / scale) if kind == OWN else (n, w / scale, 1.0 / scale)
        return None, 0.0, 0.0

    def balances(self, shapes, values, scales, amounts):
        """The balances `J level = b` of the units that `shapes` ({flow: as `follows`, or its value}) name, and
        these units. The row of a unit has the sign that makes the flows of the side that it sets positive; None
        where it sets flows of both sides."""
        side_of = {}
        for k, (n, _, _) in shapes.items():
            if n is not None:
                h = next(h for h, side in enumerate(self.units[n].sides) if k in side.flows)
                if side_of.setdefault(n, h) != h:
                    return None
        row = {n: r for r, n in enumerate(side_of)}
        J, b = np.zeros((len(row), len(row))), np.zeros(len(row))
        for n, r in row.items():
            unit = self.units[n]
            if unit.place is not None:
                b[r] = amounts[unit.place]
            for h, side in enumerate(unit.sides):
                sign = 1.0 if h == side_of[n] else -1.0
                for i, k in enumerate(side.flows):
                    of, at, slope = shapes.get(k, (None, values[k], 0.0))
                    b[r] -= sign * scales[n][h][i] * at
                    if of is not None:
                        J[r, row[of]] += sign * scales[n][h][i] * slope
        return J, b, row

    def jump(self, limits, wishes, values, weights, scales, mine, amounts):
        """Solve the levels of the units together, while each flow keeps what sets it now, and change what the
        units say to that of these levels. The next answers show whether it is the state."""
        shapes, which = {}, {}
        for k, (lows, wants) in self.sources(limits, wishes, weights, scales, mine).items():
            low, want = min(lows, key=lambda pair: pair[0]), max(wants, key=lambda pair: pair[0])
            v, how = low if low[0] < want[0] else want
            shapes[k] = self.follows(how, weights, scales) if v < INF else (None, 0.0, 0.0)
            if shapes[k][0] is None:
                shapes[k] = None, v, 0.0
            else:
                which[how[0]] = how[1], how[3]
        found = self.balances(shapes, values, scales, amounts)
        if found is None or len(found[2]) < 2 or not np.isfinite(found[1]).all():
            return
        try:
            levels = np.linalg.solve(*found[:2]).tolist()
        except np.linalg.LinAlgError:
            return
        if not all(0 <= level < INF for level in levels):
            return
        for n, r in found[2].items():
            h, q = which[n]
            kind, tier, _ = self.said[n][h][q][1]
            side = self.units[n].sides[h]
            for i, box in enumerate(mine[n][h]):
                w, scale = weights[n][h][i], scales[n][h][i]
                if side.tier[i] == tier and scale:
                    box[q] = (levels[r] * w if kind == OWN else w + levels[r]) / scale

    def alone(self, limits, wishes, found, values, weights, scales, mine, amounts):
        """Whether the state `found` ({flow: value}) is alone near itself: the levels have an inverse, and have one
        for each other way to set a flow whose value is a tie. A unit that sets nothing and whose sum is just its
        supply or its target is such a way too, for all of its flows."""
        shapes, capped = {}, set()  # `capped`: the flows whose value is at a limit
        for k, (lows, wants) in self.sources(limits, wishes, weights, scales, mine).items():
            v = found[k]
            if min(u for u, _ in lows) <= v * (1 + NEAR):
                capped.add(k)
            above = max(u for u, _ in wants) >= v * (1 - NEAR)
            shapes[k] = [
                self.follows(how, weights, scales)
                for ways, holds in ((lows, True), (wants, above))
                for u, how in ways
                if holds and abs(u - v) <= NEAR * abs(v)
            ]
        for n, unit in enumerate(self.units):
            for side, pair in zip(unit.sides, self.said[n]):
                for answer in pair:
                    kind, tier, level = (FULL, 0, 0.0) if answer is None else answer[1]
                    if kind == OWN and level > 0 and any(map(divided, side.tiers[tier : tier + 1])):
                        continue  # the arm says how long each member can carry its share
                    if (kind == OWN and not (NEAR if tier else NOTHING) <= level <= 1 - NEAR) or (
                        kind == EXCESS
                        and level <= NEAR * max(abs(found.get(k, values[k])) for k in side.flows)
                    ):
                        return False  # between two tiers, or nothing comes
            full = any(pair[1] is not None and pair[1][1][0] == FULL for pair in self.said[n])
            if full and unit.place is None and not any(pair[0] for pair in self.said[n]):
                return False  # all that is wanted comes, so the raise is between its end and its limits
            if full and unit.place is not None:
                there = sum(found.get(k, values[k]) * a for k, a in zip(unit.sides[0].flows, scales[n][0]))
                if there >= amounts[unit.place] * (1 - NEAR):
                    return False
            if any(answer is not None for pair in self.said[n] for answer in pair):
                continue
            rates = [
                [found.get(k, values[k]) * scale for k, scale in zip(side.flows, row)]
                for side, row in zip(unit.sides, scales[n])
            ]
            sums = [sum(row) for row in rates]
            other = amounts[unit.place] if unit.place is not None else sums[1]
            if abs(sums[0] - other) > NEAR * max(sums[0], other):
                continue
            return False  # the others just meet its sum: with it in their place, the shares can be others
        alone = {ways[0][0] for ways in shapes.values() if len({n for n, _, _ in ways}) == 1}
        for n, pairs in enumerate(self.said):
            if n not in alone and any(a is not None and a[1][0] != FULL for pair in pairs for a in pair):
                return False  # another unit says just the same for each flow that this one sets
        for unit, pairs in zip(self.units, self.said):
            for side, (_, ask) in zip(unit.sides, pairs):
                if ask is not None and ask[1][0] == EXCESS:
                    tier = side.tiers[ask[1][1]]
                    if capped.issuperset(side.flows[i] for i in tier):
                        return False  # the raise meets its target with all that this tier has
        ways = {k: list(dict.fromkeys((n, slope) for n, _, slope in each)) for k, each in shapes.items()}
        if math.prod(len(each) for each in ways.values()) > TIED:
            return False
        for chosen in product(*ways.values()):
            each = self.balances(
                {k: (n, 0.0, slope) for k, (n, slope) in zip(ways, chosen)}, values, scales, amounts
            )
            if each is not None and len(each[0]):
                size = np.diag(each[0])
                if (size <= 0).any() or np.linalg.det(each[0] / size) < REGULAR:
                    return False
        return True


class Island:
    """Points that share flows, as far as they reach: its `flows` and connections `js`, the `ends` that bind, and its
    blocks, each after those that set the flows that it reads. The island keeps the last answer that it gave."""

    __slots__ = ('answer', 'asked', 'blocks', 'flows', 'inputs', 'js', 'tight')

    def __init__(self, tight, asked, flows, js, blocks):
        self.tight, self.asked, self.flows, self.js, self.blocks = tight, asked, flows, js, blocks
        self.inputs, self.answer = None, None

    def settle(self, limits, wishes, values, requests, offered, wanted, legs, factors):
        """Change `values` to the state of the island; False where a block has no proof."""
        inputs = (
            [limits[k] for k in self.flows],
            [wishes[k] for k in self.flows],
            [requests[j] for j in self.js],
            [offered[e] for e in self.tight],
            [wanted[e] for e in self.asked],
            [factors[j] for j in self.js if j in factors],
        )
        if inputs != self.inputs:
            self.inputs = None
            amounts = {(*e, True): offered[e] for e in self.tight}
            amounts.update(((*e, False), wanted[e]) for e in self.asked)
            for block in self.blocks:
                if block.proof is None or any(formed(form, requests) < 0 for form in block.forms):
                    return False
                block.settle(limits, wishes, values, requests, amounts, legs, factors)
            self.inputs, self.answer = inputs, [values[k] for k in self.flows]
            return True
        for k, v in zip(self.flows, self.answer):
            values[k] = v
        return True


class State:
    """The state of a set, with what its arm needs (`arms.py`): the value of each flow, the direction of each
    connection that carries (`carries`), how many of them each point has (`count`), the flows that a stock with no
    other side holds at zero (`idle`), the way of each route and the bounds and the forms that show it (`Sharing.ways`), and the islands of the points that bind (None: from the exact search)."""

    __slots__ = ('bounds', 'carries', 'count', 'forms', 'idle', 'islands', 'values', 'ways')

    def __init__(self, values, carries=None, count=None, idle=(), islands=None, ways=(), bounds=(), forms=()):
        self.values, self.carries, self.count, self.idle, self.islands = values, carries, count, idle, islands
        self.ways, self.bounds, self.forms = ways, bounds, forms


class Part:
    """Some flows of a set that no point that can bind joins to the others, with a sharing of their own."""

    def __init__(self, whole, flows):
        self.whole, self.flows = whole, flows
        self.connections = [j for k in flows for j in whole.connections[k]]
        number = {j: n for n, j in enumerate(self.connections)}
        self.stocks = {e for j in self.connections for e in (whole.source[j], whole.sink[j])}
        ends = {e for j in self.connections for e in whole.meets(j)}
        self.outside = {e: [j for j in whole.at[e] if j not in number] for e in ends}
        self.sharing = Sharing(
            [whole.names[k] for k in flows],
            whole.stocks,
            [whole.kinds[k] for k in flows],
            [[number[j] for j in whole.connections[k]] for k in flows],
            [whole.source[j] for j in self.connections],
            [whole.sink[j] for j in self.connections],
            {
                e: [mine for tier in whole.tiers[e] if (mine := [number[j] for j in tier if j in number])]
                for e in ends
                if e in whole.tiers
            },
        )
        self.sharing.notes = whole.notes

    def solve(self, requests, capacities, limits, wants, lower, upper):
        """The values of the flows. The capacity of an endpoint counts where no other flow can carry there: with
        others, it is not one of the points that can bind."""
        rooms = {
            e: limits[e]
            for e, others in self.outside.items()
            if e in limits and not any(capacities[j] > 0 for j in others)
        }
        rooms.update((e, 0.0) for e in self.outside if e in limits and limits[e] <= 0)
        before = self.sharing.searches
        found = self.sharing.fresh(
            [requests[j] for j in self.connections],
            [capacities[j] for j in self.connections],
            rooms,
            {e: wants[e] for e in self.outside if e in wants},
            [s for s in sorted(self.stocks) if s in lower],
            [s for s in sorted(self.stocks) if s in upper],
        )
        self.whole.searches += self.sharing.searches - before
        return found.values


class Sharing:
    """Rule E of a set of flows. `kinds` gives the kind of each flow and `connections` its connections; `source`
    and `sink` give the stock at each end of a connection (-1 for none), and `tiers` the tiers of each endpoint that
    ranks, as lists of connections."""

    def __init__(self, names, stocks, kinds, connections, source, sink, tiers):
        self.names, self.stocks, self.kinds, self.connections = names, stocks, kinds, connections
        self.source, self.sink, self.tiers = source, sink, tiers
        self.owner = [0] * len(source)
        for k, js in enumerate(connections):
            for j in js:
                self.owner[j] = k
        self.ranks, self.factors = (
            [],
            {},
        )  # the ties of keys that move; what their shares make of the requests
        self.legs = [kind == LEGS for kind in kinds]
        self.legged = any(self.legs)
        self.routes = [k for k, kind in enumerate(kinds) if kind == ROUTE]
        self.at = {}  # {(side, stock): the connections there}
        for j, ends in enumerate(zip(source, sink)):
            for side, e in enumerate(ends):
                if e >= 0:
                    self.at.setdefault((side, e), []).append(j)
        self.points = {e: p for p, e in enumerate(self.at)}
        ends = [[] for _ in source]
        for e, js in self.at.items():
            for j in js:
                ends[j].append(self.points[e])
        self.ends = [tuple(mine) for mine in ends]  # of each connection, the numbers of its points
        self.plans, self.islands, self.proofs, self.units, self.network = {}, {}, {}, {}, None
        self.solved, self.searches, self.notes = 0, 0, []
        self.before, self.coupled, self.parts = None, None, {}  # the last settings, bounds and state

    def rank(self, tiers):
        """The endpoints have other tiers from now on."""
        if tiers != self.tiers:
            self.tiers, self.plans, self.islands, self.proofs, self.network = tiers, {}, {}, {}, None
            self.units = {}
            self.before, self.parts = None, {}
            self.ranks = [rank for ranks in tiers.values() for rank in ranks if rank.__class__ is Rank]

    def corner(self, number):
        """The ties of ranks are at a corner of the rests from now on (`rests.py`)."""
        for rank in self.ranks:
            rank.corner = number

    def shares(self, requests):
        """{connection: the factor of its request}, where the shares of a rest divide what an end has."""
        found = {}
        for rank in self.ranks:
            if rank.divides:
                found.update(rank.factors(requests))
        return found

    def solve(self, requests, capacities, limits, wants, lower, upper, whole=False):
        """The `State`: the value of each flow is a rate (signed for a route), or a served fraction.

        `limits` and `wants` give the capacity and the request of each endpoint that has one ({(side, stock):
        amount}), `lower` and `upper` the stocks on each bound. The state is that of the rule: one that a proof
        shows to be the only one, or that of the exact search. `whole`: with all that an arm needs."""
        settings, bounds = (requests, capacities, limits, wants), ({*lower}, {*upper})
        self.factors = self.shares(requests) if self.ranks else {}
        if self.before is not None and self.before[0] == settings and not whole and not self.ranks:
            found = self.again(*settings, *bounds)
        else:
            self.coupled = None
            found = self.fresh(*settings, lower, upper)
        self.before = settings, bounds, found
        return found

    def again(self, requests, capacities, limits, wants, lower, upper):
        """The state where only the bounds changed since the last one, at a few stocks as a rule: only the flows
        change that these reach through the points that can bind. The others keep their values."""
        _, bounds, last = self.before
        moved = (lower ^ bounds[0]) | (upper ^ bounds[1])
        if not moved:
            return last
        flows = self.reached(
            moved, requests, capacities, limits, wants, lower | upper | bounds[0] | bounds[1]
        )
        if 2 * len(flows) > len(self.kinds):
            return self.fresh(requests, capacities, limits, wants, sorted(lower), sorted(upper))
        flows = tuple(sorted(flows))
        part = self.parts.get(flows)
        if part is None:
            if len(self.parts) > KEPT:
                self.parts.clear()
            part = self.parts[flows] = Part(self, flows)
        self.solved += 1
        values = last.values.copy()
        found = part.solve(requests, capacities, limits, wants, lower, upper)
        for k, v in zip(flows, found):
            values[k] = v
        return State(values)

    def reached(self, moved, requests, capacities, limits, wants, bound):
        """The flows that stocks reach through the points that can bind: the stocks on a bound, the endpoints that
        ask, and those whose capacity is below what their connections can carry."""
        if self.coupled is None:
            self.coupled = {
                e for e, v in limits.items() if e in self.at and sum(capacities[j] for j in self.at[e]) > v
            }
            self.coupled.update(e for e, v in wants.items() if v > 0 and e in self.at)
        found, seen = {}, {*moved}
        waiting = [(side, s) for s in moved for side in (0, 1)]
        while waiting:
            for j in self.at.get(waiting.pop(), ()):
                k = self.owner[j]
                if k in found:
                    continue
                found[k] = None
                for i in self.connections[k]:
                    for e in self.meets(i):
                        if e in self.coupled and e not in seen:
                            seen.add(e)
                            waiting.append(e)
                        if e[1] in bound and e[1] not in seen:
                            seen.add(e[1])
                            waiting += [(0, e[1]), (1, e[1])]
        return found

    def fresh(self, requests, capacities, limits, wants, lower, upper):
        """The state from the start."""
        amounts = capacities, limits, wants, lower, upper
        ways = ((), (), None, ())
        if self.routes or lower or upper:
            ways = self.ways(requests, *amounts)
        if ways is not None:
            try:
                found = self.local(requests, *amounts, ways)
            except Unproved:
                found = None
            if found is not None:
                self.told(found, requests)
                return found
        if self.factors:
            raise NotCovered('a tie of moving keys in a sharing without a proof of one state')
        return self.supposed(State(self.searched(requests, *amounts)), requests, capacities)

    def told(self, state, requests):
        """Note what the units of a state say of the ranks (`Rank`)."""
        if not self.ranks:
            return
        found = {}
        for island in state.islands:
            for block in island.blocks:
                for unit, pairs in zip(block.units, block.said):
                    for h, (side, pair) in enumerate(zip(unit.sides, pairs)):
                        end = (h, unit.stock) if unit.place is None else unit.place[:2]
                        found.setdefault(end, []).append((side, pair))
        for rank in self.ranks:
            corner = rank.corner
            rank.binds.pop(corner, None)
            rank.levels.pop(corner, None)
            for side, (offer, ask) in found.get(rank.end, ()):
                for answer, kind in ((offer, OWN), (ask, EXCESS)):
                    if answer is None or answer[1][0] != kind:
                        continue
                    tier = side.tiers[answer[1][1]]
                    if tier.__class__ is not Tier or tier.rank is not rank:
                        continue
                    if kind == EXCESS:
                        rank.raised = True
                        continue
                    weights = side.weights(requests)
                    rank.binds[corner] = sum(
                        abs(state.values[side.flows[i]]) * (weights[i] if side.legs[i] else 1.0) for i in tier
                    )
                    rank.levels[corner] = min(answer[1][2], rank.levels.get(corner, INF))

    def supposed(self, state, requests, capacities):
        """A state of the exact search, which says of a rank only what its members carry."""
        for rank in self.ranks:
            corner, rates = rank.corner, {}
            for j in rank.js:
                k = self.owner[j]
                way = -1.0 if self.connections[k][0] != j and not self.legs[k] else 1.0
                rates[j] = state.values[k] * requests[j] if self.legs[k] else max(state.values[k] * way, 0.0)
            rank.most[corner] = {j: min(requests[j], capacities[j]) for j in rank.js}
            rank.binds.pop(corner, None)
            if 0 < sum(rates.values()) < sum(rank.most[corner].values()) * (1 - 1e-12):
                rank.binds[corner] = sum(rates.values())
        return state

    def live(self, requests, capacities, limits, lower, upper):
        """Whether each connection can carry by what is closed, and the forms that this needs. Nothing comes out of an empty stock that nothing
        fills, or goes into a full one that nothing drains, with all that follows for the others. Each connection
        of a route counts for itself.

        **A circle.** Of a set of empty stocks that only fill each other, nothing flows out in all. So where one of
        them has an outflow out of the set that would get a part of what comes, nothing comes there (and the same
        for full stocks that only drain into each other)."""
        at, owner, kinds, connections = self.at, self.owner, self.kinds, self.connections
        found, forms = [], {}
        for j, c in enumerate(capacities):
            flows = c > 0 and all(limits.get(e, 1.0) > 0 for e in self.meets(j))
            found.append(flows and (requests[j] > 0 or not self.legs[owner[j]]))
        ends = (self.source, self.sink)

        def others(side, s, k):
            """Whether another flow can carry at an endpoint, or more of the same one than at the other side."""
            net = []
            for i in at.get((side, s), ()):
                if found[i] and self.source[i] != self.sink[i]:
                    if owner[i] != k:
                        return True
                    if kinds[k] == LEGS:
                        net.append((-1, (i,)))
            if not net:
                return False
            net += [(1, (i,)) for i in at.get((1 - side, s), ()) if owner[i] == k]
            if formed(net, requests) <= 0:
                return True
            forms[tuple(net)] = None
            return False

        def possible(j):
            a, b, k = self.source[j], self.sink[j], owner[j]
            if a == b and a >= 0:
                return True
            if (a in lower and not others(1, a, k)) or (b in upper and not others(0, b, k)):
                return False
            if kinds[k] == LEGS:
                return all(found[i] for i in connections[k] if requests[i] > 0)
            return (
                kinds[k] != ROUTE
                or requests[j] > 0
                or (a in upper and others(1, a, k))
                or (b in lower and others(0, b, k))
            )

        waiting = [j for j, flows in enumerate(found) if flows]
        while waiting:
            while waiting:
                j = waiting.pop()
                if found[j] and not possible(j):
                    found[j] = False
                    waiting += [i for i in connections[owner[j]] if found[i]]
                    for s in (self.source[j], self.sink[j]):
                        waiting += [i for side in (0, 1) for i in at.get((side, s), ()) if found[i]]
            for side, bound in ((0, lower), (1, upper)):
                circle, needs = self.circles(side, bound, found, requests)
                for s in circle:
                    for i in self._others(side, s):
                        if found[i] and self._shares(
                            side, s, i, found, requests, limits, bound, (lower, upper)
                        ):
                            for n in self._others(1 - side, s):  # nothing comes there
                                waiting += [m for m in connections[owner[n]] if found[m] and m != n]
                                if found[n]:
                                    found[n] = False
                                    far = ends[side][n]
                                    waiting += [m for q in (0, 1) for m in at.get((q, far), ()) if found[m]]
                            waiting += [n for n in at.get((side, s), ()) if found[n]]
                            forms.update(dict.fromkeys(needs))
                            break
        return found, tuple(forms)

    def _others(self, side, s):
        """The connections of an endpoint that do not lead back to the same stock."""
        return [j for j in self.at.get((side, s), ()) if self.source[j] != self.sink[j]]

    def circles(self, side, bound, found, requests):
        """The stocks on a bound that get only from each other (for the side 1: that give only to each other), and
        the forms that this needs."""
        far = self.source if side == 0 else self.sink
        ends = {s: [j for j in self._others(1 - side, s) if found[j]] for s in bound}
        inside, forms = {s for s, js in ends.items() if js}, {}
        waiting = [
            s for s in inside if any(far[j] not in inside and not self.legs[self.owner[j]] for j in ends[s])
        ]
        if self.legged:  # a flow that both draws and gives at a stock can carry with no net rate there
            for s in inside:
                both = [{self.owner[j] for j in self.at.get((n, s), ())} for n in (0, 1)]
                if any(self.legs[k] for k in both[0] & both[1]):
                    waiting.append(s)
        while inside:
            while waiting:
                s = waiting.pop()
                if s in inside:
                    inside.discard(s)
                    waiting += [
                        e
                        for j in self._others(side, s)
                        if (e := (self.source, self.sink)[1 - side][j]) in inside
                    ]
            if not self.legged:
                break
            forms.clear()
            waiting = [
                s
                for s in inside
                if any(
                    far[j] not in inside and not self._brings(side, j, inside, requests, forms)
                    for j in ends[s]
                )
            ]
            if not waiting:
                break
        return inside, forms.values()

    def _brings(self, side, j, inside, requests, forms):
        """Whether the flow of a connection takes at least as much from the stocks of a circle as it brings to them;
        the difference goes to `forms`."""
        k = self.owner[j]
        if not self.legs[k]:
            return False
        near, far = (self.source, self.sink) if side == 0 else (self.sink, self.source)
        form = [(1, (i,)) for i in self.connections[k] if near[i] in inside]
        form += [(-1, (i,)) for i in self.connections[k] if far[i] in inside]
        forms[k] = tuple(form)
        return formed(form, requests) >= 0

    def _shares(self, side, s, j, found, requests, limits, bound, bounds):
        """Whether a connection takes a part of all that comes to a stock of a circle, out of the circle."""
        near, far = (self.source, self.sink) if side == 0 else (self.sink, self.source)
        k = self.owner[j]
        if near[j] != s or self.kinds[k] != DIRECTED or requests[j] <= 0:
            return False
        if far[j] in bound or far[j] in bounds[1 - side] or (1 - side, far[j]) in limits:
            return False  # its other end can hold it back
        first = self.tiers.get((side, s))
        return first is None or j in first[0]

    def ways(self, requests, capacities, limits, wants, lower, upper):
        """(the direction in which each route can go (1 forward), the bounds that this needs, whether each connection
        can carry, the forms that this needs), or None where a route can go both ways.

        A route goes the way that its request asks. A stock on its upper bound pushes a route out of it where
        something else fills the stock, and one on its lower bound pulls a route into it where something else
        drains it. So a route has one way, whatever the state is, where nothing asks it to go the other way, or
        nothing can come that way (`live`).

        A bound (stock, side, the flows) says more: a push asks for what comes in, so it raises nothing where the
        others can bring no more than what the others take away in any state (and a pull the other way round)."""
        lower, upper, owner = {*lower}, {*upper}, self.owner
        open_, forms = self.live(requests, capacities, limits, lower, upper)

        def others(side, s, k):
            return any(open_[i] and owner[i] != k for i in self.at.get((side, s), ()))

        found, bounds = [], []
        for k in self.routes:
            one, two = self.connections[k]
            if open_[one] and open_[two]:
                j = one if requests[one] <= 0 else two  # the way that its request does not ask
                a, b = self.source[j], self.sink[j]
                mine = []
                if requests[j] > 0:
                    return None
                for side, s, on in ((0, a, upper), (1, b, lower)):
                    if s in on and others(1 - side, s, k):
                        bound = self.bound(
                            side, s, k, open_, requests, capacities, limits, wants, lower, upper
                        )
                        if bound is None:
                            return None
                        mine.append(bound)
                bounds += mine
                found.append(-1 if j == one else 1)
            elif open_[one] or open_[two]:
                found.append(1 if open_[one] else -1)
            else:
                found.append(1 if requests[one] >= requests[two] else -1)
        return found, bounds, open_, forms

    def bound(self, side, s, k, open_, requests, capacities, limits, wants, lower, upper):
        """(the connections whose requests or capacities, as `most` says, bound what comes, the connections whose
        rates bound what goes) where a stock at its bound asks nothing of a route on its side `side`; or None."""
        most, least, total, taken = [], [], 0.0, 0.0
        for i in self.at.get((1 - side, s), ()):
            if open_[i] and self.owner[i] != k:
                far, kind = self.source[i] if side == 0 else self.sink[i], self.kinds[self.owner[i]]
                raised = kind == ROUTE or (
                    kind == DIRECTED
                    and (
                        wants.get((1 - side, s), 0.0) > 0
                        or wants.get((side, far), 0.0) > 0
                        or far in (upper if side == 0 else lower)
                    )
                )
                asks = not raised and requests[i] <= capacities[i]
                total += requests[i] if asks else capacities[i]
                most.append((i, asks))
        for i in self.at.get((side, s), ()):
            if open_[i] and self.owner[i] != k and self.kinds[self.owner[i]] == DIRECTED:
                far = self.sink[i] if side == 0 else self.source[i]
                bound = far >= 0 and ((1 - side, far) in limits or far in (upper if side == 0 else lower))
                if not bound and (side, s) not in limits:
                    taken += min(requests[i], capacities[i])
                    least.append(i)
        return (most, least) if total <= taken else None

    def meets(self, j):
        """The endpoints of a connection."""
        return [(side, e) for side, e in ((0, self.source[j]), (1, self.sink[j])) if e >= 0]

    # ---- the state by its blocks

    def local(self, requests, capacities, limits, wants, lower, upper, found):
        """The state from the blocks where each route goes one way, or None where one of them has no proof."""
        ways, bounds, open_, forms = found
        closed = {self.connections[k][1 if way > 0 else 0] for k, way in zip(self.routes, ways)}
        points = len(self.points)
        count, load, room, least = [0] * points, [0.0] * points, [INF] * points, [0.0] * points
        for amounts, there in ((limits, room), (wants, least)):
            for e, v in amounts.items():
                if e in self.points:
                    there[self.points[e]] = v
        cap, carries, want = list(capacities), [], list(requests)
        for j, (c, ends) in enumerate(zip(capacities, self.ends)):
            flows = c > 0 and j not in closed and (requests[j] > 0 or not self.legs[self.owner[j]])
            for p in ends:
                flows = flows and room[p] > 0
            carries.append(flows)
            if not flows:
                cap[j] = 0.0
                continue
            for p in ends:
                count[p] += 1
                load[p] += c
        for j, ends in enumerate(self.ends):
            if carries[j]:
                for p in ends:
                    if count[p] == 1:  # alone at a point, so what holds for the point holds for it
                        cap[j] = min(cap[j], room[p])
                        want[j] = max(want[j], least[p])
        for rank in self.ranks:
            rank.most[rank.corner] = {j: min(cap[j], want[j]) for j in rank.js}
        for j in self.factors:
            if carries[j]:  # its share gives it its rate, whatever it can carry
                cap[j] = want[j] = INF
                for p in self.ends[j]:
                    load[p] = INF
        most, wish = [], []
        for js, legs in zip(self.connections, self.legs):
            if legs:
                parts = [cap[j] / requests[j] for j in js if requests[j] > 0]
                whole = INF if self.factors and not self.factors.keys().isdisjoint(js) else 1.0
                most.append(min(whole, *parts) if parts else 0.0)
                wish.append(INF)
            else:  # a route has one open connection
                j = js[0] if len(js) == 1 or carries[js[0]] or not carries[js[1]] else js[1]
                most.append(cap[j])
                wish.append(want[j])
        idle = set()
        if open_ is not None:
            idle.update(self.owner[j] for j, flows in enumerate(carries) if flows and not open_[j])
            for k in idle:
                most[k] = 0.0
        values = [min(a, b) for a, b in zip(most, wish)]
        shared = [(e, p) for e, p in self.points.items() if count[p] > 1]
        tight = tuple(e for e, p in shared if load[p] > room[p])
        asked = tuple(e for e, p in shared if least[p] > 0)
        low = tuple(s for s in lower if (0, s) in self.points and count[self.points[0, s]])
        high = tuple(s for s in upper if (1, s) in self.points and count[self.points[1, s]])
        plan = ()
        if tight or asked or low or high:
            self.solved += 1
            raisable = tuple(b < a for a, b in zip(most, wish))
            lifted = tuple(
                not leg and wish[k] > requests[js[0]]
                for k, (js, leg) in enumerate(zip(self.connections, self.legs))
            )
            signs = tuple(self.signs(requests)) if self.legged else ()
            live = [c and self.owner[j] not in idle for j, c in enumerate(carries)] if idle else carries
            divides = tuple(rank.divides for rank in self.ranks)
            key = tuple(live), tight, asked, low, high, raisable, lifted, signs, divides
            plan = self.plans.get(key)
            if plan is None:
                if len(self.plans) > KEPT:
                    self.plans.clear()
                pattern = live, raisable, lifted, dict.fromkeys(signs)
                plan = self.plans[key] = self.split(requests, tight, asked, low, high, *pattern)
            for island in plan:
                if not island.settle(most, wish, values, requests, limits, wants, self.legs, self.factors):
                    return None
        for k, way in zip(self.routes, ways):
            if way < 0:
                values[k] = -values[k]
        return State(values, carries, count, idle, plan, ways, bounds, forms)

    def single(self, state, requests, limits, wants, lower, upper):
        """The forms that must not be below zero for the set to have one state for all amounts with this structure,
        and not only for those of an instant: each point that could bind is a unit, and each flow without legs can
        be raised. None where nothing shows it."""
        carries, count = state.carries, state.count
        live = [c and self.owner[j] not in state.idle for j, c in enumerate(carries)]
        ends = [
            tuple(
                e for e, v in amounts.items() if e in self.points and count[self.points[e]] > 1 and binds(v)
            )
            for amounts, binds in ((limits, lambda v: v < INF), (wants, lambda v: v > 0))
        ]
        low = tuple(s for s in lower if (0, s) in self.points and count[self.points[0, s]])
        high = tuple(s for s in upper if (1, s) in self.points and count[self.points[1, s]])
        signs = tuple(self.signs(requests)) if self.legged else ()
        lifted = tuple(
            not leg and any(count[p] == 1 and wants.get(e, 0.0) > 0 for j in js for e, p in self.places(j))
            for js, leg in zip(self.connections, self.legs)
        )
        key = tuple(live), *ends, low, high, lifted, signs, tuple(rank.divides for rank in self.ranks)
        if key not in self.proofs:
            raisable = tuple(not leg for leg in self.legs)
            found = self.split(requests, *ends, low, high, live, raisable, lifted, dict.fromkeys(signs))
            blocks = [block for island in found for block in island.blocks]
            proved = all(block.proof is not None for block in blocks)
            self.proofs[key] = [form for block in blocks for form in block.forms] if proved else None
        forms = self.proofs[key]
        return forms if forms is None or all(formed(form, requests) >= 0 for form in forms) else None

    def places(self, j):
        """The endpoints of a connection, each with the number of its point."""
        return [(e, self.points[e]) for e in self.meets(j)]

    def signs(self, requests):
        """The way in which each flow with legs moves each stock that it both draws from and fills."""
        for k, js in enumerate(self.connections):
            if self.legs[k]:
                nets = {}
                for j in js:
                    for sign, s in ((1, self.source[j]), (-1, self.sink[j])):
                        if s >= 0:
                            nets.setdefault(s, []).append((sign, j))
                for s, parts in nets.items():
                    if len({sign for sign, _ in parts}) > 1:
                        yield k, s, sum(sign * requests[j] for sign, j in parts) > 0

    def _tiers(self, end, connections):
        """The places of the members of a point by their tiers; a connection that no tier names is in the last."""
        tiers = self.tiers.get(end, ())
        named = {j: n for n, tier in enumerate(tiers) for j in tier}
        found = {}
        for i, j in enumerate(connections):
            found.setdefault(named.get(j, len(named) + 1), []).append(i)
        return [
            Tier(places, tiers[n], [(connections[i],) for i in places])
            if n < len(tiers) and tiers[n].__class__ is Rank
            else places
            for n, places in sorted(found.items())
        ]

    def split(self, requests, tight, asked, low, high, carries, raisable, lifted, signs):
        """The islands of the points that bind. One whose own part of the pattern was met before is the same."""
        joined, points = UnionFind(), {}
        for n, (ends, sides) in enumerate(((tight, None), (asked, None), (low, (0, 1)), (high, (0, 1)))):
            for e in ends:
                places = [e] if sides is None else [(side, e) for side in sides]
                flows = [self.owner[j] for place in places for j in self.at.get(place, ()) if carries[j]]
                if not flows:
                    continue
                points[n, e] = flows
                for k in flows:
                    joined.join(flows[0], k)
        found = {}
        for (n, e), flows in points.items():
            found.setdefault(joined.find(flows[0]), ([], [], [], []))[n].append(e)
        members = {}
        for k in dict.fromkeys(k for flows in points.values() for k in flows):
            members.setdefault(joined.find(k), []).append(k)
        islands = []
        for root, ends in found.items():
            flows = members[root]
            js = [j for k in flows for j in self.connections[k]]
            key = (
                *map(tuple, ends),
                tuple((k, raisable[k], lifted[k]) for k in flows),
                tuple(carries[j] for j in js),
                tuple(sign for sign in signs if sign[0] in flows) if signs else (),
                tuple(rank.divides for rank in self.ranks),
            )
            island = self.islands.get(key)
            if island is None:
                if len(self.islands) > KEPT + 4 * len(self.at):
                    self.islands.clear()
                blocks = self.plan(requests, carries, *ends, raisable, lifted)
                island = self.islands[key] = Island(ends[0], ends[1], flows, js, blocks)
            islands.append(island)
        return islands

    def unit(self, key, requests):
        """The unit of an endpoint (the endpoint, its connections that carry, whether its capacity binds), or of a
        stock (the stock, those of its two sides, whether it is on its lower and on its upper bound). A unit is the
        same in each block that it is in, so it is kept, but where a request says to which side a flow counts."""
        found = self.units.get(key)
        if found is not None:
            return found
        if len(key) == 3:
            (side, s), js, capacity = key
            tiers = self._tiers((side, s), js)
            flows, places = {}, []  # the connections of a flow in one tier have one fraction: one member
            for tier in tiers:
                mine = {}
                for i in tier:
                    mine.setdefault(self.owner[js[i]], []).append((1, js[i]))
                there = [len(flows) + n for n in range(len(mine))]
                if tier.__class__ is Tier:
                    there = Tier(there, tier.rank, [tuple(j for _, j in parts) for parts in mine.values()])
                places.append(there)
                flows.update(((k, there[0]), parts) for k, parts in mine.items())
            members = Members([(k, parts) for (k, _), parts in flows.items()], places, self.legs)
            found = Unit([members], (side, s, capacity), capacity, stock=s)
        else:
            s, out, into, lower, upper = key
            nets, sides = {}, ([], [])
            for sign, js in ((1, out), (-1, into)):
                for j in js:
                    nets.setdefault(self.owner[j], []).append((sign, j))
            for k, parts in nets.items():
                net = sum(sign * (requests[j] if self.legs[k] else 1.0) for sign, j in parts)
                if net > 0:
                    sides[0].append((k, parts))
                elif net < 0:
                    sides[1].append((k, [(-sign, j) for sign, j in parts]))
            members = [
                Members(
                    side,
                    self._tiers((n, s), [next(j for sign, j in js if sign > 0) for _, js in side]),
                    self.legs,
                )
                for n, side in enumerate(sides)
            ]
            found = Unit(members, None, False, lower, upper, stock=s)
            if any(self.legs[k] and len({sign for sign, _ in parts}) > 1 for k, parts in nets.items()):
                return found
        if len(self.units) > KEPT + 8 * len(self.at):
            self.units.clear()
        self.units[key] = found
        return found

    def plan(self, requests, carries, tight, asked, low, high, raisable, lifted):
        """The blocks of an island, each after those that set the flows that it reads."""
        units = []
        for ends, capacity in ((tight, True), (asked, False)):
            for end in ends:
                js = tuple(j for j in self.at[end] if carries[j])
                if js:
                    units.append(self.unit((end, js, capacity), requests))
        lows, full = {*low}, {*high}
        for s in dict.fromkeys((*low, *high)):
            js = [tuple(j for j in self.at.get((side, s), ()) if carries[j]) for side in (0, 1)]
            units.append(self.unit((s, *js, s in lows, s in full), requests))
        sets, reads = {}, {}  # {flow: the units that can set it}, {flow: the units that read it}
        raises = {}
        for n, unit in enumerate(units):
            for k, limited, raised in unit.touched:
                reads.setdefault(k, set()).add(n)
                if limited or (raised and raisable[k]):
                    sets.setdefault(k, set()).add(n)
                if raised and raisable[k]:
                    raises.setdefault(k, set()).add(n)
        after = [[] for _ in units]
        for k, first in sets.items():
            for a in sorted(first):
                after[a] += [(b, 0) for b in sorted(reads[k]) if b != a]
        blocks = []
        for block in cycles(len(units), after):
            inside, flows = set(block), {}
            for n in sorted(block):
                flows.update((k, None) for k in units[n].flows if sets.get(k, set()) & inside)
            mine = [units[n] for n in sorted(block)]
            proof, forms = self.proved(units, sorted(block), sets, raises, raisable, lifted), ()
            if proof == SIGNS:
                forms = self._signed(units, sorted(block), sets, raises, raisable)
                proof = None if forms is None else SIGNS
            blocks.append(Block(mine, list(flows), proof, forms or ()))
        return blocks

    def proved(self, units, block, sets, raises, raisable, lifted):
        """Why a block has one state (`tree`, `common`, `network`: see the module), None where it can have
        several, and `signs` where only the signs can tell."""
        inside = set(block)
        for n in block:
            unit = units[n]
            if unit.capacity and len(set(unit.sides[0].flows)) < len(unit.sides[0].flows):
                return None  # a flow in two ranks of one endpoint
            if unit.place is None and unit.lower and unit.upper and all(side.flows for side in unit.sides):
                for side in unit.sides:
                    if sum(raisable[k] for k in side.flows) > 1 and any(
                        not self.legs[k] and (raises.get(k, set()) - {n} or lifted[k]) for k in side.flows
                    ):
                        return None  # what the stock asks of a side can be shared in more than one way
        joined = UnionFind()
        if all(
            joined.join(('unit', n), ('flow', k))
            for n in block
            for k in dict.fromkeys(units[n].flows)
            if sets.get(k, set()) & inside
        ):
            return TREE
        if self._common(units, block, sets):
            return COMMON
        flows = {k for n in block for k in units[n].flows if sets.get(k, set()) & inside}
        if not any(self.legs[k] for k in flows) and not self._mixed(units, block):
            return NETWORK
        return SIGNS

    def _mixed(self, units, block):
        """Whether an end of a stock with several tiers has a unit that raises and one that limits its flows."""
        kinds = {}
        for n in block:
            unit = units[n]
            if unit.place is not None:
                side, s, capacity = unit.place
                kinds.setdefault((side, s), set()).add((capacity, 'end', len(unit.sides[0].tiers)))
                continue
            for side, members in enumerate(unit.sides):
                if members.flows:
                    for on, limits in ((unit.lower, side == 0), (unit.upper, side == 1)):
                        if on:
                            kinds.setdefault((side, unit.stock), set()).add(
                                (limits, 'stock', len(members.tiers))
                            )
        return any(
            a[0] and not b[0] and a[1] != b[1] and max(a[2], b[2]) > 1
            for found in kinds.values()
            for a in found
            for b in found
        )

    def _signed(self, units, block, sets, raises, raisable):
        """The forms that must not be below zero, so that no choice of what sets the flows of a block gives the
        levels a determinant below zero; or None where one always does, or there are too many.

        A flow with legs moves several connections at once, each by its own request, so its column is a sum over
        them, and the determinant a sum over the choices of one connection for each: a whole number times the
        requests of these connections. Where some of the numbers are below zero, the sum is a form. Two units at one end that both
        limit, or both raise, do not set flows at the same time: one of them has the least offers (the largest
        asks) for all members. With one tier the same holds for one that limits and one that raises."""
        rows, options = {}, {}
        for n in block:
            unit, row = units[n], {}
            for h, side in enumerate(unit.sides):
                for parts in side.connections:
                    for sign, j in parts:
                        row[j] = row.get(j, 0) + (sign if h == 0 else -sign)
            rows[n], options[n] = row, []
            for h, side in enumerate(unit.sides):
                end = (h, unit.stock) if unit.place is None else unit.place[:2]
                for k in side.flows:
                    if unit.place is not None:
                        kinds = [unit.capacity]
                    else:
                        kinds = [q for q, on in ((h == 0, unit.lower), (h == 1, unit.upper)) if on]
                    for limits in dict.fromkeys(kinds):
                        if limits or (raisable[k] and n in raises.get(k, ())):
                            options[n].append((k, 1 if h == 0 else -1, end, limits, len(side.tiers) > 1))
        batches, total, forms = {}, 0, []
        chosen = [[]]
        for n in block:
            grown = []
            for picks in chosen:
                for option in options[n]:
                    k, _, end, limits, ranked = option
                    if any(k == p[0] or (end == p[2] and (limits == p[3] or not ranked)) for _, p in picks):
                        continue
                    grown.append([*picks, (n, option)])
            chosen += grown
            if len(chosen) > CHOICES:
                return None
        for picks in chosen:
            if len(picks) < 2:
                continue
            mine = [n for n, _ in picks]
            columns = [
                [j for j in self.connections[k] if any(rows[n].get(j) for n in mine)] for _, (k, *_) in picks
            ]
            total += math.prod(map(len, columns))
            if total > CHOICES:
                return None
            matrices, terms = batches.setdefault(len(picks), ([], []))
            for one in product(*columns):
                matrices.append([[sign * rows[n].get(j, 0) for j in one] for n, (_, sign, *_) in picks])
                terms.append((id(picks), tuple(j for j, (_, (k, *_)) in zip(one, picks) if self.legs[k])))
        for matrices, terms in batches.values():
            values, sums = np.rint(np.linalg.det(np.array(matrices, dtype=float))).astype(int), {}
            below = {terms[n][0] for n in np.flatnonzero(values < 0)}
            for (picks, js), d in zip(terms, values.tolist()):
                if d and picks in below:
                    sums.setdefault(picks, []).append((d, js))
            forms += sums.values()
        if any(all(d < 0 for d, _ in form) for form in forms):
            return None
        return list(dict.fromkeys(tuple(sorted(form)) for form in forms))

    def _common(self, units, block, sets):
        """Whether each flow has one level at all of the units of a block that limit it, so that the state is the
        weighted max-min share: no unit raises, and the tiers of the units make one order."""
        inside, sides, met = set(block), [], {}
        for n in block:
            for k in dict.fromkeys(units[n].flows):
                met[k] = met.get(k, 0) + 1
        for n in block:
            unit = units[n]
            if unit.place is not None:
                if not unit.capacity:
                    return False
                sides.append(unit.sides[0])
                continue
            if unit.lower and unit.upper:
                return False
            mine, other = unit.sides if unit.lower else reversed(unit.sides)
            if any(met[k] > 1 and sets.get(k, set()) & inside for k in other.flows):
                return False
            sides.append(mine)
        if any(divided(t) and any(met[side.flows[i]] > 1 for i in t) for side in sides for t in side.tiers):
            return False
        if all(len(side.tiers) == 1 for side in sides):
            return True
        level = UnionFind()
        for side in sides:
            for tier in side.tiers:
                for i in tier:
                    level.join(side.flows[tier[0]], side.flows[i])
        number = {root: n for n, root in enumerate(dict.fromkeys(level.find(k) for k in list(level)))}
        after = [[] for _ in number]
        for side in sides:
            for one, next_one in pairwise(side.tiers):
                a, b = (number[level.find(side.flows[tier[0]])] for tier in (one, next_one))
                after[a].append((b, 0))
        return all(len(c) == 1 and all(b != c[0] for b, _ in after[c[0]]) for c in cycles(len(after), after))

    # ---- the state by the exact search

    def searched(self, requests, capacities, limits, wants, lower, upper):
        """The state of an instant by the rule of the language, from the engine's exact search of all states."""
        self.searches += 1
        count = len(self.stocks)
        end_requests, end_capacities = np.zeros((2, count)), np.full((2, count), INF)
        for (side, s), v in wants.items():
            end_requests[side, s] = v
        for (side, s), v in limits.items():
            end_capacities[side, s] = v
        flags = np.zeros((2, count), dtype=bool)
        flags[0, list(lower)] = flags[1, list(upper)] = True
        asked = network.Asked(
            np.array(requests, float), np.array(capacities, float), end_requests, end_capacities
        )
        instant = network.Instant(self.engine_network(), asked, flags[0], flags[1])
        found = instant.values()
        self.notes += [words for _, words in instant.notes]
        return found.tolist()

    def engine_network(self):
        """The set as the network of the present engine."""
        if self.network is None:
            roles = [
                {DIRECTED: (network.DIRECT,), ROUTE: (network.FORWARD, network.BACKWARD)}.get(
                    kind, (network.LEG,) * len(js)
                )
                for kind, js in zip(self.kinds, self.connections)
            ]
            numbers = {DIRECTED: network.DIRECTED, ROUTE: network.ROUTE, LEGS: network.LEGS}
            zeros = [0] * len(self.source)
            self.network = network.Network(
                self.names,
                self.stocks,
                self.source,
                self.sink,
                self._classes(),
                zeros,
                [0] * len(self.stocks),
                of=self.owner,
                roles=[r for mine in roles for r in mine],
                kinds=[numbers[kind] for kind in self.kinds],
                connections=[f'{self.names[k]}/{j}' for j, k in enumerate(self.owner)],
            )
        return self.network

    def _classes(self):
        """The tiers of each endpoint that ranks, with its other connections last."""
        found = {}
        for (side, s), tiers in self.tiers.items():
            named = {j for tier in tiers for j in tier}
            rest = [j for j, e in enumerate((self.source, self.sink)[side]) if e == s and j not in named]
            found[side, s] = tuple(tuple(tier) for tier in (*tiers, rest) if tier)
        return found
