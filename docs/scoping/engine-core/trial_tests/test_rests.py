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


def pool(capacity, members, key='s', hours=9):
    """Tanks {name: (start, what it asks, what it loses, its size)} at one supply, those with the lowest key first."""
    text = f"""scenario "x"
    horizon {hours} h
big:
    s: L = 100000 L in [0,]
        outflow.capacity = formula({capacity})
        outflow.allocation = priority(Tank.instances.by({key}).fill)
Tank:
    input start: L = 0 L
    input size: 1 = 1
    ask = formula(1 L/h)
    out = formula(1 L/h)
    s: L = this.start in [0 L,]
    rel = formula(this.s / this.size)
    flow fill: big.s -> this.s
        request = formula(this.ask)
    flow loss: this.s -> SINK
        request = formula(this.out)
"""
    for name, (start, ask, out, *size) in members.items():
        text += f'{name}: Tank\n    start = {start} L\n    ask = formula({ask})\n    out = formula({out})\n'
        text += f'    size = {size[0]}\n' if size else ''
    return text


def test_a_rest_whose_inflow_ends():
    """The tank rests at 5 L while 3 L/h come. From 1 h on nothing comes, and it falls at the 0.5 L/h of the lower side.
    With the shares of the end every rate that is left is zero on one side."""
    text = plant(
        """
a: L = 5 L
flow feed: SOURCE -> this.a
    request = formula(3 L/h if t < 1 h else 0 L/h)
flow drain: this.a -> SINK
    request = formula(4 L/h if this.a >= 5 L else 0.5 L/h)
"""
    )
    assert readings(text, ['plant.a'], [0.5, 1.5, 3]) == [near([5, 4.75, 4])]


def test_equal_keys_that_read_one_switch():
    """a and b are equal and come to 5 L, where both ask 0.8 and no longer 6 L/h. They lose 1 and 1.5 L/h. Below, they
    get the 4.5 L/h of the supply; above, 1.6 L/h, and c the 2.9 L/h that are left. So 0.9 / 2.9 of the time they are
    below, and c gets 2 L/h."""
    ask = '6 L/h if a.s <= 5 L else 0.8 L/h'
    text = pool('4.5 L/h', {'a': (4, ask, '1 L/h'), 'b': (4, ask, '1.5 L/h'), 'c': (8, '10 L/h', '0 L/h')})
    assert levels(text, 'abc', [2, 3]) == [near([5, 5]), near([5, 5]), near([10, 12])]


@pytest.mark.parametrize('ask', [1.51, 1.6, 1.9, 2.1])
def test_an_equal_key_that_a_request_limits_on_one_side(ask):
    """a rests at 1 L on one half of its 2 L/h, so b and c get 2 or 4 L/h: 1.5 L/h each on the average. On the side of
    4 L/h c can get only what it asks."""
    members = {
        'a': (1, '2 L/h if a.s <= 1 L else 0 L/h', '1 L/h'),
        'b': (3, '10 L/h', '0 L/h'),
        'c': (3, f'{ask} L/h', '0 L/h'),
    }
    assert levels(pool('4 L/h', members), 'abc', [1, 3.5]) == [
        near([1, 1]),
        near([4.5, 8.25]),
        near([4.5, 8.25]),
    ]


def test_an_equal_key_that_stands_at_its_switch_without_a_flow():
    """Three tanks rise together at 1 L/h. c stops at its switch, 1 L, where it needs nothing: a and b get 1.5 L/h."""
    members = dict.fromkeys('ab', (0, '10 L/h', '0 L/h')) | {
        'c': (0, '10 L/h if c.s <= 1 L else 0 L/h', '0 L/h')
    }
    assert levels(pool('3 L/h', members), 'abc', [2, 3]) == [near([2.5, 4]), near([2.5, 4]), near([1, 1])]


def test_equal_keys_that_cross_a_switch_of_their_sum():
    """a, b and c share 6.85 L/h, and b loses 1 L/h: each rises at 1.95 L/h. At 1 h a + b comes to 3.9 L, and c asks for
    no more. Then a and b rise at 5.85 / 2 L/h, so the sum goes on and does not rest."""
    members = {
        'a': (0, '6 L/h', '0 L/h'),
        'b': (0, '4 L/h', '1 L/h'),
        'c': (0, '4 L/h if a.s + b.s <= 3.9 L else 0 L/h', '0 L/h'),
    }
    assert levels(pool('6.85 L/h', members), 'ab', [1, 2]) == [near([1.95, 4.875])] * 2


def test_a_rest_that_meets_equal_keys():
    """a follows b at 1 L below it. At 0.5 h they hold 1 and 2 L, and their keys, the levels by the sizes 1 and 2, are
    equal. From there the 6 L/h keep the keys equal: 2 L/h to a and 4 to b."""
    members = {'a': (0, '10 L/h if a.s <= b.s - 1 L else 0 L/h', '0 L/h', 1), 'b': (0, '10 L/h', '0 L/h', 2)}
    assert levels(pool('6 L/h', members, 'rel', 6), 'ab', [0.5, 1, 2]) == [near([1, 2, 4]), near([2, 4, 8])]


def test_a_switch_on_the_surface_of_equal_keys_takes_its_equality():
    """b asks while it is not above a, and the keys of a and b are equal. Where both ask, their shares keep them so: the
    3 L/h less the losses are 0.65 L/h for each. That side holds, so the switch does not rest (change 38)."""
    members = {'a': (2, '2.5 L/h', '1 L/h'), 'b': (2, '2.5 L/h if b.s <= a.s else 0 L/h', '0.7 L/h')}
    assert levels(pool('3 L/h', members), 'ab', [1, 4]) == [near([2.65, 4.6])] * 2


def test_equal_keys_that_two_switches_hold_share_in_proportion():
    """At 5 L a rests by the sum of the levels and b by their difference, and they need 1 and 0.7 L/h. The keys are equal
    by these switches, so where both ask, 4 and 1.5 L/h, they share the 3 L/h by that (change 52): 24/11 and 9/11 L/h.
    With the shares p and q of the sides where a and b ask

        p (3 - 9/11 q) = 1    and    q (1.5 - 7.5/11 p) = 0.7

    c gets 1 L/h where a does not ask, and nothing where it does."""
    members = {
        'a': (2, '4 L/h if a.s + b.s <= 10 L else 0 L/h', '1 L/h'),
        'b': (2, '1.5 L/h if b.s <= a.s else 0 L/h', '0.7 L/h'),
        'c': (8, '1 L/h', '0 L/h'),
    }
    p, _ = fsolve(
        lambda x: (x[0] * (3 - 9 / 11 * x[1]) - 1, x[1] * (1.5 - 7.5 / 11 * x[0]) - 0.7),
        (0.5, 0.5),
        xtol=1e-13,
    )
    assert 1 - p == near(0.605484, 1e-6)
    found = readings(pool('3 L/h', members), ['a.s', 'b.s', 'c.fill.actual_rate'], [8, 9])
    assert found == [near([5, 5]), near([5, 5]), near([1 - p, 1 - p])]


def test_three_switches_that_meet_in_one_point():
    """a falls and b and c rise until at 3 h the three switches meet at 7, 6 and 6 L. Each tank then needs its loss,
    one fourth of what it asks, and stands still."""
    text = 'scenario "x"\n    horizon 8 h\n'
    for name, start, low in (
        ('a', 10, 'a.s <= b.s + 1 L'),
        ('b', 4, 'a.s + b.s <= 13 L'),
        ('c', 4, 'c.s <= b.s'),
    ):
        text += f"""{name}:
    s: L = {start} L in [0 L,]
    flow fill: SOURCE -> this.s
        request = formula(4 L/h if {low} else 0 L/h)
    flow loss: this.s -> SINK
        request = 1 L/h
"""
    assert levels(text, 'abc', [4, 8]) == [near([7, 7]), near([6, 6]), near([6, 6])]


def test_a_rest_that_another_key_passes():
    """a rests at 7 L, where its key is 5, on 1 / 2.3 of its request. b rises at 1.3 L/h, and at 3 / 1.3 h its key is 5
    too. From then on a goes first: b gets 1.4 L/h where a asks, and its 2.3 L/h where not."""
    members = {'a': (7, '2.3 L/h if a.s <= 7 L else 0 L/h', '1 L/h', 1.4), 'b': (7, '2.3 L/h', '1 L/h', 2)}
    late = 10 + (1.3 - 0.9 / 2.3) * (4 - 3 / 1.3)
    assert levels(pool('3.7 L/h', members, 'rel', 5), 'ab', [2, 4]) == [near([7, 7]), near([9.6, late])]


def test_a_rest_that_leaves_more_than_its_partner_can_carry():
    """a and b rise together at 2.5 L/h to 5 L at 2 h. There b rests on 2/9 of its 4.5 L/h. a gets 1.5 L/h then, and
    its 4 L/h where b does not ask."""
    members = {'a': (0, '4 L/h', '0 L/h'), 'b': (0, '4.5 L/h if b.s <= 5 L else 0 L/h', '1 L/h')}
    assert levels(pool('6 L/h', members), 'ab', [2, 3]) == [near([5, 9 - 5 / 9]), near([5, 5])]


def test_equal_keys_that_meet_a_member_at_rest():
    """a and b rest at 1 and 5 L on 1 and 0.5 L/h. c and d get 1 L/h each, lose 1.5, and come to the key of b at 6 h.
    Then b, c and d get 2.5 L/h and lose 3.5 L/h: each falls at 1/3 L/h."""
    members = {
        'a': (1, '2 L/h if a.s <= 1 L else 0 L/h', '1 L/h'),
        'b': (5, '2 L/h if b.s <= 5 L else 0 L/h', '0.5 L/h'),
        'c': (8, '7 L/h', '1.5 L/h'),
        'd': (8, '3 L/h', '1.5 L/h'),
    }
    late = near([5.5, 5 - 2 / 3])
    assert levels(pool('3.5 L/h', members), 'abcd', [5, 8]) == [
        near([1, 1]),
        near([5, 5 - 2 / 3]),
        late,
        late,
    ]


def test_equal_keys_of_empty_tanks_with_a_member_that_needs_less():
    """Three empty tanks share 3 L/h and lose 2, 2 and 0.5 L/h. An equal part, 1 L/h, would raise c. So c gets the 0.5
    L/h that keep it empty. a and b stay empty whatever they get, and so share the rest in proportion."""
    members = {'a': (0, '4 L/h', '2 L/h'), 'b': (0, '4 L/h', '2 L/h'), 'c': (0, '4 L/h', '0.5 L/h')}
    paths = [f'{name}.{what}' for what in ('s', 'fill.actual_rate') for name in 'abc']
    found = readings(pool('3 L/h', members), paths, [1, 9])
    assert found == [*[near([0, 0])] * 3, near([1.25, 1.25]), near([1.25, 1.25]), near([0.5, 0.5])]


def test_equal_keys_that_a_switch_holds_and_a_third_that_they_pass():
    """b asks while it is not above c, and so rests on c: their keys are equal by the switch, and they share in
    proportion. They pass a, which rests at 6 L on one half of its 2 L/h and goes first from then on. b and c ask 5 and
    2.5 L/h, get 6 L/h or 4, and lose 1 and 1.5 L/h. With the share q of the side where b asks, b gets 10/3 q on the
    average, and c 5/3 q + 2.5 (1 - q). So 10/3 q - 1 = 1 - 5/6 q."""
    members = {
        'a': (6, '2 L/h if a.s <= 6 L else 0 L/h', '1 L/h'),
        'b': (5, '5 L/h if b.s <= c.s else 0 L/h', '1 L/h'),
        'c': (5, '2.5 L/h', '1.5 L/h'),
    }
    a, b, c = levels(pool('6 L/h', members), 'abc', [5, 9])
    assert a == near([6, 6])
    assert b == near(c)
    assert (b[1] - b[0]) / 4 == near(10 / 3 * 0.48 - 1)


def test_a_keyed_read_that_drains_the_fullest():
    """The pump drains the fuller of two tanks at 2.5 L/h, and each gets 1 L/h. b falls and a rises to 6.2 L at 1.2 h.
    From there the read rests between the two, and both fall at 0.25 L/h."""
    text = """scenario "x"
    horizon 8 h
Tank:
    input start: L = 0 L
    input isa = 0
    input isb = 0
    s: L = this.start in [0 L,]
    flow fill: SOURCE -> this.s
        request = 1 L/h
a: Tank
    start = 5 L
    isa = 1
b: Tank
    start = 8 L
    isb = 1
pump:
    flow one: a.s -> SINK
        request = formula(2.5 L/h * Tank.instances.by(s).at(1000 L).isa)
    flow two: b.s -> SINK
        request = formula(2.5 L/h * Tank.instances.by(s).at(1000 L).isb)
"""
    assert levels(text, 'ab', [1.2, 2, 3]) == [near([6.2, 6, 5.75])] * 2


def test_a_keyed_read_whose_asked_value_rests_on_a_key_that_moves():
    """c takes 3 L/h below the level of `high` and 0.5 above it. `high` starts at 4 L and rises at 1 L/h, so c comes to
    it at 2 h and follows it."""
    text = """scenario "x"
    horizon 8 h
Lane:
    input start: L = 0 L
    input rise: L/h = 0 L/h
    input give: L/h = 0 L/h
    s: L = this.start in [0 L,]
    flow up: SOURCE -> this.s
        request = formula(this.rise)
low: Lane
    give = 3 L/h
high: Lane
    start = 4 L
    rise = 1 L/h
    give = 0.5 L/h
c:
    s: L = 0 L in [0,]
    flow fill: SOURCE -> this.s
        request = formula(Lane.instances.by(s).at(this.s).give)
"""
    assert levels(text, 'c', [1, 2.1, 7]) == [near([3, 6.1, 11])]


def test_cycles_that_add_up_to_a_finite_time():
    """Two-way flows bring material back and forth between m and x through l, which holds nothing. m has 0.1 L, and
    0.8 L/h leave the three stocks: all is empty from 0.125 h on."""
    text = """scenario "x"
    horizon 2 h
l:
    s: L = 0 L in [0 L, 0 L]
x:
    s: L = 0 L in [0 L,]
    flow back: l.s <-> x.s
        request = -1 L/h
m:
    s: L = 0.1 L in [0 L,]
    flow forth: l.s <-> m.s
        request = -0.4 L/h
    flow use: m.s -> SINK
        request = 0.8 L/h
"""
    x, m = levels(text, 'xm', [0.1, 1])
    assert x[0] + m[0] == near(0.02)
    assert [x[1], m[1]] == near([0, 0])


def test_equal_keys_of_full_tanks_whose_supply_ends():
    """Three tanks of 0.5 L, the fullest first. The last fills at 0.0037503 L/h, and its 0.25 L are there just as the
    0.25 L of its supply end. From then on nothing moves, and the keys, |0.5 - s|, differ by the rounding of a level."""
    text = """scenario "x"
    horizon 100 h
a: Tank
    above = c
    s = 0.25 L
b: Tank
    above = b
c: Tank
    above = b
m:
    w: L = 0 L in [0 L,]
    flow first: SOURCE -> m.w
        capacity = formula(0.1032 L/h if a.s <= 0.3854 L else 0.0258 L/h)
        request = 0.0171 L/h
    flow second: SOURCE -> m.w
        capacity = formula(0.27 / (big.s / (0.5 L) + 0.5) * 0.05592 L/h)
Tank:
    above: Tank
    gap = formula(abs(0.5 L - this.s) / (0.5 L))
    s: L = 0.5 L in [0 L, 0.5 L]
    flow fill: big.s -> this.s
        request = formula(1.5 * (0.0025002 L/h))
big:
    s: L = 0.25 L in [0 L, 0.75 L]
        outflow.allocation = priority(Tank.instances.by(gap).fill)
"""
    want = [near([0.25 + 0.0037503 * t for t in (3, 66)] + [0.5]), near([0.5] * 3), near([0.5] * 3)]
    assert levels(text, 'abc', [3, 66, 80]) == want


def test_a_rest_on_the_level_of_another_ends_where_both_are_empty():
    """b follows a down by 2 L/h until both are empty at 1 h, and gets 1 L/h of its loss. An empty tank asks for what it
    loses, so from then on b gets its 3 L/h."""
    text = """scenario "x"
    horizon 3 h
a:
    s: L = 2 L in [0 L,]
    flow loss: this.s -> SINK
        request = 2 L/h
b:
    s: L = 1 L in [0 L,]
    lost: L = 0 L in [0 L,]
    flow fill: SOURCE -> this.s
        request = formula(4 L/h if b.s <= a.s else 0 L/h)
    flow loss: this.s -> b.lost
        request = 3 L/h
"""
    found = readings(text, ['a.s', 'b.s', 'b.lost', 'b.fill.actual_rate'], [0.5, 2, 3])
    assert found == [near([1, 0, 0]), near([1, 0, 0]), near([1.5, 6, 9]), near([1, 3, 3])]


def test_a_switch_between_two_empty_tanks_takes_the_side_that_the_bound_holds():
    """b asks 1.3 L/h while it is not above a, which lifts it off its bound, and 0.1 L/h above, which holds it there
    (docs/language/numerics.md): so the supply gives 1 L/h to a and 0.1 L/h to b."""
    members = {'a': (0, '1 L/h', '1 L/h'), 'b': (0, '1.3 L/h if b.s <= a.s else 0.1 L/h', '1 L/h')}
    ask = 'request = formula(this.ask)\n'
    text = pool('9 L/h', members).replace(ask, ask + '        capacity = formula(this.ask)\n')
    assert readings(text, ['big.s', 'a.s', 'b.s'], [4]) == [near([1e5 - 4 * 1.1]), near([0]), near([0])]


FALLING = """scenario "x"
    horizon 9 h
a:
    s: L = 11 L in [0 L,]
    seen = 0
    late = event():
        after 5 h:
            a.seen += 1
        after 1 h:
            a.s += {} L
    flow fill: SOURCE -> this.s
        request = formula(3 L/h if a.s <= 5 L else 0 L/h)
    flow loss: this.s -> SINK
        request = 1 L/h
a.late.start()
"""


def test_an_event_at_the_time_of_a_contact_writes_the_level():
    """a falls at 1 L/h to its switch, 5 L, at 6 h. Then an event adds 2 L, so it comes to the switch at 8 h."""
    assert levels(FALLING.format(2), 'a', [5, 6, 7, 9]) == [near([6, 7, 6, 5])]


def test_a_run_that_stops_before_a_contact_goes_on_with_the_same_bytes():
    """a comes to its switch, 5 L, at 6 h, and the last stop before that is at 5.43 h."""
    text = """scenario "x"
    horizon 9 h
a:
    s: L = 11 L in [0 L,]
    seen = 0
    tick = event():
        when t >= 0.4 h:
            this.tick.start()
            reset after 0.7 h
        after 0.13 h:
            a.seen += 1
    flow fill: SOURCE -> this.s
        request = formula(3 L/h if a.s <= 5 L else 0 L/h)
    flow loss: this.s -> SINK
        request = 1 L/h
"""
    model = compile_text(text, UNITS)
    whole = value_bytes(door.run(model.program, model.configuration))
    found = door.run(
        model.program, model.configuration, [Breakpoint(origin) for origin in stages(model.program)]
    )
    while isinstance(found, Checkpoint):
        found = door.resume(model.program, found)
    assert value_bytes(found) == whole
