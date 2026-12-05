"""The engine's access to HiGHS.

The engine uses HiGHS through its public Python interface, the library `highspy`, at the version
that `requirements.lock` pins (docs/design/decisions.md, change 41). Only this module imports the
library. The other modules that use HiGHS read the names below: the instance of a solve and the
working form of the solve library (`kept.py`, `scaled.py`).
tests/engine/solve/test_highs_contract.py checks the version, each name, and answers against linprog.
"""

from __future__ import annotations

import highspy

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

# The solver drops each coefficient of SMALLEST (1e-9) or less without a word (`solve.scaled.dropped`).
SMALLEST = HighsOptions().small_matrix_value
