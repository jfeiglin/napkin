"""A store on a bound is released by one rule in every method (`napkin/engine/departure.py`, `settle`).

The rule (docs/design/decisions.md, change 10): a store rests on a bound while its rates keep it
there; where its rates with it held move it off, it is free just after; where its rates with it free
move it back past the bound that it left, no rates hold just after the moment, and the run stops by
name. A net rate within the accuracy of the rates is no departure.

The model: a tank of 1 L that empties at 1 h, whose inflow and outflow are flows with legs. Local
sharing at the empty tank has a closed form (groups in supply order); the test takes it from the
general solver instead (`selection.select`), whose answers the rule must hold too. Its inflow reads a
moving clock (the sparse integrator) or nothing that moves (lines). Held at its lower bound, the tank
gives its outflow what comes in: 1 L/h of the 2 L/h that it asks.

The general solver holds each claim only to `selection.FEASIBLE` of its size. A wrapper of `select`
gives the outflow's served fraction short by a part `slack` of itself, as the solver may, after the
solver has measured its own answer, so that the slack is in no measured error:

- within the solver's accuracy (1e-10), the tank stays on its bound in both methods, and the
  departure that the rates cannot decide is a near-tie of the trace;
- beyond it (1e-6), the tank held fills, so it is released; free, its outflow takes 2 L/h and empties
  it back past its bound. Both methods stop by name at 1 h, and neither lets the tank fall below its
  bound. (The sparse integrator had its own copy of the rule, without the second part: it released
  the tank and let it fall at 1 L/h for the rest of the run.)
"""

from __future__ import annotations

import numpy as np
import pytest

from napkin.engine import departure
from napkin.engine.errors import SimulationError
from napkin.engine.timeline import Plan, Run, network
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
    """The general solver, giving each served fraction inside its bounds short by `slack` of itself
    after the solver has measured its answer. Gives the number of such fractions of each call."""
    monkeypatch.setattr(network.Instant, '_groups', lambda self, part: None)  # the general solver
    real = network.select
    calls = []

    def select(rows, lower, upper, tiers, prefs, target, units=None, own_scales=1.0, measure=None):
        found = real(rows, lower, upper, tiers, prefs, target, units, own_scales, measure)
        lower, upper, target = (np.asarray(x, dtype=float) for x in (lower, upper, target))
        inside = (found != 0) & (found != lower) & (found != upper) & (found != target)
        calls.append(int(inside.sum()))
        found = found.copy()
        found[inside] *= 1 - slack
        return found

    monkeypatch.setattr(network, 'select', select)
    return calls


def ran(moving):
    live = Run(Plan.of(tank(moving), Configuration(Request(HORIZON))))
    return live, live.run()


@pytest.mark.parametrize('moving, method', CASES)
def test_slack_within_the_solvers_accuracy_keeps_the_empty_tank_on_its_bound(monkeypatch, moving, method):
    calls = with_slack(monkeypatch, 1e-10)
    live, record = ran(moving)
    assert live.ways.sets[live.ways.set_of['tank.water']][0].way == method
    assert record.failure is None
    assert any(calls), 'the general solver gave the outflow a fraction inside its bounds'
    water = record.history(Key('tank', ('water',)))
    for at in (1.5, 2, 3, HORIZON):
        assert abs(water.at(at)) <= 1e-9, (at, water.at(at))
    # 2 L/h until the tank is empty at 1 h, then the 1 L/h that comes in.
    assert record.history(Key('tank', ('used',))).at(HORIZON) == pytest.approx(5, rel=1e-8)
    ties = [entry for entry in record.trace if entry.kind == 'settle' and entry.part == 'tank.water']
    assert ties and all(entry.detail('departure') is not None for entry in ties)


@pytest.mark.parametrize('moving, method', CASES)
def test_a_tank_that_held_fills_and_free_empties_past_its_bound_stops_by_name(monkeypatch, moving, method):
    with_slack(monkeypatch, 1e-6)
    _, record = ran(moving)
    assert record.failure is not None
    message = record.failure.detail('message')
    assert message.startswith('tank.water: local sharing has no rates that hold just after the moment'), (
        message
    )
    assert 'held at its lower bound' in message and 'switch back and forth at its bound' in message
    assert record.failure.t == pytest.approx(1.0, abs=1e-6)
    water = record.history(Key('tank', ('water',)))
    assert water.at(record.failure.t) >= -1e-9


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
