"""One refined linear solve: the step that makes the numbers of the solve library exact.

A floating-point simplex and a Newton method each end within a tolerance of their answer (HiGHS's
1e-7, the distance method's 1e-9). Their answers carry more than their numbers: which bounds and rows
hold, that is the basis of a linear program and the active set of a distance step. Those give the
answer again as the solution of one square linear system, M z = b, whose matrix and right side are
data of the program (its coefficients, and the bounds on which the rest rests). `Factor` solves it by
one LU factorization and refines the solution against residuals summed in extended precision
(`np.longdouble`), EXACT_REFINEMENTS times, so that each number is the solution of that system to the
roundoff of its own value: the fair level 10/11 of `repro:tier` (`tools/verify.py`) comes out
0.9090909090909091, the nearest float, where HiGHS gave 0.9090909090909103 in the working units of
the library before (docs/design/decisions.md, change 45), and a row that the answer holds holds to
the roundoff of its terms. A system of at most EXACT_DENSE unknowns is factorized dense, by LAPACK; a
larger one by SuperLU.

A system whose rows can depend on one another (the conditions of a distance step on its active set)
is factorized with a small regularization, and refined against the system itself, so that the
regularization leaves nothing in the solution where the system has one.
"""

from __future__ import annotations

import numpy as np
import scipy.sparse as sp
from scipy.sparse.linalg import splu

from ..numerics import EXACT_DENSE, EXACT_REFINEMENTS


class Singular(Exception):
    """The matrix of a system is singular: the system has no one solution."""


class Factor:
    """One square matrix M, factorized once for solves with it and with its transpose; `factorized`,
    a matrix near M that is not singular where M can be, is factorized in its place."""

    def __init__(self, M, factorized=None):
        self.k = M.shape[0]
        self.dense = self.k <= EXACT_DENSE
        made = M if factorized is None else factorized
        if self.dense:
            self.M = made.toarray() if sp.issparse(made) else np.asarray(made, dtype=float)
            self.wide = (M.toarray() if sp.issparse(M) else np.asarray(M)).astype(np.longdouble)
        else:
            self.M = sp.csc_array(made)
            self.wide = sp.csc_array(M).astype(np.longdouble)
            try:
                self.lu = splu(self.M)
            except RuntimeError as failure:  # a zero pivot
                raise Singular(str(failure)) from None

    def once(self, rhs, transposed=False):
        """The solution with no refinement; `rhs` can have many columns."""
        if not self.dense:
            return self.lu.solve(rhs, trans='T' if transposed else 'N')
        try:
            return np.linalg.solve(self.M.T if transposed else self.M, rhs)
        except np.linalg.LinAlgError as failure:
            raise Singular(str(failure)) from None

    def solve(self, rhs, transposed=False):
        """The solution z of M z = rhs (of M' z = rhs, `transposed`), refined (see the module text);
        a right side in `np.longdouble` keeps the digits of the sums that made it."""
        right = np.asarray(rhs, dtype=np.longdouble)
        if not self.k:
            return np.zeros(right.shape)
        M = self.wide.T if transposed else self.wide
        wide = self.once(right.astype(float), transposed).astype(np.longdouble)
        for _ in range(EXACT_REFINEMENTS):
            change = self.once((right - M @ wide).astype(float), transposed).astype(np.longdouble)
            wide = wide + change
        z = np.where(np.abs(wide) <= np.abs(change), 0.0, wide).astype(float)  # a value with no digit is zero
        if not np.isfinite(z).all():
            raise Singular('the solution is not finite')
        return z
