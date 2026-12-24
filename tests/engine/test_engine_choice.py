"""The choice of the engine for tests, `NAPKIN_ENGINE` (`napkin/engine/__init__.py`, "The choice of the
engine"). Every way to run a model takes the engine that the variable names, also in the processes of a
study. A stored run and a checkpoint name their engine. These tests go with the variable.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from napkin import engine, store
from napkin.engine import digest, engine_digest
from napkin.model.compile import compile_text
from tests.program.examples import UNITS

ROOT = Path(__file__).resolve().parents[2]
# What each way to run a model must ask of the engine, at least (`choice_cases._ways`).
ASKED = {
    'run': {'run', 'read'},
    'resume': {'run', 'dumps', 'loads', 'resume'},
    'report': {'run', 'report'},
    'store': {'run'},
    'session': {'LiveRun.run', 'LiveRun.edit', 'LiveRun.resume', 'dumps', 'loads', 'read'},
    'study': {'run'},
    'monte carlo': {'run', 'report', 'read'},
    'spread in processes': {'run', 'report', 'read'},
    'equilibria': {'Field.__init__', 'Field.rates'},
    'sensitivity': {'ranges', 'run', 'read'},
    'threshold': {'run', 'read'},
    'methods': {'methods_for'},
    'napkin run': {'run', 'report', 'Reader.keys'},
    'napkin run --json': {'run', 'report'},
    'napkin sample': {'run', 'report', 'read'},
    'napkin play': {'LiveRun.run', 'LiveRun.resume', 'report'},
}


def python(*args, **variables):
    environment = {**os.environ, 'PYTHONPATH': str(ROOT), 'NAPKIN_STORE': 'off', **variables}
    return subprocess.run(
        [sys.executable, '-B', *args],
        env=environment,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )


def test_every_way_to_run_a_model_takes_the_chosen_engine(tmp_path):
    log = tmp_path / 'log'
    found = python(
        str(ROOT / 'tests/engine/choice_cases.py'), str(tmp_path), NAPKIN_ENGINE='echo', CHOICE_LOG=str(log)
    )
    assert found.returncode == 0, found.stderr
    asked, processes, way = {}, {}, None
    for line in log.read_text().splitlines():
        process, _, name = line.partition(' ')
        if name.startswith('== '):
            way, first = name[3:], process
            asked[way], processes[way] = set(), set()
        else:
            asked[way].add(name)
            processes[way].add(process != first)
    assert set(asked) == set(ASKED)
    assert {way: names - asked[way] for way, names in ASKED.items() if names - asked[way]} == {}
    # The samples of a pool run in its processes, and the central run in this one.
    assert {way for way, places in processes.items() if True in places} == {
        'spread in processes',
        'napkin sample',
    }


def test_a_name_of_no_engine_is_refused_by_name():
    found = python('-c', 'import napkin; napkin.run', NAPKIN_ENGINE='other')
    assert found.returncode != 0
    assert "NAPKIN_ENGINE names no engine: 'other'. The engines are timeline" in found.stderr


def test_the_default_engine_is_the_timeline_and_its_name_changes_nothing():
    text = 'from napkin.engine import chosen, engine_digest, run; print(chosen(), engine_digest(), run.__module__)'
    plain, named = python('-c', text, NAPKIN_ENGINE=''), python('-c', text, NAPKIN_ENGINE='timeline')
    assert plain.stdout == named.stdout != ''
    assert plain.stdout.split()[::2] == ['timeline', 'napkin.engine.timeline']


@pytest.fixture
def echo(monkeypatch):
    """The process with another engine chosen, which gives no name."""
    monkeypatch.setitem(engine.ENGINES, 'echo', {})
    monkeypatch.setenv('NAPKIN_ENGINE', 'echo')
    engine.chosen.cache_clear()
    yield
    engine.chosen.cache_clear()


def test_an_engine_that_does_not_give_a_name_says_so(echo):
    with pytest.raises(NotImplementedError, match="the engine 'echo' gives no 'run'"):
        engine._EXPORTS['run']('run')


def test_a_stored_run_and_a_checkpoint_name_their_engine(request):
    """The key of the store and the engine of a checkpoint are made of `engine_digest`, which is the digest
    of the code for the default engine and another one for each other engine."""
    model = compile_text('scenario "One value"\n    horizon 1 h\nx = 1\n', UNITS)
    plain = engine_digest()
    assert plain == digest.digest_of(digest.files(), digest.PACKAGE)
    key = store.key(model.program, model.configuration)
    request.getfixturevalue('echo')
    assert engine_digest() != plain
    assert store.key(model.program, model.configuration) != key
