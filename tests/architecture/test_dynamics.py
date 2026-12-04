"""`napkin.dynamics` runs on the public interfaces of the engine (docs/design/decisions.md, change 42;
docs/python-api.md, "Dynamics").

The analysis reads the field of a run, and the ranges of its values, through one module of the
engine: `napkin/engine/field.py`. That module is the one place that reads the internals of the ways.
Of the rest of the engine, the analysis uses only the public names in `ENGINE`. The engine keeps no
hook for the analysis: a run starts in one way (`Run.prepare`), and a reader of the run at its start
starts its sets through the module of the field (`at_start`).

The tests here fail when a module of `napkin/dynamics` imports a module or a name of the engine that
`ENGINE` does not give, imports a private name, or reads a private member of an object other than
itself; and when the engine has a second start of a run again.
"""

import ast
import inspect
from pathlib import Path

import pytest

from napkin.engine.timeline import Run
from napkin.engine.timeline.ways import WAYS

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = 'napkin.dynamics'
MODULES = sorted(path.name for path in (ROOT / 'napkin' / 'dynamics').glob('*.py'))
# {module of the engine: the names that the analysis may import from it}: the interface of the module
# of the field, and the public names of the rest of the engine that the analysis uses.
ENGINE = {
    'napkin.engine.field': {'FAILURES', 'Field', 'at_start', 'ranges'},
    'napkin.engine.failures': {'SimulationError'},
    'napkin.engine.sampling': {'stream'},
    'napkin.engine.timeline': {'read', 'run'},
    # The record key of a path, which `read` finds for each path that it reads.
    'napkin.engine.timeline.record': {'key_of'},
}


def _tree(name):
    path = ROOT / 'napkin' / 'dynamics' / name
    return ast.parse(path.read_text(), filename=str(path))


def _imports(name):
    """(line, module, name) of each import of a module of the package, with each relative import read
    from the package; the name is None for an import of the module itself."""
    package = PACKAGE.split('.')
    for node in ast.walk(_tree(name)):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name, None
        elif isinstance(node, ast.ImportFrom):
            base = package[: len(package) - node.level + 1] if node.level else []
            module = '.'.join([*base, *([node.module] if node.module else [])])
            for alias in node.names:
                yield node.lineno, module, alias.name


def _private(name):
    return name.startswith('_') and not (name.startswith('__') and name.endswith('__'))


@pytest.mark.parametrize('name', MODULES)
def test_the_analysis_imports_only_the_public_names_of_the_engine_that_it_uses(name):
    found = [
        f'{name}:{line}: {module} {imported}'
        for line, module, imported in _imports(name)
        if (module == 'napkin.engine' or module.startswith('napkin.engine.'))
        and imported not in ENGINE.get(module, ())
    ]
    assert not found, found


@pytest.mark.parametrize('name', MODULES)
def test_the_analysis_imports_no_private_name(name):
    found = [
        f'{name}:{line}: {module} {imported}'
        for line, module, imported in _imports(name)
        if any(map(_private, module.split('.'))) or _private(imported or '')
    ]
    assert not found, found


@pytest.mark.parametrize('name', MODULES)
def test_the_analysis_reads_no_private_member_of_another_object(name):
    found = [
        f'{name}:{node.lineno}: .{node.attr}'
        for node in ast.walk(_tree(name))
        if isinstance(node, ast.Attribute)
        and _private(node.attr)
        and not (isinstance(node.value, ast.Name) and node.value.id == 'self')
    ]
    assert not found, found


def test_the_guard_reads_each_import_from_the_package():
    """A guard that read no import would pass: it finds the imports of the package, and reads a relative
    import from the package."""
    assert ('napkin.engine.field', 'Field') in {
        (module, imported) for _, module, imported in _imports('field.py')
    }
    assert ('napkin.dynamics.field', 'vector_field') in {
        (module, imported) for _, module, imported in _imports('__init__.py')
    }


def test_a_run_starts_in_one_way():
    """`Run.prepare` is the start of every run; a reader of a run at its start starts its sets through
    the module of the field (`field.at_start`). No way keeps a `refresh` for a reader."""
    assert list(inspect.signature(Run.prepare).parameters) == ['self']
    assert not hasattr(Run, '_now')
    assert [way.__name__ for way in WAYS.values() if hasattr(way, 'refresh')] == []
