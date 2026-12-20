"""Terminal comparison scales need extrema. Further arithmetic can need every choice."""

import operator
from fractions import Fraction
from random import Random

import pytest

from napkin.core import expr, literals
from napkin.core.comparisons import Binding, Comparisons

X, A, B, K = map(expr.ref, ('x', 'a', 'b', 'k'))
ZERO = expr.const(0)
ARITHMETIC = {'add': operator.add, 'sub': operator.sub, 'mul': operator.mul, 'div': operator.truediv}


def policy(a, b, expression):
    bindings = {'x': 3, 'a': tuple(map(expr.const, a)), 'b': tuple(map(expr.const, b)), 'k': expression}
    return Comparisons(None, named=lambda name: Binding(1, bindings[name]))


@pytest.mark.parametrize('name', ARITHMETIC)
@pytest.mark.parametrize('count', [2, 5, 16, 17])
@pytest.mark.parametrize('scale', [False, True])
def test_floor_matches_all_literal_pairs_with_signed_offsets_and_scaling(name, count, scale):
    rng = Random(count)
    for _ in range(8):
        a, b = (rng.sample(range(-10, 11), count) for _ in range(2))
        offset = rng.randrange(-5, 6)
        body = expr.binary(name, A, B)
        shifted = expr.binary('sub', expr.const(offset), expr.binary('add', body, expr.const(0.25)))
        expected = {
            offset - (ARITHMETIC[name](Fraction(x), Fraction(y)) + Fraction(1, 4))
            for x in a
            for y in b
            if name != 'div' or y
        }
        if scale:
            scaled = expr.binary('mul', expr.const(-2), expr.unary('neg', shifted))
            shifted = expr.binary('sub', expr.const(1), expr.binary('div', scaled, expr.const(3)))
            expected = {1 - 2 * value / 3 for value in expected}
        comparison = policy(a, b, shifted)
        for factor in (shifted, K):
            assert comparison.floor(expr.binary('mul', X, factor), ZERO) == 3 * max(map(abs, expected))
            nonzero = [abs(value) for value in expected if value]
            assert comparison.floor(expr.binary('div', X, factor), ZERO) == (
                3 / min(nonzero) if nonzero else 0
            )
        # A scale-only query must never poison a later arithmetic or exponent query.
        assert set(comparison._sides(K)) == expected


def test_zero_and_signed_singletons_keep_distinct_cancellation_rules():
    product = expr.binary('mul', A, B)
    scaled = expr.binary('mul', X, K)
    negative = policy([-1, -1], [2, 2], product)
    assert negative.floor(expr.binary('add', scaled, expr.binary('mul', X, expr.const(2))), ZERO) == 0
    signed = policy([-1, 1], [-1, 1], product)
    assert signed.floor(expr.binary('sub', scaled, X), ZERO) == 3
    for a, b in (([0], [-1, 1]), ([-1, 1], [0])):
        assert policy(a, b, product).floor(expr.binary('div', X, K), ZERO) == 0
    both = policy([-1, 1], [0, 1], expr.binary('add', A, B))
    assert both.floor(expr.binary('div', X, K), ZERO) == 3


def test_a_nonfinite_intermediate_must_be_discarded_before_the_offset():
    added = expr.binary('add', A, B)
    shifted = expr.binary('sub', added, expr.const(1e308))
    comparison = policy([0, 1e308], [0, 1e308], shifted)
    assert comparison._scale_sides(K) == comparison._sides(K) == (-Fraction(10**308), 0)


def choice(values):
    top = expr.const(values[-1])
    for value in reversed(values[:-1]):
        top = expr.if_else(expr.ref('flag'), expr.const(value), top)
    return top


def test_an_inline_choice_preserves_closed_arms_and_shared_subtrees():
    closed = expr.if_else(expr.const(False), expr.const(100), expr.const(5))
    tree = expr.if_else(expr.ref('flag'), expr.const(1), closed)
    for _ in range(20):
        tree = expr.if_else(expr.ref('flag'), tree, tree)
    assert Comparisons(None)._sides(tree) == (1, 5)


def count_operation(monkeypatch, name):
    operation = literals.EXACT[name]

    def counted(x, y):
        counted.calls += 1
        return operation(x, y)

    counted.calls = 0
    monkeypatch.setitem(literals.EXACT, name, counted)
    return counted


@pytest.mark.parametrize('name', ARITHMETIC)
def test_large_pairs_need_only_row_endpoints_and_neighbours_of_zero(name, monkeypatch):
    n = 900
    a, b = choice(range(1, n + 1)), choice(range(n, n * n + 1, n))
    pair = expr.binary(name, a, b)
    # The sum spans 901..810900. Shift it onto an exact interior zero.
    shifted = expr.binary('sub', pair, expr.const(405900))
    counted = count_operation(monkeypatch, name)
    comparison = Comparisons(None)
    maximum = {'add': 810900, 'sub': 809999, 'mul': 729000000, 'div': 1}
    assert comparison.floor(expr.binary('mul', X, pair), ZERO) == maximum[name]
    assert counted.calls <= n * (n.bit_length() + 5)
    if name == 'add':
        counted.calls = 0
        assert comparison.floor(expr.binary('div', X, shifted), ZERO) == 1
        assert counted.calls <= n * (n.bit_length() + 5)


@pytest.mark.parametrize(
    ('wrap', 'nearest'),
    [
        (lambda p: p, 205),
        (lambda p: expr.unary('pos', p), 205),
        (lambda p: expr.unary('neg', p), 205),
        (lambda p: expr.binary('mul', expr.const(2), p), 410),
        (lambda p: expr.binary('mul', p, expr.const(-2)), 410),
        (lambda p: expr.binary('mul', p, ZERO), 0),
        (lambda p: expr.binary('div', p, expr.const(-2)), 102.5),
    ],
    ids=['bare', 'positive', 'negative', 'double', 'reverse', 'zero', 'divide'],
)
def test_literal_wrappers_keep_the_final_product_out_of_the_expansion(wrap, nearest, monkeypatch):
    # Disjoint prime powers give n**d distinct products at depth d. For four
    # factors we still expand the first three, then visit only the row ends.
    n = 10
    a, b, c, d = (choice([base**k for k in range(1, n + 1)]) for base in (2, 3, 5, 7))
    product = expr.binary('mul', expr.binary('mul', expr.binary('mul', a, b), c), d)
    divisor = wrap(expr.binary('sub', product, expr.const(5)))
    counted = count_operation(monkeypatch, 'mul')
    comparison = Comparisons(None)
    assert comparison.floor(expr.binary('div', X, divisor), ZERO) == (1 / nearest if nearest else 0)
    assert counted.calls <= n**2 + n**3 + 4 * n
    assert max(map(len, comparison._possible.values())) <= n**3


def test_scaling_discards_overflow_before_a_later_division_returns_to_range():
    product = expr.binary('mul', A, B)
    twice = expr.binary('mul', expr.const(2), product)
    restored = expr.binary('div', twice, expr.const(2))
    comparison = policy([1, 1e308], [0, 1], restored)
    assert set(comparison._scale_sides(K)) == {0, 1}


def test_reciprocal_across_a_pole_needs_interior_values():
    shifted = expr.binary('sub', expr.binary('add', A, B), expr.const(5))
    reciprocal = expr.binary('div', expr.const(2), shifted)
    comparison = policy([0, 4, 5, 6, 12], [0, 1], reciprocal)
    assert comparison.floor(expr.binary('mul', X, K), ZERO) == 6
    assert comparison.floor(expr.binary('div', X, K), ZERO) == 12
    assert policy([0, 1], [1, 2], expr.binary('div', shifted, ZERO))._scale_sides(K) == ()
