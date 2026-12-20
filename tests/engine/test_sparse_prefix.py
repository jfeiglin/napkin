"""A moment books and records a step of Sparse, or a closed form of Component, through there. A step that
goes on past the band of the moment keeps the rest, and the next step starts a new solver at its end; any
other step ends at the moment, and the next step starts there from the state of the step. A way that a
checkpoint makes again holds the same step, so the run that resumes makes the same steps."""

from dataclasses import replace

import numpy as np
import pytest
from numpy.polynomial import chebyshev

from napkin.engine.continuous.scipy_adapter import C
from napkin.engine.continuous.transfers import radau_amount
from napkin.engine.failures import InternalFault
from napkin.engine.field import at_start
from napkin.engine.timeline import Plan, Run, dumps, loads
from napkin.engine.timeline.plan import COMPONENT, SPARSE
from napkin.engine.timeline.record import collocated
from napkin.engine.timeline.sparse import Sparse
from napkin.model.compile import compile_text
from napkin.program.build import (
    SINK,
    Builder,
    add,
    after,
    event,
    flow,
    formula,
    q,
    reset_when,
    sqrt,
    start,
    this,
    value,
    when,
)
from napkin.program.checkpoint import Breakpoint
from napkin.program.config import Configuration, Request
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


def test_an_observation_keeps_the_rest_of_the_step_and_books_and_records_it_once(model):
    run = Run(Plan.of(model.program, model.configuration))
    at_start(run)
    way = run.ways.instance_of('tank.water')
    assert way.method == 'sparse'
    way.last_step = 1
    way.make_next()  # a read makes no step: the run makes it between two moments (`Run.ahead`)
    end = way.peek()
    proposed = way.pending
    t = end / 4
    run.now = t
    way.observe(t)
    # The step goes on past t with no solver: its end, its state there and its dense output stay.
    kept = way.pending
    assert way.solver is None and kept.start == proposed.start and kept.end == end
    assert kept.y.tolist() == proposed.y.tolist()
    times = np.linspace(proposed.start, end, 7)
    assert kept.solution(times).tobytes() == proposed.solution(times).tobytes()
    assert way.amounts.through == way.t == way.recorded_through == t
    for pipe, expected in [('tank.fill', t + t * t / 2), ('tank.drain', t / 2 + t * t / 8)]:
        assert float(way.transferred(pipe, t)) == pytest.approx(expected, rel=1e-12)
        assert float(way.amounts.numerical(way.leg_rows[pipe])) == pytest.approx(expected, rel=1e-12)
    assert way.level_at('tank.water', t) == pytest.approx(10 + t / 2 + 3 * t * t / 8, rel=1e-12)
    pieces = {name: list(rows) for name, rows in run.recorder.pieces.items()}
    assert [row[0] for row in pieces['tank.water']] == [0]
    data = way.kept
    assert plain(data)
    way.observe(t)  # a second observation at the same time changes nothing
    assert run.recorder.pieces == pieces and way.amounts.through == way.t == t and way.kept == data
    # The next step starts a new solver at the end of the kept step, from the state of the step there.
    assert way.peek() == end
    way.step()
    way.make_next()
    assert way.peek() > end and way.pending.start == end and way.solver is not None


def plain(data):
    """Whether `data` is plain: None, a yes/no, a number, a text, or a tuple of plain data."""
    if isinstance(data, tuple):
        return all(map(plain, data))
    return data is None or type(data) in (bool, int, float, str)


UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}


def alarms_beside_a_pond(method=SPARSE, drain='root'):
    """A tank that drains from 100 L at 2 sqrt(water / 1 L) L/h holds (10 - t)^2 L: its alarms start at
    90 L and at 70 L, at 10 - sqrt(90) h and 10 - sqrt(70) h, and add one to `alarms`. A pond beside it
    drains from 50 L on its own: at sqrt(water / 1 L) L/h in long steps of its solver, or on Component at
    a tenth of its water each hour or at 1 L/h, in one closed form (an exponential, a line)."""
    requests = {
        'root': formula(sqrt(this.water / q(1, 'L')) * q(1, 'L/h')),
        'tenth': formula(this.water * q(0.1, '1/h')),
        'constant': q(1, 'L/h'),
    }
    b = Builder(UNITS)
    alarms = (
        event(
            name,
            when(this.water <= q(level, 'L'), start(getattr(this, name)), reset=reset_when(False)),
            after(q(0, 'h'), add(this.alarms, 1)),
        )
        for name, level in (('low', 90), ('lower', 70))
    )
    b.entity(
        'tank',
        value('water', 'L', 100, lower=0),
        value('alarms', '', 0),
        flow('drain', this.water, SINK, request=formula(sqrt(this.water / q(1, 'L')) * q(2, 'L/h'))),
        *alarms,
    )
    b.entity(
        'pond', value('water', 'L', 50, lower=0), flow('drain', this.water, SINK, request=requests[drain])
    )
    return b.finish(), Configuration(Request(3), method=method)


@pytest.mark.parametrize(
    ('method', 'drain', 'form'),
    [(SPARSE, 'root', 'radau'), (COMPONENT, 'tenth', 'exponential'), (COMPONENT, 'constant', 'affine')],
)
@pytest.mark.parametrize('alarm', ['low', 'lower'])
def test_a_moment_that_does_not_change_a_way_keeps_its_step_through_a_checkpoint(alarm, method, drain, form):
    """The alarms of the tank do not change the pond: its step, a step of its solver or a closed form,
    goes on through each of them with no solver (`Sparse.cut`), and the checkpoint at the stage of an
    alarm holds that step as plain data (`Sparse.kept`). The first alarm inside the step books and
    records the pond to its time; a later one leaves the pond as it stands (`Sparse.stands`). The run
    that resumes there, in place or from the checkpoint, gives the record of the run that did not stop,
    bit for bit."""
    program, configuration = alarms_beside_a_pond(method, drain)
    straight = Run(Plan.of(program, configuration)).run()
    live = Run(Plan.of(program, configuration), (Breakpoint(f'tank.{alarm}.step[0]'),))
    stop = live.run()
    way = live.ways.instance_of('pond.water')
    assert way.solver is None and way.pending.start < stop.stop.t < way.pending.end
    assert way.pending.start < way.amounts.through == way.t == way.recorded_through <= stop.stop.t
    assert way.stands(stop.stop.t) == (way.t < stop.stop.t)
    assert plain(way.kept) and dict(way.kept)['solution'][0] == form
    again = Run.restored(Plan.of(program, configuration), loads(dumps(stop)))
    assert again.ways.instance_of('pond.water').kept == way.kept
    for resumed in (live.resume(), again.resume()):
        assert_resume_parity(straight, resumed)
        assert resumed == straight


def test_a_checkpoint_at_the_second_round_of_a_moment_resumes_bit_for_bit(model):
    config = model.configuration
    direct = Run(Plan.of(model.program, config)).run()
    live = Run(Plan.of(model.program, config), (Breakpoint('tank.pause.step[0]'),))
    stop = live.run()
    assert (stop.stop.t, stop.stop.round) == (1, 2)
    way = live.ways.instance_of('tank.water')
    assert way.method == 'sparse'
    # The step ended at the moment (`Sparse.observe`): the books and the record hold it through there.
    assert way.amounts.through == way.t == stop.stop.t and not way.has_unrecorded(stop.stop.t)
    assert live.level('tank.water', stop.stop.t) == pytest.approx(10.875)
    assert float(way.transferred('tank.fill', stop.stop.t)) == pytest.approx(1.5)
    assert float(way.transferred('tank.drain', stop.stop.t)) == pytest.approx(0.625)
    recovered = Run.restored(Plan.of(model.program, config), loads(dumps(stop)))
    restored = recovered.ways.instance_of('tank.water')
    # The state of the step (`way.MovingTransfers`), from which the next solver starts.
    for name in ('t', 'last_step', 'evaluations', 'brief', 'brief_from'):
        assert getattr(restored, name) == getattr(way, name), name
    assert restored.y.tolist() == way.y.tolist()
    for record in (live.resume(), recovered.resume()):
        assert record == direct


@pytest.fixture
def curved():
    """The model whose drain follows the level of the tank: the solver takes steps of its own length,
    so the tank, which the pause leaves as it stands (`Sparse.stands`), steps again after the pause."""
    return on_sparse(
        compile_text(
            """scenario "Two metered pipes, one curved"
    horizon 2 h
tank:
    water: L = 10 L
    flow fill: SOURCE -> this.water
        request = formula(1 L/h + t * 1 L/h/h)
    flow drain: this.water -> SINK
        request = formula(this.water / 2 h)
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


def test_new_rate_evaluations_after_restore_use_the_remaining_allowance(curved):
    model = curved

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
            assert record.failure.detail('kind') == 'evaluation_budget'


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
    # A step can try past the moment of the stop, which leaves the tank as it stands (`Sparse.stands`):
    # an evaluation that fails there makes the step shorter (`loop._take`), and the run stops first.
    assert all(t > 1.1 for t in failed_at)
    finished = live.resume()
    assert failed_at and finished.failure is not None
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
    way.make_next()  # a read makes no step: the run makes it between two moments (`Run.ahead`)
    end = way.peek()
    solution = way.pending.solution
    opening = way.values(0.0, solution(0.0))[0]

    def read_rate(t, y):
        raise InternalFault('the record read a rate')

    way.commit_through(end * 0.75)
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
    (jumped,), (curved,) = collocated(5.0, 2.0, rows, jumps=[1e-10, 1e-10])
    assert jumped == (5.0, 1.0, 0.0)
    t, value, curve = curved
    assert (t, value) == (5.0, smooth[0])
    for x, expected in zip(nodes, smooth[1:], strict=True):
        assert value + curve.increase((x + 1) * 1.0) == pytest.approx(expected, rel=1e-14)
