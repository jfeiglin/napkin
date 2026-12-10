"""Units: the unit of a value, the registry of the units of a model, and the unit of an expression.

A `Unit` is the dimensions of a value, its scale in execution units and its kind (a number, a yes/no,
a text, or the plain zero, which has every unit of a number). A `UnitRegistry` holds the units that a
model declares and composes the others from them.

A quantity converts to execution units once and exactly (`normalize`): its number is the decimal that
writes it (`rational`: `0.1` is 1/10, not the binary float nearest to it) and its scale the exact
rational of its unit (`scale_of`), and only the product is rounded to a float. Equal quantities are one
number however they are spelled.

`unit_of` gives the unit of an expression of typed nodes, by the rule for units that the contract of
each operation names (`ops.UNIT_RULES`): the function of each rule is in `RULES`, and the handler of an
operation is the function of its rule. So an operation with a rule that has no function here is an
error when this module is read.
"""

from __future__ import annotations

import copyreg
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from types import MappingProxyType

from . import expr, ops
from .comparisons import Comparisons
from .errors import ExpressionError
from .fold import PARTS, fold


@dataclass(frozen=True)
class Unit:
    dimensions: tuple[tuple[str, int | Fraction], ...] = ()
    scale: float = 1.0
    kind: str = 'number'

    @property
    def dims(self):
        return self.dimensions

    def compatible(self, other: Unit) -> bool:
        return self.kind == other.kind and self.dimensions == other.dimensions

    def canonical(self) -> Unit:
        return Unit(self.dimensions, 1.0, self.kind)

    def power(self, exponent: float) -> Unit:
        if self.kind != 'number':
            raise ExpressionError('Powers require numeric quantities')
        power = dimension_power(exponent)
        return Unit(
            tuple((key, value * power) for key, value in self.dimensions if value * power),
            self.scale**exponent,
        )

    def multiply(self, other: Unit, divide=False) -> Unit:
        if self.kind != 'number' or other.kind != 'number':
            raise ExpressionError('Arithmetic requires numeric quantities')
        dims = dict(self.dimensions)
        for key, value in other.dimensions:
            dims[key] = dims.get(key, 0) + (-value if divide else value)
        return Unit(
            tuple(sorted((key, value) for key, value in dims.items() if value)),
            self.scale / other.scale if divide else self.scale * other.scale,
        )


def authored_decimal(token, *, execution=True):
    """Read a written decimal with its sign and all its digits. Execution inputs must round to a
    finite float. JSON evidence and edits may defer this check to the consumer of the document."""
    try:
        value = Decimal(token)
        finite = value.is_finite() and (not execution or math.isfinite(float(token)))
    except (InvalidOperation, OverflowError, TypeError, ValueError):
        raise ValueError(f'{token!r} is not a decimal number') from None
    if not finite:
        raise ValueError(f'{token} is not a finite number')
    return value


def finite_number(value):
    """Whether an execution number, including an exact scale, rounds to a finite float."""
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal, Fraction)):
        return False
    try:
        return math.isfinite(value)
    except (OverflowError, ValueError):
        return False


def support_fits(ends, scale, low, high):
    """Whether the distribution's support lies inside its authored bounds in canonical units."""
    for end, bound, sign in ((ends[0], low, 1), (ends[1], high, -1)):
        if bound is not None and (not math.isfinite(end) or sign * (bound - rational(end) * scale) > 0):
            return False
    return True


def rational(number):
    """The exact rational of a number as a text writes it: an int or a Fraction is itself, and a float
    is the shortest decimal that writes it (its `repr`, which a model's text, a JSON file and a
    program's canonical text hold: `0.1` is 1/10). A float made by arithmetic reads as the decimal of
    its own `repr`, within half a unit of its last place of the binary value."""
    if isinstance(number, Fraction):
        return number
    if isinstance(number, int | Decimal):
        return Fraction(number)
    return Fraction(float.__repr__(float(number)))


def dimension_power(number):
    """A dimension exponent in its authored, exact rational form."""
    if isinstance(number, int):
        return number
    value = rational(number)
    return value.numerator if value.denominator == 1 else value


def scale_of(number):
    """The exact scale of a unit. An authored string, decimal, int or Fraction has its stated value. A
    caller supplying a bare float has lost the spelling: that float stands for every number that
    rounds to it, and its scale is the one of them written with the fewest digits: the shortest
    decimal that writes it (0.001, 3785411.784, as a person writes a
    scale), or the simplest fraction, when the digits of its numerator and its denominator are fewer
    (1/24 for the 0.041666666666666664 that a program wrote out for a unit per day; 1/60, 1/8760,
    25000/219). On a tie, the decimal. So a unit's scale is the ratio or the decimal that defines it,
    and a quantity respelled in another unit keeps its value exactly. Of 20,000 random ratios of whole
    numbers up to 10^5 over up to 10^4 the rule misreads none, nor any decimal of up to 12 significant
    digits; a decimal of 15 digits is read as a fraction within half a unit in its last place about
    once in 1,300, which no comparison but an exact one with that decimal can tell apart."""
    if isinstance(number, Fraction):
        return number
    if isinstance(number, str | int | Decimal):
        return Fraction(number)
    value = float(number)
    written = float.__repr__(value)
    decimal = Fraction(written)
    below, above = math.nextafter(value, -math.inf), math.nextafter(value, math.inf)
    if value == 0 or math.isinf(below) or math.isinf(above):
        return decimal
    exact = Fraction(value)
    # The floats on either side: every number strictly between the midpoints rounds to `value`.
    low, high = (exact + Fraction(below)) / 2, (exact + Fraction(above)) / 2
    simplest = -_simplest_between(-high, -low) if value < 0 else _simplest_between(low, high)
    digits = len(written.split('e')[0].replace('-', '').replace('.', '').strip('0'))
    if len(str(abs(simplest.numerator))) + len(str(simplest.denominator)) < digits:
        return simplest
    return decimal


def _simplest_between(low, high):
    """The fraction with the least denominator strictly between two Fractions, 0 <= low < high: the
    integer part of the first that lies between, then the same for the reciprocals of the rest, as a
    continued fraction (Stern-Brocot), in a loop."""
    terms = []
    while True:
        whole = math.floor(low)
        if whole + 1 < high:
            terms.append(whole + 1)
            break
        if low == whole:
            # Between `whole` and `high`, at most whole + 1: whole + 1/y with y the least whole number
            # above 1 / (high - whole).
            terms += [whole, math.floor(1 / (high - whole)) + 1]
            break
        terms.append(whole)
        low, high = 1 / (high - whole), 1 / (low - whole)
    found = Fraction(terms[-1])
    for term in reversed(terms[:-1]):
        found = term + 1 / found
    return found


NUMBER = Unit()
BOOLEAN = Unit(kind='boolean')
STRING = Unit(kind='string')
ZERO = Unit(kind='zero')


def _frozen_mapping(items):
    return MappingProxyType(items)


# The table of a registry is a `MappingProxyType`, which pickle cannot take alone: it pickles as its
# plain items and is frozen again on loading, so that a registry crosses to another process.
copyreg.pickle(MappingProxyType, lambda mapping: (_frozen_mapping, (dict(mapping),)))


class UnitRegistry:
    """Explicit units prevent accidental conflation of episodes, people or money years.

    A unit that no entry declares is composed of declared units, as the language writes it
    (docs/language/values-and-types.md, "Units and quantities"; D12): names joined by `*` and `/` from
    the left, so `tunings/tuner/year` is tunings per tuner per year. An entry always wins over a
    composition: of the whole name, and of its first names (`L/h` in `L/h/people`)."""

    def __init__(self, definitions: Mapping):
        self.comparisons = Comparisons(self)
        self._units, self._exact = {}, {}
        self.converted = {}  # the node of a unit literal -> its number in execution units (`literal`)
        for name, spec in definitions.items():
            dimensions = spec.get('dimensions', spec.get('dimension'))
            if not isinstance(dimensions, Mapping):
                raise ExpressionError(f'Unit {name!r} requires a dimensions mapping')
            # The execution scale must also be positive after rounding, since it is a divisor.
            scale = spec.get('scale', 1)
            if not finite_number(scale) or float(scale) <= 0:
                raise ExpressionError(f'Unit {name!r} requires a positive finite scale')
            for key, value in dimensions.items():
                if not isinstance(key, str) or not finite_number(value):
                    raise ExpressionError(f'Invalid dimension in unit {name!r}')
            powers = tuple(sorted((k, dimension_power(v)) for k, v in dimensions.items() if v))
            self._units[name] = Unit(powers, float(scale))
            self._exact[name] = scale_of(scale)
        self._units = MappingProxyType(self._units)

    @property
    def names(self):
        """The names of the registered units."""
        return self._units.keys()

    def factors(self, name):
        """[(declared name, power)] of a unit: a declared name is itself; a composed name is each declared
        unit that it joins, from the left, with its power: 1, or -1 after a `/`. The longest run of its
        first names that an entry declares is one factor (`L/h` in `L/h/people`). Raises ExpressionError
        for any other name."""
        if not isinstance(name, str):
            raise ExpressionError(f'Unregistered unit {name!r}')
        if name in self._units:
            return [(name, 1)]
        pieces = re.split(r'([*/])', name)
        first = next((k for k in range(len(pieces) - 2, 0, -2) if ''.join(pieces[:k]) in self._units), 1)
        out = [(''.join(pieces[:first]), 1)]
        out += [(part, 1 if op == '*' else -1) for op, part in zip(pieces[first::2], pieces[first + 1 :: 2])]
        if any(part not in self._units for part, _ in out):
            raise ExpressionError(f'Unregistered unit {name!r}')
        return out

    def parse_unit(self, name: str) -> Unit:
        try:
            return self._units[name]
        except (KeyError, TypeError):
            pass
        # The factors with a positive power multiply, and those with a negative power divide them. A
        # composition is made each time that it is read: the registry keeps only its entries.
        above, below = NUMBER, NUMBER
        for part, power in self.factors(name):
            if power > 0:
                above = above.multiply(self._units[part])
            else:
                below = below.multiply(self._units[part])
        return above.multiply(below, divide=True)

    def exact_scale(self, name):
        """The exact scale of a unit, a Fraction: a declared unit's own, and a composed unit's the
        product of its factors' scales to their powers. Raises ExpressionError for a name that is no
        unit."""
        found = self._exact.get(name) if isinstance(name, str) else None
        if found is not None:
            return found
        scale = Fraction(1)
        for part, power in self.factors(name):
            scale *= self._exact[part] ** power
        return scale

    def __contains__(self, name):
        """Whether `name` is a unit: declared, or composed of declared units."""
        try:
            self.parse_unit(name)
        except ExpressionError:
            return False
        return True

    def __getitem__(self, name):
        return self.parse_unit(name)

    def normalize(self, value, name):
        """A number in the unit `name` in execution units: the decimal that writes it times the unit's
        exact scale, rounded once (see the module), so that `0.1 day` and `2.4 h` are one float."""
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ExpressionError(f'Expected a finite quantity in {name}')
        scale = self.exact_scale(name)
        if scale == 1 or value == 0:
            return float(value)  # a zero keeps its sign, as a product with a positive scale does
        try:
            result = float(rational(value) * scale)
        except OverflowError:
            raise ExpressionError('Unit conversion overflow') from None
        return result

    def __copy__(self):
        """A registry of the same units, with a table of its own for what it finds (`literal`): what
        the copy finds does not change this one. Its holder gives it comparisons of its own
        (`Comparisons.copied`)."""
        found = object.__new__(type(self))
        vars(found).update(vars(self))
        found.converted = dict(self.converted)
        return found

    def literal(self, node, number):
        """The number of a unit literal (`unit_literal`) in execution units: `number`, the value of
        its number as the evaluator computed it, converted for the scales of this registry
        (`normalize`) and kept in `converted` by the node of the literal. An evaluator reads
        `converted` first, and it computes the number and calls this only where the literal is not
        there, so a registry converts a literal one time. The number of a unit literal follows from
        its node alone, so the kept number serves each evaluator. Two literals whose numbers are
        equal are two nodes (`core/expr.py`), so a zero keeps its sign. A failure is not kept: a
        literal whose unit is none of the registry fails at each evaluation."""
        found = self.converted[node] = self.normalize(number, node.args[1].value)
        return found


class UnitSystem(UnitRegistry):
    def scale(self, name):
        return self.parse_unit(name).scale

    def dimension(self, name):
        return self.parse_unit(name).canonical()


# ---- the unit of an expression --------------------------------------------------------------------------


def same(left, right):
    """The one unit of two values that must have one unit. A plain zero has every unit of a number."""
    if left == ZERO and right.kind == 'number':
        return right
    if right == ZERO and left.kind == 'number':
        return left
    if left == ZERO and right == ZERO:
        return ZERO
    if not left.compatible(right):
        raise ExpressionError(f'Incompatible quantities: {left} and {right}')
    return left


def literal(node):
    """The number that a literal writes, with its sign (`2`, `-1`, `+0.5`); None for anything else."""
    if isinstance(node, expr.Unary) and node.op in ('neg', 'pos'):
        value = literal(node.operand)
        return None if value is None else -value if node.op == 'neg' else value
    if (
        isinstance(node, expr.Const)
        and isinstance(node.value, (int, float))
        and not isinstance(node.value, bool)
    ):
        return node.value
    return None


# The operations of the number of a unit literal besides its constants (`unit_literal`). A text and a
# builder write a number below zero as a negation (`expr.written`), and a fraction as a quotient
# (`lowering._number`, `build.q`). Each of these gives a value of its operands alone, with one
# rounding at most, and the evaluator of one node and the evaluator of many instances give the same
# value. A sum is not one of them: the comparisons of a registry can round a sum
# (`Comparisons.literal_sum`), and a definition changes them.
LITERAL_NUMBER = frozenset({'neg', 'pos', 'mul', 'div'})


def unit_literal(node):
    """Whether a quantity `q(number, unit)` is a unit literal, which a registry converts one time
    (`UnitRegistry.literal`): its unit is a written name, and its number reads no name. The number is
    an int or a float, or it is made of them by the operations of `LITERAL_NUMBER`. This reads the
    structure only and computes nothing: a number that fails (a quotient by zero, an int beyond the
    range of a float) fails where an evaluation computes it."""
    if len(node.args) != 2:
        return False
    number, unit = node.args
    if not isinstance(unit, expr.Const) or not isinstance(unit.value, str):
        return False
    pending = [number]
    while pending:
        part = pending.pop()
        if isinstance(part, expr.Const):
            if type(part.value) not in (int, float):
                return False
        elif not isinstance(part, expr.Unary | expr.Binary) or part.op not in LITERAL_NUMBER:
            return False
        else:
            pending += part.children
    return True


def _numbers(units, message):
    for unit in units:
        if unit.kind not in ('number', 'zero'):
            raise ExpressionError(message)


def _all(node):
    """The units of the arguments of a function, from the left."""
    units = []
    for arg in node.args:
        units.append((yield arg))
    return units


def _arguments(node, count):
    """The units of the arguments of a function that takes `count` of them. The arguments are read
    first, so an error inside one of them comes before an error of their number."""
    units = yield from _all(node)
    if len(units) != count:
        raise ExpressionError(f'{node.function} requires exactly one argument')
    return units


def _number(registry, node):
    if isinstance(node, expr.Unary):
        unit = yield node.operand
        _numbers([unit], 'Numeric unary operator on nonnumeric value')
        return unit
    (unit,) = yield from _arguments(node, 1)
    _numbers([unit], f'{node.function} requires numbers')
    return unit


def _condition(registry, node):
    for part in node.children:
        same((yield part), BOOLEAN)
    return BOOLEAN


def _chain(first, links):
    """The unit of a chain of comparisons: `links` gives each next operation and node."""
    left = yield first
    for op, operand in links:
        right = yield operand
        same(left, right)
        if left.kind not in ('number', 'zero') and op not in ('eq', 'ne'):
            raise ExpressionError('Ordered comparisons require numeric values')
        left = right
    return BOOLEAN


def _compared(registry, node):
    return (yield from _chain(node.operands[0], zip(node.ops, node.operands[1:])))


def _choice(registry, node):
    same((yield node.test), BOOLEAN)
    return same((yield node.body), (yield node.orelse))


def _same_unit(registry, node):
    if isinstance(node, expr.Binary):
        result = same((yield node.left), (yield node.right))
        _numbers([result], 'Arithmetic requires numbers')
        return result
    units = yield from _all(node)
    name = node.function
    if name == 'clip':
        if len(units) != 3:
            raise ExpressionError('clip requires exactly three arguments')
        result = same(same(units[0], units[1]), units[2])
        _numbers([result], 'clip requires numbers')
        return result
    if len(units) < 1:
        raise ExpressionError(f'{name} requires at least one argument')
    result = units[0]
    for other in units[1:]:
        result = same(result, other)
    _numbers([result], 'Arithmetic requires numbers' if name == 'sum' else 'min/max require numbers')
    return result


def _factors(node):
    """The units of the two sides of a product, a quotient or a power; a plain zero is a plain number."""
    left = yield node.left
    right = yield node.right
    _numbers([left, right], 'Arithmetic requires numbers')
    return (NUMBER if left == ZERO else left), (NUMBER if right == ZERO else right)


def _product(registry, node):
    left, right = yield from _factors(node)
    return left.multiply(right).canonical()


def _quotient(registry, node):
    left, right = yield from _factors(node)
    return left.multiply(right, divide=True).canonical()


def _power(registry, node):
    left, right = yield from _factors(node)
    same(right, NUMBER)
    exponent = literal(node.right)
    if exponent is not None:
        if abs(exponent) > 1024:
            raise ExpressionError('Exponent exceeds supported magnitude 1024')
        return left.power(exponent).canonical()
    if left.dimensions:
        raise ExpressionError('Dimensional powers require a literal exponent')
    return NUMBER


def _root(registry, node):
    (unit,) = yield from _arguments(node, 1)
    return (NUMBER if unit == ZERO else unit).power(0.5).canonical()


def _plain(registry, node):
    (unit,) = yield from _arguments(node, 1)
    same(unit, NUMBER)
    return NUMBER


def _literal_unit(registry, node):
    args = node.args
    if len(args) != 2 or not isinstance(args[1], expr.Const) or not isinstance(args[1].value, str):
        raise ExpressionError('q requires a number and literal registered unit')
    same((yield args[0]), NUMBER)
    return registry.parse_unit(args[1].value).canonical()


def _membership(registry, node):
    units = yield from _all(node)
    if len(units) != 3:
        raise ExpressionError('within requires exactly three arguments')
    _numbers([same(same(units[0], units[1]), units[2])], 'A membership tests numbers')
    return BOOLEAN


# The rule of `ops.UNIT_RULES` that each function here is.
RULES = {
    'number': _number,
    'condition': _condition,
    'compared': _compared,
    'choice': _choice,
    'same': _same_unit,
    'product': _product,
    'quotient': _quotient,
    'power': _power,
    'root': _root,
    'plain': _plain,
    'literal': _literal_unit,
    'membership': _membership,
}
if RULES.keys() != ops.UNIT_RULES.keys():
    raise LookupError(f'the rules for units: {sorted(RULES.keys() ^ ops.UNIT_RULES.keys())}')
# The handler of each operation is the rule that its contract names.
TABLE = ops.handlers(
    'the unit of an expression', {name: RULES[operation.units] for name, operation in ops.OPERATIONS.items()}
)


def unit_of(node, symbol_units, registry):
    """(the unit of an expression, the names that it reads). `symbol_units` gives the unit of each
    name. An expression that breaks a rule for units is an ExpressionError: the first one that a
    reading of the expression from left to right meets. The unit is a fold of the expression
    (`fold`), with the handlers of `TABLE`."""
    dependencies = set()

    def known(part):
        if isinstance(part, expr.Ref):
            if part.name not in symbol_units:
                raise ExpressionError(f'Unknown symbol {part.name!r}')
            dependencies.add(part.name)
            return symbol_units[part.name].canonical()
        if isinstance(part, expr.Const):
            value = part.value
            if isinstance(value, bool):
                return BOOLEAN
            if isinstance(value, str):
                return STRING
            if isinstance(value, (int, float)) and math.isfinite(value):
                return ZERO if value == 0 else NUMBER
            raise ExpressionError('Only finite numbers, booleans, and strings are allowed')
        if ops.operation_of(part) not in TABLE:
            raise ExpressionError('Unsupported function or keyword arguments')
        return PARTS

    return fold(node, TABLE, known, registry), frozenset(dependencies)
