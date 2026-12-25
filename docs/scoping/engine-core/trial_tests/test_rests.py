"""The rests of the trial core (`trial/rests.py`, `trial/orders.py`): each answer is a closed form, worked by hand
from the shares that keep a surface at its place (docs/design/decisions.md, changes 38 and 52)."""

from __future__ import annotations

import itertools
import math

import pytest
from scipy.optimize import brentq, fsolve

from napkin.model.compile import compile_text
from napkin.program.canonical import value_bytes
from napkin.program.checkpoint import Breakpoint, Checkpoint
from tests.engine.random_programs import UNITS
from tests.engine.relations.running import stages
from trial import NotCovered, door


def readings(text, paths, times, failure=None):
    """The values of some paths of the model `text` at some times."""
    model = compile_text(text, UNITS)
    record = door.run(model.program, model.configuration)
    if failure is None:
        assert record.failure is None, record.failure
    else:
        assert record.failure is not None
        assert record.failure.detail('kind') == failure
        return record.failure
    return [list(found.values) for found in door.read(record, model.program, paths, times)]


def near(values, size=1e-8):
    return pytest.approx(values, abs=size)


HEAD = 'scenario "x"\n    horizon {hours} h\nplant:\n'


def plant(body, hours=10):
    return HEAD.format(hours=hours) + ''.join(f'    {line}\n' for line in body.strip('\n').split('\n'))


# ---- switches

RELAY = """
a: L = 20 L
flow make: SOURCE -> this.a
    request = formula(3 L/h if this.a <= 10 L else 0 L/h)
flow sell: this.a -> SINK
    request = 2 L/h
"""


def test_a_relay_rests_on_its_switch():
    """a falls at 2 L/h to 10 L at 5 h. There make gives the 2 L/h that sell takes."""
    a, make = readings(plant(RELAY), ['plant.a', 'plant.make.actual_rate'], [2, 6, 10])
    assert a == near([16, 10, 10])
    assert make == near([0, 2, 2])


def test_another_switch_of_the_same_level_does_not_rest():
    """The feed stops above 30 L, far from the 10 L where the drain opens: it keeps its 1 L/h."""
    text = plant(
        """
a: L = 9 L
flow feed: SOURCE -> this.a
    request = formula(1 L/h if this.a <= 30 L else 0 L/h)
flow drain: this.a -> SINK
    request = formula(4 L/h if this.a > 10 L else 0 L/h)
"""
    )
    paths = ['plant.a', 'plant.feed.actual_rate', 'plant.drain.actual_rate']
    assert readings(text, paths, [2, 9]) == [near([10, 10]), near([1, 1]), near([1, 1])]


def test_the_trace_names_a_rest_and_its_share():
    model = compile_text(plant(RELAY), UNITS)
    record = door.run(model.program, model.configuration)
    (rest,) = [entry for entry in record.trace if entry.kind == 'rest']
    assert float(rest.t) == near(5)
    assert dict(rest.details)['alpha'] == near(2 / 3)


@pytest.mark.parametrize(
    ('low', 'high'),
    [
        ('sqrt((this.a - 10 L) / (1 L))', '0'),
        ('ln((this.a - 9 L) / (1 L))', '0'),
        ('((this.a - 10 L) / (1 L)) ** 1.5', '0'),
    ],
)
def test_a_side_without_a_value_past_its_switch(low, high):
    """The outflow above 10 L has no value below 10 L (or its value ends near there). The level falls to 10 L and
    stays there: the inflow of 1 L/h leaves in proportion of the sides."""
    text = plant(
        f"""
a: L = 11 L
flow feed: SOURCE -> this.a
    request = 1 L/h
flow drain: this.a -> SINK
    request = formula(3 L/h + (1 L/h) * {low} if this.a >= 10 L else {high} * (1 L/h))
"""
    )
    a, drain = readings(text, ['plant.a', 'plant.drain.actual_rate'], [5, 10])
    assert a == near([10, 10])
    assert drain == near([1, 1])


def test_two_switches_of_one_level_rest_as_one():
    """Two flows turn at one level, 10 L: below, both feed (2 and 4 L/h); above, none does. The sale of 3 L/h needs
    one half of the 6 L/h, and there is one share for the one surface: 1 and 2 L/h."""
    text = plant(
        """
a: L = 13 L
flow one: SOURCE -> this.a
    request = formula(2 L/h if this.a <= 10 L else 0 L/h)
flow two: SOURCE -> this.a
    request = formula(0 L/h if this.a > 10 L else 4 L/h)
flow sell: this.a -> SINK
    request = 3 L/h
"""
    )
    a, one, two = readings(text, ['plant.a', 'plant.one.actual_rate', 'plant.two.actual_rate'], [5, 10])
    assert a == near([10, 10])
    assert one == near([1, 1])
    assert two == near([2, 2])


def test_two_comparisons_of_one_surface_have_no_average():
    """b holds at 5 L, so a <= 10 L and a + b <= 15 L are one surface, and any average with 3 L/h in all holds the level
    there. The run stops by name at 2/3 h, and chooses none."""
    text = plant(
        """
a: L = 12 L
b: L = 5 L
flow one: SOURCE -> this.a
    request = formula(2 L/h if this.a <= 10 L else 0 L/h)
flow two: SOURCE -> this.a
    request = formula(4 L/h if this.a + this.b <= 15 L else 0 L/h)
flow sell: this.a -> SINK
    request = 3 L/h
flow still: this.b -> SINK
    request = formula(0 L/h * this.a / (1 L))
"""
    )
    failure = readings(text, [], [], failure='sliding_undetermined')
    assert float(failure.t) == near(2 / 3)


def test_two_switches_where_one_pair_of_sides_holds_take_it():
    """Each tank fills while the other is at or below its mark, and both reach the marks at 1 h. There "a rises and b
    falls" holds, and so does the other way round: the run goes on with one of them, and does not rest."""
    text = plant(
        """
a: L = 6 L
b: L = 6 L
flow one: SOURCE -> this.a
    request = formula(3 L/h if this.b <= 5 L else 0 L/h)
flow two: SOURCE -> this.b
    request = formula(3 L/h if this.a <= 5 L else 0 L/h)
flow sell_a: this.a -> SINK
    request = 1 L/h
flow sell_b: this.b -> SINK
    request = 1 L/h
"""
    )
    a, b = readings(text, ['plant.a', 'plant.b'], [1, 3])
    assert sorted([a, b]) == [near([5, 3]), near([5, 9])]


def test_a_rest_through_a_reduction():
    """The tank gets 1 L/h, and drains 2 L/h for each tank at or above 3 L: it rests at 3 L from 2 h."""
    text = """scenario "x"
    horizon 4 h
Tank:
    level: L = 1 L in [0 L,]
    high = formula(1 if this.level >= 3 L else 0)
    flow fill: SOURCE -> this.level
        request = 1 L/h
    flow drain: this.level -> SINK
        request = formula(2 L/h * sum(Tank.instances.high))
one: Tank
"""
    level, drain = readings(text, ['one.level', 'one.drain.actual_rate'], [1, 3, 4])
    assert level == near([2, 3, 3])
    assert drain == near([0, 1, 1])


def test_a_chain_of_rests():
    """b sells 1 L/h and rests at 5 L with 1 L/h from a; a rests at 10 L with 1 L/h from outside. The rate between the
    two is the average of 4 and 0 L/h."""
    text = plant(
        """
a: L = 10 L in [0 L,]
b: L = 5 L in [0 L,]
flow one: SOURCE -> this.a
    request = formula(3 L/h if this.a <= 10 L else 0 L/h)
flow two: this.a -> this.b
    request = formula(4 L/h if this.b <= 5 L else 0 L/h)
flow sell: this.b -> SINK
    request = 1 L/h
"""
    )
    paths = ['plant.a', 'plant.b', 'plant.one.actual_rate', 'plant.two.actual_rate']
    assert readings(text, paths, [2, 10]) == [near([10, 10]), near([5, 5]), near([1, 1]), near([1, 1])]


def test_a_rest_ends_where_its_share_leaves_its_range():
    """The sale is t L/h. From 10 L at 0 h, the relay gives what the sale takes up to 3 L/h at 3 h; then the level
    is 10 - (t - 3)^2 / 2."""
    text = plant(
        """
a: L = 10 L
flow make: SOURCE -> this.a
    request = formula(3 L/h if this.a <= 10 L else 0 L/h)
flow sell: this.a -> SINK
    request = formula(t * (1 L/h) / (1 h))
""",
        hours=6,
    )
    a, make = readings(text, ['plant.a', 'plant.make.actual_rate'], [1, 2, 4, 6])
    assert a == near([10, 10, 9.5, 5.5])
    assert make == near([1, 2, 3, 3])


def test_a_rest_on_a_switch_that_moves():
    """The switch is at 10 L - t (1 L/h): the level goes with it, so make gives 2 - 1 = 1 L/h."""
    text = plant(
        RELAY.replace('this.a <= 10 L', 'this.a <= 10 L - t * (1 L/h)').replace('20 L', '15 L'), hours=9
    )
    a, make = readings(text, ['plant.a', 'plant.make.actual_rate'], [4, 6, 9])
    assert a == near([7, 4, 1])
    assert make == near([0, 1, 1])


def test_a_rest_on_a_curved_switch():
    """The switch is where a * b is 100 L ** 2. b falls by 1 L/h from 20 L, so a = 100 / b rises: make gives 2 L/h more
    than da/dt = 100 / b^2."""
    text = plant(
        """
a: L = 9 L
b: L = 20 L
flow wane: this.b -> SINK
    request = 1 L/h
flow make: SOURCE -> this.a
    request = formula(9 L/h if this.a * this.b / (1 L) <= 100 L else 0 L/h)
flow sell: this.a -> SINK
    request = 2 L/h
"""
    )
    a, make = readings(text, ['plant.a', 'plant.make.actual_rate'], [5, 10])
    assert a == near([100 / 15, 10])
    assert make == near([2 + 100 / 225, 3], 1e-6)


def test_a_rest_whose_rate_another_rest_reads():
    """a rests at 10 L, so make gives the 2 L/h of its sale. b gets two times the rate of make while it is below 5 L,
    4 L/h, and sells 1 L/h: it rests at 5 L with the share 1/4."""
    text = plant(
        """
a: L = 10 L
b: L = 5 L
flow make: SOURCE -> this.a
    request = formula(3 L/h if this.a <= 10 L else 0 L/h)
flow sell: this.a -> SINK
    request = 2 L/h
flow more: SOURCE -> this.b
    request = formula(2 * this.make.actual_rate if this.b <= 5 L else 0 L/h)
flow drop: this.b -> SINK
    request = formula(t * (1 L/h) / (1 h))
"""
    )
    b, more = readings(text, ['plant.b', 'plant.more.actual_rate'], [1, 3, 4, 6])
    assert b == near([5, 5, 5, 3])
    assert more == near([1, 3, 4, 4])


def test_rests_that_share_one_supply():
    """Two relays draw from one stock that gives 3 L/h, first the one and then the other. Each sells 1 L/h, and
    asks for 4 L/h below its switch. The first gets 3 L/h or none, so its share is 1/3. The second gets none while
    the first draws and 3 L/h else: 3 (1 - 1/3) = 2 L/h, so its own share is 1/2."""
    text = plant(
        """
w: L = 100 L in [0 L,]
    outflow.capacity = 3 L/h
    outflow.allocation = priority(this.one, this.two)
a: L = 10 L
b: L = 10 L
flow one: this.w -> this.a
    request = formula(4 L/h if this.a <= 10 L else 0 L/h)
flow two: this.w -> this.b
    request = formula(4 L/h if this.b <= 10 L else 0 L/h)
flow sell_a: this.a -> SINK
    request = 1 L/h
flow sell_b: this.b -> SINK
    request = 1 L/h
"""
    )
    w, a, b = readings(text, ['plant.w', 'plant.a', 'plant.b'], [5, 10])
    assert w == near([90, 80])
    assert a == near([10, 10])
    assert b == near([10, 10])


def test_two_rests_in_one_sharing_meet_each_side_of_the_other():
    """Three flows ask for 4 L/h of 6 L/h, two of them only below the mark of their tank, where each tank sells 1 L/h. A
    relay that draws gets 2 L/h while the other draws too, and else 3 L/h. So with one share s for each,
    s (2 s + 3 (1 - s)) = 1, and the third flow gets the average of 2, 3, 3 and 4 L/h."""
    text = plant(
        """
w: L = 1000 L in [0 L,]
    outflow.capacity = 6 L/h
a: L = 10 L
b: L = 10 L
c: L = 0 L
flow one: this.w -> this.a
    request = formula(4 L/h if this.a <= 10 L else 0 L/h)
flow two: this.w -> this.b
    request = formula(4 L/h if this.b <= 10 L else 0 L/h)
flow three: this.w -> this.c
    request = 4 L/h
flow sell_a: this.a -> SINK
    request = 1 L/h
flow sell_b: this.b -> SINK
    request = 1 L/h
"""
    )
    s = (3 - math.sqrt(5)) / 2
    want = 2 * s * s + 6 * s * (1 - s) + 4 * (1 - s) ** 2
    a, b, c = readings(text, ['plant.a', 'plant.b', 'plant.c'], [1, 10])
    assert a == b == near([10, 10])
    assert c == near([want, 10 * want])


def pumps(asks, losses, most):
    """Tanks that each pump fills below 10 L from one pipe that carries `most` L/h, with another user of 4 L/h."""
    lines = ['w: L = 100000 L in [0 L,]', f'    outflow.capacity = {most} L/h', 'c: L = 0 L']
    lines += ['flow other: this.w -> this.c', '    request = 4 L/h']
    for k, (ask, loss) in enumerate(zip(asks, losses)):
        lines += [f'a{k}: L = 10 L', f'flow p{k}: this.w -> this.a{k}']
        lines += [f'    request = formula({ask} if this.a{k} <= 10 L else 0 L/h)']
        lines += [f'flow sell{k}: this.a{k} -> SINK', f'    request = {loss} L/h']
    return plant('\n'.join(lines))


def averages(asks, chances, most):
    """The average of the rate of each pump, and of the other user, over all sides of the pumps, for the chance that
    each is on. The pipe serves all in proportion to what they ask."""
    found = [0.0] * (len(asks) + 1)
    for sides in itertools.product((0, 1), repeat=len(asks)):
        weight = math.prod(p if on else 1 - p for p, on in zip(chances, sides))
        there = [*(ask * on for ask, on in zip(asks, sides)), 4.0]
        part = min(1.0, most / sum(there))
        found = [v + weight * part * ask for v, ask in zip(found, there)]
    return found


@pytest.mark.parametrize(
    ('asks', 'most'),
    [((4, 4, 4, 4, 4), 8), ((4, 3, 4, 3, 4, 3), 9), ((5, 4, 3, 2), 6)],
    ids=['alike', 'two kinds', 'all different'],
)
def test_the_average_over_the_sides_of_many_rests(asks, most):
    """Each pump is on for the part of the time that gives its tank what it loses: the sides of all pumps are
    independent (change 53). The other user gets the average over all of them, which are counted one by one here."""
    losses = [0.4 + 0.1 * k for k in range(len(asks))]
    chances = fsolve(
        lambda p: [a - b for a, b in zip(averages(asks, p, most), losses)], [0.3] * len(asks), xtol=1e-14
    )
    want = averages(asks, chances, most)[-1]
    ((c,), *levels) = readings(
        pumps([f'{ask} L/h' for ask in asks], losses, most),
        ['plant.c', *(f'plant.a{k}' for k in range(len(asks)))],
        [10],
    )
    assert c == pytest.approx(10 * want, abs=1e-8)
    assert levels == [near([10])] * len(asks)


def test_thirty_rests_that_are_alike_in_one_sharing():
    """The number of pumps that are on has a binomial distribution, and only this number matters for the rates."""
    n, most = 30, 40
    chances = [math.comb(n - 1, k) for k in range(n)]

    def got(p):
        return sum(
            c * p ** (k + 1) * (1 - p) ** (n - 1 - k) * min(4.0, 4 * most / (4 * (k + 2)))
            for k, c in enumerate(chances)
        )

    p = brentq(lambda p: got(p) - 1, 0, 1, xtol=1e-15)
    want = sum(
        math.comb(n, k) * p**k * (1 - p) ** (n - k) * min(4.0, 4 * most / (4 * (k + 1))) for k in range(n + 1)
    )
    ((c,),) = readings(pumps(['4 L/h'] * n, [1] * n, most), ['plant.c'], [10])
    assert c == near(10 * want)


def test_rests_that_stop_being_alike():
    """Two pumps ask for the same until 5 h, when the one starts to ask for less and less."""
    asks = ['4 L/h', '4 L/h - max(0 h, t - 5 h) * (0.2 L/h/h)']
    text = pumps(asks, [1, 1], 6)
    ((early, late),) = readings(text, ['plant.other.actual_rate'], [4, 10])

    def want(second):
        p = fsolve(lambda p: [v - 1 for v in averages((4, second), p, 6)[:2]], [0.4, 0.4], xtol=1e-14)
        return averages((4, second), p, 6)[-1]

    assert early == near(want(4))
    assert late == near(want(3))


def test_more_sides_than_the_core_counts():
    """Nine pumps that all ask for another rate have 512 corners, and no way is known that needs fewer."""
    asks = [f'{4 + k / 10} L/h' for k in range(9)]
    model = compile_text(pumps(asks, [1] * 9, 20), UNITS)
    with pytest.raises(NotCovered, match='corners'):
        door.run(model.program, model.configuration)


def test_a_bound_and_a_switch_hold_at_once():
    """An empty buffer gets 1 L/h, and gives up to 3 L/h to a tank that asks below 10 L and sells 1 L/h. The tank
    would rest at 10 L with a third of 3 L/h; the buffer gives what it gets, so it stays empty: 1 L/h, and the tank
    stays at its level."""
    text = plant(
        """
buffer: L = 0 L in [0 L,]
a: L = 10 L
flow feed: SOURCE -> this.buffer
    request = 1 L/h
flow make: this.buffer -> this.a
    request = formula(3 L/h if this.a <= 10 L else 0 L/h)
flow sell: this.a -> SINK
    request = 0.5 L/h
"""
    )
    buffer, a, make = readings(text, ['plant.buffer', 'plant.a', 'plant.make.actual_rate'], [4, 10])
    assert a == near([10, 10])
    assert make == near([0.5, 0.5])
    assert buffer == near([2, 5])


@pytest.mark.parametrize('count', [1, 3, 9])
def test_rests_in_a_stiff_set(count):
    """Each relay feeds a level that a fast exchange (1e5 per hour) follows. The relay rests at 10 L, and gives what
    the sale takes."""
    body = ''
    for n in range(count):
        body += f"""
a{n}: L = {10 + n} L
b{n}: L = {10 + n} L
flow make{n}: SOURCE -> this.a{n}
    request = formula(9 L/h if this.a{n} <= 10 L else 0 L/h)
flow over{n}: this.a{n} <-> this.b{n}
    request = formula((this.a{n} - this.b{n}) / (0.00001 h))
flow sell{n}: this.b{n} -> SINK
    request = 4 L/h
"""
    paths = [f'plant.make{n}.actual_rate' for n in range(count)]
    for found in readings(plant(body.replace('\n\n', '\n')), paths, [9]):
        assert found == near([4], 1e-6)


def test_a_rest_that_a_moment_ends_and_starts_again():
    """The switch of a relay goes from 10 to 8 L at 6 h: the level falls by 2 L/h to 8 L at 7 h, and rests there."""
    text = plant(
        """
a: L = 20 L
mark: L = 10 L
flow make: SOURCE -> this.a
    request = formula(3 L/h if this.a <= this.mark else 0 L/h)
flow sell: this.a -> SINK
    request = 2 L/h
lower = event():
    after 6 h:
        this.mark -= 2 L
"""
    )
    a, make = readings(
        text + 'plant.lower.start()\n', ['plant.a', 'plant.make.actual_rate'], [5.5, 6.5, 8, 10]
    )
    assert a == near([10, 9, 8, 8])
    assert make == near([2, 0, 2, 2])


def test_a_keyed_read_rests_between_two_members():
    """The flow into the second tank reads the fuller tank: 2 L/h while that is the first, and none while it is the second.
    The first gets 1 L/h, so the two levels stay equal with 1 L/h for the second. Where both pass 12 L, a read at 12 L
    finds no tank: the run stops there."""
    text = """scenario "x"
    horizon 5 h
Tank:
    input way = 1
    level: L = 10 L in [0 L,]
first: Tank
second: Tank
    way = -1
yard:
    flow one: SOURCE -> first.level
        request = 1 L/h
    flow two: SOURCE -> second.level
        request = formula(1 L/h * (1 + Tank.instances.by(level).at({at} L).way))
"""
    paths = ['first.level', 'second.level']
    assert readings(text.format(at=100), paths, [1, 5]) == [near([11, 15])] * 2
    assert float(readings(text.format(at=12), [], [], failure='integration_failed').t) == near(2)


# ---- equal keys

SUPPLY = """plant:
    w: L = 1000 L in [0 L,]
        outflow.capacity = 3 L/h
        outflow.allocation = priority({order})
"""


def tanks(levels, requests=None, capacities=None, order='Tank.instances.by(s).fill', more='', hours=10):
    """A program with a tank for each level, which asks for 100 L/h (or its request) from one source."""
    requests, capacities = requests or {}, capacities or {}
    text = f'scenario "x"\n    horizon {hours} h\n'
    text += f"""Tank:
    s: L = 0 L in [0 L,]
{more}    ask: L/h = 100 L/h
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
    return readings(text, [f'{name}.s' for name in names], times)


@pytest.mark.parametrize(
    ('start', 'more', 'times', 'want'),
    [
        # a meets b at 4 L after 1 h; then each gets 1.5 L/h
        ({'a': 1, 'b': 4}, {}, [0.5, 1, 2, 10], [[2.5, 4, 5.5, 17.5], [4, 4, 5.5, 17.5]]),
        # a and b meet c at 7 L at 3 h; then each gets 1 L/h
        ({'a': 1, 'b': 4, 'c': 7}, {}, [1, 3, 10], [[4, 7, 14], [4, 7, 14], [7, 7, 14]]),
        (dict.fromkeys('abcd', 4), {}, [4], [[7]] * 4),
        # with a first, a gets 2 L/h and b 1; with b first, b gets all: shares of 1.5 L/h are between them
        ({'a': 4, 'b': 4}, {'requests': {'a': 2, 'b': 6}}, [2, 10], [[7, 19]] * 2),
        (dict.fromkeys('abc', 4), {'requests': {'a': 2, 'b': 6}}, [10], [[14]] * 3),
        # b asks for less than its share, so it falls behind, is first, and gets its 1 L/h
        ({'a': 1, 'b': 4}, {'requests': {'b': 1}}, [1, 10], [[4, 22], [4, 13]]),
        (dict.fromkeys('abc', 4), {'capacities': {'a': 0.5}}, [2, 10], [[5, 9], [6.5, 16.5], [6.5, 16.5]]),
        # each request has its rate, and the levels cross at 1.5 h
        (
            {'a': 4, 'b': 1},
            {'requests': {'a': 0.5, 'b': 2.5}},
            [1, 1.5, 10],
            [[4.5, 4.75, 9], [3.5, 4.75, 26]],
        ),
    ],
)
def test_the_emptiest_first(start, more, times, want):
    assert levels(tanks(start, **more), start, times) == [near(row) for row in want]


BACK = '    back: formula(L) = formula(-this.s)\n'


@pytest.mark.parametrize(
    ('start', 'requests', 'want'),
    [
        ({'a': 1, 'b': 4}, {}, [1, 34]),
        # equal keys share in proportion: equal requests stay equal, and else the larger is ahead at once
        ({'a': 4, 'b': 4}, {}, [19, 19]),
        ({'a': 4, 'b': 4}, {'a': 1, 'b': 3}, [4, 34]),
    ],
)
def test_the_fullest_first(start, requests, want):
    text = tanks(start, requests, order='Tank.instances.by(back).fill', more=BACK)
    assert levels(text, 'ab', [10]) == [near([v]) for v in want]


def test_keys_that_move_at_different_rates_for_one_share():
    """The key is the level over the size, 1 and 2 L: b needs two times the rate of a, so 1 and 2 L/h."""
    more = '    size: L = 1 L\n    part = formula(this.s / this.size)\n'
    text = tanks({'a': 0, 'b': 0}, order='Tank.instances.by(part).fill', more=more)
    assert levels(text.replace('b: Tank\n', 'b: Tank\n    size = 2 L\n'), 'ab', [10]) == [
        near([10]),
        near([20]),
    ]


def test_a_key_of_the_time():
    """The rank of a is t, that of b 3 h: a gets all until 3 h, and b all from then on."""
    more = '    late: h = 0 h\n    pace = 0\n    rank: formula(h) = formula(this.late + this.pace * t)\n'
    text = tanks({'a': 0, 'b': 0}, order='Tank.instances.by(rank).fill', more=more)
    text = text.replace('a: Tank\n', 'a: Tank\n    pace = 1\n').replace(
        'b: Tank\n', 'b: Tank\n    late = 3 h\n'
    )
    assert levels(text, 'ab', [3, 10]) == [near([9, 9]), near([0, 21])]


def test_a_drain_makes_equal_keys_impossible():
    """b loses 1.5 t L/h: a gets 1.5 - 0.75 t, which ends at 2 h with 5.5 L in both. Then b gets all."""
    text = tanks({'a': 4, 'b': 4}).replace(
        'plant:\n', 'plant:\n    flow leak: b.s -> SINK\n        request = formula(t * (1.5 L/h) / (1 h))\n'
    )
    assert levels(text, 'ab', [1, 2, 3]) == [near([5.125, 5.5, 5.5]), near([5.125, 5.5, 4.75])]


def test_a_key_that_reads_the_rate_that_it_ranks():
    """The rank is the rate over 1 and over 2 L/h: equal ranks give 1 and 2 L/h of the 3 L/h."""
    more = '    use: L/h = 1 L/h\n    rank = formula(this.fill.actual_rate / this.use)\n'
    text = tanks({'a': 0, 'b': 0}, order='Tank.instances.by(rank).fill', more=more)
    text = text.replace('b: Tank\n', 'b: Tank\n    use = 2 L/h\n')
    assert levels(text, 'ab', [5, 10]) == [near([5, 10]), near([10, 20])]


@pytest.mark.parametrize('count', [5, 20])
def test_many_equal_keys(count):
    """The levels 0, 1, 2, ... fill to one level from the lowest: after n (n - 1) / 2 L, all have n - 1 L."""
    names = [f'k{n}' for n in range(count)]
    text = tanks({name: n for n, name in enumerate(names)}, hours=100)
    full = count * (count - 1) / 2
    want = count - 1 + (300 - full) / count
    assert levels(text, names, [100]) == [near([want])] * count


def test_equal_keys_part_when_one_member_asks_nothing_more():
    """a and b meet at 1.75 L at 0.25 h and rise at 1 L/h. From 2 h on a asks nothing: it falls at 1 L/h, b rises at 3."""
    text = """scenario "x"
    horizon 4 h
Tank:
    level: L = 0 L in [0 L,]
    last = 9 h
    flow fill: plant.s -> this.level
        request = formula(20 L/h if t < this.last else 0 L/h)
    flow use: this.level -> SINK
        request = 1 L/h
plant:
    s: L = 100 L in [0 L,]
        outflow.allocation = priority(Tank.instances.by(level).fill)
        outflow.capacity = 4 L/h
a: Tank
    level = 1 L
    last = 2 h
b: Tank
    level = 2 L
"""
    a, b = readings(text, ['a.level', 'b.level'], [0.25, 2, 3, 4])
    assert a == near([1.75, 3.5, 2.5, 1.5])
    assert b == near([1.75, 3.5, 6.5, 9.5])


# ---- keyed reads

TABLE = """scenario "x"
    horizon 2 h
Entry:
    key = 0 in [0,]
    v = 1
low: Entry
high: Entry
    key = {key}
    v = 2
"""


@pytest.mark.parametrize('hidden', [False, True])
def test_a_key_with_a_switch(hidden):
    """w falls at 2 L/h to the key 0.3 at 0.35 h, then at 1 L/h also below zero, where the key stays zero."""
    key = 'max(0, this.w / (1 L))'
    if hidden:
        key = 'this.w / (1 L) if this.w > 0 L else 0'
    body = f"""
w: L = 1 L in [, 5 L]
flow live: plant.w -> SINK
    request = formula(Entry.instances.by(key).at({key}).v * (1 L/h))
"""
    text = TABLE.format(key=0.3) + plant(body).split('h\n', 1)[1]
    assert readings(text, ['plant.w'], [0.2, 0.35, 0.5, 1, 1.5]) == [near([0.6, 0.3, 0.15, -0.35, -0.85])]


def test_a_rest_on_the_last_key_that_a_choice_reads():
    """x starts on the last key. Above it the drain asks 3 L/h, below it nothing, so it carries the 0.6 L/h that come
    in. The sides of `max` differ from corner to corner."""
    body = """
x: L = 4 L in [0 L,]
flow come: SOURCE -> this.x
    request = 0.6 L/h
flow drain: this.x -> SINK
    request = formula(max(0, Entry.instances.by(key).at(this.x / (1 L)).v - 1.4) * (5 L/h))
"""
    text = TABLE.format(key=4) + plant(body).split('h\n', 1)[1]
    x, drain = readings(text, ['plant.x', 'plant.drain.actual_rate'], [0.5, 1, 2])
    assert x == near([4, 4, 4])
    assert drain == near([0.6, 0.6, 0.6])


FULL = """
w: L = 190 L in [0 L, 200 L]
flow feed: SOURCE -> this.w
    request = 16 L/h
a: L = 5 L in [0 L,]
b: L = 5 L in [0 L,]
flow one: plant.w -> plant.a
    request = formula(6 L/h if this.a < 8 L else 0 L/h)
flow two: plant.w -> plant.b
    request = formula(6 L/h if this.b < 8 L else 0 L/h)
flow leak_a: this.a -> SINK
    request = 2 L/h
flow leak_b: this.b -> SINK
    request = 2 L/h
"""


def test_rests_that_a_full_stock_pushes_off_their_switches():
    """a and b rise at 4 L/h to 8 L at 0.75 h and rest there, while w fills at 12 L/h from 193 L to 200 L at 4/3 h. From
    then on the push gives each 8 L/h whatever its switch says: no shares hold them, and both leave together."""
    w, a, b = readings(plant(FULL), ['plant.w', 'plant.a', 'plant.b'], [0.75, 1, 4 / 3, 2, 10])
    assert w == near([193, 196, 200, 200, 200])
    assert a == b == near([8, 8, 8, 12, 60])


# ---- a rest and a stop

IDLE = '        after 3.5 h:\n            this.seen += 1\n'


def resumed(text):
    """Stop the model at two stages, go on, and compare the bytes with those of the whole run."""
    text += 'plant.idle.start()\n'
    text = text.replace('plant:\n', 'plant:\n    seen = 0\n    idle = event():\n' + 2 * IDLE)
    model = compile_text(text, UNITS)
    whole = value_bytes(door.run(model.program, model.configuration))
    found = door.run(
        model.program, model.configuration, [Breakpoint(origin) for origin in stages(model.program)]
    )
    count = 0
    while isinstance(found, Checkpoint):
        assert value_bytes(door.run(model.program, model.configuration)) == whole
        found, count = door.resume(model.program, found), count + 1
    assert count
    assert value_bytes(found) == whole


@pytest.mark.parametrize(
    'text',
    [
        plant(RELAY),
        tanks({'a': 1, 'b': 4, 'c': 7}),
        plant(RELAY.replace('10 L else', '10 L - t * (1 L/h) else')),
        pumps(['4 L/h', '3 L/h', '4 L/h', '4 L/h - t * (0.1 L/h/h)'], [1, 0.9, 0.8, 0.7], 6),
    ],
    ids=['a switch', 'equal keys', 'a switch that moves', 'many in one sharing'],
)
def test_a_run_that_stops_in_a_rest_goes_on_with_the_same_bytes(text):
    resumed(text)
