"""Only connections that can carry flow contribute to the order of claims of a declared solver.

Local sharing (rule E, docs/design/decisions.md, change 36) orders the classes of an endpoint only at a
point that limits or raises: the ranked endpoints here have no capacity and no request, so without a
solver the flows share the capacities that they meet, and a connection that asks for nothing carries
nothing. A solver that names only the pipe leaves the other flows their rates of local sharing (the
ruling R4 under change 36), so every rate is that of local sharing. A solver that names every flow
ranks their claims by the priorities of the endpoints, among the connections that can carry flow."""

from fractions import Fraction

import pytest

from napkin.engine import read, run
from napkin.program.build import (
    SINK,
    SOURCE,
    Builder,
    after,
    assign,
    constraint,
    endpoint,
    event,
    flow,
    given,
    legs,
    local,
    priority,
    q,
    solve_for,
    solver,
    start,
    this,
    value,
)
from napkin.program.config import Configuration, Request
from napkin.program.record import Key
from tests.reference.from_program import run_of, value_at

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}


def rate(amount):
    return q(amount, 'L/h')


def check(program, expected):
    configuration = Configuration(Request(2))
    oracle, error = run_of(program, configuration)
    assert error is None, error
    record = run(program, configuration)
    assert record.failure is None, record.failure
    # Read the priority allocation before the edit and at the stage that makes the connection eligible.
    times = (0, Fraction(1, 2), 1, Fraction(3, 2), 2)
    keys = [Key('yard', tuple(name.split('.'))) for name in expected]
    readings = read(record, program, keys, list(map(float, times)))
    for key, row, (before, following) in zip(keys, readings, expected.values(), strict=True):
        hand = (before, before, following, following, following)
        assert tuple(value_at(oracle, program, key, t) for t in times) == hand, key
        assert row.values == pytest.approx(hand, abs=1e-9, rel=0), key
    assert [entry.t for entry in record.entries('commit', 'yard.open.step[0]')] == [1]


def name_in_a_solver(builder, yard, fields):
    """The provider's solver names the flows of the yard in `fields` ({name: the field that it
    names}), and holds the pipe at most 1.5 L/h."""
    builder.entity(
        'provider',
        solver(
            'plan',
            *[given(name, getattr(yard, name)) for name in fields],
            *[solve_for(getattr(getattr(local, name), field)) for name, field in fields.items()],
            constraint(local.pipe.actual_rate <= rate(1.5)),
        ),
    )


# Who decides the flows of the yard: local sharing, a solver that names only the pipe, or one that names
# every flow.
DECIDERS = ['local', 'one-named-unknown', 'all-named']


@pytest.mark.parametrize('closed_at', ['pipe', 'source', 'sink'])
@pytest.mark.parametrize('decider', DECIDERS)
def test_a_closed_connection_drops_out_of_the_priority_order(closed_at, decider):
    b = Builder(UNITS)
    reverse = closed_at == 'source'
    ranked = endpoint(allocation=priority(this.valve, this.pipe))
    limited = endpoint(capacity=rate(2))
    valve_end = endpoint(capacity=rate(0 if closed_at != 'pipe' else 1))
    if reverse:
        stock = value('stock', 'L', 20, inflow=ranked)
        shared = value('shared', 'L', 20, outflow=limited)
        end = value('end', 'L', 20, outflow=valve_end)
        valve, pipe, rival = (this.end, this.stock), (this.shared, this.stock), (this.shared, SINK)
        edited = this.end.outflow.capacity
    else:
        stock = value('stock', 'L', 20, outflow=ranked)
        shared = value('shared', 'L', 20, inflow=limited)
        end = value('end', 'L', 20, inflow=valve_end)
        valve, pipe, rival = (this.stock, this.end), (this.stock, this.shared), (SOURCE, this.shared)
        edited = this.valve.capacity if closed_at == 'pipe' else this.end.inflow.capacity
    yard = b.entity(
        'yard',
        stock,
        shared,
        end,
        flow('valve', *valve, capacity=rate(0 if closed_at == 'pipe' else 1)),
        flow('pipe', *pipe, request=rate(2)),
        flow('rival', *rival, request=rate(2)),
        event('open', after(q(1, 'h'), assign(edited, rate(1)))),
    )
    if decider == 'one-named-unknown':
        name_in_a_solver(b, yard, {'pipe': 'actual_rate'})
    elif decider == 'all-named':
        name_in_a_solver(b, yard, {name: 'actual_rate' for name in ('valve', 'pipe', 'rival')})
    b.setup(start(yard.open))
    # The pipe and the rival share the capacity of 2 L/h that they meet; the valve asks for nothing.
    expected = {'pipe.actual_rate': (1, 1), 'rival.actual_rate': (1, 1), 'valve.actual_rate': (0, 0)}
    if decider == 'all-named':
        # Once the valve can carry flow, the priority of the stock ranks the pipe after it, so the
        # rival's claim comes first.
        expected = {'pipe.actual_rate': (1, 0), 'rival.actual_rate': (1, 2), 'valve.actual_rate': (0, 0)}
    check(b.finish(), expected)


@pytest.mark.parametrize('decider', DECIDERS)
def test_a_proportional_leg_enters_priority_when_it_first_asks_for_flow(decider):
    b = Builder(UNITS)
    yard = b.entity(
        'yard',
        value('stock', 'L', 20, outflow=endpoint(capacity=rate(2))),
        value('end', 'L', 0, inflow=endpoint(allocation=priority(this.pipe, this.work.second))),
        flow('pipe', this.stock, this.end, request=rate(2)),
        legs(
            'work',
            flow('first', this.stock, SINK, request=rate(2)),
            flow('second', SOURCE, this.end, request=rate(0)),
        ),
        event('open', after(q(1, 'h'), assign(this.work.second.request, rate(2)))),
    )
    if decider == 'one-named-unknown':
        name_in_a_solver(b, yard, {'pipe': 'actual_rate'})
    elif decider == 'all-named':
        name_in_a_solver(b, yard, {'pipe': 'actual_rate', 'work': 'served_fraction'})
    b.setup(start(yard.open))
    # The pipe and the first leg share the capacity of the stock's outflow, at one half each, before and
    # after the second leg asks; the second leg carries the fraction of its flow.
    half = Fraction(1, 2)
    expected = {
        'pipe.actual_rate': (1, 1),
        'work.served_fraction': (half, half),
        'work.first.actual_rate': (1, 1),
        'work.second.actual_rate': (0, 1),
    }
    if decider == 'all-named':
        # Once the second leg asks, the priority of the end ranks the flow with legs after the pipe,
        # which takes its 1.5 L/h first.
        served = Fraction(1, 4)
        expected = {
            'pipe.actual_rate': (1, 2 * (1 - served)),
            'work.served_fraction': (half, served),
            'work.first.actual_rate': (1, 2 * served),
            'work.second.actual_rate': (0, 2 * served),
        }
    check(b.finish(), expected)
