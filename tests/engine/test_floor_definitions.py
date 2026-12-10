"""The floor of a value reads the definitions that a stage of the program can make of it
(`floors.Floors.definitions`). Resolving the target or a read of a definition gives up, and the read
counts with the size of its unit, only where the program names a value that has none (`Outside`) or
the run fails (`SimulationError`). A plain error of that resolution is a defect of the engine: the
floors do not take it, and it leaves."""

import pytest

from napkin.engine.failures import Outside
from napkin.engine.timeline import Plan, Run
from napkin.engine.timeline.floors import Floors
from napkin.model.compile import compile_text

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}

# A stage defines a value of its member (`this.level`), of a member that a parameter names
# (`target.level`), and reads a capacity left out, which has no value.
PROGRAM = """scenario "Definitions"
    horizon 4 h
Site:
    water: L = 10 L in [0 L, 20 L]
    level: formula(L/h) = formula(1 L/h)
    flow out: this.water -> SINK
        request = 1 L/h
    cap = event():
        after 1 h:
            this.level = formula(this.out.capacity)
    hold = event(target: Site):
        after 1 h:
            target.level = formula(a.water / (1 h))
a: Site
b: Site
a.cap.start()
a.hold.start(b)
"""


def _plan():
    model = compile_text(PROGRAM, UNITS)
    return Run(Plan.of(model.program, model.configuration)).plan


def test_a_read_of_a_value_that_has_none_counts_with_the_size_of_its_unit():
    found = Floors(_plan()).definitions()
    assert set(found) == {'a.level', 'b.level'}
    (capacity,) = [node for node in found['a.level'] if '|its unit' in str(node)]
    assert capacity is not None


@pytest.mark.parametrize('step', ['resolve', 'steps', '_bound'])
@pytest.mark.parametrize('error', [KeyError, LookupError, ValueError])
def test_a_plain_error_that_resolves_a_definition_leaves_the_floors(step, error, monkeypatch):
    plan = _plan()

    def defect(*args, **kwargs):
        raise error('a table of the plan misses what it holds')

    monkeypatch.setattr(Plan, step, defect)
    with pytest.raises(error):
        Floors(plan).definitions()


def test_a_failure_of_the_model_that_resolves_a_definition_gives_up_the_definition(monkeypatch):
    plan = _plan()

    def outside(*args, **kwargs):
        raise Outside('a value that has none')

    monkeypatch.setattr(Plan, 'resolve', outside)
    monkeypatch.setattr(Plan, 'steps', outside)
    assert Floors(plan).definitions() == {}
