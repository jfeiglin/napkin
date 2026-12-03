"""Resume from saved state (audit 3.5; D5). A run that stops at a breakpoint and is made again from the
saved state of its checkpoint, after `dumps` and `loads`, gives the record of the run that never
stopped, bit for bit: live and resumed runs restart the integrator at the same points."""

from pathlib import Path

import pytest

import napkin
from napkin.engine import run
from napkin.engine.timeline import Plan, Run, resume
from napkin.program.checkpoint import Breakpoint, Checkpoint, dumps, loads
from tests.audit.repro import compiled

XFAIL = pytest.mark.xfail(strict=True, reason='audit 3.5; packages D2b and Z1')
WASHINGTON_DC = Path(__file__).resolve().parents[2] / 'scenarios/water_controls_wipe/variants/washington_dc'


def resumed_records(program, configuration, at):
    """For each stop at the breakpoint `at`: its time, and the record that the run restored from its
    checkpoint gives when it goes on to its end, restored again at each later stop."""
    live = Run(Plan.of(program, configuration), (Breakpoint(at),))
    found = live.run()
    while isinstance(found, Checkpoint):
        rest = resume(program, loads(dumps(found)))
        while isinstance(rest, Checkpoint):
            rest = resume(program, loads(dumps(rest)))
        yield found.stop.t, rest
        found = live.resume()


def assert_each_stop_resumes(program, configuration, at):
    straight = run(program, configuration)
    stops = 0
    for when, record in resumed_records(program, configuration, at):
        stops += 1
        assert record == straight, f'the run restored at {when} h'
    assert stops


@XFAIL
def test_a_stock_that_rests_on_its_bound_resumes_bit_for_bit():
    """models/resume_rest.scn: a set on Sparse with a stock that rests on its bound, stopped at 3 h."""
    model = compiled('resume_rest')
    assert_each_stop_resumes(model.program, model.configuration, 'plant.look.step[0]')


@pytest.mark.deep
@XFAIL
def test_a_catalogue_model_resumes_from_each_stop_bit_for_bit():
    """resume.py: washington_dc, stopped before each step of `Utility.controls_back`. Today the run
    restored from the first stop, at 155.4375 h, does not make the state of the checkpoint again."""
    model = napkin.load_scenario(WASHINGTON_DC)
    assert_each_stop_resumes(model.program, model.configuration, 'Utility.controls_back.step[0]')
