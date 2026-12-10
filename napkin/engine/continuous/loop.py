"""The one integration loop of the moving methods: the solver, and one accepted step of it with its
events (docs/audit/README.md, 3.2).

A method supplies its field (the rates that the solver integrates), its watches (the sources of the
events of a step) and its booking. The loop owns what is the same for every method:

- the only construction of a solver (`solver`): SciPy's Radau. A solver starts from the state of the
  step of its way: the time, the levels, and the size of its first step (`last_step`), the next step
  that a solver of the way chose after its last step that its bound did not cut. At each moment, each
  way books its step through the moment, and its solver goes. A step that goes on past the band of
  the moment keeps the rest, and the next step starts a new solver at its end; any other step ends at
  the moment, and the next step starts a new solver there (`Sparse.cut`). A way that a checkpoint
  makes again holds the same step and starts from the same state, so a run that resumes makes the
  steps of the run that did not stop (docs/design/decisions.md, change 39);
- one accepted step (`accept_step`): the rate guard steps the solver (`rate_guard.step`). A trial state
  never stops the run: where the rates fail at a state that the solver tries inside a step, the loop
  takes the step again, shorter (to an event of the method that explains the failure, or half as
  long), and only a failure in a step shorter than the time between two moments stops the run, at the
  last state that the solver accepted (`FAILED`). A failure of the solver stops the run. The books of
  each step hold its change of the stores to the tolerance of Newton's iteration
  (`CollocationRates.settle`), or the loop takes the step again: from its own stage values, and then
  half as long;
- the step cap (`Cap`): the field at each half of the cap inside a long step, and the conditions
  at each cap (`reads`);
- the stall rule (`stalled`): after `STALLED_STEPS` accepted steps in a row, each shorter than the
  time between two moments that the run tells apart (`Numerics.crossing`), the run stops with the kind
  `chattering` where it stands, at the start of the last of them;
- the events: each watch reads the dense solution of the step and the state that the solver accepted at
  its end, where the next step starts, and the first event ends the step. The loop takes a step that
  an event ends before the end of the solver's step, and whose nodes past the event read a field of
  another kind, again from its start to the event, and reads the events of the step taken again
  (`_again`): its dense solution and its books read no node past that event. A kink (`KINK`: where
  the sharing of the step changes which limit binds) is such an event: it ends the step and not its
  segment;
- the progress rule: a segment whose first event is at its start stops the run with the kind
  `no_progress`;
- the shape of a pending step (`Step`).
"""

import math
from typing import Any, NamedTuple

import numpy as np
from scipy.integrate import Radau

from ...core.errors import ExpressionError, digits
from ...program.config import Numerics
from ..failures import SimulationError, is_budget
from ..numerics import (
    STALLED_STEPS,
    STEP_AIM,
    STEP_LEAST_DIFFERENCE,
    STEP_LONGEST_WAIT,
    STEP_MARGIN,
    STEP_WORTH,
)
from ..solvers import radau_rate
from . import rate_guard
from .scipy_adapter import end_at, fast_reads, next_step, restart_newton, retry_shorter, snapshot

# What an evaluation of the rates raises where it fails: a value that cannot be evaluated, a setting that
# the run refuses (a capacity below zero), a problem with no answer.
FAILED = (SimulationError, ExpressionError, ArithmeticError)
# The kind of the event of a watch where the sharing of a step changes which limit binds: the values of
# the flows have a kink there (`Sparse._kinks`). It ends the step, and the segment goes on.
KINK = 'kink'


class Step(NamedTuple):
    """A pending step: from `start` to `end`, its dense `solution`, the state `y` at `end`, and whether
    its segment `ended` there, at an event other than a kink."""

    start: float
    end: float
    solution: Any
    y: np.ndarray
    ended: bool


def stopped(t, why):
    """How a method says that the run stops at time t, and why. The time has the digits that tell it
    from every other time (`digits`): `5 h`, `5.000000000000001 h`."""
    return f'The run stops at t = {digits(t)} h: {why}'


def stall_reason(crossing, first):
    """Why a stalled solver stops the run: the one wording of the stall rule, with its times as `stopped`
    writes them."""
    return (
        f'the steps of the solver stayed shorter than {digits(crossing)} h for '
        f'{STALLED_STEPS} steps in a row, from t = {digits(first)} h'
    )


def solver(field, t, y, until, *, step, rtol, atol, sparsity):
    """The solver of a segment from the state `y` at time `t` toward `until`: SciPy's Radau on `field`,
    with the sparse pattern of its Jacobian. Its first step is `step` (`last_step`, see `accept_step`),
    as far as `until` at most; with no such step, Radau selects its first step."""
    first_step = None if step is None else min(step, until - t)
    return Radau(field, t, y, until, first_step=first_step, rtol=rtol, atol=atol, jac_sparsity=sparsity)


def stalled(counter, start, end, crossing):
    """The stall rule, for an accepted step from `start` to `end`: True when this step and the
    `STALLED_STEPS - 1` accepted steps before it are each shorter than `crossing`. `counter` holds
    `brief`, the accepted steps in a row that are shorter than `crossing`, and `brief_from`, the start
    of the first of them. A longer step starts the count again. A step that the solver does not accept
    does not change the count."""
    if end - start >= crossing:
        counter.brief, counter.brief_from = 0, None
        return False
    if not counter.brief:
        counter.brief_from = float(start)
    counter.brief += 1
    return counter.brief >= STALLED_STEPS


def apart(length, field, rate, state, rtol, atol):
    """How far the solution of a step of `length` is from the field at a time inside the step, from
    the field there and the rate of the solution there: their difference times the length of the
    step, in the solver's own norm (the root of the mean of the squares of the differences, each
    over `atol + rtol * |state|`). The error of the solution in the step is no more than this
    difference added up over the step, so a value of 1 or less at each time says that the solution
    is within the tolerance of the solver in the whole step.

    A step that the solver accepts has a small value between its own points when the field is
    smooth there. The value is large where the field changes between those points in a way that
    they do not see: a short pulse, or a switch of a rate inside the step."""
    scale = atol + rtol * np.abs(state)
    difference = length * (field - rate) / scale
    return math.sqrt(difference.dot(difference)) / difference.size**0.5


def departure(fun, solution, at, state, rtol, atol, rows=None):
    """`apart` for the dense solution of one Radau step: the field is asked for at the time. `rows`, a
    function of the field there, gives the mask of the stores to compare; by default, all of them. With
    no store to compare, the difference is zero."""
    field, rate = fun(at, state), radau_rate(solution, at)
    if rows is not None:
        mask = rows(field)
        if not mask.any():
            return 0.0
        atol = atol[mask] if np.ndim(atol) else atol
        field, rate, state = field[mask], rate[mask], state[mask]
    return apart(solution.h, field, rate, state, rtol, atol)


def next_limit(length, far, check, ceiling):
    """The longest step after a step of `length` whose largest difference is `far`: the difference
    grows as the fourth power of the step, so this is the step that brings it to `STEP_AIM`, with a
    margin; the check interval when that is not worth more than the interval; `ceiling` at the most."""
    longest = (
        STEP_MARGIN * length * (STEP_AIM / max(far, STEP_LEAST_DIFFERENCE)) ** 0.25
        if math.isfinite(far)
        else 0.0
    )
    return min(ceiling, longest) if longest >= STEP_WORTH * check else min(ceiling, check)


class Limit:
    """The longest step that the solver can take next, from its steps so far: `allowed`. `check` is
    the interval at which the engine reads the segment, and `ceiling` the longest step of all.

    - A step longer than the check interval that is used sets the limit from its largest
      difference (`next_limit`).
    - A step that is not used does the same from the difference that was too large. When that
      holds the solver at the check interval, the limit grows again (to two intervals, then by
      what the steps show) after `wait` steps of the interval at most. The wait is one step after
      a first step that is not used. It doubles with each further one, to `STEP_LONGEST_WAIT` at the
      most, until a longer step is used and allows a longer step after it: in a part of the
      solution where a longer step fails each time, about one step in `STEP_LONGEST_WAIT` is lost,
      and not each second one.

    It also counts the accepted steps in a row that are shorter than `moment`, the time between two
    moments that the engine tells apart (`accepted`): after `STALLED_STEPS` of them, the segment is
    stalled. A run gives its own (`Numerics.crossing`); the default is that of a configuration."""

    def __init__(self, check, ceiling, moment=Numerics.crossing):
        self.check, self.ceiling, self.allowed = check, ceiling, ceiling
        self.moment = moment
        self.wait, self.after = 0, 1
        # The accepted steps in a row that are shorter than a moment, and the time at which the
        # first of them started.
        self.brief, self.brief_from = 0, None

    def accepted(self, start, end):
        """The solver accepted a step from `start` to `end`. True when the segment is stalled
        (`loop.stalled`)."""
        return stalled(self, start, end, self.moment)

    def short(self):
        """A step of the check interval at most was taken."""
        if self.wait > 0:
            self.wait -= 1
        if self.wait == 0:
            self.allowed = min(self.ceiling, 2 * self.allowed)

    def used(self, length, largest):
        """A step of `length`, longer than the check interval, is used: `largest` is its largest
        difference."""
        self.allowed = next_limit(length, largest, self.check, self.ceiling)
        if self.allowed > self.check:
            self.wait, self.after = 0, 1
        else:
            self.wait, self.after = self.after, min(2 * self.after, STEP_LONGEST_WAIT)

    def unused(self, length, far):
        """A step of `length` is not used: its difference `far` is too large."""
        self.allowed = next_limit(length, far, self.check, self.ceiling)
        if not self.allowed > self.check:
            self.wait, self.after = self.after, min(2 * self.after, STEP_LONGEST_WAIT)


class Cap:
    """The step cap of one solver (`Numerics.max_step`, the `resolution` of a model): the interval at
    which the loop reads the field and the conditions of a segment inside a long step. It does not
    limit the steps of the solver: what its steps show sets the longest next step (`Limit`).

    A step of the cap at most is used as it is: one that ends at the start plus the cap on the clock, as
    the solver adds the two, is such a step, also where the sum rounds up. The limit is the cap at the
    least, so the solver always gets a step that the loop uses. Inside a longer step, at each multiple
    of half the cap on the clock of the run (a resumed run reads at the same times), the loop compares
    the field with the rate of the dense solution (`departure`). Where they are too far apart, the
    loop does not use the step: the solver goes back to the start of the step, with a shorter limit
    (`retry_shorter`). A method reads its conditions at each multiple of the cap (`reads`).

    `field(solution)` gives the field of the reads inside the step of the dense `solution`: a function
    of the time and the state. It can keep what does not move in that step (`Sparse._read_field`,
    `MovingDeclared._read_field`). `rows`, when given, is a function of the field at a read that gives
    the mask of the stores to compare there. The field must give the same rate as the field of the
    solver for each of these stores.

    A field is `timeless` when it changes only with the state. In a step whose solution does not move
    (each coefficient of its polynomial is zero), such a field is the same at each time of the step,
    so the first read stands for all of them."""

    def __init__(self, interval, field, rtol, atol, moment, rows=None, timeless=False):
        self.interval, self.field, self.rtol, self.atol, self.rows = interval, field, rtol, atol, rows
        self.timeless = timeless
        self.limit = Limit(interval, math.inf, moment)

    def used(self, solution, start, end):
        """Whether the loop uses the step of the dense `solution` from `start` to `end`."""
        if not end > start + self.interval:
            self.limit.short()
            return True
        field = self.field(solution)
        half, largest = self.interval / 2, 0.0
        k = math.floor(start / half) + 1
        once = self.timeless and not np.any(solution.Q)
        while (at := k * half) < end:
            if at > start:
                far = departure(field, solution, at, solution(at), self.rtol, self.atol, self.rows)
                if not far <= 1.0:
                    self.limit.unused(end - start, far)
                    return False
                largest = max(largest, far)
                if once:
                    break
            k += 1
        self.limit.used(end - start, largest)
        return True


def reads(start, end, cap):
    """The times at which a step from `start` to `end` reads its conditions: its start, each multiple
    of the step cap inside it, on the clock of the run, and its end."""
    times = [start]
    k = math.floor(start / cap) + 1
    while (at := k * cap) < end:
        if at > start:
            times.append(at)
        k += 1
    times.append(end)
    return times


def rate_failure(at, problem):
    """What stops the run where the rates have no value at the time `at`, for the failure `problem` of
    their evaluation: a `SimulationError` as it is, another failure with the kind `evaluation`."""
    if isinstance(problem, SimulationError):
        return problem
    return SimulationError(f'Rate evaluation failed at {digits(at)} h: {problem}', kind='evaluation')


def _shorter(problem, tried, crossing, at):
    """The longest step after `problem` in a step of length `tried` from the time `at`, a failed
    evaluation at a trial state or books that miss the change of the step: half as long. A problem in a
    step that is not longer than `crossing`, or of the budget of evaluations, stops the run at `at`
    (`rate_failure`)."""
    if tried > crossing and not is_budget(problem):
        return tried / 2
    raise rate_failure(at, problem) from None


def accept_step(
    solver,
    watches,
    *,
    guard,
    counter,
    crossing,
    failed,
    first,
    cap=None,
    capture=None,
    accepted=None,
):
    """One accepted step of `solver`, and the `Step` that it makes pending, with its events.

    - The rate guard steps the solver with `guard`. The states at which the solver evaluates the rates
      inside a step are trial states, and a trial state never stops the run: where an evaluation fails
      there (`FAILED`), the step is made again from its start, half as long as the step that the
      solver tried. A failure in a step that is not longer than `crossing` stops the run at the start of
      the step, the last state that the solver accepted: a `SimulationError` as it is, another failure
      with the kind `evaluation`. The budget of evaluations stops the run at once, and a failure of the solver with
      `integration_failed`.
    - `cap` (a `Cap`, or None) checks the field inside a step longer than the step cap, once the books
      of the step hold (`capture`), so that its limit counts each step once. A step that it does not
      use is made again from its start, shorter.
    - The stall rule counts the step on `counter` (`stalled`), which a checkpoint keeps: the count
      goes on across the segments and through a resume. A stalled solver stops the run where it
      stands, at the start of the step that stalls it, with the kind `chattering`, and `failed(t, why)`
      says what the method did there.
    - After a step that ends before the bound of the solver, the size that the solver chose for its
      next step goes to `counter.last_step`: the first step of the next solver of the way (`solver`),
      which a checkpoint keeps. A step that its bound cuts (the end of a window, a moment) does not
      change it, as the size chosen after it follows the cut.
    - `capture` (a `CollocationRates`, or None) takes the rates of the step from its dense solution,
      and its books hold the change of the stores of the step to the tolerance of Newton's iteration
      (`CollocationRates.settle`). Where the rates that Newton's last iteration sampled would make them
      miss it by more, it reads them again at the stage values that the step accepted: states that
      the solver tried, where a failed evaluation makes the step again, as above. Where those still
      make them miss it, the step is taken again at its length from those stage values, where Newton's
      iteration goes on (`restart_newton`), and where that step still misses, half as long. Books
      that miss in a step that is not longer than `crossing` stop the run at its start with the kind
      `integration_failed`.
    - Each watch, `watch(solution, start, end, y)`, gives the events of the step on its dense solution:
      (time, owner, kind). `y` is the state that the solver accepted at the end of the step, where its
      next step starts, which can differ from the dense solution there by their roundoff: a face that
      only that state passes is met at the end (`locate.bound_crossings`), so no step starts past a
      face that the step before it did not meet. The first event ends the step there, and its segment
      unless it is a kink.
    - The run keeps a step that an event ends more than `crossing` before the end of the solver's step
      only to that event. Where a node of the step past the event read a field of another kind than
      the step before it (`CollocationRates.stops`: a leg that moves at the start of the step stops
      there, as a request below zero counts as zero at a trial state), the step is taken again from
      its start to the event (`_again`), once: its dense solution, its samples and its books are those
      of a step that ends there. The watches read the step taken again, and its events are those of the
      step. Its solution differs from the first by the tolerance of the solver, so it finds the event at
      its end or just before it, or none (it ends short of the event), and a later step goes on from
      its end. Where it ends at the crossing of a face, its dense solution and the state that the
      solver accepted there can lie on the two sides of the face: the face is met at its end, as
      above. Where the condition of an event only touches zero (a level at its goal, to its
      roundoff), the step taken again can find it well before its end, and its nodes past it are kept.
      The stall rule and `counter.last_step` count the first step.
      Where no leg stops (a switch, a key and a held comparison keep their side through a segment, so
      the nodes past their change read the same field), or with no capture (MovingDeclared, whose
      record reads the field along the part that it keeps and whose books are a part of its state),
      the step is kept as it is.
    - A kink (`KINK`) inside the step, where its sharing changes which limit binds, makes the step
      taken again from its start to its first event wherever that is inside the step, with a capture
      or without one: past the kink each node reads the values of the flows on the other side of it,
      and the record of a flow draws its piece of the step through the nodes. The step taken again
      ends where the solver stands: a kink that its watches find in it is the kink that it was taken
      to, which is the event at its end where it finds no other. A kink ends the step, and its segment
      goes on with the solver: the decision of the segment holds on both sides of it.
    - Where no event ends the segment, `accepted(end, y)` tests the state that the solver accepted at
      the end of the step, where it evaluated the rates.
    - The progress rule: a segment that ends at or before `first`, its start, stops the run with the
      kind `no_progress`, and `failed(t, why, events)` names the events there."""
    ceiling = solver.max_step
    start, end, solution, held = _take(solver, guard, crossing, ceiling, cap=cap, capture=capture)
    if cap is None:
        solver.max_step = ceiling  # a failed evaluation shortens its own step only
    if stalled(counter, start, end, crossing):
        raise SimulationError(failed(start, stall_reason(crossing, counter.brief_from)), kind='chattering')
    if end < solver.t_bound:
        counter.last_step = float(next_step(solver))
    y = solution(end)
    events = [event for watch in watches for event in watch(solution, start, end, solver.y)]
    cut = min((at for at, _, _ in events), default=end)
    kinks = [event for event in events if event[2] == KINK and event[0] < end]
    stops = start < cut < end - crossing and capture is not None and capture.stops(solution, cut)
    if start < cut < end and (kinks or stops):
        start, end, solution = _again(solver, held, cut, solution, guard, crossing, capture)
        y = solution(end)
        # The step taken again ends where the solver stands: at the kink that it was taken to, short of
        # it, or at an event of another kind that it finds.
        events = [event for watch in watches for event in watch(solution, start, end, solver.y)]
        events = [event for event in events if event[2] != KINK]
        first_kink = next((event for event in kinks if event[0] == cut), None)
        if first_kink is not None and not events and end == cut:
            events = [first_kink]
    if capture is not None:
        capture.finish(solution)
    ended = any(kind != KINK for _, _, kind in events)
    if not ended and accepted is not None:
        accepted(end, solver.y)
    if events:
        end = min(at for at, _, _ in events)
        y = solution(end)
    if ended and end <= first:
        at_start = [event for event in events if event[0] <= end]
        raise SimulationError(failed(end, 'Integration made no progress', at_start), kind='no_progress')
    return Step(start, end, solution, np.array(y, dtype=float), ended), events


def _again(solver, held, cut, solution, guard, crossing, capture):
    """Take the step of `solver` that its event at `cut` ends again, from its start to `cut`: (its
    start, its end, its dense solution). `held` is what the solver held before the step (`snapshot`),
    and `solution` the dense solution of the step, where Newton's iteration of the step taken again
    starts (`restart_newton`). The solver keeps the bound of its interval. The step taken again obeys
    the rules of a step (`_take`) but the cap: the step that the cap used holds it."""
    bound, longest = solver.t_bound, solver.max_step
    retry_shorter(solver, held, longest)
    end_at(solver, cut)
    start, end, solution, _ = _take(solver, guard, crossing, longest, capture=capture, guess=solution)
    end_at(solver, bound)
    solver.max_step = longest
    return start, end, solution


def _take(solver, guard, crossing, ceiling, *, cap=None, capture=None, guess=None):
    """One step of `solver` by the rules of `accept_step`: the rate guard, the trial states, the books
    and the cap. Gives (its start, its end, its dense solution, what the solver held before it). The
    solver's steps are `ceiling` long at most, or as `cap` allows. Newton's iteration of each try starts
    at the dense solution `guess` where one is given, but where the books take the step again from its
    own stage values."""
    shorter = math.inf  # the longest step after a failed evaluation at a trial state, or books that miss
    restart = None  # the solution of a step whose books miss, taken again from its stage values
    while True:
        solver.max_step = min(ceiling if cap is None else cap.limit.allowed, shorter)
        # What the solver holds before the step: a step replaces it and changes nothing in place.
        held = snapshot(solver)
        if restart is not None or guess is not None:
            restart_newton(solver, guess if restart is None else restart)
        try:
            message = rate_guard.step(solver, guard)
        except FAILED as problem:
            shorter = _shorter(problem, min(next_step(solver), solver.max_step), crossing, solver.t)
            retry_shorter(solver, held, shorter)
            restart = None
            continue
        if solver.status == 'failed':
            raise SimulationError(
                stopped(solver.t, f'the solver failed ({message})'), kind='integration_failed'
            )
        start, end = solver.t_old, solver.t
        solution = fast_reads(solver.dense_output())
        try:
            settled = capture is None or capture.settle(solver, solution)
        except FAILED as problem:
            shorter = _shorter(problem, end - start, crossing, start)
        else:
            if settled:
                if cap is None or cap.used(solution, start, end):
                    return start, end, solution, held
                retry_shorter(solver, held, cap.limit.allowed)
                restart = None
                continue
            if restart is None:  # the books miss: the step again, from the stage values that it accepted
                restart, shorter = solution, end - start
                retry_shorter(solver, held, shorter)
                continue
            missed = SimulationError(
                stopped(
                    start,
                    "the books of a step miss its change by more than the tolerance of Newton's iteration",
                ),
                kind='integration_failed',
            )
            shorter = _shorter(missed, end - start, crossing, start)
        retry_shorter(solver, held, shorter)
        restart = None
