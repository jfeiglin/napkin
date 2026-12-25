"""The proof that a step has seen each of its settings.

A solver knows a setting only at its own stages, and the component reads it at eight times of a step. Between them a
setting can have a peak that neither sees: by the clock, by a level that the step takes through a narrow range, or by
both. `Quiet.seen` leaves no such place. It proves that each setting of the step is, everywhere in it, near the
polynomial of its eight reads; or it gives the first time at which it is not. Nothing is sampled for the proof.

**The bound.** For a piece of a step, a **reach** is `(low, high, m1, ..., m8)`: the range of a value over the piece,
and for each k a bound, at every time of the piece, of the size of its k-th Taylor coefficient, where the time runs
from -1 to 1 over the piece. The leaves of a step are polynomials, so theirs are exact. Each operation of the language
gives the reach of its answer from those of its operands. The eighth bound says how far the value can be from the
polynomial through its eight reads, and each lower one says it for a value that has fewer derivatives, as at the tie
of two members of an extreme (`MISS`).

**The walk.** A piece whose bound is too large is halved. So a peak costs pieces around it, a setting where nothing
hides costs one bound for the step, and the length of the step does not count. On a halved step, the reads of each
piece say how far the setting is from the polynomial of the step: the AMOUNT that the step misses, with its sign, and
the largest difference."""

from __future__ import annotations

import math
from math import comb

import numpy as np

from napkin.engine.failures import SimulationError

from . import jets
from .jets import DEGREE, INF

ORDER = DEGREE + 1
PIECES = 4096  # the most pieces of one walk

# ---- the operations of the language on reaches ------------------------------------------------------------------

NONE = (math.nan,) * ORDER  # no bound of any derivative


def _written():
    """The convolutions of the sizes of two reaches, written out for speed. `both(X, Y)` gives those of a product. The
    others give the sizes of a W from its first one, by the rule of its derivative: W_k is `s` times the sum, over j
    from 1 to k, of X_j * W_(k-j) times a weight: `after` j / k (an exponential), `over` 1 (an inverse), `raised`
    the size of (n * j - (k - j)) / k (a power n)."""
    ks = range(1, ORDER + 1)
    x, y = (','.join(f'{n}{i}' for i in range(ORDER + 1)) for n in 'xy')
    rows = ['+'.join(f'x{j}*y{k - j}' for j in range(k + 1)) for k in ks]
    text = f'def both(X,Y):\n  {x}=X\n  {y}=Y\n  return {",".join(rows)}\n'
    weights = {
        'after(s,y0,X)': lambda j, k: repr(j / k),
        'over(s,y0,X)': lambda j, k: '1.0',
        'raised(s,n,y0,X)': lambda j, k: f'abs(n*{j / k!r}-{(k - j) / k!r})',
    }
    for name, weight in weights.items():
        text += f'def {name}:\n  {x}=X\n'
        for k in ks:
            text += f'  y{k}=s*({"+".join(f"x{j}*y{k - j}*{weight(j, k)}" for j in range(1, k + 1))})\n'
        text += f'  return {",".join(f"y{k}" for k in ks)}\n'
    space = {}
    exec(compile(text, '<reaches>', 'exec'), space)
    return space['both'], space['after'], space['over'], space['raised']


_both, _after, _over, _raised = _written()


def _sizes(x):
    """The sizes of a value and of its coefficients."""
    return (max(-x[0], x[1]), *x[2:])


def add(x, y):
    return None if x is None or y is None else tuple(map(float.__add__, x, y))


def neg(x):
    return None if x is None else (-x[1], -x[0], *x[2:])


def sub(x, y):
    return add(x, neg(y))


def scaled(x, w):
    """A reach times a number."""
    if x is None:
        return None
    low, high, *rest = x
    size = abs(w)
    return (*((low * w, high * w) if w >= 0 else (high * w, low * w)), *(m * size for m in rest))


def mul(x, y):
    if x is None or y is None:
        return None
    return (*jets.product(x[0], x[1], y[0], y[1]), *_both(_sizes(x), _sizes(y)))


def inverse(x):
    if x is None or x[0] <= 0 <= x[1]:
        return None
    low, high = 1 / x[1], 1 / x[0]
    s = max(-low, high)
    return (low, high, *_over(s, s, _sizes(x)))


def div(x, y):
    return mul(x, inverse(y))


def _exp(v):
    return math.exp(v) if v < 709 else INF


def exp(x):
    if x is None:
        return None
    high = _exp(x[1])
    return (_exp(x[0]), high, *_after(1.0, high, _sizes(x)))


def expm1(x):
    if x is None:
        return None
    low, high = (math.expm1(v) if v < 709 else INF for v in x[:2])
    return (low, high, *_after(1.0, _exp(x[1]), _sizes(x)))


def _logarithm(x, low, high, shift):
    """The coefficients of ln(x + shift): k * least * L_k = k * X_k + the sum of j * L_j * X_(k-j)."""
    s, found = 1 / (x[0] + shift), []
    for k in range(1, ORDER + 1):
        found.append(s * (x[k + 1] + sum(j * found[j - 1] * x[k - j + 1] for j in range(1, k)) / k))
    return (low, high, *found)


def ln(x):
    if x is None or x[0] <= 0:
        return None
    return _logarithm(x, math.log(x[0]), math.log(x[1]), 0.0)


def log1p(x):
    if x is None or x[0] <= -1:
        return None
    return _logarithm(x, math.log1p(x[0]), math.log1p(x[1]), 1.0)


def erf(x):
    if x is None:
        return None
    slope, sizes = exp(neg(power(x, 2.0))), _sizes(x)
    k = 2 / math.sqrt(math.pi)
    g = _sizes(slope)
    found = [k * sum(j / n * sizes[j] * g[n - j] for j in range(1, n + 1)) for n in range(1, ORDER + 1)]
    return (math.erf(x[0]), math.erf(x[1]), *found)


def sqrt(x):
    return power(x, 0.5)


def power(x, n):
    """The reach of `x ** n` for a number n that holds."""
    if x is None or n != n:
        return None
    if n == 1:
        return x
    if (x[0] < 0 and not float(n).is_integer()) or (x[0] <= 0 <= x[1] and n < 0):
        return None
    low, high = sorted((jets._raised(x[0], n), jets._raised(x[1], n)))
    if x[0] < 0 < x[1] and n % 2 == 0:
        low = 0.0
    if float(n).is_integer() and 0 <= n < 64:
        found, square, left = (1.0, 1.0, *(0.0,) * ORDER), x, int(n)
        while left:
            if left & 1:
                found = mul(found, square)
            left >>= 1
            if left:
                square = mul(square, square)
        return (low, high, *found[2:])
    least = min(abs(x[0]), abs(x[1]))
    if x[0] <= 0 <= x[1] or not high < INF:
        return (low, high, *((0.0,) * ORDER if not any(x[2:]) else NONE))
    return (low, high, *_raised(1 / least, n, max(-low, high), _sizes(x)))


def powers(x, n):
    """The reach of `x ** n` where n moves: x is above zero."""
    return exp(mul(n, ln(x)))


def larger(x, y):
    """The reach of `max(x, y)`. Where the two can cross it has a slope and nothing more."""
    if x is None or y is None:
        return None
    if x[0] >= y[1]:
        return x
    if y[0] >= x[1]:
        return y
    slope = x[2] if x[2] >= y[2] or x[2] != x[2] else y[2]
    return (max(x[0], y[0]), max(x[1], y[1]), slope, *NONE[1:])


def smaller(x, y):
    return neg(larger(neg(x), neg(y)))


OPERATIONS = {
    'add': add, 'neg': neg, 'sub': sub, 'mul': mul, 'div': div, 'exp': exp, 'expm1': expm1, 'ln': ln,
    'log1p': log1p, 'erf': erf, 'sqrt': sqrt, 'power': power, 'powers': powers, 'larger': larger,
    'smaller': smaller,
}  # fmt: skip

# ---- the distance from the polynomial of the reads ----------------------------------------------------------------


def _miss():
    """The parts of a reach that bound the distance of a value from the polynomial of its reads: of its range (half of
    it is the distance from a number), and of each of its Taylor coefficients.

    The interpolation of a polynomial below degree 8 is exact. So the distance is that of the value from the nearest
    polynomial of degree k - 1, at most `m_k / 2**(k - 1)` (Chebyshev), times one plus the norm of the interpolation.
    For the last one it is `m_8` times the product of the distances from the reads."""
    nodes = 2 * jets.READS - 1
    times = np.linspace(-1, 1, 20001)
    apart = np.abs(times[:, None] - nodes[None, :])
    weights = [np.prod(nodes[k] - np.delete(nodes, k)) for k in range(ORDER)]
    norm = sum(np.prod(np.delete(apart, k, axis=1), axis=1) / abs(w) for k, w in enumerate(weights)).max()
    last = np.prod(apart, axis=1).max()
    found = [0.5 * (1 + norm), *((1 + norm) / 2 ** (k - 1) for k in range(1, ORDER)), last]
    return tuple(float(1.001 * v) for v in found)  # the times of the look are dense, not all


MISS = _miss()


def miss(reach):
    """The most that a value can differ from the polynomial of its eight reads."""
    if reach is None:
        return INF
    least = MISS[0] * (reach[1] - reach[0])
    for part, m in zip(MISS[1:], reach[2:]):
        if part * m < least:  # false for a bound that does not exist
            least = part * m
    return least if least == least else INF


HALF = np.array([comb(DEGREE, k) / 2**k for k in range(1, ORDER)])  # from the differences to the coefficients


def reaches(c, rounding):
    """The reach of each polynomial of `c`, one column for each. A low end that is below zero by its `rounding` only
    is zero, so that a root is not asked below its domain."""
    low, high, d = c.min(axis=0), c.max(axis=0), c
    low = np.where((low < 0) & (low >= -rounding), 0.0, low)
    rows = [low, np.maximum(low, high)]
    for part in HALF:
        d = d[1:] - d[:-1]
        rows.append(np.abs(d).max(axis=0) * part)
    rows.append(np.zeros(c.shape[1]))
    return list(map(tuple, np.array(rows).T.tolist()))


# ---- the proof --------------------------------------------------------------------------------------------------


class Quiet:
    """The settings of a component in one mode, for the proof over its steps: `quantities` (`guards.Quantity`), over
    the leaves of a step. A leaf that is a level stays within its `bounds` up to the end of the step, where the
    component meets the first of them; past that end the settings go on, and so does a level (`arms.py`)."""

    def __init__(self, quantities, bounds):
        self.order, place, inputs = [], {}, []
        waiting = [output[0] for q in quantities for output, _ in q.nodes]
        while waiting:
            node = waiting[-1]
            if node in place:
                waiting.pop()
                continue
            more = [n for q in node.inputs if q is not None for (n, _), _ in q.nodes if n not in place]
            if more:
                waiting += more
                continue
            waiting.pop()
            place[node] = len(self.order)
            self.order.append((node, len(inputs), len(inputs) + len(node.inputs)))
            inputs += node.inputs
        self.first = len(inputs)
        inputs += quantities
        self.leaves = list(dict.fromkeys(leaf for q in inputs if q is not None for leaf in q.weights))
        at = {leaf: k for k, leaf in enumerate(self.leaves)}
        # The affine part of input n is the sum over the rows of `which` == n.
        self.which = np.array(
            [n for n, q in enumerate(inputs) if q is not None for _ in q.weights], dtype=int
        )
        self.leaf = np.array([at[leaf] for q in inputs if q is not None for leaf in q.weights], dtype=int)
        self.weight = np.array([w for q in inputs if q is not None for w in q.weights.values()], dtype=float)
        self.starts = np.flatnonzero(np.diff(self.which, prepend=-1))
        self.rest = np.array([math.nan if q is None else q.rest for q in inputs], dtype=float)
        self.parts = [() if q is None else tuple((place[n], k, w) for (n, k), w in q.nodes) for q in inputs]
        self.none = [q is None for q in inputs]
        self.low, self.high = self.within(inputs, bounds)
        self.needs = self.needed()

    def within(self, inputs, bounds):
        """The range that the bounds of its levels give the affine part of each input."""
        low, high = [], []
        for q in inputs:
            a = b = 0.0 if q is None else q.rest
            for leaf, w in () if q is None else q.weights.items():
                ends = [w * v if w else 0.0 for v in bounds.get(leaf, (-INF, INF))]
                a, b = a + min(ends), b + max(ends)
            low.append(a)
            high.append(b)
        return low, high

    def needed(self):
        """The places in `order` that each quantity needs, as a set."""
        under = []
        for _, a, b in self.order:
            mine = {k for i in range(a, b) for k, _, _ in self.parts[i]}
            under.append(mine.union(*(under[k] for k in mine)) if mine else mine)
        found = []
        for i in range(self.first, len(self.parts)):
            mine = {k for k, _, _ in self.parts[i]}
            found.append(mine.union(*(under[k] for k in mine)) if mine else mine)
        return found

    def affine(self, c):
        """The affine part of each input, as the coefficients in a column, from those of the leaves."""
        found = np.repeat(self.rest[None, :], ORDER, axis=0)
        if len(self.starts):
            found[:, self.which[self.starts]] += np.add.reduceat(
                c[:, self.leaf] * self.weight, self.starts, axis=1
            )
        return found

    def sized(self, leaves):
        """Find the rounding of the affine part of each input from the sizes of the leaves over a step."""
        self.rounding = np.abs(self.rest)
        if len(self.starts):
            parts = leaves[self.leaf] * np.abs(self.weight)
            self.rounding[self.which[self.starts]] += np.add.reduceat(parts, self.starts)
        self.rounding = 1e-15 * self.rounding

    def misses(self, c, asked, whole_step=False):
        """The most that each quantity of `asked` (their numbers) can differ from the polynomial of its reads over
        the piece on which the inputs have the coefficients `c`. A piece of a walk is before the end of the step, so
        the levels are within their bounds there; the whole step can go past it."""
        given, done = reaches(c, self.rounding), {}
        low, high, none, parts = self.low, self.high, self.none, self.parts
        if whole_step:
            low, high = [-INF] * len(none), [INF] * len(none)

        def whole(i):
            if none[i]:
                return None
            found = given[i]
            if found[0] < low[i] or found[1] > high[i]:
                found = (max(found[0], low[i]), min(found[1], high[i]), *found[2:])
            for k, place, w in parts[i]:
                part = done[k][place]
                if part is None:
                    return None
                found = tuple(map(float.__add__, found, part if w == 1.0 else scaled(part, w)))
            return found

        nodes = range(len(self.order))
        if len(asked) < len(self.needs):
            nodes = sorted(set().union(*(self.needs[n] for n in asked)))
        for k in nodes:
            node, a, b = self.order[k]
            done[k] = node.reaches([whole(i) for i in range(a, b)], node.tests)
        return [miss(whole(self.first + n)) for n in asked]

    def far(self, leaves):
        """The most that each quantity can differ from the polynomial of its reads over a step with these leaves."""
        self.c = np.array([leaves[leaf] for leaf in self.leaves], dtype=float).reshape(-1, ORDER).T
        self.sized(np.abs(self.c).max(axis=0))
        return self.misses(self.affine(self.c), range(len(self.needs)), whole_step=True)


LEFT = jets._cut(0.5)  # from the coefficients of a polynomial to those on each half of its piece
RIGHT = LEFT[::-1, ::-1]


class Walk:
    """The walk over the pieces of one step (see the module).

    `amounts` and `heights` are the tolerances of each quantity. The height does not count on a piece shorter than
    `short`, below which the run tells no two times apart: a root has no bound of its slope where it starts from zero.
    `compare(times)` gives each quantity less its polynomial at an array of times, one row for each time."""

    def __init__(self, quiet, amounts, heights, short, compare):
        self.quiet, self.cut, self.walked = quiet, INF, 0  # `cut`: the time to which the step is seen by now
        self.amounts, self.heights, self.short, self.compare = amounts, heights, short, compare
        self.settled = []
        # Of each quantity: the integral of its difference, and the bound of the rest.
        self.off, self.lost = {}, {}

    def unseen(self, far, start, end, full):
        """None where each quantity is seen: from `start` to `end`, the polynomial of its eight reads between `start`
        and `full` is near it, within `heights`, and the integral of the difference is within `amounts`. Else the
        time to which a shorter step sees them. `far` is that of the whole step (`Quiet.far`)."""
        self.start, length = start, full - start
        self.least = 1e-13 * (1 + end)  # on so short a piece, a value that has no bound has none at all
        if end - start <= self.least:
            return None
        left = [
            n
            for n, m in enumerate(far)
            if not ((m <= self.heights[n] or length < self.short) and m * length <= self.amounts[n])
        ]  # a bound that is no number is no proof
        if not left:
            return None
        c = self.quiet.c
        if end < full:
            c = jets.restricted(c, 0.0, (end - start) / length)
        cut = self.run(self.quiet.affine(c), end, left)
        if cut is None:
            return None
        # On a part of the step with reads of its own, the bound of the difference falls by that part to the power 8,
        # and that of its integral by one more. This can show more than the reads of the whole step do; the bounds of
        # the shorter step say whether it does. At most one half, so that the steps end.
        part = min(
            0.0
            if not m < INF
            else min((self.heights[n] / m) ** 0.125, (self.amounts[n] / (m * length)) ** (1 / 9))
            for n, m in ((n, far[n]) for n in left)
        )
        return max(cut, min(end, start + min(part, 0.5) * length))

    def run(self, c, end, asked):
        """See `unseen`; `c` are the coefficients of the inputs up to the end of the walk."""
        stack = [(c, self.start, end, asked)]
        together = 2
        while stack:
            c, a, b, asked = stack.pop()
            if a >= self.cut:
                continue
            self.walked += 1
            mine, left = [], []
            for n, m in zip(asked, self.quiet.misses(c, asked)):
                near = m <= 0.5 * self.heights[n] or b - a < self.short
                (mine if near and m * (b - a) <= self.amounts[n] / 64 else left).append((n, m))
            if mine:
                self.settled.append((a, b, mine))
            if left and (b - a <= self.least or self.walked > PIECES):
                self.judge()
                if a < self.cut:
                    self.shorter(a, a)
                continue
            if left:
                middle, left = 0.5 * (a + b), [n for n, _ in left]
                stack.append((RIGHT @ c, middle, b, left))
                stack.append((LEFT @ c, a, middle, left))
            if len(self.settled) >= together:  # early at first: most steps that do not see a setting end soon
                self.judge()
                together *= 2
        self.judge()
        return None if self.cut == INF else self.cut

    def shorter(self, a, b):
        """A setting is not seen on a piece from a. The step ends where the piece starts; where the step itself starts
        there, it ends at the end b of the piece, on which new reads see the setting."""
        cut = a if a > self.start else b
        if not cut > self.start:
            raise SimulationError(
                f'no bound shows what a setting does just after {a} h', kind='transfer_uncertified'
            )
        self.cut = min(self.cut, cut)

    def judge(self):
        """Compare each setting with the polynomial of the step on the pieces that are settled, in their order."""
        settled, self.settled = self.settled, []
        if not settled:
            return
        times = np.concatenate([a + (b - a) * jets.READS for a, b, _ in settled])
        found = self.compare(times)
        for k, (a, b, mine) in enumerate(settled):
            if a >= self.cut:
                break
            columns = [n for n, _ in mine]
            c = jets.fitted(found[ORDER * k : ORDER * (k + 1), columns])
            tops, means = np.abs(c).max(axis=0).tolist(), c.mean(axis=0).tolist()
            for (n, m), top, mean in zip(mine, tops, means):
                off = abs(self.off.get(n, 0.0)) + top * (b - a)
                lost = self.lost[n] = self.lost.get(n, 0.0) + m * (b - a)
                self.off[n] = self.off.get(n, 0.0) + mean * (b - a)
                near = top + m <= self.heights[n] or b - a < self.short
                if not (near and off + lost <= self.amounts[n]):
                    self.shorter(a, b)
