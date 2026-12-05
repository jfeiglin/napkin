"""`napkin.dynamics` runs on the public interfaces of the engine (docs/design/decisions.md, change 42;
docs/python-api.md, "Dynamics").

The analysis reads the field of a run, and the ranges of its values, through one module of the
engine: `napkin/engine/field.py`. That module reads an instance of a way only through the interface
of `Way`: whether it moves, its stores, and its rates at a state (`Way.rates`). No module of `napkin/`
outside the modules of the methods reads the internals of a way. Of the rest of the engine, the
analysis uses only the public names in `ENGINE`. The engine keeps no hook for the analysis: a run
starts in one way (`Run.prepare`), and a reader of the run at its start starts its sets through the
module of the field (`at_start`).

The tests here fail when a module of `napkin/dynamics` imports a module or a name of the engine that
`ENGINE` does not give, imports a private name, or reads a private member of an object other than
itself; when the module of the field reads an instance of a way other than through the interface of
`Way`, or writes on one; when a module of `napkin/` outside the modules of the methods reads a private
member of a way; and when the engine has a second start of a run again.
"""

import ast
import inspect
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from napkin.engine.field import Field
from napkin.engine.timeline import Run
from napkin.engine.timeline.ways import WAYS, Ways
from tests.dynamics.models import scheduled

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


def _imports(name, tree=None):
    """(line, module, name) of each import of a module of the package (or of `tree`), with each relative
    import read from the package; the name is None for an import of the module itself."""
    package = PACKAGE.split('.')
    for node in ast.walk(_tree(name) if tree is None else tree):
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
    found = [f'{name}:{line}: {module} {imported}' for line, module, imported in _outside(name)]
    assert not found, found


@pytest.mark.parametrize('name', MODULES)
def test_the_analysis_imports_no_private_name(name):
    found = [f'{name}:{line}: {module} {imported}' for line, module, imported in _private_imports(name)]
    assert not found, found


@pytest.mark.parametrize('name', MODULES)
def test_the_analysis_reads_no_private_member_of_another_object(name):
    found = [f'{name}:{node.lineno}: .{node.attr}' for node in _private_reads(name)]
    assert not found, found


def _outside(name, tree=None):
    """The imports of a module of the package of names of the engine that `ENGINE` does not give."""
    return [
        (line, module, imported)
        for line, module, imported in _imports(name, tree)
        if (module == 'napkin.engine' or module.startswith('napkin.engine.'))
        and imported not in ENGINE.get(module, ())
    ]


def _private_imports(name, tree=None):
    """The imports of a module of the package of a private module or name."""
    return [
        (line, module, imported)
        for line, module, imported in _imports(name, tree)
        if any(map(_private, module.split('.'))) or _private(imported or '')
    ]


def _private_reads(name, tree=None):
    """The reads of a module of the package of a private member of an object other than itself."""
    return [
        node
        for node in ast.walk(_tree(name) if tree is None else tree)
        if isinstance(node, ast.Attribute)
        and _private(node.attr)
        and not (isinstance(node.value, ast.Name) and node.value.id == 'self')
    ]


def test_the_scan_finds_an_analysis_that_reaches_into_the_engine():
    """A second door into the engine: an import of a name that `ENGINE` does not give or of a private
    name, and a read of a private member of another object."""
    tree = ast.parse(
        'from ..engine.timeline.ways import WAYS\nfrom napkin.engine.field import _sets\n'
        'rates = way._rates\nfrom napkin.engine.field import Field\n'
    )
    assert [found[1:] for found in _outside('snippet.py', tree)] == [
        ('napkin.engine.timeline.ways', 'WAYS'),
        ('napkin.engine.field', '_sets'),
    ]
    assert [found[1:] for found in _private_imports('snippet.py', tree)] == [('napkin.engine.field', '_sets')]
    assert [node.attr for node in _private_reads('snippet.py', tree)] == ['_rates']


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


class _Watched:
    """An instance of a way that notes each member that a reader reads of it, and refuses a write."""

    def __init__(self, way, read):
        object.__setattr__(self, 'way', way)
        object.__setattr__(self, 'read', read)

    def __getattr__(self, name):
        self.read.add(name)
        return getattr(self.way, name)

    def __setattr__(self, name, value):
        raise AssertionError(f'a reader writes {name} on an instance of a way')


@pytest.mark.parametrize('method', ['component', 'sparse'])
def test_the_field_reads_an_instance_of_a_way_only_through_the_interface_of_way(monkeypatch, method):
    """The module of the field asks an instance whether it moves (a capability of `Way`), its stores,
    and its rates at a state (`Way.rates`), and writes nothing on it. A keyed read by the time selects
    its member where the field is read: x' = schedule(t) - x / 2, with 2 people/h from 0 h and 6 from
    4 h."""
    read, watched = set(), {}
    instance_of = Ways.instance_of

    def watch(ways, name):
        found = instance_of(ways, name)
        return None if found is None else watched.setdefault(id(found), _Watched(found, read))

    monkeypatch.setattr(Ways, 'instance_of', watch)
    program, configuration = scheduled()
    field = Field(program, replace(configuration, method=method))
    assert [part.way.method for part in watched.values()] == [method]
    assert field.rates(1.0, np.array([4.0])).tolist() == [0.0]
    assert field.rates(5.0, np.array([4.0])).tolist() == [4.0]
    assert read == {'moves', 'stores', 'rates'}


def _ways():
    """Each class of a method (`ways.WAYS`), and the classes of `napkin/` that the methods inherit, to
    `Way`."""
    return {cls for way in WAYS.values() for cls in way.__mro__ if cls.__module__.startswith('napkin.')}


def _members(node):
    """The names that a class defines: its functions and attributes, and what its methods assign on
    `self`."""
    names = set()
    for item in node.body:
        if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef):
            names.add(item.name)
        elif isinstance(item, ast.Assign):
            names |= {target.id for target in item.targets if isinstance(target, ast.Name)}
        elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
            names.add(item.target.id)
    for each in ast.walk(node):
        if (
            isinstance(each, ast.Attribute)
            and isinstance(each.ctx, ast.Store)
            and isinstance(each.value, ast.Name)
            and each.value.id == 'self'
        ):
            names.add(each.attr)
    return names


def _internals():
    """(the private members of the classes of the methods, the modules of those classes). A name that
    another class or a module of `napkin/` also defines is left out: a scan of the text cannot tell
    which object a read reads, and the test of the field reads its instances at run time."""
    classes = _ways()
    homes = {Path(inspect.getsourcefile(cls)).resolve() for cls in classes}
    ways = {(Path(inspect.getsourcefile(cls)).resolve(), cls.__name__) for cls in classes}
    mine, others = set(), set()
    for path in sorted((ROOT / 'napkin').rglob('*.py')):
        tree = ast.parse(path.read_text(), str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                found = {name for name in _members(node) if _private(name)}
                if (path.resolve(), node.name) in ways:
                    mine |= found
                else:
                    others |= found
        others |= {
            node.name
            for node in tree.body
            if isinstance(node, ast.FunctionDef | ast.ClassDef) and _private(node.name)
        }
    return mine - others, homes


def _reads_of(tree, names):
    """The reads of a member of `names` of an object other than itself: (line, the read)."""
    return [
        (node.lineno, ast.unparse(node))
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and node.attr in names
        and not (isinstance(node.value, ast.Name) and node.value.id in ('self', 'cls'))
    ]


def test_no_module_outside_the_methods_reads_a_private_member_of_a_way():
    """A caller does the operations of `Way` (`Way.transferred`, `Way.rates`), never the private
    members of a way."""
    names, homes = _internals()
    found = [
        f'{path.relative_to(ROOT)}:{line}: {read}'
        for path in sorted((ROOT / 'napkin').rglob('*.py'))
        if path.resolve() not in homes
        for line, read in _reads_of(ast.parse(path.read_text(), str(path)), names)
    ]
    assert not found, found


def test_the_scan_finds_a_read_of_a_private_member_of_a_way():
    """A second door into a way: a private member that only the classes of the methods define, read on
    another object. A read on `self`, and of a name that another class also defines, is none."""
    names, homes = _internals()
    assert ROOT / 'napkin' / 'engine' / 'timeline' / 'way.py' in homes
    tree = ast.parse(
        'instance._test_requests(t, y)\nway._transferred(name, t)\nself._drift = None\nproblem._keys\n'
    )
    assert [read for _, read in _reads_of(tree, names)] == ['instance._test_requests', 'way._transferred']
