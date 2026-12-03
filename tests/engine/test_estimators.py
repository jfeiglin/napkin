"""The estimators of a study and their intervals (`napkin/engine/estimators.py`).

Each oracle is mathematics that the functions do not use: Student's t of a table, the binomial sum
written with whole numbers for the coverage of a quantile interval, and counts over many made-up
studies with fixed seeds, each with the margin that the binomial spread of such a count gives.
"""

import math
import statistics
from fractions import Fraction

import numpy as np
import pytest

from napkin.engine import estimators


def binomial_between(n, p, low, high):
    """P(low <= B <= high) for B binomial (n, p), with whole-number arithmetic."""
    p = Fraction(p).limit_denominator(10**6)
    return float(sum(math.comb(n, k) * p**k * (1 - p) ** (n - k) for k in range(low, high + 1)))


def test_the_mean_of_independent_samples_has_students_interval():
    values = [2.0, 4.0, 4.0, 5.0, 10.0]
    found = estimators.mean_interval(values, 0.95)
    se = statistics.stdev(values) / math.sqrt(5)
    assert found['mean'] == pytest.approx(5.0) and found['se'] == pytest.approx(se) and found['n'] == 5
    # Student's t for 4 degrees of freedom at 97.5%: 2.776445.
    assert found['high'] - found['mean'] == pytest.approx(2.776445 * se, rel=1e-6)
    assert found['mean'] - found['low'] == pytest.approx(found['high'] - found['mean'])
    with pytest.raises(ValueError):
        estimators.mean_interval([1.0])


@pytest.mark.parametrize(
    ('n', 'p', 'confidence'),
    [(20, 0.5, 0.9), (100, 0.5, 0.95), (100, 0.95, 0.95), (500, 0.05, 0.99), (59, 0.95, 0.9)],
)
def test_the_interval_of_a_quantile_has_the_coverage_that_the_binomial_sum_gives(n, p, confidence):
    """The quantile is between the values of the ranks l and u when the number of samples below it
    is from l to u - 1: the coverage is that binomial sum, which is at least the confidence. The
    interval is no wider than needed: with one rank less on either side the sum is too small."""
    values = np.random.default_rng(5).normal(size=n)
    found = estimators.quantile_interval(values, p, confidence)
    low, high = found['ranks']
    ordered = np.sort(values)
    assert found['low'] == ordered[low - 1] and found['high'] == ordered[high - 1] and 1 <= low < high <= n
    exact = binomial_between(n, p, low, high - 1)
    assert found['coverage'] == pytest.approx(exact, abs=1e-9) and exact >= confidence
    if high - low > 1:
        assert binomial_between(n, p, low + 1, high - 1) < confidence
        assert binomial_between(n, p, low, high - 2) < confidence


def test_a_study_with_too_few_samples_has_no_interval_of_a_quantile():
    """Between the least and the greatest of n samples the 95th percentile lies with the chance
    1 - 0.95^n - 0.05^n: 0.9 needs 45 samples."""
    values = np.random.default_rng(1).normal(size=44)
    assert 1 - 0.95**44 - 0.05**44 < 0.9 < 1 - 0.95**45 - 0.05**45
    assert estimators.quantile_interval(values, 0.95, 0.9) is None
    assert estimators.quantile_interval(np.append(values, 0.0), 0.95, 0.9) is not None
    with pytest.raises(ValueError):
        estimators.quantile_interval(values, 1.0)


def test_the_interval_of_a_quantile_holds_the_quantile_as_often_as_it_says():
    """4,000 studies of 200 exponential samples: the interval of the 90th percentile at 0.9 holds
    the true one, ln 10, in at least 90% of them, less three times the binomial spread of that
    count; and not in all of them, or the interval would say too little."""
    rng, hits, studies = np.random.default_rng(11), 0, 4000
    for _ in range(studies):
        found = estimators.quantile_interval(rng.exponential(size=200), 0.9, 0.9)
        hits += found['low'] <= math.log(10) <= found['high']
    spread = math.sqrt(0.9 * 0.1 / studies)
    assert 0.9 - 3 * spread <= hits / studies <= 0.97
