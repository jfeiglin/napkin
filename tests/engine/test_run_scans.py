"""What a run keeps of its trace and of the last problem of a solver, so that it does not find them again.

The recorder owns the trace. It keeps, as the trace grows, the total of the amounts of the moves of
each stock and the occurrences that started (`Recorder.moved`, `Recorder.started`). A read of the
books (`Books.moved`) and the index of the histories (`Recorder._prepare_histories`) read these, not
the trace, so their cost does not grow with the run. The totals follow each change of the trace:
an entry that joins it, the entries that a failed commit takes back, the trace of a checkpoint, and
the private trace of a projection. The total of a stock is the sum of its amounts in the order of
the trace, so it is the number that a scan of the trace gives, bit for bit.

A declared solver keeps the last problem that it formed with what it read of the run to form it
(`Former.same`). Where it is asked again at the same time, with the same flags, on the same
branches, with no change of the structure of the plan, and each value that it read is the value that
it reads now, the problem is that one: it is not formed again and its digest is not made again. A
value that changed, another time or other flags form the problem again. The run that keeps the
problem and the run that forms each again and compares (`failures.FAST_PATHS_CHECKED`) give the same
record.
"""

from collections import Counter
from copy import deepcopy

import numpy as np
import pytest

from napkin.engine import failures
from napkin.engine.failures import InternalFault
from napkin.engine.timeline import Plan, Run
from napkin.engine.timeline.declared import DeclaredWay
from napkin.engine.timeline.former import Former
from napkin.engine.timeline.plan import MOVING_DECLARED
from napkin.model.compile import compile_text
from napkin.program.build import (
    SOURCE,
    Builder,
    constraint,
    flow,
    formula,
    given,
    local,
    q,
    solve_for,
    solver,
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
    """A trace that no scan may read."""

    def __iter__(self):
        raise AssertionError('a scan of the trace')


def at(text, step):
    """The run of a program, stopped before a statement."""
    live = machine(text, Breakpoint(step))
    assert isinstance(live.run(), Checkpoint)
    return live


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


def test_the_entries_that_a_failed_commit_takes_back_leave_the_totals():
    live = at(MOVES, 'yard.work.step[1]')
    recorder = live.recorder
    before = list(recorder.trace)
    totals = {name: live.books.moved(name) for name in STOCKS}
    recorder.entry(1.0, 'move', 'o', amount=0.3, source='yard.b', destination='yard.c')
    recorder.entry(1.0, 'start', 'yard.batch', 'yard.batch#9')
    recorder.entry(1.0, 'move', 'o', amount=0.4, source='yard.c', destination='yard.a')
    assert live.books.moved('yard.c') == scanned(recorder.trace, 'yard.c') != totals['yard.c']
    assert 'yard.batch#9' in recorder.started()
    recorder.take_back(len(before) + 1)
    assert list(recorder.trace) == [*before, recorder.trace[-1]]
    assert live.books.moved('yard.c') == scanned(recorder.trace, 'yard.c')
    assert recorder.started() == started(before)
    recorder.take_back(len(before))
    assert list(recorder.trace) == before
    assert {name: live.books.moved(name) for name in STOCKS} == totals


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


def test_a_projection_keeps_totals_of_its_own():
    live = at(MOVES, 'yard.work.step[2]')
    totals = {name: live.books.moved(name) for name in STOCKS}
    owners = live.recorder.started()
    view = live.recorder.projection()
    view.entry(2.0, 'move', 'o', amount=0.9, source='yard.a', destination='yard.b')
    view.entry(2.0, 'start', 'yard.batch', 'yard.batch#9')
    assert view.moved('yard.a') == scanned(view.trace, 'yard.a') != totals['yard.a']
    assert view.started() == owners | {'yard.batch#9'}
    assert {name: live.books.moved(name) for name in STOCKS} == totals
    assert live.recorder.started() == owners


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


def solving(horizon=1):
    return Run(Plan.of(tapering(), Configuration(Request(horizon))))


@pytest.fixture
def formed(monkeypatch):
    """The number of problems that a former forms, and the number that a way asks for."""
    counts = Counter()
    problem, asked = Former.problem, DeclaredWay._formed

    def counted(self, *args):
        counts['formed'] += 1
        return problem(self, *args)

    def counted_asked(self, *args):
        counts['asked'] += 1
        return asked(self, *args)

    monkeypatch.setattr(Former, 'problem', counted)
    monkeypatch.setattr(DeclaredWay, '_formed', counted_asked)
    return counts


def way_of(live):
    """The instance of the solver's set in a run."""
    way = live.ways.instance_of('tank0.water')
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
    way.former.accepted = False
    way._formed(1.0, low, high)  # at a trial state, not at a state that the way accepts
    way.former.accepted = True
    way._formed(1.0, low, high)
    assert formed['formed'] == 4
    way._formed(0.75, low, high)  # another time
    assert formed['formed'] == 5
    at_first = way._formed(0.75, low, high)
    assert formed['formed'] == 5
    live.plan.structure.append(('test', None))  # a change of the structure of the plan
    way._formed(0.75, low, high)
    assert formed['formed'] == 6
    # A value that the problem reads changes: the level of a tank, which its request follows.
    assert _at_level(way, 'tank0.water', 1.0)[2] != at_first[2]
    assert formed['formed'] == 7
    _at_level(way, 'tank0.water', 1.0)
    assert formed['formed'] == 7
    _at_level(way, 'tank0.water', 1.5)
    assert formed['formed'] == 8


def _at_level(way, name, level):
    """The problem that a way forms at a trial state with one of its stores at a level."""
    low, high = flags(way)
    state = np.array(way.y, dtype=float)
    state[list(way.stores).index(name)] = level
    way.trial = way._held(state)
    try:
        return way._formed(0.75, low, high)
    finally:
        way.trial = None


def test_a_run_of_a_solver_at_trial_states_forms_fewer_problems_than_it_is_asked_for(formed):
    assert solving().run().failure is None
    assert 0 < formed['formed'] < formed['asked']


def test_the_run_that_keeps_the_problem_and_the_run_that_forms_each_again_agree(formed, monkeypatch):
    kept = solving().run()
    asked = formed['asked']
    assert formed['formed'] < asked
    formed.clear()
    monkeypatch.setattr(failures, 'FAST_PATHS_CHECKED', True)
    again = solving().run()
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
