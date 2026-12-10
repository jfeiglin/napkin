"""Where a comparison of a quantity that moves on a line changes, by the band rule
(docs/language/numerics.md, "The comparison band", "The band rule" and "Where a change is placed")."""

import math
from fractions import Fraction


def changes_between(level, rate, numerics, origin=0, start=0, scale=0):
    """(The earliest, the latest) time at which a comparison of a quantity with `level` changes, where
    the quantity is `start` at the time `origin` and moves toward `level` at `rate` per hour.

    The band of the comparison is `comparison_factor` times the larger of `scale` and the level. The
    difference enters it where the quantity is the band short of the level, `band / rate` before the
    root, and the engine places the change to the crossing tolerance after the entry
    (`Triggers._entry`): from the entry, less 16 units in the last place of the root for the rounding
    of the times, to the entry and the crossing tolerance, and that rounding. Where the band lasts less
    than the crossing tolerance, the change is at the root, and both ends are its float."""
    level, rate, origin, start = (Fraction(x) for x in (level, rate, origin, start))
    root = origin + (level - start) / rate
    lasts = Fraction(numerics.comparison_factor) * max(Fraction(scale), abs(level)) / abs(rate)
    if lasts < numerics.crossing:
        return float(root), float(root)
    rounding = 16 * math.ulp(float(root))
    entry = float(root - lasts)
    return entry - rounding, entry + numerics.crossing + rounding
