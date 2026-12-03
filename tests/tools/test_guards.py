"""The map of the tests that guard each module (`tools/guards.py`): each module of `napkin/` and
`tools/` has a pattern, each pattern matches a module, and each test that the map lists exists."""

import ast

import pytest

from tools import guards
from tools.catalogue import ROOT

MODULES = sorted(
    path.relative_to(ROOT).as_posix()
    for folder in ('napkin', 'tools')
    for path in (ROOT / folder).rglob('*.py')
)
LISTED = sorted({test for tests in guards.GUARDS.values() for test in tests})
# The test of the whole catalogue: it takes too long for the touched tier.
CATALOGUE = 'scenarios/tests/test_catalogue.py'


def test_each_module_of_the_package_and_the_tools_has_a_pattern():
    assert any(module.startswith('napkin/engine/timeline/') for module in MODULES)
    assert [module for module in MODULES if not guards.patterns_of(module)] == []


def test_each_pattern_matches_a_module():
    assert [pattern for pattern in guards.GUARDS if not any(guards.covers(pattern, m) for m in MODULES)] == []


def defines(path, names):
    """True when the file `path` defines the test function `names[-1]`, at the top level or in the
    class `names[0]`."""
    body = ast.parse(path.read_text(encoding='utf-8')).body
    for name in names[:-1]:
        body = next((node.body for node in body if isinstance(node, ast.ClassDef) and node.name == name), [])
    return any(isinstance(node, ast.FunctionDef) and node.name == names[-1] for node in body)


@pytest.mark.parametrize('test', LISTED)
def test_each_listed_test_exists(test):
    file, *names = test.split('::')
    path = ROOT / file
    assert file.startswith(('tests/', 'scenarios/'))
    if file.endswith('/'):
        assert path.is_dir() and not names
    else:
        assert path.is_file() and path.name.startswith('test_') and path.suffix == '.py'
    assert not names or defines(path, names)


def test_no_list_runs_the_test_of_the_whole_catalogue():
    assert [test for test in LISTED if test.split('::')[0] == CATALOGUE or CATALOGUE.startswith(test)] == []


def test_the_tests_of_a_module_are_those_of_each_pattern_that_matches_it_each_once(monkeypatch):
    monkeypatch.setattr(
        guards,
        'GUARDS',
        {
            'napkin/engine/*.py': ['tests/engine/test_a.py', 'tests/b/'],
            'napkin/engine/run.py': ['tests/b/test_c.py', 'tests/engine/test_a.py::test_d', 'tests/e.py'],
            'napkin/*.py': ['tests/f.py', 'tests/e.py'],
        },
    )
    assert guards.patterns_of('napkin/engine/run.py') == ['napkin/engine/*.py', 'napkin/engine/run.py']
    # A test in a folder or a file of the list runs with it.
    assert guards.guarding(['napkin/engine/run.py']) == ['tests/engine/test_a.py', 'tests/b/', 'tests/e.py']
    # A `*` does not go into a subfolder, and the order is that of the map.
    assert guards.patterns_of('napkin/engine/timeline/run.py') == []
    assert guards.guarding(['napkin/store.py', 'napkin/engine/x.py']) == [
        'tests/engine/test_a.py',
        'tests/b/',
        'tests/f.py',
        'tests/e.py',
    ]
    assert guards.guarding(['docs/engine.md']) == [] and guards.guarding([]) == []
