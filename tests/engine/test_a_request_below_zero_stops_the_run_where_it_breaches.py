"""A request below zero by more than its band stops the run with the kind `bad_setting` at the first time
at which it is so, to within the crossing tolerance, as a formula with no value stops it with the kind
`evaluation` (docs/design/decisions.md, change 48; docs/engine/README.md, "When a run stops"). That time
is a property of the program: each method that can hold the set stops there, and so does the oracle
(tests/reference), exactly.

The band of a request is that of the comparison `request >= 0`: 1e-9 times the larger of its floor
(1 L/h, the size of its unit) and its size (change 29, rule 4). So a request that falls at 1 L/h per hour
through zero breaches 1e-9 h after its root.

- A tank falls from 2000 L at 1 L/h (or rises from 0 L, the mirror), and the box asks `(tank.level -
  1000 L) / 1 h` while `tank.level >= 1000 L` holds, and 0 L/h after. A stage at 500 h sets the level a
  tenth, a fifth, a half, nine tenths of a band of 1000 L (1e-6 L) from it, before or past the root, or
  1.1 bands. A stage that changes what a switch reads puts the switch on its band, where its two sides
  are equal (docs/language/numerics.md, "The band rule"; change 47), so `>=` holds up to the first exit
  of the level from the band. Past the root inside the band, the box asks a rate below zero: it breaches
  1e-9 h past the root, before the exit. Past the root at the stage, it breaches at 500 h. At 1.1 bands
  the stage puts the level out of the band, and the switch changes at its root (change 47): the box asks
  0 L/h from there, and the run completes with the box of the oracle.
- No case is at one band: there the outcome turns on how the decimal literal of the level rounds to a
  float (1000.000001 L is outside the band of 1000 L by 8e-14 L as a float, and inside it as a decimal),
  which is a property of the input and not of the rule.
- With no switch, `(5 L - tank.level) / 1 h` on a tank that rises from 0 L at 1 L/h asks 5 - t L/h: it
  breaches at 5 h and 1e-9 h, and the run stops there, not at the end of a step before it nor at the
  horizon.
- So does a request that falls through zero while a switch of its set rests: the relay of the audit
  (4.5), which rests on its switch at 10 L from 4 h, with a spill that asks `(15 L - clock.level) /
  20 h`. Its floor is 1/20 L/h, so its band is 5e-11 L/h, and it breaches 1e-9 h after 15 h. The
  oracle does not cover a rest whose rates move.
- So does the same request where a declared solver names the flow and holds it at 3 L/h at most
  (`MovingDeclared`): the solver decides the rate, and the request keeps the rule of its sign. The oracle
  does not cover a request that moves on a flow that something limits; the time of the breach is that
  of the request alone.
"""

from dataclasses import replace
from fractions import Fraction

import pytest

from napkin.engine import read, run
from napkin.engine.timeline.plan import COMPONENT, MOVING_DECLARED, SPARSE
from napkin.model.compile import compile_text
from napkin.program.build import (
    SOURCE,
    Builder,
    constraint,
    flow,
    formula,
    given,
    local,
    maximize,
    named,
    q,
    solve_for,
    solver,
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
TOTAL = Key('box', ('total',))
STAGE = Fraction(500)  # the time of the stage
BAND = band(1000, NUMERICS)  # the band of the switch at 1000 L, in L, and in h at 1 L/h
BREACH = band(0, NUMERICS, scale=1)  # the band of a request against zero, in L/h, and in h at 1 L/h per h
# The engine gives the box in floats: it differs from the exact value by the roundoff of its steps.
ROUNDOFF = Fraction(5, 10**10)
METHODS = {'default': None, 'sparse': SPARSE, 'component': COMPONENT}

MODEL = """scenario "A request below zero"
    horizon {horizon} h
tank:
    level: L = {start} L
    flow fill: {ends}
        request = 1 L/h
box:
    total: L = 0 L
    flow add: SOURCE -> this.total
        request = formula({rate})
{stage}"""
STAGED = """ops:
    look = event():
        after 500 h:
            tank.level = {to} L
ops.look.start()
"""
# The tank: its level at 0 h, its flow, the rate that the box asks while the switch holds, the switch,
# and the direction in which the level moves (+1 rises).
TANKS = {
    'falling': (2000, 'this.level -> SINK', '(tank.level - 1000 L) / 1 h', 'tank.level >= 1000 L', -1),
    'rising': (0, 'SOURCE -> this.level', '(1000 L - tank.level) / 1 h', 'tank.level <= 1000 L', 1),
}
# Where the stage sets the level: a share of the band from 1000 L, before the root (on the side that the
# level comes from) or past it.
SHARES = {'0.1': Fraction(1, 10), '0.2': Fraction(1, 5), '0.5': Fraction(1, 2), '0.9': Fraction(9, 10)}
OUTSIDE = {'1.1': Fraction(11, 10)}


def staged(direction, share, side, method):
    """The program of the tank `direction` whose stage sets the level `share` of the band from 1000 L,
    `side` before or past the root, and its configuration for `method`."""
    start, ends, rate, switch, sign = TANKS[direction]
    offset = share * BAND * (-sign if side == 'before' else sign)
    text = MODEL.format(
        horizon=1001,
        start=start,
        ends=ends,
        rate=f'{rate} if {switch} else 0 L/h',
        stage=STAGED.format(to=_decimal(1000 + offset)),
    )
    found = compile_text(text, UNITS)
    return found.program, replace(found.configuration, method=method)


def _decimal(value):
    """The exact decimal that writes the fraction `value` (whose denominator is a power of ten)."""
    whole, part = divmod(value.numerator * 10**12 // value.denominator, 10**12)
    assert Fraction(whole) + Fraction(part, 10**12) == value
    return f'{whole}.{part:012d}'


def stops_where_it_breaches(record, oracle, failure, at):
    """The oracle stops at the exact time `at`, and the run of the engine stops with the kind
    `bad_setting` there, to within the crossing tolerance; the record ends there."""
    assert failure is not None
    assert oracle.view.t == at
    assert record.failure is not None and record.failure.detail('kind') == 'bad_setting', record.failure
    assert abs(record.failure.t - float(at)) <= CROSSING, record.failure.t
    assert record.end == record.failure.t


@pytest.mark.parametrize('method', METHODS.values(), ids=METHODS)
@pytest.mark.parametrize('side', ['before', 'past'])
@pytest.mark.parametrize('share', SHARES.values(), ids=SHARES)
@pytest.mark.parametrize('direction', TANKS)
def test_a_request_that_a_stage_puts_below_zero_inside_the_band_stops_where_it_breaches(
    direction, share, side, method
):
    """Before the root, the level reaches the root `share` of a band after the stage, and the request
    breaches 1e-9 h later, inside the band; past the root, the request is below zero at the stage."""
    program, configuration = staged(direction, share, side, method)
    oracle, failure = run_of(program, configuration)
    at = STAGE + share * BAND + BREACH if side == 'before' else STAGE
    stops_where_it_breaches(run(program, configuration), oracle, failure, at)


@pytest.mark.parametrize('method', METHODS.values(), ids=METHODS)
@pytest.mark.parametrize('side', ['before', 'past'])
@pytest.mark.parametrize('share', OUTSIDE.values(), ids=OUTSIDE)
@pytest.mark.parametrize('direction', TANKS)
def test_a_stage_out_of_the_band_changes_the_switch_at_its_root(direction, share, side, method):
    """The run completes, as the oracle does: the box holds the integral of the request to the stage,
    then from the stage to the root (none past the root), to within the roundoff of the steps."""
    program, configuration = staged(direction, share, side, method)
    oracle, failure = run_of(program, configuration)
    assert failure is None
    exact = values_at(oracle, program, [TOTAL], [Fraction(1001)])[TOTAL][0]
    record = run(program, configuration)
    assert record.failure is None
    (found,) = read(record, program, [TOTAL], [1001.0])[0].values
    assert abs(Fraction(found) - exact) <= ROUNDOFF, (found, float(exact))


@pytest.mark.parametrize('method', METHODS.values(), ids=METHODS)
def test_a_request_below_zero_with_no_switch_stops_where_it_breaches(method):
    """`(5 L - tank.level) / 1 h` asks 5 - t L/h: the run stops at 5 h and the band of the request."""
    text = MODEL.format(
        horizon=10, start=0, ends='SOURCE -> this.level', rate='(5 L - tank.level) / 1 h', stage=''
    )
    found = compile_text(text, UNITS)
    program, configuration = found.program, replace(found.configuration, method=method)
    oracle, failure = run_of(program, configuration)
    stops_where_it_breaches(run(program, configuration), oracle, failure, 5 + BREACH)


@pytest.mark.parametrize('method', [None, MOVING_DECLARED], ids=['default', 'moving_declared'])
def test_a_request_below_zero_on_a_flow_that_a_solver_names_stops_where_it_breaches(method):
    """`(5 L - tank.level) / 1 h` on a flow that a declared solver holds at 3 L/h at most: the run stops at
    5 h and the band of the request."""
    b = Builder(UNITS)
    b.entity('tank', value('level', 'L', 0, lower=0), flow('fill', SOURCE, this.level, request=q(1, 'L/h')))
    share = solver(
        'share',
        given('feed', named('box').add),
        solve_for(local.feed.actual_rate),
        constraint(local.feed.actual_rate <= q(3, 'L/h')),
        maximize(local.feed.actual_rate),
    )
    request = formula((q(5, 'L') - named('tank').level) / q(1, 'h'))
    b.entity('box', value('total', 'L', 0, lower=0), flow('add', SOURCE, this.total, request=request), share)
    record = run(b.finish(), Configuration(Request(10), method=method))
    assert record.failure is not None and record.failure.detail('kind') == 'bad_setting', record.failure
    assert abs(record.failure.t - float(5 + BREACH)) <= CROSSING, record.failure.t
    assert record.end == record.failure.t


RELAY = """scenario "A relay that rests, and a spill that falls through zero"
    horizon 24 h
clock:
    level: L = 0 L
    flow tick: SOURCE -> this.level
        request = 1 L/h
plant:
    stock: L = 20.6 L in [0 L,]
    flow make: SOURCE -> this.stock
        request = formula(3 L/h if this.stock <= 10 L else 0 L/h)
    flow sell: this.stock -> SINK
        request = 2 L/h
    flow spill: this.stock -> SINK
        request = formula((15 L - clock.level) / 20 h)
"""


@pytest.mark.parametrize('method', METHODS.values(), ids=METHODS)
def test_a_request_below_zero_while_a_switch_rests_stops_where_it_breaches(method):
    """The stock falls at 2 L/h and the spill, 10.6 L in 4 h, and rests on the switch of `make` at 10 L
    from 4 h; the spill asks (15 - t) / 20 L/h, and the run stops at 15 h and its band, 1e-9 h."""
    found = compile_text(RELAY, UNITS)
    record = run(found.program, replace(found.configuration, method=method))
    at = 15 + band(0, NUMERICS, scale=Fraction(1, 20)) * 20
    assert record.failure is not None and record.failure.detail('kind') == 'bad_setting', record.failure
    assert abs(record.failure.t - float(at)) <= CROSSING, record.failure.t
    assert record.end == record.failure.t
