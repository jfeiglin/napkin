"""The answer that a declared solver publishes (`declared.published`; re-audit row 06): each change
of the answer after the solve, the polish onto the bounds and rows that it holds and the clip to its
bounds, is a candidate that takes the place of the solver's checked answer only if it passes the
solve's end checks and is no worse on any rank (`solve.Answer.admits`).

Two rules, on the random solver programs of `test_random_solvers` (one to three tanks, flows of
which a provider's solver names some, limits, orders and objectives of shortfalls and rates):

1. at every solve, the published answer is no worse than the solver's on any rank: no written
   objective higher, no claim served a smaller fraction, and every row and bound held, each to the
   library's tolerance of the size of its terms, measured here from the problem's arrays alone. At a
   size of one litre, and of 1e-7 litres, where every rate is below the polish's tolerance of one
   canonical unit (`numerics.POLISH_ON_BOUND`);
2. the same model written in L, mL and kL gives the same physical values.

Then the audit's two cases and their variants at smaller requests, worked by hand, and the same rule
in local sharing, whose snaps of roundoff are candidates too (`selection._kept`): a candidate takes
the answer's place only where it is no worse on any rank, the last included (the readiness audit of
`8b3a01a`, row 06's rule): by hand, and on the random networks of `test_local_sharing`, where a point
of the rows of every rank nearest other targets, and farther from these, is never published.
"""

from __future__ import annotations

from copy import copy
from fractions import Fraction

import numpy as np
import pytest

from napkin.engine import read, run
from napkin.engine.failures import SimulationError
from napkin.engine.numerics import SHARING_ROW
from napkin.engine.timeline import Plan, Run, declared, selection
from napkin.engine.timeline import network as local_network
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
from tests.engine.test_local_sharing import network
from tests.engine.test_random_solvers import HORIZON, SCALES, TIMES, UNITS, program

KEPT = 1e-6  # an objective, a served fraction, a row or a bound is held to this of the size of its terms


def solves(monkeypatch, source):
    """The run of `source` to the horizon, and each of its solves as (arrays, the solver's answer,
    its levels, the published answer)."""
    found = []
    publish = declared.published

    def spy(arrays, answer):
        made = publish(arrays, answer)
        found.append((arrays, np.array(answer.x), np.asarray(answer.levels, dtype=float), np.array(made)))
        return made

    monkeypatch.setattr(declared, 'published', spy)
    return run(source, Configuration(Request(HORIZON))), found


def no_worse(arrays, raw, levels, made):
    """The ranks on which `made` is worse than `raw`, the solver's answer, beyond the tolerance: each
    as a short text."""
    worse = []
    scale = arrays.scale
    for k, (columns, values) in enumerate(arrays.objectives):
        size = np.abs(values) @ (np.abs(raw[columns]) + np.abs(made[columns]))
        if values @ made[columns] > values @ raw[columns] + KEPT * size + 1e-12 * (
            np.abs(values) @ scale[columns]
        ):
            worse.append(f'objective {k + 1}: {values @ made[columns]!r} after {values @ raw[columns]!r}')
    if len(levels):
        served = [np.minimum((arrays.F @ x) / arrays.request, 1.0) for x in (raw, made)]
        for i in np.flatnonzero(served[1] < np.minimum(served[0], levels) - KEPT * (1 + served[0])).tolist():
            worse.append(f'claim {i}: served {served[1][i]!r} after {served[0][i]!r}')
    if arrays.A.shape[0]:
        value = arrays.A @ made
        size = abs(arrays.A) @ (scale + np.abs(made))
        missed = np.maximum(arrays.row_lower - value, value - arrays.row_upper) > KEPT * size
        worse += [f'row {arrays.row_keys[i]!r}' for i in np.flatnonzero(missed).tolist()]
    outside = np.maximum(arrays.lower - made, made - arrays.upper) > KEPT * (scale + np.abs(made))
    worse += [f'unknown {arrays.keys[j]!r}' for j in np.flatnonzero(outside).tolist()]
    return worse


def published_never_worse(monkeypatch, seed, size):
    source, _ = program(seed, size=size)
    _, found = solves(monkeypatch, source)
    for arrays, raw, levels, made in found:
        assert not no_worse(arrays, raw, levels, made), (seed, size, no_worse(arrays, raw, levels, made))


@pytest.mark.parametrize('seed', range(40))
@pytest.mark.parametrize('size', [1, Fraction(1, 10**7)], ids=['litres', 'tiny'])
def test_the_published_answer_is_never_worse_than_the_solvers_on_any_rank(monkeypatch, seed, size):
    published_never_worse(monkeypatch, seed, size)


@pytest.mark.deep
@pytest.mark.parametrize('seed', range(40, 600))
@pytest.mark.parametrize('size', [1, Fraction(1, 10**7)], ids=['litres', 'tiny'])
def test_more_published_answers_are_never_worse_than_the_solvers(monkeypatch, seed, size):
    published_never_worse(monkeypatch, seed, size)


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
    (the distance step splits what neither pipe asks for equally), and the polish once put both on
    their lower bound, which they are within 1e-6 L/h of: the tank's request unserved, and a
    normalized loss of 0 published as 1. Each change is now kept only where it serves the claim and
    the objective as the solver does, in any unit of volume and at smaller requests too."""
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


@pytest.mark.parametrize('supply', [0, 0.375])
@pytest.mark.parametrize('constraint', ['empty store', 'junction', 'directional capacity'])
def test_an_idle_served_fraction_keeps_a_tiny_supply_row(supply, constraint):
    # A fixed inlet supplies a part of the outlet's request. A third flow with
    # no open legs has a dimensionless fraction, held at zero.
    request = 2.0**-80
    inlet = supply * request
    rows = selection.Rows(3)
    balance = [-1, 1, 0]
    if constraint == 'empty store':
        rows.at_most(balance, 0)
    elif constraint == 'junction':
        rows.equal_to(balance, 0)
    else:
        rows.with_parts([-1, 0, 0], [(1, 1)], 0)
    target = [inlet, request, 0]
    claims = [[(np.array([0, 1, 0]), request)]]
    rates = selection.select(rows, [inlet, 0, 0], target, claims, [], target)
    assert tuple(rates) == (inlet, inlet, 0)


# ---- local sharing: every rank, the last included ------------------------------------------------------


def two_outlets():
    """A part of local sharing by hand: a store held at its top passes 2 L/h on to two outlets, `a`
    asking 1 L/h and `b` idle (its target zero), so `a + b == 2` and `a` is served in full. Rank 4 puts
    the rates nearest their targets on that row: (1.5, 0.5), at a squared distance of 0.5."""
    rows = selection.Rows(2)
    rows.equal_to([1.0, 1.0], 2.0)
    lower, upper, target = np.zeros(2), np.full(2, np.inf), np.array([1.0, 0.0])
    claims = [(np.array([1.0, 0.0]), 1.0)]  # a served in full keeps a >= 1 (rank 2)
    rows.at_least([1.0, 0.0], 1.0)
    return rows, lower, upper, target, claims


def test_local_sharing_gives_no_candidate_farther_from_the_targets_the_answers_place():
    """(1, 1) and (2, 0) hold the row and serve `a` in full, as the answer (1.5, 0.5) does, and are
    farther from the targets, at 1: neither takes the answer's place. A rounding of the answer by
    1e-13 does, as the snaps of roundoff after rank 4 do (`selection._kept`)."""
    rows, lower, upper, target, claims = two_outlets()
    answer = selection.nearest(rows, lower, upper, target, np.array([1.0, 1.0]), 2.0)
    assert answer == pytest.approx([1.5, 0.5], abs=1e-12)
    for candidate in ([1.0, 1.0], [2.0, 0.0], [1.25, 0.75]):
        found = selection._kept(rows, lower, upper, target, claims, answer, (np.array(candidate),))
        assert found is answer, candidate
    rounded = answer + np.array([1e-13, -1e-13])
    assert selection._kept(rows, lower, upper, target, claims, answer, (rounded,)) is rounded


def sharing(monkeypatch, seed, routes):
    """Each part of local sharing of a run of a random network (`test_local_sharing.network`): its
    rows of every rank, its bounds and targets, its claims, the answer of rank 4 and the published
    answer (`selection._kept`)."""
    found = []
    kept = selection._kept

    def spy(rows, lower, upper, target, claims, answer, candidates, *rest):
        made = kept(rows, lower, upper, target, claims, answer, candidates, *rest)
        found.append((rows, lower, upper, target, claims, answer, rest, np.array(made)))
        return made

    def published(rows, lower, upper, tiers, prefs, target, scales, measure):
        before = len(found)
        made = selection.select(rows, lower, upper, tiers, prefs, target, scales, measure)
        if len(found) == before:
            # A fully served feasible target needs no projection or rounding candidates.
            # Rank 2 fixes each served fraction to one. An alternative may exceed its
            # requested amount, but must keep that entire fraction on every tier.
            assert not prefs and np.array_equal(made, target)
            claims = [claim for tier in tiers for claim in tier]
            locked = copy(rows)
            locked.upper = rows.upper.copy()
            for a, wanted in claims:
                locked.at_least(a, wanted)
            assert selection._holds(locked, selection._plain(locked, lower, upper), made, target)
            found.append((locked, lower, upper, target, claims, target, (scales,), made))
        return made

    with monkeypatch.context() as observe:
        observe.setattr(selection, '_kept', spy)
        observe.setattr(local_network, 'select', published)
        source, _ = network(seed, routes)
        run(source, Configuration(Request(3)))
    return found


def distance(x, target):
    return float(np.sqrt(((x - target) ** 2).sum()))


def precision(x, target):
    """How far a rounding of x within the rows' precision (`numerics.SHARING_ROW` of the part's size)
    can move the root of its distance from the targets."""
    size = max(float(np.abs(x).max(initial=0.0)), float(np.abs(target).max(initial=0.0)))
    return float(np.sqrt(((SHARING_ROW * (size + np.abs(x))) ** 2).sum()))


def no_farther_in_local_sharing(monkeypatch, seed, routes):
    """The published answer of each part is the rank-4 answer's distance from the targets to its
    precision; and a point of the rows of every rank (equal on each rank before the distance) that is
    nearest other targets, and clearly farther from these, never takes the answer's place. Gives how
    many alternatives were farther."""
    rng = np.random.default_rng(seed)
    farther = 0
    for rows, lower, upper, target, claims, answer, rest, made in sharing(monkeypatch, seed, routes):
        near = distance(answer, target)
        assert abs(distance(made, target) - near) <= precision(answer, target), (seed, answer, made)
        size = max(1.0, float(np.abs(answer).max(initial=0.0)), float(np.abs(target).max(initial=0.0)))
        other = np.clip(answer + (rng.random(len(answer)) * 4 - 2) * (1.0 + np.abs(answer)), lower, upper)
        try:
            alternative = selection.nearest(rows, lower, upper, other, answer, size)
        except SimulationError:
            continue
        margin = 1000 * precision(answer, target) + 1e-3 * near
        if distance(alternative, target) > near + margin and selection._holds(
            rows, selection._plain(rows, lower, upper), alternative, target
        ):
            farther += 1
            chosen = selection._kept(rows, lower, upper, target, claims, answer, (alternative,), *rest)
            assert chosen is answer, (seed, answer, alternative)
    return farther


@pytest.mark.parametrize('routes', [False, True], ids=['flows', 'routes and legs'])
@pytest.mark.parametrize('seed', range(60))
def test_local_sharing_publishes_no_answer_farther_from_the_targets(monkeypatch, seed, routes):
    no_farther_in_local_sharing(monkeypatch, seed, routes)


@pytest.mark.deep
@pytest.mark.parametrize('routes', [False, True], ids=['flows', 'routes and legs'])
@pytest.mark.parametrize('seed', range(60, 600))
def test_more_parts_of_local_sharing_publish_no_answer_farther_from_the_targets(monkeypatch, seed, routes):
    no_farther_in_local_sharing(monkeypatch, seed, routes)


def test_the_alternatives_of_local_sharing_are_farther_on_many_networks(monkeypatch):
    """The rule above is not vacuous: many random networks have a part with an alternative that is
    farther from the targets, which is equal on every earlier rank."""
    found = 0
    for seed in range(30):
        with monkeypatch.context() as patched:
            found += no_farther_in_local_sharing(patched, seed, False) > 0
    assert found >= 5, found
