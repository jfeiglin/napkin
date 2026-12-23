"""Recording and reporting share the decisions about a piece and its defining write."""

from unittest.mock import patch

import pytest

from napkin.engine.report import report
from napkin.engine.timeline import Plan, Run
from napkin.engine.timeline import record as recording
from napkin.engine.timeline.record import Reader, key_of, recorded_piece
from napkin.model.compile import compile_text
from napkin.program.record import Entry, History, Key, Piece

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}


def test_the_recorder_and_reader_split_the_same_fit_but_keep_their_tolerance_origins():
    model = compile_text(
        """scenario "A rate that turns at half an hour"
    horizon 1 h
yard:
    pace = formula(max(10 L/h - 10 L/h * t / (1 h), 10 L/h * t / (1 h)))
    active = formula(t >= 0.4 h)
""",
        UNITS,
    )
    machine = Run(Plan.of(model.program, model.configuration))
    reader = Reader.of(machine.run(), model.program)
    with (
        patch.object(recording, '_formula_fit', wraps=recording._formula_fit) as fits,
        patch.object(recording, '_numbers', wraps=recording._numbers) as numbers,
    ):
        for path in ('yard.pace', 'yard.active'):
            rows = machine.recorder.formula(path, {}, 1.0)
            pieces = reader.history(key_of(model.program, path)).pieces
            expected = tuple(recorded_piece(*row) for row in rows)
            if path == 'yard.pace':
                assert [p.t for p in expected] == pytest.approx([0, 0.5])
                expected += (Piece(1, 10),)  # The reader also closes the moving history.
            assert pieces == expected
    assert fits.call_count == 4
    factor = model.configuration.numerics.atol_factor
    assert [call.args[5][0] / factor for call in numbers.call_args_list] == pytest.approx([10, 10, 10, 5])


def test_each_held_opening_and_its_value_need_only_one_search():
    model = compile_text(
        'scenario "Held"\n    horizon 128 h\nyard:\n    x = 1\n    twice = formula(this.x * 2)\n',
        UNITS,
    )
    machine = Run(Plan.of(model.program, model.configuration))
    machine.run()
    pieces = tuple(Piece(i, float(i)) for i in range(128))
    source = History(Key('yard', ('x',)), pieces)
    with patch.object(recording, 'bisect_right', wraps=recording.bisect_right) as searches:
        rows = machine.recorder.formula('yard.twice', {'yard.x': source}, 128.0)
    assert rows == [(i, 2 * i, 0.0) for i in range(128)]
    # One search for the end of the window and one per piece.
    assert sum(call.args[0] is pieces for call in searches.call_args_list) <= len(pieces) + 1


def test_report_evidence_reuses_the_reader_index_of_writers(monkeypatch):
    model = compile_text(
        """scenario "One definition"
    horizon 2 h
yard:
    x = formula(1 L)
    write = event():
        after 1 h:
            this.x = formula(2 L)
yard.write.start()
""",
        UNITS,
    )
    machine = Run(Plan.of(model.program, model.configuration))
    record = machine.run()
    reader = Reader.of(record, model.program)
    assert reader.at('yard.x', 1) == 2
    detail = Entry.detail

    def checked(entry, name):
        assert name != 'defines'
        return detail(entry, name)

    monkeypatch.setattr(Entry, 'detail', checked)
    with patch.object(reader, '_binding', wraps=reader._binding) as lookup:
        (row,) = report(record, model.program, model.configuration, ['yard.x'], [1]).values
    lookup.assert_any_call('yard.x', 1)
    assert any(part.origin == 'yard.write.step[0]' and part.exercised for part in row.trail)
