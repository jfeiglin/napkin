"""Typed expressions: immutable nodes, each made once.

An expression is a tree of nodes: a constant (`Const`), a reference to a named value (`Ref`), an
operation on one value (`Unary`: `neg`, `pos`, `not`) or on two (`Binary`: `add`, `sub`, `mul`, `div`,
`pow`), a chain of comparisons (`Compare`: `eq`, `ne`, `lt`, `le`, `gt`, `ge`), `and` / `or` of values
(`BoolOp`), a choice (`IfElse`) and a call of a function of the language (`Call`).

Three things are kept apart.

- **The identity of a computation.** Two nodes with the same kind, the same operation and the same
  parts are one object, so `a is b` says that two expressions compute the same thing, and a node is a
  key of a dictionary by itself. A constant is tagged by its type: `1`, `1.0` and `True` are three
  constants, and so are `0.0` and `-0.0`. A node holds no place in a file and no unit.
- **What holds of a computation in a context** (its unit, whether it moves in a segment) is no field
  of a node: an analysis keeps it, by the node and the context.
- **The places where a computation is written** are records of their own (the part, the role of the
  expression in it), each with its place in the file. One node can be written in many places.

A node lives while something holds it: a part of a model, a larger node, or a memory of a consumer
(each has a limit). So a long study, which reads new numbers for each sample, does
not fill the memory with nodes that nothing reads again. Two nodes that are both alive and have the
same key are still one object.

A membership `x in [lo, hi]` is the call `within(x, lo, hi)`, one operation that reads x once and
fails where its interval is reversed; `membership` gives the chain of comparisons that it tests, for
a consumer that reads the comparisons of a condition.

`text` writes a node as `ast.unparse` writes Python's tree of the same expression: the identity of a
computation that a text gives. `notation` writes it as the model writes it, for a message: `2 L`, not
the program's call `q(2, 'L')`. `names` gives the names that a node reads. The engine reads no text of
an expression: a program holds its nodes.

The contract of each operation (its arity, its rule for units, where it is defined) is not here: it is
in `ops`, and what a consumer does with an operation is with that consumer.
"""

from __future__ import annotations

import ast
import math
import weakref
from collections import deque
from threading import RLock

# The deepest tree of one expression: the operations one inside the other.
# The readers of an expression go down its tree with calls, at most four for each level, and Python
# has 1,000 calls one inside the other.
DEEPEST = 150

# The comparisons of the language, by the operator of Python's tree that writes each.
COMPARE = {ast.Eq: 'eq', ast.NotEq: 'ne', ast.Lt: 'lt', ast.LtE: 'le', ast.Gt: 'gt', ast.GtE: 'ge'}
# The functions that an expression of a structure can call.
FUNCTIONS = frozenset(
    {
        *('min', 'max', 'exp', 'expm1', 'ln', 'log1p', 'sqrt', 'erf', 'abs', 'q', 'clip'),
        *('sum', 'any', 'all', 'within'),
    }
)
# How each operation is written.
SYMBOLS = {
    'neg': '-',
    'pos': '+',
    'not': 'not',
    'add': '+',
    'sub': '-',
    'mul': '*',
    'div': '/',
    'pow': '**',
    'eq': '==',
    'ne': '!=',
    'lt': '<',
    'le': '<=',
    'gt': '>',
    'ge': '>=',
}

# Each node that is alive, by its key. A node is made under the lock, so two threads that ask for one
# key get one object.
_NODES = weakref.WeakValueDictionary()
_LOCK = RLock()


class Node:
    """A node of an expression. `_key` is its kind, its operation and its parts; a node is made by its
    function below (`const`, `ref`, …), never by its class, and it cannot change."""

    __slots__ = ('__weakref__', '_height', '_key', '_names', '_text')
    FIELDS = ()

    def __setattr__(self, name, value):
        raise AttributeError(f'a node of an expression cannot change: {name}')

    def __reduce__(self):
        return _made, (type(self), *(getattr(self, name) for name in self.FIELDS))

    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return self  # a node cannot change, so a copy of it is the node

    def __repr__(self):
        return f'<{type(self).__name__} {text(self)}>'

    def __str__(self):
        # The text of the expression (`text`).
        return text(self)

    @property
    def children(self):
        """The nodes that this node is made of, in their order."""
        return ()


class Const(Node):
    """A constant: a number, a yes/no or a text."""

    __slots__ = ('value',)
    FIELDS = ('value',)


class Ref(Node):
    """A reference to a named value."""

    __slots__ = ('name',)
    FIELDS = ('name',)


class Unary(Node):
    __slots__ = ('op', 'operand')
    FIELDS = ('op', 'operand')

    @property
    def children(self):
        return (self.operand,)


class Binary(Node):
    __slots__ = ('left', 'op', 'right')
    FIELDS = ('op', 'left', 'right')

    @property
    def children(self):
        return (self.left, self.right)


class Compare(Node):
    """A chain of comparisons: `operands[0] ops[0] operands[1] ops[1] operands[2]` …"""

    __slots__ = ('operands', 'ops')
    FIELDS = ('ops', 'operands')

    @property
    def children(self):
        return self.operands


class BoolOp(Node):
    __slots__ = ('op', 'values')
    FIELDS = ('op', 'values')

    @property
    def children(self):
        return self.values


class IfElse(Node):
    __slots__ = ('body', 'orelse', 'test')
    FIELDS = ('test', 'body', 'orelse')

    @property
    def children(self):
        return (self.test, self.body, self.orelse)


class Call(Node):
    """A call of a function of the language. The number of arguments is not checked here: a call
    with a wrong number fails when its value is asked."""

    __slots__ = ('args', 'function')
    FIELDS = ('function', 'args')

    @property
    def children(self):
        return self.args


def _made(kind, *fields):
    """The one node of a kind with these fields."""
    if kind is Const:
        (value,) = fields
        shown = value.hex() if type(value) is float else value
        key = (Const, type(value).__name__, shown)
    else:
        key = (kind, *fields)
    with _LOCK:
        found = _NODES.get(key)
        if found is None:
            found = kind.__new__(kind)
            for name, value in zip(kind.FIELDS, fields):
                object.__setattr__(found, name, value)
            object.__setattr__(found, '_key', key)
            _NODES[key] = found
    return found


def made(kind, *fields):
    """The one node of a kind that another module defines (a subclass of `Node` with its `FIELDS`),
    with these fields. Such a kind writes itself with its method `text()`."""
    return _made(kind, *fields)


def const(value):
    """The constant of one value, tagged by the type of the value."""
    return _made(Const, value)


def written(value):
    """The node of a constant as a text writes it: a number below zero is the negation of the number
    above it (`-1` is `-(1)`), so the node is the one that its own text reads back to."""
    if type(value) in (int, float) and (value < 0 or (value == 0 and math.copysign(1, value) < 0)):
        return unary('neg', const(-value))
    return const(value)


def ref(name):
    return _made(Ref, name)


def unary(op, operand):
    return _made(Unary, op, operand)


def binary(op, left, right):
    return _made(Binary, op, left, right)


def compare(ops, operands):
    return _made(Compare, tuple(ops), tuple(operands))


def boolean(op, values):
    return _made(BoolOp, op, tuple(values))


def if_else(test, body, orelse):
    return _made(IfElse, test, body, orelse)


def call(function, args):
    return _made(Call, function, tuple(args))


def membership(node):
    """For a membership `within(x, lo, hi)` (`x in [lo, hi]`): (the chain `lo <= x <= hi` that it
    tests once its interval is ordered, lo, hi); None for any other node. A consumer that reads the
    comparisons of a condition (where it changes between moments, a near-tie) reads a membership as
    that chain, once the membership itself is evaluated, which fails by name where its interval is
    reversed (`ops.REVERSED`)."""
    if not (isinstance(node, Call) and node.function == 'within' and len(node.args) == 3):
        return None
    value, low, high = node.args
    return compare(['le', 'le'], [low, value, high]), low, high


# ---- what a node reads ----------------------------------------------------------------------------------


def names(node):
    """The names that an expression reads: each reference in it. The name of a function is no name
    that it reads. They are found with a list and not with calls, as the height is, so a chain of
    thousands of operations has its names too. Each node keeps them."""
    try:
        return node._names
    except AttributeError:
        pass
    pending = [node]
    while pending:
        part = pending[-1]
        if hasattr(part, '_names'):  # a part that two others share, found once already
            pending.pop()
            continue
        if isinstance(part, Ref):
            found = frozenset((part.name,))
        else:
            waiting = [child for child in part.children if not hasattr(child, '_names')]
            if waiting:
                pending += waiting
                continue
            found = frozenset().union(*(child._names for child in part.children))
        pending.pop()
        object.__setattr__(part, '_names', found)
    return node._names


def height(node):
    """The height of the tree of a node: 1 for a node with no part. It is found with a list and not
    with calls, so a chain of thousands of operations has a height too. Each node keeps its
    height."""
    try:
        return node._height
    except AttributeError:
        pass
    pending = [node]
    while pending:
        part = pending[-1]
        waiting = [child for child in part.children if not hasattr(child, '_height')]
        if waiting:
            pending += waiting
            continue
        pending.pop()
        object.__setattr__(part, '_height', 1 + max((child._height for child in part.children), default=0))
    return node._height


def walk(node):
    """Each node of an expression, the node itself first, then the nodes of each part in order."""
    yield node
    for child in node.children:
        yield from walk(child)


def breadth_first(node):
    """Each node of an expression, level by level: the node, then its parts, then their parts. This
    is the order in which `ast.walk` gives the parts of Python's tree of the expression."""
    pending = deque([node])
    while pending:
        found = pending.popleft()
        yield found
        pending.extend(found.children)


# ---- as text --------------------------------------------------------------------------------------------

# The levels of binding of Python's grammar, as `ast.unparse` uses them.
TEST, OR, AND, NOT, CMP, EXPR, BOR, BXOR, BAND, SHIFT, ARITH, TERM, FACTOR, POWER, AWAIT, ATOM = range(1, 17)
LEVELS = {'add': ARITH, 'sub': ARITH, 'mul': TERM, 'div': TERM, 'pow': POWER, 'neg': FACTOR, 'pos': FACTOR}
LEVELS['not'] = NOT


def _float_text(value):
    # `ast.unparse` writes an infinity as a number that overflows.
    written = repr(value)
    return written.replace('inf', '1e309') if math.isinf(value) else written


def _string_text(value):
    """A text constant as `ast.unparse` writes it: single quotes, unless the text holds one."""
    if value.isprintable():
        escaped = value.replace('\\', '\\\\')
    else:
        escaped = value.encode('unicode_escape').decode('ascii')
    for quote in ("'", '"'):
        if quote not in escaped:
            return f'{quote}{escaped}{quote}'
    return repr(value)


def _written(node, level):
    if isinstance(node, Ref):
        return node.name
    if isinstance(node, Const):
        value = node.value
        if type(value) is float:
            return _float_text(value)
        return _string_text(value) if type(value) is str else repr(value)
    if isinstance(node, Unary):
        own = LEVELS[node.op]
        gap = ' ' if node.op == 'not' else ''
        written = SYMBOLS[node.op] + gap + _written(node.operand, own)
        return f'({written})' if level > own else written
    if isinstance(node, Binary):
        own = LEVELS[node.op]
        if node.op == 'pow':  # a power binds to the right
            written = f'{_written(node.left, own + 1)} ** {_written(node.right, own)}'
        else:
            written = f'{_written(node.left, own)} {SYMBOLS[node.op]} {_written(node.right, own + 1)}'
        return f'({written})' if level > own else written
    if isinstance(node, Compare):
        written = _written(node.operands[0], CMP + 1)
        for op, operand in zip(node.ops, node.operands[1:]):
            written += f' {SYMBOLS[op]} {_written(operand, CMP + 1)}'
        return f'({written})' if level > CMP else written
    if isinstance(node, BoolOp):
        own = OR if node.op == 'or' else AND
        # `ast.unparse` raises the level for each next value of one operator.
        parts, at = [], own
        for value in node.values:
            at += 1
            parts.append(_written(value, at))
        written = f' {node.op} '.join(parts)
        return f'({written})' if level > own else written
    if isinstance(node, IfElse):
        written = f'{_written(node.body, TEST + 1)} if {_written(node.test, TEST + 1)} else '
        written += _written(node.orelse, TEST)
        return f'({written})' if level > TEST else written
    if isinstance(node, Call):
        return f'{node.function}({", ".join(_written(arg, TEST) for arg in node.args)})'
    return node.text()  # a kind that another module defines


def text(node):
    """An expression as text: the text that `ast.unparse` writes for Python's tree of the expression,
    which reads back to the same node."""
    try:
        return node._text
    except AttributeError:
        pass
    written = _written(node, TEST)
    object.__setattr__(node, '_text', written)
    return written


def _quantity(node):
    """Whether a node is a quantity, `q(number, unit)`."""
    return (
        isinstance(node, Call)
        and node.function == 'q'
        and len(node.args) == 2
        and all(isinstance(arg, Const) for arg in node.args)
        and isinstance(node.args[1].value, str)
        and not isinstance(node.args[0].value, bool | str)
    )


def _factor(node, level):
    """A part of a product, a quotient, a power or a sign: a quantity in brackets, since a unit runs on
    through `*` and `/` while the next factor is a bare name (`2 h * crews` is the unit `h*crews`)."""
    written = _notation(node, level)
    return f'({written})' if _quantity(node) else written


def _notation(node, level):
    if isinstance(node, Ref):
        return node.name
    if isinstance(node, Const):
        value = node.value
        if isinstance(value, bool):
            return 'true' if value else 'false'
        if isinstance(value, str):
            # A member of an enum is written by its name (it starts with a capital); a text in quotes.
            if value.isidentifier() and value[0].isupper():
                return value
            return '"' + value.replace('\\', '\\\\').replace('"', '\\"') + '"'
        written = _float_text(value) if type(value) is float else repr(value)
        # A negative number is a sign and its number: it binds as a sign does.
        return f'({written})' if written.startswith('-') and level > FACTOR else written
    if _quantity(node):
        number = node.args[0].value
        return f'{_float_text(number) if type(number) is float else repr(number)} {node.args[1].value}'
    if isinstance(node, Unary):
        own = LEVELS[node.op]
        gap = ' ' if node.op == 'not' else ''
        written = SYMBOLS[node.op] + gap + _factor(node.operand, own)
        return f'({written})' if level > own else written
    if isinstance(node, Binary):
        own = LEVELS[node.op]
        # A power binds to the right; any other operation to the left.
        left, right = (own + 1, own) if node.op == 'pow' else (own, own + 1)
        part = _factor if node.op in ('mul', 'div', 'pow') else _notation
        written = f'{part(node.left, left)} {SYMBOLS[node.op]} {part(node.right, right)}'
        return f'({written})' if level > own else written
    if isinstance(node, Compare):
        written = _notation(node.operands[0], CMP + 1)
        for op, operand in zip(node.ops, node.operands[1:]):
            written += f' {SYMBOLS[op]} {_notation(operand, CMP + 1)}'
        return f'({written})' if level > CMP else written
    if isinstance(node, BoolOp):
        own = OR if node.op == 'or' else AND
        written = f' {node.op} '.join(_notation(value, own + 1) for value in node.values)
        return f'({written})' if level > own else written
    if isinstance(node, IfElse):
        written = f'{_notation(node.body, TEST + 1)} if {_notation(node.test, TEST + 1)} else '
        written += _notation(node.orelse, TEST)
        return f'({written})' if level > TEST else written
    if isinstance(node, Call) and node.function == 'within' and len(node.args) == 3:
        value, low, high = node.args
        written = f'{_notation(value, CMP + 1)} in [{_notation(low, TEST)}, {_notation(high, TEST)}]'
        return f'({written})' if level > CMP else written
    if isinstance(node, Call):
        return f'{node.function}({", ".join(_notation(arg, TEST) for arg in node.args)})'
    return _written(node, level)  # a kind that another module defines


def notation(node):
    """An expression as the model writes it, for a message that quotes it (spec: a quantity is a
    number and its unit, `2 L`; "waits at `until this.cleared`"): `text`'s form of each operation,
    with a quantity `q(2, 'L')` as `2 L` (in brackets as a factor, a power or the operand of a sign),
    a yes/no as `true` or `false`, `within(x, lo, hi)` as `x in [lo, hi]`, a member of an enum by its
    name and any other text in double quotes. The model's parser reads it back as the same expression
    (`napkin/model/language/parse.py`). It is no identity of a node (`text` is), and a message is
    rare, so it is not kept."""
    return _notation(node, TEST)
