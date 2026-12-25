"""The selection order of a declared solver, on a fresh HiGHS instance for each program (spec:
"Solver and execution contract"):

1. the hard constraints: the bounds and rows of the problem;
2. the written objectives in order, each attained optimum kept (`ranked`);
3. fair sharing of the claims, one priority tier after another, each held claim exactly at its
   level (`fair`);
4. the flows nearest their targets, then, with the flows fixed, the other unknowns nearest their
   references (`distance`).

A `Solver` belongs to one run of the engine, never to a compiled plan: the engine makes one for each
declared solver of a run. Each `solve` takes the whole problem of the moment and makes each HiGHS
instance fresh from it (`kept.Kept`), in the order of the problem. The one state of a solver between
two solves is data: the basis of its last program, the status of each column and row by the key of
its unknown or row (`Basis`). The next solve starts from it, where the keys stay; what joined starts
on a bound (a column) or basic (a row). So an answer follows from the problem and that basis alone,
and a checkpoint that holds the basis resumes the solver as it was (`timeline/saved.py`).

The numbers of the answer are exact where the ranks make them so: each optimum and each fair level
is the value of a basis (`kept.Kept._vertex`) in working units that are powers of two
(`scaled.power`), a basis whose vertex breaks the program gives way to one whose vertex meets it
(`kept.Kept.mend`), the face holds them by pins and equalities, never as rounded numbers, and the
distance step gives its answer by exact solves on its active set (`distance._exact`). So the answer
meets each row and bound to the roundoff of its terms, and at a vertex it has the vertex's numbers;
the engine publishes it as it is.

A term of the working matrix that HiGHS would drop (`scaled.dropped`) stops the solve with DROPPED:
the program that HiGHS solves would not be the problem. The answer is checked before it is given:
each kept optimum, each fair level (each claim's served fraction against it), and every bound and row
of the problem. A solve that cannot give the answer raises a `SolveFailure` by name and never gives
another answer in its place.

Reproducibility (the owner's rule): the same run, with the same code, configuration, seed and
thread settings on one machine, gives the same answers bit for bit, which one `Solver` for each run
and no state outside it ensure. Anything else agrees within the tolerances of the steps, not bit
for bit: a sample alone and in a batch, a solver with another basis to start from, another platform.
A threshold at a tolerance boundary can fire differently there: a dual against RANKED_DUAL or
FAIR_DUAL, a miss against HIGHS_MISS, a break of a row or a bound against EXACT_MET (`kept`,
`distance`), a residual against DISTANCE_MET (`distance`); the work then differs, the answers agree
within the tolerances, and a solve near a budget can pass in one setting and stop by name in another.
"""

from __future__ import annotations

import math

import numpy as np

from ...core.errors import digits
from ...program.config import Budgets
from ..numerics import ANSWER_CHECK
from . import distance, fair, ranked
from .account import Account
from .failures import DROPPED, INFEASIBLE, NUMERICAL, SolveFailure
from .kept import AT_LOWER, AT_UPPER, AT_ZERO, BASIC, resting
from .problem import FLOW
from .scaled import Scaled, dropped


class Answer:
    """The answer of one solve: the value of each unknown in author units and in the order of the
    problem, each claim's fair level (its served fraction, at most one; NaN for a claim below the
    precision of HiGHS, which has none, `fair`), and what the answer rests on (`account.Account`)."""

    def __init__(self, keys, x, levels, account):
        self.keys, self.x, self.levels, self.account = keys, x, levels, account
        self._at = {key: i for i, key in enumerate(keys)}

    def __getitem__(self, key):
        return float(self.x[self._at[key]])


class Basis:
    """The basis of a solve as data: the status of each column and row of its problem (a number of
    `HighsBasisStatus`) by the key of its unknown or row. A solver starts its next solve from it
    (`on`), and a checkpoint holds it (`timeline/saved.py`)."""

    def __init__(self, columns, rows):
        self.columns, self.rows = dict(columns), dict(rows)  # key -> status

    @classmethod
    def of(cls, arrays, statuses):
        """The basis of `arrays` from the statuses of its columns and rows, in its order (None: none)."""
        if statuses is None:
            return None
        columns, rows = statuses
        return cls(zip(arrays.keys, columns[: arrays.n]), zip(arrays.row_keys, rows[: arrays.m]))

    def on(self, w):
        """The statuses with which the problem of `w` (`scaled.Scaled`) starts: each column and row
        whose key this basis holds keeps its status where its bound is there to rest on; another
        column rests on a bound (`kept.resting`), and another row is basic. HiGHS mends a basis whose
        count of basic statuses is not the count of rows (an alien basis, `kept.Kept`)."""
        columns = [
            _kept(self.columns.get(key), low, high)
            for key, low, high in zip(w.arrays.keys, w.lower.tolist(), w.upper.tolist())
        ]
        rows = [
            _kept(self.rows.get(key, BASIC), low, high)
            for key, low, high in zip(w.arrays.row_keys, w.row_lower.tolist(), w.row_upper.tolist())
        ]
        return columns, rows


def _kept(status, lower, upper):
    """A status that a column or a row keeps, where its bounds still allow it, else the status of a
    variable that rests (`kept.resting`)."""
    if (
        status == BASIC
        or (status == AT_LOWER and math.isfinite(lower))
        or (status == AT_UPPER and math.isfinite(upper))
        or (status == AT_ZERO and not math.isfinite(lower) and not math.isfinite(upper))
    ):
        return status
    return resting(lower, upper)


class Solver:
    """The selection order for one run, on a fresh HiGHS instance for each program (see the module
    text), within the budgets of the run's configuration (`Budgets`; the defaults when none is given)."""

    def __init__(self, budgets=None):
        self.budgets = budgets or Budgets()
        self.basis = None  # the `Basis` of the last program of the last solve: where the next one starts

    def start_from(self, basis):
        """The next solve starts from `basis` (a `Basis`, or None): after a solve whose answer the run
        keeps nothing of, the solver is again as it was before it (`timeline/ways.py`
        `Ways.answer_again`)."""
        self.basis = basis

    def solve(self, problem):
        """The answer of the selection order for `problem` (a `Problem`)."""
        arrays = problem.arrays()
        _check_hard(arrays)
        w = Scaled(arrays)
        share = dropped(w.A)
        if share:
            raise SolveFailure(
                DROPPED,
                'the working units',
                f'a term of {digits(share)} of its row, which HiGHS drops',
                {'term': share},
            )
        if not arrays.m and _fully_served_targets(arrays, w):
            account = Account(w)
            account.served = list(range(len(arrays.request)))
            return _answer(arrays, w, arrays.target.copy(), (), np.ones(len(arrays.request)), account)
        start = ranked.Start(None if self.basis is None else self.basis.on(w))
        face = ranked.Face(w)
        optima = ranked.optimize(face, w, start)
        levels = fair.share(face, w, self.budgets, start)
        if not start.ran:
            ranked.feasible(face, start)
        xi = distance.select(face, w, self.budgets)
        answer = _answer(arrays, w, arrays.positive_parts(w.author(xi)), optima, levels, face.account)
        self.basis = Basis.of(arrays, start.basis)
        return answer


def _fully_served_targets(arrays, w):
    """A row-free problem of independent flows can attain every fair tier and zero distance
    at its targets. Test each unit-coefficient claim in author units before rounding its scale."""
    claims = arrays.F
    return (
        not arrays.objectives
        and not arrays.positive
        and np.all(arrays.kind == FLOW)
        and np.isfinite(w.F.data).all()
        and np.isfinite(w.target).all()
        and np.all(arrays.lower <= arrays.target)
        and np.all(arrays.target <= arrays.upper)
        and np.all(np.diff(claims.indptr) == 1)
        and np.all(claims.data == 1)
        and np.all(arrays.target[claims.indices] >= arrays.request)
    )


def _check_hard(arrays):
    """The contradictions that need no program: a crossed interval, and an empty row that fails."""
    crossed = np.flatnonzero(arrays.lower > arrays.upper)
    if len(crossed):
        j = int(crossed[0])
        raise SolveFailure(
            INFEASIBLE,
            'the hard constraints',
            f'unknown {arrays.keys[j]!r} has lower bound {arrays.lower[j]} above upper bound {arrays.upper[j]}',
            {'unknown': arrays.keys[j]},
        )
    empty = np.diff(arrays.A.indptr) == 0
    failing = np.flatnonzero(
        (arrays.row_lower > arrays.row_upper) | (empty & ((arrays.row_lower > 0) | (arrays.row_upper < 0)))
    )
    if len(failing):
        i = int(failing[0])
        raise SolveFailure(
            INFEASIBLE,
            'the hard constraints',
            f'row {arrays.row_keys[i]!r} cannot hold: [{arrays.row_lower[i]}, {arrays.row_upper[i]}]',
            {'row': arrays.row_keys[i]},
        )


def _answer(arrays, w, x, optima, levels, account):
    """The checked answer in author units and in the order of the problem; `optima` are the kept
    optima of the written objectives, in working units."""
    failure = _end_checks(arrays, w, optima, levels, x)
    if failure is not None:
        raise failure
    return Answer(arrays.keys, x, levels, account)


def _end_checks(arrays, w, optima, levels, x):
    """The end checks of a solve: the `SolveFailure` of the first check that the answer x (author
    units, in the order of the problem) fails, or None: each kept optimum (`ranked.lost`), each
    claim's served fraction against its fair level, and every row and bound, in working units, each
    to ANSWER_CHECK of the size of its terms."""
    xi = x / w.scale
    lost = ranked.lost(w, optima, xi)
    if lost:
        k, value, best = lost[0]
        return SolveFailure(
            NUMERICAL,
            f'objective {k}',
            f'the answer reads {digits(value)} against the optimum {digits(best)}',
            {'lost': lost},
        )
    if len(levels):
        # A served fraction counts from zero (`fair.py`): a route's claim against its request.
        served = np.maximum(w.F @ xi, 0.0)
        short = np.flatnonzero(
            served < np.minimum(levels, 1.0) - ANSWER_CHECK * (1.0 + abs(w.F) @ np.abs(xi))
        )
        if len(short):
            i = int(short[0])
            return SolveFailure(
                NUMERICAL,
                f'fair sharing, tier {int(w.tier[i])}',
                f'claim {i} is served {digits(served[i])} against its level {digits(levels[i])}',
                {'claim': i},
            )
    size = 1.0 + abs(w.A) @ np.abs(xi)
    value = w.A @ xi
    missed = np.maximum(w.row_lower - value, value - w.row_upper) - ANSWER_CHECK * size
    outside = np.maximum(w.lower - xi, xi - w.upper) - ANSWER_CHECK * (1.0 + np.abs(xi))
    if (missed > 0).any() or (outside > 0).any() or not np.isfinite(xi).all():
        where = (
            f'row {arrays.row_keys[int(np.argmax(missed))]!r}'
            if (missed > 0).any()
            else f'unknown {arrays.keys[int(np.argmax(outside))]!r}'
        )
        return SolveFailure(NUMERICAL, 'the end check', f'the answer misses {where}', {'where': where})
    return None
