"""A problem in working units, in the order of its columns and rows.

A flow is in units of a power of two near its reference scale; another unknown enters the hard
constraints, the written ranks and fair sharing in its own units. The reference scales give the
metric of the distance step (`distance`), which holds them apart from these units. Each row and each
objective is then over a power of two near its largest term.

Each scale is a power of two (`power`), which rounds no number: each number of the working problem
is the author's times a power of two, and the exact numbers of a basis in working units are those of
the author's problem (`exact`, `kept.Kept._vertex`), which the answer keeps when it goes back to the
author's units (`Scaled.author`).
"""

from __future__ import annotations

import numpy as np
import scipy.sparse as sp

from ..numerics import SUM_ROUNDOFF
from . import highs
from .failures import NUMERICAL, SolveFailure
from .problem import OTHER


class Scaled:
    """The working form of an `Arrays` record (see the module text)."""

    def __init__(self, arrays):
        self.arrays = arrays
        self.n, self.m = arrays.n, arrays.m
        self.metric_scale = arrays.scale
        s = self.scale = np.where(arrays.kind == OTHER, 1.0, power(arrays.scale))
        self.lower, self.upper = arrays.lower / s, arrays.upper / s
        self.target = arrays.target / s
        self.kind = arrays.kind
        A = (arrays.A @ sp.diags_array(s)).tocsr() if arrays.m else sp.csr_array((0, arrays.n))
        self.row_scale = 1.0 / power(row_max(A))
        self.A = (sp.diags_array(self.row_scale) @ A).tocsr() if arrays.m else A
        self.A.sort_indices()
        self.row_lower = arrays.row_lower * self.row_scale
        self.row_upper = arrays.row_upper * self.row_scale
        # objective k in working units: its cost over a power of two near the largest of its terms
        self.costs = []
        for columns, values in arrays.objectives:
            cost = np.zeros(arrays.n)
            np.add.at(cost, columns, values * s[columns])
            self.costs.append(cost / power(np.abs(cost).max(initial=0.0)))
        # the served fraction of claim i is min(1, F_i . xi)
        self.request, self.tier = arrays.request, arrays.tier
        self.F = served_rows(arrays.F, self.request, s) if len(self.request) else sp.csr_array(arrays.F)
        self.F.sort_indices()

    def author(self, xi):
        """Working values in the units of the problem's author."""
        return xi * self.scale


def power(size):
    """The power of two at or below each size (one where a size is zero): a scale by it rounds no
    number."""
    size = np.asarray(size, dtype=float)
    return np.ldexp(1.0, np.frexp(np.where(size > 0, size, 1.0))[1] - 1)


def row_max(A):
    """The largest magnitude in each row of a CSR matrix (0 for an empty row)."""
    out = np.zeros(A.shape[0])
    if A.nnz:
        filled = np.diff(A.indptr) > 0
        out[filled] = np.maximum.reduceat(np.abs(A.data), A.indptr[:-1][filled])
    return out


def dropped(A):
    """The share of its row (over the row's largest coefficient) of the largest coefficient of a
    working matrix (`Scaled.A`) that HiGHS drops without a word (`highs.SMALLEST`, 1e-9, or less)
    while it is more than the roundoff of its row (`SUM_ROUNDOFF`), or zero. A program with one
    leaves that term out of its answer: a fraction whose leg asks 1e-10 of what its store's row moves
    is served in full where it can have 1%. A solve stops by name there (`solver.Solver.solve`,
    DROPPED), a declared solver's and local sharing's."""
    A = sp.csr_array(A)
    size = np.abs(A.data)
    share = size / np.repeat(row_max(A), np.diff(A.indptr))
    return float(share[(size <= highs.SMALLEST) & (share > SUM_ROUNDOFF)].max(initial=0.0))


def served_rows(F, request, scale=None):
    """The served fraction of each claim per unit of the unknowns (in working units, times `scale`):
    claim i's row of F over request_i. A request below `numerics.CLAIM_FLOOR` is no claim
    (`network.is_claim`), but a small normal request can still overflow on the way: (1 / request)
    times a coefficient, or times a large scale. Such rows are formed again in one step,
    F_i * scale / request_i. A row that is still not finite has a served fraction that no float holds:
    a named failure, never a dropped claim."""
    with np.errstate(over='ignore'):
        rows = sp.diags_array(1.0 / request) @ F
        if scale is not None:
            rows = rows @ sp.diags_array(scale)
    rows = sp.csr_array(rows)
    if np.isfinite(rows.data).all():
        return rows
    rows = sp.csr_array(F @ sp.diags_array(scale) if scale is not None else F, copy=True)
    with np.errstate(over='ignore'):
        rows.data = rows.data / np.repeat(request, np.diff(rows.indptr))
    bad = np.flatnonzero(~np.isfinite(rows.data))
    if len(bad):
        claim = int(np.searchsorted(rows.indptr, bad[0], side='right') - 1)
        raise SolveFailure(
            NUMERICAL,
            'served fractions',
            f'the request {float(request[claim]):g} of claim {claim} is too small for the scale of its '
            'unknowns: no float holds its served fraction',
        )
    return rows
