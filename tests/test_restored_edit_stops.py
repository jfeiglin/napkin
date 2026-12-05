"""An edit belongs to the stop at which the session made it, and a session restored at a later stop, in
this process or from its file, keeps it and goes on as the session that made it."""

import pytest

from napkin.engine import read
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint
from napkin.session import Session

MODEL = """scenario "Saved edit stops"
    horizon 5 h
yard:
    input delay: h = 3 h
    total = 0
    work = event():
        after this.delay:
            this.total += 1
        after 4 h - this.delay:
            this.total += 1
yard.work.start()
"""


@pytest.fixture
def waiting():
    model = compile_text(MODEL, {'h': {'time': 1}})
    stops = [Breakpoint(f'yard.work.step[{i}]') for i in range(2)]
    session = Session(model.program, model.configuration, stops)
    assert session.advance().stop.t == 3
    session.edit('yard.total', 10)
    assert session.advance().stop.t == 4
    return model, session


def _restore(kind, model, session, tmp_path):
    if kind == 'memory':
        return Session.restored(model.program, session.checkpoint)
    if kind == 'saved':
        path = tmp_path / 'second.checkpoint'
        session.save(path)
        return Session.load(path, model.program)
    return session


@pytest.mark.smoke
@pytest.mark.parametrize('kind', ('original', 'memory', 'saved'))
def test_a_restored_session_keeps_the_edit_of_an_earlier_stop(waiting, tmp_path, kind):
    """Edited to 10 at its first stop (3 h), the total gains one there and one at 4 h: 12 at 5 h."""
    model, original = waiting
    session = _restore(kind, model, original, tmp_path)
    assert [(edit.hit, edit.value) for edit in session.checkpoint.edits] == [(1, 10.0)]
    assert session.checkpoint.stop == original.checkpoint.stop
    while session.advance() is not None:
        pass
    assert read(session.record, model.program, ['yard.total'], [5])[0].values == (12,)
