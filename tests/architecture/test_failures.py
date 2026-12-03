"""The failures of the engine have one home: `napkin/engine/failures.py`.

A run stops with a `SimulationError` whose kind is one of `KINDS`, and the engine defines its exception
types there. The tests here fail when a module of the engine defines another exception type, when a
failure has no kind or a kind that `KINDS` does not have, and when the table of the kinds in
docs/engine/README.md does not give each kind with its words.
"""

import ast
import importlib
import pickle
import re
from pathlib import Path

import pytest

from napkin.engine.failures import KINDS, SimulationError

ROOT = Path(__file__).resolve().parents[2]
ENGINE = ROOT / 'napkin' / 'engine'

# The exception types that modules of the engine other than failures.py define, and why each stays
# there for now. Each is a signal that the engine catches itself, or the type of a package that will
# remove it. A new exception type of the engine goes in failures.py, or in this list with its reason.
ELSEWHERE = {
    # Package F1 deletes it, with the estimators of a study.
    'napkin.engine.estimators.TooManyPaths': 'package F1',
    # Package F1 owns the cancel of a study (study.py).
    'napkin.engine.study.Cancelled': 'package F1',
    # A breakpoint that stops a run, which `Run._go` turns into a checkpoint (package V1 owns the file).
    'napkin.engine.timeline.checkpoints.Stopped': 'a signal',
    # The record that the budget of pieces stops, which `Run._go` gives (its failure: record_budget).
    'napkin.engine.timeline.record.HistoryFull': 'a signal',
    # A value that a calculation reads before it has one: the reader calculates it first.
    'napkin.engine.timeline.plan.Pending': 'a signal',
    'napkin.engine.timeline.plan._Unnamed': 'a signal',
    'napkin.engine.timeline.record._NeedsHistory': 'a signal',
    'napkin.engine.timeline.record._Pending': 'a signal',
    'napkin.engine.timeline.declared._ChangingRow': 'a signal',
    'napkin.engine.timeline.sparse._RateSample': 'a signal',
    'napkin.engine.continuous.integrate._Exceeded': 'a signal',
    # The solve library imports nothing of the engine: it has its own failure, with its own names
    # (solve/failures.py), which a declared solver gives the kind solve_failed, and its own signals.
    'napkin.engine.solve.failures.SolveFailure': 'the solve library',
    'napkin.engine.solve.distance.Unconverged': 'the solve library',
    'napkin.engine.solve.distance._Inaccurate': 'the solve library',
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


def test_the_engine_defines_its_exception_types_in_failures():
    found = set()
    for name in _modules():
        module = importlib.import_module(name)
        for value in vars(module).values():
            if isinstance(value, type) and issubclass(value, BaseException) and value.__module__ == name:
                found.add(f'{name}.{value.__qualname__}')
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
    assert calls > 100  # the walk finds the failures of the engine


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


def test_the_engine_docs_give_each_kind_with_its_words():
    text = (ROOT / 'docs' / 'engine' / 'README.md').read_text()
    section = text.split('\n## When a run stops\n', 1)[1].split('\n## ', 1)[0]
    rows = re.findall(r'^\| `([a-z_]+)` \| (.+) \|$', section, flags=re.MULTILINE)
    assert rows == list(KINDS.items())
