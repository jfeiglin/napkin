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
- **The closed form of a compartment segment** (`kernels.MatrixExponential`). The stores of its
  block follow `y' = A y + c`, so their rates follow `y'' = A y'`: `y'(t) = expm(A τ) y'(s)` with
  `τ = t - s`. In the largest norm `|expm(A τ)| <= exp(m τ)`, where `m`, the logarithmic norm of A,
  is the largest of `A_ii + sum_j!=i |A_ij|` (negative where every store of the block drains more
  than it takes in), and `|expm(A τ) - I| <= exp(|A| τ) - 1`. A weighted sum `S = w . y` of them has
  the rate `S'(t) = v(τ) . y'(s)` with `v(τ) = expm(A^T τ) w`, and `v(τ) - w` is the integral of
  `expm(A^T σ) A^T w`, whose norm is at most `|A^T w| exp(m σ)` (the norm of the transpose is the
  largest column sum). So with `φ(τ)`, the integral of `exp(m σ)` from 0 to τ, the rate of S
  differs from `S'(s)` by at most the smaller of `|w| (exp(|A| τ) - 1) |y'(s)|` and
  `|A^T w| φ(τ) |y'(s)|`, and S moves by at most the smaller of `|w| φ(τ) |y'(s)|` and
  `|S'(s)| τ + |A^T w| |y'(s)|` times the integral of φ. A sum that the block conserves
  (`A^T w = 0`, as for the books of a transfer) keeps its rate; a store that drains to its balance
  moves by at most `|y'(s)| / |m|`, however long the piece. A store outside the block is on a line.
- **A step of no length** holds its stores.

Each bound holds for the form in exact arithmetic. `size`, the sum of the absolute values of the
weighted terms at `s`, sets the scale of the roundoff that a reader adds, and `grows` is the most by
which that sum can grow over the piece: each term moves by at most what its own form moves (the
cubic of its row, its line, or `|y'(s)| φ(τ)` in the largest norm for a store of a block of
compartments). `margin` is the most that a value that the run reads can differ from the form (the
caller's: a component reads a store within its slack of a bound on the bound).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from ..numerics import EXP_FINITE, EXPONENT_SERIES


@dataclass(frozen=True, slots=True)
class Motion:
    """How a weighted sum moves over a piece (see the module): its value and its rate at the start of
    the piece, the most that its rate differs from that rate over the piece (`spread`), the most
    that it moves over the piece (`change`), the sum of the absolute values of its weighted terms at
    the start (`size`), the most that a value read differs from the form (`margin`), and the most by
    which `size` can grow over the piece (`grows`)."""

    value: float = 0.0
    rate: float = 0.0
    spread: float = 0.0
    change: float = 0.0
    size: float = 0.0
    margin: float = 0.0
    grows: float = 0.0

    def __add__(self, other):
        return Motion(
            self.value + other.value,
            self.rate + other.rate,
            self.spread + other.spread,
            self.change + other.change,
            self.size + other.size,
            self.margin + other.margin,
            self.grows + other.grows,
        )


def line(value, rate, length):
    """The motion of a weighted store on a line, `value` at the start of a piece of `length`."""
    return Motion(value, rate, 0.0, abs(rate) * length, abs(value), grows=abs(rate) * length)


def held(values, weights):
    """The motion of weighted stores that hold their `values` through the piece."""
    return Motion(float(weights @ values), size=float(np.abs(weights) @ np.abs(values)))


# Each function below gives the motion of the weighted stores `rows` of one form as a function of a
# piece, (start, end) -> `Motion`. What no piece changes (the rows of the form, their weighted sums,
# the norms of a block) is made one time, when the function is made; a piece runs its arithmetic only.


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


def of_lines(solution, rows, weights):
    """The motion of the weighted stores `rows` of a segment of constant rates (`kernels.Affine`)
    over a piece: their sum is on a line."""
    rate = float(weights @ solution.slope[rows])
    sizes = np.abs(weights)
    terms = float(sizes @ np.abs(solution.slope[rows]))  # how fast the size can grow

    def piece(start, end):
        values = solution(start)[rows]
        length = end - start
        return Motion(
            float(weights @ values),
            rate,
            0.0,
            abs(rate) * length,
            float(sizes @ np.abs(values)),
            grows=terms * length,
        )

    return piece


def of_exponential(solution, rows, weights):
    """The motion of the weighted stores `rows` of a compartment segment's closed form over a piece
    (see the module)."""
    slope = solution.slope[rows]
    outside = np.ones(len(rows), dtype=bool)
    block = len(solution.rows) > 0
    if block:
        columns = solution.columns
        matrix, constant = solution.block[:-1, :-1], solution.block[:-1, -1]
        place = np.minimum(np.searchsorted(columns, rows), len(columns) - 1)
        outside = columns[place] != rows
        w = np.zeros(len(columns))
        np.add.at(w, place[~outside], weights[~outside])
        total, flowing = float(np.abs(w).sum()), float(np.abs(matrix.T @ w).sum())  # |w|, |A^T w|
        absolute = np.abs(matrix)
        norm = float(absolute.sum(axis=1).max())
        log_norm = float((np.diag(matrix) + absolute.sum(axis=1) - np.abs(np.diag(matrix))).max())
    lines = float(weights[outside] @ slope[outside])
    sizes = np.abs(weights)
    # How fast the size can grow on the lines, and the weights of the rows of the block, each of which
    # moves by at most |y'(s)| φ(τ) in the largest norm.
    straight, inside = float(sizes[outside] @ np.abs(slope[outside])), float(sizes[~outside].sum())

    def piece(start, end):
        length = end - start
        state = solution(start)
        values = state[rows]
        rate = spread = change = grows = 0.0
        if block:
            derivative = matrix @ state[columns] + constant
            rate = float(w @ derivative)
            top = float(np.abs(derivative).max())  # |y'(s)| in the largest norm
            phi, psi = _integrals(log_norm, length)
            spread = min(_times(total * top, _expm1(norm * length)), _times(flowing * top, phi))
            change = min(_times(total * top, phi), abs(rate) * length + _times(flowing * top, psi))
            grows = _times(inside * top, phi)
        return Motion(
            float(weights @ values),
            rate + lines,
            spread,
            change + abs(lines) * length,
            float(sizes @ np.abs(values)),
            grows=grows + straight * length,
        )

    return piece


def _integrals(m, length):
    """The integral of exp(m σ) over [0, length], and the integral of that integral."""
    x = m * length
    if abs(x) < EXPONENT_SERIES:
        # Their series, where the closed forms below lose their digits, each with a bound on the
        # rest of its terms (|x|^3 / 24 e^|x| and |x|^3 / 120 e^|x|), so that each stays above its integral.
        r = abs(x) ** 3
        return length * (1 + x / 2 + x * x / 6 + r / 20), length * length * (
            0.5 + x / 6 + x * x / 24 + r / 100
        )
    grown = _expm1(x)
    return grown / m, (grown - x) / (m * m)


def _times(factor, bound):
    """A factor times a bound that may be infinite: no motion where the factor is zero."""
    return factor * bound if factor else 0.0


def _expm1(x):
    """exp(x) - 1, and infinity where it overflows."""
    return math.expm1(x) if x < EXP_FINITE else math.inf
