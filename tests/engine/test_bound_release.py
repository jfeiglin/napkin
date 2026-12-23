"""A store on a bound is released by one test in every method (`napkin/engine/surfaces.py`, `released`).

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
  slack. The sparse integrator also finds its rates again with the tank free (`surfaces.held_flags`),
  where the wrapper gives the outflow the 2 L/h that it asks, which empties the tank back past its
  bound: it stops by name. (It once had its own copy of the rule: it released the tank and let it
  fall at 1 L/h for the rest of the run.)

The checked run (`failures.FAST_PATHS_CHECKED`) finds the answer of each fast path again by the
wrapper, and gives the record of the run. The wrapper shortens served fractions only: before W20 it
also shortened the rate of `tick`, a directed flow that nothing couples (`sharing.alone`), so the
checked run stopped at the start, where the fast path gave `tick` the rate of rule E.
"""

from __future__ import annotations

import math
from fractions import Fraction

import numpy as np
import pytest

from napkin.engine import failures, sharing, surfaces
from napkin.engine.failures import SimulationError
from napkin.engine.timeline import Plan, Run
from napkin.engine.timeline.network import LEGS, Asked, Instant, Network
from napkin.model.compile import compile_text
from napkin.program.canonical import value_bytes
from napkin.program.config import Configuration, Request
from napkin.program.record import Key
from tests.reference.sharing import directed, problem, solve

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
    by `slack` of itself. Gives the number of such fractions of each call. Only a flow with legs has a
    served fraction: the rate of a directed flow stays, also one between 0 and 1, such as that of `tick`,
    which the checked run finds again here (W20)."""
    monkeypatch.setattr(sharing, 'groups', lambda part: None)  # the general path
    real = sharing.general
    calls = []

    def general(part):
        found = real(part)
        legs = part.instant.net.kinds[np.asarray(part.flows)] == LEGS
        inside = legs & (found != 0) & (found != 1)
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
    assert live.ways.sets[live.ways.set_of['tank.water']][0].method == method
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
        # No rates hold just after the moment at the lower bound of tank.water.
        assert record.failure.detail('kind') == 'chattering'
        assert record.failure.detail('message').startswith(surfaces.no_rates('tank.water', True))
        assert record.failure.t == pytest.approx(1.0, abs=1e-6)
        assert water.at(record.failure.t) >= -1e-9
    else:
        assert record.failure is None, record.failure
        for at in (1.5, 2, 3, HORIZON):
            assert water.at(at) == pytest.approx(1e-6 * (at - 1), rel=1e-6), (at, water.at(at))


@pytest.mark.parametrize('slack', [1e-13, 1e-6])
@pytest.mark.parametrize('moving, method', CASES)
def test_the_checked_run_gives_the_record_of_the_run(monkeypatch, moving, method, slack):
    """The checked run (`failures.FAST_PATHS_CHECKED`) finds the answer of each fast path again by the
    general path, here the wrapper, and gives the record of the run, bit for bit."""
    with_slack(monkeypatch, slack)
    _, record = ran(moving)
    monkeypatch.setattr(failures, 'FAST_PATHS_CHECKED', True, raising=False)
    _, checked = ran(moving)
    assert value_bytes(checked) == value_bytes(record)


def test_a_rate_that_nothing_couples_is_the_rate_of_rule_e_on_each_path(monkeypatch):
    """The part at which the checked run stopped the tank on the lines (W20): the flow `tick` alone, at
    the rate that it asks there. Rule E gives it that rate, and so do the fast path (`alone`), the
    general path and the wrapper, which shortens served fractions only."""
    asked = 0.9996962012156836
    network = Network(['tick'], ['clock'], [0], [-1], {}, np.zeros(1), np.zeros(1))
    instant = Instant(
        network,
        Asked(np.array([asked]), np.array([math.inf]), np.zeros((2, 1)), np.full((2, 1), math.inf)),
        np.array([False]),
        np.array([False]),
    )
    exact = solve(problem([directed('tick', 'clock', None, Fraction(asked))])).unique
    assert exact == {'tick': Fraction(asked)}
    assert sharing.alone(sharing.Alone(instant, np.arange(1))).tolist() == [asked]
    assert sharing.general(sharing.Part(instant, [0])).tolist() == [asked]
    with_slack(monkeypatch, 1e-6)
    assert sharing.general(sharing.Part(instant, [0])).tolist() == [asked]


def test_the_rule_leaves_each_bound_on_its_own():
    """A store held on its lower bound that fills is released; a store on both of its bounds (lower
    and upper equal) that fills leaves its lower bound and stays on its upper."""

    def nets(low, high, watched):
        return np.array([1.0, 1.0])

    low, high = surfaces.held_flags([True, True], [False, True], nets, str)
    assert low.tolist() == [False, False] and high.tolist() == [False, True]


def test_the_rule_stops_where_a_released_store_moves_back_past_its_bound():
    """Held, the store fills; free, it empties: no rates hold just after the instant."""

    def nets(low, high, watched):
        return np.array([1e-6 if low[0] else -1.0])

    with pytest.raises(SimulationError) as stopped:
        surfaces.held_flags([True], [False], nets, lambda i: 's')
    assert stopped.value.kind == 'chattering' and str(stopped.value) == surfaces.no_rates('s', True)


def test_the_rule_releases_until_the_flags_stay():
    """Releasing one store can move another off its bound: the rule releases it too, and the rates
    are read again each time."""
    reads = []

    def nets(low, high, watched):
        reads.append((low.tolist(), high.tolist()))
        return np.array([1.0, 1.0 if not low[0] else -1.0])

    low, high = surfaces.held_flags([True, True], [False, False], nets, str)
    assert low.tolist() == [False, False] and high.tolist() == [False, False]
    assert reads == [
        ([True, True], [False, False]),
        ([False, True], [False, False]),
        ([False, False], [False, False]),
    ]
