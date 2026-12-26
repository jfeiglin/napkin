"""A stock that many independent flows share (`trial/pools.py`): each answer is a closed form, worked by hand."""

from __future__ import annotations

import pytest
from scipy.optimize import brentq

from napkin.model.compile import compile_text
from tests.engine.random_programs import UNITS
from tests.trial.test_rests import resumed
from trial import door

ROOMS = 8


def rooms(start, more='', count=ROOMS):
    """Rooms that fill at 6 L/h and lose 2 L/h: room k rises from 5 L at 4 L/h to its switch at 10 + k L, and rests
    there, so it takes 6 L/h until (5 + k) / 4 h and 2 L/h from then on."""
    text = f"""scenario "x"
    horizon 20 h
Room:
    level: L = 5 L in [0 L,]
    full = 10 L
    flow fill: plant.w -> this.level
        request = formula(6 L/h if this.level < this.full else 0 L/h)
    flow lose: this.level -> SINK
        request = 2 L/h
plant:
    w: L = {start} L in [0 L,]
{more}"""
    return text + ''.join(f'r{k}: Room\n    full = {10 + k} L\n' for k in range(count))


def taken(t, count=ROOMS):
    return sum(6 * min(t, (5 + k) / 4) + 2 * max(0.0, t - (5 + k) / 4) for k in range(count))


def ran(text):
    model = compile_text(text, UNITS)
    made = door.started(model.program, model.configuration)
    made.go()
    record = door.run(model.program, model.configuration)
    assert record.failure is None, record.failure
    return made, lambda path, times: list(door.read(record, model.program, [path], times)[0].values)


def test_flows_that_meet_only_at_a_large_stock_are_components_of_their_own():
    made, read = ran(rooms(5000))
    assert len(made.network.components) == ROOMS
    times = [0.5, 1.3, 2, 2.6, 3, 11, 20]
    assert read('plant.w', times) == pytest.approx([5000 - taken(t) for t in times], abs=1e-8)
    assert read('r3.level', times) == pytest.approx([min(5 + 4 * t, 13) for t in times], abs=1e-9)


def test_the_steps_for_each_flow_do_not_grow_with_the_flows():
    """Joined, each contact would cost a step of all. Here it costs its own, and at times one for more allowance."""
    few, many = (ran(rooms(5000, count=n))[0].count['steps'] for n in (8, 32))
    assert many <= 6 * few


def test_a_large_stock_that_runs_empty():
    """It gives all that it has, then nothing: from there on each room falls at 2 L/h."""
    end = brentq(lambda t: taken(t) - 300, 0, 20)
    _, read = ran(rooms(300))
    times = [2, end - 0.01, end + 0.01, end + 1, end + 2]
    assert read('plant.w', times) == pytest.approx([max(0.0, 300 - taken(t)) for t in times], abs=1e-7)
    assert read('r7.level', times)[2:] == pytest.approx([17 - 2 * (t - end) for t in times[2:]], abs=1e-7)


EVENT = """    top = event():
        when this.w <= 800 L:
            this.top.start()
            reset when false
        after 0 h:
            this.w += 500 L
"""


def test_an_event_reads_and_writes_a_large_stock():
    end = brentq(lambda t: taken(t) - 200, 0, 20)
    _, read = ran(rooms(1000, EVENT))
    times = [1, end - 0.01, end + 0.01, 20]
    assert read('plant.w', times) == pytest.approx(
        [1000 - taken(t) + (500 if t > end else 0) for t in times], abs=1e-7
    )


STEADY = '    flow out: this.w -> SINK\n        request = 30 L/h\n'


def test_a_steady_flow_uses_more_than_its_first_part_of_a_large_stock():
    """The steady flow takes 30 t of 2000 L, and its component goes on from one allowance to the next."""
    _, read = ran(rooms(2000, STEADY))
    times = [2, 9, 20]
    assert read('plant.w', times) == pytest.approx([2000 - 30 * t - taken(t) for t in times], abs=1e-7)


# In the last one the resumed line of the steady flow must see the allowance that the pool gives it later.
@pytest.mark.parametrize(
    'text',
    [rooms(300), rooms(1000, EVENT), rooms(2000, STEADY)],
    ids=['runs empty', 'an event writes it', 'one flow is steady'],
)
def test_a_run_that_stops_goes_on_with_the_same_bytes(text):
    resumed(text)
