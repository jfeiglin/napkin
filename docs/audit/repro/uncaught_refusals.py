"""Section 3.6 of the audit: three refusals leave `run()` as exceptions, not as named failures.

Usage, from the root of the repository:

    python docs/audit/repro/uncaught_refusals.py

Each program passes `Builder.finish()`, which runs the check of a program.

1. A formula of a member reads a capacity that the flow leaves out.
2. A stage of an event reads it, at 1 h of the run.
3. A stage assigns a collection.
"""

import traceback

from napkin.engine import run
from napkin.program.build import (
    SINK,
    Builder,
    after,
    assign,
    event,
    flow,
    formula,
    fsum,
    group_of,
    input_,
    literal,
    named,
    q,
    start,
    this,
    value,
)
from napkin.program.config import Configuration, Request

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}


def attempt(label, make):
    print(f'--- {label}')
    try:
        program = make()
    except Exception as problem:
        print(f'  the check refused: {type(problem).__name__}: {str(problem)[:240]}')
        return
    print('  the check of the program accepts it')
    try:
        record = run(program, Configuration(Request(4)))
    except Exception as problem:
        print(f'  run() RAISED {type(problem).__module__}.{type(problem).__name__}: {str(problem)[:240]}')
        frames = traceback.extract_tb(problem.__traceback__)
        print('  through: ' + ' > '.join(f'{frame.name}:{frame.lineno}' for frame in frames[-6:]))
        return
    failure = record.failure
    print('  record.failure:', None if failure is None else (failure.t, failure.detail('message')[:240]))


def formula_reads_a_capacity_left_out():
    b = Builder(UNITS)
    b.entity('s0', value('water', 'L', 10, lower=0, upper=10))
    b.entity('a', flow('pipe', named('s0').water, SINK, request=q(3, 'L/h')))
    b.entity('m', value('seen', 'L/h', formula(named('a').pipe.capacity)))
    return b.finish()


def stage_reads_a_capacity_left_out():
    b = Builder(UNITS)
    b.entity('s0', value('water', 'L', 10, lower=0, upper=10))
    b.entity('a', flow('pipe', named('s0').water, SINK, request=q(3, 'L/h')))
    b.entity(
        'ops',
        value('kept', 'L/h', 0),
        event('look', after(q(1, 'h'), assign(this.kept, named('a').pipe.capacity))),
    )
    b.setup(start(named('ops').look))
    return b.finish()


def stage_assigns_a_collection():
    b = Builder(UNITS)
    pump = b.template('Pump', input_('rate', 'L/h', 1))
    b.member(pump, 'p1')
    b.member(pump, 'p2')
    b.entity(
        'station',
        value('pumps', group_of('Pump'), literal(named('p1'), named('p2'))),
        value('total', 'L/h', formula(fsum(this.pumps.rate))),
        event('drop', after(q(1, 'h'), assign(this.pumps, literal(named('p1'))))),
    )
    return b.finish()


attempt(
    '1. a formula of a member reads a capacity that the flow leaves out', formula_reads_a_capacity_left_out
)
attempt('2. a stage reads a capacity that the flow leaves out', stage_reads_a_capacity_left_out)
attempt('3. a stage assigns a collection', stage_assigns_a_collection)
