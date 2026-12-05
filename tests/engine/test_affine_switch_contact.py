"""A true moving contact, a near miss, and a branch that changes its own driving rate."""

from dataclasses import replace
from fractions import Fraction
from math import log, sqrt

import pytest

from napkin.engine import read, run
from napkin.model.compile import compile_text
from napkin.program.config import Configuration, Numerics, Request
from napkin.program.record import Key
from tests.comparison_bands import band_samples
from tests.engine.test_threshold_transfer_placement import use_method


def crossing_record(level, mirror, *, delivery_into='delivery', cap='', yes=1, no=0, drive='2.4'):
    source = f"""scenario "Moving crossings"
    horizon 1 h
plant:
    level: L = {level} L
{cap}    target = formula({mirror})
    delivery: L = 0 L
    flow drive: SOURCE -> this.level
        request = {drive} L/h
    flow meter: SOURCE -> this.{delivery_into}
        request = formula({yes} L/h if this.level >= this.target else {no} L/h)
"""
    model = compile_text(source, {'h': {'time': 1}, 'L': {'volume': 1}}).program
    key = Key('plant', (delivery_into,))
    config = Configuration(
        Request(1, everything=False, keys=(key,)),
        numerics=Numerics(max_evaluations=512),
        method='sparse' if cap else None,
    )
    record = run(model, config)
    return record, lambda: read(record, model, [key], [1])[0].values[0]


@pytest.mark.parametrize('cap', ['', '        inflow.capacity = 40 L/h\n'], ids=['component', 'sparse'])
def test_the_meter_does_not_control_the_departure_of_its_driver(cap):
    record, amount = crossing_record(6, '5.25 L + t * 3.6 L/h', cap=cap)
    assert record.failure is None
    assert amount() == pytest.approx(5 / 8, abs=2e-8, rel=0)


@pytest.mark.parametrize('initial', ['21', '21.000000000000004', '20.999999999999996'])
def test_a_moving_target_separates_at_its_kink_or_where_its_gap_reaches_the_band(initial):
    source = f"""scenario "Separating trajectories"
    horizon 1 h
plant:
    level: L = 21 L
        outflow.capacity = 40 L/h
    target = formula({initial} L - t * 0.25 L/h + 0.125 L/h * max(0 h, t - 0.375 h))
    delivery: L = 0 L
    flow drive: this.level -> SINK
        request = 0.25 L/h
    flow meter: SOURCE -> this.delivery
        request = formula(1 L/h if this.level >= this.target else 0 L/h)
"""
    program = compile_text(source, {'h': {'time': 1}, 'L': {'volume': 1}}).program
    key = Key('plant', ('delivery',))
    config = Configuration(Request(1, keys=(key,), everything=False), numerics=Numerics(max_evaluations=512))
    record = run(program, config)
    assert record.failure is None
    kink = Fraction(3, 8)
    offset = Fraction(initial) - 21
    # After separation the gap grows 1/8 L/h. The larger operand, the target, falls 1/8 L/h. A target
    # that the level meets to its last place separates at the kink; one that it misses closes the meter
    # where the gap reaches the configured band. The level is the float of the method, a few units in
    # the last place from the exact line (docs/design/decisions.md, change 37): which of the three
    # targets it meets turns on them.
    (factor,) = band_samples(config, 1, multiples=(1,))
    band = Fraction(str(factor))
    target = Fraction(initial) - kink / 4
    past = kink + (band * target - offset) * 8 / (1 + band)
    actual = read(record, program, [key], [1])[0].values[0]
    assert actual in (
        pytest.approx(float(kink), abs=1e-10, rel=0),
        pytest.approx(float(past), abs=1e-10, rel=0),
    )


def feedback_record(target, request, method, rtol, budget=512):
    text = f"""scenario "Moving feedback"
    horizon 1 h
yard:
    level: L = 1 L
    target = formula({target})
    flow fill: SOURCE -> this.level
        request = formula({request})
"""
    model = use_method(text, method, 'fill')
    config = replace(
        model.configuration, numerics=Numerics(rtol=rtol, atol_factor=rtol / 10, max_evaluations=budget)
    )
    record = run(model.program, config)
    return record, lambda: read(record, model.program, ['yard.level'], [1])[0].values[0]


def rests(record):
    """The trace entries of the rests and the repelling switches of a run: (time, kind, switch, α)."""
    return [
        (entry.t, entry.kind, entry.part, dict(entry.details).get('alpha'))
        for entry in record.trace
        if entry.kind in ('rest', 'repel')
    ]


@pytest.mark.parametrize('rtol', [1e-9, 1e-7])
@pytest.mark.parametrize('method', ['component', 'sparse', 'moving_declared'])
@pytest.mark.parametrize('yes,no,end', [(0, 2, 2), (2, 3, 3), (1, 3, 2)])
def test_feedback_must_support_its_own_outgoing_branch(yes, no, end, method, rtol):
    """The level starts on its target, which rises at 1 L/h. With 0 L/h on the target and above and
    2 L/h below, each side moves the level onto the target: it rests there (docs/design/decisions.md,
    change 38) with α = σ+ / (σ+ - σ−) = -1 / (-1 - 1) = 1/2, so it rises at 1 L/h with the target. A
    declared solver's answers do not rest on a switch: its run stops by name."""
    request = f'{yes} L/h if this.level >= this.target else {no} L/h'
    record, level = feedback_record('1 L + t * 1 L/h', request, method, rtol)
    if yes == 0 and method == 'moving_declared':
        assert record.failure is not None and record.failure.t == 0
        assert record.failure.detail('kind') == 'method_cannot_hold'
        message = record.failure.detail('message')
        assert 'yard.level' in message and 'yard.target' in message
        return
    assert record.failure is None
    assert level() == pytest.approx(end, abs=1e-8)
    assert rests(record) == ([(0, 'rest', 'yard.level against yard.target', 0.5)] if yes == 0 else [])


@pytest.mark.parametrize('rtol', [1e-9, 1e-7])
@pytest.mark.parametrize('enabled', [False, True])
def test_curved_departure_checks_the_complete_condition_on_its_own_field(enabled, rtol):
    """The target is exp(t), with initial slope 1 L/h. The nested max follows the target; the clock
    term can mask the feedback for the whole run. Enabled, each side moves the level onto the target at
    the start: it rests there with α = e^t / 2 (σ− = 2 - e^t, σ+ = -e^t), so it follows the target until
    α reaches 1 at ln 2 h, where the lower side no longer moves it onto the target; it leaves on that
    side at 2 L/h: 2 + 2 (1 - ln 2) L at 1 h. Each rate of the rest is the rates of its two sides."""
    condition = 'this.level >= max(this.target, 0 L) and t < ' + ('2 h' if enabled else '0 h')
    record, level = feedback_record(
        '1 L * exp(t / 1 h)', f'0 L/h if {condition} else 2 L/h', 'sparse', rtol, budget=4096
    )
    assert record.failure is None
    if enabled:
        assert rests(record) == [(0, 'rest', 'yard.level against max(yard.target, 0 L)', 0.5)]
        assert level() == pytest.approx(2 + 2 * (1 - log(2)), rel=10 * rtol)
    else:
        assert level() == pytest.approx(3)


@pytest.mark.parametrize('rtol', [1e-9, 1e-7])
def test_initially_tangent_feedback_rechecks_equality_after_the_band_exit(rtol):
    record, level = feedback_record(
        '1 L + (t / 1 h) ** 2 * 1 L',
        '(0 L/h if this.level >= this.target else 4 L/h) * (t / 1 h)',
        'sparse',
        rtol,
    )
    # While equality holds the stock stays at 1. The target first leaves the
    # band at u² = rtol/(1-rtol). The other arm then gives stock = 1+2(t²-u²).
    # It meets the target again at sqrt(2)*u, with inward rates on both sides
    # (σ− = 4t - 2t, σ+ = -2t): it rests there with α = 1/2, and follows the target to 2 L at 1 h.
    assert record.failure is None
    ((at, kind, part, alpha),) = rests(record)
    assert (kind, part, alpha) == ('rest', 'yard.level against yard.target', 0.5)
    assert at == pytest.approx(sqrt(2 * rtol / (1 - rtol)), abs=Numerics.crossing, rel=0)
    assert level() == pytest.approx(2, abs=1e-12)


@pytest.mark.parametrize('rtol', [1e-9, 1e-7])
@pytest.mark.parametrize(
    'at_equality,above,net',
    [(4, 1, 0), (4, 1.125, 0.125), (4, 0, 0), (1, 2, 0)],
    ids=['stationary', 'still-rising', 'reversed', 'no-departure'],
)
def test_a_stock_already_beyond_the_probe_checks_the_rate_of_its_occupied_side(rtol, at_equality, above, net):
    # At hour 1 the stock is two floats above 1 L, still inside the comparison
    # band. A positive net at equality locates the departure. Its open field
    # may hold or continue. When equality itself holds, the offset opens nothing.
    # Reversed, each side moves the stock onto 1 L (σ− = 3, σ+ = -1 L/h): it
    # rests there with α = 1/4, and the fill gives what the drain takes.
    source = f"""scenario "A stock just above its switch"
    horizon 2 h
yard:
    stock: L = 1.0000000000000004 L
    flow fill: SOURCE -> this.stock
        request = formula(0 L/h if t < 1 h else ({above} L/h if this.stock > 1 L else {at_equality} L/h))
    flow drain: this.stock -> SINK
        request = formula(0 L/h if t < 1 h else 1 L/h)
"""
    model = compile_text(source, {'h': {'time': 1}, 'L': {'volume': 1}})
    config = replace(model.configuration, numerics=Numerics(rtol=rtol, atol_factor=rtol / 10))
    record = run(model.program, config)
    assert record.failure is None and record.end == 2
    start, end = read(record, model.program, ['yard.stock'], [0, 2])[0].values
    assert end == pytest.approx(start + net, abs=1e-14, rel=0)
    assert rests(record) == ([(1, 'rest', 'yard.stock against 1 L', 0.25)] if above == 0 else [])
