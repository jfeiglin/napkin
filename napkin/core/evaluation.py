"""The value of an expression: the function of one node.

The function is Python code that this module writes from the node (`expr`).

- A part that gives a value is checked when it is computed: a number must be finite and real. A
  comparison and an `and` / `or` give a yes/no, which is not checked.
- A choice computes only the branch that its test takes, and `and` / `or` stop at the term that
  decides. A name with no value fails when the code reaches it, and not before.
- `+x` is `x`. A call with a wrong number of arguments fails when the code reaches it.

`function(node)` reads each name from an environment, so one function serves every environment and every
registry of units.

What this module does with each operation is in `TABLE`, from the name of the operation to its
handler. `ops.handlers` checks the table when the module is read: an operation of the language with no
handler here is an error at import, and not a wrong value in a run.
"""

from __future__ import annotations

import math
from collections import OrderedDict
from threading import RLock

from . import expr, ops
from .comparisons import ORDER
from .errors import ExpressionError
from .units import unit_literal

# The number of nodes whose functions `function` keeps.
LIMIT = 65536
_FUNCTIONS = OrderedDict()  # node -> its function, the oldest first
_LOCK = RLock()


def _finite(result):
    if isinstance(result, complex) or (
        isinstance(result, (float, int)) and not isinstance(result, bool) and not math.isfinite(result)
    ):
        raise ExpressionError('Expression produced a nonfinite or non-real value')
    return result


def _missing(name):
    raise ExpressionError(f'Missing value for {name!r}')


class DomainError(ArithmeticError):
    """A number outside the domain of its function (`failure`): a failure of the arithmetic, as a
    division by zero is, so that no handler of a failure of the model takes a plain `ValueError`. Its
    own kind, because Python's message for it differs between versions."""


def _in_domain(function):
    """`function`, raising `DomainError` where Python raises a ValueError for its argument."""

    def call(value):
        try:
            return function(value)
        except ValueError:
            raise DomainError(function.__name__) from None

    return call


def _raise(message):
    raise ExpressionError(message)


def _power(left, right):
    if ops.exponent_too_large(right):
        raise ExpressionError(ops.EXPONENT_ERROR)
    return float(left) ** right


def _clip(comparisons, operands, value, low, high):
    """`clip(value, low, high)`: the value held inside the interval [low, high], whose ends `operands`
    are compared with their band (docs/language/numerics.md, "Intervals and bounds"). Ends inverted by
    more than their band fail by name; ends inverted inside it admit one point, their midpoint."""
    if low > high:
        if comparisons.ordered('gt', *operands, low, high):
            raise ExpressionError(f'clip lower bound exceeds upper bound: [{low!r}, {high!r}]')
        return high + (low - high) / 2
    return min(max(value, low), high)


def _within(comparisons, operands, value, low, high):
    """A closed membership, with its independently checked pair of ends."""
    x, lower, upper = operands
    if comparisons.ordered('gt', lower, upper, low, high):
        raise ExpressionError(f'{ops.REVERSED}: [{low!r}, {high!r}]')
    return comparisons.ordered('le', lower, x, low, value) and comparisons.ordered(
        'le', x, upper, value, high
    )


def _sum(values):
    """The members of a list added from the left in their order: the value of `a + b + c`, bit for
    bit. Each sum of two passes the check that the sum of two values passes."""
    total = values[0]
    for value in values[1:]:
        total = total + value
        if not passes(total):
            _finite(total)
    return total


# The names that the written code reads.
RUNTIME = {
    '_finite': _finite,
    '_missing': _missing,
    '_raise': _raise,
    '_power': _power,
    '_clip': _clip,
    '_within': _within,
    '_sum': _sum,
    'min': min,
    'max': max,
    'abs': abs,
    'exp': math.exp,
    'expm1': math.expm1,
    'ln': _in_domain(math.log),
    'log1p': _in_domain(math.log1p),
    'sqrt': _in_domain(math.sqrt),
    'erf': math.erf,
    '_float': float,
    '_int': int,
    '_bool': bool,
    '_str': str,
    'bool': bool,
    '__builtins__': {},
}


def passes(value):
    """Whether a value passes the check that the code gives every value: a finite float, an int, a
    bool or a text."""
    kind = value.__class__
    if kind is float:
        return value - value == 0
    return kind is int or kind is bool or kind is str


def from_environment(name):
    """The code that reads a name from the environment `E`; its value is not checked yet."""
    return _environment_read(repr(name))


def _environment_read(key):
    return f'(E[{key}] if {key} in E else _missing({key}))'


class _Writer:
    """The code of one node: `code(part)` gives the code of a part, with its checks. `read(name)` gives
    the code that reads a name, whose value is not checked yet. `operands` gets the nodes that the code
    gives to the registry when it runs (`_operands[k]`): the sides of a comparison, a sum, a unit
    literal."""

    def __init__(self, read, operands):
        self.read, self.operands = read, operands
        self.count = 0  # the values that have a name in the code
        self.parts = {}  # the parts of a deep node that have code of their own (`split`): part -> its call

    def split(self, node):
        """The lines that come before the code of a node, for a node that is deeper than `SPLIT`.

        Python reads no code with more than 200 brackets one inside the other, and the code of one
        checked operation has some of them: the code of a chain of many operations (a sum that a
        flat structure writes member by member) is deeper than that. So each of `_parts(node)` gets
        a line of its own, `_pN = lambda: <its code>`, and `code` then writes the call `_pN()` where
        it would write the code of the part. The part is computed where it was, when it was, and
        only when the code reaches it (a choice, `and` and `or` leave out what they do not need):
        the values, their order and each failure are those of the code in one piece."""
        lines = []
        if expr.height(node) <= SPLIT:
            return lines
        for part in _parts(node):
            code = self.code(part)
            call = f'_p{len(lines) + 1}'
            lines.append(f'{call} = lambda: {code}')
            self.parts[part] = f'{call}()'
        return lines

    def checked(self, code):
        self.count += 1
        v, c = f'_v{self.count}', f'_c{self.count}'
        return (
            f'({v} if (({c} := ({v} := {code}).__class__) is _float and {v} - {v} == 0)'
            f' or {c} is _int or {c} is _bool or {c} is _str else _finite({v}))'
        )

    def code(self, node):
        found = self.parts.get(node)
        if found is not None:
            return found
        if isinstance(node, expr.Ref):
            return self.checked(self.read(node.name))
        if isinstance(node, expr.Const):
            return self.checked(repr(node.value))
        if isinstance(node, expr.Call):
            handler = TABLE.get(node.function)
            if handler is None:
                return "_raise('Unsupported function or keyword arguments')"
            if not ops.arity_holds(ops.OPERATIONS[node.function], len(node.args)):
                return f'_raise({f"Invalid argument count for {node.function}"!r})'
            return handler(self, node)
        code = TABLE[ops.operation_of(node)](self, node)
        if isinstance(node, expr.Binary) and node.op in ('add', 'sub'):
            index = len(self.operands)
            self.operands.append(node)
            return f'R.comparisons.literal_sum(_operands[{index}], {code})'
        return code


# ---- the handlers: the code of each operation -----------------------------------------------------------


def _on(template):
    """The handler of an operation on one value or on two: `template` with the code of each."""
    return lambda writer, node: writer.checked(template.format(*map(writer.code, node.children)))


def _call(template):
    """The handler of a function: `template` with the code of its arguments, in their order."""
    return lambda writer, node: writer.checked(template.format(', '.join(map(writer.code, node.args))))


def _chain(writer, node):
    """Short-circuit the comparison chain; its middle operands are each read once."""
    left, *others = map(writer.code, node.operands)
    offset = len(writer.operands)
    writer.operands.extend(node.operands)
    parts = []
    for i, (op, source) in enumerate(zip(node.ops, others)):
        middle = f'_middle{offset + i + 1}'
        right = f'({middle} := {source})' if i + 1 < len(node.ops) else source
        parts.append(
            f'R.comparisons.ordered({op!r}, _operands[{offset + i}], _operands[{offset + i + 1}], {left}, {right})'
        )
        left = middle
    return '(' + ' and '.join(parts) + ')'


def _membership(writer, node):
    """`within(x, lo, hi)`: a yes/no, which is not checked. Each of its three values is read once."""
    parts = ', '.join(map(writer.code, node.args))
    offset = len(writer.operands)
    writer.operands.append(node.args)
    return f'_within(R.comparisons, _operands[{offset}], {parts})'


def _clipped(writer, node):
    """`clip(x, lo, hi)`: its ends are compared with their band (`_clip`), so it reads the operands of its
    ends, as a membership does."""
    parts = ', '.join(map(writer.code, node.args))
    offset = len(writer.operands)
    writer.operands.append(node.args[1:])
    return writer.checked(f'_clip(R.comparisons, _operands[{offset}], {parts})')


def _lazy(op):
    """The handler of `and` or of `or` (`op`): Python's own, which stops at the term that decides."""

    def handler(writer, node):
        terms = (f'bool({writer.code(term)})' for term in node.values)
        return '(' + f' {op} '.join(terms) + ')'

    return handler


def _choice(writer, node):
    body, test, orelse = map(writer.code, (node.body, node.test, node.orelse))
    return writer.checked(f'({body} if {test} else {orelse})')


def _listed(many):
    """The handler of a function over the members of a list: one member is that member, as the
    lowering writes a list of one; more go to `many`."""

    def handler(writer, node):
        if len(node.args) == 1:
            return writer.code(node.args[0])
        return many(writer, node)

    return handler


def _terms(op):
    """`any` or `all` of two members or more: the `or` or the `and` of them."""
    return lambda writer, node: TABLE[op](writer, expr.boolean(op, node.args))


def _quantity(writer, node):
    """The handler of a quantity `q(number, unit)`. Every registry can run the function of a node, so
    the code of a unit literal (`units.unit_literal`: `0.1 cup`, `-2 L`, or a fraction of a cup, the
    quotient of two whole numbers) does not hold its converted number. It reads the number of the
    literal from the table of the registry of each evaluation (`UnitRegistry.converted`), by the node
    of the literal. Where the table does not have it, the code computes the number, with its checks,
    and the registry converts it and keeps it (`UnitRegistry.literal`): so a registry converts a
    literal one time. Any other quantity is converted at each evaluation. A number that fails, fails
    where the code computes it, and the table keeps nothing of it."""
    if not unit_literal(node):
        return _call('R.normalize({})')(writer, node)
    number = writer.code(node.args[0])
    index = len(writer.operands)
    writer.operands.append(node)
    writer.count += 1
    kept = f'_k{writer.count}'
    return writer.checked(
        f'({kept} if ({kept} := R.converted.get(_operands[{index}])) is not None'
        f' else R.literal(_operands[{index}], {number}))'
    )


# The functions of one number, each with its entry of `RUNTIME`.
OF_ONE = ('abs', 'sqrt', 'exp', 'expm1', 'ln', 'log1p', 'erf')

TABLE = ops.handlers(
    'the value of an expression',
    {
        'neg': _on('(-{})'),
        'pos': _on('{}'),
        'not': _on('(not {})'),
        'and': _lazy('and'),
        'or': _lazy('or'),
        **dict.fromkeys(ORDER, _chain),
        'if': _choice,
        'add': _on('({} + {})'),
        'sub': _on('({} - {})'),
        'mul': _on('({} * {})'),
        'div': _on('({} / {})'),
        'pow': _on('_power({}, {})'),
        'min': _call('min(({},))'),
        'max': _call('max(({},))'),
        'sum': _listed(_call('_sum(({},))')),
        'any': _listed(_terms('or')),
        'all': _listed(_terms('and')),
        'clip': _clipped,
        'within': _membership,
        **{name: _call(name + '({})') for name in OF_ONE},
        'q': _quantity,
    },
)


# ---- the function of one node ---------------------------------------------------------------------------


# The number of operations, one inside the other, in the code of one part (`_Writer.split`). The
# code of one operation has at most 6 brackets of its own (a checked `min`), and Python reads 200.
SPLIT = 24


def _parts(node):
    """The parts of a deep node that get code of their own, each after the parts under it. A part
    is cut where the code under it, down to the cuts below, has `SPLIT` operations one inside the
    other: so the code of each part, and that of the node, has no more than `SPLIT`, whatever the
    form of the tree. The node can be the last of them. It goes down with a list and not with
    calls."""
    levels, cut, pending = {}, [], [node]
    while pending:
        part = pending[-1]
        if part in levels:
            pending.pop()
            continue
        if expr.height(part) < SPLIT:
            levels[part] = expr.height(part)  # nothing is cut under it
            continue
        waiting = [child for child in part.children if child not in levels]
        if waiting:
            pending += waiting
            continue
        pending.pop()
        level = 1 + max((levels[child] for child in part.children), default=0)
        if level >= SPLIT:
            cut.append(part)
            level = 0
        levels[part] = level
    return cut


def function_text(node, *, operands=None, read=from_environment):
    """The Python text of `function(node)`: an expression, or, for a node that is deeper than
    `SPLIT`, the definition of the function `_function` (`_Writer.split`)."""
    writer = _Writer(read, [] if operands is None else operands)
    lines = writer.split(node)
    code = writer.code(node)
    if not lines:
        return f'lambda E, R: {code}'
    return '\n'.join(['def _function(E, R):', *(f'    {line}' for line in lines), f'    return {code}'])


# The number of texts whose code is kept. Rows with the same operations write one text: it holds no
# environment, registry, name of a row or operand of a comparison.
CODES = 256
_CODE = OrderedDict()  # text -> its code, the oldest first


def _compiled(text):
    """The code of a text of `function`, which asks for it under the lock."""
    found = _CODE.get(text)
    if found is not None:
        _CODE.move_to_end(text)
        return found
    found = _CODE[text] = compile(text, '<expression>', 'exec')
    while len(_CODE) > CODES:
        _CODE.popitem(last=False)
    return found


def function(node):
    """`f(E, R)`: the value of a node in the environment `E` (name → value), with the registry of units
    `R` for its quantities. The functions of the last `LIMIT` nodes that were made are kept. A kept
    function is read from the table as it is, with no lock and no change of its place: the table
    gives a whole entry or none. One is made under the lock, and the oldest goes when the table is
    full, also where it is in use (it is made again when it is asked again). The table keeps its
    order in a list of its own (`OrderedDict`), so the oldest goes in a constant time. A plain dict
    finds its first entry by a walk over each entry that it dropped since it last grew."""
    found = _FUNCTIONS.get(node)
    if found is not None:
        return found
    with _LOCK:
        found = _FUNCTIONS.get(node)  # another thread made it while this one waited
        if found is not None:
            return found
        # Rows with the same operations can share code. Close over this row's concrete
        # names and comparison operands; each call still reads its own environment and registry.
        operands, names = [], {}

        def bind(name):
            slot = names.setdefault(name, f'_name{len(names)}')
            return _environment_read(slot)

        text = function_text(node, operands=operands, read=bind)
        parameters = ', '.join(('_operands', *names.values()))
        if text.startswith('lambda'):
            body = f'    return {text}'
        else:
            body = '\n'.join('    ' + line for line in text.splitlines()) + '\n    return _function'
        text = f'def _bind({parameters}):\n{body}'
        scope = {}
        exec(_compiled(text), RUNTIME, scope)
        found = scope['_bind'](operands, *names)
        _FUNCTIONS[node] = found
        while len(_FUNCTIONS) > LIMIT:
            _FUNCTIONS.popitem(last=False)
        return found


def value(node, environment, registry):
    """The value of a node in an environment."""
    return function(node)(environment, registry)


# The failures of Python's arithmetic that the value of an expression can meet.
ARITHMETIC = (ValueError, OverflowError, ZeroDivisionError, DomainError, TypeError, KeyError)


def failure(exc):
    """A failure of Python's arithmetic in the language's words (spec: "Execution errors fail the run
    with the expression"): a division by zero, a number outside the domain of its function (`ln` of
    zero, `sqrt` of a negative number), a number too large to hold, values of kinds that an
    operation does not take, a name with no value."""
    if isinstance(exc, ZeroDivisionError):
        return 'a division by zero'
    if isinstance(exc, OverflowError):
        return 'a number too large to hold'
    if isinstance(exc, KeyError):
        return f'{exc.args[0] if exc.args else "a name"} has no value'
    if isinstance(exc, TypeError):
        return 'values of kinds that its operation does not take'
    if isinstance(exc, DomainError):
        return 'a number outside the domain of its function'
    return str(exc)


def checked_value(node, environment, registry):
    """The value of a node in an environment; each failure is an ExpressionError that names the
    expression as the model writes it (`expr.notation`) and the failure in the language's words
    (`failure`)."""
    try:
        return function(node)(environment, registry)
    except ExpressionError:
        raise
    except ARITHMETIC as exc:
        raise ExpressionError(f'`{expr.notation(node)}`: {failure(exc)}') from exc
