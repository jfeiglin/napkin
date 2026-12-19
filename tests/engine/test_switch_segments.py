"""A segment follows its incoming rate until the store reaches the switch. Each level here comes
from adding the rates on the two sides for the time spent on each. A cut, an edit and a restored
checkpoint must use the same trajectory.
"""

import math
from fractions import Fraction as F

import pytest

from napkin.engine import read, run
from napkin.engine.field import at_start
from napkin.engine.timeline import Plan, Run, dumps, loads
from napkin.engine.timeline.ways import Ways
from napkin.program.build import (
    SINK,
    SOURCE,
    Builder,
    after,
    assign,
    endpoint,
    event,
    flow,
    fmax,
    formula,
    given,
    ifelse,
    input_,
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
from napkin.program.checkpoint import Breakpoint, Checkpoint
from napkin.program.config import Configuration, Numerics, Request
from napkin.program.record import Key
from tests.comparison_bands import band_samples
from tests.engine.networks import LOOK, UNITS, network, rate
from tests.engine.test_round_rate_reads import check
from tests.reference.from_program import run_of, value_at


def tank(level, condition, first, second, *, upper=None, drain=0, pump_at=None, observation=2):
    builder = Builder(UNITS)
    parts = [
        value('water', 'L', level, lower=0, upper=upper),
        value('seen', 'L/h', -1),
        flow('fill', SOURCE, this.water, request=formula(ifelse(condition, rate(first), rate(second)))),
        event('look', after(q(observation, 'h'), assign(this.seen, this.fill.actual_rate))),
    ]
    if drain:
        parts.append(
            flow(
                'drain',
                this.water,
                SINK,
                request=formula(ifelse(this.water > q(8, 'L'), rate(2), rate(drain))),
            )
        )
    if pump_at is not None:
        parts.append(
            event(
                'pump',
                flow('draw', this.water, SINK, request=rate(2)),
                after(q(1, 'h')),
                when(t >= q(pump_at, 'h'), start(this.pump), reset=reset_when(False)),
            )
        )
    builder.entity('tank', *parts)
    builder.setup(start(named('tank').look))
    return builder.finish()


def test_fill_slows_when_the_tank_reaches_one_litre():
    """Clock seed 412. The fill reaches 1 L at 1 h and gains 1/8 L in the next quarter hour."""
    program = tank(0, this.water < q(1, 'L'), 1, F(1, 2))
    check(program, 3, [('tank.water', 1, 1), ('tank.water', F(5, 4), F(9, 8))])


def test_finishing_a_drain_sends_water_back_across_the_switch():
    """Clock seed 597. Removing the pump sends the tank back through 6 L at 20/9 h."""
    program = tank(6, this.water >= q(6, 'L'), 1, 2, drain=F(1, 2), pump_at=1)
    # The additional drain takes the tank from 13/2 to 6 at 4/3 h, then to 17/3 at 2 h.
    # After it finishes, the tank reaches 6 again at 20/9 h and gains 1/2 L/h.
    check(
        program,
        4,
        [('tank.water', 2, F(17, 3)), ('tank.water', F(20, 9), 6), ('tank.water', F(9, 4), F(433, 72))],
    )


def test_an_edit_releases_a_full_tank_and_its_fill_slows_at_one_litre():
    """Clock seed 1923. The edit at 2 h releases the fill, which reaches 1 L at 7/3 h."""
    program = tank(8, this.water <= q(1, 'L'), 3, 2, upper=8)
    check(program, 3, [('tank.water', F(5, 2), 8)])
    check(
        program,
        3,
        [('tank.water', F(7, 3), 1), ('tank.water', F(5, 2), F(4, 3))],
        (Key('tank', ('water',)), 0),
        origin='tank.look.step[0]',
    )


def test_the_fill_switches_when_the_drain_fires():
    """Clock seed 2027. The store reaches exactly 8 L when the drain fires at 3 h."""
    program = tank(2, this.water <= q(8, 'L'), 2, 1, upper=10, pump_at=3, observation=1)
    # At 3 h the rising tank reaches 8 L and the drain starts. Below 8 L the 2 L/h fill
    # balances it, so the tank stays at 8 L through the next half hour.
    check(program, 4, [('tank.water', 3, 8), ('tank.water', F(7, 2), 8)])


def test_a_new_drain_reverses_the_departure_at_a_level_and_clock_switch():
    """Clock seed 700. An edit empties the tank at 1 h. The 2 L/h fill and 1 L/h
    drain bring it to 2 L at 3 h. The fill then drops to 1/2 L/h and a second
    1 L/h drain starts. The level falls, so the first drain also takes 1 L/h."""
    program, _, edit = network(700)
    check(
        program,
        4,
        [('s0.water', 3, 2), ('s0.water', F(13, 4), F(13, 8)), ('f0.pipe.actual_rate', F(13, 4), 1)],
        edit,
        origin=LOOK,
    )


def test_an_edit_above_a_located_switch_leaves_the_replacement_stock_on_its_side():
    """Clock seed 305. A 3 L/h fill and two 1 L/h drains take the tank from 2 to 4 L at 2 h.
    The breakpoint puts 10 L in it. Above 4 L only the drains run, leaving 9.5 L at 2.25 h."""
    program, _, edit = network(305)
    check(
        program,
        4,
        [('s0.water', 2, 10), ('f1.pipe.actual_rate', 2, 0), ('s0.water', F(9, 4), F(19, 2))],
        edit,
        origin=LOOK,
    )


def test_two_fills_switch_together_when_the_clock_and_level_reach_their_thresholds():
    """Clock seed 1187. At 2 h the edit empties the tank. Two fills of 1 L/h
    bring it to 2 L at 3 h; one switches on the clock and the other on the rising
    level. Together they add 4 L/h for the next quarter hour."""
    program, _, edit = network(1187)
    check(
        program,
        4,
        [
            ('s1.water', 3, 2),
            ('s1.water', F(13, 4), 3),
            ('f0.pipe.actual_rate', F(13, 4), 2),
            ('f1.pipe.actual_rate', F(13, 4), 2),
        ],
        edit,
        origin=LOOK,
    )


def test_a_drain_that_slows_as_the_tank_empties_has_no_water_left_to_take():
    """Clock seed 1319. The tank starts at 2 L and drains 2 L/h to 0 at 1 h.
    It then asks for 1 L/h. With no inflow the tank and its actual drain stay at zero."""
    program, _, _ = network(1319)
    check(program, 4, [('s1.water', 1, 0), ('s1.water', F(5, 4), 0), ('f0.pipe.actual_rate', F(5, 4), 0)])


@pytest.mark.parametrize(
    'method', [None, 'sparse', 'moving_declared'], ids=['component', 'sparse', 'declared']
)
def test_a_trial_keeps_the_branch_of_its_segment(method):
    """A tank starts at 1 L. Below 3 L the rate is water / 1 h, then it is 7 L/h. A trial state of the
    solver past the switch (4 L, say) still uses the first branch and asks for 4 L/h, so the switch is
    where the closed form puts it: the water reaches 3 L at log(3) h, and the tank holds
    3 + 7*(2 - log(3)) litres at 2 h."""
    builder = Builder(UNITS)
    tank = builder.entity(
        'tank',
        value('water', 'L', 1, lower=0),
        flow(
            'fill',
            SOURCE,
            this.water,
            request=formula(ifelse(this.water < q(3, 'L'), this.water / q(1, 'h'), rate(7))),
        ),
    )
    if method == 'moving_declared':  # a solver of its own solves for the rate of the fill
        builder.entity(
            'provider', solver('dispatch', given('fill', tank.fill), solve_for(local.fill.actual_rate))
        )
    program = builder.finish()
    record = run(program, Configuration(Request(2), method=method))
    assert record.failure is None
    switch = math.log(3)
    water, fill = read(
        record, program, ['tank.water', 'tank.fill.actual_rate'], [switch - 1e-7, switch + 1e-7, 2]
    )
    assert water.values == pytest.approx((3, 3, 3 + 7 * (2 - switch)))
    assert fill.values == pytest.approx((3, 7, 7))


def test_sparse_template_rows_keep_their_own_branches():
    """Four rows start at 1 L. Two start below their switch and fill at water / 1 h until the water
    reaches the switch, at log(mark) h, then at 7 L/h. Two start above it and fill at 7 L/h. Each pair
    uses the same vector expression, and each row keeps its own branch."""
    builder = Builder(UNITS)
    supply = builder.entity('supply', value('stock', 'L', 100, lower=0))
    cell = builder.template(
        'Cell',
        input_('mark', 'L', 0),
        value('water', 'L', 1, lower=0, inflow=endpoint(capacity=rate(12))),
        flow(
            'fill',
            supply.stock,
            this.water,
            request=formula(ifelse(this.water < this.mark, this.water / q(1, 'h'), rate(7))),
        ),
    )
    builder.table('cells', cell, [{'mark': 3}, {'mark': 0.5}, {'mark': 4}, {'mark': 0.25}])
    program = builder.finish()
    config = Configuration(Request(2), method='sparse')
    _, _, ways = at_start(Run(Plan.of(program, config)))
    assert [way.method for way in ways] == ['sparse']
    record = run(program, config)
    assert record.failure is None
    rows = [f'cells[{row}].water' for row in range(4)]
    below = [mark + 7 * (2 - math.log(mark)) for mark in (3, 4)]
    assert [column.values[0] for column in read(record, program, rows, [2])] == pytest.approx(
        [below[0], 15, below[1], 15]
    )


@pytest.mark.parametrize('way', ['component', 'sparse'])
@pytest.mark.parametrize(
    ('guard', 'gap'),
    [('clock', gap) for gap in (-2, -1, 0, 1, 2)] + [('level', gap) for gap in (-2, -0.5, 0, 0.5, 2)],
)
def test_a_located_switch_belongs_to_the_scheduled_moment_only_inside_its_time_band(way, gap, guard):
    """An authored binary clock time tests the closed edge exactly. A located store crossing
    tests both sides with room for roundoff in the numerical trajectory."""
    crossing = 2**-16
    located = 1 + crossing * gap
    condition = t < q(located, 'h') if guard == 'clock' else this.water < q(located, 'L')
    builder = Builder(UNITS)
    builder.entity(
        'tank',
        value('water', 'L', 0, lower=0, inflow=endpoint(capacity=rate(10)) if way == 'sparse' else None),
        value('incoming', 'L/h', -1),
        value('outgoing', 'L/h', -1),
        flow('fill', SOURCE, this.water, request=formula(ifelse(condition, rate(1), rate(3)))),
        event(
            'look',
            after(q(1, 'h'), assign(this.incoming, this.fill.actual_rate)),
            after(q(0, 'h'), assign(this.outgoing, this.fill.actual_rate)),
        ),
    )
    builder.setup(start(named('tank').look))
    method = 'sparse' if way == 'sparse' else None
    program = builder.finish()
    config = Configuration(Request(2), numerics=Numerics(crossing=crossing), method=method)
    _, _, (instance,) = at_start(Run(Plan.of(program, config)))
    assert instance.method == way
    record = run(program, config)
    assert record.failure is None
    oracle, error = run_of(program, config)
    assert error is None
    observed = read(record, program, ['tank.incoming', 'tank.outgoing'], [1])
    grouped = abs(gap) <= 1 and (guard == 'clock' or gap == 0)
    incoming = 3 if gap < 0 and not grouped else 1
    outgoing = 1 if gap > 0 and not grouped else 3
    assert [item.values[0] for item in observed] == [incoming, outgoing]
    assert [value_at(oracle, program, Key('tank', (name,)), 1) for name in ('incoming', 'outgoing')] == [
        incoming,
        outgoing,
    ]
    contacts = [
        (entry.t, entry.part, entry.detail('located')) for entry in record.entries('contact') if entry.t == 1
    ]
    assert contacts == ([(1, 'tank.fill', pytest.approx(located, abs=2e-14))] if grouped else [])


@pytest.mark.parametrize('gap', [F(-1, 10**10), F(1, 10**10)], ids=['early', 'late'])
@pytest.mark.parametrize('way', ['component', 'sparse', 'declared'])
def test_a_clock_inside_the_comparison_band_of_a_stage_keeps_its_outgoing_rate(gap, way):
    at = 2 + gap
    b = Builder(UNITS)
    tank = b.entity(
        'tank',
        value('water', 'L', 0, lower=0, inflow=endpoint(capacity=rate(10)) if way == 'sparse' else None),
        value('incoming', 'L/h', 0),
        value('outgoing', 'L/h', 0),
        flow('fill', SOURCE, this.water, request=formula(ifelse(t <= q(2, 'h'), rate(1), rate(3)))),
        event(
            'look',
            after(q(at, 'h'), assign(this.incoming, this.fill.actual_rate)),
            after(q(0, 'h'), assign(this.outgoing, this.fill.actual_rate)),
        ),
    )
    if way == 'declared':
        b.entity('provider', solver('dispatch', given('fill', tank.fill), solve_for(local.fill.actual_rate)))
    b.setup(start(named('tank').look))
    program = b.finish()
    rec = run(program, Configuration(Request(3), method='sparse' if way == 'sparse' else None))
    assert rec.failure is None
    (clock,) = rec.entries('contact', 'tank.fill')
    assert clock.t == float(at) and clock.detail('located') == 2
    rows = read(rec, program, ['tank.incoming', 'tank.outgoing', 'tank.water'], [3])
    assert [row.values[0] for row in rows] == pytest.approx(
        [1, 3, float(at + 3 * (3 - at))], abs=1e-12, rel=0
    )


@pytest.mark.parametrize('capped', [False, True], ids=['component', 'sparse'])
@pytest.mark.parametrize('rebuild', [False, True], ids=['same set', 'rewritten request'])
def test_a_grouped_clock_switch_stays_consumed_through_two_short_subsequent_waits(capped, rebuild):
    """An early stage groups the 2 h switch. The two waits of 1e-9 h precede its original
    clock time. The shared rate stays 1, including across a rebuild and a restored breakpoint."""
    builder = Builder(UNITS)
    first = F(2) - F(5, 10**9)
    short = q(F(1, 10**9), 'h')
    names = ('first', 'shared', 'later', 'last')
    reset = (assign(this.want, rate(4)),) if rebuild else ()
    builder.entity(
        'tank',
        value('water', 'L', 0, lower=0, inflow=endpoint(capacity=rate(10)) if capped else None),
        value('want', 'L/h', 4),
        *(value(name, 'L/h', -1) for name in names),
        flow('fill', SOURCE, this.water, request=formula(ifelse(t < q(2, 'h'), this.want, rate(1)))),
        event(
            'look',
            after(q(first, 'h'), assign(this.first, this.fill.actual_rate)),
            after(q(0, 'h'), assign(this.shared, this.fill.actual_rate), *reset),
            after(short, assign(this.later, this.fill.actual_rate), *reset),
            after(short, assign(this.last, this.fill.actual_rate)),
        ),
    )
    builder.setup(start(named('tank').look))
    program, config = builder.finish(), Configuration(Request(3), method='sparse' if capped else None)
    paused = Run(Plan.of(program, config), [Breakpoint('tank.look.step[2]')])
    stop = paused.run()
    assert isinstance(stop, Checkpoint)
    restored = Run.restored(Plan.of(program, config), loads(dumps(stop)))
    for record in (run(program, config), paused.resume(), restored.resume()):
        readings = read(record, program, [f'tank.{name}' for name in names], [3])
        assert record.failure is None
        assert [row.values[0] for row in readings] == [4, 1, 1, 1]
        assert [(e.t, e.detail('located')) for e in record.entries('contact')] == [(float(first), 2)]


@pytest.mark.parametrize('capped', [False, True], ids=['component', 'sparse'])
def test_each_moving_set_publishes_one_time_at_each_moment_and_a_stop_keeps_the_samples(capped, monkeypatch):
    """Each set whose answers move between moments publishes them one time where the run arrives at a
    moment (`Ways.opening`, `Ways.sample`), and no read publishes. A run that stops at a moment has
    published there: the run that resumes, in this process or from the file, does not publish there
    again, and gives the same readings."""
    builder = Builder(UNITS)
    for name in ('tank', 'garden'):
        builder.entity(
            name,
            value('water', 'L', 0, lower=0, inflow=endpoint(capacity=rate(20)) if capped else None),
            flow('fill', SOURCE, this.water, request=formula(t * q(1, 'L/h/h'))),
        )
    builder.entity(
        'clinic',
        value('seen', 'L/h', -1),
        event(
            'look',
            after(q(1, 'h'), assign(this.seen, rate(0))),
            after(
                q(1, 'h'),
                assign(this.seen, named('tank').water.inflow.actual_rate + named('tank').fill.actual_rate),
            ),
            after(q(1, 'h'), assign(this.seen, named('garden').fill.actual_rate)),
        ),
    )
    builder.setup(start(named('clinic').look))
    program, config = builder.finish(), Configuration(Request(4), method='sparse' if capped else None)
    samples = []
    publish = Ways.publish

    def counted(ways, instance, at, incoming=False, flows=None, held=False):
        if incoming:
            samples.append((at, tuple(instance.flows)))
        return publish(ways, instance, at, incoming, flows, held)

    monkeypatch.setattr(Ways, 'publish', counted)
    direct = run(program, config)
    expected = [(at, (name,)) for at in (1, 2, 3, 4) for name in ('tank.fill', 'garden.fill')]
    assert samples == expected

    samples.clear()
    paused = Run(Plan.of(program, config), [Breakpoint('clinic.look.step[1]')])
    stop = paused.run()
    assert isinstance(stop, Checkpoint)
    assert samples == expected[:4]
    restored = Run.restored(Plan.of(program, config), loads(dumps(stop)))
    for simulation in (paused, restored):
        samples.clear()
        result = simulation.resume()
        assert samples == expected[4:]
        assert read(result, program, ['clinic.seen'], [1, 2, 3]) == read(
            direct, program, ['clinic.seen'], [1, 2, 3]
        )
    assert list(read(direct, program, ['clinic.seen'], [1, 2, 3])[0].values) == [0, 4, 3]


@pytest.mark.parametrize('capped', [False, True], ids=['component', 'sparse'])
def test_a_departed_moving_flow_counts_in_the_opening_total_and_its_next_delay(capped):
    b = Builder(UNITS)
    tank = named('tank')
    b.entity(
        'tank',
        value('water', 'L', 0, lower=0, inflow=endpoint(capacity=rate(20)) if capped else None),
        flow('fill', SOURCE, this.water, request=formula(t * q(1, 'L/h/h'))),
        flow('copy', SOURCE, SINK, unit='L/h', request=formula(this.water.inflow.actual_rate)),
    )
    b.entity(
        'clinic',
        value('before', 'L/h', -1),
        value('inside', 'L/h', -1),
        value('shared', 'L/h', -1),
        value('done', 'h', -1),
        event('extra', flow('pipe', SOURCE, tank.water, request=rate(3)), after(q(2, 'h'))),
        event(
            'take',
            after(
                q(2, 'h'),
                assign(this.before, tank.water.inflow.actual_rate),
                assign(this.inside, tank.copy.actual_rate),
            ),
            after(q(0, 'h'), assign(this.shared, tank.copy.actual_rate)),
            after(tank.water.inflow.actual_rate / q(1, 'L/h/h'), assign(this.done, t)),
        ),
    )
    b.setup(start(named('clinic').extra), start(named('clinic').take))
    program, config = b.finish(), Configuration(Request(5), method='sparse' if capped else None)
    paused = Run(Plan.of(program, config), [Breakpoint('clinic.take.step[0]')])
    stop = paused.run()
    assert isinstance(stop, Checkpoint)
    restored = Run.restored(Plan.of(program, config), loads(dumps(stop)))
    for record in (run(program, config), paused.resume(), restored.resume()):
        assert record.failure is None
        values = read(
            record, program, [f'clinic.{name}' for name in ('before', 'inside', 'shared', 'done')], [5]
        )
        assert [row.values[0] for row in values] == [5, 5, 2, 4]
        # The transient flow contributes 3 L/h until it leaves at 2 h. The copy
        # follows the remaining member even between moments and through a restore.
        (copy,) = read(record, program, ['tank.copy.actual_rate'], [1, 1.5, 2.5, 3, 5])
        assert copy.values == pytest.approx([4, 4.5, 2.5, 3, 5])


@pytest.mark.parametrize('capped', [False, True])
def test_a_segment_can_leave_a_switch_and_return_to_it(capped):
    """The tank starts at 1 L. Its fill carries it above that switch; the drain asks for t L/h.
    The level is 1 + t - t²/2 on the far side, returning to 1 L at 2 h. The fill then drops to
    one half. At 9/4 h the level is 1 + (1/2)(1/4) - ((9/4)² - 2²)/2 = 19/32 L."""
    builder = Builder(UNITS)
    builder.entity(
        'tank',
        value('water', 'L', 1, lower=0, inflow=endpoint(capacity=rate(10)) if capped else None),
        flow(
            'fill', SOURCE, this.water, request=formula(ifelse(this.water <= q(1, 'L'), rate(0.5), rate(1)))
        ),
        flow('drain', this.water, SINK, request=formula(t * q(1, 'L/h/h'))),
    )
    program = builder.finish()
    record = run(program, Configuration(Request(2.25), method='sparse' if capped else None))
    assert record.failure is None
    assert read(record, program, ['tank.water'], [1, 2, 2.25])[0].values == pytest.approx([1.5, 1, 19 / 32])


@pytest.mark.parametrize('capped', [False, True])
def test_nearness_in_litres_cannot_make_a_later_switch_due(capped):
    """At 1 h the level is inside the quantity band, but its crossing is still later."""
    config = Configuration(Request(1.1), method='sparse' if capped else None)
    (room,) = band_samples(config, 100.0001, multiples=(0.02,))
    builder = Builder(UNITS)
    builder.entity(
        'tank',
        value('water', 'L', 100, lower=0, inflow=endpoint(capacity=rate(10)) if capped else None),
        value('again', 'L/h', -1),
        flow(
            'fill',
            SOURCE,
            this.water,
            request=formula(ifelse(this.water < q(100.0001 + room, 'L'), rate(0.0001), rate(1))),
        ),
        event('look', after(q(1, 'h')), after(q(0, 'h'), assign(this.again, this.fill.actual_rate))),
    )
    builder.setup(start(named('tank').look))
    program = builder.finish()
    record = run(program, config)
    assert record.failure is None
    assert read(record, program, ['tank.again'], [1])[0].values == pytest.approx([0.0001])
    assert not record.entries('contact')


@pytest.mark.parametrize('moves', [False, True], ids=['rests', 'moves'])
@pytest.mark.parametrize('capped', [False, True])
@pytest.mark.parametrize('multiple,expected', [(0.02, 0), (2, 0.0002)])
def test_reallocation_at_a_stage_uses_the_stocks_own_bound_band(capped, multiple, expected, moves):
    """At 1 h the tank holds 100.0001 L, and a stage asks 0.0002 L/h of its fill. The headroom to its
    upper bound lies inside or outside its own band there. Where the tank rests up to the stage (it
    starts at 100.0001 L, with no fill), the step from the stage starts with it at rest: inside its band
    it counts as on its bound, and the fill is 0; outside it, the fill takes 0.0002 L/h. Where the tank
    fills at 0.0001 L/h from 100 L up to the stage, the stage goes on moving it toward its bound, so it
    is free inside the band too (docs/language/numerics.md, "The band rule"). Where the fill takes 0.0002
    L/h, the tank meets its bound at its root, the headroom over 0.0002 L/h after 1 h."""
    config = Configuration(Request(1.1), method='sparse' if capped else None)
    (room,) = band_samples(config, 100.0001, multiples=(multiple,))
    builder = Builder(UNITS)
    builder.entity(
        'tank',
        value(
            'water',
            'L',
            100 if moves else 100.0001,
            lower=0,
            upper=100.0001 + room,
            inflow=endpoint(capacity=rate(10)) if capped else None,
        ),
        value('want', 'L/h', 0.0001 if moves else 0),
        value('again', 'L/h', -1),
        flow('fill', SOURCE, this.water, request=formula(this.want + t * q(0, 'L/h/h'))),
        event(
            'look',
            after(q(1, 'h'), assign(this.want, rate(0.0002))),
            after(q(0, 'h'), assign(this.again, this.fill.actual_rate)),
        ),
    )
    builder.setup(start(named('tank').look))
    program = builder.finish()
    record = run(program, config)
    assert record.failure is None
    again = 0.0002 if moves else expected
    assert read(record, program, ['tank.again'], [1])[0].values == pytest.approx([again])
    assert read(record, program, ['tank.water'], [1])[0].values == pytest.approx([100.0001], rel=0, abs=5e-12)
    assert not record.entries('contact')
    if again:
        (fill,) = [
            history for history in record.histories if history.key == Key('tank', ('fill', 'actual_rate'))
        ]
        assert fill.pieces[-1].value == 0
        assert fill.pieces[-1].t == pytest.approx(1 + room / again, rel=1e-9)


@pytest.mark.parametrize('capped', [False, True])
def test_a_falling_request_reaches_zero_without_spending_negative_water(capped):
    """The fill asks for max(0, 1 - t) L/h. The area it delivers is 1/2 L by 1 h, then it stops."""
    builder = Builder(UNITS)
    builder.entity(
        'tank',
        value('water', 'L', 0, lower=0, inflow=endpoint(capacity=rate(10)) if capped else None),
        flow('fill', SOURCE, this.water, request=formula(fmax(rate(0), rate(1) - t * q(1, 'L/h/h')))),
    )
    program = builder.finish()
    record = run(program, Configuration(Request(2), method='sparse' if capped else None))
    assert record.failure is None
    assert read(record, program, ['tank.water'], [0.5, 1, 2])[0].values == pytest.approx([3 / 8, 0.5, 0.5])


@pytest.mark.parametrize('gap', [-0.5, 0.5])
@pytest.mark.parametrize('scale', [1, 10000])
def test_an_authored_clock_groups_a_bound_in_an_independent_set_without_a_stage(gap, scale):
    crossing = 2**-16
    limit = 1 + crossing * gap
    builder = Builder(UNITS)
    builder.entity(
        'clocked',
        value('water', 'L', 0, lower=0),
        flow('fill', SOURCE, this.water, request=formula(ifelse(t < q(1, 'h'), rate(1), rate(2)))),
    )
    builder.entity(
        'bounded',
        value('water', 'L', 0, lower=0, upper=limit, scale=scale),
        flow('fill', SOURCE, this.water, request=rate(1)),
    )
    program = builder.finish()
    config = Configuration(Request(2), numerics=Numerics(crossing=crossing))
    record = run(program, config)
    oracle, error = run_of(program, config)
    assert error is None and record.failure is None
    grouped = scale == 10000
    observed = [(e.t, e.detail('located')) for e in record.entries('contact', 'bounded.water') if e.t == 1]
    assert observed == ([(1, pytest.approx(limit))] if grouped else [])
    for owner, row, expected in zip(
        ('bounded', 'clocked'),
        read(record, program, ['bounded.water', 'clocked.water'], [1, 2]),
        ((limit if grouped else min(1, limit), limit), (1, 3)),
        strict=True,
    ):
        assert row.values == pytest.approx(expected, abs=1e-12, rel=0)
        assert [value_at(oracle, program, Key(owner, ('water',)), at) for at in (1, 2)] == [
            F(str(v)) for v in expected
        ]


@pytest.mark.parametrize('pipe_cap', [False, True], ids=['soft-request', 'hard-cap'])
@pytest.mark.parametrize('capped', [False, True])
@pytest.mark.parametrize('scale', [1, 10000])
def test_a_clock_switch_and_an_independent_bound_both_reach_the_same_stage(capped, pipe_cap, scale):
    """The fill of the supply switches at 1 h. Its pipe, delivering a steady litre per hour,
    fills a second tank half a time tolerance later. Its own scale determines whether it groups."""
    crossing = 2**-16
    upper = 1 + crossing / 2
    builder = Builder(UNITS)
    builder.entity(
        'plant',
        value('supply', 'L', 3, lower=0, inflow=endpoint(capacity=rate(10)) if capped else None),
        value('tank', 'L', 0, lower=0, upper=upper, scale=scale),
        value('level', 'L', -1),
        value('again', 'L/h', -1),
        flow(
            'fill',
            SOURCE,
            this.supply,
            request=formula(ifelse(t < q(1, 'h'), rate(3), rate(4))),
            capacity=formula(ifelse(t < q(1, 'h'), rate(3), rate(4))),
        ),
        flow('pipe', this.supply, this.tank, request=rate(1), capacity=rate(1) if pipe_cap else None),
        event(
            'look',
            after(q(1, 'h'), assign(this.level, this.tank)),
            after(q(0, 'h'), assign(this.again, this.pipe.actual_rate)),
        ),
    )
    builder.setup(start(named('plant').look))
    program = builder.finish()
    method = 'sparse' if capped else None
    config = Configuration(Request(2), numerics=Numerics(crossing=crossing), method=method)
    work = Run(Plan.of(program, config))
    record = work.run()
    assert record.failure is None
    grouped = upper - 1 <= work.comparison_band('plant.tank', 1, upper)
    assert grouped == (scale == 10000)
    # Grouped, the contact puts the tank on its bound, whatever the cap of its pipe: the half crossing
    # that the pipe has not delivered is the residue of the contact (docs/design/decisions.md, change 37).
    expected_level = upper if grouped else 1
    stage_level, stage_rate = read(record, program, ['plant.level', 'plant.again'], [1])
    assert stage_level.values[0] == pytest.approx(expected_level, rel=0, abs=4e-15)
    residue = dict(record.manifest.residues).get('plant.tank', 0.0)
    assert residue == pytest.approx(upper - 1 if grouped else 0, rel=0, abs=4e-15)
    assert stage_rate.values[0] == int(not grouped)
    expected = {'plant.fill', 'plant.tank'} if grouped else {'plant.fill'}
    assert {entry.part for entry in record.entries('contact') if entry.t == 1} == expected
    if not grouped:
        middle = (1 + upper) / 2
        level, rate_row = read(record, program, ['plant.tank', 'plant.pipe.actual_rate'], [middle, 2])
        assert level.values == pytest.approx([middle, upper], abs=8e-15, rel=0)
        assert rate_row.values == (1, 0)


@pytest.mark.parametrize('capped', [False, True])
def test_an_authored_negative_request_on_the_new_side_still_fails(capped):
    builder = Builder(UNITS)
    builder.entity(
        'tank',
        value('water', 'L', 0, lower=0, inflow=endpoint(capacity=rate(10)) if capped else None),
        flow('fill', SOURCE, this.water, request=formula(ifelse(this.water < q(1, 'L'), rate(1), rate(-1)))),
    )
    record = run(builder.finish(), Configuration(Request(2), method='sparse' if capped else None))
    assert record.failure is not None
    assert record.failure.t == pytest.approx(1, abs=1e-8)
    assert record.failure.detail('kind') == 'bad_setting'
    assert 'tank.fill' in record.failure.detail('message')


STAGE = 1 + 3 / 32  # the stage; the bound comes 3/64 h later, inside its band of 1/16 h
BAND_LEVEL = 1 / 2  # the level at the start


def banded_tank(scale):
    """A tank fills at 1 L/h from 1/2 L to its upper bound, which it reaches 3/64 h after a stage at
    1 + 3/32 h, inside the band of 1/16 h of the stage. The rate is constant, so Radau's steps grow
    tenfold from its start: with the stocks grouped (`scale`), the step that crosses the stage ends at
    about 1.1 h, inside the band and before the bound."""
    upper = BAND_LEVEL + STAGE + 3 / 64
    builder = Builder(UNITS)
    builder.entity(
        'tank',
        value(
            'water', 'L', BAND_LEVEL, lower=0, upper=upper, scale=scale, inflow=endpoint(capacity=rate(10))
        ),
        value('seen', 'L', -1),
        value('outgoing', 'L/h', -1),
        flow('fill', SOURCE, this.water, request=formula(rate(1) + t * q(0, 'L/h/h'))),
        event(
            'look',
            after(q(STAGE, 'h'), assign(this.seen, this.water)),
            after(q(0, 'h'), assign(this.outgoing, this.fill.actual_rate)),
        ),
    )
    builder.setup(start(named('tank').look))
    program = builder.finish()
    return program, upper, run(program, Configuration(Request(2), numerics=Numerics(crossing=1 / 16)))


@pytest.mark.parametrize('scale', [1, 100000000])
def test_an_internal_solver_endpoint_cannot_hide_a_bound_in_the_rest_of_the_time_band(scale):
    """The stage precedes the upper bound by 3/64 h, inside its 1/16 h band. With the stocks grouped,
    an ordinary numerical endpoint of the solver precedes the actual bound in the band
    (`banded_tank`); the bound still belongs to the stage."""
    program, upper, record = banded_tank(scale)
    assert record.failure is None
    grouped = scale == 100000000
    seen, outgoing = read(record, program, ['tank.seen', 'tank.outgoing'], [STAGE])
    assert seen.values[0] == pytest.approx(upper if grouped else BAND_LEVEL + STAGE, abs=3e-15, rel=0)
    assert outgoing.values[0] == int(not grouped)
    contacts = [(e.t, e.part, e.detail('located')) for e in record.entries('contact')]
    assert contacts == ([(STAGE, 'tank.water', pytest.approx(STAGE + 3 / 64))] if grouped else [])


def test_a_look_ahead_changes_nothing_committed():
    """The model of the test above, with its stocks grouped: the look ahead past the step that ends in
    the band finds the bound there, and its trial steps leave nothing in the record. The water rises on
    one line from 1/2 L at 1 L/h to the stage, where it is put on its bound, and stays there."""
    program, upper, record = banded_tank(100000000)
    assert record.failure is None
    *moving, held = record.history(Key('tank', ('water',))).pieces
    assert all(piece.t < STAGE for piece in moving)
    assert (held.t, held.value, held.rate, held.curve) == (STAGE, upper, 0, None)
    (water,) = read(record, program, ['tank.water'], [1 / 4, 1, STAGE + 1 / 32, 2])
    assert water.values == pytest.approx((3 / 4, 3 / 2, upper, upper), abs=1e-12, rel=0)


def test_a_switch_at_an_accepted_step_end_is_consumed_by_the_following_step():
    from napkin.engine.locate import first_change

    # Dense interpolation can round above zero at both endpoints. The solver accepted
    # zero at the shared endpoint, so the incoming step owns the crossing exactly once.
    def gap(at):
        return 2 - at + 2**-51

    assert first_change(gap, 1, 2, held=None, side=1, accepted=(1, 0)) == 2
    assert first_change(gap, 2, 3, held=None, side=1, accepted=(0, -1)) is None
