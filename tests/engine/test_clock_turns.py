"""The reads between regular samples of a setting polynomial in the clock."""

from fractions import Fraction

import pytest
from numpy.polynomial import Polynomial

from napkin.engine import locate
from napkin.engine.numerics import GAUSS_EXACT_DEGREE

T = Polynomial([Fraction(0), Fraction(1)])


def primitive(rate):
    """Use the same exact coefficient format as clock_primitive."""
    return (Fraction(0), *(c / k for k, c in enumerate(rate.coef, 1)))


@pytest.mark.parametrize('rate', [None, T * 0, T, (T - 1) ** 3, (T - 1) ** 5])
def test_no_turn_for_a_missing_linear_or_monotone_setting(rate):
    value = None if rate is None else primitive(rate)
    assert locate.clock_turns(value, 0, 2) == ()


def test_a_short_shifted_dip_uses_the_quadratic_turn():
    shift = Fraction('0.812345')
    value = primitive((T - shift) ** 2 - Fraction('0.000001'))
    assert locate.clock_turns(value, 0, 2) == (float(shift),)


def test_an_underflowing_cubic_term_keeps_the_quadratic_turn():
    value = primitive((T - 1) ** 2 + T**3 * Fraction(1, 10**400))
    assert locate.clock_turns(value, 0, 2) == (1.0,)


def test_the_cubic_watch_keeps_only_interior_turns():
    value = primitive(T**3 - 6 * T**2 + 9 * T)
    assert locate.clock_turns(value, 0, 4) == (1.0, 3.0)
    assert locate.clock_turns(value, 1, 4) == (3.0,)
    assert locate.clock_turns(value, 0, 3) == (1.0,)


@pytest.mark.parametrize('power', [2, 4])
def test_multiple_minima_and_a_maximum_in_time_order(power):
    value = primitive(((T - 1) * (T - 3)) ** power)
    assert locate.clock_turns(value, 0, 4) == (1.0, 2.0, 3.0)
    assert locate.clock_turns(value, 0.5, 3.5) == (1.0, 2.0, 3.0)


def test_a_flat_minimum_between_floats_rounds_to_the_same_time_in_different_windows():
    value = primitive((T - Fraction(1, 3)) ** 4)
    for end in (1, 2, 3, 5, 6):
        assert locate.clock_turns(value, 0, end) == (1 / 3,)


def test_close_minima_survive_cancellation_at_large_clock_times():
    mid, width = 10000, Fraction(1, 2**25)
    value = primitive(((T - mid) ** 2 - width**2) ** 2)
    assert locate.clock_turns(value, 0, 2 * mid) == (float(mid - width), mid, float(mid + width))


def test_monotone_high_degree_setting_needs_no_subdivision(monkeypatch):
    def unexpected(*args):
        pytest.fail('a sign-definite derivative has no turns')

    monkeypatch.setattr(locate, '_subdivide_turns', unexpected)
    assert locate.clock_turns(primitive((T + 1) ** GAUSS_EXACT_DEGREE), 0, 2) == ()
