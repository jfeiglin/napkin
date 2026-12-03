"""The public Python API (`napkin/__init__.py`): compile, run, read, report, play, study, the
members of a template and the dynamics, each the object of the module that defines it, loaded on
first use (D-24).

`import napkin` loads no other module of the package, nor numpy, scipy or jsonschema: a property of a
fresh interpreter, not a timing. The file names each export's module as text and imports none.
"""

from __future__ import annotations

import ast
import importlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

import napkin

ROOT = Path(__file__).resolve().parents[1]

# The public API, each with the module that defines it. `spread` and `dynamics` are modules.
API = {
    'load_scenario': 'napkin.model.compile',
    'load_package': 'napkin.package',
    'run': 'napkin.engine.timeline',
    'read': 'napkin.engine.timeline.record',
    'report': 'napkin.engine.report',
    'Lag': 'napkin.engine.report',
    'Session': 'napkin.session',
    'study': 'napkin.engine.study',
    'monte_carlo': 'napkin.engine.uncertainty',
    'spread': 'napkin.spread',
    'instances': 'napkin.model.views',
    'dynamics': 'napkin.dynamics',
}
# The names of the old API that are gone: the old report, the old studies, and the player's actors,
# which breakpoints and checkpoints replace (slice S7); the session is a client of the checkpoints.
GONE = ('sample_result', 'evaluate_study', 'evaluate_uncertainty', 'uncertainty_report', 'actors')

# The modules whose loading `import napkin` must not cause, by their top-level name.
HEAVY = ('numpy', 'scipy', 'jsonschema')


def fresh(code):
    """The standard output of `code` in a fresh interpreter that imports this checkout's package."""
    environment = {**os.environ, 'PYTHONPATH': str(ROOT)}
    done = subprocess.run(
        [sys.executable, '-B', '-c', code],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.split()


LOADED = 'import sys; print(*sorted(m for m in sys.modules if m.partition(".")[0] in ("napkin", *{heavy})))'


def test_the_package_file_imports_no_module_of_the_package():
    """The file names the module of each export as text and has no import statement of the package,
    also in a function body: a module of the package loads only at the first use of its export."""
    tree = ast.parse((ROOT / 'napkin' / '__init__.py').read_bytes())
    named = [
        node
        for node in ast.walk(tree)
        if (isinstance(node, ast.ImportFrom) and (node.level or (node.module or '').startswith('napkin')))
        or (isinstance(node, ast.Import) and any(a.name.partition('.')[0] == 'napkin' for a in node.names))
    ]
    assert named == []


def test_import_napkin_loads_no_other_module_of_the_package_nor_numpy_or_scipy():
    found = fresh(f'import napkin; print(napkin.__file__); {LOADED.format(heavy=HEAVY)}')
    assert found[0] == str(ROOT / 'napkin' / '__init__.py')
    assert found[1:] == ['napkin']


def test_an_export_loads_its_module_on_first_use():
    """The laziness is real: the first use of an export loads the compiler, and only then."""
    found = fresh(f'import napkin; napkin.load_scenario; {LOADED.format(heavy=HEAVY)}')
    assert {'napkin.model.compile', 'napkin.model'} <= set(found)
    assert 'napkin.engine.study' not in found


def test_a_name_that_is_no_export_is_no_attribute_and_a_submodule_still_imports():
    with pytest.raises(AttributeError, match='no attribute'):
        napkin.load_everything  # noqa: B018
    assert fresh('from napkin import store, paths; print(store.__name__, paths.__name__)') == [
        'napkin.store',
        'napkin.paths',
    ]


def test_the_exports_are_the_api_and_the_old_names_are_gone():
    assert napkin._EXPORTS == API
    assert sorted(napkin.__all__) == sorted(API)
    assert set(napkin.__all__) <= set(dir(napkin))
    for name in GONE:
        with pytest.raises(AttributeError):
            getattr(napkin, name)


@pytest.mark.parametrize('name', list(API))
def test_each_export_is_the_object_of_its_module(name):
    module = importlib.import_module(API[name])
    value = getattr(napkin, name)
    if name in ('dynamics', 'spread'):
        assert value is module
    else:
        assert value is getattr(module, name) and value.__module__ == module.__name__
    # The value is kept, so the next use asks the module no more.
    assert vars(napkin)[name] is value


def test_the_version_and_the_schema_version_are_plain_attributes():
    """The studies import the schema version by name (`engine/study.py`)."""
    assert {'__version__', 'SCHEMA_VERSION'} <= set(vars(napkin))
    assert napkin.SCHEMA_VERSION == '0.0.1' and isinstance(napkin.__version__, str)


@pytest.mark.smoke
def test_load_scenario_accepts_a_package_folder(tmp_path):
    from napkin.commands.new import files

    for relative, content in files(variants=('east',)).items():
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    for folder in (tmp_path, tmp_path / 'variants' / 'east'):
        from_folder = napkin.load_scenario(folder)
        from_file = napkin.load_scenario(folder / 'model.scn')
        assert from_folder.artifact().data() == from_file.artifact().data()
        assert from_folder.configuration == from_file.configuration
