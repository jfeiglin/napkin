"""Two searches of one change place it within the bound of what they read, and the run uses that bound.

The run keeps each prediction (`Triggers.forecasts`). At the end of a moment, a kept prediction that
gives a time up to the band of the next moment that the run knows is searched again from now
(`Triggers._due`, `_of_the_moment`), so that each contact that the run acts on is placed as the run
that makes each prediction at each moment places it. A search from now can place a change before the
time that the kept search found: where the difference of a comparison is read within the rounding of
its values, the read does not tell its sign, and a search that samples other times there finds
another time. That width is the rounding of the read over the slope of the difference
(`locate.spread`). So a kept prediction is searched from now where a search from now can place one of
its changes up to the band of the next moment (`_Atom.early`, `_Atom.width`), and the checked run
(`failures.FAST_PATHS_CHECKED`) makes the search from now of each prediction that the run does not
search again and compares what it gives up to there, bit for bit.

The programs: a tank fills at 3.3 L/h from 0 L, and a trigger watches a comparison whose difference
rises at 2e-9 L/h while each of its sides is about 3.3 L: one rounding of a side (4.4e-16 L) is the
change of the difference over 22 crossing tolerances.

- `time`: `water >= 5.3e-9 L + t * (3.299999998 L / (1 h))`, a store against a line of the time;
- `stores`: `water >= other`, where `other` fills at 3.299999998 L/h from 5.3e-9 L.

A clock stage comes at L, at each of 45 positions from 8 crossing tolerances before the first firing of
the program with no clock to 3 after it, with the tank on a line and on a curve (`FILLS`). On a line
the root is not exact (`_exact_root`): it is the secant of two reads. Each record is the record of the
run that makes each prediction at each moment, bit for bit, and so is the record of the checked run.
With a bound of no width (as if two searches placed one change within the crossing tolerance), the
checked run stops at some of the positions.

Two surfaces of the walk alone (`locate.first_change`, "Two searches of one change"): a root that a
search places where its read is within the band of the operands, on a piece of its own that starts
before the piece of the root of the walk, and a store that empties at the end of a piece within its
roundoff (`settles`). Each search from a later start, in a window that ends no later, places its change
at or after the bound of the walk.
"""

from __future__ import annotations

import math

import pytest

from napkin.engine import failures, locate, run
from napkin.engine.continuous import dense
from napkin.engine.continuous.dense import Motion
from napkin.engine.failures import InternalFault
from napkin.engine.numerics import ROOT_TOLERANCE
from napkin.engine.timeline import Plan, Run, triggers
from napkin.engine.timeline.plan import LINES, SPARSE
from napkin.model.compile import compile_text
from napkin.program.canonical import value_bytes
from tests.engine.test_kept_predictions import as_before

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}
TANK = """scenario "Two searches of one change"
    horizon 3 h
tank:
    water: L = 0 L in [0,] scale 1 L
{other}    flow fill: SOURCE -> this.water
        request = {ask}
{more}    full = event():
        when {condition}:
            this.full.start()
        after 0 h
{clock}"""
PROGRAMS = {
    'time': {'other': '', 'more': '', 'condition': 'this.water >= 5.3e-9 L + t * (3.299999998 L / (1 h))'},
    'stores': {
        'other': '    other: L = 5.3e-9 L in [0,] scale 1 L\n',
        'more': '    flow more: SOURCE -> this.other\n        request = 3.299999998 L/h\n',
        'condition': 'this.water >= this.other',
    },
}
# The request of the fill, and the method that its tank then runs on: a request that reads the tank, times
# zero, makes its set move, so the solver gives the same line as curves.
FILLS = {LINES: '3.3 L/h', SPARSE: 'formula(3.3 L/h + 0 * this.water / (1 h))'}
CLOCK = """    clock = event():
        after {at!r} h
tank.clock.start()
"""
# The positions of the clock stage, in crossing tolerances from the first firing with no clock.
POSITIONS = [k / 4 for k in range(-32, 13)]


def program(name, method, at=None):
    clock = '' if at is None else CLOCK.format(at=at)
    case = compile_text(TANK.format(clock=clock, ask=FILLS[method], **PROGRAMS[name]), UNITS)
    return case.program, case.configuration


def fired(record):
    return [entry.t for entry in record.trace if entry.kind == 'fire']


@pytest.mark.parametrize('method', FILLS)
@pytest.mark.parametrize('name', sorted(PROGRAMS))
def test_the_kept_run_is_the_run_that_makes_each_prediction_at_each_moment_wherever_the_moment_is(
    name, method, monkeypatch
):
    machine = Run(Plan.of(*program(name, method)))
    first = fired(machine.run())[0]
    assert machine.ways.instance_of('tank.fill').method == method
    crossing = program(name, method)[1].numerics.crossing
    for k in POSITIONS:
        made = program(name, method, first + k * crossing)
        record = run(*made)
        with monkeypatch.context() as patch:
            patch.setattr(failures, 'FAST_PATHS_CHECKED', True, raising=False)
            checked = run(*made)
        with monkeypatch.context() as patch:
            as_before(patch)
            before = run(*made)
        assert record.failure is None and len(fired(record)) == 1
        assert value_bytes(record) == value_bytes(before), k
        assert value_bytes(checked) == value_bytes(record), k


@pytest.mark.parametrize('method', FILLS)
def test_the_checked_run_refuses_a_bound_of_no_width(method, monkeypatch):
    """With a bound of no width, the kept prediction is not searched from now before the moment at the
    clock stage, and at some of its positions the search from now places the band entry up to there: the
    checked run stops."""
    first = fired(run(*program('time', method)))[0]
    crossing = program('time', method)[1].numerics.crossing
    none = lambda tolerance, roundoff, slope: 0.0  # noqa: E731
    monkeypatch.setattr(locate, 'spread', none)
    monkeypatch.setattr(triggers, 'spread', none)
    monkeypatch.setattr(failures, 'FAST_PATHS_CHECKED', True, raising=False)
    failures_ = (run(*program('time', method, first + k * crossing)).failure for k in POSITIONS)
    stopped = next(failure for failure in failures_ if failure is not None)
    assert stopped.detail('kind') == InternalFault.kind


def walk(g, motion, band, start, end, early=None, settles=False, breaks=()):
    """The certified walk of a surface g from start to end, which arrives at zero from above, with the
    root search of a physical comparison: a root within the band of its operands, `band(t)`."""
    edge = locate.Edge(0.0, -1, locate.ARRIVAL)

    def within(t, gap):
        return abs(gap) <= band(t)

    def widen(s, e):
        low, high = band(s), band(e)
        return 2 * ROOT_TOLERANCE * (1 + max(abs(s), abs(e))), max(low, high) + abs(high - low)

    def root(edge, s, e, speed=None):
        return locate.first_change(g, s, e, held=None, within=within)

    found = locate.first_change(
        g,
        start,
        end,
        motion,
        held=None,
        edges=(edge,),
        place=root,
        breaks=breaks,
        settles=settles,
        early=early,
        widen=widen,
    )
    return found, edge


def test_a_root_in_the_band_of_the_operands_before_the_piece_of_the_root_is_in_the_bound():
    """g = 0.55 - t - 0.01 t^2 comes to zero at 0.547. The band of its operands is 10 (0.45 - t) up to
    0.45, and zero after. The bounds of the motion of g are true but wide, so that a walk halves its
    pieces from where it starts. The walk from 0 places the root on a piece from 0.5. A search from a
    later start halves other pieces: the root search of a piece from 0.3 to 0.55 reads the middle of
    the piece in the band, and places the root there. The bound of the walk is at or before each root
    that a search from a later start, in a window that ends no later, places."""

    def g(t):
        return 0.55 - t - 0.01 * t * t

    def motion(s, e):
        length = e - s
        return Motion(g(s), -1 - 0.02 * s, 4 * length, 1.1 * length + 2 * length * length, abs(g(s)))

    def band(t):
        return 10 * max(0.0, 0.45 - t)

    early = {}
    found, edge = walk(g, motion, band, 0.0, 1.0, early)
    assert found == pytest.approx(0.547, abs=1e-3)
    bound = min(early[edge], early.get(None, math.inf))
    roots = []
    for i in range(1, 22):  # each start before the root
        for j in range(i + 1, 41):
            other, _ = walk(g, motion, band, i / 40, j / 40)
            if other is not None:
                roots.append(other)
    assert min(roots) < 0.5
    assert bound <= min(roots)


def test_a_settle_is_bounded_by_its_roundoff_over_the_slope():
    """g = 0.5 - t, on a line with the ends of its forms at 0.25, 0.5 and 0.75, reads zero at 0.5: the
    walk settles there, as a store that empties at the end of a step. It bounds a settle of another
    search to the roundoff of the read over the slope before there, inside the piece from 0.25, and
    each search from a later start, in a window that ends no later, places its change at or after it."""

    def g(t):
        return 0.5 - t

    def motion(s, e):
        return dense.line(g(s), -1.0, e - s)

    def no_band(t):
        return 0.0

    ends = (0.25, 0.5, 0.75)
    early = {}
    found, edge = walk(g, motion, no_band, 0.0, 1.0, early, settles=True, breaks=ends)
    assert found == 0.5
    bound = min(early.get(edge, math.inf), early[None])
    assert 0.25 <= bound <= 0.5
    for i in range(1, 20):  # each start before the settle
        for j in range(i + 1, 41):
            other, _ = walk(g, motion, no_band, i / 40, j / 40, settles=True, breaks=ends)
            assert other is None or other >= bound
