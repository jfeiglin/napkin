"""A moving set watches its raw requests and follows the endpoints of each pipe."""

from dataclasses import replace
from unittest.mock import Mock

import numpy as np
import pytest

from napkin.engine import read
from napkin.engine.timeline import Plan, Run, sparse
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint, Checkpoint

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}


def stopped(source, method, *events):
    model = compile_text(source, UNITS)
    plan = Plan.of(model.program, replace(model.configuration, method=method))
    run = Run(plan, tuple(Breakpoint(f'yard.{name}.step[0]') for name in events))
    assert isinstance(run.run(), Checkpoint)
    return run, model.program


DRAIN = """scenario "Watch a second flow"
    horizon 6 h
yard:
    tank: L = 30 L
    flow feed: SOURCE -> this.tank
        request = 1 L/h
    flow drain: this.tank -> SINK
        request = formula((5 - t / (1 h)) * (1 L/h))
    pause = event():
        after 1 h
yard.pause.start()
"""
SOLVER = """owner:
    plan = solver:
        inputs:
            a = yard.feed
            b = yard.drain
        solve_for:
            a.actual_rate
            b.actual_rate
"""


@pytest.mark.parametrize('method', ['component', 'sparse', 'moving_declared'])
def test_the_request_watch_observes_the_first_breach_without_advancing_the_solver(method):
    declared = method == 'moving_declared'
    run, _ = stopped(DRAIN + (SOLVER if declared else ''), method, 'pause')
    way = run.ways.instance_of('yard.tank')
    state = way.former if declared else way
    budget = way.evaluations = way.plan.numerics.max_evaluations
    if declared:
        clock = way.former.t
        way.trial = trial = np.array([26.5])
    times = set()

    def solution(t):
        assert t not in times
        times.add(t)
        return np.array([30.0 - 4 * t + t * t / 2])

    assert not state.below
    assert list(way._breaches(solution, 1, 1.1, np.array([26.5]))) == []
    assert not times
    ((at, flow, kind),) = way._breaches(solution, 1, 6, None)
    assert (flow, kind) == ('yard.drain', 'request')
    assert 5 + 1e-9 <= at <= 5 + 1e-9 + way.plan.numerics.crossing
    assert way.evaluations == budget
    assert not state.below
    if declared:
        assert way.trial is trial and way.former.t == clock


PUMP = """scenario "A single outflow and a shared inflow"
    horizon 5 h
yard:
    donor: L = 20 L
        outflow.capacity = 2 L/h
    receiver: L = 0 L
        inflow.capacity = 4 L/h
    flow pump: this.donor -> this.receiver
        request = formula(t / (1 h) * (1 L/h))
    flow second: SOURCE -> this.receiver
        request = 0 L/h
    set_cap = event():
        after 1 h:
            this.donor.outflow.capacity = 3 L/h
    pause = event():
        after 2 h
yard.set_cap.start()
yard.pause.start()
"""


@pytest.mark.parametrize('method', ['component', 'sparse'])
def test_an_exclusive_endpoint_sets_a_turn_and_a_shared_one_only_limits_sharing(method):
    run, program = stopped(PUMP, method, 'set_cap', 'pause')
    way = run.ways.instance_of('yard.pump')
    assert way.cap_turns == [2.0]
    if method == 'component':
        assert tuple(way.system.ends) == (('yard.donor', 'outflow'), ('yard.receiver', 'inflow'))
    assert isinstance(run.resume(), Checkpoint)
    assert run.ways.instance_of('yard.pump').cap_turns == [3.0]
    record = run.resume()
    assert record.failure is None
    (levels,) = read(record, program, ['yard.receiver'], [1, 2, 3, 4, 5])
    assert levels.values == pytest.approx([0.5, 2, 4.5, 7.5, 10.5])


@pytest.mark.parametrize('method', ['component', 'sparse', 'moving_declared'])
@pytest.mark.parametrize('side', ['outflow', 'inflow'])
def test_a_future_capacity_has_no_turn_until_the_stage_sets_it(side, method):
    source = PUMP.replace('        outflow.capacity = 2 L/h\n', '')
    if side == 'inflow':
        source = (
            source.replace('        inflow.capacity = 4 L/h\n', '')
            .replace('SOURCE -> this.receiver', 'this.donor -> SINK')
            .replace('this.donor.outflow.capacity', 'this.receiver.inflow.capacity')
        )
    if method == 'moving_declared':
        source += SOLVER.replace('yard.feed', 'yard.pump').replace('yard.drain', 'yard.second')
    run, program = stopped(source, method, 'set_cap', 'pause')
    assert not run.ways.instance_of('yard.pump').cap_turns
    assert isinstance(run.resume(), Checkpoint)
    assert run.ways.instance_of('yard.pump').cap_turns == [3.0]
    record = run.resume()
    assert record.failure is None
    (levels,) = read(record, program, ['yard.receiver'], [1, 2, 3, 4, 5])
    assert levels.values == pytest.approx([0.5, 2, 4.5, 7.5, 10.5])


@pytest.mark.parametrize('fill', ['1 L/h', 'formula(t * 1 L / (1 h) ** 2)'])
@pytest.mark.parametrize('setting', ['request', 'capacity'])
def test_a_declared_direct_flow_reads_the_producer_at_the_trial_time(setting, fill):
    settings = {'request': '3 L/h', 'capacity': '3 L/h', setting: 'formula((3 L - tank.water) / (1 h))'}
    model = compile_text(
        f"""scenario "A solver follows a producer"
    horizon 2 h
tank:
    water: L = 0 L
    flow fill: SOURCE -> this.water
        request = {fill}
plant:
    flow meter: SOURCE -> SINK
        request = {settings['request']}
        capacity = {settings['capacity']}
    plan = solver:
        solve_for:
            this.meter.actual_rate
        constraints:
            this.meter.actual_rate <= 3 L/h
""",
        UNITS,
    )
    machine = Run(Plan.of(model.program, replace(model.configuration, method='moving_declared')))
    record = machine.run()
    assert record.failure is None
    times = (0, 0.5, 1, 1.5, 2)
    (rate,) = read(record, model.program, ['plant.meter.actual_rate'], times)
    volumes = times if fill == '1 L/h' else [t**2 / 2 for t in times]
    assert rate.values == pytest.approx([3 - value for value in volumes])


def test_negative_held_settings_share_one_authored_evaluation_per_probe(monkeypatch):
    source = """scenario "Held limits of a moving set"
    horizon 4 h
yard:
    tank: L = 30 L
    limit = formula(max(0 L/h, (2 - t / (1 h)) * (1 L/h)))
    flow feed: SOURCE -> this.tank
        request = formula(this.limit)
        capacity = formula(this.limit)
    flow drain: this.tank -> SINK
        request = 1 L/h
        capacity = formula(this.limit)
    pause = event():
        after 1 h
yard.pause.start()
"""
    run, _ = stopped(source, 'sparse', 'pause')
    way = run.ways.instance_of('yard.tank')
    evaluations = Mock(wraps=sparse._Evaluation)
    monkeypatch.setattr(sparse, '_Evaluation', evaluations)
    assert way.asked(1, way.y, accepted=True).capacity.tolist() == [1, 1]
    assert evaluations.call_count == 1  # The held branch suffices.
    for t in (3, 3.5):
        evaluations.reset_mock()
        # Past the switch the held arm goes negative in a request and both capacities.
        asked = way.asked(t, way.y, accepted=True)
        assert asked.request.tolist() == [0, 1] and asked.capacity.tolist() == [0, 0]
        assert evaluations.call_count == 2  # One held read and one of the written max.
