"""The builder of a declared solver's problem (`timeline/former.py`): a problem that it refuses, or a
value that it cannot evaluate, stops the run with a kind (`napkin/engine/failures.py`) wherever the
engine forms the problem, never as another exception. The placement of an amount at an instant forms
the problem where the solver has formed none yet, as after a resume."""

import pytest

from napkin.engine.failures import SimulationError
from napkin.engine.timeline import Plan, Run
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint, Checkpoint

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}
SOURCE = """scenario "A solver with a constraint"
    horizon 2 h
yard:
    tank: L = 0 L
    donor: L = 2 L
    flow fill: this.donor -> this.tank
        request = 1 L/h
    clock = event():
        after 1 h
yard.clock.start()
owner:
    share = solver:
        inputs:
            pipe = yard.fill
        solve_for:
            pipe.actual_rate
        constraints:
            pipe.actual_rate <= 0.5 L/h
"""


@pytest.fixture
def way(monkeypatch):
    """The solver's way at a breakpoint, its problem not formed yet and its builder refusing."""
    model = compile_text(SOURCE, UNITS)
    run = Run(Plan.of(model.program, model.configuration), (Breakpoint('yard.clock.step[0]'),))
    assert isinstance(run.run(), Checkpoint)
    found = run.ways.instance_of('yard.fill')
    del found.former.cols

    def refused(t, lower, upper):
        raise ValueError('a coefficient of a row is finite')

    monkeypatch.setattr(found.former, 'problem', refused)
    return found


def test_the_rows_of_a_placement_stop_by_kind_where_the_builder_refuses(way):
    with pytest.raises(SimulationError) as caught:
        way.placement_rows('yard.fill')
    assert caught.value.kind == 'solve_refused'
    assert 'the solver owner.share at t = 1 h: a coefficient of a row is finite' in str(caught.value)


def test_the_relations_of_a_placement_stop_by_kind_where_the_builder_refuses(way):
    with pytest.raises(SimulationError) as caught:
        way.placement_relation({'yard.fill': 1}, 1.0)
    assert caught.value.kind == 'solve_refused'
