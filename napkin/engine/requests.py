"""The sign of a request: the one rule by which every method of the timeline reads what a flow asks
(docs/audit/README.md, 3.1 and 7.3, repair 3).

A flow asks a rate of zero or more. A method tests what its flows ask at each state that it accepts:
the start of a segment, a moment, and the end of each step of its solver. There, a request below zero
by more than its comparison band stops the run by name (`bad_setting`), and a request in that band
counts as zero. The band is that of the comparison `request >= 0` in the program (change 29: a failure
needs a material breach): the band of the node of the request against zero. A held branch
(`integrate.branch_expression`) can continue below zero past its switch, where the request that the
program writes is zero or more: that request decides (`authored`).

A trial state of a solver (a stage, a probe of its Jacobian) never stops a run. There, a request below
zero counts as zero, except on Component, which integrates the formula of a request as it is: its
solver needs a smooth field. Component tests the states that its solver accepted when the segment
ends (`Field.accepted`). Local sharing has a zero floor on service (`network.Asked` holds no request
below zero), so a request below zero counts as zero there too.

The leg of a route (its signed request gives its direction) and a free pipe (a direct flow from a
source to a sink) keep a request below zero: they are `exempt`.
"""

from __future__ import annotations

import numpy as np

from ..core import expr as nodes
from ..core.comparisons import against
from ..core.errors import ExpressionError
from .failures import SimulationError

ZERO = nodes.const(0.0)
# What the read of a request that the program writes can raise at a state: that request is then no
# evidence that the held branch is right.
UNREAD = (ExpressionError, ArithmeticError, LookupError, TypeError, ValueError)


def within_band(comparisons, of, read):
    """`within(k, value)`: whether `value`, a value of the node `of[k]`, is in the comparison band of
    zero, or above it. `read` reads a node at the state, for a band that reads the state."""

    def within(k, value):
        return value >= 0 or against('ge', *comparisons.gap_band(of[k], ZERO, value, 0.0, read))

    return within


def requests(values, at, names, *, accepted, within=None, exempt=None, authored=None):
    """The requests `values` (one for each name of `names`) at time `at`, by the rule of their sign (see
    the module): a new array in which each request below zero counts as zero, except those of `exempt`
    (a boolean array, or None). At a state that the method accepts (`accepted`), a request below zero
    stops the run unless `within(k, value)` holds for it, or for `authored(k)`, the value of the
    request that the program writes, where a held branch gives the request."""
    found = np.array(values, dtype=float)
    below = found < 0
    if exempt is not None:
        below &= ~exempt
    for k in np.flatnonzero(below).tolist():
        if accepted and not within(k, found[k]) and not _authored(k, within, authored):
            raise SimulationError(
                f'Negative flow rates: {names[k]} asks {float(found[k])!r} at {float(at)!r} h',
                kind='bad_setting',
            )
        found[k] = 0.0
    return found


def _authored(k, within, authored):
    """Whether the request that the program writes for entry k is in the band of zero or above it."""
    if authored is None:
        return False
    try:
        value = float(authored(k))
    except UNREAD:
        return False
    return value == value and within(k, value)
