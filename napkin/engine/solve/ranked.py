"""Hard constraints and ranked objectives on the instance of a solve, each attained optimum kept by
pinning, and the face that the ranks narrow.

After objective k, a column whose reduced cost is not zero goes to the bound it rests on, and a row
whose dual is not zero becomes an equality on the side it rests on. By complementary slackness, the
answers that meet these conditions with an optimal dual are exactly the optimal answers, whichever
optimal dual HiGHS gives, so this is the optimal face itself, and it adds no row (prototype A3,
R-A3-01: pinning lost 0 of an optimum where an added row `c.x <= optimum + tol` lost 3.1e-7, and the
row would be dense in the distance step). A pin is an equality at a bound, which is a number of the
problem, so the face holds no number that a run rounded. The side that a column or a row rests on is
its status in the final basis, and its dual is that of the basis (`kept.Kept._vertex`).

Pinning is exact only with an optimal basis. HiGHS stops when every dual has the right sign, and
every basic value is within its bounds, to within its tolerance (1e-7). A pin read from a dual of the
wrong sign could cut optimal answers away and change the later ranks silently, and a basis whose
values miss a row makes a face that the later ranks find empty: two rows of one unknown that nearly
tie (a moving solver whose two bounds meet) were answered on the looser, and the other was missed by
less than 1e-7. So `exact` runs HiGHS once more, from that basis, with its tightest tolerances, when a
dual has the wrong sign by more than RANKED_DUAL or a basic value misses its program by more than
HIGHS_TIGHT; a column or a row is pinned only where its dual has the sign of the bound it rests on.
Its tightest tolerance is 1e-10, and a basis whose vertex breaks a row by less than that ends that
run too: then `exact` takes the basis that pivots of the dual simplex reach from it, whose vertex
meets each row and bound of the program to the roundoff of its terms (`kept.Kept.mend`), with the
duals of their signs.

All values are in working units (`scaled.Scaled`), where each objective has a largest coefficient of
one.
"""

from __future__ import annotations

import numpy as np
import scipy.sparse as sp

from ...core.errors import digits
from ..numerics import HIGHS_FEASIBILITY, HIGHS_TIGHT, RANKED_DUAL
from .account import Account
from .failures import INFEASIBLE, NUMERICAL, UNBOUNDED, SolveFailure
from .kept import AT_LOWER, AT_UPPER, AT_ZERO, BASIC, OPTIMAL, Kept, Status


class Face:
    """The feasible set as the ranks narrow it: the bounds of the columns, and the rows over them
    with their bounds, the problem's first and then those that fair sharing adds (`fair`)."""

    def __init__(self, w):
        self.lower, self.upper = w.lower.copy(), w.upper.copy()
        self.A = w.A
        self.row_lower, self.row_upper = w.row_lower.copy(), w.row_upper.copy()
        self.account = Account(w)  # what gave each of its equalities

    @property
    def m(self):
        return self.A.shape[0]

    def bound(self, j, value, lower, item):
        """Column j is at least (`lower`), or at most, a value that an item gives (`account`)."""
        if lower and value > self.lower[j]:
            self.lower[j], self.account.low[j] = value, item
        elif not lower and value < self.upper[j]:
            self.upper[j], self.account.high[j] = value, item

    def add(self, rows, lower, upper, items):
        """New rows at the end, each a sparse row over the columns, with their bounds and their items
        (`account`)."""
        self.A = sp.csr_array(sp.vstack([self.A, sp.csr_array(rows)]))
        self.row_lower = np.r_[self.row_lower, lower]
        self.row_upper = np.r_[self.row_upper, upper]
        self.account.join(items)

    def instance(self, start):
        """A fresh instance of the face's program, with no cost, that starts where `start` says."""
        return Kept(self.A, self.row_lower, self.row_upper, self.lower, self.upper, start.of(self))


class Start:
    """Where the next program of a solve starts: the status of each column and row of the face in the
    basis of the last program (none: `basis` None), and whether a program of the solve has run (the
    infeasibility of the first is that of the hard constraints)."""

    def __init__(self, basis):
        self.basis, self.ran = basis, False

    def of(self, face):
        """The statuses for the face's program: a row that the face added since the last program
        starts basic."""
        if self.basis is None:
            return None
        columns, rows = self.basis
        return list(columns), [*rows, *([BASIC] * (face.m - len(rows)))]

    def join(self, statuses):
        """The statuses of the rows that the face has just added, after a program that left a basis."""
        if self.basis is not None:
            self.basis[1].extend(statuses.tolist())

    def rest(self, columns, statuses, moved):
        """The columns that rest on a bound from now on, where `moved` says so."""
        if self.basis is not None:
            for j, status in zip(columns[moved].tolist(), statuses[moved].tolist()):
                self.basis[0][j] = status

    def keep(self, run, n, m):
        """The basis of `run` over the face's first n columns and m rows, for the next program (none
        after a program with no column, of which HiGHS holds no basis)."""
        self.ran = True
        self.basis = None if run.columns is None else (run.columns[:n].tolist(), run.rows[:m].tolist())


def solve(kept, step, first=False):
    """One run of the instance, or the named failure of its status. `first` marks the first program
    of a solve, whose infeasibility is that of the hard constraints; a later program runs on a face
    that an earlier one found feasible, so its infeasibility is numerical. A run that is no answer (a
    status that says nothing of the program, a singular basis, or basic values that miss it,
    `kept.Kept.run`) stops the solve by name."""
    run = kept.run()
    if run.status == OPTIMAL and run.answered:
        return run
    status = run.status
    reached = {'status': str(status).split('.')[-1], 'rows': kept.m, 'columns': kept.n}
    if run.singular:
        raise SolveFailure(
            NUMERICAL,
            step,
            f'the basis of HiGHS is singular on a program of {kept.m} rows and {kept.n} columns',
            reached,
        )
    if status == OPTIMAL:
        reached = {'status': reached['status'], 'missed': run.missed, 'rows': kept.m, 'columns': kept.n}
        raise SolveFailure(
            NUMERICAL,
            step,
            f'the optimum of HiGHS misses the program by {digits(run.missed)} of the size of its terms on a '
            f'program of {kept.m} rows and {kept.n} columns',
            reached,
        )
    stated = {'status': reached['status']}
    if status == Status.kUnboundedOrInfeasible:
        # the presolve of HiGHS can tell only that one of the two holds; a run with no cost decides
        status = Status.kUnbounded if not first or _feasible(kept) else Status.kInfeasible
    if status == Status.kInfeasible and first:
        raise SolveFailure(INFEASIBLE, 'the hard constraints', 'no answer meets them', stated)
    if status == Status.kInfeasible:
        raise SolveFailure(NUMERICAL, step, 'no answer on the face that the earlier ranks left', stated)
    if status == Status.kUnbounded:
        raise SolveFailure(UNBOUNDED, step, 'the objective has no finite optimum', stated)
    raise SolveFailure(
        NUMERICAL,
        step,
        f'HiGHS ended with the status {reached["status"]} on a program of {kept.m} rows and {kept.n} columns',
        reached,
    )


def _feasible(kept):
    """Whether the hard constraints have an answer: a run with no cost (the solve stops after it)."""
    kept.set_cost(np.zeros(kept.n))
    return kept.run().status == OPTIMAL


def exact(kept, run, step):
    """`run`, or a second run from its basis with tight tolerances when a dual of `run` has the
    wrong sign by more than RANKED_DUAL, or when its basic values miss a row or a bound of the program
    by more than HIGHS_TIGHT in the program's working units (`missed_by`); then, where the vertex of
    that basis breaks a row or a bound of the program in exact terms, the basis that pivots reach
    from it (`kept.Kept.mend`; see the module text)."""
    if _wrong_sign(kept, run) > RANKED_DUAL or run.missed_by > HIGHS_TIGHT:
        run = kept.tight()
        if run.status != OPTIMAL or not run.answered:
            reached = {'status': str(run.status).split('.')[-1]}
            raise SolveFailure(
                NUMERICAL, step, 'a run with tight tolerances ended without an answer', reached
            )
    mended = kept.mend(run)
    if mended is None:
        reached = {'rows': kept.m, 'columns': kept.n}
        raise SolveFailure(
            NUMERICAL,
            step,
            f'the vertex of the basis of HiGHS breaks a program of {kept.m} rows and {kept.n} columns, '
            'and no pivot of the dual simplex mends it',
            reached,
        )
    return mended


def _wrong_sign(kept, run):
    """The largest dual of the wrong sign for the side that its column or row rests on."""
    return max(
        _wrong(run.columns, run.d, kept.lower, kept.upper),
        _wrong(run.rows, run.y, kept.row_lower, kept.row_upper),
    )


def _wrong(status, dual, lower, upper):
    if not len(dual):
        return 0.0
    # a fixed column or an equality row takes a dual of either sign; a basic one has none
    open_ = lower < upper
    bad = np.where(
        (status == AT_LOWER) & open_,
        -dual,
        np.where((status == AT_UPPER) & open_, dual, np.where(status == AT_ZERO, np.abs(dual), 0.0)),
    )
    return float(bad.max(initial=0.0))


def pin(face, run):
    """Narrow `face` to the optimal face of `run`, a program over the face's columns and rows (and
    columns and rows of its own after them): each column and row of the face that rests on a bound
    with a dual of that bound's sign above RANKED_DUAL becomes an equality there. Gives the columns
    and the rows pinned."""
    n, m = len(face.lower), face.m
    face.account.pin(run, RANKED_DUAL)
    status, d = run.columns[:n], run.d[:n]
    up = (status == AT_LOWER) & (d > RANKED_DUAL) & (face.lower < face.upper)
    down = (status == AT_UPPER) & (d < -RANKED_DUAL) & (face.lower < face.upper)
    face.upper[up] = face.lower[up]
    face.lower[down] = face.upper[down]
    status, y = run.rows[:m], run.y[:m]
    rising = (status == AT_LOWER) & (y > RANKED_DUAL) & (face.row_lower < face.row_upper)
    falling = (status == AT_UPPER) & (y < -RANKED_DUAL) & (face.row_lower < face.row_upper)
    face.row_upper[rising] = face.row_lower[rising]
    face.row_lower[falling] = face.row_upper[falling]
    return np.flatnonzero(up | down), np.flatnonzero(rising | falling)


def optimize(face, w, start):
    """Each objective in written order on one instance of the face, each optimum pinned (`pin`).
    Gives the optima in working units; `start` keeps the basis of the last program."""
    optima = []
    if not w.costs:
        return optima
    kept = face.instance(start)
    for k, cost in enumerate(w.costs):
        kept.set_cost(cost)
        step = f'objective {k + 1}'
        run = solve(kept, step, first=not start.ran and k == 0)
        run = exact(kept, run, step)
        optima.append(float(run.objective))
        face.account.programs += 1
        face.account.objectives.append(face.account.programs)
        columns, rows = pin(face, run)
        kept.set_bounds(columns, face.lower[columns], face.upper[columns])
        kept.set_row_bounds(rows, face.row_lower[rows], face.row_upper[rows])
    start.keep(run, len(face.lower), face.m)
    return optima


def feasible(face, start):
    """The hard constraints of a solve whose ranks ran no program: one run with no cost."""
    run = solve(face.instance(start), 'the hard constraints', first=True)
    start.keep(run, len(face.lower), face.m)


def lost(w, optima, xi):
    """The objectives whose optimum the answer `xi` (working units) does not keep, each with its
    value and its optimum. Each term is held to HIGHS_FEASIBILITY of its size: a sum of 300
    shortfalls that the QP of HiGHS holds each to its tolerance loses 6.7e-6 of an optimum of 0.38,
    which a tolerance of the whole sum (A3's 1e-7 * max(1, |c|.|x|)) refuses."""
    out = []
    for k, (cost, best) in enumerate(zip(w.costs, optima)):
        value = float(cost @ xi)
        if value > best + HIGHS_FEASIBILITY * float(np.abs(cost) @ (1.0 + np.abs(xi))):
            out.append((k + 1, value, best))
    return out
