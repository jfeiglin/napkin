"""A capacity below zero by more than its band stops the run with the kind `bad_setting` at the first time
at which it is so, within the crossing tolerance, on every method, as a request does; inside its band it
counts as zero (docs/design/decisions.md, change 50 and change 48; docs/engine/README.md, "When a run
stops"; docs/language/flows-and-solvers.md). This holds for the capacity of a flow, whose rate is in
[0, capacity], of a route, whose rate is in [-capacity, capacity], and of an endpoint, also where a
declared solver names the flow or the route.

The band of a capacity is that of the comparison `capacity >= 0`: 1e-9 times the larger of its floor and
its size (change 29, rule 4).

- A tank rises from 0 L at 1 L/h, with a scale of 1000 L, and the capacity is `(5 L - tank.level) / 1 h`:
  5 - t L/h. Its floor is 1000 L/h, from the scale of the level, so its band is 1e-6 L/h, and it breaches
  at 5 h + 1e-6 h. The run stops there, not at the first float past 5 h, where the capacity is first below
  zero. Half a band past the root, the capacity counts as zero, and the flow carries no more than the
  band of zero. The oracle (tests/reference) does not cover a capacity that moves between moments.
- A stage at 1 h sets a capacity of 2 L/h to 0.9 or 1.1 bands below zero; its floor is 1 L/h, the size of
  its unit, so its band is 1e-9 L/h. At 0.9 bands it counts as zero: the run completes, and the flow
  carries 0 L/h from the stage. At 1.1 bands the run stops at the stage. The oracle does the same.
"""

from dataclasses import replace
from fractions import Fraction

import pytest

from napkin.engine import read, run
from napkin.engine.timeline.plan import COMPONENT, FAMILY, LINES, SPARSE
from napkin.model.compile import compile_text
from napkin.program.build import (
    SOURCE,
    Builder,
    after,
    assign,
    event,
    flow,
    formula,
    given,
    local,
    maximize,
    named,
    q,
    route,
    solve_for,
    solver,
    start,
    this,
    value,
)
from napkin.program.config import Configuration, Request
from napkin.program.record import Key
from tests.comparison_bands import band
from tests.reference.from_program import run_of, values_at

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}
NUMERICS = Configuration(Request(1)).numerics
CROSSING = NUMERICS.crossing
RATE = Key('box', ('add', 'actual_rate'))
FLOOR = 1000  # the floor of the moving capacity, in L/h: the scale of the level
MOVING = band(0, NUMERICS, scale=FLOOR)  # its band, in L/h, and in h at 1 L/h per h
BREACH = 5 + MOVING  # the time at which it leaves its band below zero
FIXED = band(0, NUMERICS, scale=1)  # the band of a capacity of 1 L/h, the size of its unit

TANK = """scenario "A capacity below zero"
    horizon 10 h
tank:
    level: L = 0 L
        scale 1000 L
    flow fill: SOURCE -> this.level
        request = 1 L/h
"""
CAPACITY = 'formula((5 L - tank.level) / 1 h)'
# id: the box, with the capacity `{capacity}`, and the methods that can hold it.
BOXES = {
    'flow': (
        """box:
    total: L = 0 L
    flow add: SOURCE -> this.total
        request = 5 L/h
        capacity = {capacity}
""",
        {'default': None, 'sparse': SPARSE, 'component': COMPONENT, 'family': FAMILY, 'lines': LINES},
    ),
    'route': (
        """box:
    a: L = 100 L
    b: L = 0 L
    flow add: this.a <-> this.b
        request = 5 L/h
        capacity = {capacity}
""",
        {'default': None, 'sparse': SPARSE, 'lines': LINES},
    ),
    'end': (
        """box:
    total: L = 0 L
        inflow.capacity = {capacity}
    flow add: SOURCE -> this.total
        request = 5 L/h
""",
        {'default': None, 'sparse': SPARSE, 'component': COMPONENT, 'lines': LINES},
    ),
}
# The methods that can hold a capacity that moves between moments.
MOVES = ('default', 'sparse', 'component')
STAGE = """ops:
    look = event():
        after 1 h:
            {path} = {to} L/h
ops.look.start()
"""
PATHS = {'flow': 'box.add.capacity', 'route': 'box.add.capacity', 'end': 'box.total.inflow.capacity'}
SHARES = {'0.9': Fraction(9, 10), '1.1': Fraction(11, 10)}


def moving_cases():
    return [(box, name) for box, (_, methods) in BOXES.items() for name in MOVES if name in methods]


def fixed_cases():
    return [(box, name) for box, (_, methods) in BOXES.items() for name in methods]


def stops_at_the_breach(record, program):
    """The run stops with `bad_setting` within the crossing tolerance of the breach, and the record ends
    there; half a band past the root, the flow carries no more than the band of zero."""
    failure = record.failure
    assert failure is not None and failure.detail('kind') == 'bad_setting', failure
    assert abs(Fraction(failure.t) - BREACH) <= CROSSING, failure.t
    assert record.end == failure.t
    (rate,) = read(record, program, [RATE], [float(5 + MOVING / 2)])[0].values
    assert abs(rate) <= MOVING, rate


@pytest.mark.parametrize(('box', 'method'), moving_cases())
def test_a_capacity_that_falls_through_zero_stops_the_run_where_it_breaches(box, method):
    text, methods = BOXES[box]
    found = compile_text(TANK + text.format(capacity=CAPACITY), UNITS)
    program = found.program
    stops_at_the_breach(run(program, replace(found.configuration, method=methods[method])), program)


def declared(box, capacity, look=None):
    """The box of `BOXES` whose flow or route a declared solver names and maximizes, with the tank, the
    capacity `capacity`, and the event `look`, started at the setup."""
    b = Builder(UNITS)
    b.entity(
        'tank',
        value('level', 'L', 0, lower=0, scale=q(1000, 'L')),
        flow('fill', SOURCE, this.level, request=q(1, 'L/h')),
    )
    share = solver(
        'share',
        given('feed', named('box').add),
        solve_for(local.feed.actual_rate),
        maximize(local.feed.actual_rate),
    )
    if box == 'flow':
        parts = [
            value('total', 'L', 0, lower=0),
            flow('add', SOURCE, this.total, request=q(5, 'L/h'), capacity=capacity),
        ]
    else:
        parts = [
            value('a', 'L', 100, lower=0),
            value('b', 'L', 0, lower=0),
            route('add', this.a, this.b, request=q(5, 'L/h'), capacity=capacity),
        ]
    b.entity('box', *parts, share, *([look] if look is not None else []))
    if look is not None:
        b.setup(start(named('box').look))
    return b.finish()


@pytest.mark.parametrize('box', ['flow', 'route'])
def test_a_capacity_that_falls_through_zero_on_a_flow_that_a_solver_names_stops_where_it_breaches(box):
    program = declared(box, formula((q(5, 'L') - named('tank').level) / q(1, 'h')))
    stops_at_the_breach(run(program, Configuration(Request(10))), program)


def stops_at_the_stage_or_carries_zero(program, configuration, share):
    """Below its band (1.1 bands), the engine and the oracle stop at the stage, at 1 h, the engine with
    `bad_setting`; inside it (0.9 bands), both complete, and the flow carries 0 L/h from the stage."""
    record = run(program, configuration)
    oracle, failed = run_of(program, configuration)
    if share > 1:
        assert record.failure is not None and record.failure.detail('kind') == 'bad_setting', record.failure
        assert record.failure.t == 1.0 and record.end == 1.0
        assert failed is not None and oracle.view.t == 1
        return
    assert record.failure is None and failed is None, (record.failure, failed)
    assert read(record, program, [RATE], [0.5, 2.0])[0].values[1] == 0.0
    assert values_at(oracle, program, [RATE], [Fraction(2)])[RATE] == [0]


@pytest.mark.parametrize('share', SHARES.values(), ids=SHARES)
@pytest.mark.parametrize(('box', 'method'), fixed_cases())
def test_a_capacity_that_a_stage_sets_below_zero_counts_as_zero_inside_its_band(box, method, share):
    text, methods = BOXES[box]
    stage = STAGE.format(path=PATHS[box], to=f'-{float(share * FIXED):.10f}')
    found = compile_text(TANK + text.format(capacity='2 L/h') + stage, UNITS)
    configuration = replace(found.configuration, method=methods[method])
    stops_at_the_stage_or_carries_zero(found.program, configuration, share)


@pytest.mark.parametrize('share', SHARES.values(), ids=SHARES)
@pytest.mark.parametrize('box', ['flow', 'route'])
def test_a_capacity_that_a_stage_sets_below_zero_on_a_flow_that_a_solver_names_counts_as_zero_inside_its_band(
    box, share
):
    look = event('look', after(q(1, 'h'), assign(this.add.capacity, q(-float(share * FIXED), 'L/h'))))
    program = declared(box, q(2, 'L/h'), look)
    stops_at_the_stage_or_carries_zero(program, Configuration(Request(10)), share)
