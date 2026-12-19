"""Only core.union_find walks parent links to the representative of a connected set."""

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2] / 'napkin'


def _follows(step, key):
    """A hop to the parent or grandparent, as in item = links[links[item]]."""
    match step:
        case ast.Assign(targets=[ast.Name(id=name)], value=ast.Subscript(slice=index)) if name == key:
            while isinstance(index, ast.Subscript):
                index = index.slice
            return isinstance(index, ast.Name) and index.id == key
    return False


def _fixed_point(test):
    """The index in links[item] != item, including a lookup that adds a new member."""
    if not isinstance(test, ast.Compare) or not isinstance(test.ops[0], ast.NotEq):
        return None
    lookup, key = test.left, test.comparators[0]
    if isinstance(lookup, ast.Name):
        lookup, key = key, lookup
    match lookup:
        case ast.Subscript(slice=index) | ast.Call(func=ast.Attribute(attr='setdefault'), args=[index, _]):
            if isinstance(key, ast.Name) and isinstance(index, ast.Name) and key.id == index.id:
                return key.id
    return None


def _root_walks(tree):
    for loop in ast.walk(tree):
        if isinstance(loop, ast.While):
            key = _fixed_point(loop.test)
            if key and any(_follows(step, key) for step in loop.body):
                yield loop.lineno


def test_only_union_find_walks_the_links():
    walks = [
        path.relative_to(ROOT).as_posix()
        for path in ROOT.rglob('*.py')
        for _ in _root_walks(ast.parse(path.read_text()))
    ]
    assert walks == ['core/union_find.py']


@pytest.mark.parametrize(
    'source',
    [
        'while p[i] != i:\n    p[i] = p[p[i]]\n    i = p[i]',
        'while x != self.table[x]: x = self.table[x]',
        'while links.setdefault(k, k) != k: k = links[links[k]]',
    ],
)
def test_the_guard_finds_another_walk(source):
    assert list(_root_walks(ast.parse(source))) == [1]


def test_the_guard_leaves_an_ordinary_scan_alone():
    assert not list(_root_walks(ast.parse('while table[i] != i: i += 1')))
    assert not list(_root_walks(ast.parse('while i != end: i = links[i]')))
