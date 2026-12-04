"""A path of a program has one resolver: the check of the program (`napkin/program/check.py`), which
publishes what each path names in each scope (`check.resolved`, `Paths.of(path, scope).chain`). The
plan (`napkin/engine/timeline/plan.py`) and the proofs (`napkin/program/proofs.py`) read it, and map
what it names onto the members (a link to its member, a collection to its members, an event to its
occurrences); neither resolves a path again.

So neither module:

- makes a resolver of its own (`check.Resolver`);
- looks up a step by its name in the program: a part of a template (`Template.part`) or a value of the
  root (`Program.root_value`);
- walks a step without what the check names for it: each `_step` takes the check's `Found` (`found`);
- refuses what the check refuses: a program that the check passed has no type error, and the plan
  asserts what the check holds (an `AssertionError` that names the internal fault).
"""

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
READERS = (ROOT / 'napkin' / 'engine' / 'timeline' / 'plan.py', ROOT / 'napkin' / 'program' / 'proofs.py')
LOOKUPS = ('part', 'root_value')


def tree(module):
    return ast.parse(module.read_text(), filename=str(module))


def _resolves(tree):
    """Whether a module makes a resolver of its own: it names `Resolver`."""
    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    names |= {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
    return 'Resolver' in names


def _lookups(tree):
    """The lines where a module looks up a step by its name (`LOOKUPS`)."""
    return [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in LOOKUPS
    ]


def _steps(tree):
    """{the name of each step of a module (`_step`, `_flow_step`): whether it takes what the check
    names (`found`)}, with their lines."""
    return {
        (node.name, node.lineno): 'found' in [arg.arg for arg in node.args.args]
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name in ('_step', '_flow_step')
    }


@pytest.mark.parametrize('module', READERS, ids=lambda module: module.name)
def test_a_reader_of_paths_makes_no_resolver(module):
    assert not _resolves(tree(module))


@pytest.mark.parametrize('module', READERS, ids=lambda module: module.name)
def test_a_reader_of_paths_looks_up_no_step_by_its_name(module):
    assert not _lookups(tree(module)), f'{module.name}: lines {_lookups(tree(module))}'


@pytest.mark.parametrize('module', READERS, ids=lambda module: module.name)
def test_each_step_of_a_reader_of_paths_takes_what_the_check_names(module):
    steps = _steps(tree(module))
    assert steps
    assert [where for where, takes in steps.items() if not takes] == [], module.name


def test_the_scan_finds_a_second_resolver_of_paths():
    """A reader that resolves a path itself: with a resolver of its own, by a lookup of a step by its
    name, or with a step that does not take what the check names."""
    assert _resolves(ast.parse('names = check.Resolver(program).names(scope)'))
    assert _lookups(ast.parse("member = template.part('water')")) == [1]
    assert _lookups(ast.parse("member = program.root_value('tank')")) == [1]
    assert _steps(ast.parse('def _step(self, node, scope):\n    return node')) == {('_step', 1): False}
    assert _steps(ast.parse('def _step(self, node, found):\n    return found')) == {('_step', 1): True}


def test_the_plan_refuses_no_type_error_that_the_check_refuses():
    text = READERS[0].read_text()
    assert '(a type error)' not in text
