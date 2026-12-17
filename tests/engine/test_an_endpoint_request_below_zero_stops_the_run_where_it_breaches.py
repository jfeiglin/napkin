"""The request of an endpoint (`inflow.request`, `outflow.request`) is a request: below zero by more than
its band, it stops the run with the kind `bad_setting` at the first time at which it is so, within the
crossing tolerance, on every method; inside its band it counts as zero (docs/design/decisions.md, change
48; docs/engine/README.md, "When a run stops"; docs/language/flows-and-solvers.md). This holds also where
a declared solver names the flow that the endpoint meets.

The band of a request is that of the comparison `request >= 0`: 1e-9 times the larger of its floor and its
size (change 29, rule 4). The flow of the box asks 0 L/h, so it carries what its endpoint asks.

- A tank rises from 0 L at 1 L/h, with a scale of 1000 L, and the endpoint asks `(5 L - tank.level) / 1 h`:
  5 - t L/h. Its floor is 1000 L/h, from the scale of the level, so its band is 1e-6 L/h, and it breaches
  at 5 h + 1e-6 h. The run stops there, not at the first float past 5 h, where the request is first below
  zero. Half a band past the root, the request counts as zero, and the flow carries no more than the band
  of zero. The oracle (tests/reference) does not cover a request of an endpoint that moves between
  moments.
- A stage at 1 h sets the request of 2 L/h to 0.9 or 1.1 bands below zero; its floor is 1 L/h, the size of
  its unit, so its band is 1e-9 L/h. At 0.9 bands it counts as zero: the run completes, and the flow
  carries 0 L/h from the stage. At 1.1 bands the run stops at the stage. The oracle does the same.
"""

from dataclasses import replace
from fractions import Fraction

import pytest

from napkin.engine import read, run
from napkin.engine.timeline.plan import COMPONENT, LINES, SPARSE
from napkin.model.compile import compile_text
from napkin.program.build import (
    SINK,
    SOURCE,
    Builder,
    after,
    assign,
    endpoint,
    event,
    flow,
    formula,
    given,
    local,
    named,
    q,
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
FLOOR = 1000  # the floor of the moving request, in L/h: the scale of the level
MOVING = band(0, NUMERICS, scale=FLOOR)  # its band, in L/h, and in h at 1 L/h per h
BREACH = 5 + MOVING  # the time at which it leaves its band below zero
FIXED = band(0, NUMERICS, scale=1)  # the band of a request of 1 L/h, the size of its unit

TANK = """scenario "The request of an endpoint below zero"
    horizon 10 h
tank:
    level: L = 0 L
        scale 1000 L
    flow fill: SOURCE -> this.level
        request = 1 L/h
"""
REQUEST = 'formula((5 L - tank.level) / 1 h)'
# side: the box, whose endpoint on that side asks `{request}`.
BOXES = {
    'inflow': """box:
    total: L = 0 L
        inflow.request = {request}
    flow add: SOURCE -> this.total
        request = 0 L/h
""",
    'outflow': """box:
    total: L = 100 L
        outflow.request = {request}
    flow add: this.total -> SINK
        request = 0 L/h
""",
}
# The methods that can hold the request of an endpoint: one that moves between moments, or one that only
# a stage sets.
MOVES = {'default': None, 'sparse': SPARSE, 'component': COMPONENT}
HOLDS = {**MOVES, 'lines': LINES}
STAGE = """ops:
    look = event():
        after 1 h:
            box.total.{side}.request = {to} L/h
ops.look.start()
"""
SHARES = {'0.9': Fraction(9, 10), '1.1': Fraction(11, 10)}


def stops_at_the_breach(record, program):
    """The run stops with `bad_setting` within the crossing tolerance of the breach, and the record ends
    there; half a band past the root, the flow carries no more than the band of zero."""
    failure = record.failure
    assert failure is not None and failure.detail('kind') == 'bad_setting', failure
    assert abs(Fraction(failure.t) - BREACH) <= CROSSING, failure.t
    assert record.end == failure.t
    (rate,) = read(record, program, [RATE], [float(5 + MOVING / 2)])[0].values
    assert abs(rate) <= MOVING, rate


@pytest.mark.parametrize('method', MOVES)
@pytest.mark.parametrize('side', BOXES)
def test_the_request_of_an_endpoint_that_falls_through_zero_stops_the_run_where_it_breaches(side, method):
    found = compile_text(TANK + BOXES[side].format(request=REQUEST), UNITS)
    program = found.program
    stops_at_the_breach(run(program, replace(found.configuration, method=MOVES[method])), program)


def declared(side, request, look=None):
    """The box of `BOXES` whose flow a declared solver names, with the tank, the request `request` of its
    endpoint on `side`, and the event `look`, started at the setup. The solver has no objective: it
    serves what the endpoint asks."""
    b = Builder(UNITS)
    b.entity(
        'tank',
        value('level', 'L', 0, lower=0, scale=q(1000, 'L')),
        flow('fill', SOURCE, this.level, request=q(1, 'L/h')),
    )
    share = solver('share', given('feed', named('box').add), solve_for(local.feed.actual_rate))
    if side == 'inflow':
        parts = [
            value('total', 'L', 0, lower=0, inflow=endpoint(request=request)),
            flow('add', SOURCE, this.total, request=q(0, 'L/h'), capacity=q(10, 'L/h')),
        ]
    else:
        parts = [
            value('total', 'L', 100, lower=0, outflow=endpoint(request=request)),
            flow('add', this.total, SINK, request=q(0, 'L/h'), capacity=q(10, 'L/h')),
        ]
    b.entity('box', *parts, share, *([look] if look is not None else []))
    if look is not None:
        b.setup(start(named('box').look))
    return b.finish()


@pytest.mark.parametrize('side', BOXES)
def test_the_request_of_an_endpoint_that_falls_through_zero_where_a_solver_names_its_flow_stops_where_it_breaches(
    side,
):
    program = declared(side, formula((q(5, 'L') - named('tank').level) / q(1, 'h')))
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
    assert read(record, program, [RATE], [0.5, 2.0])[0].values == (2.0, 0.0)
    assert values_at(oracle, program, [RATE], [Fraction(1, 2), Fraction(2)])[RATE] == [2, 0]


@pytest.mark.parametrize('share', SHARES.values(), ids=SHARES)
@pytest.mark.parametrize('method', HOLDS)
@pytest.mark.parametrize('side', BOXES)
def test_the_request_of_an_endpoint_that_a_stage_sets_below_zero_counts_as_zero_inside_its_band(
    side, method, share
):
    stage = STAGE.format(side=side, to=f'-{float(share * FIXED):.10f}')
    found = compile_text(TANK + BOXES[side].format(request='2 L/h') + stage, UNITS)
    configuration = replace(found.configuration, method=HOLDS[method])
    stops_at_the_stage_or_carries_zero(found.program, configuration, share)


@pytest.mark.parametrize('share', SHARES.values(), ids=SHARES)
@pytest.mark.parametrize('side', BOXES)
def test_the_request_of_an_endpoint_that_a_stage_sets_below_zero_where_a_solver_names_its_flow_counts_as_zero_inside_its_band(
    side, share
):
    path = this.total.inflow.request if side == 'inflow' else this.total.outflow.request
    look = event('look', after(q(1, 'h'), assign(path, q(-float(share * FIXED), 'L/h'))))
    program = declared(side, q(2, 'L/h'), look)
    stops_at_the_stage_or_carries_zero(program, Configuration(Request(10)), share)
