"""A later producer or definition cannot change what a closed interval reads: the record keeps the
histories of what a sum or an alias reads, and its reader works the sum and the alias out from them."""

from dataclasses import replace

import pytest

from napkin.engine import read
from napkin.engine.timeline import Plan, Run
from napkin.engine.timeline.record import requested
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint, Checkpoint
from napkin.program.record import Key

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}


def recorded(model, names, *, budget=None, horizon=None, stop=()):
    request = model.configuration.request
    keys = tuple(Key('yard', (name,)) for name in names)
    request = replace(
        request,
        everything=False,
        keys=keys,
        horizon=request.horizon if horizon is None else horizon,
        pieces=request.pieces if budget is None else budget,
    )
    run = Run(Plan.of(model.program, replace(model.configuration, request=request)), stop)
    return run, run.run()


def test_a_later_curved_member_keeps_the_closed_sum_of_straight_lines():
    model = compile_text(
        """scenario "A sum changes representation"
    horizon 4 h
Tank:
    water: L = 2 L
    flow fill: SOURCE -> this.water
        request = 1 L/h
    extra = event():
        flow pump: SOURCE -> this.water
            request = formula(t * 1 L/h/h)
        after 3 h
one: Tank
two: Tank
yard:
    total = formula(sum(Tank.instances.water))
    marks = 0
    tick = event():
        after 0.5 h:
            this.marks += 1
        after 0.5 h:
            this.marks += 1
        after 0.5 h:
            this.marks += 1
        after 0.5 h:
            one.extra.start()
yard.tick.start()
""",
        UNITS,
    )
    names = ('total', 'marks')
    _, whole = recorded(model, names)
    assert whole.failure is None
    early, late = [0.25 * k for k in range(8)], [2.5, 3, 3.5, 4]
    (total,) = read(whole, model.program, ['yard.total'], early + late)
    # Two straight stocks: 4 + 2 t before the pump starts at 2 h, a curve after it.
    assert list(total.values[: len(early)]) == pytest.approx([4 + 2 * t for t in early], rel=1e-12)
    assert list(total.values[len(early) :]) == pytest.approx([4 + 2 * t + (t * t - 4) / 2 for t in late])
    assert not any(history.key == Key('yard', ('total',)) for history in whole.histories)
    for budget in (3, 4, 5):
        _, limited = recorded(model, names, budget=budget)
        assert limited == requested(whole.within(budget), model.program)

    _, unlimited = recorded(model, ('total',))
    run, checkpoint = recorded(model, ('total',), budget=1, stop=(Breakpoint('yard.tick.step[2]'),))
    assert isinstance(checkpoint, Checkpoint) and checkpoint.stop.t == 1.5
    (seen,) = read(checkpoint.record, model.program, ['yard.total'], early[:6])
    assert seen.values == total.values[:6]
    assert run.resume() == requested(unlimited.within(1), model.program)


def test_a_later_time_definition_keeps_the_early_alias_and_its_readers():
    model = compile_text(
        """scenario "An alias changes definition"
    horizon 4 h
yard:
    level: L = 2 L
    flow fill: SOURCE -> this.level
        request = 1 L/h
    alias: formula(L) = formula(this.level)
    copy: formula(L) = formula(this.alias)
    tick = event():
        after 1 h
        after 1 h:
            this.alias = formula((t / (1 h)) ** 2 * 1 L)
yard.tick.start()
""",
        UNITS,
    )
    names = ('alias', 'copy')
    _, whole = recorded(model, names)
    _, before = recorded(model, names, horizon=1)
    assert whole.failure is None and before.failure is None
    early = [0.25 * k for k in range(5)]
    paths = [f'yard.{name}' for name in names]
    # The early alias reads the level, 2 + t L, to 1 h in both runs; from 2 h it is t² L.
    for found, seen in zip(
        read(whole, model.program, paths, early), read(before, model.program, paths, early)
    ):
        assert found.values == seen.values == pytest.approx([2 + t for t in early], rel=1e-12)
    assert [reading.values for reading in read(whole, model.program, paths, [3])] == [(9.0,), (9.0,)]
    for budget in (4, 5):
        _, limited = recorded(model, names, budget=budget)
        assert limited == requested(whole.within(budget), model.program)
