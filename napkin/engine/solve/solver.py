"""The selection order of a declared solver, and of local sharing (`network.Instant._general`), on
a fresh HiGHS instance for each solve (spec: "Solver and execution contract"):

1. the hard constraints: the bounds and rows of the problem;
2. the written objectives in order, each attained optimum kept (`ranked`);
3. fair sharing of the claims, one priority tier after another, each held claim at its level, or
   where the later ranks have no answer so, HIGHS_FEASIBILITY below it (`fair`, the repair);
4. the flows nearest their targets, then, with the flows fixed, the other unknowns nearest their
   references (`distance`).

A `Solver` belongs to one run of the engine, never to a compiled plan: the engine makes one for each
declared solver of a run. Each `solve` takes the whole problem of the moment and makes its HiGHS
instance fresh from it (`kept.Kept`), in the order of the problem. The one state of a solver between
two solves is data: the basis of its last answer, the status of each column and row by the key of its
unknown or row (`Basis`). The next solve starts from it, where the keys stay; what joined starts on a
bound (a column) or basic (a row). So an answer follows from the problem and that basis alone, and a
checkpoint that holds the basis resumes the solver as it was (`timeline/saved.py`).

The answer is checked before it is given: each kept optimum, each fair level (each claim's served
fraction against it), and every bound and row of the problem. A solve that cannot give the answer,
after the repair of its levels, raises a `SolveFailure` by name and never gives another answer in
its place. The answer keeps these checks (`Answer.admits`): a change that a caller makes to it
afterwards, such as the engine's polish onto the bounds and rows that it holds, replaces it only if
the change passes them too and is no worse than the answer on any rank of the selection order, the
last included: each written objective, each claim's served fraction, and each stage of the distance
to the targets (the flows, then the other unknowns). The answer of the distance step is unique
(spec: "this selects a unique published answer"), so a change may move a coordinate within the
precision to which the end checks hold it, ANSWER_CHECK times one plus its size over its scale, and
no more where that takes the stage farther from its targets: the solver's answer (1, 0) of two pipes
that carry 1, the first asking 1 and the second idle, never gives way to (0, 1).

Reproducibility (the owner's rule): the same run, with the same code, configuration, seed and
thread settings on one machine, gives the same answers bit for bit, which one `Solver` for each run
and no state outside it ensure. Anything else agrees within the tolerances of the steps, not bit
for bit: a sample alone and in a batch, a solver with another basis to start from, another platform.
A threshold at a tolerance boundary can fire differently there: a dual against RANKED_DUAL or
FAIR_DUAL, t* against FAIR_FULL, a miss against HIGHS_MISS, a residual against the stall rule
(`distance`); the work then differs, the answers agree within the tolerances, and a solve near a
budget can pass in one setting and stop by name in another.
"""

from __future__ import annotations

import math

import numpy as np

from ...program.config import Budgets
from ..numerics import ANSWER_CHECK, ANSWER_ROUNDOFF, HIGHS_FEASIBILITY
from . import distance, fair, ranked
from .failures import DISTANCE_BUDGET, INFEASIBLE, NUMERICAL, SolveFailure
from .kept import AT_LOWER, AT_UPPER, AT_ZERO, BASIC, Kept, _resting
from .problem import FLOW, OTHER
from .scaled import Scaled

# The statuses of a basis as data (`Basis`): numbers of `HighsBasisStatus`.
BASIC_STATUS, LOWER_STATUS, UPPER_STATUS, ZERO_STATUS = int(BASIC), int(AT_LOWER), int(AT_UPPER), int(AT_ZERO)


class Answer:
    """The answer of one solve: the value of each unknown in author units and in the order of the
    problem, and each claim's fair level (its served fraction, at most one)."""

    def __init__(self, keys, x, levels, checks=None):
        self.keys, self.x, self.levels = keys, x, levels
        self._at = {key: i for i, key in enumerate(keys)}
        self._checks = checks

    def __getitem__(self, key):
        return float(self.x[self._at[key]])

    def admits(self, x, within=ANSWER_CHECK):
        """Whether `x` (author units, in the order of the problem) may take this answer's place: it
        passes the end checks that this answer passed, each to its tolerance (each kept optimum,
        `HIGHS_FEASIBILITY`; each claim's served fraction against its fair level, `ANSWER_CHECK`;
        every row and bound, `within`), preserves every exactly idle flow and changes each other flow
        within its own coordinate's precision, and is no worse than this answer on any rank: no
        objective higher by more than HIGHS_FEASIBILITY of the size of its terms at the two answers,
        no claim served a smaller fraction by more than ANSWER_CHECK, and no stage of the distance
        farther from its targets than what its roundings may add (`farther`). The optimum is kept to
        HIGHS_FEASIBILITY of a reference scale, so the second check is what keeps a value far below
        one: a delivery of 5e-8 L/h that meets a request is no rounding of zero, whatever a change of
        it does to the optimum's tolerance. `within` is ANSWER_CHECK for a declared solver, and
        SHARING_ROW for local sharing, whose rows hold to it (`network.Instant._general`)."""
        return self._checks(np.asarray(x, dtype=float), self.x, within) is None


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
        column rests on a bound (`kept._resting`), and another row is basic. HiGHS mends a basis whose
        count of basic statuses is not the count of rows (an alien basis, `kept.Kept`)."""
        columns = [
            _kept(self.columns.get(key), low, high)
            for key, low, high in zip(w.arrays.keys, w.lower.tolist(), w.upper.tolist())
        ]
        rows = [
            _kept(self.rows.get(key, BASIC_STATUS), low, high)
            for key, low, high in zip(w.arrays.row_keys, w.row_lower.tolist(), w.row_upper.tolist())
        ]
        return columns, rows


def _kept(status, lower, upper):
    """A status that a column or a row keeps, where its bounds still allow it, else the status of a
    variable that rests (`kept._resting`)."""
    if (
        status == BASIC_STATUS
        or (status == LOWER_STATUS and math.isfinite(lower))
        or (status == UPPER_STATUS and math.isfinite(upper))
        or (status == ZERO_STATUS and not math.isfinite(lower) and not math.isfinite(upper))
    ):
        return status
    return int(_resting(lower, upper))


class Solver:
    """The selection order for one run, on a fresh HiGHS instance for each solve (see the module
    text), within the budgets of the run's configuration (`Budgets`; the defaults when none is given)."""

    def __init__(self, budgets=None):
        self.budgets = budgets or Budgets()
        self.basis = None  # the `Basis` of the last solve that answered: where the next one starts

    def solve(self, problem):
        """The answer of the selection order for `problem` (a `Problem`)."""
        arrays = problem.arrays()
        _check_hard(arrays)
        w = Scaled(arrays)
        if not arrays.m and _fully_served_targets(arrays, w):
            return _answer(arrays, w, arrays.target.copy(), (), np.ones(len(arrays.request)))
        start = None if self.basis is None else self.basis.on(w)
        face = ranked.Face(w)
        try:
            answer, basis = self._ranks(arrays, w, start, face, 0.0)
        except SolveFailure as failure:
            if not face.held or failure.name not in (NUMERICAL, DISTANCE_BUDGET):
                raise
            # The later ranks found no answer on the levels held exactly (a program with none, a
            # distance step that did not meet the rows, an end check): a level is only as exact as its
            # program, so the solve runs once more with each held HIGHS_FEASIBILITY below it (`fair`).
            answer, basis = self._ranks(arrays, w, start, ranked.Face(w), HIGHS_FEASIBILITY)
        self.basis = basis
        return answer

    def _ranks(self, arrays, w, start, face, room):
        """Ranks 2 to 4 on a fresh instance of the problem that starts from the basis `start`, on the
        face `face`, with each claim that fair sharing holds `room` below its level (`fair.share`):
        the checked answer, and the basis of the problem's own program after its written objectives,
        which the next solve starts from."""
        kept = Kept(w.A, w.row_lower, w.row_upper, w.lower, w.upper, start)
        optima = ranked.optimize(kept, face, w)
        basis = Basis.of(arrays, kept.basis())
        levels = fair.share(kept, face, w, self.budgets, room)
        xi = distance.select(face, w, self.budgets)
        return _answer(arrays, w, arrays.positive_parts(w.author(xi)), optima, levels), basis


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


def _answer(arrays, w, x, optima, levels):
    """The checked answer in author units and in the order of the problem; `optima` are the kept
    optima of the written objectives, in working units."""
    checks = _end_checks(arrays, w, optima, levels)
    failure = checks(x)
    if failure is not None:
        raise failure
    return Answer(arrays.keys, x, levels, checks)


def _end_checks(arrays, w, optima, levels):
    """The end checks of a solve, as a function check(x, replaced=None, within=ANSWER_CHECK) of an
    answer x (author units, in the order of the problem) that gives the `SolveFailure` of the first
    check that x fails, or None: each kept optimum (`ranked.lost`), each claim's served fraction
    against its fair level, and every row and bound, in working units, each to its tolerance
    (`within` for the rows and the bounds); and, for an x that would replace the answer
    `replaced`, every rank against that answer's, in the order of the selection order: each
    objective, each claim's served fraction, and each stage of the distance (`farther`,
    `Answer.admits`)."""

    def check(x, replaced=None, within=ANSWER_CHECK):
        xi = x / w.scale
        lost = ranked.lost(w, optima, xi)
        if lost:
            k, value, best = lost[0]
            return SolveFailure(
                NUMERICAL,
                f'objective {k}',
                f'the answer reads {value:.9g} against the optimum {best:.9g}',
                {'lost': lost},
            )
        before = None if replaced is None else replaced / w.scale
        if before is not None:
            for k, cost in enumerate(w.costs):
                size = np.abs(cost) @ (np.abs(before) + np.abs(xi))
                if cost @ xi > cost @ before + HIGHS_FEASIBILITY * size + ANSWER_ROUNDOFF * (
                    np.abs(cost).sum() + size
                ):
                    return SolveFailure(
                        NUMERICAL,
                        f'objective {k + 1}',
                        f"a change reads {cost @ xi:.9g} against the answer's {cost @ before:.9g}",
                        {'objective': k + 1},
                    )
        if len(levels):
            # A served fraction counts from zero (`fair.py`): a route's claim against its request.
            served = np.maximum(w.F @ xi, 0.0)
            floor = np.minimum(levels, 1.0)
            if before is not None:
                floor = np.maximum(floor, np.clip(w.F @ before, 0.0, 1.0))
            short = np.flatnonzero(served < floor - ANSWER_CHECK * (1.0 + abs(w.F) @ np.abs(xi)))
            if len(short):
                i = int(short[0])
                return SolveFailure(
                    NUMERICAL,
                    f'fair sharing, tier {int(w.tier[i])}',
                    f'claim {i} is served {served[i]:.9g} against its level {levels[i]:.9g}',
                    {'claim': i},
                )
        if before is not None:
            for kind, what in ((FLOW, 'the flows'), (OTHER, 'the others')):
                stage = w.kind == kind
                if not stage.any():
                    continue
                current, previous, target = xi[stage], before[stage], w.target[stage]
                if kind == OTHER:
                    metric = w.metric_scale[stage] / w.scale[stage]
                    current, previous, target = current / metric, previous / metric, target / metric
                # A rounding moves a coordinate within the precision to which the end checks hold it.
                precision = ANSWER_CHECK * (1.0 + np.abs(previous))
                if kind == FLOW and not rate_rounding(current, previous, precision):
                    return SolveFailure(NUMERICAL, 'flow publication', 'a rounding changed a selected flow')
                worse = farther(current, previous, target, precision)
                if worse > 0:
                    return SolveFailure(
                        NUMERICAL,
                        f'distance of {what}',
                        f'a change is farther from the targets than the answer, by {worse:.3g} in the '
                        'sum of squared deviations over the reference scales',
                        {'farther': worse},
                    )
        size = 1.0 + abs(w.A) @ np.abs(xi)
        value = w.A @ xi
        missed = np.maximum(w.row_lower - value, value - w.row_upper) - within * size
        outside = np.maximum(w.lower - xi, xi - w.upper) - within * (1.0 + np.abs(xi))
        if (missed > 0).any() or (outside > 0).any() or not np.isfinite(xi).all():
            where = (
                f'row {arrays.row_keys[int(np.argmax(missed))]!r}'
                if (missed > 0).any()
                else f'unknown {arrays.keys[int(np.argmax(outside))]!r}'
            )
            return SolveFailure(NUMERICAL, 'the end check', f'the answer misses {where}', {'where': where})
        return None

    return check


def farther(x, before, target, precision):
    """How much farther from its targets a change `x` of the answer `before` takes one stage of the
    distance, the last rank of a selection order: its sum of squared deviations less the answer's,
    less what its roundings add, a rounding being a coordinate that moved by at most its `precision`
    (the precision to which the answer's checks hold it), and less the roundoff of the sums. Above
    zero, the change is worse on that rank: what moved by more than a rounding took the stage farther
    from its targets. Roundings are allowed whatever they add, so a polish that puts a claim exactly
    on its request passes, and so a delivery moved from one pipe to another does not hide in a stage
    whose other deviations are large. It is the rule of every change of an answer after its selection
    order, a declared solver's or local sharing's (`Answer.admits`, in working units: each coordinate
    over its scale)."""
    # Subtract the squares algebraically. Coordinates that did not move contribute neither a
    # change nor roundoff, even when they missed a very large target.
    difference = x - before
    change = difference * ((x - target) + (before - target))
    rounding = np.abs(difference) <= precision
    allowed = float(np.maximum(change[rounding], 0.0).sum()) + ANSWER_ROUNDOFF * float(np.abs(change).sum())
    return float(change.sum()) - allowed


def rate_rounding(x, before, precision):
    """Each correction fits the selected coordinate's own precision, and an idle rate stays zero."""
    return np.all((before != 0) | (x == 0)) and np.all(np.abs(x - before) <= precision)
