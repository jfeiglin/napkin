"""A condition of a rate that changes and changes back inside one step (docs/audit/README.md, 3.2 and
7.3, repair 1): on random small models with a pulse, Sparse and Component both see the pulse.

A level `x = x0 + a t - b t^2 / 2` has its peak at `T = a / b` and is above a mark for a time `w`
around it; `seen` counts the hours above the mark. The `resolution` of the model is at most half of
`w`, so each method reads the condition inside the pulse (Sparse at each multiple of its step cap, and
Component at each interval of its roots). Each count is `w` to the band of the run in time at the two
crossings: the comparison band of the level (change 29) over its slope there, and the crossing
tolerance. So the two methods agree."""

from dataclasses import replace
from fractions import Fraction

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from napkin.engine import read, run
from napkin.model.compile import compile_text

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}
TEXT = """scenario "A level that is above a mark for a short time"
    horizon {horizon} h
    resolution {resolution} h

tank:
    clock: L = 0 L
    x: L = {start} L in [0 L,]
    seen: L = 0 L
    flow tick: SOURCE -> this.clock
        request = 1 L/h
    flow up: SOURCE -> this.x
        request = {up} L/h
    flow down: this.x -> SINK
        request = formula(this.clock * {slope} / (1 h))
    flow mark: SOURCE -> this.seen
        request = formula(1 L/h if this.x > {mark} L else 0 L/h)
"""


def decimal(number):
    """The exact text of a fraction whose denominator has no factor but 2 and 5."""
    digits = 0
    while (number * 10**digits).denominator != 1:
        digits += 1
    whole = int(number * 10**digits)
    sign, whole = ('-' if whole < 0 else ''), abs(whole)
    if not digits:
        return f'{sign}{whole}'
    text = str(whole).rjust(digits + 1, '0')
    return f'{sign}{text[:-digits]}.{text[-digits:]}'


@settings(max_examples=40, deadline=None)
@given(
    slope=st.integers(5, 50),  # b, in hundredths of 1 / h
    peak=st.integers(16, 48),  # T, in quarters of an hour
    width=st.integers(300, 4000),  # w, in thousandths of an hour
    start=st.integers(0, 20),  # x0, in tenths of a litre
)
def test_sparse_and_component_see_a_pulse_of_a_condition(slope, peak, width, start):
    b, peak, w, x0 = Fraction(slope, 100), Fraction(peak, 4), Fraction(width, 1000), Fraction(start, 10)
    mark = x0 + b * peak**2 / 2 - b * w**2 / 8  # x is above it from T - w/2 to T + w/2
    resolution = max(r for r in (Fraction(1), Fraction(1, 2), Fraction(1, 4), Fraction(1, 8)) if r <= w / 2)
    horizon = peak + 3  # x is still above zero: x0 + b H (T - H / 2) with T >= 4 h
    model = compile_text(
        TEXT.format(
            horizon=decimal(horizon),
            resolution=decimal(resolution),
            start=decimal(x0),
            up=decimal(b * peak),
            slope=decimal(b),
            mark=decimal(mark),
        ),
        UNITS,
    )
    numerics = model.configuration.numerics
    band = max(numerics.rtol, numerics.atol_factor) * max(1.0, float(mark))
    allowed = 2 * (band / float(b * w / 2) + numerics.crossing)
    seen = {}
    for method in ('component', 'sparse'):
        record = run(model.program, replace(model.configuration, method=method))
        assert record.failure is None, (method, record.failure)
        (reading,) = read(record, model.program, ['tank.seen'], [float(horizon)])
        seen[method] = reading.values[0]
        assert seen[method] == pytest.approx(float(w), abs=allowed), method
    assert seen['sparse'] == pytest.approx(seen['component'], abs=allowed)
