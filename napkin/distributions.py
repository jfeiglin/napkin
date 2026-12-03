"""Distributions of uncertain values: the families, and the quantile function that turns a uniform
number into a value (docs/language/values-and-types.md, "Distributions and draws").

The arguments of a family are numbers in the unit of the value, except the dimensionless ones: the
geometric standard deviation `gsd`, and the probabilities of a categorical. Every distribution has a
bounded support, so a normal and a lognormal need `min` and `max`. A draw is the family's quantile of
a uniform number in the open interval (0, 1): the same uniform number gives the same draw, and a
larger one never gives a smaller draw.

Every function takes numbers or NumPy arrays, which broadcast: the arguments of a distribution that
reads other values differ from one sample to the next.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import special


@dataclass(frozen=True)
class Family:
    """A family of distributions: its parameters in their positional order, those that are plain
    numbers, those that can be left out, and the type of the values that it gives."""

    name: str
    parameters: tuple
    dimensionless: frozenset = frozenset()
    kind: str = 'number'  # 'number' or 'names' (categorical)


FAMILIES = {
    'uniform': Family('uniform', ('min', 'max')),
    'triangular': Family('triangular', ('min', 'mode', 'max')),
    'pert': Family('pert', ('min', 'mode', 'max')),
    'loguniform': Family('loguniform', ('min', 'max')),
    'normal': Family('normal', ('mean', 'sd', 'min', 'max')),
    'lognormal': Family('lognormal', ('median', 'gsd', 'min', 'max'), frozenset({'gsd'})),
    # The parameters of a categorical are the names of its values, each with its probability.
    'categorical': Family('categorical', (), frozenset(), 'names'),
}
# The weight of the mode of a PERT distribution (beta-PERT).
PERT_WEIGHT = 4


def _log_bounds(a):
    scale = np.log(a['gsd'])
    centre = np.log(a['median'])
    return (np.log(a['min']) - centre) / scale, (np.log(a['max']) - centre) / scale


def _standard_normal(alpha, beta, u):
    """The u-quantile of a standard normal truncated to [alpha, beta]. Each quantile comes from the
    tail that holds less probability, so that a bound far in the upper tail keeps its precision."""
    lower_alpha, lower_beta = special.ndtr(alpha), special.ndtr(beta)
    upper_alpha, upper_beta = special.ndtr(-alpha), special.ndtr(-beta)
    # 1 - u is exact for u from 1/2 to 1, so the upper form has no cancellation near u = 1.
    lower = lower_alpha + u * (lower_beta - lower_alpha)
    upper = upper_beta + (1 - u) * (upper_alpha - upper_beta)
    with np.errstate(invalid='ignore', divide='ignore'):
        z = np.where(lower < 0.5, special.ndtri(lower), -special.ndtri(upper))
    return np.clip(z, alpha, beta)


def quantile(family, args, u):
    """The u-quantile of a distribution, for u in (0, 1): a number (a float array), or the index of a
    value in the order of `args` (categorical)."""
    u = np.asarray(u, dtype=float)
    a = {name: np.asarray(value, dtype=float) for name, value in args.items()}
    if family == 'uniform':
        return np.clip(a['min'] + u * (a['max'] - a['min']), a['min'], a['max'])
    if family == 'triangular':
        low, mode, high = a['min'], a['mode'], a['max']
        width = high - low
        split = (mode - low) / width
        left = low + np.sqrt(u * width * (mode - low))
        right = high - np.sqrt((1 - u) * width * (high - mode))
        return np.clip(np.where(u < split, left, right), low, high)
    if family == 'pert':
        low, mode, high = a['min'], a['mode'], a['max']
        width = high - low
        alpha = 1 + PERT_WEIGHT * (mode - low) / width
        beta = 1 + PERT_WEIGHT * (high - mode) / width
        return np.clip(low + width * special.betaincinv(alpha, beta, u), low, high)
    if family == 'loguniform':
        low, high = np.log(a['min']), np.log(a['max'])
        return np.clip(np.exp(low + u * (high - low)), a['min'], a['max'])
    if family == 'normal':
        alpha, beta = (a['min'] - a['mean']) / a['sd'], (a['max'] - a['mean']) / a['sd']
        return np.clip(a['mean'] + a['sd'] * _standard_normal(alpha, beta, u), a['min'], a['max'])
    if family == 'lognormal':
        alpha, beta = _log_bounds(a)
        z = _standard_normal(alpha, beta, u)
        return np.clip(np.exp(np.log(a['median']) + np.log(a['gsd']) * z), a['min'], a['max'])
    if family == 'categorical':
        names = list(a)
        cumulative = np.cumsum([a[name] for name in names], axis=0)
        cumulative = cumulative / cumulative[-1]
        index = np.zeros(np.broadcast(u, cumulative[0]).shape, dtype=int)
        for edge in cumulative[:-1]:
            index = index + (u > edge)
        return index
    raise ValueError(f'unknown family {family!r}')
