"""A checkpoint has the bytes of its stop, whatever the process that writes it.

The file of a checkpoint holds the saved state of the run in canonical bytes (docs/engine/README.md):
two processes that run one program to one stop write the same file. Python gives a set of names
another order in each process (the seed of the hash of its strings, `PYTHONHASHSEED`). So no part of
the saved state takes its order from a set.

Each case runs to each of its stops in fresh processes, one for each seed, and the test compares the
bytes of the files. The cases are those of the checkpoint tests (one for each method of the timeline,
`tests/engine/test_checkpoints.py`) and one in which several stocks meet their bounds in the moment of
a stop: the run keeps the level of each stock that it put on a bound there.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from napkin.engine.timeline import Plan, Run, dumps
from napkin.engine.timeline.plan import FAMILY
from napkin.program.build import SINK, Builder, after, event, flow, named, q, start, this, value
from napkin.program.checkpoint import Breakpoint
from napkin.program.config import Configuration, Request
from tests.engine.test_checkpoints import SCENARIOS, UNITS, Case, in_one_process

ROOT = Path(__file__).resolve().parents[2]
SEEDS = ('0', '1', '2', '3')
TANKS = ('north', 'south', 'east', 'west', 'a', 'b', 'c', 'd')
# A fresh process: it runs the case that it is given to each of its stops, and prints the bytes of
# the file of each checkpoint.
WRITER = """
import sys
from tests.engine.test_checkpoint_bytes import written
print('\\n'.join(written(sys.argv[1])))
"""


def together():
    """Eight tanks of 2 L that drain at 1 L/h: each is empty at 2 h, the moment at which the first
    stage of an event stops the run. The second stage stops it at 3 h."""
    b = Builder(UNITS)
    tank = b.template(
        'Tank',
        value('water', 'L', q(2, 'L'), lower=0),
        flow('drain', this.water, SINK, request=q(1, 'L/h')),
    )
    b.table('tanks', tank, [{'id': name} for name in TANKS])
    b.entity('reader', event('pause', after(q(2, 'h')), after(q(1, 'h'))))
    b.setup(start(named('reader').pause))
    stops = (Breakpoint('reader.pause.step[0]'), Breakpoint('reader.pause.step[1]'))
    return Case(b.finish(), Configuration(Request(4)), stops, frozenset({FAMILY}))


CASES = {**SCENARIOS, together.__name__: together}


def written(name):
    """The bytes of the file of each checkpoint of the case `name`, as text."""
    stops, _, made = in_one_process(CASES[name]())
    assert stops
    assert {connected.way for connected, _ in made.ways.sets.values()} == CASES[name]().ways
    return [dumps(stop).hex() for stop in stops]


def in_a_process_of_seed(name, seed):
    environment = {**os.environ, 'PYTHONHASHSEED': seed, 'PYTHONPATH': str(ROOT), 'NAPKIN_STORE': 'off'}
    done = subprocess.run(
        [sys.executable, '-B', '-c', WRITER, name],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.split()


@pytest.mark.parametrize('name', sorted(CASES))
def test_processes_of_different_hash_seeds_write_the_same_checkpoint_files(name):
    files = {seed: in_a_process_of_seed(name, seed) for seed in SEEDS}
    first = files[SEEDS[0]]
    assert first
    for seed in SEEDS[1:]:
        assert [bytes.fromhex(file) for file in files[seed]] == [bytes.fromhex(file) for file in first], seed


def test_the_tanks_meet_their_bounds_in_the_moment_of_the_stop():
    """The case is the one that it says: at its first stop the run holds the level of each tank, which
    it put on its bound in that moment."""
    case = together()
    made = Run(Plan.of(case.program, case.configuration), case.breakpoints)
    stop = made.run()
    assert stop.stop.t == 2
    assert made.bound_at == {f'tanks.{name}.water': 0 for name in TANKS}
