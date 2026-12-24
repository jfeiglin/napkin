"""The pieces of a value from a record's reader (`record.Reader.history`): the record's own history of a
value that the reader reads from it; a fit of the reader's values for a value that it works out
(`Reader.evaluates`), cut at the corners of a min or a max and at each change of a yes/no. And the
values that a record lists (`Reader.keys`)."""

import pickle
from dataclasses import replace

import pytest

from napkin.engine import (
    Lag,
    LiveRun,
    Reader,
    dumps,
    key_of,
    loads,
    named,
    read,
    report,
    resume,
    run,
    stock_ledgers,
)
from napkin.engine.failures import NoValue
from napkin.engine.timeline import Plan, Run
from napkin.engine.timeline.record import _Cursor
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint, Checkpoint
from napkin.program.record import Curve, History, Key, Piece
from tests.engine.lag_bend_cases import bend_model

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}

SOURCE = """scenario "Curves on demand"
    horizon 1 h
yard:
    x: L = 0 L
    flow fill: SOURCE -> this.x
        request = 1 L/h
    peak = formula(max(0 L, 1 L - ((t - 0.52 h) / (0.001 h)) ** 2 * (1 L)))
    capped = formula(min(this.x, 0.3 L))
    full = formula(this.x > 0.5 L)
"""


def test_a_fit_input_selects_the_last_posting_even_when_samples_reverse_direction():
    pieces = (
        Piece(1, 2, rate=4),
        Piece(2, 6, rate=4),
        Piece(2, 7),
        Piece(3, 8, curve=Curve(1, (8, 1))),
    )
    cursor = _Cursor(History(Key('yard', ('x',)), pieces))
    for t, value, held in [(2, 7, True), (3.5, 9, False), (1.5, 4, False), (2.5, 7, True)]:
        assert cursor.holds(t) is held
        assert cursor.read(t) == value
    assert not cursor.holds(0)
    with pytest.raises(NoValue):
        cursor.read(0)
    assert cursor.read(2) == 7


@pytest.fixture(scope='module')
def ran():
    model = compile_text(SOURCE, UNITS)
    record = run(model.program, model.configuration)
    assert record.failure is None
    return model.program, record


def test_the_curve_of_a_value_that_the_reader_works_out_gives_what_read_gives(ran):
    program, record = ran
    reader = Reader(record, program)
    times = [k / 400 for k in range(400)]
    for path in ('yard.peak', 'yard.capped', 'yard.full'):
        history = reader.history(key_of(program, path))
        (reading,) = read(record, program, [path], times)
        assert [history.at(t) for t in times] == pytest.approx(list(reading.values), abs=1e-9), path


@pytest.mark.parametrize('selective', (False, True))
def test_a_lag_of_an_alias_keeps_the_bends_of_its_private_dependency(selective):
    model = compile_text(bend_model(0)[0] + '    seen = formula(this.credit)\n', UNITS)
    program, cfg = model.program, model.configuration
    key = key_of(program, 'yard.seen')
    paths = ['yard.seen']
    if selective:
        cfg = replace(cfg, request=replace(cfg.request, everything=False, keys=(key,)))
    else:
        paths.append('yard.credit')
    record = run(program, cfg)
    assert record.failure is None
    assert Reader.of(record, program).history(key).at(0.52) == pytest.approx(0.53)
    delayed = report(record, program, cfg, paths, [1], {p: Lag(0, 1) for p in paths})
    for reading in delayed.values:
        assert reading.values == pytest.approx((0.5001,), abs=1e-9)


def test_a_capture_between_same_time_writes_keeps_the_first_writer_after_restore():
    model = compile_text(
        """scenario "Two writes in one moment"
    horizon 3 h
plant:
    chosen = formula(0 L)
    sample = event():
        saved = formula(this.chosen)
        after 0 h
    writer = event():
        after 1 h:
            this.chosen = formula(2 L)
            this.sample.start()
        after 0 h
        after 0 h:
            this.chosen = formula(1 L)
plant.writer.start()
""",
        UNITS,
    )
    plan = Plan.of(model.program, model.configuration)
    live = Run(plan, (Breakpoint('plant.writer.step[2]'),))
    stop = live.run()
    assert isinstance(stop, Checkpoint)
    for machine in (live, Run.restored(plan, loads(dumps(stop)))):
        result = machine.resume()
        assert result.failure is None
        path = 'plant.chosen'
        history = Reader.of(result, model.program).history(key_of(model.program, path))
        assert [history.at(t) for t in (0.5, 1, 2)] == [0, 1, 1]
        spans = machine.plan.defined[path].intervals(0, 2)
        assert [at for at, *_ in spans] == [0, 1]
        paths = ['plant.sample#0.saved', path]
        rows = report(result, model.program, model.configuration, paths, [1]).values
        for row, amount, stage in zip(rows, (2, 1), (0, 2), strict=True):
            assert row.values == (amount,)
            assert any(p.origin == f'plant.writer.step[{stage}]' and p.exercised for p in row.trail)


def test_a_fit_follows_the_definition_active_on_each_interval():
    source = bend_model(0)[0].replace(
        '    credit = ',
        '    credit = formula(this.x)\n    controls = event():\n        after 0.25 h:\n            this.credit = ',
    )
    model = compile_text(source + '    seen = formula(this.credit)\nyard.controls.start()\n', UNITS)
    program, cfg = model.program, model.configuration
    record = run(program, cfg)
    assert record.failure is None
    history = Reader.of(record, program).history(key_of(program, 'yard.seen'))
    assert [history.at(t) for t in (0.1, 0.515, 0.52, 0.525)] == pytest.approx((0.1, 0.52, 0.53, 0.53))


RATE_REPLAY = """scenario "Rate replay"
    horizon 1001 h
Table:
    input hour: h = 0 h
    input pace: L/h = 1 L/h
first: Table
second: Table
    hour = 1000 h
    pace = 8 L/h
yard:
    water: L = 0 L
    seen: L/h = 0 L/h
    pace = formula(Table.instances.by(hour).at(t).pace)
    flow pipe: SOURCE -> this.water
        request = 1 L/h
    controls = event():
        after 1 h:
            this.pipe.request = formula(this.pace)
        after 998.9999995 h:
            this.seen = this.pipe.request
yard.controls.start()
"""


@pytest.mark.parametrize('selective', (False, True))
@pytest.mark.parametrize('alias', (False, True))
def test_a_redefined_rate_keeps_its_exact_key_when_read_back_inside_the_time_band(selective, alias):
    source = RATE_REPLAY
    if alias:
        source = source.replace('    flow pipe:', '    relay = formula(1 L/h)\n    flow pipe:')
        source = source.replace('request = 1 L/h', 'request = formula(this.relay)')
        source = source.replace('this.pipe.request = formula(this.pace)', 'this.relay = formula(this.pace)')
    model = compile_text(source, UNITS)
    program, cfg = model.program, model.configuration
    paths = ['yard.seen', 'yard.pipe.actual_rate', 'yard.pipe.request', 'yard.pace']
    if selective:
        keys = tuple(key_of(program, path) for path in paths)
        cfg = replace(cfg, request=replace(cfg.request, everything=False, keys=keys))
    machine = LiveRun(program, cfg, (Breakpoint('yard.controls.step[1]'),))
    stop = machine.run()
    assert isinstance(stop, Checkpoint)
    restored = resume(program, loads(dumps(stop)))
    for record in (run(program, cfg), machine.resume(), restored):
        assert record.failure is None
        # The same query times apply to every row, even for a single-pass iterator.
        times = iter([1000, 999.9999995, 0, 999.9999995])
        seen, actual, request, pace = read(record, program, paths, times)
        assert seen.values == (1, 1, 0, 1)
        assert actual.values == request.values == (8, 1, 1, 1)
        assert pace.values == (8, 8, 1, 8)


def test_the_curve_is_cut_at_a_corner_and_a_yes_no_at_its_change(ran):
    program, record = ran
    reader = Reader(record, program)
    peak = [float(piece.t) for piece in reader.history(key_of(program, 'yard.peak')).pieces]
    assert any(abs(t - 0.519) < 1e-6 for t in peak) and any(abs(t - 0.521) < 1e-6 for t in peak)
    capped = reader.history(key_of(program, 'yard.capped')).pieces
    # A piece at the record's end holds its value there, as a record's history does.
    assert [float(piece.t) for piece in capped] == pytest.approx([0, 0.3, 1], abs=1e-6)
    full = reader.history(key_of(program, 'yard.full')).pieces
    assert [(float(piece.t), piece.value) for piece in full] == [
        (0.0, False),
        (pytest.approx(0.5, abs=1e-6), True),
    ]


def test_a_value_that_the_reader_reads_from_the_record_comes_from_the_record(ran):
    program, record = ran
    key = key_of(program, 'yard.x')
    assert Reader(record, program).history(key) is record.history(key)


def test_the_keys_are_the_values_that_the_record_keeps_and_those_that_its_reader_works_out(ran):
    program, record = ran
    reader = Reader(record, program)
    keys = reader.keys()
    stored = {history.key for history in record.histories if record.manifest.names(history.key)}
    assert keys == sorted(keys, key=lambda key: (key.owner, key.steps)) and stored <= set(keys)
    worked_out = set(keys) - stored
    assert all(reader.evaluates(str(key)) for key in worked_out)
    assert {key_of(program, path) for path in ('yard.peak', 'yard.capped', 'yard.full')} <= worked_out


@pytest.fixture
def plans(monkeypatch):
    """The configurations of the plans that are made while a test runs (`Plan.of`)."""
    made, of = [], Plan.of
    monkeypatch.setattr(
        Plan, 'of', lambda program, configuration: made.append(configuration) or of(program, configuration)
    )
    return made


def test_a_record_has_one_reader_with_one_plan_which_every_read_shares(plans):
    """The first read of a record makes its reader (`Reader.of`), and its plan; a later read, a fit of a
    value that the reader works out and the ledgers of its stocks make no other. The samples of a fit
    enter neither the reader's memory nor its evidence."""
    model = compile_text(SOURCE, UNITS)
    program, record = model.program, run(model.program, model.configuration)
    del plans[:]
    (capped,) = read(record, program, ['yard.capped'], [0.5])
    reader = Reader.of(record, program)
    assert len(plans) == 1 and capped.values == pytest.approx((0.3,))
    (peak,) = read(record, program, ['yard.peak'], [0.25])
    assert Reader.of(record, program) is reader and peak.values == (0.0,)
    found, evidence = dict(reader.found), dict(reader.read)
    assert len(reader.history(key_of(program, 'yard.peak')).pieces) > 2
    list(stock_ledgers(program, record))
    assert len(plans) == 1 and (reader.found, reader.read) == (found, evidence)
    # A record goes through pickle as its fields: its reader is made again where a read needs it.
    copied = pickle.loads(pickle.dumps(record))
    assert copied == record and '_reader' not in vars(copied)


def test_named_checks_the_keys_of_a_program_against_one_plan(plans):
    model = compile_text(SOURCE, UNITS)
    del plans[:]
    assert named(model.program, key_of(model.program, 'yard.x')) == ('L', 1.0)
    assert named(model.program, key_of(model.program, 'yard.peak')) == ('L', 1.0)
    assert len(plans) == 1


def test_out_of_order_reads_round_an_exact_sum_under_the_definition_at_each_time():
    source = """scenario "Exact sums"
    horizon 2 h
yard:
    amount = formula(1 L)
    seen = formula((this.amount + 10000000000000000 L) - 10000000000000000 L)
    change = event():
        after 1 h:
            this.amount = formula(3 L)
yard.change.start()
"""
    model = compile_text(source, UNITS)
    record = run(model.program, model.configuration)
    assert record.failure is None
    reader = Reader(record, model.program)
    assert [reader.at('yard.seen', t) for t in (1.5, 0.25, 1, 0, 2)] == [3, 1, 3, 1, 3]
