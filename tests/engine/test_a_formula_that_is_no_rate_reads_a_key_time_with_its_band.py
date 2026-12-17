"""A formula that is no rate reads a keyed read by the time with the comparison band of its keys, at
every reader: a key time is a comparison of the time, and the time has its band (docs/language/numerics.md,
"The band rule"; docs/language/values-and-types.md, "Keys"; docs/design/decisions.md, change 46). A rate
reads the same keyed read at its key times, as its step does (W24).

`t2.price` is the price of the member of `Tier` that `Tier.instances.by(begins).at(t)` selects: one price
from 0 h and the other from the key time K. The band of K is 1e-9 x K, as the floor of a value in h is
1 h, so `price` changes at K less its band for each reader that is no rate: a stage before and after a
write of the stage, the guard of a stage, a formula that reads `price` (`t2.relay`), the record, and a
trigger, the reset of a trigger, the gate of an occurrence and an assertion over `price`, whose
condition changes where the time enters the band of K (W18). The request of a flow, a rate, reads
`price` at K. So does a stage that reads the request. A key whose band lasts no more than the crossing
tolerance changes at the key time itself, for a watched condition, as `t >= K` does.

Each case runs on each of the six methods, with a key time that is round and one that is not, with
the price rising and falling at K, and with the members of `Tier` made in the order of their keys or in
the other order. The expected values and times come from the rule, by arithmetic
(`tests/comparison_bands.py`), and the oracle (tests/reference) gives each value exactly, and each time
at which a watched condition changes to the float of the time (`Ev.entry`). A run stopped at a stage
inside the band resumes to the run that did not stop, bit for bit.

A natural key compares with its band too, as any key does: the start of an occurrence and the creation
number of a flow, of members that change in a run, for each reader that is no rate."""

from fractions import Fraction

import pytest

from napkin.engine import read, run
from napkin.engine.timeline import Plan, Run, dumps, loads, resume
from napkin.engine.timeline.plan import COMPONENT, DECLARED, FAMILY, LINES, MOVING_DECLARED, SPARSE
from napkin.program.build import (
    SOURCE,
    Builder,
    add,
    after,
    assertion,
    assign,
    event,
    flow,
    formula,
    given,
    input_,
    local,
    named,
    param,
    q,
    reset_when,
    solve_for,
    solver,
    start,
    t,
    this,
    until,
    value,
    when,
)
from napkin.program.checkpoint import Breakpoint, Checkpoint
from napkin.program.config import Configuration, Request
from napkin.program.record import Key
from tests.comparison_bands import TIME, band, clock
from tests.engine.test_a_moment_keeps_the_side_of_a_switch import methods_at_the_horizon
from tests.reference.from_program import run_of, value_at

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}
NUMERICS = Configuration(Request(1)).numerics
METHODS = (SPARSE, COMPONENT, MOVING_DECLARED, DECLARED, LINES, FAMILY)
KEYS = {'round': Fraction(1000), 'not-round': Fraction('1234.5678')}
PRICE, RELAY, REQUEST = Key('t2', ('price',)), Key('t2', ('relay',)), Key('t2', ('feed', 'request'))
# What a stage reads first, before any write of the stage, at each time: the price (`p`), which it reads
# again after a write (`q`) and in its second step, after the moment decides (`n`); the guard of a stage
# that reads the price (`g`); the formula that reads the price (`y`); and the request of the flow, a rate
# that reads the price (`r`, in L: the rate times 1 h).
MARKS = 'pqngyr'


def width(key):
    """The band of a comparison of the time with the key time `key`: the floor of a value in h is 1 h."""
    return band(key, NUMERICS, scale=1)


def times_of(key):
    """Before the band of the key time, inside it (half a band and a fifth of a band before the key
    time), at the key time, and past it (a fifth of a band, and a band and a half)."""
    b = width(key)
    return (key - 3 * b / 2, key - b / 2, key - b / 5, key, key + b / 5, key + 3 * b / 2)


def priced(key, rising, method, *, watch=('trigger', 'reset', 'gate'), created=('k0', 'k1'), times=None):
    """The program and the configuration: the price is 1 from 0 h and 2 from `key` (`rising`), or 2 and 1;
    the members of `Tier` are made in the order `created`; the flow `t2.feed` requests the price in L/h,
    on the method `method` (a declared solver gives the flow its request on the two declared methods).
    A stage at each time of `times` reads first what `MARKS` says. `watch`: what watches the price; a
    trigger fires where the price changes, so does a trigger whose reset reads the price change (it fired
    at 0 h), an occurrence waits at a gate that reads it, and an assertion fails where it changes."""
    times = times_of(key) if times is None else times
    b = Builder(UNITS)
    tier = b.template('Tier', input_('begins', 'h', 0), input_('price', '', 1))
    before, after_key = (1, 2) if rising else (2, 1)
    members = {'k0': (0, before), 'k1': (key, after_key)}
    for name in created:
        begins, price = members[name]
        b.member(tier, name, begins=q(float(begins), 'h'), price=price)
    parts = [
        value('water', 'L', 100, lower=0),
        value('price', '', formula(tier.instances.by('begins').at(t).price)),
        value('relay', '', formula(this.price * 2)),
        flow('feed', SOURCE, this.water, request=formula(this.price * q(1, 'L/h'))),
    ]
    if method in (DECLARED, MOVING_DECLARED):
        parts.append(solver('share', given('out', named('t2').feed), solve_for(local.out.actual_rate)))
    b.entity('t2', *parts)
    price = named('t2').price
    looks = []
    for i, time in enumerate(times):
        at = q(float(time), 'h')
        looks += [
            event(
                f'plook{i}',
                after(at, assign(getattr(this, f'p{i}'), price), assign(this.mark, i + 1)),
                after(q(0, 'h'), assign(getattr(this, f'n{i}'), price)),
            ),
            event(f'qlook{i}', after(at, assign(this.mark, i + 1), assign(getattr(this, f'q{i}'), price))),
            event(f'glook{i}', after(at, assign(getattr(this, f'g{i}'), 1), when=price > 1.5)),
            event(f'ylook{i}', after(at, assign(getattr(this, f'y{i}'), named('t2').relay))),
            event(
                f'rlook{i}', after(at, assign(getattr(this, f'r{i}'), named('t2').feed.request * q(1, 'h')))
            ),
        ]
    marks = (value(f'{mark}{i}', 'L' if mark == 'r' else '', 0) for i in range(len(times)) for mark in MARKS)
    b.entity('ops', value('mark', '', 0), *marks, *looks)
    crossed = price >= 1.5 if rising else price <= 1.5
    watchers, starts = [], []
    if 'trigger' in watch:
        watchers.append(event('hit', when(crossed, start(this.hit)), after(q(0, 'h'), assign(this.fired, t))))
    if 'reset' in watch:
        # It fires at 0 h, where its condition holds, and is ready again where its reset holds: then it
        # fires again, and its condition holds no more.
        again = this.count < 2
        watchers.append(
            event(
                'rearmed',
                when(again, start(this.rearmed), reset=reset_when(crossed)),
                after(q(0, 'h'), add(this.count, 1), assign(this.ready, t)),
            )
        )
    if 'gate' in watch:
        watchers.append(event('gated', until(crossed), after(q(0, 'h'), assign(this.released, t))))
        starts.append(start(named('w').gated))
    if 'assertion' in watch:
        watchers.append(assertion(price < 1.5 if rising else price > 1.5))
    b.entity(
        'w',
        *(value(name, 'h', -1) for name in ('fired', 'ready', 'released')),
        value('count', '', 0),
        *watchers,
    )
    events = 'pqgyr'
    b.setup(
        *starts,
        *(start(getattr(named('ops'), f'{name}look{i}')) for i in range(len(times)) for name in events),
    )
    return b.finish(), Configuration(Request(float(key) + 2), method=method)


def by_band(key, rising, times):
    """The price at each time for a reader that is no rate: the price from the key time where the time is
    inside the band of the key time or past it. A watched condition reads it at its moments, so it changes
    where the time enters the band (`clock`), or at the key time where that band lasts no more than the
    crossing tolerance."""
    change = key - width(key)
    before, after_key = (1, 2) if rising else (2, 1)
    return [after_key if at >= change else before for at in times]


def at_the_key(key, rising, times):
    """The price at each time for a rate: the price from the key time from the key time on."""
    before, after_key = (1, 2) if rising else (2, 1)
    return [after_key if at >= key else before for at in times]


def expected(key, rising, times):
    """{mark: [its value at each stage]} by the rule."""
    price = by_band(key, rising, times)
    return {
        'p': price,
        'q': price,
        'n': price,
        'g': [1 if value > 1.5 else 0 for value in price],
        'y': [2 * value for value in price],
        'r': at_the_key(key, rising, times),
    }


def marks(record, program, count, end):
    keys = [Key('ops', (f'{mark}{i}',)) for mark in MARKS for i in range(count)]
    found = [reading.values[0] for reading in read(record, program, keys, [float(end)])]
    return {mark: found[k * count : (k + 1) * count] for k, mark in enumerate(MARKS)}


def oracle_marks(oracle, program, count, end):
    return {
        mark: [value_at(oracle, program, Key('ops', (f'{mark}{i}',)), end) for i in range(count)]
        for mark in MARKS
    }


def watched(record, program, end):
    keys = [Key('w', (name,)) for name in ('fired', 'ready', 'released')]
    return [reading.values[0] for reading in read(record, program, keys, [float(end)])]


CASES = {
    f'{method}-{name}-{"rising" if rising else "falling"}': (method, key, rising)
    for method in METHODS
    for name, key in KEYS.items()
    for rising in (True, False)
}


@pytest.mark.parametrize('created', [('k0', 'k1'), ('k1', 'k0')], ids=['keys-in-order', 'keys-in-reverse'])
@pytest.mark.parametrize('case', CASES)
def test_each_reader_that_is_no_rate_reads_the_key_time_with_its_band(case, created):
    """Before the band of the key time a reader that is no rate reads the price from 0 h, and from the
    entry of the time into the band of the key time on the price from the key time: a stage before and
    after a write, a guard, a formula that reads the price, and the record. A trigger, the reset of a
    trigger and a gate read it so, and act where the time enters the band, K less 1e-9 x K. The request,
    a rate, reads the price at the key time, in the record and in a stage. The oracle gives the same."""
    method, key, rising = CASES[case]
    times = times_of(key)
    program, configuration = priced(key, rising, method, created=created)
    assert methods_at_the_horizon(program, configuration, 't2.feed') == [method]
    record = run(program, configuration)
    assert record.failure is None
    end = key + 1
    answer = expected(key, rising, times)
    assert marks(record, program, len(times), end) == {
        mark: [float(value) for value in values] for mark, values in answer.items()
    }
    readings = read(record, program, [PRICE, RELAY, REQUEST], [float(at) for at in times])
    assert [list(reading.values) for reading in readings] == [
        [float(value) for value in answer['p']],
        [float(value) for value in answer['y']],
        [float(value) for value in answer['r']],
    ]
    change = clock(key, NUMERICS)
    assert change == key - width(key) and change < key - NUMERICS.crossing
    # The trigger fires at the entry; the trigger that fired at 0 h is ready again there, and fires.
    assert watched(record, program, end) == pytest.approx([float(change)] * 3, rel=TIME, abs=0)
    oracle, failure = run_of(program, configuration)
    assert failure is None
    assert oracle_marks(oracle, program, len(times), end) == answer
    assert [[value_at(oracle, program, key_, at) for at in times] for key_ in (PRICE, RELAY, REQUEST)] == [
        answer['p'],
        answer['y'],
        answer['r'],
    ]
    # The oracle places the entry in exact arithmetic, and takes the first of the edges of the band in
    # floats (`Ev.entry`): it gives the float of the entry.
    assert [
        float(value_at(oracle, program, Key('w', (name,)), end)) for name in ('fired', 'ready', 'released')
    ] == [float(change)] * 3


@pytest.mark.parametrize('case', CASES)
def test_an_assertion_over_the_formula_fails_where_the_time_enters_the_band_of_the_key_time(case):
    """`assert price < 1.5` (or `> 1.5` where the price falls) breaks where the price changes for a
    reader that is no rate: where the time enters the band of the key time. The oracle fails there."""
    method, key, rising = CASES[case]
    program, configuration = priced(key, rising, method, watch=('assertion',), times=())
    record = run(program, configuration)
    change = clock(key, NUMERICS)
    assert record.failure is not None and record.failure.detail('kind') == 'assertion'
    assert record.failure.t == pytest.approx(float(change), rel=TIME, abs=0)
    oracle, failure = run_of(program, configuration)
    assert failure is not None and float(oracle.view.t) == float(change)


@pytest.mark.parametrize('rising', [True, False], ids=['rising', 'falling'])
@pytest.mark.parametrize('key', [Fraction('5.4321'), Fraction(10)], ids=['5.4321', '10'])
def test_a_key_time_whose_band_lasts_no_more_than_the_crossing_tolerance_changes_at_the_key_time(key, rising):
    """The band of a key time up to 10 h lasts no more than the crossing tolerance (1e-8 h): a watched
    condition changes at the key time itself, as `t >= K` does. A read of the record inside the band
    reads it with its band."""
    program, configuration = priced(key, rising, None, times=())
    record = run(program, configuration)
    assert record.failure is None
    change = clock(key, NUMERICS)
    assert change == key
    assert watched(record, program, key + 1) == [float(key)] * 3
    inside = [key - width(key) / 2, key]
    assert list(read(record, program, [PRICE], [float(at) for at in inside])[0].values) == [
        float(value) for value in by_band(key, rising, inside)
    ]
    assert by_band(key, rising, inside) == [2 if rising else 1] * 2
    oracle, failure = run_of(program, configuration)
    assert failure is None
    assert [
        value_at(oracle, program, Key('w', (name,)), key + 1) for name in ('fired', 'ready', 'released')
    ] == [key] * 3


@pytest.mark.parametrize('step', [0, 1], ids=['opening', 'after-the-decision'])
@pytest.mark.parametrize(
    'place', [1, 2, 3], ids=['half-a-band-before', 'a-fifth-of-a-band-before', 'key-time']
)
@pytest.mark.parametrize('method', [SPARSE, FAMILY, DECLARED])
def test_a_run_stopped_at_a_stage_inside_the_band_resumes_to_the_run_that_did_not_stop(method, place, step):
    """The run stops at a stage inside the band of the key time (or at its second step), and resumes from
    its checkpoint file or in place: the record, what the stages read and when the watched conditions
    acted are those of the run that did not stop, bit for bit, and the rule's."""
    key = KEYS['not-round']
    times = times_of(key)
    program, configuration = priced(key, True, method)
    straight = run(program, configuration)
    end = key + 1
    found = marks(straight, program, len(times), end)
    answer = expected(key, True, times)
    assert found == {mark: [float(value) for value in values] for mark, values in answer.items()}
    machine = Run(Plan.of(program, configuration), (Breakpoint(f'ops.plook{place}.step[{step}]'),))
    stopped = machine.run()
    assert isinstance(stopped, Checkpoint)
    assert stopped.stop.t == float(times[place])
    for resumed in (resume(program, loads(dumps(stopped))), machine.resume()):
        assert resumed == straight
        assert marks(resumed, program, len(times), end) == found
        assert watched(resumed, program, end) == watched(straight, program, end)


NATURAL = {'occurrences': (Fraction(1000), 2, 8), 'flows': (Fraction(1), 1, 5)}


def natural(collection, method, cursor):
    """A formula that reads a keyed read of members that change in a run by their natural key, with the
    key `cursor`, which a stage writes at 1000.5 h: the occurrences of `visit` by their starts (one
    with the amount 2 from 0 h, one with 8 from 1000 h), or the flows into `water` by their creation
    numbers (`feed`, of 1 L/h, the first, and `pipe` of an occurrence, of 5 L/h). A stage at 1001 h
    reads it before (`p`) and after (`q`) a write, a trigger fires where it reaches the later member."""
    b = Builder(UNITS)
    unit = 'L/h' if collection == 'flows' else ''
    threshold = q(NATURAL[collection][2], unit) if unit else NATURAL[collection][2]
    if collection == 'occurrences':
        picked = formula(this.visit.occurrences.at(this.cursor).amount)
    else:
        picked = formula(this.water.inflow.flows.at(this.cursor).request)
    parts = [
        value('water', 'L', 100),
        value('cursor', '', 0),
        value('fired', 'h', -1),
        *(value(name, unit, 0) for name in ('p', 'q')),
        value('mark', '', 0),
        flow('feed', SOURCE, this.water, request=q(1, 'L/h')),
        event('visit', param('amount', ''), after(q(5000, 'h'))),
        event('deliver', flow('pipe', SOURCE, named('box').water, request=q(5, 'L/h')), after(q(5000, 'h'))),
        event('go', after(q(1000, 'h'), start(this.visit, 8))),
        value('picked', unit, picked),
        event('set', after(q(1000.5, 'h'), assign(this.cursor, float(cursor)))),
        event(
            'look',
            after(
                q(1001, 'h'), assign(this.p, this.picked), assign(this.mark, 1), assign(this.q, this.picked)
            ),
        ),
        event(
            'hit', when(this.picked >= threshold, start(this.hit)), after(q(0, 'h'), assign(this.fired, t))
        ),
    ]
    if method in (DECLARED, MOVING_DECLARED):
        parts.append(solver('share', given('out', named('box').feed), solve_for(local.out.actual_rate)))
    b.entity('box', *parts)
    box = named('box')
    starts = (start(box.deliver),) if collection == 'flows' else ()
    b.setup(start(box.visit, 2), *starts, start(box.go), start(box.set), start(box.look))
    return b.finish(), Configuration(Request(1002), method=method)


# Family holds a connected set of one flow only (docs/engine/README.md, "Connected sets and methods"),
# and the flows into `water` are two: the flows run on the other five methods.
PAIRS = [
    (method, collection)
    for method in METHODS
    for collection in NATURAL
    if (method, collection) != (FAMILY, 'flows')
]


@pytest.mark.parametrize('inside', [True, False], ids=['inside-the-band', 'past-the-band'])
@pytest.mark.parametrize(('method', 'collection'), PAIRS)
def test_a_formula_that_is_no_rate_reads_a_natural_key_with_its_band(method, collection, inside):
    """A key half a band below the natural key of the later member (the start of an occurrence at 1000 h,
    the creation number 1 of a flow) selects that member, for a reader that is no rate: a stage before
    and after a write, a trigger, where the stage writes the key, and the record; a key a band and a
    half below selects the earlier one. The oracle gives the same."""
    key, earlier, later = NATURAL[collection]
    cursor = key - (Fraction(1, 2) if inside else Fraction(3, 2)) * band(key, NUMERICS, scale=1)
    program, configuration = natural(collection, method, cursor)
    record = run(program, configuration)
    assert record.failure is None
    found = later if inside else earlier
    fired = 1000.5 if inside else -1
    names = ('p', 'q', 'picked', 'fired')
    keys = [Key('box', (name,)) for name in names]
    assert [reading.values[0] for reading in read(record, program, keys, [1001.5])] == [
        float(found),
        float(found),
        float(found),
        fired,
    ]
    oracle, failure = run_of(program, configuration)
    assert failure is None
    assert [value_at(oracle, program, key_, Fraction('1001.5')) for key_ in keys] == [
        found,
        found,
        found,
        fired,
    ]
