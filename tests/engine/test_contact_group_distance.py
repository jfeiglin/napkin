"""A clock can group a located stock contact only while that stock is also within its own band."""

import re
from dataclasses import replace
from fractions import Fraction

import pytest

from napkin.engine import dumps, loads, methods_for, read
from napkin.engine.timeline import Plan, Run
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint, Checkpoint
from napkin.program.record import Key

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}
CEILING = '(2 - t / (1 h)) * (1 L/h)'
# The adaptive path can have about 1e-9 L of integration error at the kink.
# At 1 L/h that shifts a located time by the same number of hours. This
# tolerance keeps the checks strictly on their own side of the 5e-9 h gap.
KINK_ERROR = 1.5e-9
METHODS = ('lines', 'sparse', 'declared', 'moving_declared')


def configured(case, method):
    """A compiled model whose run uses a method (`Configuration.method`)."""
    return replace(case, configuration=replace(case.configuration, method=method))


def gauge(method, target, horizon, *, mixed=False, empty=False, empty_at='0.5', ceiling='pipe', close=False):
    pipe_cap = f'\n        capacity = formula({CEILING})' if ceiling == 'pipe' else ''
    end_cap = f'\n        inflow.capacity = formula({CEILING})' if ceiling == 'endpoint' else ''
    close_pipe = '\n            this.fill.request = 0 L/h' if close else ''
    source = f"""scenario "Nearby stock crossings"
    horizon {horizon} h
yard:
    stock: L = 0 L scale 1 L{end_cap}
    marked: h = -1 h
    seen: L = -1 L
    opening_mark: h = -1 h
    flow fill: SOURCE -> this.stock
        request = 1 L/h{pipe_cap}
    watch = event():
        when this.stock >= {target} L:
            this.watch.start()
        after 0 h:
            this.marked = t
    clock = event():
        after 1 h:
            this.seen = this.stock
            this.opening_mark = this.marked{close_pipe}
        after 0 h
"""
    if mixed:
        source += f"""    close: L = 0 L scale 10 L
    close_mark: h = -1 h
    flow other: SOURCE -> this.close
        request = 1 L/h
    near = event():
        when this.close >= {target} L:
            this.near.start()
        after 0 h:
            this.close_mark = t
"""
    if empty:
        source += f"""    extra = event():
        after {empty_at} h
yard.extra.start()
"""
    source += 'yard.clock.start()\n'
    if method == 'moving_declared':
        source += """owner:
    share = solver:
        inputs:
            pipe = yard.fill
        solve_for:
            pipe.actual_rate
"""
        if ceiling == 'solver':
            source += f'        constraints:\n            pipe.actual_rate <= {CEILING}\n'
    return configured(compile_text(source, UNITS), method)


def results(case, restore, *, breakpoint='yard.clock.step[0]', stop_at=1, method=None):
    def plan():
        return Plan.of(case.program, case.configuration)

    run = Run(plan(), (Breakpoint(breakpoint),) if restore else ())
    record = run.run()
    if method:
        assert run.ways.instance_of('yard.fill').method == method
    if restore:
        assert isinstance(record, Checkpoint) and record.stop.t == stop_at
        data = dumps(record)
        fields = ['yard.stock', 'yard.fill.actual_rate']
        forward = read(record.record, case.program, fields, [0.5, stop_at])
        reverse = read(record.record, case.program, fields[::-1], [stop_at, 0.5])
        assert [row.values for row in forward] == [row.values[::-1] for row in reverse[::-1]]
        assert dumps(record) == data
        run = Run.restored(plan(), loads(data))
        record = run.resume()
    assert record.failure is None, record.failure
    return record


def times(record, watch):
    return [e.t for e in record.entries('fire', f'yard.{watch}.when[0]')]


@pytest.mark.parametrize('method', ['sparse', 'moving_declared'])
@pytest.mark.parametrize('target', ['0.999999995', '1.000000005'])
def test_a_time_near_stock_contact_keeps_its_true_time_on_either_side_of_the_stage(method, target):
    at = float(target)
    for empty, restore in ((False, False), (True, False), (True, True)):
        case = gauge(method, target, '1.1', empty=empty)
        record = results(case, restore)
        assert times(record, 'watch') == pytest.approx([at], rel=0, abs=KINK_ERROR)
        seen, opening, mark = read(
            record, case.program, ['yard.seen', 'yard.opening_mark', 'yard.marked'], [1.1]
        )
        assert seen.values == pytest.approx([1], rel=0, abs=KINK_ERROR)
        assert opening.values == pytest.approx([at if at < 1 else -1], rel=0, abs=KINK_ERROR)
        assert mark.values == pytest.approx([at], rel=0, abs=KINK_ERROR)
        clock = [e for e in record.entries('commit') if e.part.startswith('yard.clock.step')]
        assert [e.t for e in clock] == [1, 1]
        assert clock[0].round < clock[1].round


@pytest.mark.parametrize('method', ['sparse', 'moving_declared'])
def test_a_late_checkpoint_preserves_the_stock_crossing_beyond_the_hour(method):
    target = '1.000000005'
    for cut, restore in ((False, False), (True, False), (True, True)):
        case = gauge(method, target, '1.1', empty=cut, empty_at='0.99999')
        record = results(case, restore, breakpoint='yard.extra.step[0]', stop_at=0.99999)
        water, seen = read(record, case.program, ['yard.stock', 'yard.seen'], [0.99999, 1])
        assert water.values == pytest.approx([0.99999, 1], abs=KINK_ERROR, rel=0)
        assert seen.values[-1] == pytest.approx(1, abs=KINK_ERROR, rel=0)
        assert times(record, 'watch') == pytest.approx([float(target)], abs=KINK_ERROR, rel=0)


@pytest.mark.parametrize('method', ['sparse', 'moving_declared'])
def test_a_stage_at_the_horizon_does_not_consume_a_later_out_of_band_contact(method):
    case = gauge(method, '1.000000005', '1')
    for restore in (False, True):
        record = results(case, restore)
        assert record.end == 1 and not times(record, 'watch')
        seen, mark = read(record, case.program, ['yard.seen', 'yard.marked'], [1])
        assert seen.values == pytest.approx([1], rel=0, abs=KINK_ERROR)
        assert mark.values == (-1,)


@pytest.mark.parametrize('method', ['sparse', 'moving_declared'])
def test_one_stock_can_join_a_stage_without_consuming_another_stock_on_the_same_clock(method):
    # The same 5e-9 L gap fits the 10-L scale and lies outside the 1-L stock's band.
    threshold = '1.000000005'
    case = gauge(method, threshold, '1.1', mixed=True, empty=True)
    for restore in (False, True):
        record = results(case, restore)
        assert times(record, 'near') == [1]
        assert times(record, 'watch') == pytest.approx([float(threshold)], abs=KINK_ERROR, rel=0)
        markers = read(record, case.program, ['yard.close_mark', 'yard.marked'], [1.1])
        assert markers[0].values == (1,)
        assert markers[1].values == pytest.approx([float(threshold)], abs=KINK_ERROR, rel=0)


@pytest.mark.parametrize(
    'method,ceiling', [('sparse', 'endpoint'), ('moving_declared', 'endpoint'), ('moving_declared', 'solver')]
)
def test_an_endpoint_or_declared_rate_ceiling_preserves_the_later_contact(method, ceiling):
    case = gauge(method, '1.000000005', '1.1', ceiling=ceiling)
    record = results(case, True)
    assert times(record, 'watch') == pytest.approx([1.000000005], abs=KINK_ERROR, rel=0)
    (seen,) = read(record, case.program, ['yard.seen'], [1.1])
    assert seen.values == pytest.approx([1], abs=KINK_ERROR, rel=0)


def half_litre(method, ceiling='2'):
    """A pipe that empties 100000001 L at 1e8 L/h under a capacity of (`ceiling` - t / 1 h) times
    1e8 L/h, which meets the request at `ceiling` - 1 h; a clock at 1 h and a watch at 0.5 L."""
    source = f"""scenario "Half a litre near a clock crossing"
    horizon 1.000000008 h
yard:
    stock: L = 100000001 L scale 0.000001 L
    seen: L = -1 L
    flow fill: this.stock -> SINK
        request = 100000000 L/h
        capacity = formula(({ceiling} - t / (1 h)) * (100000000 L/h))
    watch = event():
        when this.stock <= 0.5 L:
            this.watch.start()
        after 0 h
    clock = event():
        after 1 h:
            this.seen = this.stock
    cut = event():
        after 0.99999 h
yard.clock.start()
yard.cut.start()
"""
    if method == 'moving_declared':
        source += """owner:
    share = solver:
        inputs:
            pipe = yard.fill
        solve_for:
            pipe.actual_rate
"""
    return configured(compile_text(source, UNITS), method)


@pytest.mark.parametrize('method', ['sparse', 'moving_declared'])
def test_half_a_litre_on_a_small_remaining_stock_cannot_be_moved_to_a_nearby_stage(method):
    case = half_litre(method)
    for restore in (False, True):
        record = results(case, restore)
        (seen,) = read(record, case.program, ['yard.seen'], [record.end])
        assert seen.values == pytest.approx([1], abs=1e-5, rel=0)
        # The final 1e-5 h before the clock provides only 0.005 L of extra
        # room. Achieving 0.5 L on that clock would spend 0.495 L beyond it.
        # The half-litre crossing lies 5e-9 h later, under the falling cap. There the level of the
        # method misses 0.5 L by 2e-8 L, the rate (1e8 L/h) times the last place of the time of the
        # crossing: inside the band of the residue of the contact, which takes the precision of that
        # time (docs/design/decisions.md, change 37).
        assert times(record, 'watch') == pytest.approx([1.000000005], abs=1e-12, rel=0)


@pytest.mark.parametrize('method', ['sparse', 'moving_declared'])
def test_half_a_litre_after_large_legs_keeps_the_books_of_its_step_off_the_clock_turn(method):
    """The capacity meets the request at 1.0000001 h, after the horizon, not at the clock: no kink ends a
    step at 1 h, and one instance carries the stock from its start to the watch at 0.5 L. The amount of
    its leg from that start is a float of about 1e8 L, in steps of 2^-26 L (about 1.5e-8 L), at the
    clock and at the watch. Their difference misses the change of the level over that step, 0.5 L, by up
    to that roundoff: more than the comparison band of the stock over the step (1e-9 times its sizes,
    about 1 L), and inside the band of a step, which takes the roundoff of the sums that the step
    compares (`Books._close`, docs/design/decisions.md, change 37). The run goes on to its end on each
    method that holds the set, also from a checkpoint at the clock."""
    case = half_litre(method, '2.0000001')
    assert method in methods_for(case.program, case.configuration)['yard.fill']
    for restore in (False, True):
        record = results(case, restore)
        (seen,) = read(record, case.program, ['yard.seen'], [record.end])
        assert seen.values == pytest.approx([1], abs=1e-5, rel=0)
        assert times(record, 'watch') == pytest.approx([1.000000005], abs=1e-12, rel=0)


@pytest.mark.parametrize(
    'target,horizon,mixed,watch_times',
    [
        ('0.999999995', '1.1', False, ('0.999999995',)),
        ('1.000000005', '1.1', False, ('1.000000005',)),
        ('1.000000005', '1', False, ()),
        ('1.000000005', '1.1', True, ('1.000000005',)),
    ],
)
def test_the_reference_keeps_each_stocks_exact_contact_time(target, horizon, mixed, watch_times):
    from fractions import Fraction

    from tests.reference.from_program import run_of

    # With a held request and no moving constraint, all roots are rational and
    # all parts of the comparison lie inside the independent interpreter's domain.
    case = gauge('sparse', target, horizon, mixed=mixed, ceiling='none')
    run, failure = run_of(case.program, case.configuration)
    assert failure is None
    fires = [(entry.label, entry.t) for entry in run.trace if entry.kind == 'fire']
    expected = [('yard.near.when[0]', Fraction(1))] if mixed else []
    expected.extend(('yard.watch.when[0]', Fraction(t)) for t in watch_times)
    assert fires == expected


@pytest.mark.parametrize('method', ['sparse', 'moving_declared'])
def test_a_stage_that_closes_the_pipe_cancels_only_its_later_contact(method):
    for target in ('0.999999995', '1.000000005'):
        case = gauge(method, target, '1.1', close=True)
        request = case.configuration.request
        for selection in (request, replace(request, everything=False, keys=(Key('yard', ('seen',)),))):
            selected = replace(case, configuration=replace(case.configuration, request=selection))
            record = results(selected, False)
            at = float(target)
            expected = [at] if at < 1 else []
            assert times(record, 'watch') == pytest.approx(expected, abs=KINK_ERROR, rel=0)
            (seen,) = read(record, case.program, ['yard.seen'], [1.1])
            assert seen.values == pytest.approx([1], abs=KINK_ERROR, rel=0)


# A flow of one stock with a request that holds: the flow, its stock and its request.
HELD_REQUEST = re.compile(
    r'(    flow \w+: (?:SOURCE -> )?this\.(\w+)(?: -> SINK)?\n        request = )(\S+ L/h)\n'
)


def mixed_model(source, method):
    """The model of `source` on `method`. A declared solver gives the rate of `fill` on the declared
    methods. On Sparse each request reads its stock, times zero, so a solver steps the stocks: their
    levels are the curves that go through the lines of Lines."""
    if method == 'sparse':
        source = HELD_REQUEST.sub(r'\1formula(\3 + 0 * this.\2 / (1 h))\n', source)
    if method in ('declared', 'moving_declared'):
        source += """owner:
    share = solver:
        inputs:
            pipe = yard.fill
        solve_for:
            pipe.actual_rate
"""
    return configured(compile_text(source, UNITS), method)


# A stock that crosses a threshold that reads a second moving operand near the stage of a clock at 1 h:
# case -> (the threshold, in L; whether the second operand is a stock, else the time; the reset of the
# trigger; where the difference reaches zero, or the stage at 1 h reads it within its band, in h: there
# the trigger fires where the band lasts less than the crossing tolerance, `nearby_contact`).
NEARBY = {
    'clock-early': ('0.999999995', False, '', '0.999999995'),
    'clock-late': ('1.000000005', False, '', '1.000000005'),
    'clock-in-band': ('0.9999999999', False, '', '1'),
    'stock-early': ('0.999999995', True, '', '0.999999995'),
    'stock-banded-visit': ('1.000000005', True, '', '1'),
    'stock-once': ('1.000000005', True, 'reset when false', '1'),
}


def nearby_contact(threshold, second_stock, expected, numerics):
    """The contact of a case of `NEARBY`, exact: where the reference fires, and where the engine fires to
    the crossing tolerance (`nearby_fire`). The difference of the comparison, t - threshold, moves at
    1 L/h. Its band is `comparison_factor` times the larger side (docs/language/numerics.md, "The
    comparison band"). With the time, the band (about 2e-9 L) lasts less than the crossing tolerance,
    and the contact is `expected`. With the second stock, the larger side before the root is the
    threshold, threshold + 999 t L (about 1000 L): the band (about 1e-6 L) lasts about 1e-6 h, and the
    difference enters it where t - threshold = -factor (threshold + 999 t), more than the crossing
    tolerance before its root and before the stage. That entry is the contact ("The band rule":
    `x >= 5 L` holds from 5 L less the band), and the stock keeps its level there
    (docs/design/decisions.md, change 46). The factor is the decimal that the reference reads."""
    if not second_stock:
        return Fraction(expected)
    factor = Fraction(repr(numerics.comparison_factor))
    return Fraction(threshold) * (1 - factor) / (1 + 999 * factor)


def nearby_fire(threshold, second_stock, expected, numerics):
    """Where the engine fires in a case of `NEARBY`: (the earliest time, the latest time). At the contact
    (`nearby_contact`); at a band entry, to the crossing tolerance after it ("Where a change is
    placed")."""
    contact = nearby_contact(threshold, second_stock, expected, numerics)
    if not second_stock:
        return float(contact), float(contact)
    return float(contact), float(contact) + numerics.crossing


def nearby_stage(threshold, second_stock, reset, extra=False):
    """The source of a case of `NEARBY`; `extra`: with a stage at 0.5 h too."""
    # In the two-stock case the gap changes at only 1 L/h, yet each stock
    # travels about 5e-6 L across the time gap, outside its own 1e-6 L band.
    rate = 1000 if second_stock else 2
    rhs = 'this.second' if second_stock else 't * (1 L/h)'
    reset_clause = f'\n            {reset}' if reset else ''
    source = f"""scenario "A stock crossing another moving operand"
    horizon 1.1 h
yard:
    stock: L = 0 L scale 1 L
    marked: h = -1 h
    seen: h = -1 h
    flow fill: SOURCE -> this.stock
        request = {rate} L/h
        capacity = {rate} L/h
    watch = event():
        when this.stock >= {threshold} L + {rhs}:
            this.watch.start(){reset_clause}
        after 0 h:
            this.marked = t
    clock = event():
        after 1 h:
            this.seen = this.marked
"""
    if second_stock:
        source += """    second: L = 0 L scale 1 L
    flow other: SOURCE -> this.second
        request = 999 L/h
        capacity = 999 L/h
"""
    if extra:
        source += """    extra = event():
        after 0.5 h
yard.extra.start()
"""
    return source + 'yard.clock.start()\n'


@pytest.mark.parametrize('method', METHODS)
@pytest.mark.parametrize('threshold,second_stock,reset,expected', list(NEARBY.values()), ids=list(NEARBY))
def test_each_moving_stock_qualifies_at_a_nearby_stage(method, threshold, second_stock, reset, expected):
    from tests.reference.from_program import run_of

    rate = 1000 if second_stock else 2
    case, empty = (
        mixed_model(nearby_stage(threshold, second_stock, reset, extra), method) for extra in (False, True)
    )
    earliest, latest = nearby_fire(threshold, second_stock, expected, case.configuration.numerics)
    for cut, resume in ((False, False), (True, False), (True, True)):
        chosen = empty if cut else case
        record = results(chosen, resume, method=method)
        (fire,) = times(record, 'watch')
        assert earliest - 3e-12 <= fire <= latest + 3e-12
        seen, stock = read(record, chosen.program, ['yard.seen', 'yard.stock'], [1])
        assert seen.values == pytest.approx([fire if fire < 1 else -1], rel=0, abs=3e-12)
        assert stock.values == pytest.approx([rate], rel=0, abs=3e-12)
    # The reference fires at the contact, exactly (tests/reference/evaluate.py, `Ev.entry`).
    oracle, error = run_of(case.program, case.configuration)
    assert error is None and oracle.view.t == Fraction('1.1')
    contact = nearby_contact(threshold, second_stock, expected, case.configuration.numerics)
    assert [e.t for e in oracle.trace if e.kind == 'fire'] == [contact]


def measured_rate(read_stock):
    """The source of a guard on the rate of a meter: with the stock too (`read_stock`), else alone."""
    # A SOURCE -> SINK meter exposes an exact rate expression to the locator.
    # The first guard reads the inventory and a clock-driven meter. The second
    # sees only the meter output, even though locating it uses the inventory.
    meter = 't * (1 L/h/h)' if read_stock else 'this.stock / (1 h)'
    guard = (
        'this.stock >= 0.999999995 L + this.meter.actual_rate * (1 h)'
        if read_stock
        else 'this.meter.actual_rate >= 2.0000000001 L/h'
    )
    return f"""scenario "A threshold expressed with an actual rate"
    horizon 1.1 h
yard:
    stock: L = 0 L
    flow fill: SOURCE -> this.stock
        request = 2 L/h
        capacity = 2 L/h
    flow meter: SOURCE -> SINK
        request = 0 L/h
    install = event():
        after 0 h:
            this.meter.request = formula({meter})
    watch = event():
        when {guard}:
            this.watch.start()
        after 0 h
    clock = event():
        after 1 h
yard.install.start()
yard.clock.start()
"""


# Lines cannot hold the meter, a pipe with no stock whose rate moves.
@pytest.mark.parametrize('method', ['sparse', 'declared', 'moving_declared'])
@pytest.mark.parametrize('read_stock', [True, False], ids=['stock-and-rate', 'rate-only'])
def test_a_measured_rate_is_a_threshold_operand_but_cannot_place_its_input_stock(method, read_stock):
    from tests.reference.from_program import run_of, value_at

    model = mixed_model(measured_rate(read_stock), method)
    expected = Fraction('0.999999995' if read_stock else '1')
    oracle, error = run_of(model.program, model.configuration)
    assert error is None, error
    assert [row.t for row in oracle.trace if row.kind == 'fire'] == [expected]
    assert value_at(oracle, model.program, Key('yard', ('stock',)), 1) == 2
    for restore in (False, True):
        result = results(model, restore, method=method)
        assert times(result, 'watch') == pytest.approx([float(expected)], rel=0, abs=3e-12)
        (stock,) = read(result, model.program, ['yard.stock'], [1])
        assert stock.values == pytest.approx([2], rel=0, abs=3e-13)
