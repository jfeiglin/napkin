"""The rates that a record gives of flows at stores that start on their bounds.

A segment holds a store on a bound with a flag, and local sharing reads the flags at each time of the
segment: they give the rates that the record keeps. So a store that leaves its bound must leave it
in the flags too, or the record reads the rates of a sharing that still holds it.

- **Chains**, `c1 -> c2 -> ... -> out`. Only `c1` holds something at the start, so each other store
  starts on its lower bound, and its inflow starts at zero. The flow out of `c<k>` asks `rate_k * c_k`,
  so each recorded rate is its coefficient times the recorded level of its source, at every time (the
  levels themselves: `test_a_segment_whose_rates_hold_is_a_line.py`).
- **Held stores that pass a rate on.** A store stays on its bound while its flows cancel, and sharing
  gives its flows other rates than they ask: a pull that raises a capped inflow, a push that raises a
  capped outflow, and a pull that passes through two held stores. Or its flows ask the same, and each
  carries what it asks. Each rate and the level that it makes are worked by hand.
"""

import math

import pytest

from napkin.engine import read, run
from napkin.program.build import (
    SINK,
    SOURCE,
    Builder,
    endpoint,
    flow,
    formula,
    named,
    priority,
    q,
    this,
    value,
)
from napkin.program.config import Configuration, Request

HOURS = 240.0
TIMES = (0.5, 1.0, 30.0, 100.0, 239.0)
# Two values agree within a part in a million, or within the absolute tolerance of a store of scale 1
# (`Numerics.atol_factor`): a level that has just left zero is known no better than that.
NEAR = {'rel': 1e-6, 'abs': 1e-10}


def coefficients(n):
    """The coefficient of the flow out of each store, in 1/h: one of three values."""
    return [0.05 * (1 + k % 3) for k in range(1, n + 1)]


def chain(n):
    """(the program, its record) of a chain of `n` stores (see the module)."""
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
    return program, run(program, Configuration(Request(HOURS)))


def values(record, program, path):
    (reading,) = read(record, program, [path], list(TIMES))
    return reading.values


@pytest.mark.parametrize('n', [3, 4, 10])
def test_each_rate_of_a_chain_is_its_coefficient_times_its_source(n):
    program, record = chain(n)
    assert record.failure is None
    for k, rate in enumerate(coefficients(n), start=1):
        levels = values(record, program, f'chain.c{k}')
        rates = values(record, program, f'chain.f{k}.actual_rate')
        assert rates == pytest.approx([rate * level for level in levels], **NEAR), f'f{k}'


# The held models: w decays as e^(-t / 10 h) and moves the requests of the flows that read it.
SHORT = 12.0
READS = (1.0, 5.0, 11.0)
HALF = 10 * math.log(2)  # w comes to 0.5


def held(*parts):
    """(the program, its record) of one entity `m` from the parts."""
    b = Builder({'h': {'time': 1}})
    b.entity(
        'm',
        value('w', '', 1, lower=0, scale=1),
        flow('fw', this.w, SINK, request=formula(q(0.1, '1/h') * this.w)),
        *parts,
    )
    program = b.finish()
    return program, run(program, Configuration(Request(SHORT)))


def raised():
    """q holds at 0. Its outflows ask w + 1, and the pull raises its inflow, which asks w, to its
    capacity 1.5 while w > 0.5, and the outflows share it: o2 = 1.5 / (w + 1). From w = 0.5, the
    inflow carries all that they ask, and o2 = 1."""
    return (
        value('q', '', 0, lower=0, scale=1),
        value('z', '', 0, lower=0, scale=1),
        flow('fin', SOURCE, this.q, request=formula(q(1.0, '1/h') * this.w), capacity=q(1.5, '1/h')),
        flow('o1', this.q, SINK, request=formula(q(1.0, '1/h') * this.w)),
        flow('o2', this.q, this.z, request=q(1.0, '1/h')),
    )


def pushed():
    """The mirror of `raised`: q holds at its upper bound 1. Its inflows ask w + 1, and the push raises
    its outflow, which asks w, to its capacity 1.5 while w > 0.5, and the inflows share it:
    i2 = 1.5 / (w + 1), then 1. What i2 takes leaves p."""
    return (
        value('q', '', 1, lower=0, upper=1, scale=1),
        value('p', '', 100, lower=0, scale=1),
        flow('i1', SOURCE, this.q, request=formula(q(1.0, '1/h') * this.w)),
        flow('i2', this.p, this.q, request=q(1.0, '1/h')),
        flow('fo', this.q, SINK, request=formula(q(1.0, '1/h') * this.w), capacity=q(1.5, '1/h')),
    )


def ranked():
    """s and hh hold at 0, joined by x. hh's outflow y asks 3, and the pull raises x, then the inflows
    of s, to their capacities. s serves b first, which asks w, and x has the rest: s takes at most 2
    in, so x = y = 2 - w. Each flow at s carries what it asks at the start (w = 1); only y, at hh,
    does not."""
    return (
        value(
            's', '', 0, lower=0, scale=1, outflow=endpoint(allocation=priority(named('m').b, named('m').x))
        ),
        value('hh', '', 0, lower=0, scale=1),
        value('z', '', 0, lower=0, scale=1),
        flow('a', SOURCE, this.s, request=formula(q(1.0, '1/h') * this.w), capacity=q(1.0, '1/h')),
        flow('a2', SOURCE, this.s, request=q(1.0, '1/h'), capacity=q(1.0, '1/h')),
        flow('b', this.s, SINK, request=formula(q(1.0, '1/h') * this.w)),
        flow('x', this.s, this.hh, request=q(1.0, '1/h'), capacity=q(5.0, '1/h')),
        flow('y', this.hh, this.z, request=q(3.0, '1/h')),
    )


def passes():
    """q holds at 0, and its inflow and its outflow both ask w: each carries what it asks."""
    return (
        value('q', '', 0, lower=0, scale=1),
        value('z', '', 0, lower=0, scale=1),
        flow('fin', SOURCE, this.q, request=formula(q(1.0, '1/h') * this.w)),
        flow('out', this.q, this.z, request=formula(q(1.0, '1/h') * this.w)),
    )


def shared(t):
    """What a store takes from 0 to t at the rate 1.5 / (1 + e^(-t / 10)) while w > 0.5, then 1:
    15 (ln(1 + e^(t / 10)) - ln 2), then that at `HALF` plus t - `HALF`."""
    if t <= HALF:
        return 15 * (math.log(1 + math.exp(t / 10)) - math.log(2))
    return 15 * (math.log(3) - math.log(2)) + t - HALF


EXACT = {
    'raised': (
        'm.z',
        shared,
        'm.o2.actual_rate',
        lambda t: 1.5 / (1 + math.exp(-t / 10)) if t <= HALF else 1.0,
    ),
    'pushed': (
        'm.p',
        lambda t: 100 - shared(t),
        'm.i2.actual_rate',
        lambda t: 1.5 / (1 + math.exp(-t / 10)) if t <= HALF else 1.0,
    ),
    'ranked': (
        'm.z',
        lambda t: 2 * t - 10 * (1 - math.exp(-t / 10)),
        'm.y.actual_rate',
        lambda t: 2 - math.exp(-t / 10),
    ),
    'passes': (
        'm.z',
        lambda t: 10 * (1 - math.exp(-t / 10)),
        'm.out.actual_rate',
        lambda t: math.exp(-t / 10),
    ),
}
MODELS = {'raised': raised, 'pushed': pushed, 'ranked': ranked, 'passes': passes}


@pytest.mark.parametrize('name', MODELS)
def test_a_flow_at_a_held_store_has_its_exact_rate(name):
    """The level of the model is its exact solution, which is the integral of its rate."""
    program, record = held(*MODELS[name]())
    assert record.failure is None
    level, exact, rate, exact_rate = EXACT[name]
    (levels,) = read(record, program, [level], list(READS))
    (rates,) = read(record, program, [rate], list(READS))
    assert levels.values == pytest.approx([exact(t) for t in READS], **NEAR), level
    assert rates.values == pytest.approx([exact_rate(t) for t in READS], **NEAR), rate
