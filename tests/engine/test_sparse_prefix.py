"""A moment can observe part of an accepted Radau step more than once."""

from dataclasses import replace

import numpy as np
import pytest
from numpy.polynomial import chebyshev
from scipy.integrate._ivp.radau import C

from napkin.engine.continuous.transfers import radau_amount
from napkin.engine.failures import SimulationError
from napkin.engine.field import at_start
from napkin.engine.timeline import Plan, Run
from napkin.engine.timeline.record import collocated
from napkin.engine.timeline.sparse import Sparse
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint, dumps, loads
from tests.engine.resume_parity import assert_resume_parity


def on_sparse(model):
    """A compiled model whose run uses the sparse integrator (`Configuration.method`)."""
    return replace(model, configuration=replace(model.configuration, method='sparse'))


@pytest.fixture
def model():
    return on_sparse(
        compile_text(
            """scenario "Two metered pipes"
    horizon 2 h
tank:
    water: L = 10 L
    flow fill: SOURCE -> this.water
        request = formula(1 L/h + t * 1 L/h/h)
    flow drain: this.water -> SINK
        request = formula(0.5 L/h + t * 0.25 L/h/h)
    tick = event():
        after 1 h:
            this.pause.start()
    pause = event():
        after 0 h
tank.tick.start()
""",
            {'L': {'volume': 1}, 'h': {'time': 1}},
        )
    )


def test_ordinary_observations_book_transfers_without_fitting_a_pending_step(model, monkeypatch):
    run = Run(Plan.of(model.program, model.configuration))
    at_start(run)
    way = run.ways.instance_of('tank.water')
    assert isinstance(way, Sparse)
    way.last_step = 1
    end = way.peek()
    solution = way.pending[2]
    first, second = end / 4, 3 * end / 4
    original_raw = {name: list(rows) for name, rows in run.recorder.pieces.items()}
    fits = []
    fit = way._record

    def count(solution, start, end):
        fits.append((start, end))
        yield from fit(solution, start, end)

    monkeypatch.setattr(way, '_record', count)
    for t in (first, second):
        run.now = t
        for _ in range(2):
            way.observe(t)
            assert way.amounts.through == way.t == t
            for pipe, expected in [('tank.fill', t + t * t / 2), ('tank.drain', t / 2 + t * t / 8)]:
                assert float(way.transferred(pipe, t)) == pytest.approx(expected, rel=1e-12)
                assert float(way.amounts.numerical(way.leg_rows[pipe])) == pytest.approx(expected, rel=1e-12)
            assert way.recorded_through is None and run.recorder.pieces == original_raw
            assert way.pending[2] is solution and not fits
        assert way.incoming_level('tank.water', 0) == way.level_at('tank.water', 0) == 10
        assert way.level_at('tank.water', t) > 10

    for t in (first, second):
        view = run.recorder.projection()
        run.ways.project(view, t)
        (row,) = view.pieces['tank.water']
        assert row[0] == 0 and row[2].length == end
        assert way.recorded_through is None and run.recorder.pieces == original_raw
        assert fits == [(0, end)]
    way.step()
    assert way.amounts.through == way.recorded_through == end and way.pending is None
    assert run.recorder.pieces['tank.water'] == [row]
    assert fits == [(0, end)]


def test_second_round_checkpoint_keeps_the_surviving_prefix(model):
    config = model.configuration
    direct = Run(Plan.of(model.program, config)).run()
    live = Run(Plan.of(model.program, config), (Breakpoint('tank.pause.step[0]'),))
    stop = live.run()
    assert (stop.stop.t, stop.stop.round) == (1, 2)
    way = live.ways.instance_of('tank.water')
    assert isinstance(way, Sparse)
    assert way.pending[0] < stop.stop.t < way.pending[1] - live.plan.numerics.crossing
    assert way.amounts.through == way.t == stop.stop.t
    assert way.has_unrecorded(stop.stop.t)
    assert float(live.stock_balance('tank.water', stop.stop.t)) == pytest.approx(10.875)
    assert float(way.transferred('tank.fill', stop.stop.t)) == pytest.approx(1.5)
    assert float(way.transferred('tank.drain', stop.stop.t)) == pytest.approx(0.625)
    recovered = Run.restored(Plan.of(model.program, config), loads(dumps(stop)))
    restored = recovered.ways.instance_of('tank.water')
    assert restored.evaluations == way.evaluations
    assert restored.pending_evaluations == way.pending_evaluations == 0
    for record in (live.resume(), recovered.resume()):
        assert_resume_parity(model.program, config, direct, record)


def test_new_rate_evaluations_after_restore_use_the_remaining_allowance(model):
    def restore(config):
        live = Run(Plan.of(model.program, config), (Breakpoint('tank.pause.step[0]'),))
        stop = live.run()
        fresh = Run.restored(Plan.of(model.program, config), loads(dumps(stop)))
        paid = live.ways.instance_of('tank.water').evaluations
        assert fresh.ways.instance_of('tank.water').evaluations == paid
        return fresh, paid

    config = model.configuration
    reference, paid = restore(config)
    assert reference.resume().failure is None
    required = reference.ways.instance_of('tank.water').evaluations
    assert required > paid
    for limit in (required - 1, required):
        fresh, inherited = restore(replace(config, numerics=replace(config.numerics, max_evaluations=limit)))
        assert inherited == paid
        record = fresh.resume()
        if limit == required:
            assert record.failure is None and record.end == config.request.horizon
        else:
            assert record.failure.detail('message') == 'Numerical evaluation budget exceeded'


def test_failure_beyond_an_earlier_stop_waits_until_the_failed_interval(model, monkeypatch):
    field = Sparse.field
    failed_at = []

    def fail_after(self, t, y, *, allocation=False, watched=None):
        if t > 1.1:
            failed_at.append(t)
            raise ArithmeticError('past the permitted rate interval')
        return field(self, t, y, allocation=allocation, watched=watched)

    monkeypatch.setattr(Sparse, 'field', fail_after)
    live = Run(Plan.of(model.program, model.configuration), (Breakpoint('tank.pause.step[0]'),))
    stop = live.run()
    assert stop.stop.t == 1
    assert failed_at
    finished = live.resume()
    assert finished.failure is not None
    assert finished.end >= stop.stop.t
    assert 'past the permitted rate interval' in str(finished.failure)


def test_a_step_is_recorded_from_what_it_computed_without_reading_a_rate_again(model, monkeypatch):
    """A solver's step gives one piece of each value from its own samples: the record reads no rate,
    so a rate that could not be read again does not matter to it. A flow's piece opens at the rate at
    the step's start, passes through the rates at its nodes, and over the whole step moves what the
    books of the step hold."""
    run = Run(Plan.of(model.program, model.configuration))
    at_start(run)
    way = run.ways.instance_of('tank.water')
    way.last_step = 1
    end = way.peek()
    solution = way.pending[2]
    opening = way.values(0.0, solution(0.0))[0]

    def read_rate(t, y):
        raise SimulationError('the record read a rate', kind='internal')

    way.observe(end * 0.75)
    monkeypatch.setattr(way, 'values', read_rate)
    view = run.recorder.projection()
    way.record_through(end / 4, view)
    assert all(view.pieces[name][0][0] == 0 for name in ('tank.water', *way.recorded))
    assert way.recorded_through is None
    way.record_through(end)
    assert way.recorded_through == way.t == end * 0.75
    books = radau_amount(solution, solution.t, None)
    for k, name in enumerate(way.recorded):
        ((t, value, curve),) = run.recorder.pieces[name]
        assert t == 0 and value == opening[k] and curve.length == solution.h
        for node, sample in zip(C, solution.samples[1:], strict=True):
            assert value + curve.increase(node * solution.h) == pytest.approx(sample[1][k], rel=1e-13)
        integral = chebyshev.chebint(curve.coefficients)
        rise = (chebyshev.chebval(1.0, integral) - chebyshev.chebval(-1.0, integral)) * curve.length / 2
        moved = value * solution.h + rise - curve._start * solution.h
        assert moved == pytest.approx(books[k], rel=1e-13)  # a plain network: one connection a flow


def test_a_rate_that_jumps_at_the_start_of_a_step_follows_what_the_step_integrated():
    """A flow that begins to ask at a step's start has no served fraction there (0) and all of it
    just after: its piece is the quadratic through the nodes, which opens at what holds just after.
    A rate that moves smoothly opens at its start and passes through its nodes."""
    nodes = 2 * C - 1
    smooth = 1 + 0.3 * np.concatenate(([-1.0], nodes)) ** 3
    rows = np.array([[0.0, 1.0, 1.0, 1.0], smooth]).T
    (jumped,), (curved,) = collocated(5.0, 2.0, rows, [1e-10, 1e-10], jumps=True)
    assert jumped == (5.0, 1.0, 0.0)
    t, value, curve = curved
    assert (t, value) == (5.0, smooth[0])
    for x, expected in zip(nodes, smooth[1:], strict=True):
        assert value + curve.increase((x + 1) * 1.0) == pytest.approx(expected, rel=1e-14)


def _prepared_way(model, config=None):
    live = Run(Plan.of(model.program, config or model.configuration))
    at_start(live)
    way = live.ways.instance_of('tank.water')
    live.limit = 0.4
    way.last_step = 0.1
    assert way.peek() == 0.1
    way.step()
    return way


@pytest.mark.parametrize('keep_prefix', (False, True))
def test_a_speculative_step_is_charged_once_when_its_first_prefix_is_used(model, keep_prefix):
    way = _prepared_way(model)
    spent = way.evaluations
    assert way.peek() > way.run.limit
    assert way.evaluations == spent
    trial = way.pending_evaluations
    assert trial > 0
    if keep_prefix:
        way.observe(0.2)
        way.observe(0.3)
    way.cut(way.t)
    assert way.evaluations == spent + (trial if keep_prefix else 0)
    assert way.pending_evaluations == 0


@pytest.mark.parametrize('small_limit', (False, True))
def test_expensive_future_step_at_the_evaluation_limit_retries_only_the_required_prefix(small_limit):
    model = compile_text(
        """scenario "A pulse beyond the required interval"
    horizon 2 h
tank:
    water: L = 10 L
    flow fill: SOURCE -> this.water
        request = formula(1 L/h + t * 1 L/h/h + 2 L/h * exp(-((t - 0.8 h) / 0.03 h)**2))
    flow drain: this.water -> SINK
        request = formula(0.5 L/h + t * 0.25 L/h/h)
""",
        {'L': {'volume': 1}, 'h': {'time': 1}},
    )
    model = on_sparse(model)
    control = _prepared_way(model)
    spent = control.evaluations
    assert control.peek(control.run.limit) == control.run.limit
    required = control.evaluations - spent

    if small_limit:
        config = model.configuration
        config = replace(config, numerics=replace(config.numerics, max_evaluations=spent + required))
    else:
        config = model.configuration
    way = _prepared_way(model, config)
    limit = way.plan.numerics.max_evaluations
    if small_limit:
        assert way.evaluations + required == limit
    else:
        # Start a default-budget group on the same last few evaluations.
        way.evaluations = limit - required
    assert way.peek() == control.run.limit
    # The rejected trial reached the far side of the calendar. Its retry used
    # the same Radau state and transfer samples as the directly bounded control.
    assert not way.local_steps
    assert way.evaluations == limit
    assert (way.pending[2].Q == control.pending[2].Q).all()
    assert all(
        (a == b).all() for a, b in zip(way.pending[2].leg_rates, control.pending[2].leg_rates, strict=True)
    )
    way.step()
    assert way.evaluations == limit
    assert way.incoming_rates(way.t)('tank.fill') == pytest.approx(1.4)
    way.run.limit = way.plan.horizon
    with pytest.raises(SimulationError, match='evaluation budget exceeded'):
        way.peek()


def test_a_restored_run_keeps_local_steps_off_after_a_failed_trial(model, monkeypatch):
    """A failed trial past the calendar turns a group's local steps off for good. A checkpoint keeps
    that, so a restored run chooses its steps as the live run does."""
    failed, prepare = [], Sparse._prepare_step

    def fail_once(way, until):
        if until > way.run.limit and not failed:
            failed.append(until)
            raise SimulationError('a rate undefined past the calendar', kind='evaluation')
        return prepare(way, until)

    monkeypatch.setattr(Sparse, '_prepare_step', fail_once)
    live = Run(Plan.of(model.program, model.configuration), (Breakpoint('tank.pause.step[0]'),))
    stop = live.run()
    assert failed and not live.ways.instance_of('tank.water').local_steps
    restored = Run.restored(Plan.of(model.program, model.configuration), loads(dumps(stop)))
    assert not restored.ways.instance_of('tank.water').local_steps
    assert_resume_parity(model.program, model.configuration, live.resume(), restored.resume())
