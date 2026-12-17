"""Every key of a keyed read by a value that moves between moments is a change of what the read gives, and
the run locates it: the inner keys, where the read selects another member, and the first key, below which
the read has no member (docs/language/values-and-types.md, "Keys"; docs/language/numerics.md, "The band
rule"; docs/engine/methods.md, "Branches and the comparison band").

A tank falls from 2000 L at 1 L/h. Two members of a table have the keys 1456.789 L (the price 5) and
987.654 L (the price 3); the table is the instances of a template, or the occurrences of an event, whose
members change in a run. `table.by(threshold).at(tank.level).price` selects the price 5 to 543.211 h,
then 3, and below the first key, from 1012.346 h on, it has no member. The mirror: a tank that rises from
0 L at 1 L/h, read at `2000 L - tank.level`, gives the same key. That read is a read at or above on the
level (`.at` reads the greatest key at or below, so a read at or above is one at reflected keys): it
selects the member whose key, 2000 L less its threshold, is the least at or above the level, and past
the last of those keys, 1012.346 L, it has no member.

- A rate (the request of a flow into a box, or the limit of a declared solver on it) reads the read at
  each key from its root on, as its step does (change 47). Past the first key it has no value: the run
  stops at the root of that key, to the crossing tolerance, with the kind `evaluation`; the record has
  each value before and none after. Behind a switch that guards it at the first key, the run goes on
  (W26). A run stopped just before the root resumes to the run that did not stop, bit for bit.
- A formula that is no rate keeps the band of each key (change 46). A watched condition that reads it
  changes where the key enters or leaves the band of a member's key, on each method on which the tank
  moves, and, past the band of the first key, the condition has no value, and the run stops there.
- A rate that reads the occurrences of an event by `t - 1 h` steps from 2 L/h to 8 L/h where that key
  reaches the start of the later occurrence, in the record and in a stage.

The expected values come from the rule, by arithmetic, and the oracle (tests/reference) gives each."""

from dataclasses import replace
from fractions import Fraction
from itertools import pairwise

import pytest

from napkin.engine import read, run
from napkin.engine.timeline import Plan, Run, dumps, loads, resume
from napkin.engine.timeline.plan import COMPONENT, DECLARED, FAMILY, LINES, MOVING_DECLARED, SPARSE
from napkin.program.build import (
    SINK,
    SOURCE,
    Builder,
    after,
    assertion,
    assign,
    constraint,
    event,
    flow,
    fmax,
    formula,
    given,
    ifelse,
    input_,
    local,
    maximize,
    named,
    param,
    q,
    solve_for,
    solver,
    start,
    t,
    this,
    value,
    when,
)
from napkin.program.checkpoint import Breakpoint, Checkpoint
from napkin.program.config import Configuration, Request
from napkin.program.record import Key, Unavailable
from tests.comparison_bands import band
from tests.engine.test_a_moment_keeps_the_side_of_a_switch import methods_at_the_horizon
from tests.reference.from_program import run_of, values_at

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}
NUMERICS = Configuration(Request(1)).numerics
CROSSING = NUMERICS.crossing
HORIZON = 1100
# The keys of the two members and their prices: the inner key, and the first key, below which the read has
# no member. The program holds the float of each, which writes it (as the oracle reads it).
INNER, FIRST = Fraction('1456.789'), Fraction('987.654')
PRICES = {'inner': 5, 'first': 3}
# The tank meets each key at 1 L/h: the times of the roots.
INNER_ROOT, ROOT = 2000 - INNER, 2000 - FIRST
HALF = band(FIRST, NUMERICS) / 2  # half the band of the first key, in h at 1 L/h
TOTAL, LEVEL = Key('box', ('total',)), Key('tank', ('level',))
REQUEST, ACTUAL = Key('box', ('add', 'request')), Key('box', ('add', 'actual_rate'))
TABLES = ('members', 'occurrences')
DIRECTIONS = ('falling', 'rising')
RATE_METHODS = {'default': None, 'sparse': SPARSE, 'moving-declared': MOVING_DECLARED}
# Times before the root of the first key, at which the record gives the rate: before and past the inner
# key, a time before the band of the first key, and times inside it.
BEFORE = (INNER_ROOT - 1, INNER_ROOT + 1, ROOT - 1, ROOT - 3 * HALF, ROOT - HALF / 5)
# Times past the root, by more than the crossing tolerance.
FROM = (ROOT + HALF / 5, ROOT + 3 * HALF, ROOT + Fraction(1, 2))
WRITES = {'same': 1, 'double': 2, 'none': None}


def asked(at):
    """The price that a rate reads at the time `at`, before the root of the first key: the price of each
    key from its root on."""
    return PRICES['inner'] if at < INNER_ROOT else PRICES['first']


def filled(end, look=None, factor=1):
    """The box at the time `end`, before the root of the first key: the integral of the price in L/h,
    times `factor` from the time `look`."""
    total = Fraction(0)
    cuts = sorted({Fraction(0), end, *(at for at in (INNER_ROOT, look) if at is not None and at < end)})
    for a, b in pairwise(cuts):
        total += (b - a) * asked(a) * (factor if look is not None and a >= look else 1)
    return total


def tolerance(total):
    """The error of the box that the solver allows: its relative tolerance of the amount, with a margin
    of 10."""
    return 10 * NUMERICS.rtol * float(total)


def table(b, kind):
    """The table of the two members: the instances of a template, or the occurrences of an event of
    `ops`, which the setup starts (`setup`)."""
    if kind == 'members':
        tier = b.template('Tier', input_('threshold', 'L', 0), input_('price', '', 1))
        b.member(tier, 'inner', threshold=q(float(INNER), 'L'), price=PRICES['inner'])
        b.member(tier, 'first', threshold=q(float(FIRST), 'L'), price=PRICES['first'])
        return tier.instances
    return named('ops').tier.occurrences


def setup(kind):
    """The starts of the setup: the occurrences of the table, where it has them."""
    if kind == 'members':
        return []
    tier = named('ops').tier
    return [
        start(tier, q(float(INNER), 'L'), PRICES['inner']),
        start(tier, q(float(FIRST), 'L'), PRICES['first']),
    ]


def tank(b, direction, request=None, *extra):
    """The tank: it falls from 2000 L, or rises from 0 L, at 1 L/h; the key of the read is its level, or
    2000 L less its level."""
    falls = direction == 'falling'
    ends = (this.level, SINK) if falls else (SOURCE, this.level)
    fill = flow('fill', *ends, request=q(1, 'L/h') if request is None else request)
    b.entity('tank', value('level', 'L', 2000 if falls else 0, lower=0), fill, *extra)
    level = named('tank').level
    return level if falls else q(2000, 'L') - level


def model(kind, direction, method=None, *, guarded=False, look=None, write='none'):
    """The program and the configuration: the box fills at the price that the read selects, in L/h, times
    `ops.factor`; behind a switch at the first key (`guarded`), 0 L/h below it. On a moving declared
    solver, the solver gives the flow its greatest rate under that limit. A stage at `look` writes the
    factor (`WRITES`), or a mark that no rate reads."""
    b = Builder(UNITS)
    rows = table(b, kind)
    key = tank(b, direction)
    rate = rows.by('threshold').at(key).price * q(1, 'L/h')
    if guarded:
        rate = ifelse(key >= q(float(FIRST), 'L'), rate, q(0, 'L/h'))
    rate = rate * named('ops').factor
    if method == MOVING_DECLARED:
        share = solver(
            'share',
            given('feed', named('box').add),
            solve_for(local.feed.actual_rate),
            constraint(local.feed.actual_rate <= rate),
            maximize(local.feed.actual_rate),
        )
        parts = [flow('add', SOURCE, this.total, request=q(8, 'L/h')), share]
    else:
        parts = [flow('add', SOURCE, this.total, request=formula(rate))]
    b.entity('box', value('total', 'L', 0, lower=0), *parts)
    ops = [value('factor', '', 1), value('mark', '', 0)]
    if kind == 'occurrences':
        ops.append(event('tier', param('threshold', 'L'), param('price', ''), after(q(5000, 'h'))))
    starts = setup(kind)
    if look is not None:
        target, written = ('mark', 1) if WRITES[write] is None else ('factor', WRITES[write])
        ops.append(event('look', after(q(float(look), 'h'), assign(getattr(this, target), written))))
        starts.append(start(named('ops').look))
    b.entity('ops', *ops)
    b.setup(*starts)
    return b.finish(), Configuration(Request(HORIZON), method=method)


def rates(record, program, key, times):
    (found,) = read(record, program, [key], [float(at) for at in times])
    return found.values


def rate_key(method):
    """The rate that the record gives: the request, or the rate that the solver gives."""
    return ACTUAL if method == MOVING_DECLARED else REQUEST


# ---- past the first key, a rate has no value: the run stops at its root ----------------------------------


@pytest.mark.parametrize('method', RATE_METHODS.values(), ids=RATE_METHODS)
@pytest.mark.parametrize('direction', DIRECTIONS)
@pytest.mark.parametrize('kind', TABLES)
def test_a_rate_whose_key_leaves_the_keys_of_its_read_stops_at_the_root_of_the_first_key(
    kind, direction, method
):
    """The run stops with `evaluation` at the root of the first key, to the crossing tolerance. Before it,
    the rate is the price of each key from its root on and the box holds its integral; after it, the record
    has no value. The oracle stops at the root, with the same values before it."""
    program, configuration = model(kind, direction, method)
    record = run(program, configuration)
    failure = record.failure
    assert failure is not None and failure.detail('kind') == 'evaluation'
    assert abs(failure.t - float(ROOT)) <= CROSSING, failure.t
    assert record.end == failure.t
    assert list(rates(record, program, rate_key(method), BEFORE)) == [float(asked(at)) for at in BEFORE]
    totals = rates(record, program, TOTAL, BEFORE)
    for found, at in zip(totals, BEFORE, strict=True):
        assert found == pytest.approx(float(filled(at)), abs=tolerance(filled(at))), at
    for key in (rate_key(method), TOTAL, LEVEL):
        assert all(isinstance(each, Unavailable) for each in rates(record, program, key, FROM)), key
    oracle, stop = run_of(program, configuration)
    assert stop is not None and oracle.view.t == ROOT
    exact = values_at(oracle, program, [TOTAL, rate_key(method)], BEFORE)
    assert exact[TOTAL] == [filled(at) for at in BEFORE]
    assert exact[rate_key(method)] == [asked(at) for at in BEFORE]
    if method is not None:
        assert methods_at_the_horizon(program, configuration, 'box.add') == [method]


def test_the_default_method_of_a_rate_that_reads_a_keyed_read_by_a_moving_value_is_sparse():
    program, configuration = model('members', 'falling', guarded=True)
    assert methods_at_the_horizon(program, configuration, 'box.add') == [SPARSE]


@pytest.mark.parametrize('method', [COMPONENT, LINES, FAMILY, DECLARED])
def test_a_method_that_holds_no_moving_keyed_read_refuses_the_rate(method):
    """Component, the lines, the family and a declared solver whose problem holds cannot hold a set whose
    rate reads a keyed read by a value that moves (docs/engine/README.md, "Connected sets and methods"):
    the run stops by name at its start."""
    program, configuration = model('members', 'falling', method, guarded=True)
    if method == DECLARED:
        program, configuration = model('members', 'falling', MOVING_DECLARED, guarded=True)
        configuration = replace(configuration, method=DECLARED)
    failure = run(program, configuration).failure
    assert failure is not None and failure.t == 0 and failure.detail('kind') == 'method_cannot_hold'


# ---- behind a switch that guards it, the run goes on ------------------------------------------------------


@pytest.mark.parametrize('method', RATE_METHODS.values(), ids=RATE_METHODS)
@pytest.mark.parametrize('direction', DIRECTIONS)
@pytest.mark.parametrize('kind', TABLES)
def test_a_rate_whose_read_a_switch_guards_at_the_first_key_completes(kind, direction, method):
    """The run completes: the rate is the price of each key from its root on, and 0 L/h from the root of
    the first key; the box holds the integral to that root, as the oracle gives it (W26)."""
    program, configuration = model(kind, direction, method, guarded=True)
    record = run(program, configuration)
    assert record.failure is None
    key = rate_key(method)
    assert list(rates(record, program, key, BEFORE)) == [float(asked(at)) for at in BEFORE]
    assert list(rates(record, program, key, FROM)) == [0.0] * len(FROM)
    total = filled(ROOT)
    (found,) = rates(record, program, TOTAL, [HORIZON])
    assert found == pytest.approx(float(total), abs=tolerance(total))
    oracle, stop = run_of(program, configuration)
    assert stop is None
    exact = values_at(oracle, program, [TOTAL, key], [HORIZON, *BEFORE, *FROM])
    assert exact[TOTAL][0] == total
    assert exact[key][1:] == [asked(at) for at in BEFORE] + [0] * len(FROM)


# ---- a run stopped just before the root -------------------------------------------------------------------

RESUMED = [
    (kind, direction, guarded, write)
    for kind in TABLES
    for direction in DIRECTIONS
    for guarded in (True, False)
    for write in ('same', 'double')
]


@pytest.mark.parametrize(('kind', 'direction', 'guarded', 'write'), RESUMED)
def test_a_run_stopped_just_before_the_root_resumes_to_the_run_that_did_not_stop(
    kind, direction, guarded, write
):
    """A stage half a band before the root of the first key writes the factor (its own value, or 2, which
    builds the set again there); the run stops at it and resumes from its checkpoint file or in place: the
    record is that of the run that did not stop, bit for bit."""
    look = ROOT - HALF
    program, configuration = model(kind, direction, guarded=guarded, look=look, write=write)
    straight = run(program, configuration)
    if guarded:
        assert straight.failure is None
    else:
        assert abs(straight.failure.t - float(ROOT)) <= CROSSING, straight.failure
    machine = Run(Plan.of(program, configuration), (Breakpoint('ops.look.step[0]'),))
    stopped = machine.run()
    assert isinstance(stopped, Checkpoint)
    assert stopped.stop.t == float(look)
    assert resume(program, loads(dumps(stopped))) == straight
    assert machine.resume() == straight


@pytest.mark.parametrize('write', ['same', 'double'])
@pytest.mark.parametrize('direction', DIRECTIONS)
def test_a_stage_just_before_the_root_leaves_the_stop_at_the_root(direction, write):
    """The stage half a band before the root of the first key builds the set again (or not): the set
    keeps the member of the first key to the root, and the run stops there."""
    look = ROOT - HALF
    program, configuration = model('members', direction, look=look, write=write)
    record = run(program, configuration)
    failure = record.failure
    assert failure is not None and failure.detail('kind') == 'evaluation'
    assert abs(failure.t - float(ROOT)) <= CROSSING, failure.t
    factor = WRITES[write]
    total = filled(BEFORE[-1], look, factor)
    (found,) = rates(record, program, TOTAL, [BEFORE[-1]])
    assert found == pytest.approx(float(total), abs=tolerance(total))
    assert list(rates(record, program, REQUEST, [ROOT - HALF / 5])) == [float(PRICES['first'] * factor)]


# ---- a watched condition on a formula that reads the keyed read, on each method ---------------------------

# How the tank moves on each method: the configuration names the method of its set; on the declared
# methods a solver gives the fill its request.
WATCH_METHODS = {
    'default': None,
    'sparse': SPARSE,
    'component': COMPONENT,
    'lines': LINES,
    'family': FAMILY,
    'declared': DECLARED,
    'moving-declared': MOVING_DECLARED,
}


def watched(kind, direction, method, watch):
    """The tank on `method`; `w.price` is the price that the read selects, a formula that is no rate. A
    trigger fires where the price falls to 3, and the stage of its firing notes the time (`fired`) and the
    price (`seen`); or an assertion holds while the price is above 4. Past the first key the price has no
    value."""
    b = Builder(UNITS)
    rows = table(b, kind)
    extra = []
    if method in (DECLARED, MOVING_DECLARED):
        extra.append(solver('share', given('out', named('tank').fill), solve_for(local.out.actual_rate)))
    key = tank(b, direction, None, *extra)
    price = rows.by('threshold').at(key).price
    parts = [value('price', '', formula(price)), value('fired', 'h', -1), value('seen', '', 0)]
    if watch == 'trigger':
        noted = after(q(0, 'h'), assign(this.fired, t), assign(this.seen, this.price))
        parts.append(event('hit', when(named('w').price <= 4, start(this.hit)), noted))
    else:
        parts.append(assertion(named('w').price >= 4))
    b.entity('w', *parts)
    ops = [value('mark', '', 0)]
    if kind == 'occurrences':
        ops.append(event('tier', param('threshold', 'L'), param('price', ''), after(q(5000, 'h'))))
    b.entity('ops', *ops)
    b.setup(*setup(kind))
    return b.finish(), Configuration(Request(HORIZON), method=method)


def exit_of(key):
    """The time at which the key of the read, falling at 1 L/h, leaves the band of the member's key `key`
    below it: the root, plus the band of the key over the rate (docs/language/numerics.md, "The band
    rule"). The read holds the member there, and selects another (or none) just past it."""
    return 2000 - key + band(key, NUMERICS)


@pytest.mark.parametrize('method', WATCH_METHODS.values(), ids=WATCH_METHODS)
@pytest.mark.parametrize('direction', DIRECTIONS)
@pytest.mark.parametrize('kind', TABLES)
def test_a_watched_condition_on_the_read_changes_at_the_band_of_each_key_and_stops_past_the_first(
    kind, direction, method
):
    """The trigger fires where the key leaves the band of the inner key, at the first float time past it,
    and the stage of its firing reads the price there, 3; the run stops with `evaluation` where the key
    leaves the band of the first key: there the condition has no value. Each time is the rule's, to the
    crossing tolerance, and the oracle's (docs/language/numerics.md, "Where a change is placed")."""
    program, configuration = watched(kind, direction, method, 'trigger')
    record = run(program, configuration)
    failure = record.failure
    assert failure is not None and failure.detail('kind') == 'evaluation', failure
    assert abs(failure.t - float(exit_of(FIRST))) <= CROSSING, failure.t
    noted = [Key('w', ('fired',)), Key('w', ('seen',))]
    found, seen = (each.values[0] for each in read(record, program, noted, [float(ROOT - 1)]))
    assert abs(found - float(exit_of(INNER))) <= CROSSING, found
    assert found > exit_of(INNER) and seen == PRICES['first']
    oracle, stop = run_of(program, configuration)
    assert stop is not None
    assert abs(oracle.view.t - exit_of(FIRST)) <= CROSSING
    exact = values_at(oracle, program, noted, [ROOT - 1])
    assert abs(exact[noted[0]][0] - exit_of(INNER)) <= CROSSING
    assert exact[noted[0]][0] > exit_of(INNER) and exact[noted[1]] == [PRICES['first']]
    if method is not None:
        assert methods_at_the_horizon(program, configuration, 'tank.fill') == [method]


@pytest.mark.parametrize('method', WATCH_METHODS.values(), ids=WATCH_METHODS)
def test_an_assertion_on_the_read_fails_where_the_key_leaves_the_band_of_the_inner_key(method):
    program, configuration = watched('members', 'falling', method, 'assertion')
    failure = run(program, configuration).failure
    assert failure is not None and failure.detail('kind') == 'assertion', failure
    assert abs(failure.t - float(exit_of(INNER))) <= CROSSING, failure.t
    oracle, stop = run_of(program, configuration)
    assert stop is not None and abs(oracle.view.t - exit_of(INNER)) <= CROSSING


# ---- a watched condition on a read whose key rises to a member (item 2 of the report of W27) -------------

KEY = Fraction('1234.5678')  # the key of the second member, in L: the water rises to it at 1 L/h


def rising(watch, method):
    """`tank.price` is the price of `Tier.instances.by(level).at(this.water)`, 1 below `KEY` and 2 from
    it, with the water rising from 0 L at 1 L/h. A trigger on the price (`price`), or on the request of a
    flow that reads it (`rate`), sets `w.fired` to the time at which it fires; an assertion holds while
    the price is below 1.5."""
    b = Builder(UNITS)
    tier = b.template('Tier', input_('level', 'L', 0), input_('price', '', 1))
    b.member(tier, 'low', level=q(0.0, 'L'), price=1)
    b.member(tier, 'high', level=q(float(KEY), 'L'), price=2)
    parts = [
        value('water', 'L', 0),
        flow('feed', SOURCE, this.water, request=q(1, 'L/h')),
        value('price', '', formula(tier.instances.by('level').at(this.water).price)),
    ]
    if watch == 'rate':
        parts += [
            value('other', 'L', 0),
            flow('pipe', SOURCE, this.other, request=formula(this.price * q(1, 'L/h'))),
        ]
    if method in (DECLARED, MOVING_DECLARED):
        parts.append(solver('share', given('out', named('tank').feed), solve_for(local.out.actual_rate)))
    b.entity('tank', *parts)
    condition = named('tank').pipe.request >= q(1.5, 'L/h') if watch == 'rate' else named('tank').price >= 1.5
    hit = event('hit', when(condition, start(this.hit)), after(q(0, 'h'), assign(this.fired, t)))
    w = [value('fired', 'h', -1), assertion(named('tank').price < 1.5) if watch == 'assertion' else hit]
    b.entity('w', *w)
    return b.finish(), Configuration(Request(1300), method=method)


RISES = [
    *((watch, name, method) for watch in ('price', 'assertion') for name, method in WATCH_METHODS.items()),
    *(('rate', name, method) for name, method in RATE_METHODS.items() if method != MOVING_DECLARED),
]


@pytest.mark.parametrize(('watch', 'name', 'method'), RISES)
def test_a_watched_condition_on_a_read_whose_key_rises_to_a_member_changes_where_the_oracle_says(
    watch, name, method
):
    """A formula that is no rate selects the member from where the water enters the band of its key:
    the trigger fires there, and the assertion fails there. A rate reads the member from the root of its
    key, as its step does: the trigger on the request fires at the root. The oracle gives each time."""
    program, configuration = rising(watch, method)
    record = run(program, configuration)
    expected = KEY if watch == 'rate' else KEY - band(KEY, NUMERICS)
    oracle, stop = run_of(program, configuration)
    if watch == 'assertion':
        failure = record.failure
        assert failure is not None and failure.detail('kind') == 'assertion', failure
        assert abs(failure.t - float(expected)) <= CROSSING, failure.t
        assert stop is not None and abs(oracle.view.t - expected) <= CROSSING
        return
    assert record.failure is None, record.failure
    fired = Key('w', ('fired',))
    (found,) = read(record, program, [fired], [1299.0])[0].values
    assert abs(found - float(expected)) <= CROSSING, found
    assert stop is None
    (exact,) = values_at(oracle, program, [fired], [Fraction(1299)])[fired]
    assert abs(exact - expected) <= CROSSING
    assert abs(found - float(exact)) <= CROSSING


# ---- a rate by `t - 1 h` over the occurrences of an event (item 1 of the report of W27) -------------------

START = 1000.0  # the start of the later occurrence: the key `t - 1 h` reaches it at 1001 h
WIDTH = 1e-9 * (START + 1)  # about a band of the time at 1001 h
LOOKS = (START + 1 - 1.5 * WIDTH, START + 1 - 0.5 * WIDTH, START + 1, START + 1 + 0.5 * WIDTH)


def occurrences(method):
    """The request of `box.feed` is the amount of `visit.occurrences.at(max(t - 1 h, 0 h))` in L/h: an
    occurrence with the amount 2 from 0 h, and one with 8 from 1000 h. A stage at each time of `LOOKS`
    reads the request (`r`) and the actual rate (`a`)."""
    b = Builder(UNITS)
    request = this.visit.occurrences.at(fmax(t - q(1, 'h'), q(0, 'h'))).amount * q(1, 'L/h')
    parts = [
        value('water', 'L', 100),
        event('visit', param('amount', ''), after(q(5000, 'h'))),
        flow('feed', SOURCE, this.water, request=formula(request)),
        event('go', after(q(START, 'h'), start(this.visit, 8))),
    ]
    if method == MOVING_DECLARED:
        parts.append(solver('share', given('out', named('box').feed), solve_for(local.out.actual_rate)))
    for i, at in enumerate(LOOKS):
        parts += [value(f'r{i}', 'L/h', 0), value(f'a{i}', 'L/h', 0)]
        looks = after(
            q(at, 'h'),
            assign(getattr(this, f'r{i}'), this.feed.request),
            assign(getattr(this, f'a{i}'), this.feed.actual_rate),
        )
        parts.append(event(f'look{i}', looks))
    b.entity('box', *parts)
    box = named('box')
    b.setup(start(box.visit, 2), start(box.go), *(start(getattr(box, f'look{i}')) for i in range(len(LOOKS))))
    return b.finish(), Configuration(Request(START + 3), method=method)


@pytest.mark.parametrize('method', RATE_METHODS.values(), ids=RATE_METHODS)
def test_a_rate_by_the_time_over_the_occurrences_of_an_event_steps_at_the_root_of_the_key(method):
    """The request is 2 L/h before 1001 h and 8 L/h from it, and so is the actual rate in the record; a
    stage reads the request so, and the actual rate as the round began: at 1001 h, the first round reads
    the rate of the step into the moment, 2 L/h (change 27). The store and the oracle agree."""
    program, configuration = occurrences(method)
    record = run(program, configuration)
    assert record.failure is None, record.failure
    expected = [2.0, 2.0, 8.0, 8.0]
    marks = [Key('box', (f'{m}{i}',)) for m in 'ra' for i in range(len(LOOKS))]
    stages = [found.values[0] for found in read(record, program, marks, [START + 2])]
    assert stages == [*expected, 2.0, 2.0, 2.0, 8.0]
    feed = [Key('box', ('feed', 'request')), Key('box', ('feed', 'actual_rate'))]
    assert [list(found.values) for found in read(record, program, feed, LOOKS)] == [expected, expected]
    oracle, stop = run_of(program, configuration)
    assert stop is None
    exact = values_at(oracle, program, [*marks, *feed], [Fraction(START + 2)])
    assert [float(exact[key][0]) for key in marks] == stages
    water = Key('box', ('water',))
    levels = rates(record, program, water, LOOKS)
    exact = values_at(oracle, program, [water], [Fraction(at) for at in LOOKS])[water]
    for found, answer in zip(levels, exact, strict=True):
        assert found == pytest.approx(float(answer), abs=1e-9 * float(answer)), (found, float(answer))
    if method is not None:
        assert methods_at_the_horizon(program, configuration, 'box.feed') == [method]
