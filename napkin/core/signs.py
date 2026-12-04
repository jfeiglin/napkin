"""The sign of an expression: 1 where its value is never below zero, -1 where it is never above, 0
where it is zero, and None where the analysis does not know.

`of(node, known)` is a fold of the expression (`fold`). The caller settles the nodes that it knows
(`known`): a fixed value, the bounds of a stored number, a number written in place. The sign of each
other node is by its operation, from the signs of its arguments, read from the left:

- `-x`, `+x`, `x + y`, `x - y` (the rule `sum` of `ops.LINEAR_RULES`): the sign of each argument
  times 1 or -1 as `monotone` says; an argument of sign 0 adds nothing, and the others agree;
- `x * y`: 0 where a factor is 0, else the product of the signs; `x / y`: 0 where the dividend is 0,
  else the product of the signs (a divisor of sign 0 gives 0);
- `max`: 1 where an argument is never below zero; `min`: -1 where an argument is never above;
- `sum(...)`, and `max` and `min` otherwise: the one sign of all the arguments;
- `abs`: 1; `q`: the sign of its number (the scale of a unit is above zero).

Any other operation has no sign here. The interval of an expression (`intervals`) shows more, from the
ranges of what it reads, at a greater cost.
"""

from __future__ import annotations

from . import ops
from .fold import fold

_WEIGHTS = {'+': 1, '-': -1}


def of_number(value):
    """The sign of a number."""
    return 1 if value > 0 else -1 if value < 0 else 0


def _shared(signs):
    """The one sign of all of `signs`, or None."""
    found = set(signs)
    return found.pop() if len(found) == 1 and None not in found else None


def _summed(_, node):
    claims = ops.OPERATIONS[ops.operation_of(node)].monotone
    signs = []
    for arg, claim in zip(node.children, claims, strict=True):
        sign = yield arg
        signs.append(None if sign is None else sign * _WEIGHTS[claim])
    terms = [sign for sign in signs if sign != 0]
    if not terms:
        return 0
    return terms[0] if all(sign == terms[0] for sign in terms) else None


def _product(_, node):
    left = yield node.left
    right = yield node.right
    if left == 0 or right == 0:
        return 0
    return None if left is None or right is None else left * right


def _quotient(_, node):
    left = yield node.left
    right = yield node.right
    if left == 0:
        return 0
    return None if left is None or right is None else left * right


def _arguments(node):
    """The signs of the arguments of a call, from the left."""
    signs = []
    for arg in node.args:
        signs.append((yield arg))
    return signs


def _extreme(sure):
    """`max` (`sure` 1) or `min` (-1): `sure` where an argument is 0 or `sure`."""

    def handler(_, node):
        signs = yield from _arguments(node)
        return sure if any(sign in (0, sure) for sign in signs) else _shared(signs)

    return handler


def _listed(_, node):
    return _shared((yield from _arguments(node)))


def _magnitude(_, node):
    yield from _arguments(node)
    return 1


def _quantity(_, node):
    return (yield node.args[0]) if node.args else None


def _unknown(_, node):
    return None


TABLE = ops.handlers(
    'the sign of an expression',
    {
        **dict.fromkeys(('neg', 'pos', 'add', 'sub'), _summed),
        'mul': _product,
        'div': _quotient,
        'max': _extreme(1),
        'min': _extreme(-1),
        'sum': _listed,
        'abs': _magnitude,
        'q': _quantity,
        **dict.fromkeys(
            ('not', 'and', 'or', 'eq', 'ne', 'lt', 'le', 'gt', 'ge', 'if', 'pow', 'any', 'all', 'clip'),
            _unknown,
        ),
        **dict.fromkeys(('within', 'sqrt', 'exp', 'expm1', 'ln', 'log1p', 'erf'), _unknown),
    },
)


def of(node, known):
    """The sign of `node` (see the module). `known(node)` gives the sign of a node that the caller
    settles, or `fold.PARTS`."""
    return fold(node, TABLE, known)
