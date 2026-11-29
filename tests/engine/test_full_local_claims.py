"""Fully feasible requests can be many orders of magnitude apart in one sharing problem."""

import numpy as np
import pytest

from napkin.engine.continuous import highs
from napkin.engine.timeline.selection import Rows, select


def test_extremely_different_requests_retain_their_amounts_when_all_can_be_served():
    tiny = 1e-38
    rows = Rows(3)
    rows.equal_to([0, 1, -1], 0)
    rows.with_parts([0, 0, 0], [(1, 1.0), (2, -1.0)], tiny)
    observations = []
    result = select(
        rows,
        [0, 0, 0],
        [1, tiny, tiny],
        [[([1, 0, 0], 1)], [([0, 1, 0], tiny)]],
        [],
        [1, tiny, tiny],
        measure=lambda raw, published: observations.append((raw.tolist(), published.tolist())),
    )
    assert result.tolist() == [1, tiny, tiny]
    assert observations == [([1, tiny, tiny], [1, tiny, tiny])]


@pytest.mark.parametrize('rule', ['upper', 'equality', 'positive part', 'bound', 'claim', 'preference'])
def test_conflicting_rows_claims_and_priorities_keep_the_general_solution(rule):
    rows = Rows(2)
    limits = [3, 3]
    tiers = [[([1, 0], 1), ([0, 1], 1)]]
    prefs = []
    expected = [1.0, 1.0]
    if rule == 'upper':
        rows.at_most([1, 1], 1)
        expected = [0.5, 0.5]
    elif rule == 'equality':
        rows.equal_to([1, -1], 1)
        expected = [2, 1]
    elif rule == 'positive part':
        rows.with_parts([0, 0], [(0, 1.0), (1, 1.0)], 1)
        expected = [0.5, 0.5]
    elif rule == 'bound':
        limits = [0.5, 3]
        expected = [0.5, 1]
    elif rule == 'claim':
        tiers = [[([1, 0], 2)]]
        expected = [2, 1]
    else:
        rows.at_most([1, 1], 2)
        tiers = [[([1, 1], 2)]]
        prefs = [([1, 0], 2)]
        expected = [2, 0]
    assert np.asarray(select(rows, [0, 0], limits, tiers, prefs, [1, 1])) == pytest.approx(expected)


@pytest.mark.parametrize('form', ['served in full', 'held at a level'])
def test_a_level_that_highs_gives_within_its_tolerance_takes_what_the_hard_rows_allow(form, monkeypatch):
    """HiGHS holds each row and bound only to its tolerance, so it can answer a program as if they lay
    that much farther out. An empty store's inflow can carry 0.0019999998 L/h (or 0.0029999997 L/h)
    and asks less, and its outflows ask 0.002 L/h each: HiGHS can then give the outflow 100% where the
    inflow allows 99.99999% (or both outflows a level above what they can share). The outflows take
    all that the inflow can carry, and the run does not stop."""
    solve, tolerance = highs.solve, highs.FEASIBILITY

    def loose(c, a_ub, b_ub, a_eq, b_eq, bounds):
        a_ub = np.asarray(a_ub, dtype=float).reshape(-1, len(c))
        b_ub = np.asarray(b_ub, dtype=float) + tolerance
        if a_eq is not None:
            a_eq, b_eq = np.asarray(a_eq, dtype=float), np.asarray(b_eq, dtype=float)
            a_ub, b_ub = (
                np.vstack([a_ub, a_eq, -a_eq]),
                np.concatenate([b_ub, b_eq + tolerance, tolerance - b_eq]),
            )
        return solve(c, a_ub, b_ub, None, None, [(lo - tolerance, hi + tolerance) for lo, hi in bounds])

    monkeypatch.setattr(highs, 'solve', loose)
    if form == 'served in full':
        carried, outflows = 0.0019999998, 1
    else:
        carried, outflows = 0.0029999997, 2
    n = 1 + outflows
    rows = Rows(n)
    rows.at_least([1.0] + [-1.0] * outflows, 0.0)  # what leaves the empty store must arrive
    claims = [(np.eye(n)[1 + k], 0.002) for k in range(outflows)]
    found = select(
        rows,
        np.zeros(n),
        [carried] + [np.inf] * outflows,
        [claims],
        [],
        [0.001] + [0.002] * outflows,
        np.full(n, 0.002),
    )
    assert found[0] == carried
    assert found[1:] == pytest.approx([carried / outflows] * outflows, rel=1e-12)
