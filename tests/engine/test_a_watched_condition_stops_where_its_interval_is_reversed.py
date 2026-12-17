"""A watched condition whose formula has no value from a time between moments stops the run there, at
the first such time, within the crossing tolerance (docs/engine/README.md, "When a run stops";
docs/language/events.md, "When the engine reads a condition").

A membership `x in [lo, hi]` has no value where its interval is reversed: where its lower end is above
its upper end by more than their band (docs/language/numerics.md, "Intervals and bounds"). A tank moves
at 1 L/h and meets 1000 L at 1000 h. The falling tank is at 2000 L - t, so `[1000 L, tank.level]` is
reversed by t - 1000 L, and the band of its ends is 1000 L times the comparison factor (1e-9): it is
reversed from 1000 h + 1e-6 h. The rising tank is at t, so `[tank.level, 1000 L]` is reversed by
t - 1000 L, and its band is t times the factor: it is reversed from 1000 h / (1 - 1e-9).

A trigger (also through a formula that it reads), a gate (`until`), a reset and an assertion read
such a membership between moments. The run read it again only at its next moment, the horizon at
1001 h, where the interval was reversed by 1 L, and stopped there. Now the prediction of the condition reads the ends of the membership as one more
comparison, `lo <= hi` with their band (`Triggers._atoms_of`): its answer changes where the interval
becomes reversed, the run makes a moment there, and the read of the condition there stops the run with
the kind `evaluation`. The oracle (tests/reference) stops at the exact time.

The stage of the model writes a mark that no condition reads: after the horizon (none), half a band
of the switch before the root (before), or half a band past it, inside the band of the interval
(inside), where the moment reads the interval within its band."""

from dataclasses import replace
from fractions import Fraction

import pytest

from napkin.engine import run
from napkin.engine.timeline.plan import SPARSE
from napkin.model.compile import compile_text
from napkin.program.config import Configuration, Request
from tests.comparison_bands import setting
from tests.reference.from_program import run_of

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}
CONFIGURATION = Configuration(Request(1))
FACTOR = setting(CONFIGURATION.numerics.comparison_factor)
CROSSING = CONFIGURATION.numerics.crossing
ROOT = Fraction(1000)  # the time at which the tank meets 1000 L
HALF = FACTOR * ROOT / 2  # half the band of 1000 L, in h at 1 L/h

MODEL = """scenario "A watched condition whose interval is reversed"
    horizon 1001 h
tank:
    level: L = {start} L
    flow fill: {ends}
        request = 1 L/h
ops:
    count: number = 0
    mark: number = 0
{members}    look = event():
        after {look} h:
            this.mark = 1
{watch}ops.look.start()
"""
# id: where the tank starts, how it moves, and the time from which the interval is reversed.
MOVES = {
    'falling': (2000, 'this.level -> SINK', ROOT + FACTOR * ROOT),
    'rising': (0, 'SOURCE -> this.level', ROOT / (1 - FACTOR)),
}
# id: the watched condition, and the membership that it reads, falling and rising. The trigger holds
# until 500 h and is watched again from there, also through a formula; the gate, the reset and the first
# term of the assertion never hold.
WATCHES = {
    'trigger': (
        """    hit = event():
        when {c}:
            this.hit.start()
        after 0 h:
            this.count += 1
""",
        '1500 L in [1000 L, tank.level]',
        '500 L in [tank.level, 1000 L]',
    ),
    'formula': (
        """    hit = event():
        when ops.inside:
            this.hit.start()
        after 0 h:
            this.count += 1
""",
        '1500 L in [1000 L, tank.level]',
        '500 L in [tank.level, 1000 L]',
    ),
    'gate': (
        """    hit = event():
        until {c}
        after 0 h:
            this.count += 1
ops.hit.start()
""",
        '500 L in [1000 L, tank.level]',
        '1500 L in [tank.level, 1000 L]',
    ),
    'reset': (
        """    hit = event():
        when tank.level >= 0 L:
            this.hit.start()
            reset when {c}
        after 0 h:
            this.count += 1
""",
        '500 L in [1000 L, tank.level]',
        '1500 L in [tank.level, 1000 L]',
    ),
    'assertion': (
        """assert {c} or tank.level >= 0 L @note
record note: assumption "An assertion that reads a membership first."
""",
        '500 L in [1000 L, tank.level]',
        '1500 L in [tank.level, 1000 L]',
    ),
}
STAGES = {'none': Fraction(2000), 'before': ROOT - HALF, 'inside': ROOT + HALF}


def decimal(t):
    """A time as the decimal that the model writes: each stage is exact in nine decimal places."""
    return f'{float(t):.9f}'


def model(watch, direction, stage, method):
    start, ends, _ = MOVES[direction]
    body, falling, rising = WATCHES[watch]
    condition = falling if direction == 'falling' else rising
    members = f'    inside = formula({condition})\n' if watch == 'formula' else ''
    text = MODEL.format(
        start=start,
        ends=ends,
        members=members,
        look=decimal(STAGES[stage]),
        watch=body.format(c=condition),
    )
    found = compile_text(text, UNITS)
    return found.program, replace(found.configuration, method=method)


@pytest.mark.parametrize('method', [None, SPARSE], ids=['default', 'sparse'])
@pytest.mark.parametrize('stage', STAGES)
@pytest.mark.parametrize('direction', MOVES)
@pytest.mark.parametrize('watch', WATCHES)
def test_a_watched_condition_stops_the_run_where_its_interval_is_reversed(watch, direction, stage, method):
    program, configuration = model(watch, direction, stage, method)
    reversed_from = MOVES[direction][2]
    record = run(program, configuration)
    failure = record.failure
    assert failure is not None and failure.detail('kind') == 'evaluation'
    assert abs(Fraction(failure.t) - reversed_from) <= CROSSING, failure.t
    assert record.end == failure.t
    oracle, failed = run_of(program, configuration)
    assert failed is not None
    assert oracle.view.t == reversed_from
