"""The sign of a request: the one rule by which every method of the timeline reads what a flow asks
(docs/audit/README.md, 3.1 and 7.3, repair 3; docs/design/decisions.md, change 48).

A flow asks a rate of zero or more. A request below zero by more than its comparison band stops the run
by name (`bad_setting`) at the first time at which it is so, to within the crossing tolerance, as a
formula with no value stops it with the kind `evaluation` (change 48). That time is a property of the
program, the same on every method. A request in that band counts as zero. The band is that of the
comparison `request >= 0` in the program (change 29: a failure needs a material breach): the band of
the node of the request against zero (`within_band`).

A method tests what its flows ask at each state that it accepts: the start of a segment, a moment, and
the end of each step of its solver (`requests`). Where a step of its solver had a request below zero
at a trial state, a watch of the step finds the first time on it at which a request breaches, with the
branches that the segment holds (`breach`, `loop.first_breach`): the step
ends there, and the test at the start of the next segment stops the run there. A held branch
(`integrate.branch_expression`) can continue below zero past its switch, where the request that the
program writes is zero or more: at a state that the method accepts, that request decides (`authored`).

A trial state of a solver (a stage, a probe of its Jacobian) never stops a run. There, a request below
zero counts as zero, on Component too: `ComponentWay` reads its requests as Sparse does. Local sharing
has a zero floor on service (`network.Asked` holds no request below zero), so a request below zero
counts as zero there too.

Only a route has a signed request. Its sign selects the leg that carries the flow. All directed
requests, including a direct SOURCE to SINK flow, use the same band.

A capacity follows the same rule (change 50), and so does the request of an endpoint (`inflow.request`,
`outflow.request`), which is a request (change 48): one below zero inside the band of the comparison
`capacity >= 0` or `request >= 0` counts as zero (`zero_or_more`), and one below zero by more than that
band stops the run by name (`bad_setting`), where its reader tests it. A method reads these settings at
each state that it evaluates, trial states too, so a step that crosses that time ends there
(`loop.accept_step`), and the run stops at the first time at which the setting is so, within the
crossing tolerance. This holds for the capacity of a flow ([0, capacity]), of a route
([-capacity, capacity]), of a leg and of an endpoint, and for the request of an endpoint.
"""

from __future__ import annotations

import math

import numpy as np

from ..core import expr as nodes
from ..core.comparisons import against
from ..core.errors import digits
from .failures import UNREAD, SimulationError

ZERO = nodes.const(0.0)


def within_band(comparisons, names):
    """Compare each raw setting to zero in its own band. Applying the capacity first could
    give a request the wider band of the minimum."""

    def within(k, value):
        return value >= 0 or against('ge', *comparisons.gap_band(nodes.ref(names[k]), ZERO, value, 0.0))

    return within


def negative(values, exempt):
    """The mask of negative requests, excluding the two legs of each signed route."""
    below = values < 0
    if exempt is not None:
        below &= ~exempt
    return below


def requests(values, at, names, *, trial=None, within=None, exempt=None, authored=None):
    """The requests `values` (one for each name of `names`) at time `at`, by the rule of their sign (see
    the module). A trial records a negative directed request for the step watch and counts it
    as zero. At an accepted state a negative directed request
    stops the run unless `within(k, value)` holds for it, or for `authored(k)`, the value of the
    request that the program writes, where a held branch gives the request."""
    found = np.array(values, dtype=float)
    finite = np.isfinite(found)
    if not finite.all():
        k = int(np.flatnonzero(~finite)[0])
        raise SimulationError(
            f'{names[k]}: a request that is {digits(found[k])} at {digits(at)} h', kind='bad_setting'
        )
    below = negative(found, exempt)
    if trial is not None:
        if below.any():
            trial.below = True
        k = None
    else:
        k = _breach(found, below, within, authored)
    if k is not None:
        raise SimulationError(
            f'Negative flow rates: {names[k]} asks {float(found[k])!r} at {float(at)!r} h', kind='bad_setting'
        )
    found[below] = 0.0
    return found


def breach(values, *, within, exempt=None):
    """The first held request that breaches on a trial step, or None."""
    return _breach(values, negative(np.asarray(values), exempt), within, None)


def _breach(values, below, within, authored):
    return next(
        (
            k
            for k in np.flatnonzero(below).tolist()
            if not within(k, values[k]) and not _authored(k, within, authored)
        ),
        None,
    )


def _authored(k, within, authored):
    """Whether the request that the program writes for entry k is in the band of zero or above it."""
    if authored is None:
        return False
    try:
        value = float(authored(k))
    except UNREAD:
        return False
    return value == value and within(k, value)


def zero_or_more(values, at, names, *, within, upper=math.inf, authored=None):
    """Check capacities and endpoint requests at each read. An unlimited capacity can be
    infinite. Endpoint requests have a finite upper bound."""
    found = np.asarray(values, dtype=float)
    below = found < 0
    if below.any():
        found = found.copy()
        for k in np.flatnonzero(below).tolist():
            if math.isfinite(found[k]) and (within(k, float(found[k])) or _authored(k, within, authored)):
                found[k] = 0.0
                below[k] = False
    bad = below | ~(found <= upper)
    if bad.any():
        k = int(np.flatnonzero(bad)[0])
        raise SimulationError(f'{names[k]} is {digits(found[k])} at {digits(at)} h', kind='bad_setting')
    return found
