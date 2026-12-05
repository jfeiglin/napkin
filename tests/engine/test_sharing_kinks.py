"""Where local sharing changes which limit binds, the rates of the flows are continuous and have a kink: a
step of the loop ends there, and no piece of the record of a flow spans it (`Sparse._kinks`,
docs/engine/methods.md). The rates around each kink are their closed forms, on each method that holds the
model; a limit that the rates meet for hours ends no step; a run that resumes near a kink is the run that
did not stop, bit for bit."""

from dataclasses import replace
from fractions import Fraction as F
from math import isclose

import numpy as np
import pytest

from napkin.engine.timeline import Plan, Run, dumps, loads, read
from napkin.engine.timeline.sparse import Sparse
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint
from napkin.program.record import Key
from tests.engine.cross_rate_cases import PIPE, RELAY, TAP, case_for, source_of
from tests.engine.resume_parity import assert_resume_parity

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}
# The times around a kink at which the rates are read: up to 1e-3 h before it and after it, and at it.
AROUND = (-1e-3, -1e-4, -1e-5, -1e-6, -1e-7, -1e-8, -1e-9, 0.0, 1e-9, 1e-8, 1e-7, 1e-6, 1e-5, 1e-4, 1e-3)

# The capacity of the pipe is the rate of the relay, 2 + 5.5 t L/h, which meets its request of 6 L/h at
# t = 8/11 h inside the run: before, the capacity binds; after, the request.
INTERIOR = """scenario "A capacity that meets its request inside the run"
    horizon 1.125 h
yard:
    meter: L = 0 L
    water: L = 0 L
    flow tap: SOURCE -> this.meter
        request = formula(1 L/h + ((2.75 L/h/h) * t))
    relay_meter: L = 0 L
    flow relay: SOURCE -> this.relay_meter
        request = formula(2 * this.tap.actual_rate)
    flow pipe: SOURCE -> this.water
        request = 6 L/h
        capacity = formula(this.relay.actual_rate)
"""

# Two flows out of a tank ask 3 + 5.5 t L/h in all, which meets its outflow capacity of 6 L/h at
# t = 6/11 h: after, they share it in proportion to what they ask.
SHARED = """scenario "Two flows that meet the outflow capacity of their tank"
    horizon 1.125 h
yard:
    tank: L = 100 L
        outflow.capacity = 6 L/h
    a: L = 0 L
    b: L = 0 L
    flow fa: this.tank -> this.a
        request = formula(1 L/h + ((2.75 L/h/h) * t))
    flow fb: this.tank -> this.b
        request = formula(2 L/h + ((2.75 L/h/h) * t))
"""

FA, FB = Key('yard', ('fa', 'actual_rate')), Key('yard', ('fb', 'actual_rate'))


def interior(t):
    tap = 1 + F(11, 4) * t
    return {TAP: tap, RELAY: 2 * tap, PIPE: min(F(6), 2 * tap)}


def shared(t):
    a, b = 1 + F(11, 4) * t, 2 + F(11, 4) * t
    if a + b <= 6:
        return {FA: a, FB: b}
    return {FA: 6 * a / (a + b), FB: 6 * b / (a + b)}


# The case of seed 59 of the cross-rate transform (`cross_rate_cases`): the capacity of the pipe, the rate
# of the relay, meets its request at the horizon, 9/8 h, the end of the run.
SEED = case_for(59)


def seed(t):
    answers = SEED.expected('linear-capacity', t)
    return {key: answers[key] for key in (TAP, RELAY, PIPE)}


PROBES = {
    'interior': (INTERIOR, F(8, 11), interior),
    'shared': (SHARED, F(6, 11), shared),
    'seed': (source_of(SEED, 'linear-capacity', False), SEED.horizon, seed),
}


def on_method(source, method):
    """The compiled model of a source, whose run uses a method (`Configuration.method`), or the method
    that the plan chooses (None)."""
    found = compile_text(source, UNITS)
    if method is None:
        return found
    return replace(found, configuration=replace(found.configuration, method=method))


def assert_closed_form(record, program, exact, times):
    """Each rate of `exact` at each of the times (floats) is its closed form there, within
    max(3e-8, 1e-9 x value)."""
    for row in read(record, program, tuple(exact(F(0))), times):
        for t, value in zip(times, row.values, strict=True):
            target = float(exact(F(t))[row.key])
            assert isclose(value, target, abs_tol=3e-8, rel_tol=1e-9), (row.key, t, value, target)


def assert_no_piece_spans(record, keys, kink):
    """No piece of the history of a flow spans the kink: a piece ends at it, to the roundoff of its time."""
    for key in keys:
        for piece in record.history(key).pieces:
            if piece.curve is not None:
                start = float(piece.t)
                end = start + float(piece.curve.length)
                assert not start + 1e-12 < kink < end - 1e-12, (key, start, end, kink)


@pytest.mark.parametrize(
    ('probe', 'method'),
    [
        ('interior', None),
        ('interior', 'sparse'),
        ('shared', None),
        ('shared', 'sparse'),
        ('shared', 'component'),
        ('seed', None),
        ('seed', 'sparse'),
    ],
)
def test_the_rates_around_a_kink_of_the_sharing_are_their_closed_forms(probe, method):
    """Around the kink, from 1e-3 h before it to 1e-3 h after it (to the horizon), each actual rate is its
    closed form: the step ends at the kink, so the cubic of the record of a flow through what the network
    gave at the start and at the nodes of a step reads no node past it."""
    source, kink, exact = PROBES[probe]
    model = on_method(source, method)
    horizon = float(model.configuration.request.horizon)
    record = Run(Plan.of(model.program, model.configuration)).run()
    assert record.failure is None and record.end == horizon
    times = sorted(t for t in {float(kink + F(d)) for d in AROUND} if t <= horizon)
    assert_closed_form(record, model.program, exact, times)
    assert_no_piece_spans(record, tuple(exact(F(0))), float(kink))


# The capacity of the pipe is the rate of the tap, which asks what the pipe asks: the request and the
# capacity of the pipe are one value for 10 h.
EQUAL = """scenario "A request that equals its capacity for hours"
    horizon 10 h
yard:
    meter: L = 0 L
    water: L = 0 L
    flow tap: SOURCE -> this.meter
        request = formula(1 L/h + ((0.25 L/h/h) * t))
    flow pipe: SOURCE -> this.water
        request = formula(1 L/h + ((0.25 L/h/h) * t))
        capacity = formula(this.tap.actual_rate)
"""

# The two flows out of the tank ask 3 + 0.5 t L/h in all, what its outflow capacity gives, for 10 h.
EQUAL_END = """scenario "Flows that ask what the outflow capacity of their tank gives for hours"
    horizon 10 h
yard:
    tank: L = 1000 L
        outflow.capacity = formula(3 L/h + ((0.5 L/h/h) * t))
    a: L = 0 L
    b: L = 0 L
    flow fa: this.tank -> this.a
        request = formula(1 L/h + ((0.25 L/h/h) * t))
    flow fb: this.tank -> this.b
        request = formula(2 L/h + ((0.25 L/h/h) * t))
"""


def equal(t):
    return {PIPE: 1 + t / 4}


def equal_end(t):
    return {FA: 1 + t / 4, FB: 2 + t / 4}


@pytest.mark.parametrize(
    ('source', 'exact', 'method'),
    [
        (EQUAL, equal, 'sparse'),
        (EQUAL_END, equal_end, 'sparse'),
        (EQUAL_END, equal_end, 'component'),
    ],
)
def test_a_limit_that_the_rates_meet_for_hours_ends_no_step(source, exact, method):
    """A limit that the rates meet through the run stays in its band: it makes no event at the start of a
    step and none inside one (the band rule), so the run takes a few long steps, with no chattering, and
    the rates are their closed forms."""
    model = on_method(source, method)
    record = Run(Plan.of(model.program, model.configuration)).run()
    assert record.failure is None and record.end == 10.0
    assert_closed_form(record, model.program, exact, [k / 4 for k in range(41)])
    assert all(len(record.history(key).pieces) <= 12 for key in exact(F(0)))


# One flow out of a tank asks 1 + 10 t^2 L/h, which meets the outflow capacity of the tank, 6 L/h, at
# t = 1/sqrt(2) h: no line on the clock, so the kink is located. A closed pipe (a capacity of zero) from
# the tank into the same store makes each endpoint one of two connections, of which one can carry.
ALONE = """scenario "A flow that meets the outflow capacity of its tank"
    horizon 1 h
yard:
    tank: L = 100 L
        outflow.capacity = 6 L/h
    a: L = 0 L
    flow fa: this.tank -> this.a
        request = formula(1 L/h + (10 L/h) * (t / (1 h)) * (t / (1 h)))
"""
CLOSED = """    flow shut: this.tank -> this.a
        request = 2 L/h
        capacity = 0 L/h
"""
TANK, A = Key('yard', ('tank',)), Key('yard', ('a',))


def alone(t):
    return {FA: min(F(6), 1 + 10 * t * t)}


@pytest.mark.parametrize('method', ['sparse', 'component'])
def test_a_closed_pipe_at_an_endpoint_changes_neither_the_kink_nor_the_record(method, monkeypatch):
    """A connection that cannot carry does not count at its endpoints (`network.Instant.counts`): the
    outflow of the tank with a closed pipe is the alone endpoint of the flow that can carry, whose
    capacity holds the limit, and is no limit of its own (`sharing.Limits`). The kink where the flow
    meets the capacity is located once, at the time and by the name that it has without the closed
    pipe, and the record of the tank, its flow and its store is the record without the closed pipe."""
    found = []
    kinks_of = Sparse._kinks

    def kinks(self, solution, start, end, y):
        for event in kinks_of(self, solution, start, end, y):
            found.append(event)
            yield event

    monkeypatch.setattr(Sparse, '_kinks', kinks)
    runs = {}
    for name, source in (('alone', ALONE), ('closed', ALONE + CLOSED)):
        found.clear()
        model = on_method(source, method)
        run = Run(Plan.of(model.program, model.configuration))
        record = run.run()
        assert record.failure is None and record.end == 1.0
        assert len(found) == 1 and found[0][1] == 'the capacity of yard.fa', found
        runs[name] = record, model.program, found[0]
    # With the closed pipe, the limits of the outflow of the tank at the last evaluation of the run are
    # none: the capacity of the flow that can carry holds them.
    way = run.ways.instance_of('yard.fa')
    carried, _, instant = way.last_rates
    slack, roundoff, _ = way.limits.margins([instant], [carried], 1e-9)
    assert way.limits.ends and np.isinf(slack[0, 3 * len(carried) :]).all()
    assert not roundoff[0, 3 * len(carried) :].any()
    (alone_record, alone_program, kink), (closed_record, closed_program, closed_kink) = runs.values()
    assert closed_kink == kink and isclose(kink[0], 0.5**0.5, abs_tol=1e-12)
    times = sorted({*(k / 64 for k in range(65)), *(kink[0] + d for d in AROUND)})
    keys = (FA, TANK, A)
    rows = zip(
        read(alone_record, alone_program, keys, times), read(closed_record, closed_program, keys, times)
    )
    for row, closed_row in rows:
        assert row.values == closed_row.values, row.key
    assert_closed_form(closed_record, closed_program, alone, times)
    assert_no_piece_spans(closed_record, (FA,), kink[0])


BELL = """bell:
    ring = event():
        after {at} h
bell.ring.start()
"""


@pytest.mark.parametrize(
    ('probe', 'method'), [('interior', 'sparse'), ('shared', 'sparse'), ('shared', 'component')]
)
@pytest.mark.parametrize('offset', [-1e-6, 0.0, 1e-6])
def test_a_run_that_resumes_at_a_moment_near_a_kink_is_the_run_that_did_not_stop(probe, method, offset):
    """A moment of another entity near the kink leaves the set as it stands, cuts its step, or, where the
    step ends at the kink, builds the set again (`Sparse.observe`): the run that stops there and resumes,
    in place or from its checkpoint, gives the record of the run that did not stop, bit for bit
    (docs/design/decisions.md, change 39), and the rates around the kink are their closed forms."""
    source, kink, exact = PROBES[probe]
    model = on_method(source + BELL.format(at=repr(float(kink) + offset)), method)
    straight = Run(Plan.of(model.program, model.configuration)).run()
    live = Run(Plan.of(model.program, model.configuration), (Breakpoint('bell.ring.step[0]'),))
    stop = live.run()
    assert stop.stop is not None
    again = Run.restored(Plan.of(model.program, model.configuration), loads(dumps(stop)))
    for resumed in (live.resume(), again.resume()):
        assert_resume_parity(straight, resumed)
    assert_closed_form(straight, model.program, exact, sorted(float(kink + F(d)) for d in AROUND))
