"""The numbers that decide an answer are in one file, documented: `napkin/engine/numerics.py`.

docs/engine/README.md (the tolerances) says: "No configuration sets the tolerances and the limits of the
numerical methods themselves. They are the constants of `napkin/engine/numerics.py`, with one name and
one line of text for each meaning. No other module of the engine writes a number that is no integer, but
the plain numbers of arithmetic and the listed numbers of mathematics, or an integer that it gives SciPy
as a setting, or the roundoff of a float."

The settings of a run are `program.config.Numerics`: its plan, its proofs and the reader of its record
work under them.
"""

import ast
import importlib
import re
from collections import Counter
from decimal import Decimal
from fractions import Fraction
from numbers import Number
from pathlib import Path

from napkin.model.compile import compile_text
from napkin.program.config import Configuration, Numerics, Request

ROOT = Path(__file__).resolve().parents[2]
ENGINE = ROOT / 'napkin' / 'engine'
HOME = ENGINE / 'numerics.py'
UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}

PLAIN = {0, 0.5, 1, 2}  # the plain numbers of arithmetic, with either sign
CASTS = {'float': float, 'int': int, 'Fraction': Fraction, 'Decimal': Decimal}
# The other numbers that modules of the engine write, which are no tolerance and no limit: (the module, the
# function or the name that holds them) -> (the numbers, the reason). A new number of the engine goes in
# numerics.py, or here with its reason.
LISTED = {
    ('continuous/dense.py', 'of_step.piece'): ({'3'}, 'the derivatives of a cubic'),
    ('continuous/loop.py', 'next_limit'): ({'0.25'}, 'a fourth root: the order of the difference of a step'),
    ('continuous/rate_guard.py', 'RateGuard._bounds'): (
        {'6'},
        'the Lebesgue constant of the nodes of Radau, plus 1',
    ),
    ('continuous/rate_guard.py', 'RateGuard._whole'): (
        {'3', '6', '60'},
        'that constant, the half of 6, and the rest of the interpolation on three nodes, 1/10 over 3!',
    ),
    ('continuous/scipy_adapter.py', 'C'): (None, 'the nodes of a step of Radau IIA of order 5'),
    ('continuous/transfers.py', '_FULL'): ({'1 / 3'}, 'the integral of x squared from 0 to 1'),
    ('continuous/transfers.py', 'hold_samples'): (
        {'3', '4'},
        'the nodes of a step, without and with its start',
    ),
    ('continuous/transfers.py', 'radau_amount'): (
        {'3'},
        'the integral of x squared from 0 to x is x cubed over 3',
    ),
    ('estimators.py', 'CONFIDENCE'): (
        {'0.95'},
        'the confidence of an interval where the caller chooses none',
    ),
    ('expectations.py', 'PERCENTILES'): (None, 'the percentiles that a summary shows'),
    ('expectations.py', 'quantile'): ({'100'}, 'a fraction as a percent, which numpy reads'),
    ('locate.py', '_turns'): ({'3'}, 'the derivative of a cubic, and its discriminant'),
    ('locate.py', '_turn_sign'): ({'3', '4', '9', '27'}, 'the value of a cubic at a root of its derivative'),
    ('sampling.py', 'SamplingSettings.__post_init__'): (
        {'2 ** 63'},
        'the range of a seed: 64 bits with a sign',
    ),
    ('sharing.py', 'Limits.name'): ({'3'}, 'an index: each connection has three limits before the ends'),
    ('solve/kept.py', 'PRIMAL_SIMPLEX'): ({'4'}, 'an option value of HiGHS'),
    ('solve/kept.py', 'SOLVED'): ({'64'}, 'speed alone: the right sides that one solve takes'),
    ('studies.py', 'CHUNKS'): ({'4'}, 'how a pool splits a study among its processes: no answer changes'),
    ('surfaces.py', 'PART_SIZE'): (
        {'32'},
        'speed alone: a part read by its name or written out has one value',
    ),
    ('surfaces.py', '_changes'): ({'4'}, 'the one-sided difference of the second order'),
    ('surfaces.py', 'leaving'): ({'6'}, 'the weights 1/6 of the classical Runge-Kutta step'),
    ('timeline/chance.py', 'described'): (
        {'3', '36'},
        'the mean and the variance of a triangular distribution',
    ),
    ('timeline/chance.py', 'uniform'): ({'2 ** 65'}, 'the middle (2k + 1) / 2^65 of a part of (0, 1)'),
    ('timeline/network.py', '(DIRECT, FORWARD, BACKWARD, LEG)'): ({'3'}, 'a code: the role of a connection'),
    ('timeline/record.py', '_THROUGH'): ({'3'}, 'the degree of the cubic of a step'),
}


def _value(node):
    """The number that an expression of literals gives (`10 ** -9`, `float('1e-9')`), or None."""
    if any(isinstance(each, ast.Name) and each.id not in CASTS for each in ast.walk(node)):
        return None
    try:
        value = eval(compile(ast.Expression(node), '', 'eval'), {'__builtins__': {}, **CASTS})
    except Exception:
        return None  # a statement, a text, a call that needs a name
    return value if isinstance(value, Number) and not isinstance(value, bool) else None


def _limits(node, scope):
    """The parts of a node where an integer decides: a factor, a divisor, a side of a comparison with
    what is no count (`len`), a value that a name or an argument takes, and a setting of SciPy."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult | ast.Div):
        return [node.left, node.right]
    if isinstance(node, ast.Compare):
        sides = [node.left, *node.comparators]
        return [] if any(ast.unparse(each).startswith('len(') for each in sides) else sides
    if isinstance(node, ast.Assign):
        return node.value.elts if isinstance(node.value, ast.Tuple) else [node.value]
    if isinstance(node, ast.arguments):
        return [each for each in (*node.defaults, *node.kw_defaults) if each is not None]
    if isinstance(node, ast.Call):
        try:
            home = eval(ast.unparse(node.func), dict(scope)).__module__ or ''
        except Exception:
            home = ''  # a function that the module does not hold at run time
        if home.startswith(('scipy', 'numpy.polynomial')):
            return [*node.args, *(each.value for each in node.keywords)]
    return []


def _written(tree, scope):
    """{the function or the name at module level: the numbers that it writes}: each number that is no
    integer and not plain, each integer but 0, 1 and 2 that decides (`_limits`), and each read of the
    roundoff of the float type."""
    found = {}

    def visit(node, where):
        if isinstance(node, ast.FunctionDef | ast.ClassDef):
            where = f'{where}.{node.name}'.strip('.')
        elif isinstance(node, ast.Assign) and not where:
            where = ast.unparse(node.targets[0])
        value = _value(node) if isinstance(node, ast.expr) else None
        written = [node] if value is not None and value % 1 else []
        if value is None:
            written = [each for each in _limits(node, scope) if (_value(each) or 0) % 1 == 0]
            if getattr(node, 'attr', getattr(node, 'id', None)) in ('finfo', 'float_info'):
                found.setdefault(where, set()).add(ast.unparse(node))
            for child in ast.iter_child_nodes(node):
                visit(child, where)
        for each in written:
            if abs(_value(each) or 0) not in PLAIN:
                found.setdefault(where, set()).add(ast.unparse(each))

    visit(tree, '')
    return found


def test_no_other_module_of_the_engine_writes_a_number_that_decides():
    found = {}
    for path in sorted(ENGINE.rglob('*.py')):
        if path != HOME:
            module = '.'.join(path.relative_to(ROOT).with_suffix('').parts).removesuffix('.__init__')
            scope = vars(importlib.import_module(module))
            for where, numbers in _written(ast.parse(path.read_text()), scope).items():
                found[path.relative_to(ENGINE).as_posix(), where] = numbers
    listed = {key: found.get(key) if numbers is None else numbers for key, (numbers, _) in LISTED.items()}
    assert found == listed


def test_the_scan_finds_a_number_in_each_place():
    text = """
NEAR = 1e-12
def close(a, b, most=47):
    band = max(10 ** -9, float('1e-6')) * b.size
    return abs(a) <= band or a.degree() < 16 or a > 100 * EPSILON or root(f, maxiter=200)
def plain(x):
    return 2 * math.pi * x, 0.5 * x, x[4], len(x) > 40, math.ulp(x), x - 3, EPSILON / 2
def roundoff(x):
    return x * np.finfo(float).eps
"""
    from scipy.optimize import brentq

    assert _written(ast.parse(text), {'root': brentq}) == {
        'NEAR': {'1e-12'},
        'close': {'47', '10 ** (-9)', "float('1e-6')", '16', '100', '200'},
        'roundoff': {'np.finfo'},
    }


def test_numerics_holds_numbers_each_with_one_line_of_text_and_a_reader():
    body = ast.parse(HOME.read_text()).body
    scope = vars(importlib.import_module('napkin.engine.numerics'))
    named = Counter()  # each name in capitals, but where a text cites it
    for path in (ROOT / 'napkin').rglob('*.py'):
        named.update(re.findall(r'(?<!`)\b[A-Z][A-Z0-9_]*\b(?!`)', path.read_text()))
    problems, count = [], 0
    for node, after in zip(body, [*body[1:], None], strict=True):
        if not isinstance(node, ast.Assign):
            continue
        name, count = node.targets[0].id, count + 1
        text = (
            after.value.value if isinstance(after, ast.Expr) and isinstance(after.value, ast.Constant) else ''
        )
        held = scope[name] if isinstance(scope[name], tuple) else (scope[name],)
        if not all(isinstance(each, Number) for each in held):
            problems.append(f'{name}: not a number')
        if not text or '\n' in text.strip():
            problems.append(f'{name}: no line of text, or more than one')
        if named[name] < 2:
            problems.append(f'{name}: no reader')
    assert problems == [] and count > 40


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
