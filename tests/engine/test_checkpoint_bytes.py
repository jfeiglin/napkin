"""A checkpoint has the bytes of its stop, a record the bytes of its run, and a report its values and
its trail, whatever the process.

The file of a checkpoint holds the saved state of the run in canonical bytes (docs/engine/README.md):
two processes that run one program to one stop write the same file, and two processes that run one
program write the same record, trace and failure included. A checkpoint resumed in another process
gives the record of the run that did not stop, and at each later stop it writes the file of that run.
Python gives a set of names another order in each process (the seed of the hash of its strings,
`PYTHONHASHSEED`), and a set of objects the order of their places in memory. So no part of the saved
state, of the record or of a report takes its order from a set.

Each case runs to each of its stops in fresh processes, one for each seed. Each process gives the
bytes of each checkpoint file, the record of the run that did not stop, the record of the run resumed
from each of those files, and the files that each resumed run writes at its later stops; the test
compares them across the seeds, each resumed record with the record of the run that did not stop, and
each later file with the file of that run at that stop. The files are the same in every process, so
each process resumes the files that the others wrote. A case with no stop is a run that fails: its
record holds the failure, which the test compares across the seeds.

The cases are those of the checkpoint tests (one for each method of the timeline,
`tests/engine/test_checkpoints.py`), and one for each walk of a set that reached the saved state, the
record or the failure:
- several stocks meet their bounds in the moment of a stop: the run keeps the level of each stock that
  it put on a bound there;
- an expression reads two formulas with switches, which rest in one decision;
- two flows of an occurrence leave their set in one moment;
- a set reads two lookups whose key moves;
- a drain reads the inflows of the local stocks of two events, which the plan declares where a read
  first asks for them (`Plan.reads_now`), directly or through the rates of two pipes
  (`Plan.field_inputs`);
- two cycles through a reduction, each read through a pipe (`Plan.field_inputs`), and one cycle
  through a reduction of several members (`Plan._expansion_of`): the failure names one formula;
- a moving set reads two keyed reads by the time (`Sparse.select`);
- a lookup selects a formula with a test of constants (`Vector._fixed`);
- a pipe holds an arm of a test that a constant fixes, and the other arm reads a keyed read by the time
  (`Sparse._holds`);
- a delay reads a rate and three draws, and waits for the settling at a stop (`Occurrences._captured`);
- a pipe reads the rates of two sets that fail in one moment (`Sparse._prepare_step`);
- sets that read one another's rates, and a set of stocks that reads two rates of a moving solver
  (`Ways.integration`): the failure names one of them;
- two stocks leave the bands of their switches in one step, which a stop keeps, after an earlier stop
  in a segment that holds them (`held_comparisons`).

The tests also compare across the seeds the report of a store that a flow fills at a rate that a keyed
read selects by the level of that store, or by a value that holds between moments
(`report._settings_read`), and check in one process what its trail says of the entries of the keyed
read. A set of objects takes the order of their places in memory, which another seed need not change:
so a test in one process gives the ways hashes in the reverse of the order of the names of their
stocks, and the pipe of `producers` asks them in the order of the names all the same
(`Sparse._prepare_step`).
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from napkin.engine.report import report
from napkin.engine.timeline import Plan, Run, dumps, loads, resume, run
from napkin.engine.timeline.plan import COMPONENT, FAMILY, LINES, SPARSE
from napkin.engine.timeline.way import Way
from napkin.model.compile import compile_text
from napkin.program.build import (
    SINK,
    SOURCE,
    Builder,
    after,
    assign,
    draw,
    event,
    flow,
    formula,
    fsum,
    given,
    ifelse,
    input_,
    local,
    named,
    q,
    solve_for,
    solver,
    sqrt,
    start,
    t,
    this,
    uniform,
    value,
)
from napkin.program.canonical import value_bytes
from napkin.program.checkpoint import Breakpoint, Checkpoint
from napkin.program.config import Configuration, Request
from tests.engine.test_checkpoints import SCENARIOS, UNITS, Case, in_one_process

ROOT = Path(__file__).resolve().parents[2]
SEEDS = ('0', '1', '2', '3')
TANKS = ('north', 'south', 'east', 'west', 'a', 'b', 'c', 'd')
# A fresh process: it runs the case that it is given to each of its stops, and prints the bytes of
# the file of each checkpoint, of the record, of the record resumed from each file and of the files
# that the resumed runs write.
WRITER = """
import sys
from tests.engine.test_checkpoint_bytes import written
print('\\n'.join(written(sys.argv[1])))
"""
# A fresh process: it prints the report of a store that a flow fills at a rate that a keyed read selects.
REPORTER = """
import sys
from tests.engine.test_checkpoint_bytes import reported
print(reported(sys.argv[1]))
"""


def together():
    """Eight tanks of 2 L that drain at 1 L/h: each is empty at 2 h, the moment at which the first
    stage of an event stops the run. The second stage stops it at 3 h."""
    b = Builder(UNITS)
    tank = b.template(
        'Tank',
        value('water', 'L', q(2, 'L'), lower=0),
        flow('drain', this.water, SINK, request=q(1, 'L/h')),
    )
    b.table('tanks', tank, [{'id': name} for name in TANKS])
    b.entity('reader', event('pause', after(q(2, 'h')), after(q(1, 'h'))))
    b.setup(start(named('reader').pause))
    stops = (Breakpoint('reader.pause.step[0]'), Breakpoint('reader.pause.step[1]'))
    return Case(b.finish(), Configuration(Request(4)), stops, frozenset({FAMILY}))


RELAYS = """
scenario "Two relays that rest in one decision"
    horizon 8 h

plant:
    a: L = 20 L in [0 L,]
    b: L = 20 L in [0 L,]
    note = 0
    make_a = formula(3 L/h if this.a <= 10 L else 0 L/h)
    make_b = formula(3 L/h if this.b <= 10 L else 0 L/h)
    flow fa: SOURCE -> this.a
        request = formula(this.make_a + 0 * this.make_b)
    flow fb: SOURCE -> this.b
        request = formula(this.make_b + 0 * this.make_a)
    flow sa: this.a -> SINK
        request = 2 L/h
    flow sb: this.b -> SINK
        request = 2 L/h
    tick = event():
        after 1 h:
            this.note = 1
plant.tick.start()
"""


def relays():
    """Two tanks of 20 L that drain at 2 L/h. The inflow of each tank reads two formulas, each with a
    switch on a tank: 3 L/h while its tank holds 10 L or less. Both tanks come to 10 L at 5 h, and
    both switches rest there in one decision, where the inflow and the drain of each tank cancel. An
    event stops the run at 1 h."""
    model = compile_text(RELAYS, UNITS)
    return Case(
        model.program, model.configuration, (Breakpoint('plant.tick.step[0]'),), frozenset({COMPONENT})
    )


PIPES = """
scenario "Two pipes of one delivery join and leave in one moment"
    horizon 4 h

tank:
    water: L = 100 L in [0 L,]

depot:
    note = 0
    deliver = event():
        flow first: tank.water -> SINK
            request = 2 L/h
        flow second: tank.water -> SINK
            request = 1 L/h
    tick = event():
        after 2 h:
            depot.deliver.start()
        after 1 h:
            this.note = 1
depot.tick.start()
"""


def pipes():
    """A delivery with two pipes of its own from a tank of 100 L, at 2 and 1 L/h, and no stage: it
    starts at 2 h and finishes in the same moment, where both pipes join the set of the tank and leave
    it, and their rates read zero. An event stops the run at 2 h, before the delivery, and at 3 h."""
    model = compile_text(PIPES, UNITS)
    stops = (Breakpoint('depot.tick.step[0]'), Breakpoint('depot.tick.step[1]'))
    return Case(model.program, model.configuration, stops, frozenset())


def lookups():
    """A tank of 10 L that drains at sqrt(water / 1 L) L/h, and that two flows feed, each at 1 L/h
    times a factor that it reads from its own table by the level of the tank: a moving set with two
    lookups whose key moves. An event stops the run at 1.5 h, and again at 2.5 h."""
    b = Builder(UNITS)
    early = b.template('Early', input_('level', 'L', 0), input_('factor', '', 1))
    late = b.template('Late', input_('level', 'L', 0), input_('factor', '', 1))
    b.table('early', early, ({'level': 0, 'factor': 1}, {'level': 8, 'factor': 2}, {'level': 9, 'factor': 1}))
    b.table('late', late, ({'level': 0, 'factor': 2}, {'level': 7, 'factor': 3}, {'level': 9.5, 'factor': 1}))
    rate = q(1, 'L/h')
    b.entity(
        'tank',
        value('water', 'L', q(10, 'L'), lower=0),
        value('note', '', 0),
        flow(
            'first',
            SOURCE,
            this.water,
            request=formula(early.instances.by('level').at(this.water).factor * rate),
        ),
        flow(
            'second',
            SOURCE,
            this.water,
            request=formula(late.instances.by('level').at(this.water).factor * rate),
        ),
        flow('drain', this.water, SINK, request=formula(sqrt(this.water / q(1, 'L')) * q(2, 'L/h'))),
        event('tick', after(q(1.5, 'h'), assign(this.note, 1)), after(q(1, 'h'), assign(this.note, 2))),
    )
    b.setup(start(named('tank').tick))
    stops = (Breakpoint('tank.tick.step[0]'), Breakpoint('tank.tick.step[1]'))
    return Case(b.finish(), Configuration(Request(4)), stops, frozenset({SPARSE}))


def job(name):
    """An event with a local stock `x` of 2 L that drains at 1 L/h, and two stages of 1 h and 2 h: the
    stock is empty when the occurrence finishes."""
    return event(
        name,
        value('x', 'L', 2, lower=0),
        flow('out', local.x, SINK, request=q(1, 'L/h')),
        after(q(1, 'h')),
        after(q(2, 'h')),
    )


def projections():
    """A tank of 100 L that drains at 1 L/h more than the sum of the inflows of the local stock of the
    occurrences of each of two events. The plan declares the inflow of each local stock where a read
    first asks for it (`Plan.reads_now`). The setup starts both events (`job`), and the second stage
    of the first stops the run at 3 h."""
    b = Builder(UNITS)
    b.entity(
        'm',
        value('water', 'L', 100, lower=0),
        value('c0', 'L/h', formula(fsum(this.job1.occurrences.x.inflow.actual_rate))),
        value('c1', 'L/h', formula(fsum(this.job2.occurrences.x.inflow.actual_rate))),
        flow('drain', this.water, SINK, request=formula(this.c0 + this.c1 + q(1, 'L/h'))),
        *(job(name) for name in ('job1', 'job2')),
    )
    b.setup(start(named('m').job1), start(named('m').job2))
    stops = (Breakpoint('m.job1.step[1]'),)
    return Case(b.finish(), Configuration(Request(4)), stops, frozenset({FAMILY}))


def piped_projections():
    """A tank of 100 L whose drain reads the rates of the pipes of two members. Each pipe gives 1 L/h
    more than the sum of the inflows of the local stock of the occurrences of an event of its member.
    The plan finds what the drain reads through the rate of each pipe (`Plan.field_inputs`), and
    declares the inflow of each local stock there. The setup starts both events (`job`), and the
    second stage of the first stops the run at 3 h."""
    b = Builder(UNITS)
    b.entity(
        'tank',
        value('water', 'L', 100, lower=0),
        flow(
            'drain',
            this.water,
            SINK,
            request=formula(named('p1').pipe.actual_rate + named('p2').pipe.actual_rate + q(1, 'L/h')),
        ),
    )
    for name in ('p1', 'p2'):
        b.entity(
            name,
            flow(
                'pipe',
                SOURCE,
                SINK,
                unit='L/h',
                request=formula(fsum(this.job.occurrences.x.inflow.actual_rate) + q(1, 'L/h')),
            ),
            job('job'),
        )
    b.setup(start(named('p1').job), start(named('p2').job))
    stops = (Breakpoint('p1.job.step[1]'),)
    return Case(b.finish(), Configuration(Request(4)), stops, frozenset({FAMILY, LINES}))


def two_cycles():
    """A tank whose drain reads the rates of the pipes of two hubs. The rate of each pipe is the total
    of its hub: the sum of the shares of the members of a template of its own, and each share is half
    that total. These are two cycles through a reduction, which the check of the program leaves to the
    plan. The plan finds them through the rates of the pipes (`Plan.field_inputs`), and the run fails
    at its start with the first one that it finds."""
    b = Builder(UNITS)
    b.entity(
        'tank',
        value('water', 'L', 10, lower=0),
        flow(
            'drain',
            this.water,
            SINK,
            request=formula(named('hub1').pipe.actual_rate + named('hub2').pipe.actual_rate),
        ),
    )
    for k in (1, 2):
        share = b.template(f'Share{k}', value('share', '', formula(named(f'hub{k}').total / 2)))
        b.table(f'shares{k}', share, [{'id': 'only'}])
        b.entity(
            f'hub{k}',
            value('total', '', formula(fsum(share.instances.share))),
            flow('pipe', SOURCE, SINK, unit='L/h', request=formula(this.total * q(1, 'L/h'))),
        )
    return Case(b.finish(), Configuration(Request(3)), (), frozenset())


def shared_cycle():
    """Two tanks of a template, each with a share that is half the total of a hub, and a drain at its
    share in L/h; the total of the hub is the sum of the shares: a cycle through a reduction of two
    members, which the check of the program leaves to the plan (`Plan._expansion_of`). The run fails at
    its start with the formula that the plan finds first."""
    b = Builder(UNITS)
    tank = b.template(
        'Tank',
        value('water', 'L', 10, lower=0),
        value('share', '', formula(named('hub').total / 2)),
        flow('drain', this.water, SINK, request=formula(this.share * q(1, 'L/h'))),
    )
    b.table('tanks', tank, [{'id': name} for name in ('a', 'b')])
    b.entity('hub', value('total', '', formula(fsum(tank.instances.share))))
    return Case(b.finish(), Configuration(Request(3)), (), frozenset())


def hours():
    """A tank of 10 L that drains at 2 sqrt(water / 1 L) L/h. One inflow reads a factor from a table by
    the level of the tank, which puts the set on the sparse integrator, and a factor from a table by the
    time; another inflow reads a factor from another table by the time: a moving set with two keyed
    reads by the time (`Sparse.select`). An event stops the run at 1.5 h, and again at 2.5 h."""
    b = Builder(UNITS)
    early = b.template('Early', input_('level', 'L', 0), input_('factor', '', 1))
    b.table('early', early, ({'level': 0, 'factor': 1}, {'level': 8, 'factor': 2}, {'level': 9, 'factor': 1}))
    factors = []
    for k in range(2):
        hour = b.template(f'Hour{k}', input_('hour', 'h', 0), input_('factor', '', 1))
        b.table(f'hours{k}', hour, ({'hour': 0, 'factor': 1}, {'hour': 1 + k / 4, 'factor': 2}))
        factors.append(hour.instances.by('hour').at(t).factor)
    rate = q(1, 'L/h')
    b.entity(
        'tank',
        value('water', 'L', q(10, 'L'), lower=0),
        value('note', '', 0),
        flow(
            'first',
            SOURCE,
            this.water,
            request=formula(early.instances.by('level').at(this.water).factor * rate * factors[0]),
        ),
        flow('second', SOURCE, this.water, request=formula(rate * factors[1])),
        flow('drain', this.water, SINK, request=formula(sqrt(this.water / q(1, 'L')) * q(2, 'L/h'))),
        event('tick', after(q(1.5, 'h'), assign(this.note, 1)), after(q(1, 'h'), assign(this.note, 2))),
    )
    b.setup(start(named('tank').tick))
    stops = (Breakpoint('tank.tick.step[0]'), Breakpoint('tank.tick.step[1]'))
    return Case(b.finish(), Configuration(Request(4)), stops, frozenset({SPARSE}))


def fixed_test():
    """A tank of 10 L that drains at 2 sqrt(water / 1 L) L/h, and that a flow feeds at a factor in L/h,
    which it reads from a table by the level of the tank. The factor of each row is a formula with a
    test of four inputs of the row: the sparse integrator reads the names of the test first where it
    meets the row (`Vector._fixed`), and keeps each constant that it reads. An event stops the run at
    1.5 h, and again at 2.5 h."""
    b = Builder(UNITS)
    early = b.template(
        'Early',
        input_('level', 'L', 0),
        input_('low', '', 1),
        input_('high', '', 2),
        input_('alpha', '', 3),
        input_('beta', '', 4),
        value(
            'factor', '', formula(ifelse(this.low * this.alpha < this.high * this.beta, this.low, this.high))
        ),
    )
    b.table(
        'early',
        early,
        (
            {'level': 0, 'low': 1, 'high': 2},
            {'level': 8, 'low': 2, 'high': 1},
            {'level': 9, 'low': 1, 'high': 3},
        ),
    )
    b.entity(
        'tank',
        value('water', 'L', q(10, 'L'), lower=0),
        value('note', '', 0),
        flow(
            'first',
            SOURCE,
            this.water,
            request=formula(early.instances.by('level').at(this.water).factor * q(1, 'L/h')),
        ),
        flow('drain', this.water, SINK, request=formula(sqrt(this.water / q(1, 'L')) * q(2, 'L/h'))),
        event('tick', after(q(1.5, 'h'), assign(this.note, 1)), after(q(1, 'h'), assign(this.note, 2))),
    )
    b.setup(start(named('tank').tick))
    stops = (Breakpoint('tank.tick.step[0]'), Breakpoint('tank.tick.step[1]'))
    return Case(b.finish(), Configuration(Request(4)), stops, frozenset({SPARSE}))


def held_arm():
    """A tank of 9 L that drains at sqrt(water / 1 L) L/h, and a pipe from SOURCE to SINK whose rate is
    the rate of that drain where an input is 0, else a factor that it reads from a table by twice the
    time. The input is 0: the pipe holds the arm of the drain, and the sparse integrator walks the names
    of its rate to learn whether the rate holds on a segment (`Sparse._holds`). An event stops the run
    at 1.5 h, and again at 2.5 h."""
    b = Builder(UNITS)
    early = b.template('Early', input_('hour', 'h', 0), input_('factor', 'L/h', 1))
    b.table('early', early, ({'hour': 0, 'factor': 1}, {'hour': 2, 'factor': 2}, {'hour': 3, 'factor': 1}))
    b.entity(
        'a',
        value('water', 'L', q(9, 'L'), lower=0),
        flow('drain', this.water, SINK, request=formula(sqrt(this.water / q(1, 'L')) * q(1, 'L/h'))),
    )
    b.entity(
        'tap',
        input_('mode', '', 0),
        value('note', '', 0),
        flow(
            'pipe',
            SOURCE,
            SINK,
            unit='L/h',
            request=formula(
                ifelse(
                    this.mode == 1, early.instances.by('hour').at(t * 2).factor, named('a').drain.actual_rate
                )
            ),
        ),
        event('tick', after(q(1.5, 'h'), assign(this.note, 1)), after(q(1, 'h'), assign(this.note, 2))),
    )
    b.setup(start(named('tap').tick))
    stops = (Breakpoint('tap.tick.step[0]'), Breakpoint('tap.tick.step[1]'))
    return Case(b.finish(), Configuration(Request(4)), stops, frozenset({COMPONENT, SPARSE}))


def captured_delay():
    """A tank that fills at 3 L/h. An event waits 1 h, then a delay that reads the rate of the fill, three
    values and three draws: a delay that a stage reaches waits for the settling of the round, with the
    values that it captured (`Occurrences._captured`), and its draws are entries of the trace. A second
    event stops the run at 1 h, while the delay waits."""
    b = Builder(UNITS)
    b.entity('tank', value('water', 'L', 0, lower=0), flow('fill', SOURCE, this.water, request=q(3, 'L/h')))
    b.entity(
        'clinic',
        value('a', 'h', 1),
        value('b', 'h', 2),
        value('c', 'h', 3),
        value('done', 'h', -1),
        event(
            'take',
            after(q(1, 'h')),
            after(
                named('tank').fill.actual_rate / q(3, 'L/h/h')
                + this.a
                + this.b
                + this.c
                + draw(uniform(1, 2, 'h'))
                + draw(uniform(3, 4, 'h'))
                + draw(uniform(5, 6, 'h')),
                assign(this.done, q(1, 'h')),
            ),
        ),
        event('pause', after(q(1, 'h')), after(q(1, 'h'))),
    )
    b.setup(start(named('clinic').take), start(named('clinic').pause))
    stops = (Breakpoint('clinic.pause.step[0]'),)
    return Case(b.finish(), Configuration(Request(20)), stops, frozenset({FAMILY}))


def producers():
    """Two tanks of 9 L, each with a drain at sqrt(water / 1 L) L/h that asks -1 L/h from 2 h, and a
    pipe from SOURCE to SINK at the sum of their rates: a set with no stocks that asks the sets of the
    drains for their next steps (`Sparse._prepare_step`). Both drains ask a negative rate at 2 h, and
    the run fails with the first set that it asks."""
    b = Builder(UNITS)
    for name in ('a', 'b'):
        rate = sqrt(this.water / q(1, 'L')) * q(1, 'L/h')
        b.entity(
            name,
            value('water', 'L', q(9, 'L'), lower=0),
            flow('drain', this.water, SINK, request=formula(ifelse(t < q(2, 'h'), rate, q(-1, 'L/h')))),
        )
    b.entity(
        'tap',
        flow(
            'pipe',
            SOURCE,
            SINK,
            unit='L/h',
            request=formula(named('a').drain.actual_rate + named('b').drain.actual_rate),
        ),
    )
    return Case(b.finish(), Configuration(Request(4)), (), frozenset())


def rate_cycle():
    """Three tanks that SOURCE fills. The fill of `x` reads the rates of the fills of `a` and `b`, and
    those two read the rate of each other: sets that read one another's rates (`Ways.integration`). The
    run fails at its start with the first set of the cycle that it meets again."""
    b = Builder(UNITS)
    reads = {'x': ('a', 'b'), 'a': ('b',), 'b': ('a',)}
    for name, read in reads.items():
        rate = q(1, 'L/h')
        for other in read:
            rate = named(other).fill.actual_rate + rate
        b.entity(name, value('water', 'L', 0), flow('fill', SOURCE, this.water, request=formula(rate)))
    return Case(b.finish(), Configuration(Request(1)), (), frozenset())


def moving_read():
    """A tank with two inflows, each at the level that it lacks to a mark per hour, up to 6 L/h, and a
    declared solver that gives both: its problem moves with the level. A second tank fills at the sum of
    the rates of the two inflows: a set of stocks that reads two rates of a moving solver
    (`Ways.integration`). The run fails at its start, and names the first rate that it meets."""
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
        flow(
            'top',
            SOURCE,
            this.water,
            request=formula((q(8, 'L') - this.water) / q(1, 'h')),
            capacity=q(6, 'L/h'),
        ),
    )
    b.entity(
        'provider',
        solver(
            'share',
            given('f', tank.fill),
            given('g', tank.top),
            solve_for(local.f.actual_rate),
            solve_for(local.g.actual_rate),
        ),
    )
    b.entity(
        'copy',
        value('count', 'L', 0),
        flow('take', SOURCE, this.count, request=formula(tank.fill.actual_rate + tank.top.actual_rate)),
    )
    return Case(b.finish(), Configuration(Request(1)), (), frozenset())


def releases():
    """A pool and four tanks in one moving set. Tanks `x` and `y` hold 1 L and drain at 0.1 L/h into the
    pool. Tanks `a` and `b` are empty, on their lower bound, and each fills at t L/h per hour and drains
    into the pool at 2 L/h while empty, else 0.5 L/h: the switch of each drain holds its tank on its
    bound (`held_comparisons`). Both leave the bands of their switches in one step, just after 2 h. An
    event stops the run at 1 h, in the segment that holds them, and at 2.00002 h, in that step."""
    b = Builder(UNITS)
    pool = b.entity('pool', value('used', 'L', 0))
    for name in ('x', 'a', 'y', 'b'):
        if name in ('a', 'b'):
            b.entity(
                name,
                value('water', 'L', 0, lower=0),
                flow('fill', SOURCE, this.water, request=formula(t / q(1, 'h') * q(1, 'L/h'))),
                flow(
                    'out',
                    this.water,
                    pool.used,
                    request=formula(ifelse(this.water > q(0, 'L'), q(0.5, 'L/h'), q(2, 'L/h'))),
                ),
            )
        else:
            b.entity(name, value('water', 'L', 1), flow('out', this.water, pool.used, request=q(0.1, 'L/h')))
    b.entity(
        'clock',
        value('ticks', '', 0),
        event('tick', after(q(1, 'h'), assign(this.ticks, 1)), after(q(1.00002, 'h'), assign(this.ticks, 2))),
    )
    b.setup(start(named('clock').tick))
    stops = (Breakpoint('clock.tick.step[0]'), Breakpoint('clock.tick.step[1]'))
    return Case(b.finish(), Configuration(Request(4)), stops, frozenset({COMPONENT}))


CASES = {
    **SCENARIOS,
    **{
        case.__name__: case
        for case in (
            together,
            relays,
            pipes,
            lookups,
            projections,
            piped_projections,
            two_cycles,
            shared_cycle,
            hours,
            fixed_test,
            held_arm,
            captured_delay,
            producers,
            rate_cycle,
            moving_read,
            releases,
        )
    },
}
# The kind of the failure of each case that fails.
FAILURES = {
    'two_cycles': 'reads_itself',
    'shared_cycle': 'reads_itself',
    'producers': 'bad_setting',
    'rate_cycle': 'rate_relation',
    'moving_read': 'moving_read',
}


def written(name):
    """The bytes of the file of each checkpoint of the case `name`, of the record of the run that did
    not stop, of the record of the run resumed from each file in this process, and of the files that
    each resumed run writes at its later stops, as text."""
    case = CASES[name]()
    files = []
    if case.breakpoints:
        stops, _, made = in_one_process(case)
        assert stops
        assert {connected.way for connected, _ in made.ways.sets.values()} == case.ways
        files = [dumps(stop) for stop in stops]
    record = run(case.program, case.configuration)  # a refusal of the plan is the failure of the record
    resumed, later = [], []
    for file in files:
        found = resume(case.program, loads(file))
        while isinstance(found, Checkpoint):
            later.append(dumps(found))
            found = resume(case.program, loads(later[-1]))
        resumed.append(value_bytes(found))
    return [
        *(file.hex() for file in files),
        'record',
        value_bytes(record).hex(),
        'resumed',
        *(found.hex() for found in resumed),
        'later',
        *(file.hex() for file in later),
    ]


def in_a_process_of_seed(seed, script, argument):
    environment = {**os.environ, 'PYTHONHASHSEED': seed, 'PYTHONPATH': str(ROOT), 'NAPKIN_STORE': 'off'}
    done = subprocess.run(
        [sys.executable, '-B', '-c', script, argument],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


@pytest.mark.parametrize('name', sorted(CASES))
def test_processes_of_different_hash_seeds_write_the_same_checkpoints_and_records(name):
    found = {seed: in_a_process_of_seed(seed, WRITER, name).split() for seed in SEEDS}
    files, record, resumed, later = parts(found[SEEDS[0]])
    for seed in SEEDS[1:]:
        assert parts(found[seed]) == (files, record, resumed, later), seed
    assert resumed == [record] * len(files)
    assert later == [file for k in range(len(files)) for file in files[k + 1 :]]


def parts(lines):
    """The files, the record, the resumed records and the files of the resumed runs that a process
    printed (`written`)."""
    at, middle, end = lines.index('record'), lines.index('resumed'), lines.index('later')
    return (
        [bytes.fromhex(line) for line in lines[:at]],
        bytes.fromhex(lines[at + 1]),
        [bytes.fromhex(line) for line in lines[middle + 1 : end]],
        [bytes.fromhex(line) for line in lines[end + 1 :]],
    )


@pytest.mark.parametrize('name', sorted(FAILURES))
def test_a_case_with_no_stop_fails_with_its_kind(name):
    """The case is the one that it says: its run fails with its kind, at 0 h, or at 2 h for
    `producers`."""
    case = CASES[name]()
    assert not case.breakpoints
    failure = run(case.program, case.configuration).failure
    assert failure.detail('kind') == FAILURES[name]
    assert failure.t == (2 if name == 'producers' else 0)


def test_the_tanks_meet_their_bounds_in_the_moment_of_the_stop():
    """The case is the one that it says: at its first stop the run holds the level of each tank, which
    it put on its bound in that moment."""
    case = together()
    made = Run(Plan.of(case.program, case.configuration), case.breakpoints)
    stop = made.run()
    assert stop.stop.t == 2
    assert made.bound_at == {f'tanks.{name}.water': 0 for name in TANKS}


def test_a_set_with_no_stocks_asks_its_producers_in_the_order_of_their_names(monkeypatch):
    """The pipe of `producers` asks the sets of the drains of `a` and `b` for their next steps, and the
    first that it asks stops the run at 2 h. A set of objects orders them by their hashes, which are
    their places in memory: here each way has a hash in the reverse of the order of the names of its
    stocks, so a walk of such a set asks `b` first. The pipe asks them in the order of the names."""
    reverse = {'b.water': 0, 'a.water': 1}
    monkeypatch.setattr(Way, '__hash__', lambda way: reverse.get(next(iter(way.stores), None), 2))
    case = producers()
    failure = run(case.program, case.configuration).failure
    assert failure.t == 2
    assert 'a.drain' in failure.detail('message') and 'b.drain' not in failure.detail('message')


def keyed_charge(key):
    """A tank whose stock `cost` a flow from SOURCE fills at a rate that a keyed read selects from three
    rows by `key`: `cost`, which moves, or `pick`, which a stage sets to 6 L at 2 h and which holds
    between moments. The report of `cost` at 1 h and 3 h, with its trail."""
    b = Builder(UNITS)
    tier = b.template('Tier', input_('level', 'L', 0), input_('rate', 'L/h', 1))
    for name, level, rate in (('low', 0, 1), ('mid', 5, 2), ('high', 8, 3)):
        b.member(tier, name, level=q(level, 'L'), rate=q(rate, 'L/h'))
    b.entity(
        'tank',
        value('cost', 'L', 0),
        value('pick', 'L', 0),
        flow(
            'charge',
            SOURCE,
            this.cost,
            request=formula(tier.instances.by('level').at(getattr(this, key)).rate),
        ),
        event('set', after(q(2, 'h'), assign(this.pick, q(6, 'L')))),
    )
    b.setup(start(named('tank').set))
    program, configuration = b.finish(), Configuration(Request(4))
    return report(run(program, configuration), program, configuration, ['tank.cost'], [1, 3]).values[0]


def reported(key):
    """The report of `keyed_charge(key)`, as text."""
    return repr(keyed_charge(key))


@pytest.mark.parametrize('key', ['cost', 'pick'])
def test_processes_of_different_hash_seeds_give_the_same_report_of_a_keyed_read(key):
    """The trail of `cost` asks what the charge read on each branch of its rate (`report.ran`): the
    entries of the keyed read. The leaves of that rate are the stock or the value of its key, and the
    keyed read, which has no history of its own in the record."""
    found = {seed: in_a_process_of_seed(seed, REPORTER, key) for seed in SEEDS}
    assert all(found[seed] == found[SEEDS[0]] for seed in SEEDS[1:])


@pytest.mark.parametrize('key', ['cost', 'pick'])
def test_the_record_does_not_show_which_entry_a_keyed_read_selected(key):
    """A keyed read has no history of its own in the record, whether its key moves or holds: so the
    record cannot show what the settings of the flow read on their branches (`report.ran` gives
    None), and the trail says of the rate of each row neither that the run read it nor that it did
    not (None)."""
    found = keyed_charge(key)
    exercised = {used.owner: used.exercised for used in found.trail if used.origin == 'Tier.rate'}
    assert exercised == {'low': None, 'mid': None, 'high': None}
