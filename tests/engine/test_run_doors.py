"""The tables of the values of a run change at the doors of `Run` only (`timeline/run.py`).

A run holds five tables of values: the values that it holds between moments (`env`), the values of its
finished occurrences (`frozen`), the times of the commits that changed a stored value (`changes`), the
writes of a commit to the stores of its sets in the round (`written`) and the answers that the ways
published (`published`). The tables are the run's own, and only its doors change them. A reader gets a
view of each table that no write passes: a write outside a door raises, whatever name, alias or callee
it reaches the table by. The times of a value in `changes` are a tuple.

A checkpoint projects the run (`saved.at_stop`): the projection has tables of its own, so what it
writes reaches no table of the run.

A write of `published` changes what a read of a rate gives, so its door grows the version of the ways
(`Ways.version`), which a kept read of a round compares (`Triggers._read_once`)."""

from __future__ import annotations

import operator
from copy import copy

import pytest

from napkin.engine import dumps, loads
from napkin.engine.timeline import Plan, Run, checkpoints, saved
from napkin.engine.timeline.occurrences import Occurrences
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint, Checkpoint
from tests.engine.resume_parity import first_difference

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}

# At the stop (1.5 h, in the opening stages of the moment), each table but `written` holds entries: a
# stage changed `count` at 0.5 h, the first job finished at 1 h with its formula, and its flow left.
SOURCE = """scenario "The doors of a run"
    horizon 4 h
yard:
    water: L = 10 L in [0 L,]
    count: number = 0
    flow drain: this.water -> SINK
        request = 2 L/h
    job = event(amount: number):
        tank: L = 1 L in [0 L,]
        twice = formula(2 * amount)
        flow pour: tank -> yard.water
            request = 1 L/h
        after 1 h
    tick = event():
        after 0.5 h:
            this.count = 1
            this.job.start(1)
        after 1 h:
            this.count = 2
yard.tick.start()
yard.job.start(0)
"""

TABLES = ('env', 'frozen', 'changes', 'written', 'published')


def _plan():
    model = compile_text(SOURCE, UNITS)
    return Plan.of(model.program, model.configuration)


def _stopped():
    """A run that waits at its stop in the opening stages of the moment at 1.5 h."""
    run = Run(_plan(), (Breakpoint('yard.tick.step[1]'),))
    assert isinstance(run.run(), Checkpoint) and run.now == 1.5 and run.arriving
    return run


def _tables(run):
    """What the tables of the values of a run hold, and the stamps of the names."""
    held = {table: {name: copy(found) for name, found in getattr(run, table).items()} for table in TABLES}
    return {**held, 'stamps': dict(run.stamps)}


def _callee(env, name, value):
    env[name] = value


def _entries(run, name):
    for times in run.changes.values():
        times.append(9.0)


def _renamed(run, name):
    projected = copy(run)
    projected.env[name] = 1.0


def _owner(run, name):
    owner = run
    owner.frozen[name] = 1.0


def _tuple(run, name):
    env, frozen = run.env, run.frozen
    env[name] = 1.0
    frozen.pop('yard.job#0.twice')


def _walrus(run, name):
    (env := run.env)[name] = 1.0  # noqa: F841 (the form of the write that the test makes)


def _vars(run, name):
    vars(run)['frozen'][name] = 1.0


def _getattr(run, name):
    getattr(run, 'changes')[name] = [0.0]  # noqa: B009 (the form of the write that the test makes)


def _assigned(run, name):
    run.published = {}


# Each write of a table of a run outside its doors, by each form that reaches the table.
WRITES = {
    'an item of env': lambda run, name: operator.setitem(run.env, name, 1.0),
    'an item of frozen': lambda run, name: run.frozen.__setitem__(name, 1.0),
    'an item of written': lambda run, name: run.written.update({name: 1.0}),
    'an item of published': lambda run, name: run.published.setdefault(name, 0.0),
    'a deletion': lambda run, name: run.env.__delitem__('yard.count'),
    'a method': lambda run, name: run.changes.setdefault(name, []).append(0.0),
    'a clear': lambda run, name: run.published.clear(),
    'the run under another name': _renamed,
    'a local of the run': _owner,
    'a tuple of tables': _tuple,
    'an assignment expression': _walrus,
    'dict.update': lambda run, name: dict.update(run.env, {name: 1.0}),
    'operator.setitem': lambda run, name: operator.setitem(run.frozen, name, 1.0),
    '__setitem__': lambda run, name: run.env.__setitem__(name, 1.0),
    'setattr': lambda run, name: setattr(run, 'env', {}),
    'an assignment': _assigned,
    'vars': _vars,
    'getattr': _getattr,
    'an entry of changes': _entries,
    'a callee': lambda run, name: _callee(run.env, name, 1.0),
}


@pytest.mark.parametrize('write', sorted(WRITES))
def test_a_write_outside_the_doors_raises(write):
    """Each write of a table of the run outside its doors raises, and the tables hold what they held."""
    run = _stopped()
    before = _tables(run)
    with pytest.raises((TypeError, AttributeError, KeyError)):
        WRITES[write](run, 'yard.probe')
    assert _tables(run) == before
    assert isinstance(run.changes['yard.count'], tuple)


def test_a_write_through_a_local_of_the_entry_of_an_occurrence_raises(monkeypatch):
    """The entry of an occurrence that gives its values through a local of the table of the run, in
    place of the door (`Run.put`), raises: the run does not go on with a value that marks no name."""
    entered = Occurrences._enter

    def _enter(occurrences, name, made, early):
        run = occurrences.run

        def put(name, value):
            env, frozen = run.env, run.frozen  # noqa: F841 (the form of the agent's write)
            env[name] = value

        run.put = put
        try:
            entered(occurrences, name, made, early)
        finally:
            del run.put

    monkeypatch.setattr(Occurrences, '_enter', _enter)
    with pytest.raises((TypeError, AttributeError)):
        Run(_plan()).run()


def test_a_write_of_a_projection_through_a_copy_of_the_run_raises(monkeypatch):
    """A projection for a checkpoint that writes a table through a copy of the run (`copy(run)`)
    raises: the copy reads the tables of the run, and no write passes."""
    projected = saved.at_stop

    def at_stop(run):
        copied = copy(run)
        copied.env['yard.probe'] = run.now
        return projected(run)

    monkeypatch.setattr(saved, 'at_stop', at_stop)
    monkeypatch.setattr(checkpoints, 'at_stop', at_stop)
    with pytest.raises((TypeError, AttributeError)):
        Run(_plan(), (Breakpoint('yard.tick.step[1]'),)).run()


def test_a_projection_writes_no_table_of_the_run(monkeypatch):
    """A projection of the run for a checkpoint (`saved.at_stop`) leaves the tables of the run as they
    were, also where it writes through each door of the run: it writes tables of its own."""
    run = _stopped()
    before = _tables(run)
    saved.at_stop(run)
    assert _tables(run) == before
    finish = Run.finish_arrival
    projections = []

    def finish_arrival(projection):
        projections.append(projection)
        projection.put('yard.probe', 1.0)
        projection.put('yard.count', 7.0)
        projection.freeze('yard.job#1.twice', 2.0)
        projection._changed_now('yard.count')
        projection.flow_left('yard.drain')
        finish(projection)

    monkeypatch.setattr(Run, 'finish_arrival', finish_arrival)
    saved.at_stop(run)
    assert len(projections) == 1 and projections[0] is not run
    assert _tables(run) == before
    projection = projections[0]
    assert projection.env['yard.count'] == 7.0 and projection.frozen['yard.job#1.twice'] == 2.0
    assert projection.changes['yard.count'] == (0.5, 1.5)
    assert projection.published['yard.drain.actual_rate'] == 0.0


# Each door that gives a name a value, in the order in which a commit reaches them.
DOORS = {
    'a value': ('yard.count', lambda run, name: run.put(name, 3.0)),
    'a frozen value': ('yard.job#0.twice', lambda run, name: run.freeze(name, 3.0)),
    'a change': ('yard.count', lambda run, name: run._changed_now(name)),
    'a commit that fails': ('yard.count', lambda run, name: run.take_back(run.savepoint((name,)))),
    'a write of a store': ('yard.water', lambda run, name: run.write(name, 3.0)),
    'a write that settles': ('yard.water', lambda run, name: run.settled()),
}


def test_each_door_stamps_the_name_that_takes_a_value():
    """What the run found from a value holds while the stamp of its name holds (`Run.stamps`): a door that
    does not stamp the name leaves an old answer."""
    run = _stopped()
    for door, (name, write) in DOORS.items():
        before = run.stamps.get(name, 0)
        write(run, name)
        assert run.stamps[name] > before, door


def test_a_flow_that_leaves_grows_the_version_of_the_ways():
    """The zero rate of a flow that leaves is a write of `published` outside `Ways.publish`: its door
    grows the version of the ways, so no kept read of a round gives the rate of before."""
    run = _stopped()
    version = run.ways.version
    run.flow_left('yard.drain')
    assert run.published['yard.drain.actual_rate'] == 0.0
    assert run.ways.version > version


def test_the_run_reads_and_resumes_as_it_did():
    """The views give what the tables hold, and a run that stops, and goes on in place or from its file,
    gives the record of the run that does not stop."""
    plan = _plan()
    record = Run(plan).run()
    assert record.failure is None
    run = _stopped()
    assert run.env['yard.count'] == 1.0 and run.frozen == {'yard.job#0.twice': 0.0}
    assert dict(run.changes) == {'yard.count': (0.5,)}
    assert run.published['yard.drain.actual_rate'] == 2.0
    stop = loads(dumps(run.checkpoint))
    assert first_difference(record, run.resume()) is None
    assert first_difference(record, Run.restored(plan, stop).resume()) is None
