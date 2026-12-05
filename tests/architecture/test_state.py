"""A run resumes from its saved state only (docs/design/decisions.md, change 39).

The state of a run is the run's. A `Plan` is what its constructor makes of the program and the
configuration: no module writes an attribute of it after (what a run adds to its tables, the
occurrences, the definitions of commits and the allocations, a checkpoint saves as data and a restore
loads: `Plan.run_state`, `timeline/saved.py`). Only `timeline/run.py` moves the time of a run
(`run.now`), but for the functions in `ELSEWHERE`, each with its reason. And nothing replays a run: no
module of napkin names a replay. The tests here fail when a module breaks one of these rules.
"""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NAPKIN = ROOT / 'napkin'
PLAN = NAPKIN / 'engine' / 'timeline' / 'plan.py'
RUN = NAPKIN / 'engine' / 'timeline' / 'run.py'

# The functions outside run.py that move the time of a run, and why each still does: a way that sets
# `run.now` to the time of a trial, so that what it reads there (`Run.value`) reads that time, or to the
# time that it reaches; the moment, the failure of a frozen occurrence and the restore. A function
# whose reads are given their time leaves this list; a new one that moves the time goes in run.py.
ELSEWHERE = {
    'napkin/engine/timeline/declared.py': {
        'DeclaredWay.step': 'the time where its next line meets its bound, which its solve there reads',
        'MovingDeclared._next': 'the time of each trial step of its integration, which its rates read',
        'MovingDeclared.step': 'the end of the segment that it commits',
    },
    'napkin/engine/timeline/lines.py': {
        'Lines.step': 'the time where its next line meets its bound, which its solve there reads',
    },
    'napkin/engine/timeline/moment.py': {
        'Moment.at': 'the time of the moment that the ways reached, which its rounds read',
    },
    'napkin/engine/timeline/occurrences.py': {
        'Occurrences._violation': 'the cutoff of a frozen occurrence that a value broke: the run fails there',
    },
    'napkin/engine/timeline/saved.py': {
        '_run': 'the time of the run that a restore makes again',
    },
    'napkin/engine/timeline/sparse.py': {
        'Sparse._restore': 'the time of the state that a refused trial goes back to',
        'Sparse._prepare_step': 'the time of each trial step of its integration, which its rates read',
        'Sparse.step': 'the end of the step that it commits',
    },
}


def _modules():
    for path in sorted(NAPKIN.rglob('*.py')):
        yield path, ast.parse(path.read_text(), str(path))


def _targets(node):
    """What a statement writes: the targets of an assignment or a deletion, item by item."""
    if isinstance(node, ast.Assign):
        found = list(node.targets)
    elif isinstance(node, (ast.AugAssign, ast.AnnAssign, ast.For, ast.AsyncFor, ast.comprehension)):
        found = [node.target]
    elif isinstance(node, ast.withitem):
        found = [node.optional_vars] if node.optional_vars is not None else []
    elif isinstance(node, ast.Delete):
        found = list(node.targets)
    else:
        found = []
    while found:
        target = found.pop()
        if isinstance(target, (ast.Tuple, ast.List)):
            found.extend(target.elts)
        elif isinstance(target, ast.Starred):
            found.append(target.value)
        else:
            yield target


def _named(node, name):
    """Whether `node` is the name `name` or an attribute `name` of something (`plan`, `self.plan`)."""
    return (isinstance(node, ast.Name) and node.id == name) or (
        isinstance(node, ast.Attribute) and node.attr == name
    )


def _writes(tree):
    """(the qualified name of the function, the attribute target) of each write of an attribute."""
    stack = [(tree, '')]
    while stack:
        node, where = stack.pop()
        for child in ast.iter_child_nodes(node):
            inner = where
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                inner = f'{where}.{child.name}' if where else child.name
            for target in _targets(child):
                if isinstance(target, ast.Attribute):
                    yield where, target
            if (
                isinstance(child, ast.Call)
                and isinstance(child.func, ast.Name)
                and child.func.id in ('setattr', 'delattr')
                and child.args
            ):
                yield where, ast.Attribute(child.args[0], '?', ast.Store(), lineno=child.lineno)
            stack.append((child, inner))


def test_no_module_writes_an_attribute_of_a_plan_after_its_construction():
    """Plan writes its own attributes in `__init__` only (a function that `__init__` defines writes
    none), and no other code writes an attribute of `plan` or of `<x>.plan`."""
    found = []
    for path, tree in _modules():
        where = path.relative_to(ROOT)
        for function, target in _writes(tree):
            if path == PLAN and function.startswith('Plan.') and _named(target.value, 'self'):
                if function != 'Plan.__init__':
                    found.append(f'{where}:{target.lineno} {function}: self.{target.attr}')
            elif _named(target.value, 'plan'):
                found.append(f'{where}:{target.lineno} {function}: {ast.unparse(target)}')
    assert found == []


def test_only_run_moves_the_time_of_a_run():
    """`run.now` (of `run`, `self.run`, `<x>.run`) is assigned in run.py, and in the functions of
    `ELSEWHERE` only; a function of that list that no longer moves it leaves the list."""
    found = {}
    for path, tree in _modules():
        if path == RUN:
            continue
        for function, target in _writes(tree):
            if target.attr == 'now' and _named(target.value, 'run'):
                found.setdefault(str(path.relative_to(ROOT)), set()).add(function)
    assert found == {module: set(functions) for module, functions in ELSEWHERE.items()}


def test_no_module_names_a_replay():
    """A run goes on from its saved state only: no module of napkin replays one, or names a replay
    in its code, its text or its comments."""
    found = [
        f'{path.relative_to(ROOT)}:{number}'
        for path in sorted(NAPKIN.rglob('*.py'))
        for number, line in enumerate(path.read_text().splitlines(), 1)
        if re.search('replay', line, re.IGNORECASE)
    ]
    assert found == []
