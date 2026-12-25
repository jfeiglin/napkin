"""The relations between runs hold on random programs and on small texts, and each reports a broken engine.

The programs come from `programs.SOURCES`. Each random program meets some of the relations, and each relation
some of the programs: a few in the everyday tests, and many in the deep tests. A model with a draw also runs with
a seed. The faults that the relations found have a small text each in `programs.py`, and a strict `xfail` here:
the repair of the engine makes that test pass, and then the mark goes (`REPAIRED`).
"""

from __future__ import annotations

from dataclasses import replace
from functools import cache

import pytest

from tests.engine.relations import balance, running, writing
from tests.engine.relations.broken import FAULTS, Broken
from tests.engine.relations.programs import (
    CAPACITY_OF_ONE_TIME,
    MOVING_KEY,
    RANKS_OF_ONE_TIME,
    SHARE_THAT_NO_STOCK_SHOWS,
    SOURCES,
    SWITCH_IN_A_SUM,
    TEXTS,
    TWO_READERS_OF_RATES,
    UNITS,
    text_case,
)
from tests.engine.relations.runs import Case, Engine, NotApplicable

RELATIONS = {
    'joined': writing.joined,
    'idle': writing.idle,
    'rewritten': writing.rewritten,
    'reordered': writing.reordered,
    'renamed': writing.renamed,
    'respelled': writing.respelled,
    'redeclared': writing.redeclared,
    'scaled': writing.scaled,
    'slowed': writing.slowed,
    'constant_formulas': writing.constant_formulas,
    'named_formulas': writing.named_formulas,
    'restated': writing.restated,
    'templated': writing.templated,
    'repeated': writing.repeated,
    'expanded': writing.expanded,
    'halved': writing.halved,
    'longer': running.longer,
    'restarted': running.restarted,
    'stepped': running.stepped,
    'selected': running.selected,
    'resumed': running.resumed,
    'conserved': balance.conserved,
    'limited': balance.limited,
    'served': balance.served,
}
EVERYDAY = 12  # programs of each random source; each meets one relation in `SHARE`
SHARE = 6
DRAWS = 4  # the number of the text whose members and occurrences draw
DEEP = 300  # programs of each random source in the deep tests; each meets one relation in three


@cache
def engine():
    """The engine under test, with the answers that the tests of this process asked."""
    return Engine()


def apply(name, source, number, asked, **options):
    """The differences that a relation finds on a program, or None where it says nothing about the program."""
    case = replace(SOURCES[source](number), **options)
    try:
        if name == 'joined':
            other = replace(SOURCES[source](number + 7), **options)
            return writing.joined(case, other, asked)
        return RELATIONS[name](case, asked)
    except NotApplicable:
        return None


def shared(count, share):
    """(a relation, a number) for `count` programs, so that a relation meets one program in `share`."""
    return [
        pytest.param(name, number, id=f'{name}-{number}')
        for number in range(count)
        for k, name in enumerate(RELATIONS)
        if (number + k) % share == 0
    ]


@pytest.mark.parametrize(('name', 'number'), shared(EVERYDAY, SHARE))
def test_a_relation_holds_on_a_random_program(name, number):
    for source in SOURCES:
        if source != 'texts':
            assert not apply(name, source, number, engine()), source


@pytest.mark.parametrize(('name', 'number'), shared(len(TEXTS), 4))
def test_a_relation_holds_on_a_text(name, number):
    assert not apply(name, 'texts', number, engine(), seed=number)


def test_another_process_gives_the_same_bytes():
    assert not running.resumed_elsewhere(text_case(DRAWS, seed=1), engine())


# ---- each relation can fail -----------------------------------------------------------------------------

# {the name of a relation: the source and the number of a program on which its fault shows}
SHOWN = {
    'joined': ('plants', 0),
    'idle': ('plants', 0),
    'rewritten': ('plants', 0),
    'reordered': ('texts', 5),
    'renamed': ('texts', 5),
    'respelled': ('plants', 0),
    'redeclared': ('plants', 3),
    'scaled': ('plants', 0),
    'slowed': ('texts', 8),
    'constant_formulas': ('plants', 0),
    'named_formulas': ('plants', 0),
    'restated': ('plants', 0),
    'templated': ('plants', 4),
    'repeated': ('plants', 0),
    'expanded': ('texts', 3),
    'halved': ('plants', 8),
    'longer': ('plants', 0),
    'restarted': ('plants', 0),
    'stepped': ('plants', 0),
    'selected': ('plants', 0),
    'resumed': ('plants', 0),
    'conserved': ('plants', 0),
    'limited': ('plants', 4),
    'served': ('plants', 0),
}


@pytest.mark.parametrize('name', RELATIONS)
def test_a_relation_reports_a_broken_engine(name):
    source, number = SHOWN[name]
    assert apply(name, source, number, engine()) == [], 'the relation holds on the engine itself'
    assert apply(name, source, number, Engine(Broken(FAULTS[name])))


def test_another_process_with_another_order_of_its_texts_is_reported():
    broken = Engine(Broken(FAULTS['resumed_elsewhere']))
    # Two processes can have one order of three names by chance, and hardly in each of eight pairs.
    assert any(running.resumed_elsewhere(text_case(5), broken, hash_seed=seed) for seed in range(1, 9))


# ---- the faults of the engine that the relations found ------------------------------------------------------

# {a fault: (the relation that reports it, a small text)}
FOUND = {
    'a priority by a moving key keeps its order until a write changes a key': (running.restarted, MOVING_KEY),
    'a step does not meet a switch that a reduction reads': (writing.expanded, SWITCH_IN_A_SUM),
    'a step does not meet the bend of a rate that no stock shows': (
        balance.limited,
        SHARE_THAT_NO_STOCK_SHOWS,
    ),
}
# The faults that the engine had, in the same form.
REPAIRED = {
    'a stop between two writes of a rank keeps the first order': (running.resumed, RANKS_OF_ONE_TIME),
    'a stop between two writes of a capacity raises': (running.resumed, CAPACITY_OF_ONE_TIME),
    'a request that reads a constant rate beside one that reads a moving rate': (
        balance.served,
        TWO_READERS_OF_RATES,
    ),
}


@pytest.mark.parametrize('fault', FOUND)
def test_a_fault_that_the_relations_found(fault, request):
    request.applymarker(pytest.mark.xfail(strict=True, reason=fault))
    relation, text = FOUND[fault]
    assert not relation(Case(text, UNITS), engine())


@pytest.mark.parametrize('fault', REPAIRED)
def test_a_fault_that_the_engine_had_stays_away(fault):
    relation, text = REPAIRED[fault]
    assert not relation(Case(text, UNITS), engine())


# ---- the larger counts --------------------------------------------------------------------------------------


@pytest.mark.deep
@pytest.mark.parametrize(('name', 'number'), shared(DEEP, 3))
def test_a_relation_holds_on_many_programs(name, number):
    for source in SOURCES:
        if source != 'texts':
            assert not apply(name, source, number, Engine()), source


@pytest.mark.deep
@pytest.mark.parametrize('number', range(len(TEXTS)))
def test_another_process_gives_the_same_bytes_for_each_text(number):
    assert not running.resumed_elsewhere(text_case(number, seed=1), engine(), stop=number % 3)


@pytest.mark.deep
@pytest.mark.parametrize('seed', [None, 1], ids=['median', 'sampled'])
@pytest.mark.parametrize('number', range(len(TEXTS)))
@pytest.mark.parametrize('name', RELATIONS)
def test_a_relation_holds_on_each_text(name, number, seed):
    assert not apply(name, 'texts', number, engine(), seed=seed)
