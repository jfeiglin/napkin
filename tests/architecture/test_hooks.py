"""The engine keeps no hook for a test or a benchmark (CONTRIBUTING.md, "One module for each mechanism":
"The engine keeps no hook for a test or a benchmark: a test reads the engine through its interfaces").

Section 6.4 of docs/audit/README.md lists the hooks that the repair removed. The tests here fail when one
comes back, and when a tool replaces a part of the engine to measure it.
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# The names of the hooks of the audit, by the folder or the module where each was: a probe of the exact
# ledger, a check of a restarted solver, the posting of a stock and a Radau with a result for a test, a
# second start of a run, the counts of the work of a solve and of the store, and the progress and the
# cancel of a study.
STUDY = {'progress', 'cancel', 'Cancelled', 'POLL'}
GONE = {
    'napkin': {'LEDGER_PROBE', 'probed', '_check_continuation', 'post_stock', 'radau', 'refresh'},
    'napkin/engine/timeline/run.py': {'_now'},
    'napkin/engine/solve': {'Work', 'work'},
    'napkin/store.py': {'counts'},
    'napkin/spread.py': STUDY,
    'napkin/engine/studies.py': STUDY,
    'napkin/engine/uncertainty.py': STUDY,
}


def _defined(tree):
    """The names that a module gives to its readers: of its functions, their parameters and its classes,
    at the top of the module and of a class, and of the attributes that it sets."""
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.ClassDef):
            found.add(node.name)
        elif isinstance(node, ast.arg):
            found.add(node.arg)
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store):
            found.add(node.attr)
        if isinstance(node, ast.Module | ast.ClassDef):
            assigned = [each for each in node.body if isinstance(each, ast.Assign | ast.AnnAssign)]
            parts = [each for part in assigned for each in ast.walk(part) if isinstance(each, ast.Name)]
            found |= {each.id for each in parts if isinstance(each.ctx, ast.Store)}
    return found


def _replaces(tree):
    """The lines where a module replaces a part of another: a call of `setattr` or of a patch, or an
    assignment to an attribute of a name that it imports."""
    imported = {
        (each.asname or each.name).partition('.')[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import | ast.ImportFrom)
        for each in node.names
    }
    return [
        node.lineno
        for node in ast.walk(tree)
        if (
            isinstance(node, ast.Call)
            and ast.unparse(node.func).endswith(('setattr', 'patch', 'patch.object'))
        )
        or (
            isinstance(node, ast.Attribute)
            and isinstance(node.ctx, ast.Store)
            and getattr(node.value, 'id', None) in imported
        )
    ]


def _files(where):
    root = ROOT / where
    return [root] if root.suffix == '.py' else sorted(root.rglob('*.py'))


def test_the_hooks_of_the_audit_stay_gone():
    found = {
        (path.relative_to(ROOT).as_posix(), name)
        for where, names in GONE.items()
        for path in _files(where)
        for name in names & _defined(ast.parse(path.read_text()))
    }
    assert found == set()


def test_no_tool_replaces_a_part_of_the_engine():
    found = {
        f'{path.relative_to(ROOT)}:{line}'
        for path in _files('tools')
        for line in _replaces(ast.parse(path.read_text()))
    }
    assert found == set()


def test_the_scans_find_a_hook_and_a_replaced_part():
    hooks = (
        'POLL = 1\nclass Answer:\n    result: int = 0\ndef spread(model, *, progress=None):\n    work = 1\n'
    )
    found = {'POLL', 'Answer', 'result', 'spread', 'model', 'progress'}
    assert _defined(ast.parse(hooks)) == found  # and not a local name of a function
    tool = "from napkin.engine import Run\nsetattr(Run, 'step', timed)\nRun.go = timed\nreport = Run.go\n"
    assert _replaces(ast.parse(tool)) == [2, 3]
