"""Two rows of a declared solver that nearly tie (agent E's finding: a moving solver whose two bounds
meet failed "numerical in fair sharing, tier 0: no answer on the face that the earlier ranks left").

An objective's optimum is kept by pinning (`ranked.pin`): a row whose dual is not zero becomes an
equality on the side that it rests on. HiGHS holds a row to its feasibility tolerance (1e-7), so where
two rows of one unknown nearly tie, `u <= 2` and `u <= 2 - d` with d below that tolerance, it could
answer u = 2, the second row missed by d, and pin the first: the face was u = 2 against u <= 2 - d,
empty for the ranks after it, which hold their rows to the tightest tolerance. The rule: whatever the
gap between two rows, the answer is that of the tighter, and each later rank has a face to work on.

1. By hand: one flow that asks 10 L/h, `u <= 2` and `u <= 2 - d`, maximized: u = min(2, 2 - d), served
   the fraction u / 10, for gaps from zero to 1e-3 on either side, several a decade, the rows in either
   order, in any unit of the flow.
2. In a run: a provider's solver serves a pipe of a tank up to `want` and up to the tank's water over
   an hour, a moving solver. From 2 L both bounds meet at the start; the rate is then the water over
   an hour, so the tank holds 2 e^-t L. From 3 L the pipe carries 2 L/h to 0.5 h, where the bounds
   meet, then the water, 2 e^-(t - 0.5) L, until `want` falls to 1 L/h at 1 h: 1 L/h until the water
   is 1 L, at 1 + 2 e^-0.5 - 1 h, where they meet again, then e^-(t - that) L.
3. By the basis: HiGHS ends on a basis whose values meet the program to its tolerance, 1e-10 at its
   tightest, so the vertex of that basis can break a row by less (`kept.Kept.mend`). The fair program
   of a use that asks 1e-12 more than a supply of 0.1 gives (tests/engine/test_allocation_bound_band.py)
   on the basis with its level on its upper bound: the row of the store broken by 1e-12. One pivot of
   the dual simplex gives the exact optimum; where no pivot can, the run is no answer.
4. By roundoff: a zero that rows give is right to the roundoff of their terms, not of itself, so it
   breaks no bound (`kept.Kept._roundoff`; a feasible solver of 300 places stopped there).
"""

from __future__ import annotations

import math

import numpy as np
import pytest
import scipy.sparse as sp

from napkin.engine import read, run
from napkin.engine.solve import FLOW, NUMERICAL, OTHER, Problem, SolveFailure, Solver, ranked
from napkin.engine.solve.kept import AT_LOWER, AT_UPPER, BASIC, INF, OPTIMAL, Kept
from napkin.engine.solve.kept import Run as Numbers
from napkin.program.build import (
    SINK,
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
    value,
)
from napkin.program.config import Configuration, Request
from tests.engine.solve.forms import at_most, equal

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}
# Several gaps a decade from 1e-12 to 1e-6, and at the tight tolerance of HiGHS (1e-10). Gaps of 1.5
# to 2.5e-10 once passed the guard (`ranked.exact`), which measured the miss relative to the size of
# its row (3 here), and left the next rank an empty face; 1e-10 and 3e-9, the nearest gaps tested
# then, are either side of that window.
GAPS = sorted(
    {0.0, 0.9e-10, 1.1e-10, 1.2e-10, 1e-3}
    | {m * 10.0**e for e in range(-12, -5) for m in (1, 1.5, 2, 2.5, 3, 5, 7)}
)


def tie(gap, swapped=False, scale=1.0):
    """The problem by hand: a flow of target 10 (in units of `scale`), at most 2 and at most 2 - gap,
    maximized, with its claim."""
    problem = Problem()
    u = problem.unknown(('flow', 'pipe'), 0.0, np.inf, FLOW, 10.0 * scale, scale)
    rows = [('wanted', 2.0 * scale), ('left', (2.0 - gap) * scale)]
    for name, limit in reversed(rows) if swapped else rows:
        at_most(problem, name, {u: 1.0}, limit)
    problem.minimize({u: -1.0})
    problem.claim({u: 1.0}, 10.0 * scale, 0)
    return problem


@pytest.mark.parametrize('scale', [1.0, 1e-7, 1e4])
@pytest.mark.parametrize('swapped', [False, True], ids=['in order', 'swapped'])
@pytest.mark.parametrize('gap', [*GAPS, *(-gap for gap in GAPS[1:])])
def test_two_rows_that_nearly_tie_give_the_answer_of_the_tighter(gap, swapped, scale):
    answer = Solver().solve(tie(gap, swapped, scale))
    best = min(2.0, 2.0 - gap)
    assert answer.x[0] == pytest.approx(best * scale, rel=1e-9)
    assert answer.levels[0] == pytest.approx(best / 10, rel=1e-8)


def tank(water):
    """The plant of the module: a tank of `water` L whose pipe a moving solver serves."""
    b = Builder(UNITS)
    member = b.entity(
        'plant',
        value('w0', 'L', water, lower=0),
        value('want', 'L/h', 2),
        event('tick', after(q(1, 'h'), assign(this.want, q(1, 'L/h')))),
        flow('pipe', this.w0, SINK, request=q(10, 'L/h')),
    )
    b.entity(
        'provider',
        solver(
            'share',
            given('use', member.pipe),
            given('cap', member.want),
            given('left', member.w0),
            solve_for(local.use.actual_rate),
            constraint(local.use.actual_rate <= local.cap),
            constraint(local.use.actual_rate <= local.left / q(1, 'h')),
            maximize(local.use.actual_rate),
        ),
    )
    b.setup(start(named('plant').tick))
    return b.finish()


def by_hand(water, t):
    """The tank's water at t, worked by hand (see the module)."""
    if water == 2:
        return 2 * math.exp(-t)
    if t <= 0.5:
        return 3 - 2 * t
    at_one = 2 * math.exp(-0.5)
    if t <= 1:
        return 2 * math.exp(-(t - 0.5))
    meet = 1 + at_one - 1
    if t <= meet:
        return at_one - (t - 1)
    return math.exp(-(t - meet))


@pytest.mark.parametrize('water', [2, pytest.param(3, marks=pytest.mark.deep)])
def test_a_moving_solver_whose_two_bounds_meet_goes_on_with_the_tighter(water):
    """To 1 h from 2 L, and to 1.3 h from 3 L, past both meetings (a solve at each trial state of a
    curve is slow: the second takes about ten seconds)."""
    program = tank(water)
    horizon = {2: 1, 3: 1.3}[water]
    record = run(program, Configuration(Request(horizon)))
    assert record.failure is None, record.failure.detail('message')
    times = [t for t in (0.25, 0.5, 0.75, 1, 1.1, 1.25, 1.3) if t <= horizon]
    found = read(record, program, ['plant.w0'], times)[0].values
    for t, value_ in zip(times, found, strict=True):
        assert value_ == pytest.approx(by_hand(water, t), rel=1e-5, abs=1e-7), (t, value_)


REQUEST = 0.100000000001  # the use's request (L/h): 1e-12 more than the supply's 0.1


def on(kept, columns, rows):
    """The numbers of the basis (columns, rows) of `kept`, as a run of HiGHS that ended on it gives
    them (`kept.Kept.run`)."""
    numbers = Numbers(OPTIMAL, 0)
    kept._vertex(numbers, columns, rows)
    numbers.missed, numbers.missed_by = kept._missed(numbers.x, numbers.row_value)
    return numbers


def store(basis):
    """The fair program of the module's third part, on the basis `basis` ((columns, rows) statuses):
    max t with use - REQUEST t >= 0 (the claim), use - supply <= 0 (the store), supply at 0.1, t at
    most one; its columns supply, use, t. Gives the instance and the numbers of the basis."""
    A = sp.csr_array([[-1.0, 1.0, 0.0], [0.0, 1.0, -REQUEST]])
    kept = Kept(A, [-INF, 0.0], [0.0, INF], [0.1, 0.0, -INF], [0.1, INF, 1.0], cost=[0.0, 0.0, -1.0])
    return kept, on(kept, *basis)


def test_a_basis_whose_vertex_breaks_a_row_goes_to_the_exact_optimum():
    """The level t on its upper bound and the store's row basic: use = request, the row broken by
    1e-12. The row leaves onto its bound and t enters: use = supply = 0.1, t = 0.1 / request, and each
    dual has the sign of its bound. The instance holds the new basis."""
    kept, numbers = store(([AT_LOWER, BASIC, AT_UPPER], [BASIC, AT_LOWER]))
    assert numbers.x.tolist() == [0.1, REQUEST, 1.0]
    assert numbers.row_value[0] > 0.0  # the store's row, broken
    mended = kept.mend(numbers)
    assert (mended.columns.tolist(), mended.rows.tolist()) == ([AT_LOWER, BASIC, BASIC], [AT_UPPER, AT_LOWER])
    assert mended.x.tolist() == [0.1, 0.1, 0.1 / REQUEST]
    assert mended.row_value.tolist() == [0.0, 0.0]
    assert mended.y[0] < 0.0 < mended.y[1]  # the store's row on its upper side, the claim on its lower
    assert kept.basis() == (mended.columns.tolist(), mended.rows.tolist())
    assert ranked.exact(kept, kept.run(), 'fair sharing, tier 1').x.tolist() == [0.1, 0.1, 0.1 / REQUEST]


def test_a_basis_that_meets_its_program_stays():
    kept, numbers = store(([AT_LOWER, BASIC, BASIC], [AT_UPPER, AT_LOWER]))
    assert kept.mend(numbers) is numbers
    assert numbers.x.tolist() == [0.1, 0.1, 0.1 / REQUEST]


def test_a_vertex_that_no_pivot_can_mend_is_no_answer():
    """At most 0.1 and at least 0.1 + 1e-12 (within HiGHS's tolerance of each other): no basis meets
    both, and no pivot can move the broken row toward its bound."""
    A = sp.csr_array([[1.0], [1.0]])
    kept = Kept(A, [-INF, REQUEST], [0.1, INF], [0.0], [INF], cost=[1.0])
    numbers = on(kept, [BASIC], [BASIC, AT_LOWER])
    assert numbers.missed_by < 1e-11  # within each tolerance of HiGHS
    assert kept.mend(numbers) is None
    with pytest.raises(SolveFailure) as caught:
        ranked.exact(kept, numbers, 'objective 1')
    assert (caught.value.name, caught.value.step) == (NUMERICAL, 'objective 1')
    assert 'no pivot of the dual simplex mends it' in str(caught.value)


def passed_on(count, fair):
    """`count` flows in a row that each pass on what the first gets, which is 0.3 - 0.1 * 3: zero but for the
    roundoff of 0.3. An objective maximizes the last one, or fair sharing serves it (`fair`)."""
    problem = Problem()
    a = problem.unknown('a', 0.0, 9.0, OTHER, 0.0, 1.0)
    first = problem.unknown(('flow', 0), -INF, INF, FLOW, 1.0, 1.0)
    equal(problem, 'a', {a: 1.0}, 3.0)
    equal(problem, 'first', {first: 1.0, a: 0.1}, 0.3)
    for k in range(1, count):
        here = problem.unknown(('flow', k), 0.0, INF, FLOW, 1.0, 1.0)
        equal(problem, ('pass', k), {here: 1.0, here - 1: -1.0}, 0.0)
    if fair:
        problem.claim({here: 1.0}, 1.0, 0)
    else:
        problem.minimize({here: -1.0})
    return problem


@pytest.mark.parametrize('fair', [False, True], ids=['objective', 'fair sharing'])
@pytest.mark.parametrize('count', [2, 5, 100])
def test_a_zero_is_right_to_the_roundoff_of_what_gives_it(count, fair):
    """Each flow of the row is zero to 3e-17, which is far more than a part of its own size: the roundoff of a sum
    is that of its terms, so no bound is broken, and the solve does not stop."""
    answer = Solver().solve(passed_on(count, fair))
    assert np.abs(answer.x[1:]).max() < 1e-9  # the precision of the distance steps
    if fair:
        assert answer.levels.tolist() == [0.0]


@pytest.mark.parametrize('count', [1, 3])
@pytest.mark.parametrize('request_', [1e-7, 2e-9, 1e-9])
def test_a_request_at_the_tolerance_of_its_limit_is_served(request_, count):
    """A request far below the capacity of 1 is served in full. At 1e-9 of it, a row of a program breaks its bound at a
    basis that holds no column: the size of its roundoff is then a sum of no terms."""
    problem = Problem()
    for k in range(count):
        flow = problem.unknown(('flow', k), 0.0, INF, FLOW, 1.0, 1.0)
        at_most(problem, ('limit', k), {flow: 1.0}, 1.0)
        problem.claim({flow: 1.0}, request_)
    assert Solver().solve(problem).levels == pytest.approx(1.0)
