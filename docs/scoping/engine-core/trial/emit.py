"""An expression of the language as generated Python.

`Writer` has ONE handler for each operation. A handler gives a `Term`, which says the same thing in three ways:

- the **text** of its value, for a function `value(V, b, S, c)`;
- its **row**, where the value is affine in what moves: the weight of each moving read, and the rest;
- its **jet** (`jets.py`), where it is not.

`V` is the list of the slots of a run and `b` the frame of the expression in it (the values of one occurrence).

**Held choices.** Without `held`, a comparison compares with its band. With `held`, each comparison of what moves
has a side in the list `S`, from the place `c`: -1 (the left operand is below), 0 (the two are equal within their
band, and stay so) or 1 (above). The text, the row and the jet are those of the branch that the sides choose, and
go on past the switch. So a step can go past a switch, and the walk of `guards.py` places it.

`Held` holds the functions of one definition for one choice of what moves. There are two uses:

- a **rate** also holds the side of each `min`, `max`, `abs` and `clip`, whose gap changes sign at a root;
- a **condition** (`banded`) reads those as jets, and needs the two operands of each comparison for the band.

**Ways.** A condition on a value that moves has a first instant or not by its whole truth value. So the writer keeps the
**way** of the place at which it is: 1 where the answer of the definition can rise with what is written there, -1 where
it can fall with it, and 2 or -2 where a number is between the two, which jumps. A `not` turns it over, and so do a
sign, the right side of a `>=` and the arms of a choice. What the core has no rule for counts as rising. `Held.ways`
gives the ways of the comparisons and of the reads.
"""

from __future__ import annotations

import math
from functools import lru_cache
from types import FunctionType

import numpy as np
from scipy.special import erf

from napkin.core import expr as X
from napkin.core.evaluation import value as folded

from . import jets, quiet
from .jets import INF


class NoValue(ArithmeticError):
    """An authored expression has no value. The arithmetic of an expression raises this or another `ArithmeticError`, and
    nothing else may be taken for it: any other error is a mistake of the core, and leaves the run as it is."""


class Missing:
    """The value of a formula that has none: each use of it raises `NoValue`."""

    def _none(self, *_):
        raise NoValue('a value that does not exist')

    __eq__ = __ne__ = __bool__ = __lt__ = __le__ = __gt__ = __ge__ = _none
    __add__ = __radd__ = __sub__ = __rsub__ = __mul__ = __rmul__ = __neg__ = __pos__ = __float__ = _none
    __truediv__ = __rtruediv__ = __pow__ = __rpow__ = __abs__ = _none
    __hash__ = None

    def __reduce__(self):
        return 'MISSING'


MISSING = Missing()
FAULTS = ArithmeticError  # what the arithmetic of an authored expression raises where it has no value


def within_domain(function):
    """A function of `math` that raises `NoValue` outside of its domain, where it raises a `ValueError`."""

    def found(*args):
        try:
            return function(*args)
        except ValueError:
            raise NoValue(f'{function.__name__}{args} has no value') from None

    return found


class Comparisons:
    """The comparisons of a run, with its factor: two numbers are equal where their gap is within the band, the
    largest of the width of their floor `w` and of the factor times the size of each."""

    def __init__(self, factor):
        F = self.factor = factor

        def side(a, b, w):
            """-1, 0 or 1: below, equal within the band, above. Two values that are no numbers are 0 or 1."""
            if a.__class__ is str or a.__class__ is bool:
                return 0 if a == b else 1
            d = a - b
            if d != d:
                raise NoValue('no number')
            return 0 if abs(d) <= max(w, F * abs(a), F * abs(b)) else 1 if d > 0 else -1

        def within(x, low, high, ends, w0, w1):
            if side(low, high, ends) > 0:
                raise NoValue('an interval whose ends are reversed')
            return side(x, low, w0) >= 0 and side(x, high, w1) <= 0

        def clip(x, low, high, w):
            if low > high:
                if side(low, high, w) > 0:
                    raise NoValue('a clip whose ends are reversed')
                return high + (low - high) / 2
            return min(max(x, low), high)

        self.names = {
            'side': side, 'within': within, 'clip': clip, 'MISSING': MISSING, 'FAULTS': FAULTS, 'INF': INF,
            'NAN': math.nan, 'exp': math.exp, 'expm1': math.expm1, 'erf': math.erf, 'ln': within_domain(math.log),
            'log1p': within_domain(math.log1p), 'sqrt': within_domain(math.sqrt), 'pow': within_domain(math.pow),
        }  # fmt: skip
        self.side = side

        def max_of(held, a, b, tie=max):
            """The larger of two values, whose side holds; at a tie the values say it. The operands are functions: the
            one that the side leaves out may have no value."""
            return a() if held > 0 else b() if held else tie(a(), b())

        def min_of(held, a, b, tie=min):
            """The smaller of two values: see `max_of`."""
            return b() if held > 0 else a() if held else tie(a(), b())

        self.names.update(max_of=max_of, min_of=min_of)
        self.functions = {}  # {(arguments, text, how): its function}
        arrays = {
            'max_of': lambda held, a, b: max_of(held, a, b, np.maximum),
            'min_of': lambda held, a, b: min_of(held, a, b, np.minimum),
            'exp': np.exp, 'expm1': np.expm1, 'ln': np.log, 'log1p': np.log1p, 'sqrt': np.sqrt, 'erf': erf,
            'pow': np.power,
            'float': lambda v: v if isinstance(v, np.ndarray) else float(v),
        }  # fmt: skip
        self.spaces = {
            'values': self.names, 'arrays': {**self.names, **arrays},
            'jets': {**self.names, **jets.OPERATIONS}, 'reaches': {**self.names, **quiet.OPERATIONS},
        }  # fmt: skip

    def compiled(self, args, text, slots=None, how='values'):
        """The function of a generated text: an expression, or the lines of a body that ends with a return. `slots` gives
        the name of each slot that it reads, and these names are its last arguments. So the same formula of the members of a
        template is compiled once, and each member has the slots of its own. `how` names the functions that it uses."""
        key = args, text, how, len(slots or ())
        found = self.functions.get(key)
        if found is None:
            args = ','.join((args, *(slots or {}).values()))
            text = f'def f({args}):{text}' if text[:1] == '\n' else f'f=lambda {args}: {text}'
            space = dict(self.spaces[how])
            exec(code(text), space)
            found = self.functions[key] = space['f']
        return FunctionType(found.__code__, found.__globals__, 'f', tuple(slots)) if slots else found


@lru_cache(4096)
def code(text):
    """The code of a generated text, which many runs of a process can use."""
    return compile(text, '<trial>', 'exec')


class Term:
    """What a handler gives: the text of the value; `row`, a pair ({read: text of its weight}, text of the rest)
    where the value is affine in what moves; else `jet`, the name of the jet. A yes/no that moves has a text
    alone. The reads are numbers in the order of `Writer.reads`. `form` says how a term with a jet is made of others:
    `('pick', the number of a test, one, other)`, `('sum', ((sign, term), ...))` or `('mul' or 'div', one, other)`."""

    __slots__ = ('form', 'jet', 'row', 'text')

    def __init__(self, text, row=None, jet=None):
        self.text, self.row, self.jet, self.form = text, row, jet, None

    @property
    def moves(self):
        return self.row is None or bool(self.row[0])


class Side:
    """One held choice: its operands, its gap, the width of its floor, and the condition under which it counts."""

    __slots__ = ('gap', 'operands', 'path', 'pick', 'way', 'width')

    def __init__(self, operands, gap, width, path, pick, way):
        self.operands, self.gap, self.width, self.path, self.pick, self.way = (
            operands,
            gap,
            width,
            path,
            pick,
            way,
        )


TESTS = {'ge': '>=0', 'gt': '>0', 'le': '<=0', 'lt': '<0', 'eq': '==0', 'ne': '!=0'}
OPEN = 'gt', 'lt', 'ne'  # the comparisons that begin to hold where the two values leave their band


def along(one, other):
    """The way of a place in a place (`Writer.way`)."""
    return max(-2, min(2, one * other))


SMOOTH = ('exp', 'expm1', 'ln', 'log1p', 'sqrt', 'erf')  # the functions of one number with one jet each


class Writer:
    """Writes one expression. `name(n)` gives the text that reads the name n, and `reads` the names that move
    (none: the text alone counts); `plain` are those that hold a text or a yes/no."""

    def __init__(self, units, comparisons, name, reads=(), held=False, banded=False, plain=()):
        self.units, self.comparisons, self.name = units, comparisons, name
        self.reads = {n: k for k, n in enumerate(reads)}
        self.held, self.banded, self.plain = held, banded, plain
        self.sides, self.path = {}, ()
        self.way, self.ways = 1, {}  # {(what, its number, its way): the condition under which it counts}
        self.kept, self.rows, self.row_of, self.lines, self.tests = [], [], {}, [], []

    # ---- help for the handlers

    def moving(self, node):
        """Whether an expression reads what moves."""
        return not self.reads.keys().isdisjoint(X.names(node))

    def still(self, text):
        """The term of a value that holds."""
        return Term(text, ({}, text))

    def curved(self, text, operation, *args):
        """A term with a new jet: the operation on the jets of `args` (terms, or texts as they are)."""
        name = f'j{len(self.lines)}'
        given = ','.join(self.jet(a) if isinstance(a, Term) else a for a in args)
        self.lines.append(f'{name}={operation}({given})')
        return Term(text, None, name)

    def jet(self, term):
        """The text of the jet of a term: a row becomes the place of its range among the inputs `L`."""
        if term.jet is not None:
            return term.jet
        if term.row is None:
            raise TypeError('a yes/no has no jet')
        weights, rest = term.row
        key = tuple(sorted(weights.items())), rest
        k = self.row_of.get(key)
        if k is None:
            k = self.row_of[key] = len(self.rows)
            self.rows.append((tuple(sorted(weights)), [weights[r] for r in sorted(weights)], rest))
        return f'L[{k}]'

    def once(self, text):
        """A name for the value of a long text that holds during a step, NaN where it has none."""
        if len(text) < 14:
            return text
        name = f'k{len(self.kept)}'
        self.kept.append((name, text))
        return name

    def under(self, test, node):
        """The term of a branch that counts where the text `test` is true."""
        kept, self.path = self.path, (*self.path, test)
        found = self.write(node)
        self.path = kept
        return found

    def turned(self, node, way):
        """The term of an operand that takes the way `way` in what reads it."""
        kept, self.way = self.way, along(self.way, way)
        found = self.write(node)
        self.way = kept
        return found

    def counts(self, what, k, way):
        """The comparison or the read number k counts here, with a way."""
        key = what, k, way
        self.ways[key] = self.path if self.ways.get(key, self.path) == self.path else ()

    def literal(self, node):
        """The value of an expression that reads no name, where a step holds sides; else None."""
        try:
            return folded(node, {}, self.units) if self.held and not X.names(node) else None
        except Exception:  # it has no value
            return None

    def width(self, a, b):
        """The text of the width of the floor of a comparison."""
        try:
            return repr(self.comparisons.factor * float(self.units.comparisons.floor(a, b)))
        except Exception:  # operands that are no numbers have no floor
            return '0.0'

    def held_side(self, a, b, pick, way=1):
        """The place of the side of two operands, of which one moves: one place for each pair of operands. The first
        takes the way `way`, and the second the other one."""
        key = a, b, pick
        found = self.sides.get(key)
        if found is None:
            left, right = self.turned(a, way), self.turned(b, way if pick else -way)
            gap = self.sum(((1, left), (-1, right)))
            k = len(self.sides)
            place = self.path, pick, along(self.way, way)
            self.sides[key] = found = k, Side((left, right), gap, self.width(a, b), *place)
        elif found[1].path != self.path or found[1].way != along(self.way, way):
            if found[1].path != self.path:
                found[1].path = ()  # it counts under two conditions, so always
            self.turned(a, way), self.turned(b, way if pick else -way)  # for what they count (`counts`)
        return found

    def picked(self, test, one, other):
        """The term `one` where the text `test`, which holds during a step, is true, else `other`."""
        text = f'({one.text} if {test} else {other.text})'
        if one.row is not None and other.row is not None:
            if one.row == other.row:
                return Term(text, one.row)
            (a, p), (b, q) = one.row, other.row
            weights = {r: f'({a.get(r, "0.0")} if {test} else {b.get(r, "0.0")})' for r in {**a, **b}}
            return Term(text, (weights, f'({p} if {test} else {q})'))
        if (one.row is None and one.jet is None) or (other.row is None and other.jet is None):
            return Term(text)
        self.tests.append(test)
        name = f'j{len(self.lines)}'
        self.lines.append(f'{name}={self.jet(one)} if T[{len(self.tests) - 1}] else {self.jet(other)}')
        found = Term(text, None, name)
        found.form = 'pick', len(self.tests) - 1, one, other
        return found

    def sum(self, parts):
        """The sum of signed terms: flat, so a long one has no deep nest of parentheses."""
        text = '(' + ''.join(('+' if s > 0 else '-') + t.text for s, t in parts) + ')'
        affine = [(s, t) for s, t in parts if t.row is not None]
        weights, rest = {}, []
        for s, t in affine:
            for r, w in t.row[0].items():
                weights.setdefault(r, []).append(('+' if s > 0 else '-') + w)
            if t.row[1] != '0.0':
                rest.append(('+' if s > 0 else '-') + t.row[1])
        weights = {
            r: w[0][1:] if len(w) == 1 and w[0][0] == '+' else f'({"".join(w)})' for r, w in weights.items()
        }
        row = weights, f'({"".join(rest)})' if rest else '0.0'
        if len(affine) == len(parts):
            return Term(text, row)
        found = Term(text, row)
        for s, t in parts:
            if t.row is None:
                found = self.curved(text, 'add' if s > 0 else 'sub', found, t)
        found.form = 'sum', tuple(parts)
        return found

    def scaled(self, term, factor, text, divide=False):
        """A term times (or over) a value that holds."""
        k, sign = self.once(factor), '/' if divide else '*'
        weights, rest = term.row
        if not divide:
            weights = {r: k if w == '1.0' else f'({w}*{k})' for r, w in weights.items()}
        else:
            weights = {r: f'({w}/{k})' for r, w in weights.items()}
        return Term(text, (weights, rest if rest == '0.0' else f'({rest}{sign}{k})'))

    # ---- the handlers

    def write(self, node):
        """The term of an expression."""
        if isinstance(node, X.Ref):
            text = self.name(node.name)
            k = self.reads.get(node.name)
            if k is not None:
                self.counts('read', k, self.way)
            return self.still(text) if k is None else Term(text, ({k: '1.0'}, '0.0'))
        if not X.names(node):
            return self.still(self.number(node))
        if isinstance(node, X.Unary):
            return getattr(self, f'on_{node.op}')(node)
        if isinstance(node, X.Binary):
            return getattr(self, f'on_{node.op}')(node)
        if isinstance(node, X.Compare):
            pairs = zip(node.ops, node.operands, node.operands[1:])
            return self.truth(' and '.join(self.order(*pair) for pair in pairs), node)
        if isinstance(node, X.BoolOp):
            return self.lazy(node.op, node.values, node)
        if isinstance(node, X.IfElse):
            return self.on_if(node)
        name = node.function
        return self.smooth(node) if name in SMOOTH else getattr(self, f'on_{name}')(node)

    def number(self, node):
        """The text of a value that reads no name; one that does not exist raises when it is read."""
        try:
            v = folded(node, {}, self.units)
        except Exception:
            return '(1/0)'
        if isinstance(v, (str, bool, int)):
            return f'({v!r})'
        v = float(v)
        return f'({v!r})' if abs(v) < INF else 'INF' if v > 0 else '(-INF)'

    def truth(self, text, node):
        """The term of a yes/no."""
        text = f'({text})'
        return Term(text) if self.moving(node) else self.still(text)

    def order(self, op, a, b):
        """The text of a comparison of two operands."""
        if self.held and (self.moving(a) or self.moving(b)) and not (self.texts(a) or self.texts(b)):
            k, _ = self.held_side(a, b, False, -2 if op in ('le', 'lt') else 2)
            self.counts('open' if op in OPEN else 'closed', k, self.way)
            return f'S[c+{k}]{TESTS[op]}'
        # Of a yes/no and a literal one, the comparison is the value or its `not`.
        one, other = (
            2 if not isinstance(v, bool) else 1 if v == (op == 'eq') else -1
            for v in map(self.literal, (b, a))
        )
        return f'side({self.turned(a, one).text},{self.turned(b, other).text},{self.width(a, b)}){TESTS[op]}'

    def texts(self, node):
        """Whether an expression gives a text or a yes/no by its form. A name that moves and holds one has no
        gap: such a comparison compares by value, and the name has the sides that can change it."""
        if isinstance(node, X.Const):
            return isinstance(node.value, (str, bool))
        if isinstance(node, X.IfElse):
            return self.texts(node.body) or self.texts(node.orelse)
        if isinstance(node, X.Ref):
            return node.name in self.plain
        if isinstance(node, X.Call):
            return node.function in ('any', 'all', 'within')
        return isinstance(node, (X.Compare, X.BoolOp)) or (isinstance(node, X.Unary) and node.op == 'not')

    def lazy(self, op, values, node):
        """`and` or `or`: a value counts where those before it do not decide."""
        parts, kept = [], self.path
        for v in values:
            text = self.write(v).text
            parts.append(text)
            self.path = (*self.path, text if op == 'and' else f'(not {text})')
        self.path = kept
        return self.truth(f' {op} '.join(parts), node)

    def on_not(self, node):
        return self.truth(f'not {self.turned(node.operand, -1).text}', node)

    def on_pos(self, node):
        return self.write(node.operand)

    def on_neg(self, node):
        return self.sum(((-1, self.turned(node.operand, -1)),))

    def on_add(self, node):
        """A sum or a difference of any length, from the left."""
        parts = []
        while isinstance(node, X.Binary) and node.op in ('add', 'sub'):
            sign = 1 if node.op == 'add' else -1
            parts.append((sign, self.turned(node.right, sign)))
            node = node.left
        return self.sum([(1, self.write(node)), *reversed(parts)])

    on_sub = on_add

    def on_sum(self, node):
        return self.sum([(1, self.write(a)) for a in node.args])

    def on_mul(self, node):
        one, other = (
            -1 if v is not None and v < 0 else 1 for v in map(self.literal, (node.right, node.left))
        )
        x, y = self.turned(node.left, one), self.turned(node.right, other)
        text = f'({x.text}*{y.text})'
        if not y.moves and x.row is not None:
            return self.scaled(x, y.text, text)
        if not x.moves and y.row is not None:
            return self.scaled(y, x.text, text)
        found = self.curved(text, 'mul', x, y)
        found.form = 'mul', x, y
        return found

    def on_div(self, node):
        under = self.literal(node.right)
        x, y = self.turned(node.left, -1 if under is not None and under < 0 else 1), self.write(node.right)
        text = f'({x.text}/{y.text})'
        if not y.moves and x.row is not None:
            return self.scaled(x, y.text, text, divide=True)
        found = self.curved(text, 'div', x, y)
        found.form = 'div', x, y
        return found

    def on_pow(self, node):
        x, n = self.write(node.left), self.write(node.right)
        text = f'pow(float({x.text}),{n.text})'
        if not x.moves and not n.moves:
            return self.still(text)
        if n.moves:
            return self.curved(text, 'powers', x, n)
        return self.curved(text, 'power', x, f'{self.jet(n)}[0]')

    def on_q(self, node):
        x, k = self.write(node.args[0]), repr(float(self.units.scale(node.args[1].value)))
        text = f'({x.text}*{k})'
        return self.scaled(x, k, text) if x.row is not None else self.curved(text, 'mul', x, self.still(k))

    def smooth(self, node):
        x = self.write(node.args[0])
        text = f'{node.function}({x.text})'
        return self.curved(text, node.function, x) if x.moves else self.still(text)

    def on_if(self, node):
        one, other = map(self.literal, (node.body, node.orelse))
        falls = one is not None and other is not None and not isinstance(one, str) and one < other
        test = self.turned(node.test, -1 if falls else 1).text
        return self.picked(test, self.under(test, node.body), self.under(f'(not {test})', node.orelse))

    def extreme(self, node, first, last, largest):
        """`max` (or `min`) of two operands."""
        function, operation = ('max', 'larger') if largest else ('min', 'smaller')
        if not self.held or not (self.moving(first) or self.moving(last)):
            x, y = self.write(first), self.write(last)
            text = f'{function}({x.text},{y.text})'
            if not x.moves and not y.moves:
                return self.still(text)
            return self.curved(text, operation, x, y)
        if self.banded:
            x, y = self.write(first), self.write(last)
            return self.curved(f'{function}({x.text},{y.text})', operation, x, y)
        side = f'S[c+{self.held_side(first, last, True)[0]}]'
        first, last = (
            self.under(f'({side}>=0)' if largest else f'({side}<=0)', first),
            self.under(f'({side}<=0)' if largest else f'({side}>=0)', last),
        )
        found = self.picked(f'({side}>0)', *((first, last) if largest else (last, first)))
        found.text = f'{function}_of({side},lambda:{first.text},lambda:{last.text})'
        return found

    def on_max(self, node, largest=True):
        args = node.args
        if len(args) == 1:
            return self.write(args[0])
        if not self.held or not self.moving(node):
            texts = [self.write(a).text for a in args]
            return self.still(f'{"max" if largest else "min"}({",".join(texts)})')
        first = args[0] if len(args) == 2 else X.call('max' if largest else 'min', args[:-1])
        return self.extreme(node, first, args[-1], largest)

    def on_min(self, node):
        return self.on_max(node, largest=False)

    def on_abs(self, node):
        if self.held and self.moving(node):
            return self.write(X.call('max', [node.args[0], X.unary('neg', node.args[0])]))
        return self.still(f'abs({self.write(node.args[0]).text})')

    def on_clip(self, node):
        x, low, high = node.args
        if self.held and self.moving(node):
            return self.write(X.call('min', [X.call('max', [x, low]), high]))
        texts = ','.join(self.write(a).text for a in node.args)
        return self.still(f'clip({texts},{self.width(low, high)})')

    def on_within(self, node):
        x, low, high = node.args
        if self.held and self.moving(node):
            return self.truth(f'{self.order("ge", x, low)} and {self.order("le", x, high)}', node)
        texts = ','.join(self.write(a).text for a in node.args)
        widths = f'{self.width(low, high)},{self.width(x, low)},{self.width(x, high)}'
        return self.truth(f'within({texts},{widths})', node)

    def on_any(self, node):
        return self.lazy('or', node.args, node)

    def on_all(self, node):
        return self.lazy('and', node.args, node)


class Held:
    """The functions of one definition while some of its reads move.

    `count` is the number of its sides. `value(V, b, S, c)` is the value on the held sides, and `text` its text.
    `gaps(V, b, S, c)` gives the gap of each side: None where the side does not count, NaN where an operand has no value.
    `forms(V, b, S, c)` gives what a step holds: the weights and the rest of each row, and the tests of the jets.
    `row_reads` gives the reads of each row, by their numbers. `jets(L, T)` gives the curved outputs from the jets
    of the rows. An output is `('row', k)`, `('jet', k, None)`, `('jet', k, form)` with the form of its term over
    outputs, or None for a yes/no.
    `out` is the output of the value; `side_out` of each side: its gap, and with `banded` its two operands."""

    def __init__(self, writer, node, tools, slots):
        term = writer.write(node)
        sides = [side for _, side in writer.sides.values()]
        self.ways, self.counted = writer.ways, None
        self.text, self.count, self.sides, self.sizes, self.tools = term.text, len(sides), sides, {}, tools
        self.slots = slots
        self.widths, self.array = [float(side.width) for side in sides], None
        self.value = tools.compiled('V,b,S,c', term.text, slots)
        gaps, places, seen = [], [], {}

        def output(term):
            if term.row is not None:
                return 'row', int(writer.jet(term)[2:-1])
            if term.jet is None:
                return None
            if term.jet in seen:
                return seen[term.jet]
            places.append(term.jet)
            k, form = len(places) - 1, None
            if term.form is not None and term.form[0] == 'sum':
                form = 'sum', tuple((sign, output(t)) for sign, t in term.form[1])
            elif term.form is not None:
                form = tuple(output(t) if isinstance(t, Term) else t for t in term.form)
            found = seen[term.jet] = 'jet', k, form
            return found

        self.out = output(term)
        self.side_out = [(output(s.gap), *(map(output, s.operands) if writer.banded else ())) for s in sides]
        for k, side in enumerate(sides):
            path = f' if {" and ".join(side.path)} else None' if side.path else ''
            gaps.append(f'\n  try: g[{k}]={side.gap.text}{path}\n  except FAULTS: g[{k}]=NAN')
        self.gaps = tools.compiled('V,b,S,c', f'\n  g=[None]*{len(sides)}{"".join(gaps)}\n  return g', slots)
        kept = ''.join(f'\n  try: {name}={text}\n  except FAULTS: {name}=NAN' for name, text in writer.kept)
        rows = ''.join(
            f'\n  try: R[{k}]=(({"".join(w + "," for w in weights)}),{rest})\n  except FAULTS: pass'
            for k, (_, weights, rest) in enumerate(writer.rows)
        )
        tests = ''.join(
            f'\n  try: T[{k}]=bool({t})\n  except FAULTS: pass' for k, t in enumerate(writer.tests)
        )
        self.row_reads = [reads for reads, _, _ in writer.rows]
        self.forms = tools.compiled(
            'V,b,S,c',
            f'{kept}\n  R=[None]*{len(writer.rows)}{rows}\n  T=[False]*{len(writer.tests)}{tests}\n  return R,T',
            slots,
        )
        self.curved = len(places)
        lines = ''.join(f'\n  {line}' for line in writer.lines)
        text = f'{lines}\n  return [{",".join(places)}]'
        self.jets = tools.compiled('L,T', text, how='jets')
        self.reaches = tools.compiled('L,T', text, how='reaches')

    tied = False  # an equal gap is a side of its own, or stays where it is

    def counting(self, V, b, S, c):
        """The ways (`Writer.ways`) of the comparisons and of the reads that count on the present sides."""
        if self.counted is None:
            text = ''.join(
                f'\n  try: g[{k}]={" and ".join(path) or True}\n  except FAULTS: pass'
                for k, path in enumerate(self.ways.values())
            )
            text = f'\n  g=[False]*{len(self.ways)}{text}\n  return g'
            self.counted = self.tools.compiled('V,b,S,c', text, self.slots)
        return [way for way, counts in zip(self.ways, self.counted(V, b, S, c)) if counts]

    def many(self, V, b, S, c):
        """The values at many states at once: each slot that moves holds an array. The branches are held, so the
        text of the value is right for arrays too."""
        if self.array is None:
            self.array = self.tools.compiled('V,b,S,c', self.text, self.slots, 'arrays')
        return self.array(V, b, S, c)

    def meets(self, j):
        """Whether the value is the same on both sides of gap j where it is zero, as at the tie of a `min`."""
        return self.sides[j].pick

    def loose(self, V, b, S, c, j):
        """The size of the operands of gap j where the value is the same on both of its sides, as at the tie of a
        `min`: a gap that stays far below it changes nothing. Else 0."""
        return abs(self.level(V, b, S, c, j)) if self.sides[j].pick else 0.0

    def level(self, V, b, S, c, j):
        """The first operand of gap j. On the surface of the gap, the second is equal to it."""
        if j not in self.sizes:
            self.sizes[j] = self.tools.compiled('V,b,S,c', self.sides[j].operands[0].text, self.slots)
        return self.sizes[j](V, b, S, c)

    def start(self, V, b, S, c):
        """The choices that the state alone decides: none. The component finds the sides."""

    def side_of(self, S, c):
        """The side on which each gap is held."""
        return S[c : c + self.count]

    def turn(self, S, c, j, side):
        """The choice j is on another side from now on."""
        S[c + j] = side

    def rests(self, j, k):
        """Whether a rest at gap k is one at gap j too."""
        return j == k

    def place(self, S, c, j):
        """(the place in S of what the gap j turns, the value there)."""
        return c + j, S[c + j]

    def sides_at(self, place, seen):
        """(the gap, its place in S, the values there below and above it) of a choice that came round again: `seen` holds
        (the gap that turned it, the value before that)."""
        return seen[0][0], place, -1, 1

    def outputs(self, sums, V, b, S, c, slots):
        """(the quantity of the value, or None; for each side the quantities of its gap and, with `banded`, of its
        operands) while the sides hold. `slots` are the reads that move."""
        return sums.outputs(self, *self.forms(V, b, S, c), slots)
