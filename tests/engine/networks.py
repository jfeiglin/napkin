"""Small random networks of stores and flows whose moments meet: the one generator of them.

`network(seed)` makes a program of one or two stores and one to three flows. The requests change at
times that a stage or a key time meets often (`KINDS`), a stage reads a rate at a time that crossings
and key times meet often, and two firings at one time start an occurrence whose pipe joins a store
and then read a rate. `tests/engine/test_clock_moments.py` compares each network with the reference
interpreter, and `tests/engine/test_differential.py` runs it on each method that can hold it.
"""

from __future__ import annotations

import random
from fractions import Fraction

from napkin.program.build import (
    SINK,
    SOURCE,
    Builder,
    after,
    assign,
    endpoint,
    event,
    flow,
    fmin,
    formula,
    ifelse,
    input_,
    local,
    named,
    param,
    q,
    reset_when,
    start,
    t,
    this,
    value,
    when,
)
from napkin.program.record import Key

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}
HORIZON = 4
TIMES = [Fraction(k, 4) for k in range(4 * HORIZON + 1)]
STORES = {  # start, lower, upper
    'empty': (0, 0, None),
    'stocked': (6, 0, None),
    'full': (8, 0, 8),
    'small': (2, 0, 10),
}
LOOK = 'ops.look.step[0]'  # the reading stage, where the runs with an edit stop
COMPARE = ('lt', 'le', 'gt', 'ge')
FACTORS = (
    {'hour': 0, 'factor': 1},
    {'hour': 1, 'factor': 2},
    {'hour': 2, 'factor': 1},
    {'hour': 3, 'factor': 3},
)
# The kinds of a request (`network`): a constant, a branch on the time, a branch on a store, a keyed
# read by the time, and the least of a constant and a branch on the time.
KINDS = ('constant', 'time', 'store', 'keyed', 'least')


def rate(number):
    return q(number, 'L/h')


def compared(op, left, right):
    return {'lt': left < right, 'le': left <= right, 'gt': left > right, 'ge': left >= right}[op]


def network(seed, *, empty_time=None, drawn=None):
    """A random program (see the module): stores `s<k>.water`, flows `f<k>.pipe`, the table
    `readings`, and the operator `ops`, whose events read the rates. Gives the program, the keys to
    compare, and an edit of a store (its key and a level within its bounds). The kind of each request
    (`KINDS`) is appended to the list `drawn`, when one is given."""
    rng = random.Random(seed)
    b = Builder(UNITS)
    readings = b.template('Reading', input_('hour', 'h', 0), input_('factor', '', 1))
    b.table('readings', readings, FACTORS)
    factor = readings.instances.by('hour').at(t).factor
    count = rng.randint(1, 2)
    kinds = [rng.choice(list(STORES)) for _ in range(count)]
    ends = list(range(count))

    def level(s):
        return named(f's{s}').water

    def request():
        """A request whose condition changes at a time that a stage or a key time meets often."""
        r1, r2 = rng.choice([0, Fraction(1, 2), 1, 2]), rng.choice([Fraction(1, 2), 1, 2, 3])
        kind = rng.choice(['constant', 'time', 'time', 'store', 'store', 'keyed', 'least'])
        if drawn is not None:
            drawn.append(kind)
        if kind == 'constant':
            return rate(r2)
        if kind == 'time':
            test = compared(rng.choice(COMPARE), t, q(rng.choice([1, 2, 3]), 'h'))
            return formula(ifelse(test, rate(r1), rate(r2)))
        if kind == 'store':
            test = compared(rng.choice(COMPARE), level(rng.choice(ends)), q(rng.choice([1, 2, 4, 6, 8]), 'L'))
            return formula(ifelse(test, rate(r1), rate(r2)))
        if kind == 'keyed':
            return formula(factor * rate(r2))
        return formula(fmin(rate(r2), ifelse(t >= q(rng.choice([1, 2, 3]), 'h'), rate(r1), rate(3))))

    flows = []
    for _ in range(rng.randint(1, 3)):
        source = rng.choice([None, None, *ends])
        sink = rng.choice([s for s in [None, *ends] if s != source or s is None])
        if source is None and sink is None:
            sink = rng.choice(ends)
        flows.append((source, sink, request()))
    for s, kind in enumerate(kinds):
        start_level, lower, upper = STORES[kind]
        capacity = rng.choice([None, None, None, rate(3)])
        b.entity(
            f's{s}',
            value('water', 'L', start_level, lower=lower, upper=upper, outflow=endpoint(capacity=capacity)),
        )

    def end(s, outside):
        return outside if s is None else level(s)

    for k, (source, sink, asked) in enumerate(flows):
        b.entity(f'f{k}', flow('pipe', end(source, SOURCE), end(sink, SINK), request=asked))

    # The pipe of an occurrence of `deliver` drains `delivered`: its outflow has a flow to read.
    delivered = rng.choice(ends)
    met = {(delivered, 'outflow')}
    for source, sink, _ in flows:
        met |= {(source, 'outflow'), (sink, 'inflow')}
    reads = [named(f'f{k}').pipe.actual_rate for k in range(len(flows))]
    reads += [
        getattr(level(s), side).actual_rate
        for s in ends
        for side in ('outflow', 'inflow')
        if (s, side) in met
    ]
    picked = rng.choice(reads)
    # The reading stage, at a time that crossings and key times meet often, and the next round's.
    looking = [after(q(rng.choice([1, 2, 2, 3]), 'h'), assign(this.seen, rng.choice([picked, this.twice])))]
    if rng.random() < 0.5:
        looking.append(after(q(0, 'h'), assign(this.again, picked)))
    parts = [
        value('seen', 'L/h', -1),
        value('again', 'L/h', -1),
        value('noted', 'L/h', -1),
        value('twice', 'L/h', formula(picked * 2)),
        event('look', *looking),
    ]
    # Two firings at one time: the first starts `deliver`, whose pipe joins a store; the second
    # captures, passes or waits on a rate (read after the first, before the flows settle again).
    if rng.random() < 0.6:
        at = q(rng.choice([1, 2, 3]), 'h')
        pipe = flow('pipe', level(delivered), SINK, request=rate(rng.choice([1, 2])))
        parts.append(
            event(
                'deliver', pipe, after(q(1, 'h')), when(t >= at, start(this.deliver), reset=reset_when(False))
            )
        )
        watched = rng.choice([picked, level(delivered).outflow.actual_rate])
        how = rng.choice(['capture', 'argument', 'delay', 'none'])
        if how == 'capture':
            note = when(
                t >= at,
                start(this.note, local.got),
                reset=reset_when(False),
                captures=(value('got', 'L/h', watched),),
            )
        else:
            note = when(
                t >= at, start(this.note, watched if how == 'argument' else rate(1)), reset=reset_when(False)
            )
        delay = watched * q(1, 'h*h/L') if how == 'delay' else q(0, 'h')
        if how != 'none':
            parts.append(
                event(
                    'note', param('copy', 'L/h'), after(delay, assign(named('ops').noted, local.copy)), note
                )
            )
    b.entity('ops', *parts)
    b.setup(start(named('ops').look))
    if empty_time is not None:
        idle = b.entity('unrelated', event('wait', after(q(empty_time, 'h'))))
        b.setup(start(idle.wait))
    keys = [Key(f's{s}', ('water',)) for s in ends] + [
        Key('ops', (name,)) for name in ('seen', 'again', 'noted')
    ]
    edited = rng.choice(ends)
    _, lower, upper = STORES[kinds[edited]]
    return b.finish(), keys, (Key(f's{edited}', ('water',)), rng.choice([lower, upper or 5]))
