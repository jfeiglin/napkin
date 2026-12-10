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
three different coefficients, the Bateman equations give each level. The integration loop takes
the chain until its stores leave their bounds, and one closed form gives the rest of the run.

A held store whose flows cancel stays on its bound, and the closed form moves it no more: its row
is zero. But local sharing gives such a store's flows rates that move with the state where it
clips them, or where a pull or a push raises one of them to its capacity, and a closed form takes
each flow at its own form, with the shares of the start frozen. So no closed form of compartments
holds where local sharing gives a flow at a group of held stores another rate than it asks, and a
flow there moves with the state (`kernels._shares_held`): the loop integrates the segment. The
models are those of the three ways in which sharing changes such a flow: a pull that raises a
capped inflow, a push that raises a capped outflow, and a pull that passes through two held stores.
A pass-through whose inflow and outflow ask the same keeps its closed form.
"""

import math

import pytest

from napkin.engine import read
from napkin.engine.continuous.kernels import MatrixExponential
from napkin.engine.timeline import Plan, Run
from napkin.engine.timeline.component import ComponentWay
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


def segments(monkeypatch):
    """(the start, the kind of closed form or None for the loop, the end) of each segment whose
    closed form Component asks for (`ComponentWay._closed`), in order."""
    found = []
    closed = ComponentWay._closed

    def spy(self, until):
        result = closed(self, until)
        found.append(
            (self.t, None, None) if result is None else (self.t, type(result[0].solution), result[0].end)
        )
        return result

    monkeypatch.setattr(ComponentWay, '_closed', spy)
    return found


def returns_to_one_closed_form(found, horizon, first_read):
    """The loop integrates the segment of the start, which holds stores that a closed form would move,
    and one closed form gives the rest of the run, from before the first time that a test reads."""
    (start, first, _), (release, kind, end) = found
    assert start == 0 and first is None
    assert kind is MatrixExponential and end >= horizon
    assert release < first_read


@pytest.mark.parametrize('n', [3, 4, 10])
def test_each_rate_of_a_chain_of_compartments_is_its_coefficient_times_its_source(n, monkeypatch):
    found = segments(monkeypatch)
    program, made, record = chain(n)
    assert record.failure is None
    returns_to_one_closed_form(found, HOURS, TIMES[0])
    assert {connected.way for connected, _ in made.ways.sets.values()} == {'component'}
    for k, rate in enumerate(coefficients(n), start=1):
        levels = values(record, program, f'chain.c{k}')
        rates = values(record, program, f'chain.f{k}.actual_rate')
        assert rates == pytest.approx([rate * level for level in levels], **NEAR), f'f{k}'


def test_a_chain_of_three_compartments_is_its_exact_solution(monkeypatch):
    """With the coefficients a, b and c of the three flows, from 1 in the first compartment:
    c1 = e^(-a t), c2 = a (e^(-a t) - e^(-b t)) / (b - a), and
    c3 = a b (e^(-a t) / ((b - a)(c - a)) + e^(-b t) / ((a - b)(c - b)) + e^(-c t) / ((a - c)(b - c)))."""
    a, b, c = coefficients(3)
    found = segments(monkeypatch)
    program, _, record = chain(3)
    assert record.failure is None
    returns_to_one_closed_form(found, HOURS, TIMES[0])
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


# The held models: w decays as e^(-t / 10 h) and moves the requests of the flows that read it.
SHORT = 12.0
READS = (1.0, 5.0, 11.0)
HALF = 10 * math.log(2)  # w comes to 0.5


def held(*parts, method=None):
    """(the program, its record) of one entity `m` from the parts, on the method of the plan or on
    `method`."""
    b = Builder({'h': {'time': 1}})
    b.entity(
        'm',
        value('w', '', 1, lower=0, scale=1),
        flow('fw', this.w, SINK, request=formula(q(0.1, '1/h') * this.w)),
        *parts,
    )
    program = b.finish()
    return program, Run(Plan.of(program, Configuration(Request(SHORT), method=method))).run()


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
}
MODELS = {'raised': raised, 'pushed': pushed, 'ranked': ranked}


@pytest.mark.parametrize('name', MODELS)
def test_local_sharing_that_moves_a_flow_at_a_held_store_takes_no_closed_form(name, monkeypatch):
    """The level of the model is its exact solution, which is the integral of its rate, on Component
    as on Sparse, and Component integrates the segment of the start on the loop."""
    found = segments(monkeypatch)
    program, record = held(*MODELS[name]())
    _, sparse = held(*MODELS[name](), method='sparse')
    assert record.failure is None and sparse.failure is None
    assert found[0] == (0.0, None, None)
    level, exact, rate, exact_rate = EXACT[name]
    for found_record in (record, sparse):
        (levels,) = read(found_record, program, [level], list(READS))
        (rates,) = read(found_record, program, [rate], list(READS))
        assert levels.values == pytest.approx([exact(t) for t in READS], **NEAR), level
        assert rates.values == pytest.approx([exact_rate(t) for t in READS], **NEAR), rate


def test_a_pass_through_whose_flows_ask_the_same_keeps_its_closed_form(monkeypatch):
    """q holds at 0, and its inflow and its outflow both ask w: local sharing gives each what it asks,
    the row of q is zero at each state, and one closed form gives the whole run. z = 10 (1 - e^(-t / 10))."""
    found = segments(monkeypatch)
    program, record = held(
        value('q', '', 0, lower=0, scale=1),
        value('z', '', 0, lower=0, scale=1),
        flow('fin', SOURCE, this.q, request=formula(q(1.0, '1/h') * this.w)),
        flow('out', this.q, this.z, request=formula(q(1.0, '1/h') * this.w)),
    )
    assert record.failure is None
    ((start, kind, end),) = found
    assert start == 0 and kind is MatrixExponential and end >= SHORT
    (levels,) = read(record, program, ['m.z'], list(READS))
    assert levels.values == pytest.approx([10 * (1 - math.exp(-t / 10)) for t in READS], **NEAR)
