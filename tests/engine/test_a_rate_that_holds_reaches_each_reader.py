"""A set of flows whose rates move reads each other rate that it needs, also one that holds, and a rate that
other rates give.

`tank.warm` drains a tank at a constant rate. Its readers share a set with a flow that reads `tank.fill`, whose
request moves with the clock: 0.1 L/h² × t. So the engine integrates the readers with `fill`, and takes the rate
of `warm` from a set that holds. The engine installs each set after the sets that it reads, and a set that
follows the steps of another waits until that set has a step. Each expected value is arithmetic."""

import math
import random

import pytest

from napkin.engine import read, run
from napkin.model.compile import compile_text
from napkin.program.record import Key

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}

TANK = """scenario "x"
    horizon 2 h
tank:
    a: L = 5 L in [0 L,]
    b: L = 0 L in [0 L,]
    c: L = 9 L in [0 L,]
    flow fill: SOURCE -> this.b
        request = formula(0.1 L/h * t / (1 h))
    flow warm: this.a -> SINK
        request = 1 L/h
"""
TAKE = """    flow take: this.c -> SINK
        request = formula(this.fill.actual_rate + 1 L/h)
"""


def answers(text, names, times):
    """{the name of a value of `tank`: its values at the times} of a run that reaches its horizon."""
    made = compile_text(text, UNITS)
    record = run(made.program, made.configuration)
    assert record.failure is None
    keys = [Key('tank', tuple(name.split('.'))) for name in names]
    found = read(record, made.program, keys, times)
    return {name: [float(value) for value in each.values] for name, each in zip(names, found)}


READERS = {
    # name: (the flows, the value to read, the value at 1 h)
    'a request': (
        """    flow drain: this.c -> SINK
        request = formula(this.warm.actual_rate + 1 L/h)
"""
        + TAKE,
        'drain.actual_rate',
        2,
    ),
    'a capacity': (
        """    flow drain: this.c -> SINK
        request = 5 L/h
        capacity = formula(this.warm.actual_rate + 1 L/h)
"""
        + TAKE,
        'drain.actual_rate',
        2,
    ),
    'a chain of formulas': (
        """    x = formula(2 * this.warm.actual_rate)
    y = formula(this.x + 1 L/h)
    flow drain: this.c -> SINK
        request = formula(this.y)
"""
        + TAKE,
        'drain.actual_rate',
        3,
    ),
    'the total of an endpoint': (
        """    flow drain: this.c -> SINK
        request = formula(this.a.outflow.actual_rate + this.fill.actual_rate)
""",
        'drain.actual_rate',
        1.1,
    ),
    'the capacity of an endpoint': (
        """    e: L = 9 L in [0 L,]
        outflow.capacity = formula(this.warm.actual_rate / 2 + this.fill.actual_rate)
    flow drain: this.e -> SINK
        request = 5 L/h
""",
        'drain.actual_rate',
        0.6,
    ),
    'the request of an endpoint': (
        """    e: L = 9 L in [0 L,]
        outflow.request = formula(this.warm.actual_rate / 2 + this.fill.actual_rate)
    flow drain: this.e -> SINK
""",
        'drain.actual_rate',
        0.6,
    ),
    # Both legs carry half of what they ask: 1 L/h of 2 L/h, and 2 L/h of 4 L/h.
    'a leg and a served fraction': (
        """    f: L = 50 L in [0 L,]
        outflow.capacity = 1 L/h
    flow mix:
        flow p: this.f -> SINK
            request = 2 L/h
        flow q: this.a -> SINK
            request = 4 L/h
    flow drain: this.c -> SINK
        request = formula(this.mix.q.actual_rate + this.mix.served_fraction * 1 L/h)
"""
        + TAKE,
        'drain.actual_rate',
        2.5,
    ),
    'two rates that hold, one after the other': (
        """    d: L = 9 L in [0 L,]
    flow next: this.d -> SINK
        request = formula(2 * this.warm.actual_rate)
    flow drain: this.c -> SINK
        request = formula(this.next.actual_rate + this.warm.actual_rate)
"""
        + TAKE,
        'drain.actual_rate',
        3,
    ),
    # The solver gives `other` its capacity of 2 L/h.
    'a declared solver that holds': (
        """    d: L = 9 L in [0 L,]
    flow other: this.d -> SINK
        capacity = 2 L/h
    plan = solver:
        inputs:
            other = this.other
        solve_for:
            other.actual_rate
        objective:
            maximize(other.actual_rate)
    flow drain: this.c -> SINK
        request = formula(this.other.actual_rate)
"""
        + TAKE,
        'drain.actual_rate',
        2,
    ),
    # A solver that moves gives `other` 2 × 1 + 0.1 L/h, and the meter reads that rate.
    'a meter that reads a declared solver that moves': (
        """    d: L = 9 L in [0 L,]
    flow other: this.d -> SINK
        capacity = formula(2 * this.warm.actual_rate + this.fill.actual_rate)
    plan = solver:
        inputs:
            other = this.other
        solve_for:
            other.actual_rate
        objective:
            maximize(other.actual_rate)
    flow meter: SOURCE -> SINK
        request = formula(this.other.actual_rate)
        capacity = 100 L/h
""",
        'meter.actual_rate',
        2.1,
    ),
}


@pytest.mark.parametrize('reader', READERS)
def test_a_reader_beside_a_rate_that_moves_gets_a_rate_that_holds(reader):
    flows, name, expected = READERS[reader]
    assert answers(TANK + flows, [name], [1])[name] == pytest.approx([expected])


def test_a_leg_that_reads_a_rate_that_holds_takes_it_out_of_its_stock():
    """The legs ask 2 L/h and 4 L/h of a tank with no limit, and `take` 1 L/h + 0.1 L/h² × t. After 1 h the
    tank has lost 2 + 4 + 1.05 L."""
    legs = """    flow mix:
        flow p: this.c -> SINK
            request = formula(this.warm.actual_rate * 2)
        flow q: this.c -> SINK
            request = 4 L/h
"""
    found = answers(TANK + legs + TAKE, ['mix.p.actual_rate', 'c'], [1])
    assert found == {'mix.p.actual_rate': pytest.approx([2]), 'c': pytest.approx([9 - 7.05])}


def test_a_reader_follows_a_rate_that_a_stage_and_an_empty_tank_change():
    """`warm` asks 1 L/h until 0.5 h and 2 L/h then, and its tank of 1.5 L is empty at 1 h. `drain` asks 1 L/h
    more: 2, 3 and 1 L/h. With `take`, the tank `c` holds 9 - 1 - 1.5 - 0.5 - 1.5 - 0.05 × 2.25 L at 1.5 h."""
    text = TANK.replace('a: L = 5 L', 'a: L = 1.5 L')
    text += """    flow drain: this.c -> SINK
        request = formula(this.warm.actual_rate + 1 L/h)
    more = event():
        after 0.5 h:
            this.warm.request = 2 L/h
"""
    found = answers(text + TAKE + 'tank.more.start()\n', ['drain.actual_rate', 'c'], [0.2, 0.8, 1.5])
    assert found['drain.actual_rate'] == pytest.approx([2, 3, 1])
    assert found['c'][2] == pytest.approx(4.5 - 0.05 * 2.25)


LEGS_AT_NO_STOCK = """    flow mix:
        flow p: SOURCE -> SINK
            request = formula({asked})
            capacity = 0.1 L/h
        flow q: SOURCE -> SINK
            request = 1 L/h
            capacity = 100 L/h
"""


def test_a_stock_reads_legs_at_no_stock_that_read_a_rate_that_moves():
    """`p` asks twice the rate of `fill`, 0.2 L/h² × t, so its capacity of 0.1 L/h serves all of it to 0.5 h and
    0.5 h / t of it then. `drain` carries 1 L/h of that fraction: 0.5 L + 0.5 L × ln(t / 0.5 h) in all."""
    text = TANK + LEGS_AT_NO_STOCK.format(asked='2 * this.fill.actual_rate')
    text += """    flow drain: this.c -> SINK
        request = formula(this.mix.served_fraction * 1 L/h)
"""
    found = answers(text, ['mix.served_fraction', 'c'], [0.3, 1.5])
    assert found['mix.served_fraction'] == pytest.approx([1, 1 / 3], rel=1e-5)
    assert found['c'] == pytest.approx([8.7, 8.5 - 0.5 * math.log(3)])


def test_a_stock_reads_legs_at_no_stock_that_read_a_level_on_a_line():
    """The tank `a` falls at 1 L/h from 5 L, and `p` asks its level per hour: the fraction is 0.1 L / (5 L - t × 1
    L/h). `drain` carries 1 L/h of that fraction: 0.1 L × ln(5 / 3.5) in 1.5 h."""
    text = TANK + LEGS_AT_NO_STOCK.format(asked='this.a / (1 h)')
    text += """    flow drain: this.c -> SINK
        request = formula(this.mix.served_fraction * 1 L/h)
"""
    found = answers(text, ['mix.served_fraction', 'c'], [1.5])
    assert found['mix.served_fraction'] == pytest.approx([0.1 / 3.5], rel=1e-5)
    assert found['c'] == pytest.approx([9 - 0.1 * math.log(5 / 3.5)])


def test_a_stock_that_reads_legs_that_read_a_solver_that_moves_stops_by_name():
    """The engine does not integrate a set of stores with a declared solver that moves, also where legs that touch
    no stock stand between the two."""
    text = TANK + LEGS_AT_NO_STOCK.format(asked='this.other.actual_rate')
    text += """    d: L = 9 L in [0 L,]
    flow other: this.d -> SINK
        capacity = formula(this.fill.actual_rate)
    plan = solver:
        inputs:
            other = this.other
        solve_for:
            other.actual_rate
        objective:
            maximize(other.actual_rate)
    flow drain: this.c -> SINK
        request = formula(this.mix.served_fraction * 1 L/h)
"""
    made = compile_text(text, UNITS)
    failure = run(made.program, made.configuration).failure
    assert failure is not None and failure.detail('kind') == 'moving_read'


SHAPES = {
    'out of a stock': '    e{k}: L = 500 L in [0 L,]\n    flow f{k}: this.e{k} -> SINK\n        request = {rate}\n',
    'into a stock': '    e{k}: L = 0 L in [0 L,]\n    flow f{k}: SOURCE -> this.e{k}\n        request = 900 L/h\n'
    '        capacity = {rate}\n',
    'at no stock': '    flow f{k}: SOURCE -> SINK\n        request = {rate}\n        capacity = 900 L/h\n',
}


@pytest.mark.parametrize('seed', range(12))
def test_random_flows_that_read_the_rates_of_others_carry_their_sums(seed):
    """Each flow asks a constant, sometimes a part of the time, and parts of the rates of flows before it, and
    nothing limits it. So each rate is a line a + b t, and each stock a parabola."""
    draw = random.Random(seed)
    text, rates = 'scenario "x"\n    horizon 1 h\ntank:\n', []
    for k in range(draw.randint(4, 8)):
        base, slope = draw.choice([0.5, 1, 2]), draw.choice([0, 0, 0.25])
        asked = f'{base} L/h' + (f' + {slope} L/h * t / (1 h)' if slope else '')
        for j in draw.sample(range(k), min(k, draw.choice([0, 1, 1, 2]))):
            part = draw.choice([0.5, 1])
            asked += f' + {part} * this.f{j}.actual_rate'
            base, slope = base + part * rates[j][0], slope + part * rates[j][1]
        shape = draw.choice(list(SHAPES))
        text += SHAPES[shape].format(k=k, rate=f'formula({asked})')
        rates.append((base, slope, shape))
    expected = {f'f{k}.actual_rate': base + 0.8 * slope for k, (base, slope, _) in enumerate(rates)}
    for k, (base, slope, shape) in enumerate(rates):
        carried = 0.8 * base + 0.32 * slope
        if shape != 'at no stock':
            expected[f'e{k}'] = carried if shape == 'into a stock' else 500 - carried
    found = answers(text, list(expected), [0.8])
    assert {name: value for name, (value,) in found.items()} == pytest.approx(expected)


@pytest.mark.parametrize('bend', ['1 h', 'this.warm.actual_rate * (1 h) / (1 L/h)'])
@pytest.mark.parametrize('through', ['g.actual_rate', 'relay.actual_rate'])
def test_a_flow_reads_a_rate_whose_capacity_turns_at_a_time(bend, through):
    """`g` fills what `f` takes from an empty tank, up to its capacity |t - 1 h| × 1 L/h², which is 0 at 1 h. A
    step that tries a time past 1 h with the branch before it asks for less than zero. The integral of the
    capacity is 0.5 L to 1 h and 0.625 L to 1.5 h. The rate of `warm` can give the time of the turn."""
    text = (
        TANK
        + f"""    d: L = 0 L in [0 L,]
    e: L = 9 L in [0 L,]
    flow f: this.d -> SINK
        request = formula((2 if t <= 0.6 h else 3) * (1 L/h))
    flow g: this.e -> this.d
        capacity = formula(abs(t - {bend}) / (1 h) * (1 L/h))
    k: L = 9 L in [0 L,]
    flow relay: this.k -> SINK
        request = formula(this.g.actual_rate)
    flow drain: this.c -> SINK
        request = formula(this.{through})
"""
    )
    found = answers(text, ['c', 'e'], [1, 1.5])
    assert found['c'] == found['e'] == pytest.approx([8.5, 8.375])
