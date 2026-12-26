"""How long the answer of a declared solver is kept: each condition on which it rests ends it at its own time, one at its
limit from the start, one that comes to nothing, and one that is small beside the rest."""

from __future__ import annotations

import math

import numpy as np
import pytest

from napkin.model.compile import compile_text
from napkin.program.canonical import value_bytes
from napkin.program.checkpoint import Breakpoint
from tests.engine.random_programs import UNITS
from tests.engine.relations.running import stages, stopped
from tests.engine.relations.runs import Case, Engine
from trial import door, jets
from trial.decide import holding
from trial.margins import Holder, Margins

PAIR = """scenario "two flows of one solver"
    horizon 6 h
a:
    w: L = 400 L in [0 L,]
    flow f: this.w -> SINK
        request = {f}
{cap}    flow g: SOURCE -> this.w
        request = {g}
p:
    s1 = solver:
        solve_for:
            a.f.actual_rate
            a.g.actual_rate
        constraints:
            {row}
{objective}"""
FIRST = """        objective:
            minimize(({weight}) * max(0 L/h, a.g.request - a.g.actual_rate))
            minimize(max(0 L/h, a.f.request - a.f.actual_rate))
"""


def read(text, paths, times):
    """(what a run says at some times, why it stopped, and when)."""
    model = compile_text(text, UNITS)
    record = door.run(model.program, model.configuration)
    end = float(record.end)
    found = door.read(record, model.program, paths, [t for t in times if t <= end])
    return [each.values for each in found], record.failure, end


def pair(f, g, row, objective='', cap=''):
    return PAIR.format(f=f, g=g, row=row, objective=objective, cap=cap)


@pytest.mark.parametrize('limit', ['2 L/h', '2 L/h + (0.0001 L/h) * t / (1 h)'])
@pytest.mark.parametrize('weight', ['1 if t < 2 h else 0', 'max(0, 1 - t / (2 h))'])
def test_an_objective_whose_weight_comes_to_nothing(weight, limit):
    """While the weight is something, g has its request of 1 and f the rest of the limit; then f has its request of 2."""
    text = pair(
        '2 L/h', '1 L/h', f'a.f.actual_rate + a.g.actual_rate <= {limit}', FIRST.format(weight=weight)
    )
    (f,), failure, _ = read(text, ['a.f.actual_rate'], [1.0, 1.9, 2.1, 5.0])
    assert failure is None
    assert f == pytest.approx([1.0, 1.0, 2.0, 2.0], abs=2e-4)


def test_an_objective_whose_weight_begins():
    """The other way: nothing weighs g before 2 h."""
    row = 'a.f.actual_rate + a.g.actual_rate <= 2 L/h'
    text = pair('2 L/h', '1 L/h', row, FIRST.format(weight='max(0, t / (2 h) - 1)'))
    (f,), failure, _ = read(text, ['a.f.actual_rate'], [1.0, 1.999, 2.001, 5.0])
    assert failure is None
    assert f == pytest.approx([2.0, 2.0, 1.0, 1.0], abs=1e-9)


def test_a_claim_whose_request_grows_from_zero():
    """Fair sharing of 2 by the requests 3 and t^2: g = 2 t^2 / (t^2 + 3)."""
    row = 'a.f.actual_rate + a.g.actual_rate <= 2 L/h'
    times = [0.01, 0.5, 2.0, 5.5]
    (g,), failure, _ = read(
        pair('3 L/h', 'formula((1 L/h) * (t / (1 h)) * (t / (1 h)))', row), ['a.g.actual_rate'], times
    )
    assert failure is None
    assert g == pytest.approx([2 * t * t / (t * t + 3) for t in times], abs=1e-7)


def test_a_bell_that_begins_far_below_the_library():
    """The request begins at 3 exp(-15) of 3 and is 3 at 3 h, where each of the two has half of the limit."""
    bell = 'formula((3 L/h) * exp(-(t / (1 h) - 3) * (t / (1 h) - 3) / 0.25))'
    row = 'a.f.actual_rate + a.g.actual_rate <= 2 L/h'
    (g,), failure, _ = read(pair('3 L/h', bell, row), ['a.g.actual_rate'], [3.0])
    assert failure is None
    assert g == pytest.approx([1.0], abs=1e-7)


@pytest.mark.parametrize('large, small', [(1.0, 1.0), (1e6, 1e-6)])
def test_a_limit_that_is_small_beside_the_rest(large, small):
    """The limit of g falls below its request at 3 h, whatever flows beside it."""
    row = f'a.g.actual_rate <= ({2 * small!r} L/h) * (1 - t / (6 h))'
    text = pair(f'{large!r} L/h', f'{small!r} L/h', row).replace('400 L', f'{1e3 * large!r} L')
    (g,), failure, _ = read(text, ['a.g.actual_rate'], [2.99, 3.01, 4.5])
    assert failure is None
    assert [x / small for x in g] == pytest.approx([1.0, 2 * (1 - 3.01 / 6), 0.5], abs=1e-9)


@pytest.mark.parametrize('growth, end', [('t / (1 h)', 5.0), ('4.99 + t / (500 h)', 5.0)])
def test_a_row_that_cannot_hold_any_more_ends_the_run_there(growth, end):
    text = pair(
        '2 L/h', '1 L/h', f'a.f.actual_rate >= (1 L/h) * ({growth})', cap='        capacity = 5 L/h\n'
    )
    _, failure, stopped = read(text, ['a.f.actual_rate'], [])
    assert failure is not None
    assert end - 1e-9 <= stopped <= end + 1e-6


@pytest.mark.parametrize(
    'coefficient',
    ['t / (2 h) - 1', '1 - t / (2 h)', '(t / (2 h) - 1) * (t / (2 h) - 1)', '(t / (1 h)) * (t / (1 h))'],
)
def test_a_coefficient_that_passes_through_zero(coefficient):
    """c f + g <= 1 with both requests 2 and a capacity of 2 for f. Above zero the two are equal: 1 / (1 + c), up to
    their requests; else f has all of its own, and g the rest, 1 - 2 c."""
    row = f'({coefficient}) * a.f.actual_rate + a.g.actual_rate <= 1 L/h'
    text = pair('2 L/h', '2 L/h', row, cap='        capacity = 2 L/h\n')
    times = [1e-4, 0.5, 1.9, 1.9999, 2.0001, 2.1, 5.0]
    (f, g), failure, _ = read(text, ['a.f.actual_rate', 'a.g.actual_rate'], times)
    assert failure is None
    for t, one, other in zip(times, f, g):
        c = eval(coefficient.replace(' h)', ')').replace('t', repr(t)), {})
        want = (1 / (1 + c), 1 / (1 + c)) if c > 0 else (2.0, min(2.0, 1 - 2 * c))
        assert (one, other) == pytest.approx(want, abs=1e-7), t


def test_a_small_flow_begins_at_its_own_time():
    """The capacity 50000 t of the store of f comes to its request of 1.5e-5 at 3e-10 h, whatever flows beside it."""
    text = pair('50000 L/h', '0.000015 L/h', 'a.g.actual_rate <= (50000 L/h) * t / (1 h)').replace(
        '400 L', '1e7 L'
    )
    (f, g), failure, _ = read(text, ['a.f.actual_rate', 'a.g.actual_rate'], [1e-10, 1.0])
    assert failure is None
    assert f == pytest.approx([50000.0, 50000.0])
    assert g == pytest.approx([5e-6, 1.5e-5], abs=1e-12)


RING = """scenario "a ring that a solver decides, and one flow that it does not name"
    horizon 3 h
a:
    w: L = 5 L in [0 L,]
    flow supply: this.w -> j.w
        request = 1 L/h
b:
    w: L = 1 L in [0 L,]
    flow other: this.w -> {to}
        request = {request}
j:
    w: L = 0 L in [0 L, 0 L]
    flow there: this.w -> k.w
k:
    w: L = 0 L in [0 L, 0 L]
    flow back: this.w -> j.w
    flow out: this.w -> SINK
        request = 1 L/h
p:
    s1 = solver:
        solve_for:
            a.supply.actual_rate
            j.there.actual_rate
            k.back.actual_rate
            k.out.actual_rate
"""


@pytest.mark.parametrize('request_', ['0.1 L/h', 'formula((0.1 L/h) * (1 + t / (1 h)))'])
def test_a_solver_decides_a_ring_beside_a_flow_that_it_does_not_name(request_):
    """Any rate can go around the ring of j and k, so local sharing has no answer for it; it is asked only for `other`,
    which meets a tank between its bounds. The solver gives 1 through the ring and none around it."""
    paths = ['a.supply.actual_rate', 'j.there.actual_rate', 'k.back.actual_rate', 'k.out.actual_rate']
    (supply, there, back, out, other), failure, end = read(
        RING.format(to='a.w', request=request_), [*paths, 'b.other.actual_rate'], [0.5, 2.0]
    )
    assert failure is None and end == 3.0
    assert supply == there == out == pytest.approx([1.0, 1.0])
    assert back == pytest.approx([0.0, 0.0], abs=1e-9)
    assert other == pytest.approx([0.1, 0.1] if 't /' not in request_ else [0.15, 0.3])


ROUTE = """scenario "a junction with a route that a solver decides"
    horizon 3 h
a:
    w: L = 0.75 L in [0 L, 2 L]
    flow first: this.w -> j.w
    flow second: this.w -> k.w
b:
    w: L = 1 L in [0 L, 2 L]
    flow other: this.w -> a.w
        request = 0.1 L/h
j:
    w: L = 0 L in [0 L, 0 L]
    flow pipe: this.w -> k.w
    flow route: this.w <-> k.w
        request = 0.08 L/h
    flow use: this.w -> SINK
        request = 0.02 L/h
    flow spill: this.w -> SINK
k:
    w: L = 0 L in [0 L, 1.5 L]
    flow well: SOURCE -> this.w
p:
    s1 = solver:
        solve_for:
            a.first.actual_rate
            a.second.actual_rate
            j.pipe.actual_rate
            j.route.actual_rate
            j.use.actual_rate
            j.spill.actual_rate
            k.well.actual_rate
"""


def test_a_part_that_only_a_solver_decides_needs_no_local_sharing():
    """Local sharing has more than one answer for the flows of j and k, and `other` meets none of them. The solver
    serves the claims of 0.08 and 0.02 from the tank a, by 0.1 through `first`, and nothing else flows."""
    paths = ['a.first', 'a.second', 'j.pipe', 'j.route', 'j.use', 'j.spill', 'k.well', 'b.other']
    found, failure, end = read(ROUTE, [f'{path}.actual_rate' for path in paths], [1.0])
    assert failure is None and end == 3.0
    assert [v for (v,) in found] == pytest.approx([0.1, 0.0, 0.0, 0.08, 0.02, 0.0, 0.0, 0.1], abs=1e-9)


def test_a_coefficient_that_the_library_drops_and_that_does_not_matter():
    """g asks for nothing, and 4e-11 of the 0.1 that f asks is far below the limit of 1.6e-9."""
    text = pair('0.1 L/h', '0 L/h', 'a.g.actual_rate + 0.00000000004 * a.f.actual_rate <= 0.0000000016 L/h')
    (f, g), failure, _ = read(text, ['a.f.actual_rate', 'a.g.actual_rate'], [1.0])
    assert failure is None
    assert f == pytest.approx([0.1], rel=1e-12) and g == pytest.approx([0.0], abs=1e-18)


def test_a_margin_that_comes_back_from_past_its_edge():
    """A step whose first read is 1e-9 of it after its start: the margin is there at -0.6e-10, and at the start itself at
    -1.4e-10. It comes back, so it ends nothing."""
    slope, at = 0.077, np.asarray(jets.TIMES)
    states = [np.array([-1.366e-10 + slope * t]) for t in at]
    reads = iter(states)
    held = Margins(
        [Holder(lambda: next(reads), lambda some: (np.array(some), np.array([1e-12]), np.array([1e-7])))]
    )
    for _ in at:
        held.read()
    assert held.clear() and held.guards() == ([], {})


def test_a_run_goes_on_after_a_stop_beside_a_flow_that_the_solver_does_not_name():
    """What local sharing leaves out follows from the stocks on their bounds, so a resumed run finds it again."""
    moves = 'formula((0.1 L/h) * (1 + t / (1 h)))'
    event = """    tick = event():
        when t >= 1 h:
            this.tick.start()
        after 0 h:
            b.w += 1 L
"""
    text = RING.format(to='a.w', request=moves) + event
    model = compile_text(text, UNITS)
    whole = door.run(model.program, model.configuration)
    points = [Breakpoint(origin) for origin in stages(model.program)]
    stops, record = stopped(Case(text, {}, made=model), Engine(door), points)
    assert stops and value_bytes(record) == value_bytes(whole)


def test_a_level_whose_first_claim_begins_far_below_the_others():
    """f, g and h share the bell of 2.25 by their requests: the bell of 1.2, t^2 / 6 and 3. At 0.46 h, where the request
    of f begins to count, it is 1e-9."""
    bell = 'exp(-((t / (1 h)) - 4) * ((t / (1 h)) - 4) / 0.6)'
    text = pair(
        f'formula((1.2 L/h) * {bell})',
        'formula((1.5 L/h) * (t / (1 h)) * (t / (1 h)) / 9)',
        f'a.f.actual_rate + a.g.actual_rate + a.h.actual_rate <= (2.25 L/h) * {bell}',
    )
    text = text.replace('p:\n', '    flow h: this.w -> SINK\n        request = 3 L/h\np:\n')
    text = text.replace(
        '            a.g.actual_rate\n', '            a.g.actual_rate\n            a.h.actual_rate\n'
    )
    times = [1.0, 2.5, 4.0, 5.5]
    found, failure, _ = read(text, ['a.f.actual_rate', 'a.g.actual_rate', 'a.h.actual_rate'], times)
    assert failure is None
    for n, t in enumerate(times):
        size = math.exp(-((t - 4) ** 2) / 0.6)
        asked = [1.2 * size, t * t / 6, 3.0]
        level = min(1.0, 2.25 * size / sum(asked))
        assert [v[n] for v in found] == pytest.approx([level * a for a in asked], abs=1e-7)


def test_a_level_whose_first_claim_dies_away():
    """f, g and h share a limit by their requests. That of f is 1 at first and 3e-7 at 6 h: the answer rests on the same
    all along, so no step ends for it."""
    text = pair(
        'formula((1 L/h) * exp(-(t / (1 h)) * 2.5))',
        '0.8 L/h',
        'a.f.actual_rate + a.g.actual_rate + a.h.actual_rate <= (0.45 L/h) * (1.2 - t / (6 h))',
    )
    flow = '    flow h: this.w -> SINK\n        request = formula((0.5 L/h) * (1 - t / (2 h)) * (1 - t / (2 h)))\np:\n'
    text = text.replace('p:\n', flow)
    text = text.replace(
        '            a.g.actual_rate\n', '            a.g.actual_rate\n            a.h.actual_rate\n'
    )
    model = compile_text(text, UNITS)
    run = door.started(model.program, model.configuration)
    run.go()
    assert run.count['starts'] <= 2 and run.count['steps'] < 100
    times = [0.1, 1.0, 3.0, 5.9]
    found, failure, _ = read(text, ['a.f.actual_rate', 'a.g.actual_rate', 'a.h.actual_rate'], times)
    assert failure is None
    for n, t in enumerate(times):
        asked = [math.exp(-2.5 * t), 0.8, 0.5 * (1 - t / 2) ** 2]
        level = 0.45 * (1.2 - t / 6) / sum(asked)
        assert [v[n] for v in found] == pytest.approx([level * a for a in asked], abs=1e-7)


def test_an_equation_that_holds_ends_no_step_where_its_roundoff_moves():
    """The room of an equation is a size of roundoff, another at each read. What counts is that it holds at all."""
    room = 1e-12 * np.array([1.0, 1.4, 0.7, 1.2, 0.9, 1.6, 0.8, 1.1, 1.3])

    def margins(states):
        values, near, rough = holding(0.1 * np.array(states), np.array(states))
        return values[:, None], near[:1], rough[:1]

    reads = iter(room)
    held = Margins([Holder(lambda: next(reads), margins)])
    for _ in room:
        held.read()
    assert held.clear() and held.guards() == ([], {})
    values, near, _ = holding(np.array([1.2e-12]), np.array([1e-12]))
    assert values[0] < -near[0]


def test_a_margin_that_is_lost_between_two_steps():
    """An equation of a certificate that no longer holds at the first read, and that does not come back, ends the step at
    its start. A margin that nothing says to have held, as of a stock past its rest, ends none."""

    def margins(states):
        return np.array(states)[:, None], np.ones(1), np.full(1, 50.0)

    for known in (True, False):
        held = Margins([Holder(lambda: -100.0, margins, known=known)])
        for _ in jets.TIMES:
            held.read()
        assert held.clear() and len(held.guards()[0]) == known


def test_a_margin_that_comes_back_and_ends_later():
    """It is at -2e-10 at the start, comes back at once, and passes its edge at 0.8 of the step: there the step ends."""
    reads = iter([np.array([-2e-10 + t * (0.8 - t)]) for t in np.asarray(jets.TIMES)])
    held = Margins(
        [
            Holder(
                lambda: next(reads),
                lambda some: (np.array(some), np.full(1, 1e-12), np.full(1, 1e-7)),
                known=True,
            )
        ]
    )
    for _ in jets.TIMES:
        held.read()
    assert held.clear()
    assert len(held.guards()[0]) == 1
    assert held.edges[0] > 2e-10  # past where the margin is at the start


def test_a_claim_that_a_test_takes_out_of_a_limit():
    """The limit is 1.5 t^2 / 9. The objective serves k first: 0.5 (1.2 - t / 6). f, g and h share the rest until
    2 h. At 3 h, f is in the limit no more and has its request, 1.125; g and h share 1.5 - 0.5 * 0.35 by their requests of
    0.3 and 1, each with the part 3: a level of 1.325 / 3.9."""
    text = """scenario "a limit that loses a claim"
    horizon 6 h
a:
    w: L = 400 L in [0 L,]
b:
    w: L = 400 L in [0 L,]
        inflow.capacity = formula((2 L/h) * 1)
p:
    flow g: SOURCE -> a.w
        request = formula((0.3 L/h) * 1)
        capacity = 4 L/h
    flow f: a.w -> b.w
        request = formula((1.5 L/h) * (t / (1 h)) / 4)
    flow h: SOURCE -> b.w
        request = formula((1 L/h) * 1)
    flow k: b.w -> SINK
        request = formula((0.5 L/h) * (1.2 - (t / (1 h)) / 6))
    s1 = solver:
        solve_for:
            p.g.actual_rate
            p.f.actual_rate
            p.h.actual_rate
            p.k.actual_rate
        constraints:
            0.5 * p.k.actual_rate + 3 * p.g.actual_rate + 3 * p.h.actual_rate + (1 if t < 2 h else 0) * p.f.actual_rate <= (1.5 L/h) * (t / (1 h)) * (t / (1 h)) / 9
        objective:
            minimize(max(0 L/h, p.k.request - p.k.actual_rate))
"""
    found, failure, _ = read(text, [f'p.{n}.actual_rate' for n in 'gfhk'], [3.0])
    assert failure is None
    level = (1.5 - 0.5 * 0.35) / (3 * 0.3 + 3 * 1)
    assert [v for (v,) in found] == pytest.approx([0.3 * level, 1.125, level, 0.35], abs=1e-9)


def test_a_shortfall_that_ends_below_a_capacity():
    """A unit of f costs the limit of 5 less than one of g, so the objective serves f first, up to its capacity of 0.6.
    Its request, 2 exp(-t), is below that from ln(2 / 0.6) = 1.204 h on: f has only that then, and g has the rest."""
    text = pair(
        'formula((2 L/h) * exp(-(t / (1 h))))',
        '9 L/h',
        'a.f.actual_rate + (1.5 + t / (6 h)) * a.g.actual_rate <= 5 L/h',
        '        objective:\n            minimize(max(0 L/h, a.f.request - a.f.actual_rate)'
        ' + max(0 L/h, a.g.request - a.g.actual_rate))\n',
        '        capacity = 0.6 L/h\n',
    )
    times = [0.5, 1.0, 1.3, 2.0, 5.0]
    (f, g), failure, _ = read(text, ['a.f.actual_rate', 'a.g.actual_rate'], times)
    assert failure is None
    served = [min(0.6, 2 * math.exp(-t)) for t in times]
    assert f == pytest.approx(served, abs=1e-8)
    assert g == pytest.approx([(5 - a) / (1.5 + t / 6) for a, t in zip(served, times)], abs=1e-8)


def test_two_levels_that_come_to_share_a_limit():
    """At 0 h, f is in no limit of g. It fills its capacity, t / 6, which is the lower level until about 0.7 h. Then the
    limit t^2 / 9 f + g <= 0.5 gives both one level: 0.5 / (2 t^2 / 9 + 10) of their requests, 2 and 10."""
    text = pair(
        '2 L/h',
        '10 L/h',
        '((t / (1 h)) * (t / (1 h)) / 9) * a.f.actual_rate + a.g.actual_rate <= 0.5 L/h',
        cap='        capacity = formula((1 L/h) * (t / (1 h)) / 6)\n',
    )
    times = [0.3, 0.8, 2.0, 5.0]
    (f, g), failure, _ = read(text, ['a.f.actual_rate', 'a.g.actual_rate'], times)
    assert failure is None
    served = [min(t / 6, 2 * 0.5 / (2 * t * t / 9 + 10)) for t in times]
    assert served[0] == 0.3 / 6 and served[1] < 0.8 / 6
    assert f == pytest.approx(served, abs=1e-8)
    assert g == pytest.approx([0.5 - t * t / 9 * a for t, a in zip(times, served)], abs=1e-8)


def test_a_stock_that_stays_empty_ends_no_step():
    """k is empty, nothing comes in, and more than nothing is asked of it all along. That is no switch of its rates."""
    text = """scenario "a tank that stays empty"
    horizon 6 h
p:
    k: L = 0 L in [0 L,]
        outflow.request = formula((0.2 + t / (6 h)) * (1 L/h))
    f: L = 0.3 L in [0 L, 1 L]
        inflow.capacity = 0.05 L/h
    flow a: this.k -> this.f
        request = 0.05 L/h
    flow b: this.k -> SINK
        request = 0.2 L/h
        capacity = formula((0.5 + t / (6 h)) * (0.05 L/h))
"""
    (f,), failure, end = read(text, ['p.f'], [6.0])
    assert failure is None and end == 6.0 and f == pytest.approx([0.3], abs=1e-12)


def test_a_small_unknown_with_a_large_bound():
    """x may be 6e6, and only its row counts: x >= 1e-5 + 1e-5 (1 + t). Its own size says how near is near."""
    text = pair('2e-5 L/h', '1 L/h', 'x >= (1e-5 L/h) + (0.5 + t / (2 h)) * a.f.actual_rate')
    text = text.replace(
        '            a.g.actual_rate\n',
        '            a.g.actual_rate\n            x: L/h in [0 L/h, 6000000 L/h]\n',
        1,
    )
    (x,), failure, _ = read(text, ['p.s1.x'], [0.0, 1.0, 3.0])
    assert failure is None
    assert x == pytest.approx([2e-5, 3e-5, 5e-5], rel=1e-6)


def test_a_small_unknown_in_the_unit_of_a_large_one():
    """x is 0.0008 to its last digits beside a bound of 125,000 that gives it its unit, and f has the rest of the limit."""
    text = pair('800 L/h', '1 L/h', 'x == 0.0008 L/h')
    text = text.replace(
        '            a.g.actual_rate\n',
        '            a.g.actual_rate\n            x: L/h in [0 L/h, 125000 L/h]\n',
        1,
    ).replace(
        '            x == 0.0008 L/h\n',
        '            x == 0.0008 L/h\n            x + (1 + t / (6 h)) * a.f.actual_rate <= 300 L/h\n',
    )
    (x, f), failure, _ = read(text, ['p.s1.x', 'a.f.actual_rate'], [0.0, 3.0])
    assert failure is None
    assert x == pytest.approx([0.0008, 0.0008], rel=1e-12)
    assert f == pytest.approx([299.9992, 299.9992 / 1.5], rel=1e-9)
