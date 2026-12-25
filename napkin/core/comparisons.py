"""Change 29: numeric model predicates use the scales of their two operands."""

from __future__ import annotations

import math
import operator
import sys
from bisect import bisect_left
from dataclasses import dataclass
from decimal import MAX_EMAX, MIN_EMIN, Context, Decimal
from fractions import Fraction
from itertools import product
from typing import NamedTuple

from . import expr, ops
from .errors import ExpressionError

DEFAULT_FACTOR = 1e-9
_UNDECIDED = object()

# The order of two values that each comparison tests, with no band: of two texts, two yes/no values, a
# value that is not finite, and of the values of a program that are exact.
ORDER = ops.handlers(
    'the order of two values',
    {
        'eq': operator.eq,
        'ne': operator.ne,
        'lt': operator.lt,
        'le': operator.le,
        'gt': operator.gt,
        'ge': operator.ge,
    },
    unsupported=[name for name, operation in ops.OPERATIONS.items() if operation.units != 'compared'],
)


def against(op, difference, band):
    """A gap in the closed band counts as equality."""
    if op == 'eq':
        return _magnitude(difference) <= band
    if op == 'ne':
        return _magnitude(difference) > band
    if op == 'lt':
        return difference < (band.copy_negate() if isinstance(band, Decimal) else -band)
    if op == 'le':
        return difference <= band
    if op == 'gt':
        return difference > band
    return difference >= (band.copy_negate() if isinstance(band, Decimal) else -band)


# Scale metadata may grow or shrink beyond a float while the authored value
# remains finite. Keep the exponent until the scale comes back into range.
_WIDE = Context(prec=40, Emax=MAX_EMAX, Emin=MIN_EMIN)
_DECIMAL_OPS = {
    operator.add: _WIDE.add,
    operator.sub: _WIDE.subtract,
    operator.mul: _WIDE.multiply,
    operator.truediv: _WIDE.divide,
    operator.pow: _WIDE.power,
}


def _wide_number(value):
    if isinstance(value, Fraction):
        return _WIDE.divide(Decimal(value.numerator), Decimal(value.denominator))
    return Decimal(value)


def _arithmetic(op, a, b):
    if op is operator.pow and a == 0 and b < 0:
        return 0.0  # an exactly cancelled contribution to a finite reciprocal
    if not isinstance(a, Decimal) and not isinstance(b, Decimal):
        try:
            result = op(a, b)
        except OverflowError:
            result = math.inf
        if sys.float_info.min <= abs(result) <= sys.float_info.max:
            return result
        if result == 0 and (op in (operator.add, operator.sub) or a == 0 or b == 0):
            return result
    result = _DECIMAL_OPS[op](_wide_number(a), _wide_number(b))
    rounded = float(result)
    if result.is_zero() or sys.float_info.min <= abs(rounded) <= sys.float_info.max:
        return rounded
    return result


def composed_floor(operation, sizes, exponent=None):
    """The comparison scale of an operation on its contributing quantity scales, in result units."""
    if operation == 'mul':
        return _arithmetic(operator.mul, *sizes)
    if operation == 'div':
        return _arithmetic(operator.truediv, *sizes) if sizes[1] else 0
    if operation == 'sqrt' and not isinstance(sizes[0], Decimal):
        return math.sqrt(sizes[0])
    if operation in ('pow', 'sqrt'):
        return _arithmetic(operator.pow, sizes[0], 0.5 if operation == 'sqrt' else exponent)
    return max(sizes, default=1)


def _magnitude(number):
    return number.copy_abs() if isinstance(number, Decimal) else abs(number)


def signed_gap(a, b, gap=None):
    """Preserve the sign and size of the gap between two finite model values."""
    gap = float(a) - float(b) if gap is None else gap
    if math.isinf(gap) and math.isfinite(a) and math.isfinite(b):
        return _arithmetic(operator.sub, float(a), float(b))
    return gap


def band_from_floor_width(factor, floor_width, a, b, maximum=max):
    """Combine a precomputed absolute band and the operands' relative band, also for vector rows."""
    return maximum(floor_width, factor * maximum(_magnitude(a), _magnitude(b)))


def band_width(factor, floor, a, b):
    """The closed equality band's width in the operands' unit."""
    if isinstance(a, Fraction) and isinstance(b, Fraction):
        exact_factor = Fraction(str(factor))
        return band_from_floor_width(exact_factor, exact_factor * Fraction(str(floor)), a, b)
    if not isinstance(floor, Decimal) and not isinstance(a, Decimal) and not isinstance(b, Decimal):
        width = band_from_floor_width(factor, floor * factor, a, b)
        if math.isfinite(width) or not all(map(math.isfinite, (floor, a, b))):
            return width
    size = max(floor, _magnitude(a), _magnitude(b))
    return _arithmetic(operator.mul, size, factor)


def numeric_gap_band(factor, floor, a, b, gap=None):
    """Compare authored rational operands exactly; keep a located physical gap when supplied."""
    if gap is None and isinstance(a, Fraction) and isinstance(b, Fraction):
        return a - b, band_width(factor, floor, a, b)
    return signed_gap(a, b, gap), band_width(factor, floor, a, b)


def collapsed_interval(factor, floor, low, high):
    """For reversed finite endpoints in the closed band, return their common point and that band."""
    difference, band = numeric_gap_band(factor, floor, low, high)
    if not against('eq', difference, band):
        return None
    if isinstance(difference, Decimal):  # subtracting these two finite floats overflowed
        return low / 2 + high / 2, band
    return high + difference / 2, band


def outside_authored_range(factor, amount, low, high, floor):
    """Which exact endpoint excludes a fixed datum, allowing the shared narrow reversed interval."""
    if low is not None and high is not None and low > high:
        if floor is None:
            return None
        collapsed = collapsed_interval(factor, abs(floor), low, high)
        if collapsed is not None:
            midpoint, band = collapsed
            if against('eq', amount - midpoint, band):
                return None
    if low is not None and amount < low:
        return 'below'
    if high is not None and amount > high:
        return 'above'
    return None


def recorded_number(value):
    """A numeric trace value outside float range is recorded in canonical decimal units."""
    if isinstance(value, Fraction):
        try:
            return float(value)
        except OverflowError:
            return str(_WIDE.divide(Decimal(value.numerator), Decimal(value.denominator)))
    return str(value) if isinstance(value, Decimal) else value


@dataclass
class _Scale:
    unit: float | Decimal
    floor: float | Decimal
    # Signed contributions in the result's units. None identifies a number that no quantity supplies.
    terms: dict | None = None

    def scaled(self, unit, factor):
        terms = (
            None
            if self.terms is None
            else {key: _arithmetic(operator.mul, amount, factor) for key, amount in self.terms.items()}
        )
        return _Scale(unit, _arithmetic(operator.mul, self.floor, _magnitude(factor)), terms)


def _sum_scales(unit, args, subtract):
    terms = {}
    for i, part in enumerate(args):
        for key, amount in (part.terms or {}).items():
            terms[key] = _arithmetic(
                operator.sub if i and subtract else operator.add, terms.get(key, 0.0), amount
            )
    return _Scale(unit, max(map(_magnitude, terms.values()), default=0.0), terms)


def _combined(operation, found):
    """The values of an operation on numbers that each can take some values (`found`), or None."""
    if any(values is None for values in found):
        return None
    results = {}
    for chosen in product(*found):
        try:
            result = operation(*chosen)
            if result is not None and not isinstance(result, complex) and math.isfinite(result):
                results[result] = None
        except (ArithmeticError, ValueError, TypeError):
            continue  # a side whose value is undefined adds nothing
    return tuple(results)


def _scale_candidates(operation, left, right, transforms):
    """Exact extrema and nearest nonzero results of a pair of literal choices.

    For a fixed right argument the four rational operations are monotone in the left
    argument (or undefined for a zero divisor). Each affine transform keeps it monotone.
    The two ends also distinguish a signed singleton from several values of equal size.
    """
    ascending = sorted(left)
    descending = ascending[::-1]
    candidates = set()
    for y in right:

        def at(x, y=y):
            result = operation(x, y)
            if result is None:
                return None  # division by zero
            for apply, value, first in reversed(transforms):
                # A nonfinite intermediate is discarded by _combined, even if scaling
                # would put it back in range. Check the ends before searching this row.
                if not math.isfinite(result):
                    raise OverflowError
                result = apply(value, result) if first else apply(result, value)
            return result

        low, high = at(ascending[0]), at(ascending[-1])
        if low is None:
            continue
        if not math.isfinite(low) or not math.isfinite(high):
            raise OverflowError
        row = ascending if low <= high else descending
        candidates.update((low, high))
        if min(low, high) <= 0 <= max(low, high) and low != high:
            i = bisect_left(row, 0, key=at)
            # An exact zero contributes no divisor. Its two neighbours still can.
            candidates.update(map(at, row[max(i - 1, 0) : i + 2]))
    return tuple(candidates)


def _arithmetic_sides(op, found, factor):
    """A later offset can make any candidate the smallest divisor. Keep each distinct value until
    the operation that needs its size, without multiplying out all combinations of a list."""
    from .evaluation import RUNTIME
    from .literals import EXACT

    if any(values is None for values in found):
        return None
    if not all(found):
        return ()
    name = op.name
    if name == 'pos':
        return found[0]
    if name in ('min', 'max'):
        # A value can be the minimum exactly when every argument can reach at least that value.
        # The maximum has the opposite test.
        bound = min(map(max, found)) if name == 'min' else max(map(min, found))
        keep = operator.le if name == 'min' else operator.ge
        return tuple(dict.fromkeys(v for values in found for v in values if keep(v, bound)))
    if name == 'sum':
        total = found[0]
        for values in found[1:]:
            total = _combined(EXACT['add'], (total, values))
        return total
    if name == 'clip':

        def clipped(x, low, high):
            if low <= high:
                return EXACT[name](x, low, high)
            point = collapsed_interval(factor, 0, low, high)
            return None if point is None else point[0]

        return _combined(clipped, found)
    if op.units in ('root', 'power', 'plain'):

        def real(*values):
            if all(isinstance(v, Fraction) for v in values):
                exact = EXACT[name](*values)
                if exact is not None:
                    return exact
            return RUNTIME['_power' if name == 'pow' else name](*map(float, values))

        return _combined(real, found)
    return _combined(EXACT[name], found)


class Binding(NamedTuple):
    """A unit's size, the source of a comparison floor, and the live formula for exact reads. The
    floor is the value's own (a number), a formula's whose floor it inherits (a node), or the largest
    of those of the sides, members or definitions that a read selects among (a tuple of nodes)."""

    unit: float
    floor: float | Decimal | str | expr.Node | tuple
    definition: expr.Node | None = None


# References and choices select their sources through Comparisons._sources. A condition
# has no contributing quantity, even though its truth can be used as a multiplier.
_NUMERIC = ops.handlers(
    'arithmetic operands of a comparison',
    {
        name: op
        for name, op in ops.OPERATIONS.items()
        if op.units in ('number', 'same', 'product', 'quotient', 'power', 'root', 'plain', 'literal')
    },
    unsupported=[
        name
        for name, op in ops.OPERATIONS.items()
        if op.units in ('condition', 'compared', 'choice', 'membership')
    ],
)


def _numeric_parts(node, *, scale):
    """The numeric inputs of an operation. An exponent contributes its values, never its scale."""
    op = _NUMERIC.get(ops.operation_of(node))
    if op is None:
        return None, ()
    if op.units == 'literal' or (scale and op.units == 'power'):
        return op, node.children[:1]
    return op, node.children


def _operand_walk(roots, walks):
    """Compile the scale operations on immutable nodes. Visit right operands first, as before.

    A reference or a choice depends on what it reads or selects: its own instruction finishes it
    after those. A policy and its row views share these walks.
    """
    cached = walks.get(roots)
    if cached is not None:
        return cached
    steps, seen = [], set()
    pending = [(node, None) for node in roots]
    while pending:
        node, parts = pending.pop()
        if node in seen:
            continue
        if parts is None and not isinstance(node, (expr.Ref, expr.IfElse)):
            _, parts = _numeric_parts(node, scale=True)
            if parts:
                pending.append((node, parts))
                pending.extend((child, None) for child in parts)
                continue
        seen.add(node)
        steps.append((node, parts))
    compiled = walks[roots] = tuple(steps)
    return compiled


@dataclass(slots=True)
class _Rows:
    """One binding of a sum or comparison. Only the widths survive a change of definitions."""

    widths: object | None
    checked: set | None = None  # None once every row is known
    values: dict | None = None  # None until the first read under these definitions


class Comparisons:
    """The scales and literal values of numeric operands in this evaluation.

    A floor depends on the program and comparison factor. A read that selects among sides,
    members or definitions has the largest of their floors (docs/language/numerics.md).
    Only the current literal values of names can change when a formula is redefined.
    """

    def __init__(self, units, factor=DEFAULT_FACTOR, named=None):
        self.units, self.named = units, named
        self.factor = factor
        self._operand_walks = {}
        self.concrete_definitions = False
        self._literal_reference = None

    @property
    def factor(self):
        return self._factor

    @factor.setter
    def factor(self, factor):
        # Even a scale can depend on a comparison selecting a literal multiplier.
        self._factor = factor
        self._floors, self._scales, self._possible, self._rows = {}, {}, {}, {}
        self._used_rows = []
        self._constants, self._constant_gaps = {}, {}
        self.invalidate_definitions()

    def invalidate_definitions(self):
        """Forget decisions made under the previous definitions, keeping floors and unnamed literals."""
        # Visit only batches used since the last edit. A sum has no widths to retain.
        for key, batch in self._used_rows:
            if batch.widths is None:
                del self._rows[key]
            else:
                batch.checked = batch.values = None
        self._used_rows.clear()
        self._values, self._gaps, self._rounded = {}, {}, {}

    def rebound(self, units, named, *, share_scales=False):
        """A fresh view of the same program under different definitions. Stages and history can
        share the run's scale tables. Each run takes its own copy from the immutable plan."""

        def keep(table):
            return table if share_scales else table.copy()

        view = Comparisons(units, self.factor, named)
        view._operand_walks = keep(self._operand_walks)
        view._floors, view._scales = keep(self._floors), keep(self._scales)
        view._possible = keep(self._possible)
        view._constants, view._constant_gaps = keep(self._constants), keep(self._constant_gaps)
        view.concrete_definitions = self.concrete_definitions
        return view

    def for_row(self, bindings, index):
        """Resolve names on one row. A plan already binds the names inside a retained definition,
        so each concrete name shares one literal value with other reads under these definitions."""

        def resolve(name):
            return bindings[name][index] if name in bindings else name

        row = Comparisons(self.units, self.factor, lambda name: self._binding(resolve(name)))
        row._operand_walks = self._operand_walks
        if self.concrete_definitions:
            row._literal_reference = lambda name: self.literal_value(expr.ref(resolve(name)))
        return row

    def rows(self, nodes, bindings, count, places, make_array):
        """For a sum or a comparison, compute only the selected rows. Return their exact values
        or gaps, plus the comparison widths. None means the scalar policy applies to every row."""
        if not bindings or self.named is None:
            return None
        names = frozenset().union(*(expr.names(node) for node in nodes))
        # Generic definitions may also read template names indirectly.
        if names and not self.concrete_definitions:
            names = bindings
        bound = tuple((name, bindings[name]) for name in sorted(names) if name in bindings)
        if not bound:
            return None
        key = nodes, bound
        batch = self._rows.get(key)
        if batch is None:
            widths = make_array(count, math.nan) if len(nodes) == 2 else None
            batch = self._rows[key] = _Rows(widths)
        if batch.values is None:
            batch.checked, batch.values = set(), {}
            self._used_rows.append((key, batch))
        widths, checked, values = batch.widths, batch.checked, batch.values
        if checked is not None:
            for i in range(count) if places is None else places:
                if i in checked:
                    continue
                row = self.for_row(bindings, i)
                if widths is None:
                    found = row.literal_value(*nodes)
                else:
                    if math.isnan(widths[i]):
                        widths[i] = row.band_floor(*nodes)
                    found = row.literal_gap(*nodes)
                if found is not None:
                    values[i] = found
                checked.add(i)
            if len(checked) == count:
                batch.checked = None
        return widths if widths is None or places is None else widths[places], values

    def _binding(self, name):
        found = self.named(name) if self.named is not None else (1.0, 1.0)
        if isinstance(found, Binding):
            return found
        unit, floor = found
        return Binding(unit, floor, floor if isinstance(floor, expr.Node) else None)

    def definition(self, name):
        """The live formula for a bound name, when the binding supplies one."""
        return self._binding(name).definition

    def _sources(self, node):
        """What a reference or a choice depends on: (the nodes, the unit of a reference, whether it is
        a selection among them), or the binding of a reference with a floor of its own."""
        if isinstance(node, expr.IfElse):
            return (node.body, node.orelse), None, True
        binding = self._binding(node.name)
        source = binding.floor
        if isinstance(source, tuple):
            if len(source) != 1:
                return source, binding.unit, True
            source = source[0]
        if isinstance(source, expr.Node):
            return (source,), binding.unit, False
        return binding

    def operands(self, roots):
        """Each operand's scale, from the bindings alone: that of each node is found once."""
        roots = tuple(roots)
        found = self._scales
        walks = self._operand_walks
        pending = [(iter(_operand_walk(roots, walks)), None)]
        while pending:
            steps, waiting = pending.pop()
            if waiting is not None:
                node, sources, unit, selects = waiting
                if selects:
                    found[node] = self._selected(node, unit, sources, [found[source] for source in sources])
                else:
                    basis = found[sources[0]]
                    found[node] = basis if unit is None else _Scale(unit, basis.floor, basis.terms)

            for node, parts in steps:
                if node in found:
                    continue
                if parts is not None:
                    found[node] = self._operation(node, [found[part] for part in parts])
                    continue
                depends = self._sources(node)
                if isinstance(depends, Binding):
                    own = Decimal(depends.floor) if isinstance(depends.floor, str) else depends.floor
                    found[node] = _Scale(depends.unit, own, {node: own})
                    continue
                sources, unit, selects = depends
                # Finish this reference or choice after what it depends on. The remaining
                # instructions keep their position, even through long definition chains.
                pending.append((steps, (node, sources, unit, selects)))
                missing = tuple(source for source in dict.fromkeys(sources) if source not in found)
                if missing:
                    pending.append((iter(_operand_walk(missing, walks)), None))
                break
        return [found[node] for node in roots]

    def _selected(self, node, unit, sources, scales):
        """A read that selects among sides, members or definitions: one operand with the largest of
        their floors, where a side that no quantity supplies counts with the size of its values."""
        if not any(scale.terms is not None for scale in scales):
            return _Scale(unit if unit is not None else 1.0, 0.0, None)
        sizes = [
            scale.floor if scale.terms is not None else self._largest(self._scale_sides(source))
            for source, scale in zip(sources, scales, strict=True)
        ]
        size = max(sizes)
        if unit is None:
            unit = next(scale.unit for scale in scales if scale.terms is not None)
        return _Scale(unit, size, {node: size})

    @staticmethod
    def _largest(values):
        """The size of a number that no quantity supplies: the largest of its values; one, the size of
        its unit, where the run gives it."""
        return 1.0 if values is None else max(map(_magnitude, values), default=0.0)

    def _scale_sides(self, node):
        """The choices needed only for a scale. Never cache this subset as all possible
        values. Powers and further operations can need any interior value (`_sides`)."""
        from .literals import EXACT

        top, seen, transforms = node, set(), []
        while top not in self._possible and top not in seen and expr.names(top):
            seen.add(top)
            if isinstance(top, expr.Ref):
                source = self._sources(top)
                if isinstance(source, Binding) or source[2]:
                    break
                top = source[0][0]
                continue
            op = ops.operation_of(top)
            if op in ('neg', 'pos'):
                if op == 'neg':
                    transforms.append((EXACT['sub'], 0, True))
                top = top.operand
                continue
            if op == 'sum' and len(top.children) == 2:
                op = 'add'
            if op not in ('add', 'sub', 'mul', 'div'):
                break
            left, right = top.children
            if not expr.names(left) or not expr.names(right):
                reverse = not expr.names(left)
                top, literal = (right, left) if reverse else (left, right)
                values = self._sides(literal)
                if not values or len(values) != 1 or not isinstance(values[0], Fraction):
                    break
                if op == 'div' and (reverse or not values[0]):
                    break  # Only division by a nonzero constant is affine.
                transforms.append((EXACT[op], values[0], reverse))
                continue
            a, b = self._sides(left), self._sides(right)
            if a and b and len(a) > 1 and len(b) > 1 and all(isinstance(v, Fraction) for v in (*a, *b)):
                try:
                    return _scale_candidates(EXACT[op], a, b, transforms)
                except OverflowError:
                    pass  # an endpoint overflowed. Enumerate to discard only undefined values.
            break
        return self._sides(node)

    def _sides(self, node):
        """The values that a number that no quantity supplies can take, where it multiplies or divides a
        quantity or is an exponent: one where the program fixes it, each of its sides where it selects
        among sides, members or definitions, None where the run gives it."""
        known = self._possible
        if node in known:
            return known[node]
        stack, active = [node], set()
        while stack:
            top = stack[-1]
            if top in known:
                stack.pop()
                continue
            parts, rule = self._side_rule(top)
            missing = [part for part in parts if part not in known]
            if missing and top not in active:
                active.add(top)
                stack.extend(part for part in missing if part not in active)
                continue
            stack.pop()
            active.discard(top)
            known[top] = rule([known.get(part) for part in parts])
        return known[node]

    def _side_rule(self, node):
        """(the nodes that the values of a number come from, how its values follow from theirs)."""
        from .evaluation import value
        from .units import finite_number

        if not expr.names(node):
            try:
                found = self.literal_value(node)
                if found is None:
                    found = value(node, {}, self.units)
            except (ArithmeticError, ValueError, TypeError, LookupError, ExpressionError):
                found = None
            if isinstance(found, bool):
                found = float(found)
            return (), lambda _: (found,) if finite_number(found) else None
        if isinstance(node, (expr.Ref, expr.IfElse)):
            depends = self._sources(node)
            if isinstance(depends, Binding):
                return (), lambda _: None
            sources, _, selects = depends
            if not selects:
                return sources, lambda found: found[0]
            # Union a chain of choices once. A closed inner choice must still evaluate
            # its test, so only flatten choices whose values depend on names.
            leaves, seen, pending = [], set(), list(reversed(sources))
            while pending:
                source = pending.pop()
                if source in seen:
                    continue
                seen.add(source)
                if isinstance(source, expr.IfElse) and expr.names(source):
                    pending.extend((source.orelse, source.body))
                else:
                    leaves.append(source)
            return leaves, _union
        op, parts = _numeric_parts(node, scale=False)
        if op is None:
            return (), lambda _: None
        if op.units == 'literal':
            conversion = self.units.exact_scale(node.args[1].value)
            return parts, lambda found: _combined(lambda v: v * conversion, found)
        return parts, lambda found: _arithmetic_sides(op, found, self.factor)

    def _operation(self, node, args):
        quantities = [item for item in args if item.terms is not None]
        contributors = quantities or args
        first = contributors[0] if contributors else _Scale(1.0, 0.0)
        unit = first.unit
        sizes = [arg.floor for arg in contributors]
        operation = None
        if isinstance(node, expr.Call) and node.function == 'q':
            conversion = self.units.parse_unit(node.args[1].value).scale
            return first.scaled(_arithmetic(operator.mul, unit, conversion), conversion)
        if isinstance(node, expr.Unary):
            return first.scaled(unit, -1) if node.op == 'neg' else first
        if isinstance(node, expr.Binary):
            a = args[0]
            operation = node.op
            if node.op == 'pow':
                return self._power(node, first)
            b = args[1]
            if node.op in ('add', 'sub') and quantities:
                return _sum_scales(unit, args, node.op == 'sub')
            if node.op == 'mul':
                unit = _arithmetic(operator.mul, a.unit, b.unit)
                if len(quantities) == 1:
                    return self._times(
                        node, first, unit, self._scale_sides(node.left if a.terms is None else node.right)
                    )
            if node.op == 'div':
                unit = _arithmetic(operator.truediv, a.unit, b.unit)
                if a.terms is not None and b.terms is None:
                    return self._divided(node, a, unit, self._scale_sides(node.right))
                if b.terms is not None and a.terms is None:
                    sizes = [self._largest(self._scale_sides(node.left)), b.floor]
        elif isinstance(node, expr.Call):
            if node.function == 'sum' and quantities:
                return _sum_scales(unit, args, False)
            if node.function == 'sqrt':
                unit = _arithmetic(operator.pow, unit, 0.5) if isinstance(unit, Decimal) else math.sqrt(unit)
                operation = 'sqrt'
        own = composed_floor(operation, sizes) if quantities else 0.0
        return _Scale(unit, own, {node: own} if quantities else None)

    @staticmethod
    def _times(node, quantity, unit, values):
        """A quantity times a number that no quantity supplies: scaled by it where the program fixes
        it, else one contribution of the largest size that its values give."""
        if values is not None and len(values) == 1:
            return quantity.scaled(unit, values[0])
        size = _arithmetic(operator.mul, quantity.floor, Comparisons._largest(values))
        return _Scale(unit, size, {node: size})

    @staticmethod
    def _divided(node, quantity, unit, values):
        """A quantity divided by a number that no quantity supplies: by its smallest size but zero,
        where a division by zero, which the run refuses, adds nothing."""
        divisors = [1.0] if values is None else [_magnitude(value) for value in values if value]
        if not divisors:
            return _Scale(unit, 0.0, {})
        if values is not None and len(values) == 1:
            return quantity.scaled(unit, _arithmetic(operator.truediv, 1.0, values[0]))
        size = _arithmetic(operator.truediv, quantity.floor, min(divisors))
        return _Scale(unit, size, {node: size})

    def _power(self, node, first):
        """A power: the floor of each exponent that the program gives, the largest where it selects
        among them; an exponent that the run gives leaves the floor as it is."""
        values = self._sides(node.right)
        if not values or values == (1,):
            return first
        sizes = []
        for exponent in values:
            try:
                sizes.append(composed_floor('pow', [first.floor], exponent))
            except (ArithmeticError, ValueError):
                continue  # an exponent whose floor is undefined adds nothing
        unit = _arithmetic(operator.pow, first.unit, values[0])
        own = max(sizes, key=_magnitude, default=0.0)
        if first.terms is None:
            return _Scale(unit, 0.0, None)
        return _Scale(unit, own, {node: own})

    def floor(self, left, right):
        """The floor of a comparison: the largest floor of the quantities among its operands, from the
        bindings alone, found once."""
        key = left, right
        found = self._floors.get(key)
        if found is None:
            operands = self.operands(key)
            contributors = [item for item in operands if item.terms is not None] or operands
            found = self._floors[key] = max(item.floor for item in contributors)
        return found

    def band_floor(self, left, right):
        return float(band_width(self.factor, self.floor(left, right), 0, 0))

    def band(self, left, right, a, b):
        return float(band_width(self.factor, self.floor(left, right), a, b))

    def band_interval(self, left, right, x, y):
        """The narrowest and the widest band of a comparison whose operands lie in the closed intervals
        x and y, rounded outward: the band grows with the operands' magnitudes."""
        floor = self.floor(left, right)

        def closest(interval):
            return max(interval[0], -interval[1], 0)

        low = math.nextafter(float(band_width(self.factor, floor, closest(x), closest(y))), 0)
        high = band_width(self.factor, floor, max(map(abs, x)), max(map(abs, y)))
        return low, math.nextafter(float(high), math.inf)

    def literal_value(self, node):
        """Evaluate each retained definition once, including its nonliteral subtrees."""
        known = self._values if expr.names(node) else self._constants
        cached = known.get(id(node))
        if cached is not None:
            return cached[1]

        from .literals import Literals, node_parts

        def parts(n):
            if isinstance(n, expr.Ref) and self.named is not None:
                if self._literal_reference is not None:
                    return 'literal', (), self._literal_reference(n.name)
                definition = self.definition(n.name)
                if isinstance(definition, expr.Node):
                    return 'pos', (definition,), None
            return node_parts(n)

        literals = Literals(
            parts, self.units.exact_scale if self.units is not None else None, self.factor, self.floor
        )
        return literals.value(node, known)

    def rounded_literal(self, node):
        """The once-rounded value when all selected operands are authored literals."""
        exact = self.literal_value(node) if self.named is not None or not expr.names(node) else None
        return float(exact) if isinstance(exact, Fraction) else None

    def literal_sum(self, node, rounded):
        """One decision per sum. A vector caller passes None to ask for the replacement alone."""
        replacement = self._rounded.get(node, _UNDECIDED)
        if replacement is None:
            return rounded  # the common case, a sum with a nonliteral operand
        if rounded is not None and (not isinstance(rounded, float) or not math.isfinite(rounded)):
            return rounded
        if replacement is _UNDECIDED:
            replacement = self._rounded[node] = self.rounded_literal(node)
        return rounded if replacement is None else replacement

    def literal_gap(self, left, right):
        """Exact gap and comparison band of two literal operands."""
        bound = bool(expr.names(left) or expr.names(right))
        if bound and self.named is None:
            return None
        cache = self._gaps if bound else self._constant_gaps
        key = left, right
        if key not in cache:
            a = self.literal_value(left)
            b = self.literal_value(right) if isinstance(a, Fraction) else None
            result = None
            if isinstance(b, Fraction):
                result = numeric_gap_band(self.factor, self.floor(left, right) if bound else 0, a, b)
            cache[key] = result
        return cache[key]

    def gap_band(self, left, right, a, b, gap=None):
        """The signed gap and band in the operands' units, even beyond float range."""
        if gap is None:
            exact = self.literal_gap(left, right)
            if exact is not None:
                return exact
        return numeric_gap_band(self.factor, self.floor(left, right), a, b, gap)

    def ordered(self, op, left, right, a, b):
        if (
            isinstance(a, (str, bool))
            or isinstance(b, (str, bool))
            or not (math.isfinite(a) and math.isfinite(b))
        ):
            return ORDER[op](a, b)
        return against(op, *self.gap_band(left, right, a, b))


def _union(found):
    """The values of a selection: each value of each of its sides, or None where the run gives one."""
    if any(values is None for values in found):
        return None
    return tuple(dict.fromkeys(value for values in found for value in values))
