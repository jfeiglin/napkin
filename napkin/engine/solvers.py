"""The helpers that the numerical methods share for SciPy's Radau.

Each moving method (Sparse, which Component is, and MovingDeclared) drives a `scipy.integrate.Radau`
of the integration loop (`continuous/loop.py`) one step at a time. `radau_rate` gives the rate of
the solution of one step at a time of the step, and `retry_shorter` puts a solver back at the start
of the step that it has just taken, with a shorter limit (`tests/engine/test_radau_helpers.py`
checks both against closed forms).
"""

from __future__ import annotations

import numpy as np


def radau_rate(dense, at):
    """The rate of change of the solution of one step of SciPy's Radau at a time of the step. The
    solution is `y_old + Q @ (x, x², …)` with `x` the part of the step that has passed
    (`RadauDenseOutput` of scipy.integrate._ivp.radau), so its rate is `Q @ (1, 2x, …) / h`."""
    x = (at - dense.t_old) / dense.h
    powers = np.arange(1, dense.order + 2) * x ** np.arange(dense.order + 1)
    return dense.Q @ powers / dense.h


def retry_shorter(solver, held, max_step):
    """Put a SciPy Radau solver back at the start of the step that it has just taken, with no step from
    there longer than `max_step`: the one rule for retrying a Radau step (the pulse guard; a step that
    a trial state fails, or that a read of the step cap does not use, `loop.accept_step`). `held` is
    `dict(vars(solver))` from before that step: a step replaces what the solver holds and changes
    nothing in place (`scipy.integrate._ivp.radau.Radau._step_impl`), so this is the solver at the
    start of the step again. Its counts keep the work of the forgotten step. Each Newton factor holds 1/h, so the
    factors go: the next step keeps the Jacobian and factorizes at its own length."""
    counts = {name: getattr(solver, name) for name in ('nfev', 'njev', 'nlu')}
    vars(solver).clear()
    vars(solver).update(held)
    vars(solver).update(counts)
    solver.LU_real = solver.LU_complex = None
    solver.max_step = max_step
