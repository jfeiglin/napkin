"""A way that has no step decides at one door, and a read of a way decides nothing.

A way of the sparse integrator (a component is one too) decides the start state of each segment: the
entries of its keyed reads, the flags of its bounds, the sides of its switches and the rests on them
(`Sparse._decide`). The trace has an entry for each rest and for each switch that repels. A way has no
step after a moment that ends its step, and after an event of its own. Before this package a read of
the way decided it there: a read of a rate (`rate_at`), of the drift of its stores (`drift`) or of a
level after its time (`level_at`), and the publication of a set that follows it. So the place of a
decision and of its entry depended on which read came first: the sample of the answers of a moment
that an event makes decided the supplier inside the publication of its follower, before the settling
built the supplier again; after an arrival, a supplier with no step decided at the first read of a
condition or of a stage, or else where the run made its next step. A stop at a stage of the moment
then gave another record than the run that did not stop. The time of such an entry was a number of
numpy where the decision read the time of a step.

Now a way decides at one door (`Sparse.decide`): where it starts (`Way.begin`); in each settling of a
moment, for each way that stays there and has no step, after the arrival is committed and before the
settling builds sets again (`Ways.decide`); where a checkpoint between two moments makes the ways
again (`saved.restore`); where the run makes its next step (`Ways.make_next`); and where the run ends
(`Sparse.finish`). A way that follows others asks them to decide first. A read finds the way decided,
and a read that would have to decide it is a fault of the engine (`InternalFault`). The sets whose
answers a read of a moment gives publish them after the first settling of a moment that an event makes
(`Ways.sample`), where every way stands decided. The time of each entry of the trace is a float
(`Recorder.entry`).

The cases: those of `tests/engine/test_reads_only_read.py` (the checkpoint tests and two more; a case
that fails is read to its failure), and six programs whose decision moved (`DECIDED`). A plant fills
at 3 L/h below a level and at nothing above it, and gives 1 L/h: it reaches the level and rests on it.
A pipe with no store copies its fill rate, and so follows the plant.
"""

from __future__ import annotations

from contextlib import suppress

import pytest

from napkin.core.errors import ExpressionError
from napkin.engine.failures import SimulationError
from napkin.engine.timeline import Plan, Run, dumps, loads, resume, saved
from napkin.engine.timeline import run as run_of
from napkin.engine.timeline.moment import Moment
from napkin.engine.timeline.sparse import Sparse
from napkin.program.build import (
    SINK,
    SOURCE,
    Builder,
    add,
    after,
    assign,
    constraint,
    event,
    flow,
    formula,
    given,
    ifelse,
    local,
    named,
    q,
    reset_when,
    solve_for,
    solver,
    start,
    this,
    value,
    when,
)
from napkin.program.canonical import value_bytes
from napkin.program.checkpoint import Breakpoint, Checkpoint
from napkin.program.config import Configuration, Request
from tests.engine.test_checkpoint_bytes import FAILURES
from tests.engine.test_checkpoints import UNITS
from tests.engine.test_reads_only_read import CASES as RUNS

# The failures of a run that a read can meet: a read takes them as the run does. A fault of the
# engine (`InternalFault`) is none of them.
MET = (SimulationError, ExpressionError, ArithmeticError)


def _plant(b, level, *more):
    """The plant, which rests on `level` from level/2 h, and the pipe that copies its fill rate."""
    rate = q(1, 'L/h')
    plant = b.entity(
        'plant',
        value('water', 'L', 0, lower=0),
        value('seen', 'L/h', 0),
        value('ticks', '', 0),
        flow(
            'fill',
            SOURCE,
            this.water,
            request=formula(ifelse(this.water < q(level, 'L'), 3 * rate, 0 * rate)),
        ),
        flow('use', this.water, SINK, request=rate),
        *more,
    )
    b.entity('pipe', flow('copy', SOURCE, SINK, request=formula(plant.fill.actual_rate), unit='L/h'))
    return plant


def met_by_its_event():
    """The plant meets 1.5 L at 0.75 h, an event of its instance, which the pipe reads: the event is
    a moment, which builds the plant and the pipe again."""
    b = Builder(UNITS)
    _plant(b, 1.5)
    return b.finish(), Configuration(Request(2))


def met_beside_a_solver():
    """The plant of `met_by_its_event`, beside a declared solver that moves: two tanks fill toward
    10 L under one limit of their two rates."""
    b = Builder(UNITS)
    tanks = [
        b.entity(
            f'tank{k}',
            value('water', 'L', 0, lower=0, upper=5 if k == 0 else None),
            flow(
                'fill',
                SOURCE,
                this.water,
                request=formula((q(10, 'L') - this.water) / q(1, 'h')),
                capacity=q(6, 'L/h'),
            ),
        )
        for k in range(2)
    ]
    rates = [getattr(local, f'f{k}').actual_rate for k in range(2)]
    b.entity(
        'provider',
        solver(
            'share',
            *[given(f'f{k}', tank.fill) for k, tank in enumerate(tanks)],
            *[solve_for(rate) for rate in rates],
            constraint(rates[0] + rates[1] <= q(8, 'L/h')),
        ),
    )
    _plant(b, 1.5)
    return b.finish(), Configuration(Request(1.5))


def _ticks(times, read):
    """An event whose stages come due at `times` (h), each adding one to the ticks of the plant; with
    `read`, a stage in the next round of each reads the rate of the pipe."""
    steps, at = [], 0
    for time in times:
        steps.append(after(q(time - at, 'h'), add(this.ticks, 1)))
        if read:
            steps.append(after(q(0, 'h'), assign(this.seen, named('pipe').copy.actual_rate)))
        at = time
    return event('tick', *steps)


def ticked(times=(0.5, 1, 1.5, 2.111110995, 2.5)):
    """The plant rests on 2 L from 1 h. The tick at 2.111110995 h is inside the band of the end of a
    step of the plant: the moment there ends the step, and the plant has none after its arrival."""
    b = Builder(UNITS)
    _plant(b, 2, _ticks(times, read=True))
    b.setup(start(named('plant').tick))
    return b.finish(), Configuration(Request(3))


def ticked_to_its_end():
    """`ticked` with no tick at 2.5 h."""
    return ticked((0.5, 1, 1.5, 2.111110995))


def ticked_to_the_horizon():
    """`ticked` with a tick each half hour to the horizon, 3 h, where the step of the plant ends."""
    return ticked((0.5, 1, 1.5, 2, 2.5, 3))


def fired():
    """The ticks of `ticked_to_its_end`, with no stage that reads the pipe. At the fourth tick a
    trigger fires in the conditions of the first round and takes the rate of the pipe; its stage runs
    in the second round."""
    b = Builder(UNITS)
    look = event(
        'look',
        when(
            this.ticks >= 4,
            start(this.look),
            captures=(value('got', 'L/h', named('pipe').copy.actual_rate),),
            reset=reset_when(False),
        ),
        after(q(0, 'h'), add(this.ticks, 10)),
    )
    _plant(b, 2, _ticks((0.5, 1, 1.5, 2.111110995), read=False), look)
    b.setup(start(named('plant').tick))
    return b.finish(), Configuration(Request(3))


REST = 'plant.water against 2 L'
# The request of the plant, whose switch a decision holds below the level from the start and on it
# (its band) from where the plant rests there: the trace notes each change (`side`).
FILL = 'plant.fill.request'


def _rest_ticks(*rows):
    """The trace of a run of `ticked`: (time, round, kind, part) of each entry."""
    return [
        (0.0, 0, 'start', 'plant.tick'),
        (0.0, 0, 'side', FILL),
        (0.5, 1, 'commit', 'plant.tick.step[0]'),
        (0.5, 2, 'commit', 'plant.tick.step[1]'),
        (1.0, 1, 'contact', 'plant.fill'),
        (1.0, 1, 'commit', 'plant.tick.step[2]'),
        (1.0, 1, 'rest', REST),
        (1.0, 1, 'side', FILL),
        (1.0, 2, 'commit', 'plant.tick.step[3]'),
        (1.5, 1, 'commit', 'plant.tick.step[4]'),
        (1.5, 2, 'commit', 'plant.tick.step[5]'),
        *rows,
    ]


# The trace of each program whose decision moved, (time, round, kind, part) of each entry, each
# decision at the door of its moment. The rebuilt plant decides where its set starts, in the settling
# (`met_by_its_event`, at 1 h in the others); a plant that stays decides at the door of the first
# settling, after the stages of the first round and before its conditions.
DECIDED = {
    met_by_its_event: [
        (0.0, 0, 'side', FILL),
        (0.75, 1, 'rest', 'plant.water against 1.5 L'),
        (0.75, 1, 'side', FILL),
    ],
    met_beside_a_solver: [
        (0.0, 0, 'side', FILL),
        (0.0, 0, 'solve', 'provider.share'),
        (0.75, 1, 'rest', 'plant.water against 1.5 L'),
        (0.75, 1, 'side', FILL),
        (1.2500000001311586, 1, 'solve', 'provider.share'),
    ],
    ticked: _rest_ticks(
        (2.111110995, 1, 'commit', 'plant.tick.step[6]'),
        (2.111110995, 1, 'rest', REST),
        (2.111110995, 2, 'commit', 'plant.tick.step[7]'),
        (2.5, 1, 'commit', 'plant.tick.step[8]'),
        (2.5, 2, 'commit', 'plant.tick.step[9]'),
        (2.5, 2, 'finish', 'plant.tick'),
    ),
    ticked_to_its_end: _rest_ticks(
        (2.111110995, 1, 'commit', 'plant.tick.step[6]'),
        (2.111110995, 1, 'rest', REST),
        (2.111110995, 2, 'commit', 'plant.tick.step[7]'),
        (2.111110995, 2, 'finish', 'plant.tick'),
    ),
    ticked_to_the_horizon: _rest_ticks(
        (2.0, 1, 'commit', 'plant.tick.step[6]'),
        (2.0, 2, 'commit', 'plant.tick.step[7]'),
        (2.5, 1, 'commit', 'plant.tick.step[8]'),
        (2.5, 2, 'commit', 'plant.tick.step[9]'),
        (3.0, 1, 'commit', 'plant.tick.step[10]'),
        (3.0, 1, 'rest', REST),
        (3.0, 2, 'commit', 'plant.tick.step[11]'),
        (3.0, 2, 'finish', 'plant.tick'),
    ),
    fired: [
        (0.0, 0, 'start', 'plant.tick'),
        (0.0, 0, 'side', FILL),
        (0.5, 1, 'commit', 'plant.tick.step[0]'),
        (1.0, 1, 'contact', 'plant.fill'),
        (1.0, 1, 'commit', 'plant.tick.step[1]'),
        (1.0, 1, 'rest', REST),
        (1.0, 1, 'side', FILL),
        (1.5, 1, 'commit', 'plant.tick.step[2]'),
        (2.111110995, 1, 'commit', 'plant.tick.step[3]'),
        (2.111110995, 1, 'finish', 'plant.tick'),
        (2.111110995, 1, 'rest', REST),
        (2.111110995, 1, 'fire', 'plant.look.when[0]'),
        (2.111110995, 1, 'start', 'plant.look'),
        (2.111110995, 2, 'commit', 'plant.look.step[0]'),
        (2.111110995, 2, 'finish', 'plant.look'),
    ],
}
PROGRAMS = {program.__name__: program for program in DECIDED}
CASES = {
    **{
        name: (lambda case=case: (lambda found: (found.program, found.configuration))(case()))
        for name, case in RUNS.items()
    },
    **PROGRAMS,
}


def kind(record):
    """The kind of the failure of a record, or None: a case of `FAILURES` fails with its kind."""
    return None if record.failure is None else record.failure.detail('kind')


def state(run):
    """What a checkpoint of the run would hold now, in canonical bytes."""
    return saved.save(run, run.recorder.projection(), None)


def _read(read, *arguments):
    """A read of the run, which finds each way decided, also at a horizon that is no other moment: a
    read that would have to decide raises `InternalFault`."""
    with suppress(MET):  # the run would meet this failure where it reads the same
        read(*arguments)


def read_each(run):
    """Each read of each way, at the time of the run and at the first time that the run tells apart
    from it (`Clock.apart`), as the stages, the conditions and the predictions read: the level of each
    store, each result of a solver and the rate of each flow and of each endpoint that a set gives
    (`Ways._given`), which a solver whose problem moves answers at a trial state; the drift of each
    way that moves; the answers that a set whose answers a read samples publishes (`answers_at`, which
    reads what the network of the set gives, `values`); the next event of each way and of the ways;
    and each published answer. The
    answers of a solver whose problem moves are its publication where the run arrives at a moment,
    which prepares the fit of its incoming record (`Ways.opening`): no read."""
    ways, now = run.ways, run.now
    for t in (now, run.clock.apart(now)):
        for _, (connected, instance) in sorted(ways.sets.items()):
            for name in ways._given(connected):
                if name in connected.stores:
                    _read(instance.level_at, name, t)
                elif name in connected.results:
                    _read(ways.result, name, t)
                else:
                    _read(ways.rate, name, t)
    for instance in ways.instances:
        _read(instance.peek)
        if instance.moves:
            _read(instance.drift)
        if ways.is_deferred(instance):
            _read(instance.answers_at, now, True, instance.flows)
    _read(ways.peek)
    for name in sorted(run.published):
        _read(ways.shared_value, name)


def reading(monkeypatch, check):
    """Call `check(run)` at each place of a moment where the run reads its ways: where it arrives at a
    moment (before the stages of its first round), after each settling (before the conditions of the
    round and the stages of the next one), and where it stands between two moments, after its next
    steps and its predictions (`Run.ahead`: after a moment, and after an event that settles in its
    instance). A moment that an event makes has no stage in its first round, and no read of the run
    comes before its first settling."""
    at, settle, ahead = Moment.at, Moment.settle, Run.ahead

    def arrived(moment, arrival):
        if arrival.arrives:
            check(moment.run)
        return at(moment, arrival)

    def settled(moment):
        found = settle(moment)
        check(moment.run)
        return found

    def stands(run, changed=None):
        ahead(run, changed)
        check(run)

    monkeypatch.setattr(Moment, 'at', arrived)
    monkeypatch.setattr(Moment, 'settle', settled)
    monkeypatch.setattr(Run, 'ahead', stands)


@pytest.mark.parametrize('name', sorted(CASES))
def test_a_read_of_a_way_at_each_place_of_a_moment_decides_nothing_and_writes_nothing(name, monkeypatch):
    decisions, places = [], []
    decide = Sparse._decide

    def counted(way):
        decisions.append(way.key)
        return decide(way)

    def check(run):
        before = state(run)
        monkeypatch.setattr(Sparse, '_decide', counted)
        try:
            read_each(run)
        finally:
            monkeypatch.setattr(Sparse, '_decide', decide)
        assert decisions == [], f'a read decided a way at {run.now} h'
        assert state(run) == before, f'a read wrote at {run.now} h'
        places.append(run.now)

    reading(monkeypatch, check)
    program, configuration = CASES[name]()
    record = run_of(program, configuration)
    assert kind(record) == FAILURES.get(name)
    assert places or name in FAILURES


@pytest.mark.parametrize('program', sorted(PROGRAMS))
def test_a_way_with_no_step_decides_at_one_place_of_its_moment(program):
    record = run_of(*PROGRAMS[program]())
    assert record.failure is None
    assert [(entry.t, entry.round, entry.kind, entry.part) for entry in record.trace] == DECIDED[
        PROGRAMS[program]
    ]
    assert all(type(entry.t) is float for entry in record.trace)


@pytest.mark.parametrize('program', sorted(PROGRAMS))
def test_the_reads_of_a_run_move_no_decision(program, monkeypatch):
    straight = value_bytes(run_of(*PROGRAMS[program]()))
    reading(monkeypatch, read_each)
    assert value_bytes(run_of(*PROGRAMS[program]())) == straight


STAGED = sorted(
    name for name, program in PROGRAMS.items() if any(row[2] == 'commit' for row in DECIDED[program])
)


@pytest.mark.parametrize('program', STAGED)
def test_a_stop_at_each_stage_resumed_in_place_and_from_its_file_is_the_run_that_did_not_stop(program):
    made, configuration = PROGRAMS[program]()
    straight = run_of(made, configuration)
    stages = [entry.part for entry in straight.trace if entry.kind == 'commit']
    assert stages
    for stage in stages:
        stopped = Run(Plan.of(made, configuration), (Breakpoint(stage),))
        checkpoint = stopped.run()
        assert isinstance(checkpoint, Checkpoint), stage
        in_place = stopped.resume()
        from_file = resume(made, loads(dumps(checkpoint)))
        for found in (in_place, from_file):
            assert not isinstance(found, Checkpoint), stage
            assert value_bytes(found) == value_bytes(straight), stage
