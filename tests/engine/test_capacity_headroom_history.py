"""A grouped threshold puts its stock on the target, whatever the history of the capacity of its pipe: the
level of the method misses it by the residue of the contact (docs/design/decisions.md, change 37), and
no leg carries more than its capacity gives. An empty stage or a checkpoint changes neither."""

from dataclasses import replace
from fractions import Fraction

import pytest

from napkin.engine import read
from napkin.engine.timeline import Plan, Run, dumps, loads
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint, Checkpoint

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}
CUT = 0.99999
TARGET = Fraction('1.0000000001')
CAP = '(2 - t / (1 h)) * (1 L/h)'
CEILINGS = {
    'saturated': (CAP, CUT),
    'limited': ('(2.001 - t / (1 h)) * (1 L/h)', 0.99999995),
    'open': ('(3 - t / (1 h)) * (1 L/h)', CUT),
}
CASES = [
    ('component', 'pipe'),
    ('sparse', 'pipe'),
    ('moving_declared', 'pipe'),
    ('sparse', 'inflow'),
    ('moving_declared', 'inflow'),
    ('sparse', 'outflow'),
    ('moving_declared', 'outflow'),
    ('moving_declared', 'equation'),
]


def on_method(source, method):
    """The compiled model of a source, whose run uses a method (`Configuration.method`)."""
    found = compile_text(source, UNITS)
    return replace(found, configuration=replace(found.configuration, method=method))


def model(method, kind, mode, cap, cut, *, written, literal):
    limit = cap if literal else f'formula({cap})'
    if written:
        limit = '1 L/h'
    tank = f'\n        inflow.capacity = {limit}' if kind == 'inflow' else ''
    donor = f'\n        outflow.capacity = {limit}' if kind == 'outflow' else ''
    pipe = f'\n        capacity = {limit}' if kind == 'pipe' else ''
    source = f"""scenario "A grouped transfer near the end of a moving capacity"
    horizon 1 h
yard:
    tank: L = 0 L{tank}
    donor: L = 2 L{donor}
    flow fill: this.donor -> this.tank
        request = 1 L/h{pipe}
    watch = event():
        when this.tank >= 1.0000000001 L:
            this.watch.start()
        after 0 h
    clock = event():
        after 1 h
"""
    if mode != 'direct':
        body = f':\n            this.fill.capacity = formula({cap})' if written else ''
        source += f'    cut = event():\n        after {cut} h{body}\nyard.cut.start()\n'
    source += 'yard.clock.start()\n'
    if method in ('declared', 'moving_declared'):
        source += """owner:
    share = solver:
        inputs:
            pipe = yard.fill
        solve_for:
            pipe.actual_rate
"""
        if kind == 'equation':
            source += f'        constraints:\n            pipe.actual_rate <= {cap}\n'
    return on_method(source, method)


def observe(method, kind, mode, *, written=False, cap=CAP, cut=CUT, literal=False):
    case = model(method, kind, mode, cap, cut, written=written, literal=literal)

    def plan():
        return Plan.of(case.program, case.configuration)

    stops = [Breakpoint('yard.clock.step[0]')]
    if mode == 'restored':
        stops.insert(0, Breakpoint('yard.cut.step[0]'))
    run = Run(plan(), tuple(stops))
    stop = run.run()
    if mode == 'restored':
        assert isinstance(stop, Checkpoint) and stop.stop.t == cut
        payload = dumps(stop)
        fields = ['yard.tank', 'yard.fill.actual_rate', 'yard.donor']
        early = read(stop.record, case.program, fields, [0.5, cut])
        reverse = read(stop.record, case.program, fields[::-1], [cut, 0.5])
        assert [v.values for v in early] == [v.values[::-1] for v in reverse[::-1]]
        assert dumps(stop) == payload
        run = Run.restored(plan(), loads(payload))
        stop = run.resume()
    assert isinstance(stop, Checkpoint) and stop.stop.t == 1, stop
    way = run.ways.instance_of('yard.fill')
    assert (
        type(way).__name__
        == {
            'family': 'Family',
            'lines': 'Lines',
            'component': 'ComponentWay',
            'sparse': 'Sparse',
            'declared': 'DeclaredWay',
            'moving_declared': 'MovingDeclared',
        }[method]
    )
    tank, donor = run.level('yard.tank', 1), run.level('yard.donor', 1)
    record = run.resume()
    assert record.end == 1 and record.failure is None
    # The contact puts the tank on its target; the books hold what that put past the level of the
    # method, and no correction goes on the pipe.
    assert tank == float(TARGET)
    residue = dict(record.manifest.residues)['yard.tank']
    assert residue == pytest.approx(1e-10, rel=0, abs=2e-11)
    assert tank - residue + donor == pytest.approx(2, rel=0, abs=2e-15)
    assert not [entry for entry in record.entries('settle') if entry.detail('placements')]
    fires = tuple((entry.part, entry.t) for entry in record.entries('fire'))
    return residue, fires, case, record


@pytest.mark.parametrize(
    'room,method,kind',
    [
        pytest.param(
            room,
            method,
            kind,
            id=f'{label}-{method}-{kind}',
            # The regular tier keeps the saturated pipe on all three methods and
            # each declared hard row with both limited and sufficient headroom.
            marks=pytest.mark.deep
            if (room, method) == ('saturated', 'moving_declared') and kind != 'pipe'
            else (),
        )
        for room, label in [
            ('saturated', 'saturated-at-contact'),
            ('limited', 'limited-room'),
            ('open', 'room-at-contact'),
        ]
        for method, kind in CASES
    ],
)
def test_a_grouped_threshold_puts_the_tank_on_its_target_whatever_the_room_of_its_cap(method, kind, room):
    cap, cut = CEILINGS[room]
    for mode in ('direct', 'empty', 'restored'):
        residue, fires, case, record = observe(method, kind, mode, cap=cap, cut=cut)
        assert fires == (('yard.watch.when[0]', 1),), mode
        tank_read, donor_read, rate = read(
            record, case.program, ['yard.tank', 'yard.donor', 'yard.fill.actual_rate'], [cut, 1]
        )
        assert tank_read.values[-1] == float(TARGET)
        assert donor_read.values[-1] == pytest.approx(float(2 - TARGET) + residue, rel=0, abs=2e-13)
        assert rate.values == pytest.approx([1, 1], rel=0, abs=2e-9)
        if mode != 'direct':
            # The empty stage or checkpoint fixes both readings. At saturation (2 - t/h) leaves just
            # 5e-11 L beyond the requested transfer on the last 1e-5 h, and in the limited case the
            # 5e-8 h suffix has 5.000125e-11 L: the pipe carries no more, the residue is not a transfer.
            dt = 1 - Fraction(str(cut))
            terminal_slack = {'limited': Fraction('0.001'), 'open': 1}.get(room, 0)
            max_suffix = dt + dt * terminal_slack + dt * dt / 2
            a, b = tank_read.values
            assert b - residue - a <= float(max_suffix) + 2e-13


@pytest.mark.parametrize('method', ['component', 'sparse', 'moving_declared'])
@pytest.mark.parametrize('mode', ['empty', 'restored'])
def test_a_new_moving_pipe_capacity_does_not_raise_its_earlier_ceiling(method, mode):
    residue, _, case, record = observe(method, 'pipe', mode, written=True)
    # The old 1 L/h applies through the cut. The area between the new cap and 1 L/h is
    # (1 - CUT)^2/2 = 5e-11 L; using the new definition back to zero would give 0.5 L. The pipe moved
    # what the caps gave as it moved: the tank holds that and the residue of its contact.
    (tank,) = read(record, case.program, ['yard.tank'], [1])
    limit = Fraction(1) + Fraction(1, 20_000_000_000)
    assert tank.values[0] - residue <= float(limit) + 1e-13
    (capacity,) = read(record, case.program, ['yard.fill.capacity'], [0.5, CUT, 1])
    assert capacity.values == pytest.approx([1, 2 - CUT, 1], abs=1e-14, rel=0)


@pytest.mark.parametrize('method', ['sparse', 'moving_declared'])
def test_a_real_second_inflow_shares_the_same_moving_endpoint_ceiling(method):
    source = f"""scenario "A second pipe joins a full endpoint"
    horizon 1 h
yard:
    tank: L = 0 L
        inflow.capacity = formula({CAP})
    donor: L = 3 L
    second: L = 3 L
    flow fill: this.donor -> this.tank
        request = 3 L/h
    join = event():
        flow extra: yard.second -> yard.tank
            request = 3 L/h
        after 1 h
    shift = event():
        after 0.5 h:
            this.join.start()
    watch = event():
        when this.tank >= 1.5000000001 L:
            this.watch.start()
        after 0 h
    clock = event():
        after 1 h
yard.shift.start()
yard.clock.start()
"""
    if method in ('declared', 'moving_declared'):
        source += """owner:
    share = solver:
        inputs:
            pipe = yard.fill
        solve_for:
            pipe.actual_rate
"""
    case = on_method(source, method)
    run = Run(Plan.of(case.program, case.configuration), (Breakpoint('yard.clock.step[0]'),))
    stop = run.run()
    assert isinstance(stop, Checkpoint), stop
    tank, donor, second = (run.level(f'yard.{key}', 1) for key in ('tank', 'donor', 'second'))
    assert 0 < 3 - second < tank
    # The contact puts the tank on its target: 1e-10 L past what its two pipes moved.
    assert tank == 1.5000000001
    record = run.resume()
    assert record.failure is None
    residue = dict(record.manifest.residues)['yard.tank']
    assert residue == pytest.approx(1e-10, rel=0, abs=2e-12)
    assert tank - residue + donor + second == pytest.approx(6, rel=0, abs=2e-15)
    (levels,) = read(record, case.program, ['yard.tank'], [0.5, 1])
    # The first pipe used 7/8 L before the second joined. The common ceiling supplies 5/8 L after.
    assert levels.values == pytest.approx([0.875, 1.5 + residue], rel=0, abs=2e-12)
    assert not any(e.detail('reason') for e in record.entries('settle'))


@pytest.mark.parametrize(
    'method,kind',
    [
        ('family', 'pipe'),
        ('lines', 'pipe'),
        ('component', 'pipe'),
        ('sparse', 'pipe'),
        ('sparse', 'inflow'),
        ('sparse', 'outflow'),
        ('declared', 'equation'),
        ('moving_declared', 'equation'),
    ],
)
@pytest.mark.parametrize('rate', ['1.001', '2'], ids=['insufficient-room', 'enough-room'])
def test_equal_constant_caps_have_one_outcome_across_forms_and_methods(method, kind, rate):
    cut = 0.99999995
    # The static declared row takes an expression directly. The other authored
    # capacities accept both a literal and an explicitly wrapped formula.
    literal = f'{rate} L/h'
    forms = [(literal, True)]
    if kind != 'equation':
        forms.append((literal, False))
    if method in ('component', 'sparse', 'moving_declared'):
        forms.append((f'({rate} + 0 * t / (1 h)) * (1 L/h)', False))
    for cap, as_literal in forms:
        for mode in ('direct', 'empty', 'restored'):
            residue, fires, case, record = observe(method, kind, mode, cap=cap, cut=cut, literal=as_literal)
            assert fires == (('yard.watch.when[0]', 1),), (cap, mode)
            level, donor, actual = read(
                record, case.program, ['yard.tank', 'yard.donor', 'yard.fill.actual_rate'], [cut, 1]
            )
            assert (level.values[-1], donor.values[-1]) == pytest.approx(
                [float(TARGET), float(2 - TARGET) + residue], rel=0, abs=2e-11
            )
            assert actual.values == pytest.approx([1, 1], rel=0, abs=2e-9)
            if mode != 'direct':
                assert (
                    level.values[1] - residue - level.values[0]
                    <= float(Fraction(rate) * (1 - Fraction(str(cut)))) + 2e-13
                )


@pytest.mark.parametrize('kind', ['pipe', 'inflow', 'outflow', 'equation'])
@pytest.mark.parametrize('rate', ['1.001', '2'], ids=['insufficient-room', 'enough-room'])
def test_the_reference_puts_the_tank_on_its_target_whatever_the_room_of_its_capacity(kind, rate):
    """The reference puts the tank on its target at the contact, as the engine does: the 1e-10 L that the
    pipe did not carry is the residue of the contact (change 37), whatever room the capacity leaves."""
    from napkin.program.record import Key
    from tests.reference.from_program import run_of, value_at

    cut = Fraction('0.99999995')
    method = 'declared' if kind == 'equation' else 'component'
    for expr, as_literal in ((f'{rate} L/h', True), (f'({rate} + 0 * t / (1 h)) * (1 L/h)', False)):
        for mode in ('direct', 'empty'):
            case = model(method, kind, mode, expr, float(cut), written=False, literal=as_literal)
            run, failure = run_of(case.program, case.configuration)
            assert failure is None and run.conservation()['balanced'], (expr, mode, failure)
            level = Key('yard', ('tank',))
            assert value_at(run, case.program, level, 1) == TARGET, (expr, mode)
            assert run.residues() == {'yard.tank': TARGET - 1}
            assert value_at(run, case.program, Key('yard', ('donor',)), 1) == 1
            assert [(e.label, e.t) for e in run.trace if e.kind == 'fire'] == [('yard.watch.when[0]', 1)]
            if mode == 'empty':
                assert value_at(run, case.program, level, cut) == cut


@pytest.mark.parametrize('method', ['family', 'lines', 'component', 'sparse', 'declared', 'moving_declared'])
@pytest.mark.parametrize('rate', ['1.02', '2'], ids=['limited', 'open'])
def test_a_separate_horizon_preserves_the_last_reading_and_puts_the_tank_on_its_target(rate, method):
    # The earlier authored stage brings the later clock into the same round.
    # The stock remains outside its guard band there, and the inclusive horizon
    # still has a separate physical reading. A 1.02 L/h ceiling can supply at
    # most 2.04e-9 L between those readings; placement would require 2.1e-9 L.
    cut = 0.999999998
    kind = 'equation' if method in ('declared', 'moving_declared') else 'pipe'
    for mode in ('direct', 'empty', 'restored'):
        case = model(method, kind, mode, f'{rate} L/h', cut, written=False, literal=True)

        def plan():
            return Plan.of(case.program, case.configuration)

        run = Run(plan(), (Breakpoint('yard.cut.step[0]'),) if mode == 'restored' else ())
        record = run.run()
        if mode == 'restored':
            assert isinstance(record, Checkpoint) and record.stop.t == cut
            payload = dumps(record)
            (early,) = read(record.record, case.program, ['yard.tank'], [cut])
            assert early.values == pytest.approx([cut], rel=0, abs=2e-13)
            assert dumps(record) == payload
            run = Run.restored(plan(), loads(payload))
            record = run.resume()
        assert record.failure is None and record.end == 1
        assert [(e.t, e.part) for e in record.entries('fire')] == [(1, 'yard.watch.when[0]')]
        # The horizon puts the tank on its target, whatever the room of its ceiling.
        residue = dict(record.manifest.residues)['yard.tank']
        assert residue == pytest.approx(1e-10, rel=0, abs=2e-12)
        tank, donor = read(record, case.program, ['yard.tank', 'yard.donor'], [cut, 1])
        assert tank.values[-1] == float(TARGET)
        assert donor.values[-1] == pytest.approx(float(2 - TARGET) + residue, rel=0, abs=2e-12)
        if mode != 'direct':
            for event in ('clock', 'cut'):
                assert [x.t for x in record.entries('commit', f'yard.{event}.step[0]')] == [cut]
            assert tank.values[0] == pytest.approx(cut, rel=0, abs=2e-13)
            moved = tank.values[1] - residue - tank.values[0]
            assert moved <= float(Fraction(rate) * Fraction(2, 10**9)) + 2e-13


@pytest.mark.parametrize('kind', ['pipe', 'equation'])
@pytest.mark.parametrize('rate', ['1.02', '2'], ids=['limited', 'open'])
def test_the_exact_horizon_respects_a_stock_read_just_before_it(kind, rate):
    """The reference reads the tank at the cut, and puts it on its target at the horizon, as the engine
    does, whatever the room of its ceiling: the 1e-10 L that the pipe did not carry is the residue of
    the contact (change 37)."""
    from napkin.program.record import Key
    from tests.reference.from_program import run_of, value_at

    cut = Fraction('0.999999998')
    method = 'declared' if kind == 'equation' else 'component'
    for mode in ('direct', 'empty'):
        case = model(method, kind, mode, f'{rate} L/h', float(cut), written=False, literal=True)
        run, error = run_of(case.program, case.configuration)
        assert error is None
        level = Key('yard', ('tank',))
        assert value_at(run, case.program, level, 1) == TARGET
        assert run.residues() == {'yard.tank': TARGET - 1}
        assert value_at(run, case.program, Key('yard', ('donor',)), 1) == 1
        assert [(x.t, x.label) for x in run.trace if x.kind == 'fire'] == [(1, 'yard.watch.when[0]')]
        if mode == 'empty':
            assert value_at(run, case.program, level, cut) == cut
