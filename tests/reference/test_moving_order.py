"""`priority(C.by(key).f)` with a key that moves: the order follows the keys (docs/design/decisions.md, change 52).

Where the keys of two members cross, their order changes. Where the motion brings keys together and would
push them apart again on each side, the members share what is there so that their keys stay equal: n members
have n - 1 unknown shares, one for each key that stays equal to another. Each test works its numbers by
hand, for 10 h with a source that gives 3 L/h."""

import pytest

from tests.reference.judge import judged
from tests.reference.test_numerical_mode import near, values

SUPPLY = """plant:
    w: L = 100 L in [0 L,]
        outflow.capacity = 3 L/h
        outflow.allocation = priority({order})
"""


def tanks(levels, requests=None, capacities=None, order='Tank.instances.by(s).fill'):
    """A program with a tank for each level, which asks for 100 L/h (or its request) from one source."""
    requests, capacities = requests or {}, capacities or {}
    text = """Tank:
    s: L = 0 L in [0 L,]
    ask: L/h = 100 L/h
    most: L/h = 100 L/h
    flow fill: plant.w -> this.s
        request = formula(this.ask)
        capacity = formula(this.most)
"""
    for name, level in levels.items():
        text += f'{name}: Tank\n    s = {level} L\n'
        text += f'    ask = {requests[name]} L/h\n' if name in requests else ''
        text += f'    most = {capacities[name]} L/h\n' if name in capacities else ''
    return text + SUPPLY.format(order=order)


def levels(text, names, times):
    """The levels at the times by the numerical mode, which are those of the exact mode where it covers the
    program."""
    paths = [f'{name}.s' for name in names]
    found = values(text, paths, times)
    exact = values(text, paths, times, by=judged)
    assert [found[path] for path in paths] == [near(exact[path]) for path in paths]
    return [found[path] for path in paths]


def test_two_tanks_emptiest_first():
    """a gets 3 L/h from 1 L and is at 4 L, the level of b, at 1 h. Then each gets 1.5 L/h: 17.5 L at 10 h."""
    assert levels(tanks({'a': 1, 'b': 4}), 'ab', [0.5, 1.0, 2.0, 10.0]) == [
        near([2.5, 4, 5.5, 17.5]),
        near([4, 4, 5.5, 17.5]),
    ]


def test_three_tanks_join_one_after_the_other():
    """a meets b at 4 L after 1 h. The two go up by 1.5 L/h and meet c at 7 L after 2 h more. Then each of the
    three gets 1 L/h: 14 L at 10 h."""
    assert levels(tanks({'a': 1, 'b': 4, 'c': 7}), 'abc', [1.0, 3.0, 10.0]) == [
        near([4, 7, 14]),
        near([4, 7, 14]),
        near([7, 7, 14]),
    ]


def test_four_tanks_that_start_equal():
    """Each gets a fourth of 3 L/h: 4 + 0.75 t."""
    assert levels(tanks(dict.fromkeys('abcd', 4)), 'abcd', [4.0]) == [near([7])] * 4


def test_unequal_requests_that_leave_room_for_equal_levels():
    """a asks for 2 L/h and b for 6 L/h. With a first, a gets 2 and b 1; with b first, b gets 3 and a none. An
    average of the two gives 1.5 L/h to each, which keeps the levels equal. In proportion to the requests, a
    would get 0.75 L/h."""
    found = levels(tanks({'a': 4, 'b': 4}, {'a': 2, 'b': 6}), 'ab', [2.0, 10.0])
    assert found == [near([7, 19]), near([7, 19])]


def test_three_unequal_requests_that_leave_room_for_equal_levels():
    """The tanks ask for 2, 6 and 100 L/h. Each can get 1 L/h: 14 L each at 10 h. The three shares have two
    unknowns."""
    found = levels(tanks(dict.fromkeys('abc', 4), {'a': 2, 'b': 6}), 'abc', [10.0])
    assert found == [near([14])] * 3


def test_keys_that_move_at_different_rates_for_one_share():
    """The key is the level over the size of the tank, 1 L and 2 L. b needs two times the rate of a to keep the
    keys equal: 1 and 2 L/h, so 10 L and 20 L from empty."""
    text = tanks({'a': 0, 'b': 0}, order='Tank.instances.by(part).fill').replace(
        '    ask: L/h', '    size: L = 1 L\n    part = formula(this.s / this.size)\n    ask: L/h'
    )
    found = levels(text.replace('b: Tank\n', 'b: Tank\n    size = 2 L\n'), 'ab', [10.0])
    assert found == [near([10]), near([20])]


def test_a_member_that_asks_for_too_little_leaves_the_group():
    """b asks for 1 L/h, so it cannot go up by 1.5 L/h with a. From 1 h, where a meets it at 4 L, b falls behind,
    is first and gets 1 L/h, and a gets the other 2 L/h."""
    found = levels(tanks({'a': 1, 'b': 4}, {'b': 1}), 'ab', [1.0, 10.0])
    assert found == [near([4, 22]), near([4, 13])]


def test_a_member_whose_capacity_is_too_small_leaves_the_group():
    """a takes at most 0.5 L/h, and falls behind from the start. b and c share the other 2.5 L/h."""
    found = levels(tanks(dict.fromkeys('abc', 4), capacities={'a': 0.5}), 'abc', [2.0, 10.0])
    assert found == [near([5, 9]), near([6.5, 16.5]), near([6.5, 16.5])]


def test_a_supply_that_serves_each_request_leaves_the_order_without_effect():
    """The tanks ask for 0.5 and 2.5 L/h, and get them: the levels cross at 4.75 L after 1.5 h and go on."""
    found = levels(tanks({'a': 4, 'b': 1}, {'a': 0.5, 'b': 2.5}), 'ab', [1.0, 1.5, 10.0])
    assert found == [near([4.5, 4.75, 9]), near([3.5, 4.75, 26])]


def test_fullest_first_drives_the_levels_apart():
    """The first tank gets all, and its level goes away from the other: the order never changes."""
    order = 'Tank.instances.by(back).fill'
    text = tanks({'a': 1, 'b': 4}, order=order).replace(
        '    ask: L/h', '    back: formula(L) = formula(-this.s)\n    ask: L/h'
    )
    assert levels(text, 'ab', [2.0, 10.0]) == [near([1, 1]), near([10, 34])]


def test_a_key_that_is_a_formula_of_the_time():
    """The rank of a is t, and the rank of b is 3 h: a is first until 3 h, and then b."""
    text = tanks({'a': 0, 'b': 0}, order='Tank.instances.by(rank).fill').replace(
        '    ask: L/h',
        '    late: h = 0 h\n    pace = 0\n    rank: formula(h) = formula(this.late + this.pace * t)\n    ask: L/h',
    )
    text = text.replace('a: Tank\n', 'a: Tank\n    pace = 1\n').replace(
        'b: Tank\n', 'b: Tank\n    late = 3 h\n'
    )
    assert levels(text, 'ab', [3.0, 10.0]) == [near([9, 9]), near([0, 21])]


def test_the_group_ends_where_a_drain_makes_equal_levels_impossible():
    """b loses 1.5 t L/h to outside. The two stay at one level while 3 L/h can make up for it: a gets x and b
    gets 3 - x, with x = 3 - x - 1.5 t, so x = 1.5 - 0.75 t, down to zero at 2 h. Until then, both hold
    4 + 1.5 t - 0.375 t^2, so 5.5 L at 2 h. Then a stays there, and b gets all: 5.5 + 3 u - 1.5 (2 u + u^2 / 2)
    with u = t - 2, so 5.5 - 0.75 u^2: 4.75 L at 3 h."""
    text = tanks({'a': 4, 'b': 4}).replace(
        'plant:\n', 'plant:\n    flow leak: b.s -> SINK\n        request = formula(t * (1.5 L/h) / (1 h))\n'
    )
    assert levels(text, 'ab', [1.0, 2.0, 3.0]) == [near([5.125, 5.5, 5.5]), near([5.125, 5.5, 4.75])]


@pytest.mark.parametrize('asks', [{}, {'a': 1, 'b': 3}])
def test_fullest_first_from_a_tie(asks):
    """Both tanks hold 4 L, fullest first. Equal keys are one class, which shares in proportion to the requests.
    With equal requests, the levels stay equal: 19 L each. With requests of 1 and 3 L/h, b is ahead at once
    and gets 3 L/h."""
    text = tanks({'a': 4, 'b': 4}, asks, order='Tank.instances.by(back).fill').replace(
        '    ask: L/h', '    back: formula(L) = formula(-this.s)\n    ask: L/h'
    )
    ends = [near([19]), near([19])] if not asks else [near([4]), near([34])]
    assert levels(text, 'ab', [10.0]) == ends
