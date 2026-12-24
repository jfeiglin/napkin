"""`napkin.dynamics` and the field of a run read the engine through interfaces (docs/python-api.md, "Dynamics",
"The interface"): "The module reads the engine through the names of `napkin.engine` only [...] `Field` reads
the method of each set only through the interface of the methods: the rates at a state (`Way.rates`)."
The rule of the names holds for all code outside the engine (`test_door.py`). The tests here hold the rest.
"""

import ast
from dataclasses import replace
from pathlib import Path

import numpy as np

from napkin.engine import Field
from napkin.engine.timeline.ways import Ways
from tests.dynamics.models import scheduled

FOLDER = Path(__file__).resolve().parents[2] / 'napkin' / 'dynamics'


def _private(tree):
    """The private members of another object that a module reads."""
    return [
        node.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and node.attr.startswith('_')
        and not node.attr.endswith('__')
        and getattr(node.value, 'id', None) != 'self'
    ]


def test_the_analysis_reads_no_private_member_of_another_object():
    found = {path.name: _private(ast.parse(path.read_text())) for path in sorted(FOLDER.glob('*.py'))}
    assert found and not any(found.values()), found


def test_the_scan_finds_a_private_member():
    assert _private(ast.parse('rates = way._rates, self._rates, way.__class__\n')) == ['_rates']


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
