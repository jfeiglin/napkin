"""A lookup is a value read under the settings of the run, including at the edge of a band."""

import math
import random
from dataclasses import replace

import pytest

from napkin.core import expr
from napkin.core.comparisons import Binding
from napkin.core.units import UnitSystem
from napkin.engine import read, run
from napkin.engine.timeline.collections import Keys, at_or_below, band_entry, greatest, kept, key_sides, where
from napkin.model.compile import compile_text
from napkin.program.artifact import Artifact, loads
from tests.program.examples import UNITS


@pytest.mark.parametrize(('rtol', 'expected'), [(1e-9, 2), (1e-11, 1)])
def test_naming_a_collection_preserves_selection_under_the_run_settings(rtol, expected):
    model = compile_text(
        """scenario "Selection"
    horizon 1 h
Entry:
    input amount: L = 1 L
first: Entry
second: Entry
    amount = 2 L
all_rows = Entry.instances
direct = formula(Entry.instances.at(0.9999999995).amount)
alias = formula(all_rows.at(0.9999999995).amount)
filtered = formula(Entry.instances.where(true).at(0.9999999995).amount)
literal = formula(<second, first>.at(0.9999999995).amount)
""",
        UNITS,
    )
    cfg = model.configuration
    cfg = replace(cfg, numerics=replace(cfg.numerics, rtol=rtol))
    for program in (model.program, loads(Artifact(model.program).data()).program):
        record = run(program, cfg)
        assert record.failure is None
        paths = ['direct', 'alias', 'filtered', 'literal']
        assert [row.values for row in read(record, program, paths, [0, 1])] == [(expected, expected)] * 4


def test_a_distant_key_can_be_eligible_when_the_next_one_is_not():
    units = UnitSystem({})
    units.comparisons.named = lambda name: Binding(1, 1e10 if name == 'wide' else 1)
    names = ['first', 'middle', 'wide']
    keys = [0, 1, 2]
    side = key_sides(units, expr.const(0), 0, lambda i: expr.ref(names[i]), keys)
    assert side(None, 1) < 0 and side(None, 2) == 0
    assert Keys(keys).find(0, side) == 2


@pytest.mark.parametrize('at', [1e-9, math.nextafter(1e-9, math.inf), 1.5e-9, 1000.0])
def test_entry_is_the_first_nonnegative_time_in_band_with_bounded_work(at, monkeypatch):
    units = UnitSystem({})
    key, node = expr.ref('t'), expr.ref('at')
    gap_band = units.comparisons.gap_band
    calls = 0

    def counted(*args):
        nonlocal calls
        calls += 1
        assert calls <= 1100  # brackets halve to adjacent binary64 values even near zero
        return gap_band(*args)

    monkeypatch.setattr(units.comparisons, 'gap_band', counted)
    entry = band_entry(units, key, node, at)
    assert 0 <= entry <= at
    gap, band = gap_band(key, node, entry, at)
    assert gap >= -band
    if entry:
        gap, band = gap_band(key, node, math.nextafter(entry, -math.inf), at)
        assert gap < -band


@pytest.mark.parametrize('method', [None, 'family', 'lines'])
@pytest.mark.parametrize('guarded', [True, False])
def test_a_failed_column_does_not_leave_a_row_waiting_for_itself(method, guarded):
    request = 'this.picked / (1 h)'
    if guarded:
        request += ' if this.i >= 0 else 0 L/h'
    model = compile_text(
        f"""scenario "Missing member"
    horizon 1 h
Row:
    input i: number = 0
    input base: L = 1 L
    amount: L = 0 L
    picked = formula(Row.instances.at(this.i).base)
    flow fill: SOURCE -> this.amount
        request = formula({request})
one: Row
two: Row
    i = -1
""",
        UNITS,
    )
    record = run(model.program, replace(model.configuration, method=method))
    if guarded:
        assert record.failure is None
        assert [row.values for row in read(record, model.program, ['one.amount', 'two.amount'], [1])] == [
            (1,),
            (0,),
        ]
    else:
        assert record.failure.detail('kind') == 'evaluation'


@pytest.mark.parametrize(('rtol', 'expected'), [(1e-9, (True, 5)), (1e-11, (False, 4))])
def test_a_constant_key_can_name_a_whole_member_in_an_expression(rtol, expected):
    model = compile_text(
        """scenario "Whole member"
    horizon 1 h
Entry:
    input amount: L = 1 L
first: Entry
second: Entry
    amount = 2 L
third: Entry
    amount = 3 L
same = formula(Entry.instances.at(0.9999999995) == second)
total = formula(sum(<Entry.instances.at(1 - 0.0000000005), third>.amount))
""",
        UNITS,
    )
    cfg = model.configuration
    record = run(model.program, replace(cfg, numerics=replace(cfg.numerics, rtol=rtol)))
    assert record.failure is None
    assert tuple(row.values[0] for row in read(record, model.program, ['same', 'total'], [0])) == expected


@pytest.mark.parametrize('source', ['Entry.instances', 'rows', '<first, second>'])
def test_the_configured_key_decides_whether_a_read_cycles(source):
    model = compile_text(
        f"""scenario "Dependency at a key"
    horizon 1 h
Entry:
    total = formula(1)
first: Entry
    total = formula({source}.at(0.9999999995).total)
second: Entry
rows = Entry.instances
""",
        UNITS,
    )
    cfg = model.configuration
    result = run(model.program, cfg)
    assert result.failure is None
    assert read(result, model.program, ['first.total'], [0])[0].values == (1,)
    tighter = replace(cfg, numerics=replace(cfg.numerics, rtol=1e-11))
    assert run(model.program, tighter).failure.detail('kind') == 'reads_itself'


@pytest.mark.parametrize('rtol, amount, jobs', [(1e-9, 2, 1), (1e-11, 1, 0)])
def test_a_keyed_owner_keeps_its_stores_events_and_collections(rtol, amount, jobs):
    model = compile_text(
        """scenario "Selected owner"
    horizon 1 h
Entry:
    amount: L = 1 L
    others = Entry.instances
    job = event():
        after 2 h
    flow drip: SOURCE -> this.amount
        request = 0 L/h
first: Entry
second: Entry
    amount = 2 L
rows = Entry.instances
age = formula(elapsed(rows.at(0.9999999995).amount))
active = formula(count(Entry.instances.at(0.9999999995).job.occurrences))
nested = formula(Entry.instances.at(0).others.at(0.9999999995).amount)
total = formula(sum(Entry.instances.at(0).others.amount))
matching = formula(count(second.amount.inflow.flows.where(sink == rows.at(0.9999999995).amount)))
second.job.start()
""",
        UNITS,
    )
    cfg = model.configuration
    record = run(model.program, replace(cfg, numerics=replace(cfg.numerics, rtol=rtol)))
    assert record.failure is None
    rows = read(record, model.program, ['age', 'active', 'nested', 'total', 'matching'], [1])
    assert [row.values[0] for row in rows] == [1, jobs, amount, 3, jobs]


@pytest.mark.parametrize(
    'keyed',
    [
        'Entry.instances.at(-1) == first',
        'sum(<Entry.instances.at(-1)>.amount) > 0',
        'Entry.instances.at(-1).amount > 0',
    ],
)
@pytest.mark.parametrize('take', [True, False])
def test_missing_owners_only_fail_when_the_read_is_evaluated(keyed, take):
    model = compile_text(
        f"""scenario "Missing owner"
    horizon 1 h
Entry:
    amount: number = 1
first: Entry
input take: bool = {str(take).lower()}
assert ({keyed} if take else true)
""",
        UNITS,
    )
    record = run(model.program, model.configuration)
    if take:
        assert record.failure.detail('kind') == 'evaluation'
    else:
        assert record.failure is None


@pytest.mark.parametrize('seed', range(20))
def test_the_two_forms_of_the_selection_rule_agree(seed):
    """`greatest` with numeric comparisons selects what `Keys` and `at_or_below` select: the greatest key at
    or below x, of equal keys the later; nothing below the first key."""
    draw = random.Random(seed)
    keys = [draw.choice([0.0, 1.0, 1.5, 2.0, 2.0, 3.0]) for _ in range(draw.randint(0, 8))]
    index = Keys(keys)
    for x in (-1.0, 0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 4.0):
        expected = index.find(x)
        found = greatest(
            range(len(keys)),
            lambda k, x=x: keys[k] <= x,
            lambda a, b: (keys[a] > keys[b]) - (keys[a] < keys[b]),
        )
        assert found == expected
        order = sorted(range(len(keys)), key=lambda k: keys[k])  # stable: equal keys in their order
        place = at_or_below([keys[k] for k in order], x)
        assert (order[place] if place >= 0 else None) == expected


def test_a_where_keeps_each_entry_whose_test_holds_and_each_with_none():
    tests = (None, 'yes', 'no', None, 'yes')
    assert list(where(enumerate(tests), lambda _, test: test == 'yes')) == [0, 1, 3, 4]
    holds = {'yes': True, 'no': False}
    assert kept((), holds.__getitem__, None) == []
