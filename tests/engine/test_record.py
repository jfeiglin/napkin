"""The record of a run of a program (`napkin.engine.run`) and its reader (`napkin.engine.read`).

Each expected value is a closed form worked by hand: the median of a distribution, a line, an
exponential, the time at which a line crosses a value. Programs are built in Python; none is
parsed.
"""

from __future__ import annotations

import math

import pytest

from napkin.engine import read, run
from napkin.engine.numerics import FIT_RELATIVE
from napkin.engine.timeline.plan import COMPONENT, SPARSE
from napkin.engine.timeline.record import Reader, key_of, unit_of
from napkin.program.build import (
    BOOL,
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
    group_of,
    input_,
    legs,
    literal,
    named,
    q,
    this,
    triangular,
    uniform,
    value,
)
from napkin.program.config import (
    SAMPLED,
    Configuration,
    ConfigurationError,
    InputValue,
    Quantity,
    Request,
)
from napkin.program.record import Curve, History, Key, Piece, Unavailable
from tests import texts
from tests.comparison_bands import band_samples

UNITS = {
    'h': {'time': 1},
    'L': {'volume': 1},
    'Wh': {'energy': 1},
    'W': {'energy': 1, 'time': -1},
    'kW': ({'energy': 1, 'time': -1}, 1000),
}


def tank(*parts, water=8, lower=0, request=None, capacity=None, links=None):
    """A tank of `water` L that a clinic draws on at `request` (3 L/h unless given); `links` are the
    tank's own."""
    request = q(3, 'L/h') if request is None else request
    b = Builder(UNITS)
    b.entity('tank', value('water', 'L', water, lower=lower, upper=20), *parts, **(links or {}))
    b.entity('clinic', flow('delivery', named('tank').water, SINK, request=request, capacity=capacity))
    return b


def configured(horizon, **settings):
    return Configuration(Request(horizon), **settings)


def at(record, program, path, *times):
    (reading,) = read(record, program, [path], list(times))
    return reading.values


# ---- inputs and draws ---------------------------------------------------------------------------------


def machine(default, **options):
    """A machine's repair time; the root's spare water puts litres in the program's units."""
    b = Builder(UNITS)
    b.entity('machine', input_('repair_time', 'h', default, lower=1, upper=12, **options))
    b.root(value('spare', 'L', 1))
    return b.finish()


def test_a_median_run_draws_the_median_of_an_input_s_default_and_traces_the_draw():
    """The median of triangular(1, 2, 4): F(2) = 1/3 < 1/2, so it is on the right side, where
    1 - F(x) = (4 - x)^2 / 6: x = 4 - sqrt(3)."""
    program = machine(draw(triangular(1, 2, 4, 'h')))
    record = run(program, configured(1))
    assert at(record, program, 'machine.repair_time', 0, 1) == pytest.approx([4 - math.sqrt(3)] * 2)
    (entry,) = record.entries('draw')
    assert (entry.t, entry.round, entry.owner) == (0, 0, 'machine')
    assert entry.part == 'machine.repair_time.draw[0]'
    assert entry.detail('value') == pytest.approx(4 - math.sqrt(3))


def test_a_sampled_draw_is_keyed_by_its_seed_and_lies_in_its_support():
    program = machine(draw(uniform(1, 3, 'h')))
    found = {
        seed: at(run(program, configured(0, mode=SAMPLED, seed=seed)), program, 'machine.repair_time', 0)[0]
        for seed in (1, 2)
    }
    assert all(1 <= number <= 3 for number in found.values())
    assert found[1] != found[2]
    again = run(program, configured(0, mode=SAMPLED, seed=1))
    assert at(again, program, 'machine.repair_time', 0)[0] == found[1]


def test_an_input_that_the_configuration_sets_skips_its_draw_and_converts_its_unit():
    """5 h within [1 h, 12 h] (D2); the configuration may write it in another unit of time."""
    b = Builder({**UNITS, 'min': ({'time': 1}, '1/60')})
    b.entity('machine', input_('repair_time', 'h', draw(uniform(1, 3, 'h')), lower=1, upper=12))
    b.root(value('pause', 'min', 30))
    program = b.finish()
    given = (InputValue('machine', 'repair_time', Quantity(300, 'min')),)
    record = run(program, configured(0, inputs=given))
    assert at(record, program, 'machine.repair_time', 0) == pytest.approx([5])
    assert record.entries('draw') == ()


@pytest.mark.parametrize(
    'given, message',
    [
        (InputValue('machine', 'repair_time', Quantity(13, 'h')), 'outside its admitted range'),
        (InputValue('machine', 'repair_time', Quantity(2, 'L')), 'does not convert'),
        (InputValue('machine', 'repair_time', True), 'takes a quantity'),
        (InputValue('machine', 'speed', Quantity(2, 'h')), 'no input'),
        (InputValue('machine', 'repair_time', Quantity(2, 'min')), 'not in the program'),
    ],
)
def test_a_configuration_that_the_program_cannot_take_is_refused(given, message):
    with pytest.raises(ConfigurationError, match=message):
        run(machine(q(2, 'h')), configured(0, inputs=(given,)))


# ---- stores, flows and formulas -----------------------------------------------------------------------


def test_a_formula_and_a_switch_of_a_yes_or_no_between_moments():
    """8 L drained at 3 L/h: `half` is water / 2 h, a line; `low` turns true where 8 - 3 t = 5, at
    t = 1, between the moments of the run (the tank empties at 8/3 h)."""
    b = tank(
        value('half', 'L/h', formula(this.water / q(2, 'h'))),
        value('low', BOOL, formula(this.water <= q(5, 'L'))),
    )
    program = b.finish()
    record = run(program, configured(3))
    assert at(record, program, 'tank.half', 0, 0.5, 2) == pytest.approx([4, 3.25, 1])
    assert at(record, program, 'tank.low', 0, 1 - 1e-6, 1 + 1e-6, 3) == (False, False, True, True)
    low = Reader(record, program).history(Key('tank', ('low',)))
    (switch,) = [piece.t for piece in low.pieces if piece.t > 0]
    assert switch == pytest.approx(1, abs=1e-8)


def test_a_drain_in_proportion_follows_its_exponential_through_curved_pieces():
    """A tank of 8 L that drains at water / 2 h: water = 8 exp(-t / 2) and the rate is half of it."""
    program = tank(request=formula(named('tank').water / q(2, 'h'))).finish()
    record = run(program, configured(4))
    times = (0.3, 1.7, 2.25, 4)
    assert at(record, program, 'tank.water', *times) == pytest.approx(
        [8 * math.exp(-t / 2) for t in times], rel=1e-9
    )
    assert at(record, program, 'clinic.delivery.actual_rate', *times) == pytest.approx(
        [4 * math.exp(-t / 2) for t in times], rel=1e-9
    )
    assert any(isinstance(piece.curve, Curve) for piece in record.history(Key('tank', ('water',))).pieces)


def slow_drain(scale):
    """A basin whose source of 1000 L drains at source / 720 h into a sink of the declared `scale`."""
    b = Builder(UNITS)
    b.entity(
        'basin',
        value('source', 'L', 1000),
        value('sink', 'L', 0, scale=scale),
        flow('drain', this.source, this.sink, request=formula(this.source / q(720, 'h'))),
    )
    return b.finish()


def drained(t):
    """What the sink of `slow_drain` holds at t hours: 1000 (1 - exp(-t / 720)) L."""
    return -1000 * math.expm1(-t / 720)


@pytest.mark.parametrize('scale', [None, 1e9])
def test_each_step_of_the_solver_records_the_cubic_that_it_computed(scale):
    """The tolerance of the sink in the record is atol_factor times its scale: 0.1 L for a scale of
    1e9 L, far above what it holds. The piece of a step of the solver is the cubic that the step
    computed all the same (change 34). A line within that tolerance would be off the step by up to
    f'' L^2 / 8 between the step's ends: 6e-4 L on the last step here. So each reading inside a step
    is as near as the solver holds the source, rtol times its 1000 L."""
    program = slow_drain(scale)
    record = run(program, configured(30, method=SPARSE))
    times = [k / 100 for k in range(3001)]
    readings = at(record, program, 'basin.sink', *times)
    worst = max(abs(found - drained(t)) for t, found in zip(times, readings, strict=True))
    assert worst <= record.manifest.numerics.rtol * 1000
    pieces = record.history(Key('basin', ('sink',))).pieces
    assert all(len(piece.curve.coefficients) == 4 for piece in pieces if piece.curve is not None)


@pytest.mark.parametrize('scale', [None, 1e9])
def test_the_closed_form_of_a_drain_is_within_the_tolerance_of_the_record(scale):
    """The same basin on Component: one closed form over 2000 h with no moment, which the record fits
    (`record.fitted`). Each reading inside its pieces is within the tolerance of the sink in the record:
    atol_factor times its scale (one litre with none), or FIT_RELATIVE of what it holds."""
    program = slow_drain(scale)
    record = run(program, configured(2000, method=COMPONENT))
    tolerance = max(record.manifest.numerics.atol_factor * (scale or 1), FIT_RELATIVE * 1000)
    times = [k / 2 for k in range(4001)]
    readings = at(record, program, 'basin.sink', *times)
    assert max(abs(found - drained(t)) for t, found in zip(times, readings, strict=True)) <= tolerance


def test_a_capacity_holds_the_rate_until_the_request_falls_below_it():
    """Requested water / 1 h with a capacity of 2 L/h: 2 L/h until the tank holds 2 L at 3 h, then
    the request: water = 2 exp(-(t - 3)). The rate is the capacity just before 3 h and the request
    just after."""
    program = tank(request=formula(named('tank').water / q(1, 'h')), capacity=q(2, 'L/h')).finish()
    record = run(program, configured(5))
    assert at(record, program, 'tank.water', 1.5, 3, 4) == pytest.approx([5, 2, 2 * math.exp(-1)], rel=1e-9)
    assert at(record, program, 'clinic.delivery.actual_rate', 1, 2.99, 3.01, 4.5) == pytest.approx(
        [2, 2, 2 * math.exp(-0.01), 2 * math.exp(-1.5)], rel=1e-9
    )
    assert at(record, program, 'clinic.delivery.capacity', 4) == pytest.approx([2])


def test_a_store_that_no_flow_touches_holds_its_start_and_the_record_keeps_what_is_asked():
    b = tank(value('spare', 'L', 4))
    program = b.finish()
    keys = (Key('tank', ('spare',)), Key('clinic', ('delivery', 'actual_rate')))
    record = run(program, Configuration(Request(3, everything=False, keys=keys)))
    assert {history.key for history in record.histories} == set(keys)
    assert record.history(keys[0]).pieces == (Piece(0.0, 4.0, 0.0),)
    with pytest.raises(KeyError):
        record.history(Key('tank', ('water',)))


# ---- the reader ---------------------------------------------------------------------------------------


@pytest.mark.smoke
def test_the_reader_names_each_path_by_its_member_and_gives_its_declared_unit():
    b = Builder(UNITS)
    b.entity('panel', value('stored', 'Wh', 2000), flow('feed', SOURCE, this.stored, request=q(1, 'kW')))
    b.root(value('peak', 'kW', 3))
    program = b.finish()
    record = run(program, configured(2))
    assert key_of(program, 'panel.feed.actual_rate') == Key('panel', ('feed', 'actual_rate'))
    assert key_of(program, 'peak') == Key('', ('peak',))
    assert unit_of(program, Key('panel', ('feed', 'request'))) == ('kW', 1000.0)
    feed, peak, stored = read(record, program, ['panel.feed.actual_rate', 'peak', 'panel.stored'], [0, 2])
    assert (feed.unit, feed.values) == ('kW', pytest.approx((1, 1)))
    assert (peak.unit, peak.values) == ('kW', pytest.approx((3, 3)))
    assert stored.values == pytest.approx((2000, 2000 + 2000))
    (late,) = read(record, program, ['peak'], [3])[0].values
    assert late == Unavailable('the record holds no value at 3 h: it reaches to its horizon, 2 h')


def test_the_fields_of_a_leg_read_in_the_legs_own_unit():
    """Legs of 4 L/h and 8 kW at half service carry 2 L/h and 4 kW, each in its own unit; the
    served fraction is a plain number."""
    b = Builder(UNITS)
    b.entity(
        'site',
        value('water', 'L', 100, lower=0),
        value('used', 'L', 0, lower=0),
        value('work', 'Wh', 10_000, lower=0),
        value('done', 'Wh', 0, lower=0),
        legs(
            'restore',
            flow('labor', this.water, this.used, request=q(4, 'L/h'), capacity=q(2, 'L/h')),
            flow('job', this.work, this.done, request=q(8, 'kW')),
        ),
    )
    program = b.finish()
    record = run(program, configured(2))
    assert unit_of(program, Key('site', ('restore', 'job', 'request'))) == ('kW', 1000.0)
    paths = ['site.restore.served_fraction', 'site.restore.labor.actual_rate', 'site.restore.job.actual_rate']
    fraction, labor, job = read(record, program, paths, [0, 2])
    assert (fraction.unit, fraction.values) == ('', pytest.approx((0.5, 0.5)))
    assert (labor.unit, labor.values) == ('L/h', pytest.approx((2, 2)))
    assert (job.unit, job.values) == ('kW', pytest.approx((4, 4)))


def test_a_curved_piece_reads_the_increase_of_its_series():
    """T2(u) = 2u^2 - 1 over 2 h: from u = -1 (1) to u = 0 (-1) it falls by 2."""
    history = History(Key('', ('x',)), (Piece(0, 1.0, curve=Curve(2.0, (0.0, 0.0, 1.0))),))
    assert history.at(1.0) == pytest.approx(-1.0)
    assert history.at(2.0) == pytest.approx(1.0)


# ---- failures and refusals ----------------------------------------------------------------------------


def test_a_run_that_fails_keeps_its_failure_in_the_record():
    program = tank(input_('initial', 'L', 8), water=this.initial).finish()
    record = run(program, configured(3, inputs=(InputValue('tank', 'initial', Quantity(-1, 'L')),)))
    assert record.failure.detail('kind') == 'outside_range'
    assert record.failure.kind == 'failure' and record.trace[-1] == record.failure


def test_a_negative_request_stops_the_run():
    program = tank(request=q(-1, 'L/h')).finish()
    assert run(program, configured(3)).failure.detail('kind') == 'bad_setting'


def test_the_recorder_writes_only_the_kinds_of_an_entry_of_a_record():
    """A trace holds the kinds of `record.KINDS` only: any other is a defect of the engine (a failure
    of the kind `internal`), and the trace stays as it was."""
    from napkin.engine.failures import SimulationError
    from napkin.engine.timeline import Plan
    from napkin.engine.timeline.record import Recorder
    from napkin.program.record import KINDS

    program = tank().finish()
    recorder = Recorder(Plan.of(program, configured(1)), {}, {})
    for kind in KINDS:
        recorder.entry(0.0, kind, 'tank.water')
    with pytest.raises(SimulationError) as stopped:
        recorder.entry(0.0, 'commits', 'tank.water')
    assert stopped.value.kind == 'internal'
    assert [entry.kind for entry in recorder.trace] == list(KINDS)


def test_a_collection_assigned_in_a_stage_is_refused_with_the_reason_of_the_spec():
    """A collection holds links to its members, and links are fixed for the run (spec: "A link is
    set by its initializer, by a table or by a `change`, and no stage assigns one")."""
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
    record = run(b.finish(), configured(2))
    assert (record.failure.t, record.failure.detail('kind')) == (0, 'outside')
    assert 'links are fixed for the run' in record.failure.detail('message')


def test_a_request_that_reads_an_actual_rate_of_its_own_set_needs_a_declared_solver():
    """A request that reads the rate of a flow that shares its tank is a relation between two
    unknowns of one calculation, which local sharing does not state: the run fails at its start
    (`rate_relation`: a declared solver states such a relation), naming the rate that it reads."""
    echo = flow('echo', SOURCE, this.water, request=formula(named('clinic').delivery.actual_rate))
    record = run(tank(echo).finish(), configured(1))
    assert record.failure.t == 0 and record.failure.detail('kind') == 'rate_relation'
    assert 'clinic.delivery.actual_rate' in record.failure.detail('message')


@pytest.mark.parametrize('selective', [False, True])
def test_held_formula_keeps_lazy_branches_and_full_history(monkeypatch, selective):
    """A held formula records what the eager reads record. The choice of a fine and a coarse value has
    the larger floor of the two in both branches (docs/language/numerics.md): a sample inside the
    coarse band is positive at no time, and a sample outside both bands at each time."""
    from napkin.engine.timeline import Plan, Run
    from napkin.engine.timeline import record as recording
    from napkin.program.build import ifelse, start

    keys = tuple(Key('tank', (field,)) for field in ('positive', 'mix'))
    config = Configuration(Request(2, everything=not selective, keys=keys if selective else ()))
    inside = 1e-8  # The addition to the stock stays the same in both branches.
    (width,) = band_samples(config, 1, multiples=(10,))
    fine_scale = inside / width

    def program_of(sample):
        b = tank(
            value('fine', 'L', sample, scale=fine_scale),
            value('coarse', 'L', sample, scale=100 * fine_scale),
            value('choose', BOOL, False),
            value('chosen', 'L', formula(ifelse(this.choose, this.coarse, this.fine))),
            value('positive', BOOL, formula(this.chosen > q(0, 'L'))),
            value('mix', 'L', formula(this.chosen + this.water)),
            event('switch', after(q(1, 'h'), assign(this.choose, True))),
        )
        b.setup(start(named('tank').switch))
        return b.finish()

    programs = [program_of(sample) for sample in (inside, 100 * inside)]
    actual = [Run(Plan.of(program, config)).run() for program in programs]
    monkeypatch.setattr(recording, '_held_formula', lambda *_: None)
    eager = [Run(Plan.of(program, config)).run() for program in programs]
    assert actual == eager
    assert all(record.failure is None for record in actual)
    assert at(actual[0], programs[0], 'tank.positive', 0, 1, 2) == (False, False, False)
    assert at(actual[1], programs[1], 'tank.positive', 0, 1, 2) == (True, True, True)
    assert at(actual[0], programs[0], 'tank.mix', 0, 1, 2) == pytest.approx(
        (8.00000001, 5.00000001, 2.00000001)
    )


def test_held_formula_only_reads_the_selected_unavailable_operand():
    from napkin.core import expr
    from napkin.core.units import UnitSystem
    from napkin.engine.timeline.record import _held_formula

    node = texts.read('chosen if ready else absent')
    units = UnitSystem({})
    missing = Unavailable('the occurrence has finished')
    fields = {'chosen': 7.0, 'absent': missing}
    for ready, expected in [(True, 7.0), (False, missing)]:
        histories = {
            name: History(Key('', (name,)), (Piece(0, number),))
            for name, number in {**fields, 'ready': ready}.items()
        }
        assert _held_formula(node, expr.names(node), histories, 1, False, units) == [(1, expected, 0)]
