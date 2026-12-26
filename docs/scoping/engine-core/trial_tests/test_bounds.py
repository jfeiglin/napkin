"""When a level is on its bound (`trial/settle.py`): programs for each part of the rule, with their closed forms."""

from __future__ import annotations

import math

import pytest

from napkin.model.compile import compile_text
from tests.engine.random_programs import UNITS
from trial import door

from .test_rests import near, plant, readings


def test_a_level_in_motion_is_not_on_the_bound_that_it_comes_near():
    """The level is exp(-t). It is within the band of a comparison from 21 h on, and it does not reach the bound."""
    text = plant(
        """
a: L = 1 L in [0 L,]
flow drain: this.a -> SINK
    request = formula(this.a / (1 h))
""",
        hours=24,
    )
    (a,) = readings(text, ['plant.a'], [10, 24])
    assert a[0] == pytest.approx(math.exp(-10), rel=1e-6)
    assert a[1] == pytest.approx(math.exp(-24), rel=0.2)


def test_a_switch_puts_a_level_on_its_bound():
    """The drain stops at the bound itself, 8/3 h after the start. No level is below it, so the switch has the one side
    on which the drain goes on, and the empty stock raises what comes to that."""
    text = plant(
        """
a: L = 2 L in [0 L,]
flow fill: SOURCE -> this.a
    request = 0.25 L/h
flow drain: this.a -> SINK
    request = formula(1 L/h if this.a > 0 L else 0 L/h)
"""
    )
    a, fill, drain = readings(
        text, ['plant.a', 'plant.fill.actual_rate', 'plant.drain.actual_rate'], [2, 4, 10]
    )
    assert a == near([0.5, 0, 0])
    assert fill == near([0.25, 1, 1])
    assert drain == near([1, 1, 1])


def test_a_switch_away_from_the_bound_leaves_the_level_there():
    """The switch of `a` is at 1 L, and `b` reaches its bound at the same time: each has its own place."""
    text = plant(
        """
a: L = 3 L in [0 L,]
b: L = 2 L in [0 L,]
flow out_a: this.a -> SINK
    request = formula(1 L/h if this.a > 1 L else 0.25 L/h)
flow out_b: this.b -> SINK
    request = 1 L/h
"""
    )
    a, b = readings(text, ['plant.a', 'plant.b'], [1, 2, 4, 10])
    assert a == near([2, 1, 0.5, 0])
    assert b == near([1, 0, 0, 0])


def test_a_level_exactly_on_its_bound_is_held():
    """The stock starts full and gets more than what is asked of it until 2 h: 3 - t against 1 L/h. So what goes out is
    raised to what comes. Then the level falls."""
    text = plant(
        """
a: L = 5 L in [0 L, 5 L]
flow fill: SOURCE -> this.a
    request = formula(max(0, 3 - t / (1 h)) * (1 L/h))
flow drain: this.a -> SINK
    request = 1 L/h
"""
    )
    a, drain = readings(text, ['plant.a', 'plant.drain.actual_rate'], [1, 2, 3, 5])
    assert a == near([5, 5, 4.5, 2.5])
    assert drain == near([2, 1, 1, 1])


def test_a_held_level_leaves_where_its_rates_move_it_off():
    """What comes grows as t. Up to 1 h the drain takes more, and the empty stock raises what comes to that. Then
    (t - 1)^2 / 2 is left."""
    text = plant(
        """
a: L = 0 L in [0 L,]
flow fill: SOURCE -> this.a
    request = formula(t / (1 h) * (1 L/h))
flow drain: this.a -> SINK
    request = 1 L/h
"""
    )
    a, fill = readings(text, ['plant.a', 'plant.fill.actual_rate'], [0.5, 1, 3])
    assert a == near([0, 0, 2])
    assert fill == near([1, 1, 3])


def test_an_empty_stock_that_nothing_asks_needs_no_contact():
    """What feeds the second stock starts from nothing at the time 0: 1 - (1 + t) exp(-t) is there at t."""
    text = plant(
        """
a: L = 1 L in [0 L,]
b: L = 0 L in [0 L,]
c: L = 0 L in [0 L,]
flow one: this.a -> this.b
    request = formula(this.a / (1 h))
flow two: this.b -> this.c
    request = formula(this.b / (1 h))
"""
    )
    (c,) = readings(text, ['plant.c'], [1, 10])
    assert c == near([1 - 2 * math.exp(-1), 1 - 11 * math.exp(-10)])


def test_an_empty_stock_that_something_starts_to_ask_is_held():
    """The mix takes from `b`, which is empty, what grows from zero, and 1000 times as much from `a`. So it takes
    nothing."""
    text = plant(
        """
a: L = 5 L in [0 L,]
b: L = 0 L in [0 L,]
flow mix:
    flow small: this.b -> SINK
        request = formula(t / (1 h) * (0.000000001 L/h))
    flow large: this.a -> SINK
        request = 1 L/h
"""
    )
    (a,) = readings(text, ['plant.a'], [1, 10])
    assert a == near([5, 5])


@pytest.mark.parametrize(
    ('after', 'rate', 'want'), [('0.5 h', 1.0, 1.0), ('0.6 h', 1.0, 0.0), ('0.5 h', 2.0, 0.0)]
)
def test_a_contact_and_a_stage_at_the_same_time_are_one_moment(after, rate, want):
    """The stock is empty 1 h / rate after the start. A stage at that time reads the rate in force until then, also
    where the time of the stage has another rounding (change 27). A later stage reads the rate after the contact."""
    text = plant(
        f"""
a: L = 1 L in [0 L,]
seen: L/h = 7 L/h
flow drain: this.a -> SINK
    request = {rate} L/h
tick = event():
    when t >= 0.5 h:
        this.tick.start()
    after {after}:
        this.seen = this.drain.actual_rate
"""
    )
    (seen,) = readings(text, ['plant.seen'], [2.0])
    assert seen == near([want])


@pytest.mark.parametrize(
    ('asked', 'at'),
    [
        # 3 L falls at 1 L/h: x is 0 at 3 h, where `1 L / x` has no value, and no other part of the formula hides it.
        ('min(1, 1 L / this.x)', 5.0),
        ('1 if 1 L / this.x > 0.1 else 0', 3.0),
        ('max(0, min(1, 1 - ln(this.x / (3 L))))', 3.0),
        # A short circuit does not ask for it.
        ('1 if this.x <= 1 L or 1 L / this.x > 0.1 else 0', math.inf),
    ],
)
def test_a_request_that_loses_its_value_at_a_bound_stops_the_run(asked, at):
    """A stock that is held on its bound does not keep a request without a value. The first one falls at 1 / x from
    3 L to 1 L, so that x ** 2 = 9 - 2 t up to 4 h, and at 1 L/h from there: x is 0 at 5 h."""
    text = f"""scenario "a value that a bound ends"
    horizon 10 h
m:
    x: L = 3 L in [0 L,]
    flow f: this.x -> SINK
        request = formula(1 L/h * ({asked}))
"""
    model = compile_text(text, UNITS)
    record = door.run(model.program, model.configuration)
    if at == math.inf:
        assert record.failure is None
    else:
        assert record.failure.detail('kind') == 'evaluation'
        assert float(record.failure.t) == pytest.approx(at, abs=1e-8)
