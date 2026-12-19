"""The run configuration (`napkin/program/config.py`).

The limits start at the defaults of D6; a median run has no seed and a sampled run needs one; an
input is given once; a limit, a budget and `max_evaluations` are whole numbers from 1, and the
other numerical settings finite numbers above zero; the horizon is a number of hours.
"""

import math
from dataclasses import fields
from fractions import Fraction

import pytest

from napkin.program.config import (
    MEDIAN,
    SAMPLED,
    Budgets,
    Configuration,
    ConfigurationError,
    InputValue,
    Limits,
    Numerics,
    Quantity,
    Request,
)


def test_the_limits_start_at_the_defaults_of_d6():
    assert (Limits().max_occurrences, Limits().max_active, Limits().max_rounds) == (1_000_000, 100_000, 1_000)


def test_a_run_is_median_by_default_and_records_everything():
    configuration = Configuration(Request(2))
    assert configuration.mode == MEDIAN and configuration.seed is None
    assert configuration.request.everything and configuration.request.pieces == 10_000_000


@pytest.mark.parametrize(
    'settings',
    [
        {'mode': MEDIAN, 'seed': 3},
        {'mode': SAMPLED},
        {'mode': SAMPLED, 'seed': True},
        {'mode': 'mean'},
        {'inputs': (InputValue('tank', 'water', Quantity(9, 'L')),) * 2},
    ],
)
def test_a_configuration_that_no_run_can_take_is_refused(settings):
    with pytest.raises(ConfigurationError):
        Configuration(Request(1), **settings)


@pytest.mark.parametrize(
    'make',
    [
        lambda: Request(-1),
        lambda: Request('2 h'),
        lambda: Request(True),
        lambda: Request(math.nan),
        lambda: Request(math.inf),
        lambda: Request(-math.inf),
        lambda: Request(10**400),
        lambda: Request(Fraction(10**400, 3)),
    ],
)
def test_a_setting_out_of_its_range_is_refused(make):
    with pytest.raises(ConfigurationError):
        make()


# The counts of the limits, the budgets and the numerics, and their other settings.
COUNTS = [
    (Limits, 'max_occurrences'),
    (Limits, 'max_active'),
    (Limits, 'max_rounds'),
    (Budgets, 'fair_programs'),
    (Budgets, 'newton_steps'),
    (Budgets, 'qp_iterations'),
    (Numerics, 'max_evaluations'),
]
FINITE = [(Numerics, 'rtol'), (Numerics, 'atol_factor'), (Numerics, 'max_step'), (Numerics, 'crossing')]


def test_each_setting_is_a_count_or_a_finite_number():
    found = {(kind, item.name) for kind in (Limits, Budgets, Numerics) for item in fields(kind)}
    assert found == set(COUNTS) | set(FINITE)


@pytest.mark.parametrize(('kind', 'name'), COUNTS)
@pytest.mark.parametrize('value', [0, -1, 2.5, 10.0, math.inf, math.nan, True, '10'])
def test_a_count_that_is_no_whole_number_from_1_is_refused(kind, name, value):
    """The engine counts to a limit or a budget: no value of one is "no limit", and 10.0 is not 10."""
    with pytest.raises(ConfigurationError):
        kind(**{name: value})


@pytest.mark.parametrize(('kind', 'name'), FINITE)
@pytest.mark.parametrize('value', [0.0, -1e-9, math.inf, -math.inf, math.nan, True, '1'])
def test_a_setting_that_is_no_finite_number_above_zero_is_refused(kind, name, value):
    """A tolerance, a factor and a time: an infinite longest step is refused here, not in the run."""
    with pytest.raises(ConfigurationError):
        kind(**{name: value})


def test_the_least_count_and_a_small_finite_number_are_taken():
    for kind, name in COUNTS:
        assert getattr(kind(**{name: 1}), name) == 1
    for kind, name in FINITE:
        assert getattr(kind(**{name: 1e-300}), name) == 1e-300


def test_a_sampled_run_has_its_seed():
    assert Configuration(Request(1), mode=SAMPLED, seed=7).seed == 7


def test_a_requests_horizon_is_held_as_the_run_holds_a_time():
    """A horizon is a time as the run holds every time (`engine.timeline.moment.Clock`): its exact
    value rounded once to a float, whoever made the request. So the exact 36/5 h of `0.3 days` is the
    float 7.2, the time that a caller writes as `7.2 h`, and the record of the run, whose manifest
    takes the request's horizon, holds a value at it."""
    for given, held in ((0, 0.0), (Fraction(36, 5), 7.2), (10, 10.0), (7.2, 7.2), (Fraction(1, 3), 1 / 3)):
        horizon = Request(given).horizon
        assert type(horizon) is float and horizon == held
