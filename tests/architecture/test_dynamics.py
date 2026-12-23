"""`napkin.dynamics` reads the engine through its public names (docs/python-api.md, "Dynamics", "The
interface"): "The module reads the engine through one module, `napkin.engine.field` [...] That module reads
the method of each set only through the interface of the methods: the rates at a state (`Way.rates`). Of the
rest of the engine, the module uses public names only."
"""

import ast
from dataclasses import replace
from pathlib import Path

import numpy as np

from napkin.engine.field import Field
from napkin.engine.timeline.ways import Ways
from tests.dynamics.models import scheduled

FOLDER = Path(__file__).resolve().parents[2] / 'napkin' / 'dynamics'
# What the analysis imports of the engine: the interface of the module of the field, and public names.
ENGINE = {
    'engine.field': {'FAILURES', 'Field', 'at_start', 'ranges'},
    'engine.failures': {'SimulationError'},
    'engine.sampling': {'stream'},
    'engine.timeline': {'read', 'run'},
    'engine.timeline.record': {'key_of'},  # the record key of a path, which `read` finds for each path
}


def _outside(tree):
    """What a module of the package takes of the engine outside `ENGINE`, and its reads of a private
    member of another object."""
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [each.name for each in node.names if each.name.startswith('napkin.engine')]
        elif isinstance(node, ast.ImportFrom):
            module = (node.module or '').removeprefix('napkin.')
            if module.partition('.')[0] == 'engine' or (not module and node.level > 1):
                found += [each.name for each in node.names if each.name not in ENGINE.get(module, ())]
        elif isinstance(node, ast.Attribute) and node.attr.startswith('_') and not node.attr.endswith('__'):
            found += [node.attr] if getattr(node.value, 'id', None) != 'self' else []
    return found


def test_the_analysis_reads_the_engine_through_its_public_names():
    found = {path.name: _outside(ast.parse(path.read_text())) for path in sorted(FOLDER.glob('*.py'))}
    assert found and not any(found.values()), found


def test_the_scan_finds_a_second_door_into_the_engine():
    text = (
        'import napkin.engine.timeline.ways\nfrom .. import engine\nfrom ..engine.timeline.ways import WAYS\n'
        'from ..engine.field import Field, _sets\nrates = way._rates, self._rates, way.__class__\n'
    )
    assert _outside(ast.parse(text)) == ['napkin.engine.timeline.ways', 'engine', 'WAYS', '_sets', '_rates']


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


def test_the_field_reads_an_instance_of_a_way_only_through_the_interface_of_way(monkeypatch):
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
    field = Field(program, replace(configuration, method='sparse'))
    assert [part.way.method for part in watched.values()] == ['sparse']
    assert field.rates(1.0, np.array([4.0])).tolist() == [0.0]
    assert field.rates(5.0, np.array([4.0])).tolist() == [4.0]
    assert read == {'moves', 'stores', 'rates'}
