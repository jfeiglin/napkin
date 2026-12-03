"""Fully feasible requests can be many orders of magnitude apart in one sharing problem, and a level
that HiGHS finds within its tolerance takes what the hard rows allow."""

import numpy as np
import pytest

from napkin.engine import read, run
from napkin.engine.continuous import highs
from napkin.engine.numerics import HIGHS_FEASIBILITY
from napkin.engine.timeline import selection
from napkin.engine.timeline.selection import Rows, select
from napkin.program.build import SOURCE, Builder, flow, formula, legs, q, t, this, value
from napkin.program.config import Configuration, Request
from napkin.program.record import Key

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}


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
    solve, tolerance = highs.solve, HIGHS_FEASIBILITY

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
    )
    assert found[0] == carried
    assert found[1:] == pytest.approx([carried / outflows] * outflows, rel=1e-12)


def holds(rows, x):
    """Whether x, a served fraction for each unknown, holds each hard row of `rows` and each bound of
    [0, 1] as local sharing holds a row at the end of rank 4 (`selection._holds`: to `SHARING_ROW` of
    the size of its terms, at targets of one)."""
    n = rows.n
    return selection._holds(rows, selection._plain(rows, np.zeros(n), np.ones(n)), x, np.ones(n))


def collection_and_processing(asked, start, slope, made, used):
    """Collection and processing are flows with legs. Collection's labor leg asks `asked` L/h within a
    capacity of `start + slope * t` L/h, and its work leg brings `made` L/h into an empty store.
    Processing's labor leg asks `asked` L/h, and its work leg takes `used` L/h out of that store,
    more than collection brings. So the store stays empty, and it couples the two served fractions:
    processing is served made / used of collection's fraction, which is min(1, capacity / asked)."""
    b = Builder(UNITS)
    process = b.entity(
        'process',
        value('waiting', 'L', 0, lower=0),
        value('hours', 'L', 0, lower=0),
        value('done', 'L', 0, lower=0),
        legs(
            'activity',
            flow('labor', SOURCE, this.hours, request=q(asked, 'L/h')),
            flow('completed', this.waiting, this.done, request=q(used, 'L/h')),
        ),
    )
    capacity = formula(q(start, 'L/h') + q(slope, 'L/h/h') * t)
    b.entity(
        'collect',
        value('hours', 'L', 0, lower=0),
        legs(
            'activity',
            flow('labor', SOURCE, this.hours, request=q(asked, 'L/h'), capacity=capacity),
            flow('completed', SOURCE, process.waiting, request=q(made, 'L/h')),
        ),
    )
    return b.finish()


def capped(asked, start, slope, horizon):
    """The integral of min(asked, start + slope * t) from 0 to `horizon`, which the line crosses once,
    at (asked - start) / slope."""
    crossing = (asked - start) / slope

    def line(a, b):
        return start * (b - a) + slope * (b * b - a * a) / 2

    if slope > 0:
        return line(0, crossing) + asked * (horizon - crossing)
    return asked * crossing + line(crossing, horizon)


@pytest.mark.parametrize(
    ('asked', 'start', 'slope', 'made', 'used', 'horizon'),
    [
        pytest.param(2, 0, 1, 1, 2, 4, id='rises at 2 h'),
        # Each run passes the crossing in about 10 s, at the sizes of the prototype in 40 s.
        pytest.param(
            146.1187214611872,
            0,
            1,
            0.0071587,
            0.0089732,
            300,
            id='rises at the sizes of the prototype',
            marks=pytest.mark.deep,
        ),
        pytest.param(3, 4, -1, 1, 2, 2, id='falls at 1 h', marks=pytest.mark.deep),
        pytest.param(2, 3.5, -0.5, 1, 2, 5, id='falls at 3 h', marks=pytest.mark.deep),
    ],
)
def test_a_leg_capacity_that_crosses_its_request_beside_an_empty_store(
    asked, start, slope, made, used, horizon
):
    """A leg's capacity crosses its request, and an empty store couples its flow with legs to a
    second one (the cyber workforce prototype stopped at the crossing with "the rows of fair sharing:
    the hard rows have no answer"). At the moment of the crossing the leg can carry 1 - 1e-8 of what
    it asks: HiGHS can serve collection in full there, and that level lies past the capacity, which
    a later program of fair sharing then finds. The run goes on, and its amounts are the integrals
    of the served fractions."""
    program = collection_and_processing(asked, start, slope, made, used)
    record = run(program, Configuration(Request(horizon)))
    assert record.failure is None, record.failure.detail('message')
    names = (('collect', 'hours'), ('process', 'hours'), ('process', 'done'), ('process', 'waiting'))
    found = [
        reading.values[0] for reading in read(record, program, [Key(e, (v,)) for e, v in names], [horizon])
    ]
    served = capped(asked, start, slope, horizon) / asked  # collection's served fraction, integrated
    expected = [asked * served, asked * made / used * served, made * served, 0.0]
    assert found == pytest.approx(expected, rel=1e-9, abs=1e-12)


def crossing(gap, asked, drains):
    """Collection's served fraction (the first unknown) can reach only 1 - `gap`: its labor leg asks
    `asked` and its capacity is that much smaller. It fills an empty store for each of `drains`,
    (made, used): that drain's fraction is at most made / used of collection's. Collection is the
    first tier, the drains the second."""
    n = 1 + len(drains)
    rows = Rows(n)
    for k, (made, used) in enumerate(drains):
        rows.at_least(made * np.eye(n)[0] - used * np.eye(n)[1 + k], 0.0)  # what leaves must arrive
    rows.at_most(asked * np.eye(n)[0], asked * (1 - gap))
    tiers = [[(np.eye(n)[0], 1.0)], [(np.eye(n)[1 + k], 1.0) for k in range(len(drains))]]
    return rows, tiers


@pytest.mark.parametrize('asked', [0.0045, 2.0, 146.1187214611872, 614.4276488511351])
@pytest.mark.parametrize('drains', [[(1.0, 2.0)], [(1.0, 2.0), (2.0, 1.0)]], ids=['one drain', 'two drains'])
def test_a_leg_capacity_just_below_its_request_serves_what_it_allows(asked, drains):
    """Collection can have 1 - gap of its labor, for gaps from 1e-10 to 1e-6, around HiGHS's
    tolerance (1e-7). Each drain asks more than collection brings (the first) or less (the second,
    served in full). HiGHS can give collection 100% where its capacity allows 1 - gap, and a later
    program then found no answer: the last program of fair sharing with one drain, the test of
    whether a drain can rise above its level with two. Each answer holds the hard rows, and it is
    collection at 1 - gap and each drain at min(1, made / used * (1 - gap)), as exactly as HiGHS
    finds a level."""
    for gap in np.geomspace(1e-10, 1e-6, 33):
        rows, tiers = crossing(gap, asked, drains)
        n = rows.n
        found = select(rows, np.zeros(n), np.ones(n), tiers, [], np.ones(n))
        expected = [1 - gap] + [min(1.0, made / used * (1 - gap)) for made, used in drains]
        assert holds(rows, found), gap
        assert found == pytest.approx(expected, rel=HIGHS_FEASIBILITY), gap


def chain(seed):
    """A part of flows with legs as local sharing writes it (`network.Instant._general`), drawn from
    `seed`: each unknown is a served fraction in [0, 1]. Each flow after the first drains an empty
    store that some flows before it fill, so what leaves the store must arrive. A leg can have all
    that it asks, or a share of it, but for a hair: from 1e-10 to 1e-6 of it, mostly less. Each
    flow's claim is a tier of its own, upstream first. An endpoint of two flows can ask for both, in
    a tier before them, and rank one of them first (a preferred route)."""
    rng = np.random.default_rng(seed)

    def gap():
        return float(10 ** rng.uniform(-10, -6)) * (1 if rng.random() < 0.9 else -1)

    n = int(rng.integers(2, 5))
    eye = np.eye(n)
    rows = Rows(n)
    for k in range(1, n):
        feeders = [i for i in range(k) if rng.random() < 0.6] or [k - 1]
        rows.at_least(
            sum(rng.uniform(0.1, 3.0) * eye[i] for i in feeders) - rng.uniform(0.1, 3.0) * eye[k], 0.0
        )
    for k in range(n):
        if rng.random() < 0.7:
            asked = float(10 ** rng.uniform(-3, 3))
            share = 1.0 if rng.random() < 0.6 else float(rng.uniform(0.2, 1.0))
            rows.at_most(asked * eye[k], asked * share * (1 - gap()))
    tiers, prefs = [[(eye[k], 1.0)] for k in range(n)], []
    if rng.random() < 0.3:
        first, second = sorted(rng.choice(n, 2, replace=False))
        wanted = 2.0 * (1 - gap())
        tiers.insert(0, [(eye[first] + eye[second], wanted)])
        prefs = [(eye[first], wanted)]
    return rows, tiers, prefs


@pytest.mark.parametrize(
    'first', [0, *[pytest.param(k, marks=pytest.mark.deep) for k in range(200, 4000, 200)]]
)
def test_every_part_that_rests_at_zero_rates_gets_rates_that_hold_its_hard_rows(first):
    """Zero rates hold every hard row of local sharing, so the selection order always has an answer.
    Each level of fair sharing and each preferred route's share comes from HiGHS, only to its
    tolerance, and a later program could find no answer with it as written: the next tier's level,
    the last program of fair sharing, a preferred route, or rank 4 from HiGHS's point (184 of the
    first 2,000 parts stopped). Each reads the levels moved out by the least part of that tolerance
    that gives an answer, and the answer holds the hard rows. 200 parts from each `first`."""
    for seed in range(first, first + 200):
        rows, tiers, prefs = chain(seed)
        n = rows.n
        found = select(rows, np.zeros(n), np.ones(n), tiers, prefs, np.ones(n))
        assert holds(rows, found), seed
