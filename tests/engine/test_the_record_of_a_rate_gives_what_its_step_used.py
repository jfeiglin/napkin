"""The record of a rate gives, at each time, the value that the step in force at that time used: the
record reads each switch of a request, a capacity or a setting of an endpoint on the side that the step
held, also inside the band of the switch (docs/language/numerics.md, "The band rule"; docs/engine/README.md,
"The record"). A formula that is no rate keeps the comparison band.

The model is that of `test_a_moment_keeps_the_side_of_a_switch.py`: a tank moves at 1 L/h and meets 1000 L
at 1000 h. A flow fills a box at a rate that a switch of the tank's level steps, times `ops.factor`. The
band of the switch at 1000 L is 1e-6 L, so the tank is in the band for 1e-6 h on each side of 1000 h. A
stage half a band before or past 1000 h writes a mark that no rate reads, the factor's own value, or 2.
The tank goes on moving, so the step holds the side from which the tank comes up to the root, and the side
to which it crossed past the root. The request that the record gives is that side, times the factor:
before the band, inside it before the root and past the root, and past the band. No capacity limits the
flow, so its actual rate is its request. This is so for the request of a route and of its forward leg,
and for the request of a leg of a flow with legs. A capacity, or a capacity of the inflow of the box,
that reads the switch is the actual rate of the flow, as it limits it; so is a request of the inflow of
the box, the floor of a flow that requests nothing. Where the tank stops at a stage inside the
band, the step from there reads the two sides of the switch as equal, and so does the record. A formula
beside the request that reads the same switch and is no rate reads it with its band. A declared solver
that gives a flow its request reads the switch as the other methods do, and so does the record. A report
of a request that reads a formula with a switch cites, inside the band, what its step read there.

The expected values come from the rule, by arithmetic, and the oracle (tests/reference) gives each
exactly."""

from dataclasses import replace
from fractions import Fraction

import pytest

from napkin.engine import read, run
from napkin.engine.report import report
from napkin.engine.timeline import Plan, Run, dumps, loads, resume
from napkin.engine.timeline.plan import MOVING_DECLARED
from napkin.model.compile import compile_text
from napkin.program.build import (
    SINK,
    SOURCE,
    Builder,
    after,
    assign,
    event,
    flow,
    formula,
    given,
    ifelse,
    local,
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
from napkin.program.record import Key
from tests.engine.test_a_moment_keeps_the_side_of_a_switch import (
    FALLING,
    HALF,
    KEY,
    LATER,
    MODEL,
    MOVES,
    RANK,
    RANKED,
    RISING,
    ROOT,
    STOPS,
    TIERS,
    UNITS,
    WRITES,
    comparison_of,
    decimal,
    falls,
    holds_before,
    methods_at_the_horizon,
    stage_at,
)
from tests.reference.from_program import run_of, value_at

# Whether each comparison holds below 1000 L, above it, and on it (the two sides equal).
COMPARISONS = {'<=': (1, 0, 1), '<': (1, 0, 0), '>=': (0, 1, 1), '>': (0, 1, 0)}


def _reads():
    """id: the rate that the switch steps, the members that it reads, how the tank moves, and the rate
    before the root, past it, and where the two sides of the switch are equal, in L/h: each comparison with
    the tank rising and falling, a membership, the key of a keyed read and the order of two keys."""
    found = {}
    for op, (below, above, equal) in COMPARISONS.items():
        rate = f'(1 L/h if tank.level {op} 1000 L else 0 L/h)'
        found[f'{op}-rising'] = (rate, '', RISING, below, above, equal)
        found[f'{op}-falling'] = (rate, '', FALLING, above, below, equal)
    membership = '(1 L/h if tank.level in [1000 L, 3000 L] else 0 L/h)'
    found['in-rising'] = (membership, '', RISING, 0, 1, 1)
    found['in-falling'] = (membership, '', FALLING, 1, 0, 1)
    found['key-rising'] = (KEY, TIERS, RISING, 1, 2, 2)
    found['key-falling'] = (KEY, TIERS, FALLING, 2, 1, 2)
    found['rank-rising'] = (RANK, RANKED, RISING, 1, 2, 1)
    found['rank-falling'] = (RANK, RANKED, FALLING, 2, 1, 1)
    return found


READS = _reads()
RATE = Key('box', ('add', 'actual_rate'))
# The flow of the box and what reads the switch: the request of a flow into the box, of a pipe from SOURCE
# to SINK (with a capacity of 1000 L/h, which does not limit it), the capacity of a flow into the box
# that requests 5 L/h, the capacity of the inflow of the box, the request of the inflow of the box (the
# floor of a flow into the box that requests nothing), the request of a route from a large store
# into the box (and of its forward leg, the positive part of it), or the request of a leg of a flow with
# legs whose other leg requests 1 L/h (so the served fraction is 1); and the record keys of each setting
# that reads the switch with the actual rate of the flow that it gives. Beside the request, a formula that
# reads the switch and is no rate (`box.seen`).
BOXES = {
    'request': (
        """box:
    total: L = 0 L
    seen = formula({rate} * ops.factor)
    flow add: SOURCE -> this.total
        request = formula({rate} * ops.factor)
""",
        ((Key('box', ('add', 'request')), RATE),),
    ),
    'pipe': (
        """box:
    flow add: SOURCE -> SINK
        request = formula({rate} * ops.factor)
        capacity = 1000 L/h
""",
        ((Key('box', ('add', 'request')), RATE),),
    ),
    'capacity': (
        """box:
    total: L = 0 L
    flow add: SOURCE -> this.total
        request = 5 L/h
        capacity = formula({rate} * ops.factor)
""",
        ((Key('box', ('add', 'capacity')), RATE),),
    ),
    'inflow': (
        """box:
    total: L = 0 L
        inflow.capacity = formula({rate} * ops.factor)
    flow add: SOURCE -> this.total
        request = 5 L/h
""",
        ((Key('box', ('total', 'inflow', 'capacity')), RATE),),
    ),
    'floor': (
        """box:
    total: L = 0 L
        inflow.request = formula({rate} * ops.factor)
    flow add: SOURCE -> this.total
        request = 0 L/h
""",
        ((Key('box', ('total', 'inflow', 'request')), RATE),),
    ),
    'route': (
        """box:
    store: L = 1000000 L
    total: L = 0 L
    flow add: this.store <-> this.total
        request = formula({rate} * ops.factor)
""",
        (
            (Key('box', ('add', 'request')), RATE),
            (Key('box', ('add', 'forward', 'request')), Key('box', ('add', 'forward', 'actual_rate'))),
        ),
    ),
    'legs': (
        """box:
    total: L = 0 L
    other: L = 0 L
    flow add:
        flow fill: SOURCE -> this.total
            request = formula({rate} * ops.factor)
        flow keep: SOURCE -> this.other
            request = 1 L/h
""",
        ((Key('box', ('add', 'fill', 'request')), Key('box', ('add', 'fill', 'actual_rate'))),),
    ),
}
SEEN = Key('box', ('seen',))
SIDES = {'before-the-root': -1, 'past-the-root': 1}
# The times of the reads: before the band; inside it, before the root (three quarters of a band, half a
# band, the time of the stage before the root, and a tenth of a band); inside it past the root (a tenth of a
# band, half a band, the time of the stage past the root, and three quarters of a band); past the band; and
# at the later stage.
TIMES = (
    Fraction(9995, 10),
    ROOT - 3 * HALF / 2,
    ROOT - HALF,
    ROOT - HALF / 5,
    ROOT + HALF / 5,
    ROOT + HALF,
    ROOT + 3 * HALF / 2,
    ROOT + 3 * HALF,
    LATER,
)


def model(name, side, write, box, *, stops=False, method=None):
    """The program and the configuration of a read (`READS`) with a box (`BOXES`): the tank moves through
    the stage, which writes `write` (`WRITES`) half a band before or past the root (`side`); or it stops
    there (`stops`), and the stage that writes comes later (`LATER`)."""
    rate, members, (level, ends), *_ = READS[name]
    target, written, _ = WRITES[write]
    stage = stage_at(side)
    text = MODEL.format(
        members=members,
        start=level,
        fill=(STOPS if stops else MOVES).format(ends=ends, stop=decimal(stage)),
        box=BOXES[box][0].format(rate=rate),
        look=decimal(LATER if stops else stage),
        target=target,
        value=written,
        starts='tank.fill.start()\n' if stops else '',
    )
    found = compile_text(text, UNITS)
    return found.program, replace(found.configuration, method=method)


def expected(name, side, write, at, *, stops=False):
    """The value of the setting that reads the switch at the time `at`, by the rule, in L/h. A tank that
    moves through the stage changes the switch at its root, whatever the stage writes; a tank that stops
    inside the band reads the two sides as equal from the stage. The factor is 1 up to the stage that
    writes, and the value that it writes from there, at the stage too."""
    _, _, _, before, after, equal = READS[name]
    rate = before if at < ROOT else after
    if stops and at >= stage_at(side):
        rate = equal
    look = LATER if stops else stage_at(side)
    return rate * (WRITES[write][2] if at >= look else 1)


def banded(name, side, write, at, *, stops=False):
    """The value of the formula that reads the switch and is no rate (`box.seen`) at the time `at`: it reads
    the switch with its band, so its two sides are equal inside the band (for 1e-6 h on each side of the
    root), and from a stage that stops the tank inside it."""
    _, _, _, before, after, equal = READS[name]
    rate = before if at < ROOT else after
    if abs(at - ROOT) < 2 * HALF or (stops and at >= stage_at(side)):
        rate = equal
    look = LATER if stops else stage_at(side)
    return rate * (WRITES[write][2] if at >= look else 1)


def reads(record, program, keys, times):
    """The values of each setting and of the actual rate of its flow (`keys`, of `BOXES`) at the times
    `times`."""
    found = read(record, program, [key for pair in keys for key in pair], [float(at) for at in times])
    return tuple(reading.values for reading in found)


def check(name, side, write, box, *, stops=False, method=None):
    """At each time of `TIMES`, the record gives the setting that reads the switch and the actual rate of
    the flow that it limits as the rule gives them, exactly, and the oracle gives the same values; gives
    the run's record and its reads."""
    program, configuration = model(name, side, write, box, stops=stops, method=method)
    record = run(program, configuration)
    assert record.failure is None
    keys = BOXES[box][1]
    found = reads(record, program, keys, TIMES)
    answer = [expected(name, side, write, at, stops=stops) for at in TIMES]
    for values in found:
        assert list(values) == answer, (values, answer)
    oracle, failure = run_of(program, configuration)
    assert failure is None
    for at, wanted in zip(TIMES, answer, strict=True):
        for key in (key for pair in keys for key in pair):
            assert value_at(oracle, program, key, at) == wanted, (key, float(at), wanted)
    if box == 'request':
        # The formula that is no rate keeps the comparison band.
        seen = [banded(name, side, write, at, stops=stops) for at in TIMES]
        assert list(read(record, program, [SEEN], [float(at) for at in TIMES])[0].values) == seen
        assert [value_at(oracle, program, SEEN, at) for at in TIMES] == seen
    return program, configuration, record, found


@pytest.mark.parametrize('box', BOXES)
@pytest.mark.parametrize('write', WRITES)
@pytest.mark.parametrize('side', SIDES.values(), ids=SIDES)
@pytest.mark.parametrize('name', READS)
def test_the_record_of_a_rate_gives_the_side_that_its_step_read(name, side, write, box):
    check(name, side, write, box)


@pytest.mark.parametrize('side', SIDES.values(), ids=SIDES)
@pytest.mark.parametrize('name', READS)
def test_the_record_of_a_rate_on_the_sparse_method_gives_the_side_that_its_step_read(name, side):
    check(name, side, 'double', 'request', method='sparse')


@pytest.mark.parametrize('box', ['request', 'capacity'])
@pytest.mark.parametrize('side', SIDES.values(), ids=SIDES)
@pytest.mark.parametrize('name', READS)
def test_the_record_of_a_rate_reads_the_two_sides_as_equal_where_a_stage_stops_the_value_in_the_band(
    name, side, box
):
    """The tank stops at a stage half a band before or past the root, inside the band: from there the step
    reads the two sides of the switch as equal, and the record does too."""
    check(name, side, 'double', box, stops=True)


@pytest.mark.parametrize('stops', [False, True], ids=['moves', 'stops'])
@pytest.mark.parametrize('write', ['same', 'double'])
@pytest.mark.parametrize('side', SIDES.values(), ids=SIDES)
@pytest.mark.parametrize('name', READS)
def test_the_record_of_a_rate_after_a_resume_inside_the_band_gives_the_reads_of_the_run_that_did_not_stop(
    name, side, write, stops
):
    """The run stops at the stage inside the band (and, where the tank stops, at the end of its fill too)
    and resumes from its checkpoint file or in place: the record and each read of the request and of the
    actual rate at each time are those of the run that did not stop, bit for bit."""
    program, configuration, straight, found = check(name, side, write, 'request', stops=stops)
    keys = BOXES['request'][1]
    stages = {'ops.look.step[0]': LATER if stops else stage_at(side)}
    if stops:
        stages['tank.fill.step[0]'] = stage_at(side)
    for stage, at in stages.items():
        machine = Run(Plan.of(program, configuration), (Breakpoint(stage),))
        stopped = machine.run()
        assert isinstance(stopped, Checkpoint)
        assert stopped.stop.t == float(at)
        for resumed in (resume(program, loads(dumps(stopped))), machine.resume()):
            assert resumed == straight
            assert reads(resumed, program, keys, TIMES) == found


def declared(op, side, write):
    """`s` fills (or drains) at 1 L/h and meets 1000 L at 1000 h. A declared solver gives the flow into `t2`
    its request: 2 L/h while `s.water <op> 1000 L` holds, else 1 L/h, times `ops.factor`, which a stage
    half a band before or past the root writes (`write`). The request reads what moves, so the set of the
    solver moves (`MOVING_DECLARED`)."""
    b = Builder(UNITS)
    ends = (this.water, SINK) if falls(op) else (SOURCE, this.water)
    b.entity(
        's', value('water', 'L', 2000 if falls(op) else 0, lower=0), flow('pipe', *ends, request=q(1, 'L/h'))
    )
    request = formula(ifelse(comparison_of(op), q(2, 'L/h'), q(1, 'L/h')) * named('ops').factor)
    share = solver('share', given('out', named('t2').feed), solve_for(local.out.actual_rate))
    b.entity('t2', value('water', 'L', 0, lower=0), flow('feed', SOURCE, this.water, request=request), share)
    target, _, factor = WRITES[write]
    look = event('look', after(q(float(stage_at(side)), 'h'), assign(getattr(this, target), factor)))
    b.entity('ops', value('factor', '', 1), value('mark', '', 0), look)
    b.setup(start(named('ops').look))
    return b.finish(), Configuration(Request(1001))


@pytest.mark.parametrize('write', ['same', 'double'])
@pytest.mark.parametrize('side', SIDES.values(), ids=SIDES)
@pytest.mark.parametrize('op', COMPARISONS)
def test_the_record_of_a_request_that_a_moving_solver_reads_gives_the_side_that_its_step_read(
    op, side, write
):
    """The request of a flow that a declared solver gives, as the solver's step read it at each time of
    `TIMES`: the side from which `s` comes up to the root, and the side to which it crossed from there. It
    is the actual rate of the flow, and the oracle gives the same values. A run stopped at the stage inside
    the band resumes to the record and the reads of the run that did not stop."""
    program, configuration = declared(op, side, write)
    assert methods_at_the_horizon(program, configuration, 't2.feed') == [MOVING_DECLARED]
    record = run(program, configuration)
    assert record.failure is None
    before = 2 if holds_before(op) else 1
    answer = [
        (before if at < ROOT else 3 - before) * (WRITES[write][2] if at >= stage_at(side) else 1)
        for at in TIMES
    ]
    request, rate = Key('t2', ('feed', 'request')), Key('t2', ('feed', 'actual_rate'))
    found = read(record, program, [request, rate], [float(at) for at in TIMES])
    assert [list(reading.values) for reading in found] == [answer, answer]
    oracle, failure = run_of(program, configuration)
    assert failure is None
    for at, expected in zip(TIMES, answer, strict=True):
        assert value_at(oracle, program, request, at) == value_at(oracle, program, rate, at) == expected
    machine = Run(Plan.of(program, configuration), (Breakpoint('ops.look.step[0]'),))
    stopped = machine.run()
    assert isinstance(stopped, Checkpoint)
    assert stopped.stop.t == float(stage_at(side))
    for resumed in (resume(program, loads(dumps(stopped))), machine.resume()):
        assert resumed == record
        assert read(resumed, program, [request, rate], [float(at) for at in TIMES]) == found


TRAILED = """box:
    input low: L/h = 1 L/h @low
    input high: L/h = 2 L/h @high
    sub = formula(this.low if tank.level {op} 1000 L else this.high)
    total: L = 0 L
    flow add: SOURCE -> this.total
        request = formula(this.sub * ops.factor)
record low: source "The rate below 1000 L."
record high: source "The rate above 1000 L."
"""


@pytest.mark.parametrize('op', ['<=', '<'])
def test_the_trail_of_a_rate_inside_the_band_cites_what_its_step_read(op):
    """The request reads a formula (`box.sub`) whose switch gives 1 L/h below 1000 L (record `low`) and
    2 L/h above it (record `high`). The tank rises through 1000 L. A tenth of a band before the root the
    step holds the side below, and a tenth of a band past it the side above: the report of the request
    gives those rates, and its trail cites the records of what the step read on those sides, with those
    of what the bands read (docs/engine/README.md, "`read` and `report`"). The formula itself is no rate:
    it reads its band, and its trail cites what the band read."""
    level, ends = RISING
    stage = stage_at(1)
    text = MODEL.format(
        members='',
        start=level,
        fill=MOVES.format(ends=ends, stop=decimal(stage)),
        box=TRAILED.format(op=op),
        look=decimal(stage),
        target='mark',
        value='1 L',
        starts='',
    )
    model = compile_text(text, UNITS)
    program, configuration = model.program, model.configuration
    record = run(program, configuration)
    assert record.failure is None
    equal = 'low' if op == '<=' else 'high'  # the side that the band reads: the two sides are equal
    cases = {
        ROOT - 3 * HALF: (1, {'low'}, 1, {'low'}),
        ROOT - HALF / 5: (1, {'low', equal}, 1 if op == '<=' else 2, {equal}),
        ROOT + HALF / 5: (2, {'high', equal}, 1 if op == '<=' else 2, {equal}),
        ROOT + 3 * HALF: (2, {'high'}, 2, {'high'}),
    }
    for at, (rate, cited, banded, its) in cases.items():
        rows = report(
            record,
            program,
            configuration,
            ['box.add.request', 'box.sub'],
            [float(at)],
            table=model.artifact().table,
        ).values
        found = [
            (row.values[0], {cite for part in row.trail if part.exercised for cite in part.records})
            for row in rows
        ]
        assert found == [(rate, cited), (banded, its)], (float(at), found)
