"""The gate of the language: the inventory knows each word of a program, and the generator draws each construct
and each pair of main constructs.

Nothing here runs a program: the tests compile. `NAPKIN_LANGUAGE_SEED` gives another first seed:

    NAPKIN_LANGUAGE_SEED=5000 python -B -m pytest tests/engine/language
"""

from __future__ import annotations

import dataclasses
import inspect
import os
from collections import Counter
from itertools import combinations
from typing import NamedTuple

import pytest

from napkin.core import ops
from napkin.model.language.problems import LanguageError
from napkin.program import parts, refs
from tests.engine.language import inventory
from tests.engine.language.judges import JUDGES, KINDS
from tests.engine.language.programs import MAIN, compiled, program

FIRST = int(os.environ.get('NAPKIN_LANGUAGE_SEED', '0'))
SEEDS = 200  # the programs that name no construct
EACH = 3  # how many programs hold each construct, at least

# {a construct that no text gives: why}. `test_no_text_gives_these` holds the first three to it.
NOT_IN_TEXT = {
    'op pos': 'the front end drops the sign of `+a`',
    'op any': 'in a text, `any` takes a collection, and is a reduction',
    'op all': 'in a text, `all` takes a collection, and is a reduction',
}
# {a pair of main constructs: the sentence of docs/language that forbids it}. There is none: two constructs
# can stand in two sets of stocks that nothing connects, so no rule about one set forbids a pair.
FORBIDDEN = {}
PAIRS = [pair for pair in map(frozenset, combinations(MAIN, 2)) if pair not in FORBIDDEN]


# ---- the inventory knows the whole of a program ------------------------------------------------------


def _records(module):
    """The dataclasses and named tuples that a module declares, with their fields."""
    found = {}
    for name, item in vars(module).items():
        if not inspect.isclass(item) or item.__module__ != module.__name__:
            continue
        if dataclasses.is_dataclass(item):
            found[name] = tuple(field.name for field in dataclasses.fields(item))
        elif hasattr(item, '_fields'):
            found[name] = item._fields
    return found


@pytest.mark.parametrize(('kind', 'module'), [('part', parts), ('ref', refs)])
def test_the_inventory_knows_each_class_and_each_field(kind, module):
    """A new class of a program, or a new field of a class, is a construct that the generator has to draw."""
    known = {name: tuple(fields.split()) for name, fields in inventory.RECORDS[kind].items()}
    assert _records(module) == known


def test_the_inventory_knows_each_operation():
    assert set(inventory.OPERATIONS) == set(ops.OPERATIONS)


@pytest.mark.parametrize('name', inventory.WORDS)
def test_the_inventory_knows_each_word(name):
    """The words of a program that are no class: the kinds of a value, the reductions, the families."""
    module = parts if hasattr(parts, name) else refs
    assert tuple(inventory.WORDS[name]) == tuple(getattr(module, name))


# ---- the generator draws the whole language ----------------------------------------------------------


class Drawn(NamedTuple):
    """What the programs of the gate hold: one entry of each list for each program."""

    constructs: list
    values: list  # how many stored values its members have
    horizons: list  # h


@pytest.fixture(scope='module')
def drawn():
    """The constructs of each program that the gate draws: `SEEDS` programs that name nothing, then programs
    that name the pairs and the constructs that are still missing. Each third program is a sampled run."""
    found, sizes, horizons = [], [], []

    def draw(want=()):
        seed = FIRST + len(found)
        model = compiled(program(seed, want), sample=None if seed % 3 else seed)
        found.append(inventory.constructs(model.program, model.configuration))
        sizes.append(
            sum(
                len(template.members) * sum(value.kind == parts.STATE for value in template.values)
                for template in model.program.templates
            )
        )
        horizons.append(float(model.configuration.request.horizon))

    for _ in range(SEEDS):
        draw()
    for pair in PAIRS:
        if not any(pair <= each for each in found):
            draw(tuple(sorted(pair)))
    counts = Counter(name for each in found for name in each)
    for name in inventory.CONSTRUCTS:
        for _ in range(counts[name], EACH if name not in NOT_IN_TEXT else 0):
            draw((name,))
    return Drawn(found, sizes, horizons)


def test_each_construct_is_drawn(drawn):
    counts = Counter(name for each in drawn.constructs for name in each)
    rare = {
        name: counts[name] for name in inventory.CONSTRUCTS if name not in NOT_IN_TEXT and counts[name] < EACH
    }
    assert not rare


def test_each_pair_of_main_constructs_is_drawn(drawn):
    met = {frozenset(pair) for each in drawn.constructs for pair in combinations(each & MAIN.keys(), 2)}
    assert not {tuple(sorted(pair)) for pair in PAIRS} - {tuple(sorted(pair)) for pair in met}


def test_no_text_gives_these(drawn):
    """The constructs of `NOT_IN_TEXT` are outside the reach of a text, so no program can hold them."""
    assert not any(NOT_IN_TEXT.keys() & each for each in drawn.constructs)
    model = compiled('scenario "sign"\n    horizon 1 h\nx = formula(+t / (1 h))\n')
    assert 'op pos' not in inventory.constructs(model.program)
    for name in ('any', 'all'):
        with pytest.raises(LanguageError):
            compiled(f'scenario "values"\n    horizon 1 h\nx = formula({name}(1 > 0, 2 > 1))\n')


def test_the_programs_differ_in_size_and_in_time(drawn):
    assert min(drawn.values) <= 5 and max(drawn.values) >= 50
    assert min(drawn.horizons) <= 1 and max(drawn.horizons) >= 100


def test_a_seed_gives_one_program():
    assert program(FIRST) == program(FIRST) != program(FIRST + 1)
    want = ('solver over a collection', 'gate that reads since')
    assert program(FIRST, want) == program(FIRST, want)


def test_an_unknown_construct_is_refused():
    with pytest.raises(ValueError, match='no construct of the inventory: a thing'):
        program(FIRST, ('a thing',))


# ---- the judges --------------------------------------------------------------------------------------


def test_each_construct_has_its_judge():
    """A new construct needs an entry that says which independent answer judges it."""
    assert set(JUDGES) == inventory.KNOWN
    assert set(JUDGES.values()) <= set(KINDS)
