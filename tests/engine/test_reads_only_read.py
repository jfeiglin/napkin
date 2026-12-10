"""A read of the engine only reads: it changes nothing that a checkpoint holds.

Three reads of the engine wrote. The next event of a way (`Way.peek`) made the next step of its
solver, or dropped the void entries of the queue of its lines. A read of a published rate
(`Ways.shared_value`) took the sample of its set at the first read of a moment, so what a later read
gave depended on the reads before it. A prediction of a condition read the next event of each way
that moves what it reads, so it made steps too.

Each way now makes its next step at one place (`Ways.make_next`, from `Run.ahead`), before the
predictions, and each set whose answers a read samples publishes them once, where the run arrives at
a moment (`Ways.opening`). So each of these reads only reads. At the horizon no moment follows, and
no way makes a step there: a prediction made one before, and the decision of that step was an entry
of the trace at the horizon that a run that goes on does not have.

The cases are those of the checkpoint tests (one for each method of the timeline,
`tests/engine/test_checkpoints.py`), the case of the checkpoint bytes in which the lines of several
stocks change in one moment, and two cases in which a line of an instance changes at a moment and no
condition reads it (`slowing_family`, `slowing_lines`). Each runs with no stop, moment after moment as `Run.loop`
runs it, and the test compares the saved state of the run (`saved.save`) before and after the reads.
A case of the checkpoint bytes that fails (`FAILURES`) runs to its failure, which has the kind of its
case: the reads of the moments before the failure only read.
"""

from __future__ import annotations

from contextlib import contextmanager

import pytest

from napkin.engine import run as run_of
from napkin.engine.failures import SimulationError, kind_of
from napkin.engine.timeline import Plan, Run, saved
from napkin.engine.timeline.plan import FAMILY, LINES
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


def between_moments(case):
    """The run of a case after its start, and after each of its moments to the horizon."""
    run = started(case)
    yield run
    while run.now < run.plan.horizon:
        run.moment.at(arrived(run))
        yield run


@pytest.mark.parametrize('name', sorted(CASES))
def test_the_next_event_of_a_way_and_a_prediction_only_read(name):
    moments = 0
    with as_its_case(name):
        for run in between_moments(CASES[name]()):
            moments += 1
            before = state(run)
            for instance in run.ways.instances:
                instance.peek()
            run.ways.peek()
            assert state(run) == before, f'a next event wrote at {run.now} h'
            run.triggers.predict_all()
            assert state(run) == before, f'a prediction wrote at {run.now} h'
    if name in FAILURES:
        return
    assert moments > 1
    assert {connected.way for connected, _ in run.ways.sets.values()} == CASES[name]().ways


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
