"""The pieces of a value from a record's reader (`record.Reader.history`): the record's own history of a
value that the reader reads from it; a fit of the reader's values for a value that it works out
(`Reader.evaluates`), cut at the corners of a min or a max and at each change of a yes/no. And the
values that a record lists (`Reader.keys`)."""

import pytest

from napkin.engine import read, run
from napkin.engine.timeline.record import Reader, key_of
from napkin.model.compile import compile_text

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
