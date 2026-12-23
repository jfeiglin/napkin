"""One place gives each connected set its method (`Ways.placed`), with what the other sets make of it.
A method that the configuration forces and that cannot hold a set stops the
run with the kind `method_cannot_hold`, wherever the engine finds it, and `methods_for` leaves it out."""

import pytest

from napkin.engine import methods_for, read, run
from napkin.model.compile import compile_text
from napkin.program.config import METHODS, Configuration, Request

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}

# A solver whose problem holds still, and a tank that reads its answer.
READ = """plant:
    water: L = 9 L in [0 L,]
    pool: L = 0 L
    flow meter: this.water -> SINK
        request = 1 L/h
    flow feed: SOURCE -> this.pool
        request = formula(this.meter.actual_rate + 2 L/h)
    share = solver:
        solve_for:
            this.meter.actual_rate
"""

# A solver whose problem holds still, and that reads a rate that moves.
FOLLOWER = """plant:
    water: L = 9 L in [0 L,]
    pool: L = 9 L in [0 L,]
    flow leak: this.water -> SINK
        request = formula(this.water / 10 h)
    flow meter: this.pool -> SINK
        request = formula(this.leak.actual_rate)
    share = solver:
        solve_for:
            this.meter.actual_rate
"""

# Two pipes that ask what the other gives: no method holds them.
CIRCLE = """plant:
    flow left: SOURCE -> SINK
        request = formula(this.right.actual_rate + 1 L/h)
        capacity = 9 L/h
    flow right: SOURCE -> SINK
        request = formula(this.left.actual_rate + 1 L/h)
        capacity = 9 L/h
"""


def outcome(text, method):
    program = compile_text(text, UNITS).program
    record = run(program, Configuration(Request(2), method=method))
    return record, program


def kind(text, method):
    failure = outcome(text, method)[0].failure
    return failure and (failure.t, failure.detail('kind'))


def held(text):
    return methods_for(compile_text(text, UNITS).program, Configuration(Request(2)))


def test_a_forced_moving_solver_that_a_tank_reads_cannot_hold_its_set():
    assert kind(READ, 'moving_declared') == (0, 'method_cannot_hold')
    assert held(READ)['plant.meter'] == ('declared',)
    for method in (None, 'declared', 'sparse'):
        record, program = outcome(READ, method)
        assert record.failure is None
        (pool,) = read(record, program, ['plant.pool'], [2])
        assert pool.values[0] == pytest.approx(6, rel=1e-9)


def test_a_forced_held_solver_that_follows_a_moving_rate_cannot_hold_its_set():
    assert kind(FOLLOWER, 'declared') == (0, 'method_cannot_hold')
    assert kind(FOLLOWER, None) is None and kind(FOLLOWER, 'moving_declared') is None
    assert held(FOLLOWER)['plant.meter'] == ('moving_declared',)


def test_no_method_holds_sets_that_read_one_another():
    assert {kind(CIRCLE, method) for method in (None, *METHODS)} == {(0, 'rate_relation')}
    assert set(held(CIRCLE).values()) == {()}


@pytest.mark.parametrize('text', [READ, FOLLOWER, CIRCLE])
def test_methods_for_lists_the_methods_that_run(text):
    """A run that a method completes has the method in the list of a set, and one that stops at its start
    has a set that the method cannot hold, or a problem of the program on every method."""
    lists = held(text).values()
    for method in METHODS:
        applied = [method in listed for listed in lists]
        stopped = kind(text, method)
        assert stopped is None or not all(applied)
        assert stopped is not None or any(applied)
