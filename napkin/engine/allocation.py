"""The faces of the stocks of a way: when a stock counts as empty or full for the allocation of its
flows (`StockFaces`: its accepted level against each finite bound, at the stock's own scale), the next
distinct bound that a held line reaches (`StockFaces.contact`), and the bounds that the steps of a
moving method watch, each with its band (`StockFaces.armed`, `ArmedFaces`). Each way of the timeline
engine that has stores holds one (`sparse.py`, with `component.py`, `declared.py`, `family.py`,
`lines.py`). The local sharing of the flows at the bounds is `timeline/network.py`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from ..core.errors import digits
from .failures import SimulationError
from .locate import Line, bound_crossings, first_change
from .numerics import bound_band, on_bound


@dataclass(frozen=True)
class ArmedFaces:
    """Stock rows and directed levels watched throughout one numerical segment, each with its band
    (`locate.bound_crossings`): the band of the stock at its bound, and none for a release."""

    rows: np.ndarray
    levels: np.ndarray
    directions: np.ndarray
    bands: np.ndarray
    kinds: tuple[str, ...]

    def crossings(self, output, start, end, accepted_end=None):
        for at, i in bound_crossings(
            output, start, end, self.rows, self.levels, self.directions, self.bands, accepted_end=accepted_end
        ):
            yield at, int(self.rows[i]), self.kinds[i]

    def on_lines(self, since, values, rates, start, end):
        """The same changes for stocks that move on lines through the step (`values` at `since`, moving
        at `rates`), each in closed form (`locate.Line`): a held rate reaches its face at its line's
        start plus the distance over its rate, as the record of the line gives it."""
        found = []
        for i, row in enumerate(self.rows.tolist()):
            rate = float(rates[row])
            if not rate or not math.isfinite(self.levels[i]):
                continue
            line = Line(since, float(values[row]), rate, origin=float(self.levels[i]))
            direction = int(self.directions[i])
            at = first_change(None, start, end, band=float(self.bands[i]), exact=line, held=-direction)
            if at is not None:
                found.append((at, i))
        for at, i in sorted(found):
            yield at, int(self.rows[i]), self.kinds[i]


class StockFaces:
    """Which finite bounds participate in allocation at the stock's own comparison scale.

    Held batches inspect individual touched rows. Moving methods classify their accepted
    state vectors together. Neither operation places a stock or changes its accepted balance.
    """

    @classmethod
    def of(cls, run, stores, lower, upper):
        return cls(lower, upper, [run.own_scale(name) for name in stores], run.plan.units.comparisons.factor)

    def __init__(self, lower, upper, scales, factor):
        self.lower, self.upper, self.factor = lower, upper, factor
        self.low_floor = np.where(np.isfinite(lower), np.maximum(scales, np.abs(lower)), 0.0)
        self.high_floor = np.where(np.isfinite(upper), np.maximum(scales, np.abs(upper)), 0.0)

    def at_lower(self, i, value):
        return bool(on_bound(value, self.lower[i], -1, self.factor, self.low_floor[i]))

    def at_upper(self, i, value):
        return bool(on_bound(value, self.upper[i], 1, self.factor, self.high_floor[i]))

    def trial(self, values):
        """Extend the field to an integrator trial outside its physical domain."""
        return np.clip(values, self.lower, self.upper)

    def contact(self, row, value, slope, at, name):
        """The next physically distinct bound on a held line, by the band rule (`locate.first_change` on a
        `Line`): the arrival at the bound ahead of it, or, from the band of the bound where the line
        starts, the first float past the band. A sub-band outward residual already at its face can reach
        a material breach, never that same root again."""
        if slope == 0.0:
            return math.inf
        lower = slope < 0
        target = self.lower[row] if lower else self.upper[row]
        if not math.isfinite(target):
            return math.inf
        floor = self.low_floor[row] if lower else self.high_floor[row]
        band = float(bound_band(self.factor, floor, value))
        if (target - value) / slope <= 0 and abs(value - target) > band:
            raise SimulationError(
                f'{name}: the accepted transfers move it past its bound at {digits(at)} h', kind='past_bound'
            )
        line = Line(at, value, slope, origin=target)
        found = first_change(None, at, math.inf, band=band, exact=line, held=1 if lower else -1)
        return math.inf if found is None else found

    def bands(self, rows, directions):
        """The band of each stock of `rows` at its lower bound (direction -1) or its upper bound (1):
        the comparison band of the stock there (`numerics.bound_band`)."""
        lower = np.asarray(directions) < 0
        floor = np.where(lower, self.low_floor[rows], self.high_floor[rows])
        return bound_band(self.factor, floor, np.where(lower, self.lower[rows], self.upper[rows]))

    def armed(self, low, high, *, releases=None):
        """Free stocks watch their finite bounds, each with its band (`bands`): a step that starts in
        the band of a bound, at the bound or past it, has no event at its start
        (`locate.bound_crossings`). A held stock (`releases`: the levels at which they are held) watches
        the edge of the band of its bound on the inside, and at least the next float past its level:
        past that edge, the stock is no longer on its bound (`numerics.on_bound`)."""
        free = ~(low | high)
        watches = [
            (free & np.isfinite(self.lower), -1, 'lower bound'),
            (free & np.isfinite(self.upper), 1, 'upper bound'),
        ]
        if releases is not None:
            watches.extend(((low, -1, 'release'), (high, 1, 'release')))
        rows, levels, directions, bands, kinds = [], [], [], [], []
        for mask, side, kind in watches:
            selected = np.flatnonzero(mask)
            band = self.bands(selected, side)
            bound = (self.lower if side < 0 else self.upper)[selected]
            level, direction = bound, side
            if kind == 'release':
                past = np.nextafter(releases[selected], -side * np.inf)
                edge = bound - side * band
                level = np.maximum(edge, past) if side < 0 else np.minimum(edge, past)
                band, direction = np.zeros(selected.size), -side
            rows.append(selected)
            levels.append(level)
            directions.append(np.full(selected.size, direction, dtype=int))
            bands.append(band)
            kinds.extend([kind] * selected.size)
        return ArmedFaces(
            np.concatenate(rows),
            np.concatenate(levels),
            np.concatenate(directions),
            np.concatenate(bands),
            tuple(kinds),
        )

    def flags(self, values, rows=slice(None)):
        """Whether each stock of `rows` is on its lower and on its upper bound (`numerics.on_bound`):
        the flags that `surfaces.held_flags` starts from."""
        low = on_bound(values, self.lower[rows], -1, self.factor, self.low_floor[rows])
        high = on_bound(values, self.upper[rows], 1, self.factor, self.high_floor[rows])
        return low, high
