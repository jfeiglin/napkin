"""The checks of a state against its bounds, and the bounds that a state rests on."""

from __future__ import annotations

import numpy as np

from ..errors import SimulationError


def state_limits(system):
    """The lowest and the highest value of each quantity that a state check admits: its bounds with
    their slack. They are fixed for a run."""
    s = system
    if 'limits' not in s.analysis:
        s.analysis['limits'] = (s.lower - s.ledger_slack, s.upper + s.atol)
    return s.analysis['limits']


def check_bounds(system, state, *, at=None, targets=None, solution=None):
    """Check the recorded trajectory without changing it. A located target may
    bracket a face between adjacent representable times even beyond its level tolerance."""
    s = system
    if np.any(~np.isfinite(state)):
        raise SimulationError('Nonfinite continuous state')
    low, high = state_limits(s)
    outside = (state < low) | (state > high)
    for i, target in (targets or {}).items():
        slack = s.ledger_slack[i] if target == s.lower[i] else s.atol[i]
        if abs(float(target - state[i])) <= slack:
            continue
        if solution is not None:
            before, after = sorted(float(solution(np.nextafter(at, side))[i]) for side in (-np.inf, np.inf))
            if before <= state[i] <= after and before <= target <= after:
                outside[i] = False
                continue
        raise SimulationError(f'Material state-bound violation for {s.state_ids[i]}')
    if outside.any():
        violations = [s.state_ids[i] for i in np.flatnonzero(outside)]
        if at is not None:
            raise SimulationError(f'Material state-bound violation for {", ".join(violations)}')
        raise SimulationError(f'State bounds violated: {violations}')


def refresh_bounds(system, run, field):
    """The bounds the state rests on after a moment; an inward rate releases its bound at once."""
    s = system
    run.active_bounds.clear()
    low, high = s.faces.flags(run.y)
    run.active_bounds.update((i, 'min') for i in np.flatnonzero(low).tolist())
    run.active_bounds.update((i, 'max') for i in np.flatnonzero(high).tolist())
    if run.active_bounds:
        derivative = field.rates(run.time, run.y, allocation=True)
        for i, bound in list(run.active_bounds):
            if (bound == 'min' and derivative[i] > 0) or (bound == 'max' and derivative[i] < 0):
                run.active_bounds.remove((i, bound))
