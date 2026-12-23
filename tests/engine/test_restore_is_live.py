"""A run of a small random program (`tests/engine/random_programs.py`) that stops at some of its stages, is
saved and is loaded again goes on as the live run, byte for byte: on the engine's own choice of methods and on
each method.

A live session (`napkin/session.py`) runs to its end and saves each stop. From a file, a loaded session goes on
to the next stop or to the end: it gives the checkpoint or the record of the live session. The record of the
live session is that of the run without a stop. The same holds after an edit at the first stop: for a session
that was edited and then saved, and for one that was loaded and then edited.

`test_checkpoints.py` has a scenario of each kind of state, and the resumption in a fresh process.

`SMALL` has a small program of each of two stops.
"""

from __future__ import annotations

import random
from dataclasses import replace
from functools import cache

import pytest

from napkin.engine import run
from napkin.engine.timeline import dumps
from napkin.model.compile import compile_text
from napkin.program.canonical import value_bytes
from napkin.program.checkpoint import Breakpoint, Checkpoint
from napkin.program.config import METHODS
from napkin.session import Session
from tests.engine.differential import methods, name_of
from tests.engine.random_programs import UNITS, random_program
from tests.engine.resume_parity import first_difference

PROGRAMS = 6  # with stops, for each method; twice as many for the engine's own choice
LAST_SEED = 300

PLANT = """scenario "c"
    horizon 1 h
plant:
    a: L = 5 L in [0 L,]
    flow f: this.a -> SINK
        request = 1 L/h
    tick = event():
"""
# {the stop: (the program, how many stops come before it)}
SMALL = {
    'at the horizon, where a timer of a trigger ends': (
        f"""{PLANT}        when t >= 0 h:
            this.tick.start()
            reset after 1 h
        after 0 h:
            this.a = 2 L
""",
        1,
    ),
    'before a stage that gives a constant setting a formula': (
        f"""{PLANT}        after 0.5 h:
            this.f.request = formula(2 L/h)
plant.tick.start()
""",
        0,
    ),
}


def data(found):
    """The bytes of a checkpoint or of a record."""
    return dumps(found) if isinstance(found, Checkpoint) else value_bytes(found)


def same(expected, found, where):
    """Two checkpoints or two records have the same bytes: else the message names the first difference."""
    if data(expected) != data(found):
        raise AssertionError(f'{where}: {first_difference(expected, found) or "equal values, other bytes"}')


def advanced(session):
    """What a session gives as it goes on: its next checkpoint, or its record."""
    return session.advance() or session.record


@cache
def case(seed):
    """The random program of a seed, and the methods that hold it (none for one without a stage)."""
    drawn = random_program(seed)
    return drawn, methods(drawn.program, drawn.configuration) if drawn.breaks else ()


def check(seed, method, folder):
    """The rules of the module on one program. Gives the number of its stops."""
    drawn, _ = case(seed)
    program, configuration = drawn.program, replace(drawn.configuration, method=method)
    rng, file = random.Random(seed), folder / 'checkpoint'
    places = [Breakpoint(at) for at in rng.sample(drawn.breaks, min(2, len(drawn.breaks)))]
    where = f'seed {seed} on {name_of(method)}, with stops at {[place.at for place in places]}\n{drawn.text}'

    def saved(session):
        session.save(file)
        return file.read_bytes()

    def loaded(kept):
        file.write_bytes(kept)
        return Session.load(file, program)

    live, given, files = Session(program, configuration, places), [], []
    given.append(advanced(live))
    while live.record is None:
        files.append(saved(live))
        given.append(advanced(live))
    same(run(program, configuration), live.record, f'{where}\nthe record of the run with stops')
    if not files:
        return 0
    for k in sorted({0, len(files) - 1}):
        same(given[k + 1], advanced(loaded(files[k])), f'{where}\nfrom stop {k}')
    (path, value), edited = rng.choice(drawn.edits), Session(program, configuration, places)
    edited.advance()
    edited.edit(path, value)
    kept, expected = saved(edited), advanced(edited)
    same(expected, advanced(loaded(kept)), f'{where}\n{path} = {value}, then a save')
    late = loaded(files[0])
    late.edit(path, value)
    same(expected, advanced(late), f'{where}\n{path} = {value} after the load')
    return len(files)


@pytest.mark.parametrize('method', [None, *METHODS], ids=name_of)
def test_a_loaded_run_goes_on_as_the_live_run(method, tmp_path):
    wanted, stopped, stops = PROGRAMS * (2 if method is None else 1), 0, 0
    for seed in range(LAST_SEED):
        if method in case(seed)[1]:
            found = check(seed, method, tmp_path)
            stopped, stops = stopped + (found > 0), stops + found
        if stopped == wanted:
            break
    print(f'{stopped} programs with {stops} stops, to seed {seed}')
    assert stopped == wanted


@pytest.mark.parametrize('name', SMALL)
def test_a_run_from_this_stop_goes_on_as_the_live_run(name):
    text, before = SMALL[name]
    model = compile_text(text, UNITS)
    for method in methods(model.program, model.configuration):
        configuration = replace(model.configuration, method=method)
        live = Session(model.program, configuration, [Breakpoint('plant.tick.step[0]')])
        for _ in range(before + 1):
            stop = live.advance()
        loaded = Session.restored(model.program, stop)
        same(advanced(live), advanced(loaded), name_of(method))
