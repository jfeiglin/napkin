"""What a run keeps of its trace and of the last problem of a solver, so that it does not find them again.

The recorder owns the trace. It keeps, as the trace grows, the total of the amounts of the moves of
each stock, the occurrences that started and the branch inputs of the last answer of each solver
(`Recorder.moved`, `Recorder.started`, `Recorder.answered`). A read of the books (`Books.moved`), the
index of the histories (`Recorder._prepare_histories`) and the way of a solver that reads under a
condition, at the first answer of a set that is made again (`_DeclaredSolver._trace_answer`), read these,
not the trace, so their cost does not grow with the run. The totals follow each change of the trace:
an entry that joins it, the entries that a failed commit takes back, the trace of a checkpoint, and
the private trace of a projection. The total of a stock is the sum of its amounts in the order of
the trace, so it is the number that a scan of the trace gives, bit for bit.

A declared solver keeps the last problem that it formed with what it read of the run to form it
(`Former.same`). Where it is asked again with the same flags, on the same branches, with no change
of the plan that reaches what it read of the plan (`kept.holds`), and each value that it read is the
value that it reads now, the problem is that one: it is not formed again and its digest is not made
again. A problem holds no time, so this is so at any time, unless the problem reads the time: the
time is then one of its reads, and the problem is that one only at its own time. A value that
changed or other flags form the problem again. A set that a moment makes again takes the last
problems of the set of its solver that left (`Former.adopt`), where it is made from the same set and
the plan did not change what a problem reads of it: a set that each firing of an event makes again
forms its problem one time. The run that keeps the problem and the run that forms each again and
compares (`failures.FAST_PATHS_CHECKED`) give the same record and the same checkpoints.
"""

from collections import Counter
from copy import deepcopy
from dataclasses import replace

import numpy as np
import pytest

from napkin.engine import failures
from napkin.engine.failures import InternalFault
from napkin.engine.timeline import Plan, Run, dumps, loads
from napkin.engine.timeline.declared import _DeclaredSolver
from napkin.engine.timeline.former import Former
from napkin.engine.timeline.plan import DECLARED, DEFINED, MOVING_DECLARED
from napkin.model.compile import compile_text
from napkin.program.build import (
    SINK,
    SOURCE,
    Builder,
    after,
    assign,
    constraint,
    event,
    flow,
    formula,
    given,
    ifelse,
    local,
    maximize,
    named,
    q,
    solve_for,
    solver,
    start,
    t,
    this,
    value,
)
from napkin.program.checkpoint import Breakpoint, Checkpoint
from napkin.program.config import Configuration, Request
from tests.engine.resume_parity import first_difference

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}
# The amounts are not exact in binary: the total of a stock depends on the order of its sum.
MOVES = """scenario "Moves between three stocks"
    horizon 6 h
yard:
    a: L = 100 L in [0,]
    b: L = 10 L in [0,]
    c: L = 10 L in [0,]
    note: L = 0 L
    batch = event(amount: L):
        after 100 h
    work = event():
        after 1 h:
            move 0.1 L from this.a to this.b
            move 0.2 L from this.a to this.c
        after 1 h:
            move 0.3 L from this.b to this.c
            this.batch.start(1 L)
        after 1 h:
            move 0.7 L from this.a to this.b
            move 1 L from this.c to this.c
        after 1 h:
            this.note = this.b
            this.batch.start(2 L)
yard.work.start()
"""
STOCKS = ('yard.a', 'yard.b', 'yard.c', 'yard.note')


def machine(text, *breakpoints):
    model = compile_text(text, UNITS)
    return Run(Plan.of(model.program, model.configuration), breakpoints)


def scanned(trace, name):
    """The total of the amounts of the moves of a stock, by a scan of a trace."""
    total = 0.0
    for entry in trace:
        if entry.kind == 'move':
            ends = entry.detail('source'), entry.detail('destination')
            if name in ends and ends[0] != ends[1]:
                total += entry.detail('amount')
    return total


def started(trace):
    return {entry.owner for entry in trace if entry.kind == 'start'} | {None}


class Unread(list):
    """A trace that no scan may read, from its start or from its end."""

    def __iter__(self):
        raise AssertionError('a scan of the trace')

    def __reversed__(self):
        raise AssertionError('a scan of the trace')


def at(text, step):
    """The run of a program, stopped before a statement."""
    live = machine(text, Breakpoint(step))
    assert isinstance(live.run(), Checkpoint)
    return live


def conditional(mode=1, moving=False):
    """A tank whose drain a solver limits to 2 L/h where `mode` is above zero, else to `other`. An
    event raises `other` each hour, so each firing builds the set of the solver again. With `mode` 1
    the solver reads `other` only on the branch that it does not take, and its problem is the one that
    it answered last; with `mode` 0 its problem changes at each firing. `moving`: the drain has a
    capacity that reads the tank, so the problem moves (`MovingDeclared`)."""
    b = Builder(UNITS)
    tank = named('tank')
    capacity = (
        {'capacity': formula(ifelse(tank.water > q(1, 'L'), q(4, 'L/h'), q(0, 'L/h')))} if moving else {}
    )
    b.entity(
        'tank',
        value('water', 'L', 1000, lower=0),
        value('mode', '', mode),
        value('other', 'L/h', 1),
        flow('drain', this.water, SINK, request=q(4, 'L/h'), **capacity),
        solver(
            'share',
            given('out', tank.drain),
            solve_for(local.out.actual_rate),
            constraint(local.out.actual_rate <= ifelse(tank.mode > 0, q(2, 'L/h'), tank.other)),
            maximize(local.out.actual_rate),
        ),
        event('tick', after(q(1, 'h'), assign(this.other, this.other + q(1, 'L/h')), start(this.tick))),
    )
    b.setup(start(tank.tick))
    return b.finish()


SOLVER = ('tank.share', 'tank')  # the part and the owner of the entries of the solver's answers


def answering(hits, restored=False):
    """The run of `conditional` stopped at the `hits`-th firing of its event, or made again from its
    checkpoint there."""
    program, configuration = conditional(), Configuration(Request(12))
    live = Run(Plan.of(program, configuration), [Breakpoint('tank.tick.step[0]')])
    stop = live.run()
    for _ in range(hits - 1):
        stop = live.resume()
    assert isinstance(stop, Checkpoint)
    return Run.restored(Plan.of(program, configuration), stop) if restored else live


def answered(trace, part, owner):
    """The branch inputs of the last answer of a solver, by a scan of a trace."""
    return next(
        (
            entry.detail('reads')
            for entry in reversed(trace)
            if entry.kind in ('solve', 'solver_reads') and entry.part == part and entry.owner == owner
        ),
        None,
    )


def rebuilt(live, store):
    """The new instance of the set of a store, which leaves its instance and is built again at the
    time of the run, as at a moment that touches it (`Ways.restart_at_moment`)."""
    ways = live.ways
    key = ways.set_of[store]
    connected = ways.sets[key][0]
    values = ways.retire({key}, live.now)
    (way,) = ways.build([connected], values, live.now)
    return way


# ---- the totals of the trace -------------------------------------------------------------------------


def test_the_moves_of_a_stock_are_the_total_that_a_scan_of_the_trace_gives():
    live = at(MOVES, 'yard.work.step[3]')
    trace = list(live.recorder.trace)
    assert [entry.kind for entry in trace].count('move') == 5
    for name in STOCKS:
        assert live.books.moved(name) == scanned(trace, name)
    assert live.books.moved('yard.a') == 0.0 + 0.1 + 0.2 + 0.7
    assert live.books.moved('yard.c') == 0.0 + 0.2 + 0.3  # a move from a stock to itself moves nothing
    assert live.recorder.started() == started(trace)


def test_the_books_and_the_index_of_the_histories_read_no_trace():
    live = at(MOVES, 'yard.work.step[3]')
    expected = {name: scanned(live.recorder.trace, name) for name in STOCKS}
    live.recorder.trace = Unread(live.recorder.trace)
    assert {name: live.books.moved(name) for name in STOCKS} == expected
    live.recorder._prepare_histories()
    # A solver whose set is built again reads the branch inputs of its last answer, in a run and in a
    # run made again from a checkpoint.
    for live in (answering(5), answering(5, restored=True)):
        trace = list(live.recorder.trace)
        part, owner = SOLVER
        before = answered(trace, part, owner)
        assert before is not None and [entry.kind for entry in trace].count('solve') == 1
        live.recorder.trace = Unread(trace)
        way = rebuilt(live, 'tank.water')
        assert way.method == DECLARED
        assert len(live.recorder.trace) == len(trace)  # the same answer, with the same branch inputs
        assert live.recorder.answered(part, owner) == before


def test_the_entries_that_a_failed_commit_takes_back_leave_the_totals():
    live = at(MOVES, 'yard.work.step[1]')
    recorder = live.recorder
    before = list(recorder.trace)
    totals = {name: live.books.moved(name) for name in STOCKS}
    recorder.entry(1.0, 'move', 'o', amount=0.3, source='yard.b', destination='yard.c')
    recorder.entry(1.0, 'solve', 'p.s', 'p', reads=('a',))
    recorder.entry(1.0, 'start', 'yard.batch', 'yard.batch#9')
    recorder.entry(1.0, 'move', 'o', amount=0.4, source='yard.c', destination='yard.a')
    recorder.entry(1.0, 'solver_reads', 'p.s', 'p', reads=('a', 'b'))
    assert live.books.moved('yard.c') == scanned(recorder.trace, 'yard.c') != totals['yard.c']
    assert 'yard.batch#9' in recorder.started()
    assert recorder.answered('p.s', 'p') == answered(recorder.trace, 'p.s', 'p') == ('a', 'b')
    recorder.take_back(len(before) + 2)
    assert list(recorder.trace) == [*before, *recorder.trace[-2:]]
    assert live.books.moved('yard.c') == scanned(recorder.trace, 'yard.c')
    assert recorder.started() == started(before)
    assert recorder.answered('p.s', 'p') == answered(recorder.trace, 'p.s', 'p') == ('a',)
    recorder.take_back(len(before))
    assert list(recorder.trace) == before
    assert {name: live.books.moved(name) for name in STOCKS} == totals
    assert recorder.answered('p.s', 'p') is None


def test_a_run_from_a_checkpoint_has_the_totals_of_its_trace():
    live = machine(MOVES, Breakpoint('yard.work.step[2]'))
    checkpoint = live.run()
    model = compile_text(MOVES, UNITS)
    again = Run.restored(Plan.of(model.program, model.configuration), checkpoint)
    trace = list(again.recorder.trace)
    assert trace == list(live.recorder.trace)
    assert [entry.kind for entry in trace].count('move') == 3
    for name in STOCKS:
        assert again.books.moved(name) == scanned(trace, name)
    assert again.recorder.started() == started(trace)
    record = again.resume()
    assert record.failure is None
    for name in STOCKS:
        assert again.books.moved(name) == scanned(again.recorder.trace, name)
    assert first_difference(record, machine(MOVES).run()) is None
    # A solver whose set each firing builds again: the run from each checkpoint is the run that did
    # not stop.
    again = answering(3, restored=True)
    assert again.recorder.answered(*SOLVER) == answered(list(again.recorder.trace), *SOLVER)
    record = again.resume()
    while isinstance(record, Checkpoint):
        record = again.resume()
    assert record.failure is None
    assert again.recorder.answered(*SOLVER) == answered(list(again.recorder.trace), *SOLVER)
    assert first_difference(record, Run(Plan.of(conditional(), Configuration(Request(12)))).run()) is None


def test_a_projection_keeps_totals_of_its_own():
    live = at(MOVES, 'yard.work.step[2]')
    totals = {name: live.books.moved(name) for name in STOCKS}
    owners = live.recorder.started()
    view = live.recorder.projection()
    view.entry(2.0, 'move', 'o', amount=0.9, source='yard.a', destination='yard.b')
    view.entry(2.0, 'start', 'yard.batch', 'yard.batch#9')
    view.entry(2.0, 'solve', 'p.s', 'p', reads=('a',))
    assert view.moved('yard.a') == scanned(view.trace, 'yard.a') != totals['yard.a']
    assert view.started() == owners | {'yard.batch#9'}
    assert view.answered('p.s', 'p') == ('a',)
    assert {name: live.books.moved(name) for name in STOCKS} == totals
    assert live.recorder.started() == owners
    assert live.recorder.answered('p.s', 'p') is None


# ---- the last problem of a declared solver ------------------------------------------------------------


def tapering():
    """Two tanks that fill toward 10 L at `(10 L - water) / 1 h`, each at most 6 L/h, under one limit
    of 8 L/h on the sum, which a provider's solver shares: its requests follow its tanks, so it is
    solved at the trial states of each step."""
    b = Builder(UNITS)
    tanks = [
        b.entity(
            f'tank{k}',
            value('water', 'L', 0, lower=0),
            flow(
                'fill',
                SOURCE,
                this.water,
                request=formula((q(10, 'L') - this.water) / q(1, 'h')),
                capacity=q(6, 'L/h'),
            ),
        )
        for k in range(2)
    ]
    rates = [getattr(local, f'f{k}').actual_rate for k in range(2)]
    b.entity(
        'provider',
        solver(
            'share',
            *[given(f'f{k}', tank.fill) for k, tank in enumerate(tanks)],
            *[solve_for(rate) for rate in rates],
            constraint(rates[0] + rates[1] <= q(8, 'L/h')),
        ),
    )
    return b.finish()


def switching():
    """A tank of 4 L that drains at 2 L/h while it holds more than 2 L and at 1 L/h after, by a capacity
    of its drain that reads it through a branch, under a solver that shares the drain: its problem is
    the same at each state of a branch, at any time."""
    b = Builder(UNITS)
    tank = named('tank')
    b.entity(
        'tank',
        value('water', 'L', 4, lower=0),
        flow(
            'drain',
            this.water,
            SINK,
            request=q(4, 'L/h'),
            capacity=formula(ifelse(tank.water > q(2, 'L'), q(2, 'L/h'), q(1, 'L/h'))),
        ),
        solver(
            'share',
            given('out', tank.drain),
            solve_for(local.out.actual_rate),
            maximize(local.out.actual_rate),
        ),
    )
    return b.finish()


def clocked():
    """A tank that drains at what a solver allows, 4 L/h less 1 L/h for each hour: a relation of the
    solver that reads the time, which is all that moves in its problem."""
    b = Builder(UNITS)
    tank = named('tank')
    b.entity(
        'tank',
        value('water', 'L', 10, lower=0),
        flow('drain', this.water, SINK, request=q(5, 'L/h')),
        solver(
            'share',
            given('out', tank.drain),
            solve_for(local.out.actual_rate),
            constraint(local.out.actual_rate <= q(4, 'L/h') - t * q(1, 'L/h/h')),
            maximize(local.out.actual_rate),
        ),
    )
    return b.finish()


def solving(horizon=1, program=tapering):
    return Run(Plan.of(program(), Configuration(Request(horizon))))


def made_again(mode=1, moving=False):
    """The run of `conditional` to just after its 30th firing: 31 sets of the solver, one after the
    other."""
    return Run(Plan.of(conditional(mode, moving), Configuration(Request(30.5))))


@pytest.fixture
def formed(monkeypatch):
    """The number of problems that a former forms, and the number that a way asks for."""
    counts = Counter()
    problem, asked = Former.problem, _DeclaredSolver._formed

    def counted(self, *args):
        counts['formed'] += 1
        return problem(self, *args)

    def counted_asked(self, *args):
        counts['asked'] += 1
        return asked(self, *args)

    monkeypatch.setattr(Former, 'problem', counted)
    monkeypatch.setattr(_DeclaredSolver, '_formed', counted_asked)
    return counts


def way_of(live, store='tank0.water'):
    """The instance of the solver's set in a run."""
    way = live.ways.instance_of(store)
    assert way.method == MOVING_DECLARED
    return way


def flags(way):
    return np.zeros(len(way.stores), dtype=bool), np.zeros(len(way.stores), dtype=bool)


def test_a_solver_asked_twice_with_the_same_inputs_forms_its_problem_once(formed):
    live = solving()
    assert live.run().failure is None
    way = way_of(live)
    formed.clear()
    low, high = flags(way)
    first = way._formed(1.0, low, high)
    again = way._formed(1.0, low.copy(), high.copy())
    assert formed == {'asked': 2, 'formed': 1}
    assert again[2] == first[2] and again[1] is first[1] and again[3] == first[3]
    assert way.former.formed.made is first
    assert deepcopy(way.former.formed) is None  # a copy of a former forms its own problem


def test_a_solver_forms_its_problem_again_where_an_input_changed(formed):
    live = solving()
    assert live.run().failure is None
    way = way_of(live)
    low, high = flags(way)
    first = way._formed(1.0, low, high)
    formed.clear()
    held = low.copy()
    held[0] = True
    assert way._formed(1.0, held, high)[2] != first[2]  # other flags
    assert way._formed(1.0, low, high)[2] == first[2]  # the last problem is that of the other flags
    assert formed['formed'] == 2
    # A trial state, not a state that the way accepts, has a problem of its own (here none yet); the
    # problem of an accepted state stays, and serves again.
    way.former.problems.pop(False, None)
    way.former.accepted = False
    trial = way._formed(1.0, low, high)
    assert way._formed(1.0, low, high) is trial
    way.former.accepted = True
    last = way._formed(1.0, low, high)
    assert formed['formed'] == 3 and last[2] == first[2]
    # Another time, at which each value that the problem reads is the same: the run is at its end, and
    # its tanks are at their levels there.
    at_first = way._formed(0.75, low, high)
    assert formed['formed'] == 3 and at_first is last
    live.plan.structure.append((DEFINED, None))  # a change of the structure of the plan
    way._formed(0.75, low, high)
    assert formed['formed'] == 4
    # A value that the problem reads changes: the level of a tank, which its request follows.
    assert _at_level(way, 'tank0.water', 1.0)[2] != at_first[2]
    assert formed['formed'] == 5
    _at_level(way, 'tank0.water', 1.0)
    assert formed['formed'] == 5
    _at_level(way, 'tank0.water', 1.5)
    assert formed['formed'] == 6


def _at_level(way, name, level, at=0.75):
    """The problem that a way forms at time `at` at a trial state with one of its stores at a level."""
    low, high = flags(way)
    state = np.array(way.y, dtype=float)
    state[list(way.stores).index(name)] = level
    way.trial = way._held(state)
    try:
        return way._formed(at, low, high)
    finally:
        way.trial = None


def test_a_solver_asked_at_two_times_with_the_same_values_forms_its_problem_once(formed):
    live = solving(2, switching)
    assert live.run().failure is None
    way = way_of(live, 'tank.water')
    way.former.problems.clear()  # a former that has formed no problem yet
    formed.clear()
    first = _at_level(way, 'tank.water', 1.5, 0.25)
    again = _at_level(way, 'tank.water', 1.0, 0.5)  # another time and another level, on one branch
    assert formed == {'asked': 2, 'formed': 1}
    assert again is first
    # The segment holds the other branch of the capacity: another problem.
    (switch,) = way.region.signs
    way.region.set({switch: 1}, way.region.rows)
    assert _at_level(way, 'tank.water', 3.0, 0.5)[2] != first[2]
    assert formed['formed'] == 2


def test_a_solver_whose_problem_reads_the_time_forms_it_again_at_another_time(formed):
    live = solving(1, clocked)
    assert live.run().failure is None
    way = way_of(live, 'tank.water')
    low, high = flags(way)
    formed.clear()
    first = way._formed(0.25, low, high)
    assert way._formed(0.25, low, high) is first  # at its own time
    assert way._formed(0.5, low, high)[2] != first[2]
    assert formed == {'asked': 3, 'formed': 2}


@pytest.fixture
def built(monkeypatch):
    """The number of sets of a declared solver that are made: each has a former of its own."""
    counts = Counter()
    made = Former.__init__

    def counted(self, *args, **kwargs):
        counts['built'] += 1
        made(self, *args, **kwargs)

    monkeypatch.setattr(Former, '__init__', counted)
    return counts


@pytest.mark.parametrize(('moving', 'method', 'problems'), [(False, DECLARED, 1), (True, MOVING_DECLARED, 2)])
def test_a_set_that_is_made_again_keeps_the_problem_of_its_solver(moving, method, problems, formed, built):
    """Each firing builds the set again, and the problem reads nothing that a firing changes: the 31
    sets form it one time, and a set that moves forms one at a state that it accepts and one at a
    trial state."""
    live = made_again(moving=moving)
    assert live.run().failure is None
    assert live.ways.instance_of('tank.water').method == method
    assert built['built'] == 31 and formed['asked'] >= 31
    assert formed['formed'] == problems


def test_a_set_that_is_made_again_forms_again_a_problem_that_changed(formed, built):
    """The problem reads `other`, which each firing raises: each set forms its own problem."""
    live = made_again(mode=0)
    assert live.run().failure is None
    assert built['built'] == 31
    assert formed['formed'] == formed['asked'] == 31


def test_a_set_that_is_made_again_forms_again_where_its_set_or_the_plan_changed(formed):
    live = answering(3)
    ways = live.ways
    formed.clear()
    rebuilt(live, 'tank.water')
    assert formed == {'asked': 1}  # the problem of the set that left
    live.plan.structure.append((DEFINED, 'tank.mode'))  # a definition: a change of the plan
    rebuilt(live, 'tank.water')
    assert formed == {'asked': 2, 'formed': 1}
    # Another set of the solver: one that reads one more name.
    key = ways.set_of['tank.water']
    connected = ways.sets[key][0]
    values = ways.retire({key}, live.now)
    other = replace(connected, reads=connected.reads | {'tank.water'})
    assert other != connected
    ways.build([other], values, live.now)
    assert formed == {'asked': 3, 'formed': 2}
    # A set that leaves and is not among the sets that the next build makes leaves no problem.
    values = ways.retire({ways.set_of['tank.water']}, live.now)
    ways.build([], values, live.now)
    ways.build([other], values, live.now)
    assert formed == {'asked': 4, 'formed': 3}


def test_a_run_from_a_checkpoint_of_sets_made_again_is_the_run_that_did_not_stop(monkeypatch):
    """The kept problem is not in a checkpoint: each checkpoint has the same bytes in the run that
    keeps and in the run that forms each problem again, and each run from a checkpoint gives the
    record of the run that did not stop."""

    def stops():
        program, configuration = conditional(), Configuration(Request(12))
        live = Run(Plan.of(program, configuration), [Breakpoint('tank.tick.step[0]')])
        found, stop = [], live.run()
        while isinstance(stop, Checkpoint):
            found.append(dumps(stop))
            stop = live.resume()
        assert stop.failure is None
        return found, stop

    kept, record = stops()
    monkeypatch.setattr(failures, 'FAST_PATHS_CHECKED', True)
    assert stops()[0] == kept
    monkeypatch.setattr(failures, 'FAST_PATHS_CHECKED', False)
    for raw in kept[::4]:
        again = Run.restored(Plan.of(conditional(), Configuration(Request(12))), loads(raw))
        resumed = again.resume()
        while isinstance(resumed, Checkpoint):
            resumed = again.resume()
        assert first_difference(record, resumed) is None


def test_a_run_of_a_solver_at_trial_states_forms_fewer_problems_than_it_is_asked_for(formed):
    assert solving().run().failure is None
    assert 0 < formed['formed'] < formed['asked']


# The runs of a solver at trial states: a problem that follows the tanks, one that holds on each branch
# of a capacity, and one that reads the time; and of the sets of a solver that each firing of an event
# builds again, held and moving.
RUNS = [
    (tapering, 1),
    (switching, 2),
    (clocked, 1),
    (conditional, 30.5),
    (lambda: conditional(moving=True), 30.5),
]


@pytest.mark.parametrize(
    ('program', 'horizon'), RUNS, ids=['tapering', 'switching', 'clocked', 'made_again', 'made_again_moving']
)
def test_the_run_that_keeps_the_problem_and_the_run_that_forms_each_again_agree(
    program, horizon, formed, monkeypatch
):
    kept = solving(horizon, program).run()
    asked = formed['asked']
    assert formed['formed'] < asked
    formed.clear()
    monkeypatch.setattr(failures, 'FAST_PATHS_CHECKED', True)
    again = solving(horizon, program).run()
    assert again.failure is None and first_difference(kept, again) is None
    assert formed['formed'] == formed['asked'] == asked


def test_the_checked_run_refuses_a_kept_problem_that_is_not_the_problem(monkeypatch):
    live = solving()
    assert live.run().failure is None
    way = way_of(live)
    low, high = flags(way)
    problem, arrays, _, traced = way._formed(1.0, low, high)
    way.former.formed.made = (problem, arrays, 'another digest', traced)
    assert way._formed(1.0, low, high)[2] == 'another digest'  # the run that keeps trusts what it kept
    monkeypatch.setattr(failures, 'FAST_PATHS_CHECKED', True)
    with pytest.raises(InternalFault):
        way._formed(1.0, low, high)
