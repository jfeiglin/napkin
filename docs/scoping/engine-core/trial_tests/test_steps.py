"""The slots and the steps of the trial core (`trial/cells.py`, `trial/holds.py`): each answer is a closed form, or is
found again by a scan of all members."""

from __future__ import annotations

import math
import random

import numpy as np
import pytest

from napkin.model.compile import compile_text
from tests.engine.random_programs import UNITS
from trial import door, guards, jets

from .test_rests import near, plant, readings

ITEMS = 12


def test_the_reads_of_a_collection_follow_each_change_of_its_members():
    """Each item changes its size and its state at 40 random times. The reads agree with a scan of all items, also where
    sizes are equal, where no item is on, and where a size moves in a flow between two changes."""
    rng = random.Random(73000)
    sizes, on = {k: float(k % 5) for k in range(ITEMS)}, dict.fromkeys(range(ITEMS), False)
    lines, times, want = [], [], []
    for step in range(1, 41):
        k, size, now = rng.randrange(ITEMS), float(rng.randrange(8)), rng.random() < 0.5
        lines += [
            f'        after 1 h:\n            i{k}.size = {size} L\n            i{k}.on = {str(now).lower()}'
        ]
        sizes[k], on[k] = size, now
        time = step + 0.5
        # `up` holds what flows in from 0 h on: k / 1000 L/h, so the order of the sums moves all the time.
        full = {k: sizes[k] + 1e-3 * k * time for k in sizes}
        some = [full[k] for k in sizes if on[k]]
        below = [k for k in sizes if full[k] <= 3.5]
        last = max(below, key=lambda k: full[k], default=None)
        times.append(time)
        want.append([math.fsum(full.values()), len(some), max(full.values()), min(some, default=100.0), last])
    items = '\n'.join(
        f'i{k}: Item\n    k = {k}\n    size = {float(k % 5)} L\n    up = 0 L' for k in range(ITEMS)
    )
    text = (
        """scenario "x"
    horizon 42 h
Item:
    input k = 0
    size: L = 0 L in [0 L,]
    on: bool = false
    up: L = 0 L in [0 L,]
    full = formula(this.size + this.up)
    shown = formula(this.full if this.on else 100 L)
    flow rise: SOURCE -> this.up
        request = 0.001 L/h * this.k
"""
        + items
        + """
all:
    whole = formula(sum(Item.instances.full))
    some = formula(count(Item.instances.on))
    most = formula(max(Item.instances.full))
    least = formula(min(Item.instances.shown))
    last = formula(Item.instances.by(full).at(3.5 L).k)
    change = event():
"""
        + '\n'.join(lines)
        + '\nall.change.start()\n'
    )
    found = readings(text, [f'all.{name}' for name in ('whole', 'some', 'most', 'least', 'last')], times)
    assert [list(row) for row in zip(*found)] == [near(row) for row in want]


@pytest.mark.parametrize('cuts', [0, 60])
def test_a_level_is_as_exact_between_the_ends_of_steps(cuts):
    """x' = r x (1 - x / 1 L), read at 500 times, with and without events that end the steps inside: each level is
    within 1e-8 of its size."""
    pulses = ''.join(f'        after {40 / (cuts + 1)} h:\n            this.n += 1\n' for _ in range(cuts))
    text = (
        plant(
            """
n = 0
x: L = 0.02 L in [0 L,]
flow grow: SOURCE -> this.x
    request = formula(this.x * (1 - this.x / (1 L)) * (1 + 0 * this.n) / (3 h))
"""
            + (
                'beat = event():\n'
                + pulses.replace('        after', '    after').replace('            ', '        ')
            ),
            hours=40,
        )
        if cuts
        else plant(
            """
x: L = 0.02 L in [0 L,]
flow grow: SOURCE -> this.x
    request = formula(this.x * (1 - this.x / (1 L)) / (3 h))
""",
            hours=40,
        )
    )
    if cuts:
        text += 'plant.beat.start()\n'
    times = [40 * (k + 0.37) / 500 for k in range(500)]
    found = readings(text, ['plant.x'], times)[0]
    want = [1 / (1 + 49 * math.exp(-t / 3)) for t in times]
    assert max(abs(a / b - 1) for a, b in zip(found, want)) < 1e-8


def test_the_parts_of_a_step_that_a_polynomial_does_not_clear():
    """`doubts` leaves out no place at which a quantity within the bound of its polynomial can be past an edge."""
    rng = np.random.default_rng(73000)
    for _ in range(300):
        c = rng.uniform(-1, 1, jets.DEGREE + 1).tolist()
        miss, low, high = 10.0 ** rng.uniform(-9, -1), rng.uniform(-1.2, 0), rng.uniform(0, 1.2)
        parts = list(guards.doubts((c, miss), 0.0, low, high, False))
        times = np.linspace(0, 1, 401)
        values = jets.bernstein(times) @ np.array(c)
        end = parts[-1][1] if parts else 1.0
        there = (jets.bernstein(np.array([end])) @ np.array(c))[0]
        past = there < low - miss or there > high + miss
        for t, v in zip(times, values):
            if past and t > end:  # the walk finds the edge before
                break
            if v - miss <= low or v + miss >= high:
                assert any(u - 1e-12 <= t <= w + 1e-12 for u, w in parts)


def test_a_steep_factor_does_not_hide_a_switch():
    """The gate gives the least of its request and its capacity. The request falls below the capacity at 5 h: from there
    the gate gives the request. The factor of the other flow is 1 but for a time shorter than a microsecond, and it makes
    the comparison band of that request 1e4 times as large as each rate."""
    text = plant(
        """
a: L = 10 L in [0 L,]
b: L = 0 L in [0 L,]
flow pulse: SOURCE -> this.a
    request = formula((1 L/h) * (1 - exp(-(((t - 20 h) / (1e-7 h)) ** 2)) * exp(-(((this.b - 90 L) / (1e-6 L)) ** 2))))
flow gate: this.a -> this.b
    request = formula((2 L/h) * exp(-(t / (5 h)) + 1))
    capacity = formula((2 L/h) * exp((t / (5 h)) - 1))
"""
    )
    rate = readings(text, ['plant.gate.actual_rate'], [1, 4, 6, 9])[0]
    assert rate == near([2 * math.exp(-abs(t - 5) / 5) for t in (1, 4, 6, 9)])


def test_a_switch_that_leaves_the_net_rates_costs_no_new_start_of_the_solver():
    """a and b go round a circle, and 12 pairs of flows move z by k (b - 10) + (a - 10): one flow of a pair fills it
    where this is above zero and the other one empties it below. So z has no bend where one takes over."""
    pairs = ''.join(
        f"""flow in{k}: SOURCE -> this.z
    request = formula(max(0 L/h, ({k} * (this.b - 10 L) + this.a - 10 L) / (1 h)))
flow out{k}: this.z -> SINK
    request = formula(max(0 L/h, -({k} * (this.b - 10 L) + this.a - 10 L) / (1 h)))
"""
        for k in range(1, 13)
    )
    text = plant(
        """
a: L = 10 L in [0 L,]
b: L = 13 L in [0 L,]
z: L = 500 L in [0 L,]
flow a_in: SOURCE -> this.a
    request = formula(this.b / (1 h))
flow a_out: this.a -> SINK
    request = 10 L/h
flow b_in: SOURCE -> this.b
    request = 10 L/h
flow b_out: this.b -> SINK
    request = formula(this.a / (1 h))
"""
        + pairs,
        hours=20,
    )
    times = [3, 9.1, 14, 20]
    found = readings(text, ['plant.z'], times)[0]
    assert found == near([500 + 78 * 3 * math.sin(t) + 12 * 3 * (1 - math.cos(t)) for t in times], 5e-7)
    model = compile_text(text, UNITS)
    run = door.started(model.program, model.configuration)
    run.go()
    assert run.count['contacts'] > 70 and run.count['pursued'] > 0.5 * run.count['contacts']


def test_one_long_step_is_not_a_stiff_set():
    """Four pairs of stocks that go round and meet at one stock. The explicit method takes about 60 steps for each, some
    of them as long as its stability allows; the implicit one takes 400."""
    text = """scenario "x"
    horizon 100 h
Pair:
    a: L = 40 L in [0 L,]
    b: L = 9 L in [0 L,]
    pace = 1
    flow birth: SOURCE -> this.a
        request = formula(0.1 * this.pace * this.a / (1 h))
    flow meet: this.a -> plant.w
        request = formula(0.02 * this.a * (this.b / (1 L)) / (1 h))
    flow grow: SOURCE -> this.b
        request = formula(0.01 * this.a * (this.b / (1 L)) / (1 h))
    flow die: this.b -> plant.w
        request = formula(0.3 * this.b / (1 h))
plant:
    w: L = 100 L in [0 L,]
""" + ''.join(f'r{k}: Pair\n    pace = {1 + k / 10}\n' for k in range(4))
    model = compile_text(text, UNITS)
    run = door.started(model.program, model.configuration)
    run.go()
    assert run.count['stiff'] == 0 and run.count['steps'] < 300


@pytest.mark.parametrize('center', [4.5, 4.517, 6.313])
@pytest.mark.parametrize('width', [1e-3, 1e-4, 1e-5])
@pytest.mark.parametrize('form', ['max(0, {p})', '({p} if {p} > 0 else 0)'])
def test_a_narrow_parabola_cut_at_zero_is_not_lost(form, width, center):
    """x passes its center at 1 L/h, so the integral of `max(0, 1 - ((x - c) / w) ** 2)` is 4 w / 3. At the root of the
    parabola the request is zero by its rounding, on one side or the other: the arm that carries nothing there ends
    where the request rises."""
    parabola = f'1 - ((this.x - {center} L) / ({width:f} L)) ** 2'
    text = f"""scenario "a narrow parabola"
    horizon 10 h
m:
    x: L = 1 L in [0 L,] scale 0.00001 L
    y: L = 0 L in [0 L,]
    flow a: SOURCE -> this.x
        request = 1 L/h
    flow b: SOURCE -> this.y
        request = formula(1 L/h * {form.format(p=parabola)})
"""
    model = compile_text(text, UNITS)
    record = door.run(model.program, model.configuration)
    (y,) = (h for h in record.histories if h.key.owner == 'm' and h.key.steps == ('y',))
    level = door.read(record, model.program, [y.key], [10.0])[0].values[0]
    assert record.failure is None and level == pytest.approx(4 * width / 3, rel=1e-4)


def moved(rows, hours=10):
    """A run of a store x that these rows move."""
    model = compile_text(f'scenario "a rate"\n    horizon {hours} h\nm:\n{rows}', UNITS)
    record = door.run(model.program, model.configuration)
    (x,) = (h.key for h in record.histories if h.key.owner == 'm' and h.key.steps == ('x',))
    return record, lambda times: door.read(record, model.program, [x], times)[0].values


@pytest.mark.parametrize(
    ('start', 'ends', 'asked', 'at'),
    [
        # The integral of 1 / (3 - t), and of its square, has no end at 3 h.
        (0, 'SOURCE -> this.x', '(1 h) / (3 h - t)', 3),
        (0, 'SOURCE -> this.x', '((1 h) / (3 h - t)) ** 2', 3),
        # x' = x ** 2 / 3 from 1 L is x = 1 / (1 - t / 3).
        (1, 'SOURCE -> this.x', '(this.x / (1 L)) ** 2 / 3', 3),
        # x' = -1 / x from 3 L is x ** 2 = 9 - 2 t.
        (3, 'this.x -> SINK', '(1 L) / this.x', 4.5),
    ],
)
def test_a_rate_without_an_end_stops_the_run_in_bounded_work(start, ends, asked, at):
    """There is no solution past the time at which the rate has no end. The steps get shorter towards it. The last
    one is the 1,000th in a row below the crossing tolerance, as in the engine, or one that cannot be shorter."""
    record, _ = moved(
        f'    x: L = {start} L in [0 L,]\n    flow f: {ends}\n        request = formula(1 L/h * ({asked}))\n'
    )
    assert record.failure.detail('kind') in ('chattering', 'integration_failed')
    assert float(record.failure.t) == pytest.approx(at, abs=1e-8)


def test_only_what_a_flow_carries_counts_for_the_error():
    """The request grows without an end while the capacity binds. x' = exp(x / 0.05) gives x = -0.05 ln(1 - t / 0.05)
    up to the capacity of 100000 L/h, at 0.05 (1 - 1e-5) h. From there x rises at the capacity to its bound of 4 L,
    where the request is exp(80) L/h. By the clock, exp(t) reaches 1000 at ln 1000 h, where x is 999 L."""
    _, read = moved(
        """    x: L = 0 L in [0 L, 4 L]
    flow f: SOURCE -> this.x
        request = formula(1 L/h * exp(this.x / (0.05 L)))
        capacity = 100000 L/h
"""
    )
    end = 0.05 * (1 - 1e-5)
    found = read([0.04, end + 1e-5, 10])
    want = [-0.05 * math.log(0.2), 0.05 * math.log(1e5) + 1, 4]
    assert found == pytest.approx(want, rel=1e-6)
    _, read = moved(
        """    x: L = 0 L in [0 L,]
    flow f: SOURCE -> this.x
        request = formula(1 L/h * exp(t / (1 h)))
        capacity = 1000 L/h
""",
        hours=60,
    )
    assert read([60]) == pytest.approx([999 + 1000 * (60 - math.log(1000))], rel=1e-8)


@pytest.mark.parametrize('solver', [False, True])
def test_rates_that_are_even_about_the_middle_of_a_step(solver):
    """f asks (t - 4) (t - 6), or nothing between 4 h and 6 h, and g asks 3, under one limit of 2 L/h. So f gets
    2 r / (r + 3) of its request r. This is even about 5 h, and so is each step from 0 h to 10 h and between the two
    contacts: the last coefficient of its polynomial is zero, however far the polynomial is from it."""
    text = f"""scenario "x"
    horizon 10 h
a:
    w: L = 5 L in [0 L,]
{'' if solver else '        inflow.capacity = 2 L/h'}
    flow f: SOURCE -> this.w
        request = formula(max(0 L/h, (1 L/h) * (t / (1 h) - 4) * (t / (1 h) - 6)))
    flow g: SOURCE -> this.w
        request = 3 L/h
"""
    if solver:
        text += """p:
    s1 = solver:
        solve_for:
            a.f.actual_rate
            a.g.actual_rate
        constraints:
            a.f.actual_rate + a.g.actual_rate <= 2 L/h
"""
    times = [0.1 * k + 0.013 for k in range(99)]
    asked = [max(0.0, (t - 4) * (t - 6)) for t in times]
    found = readings(text, ['a.f.actual_rate'], times)[0]
    assert found == pytest.approx([2 * r / (r + 3) for r in asked], abs=2e-6)


def test_a_peak_in_the_middle_of_a_step_moves_the_level():
    """x = 0.2 / (0.05 + (t - 5)^2) L/h, and g gets 4 L/h less x, at most its request of 1 L/h: less from 5 - s to 5 + s,
    with s^2 = 0.05 / 3. There the integral of x is 2 (0.2 / r) atan(s / r) with r^2 = 0.05."""
    text = """scenario "x"
    horizon 10 h
a:
    w: L = 0 L in [0 L,]
    flow g: SOURCE -> this.w
        request = 1 L/h
p:
    s1 = solver:
        solve_for:
            a.g.actual_rate
            x: L/h
        constraints:
            (0.05 + (t / (1 h) - 5) * (t / (1 h) - 5)) * x == 0.05 * (4 L/h)
            x + a.g.actual_rate <= 4 L/h
"""
    s, r = math.sqrt(0.05 / 3), math.sqrt(0.05)
    want = 10 - 2 * s + 2 * s * 4 - 2 * (0.2 / r) * math.atan(s / r)
    assert readings(text, ['a.w'], [10.0])[0] == pytest.approx([want], abs=1e-7)


@pytest.mark.parametrize('degree', [8, 9, 10, 11])
def test_what_a_polynomial_misses_is_seen_for_each_symmetry(degree):
    """The next terms of a series, even and odd about the middle of the step: none is hidden."""
    reads = np.cos(degree * np.arccos(np.clip(2 * jets.TIMES - 1, -1, 1)))
    assert jets.missed(reads[:, None])[0] > 0.8
