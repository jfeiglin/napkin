"""The linear form of an expression (`napkin/core/linear.py`): the rule of each operation is the one
that its contract names (`ops.Operation.linear`), and the caller settles what it knows."""

import pytest

from napkin import expressions
from napkin.core import evaluation, expr, linear, ops
from napkin.core.errors import ExpressionError
from napkin.core.fold import PARTS
from tests import texts
from tests.units import library

UNITS = expressions.UnitSystem(library()['units'])
FIXED = {'k': 4.0, 'c': True, 'zero': 0.0}  # names fixed for the run, with their values


def known(node):
    """A caller that counts each name that is not fixed as a term of its own, and fails on `bad`."""
    if expr.names(node) <= FIXED.keys():
        return {}
    if isinstance(node, expr.Ref):
        if node.name == 'bad':
            raise LookupError('bad')
        return {node.name: (1.0, 1.0)}
    return PARTS


def constant(node):
    if not expr.names(node) <= FIXED.keys():
        return None
    try:
        return evaluation.checked_value(node, dict(FIXED), UNITS)
    except ExpressionError:
        return None


def form(source):
    return linear.form(texts.read(source), known, constant, constant)


def test_the_form_of_sums_differences_products_quotients_and_choices():
    assert form('x + 2 * y - z / k') == {'x': (1.0, 1.0), 'y': (2.0, 2.0), 'z': (-0.25, -0.25)}
    assert form('-(x - y) + sum(x, y, x)') == {'x': (1.0, 1.0), 'y': (2.0, 2.0)}
    assert form('k * x if c else y') == {'x': (4.0, 4.0)}
    assert form('x * k + k') == {'x': (4.0, 4.0)}
    assert form('x - x') == {}  # a term whose coefficient is 0 leaves the form
    assert form('k * zero') == {}


@pytest.mark.parametrize(
    'source', ['x * y', 'x / zero', 'x / y', 'exp(x)', 'min(x, y)', 'x if x > y else y', 'x ** 2']
)
def test_what_no_rule_writes_is_nonlinear(source):
    with pytest.raises(linear.Nonlinear):
        form(source)


def test_a_failure_is_found_on_the_right_side_of_a_sum_first_and_in_the_arguments_of_sum_from_the_left():
    with pytest.raises(LookupError):
        form('x * y + bad')
    with pytest.raises(linear.Nonlinear):
        form('bad + x * y')
    with pytest.raises(LookupError):
        form('sum(bad, x * y)')


def test_the_rule_of_each_operation_is_its_contract():
    for name, operation in ops.OPERATIONS.items():
        assert operation.linear is None or operation.linear in ops.LINEAR_RULES, name
        if operation.linear == 'sum':
            assert set(operation.monotone) <= {'+', '-'}, name
        if operation.linear is not None:
            assert linear.TABLE[name] is linear.RULES[operation.linear], name


def test_the_arithmetic_of_forms():
    a, b = {'x': (1.0, 2.0), 'y': (-1.0, 0.5)}, {'y': (1.0, -0.5), 'z': (3.0, 3.0)}
    assert linear.added(a, b) == {'x': (1.0, 2.0), 'z': (3.0, 3.0)}
    assert list(linear.added(a, b)) == ['x', 'z']
    assert linear.scaled(a, -2) == {'x': (-4.0, -2.0), 'y': (-1.0, 2.0)}
    assert linear.scaled(a, 0) == {}
    assert linear.widened({'x': (1.0, 2.0), 'y': (-3.0, -1.0)}) == {'x': (0.0, 2.0), 'y': (-3.0, 0.0)}
    assert linear.hull(a, ['x', 'y']) == (-1.0, 2.0)
    assert linear.hull(a, ['x', 'w']) == (0.0, 2.0)
    assert linear.hull(a, ['x'], zero=True) == (0.0, 2.0)
    assert linear.hull(a, []) == (0.0, 0.0)
