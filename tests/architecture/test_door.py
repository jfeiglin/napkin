"""The engine has one door, the names of `napkin.engine` (docs/python-api.md, "How the names load"): "a
module outside the engine that takes a name from one of its modules (`napkin.engine.timeline`) fails a
test". The rule has no exception in `napkin/`, `tools/` and `scenarios/`. A test of a part of the engine
itself, in `tests/`, imports that part (docs/scoping/engine-core/internal-tests.md lists these tests).
"""

import ast
import re
from pathlib import Path

import napkin
from napkin import engine

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / 'napkin' / 'engine'
# A module of the engine, or a name in it, written as one text: what `import_module`, a patch or a table
# of names takes.
DOTTED = re.compile(r'(?:napkin\.)?engine\.\w[\w.]*(?::\w+)?')


def _absolute(node, package):
    """The absolute name of the module of a `from ... import`, in a module of `package`."""
    if not node.level:
        return node.module or ''
    parts = package.split('.')[: len(package.split('.')) - node.level + 1]
    return '.'.join([*parts, *([node.module] if node.module else [])])


def _past_the_door(text, package=''):
    """What a module of `package` takes of the engine past its door, as texts: an import of a module of
    the engine, an import of the package itself (its modules are attributes of it), a name that the door
    does not have, and a module of the engine that a text names."""
    found = []
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Import):
            found += [each.name for each in node.names if f'{each.name}.'.startswith('napkin.engine.')]
        elif isinstance(node, ast.ImportFrom):
            module = _absolute(node, package)
            if module == 'napkin':
                found += ['napkin.engine' for each in node.names if each.name == 'engine']
            elif module == 'napkin.engine':
                found += [each.name for each in node.names if each.name not in engine._EXPORTS]
            elif module.startswith('napkin.engine.'):
                found.append(module)
        elif isinstance(node, ast.Attribute) and ast.unparse(node) == 'napkin.engine':
            found.append('napkin.engine')
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and DOTTED.fullmatch(node.value):
            found.append(node.value)
    return found


def _outside():
    """Each Python file of `napkin/`, `tools/` and `scenarios/` that is no part of the engine."""
    for folder in ('napkin', 'tools', 'scenarios'):
        for path in sorted((ROOT / folder).rglob('*.py')):
            if FOLDER not in path.parents:
                yield path


def test_no_module_outside_the_engine_goes_past_its_door():
    found = {}
    for path in _outside():
        name = path.relative_to(ROOT)
        past = _past_the_door(path.read_text(encoding='utf-8'), '.'.join(name.parent.parts))
        if past:
            found[name.as_posix()] = past
    assert found == {}


def test_the_scan_finds_each_way_past_the_door():
    text = (
        'import napkin.engine\n'
        'import napkin.engine.timeline.ways\n'
        'from napkin import engine\n'
        'from napkin.engine import run, numerics\n'
        'from napkin.engine.timeline import run\n'
        'from .. import engine, store\n'
        'from ..engine import read, _EXPORTS\n'
        'from ..engine.timeline.record import key_of\n'
        "import_module('napkin.engine.field')\n"
        "names = {'run': 'engine.timeline'}\n"
        'napkin.engine.run(program, configuration)\n'
        '"""`napkin.engine.run` gives the record."""\n'
    )
    assert sorted(_past_the_door(text, 'napkin.commands')) == sorted(
        [
            *['napkin.engine'] * 4,
            'napkin.engine.timeline.ways',
            'numerics',
            'napkin.engine.timeline',
            '_EXPORTS',
            'napkin.engine.timeline.record',
            'napkin.engine.field',
            'engine.timeline',
        ]
    )


def _of_the_table():
    """The files that the table of the internal tests lists."""
    text = (ROOT / 'docs/scoping/engine-core/internal-tests.md').read_text(encoding='utf-8')
    return set(re.findall(r'^\| `(tests/\S+\.py)` \| [^|]+\| [^|]+\| [^|]+\| \*\*', text, re.MULTILINE))


def test_the_table_lists_each_file_of_the_tests_that_imports_a_module_of_the_engine():
    """docs/scoping/engine-core/internal-tests.md decides at the switch to the new core whether a rule of
    the language keeps its test, so no file may be missing. `_imported` counts the imports only: a test of
    the scans writes such names as text."""
    found = {
        path.relative_to(ROOT).as_posix()
        for path in sorted((ROOT / 'tests').rglob('*.py'))
        if _imported(ast.parse(path.read_text(encoding='utf-8')))
    }
    listed = _of_the_table()
    assert (sorted(found - listed), sorted(listed - found)) == ([], [])


def _imported(tree):
    """Whether a file of the tests imports a module of the engine, or a name that is not of its door."""
    return any(
        any(each.name.startswith('napkin.engine.') for each in node.names)
        if isinstance(node, ast.Import)
        else (node.module or '').startswith('napkin.engine.')
        or (node.module == 'napkin.engine' and any(e.name not in engine._EXPORTS for e in node.names))
        for node in ast.walk(tree)
        if isinstance(node, ast.Import | ast.ImportFrom)
    )


def test_the_public_names_of_napkin_come_through_the_door():
    """The names of `napkin` that belong to the engine are the objects of the door."""
    names = [name for name, path in napkin._EXPORTS.items() if path == 'engine']
    assert {'run', 'read', 'report', 'study', 'monte_carlo'} <= set(names)
    assert all(getattr(napkin, name) is getattr(engine, name) for name in names)


def test_no_module_of_the_engine_hides_a_name_of_the_door():
    """The import of `napkin/engine/x.py` sets the attribute `x` of the package, whatever `x` was."""
    modules = {path.stem for path in FOLDER.glob('*.py')} | {
        path.parent.name for path in FOLDER.glob('*/__init__.py')
    }
    assert modules & set(engine._EXPORTS) == set()


def test_each_engine_gives_names_of_the_door_only():
    assert engine.DEFAULT in engine.ENGINES
    for name, given in engine.ENGINES.items():
        assert set(given) <= set(engine._EXPORTS), name
