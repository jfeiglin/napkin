"""The record of a run (`napkin/program/record.py`): the history of each value as pieces, the trace,
and the reader of named paths at chosen times.

A piece reads `value + rate * (time - t)` from its time until the next piece. The recorder makes the
pieces of each value of a run:

- **An input, a stored value that does not move, a draw and a captured request or capacity** has one
  constant piece at the start, and a piece at each commit that writes it. A value of an occurrence
  has its pieces from the occurrence's start; a store that a flow of an occurrence meets has the
  pieces of its set while it moves and holds its value after.
- **A store and the actual rate of a flow** take their pieces from the accepted steps of their set
  (`sparse.py`), as the run makes them. A solver's step gives one piece of each value from what the
  step computed, and the record reads no rate again (`collocated`). A closed form of Component
  (`continuous/kernels.py`) and a set with no stores give pieces with a `Curve`
  (`napkin/program/record.py`): the value follows a Chebyshev series of degree `FIT_DEGREE` over the
  piece, within the tolerance of the value, and a piece is cut in two until it does; a fit that comes
  out a line of a slope other than zero is a series of degree one, since its slope is the fit's over
  its span (`fitted`). So a closed form of constant rates gives a store one piece, a line, and a flow
  one constant piece. The state that a step starts from opens its pieces, so a settled bound is a
  jump.
- **The family** (`family.py`) gives exact lines: a piece of each store and of each actual rate at
  each change of its line, and a piece of a request or a capacity that is a formula at each change
  of its value.
- **A status display** of a member (`member.status`) is a formula whose value is the text `case[k]`
  of the case that applies (`plan.py`), made as a formula of a text is.
- **A formula, a reduction, a keyed read, a dynamic read and the time of a change** have no history
  in the record (`stored`): its reader calculates them at each time from what the record keeps
  (`Reader`), and `Reader.history` fits a curve of one where a report needs its pieces. The
  recorder fits such a value during the run only where a source-to-sink rate reads it (`_fitted`,
  the values that `needed` finds for those rates), as the rate follows its formula; the record
  publishes the rate, not the values that it reads. Such a fit follows the rules below.
- **A request or a capacity written as a formula** is a rate: its reader gives at each time the value
  that the step in force there used. A way that moves (`way.MovingTransfers`: Sparse, Component and
  MovingDeclared) holds the sides of its switches and the entries of its moving keyed reads through a
  segment, also inside the band of a switch (docs/language/numerics.md, "The band rule"). At each
  decision where those that a rate reads change, it notes them in an entry `side` of the trace
  (`MovingTransfers.note_rates`, `Recorder.note_sides`); where no way that moves reads the rate any
  longer, an entry with none (`Recorder.close_sides`). The reader reads the rate on the last such entry
  at or before the time: each switch on its side, each keyed read at its entry, also through the
  formulas and the collections that the rate reads (`Reader._evaluated`), and a report's evidence trail
  follows those reads (`evaluated_name`). A rate with no such entry reads its comparisons with their
  bands, as the step of a way that holds its values reads them, a keyed read by the time on fixed
  keys at its key times, and a keyed read of members that change in a run by their natural keys with
  no band, as every step reads them (`Reader._stepping`, `Plan.reads_at_keys`). A comparison that is
  written in a formula that is no rate reads its band, and so does a keyed read in it: a keyed read
  by the time selects the entry of a key time from where the time enters the band of the key time. A
  read of a rate in the run gives the same value (`Run._sides_of`).
- **A keyed read by the time on fixed keys** is fitted, over each of its key intervals, from the
  pieces of the value of the member that it selects there; below its first key it holds
  `Unavailable`. Any other keyed read is made from the histories of what can change of what it
  reads (its key, and what its members read that the inputs do not fix), as a formula is. A
  reduction is fitted from the histories of its kept entries, as a formula is.
- **A dynamic read** (the occurrences of an event, the flows present at an endpoint) is fitted from
  the histories of what its members project and of the fields that say when each is a member: an
  occurrence is a member from its start, a flow of an occurrence while it is active.
- **An edit of a store** at a stop (`checkpoints.py`) is a transfer from or to outside in its books:
  the store's history `external` (`tank.water.external`, in the store's unit) is what edits brought
  into it so far, a piece at each edit, the first at the first edit (before it, nothing came from
  outside: the ledger reads 0); a withdrawal lowers it. The record keeps the ledger of every store
  that an edit changed by its end, whatever its request names, and holds it with the store or alone
  (`Manifest.names`); a store with no ledger took nothing from outside. So a ledger has a piece only
  where an edit made one, as the run goes: a record that ends before the first edit of a store holds
  no ledger of it, and an edit adds to the budget
  of pieces at its own time, never before.
- **The time of a change** that `elapsed` reads starts with the value's creation time. The
  history of the value that `elapsed` reads carries the time of every commit that changed it
  (`ChangeHistory`), including separate commits at one time.
- **An occurrence that a failed commit started** holds no value in the record: the record holds the
  occurrences that its trace starts, and the commit that failed is not in it (`moment.py`).
- **A formula, and a request or a capacity written as one,** where the recorder fits it, is fitted
  on each completed interval from the histories of what it reads. A formula of an occurrence keeps
  one piece in the record: from its finish, the frozen value that the run gave it (D7). Between two
  times at which one of what it reads has a piece, a fitted formula is one piece
  where each of them holds its value, else it is fitted as a curve is, and a yes/no takes a piece at
  each change, which the locator places to within the crossing tolerance of the run
  (`locate.first_change`, `Numerics.crossing`). A formula
  that only names another value has that value's history. A formula that cannot be evaluated holds
  `Unavailable` with the reason, from where it cannot be, also inside a piece (a membership whose
  moving end passes the other): its values before are kept. For a yes/no, that time is found as a
  change of a yes/no is. For a number, it is the first time that a float holds at which the number
  has no value (`_numbers`), because the fit of the values before it samples them up to it.

**What a record holds** follows from its request and trace (`requested`): of every value, or of
the values that the request names and what their formulas read under each definition that the
trace's commits gave them (`needed`), the ones that it keeps (`stored`); and the ledgers of the
books, each history in the order of its key; a piece that starts at the record's end holds its
value there (`_finished`). The budget counts every piece of the kept values, a piece at the cutoff
too; a value that the reader calculates uses none.
If the record exceeds the budget, use the latest check time whose completed prefix fits
(`Record.within`). The prefix includes only pieces and rounds before that time. A piece from
a solver that publishes later counts at its own start. The manifest keeps time zero and each
distinct check time at a moment or a common solver boundary. The same rule applies at a
checkpoint (`checkpoints.Breaks`). A restored run starts its solvers again at the checkpoint, so it
can count a few more pieces than the run that did not stop (`docs/language/numerics.md`).

Numbers are in the canonical unit of their dimension. `read` gives them in the declared unit of each
path, from what the record holds and from nothing else (`Record.unavailable`): any other value is
`Unavailable` with the reason, never a default. A path names a value when the program declares one
there (`declaration`, the one lookup of the part that declares a key: an unknown of a solver lives
on the solver, in its own unit) and a run of it holds it (`Reader.checked`): every endpoint of a store
that a flow meets (`Plan._declare_ends`), and the `.mean` and the `.std` of every distribution of a
member or of the root, is a value of every run, whatever reads it (spec, "Any named value can be
reported"); a capacity that the program leaves out is `Unavailable`, as the flow has no ceiling of its
own (`absent`); any other path is a KeyError that says why. Its `Reader` evaluates a formula, a reduction, a keyed
read and a dynamic read at each time that it is asked from the recorded values of what it reads (a
formula of a finished occurrence reads its frozen piece; an elapsed clock reads the time of the
last committed change; a rate reads the sides that its step held, from the trace), depth first with
no recursion, and keeps what each evaluation read, which a report's evidence trail follows. It never
reads a fitted curve of such a value: a fit is checked at a few points of each piece only, so it
could lose a kink between two of them, or a yes/no that changes and changes back. Its plan declares the occurrences that this record's
trace starts, from their starts, as a restore declares those of a checkpoint (`RunPlan.declare_occurrence`),
under the numerical and comparison settings of its manifest, so a value that it fits
(`Reader.history`) has the tolerances of the run, as the recorder's fit of a formula has. A record has
one reader, made at its first read, which every later read of it shares (`Reader.of`), and so one
plan.
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from collections import defaultdict
from contextlib import contextmanager
from copy import copy
from dataclasses import dataclass, replace
from fractions import Fraction
from itertools import pairwise
from operator import attrgetter, itemgetter

import numpy as np
from numpy.polynomial import chebyshev

from ...core import evaluation
from ...core import expr as nodes
from ...core.comparisons import Comparisons
from ...core.errors import ExpressionError, digits
from ...core.evaluation import ARITHMETIC, failure
from ...core.units import UnitRegistry, UnitSystem, rational
from ...expressions import evaluate
from ...program import parts as p
from ...program.config import Configuration, Request
from ...program.parts import DistributionType, OccurrenceType
from ...program.proofs import always
from ...program.record import (
    KINDS,
    ChangeHistory,
    Curve,
    Entry,
    History,
    Key,
    Manifest,
    Piece,
    Record,
    Unavailable,
    charged,
)
from ..continuous.integrate import branch_expression, branch_keys, corners, switch_layers
from ..continuous.scipy_adapter import C
from ..failures import InternalFault, NoValue, SimulationError
from ..locate import CROSSING, OUTSIDE, crossing_time, first_change
from ..numerics import (
    FIT_DEGREE,
    FIT_LINE_PARTS,
    FIT_MOST_CUTS,
    FIT_RELATIVE,
    FIT_SAMPLED,
    FIT_SHORTEST,
    SEAM_ROUNDOFF,
)
from .collections import Members, at_or_below, known
from .kept import changes
from .plan import (
    BUILTINS,
    CHANGED,
    FORMULA,
    RATE,
    SIDES,
    Plan,
    RunPlan,
    name_of,
)
from .reads import Reads, lazily
from .way import switch_texts

# What evaluating a formula can raise: it then holds `Unavailable` with the reason. A value that the
# record does not hold then is its own signal (`NoValue`); no other LookupError is one.
FAILURES = (ExpressionError, ArithmeticError, NoValue, SimulationError)

_piece_time = attrgetter('t')


def _window(pieces, start, end, *, key=_piece_time):
    """The opening in force at start and the actual postings through end, in source order."""
    left = bisect_left(pieces, start, key=key)
    right = bisect_right(pieces, end, lo=left, key=key)
    if left and (left == right or key(pieces[left]) > start):
        left -= 1
    return pieces[left:right]


def _native_rows(source, epoch, start, end):
    """Keep the source basis, except where the binding itself begins inside a piece."""
    return [_row_from(piece, max(epoch, piece.t)) for piece in _window(source.pieces, start, end)]


def _formula_reads(node):
    return sorted(set(nodes.names(node)) - {'t'})


def _freeze_pieces(pieces, finish, value):
    """The outgoing piece at the finish holds the value captured by the run."""
    del pieces[bisect_left(pieces, finish, key=lambda piece: piece[0]) :]
    pieces.append((finish, value, 0.0))


# The points of a fit on [-1, 1], and the points between them at which a fit is checked, with the
# start of the piece. The end of a piece is the start of the next, whose value can jump there.
_NODES = np.cos(np.pi * (np.arange(FIT_DEGREE + 1) + 0.5) / (FIT_DEGREE + 1))[::-1]
_CHECKS = np.cos(np.pi * np.arange(1, FIT_DEGREE + 2) / (FIT_DEGREE + 1))[::-1]
# The same interpolation applies to every column of sampled values. The check matrix gives the
# rise of a series from the start of its piece to each check.
_FIT_MATRIX = np.linalg.inv(chebyshev.chebvander(_NODES, FIT_DEGREE))
_CHECK_MATRIX = chebyshev.chebvander(_CHECKS, FIT_DEGREE) - chebyshev.chebvander(-1.0, FIT_DEGREE)
# The sample interval on each side of a check: the check at the start of a piece has none before it.
_AROUND = np.maximum(np.arange(FIT_DEGREE + 1) - 1, 0)
# The fields of a flow, a route and an endpoint, and of a leg of a route, which is the positive part of
# the route's rate and request in its direction (spec, "What each scope can see").
FIELDS = ('actual_rate', 'request', 'capacity')
LEGS, LEG_FIELDS = ('forward', 'backward'), ('actual_rate', 'request')


def _times(start, end, points):
    """The fit samples the segment before its endpoint. On a short span even an interior
    Chebyshev node can round to the endpoint, where the next branch may already apply."""
    return np.minimum(start + (points + 1.0) * 0.5 * (end - start), math.nextafter(end, start))


def _sampled(times, nodes, start, end):
    """For each check of each value: `FIT_SAMPLED` spacings of a float time on the piece, times the slope
    between the two samples around the check. The slope is local, so a steep part of a piece does not
    widen the allowance of a check in a quiet part."""
    steps = np.diff(times)[:, None]
    rises = np.abs(np.diff(nodes, axis=0))
    with np.errstate(divide='ignore', invalid='ignore'):
        slopes = np.where(steps > 0, rises / steps, 0.0)
    return FIT_SAMPLED * np.spacing(max(abs(start), abs(end))) * slopes[_AROUND]


def _product(matrix, columns):
    """`matrix @ columns`, each column on its own and in one fixed order of sums. A matrix product
    can round a column differently when other columns are beside it."""
    return np.add.accumulate(matrix[:, :, None] * columns, axis=1)[:, -1]


def fitted(values, start, end, tolerance, names=None, rounding=None):
    """The pieces of k values from `start` to `end`: one list for each value, each piece a (time,
    value, rate). `values(times)` gives an array of one row for each time; `tolerance` holds one
    number for each value, which a fit may widen to `FIT_RELATIVE` of the value's largest size in the
    piece. A value that the series holds as a constant has the rate 0, and any other a `Curve` in
    its place, which the record's piece keeps in its own field (`_history`): a line too, as a series
    of degree one, since its slope is the fit's over the span that it was fitted to, and so follows
    where the run ended in its last digits.

    Each value is cut on its own: a piece is cut in two only for the values whose fit misses there,
    and the fit and the check of a value do not depend on the others (`_product`). So its pieces are
    those of a fit of that value alone. The values share each call of `values`.

    A check allows a value at least the error that the times of its samples give (`_sampled`): a
    value that moves fast at a late time changes within the spacing of a float time, and no fit can
    hold it closer than that. With `rounding(times)`, which gives an array of one row for each time,
    a check also allows `FIT_SAMPLED` times the error that the rounding of what each value reads gives
    there (`_rounded`): near a time where a value stops having one, as a logarithm of a level less a
    threshold, that rounding grows without a bound, and no fit can hold the value closer than it
    either. A piece shorter than `FIT_SHORTEST` is not checked: it holds what its fit gives. A value
    whose fit still misses after `FIT_MOST_CUTS` cuts of it is a failure, by its name in `names`, of
    the kind `fit_limit`. The fit takes the pieces from left to right, so the pieces of that value
    found before it cover the span from `start` to the piece that missed: the failure keeps them, and
    that time, in its details (`fitted`), and a formula keeps them, and is unavailable from there
    (`_numbers`)."""
    found = [[] for _ in tolerance]
    tolerance = np.asarray(tolerance, dtype=float)
    pending, cuts = [(start, end, np.arange(len(found)))], np.zeros(len(found), dtype=int)
    while pending:
        a, b, columns = pending.pop()
        times = _times(a, b, _NODES)
        nodes = values(times)[:, columns]
        coefficients = _product(_FIT_MATRIX, nodes)
        allowed = np.maximum(tolerance[columns], FIT_RELATIVE * np.max(np.abs(nodes), axis=0))
        checked = np.full(len(columns), b - a > FIT_SHORTEST)
        if checked.any():
            checks = values(_times(a, b, _CHECKS))[:, columns]
            first = checks[0]
            widened = np.maximum(allowed, FIT_RELATIVE * np.max(np.abs(checks), axis=0))
            allowed = np.where(checked, widened, allowed)
            made = _product(_CHECK_MATRIX, coefficients) + first
            sampled = np.maximum(allowed, _sampled(times, nodes, a, b))
            missed = checked & np.any(np.abs(made - checks) > sampled, axis=0)
            if missed.any() and rounding is not None:
                missed = _rounded(
                    rounding, _times(a, b, _CHECKS), np.abs(made - checks) - sampled, missed, columns
                )
            if missed.any():
                over = columns[missed & (cuts[columns] >= FIT_MOST_CUTS)]
                if len(over):
                    k = int(over[0])
                    name = names[k] if names is not None else 'a value'
                    raise SimulationError(
                        f'the fit of {name} from {digits(a)} to {digits(b)} h needed more than '
                        f'{FIT_MOST_CUTS} cuts',
                        kind='fit_limit',
                        details={'fitted': (sorted(found[k], key=lambda piece: piece[0]), a)},
                    )
                middle = 0.5 * (a + b)
                pending += [(middle, b, columns[missed]), (a, middle, columns[missed])]
                cuts[columns[missed]] += 1
                held = ~missed
                columns, first, allowed, checked = columns[held], first[held], allowed[held], checked[held]
                nodes, checks, coefficients = nodes[:, held], checks[:, held], coefficients[:, held]
            constant = np.all(nodes == first, axis=0) & (np.all(checks == first, axis=0) | ~checked)
        else:
            first = values(np.array([a]))[0, columns]
            constant = np.all(nodes == first, axis=0)
        for j, k in enumerate(columns.tolist()):
            found[k].append(_piece(a, b - a, float(first[j]), coefficients[:, j], allowed[j], constant[j]))
    return [sorted(pieces, key=lambda piece: piece[0]) for pieces in found]


def _rounded(rounding, times, excess, missed, columns):
    """Which of the values that `missed` marks miss their checks at `times` by more than `FIT_SAMPLED`
    times the error that the rounding of what they read gives there (`rounding`, `fitted`); `excess`
    holds by how much each check misses its allowance, one row for each time. The rounding is asked
    first at the check that misses most, where a value that misses by more than it misses, then at
    each check that misses."""
    worst = int(np.argmax(np.max(np.where(missed, excess, -np.inf), axis=1)))
    found = _rounding(rounding, times[worst : worst + 1], columns)
    still = missed & (excess[worst] > found[0])
    left = missed & ~still
    if left.any():
        rows = np.flatnonzero(np.any(excess[:, left] > 0, axis=1))
        found = _rounding(rounding, times[rows], columns)
        still |= left & np.any(excess[rows] > found, axis=0)
    return still


def _rounding(rounding, times, columns):
    """`FIT_SAMPLED` times what `rounding` gives at `times` for the values `columns`; an error that is
    not finite allows nothing."""
    found = FIT_SAMPLED * np.asarray(rounding(times), dtype=float)[:, columns]
    return np.where(np.isfinite(found), found, 0.0)


def _piece(a, length, first, series, allowed, constant):
    """The piece from `a` of a value that opens at `first` and follows the Chebyshev `series` over
    `length` hours, within `allowed`: the allowance of a fit (`fitted`), or the roundoff of the values
    that a solver's step computed (`collocated`). A value held identically is a constant:
    interpolation roundoff could give it a slope. A series within its allowance of a line is a line:
    its slope is the first coefficient over the half of the span; a constant is what any fit of it
    gives, and a line of another slope is the series of degree one (`fitted`)."""
    if constant:
        return (a, first, 0.0)
    if np.all(np.abs(series[2:]) <= allowed / FIT_LINE_PARTS):
        slope = float(series[1]) * 2.0 / length if length > 0 else 0.0
        return (a, first, 0.0 if slope == 0 else Curve(length, (float(series[0]), float(series[1]))))
    return (a, first, Curve(length, tuple(float(c) for c in series)))


# The points of one solver step on [-1, 1] at which it computed its values: its start and Radau's
# three collocation nodes. A store's dense output is the cubic through all four. The quadratic through
# the nodes is the rate that the step integrated (`transfers.CollocationRates`): the store's dense
# derivative, and the step's books on every prefix (`transfers.radau_amount`).
_COLLOCATION = 2.0 * C - 1.0
_THROUGH = {
    3: np.linalg.inv(chebyshev.chebvander(_COLLOCATION, 2)),
    4: np.linalg.inv(chebyshev.chebvander(np.concatenate(([-1.0], _COLLOCATION)), 3)),
}


def collocated(start, length, rows, jumps=None):
    """The piece of each of k values over one solver step from `start`, of `length` hours, from what
    the step computed: `rows` (4 by k) holds each value at the step's start and at its three nodes.
    Each piece is the cubic through the four: a store's dense output exactly, and over the whole step
    a rate's books. The record reads no value again. The cubic is what the step computed, not a fit
    within a tolerance: it is a line only where the four values are on a line to their roundoff
    (`FIT_RELATIVE` of the largest, `_piece`). A tolerance of the value could hold a curved value as a
    line, off the step by up to an eighth of the tolerance between the step's ends.

    With `jumps`, the tolerance of each value (the rates), a value whose start is further from the
    quadratic through its nodes than the nodes are from one another (and than its tolerance) jumped
    at the start, as a flow does that begins to ask there: its piece is that quadratic, which the step
    integrated, and it opens where the quadratic starts."""
    rows = np.asarray(rows, dtype=float)
    coefficients = _product(_THROUGH[4], rows)
    first = rows[0].copy()
    roundoff = FIT_RELATIVE * np.max(np.abs(rows), axis=0)
    constant = np.all(rows == rows[0], axis=0)
    if jumps is not None:
        nodes = rows[1:]
        quadratic = _product(_THROUGH[3], nodes)
        opening = chebyshev.chebval(-1.0, quadratic)
        allowed = np.maximum(np.asarray(jumps, dtype=float), roundoff)
        jumped = np.abs(rows[0] - opening) > np.maximum(allowed, np.ptp(nodes, axis=0))
        if jumped.any():
            level = np.all(nodes == nodes[0], axis=0)
            coefficients[:, jumped] = np.vstack([quadratic, np.zeros(quadratic.shape[1])])[:, jumped]
            first[jumped] = np.where(level, nodes[0], opening)[jumped]
            constant[jumped] = level[jumped]
            roundoff[jumped] = FIT_RELATIVE * np.max(np.abs(nodes), axis=0)[jumped]
    return [
        [_piece(start, length, float(first[j]), coefficients[:, j], roundoff[j], constant[j])]
        for j in range(rows.shape[1])
    ]


def _fitted_value(value, start, end, tolerance, rounding=None):
    """`fitted` of one value (a formula, or the gap of two operands of a min or a max) from `value(t)`,
    its value at a time: the pieces of one column, to the one number of `tolerance`. `rounding(t)`
    gives the error that the rounding of what it reads gives at a time (`fitted`)."""
    (pieces,) = fitted(
        lambda times: np.array([[value(t)] for t in times], dtype=float),
        start,
        end,
        tolerance,
        rounding=None if rounding is None else lambda times: np.array([[rounding(t)] for t in times]),
    )
    return pieces


def _layers(formulas):
    """The corners of the formulas in a fit, inner decisions before their readers. A direct read
    follows its named formulas too. The recorder already has the cuts of its inputs' histories."""
    pairs = dict.fromkeys(
        pair for node in formulas.values() for branch in nodes.breadth_first(node) for pair in corners(branch)
    )
    return switch_layers(tuple(pairs), formulas)


def _fit_boundaries(start, end, roots, crossing):
    """Keep the endpoints of this moment span. Coalesce only located roots near a boundary."""
    if not roots:
        return (start, end)
    kept = [start]
    for at in sorted(set(roots)):
        if at - kept[-1] > crossing and end - at > crossing:
            kept.append(at)
    kept.append(end)
    return kept


def _bend_times(layers, operand, start, end, tolerance, crossing):
    """Roots of numeric branch surfaces inside a piece, inner decisions before their users.

    The difference between two smooth operands can cross zero twice. Fit that difference,
    split at its turning points, and locate each change of sign against the actual operands.
    Sampling only the selected result can miss an entire narrow min/max arm.
    """
    roots = set()
    bounds = [start, end]
    for layer in layers:
        for left, right in layer:

            def gap(t):
                values = operand(left, t), operand(right, t)
                if any(isinstance(value, Unavailable) for value in values):
                    raise NoValue('an operand has no recorded value here')
                difference = float(values[0]) - float(values[1])
                if not math.isfinite(difference):
                    raise ArithmeticError('a difference of branch operands is not finite')
                return difference

            for a, b in pairwise(bounds):
                try:
                    pieces = _fitted_value(gap, a, b, tolerance)
                    for origin, _, curve in pieces:
                        if not isinstance(curve, Curve):
                            continue
                        # A piece is left-closed. At its outgoing boundary the next held
                        # value may already have jumped, so bracket from its incoming side.
                        stop = min(b, origin + curve.length)
                        if stop <= origin:
                            continue
                        extrema = (
                            chebyshev.chebroots(chebyshev.chebder(curve.coefficients))
                            if len(curve.coefficients) > 2
                            else ()
                        )
                        interior = sorted(
                            origin + 0.5 * curve.length * (1 + float(u.real))
                            for u in extrema
                            if u.imag == 0 and -1 < u.real < 1
                        )
                        for lo, hi in pairwise([origin, *interior, math.nextafter(stop, origin)]):
                            if hi <= lo:
                                continue
                            first, last = gap(lo), gap(hi)
                            if first == last or (first < 0 and last < 0) or (first > 0 and last > 0):
                                continue
                            root = crossing_time(gap, lo, hi, accepted=(first, last))
                            if root is not None and a < root < b:
                                roots.add(root)
                except FAILURES:
                    # An inactive branch need not have a value here. The ordinary fit
                    # still reports any failure of the selected expression.
                    continue
        bounds = _fit_boundaries(start, end, roots, crossing)
    # The caller applies the same rule to the roots from all layers together.
    return sorted(roots)


def _line_number(value):
    return isinstance(value, (float, int)) and not isinstance(value, bool)


def recorded_piece(t, value, rate):
    """A recorder piece as the public record holds it: on a line or on a curve."""
    return Piece(t, value, curve=rate) if isinstance(rate, Curve) else Piece(t, value, rate)


def _row_from(piece, start):
    """Move the left edge of a native piece. Its basis is independent of the observation end."""
    if start == piece.t:
        return piece.t, piece.value, piece.curve or piece.rate
    value = piece.at(start)
    curve = piece.curve
    if curve is None:
        return start, value, piece.rate
    offset = start - piece.t
    remaining = curve.length - offset
    # A curve stays in force until the next opening, even if the clock rounds
    # to its last node. A nonzero basis still represents that same polynomial.
    length = remaining if remaining > 0 else curve.length
    u = 2 * offset / curve.length - 1
    ratio = length / curve.length
    domain = chebyshev.Chebyshev((u + ratio, ratio))
    coefficients = chebyshev.Chebyshev(curve.coefficients)(domain).coef
    return start, value, Curve(length, tuple(float(c) for c in coefficients))


def _compact(pieces):
    """Drop a piece only when its predecessor gives the same value and outgoing rate.

    A small discontinuity can be a committed posting even on a moving stock.
    Its size relative to the opening balance does not identify a continuation.
    """
    if len(pieces) < 2:
        return pieces
    kept = []
    for t, value, rate in pieces:
        if kept:
            t0, v0, r0 = kept[-1]
            if not isinstance(rate, Curve) and rate == r0:
                if rate == 0 and value == v0:
                    continue
                if rate != 0 and _line_number(v0) and _line_number(value) and v0 + r0 * (t - t0) == value:
                    continue
        kept.append((t, value, rate))
    return kept


class Fits:
    """The ends of the fits of the formulas: each moment closes the interval before it, and a stage at
    that moment can change the value at the start of the next interval. A later fit keeps every moment
    that has closed a fit."""

    def __init__(self):
        self.ends = [0.0]

    def advance(self, end):
        if end > self.ends[-1]:
            self.ends.append(end)

    def intervals(self, start, end):
        """Known boundaries strictly inside an interval that needs a curve."""
        return self.ends[bisect_right(self.ends, start) : bisect_left(self.ends, end)]


class _NeedsHistory(Exception):
    """Comparison scale selection consulted a field outside the held formula's direct reads."""


def _held_formula(node, names, histories, start, boolean, units):
    """One held piece when each named input already holds its last value at the start."""
    values = {}
    for name in names:
        history = histories.get(name)
        if history is None or not history.pieces:
            return None
        piece = history.pieces[-1]
        if piece.t > start or piece.rate != 0 or piece.curve is not None:
            return None
        values[name] = piece.value

    def read(name):
        if name not in values:
            raise _NeedsHistory
        return values[name]

    try:
        value = lazily(node, read, units, start)
    except _NeedsHistory:
        return None
    except FAILURES as problem:
        value = Unavailable(str(problem))
    if not isinstance(value, Unavailable | str):
        value = bool(value) if boolean else float(value)
    return [(float(start), value, 0.0)]


class HistoryFull(Exception):
    """The committed prefix that used up the requested history budget."""

    def __init__(self, record):
        self.record = record


def _source_to_sink(value):
    """Whether a value is the rate of a source-to-sink flow, which follows its formula (`Recorder`)."""
    return value.kind == RATE and value.node is not None


def _derived_value(plan, name):
    """Whether the recorder orders a value after what it reads (`Recorder._prepare_histories`): a
    formula, the time of a change, a collection, a source-to-sink rate, or a value that a commit
    defined again."""
    value = plan.values[name]
    return (
        value.kind in (CHANGED, FORMULA)
        or name in plan.collections
        or _source_to_sink(value)
        or name in plan.defined
    )


@dataclass
class _Index:
    """How far the recorder has indexed its plan. For each dynamic source keep the reads that
    depend on it and how many of its members they already cover. An occurrence declared before its
    start waits for that start before its values can be recorded."""

    count: int
    version: int
    position: int
    waiting: set
    sources: dict
    sizes: dict
    dynamic: set  # collections with changing members and their transitive readers


# The kinds of the entries of the answers of a solver: a solve, and an answer that it keeps with other
# branch inputs. Each holds the branch inputs of a solver that reads under a condition (`reads`).
ANSWERS = ('solve', 'solver_reads')


class Recorder:
    """The pieces of each value of one run, and its trace (see the module). `constants` holds the
    value of each input, draw, stored value and captured property at the start."""

    def __init__(self, plan, constants, tolerance):
        self.plan, self.constants, self.tolerance = plan, constants, tolerance
        self.pieces = {}  # engine name -> [(t, value, rate)]
        # The raw lists that a projection copied before it wrote them; None: it owns every list.
        self._owned = None
        self.trace = []
        # What the recorder keeps of the trace as it changes (`_count`, `take_back`, `load_trace`), so
        # that no read scans it: a stock -> (the total of the amounts of its moves, that before its
        # last move), an occurrence -> the number of its starts, a solver (the part and the owner of
        # its entries) -> (the branch inputs of its last answer, those of the answer before it), and a
        # rate -> (the sides and the entries of its last entry 'side', those of the entry before it)
        # (`note_sides`).
        self._moved, self._started, self._answers, self._sides = {}, {}, {}, {}
        self.formulas = set()  # the formulas whose pieces the run gives (the family's settings)
        self.run = None  # the run, which knows the entries that each collection keeps
        self.round = 0  # the round of the moment where the run is
        # The values whose histories a selected record holds; None denotes a full record. Every
        # raw trajectory is kept whatever the request, so a value that a later start or definition
        # needs has its history from its own start (`refresh_needed`).
        self._index = None
        request = plan.configuration.request
        self._selection = frozenset(name_of(key) for key in request.keys)
        self._names = Manifest(request.horizon, request.everything, request.keys).names
        self._wanted = None
        self.refresh_needed()
        # A store that edits changed -> (its start, [(time, amount from outside)]) (`external`).
        self.transfers = {}
        self.fits = Fits()
        self._dirty = set()
        self._from = math.inf
        self._private = None
        self._moving = set()
        self._histories = {}
        self._raw_positions = {}
        self._counted = {}
        self._total = 0
        self._as_of = None
        self._raw_due = set()
        # The values that a source-to-sink rate reads, fitted for that rate (`_prepare_histories`), and
        # the times of a change (`elapsed`) of the values that the record lists.
        self._fitted, self._elapsed = set(), set()

    def entry(self, t, kind, part, owner='', **details):
        """One entry of the trace, in the round where the run is (`round`: 0 is the setup), of one of the
        kinds of a record (`record.KINDS`): any other kind is a defect of the engine (`InternalFault`),
        and the trace stays as it was. Its time is a float, whatever number the caller gives: the end
        of a step of a solver is a number of numpy, and a record holds one type of time."""
        if kind not in KINDS:
            raise InternalFault(f'{kind!r} is no kind of an entry of a record (record.KINDS)')
        made = Entry(float(t), self.round, kind, part, owner, tuple(details.items()))
        self.trace.append(made)
        self._count(made)
        if kind == 'start' and self._index is not None and owner in self._index.waiting:
            # A predeclared occurrence can become visible without growing plan.values.
            self._index = None

    # The trace changes at four places, and each keeps what the recorder holds of it: an entry joins
    # it (`entry`), a failed commit takes its last entries back (`take_back`), a checkpoint gives its
    # own (`load_trace`), and a projection copies it (`projection`).

    def _count(self, entry):
        """An entry joins the trace: its start, the amount of its move at each of its two ends, the
        branch inputs of an answer of a solver (`ANSWERS`), or the sides of a rate (`note_sides`). The
        total of a stock is the sum of its amounts in the order of the trace, from zero."""
        if entry.kind == 'start':
            self._started[entry.owner] = self._started.get(entry.owner, 0) + 1
        elif entry.kind in ANSWERS:
            solver = entry.part, entry.owner
            self._answers[solver] = (entry.detail('reads'), self._answers.get(solver))
        elif entry.kind == 'side':
            held = entry.detail('sides'), entry.detail('rows')
            self._sides[entry.part] = (held, self._sides.get(entry.part))
        elif entry.kind == 'move':
            ends = entry.detail('source'), entry.detail('destination')
            if ends[0] != ends[1]:
                for end in ends:
                    before = self._moved.get(end)
                    total = (0.0 if before is None else before[0]) + entry.detail('amount')
                    self._moved[end] = (total, before)

    def _discount(self, entry):
        """The last entry leaves the trace: what `_count` kept of it goes."""
        if entry.kind == 'start':
            self._index = None
            left = self._started[entry.owner] - 1
            if left:
                self._started[entry.owner] = left
            else:
                del self._started[entry.owner]
        elif entry.kind in ANSWERS:
            solver = entry.part, entry.owner
            before = self._answers[solver][1]
            if before is None:
                del self._answers[solver]
            else:
                self._answers[solver] = before
        elif entry.kind == 'side':
            before = self._sides[entry.part][1]
            if before is None:
                del self._sides[entry.part]
            else:
                self._sides[entry.part] = before
        elif entry.kind == 'move':
            ends = entry.detail('source'), entry.detail('destination')
            if ends[0] != ends[1]:
                for end in ends:
                    before = self._moved[end][1]
                    if before is None:
                        del self._moved[end]
                    else:
                        self._moved[end] = before

    def take_back(self, mark):
        """The entries of the trace from the place `mark` leave it: those of a commit that failed
        (`_Savepoint.discard`)."""
        for entry in reversed(self.trace[mark:]):
            self._discount(entry)
        del self.trace[mark:]

    def load_trace(self, entries):
        """The trace of a checkpoint is the trace of the run (`saved.py`)."""
        self.trace = list(entries)
        self._index = None
        self._moved, self._started, self._answers, self._sides = {}, {}, {}, {}
        for entry in self.trace:
            self._count(entry)

    def moved(self, name):
        """The total of the amounts of the moves of a stock in the run so far: each move between two
        different stocks counts at its two ends (`Books.moved`)."""
        found = self._moved.get(name)
        return 0.0 if found is None else found[0]

    def started(self):
        """The occurrences that started in the run so far, and None: the owner of what no occurrence
        owns (`_prepare_histories`)."""
        return {*self._started, None}

    def answered(self, part, owner):
        """The branch inputs of the last answer of a solver that the trace holds (the detail `reads` of
        its last entry of a kind of `ANSWERS`, by the part and the owner of its entries), or None where
        it holds none (`DeclaredWay._trace_answer`)."""
        found = self._answers.get((part, owner))
        return None if found is None else found[0]

    def note_sides(self, t, rate, sides, rows):
        """A way that moves reads the rate `rate` on `sides` ((the texts of a switch of the rate, the
        side that the way holds: -1, 0 for its band, or 1), ...) and `rows` ((a keyed read of the rate,
        the engine name of the entry that the way holds), ...) from time t: an entry 'side' of the trace
        where these are not those of the last entry 'side' of the rate; none where they are, or where
        the rate has no such entry and they are empty (`MovingTransfers.note_rates`). A reader reads the
        rate on them from t (`Reader`)."""
        found = self._sides.get(rate)
        if (sides, rows) != (((), ()) if found is None else found[0]):
            self.entry(t, 'side', rate, sides=sides, rows=rows)

    def close_sides(self, t, held):
        """From time t no way that moves reads the rates that `held` leaves out on sides (a set of a
        moment left, or a way that holds its values builds it again: `Ways.restart_at_moment`): an entry
        'side' with no side and no entry for each of those whose last entry 'side' has some, in the order
        of their names, so that a reader reads their switches with their bands from t."""
        for rate in sorted(self._sides):
            if rate not in held and self._sides[rate][0] != ((), ()):
                self.entry(t, 'side', rate, sides=(), rows=())

    def failure(self, t, message, **details):
        """The entry of the failure that stopped a run at time t."""
        return Entry(t, self.round, 'failure', '', '', (('message', message), *details.items()))

    def projection(self, run=None):
        """A private recorder for an observation that must not change the live history. It shares
        the run's raw lists and histories, and copies one the first time that it changes it
        (`_writable`, `_raw_history`, `_join_history`), so what it does not change it need not build
        again."""
        view = copy(self)
        if run is not None:
            view.run = run
        view._private = set()
        view._owned = set()
        # The projection rebuilds the index before extending any table shared with the live run.
        view._index = None
        view._wanted = None if self._wanted is None else self._wanted.copy()
        view.fits = copy(self.fits)
        view.fits.ends = list(self.fits.ends)
        view._histories = dict(self._histories)
        view._dirty = set(self._dirty)
        view._moving = set(self._moving)
        view._raw_positions = dict(self._raw_positions)
        view._counted = dict(self._counted)
        view._raw_due = set(self._raw_due)
        view.pieces = dict(self.pieces)
        view.trace = list(self.trace)
        view._moved, view._started = dict(self._moved), dict(self._started)
        view._answers, view._sides = dict(self._answers), dict(self._sides)
        return view

    def external(self, store, t, amount, start):
        """An edit at a stop moved `amount` into a store from outside (a withdrawal is negative): its
        books hold it as an external transfer, the history `external` beside the store, what edits
        brought in so far, a piece at each edit. `start` is when the store started, which the run's
        savepoint keeps with the transfers (`moment._Savepoint`); the ledger reads 0 from then to its
        first edit without a piece of its own."""
        self.transfers.setdefault(store, (start, []))[1].append((t, amount))
        self._dirty.add(store)
        self._from = min(self._from, t)

    def boundary(self, end, *, internal=False):
        """Commit available rows. Fit formulas when the incoming producers have all published."""
        ways = self.run.ways
        common = (
            not internal
            or len(ways.sampled) + len(ways.moving_solvers) <= 1
            or all(
                ways.sets[key][1].reached(end)
                for registry in (ways.sampled, ways.moving_solvers)
                for key in registry
            )
        )
        if not common:
            return
        self.fits.advance(end)
        if not self._index_current():
            self._prepare_histories()
        if not any(ways.unrecorded(end)):
            self._advance(end)
        else:
            # A closed raw column can be counted while another solver still owns an open step.
            # Keep the change notification for the formulas that will read it at a complete boundary.
            for name in self._raw_due:
                if name in self._counted and name not in self._derived:
                    self._put(name, self._raw_history(name, self.plan.values[name], end))
        self._raw_due.clear()
        if self.check_budget(end):
            # The strict committed prefix already exceeds the limit. Complete this terminal
            # boundary once, so the ordinary trim can find the latest safe earlier check.
            ways.project(self, end)
            prefix = self.record(end, pause=Entry(end, self.round, 'pause', '', ''), ongoing=True)
            if prefix.failure is None:
                raise InternalFault('a committed overrun must exceed the piece budget')
            raise HistoryFull(prefix)

    def check_budget(self, end):
        """Whether the record so far is past the budget of its pieces, as the record counts them
        (`charged`). Only irrevocable pieces count: those before `end`, as a later round can replace a
        landing at this time, and of a value that the recorder works out, those before the time to
        which it worked the value out (`_as_of`). The count of every piece that `_put` keeps is the
        first test."""
        limit = self.plan.configuration.request.pieces
        if self._total <= limit:
            return False
        counted = [name for name, count in self._counted.items() if count]
        raw = [self._histories[name] for name in counted if name not in self._derived]
        derived = [self._histories[name] for name in counted if name in self._derived]
        return charged(raw, end) + charged(derived, self._as_of or 0.0) > limit

    def saved_pieces(self, end=None):
        """Raw openings through the checkpoint, each in its original polynomial basis."""
        for name in sorted(self.pieces):
            rows = tuple(self.pieces[name])
            if end is not None and rows and rows[-1][0] > end:
                rows = rows[: bisect_right(rows, end, key=lambda row: row[0])]
            yield name, rows

    def _writable(self, name):
        """The raw list of a value, which this recorder may change: a projection copies the run's
        list the first time that it changes it."""
        raw = self.pieces.get(name)
        if raw is None or (self._owned is not None and name not in self._owned):
            raw = self.pieces[name] = [] if raw is None else list(raw)
        if self._owned is not None:
            self._owned.add(name)
        return raw

    def savepoint(self, writes, edited, mark):
        """Keep the selection, trace position and lengths of just the histories a commit can extend."""
        names = set(writes)
        for name in writes:
            names.update(self.plan.described_of.get(name, ()))
        pieces = {name: len(self.pieces[name]) if name in self.pieces else None for name in names}
        transfers = {
            store: len(self.transfers[store][1]) if store in self.transfers else None for store in edited
        }
        return self._wanted, len(self.trace) if mark is None else mark, pieces, transfers

    def discard(self, saved):
        """Rewind a failed commit, removing histories it created and truncating those it extended."""
        self._wanted, mark, lengths, transfers = saved
        self.take_back(mark)
        for name, count in lengths.items():
            if count is None:
                self.pieces.pop(name, None)
            elif len(self.pieces.get(name, ())) > count:
                del self._writable(name)[count:]
        for store, count in transfers.items():
            if count is None:
                self.transfers.pop(store, None)
            else:
                del self.transfers[store][1][count:]

    def add(self, name, t, value, rate):
        """One piece of a value, which a run gives as it goes."""
        self._writable(name).append((t, value, rate))
        self._raw_due.add(name)
        self._dirty.add(name)
        self._from = min(self._from, t)

    def add_pieces(self, name, pieces):
        """Pieces of a value, which a run gives as it goes."""
        if pieces:
            self._writable(name).extend(pieces)
            self._raw_due.add(name)
            self._dirty.add(name)
            self._from = min(self._from, pieces[0][0])

    def wanted(self, name):
        """Whether this record holds the history of `name`: every value of a full record, and the
        values that a selected record needs (`refresh_needed`)."""
        return self._wanted is None or name in self._wanted

    def binding_changed(self, name, at):
        """Invalidate this binding and its readers from the commit onward."""
        self._dirty.add(name)
        self._from = min(self._from, at)

    def refresh_needed(self):
        """Update a selection after a commit. Where only members joined, walk just the inputs of
        those members and newly declared requested values. A new definition replaces the selection
        as a whole: a failed commit can then restore the previous one (`moment._Savepoint`)."""
        plan = self.plan
        if plan.configuration.request.everything:
            return
        previous = self._wanted
        growth = self._growth()
        if growth is None:
            self._wanted = needed(plan, self._selection, plan.defined)
            self._index = None
            if previous is not None:
                self._dirty.update(self._wanted - previous)
            return
        names, reads, _ = growth
        reads.update(self._selection.intersection(names))
        added = needed(plan, reads, plan.defined, previous)
        if not added:
            return
        # A start publishes its selection last, after all the entries of the stage succeeded.
        previous.update(added)
        self._dirty.update(added)
        if not added.issubset(names):
            # Newly reached earlier values need their histories from their own starts.
            self._index = None

    # ---- the committed histories -----------------------------------------------------------------

    def _index_current(self):
        index = self._index
        return (
            index is not None and index.count == len(self.plan.values) and index.version == self.plan.version
        )

    def _growth(self):
        """New names, new inputs of existing collections and the sizes of their sources. Only
        membership can give an old value a new input during append-only growth. A definition, an
        opened setting or a late endpoint changes existing bindings (`kept.changes`); a fit for a
        source-to-sink rate also needs the full dependency order."""
        plan, index = self.plan, self._index
        if index is None or self._fitted or index.version != plan.version:
            return None
        changed, _, rebuild = changes(plan, index.position)
        if rebuild:
            return None
        reads, sizes = set(), {}
        for source in changed:
            if source in index.sources:
                seen = index.sizes[source]
                members = plan.members_ever(source, seen)
                sizes[source] = seen + len(members)
                for name in index.sources[source]:
                    reads.update(plan.collections[name].member_reads(plan, members))
        return plan.names_since(index.count), reads, sizes

    def _prepare_histories(self):
        """Extend the order and reverse reads of the retained histories. All raw values precede
        derived ones, even a raw value declared later."""
        plan = self.plan
        growth = self._growth()
        if growth is not None:
            names, reads, sizes = growth
            wanted, waiting = self._wanted_of(names)
            derived = {name for name in wanted if _derived_value(plan, name)}
            if self._can_extend(derived, reads):
                self._index.sizes.update(sizes)
                self._extend_index(wanted, waiting, derived)
                return
        self._indexed()

    def _can_extend(self, derived, reads):
        """Without fitted rates, a collection is evaluated by the reader. It may project a new
        formula without changing any stored history. Check the full order for cycles only when
        calculations can read across the boundary in both directions. The old values that can
        reach a new one must already read a collection with changing members."""
        plan = self.plan
        if any(_source_to_sink(plan.values[name]) for name in derived):
            return False
        return reads.isdisjoint(derived) or all(
            self._index.dynamic.isdisjoint(plan.reads_ever(name)) for name in derived
        )

    def _indexed(self):
        """Rebuild the index of the plan without reopening closed histories."""
        plan = self.plan
        wanted, waiting = self._wanted_of(plan.values)
        rates = [n for n in wanted if _source_to_sink(plan.values[n])]
        fitted = needed(plan, rates, plan.defined) if rates else set()
        derived = {n for n in wanted if _derived_value(plan, n)}
        for name in (fitted - self._fitted) & derived:
            # A derived value that a rate reads from now on is fitted from its start.
            if self._histories.pop(name, None) is not None:
                self._dirty.add(name)
        self._fitted = fitted
        self._elapsed, self._clock, self._derived = set(), set(), set()
        self._order, self._readers = {}, defaultdict(list)
        self._index = _Index(0, plan.version, 0, set(), defaultdict(list), {}, set())
        self._extend_index(wanted, waiting, derived)

    def _extend_index(self, wanted, waiting, derived):
        """Index one batch. Order even calculations with no history to reject cycles through
        selected keys. Only calculations with fitted or frozen pieces need reverse reads."""
        plan, index = self.plan, self._index
        ordered = plan.ordered(derived, ever=True)
        index.waiting.update(waiting)
        for name in wanted:
            value = plan.values[name]
            if value.kind == CHANGED:
                self._elapsed.add(name)
            collection = plan.collections.get(name)
            if collection is not None and collection.dynamic:
                index.dynamic.add(name)
                source = collection.source
                if source not in index.sources:
                    index.sizes[source] = len(plan.members_ever(source))
                index.sources[source].append(name)
            if name not in self._fitted and not stored(plan, name):
                continue
            if name not in self._histories:
                self._dirty.add(name)
                if value.key is not None and self._names(value.key) and stored(plan, name):
                    self._counted.setdefault(name, 0)
            if not _derived_value(plan, name):
                self._order[name] = (0, len(self._order))

        # Inputs precede their readers in this order, including calculations with no pieces.
        dynamic = index.dynamic
        for name in ordered:
            if dynamic and name not in dynamic and not dynamic.isdisjoint(plan.reads_ever(name)):
                dynamic.add(name)
            fitted = name in self._fitted
            if not fitted and not stored(plan, name):
                continue
            self._order[name] = (1, len(self._order))
            self._derived.add(name)
            value = plan.values[name]
            reads = plan.reads_ever(name) if fitted else set()
            owner = plan.occurrence_of(name)
            if owner is not None:
                reads |= {f'{owner}.active', f'{owner}.started'} - {name}
            for key in reads:
                self._readers[key].append(name)
            collection = plan.collections.get(name)
            if name in plan.defined or (
                fitted
                and (
                    (value.node is not None and 't' in nodes.names(value.node))
                    or (collection is not None and (collection.dynamic or collection.indexed))
                )
            ):
                self._clock.add(name)
        index.count = len(plan.values)
        index.position = len(plan.structure)

    def _wanted_of(self, names):
        """Requested names of started occurrences, and the owners the rest are waiting for."""
        wanted, waiting = [], set()
        for name in names:
            if self.wanted(name):
                owner = self.plan.occurrence_of(name)
                if owner is None or owner in self._started:
                    wanted.append(name)
                else:
                    waiting.add(owner)
        return wanted, waiting

    def _advance(self, end):
        """Update only histories whose inputs changed or whose current interval moves."""
        plan = self.plan
        if not self._index_current():
            self._prepare_histories()
        dirty, self._dirty = self._dirty, set()
        since = min(self._as_of or 0.0, self._from)
        self._from = math.inf
        changed = dirty.intersection(self._order)
        if self._as_of != end:
            changed.update(self._clock)
            changed.update(self._moving)
        for name in self._affected(changed):
            value = plan.values[name]
            if name in self._derived:
                start = since if name in self._histories else plan.start_of(name)
                history = self._derived_history(name, value, end, start)
            else:
                history = self._raw_history(name, value, end)
                if history.pieces and (history.pieces[-1].curve is not None or history.pieces[-1].rate != 0):
                    self._moving.add(name)
                else:
                    self._moving.discard(name)
            self._put(name, history)
        for name in dirty.intersection(self.transfers):
            key = plan.values[name].key
            ledger = Key(key.owner, (*key.steps, 'external'))
            ledger_name = f'{name}.external'
            if self._names(ledger):
                self._counted.setdefault(ledger_name, 0)
            total, pieces = 0, []
            for at, amount in self.transfers[name][1]:
                if at <= end:
                    total += rational(amount)
                    pieces.append((at, float(total), 0.0))
            self._put(ledger_name, self._history(ledger, pieces))
        self._as_of = end

    def _affected(self, changed):
        """The changed histories and their transitive readers, in assembly order."""
        pending = list(changed)
        while pending:
            for reader in self._readers.get(pending.pop(), ()):
                if reader not in changed:
                    changed.add(reader)
                    pending.append(reader)
        return sorted(changed, key=self._order.__getitem__)

    def _put(self, name, history):
        if name in self._counted:
            self._total += len(history.pieces) - self._counted[name]
            self._counted[name] = len(history.pieces)
        self._histories[name] = history

    def _raw_history(self, name, value, end):
        """Append just the raw pieces since the previous boundary. A checkpoint projection
        owns a different raw sequence; it builds its own history without changing the run's."""
        raw = self.pieces.get(name, ())
        prior, i = self._raw_positions.get(name, (None, 0))
        if prior is raw and i <= len(raw):
            kept = self._histories[name].pieces
            if i == len(raw):
                return self._histories[name]
            if self._private is not None and name not in self._private:
                kept = list(kept)  # the run's history, which a projection extends as a copy
                self._private.add(name)
            retained = len(kept)
        else:
            # A constant's raw rows follow its authored value at 0 h.
            i, kept = 0, [Piece(0.0, self.constants[name], 0)] if name in self.constants else []
            retained = len(kept)
        j = len(raw)
        if j and raw[-1][0] > end:
            j = bisect_right(raw, end, lo=i, key=lambda piece: piece[0])
        new = raw[i:j]
        self._extend(kept, new, retained)
        if kept:
            self._raw_positions[name] = raw, j
        return History(value.key, kept)

    @staticmethod
    def _extend(kept, new, retained=None):
        """Append native rows after the closed prefix. Compact only across its last seam."""
        if retained is not None:
            del kept[retained:]
        if kept and new:
            last = kept.pop()
            new.insert(0, (last.t, last.value, last.curve if last.curve is not None else last.rate))
        kept.extend(recorded_piece(*piece) for piece in _compact(new))

    def _interval_history(self, name, value, histories, start, end):
        """Assemble this observation from the definitions and inputs in force on its interval."""
        plan, run = self.plan, self.run
        birth = plan.start_of(name)
        start = max(start, birth)
        if start > end:
            return History(value.key, ())
        owner = plan.occurrence_of(name)
        finish = None
        if name in run.frozen or (owner is not None and value.kind == RATE):
            active = histories[f'{owner}.active'].pieces
            finish = next((piece.t for piece in active if piece.value is False), None)
            if finish is not None and finish <= start:
                return History(value.key, (Piece(finish, run.frozen.get(name, 0.0), 0.0),))
        stop = end if finish is None else min(end, finish)
        if value.kind == CHANGED:
            stored = plan.changed[name]
            times = [run.changed_start(stored), *run.changes.get(stored, ())]
            pieces = [(t, t, 0.0) for t in _window(times, start, stop, key=float)]
        elif name in plan.defined:
            pieces = self._defined(name, histories, stop, start=start)
        elif value.kind == RATE:
            pieces = self._rate_interval(name, histories, start, stop)
        elif name in plan.collections:
            pieces = self._collection(name, histories, start, stop)
        else:
            pieces = self._binding_rows(name, value, histories, birth, start, stop)
        if finish is not None and finish <= end:
            _freeze_pieces(pieces, finish, run.frozen.get(name, 0.0))
        return self._history(value.key, pieces)

    def supplied_binding(self, name, value):
        """The family's own postings replace the original formula from their first instant."""
        return (
            self.pieces.get(name, ()) if name in self.formulas and value is self.plan.original(name) else ()
        )

    def _binding_rows(self, name, value, histories, epoch, start, end):
        """A scalar formula, with a native alias restricted to the lifetime of its binding; none for a
        formula that no source-to-sink rate reads (`_fitted`): the reader works it out (a formula of an
        occurrence keeps only its frozen piece, a redefined value only its captured spans)."""
        if name not in self._fitted:
            return []
        raw = self.supplied_binding(name, value)
        begin = raw[0][0] if raw else math.inf
        pieces = []
        if start < begin:
            stop = min(begin, end)
            if isinstance(value.node, nodes.Ref) and (source := histories.get(value.node.name)) is not None:
                pieces = _native_rows(source, epoch, start, stop)
            else:
                pieces = self.formula(name, histories, stop, start=start, node=value.node)
            if begin <= end:
                pieces = [piece for piece in pieces if piece[0] < begin]
        if begin <= end:
            # The first family-supplied piece changes the source for this binding from that instant.
            pieces.extend(_window(raw, max(start, begin), end, key=itemgetter(0)))
        return pieces

    def _rate_interval(self, name, histories, start, end):
        """An allocated rate follows its last settled anchor until it receives another."""
        raw = _window(self.pieces.get(name, ()), start, end, key=itemgetter(0))
        anchors = {at: (amount, slope) for at, amount, slope in raw}
        pieces = []
        if not anchors or start < next(iter(anchors)):
            stop = min(anchors, default=end)
            pieces = self.formula(name, histories, stop, start=start)
            if anchors:
                pieces = [piece for piece in pieces if piece[0] < stop]
        for at, following in pairwise([*anchors, None]):
            amount, slope = anchors[at]
            if slope is not None:
                pieces.append((at, amount, slope))
                continue
            opening = max(at, start)
            stop = end if following is None else following
            anchor = {at: (amount, None)} if opening == at else None
            found = self.formula(name, histories, stop, start=opening, anchors=anchor)
            pieces.extend(piece for piece in found if following is None or piece[0] < stop)
        return pieces

    def _derived_history(self, name, value, end, since):
        """Keep the closed prefix and ask the producer for its next interval."""
        birth = self.plan.start_of(name)
        prior = self._histories.get(name)
        start = birth if prior is None else max(birth, since)
        if start == end and start > birth:
            # A second check of the same instant has no outgoing interval. Find
            # the incoming fit again so that only a real landing adds a point.
            i = bisect_left(self.fits.ends, end)
            origin = max(birth, self.fits.ends[i - 1]) if i else birth
        else:
            origin = start
        history = self._interval_history(name, value, self._histories, origin, end)
        if prior is None or start == birth:
            return history
        private = self._private is None or name in self._private
        if self._private is not None:
            self._private.add(name)
        return self._join_history(prior, history, start, end, private=private)

    @staticmethod
    def _join_history(prior, history, boundary, end, *, private=False):
        """Keep native pieces before the boundary and compact the new rows at their seam."""
        old, new = prior.pieces, history.pieces
        left = bisect_left(old, boundary, key=_piece_time)
        right = bisect_left(new, boundary, key=_piece_time)
        rows = []
        if right and (right == len(new) or new[right].t > boundary):
            source = new[right - 1]
            if (not left or old[left - 1] != source) and boundary < end:
                # Native producers can supply the piece already in force at the seam.
                rows.append(_row_from(source, boundary))
        rows.extend((p.t, p.value, p.curve or p.rate) for p in new[right:])
        kept = old if private and isinstance(old, list) else list(old[:left])
        Recorder._extend(kept, rows, left)
        return History(history.key, kept)

    def record(self, end, failure=None, pause=None, *, ongoing=False):
        """The run's committed histories and trace up to the stop or horizon."""
        self._advance(end)
        return self._record(end, failure, pause, ongoing)

    def _record(self, end, failure, pause, ongoing):
        plan, request = self.plan, self.plan.configuration.request
        last = failure if failure is not None else pause
        trace = (*self.trace, last) if last is not None else tuple(self.trace)
        held = []
        for name, history in self._histories.items():
            if history.key is None or not history.pieces or (name in plan.values and not stored(plan, name)):
                continue
            pieces = tuple(history.pieces)
            if plan.changed_of.get(name) in self._elapsed:
                changes = self.run.changes.get(name, ())
                through_end = bisect_right(changes, end)
                times = (self.run.changed_start(name), *changes[:through_end])
                held.append(ChangeHistory(history.key, pieces, times))
            else:
                held.append(History(history.key, pieces))
        manifest = Manifest(
            request.horizon,
            request.everything,
            request.keys,
            tuple(sorted(plan.comparison_scales.items())),
            tuple(sorted(self.run.unchecked_time_rates.items())) if self.run is not None else (),
            (*self.fits.ends, end) if end > self.fits.ends[-1] else tuple(self.fits.ends),
            plan.configuration.method,
            plan.numerics,
            residues=self.run.books.totals() if self.run is not None else (),
        )
        made = Record(manifest, tuple(held), trace, failure)
        if not ongoing:
            made = _finished(made)
        # At a provisional end the recorded outgoing slopes still count. At a true end
        # they become held points, as do the retained pieces when the budget ends a run.
        # Record.within counts every piece, including at a pause.
        bounded = made.within(request.pieces)
        return bounded if bounded is made else requested(bounded, plan.program)

    @staticmethod
    def _history(key, pieces):
        """The history of a value from its pieces (t, value, rate), a `Curve` in place of the rate of
        a curved piece."""
        if len(pieces) == 1 and not isinstance(pieces[0][2], Curve):
            return History(key, (Piece(*pieces[0]),))
        return History(key, tuple(recorded_piece(*piece) for piece in _compact(pieces)))

    def _collection(self, name, histories, start, end):
        """The pieces of a read of a collection (`collections.Collection`): of one of members that
        change in a run, from what it reads at each time (`_dynamic_rows`); of a reduction of
        resolved entries, from the histories of its kept entries (`_reduction`); of a keyed read, from
        the pieces of the entry that it selects (`_lookup`)."""
        collection = self.plan.collections[name]
        if collection.dynamic:
            return self._dynamic_rows(name, histories, start, end)
        if not collection.selects:
            return self._reduction(name, histories, end, start=start)
        return self._lookup(name, histories, end, start=start)

    def _lookup(self, name, histories, end, *, start=0.0):
        """The pieces of a keyed read: of a stepped one, over each of its key intervals, the pieces of
        the value of the member that it selects there (below its first key `Unavailable`); of any
        other, from the histories of what it reads, as a formula's."""
        plan, run = self.plan, self.run
        keyed = plan.collections[name]
        boolean = plan.values[name].boolean
        try:
            stepped = run.stepped_of(name) if plan.stepped(name) else None
            if stepped is None and plan.fixed_filter(name):
                run.kept_of(name)
        except FAILURES as problem:
            return [(start, Unavailable(str(problem)), 0.0)]
        if stepped is None:
            # What can change of what it reads has a history; what the inputs fix holds its start. A
            # constant key over the natural keys reads the entry that it selects alone (`Plan.reads`),
            # so a chain of such reads reads one history a link.
            members = keyed.present(run)

            def compute(env):
                value = lambda read: env[read] if read in env else run.value_of(read)  # noqa: E731
                return keyed.value(value, plan.units, env['t'], members)

            return self.formula(
                name,
                histories,
                end,
                sorted(plan.reads(name)),
                compute,
                boolean,
                start=start,
                timed=plan.lookup_reads(name).time,
            )
        times = stepped.times.tolist()
        pieces = []
        try:
            stepped.place(start)
        except ExpressionError as problem:
            pieces.append((start, Unavailable(str(problem)), 0.0))
        for k in range(max(0, at_or_below(times, start)), at_or_below(times, end) + 1):
            a = max(float(times[k]), start)
            b = min(float(times[k + 1]), end) if k + 1 < len(times) else end
            if k + 1 < len(times) and times[k + 1] <= a:
                continue
            selected = stepped.names[k]
            found = self.formula(
                name, histories, b, [selected], lambda env, selected=selected: env[selected], boolean, start=a
            )
            pieces += [piece for piece in found if piece[0] < b or k + 1 == len(times) or times[k + 1] > end]
        return pieces

    def _reduction(self, name, histories, end, *, start=0.0):
        """The pieces of a reduction of resolved entries, fitted from the histories of its kept entries
        as a formula is (`formula`)."""
        plan = self.plan
        reduction = plan.collections[name]
        try:
            members = reduction.present(self.run)
        except FAILURES as problem:
            return [(start, Unavailable(str(problem)), 0.0)]
        entries = members.entries
        if reduction.names is None:
            return [(start, len(entries), 0.0)]
        reads = reduction.asked(members)
        if not reads:
            try:
                return [(start, reduction.value(histories.__getitem__, plan.units, start, members), 0.0)]
            except FAILURES as problem:
                return [(start, Unavailable(str(problem)), 0.0)]
        return self.formula(
            name,
            histories,
            end,
            reads,
            lambda env: reduction.value(env.__getitem__, plan.units, env['t'], members),
            plan.values[name].boolean,
            start=start,
        )

    def _dynamic_rows(self, name, histories, start, end):
        """Read membership and each projected value only where the binding is live."""
        plan = self.plan
        dynamic = plan.collections[name]

        def point(t, readers):
            def value(read):
                if read not in readers:
                    raise NoValue(f'the record holds no value of {read}')
                return known(readers[read](t))

            members = Members(plan.members_at(dynamic.source, value, t))
            return dynamic.value(value, plan.units, t, members, plan, at_keys=True)

        reads = tuple(sorted(dynamic.reads(plan)))
        return self.formula(name, histories, end, reads, start=start, point=point)

    def formula(
        self,
        name,
        histories,
        end,
        reads=None,
        compute=None,
        boolean=None,
        start=0.0,
        point=None,
        node=None,
        timed=None,
        anchors=None,
    ):
        """The pieces of a formula from the histories of what it reads, from `start` on (of a
        reduction or a keyed read, when `reads` and `compute` are given: the names that it reads,
        and its value from theirs, `timed` when it reads the time; of a dynamic read, when `point`
        gives its value at a time; of one definition that a commit gave the value, when `node` is its
        node)."""
        plan = self.plan
        value = plan.values[name]
        node = value.node if node is None else node
        if reads is None and compute is None and point is None and not timed and not anchors:
            names = nodes.names(node)
            if 't' not in names:
                held = _held_formula(
                    node, names, histories, start, value.boolean if boolean is None else boolean, plan.units
                )
                if held is not None:
                    return held
        if timed is None:
            timed = compute is None and point is None and 't' in nodes.names(node)
        if reads is None:
            reads = _formula_reads(node)
        reads = [read for read in reads if read in histories]
        authored = compute is None and point is None
        layers = None  # built only if a numeric authored expression actually moves
        if compute is None:
            compute = _prepared(node, plan.units)

        boolean = value.boolean if boolean is None else boolean
        # Each time is a float, whatever the type of the time of a piece that it comes from: a set
        # keeps the first of two equal numbers, and a history that a checkpoint restored has the
        # numbers of its file.
        openings = {float(start), *map(float, anchors or ())}
        for read in reads:
            pieces = histories[read].pieces
            left = bisect_left(pieces, start, key=_piece_time)
            right = bisect_right(pieces, end, lo=left, key=_piece_time)
            openings.update(float(piece.t) for piece in pieces[left:right])
        times = sorted(openings)
        bounds = [*times, end]
        crossing = plan.numerics.crossing
        readers = {read: _reader(histories[read]) for read in reads}
        holders = {read: _holder(histories[read]) for read in reads}

        names = frozenset(reads)
        starts = sorted(anchors or ())

        def environment(t):
            return _Inputs(names, readers, histories, t)

        def at(t):
            place = bisect_right(starts, t) - 1
            if place >= 0:
                start = starts[place]
                amount, slope = anchors[start]
                if slope is not None or start == t:
                    return amount
            if point is not None:
                return point(t, readers)

            return compute(environment(t))

        def tried(t):
            """The value at t, or `Unavailable` with the reason where it cannot be evaluated."""
            try:
                return at(t)
            except FAILURES as problem:
                return Unavailable(str(problem))

        def rounding(t):
            """The error that the rounding of what the formula reads gives at t (`_moved`); none where
            an anchor or a point gives its value."""
            place = bisect_right(starts, t) - 1
            if (place >= 0 and (anchors[starts[place]][1] is not None or starts[place] == t)) or point:
                return 0.0
            inputs = environment(t)
            found = compute(inputs)

            def moved(name, value):
                nudged = environment(t)
                nudged.found = {**inputs.found, name: value}
                return compute(nudged)

            return _moved(found, {name: value for name, value in inputs.found.items() if name != 't'}, moved)

        firsts = [tried(time) for time in times]
        # A yes/no and a text (an enum member) change by steps; a number is fitted.
        discrete = boolean or any(isinstance(found, str) for found in firsts)

        def cast(found):
            if isinstance(found, Unavailable | str):
                return found
            return bool(found) if boolean else float(found)

        scale = self.run.own_scale(name) if not discrete else 1.0

        operands = {}  # an operand of a min or a max -> its prepared evaluation

        def operand(expression, t):
            found = operands.get(id(expression))
            if found is None:
                found = operands[id(expression)] = _prepared(expression, plan.units)
            return found(environment(t))

        def tolerance_at(t):
            begin = first if t == a else tried(t)
            size = scale if isinstance(begin, Unavailable) else max(scale, abs(float(begin)))
            return np.array([plan.numerics.atol_factor * size])

        pieces = []
        for (a, b), first in zip(pairwise(bounds), firsts):
            held = b <= a or (not timed and all(holders[read](a) for read in reads))
            if held:
                pieces.append((a, cast(first), 0.0))
                continue
            moments = self.fits.intervals(a, b)
            if layers is None:
                layers = _layers({name: node}) if authored and not discrete else ()
            # A later cutoff must retain every moment that has closed a fit.
            for origin, stop in pairwise([a, *moments, b]):
                roots = ()
                if layers:
                    roots = _bend_times(layers, operand, origin, stop, tolerance_at(origin), crossing)
                for lo, hi in pairwise(_fit_boundaries(origin, stop, roots, crossing)):
                    begin = first if lo == a else tried(lo)
                    if discrete:
                        pieces.extend(
                            _switches(lambda time: cast(tried(time)), lo, hi, cast(begin), crossing)
                        )
                    else:
                        pieces.extend(
                            _numbers(at, tried, lo, hi, begin, tolerance_at(origin), crossing, rounding)
                        )
        return pieces

    def _defined(self, name, histories, end, *, start=0.0):
        """Each binding uses the same source as its declaration, from its own epoch."""
        definitions = self.plan.defined[name]
        first = max(0, bisect_right(definitions, start, key=itemgetter(0)) - 1)
        written = self.pieces.get(name, ())
        pieces = []
        for k in range(first, len(definitions)):
            epoch, value = definitions[k]
            a = max(epoch, start)
            if a > end:
                break
            following = definitions[k + 1][0] if k + 1 < len(definitions) else math.inf
            if following <= a:
                continue
            b = min(following, end)
            if value.kind == FORMULA:
                found = self._binding_rows(name, value, histories, epoch, a, b)
            else:
                found = [row for row in _window(written, a, b, key=itemgetter(0)) if row[0] >= epoch]
                if name in self.constants and k == 0 and (not found or found[0][0] > a):
                    found.insert(0, (epoch, self.constants[name], 0.0))
            pieces.extend(row for row in found if row[0] < following)
        return pieces


def stored(plan, name):
    """Whether a record keeps the history of a value: one that its reader reads from the record (a raw
    value; a source-to-sink rate; a value that a commit redefined, of which it keeps the captured
    spans; a formula of an occurrence, of which it keeps the frozen piece). Not one that the reader
    works out at each time from what it reads (a formula, a collection, a keyed or a dynamic read, the
    time of a change: `Reader.evaluates`)."""
    value = plan.original(name)
    return (
        (value.kind not in (FORMULA, CHANGED) and name not in plan.collections)
        or name in plan.defined
        or (value.kind == FORMULA and plan.occurrence_of(name) is not None)
    )


def needed(plan, names, definitions, known=()):
    """The engine names whose histories a record of only these names needs: theirs, what their
    formulas, reductions, keyed and dynamic reads read under each definition that they have
    (`definitions`, {name: [(time, value)]}, as `Plan.definitions_of` gives them), the value that the
    time of a change follows, and the fields that say when each occurrence among them is. Each name
    adds what it reads directly (`Plan.reads` of its declared value, and the node of each
    definition), which the walk follows in turn, so a chain is walked once, and not once for each of
    its links. A name in `known` and everything it reads is already held.
    A read of a collection adds all that the reader reads of it (`Collection.reads`: of a
    keyed read the tests of its entries, their keys, its key and the value of each entry that it can
    select; of a dynamic read what its members project, and when they are members), what the inputs
    fix included: `Plan.reads` gives only what can change of a keyed read, which is what a run
    follows, and a record holds a value that the inputs fix only where something needs it."""
    found = set()
    pending = list(names)
    while pending:
        name = pending.pop()
        if name in found or name in known or name not in plan.values:
            continue
        found.add(name)
        value = plan.values[name]
        kind = value.kind
        if name in plan.collections:
            pending += sorted(plan.collections[name].reads(plan))
        elif kind == FORMULA or (kind == RATE and value.node is not None):
            pending.extend(plan.reads(name))
        if name in definitions:
            for _, value in definitions.get(name, ()):
                if value.kind == FORMULA:
                    pending.extend(set(nodes.names(value.node)) - {'t'})
        elif kind == CHANGED:
            pending += sorted(plan.reads(name))  # the value that it follows
        owner = plan.occurrence_of(name)
        if owner is not None:
            pending += [f'{owner}.started', f'{owner}.active']
    return found


def requested(record, program):
    """The record with what a record of its request keeps: every history, of a record of every value;
    else the histories that its manifest names, those that their values need (`needed`, under the
    occurrences that its trace starts and the definitions that its commits gave), and the ledger of
    each store that an edit changed by its end (the store's books, `Manifest.names`); each history in
    the order of its key, a piece at its end holding its value there (`_finished`)."""
    histories = record.histories
    if not record.manifest.everything:
        found = _plan_of(program, record)
        names = needed(
            found, [name_of(key) for key in record.manifest.keys], found.definitions_of(record.trace)
        )
        keys = set(record.manifest.keys) | {found.values[name].key for name in names}
        histories = [history for history in histories if history.key in keys or history.key.store is not None]
    return _finished(Record(record.manifest, tuple(histories), record.trace, record.failure))


def _finished(record):
    """A record as the rule holds it (`requested`): each history in the order of its key, whatever
    made the record, and each piece that starts at the record's end holding its value there, since the
    record holds nothing after its end: a run that ends there and one that goes on differ only in the
    rate there, which no read of the record sees. Such a piece that then continues the one before it
    is left out, as the recorder leaves it out (`_compact`)."""
    end = record.end
    histories = []
    for history in sorted(record.histories, key=_order):
        if any(piece.t == end and (piece.rate != 0 or piece.curve is not None) for piece in history.pieces):
            pieces = [
                (piece.t, piece.value, 0.0)
                if piece.t == end
                else (piece.t, piece.value, piece.rate if piece.curve is None else piece.curve)
                for piece in history.pieces
            ]
            histories.append(replace(history, pieces=Recorder._history(history.key, pieces).pieces))
        else:
            histories.append(history)
    return Record(record.manifest, tuple(histories), record.trace, record.failure)


def _order(history):
    """The place of a history in a record: by its key, whatever made the record."""
    return history.key.owner, history.key.steps


def _switches(at, a, b, first, crossing, place=CROSSING):
    """The pieces of a yes/no or a text from a to b: one at a, and one at each change, which the
    locator places between the points of a fit to within the crossing tolerance
    (`locate.first_change`), or with `place` `OUTSIDE` at the first time that a float holds at which
    the value is another. `Unavailable` is one value whatever its reason: a stretch where the value
    cannot be evaluated keeps the reason that it has where it starts."""
    pieces, value = [(a, first, 0.0)], first
    points = np.concatenate([[a], _times(a, b, _CHECKS[1:-1]), [b]])
    for before, after in pairwise(points):
        if _same(at(after), value):
            continue

        def kept(t, held=value):
            return 1.0 if _same(at(t), held) else -1.0

        # The value that the piece holds at before, another at after. Two points of a span of a few
        # floats can be one time, which holds no change: the change is at it.
        found = first_change(kept, before, after, place=place, crossing=crossing, accepted=(1.0, -1.0))
        right = after if found is None else found
        value = at(right)
        pieces.append((right, value, 0.0))
    return pieces


def _same(found, value):
    """Whether two values of a piece are one: equal, or both `Unavailable`."""
    if isinstance(found, Unavailable) or isinstance(value, Unavailable):
        return isinstance(found, Unavailable) and isinstance(value, Unavailable)
    return found == value


def _numbers(at, tried, a, b, first, tolerance, crossing, rounding=None):
    """The pieces of a number from a to b: fitted (`fitted`) where it can be evaluated, and
    `Unavailable` with the reason where it cannot (`at(t)` raises one of `FAILURES` there, `tried(t)`
    gives it). Each change between the two is at the first time that a float holds at which the
    other holds (`_switches`, placed `OUTSIDE`), not at a time past it by the crossing tolerance: the
    fit of a stretch samples it up to its end, with shorter pieces toward an end where the number is
    not smooth (a square root that comes to zero), and one sample with no value there would make the
    whole stretch unavailable. The fit allows the rounding of what the number reads (`rounding(t)`,
    `fitted`). A failure between the points of that search makes the rest of its stretch
    unavailable; a fit that runs out of cuts keeps the pieces that it found before the piece that
    missed, which reach it, and is unavailable from there."""

    def fit(c, d):
        try:
            return _fitted_value(lambda t: float(at(t)), c, d, tolerance, rounding)
        except FAILURES as problem:
            kept, start = getattr(problem, 'details', {}).get('fitted', ((), c))
            return [*kept, (start, Unavailable(str(problem)), 0.0)]

    if not isinstance(first, Unavailable):
        found = fit(a, b)
        if not any(isinstance(piece[1], Unavailable) for piece in found):
            return found
    stretches = _switches(
        lambda t: not isinstance(tried(t), Unavailable),
        a,
        b,
        not isinstance(first, Unavailable),
        crossing,
        place=OUTSIDE,
    )
    pieces = []
    for (c, available, _), d in zip(stretches, [*(stretch[0] for stretch in stretches[1:]), b]):
        pieces += fit(c, d) if available else [(c, tried(c), 0.0)]
    return pieces


def _moved(found, reads, value):
    """The error that the rounding of what a number reads gives of it: for each read that is a finite
    float, the larger change of the number (`found`) where that read alone moves to the float on
    either side (`value(name, moved)`); their sum. A side where the number has no value, as past the
    end of its domain, gives nothing."""
    total = 0.0
    for name, read in reads.items():
        if not isinstance(read, float) or not math.isfinite(read):
            continue
        largest = 0.0
        for side in (-math.inf, math.inf):
            try:
                largest = max(largest, abs(float(value(name, math.nextafter(read, side))) - float(found)))
            except FAILURES:
                continue
        total += largest
    return total


def _prepared(node, units):
    """`evaluate(node, environment, units)` of one node, with its compiled code found once: each call
    only runs it, with the same failures (`evaluation.checked_value`)."""
    if not isinstance(node, nodes.Node):
        return lambda environment: evaluate(node, environment, units)
    function = evaluation.function(node)
    registry = units if isinstance(units, UnitRegistry) else UnitSystem(units)

    def compute(environment):
        try:
            return function(environment, registry)
        except ExpressionError:
            raise
        except ARITHMETIC as exc:
            raise ExpressionError(f'`{nodes.notation(node)}`: {failure(exc)}') from exc

    return compute


_UNREAD = object()


class _Inputs(Reads):
    """`Reads` of a formula's inputs at one time `t`: each from the reader of its history (`_reader`),
    at `t` as the fit gives it, the first time that the evaluation asks for it. Resolving a comparison
    can also need a selector inside a named operand (`for_scale`)."""

    __slots__ = ('histories', 'readers', 'time')

    def __init__(self, names, readers, histories, t):
        self.names, self.readers, self.histories, self.time = names, readers, histories, t
        self.found = {'t': float(t)}

    def __getitem__(self, name):
        found = self.found.get(name, _UNREAD)
        if found is _UNREAD:
            if name not in self.names:
                raise KeyError(name)
            reader = self.readers.get(name)
            if reader is None:
                reader = self.readers[name] = _reader(self.histories[name])
            found = reader(self.time)
            if isinstance(found, Unavailable):
                raise ExpressionError(found.reason)
            self.found[name] = found
        return found

    def for_scale(self, node):
        names = nodes.names(node)
        if names <= self.names:
            return self
        extended = _Inputs(self.names | names, self.readers, self.histories, self.time)
        extended.found = self.found
        return extended


def _reader(history):
    """Read the current input piece throughout a fit. Search again when a sample leaves it."""
    pieces = history.pieces
    start = stop = 0.0
    piece = None
    held = False
    value = None

    def at(time):
        nonlocal start, stop, piece, held, value
        if not start <= time < stop:
            k = bisect_right(pieces, time, key=_piece_time) - 1
            if k < 0:
                raise NoValue(f'{history.key} has no value at {time} h')
            piece = pieces[k]
            start = piece.t
            stop = pieces[k + 1].t if k + 1 < len(pieces) else math.inf
            held = piece.curve is None and piece.rate == 0
            if held:
                value = piece.at(time)
        return value if held else piece.at(time)

    return at


def _holder(history):
    """Whether the piece of a history at a time holds its value: no rate and no curve."""

    def holds(time):
        k = bisect_right(history.pieces, time, key=_piece_time) - 1
        return k >= 0 and history.pieces[k].curve is None and history.pieces[k].rate == 0

    return holds


# ---- the reader ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Reading:
    """The values of one path at the times that a reader asks: numbers in the declared unit `unit`,
    yes/no values, or `Unavailable` with its reason."""

    path: str
    key: Key
    unit: str
    values: tuple


def key_of(program, path):
    """The record key of a path: a `Key` as it is, or a text that starts with an occurrence's id
    (`tank.receive#0.remaining`), a member's id (the longest that matches) or a name of the root
    (`tank.water`, `clinic.delivery.actual_rate`, `effort`)."""
    if isinstance(path, Key):
        return path
    head, mark, rest = path.partition('#')
    if mark:
        number, _, steps = rest.partition('.')
        return Key(f'{head}#{number}', tuple(steps.split('.')) if steps else ())
    parts = path.split('.')
    for cut in range(len(parts) - 1, 0, -1):
        owner = '.'.join(parts[:cut])
        try:
            program.member(owner)
        except KeyError:
            continue
        return Key(owner, tuple(parts[cut:]))
    return Key('', tuple(parts))


def unit_of(program, key):
    """The spelling of the declared unit of the value at a key and its scale, a float (`declared`
    gives it exactly)."""
    unit, scale = declared(program, key)
    return unit, float(scale)


@dataclass(frozen=True)
class Declaration:
    """What declares the value at a key (`declaration`): the part of the program (a value of a member,
    of the root or of an occurrence, an unknown of a solver, a flow or a leg of one, a status
    display, or the event declaring a built-in occurrence field), what of it the key reads (`what`: `value`,
    `parameter`, `builtin`, `status`, `unknown`, `endpoint`, `ledger`, `distribution`, `description`,
    `flow`, `leg` or `fraction`), and the spelling of the value's unit with its exact scale (a
    Fraction)."""

    part: object
    what: str
    unit: str = ''
    scale: Fraction = Fraction(1)


def _number(program, part, what, unit):
    """The declaration of a number in a unit of the program's table."""
    return Declaration(part, what, unit, Fraction(1) if unit == '' else Fraction(program.unit(unit).scale))


def declaration(program, key):
    """What declares the value at a key (`Declaration`), from the key's owner (an occurrence, a member
    or the root), the part that its first step names and the steps after it (spec, "What each scope
    can see"): a value; a built-in field of an occurrence; a status display; an unknown of a solver,
    which lives on the solver; a field of an endpoint of a stored number (`outflow` or `inflow`), or
    its ledger `external`; a distribution, and the `.mean` or `.std` of one of numbers; a field of a
    flow, of a route or of one of their legs; the `served_fraction` of a flow with legs. A key that
    names no value is a KeyError that says why: a part that its owner does not have, a step that the
    part does not have, an event, a solver or a collection named whole, the store at an end of a flow
    (its own path names it), a reference to an occurrence (the record holds that occurrence's values
    under its own path)."""
    steps = key.steps
    receiver = key.owner.rsplit('#', 1)[0].rpartition('.')[0] if '#' in key.owner else key.owner
    try:
        template = program.member(receiver)[0] if receiver else None
    except KeyError:
        template = None
    if not steps or (key.owner and template is None):
        raise KeyError(f'{key}: no value of the program')
    head, rest = steps[0], steps[1:]
    if '#' in key.owner:
        found = template.part(key.owner.rsplit('#', 1)[0].rpartition('.')[2])
        if not isinstance(found, p.Event):
            raise KeyError(f'{key}: no value of the program: {key.owner} is no occurrence of an event')
        if head in BUILTINS and not rest:
            return Declaration(found, 'builtin', 'h' if head == 'started' else '')
        part = next((each for each in (*found.params, *found.locals) if each.name == head), None)
        if part is not None and part in found.params and not rest:
            return _number(program, part, 'parameter', getattr(part.type, 'unit', ''))
    elif key.owner:
        part = template.part(head)
        if part is None and steps == ('status',) and template.status is not None:
            return Declaration(template.status, 'status')  # the text of the case that applies
    else:
        part = program.root_value(head)
    if part is None:
        raise KeyError(f'{key}: no value of the program')
    if isinstance(part, p.Flow):
        return _flow_field(program, key, part, rest)
    if isinstance(part, p.Solver):
        unknown = next((each for each in part.unknowns if (each.name,) == rest), None)
        if unknown is None:
            names = ', '.join(each.name for each in part.unknowns) or 'none'
            raise KeyError(f'{key}: no value of the program: the solver has the unknowns {names}')
        return _number(program, unknown, 'unknown', getattr(unknown.type, 'unit', ''))
    if isinstance(part, p.Event):
        raise KeyError(f'{key}: an event, whose occurrences have their own paths ({key}#0, {key}#1, ...)')
    value_type, path = part.type, '.'.join((key.owner, head) if key.owner else (head,))
    if isinstance(value_type, OccurrenceType):
        raise KeyError(
            f'{key}: a reference to an occurrence of {value_type.template}.{value_type.event} is no value that '
            'a record holds: read the occurrence that it names by its own path'
        )
    if isinstance(value_type, p.CollectionType):
        raise KeyError(f'{key}: {path} is a collection: read a reduction of it, or one of its members')
    unit = getattr(value_type, 'unit', '')
    if isinstance(value_type, DistributionType):
        # A distribution itself is a value of a run's state (a view shows it); its numbers are its
        # `.mean` and `.std`, in the unit of what it draws.
        unit = getattr(value_type.of, 'unit', '')
        if not rest:
            return _number(program, part, 'distribution', unit)
        if isinstance(value_type.of, p.Number) and rest in (('mean',), ('std',)):
            return _number(program, part, 'description', unit)
        raise KeyError(f'{key}: no value of the program: {path} is a distribution')
    if not rest:
        return _number(program, part, 'value', unit)
    if isinstance(value_type, p.Number) and part.kind == p.STATE:
        if rest == ('external',):
            return _number(program, part, 'ledger', unit)
        if len(rest) == 2 and rest[0] in SIDES and rest[1] in FIELDS:
            # Time is in hours, at scale 1: a rate of the store's unit per hour has the store's scale.
            found = _number(program, part, 'endpoint', unit)
            return replace(found, unit=f'{unit}/h' if unit else '1/h')
    raise KeyError(f'{key}: no value of the program')


def _flow_field(program, key, flow, rest):
    """The declaration of a field of a flow (`declaration`): the actual rate, the request and the
    capacity of a directed flow or a route, in its unit; the actual rate and the request of a leg of
    a route (its positive part in that direction); the `served_fraction` of a flow with legs, a plain
    number, and each field of one of its legs, in the leg's unit."""
    if flow.kind == p.LEGS:
        if rest == ('served_fraction',):
            return Declaration(flow, 'fraction')
        leg = next((each for each in flow.legs if len(rest) == 2 and each.name == rest[0]), None)
        if leg is not None and rest[1] in FIELDS:
            return _number(program, leg, 'leg', leg.unit)
    elif len(rest) == 1 and rest[0] in FIELDS:
        return _number(program, flow, 'flow', flow.unit)
    elif flow.kind == p.REVERSIBLE and len(rest) == 2 and rest[0] in LEGS and rest[1] in LEG_FIELDS:
        return _number(program, flow, 'leg', flow.unit)
    if rest and rest[-1] in ('source', 'sink'):
        raise KeyError(f'{key}: the store at an end of a flow, which its own path names')
    raise KeyError(f'{key}: no value of the program')


def declared(program, key):
    """The spelling of the declared unit of the value at a key and its exact scale (a Fraction): of a
    value, its type's unit, and of a solver's unknown its own (`clinic.staffing.care: h`); of a flow's
    actual rate, request or capacity, the flow's unit, and of a leg's, the leg's; of an endpoint's, its
    store's unit per hour (time is in hours, at scale 1); of a distribution's `.mean` and `.std`, the
    unit of its numbers; `''` for a plain number or a yes/no, such as a `served_fraction`. A key that
    names no value is a KeyError (`declaration`)."""
    found = declaration(program, key)
    return found.unit, found.scale


def absent(key, found):
    """Why the program gives no number to a key that names one of its properties (`Declaration`), or
    None: a capacity that a flow, a leg or an endpoint leaves out (spec, "Capacity, request and
    bounds": "A flow that declares no capacity has no ceiling of its own"). A stage may subsequently set a ceiling."""
    if key.steps[-1] != 'capacity':
        return None
    if found.what in ('flow', 'leg') and found.part.capacity is None:
        owner = '.'.join((key.owner, *key.steps[:-1]) if key.owner else key.steps[:-1])
        return f'{owner} declares no capacity: a flow that declares none has no ceiling of its own'
    if found.what == 'endpoint':
        setting = getattr(found.part, key.steps[-2])
        if setting is None or setting.capacity is None:
            owner = '.'.join((key.owner, *key.steps[:-1]) if key.owner else key.steps[:-1])
            return f'{owner} declares no capacity: an endpoint that declares none has no ceiling of its own'
    return None


def named(program, key):
    """The declared unit and the scale of the value at a key (`declared`), once the key is checked as
    a reader checks it (`Reader.checked`) against a plan of the program for no run (`_unrun`): it
    names a value that a run of the program holds, or a property that the program leaves out, whose
    read gives the reason (`absent`). Any other key is a KeyError that says why. A key of an
    occurrence is checked against its event, since only a run makes its occurrences."""
    found = declaration(program, key)
    if '#' not in key.owner or found.what == 'ledger':
        _checked(_unrun(program), key, found)
    return found.unit, found.scale


# The program whose keys `named` checked last, and its plan for no run, by the id of the program.
_unran = {}


def _unrun(program):
    """The plan of a program for no run, which `named` checks keys against: made once for the program
    asked last, as a check only reads it."""
    kept = _unran.get(id(program))
    if kept is None or kept[0] is not program:
        _unran.clear()
        kept = _unran[id(program)] = (program, Plan.of(program, Configuration(Request(0))))
    return kept[1]


def _checked(plan, key, found):
    """KeyError, which says why, for a key that a declaration names and that a plan holds no value
    of: an endpoint of a store that no flow meets on that side (spec: a stored quantity "gains an
    `outflow` scope when it supplies a flow and an `inflow` scope when it receives one"), or a value
    that the plan does not make. A stock has a ledger from its opening."""
    if found.what == 'ledger':
        if not plan.is_stock(key.store, found.part):
            raise KeyError(
                f'{key}: {key.store} is no store, and only a store has a ledger of what came from outside'
            )
        return
    if found.what == 'distribution':
        if isinstance(found.part.type.of, p.Number):
            raise KeyError(f'{key}: a distribution, whose numbers a record holds as {key}.mean and {key}.std')
        raise KeyError(f'{key}: a distribution of the members of an enum, which no record holds')
    if found.what == 'endpoint':
        store, side = name_of(Key(key.owner, key.steps[:1])), key.steps[1]
        if (store, side) not in plan.ends:
            raise KeyError(f'{key}: no flow meets {store} on its {side} side, so it has no {side}')
        return
    if name_of(key) not in plan.values and absent(key, found) is None:
        raise KeyError(f'{key}: no value of a run of the program')


def in_unit(value, scale):
    """A number in canonical units in the unit of an exact scale, rounded once; any other value (a
    yes/no, a text, `Unavailable`) as it is."""
    if isinstance(value, (bool, str, Unavailable)):
        return value
    if scale == 1 or not math.isfinite(value):
        return float(value)
    return float(Fraction(value) / scale)


def _plan_of(program, record):
    """The plan of a record's run (`RunPlan`) under the numerical settings of its run
    (`Manifest.numerics`), with the occurrences that its trace starts, declared from their starts as the
    run made them (`RunPlan.declare_occurrence`), and the connections of their flows in the history of
    the endpoints that they meet (`RunPlan.joined_ever`)."""
    configuration = Configuration(Request(record.manifest.horizon), numerics=record.manifest.numerics)
    plan = RunPlan(Plan.of(program, configuration))
    plan.evaluated(record.manifest.comparison_scales)
    for entry in record.trace:
        if entry.kind != 'start':
            continue
        made = plan.declare_occurrence(
            entry.owner, entry.detail('args'), entry.t, entry.detail('references') or ()
        )
        for flow in made.flows:
            plan.joined_ever(flow)
    return plan


def stock_ledgers(program, record):
    """Keys of the planned stocks' ledgers that this record's manifest offers, including zeroes: of the
    plan of its reader (`Reader.of`)."""
    plan = Reader.of(record, program).plan
    for store in sorted(plan.stocks):
        key = plan.values[store].key
        ledger = Key(key.owner, (*key.steps, 'external'))
        if record.manifest.names(ledger):
            yield ledger


def evaluated_name(name):
    """The engine name of an evaluation of a reader (`Reader.read`, `Reader.reads`): the name itself,
    or the name of (a name, the rate on whose sides it was read), which a rate reads through a formula
    or a collection on the sides of its step (`Reader._evaluated`)."""
    return name[0] if isinstance(name, tuple) else name


def _note(entry):
    """The sides and the entries of an entry 'side' of a trace (`Recorder.note_sides`): ({the texts of a
    switch: its side}, {a keyed read: the engine name of its entry}), or None for an entry with none."""
    sides = {tuple(texts): int(side) for texts, side in entry.detail('sides') or ()}
    rows = dict(entry.detail('rows') or ())
    return (sides, rows) if sides or rows else None


class _Pending(Exception):
    """Reads that an evaluation of the reader asks for before the reader has their values: the reader
    finds those values first and evaluates again, so a long chain of formulas needs no recursion."""

    def __init__(self, names):
        super().__init__(names)
        self.names = tuple(names)


class Reader:
    """The values of one record at the times that a caller asks (see the module): each from what the
    record holds (`Record.unavailable`), else `Unavailable` with the reason; and, for each value that
    it evaluates at a time, what that evaluation read (`reads`). Each value at each time is found
    once, depth first with no recursion: an evaluation that asks for a read that is not known yet
    waits while the reader finds it (`_Pending`). Within the reader a value that has none at a time
    (an occurrence that has not started, a history that the record does not keep) is a `NoValue`,
    which a collection reads as "not a member yet"; `value` gives the reason as `Unavailable`.

    A record has one reader (`of`), which every read of it shares, and what it found once stays found
    for each later read: a value at a time follows from the record alone."""

    @classmethod
    def of(cls, record, program):
        """The reader of a record, made at its first read under a program and kept beside the record,
        which cannot change, as the record keeps the index of its histories (`Record.history`); a read
        under another program makes it again."""
        found = getattr(record, '_reader', None)
        if found is None or found.program is not program:
            found = cls(record, program)
            object.__setattr__(record, '_reader', found)
        return found

    def __init__(self, record, program):
        self.record, self.program = record, program
        self.plan = _plan_of(program, record)
        self.units = self.plan.units
        self.comparison_scales = dict(record.manifest.comparison_scales)
        self.comparison_time = None
        self.units.comparisons = Comparisons(
            self.units,
            record.manifest.numerics.comparison_factor,
            self._comparison_quantity,
        )

        # The definitions that the commits of the run gave values, from its trace: a value is read
        # with the definition that it had at the time of the read.
        self.definitions = self.plan.definitions_of(record.trace)
        # When each occurrence started, from the trace, which every record holds whole.
        self.starts = {}
        self.found = {}  # (engine name, time) -> its value, or the `NoValue` of a value that has none
        # (engine name, time) -> the engine names that its evaluation read, in order; a name is (a name,
        # a rate) for a read on the sides of the step of the rate (`evaluated_name`).
        self.read = {}
        # Each argument freezes what its expression actually read in the caller's transaction.
        # Use its unique parameter name as the identity of that evaluation, just as an
        # occurrence's id identifies a frozen evaluation at its finish.
        self.captures, self.replaced, self.finish_positions = {}, {}, {}
        # The sides and the entries that the steps of a way that moves read in each rate, from the time
        # of each entry 'side' of the trace (`Recorder.note_sides`): a rate -> (the times, the notes),
        # in the order of the trace; a note is None where no such step reads the rate on sides (`_note`).
        self.notes = {}
        for position, entry in enumerate(record.trace):
            if entry.kind == 'side':
                times, notes = self.notes.setdefault(entry.part, ([], []))
                times.append(float(entry.t))
                notes.append(_note(entry))
            elif entry.kind == 'finish':
                self.finish_positions[entry.owner] = (entry.t, position)
                for name, reads in entry.detail('reads') or ():
                    self.read[name, entry.owner] = reads
            elif entry.kind in ('commit', 'fire'):
                for name in entry.detail('argument_writes') or ():
                    self.replaced.setdefault(name, (entry.t, position))
            elif entry.kind == 'edit' and entry.detail('target') in self.captures:
                self.replaced.setdefault(entry.detail('target'), (entry.t, position))
            elif entry.kind == 'start':
                self.starts[entry.owner] = float(entry.t)
                arguments = entry.detail('arguments')
                if arguments is None:
                    continue
                for field, direct, dependencies in arguments[2]:
                    param = f'{entry.owner}.{field}'
                    self.captures[param] = (entry.t, position)
                    self.read[param, param] = direct
                    for name, others in dependencies:
                        self.read[name, param] = others
        self.kept = {}
        self._fits, self._listed = {}, None  # `history`
        self._always = {}  # the id of a node -> what every evaluation of it reads (`proofs.always`)
        self._sided = {}  # the ids of a node and of sides -> (the node, the node on those sides) (`_on_sides`)
        self._steps = {}  # an engine name -> whether it is a rate that reads a read by the time (`_stepping`)
        self._checked = {}  # a key that names a value -> its `Declaration` (`checked`)

    # ---- what a caller asks -------------------------------------------------------------------------

    def readings(self, paths, times):
        """One `Reading` for each path, in order, of its values at the times in their order (see
        `read`)."""
        times = tuple(times)
        found = []
        for path in paths:
            key = key_of(self.program, path)
            unit, scale = self.checked(key)
            values = tuple(in_unit(self.value(key, t), scale) for t in times)
            found.append(Reading(name_of(path) if isinstance(path, Key) else path, key, unit, values))
        return found

    def checked(self, key):
        """The declared unit and the scale of a record key that names a value of the record's program
        (`declaration`): one that a run of it holds, a property that the program leaves out (`absent`),
        or a value of an occurrence that the trace never starts, which `value` gives as not started;
        any other key is a KeyError that says why (`named`). The reader's plan holds the record's
        occurrences. Each key is checked once."""
        found = self._checked.get(key)
        if found is None:
            found = declaration(self.program, key)
            if '#' not in key.owner or key.owner in self.starts or found.what == 'ledger':
                _checked(self.plan, key, found)
            self._checked[key] = found
        return found.unit, found.scale

    def value(self, key, t):
        """The value of a record key at a time in canonical units, from what the record holds, else
        `Unavailable` with the reason: a time or a value that the record does not hold
        (`Record.unavailable`), an occurrence that has not started then (from the trace), a property
        that the program leaves out (`absent`), a value that cannot be read. A key that names no value
        is a KeyError (`checked`)."""
        t = float(t)
        self.checked(key)
        reason = self.refusal(key, t)
        if reason is not None:
            return Unavailable(reason)
        try:
            if key.store is not None:
                return self.ledger(key, t)
            value = self.at(name_of(key), t)
            if key.steps[-1] == 'capacity' and value == math.inf:
                why = absent(key, self._checked[key])
                if why is not None:
                    return Unavailable(why)
            return value
        except NoValue as problem:
            stopped = self.record.stopped()
            return Unavailable(str(problem) + (f': {stopped}' if stopped else ''))

    def comparison_floor(self, key, t):
        """The comparison scale of a record key's value at a time, in canonical units (docs/design/decisions.md, change
        29): its declared scale or one declared unit, or for a formula the largest contribution of
        the quantities that it reads. None for a value that is no number then, or for a ledger."""
        t = float(t)
        if key.store is not None or not isinstance(self.value(key, t), (int, float)):
            return None

        try:
            return float(self.units.comparisons.floor(nodes.ref(name_of(key)), nodes.const(0.0)))
        except (*FAILURES, TypeError):
            return None

    def refusal(self, key, t):
        """Why the reader gives no value of a record key at a time before it reads one: a time or a
        value that the record does not hold (`Record.unavailable`), an occurrence that has not
        started then, a property that the program leaves out (`absent`); None when `value` reads it,
        from its history or by an evaluation (`at`)."""
        reason = self.record.unavailable(key, t)
        if reason is None and '#' in key.owner and not self.started(key.owner, t):
            reason = f'{key.owner} has not started at {digits(t)} h'
        if reason is None and key.store is None and name_of(key) not in self.plan.values:
            reason = absent(key, self._checked.get(key) or declaration(self.program, key))
        return reason

    def ledger(self, key, t):
        """What edits brought into a store from outside up to time t (`Recorder.external`): the record
        keeps the ledger of every store that an edit changed by its end, whatever its request names,
        from its first edit, so a store with none, or a time before its first edit, took nothing from
        outside."""
        try:
            history = self.record.history(key)
        except KeyError:
            return 0.0
        return history.at(t) if history.pieces[0].t <= t else 0.0

    def started(self, owner, t):
        """Whether an occurrence has started at time t: its start is in the trace, at or before t."""
        start = self.starts.get(owner)
        return start is not None and start <= t

    def evidence_position(self, at):
        """A captured evaluation's place in the trace, or the settled end of a physical time."""
        if isinstance(at, str):
            return self.captures[at] if at in self.captures else self.finish_positions[at]
        return at, len(self.record.trace)

    def evidence_pair(self, name, at):
        """Identify a live evaluation by time or a frozen evaluation by its finishing occurrence. A read
        on the sides of a rate ((a name, the rate), `_evaluated`) is a live evaluation."""
        if isinstance(name, tuple):
            return name, at
        if isinstance(at, str) and (name, at) in self.read:
            return name, at
        if name in self.captures:
            position = self.evidence_position(at)
            if self.captures[name] <= position and (
                name not in self.replaced or position < self.replaced[name]
            ):
                return name, name
        owner = self.plan.occurrence_of(name)
        if (name, owner) in self.read and self.finish_positions[owner] <= self.evidence_position(at):
            return name, owner
        return name, at

    def reads(self, name, t):
        """The engine names that the evaluation of an engine name at a time read, after `at` found its
        value: what its formula asked for, the members and the entries that a collection read; none
        for a value read from its history. A rate that read a formula or a collection on the sides of
        its step names that read (a name, the rate) (`evaluated_name`), whose own reads this gives
        too."""
        return self.read.get(self.evidence_pair(name, t), ())

    def evaluates(self, name):
        """Whether the reader finds the value of an engine name by an evaluation of what it reads (a
        formula, a collection, the time of a change) rather than from its history."""
        value = self.plan.values.get(name)
        return value is not None and (
            name in self.plan.collections
            or self.plan.original(name).kind in (FORMULA, CHANGED)
            or name in self.definitions
        )

    def keys(self):
        """The keys of every value that the record lists, in the order of its histories (by key): each
        history that its manifest names, and each value that the reader works out (`evaluates`) whose
        key the manifest names and whose occurrence, if it has one, the trace started."""
        manifest = self.record.manifest
        found = {history.key for history in self.record.histories if manifest.names(history.key)}
        for name, value in self.plan.values.items():
            if value.key is None or not manifest.names(value.key) or not self.evaluates(name):
                continue
            owner = self.plan.occurrence_of(name)
            if owner is None or owner in self.starts:
                found.add(value.key)
        return sorted(found, key=lambda key: (key.owner, key.steps))

    def history(self, key):
        """The pieces of a record key's value: its history in the record, for a value that the reader
        reads from its history (and a ledger); for a value that it works out (`evaluates`), a fit of
        the values that it gives (`_fit`), made once. A KeyError for a key that the record does not
        list (`keys`)."""
        name = name_of(key) if key.store is None else None
        if name is None or not self.evaluates(name):
            return self.record.history(key)
        found = self._fits.get(key)
        if found is None:
            if self._listed is None:
                self._listed = set(self.keys())
            if key not in self._listed:
                raise KeyError(f'the record does not list {key}')
            found = self._fits[key] = self._fit(key, name)
        return found

    def _fit(self, key, name):
        """The pieces of a value that the reader works out, fitted as the recorder fits a formula
        (`Recorder.formula`), with the absolute tolerance and the crossing tolerance of the run
        (`Manifest.numerics`), to the values that the reader gives: from its start (an occurrence's
        start, else 0 h) to the end of the record, cut at the record's check times, at the pieces of the
        histories that it reads and at the entries `side` of the rates that it reads (`notes`); at the
        corners of a min, a max, a clip or an abs, found first;
        a yes/no and a text at each change. The reader takes the samples with its memory and its
        evidence set aside, so they enter neither (`_sampling`)."""
        with self._sampling():
            return self._fitted(key, name)

    @contextmanager
    def _sampling(self):
        """The reader with an empty memory and evidence, which it gets back after: what it finds in
        between, it forgets."""
        memory, evidence = self.found, self.read
        self.found, self.read = {}, {}
        try:
            yield
        finally:
            self.found, self.read = memory, evidence

    def _fitted(self, key, name):
        """The pieces of `_fit`, from the values that this reader gives."""
        value = self.plan.values[name]
        owner = self.plan.occurrence_of(name)
        start, end = (self.starts[owner] if owner is not None else 0.0), float(self.record.end)
        cuts = {start, end, *(float(t) for t in self.record.manifest.check_times if start < t < end)}
        dependencies = sorted(needed(self.plan, [name], self.definitions))
        epochs = {start}
        for other in dependencies:
            epochs.update(at for at, _ in self.definitions.get(other, ()) if start < at < end)
            # A rate that the steps of a way that moves read on sides changes where those change (`notes`).
            cuts.update(at for at in self.notes.get(other, ((),))[0] if start < at < end)
            try:
                pieces = self.record.history(self.plan.values[other].key).pieces
            except KeyError:
                continue
            cuts.update(float(piece.t) for piece in pieces if start < piece.t < end)
        cuts.update(epochs)
        # The value's own scale, as the run's (`Run.own_scale`): its declared scale, else its unit's.
        scale = self.comparison_scales.get(name)
        if scale is None:
            scale = self.units.scale(value.unit) if value.unit else 1.0
        scale = abs(scale)
        crossing = self.plan.numerics.crossing

        def tried(t):
            return self.value(key, t)

        def at(t):
            found = tried(t)
            if isinstance(found, Unavailable):
                raise NoValue(found.reason)
            return found

        def tolerance(t):
            found = tried(t)
            size = max(scale, abs(float(found))) if _line_number(found) else scale
            return np.array([self.plan.numerics.atol_factor * size])

        def rounding(t):
            """The error that the rounding of what the value reads gives at t (`_moved`): of each
            stored value that its evaluation reads there, which `read` follows down from it."""
            found = tried(t)
            if not _line_number(found):
                return 0.0
            leaves, stack, seen = {}, [name], set()
            while stack:
                other = stack.pop()
                if other in seen:
                    continue
                seen.add(other)
                reads = self.read.get((other, t))
                if reads is None:
                    leaves[other] = self.found.get((other, t))
                else:
                    stack.extend(reads)

            def moved(leaf, value):
                memory, evidence = self.found, self.read
                self.found = {(other, t): read for other, read in leaves.items() if _line_number(read)}
                self.found[leaf, t] = value
                self.read = {}
                try:
                    return self.at(name, t)
                finally:
                    self.found, self.read = memory, evidence

            return _moved(found, leaves, moved)

        def operand(expression, t):
            return lazily(expression, lambda other: self.at(other, t), self.units, t)

        first = tried(start)
        discrete = value.boolean or isinstance(first, (bool, str))
        layers = ()
        pieces = [] if end > start else [(start, first, 0.0)]  # a record that ends at the start
        for a, b in pairwise(sorted(cuts)):
            if not discrete and a in epochs:
                # A named formula has no public pieces of its own. Find its corners with the
                # surrounding expression, using the definitions in force on this span.
                layers = _layers(
                    {
                        other: binding.node
                        for other in dependencies
                        if (binding := self._definition(other, a)).kind == FORMULA
                    }
                )
            roots = _bend_times(layers, operand, a, b, tolerance(a), crossing) if layers else ()
            for lo, hi in pairwise(_fit_boundaries(a, b, roots, crossing)):
                if discrete:
                    pieces += _switches(tried, lo, hi, tried(lo), crossing)
                else:
                    pieces += _numbers(at, tried, lo, hi, tried(lo), tolerance(lo), crossing, rounding)
        last = tried(end) if end > start else first
        if end > start and not isinstance(last, Unavailable):
            # A piece at the record's end holds its value there, as a record's history does (`_finished`).
            pieces.append((end, last if discrete or not _line_number(last) else float(last), 0.0))
        return Recorder._history(key, pieces)

    # ---- the values of engine names ---------------------------------------------------------------

    def at(self, name, t):
        """The value of an engine name at a time, from its history, or for a formula, a collection or
        the time of a change from what it reads, in canonical units; `NoValue` for a value that has
        none then. Depth first, with no recursion (see the class)."""
        t = float(t)
        if self.definitions and self.comparison_time != t:
            # A literal operand reads the definitions of the time; no floor changes.
            self.units.comparisons.literals.clear()
        self.comparison_time = t
        stack, waiting = [name], set()
        while stack:
            top = stack[-1]
            if (top, t) in self.found:
                stack.pop()
                waiting.discard(top)
                continue
            try:
                self.found[top, t] = self._evaluate(top, t)
            except _Pending as pending:
                # The reads go first; a read that waits already reads this value: a cycle, which the
                # program's check refuses, and which the reader never loops on.
                waiting.add(top)
                for other in pending.names:
                    if other in waiting:
                        cycle = other[0] if isinstance(other, tuple) else other
                        raise SimulationError(f'{cycle} reads itself', kind='reads_itself') from None
                stack.extend(pending.names)
                continue
            except NoValue as problem:
                self.found[top, t] = problem
            stack.pop()
            waiting.discard(top)
        found = self.found[name, t]
        if isinstance(found, NoValue):
            raise found
        return found

    def _known(self, name, t):
        """A read of an evaluation: its value when the reader has it, else `_Pending`."""
        found = self.found.get((name, t), _Pending)
        if found is _Pending:
            raise _Pending((name,))
        if isinstance(found, NoValue):
            raise found
        return found

    def _comparison_quantity(self, name):
        """The run's floor of a value, which follows from the program alone, with its definition at the
        time of a comparison."""
        return self.plan.comparison_quantity(name, self._comparison_value)

    def _comparison_value(self, name):
        if name not in self.plan.values:
            return None
        return self._definition(name, self.comparison_time)

    def _definition(self, name, t):
        """The plan's value of an engine name with the definition that it had at time t."""
        found = self.definitions.get(name)
        if found is None:
            return self.plan.original(name)
        place = bisect_right(found, t, key=itemgetter(0)) - 1
        return found[max(place, 0)][1]

    def _evaluate(self, key, t):
        """The value of one engine name at a time, once what it reads is known; `_Pending` names a read
        that is not (see `at`). It keeps the names that the evaluation read (`reads`). A rate that the
        steps of a way that moves read on the sides of its switches and on the entries of its keyed reads
        (`notes`) has the value that the step in force at t used: its formula on those sides and entries
        (`_evaluated`), and what it reads through formulas and collections on them too, each under the
        key (its engine name, the rate), which is the name of that read in what the evaluation read
        (`evaluated_name`). So is a rate that reads a keyed read by the time over keys that the inputs
        fix, on any method (`_stepping`): its step reads that read at its key times, with no band. Where
        that value is the one that the comparison bands give, the evaluation keeps what the bands read;
        else it keeps what both read."""
        if isinstance(key, tuple):
            found, asked = self._evaluated(*key, t)
        else:
            found, asked = self._evaluated(key, None, t)
            if asked is not None and (self._note(key, t) is not None or self._stepping(key, t, asked)):
                sided, also = self._evaluated(key, key, t)
                if not _same(sided, found):
                    found, asked = sided, [*asked, *also]
        if asked is not None:
            self.read[key, t] = tuple(dict.fromkeys(asked))
        return found

    def _stepping(self, name, t, asked):
        """Whether `name` is a rate (`Plan.is_rate`) that reads a keyed read at its keys
        (`Plan.reads_at_keys`): a keyed read by the time over keys that the inputs fix, or one of members
        that change in a run by their natural keys. The step of the rate, on any method, reads it at its
        keys, with no band. If commits changed definitions, follow this evaluation's actual reads
        through the definitions of its time. The plan's original expansion can then be stale."""
        if self.definitions:
            if not self.plan.is_rate(name):
                return False
            pending, seen = list(asked), set()
            while pending:
                other = pending.pop()
                if other in seen:
                    continue
                seen.add(other)
                collection = self.plan.collections.get(other)
                if collection is not None:
                    if self.plan.reads_at_keys(other):
                        return True
                    if collection.dynamic:
                        # A dynamic read is a leaf of the rate's expansion (Plan.expanded).
                        continue
                pending.extend(self.read.get((other, t), ()))
            return False
        found = self._steps.get(name)
        if found is None:
            plan = self.plan
            value = plan.values.get(name)
            found = self._steps[name] = (
                value is not None
                and value.kind == FORMULA
                and plan.is_rate(name)
                and plan.reads_at_keys(name)
            )
        return found

    def _note(self, rate, t):
        """The sides and the entries that the step in force at time t read in the rate `rate` (the last
        entry 'side' of the rate at or before t, `Recorder.note_sides`): ({the texts of a switch: its side},
        {a keyed read: the engine name of its entry}), or None where no step of a way that moves read
        the rate on sides then."""
        found = self.notes.get(rate)
        if found is None:
            return None
        place = bisect_right(found[0], t) - 1
        return found[1][place] if place >= 0 else None

    def _on_sides(self, node, sides):
        """A node with each switch that `sides` names on its side (`integrate.branch_expression`), as a
        step that holds those sides evaluates it: found once for each node and sides."""
        found = self._sided.get((id(node), id(sides)))
        if found is None or found[0] is not node:
            signs = {
                pair: sides[texts] for pair in branch_keys(node) if (texts := switch_texts(pair)) in sides
            }
            found = (node, sides, branch_expression(node, signs) if signs else node)
            self._sided[id(node), id(sides)] = found
        return found[2]

    def _evaluated(self, name, rate, t):
        """The value of the engine name `name` at time t and the names that its evaluation read (None for
        a value read from its history), with the comparison bands, or, with `rate`, on the sides and the
        entries that the step in force at t read in that rate (`_note`): what it reads through a formula
        or a collection is read on them too, under the key (its engine name, `rate`)."""
        value = self._definition(name, t)
        note = None if rate is None else self._note(rate, t)
        asked = []

        def keyed(other):
            if (
                rate is not None
                and other in self.plan.values
                and (other in self.plan.collections or self._definition(other, t).kind == FORMULA)
            ):
                return other, rate
            return other

        def read(other):
            other = keyed(other)
            asked.append(other)
            return self._known(other, t)

        def ready(names):
            self._ready([keyed(other) for other in names], t)

        owner = self.plan.occurrence_of(name)
        collection = self.plan.collections.get(name)
        held = None if note is None or collection is None else note[1].get(name)
        if held is not None:
            # The entry that the step held: a keyed read gives its value (`Region.keyed`).
            try:
                found = read(held)
            except FAILURES as problem:
                found = Unavailable(str(problem))
        elif collection is not None and collection.dynamic:
            found = self._dynamic(name, t, read, ready, exact=rate is not None)
        elif collection is not None:
            found = self._derived(name, t, read, ready, exact=rate is not None)
        elif value.kind == CHANGED:
            found = self._changed(name, t, read)
        elif value.kind != FORMULA or (owner is not None and read(f'{owner}.active') is False):
            history = self._stored(value)
            if not history.pieces or t < history.pieces[0].t:
                # No value yet, which `History.at` would give as a plain LookupError.
                raise NoValue(f'{history.key} has no value at {t} h')
            return history.at(t), None
        else:
            # What the formula reads is read where its evaluation asks for it (`reads.py`): a read
            # that has no value then makes the formula unavailable, with its reason. What every
            # evaluation of it reads is found first, together.
            node = value.node if note is None else self._on_sides(value.node, note[0])
            sure = self._always.get(id(node))
            if sure is None:
                sure = self._always[id(node)] = always(node)
            ready(sure)
            try:
                found = lazily(node, read, self.units, t)
                found = bool(found) if value.boolean else found if isinstance(found, str) else float(found)
            except FAILURES as problem:
                found = Unavailable(str(problem))
        return found, asked

    def _stored(self, value):
        """The history that the record keeps of a value, or `NoValue`."""
        try:
            return self.record.history(value.key)
        except KeyError:
            raise NoValue(f'the record keeps no history of {value.key or value.name}') from None

    def _changed(self, name, t, read):
        """The last commit that changed the value by t, or its creation if no commit changed it."""
        stored = self.plan.changed[name]
        read(stored)  # it has a value at t, or the change has none
        history = self._stored(self.plan.values[stored])
        if isinstance(history, ChangeHistory):
            through = bisect_right(history.changes, t)
            if through:
                return history.changes[through - 1]
            raise NoValue(f'{history.key} has no value at {t} h')
        # Earlier records have only displayed pieces. Held readings expose their jumps exactly.
        # A fitted curve's seam can differ by roundoff, so retain the earlier numerical guard there.
        pieces = history.pieces
        last = bisect_right(pieces, t, key=_piece_time) - 1
        for k in range(last, 0, -1):
            previous, piece = pieces[k - 1], pieces[k]
            before, after = previous.at(piece.t), piece.value
            held = previous.curve is piece.curve is None and previous.rate == piece.rate == 0
            if held or isinstance(before, bool | str) or isinstance(after, bool | str):
                if before != after:
                    return piece.t
            elif abs(float(after) - float(before)) > SEAM_ROUNDOFF * max(1.0, abs(float(before))):
                return piece.t
        return pieces[0].t

    def _ready(self, names, t):
        """`_Pending` for the reads among `names` that the reader has not found yet: what an evaluation
        reads for sure is found before it runs, together, so that it runs again once for all of them
        (a collection of many entries, a formula of many terms)."""
        missing = [other for other in names if other != 't' and (other, t) not in self.found]
        if missing:
            raise _Pending(missing)

    def _dynamic(self, name, t, read, ready, exact=False):
        """A dynamic read at a time, from the recorded values of its members: what they project and
        the fields that say when each is a member are found first (`ready`). With `exact`, in a rate,
        a keyed read selects its member by its natural key with no band, as the step of the rate reads
        it (`collections.member_at`)."""
        plan = self.plan
        dynamic = plan.collections[name]
        try:
            if dynamic.source[0] == 'occurrences':
                members = plan.members_at(dynamic.source, read, t)
                # A natural lookup reads just the chosen member. A reduction consults the
                # visible members, including the latest start as evidence of their membership.
                if dynamic.op != 'at' or dynamic.by is not None or dynamic.keep is not None:
                    projected = (plan.project(m, dynamic.steps) for m in members if dynamic.steps)
                    ready((*dynamic.controls(members, plan), *projected))
                if members and not dynamic.steps:
                    read(f'{members[-1][1]}.started')
            else:
                ready(sorted(dynamic.reads(plan)))
                members = plan.members_at(dynamic.source, read, t)
            return dynamic.value(read, self.units, t, Members(members), plan, exact)
        except FAILURES as problem:
            return Unavailable(str(problem))

    def _derived(self, name, t, read, ready, exact=False):
        """A reduction or a keyed read at a time, from the recorded values of what it reads. Which
        entries it keeps is read from the predicate at the requested time. An immutable selection
        can be reused, crediting the same tested fields at each reading. What it reads
        for sure is found first: the tests, then the kept entries of a reduction,
        or the keys of a keyed read and its key; a keyed read reads only the entry that it selects. With
        `exact`, in a rate, a read by the time over keys that the inputs fix selects it at its key
        times (`Plan.stepped`)."""
        plan = self.plan
        derived = plan.collections[name]
        try:
            if name not in self.kept:
                ready([each for test in derived.tests if test is not None for each in always(test)])
                tested = []

                def selector(other):
                    tested.append(other)
                    return read(other)

                entries = derived.kept(selector, self.units)
                if plan.fixed_filter(name):
                    self.kept[name] = entries, tuple(dict.fromkeys(tested))
            else:
                entries, tested = self.kept[name]
                ready(tested)
                for other in tested:
                    read(other)
            members = Members(entries)
            if derived.selects and exact and plan.stepped(name):
                # A read by the time over keys that the inputs fix, in a rate, selects its entry at its
                # key times, with no band, as the step of the rate reads it (`Run.stepped_of`) and as
                # the history of the read holds it (`Recorder._lookup`).
                ready([derived.keys[k] for k in entries if isinstance(derived.keys[k], str)])
                index, _ = derived.index(read, self.units, entries)
                members = Members(entries, index, derived.stepped(entries, index))
            elif derived.selects:
                keys = [derived.keys[k] for k in entries if isinstance(derived.keys[k], str)]
                ready([*keys, *sorted(always(derived.key))])
            else:
                ready(derived.asked(members))
            return derived.value(read, self.units, t, members)
        except FAILURES as problem:
            return Unavailable(str(problem))


def read(record, program, paths, times):
    """The values of named paths at chosen times, each in its declared unit: one `Reading` for each
    path, in order, with a value for each time, in order. A formula, and a request, a capacity or an
    actual rate that is one, is evaluated at each time from the recorded values of what it reads (see
    the module). A value comes only from what the record holds; any other is `Unavailable` with the
    reason (`Reader.value`): a time before the run, after its horizon or after its stop; a value that
    the record does not hold; a value of an occurrence before its start; a formula whose reads the
    record does not hold. A path that names no value of the program is a KeyError. Every read of a
    record shares its reader (`Reader.of`)."""
    return Reader.of(record, program).readings(paths, times)
