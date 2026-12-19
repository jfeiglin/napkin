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


def test_the_choices_of_a_list_are_combined_without_expanding_all_rows(monkeypatch):
    """Many two-valued entries, with an interior value that can determine the final divisor."""
    product = comparisons.product

    def pairs(*args):
        assert len(args) <= 2
        return product(*args)

    monkeypatch.setattr(comparisons, 'product', pairs)
    choices = [expr.if_else(expr.ref(f'p{i}'), expr.const(1), expr.const(2)) for i in range(32)]
    policy = Comparisons(None)
    assert set(policy._sides(expr.call('max', [*choices, expr.const(1.5)]))) == {1.5, 2}
    assert set(policy._sides(expr.call('min', [*choices, expr.const(1.5)]))) == {1, 1.5}
    assert set(policy._sides(expr.call('sum', choices))) == set(range(32, 65))


def test_a_fixed_argument_keeps_its_value_through_a_named_root_and_a_power():
    policy = Comparisons(None, named=lambda name: Binding(1, expr.const(4)))
    root = expr.call('sqrt', [expr.ref('four')])
    power = expr.binary('pow', expr.ref('four'), expr.const(0.5))
    assert policy._sides(root) == policy._sides(power) == (2,)


def test_a_choice_remains_a_possible_divisor_in_the_core_and_its_independent_walk():
    from napkin.core import evaluation
    from tests.core.reference import UNITS, walked

    choice = expr.const(17)
    for i in range(16, 0, -1):
        test = expr.compare(['eq'], [expr.ref('which'), expr.const(i)])
        choice = expr.if_else(test, expr.const(i), choice)
    divisor = expr.binary('sub', choice, expr.const(8.125))
    ratio = expr.binary('div', expr.ref('x'), divisor)
    near = expr.compare(['eq'], [ratio, expr.const(5e-9)])
    values = {'which': 8, 'x': 0}
    assert walked(near, values)
    assert evaluation.value(near, values, UNITS)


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
    operands = comparisons._numeric_parts

    def observe(node, *, scale):
        compiled.append(node)
        return operands(node, scale=scale)

    monkeypatch.setattr(comparisons, '_numeric_parts', observe)
    sizes = {'small.amount': 2, 'large.amount': 7}
    policy = Comparisons(None, named=lambda name: Binding(1, sizes[name]))
    for index, expected in enumerate([4, 14]):
        view = policy.for_row({'amount': tuple(sizes)}, index)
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


def test_a_masked_row_reuses_its_decisions_and_only_rechecks_literals_on_redefinition():
    import numpy as np

    from napkin.core import arrays
    from napkin.core.units import UnitSystem
    from tests import texts

    units = UnitSystem({})
    seen = []

    def bind(name):
        assert name == 'a.x'  # the unselected row is never touched
        seen.append(name)
        return Binding(1, 1)

    policy = units.comparisons
    policy.named = bind
    node = texts.read('enabled and x > 0')
    columns = {'x': ('a.x', 'b.x')}
    env = {'enabled': np.array([True, False]), 'x': np.array([5e-10, 0.0])}
    for step in range(3):
        if step == 2:
            policy.invalidate_definitions()
        seen.clear()
        assert arrays.values(node, env, units, 2, columns).tolist() == [False, False]
        assert len(seen) == (2, 0, 1)[step]  # floor and literal, cached, then just the literal


def test_a_warm_batch_looks_up_its_binding_once_for_both_widths_and_exact_gaps():
    import numpy as np

    class Column(tuple):
        lookups = 0

        def __hash__(self):
            self.lookups += 1
            return super().__hash__()

    column = Column(('a', 'b'))
    policy = Comparisons(None, named=lambda _: Binding(1, 2, expr.const(3)))
    nodes = expr.ref('x'), expr.const(0)

    def check(limit):
        column.lookups = 0
        bands, exact = policy.rows(nodes, {'x': column}, 2, None, np.full)
        assert bands.tolist() == [2 * policy.factor] * 2
        assert exact[0][0] == exact[1][0] == 3
        assert column.lookups <= limit

    check(2)  # lookup and insertion
    check(1)  # warm
    policy.invalidate_definitions()
    check(1)  # refresh the retained widths in place


def test_row_widths_and_exact_gaps_follow_the_same_mask_and_bindings():
    import numpy as np

    definitions = {'a': expr.const(1), 'b': expr.const(-2)}
    widths = {'a': 1, 'b': 4}
    bound, allocated = [], []

    def bind(name):
        bound.append(name)
        return Binding(1, widths[name], definitions[name])

    def allocate(count, fill):
        allocated.append(count)
        return np.full(count, fill)

    policy = Comparisons(None, named=bind)
    nodes = expr.ref('x'), expr.const(0)

    def check(names, rows, gaps):
        places = np.array(rows) if rows is not None else None
        bands, exact = policy.rows(nodes, {'x': names}, len(names), places, allocate)
        selected = names if rows is None else [names[i] for i in rows]
        assert bands.tolist() == [widths[name] * policy.factor for name in selected]
        assert {i: pair[0] for i, pair in exact.items()} == gaps

    names = ('a', 'b')
    check(names, [1], {1: -2})
    assert set(bound) == {'b'}
    check(names, None, {0: 1, 1: -2})
    bound.clear()
    check(names, [0], {0: 1, 1: -2})
    assert not bound

    # A captured value loses its exact gap. Neither row may keep an earlier decision.
    definitions.update(a=None, b=expr.const(3))
    policy.invalidate_definitions()
    check(names, [0], {})
    assert bound == ['a']
    check(names, None, {1: 3})
    assert allocated == [2]

    check(names[::-1], None, {0: 3})
    policy.factor /= 10
    check(names, [1], {1: 3})
    assert allocated == [2, 2, 2]


def test_rebinding_a_partial_batch_never_shares_row_decisions_or_exact_sums():
    import numpy as np

    from napkin.core import arrays
    from napkin.core.units import UnitSystem
    from tests import texts

    original = UnitSystem({})
    definitions = {'a': -1, 'b': 1}
    original.comparisons.named = lambda name: Binding(1, 1, expr.const(definitions[name]))
    columns = {'x': ('a', 'b')}
    node = texts.read('((x + 10000000000000000) - 10000000000000000 if x > 0 else -1) if enabled else 0')

    def read(units, values, enabled=(True, True)):
        env = {'enabled': np.array(enabled), 'x': np.array(values, dtype=float)}
        return arrays.values(node, env, units, 2, columns).tolist()

    assert read(original, [-1, 1], [True, False]) == [-1, 0]
    first, second = UnitSystem({}), UnitSystem({})
    first.comparisons = original.comparisons.rebound(first, lambda _: Binding(1, 1, expr.const(1)))
    second.comparisons = original.comparisons.rebound(
        second, lambda _: Binding(1, 1, expr.const(5e-10)), share_scales=True
    )
    assert read(first, [1, 1]) == [1, 1]
    assert read(second, [5e-10, 5e-10]) == [-1, -1]
    second.comparisons.factor = 1e-10
    assert read(second, [5e-10, 5e-10]) == [5e-10, 5e-10]
    assert read(original, [-1, 1]) == [-1, 1]
    for edit in [1, -1]:
        definitions['a'] = edit
        original.comparisons.invalidate_definitions()
        assert read(original, [edit, 1]) == [edit, 1]
        assert read(first, [1, 1]) == [1, 1]


def test_definition_changes_keep_the_unnamed_exact_gap_and_the_scale():
    policy = Comparisons(None, named=lambda _: Binding(1, 2))
    one, two = expr.const(1), expr.const(2)
    gap = policy.literal_gap(one, two)
    assert policy.floor(expr.ref('x'), one) == 2
    policy.invalidate_definitions()
    assert policy.literal_gap(one, two) is gap
    assert policy.floor(expr.ref('x'), one) == 2


def test_changing_factor_recomputes_the_scale_of_a_literal_choice():
    from napkin.core.evaluation import checked_value
    from napkin.core.units import UnitSystem
    from tests import texts

    units = UnitSystem({})
    test = texts.read('x * (2 if 1 > 0.9999999995 else 1) > 0')
    # The factor selects the multiplier. The scale of x and its value both grow by that multiplier.
    for factor, multiplier in [(1e-9, 1), (1e-10, 2), (1e-9, 1)]:
        units.comparisons.factor = factor
        assert not checked_value(test, {'x': 7.5e-11}, units)
        assert units.comparisons.floor(*test.children) == multiplier


def test_a_quantity_uses_each_possible_exponent_and_excludes_the_unit_name():
    from napkin.core.units import UnitSystem
    from tests import texts

    units = UnitSystem({'day': {'dimensions': {'time': 1}, 'scale': 24}})
    policy = units.comparisons
    sizes = {'x': 2, 'p': texts.read('1 if flag else 3')}
    policy.named = lambda name: Binding(1, sizes[name])
    quantity = texts.read("q(x, 'day')")
    power = texts.read("q(x, 'day') ** p")
    assert policy.floor(power, expr.const(0)) == 48**3
    assert policy.floor(quantity, expr.const(0)) == 48
    assert policy._sides(texts.read("q(p, 'day')")) == (24, 72)


def test_definition_edits_release_old_sum_bindings():
    import gc
    import weakref

    class Name(str):
        pass

    policy = Comparisons(None, named=lambda _: Binding(1, 1, expr.const(2)))
    total = expr.binary('add', expr.ref('x'), expr.const(1))
    previous = []
    for index in range(1000):
        member = Name(f'row{index}')
        previous.append(weakref.ref(member))
        widths, exact = policy.rows((total,), {'x': (member,)}, 1, None, None)
        assert widths is None and exact[0] == 3
        policy.invalidate_definitions()
    del member
    gc.collect()
    assert sum(ref() is not None for ref in previous) == 0
