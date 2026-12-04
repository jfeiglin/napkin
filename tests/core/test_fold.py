"""The two walks of the core with no recursion (`napkin/core/fold.py`): `walked` over the computations
of the dependency graph, and `fold` over the parts of an expression."""

import sys

import pytest

from napkin.core import expr, ops
from napkin.core.fold import PARTS, fold, walked

DEEP = 4 * sys.getrecursionlimit()


def leaves(node):
    """`known` of a fold that settles only constants and references: 1 each."""
    return 1 if isinstance(node, (expr.Const, expr.Ref)) else PARTS


def counted(context, node):
    """A handler that adds the counts of the parts of a node, and counts each call in `context`."""
    context.append(node)
    total = 1
    for part in node.children:
        total += yield part
    return total


COUNTED = ops.handlers('a count of the parts', dict.fromkeys(ops.OPERATIONS, counted))


def test_a_chain_of_parts_deeper_than_the_limit_of_recursion_folds():
    node = expr.ref('x')
    for _ in range(DEEP):
        node = expr.binary('add', node, expr.ref('y'))
    assert fold(node, COUNTED, leaves, []) == 2 * DEEP + 1


def test_a_part_that_an_expression_holds_in_many_places_is_folded_once():
    node = expr.ref('x')
    for _ in range(80):
        node = expr.binary('mul', node, node)  # 2**80 paths to `x`, and 81 different nodes
    calls = []
    assert fold(node, COUNTED, leaves, calls) == 2**81 - 1
    assert len(calls) == 80 == len(set(calls))
    # A memo of the caller keeps the values for the next call.
    memo, calls = {}, []
    fold(node, COUNTED, leaves, calls, memo)
    fold(node, COUNTED, leaves, calls, memo)
    assert len(calls) == 80 and memo[node] == 2**81 - 1


def test_a_handler_asks_only_for_the_parts_that_it_needs_in_its_own_order():
    asked = []

    def known(node):
        if isinstance(node, (expr.Const, expr.Ref)):
            asked.append(expr.text(node))
            return node.value if isinstance(node, expr.Const) else node.name
        return PARTS

    def choice(context, node):
        test = yield node.test
        return (yield node.body if test else node.orelse)

    def later_first(context, node):
        right = yield node.right
        left = yield node.left
        return f'{left}-{right}'

    table = ops.handlers('a test', {**dict.fromkeys(ops.OPERATIONS, later_first), 'if': choice})
    node = expr.if_else(expr.const(True), expr.binary('sub', expr.ref('a'), expr.ref('b')), expr.ref('c'))
    assert fold(node, table, known) == 'a-b'
    assert asked == ['True', 'b', 'a']


def test_a_failure_of_a_part_is_raised_in_the_handler_that_asked_for_it():
    def known(node):
        if isinstance(node, expr.Ref):
            raise KeyError(node.name)
        return 0 if isinstance(node, expr.Const) else PARTS

    def guarded(context, node):
        try:
            return (yield node.left) + (yield node.right)
        except KeyError as missing:
            context.append(missing.args[0])
            return -1

    def plain(context, node):
        raise ArithmeticError(expr.text(node))

    table = ops.handlers('a test', {**dict.fromkeys(ops.OPERATIONS, plain), 'add': guarded})
    caught = []
    assert fold(expr.binary('add', expr.ref('x'), expr.const(1)), table, known, caught) == -1
    assert caught == ['x']
    # A failure that no handler catches leaves the fold, and nothing of the failed part is kept.
    memo = {}
    node = expr.binary('add', expr.unary('neg', expr.const(2)), expr.const(1))
    with pytest.raises(ArithmeticError, match='-2'):
        fold(node, table, known, caught, memo)
    assert not memo  # the left side failed first, and the right side was never asked
    with pytest.raises(KeyError):
        fold(expr.ref('x'), table, known)


def test_walked_throws_the_failure_of_a_computation_into_the_one_that_waits_for_it():
    def failing():
        raise ValueError('inner')
        yield  # a computation is a generator

    def waiting():
        try:
            yield failing()
        except ValueError as problem:
            return f'caught {problem}'

    assert walked(waiting()) == 'caught inner'
    with pytest.raises(ValueError, match='inner'):
        walked(failing())

    def chain(depth):
        return depth if depth == 0 else 1 + (yield chain(depth - 1))

    assert walked(chain(DEEP)) == DEEP
