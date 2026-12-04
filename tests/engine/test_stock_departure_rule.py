"""A physical stock leaves a face only above the owner's traffic-relative threshold."""

import math
from dataclasses import replace
from fractions import Fraction

import pytest

from napkin.engine.timeline import Plan, Run, dumps, loads, read
from napkin.engine.timeline.declared import DeclaredWay
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint, Checkpoint
from napkin.program.record import Key
from tests.engine.test_threshold_transfer_placement import use_method
from tests.reference.from_program import run_of, value_at


@pytest.mark.parametrize('method', ['lines', 'component', 'sparse', 'declared', 'moving_declared'])
@pytest.mark.parametrize('upper', [False, True], ids=['floor', 'ceiling'])
@pytest.mark.parametrize(
    'larger,smaller,leaves',
    [
        ('0.50000000000049', '0.49999999999951', False),
        ('0.50000000000050', '0.49999999999950', False),
        ('0.50000000000051', '0.49999999999949', True),
    ],
    ids=['below', 'at', 'above'],
)
def test_departure_depends_on_the_net_rate_relative_to_both_gross_rates(
    method, upper, larger, smaller, leaves, monkeypatch
):
    inflow, outflow = (smaller, larger) if upper else (larger, smaller)
    initial = 1 if upper else 0
    text = f"""scenario "A nearly balanced pass-through"
    horizon 1 h
yard:
    stock: L = {initial} L in [0, 1 L]
    flow feed: SOURCE -> this.stock
        request = {inflow} L/h
        capacity = {inflow} L/h
    flow drain: this.stock -> SINK
        request = {outflow} L/h
        capacity = {outflow} L/h
"""
    model = use_method(text, method, 'feed')
    oracle, error = run_of(model.program, model.configuration)
    assert error is None and oracle.conservation()['balanced']
    (component,) = oracle.components
    assert bool(component.released) == leaves
    declared_faces = []
    if method == 'declared':
        original = DeclaredWay._settled

        def capture_face(way, *args):
            answer, low, high = original(way, *args)
            declared_faces.append(bool((high if upper else low)[way.place['yard.stock']]))
            return answer, low, high

        monkeypatch.setattr(DeclaredWay, '_settled', capture_face)
    machine = Run(Plan.of(model.program, model.configuration))
    record = machine.run()
    assert record.failure is None and record.end == 1
    way = machine.ways.instance_of('yard.stock')
    if method == 'declared':
        assert declared_faces and all(retained == (not leaves) for retained in declared_faces)
    elif method == 'lines':
        mask = way.instant.upper if upper else way.instant.lower
        assert bool(mask[way.place['yard.stock']]) == (not leaves)
    else:
        low, high = way._clock_bounds()
        assert bool((high if upper else low)(way.place['yard.stock'])) == (not leaves)
    rate_in, rate_out = read(record, model.program, ['yard.feed.actual_rate', 'yard.drain.actual_rate'], [0])
    gross = Fraction(inflow) + Fraction(outflow)
    net = Fraction(inflow) - Fraction(outflow)
    assert gross == 1 and (abs(net) > gross / 10**12) == leaves
    assert rate_in.values[0] == pytest.approx(float(inflow), rel=0, abs=2e-15)
    assert rate_out.values[0] == pytest.approx(float(outflow), rel=0, abs=2e-15)
    # Holding either face cannot increase the lesser hard-capped flow. Each leg keeps its amount, and a
    # held stock keeps its level: the net of its legs is the residue of its steps, which the reference
    # interpreter posts to the stock (docs/design/decisions.md, change 37).
    (stock,) = read(record, model.program, ['yard.stock'], [0.5, 1])
    expected = (initial + float(net) / 2, initial + float(net)) if leaves else (initial, initial)
    assert stock.values == pytest.approx(expected, rel=0, abs=2e-15)
    residue = dict(record.manifest.residues).get('yard.stock', 0.0)
    assert residue == pytest.approx(0 if leaves else -float(net), rel=0, abs=2e-15)
    assert value_at(oracle, model.program, Key('yard', ('stock',)), 1) == initial + net


@pytest.mark.parametrize('method', ['family', 'lines', 'component', 'sparse', 'declared', 'moving_declared'])
@pytest.mark.parametrize('upper', [False, True], ids=['floor', 'ceiling'])
def test_one_way_traffic_can_leave_a_bound_even_at_a_tiny_rate(method, upper):
    opening = '0.0000000001' if upper else '0'
    ends = 'this.stock -> SINK' if upper else 'SOURCE -> this.stock'
    text = f"""scenario "One-way flow leaving a bound"
    horizon 1 h
yard:
    stock: L = {opening} L in [0, 0.0000000001 L] scale 0.0000000001 L
    flow tap: {ends}
        request = 0.000000000000001 L/h
        capacity = 0.000000000000001 L/h
"""
    model = use_method(text, method, 'tap')
    oracle, error = run_of(model.program, model.configuration)
    assert error is None and oracle.conservation()['balanced']
    machine = Run(Plan.of(model.program, model.configuration))
    record = machine.run()
    assert record.failure is None and record.end == 1
    level, rate = read(record, model.program, ['yard.stock', 'yard.tap.actual_rate'], [0, 1])
    change = Fraction(1, 10**15) * (-1 if upper else 1)
    expected = Fraction(opening) + change
    assert level.values == pytest.approx((float(opening), float(expected)), rel=0, abs=1e-25)
    assert machine.level('yard.stock', 1) == pytest.approx(float(expected), rel=0, abs=1e-25)
    assert rate.values == pytest.approx((1e-15, 1e-15), rel=0, abs=1e-25)


@pytest.mark.parametrize('moving', [False, True], ids=['declared', 'moving-declared'])
def test_a_held_allocation_face_keeps_its_level_while_both_hard_transfers_run(moving):
    text = """scenario "Fixed hard rates at an empty stock"
    horizon 2 h
yard:
    stock: L = 0 L in [0, 1 L]
    flow feed: SOURCE -> this.stock
        request = 1 L/h
    flow drain: this.stock -> SINK
        request = 0.999999999999 L/h
    hard = solver:
        inputs:
            a = yard.feed
            b = yard.drain
        solve_for:
            a.actual_rate
            b.actual_rate
        constraints:
            a.actual_rate == 1 L/h
            b.actual_rate == 0.999999999999 L/h
    inspect = event():
        after 1 h
yard.inspect.start()
"""
    model = compile_text(text, {'L': {'volume': 1}, 'h': {'time': 1}})
    program = model.program
    config = replace(model.configuration, method='moving_declared' if moving else 'declared')
    oracle, error = run_of(program, config)
    assert error is None and oracle.conservation()['balanced']
    input_rate, output_rate, unit = Fraction(1), Fraction('0.999999999999'), Fraction('0.000000000001')
    assert value_at(oracle, program, Key('yard', ('stock',)), 2) == 2 * unit
    assert not oracle.components[0].released
    machine = Run(Plan.of(program, config), (Breakpoint('yard.inspect.step[0]'),))
    stop = machine.run()
    assert isinstance(stop, Checkpoint) and stop.stop.t == 1
    restored = Run.restored(Plan.of(program, config), loads(dumps(stop)))
    for run in (machine, restored):
        method = run.ways.instance_of('yard.stock')
        assert type(method).__name__ == ('MovingDeclared' if moving else 'DeclaredWay')
        assert run.level('yard.stock', 1) == 0
        record = run.resume()
        assert record.end == 2 and record.failure is None
        incoming = method.transferred('yard.feed', 2)
        outgoing = method.transferred('yard.drain', 2)
        assert float(incoming) == float(2 * input_rate)
        assert float(outgoing) == float(2 * output_rate)
        # The held stock keeps its level: the net of both legs, which the reference interpreter posts to
        # it, is the residue of its steps (docs/design/decisions.md, change 37).
        assert run.level('yard.stock', 2) == 0
        residue = dict(record.manifest.residues)['yard.stock']
        assert residue == pytest.approx(-float(2 * unit), rel=1e-3, abs=0)
        stock, feed, drain = read(
            record, program, ['yard.stock', 'yard.feed.actual_rate', 'yard.drain.actual_rate'], [0, 1, 2]
        )
        assert stock.values == (0, 0, 0)
        assert feed.values == (1, 1, 1)
        assert drain.values == (float(output_rate),) * 3


@pytest.mark.parametrize('method', ['lines', 'component', 'sparse', 'declared', 'moving_declared'])
def test_a_held_faces_history_keeps_its_level_while_its_legs_run(method):
    text = """scenario "A capped inlet at a full tank"
    horizon 40 h
yard:
    tank: L = 0.01 L in [0, 0.01 L]
    flow fill: SOURCE -> this.tank
        request = 0.7999999999999999 L/h
        capacity = 0.7999999999999999 L/h
    flow first: this.tank -> SINK
        request = 0.1 L/h
    flow second: this.tank -> SINK
        request = 0.7 L/h
"""
    model = use_method(text, method, 'fill')
    machine = Run(Plan.of(model.program, model.configuration))
    record = machine.run()
    assert record.failure is None
    at = [1, 13, 40]
    (history,) = read(record, model.program, ['yard.tank'], at)
    way = machine.ways.instance_of('yard.tank')
    inflow, first, second = [way.transferred('yard.' + name, 40) for name in ('fill', 'first', 'second')]
    total = float(inflow) - float(first) - float(second)
    # Each actual rate is constant throughout, and the tank stays on its face: the net of its legs is the
    # residue of its steps (docs/design/decisions.md, change 37).
    assert machine.level('yard.tank', 40) == 0.01
    assert history.values == (0.01,) * len(at)
    residue = dict(record.manifest.residues).get('yard.tank', 0.0)
    assert residue == pytest.approx(-total, rel=0, abs=math.ulp(0.01))


@pytest.mark.parametrize('method', ['component', 'sparse', 'moving_declared'])
def test_a_store_released_from_its_floor_follows_the_closed_form(method):
    # The stock is held empty until the inflow passes the outflow, at 0.5 h. Its release is found on
    # the trajectory with the store still held; the next segment then starts with it free, and each
    # answer there is solved with it free: the stock is (t - 0.5 h)² L/h² from then on.
    text = """scenario "A stock released from its floor"
    horizon 1 h
yard:
    stock: L = 0 L in [0,]
    flow fill: SOURCE -> this.stock
        request = formula(t * 2 L/h/h)
    flow tap: this.stock -> SINK
        request = 1 L/h
"""
    model = use_method(text, method, 'tap')
    record = Run(Plan.of(model.program, model.configuration)).run()
    assert record.failure is None and record.end == 1
    (stock,) = read(record, model.program, ['yard.stock'], [0.25, 0.5, 0.75, 1])
    assert stock.values == pytest.approx([0, 0, 1 / 16, 1 / 4], rel=0, abs=1e-9)


def test_a_subnormal_request_is_no_claim_of_a_declared_solver(recwarn):
    # A request below the smallest normal float overflowed its served fraction (1 / request), and
    # HiGHS then failed under the shortage. Local sharing never counted such a request as a claim.
    tiny = format(1e-320, '.400f').rstrip('0')
    model = compile_text(
        f"""scenario "A subnormal request under shortage"
    horizon 1 h
yard:
    tank: L = 10 L in [0,]
    flow trickle: this.tank -> SINK
        request = {tiny} L/h
    flow big: this.tank -> SINK
        request = 2 L/h
owner:
    share = solver:
        inputs:
            a = yard.trickle
            b = yard.big
        solve_for:
            a.actual_rate
            b.actual_rate
        constraints:
            a.actual_rate + b.actual_rate <= 1 L/h
""",
        {'L': {'volume': 1}, 'h': {'time': 1}},
    )
    record = Run(Plan.of(model.program, model.configuration)).run()
    assert record.failure is None
    trickle, big = read(record, model.program, ['yard.trickle.actual_rate', 'yard.big.actual_rate'], [0, 1])
    assert trickle.values == (0, 0) and big.values == pytest.approx((1, 1))
    assert not [w for w in recwarn if 'overflow' in str(w.message)]
