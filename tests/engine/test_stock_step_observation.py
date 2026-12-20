"""A stock gets one trajectory per accepted Radau step. A step ends at each moment, and a stop gives the
booked prefix of the incoming step."""

import math
from dataclasses import replace

import pytest

from napkin.engine.field import at_start
from napkin.engine.timeline import Plan, Run, dumps, loads, resume, saved
from napkin.engine.timeline.moment import Tx, _Savepoint
from napkin.engine.timeline.record import requested
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint
from napkin.program.config import Request
from napkin.program.record import Entry, Key, Unavailable

WATER = Key('tank', ('water',))
PULSE = Key('tank', ('pulse',))
SOURCE = """scenario "A tank observed during a solver step"
    horizon 2 h
tank:
    water: L = 10 L
    pulse = 0
    on = 1
    flow fill: SOURCE -> this.water
        request = formula(this.on * (1 L/h + t * 1 L/h/h))
    flow drain: this.water -> SINK
        request = formula(this.on * (0.5 L/h + t * 0.25 L/h/h))
    tick = event():
        after 1 h:
            this.pulse = 1
            this.pause.start()
    pause = event():
        after 0 h
tank.tick.start()
"""


def on_sparse(source):
    """The compiled model of a source, whose run uses the sparse integrator (`Configuration.method`)."""
    model = compile_text(source, {'L': {'volume': 1}, 'h': {'time': 1}})
    return replace(model, configuration=replace(model.configuration, method='sparse'))


@pytest.fixture
def model():
    return on_sparse(SOURCE)


def test_a_projection_shares_the_raw_lists_that_it_does_not_change(model):
    run = Run(Plan.of(model.program, model.configuration))
    at_start(run)
    recorder = run.recorder
    recorder.add_pieces('tank.water', [(0.0, 10.0, 0.0)])
    view = recorder.projection()
    assert view.pieces['tank.water'] is recorder.pieces['tank.water']
    mark = view.savepoint(('tank.water',), (), None)
    view.add('tank.water', 1.0, 12.0, 0.0)
    view.discard(mark)
    view.add_pieces('tank.water', [(1.5, 13.0, 0.0)])
    assert recorder.pieces['tank.water'] == [(0.0, 10.0, 0.0)]
    assert view.pieces['tank.water'] == [(0.0, 10.0, 0.0), (1.5, 13.0, 0.0)]


def test_projected_first_step_has_its_own_raw_and_assembled_history(model):
    run = Run(Plan.of(model.program, model.configuration))
    at_start(run)
    way = run.ways.instance_of('tank.water')
    way.last_step = 1
    way.make_next()  # a read makes no step: the run makes it between two moments (`Run.ahead`)
    end = way.peek()
    first, second = end / 4, end / 2
    run.now = first
    way.commit_through(first)  # the books of the arrival (`Ways.accept_incoming`), before its stop
    live_raw = tuple(run.recorder.pieces.get('tank.water', ()))
    live_histories = dict(run.recorder._histories)
    for at in (first, second):
        run.now = at
        way.commit_through(at)
        view, _ = saved.at_stop(run)
        assert view is not run.recorder and way.recorded_through is None
        observation = view.record(at, pause=Entry(at, 0, 'pause', ''), ongoing=True)
        projected = observation.history(WATER).pieces
        assert projected[-1] == view._histories['tank.water'].pieces[-1]
        assert projected[-1].curve.length == end
        assert projected[-1].at(at) == pytest.approx(way.pending.solution(at)[0], rel=1e-14)
        assert isinstance(observation.value(WATER, math.nextafter(at, math.inf)), Unavailable)
        assert tuple(run.recorder.pieces.get('tank.water', ())) == live_raw
        assert run.recorder._histories == live_histories

    # Only a real write enters a live savepoint. The private observation is absent.
    tx = Tx('tank.tick#0')
    tx.writes['tank.water'] = 20
    savepoint = _Savepoint(run, tx, edited=())
    run.recorder.add('tank.water', second, 20, 0)
    assert run.recorder.pieces['tank.water'][-1] == (second, 20, 0)
    savepoint.discard()
    assert tuple(run.recorder.pieces.get('tank.water', ())) == live_raw
    way.step()
    (raw,) = run.recorder.pieces['tank.water']
    assert raw[0] == 0 and raw[2].length == end


def test_the_opening_level_survives_a_later_step_before_the_first_projection():
    # The level of a stock is a float (docs/design/decisions.md, change 37): its opening is the float of
    # its literal, which the record keeps through a projection and the step after it.
    model = on_sparse(SOURCE.replace('water: L = 10 L', 'water: L = 10.000000000000000001 L'))
    run = Run(Plan.of(model.program, model.configuration))
    at_start(run)
    way = run.ways.instance_of('tank.water')
    way.last_step = 1
    way.make_next()  # a read makes no step: the run makes it between two moments (`Run.ahead`)
    end = way.peek()
    t = end / 4
    opening = 10.0
    assert run.level('tank.water') == opening
    way.commit_through(t)
    assert run.level('tank.water', t) != opening
    view = run.recorder.projection()
    way.record_through(t, view)
    assert view.pieces['tank.water'][0][1] == opening
    way.step()
    assert run.recorder.pieces['tank.water'][0][1] == opening


def test_disk_checkpoint_exposes_only_the_accepted_stock_prefix(model, tmp_path):
    live = Run(Plan.of(model.program, model.configuration), (Breakpoint('tank.pause.step[0]'),))
    checkpoint = live.run()
    time = checkpoint.stop.t
    raw = dict(dict(dict(saved.decoded(checkpoint.saved))['recorder'])['pieces'])['tank.water']
    start, _, curve = raw[-1]
    # The incoming step ended at the moment of the stop (`Sparse.observe`).
    assert start < time <= start + curve.length
    # The step of the method gives the level at the stop: the record needs no point of its own.
    stock = checkpoint.record.history(WATER)
    assert stock.pieces[-1].curve == curve
    assert checkpoint.record.value(WATER, time) == pytest.approx(live.level('tank.water', time), rel=1e-15)
    assert isinstance(checkpoint.record.value(WATER, math.nextafter(time, math.inf)), Unavailable)

    path = tmp_path / 'inside-step.napkin'
    path.write_bytes(dumps(checkpoint))
    restored = loads(path.read_bytes())
    assert restored.record == checkpoint.record
    direct = Run(Plan.of(model.program, model.configuration)).run()
    for record in (live.resume(), resume(model.program, restored)):
        assert record == direct


def test_latest_eligible_check_on_either_side_of_each_charged_start(model):
    def run(request):
        return Run(Plan.of(model.program, replace(model.configuration, request=request))).run()

    request = Request(2, everything=False, keys=(WATER, PULSE))
    whole = run(request)
    charged = sorted(p.t for h in whole.histories if whole.manifest.names(h.key) for p in h.pieces)
    assert 1 in charged
    for budget in range(1, len(charged) + 2):
        bounded = run(replace(request, pieces=budget))
        oracle = requested(whole.within(budget), model.program)
        assert bounded == oracle
        cutoff = max(t for t in whole.manifest.check_times if sum(at < t for at in charged) <= budget)
        assert bounded.end == cutoff
        if bounded.failure:
            assert isinstance(bounded.value(WATER, bounded.end), Unavailable)
        else:
            assert bounded == whole


def test_live_and_offline_budget_cuts_of_a_moving_stock_are_identical():
    from napkin.program.artifact import value_of
    from napkin.program.canonical import value_bytes

    source = (
        SOURCE.split('    tick = event():')[0]
        + """    tick = event():
        after 0.125 h:
            this.pulse = 1
        after 0.125 h:
            this.pulse = 2
tank.tick.start()
"""
    )
    model = on_sparse(source)
    request = Request(2, everything=False, keys=(WATER, PULSE))

    def run(request):
        return Run(Plan.of(model.program, replace(model.configuration, request=request))).run()

    whole = run(request)
    postings = whole.history(PULSE).pieces
    assert [(p.t, p.value) for p in postings] == [(0, 0), (0.125, 1), (0.25, 2)]
    stock = whole.history(WATER)
    before = next(p for p in reversed(stock.pieces) if p.t < 0.125)
    assert before.curve is not None and before.t + before.curve.length >= 0.125  # it ends at the moment
    starts = sorted(p.t for h in whole.histories for p in h.pieces)
    first, second = starts.index(0.125), starts.index(0.25)
    live = run(replace(request, pieces=first))
    offline = whole.within(first)
    retrimmed = value_of(value_bytes(whole.within(second))).within(first)
    assert live.end == offline.end == 0.125
    assert value_bytes(live) == value_bytes(retrimmed) == value_bytes(offline)
    at = math.nextafter(live.end, 0)
    assert live.value(WATER, at) == pytest.approx(10 + at / 2 + 0.375 * at**2, rel=1e-12)


def test_real_posting_ends_the_moving_step_and_the_new_balance_holds():
    model = on_sparse(SOURCE.replace('this.pulse = 1', 'this.water = 20 L\n            this.on = 0'))
    record = Run(Plan.of(model.program, model.configuration)).run()
    assert record.failure is None
    stock = record.history(WATER)
    last_moving = next(p for p in reversed(stock.pieces) if p.curve)
    assert last_moving.t < 1 <= last_moving.t + last_moving.curve.length
    assert stock.at(math.nextafter(1, 0)) == pytest.approx(10.875)
    assert [stock.at(t) for t in (1, 1.5, 2)] == [20, 20, 20]
    (posting,) = [p for p in stock.pieces if p.t >= 1]
    assert posting.t == 1 and posting.rate == 0 and posting.curve is None


def test_private_prefix_uses_the_same_joint_fit_as_the_completed_step(model):
    """One stock's subdivided fit also supplies the common grid of its held neighbour."""
    import numpy as np

    from napkin.engine.continuous.loop import Step
    from napkin.engine.continuous.scipy_adapter import step_solution
    from napkin.engine.timeline.record import fitted

    start, end = 1000.0, 1000.0000001
    solution = step_solution(
        start, end, np.array([10.0, 4.0]), np.array([[0.0, 0.0, 0.0], [0.5, 0.25, 0.25]])
    )
    # A step whose books did not sample the network (`CollocationRates.finish`): the record fits it
    # (`Sparse._collocated`).
    solution.samples = None
    run = Run(Plan.of(model.program, model.configuration))
    at_start(run)
    way = run.ways.instance_of('tank.water')
    way.stores = ('tank.water', 'tank.spare')
    way.kept_stores = [0, 1]
    way.atol = np.array([1e-8, 1e-8])
    way.kept_flows = []
    way.t = start
    way.pending = Step(start, end, solution, solution(end), False)
    way._history_span()
    # The step is booked through its end, as a moment books it: a record never passes the booked time.
    way.t = end

    def states(times):
        return np.array([solution(t) for t in times])

    expected = dict(zip(way.stores, fitted(states, start, end, way.atol), strict=True))
    # Each store is fitted on its own and has the pieces of a fit of that store alone. A cubic dense
    # output needs no cut: a fit cut it here only for the rounding of times near 1000 h.
    assert len(expected['tank.water']) == 1 == len(expected['tank.spare'])
    for k, name in enumerate(way.stores):
        alone = fitted(lambda times, k=k: states(times)[:, k : k + 1], start, end, way.atol[k : k + 1])
        assert alone == [expected[name]]
    at = start + 0.7 * (end - start)
    view = run.recorder.projection()
    way.record_through(at, view)
    for name, rows in expected.items():
        assert view.pieces[name] == [row for row in rows if row[0] < at]
        assert not run.recorder.pieces.get(name)
    way.record_through(end)
    for name, rows in expected.items():
        assert run.recorder.pieces[name] == rows


def test_subdivisions_at_a_late_pump_start_keep_the_first_excess_and_trace():
    """The first observation is inside a native Radau step. Absolute-time rounding
    gives the full step a different subdivision grid from the observed prefix."""
    source = """scenario "Two pipes with a late start"
    horizon 1000.00000012 h
tank:
    water: L = 4 L scale 1 L
    pump = 0
    signal = 0
    flow fill: SOURCE -> this.water
        request = formula(this.pump * (10000000 L/h + this.water * this.water / (1 L * 1 h)))
    flow bypass: SOURCE -> this.water
        request = formula(this.pump * this.water / (1 h))
    begin = event():
        after 1000 h:
            this.pump = 1
    observe = event():
        after 1000.00000007 h:
            this.signal = 1
tank.begin.start()
tank.observe.start()
"""
    model = compile_text(source, {'L': {'volume': 1}, 'h': {'time': 1}})
    request = replace(model.configuration.request, everything=False, keys=(WATER,))

    def run(budget):
        config = replace(model.configuration, request=replace(request, pieces=budget))
        return Run(Plan.of(model.program, config)).run()

    whole = run(1000)
    assert whole.failure is None
    water = whole.history(WATER)
    starts = [p.t for p in water.pieces]
    observed = next(e.t for e in whole.entries('commit', 'tank.observe.step[0]'))
    limit = sum(1 for t in starts if t < observed)
    # Before, at, and after the observation as well as the earliest unstable
    # subdivision. An early cutoff could erase the observer's commit and finish.
    for budget in (2, 3, limit - 1, limit, limit + 1):
        direct = run(budget)
        assert direct.end == max(
            t for t in whole.manifest.check_times if sum(at < t for at in starts) <= budget
        )
        assert direct == requested(whole.within(budget), model.program)
