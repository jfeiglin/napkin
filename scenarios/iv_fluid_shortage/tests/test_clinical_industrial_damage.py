"""Independent patient, volume and delayed clinical accounting."""

from fractions import Fraction

import pytest

import napkin
from napkin.engine import edits_for
from napkin.engine.report import Lag, report
from napkin.program.config import Numerics
from scenarios.iv_fluid_shortage.tests.clinical_industrial_damage_support import model, readings, record
from tests.comparison_bands import change, clock

pytestmark = pytest.mark.deep

NUMERICS = Numerics()


def without_fluid(t):
    """The hours up to `t` in which the resuscitation patients go without fluid, by the band rule
    (docs/language/numerics.md) with the default settings. Their reserve, 3 days of 600 L/day (1800 L),
    falls at 5 L/h, the need less the outside supply. It runs out where it enters the band of 0 (scale
    9000 L: 9e-6 L), 9e-6 L / (5 L/h) = 1.8e-6 h before 1800 L / (5 L/h) = 360 h (`change`). The stage
    of `runs_out` stops its fall there, so it keeps that level (docs/design/decisions.md, change 29,
    rule 3). Fluid comes back 24 h after the release restarts (a comparison of the time, `clock`:
    2.4e-8 h before). The release restarts where the queue of 504 work_h of ordinary work, done at
    1 work_h/h, enters the band of 0 (scale 1000 work_h: 1e-6 work_h), 1e-6 h before 504 h: the fluid
    comes back at 504 h + 24 h less 1e-6 h and 2.4e-8 h."""
    empty = change(0, -5, NUMERICS, start=1800, scale=9000)
    restart = change(0, -1, NUMERICS, start=504, scale=1000)
    back = clock(24, NUMERICS, origin=restart)
    return float(max(0, min(Fraction(t), back) - empty))


def test_fluid_patient_and_litre_ledgers_support_distinct_damage_counts():
    hours = [0, 72, 360, 366, 528, 1440]
    r = record(**{'hospitals.days_on_hand': 3, 'hospitals.rescue_capacity': 0})
    groups = ['resuscitation_patients', 'high_risk_patients']
    names = ['eligible', 'timely', 'unserved', 'eligible', 'rescued', 'unresolved']
    paths = [
        f'{group}.{quantity}'
        for group, three in zip(groups, (names[:3], names[3:]), strict=True)
        for quantity in three
    ]
    people = readings(r, paths, hours)
    for i, t in enumerate(hours):
        unserved = without_fluid(t) * 2.5
        assert sum(people[k][i] for k in paths[:3]) == pytest.approx(18000)
        assert sum(people[k][i] for k in paths[3:]) == pytest.approx(1800)
        assert people[paths[2]][i] == pytest.approx(unserved)
        assert people[paths[4]][i] + people[paths[5]][i] == pytest.approx(0.1 * unserved)
    keys = [
        'high_risk_patients.deaths',
        'high_risk_patients.serious_survivors',
        'high_risk_patients.casualties',
    ]
    observed = report(
        r, model().program, model().configure('subpar'), keys, hours[1:], {k: Lag(6, 6) for k in keys}
    )
    for row, risk in zip(observed.values, (0.49, 0.10, 0.59), strict=True):
        for t, value in zip(hours[1:], row.values, strict=True):
            assert value == pytest.approx(without_fluid(t - 6) * 0.25 * risk)


@pytest.mark.parametrize(('treated', 'serious'), [(0, 0.1), (0.5, 0.5)])
def test_high_risk_clinical_probability_partition_rejects_inconsistent_edits(treated, serious):
    compiled = model()
    edits = edits_for(
        compiled,
        {
            'set': {
                'high_risk_patients.untreated_risk': 1,
                'high_risk_patients.treated_risk': treated,
                'high_risk_patients.serious_share': serious,
            }
        },
    )
    trial = napkin.run(compiled.program, compiled.configure('subpar', edits))
    assert trial.end == 0 and trial.failure is not None
    assert trial.failure.detail('message') == 'assert[4]: the assertion does not hold'
