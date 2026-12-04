"""The searches for a crossing: where a value that moves inside a step reaches a level, a band or another
value. Every root search and every halving of the engine is here (tests/architecture/test_locate.py).

- `crossing_time`: a contact on an incoming trajectory, by Brent's method, then halving to the band of
  its operands where they ask for it;
- `first_outside`: the first representable time outside a band, by halving;
- `bound_crossings`: the first outward arrivals of the coordinates of a Radau step at their faces, on
  the exact cubic of its dense output, with the band of each face;
- `halved`: the first time at which a test changes its answer, to within the crossing tolerance;
- `bisected`: the first time at which a difference leaves the side of an edge of its band;
- `inverse_level`: the representable level nearest the root of a residual of one store;
- `root`: the root of a function that rises through zero.
"""

from __future__ import annotations

import math
from fractions import Fraction

import numpy as np
from scipy.optimize import brentq

from .numerics import ROOT_TOLERANCE


def crossing_time(gap, start, end, *, side=None, accepted=None, exact=None, speed=None, within=None):
    """Locate a contact on an incoming trajectory. A switch armed on `side` must leave that
    open side in (start, end]. The caller can also supply a bracket already certified by the
    step, or an analytically known time. At either endpoint the accepted samples take precedence
    over dense interpolation, which can round a bracket away there."""
    first = accepted[0] if accepted is not None else gap(start)
    if side is not None and first * side <= 0:
        return None
    if exact is not None and (start < exact <= end or (side is None and exact == start)):
        return exact
    last = accepted[1] if accepted is not None else gap(end)
    if side is not None and last * side > 0:
        return None
    if first == 0:
        return start
    if last == 0:
        return end

    def difference(at):
        if at == start:
            return first
        if at == end:
            return last
        value = gap(at)
        if speed is not None and value * first < 0:
            # On a monotone piece a candidate on the outgoing side is already the physical
            # crossing to the locator's time precision if the incoming side is that close.
            width = ROOT_TOLERANCE * (1 + abs(at))
            if abs(value) <= speed * width and (at - width <= start or gap(at - width) * first >= 0):
                return 0.0
        return value

    at = brentq(difference, start, end, xtol=ROOT_TOLERANCE, rtol=ROOT_TOLERANCE)
    if at == start and math.nextafter(start, end) >= end:
        return end
    if at == start:
        # The absolute timestamp can round a positive interval to zero. Locate the short interval
        # relative to its start; it occupies at least the following representable time.
        length = brentq(
            lambda h: difference(start + h),
            0,
            end - start,
            xtol=math.ulp(start) if start else np.finfo(float).tiny,
            rtol=ROOT_TOLERANCE,
        )
        at = max(math.nextafter(start, end), start + length)
    if within is not None and not within(at, gap(at)):
        # A narrow operand band can require a much tighter root than the time tolerance.
        # Refine on the same dense trajectory down to adjacent representable instants.
        low, high = start, end
        while low < high:
            mid = low + 0.5 * (high - low)
            if mid in (low, high):
                return min((low, high), key=lambda t: abs(gap(t)))
            residual = gap(mid)
            if within(mid, residual):
                return mid
            if (residual > 0) == (first > 0):
                low = mid
            else:
                high = mid
    return at


def first_outside(outside, start, end):
    """The first representable time outside the band in a bracket with an inside start."""
    while (mid := start + 0.5 * (end - start)) not in (start, end):
        if outside(mid):
            end = mid
        else:
            start = mid
    return end


def halved(changed, left, right, crossing):
    """The first time in (left, right] at which `changed(t)` holds, where it does not hold at `left`
    and holds at `right`, to within the crossing tolerance: halving, which keeps the change between its
    ends."""
    while right - left > crossing:
        middle = 0.5 * (left + right)
        if changed(middle):
            right = middle
        else:
            left = middle
    return right


def bisected(side, before, low, high, crossing):
    """The first time in (low, high] at which a difference that moves one way leaves the side
    `before` of an edge (`side(t)`: its side at time t), to within the crossing tolerance: bisection,
    which keeps the change between its ends (the side at `low` is `before`, at `high` the other)."""
    while high - low > crossing:
        middle = 0.5 * (low + high)
        if middle in (low, high):
            break
        if side(middle) == before:
            low = middle
        else:
            high = middle
    return high


def inverse_level(center, bounds, residual):
    """The representable level nearest a located, locally invertible, single-store root."""
    first = residual(center)
    if first == 0:
        return center
    distance = math.ulp(center)
    low = high = center
    for _ in range(54):  # from one ulp through the scale of the contact
        low, high = max(bounds[0], center - distance), min(bounds[1], center + distance)
        a, b = residual(low), residual(high)
        if a == 0:
            return low
        if b == 0:
            return high
        if (a > 0) != (b > 0):
            while True:
                mid = low + 0.5 * (high - low)
                if mid in (low, high):
                    return low if abs(a) <= abs(b) else high
                gap = residual(mid)
                if gap == 0:
                    return mid
                if (a > 0) == (gap > 0):
                    low, a = mid, gap
                else:
                    high, b = mid, gap
        distance *= 2
    return center  # a tangent; the caller still verifies its residual at the located level


def root(rising, low, high):
    """The root of a function that rises through zero between `low` and `high`."""
    return brentq(rising, low, high, xtol=1e-14)


def _turns(c, b, a):
    """The extrema of c*x + b*x² + a*x³, each with whether it is a minimum."""
    scale = max(abs(a), abs(b), abs(c))
    if not scale:
        return ()
    # Normalize before forming squares. The q form of the quadratic retains
    # the finite root when the cubic term approaches zero.
    aa, bb, cc = 3 * (a / scale), b / scale, c / scale
    if aa == 0:
        return ((-cc / (2 * bb), b > 0),) if bb else ()
    discriminant = bb * bb - aa * cc
    if abs(discriminant) <= 8 * math.ulp(1.0) * (bb * bb + abs(aa * cc)):
        # A double root of the derivative is a stationary inflection, not a turn.
        exact = Fraction(b) ** 2 - 3 * Fraction(a) * Fraction(c)
        if exact <= 0:
            return ()
        discriminant = float(exact / Fraction(scale) ** 2)
    if discriminant <= 0:
        return ()
    q = -bb - math.copysign(math.sqrt(discriminant), bb)
    left, right = sorted((q / aa, cc / q))
    return ((left, a < 0), (right, a > 0))


def _turn_sign(d, c, b, a, minimum):
    """Sign of the cubic at the mathematical extremum, even for a double contact.

    Substitution of a derivative root in the cubic gives (B ± 2*D**1.5)/(27*a²),
    with B and D below. Comparing squares exactly distinguishes a touch from a
    miss narrower than the error of evaluating the polynomial at a rounded time.
    """
    d, c, b, a = map(Fraction, (d, c, b, a))
    if a == 0:
        value = d - c * c / (4 * b)
    else:
        det = b * b - 3 * a * c
        base = 27 * a * a * d - 9 * a * b * c + 2 * b**3
        if minimum:
            value = base * base - 4 * det**3 if base >= 0 else -1
        else:
            value = 4 * det**3 - base * base if base <= 0 else 1
    return (value > 0) - (value < 0)


def _first_arrival(initial, level, sign, c, b, a, start, end, last, band=0.0):
    """First arrival from the negative side of one signed coordinate cubic. A piece that starts in the
    band of its level, at the level or past it, has its first event by the rule of the band
    (`_band_event`)."""

    d = (initial - level) * sign
    exact_d = None

    def gap(x, minimum=None):
        nonlocal exact_d
        value = ((a * x + b) * x + c) * x + d
        size = ((abs(a) * x + abs(b)) * x + abs(c)) * x + abs(d)
        if abs(value) > 8 * math.ulp(1.0) * size:
            return value
        if exact_d is None:
            # Subtracting a small nonzero bound from a much larger initial
            # value can lose the bound. Retain both original operands here.
            exact_d = (Fraction(initial) - Fraction(level)) * int(sign)
        if minimum is not None:
            side = _turn_sign(exact_d, c, b, a, minimum)
            return math.copysign(max(abs(value), math.ulp(0.0)), side) if side else 0.0
        at = Fraction(x)
        exact = ((Fraction(a) * at + Fraction(b)) * at + Fraction(c)) * at + exact_d
        rounded = float(exact)
        return rounded if rounded or not exact else math.copysign(math.ulp(0.0), 1 if exact > 0 else -1)

    before = start
    first = d if start == 0 else gap(start)
    if 0 <= first < band:
        return _band_event(initial, level, sign, c, b, a, start, end, last, band)
    stops = [(x, minimum) for x, minimum in _turns(c, b, a) if start < x < end]
    stops.append((end, None))
    for after, minimum in stops:
        final = last if after == end and last is not None else gap(after, minimum)
        if before == start and first == 0 and final > 0:
            return before
        if first < 0 <= final:
            if final == 0:
                return after

            # The stored step endpoints can differ from the collocation curve by
            # roundoff; preserve their signs at the ends of the monotone bracket.
            def bracket(x):
                if x == before:
                    return first
                if x == after:
                    return final
                return gap(x)

            return brentq(bracket, before, after, xtol=math.ulp(0.0), maxiter=1100)
        before, first = after, final
    return None


def _band_event(initial, level, sign, c, b, a, start, end, last, band):
    """The first event of a signed coordinate cubic whose piece starts in the band of its level, at the
    level or past it (`numerics.on_bound`): none at the start. The event is the first exit from the band
    past the level, or, after an exit from the band on the inside, the first arrival at the level. So a
    cubic fitted at a contact can turn outward by less than the band before it leaves inward, and a
    cubic that stays in the band has no event."""
    past = _first_arrival(
        initial, level + sign * band, sign, c, b, a, start, end, None if last is None else last - band
    )
    if past is not None:
        past = max(past, math.nextafter(start, math.inf))
    inside = _first_arrival(
        initial, level - sign * band, -sign, -c, -b, -a, start, end, None if last is None else -(last + band)
    )
    if inside is None or (past is not None and past <= inside):
        return past
    found = _first_arrival(initial, level, sign, c, b, a, inside, end, last)
    return past if found is None else found


def bound_crossings(output, start, end, rows, levels, directions, bands=None, *, accepted_end=None):
    """First outward arrivals at the supplied stock faces in a Radau step or subinterval.

    Return (physical time, position in rows), in chronological order. A repeated
    row can name both faces. Each candidate cubic is split at its extrema: its
    endpoints alone can miss a complete excursion. An exact tangency approached
    from the interior counts. A stationary face or an inward departure does not.
    `bands` gives the band of each face (`numerics.bound_band`; none where it is
    not given): a row that starts in its band, at its face or past it, follows
    the rule of the band (`_band_event`). When supplied, accepted_end is the
    accepted full state at end.
    """
    if end <= start or not len(rows) or not hasattr(output, 'Q'):
        return []
    rows, levels, directions = np.asarray(rows), np.asarray(levels), np.asarray(directions)
    bands = np.zeros(len(rows)) if bands is None else np.asarray(bands, dtype=float)
    coefficients = output.Q[rows]
    offsets = output.y_old[rows] - levels
    # On x in [0,1], the distance from y_old is at most the sum of the absolute
    # coefficients. Round the enclosure outward, then inspect just the nearby
    # moving rows (including ones whose accepted endpoint certifies a contact).
    # A row in its band can leave it past its face: its band widens the enclosure.
    reach = np.abs(coefficients).sum(axis=1)
    nearby = (reach > 0) & (
        np.abs(offsets) <= np.nextafter((reach + bands) * (1 + 4 * math.ulp(1.0)), np.inf)
    )
    final = None
    if accepted_end is not None:
        final = (np.asarray(accepted_end)[rows] - levels) * directions
        incoming = offsets * directions
        nearby |= (incoming < 0) & (final >= 0)
    lo, hi = (start - output.t_old) / output.h, (end - output.t_old) / output.h
    found = []
    for k in np.flatnonzero(nearby & np.isfinite(levels)).tolist():
        c, b, a = coefficients[k].tolist()
        sign = float(directions[k])
        at = _first_arrival(
            float(output.y_old[rows[k]]),
            float(levels[k]),
            sign,
            c * sign,
            b * sign,
            a * sign,
            lo,
            hi,
            float(final[k]) if final is not None else None,
            float(bands[k]),
        )
        if at is not None:
            if at == lo:
                time = start
            elif at == hi:
                time = end
            else:
                # A positive elapsed time can round back to the absolute start
                # of a late step. Retain forward progress in physical time.
                time = max(math.nextafter(start, end), min(end, output.t_old + at * output.h))
            found.append((float(time), k))
    return sorted(found)
