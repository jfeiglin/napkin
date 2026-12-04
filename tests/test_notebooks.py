"""The notebooks of the catalogue (`scenarios/**/*.ipynb`, audit 4.6 and 5.12).

A committed notebook has no outputs and no execution counts: a reader runs it. Its code reads only
the public API of napkin (`napkin.__all__`; of the module `store`, `use` and `default_directory`), so
a change to an internal name does not break it. And it runs without a browser: the deep test runs
its code cells in order in one fresh process, from the notebook's folder, as a kernel would, with no
Jupyter. A notebook has no magic commands (`%`, `!`), which only a kernel of IPython reads. The
libraries of the notebooks (a Jupyter host and Matplotlib) have pinned versions: the extra `notebook`
of `pyproject.toml`, and `requirements-notebook.lock` for what they need beyond `requirements.lock`.
"""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

import napkin

ROOT = Path(__file__).resolve().parents[1]
NOTEBOOKS = sorted(
    path for path in (ROOT / 'scenarios').rglob('*.ipynb') if '.ipynb_checkpoints' not in path.parts
)
# The names of the public module `store` that a script uses (docs/python-api.md, "store").
STORE = {'use', 'default_directory'}
# The attributes of `napkin` that are no export: plain values.
PLAIN = {'__version__', 'SCHEMA_VERSION'}
# The notebooks that stop today, with the reason. A strict xfail: remove the entry when the cause goes.
STOPS = {
    'scenarios/heat_wave_blackout/explore.ipynb': (
        'results/paired-spreads.json names an older revision of the model: the repair changed the bytes '
        'of every program, so its model hash. Write it again: python -B -m tools.publish --write '
        '--scenario heat_wave_blackout --sample-spreads'
    ),
}
# Run the cells of a notebook (argv[1]) in order, in one namespace, from its folder.
RUNNER = """
import json, os, sys
path = sys.argv[1]
os.chdir(os.path.dirname(path))
namespace = {'__name__': '__main__'}
for index, cell in enumerate(json.load(open(path, encoding='utf-8'))['cells']):
    if cell['cell_type'] == 'code':
        exec(compile(''.join(cell['source']), f'{path}[{index}]', 'exec'), namespace)
"""


def code_cells(path):
    """The source of each code cell of a notebook, in order."""
    return [
        ''.join(cell['source'])
        for cell in json.loads(path.read_text(encoding='utf-8'))['cells']
        if cell['cell_type'] == 'code'
    ]


def ids(paths):
    return [path.relative_to(ROOT).as_posix() for path in paths]


def pins(path):
    """The versions that a lock file pins, by the normalized name of each library."""
    lines = path.read_text(encoding='utf-8').splitlines()
    found = [line.split('==') for line in lines if line and not line.startswith('#')]
    return {re.sub(r'[-_.]+', '-', name).lower(): version for name, version in found}


def test_the_libraries_of_the_notebooks_have_pinned_versions():
    """The notebook lock pins each library of the extra `notebook` at the version of the extra, and no
    library of `requirements.lock`, which a reader installs with it."""
    project = tomllib.loads((ROOT / 'pyproject.toml').read_text(encoding='utf-8'))['project']
    extra = {
        name.lower(): version
        for name, version in (pin.split('==') for pin in project['optional-dependencies']['notebook'])
    }
    notebook = pins(ROOT / 'requirements-notebook.lock')
    assert extra.keys() == {'jupyterlab', 'matplotlib'}
    assert extra.items() <= notebook.items()
    assert notebook.keys().isdisjoint(pins(ROOT / 'requirements.lock'))


def test_the_catalogue_has_its_notebook():
    assert ids(NOTEBOOKS) == ['scenarios/heat_wave_blackout/explore.ipynb']


@pytest.mark.parametrize('path', NOTEBOOKS, ids=ids(NOTEBOOKS))
def test_a_committed_notebook_has_no_outputs(path):
    cells = json.loads(path.read_text(encoding='utf-8'))['cells']
    found = [
        index
        for index, cell in enumerate(cells)
        if cell['cell_type'] == 'code' and (cell['outputs'] or cell['execution_count'] is not None)
    ]
    assert found == []


def internal_names(source):
    """The names of napkin that a source reads and that are not public: each module that it imports
    from napkin other than `napkin`, each name that it imports from `napkin` or reads of it that is
    no export, and each name that it reads of the module `store` that is not public; and each line
    that is a magic command."""
    found = [line for line in source.splitlines() if line.lstrip().startswith(('%', '!'))]
    if found:
        return found
    tree = ast.parse(source)
    package, stores = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.partition('.')[0] != 'napkin':
                    continue
                if alias.name != 'napkin':
                    found.append(alias.name)
                package.add(alias.asname or alias.name)
        elif isinstance(node, ast.ImportFrom) and (node.module or '').partition('.')[0] == 'napkin':
            if node.module != 'napkin':
                found.append(node.module)
                continue
            for alias in node.names:
                if alias.name not in napkin.__all__:
                    found.append(f'napkin.{alias.name}')
                elif alias.name == 'store':
                    stores.add(alias.asname or alias.name)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute):
            continue
        owner = ast.unparse(node.value)
        if owner in package and node.attr not in {*napkin.__all__, *PLAIN}:
            found.append(f'napkin.{node.attr}')
        store = owner in stores or owner in {f'{name}.store' for name in package}
        if store and node.attr not in STORE:
            found.append(f'napkin.store.{node.attr}')
    return found


@pytest.mark.parametrize('path', NOTEBOOKS, ids=ids(NOTEBOOKS))
def test_a_notebook_reads_only_the_public_api(path):
    assert [name for source in code_cells(path) for name in internal_names(source)] == []


@pytest.mark.parametrize(
    ('source', 'internal'),
    [
        ('import napkin\nnapkin.run', []),
        ('from napkin import edits_for, store\nstore.use(store.default_directory())', []),
        ('import napkin\nnapkin.store.use(napkin.store.default_directory())', []),
        ('import napkin.engine', ['napkin.engine']),
        ('from napkin.engine import edits_for', ['napkin.engine']),
        ('from napkin import paths', ['napkin.paths']),
        ('import napkin\nnapkin.paths', ['napkin.paths']),
        ('from napkin import store as s\ns.key', ['napkin.store.key']),
        ('import napkin as n\nn.store.activate(None)', ['napkin.store.activate']),
        ('%matplotlib inline', ['%matplotlib inline']),
    ],
)
def test_the_check_finds_each_internal_name(source, internal):
    assert internal_names(source) == internal


@pytest.mark.deep
@pytest.mark.parametrize(
    'path',
    [
        pytest.param(path, marks=pytest.mark.xfail(strict=True, reason=STOPS[name]) if name in STOPS else ())
        for path, name in zip(NOTEBOOKS, ids(NOTEBOOKS))
    ],
    ids=ids(NOTEBOOKS),
)
def test_a_notebook_runs_from_its_folder(path):
    """Its runs come from the run store of the test (`store.default_directory`), which the notebook
    turns on. A chart draws on no screen (`MPLBACKEND`), where Matplotlib is installed."""
    environment = {**os.environ, 'PYTHONPATH': str(ROOT), 'MPLBACKEND': 'Agg', 'PYTHONDONTWRITEBYTECODE': '1'}
    done = subprocess.run(
        [sys.executable, '-c', RUNNER, str(path)],
        cwd=path.parent,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-3000:]
