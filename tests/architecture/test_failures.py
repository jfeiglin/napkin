"""The failures of the engine have one home: `napkin/engine/failures.py`.

A run stops with a `SimulationError` whose kind is one of `KINDS`, and the engine defines its exception
types there. The tests here fail when a module of the engine defines another exception type, when a
failure has no kind or a kind that `KINDS` does not have, when the table of the kinds in
docs/engine/README.md does not give each kind with its words, and when the message of a failure rounds
a number (`{t:g}`) instead of writing its digits (`napkin.core.errors.digits`).

A check of the engine on its own work that fails is a fault of the engine (`InternalFault`), not a
failure of the program. The tests here also fail when a module of the engine asserts (`assert`,
`AssertionError`), when it makes a `ValueError` where no public function refuses an argument
(`ARGUMENTS`) or a `SimulationError` of the kind `internal`, when a handler other than the boundary
of a run catches a fault (`HANDLERS`), and when a fault does not stop a run with the kind `internal`
(at 0 h where the plan meets it), or does not leave `Plan.of` and `methods_for` as it is.
"""

import ast
import builtins
import importlib
import pickle
import re
from pathlib import Path

import pytest

from napkin.core.errors import ExpressionError
from napkin.engine import methods_for, run
from napkin.engine.failures import KINDS, InternalFault, SimulationError, kind_of
from napkin.engine.timeline import Plan
from napkin.engine.timeline.books import Books
from napkin.engine.timeline.ways import Ways
from napkin.program import build
from napkin.program.config import Configuration, Request

ROOT = Path(__file__).resolve().parents[2]
ENGINE = ROOT / 'napkin' / 'engine'

# The exception types that modules of the engine other than failures.py define, and why each stays
# there for now. Each is a signal that the engine catches itself, or the type of a package that will
# remove it. A new exception type of the engine goes in failures.py, or in this list with its reason.
ELSEWHERE = {
    # A breakpoint that stops a run, which `Run._go` turns into a checkpoint (package V1 owns the file).
    'napkin.engine.timeline.checkpoints.Stopped': 'a signal',
    # The record that the budget of pieces stops, which `Run._go` gives (its failure: record_budget).
    'napkin.engine.timeline.record.HistoryFull': 'a signal',
    # A value that a calculation reads before it has one: the reader calculates it first.
    'napkin.engine.timeline.plan.Pending': 'a signal',
    'napkin.engine.timeline.plan._Unnamed': 'a signal',
    'napkin.engine.timeline.record._NeedsHistory': 'a signal',
    'napkin.engine.timeline.record._Pending': 'a signal',
    'napkin.engine.timeline.sparse._RateSample': 'a signal',
    # The solve library imports of the engine only its numbers (`numerics`), not its failures: it has
    # its own failure, with its own names (solve/failures.py), which a declared solver gives the kind
    # solve_failed, and its own signals.
    'napkin.engine.solve.failures.SolveFailure': 'the solve library',
    'napkin.engine.solve.distance.Unconverged': 'the solve library',
    'napkin.engine.solve.distance._Inaccurate': 'the solve library',
    'napkin.engine.solve.exact.Singular': 'the solve library',
}


def _modules():
    for path in sorted(ENGINE.rglob('*.py')):
        parts = path.relative_to(ROOT).with_suffix('').parts
        yield '.'.join(parts[:-1] if parts[-1] == '__init__' else parts)


def _sources(*folders):
    for folder in folders:
        for path in sorted((ROOT / folder).rglob('*.py')):
            if path != Path(__file__).resolve():  # this file makes failures with no kind on purpose
                yield path, ast.parse(path.read_text(), str(path))


def _exception_types(name, namespace):
    """The exception types that the module `name` defines, by their full names; `namespace` is what it
    holds."""
    return {
        f'{name}.{value.__qualname__}'
        for value in namespace.values()
        if isinstance(value, type) and issubclass(value, BaseException) and value.__module__ == name
    }


def test_the_engine_defines_its_exception_types_in_failures():
    found = set()
    for name in _modules():
        found |= _exception_types(name, vars(importlib.import_module(name)))
    others = {name for name in found if not name.startswith('napkin.engine.failures.')}
    assert sorted(others - set(ELSEWHERE)) == []
    assert sorted(set(ELSEWHERE) - others) == []  # a name that is gone leaves the list too


def _kind(call, path):
    """The problem with the kind of a `SimulationError(...)` call, or None. A kind is a name of KINDS,
    the kind of the error that the call wraps (`problem.kind`), `kind_of(problem)`, or in saved.py
    the kind that a checkpoint saved."""
    given = next((keyword.value for keyword in call.keywords if keyword.arg == 'kind'), None)
    if given is None:
        return 'no kind'
    if isinstance(given, ast.Constant):
        return None if given.value in KINDS else f'the kind {given.value!r}, which KINDS does not have'
    if isinstance(given, ast.Attribute) and given.attr == 'kind':
        return None
    if isinstance(given, ast.Call) and getattr(given.func, 'id', None) == 'kind_of':
        return None
    if isinstance(given, ast.Subscript) and path == ENGINE / 'timeline' / 'saved.py':
        return None
    return f'a kind that is not a name of KINDS: {ast.unparse(given)}'


def test_each_failure_has_a_kind_of_kinds():
    problems, calls = [], 0
    for path, tree in _sources('napkin', 'tests'):
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if getattr(node.func, 'id', getattr(node.func, 'attr', None)) != 'SimulationError':
                continue
            calls += 1
            problem = _kind(node, path)
            if problem is not None:
                problems.append(f'{path.relative_to(ROOT)}:{node.lineno}: {problem}')
    assert problems == []
    assert calls > 80  # the walk finds the failures of the engine


def test_each_failure_entry_that_the_code_writes_has_a_kind_of_kinds():
    """An entry that a record writes itself (the stop of the budget of pieces) names its kind as data:
    `('kind', name)`."""
    written = []
    for path, tree in _sources('napkin'):
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Tuple)
                and len(node.elts) == 2
                and all(isinstance(each, ast.Constant) for each in node.elts)
                and node.elts[0].value == 'kind'
            ):
                written.append((path.relative_to(ROOT).as_posix(), node.elts[1].value))
    assert ('napkin/program/record.py', 'record_budget') in written
    assert [found for found in written if found[1] not in KINDS] == []


def test_the_scan_finds_an_exception_type_outside_failures_and_a_failure_with_no_kind():
    """A second home of the failures: a module of the engine that defines an exception type of its own,
    and a failure with no kind or with a kind that `KINDS` does not have."""
    name = 'napkin.engine.timeline.snippet'
    namespace = {
        'Outside': type('Outside', (ValueError,), {'__module__': name}),
        'Note': type('Note', (), {'__module__': name}),
        'SimulationError': SimulationError,
    }
    found = _exception_types(name, namespace)
    assert found == {f'{name}.Outside'} and not found & set(ELSEWHERE)
    snippet = (
        "SimulationError('a', kind='frozen')\nSimulationError('b')\nSimulationError('c', kind='no such kind')"
    )
    calls = [node for node in ast.walk(ast.parse(snippet)) if isinstance(node, ast.Call)]
    assert [_kind(call, ENGINE / 'snippet.py') for call in calls] == [
        None,
        'no kind',
        "the kind 'no such kind', which KINDS does not have",
    ]


def test_a_failure_needs_a_kind_of_kinds():
    with pytest.raises(TypeError):
        SimulationError('a failure')
    with pytest.raises(ValueError, match="no failure has the kind 'no such kind'"):
        SimulationError('a failure', kind='no such kind')
    error = SimulationError('a failure', kind='frozen', details={'violations': (('a', 'inflow', 'b'),)})
    assert (str(error), error.kind, error.details) == (
        'a failure',
        'frozen',
        {'violations': (('a', 'inflow', 'b'),)},
    )
    assert error.diagnostics == [{'severity': 'error', 'message': 'a failure'}]
    assert SimulationError('a failure', kind='internal').details == {}


def test_a_failure_goes_through_pickle_whole():
    """A run in a process of a pool gives its failure back through pickle (`study._pool`)."""
    error = SimulationError('a failure', [{'code': 'x'}], kind='frozen', details={'violations': ((1, 2, 3),)})
    copy = pickle.loads(pickle.dumps(error))
    assert type(copy) is SimulationError
    assert (str(copy), copy.kind, copy.details, copy.diagnostics) == (
        str(error),
        error.kind,
        error.details,
        error.diagnostics,
    )


# The functions of the engine that make a `ValueError`, each with its reason: a public function that
# refuses an argument of its caller. Every other check of the engine on its own work is a failure of
# the kind `internal`, and no module of the engine asserts (no `assert`, no `AssertionError`).
_LIBRARY = (
    'the solve library refuses an argument of its API: it imports no failure of the engine, and a '
    'declared solver gives what it refuses the kind solve_refused (`declared.py`)'
)
ARGUMENTS = {
    'napkin/engine/estimators.py::mean_interval': 'fewer than two samples',
    'napkin/engine/estimators.py::quantile_interval': 'a quantile outside 0 to 1',
    'napkin/engine/failures.py::SimulationError.__init__': 'a kind that KINDS does not have',
    'napkin/engine/field.py::Field.__init__': 'a program whose rates the field does not read (`vector_field`)',
    'napkin/engine/report.py::Lag.__post_init__': 'a lag that is no interval of delays',
    'napkin/engine/report.py::report': 'a time outside the run, or a lag of a path that the report does not read',
    'napkin/engine/sampling.py::SamplingSettings.__post_init__': 'a number of samples or a seed outside its range',
    'napkin/engine/solve/failures.py::SolveFailure.__init__': (
        'a name that the failures of the solve library do not have: it imports no failure of the engine'
    ),
    'napkin/engine/solve/problem.py::Problem.unknowns': _LIBRARY,
    'napkin/engine/solve/problem.py::Problem.rows': _LIBRARY,
    'napkin/engine/solve/problem.py::Problem._new_rows': _LIBRARY,
    'napkin/engine/solve/problem.py::Problem.positive_parts': _LIBRARY,
    'napkin/engine/solve/problem.py::Problem.minimize': _LIBRARY,
    'napkin/engine/solve/problem.py::Problem._claim': _LIBRARY,
    'napkin/engine/solve/problem.py::_register': _LIBRARY,
    'napkin/engine/solve/problem.py::_terms': _LIBRARY,
    'napkin/engine/solve/problem.py::_numbers': _LIBRARY,
    'napkin/engine/study.py::configurations': 'runs that are a text, or that name a run two times',
    'napkin/engine/study.py::run_all': 'a number of jobs that is no whole number from 1',
    'napkin/engine/uncertainty.py::monte_carlo': 'a study of no path or at no time, or a time outside the run',
}


def _checks(tree):
    """The checks of a module that are no failure of a run: (line, the functions and the classes around
    it, what) for each `assert`, each name of `AssertionError`, and each `ValueError` that the module
    makes (`raise ValueError`, `ValueError(...)`). A `ValueError` that it catches is none."""
    found = []

    def visit(node, names):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            names = (*names, node.name)
        where = '.'.join(names)
        made = node.func if isinstance(node, ast.Call) else node.exc if isinstance(node, ast.Raise) else None
        if isinstance(node, ast.Assert):
            found.append((node.lineno, where, 'assert'))
        elif isinstance(node, ast.Name) and node.id == 'AssertionError':
            found.append((node.lineno, where, 'AssertionError'))
        elif getattr(made, 'id', None) == 'ValueError':
            found.append((node.lineno, where, 'ValueError'))
        for child in ast.iter_child_nodes(node):
            visit(child, names)

    visit(tree, ())
    return found


def test_the_engine_asserts_nothing_and_makes_a_value_error_only_for_an_argument():
    found, made = [], set()
    for path, tree in _sources('napkin/engine'):
        rel = path.relative_to(ROOT).as_posix()
        for line, where, what in _checks(tree):
            if what == 'ValueError' and f'{rel}::{where}' in ARGUMENTS:
                made.add(f'{rel}::{where}')
            else:
                found.append(f'{rel}:{line} ({where}): {what}')
    assert found == []
    assert sorted(set(ARGUMENTS) - made) == []  # a function that makes none leaves the list


@pytest.mark.parametrize(
    ('body', 'found'),
    [
        ('assert x > 0', [('f', 'assert')]),
        ("raise AssertionError('a defect')", [('f', 'AssertionError')]),
        ("return AssertionError('a defect')", [('f', 'AssertionError')]),
        ("raise ValueError('an argument')", [('f', 'ValueError')]),
        ('raise ValueError', [('f', 'ValueError')]),
        ("problem = ValueError('an argument')", [('f', 'ValueError')]),
        ("def g():\n    raise ValueError('an argument')", [('f.g', 'ValueError')]),
        ("raise InternalFault('a defect')", []),
        ('try:\n    g()\nexcept ValueError:\n    pass', []),
    ],
)
def test_the_scan_finds_an_assertion_and_a_value_error(body, found):
    tree = ast.parse('def f():\n' + ''.join(f'    {line}\n' for line in body.split('\n')))
    assert [(where, what) for _, where, what in _checks(tree)] == found


# The handlers of the engine that catch a fault of the engine (`InternalFault`), each with its reason.
# Any other handler lets it leave: one that catches every exception tests it first and raises it
# again (`if isinstance(problem, InternalFault): raise`).
HANDLERS = {
    'napkin/engine/timeline/__init__.py::run': (
        'the boundary of a run at its plan: a failure of the kind internal at 0 h (`run.refused`)'
    ),
    'napkin/engine/timeline/run.py::Run._go': 'the boundary of a run: a failure of the kind internal',
}


def _faults(tree, home=False):
    """What a module does with a fault of the engine, other than to make one or let it leave: (line,
    the functions and the classes around it, what) for each `SimulationError` of the kind `internal`
    that it makes, each handler that names `InternalFault`, and each other use of the name. The home
    of the fault (`home`, failures.py) uses the name as it likes."""
    found, allowed = [], set()

    def visit(node, names):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            names = (*names, node.name)
        where = '.'.join(names)
        if isinstance(node, ast.Call):
            if getattr(node.func, 'id', None) == 'InternalFault':
                allowed.add(node.func)
            given = next((keyword.value for keyword in node.keywords if keyword.arg == 'kind'), None)
            if (
                getattr(node.func, 'id', None) == 'SimulationError'
                and getattr(given, 'value', None) == 'internal'
            ):
                found.append((node.lineno, where, 'a SimulationError of the kind internal'))
        elif isinstance(node, ast.ExceptHandler) and node.type is not None:
            named = [each for each in ast.walk(node.type) if getattr(each, 'id', None) == 'InternalFault']
            allowed.update(named)
            if named:
                found.append((node.lineno, where, 'a handler of InternalFault'))
        elif (
            isinstance(node, ast.If)
            and isinstance(node.test, ast.Call)
            and getattr(node.test.func, 'id', None) == 'isinstance'
            and len(node.body) == 1
            and isinstance(node.body[0], ast.Raise)
            and node.body[0].exc is None
        ):
            allowed.update(ast.walk(node.test))  # a test that raises the fault again
        elif isinstance(node, ast.Name) and node.id == 'InternalFault' and node not in allowed and not home:
            found.append((node.lineno, where, 'a use of InternalFault'))
        for child in ast.iter_child_nodes(node):
            visit(child, names)

    visit(tree, ())
    return found


def test_no_handler_of_the_engine_takes_a_fault_and_no_failure_is_of_the_kind_internal():
    """A fault of the engine is no failure of a run that a handler of the engine takes as an answer,
    as a value or as a step to try again: only the boundary of a run catches it (`HANDLERS`)."""
    found, caught = [], set()
    for path, tree in _sources('napkin/engine'):
        rel = path.relative_to(ROOT).as_posix()
        for line, where, what in _faults(tree, home=path == ENGINE / 'failures.py'):
            if what == 'a handler of InternalFault' and f'{rel}::{where}' in HANDLERS:
                caught.add(f'{rel}::{where}')
            else:
                found.append(f'{rel}:{line} ({where}): {what}')
    assert found == []
    assert sorted(set(HANDLERS) - caught) == []  # a handler that is gone leaves the list


@pytest.mark.parametrize(
    ('body', 'found'),
    [
        ("raise InternalFault('a defect')", []),
        ("return InternalFault('a defect')", []),
        (
            "raise SimulationError('a defect', kind='internal')",
            [('f', 'a SimulationError of the kind internal')],
        ),
        ("raise SimulationError('a defect', kind='frozen')", []),
        ('try:\n    g()\nexcept InternalFault:\n    pass', [('f', 'a handler of InternalFault')]),
        (
            'try:\n    g()\nexcept (*FAILURES, InternalFault):\n    pass',
            [('f', 'a handler of InternalFault')],
        ),
        (
            'try:\n    g()\nexcept Exception as problem:\n    if isinstance(problem, InternalFault):\n        raise',
            [],
        ),
        (
            'try:\n    g()\nexcept Exception as problem:\n    if isinstance(problem, InternalFault):\n        return',
            [('f', 'a use of InternalFault')],
        ),
        ('FAILURES = (SimulationError, InternalFault)', [('f', 'a use of InternalFault')]),
    ],
)
def test_the_scan_finds_a_handler_of_a_fault_and_a_failure_of_the_kind_internal(body, found):
    tree = ast.parse('def f():\n' + ''.join(f'    {line}\n' for line in body.split('\n')))
    assert [(where, what) for _, where, what in _faults(tree)] == found


def test_a_fault_of_the_engine_is_no_error_that_a_handler_of_the_engine_catches():
    """A fault is no failure of a run and no error that the engine catches to choose what it does next;
    it has the kind `internal`, and what a failure gives to the record and to a report; it goes
    through pickle whole (`study._pool`)."""
    fault = InternalFault('a defect')
    assert not isinstance(fault, SimulationError | ValueError | ArithmeticError | LookupError | RuntimeError)
    assert (kind_of(fault), fault.kind, fault.details) == ('internal', 'internal', {})
    assert fault.diagnostics == [{'severity': 'error', 'message': 'a defect'}]
    copy = pickle.loads(pickle.dumps(fault))
    assert type(copy) is InternalFault
    assert (str(copy), copy.kind, copy.details, copy.diagnostics) == (
        str(fault),
        fault.kind,
        fault.details,
        fault.diagnostics,
    )


# The plain errors of Python that a defect of the engine raises. An evaluation of a model raises an
# `ExpressionError` or an `ArithmeticError` (a number outside the domain of its function is one,
# `evaluation.DomainError`), so no handler of a failure of the model takes a plain error: it would stop a
# run with the kind `evaluation` in place of `internal`, or show a value as unavailable with the message
# of a defect.
PLAIN_ERRORS = (ValueError, LookupError, KeyError)
# The handlers of a failure of the model that still take a plain error, each with its reason, by where
# the error is written: a tuple of the module (`FAILURES`), or the function of the handler.
PLAIN = {
    'napkin/engine/continuous/rate_guard.py::_UNPROVED': (
        'ValueError, LookupError: a proof of a bound that cannot read a value gives up, and the step '
        'goes on without it; and a fixed input that has no value on a branch that the run does not '
        'take leaves its rate unproved (`RateGuard.__init__`)'
    ),
    'napkin/engine/timeline/declared.py::_UNREAD': (
        'ValueError, LookupError: a probe of a switch gives up where the state cannot read the switch, '
        'or where a side has no answer'
    ),
    'napkin/engine/timeline/former.py::Former.same': (
        'ValueError, LookupError: a read of a kept problem that fails at the new time gives up the kept '
        'problem, and the problem is formed again, which raises the same error with its words'
    ),
    'napkin/engine/timeline/floors.py::UNRESOLVED': (
        'KeyError, LookupError, ValueError: resolving a path or a read on a member that no occurrence '
        'holds yet raises them, and such a read counts with the size of its unit'
    ),
}


def _plain_catches(tree, scope):
    """Where a handler of a failure of the model takes a plain error (`PLAIN_ERRORS`): (line, where, the
    class that takes it) for each one. The rule reads the classes, not their names: each name of the
    handler resolves in the module (`scope`, its globals at run time), also an imported tuple
    (`*UNREAD`, `failures.UNREAD`), and a class takes an error that is it or derives from it. Such a
    handler takes a `SimulationError` and an `ExpressionError` by classes of theirs or above them, but
    not by `Exception` (`except (*UNREAD, SimulationError)`, `except (SimulationError, ValueError)`): it
    takes a failure of the run or of an expression, to stop the run with it, to take a step again, or to
    hold a value as unavailable. A handler that gives up a shortcut where a value cannot be read (a near
    tie, an exact root) takes no `SimulationError`. A plain error is found where it is written: in a
    tuple of the module, by the name of the tuple, or in the handler (also through an imported tuple),
    by its function."""
    tuples = {
        node.targets[0].id: node.value
        for node in tree.body
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and isinstance(node.value, ast.Tuple)
    }

    def value(node):
        if isinstance(node, ast.Name):
            return scope[node.id] if node.id in scope else getattr(builtins, node.id, None)
        if isinstance(node, ast.Attribute):
            base = value(node.value)
            return getattr(base, node.attr, None) if base is not None else None
        return None

    def classes(node, where, seen):
        """(class, where it is written, line) of each class that an expression of a handler names."""
        if isinstance(node, ast.Tuple):
            for each in node.elts:
                yield from classes(each, where, seen)
        elif isinstance(node, ast.Starred):
            yield from classes(node.value, where, seen)
        elif isinstance(node, ast.Name) and node.id in tuples and node.id not in seen:
            yield from classes(tuples[node.id], node.id, seen | {node.id})
        else:
            found = value(node)
            for each in found if isinstance(found, tuple) else (found,):
                if isinstance(each, type) and issubclass(each, BaseException):
                    yield each, where, node.lineno

    def takes(caught, error, everything=True):
        return any(
            issubclass(error, each) and (everything or each not in (Exception, BaseException))
            for each, _, _ in caught
        )

    found = set()

    def visit(node, path):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            path = (*path, node.name)
        if isinstance(node, ast.ExceptHandler) and node.type is not None:
            caught = list(classes(node.type, '.'.join(path), frozenset()))
            if takes(caught, SimulationError, False) and takes(caught, ExpressionError, False):
                found.update(
                    (line, where, each.__name__)
                    for each, where, line in caught
                    if any(issubclass(error, each) for error in PLAIN_ERRORS)
                )
        for child in ast.iter_child_nodes(node):
            visit(child, path)

    visit(tree, ())
    return sorted(found)


def test_no_handler_of_a_failure_of_the_model_takes_a_plain_error():
    found, kept = [], set()
    for path, tree in _sources('napkin/engine'):
        rel = path.relative_to(ROOT).as_posix()
        module = '.'.join(path.relative_to(ROOT).with_suffix('').parts).removesuffix('.__init__')
        for line, where, name in _plain_catches(tree, vars(importlib.import_module(module))):
            if f'{rel}::{where}' in PLAIN:
                kept.add(f'{rel}::{where}')
            else:
                found.append(f'{rel}:{line} ({where}): {name}')
    assert found == []
    assert sorted(set(PLAIN) - kept) == []  # a handler that takes none leaves the list


@pytest.mark.parametrize(
    ('body', 'found'),
    [
        (
            'try:\n    g()\nexcept (SimulationError, ExpressionError, ValueError):\n    pass',
            [('f', 'ValueError')],
        ),
        ('try:\n    g()\nexcept (ExpressionError, ArithmeticError, SimulationError):\n    pass', []),
        ('try:\n    g()\nexcept (*FAILURES, TypeError):\n    pass', [('FAILURES', 'LookupError')]),
        ('try:\n    g()\nexcept FAILURES:\n    pass', [('FAILURES', 'LookupError')]),
        # A shortcut that gives up where a value cannot be read takes no failure of the run.
        ('try:\n    g()\nexcept (ExpressionError, ArithmeticError, LookupError):\n    pass', []),
        # The one list of what a read raises, with a failure of the run.
        (
            'try:\n    g()\nexcept (*UNREAD, SimulationError):\n    pass',
            [('f', 'LookupError'), ('f', 'ValueError')],
        ),
        (
            'try:\n    g()\nexcept (*failures.UNREAD, failures.SimulationError):\n    pass',
            [('f', 'LookupError'), ('f', 'ValueError')],
        ),
        # A plain error that takes an `ExpressionError` too.
        ('try:\n    g()\nexcept (SimulationError, ValueError):\n    pass', [('f', 'ValueError')]),
        (
            'try:\n    g()\nexcept (SimulationError, ExpressionError, Exception):\n    pass',
            [('f', 'Exception')],
        ),
        # No failure of the model: `Exception` alone takes it, and is no handler of it.
        ('try:\n    g()\nexcept Exception:\n    pass', []),
    ],
)
def test_the_scan_finds_a_plain_error_that_a_handler_of_a_failure_of_the_model_takes(body, found):
    module = (
        'from napkin.core.errors import ExpressionError\n'
        'from napkin.engine import failures\n'
        'from napkin.engine.failures import UNREAD, SimulationError\n'
        'FAILURES = (ExpressionError, LookupError, SimulationError)\n\n\ndef f():\n'
    )
    tree = ast.parse(module + ''.join(f'    {line}\n' for line in body.split('\n')))
    scope = {}
    exec(compile(ast.Module(tree.body[:3], []), '<text>', 'exec'), scope)
    assert sorted((where, name) for _, where, name in _plain_catches(tree, scope)) == found


def _tank():
    """A builder of a tank of 10 L, and of a pipe out of it at 3 L/h."""
    builder = build.Builder({'L': {'volume': 1}, 'h': {'time': 1}})
    builder.entity('s0', build.value('water', 'L', 10, lower=0, upper=10))
    builder.entity('a', build.flow('pipe', build.named('s0').water, build.SINK, request=build.q(3, 'L/h')))
    return builder


def test_a_fault_that_a_run_meets_stops_it_there_with_the_kind_internal(monkeypatch):
    """The boundary of a run (`Run._go`) gives a fault of the engine that the run meets as it goes as
    the failure of the run, of the kind `internal`, with the record so far."""
    program, configuration = _tank().finish(), Configuration(Request(4))
    whole = run(program, configuration)
    assert whole.failure is None
    step = Books.step

    def failing(self, t):
        if t > 0:
            raise InternalFault('the books fail')
        step(self, t)

    monkeypatch.setattr(Books, 'step', failing)
    record = run(program, configuration)
    failure = record.failure
    assert failure.t > 0 and (failure.kind, failure.detail('kind')) == ('failure', 'internal')
    assert record.histories and record.trace[-1] == failure


def test_a_check_of_the_plan_that_fails_stops_the_run_at_0_h_with_the_kind_internal():
    """A formula reads a path that names nothing: the check of a program refuses it, and a test gives
    the plan the program unchecked (`Builder.program`). The plan finds it in its check of what the
    check of the program holds: a fault of the engine, not a refusal of the plan, which leaves
    `Plan.of` as it is. A run gives it as its failure, of the kind `internal`, at 0 h with no history
    (`run.refused`), as it gives any other failure of its plan."""
    builder = _tank()
    builder.entity('m', build.value('seen', 'L', build.formula(build.named('nobody').water)))
    program, configuration = builder.program(), Configuration(Request(4))
    with pytest.raises(InternalFault) as stopped:
        Plan.of(program, configuration)
    assert 'm.seen' in str(stopped.value)
    record = run(program, configuration)
    failure = record.failure
    assert (failure.t, failure.kind, failure.detail('kind')) == (0, 'failure', 'internal')
    assert 'm.seen' in failure.detail('message')
    assert record.histories == () and record.trace == (failure,)


def test_a_check_of_the_engine_that_fails_is_no_method_that_cannot_hold_a_set(monkeypatch):
    """`methods_for` leaves out a method on which a run stops at its start, but a fault of the engine
    is no limit of the method: it leaves `methods_for` as it is."""
    program, configuration = _tank().finish(), Configuration(Request(4))
    assert methods_for(program, configuration)['a.pipe']

    def failing(error):
        def integration(self, sets):
            raise error

        return integration

    monkeypatch.setattr(
        Ways, 'integration', failing(SimulationError('a set cannot start', kind='method_cannot_hold'))
    )
    assert methods_for(program, configuration) == {'a.pipe': ()}
    monkeypatch.setattr(Ways, 'integration', failing(InternalFault('a set cannot start')))
    with pytest.raises(InternalFault):
        methods_for(program, configuration)


def test_the_engine_docs_give_each_kind_with_its_words():
    text = (ROOT / 'docs' / 'engine' / 'README.md').read_text()
    section = text.split('\n## When a run stops\n', 1)[1].split('\n## ', 1)[0]
    rows = re.findall(r'^\| `([a-z_]+)` \| (.+) \|$', section, flags=re.MULTILINE)
    assert rows == list(KINDS.items())


# The errors whose words are the message of a failure of a run, or a part of it: a fault of the
# engine, an expression that cannot be evaluated, a part that the engine does not run, and a failure
# of the solve library, whose words are in the message of `solve_failed`.
MESSAGES = {'SimulationError', 'InternalFault', 'ExpressionError', 'Outside', 'SolveFailure'}
# A format spec that rounds a number: a precision (`.3`), or the type of a float (`g`, `e`, `f`, `%`).
ROUNDS = re.compile(r'\.\d|[eEfFgGn%]$')


def _rounded(tree):
    """The numbers that the message of a failure rounds with a format spec (`{t:g}`, `{x:.3g}`), as
    (line, the number as written). A message is what a call of an error of `MESSAGES` is given, with
    what the names that it reads hold where its function binds them (`said = f'...'`, `lines.append(
    f'...')`): a function's names only, so a text of a report is not a message."""
    functions = (ast.FunctionDef, ast.AsyncFunctionDef)
    top = ast.Module([each for each in tree.body if not isinstance(each, (*functions, ast.ClassDef))], [])
    found = set()
    for scope in [top, *(node for node in ast.walk(tree) if isinstance(node, functions))]:
        bound, work = {}, []
        for node in ast.walk(scope):
            if isinstance(node, ast.Assign | ast.AugAssign | ast.AnnAssign) and node.value is not None:
                for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    if isinstance(target, ast.Name):
                        bound.setdefault(target.id, []).append(node.value)
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, 'id', getattr(node.func, 'attr', None))
            if name in MESSAGES:
                work += node.args
            elif name in ('append', 'extend', 'insert') and isinstance(node.func.value, ast.Name):
                bound.setdefault(node.func.value.id, []).extend(node.args)
        followed = set()
        while work:
            for node in ast.walk(work.pop()):
                if isinstance(node, ast.FormattedValue) and node.format_spec is not None:
                    spec = ''.join(
                        each.value for each in node.format_spec.values if isinstance(each, ast.Constant)
                    )
                    if ROUNDS.search(spec):
                        found.add((node.lineno, ast.unparse(node.value)))
                elif isinstance(node, ast.Name) and node.id in bound and node.id not in followed:
                    followed.add(node.id)
                    work += bound[node.id]
    return sorted(found)


def test_a_failure_writes_each_number_with_its_digits():
    """A message of a failure writes a number, a time above all, with the digits that tell it from every
    other float (`napkin.core.errors.digits`): `:g` writes two times one rounding apart alike, and a
    precision drops the digits that tell two numbers apart."""
    found, calls = [], 0
    for path, tree in _sources('napkin/engine'):
        calls += sum(
            isinstance(node, ast.Call)
            and getattr(node.func, 'id', getattr(node.func, 'attr', None)) in MESSAGES
            for node in ast.walk(tree)
        )
        found += [f'{path.relative_to(ROOT)}:{line}: {{{number}}}' for line, number in _rounded(tree)]
    assert found == []
    assert calls > 100  # the walk finds the failures of the engine


@pytest.mark.parametrize(
    ('body', 'rounded'),
    [
        ("raise SimulationError(f'it stops at {t:g} h', kind='frozen')", ['t']),
        ("raise ExpressionError(f'no member has a key at or below {x:.3g}')", ['x']),
        (
            "said = f'the residual {gap:.1e}'\nraise SimulationError(f'it fails: {said}', kind='internal')",
            ['gap'],
        ),
        ("lines = []\nlines.append(f'{a:.17g} h')\nraise Outside('; '.join(lines))", ['a']),
        ("return SolveFailure(NUMERICAL, step, f'the answer reads {value:.9g}')", ['value']),
        ("raise SimulationError(f'it stops at {digits(t)} h', kind='frozen')", []),
        ("note = f'at {t:g} h'\nraise SimulationError('it stops', kind='frozen')", []),
        ("raise ValueError(f'a report reads times up to {horizon:g} h')", []),
        ("raise SimulationError(f'{name!r} after {count:d} rounds', kind='round_limit')", []),
    ],
)
def test_the_scan_finds_a_number_that_the_message_of_a_failure_rounds(body, rounded):
    tree = ast.parse('def f():\n' + ''.join(f'    {line}\n' for line in body.split('\n')))
    assert [number for _, number in _rounded(tree)] == rounded


# The tests that match the words of a failure, each with its reason. Every other test reads the kind
# of a failure (`failure.detail('kind')`, `error.kind`), and at most the names of the program that its
# message gives (`'tank.water' in message`): the words change with the text of a message, the rule
# that stopped the run does not.
_TEXT = 'the text of the message is what it tests'
_SWITCHES = (
    'the message names the switches as the trace does (`surfaces.text`), and the case of '
    '`sliding_undetermined` that stops the run, only in its words'
)
WORDS = {
    'tests/core/test_notation.py::test_each_message_that_quotes_an_expression_writes_it_as_the_model_does': (
        _TEXT
    ),
    'tests/model/test_build.py::test_an_error_of_a_stage_stops_the_run_with_its_expression_occurrence_and_time': (
        _TEXT
    ),
    'tests/model/test_analysis.py::test_a_bound_that_cannot_be_a_number_stops_the_run_and_names_its_expression': (
        _TEXT
    ),
    'tests/engine/test_occurrences.py::test_the_limit_of_active_occurrences_names_the_oldest_and_where_it_waits': (
        _TEXT
    ),
    'tests/engine/test_frozen_numerical_prefix.py::test_every_grouped_violation_is_ordered_and_the_text_truncates_at_five': (
        _TEXT
    ),
    'tests/engine/test_record.py::test_a_collection_assigned_in_a_stage_is_refused_with_the_reason_of_the_spec': (
        _TEXT
    ),
    'tests/engine/test_refusals.py::test_a_formula_that_reads_a_capacity_left_out_among_flows_that_change_names_the_member': (
        _TEXT
    ),
    'tests/engine/test_surfaces.py::test_switches_that_rest_at_once_with_no_unique_average_stop_the_run_by_name': (
        _SWITCHES
    ),
    'tests/engine/test_surfaces.py::test_two_switches_on_one_surface_have_no_unique_average_and_stop_the_run_by_name': (
        _SWITCHES
    ),
}
# The methods of a text that look for words in it, or cut it at them (`message.split(' h: ')`).
SEARCHES = (
    'startswith',
    'endswith',
    'find',
    'rfind',
    'index',
    'rindex',
    'count',
    'removeprefix',
    'removesuffix',
    'split',
    'rsplit',
    'partition',
    'rpartition',
)


def _simulation_error(node):
    return node is not None and 'SimulationError' in ast.unparse(node)


def _text(node, texts):
    """Whether an expression gives words: a string, an f-string or a name bound to one, apart from a
    name of the program (`_path`). The arguments of a call are not looked into: a test may compare a
    message with what the engine's own text gives (`surfaces.no_rates`)."""
    if isinstance(node, ast.Constant):
        return isinstance(node.value, str) and not _path(node.value)
    if isinstance(node, ast.JoinedStr):
        return not _path(''.join(each.value for each in node.values if isinstance(each, ast.Constant)))
    if isinstance(node, ast.Name):
        return node.id in texts
    if isinstance(node, ast.BinOp):
        return _text(node.left, texts) or _text(node.right, texts)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        return _text(node.func.value, texts)
    return isinstance(node, ast.Tuple | ast.List | ast.Set) and any(_text(each, texts) for each in node.elts)


def _path(text):
    """A name or a path of the program, or nothing: no space, and a dot, a `#`, a `[`, a `_` or a digit
    (`'tank.water'`, `'target0'`), which a word of a message does not have."""
    marks = '.#[_0123456789'
    return text == '' or (not any(each.isspace() for each in text) and any(mark in text for mark in marks))


def _texts(tree):
    """The names of a file bound to words (`REVERSED = '...'`)."""
    return {
        node.targets[0].id
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and isinstance(node.value, ast.Constant | ast.JoinedStr)
        and _text(node.value, set())
    }


def _caught(nodes):
    """The names that a function (or the body of a module) binds to a SimulationError that it catches
    (`with pytest.raises(SimulationError) as stopped`, `except SimulationError as error`), and to the
    words of a failure (`message = record.failure.detail('message')`)."""
    raised, caught, messages = set(), set(), set()
    walked = [each for node in nodes for each in ast.walk(node)]
    for node in walked:
        if isinstance(node, ast.With):
            for item in node.items:
                call = item.context_expr
                if (
                    isinstance(call, ast.Call)
                    and getattr(call.func, 'attr', None) == 'raises'
                    and call.args
                    and _simulation_error(call.args[0])
                    and isinstance(item.optional_vars, ast.Name)
                ):
                    raised.add(item.optional_vars.id)
        if isinstance(node, ast.ExceptHandler) and node.name and _simulation_error(node.type):
            caught.add(node.name)
    for node in walked:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        pairs = [(node.targets[0], node.value)]
        if isinstance(node.targets[0], ast.Tuple) and isinstance(node.value, ast.Tuple):
            pairs = list(zip(node.targets[0].elts, node.value.elts, strict=False))  # a, b = x, y
        for target, value in pairs:
            if isinstance(target, ast.Name) and _message(value, (raised, caught, set())):
                messages.add(target.id)
    return raised, caught, messages


def _message(node, bound):
    """Whether an expression reads the words of a failure: the message of a failure entry, the text of
    a SimulationError, or a name bound to one of them (`_caught`)."""
    raised, caught, messages = bound
    for each in ast.walk(node):
        if isinstance(each, ast.Name) and each.id in messages:
            return True
        if not isinstance(each, ast.Call):
            continue
        if (
            isinstance(each.func, ast.Attribute)
            and each.func.attr == 'detail'
            and each.args
            and isinstance(each.args[0], ast.Constant)
            and each.args[0].value == 'message'
        ):
            return True
        if getattr(each.func, 'id', None) == 'str' and each.args:
            read = each.args[0]
            if isinstance(read, ast.Name) and read.id in caught:
                return True
            if (
                isinstance(read, ast.Attribute)
                and isinstance(read.value, ast.Name)
                and read.value.id in raised
            ):
                return True
    return False


def _words(tree):
    """The places where a test matches the words of a failure: (line, the function, what)."""
    texts, found = _texts(tree), []
    functions = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)

    def visit(node, function, bound):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            if not function:  # a function in a function reads the names of the one around it
                bound = _caught([node])
            function = node.name
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            name, owner = node.func.attr, node.func.value
            if name == 'raises' and node.args and _simulation_error(node.args[0]):
                if any(keyword.arg == 'match' for keyword in node.keywords):
                    found.append((node.lineno, function, 'pytest.raises(SimulationError, match=...)'))
            elif name == 'match' and isinstance(owner, ast.Name) and owner.id in bound[0]:
                found.append((node.lineno, function, f'{owner.id}.match(...)'))
            elif name in SEARCHES:
                if _message(owner, bound) and any(_text(each, texts) for each in node.args):
                    found.append((node.lineno, function, f'.{name}(...) of a message'))
            elif name in ('search', 'match', 'fullmatch', 'findall') and any(
                _message(each, bound) for each in node.args[1:]
            ):
                found.append((node.lineno, function, f're.{name}(...) of a message'))
        if isinstance(node, ast.Compare):
            sides = [node.left, *node.comparators]
            read = [_message(each, bound) for each in sides]
            if any(read) and any(
                _text(each, texts) for each, reads in zip(sides, read, strict=True) if not reads
            ):
                found.append((node.lineno, function, 'a comparison of a message with words'))
        for child in ast.iter_child_nodes(node):
            visit(child, function, bound)

    visit(tree, '', _caught([each for each in tree.body if not isinstance(each, functions)]))
    return found


def test_no_test_matches_the_words_of_a_failure():
    found, allowed = [], set()
    for path, tree in _sources('tests'):
        rel = path.relative_to(ROOT).as_posix()
        for line, function, what in _words(tree):
            if f'{rel}::{function}' in WORDS:
                allowed.add(f'{rel}::{function}')
            else:
                found.append(f'{rel}:{line} ({function}): {what}')
    assert found == []
    assert sorted(set(WORDS) - allowed) == []  # a test that no longer matches words leaves the list


@pytest.mark.parametrize(
    'snippet',
    [
        "with pytest.raises(SimulationError, match='a division by zero'):\n    run()",
        "with pytest.raises(SimulationError) as stopped:\n    run()\nassert 'zero' in str(stopped.value)",
        "assert record.failure.detail('message').startswith('the method')",
        "message = record.failure.detail('message')\nassert message == f'{name}: a formula'",
        "WORDS = 'does not hold'\nassert WORDS in record.failure.detail('message')",
        "try:\n    run()\nexcept SimulationError as error:\n    assert re.search('zero', str(error))",
        "stop = record.failure.detail('message').removeprefix('The run stops at t = ')",
        "message = record.failure.detail('message')\nhead, _, why = message.partition(' h: ')",
    ],
)
def test_the_scan_finds_a_test_that_matches_the_words_of_a_failure(snippet):
    assert len(_words(ast.parse(snippet))) == 1


@pytest.mark.parametrize(
    'snippet',
    [
        "assert record.failure.detail('kind') == 'evaluation'",
        "assert 'tank.water' in record.failure.detail('message')",
        "with pytest.raises(SimulationError) as stopped:\n    run()\nassert stopped.value.kind == 'frozen'",
        "assert str(stopped.value) == surfaces.no_rates('s', True)",
        "assert any(name in record.failure.detail('message') for name in names)",
        "with pytest.raises(ValueError, match='a division by zero'):\n    run()",
        "assert record.failure.detail('message') == loop.stopped(end, loop.stall_reason(1.0, 0.0))",
        "names = record.failure.detail('message').split()",
    ],
)
def test_the_scan_lets_a_test_read_a_kind_or_a_name(snippet):
    assert _words(ast.parse(snippet)) == []
