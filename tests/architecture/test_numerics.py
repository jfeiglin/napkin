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

The same holds inside a function and a class. A float that a function of the engine writes is one
of the plain numbers of arithmetic (0, 1/2, 1, 2), or a number of a formula of mathematics that
`MATHEMATICS` gives with its reason; every other float there is a tolerance or a limit, and has its
name in numerics.py. The roundoff of a float is `numerics.EPSILON`: no other module asks the float
type for it. (An integer in a function is outside this rule: a count, an index, a coefficient.)

A number is a numeric literal, arithmetic of numbers, a value of the float type (`np.finfo(float).eps`,
`sys.float_info.epsilon`), a mathematical constant (`math.pi`, `math.inf`), a call of `float`, `int`,
`Fraction`, `Decimal`, `sqrt`, `log` or `exp` on numbers, a name of another number (also one that the
module imports), or a tuple of numbers.
"""

import ast
from pathlib import Path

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

# The floats that a function may write with no name: the plain numbers of arithmetic.
PLAIN = {0.0, 0.5, 1.0, 2.0}
# The other floats that functions of the engine write, which are numbers of a formula of mathematics
# and no tolerance: (module, function, value) and the formula. A new float of a function goes in
# numerics.py, or in this list with its formula.
MATHEMATICS = {
    (
        'napkin.engine.continuous.loop',
        'next_limit',
        0.25,
    ): 'a fourth root: the difference of a step grows as the fourth power of its length',
    (
        'napkin.engine.timeline.chance',
        'described',
        12.0,
    ): 'the variance of a uniform distribution is the square of its width over 12',
    (
        'napkin.engine.solve.distance',
        'solve',
        10.0,
    ): 'the base of a power of ten: the regularization follows the decimal order of the residual',
}
# The ways to ask the float type for its roundoff at 1, which is `numerics.EPSILON`.
ROUNDOFF = {'math.ulp(1.0)', 'math.ulp(1)', 'np.spacing(1.0)', 'np.spacing(1)', 'numpy.spacing(1.0)'}

CALLS = {'float', 'int', 'Fraction', 'Decimal', 'sqrt', 'log', 'exp'}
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


def _written(tree):
    """(line, the innermost function or class that holds it, value) of each float that a module writes
    inside a function or a class."""
    found = []

    def visit(node, inside):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            inside = node.name
        if inside is not None and isinstance(node, ast.Constant) and isinstance(node.value, float):
            found.append((node.lineno, inside, node.value))
        for child in ast.iter_child_nodes(node):
            visit(child, inside)

    visit(tree, None)
    return found


def _roundoffs(tree):
    """The lines of a module that ask the float type for its roundoff at 1."""
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and ast.unparse(node) in ROUNDOFF:
            found.append(node.lineno)
        asks = isinstance(node, ast.Attribute) and node.attr in ('eps', 'epsilon')
        if asks and ast.unparse(node).startswith(('np.finfo(', 'numpy.finfo(', 'sys.float_info.')):
            found.append(node.lineno)
    return sorted(found)


def _trees():
    for path in sorted(ENGINE.rglob('*.py')):
        if path != HOME:
            yield path, ast.parse(path.read_text(), str(path))


def test_a_function_of_the_engine_writes_no_tolerance():
    found = {}
    for path, tree in _trees():
        for line, inside, value in _written(tree):
            if value not in PLAIN:
                found.setdefault((_module(path), inside, value), []).append(line)
    assert {key: lines for key, lines in found.items() if key not in MATHEMATICS} == {}
    assert sorted(set(MATHEMATICS) - set(found)) == []  # a number that is gone leaves the list too


def test_the_roundoff_of_a_float_is_asked_in_numerics_only():
    found = {str(path.relative_to(ROOT)): lines for path, tree in _trees() if (lines := _roundoffs(tree))}
    assert found == {}


def test_the_scan_finds_a_float_and_a_roundoff_inside_a_function():
    tree = ast.parse(
        'NEAR = 1e-12\n'
        'def close(a, b, tolerance=1e-9):\n'
        '    return abs(a - b) <= max(tolerance, 4 * math.ulp(1.0)) * 0.5\n'
        'class Fit:\n'
        '    rtol = 1e-6\n'
        '    def band(self, size):\n'
        '        return size * np.finfo(float).eps + sys.float_info.epsilon + math.ulp(size)\n'
    )
    assert _written(tree) == [(2, 'close', 1e-9), (3, 'close', 1.0), (3, 'close', 0.5), (5, 'Fit', 1e-6)]
    assert _roundoffs(tree) == [3, 7, 7]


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
