"""The slots and the steps of the trial core (`trial/cells.py`, `trial/holds.py`): each answer is a closed form, or is
found again by a scan of all members."""

from __future__ import annotations

import math
import random

import numpy as np
import pytest

from trial import guards, jets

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
