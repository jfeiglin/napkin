"""The rate of a step of SciPy's Radau, which the numerical methods share.

Each moving method (Sparse and MovingDeclared) drives a `scipy.integrate.Radau`
of the integration loop (`continuous/loop.py`) one step at a time. `radau_rate` gives the rate of
the solution of one step at a time of the step (`tests/engine/test_radau_helpers.py` checks it against
closed forms). The private parts of SciPy that the loop uses, such as a step taken again from its
start, are in `continuous/scipy_adapter.py`.
"""

from __future__ import annotations

import numpy as np


def radau_rate(dense, at):
    """The rate of change of the solution of one step of SciPy's Radau at a time of the step, or a row
    for each of an array of times. The solution is `y_old + Q @ (x, x², …)` with `x` the part of the
    step that has passed (`RadauDenseOutput` of scipy.integrate._ivp.radau), so its rate is
    `Q @ (1, 2x, …) / h`."""
    x = (np.asarray(at) - dense.t_old) / dense.h
    powers = np.arange(1, dense.order + 2) * x[..., None] ** np.arange(dense.order + 1)
    return each_product(dense.Q, powers) / dense.h


def each_product(matrix, vectors):
    """`matrix @ v` for each row v of `vectors`, bit for bit: a stack of products of one vector each. One
    product with a matrix of them all rounds the sums of a vector otherwise."""
    return np.matmul(matrix, vectors[..., None])[..., 0]
