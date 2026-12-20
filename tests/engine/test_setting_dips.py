"""A directed setting can leave its band and return between two positive observations."""

from math import sqrt

import pytest

from napkin.engine import run
from napkin.engine.timeline import Plan, Run, dumps, loads, resume
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint
from napkin.program.config import Configuration, Numerics, Request
from tests.engine.test_rate_method_parity import FREE_SOLVER, UNITS

MOVING = (None, 'sparse', 'component', 'moving_declared')
DELTA = 1e-6 - Numerics().comparison_factor


def simulate(method, setting, expression, *, stocked=False, record_rates=False, other=5, horizon=2):
    text = 'plant:\n'
    if stocked:
        text += '    water: L = 10 L\n'
        if setting.startswith('inflow.'):
            text += f'        {setting} = formula({expression})\n'
    settings = {'request': f'{other} L/h', 'capacity': f'{other} L/h', setting: f'formula({expression})'}
    text += f"""    flow meter: SOURCE -> {'this.water' if stocked else 'SINK'}
        request = {settings['request']}
        capacity = {settings['capacity']}
"""
    if method == 'moving_declared':
        text += FREE_SOLVER
    program = compile_text(text, UNITS).program
    return run(program, Configuration(Request(horizon, everything=record_rates), method=method))


def assert_breach(record, expected):
    assert record.failure is not None and record.failure.detail('kind') == 'bad_setting'
    assert record.end == record.failure.t
    assert record.end == pytest.approx(expected, abs=Numerics().crossing, rel=0)
    assert float(record.failure.detail('message').rsplit(' at ', 1)[1].removesuffix(' h')) == record.end


def dip(center, depth='0.000001'):
    return f'((t / (1 h) - {center}) ** 2 - {depth}) * (1 L/h)'


@pytest.mark.parametrize('method', [None, 'sparse', 'moving_declared'])
@pytest.mark.parametrize('setting', ['request', 'capacity'])
@pytest.mark.parametrize('center', [1, 0.812345])
def test_a_direct_pipe_checks_the_dip_on_and_between_step_cap_reads(method, setting, center):
    record = simulate(method, setting, dip(center), record_rates=center == 1)
    assert_breach(record, center - sqrt(DELTA))


@pytest.mark.parametrize('method', MOVING)
@pytest.mark.parametrize(
    ('setting', 'center'),
    [('request', 0.812345), ('capacity', 0.6), ('inflow.request', 1), ('inflow.capacity', 0.6)],
)
def test_a_stocked_pipe_checks_each_setting_even_without_a_recorded_rate(method, setting, center):
    record = simulate(method, setting, dip(center), stocked=True)
    assert_breach(record, center - sqrt(DELTA))


def upstream(setting):
    settings = {'request': '0 L/h', 'capacity': '0 L/h', setting: f'formula({dip(0.6)})'}
    return """plant:
    tank: L = 10 L
    water: L = 10 L
    flow meter: SOURCE -> this.tank
        request = {request}
        capacity = {capacity}
    flow feed: SOURCE -> this.water
        request = formula(this.meter.actual_rate + 1 L/h)
""".format(**settings)


@pytest.mark.parametrize('setting', ['request', 'capacity'])
def test_a_dip_on_an_upstream_flow_survives_settling_its_level(setting):
    # The feed reads what the meter delivered. A failed upstream allocation
    # must not make the sign watch discard the very setting that caused it.
    program = compile_text(upstream(setting), UNITS).program
    record = run(program, Configuration(Request(2), method='sparse'))
    assert_breach(record, 0.6 - sqrt(DELTA))


def test_a_watch_of_an_upstream_request_leaves_no_trial_mark():
    source = (
        upstream('request')
        + """    pause = event():
        after 0.1 h
plant.pause.start()
"""
    )
    plan = Plan.of(compile_text(source, UNITS).program, Configuration(Request(2), method='sparse'))
    machine = Run(plan, (Breakpoint('plant.pause.step[0]'),))
    machine.run()
    way = machine.ways.instance_of('plant.feed')
    spent = way.evaluations
    assert not way.below
    raw = way._held_settings(0.6, way.y)
    assert way.layout.breach(raw) == 'plant.meter'
    assert not way.below and way.evaluations == spent


@pytest.mark.parametrize('method', ['sparse', 'moving_declared'])
@pytest.mark.parametrize('setting', ['request', 'capacity'])
@pytest.mark.parametrize('center', [0.6, 0.8])
def test_the_first_of_two_interior_minima_decides_the_stop(method, setting, center):
    # The minima are 0.4 h apart. With center 0.8 the second one lands on
    # the history fit's midpoint at 1 h. Its failure must not hide the first.
    expression = f'(((t / (1 h) - {center}) ** 2 - 0.04) ** 2 - 0.000001) * (1 L/h)'
    record = simulate(method, setting, expression, other=0)
    assert_breach(record, center - sqrt(0.04 + sqrt(DELTA)))


@pytest.mark.parametrize('setting', ['request', 'capacity'])
def test_a_nonpolynomial_setting_is_checked_at_the_step_cap_clock_multiple(setting):
    # The setting at 1 h is negative. At the ends of the step straddling 1 h it is positive.
    expression = '((t / (1 h) - 1) ** 2 / (t / (1 h) + 1) - 0.000001) * (1 L/h)'
    # Zero on the other setting holds the allocation still, eliminating incidental solver reads.
    record = simulate('moving_declared', setting, expression, other=0)
    assert_breach(record, 1 - (sqrt(DELTA**2 + 8 * DELTA) - DELTA) / 2)


@pytest.mark.parametrize('method', MOVING)
def test_a_polynomial_in_a_level_is_observed_at_the_step_cap(method):
    # The fill adds 1 L/h and the meter takes nothing, so water in L equals
    # time in h. The detector cannot infer the time of the minimum from a
    # polynomial in water. Only the fine grid reads inside this dip.
    text = """plant:
    water: L = 0 L
    flow fill: SOURCE -> this.water
        request = 1 L/h
        capacity = 3 L/h
    flow meter: this.water -> SINK
        request = formula(((this.water / (1 L) - 0.0812345) ** 2 - 0.000001) * (1 L/h))
        capacity = 0 L/h
"""
    if method == 'moving_declared':
        text += """    plan = solver:
        solve_for:
            this.meter.actual_rate
            this.fill.actual_rate
        constraints:
            this.meter.actual_rate <= 3 L/h
"""
    program = compile_text(text, UNITS).program

    def observed(numerics):
        return run(program, Configuration(Request(0.12), method=method, numerics=numerics))

    for coarse in (Numerics(), Numerics(max_step=0.1)):
        record = observed(coarse)
        assert record.failure is None and record.end == 0.12
    assert_breach(observed(Numerics(max_step=0.001)), 0.0812345 - sqrt(DELTA))


@pytest.mark.parametrize('method', ['sparse', 'component', 'moving_declared'])
@pytest.mark.parametrize('setting', ['request', 'capacity'])
def test_an_earlier_switch_masks_the_dip_of_the_old_branch(method, setting):
    expression = f'1 L/h if t >= 0.5 h else {dip(0.812345)}'
    assert simulate(method, setting, expression, stocked=True).failure is None


@pytest.mark.parametrize('method', MOVING)
@pytest.mark.parametrize(
    ('setting', 'expression', 'other'),
    [
        ('inflow.request', '(abs(t / (1 h) - 2.9) - 0.1) * (1 L/h)', 5),
        ('capacity', '(2.8 - t / (1 h)) * (1 L/h) if t < 2.9 h else 1 L/h', 0),
    ],
)
def test_a_switch_cannot_hide_the_breach_on_its_incoming_arm(method, setting, expression, other):
    # Both incoming arms fall at 1 L/h² through zero at 2.8 h. The outgoing arm
    # has recovered by the next regular clock read at 3 h.
    record = simulate(method, setting, expression, stocked=True, other=other, horizon=4)
    assert_breach(record, 2.8 + Numerics().comparison_factor)


@pytest.mark.parametrize('method', [None, 'sparse', 'moving_declared'])
def test_a_short_capacity_dip_on_a_direct_flow_stops_before_the_switch(method):
    expression = '(abs(t / (1 h) - 2.9) - 0.000001) * (1 L/h)'
    record = simulate(method, 'capacity', expression, other=0, record_rates=True, horizon=4)
    assert_breach(record, 2.9 - 1e-6 + Numerics().comparison_factor)


@pytest.mark.parametrize('method', ['sparse', 'moving_declared'])
@pytest.mark.parametrize('setting', ['request', 'capacity'])
def test_a_minimum_inside_the_comparison_band_is_allowed(method, setting):
    assert simulate(method, setting, dip(0.812345, '0.0000000009')).failure is None


@pytest.mark.parametrize('method', ['sparse', 'moving_declared'])
def test_a_new_definition_and_its_held_arm_survive_restoration(method):
    text = """plant:
    input center: h = 0.812345 h
    depth = formula(((t - this.center) / (1 h)) ** 2 - 0.000001)
    flow meter: SOURCE -> SINK
        request = 1 L/h
        capacity = 0 L/h
    turn = event():
        after 0.2 h:
            this.meter.request = formula(this.depth * (1 L/h) if t >= 0.4 h else 1 L/h)
        after 0.3 h
"""
    if method == 'moving_declared':
        text += FREE_SOLVER
    program = compile_text(text + 'plant.turn.start()\n', UNITS).program
    config = Configuration(Request(2, everything=False), method=method)
    checkpoint = run(program, config, (Breakpoint('plant.turn.step[1]'),))
    expected = run(program, config)
    assert_breach(expected, 0.812345 - sqrt(DELTA))
    assert resume(program, loads(dumps(checkpoint))) == expected
