"""A stage that writes a rank orders the flows of a priority again, and a run that stops between two stages of one
time goes on as the run that does not stop.

Two tanks fill from one stock whose outflow carries 3 L/h, by their rank, the least first. Each asks 2 L/h. At
equal ranks each gets 1.5 L/h; else the first gets 2 L/h and the other 1 L/h. Each tank starts at 1 L and drains at
0.1 L/h, or at a tenth of its level each hour, which makes its rate move."""

import math

import pytest

from napkin.engine import read, run
from napkin.engine.timeline import dumps, loads, resume
from napkin.model.compile import compile_text
from napkin.program.canonical import value_bytes
from napkin.program.checkpoint import Breakpoint, Checkpoint
from napkin.program.record import Key

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}

TANKS = """scenario "x"
    horizon 2 h
source:
    stock: L = 20 L in [0 L,]
        outflow.capacity = 3 L/h
        outflow.allocation = priority(Tank.instances.by({key}).fill)
Tank:
    level: L = 1 L in [0 L,]
    rank = 0
    place = formula(2 * this.rank + 1)
    flow fill: source.stock -> this.level
        request = 2 L/h
    flow drain: this.level -> SINK
        request = {drain}
    later = event():
        after 0.5 h:
            this.rank += 5
first: Tank
second: Tank
"""
DRAINS = {'lines': '0.1 L/h', 'curves': 'formula(0.1 * this.level / (1 h))'}


def level(drains, filled):
    """The level of a tank at 2 h, which `filled` L/h fill from 0.5 h and 1.5 L/h before."""
    if drains == 'lines':
        return 1 + 0.5 * 1.4 + 1.5 * (filled - 0.1)
    # The level y has y' = f - 0.1 y, so it comes to 10 f by a tenth each hour.
    half = 15 - 14 * math.exp(-0.05)
    return 10 * filled + (half - 10 * filled) * math.exp(-0.15)


def levels(record, program):
    keys = [Key(name, ('level',)) for name in ('first', 'second')]
    return [float(found.values[0]) for found in read(record, program, keys, [2])]


@pytest.mark.parametrize('drains', DRAINS)
@pytest.mark.parametrize('key', ['rank', 'place'])
def test_a_stage_that_writes_one_rank_orders_the_flows_again(drains, key):
    """The first tank goes behind the second at 0.5 h, and nothing else changes there."""
    made = compile_text(TANKS.format(key=key, drain=DRAINS[drains]) + 'first.later.start()\n', UNITS)
    record = run(made.program, made.configuration)
    assert record.failure is None
    assert levels(record, made.program) == pytest.approx([level(drains, 1), level(drains, 2)])


@pytest.mark.parametrize('drains', DRAINS)
def test_a_stop_between_two_writes_of_ranks_keeps_the_order_of_the_round(drains):
    """The ranks are equal again after the two stages of 0.5 h, so each tank gets 1.5 L/h all the time."""
    text = TANKS.format(key='rank', drain=DRAINS[drains])
    made = compile_text(text + 'first.later.start()\nsecond.later.start()\n', UNITS)
    straight = run(made.program, made.configuration)
    found, stops = run(made.program, made.configuration, (Breakpoint('Tank.later.step[0]'),)), 0
    while isinstance(found, Checkpoint):
        found, stops = resume(made.program, loads(dumps(found))), stops + 1
    assert stops == 2
    assert value_bytes(found) == value_bytes(straight)
    assert levels(found, made.program) == pytest.approx([level(drains, 1.5)] * 2)


SWITCHES = {
    # The rate before the stage at a time, and the capacity that the stage writes.
    'a number for a formula': ('formula(1 L/h if t < 0.2 h else 2 L/h)', '0.5 L/h'),
    'a formula for a formula': (
        'formula(1 L/h if t < 0.2 h else 2 L/h)',
        'formula(0.5 L/h if this.level > 1 L else 0 L/h)',
    ),
    'a formula for a number': ('2 L/h', 'formula(0.5 L/h if t < 1.5 h else 0.5 L/h)'),
}


@pytest.mark.parametrize('at', ['0 h', '0.1 h'])
@pytest.mark.parametrize('switch', SWITCHES)
def test_a_stop_between_two_stages_that_replace_a_setting_resumes(switch, at):
    """Two tanks of 4 L drain at the capacity of their end. An event starts, at one time, an event of each that
    writes 0.5 L/h there: a stop between the two writes finds one end of each kind."""
    before, after = SWITCHES[switch]
    text = f"""scenario "x"
    horizon 1 h
Tank:
    level: L = 4 L in [0 L,]
        outflow.capacity = {before}
    flow drain: this.level -> SINK
        request = 3 L/h
    close = event():
        after 0 h:
            this.level.outflow.capacity = {after}
first: Tank
second: Tank
both:
    begin = event():
        after {at}:
            first.close.start()
            second.close.start()
both.begin.start()
"""
    made = compile_text(text, UNITS)
    straight = run(made.program, made.configuration)
    found, stops = run(made.program, made.configuration, (Breakpoint('Tank.close.step[0]'),)), 0
    while isinstance(found, Checkpoint):
        found, stops = resume(made.program, loads(dumps(found))), stops + 1
    assert stops == 2
    assert value_bytes(found) == value_bytes(straight)
    lost = 0 if at == '0 h' else 0.1 * (1 if before.startswith('formula') else 2)
    (left, right) = read(found, made.program, [Key(k, ('level',)) for k in ('first', 'second')], [1])
    assert left.values == right.values == pytest.approx([4 - lost - 0.5 * (1 if at == '0 h' else 0.9)])
