"""The tolerances and the numerical limits of the engine: one home, and one name for each meaning.

The settings of a run are not here. They are `program.config.Numerics` (rtol, atol_factor, max_step,
max_evaluations, crossing), which a caller can set and which the plan holds (`Plan.numerics`). The
factor of the comparison band is one of them: `Numerics.comparison_factor`.

This module holds the numbers that no configuration sets: the tolerances of the numerical methods of
the engine and the limits of their work. Each number has a name that tells what it is for, and a
one-line text. Two numbers of one value and two meanings have two names. No other module of the engine
defines a number at module level, except a value that is not a tolerance, such as a code or a constant
of a formula (tests/architecture/test_numerics.py).
"""

import math
import sys
from fractions import Fraction

import numpy as np

# Release from a bound (`surfaces.released`).

RELEASE_FACTOR = 1e-12
"""A stock leaves its bound only by a net rate above this part of the gross traffic at it."""
RELEASE_EXACT_FACTOR = Fraction(1, 10**12)
"""RELEASE_FACTOR as an exact fraction, for the test of the individual rates (`surfaces.released_exactly`)."""
SUM_ROUNDOFF = 32 * np.finfo(float).eps
"""The roundoff of a float sum, as a part of its gross size (of a row: of its largest term)."""


# A stock on its bound (`allocation.StockFaces`), the band of a bound that a step leaves
# (`locate.bound_crossings`), and the band of a residue (`timeline.books`).


def bound_band(factor, floor, level):
    """The comparison band of a stock at one of its bounds (change 29): `factor`, the factor of the band
    (`Numerics.comparison_factor`), times the larger of `floor` and the size of the level. `floor` is the
    larger of the scale of the stock and the size of the bound. Also for arrays."""
    return factor * np.maximum(floor, np.abs(level))


def on_bound(level, bound, direction, factor, floor):
    """Whether a level is on a finite bound: in the comparison band of the stock there (`bound_band`),
    or past the bound. `direction` is -1 for a lower bound and 1 for an upper bound. This is the one test
    of a stock on its bound. Also for arrays."""
    return np.isfinite(bound) & (direction * (bound - level) <= bound_band(factor, floor, level))


def time_precision(t):
    """The precision of a float time t: half its spacing (`np.spacing`). The decimal that writes the
    float (`core.units.rational`) is within it of the float. The exact primitive of a request on the
    clock reads that decimal (`transfers.ClockLeg`), and a method reads the float. A located time is
    less precise: ROOT_TOLERANCE × (1 + |t|) (`residue_band`). Also for arrays."""
    return 0.5 * np.spacing(np.abs(t))


def residue_band(factor, floor, level, traffic=0.0, rate=0.0, t=0.0, mean=0.0, reads=()):
    """The band of a residue, by which the level of a stock may miss its target at a contact, or the
    bound on which a write puts it, an end of a move or an assignment, and by which the change of the
    level over a step of the books may miss the amounts of its legs (docs/design/decisions.md, change
    37): the largest of the band of the stock at the target or over the step (`bound_band`), the
    roundoff of the float sums that made the level or that the step compares, what the level moves
    within the precision of the time of a contact, and what the legs of a step move within the precision
    of the times at which it reads them.

    The sums add to the stock the amounts in and out of it, `traffic` in all. SUM_ROUNDOFF is the
    roundoff of a float sum as a part of its gross size, as for the net rate of a stock at its bound
    (`surfaces.released`): each addition rounds by at most half a unit in the last place of its result, so its
    32 units of the epsilon bound 64 additions of the gross size, more than the terms of a step (the
    twelve stages of an integrator and the level, or the terms of a closed form). The band of the stock
    covers the size of the level, and the roundoff that of the amounts.

    A step of the books (`Books._close`) compares its two levels with the amounts of the legs of the
    stock from the start of the instance, where the books last read it and at the end of the step: a
    float of the total of each leg there (`Way.transferred`), with its roundoff. Its `traffic` is the
    sum of the sizes of the two levels and of the four amounts (in and out, at both reads): after 1e8 L
    through a stock, an amount comes in steps of 1.5e-8 L.

    A step reads the amounts at two float times (`reads`): where the books last read the stock, and its
    end. An amount there misses by up to the rate of its leg times the precision of the time
    (`time_precision`): at 1e8 L/h and 1 h, 1.1e-8 L. `mean` is what went through the stock over the
    step, per hour. A rate that holds or moves on a line over the step is at most twice its mean at
    either end.

    The time of a contact is a float, which its locator puts within ROOT_TOLERANCE of the root,
    absolute and relative: brentq at that tolerance, the tightest relative one that it takes
    (`locate.crossing_time`, `locate.bound_crossings`), or closer, a bisection to adjacent instants
    or a closed form. That is ROOT_TOLERANCE × (1 + |t|), 4 to 12 units in the last place of a time
    from 1 h on, and a level that moves at `rate` there misses its target by up to `rate` times it.

    Float limits, no modeling tolerance: 0 where nothing went through the stock and nothing moves it."""
    read = 2 * np.abs(mean) * sum(time_precision(each) for each in reads)
    return np.maximum(
        np.maximum(bound_band(factor, floor, level), SUM_ROUNDOFF * traffic),
        np.maximum(np.abs(rate) * ROOT_TOLERANCE * (1 + np.abs(t)), read),
    )


# Integration (`continuous.integrate`, `continuous.rate_guard`).

ROOT_TOLERANCE = 4 * np.finfo(float).eps
"""The tolerances of solve_ivp's root location (`solve_event_equation` in scipy.integrate._ivp.ivp)."""
# A quarter of the tolerance, so that a step whose difference is a few times that of the step before
# it is still used.
STEP_AIM = 0.25
"""The difference of a step that the next step aims at, as a part of the tolerance (`next_limit`)."""
# A step longer than the check interval is read at each half of an interval inside it. Below two
# intervals that costs more evaluations of the field than the steps that it saves.
STEP_WORTH = 2.0
"""A step longer than the check interval is worth its reads from this many intervals (`next_limit`)."""
STEP_MARGIN = 0.9
"""The next step is this part of the step that would bring its difference to STEP_AIM (`next_limit`)."""
STEP_LEAST_DIFFERENCE = 1e-6
"""The least difference of a step that `next_limit` divides by: a smaller one lengthens the step no more."""
STEP_LONGEST_WAIT = 32
"""The most steps of the check interval that the solver takes before it tries a longer step again."""
# With the default crossing, a stalled segment has moved less than 1e-5 h in that many steps. This is
# what a rate that switches back and forth at a condition makes the solver do (`Limit.accepted`).
STALLED_STEPS = 1000
"""Accepted steps in a row, each shorter than the run's `crossing`, after which a segment is stalled."""
# The error of alpha is about the condition number times the relative error of the rates of change of the
# switches, the comparison factor (1e-9): below this, alpha has its first three digits.
SLIDING_CONDITION = 1e6
"""The largest condition number of the equivalent control of switches at rest at once (`surfaces.py`)."""
EPSILON = float(np.finfo(float).eps)
"""The roundoff of a float, of the rates of change of a switch and of the steps of its differences."""
PROOF_HALVINGS = 4
"""The most halvings of a step's proof cell before the rate guard retries the physical step."""

# Conditions and their crossings (`timeline.triggers`).

DIFFERENCE_ROUNDOFF = 64 * sys.float_info.epsilon
"""The roundoff of a difference, relative to its terms (the prediction of a comparison)."""
PREDICTION_HALVINGS = 4096
"""The most halvings of one step that the prediction of a comparison reads."""
# Two searches of one crossing from two origins place it apart by up to the crossing tolerance and the
# rounding of the read over the slope of the difference (`locate.spread`), which no tolerance bounds: the
# run takes that bound where it is due (`Triggers._due`), and the checked run finds each change of a
# prediction made again at or after the bound of the kept one. This tolerance is no bound of that
# distance: a change that a kept prediction misses moves its contact by far more than 1e-6 h.
KEPT_CONTACT = 1e-6
"""The hours, per hour of the time and one, by which a kept contact may differ from one searched again (the checked run)."""
# The rates of a step are known in an interval at each of its three stages. The quadratic through
# them is within the half-widths of the intervals times the sum of the absolute values of the
# Lagrange basis, which is below 5 on the step.
STAGE_BASIS_HALF = 2.5
"""Half the bound of the sum of the absolute Lagrange basis values of the stages of a step (`rate_guard`)."""
STAGE_ROUNDOFF = 16 * EPSILON
"""The roundoff of the quadratic through the stage rates, as a part of its absolute terms (`rate_guard`)."""
QUADRATURE_RELATIVE = 1e-13
"""The relative tolerance of the quadrature of a rate over a step (`transfers.certified_amount`)."""
QUADRATURE_PIECES = 50
"""The most pieces of that quadrature, and two more for each break point inside the step (`limit` of quad)."""
GAUSS_POINTS = 24
"""The points of the Gauss rule that measures the amount of a rate on the clock (`transfers._gauss_rule`)."""
GAUSS_EXACT_DEGREE = 2 * GAUSS_POINTS - 1
"""The degree to which that rule is exact, as n points are to 2n - 1: no higher polynomial is expanded."""
EXACT_POWER_MOST = 1024
"""The largest whole power that a polynomial on the clock takes exactly (`transfers._clock_polynomial`)."""
EXPONENT_SERIES = 1e-3
"""Below this size of their exponent, the integrals of exp over a piece take their series (`dense`)."""
EXP_FINITE = 709.0
"""exp of a float below this is finite; from it on, `dense._expm1` gives infinity."""

# The location of a contact (`locate`).

RADAU_SHORTEST_SPACINGS = 10
"""SciPy's Radau makes no step shorter than this many spacings of the floats at its time (`shortest_step`)."""
SHORT_ROOT_TOLERANCE = np.finfo(float).tiny
"""The absolute tolerance of the root search of a short interval from the time 0 (`locate._root`)."""
TURN_ROUNDOFF = 8 * EPSILON
"""The roundoff of the discriminant of the turns of a cubic, as a part of its terms (`locate._turns`)."""
CUBIC_ROUNDOFF = 8 * EPSILON
"""The roundoff of a cubic at a point, as a part of the sum of its absolute terms (`locate._signed`)."""
SIGNED_LEAST = math.ulp(0.0)
"""The size of a value of a cubic that rounds to zero but whose sign is exact (`locate._signed`)."""
ARRIVAL_ROOT_TOLERANCE = math.ulp(0.0)
"""The absolute tolerance of the root search of a first arrival of a cubic (`locate._first_arrival`)."""
ARRIVAL_ROOT_ITERATIONS = 1100
"""The most iterations of the root search of a first arrival of a cubic (`locate._first_arrival`)."""
ENCLOSURE_WIDENING = 1 + 4 * EPSILON
"""The factor that rounds the reach of a row over a step outward (`locate.bound_crossings`)."""
# The root of a line through two points is its start plus the quotient of a value and a difference of
# values times the length between them (`Line.root`): four roundings of half a unit in the last place
# of each result on that term, and one on the sum.
LINE_ROOT_ROUNDOFF = 4 * EPSILON
"""The roundoff of the root of a line through two points, as a part of its distance from the first and its size."""

# The switches of a step (`surfaces`).

LEAVING_STEP = math.sqrt(EPSILON)
"""The step of the difference by which a switch leaves its band, as a part of the time (`leaving`)."""
SLOPE_ROUNDOFF = 4 * EPSILON
"""The roundoff of the rate of change of a switch, as a part of its absolute parts (`Slope.along`)."""
DIFFERENCE_STEP = EPSILON ** (1 / 3)
"""The step of the one-sided difference of a switch, as a part of the time (`surfaces.difference`)."""
DIFFERENCE_OPERANDS_ROUNDOFF = 4 * EPSILON
"""The roundoff of the operands of that difference, as a part of their weighted sizes (`difference`)."""

# Local sharing (`sharing`, `timeline.network`).

# The sweeps of a group of rule E settle in a few rounds where the group has no ring, and
# geometrically where a pull goes round a ring of stocks: a ring that keeps 5/6 of a step at each
# sweep settles to 1e-14 in about 180 sweeps.
SHARING_SETTLED = 1e-14
"""A group of rule E has settled when no value moves by more than this part of its largest value."""
SHARING_SWEEPS = 2000
"""The most sweeps of the iteration of one group of rule E (`sharing.general`)."""
SHARING_AGREE = 1e-9
"""Two answers of rule E that differ by no more than this part of their size are one (`sharing._agree`)."""
# The standard model of floats with gradual underflow (Higham, Accuracy and Stability of Numerical
# Algorithms, 2.1): an operation gives fl(x op y) = (x op y)(1 + d) + e, with |d| <= 2^-53 and
# |e| <= 2^-1075, half the least subnormal. e is not zero only for a product or a quotient whose result
# is subnormal (a sum and a difference are exact there), and then d is zero. So beyond its relative
# error, a value that n such operations make is off by n halves of the least subnormal at most, and
# each of two answers by the least subnormal for each operation that can make it (`sharing._band`).
UNDERFLOW_ROUNDOFF = float(np.finfo(float).smallest_subnormal)
"""The least subnormal float, 2^-1074: twice the absolute error of a product or quotient that underflows."""
SHARING_EXACT_PART = 1e-9
"""The tolerance of the exact search of rule E in floats: this part of 1 plus the sum of its numbers."""
# A step of the exact search of rule E (a term that a flow tries, a solve of the levels of a leaf) takes
# 10 to 70 microseconds, so that the search of one part takes at most about a third of a second. Past the
# limit, the part takes the state that its sweeps reach, with a note (`sharing._swept`).
SHARING_SEARCH = 5000
"""The most steps of the exact search of rule E of one part (`sharing._Search`)."""
OPEN_DIRECTION_STEP = 1000
"""How far out a point of a set of sides goes along each axis from the middle of its corners (`_points`)."""
# No float holds the served fraction of a smaller request (one over it overflows), and only underflow
# makes one, such as the request of a rate that decays toward zero over a long run (9 e^-t L/h at
# 708 h). Nor does it size a part.
CLAIM_FLOOR = float(np.finfo(float).tiny)
"""A request at or below this, the smallest normal float, is no claim (`network.is_claim`)."""
REQUEST_MOST = np.finfo(float).max
"""The upper end of the range of the request of an end, which is finite: the largest float (`Sparse`)."""

# The solve library (`solve`).

EXACT_REFINEMENTS = 2
"""The steps of refinement, against residuals in extended precision, of one exact solve (`solve.exact`)."""
EXACT_DENSE = 64
"""A system of at most this many unknowns is factorized dense, where SuperLU costs more (`solve.exact`)."""
EXACT_MET = 1e-13
"""An exact answer meets a row or a bound to this part of the size of its terms (`Kept.mend`, `distance`)."""
EXACT_PIVOTS = 16
"""The most pivots from a basis whose exact vertex breaks its program to one that meets it (`Kept.mend`)."""
HIGHS_MISS = 10.0
"""An optimum that misses its program by more than this many primal tolerances is no answer (`Kept.run`)."""
HIGHS_TIGHT = 1e-10
"""The tightest tolerances of HiGHS (`Kept.tight`), and the most that a basis may miss by (`ranked.exact`)."""
# The precision of an answer of the solve library: an optimum is kept to it (`solve.ranked`), and a
# declared solver reads its answers to it (`timeline.declared`): a net rate within it of its store's
# traffic may be the roundoff of the solver.
HIGHS_FEASIBILITY = 1e-7
"""HiGHS's primal feasibility tolerance (its default), relative to the size of the terms."""
RANKED_DUAL = 1e-9
"""A reduced cost or a dual above this is not zero (`solve.ranked`)."""
FAIR_DUAL = 1e-9
"""A dual above this holds its claim (`solve.fair`)."""
FAIR_SMALL_GAIN = np.sqrt(HIGHS_TIGHT)
"""Below this, a tight fractional tolerance loses over half its digits in a rate (`solve.fair`)."""
DISTANCE_FIRST_WEIGHT = 1.0
"""The first proximal weight of a coordinate with no weight (`solve.distance`)."""
DISTANCE_LAST_WEIGHT = 1e-3
"""The last proximal weight of a coordinate (`solve.distance`)."""
DISTANCE_SETTLED_STEPS = 3
"""A proximal problem solved in this many Newton steps lowers the weight (`solve.distance`)."""
DISTANCE_WEIGHT_STEP = 10.0
"""The proximal weight falls by this factor each time that it is lowered (`solve.distance`)."""
DISTANCE_MET = 1e-9
"""A row is met when its residual is below this times (1 + the size of its terms) (`solve.distance`)."""
DISTANCE_FIXED_MET = 1e-6
"""A row of fixed columns alone holds to this times (1 + its size): the ranks met it (`solve.distance`)."""
DISTANCE_EXACT_ROUNDS = 8
"""The most active sets that the exact answer of a distance stage tries (`solve.distance`)."""
DISTANCE_BOUND_WEIGHT = 1e8
"""A coordinate at a bound weighs (1 + this) times more in the Newton system (`solve.distance`)."""
DISTANCE_REGULARIZATION = 1e-14
"""The regularization of the Newton system (`solve.distance`)."""
DISTANCE_LM_ORDERS = (-14, -4)
"""The decimal orders between which the Levenberg-Marquardt regularization follows the residual."""
DISTANCE_REFINEMENTS = 2
"""The steps of iterative refinement of a solve by LDL' (`solve.distance`)."""
DISTANCE_LDL_ERROR = 1e-10
"""A solve by LDL' whose backward error is above this goes to SuperLU for the stage (`solve.distance`)."""
ANSWER_CHECK = 1e-6
"""The end checks of a row, a bound and a fair level, relative to the size of the terms (`solve.solver`)."""

# The record (`timeline.record`).

FIT_DEGREE = 8
"""The degree of the Chebyshev fit of a piece of a recorded value."""
FIT_LINE_PARTS = 16
"""A series each of whose higher terms is within this part of its allowance is a line (`record._piece`)."""
LAG_GAUSS_POINTS = FIT_DEGREE // 2 + 1
"""The points of the Gauss rule of the mean of a lag: exact on a piece of a fit, to degree 2n - 1."""
FIT_SHORTEST = 1e-9
"""A piece shorter than this, in hours, is not cut again: it holds what the fit gives."""
FIT_RELATIVE = 1e-12
"""A fit holds a value to its tolerance, or to this part of its largest size in the piece (its roundoff)."""
FIT_MOST_CUTS = 4096
"""The most cuts of one value in one fit: a value that needs more is a failure (`record.fitted`)."""
# A float holds a time only to its spacing there, so a value that moves at a rate r is sampled only to
# within about r times that spacing. In the same way, a value holds what it reads only to the spacing
# of each read, and near a time where it stops having a value (a logarithm of a level less a
# threshold) that rounding grows without a bound: a check allows this many times that error too
# (`record.fitted`).
FIT_SAMPLED = 4
"""The spacings of a float time, times the rate of the value, that a check of a fit allows."""
FIT_LEAST_TOLERANCE = 1e-300
"""The least tolerance of the fit of a stock: the tolerance of a stock of size zero is zero."""
FIT_RATE_TOLERANCE = 1e-9
"""The tolerance of the fit of a rate for which the recorder holds none (`Sparse._record`)."""
SEAM_ROUNDOFF = 1e-12
"""Two fitted pieces change a value at their seam only past this part of the larger of 1 and the value."""

# Distributions (`timeline.chance`).

TAIL_DEPTH = 50.0
"""A tail's density counts until it falls by e^-TAIL_DEPTH: no moment then changes by a part in 1e20."""
TAIL_GAUSS_POINTS = 64
"""The points of the Gauss rule of the moments of a normal truncated to an interval (`chance._tail`)."""
SERIES_DONE = 1e-17
"""A series of a moment of a distribution ends at a term below this part of its sum (`chance._excess`)."""

# Studies (`sampling`).

MOST_SAMPLES = 100_000
"""The most samples of one study (`sampling.SamplingSettings`)."""
