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
- `network`: its flows are pipes, each out of one endpoint and into one, or meet one of its units only, and at
  no end can one unit raise a flow while another one limits a flow (`_both`). Then the determinant of the levels is
  zero or above for each choice of what sets each flow. **The levels** of the units that bind solve `J level =
  b`, one balance for each unit. `J` is a sum over the flows, so its determinant is a sum over the choices of
  one flow for each unit: a product of weights, times the determinant of a part of the incidence matrix of the
  pipes, in which each row takes the sign that makes its own flow positive. In that part each column has two
  entries of size 1 at most, so it is 1, or 0 where the chosen flows make a cycle. (A stock on a bound and the
  capacity of one of its endpoints have rows whose difference is the row of the other endpoint, so the two
  together are the two ends of the stock.) So the map from the values to their answers, made smaller by any
  part, has one fixed point, by its degree; and in the limit the states of the block are one connected set. A
  state that is alone near itself is the only one (`Block.alone`).
- `signs`: the determinants of all these choices are computed, and none is below zero. This holds for flows with
  legs too: the argument needs the signs only. A leg counts by its request, so a sign can depend on them.

A stock on both bounds can also balance at several states where its two sides want exactly the same (`Unit.torn`).

**A tie of ranks that move** (`Rank`, change 52). Where the shares of a rest divide what an end has among members with
equal keys, each member counts by its request times a factor, in place of its request, up to what it can carry. So
they are a tier as any other: the proofs need no more of the weights than that they are not below zero, but for
`common`, which needs one weight of a flow at all of its units.

A block with no proof goes to the exact search of the engine (`Sharing.searched`), which finds all the states of an
instant and applies the rules of the language for several. A search says nothing about the next instant. So where the
rates move, such a block has no arm (`arms.py`), and the component stops with `NotCovered`.
"""

from __future__ import annotations

import math
from itertools import accumulate, pairwise, product
from operator import itemgetter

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
ROUTES = 3  # the most routes of a set whose two ways are both tried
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

    By the number of a corner: `most`, what each connection can carry; `binds`, what the members get in all, where the
    end cannot give them more; `levels`, what the end then gives for a share of one, `parts`, the part of each
    connection in the share of its entry, and `open`, the connections that carry what their share gives them: the
    others cannot. `raised`: an end asks its members for more. `ladder` is the number of its ladder."""

    __slots__ = (
        'binds', 'block', 'corner', 'end', 'entries', 'js', 'ladder', 'levels', 'most', 'open', 'parts', 'raised',
    )  # fmt: skip

    def __init__(self, ladder, block, end, entries, js):
        self.ladder, self.block, self.end, self.entries, self.js = ladder, block, end, entries, js
        self.clear()

    def clear(self):
        """Forget what the corners say: they are others from now on."""
        self.corner, self.raised = 0, False
        self.binds, self.levels, self.most, self.parts, self.open = {}, {}, {}, {}, {}

    def __iter__(self):
        return iter(self.js)

    def __len__(self):
        return len(self.js)

    @property
    def divides(self):
        """Whether the shares divide what the end has."""
        return self.block.shares is not None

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
        """{connection: what its share gives it at a corner, where it can carry that}, or None where the end gives all
        what they can carry."""
        level = self.levels.get(corner)
        if level is None or self.block.shares is None:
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
    weights of a tier that shares divide only say how: its members want what they would carry."""
    if sum(carried) <= supply:
        return None
    rest, found = supply, [0.0] * len(carried)
    for n, tier in enumerate(tiers):
        whole = divided(tier)
        need = sum(carried[i] if whole else min(weights[i], carried[i]) for i in tier)
        if need <= rest:
            rest -= need
            for i in tier:
                found[i] = INF if whole else weights[i]
            continue
        members = sorted((carried[i] / weights[i], weights[i], carried[i]) for i in tier if weights[i] > 0)
        level, sums = 1.0, list(accumulate(w for _, w, _ in reversed(members)))
        for (at, _, u), total in zip(members, reversed(sums)):
            level = rest / total
            if at >= level:
                break
            rest -= u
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
    """The value of a form: the sum of a number times some requests, with the right sign (its rounding does not depend on
    the order of its terms)."""
    return math.fsum(d * math.prod(requests[j] for j in js) for d, js in form)


def none(*key):
    """The fact that an amount is not above zero (`Sharing.single`)."""
    return ((-1, (key if len(key) > 1 else key[0],)),)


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

    def torn(self, limits, wishes, weights, carried, held=(), asked=()):
        """Whether a stock on both bounds can balance at other states near this one, where it carries `carried`.

        Where its two sides want the same, the pull can raise some flows by what the face takes from others, for each
        amount up to a last one. There each flow of the other side is at its limit, or another unit of the block can hold
        it (`held`). A flow that another unit raises too (`asked`) can want all that it can carry: what the face takes
        from it can keep that unit from its target. In a tier the face leaves each flow at most one amount beyond its
        weight, and the pull gives each at least one amount beyond it."""
        if not (self.lower and self.upper and all(side.flows for side in self.sides)):
            return False
        near = NEAR * max(map(sum, carried))
        for side, low, want, w, v, *there in zip(
            self.sides, limits, wishes, weights, carried, self.sides[::-1], limits[::-1], wishes[::-1]
        ):
            if any(b < a - near and k not in held for a, b, k in zip(there[1], there[2], there[0].flows)):
                continue
            some = [
                dict.fromkeys((min(a, b), a if k in asked else min(a, b)))
                for a, b, k in zip(low, want, side.flows)
            ]
            if math.prod(map(len, some)) > TIED:
                return True
            beyond = [a - b for a, b in zip(v, w)]
            for mine in product(*some):
                if abs(sum(mine) - sum(v)) > near:
                    continue
                for i, k in product(range(len(v)), repeat=2):
                    if (
                        i != k
                        and low[i] > mine[i]
                        and not side.legs[i]
                        and mine[k] > w[k]
                        and side.tier[i] <= side.tier[k]
                        and all(
                            (a <= u + near or (n == side.tier[k] and abs(e - beyond[k]) <= near))
                            and (a >= u - near or (n == side.tier[i] and abs(e - beyond[i]) <= near))
                            for a, u, e, n in zip(mine, v, beyond, side.tier)
                        )
                    ):
                        return True
        return False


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
        if unit.torn(low, want, weights, [[values[k] for k in side.flows] for side in unit.sides]):
            raise Unproved('two sides of a stock that want the same')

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

        def reads(n):
            """The limits and the wishes that a unit reads at each of its sides, in rates."""
            unit, low, want = self.units[n], [], []
            for side, own, scale, sets in zip(unit.sides, mine[n], scales[n], self.mine[n]):
                pairs = [
                    outside(k, box) if m else (values[k], values[k])
                    for k, box, m in zip(side.flows, own, sets)
                ]
                low.append([a * z for (a, _), z in zip(pairs, scale)])
                want.append([b * z if b < INF else INF for (_, b), z in zip(pairs, scale)])
            return low, want

        def respond(n):
            self.said[n] = self.units[n].answer(*reads(n), weights[n], amounts)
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
            if (
                turn == TURNS
            ):  # units that raise each other without end: nothing comes yet, and each wants all
                last, jump = None, turn + 2
                for own, said in zip(mine, self.said):
                    raises = [pair[1] is not None for pair in said]
                    for side, raised in zip(own, raises if any(raises) else ()):
                        for box in side:
                            box[:] = (INF, INF) if raised else (0.0, 0.0)
            for n in order if turn % 2 == 0 else reversed(order):
                respond(n)
            # what the units say, and then the values
            said = [v for own in mine for side in own for box in side for v in box] + settled()
            size = max([size, *(abs(v) for v in said if v < INF)])
            # Where all that is wanted cannot come, a unit can want more in each turn. It changes nothing where the
            # values stay.
            more = [
                i == 1 and pair[1] is not None and pair[1][1][0] == FULL
                for own, pairs in zip(mine, self.said)
                for side, pair in zip(own, pairs)
                for _ in side
                for i in (0, 1)
            ] + [False] * len(self.flows)
            still = last and all(
                a == b or abs(a - b) <= 1e-14 * size or (free and a > b)
                for a, b, free in zip(said, last, more)
            )
            if len(order) == 1 or still:
                found = dict(zip(self.flows, said[-len(self.flows) :]))
                if self.proof in (NETWORK, SIGNS) and not self.alone(
                    limits, wishes, found, values, weights, scales, amounts
                ):
                    raise Unproved('a state that is not alone')
                if any(
                    unit.torn(
                        *reads(n),
                        weights[n],
                        [
                            [found.get(k, values[k]) * z for k, z in zip(side.flows, scale)]
                            for side, scale in zip(unit.sides, scales[n])
                        ],
                        *(
                            {
                                k
                                for other in self.units
                                if other is not unit
                                for k, *does in other.touched
                                if does[i]
                            }
                            for i in (0, 1)
                        ),
                    )
                    for n, unit in enumerate(self.units)
                    if unit.place is None
                ):
                    raise Unproved('two sides of a stock that want the same')
                for k, v in found.items():
                    values[k] = v
                return
            last = said
            if turn == jump:
                jump = turn + 3
                self.jump(limits, wishes, values, weights, scales, mine, amounts)
        raise Unproved('responses that do not settle')

    def sources(self, limits, wishes, scales, said):
        """For each flow the ways to set its value, by what the units say: {flow: ((value, how) of each limit, the same
        of each wish)}. A way is None for the flow's own amount, else (unit, side, place, 0 for an offer and 1 for an
        ask)."""
        found = {k: ([(limits[k], None)], [(wishes[k], None)]) for k in self.flows}
        for n, unit in enumerate(self.units):
            for h, (side, pair) in enumerate(zip(unit.sides, said[n])):
                for which, answer in enumerate(pair):
                    for i, k in enumerate(side.flows) if answer is not None else ():
                        if k in found and scales[n][h][i]:
                            found[k][which].append((answer[0][i] / scales[n][h][i], (n, h, i, which)))
        return found

    def follows(self, how, weights, scales, said):
        """(the unit whose level the way `how` follows, the rate of the flow at level 0, its slope); None and zeros
        where it holds while the level moves."""
        if how is not None:
            n, h, i, which = how
            kind, tier, _ = said[n][h][which][1]
            w, scale = weights[n][h][i], scales[n][h][i]
            if kind != FULL and self.units[n].sides[h].tier[i] == tier and scale and (w or kind == EXCESS):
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
        for k, (lows, wants) in self.sources(limits, wishes, scales, self.said).items():
            low, want = min(lows, key=lambda pair: pair[0]), max(wants, key=lambda pair: pair[0])
            v, how = low if low[0] < want[0] else want
            shapes[k] = self.follows(how, weights, scales, self.said) if v < INF else (None, 0.0, 0.0)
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

    def alone(self, limits, wishes, found, values, weights, scales, amounts):
        """Whether the state `found` ({flow: value}) is alone near itself.

        Another state beside it has the same things that set each value, or others that tie with them here: another tier
        or side at which a unit stops (`beside`), and another limit or wish of a flow. For each choice of them the change
        from the one state to the other solves the balances of the levels with nothing on their right side. So there is
        none where these balances have an inverse for each choice."""
        says, near = self.beside(limits, wishes, found, values, weights, scales, amounts)
        if says is None:
            return False
        count = 0
        for said in product(*(answers.values() for answers in says)):
            ways = {}
            for k, some in self.sources(limits, wishes, scales, said).items():
                v = found[k]
                lows, wants = (
                    [(0.0 if self.same(u, v, how, near, scales) else u - v, how) for u, how in each]
                    for each in some
                )
                least, most = min(u for u, _ in lows), max(u for u, _ in wants)
                if least < 0 or most < 0:
                    break  # these answers do not give the state
                ways[k] = {
                    (n, slope): None
                    for u, how in (*lows, *(wants if most == 0 else ()))
                    if u == 0
                    for n, _, slope in (self.follows(how, weights, scales, said),)
                }
            else:
                for chosen in product(*ways.values()):
                    count += 1
                    if count > TIED:
                        return False
                    shapes = {k: (n, 0.0, slope) for k, (n, slope) in zip(ways, chosen)}
                    balances = self.balances(shapes, values, scales, amounts)
                    if balances is None:
                        return False
                    if len(balances[0]):
                        size = np.diag(balances[0])
                        if (size <= 0).any() or np.linalg.det(balances[0] / size) < REGULAR:
                            return False
        return count > 0

    @staticmethod
    def same(u, v, how, near, scales):
        """Whether what a way gives a flow (`sources`) ties with its value."""
        more = 0.0 if how is None else 2 * near[how[0]] / scales[how[0]][how[1]][how[2]]
        return u == v or abs(u - v) <= NEAR * abs(v) + more

    def beside(self, limits, wishes, found, values, weights, scales, amounts):
        """([{a name: an answer}] of each unit just beside a state, how far each of them can be from that of the state), or
        (None, None) where they are too many. The name says where the unit stops, and how its offers and asks compare with
        the values of the flows.

        A unit can stop elsewhere where there is a little more or less on one of its sides, or where another unit does."""
        meets, near, says = {}, [], [{} for _ in self.units]
        for n, unit in enumerate(self.units):
            rates = [amounts[unit.place]] if unit.place else [0.0]
            for h, side in enumerate(unit.sides):
                rates.append(math.fsum(found.get(k, values[k]) * z for k, z in zip(side.flows, scales[n][h])))
                for i, k in enumerate(side.flows):
                    if self.mine[n][h][i] and scales[n][h][i]:
                        meets.setdefault(k, []).append((n, h, i))
            near.append(
                0.1 * NEAR * (max(rates) or max(map(max, filter(None, weights[n])), default=0.0) or 1.0)
            )

        def reads(n, h, i, k):
            """The (limit, wish) of a flow that a unit can read, in rates there."""
            z, v = scales[n][h][i], found.get(k, values[k])
            if not (self.mine[n][h][i] and z):
                return [(v * z, v * z)]
            pairs = {(limits[k], wishes[k]): None}
            for m, g, j in meets[k]:
                if m != n and says[m]:
                    there = {}
                    for said in says[m].values():
                        offer, ask = (None if a is None else a[0][j] / scales[m][g][j] for a in said[g])
                        ties = [
                            u is not None and self.same(u, v, (m, g, j), near, scales) for u in (offer, ask)
                        ]
                        offer = INF if offer is None else v if ties[0] else offer
                        ask = 0.0 if ask is None else v if ties[1] else ask
                        there.setdefault((round_off(offer), round_off(ask)), (offer, ask))
                    pairs = {(min(a, c), max(b, d)): None for a, b in pairs for c, d in there.values()}
            return [(a * z, b * z if b < INF else INF) for a, b in pairs]

        def note(n, said):
            """Keep an answer, where it lets each flow carry what it has."""
            name = []
            for h, (side, pair) in enumerate(zip(self.units[n].sides, said)):
                for which, answer in enumerate(pair):
                    ties = []
                    for i, k in enumerate(side.flows) if answer else ():
                        v, u, z = found.get(k, values[k]), answer[0][i], scales[n][h][i]
                        tie = not z or self.same(u / z, v, (n, h, i), near, scales)
                        ties.append(0 if tie else 1 if u > v * z else -1)
                    if not which and -1 in ties:
                        return
                    name.append(answer and (answer[1][:2], tuple(ties)))
            says[n].setdefault(tuple(name), said)

        waiting = dict.fromkeys(range(len(self.units)))
        for n, said in enumerate(self.said):
            note(n, said)
        while waiting:
            n = next(iter(waiting))
            del waiting[n]
            unit, before = self.units[n], len(says[n])
            sides = [
                [reads(n, h, i, k) for i, k in enumerate(side.flows)] for h, side in enumerate(unit.sides)
            ]
            if math.prod(len(pairs) for side in sides for pairs in side) > TIED:
                return None, None
            more = [(0, 0.0)]
            if not any(
                divided(tier) for side in unit.sides for tier in side.tiers
            ):  # the arm says how long it is so
                more += [(h, up) for h in range(len(sides)) for up in (near[n], -near[n])]
            for pairs in product(*(pairs for side in sides for pairs in side)):
                each = iter(pairs)
                rows = [[next(each) for _ in side] for side in sides]
                for h, up in more:
                    low, want = (
                        [
                            [max(pair[q] + up / len(row), 0.0) if side == h else pair[q] for pair in row]
                            for side, row in enumerate(rows)
                        ]
                        for q in (0, 1)
                    )
                    note(n, unit.answer(low, want, weights[n], amounts))
            if len(says[n]) > before:
                waiting.update((m, None) for k in unit.flows for m, _, _ in meets.get(k, ()) if m != n)
        if math.prod(map(len, says)) > TIED:
            return None, None
        return says, near


def round_off(v):
    """A number without its last digits, so that two that differ by a tie are the same key in most cases."""
    return v if not 0 < v < INF else float(f'{v:.7g}')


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
    """The state of a set, with what its arm needs (`arms.py`): the value of each flow, whether each connection can
    carry (`carries`), how many of them each point has (`count`), the flows that a stock with no other side holds at
    zero (`idle`), the way of each route and the facts that show both (`Sharing.ways`), and the islands of the points
    that bind (None: the exact search gave the state, or a change of the state before). `own` is what the units share:
    the limit and the wish of each flow, and the ends that bind. `turns`: the flows that could go the other way, and
    what gives the state for each choice of their ways, first the one of this state."""

    __slots__ = ('carries', 'count', 'facts', 'idle', 'islands', 'own', 'turns', 'values', 'ways')

    def __init__(self, values, carries=None, count=None, idle=(), islands=None, ways=(), facts=(), own=None):
        self.values, self.carries, self.count, self.idle, self.islands = values, carries, count, idle, islands
        self.ways, self.facts, self.own, self.turns = ways, facts, own, ((), ())


class Web:
    """The units of a state, each with what it says to its flows. Where a few stocks get other bounds, a unit answers
    again only where something that it reads has changed: the work follows what the change moves, and not the size of
    the set.

    **Why it finds the state.** Where no answer changes any more, each flow agrees with all of its units, so this is a
    state of the rule. As far as the changed stocks reach, the units and their flows make no cycle (`tree`), so it is the
    only one, whatever the units said before. Where there is a cycle, or a route, which can turn, the state is found
    from the start.

    The name of a unit is (its stock,), or its endpoint and whether its capacity binds. `says` holds for each flow what
    each of its units says: [the most that it offers, the least that it asks for], as values of the flow. `waiting` are
    the units to ask, and `touched` the flows whose values can be others."""

    def __init__(self, sharing, state, settings, lower, upper):
        self.requests, _, limits, wants = settings
        self.limits, self.wishes, tight, asked = state.own
        self.carries, self.values = state.carries, state.values.copy()
        self.amounts = {(*e, on): v for ends, on in ((limits, True), (wants, False)) for e, v in ends.items()}
        self.units, self.says, self.waiting, self.touched = {}, {}, {}, {}
        said = {
            unit.place or (unit.stock,): (unit.flows, answers)
            for island in state.islands
            for block in island.blocks
            for unit, answers in zip(block.units, block.said)
        }
        for ends, on in ((tight, True), (asked, False)):
            for e in ends:
                js = tuple(j for j in sharing.at[e] if self.carries[j])
                self.enter(sharing.unit((e, js, on), self.requests), said.get((*e, on)))
        for s in sorted(lower | upper):
            self.hold(sharing, s, (s in lower) | (s in upper) << 1, said.get((s,)))

    def hold(self, sharing, s, h, said=None):
        """Stock s is held on the bounds h."""
        js = [tuple(j for j in sharing.at.get((side, s), ()) if self.carries[j]) for side in (0, 1)]
        self.enter(sharing.unit((s, *js, bool(h & 1), bool(h & 2)), self.requests), said)

    def enter(self, unit, said):
        """A unit joins, with (its flows, what it said to them) or None. One that says nothing yet is asked."""
        name = unit.place or (unit.stock,)
        weights = [side.weights(self.requests) for side in unit.sides]
        self.units[name] = unit, weights
        for k in unit.flows:
            self.says.setdefault(k, {})[name] = [INF, 0.0]
        if said is not None and said[0] == unit.flows:
            self.say(name, said[1])
        else:
            self.waiting[name] = None
            self.touched.update(dict.fromkeys(unit.flows))

    def say(self, name, answers):
        """Note what a unit says; the flows to which it says something else than before."""
        unit, weights = self.units[name]
        turned = []
        for side, mine, (offer, ask) in zip(unit.sides, weights, answers):
            for i, (k, w, leg) in enumerate(zip(side.flows, mine, side.legs)):
                a = w if leg else 1.0
                new = [offer[0][i] / a if offer and a else INF, ask[0][i] / a if ask and a else 0.0]
                if new != self.says[k][name]:
                    self.says[k][name] = new
                    turned.append(k)
        return turned

    def turn(self, sharing, stocks):
        """{flow: its value} of those whose values change where some stocks have other bounds ({its number: its
        bounds}); None where the state must be found from the start. Then the web counts no more."""
        waiting, touched = self.waiting, self.touched
        for s, h in stocks.items():
            found = self.units.pop((s,), None)
            waiting.pop((s,), None)
            for k in found[0].flows if found else ():
                touched[k] = None
                del self.says[k][s,]
                waiting.update(dict.fromkeys(self.says[k]))
            if h:
                self.hold(sharing, s, h)
        size = self.tree(sharing.kinds, [*waiting, *touched])
        if size is None:
            return None
        left = 20 * size
        while waiting:
            if not left:
                return None  # the answers go round, by the rounding of the last digits
            left -= 1
            name = next(iter(waiting))
            del waiting[name]
            unit, weights = self.units[name]
            for k in self.say(name, unit.answer(*self.reads(name), weights, self.amounts)):
                touched[k] = None
                waiting.update((other, None) for other in self.says[k] if other != name)
        changed, self.touched = {}, {}
        for k in touched:
            v = min(self.ends(k))
            if v != self.values[k]:
                changed[k] = self.values[k] = v
        return changed

    def ends(self, k, name=None):
        """(the limit, the wish) of a flow, by its own and by what its units say, but for the one of that name."""
        low, want = self.limits[k], self.wishes[k]
        for other, (offer, ask) in self.says.get(k, {}).items():
            if other != name:
                low, want = min(low, offer), max(want, ask)
        return low, want

    def reads(self, name):
        """The limits and the wishes that a unit reads of its flows, as rates there."""
        lows, wants = [], []
        unit, weights = self.units[name]
        for side, mine in zip(unit.sides, weights):
            pairs = [self.ends(k, name) for k in side.flows]
            scales = [w if leg else 1.0 for w, leg in zip(mine, side.legs)]
            lows.append([low * a for (low, _), a in zip(pairs, scales)])
            wants.append([want * a if want < INF else INF for (_, want), a in zip(pairs, scales)])
        return lows, wants

    def tree(self, kinds, starts):
        """The number of units and flows that some of them reach, where these make no cycle, none is a route, and no
        stock with flows on both sides is held on both bounds. Else None."""
        seen, nodes, edges, parts = set(), 0, 0, 0
        for start in starts:
            if start in seen:
                continue
            seen.add(start)
            waiting, parts = [start], parts + 1
            while waiting:
                at = waiting.pop()
                nodes += 1
                if at.__class__ is tuple:
                    unit, _ = self.units[at]
                    if len(at) == 1 and unit.lower and unit.upper and all(side.flows for side in unit.sides):
                        return None
                    near = unit.flows
                    edges += len(near)
                elif kinds[at] == ROUTE:
                    return None
                else:
                    near = self.says.get(at, ())
                for n in near:
                    if n not in seen:
                        seen.add(n)
                        waiting.append(n)
        return nodes if edges + parts == nodes else None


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
        # The settings, the stocks on each bound and the state of the last solution, and its units (`Web`), made where
        # only the bounds change.
        self.settings, self.bounds, self.last, self.web = None, None, None, None
        self.left = False  # whether the last state is one that `leaving` keeps

    def rank(self, tiers):
        """The endpoints have other tiers from now on."""
        if tiers != self.tiers:
            self.tiers, self.plans, self.islands, self.proofs, self.network = tiers, {}, {}, {}, None
            self.units = {}
            self.settings = self.last = self.web = None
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
        self.factors, kept = self.shares(requests) if self.ranks else {}, None
        if not whole and not self.ranks and self.settings == settings:
            moved = (bounds[0] ^ self.bounds[0]) | (bounds[1] ^ self.bounds[1])
            if not moved and self.last is not None:
                return self.last
            kept = self.leaving(requests, bounds)
            if self.turn(settings, {s: (s in bounds[0]) | (s in bounds[1]) << 1 for s in moved}) is not None:
                return State(self.web.values.copy())
        self.left = kept is not None
        found = State(kept) if self.left else self.fresh(*settings, lower, upper)
        self.settings, self.bounds, self.last, self.web = settings, bounds, found, None
        return found

    def leaving(self, requests, bounds):
        """The values of the last state where the only change is that stocks leave their bounds, each by its own net
        rate; else None. Such a stock limits nothing and raises nothing, so the state holds without it too. There it
        can be one of several, as where a flow can only come out of the stock because the stock has just left its
        bound: the motion goes on in the state that it has."""
        if any(new - old for new, old in zip(bounds, self.bounds)) or (self.web or self.last) is None:
            return None
        values, rates = (self.web or self.last).values, [0.0] * len(self.owner)
        for k, js in enumerate(self.connections):
            for n, j in enumerate(js):
                rates[j] = (
                    values[k] * requests[j] if self.legs[k] else max(-values[k] if n else values[k], 0.0)
                )
        for sign, new, old in zip((1, -1), bounds, self.bounds):
            for s in old - new:
                out, into = (sum(rates[j] for j in self.at.get((side, s), ())) for side in (0, 1))
                if (into - out) * sign <= NEAR * (into + out):
                    return None
        return values.copy()

    def decided(self):
        """The motion goes on from the state that was found. A later decision finds its own from the start, where
        this one is one of several."""
        if self.left:
            self.settings, self.left = None, False

    def turn(self, settings, stocks):
        """{flow: its value} of those that change where some stocks have other bounds than at the last solution
        ({its number: its bounds}) and the settings are the same; None where nothing shows it (`Web`)."""
        if self.settings != settings or self.ranks:
            return None
        lower, upper = self.bounds
        if self.web is None:
            if self.last is None:  # a resumed run finds it again
                self.last = self.fresh(*settings, sorted(lower), sorted(upper))
            if self.last.islands is None or self.last.turns[0]:
                return None
            self.web = Web(self, self.last, settings, lower, upper)
        changed = self.web.turn(self, stocks)
        self.last = None
        if changed is None:
            self.settings = self.web = None
            return None
        self.solved += 1
        for s, h in stocks.items():
            for side, held in ((1, lower), (2, upper)):
                (held.add if h & side else held.discard)(s)
        return changed

    def fresh(self, requests, capacities, limits, wants, lower, upper):
        """The state from the start."""
        settings = requests, capacities, limits, wants, lower, upper
        found = self.known(*settings)
        if found is not None:
            self.told(found, requests)
            return found
        if self.factors:
            raise NotCovered('a tie of moving keys in a sharing without a proof of one state')
        return self.supposed(State(self.searched(*settings)), requests, capacities)

    def known(self, *settings):
        """The state that a proof shows to be the only one, or None."""
        ways = (), None, ()
        if self.routes or settings[-2] or settings[-1]:
            ways = self.ways(*settings)
        if ways is None:
            return None
        try:
            return (self.turned if 0 in ways[0] else self.local)(*settings, ways)
        except Unproved:
            return None

    def turned(self, requests, capacities, limits, wants, lower, upper, found):
        """The state where some routes could go both ways, or None where it has no proof.

        A state of the rule is one for the way in which each route carries, and one for both ways of a route that
        carries nothing. So where each choice of the ways has one state, these are all there are. A choice in which
        each such route carries gives a state. One in which some of them carry nothing gives one only where all the
        choices that differ in the ways of these routes give the same: not where one of them carries the other way round.
        So there is one state where the choices that give a state are those of one state."""
        places = [n for n, way in enumerate(found[0]) if not way]
        flows = [self.routes[n] for n in places]
        if len(places) > ROUTES or self.ranks:
            return None
        states = {}
        for choice in product((1, -1), repeat=len(places)):
            ways = list(found[0])
            for n, way in zip(places, choice):
                ways[n] = way
            how = ways, *found[1:]
            state = self.local(requests, capacities, limits, wants, lower, upper, how)
            if state is None:
                return None
            states[choice] = [abs(v) for v in state.values], how
        mine = None
        for choice, (values, _) in states.items():
            free = [n for n, k in enumerate(flows) if not values[k]]
            turned = [
                c for c in states if all(a == b or n in free for n, (a, b) in enumerate(zip(c, choice)))
            ]
            if any(states[c][0][flows[n]] for c in turned for n in free):
                continue  # one that carries nothing carries the other way round
            near = NEAR * max(values)
            if any(abs(a - b) > near for c in turned for a, b in zip(values, states[c][0])):
                return None
            if mine is None:
                mine = turned
            elif choice not in mine:
                return None
        if mine is None:
            return None
        hows = [states[c][1] for c in (*mine, *(c for c in states if c not in mine))]
        state = self.local(requests, capacities, limits, wants, lower, upper, hows[0])
        state.turns = flows, hows
        return state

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
                    carried = {
                        js[0]: abs(state.values[side.flows[i]]) * (weights[i] if side.legs[i] else 1.0)
                        for i, js in zip(tier, tier.js)
                    }
                    rank.binds[corner] = sum(carried.values())
                    rank.levels[corner] = min(answer[1][2], rank.levels.get(corner, INF))
                    if rank.divides:
                        given = rank.given(corner)
                        rank.open[corner] = {j for j, v in carried.items() if v >= given[j] * (1 - NEAR)}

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

    def shut(self, j, requests, capacities, limits):
        """The facts by which a connection cannot carry (a capacity of zero, its own or of an endpoint that it meets, or a
        leg that asks nothing), or None where it can."""
        if capacities[j] <= 0:
            return [none('capacity', j)]
        for e in self.meets(j):
            if limits.get(e, 1.0) <= 0:
                return [none('limit', e)]
        return [none(j)] if self.legs[self.owner[j]] and requests[j] <= 0 else None

    def live(self, requests, capacities, limits, lower, upper):
        """Whether each connection can carry by what is closed, and the facts that this needs (`single`). Nothing comes
        out of an empty stock that nothing fills, or goes into a full one that nothing drains, with all that follows for
        the others. Each connection of a route counts for itself.

        **A circle.** Of a set of empty stocks that only fill each other, nothing flows out in all. So where one of
        them has an outflow out of the set that would get a part of what comes, nothing comes there; and nothing comes
        to one that would give it a part, and so on (and the same for full stocks that only drain into each other)."""
        at, owner, kinds, connections = self.at, self.owner, self.kinds, self.connections
        shut = [self.shut(j, requests, capacities, limits) for j in range(len(owner))]
        found, facts = [why is None for why in shut], {fact: None for why in shut if why for fact in why}
        ends = (self.source, self.sink)

        def alone(side, s, k):
            """The facts by which no other flow can carry at an endpoint, and no more of the same one than at the other
            side; None where something can."""
            net = []
            for i in at.get((side, s), ()):
                if found[i] and self.source[i] != self.sink[i]:
                    if owner[i] != k:
                        return None
                    if kinds[k] == LEGS:
                        net.append((-1, (i,)))
            if not net:
                return []
            net += [(1, (i,)) for i in at.get((1 - side, s), ()) if owner[i] == k]
            return [tuple(net)] if formed(net, requests) > 0 else None

        def stopped(j):
            """The facts by which nothing can flow there now, or None where something can."""
            a, b, k = self.source[j], self.sink[j], owner[j]
            if a == b and a >= 0:
                return None
            for side, s, bound in ((1, a, lower), (0, b, upper)):
                if s in bound and (why := alone(side, s, k)) is not None:
                    return why
            if kinds[k] == LEGS:
                return None if all(found[i] for i in connections[k] if requests[i] > 0) else []
            if kinds[k] != ROUTE or requests[j] > 0:
                return None
            facts = [self.unasked(j)]
            for side, s, bound in ((1, a, upper), (0, b, lower)):  # what pushes it, and what pulls it
                if s in bound:
                    why = alone(side, s, k)
                    if why is None:
                        return None
                    facts += why
            return facts

        waiting = [j for j, flows in enumerate(found) if flows]
        while waiting:
            while waiting:
                j = waiting.pop()
                if found[j] and (why := stopped(j)) is not None:
                    found[j] = False
                    facts.update(dict.fromkeys(why))
                    waiting += [i for i in connections[owner[j]] if found[i]]
                    for s in (self.source[j], self.sink[j]):
                        waiting += [i for side in (0, 1) for i in at.get((side, s), ()) if found[i]]
            for side, bound, opposite in ((0, lower, upper), (1, upper, lower)):
                circle, needs = self.circles(side, bound, found, requests)
                for s in circle:
                    for i in self._others(side, s):
                        far = ends[1 - side][i]
                        if (
                            not found[i]
                            or far in bound
                            or not self._shares(side, i, requests, limits, opposite)
                        ):
                            continue
                        dry = [s]  # nothing comes there
                        while dry:
                            e = dry.pop()
                            for n in self._others(1 - side, e):
                                waiting += [m for m in connections[owner[n]] if found[m] and m != n]
                                if found[n]:
                                    found[n] = False
                                    far = ends[side][n]
                                    waiting += [m for q in (0, 1) for m in at.get((q, far), ()) if found[m]]
                                    if far in bound and self._shares(side, n, requests, limits, opposite):
                                        dry.append(far)  # it would give a part of all that comes to it
                            waiting += [n for n in at.get((side, e), ()) if found[n]]
                        facts.update(dict.fromkeys(needs))
                        break
        return found, tuple(facts)

    def unasked(self, j):
        """The fact that the request of a route does not ask for its connection j: it asks nothing, or the other way."""
        one, two = self.connections[self.owner[j]]
        return ((1, (two if j == one else one,)),)

    def _others(self, side, s):
        """The connections of an endpoint that do not lead back to the same stock."""
        return [j for j in self.at.get((side, s), ()) if self.source[j] != self.sink[j]]

    def circles(self, side, bound, found, requests):
        """The stocks on a bound that get only from each other (for the side 1: that give only to each other), and
        the facts that this needs."""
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

    def _shares(self, side, j, requests, limits, opposite):
        """Whether a connection takes a part of all that comes to the stock at its end `side`: its other end does not
        hold it back."""
        s, far = (self.source[j], self.sink[j]) if side == 0 else (self.sink[j], self.source[j])
        if self.kinds[self.owner[j]] != DIRECTED or requests[j] <= 0:
            return False
        if far in opposite or (1 - side, far) in limits:
            return False
        first = self.tiers.get((side, s))
        return first is None or j in first[0]

    def ways(self, requests, capacities, limits, wants, lower, upper):
        """(the direction in which each route can go (1 forward, 0 both), whether each connection can carry, the facts
        that this needs), or None where both ways of a route ask.

        A route goes the way that its request asks. A stock on its upper bound pushes a route out of it where
        something else fills the stock, and one on its lower bound pulls a route into it where something else
        drains it. So a route has one way, whatever the state is, where nothing asks it to go the other way, or
        nothing can come that way (`live`), or what could push or pull it cannot (`bound`)."""
        lower, upper, owner = {*lower}, {*upper}, self.owner
        open_, facts = self.live(requests, capacities, limits, lower, upper)

        def others(side, s, k):
            return any(open_[i] and owner[i] != k for i in self.at.get((side, s), ()))

        found, facts = [], dict.fromkeys(facts)
        for k in self.routes:
            one, two = self.connections[k]
            if open_[one] and open_[two]:
                j = one if requests[one] <= 0 else two  # the way that its request does not ask
                a, b = self.source[j], self.sink[j]
                if requests[j] > 0:
                    return None
                mine = [
                    self.bound(side, s, k, open_, requests, capacities, limits, wants, lower, upper)
                    for side, s, on in ((0, a, upper), (1, b, lower))
                    if s in on and others(1 - side, s, k)
                ]
                if None in mine:
                    found.append(0)
                else:
                    facts.update(dict.fromkeys([self.unasked(j), *(fact for some in mine for fact in some)]))
                    found.append(-1 if j == one else 1)
            elif open_[one] or open_[two]:
                found.append(1 if open_[one] else -1)
            else:
                found.append(1 if requests[one] >= requests[two] else -1)
        return found, open_, tuple(facts)

    def bound(self, side, s, k, open_, requests, capacities, limits, wants, lower, upper):
        """The facts by which a stock at its bound asks nothing of a route on its side `side`, or None. A push asks for
        what wants to come in. So it raises nothing where the most that the others can bring is no more than the least
        that the others want to take away, in any state (and a pull the other way round). What an inflow wants is at
        most its capacity, and at most its request where nothing raises it; an outflow that no endpoint and no bound
        holds back wants at least the smaller of its request and its capacity."""
        form, facts, opposite = [], [], upper if side == 0 else lower
        for i in self.at.get((1 - side, s), ()):
            if open_[i] and self.owner[i] != k:
                far, kind = self.source[i] if side == 0 else self.sink[i], self.kinds[self.owner[i]]
                ends = [e for e in ((1 - side, s), (side, far)) if e in wants] if kind == DIRECTED else []
                raised = kind == ROUTE or (kind == DIRECTED and far in opposite)
                if raised or requests[i] > capacities[i] or any(wants[e] > 0 for e in ends):
                    form.append((-1, (('capacity', i),)))
                else:
                    form.append((-1, (i,)))
                    facts += [none('want', e) for e in ends]
        for i in self.at.get((side, s), ()):
            if open_[i] and self.owner[i] != k and self.kinds[self.owner[i]] == DIRECTED:
                far = self.sink[i] if side == 0 else self.source[i]
                held = far >= 0 and ((1 - side, far) in limits or far in opposite)
                if not held and (side, s) not in limits:
                    less, more = i, ('capacity', i)
                    if requests[i] > capacities[i]:
                        less, more = more, less
                    form.append((1, (less,)))
                    facts.append(((1, (more,)), (-1, (less,))))
        total = sum(d * (requests[i] if i.__class__ is int else capacities[i[1]]) for d, (i,) in form)
        return [*facts, tuple(form)] if total >= 0 else None

    def meets(self, j):
        """The endpoints of a connection."""
        return [(side, e) for side, e in ((0, self.source[j]), (1, self.sink[j])) if e >= 0]

    # ---- the state by its blocks

    def local(self, requests, capacities, limits, wants, lower, upper, found):
        """The state from the blocks where each route goes one way, or None where one of them has no proof."""
        ways, open_, facts = found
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
        most, wish = [], []
        for js, legs in zip(self.connections, self.legs):
            if legs:
                parts = [cap[j] / requests[j] for j in js if requests[j] > 0]
                most.append(min(1.0, *parts) if parts else 0.0)
                wish.append(INF)
            else:  # a route has one open connection
                j = js[0] if len(js) == 1 or carries[js[0]] or not carries[js[1]] else js[1]
                most.append(cap[j])
                wish.append(want[j])
        shared = [(e, p) for e, p in self.points.items() if count[p] > 1]
        tight = tuple(e for e, p in shared if load[p] > room[p])
        asked = tuple(e for e, p in shared if least[p] > 0)
        own, idle = (most.copy(), wish, tight, asked), set()
        if open_ is not None:
            idle.update(self.owner[j] for j, flows in enumerate(carries) if flows and not open_[j])
            for k in idle:
                most[k] = 0.0
        values = [min(a, b) for a, b in zip(most, wish)]
        low = tuple(s for s in lower if (0, s) in self.points and count[self.points[0, s]])
        high = tuple(s for s in upper if (1, s) in self.points and count[self.points[1, s]])
        plan = ()
        if tight or asked or low or high:
            self.solved += 1
            raisable = tuple((b < a) + (b < a == INF) for a, b in zip(most, wish))
            lifted = tuple(
                not leg and wish[k] > requests[js[0]]
                for k, (js, leg) in enumerate(zip(self.connections, self.legs))
            )
            signs = tuple(self.signs(requests, (*lower, *upper))) if self.legged else ()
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
        return State(values, carries, count, idle, plan, ways, facts, own)

    def single(self, state, requests, capacities, limits, wants, lower, upper):
        """The **facts** by which the set has one state: while they hold, a state that its own arm gives (`arms.py`) is
        the only one. This is the one place where they are listed.

        A fact is a form that is not below zero. A term of it is a number times some amounts, and the name of an amount is
        that of a connection (its request), or ('capacity', a connection), ('limit', an endpoint), ('want', an endpoint).

        The proof of a block (see the module) holds for all amounts with one **structure**. So the facts are those that
        keep the structure:

        1. Which connections carry: what is closed stays closed (`shut`), with all that follows from it (`live`).
           One that carries can only close where its amount comes to zero, and there it carries nothing.
        2. The way of each route (`ways`).
        3. Which endpoints ask: one that asks nothing goes on so. For one that asks or has a capacity it does not matter
           whether it binds, as the proof takes each of them as a unit.
        4. On which side of a stock on a bound the net of a flow with legs is (`signs`).
        5. The forms of the proof itself (`_signed`).

        Which stocks are on a bound is the mode of the component, which has guards of its own. Where the structure with
        all the endpoints and with each flow raised has no proof, that of the state can have one. Then two facts more are
        in it: which endpoints cannot bind, and which flows nothing can raise."""
        carries, count, facts = state.carries, state.count, dict.fromkeys(state.facts)
        for j, flows in enumerate(carries):
            if not flows:
                facts.update(dict.fromkeys(self.shut(j, requests, capacities, limits) or ()))
                if (
                    requests[j] <= 0 and self.kinds[self.owner[j]] != ROUTE
                ):  # one that rises from zero carries
                    facts[none(j)] = None
        facts.update((none('want', e), None) for e, v in wants.items() if v <= 0)
        signs = tuple(self.signs(requests, (*lower, *upper))) if self.legged else ()
        for k, s, sign in signs:
            net = [
                (d, (j,))
                for j in self.connections[k]
                for d, e in ((1, self.source[j]), (-1, self.sink[j]))
                if e == s
            ]
            facts.update((tuple((d * way, js) for d, js in net), None) for way in (1, -1) if way * sign >= 0)
        live = [c and self.owner[j] not in state.idle for j, c in enumerate(carries)]
        ends = [
            tuple(
                e for e, v in amounts.items() if e in self.points and count[self.points[e]] > 1 and binds(v)
            )
            for amounts, binds in ((limits, lambda v: v < INF), (wants, lambda v: v > 0))
        ]
        low = tuple(s for s in lower if (0, s) in self.points and count[self.points[0, s]])
        high = tuple(s for s in upper if (1, s) in self.points and count[self.points[1, s]])
        lifted = tuple(
            not leg and any(count[p] == 1 and wants.get(e, 0.0) > 0 for j in js for e, p in self.places(j))
            for js, leg in zip(self.connections, self.legs)
        )
        key = tuple(live), *ends, low, high, lifted, signs, tuple(rank.divides for rank in self.ranks)
        if key not in self.proofs:
            raisable = tuple(int(not leg) for leg in self.legs)
            found = self.split(requests, *ends, low, high, live, raisable, lifted, dict.fromkeys(signs))
            blocks = [block for island in found for block in island.blocks]
            proved = all(block.proof is not None for block in blocks)
            self.proofs[key] = [form for block in blocks for form in block.forms] if proved else None
        forms = self.proofs[key]
        if forms is None or any(formed(form, requests) < 0 for form in forms):
            blocks = [block for island in state.islands for block in island.blocks]
            forms = [form for block in blocks for form in block.forms]
            forms += self._shape(state, requests, capacities, limits, wants)
        facts.update(dict.fromkeys(forms))
        return list(facts)

    def _shape(self, state, requests, capacities, limits, wants):
        """The facts by which the points of a state are all that can bind, and nothing raises more flows than there."""
        facts, tight = [], {e for island in state.islands for e in island.tight}
        for e, v in limits.items():
            js = [j for j in self.at[e] if state.carries[j]]
            if len(js) > 1 and e not in tight and v < INF:
                facts.append(((1, (('limit', e),)), *((-1, (('capacity', j),)) for j in js)))
        for k, js in enumerate(self.connections):
            open_js = [j for j in js if state.carries[j]]
            if self.legs[k] or not open_js or k in state.idle:
                continue
            j = open_js[0]
            lone = [e for e, p in self.places(j) if state.count[p] == 1]
            lows = [
                (capacities[j], ('capacity', j)),
                *((limits[e], ('limit', e)) for e in lone if e in limits),
            ]
            tops = [(requests[j], j), *((wants[e], ('want', e)) for e in lone if e in wants)]
            (low, least), (top, most) = min(lows, key=itemgetter(0)), max(tops, key=itemgetter(0))
            if low <= top and low < INF:
                facts.append(((1, (most,)), (-1, (least,))))
            if most == j:
                facts += [((1, (j,)), (-1, (other,))) for _, other in tops[1:]]
        return facts

    def places(self, j):
        """The endpoints of a connection, each with the number of its point."""
        return [(e, self.points[e]) for e in self.meets(j)]

    def signs(self, requests, held):
        """(a flow with legs, a stock of `held` that it both draws from and fills, the sign of its net there: 1 where it
        draws more). A flow with no net is no member of the stock."""
        for k, js in enumerate(self.connections):
            if self.legs[k]:
                nets = {}
                for j in js:
                    for d, s in ((1, self.source[j]), (-1, self.sink[j])):
                        if s in held:
                            nets.setdefault(s, []).append((d, (j,)))
                for s, net in nets.items():
                    if len({d for d, _ in net}) > 1:
                        v = formed(net, requests)
                        yield k, s, (v > 0) - (v < 0)

    def members(self, end, flows, which):
        """The members of a unit at one end, from its flows, each with its connections there and their signs.

        A flow with several legs at the end carries one part of each, so it is one member. An amount of the end
        serves each leg in its tier, so the flow is in the last of them: what is left for that tier says what part
        all of them carry. A stock on a bound serves the flow, by the tier of its first leg."""
        tiers, found = self.tiers.get(end, ()), {}
        named = {j: n for n, tier in enumerate(tiers) for j in tier}
        for i, (_, js) in enumerate(flows):
            found.setdefault(which(named.get(j, len(named) + 1) for sign, j in js if sign > 0), []).append(i)
        places = [
            Tier(mine, tiers[n], [tuple(j for _, j in flows[i][1]) for i in mine])
            if n < len(tiers) and tiers[n].__class__ is Rank
            else mine
            for n, mine in sorted(found.items())
        ]
        return Members(flows, places, self.legs)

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
            parts = {}
            for j in js:
                parts.setdefault(self.owner[j], []).append((1, j))
            members = self.members((side, s), list(parts.items()), max)
            found = Unit([members], (side, s, capacity), capacity, stock=s)
        else:
            s, out, into, lower, upper = key
            nets, sides = {}, ([], [])
            for sign, js in ((1, out), (-1, into)):
                for j in js:
                    nets.setdefault(self.owner[j], []).append((sign, j))
            for k, parts in nets.items():
                net = math.fsum(sign * (requests[j] if self.legs[k] else 1.0) for sign, j in parts)
                if net > 0:
                    sides[0].append((k, parts))
                elif net < 0:
                    sides[1].append((k, [(-sign, j) for sign, j in parts]))
            members = [self.members((n, s), side, next) for n, side in enumerate(sides)]
            found = Unit(members, None, False, lower, upper, stock=s)
            if any(self.legs[k] and len({sign for sign, _ in parts}) > 1 for k, parts in nets.items()):
                return found
        if len(self.units) > KEPT + 8 * len(self.at):
            self.units.clear()
        self.units[key] = found
        return found

    def plan(self, requests, carries, tight, asked, low, high, raisable, lifted):
        """The blocks of an island, each after those that set the flows that it reads.

        `raisable` says of a flow whether it can carry more than it wants (1), and without end (2)."""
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
        # {flow: the units that read it}, and those that can raise it, limit it, and either
        reads, raises, limits = {}, {}, {}
        for n, unit in enumerate(units):
            for k, limited, raised in unit.touched:
                reads.setdefault(k, set()).add(n)
                if limited:
                    limits.setdefault(k, set()).add(n)
                if raised and raisable[k]:
                    raises.setdefault(k, set()).add(n)
        self.endless(units, raisable, raises, limits)
        sets = {k: raises.get(k, set()) | limits.get(k, set()) for k in reads if k in raises or limits.get(k)}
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
            proof, forms = self.proved(units, sorted(block), sets, raises, limits, raisable, lifted), ()
            if proof == SIGNS:
                forms = self._signed(units, sorted(block), raises, limits, lifted)
                proof = None if forms is None else SIGNS
            blocks.append(Block(mine, list(flows), proof, forms or ()))
        return blocks

    def endless(self, units, raisable, raises, limits):
        """Take out of `limits` the stocks that never limit. A stock on a bound limits one side only where the other
        side carries all that it can. So it never does where a flow of that other side has no limit: none of its own,
        and no unit limits it. (For the count of the states, give each such flow a limit past all that the others can
        bring, the first found the largest: the stock then never comes to it.)"""
        waiting, done = [k for k in raises if raisable[k] == 2 and not limits.get(k)], set()
        sides = {
            (n, k): h for n, unit in enumerate(units) for h, side in enumerate(unit.sides) for k in side.flows
        }
        while waiting:
            k = waiting.pop()
            for n in raises[k]:
                h = sides[n, k]
                if units[n].place is None and (n, h) not in done:
                    done.add((n, h))
                    for other in units[n].sides[1 - h].flows:
                        if n in limits.get(other, ()):
                            limits[other].discard(n)
                            if not limits[other] and other in raises and raisable[other] == 2:
                                waiting.append(other)

    def proved(self, units, block, sets, raises, limits, raisable, lifted):
        """Why a block has one state (`tree`, `common`, `network`: see the module), None where it can have
        several, and `signs` where only the signs can tell."""
        inside = set(block)
        for unit in (units[n] for n in block if len(block) > 1):  # alone, `Unit.torn` tells
            if unit.place is None and unit.lower and unit.upper and all(side.flows for side in unit.sides):
                for side in unit.sides:
                    first = min((t for t, k in zip(side.tier, side.flows) if raisable[k]), default=INF)
                    if any(
                        t > first and not leg and (len(raises.get(k, ())) > 1 or lifted[k])
                        for t, k, leg in zip(side.tier, side.flows, side.legs)
                    ):
                        return (
                            None  # the pull can raise a flow by what the face takes from one that comes later
                        )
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
        # A flow with legs that one unit of the block reads is as a pipe out of the block.
        met = [
            k
            for n in block
            for k in dict.fromkeys(units[n].flows)
            if self.legs[k] and sets.get(k, set()) & inside
        ]
        if len(set(met)) == len(met) and not self._mixed(units, block, raises, limits, lifted):
            return NETWORK
        return SIGNS

    def _mixed(self, units, block, raises, limits, lifted):
        """Whether two units at one end can set flows of it at the same time, the one by a limit and the other by a
        raise (`_both`)."""
        ends = {}
        for n in block:
            unit = units[n]
            for h, side in enumerate(unit.sides):
                ends.setdefault((h, unit.stock) if unit.place is None else unit.place[:2], []).append(
                    (n, side)
                )
        return any(
            n != m
            and n in limits.get(k, ())
            and m in raises.get(i, ())
            and self._both(a, k, m, i, raises, lifted)
            for found in ends.values()
            for n, a in found
            for m, b in found
            for k in a.flows
            for i in b.flows
        )

    def _both(self, side, k, m, i, raises, lifted):
        """Whether a unit can limit the flow k of its `side` while the unit m raises the flow i at the same end. What m
        raises gets more than its weight. So the limit gives more than the weights: k wants more than its weight too, by
        something else than m, and it is in no tier before that of i, which gets all that it asks."""
        if i == k or self.legs[k] or not (lifted[k] or raises.get(k, set()) - {m}):
            return False
        tier = dict(zip(side.flows, side.tier))
        return tier.get(i, 0) <= tier[k]

    def _signed(self, units, block, raises, limits, lifted):
        """The forms that must not be below zero, so that no choice of what sets the flows of a block gives the
        levels a determinant below zero; or None where one always does, or there are too many.

        A flow with legs moves several connections at once, each by its own request, so its column is a sum over them,
        and the determinant a sum over the choices of one connection for each: a whole number times the
        requests of these connections. Where some of the numbers are below zero, the sum is a form. Two units
        at one end that both limit, or both raise, do not set flows at the same time where their tiers are the
        same: one of them has the least offers (the largest asks) for all members. For one that limits and one that
        raises see `_both`. And where a stock limits one side, each flow of the other carries all that it can: none
        raises it."""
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
                    for limited, by in ((True, limits), (False, raises)):
                        if n in by.get(k, ()):
                            order = [
                                {(side.flows[i], *side.connections[i]) for i in tier} for tier in side.tiers
                            ]
                            full = unit.sides[1 - h].flows if limited and unit.place is None else ()
                            options[n].append((k, 1 if h == 0 else -1, end, limited, order, full, side))
        batches, total, forms = {}, 0, []
        chosen = [[]]
        for n in block:
            grown = []
            for picks in chosen:
                for option in options[n]:
                    k, _, end, limited, order, full, side = option
                    if any(
                        k == p[0]
                        or (end == p[2] and limited == p[3] and order == p[4])
                        or (
                            end == p[2]
                            and limited > p[3]
                            and not self._both(side, k, m, p[0], raises, lifted)
                        )
                        or (
                            end == p[2]
                            and limited < p[3]
                            and not self._both(p[6], p[0], n, k, raises, lifted)
                        )
                        or (not p[3] and p[0] in full)
                        or (not limited and k in p[5])
                        for m, p in picks
                    ):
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
