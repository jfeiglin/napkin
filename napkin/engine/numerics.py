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

import sys
from fractions import Fraction

import numpy as np

# Release from a bound (`departure`).

RELEASE_FACTOR = 1e-12
"""A stock leaves its bound only by a net rate above this part of the gross traffic at it."""
RELEASE_EXACT_FACTOR = Fraction(1, 10**12)
"""RELEASE_FACTOR as an exact fraction, for the test of the individual rates (`departure.refined`)."""
SUM_ROUNDOFF = 32 * np.finfo(float).eps
"""The roundoff of a float sum, as a part of its gross size (of a row: of its largest term)."""


# A stock on its bound (`allocation.StockFaces`), and the band of a bound that a step leaves
# (`continuous.dense.bound_crossings`).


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
STEP_LONGEST_WAIT = 32
"""The most steps of the check interval that the solver takes before it tries a longer step again."""
# With the default crossing, a stalled segment has moved less than 1e-5 h in that many steps. This is
# what a rate that switches back and forth at a condition makes the solver do (`Limit.accepted`).
STALLED_STEPS = 1000
"""Accepted steps in a row, each shorter than the run's `crossing`, after which a segment is stalled."""
# Both estimates clear the band, or both stay inside it, by this many times their difference, plus
# the solver's embedded error.
CURVED_CHEAP_SAFETY = 4.0
"""Two cheap estimates settle a curved comparison only by this many times their difference."""
# Four DOP853 steps of 12 and the first rate. Nearly all take one step. A rejected step counts too, so
# a trial that needs more uses the cheap estimates (`CurvedMotion`).
CURVED_REFINED_EVALUATIONS = 49
"""The most rate evaluations of the refined trial of a curved comparison, which is tried first."""
# The estimates of 1, 2, 4 ... steps use at most about 12 × 63 rate evaluations at a contact.
CURVED_FINEST_STEPS = 32
"""The equal steps of the finest cheap estimate of a curved comparison (`CurvedMotion.change`)."""
PROOF_HALVINGS = 4
"""The most halvings of a step's proof cell before the rate guard retries the physical step."""

# The method of a connected set (`timeline.plan`).

COMPONENT_MOST_STORES = 150
"""The most stores of a set that the engine's own rule gives to Component (`plan.choose`)."""

# Conditions and their crossings (`timeline.triggers`).

DIFFERENCE_ROUNDOFF = 64 * sys.float_info.epsilon
"""The roundoff of a difference, relative to its terms (the prediction of a comparison)."""
PREDICTION_HALVINGS = 4096
"""The most halvings of one step that the prediction of a comparison reads."""
JUST_AFTER = 1e-6
"""The hours after now at which a condition is read "just after"."""

# Local sharing (`timeline.selection`, `timeline.network`).

SHARING_LEVEL_KEPT = 1e-9
"""A claim rises above its fair level only by more than this part of it; a level at or below it is zero."""
SHARING_ROW = 1e-9
"""A row of local sharing holds to this part of the size of its terms."""
SHARING_BREAK = 1e-12
"""Rank 4 of local sharing takes a row that the point breaks by more than this part of its terms."""
SHARING_NOISE = 1e-2
"""The roundoff of a term, as a part of SHARING_BREAK times the largest unknown of the part."""
SHARING_STEPS = 50
"""The most steps of rank 4 of local sharing, for each unknown and row of the part."""
SHARING_ROOM = 1024
"""A fair level moves out by at most this many times HiGHS's tolerance on it (`selection._least_room`)."""
SHARING_HALVINGS = 40
"""The halvings of the room that a fair level takes, down to the least (`selection._least_room`)."""
# No float holds the served fraction of a smaller request (one over it overflows), and only underflow
# makes one, such as the request of a rate that decays toward zero over a long run (9 e^-t L/h at
# 708 h). Nor does it size a part.
CLAIM_FLOOR = float(np.finfo(float).tiny)
"""A request at or below this, the smallest normal float, is no claim (`network.is_claim`)."""

# A declared solver (`timeline.declared`).

SOLVE_PRECISION = 1e-7
"""The precision of an answer of the solve library, relative to its size."""
# The library keeps each optimum and each fair level to about 1e-7 (RANKED_KEPT, FAIR_LEVEL_KEPT),
# which the distance step may take, and checks its answer to this (ANSWER_CHECK).
POLISH_ON_BOUND = 1e-6
"""An answer this near a bound or a row's side, relative to their size, holds it exactly (`polished`)."""

# The solve library (`solve`).

HIGHS_MISS = 10.0
"""An optimum that misses its program by more than this many primal tolerances is no answer (`Kept.run`)."""
HIGHS_TIGHT = 1e-10
"""The tightest tolerances that HiGHS takes, for a second run whose duals must be exact (`Kept.tight`)."""
RANKED_DUAL = 1e-9
"""A reduced cost or a dual above this is not zero (`solve.ranked`)."""
RANKED_KEPT = 1e-7
"""An optimum is kept to this, relative to the size of its terms (HiGHS's feasibility, `solve.ranked`)."""
RANKED_ON_BOUND = 1e-9
"""A value this near its bound, relative to the bound's size, rests on it (`solve.ranked`)."""
FAIR_DUAL = 1e-9
"""A dual above this holds its claim (`solve.fair`)."""
FAIR_LEVEL_KEPT = 1e-7
"""A held claim keeps its level to this, the feasibility tolerance of HiGHS (`solve.fair`)."""
FAIR_FULL = 1e-9
"""A t* within this of one serves every pending claim in full (`solve.fair`)."""
FAIR_BASIS_UPDATES = 100
"""The updates of a factorization of the basis before HiGHS factorizes it again (`solve.fair`)."""
FAIR_SMALL_GAIN = np.sqrt(HIGHS_TIGHT)
"""Below this, a tight fractional tolerance loses over half its digits in a rate (`solve.fair`)."""
DISTANCE_FIRST_WEIGHT = 1.0
"""The first proximal weight of a coordinate with no weight (`solve.distance`)."""
DISTANCE_LAST_WEIGHT = 1e-3
"""The last proximal weight of a coordinate (`solve.distance`)."""
DISTANCE_SETTLED_STEPS = 3
"""A proximal problem solved in this many Newton steps lowers the weight tenfold (`solve.distance`)."""
DISTANCE_MET = 1e-9
"""A row is met when its residual is below this times (1 + the size of its terms) (`solve.distance`)."""
DISTANCE_STALLED_MET = 1e-7
"""Or below this, HiGHS's tolerance, to which the ranks met the rows, once the distance step stalls."""
DISTANCE_STALL_STEPS = 10
"""Newton steps that do not halve the largest residual make a stall (`solve.distance`)."""
DISTANCE_FIXED_MET = 1e-6
"""A row of fixed columns alone holds to this times (1 + its size): the ranks met it (`solve.distance`)."""
DISTANCE_BOUND_WEIGHT = 1e8
"""A coordinate at a bound weighs (1 + this) times more in the Newton system (`solve.distance`)."""
DISTANCE_REGULARIZATION = 1e-14
"""The regularization of the Newton system (`solve.distance`)."""
DISTANCE_REFINEMENTS = 2
"""The steps of iterative refinement of a solve by LDL' (`solve.distance`)."""
DISTANCE_LDL_ERROR = 1e-10
"""A solve by LDL' whose backward error is above this goes to SuperLU for the stage (`solve.distance`)."""
ANSWER_CHECK = 1e-6
"""The end checks of a row, a bound and a fair level, relative to the size of the terms (`solve.solver`)."""
ANSWER_ROUNDOFF = 64 * np.finfo(float).eps
"""A change of an answer this small, of its reference scales, is roundoff (`solve.solver`)."""

# HiGHS through linprog (`continuous.highs`).

LINPROG_CHECK = np.sqrt(1e-9) * 10
"""linprog's check of a solution (`_check_result`), with its default tolerance of 1e-9."""

# The record (`timeline.record`).

FIT_DEGREE = 8
"""The degree of the Chebyshev fit of a piece of a recorded value."""
FIT_SHORTEST = 1e-9
"""A piece shorter than this, in hours, is not cut again: it holds what the fit gives."""
FIT_RELATIVE = 1e-12
"""A fit holds a value to its tolerance, or to this part of its largest size in the piece (its roundoff)."""
FIT_MOST_CUTS = 4096
"""The most cuts of one value in one fit: a value that needs more is a failure (`record.fitted`)."""
# A float holds a time only to its spacing there, so a value that moves at a rate r is sampled only to
# within about r times that spacing.
FIT_SAMPLED = 4
"""The spacings of a float time, times the rate of the value, that a check of a fit allows."""

# Distributions (`timeline.chance`).

TAIL_DEPTH = 50.0
"""A tail's density counts until it falls by e^-TAIL_DEPTH: no moment then changes by a part in 1e20."""

# Studies (`sampling`).

MOST_SAMPLES = 100_000
"""The most samples of one study (`sampling.SamplingSettings`)."""
