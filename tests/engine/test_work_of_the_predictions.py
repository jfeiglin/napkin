"""A prediction does the work that the run keeps only where the run can keep it.

The run keeps a prediction from one moment to the next where nothing that it read changed and nothing
that it found came (`Triggers._kept_forecast`, tests/engine/test_kept_predictions.py). To keep it, the
run needs what tells it that what the prediction read holds (its stamps, what it read of the plan,
`Triggers._consulted`) and where a search from a later time can place each change that it found (its
bound: `_Atom.early`, `_Atom.stretch`, `_Atom.width`: `Triggers._line_read`, `Triggers._entry_bound`,
`Triggers._apart_from_band` and the steps of the walk, `locate.first_change`). A prediction whose
windows are those of the search of the moment is that search, and the run does not ask whether a
search from now is due (`Triggers._due`). A prediction that a moment reaches before the next moment
that the run can have is not kept: the work for it is work that is not used. So the run does that
work only for a prediction that the run can keep: at the end of the predictions (`Triggers._watch`,
`Triggers._settled`), or, for a prediction that reads nothing of the ways, at the start of the next
moment, where the run knows the time of that moment (`Triggers.begin`).

The programs:

- `timer`: a clock rings each hour, as in the family `events` (tools/bench/families.py): each ring
  sets the time of the next one and switches a lamp, which starts or stops a flow. The condition of
  the ring comes true at the next moment, so no prediction of it is kept.
- `stock`: a tank fills at 1 L/h, and an event empties it where it holds 2 L. The condition comes
  true at the next moment, so no prediction of it is kept.
- `clocks`: two clocks ring each 1 h and each 0.73 h. The ring of each clock is a moment before the
  next ring of the other: the prediction of the other holds there, and the run keeps it.

Each program runs on each method, and is the run that makes each prediction at each moment
(`as_before`) and the checked run (`failures.FAST_PATHS_CHECKED`), bit for bit.

A read of a round (`Triggers._read_once`) is the same. A later round of the moment takes a kept read
only where it reads the same condition again, and the run cannot know at the read whether a later
round comes. Before, each read made a key for a later round: the stamp of each name that it read
(`Run.stamps`). On `timer` no later round takes one (43 keys for 8 rings, on each method). Now a read
keeps what it read and the count of the stamps then (`Run.stamped`), and makes no key: a later round
that reads the same condition finds from these whether the read holds (`Triggers._holds_yet`). On
`clocks` a later round takes as many reads as before.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import replace

import pytest

from napkin.engine import failures, locate, run
from napkin.engine.timeline.triggers import Triggers
from napkin.model.compile import compile_text
from napkin.program.canonical import value_bytes
from napkin.program.config import METHODS
from tests.engine.test_kept_predictions import as_before

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}

# The work that a prediction does for the run that keeps it, by the function that does it.
KEYS = ('_consulted',)
LINE_BOUNDS = ('_line_read', '_entry_bound', '_apart_from_band')
WALK_BOUNDS = ('bound', 'apart', 'grow')


def clock(name, period):
    return f"""{name}:
    period: h = {period} h
    next: h = {period} h
    lamp: number = 0
    lit: h = 0 h in [0 h,] scale 10 h
    flow glow: SOURCE -> this.lit
        request = formula(1 if this.lamp == 1 else 0)
    ring = event():
        when t >= this.next:
            this.ring.start()
            reset when t < this.next
        after 0 h:
            this.next += this.period
            this.lamp = 1 - this.lamp
"""


def timer(n):
    """The clock that rings each hour, `n` times."""
    return f'scenario "A timer that rearms"\n    horizon {n + 0.5} h\n' + clock('clock', 1)


def stock(n):
    """The tank that empties where it holds 2 L, `n` times."""
    return f"""scenario "A stock that resets"
    horizon {2 * n + 1} h
tank:
    water: L = 0 L in [0 L,] scale 10 L
    flow fill: SOURCE -> this.water
        request = 1 L/h
    empty = event():
        when this.water >= 2 L:
            this.empty.start()
            reset when this.water < 2 L
        after 0 h:
            this.water = 0 L
"""


def clocks(n):
    """Two clocks, which ring each 1 h and each 0.73 h, up to `n` h."""
    return f'scenario "Two clocks"\n    horizon {n + 0.5} h\n' + clock('slow', 1) + clock('fast', 0.73)


PROGRAMS = {'timer': timer, 'stock': stock, 'clocks': clocks}


def made(name, method, n=8):
    case = compile_text(PROGRAMS[name](n), UNITS)
    return case.program, replace(case.configuration, method=method)


def work(program, configuration):
    """The work of the predictions of a run, by its kind: the moments (`Triggers.predict_all`), the
    searches (`Triggers._next`), what the run gives of a prediction (`Triggers._gated`), the
    predictions that the run keeps (`kept`: each once, by its condition and its origin), the keys and
    the bounds that the predictions make, and each check of the bound (`_due`) and of the keys
    (`_unchanged`). And the record."""
    found, kept = Counter(), set()
    with pytest.MonkeyPatch.context() as patch:

        def count(owner, name, kind):
            plain = getattr(owner, name)

            def counted(*args, **kwargs):
                found[kind] += 1
                return plain(*args, **kwargs)

            patch.setattr(owner, name, counted)

        for name in KEYS:
            count(Triggers, name, 'keys')
        for name in LINE_BOUNDS:
            count(Triggers, name, 'line bounds')
        for name in WALK_BOUNDS:
            count(locate._Search, name, 'walk bounds')
        for name, kind in (
            ('predict_all', 'moments'),
            ('_next', 'searches'),
            ('_gated', 'given'),
            ('_due', 'due'),
            ('_unchanged', 'unchanged'),
        ):
            count(Triggers, name, kind)
        keep = Triggers._kept_forecast

        def keeping(self, key, node):
            forecast = keep(self, key, node)
            if forecast is not None:
                kept.add((key, forecast.origin))
            return forecast

        patch.setattr(Triggers, '_kept_forecast', keeping)
        record = run(program, configuration)
    found['kept'] = len(kept)
    return found, record


def round_keys(program, configuration):
    """The keys of the reads of the rounds (`Triggers._read_once`): `built`, each read that takes the
    stamp of a name that it read (`Run.stamps`) for a later round, outside the check of that round
    (`Triggers._holds_yet`); and `used`, each read that a kept read answers, as the check finds that
    the kept read holds. And the record."""
    found, state = Counter(), {'reading': False, 'taken': False}
    read_once, holds_yet, conditions = Triggers._read_once, Triggers._holds_yet, Triggers.conditions

    class Stamps(dict):
        def get(self, name, default=None):
            if state['reading']:
                state['taken'] = True
            return super().get(name, default)

    def reading(self, key, node, close, read):
        outer = state['reading'], state['taken']
        state['reading'], state['taken'] = True, False
        try:
            return read_once(self, key, node, close, read)
        finally:
            found['built'] += state['taken']
            state['reading'], state['taken'] = outer

    def checking(self, kept):
        outer, state['reading'] = state['reading'], False
        try:
            holds = holds_yet(self, kept)
        finally:
            state['reading'] = outer
        found['used'] += holds
        return holds

    def stamping(self):
        if type(self.run.stamps) is dict:
            self.run.stamps = Stamps(self.run.stamps)
        return conditions(self)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Triggers, '_read_once', reading)
        patch.setattr(Triggers, '_holds_yet', checking)
        patch.setattr(Triggers, 'conditions', stamping)
        record = run(program, configuration)
    return found, record


def fires(record):
    return [entry.t for entry in record.trace if entry.kind == 'fire']


@pytest.mark.parametrize('method', METHODS)
@pytest.mark.parametrize('name', ['timer', 'stock'])
def test_a_prediction_that_the_next_moment_reaches_does_no_work_for_a_run_that_keeps_it(name, method):
    found, record = work(*made(name, method))
    assert record.failure is None and len(fires(record)) == 8
    assert found['moments'] >= 8 and found['kept'] == 0
    # No keys, no bound, no check of either: each is work that is not used.
    unused = {kind: found[kind] for kind in ('keys', 'line bounds', 'walk bounds', 'due', 'unchanged')}
    assert unused == dict.fromkeys(unused, 0)
    # Each search gives the run what it found one time.
    assert found['given'] == found['searches']


@pytest.mark.parametrize('method', METHODS)
def test_a_prediction_that_the_run_keeps_has_its_keys_and_its_bound(method):
    """Each prediction of `clocks` whose keys and bound the run makes is kept at the next moment, and
    each one that the run keeps has them: one comparison each, a line of the time whose root is exact,
    outside its band."""
    found, record = work(*made('clocks', method))
    assert record.failure is None and found['kept'] >= 8
    assert found['keys'] == found['kept']
    assert found['line bounds'] == 2 * found['kept']  # `_line_read` and `_entry_bound`
    assert found['walk bounds'] == 0


@pytest.mark.parametrize('method', METHODS)
def test_a_read_of_a_round_builds_no_key_that_no_later_round_uses(method):
    """On `timer` no later round of a moment takes a read of a round before it: the ring writes the
    time of the next one, which its condition read. A key that a read of a round builds for a later
    round is work that is not used, and no read builds one."""
    found, record = round_keys(*made('timer', method))
    assert record.failure is None and len(fires(record)) == 8
    assert found['built'] == found['used'] == 0


@pytest.mark.parametrize('method', METHODS)
def test_a_later_round_takes_each_read_that_holds(method):
    """On `clocks` the round after a ring of one clock takes the read of the other clock, which holds:
    a read keeps what it read without a key, and the check of the later round finds that it holds. A
    later round takes 19 reads, as it took with the keys (120 keys before, for those 19)."""
    found, record = round_keys(*made('clocks', method))
    assert record.failure is None
    assert found['used'] == 19 and found['built'] == 0


@pytest.mark.parametrize('method', METHODS)
@pytest.mark.parametrize('name', sorted(PROGRAMS))
def test_the_run_is_the_run_that_makes_each_prediction_again_and_the_checked_run(name, method, monkeypatch):
    program, configuration = made(name, method)
    straight = run(program, configuration)
    with monkeypatch.context() as patch:
        patch.setattr(failures, 'FAST_PATHS_CHECKED', True, raising=False)
        checked = run(program, configuration)
    with monkeypatch.context() as patch:
        as_before(patch)
        before = run(program, configuration)
    assert straight.failure is None
    assert value_bytes(checked) == value_bytes(straight)
    assert value_bytes(before) == value_bytes(straight)
