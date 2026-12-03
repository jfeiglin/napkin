"""The node of an expression that a test writes as a Python text (`read`).

The engine reads no text of an expression: a program holds its nodes, which the compiler of the model
makes. A test can write an expression as the text that `napkin.core.expr.text` writes for it, and
`read` gives the node of that text. A form that the language does not have is a `ValueError`.
"""

import ast
from functools import lru_cache

from napkin.core import expr

# The operations of the language on one value and on two, by the operator of Python's tree that
# writes each.
UNARY = {ast.USub: 'neg', ast.UAdd: 'pos', ast.Not: 'not'}
BINARY = {ast.Add: 'add', ast.Sub: 'sub', ast.Mult: 'mul', ast.Div: 'div', ast.Pow: 'pow'}


def symbol(tree):
    """The dotted name that a part of Python's tree writes (`a`, `a.b.c`), or None. A part of a name
    that starts with `_` is no name of a model."""
    if isinstance(tree, ast.Name):
        return tree.id
    if isinstance(tree, ast.Attribute):
        prefix = symbol(tree.value)
        if prefix and not tree.attr.startswith('_'):
            return f'{prefix}.{tree.attr}'
    return None


def of_tree(tree):
    """The node of one part of Python's tree of an expression."""
    name = symbol(tree)
    if name is not None:
        return expr.ref(name)
    if isinstance(tree, ast.Constant):
        return expr.written(tree.value)
    if isinstance(tree, ast.IfExp):
        return expr.if_else(of_tree(tree.test), of_tree(tree.body), of_tree(tree.orelse))
    if isinstance(tree, ast.BoolOp):
        return expr.boolean('and' if isinstance(tree.op, ast.And) else 'or', map(of_tree, tree.values))
    if isinstance(tree, ast.UnaryOp) and type(tree.op) in UNARY:
        return expr.unary(UNARY[type(tree.op)], of_tree(tree.operand))
    if isinstance(tree, ast.Compare) and all(type(op) in expr.COMPARE for op in tree.ops):
        ops = [expr.COMPARE[type(op)] for op in tree.ops]
        return expr.compare(ops, map(of_tree, (tree.left, *tree.comparators)))
    if isinstance(tree, ast.BinOp) and type(tree.op) in BINARY:
        return expr.binary(BINARY[type(tree.op)], of_tree(tree.left), of_tree(tree.right))
    if (
        isinstance(tree, ast.Call)
        and isinstance(tree.func, ast.Name)
        and tree.func.id in expr.FUNCTIONS
        and not tree.keywords
    ):
        return expr.call(tree.func.id, map(of_tree, tree.args))
    raise ValueError(f'the language has no such form: {ast.unparse(tree)}')


def read(source):
    """The node of an expression that is written as a text, or of the number or the yes/no that it is,
    which is read as its text (`-1` is the negation of `1`). A node comes back as it is."""
    if isinstance(source, expr.Node):
        return source
    if not isinstance(source, (str, bool, int, float)):
        raise TypeError(f'an expression is a text or a number, not {type(source).__name__}')
    return _read(str(source))


@lru_cache(maxsize=65536)
def _read(text):
    return of_tree(ast.parse(text, mode='eval').body)
