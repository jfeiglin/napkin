"""The sign of an expression: 1 where its value is never below zero, -1 where it is never above, 0
where it is zero, and None where the analysis does not know.

`of(node, known, test)` is a fold of the expression (`fold`). The caller settles the nodes that it
knows (`known`): a fixed value, the bounds of a stored number, a number written in place, the
expression of a formula folded in its place. It can also tell the yes/no of a test that it knows to be
fixed (`test`). The sign of each other node is by its operation, from the signs of its arguments, read
from the left. An operation has the sign of its linear rule (`ops.Operation.linear`, `RULES`), but for
the functions that this module names:

- the rule `sum` (`-x`, `+x`, `x + y`, `x - y`): the sign of each argument times 1 or -1 as `monotone`
  says; an argument of sign 0 adds nothing, and the others agree; `sum(...)` is the sum of its
  arguments, each times 1;
- the rule `product` (`x * y`): 0 where a factor is 0, else the product of the signs; the rule
  `quotient` (`x / y`): 0 where the dividend is 0, else the product of the signs (a divisor of sign 0
  gives 0); the rule `choice` (`a if c else b`): the sign of the branch that a fixed test takes, else
  the sign of both branches, where a branch of sign 0 agrees with the other (the value is the one
  branch or the other);
- `max`: 1 where an argument is never below zero, and 0 where moreover every argument is never above
  zero; `min`: -1 where an argument is never above zero, and 0 where moreover every argument is never
  below zero (the value is one of the arguments, and is not below the least nor above the greatest);
- `max` and `min` otherwise: the one sign of all the arguments;
- `abs`: 1; `q`: the sign of its number (the scale of a unit is above zero).

Any other operation has no sign here. A sign is of the values that an expression has: where a part has
no value (a divisor of zero, a root of a number below zero), the run fails, and no sign is claimed of
it. Whether each part has a value is the caller's to show, where it needs it. The interval of an
expression (`intervals`) shows more, from the ranges of what it reads, at a greater cost.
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


def _added(signs):
    """The sign of a sum of terms of these signs: a term of sign 0 adds nothing, and the others agree."""
    terms = [sign for sign in signs if sign != 0]
    if not terms:
        return 0
    return terms[0] if all(sign == terms[0] for sign in terms) else None


def _summed(_, node):
    claims = ops.OPERATIONS[ops.operation_of(node)].monotone
    signs = []
    for arg, claim in zip(node.children, claims, strict=True):
        sign = yield arg
        signs.append(None if sign is None else sign * _WEIGHTS[claim])
    return _added(signs)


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
    """`max` (`sure` 1) or `min` (-1): `sure` where an argument is 0 or `sure`, and 0 where moreover
    every argument is 0 or `-sure`."""

    def handler(_, node):
        signs = yield from _arguments(node)
        if any(sign in (0, sure) for sign in signs):
            return 0 if all(sign in (0, -sure) for sign in signs) else sure
        return _shared(signs)

    return handler


def _total(_, node):
    return _added((yield from _arguments(node)))


def _magnitude(_, node):
    yield from _arguments(node)
    return 1


def _quantity(_, node):
    return (yield node.args[0]) if node.args else None


def _choice(test, node):
    """The sign of the branch that a fixed test takes (`test`), else the sign of both branches: the
    value is the one or the other, so a branch of sign 0 agrees with the other, as a term of a sum
    does (`_added`)."""
    taken = None if test is None else test(node.test)
    if isinstance(taken, bool):
        return (yield node.body if taken else node.orelse)
    body = yield node.body
    return _added((body, (yield node.orelse)))


def _unknown(_, node):
    return None


# The sign of each rule of `ops.LINEAR_RULES`.
RULES = {'sum': _summed, 'product': _product, 'quotient': _quotient, 'choice': _choice}
if RULES.keys() != ops.LINEAR_RULES.keys():
    raise LookupError(f'the signs of the linear rules: {sorted(RULES.keys() ^ ops.LINEAR_RULES.keys())}')
# The handler of each operation is the sign of its linear rule, but for the functions below; an
# operation with no rule has no sign here.
TABLE = ops.handlers(
    'the sign of an expression',
    {
        **{name: RULES.get(operation.linear, _unknown) for name, operation in ops.OPERATIONS.items()},
        'sum': _total,
        'max': _extreme(1),
        'min': _extreme(-1),
        'abs': _magnitude,
        'q': _quantity,
    },
)


def of(node, known, test=None, memo=None):
    """The sign of `node` (see the module). `known(node)` gives the sign of a node that the caller
    settles, or `fold.PARTS`; `test(node)` the yes/no that a fixed test is, or None. A caller that asks
    again with the same `known` can keep the sign of each node that it folded (`memo`, as `fold`)."""
    return fold(node, TABLE, known, test, memo)
