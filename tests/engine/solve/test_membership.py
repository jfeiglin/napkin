"""Unknowns and rows that join and leave the problem of one solver.

A `Solver` makes a fresh HiGHS instance for each solve and starts it from the basis of its last
answer, which it holds by the keys of the unknowns and rows. Each answer must equal that of the same
problem solved by a new solver, and a sequence of problems must be answered alike whatever other
solvers do beside it, within the tolerances of the steps (the owner's rule: only the same run,
repeated, must agree bit for bit). The numbers of an answer are those of its final basis and active
set (`solve.exact`), not of the path to them, so on the worked network one problem has the same
answer bit for bit after every history.
"""

import itertools

import numpy as np
import pytest

from napkin.engine.solve import FLOW, Problem, Solver

from . import cases
from .forms import at_most

TOLERANCE = 1e-6  # two answers of one problem agree within this, times the size of the problem


def fresh(problem):
    return Solver().solve(problem)


def same(kept, formed, size=10.0):
    assert kept.keys == formed.keys
    assert kept.x == pytest.approx(formed.x, abs=TOLERANCE * size)


def test_occurrences_join_and_leave_a_shared_limit():
    # a shared limit of 3 L/h, each occurrence requesting 2 L/h: A alone, A and B, B alone, none
    moments = [('A',), ('A', 'B'), ('B',), ()]
    expected = [[2.0], [1.5, 1.5], [2.0], []]
    solver = Solver()
    for occurrences, rates in zip(moments, expected):
        answer = solver.solve(cases.shared_limit(occurrences))
        assert answer.x == pytest.approx(rates, abs=1e-6)
        same(answer, fresh(cases.shared_limit(occurrences)))
    # the last problem has no column, so HiGHS holds no basis of it: the next solve starts from none
    assert solver.basis is None


def test_a_route_that_closes_and_opens_changes_a_row_that_stays():
    # the closure sets the route's pull to zero: a new coefficient in a row that stays
    solver = Solver()
    for up in (True, False, True, False):
        problem = cases.network(garden_up=up)
        same(solver.solve(problem), fresh(cases.network(garden_up=up)))


def test_requests_and_capacities_that_change_with_the_moment():
    solver = Solver()
    for needs, supply in (((0, 6, 6), (8, 0, 0)), ((0, 3, 3), (8, 0, 0)), ((0, 2, 6), (4, 0, 0))):
        same(solver.solve(cases.network(needs, supply)), fresh(cases.network(needs, supply)))


def test_rows_that_join_and_leave():
    def moment(limits):
        p = Problem()
        pipes = [p.unknown(('pipe', k), 0.0, 5.0, FLOW, 4.0) for k in range(3)]
        for k in range(3):
            p.claim({pipes[k]: 1.0}, 4.0)
        for name, members, value in limits:
            at_most(p, name, {pipes[k]: 1.0 for k in members}, value)
        return p

    solver = Solver()
    sequence = [
        [('all', (0, 1, 2), 6.0)],
        [('all', (0, 1, 2), 6.0), ('first two', (0, 1), 2.0)],
        [('first two', (0, 1), 2.0)],
        [('first two', (0, 1), 3.0), ('last', (2,), 1.0)],
        [],
    ]
    expected = [[2, 2, 2], [1, 1, 4], [1, 1, 4], [1.5, 1.5, 1], [4, 4, 4]]
    for limits, rates in zip(sequence, expected):
        answer = solver.solve(moment(limits))
        assert answer.x == pytest.approx(rates, abs=1e-5)
        same(answer, fresh(moment(limits)))


def test_an_unknown_with_a_new_scale_is_a_new_column():
    def moment(scale):
        p = Problem()
        x = p.unknown('x', 0.0, 10.0, FLOW, 6.0, scale)
        y = p.unknown('y', 0.0, 10.0, FLOW, 6.0)
        at_most(p, 'limit', {x: 1.0, y: 1.0}, 8.0)
        p.claim({x: 1.0}, 6.0)
        p.claim({y: 1.0}, 6.0)
        return p

    solver = Solver()
    for scale in (1.0, 1e-3, 1e-3, 1.0):
        answer = solver.solve(moment(scale))
        assert answer.x == pytest.approx([4.0, 4.0], abs=1e-5)
        same(answer, fresh(moment(scale)))


def sequence():
    """A run's problems: the worked network through its moments, then a shortage."""
    return [
        cases.network(),
        cases.network(clinic_first=True),
        cases.network((0, 3, 3)),
        cases.network(garden_up=False),
        cases.network((0, 2, 6), (4, 0, 0)),
    ]


def run(solver, others=None):
    """The answers of one run: the sequence on `solver`, with another solver answering other
    problems between its solves when `others` is given."""
    noise = (cases.bottlenecks(True), cases.pump(), cases.provider())
    answers = []
    for k, problem in enumerate(sequence()):
        if others is not None and k < len(noise):
            others.solve(noise[k])
        answers.append(solver.solve(problem))
    return answers


def test_each_run_answers_alike_alone_and_beside_others():
    # the worked network's rates are at most 8 W; solvers share no state, so bit for bit
    for a, b in zip(run(Solver()), run(Solver(), Solver())):
        same(a, b, size=8.0)
        assert np.array_equal(a.x, b.x) and np.array_equal(a.levels, b.levels)


def test_a_problem_has_the_same_answer_bit_for_bit_after_every_history():
    """Each problem of the worked network's sequence, solved by a new solver and after each history
    of two other problems of it, which leave other bases to start from (one basis differs from a new
    solver's, none, at least): the same answer, bit for bit."""
    problems = sequence()
    for k, problem in enumerate(problems):
        alone = fresh(problem)
        others = [j for j in range(len(problems)) if j != k]
        for first, second in itertools.permutations(others, 2):
            solver = Solver()
            solver.solve(problems[first])
            solver.solve(problems[second])
            assert solver.basis is not None
            answer = solver.solve(problem)
            assert answer.x.tobytes() == alone.x.tobytes(), (k, first, second)
            assert np.asarray(answer.levels).tobytes() == np.asarray(alone.levels).tobytes()


def test_the_same_run_repeated_is_identical():
    first, second = run(Solver(), Solver()), run(Solver(), Solver())
    for a, b in zip(first, second):
        assert np.array_equal(a.x, b.x) and np.array_equal(a.levels, b.levels, equal_nan=True)


def test_a_problem_solved_again_on_a_kept_solver():
    solver = Solver()
    first = solver.solve(cases.bottlenecks(True))
    second = solver.solve(cases.bottlenecks(True))
    same(second, first, size=6.0)


def test_two_claims_that_hold_one_column_hold_it_with_the_larger_floor():
    """A flow's request of 3 L/h and its endpoint's of 2 L/h read the one column of the flow, and
    fair sharing holds both in tier 0 with one bound of that column, the larger floor
    (`fair._Claims.hold`). When an instance of HiGHS was kept and changed in place, it took a set of
    columns only with each once and changed nothing when the column came twice: in tier 1 the other
    flow took the outlet's 3 L/h, and the answer missed the program by 3 (a numerical failure). By
    hand: the flow keeps its 3 L/h, and the other flow, which asks 0.5 L/h, gets what the outlet
    leaves, none."""
    p = Problem()
    flow = p.unknown('flow', 0.0, 3.0, FLOW, 3.0)
    other = p.unknown('other', 0.0, np.inf, FLOW, 0.5)
    at_most(p, 'outlet', {flow: 1.0, other: 1.0}, 3.0)
    p.claim({flow: 1.0}, 3.0, 0)
    p.claim({flow: 1.0}, 2.0, 0)
    p.claim({other: 1.0}, 0.5, 1)
    answer = fresh(p)
    assert answer['flow'] == pytest.approx(3.0, abs=1e-6)
    assert answer['other'] == pytest.approx(0.0, abs=1e-6)
