"""A fair tier in physical rates, including rows with very different fractions per unit of rate."""

import pytest

from napkin.engine.solve import Problem, Solver
from tests.engine.solve.forms import at_least, at_most


@pytest.mark.parametrize('request_size', [999_999_999, 1e9, 1e12])
@pytest.mark.parametrize('minimum', [0, 0.5])
def test_a_small_positive_fraction_still_uses_the_available_capacity(request_size, minimum):
    problem = Problem()
    x = problem.unknown('x', 0, 1, target=request_size)
    if minimum:
        at_least(problem, 'minimum', {x: 1}, minimum)
    problem.claim({x: 1}, request_size)
    answer = Solver().solve(problem)
    assert answer['x'] == 1
    assert answer.levels[0] == pytest.approx(1 / request_size, rel=1e-12, abs=0)


def test_a_blocked_claim_and_a_tiny_positive_share_of_the_same_supply():
    # The blocked flow gets zero. The others divide one unit in the ratio 1:3,
    # so each receives 1 / 4,000,000,000 of its request.
    problem = Problem()
    a, b, c = problem.unknowns(('a', 'b', 'c'), 0, 1)
    at_most(problem, 'supply', {a: 1, b: 1, c: 1}, 1)
    at_most(problem, 'blocked', {a: 1}, 0)
    for flow, wanted in zip((a, b, c), (1e9, 1e9, 3e9)):
        problem.claim({flow: 1}, wanted)
    answer = Solver().solve(problem)
    assert answer.x == pytest.approx([0, 0.25, 0.75])
    assert answer.levels == pytest.approx([0, 1 / 4e9, 1 / 4e9], rel=1e-12, abs=0)


@pytest.mark.parametrize('large', [1e9, 1e12])
def test_unequal_requests_keep_the_same_fraction_of_the_shared_rate(large):
    problem = Problem()
    x, y = problem.unknowns(('x', 'y'), 0, large)
    available = large / 2
    at_most(problem, 'sharing', {x: 1, y: 1}, available)
    problem.claim({x: 1}, 1)
    problem.claim({y: 1}, large)
    answer = Solver().solve(problem)
    fraction = available / (1 + large)
    assert answer.levels == pytest.approx([fraction, fraction], rel=1e-9)
    assert answer.x == pytest.approx([fraction, large * fraction], rel=1e-9)


def test_zero_service_of_a_blocked_aggregate_leaves_another_large_claim_free():
    problem = Problem()
    large = 1e9
    x, y, z = problem.unknowns(('x', 'y', 'z'), 0, large)
    at_most(problem, 'sharing', {x: 1, y: 1, z: 1}, 0.75 * large)
    at_most(problem, 'blocked', {x: 1, y: 1}, 0)
    problem.claim({x: 1, y: 1}, large)
    problem.claim({z: 1}, large)
    answer = Solver().solve(problem)
    assert answer.levels == pytest.approx([0, 0.75])
    assert answer.x == pytest.approx([0, 0, 0.75 * large])


def test_the_later_tier_keeps_a_large_aggregate_at_its_fair_level():
    problem = Problem()
    large = 1e9
    x, y, z = problem.unknowns(('x', 'y', 'z'), 0, large)
    at_most(problem, 'sharing', {x: 1, y: 1, z: 1}, large)
    problem.claim({x: 1, y: 1}, 2 * large)
    problem.claim({z: 1}, 3 * large)
    problem.claim({x: 1}, large, tier=1)
    answer = Solver().solve(problem)
    assert answer.levels == pytest.approx([0.2, 0.2, 0.4], rel=1e-9)
    assert answer.x == pytest.approx([0.4 * large, 0, 0.6 * large], rel=1e-9, abs=1e-6)
