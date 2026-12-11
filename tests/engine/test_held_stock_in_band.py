"""A stock that a moment leaves inside its own band of a bound, off the bound, goes on to the bound where
the step after goes on moving it there, and meets it at its root; else it counts as on the bound and
keeps its level while it is held (docs/language/numerics.md, "The band rule": a moment that changes
nothing about the motion of a stock changes no answer; "Intervals and bounds": "A stock inside its own
band of a bound counts as on the bound, for sharing, comparisons and triggers. The residual on its books
stays."; and "A stock held on its bound reads its bound: while it is held, its level does not change.";
docs/design/decisions.md, change 29, rule 3, which change 37 keeps: "A stock within its own comparison
band of a bound or a threshold counts as on it. The residual in its books does not change this."). The
way puts no held stock on its bound: that move would make or destroy an amount.

The model: a store `waiting` of the scale 100 L (its band at a bound of 0 L or of 100 L is 1e-7 L)
that a flow `fill` moves at 2 L/h toward a bound: from 16 L down to its lower bound 0 L, or from 84 L
up to its upper bound 100 L. It reaches the bound at 8 h, and it is in the band of the bound from
8 h - 5e-8 h on. At AT = 8 h - 2.5e-8 h, 5e-8 L from its bound and inside the band, a moment comes on
one path of a run. On these, the store goes on toward its bound from the moment, and meets it at its
root, at 8 h (`GOES_ON`):

- `write`: a stage writes another value of a setting that the request of the flow reads (the request is
  `min(cap, 2 L/h)`, and `cap` goes from 3 L/h to 4 L/h), so the set is made again with the same rate (a
  write of the value that is there changes nothing, and makes no set again);
- `start`: a stage starts an occurrence with a flow of 0 L/h on the store;
- `finish`: an occurrence with a flow of 0 L/h on the store finishes;
- `contact`: another store reaches its bound, and the request of the flow reads the rate that stops
  there (`max(2 L/h, feed)`, 2 L/h on each side);
- `inside`: another store of the same set reaches its bound (a contact inside the instance);
- `switch`: the request switches on the time, from 2 L/h to 1.999 L/h: the store meets its bound 5e-8 L
  / 1.999 L/h after AT.

On these, the moment holds it, and from there to the horizon the stock keeps one float level, about
5e-8 L from its bound, its flow has the rate zero, and the books hold no residue of it:

- `stock`: a stage writes the stock into the band, 5e-8 L from its bound, and the request that moves it
  (before, the stock holds its level);
- `stop`: a stage writes the setting that the request `min(cap, 2 L/h)` reads to 0 L/h: the stock stops
  inside the band;
- `begin`: the run starts with the store 5e-8 L from its bound (the stock starts inside its range).

At 12 h the stage `later` writes `seen` (1 L where `waiting <= 0 L`, `>= 100 L` at the upper bound) and
`equal` (1 L where `waiting == bound`), and arms the trigger of `watch` on the same comparison: both
comparisons read the stock on its bound, and the trigger fires at 12 h. A run that stops at the moment at
AT (the stage `mark`), or at 12 h, and resumes from its checkpoint file or in place gives the same
record bit for bit. The oracle (tests/reference) gives the store the same level, exactly.

A method that cannot hold a path's program stops by name (`method_cannot_hold`): there the path does
not occur."""

from fractions import Fraction

import pytest

from napkin.engine.numerics import bound_band
from napkin.engine.timeline import Plan, Run, dumps, loads, read, resume
from napkin.program.canonical import value_bytes
from napkin.program.checkpoint import Breakpoint, Checkpoint
from napkin.program.config import METHODS
from napkin.program.record import Key
from tests.engine.test_threshold_transfer_placement import use_method
from tests.reference.from_program import run_of, values_at

AT = 8 - 2.5e-8
OFF = 5e-8  # the distance of the store from its bound at AT, in L
SCALE = 100.0
PATHS = ('write', 'stock', 'stop', 'start', 'finish', 'contact', 'inside', 'switch', 'begin')
# The paths on which the store goes on toward its bound from AT, and the rate at which it does, in L/h.
GOES_ON = {'write': 2, 'start': 2, 'finish': 2, 'contact': 2, 'inside': 2, 'switch': 1.999}
# The paths whose program a method cannot hold (`method_cannot_hold`).
CANNOT = {
    'family': {'start', 'finish', 'inside', 'switch'},
    'lines': {'switch'},
    'component': {'contact'},
    'declared': {'switch'},
    'sparse': set(),
    'moving_declared': set(),
}
WAITING = Key('yard', ('waiting',))


def source(path, side):
    """The program of a path (module docstring), toward the lower or the upper bound."""
    lower = side == 'lower'
    bound = '0 L' if lower else '100 L'
    near = (0.0 if lower else 100.0) + (OFF if lower else -OFF)
    toward = 'this.waiting -> SINK' if lower else 'SOURCE -> this.waiting'
    sign = '<=' if lower else '>='
    level = f'{16 if lower else 84} L'
    if path == 'begin':
        level = f'{near!r} L'
    if path == 'stock':
        level = f'{near + (2 if lower else -2) * AT!r} L'
    if lower:
        stock = f'waiting: L = {level} in [0,] scale 100 L'
    else:
        stock = f'waiting: L = {level} in [, 100 L] scale 100 L'
    request = '2 L/h'
    lines, events = [], []
    starts = ['yard.mark.start()', 'yard.later.start()']
    if path in ('write', 'stock', 'stop'):
        lines.append(f'cap: L/h = {"0 L/h" if path == "stock" else "3 L/h"}')
        request = 'formula(this.cap)' if path == 'stock' else 'formula(min(this.cap, 2 L/h))'
        writes = [f'this.cap = {({"stock": "2 L/h", "stop": "0 L/h"}).get(path, "4 L/h")}']
        if path == 'stock':
            writes.insert(0, f'this.waiting = {near!r} L')
        body = ''.join(f'\n            {each}' for each in writes)
        events.append(f'    check = event():\n        after {AT!r} h:{body}')
        starts.append('yard.check.start()')
    if path == 'start':
        events.append(
            f'    tap = event():\n        flow leak: {toward}\n            request = 0 L/h\n        after 1 h'
        )
        events.append(f'    opener = event():\n        after {AT!r} h:\n            this.tap.start()')
        starts.append('yard.opener.start()')
    if path == 'finish':
        events.append(
            f'    tap = event():\n        flow leak: {toward}\n            request = 0 L/h\n        after {AT!r} h'
        )
        starts.append('yard.tap.start()')
    if path == 'contact':
        lines.append(f'tank: L = 0 L in [, {AT!r} L] scale 100 L')
        lines.append('flow feed: SOURCE -> this.tank\n        request = 1 L/h')
        request = 'formula(max(2 L/h, this.feed.actual_rate))'
    if path == 'inside':
        lines.append(f'other: L = {AT!r} L in [0,] scale 100 L')
        lines.append('flow drain: this.other -> SINK\n        request = 1 L/h')
        lines.append('flow link: this.other -> this.waiting\n        request = 0 L/h')
    if path == 'switch':
        request = f'formula(2 L/h if t < {AT!r} h else 1.999 L/h)'
    values = ['marked: L = 0 L', 'seen: L = 0 L', 'equal: L = 0 L', 'armed: L = 0 L', 'fired: L = 0 L']
    declarations = '\n    '.join([stock, *lines, *values])
    mark = 0.0 if path == 'begin' else AT
    return (
        f"""scenario "A store held inside the band of its bound"
    horizon 20 h
yard:
    {declarations}
    flow fill: {toward}
        request = {request}
    mark = event():
        after {mark!r} h:
            this.marked = 1 L
    later = event():
        after 12 h:
            this.marked = 2 L
            this.seen = 1 L if this.waiting {sign} {bound} else 2 L
            this.equal = 1 L if this.waiting == {bound} else 2 L
            this.armed = 1 L
    watch = event():
        when this.armed >= 1 L and this.waiting {sign} {bound}:
            this.watch.start()
        after 0 h:
            this.fired = 1 L
"""
        + ''.join(each + '\n' for each in events)
        + '\n'.join(starts)
        + '\n'
    )


def runs(made, method):
    """The record of a run, after checking that a run which stops at the stage `mark` (the moment that
    holds the store) or at the stage `later` (12 h) and resumes, from its checkpoint file or in place,
    gives the same record bit for bit."""
    record = Run(Plan.of(made.program, made.configuration)).run()
    assert record.failure is None, record.failure
    straight = value_bytes(record)
    for stage in ('yard.mark.step[0]', 'yard.later.step[0]'):
        run = Run(Plan.of(made.program, made.configuration), (Breakpoint(stage),))
        stop = run.run()
        assert isinstance(stop, Checkpoint), stop
        assert run.ways.instance_of('yard.fill').method == method
        again = resume(made.program, loads(dumps(stop)))
        in_place = run.resume()
        assert value_bytes(again) == straight, stage
        assert value_bytes(in_place) == straight, stage
    return record


@pytest.mark.parametrize(
    ('path', 'side', 'method'),
    [
        pytest.param(path, side, method, id=f'{path}-{side}-{method}')
        for path in PATHS
        if path not in GOES_ON
        for side in ('lower', 'upper')
        for method in METHODS
        if path not in CANNOT[method]
    ],
)
def test_a_stock_held_inside_its_band_counts_as_on_its_bound_and_keeps_its_level(path, side, method):
    made = use_method(source(path, side), method, 'fill')
    record = runs(made, method)
    bound = 0.0 if side == 'lower' else 100.0
    times = [0.0 if path == 'begin' else AT, 9.0, 10.0, 12.0, 16.0, 20.0]
    levels, rates = read(record, made.program, ['yard.waiting', 'yard.fill.actual_rate'], times)
    # One float level from the moment that holds the stock to the horizon, inside its band and off its
    # bound: the residual stays, and the books hold no residue of a move onto the bound.
    (level,) = set(levels.values)
    assert level - bound == pytest.approx(OFF if side == 'lower' else -OFF, rel=0, abs=1e-13)
    factor = Plan.of(made.program, made.configuration).units.comparisons.factor
    assert abs(level - bound) <= float(bound_band(factor, max(SCALE, bound), level))
    assert abs(dict(record.manifest.residues).get('yard.waiting', 0.0)) < 1e-12
    assert set(rates.values) == {0.0}
    on_bound(record, made)
    oracle(made, [Fraction(20)], [level])


@pytest.mark.parametrize(
    ('path', 'side', 'method'),
    [
        pytest.param(path, side, method, id=f'{path}-{side}-{method}')
        for path in GOES_ON
        for side in ('lower', 'upper')
        for method in METHODS
        if path not in CANNOT[method]
    ],
)
def test_a_stock_that_goes_on_inside_its_band_meets_its_bound_at_its_root(path, side, method):
    """From AT, 5e-8 L from its bound, the store moves on at its rate (`GOES_ON`) and meets its bound at
    its root: at 8 h at 2 L/h, and 5e-8 L / 1.999 L/h after AT on the path `switch`. From there it rests on
    its bound, at the rate zero."""
    made = use_method(source(path, side), method, 'fill')
    record = runs(made, method)
    bound = 0.0 if side == 'lower' else 100.0
    meets = AT + OFF / GOES_ON[path]
    (history,) = [history for history in record.histories if history.key == WAITING]
    reached = min(float(piece.t) for piece in history.pieces if piece.value == bound)
    assert reached == pytest.approx(meets, rel=0, abs=1e-12)
    times = [AT, 9.0, 10.0, 12.0, 16.0, 20.0]
    levels, rates = read(record, made.program, ['yard.waiting', 'yard.fill.actual_rate'], times)
    assert levels.values[0] - bound == pytest.approx(OFF if side == 'lower' else -OFF, rel=0, abs=1e-13)
    assert set(levels.values[1:]) == {bound}
    assert set(rates.values[1:]) == {0.0}
    assert abs(dict(record.manifest.residues).get('yard.waiting', 0.0)) < 1e-12
    on_bound(record, made)
    oracle(
        made,
        [Fraction((meets + AT) / 2), Fraction(20)],
        [bound + (OFF if side == 'lower' else -OFF) / 2, bound],
    )


def on_bound(record, made):
    """Comparisons and a trigger at 12 h count the store as on its bound."""
    flags = read(record, made.program, ['yard.seen', 'yard.equal', 'yard.fired'], [20.0])
    assert [reading.values for reading in flags] == [(1.0,), (1.0,), (1.0,)]
    assert [entry.t for entry in record.entries('fire', 'yard.watch.when[0]')] == [12.0]


def oracle(made, times, levels):
    """The oracle gives the store each level of `levels` at the time of `times`, to the roundoff of the
    floats of the program (1e-13 L), and the flags of `on_bound`."""
    found, failure = run_of(made.program, made.configuration)
    assert failure is None
    exact = values_at(found, made.program, [WAITING], times)[WAITING]
    for value, level in zip(exact, levels, strict=True):
        assert float(value) == pytest.approx(level, rel=0, abs=1e-13)
    flags = [Key('yard', (name,)) for name in ('seen', 'equal', 'fired')]
    assert [values_at(found, made.program, [key], [Fraction(20)])[key][0] for key in flags] == [1, 1, 1]


@pytest.mark.parametrize(
    ('path', 'method'),
    [(path, method) for method in METHODS for path in sorted(CANNOT[method])],
)
def test_a_method_that_cannot_hold_a_path_stops_by_name(path, method):
    made = use_method(source(path, 'lower'), method, 'fill')
    record = Run(Plan.of(made.program, made.configuration)).run()
    assert record.failure is not None
    assert record.failure.detail('kind') == 'method_cannot_hold'
