"""An unreadable end of a supplier's step cannot erase its valid prefix."""

from math import sqrt

import pytest

from napkin.engine import read, run
from napkin.engine.failures import SimulationError
from napkin.engine.locate import first_change
from napkin.engine.timeline import dumps, loads, resume
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint
from napkin.program.config import Configuration, Numerics, Request
from napkin.program.record import Unavailable
from tests.engine.test_rate_method_parity import FREE_SOLVER, UNITS


def supplied(center, setting='request', reader='request', solver=False, event=False):
    dip = f'formula(((t / (1 h) - {center}) ** 2 - 0.000001) * (1 L/h))'
    upstream = {'request': '5 L/h', 'capacity': '5 L/h', setting: dip}
    downstream = {'request': '5 L/h', 'capacity': '5 L/h', reader: 'formula(this.meter.actual_rate + 1 L/h)'}
    text = f"""plant:
    flow meter: SOURCE -> SINK
        request = {upstream['request']}
        capacity = {upstream['capacity']}
    flow feed: SOURCE -> SINK
        request = {downstream['request']}
        capacity = {downstream['capacity']}
"""
    if solver:
        text += FREE_SOLVER
    if event:
        text += """    pause = event():
        after 3 h
plant.pause.start()
"""
    return compile_text(text, UNITS).program


def check_prefix(program, record, center):
    assert record.failure.detail('kind') == 'bad_setting'
    assert record.end == record.failure.t
    assert record.end == pytest.approx(
        center - sqrt(1e-6 - Numerics().comparison_factor), rel=0, abs=Numerics().crossing
    )
    assert float(record.failure.detail('message').split()[-2]) == record.end
    times = [center - 0.3, center - 0.002, center]
    meter, feed = read(record, program, ['plant.meter.actual_rate', 'plant.feed.actual_rate'], times)
    for row, extra in [(meter, 0), (feed, 1)]:
        assert row.values[:2] == pytest.approx(
            [(t - center) ** 2 - 1e-6 + extra for t in times[:2]], abs=1e-8
        )
        assert isinstance(row.values[2], Unavailable)


@pytest.mark.parametrize('method', [None, 'sparse', 'moving_declared'])
@pytest.mark.parametrize('setting', ['request', 'capacity'])
@pytest.mark.parametrize('reader', ['request', 'capacity'])
def test_a_follower_keeps_the_prefix_before_its_producer_fails(method, setting, reader):
    center = 0.812345
    program = supplied(center, setting, reader, solver=method == 'moving_declared')
    record = run(program, Configuration(Request(2), method=method))
    check_prefix(program, record, center)


def test_a_checkpoint_before_the_last_switch_keeps_the_same_prefix():
    center = 5.812345
    program = supplied(center, event=True)
    config = Configuration(Request(7), method='sparse')
    record = run(program, config)
    check_prefix(program, record, center)
    stop = run(program, config, (Breakpoint('plant.pause.step[0]'),))
    assert resume(program, loads(dumps(stop))) == record


def test_only_a_future_bad_setting_shortens_the_search():
    def gap(t):
        if t >= 2:
            raise SimulationError('not readable', kind='bad_setting')
        return 1 - t

    assert first_change(gap, 0, 3) == 1
    with pytest.raises(SimulationError) as start:
        first_change(gap, 2, 3)
    assert start.value.kind == 'bad_setting'

    def over_budget(t):
        if t > 0:
            raise SimulationError('spent', kind='evaluation_budget')
        return 1

    with pytest.raises(SimulationError) as budget:
        first_change(over_budget, 0, 3)
    assert budget.value.kind == 'evaluation_budget'
