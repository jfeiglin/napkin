"""The sign of an expression (`napkin/core/signs.py`): from the signs that the caller knows, by the
rule of each operation."""

import pytest

from napkin.core import expr, signs
from napkin.core.fold import PARTS
from tests import texts

KNOWN = {'p': 1, 'n': -1, 'zero': 0}  # names of a known sign; any other name has none


def known(node):
    if isinstance(node, expr.Const):
        value = node.value
        return signs.of_number(value) if type(value) in (int, float) else None
    if isinstance(node, expr.Ref):
        return KNOWN.get(node.name)
    return PARTS


@pytest.mark.parametrize(
    ('source', 'sign'),
    [
        ('-p', -1),
        ('+n', -1),
        ('p + 2', 1),
        ('p - n', 1),
        ('p - p', None),
        ('p + zero', 1),
        ('zero - n', 1),
        ('p * n', -1),
        ('x * zero', 0),
        ('zero / x', 0),
        ('p / zero', 0),
        ('p / x', None),
        ('max(n, x, p)', 1),
        ('max(n, n)', -1),
        ('max(n, zero, -p)', 0),
        ('max(x, zero)', 1),
        ('min(p, x, zero)', -1),
        ('min(p, 3)', 1),
        ('min(p, zero, 2)', 0),
        ('min(zero, zero)', 0),
        ('sum(p, 2, p)', 1),
        ('sum(p, zero)', 1),
        ('sum(zero, n, 0)', -1),
        ('sum(zero, 0)', 0),
        ('sum(p, n)', None),
        ('abs(x)', 1),
        ("q(n, 'h')", -1),
        ('exp(x)', None),
        ('p if x > 0 else p', 1),
        ('zero if x > 0 else p', 1),
        ('n if x > 0 else zero', -1),
        ('zero if x > 0 else 0', 0),
        ('p if x > 0 else n', None),
        ('x if x > 0 else p', None),
        ('x', None),
        ('True', None),
    ],
)
def test_the_sign_of_an_expression(source, sign):
    assert signs.of(texts.read(source), known) == sign


@pytest.mark.parametrize(
    ('source', 'sign'),
    [
        ('n if fixed else p', -1),
        ('n if not fixed else p', 1),
        ('n if x > 0 else p', None),
        ('(n if fixed else x) + n', -1),
    ],
)
def test_a_choice_whose_test_the_caller_knows_has_the_sign_of_the_branch_that_it_takes(source, sign):
    def test(node):
        return {'fixed': True, 'not fixed': False}.get(expr.text(node))

    assert signs.of(texts.read(source), known, test) == sign


def test_the_sign_of_a_number():
    assert [signs.of_number(v) for v in (2, -0.5, 0, -0.0, float('nan'))] == [1, -1, 0, 0, 0]
