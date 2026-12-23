"""The one adapter for the private parts of SciPy (docs/audit/README.md, 5.11).

The integration loop (`continuous/loop.py`) does more with a solver of SciPy than the public interface
of `scipy.integrate.OdeSolver` gives: it takes a step of Radau again from its start, it moves the end
of the interval of a solver, and it reads each evaluation of the rates. Each of these uses a private
part of SciPy. This module holds each of them, behind a function whose text is its contract:

- `C`: the nodes of a step of Radau (the constants of the method);
- `snapshot` and `retry_shorter`: what a solver holds at the start of a step, and that step taken
  again from there;
- `next_step` and `shortest_step`: the length of the step that a solver tries next, and the shortest
  step that Radau can take;
- `end_at`: the end of the interval of a solver;
- `watch_rates`: each evaluation of the rates that the steps of a solver use;
- `newton_tolerance` and `newton_norm`: where Newton's iteration in a step stops, and its norm;
- `restart_newton`: a step taken again from the stage values that it accepted, or from the solution of
  the longer step that it takes again to an event;
- `fast_reads` and `step_solution`: the solution of the last step of a solver, and the solution of a step
  of Radau made again from its parts with no solver, each of which gives its value at one time with less
  work than SciPy's, the same floats (`_Solution`);
- `line_solution`: the solution of a step on a line, which no solver takes;
- `Sided`: SciPy's Radau, whose difference of the Jacobian takes, where the rates have no value at the
  state that it perturbs, the perturbation of the other sign;
- `accepted_rates`, `rates_at` and `place`: the rates at the state that a solver accepted, an evaluation
  of its rates as its steps evaluate them, and a solver put at the end of a step that it did not take
  (the line of `loop.accept_step`).

The project allows `scipy>=1.18,<2`, and a minor release of SciPy can change each of these parts.
`tests/engine/test_scipy_adapter.py` pins each contract on the installed SciPy, so a release that breaks
one fails that test. No other module of the package uses a private part of SciPy. This module makes no
solver and steps none: the loop does, of the class `Sided`.

Outside this module, the engine uses the public interface of a solver: `step`, `dense_output`, the
attributes `t`, `y`, `t_old`, `t_bound` and `status`, and the settings of its constructor `max_step`,
`rtol` and `atol` (the next step reads `max_step` again). It also reads the solution of a step of Radau
as SciPy makes it (`RadauDenseOutput`): `y_old + Q @ (x, x², x³)`, where `x` is the part of the step of
length `h` from `t_old` that has passed, and the state `y_old` at the start of the last step of a solver.
`dense_output()` gives the same object until the next step, and the engine keeps its own notes on it
(the rate guard, `CollocationRates`). MovingDeclared joins the solutions of the steps of a segment in an
`OdeSolution` and reads back its times and steps (`ts`, `interpolants`). The contract test pins these too.
"""

from __future__ import annotations

import math

import numpy as np
from scipy.integrate import Radau
from scipy.integrate._ivp.radau import RadauDenseOutput

from ..numerics import RADAU_SHORTEST_SPACINGS
from ..solvers import each_product

C = np.array([(4 - 6**0.5) / 10, (4 + 6**0.5) / 10, 1])
"""The nodes of a step of Radau IIA of order 5, as parts of the step: (4 - √6)/10, (4 + √6)/10 and 1
(Hairer and Wanner, Solving Ordinary Differential Equations II, IV.5). SciPy makes its nodes (`C` of
`scipy.integrate._ivp.radau`) with the same arithmetic, so a step of SciPy's Radau of length `h` from
`t` evaluates the rates at the floats `t + h * C[k]`. The end node is the end of the step."""

# The counts of a solver: the evaluations of the rates and of the Jacobian, and the factorizations.
_COUNTS = ('nfev', 'njev', 'nlu')


def snapshot(solver):
    """What `solver` holds now, before its next step: a copy of its attributes, which `retry_shorter`
    puts back. A step of SciPy's Radau gives the solver new values and changes none of the values that
    it held in place (`Radau._step_impl`), so a copy of its attributes is all of its state."""
    return dict(vars(solver))


def retry_shorter(solver, held, max_step):
    """Put a SciPy Radau `solver` back at the start of the step that it has just taken, with no step from
    there longer than `max_step`: the one rule for retrying a Radau step (the rate guard; a step that a
    trial state fails, that a read of the step cap does not use, or that its event ends inside, which
    `end_at` ends at the event: `loop.accept_step`). `held` is the `snapshot` of the solver from before
    that step, so the solver is the solver at the start of the step again, with two differences. Its
    counts (`nfev`, `njev`, `nlu`) keep the work of the forgotten step. Each Newton factor holds 1/h, so
    the factors go: the next step keeps the Jacobian and factorizes at its own length."""
    counts = {name: getattr(solver, name) for name in _COUNTS}
    state = vars(solver)
    state.clear()
    state.update(held)
    state.update(counts)
    solver.LU_real = solver.LU_complex = None
    solver.max_step = max_step


def next_step(solver):
    """The length of the step that `solver` tries next: the length that the control of its step size
    chose after its last step, before its `max_step` and the end of its interval cut it. A step that the
    solver does not accept is tried again shorter."""
    return solver.h_abs


def shortest_step(t, toward):
    """The shortest step of SciPy's Radau from the time `t` toward the time `toward`: ten times the space
    between `t` and the next float in that direction (`RADAU_SHORTEST_SPACINGS`). A step that its
    control makes shorter is made this long, and a solver whose `max_step` is shorter fails
    (`Radau._step_impl`)."""
    return RADAU_SHORTEST_SPACINGS * (math.nextafter(t, toward) - t)


def end_at(solver, until):
    """End the interval of `solver` at the time `until`, at or after its time `t`: no step of the solver
    goes past `until`, and the step that gets there ends exactly at `until`. A solver that finished at
    the end of its interval before `until` goes on: only the end of its interval stopped it, so its
    accepted state, its Jacobian and the control of its step size stay valid."""
    if solver.t_bound != until:
        solver.t_bound = until
        if solver.status == 'finished' and solver.t < until:
            solver.status = 'running'


def watch_rates(solver, after):
    """Call `after(t)` after each evaluation of the rates that the steps of `solver` use, with the time
    `t` of the evaluation: each iteration of Newton's method at the nodes of a step (`C`), and the
    rates at the state that a step accepts, at its end. The solver evaluates the rates of a
    finite-difference Jacobian with another function, so these evaluations are not watched: the
    watched evaluations are those that the solver counts (`nfev`). The evaluation at the first state of
    the solver, in its constructor, comes before any watch."""
    evaluate = solver.fun

    def watched(t, y):
        rates = evaluate(t, y)
        after(t)
        return rates

    solver.fun = watched


def newton_tolerance(solver):
    """The tolerance of Newton's iteration in a step of SciPy's Radau `solver`: the iteration stops where
    its estimate of the rest of its correction of the stage values, in its norm (`newton_norm`), is below
    it (`radau.solve_collocation_system`). SciPy sets it from rtol: max(10 eps / rtol, min(0.03, √rtol)),
    3.16e-5 at the rtol 1e-9 of the engine."""
    return solver.newton_tol


def newton_norm(solver, y, x):
    """The norm in which Newton's iteration in a step of `solver` from the state y measures a change x of
    the state (`newton_tolerance`): the root mean square of x over atol + rtol |y|."""
    scaled = x / (solver.atol + np.abs(y) * solver.rtol)
    return float(np.linalg.norm(scaled) / scaled.size**0.5)


def restart_newton(solver, solution):
    """Start Newton's iteration of the next step of `solver` at the values of `solution` at the nodes of
    that step. SciPy's Radau starts the iteration of a step at the solution of the step before it, there
    (`sol`), or at zero change on the first step of a solver. After `retry_shorter` at the length of the
    step that it has just taken, with that step's own `solution`, the step taken again starts at the
    stage values that the step accepted, and Newton's iteration corrects them again (at least once).
    The step taken again from its start to an event inside it starts at the solution of the longer step
    at its own nodes."""
    solver.sol = solution


def step_solution(t_old, t, y_old, q):
    """The solution of a step of SciPy's Radau from `t_old` to `t`, made again from the parts that the
    engine reads of it (`RadauDenseOutput`): the state `y_old` at the start of the step and the matrix
    `q` (`Q`) of its polynomial. No solver makes it, and it has none of the notes of the engine. At
    each time, it gives the same floats as the solution that the parts came from: a way keeps the rest
    of its step past a moment as data, and a checkpoint saves that data (`Sparse.kept`)."""
    return _Solution(t_old, t, y_old, q)


def line_solution(t_old, t, y_old, rates):
    """The solution of a step on a line from `t_old` to `t`: the state `y_old` at its start, plus the time
    since then times its `rates`. It reads as the solution of a step of Radau whose polynomial is that
    line (`Q`), and `rates` tells it from one, which has none (`_Solution`)."""
    return _Line(t_old, t, y_old, rates)


def fast_reads(solution):
    """`solution`, the solution of the last step of a solver (`dense_output()`: the same object until its
    next step, which the engine keeps its notes on, and which the solver reads at the nodes of that
    step). That of a step of Radau gives its value at one time with less work from now on, the same
    floats (`_Solution`)."""
    if type(solution) is RadauDenseOutput:
        solution.__class__ = _Solution
    return solution


def states_at(solution, times):
    """The states that `solution` gives at the times of an array, a row each, bit for bit (`_Solution`)."""
    x = (times - solution.t_old) / solution.h
    return each_product(solution.Q, np.stack((x, x * x, x * x * x), axis=1)) + solution.y_old


class _Solution(RadauDenseOutput):
    """The solution of a step of SciPy's Radau (`RadauDenseOutput`), whose value at one time, a float, takes
    less work for the same floats: SciPy takes the powers x, x², x³ as the running product of copies of x
    (`np.cumprod`), each the one before times x, as here, and their product with Q by `np.dot`, as here.
    At an array of times, SciPy's."""

    rates = None  # the rates of a step on a line (`_Line`)

    def __call__(self, t):
        if not isinstance(t, float):
            return super().__call__(t)
        x = (t - self.t_old) / self.h
        found = np.dot(self.Q, np.array((x, x * x, x * x * x)))
        found += self.y_old
        return found


class _Line(_Solution):
    """The solution of a step on a line (`line_solution`)."""

    def __init__(self, t_old, t, y_old, rates):
        q = np.zeros((len(y_old), len(C)))
        q[:, 0] = (t - t_old) * rates
        super().__init__(t_old, t, y_old, q)
        self.rates = rates

    def __call__(self, t):
        return self.y_old + self.rates * (t - self.t_old) if isinstance(t, float) else super().__call__(t)


class Sided(Radau):
    """SciPy's Radau whose difference of the Jacobian takes the side of a state that has a value. Radau
    makes its Jacobian by finite differences (`num_jac`): it evaluates the rates at the state of the
    Jacobian moved by a small perturbation of each column, or of each group of the columns of its sparse
    pattern, in the direction of the rate of the column there. Those states are trial states: the run
    reaches none of them. Where the rates have no value at one of them (`unvalued`, the failures of an
    evaluation), they are taken at the state moved the other way: 2 f - f(y - d) stands for f(y + d), so
    that the difference is the one on the other side, of the same order. The Jacobian of a solver at a
    state next to the root of a square root, where the rate moves the state past the root, is such a
    difference. Where the rates have a value at each state, the Jacobian is that of SciPy, bit for
    bit: the columns go through SciPy's own evaluation, as one call. Where they have none on the two sides,
    the first failure stands.

    SciPy evaluates the columns with the function `fun_vectorized`, which its constructor sets and which
    `num_jac` reads at each Jacobian: the property here gives it the columns of SciPy back on the side
    that has a value. The state of the Jacobian is the state at which the solver stands: its constructor
    takes it there, and a step takes it at its start (`Radau._step_impl`)."""

    def __init__(self, *args, unvalued, **kwargs):
        self.unvalued = unvalued
        super().__init__(*args, **kwargs)

    @property
    def fun_vectorized(self):
        return self._sided

    @fun_vectorized.setter
    def fun_vectorized(self, columns):
        self._columns = columns

    def _sided(self, t, states):
        """The rates at the time t at each column of `states`, the state of the solver perturbed (see the
        class)."""
        try:
            return self._columns(t, states)
        except self.unvalued:
            if t != self.t:
                raise
        found = np.empty_like(states)
        for k in range(states.shape[1]):
            column = states[:, k : k + 1]
            try:
                found[:, k] = self._columns(t, column)[:, 0]
            except self.unvalued as problem:
                try:
                    other = self._columns(t, 2 * self.y[:, None] - column)[:, 0]
                except self.unvalued:
                    raise problem from None
                found[:, k] = 2 * self.f - other
        return found


def accepted_rates(solver):
    """The rates at the state at which `solver` stands, which it evaluated there: at its first state, in
    its constructor, and at the end of each step that it accepts (`f`)."""
    return solver.f


def rates_at(solver, t, y):
    """The rates of `solver` at the time t and the state y, as its steps evaluate them (`fun`): the solver
    counts the evaluation, and a watch (`watch_rates`) sees it."""
    return solver.fun(t, y)


def place(solver, t, y, rates, solution):
    """Put `solver` at the state y at the time t, with the rates `rates` there, after a step from where it
    stands that it did not take, whose dense solution is `solution` (`line_solution`): the line of
    `loop.accept_step`. Its next step starts there, as after a step that it accepted: Newton's iteration
    starts at `solution`, the control of the step size forgets the error of its last step (as at a first
    step), and the Newton factors go, as each holds 1/h. The Jacobian stays. At the end of its interval
    the solver is finished."""
    solver.t_old, solver.y_old = solver.t, solver.y
    solver.t, solver.y, solver.f = t, y, rates
    solver.sol = solution
    solver.h_abs_old = solver.error_norm_old = None
    solver.LU_real = solver.LU_complex = None
    solver.status = 'finished' if t >= solver.t_bound else 'running'
