"""A declared solver as the allocation of a set of flows.

**A whole solve.** At an instant the solve library (`napkin/engine/solve/`) gives the answer of the selection order,
with its own exact search (`searched`). The library is as it is: the search here calls its steps one by one, and
keeps what they say of the answer.

**Between two solves.** The answer rests on some bounds, rows and claims. While these stay the same, the unknowns
follow from the settings by linear equations (`Active`, `Follow`): the conditions of the least distance on the rows
and bounds that hold with equality. A step uses this and never solves a program.

**The certificate** says that this is the one selected answer. With coefficients that hold, the duals of each rank
hold too, so each rank keeps its optimum while the answer is on every pin of the rank. So what is left to ask is that
each other bound, row and claim holds, that the levels of fair sharing keep their order, that a claim that nothing
serves stays so, and that the multipliers of the two distances keep their signs. Each is a number that must stay
above zero (`Follow.margins`), and the component watches them as it watches its other guards. Where one ends, the
component decides again with a whole solve.
"""

from __future__ import annotations

import hashlib

import numpy as np
import scipy.sparse as sp

from napkin.core.errors import digits
from napkin.engine.failures import SimulationError
from napkin.engine.numerics import DISTANCE_REGULARIZATION
from napkin.engine.solve import (
    FLOW,
    INFEASIBLE,
    OTHER,
    SolveFailure,
    Solver,
    distance,
    exact,
    fair,
    ranked,
    solver,
)
from napkin.engine.solve.kept import Kept
from napkin.engine.solve.scaled import Scaled, dropped
from napkin.engine.timeline import network as engine
from napkin.engine.timeline.network import CLAIM_FLOOR

from . import NotCovered
from .allocate import LEGS, ROUTE, Unproved
from .emit import NoValue
from .flows import FlowSet
from .problem import Layout, Walk

SOLVER = 'solver'  # the kind of a `Decision` among the flows of a set
NEAR = 1e-9  # the part of its terms by which a margin may be below zero
LEAST = 1e-12  # the same, as a part of the largest rate of the set
EXACT = (
    100  # the weight of an equation in the certificate: it holds or it does not, so it is never near its edge
)
KEPT = 8  # the answers, and the patterns, that a set keeps
ROUND = 8 * 2.2e-16  # of the largest value of a program: what the exact solve of a basis leaves
ROUNDS = 30  # the systems that the search for the multipliers of one answer may solve
SOFT = 1e-10  # the weight of an unknown that a distance does not weigh, in the first solve of its system


class Decision:
    """A declared solver among the flows of a network: it meets no stock, and its outputs are its results. `local`
    gives the slot of the value of each flow by local sharing, where a set has a flow that the solver does not name.
    `basis` is where the next solve starts."""

    __slots__ = (
        'basis',
        'component',
        'connections',
        'kind',
        'local',
        'name',
        'number',
        'outputs',
        'primary',
        'statement',
    )

    def __init__(self, cells, statement):
        self.name, self.kind, self.statement = statement.declared.id, SOLVER, statement
        self.primary = cells.add(None, 0.0)
        self.outputs, self.connections, self.component = (self.primary, *statement.results), [], None
        self.number, self.local, self.basis = None, {}, None


def allocated(cells, flows, place, network, names):
    """The allocations of a connected set of flows, in the order in which a component finds them. The component gives
    their endpoints the tiers (`Component.rank`)."""
    decision = next((flow for flow in flows if flow.kind == SOLVER), None)
    flows = [flow for flow in flows if flow is not decision]
    if decision is None:
        return [FlowSet(flows, place, network.ends, names)]
    named, found = set(decision.statement.flows), []
    if any(flow.primary not in named for flow in flows):
        share = FlowSet(flows, place, network.ends, names)
        for flow in flows:
            if flow.primary not in decision.local:
                decision.local[flow.primary] = cells.add(None, 0.0)
        share.outputs = [decision.local[flow.primary] for flow in flows]
        share.counts = False
        found.append(share)
    return [*found, DecidedSet(cells, decision, flows, place, network.ends, names)]


# ---- a whole solve ----------------------------------------------------------------------------------------------


class _Probed(Kept):
    """An instance of HiGHS that keeps the last optimum of each cost: (the cost, its run, its number among the
    `stamps` of the face)."""

    face = None

    def set_cost(self, cost):
        super().set_cost(cost)
        self.costs = getattr(self, 'costs', [])
        self.costs.append((np.array(cost), None, None))

    def mend(self, run):
        self.rounded(run)
        found = super().mend(run)
        if found is not None and getattr(self, 'costs', None):
            self.costs[-1] = self.costs[-1][0], found, len(self.face.stamps)
            self.face.stamp(None)
        return found

    def rounded(self, run):
        """Put each value of a run that passes its bound by no more than the rounding of the largest value on it. The
        library measures a value against its own size, so a zero that is off by 1e-17 breaks its bound for it, and no
        pivot mends that."""
        if run.columns is None:
            return
        most = ROUND * np.abs(run.x).max(initial=0.0)
        for values, low, high in (
            (run.x, self.lower, self.upper), (run.row_value, self.row_lower, self.row_upper),
        ):  # fmt: skip
            near = np.clip(values, low, high)
            values[:] = np.where(np.abs(near - values) <= most, near, values)


class _Face(ranked.Face):
    """A face whose instances are kept for their optima (`_Probed`). `stamps` holds which columns and rows were
    equalities at each program of the ranks, and the run of a program of fair sharing."""

    def __init__(self, w):
        super().__init__(w)
        self.made, self.stamps = [], []

    def instance(self, start):
        made = _Probed(self.A, self.row_lower, self.row_upper, self.lower, self.upper, start.of(self))
        made.face = self
        self.made.append(made)
        return made

    def stamp(self, run):
        self.stamps.append((self.lower == self.upper, self.row_lower == self.row_upper, run))

    def born(self):
        """For each column and for each row, the number of the first stamp at which it was an equality."""
        columns, rows = np.zeros(len(self.lower), dtype=int), np.zeros(self.m, dtype=int)
        for column, row, _ in self.stamps:
            columns += ~column
            rows[: len(row)] += ~row
            rows[len(row) :] += 1
        return columns, rows


class _Start(ranked.Start):
    """A start that stamps the face at each program that it keeps."""

    def __init__(self, basis, face):
        super().__init__(basis)
        self.face = face

    def keep(self, run, n, m):
        super().keep(run, n, m)
        self.face.stamp(run)


class Search:
    """What a whole solve found: the answer `x`, the level of each claim, the last `face` of the ranks, and for each
    claim whether it could not change (`still`), the part of its tier in which it shares (`part`), and for one that
    nothing serves the optimum that says so (`probes`)."""

    def __init__(self, problem, basis, budgets):
        arrays = self.arrays = problem.arrays()
        count = len(arrays.request)
        self.levels, self.still = np.ones(count), np.zeros(count, dtype=bool)
        self.part, self.probes, self.face, self.basis = np.zeros(count, dtype=int), {}, None, basis
        solver._check_hard(arrays)
        w = self.w = Scaled(arrays)
        share = dropped(w.A)
        if share or (not arrays.m and solver._fully_served_targets(arrays, w)):
            self.x = Solver(budgets).solve(problem).x  # the library says it
            return
        face = self.face = _Face(w)
        start = _Start(None if basis is None else solver.Basis(*basis).on(w), face)
        optima = ranked.optimize(face, w, start)
        self.costs = [at for made in face.made for _, _, at in made.costs]  # the stamp of each objective
        self.rounds = {}  # {a tier: the numbers of the stamps of its programs}
        spent, full = fair._Spent(budgets.fair_programs), fair._full(w)
        for tier in np.unique(w.tier).tolist():
            chosen = np.flatnonzero(w.tier == tier)
            F, fixed = sp.csr_array(w.F[chosen]), face.lower == face.upper
            still = np.diff(F.indptr) == np.diff(sp.csr_array(F[:, fixed]).indptr)
            self.still[chosen] = still
            if not still.all():
                self.part[chosen] = fair._parts(face, F, ~still, ~fixed)
            face.made, first = [], len(face.stamps)
            self.levels[chosen] = fair._tier(face, F, full[chosen], tier, spent, start)
            self.rounds[tier] = [k for k in range(first, len(face.stamps)) if face.stamps[k][2] is not None]
            self.probed(chosen, F, face.made)
        if not start.ran:
            ranked.feasible(face, start)
        xi = distance.select(face, w, budgets)
        self.x = solver._answer(arrays, w, arrays.positive_parts(w.author(xi)), optima, self.levels).x
        kept = solver.Basis.of(arrays, start.basis)
        self.basis = None if kept is None else (kept.columns, kept.rows)

    def probed(self, chosen, F, made):
        """Keep the optimum that says that nothing serves a claim: the instance, and its duals."""
        for kept in made:
            for cost, run, at in getattr(kept, 'costs', ()):
                if run is None or run.objective < 0:
                    continue
                columns = np.flatnonzero(cost)
                for k in np.flatnonzero(self.levels[chosen] == 0).tolist():
                    a, b = F.indptr[k], F.indptr[k + 1]
                    if b - a == len(columns) and (F.indices[a:b] == columns).all():
                        ratio = -cost[columns] / F.data[a:b]
                        if np.ptp(ratio) <= 1e-12 * abs(ratio[0]):
                            self.probes[int(chosen[k])] = kept, run, at


# ---- the answer while its bounds, rows and claims hold ------------------------------------------------------------


class Active:
    """What an answer rests on, as data. An item is `(what, number)`: a column at its lower ('l') or upper ('u')
    bound, a row at its lower ('L') or upper ('U') bound, a claim served in full ('s') or not at all ('z'), or
    `('t', a claim, another)` for two claims with one level.

    `pins` hold for every answer of the ranks. `ones` and `twos` hold with equality by the distance of the flows, and
    of the others. `floors` and `zeros` are the claims served in full and not at all, `order` the leading claims of
    the levels of each part, the lowest level first, and `probes` the terms of the optimum of each claim that nothing
    serves. `pattern` and `fixed` say for which problem all this holds. Where the numbers that multiply the unknowns
    move, `fixed` is None, and `ranks` says for each rank what gives its duals: `(what, number, claims, before, new)`,
    with the items that were equalities before the rank and those that it made so. `what` is an objective ('C'), a
    claim that nothing serves ('z') or the `claims` of one level ('t')."""

    __slots__ = ('fixed', 'floors', 'ones', 'order', 'pattern', 'pins', 'probes', 'ranks', 'twos', 'zeros')

    def key(self):
        """What says that two of them are the same."""
        return (
            self.pattern,
            tuple(self.pins),
            tuple(self.ones),
            tuple(self.twos),
            tuple(map(tuple, self.order)),
        )


def signature(data):
    return hashlib.blake2b(data, digest_size=16).hexdigest()


SIGNS = {'l': 1.0, 'L': 1.0, 's': 1.0, 'u': -1.0, 'U': -1.0, 'z': -1.0}  # of the multiplier of an item


class Normals:
    """The rows of some items over the unknowns: an item holds where its row times the unknowns is its edge. For two
    claims with one level it says that each is served in proportion to its request."""

    def __init__(self, layout, items):
        n, m = layout.n, layout.m
        base = {'l': 0, 'u': 0, 'L': n, 'U': n, 's': n + m, 'z': n + m}
        self.shape, self.first = (len(items), n + m + len(layout.claims)), n + m
        plain = [(r, base[item[0]] + item[1]) for r, item in enumerate(items) if item[0] != 't']
        ties = [(r, n + m + item[1], n + m + item[2]) for r, item in enumerate(items) if item[0] == 't']
        self.plain = np.array(plain, dtype=int).reshape(-1, 2).T
        self.ties = np.array(ties, dtype=int).reshape(-1, 3).T
        self.unit = sp.eye_array(n, format='csr')

    def asked(self, point):
        """The requests of the two claims of each tie."""
        return point.request[self.ties[1:] - self.first]

    def at(self, point):
        r, a, b = self.ties
        mine, lead = self.asked(point)
        size = np.maximum(np.abs(mine), np.abs(lead))
        size = np.where(size > 0, size, 1.0)
        rows, columns = self.plain
        values = np.r_[np.ones(len(rows)), lead / size, -mine / size]
        pick = sp.csr_array((values, (np.r_[rows, r, r], np.r_[columns, a, b])), shape=self.shape)
        return sp.csr_array(pick @ sp.vstack([self.unit, point.A, point.F], format='csr'))


class Rank:
    """The duals of one rank at any state, where the numbers that multiply the unknowns move (`Active.ranks`). The
    optimum of a rank is where it is while its target is a sum of the rows of the items on which it rests, with the
    sign of its side for each item that is no equality before the rank. The least such sum is one linear system."""

    def __init__(self, layout, active, what, number, claims, before, new):
        self.what, self.number, self.layout = what, number, layout
        items = [*(('s', c) for c in claims), *new, *before]
        self.claims, self.signed = len(claims), len(claims) + len(new)
        self.asked = np.array(claims, dtype=int)
        self.normals, self.edges = Normals(layout, items), layout.edges_of(items)
        self.ways, self.key = np.array([SIGNS.get(item[0], 0.0) for item in items[: self.signed]]), None
        self.target = Normals(layout, [('z', number)]) if what == 'z' else None

    def margins(self, point, most, count):
        """See `Follow.margins`."""
        C = self.layout.C.of(point.numbers)
        key = point.A.data, point.F.data, C.data, point.request, point.scale
        if self.key is None or not all(np.array_equal(a, b) for a, b in zip(key, self.key)):
            count['factorizations'] += 1
            self.key = key
            self.duals(point, C)
        y, off, near = self.y, self.off, self.near
        values = self.ways * y[: self.signed]
        parts = [(values, NEAR * np.abs(values)), (EXACT * (near - off), near)]
        if self.what == 'z':
            terms = y / self.size * point.edges[self.edges]
            parts.append((np.array([terms.sum()]), np.array([NEAR * np.abs(terms).sum() + LEAST * most])))
        return np.concatenate([m for m, _ in parts]), np.concatenate([t for _, t in parts])

    def duals(self, point, C):
        """The multiplier of each item, and how far their sum is from the target of the rank."""
        n, rows = self.layout.n, self.normals.shape[0]
        M, extra = self.normals.at(point), np.zeros(rows)
        target, one = np.zeros(n), 0.0
        if self.what == 'C':
            target = C[[self.number]].toarray()[0]
        elif self.what == 'z':
            target = -self.target.at(point).toarray()[0]
        else:  # the levels rise together, so the duals of the claims weigh one level
            asked, one = point.request[self.asked], 1.0
            extra[: self.claims] = asked
        scale = point.scale if self.what != 't' else point.scale / asked.max()
        extra /= 1.0 if self.what != 't' else asked.max()
        M = sp.csr_array(sp.hstack([M @ sp.diags_array(scale), extra[:, None]]))
        target = np.r_[target * scale, one]
        by = max(np.abs(target).max(), 1e-300)
        size, filled = np.ones(rows), np.flatnonzero(np.diff(M.indptr))
        if len(filled):
            size[filled] = np.maximum.reduceat(np.abs(M.data), M.indptr[filled])
        M = sp.csr_array(sp.diags_array(1.0 / size) @ M)
        whole = sp.block_array([[sp.eye_array(n + 1), M.T], [M, sp.csr_array((rows, rows))]], format='csc')
        shift = np.r_[np.zeros(n + 1), np.full(rows, -DISTANCE_REGULARIZATION)]
        z = exact.Factor(whole, sp.csc_array(whole + sp.diags_array(shift))).solve(
            np.r_[target / by, np.zeros(rows)]
        )
        self.y, self.size = z[n + 1 :] * by, size
        sums = abs(M).T @ np.abs(z[n + 1 :])
        self.off, self.near = np.abs(z[: n + 1]), NEAR * (sums + np.abs(target) / by) + LEAST


class System:
    """The least distance with some items held with equality: of the flows, or, with the flows at given values, of the
    others. Which columns an item fixes and which rows are left is the same at each state; what is made of the
    coefficients stays while they do."""

    def __init__(self, layout, items, weighed, given):
        self.layout, self.items, self.weighed, self.given = layout, items, weighed, given
        F, n = layout.F, layout.n
        self.edges = layout.edges_of(items)
        single = np.diff(F.indptr) == 1
        fixed = np.zeros(n, dtype=bool) if given is None else given.copy()
        columns, rows = [], []  # (the item, its column, the place of its coefficient or -1), the other items
        for k, (what, i, *_) in enumerate(items):
            if what in 'sz' and single[i]:
                j, by = int(F.indices[F.indptr[i]]), int(F.at[F.indptr[i]])
            elif what in 'lu':
                j, by = i, -1
            else:
                rows.append(k)
                continue
            if not fixed[j]:
                fixed[j] = True
                columns.append((k, j, by))
        self.column = np.array(columns, dtype=int).reshape(-1, 3).T
        self.rows, self.free, self.key = np.array(rows, dtype=int), np.flatnonzero(~fixed), None
        self.weight = weighed[self.free] * 1.0
        self.normals = Normals(layout, [items[k] for k in rows])

    def coefficients(self, point, count):
        """Make the rows and the factorized conditions again where their numbers changed."""
        key = point.A.data, point.F.data, self.normals.asked(point), point.scale
        if self.key is not None and all(a is b or np.array_equal(a, b) for a, b in zip(key, self.key)):
            return
        self.key = key
        factors = self.column[2]
        self.by = np.where(factors < 0, 1.0, point.numbers[factors])
        self.N = self.normals.at(point)
        self.scale = point.scale[self.free]
        M = sp.csr_array(self.N[:, self.free] @ sp.diags_array(self.scale))
        size, filled = np.zeros(len(self.rows)), np.flatnonzero(np.diff(M.indptr))
        size[filled] = np.maximum.reduceat(np.abs(M.data), M.indptr[filled]) if len(filled) else 0.0
        self.held = np.flatnonzero(size > 0)
        self.row_by = 1.0 / size[self.held]
        M = sp.csr_array(sp.diags_array(self.row_by) @ M[self.held])
        self.turned = sp.csr_array(self.N[self.held].T)
        self.factor, k, rows = None, len(self.free), len(self.held)
        if k and (rows or not self.weight.all()):
            count['factorizations'] += 1
            nothing = sp.csr_array((rows, rows))
            whole = sp.block_array([[sp.diags_array(self.weight), M.T], [M, nothing]], format='csc')
            shift = np.r_[np.where(self.weight > 0, 0.0, SOFT), np.full(rows, -DISTANCE_REGULARIZATION)]
            self.factor = exact.Factor(whole, sp.csc_array(whole + sp.diags_array(shift)))

    def solve(self, point, count, x=None):
        """(the unknowns, the multiplier of each item) at a state."""
        self.coefficients(point, count)
        edges, target = point.edges[self.edges], point.target
        found = np.zeros(self.layout.n) if x is None else np.where(self.given, x, 0.0)
        items, places, _ = self.column
        found[places] = edges[items] / self.by
        multipliers, y = np.zeros(len(self.items)), None
        if len(self.free):
            z = right = self.weight * target[self.free] / self.scale
            if self.factor is not None:
                rows = (edges[self.rows] - self.N @ found)[self.held] * self.row_by
                z = self.factor.solve(np.r_[right, rows])
                y = z[len(self.free) :] * self.row_by
            found[self.free] = z[: len(self.free)] * self.scale
        pull = self.weighed * (found - target) / point.scale
        if y is not None:
            pull = pull + (self.turned @ y) * point.scale
            multipliers[self.rows[self.held]] = -y
        multipliers[items] = pull[places] / self.by
        return found, multipliers


class Follow:
    """The answer of an `Active` at any state, for the numbers of a problem (`problem.Point`)."""

    def __init__(self, layout, active, count):
        self.layout, self.active, self.count = layout, active, count
        self.flow, self.other = layout.kind == FLOW, layout.kind == OTHER
        self.first = self.second = self.places = None

    # ---- the equations

    def solved(self, items, point, x=None):
        """`System.solve` for items that are asked for once."""
        weighed, given = (self.flow, None) if x is None else (self.other, self.flow)
        return System(self.layout, items, weighed, given).solve(point, self.count, x)

    def systems(self):
        """Make the two distances of the present items."""
        active = self.active
        items = [*active.pins, *active.ones]
        self.first = System(self.layout, items, self.flow, None)
        if self.other.any():
            self.second = System(self.layout, [*items, *active.twos], self.other, self.flow)

    def answer(self, point):
        """(the unknowns, the multipliers of `ones`, those of `twos`)."""
        if self.first is None:
            self.systems()
        pins, ones = len(self.active.pins), len(self.active.ones)
        x, first = self.first.solve(point, self.count)
        second = np.zeros(0)
        if self.second is not None:
            x, second = self.second.solve(point, self.count, x)
            second = second[pins + ones :]
        parts = self.layout.first
        if parts:  # a positive part that no rank weighs can be anywhere above its value
            for a, b in zip(self.layout.levels, self.layout.levels[1:]):
                rows = point.A[a:b]
                first_part = self.layout.n - parts
                x[first_part + a : first_part + b] = 0.0
                x[first_part + a : first_part + b] = np.maximum(0.0, point.row_lower[a:b] - rows @ x)
        return x, first[pins:], second

    # ---- the certificate

    def margins(self, point, V, found):
        """(the numbers of the certificate, how far each may be below zero). `found` is what `answer` gives."""
        x, first, second = found
        layout, active = self.layout, self.active
        A, F = point.A, point.F
        there = np.abs(x)
        most = max(there[self.flow].max(initial=0.0), np.abs(point.target[self.flow]).max(initial=0.0))
        each = np.where(self.other, point.scale, most)
        reach = NEAR * there + LEAST * each
        if self.places is None:
            self.watch(point)
        low, high, row_low, row_high = self.places
        ax, ar = A @ x, point.A_size @ reach
        fx, fr = F @ x, point.F_size @ reach
        parts = [
            (x[low] - point.lower[low], reach[low] + NEAR * np.abs(point.lower[low])),
            (point.upper[high] - x[high], reach[high] + NEAR * np.abs(point.upper[high])),
            (ax[row_low] - point.row_lower[row_low], ar[row_low] + NEAR * np.abs(point.row_lower[row_low])),
            (
                point.row_upper[row_high] - ax[row_high],
                ar[row_high] + NEAR * np.abs(point.row_upper[row_high]),
            ),
            (
                fx[active.floors] - point.request[active.floors],
                fr[active.floors] + NEAR * point.request[active.floors],
            ),
            (-fx[active.zeros], fr[active.zeros]),
        ]
        for claims in active.order:
            served, asked, near = fx[claims], point.request[claims], fr[claims]
            a, b = slice(None, -1), slice(1, None)
            parts.append(
                (served[b] * asked[a] - served[a] * asked[b], near[b] * asked[a] + near[a] * asked[b])
            )
            parts.append((asked[-1:] - served[-1:], near[-1:] + NEAR * asked[-1:]))
        for ways, multipliers, size in zip(self.ways, (first, second), (most, 1.0)):
            values = ways * multipliers
            parts.append((values, NEAR * np.abs(values) + 1e-10 * size))
        parts.append(self.rested(point, x, ax, fx, ar, fr))
        if active.probes and active.fixed is not None:
            parts.append(self.unserved(point, most))
        if active.fixed is None:
            parts += [rank.margins(point, most, self.count) for rank in self.ranks]
            parts.append((point.numbers[layout.convex], np.zeros(len(layout.convex))))
        slots, ways = layout.ways
        parts.append(
            (np.array([V[i] for i in slots], dtype=float) * ways, np.full(len(slots), LEAST * most + 1e-300))
        )
        return np.concatenate([m for m, _ in parts]), np.concatenate([t for _, t in parts]) + 1e-300

    def watch(self, point):
        """Make what the certificate reads: the bounds and the rows that must hold and that the answer does not rest
        on, the items on which it rests, and the optimum of each claim that nothing serves."""
        active, layout = self.active, self.layout
        items = [*active.pins, *active.ones, *active.twos]
        held = {what: [i for w, i, *_ in items if w == what] for what in 'luLU'}
        same = point.row_lower == point.row_upper
        self.places = []
        for what, edge in (
            ('l', point.lower), ('u', point.upper), ('L', point.row_lower), ('U', point.row_upper),
        ):  # fmt: skip
            there = np.isfinite(edge)
            there[held[what]] = False
            self.places.append(np.flatnonzero(there & ~same if what in 'LU' else there))
        n, m = layout.n, layout.m
        base = {'l': 0, 'u': 0, 'L': n, 'U': n, 's': n + m, 'z': n + m}
        plain = [k for k, item in enumerate(items) if item[0] != 't']
        self.rests = np.array([base[items[k][0]] + items[k][1] for k in plain], dtype=int)
        self.rest_edges = layout.edges_of([items[k] for k in plain])
        self.ties = np.array([item[1:] for item in items if item[0] == 't'], dtype=int).reshape(-1, 2).T
        self.ways = [np.array([SIGNS[item[0]] for item in part]) for part in (active.ones, active.twos)]
        terms = [(k, w, item) for k, probe in enumerate(active.probes) for w, item in probe]
        self.probes = np.array([k for k, _, _ in terms], dtype=int)
        self.ranks = [Rank(layout, active, *rank) for rank in active.ranks]
        self.probe_by = np.array([w for _, w, _ in terms], dtype=float)
        self.probe_edges = layout.edges_of([item for _, _, item in terms])
        single = np.diff(layout.F.indptr) == 1
        places = [
            layout.F.at[layout.F.indptr[item[1]]] if item and item[0] == 's' and single[item[1]] else -1
            for _, _, item in terms
        ]
        self.probe_places = np.array(places, dtype=int)

    def rested(self, point, x, ax, fx, ar, fr):
        """How far each item that the answer rests on is from holding, as a margin: a system whose rows contradict
        one another has no answer. One that holds is far from its edge."""
        values, sizes = np.r_[x, ax, fx][self.rests], np.r_[np.zeros(len(x)), ar, fr][self.rests]
        edges = point.edges[self.rest_edges]
        near = sizes + NEAR * np.abs(edges) + LEAST * np.abs(x).max(initial=0.0)
        a, b = self.ties
        asked = point.request
        off = np.abs(fx[a] * asked[b] - fx[b] * asked[a])
        width = fr[a] * asked[b] + fr[b] * asked[a]
        return EXACT * np.r_[near - np.abs(values - edges), width - off], np.r_[near, width]

    def unserved(self, point, most):
        """The optimum of each claim that nothing serves, as a sum over bounds: it must stay at zero or above."""
        edges = point.edges[self.probe_edges]
        by = np.where(self.probe_places < 0, 1.0, point.numbers[self.probe_places])
        values, count = self.probe_by * edges / by, len(self.active.probes)
        size = NEAR * np.bincount(self.probes, np.abs(values), count) + LEAST * most
        return np.bincount(self.probes, values, count), size

    # ---- the search of what an answer rests on

    def tight(self, point, x, pinned):
        """The items, no pins, on which the answer x is."""
        active = self.active
        most = max(np.abs(x[self.flow]).max(initial=0.0), np.abs(point.target[self.flow]).max(initial=0.0))
        reach = 10 * (NEAR * np.abs(x) + LEAST * np.where(self.other, point.scale, most))
        A, F = point.A, point.F
        ax, ar, fx, fr = A @ x, point.A_size @ reach, F @ x, point.F_size @ reach
        found = []
        columns = {i for what, i in pinned if what in 'lu'}
        rows = {i for what, i in pinned if what in 'LU'}
        for what, value, edge, near, out in (
            ('l', x, point.lower, reach, columns), ('u', x, point.upper, reach, columns),
            ('L', ax, point.row_lower, ar, rows), ('U', ax, point.row_upper, ar, rows),
        ):  # fmt: skip
            with np.errstate(invalid='ignore'):
                close = np.isfinite(edge) & (np.abs(value - edge) <= near + 10 * NEAR * np.abs(edge))
            found += [(what, i) for i in np.flatnonzero(close).tolist() if i not in out]
        for what, claims, edge in (
            ('s', active.floors, point.request),
            ('z', active.zeros, np.zeros(len(fx))),
        ):
            found += [
                (what, c)
                for c in claims
                if (what, c) not in pinned and abs(fx[c] - edge[c]) <= fr[c] + 10 * NEAR * abs(edge[c])
            ]
        return found

    def weigh(self, point, x, tight):
        """Find which of the items `tight` the two distances press on: those whose multiplier has the sign of its side.
        An item with none, or with the other sign, is let go. Whether the answer is still `x`."""
        active = self.active
        first = None
        for stage in ('ones', 'twos'):
            if stage == 'twos' and not self.other.any():
                break
            kept = [item for item in tight if item not in active.ones]
            weighed = self.flow if stage == 'ones' else self.other
            size = max(np.abs((x - point.target) / point.scale)[weighed].max(initial=0.0), 0.0)
            for _ in range(ROUNDS):
                items = [*active.pins, *active.ones, *kept]
                found, multipliers = self.solved(items, point, first)
                mine = multipliers[len(items) - len(kept) :] * np.array([SIGNS[what] for what, _ in kept])
                worst = mine.min(initial=0.0)
                if worst >= -1e-10 * size - 1e-300:
                    kept = [item for item, v in zip(kept, mine) if v > 1e-10 * size + 1e-300]
                    break
                kept = [item for item, v in zip(kept, mine) if v > 0.5 * worst and v != 0]
            else:
                return False
            setattr(active, stage, kept)
            if first is None:
                first = found
        self.first = self.second = self.places = None  # they are of other items
        found = self.answer(point)[0]
        off = np.abs(found - x) / point.scale
        return bool(
            (off <= 1e-6 * (1.0 + np.abs(x / point.scale).max(initial=0.0)))[self.flow | self.other].all()
        )


def follow(layout, point, V, search, count, loose):
    """(the `Active` of an answer, its `Follow`), or None where no certificate is found within `ROUNDS`. `loose`: a
    number that multiplies an unknown moves, so the certificate finds the duals of the ranks at each state."""
    if np.isnan(search.levels).any():
        return None  # a claim that is too small for the programs has no level
    w, face, x, levels = search.w, search.face, search.x, search.levels
    active = Active()
    active.pattern, active.fixed = layout.pattern, signature(point.fixed())
    active.pins, active.ones, active.twos, active.order, active.probes = [], [], [], [], []
    active.ranks = []
    live = ~search.still
    if loose:
        active.fixed = None
    if search.face is None:
        active.floors, active.zeros = list(range(len(levels))), []
        active.pins = [('l', j) for j in np.flatnonzero(point.lower == point.upper).tolist()]
    else:
        zero = np.array([k in search.probes for k in range(len(levels))], dtype=bool)
        active.zeros = np.flatnonzero(zero).tolist()
        active.floors = np.flatnonzero(live & ~zero & (levels == 1.0)).tolist()
        shared = {}
        for c in np.flatnonzero(live & ~zero & (levels != 1.0)).tolist():
            key = int(w.tier[c]), int(search.part[c])
            shared.setdefault(key, {}).setdefault(float(levels[c]), []).append(c)
        for groups in shared.values():
            active.order.append([groups[level][0] for level in sorted(groups)])
            active.pins += [('t', c, mine[0]) for mine in groups.values() for c in mine[1:]]
        owners = _Owners(w, active)
        active.pins += owners.pins(face, point)
        for c in active.zeros:
            terms = owners.terms(*search.probes[c][:2])
            if terms is None:
                return None
            active.probes.append(terms)
        if loose:
            active.fixed, active.ranks = None, owners.ranks(search, active, shared)
            if active.ranks is None:
                return None
    made = Follow(layout, active, count)
    pinned = {item[:2] for item in active.pins}
    tight = made.tight(point, x, pinned)
    try:
        if not made.weigh(point, x, tight):
            return None
        m, near = made.margins(point, V, made.answer(point))
    except exact.Singular:
        return None
    return (active, made) if (m >= -10 * near).all() else None


class _Owners:
    """Which bound, row or claim of a problem gave a number of the last face."""

    def __init__(self, w, active):
        self.w, F = w, w.F
        self.floor = {}  # {column: [(the value at which a claim of this column is served in full, the claim)]}
        full = fair._full(w)
        for c in active.floors:
            if not np.isnan(full[c]):
                self.floor.setdefault(int(F.indices[F.indptr[c]]), []).append((full[c], c))
        self.zero = {}
        for c in active.zeros:
            if not np.isnan(full[c]):
                self.zero.setdefault(int(F.indices[F.indptr[c]]), []).append(c)
        self.rows = {}  # {the columns of a claim of more columns: [the claim]}
        for what, claims in (('s', active.floors), ('z', active.zeros)):
            for c in claims:
                if np.isnan(full[c]):
                    a, b = F.indptr[c], F.indptr[c + 1]
                    self.rows.setdefault(F.indices[a:b].tobytes(), []).append((what, c, F.data[a:b]))

    def column(self, j, v):
        """The item that gave column j the number v."""
        w = self.w
        if v == w.lower[j]:
            return 'l', j
        if v == w.upper[j]:
            return 'u', j
        for full, c in self.floor.get(j, ()):
            if v == full:
                return 's', c
        return ('z', self.zero[j][0]) if v == 0 and j in self.zero else None

    def row(self, face, i, v):
        """The item that gave row i the number v; a tie of two levels gives None."""
        w = self.w
        if i < w.m:
            return ('L', i) if v == w.row_lower[i] else ('U', i)
        a, b = face.A.indptr[i], face.A.indptr[i + 1]
        for what, c, data in self.rows.get(face.A.indices[a:b].tobytes(), ()):
            ratio = face.A.data[a:b] / data
            if np.ptp(ratio) <= 1e-12 * abs(ratio[0]) and (what == 's') == (v != 0):
                return what, c
        return None

    def pins(self, face, point):
        """The items that every answer of the ranks meets."""
        found = []
        for j in np.flatnonzero(face.lower == face.upper).tolist():
            found.append(('l', j) if point.lower[j] == point.upper[j] else self.column(j, face.lower[j]))
        for i in np.flatnonzero(face.row_lower == face.row_upper).tolist():
            found.append(('L', i) if i < self.w.m and point.row_lower[i] == point.row_upper[i] else None)
            if found[-1] is None:
                found[-1] = self.row(face, i, face.row_lower[i])
        return [item for item in found if item is not None]

    def ranks(self, search, active, shared):
        """What gives the duals of each rank (`Active.ranks`), or None where the programs do not say it."""
        face = search.face
        columns, rows = face.born()
        born = {}
        for item in active.pins:
            if item[0] in 'lu':
                born[item] = columns[item[1]]
            elif item[0] in 'LU':
                born[item] = rows[item[1]]
        for j in np.flatnonzero(face.lower == face.upper).tolist():
            item = self.column(j, face.lower[j])
            if item is not None and item not in born:
                born[item] = columns[j]
        for i in range(self.w.m, face.m):
            item = self.row(face, i, face.row_lower[i]) if face.row_lower[i] == face.row_upper[i] else None
            if item is not None:
                born[item] = rows[i]
        found = []
        for (tier, part), groups in shared.items():
            for level, claims in groups.items():
                n = len(face.lower) + part
                at = [k for k in search.rounds[tier] if face.stamps[k][2].x[n] == level]
                if not at:
                    return None
                born.update((('t', c, claims[0]), at[-1] + 1) for c in claims[1:])
                found.append(('t', 0, tuple(claims), at[0], at[-1] + 1))
        found += [('C', k, (), at, at + 1) for k, at in enumerate(search.costs)]
        there = set(active.pins)
        pins = {item: b for item, b in born.items() if item in there}
        made = [
            (
                what, number, claims,
                [item for item, b in pins.items() if b <= first],
                [item for item, b in pins.items() if first < b <= last and item[0] != 't'],
            )
            for what, number, claims, first, last in found
        ]  # fmt: skip
        for c in active.zeros:
            kept, run, at = search.probes[c]
            before = [item for item, b in pins.items() if b <= at]
            new = self.support(kept, run)
            if new is None:
                return None
            there = set(before)
            made.append(('z', c, (), before, [item for item in new if item not in there]))
        return made

    def support(self, kept, run):
        """The items on which the optimum of a program rests, or None where a number has no item."""
        found = []
        for j in np.flatnonzero(np.abs(run.d) > 1e-12).tolist():
            found.append(self.column(j, (kept.lower if run.d[j] > 0 else kept.upper)[j]))
        for i in np.flatnonzero(np.abs(run.y) > 1e-12).tolist():
            v = (kept.row_lower if run.y[i] > 0 else kept.row_upper)[i]
            item = self.row(kept, i, v)
            if item is not None or v != 0:  # none: two claims with one level, an equality before
                found.append(item)
        return None if None in found else found

    def terms(self, kept, run):
        """The optimum of a program as a sum over bounds: pairs of a weight and an item, or None for a number."""
        w, found = self.w, []
        for j in np.flatnonzero(run.d != 0).tolist():
            v = (kept.lower if run.d[j] > 0 else kept.upper)[j]
            if abs(run.d[j]) <= 1e-12 or not np.isfinite(v):
                continue
            item = self.column(j, v)
            if item is None:
                return None
            if item[0] != 'z':
                found.append((float(run.d[j] / w.scale[j]), item))
        for i in np.flatnonzero(run.y != 0).tolist():
            v = (kept.row_lower if run.y[i] > 0 else kept.row_upper)[i]
            if abs(run.y[i]) <= 1e-12 or not np.isfinite(v):
                continue
            if i < w.m:
                found.append((float(run.y[i] * w.row_scale[i]), self.row(kept, i, v)))
            elif v:
                found.append((float(run.y[i] * v), ('1',)))
        return found


class Unsolved(Unproved):
    """The equations of what an answer rests on have no one solution at a state of a step."""

    what = 'a moving solver whose equations have no one solution'


# ---- the set ----------------------------------------------------------------------------------------------------


class DecidedSet(FlowSet):
    """The flows of a connected set whose rates a declared solver gives. `undecided` gives the slot of the value by
    local sharing of each flow that the solver does not name. `active` is what the present answer rests on. `way`
    says how to find an answer at an instant (`Component.lead`): None gives it, 'look' finds what it rests on too,
    and 'keep' uses `active` whether its certificate holds or not."""

    decides = True

    def __init__(self, cells, decision, flows, place, ends, names):
        super().__init__(flows, place, ends, names)
        self.cells, self.decision, self.statement = cells, decision, decision.statement
        self.names, self.conns = [flow.name for flow in flows], [c.name for c in self.connections]
        self.statement.scan()
        self.outputs = [*self.outputs, *self.statement.results]
        named = set(self.statement.flows)
        self.undecided = {
            k: decision.local[flow.primary] for k, flow in enumerate(flows) if flow.primary not in named
        }
        self.active, self.found, self.way, self.solved = None, {}, None, 0
        self.values, self.still = [], False  # of its outputs, and whether they hold
        self.origin = (
            None  # the last problem that a whole solve answered, and the basis from which it started
        )
        self.layouts, self.walks, self.follows, self.last, self.margin = {}, [], None, None, None

    def more(self):
        """The slots that the problem reads and that are no requests or capacities."""
        return [*self.statement.reads, *self.undecided.values()]

    def moves(self, moving):
        """Whether a setting of the solver moves; while none does, its answer holds."""
        self.still = not any(moving[i] for i in (*self.settings(), *self.more()))
        return not self.still

    def ranked(self):
        """See `FlowSet.ranked`."""
        self.layouts, self.active, self.origin, self.last, self.found = {}, None, None, None, {}

    # ---- the problem at a state

    def layout(self, V, H):
        """The layout of the pattern of a state."""
        asks = tuple((-V[i] if back else V[i]) > CLAIM_FLOOR for i, back in zip(self.requests, self.backward))
        opens = tuple(i is None or V[i] > 0 for i in self.capacities)
        wants = tuple(V[i] > CLAIM_FLOOR for _, i, _ in self.wants)
        rooms = tuple(V[i] > 0 for _, i, _ in self.limits)
        for ((side, s), i, js), asked in zip(self.wants, wants):
            route = next((j for j in js if self.connections[j].flow.kind == ROUTE), None)
            if asked and i in self.barred and route is not None:
                net = self.sharing.engine_network()
                words = engine.no_request(net, side, s, self.sharing.owner[route], self.statement.where)
                raise SimulationError(words, kind='solver_language')
        walk = next((walk for walk in self.walks if walk.holds(V)), None)
        if walk is None:
            walk = Walk(self.statement)
            self.walks = [walk, *self.walks[: KEPT - 1]]
        answers = tuple(walk.tests.items()), tuple(walk.kept.items())
        return self.laid((tuple(H[s] for s in self.stocks), asks, opens, wants, rooms, *answers), walk)

    def laid(self, pattern, walk=None):
        """The layout of a pattern, made once."""
        found = self.layouts.get(pattern)
        if found is None:
            if len(self.layouts) >= KEPT:
                self.layouts.clear()
            self.cells.run.count['layouts'] += 1
            found = self.layouts[pattern] = Layout(self, pattern, walk)
        return found

    # ---- the answer

    def rates(self, V, H, instant):
        """See `FlowSet.rates`."""
        if instant and self.way != 'keep':
            layout, x = self.decided(V, H)
            self.values = [float(x[c]) for c in layout.out]
        elif not self.still:
            layout, x = self.followed(V)
            self.values = [float(x[c]) for c in layout.out]
        for i, v in zip(self.outputs, self.values):
            V[i] = v
        rates = []
        for i, kind, js in zip(self.outputs, self.kinds, self.groups):
            v = V[i]
            if kind == ROUTE:
                rates += [max(v, 0.0), max(-v, 0.0)]
            elif kind == LEGS:
                rates += [v * max(V[self.requests[j]], 0.0) for j in js]
            else:
                rates.append(v)
        return rates

    def loose(self, layout):
        """Whether a number that multiplies an unknown moves."""
        return any(self.cells.moving[i] for i in layout.by)

    def follower(self, layout):
        """The equations of the present `active`."""
        if (
            self.follows is None
            or self.follows.active is not self.active
            or self.follows.layout is not layout
        ):
            self.follows = Follow(layout, self.active, self.cells.run.count)
        return self.follows

    def followed(self, V):
        """The answer by the active set, inside a step."""
        if self.active is None:
            raise NotCovered('a moving solver whose answer has no certificate')
        layout = self.laid(self.active.pattern)
        point, follower = layout.at(V), self.follower(layout)
        self.cells.run.count['followed'] += 1
        try:
            found = follower.answer(point)
        except exact.Singular:
            raise Unsolved from None
        self.margin = lambda: follower.margins(point, V, found)
        return layout, found[0]

    def covers(self, layout, point, V, clear=-1.0):
        """The answer by the active set where its certificate holds at a point, or None. Each number of the
        certificate must be above `clear` times what it may be off."""
        active = self.active
        if active is None or active.pattern != layout.pattern:
            return None
        if active.fixed != (None if self.loose(layout) else signature(point.fixed())):
            return None
        follower = self.follower(layout)
        try:
            found = follower.answer(point)
        except exact.Singular:
            return None
        m, near = follower.margins(point, V, found)
        return found[0] if (m >= clear * near).all() else None

    def steady(self, V, H):
        """Whether the present `active` gives the answer at a state, with nothing on its edge."""
        if self.active is None:
            return False
        layout = self.layout(V, H)
        return self.covers(layout, layout.at(V), V, 10.0) is not None

    def decided(self, V, H):
        """The answer at an instant: a kept one of the same problem, one whose certificate holds, or a new one."""
        self.statement.refer()
        if not self.statement.same():
            raise NotCovered('a collection of a solver that gains or loses a member')
        layout = self.layout(V, H)
        point, count = layout.at(V), self.cells.run.count
        if np.isnan(point.numbers).any():
            raise NoValue('a number of a problem that has no value')
        x = self.covers(layout, point, V)
        if x is not None:
            count['reused'] += 1
            return layout, x
        key = signature(repr(layout.pattern).encode() + point.numbers.tobytes())
        x = self.found.get(key)
        if x is None or (self.way and (self.origin is None or self.origin[0] != key)):
            count['solves'] += 1
            self.solved += 1
            self.origin, self.last = (key, self.decision.basis), None
            self.last = self.search(point)
            self.decision.basis = self.last.basis
            x = self.found[key] = self.last.x.tolist()
            while len(self.found) > KEPT:
                del self.found[next(iter(self.found))]
        if self.way:
            if self.last is None:  # after a resume: the same solve again, from the same basis
                self.last = self.search(point)
            made = follow(layout, point, V, self.last, count, self.loose(layout))
            if made is None:
                raise NotCovered('a moving solver whose answer has no certificate')
            self.active, self.follows = made
        return layout, x

    def search(self, point):
        """The whole solve of the last problem (`origin`)."""
        run, name = self.cells.run, self.statement.declared.id
        problem = point.problem()
        try:
            return Search(problem, self.origin[1], run.configuration.budgets)
        except SolveFailure as failure:
            words = ''
            if failure.name == INFEASIBLE and self.undecided:
                there = ', '.join(self.names[k] for k in self.undecided)
                words = f'; the flows that it does not name keep local sharing ({there})'
            raise SimulationError(
                f'the solver {name} cannot answer at t = {digits(float(self.cells.V[0]))} h: {failure}{words}',
                kind='solve_failed',
                details={'solve': failure.name, 'step': failure.step},
            ) from None
