"""A declared solver as the allocation of a set of flows.

**A whole solve.** At an instant the solve library (`napkin/engine/solve/`) gives the answer of the selection order,
with its own exact search, and says what the answer rests on (`solve/account.py`).

**Between two solves.** The answer rests on some bounds, rows and claims. While these stay the same, the unknowns
follow from the settings by linear equations (`Active`, `Follow`): the conditions of the least distance on the rows
and bounds that hold with equality. A step uses this and never solves a program.

**The certificate** says that this is the one selected answer. With coefficients that hold, the duals of each rank
hold too, so each rank keeps its optimum while the answer is on every pin of the rank. So what is left to ask is that
each other bound, row and claim holds, that the levels of fair sharing keep their order, that a claim that nothing
serves stays so, and that the multipliers of the two distances keep their signs. Each is a number that must stay
above zero (`Follow.margins`), and the component watches them as it watches its other guards.

**Where a number ends**, the component decides again. A bound, a row or a claim that the answer passes joins what it
rests on, and one whose multiplier has the wrong sign leaves it (`turned`): the ranks stay as they are. The
certificate proves what is found, as it proves the answer of a whole solve. Only where it does not hold, as where the
ranks themselves change, is there a whole solve.
"""

from __future__ import annotations

import hashlib
from functools import lru_cache
from itertools import chain

import numpy as np
import scipy.sparse as sp
from scipy.sparse.csgraph import connected_components

from napkin.core.errors import digits
from napkin.engine.failures import SimulationError
from napkin.engine.numerics import DISTANCE_REGULARIZATION, EXACT_DENSE, SUM_ROUNDOFF
from napkin.engine.solve import (
    DROPPED,
    FLOW,
    INFEASIBLE,
    INTERNAL,
    OTHER,
    UNBOUNDED,
    SolveFailure,
    Solver,
    exact,
)
from napkin.engine.solve.highs import SMALLEST
from napkin.engine.solve.scaled import row_max
from napkin.engine.solve.solver import Basis
from napkin.engine.timeline import network as engine
from napkin.engine.timeline.network import CLAIM_FLOOR

from . import NotCovered
from .allocate import LEGS, ROUTE, Unproved
from .emit import NoValue
from .flows import FlowSet
from .margins import PAST, ROUGH
from .problem import LEAST, Layout, Walk

SOLVER = 'solver'  # the kind of a `Decision` among the flows of a set
NEAR = 1e-9  # the part of its size by which a value of the solve library may be off its bound
EXACT = (
    100  # the weight of an equation in the certificate: it holds or it does not, so it is never near its edge
)
KEPT = 8  # the answers, and the patterns, that a set keeps
ROUNDS = 30  # the systems that the search for the multipliers of one answer may solve
SOFT = 1e-10  # the weight of an unknown that a distance does not weigh, and of what the sum of a rank misses


def sized(size, least=0.0):
    """How large a value is, as a row for each: the size of the terms that give it, and the least size that counts."""
    return np.stack(np.broadcast_arrays(np.abs(size), least), axis=1)


def margin(values, sizes):
    """(some margins, how far below zero each may be, how far the polynomial of its reads may be from it): the one
    definition of how near is near. `sizes` are the terms that give each of them (`sized`)."""
    near = LEAST * sizes[:, 0] + sizes[:, 1] + 1e-300
    return values, near, np.maximum(ROUGH * sizes[:, 0], near)


def holding(off, near):
    """`margin` of equations that are `off` by so much, and that hold within `near`: by the ratio of the two, as `near`
    is a size of roundoff that no polynomial follows."""
    ratio = np.minimum(off, 2.0 * near) / near
    return EXACT * (1.0 - ratio), np.ones(len(off)), np.full(len(off), EXACT / 2.0)


def joined(parts):
    """The parts of a certificate as one."""
    return tuple(np.concatenate(part) for part in zip(*parts))


@lru_cache(64)
def noise(shape):
    """Numbers of either sign and of size about one, the same at each call: what they give is the size of a sum of
    terms, as no sum of two of them is near zero."""
    rng = np.random.default_rng(0)
    return rng.uniform(1.0, 2.0, shape) * rng.choice([-1.0, 1.0], shape)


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
        for flow in flows:
            if flow.primary not in decision.local:
                decision.local[flow.primary] = cells.add(None, 0.0)
        found.append(LocalSet(flows, place, network.ends, names, named, decision.local, cells.add(None, 0.0)))
    return [*found, DecidedSet(cells, decision, flows, place, network.ends, names)]


class LocalSet(FlowSet):
    """The flows of a declared solver by local sharing, for those that it does not name. The others count only where
    they meet one of these: at an end with an amount of its own, or at a stock on its bound. Elsewhere they are closed
    (the capacity `nothing`), as local sharing of them can have no answer, or several."""

    counts = False

    def __init__(self, flows, place, ends, names, named, local, nothing):
        super().__init__(flows, place, ends, names)
        self.outputs = [local[flow.primary] for flow in flows]
        self.wanted, self.nothing = [k for k, flow in enumerate(flows) if flow.primary not in named], nothing
        self.whole, self.parts = (self.capacities, self.limits, self.wants), {}
        self.asks = super().settings()

    def settings(self):
        return self.asks

    def part(self, H):
        """Only the flows that count while these stocks are on a bound have a capacity and an end that asks."""
        key = tuple([H[s] for s in self.stocks])
        if key not in self.parts:
            capacities, limits, wants = self.whole
            shared, seen, waiting = (
                {end for end, _, _ in (*limits, *wants)},
                set(self.wanted),
                list(self.wanted),
            )
            met = set()
            while waiting:
                for j in self.groups[waiting.pop()]:
                    for end in ((0, self.source[j]), (1, self.sink[j])):
                        met.add(end)
                        both = end[1] >= 0 and H[end[1]]
                        near = [(0, end[1]), (1, end[1])] if both else [end] if end in shared else []
                        more = {
                            self.sharing.owner[i] for e in near for i in self.sharing.at.get(e, ())
                        } - seen
                        seen |= more
                        waiting += more
            limits, wants = ([each for each in some if each[0] in met] for some in (limits, wants))
            self.parts[key] = {
                'capacities': [
                    i if k in seen else self.nothing for i, k in zip(capacities, self.sharing.owner)
                ],
                'limits': limits,
                'wants': wants,
                'amounts': [i for _, i, _ in (*limits, *wants)],
                'barred': [
                    i for _, i, js in wants if any(self.connections[j].flow.kind == ROUTE for j in js)
                ],
            }
        vars(self).update(self.parts[key])

    def rates(self, V, H, instant):
        self.part(H)
        return super().rates(V, H, instant)

    def turned(self, V, H, stocks):
        self.part(H)
        self.asked = None
        return super().turned(V, H, stocks)

    def keep(self, V, H):
        self.part(H)
        return super().keep(V, H)


# ---- the answer while its bounds, rows and claims hold ------------------------------------------------------------


class Active:
    """What an answer rests on, as data. An item is `(what, number)`: a column at its lower ('l') or upper ('u')
    bound, a row at its lower ('L') or upper ('U') bound, a claim served in full ('s') or not at all ('z'), or
    `('t', a claim, another)` for two claims with one level.

    `pins` hold for every answer of the ranks. `ones` and `twos` hold with equality by the distance of the flows, and
    of the others. `floors` and `zeros` are the claims served in full and not at all, `order` pairs of the leading
    claims of a level and of the one that its part had reached before (-1: none), `small` the claims whose request is
    too small for the library to share it (change 45), and `probes` the optimum of each claim that nothing serves, as a
    sum over items. `signs` are those of the numbers that multiply the unknowns, zero for one that is nothing beside its row. `pattern`
    and `fixed` say for which problem all this holds. Where the numbers that multiply the unknowns move, `fixed` is
    None, and `ranks` says for each rank what gives its duals: `(what, number, claims, before, new)`, with the items
    that were equalities before the rank and those that it made so. `what` is an objective ('C'), a claim that nothing
    serves ('z') or the `claims` of the levels of one program ('t'), `number` how many each of them has."""

    __slots__ = (
        'fixed',
        'floors',
        'ones',
        'order',
        'pattern',
        'pins',
        'probes',
        'ranks',
        'signs',
        'small',
        'twos',
        'zeros',
    )

    def copy(self):
        """One that can rest on others by the distances."""
        made = Active()
        for name in self.__slots__:
            setattr(made, name, getattr(self, name))
        return made

    def key(self):
        """What says that two of them are the same."""
        return (
            self.pattern,
            tuple(self.pins),
            tuple(self.ones),
            tuple(self.twos),
            tuple(self.order),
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
        self.levels = np.unique(self.ties[2], return_inverse=True)[
            1
        ]  # of each tie, by the claim that they share
        self.dense = n + len(items) < EXACT_DENSE  # as `exact.Factor` takes a system

    def asked(self, point):
        """The requests of the two claims of each tie."""
        return point.request[self.ties[1:] - self.first]

    def led(self, point):
        """(the ties, the requests of their two claims) with the largest claim of each level as the one that gives the
        others their part of it: by a small one, the largest would have no digits."""
        (r, a, b), (mine, lead) = self.ties, self.asked(point)
        if (mine > lead).any():
            top, order = np.zeros(len(r), dtype=int), np.argsort(mine, kind='stable')
            top[self.levels[order]] = order
            top = top[self.levels]
            turned = mine[top] > lead
            own = turned & (top == np.arange(len(r)))
            a, mine = np.where(own, b, a), np.where(own, lead, mine)
            b, lead = (
                np.where(turned, self.ties[1][top], b),
                np.where(turned, self.asked(point)[0][top], lead),
            )
        return r, a, b, mine, lead

    def at(self, point):
        r, a, b, mine, lead = self.led(point)
        size = np.maximum(np.abs(mine), np.abs(lead))
        size = np.where(size > 0, size, 1.0)
        (rows, columns), whole = self.plain, point.rows(self.dense)
        if self.dense:
            found = np.empty((self.shape[0], whole.shape[1]))
            found[rows] = whole[columns]
            found[r] = (lead / size)[:, None] * whole[a] - (mine / size)[:, None] * whole[b]
            return found
        values = np.concatenate((np.ones(len(rows)), lead / size, -mine / size))
        pick = sp.csr_array(
            (values, (np.concatenate((rows, r, r)), np.concatenate((columns, a, b)))), shape=self.shape
        )
        return sp.csr_array(pick @ whole)


def scaled(M, rows, columns):
    """A matrix (CSR, or an array) with each row and each column times a factor."""
    if not sp.issparse(M):
        return rows[:, None] * M * columns
    data = M.data * np.repeat(rows, np.diff(M.indptr)) * columns[M.indices]
    return sp.csr_array((data, M.indices, M.indptr), shape=M.shape)


def largest(M):
    """The largest size of a number of each row, or zero."""
    return row_max(M) if sp.issparse(M) else np.abs(M).max(axis=1, initial=0.0)


def conditions(M, weight, shift):
    """The factorized conditions of the least sum of squares, with weights, under the rows M. `shift` is added to the
    diagonal of the unknowns for the factors alone."""
    rows, k = M.shape
    shift = np.concatenate((shift, np.full(rows, -DISTANCE_REGULARIZATION)))
    if sp.issparse(M):
        whole = sp.block_array([[sp.diags_array(weight), M.T], [M, sp.csr_array((rows, rows))]], format='csc')
        return exact.Factor(whole, sp.csc_array(whole + sp.diags_array(shift)))
    whole = np.zeros((k + rows, k + rows))
    whole[k:, :k], whole[:k, k:] = M, M.T
    whole.flat[:: k + rows + 1] = np.concatenate((weight, np.zeros(rows)))
    return exact.Factor(whole, whole + np.diag(shift))


class Rank:
    """The duals of one rank at any state, where the numbers that multiply the unknowns move (`Active.ranks`). The
    optimum of a rank is where it is while its target is a sum of the rows of the items on which it rests, with the
    sign of its side for each item that is no equality before the rank. The least such sum is one linear system."""

    def __init__(self, layout, active, what, number, claims, before, new):
        self.what, self.number, self.layout = what, number, layout
        items = [*(('s', c) for c in claims), *new, *before]
        self.claims, self.signed = len(claims), len(claims) + len(new)
        self.asked = np.array(claims, dtype=int)
        self.starts = np.cumsum([0, *number[:-1]]) if what == 't' else np.zeros(0, dtype=int)
        self.level = np.repeat(np.arange(len(self.starts)), number if what == 't' else 0)
        self.normals, self.edges = Normals(layout, items), layout.edges_of(items)
        self.ways, self.key = np.array([SIGNS.get(item[0], 0.0) for item in items[: self.signed]]), None

    def margins(self, point, count):
        """See `Follow.margins`. An item is an equality from this rank on only while its multiplier is something: where
        it comes to nothing, the rank says nothing of the item, and a later one decides."""
        self.duals(point, count)
        new, nothing = slice(self.signed), self.nothing
        values, near, rough = margin(self.ways * self.y[new], sized(self.sizes[new], nothing[new]))
        if self.what != 'z':
            values = values - 2 * PAST * near
        parts = [(values, near, rough), holding(self.off, self.near)]
        if self.what == 'z':
            by, most = self.y / self.size, (np.abs(self.y) + nothing) / self.size
            size = most @ point.edge_sizes()[self.edges]
            parts.append(margin(np.array([by @ point.edges[self.edges]]), sized([size])))
        return joined(parts)

    def duals(self, point, count):
        """The multiplier of each item, as a part of the target of the rank, and how far their sum is from it. They are
        found again where the numbers of the rank are others. Each row counts as a part of its largest number, and so
        does the target. The equations are solved in the units of `balanced`."""
        n, rows, scale = self.layout.n, self.normals.shape[0], point.scale
        target, extra = np.zeros(n), np.zeros((rows, len(self.starts)))
        if self.what == 't':  # the claims of a level rise together, so their duals weigh one level
            asked = point.request[self.asked]
            extra[np.arange(self.claims), self.level] = (
                asked / np.maximum.reduceat(asked, self.starts)[self.level]
            )
            scale = scale / asked.max()
        else:
            costs, k = (
                (self.layout.C.of(point.numbers), self.number) if self.what == 'C' else (point.F, self.number)
            )
            there = slice(costs.indptr[k], costs.indptr[k + 1])
            target[costs.indices[there]] = costs.data[there] if self.what == 'C' else -costs.data[there]
        target, width = np.concatenate((target * scale, np.ones(len(self.starts)))), n + len(self.starts)
        target /= max(np.abs(target).max(), 1e-300)
        key = point.A.data, point.F.data, self.normals.asked(point), scale, extra
        fresh = self.key is None or not all(np.array_equal(a, b) for a, b in zip(key, self.key))
        if not fresh and np.array_equal(target, self.aim):
            return
        self.aim, self.key = target, key
        if fresh:
            count['factorizations'] += 1
            M = self.normals.at(point)
            M = np.hstack([M, extra]) if self.normals.dense else sp.hstack([M, extra], format='csr')
            M = scaled(M, np.ones(rows), np.concatenate((scale, np.ones(len(self.starts)))))
            self.size = largest(M)
            self.size[self.size == 0] = 1.0
            M = scaled(M, 1.0 / self.size, np.ones(width))
            self.rows, self.columns = balanced(M)
            self.M = scaled(M, self.rows, self.columns)
            self.factor = conditions(self.M, np.full(width, SOFT), np.zeros(width))
        target = target * self.columns
        most = np.abs(target).max() or 1.0
        target, back = target / most, self.rows * most
        z = self.factor.solve(np.concatenate((target, np.zeros(rows))))
        y, off = z[width:], SOFT * np.abs(z[:width])
        sums = abs(self.M).T @ np.abs(y) + np.abs(target)
        moved = self.factor.once(np.concatenate((sums * noise(width), np.zeros(rows))))
        self.y, self.sizes = y * back, (np.abs(y) + np.abs(moved[width:])) * back
        self.nothing = SUM_ROUNDOFF**2 * np.abs(y).max(initial=1.0) * back  # a value with no digit is zero
        self.off, self.near = off, PAST * SUM_ROUNDOFF + LEAST * sums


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
        M = scaled(self.N[:, self.free], np.ones(len(self.rows)), self.scale)
        size = largest(M)
        self.held = np.flatnonzero(size > 0)
        self.row_by = 1.0 / size[self.held]
        self.turned = self.N[self.held].T
        self.N_size, self.turned_size, self.factor = abs(self.N), abs(self.turned), None
        if len(self.free) and (len(self.held) or not self.weight.all()):
            count['factorizations'] += 1
            M = scaled(M[self.held], self.row_by, np.ones(len(self.free)))
            self.factor = conditions(M, self.weight, np.where(self.weight > 0, 0.0, SOFT))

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
                z = self.factor.solve(np.concatenate((right, rows)))
                # In the unit of a large column a small number has few digits: what each row misses is given back.
                found[self.free] = z[: len(self.free)] * self.scale
                missed = (edges[self.rows] - self.N @ found)[self.held] * self.row_by
                if (np.abs(missed) > LEAST * np.abs(rows)).any():
                    z = z + self.factor.solve(np.concatenate((0.0 * right, missed)))
                y = z[len(self.free) :] * self.row_by
            found[self.free] = z[: len(self.free)] * self.scale
        pull = self.weighed * (found - target) / point.scale
        if y is not None:
            pull = pull + (self.turned @ y) * point.scale
            multipliers[self.rows[self.held]] = -y
        multipliers[items] = pull[places] / self.by
        return found, multipliers

    def sizes(self, point, multipliers, sizes):
        """The sizes (`sized`) of each unknown and of each multiplier of an answer: how far they move where the terms of
        each equation move by their own size. So an unknown that a small row of its own gives is small beside a large
        one, and one that is the rest of a large sum is as large as the sum. `sizes` are those of the unknowns alone."""
        items, places, _ = self.column
        edges, by, k = sized(point.edge_sizes()[self.edges]), np.abs(self.by)[:, None], len(self.free)
        sizes, pressed = sizes.copy(), sized(multipliers)
        sizes[places] = np.maximum(sizes[places], edges[items] / by)
        weight, scale = (self.weighed / point.scale)[:, None], point.scale[:, None]
        pulls = 0.0
        if self.factor is not None:
            row_by, free = self.row_by[:, None], self.free
            asked = weight * (sizes + sized(point.target))
            pulls = self.turned_size @ pressed[self.rows[self.held]]
            rows = (self.N_size @ sizes + edges[self.rows])[self.held] * row_by
            moved = self.moved(np.vstack([(asked + pulls * scale)[free], rows]))
            sizes[free] = np.maximum(sizes[free], moved[:k] * scale[free])
            asked = weight * (sizes + sized(point.target))
            moved = self.moved(np.vstack([(asked + pulls * scale)[free], 0.0 * rows]))
            pressed[self.rows[self.held]] += moved[k:] * row_by
            pulls = self.turned_size @ pressed[self.rows[self.held]]
        asked = weight * (sizes + sized(point.target))
        pressed[items] = (asked + pulls * scale)[places] / by
        return sizes, pressed

    def moved(self, sizes):
        """How far the solution moves where the right sides move by these sizes."""
        return np.abs(self.factor.once(sizes * noise(len(sizes))[:, None]))


class Follow:
    """The answer of an `Active` at any state, for the numbers of a problem (`problem.Point`)."""

    def __init__(self, layout, active, count):
        self.layout, self.active, self.count = layout, active, count
        self.flow, self.other = layout.kind == FLOW, layout.kind == OTHER
        self.first = self.second = self.places = None

    # ---- the equations

    def solved(self, items, point, x=None):
        """The answer by `System.solve` for items that are asked for once: the unknowns, the multipliers, and how near
        to zero each of these is nothing."""
        weighed, given = (self.flow, None) if x is None else (self.other, self.flow)
        system = System(self.layout, items, weighed, given)
        found, multipliers = system.solve(point, self.count, x)
        _, pressed = system.sizes(point, multipliers, self.plain(point, found))
        return found, multipliers, margin(multipliers, pressed)[1]

    def plain(self, point, x):
        """The sizes of the unknowns alone."""
        return sized(x, LEAST * self.layout.sizes)

    def systems(self):
        """Make the two distances of the present items."""
        active = self.active
        items = [*active.pins, *active.ones]
        first = self.layout.n - self.layout.first
        self.above = np.ones(self.layout.first, dtype=bool)
        for what, i, *_ in (*items, *active.twos):
            if (what == 'l' and i >= first) or (what == 'L' and i < self.layout.first):
                self.above[i - first if what == 'l' else i] = False
        self.first = System(self.layout, items, self.flow, None)
        if self.other.any():
            self.second = System(self.layout, [*items, *active.twos], self.other, self.flow)

    def answer(self, point):
        """(the unknowns, the multipliers of all items by the first distance, those by the second)."""
        if self.first is None:
            self.systems()
        x, first = self.first.solve(point, self.count)
        second = np.zeros(0)
        if self.second is not None:
            x, second = self.second.solve(point, self.count, x)
        parts = self.layout.first
        if parts:  # a positive part that no item holds can be anywhere above its value
            for a, b in zip(self.layout.levels, self.layout.levels[1:]):
                rows, there = point.A[a:b], np.arange(a, b)[self.above[a:b]]
                first_part = self.layout.n - parts
                x[first_part + there] = 0.0
                x[first_part + there] = np.maximum(0.0, point.row_lower[there] - (rows @ x)[there - a])
        return x, first, second

    def sizes(self, point, found):
        """The sizes (`sized`) of what `answer` gives."""
        x, first, second = found
        plain, pressed = self.plain(point, x), np.zeros((0, 2))
        sizes, pushed = self.first.sizes(point, first, plain)
        if self.second is not None:
            sizes, pressed = self.second.sizes(point, second, np.where(self.flow[:, None], sizes, plain))
        first_part = self.layout.n - self.layout.first
        for a, b in zip(self.layout.levels, self.layout.levels[1:]):
            sizes[first_part + a : first_part + b] = point.A_size[a:b] @ sizes + sized(point.row_lower[a:b])
        return sizes, pushed, pressed

    # ---- the certificate

    def margins(self, point, V, found):
        """The numbers of the certificate, with their sizes (`margin`). `found` is what `answer` gives. It holds while

        - each bound, row and claim that the answer does not rest on holds;
        - the levels of fair sharing keep their order, and none is above one;
        - a claim whose request is too small for the library to share is still that small;
        - the multipliers of the two distances have the signs of their sides, and all that the answer rests on holds;
        - what nothing serves stays so, the ranks keep their duals (`Rank`), and the problem stays convex;
        - each number that multiplies an unknown keeps its sign, and one that is nothing beside its row stays so;
        - what is above zero, and what is not, stays so: the requests, the capacities and the amounts of the ends."""
        x, first, second = found
        layout, active, asked = self.layout, self.active, point.request
        if self.places is None:
            self.watch(point)
        low, high, row_low, row_high, floors, zeros = self.places
        sizes, pushed, pressed = self.sizes(point, found)
        ax, a_size, fx, f_size = point.A @ x, point.A_size @ sizes, point.F @ x, point.F_size @ sizes
        edges = np.split(sized(point.edge_sizes()), np.cumsum([layout.n, layout.n, layout.m, layout.m]))
        lower, upper, row_lower, row_upper, wanted = edges
        parts = [
            margin(x[low] - point.lower[low], sizes[low] + lower[low]),
            margin(point.upper[high] - x[high], sizes[high] + upper[high]),
            margin(ax[row_low] - point.row_lower[row_low], a_size[row_low] + row_lower[row_low]),
            margin(point.row_upper[row_high] - ax[row_high], a_size[row_high] + row_upper[row_high]),
            margin(fx[floors] - asked[floors], f_size[floors] + wanted[floors]),
            margin(-fx[zeros], f_size[zeros]),
        ]
        a, b, leads, small = *self.order, self.leads, self.small
        size = f_size[b] * asked[a, None] + f_size[a] * asked[b, None]
        parts.append(margin(fx[b] * asked[a] - fx[a] * asked[b], size))
        parts.append(margin(asked[leads] - fx[leads], f_size[leads] + wanted[leads]))
        parts.append(margin(self.shared * SMALLEST - asked[small], sized(asked[small])))
        for ways, multipliers, size in zip(self.ways, (first, second), (pushed, pressed)):
            n = len(multipliers) - len(ways)
            parts.append(margin(ways * multipliers[n:], size[n:]))
        before = len(parts)
        parts.append(self.rested(point, x, ax, fx, np.vstack([sizes, a_size, f_size])))
        if active.probes and active.fixed is not None:
            terms, size = (
                self.probe_by * edges[self.probe_edges] for edges in (point.edges, point.edge_sizes())
            )
            count = len(active.probes)
            size = np.bincount(self.probes, np.abs(size), count)
            parts.append(margin(np.bincount(self.probes, terms, count), sized(size)))
        if active.fixed is None:
            parts += [rank.margins(point, self.count) for rank in self.ranks]
            convex = point.numbers[layout.convex]
            parts.append(
                margin(convex, sized(point.gross[layout.convex], LEAST * layout.units[layout.convex]))
            )
            share, signs = point.share[layout.movers], active.signs[layout.movers]
            clear = np.where(signs, signs * share, LEAST - np.abs(share))
            parts.append(margin(clear, sized(share, SUM_ROUNDOFF / 2)))
        slots, ways, units = layout.ways
        signed = np.array([V[i] for i in slots], dtype=float) * ways
        most = max(np.abs(x[self.flow]).max(initial=0.0), np.abs(point.target[self.flow]).max(initial=0.0))
        parts.append(margin(signed, sized(signed, LEAST * np.where(units > 0, units, most))))
        self.after = sum(len(m) for m, *_ in parts[before:])  # how many come after the multipliers
        return joined(parts)

    def watch(self, point):
        """Make what the certificate reads: the bounds and the rows that must hold and that the answer does not rest
        on, the items on which it rests, and the optimum of each claim that nothing serves."""
        active, layout = self.active, self.layout
        items = [*active.pins, *active.ones, *active.twos]
        held = {what: [i for w, i, *_ in items if w == what] for what in 'luLUsz'}
        same = point.row_lower == point.row_upper
        self.places = []
        for what, edge in (
            ('l', point.lower), ('u', point.upper), ('L', point.row_lower), ('U', point.row_upper),
        ):  # fmt: skip
            there = np.isfinite(edge)
            there[held[what]] = False
            self.places.append(np.flatnonzero(there & ~same if what in 'LU' else there))
        for what, claims in (('s', active.floors), ('z', active.zeros)):
            self.places.append(np.setdiff1d(np.array(claims, dtype=int), held[what]))
        self.names = [(what, i) for what, there in zip('luLUsz', self.places) for i in there.tolist()]
        n, m = layout.n, layout.m
        base = {'l': 0, 'u': 0, 'L': n, 'U': n, 's': n + m, 'z': n + m}
        plain = [k for k, item in enumerate(items) if item[0] != 't']
        self.rests = np.array([base[items[k][0]] + items[k][1] for k in plain], dtype=int)
        self.rest_edges = layout.edges_of([items[k] for k in plain])
        self.ties = np.array([item[1:] for item in items if item[0] == 't'], dtype=int).reshape(-1, 2).T
        self.leads = np.array([c for c, _ in active.order], dtype=int)
        self.small, self.shared = np.array(active.small, dtype=int), widest(point.F)[active.small]
        self.order = np.array([(a, c) for c, a in active.order if a >= 0], dtype=int).reshape(-1, 2).T
        self.ways = [np.array([SIGNS[item[0]] for item in part]) for part in (active.ones, active.twos)]
        terms = [(k, w, item) for k, probe in enumerate(active.probes) for item, w in probe]
        self.probes = np.array([k for k, _, _ in terms], dtype=int)
        self.ranks = [Rank(layout, active, *rank) for rank in active.ranks]
        self.probe_by = np.array([w for _, w, _ in terms], dtype=float)
        self.probe_edges = layout.edges_of([item for _, _, item in terms])

    def rested(self, point, x, ax, fx, sizes):
        """How far each item that the answer rests on is from holding, as a margin: a system whose rows contradict
        one another has no answer. One that holds is far from its edge."""
        values, sizes = np.concatenate((x, ax, fx)), np.vstack([sizes, np.zeros((1, 2))])
        off = np.abs(values[self.rests] - point.edges[self.rest_edges])
        _, near, _ = margin(off, sizes[self.rests] + sized(point.edge_sizes()[self.rest_edges]))
        a, b = self.ties
        asked, first = point.request, len(values) - len(fx)
        apart = np.abs(fx[a] * asked[b] - fx[b] * asked[a])
        size = sizes[first + a] * asked[b, None] + sizes[first + b] * asked[a, None]
        return holding(np.concatenate((off, apart)), np.concatenate((near, margin(apart, size)[1])))

    # ---- the search of what an answer rests on

    def tight(self, point, x, pinned):
        """The items, no pins, on which the answer x of the library is."""
        active, (size, least) = self.active, self.plain(point, x).T
        reach = 10 * (NEAR * size + least)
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

    def weigh(self, point, tight):
        """Find which of the items `tight` the two distances press on: those whose multiplier has the sign of its side.
        An item with none, or with the other sign, is let go. Whether they are found."""
        active, first = self.active, None
        active.ones, active.twos = [], []
        for stage in ('ones', 'twos'):
            if stage == 'twos' and not self.other.any():
                break
            kept = [item for item in tight if item not in active.ones]
            for _ in range(ROUNDS):
                items = [*active.pins, *active.ones, *kept]
                found, multipliers, near = self.solved(items, point, first)
                n = len(items) - len(kept)
                mine, near = multipliers[n:] * np.array([SIGNS[what] for what, _ in kept]), near[n:]
                if (mine >= -near).all():
                    kept = [item for item, v, w in zip(kept, mine, near) if v > w]
                    break
                worst = mine.min()
                kept = [item for item, v in zip(kept, mine) if v > 0.5 * worst]
            else:
                return False
            setattr(active, stage, kept)
            if first is None:
                first = found
        self.first = self.second = self.places = None  # they are of other items
        return True

    def turned(self, point, V):
        """(the `Active` with the same ranks that gives the answer at a point, its `Follow`, the answer), or None where
        they do not give it: what the answer passes joins the items on which it rests, until the certificate holds."""
        made, seen = self, set()
        while True:
            found = made.answer(point)
            m, near, _ = made.margins(point, V, found)
            passed = np.flatnonzero(~(m >= -PAST * near))
            if not len(passed):
                return made.active, made, found[0]
            ones, twos = made.active.ones, made.active.twos
            a = len(m) - made.after - len(ones) - len(twos)  # where the multipliers begin
            if ((passed >= len(made.names)) & ((passed < a) | (passed >= len(m) - made.after))).any():
                return None
            tight = [*ones, *twos, *(made.names[k] for k in passed.tolist() if k < len(made.names))]
            if (key := frozenset(tight)) in seen or len(seen) > ROUNDS:
                return None
            seen.add(key)
            made = Follow(self.layout, made.active.copy(), self.count)
            if not made.weigh(point, tight):
                return None


def follow(layout, point, V, answer, count, loose):
    """(the `Active` of an answer of the library, its `Follow`, the answer by it), or None where no certificate is found within
    `ROUNDS`. `loose`: a number that multiplies an unknown moves, so the certificate finds the duals of the ranks at
    each state."""
    account, active = answer.account, Active()
    ties = [(('t', c, level.claims[0]), level.program) for level in account.levels for c in level.claims[1:]]
    # What is an equality in every state is a pin, and it has duals of either sign.
    pins = {item: 0 for item in layout.equal}
    side = {'u': 'l', 'U': 'L'}
    pins.update((item, n) for item, n in account.pins if (side.get(item[0], item[0]), item[1]) not in pins)
    pins.update(ties)
    active.pattern, active.fixed = layout.pattern, None if loose else signature(point.fixed())
    active.pins, active.signs = list(pins), np.sign(point.share) * ~point.none
    active.floors, active.zeros = account.served, list(account.unserved)
    steps = stairs(layout, point, account, pins, answer.x) if loose else []
    above = [level.above for level in account.levels] + [-1]
    for stair in steps:
        for k, lower in zip(stair, [-1, *stair]):
            above[k] = lower
    leads = [level.claims[0] for level in account.levels] + [-1]
    active.order = [(c, leads[k]) for c, k in zip(leads[:-1], above)]
    shared = {*active.floors, *active.zeros, *(c for level in account.levels for c in level.claims)}
    none = np.flatnonzero(point.request <= SMALLEST * widest(point.F)).tolist()
    active.small = [c for c in none if c not in shared]
    active.probes = [terms for _, terms in account.unserved.values()]
    active.ranks = ranks(layout, point, account, pins, steps, count) if loose else []
    made, x = Follow(layout, active, count), answer.x
    # A value of the library that is near a bound can also be on none.
    for tight in (made.tight(point, x, {item[:2] for item in active.pins}), []):
        try:
            found = made.weigh(point, tight) and made.turned(point, V)
        except exact.Singular:
            continue
        if found:
            return found
    return None


def balanced(M):
    """A factor of each row and of each column of a matrix that bring its numbers near to one another."""
    parts = sp.coo_array(M)
    there = parts.data != 0
    places, size = (parts.row[there], parts.col[there]), np.log(np.abs(parts.data[there]))
    found = [np.zeros(n) for n in M.shape]
    counts = [np.maximum(np.bincount(place, minlength=n), 1) for place, n in zip(places, M.shape)]
    for _ in range(ROUNDS):
        if not len(size) or np.ptp(size) < 1.0:
            break
        for place, by, count in zip(places, found, counts):
            mean = np.bincount(place, size, len(by)) / count
            by[:] -= mean
            size -= mean[place]
    return [np.exp(by) for by in found]


def widest(F):
    """The largest coefficient of each claim."""
    return np.maximum.reduceat(np.append(np.abs(F.data), 0.0), F.indptr[:-1]) * (np.diff(F.indptr) > 0)


def stairs(layout, point, account, pins, x):
    """The levels of parts that do not meet now, but that can: a coefficient between them is nothing at present, or was when the
    library shared. Each list has the numbers of such levels from the lowest one up. There each level has its own
    duals, which rest on what lower ones fixed and on nothing of a higher one (`ranks`)."""
    found, levels = [], account.levels
    for tier in {layout.tiers[level.claims[0]] for level in levels}:
        mine = [k for k, level in enumerate(levels) if layout.tiers[level.claims[0]] == tier]
        tops = [levels[k].above for k in mine if not levels[k].fixed]
        if len(set(tops)) == len(tops):
            continue
        first = min(levels[k].program for k in mine)
        free = np.ones(layout.n)
        free[[i for (what, i, *_), n in pins.items() if what in ('l', 'u') and n < first]] = 0.0
        F = point.F[[c for k in mine for c in levels[k].claims]]
        joined = [sp.csr_array((np.ones(len(M.indices)), M.indices, M.indptr), M.shape) for M in (point.A, F)]
        joined = sp.csr_array(sp.vstack(joined) @ sp.diags_array(free))
        joined.eliminate_zeros()
        label = connected_components(sp.block_array([[None, joined], [joined.T, None]]), directed=False)[1]
        places = layout.m + np.cumsum([0, *(len(levels[k].claims) for k in mine[:-1])])
        part = dict(zip(mine, label[places].tolist()))
        value, served = {-1: 0.0}, point.F @ x
        for k in mine:  # a level is not below that which its part had reached
            c = levels[k].claims[0]
            value[k] = max(served[c] / point.request[c], value[levels[k].above])
        for here in set(part.values()):
            stair = [k for k in mine if part[k] == here]
            tops = [levels[k].above for k in stair if not levels[k].fixed]
            if len(set(tops)) < len(tops):
                found.append(sorted(stair, key=lambda k: (value[k], k)))
    return found


def ranks(layout, point, account, pins, steps, count):
    """What gives the duals of each rank (`Active.ranks`). `pins` gives the program of each, `steps` the `stairs`."""

    def rank(what, number, claims, program, new=None):
        """The rank of a program; with `new`, of one after it that gives no equalities."""
        before = [item for item, n in pins.items() if n < program or (new is not None and n == program)]
        if new is None:
            new = [item for item, n in pins.items() if n == program and item[0] != 't' and item not in given]
        return what, number, tuple(claims), before, new

    # One program can raise the levels of several parts that do not meet: which gives an item its dual, the sum says.
    raised, given, found = {}, set(), []
    for stair in steps:
        first = min(account.levels[k].program for k in stair)
        before = [item for item, n in pins.items() if n < first]
        for k in stair:
            claims, new = tuple(account.levels[k].claims), []
            if not account.levels[k].fixed:
                new = own(layout, point, account, pins, k, count)
            found.append(('t', (len(claims),), claims, list(before), new))
            given.update(new)
            before += [*new, *(item for item in pins if item[0] == 't' and item[1] in claims)]
    for k, level in enumerate(account.levels):
        if not any(k in stair for stair in steps):
            raised.setdefault((level.program, k if level.fixed else -1), []).append(level.claims)
    found += [
        rank('t', tuple(map(len, parts)), chain(*parts), program, None if fixed < 0 else [])
        for (program, fixed), parts in raised.items()
    ]
    found += [rank('C', k, (), n) for k, n in enumerate(account.objectives)]
    for c, (n, terms) in account.unserved.items():
        found.append(rank('z', c, (), n, [i for i, _ in terms if i[0] != 't' and pins.get(i, n + 1) > n]))
    return found


def own(layout, point, account, pins, k, count):
    """The items that the program of a level made equalities for this level: those with the largest dual in its sum."""
    program = account.levels[k].program
    before = [item for item, n in pins.items() if n < program]
    new = [item for item, n in pins.items() if n == program and item[0] != 't']
    others = [n for n, level in enumerate(account.levels) if level.program == program and not level.fixed]
    if len(others) == 1:
        return new
    sums = []
    for n in others:
        claims = account.levels[n].claims
        made = Rank(layout, None, 't', (len(claims),), tuple(claims), before, new)
        made.duals(point, count)
        sums.append(np.abs(made.y[len(claims) : made.signed]))
    there = np.argmax(sums, axis=0) == others.index(k)
    return [item for item, mine in zip(new, there.tolist()) if mine]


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
        fresh = instant and self.way != 'keep'
        if fresh or not self.still:
            layout, x = self.decided(V, H) if fresh else self.followed(V)
            self.values = np.asarray(x)[layout.out].tolist()
        for i, v in zip(self.outputs, self.values):
            V[i] = v
        rates = []
        for v, kind, js in zip(self.values, self.kinds, self.groups):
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
        point, follower = layout.at(V, self.active.signs == 0), self.follower(layout)
        self.cells.run.count['followed'] += 1
        try:
            found = follower.answer(point)
        except exact.Singular:
            raise Unsolved from None
        self.margin = lambda: follower.margins(point, V, found)
        return layout, found[0]

    def follower_at(self, layout, point):
        """The equations of the present `active` where they are for the problem at a point, or None."""
        active = self.active
        if active is None or active.pattern != layout.pattern:
            return None
        if active.fixed != (None if self.loose(layout) else signature(point.fixed())):
            return None
        return self.follower(layout)

    def covers(self, layout, point, V):
        """The answer at a point by the active set, or by one with the same ranks, which is then the active one; or
        None."""
        follower = self.follower_at(layout, point)
        try:
            made = follower and follower.turned(point.keeping(self.active.signs == 0), V)
        except exact.Singular:
            return None
        if made is None:
            return None
        self.active, self.follows, x = made
        return x

    def steady(self, V, H):
        """Whether the present `active` gives the answer at a state, with nothing on its edge."""
        layout = self.layout(V, H)
        point = layout.at(V)
        follower = self.follower_at(layout, point)
        try:
            if follower is None:
                return False
            point = point.keeping(self.active.signs == 0)
            m, near, _ = follower.margins(point, V, follower.answer(point))
        except exact.Singular:
            return False
        return bool((m >= PAST * near).all())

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
            x, basis = self.search(point)
            self.decision.basis = basis and (basis.columns, basis.rows)
            self.found[key] = x
            while len(self.found) > KEPT:
                del self.found[next(iter(self.found))]
        if self.way:
            if self.last is None:  # after a resume: the same solve again, from the same basis
                self.search(point)
            try:
                made = self.last[1] or self.proven(point, self.last[0])
            except SolveFailure as failure:
                raise self.told(failure) from None
            if made is None:
                raise NotCovered('a moving solver whose answer has no certificate')
            self.active, self.follows, _ = made
        return layout, x

    def proven(self, point, answer):
        """(what an answer of the library rests on, its equations, the answer by them), or None. The library drops a
        coefficient of 1e-9 of its row, and takes a multiplier of that size for none. Where that hides what the answer
        rests on, it is found again from a problem without these, and from one in which they are larger. The certificate
        is that of the problem as it is, so it says whether this is the answer."""
        layout, V, count = point.layout, self.cells.V, self.cells.run.count
        made = answer and follow(layout, point, V, answer, count, self.loose(layout))
        if made:
            off, size = (
                np.abs(made[2] - answer.x) / point.scale,
                np.abs(answer.x / point.scale).max(initial=0.0),
            )
            if (off > 1e-6 * (1.0 + size))[layout.kind != INTERNAL].any():
                made = None
        if made is not None or not point.raises():
            return made
        count['raised'] += 1
        for problem, raised in ((point.without().problem(), False), (point.problem(raised=True), True)):
            try:
                answer = Solver(self.cells.run.configuration.budgets).solve(problem)
            except SolveFailure as failure:
                if raised and failure.name == UNBOUNDED:  # and so it is with the numbers as they are
                    raise
                continue
            made = follow(layout, point, V, answer, count, True)
            if made:
                return made
        return None

    def search(self, point):
        """The whole solve of the last problem (`origin`): its answer, and the basis for the next one. `last` is what the
        library says, and the certificate where it says nothing without one."""
        basis = self.origin[1]
        solver = Solver(self.cells.run.configuration.budgets)
        solver.start_from(basis and Basis(*basis))
        problem = point.problem()
        try:
            try:
                answer = solver.solve(problem)
                self.last = answer, None
                return answer.x.tolist(), solver.basis
            except SolveFailure as failure:
                made = self.proven(point, None) if failure.name == DROPPED else None
                if made is None:
                    raise
                self.last = None, made
                return made[2].tolist(), basis and Basis(*basis)
        except SolveFailure as failure:
            raise self.told(failure) from None

    def told(self, failure):
        """A failure of the library as one of the run."""
        words = ''
        if failure.name == INFEASIBLE and self.undecided:
            there = ', '.join(self.names[k] for k in self.undecided)
            words = f'; the flows that it does not name keep local sharing ({there})'
        name, t = self.statement.declared.id, digits(float(self.cells.V[0]))
        return SimulationError(
            f'the solver {name} cannot answer at t = {t} h: {failure}{words}',
            kind='solve_failed',
            details={'solve': failure.name, 'step': failure.step},
        )
