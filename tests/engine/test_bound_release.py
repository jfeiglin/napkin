"""A store on a bound is released by one test in every method (`napkin/engine/departure.py`, `release`).

The rule (rule E, docs/language/flows-and-solvers.md): one solve with each store held on its bounds
decides. A store whose net rate with it held moves it off by more than the band of a release
(`numerics.RELEASE_FACTOR` of the traffic at the store) is free just after; every other store stays
on its bound. Under rule E the rates are the same with the store free: the face that the net rate
leaves limits nothing.

The model: a tank of 1 L that empties at 1 h, whose inflow and outflow are flows with legs. Local
sharing at the empty tank has a closed form (groups in supply order); the test takes it from the
general path instead (`sharing.general`, the sweeps of rule E). Its inflow reads a moving clock (the
sparse integrator) or nothing that moves (lines). Held at its lower bound, the tank gives its outflow
what comes in: 1 L/h of the 2 L/h that it asks.

A wrapper of the general path gives the outflow's served fraction short by a part `slack` of itself,
which no answer of rule E does:

- within the band of a release (1e-13), the tank stays on its bound in both methods;
- beyond it (1e-6), the tank held fills, so it leaves its bound at 1 h in both methods, and neither
  lets it fall below its bound. Lines keeps the rates of the one solve: free, the tank rises at the
  slack. The sparse integrator also finds its rates again with the tank free (`departure.settle`),
  where the wrapper gives the outflow the 2 L/h that it asks, which empties the tank back past its
  bound: it stops by name. (It once had its own copy of the rule: it released the tank and let it
  fall at 1 L/h for the rest of the run.)
"""

from __future__ import annotations

import numpy as np
import pytest

from napkin.engine import departure, sharing
from napkin.engine.failures import SimulationError
from napkin.engine.timeline import Plan, Run
from napkin.model.compile import compile_text
from napkin.program.config import Configuration, Request
from napkin.program.record import Key

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}
HORIZON = 4.0
CASES = [(True, 'sparse'), (False, 'lines')]


def tank(moving):
    """The program of the tank; with `moving`, its inflow's request reads the moving clock."""
    feed = 'formula(1 L/h + 0 * this.clock / (1 h))' if moving else '1 L/h'
    text = f"""scenario "A tank of flows with legs"
    horizon {HORIZON:g} h

tank:
    water: L = 1 L in [0 L,]
    used: L = 0 L
    hours: L = 0 L
    clock: L = 100 L in [0 L,]
    flow tick: this.clock -> SINK
        request = formula(this.clock / (100 h))
    flow feed:
        flow a: SOURCE -> this.water
            request = {feed}
        flow b: SOURCE -> this.hours
            request = 1 L/h
    flow drain:
        flow c: this.water -> this.used
            request = 2 L/h
        flow d: SOURCE -> this.hours
            request = 2 L/h
"""
    return compile_text(text, UNITS).program


def with_slack(monkeypatch, slack):
    """The general path, giving each served fraction inside its bounds (0 and 1, its target 1) short
    by `slack` of itself. Gives the number of such fractions of each call."""
    monkeypatch.setattr(sharing, 'groups', lambda part: None)  # the general path
    real = sharing.general
    calls = []

    def general(part):
        found = real(part)
        inside = (found != 0) & (found != 1)
        calls.append(int(inside.sum()))
        found = found.copy()
        found[inside] *= 1 - slack
        return found

    monkeypatch.setattr(sharing, 'general', general)
    return calls


def ran(moving):
    live = Run(Plan.of(tank(moving), Configuration(Request(HORIZON))))
    return live, live.run()


@pytest.mark.parametrize('moving, method', CASES)
def test_slack_within_the_band_of_a_release_keeps_the_empty_tank_on_its_bound(monkeypatch, moving, method):
    calls = with_slack(monkeypatch, 1e-13)
    live, record = ran(moving)
    assert live.ways.sets[live.ways.set_of['tank.water']][0].way == method
    assert record.failure is None
    assert any(calls), 'the general path gave the outflow a fraction inside its bounds'
    water = record.history(Key('tank', ('water',)))
    for at in (1.5, 2, 3, HORIZON):
        assert water.at(at) == 0, (at, water.at(at))
    # 2 L/h until the tank is empty at 1 h, then the 1 L/h that comes in.
    assert record.history(Key('tank', ('used',))).at(HORIZON) == pytest.approx(5, rel=1e-8)


@pytest.mark.parametrize('moving, method', CASES)
def test_a_tank_that_held_fills_leaves_its_bound_and_never_falls_below_it(monkeypatch, moving, method):
    with_slack(monkeypatch, 1e-6)
    _, record = ran(moving)
    water = record.history(Key('tank', ('water',)))
    if method == 'sparse':
        message = record.failure.detail('message')
        assert message.startswith('tank.water: local sharing has no rates that hold just after the moment'), (
            message
        )
        assert 'held at its lower bound' in message and 'switch back and forth at its bound' in message
        assert record.failure.t == pytest.approx(1.0, abs=1e-6)
        assert water.at(record.failure.t) >= -1e-9
    else:
        assert record.failure is None, record.failure
        for at in (1.5, 2, 3, HORIZON):
            assert water.at(at) == pytest.approx(1e-6 * (at - 1), rel=1e-6), (at, water.at(at))


def test_the_rule_leaves_each_bound_on_its_own():
    """A store held on its lower bound that fills is released; a store on both of its bounds (lower
    and upper equal) that fills leaves its lower bound and stays on its upper."""

    def nets(low, high, watched):
        return np.array([1.0, 1.0])

    low, high = departure.settle([True, True], [False, True], nets, str)
    assert low.tolist() == [False, False] and high.tolist() == [False, True]


def test_the_rule_stops_where_a_released_store_moves_back_past_its_bound():
    """Held, the store fills; free, it empties: no rates hold just after the instant."""

    def nets(low, high, watched):
        return np.array([1e-6 if low[0] else -1.0])

    with pytest.raises(SimulationError) as stopped:
        departure.settle([True], [False], nets, lambda i: 's')
    assert str(stopped.value) == departure.no_rates('s', True)
    assert 'held at its lower bound' in str(stopped.value)


def test_the_rule_releases_until_the_flags_stay():
    """Releasing one store can move another off its bound: the rule releases it too, and the rates
    are read again each time."""
    reads = []

    def nets(low, high, watched):
        reads.append((low.tolist(), high.tolist()))
        return np.array([1.0, 1.0 if not low[0] else -1.0])

    low, high = departure.settle([True, True], [False, False], nets, str)
    assert low.tolist() == [False, False] and high.tolist() == [False, False]
    assert reads == [
        ([True, True], [False, False]),
        ([False, True], [False, False]),
        ([False, False], [False, False]),
    ]
