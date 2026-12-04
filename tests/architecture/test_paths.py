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


@pytest.mark.parametrize('module', READERS, ids=lambda module: module.name)
def test_a_reader_of_paths_makes_no_resolver(module):
    names = {node.id for node in ast.walk(tree(module)) if isinstance(node, ast.Name)}
    names |= {node.attr for node in ast.walk(tree(module)) if isinstance(node, ast.Attribute)}
    assert 'Resolver' not in names


@pytest.mark.parametrize('module', READERS, ids=lambda module: module.name)
def test_a_reader_of_paths_looks_up_no_step_by_its_name(module):
    found = [
        f'{module.name}:{node.lineno}: .{node.func.attr}(...)'
        for node in ast.walk(tree(module))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in LOOKUPS
    ]
    assert not found, found


@pytest.mark.parametrize('module', READERS, ids=lambda module: module.name)
def test_each_step_of_a_reader_of_paths_takes_what_the_check_names(module):
    steps = [
        node
        for node in ast.walk(tree(module))
        if isinstance(node, ast.FunctionDef) and node.name in ('_step', '_flow_step')
    ]
    assert steps
    for step in steps:
        assert 'found' in [arg.arg for arg in step.args.args], f'{module.name}:{step.lineno}: {step.name}'


def test_the_plan_refuses_no_type_error_that_the_check_refuses():
    text = READERS[0].read_text()
    assert '(a type error)' not in text
