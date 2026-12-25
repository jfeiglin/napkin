"""One held flow, a moving solver, and two steps with a consumer and a supplier."""

from types import SimpleNamespace

import pytest

from napkin.engine.timeline import Plan, Run, dumps, loads, saved
from napkin.engine.timeline.declared import MovingDeclared
from napkin.engine.timeline.way import MovingTransfers
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint
from napkin.program.record import Key

SOURCE = """scenario "One arrival"
    horizon 1 h
plant:
    water: L = 0 L
    served: L = 0 L
    steady: L = 0 L
    flow fill: SOURCE -> this.water
        request = formula(1 L/h + t * (1 L/h/h))
    flow meter: SOURCE -> SINK
        request = formula(this.fill.actual_rate + 1 L/h)
        capacity = 5 L/h
    flow reserved: SOURCE -> this.served
        request = formula(1 L/h + t * (0.5 L/h/h))
    flow static: SOURCE -> this.steady
        request = 1 L/h
    share = solver:
        solve_for:
            this.reserved.actual_rate
    pause = event():
        after 0.5 h
plant.pause.start()
"""


@pytest.mark.parametrize('fail', [False, True])
def test_mixed_methods_preserve_the_incoming_prefix_across_a_stop(monkeypatch, fail):
    source = (
        SOURCE.replace('after 0.5 h', 'after 0.5 h:\n            this.static.request = -1 L/h')
        if fail
        else SOURCE
    )
    model = compile_text(source, {'L': {'volume': 1}, 'h': {'time': 1}})
    plan = Plan.of(model.program, model.configuration)
    live = Run(plan, (Breakpoint('plant.pause.step[0]'),))
    ways = live.ways
    publications = []
    publish = ways.publish
    record = MovingDeclared.record_through

    def published(way, t, *args, **kwargs):
        if t == 0.5:
            publications.extend(way.flows)
        return publish(way, t, *args, **kwargs)

    def recorded(solver, t, recorder=None):
        if solver.run is live and t == 0.5:
            # All moving transfers must be booked before the first incoming fit.
            assert ways.instance_of('plant.fill').amounts.through == solver.amounts.through == t
            assert ways.instance_of('plant.meter').t == t
        return record(solver, t, recorder)

    with monkeypatch.context() as observe:
        observe.setattr(ways, 'publish', published)
        observe.setattr(MovingDeclared, 'record_through', recorded)
        checkpoint = live.run()

    assert publications == ['plant.reserved', 'plant.fill', 'plant.meter']
    assert ways.instance_of('plant.reserved').recorded_through == 0.5
    consumer, supplier = ways.projection_cuts(0.5)
    assert consumer is ways.instance_of('plant.meter')
    assert supplier is ways.instance_of('plant.fill')
    before = saved.save(live, live.recorder.projection(), None)
    saved.at_stop(live)
    assert saved.save(live, live.recorder.projection(), None) == before
    assert consumer.recorded_through < 0.5 and supplier.recorded_through < 0.5

    restored = Run.restored(Plan.of(model.program, model.configuration), loads(dumps(checkpoint)))
    straight = Run(Plan.of(model.program, model.configuration)).run()
    assert live.resume() == restored.resume() == straight
    if fail:
        assert straight.failure.detail('kind') == 'bad_setting'
    else:
        assert straight.failure is None
    t = 0.5 if fail else 1
    assert straight.end == t
    assert straight.value(Key('plant', ('steady',)), t) == t
    assert straight.value(Key('plant', ('water',)), t) == pytest.approx(t + t**2 / 2)
    assert straight.value(Key('plant', ('served',)), t) == pytest.approx(t + t**2 / 4)
    assert straight.value(Key('plant', ('meter', 'actual_rate')), t) == pytest.approx(2 + t)


def test_a_follower_prepares_distinct_producers_before_reading_the_earliest_endpoint():
    seen = []

    class Producer:
        holds_peek = True

        def __init__(self, end):
            self.end = end

        def make_next(self):
            seen.append(self.end)

        def peek(self):
            assert seen == [4, 2]
            return self.end

    first = Producer(4)
    way = SimpleNamespace(following={'a': first, 'b': Producer(2), 'c': first})
    assert MovingTransfers._followed_until(way, 5) == 2
    seen.clear()
    assert MovingTransfers._followed_until(way, 1) == 1
