"""A plan is what its constructor makes of the program and the configuration, and nothing changes it after:
each of its tables is immutable. A run changes a plan of its own (`RunPlan`): what its occurrences add, the
definitions of its commits, the allocations and the connections of its endpoints, the stores that move. So
two runs, a restore and a reader of a record can share one plan. A trial of a way reads at its own time,
and the run has its time back after it (`Run.trial`)."""

from types import MappingProxyType

import pytest

from napkin.core.comparisons import Comparisons
from napkin.core.units import UnitRegistry
from napkin.engine import dumps, loads, read
from napkin.engine.timeline import Plan, Run
from napkin.engine.timeline.collections import OccurrenceHistory
from napkin.engine.timeline.floors import Floors
from napkin.engine.timeline.plan import RunPlan
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint, Checkpoint
from tests.engine.resume_parity import first_difference

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}

# A run of this program changes each table of the state of a run: its occurrences declare values,
# flows, endpoints and declared scales, and their flows join the endpoints of the yard; a stage
# redefines a formula and gives an endpoint a new allocation twice; connected sets that occurrences
# make move; a where reads the occurrences of an event.
SOURCE = """scenario "What a run changes"
    horizon 3 h
Site:
    input rank: number = 0
    input weight: L/h = 1 L/h
north: Site
    rank = 1
    weight = 2 L/h
south: Site
    rank = 2
    weight = 3 L/h
yard:
    water: L = 20 L in [0 L,]
        outflow.capacity = 3 L/h
        outflow.allocation = priority(this.second)
    store: L = 0 L
    measure: L = 1 L scale 4 L
    threshold: number = 0
    reading = formula(2 * this.threshold)
    flow first: this.water -> SINK
        request = 2 L/h
    flow second: this.water -> SINK
        request = 4 L/h
    flow fill: SOURCE -> this.store
        request = formula(sum(Site.instances.where(rank >= this.threshold).weight))
    job = event(amount: number, keep: bool):
        tank: L = 1 L in [0 L,]
            outflow.capacity = 1 L/h
        held: L = this.measure scale 7 L
        flow pour: tank -> yard.store
            request = 1 L/h
        after 2 h
    kept = formula(count(this.job.occurrences.where(keep)))
    change = event():
        after 0.5 h:
            this.threshold = 2
            this.reading = formula(3 * this.threshold)
            this.job.start(1, true)
        after 0.5 h:
            this.water.outflow.allocation = priority(this.first)
            this.job.start(2, false)
        after 1 h:
            this.water.outflow.allocation = proportional()
yard.change.start()
yard.job.start(0, true)
"""


def test_a_trial_reads_at_its_time_and_gives_the_run_its_time_back():
    """What a trial of a way reads reads at the time of the trial (`Run.trial`), and after the trial the
    run stands where it stood, whether the trial ended or raised."""
    model = compile_text(SOURCE, UNITS)
    run = Run(Plan.of(model.program, model.configuration), (Breakpoint('yard.change.step[1]'),))
    assert isinstance(run.run(), Checkpoint) and run.now == run.accepted == 1
    with run.trial(1.5):
        assert run.now == run.value('t') == 1.5
    assert run.now == run.value('t') == 1
    with pytest.raises(ArithmeticError), run.trial(2.5):
        raise ArithmeticError
    assert run.now == run.accepted == 1


def _mutable(value, path):
    """The paths of the containers that can change in a table of a plan, and in what it holds: a dict,
    a list, a set, or a history of occurrences that an occurrence can join."""
    if isinstance(value, (dict, list, set, bytearray)) or (
        isinstance(value, OccurrenceHistory) and not isinstance(value.points, tuple)
    ):
        yield ''.join(path)
    if isinstance(value, (dict, MappingProxyType)):
        for key, entry in value.items():
            yield from _mutable(entry, (*path, f'[{key!r}]'))
    elif isinstance(value, (list, tuple, set, frozenset)):
        for index, entry in enumerate(value):
            yield from _mutable(entry, (*path, f'[{index}]'))


class _Same:
    """An object that a plan holds, equal to that object only; it keeps the object, so that no other
    takes its id."""

    def __init__(self, value):
        self.value = value

    def __eq__(self, other):
        return isinstance(other, _Same) and other.value is self.value

    def __hash__(self):
        return id(self.value)

    def __repr__(self):
        return f'<the {type(self.value).__name__} at {id(self.value):#x}>'


def _held_now(value, seen):
    """What a table of a plan holds, entry by entry in its order, and each object as itself (`_Same`);
    the units, the comparisons and the floors of the plan, which hold tables of their own, attribute
    by attribute."""
    if isinstance(value, (dict, MappingProxyType)):
        return ('map', tuple((key, _held_now(entry, seen)) for key, entry in value.items()))
    if isinstance(value, (list, tuple)):
        return (type(value).__name__, tuple(_held_now(entry, seen) for entry in value))
    if isinstance(value, (set, frozenset)):
        return (type(value).__name__, frozenset(value))
    if isinstance(value, OccurrenceHistory):
        return ('history', _held_now(value.points, seen), _held_now(value.starts, seen), value.stop)
    if isinstance(value, (UnitRegistry, Comparisons, Floors)) and id(value) not in seen:
        seen.add(id(value))
        return (
            type(value).__name__,
            tuple((name, _held_now(entry, seen)) for name, entry in vars(value).items()),
        )
    return _Same(value)


def _state(plan):
    """What a plan holds now: each of its attributes, as `_held_now` sees it."""
    seen = set()
    return {name: _held_now(value, seen) for name, value in vars(plan).items()}


def test_each_table_of_a_plan_is_immutable_once_the_plan_is_made():
    """The tables of a plan, and the tables that they hold, are immutable from the end of its
    constructor: a mapping that reads a dict, a tuple, a frozenset, a history that no occurrence joins."""
    model = compile_text(SOURCE, UNITS)
    plan = Plan.of(model.program, model.configuration)
    assert [path for name, table in vars(plan).items() for path in _mutable(table, (name,))] == []


def test_runs_a_restore_and_a_reader_leave_the_plan_as_it_was_made(monkeypatch):
    """Two runs of one plan, a run that stops at a breakpoint and the run that a restore makes of its
    checkpoint, and a reader of a record each change a plan of their own (`RunPlan`): the plan that they
    are made from holds what it held, to its units, its comparisons and its floors, and the runs of one
    plan give one record."""
    model = compile_text(SOURCE, UNITS)
    plan = Plan.of(model.program, model.configuration)
    made = _state(plan)
    first = Run(plan)
    record = first.run()
    assert record.failure is None
    own = first.plan
    assert isinstance(own, RunPlan) and own is not plan
    # The run changed each table of its state, in a plan of its own.
    assert [len(own.occurrences[key]) for key in plan.occurrences] == [3, 1]
    assert not any(plan.occurrences.values())
    for name in ('values', 'flows', 'connections', 'ends', 'end_flows', 'end_history'):
        assert len(getattr(own, name)) > len(getattr(plan, name)), name
    assert own.defined and own.version == sum(len(history) - 1 for history in own.defined.values())
    assert not plan.defined and plan.version == 0
    assert own.rankings != plan.rankings and own.moving > plan.moving
    assert own.comparison_scales and not plan.comparison_scales
    assert own._member_tests and not plan._member_tests
    assert _state(plan) == made
    assert first_difference(record, Run(plan).run()) is None
    live = Run(plan, (Breakpoint('yard.change.step[1]'),))
    stop = live.run()
    assert isinstance(stop, Checkpoint) and stop.stop.t == 1
    assert first_difference(record, Run.restored(plan, loads(dumps(stop))).resume()) is None
    assert first_difference(record, live.resume()) is None
    assert _state(plan) == made
    # A reader declares the occurrences of the record in a plan of its own, made from this one.
    monkeypatch.setattr(Plan, 'of', classmethod(lambda cls, program, configuration: plan))
    readings = read(
        record, model.program, ['yard.kept', 'yard.reading', 'yard.fill.actual_rate'], [0.25, 1.5]
    )
    assert [reading.values for reading in readings] == [(1, 2), (0, 6), (5, 3)]
    assert _state(plan) == made
