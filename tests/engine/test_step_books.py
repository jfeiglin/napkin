"""The books of a step of the sparse integrator hold its change (`CollocationRates.settle`,
`loop.accept_step`).

A step of Radau books the amount of each leg from the rates at its three nodes, and the record draws
each flow through the same rates (`record.collocated`). Newton's iteration samples the rates at the
stage values before its last correction, which the state takes, so after a long correction the books
of a step can miss its change of the stores by far more than the tolerance of the iteration. The
books of each accepted step hold its change to that tolerance, in the iteration's own norm: the step
reads the rates of the stage values that it accepted where Newton's samples miss, and where those
still miss, the loop takes the step again from those stage values, and then half as long. A step that
an event ends inside the solver's step, and past the event of which a leg stops, is taken again to the
event, so that its books read no state past it.

The oracles: the change of each store in the step's solution, the tolerance and the norm of Newton's
iteration (`scipy_adapter`), and a stiff chain whose books miss by up to 4e6 times that tolerance with
the rates of Newton's last iteration.
"""

import math
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest
from scipy.integrate import Radau

from napkin.engine import read, run
from napkin.engine.continuous import loop
from napkin.engine.continuous.scipy_adapter import C, newton_norm, newton_tolerance
from napkin.engine.continuous.transfers import CollocationRates, radau_amount
from napkin.engine.failures import SimulationError
from napkin.engine.numerics import SUM_ROUNDOFF
from napkin.model.compile import compile_text

# A chain of two stores: a slow drain of the first into the second, and a fast drain of the second that
# grows with its square, from the level of the second where the two drains are equal. Its first step
# starts cold (Newton's iteration from zero change) and long.
INCIDENCE = np.array([[-1.0, 0.0], [1.0, -1.0]])
SLOW, FAST, SQUARE = 1e-2, 1e3, 1e4
EQUAL = (-FAST + (FAST**2 + 4 * SQUARE * SLOW) ** 0.5) / (2 * SQUARE)  # SQUARE b² + FAST b = SLOW


def legs(t, y):
    return np.array([SLOW * y[0], SQUARE * y[1] ** 2 + FAST * y[1]])


def missed(change, amounts):
    """What the books of each store miss of its change, beyond the roundoff of the sum (`Sparse._missed`)."""
    found = change - INCIDENCE @ amounts
    roundoff = SUM_ROUNDOFF * (np.abs(change) + np.abs(INCIDENCE) @ np.abs(amounts))
    return np.sign(found) * np.maximum(np.abs(found) - roundoff, 0.0)


def counter():
    return SimpleNamespace(brief=0, brief_from=None, last_step=None)


def chain(settles):
    """What the books of each step of the chain to 500 h, from a first step of 50 h, miss of its change,
    over Newton's tolerance, in Newton's norm. The record draws each flow through the rates that the
    books read (`record.collocated` reads the samples of the step)."""
    latest = []

    def field(t, y):
        latest[:] = [legs(t, y)]
        return INCIDENCE @ latest[0]

    start = np.array([1.0, EQUAL])
    solver = Radau(field, 0.0, start, 500.0, rtol=1e-9, atol=1e-12, first_step=50.0)
    capture = CollocationRates(
        solver,
        lambda: latest[0],
        (0.0, legs(0.0, start)),
        again=legs if settles else None,
        missed=missed if settles else None,
    )
    misses = []
    while solver.status == 'running':
        step, _ = loop.accept_step(
            solver,
            [],
            guard=None,
            counter=counter(),
            crossing=1e-8,
            failed=None,
            first=-math.inf,
            capture=capture,
        )
        dense = step.solution
        for drawn, booked in zip(dense.samples[1:], dense.leg_rates, strict=True):
            np.testing.assert_array_equal(drawn, booked)
        books = missed(dense.Q.sum(axis=1), radau_amount(dense, dense.t, None))
        misses.append(newton_norm(solver, dense.y_old, books) / newton_tolerance(solver))
    return np.array(misses)


def test_each_step_books_the_rates_of_the_state_that_it_accepts():
    """With the rates that Newton's last iteration sampled, the books of the chain miss the change of
    nearly every step by more than Newton's tolerance, the first by millions of times. With the rates
    of the accepted stage values, the books of each step, and the rates that the record draws, hold it:
    by construction, as `accept_step` takes again any step that still misses."""
    plain = chain(settles=False)
    assert (plain > 1).mean() > 0.9 and plain[0] > 1e6
    assert chain(settles=True).max() <= 1


class Missing:
    """A capture whose books miss the change of its first `count` attempts, with the length and the
    solution of each attempt that the loop gives it."""

    def __init__(self, count):
        self.count, self.lengths, self.solutions = count, [], []

    def settle(self, solver, step):
        self.lengths.append(step.h)
        self.solutions.append(step)
        self.count -= 1
        return self.count < 0

    def finish(self, step):
        pass


def test_a_step_whose_books_miss_is_taken_again_from_its_stage_values_and_then_half_as_long():
    """Books that miss after the read of the stage values: the loop takes the step again at its length,
    with Newton's iteration from the stage values that it accepted (its first evaluations are at the
    solution of the attempt before at the nodes), and where that misses too, half as long."""
    evaluations = []

    def field(t, y):
        evaluations.append((t, np.array(y, dtype=float)))
        return np.array([-y[0] * (1.0 + y[0])])

    solver = Radau(field, 0.0, [1.0], 10.0, rtol=1e-9, atol=1e-12, first_step=0.01)
    capture = Missing(2)
    marks = []
    settle = capture.settle

    def marked(solver, step):
        marks.append(len(evaluations))
        return settle(solver, step)

    capture.settle = marked
    step, _ = loop.accept_step(
        solver,
        [],
        guard=None,
        counter=counter(),
        crossing=1e-8,
        failed=None,
        first=-math.inf,
        capture=capture,
    )
    first, again, half = capture.lengths
    assert again == first and half == pytest.approx(first / 2, rel=1e-15)
    assert step.start == 0.0 and step.end == pytest.approx(half, rel=1e-15)
    attempt = capture.solutions[0]
    for (t, y), node in zip(evaluations[marks[0] : marks[0] + 3], attempt.t_old + attempt.h * C, strict=True):
        assert t == node
        np.testing.assert_allclose(y, attempt(node), rtol=1e-13, atol=1e-15)


class Checks:
    """A step cap that uses each step, and the steps that it checks."""

    def __init__(self):
        self.limit = SimpleNamespace(allowed=math.inf)
        self.checked = []

    def used(self, solution, start, end):
        self.checked.append((start, end))
        return True


def test_the_cap_checks_the_step_once_its_books_hold():
    """The step cap checks a step once its books hold, so its limit counts each step once: not the
    attempt whose books missed, and the step taken again for them once."""
    solver = Radau(lambda t, y: -y, 0.0, [1.0], 10.0, rtol=1e-9, atol=1e-12, first_step=0.01)
    capture, cap = Missing(1), Checks()
    step, _ = loop.accept_step(
        solver,
        [],
        guard=None,
        counter=counter(),
        crossing=1e-8,
        failed=None,
        first=-math.inf,
        cap=cap,
        capture=capture,
    )
    assert len(capture.lengths) == 2
    assert cap.checked == [(step.start, step.end)]


def test_books_that_miss_in_a_step_no_longer_than_the_crossing_stop_the_run():
    """Books that miss at each length: the loop halves the step to the crossing, each length taken
    twice, and then stops the run at the start of the step with the kind `integration_failed`."""
    solver = Radau(lambda t, y: -y, 0.0, [1.0], 10.0, rtol=1e-9, atol=1e-12, first_step=0.01)
    solver.step()
    capture = Missing(math.inf)
    with pytest.raises(SimulationError) as stopped:
        loop.accept_step(
            solver,
            [],
            guard=None,
            counter=counter(),
            crossing=0.003,
            failed=None,
            first=-math.inf,
            capture=capture,
        )
    assert stopped.value.kind == 'integration_failed'
    lengths = capture.lengths
    assert len(lengths) % 2 == 0 and lengths[-1] <= 0.003 < lengths[-3]
    for k in range(0, len(lengths) - 2, 2):
        assert lengths[k] == lengths[k + 1] and lengths[k + 2] == pytest.approx(lengths[k] / 2, rel=1e-15)


@pytest.mark.parametrize('stops', [True, False], ids=['a leg stops past the event', 'no leg stops'])
def test_a_step_whose_nodes_past_its_event_read_another_field_is_taken_again_to_the_event(stops):
    """The level falls by 1 an hour from 1 through two legs, and the solver's first step is 5 h long: a
    watch puts an event at 1 h, inside it. The run keeps the step only to the event. Where the second
    leg stops after the event (its rate is zero at the nodes past it, as a request below zero that
    counts as zero there), the loop takes the step again from its start to the event: the pending
    step, its dense solution and its samples end there, and the solver goes on from the event toward
    the bound of its interval. Where no leg stops, the nodes past the event read the field before it,
    and the loop keeps the step as it is."""
    times, latest = [], []

    def field(t, y):
        times.append(t)
        latest[:] = [np.array([0.5, 0.0 if stops and t > 1.0 else 0.5])]
        return np.array([-1.0])

    def clock(solution, start, end, y):
        if start < 1.0 <= end:
            yield 1.0, 'clock', 'time'

    prefixes = []

    def breaches(solution, start, end, y):
        # Both tries must check the incoming arm up to the contact, including
        # when the contact is exactly the endpoint of the retried step.
        prefixes.append((solution.t, end, y))
        return ()

    solver = Radau(field, 0.0, [1.0], 10.0, rtol=1e-9, atol=1e-12, first_step=5.0)
    capture = CollocationRates(solver, lambda: latest[0], (0.0, np.array([0.5, 0.5])))
    step, events = loop.accept_step(
        solver,
        [clock],
        breaches=breaches,
        guard=None,
        counter=counter(),
        crossing=1e-8,
        failed=None,
        first=-math.inf,
        capture=capture,
    )
    assert prefixes == [(5.0, 1.0, None)] + ([(1.0, 1.0, None)] if stops else [])
    assert events == [(1.0, 'clock', 'time')]
    assert (step.start, step.end, step.ended) == (0.0, 1.0, True)
    np.testing.assert_allclose(step.y, [0.0], atol=1e-15)
    assert max(times) == 5.0
    end = 1.0 if stops else 5.0
    assert (step.solution.t_old, step.solution.t) == (0.0, end)
    assert (solver.t, solver.t_bound, solver.status) == (end, 10.0, 'running')
    np.testing.assert_array_equal(step.solution.leg_rates, [[0.5, 0.5]] * 3)


TANKS = """scenario "Two bounded tanks"
    horizon 4 h
yard:
    a: L = 0.75634765625 L in [0 L,]
    b: L = 6.49365234375 L in [0 L,]
    flow pipe: this.a <-> this.b
        request = formula(-6.5 L/h + (3.25 L/h/h) * t)
"""


def test_a_bound_that_only_the_state_accepted_at_the_end_of_a_step_passes_is_met_there():
    """The pipe moves `6.5 - 3.25 t` an hour from b to a, so b, at its zero at 1.9375 h, stays there
    until the request turns at 2 h, and then fills by `1.625 (t - 2)²`. The zero is inside a long step
    past which the pipe stops, so the run takes the step again to the zero (`loop.accept_step`). The
    step taken again ends there with its dense solution just inside the bound and the state that the
    solver accepted just past it, by their roundoff: the watch reads that state, and meets the bound
    at the end of the step. Where it read only the dense solution, the next step started past the
    bound, met b only past its band, and the contact there missed the bound (`contact_residue`;
    tests/engine/test_port_invariance.py, seeds 24 and 200)."""
    model = compile_text(TANKS, {'L': {'volume': 1}, 'h': {'time': 1}})
    record = run(model.program, model.configuration)
    assert record.failure is None and record.end == 4
    times = [1.0, 1.9, 1.95, 1.99, 2.5, 4.0]
    a, b = read(record, model.program, ['yard.a', 'yard.b'], times)
    moved = [_moved(t) for t in times]
    assert a.values == pytest.approx([0.75634765625 + each for each in moved], rel=0, abs=1e-7)
    assert b.values == pytest.approx([6.49365234375 - each for each in moved], rel=0, abs=1e-7)


def _moved(t):
    """What the pipe of `TANKS` has moved from b to a at t: `6.5 t - 1.625 t²` up to the zero of b at
    1.9375 h, all of b to 2 h, and less `1.625 (t - 2)²` after."""
    if t < 1.9375:
        return 6.5 * t - 1.625 * t * t
    return 6.49365234375 - 1.625 * max(t - 2, 0) ** 2


CHAIN = """scenario "A stiff chain"
    horizon 500 h
plant:
    a: L = 1 L
    b: L = 0 L
    flow pass: this.a -> this.b
        request = formula(0.01 / 1 h * this.a)
    flow drain: this.b -> SINK
        request = formula(10000 / 1 L / 1 h * this.b * this.b + 1000 / 1 h * this.b)
"""


def test_sparse_books_each_step_of_a_stiff_chain_to_newtons_tolerance(monkeypatch):
    """Sparse books the chain's steps from the rates of the state that each accepts: the books of each
    accepted step hold its change to Newton's tolerance, several steps read their rates again, and the
    residue of each stock is no more than that allows: for each step, √n times the tolerance of its
    scale (n stores), and the roundoff of the sum of its books."""
    misses, again, allowed, solvers = [], [], {}, []
    settle, finish = CollocationRates.settle, CollocationRates.finish

    def settled(self, solver, step):
        solvers.append(solver)  # the solver of the step that `finish` takes next
        found = self.again

        def reading(t, y):
            again.append(t)
            return found(t, y)

        self.again = reading
        try:
            return settle(self, solver, step)
        finally:
            self.again = found

    def finished(self, step):
        finish(self, step)
        solver, way = solvers[-1], self.missed.__self__  # the Sparse way whose books these are
        tolerance = newton_tolerance(solver)
        change, amounts = step.Q.sum(axis=1), radau_amount(step, step.t, None)
        misses.append(newton_norm(solver, step.y_old, self.missed(change, amounts)) / tolerance)
        scale = solver.atol + solver.rtol * np.abs(step.y_old)
        bounds = len(change) ** 0.5 * tolerance * scale
        bounds += SUM_ROUNDOFF * (np.abs(change) + way.traffic @ np.abs(amounts))
        for name, bound in zip(way.stores, bounds.tolist(), strict=True):
            allowed[name] = allowed.get(name, 0.0) + bound

    monkeypatch.setattr(CollocationRates, 'settle', settled)
    monkeypatch.setattr(CollocationRates, 'finish', finished)
    model = compile_text(CHAIN, {'L': {'volume': 1}, 'h': {'time': 1}})
    record = run(model.program, replace(model.configuration, method='sparse'))
    assert record.failure is None and record.end == 500
    assert max(misses) <= 1 and len(again) >= 10
    assert set(allowed) == {'plant.a', 'plant.b'}
    for name, residue in record.manifest.residues:
        assert abs(residue) <= allowed[name]


def test_a_failed_interior_cap_probe_retries_the_step():
    class Trial(Checks):
        def used(self, solution, start, end):
            super().used(solution, start, end)
            if end > 0.5:
                raise SimulationError('unavailable setting on a trial', kind='bad_setting')
            return True

    solver = Radau(lambda t, y: np.ones(1), 0.0, [0.0], 1.0, first_step=1.0)
    cap = Trial()
    step, _ = loop.accept_step(
        solver, [], guard=None, counter=counter(), crossing=1e-8, failed=None, first=-math.inf, cap=cap
    )
    assert cap.checked == [(0, 1), (0, 0.5)]
    assert step.end == 0.5


def test_a_clock_turn_on_a_grid_read_is_checked_once_in_order():
    turns = (0.1, 0.5, 1, 1.75, 2.5)
    assert tuple(loop.reads(0.5, 2.5, 1, turns)) == (0.5, 1, 1.75, 2, 2.5)
