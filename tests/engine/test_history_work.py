"""Count history and validation work as the number of synthetic occurrences or samples doubles."""

import gc
from collections import Counter
from dataclasses import replace

import pytest

from napkin.engine import read, run
from napkin.engine.timeline import Run
from napkin.engine.timeline.collections import Members
from napkin.engine.timeline.plan import Plan, RunPlan
from napkin.engine.timeline.record import Reader, Recorder, key_of
from napkin.engine.uncertainty import Sample, _drawn
from napkin.model.compile import compile_text
from napkin.program.config import ConfigurationError, InputValue, Quantity

SIZES = (32, 64, 128)
SOURCE = """scenario "Occurrence history"
    horizon 130 h
yard:
    job = event(amount: L):
        after 1 h
    first = formula(this.job.occurrences.at(0 h).amount)
    latest = formula(this.job.occurrences.at(t).amount)
"""
UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}


@pytest.mark.parametrize('n', SIZES)
def test_an_early_key_does_not_read_every_later_start(n):
    model = compile_text(SOURCE, UNITS)
    plan = RunPlan(Plan.of(model.program, model.configuration))
    dynamic = next(d for d in plan.collections.values() if d.dynamic and d.op == 'at' and d.key is not None)
    values, starts = {}, []

    def read(name):
        if name.endswith('.started'):
            starts.append(name)
        return values[name]

    for i in range(n):
        # The first two starts tie at zero. The second wins even after many later starts.
        t = max(i - 1, 0)
        plan.occurrence('yard', 'job', i, (i,), t)
        values[f'yard.job#{i}.started'] = t
        values[f'yard.job#{i}.amount'] = i
        assert dynamic.value(read, plan.units, t, Members(plan.members(dynamic.source)), plan) == min(i, 1)
    assert len(starts) <= 2 * n, f'{len(starts)} start-time reads for {n} lookups'


@pytest.mark.parametrize('n', SIZES)
def test_members_reuses_points_already_present(n):
    model = compile_text(SOURCE, UNITS)
    plan = RunPlan(Plan.of(model.program, model.configuration))
    source = ('occurrences', 'yard', 'job')
    previous = ()
    rebuilt = 0
    for i in range(n):
        plan.occurrence('yard', 'job', i, (i,), i)
        members = plan.members(source)
        assert members[-1] == ('occurrence', f'yard.job#{i}')
        if previous and members[0] is not previous[0]:
            rebuilt += i
        previous = members
    assert rebuilt <= n, f'{rebuilt} previously present points rebuilt over {n} starts'


def test_unchanged_active_endpoint_members_reuse_their_points():
    source = """scenario "Endpoint membership"
    horizon 1 h
yard:
    stock: L = 20 L
    flow tap: this.stock -> SINK
        request = 1 L/h
    visit = event():
        flow extra: this.stock -> SINK
            request = 1 L/h
        after 1 h
"""
    model = compile_text(source, UNITS)
    plan = RunPlan(Plan.of(model.program, model.configuration))
    outlet = ('flows', 'yard.stock', 'outflow')
    first = plan.members(outlet)
    assert list(first) == [('flow', 'yard.tap')]
    rebuilt = sum(plan.members(outlet)[0] is not first[0] for _ in range(128))
    assert rebuilt <= 1, f'{rebuilt} rebuilds of the same unchanged endpoint'


def launches(source, n):
    """Two entries share time 0. A later one starts each hour."""
    stages = ''.join(f'        after 1 h:\n            this.job.start({i} L)\n' for i in range(2, n))
    source += '    launch = event():\n' + stages
    source += 'yard.job.start(0 L)\nyard.job.start(1 L)\nyard.launch.start()\n'
    return compile_text(source, UNITS)


@pytest.mark.parametrize('n', SIZES)
@pytest.mark.parametrize('case', ('plain', 'local', 'dynamic', 'selective', 'projected'))
def test_the_history_index_and_selection_visit_only_the_new_members(n, case, monkeypatch):
    source = SOURCE.split('    first')[0] if case in ('plain', 'local') else SOURCE
    if case in ('local', 'projected'):
        source = source.replace(
            '        after 1 h', '        double = formula(2 * amount)\n        after 1 h'
        )
    if case == 'projected':
        # An old formula used by a new projection need not read the changing collection.
        source = source.replace('    job =', '    multiplier = formula(2)\n    job =')
        source = source.replace('2 * amount', 'this.multiplier * amount').replace('.amount)', '.double)')
    model = launches(source, n)
    program, cfg = model.program, model.configuration
    if case in ('selective', 'projected'):
        keys = tuple(key_of(program, name) for name in ('yard.first', 'yard.latest'))
        cfg = replace(cfg, request=replace(cfg.request, keys=keys, everything=False))
    live = Run(Plan.of(program, cfg))
    work = Counter()

    class Values(dict):
        def __iter__(self):
            for name in super().__iter__():
                work['visits'] += 1
                yield name

        def __reversed__(self):
            for name in super().__reversed__():
                work['visits'] += 1
                yield name

    class Histories(dict):
        def __contains__(self, key):
            work['membership'] += 1
            return super().__contains__(key)

    live.plan.values = Values(live.plan.values)
    live.recorder._histories = Histories(live.recorder._histories)
    for owner, method in ((live.recorder, '_indexed'), (live.plan, 'project'), (live.plan, 'reads_ever')):
        original = getattr(owner, method)

        def counted(*args, original=original, method=method, **kwargs):
            work[method] += 1
            return original(*args, **kwargs)

        monkeypatch.setattr(owner, method, counted)
    record = live.run()
    assert record.failure is None, record.failure
    assert work['_indexed'] == 1
    assert max(work['visits'], work['membership'], work['reads_ever']) <= 4 * len(live.plan.values), work
    assert work['project'] <= 12 * n, work
    if n == SIZES[0]:
        # A cold rebuild at every change is slower but must give the identical record.
        oracle = Run(Plan.of(program, cfg))
        monkeypatch.setattr(oracle.recorder, '_growth', lambda: None)
        assert oracle.run() == record


def test_a_new_projection_cannot_read_itself_through_earlier_definitions():
    source = """scenario "Indirect cycle"
    horizon 3 h
yard:
    multiplier = formula(2 L)
    job = event(amount: L):
        double = formula(this.multiplier + amount)
        after 1 h
    latest = formula(this.job.occurrences.at(t).double)
    launch = event():
        after 0.5 h:
            this.multiplier = formula(this.latest)
        after 0.5 h:
            this.job.start(1 L)
yard.launch.start()
"""
    model = compile_text(source, UNITS)
    record = run(model.program, model.configuration)
    assert record.failure.t == 1 and record.failure.detail('kind') == 'reads_itself'


@pytest.mark.parametrize('n', SIZES)
def test_recorder_and_fresh_reader_visit_only_starts_they_need(n, monkeypatch):
    model = launches(SOURCE, n)
    program, cfg = model.program, model.configuration
    fields = ('yard.first', 'yard.latest')
    keys = tuple(key_of(program, name) for name in fields)
    cfg = replace(cfg, request=replace(cfg.request, keys=keys, everything=False))
    membership_reads = 0
    original = Plan.members_at

    def counted(plan, source, read, *args, **kwargs):
        def value(name):
            nonlocal membership_reads
            if name.endswith('.started'):
                membership_reads += 1
            return read(name)

        return original(plan, source, value, *args, **kwargs)

    monkeypatch.setattr(Plan, 'members_at', counted)
    record = run(program, cfg)
    assert record.failure is None, record.failure
    recording = membership_reads
    reader = Reader(record, program)
    stored_reads = 0
    stored = reader._stored

    def count_stored(value):
        nonlocal stored_reads
        if value.name.endswith('.started'):
            stored_reads += 1
        return stored(value)

    monkeypatch.setattr(reader, '_stored', count_stored)
    for i in reversed(range(n - 1)):
        assert [reader.at(name, i + 0.25) for name in fields] == [1, i + 1]
    counts = recording, membership_reads - recording, stored_reads
    assert max(counts) <= 12 * n, f'{counts} recorder, membership and stored start reads for {n} instances'


def test_a_new_collection_member_backfills_its_global_dependency_only_once(monkeypatch):
    source = """scenario "A late first observation"
    horizon 7 h
yard:
    level = 2
    triple = formula(3 * this.level)
    sample = event():
        observation = formula(this.triple + 1)
        after 1 h
    total = formula(sum(this.sample.occurrences.observation))
    bell = event():
        after 0 h
    schedule = event():
        after 1 h:
            this.level += 1
        after 2 h:
            this.sample.start()
        after 2 h:
            this.bell.start()
        after 1 h:
            this.bell.start()

yard.schedule.start()
"""
    model = compile_text(source, UNITS)
    program, cfg = model.program, model.configuration
    total = key_of(program, 'yard.total')
    cfg = replace(cfg, request=replace(cfg.request, keys=(total,), everything=False))
    scans = []
    original = Recorder.formula

    def counted(recorder, name, histories, end, *args, **kwargs):
        if name == 'yard.triple':
            scans.append((kwargs.get('start', 0.0), end))
        return original(recorder, name, histories, end, *args, **kwargs)

    monkeypatch.setattr(Recorder, 'formula', counted)
    record = run(program, cfg)
    assert record.failure is None, record.failure
    (total,) = read(record, program, ['yard.total'], [0, 1, 3, 7])
    assert list(total.values) == [0, 0, 10, 10]
    # The first sample needs the two earlier levels, which the record keeps; the reader works triple
    # out, and the recorder fits no formula that no source-to-sink rate reads.
    assert scans == []


def test_a_historical_read_bisects_the_definitions_without_copying_their_times(monkeypatch):
    source = """scenario "Many definitions"
    horizon 64 h
yard:
    amount = formula(0 L)
    change = event():
"""
    source += ''.join(f'        after 1 h:\n            this.amount = formula({i} L)\n' for i in range(1, 65))
    model = compile_text(source + 'yard.change.start()\n', UNITS)
    record = run(model.program, model.configuration)
    assert record.failure is None
    reader = Reader(record, model.program)
    probes = 0

    entries = reader.definitions['yard.amount']
    get = type(entries).__getitem__

    def counted(self, item):
        nonlocal probes
        assert not isinstance(item, slice)
        probes += 1
        return get(self, item)

    monkeypatch.setattr(type(entries), '__getitem__', counted)
    monkeypatch.setattr(type(entries), '__iter__', lambda self: (self[i] for i in range(len(self))))
    times = (63, 1.5, 0, 12, 48.75)
    assert [reader.at('yard.amount', t) for t in times] == [63, 1, 0, 12, 48]
    assert 0 < probes <= len(times) * (len(entries).bit_length() + 1)
    probes = 0
    assert [start for start, *_ in entries.intervals(62.5, 63)] == [62, 63]
    assert 0 < probes <= len(entries).bit_length() + 5


@pytest.mark.parametrize('n', SIZES)
def test_input_duplicate_detection_checks_each_key_a_bounded_number_of_times(n):
    comparisons = 0

    class Name(str):
        __hash__ = str.__hash__

        def __eq__(self, other):
            nonlocal comparisons
            comparisons += 1
            return super().__eq__(other)

    cfg = compile_text(SOURCE, UNITS).configuration
    inputs = tuple(InputValue('yard', Name(str(i)), Quantity(i)) for i in range(n))
    replace(cfg, inputs=inputs)
    with pytest.raises(
        ConfigurationError, match=r"an input is given twice: \('yard', '0'\), \('yard', '2'\)"
    ):
        replace(cfg, inputs=(*inputs, inputs[2], inputs[0], inputs[2]))
    assert comparisons <= 8 * n, f'{comparisons} name equality comparisons for {n} inputs'


@pytest.mark.parametrize('n', SIZES)
def test_draw_collection_does_not_copy_completed_prefixes(n):
    class FirstDraw(float):
        pass

    first = FirstDraw(0)
    copies = 0

    def samples():
        nonlocal copies
        previous = ()
        for i in range(n):
            draws = [('daily', 'yard', first if i == 0 else i), ('choice', 'yard', bool(i % 2))]
            if i != 2:
                draws.append(('missing', 'yard', i))
            draws += [('twice', 'yard', i)] * (2 if i == 1 else 1)
            yield Sample(i, (), tuple(draws), 0, None)
            # Observe the numeric series retaining the first draw between successive samples.
            # A new list of length k with the same first object copied its k-1 retained draws.
            lists = [
                s
                for s in gc.get_referrers(first)
                if isinstance(s, list) and len(s) == i + 1 and s[0] is first
            ]
            if lists and not any(series is old for series in lists for old in previous):
                copies += i
            previous = lists

    series = _drawn(samples())
    assert series == {('daily', 'yard'): list(range(n)), ('choice', 'yard'): [bool(i % 2) for i in range(n)]}
    assert copies <= n, f'{copies} prior draw entries copied across {n} samples'
