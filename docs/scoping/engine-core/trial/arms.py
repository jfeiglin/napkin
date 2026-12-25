"""The held arm of a sharing: which things set the rates of a set of flows, and how long.

At one state rule E says what sets the value of each flow: a request, a capacity, or the level of a unit
(`allocate.py`). An **arm** keeps this choice. In it the levels solve one balance for each unit that binds, so the
rates are smooth functions of the requests and the capacities, and they go on past the end of the arm. The solver
of a step reads only the arm, so it never meets a bend.

**The end of an arm.** The state of the rule is the one of the arm as long as each of a list of **rows** holds: a row
says that one number is not below another one. What sets a flow is the least of its limits, and does not pass the
largest of its wishes (or the other way round); a unit stays in its tier; a point that does not bind has room left;
what is closed stays closed. The rows are margins of the step (`margins.py`): where one of them fails, the component
finds the next arm.

**A tie of ranks that shares divide** (`allocate.Rank`). Each member gets the level of its unit times its request and
its factor, whatever it can carry. The rows that say that it can carry this, and that it gets something, name the
member and the side on which it leaves the tie (`members`).

**A route that could go both ways** (`Sharing.turned`). The arm holds the arms of the `others`, one for each other
choice of the ways, whose rows are rows of the arm too. In each of them such a route goes on to carry nothing, or
to carry, so that none of them is a state.

**Why one arm is enough.** `Sharing.single` proves that the set has one state for all amounts with the same points,
so a state whose rows hold is the state. Where the proof needs that a point cannot bind at all, or that a flow
cannot be raised, the arm gets a row for that too.

An arm is data that reading functions of Python follow, and not a compiled formula: a set can have as many arms in
a run as it has flows, and each arm would compile as many terms.
"""

from __future__ import annotations

from collections import defaultdict

import numpy as np
from scipy.linalg import lu_factor
from scipy.sparse import csc_matrix
from scipy.sparse.linalg import splu

from .allocate import FULL, LEGS, OWN, REGULAR, ROUTE, Unproved, cycles, divided
from .emit import NoValue
from .jets import INF
from .margins import Holder

EDGE = 1e-9  # the part of its size that a row may fail by: the rates then differ by no more
DENSE = 64  # units whose levels are solved together by a full matrix; more are solved by a sparse one
ZERO, ONE = 0, 1  # the places of these two numbers
TIMES, PLUS, PART, SUM, FORM = 'times', 'plus', 'part', 'sum', 'form'


class Arm:
    """See the module. The numbers of a state are in one row: 0 and 1, the request and the capacity of each
    connection, the amounts of the endpoints, the level of each unit, the value of each flow and the rate of each
    connection; then those that `derived` makes from them. A `row` is (greater, less, the sign of the less, another
    number that gives its size)."""

    def __init__(
        self, sharing, state, requests, capacities, limits, wants, lower, upper, factors, turns=(), others=()
    ):
        self.others = others
        self.kinds, self.groups, self.free = sharing.kinds, sharing.connections, []
        self.m, self.count = len(requests), len(sharing.kinds)
        self.held = {*lower, *upper}
        z = [0.0, 1.0, *requests, *capacities, *limits.values(), *wants.values()]
        m = self.m
        self.at_limit = {e: 2 + 2 * m + n for n, e in enumerate(limits)}
        self.at_want = {e: 2 + 2 * m + len(limits) + n for n, e in enumerate(wants)}
        self.factors = {j: len(z) + n for n, j in enumerate(factors)}
        z += factors.values()
        z += [requests[j] * f for j, f in factors.items()]  # the weight of each
        self.base = len(z)
        self.divided, self.members = {}, []  # {flow: its connection in a tie}, (row, ladder, entry, side)
        said = [
            (unit, answers) for island in state.islands for block in island.blocks
            for unit, answers in zip(block.units, block.said)
        ]  # fmt: skip
        silent = set()
        while True:
            left = self.choose(sharing, state, z, said, silent, limits, wants)
            if not left:
                break
            silent |= left
        self.points(sharing, state, z, limits, wants, lower, upper)
        forms = sharing.single(state, requests, limits, wants, lower, upper)
        if forms is None:
            self.shape(sharing, state, z, limits, wants)
            forms = [form for island in state.islands for block in island.blocks for form in block.forms]
        for form in (*forms, *state.forms):
            self.derived.append((FORM, tuple(d for d, _ in form), tuple(js for _, js in form)))
            here = self.width + len(self.derived) - 1
            self.rows.append((here, ZERO, 1.0, here))
        for k in turns:
            here = self.v0 + k
            self.rows.append((here, ZERO, 1.0, here) if state.values[k] else (ZERO, here, 1.0, ZERO))
        self.levels = len(self.units)
        self.divided = {k: self.factors[j] for k, j in self.divided.items()}
        # The numbers of the ranks that shares divide, and of the levels that they have.
        self.tied = [
            (sharing.ranks.index(rank), u)
            for u, (*_, tier) in enumerate(self.units)
            if (rank := self.rank_of(u, tier)) is not None
        ]
        del self.held, self.full, self.units, self.at_limit, self.at_want  # an arm is plain numbers
        self.arrays = self.last = None

    # ---- what sets each flow

    def choose(self, sharing, state, z, said, silent, limits, wants):
        """Find what sets each flow, and its rows; the units with an answer that sets nothing."""
        m, m0 = self.m, 2 + self.m
        levels, member, full = [], defaultdict(list), defaultdict(list)
        self.units, self.full = [], []  # [the unit, the side, whether it limits, kind, tier, level]
        for n, (unit, answers) in enumerate(said):
            for h, pair in enumerate(answers):
                for which, answer in enumerate(pair):
                    if answer is None:
                        continue
                    kind, tier, level = answer[1]
                    if kind == FULL:
                        self.full.append(unit)
                        for k in unit.sides[h].flows:
                            full[k].append(unit)
                    elif n not in silent:
                        for i, k in enumerate(unit.sides[h].flows):
                            member[k].append((len(levels), unit.sides[h].tier[i], kind, tier, which))
                        levels.append(level)
                        self.units.append((n, unit, h, which, kind, tier))
        count = len(levels)
        self.v0, self.x0 = self.base + count, self.base + count + self.count
        self.width = self.x0 + m
        numbers = [*z, *levels, *([0.0] * (self.count + m))]
        self.derived, self.rows, known = [], [], {}
        sets = [[] for _ in levels]
        self.own, self.parts, self.routes, self.mute, turn = [], [], [], [], 0

        def made(what, a, b):
            """The place of a number made from two others, and the number."""
            key = what, a, b
            if key not in known:
                p, q = numbers[a], numbers[b]
                known[key] = self.width + len(self.derived)
                self.derived.append(key)
                numbers.append(p * q if what == TIMES else p + q if what == PLUS else p / q)
            return known[key]

        for k, (kind, js) in enumerate(zip(sharing.kinds, sharing.connections)):
            legs, value = kind == LEGS, state.values[k]
            here = self.v0 + k
            if kind == ROUTE and self.loose(sharing, js, limits, wants, state):
                self.loose_route(k, js, z, here)
                turn += 1
                continue
            if kind == ROUTE:
                way, turn = state.ways[turn], turn + 1
                j, other = js if way > 0 else js[::-1]
                self.routes.append((k, float(way), j))
                if z[2 + j] < 0:  # it can go only against its request, which asks nothing then
                    self.mute.append(j)
                    self.rows.append((2 + other, ZERO, 1.0, 2 + other))
                    z[2 + j] = numbers[2 + j] = 0.0
                else:
                    self.rows.append((2 + j, ZERO, 1.0, 2 + j))
            else:
                j = js[0]
            asked = [i for i in js if z[2 + i] > 0] if legs else [j]
            if k in state.idle or not asked or not all(state.carries[i] for i in asked):
                (self.parts if legs else self.own).append((k, ZERO, None if legs else j))
                continue
            if legs:
                lows, tops = [ONE], None
                for j in asked:
                    if z[m0 + j] < INF:
                        lows.append(made(PART, m0 + j, 2 + j))
                    lows += [
                        made(PART, self.at_limit[e], 2 + j)
                        for e, p in sharing.places(j)
                        if e in limits and state.count[p] == 1
                    ]
            else:
                lows, tops = [m0 + j] if z[m0 + j] < INF else [], [2 + j]
                for e, p in sharing.places(j):
                    if state.count[p] == 1:
                        lows += [self.at_limit[e]] if e in limits else []
                        tops += [self.at_want[e]] if e in wants else []
            setter, tied = {}, None  # `tied`: (the place of what its share gives it, its rank)
            unbounded = bool(full.get(k))  # what a unit that is not full yet asks has no end
            for u, mine, how, tier, which in member[k]:
                if which and legs:
                    continue  # nothing raises it
                level = self.base + u
                if which:
                    if mine == tier:
                        place = made(PLUS, level, 2 + j)
                        tops.append(place)
                        setter[place] = u
                    unbounded = unbounded or mine < tier
                elif how == OWN:
                    rank = self.rank_of(u, tier) if mine == tier else None
                    if rank is not None:
                        i = next(i for i in js if i in rank.js)
                        place = made(TIMES, level, self.factors[i] + (0 if legs else len(self.factors)))
                        setter[place], tied, self.divided[k] = u, (place, rank, i), i
                    elif mine == tier:
                        place = level if legs else made(TIMES, level, 2 + j)
                        setter[place] = u
                    else:
                        place = (ONE if legs else 2 + j) if mine < tier else ZERO
                    lows.append(place)
                elif mine >= tier and not legs:
                    place = made(PLUS, level, 2 + j) if mine == tier else 2 + j
                    if mine == tier:
                        setter[place] = u
                    lows.append(place)
            low = min(lows, key=numbers.__getitem__, default=None)
            top = None if tops is None or unbounded else max(tops, key=numbers.__getitem__)
            if low is None and top is None:
                raise Unproved('a flow without an end')
            if tied is not None:
                source, rank, i = tied
                entry = rank.entries[rank.js.index(i)]
                self.members.append((len(self.rows), rank.ladder, entry, 'back'))
                self.rows.append((here, ZERO, 1.0, here))
                for other in (
                    *(other for other in lows if other != source),
                    *(() if top is None else (top,)),
                ):
                    self.members.append((len(self.rows), rank.ladder, entry, 'front'))
                    self.rows.append((other, here, 1.0, here))
            elif top is None or (low is not None and numbers[low] < numbers[top]):
                source = low
                self.rows += [(other, here, 1.0, here) for other in lows if other != source]
                if top is not None:
                    self.rows.append((top, here, 1.0, here))
            else:
                source = top
                self.rows += [(here, other, 1.0, here) for other in tops if other != source]
                self.rows += [(other, here, 1.0, here) for other in lows]
            if source in setter:
                sets[setter[source]].append(k)
            elif legs:
                _, a, b = self.derived[source - self.width] if source >= self.width else (PART, source, None)
                self.parts.append((k, a, b))
            else:
                self.own.append((k, source, j))
            size = max(abs(numbers[source]), 1e-300)
            if abs(abs(value) - numbers[source]) > 1e-7 * size and abs(value) > 1e-300:
                raise Unproved('an arm that does not give the state')
        silent = {self.units[u][0] for u, mine in enumerate(sets) if not mine}
        if not silent:
            self.order(sharing, sets)
            for u, (_, _, _, _, kind, tier) in enumerate(self.units):
                level, size = self.base + u, 2 + self.open_of(sharing, sets[u][0])
                part = kind == OWN and self.rank_of(u, tier) is None  # its level is a part of the requests
                if part:
                    self.rows.append((ONE, level, 1.0, ONE))
                if not part or tier:
                    self.rows.append((level, ZERO, 1.0, ONE if part else size))
        return silent

    def rank_of(self, u, tier):
        """The rank that is a tier of a unit, where shares divide it; else None."""
        _, unit, h, *_ = self.units[u]
        found = unit.sides[h].tiers[tier]
        return found.rank if divided(found) else None

    def open_of(self, sharing, k):
        """The connection by which a flow meets its units: the open one of a route."""
        js = sharing.connections[k]
        return next((j for n, _, j in self.routes if n == k), js[0])

    def loose(self, sharing, js, limits, wants, state):
        """Whether no endpoint and no bound can say anything about a route: then its value is its request between
        its two capacities, and it bends nowhere at zero."""
        if any(e in limits or e in wants for j in js for e in sharing.meets(j)):
            return False
        return not any(e in self.held for j in js for e in (sharing.source[j], sharing.sink[j]))

    def loose_route(self, k, js, z, here):
        (a, b), m0 = js, 2 + self.m
        r, high, low = z[2 + a], z[m0 + a], z[m0 + b]
        source, sign = 2 + a, 1.0
        if r > high:
            source = m0 + a
            self.rows.append((2 + a, m0 + a, 1.0, here))
        elif -r > low:
            source, sign = m0 + b, -1.0
            self.rows.append((2 + b, m0 + b, 1.0, here))
        else:
            if high < INF:
                self.rows.append((m0 + a, here, 1.0, here))
            if low < INF:
                self.rows.append((m0 + b, here, -1.0, here))
        self.free.append((k, source, sign, a, b))

    # ---- the levels

    def order(self, sharing, sets):
        """The units, each after those that set a flow that it reads; the units of a cycle together."""
        setter = {k: u for u, flows in enumerate(sets) for k in flows}
        terms, after = [], [[] for _ in sets]
        for u, (_, unit, h, *_) in enumerate(self.units):
            if unit.place is not None:
                side, s, capacity = unit.place
                mine = [(1.0, j) for j in sharing.at[side, s]]
                amount = (self.at_limit if capacity else self.at_want)[side, s]
            else:
                w = 1.0 if h == 0 else -1.0
                mine = [(w, j) for j in sharing.at.get((0, unit.stock), ())]
                mine += [(-w, j) for j in sharing.at.get((1, unit.stock), ())]
                amount = ZERO
            terms.append((amount, mine))
            for v in dict.fromkeys(setter[sharing.owner[j]] for _, j in mine if sharing.owner[j] in setter):
                if v != u:
                    after[v].append((u, 0))
        self.steps = []  # (units, their sets, their amounts, the terms of each kind)
        opened = {j for _, _, j in self.routes}
        for group in cycles(len(sets), after):
            row, fixed, own, more = {u: r for r, u in enumerate(sorted(group))}, [], [], []
            for u, r in row.items():
                for sign, j in terms[u][1]:
                    k = sharing.owner[j]
                    v = setter.get(k)
                    if v not in row:
                        fixed.append((r, sign, j))
                    elif sharing.kinds[k] != ROUTE or j in opened:
                        (own if self.units[v][4] == OWN else more).append((r, row[v], sign, j))
            flows = [
                (
                    k,
                    r,
                    self.units[u][4] == OWN,
                    None if sharing.kinds[k] == LEGS else self.open_of(sharing, k),
                )
                for u, r in row.items()
                for k in sets[u]
            ]
            self.steps.append((tuple(row), flows, [terms[u][0] for u in row], fixed, own, more))

    # ---- the points that do not bind, and what is closed

    def total(self, terms, first):
        """The place of a sum of pairs (sign, connection) of the numbers that begin at the place `first`."""
        self.derived.append((SUM, tuple(s for s, _ in terms), tuple(first + j for _, j in terms)))
        return self.width + len(self.derived) - 1

    def points(self, sharing, state, z, limits, wants, lower, upper):
        """The rows of the points that do not bind, and of what is closed."""
        active = {unit.place or unit.stock for _, unit, *_ in self.units}
        full = {unit.place for unit in self.full}
        for places, capacity in ((self.at_limit, True), (self.at_want, False)):
            for e, amount in places.items():
                if state.count[sharing.points[e]] < 2 or (*e, capacity) in active:
                    continue
                here = self.total([(1.0, j) for j in sharing.at[e]], self.x0)
                room = capacity or (*e, False) in full
                self.rows.append((amount, here, 1.0, here) if room else (here, amount, 1.0, here))
        for s in dict.fromkeys((*lower, *upper)):
            out, into = ([(1.0, j) for j in sharing.at.get((side, s), ())] for side in (0, 1))
            if s in active or not out or not into:
                continue
            a, b = self.total(out, self.x0), self.total(into, self.x0)
            if s in lower:
                self.rows.append((b, a, 1.0, a))
            if s in upper:
                self.rows.append((a, b, 1.0, a))
            for k in {sharing.owner[j] for _, j in out} & {sharing.owner[j] for _, j in into}:
                if sharing.kinds[k] == LEGS:  # it stays on its side of the stock
                    net = [
                        self.total([(1.0, j) for _, j in side if sharing.owner[j] == k], 2)
                        for side in (out, into)
                    ]
                    ahead = sum(z[2 + j] for _, j in out if sharing.owner[j] == k) > sum(
                        z[2 + j] for _, j in into if sharing.owner[j] == k
                    )
                    self.rows.append((*(net if ahead else net[::-1]), 1.0, net[0]))
        for most, least in state.bounds:
            place, terms = self.total([(1.0, j) for j in least], self.x0), []
            for j, asks in most:  # what one asks and nothing raises, or what one can carry
                terms.append((1.0, j if asks else self.m + j))
            here = self.total(terms, 2)
            self.rows.append((place, here, 1.0, here))
        for j, open_ in enumerate(state.carries):
            if not open_:
                if z[2 + self.m + j] <= 0:
                    self.rows.append((ZERO, 2 + self.m + j, 1.0, ZERO))
                if z[2 + j] <= 0 and sharing.legs[sharing.owner[j]]:
                    self.rows.append((ZERO, 2 + j, 1.0, ZERO))
        self.rows += [(ZERO, self.at_limit[e], 1.0, ZERO) for e, v in limits.items() if v <= 0]
        self.rows += [
            (ZERO, i, 1.0, ZERO)
            for e, i in self.at_want.items()
            if wants[e] <= 0 and any(sharing.kinds[sharing.owner[j]] == ROUTE for j in sharing.at[e])
        ]

    def shape(self, sharing, state, z, limits, wants):
        """What the proof of the present state needs beyond the arm: the points that cannot bind, and the flows that
        nothing can raise."""
        m0, tight = 2 + self.m, {e for island in state.islands for e in island.tight}
        for e, place in self.at_limit.items():
            js = [j for j in sharing.at[e] if state.carries[j]]
            if len(js) > 1 and e not in tight:
                self.rows.append((place, self.total([(1.0, j) for j in js], m0), 1.0, place))
        for k, js in enumerate(sharing.connections):
            open_js = [j for j in js if state.carries[j]]
            if sharing.legs[k] or not open_js or k in state.idle:
                continue
            j = open_js[0]
            lone = [e for e, p in sharing.places(j) if state.count[p] == 1]
            lows = [i for i in (m0 + j, *(self.at_limit[e] for e in lone if e in limits)) if z[i] < INF]
            tops = [2 + j, *(self.at_want[e] for e in lone if e in wants)]
            top = max(tops, key=z.__getitem__)
            if lows and z[low := min(lows, key=z.__getitem__)] <= z[top]:
                self.rows.append((top, low, 1.0, low))
            if top == 2 + j:
                self.rows += [(top, other, 1.0, top) for other in tops[1:]]

    # ---- the rates

    def rates(self, requests, capacities, amounts, factors):
        """(the rate of each connection, the value of each flow). `NoValue` where the arm has none, as past its end: a
        step does not go there."""
        try:
            others = [
                arm.rates(list(requests), capacities, amounts, factors) and arm.last for arm in self.others
            ]
            found = self.found_rates(requests, capacities, amounts, factors)
        except ZeroDivisionError:
            raise NoValue('the levels of an arm have no value here') from None
        self.last = *self.last, others
        return found

    def found_rates(self, requests, capacities, amounts, factors):
        for j in self.mute:
            requests[j] = 0.0
        z = [0.0, 1.0, *requests, *capacities, *amounts]
        if self.factors:
            mine = [factors[j] for j in self.factors]
            z += [*mine, *(requests[j] * f for j, f in zip(self.factors, mine))]
        weights = requests
        if self.divided:
            weights = list(requests)
            for k, i in self.divided.items():
                for j in self.groups[k]:
                    weights[j] *= z[i]
        x, values = [0.0] * self.m, [0.0] * self.count
        for k, i, j in self.own:
            values[k] = x[j] = z[i]
        for k, a, b in self.parts:
            v = values[k] = z[a] if b is None else z[a] / z[b]
            for j in self.groups[k]:
                x[j] = v * requests[j]
        for k, i, sign, a, b in self.free:
            v = values[k] = sign * z[i]
            x[a], x[b] = (v, 0.0) if v > 0 else (0.0, -v)
        levels = [0.0] * self.levels
        for units, flows, places, fixed, own, more in self.steps:
            if len(units) == 1:
                left, weight = z[places[0]], 0.0
                for _, sign, j in fixed:
                    left -= sign * x[j]
                for _, _, sign, j in own:
                    weight += sign * weights[j]
                for _, _, sign, j in more:
                    weight += sign
                    left -= sign * requests[j]
                found = [left / weight]
            else:
                found = self.together(z, x, requests, weights, places, fixed, own, more)
            for u, level in zip(units, found):
                levels[u] = level
            for k, r, tied, j in flows:
                if j is None:
                    v = values[k] = found[r] * (z[self.divided[k]] if k in self.divided else 1.0)
                    for i in self.groups[k]:
                        x[i] = v * requests[i]
                else:
                    values[k] = x[j] = found[r] * weights[j] if tied else requests[j] + found[r]
        self.last = z, levels, values.copy(), x
        for k, sign, _ in self.routes:
            values[k] *= sign
        return x.copy(), values

    def together(self, z, x, requests, weights, places, fixed, own, more):
        """The levels of the units of a cycle."""
        n = len(places)
        b = np.array([z[i] for i in places])
        for r, sign, j in fixed:
            b[r] -= sign * x[j]
        for r, _, sign, j in more:
            b[r] -= sign * requests[j]
        entries = [sign * weights[j] for _, _, sign, j in own] + [sign for _, _, sign, _ in more]
        at = [r for r, *_ in (*own, *more)], [c for _, c, *_ in (*own, *more)]
        J = csc_matrix((entries, at), shape=(n, n))
        size = J.diagonal()
        if not (np.isfinite(b).all() and (size > 0).all()):
            raise ZeroDivisionError
        J = J / size
        if n > DENSE:
            solved = splu(csc_matrix(J))
            pivots, y = solved.U.diagonal(), solved.solve(b)
        else:
            J = np.asarray(J.todense())
            pivots, y = np.diag(lu_factor(J)[0]), np.linalg.solve(J, b)
        if np.abs(pivots).min() < REGULAR:
            raise Unproved('levels that have no inverse')
        return (y / size).tolist()

    # ---- the end

    def differences(self, states):
        """(how far each row holds at each of the states, the size of each row). A state is what `rates` kept."""
        if self.arrays is None:
            pairs = {
                what: np.array([(a, b) for w, a, b in self.derived if w == what], dtype=int).reshape(-1, 2)
                for what in (TIMES, PLUS, PART)
            }
            where = {
                what: np.array([n for n, row in enumerate(self.derived) if row[0] == what], dtype=int)
                for what in (TIMES, PLUS, PART, SUM, FORM)
            }
            sums = [row for row in self.derived if row[0] == SUM]
            matrix = csc_matrix(
                (
                    [s for _, signs, _ in sums for s in signs],
                    (
                        [n for n, (_, _, mine) in enumerate(sums) for _ in mine],
                        [i for _, _, mine in sums for i in mine],
                    ),
                ),
                shape=(len(sums), self.width),
            )
            rows = np.array([row[:2] + row[3:] for row in self.rows], dtype=int).reshape(-1, 3)
            self.arrays = pairs, where, matrix, rows, np.array([row[2] for row in self.rows])
        pairs, where, matrix, rows, signs = self.arrays
        base = np.array([[*z, *levels, *values, *x] for z, levels, values, x, _ in states], dtype=float)
        more = np.zeros((len(base), len(self.derived)))
        with np.errstate(all='ignore'):
            for what, function in ((TIMES, np.multiply), (PLUS, np.add), (PART, np.divide)):
                if len(where[what]):
                    a, b = pairs[what].T
                    more[:, where[what]] = function(base[:, a], base[:, b])
            if len(where[SUM]):
                more[:, where[SUM]] = (matrix @ np.where(np.isfinite(base), base, 0.0).T).T
            for n in where[FORM]:
                _, ds, products = self.derived[n]
                more[:, n] = sum(d * base[:, [2 + j for j in js]].prod(axis=1) for d, js in zip(ds, products))
            numbers = np.hstack([base, more])
            high, low = numbers[:, rows[:, 0]], signs * numbers[:, rows[:, 1]]
            off = high - low
            size = np.abs(np.stack([high, low, numbers[:, rows[:, 2]]])).max(axis=(0, 1), initial=0.0)
        endless = ~np.isfinite(size)
        if endless.any():
            off[:, endless], size[endless] = 1.0, 1.0
        more = [arm.differences([state[-1][n] for state in states]) for n, arm in enumerate(self.others)]
        if more:
            off, size = np.hstack([off, *(a for a, _ in more)]), np.hstack([size, *(b for _, b in more)])
        return off, size

    def holds(self, state, part):
        """Whether each row holds at one state, up to a part of its size."""
        off, size = self.differences([state])
        return bool((off[0] >= -part * size - 1e-300).all())

    def holder(self, rough, band):
        """What the rows say, as margins (`margins.py`). A row fails where it is below zero by a part of its size, or by
        the band of the rates."""

        def margins(states):
            off, size = self.differences(states)
            return off, np.maximum(EDGE * size, band), np.maximum(rough * size, band)

        met = defaultdict(list)
        for n, *key in self.members:
            met[n].append(('member', tuple(key)))
        return Holder(lambda: self.last, margins, met)
