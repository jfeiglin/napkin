"""One HiGHS instance for one program, with its basis, and the QP of HiGHS.

    min c.x   with   row_lower <= A x <= row_upper,   lower <= x <= upper

This is HiGHS through its public Python interface, `highspy`, read through the names of
`napkin/engine/solve/highs.py` (the one module that imports it), on one thread. A program makes its
`Kept` instance fresh from its arrays and, as its warm start, a basis that it is given as data (the
status of each column and row, a number of `HighsBasisStatus`). So an answer follows from its program
and that basis alone, never from the path of an instance, and a run that resumes from a checkpoint,
which holds the basis, answers as the run that did not stop (docs/design/decisions.md, change 45).
Inside one program only its cost and its bounds change in place (the objectives and pins of
`ranked`), and each `run` starts from the basis of the last one.

The numbers of a run are those of its final basis, not HiGHS's own (`Kept._vertex`): the columns and
rows that are not basic rest on their bounds, and one exact solve with the basis matrix gives the
values of the basic ones and the duals (`exact.Factor`). HiGHS holds a row to its tolerance, 1e-7: it
gave the fair level 10/11 of `repro:tier` (`tools/verify.py`) as 0.9090909090909103 in the working
units of the library before (docs/design/decisions.md, change 45). The basis gives
0.9090909090909091, the nearest float, which pins and fair levels then read. The signs: the dual of a
column is its reduced cost d = c - A'y, at least zero at a lower bound and at most zero at an upper
bound; the dual y of a row is at least zero when the row rests on its lower side and at most zero on
its upper side.

A run whose status says nothing of the program (not in STATED), whose basis is singular, or whose
basic values miss a row or a bound of the program by more than HIGHS_MISS times the primal tolerance
of the run, relative to the size of its terms, is no answer (`Kept.run`), and the solve stops by name
(`ranked.solve`). A program or a change of it that HiGHS refuses stops the solve with a
`SolveFailure` (`numerical`) too.

HiGHS ends on a basis whose values meet the program to its tolerance, 1e-10 at its tightest, so the
vertex of that basis can break a row or a bound by less: with two requests 1e-12 apart
(`tests/engine/test_allocation_bound_band.py`), a fair level t rested on its upper bound and the row
of a held store was basic, broken by 1e-12, the numbers of no answer. `Kept.mend` takes a vertex that
breaks a row or a bound by more than EXACT_MET of the size of its terms (those that give it from the
bounds of what rests, `Kept._roundoff`) to a basis whose vertex meets the program, by the pivots of the dual
simplex, each with the exact numbers of its basis. The value that breaks its bound by the most leaves
the basis, onto that bound. Of the columns and rows that rest and can move it toward the bound, the
one whose dual reaches zero first enters (the ratio test, with Harris's tolerance RANKED_DUAL), so
each dual keeps its sign and the basis stays optimal: above, t leaves its bound and the row holds.
The instance then holds the new basis. A vertex that no pivot can mend, or that EXACT_PIVOTS pivots
do not mend, is no answer (`ranked.exact`).

`quadratic` solves the convex QP of a distance step on an instance of its own, the exact fallback of
the distance method.
"""

from __future__ import annotations

from contextlib import contextmanager

import numpy as np
import scipy.sparse as sp

from ..numerics import EXACT_MET, EXACT_PIVOTS, HIGHS_MISS, HIGHS_TIGHT, RANKED_DUAL
from . import exact, highs
from .failures import NUMERICAL, SolveFailure

INF = highs.kHighsInf
Status = highs.HighsModelStatus
OPTIMAL, EMPTY = Status.kOptimal, Status.kModelEmpty
BASIC = int(highs.HighsBasisStatus.kBasic)
AT_LOWER = int(highs.HighsBasisStatus.kLower)
AT_UPPER = int(highs.HighsBasisStatus.kUpper)
AT_ZERO = int(highs.HighsBasisStatus.kZero)
ERROR = highs.HighsStatus.kError
# The step that a `SolveFailure` names when HiGHS refuses a program or a change of the instance.
STEP = 'the instance of HiGHS'
# The statuses that say something of the program. Any other (kUnknown, an error of HiGHS) says nothing
# of it: the run is no answer (`Kept.run`).
STATED = (OPTIMAL, EMPTY, Status.kInfeasible, Status.kUnbounded, Status.kUnboundedOrInfeasible)
SOLVED = 64  # the right sides that one solve with a basis matrix takes (`Kept._roundoff`)
PRIMAL_SIMPLEX = 4  # HiGHS's simplex_strategy for the primal simplex


class Run:
    """What one run of HiGHS gives: its status, the values and duals of the columns and the rows of
    its final basis (`Kept._vertex`), the objective, the simplex iterations that it took, and the
    status of each column and row in that basis (numbers of `HighsBasisStatus`); `Kept.run` adds
    whether it answers the program and by how much its values miss it: relative to the size of the
    terms (`missed`), and in the program's own working units (`missed_by`)."""

    def __init__(self, status, iterations):
        self.status, self.iterations = status, iterations
        self.x = self.d = self.row_value = self.y = self.objective = None
        self.columns = self.rows = None
        self.answered, self.missed, self.missed_by, self.singular = None, None, None, False


def _options():
    # The thread count is left at HiGHS's default, as linprog leaves it. The process has one pool of
    # threads, made by the first instance that runs; an instance that asks another count than that
    # pool's fails to solve. The simplex and the QP solver run serially either way.
    options = highs.HighsOptions()
    options.output_flag = False
    options.log_to_console = False
    return options


def _i32(values):
    return np.ascontiguousarray(values, dtype=np.int32)


def _f64(values):
    return np.ascontiguousarray(values, dtype=np.float64)


def _model(A, row_lower, row_upper, lower, upper, cost):
    A = sp.csc_array(A)
    A.sort_indices()
    m, n = A.shape
    lp = highs.HighsLp()
    lp.num_col_, lp.num_row_ = n, m
    lp.a_matrix_.num_col_, lp.a_matrix_.num_row_ = n, m
    lp.a_matrix_.format_ = highs.MatrixFormat.kColwise
    lp.a_matrix_.start_ = _i32(A.indptr)
    lp.a_matrix_.index_ = _i32(A.indices)
    lp.a_matrix_.value_ = _f64(A.data)
    lp.col_cost_ = _f64(cost)
    lp.col_lower_, lp.col_upper_ = _f64(lower), _f64(upper)
    lp.row_lower_, lp.row_upper_ = _f64(row_lower), _f64(row_upper)
    return lp


class Kept:
    """One HiGHS instance with its program (see the module text): the program `A`, its row bounds, its
    column bounds and its cost (none: zero), and a basis to start from (`(column statuses, row
    statuses)`, each status a number of `HighsBasisStatus`), or None."""

    def __init__(self, A, row_lower, row_upper, lower, upper, basis=None, cost=None):
        self.m, self.n = A.shape
        self.A = sp.csr_array(A)  # the program's matrix, for the values of a basis and their check
        self.cost = np.zeros(self.n) if cost is None else _f64(cost).copy()
        self.s = highs.Highs()
        self.s.passOptions(_options())
        if self.s.passModel(_model(A, row_lower, row_upper, lower, upper, self.cost)) == ERROR:
            raise SolveFailure(NUMERICAL, STEP, 'HiGHS refused the program')
        # the bounds that the instance holds
        self.lower, self.upper = _f64(lower).copy(), _f64(upper).copy()
        self.row_lower, self.row_upper = _f64(row_lower).copy(), _f64(row_upper).copy()
        if basis is not None:
            self._set_basis(*basis)

    # -- changes in place --------------------------------------------------------------------------
    def set_cost(self, cost):
        """The whole cost vector."""
        self.cost = _f64(cost).copy()
        if self.n:
            self.s.changeColsCost(self.n, _i32(np.arange(self.n)), self.cost)

    def set_bounds(self, index, lower, upper):
        """The bounds of the columns `index`. A change that HiGHS refuses stops the solve rather than
        leave the instance apart from its program."""
        index = _i32(index)
        if len(index):
            self.lower[index], self.upper[index] = lower, upper
            status = self.s.changeColsBounds(
                len(index), index, _f64(self.lower[index]), _f64(self.upper[index])
            )
            if status == ERROR:
                raise SolveFailure(NUMERICAL, STEP, 'HiGHS refused the bounds of columns')

    def set_row_bounds(self, index, lower, upper):
        """The bounds of the rows `index`."""
        index = np.asarray(index, dtype=np.int64)
        self.row_lower[index], self.row_upper[index] = lower, upper
        # the binding of highspy changes the bounds of one row a call
        change = self.s.changeRowBounds
        for i, low, high in zip(
            index.tolist(), self.row_lower[index].tolist(), self.row_upper[index].tolist()
        ):
            if change(i, low, high) == ERROR:
                raise SolveFailure(NUMERICAL, STEP, 'HiGHS refused the bounds of rows')

    def basis(self):
        """The basis that HiGHS holds, as data: (column statuses, row statuses), each a number of
        `HighsBasisStatus`; None where it holds none."""
        basis = self.s.getBasis()
        if not basis.valid:
            return None
        return [int(each) for each in basis.col_status], [int(each) for each in basis.row_status]

    def _set_basis(self, cols, rows):
        basis = highs.HighsBasis()
        basis.col_status = [highs.HighsBasisStatus(each) for each in cols]
        basis.row_status = [highs.HighsBasisStatus(each) for each in rows]
        basis.valid = True
        basis.alien = True  # HiGHS checks the basis and mends it where its matrix is singular
        if self.s.setBasis(basis) == ERROR:
            raise SolveFailure(NUMERICAL, STEP, 'HiGHS refused the basis')

    @contextmanager
    def option(self, name, value):
        """An option of HiGHS changed for the runs inside the block."""
        saved = self.s.getOptionValue(name)[1]
        self.s.setOptionValue(name, value)
        try:
            yield
        finally:
            self.s.setOptionValue(name, saved)

    # -- solve -------------------------------------------------------------------------------------
    def run(self):
        """One run of HiGHS from the present basis, with the numbers of its final basis and
        `answered`: whether it is an answer (see the module text)."""
        s = self.s
        if s.run() == ERROR:
            run = Run(Status.kSolveError, 0)
            run.answered = False
            return run
        run = Run(s.getModelStatus(), max(0, s.getInfo().simplex_iteration_count))
        run.answered = run.status in STATED
        if run.status == EMPTY:
            # no column is left: the answer is empty
            run.status = OPTIMAL
            run.x, run.d, run.objective = np.zeros(0), np.zeros(0), 0.0
            run.row_value, run.y = np.zeros(self.m), np.zeros(self.m)
            run.missed = run.missed_by = 0.0
        elif run.status == OPTIMAL:
            basis = self.basis()
            try:
                if basis is None:
                    raise exact.Singular('HiGHS holds no basis of its optimum')
                self._vertex(run, *basis)
            except exact.Singular:
                run.answered, run.singular = False, True
                return run
            run.missed, run.missed_by = self._missed(run.x, run.row_value)
            run.answered = run.missed <= HIGHS_MISS * s.getOptionValue('primal_feasibility_tolerance')[1]
        return run

    def _vertex(self, run, columns, rows):
        """The numbers of the basis (columns, rows) on `run`: each column and row that is not basic on
        its bound, the basic ones and the duals by one exact solve with the basis matrix, the rows
        that are not basic over the basic columns (`exact.Factor`). Gives the basic columns, the rows
        that rest, their rows of the program and the factor of the basis matrix."""
        columns, rows = np.array(columns), np.array(rows)
        A, cost = self.A, self.cost
        basic, tight = columns == BASIC, rows != BASIC
        x = np.where(columns == AT_UPPER, self.upper, np.where(columns == AT_LOWER, self.lower, 0.0))
        x[basic | ~np.isfinite(x)] = 0.0
        side = np.where(rows == AT_UPPER, self.row_upper, np.where(rows == AT_LOWER, self.row_lower, 0.0))
        side[~np.isfinite(side)] = 0.0
        B, T = np.flatnonzero(basic), np.flatnonzero(tight)
        if len(B) != len(T):
            raise exact.Singular('the basis has not one basic column for each row that rests')
        rest = sp.csr_array(A[T] if len(T) < self.m else A)
        factor = exact.Factor(rest[:, B])
        x[B] = factor.solve(side[T] - rest.astype(np.longdouble) @ x.astype(np.longdouble))
        y = np.zeros(self.m)
        y[T] = factor.solve(cost[B], transposed=True)
        d = cost - A.T @ y
        d[B] = 0.0
        value = A @ x
        value[T] = side[T]
        run.x, run.d, run.row_value, run.y = x, d, value, y
        run.objective = float(cost @ x)
        run.columns, run.rows = columns, rows
        return B, T, rest, factor

    def mend(self, run):
        """`run` where the vertex of its basis meets each row and bound of the program to EXACT_MET of
        the size of its terms, else the run of the basis that dual simplex pivots from its basis reach
        (see the module text). None where no pivot can move a value that breaks a bound toward it, or
        where EXACT_PIVOTS pivots reach no such basis."""
        if run.columns is None:
            return run  # a program with no column: no basis, and no value to break a bound
        columns, rows = np.array(run.columns), np.array(run.rows)
        n, basis = self.n, None
        for pivots in range(EXACT_PIVOTS + 1):
            broken, rises, parts = self._broken(run)
            if len(broken):
                try:
                    basis = basis or self._vertex(run, columns, rows)
                    wrong = ~self._roundoff(run, broken, rises, basis)
                except exact.Singular:
                    return None
                broken, rises, parts = broken[wrong], rises[wrong], parts[wrong]
            if not len(broken):
                if pivots:
                    self._set_basis(columns.tolist(), rows.tolist())
                    run.missed, run.missed_by = self._missed(run.x, run.row_value)
                return run
            if pivots == EXACT_PIVOTS:
                return None
            worst = int(np.argmax(parts))
            leaving, rise = int(broken[worst]), bool(rises[worst])
            try:
                entering = self._entering(run, leaving, rise, basis)
                if entering < 0:
                    return None
                for index, status in ((leaving, AT_LOWER if rise else AT_UPPER), (entering, BASIC)):
                    if index < n:
                        columns[index] = status
                    else:
                        rows[index - n] = status
                basis = self._vertex(run, columns, rows)
            except exact.Singular:
                return None

    def _broken(self, run):
        """The columns and the rows (indices over the columns, then the rows) whose value on `run` breaks a
        bound by more than EXACT_MET of its size (a row's terms and its bound, a column's value and its
        bound), whether each is below its lower bound, and the part of that size by which it is off."""
        value = np.r_[run.x, run.row_value]
        size = np.r_[np.abs(run.x), abs(self.A) @ np.abs(run.x)]
        lower, upper = np.r_[self.lower, self.row_lower], np.r_[self.upper, self.row_upper]
        with np.errstate(invalid='ignore'):
            below = (lower - value) / (size + np.abs(lower))
            above = (value - upper) / (size + np.abs(upper))
        below[~(lower - value > EXACT_MET * (size + np.abs(lower)))] = 0.0
        above[~(value - upper > EXACT_MET * (size + np.abs(upper)))] = 0.0
        broken = np.flatnonzero((below > 0.0) | (above > 0.0))
        return broken, below[broken] > 0.0, np.maximum(below, above)[broken]

    def _roundoff(self, run, broken, rises, basis):
        """Whether each of the basic values `broken` is on its bound but for the roundoff of what gives it.
        A basic value is a sum over the rows that rest, g . (their bounds less their other terms), and its
        size is the sum of the sizes of these: so a zero that rows of size one give is right to EXACT_MET
        of one, and not of itself."""
        B, T, rest, factor = basis
        own = sp.csr_array(sp.vstack([sp.eye_array(self.n), self.A], format='csr')[broken])[:, B]
        terms, given = abs(rest) @ np.abs(run.x) + np.abs(run.row_value[T]), []
        for first in range(0, len(broken), SOLVED):
            g = factor.solve(own[first : first + SOLVED].toarray().T, transposed=True)
            given.append(np.abs(g).T @ terms)
        value = np.r_[run.x, run.row_value][broken]
        edge = np.where(
            rises, np.r_[self.lower, self.row_lower][broken], np.r_[self.upper, self.row_upper][broken]
        )
        return np.abs(value - edge) <= EXACT_MET * np.concatenate(given)

    def objective_size(self, run):
        """The size of the terms of the objective of `run`: a sum over the bounds of what rests, by their
        duals."""
        there = np.abs(run.x)
        return float(np.abs(run.d) @ there + np.abs(run.y) @ (abs(self.A) @ there))

    def _entering(self, run, leaving, rise, basis):
        """The column or the row that enters the basis where the basic value `leaving` goes onto the
        bound that it breaks (its lower one: `rise`), by the ratio test of the dual simplex with
        Harris's tolerance, RANKED_DUAL: of the columns and rows that rest and can move the value
        toward that bound, the one whose dual reaches zero first, so that each dual keeps its sign,
        and among those within the tolerance of it, the one that moves the value most. -1 where none
        can move it."""
        B, T, rest, factor = basis
        n, A = self.n, self.A
        if leaving < n:
            own = np.zeros(n)
            right = np.zeros(len(B))
            right[np.searchsorted(B, leaving)] = 1.0
        else:
            own = A[[leaving - n]].toarray().ravel()
            right = own[B]
        g = factor.solve(right, transposed=True)
        # the change of the leaving value for one unit of each column, and of each row that rests
        alpha = np.r_[own - rest.T @ g, np.zeros(self.m)]
        alpha[n + T] = g
        size = np.r_[np.abs(own) + abs(rest).T @ np.abs(g), np.full(self.m, np.abs(g).max(initial=0.0))]
        status = np.r_[run.columns, run.rows]
        dual = np.r_[run.d, run.y]
        open_ = np.r_[self.lower < self.upper, self.row_lower < self.row_upper]
        toward = alpha if rise else -alpha
        moves = (status != BASIC) & open_ & (np.abs(alpha) > EXACT_MET * size)
        up = moves & ((status == AT_LOWER) | (status == AT_ZERO)) & (toward > 0.0)
        down = moves & ((status == AT_UPPER) | (status == AT_ZERO)) & (toward < 0.0)
        can = up | down
        if not can.any():
            return -1
        slack = np.where(up, np.maximum(dual, 0.0), np.maximum(-dual, 0.0))[can]
        step = np.abs(alpha[can])
        within = slack / step <= ((slack + RANKED_DUAL) / step).min()
        return int(np.flatnonzero(can)[within][np.argmax(step[within])])

    def _missed(self, x, value):
        """The most by which the values x miss a row or a bound of the program: relative to the size
        of the row's terms or of the value, and in the program's working units."""
        if not len(x):
            return 0.0, 0.0
        rows = np.maximum(self.row_lower - value, value - self.row_upper)
        columns = np.maximum(self.lower - x, x - self.upper)
        relative = max(
            (rows / (1.0 + abs(self.A) @ np.abs(x))).max(initial=0.0),
            (columns / (1.0 + np.abs(x))).max(initial=0.0),
        )
        return float(relative), float(max(rows.max(initial=0.0), columns.max(initial=0.0)))

    def tight(self):
        """One more run from the present basis with the tightest tolerances of HiGHS, so that its
        basis is optimal where the first run left a dual of the wrong sign or a value off its row
        within HiGHS's tolerance (`ranked.exact`)."""
        with (
            self.option('dual_feasibility_tolerance', HIGHS_TIGHT),
            self.option('primal_feasibility_tolerance', HIGHS_TIGHT),
        ):
            return self.run()


def resting(lower, upper):
    """The status of a column or a row that is not basic: on a finite bound, or at zero when it is
    free."""
    if np.isfinite(lower):
        return AT_LOWER
    if np.isfinite(upper):
        return AT_UPPER
    return AT_ZERO


def quadratic(A, row_lower, row_upper, lower, upper, target, weight, iterations):
    """min 1/2 sum w (x - c)^2 over the rows and bounds, by the QP of HiGHS on an instance of its own
    with at most `iterations` iterations. Gives (status, x, iterations taken)."""
    n = A.shape[1]
    s = highs.Highs()
    s.passOptions(_options())
    if s.passModel(_model(A, row_lower, row_upper, lower, upper, -weight * target)) == ERROR:
        return Status.kSolveError, None, 0
    weighed = np.flatnonzero(weight > 0)
    if len(weighed):
        # a diagonal Hessian, by its lower triangle column by column; a column of no weight has none
        hessian = highs.HighsHessian()
        hessian.dim_ = n
        hessian.format_ = highs.HessianFormat.kTriangular
        hessian.start_ = _i32(np.r_[0, np.cumsum(weight > 0)])
        hessian.index_ = _i32(weighed)
        hessian.value_ = _f64(weight[weighed])
        if s.passHessian(hessian) == ERROR:
            return Status.kSolveError, None, 0
    s.setOptionValue('qp_iteration_limit', int(iterations))
    if s.run() == ERROR:
        return Status.kSolveError, None, 0
    status, info = s.getModelStatus(), s.getInfo()
    taken = max(0, info.qp_iteration_count) + max(0, info.simplex_iteration_count)
    if status == EMPTY:
        return OPTIMAL, np.zeros(0), taken
    return status, np.array(s.getSolution().col_value), taken
