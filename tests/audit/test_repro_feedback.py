"""The models of the audit whose rates feed back on their stocks, against the reference of high precision
(`tests/reference/precise.py`): a stock that approaches its goal and logistic growth (3.1), a relay that
holds its threshold (4.5, D3) and a pulse above a mark (3.2, 3.4).

The right-hand side of each model is written by hand from the text of its `.scn` file. Each model runs
with the method that the plan chooses, and its values agree with the reference to the tolerance of the
integration (`CLOSE`). The two pulses that the plan gave to Sparse at the audit run on Sparse too: the
plan chooses Component for them since L3.
"""

from functools import cache

import pytest
from mpmath import mp

from tests.audit.repro import CLOSE, message, ran, values
from tests.reference.precise import DIGITS, Flow, Model, Stock, Switch, number, solve


def xfail(reason):
    return pytest.mark.xfail(strict=True, reason=reason)


def goal(guard):
    """goal_plain.scn, and goal_max.scn with the guard max(0 L, ...): `grow` asks (2 L - level) / 10 h."""
    switches = (Switch('gap', lambda t, x: 2 - x['level']),) if guard else ()

    def grow(t, x, side):
        return 0 if guard and side['gap'] < 0 else (2 - x['level']) / 10

    return Model((Stock('level', 0, lower=0),), (Flow('grow', None, 'level', grow),), switches)


def logistic():
    """logistic.scn: `grow` asks x (10 L - x) / 10 L / 5 h, from 0.1 L."""
    grow = Flow('grow', None, 'x', lambda t, x, side: x['x'] * (10 - x['x']) / 10 / 5)
    return Model((Stock('x', number('0.1'), lower=0),), (grow,))


def relay():
    """relay.scn: `make` asks 3 L/h while the stock is at or below 10 L, and `sell` asks 2 L/h."""
    return Model(
        (Stock('stock', 20, lower=0),),
        (
            Flow('make', None, 'stock', lambda t, x, side: 0 if side['low'] > 0 else 3),
            Flow('sell', 'stock', None, lambda t, x, side: 2),
        ),
        (Switch('low', lambda t, x: x['stock'] - 10),),
    )


def pulse(start, mark):
    """pulse*.scn: `down` asks clock / 5 h, so x = start + 2t - t^2/10, and `mark` counts the hours
    while x is above the mark. The outflow capacity of 1000 L/h of two of the models never binds."""
    return Model(
        (Stock('clock', 0), Stock('x', start, lower=0), Stock('seen', 0)),
        (
            Flow('tick', None, 'clock', lambda t, x, side: 1),
            Flow('up', None, 'x', lambda t, x, side: 2),
            Flow('down', 'x', None, lambda t, x, side: x['clock'] / 5),
            Flow('mark', None, 'seen', lambda t, x, side: 1 if side['above'] > 0 else 0),
        ),
        (Switch('above', lambda t, x: x['x'] - mark),),
    )


MODELS = {
    'goal_plain': (lambda: goal(False), 2000),
    'goal_max': (lambda: goal(True), 2000),
    'logistic': (logistic, 2000),
    'relay': (relay, 24),
    'pulse': (lambda: pulse(1, number('10.9')), 19),
    'pulse_three_answers': (lambda: pulse(0, number('9.9')), 19),
    'pulse_plan_picks_sparse': (lambda: pulse(0, number('9.9')), 19),
    'pulse_resolution': (lambda: pulse(0, number('9.9')), 19),
}


@cache
def precise(name):
    """The solution of the reference for a model."""
    make, horizon = MODELS[name]
    with mp.workdps(DIGITS):
        return solve(make(), horizon)


def level(name, stock, times):
    with mp.workdps(DIGITS):
        return [float(precise(name).level(stock, time)) for time in times]


def rate(name, flow, times):
    with mp.workdps(DIGITS):
        return [float(precise(name).rate(flow, time)) for time in times]


@pytest.mark.parametrize(
    ('name', 'owner', 'stock'),
    [
        ('goal_plain', 'tank', 'level'),
        pytest.param('goal_max', 'tank', 'level', marks=xfail('audit 3.1; package C2')),
        ('logistic', 'pop', 'x'),
    ],
)
def test_a_stock_that_approaches_its_goal_completes_its_horizon(name, owner, stock):
    """The level approaches its goal and stays below it, so the request of `grow` stays positive, and
    the run completes 2000 h. goal: 2 - 2 e^(-t/10) L; logistic: 10 / (1 + 99 e^(-t/5)) L."""
    program, record = ran(name)
    assert record.failure is None, message(record)
    times = [1, 10, 25, 100, 1000, 2000]
    found = values(program, record, f'{owner}.{stock}', times)
    assert found == pytest.approx(level(name, stock, times), **CLOSE)
    found = values(program, record, f'{owner}.grow.actual_rate', times[:-1])
    assert found == pytest.approx(rate(name, 'grow', times[:-1]), **CLOSE)


@xfail('audit 4.5; package C2')
def test_a_relay_holds_its_threshold_with_the_rate_of_filippov():
    """D3. The stock falls at 2 L/h to 10 L at 5 h. Below 10 L make asks 3 L/h, above it 0 L/h: both
    sides push into the threshold, so the stock holds 10 L, and make runs at the averaged rate, 2/3 of
    3 L/h = 2 L/h, what sell takes. The run completes."""
    program, record = ran('relay')
    assert record.failure is None, message(record)
    times = [0, 2, 4, 6, 12, 24]
    assert values(program, record, 'plant.stock', times) == pytest.approx(
        level('relay', 'stock', times), **CLOSE
    )
    assert level('relay', 'stock', times) == pytest.approx([20, 16, 12, 10, 10, 10], **CLOSE)
    times = [2, 6, 12, 24]
    assert values(program, record, 'plant.make.actual_rate', times) == pytest.approx(
        rate('relay', 'make', times), **CLOSE
    )
    assert rate('relay', 'make', times) == pytest.approx([0, 2, 2, 2], **CLOSE)


# (model, method): the method that the plan chooses (None), and Sparse for the two pulses that the plan
# gave to Sparse at the audit
PULSES = [
    ('pulse', None),
    ('pulse_three_answers', None),
    ('pulse_plan_picks_sparse', None),
    ('pulse_plan_picks_sparse', 'sparse'),
    ('pulse_resolution', None),
    ('pulse_resolution', 'sparse'),
]


@pytest.mark.parametrize(('name', 'method'), PULSES)
def test_a_level_with_a_pulse_follows_its_closed_form(name, method):
    """x = start + 2t - t^2/10: 8.5 L at 5 h from 1 L, and 7.5 L from 0 L on its bound, which the
    inflow moves off at once (audit 3.4)."""
    program, record = ran(name, method)
    assert record.failure is None, message(record)
    times = [1, 5, 9.5, 10, 19]
    assert values(program, record, 'tank.x', times) == pytest.approx(level(name, 'x', times), **CLOSE)
    start = 1 if name == 'pulse' else 0
    assert level(name, 'x', [5]) == pytest.approx([start + 7.5], **CLOSE)


@pytest.mark.parametrize(('name', 'method'), PULSES)
def test_a_pulse_above_a_mark_is_counted(name, method):
    """x is above the mark from 9 h to 11 h, so seen reads 1 L at 10 h and 2 L at 19 h, whatever
    method runs it and whatever its steps."""
    program, record = ran(name, method)
    assert record.failure is None, message(record)
    times = [5, 10, 19]
    assert values(program, record, 'tank.seen', times) == pytest.approx(level(name, 'seen', times), **CLOSE)
    assert level(name, 'seen', times) == pytest.approx([0, 1, 2], **CLOSE)
