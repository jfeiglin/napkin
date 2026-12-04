"""The solve library: the selection order of a declared solver and of local sharing, on arrays.

A declared solver chooses an answer by the spec's selection order: the hard constraints, the written
objectives in order, fair sharing of the claims in each priority tier, the flows nearest their
requests, then the other unknowns nearest their references. This package does that on arrays, with
numpy, scipy, the HiGHS solver of `highspy` and the LDL' factorization of `qdldl`; the engine
forms the problems from programs.

- `Problem` (`problem`): unknowns, affine rows, ranked objectives and claims, in author units.
- `Solver` (`solver`): the selection order on a fresh HiGHS instance for each solve (`kept`), which
  starts from the basis of the solver's last answer, in working units (`scaled`), with its steps in
  `ranked`, `fair` and `distance`.
- `highs`: the engine's one access to HiGHS, which the instance of a solve, the working units and
  the allocation at the bounds of a component read.
- The budgets of fair sharing and of the distance steps, in deterministic work, are the
  configuration's (`napkin.program.config.Budgets`), which a `Solver` takes as they are.
- `SolveFailure` (`failures`): a solve that cannot answer stops by name and never answers otherwise.

Local sharing answers here a coupled part that no closed form answers: the problem of the declared
solvers' builder without constraints and objectives (`timeline.network.Instant._general`).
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
