"""The net physical rate needed to release a stock on either bound, and the one rule by which every
method decides which stocks stay on their bounds just after an instant (`settle`)."""

import numpy as np

from ..core.units import rational
from .failures import SimulationError
from .numerics import RELEASE_EXACT_FACTOR, RELEASE_FACTOR, SUM_ROUNDOFF


def refined(incoming, outgoing, uncertainty=0):
    """Compare the individual accepted rates before cancellation. If numerical
    uncertainty still spans the strict boundary, retain the face and identify the tie."""
    inward = sum(map(rational, incoming))
    outward = sum(map(rational, outgoing))
    net, gross = inward - outward, inward + outward
    excess = abs(net) - gross * RELEASE_EXACT_FACTOR
    unresolved = bool(uncertainty and abs(excess) <= rational(uncertainty))
    return (float(net) if excess > 0 and not unresolved else 0.0), unresolved


def release(away, traffic, precision=0.0):
    """The one test of a release: whether the net rate `away` from a bound (positive away from it)
    releases its stock, that is, whether it is above RELEASE_FACTOR of the gross `traffic` at the stock.
    1 where it is above, -1 where it is not, and 0 where the test cannot tell: the rate is in the
    roundoff of a sum of the rates (SUM_ROUNDOFF of the traffic) of the edge, or, with `precision`,
    not below the edge by that roundoff and in `precision` of the traffic of zero (the precision of the
    rates of a solver). Then the individual rates decide (`refined`), or rates found again. Also for
    arrays."""
    gap = away - RELEASE_FACTOR * traffic
    near = (
        (traffic != 0)
        & (gap >= -SUM_ROUNDOFF * traffic)
        & ((abs(gap) <= SUM_ROUNDOFF * traffic) | (abs(away) <= precision * traffic))
    )
    return ((gap > 0) * 2 - 1) * (1 - near)


def rate(net, traffic, terms):
    """The net after applying the traffic-relative comparison to one touched store."""
    found = release(abs(net), traffic)
    if not found:
        return refined(*terms())[0]
    return net if found > 0 else 0.0


def rates(net, traffic, held, terms):
    """Vectorized ordinary decision; revisit individual physical legs only at the edge."""
    found = release(np.abs(net), traffic)
    result = np.where(held & (found < 0), 0.0, net)
    for i in np.flatnonzero(held & (found == 0)).tolist():
        result[i] = refined(*terms(i))[0]
    return result


def settle(low, high, nets, name, who='local sharing has no rates that hold', moves='its sharing'):
    """The flags of the stores that stay on their bounds just after an instant: the one rule of
    every method (docs/design/decisions.md, change 10). A store rests on a bound while its rates keep
    it there. Where its rates with it held move it off, it is free just after: its flag is cleared,
    and the rates are found again. Where its rates with it free move it back past the bound that it
    left, no rates hold just after the instant (held, they move it off; free, back past it), and the
    run stops, naming the store.

    `low` and `high` flag the stores held on their lower and upper bounds: the stores on them by the
    one test of a stock on its bound (`numerics.on_bound`, `StockFaces.flags`). `nets(low, high, watched)`
    gives the net rate into each store (what flows in less what flows out) with those flags, after
    the departure comparison (`rates`, or `refined` with the measured uncertainty of the rates) for
    each store of `watched`: a net within it is zero. The values of other stores are not read.
    `name(i)` names a store. Each bound is left on its own: a store on both of its bounds (lower and
    upper equal) that a net rate moves up leaves its lower bound and stays on its upper. Gives the
    flags that hold."""
    low, high = np.array(low, dtype=bool), np.array(high, dtype=bool)
    net = nets(low, high, low | high)
    for _ in range(2 * low.size + 1):
        from_low, from_high = low & (net > 0), high & (net < 0)
        if not (from_low | from_high).any():
            break
        low, high = low & ~from_low, high & ~from_high
        free = (from_low | from_high) & ~(low | high)
        net = nets(low, high, low | high | free)
        back = (free & from_low & (net < 0)) | (free & from_high & (net > 0))
        if back.any():
            i = int(np.flatnonzero(back)[0])
            raise SimulationError(no_rates(name(i), bool(from_low[i]), who, moves), kind='chattering')
    return low, high


def no_rates(store, lower, who='local sharing has no rates that hold', moves='its sharing'):
    """The failure of a store that no rates hold just after an instant (`settle`)."""
    return (
        f'{store}: {who} just after the moment: held at its {"lower" if lower else "upper"} '
        f'bound, {moves} moves it off, and free, back past it; the rates switch back and forth at its bound'
    )


def record_tie(recorder, t, store, net, traffic, error):
    """Publish an unresolved decision once at its accepted stock and moment."""
    for entry in reversed(recorder.trace):
        if entry.t != t:
            break
        if entry.part == store and entry.detail('departure') is not None:
            return
    band = RELEASE_FACTOR * traffic
    recorder.entry(
        t,
        'settle',
        store,
        near=((store, 'stock departure', abs(float(net)) - float(band), float(error)),),
        departure=(float(net), float(traffic), float(band), float(error)),
    )
