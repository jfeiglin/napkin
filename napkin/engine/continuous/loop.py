"""The one integration loop of the moving methods: the solver, and one accepted step of it with its
events (docs/audit/README.md, 3.2).

A method supplies its field (the rates that the solver integrates), its watches (the sources of the
events of a step) and its booking. The loop owns what is the same for every method:

- the only construction of a solver (`solver`): SciPy's Radau;
- one accepted step (`accept_step`): the rate guard steps the solver (`rate_guard.step`), and a failure
  of the rates or of the solver stops the run;
- the stall rule (`stalled`): after `STALLED_STEPS` accepted steps in a row, each shorter than the
  time between two moments that the run tells apart (`Numerics.crossing`), the run stops with the kind
  `chattering`;
- the events: each watch reads the dense solution of the step, and the first event ends the step;
- the progress rule: a segment whose first event is at its start stops the run with the kind
  `no_progress`;
- the shape of a pending step (`Step`).
"""

from typing import Any, NamedTuple

import numpy as np
from scipy.integrate import Radau

from ...core.errors import ExpressionError
from ..failures import SimulationError
from ..numerics import STALLED_STEPS
from . import rate_guard


class Step(NamedTuple):
    """A pending step: from `start` to `end`, its dense `solution`, the state `y` at `end`, and whether
    its segment `ended` there (at an event, or where a request meets a hard limit)."""

    start: float
    end: float
    solution: Any
    y: np.ndarray
    ended: bool


def stopped(t, why):
    """How a method says that the run stops at time t, and why."""
    return f'The run stops at t = {t:g} h: {why}'


def stall_reason(crossing, first):
    """Why a stalled solver stops the run: the one wording of the stall rule."""
    return (
        f'the steps of the solver stayed shorter than {crossing:g} h for '
        f'{STALLED_STEPS} steps in a row, from t = {first:g} h'
    )


def solver(field, t, y, until, *, first_step, rtol, atol, sparsity):
    """The solver of a segment from the state `y` at time `t` toward `until`: SciPy's Radau on `field`,
    with the sparse pattern of its Jacobian."""
    return Radau(field, t, y, until, first_step=first_step, rtol=rtol, atol=atol, jac_sparsity=sparsity)


def extend(solver, until):
    """Let `solver` go on toward `until`. Radau stops exactly at its bound: where only the window of the
    run ended there, the accepted state, the Jacobian and the control of the step size stay valid."""
    if solver.t_bound != until:
        solver.t_bound = until
        if solver.status == 'finished' and solver.t < until:
            solver.status = 'running'


def stalled(counter, start, end, crossing):
    """The stall rule, for an accepted step from `start` to `end`: True when this step and the
    `STALLED_STEPS - 1` accepted steps before it are each shorter than `crossing`. `counter` holds
    `brief`, the accepted steps in a row that are shorter than `crossing`, and `brief_from`, the start
    of the first of them. A longer step starts the count again. A step that the solver does not accept
    does not change the count."""
    if end - start >= crossing:
        counter.brief, counter.brief_from = 0, None
        return False
    if not counter.brief:
        counter.brief_from = float(start)
    counter.brief += 1
    return counter.brief >= STALLED_STEPS


def accept_step(
    solver, watches, *, guard, counter, crossing, failed, first, capture=None, turns=(), accepted=None
):
    """One accepted step of `solver`, and the `Step` that it makes pending, with its events.

    - The rate guard steps the solver with `guard`. A failure of an evaluation of the rates stops the
      run with the kind `evaluation`, and a failure of the solver with `integration_failed`.
    - The stall rule counts the step on `counter` (`stalled`), which a checkpoint keeps: the count
      goes on across the segments and through a resume. A stalled solver stops the run with the
      kind `chattering`, and `failed(t, why)` says what the method did.
    - `capture` (a `CollocationRates`, or None) takes the rates of the step from its dense solution.
    - Each watch, `watch(solution, start, end, y)`, gives the events of the step on its dense solution:
      (time, owner, kind). The first ends the step there, and its segment.
    - With no event, `accepted(end, y)` tests the state that the solver accepted at the end of the step,
      where it evaluated the rates.
    - A segment also ends at the end of the solver's window when that is in `turns`, a time where a
      request meets a hard limit.
    - The progress rule: a segment that ends at or before `first`, its start, stops the run with the
      kind `no_progress`, and `failed(t, why, events)` names the events there."""
    try:
        message = rate_guard.step(solver, guard)
    except (ExpressionError, ArithmeticError, ValueError) as problem:
        raise SimulationError(
            f'Rate evaluation failed at {solver.t:g} h: {problem}', kind='evaluation'
        ) from None
    if solver.status == 'failed':
        raise SimulationError(stopped(solver.t, f'the solver failed ({message})'), kind='integration_failed')
    start, end = solver.t_old, solver.t
    if stalled(counter, start, end, crossing):
        raise SimulationError(failed(end, stall_reason(crossing, counter.brief_from)), kind='chattering')
    solution = solver.dense_output()
    if capture is not None:
        capture.finish(solution)
    y = solution(end)
    events = [event for watch in watches for event in watch(solution, start, end, y)]
    if not events and accepted is not None:
        accepted(end, solver.y)
    ended = bool(events) or (solver.status == 'finished' and end in turns)
    if events:
        end = min(at for at, _, _ in events)
        y = solution(end)
    if ended and end <= first:
        at_start = [event for event in events if event[0] <= end]
        raise SimulationError(failed(end, 'Integration made no progress', at_start), kind='no_progress')
    return Step(start, end, solution, np.array(y, dtype=float), ended), events
