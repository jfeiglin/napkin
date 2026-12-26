"""Ranges over a piece of time, and polynomials in Bernstein form.

A **jet** is `(low, high, slope low, slope high, bend low, bend high)`: bounds of a value, of its first and of its
second derivative over a piece of time. `None` says that the value may not exist somewhere in the piece. Each
operation gives bounds that hold for every pair of functions within the bounds that it takes, up to the rounding
of floats, which the walk of `guards.py` pads.

A polynomial is the list of its `DEGREE + 1` coefficients in Bernstein form over a piece. The coefficients bound
the polynomial there, and their differences bound its derivatives.
"""

from __future__ import annotations

import math
from itertools import pairwise
from math import comb

import numpy as np

INF = math.inf
DEGREE = 7  # of the dense steps of DOP853, the highest that a step has

# ---- intervals ----------------------------------------------------------------------------------------------


def product(a, b, c, d):
    """The range of `x * y` for x in [a, b] and y in [c, d]; zero times infinity is zero."""
    p, q, r, s = a * c, a * d, b * c, b * d
    p, q = p if p == p else 0.0, q if q == q else 0.0
    r, s = r if r == r else 0.0, s if s == s else 0.0
    return min(p, q, r, s), max(p, q, r, s)


def square(a, b):
    """The range of `x * x` for x in [a, b]."""
    return (0.0 if a <= 0 <= b else min(a * a, b * b)), max(a * a, b * b)


def _low(x):
    return x if x == x else -INF


def _high(x):
    return x if x == x else INF


# ---- the operations of the language on jets -------------------------------------------------------------------


def constant(v):
    """The jet of a value that holds."""
    return (v, v, 0.0, 0.0, 0.0, 0.0)


def add(x, y):
    if x is None or y is None:
        return None
    return (
        x[0] + y[0],
        x[1] + y[1],
        _low(x[2] + y[2]),
        _high(x[3] + y[3]),
        _low(x[4] + y[4]),
        _high(x[5] + y[5]),
    )


def neg(x):
    return None if x is None else (-x[1], -x[0], -x[3], -x[2], -x[5], -x[4])


def sub(x, y):
    return add(x, neg(y))


def mul(x, y):
    if x is None or y is None:
        return None
    low, high = product(x[0], x[1], y[0], y[1])
    a, b = product(x[2], x[3], y[0], y[1])
    c, d = product(x[0], x[1], y[2], y[3])
    e, f = product(x[4], x[5], y[0], y[1])
    g, h = product(x[2], x[3], y[2], y[3])
    i, j = product(x[0], x[1], y[4], y[5])
    return low, high, _low(a + c), _high(b + d), _low(e + 2 * g + i), _high(f + 2 * h + j)


def chain(x, value, first, second):
    """The jet of f(x) from the ranges of f, of f' and of f'' over the range of x."""
    slope = product(*first, x[2], x[3])
    e, f = product(*second, *square(x[2], x[3]))
    g, h = product(*first, x[4], x[5])
    return *value, *slope, _low(e + g), _high(f + h)


def inverse(x):
    if x is None or x[0] <= 0 <= x[1]:
        return None
    a, b = 1 / x[1], 1 / x[0]
    s = square(a, b)
    return chain(x, (a, b), (-s[1], -s[0]), (2 * a * a * a, 2 * b * b * b))


def div(x, y):
    return mul(x, inverse(y))


def _exp(v):
    return math.exp(v) if v < 709 else INF


def exp(x):
    if x is None:
        return None
    v = (_exp(x[0]), _exp(x[1]))
    return chain(x, v, v, v)


def expm1(x):
    if x is None:
        return None
    v = (_exp(x[0]), _exp(x[1]))
    return chain(x, tuple(math.expm1(z) if z < 709 else INF for z in x[:2]), v, v)


def ln(x):
    if x is None or x[0] <= 0:
        return None
    slope = (1 / x[1], 1 / x[0])
    return chain(x, (math.log(x[0]), math.log(x[1])), slope, (-(slope[1] ** 2), -(slope[0] ** 2)))


def log1p(x):
    if x is None or x[0] <= -1:
        return None
    slope = (1 / (1 + x[1]), 1 / (1 + x[0]))
    return chain(x, (math.log1p(x[0]), math.log1p(x[1])), slope, (-(slope[1] ** 2), -(slope[0] ** 2)))


def erf(x):
    if x is None:
        return None
    a, b, k = x[0], x[1], 2 / math.sqrt(math.pi)
    s = square(a, b)
    slope = (
        k * math.exp(-s[1]) if s[1] < 700 else 0.0,
        k * math.exp(-s[0]) if s[0] < 700 else 0.0,
    )
    return chain(x, (math.erf(a), math.erf(b)), slope, product(-2 * b, -2 * a, *slope))


def sqrt(x):
    if x is None or x[0] < 0:
        return None
    a, b = math.sqrt(x[0]), math.sqrt(x[1])
    if x[0] == 0:
        still = x[1] == 0 and x[2] == 0 and x[3] == 0
        return (0.0,) * 6 if still else (0.0, b, -INF, INF, -INF, INF)
    return chain(x, (a, b), (0.5 / b, 0.5 / a), (-0.25 / a**3, -0.25 / b**3))


def _raised(a, n):
    try:
        return float(a) ** n
    except (OverflowError, ZeroDivisionError):
        return INF


def power(x, n):
    """The jet of `x ** n` for a number n that holds."""
    if x is None or n != n:
        return None
    if n == 0:
        return constant(1.0)
    if n == 1:
        return x
    if (x[0] < 0 and not float(n).is_integer()) or (x[0] <= 0 <= x[1] and n < 0):
        return None

    def ranged(m, k):
        """The range of `k * x ** m`."""
        if x[0] == 0 and m < 0:
            return (-INF, INF) if k else (0.0, 0.0)
        p, q = _raised(x[0], m) * k, _raised(x[1], m) * k
        if x[0] < 0 < x[1] and m % 2 == 0 and m > 0:
            return min(0.0, p, q), max(0.0, p, q)
        return min(p, q), max(p, q)

    return chain(x, ranged(n, 1.0), ranged(n - 1, n), ranged(n - 2, n * (n - 1)))


def powers(x, n):
    """The jet of `x ** n` where n moves: x is above zero."""
    return exp(mul(n, ln(x)))


def larger(x, y):
    """The jet of `max(x, y)`. Its bend has no bound where the two can cross."""
    if x is None or y is None:
        return None
    if x[0] >= y[1]:
        return x
    if y[0] >= x[1]:
        return y
    return max(x[0], y[0]), max(x[1], y[1]), min(x[2], y[2]), max(x[3], y[3]), -INF, INF


def smaller(x, y):
    return neg(larger(neg(x), neg(y)))


OPERATIONS = {
    'add': add, 'neg': neg, 'sub': sub, 'mul': mul, 'div': div, 'exp': exp, 'expm1': expm1, 'ln': ln,
    'log1p': log1p, 'erf': erf, 'sqrt': sqrt, 'power': power, 'powers': powers, 'larger': larger,
    'smaller': smaller,
}  # fmt: skip

# ---- polynomials in Bernstein form ----------------------------------------------------------------------------

RAMP = np.arange(DEGREE + 1) / DEGREE  # the coefficients of the time of the piece, from 0 to 1


def ranged(c, length):
    """The jet of a polynomial over its piece."""
    k = DEGREE / length
    d = [(b - a) * k for a, b in pairwise(c)]
    k = (DEGREE - 1) / length
    e = [(b - a) * k for a, b in pairwise(d)]
    return min(c), max(c), min(d), max(d), min(e), max(e)


def halves(c):
    """The polynomial on each half of its piece."""
    left, right, p = [c[0]], [c[-1]], c
    for _ in range(DEGREE):
        p = [0.5 * (a + b) for a, b in pairwise(p)]
        left.append(p[0])
        right.append(p[-1])
    right.reverse()
    return left, right


def value(c, x):
    """The polynomial at the part `x` of its piece."""
    if x == 0:
        return c[0]
    if x == 1:
        return c[-1]
    y = 1.0 - x
    while len(c) > 1:
        c = [y * a + x * b for a, b in pairwise(c)]
    return c[0]


def _basis(i, j):
    """`x**i * (1 - x)**j` in Bernstein form."""
    n = DEGREE
    return [comb(n - i - j, k - i) / comb(n, k) if 0 <= k - i <= n - i - j else 0.0 for k in range(n + 1)]


_ONE = [1.0] * (DEGREE + 1)
_DOP853 = np.array(
    [_ONE] + [_basis(i, j) for i, j in ((1, 0), (1, 1), (2, 1), (2, 2), (3, 2), (3, 3), (4, 3))]
).T
_RADAU = np.array([_ONE, _basis(1, 0), _basis(2, 0), _basis(3, 0)]).T

# The times, as parts of a step, at which a rate is read, and the matrix from its reads to its polynomial. They are
# inside the step: a value can jump at its start and at its end.
INSET = 1e-9
READS = INSET + (1 - 2 * INSET) * (1 - np.cos(np.pi * np.arange(DEGREE + 1) / DEGREE)) / 2
_POWERS = np.array([_basis(i, 0) for i in range(DEGREE + 1)]).T
FIT = _POWERS @ np.linalg.inv(np.vander(READS, DEGREE + 1, increasing=True))


def fitted(reads):
    """The coefficients of the polynomials of some reads at `READS`, a column each; what comes after these is a check
    (`missed`). What holds has the same coefficients to the last bit: a comparison with no band sees no rounding."""
    return reads[0] + FIT @ (reads[: DEGREE + 1] - reads[0])


# From the coefficients of a step to those of its Chebyshev series.
_NODES = np.cos(np.pi * (np.arange(DEGREE + 1) + 0.5) / (DEGREE + 1))
_BINOMIALS = np.array([comb(DEGREE, k) for k in range(DEGREE + 1)], dtype=float)
_BERNSTEIN = np.array(
    [[comb(DEGREE, k) * u**k * (1 - u) ** (DEGREE - k) for k in range(DEGREE + 1)] for u in (_NODES + 1) / 2]
)


def bernstein(x):
    """The matrix from coefficients to the values at the parts `x` of the piece."""
    n = np.arange(DEGREE + 1)
    return _BINOMIALS * x[:, None] ** n * (1 - x[:, None]) ** (DEGREE - n)


SERIES = np.linalg.solve(np.polynomial.chebyshev.chebvander(_NODES, DEGREE), _BERNSTEIN)

# How far a polynomial is from the rate. The reads alone cannot say it: what is even about the middle of the step has a
# last coefficient of zero, whatever it does between them. So a step has one read more, at a time that is no node and
# that lies on one side. With the time cos(x), what the polynomial misses there is -2 sin(7 x) times the sum of
# c_(7+j) sin(j x) over the terms of the series that it does not have: at x = 3 pi / 14 the first factor is the largest,
# and the first four sines have one sign and none is small. So neither what is even nor what is odd is zero there.
CHECK = INSET + (1 - 2 * INSET) * (1 + np.cos(3 * np.pi / 14)) / 2
TIMES = np.array([*READS, CHECK])
_LAST = np.array([*(SERIES @ FIT)[-1], 0.0])
_CHECK = np.array([*(-bernstein(np.array([CHECK])) @ FIT)[0], 1.0])


def missed(reads):
    """How far the polynomial of each column may be from what it is read of, for reads at `TIMES`: the larger of the last
    coefficient of its series and of what it misses at the last read."""
    return np.maximum(np.abs(_LAST @ (reads - reads[0])), np.abs(_CHECK @ (reads - reads[0])))


def dense(solution):
    """The coefficients of a dense step of SciPy, one column for each stock."""
    if hasattr(solution, 'F'):  # DOP853
        return _DOP853 @ np.vstack((solution.y_old, solution.F))
    if hasattr(solution, 'Q'):  # Radau
        return _RADAU @ np.vstack((solution.y_old, solution.Q.T))
    return np.repeat(solution.value[None, :], DEGREE + 1, axis=0)


_RAISE = np.array(
    [
        [
            (1 - i / (DEGREE + 1)) if j == i else i / (DEGREE + 1) if j == i - 1 else 0.0
            for j in range(DEGREE + 1)
        ]
        for i in range(DEGREE + 2)
    ]
)


def raised(c):
    """The coefficients of the same polynomials in the form of one degree more, which is that of an integral."""
    return _RAISE @ c


def _cut(x):
    """The matrix that restricts a polynomial to the first part `x` of its piece."""
    n = DEGREE + 1
    return np.array(
        [[comb(i, j) * x**j * (1 - x) ** (i - j) if j <= i else 0.0 for j in range(n)] for i in range(n)]
    )


def restricted(c, u, v):
    """The coefficients on the parts from `u` to `v` of the piece, one column for each polynomial."""
    if v != 1:
        c, u = _cut(v) @ c, u / v
    if u != 0:
        c = _cut(1 - u)[::-1, ::-1] @ c
    return c
