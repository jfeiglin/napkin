"""How a weighted sum of the stores of a segment moves over a piece of it, read from the form of the
segment's solution (`Motion`): the sum and its rate at the start of the piece, the most that its rate
can differ from that rate over the piece, and the most that the sum can move over the piece. A
reader of a condition on moving values bounds with it how far the value can move over a piece, and
whether it can turn there (`timeline/triggers.py`).

Each bound is derived from the form itself, not from samples of it:

- **A step of Radau** (`scipy.integrate.Radau`). Its dense output is the collocation polynomial,
  `y(t) = y_old + Q [x, x^2, x^3]` with `x = (t - t_old) / h`: a cubic in the time over the step,
  and the solution that the run reads there. Over a piece `[s, e]` of the step a weighted sum of
  the stores is the cubic `c0 + c1 u + c2 u^2 + c3 u^3` in `u = (t - s) / (e - s)`, exactly. As `u`
  lies in [0, 1], its rate at `s` is `c1 / (e - s)`, its rate over the piece differs from that by at
  most `(2 |c2| + 3 |c3|) / (e - s)`, and it moves by at most `|c1| + |c2| + |c3|`.
- **A step of no length** holds its stores.

Each bound holds for the form in exact arithmetic. `size`, the sum of the absolute values of the
weighted terms at `s`, sets the scale of the roundoff that a reader adds, and `grows` is the most by
which that sum can grow over the piece: each term moves by at most what its own form moves (the
cubic of its row, or its line).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True, slots=True)
class Motion:
    """How a weighted sum moves over a piece (see the module): its value and its rate at the start of
    the piece, the most that its rate differs from that rate over the piece (`spread`), the most
    that it moves over the piece (`change`), the sum of the absolute values of its weighted terms at
    the start (`size`), and the most by which `size` can grow over the piece (`grows`)."""

    value: float = 0.0
    rate: float = 0.0
    spread: float = 0.0
    change: float = 0.0
    size: float = 0.0
    grows: float = 0.0

    def __add__(self, other):
        return Motion(
            self.value + other.value,
            self.rate + other.rate,
            self.spread + other.spread,
            self.change + other.change,
            self.size + other.size,
            self.grows + other.grows,
        )


def line(value, rate, length):
    """The motion of a weighted store on a line, `value` at the start of a piece of `length`."""
    return Motion(value, rate, 0.0, abs(rate) * length, abs(value), grows=abs(rate) * length)


def held(values, weights):
    """The motion of weighted stores that hold their `values` through the piece."""
    return Motion(float(weights @ values), size=float(np.abs(weights) @ np.abs(values)))


# Each function below gives the motion of the weighted stores `rows` of one form as a function of a
# piece, (start, end) -> `Motion`. What no piece changes (the rows of the form, their weighted sums) is
# made one time, when the function is made; a piece runs its arithmetic only.


def is_step(output):
    """Whether a dense output is that of a step of Radau, with the polynomial of the step (`Q`:
    `scipy_adapter`), and not that of a step of no length, which holds one state
    (`scipy.integrate.ConstantDenseOutput`). This is the one place that asks an output whether it is
    that of a step; `scipy_adapter.fast_reads` asks for the exact class of the output of a step, to
    which it gives its fast reads."""
    return hasattr(output, 'Q')


def of_step(output, rows, weights):
    """The motion of the weighted stores `rows` of the dense output of one Radau step over a piece
    of the step (see the module)."""
    if not is_step(output):
        # A step of no length.
        still = held(np.asarray(output.value, dtype=float)[rows], weights)
        return lambda start, end: still
    t_old, h = output.t_old, output.h
    q, y_old = output.Q[rows], output.y_old[rows]
    p1, p2, p3 = (weights @ q).tolist()
    sizes = np.abs(weights)
    # Each row moves by at most sum_k |q_k| |x^k - x_s^k|, and |x^k - x_s^k| <= k m^(k-1) |x - x_s|
    # where m is the larger of |x| at the ends of the piece.
    terms = sizes @ np.abs(q)

    def piece(start, end):
        x = (start - t_old) / h
        span = (end - start) / h  # the piece in units of the step
        values = y_old + q @ np.array([x, x * x, x * x * x])
        c1 = span * (p1 + 2 * p2 * x + 3 * p3 * x * x)
        c2 = span * span * (p2 + 3 * p3 * x)
        c3 = span**3 * p3
        length = end - start
        m = max(abs(x), abs(x + span))
        return Motion(
            float(weights @ values),
            c1 / length,
            (2 * abs(c2) + 3 * abs(c3)) / length,
            abs(c1) + abs(c2) + abs(c3),
            float(sizes @ np.abs(values)),
            grows=float(terms @ np.array([span, 2 * m * span, 3 * m * m * span])),
        )

    return piece
