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

**The precision of a level**, the one rule of the engine's fair sharing (a declared solver's and
local sharing's, `network.Instant._general`). The face holds no level as a number: a level is the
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
that is down splits a network of places). Each part gets its own t, and one program maximizes their
sum: it is the programs of the parts side by side, so each t* is its part's level, the duals of a
part's claims sum to one, and each part holds its own claims by the rule above. A round of programs
advances every part, and the number of programs is that of the part with the most levels, not the
sum over the parts (30,000 places with 1,000 routes down: 22 programs instead of 693, 35 s instead
of 174 s, the same levels to 5e-11, prototype P1). A connected face is one part, as before.

After the first program of a tier only the held claims change, and the last answer stays feasible,
so the later programs run the primal simplex from the last basis (A3: 5 to 40 iterations each at
3,000 places). The duals decide which claims are held, so a program whose duals have the wrong sign
beyond RANKED_DUAL, or whose basis misses its rows, runs again with tight tolerances, and a basis
whose vertex breaks a row or a bound in exact terms gives way to one whose vertex meets them
(`ranked.exact`).

Budget: the linear programs that one solve may run in this step, over all its tiers. A solve that
reaches it with claims pending stops with 'fair-sharing budget exceeded', naming the levels that it
reached.
"""

from __future__ import annotations

from contextlib import ExitStack

import numpy as np
import scipy.sparse as sp
from scipy.sparse.csgraph import connected_components

from ..numerics import FAIR_DUAL, FAIR_SMALL_GAIN, HIGHS_FEASIBILITY
from . import highs, ranked
from .failures import FAIR_BUDGET, NUMERICAL, UNBOUNDED, SolveFailure
from .kept import AT_UPPER, BASIC, INF, PRIMAL_SIMPLEX, Kept
from .scaled import power, row_max


def share(face, w, budgets, start):
    """The fair-sharing rank of every tier, in order, within the budget of `budgets` (see the
    module); gives the level of each claim. `start` is where the next program starts."""
    levels = np.full(len(w.request), np.nan)
    spent = _Spent(budgets.fair_programs)
    full = _full(w)
    for tier in np.unique(w.tier).tolist():
        chosen = np.flatnonzero(w.tier == tier)
        levels[chosen] = _tier(face, sp.csr_array(w.F[chosen]), full[chosen], tier, spent, start)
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


def _tier(face, F, full, tier, spent, start):
    """The max-min levels of the claims F of one tier, which the face then holds exactly: one program
    a round for all the parts of the tier (`_parts`), each with its own t. `full` holds the value at
    which each claim of one term is served in full (`_full`)."""
    K, n = F.shape
    levels = np.full(K, np.nan)
    fixed = face.lower == face.upper
    constant = np.diff(F.indptr) == np.diff(sp.csr_array(F[:, fixed]).indptr) if K else np.zeros(0, bool)
    if constant.any():
        levels[constant] = np.clip(F[constant] @ np.where(fixed, face.lower, 0.0), 0.0, 1.0)
    gain = row_max(F)
    # a claim below the precision of HiGHS has no level (see the module text)
    pending = ~constant & (gain * highs.SMALLEST < 1.0)
    if not pending.any():
        return levels
    step = f'fair sharing, tier {tier}'
    part = _parts(face, F, pending, ~fixed)
    count = int(part.max()) + 1
    # Each independent part can choose its own unit of t without changing its optimum. If a unit
    # of rate buys a tiny fraction, give that fraction one working unit: both the rate and the
    # level participate in the row and in the LP's reduced costs. Ordinary parts keep t in fractions.
    fraction_unit = np.ones(count)
    small = pending & (gain < FAIR_SMALL_GAIN)
    if small.any():
        np.minimum.at(fraction_unit, part[small], gain[small])
    unit = fraction_unit[part]
    scale = 1.0 / np.maximum(unit, gain)
    # Where another claim of this same part gains much faster, normalizing just its rate entry
    # would vanish its t entry. Balance their magnitudes about one in that row instead.
    disparate = (unit < 1.0) & (scale * unit < FAIR_SMALL_GAIN)
    scale[disparate] = np.sqrt(scale[disparate]) / np.sqrt(unit[disparate])
    claims_of = _Claims(F, full, part, count, scale, scale * unit, fraction_unit)
    reached = [[] for _ in range(count)]  # t* of each program, part by part
    programs = 0
    # each t starts at its upper bound: with no shortage the first program needs no iteration
    t_status, claim_status = [AT_UPPER] * count, dict.fromkeys(range(K), BASIC)
    while pending.any():
        if spent.programs >= spent.budget:
            raise _exceeded(step, reached, programs, levels, pending, spent.budget)
        claims = np.flatnonzero(pending)
        kept = claims_of.program(face, claims, start, t_status, claim_status)
        with ExitStack() as primal:
            if programs:
                primal.enter_context(kept.option('simplex_strategy', PRIMAL_SIMPLEX))
            try:
                run = ranked.solve(kept, step, first=not start.ran)
            except SolveFailure as failure:
                # Every t has a finite upper bound. After a row that holds claims, the primal simplex
                # can report an unbounded direction. Recheck with the default method.
                if failure.name != UNBOUNDED or programs == 0:
                    raise
                primal.close()
                run = ranked.solve(kept, step)
        spent.programs += 1
        programs += 1
        run = ranked.exact(kept, run, step)
        width, m = n + count, face.m
        found = run.x[n:width] * fraction_unit  # the physical fraction of each part
        dual = np.zeros(K)
        dual[claims] = run.y[m:]  # the duals of the pending claims
        t_status = run.columns[n:width].tolist()
        claim_status = dict(zip(claims.tolist(), run.rows[m:].tolist()))
        start.keep(run, n, m)
        # A served fraction counts from zero: in a part whose smallest fraction is zero or below, the
        # claims that no answer serves are held at zero and nothing more, and the part shares the
        # rest (`_unserved`); where each can be served but not all together, the part is held as
        # below, on the signed fractions.
        low = pending.copy()
        low[pending] = found[part[pending]] <= HIGHS_FEASIBILITY
        if low.any():

            def check():
                if spent.programs >= spent.budget:
                    raise _exceeded(step, reached, programs, levels, pending, spent.budget)

            unserved = _unserved(face, F, np.flatnonzero(low), step, spent, check, start)
            if len(unserved):
                levels[unserved] = 0.0
                pending[unserved] = False
                claims_of.hold_zero(face, unserved)
                continue
        # a part whose t rests on its upper bound (a t* of one) serves each of its claims in full; a
        # t* below one, by however little, holds its claims at its level (see the module text)
        full = run.x[n:width] >= kept.upper[n:width]
        for p in np.unique(part[pending]).tolist():
            reached[p].append(1.0 if full[p] else float(found[p]))
        served = pending & full[part]
        # The dual of an unscaled claim is y_i * t_coefficient_i, with uncertainty
        # FAIR_DUAL * t_coefficient_i. Compare in the library's row units: a positive, resolved
        # dual still proves the level forced if the claim has a very small share of t's cost.
        held = served | (pending & ~full[part] & (dual > FAIR_DUAL))
        # The claim duals weighted by their t coefficients sum to t's unit cost.
        short = np.unique(part[pending & ~full[part]])
        if not np.isin(short, part[held]).all():
            raise SolveFailure(NUMERICAL, step, 'no claim has a dual', {'programs': programs})
        # the optimal face of the program, which holds each level that it reached (see the module)
        ranked.pin(face, run)
        index = np.flatnonzero(held)
        levels[index] = np.where(served, 1.0, found[part])[index]
        pending[index] = False
        claims_of.hold(face, np.flatnonzero(served), np.flatnonzero(held & ~served))
    return levels


class _Claims:
    """The claims of one tier in their programs: F, the part of each claim, the number of parts, the
    scale of each claim's row, its level coefficient, and the unit of each part's t."""

    def __init__(self, F, full, part, count, scale, t_coefficient, fraction_unit):
        self.F, self.full, self.part, self.count = F, full, part, count
        self.scale, self.t_coefficient, self.fraction_unit = scale, t_coefficient, fraction_unit
        self.single = np.diff(F.indptr) == 1

    def program(self, face, claims, start, t_status, claim_status):
        """A fresh instance of the program `max sum of t` over the face, a t for each part and a row
        F_i . x >= t for each pending claim (in its working units), from the basis of the last
        program (`start`), each t and each claim row as the last program left it."""
        n, m, count = len(face.lower), face.m, self.count
        own = sp.csr_array(
            (-self.t_coefficient[claims], (np.arange(len(claims)), self.part[claims])),
            shape=(len(claims), count),
        )
        rows = sp.diags_array(self.scale[claims]) @ self.F[claims]
        A = sp.block_array([[face.A, sp.csr_array((m, count))], [rows, own]], format='csr')
        lower = np.r_[face.lower, np.full(count, -INF)]
        upper = np.r_[face.upper, 1.0 / self.fraction_unit]
        row_lower = np.r_[face.row_lower, np.zeros(len(claims))]
        row_upper = np.r_[face.row_upper, np.full(len(claims), INF)]
        cost = np.r_[np.zeros(n), -np.ones(count)]
        basis = start.of(face)
        if basis is not None:
            basis = (
                [*basis[0], *t_status],
                [*basis[1], *(claim_status[i] for i in claims.tolist())],
            )
        return Kept(A, row_lower, row_upper, lower, upper, basis, cost)

    def hold(self, face, served, held):
        """Hold the claims `served` in full, F_i . x >= 1 (a bound for a claim of one column, else a
        row), and the claims `held` at the level of their part's program: their fractions equal, one
        row for each held claim of a part but its first (the pins of the program hold the level)."""
        F, scale = self.F, self.scale
        one = self.single[served]
        if one.any():
            claims = served[one]
            columns = F.indices[F.indptr[claims]]
            rising = F.data[F.indptr[claims]] > 0
            # two claims can read one column (a flow and its endpoint): the larger floor wins
            np.maximum.at(face.lower, columns[rising], self.full[claims][rising])
            np.minimum.at(face.upper, columns[~rising], self.full[claims][~rising])
        many = served[~one]
        if len(many):
            face.add(sp.diags_array(scale[many]) @ F[many], scale[many], np.full(len(many), INF))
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
            face.add(rows, np.zeros(len(others)), np.zeros(len(others)))

    def hold_zero(self, face, index):
        """F_i . x <= 0 for the claims `index`, which no answer serves: a bound for a claim of one
        column, else a row."""
        F, scale = self.F, self.scale
        one = self.single[index]
        if one.any():
            claims = index[one]
            columns = F.indices[F.indptr[claims]]
            rising = F.data[F.indptr[claims]] > 0
            np.minimum.at(face.upper, columns[rising], 0.0)
            np.maximum.at(face.lower, columns[~rising], 0.0)
        many = index[~one]
        if len(many):
            face.add(sp.diags_array(scale[many]) @ F[many], np.full(len(many), -INF), np.zeros(len(many)))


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


def _unserved(face, F, claims, step, spent, check, start):
    """The claims of `claims` that no answer of the face serves: the largest F_i . x, by a program of
    its own on one instance of the face, is at most FAIR_DUAL (a route's claim reads its signed rate
    in the direction of its request, which is below zero where it carries against it). Each counts
    toward the budget of fair sharing (`check`)."""
    found, probe = [], face.instance(start)
    for i in claims.tolist():
        check()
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
        spent.programs += 1
        if -float(run.objective) * unit <= FAIR_DUAL:
            found.append(i)
    return np.array(found, dtype=np.int64)


def _distinct(reached):
    """The number of distinct levels among the t* of a part's programs (t* rises or stays)."""
    return int(
        sum(1 for k, level in enumerate(reached) if k == 0 or level > reached[k - 1] + HIGHS_FEASIBILITY)
    )


def _exceeded(step, reached, programs, levels, pending, budget):
    count = sum(_distinct(each) for each in reached)
    held = int(np.count_nonzero(~np.isnan(levels)))
    return SolveFailure(
        FAIR_BUDGET,
        step,
        f'{count} levels in {programs} programs, {int(pending.sum())} claims pending '
        f'(budget: {budget} programs)',
        {'levels': count, 'programs': programs, 'held': held, 'pending': int(pending.sum())},
    )
