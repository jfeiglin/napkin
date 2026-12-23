"""A record that stops at a time keeps the settings that a stage committed there, also where the allocation
after the stage fails (docs/engine/README.md, "The rates at the time of the stop"). So a request that reads
a value of the stage is read on that value, and not on the side of its switch that the step before used.

In each program one stage writes a value that a request reads, and sets another request to -1 L/h, which
stops the run at the time of the stage."""

from fractions import Fraction

from napkin.engine.timeline.record import key_of
from napkin.model.compile import compile_text
from tests.reference.from_program import run_of, value_at

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}
PROGRAM = """scenario "A stage that stops the run"
    horizon 1 h
plant:
    {value}
    flow other: SOURCE -> SINK
        request = 1 L/h
    flow read: SOURCE -> SINK
        request = formula({request})
        capacity = 9 L/h
    fail = event():
        after {at} h:
            {write}
            this.other.request = -1 L/h
plant.fail.start()
"""
LEVEL = {'value': 'a: L = 2 L', 'request': '2 L/h if this.a < 2.5 L else 1 L/h', 'write': 'this.a = 3 L'}
CLOCK = {'value': 'c: h = 0.1 h', 'request': '2 L/h if t < this.c else 1 L/h', 'write': 'this.c = 0.6 h'}


def request_at_the_stop(program, at):
    """The request at the time of the stop, which is the time of the stage."""
    model = compile_text(PROGRAM.format(**program, at=at), UNITS)
    run, failure = run_of(model.program, model.configuration)
    assert 'a request below zero' in str(failure)
    assert run.view.t == Fraction(at)
    return value_at(run, model.program, key_of(model.program, 'plant.read.request'), Fraction(at))


def test_a_switch_by_the_clock_whose_time_the_stage_writes():
    """The step to 0.5 h asks 1 L/h from 0.1 h on. The stage sets the switch to 0.6 h, and 0.5 h < 0.6 h."""
    assert request_at_the_stop(CLOCK, '0.5') == 2


def test_a_switch_by_a_value_that_the_stage_writes():
    """The step to 0.5 h asks 2 L/h at 2 L. The stage writes 3 L, and 3 L < 2.5 L does not hold."""
    assert request_at_the_stop(LEVEL, '0.5') == 1


def test_a_switch_by_a_value_that_a_stage_at_0_h_writes():
    """No step comes before the stage. It writes 3 L, and 3 L < 2.5 L does not hold."""
    assert request_at_the_stop(LEVEL, '0') == 1
