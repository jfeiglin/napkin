"""The reference of high precision (`precise.py`) against closed forms: arcs, crossings, slides and holds
to 1e-20."""

import pytest
from mpmath import mp

from tests.reference.precise import DIGITS, Flow, Model, Stock, Switch, Undetermined, number, solve

CLOSE = number('1e-20')


@pytest.fixture(autouse=True)
def digits():
    """Each test makes its constants and its closed forms at the precision of the reference."""
    with mp.workdps(DIGITS):
        yield


def agree(found, expected):
    expected = mp.mpf(expected)
    assert abs(found - expected) <= CLOSE * max(1, abs(expected)), (found, expected)


def asks(value):
    """A flow that asks a constant rate."""
    return lambda t, x, side: value


def goal(guard):
    """One stock that grows toward 2 L at (2 L - level) / 10 h; with the guard, at max(0, ...)."""
    switches = (Switch('gap', lambda t, x: 2 - x['level']),) if guard else ()

    def grow(t, x, side):
        return 0 if guard and side['gap'] < 0 else (2 - x['level']) / 10

    return Model((Stock('level', 0, lower=0),), (Flow('grow', None, 'level', grow),), switches)


@pytest.mark.parametrize('guard', [False, True], ids=['plain', 'max'])
def test_a_stock_approaches_its_goal(guard):
    """level = 2 - 2 e^(-t/10) to 2000 h, and the guard max(0, ...) never meets its switch."""
    solution = solve(goal(guard), 2000)
    for t in (1, 10, 100, 1000, 2000):
        agree(solution.level('level', t), 2 - 2 * mp.exp(-mp.mpf(t) / 10))
    agree(solution.rate('grow', 10), 2 * mp.exp(-1) / 10)
    assert solution.events == []


def test_logistic_growth():
    """x' = x (10 - x) / 10 / 5 from 0.1: x = 10 / (1 + 99 e^(-t/5))."""
    grow = Flow('grow', None, 'x', lambda t, x, side: x['x'] * (10 - x['x']) / 10 / 5)
    solution = solve(Model((Stock('x', mp.mpf('0.1'), lower=0),), (grow,)), 2000)
    for t in (1, 10, 25, 100, 2000):
        agree(solution.level('x', t), 10 / (1 + 99 * mp.exp(-mp.mpf(t) / 5)))


def relay(sell):
    """make asks 3 L/h while the stock is at or below 10 L; sell asks `sell(t)`."""
    return Model(
        (Stock('stock', 20, lower=0),),
        (
            Flow('make', None, 'stock', lambda t, x, side: 3 if side['low'] < 0 else 0),
            Flow('sell', 'stock', None, lambda t, x, side: sell(t)),
        ),
        (Switch('low', lambda t, x: x['stock'] - 10),),
    )


def test_a_relay_holds_its_threshold_with_the_rate_of_filippov():
    """The stock falls at 2 L/h to 10 L at 5 h. Below 10 L it rises at 1 L/h, above it falls at 2 L/h:
    both sides push into the surface, so it holds 10 L with alpha = 2 / (2 + 1) of the side below, and
    make = 2/3 of 3 L/h = 2 L/h, what sell takes."""
    solution = solve(relay(lambda t: 2), 24)
    ((when, keys),) = solution.events
    agree(when, 5)
    assert keys == [('switch', 'low')]
    for t in (0, 2, 4):
        agree(solution.level('stock', t), 20 - 2 * t)
        agree(solution.rate('make', t), 0)
    for t in (6, 12, 24):
        agree(solution.level('stock', t), 10)
        agree(solution.rate('make', t), 2)
        agree(solution.alpha(t), mp.mpf(2) / 3)
    assert solution.mode(6).sliding == 'low'


def test_a_slide_ends_where_one_side_stops_pushing_in():
    """sell asks 2 + t/10 L/h. The stock falls as 20 - 2t - t^2/20 to 10 L at -20 + sqrt(600) h, holds
    10 L while make (= sell there) is within its 3 L/h, and leaves below at 10 h, when sell reaches
    3 L/h: then level = 10 + (t - 10) - (t^2 - 100)/20."""
    solution = solve(relay(lambda t: 2 + t / 10), 12)
    (first, keys_first), (second, keys_second) = solution.events
    agree(first, -20 + mp.sqrt(600))
    assert keys_first == [('switch', 'low')]
    agree(second, 10)
    assert keys_second == [('slide', 'low', -1)]
    agree(solution.level('stock', 3), 20 - 6 - mp.mpf(9) / 20)
    agree(solution.level('stock', 8), 10)
    agree(solution.rate('make', 8), mp.mpf('2.8'))
    agree(solution.rate('make', 11), 3)
    agree(solution.level('stock', 12), 10 + 2 - mp.mpf(44) / 20)


def test_a_stock_is_held_on_its_bound_until_its_rates_move_it_off():
    """0.5 L, fill t/2 L/h, drain 1 L/h: level = 0.5 - t + t^2/4 reaches 0 at 2 - sqrt(2) h. The drain
    then takes what flows in, t/2 L/h, until the fill reaches 1 L/h at 2 h; after it, level =
    (t - 2)^2 / 4."""
    model = Model(
        (Stock('tank', mp.mpf('0.5'), lower=0),),
        (Flow('fill', None, 'tank', lambda t, x, side: t / 2), Flow('drain', 'tank', None, asks(1))),
    )
    solution = solve(model, 4)
    (reach, keys_reach), (release, keys_release) = solution.events
    agree(reach, 2 - mp.sqrt(2))
    assert keys_reach == [('reach', 'tank', 'lower')]
    agree(release, 2)
    assert keys_release == [('release', 'tank')]
    agree(solution.level('tank', mp.mpf('0.25')), mp.mpf('0.5') - mp.mpf('0.25') + mp.mpf('0.0625') / 4)
    agree(solution.level('tank', 1), 0)
    agree(solution.rate('drain', 1), mp.mpf('0.5'))
    agree(solution.level('tank', 3), mp.mpf('0.25'))
    agree(solution.level('tank', 4), 1)
    agree(solution.rate('drain', 3), 1)


def test_a_full_stock_shares_the_room_that_its_outflow_makes():
    """8 L in [0, 10 L], fill 2 L/h, drain 1 L/h: full at 2 h, and then the fill gets 1 L/h."""
    model = Model(
        (Stock('tank', 8, lower=0, upper=10),),
        (Flow('fill', None, 'tank', asks(2)), Flow('drain', 'tank', None, asks(1))),
    )
    solution = solve(model, 5)
    ((when, keys),) = solution.events
    agree(when, 2)
    assert keys == [('reach', 'tank', 'upper')]
    agree(solution.level('tank', 1), 9)
    agree(solution.level('tank', 5), 10)
    agree(solution.rate('fill', 1), 2)
    agree(solution.rate('fill', 3), 1)


def test_an_empty_stock_shares_what_flows_in_in_proportion():
    """An empty stock with 1 L/h in and two outflows that ask 1 and 3 L/h: 1/4 and 3/4 L/h."""
    model = Model(
        (Stock('tank', 0, lower=0),),
        (
            Flow('fill', None, 'tank', asks(1)),
            Flow('a', 'tank', None, asks(1)),
            Flow('b', 'tank', None, asks(3)),
        ),
    )
    solution = solve(model, 2)
    assert solution.events == []
    agree(solution.level('tank', 2), 0)
    agree(solution.rate('a', 1), mp.mpf(1) / 4)
    agree(solution.rate('b', 1), mp.mpf(3) / 4)


def pulse(start, mark):
    """docs/audit/repro/pulse*.scn: x = start + 2t - t^2/10, and seen counts the hours with x > mark."""
    return Model(
        (Stock('clock', 0), Stock('x', start, lower=0), Stock('seen', 0)),
        (
            Flow('tick', None, 'clock', asks(1)),
            Flow('up', None, 'x', asks(2)),
            Flow('down', 'x', None, lambda t, x, side: x['clock'] / 5),
            Flow('mark', None, 'seen', lambda t, x, side: 1 if side['above'] > 0 else 0),
        ),
        (Switch('above', lambda t, x: x['x'] - mark),),
    )


@pytest.mark.parametrize(('start', 'mark'), [(1, '10.9'), (0, '9.9')], ids=['inside', 'on_its_bound'])
def test_a_pulse_is_crossed_twice(start, mark):
    """x is above the mark from 9 h to 11 h, so seen reads 2 L at 19 h. A stock that starts on its bound
    and that its inflow moves off it is free from the start."""
    solution = solve(pulse(start, mp.mpf(mark)), 19)
    (enter, keys_enter), (leave, keys_leave) = solution.events
    agree(enter, 9)
    agree(leave, 11)
    assert keys_enter == keys_leave == [('switch', 'above')]
    for t in (1, 5, 10, 19):
        agree(solution.level('x', t), start + 2 * mp.mpf(t) - mp.mpf(t) ** 2 / 10)
    agree(solution.level('seen', 10), 1)
    agree(solution.level('seen', 19), 2)


def test_a_switch_that_both_sides_push_away_from_has_no_unique_motion():
    """At 10 L the stock rises above the switch and falls below it: the reference refuses."""
    model = Model(
        (Stock('s', 10),),
        (
            Flow('up', None, 's', lambda t, x, side: 1 if side['k'] > 0 else 0),
            Flow('down', 's', None, lambda t, x, side: 1 if side['k'] < 0 else 0),
        ),
        (Switch('k', lambda t, x: x['s'] - 10),),
    )
    with pytest.raises(Undetermined, match='push away'):
        solve(model, 1)
