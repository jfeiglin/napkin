"""The estimators of a study, each with the interval that belongs to it (docs/engine/README.md, "Studies").

A study gives numbers that vary with its samples. Each function here gives one estimate with one
interval, and says in its text under which assumption the interval holds. The functions take plain
numbers and know nothing of a model: a study gives them its samples (`engine/expectations.py`).

- `mean_interval`: the mean of independent samples, with Student's interval.
- `quantile_interval`: an interval for a quantile from two order statistics, which holds for any
  continuous distribution and has at least the confidence that it says.
"""

from __future__ import annotations

import math

import numpy as np
from scipy import stats

# The confidence of an interval where the caller chooses none.
CONFIDENCE = 0.95


def mean_interval(values, confidence=CONFIDENCE):
    """{mean, se, low, high, n} of independent samples of one distribution. The interval is
    Student's: it has the confidence that it says when the mean of n samples is close to normal."""
    x = np.asarray(values, dtype=float)
    n = len(x)
    if n < 2:
        raise ValueError('an interval of a mean needs two samples or more')
    mean, se = float(x.mean()), float(x.std(ddof=1) / math.sqrt(n))
    half = float(stats.t.ppf(0.5 + confidence / 2, n - 1)) * se
    return {'mean': mean, 'se': se, 'low': mean - half, 'high': mean + half, 'n': n}


def quantile_interval(values, p, confidence=CONFIDENCE):
    """{low, high, ranks, coverage} for the quantile `p` (0 < p < 1) of the distribution of
    independent samples: two of the sorted values, of the ranks (l, u) from 1, such that the
    quantile is between them with at least `confidence`. It holds for every continuous
    distribution: the number of samples below the quantile is binomial (n, p), and the quantile is
    between the two values when that number is from l to u - 1. The ranks go out from n p by one
    rank at a time, on the side that adds more, until the coverage is enough. None when even the
    least and the greatest value do not give the confidence: the study has too few samples."""
    if not 0 < p < 1:
        raise ValueError('a quantile is between 0 and 1')
    x = np.sort(np.asarray(values, dtype=float))
    n = len(x)
    # The chance that at most k samples are below the quantile, for each k from 0 to n.
    at_most = stats.binom.cdf(np.arange(n + 1), n, p)

    def coverage(low, high):
        return float(at_most[high - 1] - at_most[low - 1])

    if n < 2 or coverage(1, n) < confidence:
        return None
    low = min(max(math.floor(n * p), 1), n - 1)
    high = low + 1
    while coverage(low, high) < confidence:
        down = coverage(low - 1, high) if low > 1 else -1.0
        up = coverage(low, high + 1) if high < n else -1.0
        if down >= up:
            low -= 1
        else:
            high += 1
    return {
        'low': float(x[low - 1]),
        'high': float(x[high - 1]),
        'ranks': (low, high),
        'coverage': coverage(low, high),
    }
