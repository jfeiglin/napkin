"""Resume from saved state (audit 3.5; D5). A run that stops at a breakpoint and is made again from the
saved state of its checkpoint, after `dumps` and `loads`, gives the record of the run that never
stopped, bit for bit: live and resumed runs restart the integrator at the same points."""

from dataclasses import replace
from pathlib import Path

import pytest

import napkin
from napkin.engine import run
from napkin.engine.timeline import Plan, Run, dumps, loads, resume
from napkin.engine.timeline.saved import decoded
from napkin.program.checkpoint import Breakpoint, Checkpoint
from tests.audit.repro import compiled

WASHINGTON_DC = Path(__file__).resolve().parents[2] / 'scenarios/water_controls_wipe/variants/washington_dc'


def resumed_records(program, configuration, at):
    """For each stop at the breakpoint `at`: its checkpoint, and the record that the run restored from
    it gives when it goes on to its end, restored again at each later stop."""
    live = Run(Plan.of(program, configuration), (Breakpoint(at),))
    found = live.run()
    while isinstance(found, Checkpoint):
        rest = resume(program, loads(dumps(found)))
        while isinstance(rest, Checkpoint):
            rest = resume(program, loads(dumps(rest)))
        yield found, rest
        found = live.resume()


def assert_each_stop_resumes(program, configuration, at):
    straight = run(program, configuration)
    stops = 0
    for checkpoint, record in resumed_records(program, configuration, at):
        stops += 1
        assert record == straight, f'the run restored at {checkpoint.stop.t} h'
    assert stops


def kept_rests(checkpoint):
    """The switches at rest of each step that a way of the checkpoint keeps (`Sparse.kept`)."""
    ways = dict(dict(decoded(checkpoint.saved))['ways'])
    kept = [dict(state).get('kept') for _, _, state in ways['instances']]
    return [dict(step)['rest'] for step in kept if step is not None]


def test_a_stock_that_rests_on_its_bound_resumes_bit_for_bit():
    """models/resume_rest.scn: a set on Sparse with a stock that rests on its bound, stopped at 3 h."""
    model = compiled('resume_rest')
    assert_each_stop_resumes(model.program, model.configuration, 'plant.look.step[0]')


@pytest.mark.parametrize('method', [None, 'sparse'], ids=['component', 'sparse'])
def test_a_switch_that_rests_on_its_surface_resumes_bit_for_bit(method):
    """models/resume_relay.scn: relay.scn, whose stock rests on the switch of `make` at 10 L from 5 h
    (at the average of Filippov, change 38), stopped at 8 h and at 9.57 h, which the step of its set
    goes past: the moment at 8 h keeps the rest of the step (`Sparse.cut`), and the one at 9.57 h leaves
    the set as it stands (`Sparse.stands`), so the checkpoint there keeps the step with the switch at
    rest. No moment decides the set again: the rest is traced once, at 5 h."""
    model = compiled('resume_relay')
    configuration = replace(model.configuration, method=method)
    straight = run(model.program, configuration)
    assert [entry.t for entry in straight.trace if entry.kind == 'rest'] == [pytest.approx(5, abs=1e-12)]
    found = list(resumed_records(model.program, configuration, 'plant.look.step[0]'))
    assert [checkpoint.stop.t for checkpoint, _ in found] == [8, pytest.approx(6 / 0.7 + 1, abs=1e-12)]
    rest = (('plant.stock', "q(10, 'L')"),)
    assert [kept_rests(checkpoint) for checkpoint, _ in found] == [[], [rest]]
    for checkpoint, record in found:
        assert record == straight, f'the run restored at {checkpoint.stop.t} h'


@pytest.mark.deep
def test_a_catalogue_model_resumes_from_each_stop_bit_for_bit():
    """resume.py: washington_dc, stopped before each step of `Utility.controls_back`, the first time at
    155.4375 h."""
    model = napkin.load_scenario(WASHINGTON_DC)
    assert_each_stop_resumes(model.program, model.configuration, 'Utility.controls_back.step[0]')
