"""The engine's access to HiGHS, and the linear programs of local sharing, solved as
`scipy.optimize.linprog(..., method='highs')` solves them.

The engine uses HiGHS through its public Python interface, the library `highspy`, at the version
that `requirements.lock` pins (docs/design/decisions.md, change 41). Only this module imports the
library. The other modules that use HiGHS read the names below: the kept instance of a declared
solver (`napkin/engine/solve/kept.py`) and the saved state of a run (`napkin/engine/timeline/saved.py`).
tests/engine/solve/test_highs_contract.py checks the version, each name, and answers against linprog.

`solve` solves the linear programs of the selection order of local sharing
(`napkin/engine/timeline/selection.py`) and of the allocation at the bounds of a component
(`Allocation.linear_program`, `napkin/engine/allocation.py`) without the cost of linprog's wrapper.
linprog converts and checks its inputs, gives HiGHS five option values through a checker of each
option, solves, and checks the solution against the bounds and the constraints. For a program of
local sharing, that wrapper takes longer than the solver. `solve` gives the same arrays and the
same option values to the same version of HiGHS, a new instance for each program, and decides
success with the same check, so each solution is linprog's, bit for bit. (linprog uses the copy of
HiGHS that SciPy bundles. tests/engine/test_highs.py compares `solve` with linprog on many
programs.) Every other case goes to linprog itself, which gives its own result and messages: an
input that is not finite or not of the shapes that the allocation makes, a status of the solver
that is not optimal, and a solution that fails the check.
"""

from __future__ import annotations

import math

import highspy
import numpy as np
from scipy.optimize import OptimizeResult, linprog

# The parts of HiGHS that the engine uses (see the module text): a new instance of the solver is
# `Highs()`; the data that it takes and gives; its statuses; and its infinity.
Highs = highspy.Highs
HighsOptions, HighsLp, HighsHessian, HighsBasis = (
    highspy.HighsOptions,
    highspy.HighsLp,
    highspy.HighsHessian,
    highspy.HighsBasis,
)
MatrixFormat, HessianFormat = highspy.MatrixFormat, highspy.HessianFormat
HighsStatus, HighsModelStatus, HighsBasisStatus = (
    highspy.HighsStatus,
    highspy.HighsModelStatus,
    highspy.HighsBasisStatus,
)
kHighsInf = highspy.kHighsInf

# The option values that linprog gives HiGHS for method='highs' with its defaults
# (`scipy.optimize._linprog_highs`); every other option keeps the solver's default. The solver
# copies them from this object, which nothing changes.
OPTIONS = HighsOptions()
OPTIONS.presolve = 'on'
OPTIONS.highs_debug_level = 0  # kHighsDebugLevelNone, which highspy does not name
OPTIONS.log_to_console = False
OPTIONS.output_flag = False
OPTIONS.simplex_strategy = highspy.simplex_constants.SimplexStrategy.kSimplexStrategyDual
# The solver's tolerance for a satisfied bound: a solution may lie this far past it, in the units of
# the variables (served fractions from 0 to 1 at a boundary allocation).
FEASIBILITY = OPTIONS.primal_feasibility_tolerance
# linprog's check of a solution (`_check_result`), with its default tolerance of 1e-9.
TOLERANCE = np.sqrt(1e-9) * 10
# The solver refuses a program with a coefficient of LARGEST (1e15) or more (its "Model error", which
# linprog reports with the status of a program that has no answer, 2), drops each coefficient of
# SMALLEST (1e-9) or less without a word, and reads a bound of BOUNDLESS (1e20) or more as none.
LARGEST, SMALLEST = OPTIONS.large_matrix_value, OPTIONS.small_matrix_value
BOUNDLESS = OPTIONS.infinite_bound


def bounded(values):
    """Each infinite value as the solver's infinity, with its sign (linprog's `_replace_inf`). The
    solver's infinity is the float infinity in highspy 1.12, so the values stay as they are there."""
    if kHighsInf != math.inf:
        infinite = np.isinf(values)
        values[infinite] = np.sign(values[infinite]) * kHighsInf
    return values


def columns(matrix):
    """The arrays of `scipy.sparse.csc_array(matrix)` for a dense float matrix: for each column,
    the rows of its nonzero entries in increasing order, and their values."""
    column, row = np.nonzero(matrix.T)
    start = np.zeros(matrix.shape[1] + 1, dtype=np.int32)
    np.cumsum(np.bincount(column, minlength=matrix.shape[1]), out=start[1:])
    return start, row.astype(np.int32), matrix[row, column]


def solve(c, a_ub, b_ub, a_eq, b_eq, bounds):
    """`linprog(c, A_ub=a_ub, b_ub=b_ub, A_eq=a_eq, b_eq=b_eq, bounds=bounds, method='highs')`:
    its `x` and `success`, and its whole result when it does not succeed."""

    def fallback():
        return linprog(c, A_ub=a_ub, b_ub=b_ub, A_eq=a_eq, b_eq=b_eq, bounds=bounds, method='highs')

    cost = np.array(c, dtype=float).reshape(-1)
    upper_rows = np.array(a_ub, dtype=float)
    upper_limits = np.array(b_ub, dtype=float).reshape(-1)
    count = len(cost)
    equal_rows = np.zeros((0, count)) if a_eq is None else np.array(a_eq, dtype=float)
    equal_values = np.array([], dtype=float) if b_eq is None else np.array(b_eq, dtype=float).reshape(-1)
    limits = np.array(bounds, dtype=float)
    if (
        count == 0
        or upper_rows.shape != (len(upper_limits), count)
        or equal_rows.shape != (len(equal_values), count)
        or limits.shape != (count, 2)
        or not all(
            np.isfinite(part).all() for part in (cost, upper_rows, upper_limits, equal_rows, equal_values)
        )
        or np.isnan(limits).any()
    ):
        return fallback()
    start, index, value = columns(np.vstack((upper_rows, equal_rows)))
    rhs = bounded(np.concatenate((upper_limits, equal_values)))
    lp = HighsLp()
    lp.num_col_ = count
    lp.num_row_ = len(rhs)
    lp.a_matrix_.num_col_ = count
    lp.a_matrix_.num_row_ = len(rhs)
    lp.a_matrix_.format_ = MatrixFormat.kColwise
    lp.col_cost_ = cost
    lp.col_lower_ = bounded(limits[:, 0].copy())
    lp.col_upper_ = bounded(limits[:, 1].copy())
    lp.row_lower_ = bounded(np.concatenate((np.full(len(upper_limits), -math.inf), equal_values)))
    lp.row_upper_ = rhs
    lp.a_matrix_.start_ = start
    lp.a_matrix_.index_ = index
    lp.a_matrix_.value_ = value
    solver = Highs()
    error = HighsStatus.kError
    if solver.passOptions(OPTIONS) == error or solver.passModel(lp) == error or solver.run() == error:
        return fallback()
    if solver.getModelStatus() != HighsModelStatus.kOptimal:
        return fallback()
    objective = solver.getInfo().objective_function_value
    solution = solver.getSolution()
    x = np.array(solution.col_value)
    slack = rhs - solution.row_value
    residual, slack = slack[len(upper_limits) :], slack[: len(upper_limits)]
    if (
        np.isnan(x).any()
        or np.isnan(objective)
        or np.isnan(slack).any()
        or np.isnan(residual).any()
        or not np.all((x >= limits[:, 0] - TOLERANCE) & (x <= limits[:, 1] + TOLERANCE))
        or (slack < -TOLERANCE).any()
        or (np.abs(residual) > TOLERANCE).any()
    ):
        return fallback()
    return OptimizeResult(x=x, fun=objective, status=0, success=True)
