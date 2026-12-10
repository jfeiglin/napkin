"""The reads of one time evaluate a pending step one time.

A method whose rates move reads its pending step through its dense output: the level of a store
(`level_at`, `incoming_level`), the rate of a flow (`rate_at`), the rates of the legs
(`incoming_rates`), the answers that a set publishes (`answers_at`), the amount that a leg carried
(`_pending_amount`) and the state that the books take (`commit_through`). A moment reads many of
them at its time, one store, one flow or one leg each. Each read evaluated the whole vector again:
the state of every store for one level, the amounts of every leg for one amount, and the settings
and the network of the set for one rate. The answers that a set publishes and the state that the
books take evaluated the dense output again beside the reads of the same time. And a rate found its
row with a search of a list.

The rule (`way.MovingTransfers`): the last state that a dense output gave is kept, by the output and
the time (`_dense`), and each read of the state of a step takes it there. The last amounts of the
legs are kept, by the output and the two ends (`_amounts`). On Sparse and Component, the last answer
of the network to a read of the rates is kept, by the time, the state and what the set decided
(`Sparse._read_values`). Each is read-only, and no checkpoint holds them. A read at another time, of
another step or after another decision evaluates again. A set that follows the steps of another way
(a set with no stores whose settings read the rates of another set) evaluates its rates at each read:
what it reads can change with no change of that key. A declared solver whose problem moves forms and
solves its problem one time for the reads of one time (S7, S9), and each read reads what the problem
reads of the run again (`Former.same`).

The three methods that move, each on a small program that an event stops at 1 h, inside a step: the
sparse integrator on a step of its solver, the component on a closed form, and a declared solver
whose problem moves on its segment. The checked run (`failures.FAST_PATHS_CHECKED`) evaluates each
read of the rates and compares it with the kept answer.
"""

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from napkin.engine import failures
from napkin.engine.failures import InternalFault
from napkin.engine.timeline import Plan, Run, dumps
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint, Checkpoint
from tests.engine.resume_parity import first_difference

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
# The tanks, and an event at 2 h whose stage reads two rates of the tanks.
WATCHED = TANKS.replace(
    'yard.pause.start()\n',
    """    seen: L/h = 0 L/h
    look = event():
        after 2 h:
            this.seen = this.ab.actual_rate + this.out.actual_rate
yard.pause.start()
yard.look.start()
""",
)
# And a set with no stores that follows the tanks: its request reads the two rates of the tanks.
FOLLOWED = WATCHED.replace(
    'yard.pause.start()\n',
    """other:
    flow mirror: SOURCE -> SINK
        request = formula(yard.ab.actual_rate + yard.out.actual_rate)
        capacity = 100 L/h
yard.pause.start()
""",
)
# At 1 h, inside a step of the set, a stage reads a level and a published rate of the set.
LOOK = {
    text: text.replace(
        '    pause = event():\n        after 1 h\nyard.pause.start()\n',
        f"""    seen: L/h = 0 L/h
    look = event():
        after 1 h:
            this.seen = this.{flow}.actual_rate + this.{store} / (1 h)
yard.look.start()
""",
    )
    for text, flow, store in ((TANKS, 'ab', 'b'), (SOLVED, 'out', 'a'))
}


def stopped(method, text=None):
    """(the run of the method stopped at 1 h, the way of its set)."""
    found, output = CASES[method]
    model = compile_text(found if text is None else text, UNITS)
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


def callers(monkeypatch, cls, name):
    """The instance of each call of the method `name` of the class, from now on."""
    calls, original = [], getattr(cls, name)

    def call(self, *args, **kwargs):
        calls.append(self)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(cls, name, call)
    return calls


def rates(way):
    """The names of the rates that the way gives (`rate_at`)."""
    return [f'{flow}.actual_rate' for flow in way.flows]


def read_all(way, t):
    """Each read of the rates of the way at time t, one time: the rate of each flow (`rate_at`), the
    rate of each leg (`incoming_rates`) and the answers that it publishes (`answers_at`)."""
    leg = way.incoming_rates(t)
    return (
        [way.rate_at(name, t) for name in rates(way)],
        [leg(name) for name in way.leg_rows],
        way.answers_at(t, True, None),
    )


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


@pytest.mark.parametrize('method', ['component', 'sparse'])
def test_the_rates_of_one_time_evaluate_the_network_one_time(method, monkeypatch):
    run, way = stopped(method)
    t, solution = run.now, way.pending.solution
    with way._reading_rates():
        primary, carried = way.values(t, np.array(solution(t), dtype=float))
    expected = (
        [float(primary[way.rate_rows[name]]) for name in rates(way)],
        [float(carried[row]) for row in way.leg_rows.values()],
        dict(zip(way.answer_names(), map(float, primary))),
    )
    calls = counted(monkeypatch, type(solution), '__call__')
    evaluations = counted(monkeypatch, type(way), 'values')
    way._dense_read = way._rates_read = None  # the moment at 1 h read them already
    for _ in range(3):
        assert read_all(way, t) == expected
    assert calls == [(t,)]
    assert len(evaluations) == 1


@pytest.mark.parametrize('method', ['component', 'sparse'])
def test_a_rate_read_at_another_time_or_after_another_decision_evaluates_again(method, monkeypatch):
    run, way = stopped(method)
    t, name = run.now, rates(way)[0]
    later = 0.5 * (t + way.pending.end)
    evaluations = counted(monkeypatch, type(way), 'values')
    way._rates_read = None
    first, second = way.rate_at(name, t), way.rate_at(name, later)
    assert [way.rate_at(name, at) for at in (later, t)] == [second, first] and first != second
    # Only the last answer is kept.
    assert [at for at, _ in evaluations] == [t, later, t]
    # Other flags of the stores, and branches installed again, are another decision.
    way.lower_flags = way.lower_flags.copy()
    assert way.rate_at(name, t) == first
    way.choose(dict(way.region.signs))
    assert way.rate_at(name, t) == way.rate_at(name, t) == first
    assert len(evaluations) == 5


def test_the_rates_of_a_set_that_follows_another_way_are_evaluated_at_each_read(monkeypatch):
    run, yard = stopped('sparse', FOLLOWED)
    t, mirror = run.now, run.ways.instance_of('other.mirror')
    assert mirror.following and not mirror.stores
    evaluations = callers(monkeypatch, type(mirror), 'values')
    yard._rates_read = mirror._rates_read = None
    found = [mirror.rate_at('other.mirror.actual_rate', t) for _ in range(3)]
    assert found == [found[0]] * 3 and found[0] > 0
    # Each read of the follower evaluates its settings, and reads the two rates of the tanks, which
    # the tanks evaluate one time.
    assert evaluations.count(mirror) == 3 and evaluations.count(yard) == 1


@pytest.mark.parametrize('method', ['component', 'sparse'])
def test_a_kept_answer_that_differs_from_the_answer_now_stops_the_checked_run(method, monkeypatch):
    run, way = stopped(method)
    t, name = run.now, rates(way)[0]
    monkeypatch.setattr(failures, 'FAST_PATHS_CHECKED', True, raising=False)
    evaluations = counted(monkeypatch, type(way), 'values')
    way._rates_read = None
    first = way.rate_at(name, t)
    assert [way.rate_at(name, t) for _ in range(2)] == [first, first]
    assert len(evaluations) == 3  # the checked run evaluates each read and compares
    # Settings that give other values, which no key of the kept answer follows: the checked run
    # stops at the next read.
    settings = way.settings
    monkeypatch.setattr(way, 'settings', lambda *args, **kwargs: 2 * settings(*args, **kwargs))
    with pytest.raises(InternalFault):
        way.rate_at(name, t)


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
    # The amounts of the legs at a later time of the step, which a read keeps.
    t = 0.5 * (way.amounts.through + way.pending.end)
    assert way.amounts.single is None
    assert not way._pending_amounts(t).flags.writeable
    kept = {'_dense_read'}
    if method != 'moving_declared':
        assert not way._amount_read[3].flags.writeable
        way.rate_at(rates(way)[0], run.now)
        assert not any(found.flags.writeable for found in way._rates_read[2:4])
        kept |= {'_amount_read', '_rates_read'}
    saved, derived = type(way).state()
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


@pytest.mark.parametrize('method', sorted(CASES))
def test_a_moment_that_reads_a_level_and_a_published_rate_evaluates_the_step_one_time(method, monkeypatch):
    """The moment at 1 h, inside a step: the set publishes its answers at 1 h (`answers_at`), the
    books take the step through 1 h (`commit_through`), and a stage reads a level of the set and a
    rate that it published."""
    text, _ = CASES[method]
    output = type(stopped(method)[1].pending.solution)
    original, times = output.__call__, []

    def call(self, t, *args, **kwargs):
        if np.ndim(t) == 0:
            times.append(float(t))
        return original(self, t, *args, **kwargs)

    monkeypatch.setattr(output, '__call__', call)
    model = compile_text(LOOK[text], UNITS)
    run = Run(Plan.of(model.program, replace(model.configuration, method=method)))
    record = run.run()
    assert record.failure is None and run.ways.instance_of('yard.a').method == method
    assert times.count(1.0) == 1


@pytest.mark.parametrize('method', ['component', 'sparse'])
def test_the_kept_rates_and_the_rates_made_again_give_one_run(method, monkeypatch):
    """The tanks, stopped at 1 h and resumed to 6 h, with the set that follows them (the component
    cannot hold a set with no stores): with the kept answers to the reads of the rates, and with each
    read made again and compared."""
    text = FOLLOWED if method == 'sparse' else WATCHED

    def outcome():
        model = compile_text(text, UNITS)
        configuration = replace(model.configuration, method=method)
        run = Run(Plan.of(model.program, configuration), (Breakpoint('yard.pause.step[0]'),))
        stop = run.run()
        assert isinstance(stop, Checkpoint) and stop.stop.t == 1
        saved = dumps(stop)
        record = run.resume()
        assert record.failure is None
        return record, saved

    kept = outcome()
    monkeypatch.setattr(failures, 'FAST_PATHS_CHECKED', True, raising=False)
    again = outcome()
    assert first_difference(kept[0], again[0]) is None
    assert kept[1] == again[1]


def test_no_file_of_the_engine_finds_the_row_of_a_rate_with_a_search_of_a_list():
    found = [
        str(path.relative_to(ENGINE))
        for path in sorted(ENGINE.rglob('*.py'))
        if 'recorded.index(' in path.read_text(encoding='utf-8')
    ]
    assert not found
