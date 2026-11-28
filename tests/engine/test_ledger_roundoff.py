"""A decision must not turn on the last places of a ledger read.

A stock's accepted ledger balance and the trajectory of its numerical method agree to a few
units in the last place, and which way they differ depends on the platform's arithmetic (the
OpenBLAS kernel, Linux or macOS). Each case below once gave a different answer on Linux than on
macOS. Here every ledger read that a decision makes is moved two places each way
(`stocks.LEDGER_PROBE`), and each case must still give its specified answer. The generated
corpus applies the same probe (`test_port_invariance.py`, transformation `roundoff`). The same
holds for the trajectory that a gate reads at the end of a solver step.
"""

from dataclasses import replace

import pytest

from napkin.core import expr as nodes
from napkin.engine.timeline import Plan, Run, plan, stocks, triggers
from napkin.model.compile import compile_text
from napkin.program.config import Configuration, Request
from tests.engine import (
    test_clock_moments,
    test_declared_stock_faces,
    test_declared_switches,
    test_moving_reads,
    test_turning_values,
)


def declared_faces(monkeypatch, moving):
    connect = Plan.connect

    def use_declared(plan, *args, **kwargs):
        groups = connect(plan, *args, **kwargs)
        return [replace(group, moves=moving) if group.way == 'declared' else group for group in groups]

    monkeypatch.setattr(Plan, 'connect', use_declared)
    test_declared_stock_faces.test_a_declared_face_with_balanced_through_flow_keeps_its_stock(moving)


CASES = {
    'a turning sum fires once at each crossing': lambda _: (
        test_turning_values.test_a_weighted_sum_of_two_stores_that_turns_crosses_its_level()
    ),
    'an edit at a stop agrees with the reference': lambda _: (
        test_clock_moments.test_an_edit_at_a_stop_before_the_read_agrees_in_place_and_resumed(37)
    ),
    'a keyed rate switches at the exact crossing': lambda _: (
        test_moving_reads.test_a_rate_keyed_by_a_moving_store_steps_where_the_store_crosses_a_key(False)
    ),
    'a stepping capacity is integrated': lambda _: (
        test_declared_switches.test_a_moving_solver_drains_at_the_incoming_rate_until_the_tank_reaches_two_litres(
            'capacity', False, -0.5
        )
    ),
    'a residue at a capped face stays in its band': lambda patch: declared_faces(patch, True),
    'a capped held flow retains its physical balance': lambda patch: declared_faces(patch, False),
}


@pytest.mark.parametrize('units', [-2, 2])
@pytest.mark.parametrize('case', sorted(CASES))
def test_a_decision_does_not_turn_on_the_last_places_of_a_ledger_read(case, units, monkeypatch):
    monkeypatch.setattr(stocks, 'LEDGER_PROBE', units)
    CASES[case](monkeypatch)


BACKLOG = """scenario "A backlog that empties at a whole hour"
    horizon 20 h
office:
    waiting: L = 16 L in [0,] scale 100 L
    done: L = 0 L
    flow work: this.waiting -> this.done
        request = formula(min(2 L/h, (this.done + 1000 L) / 1 h))
    batch = event():
        until this.waiting <= 0 L
        after 8 h
office.batch.start()
"""


@pytest.mark.parametrize('residue', [-1e-14, 0.0, 1e-14])
def test_a_gate_on_a_stock_that_empties_opens_where_it_empties_whatever_the_sign_of_the_roundoff(
    residue, monkeypatch
):
    """A store drained from 16 L to 0 at 2 L/h on the solver empties at 8 h (its rate reads a store that
    moves, so its set runs on the solver's curve). At the end of the step the
    gate reads it as 0 and a roundoff, whose sign depends on the platform (the Mac and Linux once
    differed here, in the water model's support batches). Read with either sign, it reaches 0 where the
    solver finds it empty (8 h within roundoff): the gate opens there, not at the edge of its band
    5e-8 h before."""
    monkeypatch.setattr(plan, 'LIMIT', 0)  # the sparse integrator, not a component
    side = triggers.Triggers.side

    def read(self, node, t):
        found = side(self, node, t)
        if isinstance(node, nodes.Ref) and node.name == 'office.waiting' and abs(float(found)) < 1e-12:
            return float(found) + residue
        return found

    monkeypatch.setattr(triggers.Triggers, 'side', read)
    model = compile_text(BACKLOG, {'L': {'volume': 1}, 'h': {'time': 1}})
    record = Run(Plan.of(model.program, Configuration(Request(20)))).run()
    assert record.failure is None
    (release,) = [entry.t for entry in record.trace if entry.kind == 'release']
    (empty,) = [
        entry.t for entry in record.trace if entry.kind == 'contact' and entry.part == 'office.waiting'
    ]
    assert release == empty == pytest.approx(8.0, abs=1e-12)
