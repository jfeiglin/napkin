"""A closed form of a segment moves no store that the segment holds on a bound.

A segment holds a store on a bound with a flag, and the network reads the flags at each time of the
segment: they give the rates that the record keeps. A closed form (`continuous/kernels.py`) gives the
levels of a whole segment in one piece. Where it moved a store that the segment held, the levels were
right and the flag was stale: the record read the rates of a sharing that held a store which had left
its bound. A chain of three compartments recorded a rate 74 times too large, with no failure, and a
chain of four stopped the run (`sharing_undetermined`).

The rule (`kernels._moves_held`): no closed form holds where it moves a held store. The integration
loop takes the segment, and ends it where the store leaves the band of its bound
(`StockFaces.armed`), so the next segment starts with the store free, and can be a closed form.

The models are chains of compartments, `c1 -> c2 -> ... -> out`. Only `c1` holds something at the
start, so each other store starts on its lower bound, and its inflow starts at zero: the segment of
the start holds it. The flow out of compartment `k` asks `rate_k * c_k`, so each recorded rate is
its coefficient times the recorded level of its source, at every time. For three compartments with
three different coefficients, the Bateman equations give each level.
"""

import math

import pytest

from napkin.engine import read
from napkin.engine.timeline import Plan, Run
from napkin.program.build import Builder, flow, formula, q, this, value
from napkin.program.config import Configuration, Request

HOURS = 240.0
TIMES = (0.5, 1.0, 30.0, 100.0, 239.0)
# Two values agree within a part in a million, or within the absolute tolerance of a store of scale 1
# (`Numerics.atol_factor`): a level that has just left zero is known no better than that.
NEAR = {'rel': 1e-6, 'abs': 1e-10}


def coefficients(n):
    """The coefficient of the flow out of each compartment, in 1/h: one of three values."""
    return [0.05 * (1 + k % 3) for k in range(1, n + 1)]


def chain(n):
    """(the program, the run, its record) of a chain of `n` compartments (see the module)."""
    rates = coefficients(n)
    parts = [value('c1', '', 1, lower=0, scale=1)]
    parts += [value(f'c{k}', '', 0, lower=0, scale=1) for k in range(2, n + 1)]
    parts.append(value('out', '', 0, lower=0, scale=1))
    for k, rate in enumerate(rates, start=1):
        source = getattr(this, f'c{k}')
        target = getattr(this, f'c{k + 1}') if k < n else this.out
        parts.append(flow(f'f{k}', source, target, request=formula(q(rate, '1/h') * source)))
    b = Builder({'h': {'time': 1}})
    b.entity('chain', *parts)
    program = b.finish()
    made = Run(Plan.of(program, Configuration(Request(HOURS))))
    return program, made, made.run()


def values(record, program, path):
    (reading,) = read(record, program, [path], list(TIMES))
    return reading.values


@pytest.mark.parametrize('n', [3, 4, 10])
def test_each_rate_of_a_chain_of_compartments_is_its_coefficient_times_its_source(n):
    program, made, record = chain(n)
    assert record.failure is None
    assert {connected.way for connected, _ in made.ways.sets.values()} == {'component'}
    for k, rate in enumerate(coefficients(n), start=1):
        levels = values(record, program, f'chain.c{k}')
        rates = values(record, program, f'chain.f{k}.actual_rate')
        assert rates == pytest.approx([rate * level for level in levels], **NEAR), f'f{k}'


def test_a_chain_of_three_compartments_is_its_exact_solution():
    """With the coefficients a, b and c of the three flows, from 1 in the first compartment:
    c1 = e^(-a t), c2 = a (e^(-a t) - e^(-b t)) / (b - a), and
    c3 = a b (e^(-a t) / ((b - a)(c - a)) + e^(-b t) / ((a - b)(c - b)) + e^(-c t) / ((a - c)(b - c)))."""
    a, b, c = coefficients(3)
    program, _, record = chain(3)
    assert record.failure is None
    e = math.exp
    first = [e(-a * t) for t in TIMES]
    second = [a * (e(-a * t) - e(-b * t)) / (b - a) for t in TIMES]
    third = [
        a
        * b
        * (
            e(-a * t) / ((b - a) * (c - a))
            + e(-b * t) / ((a - b) * (c - b))
            + e(-c * t) / ((a - c) * (b - c))
        )
        for t in TIMES
    ]
    assert values(record, program, 'chain.c1') == pytest.approx(first, **NEAR)
    assert values(record, program, 'chain.c2') == pytest.approx(second, **NEAR)
    assert values(record, program, 'chain.c3') == pytest.approx(third, **NEAR)
    assert values(record, program, 'chain.f1.actual_rate') == pytest.approx([a * x for x in first], **NEAR)
    assert values(record, program, 'chain.f2.actual_rate') == pytest.approx([b * x for x in second], **NEAR)
    assert values(record, program, 'chain.f3.actual_rate') == pytest.approx([c * x for x in third], **NEAR)
    # What leaves the chain is what the first compartment had, less what the compartments hold.
    out = values(record, program, 'chain.out')
    assert out == pytest.approx([1 - x - y - z for x, y, z in zip(first, second, third)], **NEAR)
