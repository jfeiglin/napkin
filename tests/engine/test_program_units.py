"""The linear programs of local sharing in the working units of the solve library (`solve/scaled.py`).

HiGHS refuses a program with a coefficient of 1e15 or more, and linprog then reports it as a program
with no answer; it drops a coefficient of 1e-9 or less without a word; and it holds each row only to
an absolute tolerance. The library holds each row over its largest coefficient, each rate in its own
unit and each served fraction in [0, 1], and each claim in served fractions (docs/design/decisions.md,
change 44). The programs of local sharing used to read each rate in units of the part's largest
request, so a small claim beside large flows, or a small term in a row of large ones, came near
either end (change 35):

- a claim of 1e-20 L/h in a part of 1 L/h had a coefficient of 1e20, and the run stopped with "the
  hard rows and the levels before it have no answer"; one of about 1e-12 of its store gave HiGHS a
  program that it could not answer, or a noise that made no progress. A half-life outflow from a store
  that holds dust asks such amounts, and the cyber prototype stopped at them. HiGHS cannot read a
  claim's served fraction below its own precision, 1e-9 of what the claim meets (it answers "unknown"
  between about 1e-14 and 1e-11 of the store), so change 35 made a claim of 1e-9 or less of its store
  none: it got what the others left, within 1e-9 of the store;
- a flow with legs that pays 1e5 a hour and takes a rare item at 1e-4 a hour from a store that it
  shares had a term of 5e-10 in the store's row, which HiGHS dropped: the flow paid for all that it
  asked, where it can have three quarters of it, without a word;
- a term that HiGHS drops from a program stops the run by name (`solve.scaled.dropped`); one above
  that and below its tolerance on the row is a known limit (change 44).

The models take the general solver (`network.Instant._general`) where the closed forms of local
sharing would take them, as `test_bound_release.py` does.
"""

from __future__ import annotations

import math

import numpy as np
import pytest
import scipy.sparse as sp

from napkin.engine import read
from napkin.engine.solve import highs
from napkin.engine.solve.failures import SolveFailure
from napkin.engine.solve.kept import Kept
from napkin.engine.solve.scaled import dropped
from napkin.engine.timeline import Plan, Run, network
from napkin.program.build import SINK, SOURCE, Builder, call, flow, formula, legs, q, t, this, value
from napkin.program.config import Configuration, Request
from napkin.program.record import Key
from tests.reference.from_program import run_of, values_at

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}


def general(monkeypatch):
    """Every coupled part to the general solver."""
    monkeypatch.setattr(network.Instant, '_groups', lambda self, part: None)


# ---- a claim far below the store that it shares (too big a coefficient, and noise) ---------------


def test_a_half_life_outflow_beside_an_empty_shelf_runs_through_every_scale(monkeypatch):
    """An empty shelf that `make` (a served fraction) fills at 1 L/h and `use` (a served fraction)
    drains at up to 2 L/h, beside a patching outflow that asks 1 L/h times e^(-t / 0.015 h), down to
    1e-21 L/h and less, past where its coefficient used to reach 1e15 (2e-15 L/h): `make` fills it
    first, and `use` and patching share what arrives at one served fraction, 1 / (2 + patching). The
    run ends, and `use` has its fair share at each time; it stopped at 0.38 h, where patching asked
    about 1e-11 L/h and HiGHS gave no answer for its claim."""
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


def most(c):
    """The instance of HiGHS, as the solve library makes one, of the most y in [0, 1e12] with c * y <= 1."""
    made = Kept(sp.csr_array([[c]]), np.array([-math.inf]), np.array([1.0]), np.zeros(1), np.array([1e12]))
    made.set_cost(np.array([-1.0]))
    return made


def test_highs_reads_a_coefficient_out_of_its_range_wrongly():
    """Why the guard: the most y in [0, 1e12] with c * y <= 1. At c = 1e15 HiGHS refuses the program,
    which has an answer. At c = 1e-9 or less HiGHS drops the term and gives 1e12, where y can be 1 / c
    (the instance finds that its numbers miss the row); just above 1e-9 it keeps it."""
    with pytest.raises(SolveFailure, match='HiGHS refused the program'):
        most(1e15)
    for c in (1e-9, 1e-10):
        found = most(c).run()
        assert found.x[0] == 1e12 and not found.answered
    found = most(1.001e-9).run()
    assert found.answered and found.x[0] == pytest.approx(1 / 1.001e-9)
    assert highs.SMALLEST == 1e-9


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
                    reason='a claim whose dual is FAIR_DUAL (1e-9) or less is not held at its level '
                    '(change 45): buy, whose dual is its share of the row, is served 1.0 at 2e-9 and at '
                    '1e-7, and use gets less than its share by what buy takes more',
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
