"""A connected set that goes to the solver takes steps longer than the step cap, and the engine reads
each such step inside (`napkin/engine/continuous/integrate.py`, the check interval; docs/engine/methods.md,
"Integration tolerances"). Each model is a table of cells, each cell one component of the continuous engine,
or a few entities beside a set that stops the run.

The oracles are closed forms, from the numbers that each test writes into its table:

- `y' = -p y²` from `y0` is `y0 / (1 + p y0 t)`: it comes to a mark `m` at `(1/m - 1/y0) / p`;
- a rate that is a pulse `exp(-((t - c) / w)²)` adds the area of the pulse, `w √π`;
- `y' = -k (1 + y²)` from `y0` is `tan(atan(y0) - k t)`: it is at zero at `atan(y0) / k`;
- `y' = -p y (0.4 - r t)` from `y0` is `y0 exp(-p (0.4 t - r t² / 2))`, and its rate is below zero
  from `0.4 / r` on;
- `y' = -out - k y` from 1 is `(1 + r) e^(-k t) - r`, with `r = out / k`: it is at zero at
  `ln((1 + r) / r) / k`;
- a chain of two decays, `feed -> level -> out` at the rates `a` and `b`, gives the level
  `a / (b - a) (e^(-a t) - e^(-b t))`, with its peak at `ln(b / a) / (b - a)`;
- `x' = -x / 1000 h` from 1 is `e^(-t / 1000 h)`, and two tanks that fill at `(10 - w) / 1 h` under a
  limit of 8 an hour on both fill at 4 an hour each to 1.5 h, then as `10 - 4 e^(1.5 h - t)`.

Each test also states the property that makes it a test of the long steps: the solver took fewer
steps than the run has caps, or one of its steps holds the times that the test is about.
"""

import math
from dataclasses import replace
from itertools import pairwise

import pytest
from scipy.optimize import brentq

from napkin.engine import read, run
from napkin.engine.timeline import Plan, Run
from napkin.program import build
from napkin.program.build import (
    SINK,
    SOURCE,
    Builder,
    constraint,
    flow,
    formula,
    fsum,
    given,
    ifelse,
    input_,
    local,
    q,
    solve_for,
    solver,
    t,
    this,
    value,
)
from napkin.program.config import Configuration, Numerics, Request
from napkin.program.record import Key

UNITS = {'h': {'time': 1}, 'day': ({'time': 1}, 24)}
DAY = 24.0


def cells(parts, rows, total=None):
    """A program of a table of cells, each with `parts`, and the sum of the field `total` over them."""
    b = Builder(UNITS)
    cell = b.template('Cell', *parts)
    b.table('cells', cell, rows)
    if total is not None:
        b.root(value('total', '', formula(fsum(cell.instances.__getattr__(total)))))
    return b.finish()


def configured(hours):
    return Configuration(Request(hours))


def at(record, program, path, *times):
    (reading,) = read(record, program, [path], [float(time) for time in times])
    return reading.values


def moving_pieces(record, field, rows):
    """The pieces of the record in which the value `field` of the cells of `rows` moves: each step of
    the solver gives one piece at least where the value moves, a curve, and no two pieces of curves
    join (`record.py`), so the count of these pieces is no less than the count of the steps in which
    the values move."""
    pieces = [piece for row in rows for piece in record.history(Key(f'cells[{row}]', (field,))).pieces]
    return [piece for piece in pieces if piece.curve is not None]


# ---- a crossing in a long quiet time ------------------------------------------------------------------


def test_a_crossing_in_a_long_quiet_time_is_where_the_closed_form_puts_it_with_far_fewer_steps_than_caps():
    """Each cell falls as `y0 / (1 + p y0 t)` while it is above its mark, and holds there: the fall
    stops where the rate's branch changes, after more than 120 days. The level moves slowly there
    (it loses a hundredth of itself in a day), so the solver takes steps of many caps. What each cell
    lost is what it had above the mark."""
    starts, pace, mark = [0.9, 0.5, 0.31], 0.37, 0.02
    fall = ifelse(this.level > this.mark, this.pace * this.level * this.level, q(0, '1/day'))
    parts = (
        input_('pace', '1/day', pace),
        input_('initial', '', 0.5),
        input_('mark', '', mark),
        value('level', '', this.initial, scale=1),
        value('gone', '', 0, scale=1),
        flow('fade', this.level, this.gone, request=formula(fall)),
    )
    program = cells(parts, [{'initial': start} for start in starts])
    record = run(program, configured(200 * DAY))
    assert record.failure is None
    times = [(1 / mark - 1 / start) / pace * DAY for start in starts]
    # A relative level error of 'part' at the mark corresponds to part * mark / (pace * mark²) days.
    part = 200 * 1e-9
    slack = part * mark / (pace * mark * mark) * DAY
    for row, (start, when) in enumerate(zip(starts, times)):
        pieces = record.history(Key(f'cells[{row}]', ('level',))).pieces
        assert min(abs(piece.t - when) for piece in pieces) <= slack
        half = when / 2
        assert at(record, program, f'cells[{row}].level', half) == pytest.approx(
            [start / (1 + pace / DAY * start * half)], rel=part
        )
    lost = [at(record, program, f'cells[{row}].gone', 200 * DAY)[0] for row in range(len(starts))]
    assert lost == pytest.approx([start - mark for start in starts], rel=part)
    assert 0 < len(moving_pieces(record, 'level', range(len(starts)))) < sum(times) / 4


# ---- a short pulse in a long quiet time ---------------------------------------------------------------


@pytest.mark.parametrize('method', [None, 'sparse'], ids=['component', 'sparse'])
def test_a_short_pulse_of_a_rate_in_a_long_quiet_time_is_not_jumped_over(method):
    """The rate of each cell is a pulse of a tenth of an hour, or half of that, at one time of 42
    days, and nothing else: the cell ends at the area of its pulse. Before its pulse a cell does not
    move, so the solver takes steps of many caps there, and a step over the pulse reads the rate at
    no time inside it. The engine reads the rate at each half of a cap inside a long step and does
    not use the step. The pulses are at a whole cap, at a half, between the two, early in the run;
    the last one is narrow, and in the middle between two whole caps. The area of each cell says that
    no pulse is jumped over, on each method (the step cap has one meaning: `loop.Cap`)."""
    pulses = [(500.25, 0.1), (500.0, 0.1), (499.75, 0.1), (123.4, 0.1), (700.5, 0.05)]
    rate = build.call('exp', -(((t - this.center) / this.width) ** 2)) * q(1, '1/h')
    parts = (
        input_('center', 'h', 500),
        input_('width', 'h', 0.1),
        value('filled', '', 0, scale=1),
        flow('burst', SOURCE, this.filled, request=formula(rate)),
    )
    program = cells(parts, [{'center': center, 'width': width} for center, width in pulses], total='filled')
    areas = [width * math.sqrt(math.pi) for _, width in pulses]
    record = run(program, replace(configured(42 * DAY), method=method))
    found = [at(record, program, f'cells[{row}].filled', 42 * DAY)[0] for row in range(len(pulses))]
    assert found == pytest.approx(areas, rel=1e-6)
    assert at(record, program, 'total', 42 * DAY) == pytest.approx([sum(areas)], rel=1e-7)


@pytest.mark.parametrize('method', [None, 'sparse'], ids=['component', 'sparse'])
def test_a_short_pulse_of_a_rate_that_reads_a_moving_level_is_not_jumped_over(method):
    """The pulses of the test above, of a level that rises at 1 h/h from 0 h in place of the time: the
    rate reads a store, so no guard of the rates of the clock sees the pulse between the points of a
    step (`rate_guard`). Only the field at each half of the cap inside a long step sees it, on each
    method (`loop.Cap`). The area of each cell is that of its pulse."""
    pulses = [(500.25, 0.1), (500.0, 0.1), (499.75, 0.1), (123.4, 0.1), (700.5, 0.05)]
    rate = build.call('exp', -(((this.level - this.center) / this.width) ** 2)) * q(1, '1/h')
    parts = (
        input_('center', 'h', 500),
        input_('width', 'h', 0.1),
        value('level', 'h', 0, scale=1),
        value('filled', '', 0, scale=1),
        flow('rise', SOURCE, this.level, request=q(1, 'h/h')),
        flow('burst', SOURCE, this.filled, request=formula(rate)),
    )
    program = cells(parts, [{'center': center, 'width': width} for center, width in pulses], total='filled')
    areas = [width * math.sqrt(math.pi) for _, width in pulses]
    record = run(program, replace(configured(42 * DAY), method=method))
    found = [at(record, program, f'cells[{row}].filled', 42 * DAY)[0] for row in range(len(pulses))]
    assert found == pytest.approx(areas, rel=1e-6)


# ---- a bound inside a long step ------------------------------------------------------------------------


def test_a_level_that_reaches_its_bound_inside_a_long_step_is_held_there_from_the_closed_form_time():
    """The level of a cell falls as `tan(atan(y0) - k t)` and is at zero, its lower bound, at
    `atan(y0) / k`: 400 h for the slowest cell. The solver takes steps of tens of hours there; the
    level stays on its bound from that time, and what the cell lost is its start."""
    start = 0.5
    paces = [math.atan(start) / hours for hours in (400.0, 300.0, 395.0)]
    parts = (
        input_('pace', '1/h', 0.001),
        value('level', '', start, lower=0, scale=1),
        value('gone', '', 0, scale=1),
        flow('drain', this.level, this.gone, request=formula(this.pace * (1 + this.level * this.level))),
    )
    program = cells(parts, [{'pace': pace} for pace in paces], total='gone')
    record = run(program, configured(40 * DAY))
    assert record.failure is None
    for row, pace in enumerate(paces):
        zero = math.atan(start) / pace
        before = [0.25 * zero, 0.5 * zero, 0.9 * zero]
        assert at(record, program, f'cells[{row}].level', *before) == pytest.approx(
            [math.tan(math.atan(start) - pace * when) for when in before], rel=1e-7
        )
        assert at(record, program, f'cells[{row}].level', zero + 1, 40 * DAY) == pytest.approx(
            [0, 0], abs=1e-9
        )
    assert at(record, program, 'total', 40 * DAY) == pytest.approx([3 * start], rel=1e-9)
    steps = moving_pieces(record, 'level', range(len(paces)))
    assert 0 < len(steps) < sum(math.atan(start) / pace for pace in paces) / 4


def test_a_flow_whose_rate_goes_below_zero_inside_a_long_step_stops_the_run():
    """The drain of a cell has the rate `p y (0.4 - r t)`: it is below zero from `0.4 / r` hours on,
    and a flow cannot ask a rate below zero. With `r` of 0.0003 an hour that time is after the 30
    days of the run: the run ends, and the level is `y0 exp(-p (0.4 t - r t² / 2))`. With `r` of
    0.001 an hour the time is 400 h, in the middle of a step of tens of hours: the run stops where the
    request leaves its band below zero, to the crossing tolerance (docs/design/decisions.md, change 48),
    and its record names the flow. The floor of the request is `p` (the literal factor times the scales
    of 1 of the level and of `other`), so its band is 1e-9 p, and the request falls at `p r y(400 h)`
    an hour there: it breaches 1e-9 / (r y(400 h)) = 2.2e-6 h after 400 h."""
    pace, hours = 0.001, 30 * DAY
    parts = (
        input_('rise', '1/h', 0.0003),
        value('level', '', 0.5, scale=1),
        value('gone', '', 0, scale=1),
        value('other', '', 0, scale=1),
        flow('fill', SOURCE, this.other, request=this.rise),
        flow(
            'drain', this.level, this.gone, request=formula(q(pace, '1/h') * this.level * (0.4 - this.other))
        ),
    )
    rises = [0.0003, 0.0002, 0.00041]
    assert all(0.4 / rise > hours for rise in rises)
    program = cells(parts, [{'rise': rise} for rise in rises], total='gone')
    record = run(program, configured(hours))
    assert record.failure is None
    levels = [0.5 * math.exp(-pace * (0.4 * hours - rise * hours * hours / 2)) for rise in rises]
    found = [at(record, program, f'cells[{row}].level', hours)[0] for row in range(len(rises))]
    assert found == pytest.approx(levels, rel=200 * 1e-9)
    assert 0 < len(moving_pieces(record, 'level', range(len(rises)))) < 3 * hours / 4
    below = cells(parts, [{'rise': 0.0003}, {'rise': 0.001}])
    record = run(below, configured(hours))
    assert record.failure.detail('kind') == 'bad_setting'
    assert 'cells[1].drain' in record.failure.detail('message')
    level = 0.5 * math.exp(-pace * (0.4 * 400 - 0.001 * 400 * 400 / 2))
    breach = 400 + Numerics().comparison_factor / (0.001 * level)
    assert abs(record.failure.t - breach) <= Numerics().crossing


@pytest.mark.parametrize('method', [None, 'sparse'], ids=['component', 'sparse'])
def test_a_capacity_that_goes_below_zero_inside_a_long_step_stops_the_run_where_it_does(method):
    """The capacity of the fill of a cell is `1 - t / 400 h` an hour, below its request: it is zero at
    400 h, and a capacity below zero by more than its band stops the run (docs/design/decisions.md,
    change 50). Its band is 1e-9 times its floor, 0.0025 /h from its term `t / 400 h`, so it leaves the
    band at 400 h + 1e-9 h; inside the band it counts as zero. Inside its steps of tens of hours the
    solver tries states past that time. A trial state never stops a run (`loop.accept_step`): the step
    is made again, shorter, and the run stops at 400 h + 1e-9 h, to the crossing tolerance, where the
    level is the integral of the capacity, `t - t² / 800 h` = 200."""
    capacity = formula(q(1, '1/h') * (1 - t / q(400, 'h')))
    parts = (
        value('level', '', 0, scale=1),
        flow('fill', SOURCE, this.level, request=q(10, '1/h'), capacity=capacity),
    )
    program = cells(parts, [{}])
    record = run(program, replace(configured(30 * DAY), method=method))
    assert record.failure.detail('kind') == 'bad_setting'
    assert 'cells[0]' in record.failure.detail('message')
    assert record.failure.t == pytest.approx(400, abs=Numerics().crossing)
    assert at(record, program, 'cells[0].level', record.failure.t) == pytest.approx([200], rel=1e-9)


@pytest.mark.parametrize('method', [None, 'sparse'], ids=['component', 'sparse'])
def test_a_flow_is_drawn_from_the_states_before_a_bound_that_the_level_reaches_inside_a_long_step(method):
    """Each cell moves `out` an hour out of its level and leaks `k` times the level: the level is
    `(1 + r) e^(-k t) - r`, with `r = out / k`, until zero, its lower bound, at `ln((1 + r) / r) / k`.
    Its scale is large, so the solver takes steps of up to hours, and the step that holds the zero
    tries states past it, where the leak asks a rate below zero, which counts as zero there
    (`engine.requests`). The run keeps that step only to the zero and takes it again to there
    (`loop.accept_step`), so the record draws the leak from states before the zero: `k` times the
    level, to ten times `k` times the absolute tolerance of the level (1e-10 of its scale), as the step
    taken again can find its own zero just before its end, by what the two solutions differ, and count
    the leak as zero at its last node. Drawn through the nodes of the whole step, it missed that by
    6e-4 to 9e-4 times `k`."""
    paces = [(0.1, 1.0), (0.2, 0.5), (0.05, 0.3), (0.3, 2.0)]
    scale = 1e4
    parts = (
        input_('pace', '1/h', 0.1),
        input_('out', '1/h', 1),
        value('level', '', 1, lower=0, scale=scale),
        value('moved', '', 0, scale=scale),
        value('lost', '', 0, scale=scale),
        flow('move', this.level, this.moved, request=this.out),
        flow('leak', this.level, this.lost, request=formula(this.pace * this.level)),
    )
    program = cells(parts, [{'pace': pace, 'out': out} for pace, out in paces])
    record = run(program, replace(configured(6), method=method))
    assert record.failure is None
    for row, (pace, out) in enumerate(paces):
        ratio = out / pace
        zero = math.log((1 + ratio) / ratio) / pace
        before = [part * zero for part in (0.5, 0.9, 0.99, 0.999)]
        levels = at(record, program, f'cells[{row}].level', *before)
        assert at(record, program, f'cells[{row}].leak.actual_rate', *before) == pytest.approx(
            [pace * level for level in levels], abs=10 * pace * Numerics().atol_factor * scale
        )
        assert at(record, program, f'cells[{row}].level', zero + 1) == pytest.approx([0], abs=1e-12)
    starts = [piece.t for piece in moving_pieces(record, 'level', [2])]
    assert max(later - earlier for earlier, later in pairwise(starts)) > 1


# ---- a run that stops while another set is inside its step -----------------------------------------------


STOP = 10 * math.log(10 / 7.8)  # where the request of `b.fill` goes below zero


def stopped_beside(beside, method=None):
    """A run of `a` and `b` and of the sets that `beside` adds (a function of the builder) to 3 h. `a`
    drains as `a / 10 h` from 10, and the fill of `b` asks `(a - 7.8) / 1 h`, below zero from `STOP` on:
    the run stops there."""
    b = Builder(UNITS)
    a = b.entity(
        'a',
        value('level', '', 10, scale=1),
        flow('drain', this.level, SINK, request=formula(this.level / q(10, 'h'))),
    )
    b.entity(
        'b',
        value('level', '', 0, scale=1),
        flow('fill', SOURCE, this.level, request=formula((a.level - 7.8) / q(1, 'h'))),
    )
    beside(b)
    program = b.finish()
    record = run(program, replace(configured(3), method=method))
    assert record.failure.detail('kind') == 'bad_setting'
    assert record.failure.t == pytest.approx(STOP, abs=1e-3)
    return program, record


def recorded_to_the_stop(program, record, path, closed, *times):
    """The last piece of the history of `path` is a curve that reaches the stop, and the record gives
    `closed` (its closed form) at `times` and at the stop."""
    stop = float(record.failure.t)
    owner, field = path.split('.')
    last = record.history(Key(owner, (field,))).pieces[-1]
    assert last.curve is not None and last.t + last.curve.length >= stop * (1 - 1e-12)
    found = at(record, program, path, *times, stop)
    assert found == pytest.approx([closed(when) for when in (*times, stop)], rel=1e-6)


@pytest.mark.parametrize('method', [None, 'sparse'], ids=['component', 'sparse'])
def test_a_set_inside_its_step_when_another_set_stops_the_run_is_recorded_to_the_stop(method):
    """Beside the stop, `slow` drains as `e^(-t / 1000 h)` in steps of hours: when the run stops, it stands
    inside a step that ends after the stop. It books the step to the stop, as a cut does: its record
    reaches the stop, and what the record gives there is what the run made, not a piece read past the
    end of its record."""

    def slow(b):
        b.entity(
            'slow',
            value('x', '', 1, scale=1),
            flow('out', this.x, SINK, request=formula(this.x / q(1000, 'h'))),
        )

    program, record = stopped_beside(slow, method)
    recorded_to_the_stop(program, record, 'slow.x', lambda when: math.exp(-when / 1000), STOP / 2)


def test_a_moving_solver_inside_its_segment_when_another_set_stops_the_run_is_recorded_to_the_stop():
    """Beside the stop, two tanks fill toward 10 at `(10 - water) / 1 h`, at most 6 an hour each and 8 an
    hour together, which a declared solver shares: 4 an hour each to 1.5 h, then `10 - 4 e^(1.5 h - t)`,
    in one segment of the solver that ends after the stop. The solver books its segment to the stop and
    records it there, as at a moment."""

    def tanks(b):
        filled = [
            b.entity(
                f'tank{k}',
                value('water', '', 0, scale=1),
                flow(
                    'fill',
                    SOURCE,
                    this.water,
                    request=formula((10 - this.water) / q(1, 'h')),
                    capacity=q(6, '1/h'),
                ),
            )
            for k in range(2)
        ]
        rates = [getattr(local, f'f{k}').actual_rate for k in range(2)]
        b.entity(
            'provider',
            solver(
                'share',
                *[given(f'f{k}', tank.fill) for k, tank in enumerate(filled)],
                *[solve_for(rate) for rate in rates],
                constraint(rates[0] + rates[1] <= q(8, '1/h')),
            ),
        )

    def water(when):
        return 4 * when if when <= 1.5 else 10 - 4 * math.exp(1.5 - when)

    program, record = stopped_beside(tanks)
    recorded_to_the_stop(program, record, 'tank0.water', water, 1.0, 2.0)


# ---- a value over a mark for a time that is shorter than a step ------------------------------------------


def test_a_value_that_is_over_a_mark_only_for_a_short_time_is_read_there():
    """The level of a chain of two slow decays rises to a peak after 130 days and falls again. A
    mark at two parts in a million below the peak is under the level for 12.6 hours. The rates are
    linear in the stores, so the continuous engine gives the whole run as one segment of the matrix
    exponential: no step of a solver can jump over that time. The reader reads the level at the peak
    and at the two times at which it is at the mark, as the closed form has them, and a yes/no
    formula over the mark is true at the peak and false a day before and after."""
    enter, leave = 0.0004, 0.00025

    def level(when):
        return enter / (leave - enter) * (math.exp(-enter * when) - math.exp(-leave * when))

    peak = math.log(leave / enter) / (leave - enter)
    mark = level(peak) * (1 - 2e-6)
    over = brentq(lambda when: level(when) - mark, 0.0, peak, xtol=1e-12)
    under = brentq(lambda when: level(when) - mark, peak, 300 * DAY, xtol=1e-12)
    parts = (
        input_('mark', '', 0.3),
        value('feed', '', 1, scale=1),
        value('level', '', 0, scale=1),
        value('out', '', 0, scale=1),
        value('high', build.BOOL, formula(this.level >= this.mark)),
        flow('come', this.feed, this.level, request=formula(q(enter, '1/h') * this.feed)),
        flow('go', this.level, this.out, request=formula(q(leave, '1/h') * this.level)),
    )
    program = cells(parts, [{'mark': mark}])
    made = Run(Plan.of(program, configured(300 * DAY)))
    record = made.run()
    assert {connected.way for connected, _ in made.ways.sets.values()} == {'component'}
    assert at(record, program, 'cells[0].level', peak, over, under) == pytest.approx(
        [level(peak), mark, mark], rel=1e-8
    )
    assert at(record, program, 'cells[0].high', peak, over - DAY, under + DAY) == (True, False, False)
    assert under - over > 1.0


def test_a_linear_chain_of_three_compartments_is_its_closed_form_and_quick():
    """a -> b -> c -> SINK at 1, 1/2 and 1/3 an hour, from 100 at a: the Bateman equations give
    a = 100 e^-t, b = 200 (e^(-t/2) - e^-t), c = 50 (3 e^-t - 12 e^(-t/2) + 9 e^(-t/3)). The segment
    is a matrix exponential, which the record reads at each point of its fits: SciPy's took 4 to 10
    ms for this 4 x 4 matrix on several BLAS threads, and the run 9 to 12 s; the engine's own takes
    microseconds (`continuous/kernels.expm`), and agrees with SciPy's to rounding."""
    import time

    import numpy as np
    from scipy.linalg import expm as scipy_expm

    from napkin.engine.continuous.kernels import expm

    b = Builder({'h': {'time': 1}, 'L': {'volume': 1}})
    b.entity(
        'chain',
        value('a', 'L', 100, lower=0),
        value('b', 'L', 0, lower=0),
        value('c', 'L', 0, lower=0),
        flow('ab', this.a, this.b, request=formula(this.a / q(1, 'h'))),
        flow('bc', this.b, this.c, request=formula(this.b / q(2, 'h'))),
        flow('out', this.c, build.SINK, request=formula(this.c / q(3, 'h'))),
    )
    program = b.finish()
    begun = time.perf_counter()
    made = Run(Plan.of(program, Configuration(Request(24))))
    record = made.run()
    took = time.perf_counter() - begun
    assert record.failure is None and {connected.way for connected, _ in made.ways.sets.values()} == {
        'component'
    }
    times = [1, 5, 24]
    found = read(record, program, ['chain.a', 'chain.b', 'chain.c'], times)
    e = math.exp
    # Use a relative error for the large balances and an absolute error near zero.
    near = {'rel': 1e-7, 'abs': 1e-8}
    assert found[0].values == pytest.approx([100 * e(-at) for at in times], **near)
    assert found[1].values == pytest.approx([200 * (e(-at / 2) - e(-at)) for at in times], **near)
    assert found[2].values == pytest.approx(
        [50 * (3 * e(-at) - 12 * e(-at / 2) + 9 * e(-at / 3)) for at in times], **near
    )
    assert took < 3
    rng = np.random.default_rng(3)
    for n in (1, 3, 8):
        for scale in (1e-3, 1, 50):
            matrix = rng.normal(size=(n, n)) * scale / n
            theirs = scipy_expm(matrix)
            assert np.abs(expm(matrix) - theirs).max() <= 1e-11 * max(1.0, np.abs(theirs).max())
