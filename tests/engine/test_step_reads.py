"""The reads of one time evaluate a pending step one time.

A method whose rates move reads its pending step through its dense output: the level of a store
(`level_at`, `incoming_level`), the rate of a flow (`rate_at`), the amount that a leg carried
(`_pending_amount`). A moment reads many of them at its time, one store, one flow or one leg each.
Each read evaluated the whole vector again: the state of every store for one level, the amounts of
every leg for one amount. And a rate found its row with a search of a list.

The rule (`way.MovingTransfers`): the last state that a dense output gave is kept, by the output and
the time (`_dense`), and so are the last amounts of the legs, by the output and the two ends
(`_amounts`). They are read-only, and no checkpoint holds them. A read at another time, or of another
step, evaluates again.

The three methods that move, each on a small program that an event stops at 1 h, inside a step: the
sparse integrator on a step of its solver, the component on a closed form, and a declared solver
whose problem moves on its segment.
"""

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from napkin.engine.timeline import Plan, Run
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint

ENGINE = Path(__file__).resolve().parents[2] / 'napkin' / 'engine'
UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}
TANKS = """scenario "Two tanks"
    horizon 6 h
yard:
    a: L = 10 L in [0,]
    b: L = 1 L in [0,]
    flow ab: this.a -> this.b
        request = formula(this.a / (5 h))
    flow out: this.b -> SINK
        request = formula(this.b / (2 h))
    pause = event():
        after 1 h
yard.pause.start()
"""
SOLVED = """scenario "A solver"
    horizon 6 h
yard:
    a: L = 10 L in [0, 20]
    flow out: this.a -> SINK
        request = 4 L/h
    plan = solver:
        solve_for:
            this.out.actual_rate
        constraints:
            this.out.actual_rate <= this.a / (2 h)
    pause = event():
        after 1 h
yard.pause.start()
"""
# The method, the text of its program, and the class of the dense output of its step at 1 h.
CASES = {
    'sparse': (TANKS, '_Solution'),
    'component': (TANKS, 'MatrixExponential'),
    'moving_declared': (SOLVED, 'OdeSolution'),
}


def stopped(method):
    """(the run of the method stopped at 1 h, the way of its set)."""
    text, output = CASES[method]
    model = compile_text(text, UNITS)
    configuration = replace(model.configuration, method=method)
    run = Run(Plan.of(model.program, configuration), (Breakpoint('yard.pause.step[0]'),))
    run.run()
    way = run.ways.instance_of('yard.a')
    assert way.method == method and run.now == 1
    assert type(way.pending.solution).__name__ == output
    assert way.pending.start < run.now < way.pending.end
    return run, way


def counted(monkeypatch, cls, name):
    """The arguments of each call of the method `name` of the class, from now on."""
    calls, original = [], getattr(cls, name)

    def call(self, *args, **kwargs):
        calls.append(args)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(cls, name, call)
    return calls


def rates(way):
    """The names of the rates that the way gives (`rate_at`)."""
    return [f'{flow}.actual_rate' for flow in way.flows]


@pytest.mark.parametrize('method', sorted(CASES))
def test_the_levels_and_the_rates_of_one_time_evaluate_the_step_one_time(method, monkeypatch):
    run, way = stopped(method)
    t, solution = run.now, way.pending.solution
    expected = np.array(solution(t), dtype=float)
    calls = counted(monkeypatch, type(solution), '__call__')
    way._dense_read = None  # the moment at 1 h read its state already
    for _ in range(3):
        for store in way.stores:
            assert way.level_at(store, t) == expected[way.place[store]]
            assert way.incoming_level(store, t) == expected[way.place[store]]
        found = [way.rate_at(name, t) for name in rates(way)]
        assert all(np.isfinite(found))
    assert calls == [(t,)]


@pytest.mark.parametrize('method', sorted(CASES))
def test_a_read_at_another_time_evaluates_the_step_again(method, monkeypatch):
    run, way = stopped(method)
    t, solution = run.now, way.pending.solution
    later = 0.5 * (t + way.pending.end)
    store = way.stores[0]
    first, second = float(solution(t)[0]), float(solution(later)[0])
    assert first != second
    calls = counted(monkeypatch, type(solution), '__call__')
    way._dense_read = None  # the moment at 1 h read its state already
    assert [way.level_at(store, at) for at in (t, later, later, t)] == [first, second, second, first]
    # Only the last state is kept.
    assert calls == [(t,), (later,), (t,)]


@pytest.mark.parametrize('method', sorted(CASES))
def test_the_state_that_is_kept_is_read_only_and_no_checkpoint_holds_it(method):
    run, way = stopped(method)
    way.level_at(way.stores[0], run.now)
    solution, at, state = way._dense_read
    assert solution is way.pending.solution and at == run.now
    assert not state.flags.writeable
    saved, derived = type(way).state()
    kept = {'_dense_read'} | ({'_amount_read'} if hasattr(way, '_transfer_amount') else set())
    assert kept <= derived and not kept & set(saved)


@pytest.mark.parametrize('method', sorted(CASES))
def test_the_amounts_of_the_legs_at_one_time_are_made_one_time(method, monkeypatch):
    """After 1 h, the books of the way hold the amounts to 1 h (`amounts.through`), and the amount of
    a leg at a later time of the step is the part of the step from there (`_pending_amount`)."""
    run, way = stopped(method)
    solution, through = way.pending.solution, way.amounts.through
    assert through == run.now
    t = 0.5 * (through + way.pending.end)
    rows = sorted(way.leg_rows.values())
    if method == 'moving_declared':
        calls = counted(monkeypatch, type(solution), '__call__')  # its state holds the amounts
    else:
        calls = counted(monkeypatch, type(way), '_transfer_amount')
    found = [[way._pending_amount(row, t) for row in rows] for _ in range(3)]
    assert len(calls) == 1
    if method == 'moving_declared':
        expected = [solution(t)[len(way.stores) + row] for row in rows]
    else:
        expected = [way._transfer_amount(solution, through, t)[row] for row in rows]
    assert found == [expected] * 3 and all(amount > 0 for amount in expected)


def test_no_file_of_the_engine_finds_the_row_of_a_rate_with_a_search_of_a_list():
    found = [
        str(path.relative_to(ENGINE))
        for path in sorted(ENGINE.rglob('*.py'))
        if 'recorded.index(' in path.read_text(encoding='utf-8')
    ]
    assert not found
