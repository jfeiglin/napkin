"""Hard bounds of a declared solver that are inverted by less than their band admit one point, their
midpoint (docs/language/numerics.md, "Intervals and bounds"), also where they move between moments.

A tank of another member falls from 2000 L at 1 L/h (or rises from 0 L), and meets 1000 L at 1000 h.
A provider's solver maximizes the rate of a clinic's flow, which asks 5000 L/h, within bounds from
1000 L/h to the level over 1 h (or from the level over 1 h to 1000 L/h): through a membership in a
constraint (`Former._membership`), or through the domain of an unknown of its own that limits the
rate (`Former._result`). The problem moves, so the set runs on MovingDeclared, and each solve reads the
bounds at its time. Past 1000 h the bounds are inverted, and they stay inside their band (1e-6 L/h)
until 1000 h + 1e-6 h, where the run stops by name.

The record of the rate between moments is a fit of the solves of the segment, which holds an answer to
`HIGHS_FEASIBILITY` times its size (docs/engine/methods.md, "MovingDeclared"): it does not show where
the bounds are inverted. A stage at a time inside the band past the root reads the rate that the solve
at that moment gives, and writes it into a value of the provider. That rate is the midpoint of the two
bounds, (1000 L/h + (2000 L - t) / 1 h) / 2 falling and (t / 1 h + 1000 L/h) / 2 rising, to 1e-12 of
its size. The upper bound, where the rate would be with the bounds read as two relations, is 2.5e-10
of its size away: 1000 L/h less 5e-7 L/h, against the midpoint, 1000 L/h less 2.5e-7 L/h."""

from fractions import Fraction

import pytest

from napkin.engine import read
from napkin.engine.timeline import Plan, Run
from napkin.engine.timeline.plan import MOVING_DECLARED
from napkin.program.build import (
    SINK,
    SOURCE,
    Builder,
    after,
    assign,
    constraint,
    event,
    flow,
    given,
    local,
    maximize,
    named,
    q,
    solve_for,
    solver,
    start,
    this,
    unknown,
    value,
    within,
)
from napkin.program.config import Configuration, Request
from napkin.program.record import Key

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}
STAGE = Fraction(10000000005, 10**7)  # 1000.0000005 h: half a band past the root
SEEN = Key('provider', ('seen',))


def plant(direction, bounds):
    """The tank, the clinic and the provider (see the module): `bounds` is `membership` or `domain`."""
    b = Builder(UNITS)
    store = b.entity('store', value('water', 'L', 10**7, lower=0))
    begin, ends = (2000, (this.level, SINK)) if direction == 'falling' else (0, (SOURCE, this.level))
    b.entity('tank', value('level', 'L', begin, lower=0), flow('fill', *ends, request=q(1, 'L/h')))
    use = b.entity('clinic', flow('use', store.water, SINK, request=q(5000, 'L/h')))
    level = local.level / q(1, 'h')
    low, high = (q(1000, 'L/h'), level) if direction == 'falling' else (level, q(1000, 'L/h'))
    parts = [given('use', use.use), given('level', named('tank').level), solve_for(local.use.actual_rate)]
    if bounds == 'membership':
        parts.append(constraint(within(local.use.actual_rate, low, high)))
    else:
        parts.append(unknown('cap', 'L/h', lower=low, upper=high))
        parts.append(constraint(local.use.actual_rate <= local.cap))
    parts.append(maximize(local.use.actual_rate))
    look = event('look', after(q(float(STAGE), 'h'), assign(this.seen, named('clinic').use.actual_rate)))
    b.entity('provider', value('seen', 'L/h', 0), look, solver('share', *parts))
    b.setup(start(named('provider').look))
    return b.finish(), Configuration(Request(1001))


def midpoint(direction, t):
    level = 2000 - t if direction == 'falling' else t
    return (1000 + level) / 2


@pytest.mark.parametrize('bounds', ['membership', 'domain'])
@pytest.mark.parametrize('direction', ['falling', 'rising'])
def test_a_moving_solver_whose_bounds_are_inverted_inside_their_band_gives_their_midpoint(direction, bounds):
    program, configuration = plant(direction, bounds)
    machine = Run(Plan.of(program, configuration))
    record = machine.run()
    assert machine.ways.instance_of('clinic.use').method == MOVING_DECLARED
    failure = record.failure
    assert failure is not None and failure.t > STAGE
    (seen,) = read(record, program, [SEEN], [float(STAGE + (failure.t - STAGE) / 2)])[0].values
    exact = midpoint(direction, STAGE)
    assert abs(Fraction(seen) - exact) <= Fraction(1, 10**12) * exact, (seen, float(exact))
