"""The parts of the integration loop (`napkin/engine/continuous/loop.py`) that a run cannot show
alone, and the band exit of a held comparison (`integrate.switch_time`).

- The rate of the dense solution of a Radau step (`solvers.radau_rate`), against a difference quotient
  of the dense solution itself.
- The difference of a step from its field at a read of the step cap (`loop.apart`), by hand.
- The longest next step (`loop.next_limit`, `loop.Limit`): the fourth power of the step, and the wait
  for a longer step.

The runs that the step cap must see through (a short pulse inside a long quiet time, a crossing in a
long step) are in `test_timeline_long_steps.py`.
"""

import math

import numpy as np
import pytest
from scipy.integrate import Radau

import napkin.engine.continuous.integrate as integrate
from napkin.core.errors import digits
from napkin.engine.continuous import loop
from napkin.engine.failures import SimulationError
from napkin.engine.numerics import STEP_AIM, STEP_LONGEST_WAIT
from napkin.engine.solvers import radau_rate
from napkin.engine.timeline import Plan
from napkin.expressions import evaluate
from napkin.program import build as b
from napkin.program.config import Configuration, Request
from tests.texts import read

# ---- the step cap: the field against the dense solution, and the limit of the next step ----------

TIGHT = {'rtol': 1e-9, 'atol': 1e-12}


def test_the_rate_of_the_dense_solution_is_the_derivative_of_the_dense_solution():
    """`slope` reads the polynomial of SciPy's dense output of a Radau step. The oracle is a
    difference quotient of the dense solution itself."""
    solver = Radau(lambda t, y: [-y[0] * y[0], math.cos(t) - y[1]], 0.0, [1.0, 0.5], 10.0, **TIGHT)
    for _ in range(12):
        solver.step()
    solution = solver.dense_output()
    width = solution.t - solution.t_old
    for part in (0.1, 0.37, 0.5, 0.82, 0.99):
        at, h = solution.t_old + part * width, 1e-6 * width
        quotient = (solution(at + h) - solution(at - h)) / (2 * h)
        assert radau_rate(solution, at) == pytest.approx(quotient, rel=1e-6, abs=1e-9)


def test_the_difference_of_a_step_is_the_step_times_the_gap_between_field_and_rate_in_tolerances():
    """`apart` for one quantity, by hand. The dense solution is 3 + 2x + x² - x³ with x the part
    of a step of length 4 from t = 10: at t = 12, x = 1/2, its value is 4.125 and its rate is
    (2 + 2x - 3x²) / 4 = 0.5625. With a field of 0.6 there, the gap is 0.0375; over the step that is
    0.15; the tolerance of the value is 1e-3 + 1e-2 × 4.125 = 0.04225."""
    from types import SimpleNamespace

    solution = SimpleNamespace(t_old=10.0, h=4.0, order=2, Q=np.array([[2.0, 1.0, -1.0]]))
    state = np.array([4.125])
    assert radau_rate(solution, 12.0) == pytest.approx([0.5625], rel=1e-14)

    def apart(solution, field, state, rows=None):
        rate = radau_rate(solution, 12.0)
        return loop.apart(solution.h, np.array(field), rate, np.array(state), 1e-2, 1e-3, rows)

    far = apart(solution, [0.6], state)
    assert far == pytest.approx(4.0 * 0.0375 / 0.04225, rel=1e-12)
    # Two quantities: the root of the mean of the squares of the two.
    two = SimpleNamespace(t_old=10.0, h=4.0, order=2, Q=np.array([[2.0, 1.0, -1.0], [0.0, 0.0, 0.0]]))
    far = apart(two, [0.6, 0.0], [4.125, 1.0])
    assert far == pytest.approx(4.0 * 0.0375 / 0.04225 / math.sqrt(2), rel=1e-12)

    # The rows that the check compares: the second quantity, far from its field, is not compared.
    def rows(field):
        return np.array([True, False])

    far = apart(two, [0.6, 9.0], [4.125, 1.0], rows)
    assert far == pytest.approx(4.0 * 0.0375 / 0.04225, rel=1e-12)
    # No row to compare: no difference.
    assert apart(two, [0.6, 9.0], [4.125, 1.0], lambda field: np.array([False, False])) == 0.0


def test_the_next_step_brings_the_difference_to_its_aim_by_the_fourth_power_of_the_step():
    """The difference of a step grows as the fourth power of its length. So after a step of 100
    with a difference of 16 times the aim, the next one is half as long, with the margin of 0.9;
    with a difference at the aim it is as long, with the margin. A longest step of less than two
    check intervals is not worth its checks: the limit is the check interval. The limit of the
    solver itself is the most."""
    aim = STEP_AIM
    assert loop.next_limit(100.0, 16 * aim, 1.0, math.inf) == pytest.approx(0.9 * 50.0)
    assert loop.next_limit(100.0, aim, 1.0, math.inf) == pytest.approx(0.9 * 100.0)
    assert loop.next_limit(100.0, aim, 1.0, 30.0) == 30.0
    assert loop.next_limit(2.0, 16 * aim, 1.0, math.inf) == 1.0
    assert loop.next_limit(100.0, math.inf, 1.0, math.inf) == 1.0
    assert loop.next_limit(100.0, math.nan, 1.0, math.inf) == 1.0


def short_steps_until_longer(limit):
    """The steps of the check interval that a limit takes before it allows a longer step."""
    count = 0
    while limit.allowed == limit.check:
        limit.short()
        count += 1
        assert count < 1000
    return count


def test_the_wait_for_a_longer_step_doubles_with_each_fall_to_the_check_interval_in_a_row():
    """A step of 1.9 check intervals whose difference is 1.7 is not used, and a step that is a
    quarter as long as the fourth root of 0.25 / 1.7 gives is not worth its checks: the limit is
    the check interval. After the first such step, one step of the interval brings the limit to
    two intervals, as with no wait. After each further one in a row the wait is twice as long, to
    the longest wait; so where a longer step fails each time, the steps that are not used are one
    in that many, and not one in two."""
    limit = loop.Limit(1.0, math.inf)
    assert limit.allowed == math.inf
    waits = []
    for _ in range(9):
        limit.unused(1.9, 1.7)
        assert limit.allowed == 1.0
        waits.append(short_steps_until_longer(limit))
        assert limit.allowed == 2.0
    assert waits == [min(2**k, STEP_LONGEST_WAIT) for k in range(9)]
    # A long run of such a part of a solution: one step in the longest wait and one is lost.
    steps = lost = 0
    for _ in range(200):
        limit.unused(1.9, 1.7)
        lost += 1
        steps += 1 + short_steps_until_longer(limit)
    assert lost / steps == pytest.approx(1 / (STEP_LONGEST_WAIT + 1))


def test_a_longer_step_that_is_used_but_allows_no_longer_step_waits_as_one_that_is_not_used():
    """A step of 1.6 intervals with a difference of 0.9 is used, but the step that its difference
    allows is shorter than two intervals: the limit is the check interval, and the wait grows as
    after a step that is not used. The two kinds count in one row."""
    limit = loop.Limit(1.0, math.inf)
    waits = []
    for k in range(6):
        if k % 2:
            limit.unused(1.9, 1.7)
        else:
            limit.used(1.6, 0.9)
        assert limit.allowed == 1.0
        waits.append(short_steps_until_longer(limit))
    assert waits == [1, 2, 4, 8, 16, 32]


def test_a_longer_step_that_allows_a_longer_step_ends_the_wait():
    """After five falls to the check interval the wait is 32 steps. A step of 40 intervals with a
    difference at the aim is used and allows a step of 36: the limit follows it at once, and the
    next fall to the check interval waits one step again."""
    limit = loop.Limit(1.0, math.inf)
    for _ in range(5):
        limit.unused(1.9, 1.7)
        short_steps_until_longer(limit)
    limit.unused(1.9, 1.7)
    for _ in range(7):
        limit.short()
    assert limit.allowed == 1.0  # still in its wait
    limit.used(40.0, STEP_AIM)
    assert limit.allowed == pytest.approx(36.0)
    limit.unused(1.9, 1.7)
    assert short_steps_until_longer(limit) == 1


def test_a_limit_is_never_over_the_longest_step_of_the_solver():
    """With a longest step of the solver of 30 intervals, a limit is 30 at the most; with a longest
    step of the check interval itself it stays there."""
    limit = loop.Limit(1.0, 30.0)
    assert limit.allowed == 30.0
    limit.used(100.0, STEP_AIM / 16)
    assert limit.allowed == 30.0
    limit.unused(25.0, 16 * STEP_AIM)
    assert limit.allowed == pytest.approx(0.9 * 12.5)
    for _ in range(10):
        limit.short()
    assert limit.allowed == 30.0
    held = loop.Limit(1.0, 1.0)
    for _ in range(10):
        held.short()
        assert held.allowed == 1.0


def test_a_step_of_the_cap_whose_end_the_clock_rounds_up_is_used_as_it_is():
    """A step of one check interval from 63.97036435826961 h ends at 64.97036435826962 h, as the solver
    adds the two: from 64 h the times of the clock are twice as far apart, and the sum rounds up, so
    the step is one rounding longer than the interval. The cap uses it as a step of the interval, with
    no read inside. A read there that finds the step too far from its field sets the limit to the
    interval again, and the solver takes the same step again, with no end (the bench family `stiff`
    at size 2)."""
    start = 63.97036435826961
    end = start + 1.0
    assert end - start > 1.0

    def field(solution):
        raise AssertionError('the cap reads inside a step of the interval')

    cap = loop.Cap(1.0, field, 1e-6, 1e-9, 1e-9)
    assert cap.used(None, start, end)


def test_one_read_stands_for_a_still_step_that_starts_on_the_clock_of_the_cap():
    """The step starts at the seventh half of a cap of 1/6 h. The quotient of that time and the half cap
    rounds to less than 7, so the seventh half is the first that the cap looks at: it is not inside the
    step. A field that changes only with the state is read once in a step where no state moves."""
    half = (1 / 6) / 2
    start = 7 * half
    assert start / half < 7
    solver = Radau(lambda t, y: 0.0 * y, start, [1.0], start + 10.0, first_step=2.0)
    solver.step()
    solution, asked = solver.dense_output(), []

    def field(_):
        return lambda times, states: (asked.append(t) or np.zeros(1) for t in times.tolist())

    cap = loop.Cap(1 / 6, field, 1e-6, 1e-9, 1e-9, timeless=True)
    assert cap.used(solution, start, solver.t)
    assert asked == [8 * half]


def test_a_stop_writes_its_time_with_the_digits_that_tell_it_from_every_other_time():
    """Two times one rounding apart, which `:g` writes alike (`5`), are two times in the message of a
    stop, and each reads back as itself; a whole number has no `.0`, and a time of NumPy is a number."""
    times = [5.0, math.nextafter(5.0, 6.0), 1.0000001, 1.0000002, 1e-12, 123456.5]
    texts = [loop.stopped(np.float64(t), 'why') for t in times]
    assert len(set(texts)) == len(times)
    shown = [text.removeprefix('The run stops at t = ').removesuffix(' h: why') for text in texts]
    assert [float(each) for each in shown] == times
    assert shown[:2] == ['5', '5.000000000000001']


def test_the_stall_rule_and_a_failed_evaluation_write_their_times_as_a_stop_does():
    """Their times have the digits of a stop (`napkin.core.errors.digits`): two times one rounding apart, which
    `:g` writes alike, are two texts, each with the digits of its time."""
    times = [5.0, math.nextafter(5.0, 6.0)]
    crossing = math.nextafter(1e-8, 1.0)
    reasons = [loop.stall_reason(crossing, np.float64(t)) for t in times]
    assert len(set(reasons)) == 2
    assert all(
        digits(t) in reason and digits(crossing) in reason for t, reason in zip(times, reasons, strict=True)
    )
    for t in times:
        with pytest.raises(SimulationError) as stopped:
            loop._shorter(ValueError('no value'), 1e-9, 1e-8, np.float64(t))
        assert stopped.value.kind == 'evaluation' and digits(t) in str(stopped.value)


# ---- the band exit of a held comparison ------------------------------------------------------------


@pytest.mark.parametrize('direction', [-1, 1])
def test_a_held_comparison_leaves_at_the_first_value_outside_its_closed_band(direction):
    """a moves away from zero at twice the band of the pair (a, 0) an hour: it is inside the closed
    band at 0.5 h and outside it at the next float after 0.5 h, where the switch is."""
    model = b.Builder({'person': {'people': 1}, 'h': {'time': 1}})
    model.entity('s', b.value('a', 'person', 5, lower=0))
    units = Plan.of(model.finish(), Configuration(Request(10))).units
    pair = read('s.a'), read("q(0, 'person')")
    width = units.comparisons.band_floor(*pair)

    def reader(at):
        return lambda node: evaluate(node, {'s.a': direction * 2 * width * at}, units)

    edge = math.nextafter(0.5, 1)
    assert integrate.switch_time(pair, reader, 0, 1, units, 0) == edge
    assert integrate.switch_time(pair, reader, 0, 0.5, units, 0) is None
