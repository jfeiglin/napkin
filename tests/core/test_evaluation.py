"""The value of an expression (`napkin/core/evaluation.py`).

The function of a node is checked against an interpreter that this file writes: it walks the node and
computes each part with Python's own operations, by the rules of the module (each value that a part
gives is finite and real; a choice, `and` and `or` compute only what they need; a name with no value
fails when it is reached). The two must give the same value of the same type, bit for bit, or both
fail. A consumer's table is whole.
"""

import math
import random

import pytest

from napkin import expressions
from napkin.core import comparisons, evaluation, expr, ops
from napkin.core.errors import ExpressionError
from tests import texts
from tests.core.reference import FAILURES, ONE, ORDER, SCALES, UNITS, outcome, walked

NAMES = ('p.a', 'p.b', 'x.s', 'x.t', 'flag', 'm.mode', 'nowhere')
NUMBERS = (0, 1, 2, 3, 0.5, -1, 10, 1e-300, 1e300, 1e308, 7.25, 1000, 0.0, -0.0, 4.5, -2.5)


def leaf(rng):
    r = rng.random()
    if r < 0.45:
        return expr.ref(rng.choice(NAMES))
    if r < 0.5:
        return expr.const(rng.choice(('open', 'shut', True, False)))
    return expr.const(rng.choice(NUMBERS))


def made(rng, depth):
    """A random node of the language, made by the functions of `expr` and not from a text."""
    if depth == 0 or rng.random() < 0.15:
        return leaf(rng)
    a, b, c = (made(rng, depth - 1) for _ in range(3))
    k = rng.randrange(20)
    if k < 5:
        return expr.binary(rng.choice(('add', 'sub', 'mul', 'div', 'pow')), a, b)
    if k == 5:
        return expr.binary('pow', a, expr.const(rng.choice((2, 0.5, -1, 3, 2000))))
    if k == 6:
        return expr.unary(rng.choice(('neg', 'pos', 'not')), a)
    if k == 7:
        return expr.call(rng.choice(sorted(ONE)), [a])
    if k == 8:
        return expr.call(rng.choice(('min', 'max', 'sum')), [a, b, c][: rng.randrange(1, 4)])
    if k == 9:
        return expr.call('clip', [a, b, c])
    if k == 10:
        return expr.call('q', [a, expr.const(rng.choice(('h', 'days')))])
    if k < 13:
        return expr.compare([rng.choice(sorted(ORDER))], [a, b])
    if k == 13:
        if rng.random() < 0.3:
            return expr.call('within', [a, b, c])
        return expr.compare([rng.choice(sorted(ORDER)), rng.choice(sorted(ORDER))], [a, b, c])
    if k == 14:
        return expr.boolean(rng.choice(('and', 'or')), [a, b, c][: rng.randrange(2, 4)])
    if k == 15:
        return expr.call(rng.choice(('any', 'all')), [a, b, c][: rng.randrange(1, 4)])
    return expr.if_else(a, b, c)


def environment(rng):
    env = {name: rng.choice((*NUMBERS, math.inf, math.nan)) for name in ('p.a', 'p.b', 'x.s', 'x.t')}
    env['flag'] = rng.choice((True, False, 0, 1))
    env['m.mode'] = rng.choice(('open', 'shut'))
    return env


def test_the_scales_of_the_units_of_this_file_are_those_of_the_registry():
    assert SCALES == {'h': 1.0, 'days': 24.0}
    for name, scale in SCALES.items():
        assert UNITS.parse_unit(name).scale == scale and type(UNITS.parse_unit(name).scale) is float


def test_the_function_of_a_node_gives_what_a_walk_of_the_node_gives():
    rng = random.Random(20261112)
    seen = {'fails': 0, 'values': 0}
    kinds = set()
    for _ in range(4000):
        node, env = made(rng, rng.randrange(1, 5)), environment(rng)
        want = outcome(lambda: walked(node, env))
        assert outcome(lambda: evaluation.value(node, env, UNITS)) == want, (expr.text(node), env)
        seen['fails' if want == ('fails',) else 'values'] += 1
        kinds |= {ops.operation_of(part) for part in expr.walk(node)}
        # A failure of the function is an error of an expression or one of Python's arithmetic.
    assert min(seen.values()) > 800, seen
    # Each operation of the language was in some node.
    assert kinds - {None} == set(ops.OPERATIONS)


def test_only_the_part_that_is_reached_is_computed():
    """A part that fails, fails the evaluation that reaches it, and no other."""
    read = texts.read
    env = {'ok': True, 'no': False, 'zero': 0, 'x': 2.5}
    for source, want in (
        ('x if ok else 1 / zero', 2.5),
        ('1 / zero if no else x', 2.5),
        ('no and 1 / zero > 0', False),
        ('ok or missing.name > 0', True),
        ('x if ok else missing.name', 2.5),
        ('x if ok else exp(x, x)', 2.5),  # a wrong number of arguments, not reached
        ('zero > 1 > 1 / zero', False),  # a chain stops at the first link that fails to hold
    ):
        assert evaluation.value(read(source), env, UNITS) == want
    for source, message in (
        ('x if no else 1 / zero', 'division by zero'),
        ('ok and missing.name > 0', "Missing value for 'missing.name'"),
        ('x if no else exp(x, x)', 'Invalid argument count for exp'),
        ('x * 1e308 * 10', 'nonfinite'),
        ('(0 - x) ** 0.5', 'non-real'),
        ('x ** 2000', 'Exponent exceeds supported magnitude 1024'),
        ('clip(x, 2, 1)', 'clip lower bound exceeds upper bound'),
        ('ln(zero)', 'log'),
        ('sqrt(-x)', 'sqrt'),
        ('exp(x * 1000)', 'math range error'),
        ("q(x * 1e307, 'days')", 'Unit conversion overflow'),
    ):
        with pytest.raises(FAILURES, match=message):
            evaluation.value(read(source), env, UNITS)
        assert evaluation.value(read(f'0 if ok else ({source})'), env, UNITS) == 0


def test_the_functions_of_the_last_nodes_are_kept_and_no_more(monkeypatch):
    node = texts.read('kept.x + 1')
    assert evaluation.function(node) is evaluation.function(node)
    monkeypatch.setattr(evaluation, 'LIMIT', 8)
    nodes = [expr.binary('add', expr.ref('kept.x'), expr.const(k)) for k in range(40)]
    for k, each in enumerate(nodes):
        assert evaluation.value(each, {'kept.x': 1}, UNITS) == 1 + k
    assert len(evaluation._FUNCTIONS) <= 8
    # A node whose function was dropped gets a new one, with the same value.
    assert evaluation.value(nodes[0], {'kept.x': 1}, UNITS) == 1


def test_scalar_code_reuse_keeps_bindings_operands_units_and_lazy_failures_separate(monkeypatch):
    from collections import OrderedDict

    import numpy as np

    from napkin.core import arrays
    from napkin.core.units import UnitSystem

    monkeypatch.setattr(evaluation, '_CODE', OrderedDict())
    monkeypatch.setattr(evaluation, '_FUNCTIONS', OrderedDict())
    monkeypatch.setattr(evaluation, 'CODES', 2)
    shape = "(q(2, 'cup') if row.level > 0 else (row.offset + 1e16) - 1e16) if row.on else row.missing"
    cases = []
    for owner, cup, floor, offset in [('north', 2, 1, 0.25), ('south', 3, 1e-5, 0.75)]:
        node = texts.read(shape.replace('row.', owner + '.'))
        units = UnitSystem({'cup': {'dimensions': {'volume': 1}, 'scale': cup}})
        fields = {owner + '.level': (1, floor), owner + '.offset': (1, expr.const(offset))}
        units.comparisons.named = lambda name, fields=fields: fields.get(name, (1, 1))
        env = {owner + '.level': 1e-10, owner + '.offset': offset, owner + '.on': True}
        cases.append((owner, node, evaluation.function(node), units, env))
    assert cases[0][2].__code__ is cases[1][2].__code__

    for k in range(8):
        evaluation.function(texts.read(f'other.x * {k}'))
    assert len(evaluation._CODE) == 2
    for (owner, node, scalar, units, env), expected in zip(cases, (0.25, 6), strict=True):
        assert scalar(env, units) == expected
        columns = {name: np.array([value, value]) for name, value in env.items()}
        assert arrays.values(node, columns, units, 2).tolist() == [expected, expected]
        # A shared function still uses its own environment key on the branch that fails.
        blocked = {**env, owner + '.on': False}
        with pytest.raises(ExpressionError, match=rf"Missing value for '{owner}\.missing'"):
            scalar(blocked, units)
        # The identical code can run under a different unit policy at the next call.
        changed = UnitSystem({'cup': {'dimensions': {'volume': 1}, 'scale': 5}})
        assert scalar({**env, owner + '.level': 2}, changed) == 10
        different_literal = texts.read(
            shape.replace('row.', owner + '.').replace("q(2, 'cup')", "q(3, 'cup')")
        )
        assert evaluation.checked_value(different_literal, {**env, owner + '.level': 2}, changed) == 15
        dividing = texts.read(f'1 / {owner}.zero')
        with pytest.raises(ExpressionError, match=rf'{owner}\.zero.*division by zero'):
            evaluation.checked_value(dividing, {owner + '.zero': 0}, units)


def test_this_consumer_has_a_handler_for_each_operation():
    assert set(evaluation.TABLE) == set(ops.OPERATIONS)
    assert set(comparisons.ORDER) == set(expr.COMPARE.values())
    # The names that the written code reads are there for each function of the language but `q`,
    # which the registry converts, `clip` and `within`, which have their own functions, and the
    # functions over the members of a list: `sum` has its own function, and `any` and `all` are
    # written as `or` and `and`.
    assert expr.FUNCTIONS - {'q', 'clip', 'within', 'sum', 'any', 'all'} <= set(evaluation.RUNTIME)
    assert {'_sum', '_clip', '_within'} <= set(evaluation.RUNTIME)


def test_the_entry_of_an_expression_reads_a_number_as_the_constant_that_it_is():
    for number, wanted in ((-0.0, (float, (-0.0).hex())), (3, (int, 3)), (True, (bool, True))):
        assert outcome(lambda number=number: expressions.evaluate(number, {}, UNITS)) == wanted
    for bad in (math.inf, math.nan):
        with pytest.raises(ExpressionError, match='Nonfinite literal'):
            expressions.evaluate(bad, {}, UNITS)
    # A source that is no text and no number is an error of an expression, and so is its value.
    with pytest.raises(ExpressionError):
        expressions.evaluate(None, {}, UNITS)
    with pytest.raises(ExpressionError):
        expressions.evaluate(b'1 + 1', {}, UNITS)


# ---- a tree that is deeper than the code that Python reads ----------------------------------------------
#
# Python reads no code with more than 200 brackets one inside the other. The code of a deep node is
# written in parts (`_Writer.split`, `evaluation.SPLIT`). The oracle is the walk of the whole node.

MILD = (0.5, 1, 2, 3, 7.25, -2.5, 4.5, 0.1)


def tall(rng, height, mild=False):
    """A random node whose tree has at least `height` levels: a random node at the bottom, and at
    each level one more operation with it on one side and a small random node on the other. With
    `mild`, the numbers and the operations keep the value in range, so the node has a value."""

    def small():
        if not mild:
            return made(rng, 1)
        return (
            expr.ref(rng.choice(('p.a', 'p.b', 'x.s', 'x.t')))
            if rng.random() < 0.6
            else expr.const(rng.choice(MILD))
        )

    node = small() if mild else made(rng, 2)
    for _ in range(height):
        other, third = small(), small()
        k = rng.randrange(9)
        if k < 4:
            sides = (node, other) if rng.random() < 0.7 else (other, node)
            node = expr.binary(rng.choice(('add', 'sub') if mild else ('add', 'sub', 'mul', 'div')), *sides)
        elif k == 4:
            test = expr.compare(['lt'], [other, third]) if mild else other
            node = expr.if_else(test, node, third) if rng.random() < 0.5 else expr.if_else(test, third, node)
        elif k == 5:
            node = expr.call(rng.choice(('min', 'max')), [node, other])
        elif k == 6:
            node = expr.unary('neg', node)
        elif k == 7:
            node = expr.call('clip', [node, expr.const(-50), expr.const(60)])
        else:
            # A yes/no part in the middle of the tree: the level above it reads it as a number.
            node = expr.boolean(rng.choice(('and', 'or')), [expr.compare(['ge'], [other, third]), node])
            node = expr.if_else(node, other, third)
    return node


def mild_environment(rng):
    return {name: rng.choice(MILD) for name in ('p.a', 'p.b', 'x.s', 'x.t')}


def test_a_node_that_is_deeper_than_the_code_that_python_reads_gives_what_a_walk_of_it_gives():
    """The value of the function of a deep node, of the same type, bit for bit, and whether it
    fails, are those of the walk of the whole node: also where a choice, `and` or `or` leaves a
    part out that would fail."""
    rng = random.Random(20261114)
    seen = {'fails': 0, 'values': 0}
    for case in range(400):
        mild = case % 2 == 0
        node = tall(rng, rng.randrange(30, 160), mild)
        env = mild_environment(rng) if mild else environment(rng)
        assert expr.height(node) > evaluation.SPLIT
        want = outcome(lambda: walked(node, env))
        assert outcome(lambda: evaluation.value(node, env, UNITS)) == want, (expr.text(node)[:200], env)
        seen['fails' if want == ('fails',) else 'values'] += 1
    # Both kinds are there in number: a walk that fails, and a walk with a value.
    assert min(seen.values()) > 100, seen


def depth_of_the_code(node, cut, top):
    """The operations one inside the other in the code of `top`, when each node of `cut` has code
    of its own: the code of a part goes down to a name, a number or such a node."""
    if node in cut and node is not top:
        return 0
    return 1 + max((depth_of_the_code(child, cut, top) for child in node.children), default=0)


def chain(height, bottom):
    node = bottom
    for _ in range(height - expr.height(bottom)):
        node = expr.call('min', [node, expr.ref('p.b')])
    return node


@pytest.mark.parametrize('first', [evaluation.SPLIT - 1, evaluation.SPLIT, evaluation.SPLIT + 1])
@pytest.mark.parametrize('second', [evaluation.SPLIT - 2, evaluation.SPLIT - 1, evaluation.SPLIT + 3])
@pytest.mark.parametrize(
    'above', [evaluation.SPLIT - 2, evaluation.SPLIT - 1, evaluation.SPLIT, 3 * evaluation.SPLIT]
)
def test_no_code_is_deeper_than_the_limit_whatever_the_form_of_the_tree(first, second, above):
    """A tree with two deep branches under a chain. A rule that cuts at each height that is a
    multiple of the limit leaves code of almost two times the limit here: the chain down to the
    place where the branches meet, and then the branch that is one level short of a cut. The parts
    are cut so that the code of the node, and that of each part, has no more than the limit. `min`
    has the most brackets of the operations."""
    left = chain(first, expr.ref('p.a'))
    right = chain(second, expr.ref('x.s'))
    node = chain(above + max(first, second) + 1, expr.binary('add', left, right))
    cut = set(evaluation._parts(node))
    assert cut
    for top in (node, *cut):
        assert depth_of_the_code(top, cut, top) <= evaluation.SPLIT
    # The parts come each after the parts under it.
    ordered = evaluation._parts(node)
    for place, part in enumerate(ordered):
        assert not {inner for inner in expr.walk(part) if inner in cut and inner is not part} - set(
            ordered[:place]
        )
    env = {'p.a': 3.5, 'p.b': 2.25, 'x.s': -1.5}
    assert evaluation.value(node, env, UNITS) == min(3.5, 2.25) + min(-1.5, 2.25) == walked(node, env)


def towers():
    """For each place of each operation where a part can be: (a name, the node with `under` at
    that place). A tower is the same operation with itself at that place, level on level."""
    y, z = expr.ref('p.b'), expr.ref('x.s')
    found = {}
    for op in ('add', 'sub', 'mul', 'div', 'pow'):
        found[op, 0] = lambda under, op=op: expr.binary(op, under, y)
        found[op, 1] = lambda under, op=op: expr.binary(op, y, under)
    for op in ('neg', 'pos', 'not'):
        found[op, 0] = lambda under, op=op: expr.unary(op, under)
    for op in sorted(ORDER):
        found[op, 0] = lambda under, op=op: expr.compare([op], [under, y])
        found[op, 1] = lambda under, op=op: expr.compare([op, 'le'], [y, under, z])
    for op in ('and', 'or'):
        found[op, 1] = lambda under, op=op: expr.boolean(op, [y, under])
    found['if', 0] = lambda under: expr.if_else(under, y, z)
    found['if', 1] = lambda under: expr.if_else(y, under, z)
    found['if', 2] = lambda under: expr.if_else(z, y, under)
    for name in sorted(ONE):
        found[name, 0] = lambda under, name=name: expr.call(name, [under])
    for name in ('min', 'max', 'sum', 'any', 'all', 'clip', 'within'):
        for place in range(3):
            found[name, place] = lambda under, name=name, place=place: expr.call(
                name, [under if k == place else (y, z, y)[k] for k in range(3)]
            )
    found['q', 0] = lambda under: expr.call('q', [under, expr.const('h')])
    return found


def test_the_towers_of_this_file_have_each_operation():
    kinds = {
        ops.operation_of(part) for build in towers().values() for part in expr.walk(build(expr.ref('p.a')))
    }
    assert kinds - {None} == set(ops.OPERATIONS)


@pytest.mark.parametrize('place', sorted(towers(), key=str), ids=lambda place: f'{place[0]}-{place[1]}')
def test_a_tower_of_each_operation_is_code_that_python_reads(place):
    """The same operation level on level, with the part at one place: the code of one part is
    then the limit times the brackets of that operation. Python reads it, and the value, or the
    failure, is that of the walk. A new operation needs a tower here (the test above)."""
    build = towers()[place]
    split = evaluation.SPLIT
    for height in (split - 1, split, split + 1, 2 * split - 1, 2 * split, 2 * split + 1, 5 * split + 3):
        for start, env in (
            (expr.ref('p.a'), {'p.a': 0.5, 'p.b': 1.25, 'x.s': 2.0}),
            (expr.ref('p.a'), {'p.a': 1, 'p.b': 1, 'x.s': 1}),
            (expr.const(True), {'p.b': 0.75, 'x.s': 3}),
        ):
            node = start
            for _ in range(height):
                node = build(node)
            want = outcome(lambda: walked(node, env))
            assert outcome(lambda: evaluation.value(node, env, UNITS)) == want, height


@pytest.mark.parametrize('terms', [45, 200, 900, 6000])
def test_a_long_chain_of_operations_is_the_fold_of_its_terms_from_the_left(terms):
    """A sum that a flat structure writes member by member is a chain: `((a + b) - c) * d ...`. The
    function of the chain gives what the same operations give one after the other, from the left,
    on the same numbers: bit for bit. 45 terms are past what one piece of code can hold."""
    rng = random.Random(terms)
    names = [f'v.{k}' for k in range(terms)]
    env = {name: rng.choice((1 / 3, 0.1, 7 / 10, 2.5, 1e-3, 3.0)) for name in names}
    apply = {'add': lambda a, b: a + b, 'sub': lambda a, b: a - b, 'mul': lambda a, b: a * b}
    node, value = expr.ref(names[0]), env[names[0]]
    for name in names[1:]:
        op = rng.choice(('add', 'add', 'sub', 'mul'))
        value = apply[op](value, env[name])
        node = expr.binary(op, node, expr.ref(name))
        if abs(value) > 1e6:
            # Keep the fold away from an overflow: the test is of the order, not of the range.
            node, value = expr.binary('mul', node, expr.const(1e-6)), value * 1e-6
    found = evaluation.value(node, env, UNITS)
    assert type(found) is float and found.hex() == value.hex()


def test_a_part_that_a_choice_leaves_out_is_not_computed_however_deep_it_is():
    """The branch that the test of a choice does not take is a chain of 300 terms that ends in a
    division by zero. With the test true the value is that of the other branch; with it false the
    chain is computed and fails. The same holds for the second term of `and` and of `or`."""
    chain = expr.ref('x')
    for _ in range(300):
        chain = expr.binary('add', chain, expr.ref('x'))
    failing = expr.binary('div', chain, expr.ref('zero'))
    choice = expr.if_else(expr.ref('flag'), expr.const(2.5), failing)
    both = expr.boolean(
        'and', [expr.unary('not', expr.ref('flag')), expr.compare(['gt'], [failing, expr.const(0)])]
    )
    either = expr.boolean('or', [expr.ref('flag'), expr.compare(['gt'], [failing, expr.const(0)])])
    taken = {'flag': True, 'x': 1.0, 'zero': 0.0}
    assert evaluation.value(choice, taken, UNITS) == 2.5
    assert evaluation.value(both, taken, UNITS) is False and evaluation.value(either, taken, UNITS) is True
    for node in (choice, both, either):
        with pytest.raises(FAILURES):
            evaluation.value(node, {**taken, 'flag': False}, UNITS)
    assert evaluation.value(choice, {'flag': False, 'x': 1.0, 'zero': 2.0}, UNITS) == 301 / 2


# Parts that are not finite for x = 1e200 (a product leaves the range of a float, or it is the difference
# of two such products; the last is code of its own, for its depth), and the readers that could hide such a
# value: each gives a finite number, or a yes/no, for an infinity.
BIG = ('x * x', '-(x * x)', 'x * x - x * x', 'abs(x * x)', 'x * x + 1', 'x * x' + ' + x' * evaluation.SPLIT)
HIDERS = (
    '1 / ({})',
    'min({}, 5)',
    'max({}, 5)',
    'clip({}, 0, 5)',
    'clip(1, 0, {})',
    'exp(-abs({}))',
    'expm1(-abs({}))',
    'erf({})',
    '({}) ** 0',
    '(1 if {} > 5 else 0)',
    '(1 if 5 < {} else 0)',
    '(2 if not ({} > 5) else 3)',
    '({} > 0 and x > 0)',
    '({} > 0 or x > 0)',
    # A number that is read as a yes/no: a value that is not finite reads as yes.
    '(1 if {} else 0)',
    '(1 if ({} and x > 0) else 0)',
    '(1 if ({} or x < -5) else 0)',
    '(7 if ({} if x > 0 else 1) < 5 else 8)',
    "q(1, 'h') / q({}, 'h')",
    '{}',
)


def test_a_value_that_is_not_finite_fails_where_its_reader_could_hide_it():
    """`min(inf, 5)` is 5: the part fails before its reader has a value. Where the part is finite, and
    where a branch does not read it, the value is that of the walk."""
    for hider in HIDERS:
        for big in BIG:
            node = texts.read(hider.format(big))
            assert outcome(lambda: evaluation.value(node, {'x': 1e200}, UNITS)) == ('fails',), hider
            for env in ({'x': 1e200}, {'x': -1e200}, {'x': 2.0}):
                want = outcome(lambda: walked(node, env))
                assert outcome(lambda: evaluation.value(node, env, UNITS)) == want, (hider, big, env)


@pytest.mark.parametrize(
    ('source', 'level', 'opened', 'shut'),
    [
        ("x * (m.mode == 'open') == 5e-10", 0, True, True),
        ("x * (m.mode == 'open') == 5e-9", 0, False, False),
        ("x / (1 + 2 * (m.mode == 'open')) == 5e-10", 0, True, True),
        ("x / (1 + 2 * (m.mode == 'open')) == 5e-9", 0, False, False),
        ("(m.mode == 'open') / x >= 0.25", 2, True, False),
    ],
)
def test_a_coefficient_that_the_run_gives_counts_as_one_in_a_floor(source, level, opened, shut):
    """A test of the mode is a number that the run gives: a floor counts it as one in either mode
    (docs/language/numerics.md). At zero the first four expressions have the floor 1: 5e-10 lies inside
    its band, 5e-9 outside it. The value reads the mode at each evaluation."""
    node = texts.read(source)
    for mode, expected in (('open', opened), ('shut', shut)):
        assert evaluation.value(node, {'x': level, 'm.mode': mode}, UNITS) is expected


def test_the_height_of_a_chain_is_found_with_no_call_for_each_level():
    """A chain of 20,000 operations is far deeper than the calls of Python go."""
    node = expr.ref('x')
    for _ in range(20000):
        node = expr.binary('add', node, expr.const(1))
    assert expr.height(node) == 20001 and expr.height(expr.ref('x')) == 1
    assert expr.height(node.left) == 20000
    assert evaluation.value(node, {'x': 0.5}, UNITS) == 20000.5


@pytest.mark.parametrize('guard', ['x > 0', 'not within(x, 0, 0)'])
def test_a_folded_conditional_reads_the_scaled_formulas_comparison_band(guard):
    from napkin.core.comparisons import Binding
    from napkin.core.units import UnitSystem

    units = UnitSystem({})
    choice = texts.read(f'7 if {guard} else 2')
    bindings = {
        'x': Binding(1, 100, expr.const(5e-8)),
        'choice': Binding(1, choice, choice),
    }
    units.comparisons.named = bindings.__getitem__
    assert evaluation.value(choice, {'x': 5e-8}, units) == 2
    assert units.comparisons.literal_value(expr.ref('choice')) == 2


# The name of the failure of a membership whose interval is reversed, in every evaluator.
REVERSED = 'the interval of a membership test is reversed'


def test_a_membership_is_its_closed_interval_and_a_reversed_interval_fails_by_name():
    """Spec ("Units, comparisons and layout"): `x in [lo, hi]` holds when lo <= x <= hi, `[x, x]`
    contains exactly x, and reversed bounds are an error, also where only a run knows the ends (the
    audit's row 12). A membership is one operation, `within(x, lo, hi)`. For random values, some ends
    equal and some reversed: the function of a node and the walk of the node each give the closed
    interval, or the function fails with the error that names the reversed interval and the walk
    fails too."""
    rng = random.Random(20261119)
    names = ('m.x', 'm.lo', 'm.hi')
    node = expr.call('within', [expr.ref(name) for name in names])
    seen = {True: 0, False: 0, None: 0}
    for _ in range(600):
        values = [rng.choice((-1.5, -0.0, 0, 0.5, 2, 2.5, 3)) for _ in names]
        env = dict(zip(names, values))
        x, low, high = values
        want = None if low > high else low <= x <= high
        seen[want] += 1
        if want is None:
            with pytest.raises(ExpressionError, match=REVERSED):
                evaluation.value(node, env, UNITS)
        else:
            assert evaluation.value(node, env, UNITS) is want, values
        assert outcome(lambda: walked(node, env)) == (('fails',) if want is None else (bool, want))
    assert min(seen.values()) > 100, seen
    assert ops.REVERSED == REVERSED


def test_a_membership_reads_its_value_once_and_only_where_it_is_reached():
    """The tested expression is evaluated once, and a membership that a choice, `and` or `or` does
    not reach fails nothing, however its interval stands."""
    read = texts.read
    env = {'ok': True, 'no': False, 'x': 2.5, 'lo': 3, 'hi': 2}
    for source, want in (
        ('within(x, lo, hi) if no else 1', 1),
        ('no and within(x, lo, hi)', False),
        ('ok or within(x, lo, hi)', True),
        ('within(x, hi, lo)', True),
        ('within(x, x, x)', True),
        ('within(x + 0.5, x, x)', False),
    ):
        assert evaluation.value(read(source), env, UNITS) == want
    for source in ('within(x, lo, hi)', 'ok and within(x, lo, hi)', 'within(x, lo, hi) if ok else 1'):
        with pytest.raises(ExpressionError, match=REVERSED):
            evaluation.value(read(source), env, UNITS)
    # The tested value is read once: the code reads its name at one place.
    assert evaluation.function_text(read('within(m.x * 2, lo, hi)')).count("E['m.x']") == 1
