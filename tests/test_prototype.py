"""The cyber workforce prototype (`prototypes/cyber_workforce_sketch/`): properties of its runs."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

import napkin
from napkin import edits_for

ROOT = Path(__file__).resolve().parents[1]
PROTOTYPE = ROOT / 'prototypes/cyber_workforce_sketch/model.scn'
YEAR = json.loads((ROOT / 'napkin/std/units.json').read_text())['year']['scale']
# Each assessed effect teaches one lesson, nothing is forgotten, and assessments are honest.
LEARNING = {
    'cna_knowhow.lessons_per_assessment': '1 ratio/operation',
    'cna_knowhow.half_life': '1e12 years',
    'cna_value.optimism': 0,
    'ai_danger.optimism_strength': 0,
}


@pytest.fixture(scope='module')
def model():
    return napkin.load_scenario(str(PROTOTYPE))


@pytest.mark.parametrize(
    'settings',
    [{}, {'cna_assessment.baseline_yield': '2e-5 operation/labor_h'}],
    ids=['as_authored', 'spare_assessment_capacity'],
)
def test_cna_lessons_come_only_from_effects_that_are_assessed(model, settings):
    # The assessment step can assess more effects than arrive: the lessons follow the effects it
    # assesses, not its capacity.
    configuration = model.configure(edits=edits_for(model, {'set': {**LEARNING, **settings}}))
    configuration = replace(configuration, request=replace(configuration.request, horizon=YEAR))
    record = napkin.run(model.program, configuration)
    assert not record.failure
    paths = ['cna_knowhow.lessons', 'cna_assessment.completed']
    readings = {
        reading.path: reading.values for reading in napkin.read(record, model.program, paths, [0, YEAR])
    }
    learned = float(readings['cna_knowhow.lessons'][1] - readings['cna_knowhow.lessons'][0])
    assessed = float(readings['cna_assessment.completed'][1] - readings['cna_assessment.completed'][0])
    assert assessed > 0
    assert learned == pytest.approx(assessed, rel=1e-9)
