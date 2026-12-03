"""The selection order of local sharing on one coupled part of a network, in floats.

Outside a declared solver, the unknowns of a coupled part (`network.py`: the rate of a directed flow,
the signed rate of a reversible route, the served fraction of a flow with legs) follow the spec's
selection order with no objective (spec, "Local allocation"; the oracle's `tests/reference/order.py`):

1. the hard rows: each unknown within its bounds, and each row `a.x <= b` or `a.x == b` (the
   capacity of an endpoint, the row of a store that rests on a bound). A row can also hold positive
   parts, `a.x + sum(max(s * x_j, 0)) <= b` (`Rows.convex`): the capacity of an endpoint that a leg
   of a route meets, which carries the positive part of the route's rate in its direction;
2. fair sharing, tier by tier: the smallest served fraction of the claims of a tier is made as large
   as it can be, then the next. A claim is (a, request): its served fraction is a.x / request,
   counted up to one. A claim that cannot rise above its level while the others keep theirs is held
   there by an equality; a claim served in full keeps the lower bound `a.x >= request`, so that a
   later tier can still raise its rate (a request is soft, D15);
3. the preferred routes of each aggregate request, in order: as much of its amount on them as can be;
4. the unknowns nearest their targets (a rate's request, a fraction's one): the least squared
   distance.

Ranks 2 and 3 are linear programs of HiGHS (`continuous/highs.py`); a positive part takes one more
unknown of the program, at least the part and zero. HiGHS holds each row to an absolute tolerance,
drops a coefficient of 1e-9 or less without a word, and refuses one of 1e15 or more (`highs.SMALLEST`,
`highs.LARGEST`). So a program reads each unknown in its own unit, the scale that it has in the part
(`_units`: a rate's target, raised to what the rows that it meets can ask it to carry, within its
bounds; a served fraction's one), and each hard row over its largest term (a bound is no term): a
coefficient is its term's share of its row, and the tolerance is relative to the row. The row of a
claim is written in served fractions, a.x / request, so that the tolerance is relative to what it
asks. A claim of `highs.SMALLEST` (1e-9) or less of the largest term that it meets (of the rows of
its unknowns at their targets, or of its own row) is none of ranks 2 and 3: HiGHS cannot find its
served fraction to its own precision (it answers such programs "unknown"), and its unknowns keep
their targets in rank 4, so it gets what the others leave, within 1e-9 of what it meets
(docs/design/decisions.md, change 35). Each other claim is known to the roundoff of what it meets
over its request (`ROUNDOFF`, TIGHT at least): it rises above a level, or is served at all, only by
more (`_share`). So no coefficient of a claim reaches 1 / highs.SMALLEST, and a program that HiGHS
would still not read as it is written stops the run by name (`_check`). A level is the optimum value of its program, which no
point of it lies past. That optimum is only as exact as the tolerance: a claim that the hard rows
serve to 1 - 1e-7 can come back served in full, and the row of its level then lies past the hard
rows. So each reader of the
levels holds them exactly first, and where that gives no answer, the levels move out by the least
part of HiGHS's tolerance on them that gives one, and the hard rows still hold exactly
(`_least_room`). The readers are each later program of ranks 2 and 3 (`_program`; HiGHS can find no
answer where a level lies past the hard rows by less than its tolerance, though it found an answer
there before) and rank 4 (`_loosened`). The levels are the rows after `Rows.hard`.

Rank 4 is the projection of the targets onto the rows that the earlier ranks leave. From the point of
the last program, where that point holds every row, by the primal active-set method: where the point
is the answer it stays as it is, with the numbers of its vertex (an event time that follows from the
rates is then exact). Otherwise (a row of a program holds only to HiGHS's tolerance, and the primal
method can keep that or cycle at a degenerate vertex), or where the primal method does not settle,
by the dual active-set method of Goldfarb and Idnani: it starts from the targets, needs no feasible
point, adds the row that the point breaks most, each row held to the size of its own terms, and ends
in a finite number of steps, exact but for roundoff. A row with positive parts joins it through its
linear piece at the point. A part that does not settle stops the run (`SimulationError`) and never
gets another answer.

What follows rank 4 changes the answer only by roundoff: an unknown within it of zero or of a bound
is put there, and the point then exactly on the rows that it holds by the other unknowns (`_exact`):
an unknown at zero or at a bound stays there, so a junction that a route at zero meets balances
exactly. Each change is a
candidate that takes the answer's place only where it is no worse on any rank, the last included, as
a change of a declared solver's answer (`_kept`; `solve.Answer.admits`): it holds every row as the
answer does, serves each claim no less, and is no farther from the targets but by its roundings. So
a small delivery in a large part is never taken for roundoff, and no delivery moves onto a flow that
does not ask for it.
"""

from __future__ import annotations

import math

import numpy as np

from ...core.units import rational
from ..continuous import highs
from ..departure import SUM_ERROR
from ..failures import SimulationError
from ..solve.solver import farther, rate_rounding

ROUNDOFF = SUM_ERROR  # the roundoff of a row, as a part of its largest term (of a sum: `departure`)
TIGHT = 1e-9  # a claim can rise above its level only by more than this part of it (the oracle's)
FEASIBLE = 1e-9  # a row holds to this part of the size of its terms
BREAKS = 1e-12  # rank 4 takes a row that the point breaks by more than this part of its terms
NOISE = 1e-2  # the roundoff of a term, as a part of BREAKS times the largest unknown of the part
STEPS = 50  # the most steps of rank 4, for each unknown and row of the part
ROOM = 1024  # a level moves out by at most this many times HiGHS's tolerance on it (`_least_room`)
HALVINGS = 40  # the halvings of the room that a level takes, down to the least


class Rows:
    """The hard rows of a part over its n unknowns: `a.x <= b` (`upper`), `a.x == b` (`equal`), and
    `a.x + sum(max(s * x_j, 0) for j, s in parts) <= b` (`convex`). Ranks 2 and 3 add the rows of
    their levels after the hard rows: `hard` counts the hard rows of `upper` and of `equal` (None:
    every row is hard)."""

    def __init__(self, n):
        self.n, self.upper, self.equal, self.convex = n, [], [], []
        self.hard = None

    def levels(self):
        """The rows of the levels of ranks 2 and 3, each as `a.x <= b`: an equality as its two sides."""
        if self.hard is None:
            return []
        upper, equal = self.hard
        return self.upper[upper:] + [side for a, b in self.equal[equal:] for side in ((a, b), (-a, -b))]

    def without_levels(self):
        """The hard rows alone."""
        if self.hard is None:
            return self
        upper, equal = self.hard
        found = Rows(self.n)
        found.upper, found.equal, found.convex = self.upper[:upper], self.equal[:equal], self.convex
        return found

    def at_most(self, a, b):
        self.upper.append((np.asarray(a, dtype=float), float(b)))

    def at_least(self, a, b):
        self.upper.append((-np.asarray(a, dtype=float), -float(b)))

    def equal_to(self, a, b):
        self.equal.append((np.asarray(a, dtype=float), float(b)))

    def with_parts(self, a, parts, b):
        """`a.x` plus the positive part of `s * x_j` for each (j, s) of `parts`, at most b."""
        self.convex.append((np.asarray(a, dtype=float), tuple(parts), float(b)))


def _least_room(levels, attempt):
    """The answer of `attempt` (None where it has none) with the rows `levels`, each `a.x <= b` in the
    units of the programs, moved out by the least multiple, the same for every row, of HiGHS's
    tolerance on it (`highs.FEASIBILITY` on the row and on each unknown that it reads): doubled up to
    `ROOM` times, then halved down to it. None where `ROOM` times gives no answer: that is no error of
    HiGHS. A level is the optimum of a program of HiGHS, which holds each row and bound only to its
    tolerance: a claim that the hard rows serve to 1 - 1e-7 can come back served in full, and the
    errors of several levels add up. No more room than the least: rank 4 would use it (an inflow
    pulled toward a smaller request of its own), and a later level would rise into it."""
    allowance = [highs.FEASIBILITY * (1.0 + float(np.abs(a).sum())) for a, _ in levels]

    def moved(share):
        return attempt([(a, b + share * room) for (a, b), room in zip(levels, allowance)])

    low, high = 0.0, 1.0
    found = moved(high)
    while found is None and high < ROOM:
        low, high = high, 2 * high
        found = moved(high)
    if found is None:
        return None
    for _ in range(HALVINGS):
        middle = (low + high) / 2
        tried = moved(middle)
        if tried is None:
            low = middle
        else:
            high, found = middle, tried
    return found


def _program(rows, limits, cost, upper=(), equal=(), held=()):
    """Minimize cost.z over z: the unknowns of the part, then any unknowns of this program alone,
    within `limits`; `upper` and `equal` are rows over the whole of z, and `held` rows `a.x <= b`
    that hold levels, as the rows of `rows.levels()` do. Each positive part of a row of `rows.convex`
    takes one more unknown, at least the part and zero; the result leaves them out.

    The levels are only as exact as HiGHS, which found them, and HiGHS can find no answer where a
    level lies past the hard rows by less than its tolerance. Then the levels move out by the least
    part of that tolerance that gives an answer (`_least_room`), and the hard rows hold as they are.
    A result with no answer and levels says so (`levels`)."""
    found = _solved(rows, limits, cost, [*upper, *held], equal)
    if found.success or getattr(found, 'status', None) != 2:
        return found
    levels = rows.levels() + list(held)
    if not levels:
        return found
    hard = rows.without_levels()

    def attempt(moved):
        tried = _solved(hard, limits, cost, [*upper, *moved], equal)
        return tried if tried.success else None

    moved = _least_room(levels, attempt)
    if moved is None:
        found.levels = True
        return found
    return moved


def _solved(rows, limits, cost, upper, equal):
    """The program of `_program` with each row as it is."""
    width = len(cost)
    extra = sum(len(parts) for _, parts, _ in rows.convex)
    total = width + extra

    def wide(a):
        return np.concatenate([a, np.zeros(total - len(a))])

    a_ub = [wide(a) for a, _ in rows.upper] + [wide(a) for a, _ in upper]
    b_ub = [b for _, b in rows.upper] + [b for _, b in upper]
    column = width
    for a, parts, b in rows.convex:
        row = wide(a)
        for j, sign in parts:
            part = np.zeros(total)
            part[j], part[column] = sign, -1.0
            a_ub.append(part)  # s * x_j <= u
            b_ub.append(0.0)
            row[column] = 1.0
            column += 1
        a_ub.append(row)
        b_ub.append(b)
    a_eq = [wide(a) for a, _ in rows.equal] + [wide(a) for a, _ in equal]
    b_eq = [b for _, b in rows.equal] + [b for _, b in equal]
    a_ub = np.array(a_ub, dtype=float).reshape(len(a_ub), total)
    a_eq = np.array(a_eq, dtype=float).reshape(len(a_eq), total)
    _check(np.vstack([a_ub, a_eq]))
    found = highs.solve(
        np.concatenate([np.asarray(cost, dtype=float), np.zeros(extra)]),
        a_ub,
        np.array(b_ub, dtype=float),
        a_eq if len(a_eq) else None,
        np.array(b_eq, dtype=float) if b_eq else None,
        [*limits, *[(0.0, math.inf)] * extra],
    )
    if found.success:
        found.x = found.x[:width]
    return found


def _check(matrix):
    """Stop the run where HiGHS would not solve the program as it is written: a coefficient that it
    refuses (`highs.LARGEST` or more: it would report the program as one with no answer), or one
    that it drops (`highs.SMALLEST` or less) whose term is more than the roundoff of its row
    (`ROUNDOFF` of the row's largest term): the answer would leave that term out without a word. The
    units of the programs keep every unknown at about one, so a coefficient is the size of its term
    (`select`)."""
    size = np.abs(matrix)
    largest = float(size.max(initial=0.0))
    if largest >= highs.LARGEST:
        raise SimulationError(
            f'local sharing: a program with a coefficient of {largest:g}, which HiGHS refuses '
            f'(from {highs.LARGEST:g})',
            kind='sharing_scale',
        )
    dropped = (size > 0) & (size <= highs.SMALLEST)
    if dropped.any():
        size, dropped = size[dropped.any(axis=1)], dropped[dropped.any(axis=1)]
        share = size.max(axis=1, where=dropped, initial=0.0) / size.max(axis=1)
        if share.max() > ROUNDOFF:
            raise SimulationError(
                f'local sharing: a program with a term of {float(share.max()):g} of its row, which '
                f'HiGHS drops (from {highs.SMALLEST:g} down)',
                kind='sharing_scale',
            )


def _failed(result, what):
    status = getattr(result, 'status', None)
    if status == 2 and getattr(result, 'levels', False):
        reason = 'the hard rows and the levels before it have no answer'
    elif status == 2:
        reason = 'the hard rows have no answer'
    else:
        reason = getattr(result, 'message', 'no optimum')
    raise SimulationError(f'local sharing: {what}: {reason}', kind='sharing_failed')


def _share(rows, limits, claims):
    """Rank 2 for the claims of one tier, each (f, tolerance) in the units of the programs: f.z is
    its served fraction, known to `tolerance` (`select`). Their rows are added to `rows`.

    A served fraction counts from zero (spec, "Selection order"): a route's claim is its signed rate
    in the direction of its request, below zero where it carries against it, and its fraction is
    then zero, the rate of its leg in that direction. So where the smallest fraction is zero, a claim
    that no point serves is held at zero and nothing more, and a route may carry against its request
    to make room for another one; where every claim left can be served alone, but not all of them
    together, the tier is shared on their signed fractions, as before (the oracle's
    `order._maxmin`). A claim is served at all, or rises above a level, only by more than its
    tolerance."""
    n = rows.n
    pending = [f for f, _ in claims]
    tolerance = {id(f): known for f, known in claims}
    while pending:
        cost = np.zeros(n + 1)
        cost[-1] = -1.0
        floor = [(np.concatenate([-f, [1.0]]), 0.0) for f in pending]
        found = _program(rows, [*limits, (-math.inf, 1.0)], cost, floor)
        if not found.success:
            _failed(found, 'the fair level of a tier')
        # The level is the optimum of the program: its value, which no point of it can lie past.
        level = min(1.0, -float(found.fun))
        if level >= 1.0 - 1e-12:
            for f in pending:
                rows.at_least(f, 1.0)
            return
        if level <= TIGHT:
            # The smallest fraction is zero: the claims that no point serves are held there.
            unserved = []
            for f in pending:
                found = _program(rows, limits, -f, [])
                if getattr(found, 'status', 0) != 3 and found.success and -found.fun <= tolerance[id(f)]:
                    unserved.append(f)
            if unserved:
                for f in unserved:
                    rows.at_most(f, 0.0)
                pending = [f for f in pending if not any(f is g for g in unserved)]
                continue
        hold = [(-f, -level) for f in pending]
        still = []
        for f in pending:
            # Can this claim rise above the level while every pending claim keeps it?
            found = _program(rows, limits, -f, held=hold)
            if getattr(found, 'status', 0) == 3:
                still.append(f)
                continue
            if not found.success:
                _failed(found, 'a claim at its fair level')
            if -found.fun > level + tolerance[id(f)]:
                still.append(f)
            else:
                rows.equal_to(f, level)
        if len(still) == len(pending):
            raise SimulationError(
                'local sharing: fair sharing made no progress in a tier', kind='sharing_failed'
            )
        pending = still


def _loosened(rows, scaled, units, lower, upper, target, start, size):
    """Rank 4 where the levels of ranks 2 and 3 (`scaled.levels()`) and the hard rows have no exact
    answer together: as (its rows, its answer). The levels move out by the least part of HiGHS's
    tolerance (`_least_room`) with which rank 4 has an answer that holds the hard rows to `BREAKS`
    (as exactly as rank 4 adds a row, not only to `FEASIBLE`), so it starts from the point of the
    programs only where that point holds every row to `BREAKS` too (`nearest`)."""
    levels = scaled.levels()
    hard = _plain(rows, lower, upper)

    def attempt(moved):
        final = Rows(rows.n)
        final.upper = rows.upper + [(f / units, b) for f, b in moved]
        final.equal, final.convex = rows.equal, rows.convex
        try:
            found = nearest(final, lower, upper, target, start, size, BREAKS)
        except SimulationError:
            return None
        return (final, found) if _holds(rows, hard, found, target, BREAKS) else None

    found = _least_room(levels, attempt)
    if found is None:
        raise SimulationError(
            'local sharing: the rows of the nearest rates have no answer', kind='sharing_failed'
        )
    # Each moved row back to where the answer holds it, so that the rows that follow it (`_exact`,
    # `_kept`) agree with the hard rows.
    _, x = found
    tight = Rows(rows.n)
    tight.upper = rows.upper + [(f / units, max(b, float(f / units @ x))) for f, b in levels]
    tight.equal, tight.convex = rows.equal, rows.convex
    return tight, x


def _prefer(rows, limits, share):
    """Rank 3 for one preferred route: as much of its amount on it as can be, where share.z is the
    part of the amount on the route in the units of the programs (`select`)."""
    n = rows.n
    cost = np.zeros(n + 1)
    cost[-1] = -1.0
    found = _program(rows, [*limits, (-math.inf, 1.0)], cost, [(np.concatenate([-share, [1.0]]), 0.0)])
    if not found.success:
        _failed(found, 'a preferred route')
    rows.at_least(share, min(1.0, -float(found.fun)))
    return found.x[:n]


def _plain(rows, lower, upper):
    """The rows of a part without positive parts, with the bounds of its unknowns, as (a, b,
    equality)."""
    n = rows.n
    eye = np.eye(n)
    plain = [(a, b, True) for a, b in rows.equal] + [(a, b, False) for a, b in rows.upper]
    plain += [(eye[j], float(upper[j]), False) for j in range(n) if math.isfinite(upper[j])]
    plain += [(-eye[j], -float(lower[j]), False) for j in range(n) if math.isfinite(lower[j])]
    return plain


def _size(a, b, x, target):
    """The size of the terms of a row at x, and of the roundoff that the largest unknown leaves in
    each of its terms: a row of small unknowns is held to its own size, down to that."""
    scale = max(float(np.abs(x).max(initial=0.0)), float(np.abs(target).max(initial=0.0)))
    return abs(b) + np.abs(a) @ (np.abs(x) + np.abs(target)) + NOISE * float(np.abs(a).sum()) * scale


def _holds(rows, plain, x, target, within=FEASIBLE):
    """Whether x holds every row of a part, each to `within` (`FEASIBLE`) of its size."""
    for a, b, is_equal in plain:
        gap = a @ x - b
        if (abs(gap) if is_equal else gap) > within * _size(a, b, x, target):
            return False
    for a, parts, b in rows.convex:
        gap = a @ x + sum(max(sign * x[j], 0.0) for j, sign in parts) - b
        if gap > within * (_size(a, b, x, target) + sum(abs(x[j]) for j, _ in parts)):
            return False
    return True


def nearest(rows, lower, upper, target, start, size, within=FEASIBLE):
    """Rank 4: the point of the rows and bounds nearest `target`. From the point `start` of the
    linear programs, when it holds every row to `within` of its size (as exactly as the caller needs
    the answer: the primal method can keep the point) and no row has positive parts, by the primal
    active-set method, in units of the part's `size` (its tolerances are absolute): where that
    point is the answer it stays as it is, with the numbers of its vertex. Otherwise, or where the
    primal method does not settle, by the dual method, which needs no feasible start (see the
    module)."""
    target = np.asarray(target, dtype=float)
    plain = _plain(rows, lower, upper)
    start = np.clip(np.asarray(start, dtype=float), lower, upper)
    if not rows.convex and _holds(rows, plain, start, target, within):
        # The same distance in any unit of all the unknowns: the rows scale with them.
        scaled = Rows(rows.n)
        scaled.upper = [(a, b / size) for a, b in rows.upper]
        scaled.equal = [(a, b / size) for a, b in rows.equal]
        try:
            return size * _primal(scaled, lower / size, upper / size, target / size, start / size)
        except SimulationError:
            pass
    return _dual(rows, plain, lower, upper, target)


def _primal(rows, lower, upper, target, start):
    """The primal active-set method from the feasible point `start`."""
    n = rows.n
    plain = [(a, b) for a, b, is_equal in _plain(rows, lower, upper) if not is_equal]
    G = np.array([a for a, _ in plain], dtype=float).reshape(len(plain), n)
    g = np.array([b for _, b in plain], dtype=float)
    E = np.array([a for a, _ in rows.equal], dtype=float).reshape(len(rows.equal), n)
    e = np.array([b for _, b in rows.equal], dtype=float)
    E, e = _independent(E, e)
    x = start
    size = 1.0 + np.abs(g) + np.abs(G) @ (np.abs(x) + np.abs(target))
    working = []
    for i in np.flatnonzero(g - G @ x <= FEASIBLE * size).tolist():
        trial = np.vstack([E, G[[*working, i]]])
        if np.linalg.matrix_rank(trial, tol=1e-12 * max(1.0, np.abs(trial).max())) == len(trial):
            working.append(i)
    scale = 1.0 + float(np.abs(target).max(initial=0.0)) + float(np.abs(x).max(initial=0.0))
    for _ in range(STEPS * (n + len(g) + 1)):
        A = np.vstack([E, G[working]])
        d = target - x
        if len(A):
            coefficients = np.linalg.lstsq(A.T, d, rcond=None)[0]
            p = d - A.T @ coefficients
        else:
            coefficients, p = np.zeros(0), d
        if np.abs(p).max(initial=0.0) <= 1e-13 * scale:
            multipliers = coefficients[len(E) :]
            if not len(multipliers) or multipliers.min() >= -1e-12 * scale:
                break
            working.pop(int(np.argmin(multipliers)))
            continue
        moved = G @ p
        slack = np.maximum(g - G @ x, 0.0)
        step, blocking = 1.0, None
        for i in np.flatnonzero(moved > 1e-15 * scale).tolist():
            if i not in working and slack[i] / moved[i] < step:
                step, blocking = slack[i] / moved[i], i
        x = x + step * p
        if blocking is not None:
            working.append(blocking)
    else:
        raise SimulationError(
            'local sharing: the rates nearest their requests did not settle', kind='sharing_failed'
        )
    x = np.clip(x, lower, upper)
    if not _holds(rows, _plain(rows, lower, upper), x, target):
        raise SimulationError(
            'local sharing: the rates nearest their requests break a hard row', kind='sharing_failed'
        )
    return x


def _independent(matrix, values):
    """The rows of `matrix` that add to the rank of those before them, with their values."""
    kept = []
    for i in range(len(matrix)):
        trial = matrix[[*kept, i]]
        if np.linalg.matrix_rank(trial, tol=1e-12 * max(1.0, np.abs(trial).max())) == len(kept) + 1:
            kept.append(i)
    return matrix[kept], values[kept]


def _dual(rows, plain, lower, upper, target):
    """The dual active-set method of Goldfarb and Idnani (see the module). The active rows are kept
    independent: a row in their span makes a dual step, which drops the row whose multiplier would
    turn negative first."""
    n = rows.n
    x = target.copy()
    normals, equal, multipliers = [], [], []  # the active rows

    def size(a, b):
        return _size(a, b, x, target)

    def broken():
        """The row that x breaks most, by its distance, as (a, b, equality), or None."""
        worst, found = 0.0, None
        for a, b, is_equal in plain:
            # An equality that x breaks below is the row `-a.x <= -b`.
            sign = -1.0 if is_equal and a @ x < b else 1.0
            gap = sign * (a @ x - b)
            if gap > BREAKS * size(a, b):
                distance = gap / max(float(np.linalg.norm(a)), 1e-300)
                if distance > worst:
                    worst, found = distance, (sign * a, sign * b, is_equal)
        for a, parts, b in rows.convex:
            # The linear piece of the row at x: each part whose argument is positive there.
            piece = a.copy()
            for j, sign in parts:
                if sign * x[j] > 0:
                    piece[j] += sign
            gap = piece @ x - b
            if gap > BREAKS * size(piece, b):
                distance = gap / max(float(np.linalg.norm(piece)), 1e-300)
                if distance > worst:
                    worst, found = distance, (piece, b, False)
        return found

    for _ in range(STEPS * (n + len(plain) + len(rows.convex) + 1)):
        chosen = broken()
        if chosen is None:
            break
        a, b, is_equal = chosen
        added = 0.0  # the multiplier of the chosen row
        while True:
            if normals:
                matrix = np.array(normals).T
                r = np.linalg.lstsq(matrix, a, rcond=None)[0]
                z = matrix @ r - a  # the step of x: minus the part of a outside the active rows
            else:
                r, z = np.zeros(0), -a
            # The longest step before the multiplier of an active row turns negative.
            partial, leaving = math.inf, None
            largest = float(np.abs(r).max(initial=0.0))
            for k, (value, is_eq) in enumerate(zip(multipliers, equal)):
                if not is_eq and r[k] > 1e-12 * largest and value / r[k] < partial:
                    partial, leaving = value / r[k], k
            # The chosen row is in the span of the active rows when the step of x is no step.
            room = float(z @ z)
            gap = a @ x - b
            full = gap / room if room > 1e-20 * float(a @ a) else math.inf
            if math.isinf(full) and math.isinf(partial):
                raise SimulationError(
                    'local sharing: the rows of the nearest rates have no answer', kind='sharing_failed'
                )
            step = min(full, partial)
            if not math.isinf(full):
                x = x + step * z
            multipliers = [value - step * r[k] for k, value in enumerate(multipliers)]
            added += step
            if step == full:
                normals.append(a)
                equal.append(is_equal)
                multipliers.append(added)
                break
            for found in (normals, equal, multipliers):
                found.pop(leaving)
    else:
        raise SimulationError(
            'local sharing: the rates nearest their requests did not settle', kind='sharing_failed'
        )
    x = np.clip(x, lower, upper)
    if not _holds(rows, plain, x, target):
        raise SimulationError(
            'local sharing: the rates nearest their requests break a hard row', kind='sharing_failed'
        )
    return x


def size_of(rows, upper, tiers, prefs, target):
    """The size of a part: its largest request or preferred amount, else its largest finite capacity
    or row, else one. It is the unit of an unknown that has no scale of its own (`_units`); a number at
    or below the smallest normal float sizes nothing (`network.TINY`)."""
    tiny = float(np.finfo(float).tiny)
    asked = [abs(float(r)) for claims in tiers for _, r in claims]
    asked += [abs(float(amount)) for _, amount in prefs]
    asked += np.abs(np.asarray(target, dtype=float)).tolist()
    found = max(asked, default=0.0)
    if found > tiny:
        return found
    limits = [float(c) for c in np.asarray(upper, dtype=float) if math.isfinite(c)]
    limits += [abs(b) for _, b in (*rows.upper, *rows.equal)]
    limits += [abs(b) for _, _, b in rows.convex]
    found = max(limits, default=0.0)
    return found if found > tiny else 1.0


def _serves_in_full(rows, lower, upper, tiers, target):
    """A feasible target serving every claim already attains every fair-sharing
    maximum and zero final distance. Check the filed numbers exactly, including
    positive-part capacities, before skipping the optimization."""
    if not (np.isfinite(target).all() and (lower <= target).all() and (target <= upper).all()):
        return False
    exact = list(map(rational, target))

    def total(a):
        return sum(rational(a[i]) * exact[i] for i in np.flatnonzero(a))

    return (
        all(total(a) >= rational(wanted) for tier in tiers for a, wanted in tier)
        and all(total(a) <= rational(b) for a, b in rows.upper)
        and all(total(a) == rational(b) for a, b in rows.equal)
        and all(
            total(a) + sum(max(0, rational(s) * exact[j]) for j, s in parts) <= rational(b)
            for a, parts, b in rows.convex
        )
    )


def _units(rows, lower, upper, target, fallback):
    """The unit of each unknown in the programs, its own scale, as (the units, the size of each term
    of each hard row over the unknowns, the scale of each hard row). A positive part is a term of its
    unknown, and a bound is no term. A row's scale is its largest term with each unknown at its
    target. An unknown's scale is its target (a target at or below the smallest normal float sizes
    nothing, as it is no claim: `network.TINY`), raised to the least scale of the rows that it meets,
    which can ask it to carry that much (a full store asks its outflow to make the room that its
    inflows claim), and within its bounds: a served fraction's is one. With none of these, its bound,
    else `fallback()`, the size of the part."""
    found = [np.abs(a) for a, _ in (*rows.upper, *rows.equal)]
    for a, parts, _ in rows.convex:
        found.append(np.abs(a))
        for j, sign in parts:
            found[-1][j] += abs(sign)
    terms = np.array(found).reshape(len(found), rows.n)
    tiny = float(np.finfo(float).tiny)
    own = np.where(np.abs(target) > tiny, np.abs(target), 0.0)
    scales = (terms * own).max(axis=1, initial=0.0)
    meets = (terms > 0) & (scales[:, None] > 0)
    reach = np.divide(scales[:, None], terms, out=np.full(terms.shape, np.inf), where=meets)
    reach = reach.min(axis=0, initial=np.inf)
    units = np.maximum(own, np.where(np.isfinite(reach), reach, 0.0))
    span = np.maximum(*(np.where(np.isfinite(side), np.abs(side), 0.0) for side in (lower, upper)))
    units = np.where(span > 0, np.minimum(units, span), units)
    if (units <= tiny).any():
        units = np.where(units > tiny, units, np.where(span > tiny, span, fallback()))
    return units, terms, scales


def select(rows, lower, upper, tiers, prefs, target, own_scales=1.0, measure=None):
    """The unknowns of one coupled part: `rows` (`Rows`, in the units of the rates), the bounds of
    each unknown (-inf and inf for none), the tiers of claims in order (each a list of (a,
    request)), the preferred routes in order (each (a, amount)) and the target of each unknown
    (rank 4).

    The programs of ranks 2 and 3 read each unknown in its own unit (`_units`), each hard row over
    its largest term, and each claim in served fractions (see the module). The selection order gives
    the same answer in any unit (a served fraction is a ratio, and the rows scale with the rates), so
    the change is exact but for roundoff. Rank 4 is in the units of the rates, as the distance is: its
    tolerances are relative to each row."""
    n = rows.n
    lower, upper = np.asarray(lower, dtype=float), np.asarray(upper, dtype=float)
    target = np.asarray(target, dtype=float)
    if not prefs and _serves_in_full(rows, lower, upper, tiers, target):
        if measure is not None:
            measure(target, target)
        return target.copy()
    units, terms, scales = _units(
        rows, lower, upper, target, lambda: size_of(rows, upper, tiers, prefs, target)
    )
    size = float(units.max(initial=1.0))

    def resolution(a, request):
        """A claim's request over the largest term that it meets: of the hard rows of its unknowns,
        at their targets, and of its own row, in the units of the programs."""
        a = np.abs(np.asarray(a, dtype=float))
        meets = (terms[:, a > 0] > 0).any(axis=1)
        return request / max(request, float((a * units).max()), float(scales[meets].max(initial=0.0)))

    def over(a, b, parts=None):
        """A hard row in the units of the programs, over its largest term. A bound that its terms
        cannot reach in any float that HiGHS holds is one that it reads as none (`highs.BOUNDLESS`)."""
        a, moved = a * units, tuple((j, s * units[j]) for j, s in parts or ())
        largest = max([float(np.abs(a).max(initial=0.0)), *(abs(s) for _, s in moved)])
        if largest > 0:
            b = float(np.clip(b / largest, -highs.BOUNDLESS, highs.BOUNDLESS))
            a, moved = a / largest, tuple((j, s / largest) for j, s in moved)
        return (a, b) if parts is None else (a, moved, b)

    # The programs read z = x / units.
    scaled = Rows(n)
    scaled.upper = [over(a, b) for a, b in rows.upper]
    scaled.equal = [over(a, b) for a, b in rows.equal]
    scaled.convex = [over(a, b, parts) for a, parts, b in rows.convex]
    limits = [(float(lo / u), float(hi / u)) for lo, hi, u in zip(lower, upper, units)]
    found = _program(scaled, limits, np.zeros(n))
    if not found.success:
        _failed(found, 'the hard rows')
    start = found.x
    # A claim or a preferred route of highs.SMALLEST or less of what it meets is none of ranks 2 and 3
    # (HiGHS cannot read its served fraction), and its unknowns keep their targets in rank 4; each
    # other claim is known to the roundoff of what it meets over its request.
    known = [[(np.asarray(a, dtype=float), r, resolution(a, r)) for a, r in claims] for claims in tiers]
    known = [[(a, r, q) for a, r, q in claims if q > highs.SMALLEST] for claims in known]
    prefs = [(np.asarray(a, dtype=float), amount) for a, amount in prefs if resolution(a, amount) > highs.SMALLEST]
    # The rows that ranks 2 and 3 add from here on hold their levels (`Rows.levels`).
    scaled.hard = made = len(scaled.upper), len(scaled.equal)
    for claims in known:
        _share(scaled, limits, [(a * units / r, max(TIGHT, ROUNDOFF / q)) for a, r, q in claims])
    for a, amount in prefs:
        start = _prefer(scaled, limits, a * units / amount)
    if tiers and not prefs:
        found = _program(scaled, limits, np.zeros(n))
        if not found.success:
            _failed(found, 'the rows of fair sharing')
        start = found.x
    # The rows of the ranks, back in the units of the rates: f.z = f.(x / units).
    final = Rows(n)
    final.upper = rows.upper + [(f / units, b) for f, b in scaled.upper[made[0] :]]
    final.equal = rows.equal + [(f / units, b) for f, b in scaled.equal[made[1] :]]
    final.convex = rows.convex
    try:
        found = nearest(final, lower, upper, target, start * units, size)
    except SimulationError:
        final, found = _loosened(rows, scaled, units, lower, upper, target, start * units, size)
    if not np.isfinite(found).all():
        raise SimulationError(
            'local sharing: the rates of a part are no finite numbers', kind='sharing_failed'
        )
    # The roundoff of the linear algebra is no rate: an unknown within it of zero or of a bound is
    # put there, so that a junction or a store at its bound is held exactly, and then on the rows
    # that it holds. Each is a candidate for the answer (`_kept`).
    snapped = found.copy()
    snapped[np.abs(snapped) <= 1e-12 * units] = 0.0
    for bound in (lower, upper):
        with np.errstate(invalid='ignore'):
            near = np.isfinite(bound) & (np.abs(snapped - bound) <= 1e-12 * (units + np.abs(bound)))
        snapped[near] = bound[near]
    claims = [(a, r) for tier in known for a, r, _ in tier] + prefs
    candidates = (_exact(final, lower, upper, snapped, target), snapped)
    selected = _kept(final, lower, upper, target, claims, found, candidates, own_scales)
    if measure is not None:
        measure(found, selected)
    return selected


def _kept(rows, lower, upper, target, claims, answer, candidates, own_scales=1.0):
    """The first of `candidates` (changes of `answer` after the selection order) that is no worse
    than the answer on any rank, the last included: it holds every row and bound of the part as the
    answer does (`_holds`, the end check of rank 4), serves each claim and each preferred route's
    share (`claims`, as (a, request)) no less than the answer serves it, to `FEASIBLE`, and is no
    farther from the targets (`solve.solver.farther`, the rule of every change of a published answer):
    a correction fits FEASIBLE of the coordinate's own unit, value or target, and a flow selected
    at zero stays zero. Else the answer. A change
    that would take a small delivery for the roundoff of a large part, break a row, or move a
    delivery onto a flow that does not ask for it, is dropped."""
    plain = _plain(rows, lower, upper)

    def served(x):  # from zero (a route against its request) up to one
        return np.array([min(1.0, max(0.0, float(np.asarray(a, dtype=float) @ x) / r)) for a, r in claims])

    floor = served(answer) - FEASIBLE * (1.0 + np.abs(served(answer)))
    precision = FEASIBLE * np.maximum(own_scales, np.maximum(np.abs(answer), np.abs(target)))
    for candidate in candidates:
        if (
            rate_rounding(candidate, answer, precision)
            and _holds(rows, plain, candidate, target)
            and (served(candidate) >= floor).all()
            and farther(candidate, answer, target, precision) <= 0
        ):
            return candidate
    return answer


def _exact(rows, lower, upper, x, target):
    """The point x put exactly on the plain rows that it holds, by the least change of the unknowns
    that rest on no bound, are not zero and meet no row with positive parts. The programs read each
    rate in units of the part and each claim in served fractions, so a vertex comes back from them
    with the roundoff of those changes (3 L/h over a part of 5 L/h came back 1e-15 short, which moved
    the time at which a tank emptied); the rows that hold it give its numbers again. An unknown at
    zero is exact already (the snap of `select` put it there) and stays: the change of the least
    squares would give it the roundoff of the others, and a route at zero that is the one connection
    of a `[0, 0]` junction would then move the junction off its balance. The change is a candidate,
    which `_kept` checks."""
    loose = (x != lower) & (x != upper) & (x != 0)
    for _, parts, _ in rows.convex:
        loose[[j for j, _ in parts]] = False
    free = np.flatnonzero(loose)
    held = [
        (a, b)
        for a, b, is_equal in _plain(rows, lower, upper)
        if np.abs(a).sum() > 0 and (is_equal or abs(a @ x - b) <= FEASIBLE * _size(a, b, x, target))
    ]
    if not len(free) or not held:
        return x
    A = np.array([a for a, _ in held], dtype=float)
    residual = np.array([b for _, b in held], dtype=float) - A @ x
    if not np.abs(residual).max() > 0:
        return x
    found = x.copy()
    found[free] += np.linalg.lstsq(A[:, free], residual, rcond=None)[0]
    return np.clip(found, lower, upper)
