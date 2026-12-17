"""The contract of each private part of SciPy that the engine uses (`continuous/scipy_adapter.py`).

The project allows `scipy>=1.18,<2`. Each test here pins one function of the adapter, or one fact of
SciPy that the engine reads outside it, against the installed SciPy: a release of SciPy that breaks a
private part fails the test of that part, not a model. The oracles are the published coefficients of
Radau, closed forms, and the solver itself before and after a change: a step taken again, a state
copied before a step, the evaluations that the solver counts.
"""

import itertools
import math
from decimal import Decimal, localcontext

import numpy as np
import pytest
import scipy.sparse as sp
from scipy.integrate import OdeSolution, Radau

from napkin.engine.continuous.scipy_adapter import (
    C,
    Sided,
    accepted_rates,
    end_at,
    fast_reads,
    newton_norm,
    newton_tolerance,
    next_step,
    place,
    rates_at,
    restart_newton,
    retry_shorter,
    shortest_step,
    snapshot,
    step_solution,
    watch_rates,
)


def stiff(t, y):
    """A stiff field of three values: a fast relaxation to cos(t), a slow one, and a cubic term."""
    return np.array([-1000.0 * (y[0] - math.cos(t)), y[0] - y[1], 0.5 * (y[1] - y[2]) ** 3 - y[2]])


# A dense Jacobian of finite differences, and the sparse pattern that the engine gives (`loop.solver`).
JACOBIANS = pytest.mark.parametrize(
    'sparsity', [None, sp.csc_array(np.tril(np.ones((3, 3))))], ids=['dense', 'sparse']
)


def stiff_solver(sparsity, end=10.0):
    return Radau(stiff, 0.0, [0.0, 1.0, 0.5], end, rtol=1e-8, atol=1e-10, jac_sparsity=sparsity)


# ---- the nodes of Radau ------------------------------------------------------------------------------


def test_the_nodes_are_the_published_nodes_of_radau_and_those_of_scipy():
    """`C` is (4 - √6)/10, (4 + √6)/10, 1 to the last place of a float, and the same floats as the nodes
    of SciPy's Radau."""
    from scipy.integrate._ivp import radau  # the one private name that a test reads: the pinned value

    with localcontext() as context:
        context.prec = 40
        root = Decimal(6).sqrt()
        published = ((4 - root) / 10, (4 + root) / 10, Decimal(1))
        for node, exact in zip(C.tolist(), published, strict=True):
            assert abs(Decimal(node) - exact) <= Decimal(math.ulp(node)) * 2
    assert C.dtype == radau.C.dtype and C.shape == (3,)
    assert C.tobytes() == radau.C.tobytes()


@JACOBIANS
def test_a_step_evaluates_the_rates_at_its_nodes_and_at_its_end(sparsity):
    """Each step of length `h` from `t_old` evaluates the rates at the floats `t_old + h * C[0]` and
    `t_old + h * C[1]`, and at its end `t` (`CollocationRates`, the rate guard and Sparse read the rates
    there)."""
    times = []

    def field(t, y):
        times.append(t)
        return stiff(t, y)

    solver = Radau(field, 0.0, [0.0, 1.0, 0.5], 2.0, rtol=1e-8, atol=1e-10, jac_sparsity=sparsity)
    steps = 0
    while solver.status == 'running':
        first = len(times)
        solver.step()
        dense = solver.dense_output()
        assert dense.h == solver.t - solver.t_old
        taken = set(times[first:])
        assert {solver.t_old + dense.h * C[0], solver.t_old + dense.h * C[1], solver.t} <= taken
        steps += 1
    assert steps > 5


# ---- a snapshot, and a step taken again ----------------------------------------------------------------


@JACOBIANS
def test_a_step_changes_no_value_that_the_solver_held(sparsity):
    """A step gives the solver new values and changes none of the values of its snapshot in place, so a
    copy of its attributes is all of its state (`snapshot`)."""

    def frozen(value):
        if isinstance(value, np.ndarray):
            return value.dtype.str, value.shape, value.tobytes()
        if sp.issparse(value):
            value = value.tocsc()
            return value.shape, value.data.tobytes(), value.indices.tobytes(), value.indptr.tobytes()
        if isinstance(value, tuple | list):
            return tuple(frozen(each) for each in value)
        if hasattr(value, 'Q'):  # the solution of the last step
            return frozen(value.Q), frozen(value.y_old), value.t_old, value.t
        if value is None or isinstance(value, float | int | str | np.generic):
            return value
        return id(value)

    solver = stiff_solver(sparsity)
    for _ in range(30):
        held = snapshot(solver)
        before = {name: frozen(value) for name, value in held.items()}
        solver.step()
        assert {name: frozen(value) for name, value in held.items()} == before


@JACOBIANS
def test_a_step_taken_again_from_its_snapshot_is_the_same_step(sparsity):
    """After `retry_shorter` with a limit that does not cut it, the solver takes the step again bit for
    bit: the same end, state, solution and next step, also where the step before kept its Newton
    factors. The counts keep the work of the forgotten step."""
    solver = stiff_solver(sparsity)
    kept_factors = 0
    for _ in range(40):
        start, held = solver.t, snapshot(solver)
        kept_factors += solver.LU_real is not None
        solver.step()
        first = (solver.t, solver.y.tobytes(), solver.dense_output().Q.tobytes(), next_step(solver))
        counts = (solver.nfev, solver.njev, solver.nlu)
        retry_shorter(solver, held, math.inf)
        assert (solver.nfev, solver.njev, solver.nlu) == counts
        assert solver.t == start and solver.status == 'running'
        solver.step()
        assert (solver.t, solver.y.tobytes(), solver.dense_output().Q.tobytes(), next_step(solver)) == first
        assert solver.nfev > counts[0]
    assert kept_factors > 10


def test_a_step_taken_again_is_no_longer_than_its_limit():
    """`retry_shorter` limits the step taken again (`max_step`), and the solver goes on from the same
    state."""
    solver = stiff_solver(None)
    for _ in range(5):
        solver.step()
    start, state, held = solver.t, solver.y.copy(), snapshot(solver)
    solver.step()
    limit = (solver.t - solver.t_old) / 4
    retry_shorter(solver, held, limit)
    solver.step()
    assert solver.t_old == start and solver.t - solver.t_old <= limit
    np.testing.assert_array_equal(solver.dense_output()(start), state)


@JACOBIANS
def test_a_step_taken_again_from_its_own_stage_values_starts_newton_there(sparsity):
    """After `retry_shorter` at the length of the step that the solver has just taken and `restart_newton`
    with that step's solution, the solver takes the step again at that length, and Newton's iteration
    starts at the stage values that the step accepted: its first evaluations are at the nodes, at the
    solution there. That holds on the first step of a solver, where SciPy starts from zero change, and
    on later steps, where it starts from the solution of the step before."""
    calls = []

    def field(t, y):
        calls.append((t, np.array(y, dtype=float)))
        return stiff(t, y)

    solver = Radau(field, 0.0, [0.0, 1.0, 0.5], 10.0, rtol=1e-8, atol=1e-10, jac_sparsity=sparsity)
    for _ in range(6):
        begin, held = solver.t, snapshot(solver)
        solver.step()
        solution = solver.dense_output()
        end = solver.t
        retry_shorter(solver, held, solution.h)
        restart_newton(solver, solution)
        start = len(calls)
        solver.step()
        assert solver.t_old == begin and solver.t == pytest.approx(end, rel=4e-16)
        nodes = begin + solution.h * C
        for (t, y), node in zip(calls[start : start + 3], nodes, strict=True):
            assert t == pytest.approx(node, rel=4e-16)
            np.testing.assert_allclose(y, solution(node), rtol=1e-12, atol=1e-14)


@pytest.mark.parametrize('rtol', [1e-9, 1e-6, 1e-3])
def test_newton_stops_at_its_tolerance_in_the_norm_of_its_scale(rtol, monkeypatch):
    """Newton's iteration in each step of a solver stops at `newton_tolerance`, which SciPy sets from
    rtol (max(10 eps / rtol, min(0.03, √rtol))), and measures a change over the scale atol + rtol |y| of
    the state y at the start of the step, in the root mean square (`newton_norm`): the arguments of the
    solve of each step, and SciPy's norm."""
    from scipy.integrate._ivp import common, radau  # the private names whose contract this pins

    solve, seen = radau.solve_collocation_system, []

    def watched(fun, t, y, h, start, scale, tolerance, *rest):
        seen.append((y.copy(), scale.copy(), tolerance))
        return solve(fun, t, y, h, start, scale, tolerance, *rest)

    monkeypatch.setattr(radau, 'solve_collocation_system', watched)
    solver = Radau(stiff, 0.0, [0.0, 1.0, 0.5], 2.0, rtol=rtol, atol=np.array([1e-9, 1e-10, 1e-11]))
    assert newton_tolerance(solver) == max(10 * np.finfo(float).eps / rtol, min(0.03, rtol**0.5))
    for _ in range(5):
        solver.step()
    assert len(seen) >= 5
    change = np.array([[3e-9, -2e-10, 5e-11], [1e-12, 0.0, -4e-9], [2e-9, 7e-10, 0.0]])
    for y, scale, tolerance in seen:
        assert tolerance == newton_tolerance(solver)
        np.testing.assert_array_equal(scale, solver.atol + np.abs(y) * solver.rtol)
        assert newton_norm(solver, y, change) == common.norm(change / scale)
        assert newton_norm(solver, y, change[0]) == common.norm(change[0] / scale)


# ---- the length of a step ------------------------------------------------------------------------------


def test_the_next_step_is_the_length_that_the_solver_tries_next():
    """With a field that Radau integrates with no error, each step is accepted at once: its length is
    `next_step` of the solver before it, cut by `max_step` and by the end of the interval."""
    solver = Radau(lambda t, y: np.ones(2), 0.0, [0.0, 1.0], 1000.0, first_step=0.01)
    solver.step()
    lengths = []
    while solver.status == 'running':
        tried = next_step(solver)
        assert 0 < tried < math.inf
        expected = min(tried, solver.max_step, solver.t_bound - solver.t)
        if len(lengths) == 3:
            solver.max_step = expected = tried / 3
        solver.step()
        assert solver.t - solver.t_old == pytest.approx(expected, rel=1e-15)
        lengths.append(solver.t - solver.t_old)
    assert len(lengths) > 4 and solver.t == 1000.0


def test_the_shortest_step_is_ten_spaces_of_the_floats():
    """A step that its control makes shorter than `shortest_step` is made that long, exactly; a solver
    whose limit is shorter fails (`_shorter_step` of the rate guard reads this)."""
    start = 1e8
    shortest = shortest_step(start, start + 1)
    assert shortest == 10 * np.spacing(start)
    solver = Radau(lambda t, y: np.ones(1), start, [0.0], start + 1, first_step=1e-300)
    solver.step()
    assert solver.status == 'running' and solver.t == start + shortest
    limited = Radau(lambda t, y: np.ones(1), start, [0.0], start + 1, first_step=1e-3)
    limited.max_step = shortest * 0.9
    limited.step()
    assert limited.status == 'failed' and limited.t == start


# ---- the end of the interval ------------------------------------------------------------------------------


@JACOBIANS
def test_a_solver_ends_exactly_at_the_end_of_its_interval_and_goes_on_past_it(sparsity):
    """`end_at` ends the interval: the step that gets there ends exactly there, and the solver
    finishes. Moved later, the end lets the finished solver go on from its accepted state and step size,
    to the new end exactly. Moved earlier, the next step ends there."""
    solver = stiff_solver(sparsity, end=10.0)
    end_at(solver, 0.7)
    while solver.status == 'running':
        solver.step()
    assert solver.status == 'finished' and solver.t == 0.7
    state, counts, tried = solver.y.copy(), solver.nfev, next_step(solver)
    end_at(solver, 1.9)
    assert solver.status == 'running'
    solver.step()
    assert solver.t_old == 0.7 and solver.nfev > counts
    np.testing.assert_array_equal(solver.dense_output()(0.7), state)
    assert solver.t - solver.t_old <= min(tried, 1.9 - 0.7) + 4 * np.spacing(1.9)
    # As the loop does at an event inside a step: the step again, to the event (`loop.accept_step`).
    start, held = solver.t, snapshot(solver)
    solver.step()
    cut = start + (solver.t - start) / 3
    retry_shorter(solver, held, math.inf)
    end_at(solver, cut)
    solver.step()
    assert solver.t_old == start and solver.t == cut
    end_at(solver, 1.9)
    while solver.status == 'running':
        solver.step()
    assert solver.t == 1.9


# ---- the evaluations of the rates ---------------------------------------------------------------------


@JACOBIANS
def test_each_evaluation_that_a_step_uses_is_watched_and_none_of_the_jacobian(sparsity):
    """`watch_rates` calls its function after each evaluation of the rates that the solver counts, with
    the time of the evaluation, at the nodes and at the end of each step. The evaluations of the
    finite-difference Jacobian are not watched. The steps are those of a solver that nobody watches."""
    calls, watched = [], []

    def field(t, y):
        calls.append(('field', t))
        return stiff(t, y)

    def after(t):
        calls.append(('after', t))
        watched.append(t)

    solver = Radau(field, 0.0, [0.0, 1.0, 0.5], 3.0, rtol=1e-8, atol=1e-10, jac_sparsity=sparsity)
    plain = stiff_solver(sparsity, end=3.0)
    watch_rates(solver, after)
    counted, first, jacobians = solver.nfev, len(calls), solver.njev
    while solver.status == 'running':
        start = len(watched)
        solver.step()
        plain.step()
        assert (solver.t, solver.y.tobytes()) == (plain.t, plain.y.tobytes())
        dense = solver.dense_output()
        nodes = {solver.t_old + dense.h * C[0], solver.t_old + dense.h * C[1], solver.t}
        assert nodes <= set(watched[start:])
    assert len(watched) == solver.nfev - counted
    # Each evaluation of the Jacobian in the steps evaluates the field, and none of these is watched.
    evaluations = sum(kind == 'field' for kind, _ in calls[first:])
    assert solver.njev > jacobians and evaluations - len(watched) >= solver.njev - jacobians
    for before, then in itertools.pairwise(calls):
        if then[0] == 'after':
            assert before == ('field', then[1])  # each watch follows its evaluation


# ---- what the engine reads outside the adapter ----------------------------------------------------------


@JACOBIANS
def test_the_solution_of_a_step_is_the_polynomial_that_the_engine_reads(sparsity):
    """The solution of a step of Radau is `y_old + Q @ (x, x², x³)`, with `x` the part of the step of
    length `h` from `t_old` (`radau_rate`, `dense.py`, `radau_amount`); `y_old` is the state at the start
    of the step, also on the solver (the rate guard). `dense_output()` gives the same object until the
    next step, and that object keeps the notes of the engine (the rate guard, `CollocationRates`)."""
    solver = stiff_solver(sparsity)
    for _ in range(8):
        start = solver.y
        solver.step()
        dense = solver.dense_output()
        assert dense is solver.dense_output()
        dense.rate_warnings = {'a rate': ()}
        assert solver.dense_output().rate_warnings == {'a rate': ()}
        assert dense.Q.shape == (3, 3) and dense.order == 2
        assert (dense.t_old, dense.t, dense.h) == (solver.t_old, solver.t, solver.t - solver.t_old)
        np.testing.assert_array_equal(dense.y_old, start)
        np.testing.assert_array_equal(solver.y_old, start)
        np.testing.assert_array_equal(dense(solver.t_old), start)
        for x in (0.25, 0.5, 0.9):
            at = solver.t_old + x * dense.h
            form = dense.y_old + dense.Q @ np.array([x, x * x, x**3])
            np.testing.assert_allclose(dense(at), form, rtol=1e-14, atol=1e-14)


@JACOBIANS
def test_the_solution_of_a_step_made_again_from_its_parts_gives_the_same_floats(sparsity):
    """`step_solution` makes the solution of a step of Radau again from its parts as plain numbers (a
    checkpoint holds a kept step so, `Sparse.kept`), with no solver: it has the parts that the engine
    reads, and at each time of the step, and past its end, it gives the floats of the solution that the
    step made."""
    solver = stiff_solver(sparsity)
    for _ in range(6):
        solver.step()
        dense = solver.dense_output()
        made = step_solution(
            float(dense.t_old), float(dense.t), np.array(dense.y_old.tolist()), np.array(dense.Q.tolist())
        )
        assert (made.t_old, made.t, made.h, made.order) == (dense.t_old, dense.t, dense.h, dense.order)
        np.testing.assert_array_equal(made.y_old, dense.y_old)
        np.testing.assert_array_equal(made.Q, dense.Q)
        for x in (0.0, 0.1, 0.5, 0.9, 1.0, 1.25):
            at = dense.t_old + x * dense.h
            assert made(at).tobytes() == dense(at).tobytes()
        times = dense.t_old + dense.h * np.array([0.2, 0.7])
        assert made(times).tobytes() == dense(times).tobytes()


@JACOBIANS
def test_the_solution_of_the_last_step_gives_the_floats_of_scipy(sparsity):
    """`fast_reads` gives the solution of the last step of a solver, the object that `dense_output()`
    gives until the next step, whose value at one time (a float) takes less work: at each time of the
    step, and past its end, the floats that SciPy's own call gave before, and at an array of times too.
    The next step of the solver, which reads it at its nodes, gives the floats of a solver that reads
    SciPy's own solution."""
    solver, twin = stiff_solver(sparsity), stiff_solver(sparsity)
    for _ in range(6):
        solver.step()
        twin.step()
        dense = solver.dense_output()
        times = [dense.t_old + x * dense.h for x in (0.0, 0.1, 0.5, 0.9, 1.0, 1.25)]
        given = [dense(at).tobytes() for at in times]
        array = dense(np.array(times)).tobytes()
        found = fast_reads(solver.dense_output())
        assert found is dense
        assert found is solver.dense_output()
        assert [found(at).tobytes() for at in times] == given
        assert [found(np.float64(at)).tobytes() for at in times] == given
        assert found(np.array(times)).tobytes() == array
        assert solver.y.tobytes() == twin.y.tobytes()


def test_a_solution_of_steps_keeps_its_times_and_the_solution_of_each_step():
    """MovingDeclared joins the solutions of the steps of a segment (`OdeSolution`) and reads back its
    times (`ts`) and the solution of each step (`interpolants`, `declared.py`); the rate guard reads the
    notes of each step through it (`rate_guard.mark`). Inside a step the whole is that step's solution."""
    solver = stiff_solver(None)
    times, steps = [solver.t], []
    for _ in range(4):
        solver.step()
        times.append(solver.t)
        steps.append(solver.dense_output())
    solution = OdeSolution(times, steps)
    assert solution.ts.tolist() == times
    assert len(solution.interpolants) == len(steps)
    assert all(kept is step for kept, step in zip(solution.interpolants, steps, strict=True))
    for step in steps:
        middle = 0.5 * (step.t_old + step.t)
        np.testing.assert_array_equal(solution(middle), step(middle))


def test_the_settings_of_the_constructor_are_attributes_that_the_engine_reads():
    """The loop and the rate guard read and set `max_step` between steps, and the rate guard reads
    `rtol` and `atol` (an array of one value for each value of the state)."""
    solver = Radau(stiff, 0.0, [0.0, 1.0, 0.5], 1.0, rtol=1e-7, atol=np.array([1e-9, 1e-10, 1e-11]))
    assert solver.rtol == 1e-7 and solver.max_step == math.inf
    np.testing.assert_array_equal(solver.atol, [1e-9, 1e-10, 1e-11])
    solver.max_step = 1e-3
    solver.step()
    assert solver.t - solver.t_old <= 1e-3


# ---- the solver of the loop, and a step that the solver did not take -------------------------------------


def same_jacobian(one, other):
    """Whether two Jacobians of Radau, dense or sparse, hold the same floats at the same places."""
    if sp.issparse(one):
        one, other = one.toarray(), other.toarray()
    return one.tobytes() == other.tobytes()


@JACOBIANS
def test_a_sided_solver_is_radau_where_the_rates_have_a_value(sparsity):
    """Where the rates have a value at each state that it evaluates, `Sided` is SciPy's Radau bit for bit:
    the same Jacobian, and the same steps, evaluations and Jacobians after it."""
    sided = Sided(
        stiff, 0.0, [0.0, 1.0, 0.5], 10.0, rtol=1e-8, atol=1e-10, jac_sparsity=sparsity, unvalued=ValueError
    )
    plain = stiff_solver(sparsity)
    assert same_jacobian(sided.J, plain.J)
    while plain.status == 'running':
        sided.step()
        plain.step()
        assert (sided.t, sided.y.tobytes(), sided.nfev, sided.njev) == (
            plain.t,
            plain.y.tobytes(),
            plain.nfev,
            plain.njev,
        )
        assert same_jacobian(sided.J, plain.J)


def root_field(t, y):
    """(-sqrt(y0), -y1): no value where y0 is below zero (`math.sqrt` raises `ValueError`)."""
    return np.array([-math.sqrt(y[0]), -y[1]])


def reflected(start):
    """`root_field` where it has a value, and elsewhere the rates that `Sided` gives a column of its
    Jacobian at the state `start`: 2 f(start) - f(2 start - y), the state moved to the other side."""
    rates = root_field(0.0, start)

    def field(t, y):
        if y[0] >= 0:
            return root_field(t, y)
        return 2 * rates - root_field(t, 2 * start - y)

    return field


@pytest.mark.parametrize('sparsity', [None, sp.csc_array(np.eye(2))], ids=['dense', 'sparse'])
def test_a_difference_of_the_jacobian_takes_the_side_that_has_a_value(sparsity):
    """Next to the root of a square root, Radau moves the state of its Jacobian past the root, in the
    direction of the rate there, and the rates have no value: SciPy's Radau fails. `Sided` takes the
    columns that have no value at the state moved the other way, which gives the Jacobian of Radau on the
    field that is 2 f(y) - f(2 y - y') at each state y' past the root, bit for bit. A trial state of a step,
    at a time past that of the solver, still fails."""
    start = np.array([1e-15, 1.0])
    settings = dict(first_step=1e-3, rtol=1e-8, atol=1e-6, jac_sparsity=sparsity)
    with pytest.raises(ValueError):
        Radau(root_field, 0.0, start, 1.0, **settings)
    sided = Sided(root_field, 0.0, start, 1.0, unvalued=ValueError, **settings)
    oracle = Radau(reflected(start), 0.0, start, 1.0, **settings)
    assert same_jacobian(sided.J, oracle.J)
    assert np.isfinite(sided.J.toarray() if sp.issparse(sided.J) else sided.J).all()
    with pytest.raises(ValueError):
        sided.step()


def test_the_rates_of_a_solver_are_those_at_its_state_and_an_evaluation_is_counted_and_watched():
    """`accepted_rates` gives the rates at the state at which the solver stands, at its start and after
    each step. `rates_at` evaluates the rates as a step does: the solver counts it, and a watch sees it."""
    solver = stiff_solver(None)
    watched = []
    watch_rates(solver, watched.append)
    for _ in range(3):
        assert accepted_rates(solver).tobytes() == stiff(solver.t, solver.y).tobytes()
        solver.step()
    counted, at = solver.nfev, solver.t + 1e-3
    state = solver.y + 1e-3 * accepted_rates(solver)
    assert rates_at(solver, at, state).tobytes() == stiff(at, state).tobytes()
    assert solver.nfev == counted + 1 and watched[-1] == at


def test_a_solver_placed_at_the_end_of_a_line_goes_on_from_there():
    """`place` puts the solver at the end of a step that it did not take, the line y + (t - t0) f of the
    rates f at its state (`loop.accept_step`): it stands there with the given rates, and the solution of
    its last step is the line. Its next step starts there, and Newton's iteration starts at the line: the
    first states that the step evaluates are those of the line at its nodes. The step factors its matrices
    again, and the solver goes on to the end of its interval, where its states agree with those of a new
    solver from the end of the line, to the tolerance of the solvers. Placed at the end of its interval, it
    is finished."""
    calls = []

    def field(t, y):
        calls.append((t, np.array(y, dtype=float)))
        return stiff(t, y)

    solver = Radau(field, 0.0, [0.0, 1.0, 0.5], 3.0, rtol=1e-8, atol=1e-10)
    for _ in range(4):
        solver.step()
    start, y, rates = solver.t, solver.y, accepted_rates(solver)
    end = start + 1e-3
    q = np.zeros((3, 3))
    q[:, 0] = (end - start) * rates
    line = step_solution(start, end, y, q)
    there = rates_at(solver, end, line(end))
    place(solver, end, line(end), there, line)
    assert (solver.t_old, solver.t, solver.status) == (start, end, 'running')
    assert solver.y.tobytes() == line(end).tobytes() and accepted_rates(solver) is there
    assert solver.dense_output() is line
    first, factored = len(calls), solver.nlu
    solver.step()
    assert solver.t_old == end and solver.nlu > factored
    tried = (calls[first][0] - end) / C[0]
    for (t, state), node in zip(calls[first : first + 3], end + tried * C, strict=True):
        assert t == pytest.approx(node, rel=4e-16)
        np.testing.assert_allclose(state, line(node), rtol=1e-12, atol=1e-14)
    fresh = Radau(stiff, end, line(end), 3.0, rtol=1e-8, atol=1e-10)
    while solver.status == 'running':
        solver.step()
    while fresh.status == 'running':
        fresh.step()
    np.testing.assert_allclose(solver.y, fresh.y, rtol=1e-6, atol=1e-8)
    place(solver, 3.0, solver.y, accepted_rates(solver), line)
    assert solver.status == 'finished'
