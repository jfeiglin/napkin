"""One rule of the lazy names of a package: `napkin._exports` (`napkin/__init__.py`).

`napkin`, `napkin.engine` and `napkin.model` give their names on first use: each package file has a
table of its names and the modules that define them, and gets its module `__getattr__` and `__dir__`
from `_exports`. The tests here fail when a module of `napkin/` defines a module `__getattr__` or
`__dir__` of its own, or gets them from another place.
"""

import ast
from pathlib import Path

import pytest

import napkin

ROOT = Path(__file__).resolve().parents[2]
HOOKS = ('__getattr__', '__dir__')
# The packages with lazy names.
PACKAGES = ('napkin', 'napkin.engine', 'napkin.model')


def _modules():
    """(the path, the tree) of each module of `napkin/`."""
    for path in sorted((ROOT / 'napkin').rglob('*.py')):
        yield path.relative_to(ROOT).as_posix(), ast.parse(path.read_text(), filename=str(path))


def _hooks(tree):
    """The statements of a module's top level that define a module hook (`HOOKS`): a function, or an
    assignment to the name."""
    found = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in HOOKS:
            found.append(node)
        elif isinstance(node, ast.Assign):
            names = [
                target.id
                for each in node.targets
                for target in (each.elts if isinstance(each, ast.Tuple) else (each,))
                if isinstance(target, ast.Name)
            ]
            if set(names) & set(HOOKS):
                found.append(node)
    return found


def _from_the_helper(node):
    """Whether a statement is `__getattr__, __dir__ = _exports(globals(), TABLE)`."""
    return (
        isinstance(node, ast.Assign)
        and isinstance(node.value, ast.Call)
        and isinstance(node.value.func, ast.Name)
        and node.value.func.id == '_exports'
        and [ast.unparse(target) for target in node.targets] == ['(__getattr__, __dir__)']
    )


def test_no_module_defines_a_module_hook_of_its_own():
    found = {
        f'{name}:{node.lineno}'
        for name, tree in _modules()
        for node in _hooks(tree)
        if not _from_the_helper(node)
    }
    assert found == set()


@pytest.mark.parametrize(
    ('snippet', 'own'),
    [
        ('def __getattr__(name):\n    return import_module(TABLE[name])', 1),
        ('__dir__ = lambda: sorted(TABLE)', 1),
        ('__getattr__, __dir__ = _lazy(globals(), TABLE)', 1),
        ('__getattr__, __dir__ = _exports(globals(), TABLE)', 0),
    ],
)
def test_the_scan_finds_a_module_hook_of_its_own(snippet, own):
    """A second rule of lazy names: a hook that a module defines, or gets from another helper."""
    assert len([node for node in _hooks(ast.parse(snippet)) if not _from_the_helper(node)]) == own


def test_the_three_packages_and_only_they_take_their_hooks_from_the_helper():
    found = {name for name, tree in _modules() if any(_from_the_helper(node) for node in _hooks(tree))}
    assert found == {f'{package.replace(".", "/")}/__init__.py' for package in PACKAGES}


@pytest.mark.parametrize('package', PACKAGES)
def test_each_package_hook_is_made_by_the_helper(package):
    module = __import__(package, fromlist=['_EXPORTS'])
    for hook in HOOKS:
        function = vars(module)[hook]
        assert function.__module__ == 'napkin' and function.__qualname__ == f'_exports.<locals>.{hook}'
    assert set(module.__all__) == set(module._EXPORTS) and set(module._EXPORTS) <= set(dir(module))


def test_a_name_of_a_table_loads_the_object_of_its_module_and_any_other_a_module():
    """The one rule, on a package of its own: a name of the table is the object of its module, or the
    module whose path is the name; any other name is a module of the package or no attribute."""
    namespace = {'__name__': 'napkin'}
    get, listed = napkin._exports(namespace, {'Lag': 'engine.report', 'spread': 'spread'})
    from napkin import spread
    from napkin.engine.report import Lag

    assert get('Lag') is Lag and namespace['Lag'] is Lag
    assert get('spread') is spread
    assert get('paths').__name__ == 'napkin.paths'
    for missing in ('no_such_module', '_paths'):
        with pytest.raises(AttributeError, match='no attribute'):
            get(missing)
    assert {'Lag', 'spread', 'paths'} <= set(listed())
