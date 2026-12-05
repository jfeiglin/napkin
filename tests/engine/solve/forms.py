"""A row, a positive part, a maximum and claims of a `Problem`, one at a time, as the tests write them.

`Problem` takes whole arrays (`rows`, `positive_parts`) and one objective or claim at a time
(`minimize`, `claim`), which is how the engine forms its problems. A test writes one row at a time,
with its terms as {column: coefficient}: these functions give the arrays.
"""

import numpy as np
import scipy.sparse as sp

from napkin.engine.solve.problem import INF


def _matrix(problem, terms, sparse=sp.coo_array):
    """The terms {column: coefficient} as one row of a sparse matrix over the columns of a problem. A
    column that the problem does not have widens the matrix, which the problem refuses."""
    columns = np.fromiter(terms.keys(), dtype=np.int64, count=len(terms))
    values = np.fromiter(terms.values(), dtype=float, count=len(terms))
    width = max([len(problem.keys), *(columns + 1).tolist()])
    return sparse((values, (np.zeros(len(columns), np.int64), columns)), shape=(1, width))


def row(problem, key, terms, lower=-INF, upper=INF):
    """The row `lower <= sum(coefficient * x[column]) <= upper`."""
    problem.rows([key], _matrix(problem, terms), [lower], [upper])


def equal(problem, key, terms, value):
    """The row `terms == value`."""
    row(problem, key, terms, value, value)


def at_most(problem, key, terms, value):
    """The row `terms <= value`."""
    row(problem, key, terms, -INF, value)


def at_least(problem, key, terms, value):
    """The row `terms >= value`."""
    row(problem, key, terms, value, INF)


def positive_part(problem, key, terms, constant=0.0, scale=None):
    """The positive part max(0, terms + constant) as an INTERNAL unknown keyed `key`; gives its column
    (`Problem.positive_parts`)."""
    matrix = _matrix(problem, terms, sp.csr_array)
    return int(problem.positive_parts([key], matrix, [constant], None if scale is None else [scale])[0])


def maximize(problem, terms):
    """The next ranked objective, maximized: {column: coefficient}, or a vector over the first
    columns."""
    if isinstance(terms, dict):
        problem.minimize({column: -value for column, value in terms.items()})
    else:
        problem.minimize(-np.asarray(terms, dtype=float))


def claims(problem, columns, requests, tiers=0):
    """Claims of one column each; gives their numbers, with -1 where a request is zero (no claim). A
    request or a tier can be one for all."""
    requests = np.broadcast_to(np.asarray(requests, dtype=float), (len(columns),))
    tiers = np.broadcast_to(np.asarray(tiers, dtype=np.int64), (len(columns),))
    made = [
        problem.claim({int(column): 1.0}, float(request), int(tier))
        for column, request, tier in zip(columns, requests, tiers)
    ]
    return np.array([-1 if number is None else number for number in made], dtype=np.int64)
