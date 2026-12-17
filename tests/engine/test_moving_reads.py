"""Reads of what moves between moments: keyed reads whose key or members move, and settings that read
the moving rates of another connected set (D3: a rate may read a quantity that changes between
scheduled events, at any size; spec, "Collections, keys and projections": `.at(x)` reads the member
with the greatest key at or below x, of equal keys the later one).

A keyed read whose key, keys or members' values move is read where it is read: its rates run on the
sparse integrator, which holds the member that the read selects through a segment and ends the
segment where it selects another, so the rate steps at that time. A key that a stage writes builds
again the sets that read it. A watched condition on such a read in a formula that is no rate changes
where its key enters or leaves the band of the key of a member (docs/language/numerics.md, "The band
rule"): the run makes a moment there. Sets whose settings read a moving rate of another set
integrate with it, level by level. A read of members that change in a run (the flows of an endpoint,
where an event owns a flow) reads what its members project at each state, and a watched condition
reads it through its members, as each reads the plain spelling.

The expected values are worked by hand from lines and exponentials; where the oracle can follow the
run (what the rates read holds between moments), it agrees.
"""

from __future__ import annotations

import math
from fractions import Fraction

import pytest

from napkin.engine import read, run
from napkin.engine.timeline import Plan, Run, dumps, loads, methods_for, resume
from napkin.engine.timeline.record import Reader
from napkin.program.build import (
    BOOL,
    SINK,
    SOURCE,
    Builder,
    add,
    after,
    assign,
    constraint,
    endpoint,
    event,
    fany,
    flow,
    formula,
    fsum,
    given,
    ifelse,
    input_,
    item,
    local,
    named,
    q,
    reset_when,
    solve_for,
    solver,
    start,
    t,
    this,
    value,
    when,
)
from napkin.program.check import ProgramError
from napkin.program.checkpoint import Breakpoint, Checkpoint
from napkin.program.config import Configuration, Request
from napkin.program.record import Key
from tests.comparison_bands import band
from tests.engine.resume_parity import assert_resume_parity
from tests.reference.from_program import run_of, value_at

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}


def run_for(program, horizon):
    record = run(program, Configuration(Request(horizon)))
    assert record.failure is None, record.failure.detail('message')
    return record


def values(record, program, path, times):
    (reading,) = read(record, program, [path], [float(time) for time in times])
    return list(reading.values)


def tiers(b):
    """Tiers by level: from 0 L 1 L/h, from 5 L 2 L/h, from 8 L 3 L/h."""
    tier = b.template('Tier', input_('level', 'L', 0), input_('rate', 'L/h', 1))
    for name, level, rate in (('low', 0, 1), ('mid', 5, 2), ('high', 8, 3)):
        b.member(tier, name, level=q(level, 'L'), rate=q(rate, 'L/h'))
    return tier


@pytest.mark.parametrize('anchored', [False, True], ids=['free-running', 'stages-at-keys'])
def test_a_rate_keyed_by_a_moving_store_steps_where_the_store_crosses_a_key(anchored):
    """The tank drains 1 L/h from 10 L; a charge fills at the rate of the tier of its water: 3 L/h
    to 2 h (8 L is in the top tier), 2 L/h to 5 h, then 1 L/h: 6, 12 and 15 L at hours 2, 5 and 8."""
    b = Builder(UNITS)
    tier = tiers(b)
    b.entity(
        'tank',
        value('water', 'L', 10, lower=0),
        value('cost', 'L', 0),
        flow('out', this.water, SINK, request=q(1, 'L/h')),
        flow('charge', SOURCE, this.cost, request=formula(tier.instances.by('level').at(this.water).rate)),
    )
    if anchored:
        clock = b.entity('observer', event('clock', after(q(2, 'h')), after(q(3, 'h'))))
        b.setup(start(clock.clock))
    program = b.finish()
    record = run_for(program, 8)
    times = [1, 2, 3, 5, 6, 8]
    assert values(record, program, 'tank.cost', times) == pytest.approx([3, 6, 8, 12, 13, 15])
    rates = values(record, program, 'tank.charge.actual_rate', [1.5, 2, 2.5, 5, 5.5])
    assert rates == pytest.approx([3, 2, 2, 1, 1])
    # The request is a rate: the record gives the entry that the step held (docs/engine/README.md, "The
    # record"). Where the falling stock meets a key, the step from there holds the lower entry, as the
    # stock goes on falling: the request is the actual rate, also where the level is inside the band of
    # the key (docs/language/numerics.md, "The band rule").
    oracle, error = run_of(program, Configuration(Request(8)))
    assert error is None
    for name, expected in [('water', [8, 5]), ('charge.request', [2, 1]), ('charge.actual_rate', [2, 1])]:
        key = Key('tank', tuple(name.split('.')))
        assert [value_at(oracle, program, key, at) for at in (2, 5)] == expected
    assert values(record, program, 'tank.charge.request', [2, 5]) == [2, 1]
    if anchored:
        assert values(record, program, 'tank.water', [2, 5]) == [8, 5]


def test_a_key_that_a_stage_writes_changes_the_rates_that_read_it():
    """The key reads `level`, 6 L, so the tier gives 2 L/h; a stage at 1 h sets 9 L, 3 L/h from
    then: 2, 5 and 8 L at hours 1, 2 and 3."""
    b = Builder(UNITS)
    tier = tiers(b)
    tank = b.entity(
        'tank',
        value('level', 'L', 6),
        value('cost', 'L', 0),
        flow('charge', SOURCE, this.cost, request=formula(tier.instances.by('level').at(this.level).rate)),
        event('raise_', after(q(1, 'h'), assign(this.level, q(9, 'L')))),
    )
    b.setup(start(tank.raise_))
    program = b.finish()
    record = run_for(program, 3)
    times = [0.5, 1, 2, 3]
    assert values(record, program, 'tank.cost', times) == pytest.approx([1, 2, 5, 8])
    oracle, failed = run_of(program, Configuration(Request(3)))
    assert failed is None
    expected = [float(value_at(oracle, program, Key('tank', ('cost',)), Fraction(time))) for time in times]
    assert values(record, program, 'tank.cost', times) == pytest.approx(expected, rel=1e-9)


def test_a_key_that_is_a_function_of_the_time_steps_at_its_own_times():
    """Readings at hours 0, 2 and 4 give factors 1, 2 and 3; `.at(2 t)` reaches them at hours 0, 1
    and 2: the tank drains 1, then 2, then 3 L/h from 20 L."""
    b = Builder(UNITS)
    reading = b.template('Reading', input_('hour', 'h', 0), input_('factor', '', 1))
    for name, hour, factor in (('r0', 0, 1), ('r2', 2, 2), ('r4', 4, 3)):
        b.member(reading, name, hour=q(hour, 'h'), factor=factor)
    request = reading.instances.by('hour').at(2 * t).factor * q(1, 'L/h')
    b.entity(
        'tank', value('water', 'L', 20, lower=0), flow('out', this.water, SINK, request=formula(request))
    )
    program = b.finish()
    record = run_for(program, 3)
    assert values(record, program, 'tank.water', [0.5, 1, 1.5, 2, 3]) == pytest.approx([19.5, 19, 18, 17, 14])


def test_a_read_by_the_time_reads_the_moving_value_of_the_member_that_it_selects():
    """Tank a (10 L, 1 L/h) is read from 0 h and tank b (20 L, 2 L/h) from 3 h: the monitor sees
    9 L at 1 h and 12 L at 4 h, and counts a tenth of what it sees each hour: 2.55 L at 3 h, then
    1.3 L more to 3.85 L at 4 h."""
    b = Builder(UNITS)
    tank = b.template(
        'Tank',
        input_('from_hour', 'h', 0),
        value('water', 'L', 10, lower=0),
        input_('pull', 'L/h', 1),
        flow('out', this.water, SINK, request=formula(this.pull)),
    )
    b.member(tank, 'a', from_hour=q(0, 'h'), water=q(10, 'L'), pull=q(1, 'L/h'))
    b.member(tank, 'b', from_hour=q(3, 'h'), water=q(20, 'L'), pull=q(2, 'L/h'))
    b.entity(
        'monitor',
        value('seen', 'L', formula(tank.instances.by('from_hour').at(t).water)),
        value('total', 'L', 0),
        flow('count', SOURCE, this.total, request=formula(this.seen / q(10, 'h'))),
    )
    program = b.finish()
    record = run_for(program, 4)
    assert values(record, program, 'monitor.seen', [1, 3, 4]) == pytest.approx([9, 14, 12])
    assert values(record, program, 'monitor.total', [1, 3, 4]) == pytest.approx([0.95, 2.55, 3.85])


def test_keys_that_move_select_the_member_whose_key_is_greatest_below_the_read():
    """Tank a falls 1 L/h from 10 L and tank b 0.5 L/h from 8 L; keyed by their water, the read at
    100 L selects the fuller: a until both hold 6 L at 4 h, then b. A counter fills at the selected
    tank's pull, 1 L/h then 2 L/h: 4 L at 4 h and 8 L at 6 h."""
    b = Builder(UNITS)
    tank = b.template(
        'Tank',
        value('water', 'L', 10, lower=0),
        input_('pull', 'L/h', 1),
        input_('drain', 'L/h', 1),
        flow('out', this.water, SINK, request=formula(this.drain)),
    )
    b.member(tank, 'a', water=q(10, 'L'), pull=q(1, 'L/h'), drain=q(1, 'L/h'))
    b.member(tank, 'b', water=q(8, 'L'), pull=q(2, 'L/h'), drain=q(0.5, 'L/h'))
    b.entity(
        'counter',
        value('total', 'L', 0),
        value('fullest', 'L/h', formula(tank.instances.by('water').at(q(100, 'L')).pull)),
        flow('count', SOURCE, this.total, request=formula(this.fullest)),
    )
    program = b.finish()
    record = run_for(program, 6)
    assert values(record, program, 'counter.fullest', [1, 3.9, 4.1, 6]) == pytest.approx([1, 1, 2, 2])
    assert values(record, program, 'counter.total', [1, 4, 5, 6]) == pytest.approx([1, 4, 6, 8])


def test_a_watched_condition_on_a_moving_keyed_read_changes_where_the_key_leaves_the_band_of_a_key():
    """The alarm of the tier of the water: the water falls from 10 L at 1 L/h, and the read keeps the tier
    of 5 L, with no alarm, until the water leaves the band of 5 L below, at 5 h plus that band (5e-9 h).
    The trigger fires there, past it and to the crossing tolerance, one time; so does the oracle."""
    b = Builder(UNITS)
    tier = b.template('Tier', input_('level', 'L', 0), input_('alarm', BOOL, False))
    for name, level, alarm in (('low', 0, True), ('high', 5, False)):
        b.member(tier, name, level=q(level, 'L'), alarm=alarm)
    b.entity(
        'tank',
        value('water', 'L', 10, lower=0),
        value('alarms', '', 0),
        flow('out', this.water, SINK, request=q(1, 'L/h')),
        event(
            'ring',
            when(tier.instances.by('level').at(this.water).alarm, start(this.ring)),
            after(q(0, 'h'), add(this.alarms, 1)),
        ),
    )
    program, configuration = b.finish(), Configuration(Request(8))
    record = run(program, configuration)
    assert record.failure is None
    leaves = 5 + band(Fraction(5), configuration.numerics)
    crossing = configuration.numerics.crossing
    (fired,) = [entry.t for entry in record.trace if entry.kind == 'fire']
    assert leaves < fired <= leaves + crossing, fired
    assert values(record, program, 'tank.alarms', [8]) == [1]
    oracle, failure = run_of(program, configuration)
    assert failure is None
    (exact,) = [entry.t for entry in oracle.trace if entry.kind == 'fire']
    assert leaves < exact <= leaves + crossing
    assert value_at(oracle, program, Key('tank', ('alarms',)), 8) == 1


def test_a_trigger_on_any_of_moving_flags_fires_where_a_member_crosses():
    """`any` of the members' `water <= 5 L` becomes true at 5 h, when the tank holds 5 L."""
    b = Builder(UNITS)
    tank = b.template(
        'Tank',
        value('water', 'L', 10, lower=0),
        value('low', BOOL, formula(this.water <= q(5, 'L'))),
        flow('out', this.water, SINK, request=q(1, 'L/h')),
    )
    b.member(tank, 'a')
    b.entity(
        'watch',
        value('rings', '', 0),
        event('ring', when(fany(tank.instances.low), start(this.ring)), after(q(0, 'h'), add(this.rings, 1))),
    )
    record = run_for(b.finish(), 8)
    assert [entry.t for entry in record.trace if entry.kind == 'fire'] == [5]


def test_an_enum_formula_of_a_moving_value_changes_where_its_condition_does():
    """FULL while the tank holds 5 L or more, LOW from 5 h."""
    b = Builder(UNITS)
    level = b.enum('Level', 'FULL', 'LOW')
    b.entity(
        'tank',
        value('water', 'L', 10, lower=0),
        value('state', level, formula(ifelse(this.water >= q(5, 'L'), level.FULL, level.LOW))),
        flow('out', this.water, SINK, request=q(1, 'L/h')),
    )
    program = b.finish()
    record = run_for(program, 8)
    assert values(record, program, 'tank.state', [1, 4.9, 5.1, 8]) == ['FULL', 'FULL', 'LOW', 'LOW']
    history = Reader(record, program).history(Key('tank', ('state',)))
    assert [piece.value for piece in history.pieces] == ['FULL', 'LOW']
    assert history.pieces[1].t == pytest.approx(5, abs=1e-7)


def test_a_lookup_keyed_by_an_unknown_of_a_solver_is_refused_by_name():
    """Spec, "What the first version leaves out": a lookup keyed by a solver unknown. The program is
    refused before it runs."""
    b = Builder(UNITS)
    tier = tiers(b)
    tank = b.entity(
        'tank', value('water', 'L', 10, lower=0), flow('out', this.water, SINK, request=q(2, 'L/h'))
    )
    b.entity(
        'provider',
        solver(
            'plan',
            given('x', tank.out),
            solve_for(local.x.actual_rate),
            # The tier of the rate's own number in litres an hour, as a bound of the rate.
            constraint(
                local.x.actual_rate <= tier.instances.by('level').at(local.x.actual_rate * q(1, 'h')).rate
            ),
        ),
    )
    with pytest.raises(ProgramError) as raised:
        b.finish()
    [found] = raised.value.diagnostics
    assert (found.code, found.part) == ('solver_form', 'provider.plan.constraint[0]')
    assert 'a lookup keyed by a value that the solver determines' in found.message


# ---- the moving rates of another set ------------------------------------------------------------------


def test_a_request_that_follows_a_moving_rate_of_another_set_integrates_with_it():
    """a fills at t L/h; b copies a's actual rate, so b holds t^2 / 2: 0.5, 2 and 8 L at hours 1,
    2 and 4."""
    b = Builder(UNITS)
    b.entity(
        'a', value('water', 'L', 0), flow('fill', SOURCE, this.water, request=formula(t * q(1, 'L/h/h')))
    )
    b.entity(
        'b',
        value('water', 'L', 0),
        flow('copy', SOURCE, this.water, request=formula(named('a').fill.actual_rate)),
    )
    program = b.finish()
    record = run_for(program, 4)
    assert values(record, program, 'b.water', [1, 2, 4]) == pytest.approx([0.5, 2, 8])
    assert values(record, program, 'b.copy.actual_rate', [1, 2, 4]) == pytest.approx([1, 2, 4])


def test_a_chain_of_sets_that_follow_moving_rates_integrates_level_by_level():
    """a drains at its level over 2 h from 10 L; b counts what a lets out, 10 (1 - e^(-t/2)); c counts
    twice b's rate, twice that."""
    b = Builder(UNITS)
    b.entity(
        'a',
        value('water', 'L', 10, lower=0),
        flow('out', this.water, SINK, request=formula(this.water / q(2, 'h'))),
    )
    b.entity(
        'b',
        value('count', 'L', 0),
        flow('copy', SOURCE, this.count, request=formula(named('a').out.actual_rate)),
    )
    b.entity(
        'c',
        value('count', 'L', 0),
        flow('copy', SOURCE, this.count, request=formula(2 * named('b').copy.actual_rate)),
    )
    program = b.finish()
    record = run_for(program, 4)
    counted = [10 * (1 - math.exp(-time / 2)) for time in (1, 2, 4)]
    assert values(record, program, 'b.count', [1, 2, 4]) == pytest.approx(counted, rel=1e-7)
    assert values(record, program, 'c.count', [1, 2, 4]) == pytest.approx([2 * x for x in counted], rel=1e-7)


def test_a_flow_that_joins_at_a_moment_and_follows_a_moving_rate_integrates_with_its_set():
    """An occurrence from 1 h to 4 h counts what a lets out: 10 (e^(-1/2) - e^(-t/2)), and holds it
    after its finish."""
    b = Builder(UNITS)
    b.entity(
        'a',
        value('water', 'L', 10, lower=0),
        flow('out', this.water, SINK, request=formula(this.water / q(2, 'h'))),
    )
    b.entity(
        'b',
        value('count', 'L', 0),
        event(
            'watch',
            flow('copy', SOURCE, this.count, request=formula(named('a').out.actual_rate)),
            after(q(3, 'h')),
        ),
    )
    b.entity('kick', event('go', after(q(1, 'h'), start(named('b').watch))))
    b.setup(start(named('kick').go))
    program = b.finish()
    record = run_for(program, 5)
    counted = [10 * (math.exp(-0.5) - math.exp(-time / 2)) for time in (2, 4)]
    assert values(record, program, 'b.count', [1, 2, 4, 5]) == pytest.approx(
        [0, *counted, counted[-1]], rel=1e-7
    )
    # Its supplier continues to drain after the occurrence leaves their shared integrator.
    assert values(record, program, 'a.water', [4, 5]) == pytest.approx(
        [10 * math.exp(-time / 2) for time in (4, 5)], rel=1e-7
    )


def test_a_set_of_stores_that_reads_a_moving_solver_stops_the_run_by_kind():
    """The rate that a solver chooses follows its tank. A set of stores that reads it would integrate
    with the set of the solver, which the engine does not do (docs/known-issues.md)."""
    b = Builder(UNITS)
    tank = b.entity(
        'tank',
        value('water', 'L', 0, lower=0),
        flow(
            'fill',
            SOURCE,
            this.water,
            request=formula((q(10, 'L') - this.water) / q(1, 'h')),
            capacity=q(6, 'L/h'),
        ),
    )
    b.entity('provider', solver('share', given('f', tank.fill), solve_for(local.f.actual_rate)))
    b.entity(
        'copy',
        value('count', 'L', 0),
        flow('take', SOURCE, this.count, request=formula(tank.fill.actual_rate)),
    )
    record = run(b.finish(), Configuration(Request(1)))
    assert record.failure.t == 0
    assert record.failure.detail('kind') == 'moving_read'
    assert 'tank.fill.actual_rate' in record.failure.detail('message')


def shared_follower(b, drained):
    """east asks the rate of `drained`, a flow that moves, and west asks 5 L/h; a solver shares 4 L/h
    between them. Where the two ask more than 4 L/h, fair sharing serves both by one fraction: east gets
    4 r / (5 + r) L/h, where r is the rate of `drained`. A stage at 0.5 h reads east."""
    east = b.entity(
        'east',
        value('stored', 'L', 0, lower=0),
        flow('take', SOURCE, this.stored, request=formula(drained.actual_rate)),
    )
    west = b.entity(
        'west', value('stored', 'L', 0, lower=0), flow('take', SOURCE, this.stored, request=q(5, 'L/h'))
    )
    b.entity(
        'provider',
        solver(
            'share',
            given('one', east.take),
            given('two', west.take),
            solve_for(local.one.actual_rate),
            solve_for(local.two.actual_rate),
            constraint(local.one.actual_rate + local.two.actual_rate <= q(4, 'L/h')),
        ),
    )
    b.entity(
        'watch', value('seen', 'L', 0), event('pause', after(q(0.5, 'h'), assign(this.seen, east.stored)))
    )
    b.setup(start(named('watch').pause))
    return b.finish()


def followed(program, configuration):
    """The record of a run, and of the run stopped at the stage of `watch` at 0.5 h: resumed in this
    process, and from the bytes of its checkpoint, each is the record bit for bit."""
    record = run(program, configuration)
    assert record.failure is None, record.failure.detail('message')
    stopped = Run(Plan.of(program, configuration), (Breakpoint('watch.pause.step[0]'),))
    checkpoint = stopped.run()
    assert isinstance(checkpoint, Checkpoint) and checkpoint.stop.t == 0.5
    assert_resume_parity(record, stopped.resume())
    assert_resume_parity(record, resume(program, loads(dumps(checkpoint))))
    return record


def drained_east(times, scale):
    """What east holds where r = e^(-t/scale): the integral of 4 r / (5 + r) from 0, which is
    4 scale ln(6 / (5 + r)) L."""
    return [4 * scale * math.log(6 / (5 + math.exp(-time / scale))) for time in times]


def test_a_solver_that_reads_the_rate_of_a_moving_solver_follows_it():
    """tank drains at a tenth of its water an hour, through a solver whose problem reads the tank: its
    rate is r = e^(-t/10) L/h. A second solver shares 4 L/h with east, which asks r, so east holds
    40 ln(6 / (5 + r)) L. The second solver follows the first: it reads r at each trial state of its
    steps. Each solver solves once at 0 h in the trace. The configuration cannot force Declared on the
    second solver."""
    b = Builder(UNITS)
    tank = b.entity(
        'tank',
        value('water', 'L', 10, lower=0),
        flow('drain', this.water, SINK, request=formula(this.water / q(10, 'h'))),
    )
    b.entity('upstream', solver('share', given('d', tank.drain), solve_for(local.d.actual_rate)))
    program = shared_follower(b, tank.drain)
    configuration = Configuration(Request(2))
    record = followed(program, configuration)
    times = [0.5, 1, 2]
    assert values(record, program, 'east.stored', times) == pytest.approx(drained_east(times, 10), rel=1e-9)
    assert values(record, program, 'west.stored', times) == pytest.approx(
        [4 * time - east for time, east in zip(times, drained_east(times, 10))], rel=1e-9
    )
    assert [entry.t for entry in record.entries('solve')] == [0, 0]
    assert methods_for(program, configuration)['east.take'] == ('moving_declared',)
    forced = run(program, Configuration(Request(2), method='declared'))
    assert (forced.failure.t, forced.failure.detail('kind')) == (0, 'method_cannot_hold')


def test_a_solver_follows_each_step_of_a_sparse_set_that_it_reads():
    """tank, on the sparse integrator, drains at r = e^(-t/10) L/h, as above. A segment of the solver
    ends with each step of the solver of tank, whose dense output it reads, and the next segment starts
    from the state there, with no solve in the trace."""
    b = Builder(UNITS)
    tank = b.entity(
        'tank',
        value('water', 'L', 10, lower=0),
        flow('drain', this.water, SINK, request=formula(this.water / q(10, 'h'))),
    )
    program = shared_follower(b, tank.drain)
    record = followed(program, Configuration(Request(1), method='sparse'))
    times = [0.25, 0.5, 1]
    assert values(record, program, 'east.stored', times) == pytest.approx(drained_east(times, 10), rel=1e-9)
    reader = Reader(record, program)
    steps = reader.history(Key('tank', ('drain', 'actual_rate'))).pieces
    assert len(steps) > 5
    shared = reader.history(Key('east', ('take', 'actual_rate'))).pieces
    assert {piece.t for piece in steps} <= {piece.t for piece in shared}
    assert [entry.t for entry in record.entries('solve')] == [0]


def test_two_solvers_that_read_the_rates_of_one_another_stop_the_run_by_kind():
    """As in the test of a solver that follows a moving solver, but tank drains also a hundredth of
    what east takes: each solver reads a rate that the other gives. One declared solver must own a
    relation between rates (docs/known-issues.md)."""
    b = Builder(UNITS)
    drain = formula(this.water / q(10, 'h') + named('east').take.actual_rate / 100)
    tank = b.entity('tank', value('water', 'L', 10, lower=0), flow('drain', this.water, SINK, request=drain))
    b.entity('upstream', solver('share', given('d', tank.drain), solve_for(local.d.actual_rate)))
    record = run(shared_follower(b, tank.drain), Configuration(Request(2)))
    assert record.failure.t == 0
    assert record.failure.detail('kind') == 'rate_relation'


def test_a_moving_rate_that_reads_an_enum_value_runs_on_the_sparse_integrator():
    """A tank with an outflow capacity, on the sparse integrator (`Configuration.method`), drains at a
    tenth of its water an hour while its valve, an enum value, is OPEN: 100 e^(-t/10) L to 2 h, when
    a stage closes it, and from then it holds. The enum is held as it is, not as a number."""
    b = Builder(UNITS)
    valve = b.enum('enum[OPEN, CLOSED]', 'OPEN', 'CLOSED')
    b.entity(
        'tank',
        value('water', 'L', 100, lower=0, outflow=endpoint(capacity=q(50, 'L/h'))),
        value('valve', valve, valve.OPEN),
        flow(
            'drain',
            this.water,
            SINK,
            request=formula(ifelse(this.valve == valve.OPEN, this.water / q(10, 'h'), q(0, 'L/h'))),
        ),
        event('shut', after(q(2, 'h'), assign(this.valve, valve.CLOSED))),
    )
    b.setup(start(named('tank').shut))
    program = b.finish()
    record = run(program, Configuration(Request(4), method='sparse'))
    assert record.failure is None
    (water,) = read(record, program, ['tank.water'], [1, 2, 3, 4])
    expected = [100 * math.exp(-0.1), 100 * math.exp(-0.2), 100 * math.exp(-0.2), 100 * math.exp(-0.2)]
    assert water.values == pytest.approx(expected, rel=1e-7)


# ---- reads of members that change in a run ------------------------------------------------------------

#: Spellings of a's outflow through the flows of its endpoint: their actual rates (whole, summed, kept
#: by a where, or one by its key) or their requests, which read a.water. Where an event owns a flow, the
#: flows of each endpoint change in the run, and each spelling is a read of members that change.
OUTFLOW = {
    'endpoint': lambda: named('a').water.outflow.actual_rate,
    'sum': lambda: fsum(named('a').water.outflow.flows.actual_rate),
    'where': lambda: fsum(named('a').water.outflow.flows.where(item.source == named('a').water).actual_rate),
    'key': lambda: named('a').water.outflow.flows.at(0).actual_rate,
    'request': lambda: fsum(named('a').water.outflow.flows.request),
    'keyed_request': lambda: named('a').water.outflow.flows.at(0).request,
}


def joined(spelling, joins=True):
    """a drains 10 L at water / 2 h through `out`, and b's flow `copy` asks a's outflow, spelled
    `spelling` (`OUTFLOW`). With `joins`, copy is a flow of the event b.watch, which a stage of kick
    starts at 1 h and which lasts 3 h; without, copy is there from the start, and kick's event owns a
    flow of its own for its first hour. A stage of look reads b at 2 h."""
    b = Builder(UNITS)
    b.entity(
        'a',
        value('water', 'L', 10, lower=0),
        flow('out', this.water, SINK, request=formula(this.water / q(2, 'h'))),
    )
    copy = flow('copy', SOURCE, this.count, request=formula(OUTFLOW[spelling]()))
    if joins:
        b.entity('b', value('count', 'L', 0), event('watch', copy, after(q(3, 'h'))))
        b.entity('kick', event('go', after(q(1, 'h'), start(named('b').watch))))
    else:
        b.entity('b', value('count', 'L', 0), copy)
        fill = flow('fill', SOURCE, this.kept, request=q(1, 'L/h'))
        b.entity('kick', value('kept', 'L', 0), event('go', fill, after(q(1, 'h'))))
    looked = event('pause', after(q(2, 'h'), assign(this.seen, named('b').count)))
    b.entity('look', value('seen', 'L', 0), looked)
    b.setup(start(named('kick').go), start(named('look').pause))
    return b.finish()


def outflow_counted(times, joins=True):
    """What copy has counted at each time: 10 (e^(-1/2) - e^(-tau/2)), tau = min(t, 4), from the join at
    1 h, or 10 (1 - e^(-t/2)) from the start."""
    if not joins:
        return [10 * (1 - math.exp(-time / 2)) for time in times]
    return [10 * (math.exp(-0.5) - math.exp(-min(time, 4) / 2)) if time > 1 else 0.0 for time in times]


@pytest.mark.parametrize('method', [None, 'sparse'])
@pytest.mark.parametrize('spelling', list(OUTFLOW))
def test_a_flow_that_joins_at_a_moment_follows_a_read_of_members_that_change(spelling, method):
    """From its join at 1 h to 4 h, copy counts what a lets out, by each spelling, on each method that
    holds it (auto chooses the sparse integrator). The read is evaluated from its members at each state:
    held at its value where the set was built, it counted nothing through the actual rates and 5 L/h
    through the requests."""
    program = joined(spelling)
    record = run(program, Configuration(Request(5), method=method))
    assert record.failure is None, record.failure.detail('message')
    times = [1, 2, 4, 5]
    assert values(record, program, 'b.count', times) == pytest.approx(outflow_counted(times), rel=1e-7)


@pytest.mark.parametrize('spelling', list(OUTFLOW))
def test_a_flow_there_from_the_start_follows_a_read_of_members_that_change(spelling):
    """Without the join, copy counts 10 (1 - e^(-t/2)) by each spelling."""
    program = joined(spelling, joins=False)
    record = run_for(program, 5)
    times = [1, 2, 4, 5]
    counted = outflow_counted(times, joins=False)
    assert values(record, program, 'b.count', times) == pytest.approx(counted, rel=1e-7)


@pytest.mark.parametrize('spelling', ['request', 'keyed_request'])
def test_no_component_holds_a_set_that_reads_a_read_of_members_that_moves(spelling):
    """The requests of a's outflows read a.water, so copy is one set with a.out, and what it reads moves
    between moments. A closed form holds what it reads as one number through its segment: auto runs
    the set on the sparse integrator, and the configuration cannot force Component on it where copy
    joins, as on a moving keyed read. Auto chose Component, which counted 5 L/h from 1 h."""
    program = joined(spelling)
    stopped = Run(Plan.of(program, Configuration(Request(5))), (Breakpoint('look.pause.step[0]'),))
    stopped.run()
    assert stopped.ways.instance_of('b.count').method == 'sparse'
    forced = run(program, Configuration(Request(5), method='component'))
    assert (forced.failure.t, forced.failure.detail('kind')) == (1, 'method_cannot_hold')


@pytest.mark.parametrize('spelling', ['endpoint', 'request'])
def test_a_run_resumes_through_the_join_of_a_flow_that_reads_members_that_change(spelling):
    """The run stopped at the stage that starts b.watch at 1 h, or at look's stage at 2 h inside the
    occurrence, resumed in this process and from the bytes of its checkpoint, is the record bit for
    bit."""
    program = joined(spelling)
    configuration = Configuration(Request(5))
    record = run_for(program, 5)
    assert values(record, program, 'look.seen', [2]) == pytest.approx(outflow_counted([2]), rel=1e-7)
    for stop, at in (('kick.go.step[0]', 1), ('look.pause.step[0]', 2)):
        stopped = Run(Plan.of(program, configuration), (Breakpoint(stop),))
        checkpoint = stopped.run()
        assert isinstance(checkpoint, Checkpoint) and checkpoint.stop.t == at
        assert_resume_parity(record, stopped.resume())
        assert_resume_parity(record, resume(program, loads(dumps(checkpoint))))


def leaking(spelling, lasts):
    """a drains 10 L at water / 2 h through `out`; its event a.more owns a second outflow, `leak`
    (water / 2 h), from 1 h for `lasts` h, so the flows of a's endpoint change in the run. A trigger
    writes the time into a.seen where a's outflow, spelled `spelling` (`OUTFLOW`), is 2 L/h or less."""
    b = Builder(UNITS)
    leak = flow('leak', this.water, SINK, request=formula(this.water / q(2, 'h')))
    b.entity(
        'a',
        value('water', 'L', 10, lower=0),
        value('seen', 'h', -1),
        flow('out', this.water, SINK, request=formula(this.water / q(2, 'h'))),
        event('more', leak, after(q(lasts, 'h'))),
        event(
            'note',
            when(OUTFLOW[spelling]() <= q(2, 'L/h'), start(this.note), reset=reset_when(False)),
            after(q(0, 'h'), assign(this.seen, t)),
        ),
    )
    b.entity('kick', event('go', after(q(1, 'h'), start(named('a').more))))
    b.setup(start(named('kick').go))
    return b.finish()


@pytest.mark.parametrize('method', [None, 'sparse'])
@pytest.mark.parametrize(('lasts', 'crossing'), [(10, 0.5 + math.log(5)), (0.5, 1.5)])
def test_a_trigger_on_the_requests_of_flows_that_change_fires_where_their_sum_crosses(
    lasts, crossing, method
):
    """The requests of a's outflows sum to w / 2 h to 1 h, then to w / h while the leak lasts, with
    w(1) = 10 e^(-1/2): 2 L/h at 0.5 + ln 5 h, or at 1.5 h, where a leak of 0.5 h leaves. The condition
    is predicted through the members of the sum now, and again where they change. Read as if the sum
    held between moments, it fired at the next moment: at the end of the run (5 h)."""
    program = leaking('request', lasts)
    record = run(program, Configuration(Request(5), method=method))
    assert record.failure is None, record.failure.detail('message')
    assert values(record, program, 'a.seen', [5]) == pytest.approx([crossing], abs=1e-9)


@pytest.mark.parametrize('spelling', ['endpoint', 'sum', 'where', 'key'])
def test_a_watched_condition_on_the_actual_rates_of_flows_that_change_stops_the_run_by_name(spelling):
    """As `a.out.actual_rate <= 2 L/h` does: the engine certifies no first contact of a rate of a set
    that moves (contact_uncertified). Read as if the rates held between moments, the trigger fired at
    the end of the run (5 h)."""
    record = run(leaking(spelling, 10), Configuration(Request(5)))
    assert (record.failure.t, record.failure.detail('kind')) == (0, 'contact_uncertified')
