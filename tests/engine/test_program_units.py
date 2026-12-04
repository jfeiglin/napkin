"""The linear programs of local sharing are in the units of their own terms (`selection.select`).

HiGHS refuses a program with a coefficient of 1e15 or more, and linprog then reports it as a program
with no answer; it drops a coefficient of 1e-9 or less without a word; and it holds each row only to
an absolute tolerance. Local sharing writes each unknown in its own unit, each hard row over its
largest term and each claim in served fractions, so that a coefficient is its term's share of its row,
and a claim of 1e-9 or less of the rows that it meets keeps its target instead of a fair share
(`selection._units`, `selection.select`). The programs used to read each rate in units of
the part's largest request, so a small claim beside large flows, or a small term in a row of large
ones, came near either end:

- a claim of 1e-20 L/h in a part of 1 L/h had a coefficient of 1e20, and the run stopped with "the
  hard rows and the levels before it have no answer"; one of about 1e-12 of its store gave HiGHS a
  program that it could not answer, or a noise that made no progress. A half-life outflow from a store
  that holds dust asks such amounts, and the cyber prototype stopped at them. HiGHS cannot read a
  claim's served fraction below its own precision, 1e-9 of what the claim meets (it answers "unknown"
  between about 1e-14 and 1e-11 of the store), so a claim of 1e-9 or less of its store is none now: it
  gets what the others leave, within 1e-9 of the store (docs/design/decisions.md, change 35);
- a flow with legs that pays 1e5 a hour and takes a rare item at 1e-4 a hour from a store that it
  shares had a term of 5e-10 in the store's row, which HiGHS dropped: the flow paid for all that it
  asked, where it can have three quarters of it, without a word;
- each end of HiGHS's range that a program still reaches stops the run by name (`selection._check`).

The models take the general solver (`selection.select`) where the closed forms of local sharing would
take them, as `test_bound_release.py` does.
"""

from __future__ import annotations

import math

import numpy as np
import pytest
import scipy.sparse as sp

from napkin.engine import read
from napkin.engine.continuous import highs
from napkin.engine.failures import SimulationError
from napkin.engine.numerics import SUM_ROUNDOFF
from napkin.engine.solve.scaled import dropped
from napkin.engine.timeline import Plan, Run, network, selection
from napkin.program.build import SINK, SOURCE, Builder, call, flow, formula, legs, q, t, this, value
from napkin.program.config import Configuration, Request
from napkin.program.record import Key
from tests.reference.from_program import run_of, values_at

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}


def general(monkeypatch):
    """Every coupled part to the general solver."""
    monkeypatch.setattr(network.Instant, '_groups', lambda self, part: None)


# ---- a claim far below the store that it shares (too big a coefficient, and noise) ---------------


def shelf(patching):
    """An empty shelf that `make` (a served fraction) fills at 1 L/h and `use` (a served fraction)
    drains at up to 2 L/h, beside a patching outflow that asks `patching` L/h: what leaves must
    arrive. `make` fills it first; `use` and the patching share what arrives at one served fraction,
    1 / (2 + patching)."""
    rows = selection.Rows(3)
    rows.at_least([1.0, -2.0, -1.0], 0.0)
    eye = np.eye(3)
    tiers = [[(eye[0], 1.0)], [(eye[1], 1.0), (eye[2], patching)]]
    return rows, np.zeros(3), [1.0, 1.0, math.inf], tiers, [], [1.0, 1.0, patching]


def test_a_claim_at_every_scale_below_its_store_has_its_share_or_what_the_others_leave():
    """From 1 L/h down to 1e-40 L/h (161 requests), every program has an answer, the selection
    order's: a claim above 1e-9 of the shelf's 2 L/h has its fair share, and one of 1e-9 or less is
    none and has what the others leave, here nothing, within 1e-9 of the shelf. The programs used to
    stop for 114 of the requests, from 2e-12 L/h down."""
    for patching in np.geomspace(1.0, 1e-40, 161):
        found = selection.select(*shelf(patching))
        level = 1 / (2 + patching)
        assert found[0] == 1.0, patching
        if patching / 2 > highs.SMALLEST:
            assert found[1:] == pytest.approx([level, patching * level], rel=1e-12, abs=1e-14), patching
        else:
            assert found[1:] == pytest.approx([level, patching * level], rel=0, abs=2 * highs.SMALLEST), (
                patching
            )


def effects(patching):
    """The part at which the cyber prototype stopped (`prototypes/cyber_workforce_sketch`, 2026-11-30,
    rounded): its effects on the shelf are made by production (the second unknown, a served fraction)
    and taken by preparation and use, beside their patching; the operations that use makes are taken by
    assessment. Production fills the shelf first."""
    rows = selection.Rows(5)
    rows.at_most([1.0, -6.232e-3, 1.51e-5, 7.256e-3, 0.0], 0.0)
    rows.at_most([0.0, 0.0, 0.0, -1.451e-3, 2.144e-3], 0.0)
    eye = np.eye(5)
    tiers = [[(eye[1], 1.0)], [(eye[0], patching), (eye[2], 1.0), (eye[3], 1.0), (eye[4], 1.0)]]
    return rows, np.zeros(5), [math.inf, 1, 1, 1, 1], tiers, [], [patching, 1, 1, 1, 1]


@pytest.mark.parametrize('patching', [5.895e-13, 4.412e-20, 1e-11, 1e-9])
def test_the_part_at_which_the_cyber_prototype_stopped_has_its_answer(patching):
    """Patching asked 5.9e-13 (fair sharing made no progress) and 4.4e-20 (a coefficient of 5e21, which
    HiGHS refused). Preparation, assessment and patching share the shelf at one level, about 0.58,
    and use takes what assessment's level needs of it (assessment can have 1.451 / 2.144 of use).
    Patching of 1e-9 or less of the shelf's largest flow (7.256e-3) is no claim and gets what the
    others leave, within 1e-9 of that flow; above it, it has its share to the shelf's roundoff."""
    found = selection.select(*effects(patching))
    ratio = 2.144e-3 / 1.451e-3
    level = 6.232e-3 / (patching + 1.51e-5 + 7.256e-3 * ratio)
    assert found[1] == 1.0
    assert found[2:] == pytest.approx([level, level * ratio, level], rel=1e-9)
    claim = patching / 7.256e-3 > highs.SMALLEST
    assert abs(found[0] - patching * level) <= (SUM_ROUNDOFF if claim else highs.SMALLEST) * 7.256e-3


def test_a_half_life_outflow_beside_an_empty_shelf_runs_through_every_scale(monkeypatch):
    """The shelf of `shelf` in a run: patching asks 1 L/h times e^(-t / 0.015 h), down to 1e-21 L/h
    and less, past where its coefficient used to reach 1e15 (2e-15 L/h). The run ends, and `use` has its
    fair share at each time; it stopped at 0.38 h, where patching asked about 1e-11 L/h and HiGHS gave
    no answer for its claim."""
    constant, hours = 0.015, 0.75
    general(monkeypatch)
    b = Builder(UNITS)
    b.entity(
        'shop',
        value('shelf', 'L', 0, lower=0),
        value('hours', 'L', 0),
        legs(
            'make',
            flow('produce', SOURCE, this.shelf, request=q(1, 'L/h')),
            flow('book', SOURCE, this.hours, request=q(1, 'L/h')),
        ),
        legs(
            'use',
            flow('take', this.shelf, SINK, request=q(2, 'L/h')),
            flow('book', SOURCE, this.hours, request=q(3, 'L/h')),
        ),
        flow(
            'patching', this.shelf, SINK, request=formula(q(1, 'L/h') * call('exp', -(t / q(constant, 'h'))))
        ),
    )
    program = b.finish()
    record = Run(Plan.of(program, Configuration(Request(hours)))).run()
    assert record.failure is None, record.failure.detail('message')
    times = [0.0, 0.1, 0.25, 0.5, hours]
    (served,) = read(record, program, [Key('shop', ('use', 'served_fraction'))], times)
    for at, found in zip(times, served.values, strict=True):
        assert found == pytest.approx(1 / (2 + math.exp(-at / constant)), rel=1e-6), at


# ---- a small term in a row of large ones (a dropped coefficient) -------------------------------------


def shop():
    """An empty pot of a rare item that a rigid supply fills at 1.5e-4 L/h, and two that take from it:
    `use` asks 1e-4 L/h, and `buy`, a flow with legs, takes 1e-4 L/h and pays 2e5 L/h out of a large
    budget. Both share the pot at 0.75: buy pays 1.5e5 L/h."""
    b = Builder(UNITS)
    b.entity(
        'shop',
        value('budget', 'L', 1e9, lower=0),
        value('items', 'L', 0, lower=0),
        flow('supply', SOURCE, this.items, request=q(1.5e-4, 'L/h'), capacity=q(1.5e-4, 'L/h')),
        flow('use', this.items, SINK, request=q(1e-4, 'L/h')),
        legs(
            'buy',
            flow('pay', this.budget, SINK, request=q(2e5, 'L/h')),
            flow('take', this.items, SINK, request=q(1e-4, 'L/h')),
        ),
    )
    return b.finish()


def test_a_flow_that_moves_dollars_and_a_rare_item_shares_the_items_as_the_oracle_does(monkeypatch):
    """The programs used to read the rates in units of 2e5 L/h, so buy's term in the pot's row was 5e-10,
    which HiGHS dropped: buy paid 199,999.99995 L/h and use had 5e-5 L/h, and the run went on."""
    general(monkeypatch)
    program = shop()
    configuration = Configuration(Request(2.0))
    record = Run(Plan.of(program, configuration)).run()
    assert record.failure is None, record.failure.detail('message')
    keys = [
        Key('shop', ('buy', 'served_fraction')),
        Key('shop', ('buy', 'pay', 'actual_rate')),
        Key('shop', ('buy', 'take', 'actual_rate')),
        Key('shop', ('use', 'actual_rate')),
        Key('shop', ('budget',)),
    ]
    times = [0, 1, 2]
    oracle, failed = run_of(program, configuration)
    assert failed is None
    exact = values_at(oracle, program, keys, times)
    assert [float(v) for v in exact[keys[0]]] == [0.75, 0.75, 0.75]
    for key, row in zip(keys, read(record, program, keys, list(map(float, times))), strict=True):
        for at, number, expected in zip(times, row.values, exact[key], strict=True):
            assert number == pytest.approx(float(expected), rel=1e-7, abs=1e-7), (str(key), at)


# ---- the guard of each end ----------------------------------------------------------------------------


def test_highs_reads_a_coefficient_out_of_its_range_wrongly():
    """Why the guard: the most y in [0, 1e12] with c * y <= 1. At c = 1e15 HiGHS refuses the program,
    which has an answer, and linprog reports it as one with none (status 2). At c = 1e-9 or less HiGHS
    drops the term and gives 1e12, where y can be 1 / c; just above 1e-9 it keeps it."""
    found = highs.solve([-1.0], [[1e15]], [1.0], None, None, [(0.0, 1e12)])
    assert not found.success and found.status == 2
    for c in (1e-9, 1e-10):
        assert highs.solve([-1.0], [[c]], [1.0], None, None, [(0.0, 1e12)]).x[0] == 1e12
    assert highs.solve([-1.0], [[1.001e-9]], [1.0], None, None, [(0.0, 1e12)]).x[0] == pytest.approx(
        1 / 1.001e-9
    )
    assert (highs.LARGEST, highs.SMALLEST) == (1e15, 1e-9)


def test_a_program_out_of_highs_range_stops_the_run_by_name():
    """A coefficient that HiGHS refuses, or one that it drops while its term is more than the roundoff
    of its row (32 eps of its largest term; a row whose terms it all drops is lost): `selection._check`
    stops the run and names it. A term that it drops within the roundoff of its row is nothing that
    any float tells from zero, and the programs of local sharing reach neither end of the range
    (`select`)."""
    with pytest.raises(SimulationError, match=r'a coefficient of 1e\+15, which HiGHS refuses'):
        selection._check(np.array([[1e15, 1.0]]))
    with pytest.raises(SimulationError, match='a term of 1e-10 of its row, which HiGHS drops'):
        selection._check(np.array([[1.0, 1e-10]]))
    with pytest.raises(SimulationError, match='a term of 1 of its row, which HiGHS drops'):
        selection._check(np.array([[1e-10, 1e-10], [1.0, 1.0]]))
    selection._check(np.array([[1.0, 1e-16], [0.0, 0.0]]))
    selection._check(np.array([[1e14, 1e-9 * 1.001]]))


@pytest.mark.parametrize('leg', [1e-10, 1e-12])
def test_a_term_that_no_unit_keeps_in_highs_range_stops_the_run_by_name(leg):
    """An inflow of at most 1 L/h, a use that asks 100 L/h and a served fraction whose leg asks `leg`
    L/h share an empty store: the fraction can have 1 / (100 + leg). Its term in the store's row is
    `leg` / 100 of the use's, which HiGHS drops in any unit of the fraction (its bounds are [0, 1]),
    and the answer would then serve it in full (as the programs did): the run stops by name. A leg of
    1e-6 is shared."""
    rows = selection.Rows(3)
    rows.at_least([1.0, -1.0, -leg], 0.0)
    eye = np.eye(3)
    tiers = [[(eye[0], 1.0)], [(eye[1], 100.0), (eye[2], 1.0)]]
    with pytest.raises(SimulationError, match='which HiGHS drops'):
        selection.select(rows, np.zeros(3), [1.0, math.inf, 1.0], tiers, [], [1.0, 100.0, 1.0])
    rows = selection.Rows(3)
    rows.at_least([1.0, -1.0, -1e-6], 0.0)
    found = selection.select(rows, np.zeros(3), [1.0, math.inf, 1.0], tiers, [], [1.0, 100.0, 1.0])
    assert found[1:] == pytest.approx([100 / (100 + 1e-6), 1 / (100 + 1e-6)], rel=1e-9)


def items(leg):
    """An empty store of items that a rigid supply fills at 1 L/h, a use that asks 100 L/h of it, and
    `buy`, a flow with legs that pays 1 L/h and takes `leg` L/h of the items: use and buy share the
    items at one level, 1 / (100 + leg)."""
    b = Builder(UNITS)
    b.entity(
        'shop',
        value('items', 'L', 0, lower=0),
        value('paid', 'L', 0),
        flow('supply', SOURCE, this.items, request=q(1, 'L/h'), capacity=q(1, 'L/h')),
        flow('use', this.items, SINK, request=q(100, 'L/h')),
        legs(
            'buy',
            flow('pay', SOURCE, this.paid, request=q(1, 'L/h')),
            flow('take', this.items, SINK, request=q(leg, 'L/h')),
        ),
    )
    return b.finish()


def test_a_term_that_highs_drops_is_its_share_of_its_row():
    """A working matrix of the solve library holds each row over its largest coefficient, so a
    coefficient that HiGHS drops (1e-9 or less, `test_highs_reads_a_coefficient_out_of_its_range_wrongly`)
    is its share of its row; within the roundoff of the row it is nothing that a float tells from zero
    (`solve.scaled.dropped`)."""
    assert dropped(sp.csr_array([[1.0, 1e-10], [1.0, 1.0]])) == 1e-10
    assert dropped(sp.csr_array([[1.0, -1e-9, 3e-10]])) == 1e-9
    assert dropped(sp.csr_array([[1.0, 1.001e-9]])) == 0
    assert dropped(sp.csr_array([[1.0, 1e-16]])) == 0


@pytest.mark.parametrize('leg', [1e-10, 1e-12])
def test_a_term_that_highs_drops_from_a_program_of_local_sharing_stops_the_run_by_name(leg, monkeypatch):
    """Buy's term in the items' row is `leg` of the supply's (its fraction is in [0, 1], the rates in
    L/h), which HiGHS drops: the answer would serve buy in full, and pay 1 L/h, where it can have 1%.
    The run stops by name (`solve.scaled.dropped`)."""
    general(monkeypatch)
    record = Run(Plan.of(items(leg), Configuration(Request(1)))).run()
    assert record.failure.detail('kind') == 'sharing_scale'
    assert f'a term of {leg:g} of its row, which HiGHS drops' in record.failure.detail('message')


@pytest.mark.parametrize(
    'leg',
    [
        1e-6,
        1e-4,
        *[
            pytest.param(
                leg,
                marks=pytest.mark.xfail(
                    strict=True,
                    reason='the solve library holds a row to its tolerance, 1e-7 of its largest '
                    'coefficient, and a term below it does not hold its claim at the level of the row: '
                    'buy is served 1.0 at 2e-9 and 0.0122 at 1e-7',
                ),
            )
            for leg in (2e-9, 1e-7)
        ],
    ],
)
def test_a_small_term_holds_its_claim_at_the_level_of_its_row(leg, monkeypatch):
    """Buy, whose leg takes `leg` L/h of the items, shares them with use at 1 / (100 + leg)."""
    general(monkeypatch)
    program = items(leg)
    record = Run(Plan.of(program, Configuration(Request(1)))).run()
    assert record.failure is None, record.failure.detail('message')
    (buy,) = read(record, program, [Key('shop', ('buy', 'served_fraction'))], [0.5])
    assert buy.values[0] == pytest.approx(1 / (100 + leg), rel=1e-9)
