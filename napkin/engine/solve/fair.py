"""The fair-sharing rank: within one priority tier, raise the smallest served fraction as far as the
face allows, then the next smallest, until no claim can rise without lowering one that is no higher
(the lexicographic max-min of fraction_i = min(1, max(0, F_i . x))). Tiers go in order, tier 0 first.
A fraction counts from zero (spec, "Selection order": a positive request measures its fulfilled
fraction up to 100%): a route's claim reads its signed rate in the direction of its request, below
zero where it carries against it, where its fraction is zero, the rate of its leg in that direction.
So where the smallest fraction of a part is zero, the claims that no answer serves are held at zero
and nothing more (`_unserved`), and a route may carry against its request to make room for another
one; where each claim left can be served but not all together, the part is held as below.

The exact sequential method (prototype A3): one linear program `max t` with F_i . x >= t for each
pending claim of the tier and t <= 1. At its optimum t*, a claim whose row has a dual above FAIR_DUAL
is at t* in every optimal answer, by complementary slackness, and the max-min answer is one of them,
so that claim is held at t*. The duals of the claim rows times their level coefficients sum to one
(the cost of the working level), so each program holds at least one claim, and t* rises or stays.
When t* reaches one (t rests on its upper bound), every pending claim is served in full. A t* below
one, by however little, holds its claims at its level as any other: two requests 1e-12 apart, held
in full at a t* of 1 - 1e-11, left a face that no answer meets
(tests/engine/test_allocation_bound_band.py). A claim whose columns the face has fixed reads one
value in every answer, so it is held at that value without a program (a closed flow that keeps its
request).

**The precision of a level**, the one rule of the fair sharing of a declared solver (`Solver`, its
step `fair`). The face holds no level as a number: a level is the
value of a program's basis (`kept.Kept._vertex`), one exact solve, and the face that holds it is the
program's optimal face itself. The program's columns and rows that rest on a bound with a dual above
RANKED_DUAL are pinned there (`ranked.pin`), and the claims that it holds get one row each but one,
their fractions equal (`_Claims.hold`). On that face the held claims read exactly t*: with y the duals of
the claim rows, sum_i y_i F_i . x is fixed by the pins (every row and column with a dual rests on
its bound), and the y_i of a part times its level coefficients sum to one, so the equal fractions
are t* (complementary slackness). So each level holds exactly, in every later rank, and no rank
meets a face that a rounded level cut: a level held as a bound at 10/11 + 1.2e-15, the value that
HiGHS gave, left the distance step a face that was empty by 1.2e-15 (repro:tier of tools/verify.py).
A claim whose dual is FAIR_DUAL or less is not held, and its term of the sum is not zero: where a
later program of the tier raises it, a held claim of its part falls by that dual times the rise
(tests/engine/test_program_units.py, the two strict xfails; docs/design/decisions.md, change 45).
A claim served in full is held at its request, F_i . x >= 1, and a claim that no answer serves at
F_i . x <= 0: numbers of the problem. The bound of a claim of one term served in full is its request
over its coefficient in the author's units, one rounding (`_full`): 1 / (1 / 49) is 49.00000000000001.

A claim whose request is SMALLEST (1e-9) or less of the largest term of its row (its working
coefficient, `scaled.served_rows`, is 1e9 or more) has a level that HiGHS cannot read: the
coefficient of t in its row is 1e-9 or less, which HiGHS drops (`highs.SMALLEST`), so its program
would read the claim as served in full whatever the answer gives it. It is no claim of fair sharing
and has no level (NaN): its unknowns keep their targets in the last rank, and it gets what the
others leave (docs/design/decisions.md, change 35). A delivery of 1e-13 L/h in a junction of 1 L/h
gets none of it, where its fair share is 1e-13 L/h.

Each program is a fresh instance of HiGHS: the face, with a level t for each part and the rows of the
pending claims (`_program`), from the basis of the last program. So a long chain of updates of one
factorization, whose values drifted from their rows at 30,000 places, never forms.

The claims of a tier often fall into parts that share no row: claims and rows join only through
columns that the face leaves free, and a column that the earlier ranks fixed joins nothing (a route
that is down splits a network of places). The levels that a program holds give columns one value too, so a part
falls into smaller ones after it, and each round counts the parts again (3,000 places in a chain of
regions: 16 programs instead of 37). Each part gets its own t, and one program maximizes their
sum: it is the programs of the parts side by side, so each t* is its part's level, the duals of a
part's claims sum to one, and each part holds its own claims by the rule above. A round of programs
advances every part, and the number of programs is that of the part with the most levels, not the
sum over the parts (30,000 places with 1,000 routes down: 22 programs instead of 693, 35 s instead
of 174 s, the same levels to 5e-11, prototype P1). A connected face is one part, as before.

After the first program of a tier only the held claims change, and the last answer stays feasible,
so the later programs run the primal simplex from the vertex of the last one: a held claim gives its
place in the basis to its rows (`_Claims.hold`), and each t starts at the level that its part has
reached, less START_MARGIN, which is a bound of it (A3: 5 to 40 iterations each at 3,000 places). The duals decide which claims are held, so a program whose duals have the wrong sign
beyond RANKED_DUAL, or whose basis misses its rows, runs again with tight tolerances, and a basis
whose vertex breaks a row or a bound in exact terms gives way to one whose vertex meets them
(`ranked.exact`).

The budget counts each program across all tiers, including each probe of an individual claim.
Retrying or refining a program uses the same charge. A solve that reaches its budget with claims
pending stops with 'fair-sharing budget exceeded', naming the levels that it reached.
"""

from __future__ import annotations

import numpy as np
import scipy.sparse as sp
from scipy.sparse.csgraph import connected_components

from ..numerics import EXACT_MET, FAIR_DUAL, FAIR_SMALL_GAIN, HIGHS_FEASIBILITY, RANKED_DUAL, START_MARGIN
from . import highs, ranked
from .failures import FAIR_BUDGET, NUMERICAL, UNBOUNDED, SolveFailure
from .kept import AT_LOWER, AT_UPPER, BASIC, INF, PRIMAL_SIMPLEX, Kept
from .scaled import power, row_max


def share(face, w, budgets, start):
    """The fair-sharing rank of every tier, in order, within the budget of `budgets` (see the
    module); gives the level of each claim. `start` is where the next program starts."""
    levels = np.full(len(w.request), np.nan)
    spent = _Spent(budgets.fair_programs)
    full = _full(w)
    for tier in np.unique(w.tier).tolist():
        _tier(face, w, full, tier, levels, spent, start)
    return levels


def _full(w):
    """The working value of the one unknown of each claim of one term at which it is served in full:
    its request over its coefficient in the author's units, over the working unit of the unknown, a
    power of two (`scaled.power`), so one rounding; NaN for a claim of more terms."""
    F = w.F
    found = np.full(F.shape[0], np.nan)
    one = np.flatnonzero(np.diff(F.indptr) == 1)
    if len(one):
        columns = F.indices[F.indptr[one]]
        coefficient = np.asarray(sp.csr_array(w.arrays.F)[one, columns], dtype=float).ravel()
        found[one] = w.request[one] / coefficient / w.scale[columns]
    return found


class _Spent:
    """The programs of fair sharing that one solve has run, over all its tiers, against its budget."""

    def __init__(self, budget):
        self.budget, self.programs = budget, 0


def _tier(face, w, full, tier, levels, spent, start):
    """The max-min levels of the claims of one tier, into `levels`, which the face then holds exactly:
    one program a round for all the parts of the claims that are left (`_parts`), each with its own t.
    `full` holds the value at which each claim of one term is served in full (`_full`)."""
    F, account = w.F, face.account
    K, n = F.shape
    mine = w.tier == tier
    # a claim below the precision of HiGHS has no level (see the module text)
    pending = mine & (row_max(F) * highs.SMALLEST < 1.0)
    step, reached = f'fair sharing, tier {tier}', 0  # how many levels the programs reached

    def charge():
        if spent.programs >= spent.budget:
            raise _exceeded(step, reached, spent.programs, levels, pending, spent.budget)
        spent.programs += 1

    # each t starts at its upper bound: with no shortage the first program needs no iteration
    first, claim_status = True, np.full(K, BASIC)
    known = np.zeros(
        n, dtype=bool
    )  # the columns that a level holds: one value in every answer, not on a bound
    floor, above = np.full(K, -INF), np.full(K, -1)  # the level that its part has reached, and its number
    while True:
        # A claim whose columns the face has fixed has the same value in every answer.
        fixed = face.lower == face.upper
        constant = (np.diff(F.indptr) == np.diff(sp.csr_array(F[:, fixed]).indptr)) & np.isnan(levels)
        constant &= mine if first else pending
        if constant.any():
            value = F[constant] @ np.where(fixed, face.lower, 0.0)
            levels[constant] = np.clip(value, 0.0, 1.0)
            pending &= ~constant
            for c, v in zip(np.flatnonzero(constant).tolist(), value.tolist()) if not first else ():
                if v >= 1.0:
                    account.served.append(c)
                else:
                    account.held([c], int(above[c]), fixed=True)
        if not pending.any():
            return
        charge()
        claims_of = _Claims(F, full, _parts(face, F, pending, ~(fixed | known)))
        part, count, unit = claims_of.part, claims_of.count, claims_of.fraction_unit
        claims = np.flatnonzero(pending)
        lead = claims[np.unique(part[claims], return_index=True)[1]]  # the first claim of each part
        kept = claims_of.program(face, claims, start, floor[lead], claim_status[claims])
        if first:
            run = ranked.solve(kept, step, first=not start.ran)
            first = False
        else:
            try:
                with kept.option('simplex_strategy', PRIMAL_SIMPLEX):
                    run = ranked.solve(kept, step)
            except SolveFailure as failure:
                # Every t has a finite upper bound. After a row that holds claims, the primal simplex
                # can report an unbounded direction. Recheck with the default method.
                if failure.name != UNBOUNDED:
                    raise
                run = ranked.solve(kept, step)
        run = ranked.exact(kept, run, step)
        width, m = n + count, face.m
        found = run.x[n:width] * unit  # the physical fraction of each part
        dual = np.zeros(K)
        dual[claims] = run.y[m:]  # the duals of the pending claims
        claim_status[claims] = run.rows[m:]
        start.keep(run, n, m)
        # A served fraction counts from zero: in a part whose smallest fraction is zero or below, the
        # claims that no answer serves are held at zero and nothing more, and the part shares the
        # rest (`_unserved`); where each can be served but not all together, the part is held as
        # below, on the signed fractions.
        low = pending.copy()
        low[pending] = found[part[pending]] <= HIGHS_FEASIBILITY
        if low.any():
            unserved = _unserved(face, F, np.flatnonzero(low), step, charge, start)
            if len(unserved):
                levels[unserved] = 0.0
                pending[unserved] = False
                floor[pending] = -INF
                claims_of.hold_zero(face, unserved)
                continue
        # a part whose t rests on its upper bound (a t* of one) serves each of its claims in full; a
        # t* below one, by however little, holds its claims at its level (see the module text)
        whole = run.x[n:width] >= kept.upper[n:width]
        reached += int(np.count_nonzero(found > floor[lead] + HIGHS_FEASIBILITY))
        floor[claims] = found[part[claims]]
        served = pending & whole[part]
        # The dual of an unscaled claim is y_i * t_coefficient_i, with uncertainty
        # FAIR_DUAL * t_coefficient_i. Compare in the library's row units: a positive, resolved
        # dual still proves the level forced if the claim has a very small share of t's cost.
        held = served | (pending & ~whole[part] & (dual > FAIR_DUAL))
        # The claim duals weighted by their t coefficients sum to t's unit cost.
        short = np.unique(part[pending & ~whole[part]])
        if not np.isin(short, part[held]).all():
            raise SolveFailure(NUMERICAL, step, 'no claim has a dual', {'programs': spent.programs})
        # the optimal face of the program, which holds each level that it reached (see the module)
        account.programs += 1
        ranked.pin(face, run)
        order = claims[np.argsort(part[claims], kind='stable')]
        members = np.split(order, np.flatnonzero(np.diff(part[order])) + 1)  # the claims of each part
        for p in short.tolist():
            here = members[p]
            above[here] = account.held(here[held[here]].tolist(), int(above[here[0]]))
        account.served += np.flatnonzero(served).tolist()
        index = np.flatnonzero(held)
        levels[index] = np.where(served, 1.0, found[part])[index]
        pending[index] = False
        known[F.indices[F.indptr[np.flatnonzero(held & ~served & claims_of.single)]]] = True
        claims_of.hold(face, np.flatnonzero(served), np.flatnonzero(held & ~served), start, claim_status)


class _Claims:
    """The claims of one tier in a program: F, the part of each claim (-1: not pending), the number of
    parts, the scale of each claim's row, its level coefficient, and the unit of each part's t."""

    def __init__(self, F, full, part):
        self.F, self.full, self.part, self.count = F, full, part, int(part.max()) + 1
        self.single = np.diff(F.indptr) == 1
        gain = row_max(F)
        # Each independent part can choose its own unit of t without changing its optimum. If a unit
        # of rate buys a tiny fraction, give that fraction one working unit: both the rate and the
        # level participate in the row and in the LP's reduced costs. Ordinary parts keep t in fractions.
        self.fraction_unit = np.ones(self.count)
        small = (part >= 0) & (gain < FAIR_SMALL_GAIN)
        if small.any():
            np.minimum.at(self.fraction_unit, part[small], gain[small])
        unit = self.fraction_unit[part]
        scale = 1.0 / np.maximum(unit, gain)
        # Where another claim of this same part gains much faster, normalizing just its rate entry
        # would vanish its t entry. Balance their magnitudes about one in that row instead.
        disparate = (unit < 1.0) & (scale * unit < FAIR_SMALL_GAIN)
        scale[disparate] = np.sqrt(scale[disparate]) / np.sqrt(unit[disparate])
        self.scale, self.t_coefficient = scale, scale * unit

    def program(self, face, claims, start, floor, claim_status):
        """A fresh instance of the program `max sum of t` over the face, a t for each part and a row
        F_i . x >= t for each pending claim (in its working units), from the basis of the last program
        (`start`), each claim row as that program left it.

        `floor` holds the level that each part has reached (none: -inf). A level never falls, so a t
        is bounded there, less START_MARGIN, which is no bound of the optimum. It gives the t a bound
        to start from: with the rows of the claims held since as equalities (`hold`), the start is then
        the vertex of the last program, and the first pivots raise the levels from there."""
        n, m, count = len(face.lower), face.m, self.count
        own = sp.csr_array(
            (-self.t_coefficient[claims], (np.arange(len(claims)), self.part[claims])),
            shape=(len(claims), count),
        )
        rows = sp.diags_array(self.scale[claims]) @ self.F[claims]
        A = sp.block_array([[face.A, sp.csr_array((m, count))], [rows, own]], format='csr')
        floor = floor / self.fraction_unit
        lower = np.r_[face.lower, floor - START_MARGIN * (1.0 + np.abs(floor))]
        upper = np.r_[face.upper, 1.0 / self.fraction_unit]
        row_lower = np.r_[face.row_lower, np.zeros(len(claims))]
        row_upper = np.r_[face.row_upper, np.full(len(claims), INF)]
        cost = np.r_[np.zeros(n), -np.ones(count)]
        basis = start.of(face)
        if basis is not None:
            basis = (
                [*basis[0], *np.where(floor == -INF, AT_UPPER, AT_LOWER).tolist()],
                [*basis[1], *claim_status.tolist()],
            )
        return Kept(A, row_lower, row_upper, lower, upper, basis, cost)

    def hold(self, face, served, held, start, claim_status):
        """Hold the claims `served` in full, F_i . x >= 1 (a bound for a claim of one column, else a
        row), and the claims `held` at the level of their part's program: their fractions equal, one
        row for each held claim of a part but its first (the pins of the program hold the level).
        What rested on the row of a claim then rests on what replaces it (`claim_status`), so the basis
        of `start` stays that of the vertex of the last program."""
        F, scale = self.F, self.scale
        one = self.single[served]
        if one.any():
            claims = served[one]
            columns = F.indices[F.indptr[claims]]
            rising = F.data[F.indptr[claims]] > 0
            # two claims can read one column (a flow and its endpoint): the larger floor wins
            for c, j, up in zip(claims.tolist(), columns.tolist(), rising.tolist()):
                face.bound(j, self.full[c], up, ('s', c))
            start.rest(columns, np.where(rising, AT_LOWER, AT_UPPER), claim_status[claims] != BASIC)
        many = served[~one]
        if len(many):
            items = [('s', c) for c in many.tolist()]
            face.add(sp.diags_array(scale[many]) @ F[many], scale[many], np.full(len(many), INF), items)
            start.join(claim_status[many])
        if not len(held):
            return
        part = self.part[held]
        order = np.argsort(part, kind='stable')
        held, part = held[order], part[order]
        first = np.r_[True, part[1:] != part[:-1]]
        lead = held[np.maximum.accumulate(np.where(first, np.arange(len(held)), 0))]
        others, leads = held[~first], lead[~first]
        if len(others):
            rows = sp.csr_array(F[others] - F[leads])
            rows.eliminate_zeros()
            rows = sp.diags_array(1.0 / power(row_max(rows))) @ rows
            items = [('t', c, a) for c, a in zip(others.tolist(), leads.tolist())]
            face.add(rows, np.zeros(len(others)), np.zeros(len(others)), items)
            start.join(np.full(len(others), AT_LOWER))

    def hold_zero(self, face, index):
        """F_i . x <= 0 for the claims `index`, which no answer serves: a bound for a claim of one
        column, else a row."""
        F, scale = self.F, self.scale
        one = self.single[index]
        if one.any():
            claims = index[one]
            columns = F.indices[F.indptr[claims]]
            rising = F.data[F.indptr[claims]] > 0
            for c, j, up in zip(claims.tolist(), columns.tolist(), rising.tolist()):
                face.bound(j, 0.0, not up, ('z', c))
        many = index[~one]
        if len(many):
            items = [('z', c) for c in many.tolist()]
            rows = sp.diags_array(scale[many]) @ F[many]
            face.add(rows, np.full(len(many), -INF), np.zeros(len(many)), items)


def _parts(face, F, pending, free):
    """The part of each pending claim (-1 for the others), numbered from zero in the order of their
    first claims: two claims are in one part when rows of the face and pending claims join them
    through columns that the face leaves free. Parts share no row, so one program with a t for each
    part solves each part as if it were alone. One pending claim is one part."""
    if np.count_nonzero(pending) == 1:
        return np.where(pending, 0, -1).astype(np.int64)
    joined = sp.csr_array(sp.vstack([face.A, F[pending]]) @ sp.diags_array(free * 1.0))
    joined.eliminate_zeros()
    graph = sp.block_array([[None, joined], [joined.T, None]]).tocsr()  # rows and claims, then columns
    _, label = connected_components(graph, directed=False)
    own = label[face.m : joined.shape[0]]  # the pending claims' labels
    _, first, inverse = np.unique(own, return_index=True, return_inverse=True)
    rank = np.empty(len(first), dtype=np.int64)
    rank[np.argsort(first, kind='stable')] = np.arange(len(first))
    part = np.full(F.shape[0], -1, dtype=np.int64)
    part[pending] = rank[inverse]
    return part


def _unserved(face, F, claims, step, charge, start):
    """Probe the greatest service attainable for each claim on the face. A route can carry against
    its request, so a maximum of zero or less means that no answer serves it."""
    found, probe = [], None
    for i in claims.tolist():
        charge()
        if probe is None:
            probe = face.instance(start)
        cost = np.zeros(probe.n)
        begin, end = F.indptr[i], F.indptr[i + 1]
        terms = F.data[begin:end]
        gain = np.max(np.abs(terms))
        unit = gain if gain < FAIR_SMALL_GAIN else 1.0
        cost[F.indices[begin:end]] = -terms / unit
        probe.set_cost(cost)
        try:
            run = ranked.exact(probe, ranked.solve(probe, step), step)
        except SolveFailure as failure:
            if failure.name == UNBOUNDED:
                continue  # served without end
            raise
        # The refined objective is minus the service in working units. Its sign survives a change
        # of units even where one whole unit of service is a billionth of the request. A service that
        # is the roundoff of the terms that give it is none.
        if run.objective >= 0 or -run.objective <= EXACT_MET * probe.objective_size(run):
            found.append(i)
            face.account.no_service(i, probe, run, RANKED_DUAL)
    return np.array(found, dtype=np.int64)


def _exceeded(step, count, programs, levels, pending, budget):
    held = int(np.count_nonzero(~np.isnan(levels)))
    return SolveFailure(
        FAIR_BUDGET,
        step,
        f'{count} levels in {programs} programs, {int(pending.sum())} claims pending '
        f'(budget: {budget} programs)',
        {'levels': count, 'programs': programs, 'held': held, 'pending': int(pending.sum())},
    )
