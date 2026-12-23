"""Each rate in a record comes from an answer that the run accepted (docs/engine/owners.md).

The record gets a rate in two ways: the opening of a history at a moment or at an event of a way
(`Recorder.anchors`), which has the value that the run publishes there, and the pieces of a step that a
moving method booked (`MovingTransfers._record_pieces`). Each test runs a model through events,
stages and bounds, or stops it at 0 h, and watches both."""

import pytest

from napkin.engine.timeline.plan import RATE, Plan
from napkin.engine.timeline.record import Recorder
from napkin.engine.timeline.run import Run
from napkin.engine.timeline.way import MovingTransfers
from napkin.model.compile import compile_text
from napkin.program.config import METHODS, Configuration, Request

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}
# A tank that fills and drains into another one, which fills up, and stages that change a request at 1 h
# and at 3 h.
TANK = """scenario "A tank"
    horizon 8 h
tank:
    water: L = 10 L in [0, 20]
    spare: L = 2 L in [0, 3]
    flow fill: SOURCE -> this.water
        request = 1 L/h
    flow drain: this.water -> SINK
        request = {request}
    flow side: this.water -> this.spare
        request = 0.5 L/h
    more = event():
        after 1 h:
            this.fill.request = 1.5 L/h
        after 2 h:
            this.fill.request = 2 L/h
tank.more.start()
"""
SOLVER = """scenario "A solver"
    horizon 8 h
tank:
    water: L = 20 L in [0, 30]
    flow fill: SOURCE -> this.water
        request = 1 L/h
    flow drain: this.water -> SINK
        request = 4 L/h
    plan = solver:
        solve_for:
            this.drain.actual_rate
        constraints:
            this.drain.actual_rate <= {limit}
    more = event():
        after 1 h:
            this.fill.request = 1.5 L/h
        after 2 h:
            this.fill.request = 2 L/h
tank.more.start()
"""
TEXTS = {
    'lines': TANK.format(request='4 L/h'),
    'sparse': TANK.format(request='formula(2 L/h + this.water / (5 h))'),
    'declared': SOLVER.format(limit='3 L/h'),
    'moving_declared': SOLVER.format(limit='this.water / (2 h)'),
}


def test_every_method_has_a_program():
    assert tuple(TEXTS) == METHODS


@pytest.mark.parametrize('horizon', [0.0, 8.0])
@pytest.mark.parametrize('method', METHODS)
def test_each_recorded_rate_is_one_that_the_run_accepted(monkeypatch, method, horizon):
    door, opened, published, stepped = [], {}, {}, set()
    anchors, add, pieces = Recorder.anchors, Recorder.add, Recorder.add_pieces
    record_pieces, share = MovingTransfers._record_pieces, Run.share

    def through(name, operation):
        def called(*args, **kwargs):
            door.append(name)
            try:
                return operation(*args, **kwargs)
            finally:
                door.pop()

        return called

    def one(self, name, t, value, rate):
        if self.plan.values[name].kind == RATE:
            assert door and door[-1] == 'anchors', name
            opened[name, float(t)] = value
        return add(self, name, t, value, rate)

    def many(self, name, found):
        if self.plan.values[name].kind == RATE:
            assert door and door[-1] == 'step', name
            stepped.update(piece[0] for piece in found)
        return pieces(self, name, found)

    def shared(self, answers):
        published.setdefault(float(self.now), {}).update(answers)
        return share(self, answers)

    monkeypatch.setattr(Recorder, 'anchors', through('anchors', anchors))
    monkeypatch.setattr(MovingTransfers, '_record_pieces', through('step', record_pieces))
    monkeypatch.setattr(Recorder, 'add', one)
    monkeypatch.setattr(Recorder, 'add_pieces', many)
    monkeypatch.setattr(Run, 'share', shared)

    model = compile_text(TEXTS[method], UNITS)
    machine = Run(Plan.of(model.program, Configuration(Request(horizon), method=method)))
    record = machine.run()
    assert record.failure is None, record.failure
    assert {way.method for way in machine.ways.instances} >= {method}
    if horizon:
        assert {t for _, t in opened} | stepped >= {0.0, 1.0, 3.0}
        assert bool(stepped) == (method in ('sparse', 'moving_declared'))
    else:
        assert opened.keys() == {(flow.primary, 0.0) for flow in machine.plan.flows.values()}
    for (name, t), value in opened.items():
        assert value == published[t][name], (name, t)
