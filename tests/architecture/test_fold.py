"""The walks of an expression have one home, `napkin/core/fold.py`, and each consumer of an expression
has one checked table of handlers (docs/design/README.md, "Expressions and operations").

- One walk driver: a computation that yields the computations that it needs runs on `fold.walked`, and
  an expression is folded by `fold.fold`. No module outside the core drives a generator itself (`send`,
  `throw`); in the core, only the walks in `OWN_DRIVERS` keep a driver of their own, each for its
  reason.
- In `napkin/core` and `napkin/program`, each table from the names of operations to their handlers is
  checked by `ops.handlers` (it is an `ops.Handlers`), so a new operation cannot be half supported in
  silence.
- One linear form and one sign: `core/linear.py` and `core/signs.py`. No other function of the core,
  of the program or of the forms of a solver (`program/solvers.py`) that gives a linear form, a sign or a
  coefficient reads the operation of a node: each asks the core.
"""

import ast
import importlib
import inspect
import pkgutil
from collections.abc import Mapping
from pathlib import Path

import pytest

import napkin.core
import napkin.program
from napkin.core import ops

ROOT = Path(__file__).resolve().parents[2]
NAPKIN = ROOT / 'napkin'
CORE = NAPKIN / 'core'

# The walks of the core with a driver of their own, and why each keeps it.
OWN_DRIVERS = {
    'napkin/core/fold.py': 'the driver of the walks of the graph, and the fold of an expression',
    'napkin/core/arrays.py': 'a part is asked for the instances that need it: its value is not one value '
    'of its node',
    'napkin/core/literals.py': 'it reads the trees of the compiler too, which can hold a cycle of reads',
}
# The words of the name of a function that gives a linear form, a sign or a coefficient, and the homes
# of the two analyses.
WORDS = {'linear', 'affine', 'sign', 'signs', 'coefficient', 'coefficients'}
HOMES = {CORE / 'linear.py', CORE / 'signs.py'}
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


def _spaces():
    """The names of each module of the core and of the program, and of each class that it defines."""
    for package in (napkin.core, napkin.program):
        for info in pkgutil.iter_modules(package.__path__):
            module = importlib.import_module(f'{package.__name__}.{info.name}')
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


def test_each_table_of_handlers_by_operation_in_the_core_and_the_program_is_checked():
    tables = {
        f'{where}.{name}': value
        for where, space in _spaces()
        for name, value in space.items()
        if _handlers(value)
    }
    assert {name for name, table in tables.items() if not isinstance(table, ops.Handlers)} == set()
    for consumer in ('derivatives', 'units', 'linear', 'signs', 'evaluation', 'arrays', 'intervals'):
        assert f'napkin.core.{consumer}.TABLE' in tables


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
        ('def linear_part(node):\n    return linear.form(node)', False),
        ('def evaluated(node):\n    return node.op', False),
    ],
)
def test_the_scan_finds_a_second_linear_form_or_sign(snippet, second):
    """A function that gives a linear form, a sign or a coefficient and reads the operation of a node."""
    function = ast.parse(snippet).body[0]
    assert (_analysis(function) and _reads_an_operation(function)) is second


def test_the_scan_finds_a_second_driver_and_an_unchecked_table():
    """A walk that drives a generator itself, and a table of handlers that `ops.handlers` did not check."""
    assert _drives(ast.parse('found = walk.send(value)'))
    assert not _drives(ast.parse('found = next(walk)'))
    table = {'neg': abs, 'pos': abs}
    assert _handlers(table) and not isinstance(table, ops.Handlers)


def test_one_linear_form_and_one_sign_in_the_core_and_the_program():
    paths = [
        *sorted(CORE.rglob('*.py')),
        *sorted((NAPKIN / 'program').rglob('*.py')),
    ]
    named = set()
    for path, tree in _trees(paths):
        if path in HOMES:
            continue
        for node in ast.walk(tree):
            if _analysis(node):
                place = f'{path.relative_to(ROOT)}:{node.name}'
                named.add(place)
                assert not _reads_an_operation(node), (
                    f'{place} reads the operation of a node: ask core/{path.name}'
                )
    # The proofs and the solver ask the core.
    assert {
        'napkin/program/proofs.py:linear',
        'napkin/program/proofs.py:sign',
        'napkin/program/proofs.py:_coefficients',
        'napkin/program/solvers.py:_sign',
    } <= named
