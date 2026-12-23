"""What an instance of a method holds, and what a reader and a restore leave of it.

Each class of a method declares the state that a checkpoint saves (`Way.saved`), and its constructor, the
run or a restore makes the rest again: a restored run goes on to the record of the run that did not stop. A read of an instance, and of its rates at a state, changes
neither the instance nor its course, which the kept predictions compare (docs/engine/methods.md, "The
contact prediction of a condition"). A rate of the record starts from an accepted answer.
"""

from dataclasses import replace

import numpy as np
import pytest

from napkin.engine import methods_for
from napkin.engine.timeline import Plan, Run, dumps, loads
from napkin.engine.timeline.plan import RATE
from napkin.engine.timeline.record import Recorder
from napkin.engine.timeline.saved import save
from napkin.engine.timeline.way import Lifecycle
from napkin.engine.timeline.ways import WAYS
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint, Checkpoint
from napkin.program.config import METHODS, Configuration, Request

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}
# A tank with a drain, which empties it: it rests on its lower bound, and an event stops it on its way
# down. With a fill, which the drain shares, it rests with the rate of the fill.
TANK = """scenario "A tank"
    horizon 6 h
tank:
    water: L = 10 L in [0, 20]
{fill}    flow drain: this.water -> SINK
        request = {request}
    pause = event():
        after 1 h
tank.pause.start()
"""
FILL = """    flow fill: SOURCE -> this.water
        request = 1 L/h
"""
# The same tank, with a declared solver for its drain.
SOLVER = """scenario "A solver"
    horizon 6 h
tank:
    water: L = 10 L in [0, 20]
    flow drain: this.water -> SINK
        request = 4 L/h
    plan = solver:
        solve_for:
            this.drain.actual_rate
        constraints:
            this.drain.actual_rate <= {limit}
    pause = event():
        after 1 h
tank.pause.start()
"""
CURVE = TANK.format(fill=FILL, request='formula(2 L/h + this.water / (5 h))')
PROGRAMS = (
    TANK.format(fill='', request='4 L/h'),
    CURVE,
    TANK.format(fill=FILL, request='4 L/h'),
    SOLVER.format(limit='3 L/h'),
    SOLVER.format(limit='this.water / (2 h)'),
)


def _runs():
    """(method, program) for each method: the first of the programs that it can hold."""
    found = {}
    for text in PROGRAMS:
        model = compile_text(text, UNITS)
        ((_, listed),) = methods_for(model.program, model.configuration).items()
        for method in listed:
            found.setdefault(method, text)
    return found


RUNS = _runs()


def test_each_method_has_a_program_here():
    assert set(RUNS) == set(METHODS) == set(WAYS)


@pytest.mark.parametrize('method', RUNS)
def test_a_restored_instance_goes_on_to_the_record_of_the_run_that_did_not_stop(method):
    model = compile_text(RUNS[method], UNITS)
    ((name, _),) = methods_for(model.program, model.configuration).items()
    configuration = replace(model.configuration, method=method)
    machine = Run(Plan.of(model.program, configuration))
    record = machine.run()
    assert record.failure is None, record.failure
    assert type(machine.ways.instance_of(name)) is WAYS[method]
    stopped = Run(Plan.of(model.program, configuration), (Breakpoint('tank.pause.step[0]'),))
    checkpoint = loads(dumps(stopped.run()))
    restored = Run.restored(Plan.of(model.program, checkpoint.configuration), checkpoint)
    for machine in (stopped, restored):
        ways = machine.ways
        instance = ways.instance_of(name)
        key = instance.keys[0]
        assert (key in ways.moving_solvers) == (instance.lifecycle is Lifecycle.EAGER)
        assert (key in ways.sampled) == (instance.lifecycle is Lifecycle.DEFERRED)
        if key in ways.sampled:
            assert ways.sampled[key] == checkpoint.stop.t
    assert restored.resume() == record


@pytest.mark.parametrize('method', RUNS)
def test_rate_anchors_come_from_accepted_rows(monkeypatch, method):
    """Each method at its opening, including a moving stock at a zero horizon."""
    seen, writing = [], False
    anchors, add = Recorder.anchors, Recorder.add

    def opening(self, *args, **kwargs):
        nonlocal writing
        writing = True
        try:
            return anchors(self, *args, **kwargs)
        finally:
            writing = False

    def piece(self, name, t, value, slope):
        if self.plan.values[name].kind == RATE:
            assert writing
            seen.append((name, t, value))
        return add(self, name, t, value, slope)

    monkeypatch.setattr(Recorder, 'anchors', opening)
    monkeypatch.setattr(Recorder, 'add', piece)
    model = compile_text(RUNS[method], UNITS)
    machine = Run(Plan.of(model.program, Configuration(Request(0), method=method)))
    assert machine.run().failure is None
    assert seen and set(seen) == {
        (flow.primary, 0, machine.published[flow.primary]) for flow in machine.plan.flows.values()
    }


def test_the_rates_at_a_state_leave_an_instance_and_its_run_as_they_were():
    """A reader asks for the rates at a stop of a run (`Way.rates`): inside the bounds, the tank takes
    1 L/h and drains 2 L/h + water / 5 h. The state of the run that a checkpoint saves is the same after
    it, the same time and state give the same rates, and the run goes on to the record of a run that no
    reader read."""
    model = compile_text(CURVE, UNITS)

    def stopped():
        machine = Run(Plan.of(model.program, model.configuration), (Breakpoint('tank.pause.step[0]'),))
        machine.run()
        return machine, save(machine, machine.recorder, None)

    (read, before), (unread, _) = stopped(), stopped()
    (instance,) = (way for way in read.ways.instances if way.moves)
    states = [(1.0, [5.0]), (3.0, [0.0]), (0.5, [20.0]), (2.0, [12.5])]
    found = [instance.rates(t, np.array(y)).tolist() for t, y in states]
    assert found == [[1 - (2 + y / 5)] for _, (y,) in states]
    assert [instance.rates(t, np.array(y)).tolist() for t, y in states] == found
    assert save(read, read.recorder, None) == before
    save(unread, unread.recorder, None)  # the same reads of its state as the run that a reader read had
    assert read.resume() == unread.resume()


# A tank whose drain turns, with a stage at each hour, and a stop at each stage.
TICKS = """scenario "A tank"
    horizon 5 h
tank:
    water: L = 100 L in [0,]
    ticks: L = 0 L
    flow drain: this.water -> SINK
        request = REQUEST
    tick = event():
        after 1 h:
            this.ticks += 1 L
        after 1 h:
            this.ticks += 1 L
        after 1 h:
            this.ticks += 1 L
tank.tick.start()
"""


@pytest.mark.parametrize('request_', ['10 L/h', 'formula(2 L/h * sqrt(this.water / 1 L))'])
def test_reads_and_a_restore_keep_the_course(request_):
    model = compile_text(TICKS.replace('REQUEST', request_), UNITS)
    breakpoints = tuple(Breakpoint(f'tank.tick.step[{k}]') for k in range(3))
    made = Run(Plan.of(model.program, model.configuration), breakpoints)
    found, stops = made.run(), 0
    while isinstance(found, Checkpoint):
        stops += 1
        courses = [dict(way.course) for way in made.ways.instances]  # a copy: a change grows it in place
        assert courses and all(way.course_of(key) > 0 for way in made.ways.instances for key in way.keys)
        for way in made.ways.instances:
            for name in way.stores:
                way.level_at(name, made.now)
            way.peek()
            for key in way.keys:
                way.peek_of(key)
        assert [way.course for way in made.ways.instances] == courses  # a read changes no course
        again = Run.restored(Plan.of(model.program, model.configuration), loads(dumps(found)))
        assert [way.course for way in again.ways.instances] == courses  # nor does a restore
        for way in again.ways.instances:
            for name in way.stores:
                way.level_at(name, again.now)
        assert [way.course for way in again.ways.instances] == courses  # nor a read after it
        for way in made.ways.instances:
            if way.moves:  # a trial puts back what it changed, the course too (`Sparse.lookahead`)
                snapshot = way._snapshot()
                way.next_course()
                way._restore(snapshot)
        assert [way.course for way in made.ways.instances] == courses
        found = made.resume()
    assert stops == 3
