"""Curves on one step: a value that moves in a way that no polynomial with exact coefficients states.

The exact mode of the reference holds each moving value as a polynomial in the time since the moment
(`poly.py`). The numerical mode (`numeric.py`) goes forward in steps, and holds each moving value of a
step as its values at a few fixed points of the step, the nodes. Between them it is the polynomial through
these values. A `Curve` answers the same questions as a `Poly`: its value at a time, its integral, its
sign just after the start of the step, its first root, and the times at which it is positive. So the
rules of the band, of a kept side and of a contact (`evaluate.py`) read it as they read a polynomial.

A curve knows nothing past the end of its step, and gives no root there.

The nodes are 0 and the points of Radau of order 2 N - 1 (Hairer and Wanner, *Solving Ordinary
Differential Equations II*, IV.5): the roots of P(N) - P(N - 1) on [0, 1], with P the polynomials of
Legendre. The last one is the end of the step. An integral reads the N points of Radau and not the start.
"""

from fractions import Fraction
from itertools import pairwise

import numpy as np
from numpy.polynomial import chebyshev, legendre

from .poly import Poly, poly

N = 6  # the points of Radau of a step
EPS = np.finfo(float).eps
CLEAN = 256  # a coefficient of a curve below this many roundings of its operands is zero


class Short(Exception):
    """A value of a trial step has no value at the time `x` of it, a part of its length: the step is too long,
    or the run cannot go there."""

    def __init__(self, x, reason):
        super().__init__(reason)
        self.x = x


class Nodes:
    """The nodes of a step in units of its length, the first at 0, and what follows from them: the weights
    of the barycentric formula, and the matrices from the values at the nodes to the coefficients in
    powers of the time and in the polynomials of Chebyshev."""

    def __init__(self, x):
        self.x = np.asarray(x, dtype=float)
        gaps = self.x[:, None] - self.x[None, :] + np.eye(len(self.x))
        self.weights = 1 / gaps.prod(axis=1)
        self.powers = np.linalg.inv(np.vander(self.x, increasing=True))
        self.sizes = np.abs(self.powers).sum(axis=1)
        self.waves = np.linalg.inv(chebyshev.chebvander(2 * self.x - 1, len(self.x) - 1))

    def at(self, values, x):
        """The value at `x` of the polynomial through `values` at the nodes."""
        gaps = x - self.x
        near = np.flatnonzero(np.abs(gaps) < 1e-300)
        if len(near):
            return float(values[near[0]])
        shares = self.weights / gaps
        return float(shares @ values / shares.sum())


def _radau(n):
    """The `n` points of Radau on [0, 1], the last one at 1."""
    roots = legendre.legroots([0.0] * (n - 1) + [-1.0, 1.0])
    points = (np.sort(roots.real) + 1) / 2
    points[-1] = 1.0
    return points


STEP = Nodes([0.0, *_radau(N)])
RADAU = Nodes(STEP.x[1:])  # the points whose rates a step integrates
CHECK = Nodes([0.0, 0.31, 0.77, 0.93])  # where a step tests its polynomials: none is a node of `STEP`


def _integrals(points, ends):
    """The matrix from the values at `points` to the integrals from 0 to each of `ends` of the polynomial
    through them."""
    n = len(points)
    powers = np.linalg.inv(np.vander(points, increasing=True))
    return np.array([[end ** (k + 1) / (k + 1) for k in range(n)] for end in ends]) @ powers


INTEGRAL = _integrals(STEP.x[1:], STEP.x)  # the integral at each node, from the points of Radau
# The value at the start of the polynomial through the values at the points of Radau.
START = np.linalg.inv(np.vander(STEP.x[1:], increasing=True))[0]


class Grid:
    """The nodes of one step of the length `h`, in hours."""

    def __init__(self, h, nodes=STEP):
        self.h, self.nodes = float(h), nodes
        self.tau = self.nodes.x * self.h


class Curve(Poly):
    """A value that moves in one step: its values `v` at the nodes of `grid`. `size` is the largest size of
    what its arithmetic added or took away, which gives the size of its rounding: a difference of two
    levels of 1,000 L is known to about 1e-13 L, however small it is."""

    __slots__ = ('_c', 'grid', 'size', 'v')

    def __init__(self, grid, v, size=0.0):
        self.grid, self.v = grid, np.asarray(v, dtype=float)
        self.size = max(float(size), float(np.abs(self.v).max()))
        self._c = None

    def __repr__(self):
        return f'Curve({self.grid.h}, {self.v.tolist()})'

    @property
    def c(self):
        """The coefficients in the powers of the time, as fractions, the ones that are only rounding at
        zero. The first is the value at the start."""
        if self._c is None:
            nodes = self.grid.nodes
            a = nodes.powers @ self.v
            a[np.abs(a) <= CLEAN * EPS * nodes.sizes * self.size] = 0
            a[0] = self.v[0] if abs(self.v[0]) > 4 * EPS * self.size else 0.0
            c = [Fraction(float(x)) / Fraction(self.grid.h) ** k for k, x in enumerate(a)]
            while len(c) > 1 and c[-1] == 0:
                c.pop()
            self._c = tuple(c)
        return self._c

    @property
    def constant(self):
        return len(self.c) == 1

    @property
    def tail(self):
        """How far the curve can be from the value that it stands for, between its nodes: the size of its
        last two polynomials of Chebyshev, times how much the sizes fall from the two before them."""
        waves = np.abs(self.grid.nodes.waves @ self.v)
        last, before = float(waves[-2:].max()), float(waves[-4:-2].max())
        return last * min(1.0, last / before) if before else last

    def __call__(self, tau):
        """The value at a time; at `Poly([start, 1])`, the curve on the rest of the step from `start`."""
        if isinstance(tau, Poly):
            start, slope = tau.c
            assert slope == 1
            rest = Grid(max(self.grid.h - float(start), 1e-300))
            x = np.minimum((float(start) + rest.tau) / self.grid.h, 1.0)
            return Curve(rest, [self.grid.nodes.at(self.v, each) for each in x], self.size)
        return Fraction(self.grid.nodes.at(self.v, float(tau) / self.grid.h))

    # --- arithmetic at the nodes -------------------------------------------------------------------

    def _other(self, other):
        """Another operand as (its values at the nodes, its size)."""
        if isinstance(other, Curve):
            return other.v, other.size
        if isinstance(other, Poly):
            curve = sampled(other, self.grid)
            return curve.v, curve.size
        return float(other), abs(float(other))

    def __add__(self, other):
        v, size = self._other(other)
        return Curve(self.grid, self.v + v, max(self.size, size))

    __radd__ = __add__

    def __neg__(self):
        return Curve(self.grid, -self.v, self.size)

    def __sub__(self, other):
        v, size = self._other(other)
        return Curve(self.grid, self.v - v, max(self.size, size))

    def __rsub__(self, other):
        return -(self - other)

    def __mul__(self, other):
        v, size = self._other(other)
        largest = float(np.abs(v).max())
        return Curve(self.grid, self.v * v, max(self.size * largest, size * float(np.abs(self.v).max())))

    __rmul__ = __mul__

    def __truediv__(self, other):
        v, size = self._other(other)
        return _quotient(self.grid, self.v, self.size, v, size)

    def __rtruediv__(self, other):
        v, size = self._other(other)
        return _quotient(self.grid, v, size, self.v, self.size)

    # --- what the timeline asks --------------------------------------------------------------------

    def integral(self):
        return Curve(self.grid, self.grid.h * (INTEGRAL @ self.v[1:]))

    def first_root(self):
        """The first time in (0, h] at which the curve is zero, or touches zero to its rounding."""
        return next(iter(self.roots()), None)

    def roots(self):
        """Each root in (0, h], in order. The curve is cut at its turns. On each piece it moves one way, so
        a piece has a root where its ends have opposite signs, which halving finds."""
        if self.constant:
            return []
        waves = self.grid.nodes.waves @ self.v
        slope = np.trim_zeros(chebyshev.chebder(waves), 'b')
        slope = slope[: 1 + max((k for k, a in enumerate(slope) if abs(a) > 1e-14 * self.size), default=0)]
        turns = chebyshev.chebroots(slope) if len(slope) > 1 else []
        turns = sorted((x.real + 1) / 2 for x in turns if abs(x.imag) < 1e-6 and -1 < x.real < 1)
        noise = 16 * EPS * self.size
        found, low, at_low = [], 0.0, float(self.c[0])
        away = abs(at_low) > 100 * noise
        for x in [*turns, 1.0]:
            here = self.grid.nodes.at(self.v, x)
            if at_low * here < 0:
                found.append(self._halved(low, x, at_low))
            elif here == 0 or (away and x < 1 and abs(here) <= noise):
                found.append(x)
            low, at_low = x, here
        return [Fraction(x * self.grid.h) for x in found if x > 0]

    def _halved(self, low, high, at_low):
        """The root between `low` and `high`, where the curve has the sign of `at_low` at `low` and the other
        sign at `high`."""
        while True:
            middle = (low + high) / 2
            if not low < middle < high:
                return high
            here = self.grid.nodes.at(self.v, middle)
            if here == 0:
                return middle
            if here * at_low > 0:
                low = middle
            else:
                high = middle

    def positive_times(self):
        """The open intervals of the step in which the curve is positive, with None for each end that is an
        end of the step."""
        if self.constant:
            return [(None, None)] if self.c[0] > 0 else []
        cuts = [None, *self.roots(), None]
        found = []
        for low, high in pairwise(cuts):
            start = 0.0 if low is None else float(low)
            end = self.grid.h if high is None else float(high)
            if start < end and self((start + end) / 2) > 0:
                found.append((low, high))
        return found


def known(v, grid, reason):
    """Refuse values at the nodes that are no numbers: at the start the run is there (`ZeroDivisionError`, which
    the evaluator names), else the step is too long (`Short`)."""
    bad = np.flatnonzero(~np.isfinite(v))
    if len(bad):
        if bad[0] == 0:
            raise ZeroDivisionError(reason)
        raise Short(grid.nodes.x[bad[0]], reason)


def _quotient(grid, a, size_a, b, size_b):
    with np.errstate(all='ignore'):
        v = np.broadcast_to(a / np.asarray(b, dtype=float), grid.tau.shape)
    known(v, grid, 'a division by zero')
    least, largest = float(np.abs(b).min()), float(np.abs(v).max())
    return Curve(grid, v, (size_a + largest * size_b) / least)


def sampled(x, grid):
    """A value as a curve on `grid`: a curve of it unchanged, a polynomial or a number at its nodes."""
    if isinstance(x, Curve):
        return x
    c = [float(a) for a in poly(x).c]
    return Curve(grid, np.polynomial.polynomial.polyval(grid.tau, c), sum(abs(a) for a in c[:1]))
