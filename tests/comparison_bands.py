"""Comparison inputs in multiples of the configured band, and where a comparison of a quantity that
moves on a line changes by the band rule (docs/language/numerics.md, "The comparison band", "The band
rule" and "Where a change is placed").

The times of the band rule are exact fractions of the documented settings of a run
(`Numerics.comparison_factor` and `Numerics.crossing`), each read as the decimal that writes it
(1e-9 and 1e-8 h): a band of 10 h lasts 1e-8 h, the same as the crossing tolerance. They come from the
rule, not from the engine: a test compares the float times of a record with them."""

import math
import sys
from fractions import Fraction

# A time of a record is the float of an exact time, and each sum of two times rounds it again: a time
# that the run places from a line in exact arithmetic is within this many units in the last place of
# the exact time of the rule.
ROUNDING = 16
# The same, as a part of the time (for `pytest.approx(..., rel=TIME)`).
TIME = ROUNDING * sys.float_info.epsilon


def band_samples(configuration, scale, multiples=(0.5, 2)):
    """By default, return gaps half a band and two bands from zero."""
    numerics = configuration.numerics
    width = max(numerics.rtol, numerics.atol_factor) * scale
    return tuple(multiple * width for multiple in multiples)


def setting(value):
    """A numerical setting as the exact decimal that writes it (its `repr`): `1e-9` is 1/10**9."""
    return Fraction(repr(value))


def band(level, numerics, scale=0):
    """The band of a comparison with `level`: `comparison_factor` times the larger of `scale` (the
    floor of the comparison) and the size of the level."""
    return setting(numerics.comparison_factor) * max(Fraction(scale), abs(Fraction(level)))


def change(level, rate, numerics, origin=0, start=0, scale=0):
    """The exact time at which a comparison of a quantity with `level` changes, where the quantity is
    `start` at the time `origin` and moves toward `level` at `rate` per hour.

    The difference enters the band `band / |rate|` before the root. Where that lasts longer than the
    crossing tolerance, the change is at the entry, and a stock keeps its level there: the band, on the
    side from which it comes. Else, where it lasts no more than the crossing tolerance, the change is
    at the root."""
    level, rate, origin, start = (Fraction(x) for x in (level, rate, origin, start))
    root = origin + (level - start) / rate
    lasts = band(level, numerics, scale) / abs(rate)
    return root if lasts <= setting(numerics.crossing) else root - lasts


def clock(duration, numerics, origin=0):
    """The exact time at which a comparison of the time with `duration` holds: `t >= D` (from 0),
    or `since(x) >= D` and `elapsed(x) >= D`, where x started at `origin`. The time moves at 1 h an
    hour, and a value in h has the floor 1 h: the band is `comparison_factor` times the larger of 1 h
    and D. So the comparison holds from D (1 - `comparison_factor`) after `origin` where that band is
    longer than the crossing tolerance, else from D after it."""
    return change(duration, 1, numerics, origin=origin, scale=1)


def changes_between(level, rate, numerics, origin=0, start=0, scale=0):
    """(The earliest, the latest) time at which a comparison of a quantity with `level` changes, where
    the quantity is `start` at the time `origin` and moves toward `level` at `rate` per hour (`change`).

    The engine places a change at a band entry to the crossing tolerance after the entry
    (`Triggers._entry`): from the entry, less `ROUNDING` units in the last place of the root for the
    rounding of the times, to the entry and the crossing tolerance, and that rounding. Where the band
    lasts no more than the crossing tolerance, the change is at the root, and both ends are its float."""
    at = change(level, rate, numerics, origin, start, scale)
    root = Fraction(origin) + (Fraction(level) - Fraction(start)) / Fraction(rate)
    if at == root:
        return float(root), float(root)
    rounding = ROUNDING * math.ulp(float(root))
    entry = float(at)
    return entry - rounding, entry + numerics.crossing + rounding
