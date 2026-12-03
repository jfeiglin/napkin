"""The typed nodes of an expression (`napkin/core/expr.py`).

A node read from a text (by the reader of the tests, `tests/texts.py`) writes the text that
`ast.unparse` writes for Python's tree of it, and reads the names that the present walker reads. Two
texts give one node when, and only when, Python's trees of them are the same: that is the identity that
about twenty places of the code take from a text or from `ast.dump` today. A constant is tagged by its
type. A node cannot change, and it is the same object after a pickle.
"""

import ast
import gc
import pickle
import random
import threading

import pytest

from napkin import expressions
from napkin.core import expr
from tests import texts

NAMES = ('a', 'b', 'tank.level', 'tank.gate', 't', 'pool.cells_1.water__time')
TEXTS = ("'open'", "'it''s'".replace("''", "\\'"), '"say \\"no\\""', "'a\\\\b'", "'tab\\there'", "'né'")
NUMBERS = ('0', '1', '2', '0.5', '1.0', '1e-07', '2.5e+20', '1000000', 'True', 'False')
ONE = ('exp', 'expm1', 'ln', 'log1p', 'sqrt', 'erf', 'abs')


def written(choose, depth):
    """One random expression of the language, as text, with brackets and spaces as an author writes."""
    if depth == 0 or choose.random() < 0.15:
        return choose.choice((*NAMES, *NAMES, *NUMBERS, *TEXTS))
    kind = choose.choice(('unary', 'binary', 'binary', 'compare', 'bool', 'if', 'call', 'q', 'brackets'))

    def part():
        return written(choose, depth - 1)

    if kind == 'unary':
        return choose.choice(('-', '+', 'not ')) + part()
    if kind == 'binary':
        return f'{part()} {choose.choice(("+", "-", "*", "/", "**"))} {part()}'
    if kind == 'compare':
        ops = ('==', '!=', '<', '<=', '>', '>=')
        out = part()
        for _ in range(choose.choice((1, 1, 1, 2))):
            out += f' {choose.choice(ops)} {part()}'
        return out
    if kind == 'bool':
        joiner = choose.choice((' and ', ' or '))
        return joiner.join(part() for _ in range(choose.choice((2, 2, 3))))
    if kind == 'if':
        return f'{part()} if {part()} else {part()}'
    if kind == 'call':
        name = choose.choice((*ONE, 'min', 'max', 'clip'))
        count = 1 if name in ONE else 3 if name == 'clip' else choose.choice((1, 2, 3))
        return f'{name}({", ".join(part() for _ in range(count))})'
    if kind == 'q':
        return f'q({choose.choice(("2", "0.5", "-1", part()))}, {choose.choice(("'h'", "'people/day'"))})'
    return f'({part()})'


def corpus(count=600, seed=7):
    choose = random.Random(seed)
    found = []
    while len(found) < count:
        source = written(choose, choose.choice((1, 2, 3, 4)))
        try:
            ast.parse(source, mode='eval')
        except SyntaxError:
            continue  # two operators in a row that Python does not read
        found.append(source)
    return found


SOURCES = corpus()


def tree(source):
    return ast.parse(source, mode='eval').body


def test_the_corpus_has_each_kind_of_node_and_texts_that_are_not_canonical():
    kinds = {type(node) for source in SOURCES for node in expr.walk(texts.read(source))}
    assert kinds == {
        expr.Const,
        expr.Ref,
        expr.Unary,
        expr.Binary,
        expr.Compare,
        expr.BoolOp,
        expr.IfElse,
        expr.Call,
    }
    assert sum(ast.unparse(tree(source)) != source for source in SOURCES) > 50


def test_a_node_writes_the_text_that_python_writes_for_its_tree_and_reads_back_to_itself():
    for source in SOURCES:
        node = texts.read(source)
        assert expr.text(node) == ast.unparse(tree(source))
        assert texts.read(expr.text(node)) is node
        # Each part of the tree too.
        for part in ast.walk(tree(source)):
            if isinstance(part, ast.expr):
                inner = ast.unparse(part)
                assert expr.text(texts.read(inner)) == inner


def test_two_texts_give_one_node_when_and_only_when_their_trees_are_the_same():
    """Each part of each expression of the corpus, by the dump of Python's tree of it: one node for
    each tree, and one tree for each node."""
    parts = {}
    for source in SOURCES:
        for part in ast.walk(tree(source)):
            if isinstance(part, ast.expr):
                parts.setdefault(ast.dump(part), ast.unparse(part))
    nodes = {dump: texts.read(inner) for dump, inner in parts.items()}
    assert len({id(node) for node in nodes.values()}) == len(nodes) > 1000
    for dump, inner in parts.items():
        assert ast.dump(tree(inner)) == dump
    # Brackets and spaces are no part of the identity; the order and the grouping are.
    assert texts.read('(a)+( b )') is texts.read('a + b') is texts.read('a+b')
    assert texts.read('a + b') is not texts.read('b + a')
    assert texts.read('a - (b - c)') is not texts.read('a - b - c')
    assert texts.read('a < b < c') is not texts.read('a < b and b < c')


def test_a_constant_is_tagged_by_its_type():
    one, real, yes = texts.read('1'), texts.read('1.0'), texts.read('True')
    assert len({id(one), id(real), id(yes)}) == 3
    assert (one.value, real.value, yes.value) == (1, 1.0, True)
    assert [type(node.value) for node in (one, real, yes)] == [int, float, bool]
    assert expr.const(0.0) is not expr.const(-0.0) and expr.const(0.0) is expr.const(0.0)
    assert expr.const('1') is not expr.const(1)
    # The node of a number is the node of its text (`written`).
    assert expr.written(2.5) is texts.read('2.5') and expr.written(True) is yes
    assert expr.written(-1) is texts.read('-1') is expr.unary('neg', expr.const(1))


def tree_names(part):
    """The names that Python's tree of an expression reads, by a walk of that tree: a dotted name is
    one name, and the name of a function that is called is none."""
    if isinstance(part, ast.Name):
        return {part.id}
    if isinstance(part, ast.Attribute):
        inner = tree_names(part.value)
        if (
            isinstance(part.value, (ast.Name, ast.Attribute))
            and len(inner) == 1
            and not part.attr.startswith('_')
        ):
            return {f'{next(iter(inner))}.{part.attr}'}
        return inner
    children = part.args if isinstance(part, ast.Call) else ast.iter_child_nodes(part)
    return set().union(*map(tree_names, children))


def test_the_names_of_a_node_are_those_of_a_walk_of_pythons_tree():
    for source in SOURCES:
        assert (
            expr.names(texts.read(source))
            == tree_names(tree(source))
            == expressions.names_in(texts.read(source))
        )
    assert expr.names(texts.read('min(a, max(b, 2)) + exp(tank.level)')) == {'a', 'b', 'tank.level'}
    assert expr.names(texts.read('3 * 2')) == frozenset()


def test_a_node_cannot_change_and_is_the_same_object_after_a_pickle():
    for source in SOURCES[:100]:
        node = texts.read(source)
        assert pickle.loads(pickle.dumps(node)) is node
    node = texts.read('a + b * 2')
    for name in ('op', 'left', 'key', 'other'):
        with pytest.raises(AttributeError, match='cannot change'):
            setattr(node, name, None)
    assert isinstance(node.right.children, tuple) and node.children == (node.left, node.right)
    assert [type(part).__name__ for part in expr.walk(node)] == ['Binary', 'Ref', 'Binary', 'Ref', 'Const']


def test_the_height_of_a_node_is_one_more_than_that_of_its_highest_part():
    a, b = expr.ref('a'), expr.ref('b')
    assert expr.height(a) == expr.height(expr.const(2.5)) == 1
    low = expr.binary('add', a, b)
    high = expr.unary('neg', expr.call('min', [low, a]))
    assert [expr.height(node) for node in (low, high)] == [2, 4]
    assert expr.height(expr.if_else(a, high, low)) == 5
    assert expr.height(expr.if_else(high, a, low)) == 5
    assert expr.height(expr.if_else(a, low, high)) == 5
    assert expr.height(expr.compare(['lt', 'le'], [a, low, high])) == 5
    assert expr.height(expr.boolean('or', [low, high, a])) == 5
    assert expr.height(expr.call('clip', [a, b, high])) == 5


def test_a_node_that_nothing_holds_is_released_and_two_live_nodes_of_one_key_are_one_object():
    def alive():
        gc.collect()
        return len(expr._NODES)

    before = alive()
    held = [expr.binary('add', expr.ref(f'released.{k}'), expr.const(k + 0.0123)) for k in range(500)]
    assert alive() == before + 1500  # each sum, its reference and its constant
    # A node that is held is the node of its key, whichever way it is asked for.
    assert all(
        expr.binary('add', expr.ref(f'released.{k}'), expr.const(k + 0.0123)) is held[k] for k in range(500)
    )
    assert pickle.loads(pickle.dumps(held[7])) is held[7]
    # A part lives while the node that it is a part of lives.
    part = held[3].left
    del held
    assert alive() == before + 1 and part is expr.ref('released.3')
    del part
    assert alive() == before


def test_threads_that_ask_for_one_new_node_get_one_object():
    found, start = [], threading.Barrier(8)

    def ask(k):
        start.wait()
        nodes = [expr.binary('mul', expr.ref(f'thread.{n}'), expr.const(n)) for n in range(300)]
        found.append(nodes)

    threads = [threading.Thread(target=ask, args=(k,)) for k in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(found) == 8
    for nodes in found[1:]:
        assert all(a is b for a, b in zip(nodes, found[0]))
