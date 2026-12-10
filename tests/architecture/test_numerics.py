"""The tolerances and the numerical limits of the engine have one home: `napkin/engine/numerics.py`.

The settings of a run are `program.config.Numerics`, and the factor of its comparison band is
`Numerics.comparison_factor`: nothing else computes max(rtol, atol_factor). A record keeps the settings
of its run (`Manifest.numerics`), and its reader works under them. Every other number that a
numerical method of the engine reads is a constant of numerics.py, with a name that tells what it is
for and a line of text. The tests here fail when a module of the engine other than numerics.py defines
a number at module level that `ELSEWHERE` does not give with its reason, when a number of numerics.py
has no line of text or no reader, when a module other than config.py computes the comparison
factor, when a reader fits by other settings than its run's, and when a module reads the amount
tolerance of a run (`Run.amount_tolerance`) as a band.

A number at module level is a numeric literal, arithmetic of numbers, a value of the float type
(`np.finfo(float).eps`, `sys.float_info.epsilon`), a mathematical constant (`math.pi`, `math.inf`), a
call of `float`, `int`, `Fraction`, `Decimal`, `sqrt`, `log`, `exp` or `ulp` on numbers, a name of
another number (also one that the module imports), or a tuple of numbers, assigned to a name.

The same holds everywhere else in a module of the engine: in a function, a lambda and a class, and at
module level outside those assignments (in a dict, a call, a condition). The rule reads the values, not
the text: it computes each constant expression (`_Constants`) with the names of the module as they are
at run time, also through an import, an attribute and a name that a function binds one time. A
constant expression whose value is a number that is no integer is one of the plain numbers of
arithmetic (0, 1/2, 1, 2, with either sign, `PLAIN`), infinite, a read of a number by its name (a name,
or an attribute of a module or a class, alone or with one plain number added, taken away, multiplied or
divided), or a number of a formula of mathematics that `MATHEMATICS` gives with its reason and with the
times that it is written there; every other one is a tolerance or a limit, and has its name in
numerics.py. So `10 ** -9`, `float('1e-9')`, `100 * EPSILON`, `size * 100 * EPSILON` and
`np.finfo(float).tiny` each need a name. An integer other than 0, 1 and 2 is outside the rule as a count
or an index, but not where it bounds or scales a value that the module computes: a side of a comparison
with a value that is no count of a container (`len`), and a factor of a product or the divisor of a
quotient (a quotient by an integer is a product by a number that is no integer). There it is a limit or
a tolerance, with its name in numerics.py, or a number of a formula of mathematics (`MATHEMATICS`). So
`degree <= 47`, `allowed / 16` and `step * 1000` each need a name. An integer argument of a routine of
scipy or of the polynomials of numpy is a setting of the method (an iteration limit, the points of a rule
of quadrature), and needs a name too. The roundoff of a float is `numerics.EPSILON`: no other module computes a value that
is the roundoff at 1 or below 1 from no name of a number (`math.ulp(1.0)`, `info.eps`, `2.0 ** -52`).
"""

import ast
import builtins
import importlib
import math
import numbers
import operator
import types
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import numpy as np

from napkin.engine.numerics import EPSILON
from napkin.model.compile import compile_text
from napkin.program.config import Configuration, Numerics, Request

ROOT = Path(__file__).resolve().parents[2]
ENGINE = ROOT / 'napkin' / 'engine'
HOME = ENGINE / 'numerics.py'
UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}

# The numbers that modules of the engine other than numerics.py define, and why each is not a
# tolerance or a numerical limit. A new number of the engine goes in numerics.py, or in this list with
# its reason.
CODE = 'a code, not a quantity'
ELSEWHERE = {
    'napkin.engine.continuous.kernels._PADE': 'the coefficients of the [13/13] Pade approximant of exp',
    'napkin.engine.continuous.kernels._THETA': 'the largest norm for which that approximant holds (Higham)',
    'napkin.engine.estimators.CONFIDENCE': 'the confidence of an interval where the caller chooses none',
    'napkin.engine.expectations.PERCENTILES': 'the percentiles that a summary shows',
    'napkin.engine.solve.kept.DUAL_SIMPLEX': CODE + ': an option value of HiGHS',
    'napkin.engine.solve.kept.PRIMAL_SIMPLEX': CODE + ': an option value of HiGHS',
    'napkin.engine.solve.problem.INF': 'infinity: the bound of an unknown with no bound',
    'napkin.engine.solve.problem.INTERNAL': CODE + ': the kind of an unknown',
    'napkin.engine.solve.problem.FLOW': CODE + ': the kind of an unknown',
    'napkin.engine.solve.problem.OTHER': CODE + ': the kind of an unknown',
    'napkin.engine.solve.problem.KINDS': CODE + ': the kinds of an unknown',
    'napkin.engine.study.CHUNKS': 'how a pool splits a study among its processes; no number changes',
    'napkin.engine.surfaces.PART_SIZE': 'speed alone: a part read by its name or written out has one value',
    'napkin.engine.timeline.chance._HALF_LOG_TAU': 'a constant of the normal density: log(2 pi) / 2',
    'napkin.engine.timeline.network.OUT': CODE + ': a side of a store',
    'napkin.engine.timeline.network.IN': CODE + ': a side of a store',
    'napkin.engine.timeline.network.DIRECTED': CODE + ': the kind of a flow',
    'napkin.engine.timeline.network.ROUTE': CODE + ': the kind of a flow',
    'napkin.engine.timeline.network.LEGS': CODE + ': the kind of a flow',
    'napkin.engine.timeline.network.DIRECT': CODE + ': the role of a connection',
    'napkin.engine.timeline.network.FORWARD': CODE + ': the role of a connection',
    'napkin.engine.timeline.network.BACKWARD': CODE + ': the role of a connection',
    'napkin.engine.timeline.network.LEG': CODE + ': the role of a connection',
    'napkin.engine.timeline.trees.REBUILD_SHARE': 'speed alone: either way of a change gives the same tree',
}

# The numbers that the engine may write with no name: the plain numbers of arithmetic, with either sign.
PLAIN = {0.0, 0.5, 1.0, 2.0}
# The other numbers that the engine writes outside numerics.py, which are numbers of a formula of
# mathematics and no tolerance: (module, qualified name of the function or class, expression) ->
# (how many times it is written there, the formula). A new number goes in numerics.py, or in this list
# with its formula.
MATHEMATICS = {
    ('napkin.engine.continuous.loop', 'next_limit', '0.25'): (
        1,
        'a fourth root: the difference of a step grows as the fourth power of its length',
    ),
    ('napkin.engine.timeline.chance', 'described', 'math.sqrt(12.0)'): (
        1,
        'the variance of a uniform distribution is the square of its width over 12',
    ),
    ('napkin.engine.solve.distance', '_Dual.solve', '10.0'): (
        1,
        'the base of a power of ten: the regularization follows the decimal order of the residual',
    ),
    ('napkin.engine.continuous.scipy_adapter', '', '(4 - 6 ** 0.5) / 10'): (
        1,
        'the first node of a step of Radau IIA of order 5, (4 - sqrt 6) / 10',
    ),
    ('napkin.engine.continuous.scipy_adapter', '', '(4 + 6 ** 0.5) / 10'): (
        1,
        'the second node of a step of Radau IIA of order 5, (4 + sqrt 6) / 10',
    ),
    ('napkin.engine.continuous.transfers', '', '1 / 3'): (
        1,
        'the integral of x squared from 0 to 1, a moment of the quadrature weights on the nodes of Radau',
    ),
    ('napkin.engine.continuous.transfers', 'radau_amount', '3'): (
        1,
        'the integral of x squared from 0 to x is x cubed over 3: the amount of a quadratic rate',
    ),
    ('napkin.engine.continuous.dense', 'of_step.piece', '3'): (
        4,
        'the derivatives of a cubic: 3 p3 x^2 and 3 p3 x of the first and the second, 3 |c3| of their bound, '
        'and 3 m^2 of the bound of the change of x^3',
    ),
    ('napkin.engine.continuous.dense', '_integrals', '6'): (
        2,
        'the terms x^2 / 3! and x / 3! of the series of exp',
    ),
    ('napkin.engine.continuous.dense', '_integrals', '24'): (
        1,
        'the term x^2 / 4! of the series of the integral',
    ),
    ('napkin.engine.continuous.dense', '_integrals', '20'): (
        1,
        'a bound of the rest |x|^3 e^|x| / 24 of the series of exp: e^|x| < 24/20 where the series is used',
    ),
    ('napkin.engine.continuous.dense', '_integrals', '100'): (
        1,
        'a bound of the rest |x|^3 e^|x| / 120 of the series of the integral: e^|x| < 120/100 there',
    ),
    ('napkin.engine.continuous.rate_guard', 'RateGuard._bounds', '6'): (
        1,
        'the Lebesgue constant of the three nodes of Radau on [0, 1], below 5, plus one: a bound of the roundoff',
    ),
    ('napkin.engine.continuous.rate_guard', 'RateGuard._whole', '6'): (
        1,
        'the Lebesgue constant of the three nodes of Radau on [0, 1], below 5, plus one: a bound of the roundoff',
    ),
    ('napkin.engine.continuous.rate_guard', 'RateGuard._whole', '3'): (
        1,
        'that bound, (1 + 5) times the half of the range of the rate: 3 times the range',
    ),
    ('napkin.engine.continuous.rate_guard', 'RateGuard._whole', '60'): (
        1,
        'the remainder of the interpolation on three nodes: the largest |(x-c1)(x-c2)(x-1)| (1/10) over 3!',
    ),
    ('napkin.engine.expectations', 'quantile', '100'): (1, 'a fraction as a percent, which numpy reads'),
    ('napkin.engine.locate', '_turns', '3'): (
        2,
        'the derivative of a cubic, 3 a t^2 + 2 b t + c, and its discriminant b^2 - 3 a c',
    ),
    ('napkin.engine.locate', '_turn_sign', '3'): (
        1,
        'the discriminant b^2 - 3 a c of the derivative of a cubic',
    ),
    ('napkin.engine.locate', '_turn_sign', '4'): (
        3,
        'the value of a quadratic at its vertex, d - c^2 / (4 b), and the squares of (B +- 2 D^1.5) compared',
    ),
    ('napkin.engine.locate', '_turn_sign', '27'): (
        1,
        'the value of a cubic at a root of its derivative: (B ...) / (27 a^2)',
    ),
    ('napkin.engine.locate', '_turn_sign', '9'): (1, 'B = 27 a^2 d - 9 a b c + 2 b^3 of that value'),
    ('napkin.engine.sampling', 'SamplingSettings.__post_init__', '2 ** 63'): (
        1,
        'the range of a seed: a whole number of 64 bits with a sign',
    ),
    ('napkin.engine.sharing', 'Limits.name', '3'): (
        2,
        'an index: each connection has three limits (its capacity, its request and its floor) before the ends',
    ),
    ('napkin.engine.surfaces', 'leaving', '6'): (1, 'the weights 1/6 of the classical Runge-Kutta step'),
    ('napkin.engine.surfaces', 'difference', '4'): (
        2,
        'the one-sided difference of the second order: (4 (g1 - g0) - (g2 - g0)) / 2h',
    ),
    ('napkin.engine.timeline.chance', 'uniform', '2 ** 65'): (
        1,
        'the middle (2k + 1) / 2^65 of the k-th of the 2^64 equal parts of (0, 1)',
    ),
    ('napkin.engine.timeline.chance', 'described', '3'): (
        1,
        'the mean of a triangular distribution: (a + c + b) / 3',
    ),
    ('napkin.engine.timeline.chance', 'described', '36'): (
        1,
        'the variance of a triangular distribution: ((b - a)^2 + (c - a)^2 + (b - c)^2) / 36',
    ),
    ('napkin.engine.timeline.record', '', '3'): (
        1,
        'the degree of the cubic through the start of a step and its three nodes',
    ),
}

CALLS = {'float', 'int', 'Fraction', 'Decimal', 'sqrt', 'log', 'exp', 'ulp'}
CONSTANTS = {'math.pi', 'math.e', 'math.tau', 'math.inf', 'np.pi', 'np.e', 'np.inf'}

# The functions that still test a value at a bound with the amount tolerance of a run, and the band
# that each goes onto. An entry leaves the list once its function reads the amount tolerance no more.
AMOUNT_BANDS = {}


def _module(path):
    parts = path.relative_to(ROOT).with_suffix('').parts
    return '.'.join(parts[:-1] if parts[-1] == '__init__' else parts)


def _imports(path, tree):
    """Each name that a module imports from another module: {local name: (module, name)}."""
    package = _module(path).split('.')
    if path.name != '__init__.py':
        package = package[:-1]
    found = {}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            base = package[: len(package) - node.level + 1] if node.level else []
            source = '.'.join([*base, *([node.module] if node.module else [])])
            for alias in node.names:
                found[alias.asname or alias.name] = (source, alias.name)
    return found


def _assignments(tree):
    """(line, name, value) of each assignment at module level; a tuple of names takes a tuple of values."""
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        else:
            continue
        for target in targets:
            if isinstance(target, ast.Name):
                yield node, target.id, value
            elif isinstance(target, ast.Tuple) and isinstance(value, ast.Tuple):
                for name, each in zip(target.elts, value.elts):
                    if isinstance(name, ast.Name):
                        yield node, name.id, each


def _number(node, names):
    """Whether an expression is a number (see the module); `names` are the names of numbers."""
    if isinstance(node, ast.Constant):
        return isinstance(node.value, int | float | complex) and not isinstance(node.value, bool)
    if isinstance(node, ast.UnaryOp):
        return _number(node.operand, names)
    if isinstance(node, ast.BinOp):
        return _number(node.left, names) and _number(node.right, names)
    if isinstance(node, ast.Tuple | ast.List):
        return bool(node.elts) and all(_number(each, names) for each in node.elts)
    if isinstance(node, ast.Name):
        return node.id in names
    if isinstance(node, ast.Attribute):
        text = ast.unparse(node)
        return text in CONSTANTS or text.startswith(('np.finfo(', 'numpy.finfo(', 'sys.float_info.'))
    if isinstance(node, ast.Call) and not node.keywords:
        called = getattr(node.func, 'id', getattr(node.func, 'attr', None))
        return called in CALLS and all(_number(each, names) for each in node.args)
    return False


def _numbers(texts=None):
    """{module: {name: line}} of the numbers that each module of the engine (or of `texts`, {path:
    source}) defines at module level. A name of a number that another module defines counts, so an alias
    of a number is a number too."""
    if texts is None:
        texts = {path: path.read_text() for path in sorted(ENGINE.rglob('*.py'))}
    sources = {}
    for path, text in texts.items():
        tree = ast.parse(text, str(path))
        sources[_module(path)] = (tree, _imports(path, tree))
    found = {module: {} for module in sources}
    changed = True
    while changed:
        changed = False
        for module, (tree, imports) in sources.items():
            names = set(found[module]) | {
                local for local, (source, name) in imports.items() if name in found.get(source, ())
            }
            for node, name, value in _assignments(tree):
                if name not in found[module] and _number(value, names):
                    found[module][name] = node.lineno
                    names.add(name)
                    changed = True
    return found


def test_the_engine_defines_its_numbers_in_numerics():
    found = {
        f'{module}.{name}'
        for module, names in _numbers().items()
        if module != 'napkin.engine.numerics'
        for name in names
    }
    assert sorted(found - set(ELSEWHERE)) == []
    assert sorted(set(ELSEWHERE) - found) == []  # a name that is gone leaves the list too


_NOT = object()  # the value of an expression that is no constant
_ARITHMETIC = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_SIGNS = {ast.USub: operator.neg, ast.UAdd: operator.pos}
_SCOPES = ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda | ast.ClassDef
_BUILTINS = (float, int, complex, abs, min, max, pow, round, Fraction, Decimal)


def _number_value(value):
    return isinstance(value, numbers.Number) and not isinstance(value, bool)


def _integer(value):
    return isinstance(value, numbers.Integral) or (isinstance(value, Fraction) and value.denominator == 1)


def _plain(value):
    """Whether a number is plain (`PLAIN`, with either sign), infinite or not a number."""
    try:
        size = abs(float(value))
    except (TypeError, ValueError, OverflowError):
        return False
    return not math.isfinite(size) or size in PLAIN


def _pure(function):
    """Whether a call of `function` on constants gives a constant: a builtin of arithmetic, a function
    of the math module, a ufunc, a number type of numpy, `np.finfo`, or a method of the float type."""
    if any(function is each for each in _BUILTINS) or isinstance(function, np.ufunc):
        return True
    if isinstance(function, type):
        return issubclass(function, np.generic | np.finfo)
    owner = getattr(function, '__self__', None)
    return getattr(function, '__module__', None) == 'math' or owner is float or owner is int


def _library(function):
    """Whether `function` is a routine of scipy or of the polynomials of numpy (a rule of quadrature, a
    basis of a fit), whose integer settings are those of a numerical method."""
    module = getattr(function, '__module__', None)
    return (
        function is not _NOT and isinstance(module, str) and module.startswith(('scipy.', 'numpy.polynomial'))
    )


class _Constants:
    """The values of the constant expressions of a module whose names are `scope` (its globals at run
    time): numbers, arithmetic of them, calls of pure functions (`_pure`) on them, and reads of names and
    attributes, also of a name that a function binds one time to a constant."""

    def __init__(self, scope):
        self.scope = scope
        self.values = {}

    def value(self, node, local):
        """The value of an expression, or `_NOT`; `local` is {name: (value, read by name)} of the scope."""
        if id(node) not in self.values:
            self.values[id(node)] = self._value(node, local)
        return self.values[id(node)]

    def _value(self, node, local):
        if isinstance(node, ast.Constant):
            constant = isinstance(node.value, int | float | complex | str) and not isinstance(
                node.value, bool
            )
            return node.value if constant else _NOT
        if isinstance(node, ast.Name):
            if node.id in local:
                return local[node.id][0]
            return self.scope[node.id] if node.id in self.scope else getattr(builtins, node.id, _NOT)
        if isinstance(node, ast.Attribute):
            base = self.value(node.value, local)
            try:
                return _NOT if base is _NOT else getattr(base, node.attr, _NOT)
            except Exception:  # a property that fails: no constant
                return _NOT
        if isinstance(node, ast.UnaryOp) and type(node.op) in _SIGNS:
            operand = self.value(node.operand, local)
            return _SIGNS[type(node.op)](operand) if _number_value(operand) else _NOT
        if isinstance(node, ast.BinOp) and type(node.op) in _ARITHMETIC:
            a, b = self.value(node.left, local), self.value(node.right, local)
            if not (_number_value(a) and _number_value(b)):
                return _NOT
            try:
                return _ARITHMETIC[type(node.op)](a, b)
            except (ArithmeticError, TypeError, ValueError):
                return _NOT
        if (
            isinstance(node, ast.Call)
            and not any(isinstance(each, ast.Starred) for each in node.args)
            and all(each.arg is not None for each in node.keywords)
        ):
            function = self.value(node.func, local)
            if function is _NOT or not _pure(function):
                return _NOT
            arguments = [self.value(each, local) for each in node.args]
            keywords = {each.arg: self.value(each.value, local) for each in node.keywords}
            if any(each is _NOT for each in (*arguments, *keywords.values())):
                return _NOT
            try:
                return function(*arguments, **keywords)
            except (ArithmeticError, TypeError, ValueError):
                return _NOT
        return _NOT

    def named(self, node, local):
        """Whether an expression reads a number by its name: a name of the module, a name that a function
        binds to such a read, or an attribute of a module or a class (`math.pi`, `numerics.EPSILON`), but
        not of another object (`np.finfo(float).eps`, `sys.float_info.max`)."""
        if not _number_value(self.value(node, local)):
            return False
        if isinstance(node, ast.Name):
            return local[node.id][1] if node.id in local else True
        if isinstance(node, ast.Attribute):
            return isinstance(self.value(node.value, local), types.ModuleType | type)
        return False


def _bindings(scope):
    """The names that a function, a lambda or a class binds outside the scopes that it holds, and of these
    the names that it binds one time, by an assignment to the name alone: (names, {name: value})."""
    counts, values = {}, {}

    def bind(name, value=None):
        counts[name] = counts.get(name, 0) + 1
        values[name] = value

    if not isinstance(scope, ast.ClassDef):
        arguments = scope.args
        for each in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs):
            bind(each.arg)
        for each in (arguments.vararg, arguments.kwarg):
            if each is not None:
                bind(each.arg)

    def visit(node):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            bind(node.targets[0].id, node.value)
            visit(node.value)
            return
        if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
            bind(node.id)
        elif isinstance(node, ast.Global | ast.Nonlocal):
            for name in node.names:
                bind(name)
                bind(name)  # a name of another scope: never a constant of this one
        elif isinstance(node, ast.Import | ast.ImportFrom):
            for alias in node.names:
                bind((alias.asname or alias.name).partition('.')[0])
        elif isinstance(node, ast.ExceptHandler | ast.MatchAs | ast.MatchStar) and node.name:
            bind(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            bind(node.rest)
        if isinstance(node, _SCOPES):  # its own names are of its own scope
            if not isinstance(node, ast.Lambda):
                bind(node.name)
            return
        for child in ast.iter_child_nodes(node):
            visit(child)

    for statement in scope.body if isinstance(scope.body, list) else [scope.body]:
        visit(statement)
    return set(counts), {name: value for name, value in values.items() if counts[name] == 1 and value}


def _walk(tree, constants, judge, skip=()):
    """Call `judge(node, where, local)` on each expression of a module, from the outside in, but not inside
    an expression for which it returns True or which `skip` holds (by id): `where` is the qualified name
    of the function, lambda or class that holds it ('' at module level), and `local` gives the constants
    of its scope and of the functions around it."""

    def visit(node, where, local, around):
        if isinstance(node, _SCOPES):
            name = '<lambda>' if isinstance(node, ast.Lambda) else node.name
            where = f'{where}.{name}' if where else name
            names, values = _bindings(node)
            local = {**around, **{name: (_NOT, False) for name in names}}
            for name, value in values.items():  # a name of a number that is no integer is read by name
                number = constants.value(value, local)
                named = constants.named(value, local) or (_number_value(number) and not _integer(number))
                local[name] = (number, named)
            around = around if isinstance(node, ast.ClassDef) else local
        elif id(node) in skip or (_read(node) and judge(node, where, local)):
            return
        for child in ast.iter_child_nodes(node):
            visit(child, where, local, around)

    visit(tree, '', {}, {})


def _read(node):
    """Whether a node is an expression that the module reads, not a target that it binds."""
    return isinstance(node, ast.expr) and not isinstance(getattr(node, 'ctx', None), ast.Store | ast.Del)


def _literal(node):
    """The size of a number that an expression writes as a literal, with or without a sign; else None."""
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub | ast.UAdd):
        node = node.operand
    if isinstance(node, ast.Constant) and _number_value(node.value):
        return abs(node.value)
    return None


def _plain_read(node, constants, local):
    """Whether a constant expression reads a number by its name (`_Constants.named`): alone, with a sign,
    or with one plain number (`PLAIN`) added, taken away, multiplied or divided."""
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub | ast.UAdd):
        node = node.operand
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add | ast.Sub | ast.Mult | ast.Div):
        return any(
            constants.named(name, local) and _literal(other) in PLAIN
            for name, other in ((node.left, node.right), (node.right, node.left))
        )
    return constants.named(node, local)


def _factors(node, constant):
    """The factors of a product or a quotient, ((node, divides), ...): `a * b / c` is a, b and c. A
    product that is a constant (`constant(node)`) is one factor."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult | ast.Div) and not constant(node):
        right = _factors(node.right, constant)
        if isinstance(node.op, ast.Div):
            right = [(each, not divides) for each, divides in right]
        return [*_factors(node.left, constant), *right]
    return [(node, False)]


def _scale(node):
    """The literal by which a plain read (`_plain_read`) multiplies its name: 2 in `2 * EPSILON`, 1/2 in
    `EPSILON / 2`, and 1 in `EPSILON` and `1 + EPSILON`."""
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub | ast.UAdd):
        node = node.operand
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult | ast.Div):
        if _literal(node.left) is not None:
            return _literal(node.left)
        if _literal(node.right) is not None:
            return _literal(node.right) if isinstance(node.op, ast.Mult) else 1 / _literal(node.right)
    return 1


def _scaled(node, constants, local):
    """Whether a product that is no constant scales a name of a number that is no integer by literals
    whose product is not plain: `size * 100 * EPSILON` as much as `100 * EPSILON * size`, and
    `2 * size * (2 * EPSILON)`. A constant factor that is written by itself is found as such; `np.pi * k
    / (DEGREE + 1)` scales by no literal."""

    def constant(each):
        return _number_value(constants.value(each, local))

    factors = [(each, divides) for each, divides in _factors(node, constant) if constant(each)]
    scale, named = 1, False
    for each, divides in factors:
        number = constants.value(each, local)
        if _literal(each) is not None:
            factor = _literal(each)
        elif _plain_read(each, constants, local):
            factor, named = _scale(each), named or not _integer(number)
        elif _integer(number) or _plain(number):
            factor = 1
        else:
            return False  # a number written by itself
        try:
            scale = scale / factor if divides else scale * factor
        except ArithmeticError:
            return False
    return len(factors) > 1 and named and not _plain(scale)


def _count(node):
    """Whether an expression is a count of a container (`len(...)`): a bound of it is the size of a shape,
    of a cache or of a message, which changes no number."""
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'len'


def _integer_bounds(node, constants, local):
    """The integers other than 0, 1 and 2 (with either sign) that bound or scale a value that the module
    computes: an operand of a product or a quotient whose other operand is no constant (a quotient by
    an integer is a product by a number that is no integer), and a side of a comparison whose other
    side is no constant and no count of a container (`_count`). Each is a tolerance or a limit, or a
    number of a formula of mathematics (`MATHEMATICS`)."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult | ast.Div):
        pairs = [(node.left, [node.right]), (node.right, [node.left])]
    elif isinstance(node, ast.Compare):
        sides = [node.left, *node.comparators]
        pairs = [(each, [other for other in sides if other is not each]) for each in sides]
    else:
        return []
    found = []
    for each, others in pairs:
        value = constants.value(each, local)
        if not (_number_value(value) and _integer(value)) or abs(value) in PLAIN:
            continue
        if _plain_read(each, constants, local):
            continue
        if any(constants.value(other, local) is _NOT and not _count(other) for other in others):
            found.append(each)
    return found


def _written(tree, scope, counted=()):
    """(line, where, expression) of each number that a module writes in a function, a lambda or a class,
    or at module level outside the assignments to the names `counted` (the numbers of the module rule).
    A number is the value of a constant expression (`_Constants`) that is not inside a larger one: it is
    written when it is no integer, not plain and no plain read of a name (`_plain_read`), or when it is an
    integer other than 0, 1 and 2 that the module gives a routine of scipy. A product that scales a name
    of a number by a factor that is not plain is written too (`_scaled`)."""
    constants, found, settings, inner = _Constants(scope), [], set(), set()
    skip = {id(value) for _, name, value in _assignments(tree) if name in counted}

    def judge(node, where, local):
        if isinstance(node, ast.Call) and _library(constants.value(node.func, local)):
            settings.update(id(each) for part in (*node.args, *node.keywords) for each in ast.walk(part))
        found.extend(
            (each.lineno, where, ast.unparse(each)) for each in _integer_bounds(node, constants, local)
        )
        product = isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult | ast.Div)
        if product:  # a product inside a product is one of its factors: the outer one is judged whole
            inner.update((id(node.left), id(node.right)))
        value = constants.value(node, local)
        if not _number_value(value):
            if product and id(node) not in inner and _scaled(node, constants, local):
                found.append((node.lineno, where, ast.unparse(node)))
            return False
        setting = id(node) in settings and abs(value) not in PLAIN  # an integer setting of scipy
        if (setting if _integer(value) else not _plain(value)) and not _plain_read(node, constants, local):
            found.append((node.lineno, where, ast.unparse(node)))
        return True

    _walk(tree, constants, judge, skip)
    return found


def _roundoffs(tree, scope):
    """The lines of a module that ask the float type for its roundoff: an expression whose value is
    `EPSILON` (the roundoff at 1) or its half (the roundoff below 1), and which reads no name of a number.
    So `math.ulp(1.0)`, `info.eps` after `info = np.finfo(float)`, `float_info.epsilon` and `2.0 ** -52`
    ask for it, and `EPSILON / 2` does not."""
    constants, found = _Constants(scope), []

    def judge(node, where, local):
        value = constants.value(node, local)
        if not _number_value(value) or _integer(value):
            return False
        try:
            if float(value) not in (EPSILON, EPSILON / 2):
                return False
        except (TypeError, ValueError, OverflowError):
            return False
        if any(constants.named(each, local) for each in ast.walk(node)):
            return False
        found.append(node.lineno)
        return True

    _walk(tree, constants, judge)
    return sorted(found)


def _scope(tree):
    """The names that the imports at the top of a module bind: the scope of a text of a test."""
    scope = {}
    for node in tree.body:
        if isinstance(node, ast.Import | ast.ImportFrom):
            exec(compile(ast.Module([node], []), '<text>', 'exec'), scope)
    return scope


def _trees():
    """(path, tree, scope) of each module of the engine but numerics.py, with its globals at run time."""
    for path in sorted(ENGINE.rglob('*.py')):
        if path != HOME:
            scope = vars(importlib.import_module(_module(path)))
            yield path, ast.parse(path.read_text(), str(path)), scope


def _unlisted(found):
    """The numbers of `found` ({(module, where, expression): [line, ...]}) that MATHEMATICS does not give,
    or gives for another number of times."""
    return {key: lines for key, lines in found.items() if MATHEMATICS.get(key, (0,))[0] != len(lines)}


def test_a_function_of_the_engine_writes_no_tolerance():
    numbers_of = _numbers()
    found = {}
    for path, tree, scope in _trees():
        module = _module(path)
        for line, where, text in _written(tree, scope, numbers_of.get(module, ())):
            found.setdefault((module, where, text), []).append(line)
    assert _unlisted(found) == {}
    assert sorted(set(MATHEMATICS) - set(found)) == []  # a number that is gone leaves the list too


def test_the_roundoff_of_a_float_is_asked_in_numerics_only():
    found = {
        str(path.relative_to(ROOT)): lines
        for path, tree, scope in _trees()
        if (lines := _roundoffs(tree, scope))
    }
    assert found == {}


def _scan(text):
    tree = ast.parse(text)
    return _written(tree, _scope(tree), _numbers({ENGINE / 'snippet.py': text})['napkin.engine.snippet'])


def test_the_scan_finds_a_float_and_a_roundoff_inside_a_function():
    text = (
        'import math, sys\n'
        'import numpy as np\n'
        'NEAR = 1e-12\n'
        'def close(a, b, tolerance=1e-9):\n'
        '    return abs(a - b) <= max(tolerance, 4 * math.ulp(1.0)) * 0.5\n'
        'class Fit:\n'
        '    rtol = 1e-6\n'
        '    def band(self, size):\n'
        '        return size * np.finfo(float).eps + sys.float_info.epsilon + math.ulp(size)\n'
    )
    assert _scan(text) == [
        (4, 'close', '1e-09'),
        (5, 'close', '4 * math.ulp(1.0)'),
        (7, 'Fit', '1e-06'),
        (9, 'Fit.band', 'np.finfo(float).eps'),
        (9, 'Fit.band', 'sys.float_info.epsilon'),
    ]
    tree = ast.parse(text)
    assert _roundoffs(tree, _scope(tree)) == [5, 9, 9]


# Each text writes a tolerance in a spelling of its own: inside a function, at module level outside an
# assignment of a name, as arithmetic of integers, from a string, from the float type, as a name of
# numerics.py scaled by a number, or as an integer setting of a routine of scipy.
SPELLINGS = {
    'a power of ten': 'def near(a, b, scale):\n    return abs(a - b) <= 10 ** -9 * scale\n',
    'a quotient of integers': 'def near(a, b):\n    tolerance = 1 / 10 ** 9\n'
    '    return abs(a - b) <= tolerance\n',
    'a power of two': 'def near(a, b):\n    return abs(a - b) <= 2.0 ** -30\n',
    'a string': "def near(a, b):\n    return abs(a - b) <= float('1e-9')\n",
    'a fraction': 'from fractions import Fraction\n'
    'def near(a, b):\n    return abs(a - b) <= Fraction(1, 10 ** 9)\n',
    'a scaled roundoff': 'from napkin.engine.numerics import EPSILON\n'
    'def near(a, b, size):\n    return abs(a - b) <= 100 * EPSILON * size\n',
    'a roundoff scaled after a variable': 'from napkin.engine.numerics import EPSILON\n'
    'def near(a, b, size):\n    return abs(a - b) <= size * 4096 * EPSILON\n',
    'a roundoff scaled twice by a plain number': 'from napkin.engine.numerics import EPSILON\n'
    'def near(a, b, size):\n    return abs(a - b) <= 2 * (2 * (2 * EPSILON * size))\n',
    'a scaled sum roundoff': 'from napkin.engine import numerics\n'
    'def near(a, b):\n    return abs(a - b) <= 1000 * numerics.SUM_ROUNDOFF\n',
    'the float type': 'import numpy as np\nfrom scipy.optimize import brentq\n'
    'def root(f, a, b):\n    return brentq(f, a, b, xtol=np.finfo(float).tiny)\n',
    'a resolution': 'import numpy as np\nfrom scipy.optimize import brentq\n'
    'def root(f, a, b):\n    return brentq(f, a, b, rtol=np.finfo(float).resolution)\n',
    'the least float': 'import math\ndef root(a):\n    return a + math.ulp(0.0)\n',
    'an iteration limit': 'from scipy.optimize import brentq\n'
    'def root(f, a, b):\n    return brentq(f, a, b, maxiter=200)\n',
    'a module-level dict': "_TOLERANCE = {'stock': 1e-12, 'rate': 1e-9}\n",
    'a module-level call': 'import math\nfrom functools import partial\n'
    'near = partial(math.isclose, rel_tol=1e-9, abs_tol=1e-12)\n',
    'a module-level lambda': 'close = lambda a, b: abs(a - b) <= 1e-9\n',
    'a module-level condition': 'import os\nif os.name:\n    TOLERANCE = 1e-6\nelse:\n    TOLERANCE = 1e-9\n',
    'a module-level try': 'try:\n    TOLERANCE = 1e-9\nexcept ImportError:\n    pass\n',
    'a module-level max': 'TOLERANCE = max(1e-9, 1e-12)\n',
    'a module-level attribute': 'import types\nsettings = types.SimpleNamespace()\nsettings.rtol = 1e-6\n',
    'a module-level numpy float': 'import numpy as np\nBAND = np.float64(1e-12)\n',
    'a quotient by an integer': 'def line(series, allowed):\n    return abs(series) <= allowed / 16\n',
    'a limit of a degree': 'def expand(p, q):\n    return p * q if p.degree() + q.degree() <= 47 else None\n',
    'a limit on the left': 'def exact(power):\n    return 1024 < power\n',
    'a limit through a name': 'def expand(p):\n    most = 47\n    return p.degree() <= most\n',
    'an integer distance': 'def out(middle, step):\n    return middle + step * 1000\n',
    'the points of a rule of quadrature': 'from numpy.polynomial.legendre import leggauss\n'
    'def rule():\n    return leggauss(24)\n',
}


def test_the_scan_finds_a_number_in_each_spelling():
    assert [name for name, text in SPELLINGS.items() if not _scan(text)] == []


def test_the_scan_finds_a_number_of_mathematics_written_again_or_in_another_function():
    """A key of MATHEMATICS holds one expression in one function, as many times as it gives."""
    loop = 'def next_limit(far):\n    return (0.25 / max(far, 1)) ** 0.25\n'
    distance = 'class _LDL:\n    def solve(self, eps):\n        return eps / 10.0\n'
    found = {}
    for module, text in (('napkin.engine.continuous.loop', loop), ('napkin.engine.solve.distance', distance)):
        for line, where, expression in _scan(text):
            found.setdefault((module, where, expression), []).append(line)
    assert _unlisted(found) == {
        ('napkin.engine.continuous.loop', 'next_limit', '0.25'): [2, 2],
        ('napkin.engine.solve.distance', '_LDL.solve', '10.0'): [3],
    }


ROUNDOFF_SPELLINGS = {
    'an imported ulp': 'from math import ulp\ndef band(x):\n    return 8 * ulp(1.0) * x\n',
    'a local finfo': 'import numpy as np\n'
    'def band(x):\n    info = np.finfo(float)\n    return 8 * info.eps * x\n',
    'an imported finfo': 'from numpy import finfo\ndef band(x):\n    return finfo(float).eps * x\n',
    'an imported float_info': 'from sys import float_info\ndef band(x):\n    return float_info.epsilon * x\n',
    'the roundoff below 1': 'import numpy as np\ndef band(x):\n    return 2 * np.finfo(float).epsneg * x\n',
    'the next float': 'import math\ndef band(x):\n    return (math.nextafter(1.0, 2.0) - 1.0) * x\n',
    'a power of two': 'def band(x):\n    return 2.0 ** -52 * x\n',
    'a spacing of an integer': 'import numpy\ndef band(x):\n    return numpy.spacing(1) * x\n',
    'a spacing of a numpy float': 'import numpy as np\ndef band(x):\n    return np.spacing(np.float64(1))\n',
    'a module-level read': 'import sys\nROUNDOFF = [sys.float_info.epsilon]\n',
}


def test_the_scan_finds_the_roundoff_in_each_spelling():
    found = {}
    for name, text in ROUNDOFF_SPELLINGS.items():
        tree = ast.parse(text)
        found[name] = bool(_roundoffs(tree, _scope(tree)))
    assert [name for name, asked in found.items() if not asked] == []


def test_the_scan_takes_the_plain_numbers_and_the_names_of_numbers():
    """No number is written in a plain number, an integer, a read of a name of a number, alone or with
    one plain number, or a constant of mathematics read by its name."""
    text = (
        'import math\n'
        'import numpy as np\n'
        'from napkin.engine.numerics import DIFFERENCE_ROUNDOFF, EPSILON, TAIL_DEPTH\n'
        'from napkin.engine import numerics\n'
        'def plain(low, high, x, n):\n'
        '    middle = 0.5 * (low + high)\n'
        '    reach = 2.0 * TAIL_DEPTH / (x + math.sqrt(x * x + 2.0 * TAIL_DEPTH))\n'
        '    eps = EPSILON\n'
        '    band = [1 + DIFFERENCE_ROUNDOFF, -numerics.ROOT_TOLERANCE, eps / 2, 2 * eps * x]\n'
        '    turn = 2 * math.pi * x, math.inf, float("inf"), -1.0\n'
        '    for _ in range(54):\n'
        '        x = x - 3 + np.zeros(3)[1:2] + x[4] + (len(band) > 4096)\n'
        '    return middle, reach, band, turn, x * 0.5 * 0.5, n ** 2, x / 2, -1 * n\n'
    )
    tree = ast.parse(text)
    assert _scan(text) == []
    assert _roundoffs(tree, _scope(tree)) == []


def test_the_scan_finds_a_number_outside_numerics():
    """A second home of a tolerance: a number that another module of the engine defines, also as
    arithmetic of a number of numerics.py, as a call on numbers or as a constant of the float type."""
    snippet = ENGINE / 'timeline' / 'snippet.py'
    found = _numbers(
        {
            HOME: 'TIGHT = 1e-9\n',
            snippet: 'import numpy as np\nfrom ..numerics import TIGHT\nNEAR = 1e-12\nBAND = 10 * TIGHT\n'
            "EPS = np.finfo(float).eps\nROOT = float(2) ** 0.5\nNAME = 'a code'\nTABLE = {'a': 1}\n",
        }
    )
    assert set(found['napkin.engine.timeline.snippet']) == {'NEAR', 'BAND', 'EPS', 'ROOT'}


def test_the_scan_finds_a_second_comparison_factor_and_an_amount_tolerance_as_a_band():
    assert list(
        _comparison_factors(ast.parse('band = max(numerics.rtol, numerics.atol_factor) * scale'))
    ) == [1]
    held = 'def held(run, store, x):\n    return abs(x) <= run.amount_tolerance(store)\n'
    assert _amount_bands(ast.parse(held)) == {'held'}
    integrator = 'def start(self, run, store):\n    self.atol = run.amount_tolerance(store)\n'
    assert _amount_bands(ast.parse(integrator)) == set()


def test_numerics_holds_numbers_each_with_one_line_of_text():
    tree = ast.parse(HOME.read_text())
    numbers = _numbers()['napkin.engine.numerics']
    body = tree.body
    problems = []
    for k, node in enumerate(body):
        if not isinstance(node, ast.Assign | ast.AnnAssign):
            continue
        name = ast.unparse(node.targets[0] if isinstance(node, ast.Assign) else node.target)
        text = body[k + 1] if k + 1 < len(body) else None
        if name not in numbers:
            problems.append(f'{name}: not a number')
        if not (isinstance(text, ast.Expr) and isinstance(text.value, ast.Constant)):
            problems.append(f'{name}: no text')
        elif not isinstance(text.value.value, str) or '\n' in text.value.value.strip():
            problems.append(f'{name}: a text of more than one line')
    assert problems == []
    assert len(numbers) > 40


def test_each_number_of_numerics_has_a_reader():
    """A number that no module reads is dead: it goes."""
    read = set()
    for path in sorted((ROOT / 'napkin').rglob('*.py')):
        tree = ast.parse(path.read_text(), str(path))
        for source, name in _imports(path, tree).values():
            if source == 'napkin.engine.numerics':
                read.add(name)
    home = ast.parse(HOME.read_text())
    read |= {
        node.id for node in ast.walk(home) if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
    }
    assert sorted(set(_numbers()['napkin.engine.numerics']) - read) == []


def _comparison_factors(tree):
    """The lines of each max(...) of `rtol` and `atol_factor` (as names or attributes) in a module."""

    def named(node):
        return getattr(node, 'attr', getattr(node, 'id', None))

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and named(node.func) == 'max'
            and {'rtol', 'atol_factor'} <= {named(each) for each in node.args}
        ):
            yield node.lineno


def test_only_the_numerical_settings_compute_the_factor_of_the_comparison_band():
    found = []
    for folder in ('napkin', 'tools'):
        for path in sorted((ROOT / folder).rglob('*.py')):
            for line in _comparison_factors(ast.parse(path.read_text(), str(path))):
                found.append(f'{path.relative_to(ROOT).as_posix()}:{line}')
    assert [where.split(':')[0] for where in found] == ['napkin/program/config.py']


def _amount_bands(tree):
    """The functions of a module that read `amount_tolerance` other than as the absolute tolerance of an
    integrator (an assignment to `atol`) or as the tolerance of a history in the record (to an item of
    `tolerance`): '' for a read at module level."""

    def tolerance(target):
        return (isinstance(target, ast.Attribute) and target.attr == 'atol') or (
            isinstance(target, ast.Subscript) and getattr(target.value, 'attr', None) == 'tolerance'
        )

    def reads(node):
        return isinstance(node, ast.Call) and getattr(node.func, 'attr', None) == 'amount_tolerance'

    kept = {
        id(call)
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign) and any(tolerance(each) for each in node.targets)
        for call in ast.walk(node.value)
        if reads(call)
    }
    found = set()

    def visit(node, function):
        for child in ast.iter_child_nodes(node):
            if reads(child) and id(child) not in kept:
                found.add(function)
            named = isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef)
            visit(child, child.name if named else function)

    visit(tree, '')
    return found


def test_the_amount_tolerance_of_a_run_is_no_band():
    """`Run.amount_tolerance`, `atol_factor` times the scale of a stock, is the absolute tolerance of the
    stock in an integrator (sparse.py, declared.py) and the tolerance of its history in the record. A
    value at a bound or a target is tested with the band of the value there (`Books.band`,
    `numerics.on_bound`): a start value, a write, a contact and the retirement of a store alike. The
    test fails for a function that reads the amount tolerance otherwise, that `AMOUNT_BANDS` does not
    list."""
    found = set()
    for folder in ('napkin', 'tools'):
        for path in sorted((ROOT / folder).rglob('*.py')):
            for function in _amount_bands(ast.parse(path.read_text(), str(path))):
                found.add(f'{path.relative_to(ROOT).as_posix()} {function}')
    assert sorted(found) == sorted(AMOUNT_BANDS)


def test_a_run_and_its_proofs_compare_by_the_factor_of_their_numerical_settings():
    """The plan of a run, the reachability of its program and its proofs read one factor of the
    comparison band: that of the run's settings, the larger of rtol and atol_factor."""
    from napkin.engine.timeline import Plan
    from napkin.program.proofs import Proofs
    from napkin.program.reach import _Reach

    model = compile_text('scenario "A tank"\n    horizon 1 h\ntank:\n    water: L = 10 L in [0, 20]\n', UNITS)
    assert Numerics().comparison_factor == 1e-9
    for numerics, factor in (
        (Numerics(rtol=1e-7, atol_factor=1e-8), 1e-7),
        (Numerics(atol_factor=1e-6), 1e-6),
    ):
        assert numerics.comparison_factor == factor
        configuration = Configuration(Request(1.0), numerics=numerics)
        assert Plan.of(model.program, configuration).units.comparisons.factor == factor
        assert _Reach(model.program, configuration).comparisons.factor == factor
        assert Proofs(model.program, configuration).units.comparisons.factor == factor


def test_a_record_keeps_the_numerical_settings_of_its_run_and_its_reader_fits_by_them(monkeypatch):
    """The manifest of a record holds the settings of its run, also through the JSON of a checkpoint,
    and a reader of the record works under them: its plan has them, and it fits a value that it works
    out (`Reader.history`) with the run's absolute tolerance and crossing tolerance, as the recorder
    fits a formula. By hand: `double` is twice a tank that drains from 10 L at 1 L/h, so it is 20 L to
    18 L over the two hours, and its tolerance is atol_factor times its size, 1e-6 x 18 to 20."""
    from napkin.engine import run
    from napkin.engine.timeline import record as recording
    from napkin.program.artifact import value_of
    from napkin.program.canonical import value_bytes

    model = compile_text(
        'scenario "A tank"\n    horizon 2 h\ntank:\n    water: L = 10 L in [0, 20]\n'
        '    flow drain: this.water -> SINK\n        request = 1 L/h\n'
        '    double: formula(L) = formula(this.water * 2)\n',
        UNITS,
    )
    numerics = Numerics(rtol=1e-7, atol_factor=1e-6, max_step=0.5, crossing=1e-6)
    made = run(model.program, Configuration(Request(2.0), numerics=numerics))
    assert made.failure is None
    assert made.manifest.numerics == numerics
    assert value_of(value_bytes(made)).manifest.numerics == numerics
    assert run(model.program, Configuration(Request(2.0))).manifest.numerics == Numerics()
    reader = recording.Reader(made, model.program)
    assert reader.plan.numerics == numerics
    fitted, numbers = [], recording._numbers

    def watched(at, tried, a, b, first, tolerance, crossing, rounding=None):
        fitted.append((float(tolerance[0]), crossing))
        return numbers(at, tried, a, b, first, tolerance, crossing, rounding)

    monkeypatch.setattr(recording, '_numbers', watched)
    reader.history(recording.key_of(model.program, 'tank.double'))
    assert fitted
    for tolerance, crossing in fitted:
        assert 18e-6 * (1 - 1e-9) <= tolerance <= 20e-6 * (1 + 1e-9)
        assert crossing == 1e-6
