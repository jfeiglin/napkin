"""Canonical bytes (`napkin/program/canonical.py`), which the key of a stored run reads.

Two builds of one model give equal bytes, also with the rows of its tables in another order; a change
of a number, a unit, a name or the structure gives other bytes. A configuration's bytes leave out the
request (what to record, and the horizon) and keep everything that a run computes from. The bytes of
the values that the files of a run hold (a checkpoint's saved state, a stored run) read back as those
values, of the same types.
"""

import math
from dataclasses import dataclass, field, replace
from decimal import Decimal
from fractions import Fraction

import numpy as np
import pytest

from napkin.program import checkpoint, parts
from napkin.program.build import SINK, Builder, flow, q, value
from napkin.program.canonical import Malformed, configuration_bytes, decode, named, program_bytes, value_bytes
from napkin.program.checkpoint import Breakpoint
from napkin.program.config import (
    SAMPLED,
    Budgets,
    Configuration,
    InputValue,
    Limits,
    Numerics,
    Quantity,
    Request,
)
from napkin.program.record import Key

from .examples import EXAMPLES, PLACES, ROUTES, UNITS, network_program


@pytest.mark.parametrize('name', sorted(EXAMPLES))
def test_two_builds_of_one_model_give_equal_bytes(name):
    first, second = EXAMPLES[name](), EXAMPLES[name]()
    assert program_bytes(first.program) == program_bytes(second.program)
    assert configuration_bytes(first.configuration) == configuration_bytes(second.configuration)


def test_a_reordered_table_gives_equal_bytes():
    """Spec, "Worked network data and expected rates": reordering places.csv or routes.csv, or both,
    without editing a link cell, changes no named result. The rows are kept in the order of their
    ids and the links name rows, so the program is the same."""
    original = program_bytes(network_program())
    assert program_bytes(network_program(places=PLACES[::-1])) == original
    assert program_bytes(network_program(routes=ROUTES[::-1])) == original
    assert program_bytes(network_program(places=PLACES[1:] + PLACES[:1], routes=ROUTES[::-1])) == original


def tank(water=8, unit='L', name='water', capacity=5, upper=None):
    """The spec's tank and its clinic, with one thing changed."""
    b = Builder(UNITS)
    store = b.entity('tank', value(name, unit, water, lower=0, upper=upper))
    rate = f'{unit}/h'
    b.entity(
        'clinic', flow('delivery', getattr(store, name), SINK, capacity=q(capacity, rate), request=q(3, rate))
    )
    return b.finish()


def test_a_change_gives_other_bytes():
    variants = [
        tank(),
        tank(water=9),
        tank(unit='g'),
        tank(name='stock'),
        tank(capacity=6),
        tank(upper=20),
    ]
    found = [program_bytes(program) for program in variants]
    assert len(set(found)) == len(found)


def test_a_change_of_the_kind_of_a_number_gives_other_bytes():
    """An int, a float and a fraction are three numbers to the key, as they are three constants to
    `napkin/core`: the bytes never take one for another."""
    assert program_bytes(tank(water=8)) != program_bytes(tank(water=8.0))


def test_the_bytes_of_a_configuration_leave_out_the_request():
    plain = Configuration(Request(1))
    asked = Configuration(Request(5, everything=False, keys=(Key('tank', ('water',)),)))
    assert configuration_bytes(plain) == configuration_bytes(asked)


def test_a_change_of_a_configuration_gives_other_bytes():
    request = Request(1)
    variants = [
        Configuration(request),
        Configuration(request, mode=SAMPLED, seed=1),
        Configuration(request, mode=SAMPLED, seed=2),
        Configuration(request, inputs=(InputValue('tank', 'water', Quantity(9, 'L')),)),
        Configuration(request, inputs=(InputValue('tank', 'water', Quantity(9, 'g')),)),
        Configuration(request, limits=Limits(max_rounds=10)),
        Configuration(request, budgets=Budgets(fair_programs=5)),
        Configuration(request, numerics=Numerics(rtol=1e-6)),
    ]
    found = [configuration_bytes(configuration) for configuration in variants]
    assert len(set(found)) == len(found)


def test_a_value_with_no_canonical_bytes_is_refused():
    with pytest.raises(TypeError):
        program_bytes(replace(tank(), root=(object(),)))


# ---- the values of the files of a run: a checkpoint's saved state, a stored run ----------------------


class Held:
    """An object of a class that the caller lists: its bytes are its attributes."""

    def __init__(self, level, steps):
        self.level, self.steps = level, steps


@dataclass(frozen=True)
class Marked:
    """A record with a field that it does not compare."""

    value: int
    note: str = field(default='', compare=False)


KINDS = named(Breakpoint, Key, Held, Marked)


def again(value):
    return decode(value_bytes(value, (Held,)), KINDS)


def test_a_value_reads_back_from_its_bytes_with_its_types():
    for held in (
        0.1,
        1e-300,
        -0.0,
        math.inf,
        2**70,
        Fraction(1, 3),
        Decimal('2.50'),
        'tank é',
        (True, None, 'text', (1, 2.5)),
        [1, [2.0, Fraction(1, 2)], ()],
        {'b': 1, 'a': (2, [3])},
        {3, 1, 2},
        frozenset({'x', 'y'}),
        Breakpoint('tank.tick', 'tank'),
        Key('tank', ('water',)),
        (np.float64(0.1), np.int64(-7), np.bool_(True)),
    ):
        found = again(held)
        assert found == held
        assert value_bytes(found) == value_bytes(held)  # the types inside too
    assert math.isnan(again(math.nan))
    assert again(Decimal('2.50')).as_tuple() == Decimal('2.50').as_tuple()


def test_an_array_of_numpy_reads_back_with_its_type_and_shape():
    for held in (np.arange(6.0).reshape(2, 3), np.array([], dtype=np.int64), np.array([True, False])):
        found = again(held)
        assert found.dtype == held.dtype and found.shape == held.shape
        assert np.array_equal(found, held)


def test_values_of_other_kinds_give_other_bytes():
    values = (1, 1.0, True, Fraction(1), Decimal(1), '1', (1,), [1], {1}, frozenset({1}), {1: None})
    found = [value_bytes(value) for value in values]
    assert len(set(found)) == len(found)
    assert value_bytes(np.float64(1.0)) != value_bytes(1.0)
    assert value_bytes(np.array([1.0])) != value_bytes(np.array([[1.0]]))


def test_a_set_is_its_items_in_the_order_of_their_bytes_and_a_dict_keeps_its_order():
    names = [f'tank{k}.water' for k in range(40)]
    assert value_bytes(set(names)) == value_bytes(set(reversed(names)))
    assert value_bytes(dict.fromkeys(names)) != value_bytes(dict.fromkeys(reversed(names)))
    assert list(again(dict.fromkeys(reversed(names)))) == names[::-1]


def test_an_object_reads_back_by_its_attributes_only_when_its_class_is_listed():
    found = again(Held(1.5, (2, 'x')))
    assert type(found) is Held and vars(found) == {'level': 1.5, 'steps': (2, 'x')}
    with pytest.raises(TypeError, match='no canonical bytes of a Held'):
        value_bytes(Held(1.5, ()))
    with pytest.raises(Malformed, match='no object of this napkin is named Held'):
        decode(value_bytes(Held(1.5, ()), (Held,)), named(Key))


def test_a_field_that_a_record_does_not_compare_is_no_part_of_its_bytes():
    assert value_bytes(Marked(1, 'a')) == value_bytes(Marked(1, 'b'))
    assert again(Marked(1, 'a')).note == ''


def test_damaged_bytes_are_refused():
    data = value_bytes((Breakpoint('tank.tick'), [1.5, {2}]))
    for damaged in (data[:-1], data + b'N', data.replace(b'Breakpoint', b'Breakpoinz')):
        with pytest.raises(Malformed):
            decode(damaged, KINDS)


def test_two_classes_of_one_name_cannot_both_be_read():
    with pytest.raises(ValueError, match='Trigger'):
        named(parts.Trigger, checkpoint.Trigger)
