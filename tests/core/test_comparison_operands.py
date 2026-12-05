"""The comparison walk shares expression structure across evaluations, and reads no value of the run."""

import sys
from fractions import Fraction

from napkin.core import comparisons, expr
from napkin.core.comparisons import Binding, Comparisons


def test_a_selection_is_one_operand_with_the_largest_floor_of_its_sides():
    """A choice and a read that selects among members are each one operand, whose floor is the largest
    of their sides' floors: nothing cancels through them, and a side that no quantity supplies counts
    with the size of its values."""
    flag, x, y, alias = map(expr.ref, ('flag', 'x', 'y', 'alias'))
    choice = expr.if_else(flag, x, y)
    roots = (expr.binary('sub', choice, choice), expr.binary('add', alias, choice))
    bindings = {'x': Fraction(1, 3), 'y': 5, 'alias': (choice, y)}
    calls = []

    def bind(name):
        calls.append(name)
        return Binding(1, bindings[name])

    policy = Comparisons(None, named=bind)
    cancelled, combined = policy.operands(roots)
    assert sorted(calls) == ['alias', 'x', 'y']  # no read of `flag`: a floor reads no value of the run
    assert cancelled.terms == {choice: 0} and cancelled.floor == 0
    assert combined.terms == {alias: 5, choice: 5} and combined.floor == 5

    mixed = expr.if_else(flag, x, expr.const(-8))
    (scale,) = Comparisons(None, named=bind).operands((mixed,))
    assert scale.terms == {mixed: 8} and scale.floor == 8


def test_a_number_that_a_choice_gives_scales_a_quantity_by_its_largest_size():
    flag, x = expr.ref('flag'), expr.ref('x')
    policy = Comparisons(None, named=lambda name: Binding(1, 2.0))
    factor = expr.if_else(flag, expr.const(0.5), expr.const(-3))
    product = expr.binary('mul', x, factor)
    quotient = expr.binary('div', x, factor)
    fixed = expr.binary('mul', x, expr.const(-3))
    ran = expr.binary('mul', x, expr.compare(['gt'], [x, expr.const(0)]))
    assert policy.floor(product, expr.const(0)) == 6.0
    assert policy.floor(quotient, expr.const(0)) == 4.0  # the smallest size but zero divides
    assert policy.operands((fixed,))[0].terms == {x: -6.0}  # a fixed number scales the terms
    assert policy.floor(ran, expr.const(0)) == 2.0  # a number that the run gives counts as one
    by_zero = expr.binary('div', x, expr.if_else(flag, expr.const(0), expr.const(4)))
    assert policy.floor(by_zero, expr.const(0)) == 0.5  # a division by zero adds nothing


def test_deep_inline_operations_and_named_scale_definitions_use_an_explicit_stack():
    depth = sys.getrecursionlimit() + 20
    leaf = expr.ref('leaf')
    body = leaf
    for _ in range(depth):
        body = expr.unary('pos', body)
    bindings = {f'n{i}': expr.ref(f'n{i + 1}') for i in range(depth)}
    bindings[f'n{depth}'] = body
    bindings['leaf'] = Fraction(1, 3)
    policy = Comparisons(None, named=lambda name: Binding(1, bindings[name]))
    (scale,) = policy.operands((expr.ref('n0'),))
    assert scale.terms == {leaf: Fraction(1, 3)} and scale.floor == Fraction(1, 3)


def test_row_views_reuse_the_walk_and_read_their_own_bindings(monkeypatch):
    quantity = expr.ref('amount')
    root = expr.binary('add', quantity, quantity)
    compiled = []
    operands = comparisons._scale_operands

    def observe(node):
        compiled.append(node)
        return operands(node)

    monkeypatch.setattr(comparisons, '_scale_operands', observe)
    sizes = {'small.amount': 2, 'large.amount': 7}
    policy = Comparisons(None, named=lambda name: Binding(1, sizes[name]))
    for row, expected in [('small', 4), ('large', 14)]:
        view = policy.for_row(None, lambda name: f'{row}.{name}')
        (scale,) = view.operands((root,))
        assert scale.terms == {quantity: expected}
    assert compiled == [root]


def test_a_floor_is_found_once_from_its_bindings(monkeypatch):
    flag, x, y = map(expr.ref, ('flag', 'x', 'y'))
    left, right = expr.if_else(flag, x, y), expr.const(0)
    policy = Comparisons(None, named=lambda name: Binding(1, {'x': Fraction(1, 3), 'y': 5}[name]))
    walks = []
    operands = Comparisons.operands

    def walked(self, roots):
        walks.append(roots)
        return operands(self, roots)

    monkeypatch.setattr(Comparisons, 'operands', walked)
    assert policy.floor(left, right) == 5 and len(walks) == 1
    assert policy.floor(left, right) == 5 and len(walks) == 1


def test_a_row_keeps_its_policy_and_what_it_learned_until_a_definition_clears_the_literals():
    from types import SimpleNamespace

    from napkin.core.arrays import _Pass

    policy = Comparisons(None, named=lambda name: Binding(1, 1))
    registry = SimpleNamespace(comparisons=policy)
    run = _Pass({}, registry, 2, {'this.x': ('a.x', 'b.x')})
    key = (expr.ref('this.x'), expr.const(0), (('this.x', ('a.x', 'b.x')),))
    first = run.row_policy(0, key)
    assert run.row_policy(0, key) is first and run.row_policy(1, key) is not first
    assert run.row_policy(0) is not first  # without a key, a row's policy is made for that read only
    policy.floors.clear()  # no floor changes it
    assert run.row_policy(0, key) is first
    policy.literals.clear()  # a new definition
    assert run.row_policy(0, key) is not first
