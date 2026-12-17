"""A read of a rate while the run goes (a stage, its guard, and a formula that reads the rate) gives the
value that the step of the flow uses at that time: each switch of the rate on the side in force, also
inside the band of the switch, as the record gives it (docs/language/numerics.md, "The band rule";
docs/design/decisions.md, change 47).

The model is that of `test_a_moment_keeps_the_side_of_a_switch.py`: a tank moves at 1 L/h and meets
1000 L at 1000 h, and the band of the switch at 1000 L is 1e-6 L, so the tank is in the band for 1e-6 h
on each side of 1000 h. A flow fills a box at a rate that a switch of the tank's level steps, times
`ops.factor`. Stages before the band, inside it before the root, at the root, inside it past the root,
and past the band read the request of the flow (`r`), a formula that reads it (`box.relay`, `y`), and
the request in a guard (`g`), and the actual rate of the flow (`a`); the second step of each, at the
same time and after the moment decides its sides, reads the request (`n`) and the actual rate (`b`)
again. The tank goes on moving, so the step holds the side from which the tank comes up to the root,
and the side to which it crosses from the root on: the moment meets the root where the tank gets there.
A stage before the moment decides reads the side that the step into the moment held, and at the root
the side to which the tank crosses there; the actual rate that it reads is the answer that the flows
shared where the run arrived (change 27), which at the root is that of the step into the moment. From
the decision on, a read gives the side that the moment decided, which is the request that the record
gives at that time.

Where the tank stops at the stage, inside the band, a read before the decision gives the side that the
step into the moment held, and a read after it gives the two sides as equal, as the step from there
does. Where a stage changes the value that the switch compares inside the band, the moment decides the
band (rule 3 of change 29); a read in that stage, before the decision, gives the side that the step
into the moment held. A run stopped at a stage inside the band resumes to the reads of the run that did
not stop, bit for bit. A declared solver that gives a flow its request reads the switch as the other
methods do. A formula beside the request that is no rate keeps the comparison band.

On each of the six methods, with a value that crosses a switch of a rate (a level on the methods that
move, the time at a key time of a keyed read by the time on those that hold their values) and with
one that stops inside the band, the record of the rate, a stage that reads it after a write of the
stage, the read after the decision and the slope of the stock that the rate fills agree, half a band
before the root, a fifth of a band on each side of it and past the band. A rate of each kind (of a
flow, of a flow of an occurrence, of an endpoint) reads a keyed read by the time at its key time.

The expected values come from the rule, by arithmetic, and the oracle (tests/reference) gives each
exactly."""

from dataclasses import replace
from fractions import Fraction

import pytest

from napkin.engine import read, run
from napkin.engine.timeline import Plan, Run, dumps, loads, resume
from napkin.engine.timeline.plan import COMPONENT, DECLARED, FAMILY, LINES, MOVING_DECLARED, SPARSE
from napkin.model.compile import compile_text
from napkin.program.build import (
    SINK,
    SOURCE,
    Builder,
    after,
    assign,
    endpoint,
    event,
    flow,
    formula,
    given,
    ifelse,
    input_,
    local,
    named,
    q,
    solve_for,
    solver,
    start,
    t,
    this,
    value,
)
from napkin.program.checkpoint import Breakpoint, Checkpoint
from napkin.program.config import Configuration, Request
from napkin.program.record import Key
from tests.engine.test_a_moment_keeps_the_side_of_a_switch import (
    HALF,
    ROOT,
    STOPS,
    UNITS,
    comparison_of,
    decimal,
    falls,
    holds_before,
    methods_at_the_horizon,
)
from tests.engine.test_the_record_of_a_rate_gives_what_its_step_used import READS
from tests.reference.from_program import run_of, value_at

# The times of the stages: before the band, inside it before the root (half a band and a fifth of a
# band), at the root, inside it past the root (a fifth of a band and half a band), and past the band.
STAGES = (
    ROOT - 3 * HALF,
    ROOT - HALF,
    ROOT - HALF / 5,
    ROOT,
    ROOT + HALF / 5,
    ROOT + HALF,
    ROOT + 3 * HALF,
)
END = Fraction(10005, 10)  # a time after every stage, at which the record holds every mark
MARKS = 'ryganb'  # what each stage writes (see the module)
MODEL = """scenario "A read of a rate within the band of its switch"
    horizon 1001 h
{members}tank:
    level: L = {start} L
{fill}box:
    total: L = 0 L
    relay = formula(this.add.request)
    seen = formula({rate} * ops.factor)
    flow add: SOURCE -> this.total
        request = formula({rate} * ops.factor)
ops:
    factor: number = 1
    line: L = 1000 L
{marks}{looks}{starts}record note: assumption "A stage inside the band of the switch."
"""
MOVES = """    flow fill: {ends}
        request = 1 L/h
"""
LOOK = """    look{i} = event():  @note
        after {at} h:
{write}            this.r{i} = box.add.request * 1 h
            this.y{i} = box.relay * 1 h
            if box.add.request > 0.5 L/h:
                this.g{i} = 1 L
            this.a{i} = box.add.actual_rate * 1 h
            this.s{i} = box.seen * 1 h
        after 0 h:
            this.n{i} = box.add.request * 1 h
            this.b{i} = box.add.actual_rate * 1 h
"""
# What each stage writes before it reads: nothing that a rate reads, or the factor 2, which builds the set
# of the flow again at the first stage.
WRITES = {'none': ('', 1), 'double': ('            ops.factor = 2\n', 2)}


def model(name, write, *, method=None, stops=None, times=STAGES):
    """The program and the configuration of a read (`READS`): the tank moves through the stages at `times`,
    or its fill stops at the time `stops`; each stage writes `write` (`WRITES`), then reads."""
    found, members, (level, ends), *_ = READS[name]
    marks = ''.join(f'    {mark}{i}: L = 0 L\n' for i in range(len(times)) for mark in 'ryganbs')
    looks = ''.join(LOOK.format(i=i, at=decimal(at), write=WRITES[write][0]) for i, at in enumerate(times))
    text = MODEL.format(
        members=members,
        start=level,
        fill=(MOVES if stops is None else STOPS).format(
            ends=ends, stop=None if stops is None else decimal(stops)
        ),
        rate=found,
        marks=marks,
        looks=looks,
        starts=('tank.fill.start()\n' if stops is not None else '')
        + ''.join(f'ops.look{i}.start()\n' for i in range(len(times))),
    )
    compiled = compile_text(text, UNITS)
    return compiled.program, replace(compiled.configuration, method=method)


def marks(record, program, count, marks=MARKS):
    """What the stages wrote: {mark: [its value of each stage]}, in L (a rate times 1 h)."""
    keys = [Key('ops', (f'{mark}{i}',)) for mark in marks for i in range(count)]
    found = [reading.values[0] for reading in read(record, program, keys, [float(END)])]
    return {mark: found[k * count : (k + 1) * count] for k, mark in enumerate(marks)}


def oracle_marks(program, configuration, count, marks=MARKS):
    oracle, failure = run_of(program, configuration)
    assert failure is None
    return {
        mark: [value_at(oracle, program, Key('ops', (f'{mark}{i}',)), END) for i in range(count)]
        for mark in marks
    }


def expected(name, write):
    """{mark: [its value at each stage]} by the rule (see the module)."""
    _, _, _, before, after, _ = READS[name]
    factor = WRITES[write][1]
    request = [(before if at < ROOT else after) * factor for at in STAGES]
    # The actual rate that a stage reads before the moment decides: the answer that the flows shared
    # where the run arrived, which at the root is that of the step into the moment, and which reads the
    # factor before the first stage wrote it.
    shared = [(before if at <= ROOT else after) * (factor if i else 1) for i, at in enumerate(STAGES)]
    return {
        'r': request,
        'y': request,
        'g': [1 if value > 0.5 else 0 for value in request],
        'a': shared,
        'n': request,
        'b': request,
    }


def banded(name, write):
    """The formula beside the request that is no rate (`box.seen`) at each stage: it reads the switch
    with its band, so its two sides are equal inside the band."""
    _, _, _, before, after, equal = READS[name]
    factor = WRITES[write][1]
    return [
        (equal if abs(at - ROOT) <= 2 * HALF else before if at < ROOT else after) * factor for at in STAGES
    ]


@pytest.mark.parametrize('method', [None, 'sparse'], ids=['default', 'sparse'])
@pytest.mark.parametrize('write', WRITES)
@pytest.mark.parametrize('name', READS)
def test_a_stage_reads_the_side_of_a_rate_that_its_step_uses(name, write, method):
    """Each stage reads the request, the relay and the guard on the side in force: the side from which
    the tank comes before the root, the side to which it crosses from the root on; and after the moment
    decides, the same side, which is the request that the record gives at that time. The oracle reads
    the same values."""
    program, configuration = model(name, write, method=method)
    record = run(program, configuration)
    assert record.failure is None
    found = marks(record, program, len(STAGES))
    answer = expected(name, write)
    assert found == {mark: [float(value) for value in values] for mark, values in answer.items()}
    request = read(record, program, [Key('box', ('add', 'request'))], [float(at) for at in STAGES])[0]
    assert list(request.values) == [float(value) for value in answer['n']]
    seen = marks(record, program, len(STAGES), 's')['s']
    assert seen == [float(value) for value in banded(name, write)]
    assert oracle_marks(program, configuration, len(STAGES), MARKS + 's') == {
        **answer,
        's': banded(name, write),
    }


@pytest.mark.parametrize('side', [-1, 1], ids=['before-the-root', 'past-the-root'])
@pytest.mark.parametrize('name', READS)
def test_a_read_before_the_moment_decides_gives_the_side_of_the_step_into_it(name, side):
    """The fill of the tank ends at a stage half a band before or past the root, inside the band, where a
    stage reads the request. Before the moment decides, the read gives the side that the step into the
    moment held; after it, the two sides of the switch are equal, as the step from there reads them, and
    the record gives the request so at that time. The oracle reads the same values."""
    _, _, _, before, after, equal = READS[name]
    at = ROOT + side * HALF
    program, configuration = model(name, 'none', stops=at, times=(at,))
    record = run(program, configuration)
    assert record.failure is None
    held = before if side < 0 else after
    answer = {'r': [held], 'y': [held], 'g': [1 if held else 0], 'a': [held], 'n': [equal], 'b': [equal]}
    assert marks(record, program, 1) == {
        mark: [float(value) for value in values] for mark, values in answer.items()
    }
    request = read(record, program, [Key('box', ('add', 'request'))], [float(at)])[0]
    assert list(request.values) == [float(equal)]
    assert oracle_marks(program, configuration, 1) == answer


def rising(line, at):
    """The model of a request that `ops.line` steps, with the tank rising from 0 L, and a stage at `at`
    that writes `line` into `ops.line`, then reads."""
    marks_text = ''.join(f'    {mark}0: L = 0 L\n' for mark in 'ryganbs')
    text = MODEL.format(
        members='',
        start=0,
        fill=MOVES.format(ends='SOURCE -> this.level'),
        rate='(1 L/h if tank.level < ops.line else 0 L/h)',
        marks=marks_text,
        looks=LOOK.format(i=0, at=decimal(at), write=f'            ops.line = {line} L\n'),
        starts='ops.look0.start()\n',
    )
    compiled = compile_text(text, UNITS)
    return compiled.program, compiled.configuration


@pytest.mark.parametrize('line', ['1000', '1000.0000001'])
def test_a_stage_that_changes_the_compared_value_inside_the_band_reads_the_side_of_the_step_into_the_moment(
    line,
):
    """The request steps from 1 L/h to 0 L/h where the rising tank passes `ops.line`. A stage half a band
    before the root writes the line, then reads the request: it reads the side that the step into the
    moment held, 1 L/h. Where the stage wrote the line that was there, the moment keeps that side; where
    it moved the line inside the band, the moment decides the band, where `<` does not hold (rule 3 of
    change 29), so a read after the decision gives 0 L/h, as the record does. The oracle reads the same
    values."""
    at = ROOT - HALF
    program, configuration = rising(line, at)
    record = run(program, configuration)
    assert record.failure is None
    kept = 1 if line == '1000' else 0
    answer = {'r': [1], 'y': [1], 'g': [1], 'a': [1], 'n': [kept], 'b': [kept]}
    found = marks(record, program, 1)
    assert found == {mark: [float(value) for value in values] for mark, values in answer.items()}
    request = read(record, program, [Key('box', ('add', 'request'))], [float(at)])[0]
    assert list(request.values) == [float(kept)]
    assert oracle_marks(program, configuration, 1) == answer


@pytest.mark.parametrize('step', [0, 1], ids=['opening', 'after-the-decision'])
@pytest.mark.parametrize('at', [ROOT - HALF / 5, ROOT, ROOT + HALF / 5], ids=['before', 'root', 'past'])
@pytest.mark.parametrize('name', READS)
def test_a_run_stopped_at_a_stage_inside_the_band_resumes_to_the_reads_of_the_run_that_did_not_stop(
    name, at, step
):
    """The run stops at the stage (or at its second step) inside the band, before it reads, and resumes
    from its checkpoint file or in place: the record and what the stages read are those of the run that
    did not stop, bit for bit, and the rule's (`expected`)."""
    program, configuration = model(name, 'double')
    straight = run(program, configuration)
    found = marks(straight, program, len(STAGES))
    answer = expected(name, 'double')
    assert found == {mark: [float(value) for value in values] for mark, values in answer.items()}
    index = STAGES.index(at)
    machine = Run(Plan.of(program, configuration), (Breakpoint(f'ops.look{index}.step[{step}]'),))
    stopped = machine.run()
    assert isinstance(stopped, Checkpoint)
    assert stopped.stop.t == float(at)
    for resumed in (resume(program, loads(dumps(stopped))), machine.resume()):
        assert resumed == straight
        assert marks(resumed, program, len(STAGES)) == found


def declared(op):
    """`s` fills (or drains) at 1 L/h and meets 1000 L at 1000 h. A declared solver gives the flow into `t2`
    its request: 2 L/h while `s.water <op> 1000 L` holds, else 1 L/h. The request reads what moves, so the
    set of the solver moves (`MOVING_DECLARED`). A stage at each time of `STAGES` reads the request, and its
    second step reads it again after the moment decides."""
    b = Builder(UNITS)
    ends = (this.water, SINK) if falls(op) else (SOURCE, this.water)
    b.entity(
        's', value('water', 'L', 2000 if falls(op) else 0, lower=0), flow('pipe', *ends, request=q(1, 'L/h'))
    )
    request = formula(ifelse(comparison_of(op), q(2, 'L/h'), q(1, 'L/h')))
    share = solver('share', given('out', named('t2').feed), solve_for(local.out.actual_rate))
    b.entity('t2', value('water', 'L', 0, lower=0), flow('feed', SOURCE, this.water, request=request), share)
    looks = []
    for i, at in enumerate(STAGES):
        reads = named('t2').feed.request * q(1, 'h')
        looks.append(
            event(
                f'look{i}',
                after(q(float(at), 'h'), assign(getattr(this, f'r{i}'), reads)),
                after(q(0, 'h'), assign(getattr(this, f'n{i}'), reads)),
            )
        )
    marks_of = [value(f'{mark}{i}', 'L', 0) for i in range(len(STAGES)) for mark in 'rn']
    b.entity('ops', *marks_of, *looks)
    b.setup(*(start(getattr(named('ops'), f'look{i}')) for i in range(len(STAGES))))
    return b.finish(), Configuration(Request(1001))


@pytest.mark.parametrize('op', ['<=', '<', '>=', '>'])
def test_a_stage_reads_the_request_that_a_moving_solver_gives_on_the_side_that_its_step_uses(op):
    program, configuration = declared(op)
    assert methods_at_the_horizon(program, configuration, 't2.feed') == [MOVING_DECLARED]
    record = run(program, configuration)
    assert record.failure is None
    before = 2 if holds_before(op) else 1
    request = [before if at < ROOT else 3 - before for at in STAGES]
    answer = {'r': request, 'n': request}
    assert marks(record, program, len(STAGES), 'rn') == {
        mark: [float(value) for value in values] for mark, values in answer.items()
    }
    assert oracle_marks(program, configuration, len(STAGES), 'rn') == answer


# ---- the six methods: the record, a read of the run and the slope of the stock agree ---------------------

# Half a band before the root, a fifth of a band before and past it, and past the band.
THREE = (ROOT - HALF, ROOT - 2 * HALF / 5, ROOT + 2 * HALF / 5, ROOT + 3 * HALF)
DELTA = HALF / 10  # the step of the slope of `t2` from its recorded levels
SLOPE = 1e-3  # in L/h: the roundoff of a slope over DELTA of a level near 2000 L; the sides differ by 1 L/h


def six(op, *, method=None, stops=None, drains=False, keyed=False, solved=False):
    """`s` fills (or drains) at 1 L/h and meets 1000 L at 1000 h, or its fill ends at `stops`. The flow into
    `t2` requests 2 L/h while `s.water <op> 1000 L` holds, else 1 L/h; or (`keyed`) the price of the
    member that a keyed read by the time selects, 1 L/h from 0 h and 2 L/h from 1000 h, the key times. A
    declared solver gives the flow its request (`solved`), and an outflow of 0.5 L/h drains `t2`
    (`drains`). A stage at each time of `THREE` writes `ops.mark` and then reads the request (`r`), and
    its second step reads it again after the moment decides (`n`)."""
    b = Builder(UNITS)
    ends = (this.water, SINK) if falls(op) else (SOURCE, this.water)
    pipe = flow('pipe', *ends, request=q(1, 'L/h'))
    level = value('water', 'L', 2000 if falls(op) else 0, lower=0)
    b.entity('s', level, pipe if stops is None else event('fill', pipe, after(q(float(stops), 'h'))))
    if keyed:
        tier = b.template('Tier', input_('begins', 'h', 0), input_('price', '', 1))
        b.member(tier, 'k0', begins=q(0, 'h'), price=1)
        b.member(tier, 'k1', begins=q(1000, 'h'), price=2)
        request = formula(tier.instances.by('begins').at(t).price * q(1, 'L/h'))
    else:
        request = formula(ifelse(comparison_of(op), q(2, 'L/h'), q(1, 'L/h')))
    parts = [value('water', 'L', 100, lower=0), flow('feed', SOURCE, this.water, request=request)]
    if drains:
        parts.append(flow('drain', this.water, SINK, request=q(0.5, 'L/h')))
    if solved:
        parts.append(solver('share', given('out', named('t2').feed), solve_for(local.out.actual_rate)))
    b.entity('t2', *parts)
    looks = []
    for i, at in enumerate(THREE):
        reads = named('t2').feed.request * q(1, 'h')
        looks.append(
            event(
                f'look{i}',
                after(q(float(at), 'h'), assign(this.mark, i + 1), assign(getattr(this, f'r{i}'), reads)),
                after(q(0, 'h'), assign(getattr(this, f'n{i}'), reads)),
            )
        )
    marks = (value(f'{mark}{i}', 'L', 0) for i in range(len(THREE)) for mark in 'rn')
    b.entity('ops', value('mark', '', 0), *marks, *looks)
    fill = (start(named('s').fill),) if stops is not None else ()
    b.setup(*fill, *(start(getattr(named('ops'), f'look{i}')) for i in range(len(THREE))))
    return b.finish(), Configuration(Request(1002), method=method)


# id: (the comparison, or None for the keyed read by the time; the method that the configuration names;
# whether an outflow drains `t2`; whether a declared solver gives the flow its request; the method of the
# set of the flow at the horizon).
CROSSES = (
    {f'sparse{op}': (op, SPARSE, False, False, SPARSE) for op in ('<=', '<', '>=', '>')}
    | {f'closed-form{op}': (op, None, False, False, COMPONENT) for op in ('<=', '<', '>=', '>')}
    | {f'moving-declared{op}': (op, None, False, True, MOVING_DECLARED) for op in ('<=', '<', '>=', '>')}
    | {
        'family': (None, None, False, False, FAMILY),
        'lines': (None, None, True, False, LINES),
        'declared': (None, None, False, True, DECLARED),
    }
)
STOPS_AT = (
    {f'sparse{op}': (op, SPARSE, False, False, SPARSE) for op in ('<=', '<', '>=', '>')}
    | {f'closed-form{op}': (op, COMPONENT, False, False, COMPONENT) for op in ('<=', '<', '>=', '>')}
    | {f'family{op}': (op, None, False, False, FAMILY) for op in ('<=', '<', '>=', '>')}
    | {f'lines{op}': (op, None, True, False, LINES) for op in ('<=', '<', '>=', '>')}
    | {f'declared{op}': (op, None, False, True, DECLARED) for op in ('<=', '<', '>=', '>')}
)


def agree(program, configuration, flow, answer, drains):
    """At each time of `THREE`, the record of the request, the stage that reads it, the read after the
    moment decides, and the slope of `t2` from its recorded levels over `DELTA` from there (less the outflow)
    give `answer`, and the oracle gives the record and the reads exactly."""
    record = run(program, configuration)
    assert record.failure is None
    request, water = Key('t2', ('feed', 'request')), Key('t2', ('water',))
    times = [float(at) for at in THREE]
    assert list(read(record, program, [request], times)[0].values) == [float(value) for value in answer['n']]
    found = marks(record, program, len(THREE), 'rn')
    assert found == {
        'r': [float(value) for value in answer['r']],
        'n': [float(value) for value in answer['n']],
    }
    levels = read(record, program, [water], [x for at in THREE for x in (float(at), float(at + DELTA))])[0]
    slopes = [
        (levels.values[2 * i + 1] - levels.values[2 * i]) / float(DELTA) + (0.5 if drains else 0)
        for i in range(len(THREE))
    ]
    assert all(abs(slope - value) <= SLOPE for slope, value in zip(slopes, answer['n'], strict=True)), slopes
    oracle, failure = run_of(program, configuration)
    assert failure is None
    assert [value_at(oracle, program, request, at) for at in THREE] == answer['n']
    assert oracle_marks(program, configuration, len(THREE), 'rn') == {'r': answer['r'], 'n': answer['n']}
    return record


@pytest.mark.parametrize('case', CROSSES)
def test_on_each_method_a_value_that_crosses_a_switch_gives_one_rate_to_the_record_a_read_and_the_stock(case):
    """The value that the switch compares crosses its root: the tank on the methods that move, the time
    at a key time of a keyed read by the time on those that hold their values (a set whose rates move
    is on a method that moves). Before the root the request is the side from which the value comes, and
    from the root on the side to which it crosses, whether the record, a stage or the stage after the
    decision reads it, also after a write of the stage, and the stock that it fills moves at that rate. A
    rate reads a keyed read by the time at its key time, as its step does, also inside the band of the
    key."""
    op, method, drains, solved, at_the_horizon = CROSSES[case]
    program, configuration = six(op or '<=', method=method, drains=drains, keyed=op is None, solved=solved)
    assert methods_at_the_horizon(program, configuration, 't2.feed') == [at_the_horizon]
    if op is None:
        request = [1 if at < ROOT else 2 for at in THREE]
    else:
        before = 2 if holds_before(op) else 1
        request = [before if at < ROOT else 3 - before for at in THREE]
    agree(program, configuration, 't2.feed', {'r': request, 'n': request}, drains)


@pytest.mark.parametrize('stop', [ROOT - HALF, ROOT + HALF], ids=['before-the-root', 'past-the-root'])
@pytest.mark.parametrize('case', STOPS_AT)
def test_on_each_method_a_value_that_stops_inside_the_band_gives_one_rate_to_the_record_a_read_and_the_stock(
    case, stop
):
    """The fill of the tank ends half a band before or past the root, inside the band. Up to there, the
    request is the side from which the tank comes, or to which it crossed; from there, the two sides of
    the switch are equal (2 L/h where `<=` or `>=` holds on them, else 1 L/h), on the method that the
    configuration names or that the set holds then: the record, the stage after the decision and the
    slope of the stock give that, and a stage at the time of the stop, before the decision, the side of
    the step into it."""
    op, method, drains, solved, at_the_horizon = STOPS_AT[case]
    program, configuration = six(op, method=method, stops=stop, drains=drains, solved=solved)
    assert methods_at_the_horizon(program, configuration, 't2.feed') == [at_the_horizon]
    before = 2 if holds_before(op) else 1
    equal = 2 if op in ('<=', '>=') else 1
    held = [before if at < ROOT else 3 - before for at in THREE]
    after_decision = [equal if at >= stop else side for at, side in zip(THREE, held, strict=True)]
    opening = [equal if at > stop else side for at, side in zip(THREE, held, strict=True)]
    agree(program, configuration, 't2.feed', {'r': opening, 'n': after_decision}, drains)


# ---- a keyed read by the time in each kind of rate ---------------------------------------------------

# Before the key time (half a band and a fifth of a band), at it and a fifth of a band past it.
KEYED = (ROOT - HALF, ROOT - HALF / 5, ROOT, ROOT + HALF / 5)


def keyed(kind):
    """A rate of the kind `kind` (`flow`: the request of a flow; `occurrence`: the request of a flow of
    an occurrence; `end`: the request of the outflow of a stock) is the price of the member that a keyed
    read by the time selects, in L/h: 1 from 0 h and 2 from 1000 h, the key time. A stage at each time of
    `KEYED` writes `ops.mark` and then reads the rate (`r`)."""
    b = Builder(UNITS)
    tier = b.template('Tier', input_('begins', 'h', 0), input_('price', '', 1))
    b.member(tier, 'k0', begins=q(0, 'h'), price=1)
    b.member(tier, 'k1', begins=q(1000, 'h'), price=2)
    rate = formula(tier.instances.by('begins').at(t).price * q(1, 'L/h'))
    if kind == 'flow':
        b.entity('t2', value('water', 'L', 100, lower=0), flow('feed', SOURCE, this.water, request=rate))
        reads, key = named('t2').feed.request, Key('t2', ('feed', 'request'))
    elif kind == 'occurrence':
        pipe = flow('pipe', SOURCE, this.water, request=rate)
        b.entity('t2', value('water', 'L', 100, lower=0), event('deliver', pipe, after(q(1001, 'h'))))
        reads = named('t2').deliver.occurrences.at(t).pipe.request
        key = Key('t2.deliver#0', ('pipe', 'request'))
    else:
        water = value('water', 'L', 5000, lower=0, outflow=endpoint(request=rate))
        b.entity('t2', water, flow('out', this.water, SINK, request=q(5, 'L/h')))
        reads, key = named('t2').water.outflow.request, Key('t2', ('water', 'outflow', 'request'))
    looks = (
        event(
            f'look{i}',
            after(
                q(float(at), 'h'), assign(this.mark, i + 1), assign(getattr(this, f'r{i}'), reads * q(1, 'h'))
            ),
        )
        for i, at in enumerate(KEYED)
    )
    b.entity('ops', value('mark', '', 0), *(value(f'r{i}', 'L', 0) for i in range(len(KEYED))), *looks)
    deliver = (start(named('t2').deliver),) if kind == 'occurrence' else ()
    b.setup(*deliver, *(start(getattr(named('ops'), f'look{i}')) for i in range(len(KEYED))))
    return b.finish(), Configuration(Request(1002)), key


@pytest.mark.parametrize('kind', ['flow', 'occurrence', 'end'])
def test_a_rate_reads_a_keyed_read_by_the_time_at_its_key_time(kind):
    """A rate reads a keyed read by the time at its key time, as its step does, also inside the band of
    the key before it: the record, a stage after a write of the stage, and the oracle give 1 L/h before
    1000 h and 2 L/h from there."""
    program, configuration, key = keyed(kind)
    answer = [1 if at < ROOT else 2 for at in KEYED]
    record = run(program, configuration)
    assert record.failure is None
    assert list(read(record, program, [key], [float(at) for at in KEYED])[0].values) == answer
    assert marks(record, program, len(KEYED), 'r') == {'r': answer}
    oracle, failure = run_of(program, configuration)
    assert failure is None
    assert [value_at(oracle, program, key, at) for at in KEYED] == answer
    assert oracle_marks(program, configuration, len(KEYED), 'r') == {'r': answer}
