"""A rate that the oracle reads at a moment, before the moment knows how the stores move after it, reads
each switch inside its band on the side in force (docs/language/numerics.md, "The band rule"): the side of
the step into the moment, which meets the switch where the value gets there, so from the root on the side
to which it crosses. The moment then decides the side with the motion after it, as the engine does.

The tank falls from 2000 L at 1 L/h, or rises from 0 L (the mirror), and meets 1000 L at 1000 h. The band
of the switch there is 1e-9 times 1000 L, 1e-6 L: the tank is in it for 1e-6 h on each side of 1000 h. The
box fills at `(tank.level - 1000 L) / 1 h` while `tank.level >= 1000 L` holds, and at 0 L/h after. Past
the root, inside the band, the side of that switch asks a rate below zero. A moment there comes from a
stage, a trigger or a key time of a keyed read by the time, a tenth, a fifth or a half of a band before or
past the root, or at it, and writes a mark that no rate reads. So the box holds the integral of
1000 h - t from 0 h to 1000 h: 500000 L, whatever the moment. A capacity or a limit of the box behind the
same switch is the same check where the oracle covers it: a capacity that is constant between two
moments. An assertion or a trigger that reads the request reads it as its step does.
"""

from dataclasses import replace
from decimal import Decimal, localcontext
from fractions import Fraction

import pytest

from napkin.engine import read, run
from napkin.engine.timeline.plan import COMPONENT, SPARSE
from napkin.model.compile import compile_text
from napkin.program.config import Configuration, Request
from napkin.program.record import Key
from tests.comparison_bands import band
from tests.reference.from_program import run_of, values_at

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}
TOTAL = Key('box', ('total',))
ROOT = Fraction(1000)  # the time at which the tank meets 1000 L
BAND = band(1000, Configuration(Request(1)).numerics)  # the band of the switch, in h at 1 L/h
# The engine gives the box in floats: it differs from the exact value by the roundoff of its steps.
ROUNDOFF = Fraction(5, 10**10)
# The tank, as its level at 0 h and its flow; the rate that the box asks while the switch holds, the
# switch, and a rate that is constant on each side of the switch, for a capacity or a limit.
TANKS = {
    'falling': (2000, 'this.level -> SINK', '(tank.level - 1000 L) / 1 h', 'tank.level >= 1000 L'),
    'rising': (0, 'SOURCE -> this.level', '(1000 L - tank.level) / 1 h', 'tank.level <= 1000 L'),
}
# Where the switch reads the rate: the request of the flow; a capacity of the flow, or of the inflow of
# its store (a limit of local sharing), with a request that asks more.
BOXES = {
    'request': """box:
    total: L = 0 L
    flow add: SOURCE -> this.total
        request = formula({rate})
""",
    'capacity': """box:
    total: L = 0 L
    flow add: SOURCE -> this.total
        request = 1000000 L/h
        capacity = formula({rate})
""",
    'limit': """box:
    total: L = 0 L
        inflow.capacity = formula({rate})
    flow add: SOURCE -> this.total
        request = 1000000 L/h
""",
}
MODEL = """scenario "A rate at a moment near the root of its switch"
    horizon 1001 h
{members}tank:
    level: L = {start} L
    flow fill: {ends}
        request = 1 L/h
{box}ops:
    mark: L = 0 L
{moment}"""
# What puts the moment there, at `at`: a stage of an event, a trigger on the time, which fires where the
# time enters the band of its comparison (1e-9 times the time: the trigger names the time whose band
# starts at `at`), or a key time of a keyed read by the time that the rate reads, whose two members ask
# the same.
MOMENTS = {
    'stage': (
        '',
        """    look = event():
        after {at} h:
            this.mark = 1 L
ops.look.start()
""",
        '',
    ),
    'trigger': (
        '',
        """    look = event():
        when t >= {entered} h:
            this.look.start()
            reset when false
        after 0 h:
            this.mark = 1 L
""",
        '',
    ),
    'key': (
        """Step:
    input at: h = 0 h
    input k = 1
s0: Step
    at = 0 h
s1: Step
    at = {at} h
""",
        '',
        ' * Step.instances.by(at).at(t).k',
    ),
}
# The time of the moment: a tenth, a fifth or a half of a band before or past the root, at the root, or
# none (after the horizon).
SHARES = {'tenth': Fraction(1, 10), 'fifth': Fraction(1, 5), 'half': Fraction(1, 2)}
OFFSETS = {
    **{f'{name}-before': -BAND * share for name, share in SHARES.items()},
    'root': Fraction(0),
    **{f'{name}-past': BAND * share for name, share in SHARES.items()},
}
METHODS = {'default': None, 'sparse': SPARSE, 'component': COMPONENT}
# A condition that reads the request of the box: an assertion, or a trigger that writes the time at which
# it fires. Each reads the rate as its step does, and its own comparison with its band (change 46).
SEEN = Key('ops', ('seen',))
CONDITIONS = {
    'none': ('', ''),
    'assertion': ('', 'assert box.add.request >= 0 L/h\n'),
    'trigger': (
        """    seen: h = 0 h
    see = event():
        when box.add.request <= 0 L/h:
            this.see.start()
            reset when false
        after 0 h:
            this.seen = t
""",
        '',
    ),
}


def decimal(x):
    with localcontext() as context:
        context.prec = 40
        return Decimal(x.numerator) / Decimal(x.denominator)


def program(tank, box, moment, at, method=None, *, steps=True, strict=False, condition='none'):
    """The program and the configuration: the switch of `tank` behind the rate of `box`, and a moment of
    the kind `moment` at `at` (None: no moment). `steps`: the rate of the switch is the linear rate of
    `TANKS`; else 1 L/h, constant on each side. `strict`: the switch is `>` (`<`) in place of `>=`
    (`<=`). `condition`: a condition of `CONDITIONS` that reads the request of the box."""
    start, ends, rate, switch = TANKS[tank]
    switch = switch.replace('=', '') if strict else switch
    members, events, factor = MOMENTS[moment]
    watching, asserting = CONDITIONS[condition]
    at = Fraction(2000) if at is None else at
    rate = (
        f'(({rate} if {switch} else 0 L/h){factor})' if steps else f'((1 L/h if {switch} else 0 L/h){factor})'
    )
    text = MODEL.format(
        members=members.format(at=decimal(at)),
        start=start,
        ends=ends,
        box=BOXES[box].format(rate=rate),
        moment=watching
        + events.format(at=decimal(at), entered=decimal(at / (1 - Fraction(1, 10**9))))
        + asserting,
    )
    found = compile_text(text, UNITS)
    return found.program, replace(found.configuration, method=method)


def check(tank, box, moment, at, exact, *, steps=True):
    """The oracle completes and gives the exact box at the horizon; the engine gives the box of the
    oracle, to its roundoff, on each method."""
    found, configuration = program(tank, box, moment, at, steps=steps)
    oracle, failure = run_of(found, configuration)
    assert failure is None, failure
    answer = values_at(oracle, found, [TOTAL], [Fraction(1001)])[TOTAL][0]
    assert answer == exact
    for method in METHODS.values():
        record = run(found, replace(configuration, method=method))
        assert record.failure is None, record.failure.detail('message')
        (engine,) = read(record, found, [TOTAL], [1001.0])[0].values
        assert abs(Fraction(engine) - answer) <= ROUNDOFF, (method, engine, float(answer))


@pytest.mark.parametrize('offset', [*OFFSETS, 'none'])
@pytest.mark.parametrize('moment', MOMENTS)
@pytest.mark.parametrize('tank', TANKS)
def test_a_request_read_at_a_moment_near_its_root_takes_the_side_in_force(tank, moment, offset):
    """The box holds the integral of what the flow asks up to the root, 500000 L, wherever the moment
    is: past the root, the switch holds the side to which the tank crossed, which asks 0 L/h."""
    at = None if offset == 'none' else ROOT + OFFSETS[offset]
    check(tank, 'request', moment, at, Fraction(500000))


@pytest.mark.parametrize('offset', [*OFFSETS, 'none'])
@pytest.mark.parametrize('box', ['capacity', 'limit'])
@pytest.mark.parametrize('tank', TANKS)
def test_a_capacity_or_a_limit_read_at_a_moment_near_its_root_takes_the_side_in_force(tank, box, offset):
    """A capacity of the flow, or of the inflow of the box, that is 1 L/h while the switch holds and
    0 L/h after: the box holds 1000 L, wherever the stage is."""
    at = None if offset == 'none' else ROOT + OFFSETS[offset]
    check(tank, box, 'stage', at, Fraction(1000), steps=False)


@pytest.mark.parametrize('offset', [*OFFSETS, 'none'])
@pytest.mark.parametrize('condition', ['assertion', 'trigger'])
@pytest.mark.parametrize('tank', TANKS)
def test_a_condition_that_reads_a_rate_near_its_root_reads_the_side_in_force(tank, condition, offset):
    """An assertion that the request of the box is not below zero holds, and a trigger on the request at
    zero fires at the root, 1000 h: the condition reads the request as its step does, with the stage where
    it is. The engine does not certify the first contact of a condition that reads a branching rate, so
    the check is of the oracle against the rule."""
    at = None if offset == 'none' else ROOT + OFFSETS[offset]
    found, configuration = program(tank, 'request', 'stage', at, condition=condition)
    oracle, failure = run_of(found, configuration)
    assert failure is None, failure
    key, exact = (SEEN, ROOT) if condition == 'trigger' else (TOTAL, Fraction(500000))
    assert values_at(oracle, found, [key], [Fraction(1001)])[key][0] == exact


@pytest.mark.parametrize('tank', TANKS)
def test_a_trigger_on_a_rate_behind_a_strict_switch_fires_at_the_root(tank):
    """A request of 1 L/h while `tank.level > 1000 L` (`<` on the rising tank) holds, and 0 L/h after: the
    trigger on the request at zero fires at the root, where the switch takes the side to which the tank
    crosses. The strict comparison is in the rate, not in the condition, so it has a first instant."""
    found, configuration = program(
        tank, 'request', 'stage', None, steps=False, strict=True, condition='trigger'
    )
    oracle, failure = run_of(found, configuration)
    assert failure is None, failure
    assert values_at(oracle, found, [SEEN], [Fraction(1001)])[SEEN][0] == ROOT
