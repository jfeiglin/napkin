"""The two distance steps of the selection order: the flows nearest their targets, then, with the
flows fixed, the other unknowns nearest their references (spec: "Final targets for flows and other
unknowns"). Each stage solves

    min 1/2 sum_j w_j (x_j - c_j)^2   with   row_lower <= A x <= row_upper,   lower <= x <= upper

in working units on the face that the earlier ranks left, where w_j is one for each coordinate of the
stage and zero for every other one (the INTERNAL unknowns, and the unknowns of the other stage). The
criterion is strictly convex in the coordinates of the stage, so their answer is unique.

The method is the dual semismooth Newton method of `scratch/networks/nearest.py` at af5428b: for each dual y,
x(y) = clip(c - A'y / w) is in the box, so only the rows are left to meet; each Newton step solves the
augmented system of the free coordinates, so the condition of A is not squared, with one factorization
while the free set stays, and an exact line search (the dual is piecewise quadratic along a step).
With rows that are all equalities and weights that are all positive, that is the whole method.
Prototype A3 adds two parts, where they are needed:

- a row with lower < upper gets a slack s in [lower, upper] and becomes A x - s == 0;
- a coordinate with no weight (a slack, an INTERNAL unknown, an unknown of the other stage) gets a
  proximal weight around a centre that moves to its last value (the proximal point method), until
  the weight times the last move, which is what the proximal term leaves in the conditions of the
  true problem, is within the tolerance of the rows.

Two changes to A3's method make it converge on the face that fair sharing leaves, where A3's did not
(1,200 Newton steps at 3,000 places):

- The line search stays exact with slacks too, where A3 used Armijo's. Each held claim had a width
  of about 1e-7 (its level held that much below it, in A3) or less, the dual is
  nearly flat outside it, and every coordinate can rest on a bound, so the Newton step is huge;
  Armijo's backtracking from a whole step stalls far from the maximum (the two bottlenecks: no
  convergence in 200 steps), where the exact search, which does not depend on the length of the
  step, converges in 3.
- The proximal weight starts at DISTANCE_FIRST_WEIGHT, the weight of a coordinate of the stage, and
  falls tenfold after each proximal problem that took at most DISTANCE_SETTLED_STEPS Newton steps,
  down to A3's DISTANCE_LAST_WEIGHT. With A3's weight from the start, a zero-weight level moves a
  thousand times as far as the dual, the free set changes at every step, and the first problem does
  not converge in 400 steps; with the weight one throughout, 176 proximal problems are needed. The
  schedule took 9 (101 Newton steps, 3.1 s).

The rows are met to DISTANCE_MET of their size. The ranks give the face exactly, by the numbers of
their bases (`solve/exact.py`), so the method meets no row that the ranks met only to HiGHS's
tolerance, and it has no rule for a stall there (docs/design/decisions.md, change 45).

The answer of a stage is then given again by exact solves on its active set (`_exact`,
`solve/exact.py`): each coordinate that the method left on a bound stays there, each row that is an
equality or whose slack rests on a bound holds exactly, and the other coordinates meet the conditions
of the minimum. The coordinates that the rows fix whatever the minimum come first, by a solve of
those rows alone (`_fixed`): so a route that a held store holds at zero is zero, where one solve of
all the conditions together leaves it at the roundoff of the others, -4.4e-43 L/h in seed 168 with
routes of `tests/engine/test_local_sharing.py`, and the store moves off its bound. The method meets
its rows only to DISTANCE_MET, so its active set need not be the answer's: a target 1e-12 past a row
meets it at once, with each coordinate left on a bound (two requests 1e-12 apart,
`tests/engine/test_allocation_bound_band.py`). So where the exact answer breaks a bound or a row by
more than EXACT_MET of the size of its terms, the set changes and the solves run again, up to
DISTANCE_EXACT_ROUNDS times: a free coordinate past a bound goes onto it, and each coordinate on a
bound that can move a broken row toward its value leaves the bound. So the answer meets each row and
bound to the roundoff of its terms, and at a vertex it has the numbers of the vertex. Where those
solves have no one answer, where their answer leaves a bound or a row by more than the precision of
the method, or where the rounds end, the answer of the method stays.

The Newton system [[D, E'], [E, -delta I]] has D > 0 and delta > 0: it is quasi-definite, so it has
an LDL' factorization in any symmetric order. Its pattern stays over a stage and only its diagonal
follows the free set, so `qdldl` (OSQP's LDL', Apache-2.0) orders it and analyses its pattern once a
stage, and each new diagonal is a numeric factorization alone, where SuperLU orders and pivots
afresh each time; each solve is refined DISTANCE_REFINEMENTS times against the system, since LDL'
does not pivot. At 30,000 places at normal need the method then takes its 446 steps in 45 s instead
of 342 s (`scratch/rewrite/p1/adopted.py` at af5428b); in prototype P1 its answers were within 6e-7
of SuperLU's. Without pivoting LDL' is not as sure: with weights up to 1 + DISTANCE_BOUND_WEIGHT and
delta = DISTANCE_REGULARIZATION, a solve's backward error |K x - b| / (|K| |x| + |b|) rose to 0.15 on
the objective's face of 3,000 places, where SuperLU's stays below 1e-15, and on another face its
steps, accurate to 1e-12, stalled where SuperLU's converged. So a stage starts by LDL' and goes on by
SuperLU from the dual point that it has reached, for the rest of the stage, at its first solve whose
backward error is above DISTANCE_LDL_ERROR or a factorization that LDL' refuses; and a stage that
does not converge so within its Newton steps runs again by SuperLU alone, within as many. Every step
keeps the method's rules; only the factorization of its system changes.

Budget: the Newton steps of one stage, for each of its two runs. A stage whose method does not
converge within them, or whose line search finds no maximum of the dual, goes to the QP of HiGHS,
the exact fallback, with a budget of QP iterations; a QP that does not finish within them stops the
solve with 'distance budget exceeded'. HiGHS holds a bound to its primal tolerance: a coordinate of
its answer past a bound by roundoff, EXACT_MET of 1 + |x|, goes onto it, and one further past stops
the solve with 'numerical', where a clip would hide a bound that the answer breaks. (A3: on the face
that fair sharing leaves at 3,000 places the method did not converge in 1,200 Newton steps; the QP
took 38 s and 20,561 iterations.) The fallback is not a sure answer: on that face at 3,000 places
it now ends with an error of HiGHS (a numerical failure), and on the fair face of the spec's worked
network, three places, it cycles to its iteration limit. At 300 and 1,000 places it finishes and
agrees with the method to 6.4e-7 (`scratch/rewrite/b1/solve/bench.py verify` at af5428b).
"""

from __future__ import annotations

import numpy as np
import qdldl
import scipy.sparse as sp
from scipy.sparse.csgraph import breadth_first_order, maximum_bipartite_matching
from scipy.sparse.linalg import splu

from ...core.errors import digits
from ..numerics import (
    DISTANCE_BOUND_WEIGHT,
    DISTANCE_EXACT_ROUNDS,
    DISTANCE_FIRST_WEIGHT,
    DISTANCE_FIXED_MET,
    DISTANCE_LAST_WEIGHT,
    DISTANCE_LDL_ERROR,
    DISTANCE_LM_ORDERS,
    DISTANCE_MET,
    DISTANCE_REFINEMENTS,
    DISTANCE_REGULARIZATION,
    DISTANCE_SETTLED_STEPS,
    DISTANCE_WEIGHT_STEP,
    EXACT_DENSE,
    EXACT_MET,
)
from . import exact
from .failures import DISTANCE_BUDGET, NUMERICAL, SolveFailure
from .kept import OPTIMAL, Status, quadratic
from .problem import FLOW, OTHER
from .scaled import power, row_max


class Unconverged(Exception):
    """The method did not meet the rows within its steps, or its dual has no maximum."""

    def __init__(self, steps, residual):
        super().__init__(f'no convergence in {steps} Newton steps (residual {residual:.1e})')
        self.steps, self.residual = steps, residual


def select(face, w, budgets):
    """The two stages on the face; gives the answer in working units (the order of `w`)."""
    A, row_lower, row_upper = face.A, face.row_lower, face.row_upper
    lower, upper = face.lower.copy(), face.upper.copy()
    flows, others = w.kind == FLOW, w.kind == OTHER
    xi = None
    if flows.any():
        # a flow's working unit is a power of two near its reference scale (`scaled.power`): its
        # weight is what is left of the metric
        weight = flows * (w.scale / w.metric_scale) ** 2
        xi = stage(A, row_lower, row_upper, lower, upper, w.target, weight, budgets, 'the flows')
        lower[flows] = upper[flows] = xi[flows]
    if others.any() or xi is None:
        # The LP chose the face in physical coordinates. Only the distance between remaining
        # nonflow values uses their declared metric. Change coordinates once for either QP method.
        free = others & (lower < upper)
        scale, target, weight = None, w.target, others * 1.0
        if np.any(w.metric_scale[free] != w.scale[free]):
            wanted = np.ones(w.n)
            wanted[free] = w.metric_scale[free] / w.scale[free]
            # A common change of the metric leaves its minimizer unchanged. Fit the relative
            # lengths to the physical boxes so QP primal tolerances still resolve their widths.
            widths = upper[free] - lower[free]
            widths = np.where(np.isfinite(widths), widths, 1.0)
            wanted[free] /= np.max(wanted[free] / widths)
            # each coordinate over a power of two near its length, which rounds no number; the
            # weights carry the rest of the metric
            scale = power(wanted)
            weight = others * (scale / wanted) ** 2
            A = sp.csr_array(A.multiply(scale))
            rows = power(row_max(A))
            A = sp.csr_array(A.multiply((1.0 / rows)[:, None]))
            row_lower, row_upper = row_lower / rows, row_upper / rows
            lower, upper, target = lower / scale, upper / scale, target / scale
        xi = stage(A, row_lower, row_upper, lower, upper, target, weight, budgets, 'the others')
        if scale is not None:
            xi *= scale
    return xi


def stage(A, row_lower, row_upper, lower, upper, target, weight, budgets, what):
    """One distance stage: the method within its budget, by LDL' and, where it does not converge so,
    again by SuperLU alone; else the QP of HiGHS within its own budget."""
    step = f'distance of {what}'
    for superlu in (False, True):
        try:
            return nearest(
                A, row_lower, row_upper, lower, upper, target, weight, budgets.newton_steps, superlu
            )
        except Unconverged as stopped:
            newton, residual = stopped.steps, stopped.residual
    status, x, taken = quadratic(A, row_lower, row_upper, lower, upper, target, weight, budgets.qp_iterations)
    reached = {'newton steps': newton, 'residual': residual, 'qp iterations': taken}
    if status == OPTIMAL:
        # HiGHS holds a bound to its primal tolerance, far above roundoff: a coordinate past a bound
        # by EXACT_MET of 1 + |x| at most, the roundoff of terms of size one in the units of the
        # stage, goes onto it, and one further past stops the solve, where a clip would hide it
        past = np.maximum(lower - x, x - upper)
        broken = np.flatnonzero(past > EXACT_MET * (1.0 + np.abs(x)))
        if not len(broken):
            return np.clip(x, lower, upper)
        j = int(broken[np.argmax(past[broken])])
        reached.update({'coordinate': j, 'past': float(past[j])})
        raise SolveFailure(
            NUMERICAL, step, f'the QP of HiGHS left coordinate {j} {digits(past[j])} past its bound', reached
        )
    if status == Status.kIterationLimit:
        raise SolveFailure(
            DISTANCE_BUDGET,
            step,
            f'the method did not converge in {newton} Newton steps (residual {digits(residual)}) '
            f'and the QP did not finish in {budgets.qp_iterations} iterations',
            reached,
        )
    reached['status'] = str(status).split('.')[-1]
    raise SolveFailure(NUMERICAL, step, f'the QP of HiGHS ended with the status {reached["status"]}', reached)


def nearest(A, row_lower, row_upper, lower, upper, target, weight, steps, superlu=False):
    """The method of the module text within `steps` Newton steps, its systems factorized by LDL' (and
    SuperLU where LDL' falls short) or, with `superlu`, by SuperLU alone; gives x, or raises
    `Unconverged`."""
    A = sp.csr_array(A)
    m = A.shape[0]
    if np.any(lower > upper + DISTANCE_MET * (1.0 + np.abs(lower))):
        raise Unconverged(0, np.inf)  # a crossed interval: the QP tells the failure
    fixed = upper <= lower
    x = np.where(fixed, np.minimum(lower, upper), 0.0)
    free = np.flatnonzero(~fixed)
    shift = A[:, np.flatnonzero(fixed)] @ x[fixed] if fixed.any() else np.zeros(m)
    size = abs(A[:, np.flatnonzero(fixed)]) @ np.abs(x[fixed]) if fixed.any() else np.zeros(m)
    B = sp.csr_array(A[:, free])
    lo_r, hi_r = row_lower - shift, row_upper - shift
    empty = np.diff(B.indptr) == 0
    slack = DISTANCE_FIXED_MET * (1.0 + size)
    if np.any(empty & ((lo_r > slack) | (hi_r < -slack))):
        raise Unconverged(0, float(np.max(np.maximum(lo_r, -hi_r)[empty])))
    keep = np.flatnonzero(~empty & (np.isfinite(lo_r) | np.isfinite(hi_r)))
    B, lo_r, hi_r = sp.csr_array(B[keep]), lo_r[keep], hi_r[keep]
    equal = lo_r == hi_r
    loose = np.flatnonzero(~equal)
    mk, nf, ns = B.shape[0], len(free), len(loose)
    # the coordinates z = (x of the free columns, a slack for each row with lower < upper), and the
    # rows B x - S s = e
    S = sp.csr_array((np.ones(ns), (loose, np.arange(ns))), shape=(mk, ns))
    E = sp.hstack([B, -S]).tocsr()
    e = np.where(equal, lo_r, 0.0)
    zl, zu = np.r_[lower[free], lo_r[loose]], np.r_[upper[free], hi_r[loose]]
    w = np.r_[weight[free], np.zeros(ns)]
    prox = w <= 0
    eps = DISTANCE_FIRST_WEIGHT
    w = np.where(prox, eps, w)
    c = np.r_[target[free], np.zeros(ns)]
    # the first centres of the proximal coordinates: the target in the box, a slack at its row there
    cx = np.clip(c[:nf], zl[:nf], zu[:nf])
    c[:nf][prox[:nf]] = cx[prox[:nf]]
    c[nf:] = np.clip(B[loose] @ cx, zl[nf:], zu[nf:])
    tolerance = DISTANCE_MET * (1.0 + np.abs(e) + abs(B) @ np.abs(cx))
    dual = _Dual(E, e, zl, zu, w, superlu)
    y = np.zeros(mk)
    taken = outer = 0
    while True:
        outer += 1
        z, y1, residual, used, met = _attempt(dual, c, y, tolerance, steps - taken)
        taken += used
        if met is None and taken < steps:
            # the retry of A3: a Levenberg-Marquardt term, as in a face of no width
            dual.lm = True
            z, y1, residual, used, met = _attempt(dual, c, y, tolerance, steps - taken)
            taken += used
            dual.lm = False
        if met is None:
            raise Unconverged(taken, residual)
        y = y1
        if not prox.any():
            break
        move = float(np.abs(z[prox] - c[prox]).max())
        c[prox] = z[prox]
        # the proximal term leaves eps * move in the conditions of the true problem: stop when
        # that is within the precision to which the rows were met (a tighter rule cycles there)
        if eps * move <= met * (1.0 + float(np.abs(z[prox]).max())):
            break
        if taken >= steps or outer >= steps:
            raise Unconverged(taken, residual)
        if used <= DISTANCE_SETTLED_STEPS and eps > DISTANCE_LAST_WEIGHT:
            eps = max(DISTANCE_LAST_WEIGHT, eps / DISTANCE_WEIGHT_STEP)
            dual.weigh(np.where(prox, eps, dual.w))
    z = _exact(E, e, zl, zu, dual.w, c, prox, np.r_[np.full(nf, -1), loose], z, tolerance)
    x[free] = z[:nf]
    return x


def _exact(E, e, zl, zu, w, c, prox, slack_row, z, tolerance):
    """The answer z of a stage again, by exact solves on an active set: each coordinate of the set
    stays on its bound, and each row that is an equality or whose slack rests on a bound holds
    exactly. The coordinates that those rows fix whatever the minimum come first (`_fixed`); the
    others meet the conditions of the stage's minimum on the rows left, w (z - c) + E'y = 0 (a
    coordinate of no weight on its proximal weight around its last value), by one refined solve
    (`exact.Factor`). The rows whose slack is free hold no condition; their slacks follow.

    The active set is first the method's, which meets its rows only to DISTANCE_MET. Where the answer
    breaks a bound or a row by more than EXACT_MET of the size of its terms, the set changes and the
    solves run again, up to DISTANCE_EXACT_ROUNDS times: a free coordinate past a bound goes onto it,
    and in a row that the answer breaks, each coordinate on a bound that can move the row toward its
    value leaves its bound. So the answer meets each row and bound to the roundoff of its terms, and
    gives at a vertex the vertex's numbers. Gives z where the solves have no one answer, where the
    answer breaks a bound or a row by more than the method's precision (an active set that was not
    the answer's), or where the rounds end with no such answer."""
    m, size = E.shape
    E = sp.csr_array(E)
    slack = slack_row >= 0
    row = np.maximum(slack_row, 0)
    centre = np.where(prox, z, c)
    reach = np.where(slack, tolerance[row] if m else 0.0, DISTANCE_MET * (1.0 + np.abs(z)))
    lower, upper = z <= zl, z >= zu  # the coordinates that the method left on a bound
    for _ in range(DISTANCE_EXACT_ROUNDS):
        free = ~lower & ~upper
        loose = np.zeros(m, dtype=bool)
        loose[slack_row[slack & free]] = True  # rows whose slack is free: no condition
        found = np.where(lower, zl, np.where(upper, zu, z)).astype(np.longdouble)
        try:
            held, solved = _fixed(E, e, ~loose, free & ~slack, found)
            if solved.any():
                found[solved] = _minimum(E, e, held, solved, w, centre, found)
        except exact.Singular:
            return z
        out = found.astype(float)
        follow = slack & free
        out[follow] = E[slack_row[follow]] @ out + out[follow]  # the slack of a loose row follows it
        terms = abs(E) @ np.abs(out) + np.abs(e)
        size_of = np.where(slack, terms[row] if m else 0.0, np.abs(out))
        below = free & (out < zl - EXACT_MET * size_of)
        above = free & (out > zu + EXACT_MET * size_of)
        miss = E @ out - e
        broken = ~loose & (np.abs(miss) > EXACT_MET * terms)
        if (
            np.any(zl[below] - out[below] > reach[below])
            or np.any(out[above] - zu[above] > reach[above])
            or np.any(np.abs(miss[broken]) > tolerance[broken])
        ):
            return z
        if not (below.any() or above.any() or broken.any()):
            return np.clip(out, zl, zu)
        # a coordinate on its lower bound can only rise, and one on its upper bound only fall
        part = sp.csr_array(E[np.flatnonzero(broken)]).tocoo()
        toward = part.data * np.sign(miss[np.flatnonzero(broken)])[part.row]
        rise = np.zeros(size, dtype=bool)
        fall = np.zeros(size, dtype=bool)
        rise[part.col[toward < 0]] = True
        fall[part.col[toward > 0]] = True
        leave_lower, leave_upper = lower & rise, upper & fall
        if not (below.any() or above.any() or leave_lower.any() or leave_upper.any()):
            return z  # a broken row that no coordinate on a bound can move
        lower = (lower & ~leave_lower) | below
        upper = (upper & ~leave_upper) | above
    return z


def _fixed(E, e, held, solved, found):
    """The coordinates `solved` that the rows `held` fix whatever the minimum, into `found`: the
    square and overdetermined parts of the decomposition of Dulmage and Mendelsohn. A maximum matching
    gives each row one coordinate; the minimum decides each coordinate that an alternating path (a
    coordinate, a row with it, the coordinate of that row) reaches from a coordinate that no row has,
    and the other rows have no term in those. So the matched rows of the other coordinates make a
    square system of their own, which one refined solve gives (`exact.Factor`): a zero that its rows
    give is zero. A row that the matching leaves out depends on the others, and holds no condition
    after. Gives the rows and the coordinates that are left; `exact.Singular` where the square system
    is singular."""
    rows, columns = np.flatnonzero(held), np.flatnonzero(solved)
    P = sp.csr_array(sp.csr_array(E[rows])[:, columns])
    P.eliminate_zeros()
    n = len(columns)
    match = maximum_bipartite_matching(P, perm_type='column')  # the coordinate of each row, or -1
    entry = P.tocoo()
    on = match[entry.row] >= 0
    alone = np.setdiff1d(np.arange(n), match)
    # the alternating paths, from a node n before the coordinates that no row has
    graph = sp.csr_array(
        (
            np.ones(on.sum() + len(alone)),
            (np.r_[entry.col[on], np.full(len(alone), n)], np.r_[match[entry.row[on]], alone]),
        ),
        shape=(n + 1, n + 1),
    )
    decided = np.zeros(n + 1, dtype=bool)
    decided[breadth_first_order(graph, n, directed=True, return_predecessors=False)] = True
    left = (match >= 0) & decided[match]
    mine = (match >= 0) & ~left
    if mine.any():
        known = np.where(solved, 0.0, found)
        right = e[rows[mine]] - sp.csr_array(E[rows[mine]]).astype(np.longdouble) @ known
        found[columns[match[mine]]] = exact.Factor(P[np.flatnonzero(mine)][:, match[mine]]).solve(right)
    held, solved = np.zeros_like(held), np.zeros_like(solved)
    held[rows[left]] = True
    solved[columns[decided[:n]]] = True
    return held, solved


def _minimum(E, e, held, solved, w, centre, found):
    """The coordinates `solved` at the minimum of the stage on the rows `held`, the others at their
    values in `found`: one refined solve of its conditions, [[W, P'], [P, 0]], factorized with
    -DISTANCE_REGULARIZATION in place of the zero block (`exact.Factor`), since rows can depend on one
    another."""
    k, rows = int(solved.sum()), int(held.sum())
    if not rows:
        return centre[solved]
    weight = w[solved]
    wide = found[~solved]
    if k + rows <= EXACT_DENSE:
        Ed = E.toarray()
        Eh = Ed[held]
        right = e[held] - Eh[:, ~solved].astype(np.longdouble) @ wide
        part = Eh[:, solved]
        K = np.zeros((k + rows, k + rows))
        K[:k, :k] = np.diag(weight)
        K[:k, k:], K[k:, :k] = part.T, part
        regular = K.copy()
        regular[k:, k:] = -DISTANCE_REGULARIZATION * np.eye(rows)
    else:
        Eh = sp.csr_array(E[np.flatnonzero(held)])
        right = e[held] - sp.csr_array(Eh[:, np.flatnonzero(~solved)]).astype(np.longdouble) @ wide
        part = sp.csr_array(Eh[:, np.flatnonzero(solved)])
        K = sp.block_array([[sp.diags_array(weight), part.T], [part, None]], format='csc')
        regular = sp.block_array(
            [
                [sp.diags_array(weight), part.T],
                [part, sp.diags_array(np.full(rows, -DISTANCE_REGULARIZATION))],
            ],
            format='csc',
        )
    right_side = np.r_[weight.astype(np.longdouble) * centre[solved], right]
    return exact.Factor(K, regular).solve(right_side)[:k]


def _attempt(dual, c, y, tolerance, steps):
    """`dual.solve`, where a singular Newton system is a step that did not converge."""
    try:
        return dual.solve(c, y, tolerance, steps)
    except RuntimeError:
        return None, y, np.inf, 1, None


class _Dual:
    """The dual of one proximal problem of `nearest` and its Newton steps, its systems factorized by
    LDL' (`_LDL`, one analysis of the pattern for the stage) until it falls short, then by SuperLU
    for the rest of the stage (see the module text)."""

    def __init__(self, E, e, zl, zu, w, superlu=False):
        self.E, self.ET, self.e, self.zl, self.zu, self.w = E, E.T.tocsr(), e, zl, zu, w
        self.m, self.N = E.shape
        self.lm = False
        self.superlu = superlu  # SuperLU factorizes the systems from now on
        self.ldl = None  # the LDL' of the stage's pattern, made at its first factorization
        self.factor = None
        if self.m:
            K = sp.block_array(
                [[sp.diags_array(np.ones(self.N)), self.ET], [E, sp.diags_array(-np.ones(self.m))]]
            ).tocsc()
            K.sort_indices()
            # the place of each diagonal entry of K in its data
            columns = np.repeat(np.arange(K.shape[1]), np.diff(K.indptr))
            self.diagonal = np.flatnonzero(K.indices == columns)
            self.K = K

    def weigh(self, w):
        """New weights; the next step factorizes again."""
        self.w = w
        self.factor = None

    def point(self, c, y):
        """x(y) and the residual of the rows there (the gradient of the dual)."""
        z = np.clip(c - (self.ET @ y) / self.w, self.zl, self.zu)
        return z, self.E @ z - self.e

    def solve(self, c, y, tolerance, steps):
        """Newton steps on the dual from y until every row is met; gives (z, y, the largest residual,
        the steps taken, the precision to which the rows are met: DISTANCE_MET, or None)."""
        z, r = self.point(c, y)
        if not self.m:
            return z, y, 0.0, 0, DISTANCE_MET
        for used in range(max(steps, 0)):
            if np.all(np.abs(r) <= tolerance):
                return z, y, float(np.abs(r).max()), used, DISTANCE_MET
            size = float(np.abs(r).max())
            u = c - (self.ET @ y) / self.w
            free = (u > self.zl) & (u < self.zu)
            # Levenberg-Marquardt: delta follows the residual, a power of ten, so that one
            # factorization serves while the free set and delta stay
            delta = (
                10.0 ** np.clip(np.ceil(np.log10(size)) - 2, *DISTANCE_LM_ORDERS)
                if self.lm
                else DISTANCE_REGULARIZATION
            )
            key = (free.tobytes(), delta)
            if self.factor is None or self.factor[0] != key:
                self.K.data[self.diagonal] = np.r_[
                    np.where(free, self.w, self.w * (1.0 + DISTANCE_BOUND_WEIGHT)), np.full(self.m, -delta)
                ]
                self.factor = (key, self._factorized())
            step = self._solved(key, np.r_[np.zeros(self.N), -r])[self.N :]
            # dual ascent: the gradient of the dual is r, and the step solves (E D E' + delta) step = r
            slope = float(r @ step)
            if slope <= 0:
                step, slope = r.copy(), float(r @ r)
            alpha = self.search(c, y, step, slope)
            if alpha is None:
                return z, y, size, used + 1, None  # the dual has no maximum: the rows cannot hold
            y = y + alpha * step
            z, r = self.point(c, y)
        met = DISTANCE_MET if np.all(np.abs(r) <= tolerance) else None
        return z, y, float(np.abs(r).max()), max(steps, 0), met

    def _factorized(self):
        """K with its present diagonal, factorized: by LDL' on the stage's analysis, or by SuperLU
        once LDL' has fallen short or where it refuses K."""
        if not self.superlu:
            try:
                if self.ldl is None:
                    self.ldl = _LDL(self.K)
                else:
                    self.ldl.update()
                return self.ldl
            except RuntimeError:  # a pivot of LDL' at zero: K is not quasi-definite enough for it
                self.superlu = True
        return splu(self.K, permc_spec='MMD_AT_PLUS_A')

    def _solved(self, key, rhs):
        """K x = rhs by the present factorization; a solve by LDL' that misses DISTANCE_LDL_ERROR makes the
        stage go on by SuperLU, from this system."""
        try:
            return self.factor[1].solve(rhs)
        except _Inaccurate:
            self.superlu = True
            self.factor = (key, self._factorized())
            return self.factor[1].solve(rhs)

    def search(self, c, y, step, slope):
        """The exact step along `step`: the derivative of the dual along it is piecewise linear and
        falls; between events its slope is minus the sum of w g^2 over the coordinates that are free.
        None when the derivative stays above zero: the dual has no maximum that way."""
        u = c - (self.ET @ y) / self.w
        g = (self.ET @ step) / self.w
        moving = g != 0
        u, g, w, zl, zu = u[moving], g[moving], self.w[moving], self.zl[moving], self.zu[moving]
        # A coordinate that the step moves by a subnormal amount (the rows of a target of 5e-324, a
        # request that `tests/engine/test_sharing_plan.py` makes) reaches a bound at a step that no
        # float holds: the division overflows to the infinity of its sign, the step of an infinite
        # bound, and its w g^2 is zero, so the event changes no slope. The overflow is that limit.
        with np.errstate(divide='ignore', invalid='ignore', over='ignore'):
            at_lower = np.where(np.isfinite(zl), (u - zl) / g, np.where(g > 0, np.inf, -np.inf))
            at_upper = np.where(np.isfinite(zu), (u - zu) / g, np.where(g > 0, -np.inf, np.inf))
        enter, leave = np.minimum(at_lower, at_upper), np.maximum(at_lower, at_upper)
        wg2 = w * g * g
        now = (enter <= 0) & (leave > 0)
        later = enter > 0
        ends = (now | later) & np.isfinite(leave)
        alphas = np.r_[enter[later], leave[ends]]
        change = np.r_[-wg2[later], wg2[ends]]
        order = np.argsort(alphas, kind='stable')
        alphas, change = alphas[order], change[order]
        slopes = -float(wg2[now].sum()) + np.r_[0.0, np.cumsum(change)]
        widths = np.diff(np.r_[0.0, alphas])
        values = slope + np.cumsum(slopes[:-1] * widths)
        at = np.flatnonzero(values <= 0.0)
        if not len(at):
            last = slopes[-1]
            base = float(values[-1]) if len(values) else slope
            left = float(alphas[-1]) if len(alphas) else 0.0
            return left + base / -last if last < 0 else None
        k = int(at[0])
        before = slope if k == 0 else float(values[k - 1])
        left = 0.0 if k == 0 else float(alphas[k - 1])
        return left + before / -slopes[k] if slopes[k] < 0 else left


class _Inaccurate(Exception):
    """A solve by LDL' whose backward error is above DISTANCE_LDL_ERROR."""


class _LDL:
    """The LDL' factorization of the quasi-definite Newton system K by qdldl: its order and the
    analysis of its pattern are made once (`__init__`), and `update` factorizes the values that K
    holds now, the pattern unchanged. A solve is refined DISTANCE_REFINEMENTS times against K, and one whose
    backward error is above DISTANCE_LDL_ERROR raises `_Inaccurate`."""

    def __init__(self, K):
        self.K = K
        self.solver = qdldl.Solver(sp.csc_matrix(K))
        self.size = abs(K)

    def update(self):
        self.solver.update(sp.csc_matrix(self.K))
        self.size = abs(self.K)

    def solve(self, rhs):
        x = self.solver.solve(rhs)
        for _ in range(DISTANCE_REFINEMENTS):
            x = x + self.solver.solve(rhs - self.K @ x)
        error = np.abs(self.K @ x - rhs).max(initial=0.0)
        scale = (self.size @ np.abs(x) + np.abs(rhs)).max(initial=0.0)
        if not (np.all(np.isfinite(x)) and error <= DISTANCE_LDL_ERROR * scale):
            raise _Inaccurate
        return x
