"""The reads of the step cap inside a long step (`loop.Cap`, `Sparse._read_field`,
`MovingDeclared._read_field`).

A step of the solver that is longer than the step cap is used only where the field at each half
interval of the cap agrees with the step (`loop.Cap.used`). Each of these reads read the whole field.
Where no setting moves in the step, each read asks the same and gets the same answer, and a later
read evaluated no setting already: it copied the values of the settings that the first read kept
(`Vector.steady`), made what the connections ask from them (`Sparse.asked`), and took the last
answer of the network and the last net change again by a comparison of their bytes
(`Sparse._answer`, `Sparse._net`). The set now keeps the answer of the first read of such a step. A
later read counts as an evaluation, and leaves what a read leaves (the instant, the notes of the
sharing, the last rates, the sample of the read), with no call of `Sparse.asked`.

A declared solver whose problem moves asked its problem at each read, and got the answer of the
solver for it. Where the problem reads nothing that moves in the step (no time, no value of another
set, and no store of its own set that moves in the step), each read asks the same problem at the same
flags. The set now keeps the field of the first read of such a step; a later read counts as an
evaluation and leaves the former as a read leaves it.

The run with the kept reads and the run that makes each read again and compares
(`failures.FAST_PATHS_CHECKED`) give the same record, the same count of evaluations, the same times
of the reads and the same checkpoint.
"""

from dataclasses import replace

import pytest

from napkin.engine import failures
from napkin.engine.continuous import loop
from napkin.engine.timeline import Plan, Run, dumps
from napkin.engine.timeline.declared import MovingDeclared
from napkin.engine.timeline.plan import MOVING_DECLARED
from napkin.engine.timeline.sparse import Sparse
from napkin.model.compile import compile_text
from napkin.program.build import (
    SINK,
    SOURCE,
    Builder,
    after,
    assign,
    constraint,
    event,
    flow,
    formula,
    given,
    local,
    maximize,
    named,
    q,
    solve_for,
    solver,
    start,
    this,
    value,
)
from napkin.program.checkpoint import Breakpoint, Checkpoint
from napkin.program.config import Configuration, Request
from tests.engine.band_timing import changes_between
from tests.engine.resume_parity import first_difference

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}
# No setting reads a store: each rate holds through a step.
STEADY = """scenario "Constant rates"
    horizon 48 h
yard:
    a: L = 100 L in [0,]
    b: L = 0 L in [0,]
    seen: L = 0 L
    flow ab: this.a -> this.b
        request = 1 L/h
    flow out: this.b -> SINK
        request = 0.5 L/h
    pause = event():
        when t >= 30 h:
            this.pause.start()
        after 0 h:
            this.seen = this.b
"""
# The request of `out` reads the store `b`, which moves in each step.
MOVING = STEADY.replace('request = 0.5 L/h', 'request = formula(0.5 L/h + this.b / (4000 h))')


def machine(text, *breakpoints):
    model = compile_text(text, UNITS)
    return Run(Plan.of(model.program, replace(model.configuration, method='sparse')), breakpoints)


@pytest.fixture
def steps(monkeypatch):
    """One entry for each step that the cap tests in the runs that follow: how many times the cap
    read the field in it (`reads`), how many times the set called `Sparse.asked` for these reads
    (`asked`), and the times of the reads that the step kept (`times`)."""
    found, inside = [], [False]
    used, departure, asked, arrival = loop.Cap.used, loop.departure, Sparse.asked, Sparse._arrival

    def counted_used(self, solution, start, end):
        found.append({'reads': 0, 'asked': 0, 'times': None})
        inside[0] = True
        try:
            return used(self, solution, start, end)
        finally:
            inside[0] = False

    def counted_departure(*args, **kwargs):
        found[-1]['reads'] += 1
        return departure(*args, **kwargs)

    def counted_asked(self, *args, **kwargs):
        if inside[0]:
            found[-1]['asked'] += 1
        return asked(self, *args, **kwargs)

    def kept_arrival(self, solution, start, until, reads):
        if found:
            found[-1]['times'] = sorted(reads)
        return arrival(self, solution, start, until, reads)

    monkeypatch.setattr(loop.Cap, 'used', counted_used)
    monkeypatch.setattr(loop, 'departure', counted_departure)
    monkeypatch.setattr(Sparse, 'asked', counted_asked)
    monkeypatch.setattr(Sparse, '_arrival', kept_arrival)
    return found


def test_a_step_whose_settings_hold_asks_them_at_one_read(steps):
    record = machine(STEADY).run()
    assert record.failure is None
    read = [step for step in steps if step['reads']]
    assert max(step['reads'] for step in read) > 10
    assert [step['asked'] for step in read] == [1] * len(read)
    # Each read left its sample for the step.
    assert all(len(step['times']) == step['reads'] for step in read if step['times'] is not None)


def test_a_step_with_a_setting_that_moves_asks_at_each_read(steps):
    record = machine(MOVING).run()
    assert record.failure is None
    read = [step for step in steps if step['reads']]
    assert max(step['reads'] for step in read) > 1
    assert [step['asked'] for step in read] == [step['reads'] for step in read]


def test_the_kept_reads_and_the_reads_made_again_give_one_run(steps, monkeypatch):
    # The band of `t >= 30 h` lasts longer than the crossing tolerance: the pause is where t enters it.
    earliest, latest = changes_between(30, 1, Configuration(Request(48)).numerics)

    def outcome():
        del steps[:]
        live = machine(STEADY, Breakpoint('yard.pause.step[0]'))
        stop = live.run()
        assert isinstance(stop, Checkpoint) and earliest <= stop.stop.t <= latest
        (way,) = {live.ways.instance_of(name) for name in ('yard.a', 'yard.b')}
        saved, evaluations = dumps(stop), way.evaluations
        record = live.resume()
        assert record.failure is None
        (way,) = {live.ways.instance_of(name) for name in ('yard.a', 'yard.b')}
        return record, saved, evaluations, way.evaluations, [(s['reads'], s['times']) for s in steps]

    kept = outcome()
    monkeypatch.setattr(failures, 'FAST_PATHS_CHECKED', True, raising=False)
    again = outcome()
    assert first_difference(kept[0], again[0]) is None
    assert kept[1:] == again[1:]
    assert kept[2] > 0


# ---- a declared solver whose problem moves ------------------------------------------------------------


def draining(water):
    """A tank that a solver drains at a request of 2 L/h and 1 L/h more for each litre in the tank, at
    most 3 L/h, while 1 L/h arrives: the problem reads the tank, so it moves (`MovingDeclared`). From
    50 L, the tank falls by 2 L/h in each step to its lower bound at 25 h; from there, and from empty,
    it stays at the bound, what arrives leaves, and the problem is the same at each time of a step.
    An event notes the tank at 30 h."""
    b = Builder(UNITS)
    tank = named('tank')
    b.entity(
        'tank',
        value('water', 'L', water, lower=0),
        value('seen', 'L', -1),
        flow('fill', SOURCE, this.water, request=q(1, 'L/h')),
        flow('drain', this.water, SINK, request=formula(q(2, 'L/h') + this.water / q(1, 'h'))),
        solver(
            'share',
            given('out', tank.drain),
            solve_for(local.out.actual_rate),
            constraint(local.out.actual_rate <= q(3, 'L/h')),
            maximize(local.out.actual_rate),
        ),
        event('note', after(q(30, 'h'), assign(this.seen, this.water))),
    )
    b.setup(start(tank.note))
    return Plan.of(b.finish(), Configuration(Request(48)))


@pytest.fixture
def solved(monkeypatch):
    """One entry for each step that the cap tests in the runs that follow: its start, how many times
    the cap read the field in it (`reads`), and how many times a moving declared solver asked its
    problem at a trial state for these reads (`asked`)."""
    found, inside = [], [False]
    used, departure, trial = loop.Cap.used, loop.departure, MovingDeclared._trial

    def counted_used(self, solution, start, end):
        found.append({'start': start, 'reads': 0, 'asked': 0})
        inside[0] = True
        try:
            return used(self, solution, start, end)
        finally:
            inside[0] = False

    def counted_departure(*args, **kwargs):
        found[-1]['reads'] += 1
        return departure(*args, **kwargs)

    def counted_trial(self, *args, **kwargs):
        if inside[0]:
            found[-1]['asked'] += 1
        return trial(self, *args, **kwargs)

    monkeypatch.setattr(loop.Cap, 'used', counted_used)
    monkeypatch.setattr(loop, 'departure', counted_departure)
    monkeypatch.setattr(MovingDeclared, '_trial', counted_trial)
    return found


def test_a_step_whose_problem_reads_nothing_that_moves_asks_it_at_one_read(solved):
    live = Run(draining(0))
    record = live.run()
    assert record.failure is None and live.ways.instance_of('tank.water').method == MOVING_DECLARED
    read = [step for step in solved if step['reads']]
    assert max(step['reads'] for step in read) > 10
    assert [step['asked'] for step in read] == [1] * len(read)


def test_a_step_in_which_the_tank_that_the_problem_reads_moves_asks_at_each_read(solved):
    live = Run(draining(50))
    assert live.run().failure is None
    moving = [step for step in solved if step['reads'] and step['start'] < 25]
    still = [step for step in solved if step['reads'] and step['start'] >= 25]
    assert moving and still
    assert max(step['reads'] for step in moving) > 1
    assert [step['asked'] for step in moving] == [step['reads'] for step in moving]
    assert [step['asked'] for step in still] == [1] * len(still)


@pytest.mark.parametrize('water', [0, 50])
def test_the_kept_reads_of_a_solver_and_the_reads_made_again_give_one_run(water, solved, monkeypatch):
    def outcome():
        del solved[:]
        live = Run(draining(water), [Breakpoint('tank.note.step[0]')])
        stop = live.run()
        assert isinstance(stop, Checkpoint) and stop.stop.t == 30
        saved, evaluations = dumps(stop), live.ways.instance_of('tank.water').evaluations
        record = live.resume()
        assert record.failure is None
        way = live.ways.instance_of('tank.water')
        return record, saved, evaluations, way.evaluations, [step['reads'] for step in solved]

    kept = outcome()
    monkeypatch.setattr(failures, 'FAST_PATHS_CHECKED', True, raising=False)
    again = outcome()
    assert first_difference(kept[0], again[0]) is None
    assert kept[1:] == again[1:]
    assert kept[2] > 0
