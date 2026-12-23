"""A formula that cannot be evaluated inside a piece of its history (`timeline/record.py`, `formula`).

The record makes the history of a formula from the histories of what it reads, after the run. A
formula that cannot be evaluated holds `Unavailable` with the reason (D7). It failed only where it
was evaluated at the start of a piece: inside one (a yes/no whose interval is reversed once an end
that moves passes the other, agent E's finding) the failure escaped `run()` as a bare exception, and
a number that failed inside a piece held `Unavailable` over the whole piece, also where it has a
value. The rule: a formula holds its values up to where it cannot be evaluated, found to within the
crossing tolerance of the run as a change of a yes/no is, and `Unavailable` with the reason from
there, on every path that reads it: its pieces (`Reader.history`, a fit of the reader's values, as
the record keeps no history of a formula), the record's reader, a report, and the run store, cold
and warm at each horizon. The run itself never evaluates
these formulas, and finishes.

The expected values are worked by hand. A plant's `lo` rises from 0 L at 1 L/h toward `hi` = 1 L,
around x = 0.5 L: x is in [lo, hi] until 0.5 h, out of it until 1 h, and from 1 h the interval is
reversed, an error that names itself (`ops.REVERSED`). A tank drains from 3 L at 1 L/h, and a keyed
read selects a level by the tank's water in litres: the level of rank 2 to 1 h, of rank 1 to 2 h,
then none (no member has a key at or below the water). The reason writes the read as the model
writes it: its key is `this.water / (1 L)`, not the name of the read in a node (`q(1, 'L')`).
"""

from __future__ import annotations

import math
import textwrap
from dataclasses import replace
from itertools import pairwise

import pytest

from napkin import store
from napkin.core import ops
from napkin.engine import read, run
from napkin.engine.report import report
from napkin.engine.timeline.record import Reader
from napkin.model.compile import compile_text
from napkin.program.record import Key, Unavailable

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}
CROSSING = 1e-6  # the times read stand this far from each change, which a record finds to 1e-8 h

PLANT = """
    scenario "Moving ends"
        horizon 4 h

    plant:
        lo: L = 0 L in [0,]
        hi: L = 1 L
        x: L = 0.5 L
        ok = formula(this.x in [this.lo, this.hi])
        level = formula(2 L if this.x in [this.lo, this.hi] else 3 L)
        flow fill: SOURCE -> this.lo
            request = 1 L/h
    """

LEVELS = """
    scenario "Moving key"
        horizon 4 h

    Level:
        input rank = 1
        height: L = 10 L

    low: Level
        rank = 1
        height = 10 L
    high: Level
        rank = 2
        height = 20 L

    tank:
        water: L = 3 L in [0,]
        flow drain: this.water -> SINK
            request = 1 L/h
        pick = formula(Level.instances.by(rank).at(this.water / 1 L).height)
    """

# Each formula: its path, the text of its model, and its values by hand on each stretch of time
# (from, to, value), the last `Unavailable` with the words of its reason.
CASES = {
    'yes/no': ('plant.ok', PLANT, [(0, 0.5, True), (0.5, 1, False), (1, 4, ops.REVERSED)]),
    'number': ('plant.level', PLANT, [(0, 0.5, 2.0), (0.5, 1, 3.0), (1, 4, ops.REVERSED)]),
    'keyed': (
        'tank.pick',
        LEVELS,
        [
            (0, 1, 20.0),
            (1, 2, 10.0),
            (2, 4, 'Level.instances.by(rank).at(this.water / (1 L)).height: no member has a key at or below'),
        ],
    ),
}


def compiled(text):
    return compile_text(textwrap.dedent(text), UNITS)


def expected(stretches, t):
    """The value at t by hand, away from the ends of the stretches."""
    return next(value for start, end, value in stretches if start < t < end)


def agrees(found, value):
    """Whether a value read is the value by hand: a number, a yes/no, or `Unavailable` whose reason
    holds the text."""
    if isinstance(value, str):
        return isinstance(found, Unavailable) and value in found.reason
    return not isinstance(found, Unavailable) and found == pytest.approx(value)


def times(stretches, horizon):
    """Times inside each stretch up to the horizon, and on each side of its ends."""
    found = []
    for start, stop, _ in stretches:
        end = min(stop, horizon)
        if start < end:
            found += [start + CROSSING, 0.5 * (start + end), end - CROSSING]
    return found


@pytest.mark.parametrize('case', sorted(CASES))
def test_a_formula_holds_its_values_until_it_cannot_be_evaluated_and_unavailable_from_there(case):
    path, text, stretches = CASES[case]
    model = compiled(text)
    record = run(model.program, model.configuration)
    assert record.failure is None
    owner, name = path.split('.')
    key = Key(owner, (name,))
    at = times(stretches, 4)
    pieces = Reader(record, model.program).history(key)
    for t in at:
        assert agrees(pieces.at(t), expected(stretches, t)), (t, pieces.at(t))
    for found in (
        read(record, model.program, [path], at)[0].values,
        report(record, model.program, model.configuration, [path], at).values[0].values,
    ):
        for t, value in zip(at, found, strict=True):
            assert agrees(value, expected(stretches, t)), (t, value)


@pytest.mark.parametrize('case', sorted(CASES))
def test_the_run_store_gives_the_same_values_cold_and_warm_at_each_horizon(case, tmp_path):
    """The requests to 3 h and 4 h keep their own histories and each reads as a fresh run."""
    path, text, stretches = CASES[case]
    model = compiled(text)
    shorter = replace(model.configuration, request=replace(model.configuration.request, horizon=3))
    owner, name = path.split('.')
    key = Key(owner, (name,))
    at = times(stretches, 3)
    with store.use(tmp_path):
        cold = store.run(model.program, model.configuration)
        warm = store.run(model.program, model.configuration)
        short = store.run(model.program, shorter)
        again = store.run(model.program, shorter)
    fresh = run(model.program, shorter)
    # One record however the store got there, its histories included.
    assert warm == cold and short == again == fresh
    for record in (cold, warm, short, again, fresh):
        assert record.failure is None
        pieces = Reader(record, model.program).history(key)
        for t in at:
            assert agrees(pieces.at(t), expected(stretches, t)), (t, pieces.at(t))
        for t, value in zip(at, read(record, model.program, [path], at)[0].values, strict=True):
            assert agrees(value, expected(stretches, t)), (t, value)


FALLS = """
    scenario "A value that falls to zero"
        horizon 2 h

    tank:
        x: L = 1 L
        ratio = formula((t / 1 h) / (this.x / 1 L))
        safe = formula((t / 1 h) / (this.x / 1 L) if this.x > 0 L else 0)
        empty = event():
            after 1 h:
                this.x = 0 L
    tank.empty.start()
    """


def test_a_fitted_formula_fails_where_it_divides_by_zero_and_not_on_a_side_that_it_does_not_take():
    """A formula is fitted from 0 h (`Reader.history`, as `Recorder.formula` fits one). From 1 h, x is
    0 L: `ratio` holds `Unavailable` with the expression and the words of its failure, and `safe` takes
    its other side and holds 0."""
    model = compiled(FALLS)
    record = run(model.program, model.configuration)
    assert record.failure is None, record.failure.detail('message')
    reader = Reader(record, model.program)
    ratio = reader.history(Key('tank', ('ratio',))).pieces
    safe = reader.history(Key('tank', ('safe',))).pieces
    assert [float(piece.t) for piece in ratio] == [0.0, 1.0]
    assert not isinstance(ratio[0].value, Unavailable)
    assert isinstance(ratio[1].value, Unavailable) and 'a division by zero' in ratio[1].value.reason
    assert '/' in ratio[1].value.reason  # it names the expression
    assert [(float(piece.t), piece.value) for piece in safe][1:] == [(1.0, 0.0)]


EDGE = """
    scenario "An end that is not smooth"
        horizon 12 h

    tank:
        a: L = 1 L in [0,]
        b: L = 0 L in [0,]
        flow drain: this.a -> this.b
            request = formula(0.1 / 1 h * this.a)
        root = formula(sqrt(this.a / 1 L - 0.5))
        log = formula(ln(this.a / 1 L - 0.5))
        inverse = formula(1 / max(this.a / 1 L - 0.5, 0))
    """

# Each formula of `EDGE`, as a function of x = a - 0.5, and the words of its failure at x = 0.
EDGES = {
    'root': (math.sqrt, 'outside the domain'),
    'log': (math.log, 'outside the domain'),
    'inverse': (lambda x: 1 / x, 'a division by zero'),
}


@pytest.mark.parametrize('name', sorted(EDGES))
def test_a_number_that_is_not_smooth_where_it_stops_having_a_value_keeps_its_values_up_to_there(name):
    """`a` is e^(-0.1 t) L, so `a - 0.5` comes to 0 at ln(2) / 0.1 = 6.93 h. A square root, a logarithm
    and an inverse of it have a value before that time and none from it, and near it no polynomial
    holds them: the fit of the stretch before it takes shorter and shorter pieces toward its end. The
    end of that stretch was a time found past the change, by the crossing tolerance at most, so a
    sample of a short piece had no value, and the whole stretch held `Unavailable`: from the start
    of the piece of `a`, about an hour before. The end of a stretch that has a value is the first time
    at which the number has none (`record._numbers`), so each of its samples has one."""
    model = compiled(EDGE)
    record = run(model.program, model.configuration)
    assert record.failure is None, record.failure.detail('message')
    exact, words = EDGES[name]
    stop = math.log(2) / 0.1
    history = Reader(record, model.program).history(Key('tank', (name,)))
    unavailable = [piece for piece in history.pieces if isinstance(piece.value, Unavailable)]
    assert [float(piece.t) for piece in unavailable] == [pytest.approx(stop, abs=1e-8)]
    assert words in unavailable[0].value.reason
    for t in (1.0, 6.5, 6.9, 6.93):
        assert history.at(t) == pytest.approx(exact(math.exp(-0.1 * t) - 0.5), rel=1e-6), t
    assert isinstance(history.at(7.0), Unavailable)


# The edge again, at other sizes and rates: `a` drains from `size` L at `rate`/h toward `level` L.
# What decides whether the fit of the stretch before the end holds is how close `level` is to the
# start (k t* = ln(size / level)): the rounding of `a` is a part of `a - level` that grows as the
# end comes nearer, and the logarithm and the inverse of it amplify it without a bound. The fit
# allows that rounding (`record.fitted`, `rounding`), so the stretch keeps its values up to the end.
SIZES = {
    'half': (1, 0.1, 0.5),
    'nine tenths': (1, 0.1, 0.9),
    'nine tenths, slow': (1, 0.01, 0.9),
    'ninety-nine hundredths': (1, 0.1, 0.99),
    'four nines': (1, 0.1, 0.9999),
    'large': (100000, 0.001, 99000),
}


def sized(size, rate, level, offset=None):
    """`EDGE` with the start, the rate and the level of the end; with `offset`, the formulas read
    `a / (1 L) + offset - (level + offset)`, whose sum rounds inside the formula."""
    x = f'this.a / 1 L - {level!r}' if offset is None else f'this.a / 1 L + {offset!r} - {level + offset!r}'
    return f"""
    scenario "An end that is not smooth"
        horizon 12 h

    tank:
        a: L = {size!r} L in [0,]
        b: L = 0 L in [0,]
        flow drain: this.a -> this.b
            request = formula({rate!r} / 1 h * this.a)
        root = formula(sqrt({x}))
        log = formula(ln({x}))
        inverse = formula(1 / max({x}, 0))
    """


@pytest.mark.parametrize('name', sorted(EDGES))
@pytest.mark.parametrize('case', SIZES)
def test_a_number_that_is_not_smooth_at_its_end_keeps_its_values_at_each_size(case, name):
    """The stretch before the end has its values to the end, and is unavailable from there only, for
    each start, rate and level (`SIZES`). Before, the fit of the logarithm and of the inverse ran out
    of cuts near the end where the level was near the start, and the whole stretch was unavailable,
    from the start of the run."""
    size, rate, level = SIZES[case]
    model = compiled(sized(size, rate, level))
    record = run(model.program, model.configuration)
    assert record.failure is None, record.failure.detail('message')
    exact, _ = EDGES[name]
    stop = math.log(size / level) / rate
    history = Reader(record, model.program).history(Key('tank', (name,)))
    unavailable = [piece for piece in history.pieces if isinstance(piece.value, Unavailable)]
    assert [float(piece.t) for piece in unavailable] == [pytest.approx(stop, abs=1e-8)]
    for part in (0.5, 0.9, 0.99):
        t = part * stop
        assert history.at(t) == pytest.approx(exact(size * math.exp(-rate * t) - level), rel=1e-6), t


@pytest.mark.parametrize('name', ['log', 'inverse'])
def test_a_number_whose_fit_runs_out_of_cuts_keeps_its_values_before_there(name):
    """A formula that adds 1000 to the level and takes 1000.9 away rounds its sum to the spacing of
    1000, an error that no read shows, and that its logarithm and its inverse amplify without a
    bound near the end: from where it passes the tolerance of the fit, which is that of the start of
    the stretch, no fit holds them, and their fit runs out of cuts. The pieces that the fit found
    before the piece that missed are kept, and the number is unavailable from there to the end of
    the stretch. Each step of the solver of `a` is a stretch, which begins its cuts again: the
    inverse has a gap at the end of two of them. From the end the number is unavailable for the
    reason of the end."""
    model = compiled(sized(1, 0.1, 0.9, offset=1000))
    record = run(model.program, model.configuration)
    assert record.failure is None, record.failure.detail('message')
    exact, _ = EDGES[name]
    stop = math.log(1 / 0.9) / 0.1
    history = Reader(record, model.program).history(Key('tank', (name,)))
    pieces = history.pieces
    *missed, end = [piece for piece in pieces if isinstance(piece.value, Unavailable)]
    assert missed and all('the fit of a value' in piece.value.reason for piece in missed)
    assert 'the fit of a value' not in end.value.reason
    steps = {piece.t for piece in Reader(record, model.program).history(Key('tank', ('a',))).pieces}
    assert all(after.t in {*steps, end.t} for before, after in pairwise(pieces) if before in missed)
    assert 0.5 * stop < missed[0].t < stop == pytest.approx(end.t)
    for t in (
        0.5 * stop,
        *(0.5 * (left.t + right.t) for left, right in pairwise(pieces) if left not in missed),
    ):
        assert history.at(t) == pytest.approx(exact(math.exp(-0.1 * t) - 0.9), rel=1e-6), t
