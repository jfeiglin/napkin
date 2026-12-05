"""The switching surfaces of a moving set (`continuous/integrate.py`, `surfaces_of`), and where a surface
changes inside a step (`engine/locate.py`, `first_change`, by the band rule of docs/language/numerics.md).

A rate with `min`, `max`, `clip`, `abs` or a comparison is smooth on each side of a surface and
has a kink or a jump on it. A step of the solver ends on such a surface, so that no step has both
sides in it. The surfaces are stated here by the rule, for one rate that has each
form; and a run whose rate has a kink at a time with a closed form ends a segment there.

The locator is stated on surfaces with a closed form: a step that starts on its side changes at the
root; one that starts on the band makes no event at its start; a start past the band on the far side
is read with its far edge one band beyond; an excursion between the ends of a step is found by the
certified walk; a line changes at its closed form; a change next to the start of a step is at the first
instant past it; and a contact whose band is below the roundoff of its values takes the level next to its
root (audit 4.3).
"""

import itertools
import math

import pytest

from napkin.core import expr
from napkin.engine import read, run
from napkin.engine.continuous import integrate
from napkin.engine.continuous.dense import Motion
from napkin.engine.field import at_start
from napkin.engine.locate import ARRIVAL, CROSSING, EXIT, OUTSIDE, Line, first_change, next_to_root, rule
from napkin.engine.numerics import ROOT_TOLERANCE
from napkin.engine.timeline import Plan, Run
from napkin.model.compile import compile_text
from napkin.program import build
from napkin.program.build import (
    SOURCE,
    Builder,
    clip,
    flow,
    fmax,
    fmin,
    formula,
    ifelse,
    input_,
    q,
    this,
    value,
)
from napkin.program.config import Configuration, Request
from napkin.program.record import Key

UNITS = {'person': {'people': 1}, 'h': {'time': 1}}


def level_of(rate, *inputs, horizon=5):
    """A level that fills from outside at `rate`, a formula of the level and of the inputs."""
    b = Builder(UNITS)
    b.entity(
        's',
        *inputs,
        value('level', 'person', 0, lower=0),
        flow('fill', SOURCE, this.level, request=formula(rate)),
    )
    return b.finish(), Configuration(Request(horizon))


def test_the_surfaces_of_a_run_are_those_of_each_form_with_a_side_that_moves():
    """One rate with each form. By the rule: `min` and `max` have a surface for each pair of their
    values; `clip` has one at each end; `abs` has one where its value is zero; a comparison of order
    has one where its sides are equal, and a comparison of equality has none (`level + mid != mark`).
    A pair with no side that moves between moments is no surface: the two inputs of the last `min`
    never change."""
    hour, none = q(1, 'h'), q(0, 'person/h')
    level = this.level
    rate = (
        fmin(level, this.cap) / hour
        + clip(level, this.low, this.high) / hour
        + build.call('abs', level - this.mid) / hour
        + ifelse(level > this.mark, this.gain, none)
        + ifelse(level + this.mid != this.mark, this.gain, none)
        + fmax(this.low, this.mid, level) / hour
        + fmin(this.cap, this.high) / hour
    )
    people = [input_(name, 'person', number) for name, number in (('cap', 9), ('low', 1), ('high', 8))]
    people += [input_('mid', 'person', 4), input_('mark', 'person', 6), input_('gain', 'person/h', 2)]
    program, configuration = level_of(rate, *people)
    _, _, (way,) = at_start(Run(Plan.of(program, configuration)))
    found = [(expr.text(a), expr.text(b_)) for a, b_ in way.surfaces]
    assert len(found) == len(set(found))
    assert set(found) == {
        ('s.level', 's.cap'),
        ('s.level', 's.low'),
        ('s.level', 's.high'),
        ('s.level - s.mid', '0'),
        ('s.level', 's.mark'),
        # `max` of three values: each pair with the level; the pair of the two inputs does not move.
        ('s.low', 's.level'),
        ('s.mid', 's.level'),
    }


class _Asked(dict):
    """Signs that keep each switch whose side is asked of them."""

    def __init__(self, signs):
        super().__init__(signs)
        self.asked = set()

    def get(self, key, default=None):
        self.asked.add(key)
        return super().get(key, default)

    def __getitem__(self, key):
        self.asked.add(key)
        return super().__getitem__(key)

    def __contains__(self, key):
        self.asked.add(key)
        return super().__contains__(key)


def test_the_branches_of_a_formula_depend_on_the_sides_of_its_own_switches_alone():
    """A formula with the branches of some signs (`integrate.branch_expression`) is the same node for any
    signs that agree on the switches of `integrate.branch_keys`: a comparison of order, each pair of
    `min` and `max`, each end of `clip`, `abs` against zero, each end of a membership. Each switch
    whose side it asks is varied (one of equality is asked and changes nothing), and another switch
    keeps the signs from being empty. The sparse integrator keeps the node of each formula by these
    signs (`Vector._branch`)."""
    a, b, c = expr.ref('a'), expr.ref('b'), expr.ref('c')
    other = (expr.ref('d'), expr.const(0))
    sources = (
        expr.if_else(
            expr.compare(['lt', 'le'], [a, b, c]),
            expr.call('min', [a, b, c]),
            expr.binary('add', expr.call('clip', [a, b, c]), expr.call('abs', [expr.binary('sub', a, c)])),
        ),
        expr.call('max', [expr.call('within', [a, b, c]), expr.compare(['eq'], [b, c])]),
    )
    for source in sources:
        keys = integrate.branch_keys(source)
        asked = _Asked({other: 1})
        integrate.branch_expression(source, asked)
        varied = sorted(asked.asked - {other}, key=lambda pair: (expr.text(pair[0]), expr.text(pair[1])))
        assert set(keys) <= set(varied)
        for signs in itertools.product((-1, 0, 1, None), repeat=len(varied)):
            chosen = {key: sign for key, sign in zip(varied, signs, strict=True) if sign is not None}
            mine = {key: chosen[key] for key in keys if key in chosen}
            assert integrate.branch_expression(source, {**chosen, other: -1}) is integrate.branch_expression(
                source, {**mine, other: 1}
            )


def test_a_segment_ends_where_the_rate_changes_its_branch():
    """The level rises at `max(0.2, 1 - level)` an hour from 0. It is `1 - exp(-t)` until its rate
    falls to 0.2, at `t = ln 5`, and it rises at 0.2 an hour after that. The record has a piece that
    starts at that time, and the level at the horizon of 5 h is `0.8 + 0.2 (5 - ln 5)`."""
    rate = fmax(q(0.2, 'person/h'), (q(1, 'person') - this.level) / q(1, 'h'))
    program, configuration = level_of(rate)
    record = run(program, configuration)
    switch = math.log(5)
    starts = [piece.t for piece in record.history(Key('s', ('level',))).pieces]
    assert min(abs(t - switch) for t in starts) < 1e-6, starts
    (level,) = read(record, program, ['s.level'], [1.0, 5.0])
    assert level.values == pytest.approx((1 - math.exp(-1), 0.8 + 0.2 * (5 - switch)), rel=1e-6)


def quadratic(value, rate, curvature):
    """A surface g(t) = value + rate t + curvature t^2, and its motion over a piece (`dense.Motion`):
    its value and rate at the start of the piece, how far its rate moves over it, and how far it moves."""

    def g(t):
        return value + rate * t + curvature * t * t

    def motion(s, e):
        slope, length = rate + 2 * curvature * s, e - s
        spread = 2 * abs(curvature) * length
        return Motion(g(s), slope, spread, abs(slope) * length + abs(curvature) * length**2, abs(g(s)))

    return g, motion


def test_the_band_rule_watches_the_surface_from_its_side_and_the_band_from_on_it():
    """From its own side (g > 0) a step watches the arrival at the surface; from the band, at the
    surface or past it, the exit past the band and, after an exit on its own side, the arrival; from
    past the band on the far side, the same with the far edge one band beyond its start. A step that
    holds the band watches its two edges, the one on the side of a start out of it one band further."""
    (arrival,) = rule(1, 0.5, 0.1)
    assert (arrival.level, arrival.sign, arrival.kind) == (0.0, -1, ARRIVAL)
    far, inside = rule(1, -0.05, 0.1)
    assert (far.level, far.sign, far.kind, far.place) == (-0.1, -1, EXIT, OUTSIDE)
    assert (inside.level, inside.sign, inside.then) == (0.1, 1, (arrival,))
    assert not far.past(-0.1, 0) and far.past(-0.10000000000000002, 0)
    far, _ = rule(1, -0.5, 0.1)
    assert far.level == pytest.approx(-0.6)
    low, high = rule(0, 0.0, 0.1)
    assert (low.level, high.level) == (-0.1, 0.1)
    low, high = rule(0, 0.3, 0.1)
    assert (low.level, high.level) == (-0.1, pytest.approx(0.4))


def test_a_step_that_starts_on_the_band_makes_no_event_at_its_start():
    """g = -t from 0 with a band of 0.1: the step that holds g > 0 starts at the surface and leaves the
    band past it at the first instant past 0.1 h; the step that holds the band leaves it there too. g = t
    leaves the band on the step's own side: no event in the step, which then watches the arrival."""
    beyond = math.nextafter(0.1, math.inf)
    assert first_change(lambda t: -t, 0.0, 1.0, band=0.1) == beyond
    assert first_change(lambda t: t, 0.0, 1.0, band=0.1, held=0) == beyond
    assert first_change(lambda t: t, 0.0, 1.0, band=0.1) is None
    # g = -t from 0, held below (g < 0): at once on its own side.
    assert first_change(lambda t: -t, 0.0, 1.0, band=0.1, held=-1) is None


def test_a_step_on_its_side_changes_at_the_root_and_the_walk_finds_an_excursion_between_its_ends():
    """g = (t - 1)^2 - 1/4 on [0, 2] is 3/4 at both ends and reaches zero at 1/2 h. Its ends alone say
    nothing; the walk over its motion halves the step where g can turn and finds the root, to the time
    precision of a root (ROOT_TOLERANCE, absolute and relative)."""
    g, motion = quadratic(0.75, -2.0, 1.0)
    assert first_change(g, 0.0, 2.0) is None
    at = first_change(g, 0.0, 2.0, motion)
    assert abs(at - 0.5) <= ROOT_TOLERANCE * 1.5


def test_a_start_past_the_band_on_the_far_side_is_read_after_it_comes_over():
    """A moment that groups a switch holds its far side from before its time: g = -1 + 4t - 2t^2 holds
    g > 0, with a band of 0.1, from -1. It comes over the surface, leaves the band on its own side, and
    comes back to the surface at 1 + sqrt(1/2) h, where the step changes (no event while it comes over).
    One that goes one band further past its start on the far side leaves at a band exit."""
    g, motion = quadratic(-1.0, 4.0, -2.0)
    at = first_change(g, 0.0, 2.0, motion, band=0.1)
    assert at == pytest.approx(1 + math.sqrt(0.5), rel=0, abs=4 * ROOT_TOLERANCE)
    g, motion = quadratic(-1.0, -1.0, 0.0)
    assert first_change(g, 0.0, 2.0, motion, band=0.1) == pytest.approx(0.1)


def test_a_surface_on_a_line_changes_at_its_closed_form():
    """A stock at 5 at 0 h that falls at 2 an hour reaches 0 at 2.5 h exactly, from any step that holds
    it; one that starts on the band of its face, past it, leaves the band at the first float past it;
    a line through two points changes at their secant."""
    falling = Line(0.0, 5.0, -2.0)
    assert first_change(None, 2.0, 3.0, exact=falling) == 2.5
    assert first_change(None, 2.0, 2.4, exact=falling) is None
    band = 1e-9
    past = Line(0.0, -band / 2, -2.0)
    edge = math.nextafter(-band, -math.inf)
    assert first_change(None, 0.0, 1.0, band=band, exact=past) == (edge + band / 2) / -2.0
    assert Line.through(1.0, 3.0, 4.0, -3.0).root() == 2.5


def test_a_root_is_placed_to_the_time_precision_of_every_crossing():
    """The root of an occurrence's amount against its allowance (`timeline.occurrences`) is placed as
    every root: within ROOT_TOLERANCE of it, absolute and relative, also far from 0 h."""
    for start in (0.0, 1000.0, 1e6):
        exact = start + 1 / 3

        def excess(t, exact=exact):
            return t - exact

        at = first_change(excess, start, start + 1, held=None)
        assert abs(at - exact) <= ROOT_TOLERANCE * (1 + abs(exact)) * 2


def test_a_change_read_to_the_crossing_tolerance_is_the_first_time_read_past_it():
    """A keyed read that holds one entry and selects another from 0.3 h is placed to within the
    crossing tolerance, at the first time read past the change."""
    at = first_change(lambda t: 1.0 if t < 0.3 else -1.0, 0.0, 1.0, place=CROSSING, crossing=1e-6)
    assert 0.3 <= at <= 0.3 + 1e-6


def test_a_change_next_to_the_start_of_a_step_is_at_the_first_instant_past_it():
    """A change of a step is in (start, end]. g is 1e-300 at the start and -1 after it: its root lies
    between the start and the next representable instant, where the change is placed, also when the band
    of the operands asks for adjacent instants."""
    start = 1000.0

    def g(t):
        return 1e-300 if t == start else -1.0

    after = math.nextafter(start, math.inf)
    assert first_change(g, start, 1001.0, held=None, side=1, within=lambda t, gap: gap == 0) == after


def test_the_level_next_to_a_root_is_taken_on_the_side_that_the_run_reached():
    """(c^2 / 4000^2 - 0.5) / 0.5 has its root at c = 2000 sqrt(2). Near 0.5 the roundoff of the values
    is 1.1e-16, so the two levels of c next to the root leave residuals of 2.2e-16: more than a band of
    1e-9 times a floor of 1.25e-7. The level next to the root is taken on the side of the level reached."""

    def residual(level):
        return (level * level / (4000.0 * 4000.0) - 0.5) / 0.5

    level = 2000 * math.sqrt(2)
    while residual(level) >= 0:
        level = math.nextafter(level, -math.inf)
    while residual(math.nextafter(level, math.inf)) < 0:
        level = math.nextafter(level, math.inf)
    low, high = level, math.nextafter(level, math.inf)
    assert min(abs(residual(low)), abs(residual(high))) > 1e-9 * 1.25e-7
    assert next_to_root(low, residual, 2829.0) == high
    assert next_to_root(high, residual, 2828.0) == low
    assert next_to_root(low, residual, 2828.0) == low
    assert next_to_root(2828.0, residual, 2828.0) is None


@pytest.mark.parametrize(('mark', 'tick', 'bar'), [(4000, 5, 0.5), (5000, 3, 0.3)])
def test_a_comparison_of_a_square_over_a_large_scale_with_a_number_completes(mark, tick, bar):
    """Audit 4.3: signal = clock^2 / mark^2, with clock = tick t, reaches bar at t1 = mark sqrt(bar) / tick,
    where the branch max(0, x) of target turns on. The band of x = (signal - bar) / (1 - bar) against 0,
    1e-9 times a floor of 1 / ((1 - bar) mark^2), is below the roundoff of x near the root (2.2e-16 and
    7.9e-17): the contact takes the level of clock next to the root, on the side that the run reached
    (`Triggers.anchor`), and the run completes. After t1, u = level - 1 L follows u' = (a t^2 - c - u) / L,
    with a = 2 tick^2 / ((1 - bar) mark^2), c = 2 bar / (1 - bar) and L = 100 h, from u(t1) = 0:
    u = p(t) - p(t1) e^(-(t - t1) / L), with p(t) = a t^2 - 2 a L t + 2 a L^2 - c."""
    horizon = round(mark / tick * 1.3 + 100)
    text = SQUARE.format(mark=mark, tick=tick, bar=bar, horizon=horizon)
    compiled = compile_text(text, {'h': {'time': 1}, 'L': {'volume': 1}})
    record = Run(Plan.of(compiled.program, compiled.configuration)).run()
    assert record.failure is None, record.failure
    a, c = 2 * tick**2 / ((1 - bar) * mark**2), 2 * bar / (1 - bar)
    lag, t1 = 100.0, mark * math.sqrt(bar) / tick

    def p(t):
        return a * t * t - 2 * a * lag * t + 2 * a * lag * lag - c

    times = [horizon * k / 4 for k in range(1, 5)]
    expected = [1 + (p(t) - p(t1) * math.exp(-(t - t1) / lag) if t > t1 else 0) for t in times]
    (reading,) = read(record, compiled.program, ['tank.level'], times)
    assert list(reading.values) == pytest.approx(expected, rel=1e-9, abs=1e-9)


SQUARE = """scenario "A comparison of a square over a large scale with a number"
    horizon {horizon} h

tank:
    clock: L = 0 L
    level: L = 1 L in [1 L,]
        outflow.capacity = 1000 L/h
    signal = formula(this.clock * this.clock / ({mark} L * {mark} L))
    target = formula(1 L + 2 L * max(0, (this.signal - {bar}) / (1 - {bar})))
    flow tick: SOURCE -> this.clock
        request = {tick} L/h
    flow grow: SOURCE -> this.level
        request = formula(max(0 L, this.target - this.level) / (100 h))
    flow shrink: this.level -> SINK
        request = formula(max(0 L, this.level - this.target) / (100 h))
"""
