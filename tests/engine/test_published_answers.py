"""The answer that a declared solver publishes (re-audit row 06): the library's answer as it is
(`solve.exact`), with no change after the solve.

On the random solver programs of `test_random_solvers` (one to three tanks, flows of which a
provider's solver names some, limits, orders and objectives of shortfalls and rates), the same model
written in L, mL and kL gives the same physical values. Then the audit's two cases and their variants
at smaller requests, worked by hand: a small request split between two pipes, and a delivery below
the precision of HiGHS.
"""

from __future__ import annotations

from fractions import Fraction

import pytest

from napkin.engine import read, run
from napkin.engine.timeline import Plan, Run
from napkin.program.build import (
    SINK,
    SOURCE,
    Builder,
    endpoint,
    flow,
    fmax,
    formula,
    given,
    local,
    minimize,
    named,
    q,
    solve_for,
    solver,
    this,
    value,
)
from napkin.program.config import Configuration, Request
from napkin.program.record import Key
from tests.comparison_bands import band_samples
from tests.engine.test_random_solvers import HORIZON, SCALES, TIMES, UNITS, program


def physical(seed, unit):
    """The values of a random program written in `unit` at the times of `test_random_solvers`, in
    litres and hours, and how its run ended."""
    source, keys = program(seed, unit)
    machine = Run(Plan.of(source, Configuration(Request(HORIZON))))
    record = machine.run()
    horizon = record.failure.t if record.failure is not None else HORIZON
    times = [float(time) for time in TIMES if time < horizon]
    # The reader returns stock, solved rate and provider limit in their own units.
    rows = read(record, source, [*keys, Key('provider', ('limit',))], times)
    values = [tuple(v * machine.plan.units.scale(row.unit) for v in row.values) for row in rows]
    scales = {name: machine.own_scale(name) for name in machine.plan.values}
    return values, None if record.failure is None else round(record.failure.t, 9), scales


def same_in_every_unit(seed):
    litres, ended, scales = physical(seed, 'L')
    for unit in ('mL', 'kL'):
        found, other, converted_scales = physical(seed, unit)
        assert converted_scales == scales, (seed, unit)
        assert other == ended, (seed, unit, other, ended)
        for a, b in zip(found, litres):
            assert a == pytest.approx(b, rel=1e-9, abs=1e-12), (seed, unit)


@pytest.mark.parametrize('seed', range(40))
def test_the_same_model_in_litres_millilitres_and_kilolitres_gives_the_same_answer(seed):
    same_in_every_unit(seed)


@pytest.mark.deep
@pytest.mark.parametrize('seed', range(40, 400))
def test_more_models_give_the_same_answer_in_every_unit_of_volume(seed):
    same_in_every_unit(seed)


def test_changing_an_authored_rate_scale_changes_a_near_zero_comparison():
    # The same rate lies outside the band's 1 mL/h scale and inside its 1000 mL/h scale.
    configuration = Configuration(Request(0))
    _, rate = band_samples(configuration, 1)
    threshold = q(0, 'mL/h')
    for physical_scale, expected in ((1000, False), (1, True)):
        builder = Builder(UNITS)
        builder.entity(
            'provider',
            value('limit', 'mL/h', rate, scale=q(physical_scale, 'mL/h')),
            value('positive', None, formula(this.limit > threshold)),
        )
        source = builder.finish()
        machine = Run(Plan.of(source, configuration))
        record = machine.run()
        assert record.failure is None
        assert machine.own_scale('provider.limit') == physical_scale / 1000
        assert read(record, source, [Key('provider', ('positive',))], [0])[0].values == (expected,)


# ---- the audit's cases and their variants, worked by hand --------------------------------------------


def split(want, unit, claim, objective):
    """A tank that two pipes from outside fill, which a solver names, with a request of `want` L/h
    at its inflow (`claim`) or as the normalized loss max(0, want - one - two) / want that it
    minimizes first (`objective`), written in `unit`: the rates of the pipes, in L/h, and the loss."""
    factor = Fraction(want) / SCALES[unit]
    rate = q(factor, f'{unit}/h')
    b = Builder(UNITS)
    settings = {'inflow': endpoint(request=rate)} if claim else {}
    tank = b.entity('tank', value('water', unit, 0, lower=0, **settings))
    pipes = b.entity('pipes', flow('one', SOURCE, tank.water), flow('two', SOURCE, tank.water))
    loss = fmax(q(0, f'{unit}/h'), rate - local.one.actual_rate - local.two.actual_rate) / rate
    parts = [given('one', pipes.one), given('two', pipes.two)]
    parts += [solve_for(local.one.actual_rate), solve_for(local.two.actual_rate)]
    if objective:
        parts.append(minimize(loss))
    shown = (
        fmax(q(0, f'{unit}/h'), rate - named('pipes').one.actual_rate - named('pipes').two.actual_rate) / rate
    )
    b.entity('provider', solver('plan', *parts), value('loss', '', formula(shown)))
    source = b.finish()
    machine = Run(Plan.of(source, Configuration(Request(1))))
    record = machine.run()
    assert record.failure is None, record.failure
    # This separate stress case deliberately changes the physical scale of the
    # solver's own unknowns together with the units of their physical endpoints.
    assert machine.own_scale('pipes.one.actual_rate') == float(SCALES[unit])
    assert machine.own_scale('tank.water.inflow.actual_rate') == float(SCALES[unit])
    keys = [
        Key('pipes', ('one', 'actual_rate')),
        Key('pipes', ('two', 'actual_rate')),
        Key('provider', ('loss',)),
    ]
    one, two, found = (reading.values[0] for reading in read(record, source, keys, [0.5]))
    return one * float(SCALES[unit]), two * float(SCALES[unit]), found


@pytest.mark.parametrize('unit', ['L', 'mL', 'kL'])
@pytest.mark.parametrize('want', [5e-7, 5e-8, 5e-9])
@pytest.mark.parametrize(
    'claim, objective', [(True, False), (False, True), (True, True)], ids=['claim', 'loss', 'both']
)
def test_a_small_request_split_between_two_pipes_is_met_as_the_solver_meets_it(unit, want, claim, objective):
    """Re-audit row 06: the solver meets a request of 5e-7 L/h through two pipes, 2.5e-7 L/h each
    (the distance step splits what neither pipe asks for equally), and a polish once put both on
    their lower bound, which they are within 1e-6 L/h of: the tank's request unserved, and a
    normalized loss of 0 published as 1. The answer is published as the solver gives it, in any unit
    of volume and at smaller requests too."""
    one, two, loss = split(want, unit, claim, objective)
    assert one == pytest.approx(want / 2, rel=1e-9)
    assert two == pytest.approx(want / 2, rel=1e-9)
    assert loss == pytest.approx(0, abs=1e-9)


@pytest.mark.parametrize('small', [1e-13, 5e-13])
def test_a_delivery_below_highs_precision_gets_what_the_others_leave(small):
    """A [0, 0] junction whose outflow passes 1 L/h shares it between a delivery that asks 1 L/h and
    one that asks 1e-13 or 5e-13 L/h. By hand, each is served the fraction 1 / (1 + small). The small
    one asks less than 1e-9 of what it meets, below what HiGHS can read of its served fraction, so it
    is no claim of fair sharing and gets what the big one leaves: within 1e-9 L/h of its fair share
    (docs/design/decisions.md, change 35), and the big one keeps its fair share to 1e-12."""
    b = Builder(UNITS)
    b.entity(
        'junction',
        value('water', 'L', 0, lower=0, upper=0, outflow=endpoint(capacity=q(1, 'L/h'))),
        flow('feed', SOURCE, this.water, capacity=q(2, 'L/h')),
        flow('big', this.water, SINK, request=q(1, 'L/h')),
        flow('small', this.water, SINK, request=q(small, 'L/h')),
    )
    source = b.finish()
    record = run(source, Configuration(Request(1)))
    assert record.failure is None, record.failure
    keys = [Key('junction', (name, 'actual_rate')) for name in ('big', 'small')]
    big, found = (reading.values[0] for reading in read(record, source, keys, [0.5]))
    assert big == pytest.approx(1 / (1 + small), rel=1e-12)
    assert 0 <= found <= small
    assert found == pytest.approx(small / (1 + small), rel=0, abs=1e-9)
