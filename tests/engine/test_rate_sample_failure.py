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
halving (`Sparse._first_failure`), from the first sample that has none, or from a read at the end of a
step that the record composes. The span before it is fitted once. The step ends there, so the run
arrives at that time, and the next step fails at its start: the failure of a step of the solver
(`loop.rate_failure`).

The model: `a` drains into `b` at `RATE * a`, from 1 L, so `a = e^(-RATE t)`. A pipe from `SOURCE` to
`SINK`, which has no stores, asks `sqrt(a - 0.5)` L/h, which has no value once `a` is below 0.5 L: from
`ln(2) / RATE`. With a switch, the pipe asks 2 L/h while `a` is above 0.9 L, and the record fits its
rate from samples. With no switch, the record composes its rate.
"""

import math

import pytest

from napkin.engine import read
from napkin.engine.timeline import Plan, Run, sparse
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
    q,
    reset_when,
    sqrt,
    start,
    t,
    this,
    value,
    when,
)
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
    assert 'Rate evaluation failed' in failure.detail('message')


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
