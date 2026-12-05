"""The walks of an expression have one home, `napkin/core/fold.py`, and each consumer of an expression
has one checked table of handlers (docs/design/README.md, "Expressions and operations"). The engine
reads the analyses of the core as the program does (docs/extending.md, "A new expression function").

- One walk driver: a computation that yields the computations that it needs runs on `fold.walked`, and
  an expression is folded by `fold.fold`. No module outside the core, the engine included, drives a
  generator itself (`send`, `throw`); in the core, only the walks in `OWN_DRIVERS` keep a driver of
  their own, each for its reason.
- Each table from the names of operations to their handlers is checked by `ops.handlers` (it is an
  `ops.Handlers`), so a new operation cannot be half supported in silence: each table of a module or
  of a class of the core, the program and the engine, and each table that a fold of the engine reads,
  which the engine can make in a function (the form of a rate of compartments, the value of a
  declared solver).
- One linear form and one sign: `core/linear.py` and `core/signs.py`. No other function of the core,
  of the program, of the forms of a solver (`program/solvers.py`) or of the engine that gives a linear
  form, a sign, a zero or a coefficient reads the operation of a node: each asks the core, but for the
  analyses of the engine in `REMAINING`, each for its reason.
"""

import ast
import importlib
import inspect
import pkgutil
from collections.abc import Mapping
from pathlib import Path

import pytest

import napkin.core
import napkin.engine
import napkin.program
from napkin.core import ops

ROOT = Path(__file__).resolve().parents[2]
NAPKIN = ROOT / 'napkin'
CORE = NAPKIN / 'core'
ENGINE = NAPKIN / 'engine'

# The walks of the core with a driver of their own, and why each keeps it.
OWN_DRIVERS = {
    'napkin/core/fold.py': 'the driver of the walks of the graph, and the fold of an expression',
    'napkin/core/arrays.py': 'a part is asked for the instances that need it: its value is not one value '
    'of its node',
    'napkin/core/literals.py': 'it reads the trees of the compiler too, which can hold a cycle of reads',
}
# The words of the name of a function that gives a linear or a polynomial form, a sign, a zero or a
# coefficient, and the homes of the two analyses.
WORDS = {
    'linear',
    'affine',
    'polynomial',
    'sign',
    'signs',
    'zero',
    'nonnegative',
    'positive',
    'negative',
    'coefficient',
    'coefficients',
}
HOMES = {CORE / 'linear.py', CORE / 'signs.py'}
# The analyses of the engine that read the operation of a node themselves, and why each stays
# (docs/extending.md, "A new expression function").
REMAINING = {
    'napkin/engine/continuous/kernels.py:_proven_zero': 'that a rate of compartments is zero for a '
    'segment: it reads the facts of a branch and the domain of a quotient (`safe`), and its sign '
    '(`nonnegative`) proves another set than core/signs.py (a choice, a min with a zero argument; not '
    'abs, a difference or a product of two negatives): on the core, other segments would take a '
    'closed form',
    'napkin/engine/continuous/kernels.py:zero': 'of `_proven_zero`',
    'napkin/engine/continuous/kernels.py:nonnegative': 'of `_proven_zero`',
    'napkin/engine/continuous/transfers.py:_clock_polynomial': 'a polynomial in the clock of degree 47 '
    'or less, with exact rational coefficients (the primitive of a pipe): not a linear form',
}
# What reads the operation of a node: its fields, `ops.operation_of`, and the kinds of node that have an
# operation.
OPERATION = {
    'op',
    'ops',
    'function',
    'operation_of',
    'Unary',
    'Binary',
    'Compare',
    'BoolOp',
    'IfElse',
    'Call',
}


def _trees(paths):
    for path in paths:
        yield path, ast.parse(path.read_text(), str(path))


def _drives(tree):
    return any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in ('send', 'throw')
        for node in ast.walk(tree)
    )


def test_no_module_outside_the_core_drives_a_generator_and_the_core_names_its_own_drivers():
    drivers = {
        str(path.relative_to(ROOT)) for path, tree in _trees(sorted(NAPKIN.rglob('*.py'))) if _drives(tree)
    }
    assert drivers == set(OWN_DRIVERS)


def _modules():
    """Each module of the core and of the program, and each module of the engine and of its packages."""
    for package in (napkin.core, napkin.program):
        for info in pkgutil.iter_modules(package.__path__):
            yield importlib.import_module(f'{package.__name__}.{info.name}')
    for info in pkgutil.walk_packages(napkin.engine.__path__, 'napkin.engine.'):
        yield importlib.import_module(info.name)


def _spaces():
    """The names of each module of `_modules`, and of each class that it defines."""
    for module in _modules():
        yield module.__name__, vars(module)
        for name, kind in vars(module).items():
            if inspect.isclass(kind) and kind.__module__ == module.__name__:
                yield f'{module.__name__}.{name}', vars(kind)


def _handlers(value):
    """Whether a value is a table from the names of operations to their handlers."""
    return (
        isinstance(value, Mapping)
        and len(value) >= 2
        and all(isinstance(key, str) for key in value)
        and value.keys() <= ops.OPERATIONS.keys()
        and all(callable(handler) for handler in value.values())
    )


def test_each_table_of_handlers_by_operation_of_a_module_or_a_class_is_checked():
    tables = {
        f'{where}.{name}': value
        for where, space in _spaces()
        for name, value in space.items()
        if _handlers(value)
    }
    assert {name for name, table in tables.items() if not isinstance(table, ops.Handlers)} == set()
    for consumer in ('derivatives', 'units', 'linear', 'signs', 'evaluation', 'arrays', 'intervals'):
        assert f'napkin.core.{consumer}.TABLE' in tables


def _named(call):
    func = call.func
    return func.attr if isinstance(func, ast.Attribute) else getattr(func, 'id', None)


def _folded(tree):
    """The table that each fold of a module reads, by its line: the second argument of `fold`, and the
    table of a linear form of the core (`linear.form`), which reads `linear.TABLE` when it has none."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if _named(node) == 'fold' and len(node.args) >= 2:
            yield node.lineno, node.args[1]
        elif _named(node) == 'form' and isinstance(node.func, ast.Attribute):
            tables = [*node.args[4:5], *(word.value for word in node.keywords if word.arg == 'table')]
            if tables:
                yield node.lineno, tables[0]


def _own(function):
    """The nodes of a function, without those of the functions and the classes that it defines."""
    stack = list(ast.iter_child_nodes(function))
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda | ast.ClassDef):
            stack.extend(ast.iter_child_nodes(node))


def _checked(table, tree, depth=0):
    """Whether `ops.handlers` checks the table that an expression of a module gives: a call of it, a
    table of a module (`TABLE`, which the test of the tables of the modules checks), or a name or an
    attribute that the module sets to one, or a call of a function of the module that returns one."""
    if depth > 4:
        return False
    if isinstance(table, ast.Call) and _named(table) == 'handlers':
        return True
    if isinstance(table, ast.Name | ast.Attribute):
        if ast.unparse(table).split('.')[-1] == 'TABLE':
            return True
        spelled = ast.unparse(table)
        values = [
            node.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Assign) and any(ast.unparse(target) == spelled for target in node.targets)
        ]
    elif isinstance(table, ast.Call):
        values = [
            node.value
            for function in ast.walk(tree)
            if isinstance(function, ast.FunctionDef) and function.name == _named(table)
            for node in _own(function)
            if isinstance(node, ast.Return) and node.value is not None
        ]
    else:
        return False
    return bool(values) and all(_checked(value, tree, depth + 1) for value in values)


def test_each_table_that_a_fold_of_the_engine_reads_is_checked():
    """The engine folds with the tables of the core, and with tables that it makes in a function from
    them, which `ops.handlers` checks as it checks the tables of the modules."""
    found = {
        f'{path.relative_to(ROOT)}:{line}': _checked(table, tree)
        for path, tree in _trees(sorted(ENGINE.rglob('*.py')))
        for line, table in _folded(tree)
    }
    assert {place for place, checked in found.items() if not checked} == set()
    # The tables that the engine makes: the form of a rate of compartments, the value of a solver.
    assert {place.rsplit(':', 1)[0] for place in found} >= {
        'napkin/engine/continuous/kernels.py',
        'napkin/engine/timeline/former.py',
    }


def _reads_an_operation(function):
    return any(
        (isinstance(node, ast.Attribute) and node.attr in OPERATION)
        or (isinstance(node, ast.Name) and node.id in OPERATION)
        for node in ast.walk(function)
    )


def _analysis(node):
    """Whether a node is a function that gives a linear form, a sign or a coefficient (`WORDS`)."""
    return isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and bool(
        WORDS & set(node.name.strip('_').split('_'))
    )


@pytest.mark.parametrize(
    ('snippet', 'second'),
    [
        ("def linear_part(node):\n    if node.op == 'add':\n        return node.args", True),
        ("def _sign_of(node):\n    return ops.operation_of(node) == 'neg'", True),
        ("def proven_zero(node):\n    return isinstance(node, nodes.Binary) and node.op == 'mul'", True),
        ('def linear_part(node):\n    return linear.form(node)', False),
        ('def evaluated(node):\n    return node.op', False),
    ],
)
def test_the_scan_finds_a_second_linear_form_or_sign(snippet, second):
    """A function that gives a linear form, a sign or a coefficient and reads the operation of a node."""
    function = ast.parse(snippet).body[0]
    assert (_analysis(function) and _reads_an_operation(function)) is second


@pytest.mark.parametrize(
    ('snippet', 'checked'),
    [
        ("def f(node):\n    table = {'add': g, 'sub': h}\n    return fold(node, table, known)", False),
        ("def f(node):\n    return forms.form(node, k, c, t, {**forms.TABLE, 'min': g})", False),
        (
            "def f(node):\n    table = ops.handlers('f', {'add': g})\n    return fold(node, table, known)",
            True,
        ),
        (
            'class F:\n    def __init__(self):\n        self._table = self._handlers()\n'
            '    def _handlers(self):\n        table = dict.fromkeys(ops.OPERATIONS, g)\n'
            "        return ops.handlers('f', table)\n"
            '    def value(self, node):\n        return forms.form(node, k, c, t, self._table)',
            True,
        ),
        ('def f(node):\n    return forms.form(node, k, c, t)', None),
    ],
)
def test_the_scan_finds_an_unchecked_table_of_a_fold(snippet, checked):
    """A table that a fold reads and that `ops.handlers` did not check; a linear form with no table of
    its own reads the table of the core."""
    tree = ast.parse(snippet)
    found = [_checked(table, tree) for _, table in _folded(tree)]
    assert found == ([] if checked is None else [checked])


def test_the_scan_finds_a_second_driver_and_an_unchecked_table():
    """A walk that drives a generator itself, and a table of handlers that `ops.handlers` did not check."""
    assert _drives(ast.parse('found = walk.send(value)'))
    assert not _drives(ast.parse('found = next(walk)'))
    table = {'neg': abs, 'pos': abs}
    assert _handlers(table) and not isinstance(table, ops.Handlers)


def test_one_linear_form_and_one_sign_in_the_core_the_program_and_the_engine():
    paths = [
        *sorted(CORE.rglob('*.py')),
        *sorted((NAPKIN / 'program').rglob('*.py')),
        *sorted(ENGINE.rglob('*.py')),
    ]
    named, remaining = set(), set()
    for path, tree in _trees(paths):
        if path in HOMES:
            continue
        for node in ast.walk(tree):
            if _analysis(node):
                place = f'{path.relative_to(ROOT)}:{node.name}'
                named.add(place)
                if _reads_an_operation(node):
                    remaining.add(place)
    assert remaining == set(REMAINING), (
        'a function that reads the operation of a node: ask core/linear.py or core/signs.py'
    )
    # The proofs, the solver, the compartments of the engine, its triggers and its solvers ask the core.
    assert {
        'napkin/program/proofs.py:linear',
        'napkin/program/proofs.py:sign',
        'napkin/program/proofs.py:_coefficients',
        'napkin/program/solvers.py:_sign',
        'napkin/engine/continuous/kernels.py:linear',
        'napkin/engine/timeline/triggers.py:_affine',
        'napkin/engine/timeline/former.py:_affine_of',
    } <= named
