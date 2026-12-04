"""The helpers that the numerical methods share for SciPy's Radau (`napkin/engine/solvers.py` and
`napkin/engine/continuous/scipy_adapter.py`).

`radau_rate` gives the rate of the solution of one step, and `retry_shorter` puts a solver back at the
start of the step that it has just taken. The oracles are closed forms: the solution of each problem
here is known, so a helper is judged against the mathematics, never against another solver.
"""

import itertools
import math

import numpy as np
import pytest
from scipy.integrate import Radau

from napkin.engine.continuous.scipy_adapter import retry_shorter, snapshot
from napkin.engine.solvers import radau_rate

RTOL, ATOL = 1e-8, 1e-10
# How far a solution may be from the closed form, in units of the error that the tolerances ask for at
# each step. The global error of a run adds the errors of its steps, so the factor is above 1.
SLACK = 200


class Problem:
    """`y' = fun(t, y)` from `y0` at `t0` to `t_end`, whose solution `exact(t)` is known."""

    def __init__(self, fun, t0, y0, t_end, exact):
        self.fun, self.t0, self.t_end, self.exact = fun, t0, t_end, exact
        self.y0 = np.asarray(y0, dtype=float)


def decay():
    """One value that decays: y = y0 e^(-k t)."""
    k = 0.7
    return Problem(lambda t, y: -k * y, 0.0, [3.0], 5.0, lambda t: np.array([3.0 * math.exp(-k * t)]))


def stiff():
    """Two values with rates of -1 and -10,000, mixed by a matrix that is not orthogonal: the closed
    form is the sum of the two modes."""
    v = np.array([[1.0, 1.0], [0.3, -2.0]])
    lam = np.array([-1.0, -1.0e4])
    a = v @ np.diag(lam) @ np.linalg.inv(v)
    c = np.linalg.solve(v, np.array([2.0, 1.0]))
    return Problem(lambda t, y: a @ y, 0.0, [2.0, 1.0], 4.0, lambda t: v @ (c * np.exp(lam * t)))


def logistic():
    """A value that grows to a limit: y = K / (1 + (K / y0 - 1) e^(-r t))."""
    r, cap, y0 = 1.3, 8.0, 0.25
    return Problem(
        lambda t, y: r * y * (1 - y / cap),
        0.0,
        [y0],
        9.0,
        lambda t: np.array([cap / (1 + (cap / y0 - 1) * math.exp(-r * t))]),
    )


def forced():
    """A decay that a sine drives, from a time that is not zero: y' = -a y + sin(t)."""
    a, t0, y0 = 2.0, 1.0, 0.4

    def particular(t):
        return (a * math.sin(t) - math.cos(t)) / (a * a + 1)

    c = (y0 - particular(t0)) * math.exp(a * t0)
    return Problem(
        lambda t, y: -a * y + math.sin(t),
        t0,
        [y0],
        7.5,
        lambda t: np.array([c * math.exp(-a * t) + particular(t)]),
    )


def cubic():
    """A rate that reads only the time: y = t^3, with a second value that reads the first."""
    return Problem(
        lambda t, y: np.array([3 * t * t, y[0]]),
        0.0,
        [0.0, 1.0],
        2.0,
        lambda t: np.array([t**3, 1 + t**4 / 4]),
    )


problems = pytest.mark.parametrize('make', [decay, stiff, logistic, forced, cubic])


def solver_of(problem):
    return Radau(problem.fun, problem.t0, problem.y0, problem.t_end, rtol=RTOL, atol=ATOL)


def allowed(exact):
    """The distance from the closed form that the tolerances allow, with the slack of a whole run."""
    return SLACK * (RTOL * np.abs(exact) + ATOL)


@problems
def test_the_rate_of_a_step_is_the_derivative_of_its_solution(make):
    """`radau_rate(dense, at)` is the derivative of the solution of the step at `at`. Two oracles.

    - The sum of the rate over a part of the step is the change of the solution over that part. The
      solution of a step is a polynomial of a degree of 3, so six points of Gauss and Legendre give the
      sum of its rate with no error but roundoff.
    - The rate of the closed form at the time, `fun(at, exact(at))`. What the engine reads is the rate
      times the length of the step: that product is within the tolerances of the product for the
      closed form, as the solution of the step is."""
    problem = make()
    solver = solver_of(problem)
    points, weights = np.polynomial.legendre.leggauss(6)
    while solver.status == 'running':
        solver.step()
        dense, length = solver.dense_output(), solver.t - solver.t_old
        size = np.abs(dense(solver.t_old)) + np.abs(solver.y) + ATOL
        for first, last in ((0.0, 1.0), (0.1, 0.6), (0.5, 1.0)):
            low, high = solver.t_old + first * length, solver.t_old + last * length
            middle, half = (low + high) / 2, (high - low) / 2
            total = sum(w * radau_rate(dense, middle + half * x) for x, w in zip(points, weights)) * half
            assert np.all(np.abs(dense(high) - dense(low) - total) <= 1e-9 * size), (low, high)
        for part in (0.0, 0.25, 0.5, 0.9, 1.0):
            at = solver.t_old + part * length
            exact = problem.exact(at)
            true = np.asarray(problem.fun(at, exact), dtype=float)
            rate = radau_rate(dense, at)
            assert np.all(np.abs(rate - true) * length <= allowed(exact)), (at, rate, true)
    assert solver.status == 'finished'


@problems
def test_a_step_that_is_taken_again_starts_where_it_started_and_is_no_longer_than_its_limit(make):
    """`retry_shorter(solver, held, limit)` forgets the last step. The next step starts at the same
    time from the same state and is no longer than the limit; the work of the forgotten step stays in
    the counts; the steps still join, the last ends exactly at the end, and the run is still the
    closed form within the tolerances. Each fourth step of the first forty is taken again here, with a
    quarter of its length, and the last step of the run twice."""
    problem = make()
    solver, steps, again, ends = solver_of(problem), [], 0, 0
    state = problem.y0
    while solver.status == 'running':
        held = snapshot(solver)
        solver.step()
        step = (solver.t_old, solver.t, solver.y)
        finished = solver.status == 'finished'
        if (len(steps) % 4 == 3 and again < 10) or (finished and ends < 2):
            again, ends = again + 1, ends + finished
            before, limit = (solver.nfev, solver.njev, solver.nlu), (solver.t - solver.t_old) / 4
            retry_shorter(solver, held, limit)
            # The work of the forgotten step stays in each count.
            assert solver.status == 'running' and (solver.nfev, solver.njev, solver.nlu) == before
            solver.step()
            # The length is a difference of two times: it has the roundoff of the times.
            assert solver.t_old == step[0] and solver.t - solver.t_old <= limit + 4 * np.spacing(solver.t)
            scale = np.abs(state) + ATOL
            assert np.all(np.abs(solver.dense_output()(solver.t_old) - state) <= 1e-9 * scale)
            after = (solver.nfev, solver.njev, solver.nlu)
            assert all(a >= b for a, b in zip(after, before)) and after[0] > before[0]
            solver.max_step = np.inf
            step = (solver.t_old, solver.t, solver.y)
        steps.append(step)
        state = step[2]
        assert len(steps) < 100_000
    assert again > 2 and ends == 2 and steps[0][0] == problem.t0 and steps[-1][1] == problem.t_end
    for earlier, later in itertools.pairwise(steps):
        assert later[0] == earlier[1] and later[1] > later[0]
    # The error of a run adds the errors of its steps, and each step that is taken again is shorter: a
    # run with more steps than the slack of a whole run counts has that many errors.
    slack = max(1.0, len(steps) / SLACK)
    for _, t, y in steps:
        exact = problem.exact(t)
        assert np.all(np.abs(y - exact) <= slack * allowed(exact)), (t, y, exact)
