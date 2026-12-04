"""The linear form of an expression: the terms that its value counts, each with the least and the
greatest coefficient that it can have.

A form is a dict {term: (least, greatest coefficient)}. A term is what the caller names (a stored
number, the time); a coefficient is an interval, because a reader can count a term or not
(`widened`). `added`, `scaled`, `widened` and `hull` are the arithmetic of forms.

`form(node, known, constant, test)` is a fold of the expression (`fold`). The caller settles the
nodes that it knows (`known`): what a reference counts, and that a part fixed for the run counts
nothing. The form of each other node is by the rule that the contract of its operation names
(`ops.Operation.linear`, `ops.LINEAR_RULES`):

- `sum` (`-x`, `+x`, `x + y`, `x - y`, `sum(...)`): the forms of the arguments, each times 1 or -1
  as `monotone` says, added;
- `product` (`x * y`): the form of one side times the other side, where that is a fixed number
  (`constant`); the left side is tried as the number first;
- `quotient` (`x / y`): the form of the dividend over the divisor, a fixed number that is not zero;
- `choice` (`a if c else b`): the form of the branch that a fixed test takes (`test`).

Any other operation, and a rule whose condition fails, is `Nonlinear`. A failure of a part is found
in this order, which the proofs report: the right side of a sum or a difference before its left side,
and the arguments of `sum` from the left.
"""

from __future__ import annotations

from typing import NamedTuple

from . import expr, ops
from .fold import fold

NONE = (0.0, 0.0)  # the coefficient of a term that a form does not count


class Nonlinear(Exception):
    """A part of an expression that a linear form does not write."""


class _Hooks(NamedTuple):
    constant: object
    test: object


def added(left, right):
    """The sum of two forms. A term whose coefficient is 0 leaves the form."""
    found = dict(left)
    for term, (lo, hi) in right.items():
        low, high = found.get(term, NONE)
        found[term] = (low + lo, high + hi)
    return {term: bounds for term, bounds in found.items() if bounds != NONE}


def scaled(form, factor):
    """A form times a number."""
    factor = float(factor)
    return {
        term: (min(lo * factor, hi * factor), max(lo * factor, hi * factor))
        for term, (lo, hi) in form.items()
        if factor != 0
    }


def widened(form):
    """A form of a member that may not be counted: each coefficient its own or zero."""
    return {term: (min(lo, 0.0), max(hi, 0.0)) for term, (lo, hi) in form.items()}


def hull(form, terms, zero=False):
    """The least and the greatest coefficient that a form gives any of `terms` (0 for a term that it
    does not count). With `zero`, and with no term, 0 is one of them."""
    found = [form.get(term, NONE) for term in terms]
    if zero or not found:
        found.append(NONE)
    return min(lo for lo, _ in found), max(hi for _, hi in found)


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _signed(form, claim):
    """A form times 1 where the operation rises with the argument (`+`), and -1 where it falls."""
    return form if claim == '+' else scaled(form, -1)


def _sum(hooks, node):
    claims = ops.OPERATIONS[ops.operation_of(node)].monotone
    if isinstance(node, expr.Binary):
        right = yield node.right
        left = yield node.left
        return added(_signed(left, claims[0]), _signed(right, claims[1]))
    if isinstance(node, expr.Unary):
        return _signed((yield node.operand), claims[0])
    found = {}
    for arg in node.args:
        found = added(found, _signed((yield arg), claims[0]))
    return found


def _product(hooks, node):
    for factor, operand in ((node.left, node.right), (node.right, node.left)):
        value = hooks.constant(factor)
        if _number(value):
            return scaled((yield operand), value)
    raise Nonlinear(expr.notation(node))


def _quotient(hooks, node):
    value = hooks.constant(node.right)
    if _number(value) and value != 0:
        return scaled((yield node.left), 1 / value)
    raise Nonlinear(expr.notation(node))


def _choice(hooks, node):
    value = hooks.test(node.test)
    if isinstance(value, bool):
        return (yield node.body if value else node.orelse)
    raise Nonlinear(expr.notation(node))


def _none(hooks, node):
    raise Nonlinear(expr.notation(node))


# The handler of each rule of `ops.LINEAR_RULES`.
RULES = {'sum': _sum, 'product': _product, 'quotient': _quotient, 'choice': _choice}
if RULES.keys() != ops.LINEAR_RULES.keys():
    raise LookupError(f'the rules of a linear form: {sorted(RULES.keys() ^ ops.LINEAR_RULES.keys())}')
# The handler of each operation is the rule that its contract names.
TABLE = ops.handlers(
    'the linear form of an expression',
    {
        name: _none if operation.linear is None else RULES[operation.linear]
        for name, operation in ops.OPERATIONS.items()
    },
)


def form(node, known, constant, test):
    """The linear form of `node` (see the module), or `Nonlinear`. `known(node)` gives the form of a
    node that the caller settles, or `fold.PARTS`; `constant(node)` the number that a node is fixed
    to, or None; `test(node)` the yes/no that a fixed test is, or None."""
    return fold(node, TABLE, known, _Hooks(constant, test))
