"""A read of the engine only reads: it changes nothing that a checkpoint holds.

Three reads of the engine wrote. The next event of a way (`Way.peek`) made the next step of its
solver, or dropped the void entries of the queue of its lines. A read of a published rate
(`Ways.shared_value`) took the sample of its set at the first read of a moment, so what a later read
gave depended on the reads before it. A prediction of a condition read the next event of each way
that moves what it reads, so it made steps too.

Each way now makes its next step at one place (`Ways.make_next`, from `Run.ahead`), before the
predictions, and each set whose answers a read samples publishes them once in each moment: where the
run arrives at it (`Ways.opening`), or, in a moment that an event of a way makes, after its first
settling (`Ways.sample`). So each of these reads only reads. At the horizon no moment follows, and no
way makes a step there: a prediction made one before, and the decision of that step was an entry of
the trace at the horizon that a run that goes on does not have. A way that has no step decides at one
door, and no read decides (`tests/engine/test_decisions_at_one_door.py`).

The cases are those of the checkpoint tests (one for each method of the timeline,
`tests/engine/test_checkpoints.py`), the case of the checkpoint bytes in which the lines of several
stocks change in one moment, and two cases in which a line of an instance changes at a moment and no
condition reads it (`slowing_family`, `slowing_lines`). Each runs with no stop, moment after moment as
`Run.loop` runs it, and the test compares the saved state of the run (`saved.save`) before and after
the reads. A case of the checkpoint bytes that fails (`FAILURES`) runs to its failure, which has the
kind of its case: the reads of the moments before the failure only read.

The predictions are those of the run itself: at each place where the run makes them, after each
moment and after each event that settles in its instance, the test compares the saved state of the
run before them with the state after them and after a read of the next event of each way. The run
makes the next steps of its ways before its predictions (`Run.ahead`), so the state before them is the
state after `Ways.make_next`. The test of F2 took its state after the predictions of the run and
predicted again: a prediction that made a step found it made, and the test passed on the code before
F2, where the first prediction made steps. The run keeps each prediction until what it read changes or
what it found comes (`Triggers.forecasts`), and a checkpoint holds them (the part `predictions`): a
prediction changes that part only, and after a moment all the predictions made again at once keep
each one, so the state is the same.
"""

from __future__ import annotations

from contextlib import contextmanager

import pytest

from napkin.engine import run as run_of
from napkin.engine.failures import SimulationError, kind_of
from napkin.engine.timeline import Plan, Run, saved
from napkin.engine.timeline.plan import FAMILY, LINES
from napkin.engine.timeline.triggers import Triggers
from napkin.program.build import (
    SINK,
    SOURCE,
    Builder,
    add,
    after,
    assign,
    event,
    flow,
    formula,
    ifelse,
    named,
    q,
    reset_when,
    start,
    this,
    value,
    when,
)
from napkin.program.canonical import value_bytes
from napkin.program.config import Configuration, Request
from tests.engine.test_checkpoint_bytes import CASES as STOPPED
from tests.engine.test_checkpoint_bytes import FAILURES
from tests.engine.test_checkpoints import UNITS, Case


def _slowing(*more):
    b = Builder(UNITS)
    tank = b.template(
        'Tank',
        value('water', 'L', q(2, 'L'), lower=0, upper=4),
        value('pace', 'L/h', q(1, 'L/h')),
        flow('drain', this.water, SINK, request=formula(this.pace)),
        *more,
    )
    b.table('tanks', tank, [{'id': 'a'}, {'id': 'b'}])
    b.entity('hand', event('slow', after(q(1, 'h'), assign(named('tanks.a').pace, q(0.5, 'L/h')))))
    b.setup(start(named('hand').slow))
    return b.finish()


def slowing_family():
    """Two tanks of 2 L that drain at 1 L/h; from 1 h the tank `a` drains at 0.5 L/h. One instance
    holds the lines of both: at 1 h the set of `a` leaves it, so the entry of its queue for `a` at
    2 h is void from then, at the head of the queue. No condition reads a tank, so no prediction
    asks for the next event."""
    return Case(_slowing(), Configuration(Request(4)), (), frozenset({FAMILY}))


def slowing_lines():
    """The same tanks, each with a second flow that fills it at 0.25 L/h: on the lines."""
    program = _slowing(flow('fill', SOURCE, this.water, request=q(0.25, 'L/h')))
    return Case(program, Configuration(Request(4)), (), frozenset({LINES}))


CASES = {**STOPPED, slowing_family.__name__: slowing_family, slowing_lines.__name__: slowing_lines}


def state(run):
    """What a checkpoint of the run would hold now, in canonical bytes."""
    return saved.save(run, run.recorder.projection(), None)


def _held(state):
    """The parts of a state but the predictions that the run keeps, which a prediction makes."""
    return [
        (part, value_bytes(value, saved.OBJECTS))
        for part, value in saved.decoded(state)
        if part != 'predictions'
    ]


def started(case):
    run = Run(Plan.of(case.program, case.configuration))
    run.prepare()
    run.moment.setup()
    return run


def arrived(run):
    """The run arrives at its next moment (`Run.loop`): the stages of the moment have not run."""
    arrival = run.next_moment()
    if arrival.arrives and run.saved_arrival is None:
        run.ways.accept_incoming(arrival.at)
        run.books.step(arrival.at)
    run.recorder.boundary(arrival.at)
    return arrival


@contextmanager
def as_its_case(name):
    """A case of `FAILURES` fails where its run fails, with the kind of its case; another case does
    not fail."""
    if name not in FAILURES:
        yield
        return
    with pytest.raises(SimulationError) as raised:
        yield
    assert kind_of(raised.value) == FAILURES[name]


def predicted(name, monkeypatch):
    """Run a case with no stop, to its horizon or to its failure (`as_its_case`). At each prediction
    that the run makes (`Triggers.predict_all` after a moment, `Triggers.predict` after an event that
    settles in its instance), compare the saved state before it with the state after it and after a
    read of the next event of each way and of the ways. Gives the kind of each prediction, in the order
    of the run, and the run (None where its plan fails)."""
    made, runs = [], []
    for kind in ('predict_all', 'predict'):
        prediction = getattr(Triggers, kind)

        def checked(triggers, *names, prediction=prediction, kind=kind):
            run = triggers.run
            before = state(run)
            found = prediction(triggers, *names)
            after = state(run)
            assert _held(after) == _held(before), f'a prediction ({kind}) wrote at {run.now} h'
            for instance in run.ways.instances:
                instance.peek()
            run.ways.peek()
            assert state(run) == after, f'a next event wrote at {run.now} h'
            if kind == 'predict_all':
                # All the predictions again, at once: each keeps the prediction that the run keeps.
                prediction(triggers)
                assert state(run) == after, f'a prediction again changed what the run keeps at {run.now} h'
            made.append(kind)
            return found

        monkeypatch.setattr(Triggers, kind, checked)
    with as_its_case(name):
        runs.append(started(CASES[name]()))
        runs[0].loop()
    return made, (runs or [None])[0]


@pytest.mark.parametrize('name', sorted(CASES))
def test_the_next_event_of_a_way_and_a_prediction_only_read(name, monkeypatch):
    made, run = predicted(name, monkeypatch)
    if name in FAILURES:
        return
    assert 'predict_all' in made
    assert {connected.way for connected, _ in run.ways.sets.values()} == CASES[name]().ways


def test_a_prediction_after_an_event_that_settles_in_its_instance_only_reads(monkeypatch):
    """Each step of the solver of the tank of `draining` ends at an event of its instance, which
    settles there; the run then predicts again the conditions that read the tank (`Triggers.predict`)."""
    made, _ = predicted('draining', monkeypatch)
    assert 'predict' in made


@pytest.mark.parametrize('name', sorted(CASES))
def test_a_read_of_a_published_rate_only_reads(name):
    moments = 0
    with as_its_case(name):
        run = started(CASES[name]())
        while run.now < run.plan.horizon:
            arrival = arrived(run)
            moments += 1
            before = state(run)
            answers = {answer: run.ways.shared_value(answer) for answer in sorted(run.published)}
            assert state(run) == before, f'a read of a rate wrote at {run.now} h'
            # A second read gives what the first gave: no read took a sample.
            assert answers == {answer: run.ways.shared_value(answer) for answer in answers}
            run.moment.at(arrival)
    assert moments or name in FAILURES


def watched_rest(horizon):
    """A plant that fills at 3 L/h below 2 L and at nothing above, and gives 1 L/h: it rests on 2 L
    from 1 h (`test_clock_moments.py`), and a condition watches it (5 L, which it never reaches)."""
    b = Builder(UNITS)
    rate = q(1, 'L/h')
    b.entity(
        'plant',
        value('water', 'L', 0, lower=0),
        value('alarms', '', 0),
        flow('fill', SOURCE, this.water, request=formula(ifelse(this.water < q(2, 'L'), 3 * rate, 0 * rate))),
        flow('use', this.water, SINK, request=rate),
        event(
            'alarm',
            when(this.water >= q(5, 'L'), start(this.alarm), reset=reset_when(False)),
            after(q(0, 'h'), add(this.alarms, 1)),
        ),
    )
    return run_of(b.finish(), Configuration(Request(horizon)))


def test_a_run_that_ends_and_a_run_that_goes_on_have_one_trace_to_the_end_of_the_first():
    ends, goes_on = watched_rest(4), watched_rest(5)
    assert [(entry.t, entry.kind, entry.part) for entry in ends.trace] == [
        (entry.t, entry.kind, entry.part) for entry in goes_on.trace if entry.t <= 4
    ]
    assert [(entry.t, entry.kind) for entry in goes_on.trace if entry.kind == 'rest'] == [(1.0, 'rest')]
