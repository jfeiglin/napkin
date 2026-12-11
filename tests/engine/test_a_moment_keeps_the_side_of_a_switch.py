"""A moment inside the band of a switch keeps the side that the step before held where the step after
continues the motion of the step before, and the switch changes at its root, also where the moment builds
the set of the switch again. Where the moment stops the difference of the switch, or turns it, the step
starts on the band, where the two sides are equal (docs/engine/methods.md, "Branches and the comparison
band"; docs/language/numerics.md, "The band rule" and "Intervals and bounds").

A tank moves at 1 L/h and meets 1000 L at 1000 h. A flow fills a box at a rate that a switch of the tank's
level steps, times `ops.factor`: a comparison (`<=` and `>` with the tank rising from 0 L, `<` and `>=`
with it falling from 2000 L), a membership, the key of a keyed read against the key of a member, or the
order of two keys of a keyed read. The band of the switch at 1000 L is 1e-9 times 1000 L, 1e-6 L, so the
tank is in the band for 1e-6 h on each side of 1000 h. A stage comes half a band before or past 1000 h.
It writes the factor, which the flow reads: its own value (1), which changes nothing, or 2, which builds
the set of the flow again. Or it writes a mark, which no rate reads. The tank goes on moving, so the step
from the stage holds the side from which the tank comes, up to the root, and the side to which it
crossed, past the root. Where the moment read the switch as tied in its band instead, the switch changed
at the exit from the band, 1e-6 h past the root, and the box took up to 2e-6 L more or less.

Where the tank stops at the stage, inside the band, or where a stage there sets its net rate to zero or
turns it, the switch reads the two sides as equal from the stage, to the exit from the band.

A tank with the upper bound 1000 L follows the same rule at its bound. Where a stage inside the band of
the bound leaves its motion as it was, the tank goes on to its bound and meets it at its root, whether
or not the stage builds its set again; where the stage stops it there, it counts as on the bound. The
expected values come from the rule, by arithmetic, and the oracle (tests/reference) gives each
exactly."""

from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from itertools import pairwise

import pytest

from napkin.engine import read, run
from napkin.engine.timeline import Plan, Run, dumps, loads, resume
from napkin.engine.timeline.plan import DECLARED, FAMILY, LINES, MOVING_DECLARED, SPARSE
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
    ifelse,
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
from napkin.program.record import Key
from tests.comparison_bands import band
from tests.reference.from_program import run_of, value_at, values_at

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}
TOTAL = Key('box', ('total',))
ROOT = Fraction(1000)  # the time at which the tank meets 1000 L
HALF = band(1000, Configuration(Request(1)).numerics) / 2  # half the band of the switch, in h at 1 L/h
# The box takes the side of the switch at 1 L/h or 2 L/h, so a change of the switch at the exit from its
# band, not at its root, moves it by half a band or more: far more than the roundoff of a run.
ROUNDOFF = HALF / 1000
LATER = Fraction(10005, 10)  # the stage that comes after a tank that stops inside the band

MODEL = """scenario "A switch read again within its band"
    horizon 1001 h
{members}tank:
    level: L = {start} L
{fill}{box}ops:
    factor: number = 1
    mark: L = 0 L
    look = event():  @note
        after {look} h:
            this.{target} = {value}
{starts}ops.look.start()
record note: assumption "A stage inside the band of the switch."
"""
MOVES = """    flow fill: {ends}
        request = 1 L/h
"""
STOPS = """    fill = event():
        flow pipe: {ends}
            request = 1 L/h
        after {stop} h
"""
STORE = """box:
    total: L = 0 L
    flow add: SOURCE -> this.total
        request = formula({rate} * ops.factor)
"""
PIPE = """box:
    flow add: SOURCE -> SINK
        request = formula({rate} * ops.factor)
        capacity = 1000 L/h
"""
TIERS = """Tier:
    input threshold: L = 0 L
    input price = 1
k0: Tier
    threshold = 0 L
    price = 1
k1: Tier
    threshold = 1000 L
    price = 2
"""
RANKED = """Unit:
    input price = 1
    key: formula(L) = formula(tank.level)
u0: Unit
    price = 2
u1: Unit
    price = 1
    key = formula(fixed.level)
fixed:
    level: L = 1000 L
"""
RISING, FALLING = (0, 'SOURCE -> this.level'), (2000, 'this.level -> SINK')
KEY = 'Tier.instances.by(threshold).at(tank.level).price * 1 L/h'
RANK = 'Unit.instances.by(key).at(5000 L).price * 1 L/h'
# id: the rate that the switch steps, the members that it reads, how the tank moves, and the rate before
# the root, past it, and where the two sides of the switch are equal (`<=` and `>=` hold, `<` and `>` do
# not, the level is in the interval, the key at the level picks `k1`, and the later member `u1` wins a tie
# of the two keys), in L/h.
READS = {
    'le-rising': ('(1 L/h if tank.level <= 1000 L else 0 L/h)', '', RISING, 1, 0, 1),
    'gt-rising': ('(1 L/h if tank.level > 1000 L else 0 L/h)', '', RISING, 0, 1, 0),
    'lt-falling': ('(1 L/h if tank.level < 1000 L else 0 L/h)', '', FALLING, 0, 1, 0),
    'ge-falling': ('(1 L/h if tank.level >= 1000 L else 0 L/h)', '', FALLING, 1, 0, 1),
    'in-rising': ('(1 L/h if tank.level in [1000 L, 3000 L] else 0 L/h)', '', RISING, 0, 1, 1),
    'in-falling': ('(1 L/h if tank.level in [1000 L, 3000 L] else 0 L/h)', '', FALLING, 1, 0, 1),
    'key-rising': (KEY, TIERS, RISING, 1, 2, 2),
    'key-falling': (KEY, TIERS, FALLING, 2, 1, 2),
    'rank-rising': (RANK, RANKED, RISING, 1, 2, 1),
    'rank-falling': (RANK, RANKED, FALLING, 2, 1, 1),
}
# What the stage writes: the factor's own value, another value, or a mark that no rate reads; and the factor.
WRITES = {'same': ('factor', '1', 1), 'double': ('factor', '2', 2), 'none': ('mark', '1 L', 1)}
SIDES = {'before-the-root': -1, 'past-the-root': 1}


def stage_at(side):
    """The time of the stage: half a band before (-1) or past (1) the root."""
    return ROOT + side * HALF


def decimal(x):
    return Decimal(x.numerator) / Decimal(x.denominator)


def model(name, side, write, method=None, *, stops=False, pipe=False):
    """The program and the configuration of a read (`READS`): the tank moves through the stage, which
    writes at the band; or it stops there (`stops`), and the stage that writes comes later (`LATER`). The
    flow fills the box, or a pipe from SOURCE to SINK (`pipe`)."""
    rate, members, (level, ends), *_ = READS[name]
    target, written, _ = WRITES[write]
    stage = stage_at(side)
    text = MODEL.format(
        members=members,
        start=level,
        fill=(STOPS if stops else MOVES).format(ends=ends, stop=decimal(stage)),
        box=(PIPE if pipe else STORE).format(rate=rate),
        look=decimal(LATER if stops else stage),
        target=target,
        value=written,
        starts='tank.fill.start()\n' if stops else '',
    )
    found = compile_text(text, UNITS)
    return found.program, replace(found.configuration, method=method)


def integral(rates, look, factor, end):
    """The amount that a flow moves from 0 to `end`: at each rate of `rates` ((the time from which it
    holds, the rate), from 0 on), times the factor, which is 1 up to the stage at `look` and `factor`
    from there."""
    times = sorted({Fraction(0), end, *(at for at in (look, *(at for at, _ in rates)) if at < end)})
    total = Fraction(0)
    for a, b in pairwise(times):
        rate = [rate for at, rate in rates if at <= a][-1]
        total += (b - a) * rate * (1 if a < look else factor)
    return total


def rates_of(before, after, equal, side, stops):
    """The rates of a flow whose switch the tank meets at 1000 h, where the tank goes on through the stage
    (the switch changes at its root) or stops there (`stops`: from the stage, the two sides are equal)."""
    if not stops:
        return [(Fraction(0), before), (ROOT, after)]
    return [(Fraction(0), before), *([(ROOT, after)] if side > 0 else []), (stage_at(side), equal)]


def expected(name, side, write, *, stops=False):
    """The box at the horizon, 1001 h, by the rule. A tank that moves through the stage changes the switch
    at its root, whatever the stage writes. A tank that stops inside the band starts the step there on
    the band: the two sides of the switch are equal from the stage on."""
    _, _, _, before, after, equal = READS[name]
    look = LATER if stops else stage_at(side)
    rates = rates_of(before, after, equal, side, stops)
    return integral(rates, look, WRITES[write][2], Fraction(1001))


def check(program, configuration, answer):
    """The run gives the box `answer` at the horizon, to its roundoff, and the oracle gives it exactly."""
    record = run(program, configuration)
    assert record.failure is None
    (found,) = read(record, program, [TOTAL], [1001])[0].values
    assert abs(Fraction(found) - answer) <= ROUNDOFF, (found, float(answer))
    oracle, failure = run_of(program, configuration)
    assert failure is None
    assert value_at(oracle, program, TOTAL, 1001) == answer
    return record


@pytest.mark.parametrize('method', [None, 'sparse'], ids=['default', 'sparse'])
@pytest.mark.parametrize('write', WRITES)
@pytest.mark.parametrize('side', SIDES.values(), ids=SIDES)
@pytest.mark.parametrize('name', READS)
def test_a_stage_inside_the_band_leaves_the_switch_at_its_root(name, side, write, method):
    check(*model(name, side, write, method), expected(name, side, write))


@pytest.mark.parametrize('method', [None, 'sparse'], ids=['default', 'sparse'])
@pytest.mark.parametrize('write', WRITES)
@pytest.mark.parametrize('side', SIDES.values(), ids=SIDES)
@pytest.mark.parametrize('name', READS)
def test_a_level_that_stops_inside_the_band_starts_the_switch_on_the_band(name, side, write, method):
    """The tank stops at the stage, inside the band: the set of the flow is built again on a level that
    holds (on the family, by default), where the two sides of the switch are equal, and again at the
    later stage, which writes the factor."""
    program, configuration = model(name, side, write, method, stops=True)
    check(program, configuration, expected(name, side, write, stops=True))


def answers(record):
    """What a record holds of the run but the stage itself: each history but those of the values that the
    stage writes, and each entry of the trace but its commit."""
    written = {Key('ops', ('factor',)), Key('ops', ('mark',))}
    histories = tuple(history for history in record.histories if history.key not in written)
    trace = tuple(entry for entry in record.trace if entry.kind != 'commit')
    return histories, trace, record.failure


@pytest.mark.parametrize('pipe', [False, True], ids=['store', 'pipe'])
@pytest.mark.parametrize('stops', [False, True], ids=['moves', 'stops'])
@pytest.mark.parametrize('side', SIDES.values(), ids=SIDES)
@pytest.mark.parametrize('name', READS)
def test_a_write_of_the_value_that_is_there_gives_the_record_of_no_write(name, side, stops, pipe):
    """The stage writes the factor's own value: that changes nothing, so its moment builds no set again,
    and the run gives the record of the run whose stage writes nothing that a rate reads, bit for bit,
    with the box that the flow fills integrated across the moment, or with a pipe."""
    same = run(*model(name, side, 'same', stops=stops, pipe=pipe))
    none = run(*model(name, side, 'none', stops=stops, pipe=pipe))
    assert answers(same) == answers(none)


@pytest.mark.parametrize('stops', [False, True], ids=['moves', 'stops'])
@pytest.mark.parametrize('write', ['same', 'double'])
@pytest.mark.parametrize('side', SIDES.values(), ids=SIDES)
@pytest.mark.parametrize('name', READS)
def test_a_run_stopped_at_the_stage_resumes_to_the_record_of_the_run_that_did_not_stop(
    name, side, write, stops
):
    """The run stops at the stage that writes (and, where the tank stops, at the end of its fill too, inside
    the band) and resumes from its checkpoint file or in place: the record is that of the run that did
    not stop, bit for bit."""
    program, configuration = model(name, side, write, stops=stops)
    straight = run(program, configuration)
    stages = {'ops.look.step[0]': LATER if stops else stage_at(side)}
    if stops:
        stages['tank.fill.step[0]'] = stage_at(side)
    for stage, at in stages.items():
        machine = Run(Plan.of(program, configuration), (Breakpoint(stage),))
        stopped = machine.run()
        assert isinstance(stopped, Checkpoint)
        assert stopped.stop.t == float(at)
        assert resume(program, loads(dumps(stopped))) == straight
        assert machine.resume() == straight
    (found,) = read(straight, program, [TOTAL], [1001])[0].values
    answer = expected(name, side, write, stops=stops)
    assert abs(Fraction(found) - answer) <= ROUNDOFF, (found, float(answer))


# ---- the methods that the default chooses, and declared solvers ------------------------------------------


def methods_at_the_horizon(program, configuration, *flows):
    """The method of the set of each flow at the horizon."""
    machine = Run(Plan.of(program, configuration))
    machine.run()
    return [machine.ways.instance_of(name).method for name in flows]


def test_a_level_that_stops_leaves_the_flow_on_the_family_or_on_the_method_that_the_configuration_names():
    assert methods_at_the_horizon(*model('le-rising', 1, 'same', stops=True), 'box.add') == [FAMILY]
    assert methods_at_the_horizon(*model('le-rising', 1, 'same', 'sparse', stops=True), 'box.add') == [SPARSE]


OPS = {'<=': True, '<': True, '>=': False, '>': False}  # whether each comparison holds below 1000 L


def falls(op):
    """Whether the tests meet the switch of the comparison `op` with the level falling: `<` and `>=`."""
    return op in ('<', '>=')


def comparison_of(op):
    water = named('s').water
    return {
        '<=': water <= q(1000, 'L'),
        '<': water < q(1000, 'L'),
        '>=': water >= q(1000, 'L'),
        '>': water > q(1000, 'L'),
    }[op]


def holds_before(op):
    """Whether the comparison holds before the root: below 1000 L where the level rises, above where it
    falls."""
    return OPS[op] != falls(op)


def feed_of(op, side, stops):
    """The rates of the flow into `t2` (`rates_of`): 2 L/h while the comparison holds, else 1 L/h; where
    the two sides are equal, `<=` and `>=` hold."""
    before = 2 if holds_before(op) else 1
    return rates_of(before, 3 - before, 2 if op in ('<=', '>=') else 1, side, stops)


@pytest.mark.parametrize('drains', [False, True], ids=['family', 'lines'])
@pytest.mark.parametrize('write', WRITES)
@pytest.mark.parametrize('side', SIDES.values(), ids=SIDES)
@pytest.mark.parametrize('op', OPS)
def test_held_lines_read_a_level_that_stops_inside_the_band_on_the_band(op, side, write, drains):
    """`s` fills (or drains) by the flow of an event that ends at the stage, inside the band; `t2` takes
    2 L/h while `s.water <op> 1000 L` holds, else 1 L/h, times `ops.factor`, which a stage at 1000.5 h
    writes. With an outflow of 0.5 L/h, `t2` is a set of the lines; else a set of the family. From the
    stage, the two sides of the comparison are equal."""
    b = Builder(UNITS)
    ends = (this.water, SINK) if falls(op) else (SOURCE, this.water)
    fill = event('fill', flow('pipe', *ends, request=q(1, 'L/h')), after(q(float(stage_at(side)), 'h')))
    b.entity('s', value('water', 'L', 2000 if falls(op) else 0, lower=0), fill)
    parts = [value('water', 'L', 100, lower=0)]
    if drains:
        parts.append(flow('out', this.water, SINK, request=q(0.5, 'L/h')))
    b.entity('t2', *parts)
    request = formula(ifelse(comparison_of(op), q(2, 'L/h'), q(1, 'L/h')) * named('ops').factor)
    b.entity('feed', flow('pipe', SOURCE, named('t2').water, request=request))
    target, _, factor = WRITES[write]
    look = event('look', after(q(float(LATER), 'h'), assign(getattr(this, target), factor)))
    b.entity('ops', value('factor', '', 1), value('mark', '', 0), look)
    b.setup(start(named('s').fill), start(named('ops').look))
    program, configuration = b.finish(), Configuration(Request(1002))
    record = run(program, configuration)
    assert record.failure is None
    assert methods_at_the_horizon(program, configuration, 'feed.pipe') == [LINES if drains else FAMILY]
    end = Fraction(1002)
    answer = 100 + integral(feed_of(op, side, True), LATER, factor, end)
    if drains:
        answer -= end / 2
    key = Key('t2', ('water',))
    (found,) = read(record, program, [key], [1002])[0].values
    assert abs(Fraction(found) - answer) <= ROUNDOFF, (found, float(answer))
    oracle, failure = run_of(program, configuration)
    assert failure is None
    assert values_at(oracle, program, [key], [end])[key][0] == answer


def solved(op, side, write=None):
    """`s` fills (or drains) at 1 L/h and meets 1000 L at 1000 h. A declared solver gives the flow into `t2`
    its greatest rate under (2 L/h if `s.water <op> 1000 L` holds, else 1 L/h) times `ops.factor`. With
    `write`, `s` moves on, and a stage half a band before or past the root writes the factor or a mark:
    the problem reads what moves. Without, `s` stops at that time, inside the band, and the problem reads
    nothing that moves from there."""
    b = Builder(UNITS)
    ends = (this.water, SINK) if falls(op) else (SOURCE, this.water)
    at = after(q(float(stage_at(side)), 'h'))
    fill = flow('pipe', *ends, request=q(1, 'L/h'))
    level = value('water', 'L', 2000 if falls(op) else 0, lower=0)
    b.entity('s', level, fill if write is not None else event('fill', fill, at))
    limit = ifelse(comparison_of(op), q(2, 'L/h'), q(1, 'L/h')) * named('ops').factor
    share = solver(
        'share',
        given('out', named('t2').feed),
        solve_for(local.out.actual_rate),
        constraint(local.out.actual_rate <= limit),
        maximize(local.out.actual_rate),
    )
    b.entity(
        't2', value('water', 'L', 0, lower=0), flow('feed', SOURCE, this.water, request=q(4, 'L/h')), share
    )
    if write is None:
        b.entity('ops', value('factor', '', 1))
        b.setup(start(named('s').fill))
    else:
        target, _, factor = WRITES[write]
        look = event('look', after(q(float(stage_at(side)), 'h'), assign(getattr(this, target), factor)))
        b.entity('ops', value('factor', '', 1), value('mark', '', 0), look)
        b.setup(start(named('ops').look))
    return b.finish(), Configuration(Request(1002))


def check_t2(program, configuration, answer):
    """The run gives `t2` the amount `answer` at 1002 h, to its roundoff, and the oracle gives it exactly."""
    record = run(program, configuration)
    assert record.failure is None
    key = Key('t2', ('water',))
    (found,) = read(record, program, [key], [1002])[0].values
    assert abs(Fraction(found) - answer) <= ROUNDOFF, (found, float(answer))
    oracle, failure = run_of(program, configuration)
    assert failure is None
    assert values_at(oracle, program, [key], [Fraction(1002)])[key][0] == answer


@pytest.mark.parametrize('write', WRITES)
@pytest.mark.parametrize('side', SIDES.values(), ids=SIDES)
@pytest.mark.parametrize('op', OPS)
def test_a_moving_solver_keeps_the_side_where_a_stage_builds_its_set_again(op, side, write):
    program, configuration = solved(op, side, write)
    assert methods_at_the_horizon(program, configuration, 't2.feed') == [MOVING_DECLARED]
    answer = integral(feed_of(op, side, False), stage_at(side), WRITES[write][2], Fraction(1002))
    check_t2(program, configuration, answer)


@pytest.mark.parametrize('side', SIDES.values(), ids=SIDES)
@pytest.mark.parametrize('op', OPS)
def test_a_held_solver_reads_a_level_that_stops_inside_the_band_on_the_band(op, side):
    program, configuration = solved(op, side)
    assert methods_at_the_horizon(program, configuration, 't2.feed') == [DECLARED]
    end = Fraction(1002)
    check_t2(program, configuration, integral(feed_of(op, side, True), end, 1, end))


@pytest.mark.parametrize('method', [None, 'sparse'], ids=['default', 'sparse'])
@pytest.mark.parametrize('side', SIDES.values(), ids=SIDES)
@pytest.mark.parametrize('op', OPS)
def test_a_store_that_empties_inside_the_band_starts_a_segment_on_the_side_that_its_step_held(
    op, side, method
):
    """A segment that starts inside the band at an event of the set itself, between moments: `t3` drains
    into `t2` at 1 L/h and empties half a band before or past the root, where `s` meets 1000 L. `t2`
    takes 2 L/h more while `s.water <op> 1000 L` holds, else 1 L/h."""
    b = Builder(UNITS)
    ends = (named('s').water, SINK) if falls(op) else (SOURCE, named('s').water)
    empties = stage_at(side)
    b.entity('s', value('water', 'L', 2000 if falls(op) else 0, lower=0))
    b.entity('fill', flow('pipe', *ends, request=q(1, 'L/h')))
    b.entity('t2', value('water', 'L', 0, lower=0))
    b.entity('t3', value('water', 'L', empties, lower=0))
    request = formula(ifelse(comparison_of(op), q(2, 'L/h'), q(1, 'L/h')))
    b.entity('feed', flow('pipe', SOURCE, named('t2').water, request=request))
    b.entity('drain', flow('pipe', named('t3').water, named('t2').water, request=q(1, 'L/h')))
    configuration = Configuration(Request(1002), method=method)
    end = Fraction(1002)
    check_t2(b.finish(), configuration, integral(feed_of(op, side, False), end, 1, end) + empties)


# ---- the probe of W22: a second store whose rate reads the switch ---------------------------------------


def probe(op, side, write):
    """The program of the probe of W22 (`side_probe2.py`): the store `s` fills at 1 L/h and meets 1000 L
    at 1000 h; `t2` fills at 2 L/h times `ops.factor` while `s.water <op> 1000 L` holds, else at 1 L/h
    times it; a stage half a band before or past 1000 h writes the factor: its own value, or 2."""
    b = Builder(UNITS)
    b.entity('s', value('water', 'L', 0, lower=0))
    b.entity('t2', value('water', 'L', 0, lower=0))
    b.entity('fill', flow('pipe', SOURCE, named('s').water, request=q(1, 'L/h')))
    request = formula(ifelse(comparison_of(op), q(2, 'L/h'), q(1, 'L/h')) * named('ops').factor)
    b.entity('feed', flow('pipe', SOURCE, named('t2').water, request=request))
    written = {'same': 1, 'double': 2}[write]
    stage = after(q(float(stage_at(side)), 'h'), assign(this.factor, written))
    b.entity('ops', value('factor', '', 1), event('look', stage))
    b.setup(start(named('ops').look))
    return b.finish(), Configuration(Request(1002))


@pytest.mark.parametrize('write', ['same', 'double'])
@pytest.mark.parametrize('side', SIDES.values(), ids=SIDES)
@pytest.mark.parametrize('op', OPS)
def test_the_probe_of_a_stage_that_writes_what_the_flow_reads_runs_as_the_oracle_does(op, side, write):
    program, configuration = probe(op, side, write)
    record = run(program, configuration)
    oracle, failure = run_of(program, configuration)
    assert record.failure is None and failure is None
    key = Key('t2', ('water',))
    exact = values_at(oracle, program, [key], [Fraction(1002)])[key][0]
    (found,) = read(record, program, [key], [1002])[0].values
    assert abs(Fraction(found) - exact) <= ROUNDOFF, (found, float(exact))


# ---- a stage that changes the motion of the tank inside the band ------------------------------------------

MOTION = """scenario "A stage that changes the motion of a switch inside its band"
    horizon 1001 h
{members}tank:
    level: L = 0 L{bound}
    cap: L/h = 3 L/h
    flow fill: SOURCE -> this.level
        request = formula(min(this.cap, 1 L/h))
    flow spill: this.level -> SINK
        request = formula(ops.spill)
box:
    total: L = 0 L
    flow add: SOURCE -> this.total
        request = formula({rate})
ops:
    spill: L/h = 0 L/h
    mark: L = 0 L
    look = event():
        after {look} h:
            {write}
{starts}"""
RISES = [name for name, found in READS.items() if found[2] == RISING]
# What the stage writes to the spill of the tank, and the net rate of the tank from there, in L/h.
SPILLS = {
    'goes-on': ('0.5 L/h', Fraction(1, 2)),
    'stops': ('1 L/h', Fraction(0)),
    'turns': ('2 L/h', Fraction(-1)),
}


def motion_rates(name, side, net):
    """The rates of the flow of a read (`READS`) where the tank rises at 1 L/h up to the stage and moves at
    `net` from there. Where it goes on rising, the switch changes at its root, 1000 L. Where it stops or
    turns, the two sides are equal from the stage; where it turns, up to the exit from the band below,
    one band (2 * HALF) under 1000 L."""
    _, _, _, before, after, equal = READS[name]
    stage = stage_at(side)  # the time of the stage, and the level of the tank there in L
    if net > 0:
        return [(Fraction(0), before), (ROOT if side > 0 else stage + (ROOT - stage) / net, after)]
    rates = [(Fraction(0), before), *([(ROOT, after)] if side > 0 else []), (stage, equal)]
    if net < 0:
        rates.append((stage + (stage - (ROOT - 2 * HALF)) / -net, before))
    return rates


def motion_model(name, side, write, method):
    rate, members, *_ = READS[name]
    text = MOTION.format(
        members=members,
        bound='',
        rate=rate,
        look=decimal(stage_at(side)),
        write=write,
        starts='ops.look.start()\n',
    )
    found = compile_text(text, UNITS)
    return found.program, replace(found.configuration, method=method)


@pytest.mark.parametrize('method', [None, 'sparse'], ids=['default', 'sparse'])
@pytest.mark.parametrize('spill', SPILLS)
@pytest.mark.parametrize('side', SIDES.values(), ids=SIDES)
@pytest.mark.parametrize('name', RISES)
def test_a_stage_that_stops_or_turns_the_tank_inside_the_band_starts_the_switch_on_the_band(
    name, side, spill, method
):
    """The stage writes a spill from the tank, which builds the set of the tank again: half of its fill
    (the tank goes on rising, at 0.5 L/h, and the switch keeps its side to its root), all of it (the net
    rate of the tank is zero, as at a spillway) or twice it (the tank turns, at -1 L/h)."""
    written, net = SPILLS[spill]
    program, configuration = motion_model(name, side, f'this.spill = {written}', method)
    check(program, configuration, integral(motion_rates(name, side, net), ROOT, 1, Fraction(1001)))


# ---- a tank that meets its bound inside the band of the switch -------------------------------------------

BOUND = ' in [, 1000 L]'
LEVEL = Key('tank', ('level',))
# What a stage half a band before 1000 h writes, inside the band of the bound of the tank: the cap that its
# fill reads (the set of the tank is built again, at the same rate), a mark that no rate reads, or nothing.
STAGES = {'cap': 'tank.cap = 4 L/h', 'mark': 'ops.mark = 1 L', 'none': None}


def bound_model(name, write, method):
    """The program of `motion_model` with the upper bound 1000 L on the tank, and the stage that writes
    `write`, or none."""
    rate, members, *_ = READS[name]
    text = MOTION.format(
        members=members,
        bound=BOUND,
        rate=rate,
        look=decimal(stage_at(-1)),
        write=write or 'ops.mark = 1 L',
        starts='' if write is None else 'ops.look.start()\n',
    )
    found = compile_text(text, UNITS)
    return found.program, replace(found.configuration, method=method)


def bound_rates(name, net):
    """The rates of the flow of a read (`READS`) where the tank rises at 1 L/h up to the stage, half a band
    before 1000 h, and moves at `net` from there with the upper bound 1000 L. Where it goes on rising, it
    meets its bound at its root, and rests there, on the switch: the two sides are equal from there. Where
    it stops or turns, the switch is as without the bound (`motion_rates`)."""
    _, _, _, before, _, equal = READS[name]
    if net > 0:
        stage = stage_at(-1)
        return [(Fraction(0), before), (stage + (ROOT - stage) / net, equal)]
    return motion_rates(name, -1, net)


def check_level(record, program, configuration, at, level):
    """The tank holds `level` at the time `at`, to the roundoff of the run, and exactly in the oracle."""
    (found,) = read(record, program, [LEVEL], [float(at)])[0].values
    assert abs(Fraction(found) - level) <= ROUNDOFF, (found, float(level))
    oracle, failure = run_of(program, configuration)
    assert failure is None
    assert values_at(oracle, program, [LEVEL], [at])[LEVEL][0] == level


@pytest.mark.parametrize('method', [None, 'sparse'], ids=['default', 'sparse'])
@pytest.mark.parametrize('write', STAGES)
@pytest.mark.parametrize('name', RISES)
def test_a_tank_that_goes_on_inside_the_band_of_its_bound_meets_the_bound_at_its_root(name, write, method):
    """The tank has the upper bound 1000 L. Half a band before 1000 h, inside the band of the bound, a stage
    writes the cap that the fill reads, and the fill keeps its rate: the set of the tank is built again
    there; or the stage writes a mark that no rate reads; or there is no stage. The tank goes on rising, so
    it meets its bound at its root, 1000 h, in each, and rests there: from 1000 h the two sides of the
    switch are equal. Half way from the stage to the root, the tank is half a band from its bound."""
    program, configuration = bound_model(name, STAGES[write], method)
    record = check(program, configuration, integral(bound_rates(name, 1), ROOT, 1, Fraction(1001)))
    check_level(record, program, configuration, ROOT - HALF / 2, 1000 - HALF / 2)
    check_level(record, program, configuration, Fraction(1001), Fraction(1000))


def moved(record):
    """What a record holds of the tank and the box: their histories, and the entries of the trace of
    their parts (the stage has its own, as its occurrence and the mark do)."""
    histories = tuple(history for history in record.histories if history.key.owner in ('tank', 'box'))
    trace = tuple(entry for entry in record.trace if entry.part.split('.')[0] in ('tank', 'box'))
    return histories, trace, record.failure


@pytest.mark.parametrize('method', [None, 'sparse'], ids=['default', 'sparse'])
@pytest.mark.parametrize('name', RISES)
def test_a_stage_that_builds_no_set_again_inside_the_band_of_a_bound_gives_the_record_of_no_stage(
    name, method
):
    """The stage writes a mark that no rate reads, inside the band of the bound: the tank and the box have
    the record of the run with no stage, bit for bit."""
    marked = run(*bound_model(name, STAGES['mark'], method))
    plain = run(*bound_model(name, STAGES['none'], method))
    assert moved(marked) == moved(plain)


@pytest.mark.parametrize('method', [None, 'sparse'], ids=['default', 'sparse'])
@pytest.mark.parametrize('name', RISES)
def test_a_stage_that_builds_the_set_again_inside_the_band_of_a_bound_gives_the_values_of_no_stage(
    name, method
):
    """The stage writes the cap that the fill reads, inside the band of the bound, and the fill keeps its
    rate: the set of the tank is built again there, and the new set starts its solver at the stage from
    the level at which the old one left the tank (docs/engine/methods.md, "A new instance"). The tank and
    the box have the values of the run with no stage at each time, before the stage, in the band, at the
    root and past it, to the roundoff of that start (not bit for bit: the step of the old set ends at the
    stage). The oracle gives the two runs the same values, exactly."""
    times = [
        Fraction(500),
        stage_at(-1),
        ROOT - HALF / 2,
        ROOT,
        ROOT + HALF / 2,
        ROOT + 2 * HALF,
        Fraction(1001),
    ]
    keys = [LEVEL, TOTAL]
    found, exact = [], []
    for write in ('cap', 'none'):
        program, configuration = bound_model(name, STAGES[write], method)
        record = run(program, configuration)
        assert record.failure is None
        found.append([row.values for row in read(record, program, keys, [float(t) for t in times])])
        oracle, failure = run_of(program, configuration)
        assert failure is None
        exact.append(values_at(oracle, program, keys, times))
    assert exact[0] == exact[1]
    for capped, plain in zip(*found, strict=True):
        for a, b in zip(capped, plain, strict=True):
            assert abs(Fraction(a) - Fraction(b)) <= ROUNDOFF, (a, b)


@pytest.mark.parametrize('method', [None, 'sparse'], ids=['default', 'sparse'])
@pytest.mark.parametrize('spill', SPILLS)
@pytest.mark.parametrize('name', RISES)
def test_a_stage_that_stops_the_tank_inside_the_band_of_its_bound_counts_it_as_on_the_bound(
    name, spill, method
):
    """The stage, half a band before 1000 h, writes a spill from the tank, which builds the set of the tank
    again: half of its fill (the tank goes on rising, at 0.5 L/h, and meets its bound at its root, half a
    band past 1000 h), all of it (the tank stops inside the band of its bound: it counts as on the bound,
    and keeps its level) or twice it (the tank turns, at -1 L/h, and leaves the band)."""
    written, net = SPILLS[spill]
    stage = stage_at(-1)
    program, configuration = bound_model(name, f'ops.spill = {written}', method)
    record = check(program, configuration, integral(bound_rates(name, net), ROOT, 1, Fraction(1001)))
    level = 1000 - HALF  # at the stage
    at_horizon = {1: Fraction(1000), 0: level, -1: level - (1001 - stage)}[(net > 0) - (net < 0)]
    check_level(record, program, configuration, Fraction(1001), at_horizon)


@pytest.mark.parametrize('write', ['cap', 'goes-on', 'stops'])
@pytest.mark.parametrize('name', RISES)
def test_a_run_stopped_inside_the_band_of_a_bound_resumes_to_the_record_of_the_run_that_did_not_stop(
    name, write
):
    """The run stops at the stage, from which the tank goes on to its bound or stops, and resumes from its
    checkpoint file or in place: the record is that of the run that did not stop, bit for bit."""
    written = STAGES['cap'] if write == 'cap' else f'ops.spill = {SPILLS[write][0]}'
    program, configuration = bound_model(name, written, None)
    straight = run(program, configuration)
    machine = Run(Plan.of(program, configuration), (Breakpoint('ops.look.step[0]'),))
    stopped = machine.run()
    assert isinstance(stopped, Checkpoint)
    assert stopped.stop.t == float(stage_at(-1))
    assert resume(program, loads(dumps(stopped))) == straight
    assert machine.resume() == straight
