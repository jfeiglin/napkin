"""A distribution as a file or an edit writes it, read with its units (docs/language/values-and-types.md, "Distributions and draws").

A distribution is one call of a family: `pert(24 h, 72 h, 336 h)`. Its arguments are positional, in
the order of the family's parameters, or keywords: `normal(mean=10 h, sd=2 h, min=4 h, max=16 h)`.
A categorical gives each named value its probability: `categorical(low=0.7, high=0.3)`. A number
argument has its unit, a unit of the dimension of the value, and the reader converts it to the unit
of the value; `gsd`, the shapes `a` and `b` of a beta and the probabilities are plain numbers. An
argument can also read inputs and fixed values, `median=1.5 * self.detection_time`: the reader keeps
its source, and the analysis reads it in the entity of the value.

A read distribution is a record, `{'family', 'args', 'text'}`: each argument is a number in the unit
of its parameter, or `{'reads': source}`; `text` is the distribution as it was written. The source
of an argument that reads other values is the argument as the author wrote it: the resolver reads
it as it reads an expression of the file.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from ..core import expr as nodes
from ..core.evaluation import checked_value
from ..core.units import same, unit_of
from ..distributions import FAMILIES, problems, support
from ..expressions import NUMBER, ExpressionError, names_in
from .types import UnitProblem, number_in

# What the values of each kind of type are, for the messages.
KINDS = {'unit': 'numbers', 'bool': 'true or false', 'names': 'named values'}


class DistributionProblem(ValueError):
    """A distribution that its field cannot take, with the reason, and the name of the value when it
    is known."""

    def __init__(self, message, name=None):
        super().__init__(message)
        self.name = name


def reads(record):
    """{parameter: source} of the arguments of a distribution that read other values."""
    return {name: arg['reads'] for name, arg in record['args'].items() if isinstance(arg, Mapping)}


def plain(parameter, family):
    """A parameter that is a plain number, not in the unit of the value."""
    return family in ('categorical', 'bernoulli', 'beta') or parameter in FAMILIES[family].dimensionless


def _signed(node):
    """(the sign, the node that it stands before) of a node with one sign, or (1, the node)."""
    if isinstance(node, nodes.Unary) and node.op in ('neg', 'pos'):
        return (-1 if node.op == 'neg' else 1), node.operand
    return 1, node


def _literal(node):
    """The number of a bare literal (`3`, `-0.5`), or None."""
    sign, node = _signed(node)
    if isinstance(node, nodes.Const) and type(node.value) in (int, float):
        return sign * node.value
    return None


def _quantity(node):
    """(number, unit) of a written quantity, `24 h` (read as `q(24, 'h')`) or `-24 h`, or None."""
    sign, node = _signed(node)
    if (
        isinstance(node, nodes.Call)
        and node.function == 'q'
        and len(node.args) == 2
        and _literal(node.args[0]) is not None
        and isinstance(node.args[1], nodes.Const)
        and isinstance(node.args[1].value, str)
    ):
        return sign * _literal(node.args[0]), node.args[1].value
    return None


def _number(node, parameter, family, unit, units):
    """The number of one argument that reads no name, in the unit of its parameter."""
    found = _quantity(node)
    if found is not None and not plain(parameter, family):
        number, given = found
        try:
            # A number in the unit of the value keeps its value bit for bit.
            return number_in(f'{number!r} {given}', unit, units)
        except UnitProblem as exc:
            raise DistributionProblem(f'{parameter}: {exc}') from None
    literal = _literal(node)
    if literal is not None:
        # A bare number is 0, a plain number, or a number of a dimensionless unit, as elsewhere.
        if plain(parameter, family) or literal == 0 or not units.parse_unit(unit).dimensions:
            return literal
        raise DistributionProblem(f'{parameter}: write the unit of the number: {literal!r} {unit}')
    expected = NUMBER if plain(parameter, family) else units.parse_unit(unit).canonical()
    if any(isinstance(part, nodes.Call) and part.function in nodes.LISTED for part in nodes.walk(node)):
        # A function over the members of a list is the lowering's, for a list of the model: an author
        # does not call it with values, here as in a formula.
        raise DistributionProblem(f'{parameter}: Unsupported function or keyword arguments')
    try:
        value = _constant(node, units, expected)
    except ExpressionError as exc:
        raise DistributionProblem(f'{parameter}: {exc}') from None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise DistributionProblem(f'{parameter} is a number')
    return value if plain(parameter, family) else value / units.parse_unit(unit).scale


def _constant(node, units, expected):
    """The value of an expression that reads no name, in execution units. The checks are those of an
    expression of a formula, made on the node: the limits of its size (`expr.limited`), its unit,
    which is `expected`, and its value. Raises ExpressionError."""
    nodes.limited(node)
    found, _ = unit_of(node, {}, units)
    same(found, expected.canonical())
    return checked_value(node, {}, units)


# The name of an argument that is given by name: `median=`, and not the `==` of another language.
_NAMED = re.compile(r'\s*([A-Za-z_][A-Za-z0-9_]*)\s*=(?!=)')


# ---- the values of a run ----------------------------------------------------------------------------


def order(uncertain, arguments):
    """The uncertain values in the order that their reads need: a distribution that reads another
    uncertain value comes after it, and the others keep their order. Raises DistributionProblem when
    some read each other, or one reads itself."""
    needs = {
        name: {
            symbol
            for source in (arguments.get(name, {}).get(record['text']) or {}).values()
            for symbol in names_in(source)
            if symbol in uncertain
        }
        for name, record in uncertain.items()
    }
    done, out = set(), []
    while len(out) < len(uncertain):
        ready = [name for name in uncertain if name not in done and needs[name] <= done]
        if not ready:
            left = sorted(name for name in uncertain if name not in done)
            raise DistributionProblem(f'the distributions of {", ".join(left)} read each other', left[0])
        out += ready
        done.update(ready)
    return out


def checked(name, record, args, parameters):
    """The problems of the arguments of one distribution and of its support, which lies inside the
    range of its input (`parameters[name].adjust`): a list of texts."""
    found = problems(record['family'], args)
    if found:
        return found
    adjust = parameters[name].adjust
    if FAMILIES[record['family']].kind == 'number' and adjust.mode == 'range':
        low, high = support(record['family'], args)
        if low < adjust.minimum or high > adjust.maximum:
            return [
                f'it takes values from {low} to {high}, outside the range [{adjust.minimum}, {adjust.maximum}]'
            ]
    return []
