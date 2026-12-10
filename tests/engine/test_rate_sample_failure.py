"""A rate that has no value from a time on stops the run at that time.

A step that no solver made (a set with no stores, a closed form of Component) reads its rates only for
the record. The record gets them in one of two ways.

- It fits them from samples of the network on the step (`Sparse._record`). Where a sample had no
  value, the fit started again from the start of the step with a shorter end, once for each failed
  sample, and the failure reached the run at the next moment, long after: the run reported the
  failure at that moment, and the record gave the last piece of each rate, a polynomial, far past its
  end.
- It composes them from the histories of what they read, with no sample (`Sparse._composed`: the rate
  of a set with no stores that has no switch). Then nothing read the rates of the step: the run went
  on, and stopped only at the next moment that made the set again, or never.

The rule (`Sparse._valid_end`): the first time at which the rates have no value is located once, by
halving (`Sparse._first_failure`), from the first sample that has none, or from a read at the end of
the step, which sees past the last sample of a fit and reads a step that the record composes. The
span before it is fitted once. The step ends there, so the run arrives at that time, and the next step
fails at its start: the failure of a step of the solver (`loop.rate_failure`). The side that the own
contact of a step leaves may have no value at that contact (to within the crossing tolerance): the
step keeps its end there, and the answers that the run publishes at the arrival hold that failure for
a read that takes them (`Way.publish`). A closed form of Component stops the same way, and a run
resumed before the stop is the straight run.

The model: `a` drains into `b` at `RATE * a`, from 1 L, so `a = e^(-RATE t)`. A pipe from `SOURCE` to
`SINK`, which has no stores, asks `sqrt(a - 0.5)` L/h, which has no value once `a` is below 0.5 L: from
`ln(2) / RATE`. With a switch, the pipe asks 2 L/h while `a` is above 0.9 L, and the record fits its
rate from samples. With no switch, the record composes its rate.
"""

import math
import sys
from dataclasses import replace as dataclass_replace

import pytest

from napkin.core.errors import ExpressionError
from napkin.engine import read
from napkin.engine.timeline import Plan, Run, dumps, loads, sparse
from napkin.engine.timeline.plan import COMPONENT
from napkin.program.build import (
    SINK,
    SOURCE,
    Builder,
    after,
    assign,
    event,
    flow,
    formula,
    ifelse,
    named,
    q,
    reset_when,
    sqrt,
    start,
    t,
    this,
    value,
    when,
)
from napkin.program.canonical import value_bytes
from napkin.program.checkpoint import Breakpoint, Checkpoint
from napkin.program.config import Configuration, Request
from napkin.program.record import Unavailable

RATE = 0.1
SWITCH = math.log(1 / 0.9) / RATE  # a comes to 0.9 L
STOP = math.log(2) / RATE  # a comes to 0.5 L: 6.93 h
HORIZON = 48.0


def program(switch):
    b = Builder({'h': {'time': 1}, 'L': {'volume': 1}})
    rooted = q(1, 'L/h') * sqrt(this.a / q(1, 'L') - 0.5)
    asked = ifelse(this.a > q(0.9, 'L'), q(2, 'L/h'), rooted) if switch else rooted
    b.entity(
        'm',
        value('a', 'L', 1, lower=0, scale=1),
        value('b', 'L', 0, lower=0, scale=1),
        flow('ab', this.a, this.b, request=formula(q(RATE, '1/h') * this.a)),
        flow('leak', SOURCE, SINK, unit='L/h', request=formula(asked)),
    )
    return b.finish()


def asked(switch, t):
    """The rate of the pipe at a time before the stop."""
    return 2.0 if switch and t < SWITCH else math.sqrt(math.exp(-RATE * t) - 0.5)


def values(record, made, path, *times):
    (reading,) = read(record, made, [path], [float(t) for t in times])
    return reading.values


@pytest.mark.parametrize('switch', [True, False], ids=['sampled', 'composed'])
def test_the_run_stops_at_the_time_from_which_the_rate_has_no_value(switch):
    made = program(switch)
    record = Run(Plan.of(made, Configuration(Request(HORIZON)))).run()
    failure = record.failure
    assert failure is not None and failure.kind == 'failure'
    assert failure.detail('kind') == 'evaluation'
    # The first time at which the rate has no value, as far as the level of `a` is known there.
    assert failure.t == pytest.approx(STOP, abs=1e-8)
    assert record.end == failure.t


@pytest.mark.parametrize('switch', [True, False], ids=['sampled', 'composed'])
def test_the_record_holds_each_value_to_the_stop_and_none_after_it(switch):
    made = program(switch)
    record = Run(Plan.of(made, Configuration(Request(HORIZON)))).run()
    before = (0.5, 3.0, 6.5, 6.9, 6.93)
    level = [math.exp(-RATE * t) for t in before]
    assert values(record, made, 'm.a', *before) == pytest.approx(level, rel=1e-6)
    rates = [asked(switch, t) for t in before]
    assert values(record, made, 'm.leak.actual_rate', *before) == pytest.approx(rates, rel=1e-6)
    for path in ('m.a', 'm.leak.actual_rate', 'm.ab.actual_rate'):
        after = values(record, made, path, 7.5, 20.0, 47.0)
        assert all(isinstance(found, Unavailable) for found in after), path


@pytest.mark.parametrize('switch', [True, False], ids=['sampled', 'composed'])
def test_a_moment_after_that_time_is_not_where_the_run_stops(switch):
    """An event at 10 h writes what the pipe reads, so that moment makes the set of the pipe again.
    The run stopped there, where the first read of the rates of the new set had no value."""
    b = Builder({'h': {'time': 1}, 'L': {'volume': 1}})
    rooted = this.k * q(1, 'L/h') * sqrt(this.a / q(1, 'L') - 0.5)
    b.entity(
        'm',
        value('a', 'L', 1, lower=0, scale=1),
        value('b', 'L', 0, lower=0, scale=1),
        value('k', '', 1),
        flow('ab', this.a, this.b, request=formula(q(RATE, '1/h') * this.a)),
        flow(
            'leak',
            SOURCE,
            SINK,
            unit='L/h',
            request=formula(ifelse(this.a > q(0.9, 'L'), q(2, 'L/h'), rooted) if switch else rooted),
        ),
        event(
            'double',
            after(q(0, 'h'), assign(this.k, 2)),
            when(t >= q(10, 'h'), start(this.double), reset=reset_when(False)),
        ),
    )
    record = Run(Plan.of(b.finish(), Configuration(Request(HORIZON)))).run()
    assert record.failure is not None and record.failure.detail('kind') == 'evaluation'
    assert record.failure.t == pytest.approx(STOP, abs=1e-8)


def test_the_span_before_the_failed_sample_is_fitted_once(monkeypatch):
    """The record fits the rate of the pipe from samples on one step: from the switch on (before the
    switch, the rate holds, and the record reads no sample). That step has one complete fit, of the
    span before the stop. A fit that meets a sample with no value is not complete: there are two, the
    one that finds the failure and the one of the step that starts at the stop."""
    fits = {'complete': 0, 'failed': 0}
    fitted = sparse.fitted

    def counted(sampled, start, end, tolerance, names=None):
        mine = names is not None and 'm.leak.actual_rate' in [str(name) for name in names]
        try:
            found = fitted(sampled, start, end, tolerance, names)
        except sparse._RateSample:
            fits['failed'] += mine
            raise
        fits['complete'] += mine
        return found

    monkeypatch.setattr(sparse, 'fitted', counted)
    made = program(switch=True)
    record = Run(Plan.of(made, Configuration(Request(HORIZON)))).run()
    assert record.failure is not None
    assert fits == {'complete': 1, 'failed': 2}


def ticking(asked, horizon, root=0.5, late=None):
    """The model of the module with the pipe asking `asked` of `x = a / 1 L - root`, and an event whose
    stages, at 3 h and 5 h, write the rate of the pipe to `seen`: a moment of the run that reads it.
    With `late`, the one stage of the event is at `late` h, and writes a value that nothing reads."""
    b = Builder({'h': {'time': 1}, 'L': {'volume': 1}})
    x = this.a / q(1, 'L') - root
    stages = (
        (after(q(late, 'h'), assign(this.k, 1)),)
        if late
        else (
            after(q(3, 'h'), assign(this.seen, this.leak.actual_rate)),
            after(q(2, 'h'), assign(this.seen, this.leak.actual_rate)),
        )
    )
    b.entity(
        'm',
        value('a', 'L', 1, lower=0, scale=1),
        value('b', 'L', 0, lower=0, scale=1),
        value('seen', 'L/h', 0),
        value('k', '', 0),
        flow('ab', this.a, this.b, request=formula(q(RATE, '1/h') * this.a)),
        flow('leak', SOURCE, SINK, unit='L/h', request=formula(asked(x))),
        event('tick', *stages),
    )
    b.setup(start(named('m').tick))
    return b.finish(), Configuration(Request(horizon))


def rooted(x):
    return q(1, 'L/h') * sqrt(x)


def switched(x):
    return ifelse(this.a > q(0.9, 'L'), q(2, 'L/h'), rooted(x))


def guarded(x):
    """A root that a switch leaves where it would have no value: a has a value through the run."""
    return ifelse(this.a > q(0.5, 'L'), rooted(x), q(0, 'L/h'))


def growing():
    """A store from 1e300 L that grows at 1/h times itself, a closed form of Component: its level and
    its rate have no float value from `GROWN`."""
    b = Builder({'h': {'time': 1}, 'L': {'volume': 1}})
    b.entity(
        'm',
        value('a', 'L', 1e300, scale=1e300),
        value('seen', 'L/h', 0),
        flow('grow', SOURCE, this.a, request=formula(q(1, '1/h') * this.a)),
        event(
            'tick',
            after(q(3, 'h'), assign(this.seen, this.grow.actual_rate)),
            after(q(2, 'h'), assign(this.seen, this.grow.actual_rate)),
        ),
    )
    b.setup(start(named('m').tick))
    return b.finish(), Configuration(Request(HORIZON))


GROWN = math.log(sys.float_info.max / 1e300)


def test_a_rate_that_has_no_value_after_the_last_sample_of_its_step_stops_the_run_there():
    """The pipe asks 2 + sqrt(x) sqrt(x) behind the switch, which has no value from `STOP`. The one
    moment of the run after the switch, at 6.95 h, ends the step of the pipe a little after `STOP`,
    past the last sample of its fit (at 99.24% of the step): the step is read at its end, and the run
    stops at `STOP`, not at the moment."""
    made, configuration = ticking(
        lambda x: ifelse(this.a > q(0.9, 'L'), q(2, 'L/h'), q(1, 'L/h') * (2 + sqrt(x) * sqrt(x))),
        HORIZON,
        late=6.95,
    )
    record = Run(Plan.of(made, configuration)).run()
    assert record.failure is not None and record.failure.detail('kind') == 'evaluation'
    assert record.failure.t == pytest.approx(STOP, abs=1e-8)
    assert all(
        isinstance(found, Unavailable) for found in values(record, made, 'm.leak.actual_rate', 6.94, 6.949)
    )


def test_a_side_that_has_no_value_before_its_switch_stops_the_run():
    """The pipe asks 2 + sqrt(x) sqrt(x) while `a` is above 0.4999 L: that side has no value from
    `STOP`, before the switch. The run stops at `STOP`."""
    made, configuration = ticking(
        lambda x: ifelse(this.a > q(0.4999, 'L'), q(1, 'L/h') * (2 + sqrt(x) * sqrt(x)), q(0.25, 'L/h')),
        HORIZON,
    )
    record = Run(Plan.of(made, configuration)).run()
    assert record.failure is not None and record.failure.detail('kind') == 'evaluation'
    assert record.failure.t == pytest.approx(STOP, abs=1e-8)


def test_a_root_that_its_switch_guards_completes():
    """The switch leaves the root where `a` comes to 0.5 L, the time from which it has no value: the
    side that the contact of the step ends has a value up to that contact, and the run completes."""
    made, configuration = ticking(guarded, HORIZON)
    record = Run(Plan.of(made, configuration)).run()
    assert record.failure is None
    rates = [math.sqrt(math.exp(-RATE * at) - 0.5) for at in (1.0, 6.0)]
    assert values(record, made, 'm.leak.actual_rate', 1.0, 6.0) == pytest.approx(rates, rel=1e-6)
    assert values(record, made, 'm.leak.actual_rate', 7.5, 40.0) == (0.0, 0.0)


def test_a_closed_form_whose_rate_has_no_value_from_a_time_stops_the_run_there(monkeypatch):
    """The store grows on a closed form of Component, whose step the read of its rates ends at
    `GROWN`: the run stops there, and the record has nothing after it."""
    shortened = []
    valid_end = sparse.Sparse._valid_end

    def watched(self):
        before = self.pending
        found = valid_end(self)
        if self.pending is not before or self.pending.end < before.end:
            shortened.append((self.method, type(before.solution).__name__))
        return found

    monkeypatch.setattr(sparse.Sparse, '_valid_end', watched)
    made, configuration = growing()
    record = Run(Plan.of(made, configuration)).run()
    assert shortened == [(COMPONENT, 'MatrixExponential')]
    assert record.failure is not None and record.failure.detail('kind') == 'evaluation'
    assert record.failure.t == pytest.approx(GROWN, abs=1e-6)
    assert record.end == record.failure.t
    assert values(record, made, 'm.a', 1.0, 10.0) == pytest.approx(
        [1e300 * math.e, 1e300 * math.exp(10)], rel=1e-9
    )
    for path in ('m.a', 'm.grow.actual_rate'):
        assert all(isinstance(found, Unavailable) for found in values(record, made, path, 20.0, 30.0)), path


CASES = {
    'sampled': lambda: ticking(switched, HORIZON),
    'composed': lambda: ticking(rooted, HORIZON),
    'valued': lambda: ticking(rooted, 12.0, root=0.2),
    'guarded': lambda: ticking(guarded, HORIZON),
    'closed form': growing,
}


@pytest.mark.parametrize('method', [None, 'sparse'])
@pytest.mark.parametrize('case', list(CASES))
def test_a_run_resumed_before_the_stop_is_the_straight_run(case, method):
    """A run stopped at each stage of `tick`, before the stop or through a run that has a value, and
    resumed from its file, gives the record of the straight run, bit for bit: the read at the end of
    each step and the stages that read the rate follow the instances that the restore made."""
    made, configuration = CASES[case]()
    configuration = dataclass_replace(configuration, method=method)
    straight = Run(Plan.of(made, configuration)).run()
    for k in range(2):
        stop = Run(Plan.of(made, configuration), (Breakpoint(f'm.tick.step[{k}]'),)).run()
        assert isinstance(stop, Checkpoint)
        resumed = Run.restored(Plan.of(made, configuration), loads(dumps(stop))).resume()
        assert value_bytes(resumed) == value_bytes(straight)


def guarded_stage(at, reads):
    """The pipe asks the root behind its switch (`guarded`); a clock stage at `at` reads the rate of
    the pipe, or writes a value that reads nothing of it."""
    b = Builder({'h': {'time': 1}, 'L': {'volume': 1}})
    x = this.a / q(1, 'L') - 0.5
    b.entity(
        'm',
        value('a', 'L', 1, lower=0, scale=1),
        value('b', 'L', 0, lower=0, scale=1),
        value('seen', 'L/h', 0),
        value('k', '', 0),
        flow('ab', this.a, this.b, request=formula(q(RATE, '1/h') * this.a)),
        flow('leak', SOURCE, SINK, unit='L/h', request=formula(guarded(x))),
        event(
            'tick',
            after(q(at, 'h'), assign(this.seen, this.leak.actual_rate) if reads else assign(this.k, 1)),
        ),
    )
    b.setup(start(named('m').tick))
    return b.finish(), Configuration(Request(HORIZON))


@pytest.mark.parametrize('reads', [True, False], ids=['reads', 'writes'])
@pytest.mark.parametrize('late', [1e-12, 3e-9])
def test_a_stage_at_a_guarded_switch_reads_the_failure_that_the_arrival_holds(late, reads):
    """A stage comes due a little after the switch leaves the root: closer to it than the time to
    which a switch is placed (`Numerics.crossing`), so the contact of the switch and the stage are one
    moment, at the time of the stage. The step of the pipe goes to that moment on the side that the
    switch leaves, which has no value there. The record ends that side where it has a value, as at
    the contact itself, and the answers that the run publishes where it arrives hold the failure. A
    stage that reads the rate of the pipe stops the run with it; one that reads nothing of the pipe
    does not, and the run goes on past the switch. A stop at the stage, resumed from its file, gives
    the record of the straight run: the checkpoint keeps what the publication holds."""
    at = STOP + late
    made, configuration = guarded_stage(at, reads)
    straight = Run(Plan.of(made, configuration)).run()
    if reads:
        assert straight.failure is not None and straight.failure.detail('kind') == 'evaluation'
        assert straight.failure.t == at
    else:
        assert straight.failure is None
        assert list(values(straight, made, 'm.leak.actual_rate', at + 1, HORIZON - 1)) == [0.0, 0.0]
    stop = Run(Plan.of(made, configuration), (Breakpoint('m.tick.step[0]'),)).run()
    assert isinstance(stop, Checkpoint) and stop.stop.t == at
    resumed = Run.restored(Plan.of(made, configuration), loads(dumps(stop))).resume()
    assert value_bytes(resumed) == value_bytes(straight)


def test_the_boundary_of_a_run_gives_a_record_where_the_commit_at_its_failure_fails(monkeypatch):
    """A stage of the arrival meets a failure, and the commit of the arrival there meets one of its
    own: the run gives the record of the first failure, which holds the failure alone (`run.alone`),
    not the second failure as an exception."""
    made, configuration = guarded_stage(STOP + 1e-12, reads=True)
    first = Run(Plan.of(made, configuration)).run().failure
    commit = Run.finish_arrival

    def failing(self):
        if sys.exc_info()[1] is not None:  # where the boundary of the run handles the failure
            raise ExpressionError('the commit of the arrival fails')
        return commit(self)

    monkeypatch.setattr(Run, 'finish_arrival', failing)
    record = Run(Plan.of(made, configuration)).run()
    assert record.failure == first and record.histories == ()
