"""The ends of `clip(x, lo, hi)` are an interval (docs/language/numerics.md, "Intervals and bounds";
docs/language/values-and-types.md, the table of functions; docs/design/decisions.md, change 49).

The interval [lo, hi] of a clip is reversed only where lo is above hi by more than their band. Reversed
ends that are fixed when the model compiles are an error of the compiler (`range`). Reversed ends that
only the run knows stop the run with the kind `evaluation`, at the first time at which they are
reversed, within the crossing tolerance (docs/engine/README.md, "When a run stops"). Ends at rest inside
their band, as a stage reads them at a moment, give one point, their midpoint, whatever x is. A step
that moves the ends reads the clip on the sides of x that it holds, also inside their band (numerics.md,
"The band rule"; change 47): the rate there is one of the two ends, not their midpoint.

A tank moves at 1 L/h and meets 1000 L at 1000 h. The falling tank is at 2000 L - t, and the clip
`clip(1500 L, 1000 L, tank.level)` gives the level until the root; its ends are reversed by t - 1000 L,
and their band is 1000 L times the comparison factor (1e-9), so they are reversed from 1000 h + 1e-6 h.
The rising tank is at t, and `clip(500 L, tank.level, 1000 L)` gives the level until the root; its band
is t times the factor, so its ends are reversed from 1000 h / (1 - 1e-9). A flow asks the clip per hour,
into a store or through a pipe with a capacity. Three quarters of a band past the root, its rate is an
end per hour, 3.75e-10 of its size from their midpoint. A stage half a band before the root reads the
clip at that end, and a stage half a band past the root, inside the band of the ends, reads their
midpoint: 1000 L - 2.5e-7 L falling and 1000 L + 2.5e-7 L rising, where the end is 2.5e-7 L away. The
oracle (tests/reference) computes in fractions; it does not cover a request that moves on a flow that a
capacity limits, so the pipe is compared with the exact values alone."""

from dataclasses import replace
from fractions import Fraction

import numpy as np
import pytest

from napkin.core import arrays, evaluation, expr
from napkin.core.errors import ExpressionError
from napkin.engine import read, run
from napkin.engine.timeline.plan import SPARSE
from napkin.model.compile import compile_text
from napkin.model.language.problems import LanguageError
from napkin.program.config import Configuration, Request
from napkin.program.record import Key
from tests.comparison_bands import setting
from tests.core.reference import UNITS as CORE_UNITS
from tests.reference.from_program import run_of, values_at

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}
CONFIGURATION = Configuration(Request(1))
FACTOR = setting(CONFIGURATION.numerics.comparison_factor)
CROSSING = CONFIGURATION.numerics.crossing
ROOT = Fraction(1000)  # the time at which the tank meets 1000 L
HALF = FACTOR * ROOT / 2  # half the band of 1000 L, in h at 1 L/h
INSIDE = ROOT + 3 * HALF / 2  # a time inside the band of the ends, past the stage that reads there
SEEN = Key('ops', ('seen',))
RATE = Key('box', ('add', 'actual_rate'))
CLOSE = Fraction(
    1, 10**12
)  # relative: the roundoff of a run, far below the 2.5e-10 that tells the two readings apart

MODEL = """scenario "The ends of a clip"
    horizon 1001 h
tank:
    level: L = {start} L
    flow fill: {ends}
        request = 1 L/h
{box}ops:
    seen: L = 0 L
    look = event():
        after {look} h:
            this.seen = {clip}
ops.look.start()
"""
BOXES = {
    'store': """box:
    total: L = 0 L
    flow add: SOURCE -> this.total
        request = formula({clip} / 1 h)
""",
    'pipe': """box:
    flow add: SOURCE -> SINK
        request = formula({clip} / 1 h)
        capacity = 5000 L/h
""",
}
# id: where the tank starts, how it moves, the clip, its constant x, and the time from which its ends
# are reversed.
MOVES = {
    'falling': (2000, 'this.level -> SINK', 'clip(1500 L, 1000 L, tank.level)', 1500, ROOT + FACTOR * ROOT),
    'rising': (0, 'SOURCE -> this.level', 'clip(500 L, tank.level, 1000 L)', 500, ROOT / (1 - FACTOR)),
}
STAGES = {'none': Fraction(2000), 'before': ROOT - HALF, 'inside': ROOT + HALF}


def decimal(t):
    """A time as the decimal that the model writes: each stage is exact in nine decimal places."""
    return f'{float(t):.9f}'


def level(direction, t):
    return 2000 - t if direction == 'falling' else t


def ends_at(direction, t):
    """The ends [lo, hi] of the clip at the time t."""
    return (
        (Fraction(1000), level(direction, t))
        if direction == 'falling'
        else (level(direction, t), Fraction(1000))
    )


def at_rest(direction, t):
    """The exact value of the clip that a stage reads at the time t: x held inside [lo, hi], or the
    midpoint of ends that are inverted inside their band."""
    x = MOVES[direction][3]
    low, high = ends_at(direction, t)
    return (low + high) / 2 if low > high else min(max(x, low), high)


def close(found, exact):
    return abs(Fraction(found) - exact) <= CLOSE * abs(exact)


def model(direction, box, stage, method):
    start, ends, clip, _, _ = MOVES[direction]
    text = MODEL.format(
        start=start, ends=ends, box=BOXES[box].format(clip=clip), look=decimal(STAGES[stage]), clip=clip
    )
    found = compile_text(text, UNITS)
    return found.program, replace(found.configuration, method=method)


@pytest.mark.parametrize('method', [None, SPARSE], ids=['default', 'sparse'])
@pytest.mark.parametrize('stage', STAGES)
@pytest.mark.parametrize('box', BOXES)
@pytest.mark.parametrize('direction', MOVES)
def test_a_clip_whose_ends_cross_is_read_inside_their_band_and_stops_the_run_past_it(
    direction, box, stage, method
):
    program, configuration = model(direction, box, stage, method)
    reversed_from = MOVES[direction][4]
    record = run(program, configuration)
    failure = record.failure
    assert failure is not None and failure.detail('kind') == 'evaluation'
    assert abs(Fraction(failure.t) - reversed_from) <= CROSSING, failure.t
    assert record.end == failure.t
    # The step reads the clip on the sides of x that it holds, also inside the band of the ends: one of
    # the two ends, 3.75e-10 of its size from their midpoint.
    (rate,) = read(record, program, [RATE], [float(INSIDE)])[0].values
    assert any(close(rate, end) for end in ends_at(direction, INSIDE)), rate
    # The stage reads the ends at rest: inside their band, their midpoint.
    later = Fraction(failure.t) - CROSSING
    if stage != 'none':
        (seen,) = read(record, program, [SEEN], [float(later)])[0].values
        assert close(seen, at_rest(direction, STAGES[stage])), (
            seen,
            float(at_rest(direction, STAGES[stage])),
        )
    if box == 'pipe':
        return
    oracle, failed = run_of(program, configuration)
    assert failed is not None
    assert oracle.view.t == reversed_from
    (step,) = values_at(oracle, program, [RATE], [INSIDE])[RATE]
    assert step in ends_at(direction, INSIDE) and close(rate, step), (rate, step)
    if stage != 'none':
        assert values_at(oracle, program, [SEEN], [later])[SEEN] == [at_rest(direction, STAGES[stage])]


FIXED = """scenario "The fixed ends of a clip"
    horizon 2 h
ops:
    seen: L = 0 L
    look = event():
        after 1 h:
            this.seen = clip(0 L, {low}, {high})
ops.look.start()
"""


def test_fixed_ends_of_a_clip_inverted_inside_their_band_give_their_midpoint():
    """1000.0000001 L is above 1000 L by 1e-7 L, inside their band of 1e-6 L."""
    found = compile_text(FIXED.format(low='1000.0000001 L', high='1000 L'), UNITS)
    exact = (Fraction(10000000001, 10**7) + 1000) / 2
    record = run(found.program, found.configuration)
    assert record.failure is None
    (seen,) = read(record, found.program, [SEEN], [1.5])[0].values
    assert close(seen, exact), seen
    oracle, failed = run_of(found.program, found.configuration)
    assert failed is None
    assert values_at(oracle, found.program, [SEEN], [Fraction(3, 2)])[SEEN] == [exact]


@pytest.mark.parametrize('ends', [('5 L', '1 L'), ('1000.00001 L', '1000 L'), ('1 L + 4 L', '1 L')])
def test_fixed_ends_of_a_clip_reversed_past_their_band_are_refused_by_the_compiler(ends):
    low, high = ends
    with pytest.raises(LanguageError) as caught:
        compile_text(FIXED.format(low=low, high=high), UNITS)
    assert [problem.code for problem in caught.value.problems] == ['range']


def test_the_evaluators_of_one_instance_and_of_many_give_the_midpoint_inside_the_band_and_fail_past_it():
    """`clip(x, lo, hi)` over plain numbers, whose band at 1 is 1e-9: lo above hi by 1e-10 gives their
    midpoint, `hi + (lo - hi) / 2`, for each x; lo above hi by 1e-8 fails. The function of one instance
    (`evaluation`) and the function of many (`arrays`) agree, and a call over many instances fails when
    the ends of one of them are reversed."""
    node = expr.call('clip', [expr.ref('x'), expr.ref('lo'), expr.ref('hi')])
    inside, reversed_ = 1 + 1e-10, 1 + 1e-8
    middle = 1.0 + (inside - 1.0) / 2
    for x in (-5.0, 1.0, 1 + 5e-11, 7.0):
        assert evaluation.value(node, {'x': x, 'lo': inside, 'hi': 1.0}, CORE_UNITS) == middle
        with pytest.raises(ExpressionError):
            evaluation.value(node, {'x': x, 'lo': reversed_, 'hi': 1.0}, CORE_UNITS)
    xs = np.array([-5.0, 1.0, 7.0, 0.5])
    highs = np.array([1.0, 1.0, 2.0, 2.0])
    found = arrays.values(
        node, {'x': xs, 'lo': np.array([inside, inside, 0.0, 0.0]), 'hi': highs}, CORE_UNITS, 4
    )
    assert found.tolist() == [middle, middle, 2.0, 0.5]
    assert arrays.values(node, {'x': xs, 'lo': inside, 'hi': 1.0}, CORE_UNITS, 4).tolist() == [middle] * 4
    lows = np.array([inside, reversed_, 0.0, 0.0])
    with pytest.raises(ExpressionError):
        arrays.values(node, {'x': xs, 'lo': lows, 'hi': highs}, CORE_UNITS, 4)
