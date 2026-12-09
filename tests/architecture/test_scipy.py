"""The private parts of SciPy have one home: `napkin/engine/continuous/scipy_adapter.py`.

The project allows `scipy>=1.18,<2`, and a minor release of SciPy can change any part of it that is
not public. The adapter holds each use of such a part behind a function with a contract, and
`tests/engine/test_scipy_adapter.py` pins each contract. The tests here read the source of `napkin/`
and of `tests/`. They fail when a test other than the test of the contracts imports a private name of
SciPy (a test reaches it through the adapter, as the engine does), and when a module other than the
adapter:

- imports a private name of SciPy: a name with a part that starts with an underscore in its dotted path
  (`scipy.integrate._ivp.radau`), also through `importlib`;
- reads a private attribute of a solver of SciPy or of the solution of its step (`_estimate_error`;
  the names come from the classes of the installed SciPy);
- reads `vars()` or `__dict__` of a solver. A test of the source cannot know the type of an object, so
  each other module that reads `vars()` or `__dict__` is in `VARS`, with what it reads;
- writes an attribute of a solver (a name `solver`, or an attribute `solver` of another object), other
  than `max_step`, the limit of its next step, which its constructor takes.

They also fail when the adapter makes a solver or steps one: the loop does (`test_loop.py`).
"""

import ast
from pathlib import Path

import numpy as np
import pytest
import scipy.integrate as integrate

ROOT = Path(__file__).resolve().parents[2]
ADAPTER = 'napkin/engine/continuous/scipy_adapter.py'

# The modules other than the adapter that read `vars()` or `__dict__` of an object, and what they read.
# None of these is a SciPy object. A new reader goes in this list with what it reads.
VARS = {
    'napkin/core/units.py': 'a `UnitRegistry`, which a copy takes with a table of its own for what it finds',
    'napkin/engine/failures.py': 'a `SimulationError`, which pickle takes with its kind',
    'napkin/engine/timeline/plan.py': 'a `Plan`: the tables that it makes immutable, and a run copies',
    'napkin/engine/timeline/way.py': 'the classes of a way (`Way.state`)',
    'napkin/program/artifact.py': 'the modules of the program, for their records',
    'napkin/program/canonical.py': 'an object of a class that its caller lists (`saved.OBJECTS`)',
    'napkin/program/record.py': 'a `Record`, for the index of its histories',
}

# The attribute of a solver that a module other than the adapter can set: a setting of its constructor
# that the next step reads.
WRITABLE = {'max_step'}

# The solvers of SciPy: the adapter makes none of them.
SOLVERS = ('Radau', 'DOP853', 'RK45', 'RK23', 'BDF', 'LSODA', 'solve_ivp')


def _modules():
    for path in sorted((ROOT / 'napkin').rglob('*.py')):
        yield path.relative_to(ROOT).as_posix(), ast.parse(path.read_text(), filename=str(path))


def _private(dotted):
    """Whether a dotted name of SciPy has a private part."""
    parts = dotted.split('.')
    return parts[0] == 'scipy' and any(part.startswith('_') for part in parts)


def _imported(tree):
    """The private names of SciPy that a tree imports, with their lines."""
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [(node.lineno, alias.name) for alias in node.names if _private(alias.name)]
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            names = [f'{node.module}.{alias.name}' for alias in node.names]
            found += [(node.lineno, name) for name in names if _private(name)]
        elif isinstance(node, ast.Call) and getattr(node.func, 'attr', getattr(node.func, 'id', None)) in (
            'import_module',
            '__import__',
        ):
            texts = [arg.value for arg in node.args if isinstance(arg, ast.Constant)]
            found += [(node.lineno, text) for text in texts if isinstance(text, str) and _private(text)]
    return found


def _private_attributes():
    """The private attributes of the solvers of SciPy, of the solution of a step and of a whole solution:
    those that their classes define, and those that an instance holds after a step."""

    def private(owner):
        return {name for name in vars(owner) if name.startswith('_') and not name.startswith('__')}

    kinds = [integrate.OdeSolver, integrate.DenseOutput, integrate.OdeSolution]
    names = set()
    for kind in (
        integrate.Radau,
        integrate.DOP853,
        integrate.RK45,
        integrate.RK23,
        integrate.BDF,
        integrate.LSODA,
    ):
        solver = kind(lambda t, y: -y, 0.0, np.ones(2), 1.0)
        solver.step()
        dense = solver.dense_output()
        kinds += [kind, type(dense)]
        names |= private(solver) | private(dense)
    for kind in kinds:
        for owner in kind.__mro__:
            if owner.__module__.startswith('scipy.'):
                names |= private(owner)
    return names


def _attributes(tree, names):
    """The reads of the attributes `names` in a tree, also by `getattr`, `setattr` and `hasattr`."""
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in names:
            found.append((node.lineno, node.attr))
        elif (
            isinstance(node, ast.Call)
            and getattr(node.func, 'id', None) in ('getattr', 'setattr', 'hasattr', 'delattr')
            and len(node.args) > 1
            and isinstance(node.args[1], ast.Constant)
            and node.args[1].value in names
        ):
            found.append((node.lineno, node.args[1].value))
    return found


def _reads_state(tree):
    """Whether a tree reads `vars()` or `__dict__` of an object."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'vars':
            return True
        if isinstance(node, ast.Attribute) and node.attr == '__dict__':
            return True
    return False


def _solver(node):
    """Whether an expression is a solver: a name `solver`, or an attribute `solver` of another object."""
    return (isinstance(node, ast.Name) and node.id == 'solver') or (
        isinstance(node, ast.Attribute) and node.attr == 'solver'
    )


def _targets(target):
    """The single targets of an assignment target: the parts of a tuple or a list, one by one."""
    if isinstance(target, ast.Tuple | ast.List):
        for each in target.elts:
            yield from _targets(each)
    elif isinstance(target, ast.Starred):
        yield from _targets(target.value)
    else:
        yield target


def _written(target):
    """The attribute of a solver that a single target writes, or None: `solver.x`, or an item of it."""
    while isinstance(target, ast.Subscript):
        target = target.value
    if isinstance(target, ast.Attribute) and _solver(target.value):
        return target.attr
    return None


def _writes(tree):
    """The attributes of a solver that a tree writes or deletes, with their lines (see `_solver`)."""
    found = []
    for node in ast.walk(tree):
        targets = []
        if isinstance(node, ast.Assign | ast.Delete):
            targets = node.targets
        elif isinstance(node, ast.AugAssign | ast.AnnAssign):
            targets = [node.target]
        elif (
            isinstance(node, ast.Call)
            and getattr(node.func, 'id', None) in ('setattr', 'delattr')
            and node.args
            and _solver(node.args[0])
        ):
            found.append((node.lineno, ast.unparse(node.args[1]) if len(node.args) > 1 else '?'))
        for target in (single for each in targets for single in _targets(each)):
            attribute = _written(target)
            if attribute is not None and attribute not in WRITABLE:
                found.append((node.lineno, attribute))
    return found


def test_only_the_adapter_imports_a_private_name_of_scipy():
    imported = {name: found for name, tree in _modules() if (found := _imported(tree))}
    others = {name: found for name, found in imported.items() if name != ADAPTER}
    assert not others, f'private names of SciPy imported outside the adapter: {others}'
    # The scan finds such an import: the adapter's test reads one, `scipy.integrate._ivp.radau`.
    test = ROOT / 'tests' / 'engine' / 'test_scipy_adapter.py'
    assert _imported(ast.parse(test.read_text()))


def test_only_the_test_of_the_contracts_imports_a_private_name_of_scipy_among_the_tests():
    imported = {
        path.relative_to(ROOT).as_posix(): found
        for path in sorted((ROOT / 'tests').rglob('*.py'))
        if (found := _imported(ast.parse(path.read_text(), filename=str(path))))
    }
    assert set(imported) == {'tests/engine/test_scipy_adapter.py'}, imported


def test_only_the_adapter_reads_a_private_attribute_of_a_solver_of_scipy():
    names = _private_attributes()
    assert {'_estimate_error', '_step_impl', '_fun'} <= names
    reading = {name: found for name, tree in _modules() if (found := _attributes(tree, names))}
    others = {name: found for name, found in reading.items() if name != ADAPTER}
    assert not others, f'private attributes of SciPy read outside the adapter: {others}'


def test_only_the_adapter_reads_the_state_of_a_solver():
    reading = {name for name, tree in _modules() if _reads_state(tree)}
    assert ADAPTER in reading, 'the adapter copies the state of a solver (`snapshot`)'
    assert reading - {ADAPTER} == set(VARS), (
        'a module reads vars() or __dict__: add it to VARS with what it reads'
    )


def test_only_the_adapter_writes_a_solver():
    writing = {name: found for name, tree in _modules() if (found := _writes(tree))}
    assert ADAPTER in writing, 'the scan finds the writes of the adapter (`end_at`, `retry_shorter`)'
    others = {name: found for name, found in writing.items() if name != ADAPTER}
    assert not others, f'attributes of a solver written outside the adapter: {others}'


@pytest.mark.parametrize(
    ('snippet', 'scan'),
    [
        ('from scipy.integrate._ivp.radau import C', 'imports'),
        ("radau = importlib.import_module('scipy.integrate._ivp.radau')", 'imports'),
        ('error = solver._estimate_error(K, h)', 'reads'),
        ("step = getattr(solver, '_step_impl')", 'reads'),
        ('state = vars(solver).copy()', 'state'),
        ('solver.t_bound = end', 'writes'),
        ('way.solver.h_abs = h', 'writes'),
    ],
)
def test_the_scan_finds_a_second_home_of_a_private_part_of_scipy(snippet, scan):
    """A module that imports a private part of SciPy, reads one, reads the state of a solver or writes
    it: each scan finds its own."""
    tree = ast.parse(snippet)
    found = {
        'imports': bool(_imported(tree)),
        'reads': bool(_attributes(tree, _private_attributes())),
        'state': _reads_state(tree),
        'writes': bool(_writes(tree)),
    }
    assert {name for name, hit in found.items() if hit} == {scan}


def test_the_adapter_makes_no_solver_and_steps_none():
    tree = ast.parse((ROOT / ADAPTER).read_text())
    calls = [node.func for node in ast.walk(tree) if isinstance(node, ast.Call)]
    called = {getattr(func, 'attr', getattr(func, 'id', None)) for func in calls}
    assert not called & {*SOLVERS, 'step', 'dense_output'}, 'the loop makes and steps the solvers'
