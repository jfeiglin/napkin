"""A checkpoint has the bytes of its stop, and a record the bytes of its run, whatever the process.

The file of a checkpoint holds the saved state of the run in canonical bytes (docs/engine/README.md):
two processes that run one program to one stop write the same file, and two processes that run one
program write the same record, trace included. A checkpoint resumed in another process gives the
record of the run that did not stop. Python gives a set of names another order in each process (the
seed of the hash of its strings, `PYTHONHASHSEED`). So no part of the saved state or of the record
takes its order from a set.

Each case runs to each of its stops in fresh processes, one for each seed. Each process gives the
bytes of each checkpoint file, the record of the run that did not stop, and the record of the run
resumed from each of those files; the test compares them across the seeds, and each resumed record
with the record of the run that did not stop. The files are the same in every process, so each
process resumes the files that the others wrote. The cases are those of the checkpoint tests (one for
each method of the timeline, `tests/engine/test_checkpoints.py`); one in which several stocks meet
their bounds in the moment of a stop: the run keeps the level of each stock that it put on a bound
there; one in which an expression reads two formulas with switches, which rest in one decision; one
in which two flows of an occurrence leave their set in one moment; and one in which a set reads two
lookups whose key moves.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from napkin.engine.timeline import Plan, Run, dumps, loads, resume
from napkin.engine.timeline.plan import COMPONENT, FAMILY, SPARSE
from napkin.model.compile import compile_text
from napkin.program.build import (
    SINK,
    SOURCE,
    Builder,
    after,
    assign,
    event,
    flow,
    formula,
    input_,
    named,
    q,
    sqrt,
    start,
    this,
    value,
)
from napkin.program.canonical import value_bytes
from napkin.program.checkpoint import Breakpoint, Checkpoint
from napkin.program.config import Configuration, Request
from tests.engine.test_checkpoints import SCENARIOS, UNITS, Case, in_one_process

ROOT = Path(__file__).resolve().parents[2]
SEEDS = ('0', '1', '2', '3')
TANKS = ('north', 'south', 'east', 'west', 'a', 'b', 'c', 'd')
# A fresh process: it runs the case that it is given to each of its stops, and prints the bytes of
# the file of each checkpoint, of the record and of the record resumed from each file.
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


RELAYS = """
scenario "Two relays that rest in one decision"
    horizon 8 h

plant:
    a: L = 20 L in [0 L,]
    b: L = 20 L in [0 L,]
    note = 0
    make_a = formula(3 L/h if this.a <= 10 L else 0 L/h)
    make_b = formula(3 L/h if this.b <= 10 L else 0 L/h)
    flow fa: SOURCE -> this.a
        request = formula(this.make_a + 0 * this.make_b)
    flow fb: SOURCE -> this.b
        request = formula(this.make_b + 0 * this.make_a)
    flow sa: this.a -> SINK
        request = 2 L/h
    flow sb: this.b -> SINK
        request = 2 L/h
    tick = event():
        after 1 h:
            this.note = 1
plant.tick.start()
"""


def relays():
    """Two tanks of 20 L that drain at 2 L/h. The inflow of each tank reads two formulas, each with a
    switch on a tank: 3 L/h while its tank holds 10 L or less. Both tanks come to 10 L at 5 h, and
    both switches rest there in one decision, where the inflow and the drain of each tank cancel. An
    event stops the run at 1 h."""
    model = compile_text(RELAYS, UNITS)
    return Case(
        model.program, model.configuration, (Breakpoint('plant.tick.step[0]'),), frozenset({COMPONENT})
    )


PIPES = """
scenario "Two pipes of one delivery join and leave in one moment"
    horizon 4 h

tank:
    water: L = 100 L in [0 L,]

depot:
    note = 0
    deliver = event():
        flow first: tank.water -> SINK
            request = 2 L/h
        flow second: tank.water -> SINK
            request = 1 L/h
    tick = event():
        after 2 h:
            depot.deliver.start()
        after 1 h:
            this.note = 1
depot.tick.start()
"""


def pipes():
    """A delivery with two pipes of its own from a tank of 100 L, at 2 and 1 L/h, and no stage: it
    starts at 2 h and finishes in the same moment, where both pipes join the set of the tank and leave
    it, and their rates read zero. An event stops the run at 2 h, before the delivery, and at 3 h."""
    model = compile_text(PIPES, UNITS)
    stops = (Breakpoint('depot.tick.step[0]'), Breakpoint('depot.tick.step[1]'))
    return Case(model.program, model.configuration, stops, frozenset())


def lookups():
    """A tank of 10 L that drains at sqrt(water / 1 L) L/h, and that two flows feed, each at 1 L/h
    times a factor that it reads from its own table by the level of the tank: a moving set with two
    lookups whose key moves. An event stops the run at 1.5 h, and again at 2.5 h."""
    b = Builder(UNITS)
    early = b.template('Early', input_('level', 'L', 0), input_('factor', '', 1))
    late = b.template('Late', input_('level', 'L', 0), input_('factor', '', 1))
    b.table('early', early, ({'level': 0, 'factor': 1}, {'level': 8, 'factor': 2}, {'level': 9, 'factor': 1}))
    b.table('late', late, ({'level': 0, 'factor': 2}, {'level': 7, 'factor': 3}, {'level': 9.5, 'factor': 1}))
    rate = q(1, 'L/h')
    b.entity(
        'tank',
        value('water', 'L', q(10, 'L'), lower=0),
        value('note', '', 0),
        flow(
            'first',
            SOURCE,
            this.water,
            request=formula(early.instances.by('level').at(this.water).factor * rate),
        ),
        flow(
            'second',
            SOURCE,
            this.water,
            request=formula(late.instances.by('level').at(this.water).factor * rate),
        ),
        flow('drain', this.water, SINK, request=formula(sqrt(this.water / q(1, 'L')) * q(2, 'L/h'))),
        event('tick', after(q(1.5, 'h'), assign(this.note, 1)), after(q(1, 'h'), assign(this.note, 2))),
    )
    b.setup(start(named('tank').tick))
    stops = (Breakpoint('tank.tick.step[0]'), Breakpoint('tank.tick.step[1]'))
    return Case(b.finish(), Configuration(Request(4)), stops, frozenset({SPARSE}))


CASES = {**SCENARIOS, **{case.__name__: case for case in (together, relays, pipes, lookups)}}


def written(name):
    """The bytes of the file of each checkpoint of the case `name`, of the record of the run that did
    not stop and of the record of the run resumed from each file in this process, as text."""
    case = CASES[name]()
    stops, _, made = in_one_process(case)
    assert stops
    assert {connected.way for connected, _ in made.ways.sets.values()} == case.ways
    files = [dumps(stop) for stop in stops]
    record = value_bytes(Run(Plan.of(case.program, case.configuration)).run())
    resumed = []
    for file in files:
        found = resume(case.program, loads(file))
        while isinstance(found, Checkpoint):
            found = resume(case.program, loads(dumps(found)))
        resumed.append(value_bytes(found))
    return [
        *(file.hex() for file in files),
        'record',
        record.hex(),
        'resumed',
        *(found.hex() for found in resumed),
    ]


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
def test_processes_of_different_hash_seeds_write_the_same_checkpoints_and_records(name):
    found = {seed: in_a_process_of_seed(name, seed) for seed in SEEDS}
    files, record, resumed = parts(found[SEEDS[0]])
    assert files
    for seed in SEEDS[1:]:
        assert parts(found[seed]) == (files, record, resumed), seed
    assert resumed == [record] * len(files)


def parts(lines):
    """The files, the record and the resumed records that a process printed (`written`)."""
    at, later = lines.index('record'), lines.index('resumed')
    return (
        [bytes.fromhex(line) for line in lines[:at]],
        bytes.fromhex(lines[at + 1]),
        [bytes.fromhex(line) for line in lines[later + 1 :]],
    )


def test_the_tanks_meet_their_bounds_in_the_moment_of_the_stop():
    """The case is the one that it says: at its first stop the run holds the level of each tank, which
    it put on its bound in that moment."""
    case = together()
    made = Run(Plan.of(case.program, case.configuration), case.breakpoints)
    stop = made.run()
    assert stop.stop.t == 2
    assert made.bound_at == {f'tanks.{name}.water': 0 for name in TANKS}
