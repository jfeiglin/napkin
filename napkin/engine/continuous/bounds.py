"""The checks of a state against its bounds, and the bounds that a state rests on."""

from __future__ import annotations

import numpy as np

from .. import departure
from ..failures import SimulationError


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
        raise SimulationError('Nonfinite continuous state', kind='not_finite')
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
        raise SimulationError(f'Material state-bound violation for {s.state_ids[i]}', kind='past_bound')
    if outside.any():
        violations = [s.state_ids[i] for i in np.flatnonzero(outside)]
        if at is not None:
            raise SimulationError(
                f'Material state-bound violation for {", ".join(violations)}', kind='past_bound'
            )
        raise SimulationError(f'State bounds violated: {violations}', kind='past_bound')


def refresh_bounds(system, run, field):
    """The bounds the state rests on after a moment, by the rule of every method (`departure.settle`):
    a rate that moves a state off its bound releases it, and where the rates with it free move it
    back past that bound, no rates hold just after the moment and the run stops by name."""
    s = system
    run.active_bounds.clear()
    low, high = s.faces.flags(run.y)
    if not (low | high).any():
        return

    def nets(lower, upper, watched):
        run.active_bounds.clear()
        run.active_bounds.update((i, 'min') for i in np.flatnonzero(lower).tolist())
        run.active_bounds.update((i, 'max') for i in np.flatnonzero(upper).tolist())
        return field.rates(run.time, run.y, allocation=True, watched=watched)

    departure.settle(low, high, nets, lambda i: s.state_ids[i])
