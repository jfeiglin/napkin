"""The solve library: the selection order of a declared solver, on arrays.

A declared solver chooses an answer by the spec's selection order: the hard constraints, the written
objectives in order, fair sharing of the claims in each priority tier, the flows nearest their
requests, then the other unknowns nearest their references. This package does that on arrays, with
numpy, scipy, the HiGHS solver of `highspy` and the LDL' factorization of `qdldl`; the engine
forms the problems from programs.

- `Problem` (`problem`): unknowns, affine rows, ranked objectives and claims, in author units.
- `Solver` (`solver`): the selection order on a fresh HiGHS instance for each solve (`kept`), which
  starts from the basis of the solver's last answer, in working units (`scaled`), with its steps in
  `ranked`, `fair` and `distance`.
- `Account` (`account`): what an answer rests on, as data of its problem.
- `highs`: the engine's one access to HiGHS, which the instance of a solve and the working units read.
- The budgets of fair sharing and of the distance steps, in deterministic work, are the
  configuration's (`napkin.program.config.Budgets`), which a `Solver` takes as they are.
- `SolveFailure` (`failures`): a solve that cannot answer stops by name and never answers otherwise.

Local sharing does not solve here: rule E gives each coupled part its rates (`sharing.general`).
"""

from .failures import (
    DISTANCE_BUDGET,
    DROPPED,
    FAIR_BUDGET,
    INFEASIBLE,
    NUMERICAL,
    UNBOUNDED,
    SolveFailure,
)
from .problem import FLOW, INTERNAL, OTHER, Problem
from .solver import Answer, Solver

__all__ = [
    'DISTANCE_BUDGET',
    'DROPPED',
    'FAIR_BUDGET',
    'FLOW',
    'INFEASIBLE',
    'INTERNAL',
    'NUMERICAL',
    'OTHER',
    'UNBOUNDED',
    'Answer',
    'Problem',
    'SolveFailure',
    'Solver',
]
