"""The engine keeps no hook for a test or a benchmark (audit 6.4).

At the audit, production code held hooks that only tests and benchmarks read: a probe of the exact
ledger (`LEDGER_PROBE`, `probed`), a check of a restarted solver (`Ways._check_continuation`), the counts
of the work of a solve (`Work`, `Answer.work`, `Answer.optima`), the counts of the store
(`store.counts`), the result of `post_stock`, a Radau of its own with a check of each step
(`radau(check=...)`), the progress and the cancel of the studies (`progress`, `cancel`, `Cancelled`,
`POLL`), and a benchmark that wrapped eleven methods of the engine by name
(`tools/bench/port_benchmark.py`). The repairs removed them: a test reads the engine through its
interfaces, and a benchmark times what a user runs.

The tests here fail when one comes back: a module of `napkin/` that defines one of their names where it
was (`GONE`), and a module of `tools/` that replaces an attribute of a module or of a class that it
imports. The second start of a run (`Run.prepare(now=True)`, `Run._now`, `ComponentWay.refresh`) has
its guard in test_dynamics.py.
"""

import ast
from functools import cache
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
STUDIES = ('napkin/spread.py', 'napkin/engine/uncertainty.py', 'napkin/engine/study.py')

# The hooks of audit 6.4: (the folder or the module where the hook was, what it was, its name). What a
# module defines is a function, a class or a name at its top (a definition), an attribute that a class
# sets on its instances or in its body, or a parameter of a function.
GONE = {
    ('napkin', 'definition', 'LEDGER_PROBE'): 'a probe of the exact ledger, zero in every real run',
    ('napkin', 'definition', 'probed'): 'the reader of that probe',
    ('napkin', 'definition', '_check_continuation'): 'a check of a restarted solver, for its tests',
    ('napkin', 'definition', 'post_stock'): 'the posting of a stock, whose result a benchmark read',
    ('napkin', 'definition', 'radau'): 'a Radau of its own, with a check of each step for its tests',
    ('napkin/engine/solve', 'definition', 'Work'): 'the counts of the work of a solve, for its tests',
    ('napkin/engine/solve/solver.py', 'attribute', 'work'): 'the counts of an answer (`Answer.work`)',
    ('napkin/engine/solve/solver.py', 'attribute', 'optima'): 'the optima of an answer, for its tests',
    ('napkin/store.py', 'definition', 'counts'): 'the counts of the reads and the writes of the store',
    **{
        (study, 'parameter', 'progress'): 'the progress of a study, which no caller asked'
        for study in STUDIES
    },
    **{(study, 'parameter', 'cancel'): 'the cancel of a study, which no caller asked' for study in STUDIES},
    **{(study, 'definition', 'Cancelled'): 'the stop of a cancelled study' for study in STUDIES},
    **{(study, 'definition', 'POLL'): 'how often a study asked for its cancel' for study in STUDIES},
}


def _targets(statement):
    """The single targets of an assignment: the parts of a tuple one by one."""
    if isinstance(statement, ast.Assign):
        targets = statement.targets
    elif isinstance(statement, ast.AnnAssign | ast.AugAssign):
        targets = [statement.target]
    else:
        return []
    return [
        each for target in targets for each in (target.elts if isinstance(target, ast.Tuple) else [target])
    ]


def _defined(tree):
    """What a module defines: {(what, name): line}, with `what` one of definition, attribute and
    parameter (see `GONE`)."""
    found = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            found.setdefault(('definition', node.name), node.lineno)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            arguments = node.args
            for argument in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs):
                found.setdefault(('parameter', argument.arg), node.lineno)
        if isinstance(node, ast.ClassDef):
            for statement in node.body:
                for target in _targets(statement):
                    if isinstance(target, ast.Name):
                        found.setdefault(('attribute', target.id), statement.lineno)
        for target in _targets(node):
            if (
                isinstance(target, ast.Attribute)
                and isinstance(target.value, ast.Name)
                and target.value.id == 'self'
            ):
                found.setdefault(('attribute', target.attr), node.lineno)
    for statement in tree.body:
        for target in _targets(statement):
            if isinstance(target, ast.Name):
                found.setdefault(('definition', target.id), statement.lineno)
    return found


@cache
def _module(path):
    return _defined(ast.parse(path.read_text(), str(path)))


def test_the_hooks_of_the_audit_stay_gone():
    found = []
    for (where, what, name), hook in GONE.items():
        root = ROOT / where
        for path in [root] if root.suffix == '.py' else sorted(root.rglob('*.py')):
            line = _module(path).get((what, name))
            if line is not None:
                found.append(f'{path.relative_to(ROOT)}:{line}: {name}, {hook}')
    assert found == []


def _replaces(tree):
    """The lines where a module replaces an attribute of a module or of a class: a call of `setattr` or
    of a patch (`patch`, `patch.object`, `monkeypatch.setattr`), or an assignment to an attribute of a
    name that the module imports."""
    imported = {
        (alias.asname or alias.name).partition('.')[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import | ast.ImportFrom)
        for alias in node.names
    }
    found = []
    for node in ast.walk(tree):
        called = (
            getattr(node.func, 'attr', getattr(node.func, 'id', None)) if isinstance(node, ast.Call) else None
        )
        if called in ('setattr', 'patch', 'object'):
            found.append(node.lineno)
        for target in _targets(node):
            if (
                isinstance(target, ast.Attribute)
                and isinstance(target.value, ast.Name)
                and target.value.id in imported
            ):
                found.append(node.lineno)
    return sorted(found)


def test_no_tool_wraps_a_method_of_the_engine():
    found = [
        f'{path.relative_to(ROOT)}:{line}'
        for path in sorted((ROOT / 'tools').rglob('*.py'))
        for line in _replaces(ast.parse(path.read_text(), str(path)))
    ]
    assert found == []


@pytest.mark.parametrize(
    ('snippet', 'hook'),
    [
        ('LEDGER_PROBE = 0', ('definition', 'LEDGER_PROBE')),
        ('def probed(store):\n    return 0', ('definition', 'probed')),
        ('class Answer:\n    def __init__(self, x):\n        self.work = Work()', ('attribute', 'work')),
        ('class Answer:\n    optima: tuple = ()', ('attribute', 'optima')),
        ('def spread(model, *, progress=None):\n    return model', ('parameter', 'progress')),
    ],
)
def test_the_scan_finds_a_hook_that_comes_back(snippet, hook):
    assert hook in _defined(ast.parse(snippet))


def test_the_scan_finds_a_local_name_that_is_no_hook():
    """`optima` and `work` are also plain local names of the solve library and of the studies."""
    found = _defined(ast.parse('def solve(w):\n    optima = optimize(w)\n    return optima'))
    assert ('attribute', 'optima') not in found and ('definition', 'optima') not in found


def test_the_scan_finds_a_tool_that_wraps_a_method_of_the_engine():
    snippet = (
        'from napkin.engine.timeline.run import Run\n'
        "setattr(Run, 'step', timed(Run.step))\n"
        'Run.finish_arrival = timed(Run.finish_arrival)\n'
    )
    assert _replaces(ast.parse(snippet)) == [2, 3]
    assert _replaces(ast.parse('times = measure(run)\nreport.rows = rows')) == []
