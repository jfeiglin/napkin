"""Recovery trajectories at the public scenario entry, including an edited field report."""

from dataclasses import replace
from itertools import pairwise
from pathlib import Path

import pytest

import napkin
from scenarios.tests.sources import oracle_inputs, oracle_names
from scenarios.water_controls_wipe.tests import family
from scenarios.water_controls_wipe.tests.water_service import gross_loss, person_days, work_completion
from tests.comparison_bands import TIME, clock
from tests.helpers import catalogue_model, catalogue_study

PACKAGE = Path(__file__).resolve().parents[1]
RUN = 'delayed_none'
HOURS = (0, 24, 72, 168, 720, 2160)
# The relative tolerance of a stock or its sum against the reference mathematics (the engine's solver
# tolerance is 1e-9 relative); work is the sum of physical queues authored with 1,000-work-hour scales.
REL = 1e-6
WORK = 1e-5
SYSTEM = (
    'demand',
    'delivered',
    'unserved',
    'va_rate',
    'water_dependence',
    'activity_kept',
    'recovery_factor',
    'catch_up_share',
    'direct_loss',
    'recoverable',
    'recovered',
    'controls_load',
    'field_load',
    'replace_load',
    'controls_work',
    'field_work',
    'replace_work',
)
OUTPUTS = (
    'unserved_volume',
    'person_days_lost',
    'work_remaining',
    'restored_share',
    'people_under_advisory',
    'hospital_hours_constrained',
    'rework_caused',
    'economic_loss',
)


def executed(model, record, paths, hours):
    """{path: its values at the hours in execution units (hours, litres, people, work hours, US
    dollars)}."""
    scales = {unit.name: float(unit.scale) for unit in model.program.units}
    return {
        row.path: [value * scales.get(row.unit, 1) for value in row.values]
        for row in napkin.read(record, model.program, paths, hours)
    }


@pytest.mark.deep
@pytest.mark.parametrize('sid', family.places())
def test_six_dates_of_water_recovery_follow_the_reference_mathematics(sid):
    """At six dates of the quiet run of each place: each system's delivered and unserved water
    partition its normal use, and the unserved water gives the person-days without service and the
    value added lost (the part lost for good, and the part that businesses can make up, banked or made
    up); the crews do no more work than their capacity from the hour they are at work; and with no
    field report, no work comes back and the queues only shrink."""
    model = catalogue_model(sid)
    assert not model.reports
    record = catalogue_study(sid, None, runs=[RUN])[RUN]
    assert record.failure is None and record.end == HOURS[-1] == model.configuration.request.horizon
    systems, homes, hospitals = family.systems(sid), family.homes(sid), family.hospitals(sid)
    paths = [f'{system}.{field}' for system in systems for field in SYSTEM]
    paths += [f'{home}.population' for home in homes.values()]
    paths += [f'{hospital}.facilities' for hospital in hospitals.values()]
    paths += ['incident.begins', *oracle_names(sid).values()]
    values = executed(model, record, [*paths, *OUTPUTS], HOURS)
    at_start = {path: row[0] for path, row in values.items()}
    inputs = oracle_inputs(sid, at_start)
    people = sum(at_start[f'{home}.population'] for home in homes.values())
    facilities = sum(at_start[f'{hospital}.facilities'] for hospital in hospitals.values())

    def loads(*kinds):
        return sum(at_start[f'{system}.{kind}_load'] for system in systems for kind in kinds)

    def at_work(pool):
        return (
            at_start['incident.begins']
            + inputs['recognition_time']
            + sum(
                inputs[f'{pool}_{stage}_time'] for stage in ('request', 'approval', 'travel', 'orientation')
            )
        )

    def interrupted(x, system):
        """Hours of full service that a system's customers lost: none for a system that sells only."""
        demand = x[f'{system}.demand']
        return x[f'{system}.unserved'] / demand if demand > 0 else 0.0

    for i, t in enumerate(HOURS):
        x = {path: row[i] for path, row in values.items()}
        lost = gross = 0.0
        for system in systems:
            demand, unserved = x[f'{system}.demand'], x[f'{system}.unserved']
            assert x[f'{system}.delivered'] + unserved == pytest.approx(demand * t, rel=REL, abs=1e-6), (
                t,
                system,
            )
            loss = gross_loss(
                x[f'{system}.va_rate'],
                x[f'{system}.water_dependence'],
                x[f'{system}.activity_kept'],
                x[f'{system}.recovery_factor'],
                interrupted(x, system),
            )
            share = x[f'{system}.catch_up_share']
            assert x[f'{system}.direct_loss'] == pytest.approx((1 - share) * loss, rel=REL, abs=1e-6), (
                t,
                system,
            )
            assert x[f'{system}.recoverable'] + x[f'{system}.recovered'] == pytest.approx(
                share * loss, rel=REL, abs=1e-6
            ), (t, system)
            lost += x[f'{system}.direct_loss'] + x[f'{system}.recoverable']
            gross += loss
        assert x['unserved_volume'] == pytest.approx(
            sum(x[f'{s}.unserved'] for s in systems), rel=REL, abs=1e-6
        )
        expected = sum(
            person_days(x[f'{home}.population'], interrupted(x, system)) for system, home in homes.items()
        )
        # The execution unit of person-days is the person-hour.
        assert x['person_days_lost'] == pytest.approx(24 * expected, rel=REL, abs=1e-6), t
        assert x['economic_loss'] == pytest.approx(lost, rel=REL, abs=1e-6), t
        assert 0 <= x['economic_loss'] <= gross * (1 + REL) + 1e-6, t
        queued = sum(x[f'{s}.{kind}_work'] for s in systems for kind in ('controls', 'field', 'replace'))
        assert x['work_remaining'] == pytest.approx(queued, abs=WORK), t
        if t < at_start['incident.begins']:
            assert x['work_remaining'] == pytest.approx(0, abs=WORK), t
        else:
            done = loads('controls', 'field', 'replace') - x['work_remaining']
            most = work_completion(loads('controls'), inputs['controls_capacity'], t - at_work('controls'))
            most += work_completion(loads('field', 'replace'), inputs['field_capacity'], t - at_work('field'))
            assert -WORK <= done <= most + WORK, t
        assert -1e-9 <= x['restored_share'] <= 1 + 1e-9, t
        assert -1e-6 <= x['people_under_advisory'] <= people + 1e-6, t
        assert -1e-6 <= x['hospital_hours_constrained'] <= facilities * t + 1e-6, t
        assert x['rework_caused'] == 0, t
    for path, rising in (
        ('unserved_volume', True),
        ('person_days_lost', True),
        ('hospital_hours_constrained', True),
        ('work_remaining', False),
    ):
        row = values[path] if rising else [-value for value in values[path]]
        assert all(b >= a - 1e-6 for a, b in pairwise(row)), path


@pytest.mark.parametrize('has_report', [False, True])
def test_a_field_report_reopens_repair_and_clearance_only_when_observed(has_report):
    model = napkin.load_scenario(PACKAGE / 'variants' / 'juneau')
    edits = {
        'schema_version': napkin.SCHEMA_VERSION,
        'model_hash': model.model_hash,
        'set': {
            'incident.begins': '4 h',
            'juneau.has_setback': has_report,
            'juneau.setback_at': '200 h',
            'juneau.setback_work': '160 work_h',
        },
    }
    config = model.configure(run='delayed_none', edits=edits)
    record = napkin.run(model.program, replace(config, request=replace(config.request, horizon=330)))
    assert record.failure is None and record.end == 330

    def starts(event):
        return [e.t for e in record.entries('start') if e.owner.split('#')[0] == event]

    # By the band rule, a comparison of the time holds from where the time enters its band (`clock`):
    # `t >= 4 h` at 4 h (its band of 4e-9 h is shorter than the crossing tolerance), `since(reported) >=
    # 24 h` at 28 h less 2.4e-8 h, `t >= 200 h` at 200 h less 2e-7 h, and the clearance of 48 h at
    # 48 h less 4.8e-8 h after its sampling starts.
    numerics = config.numerics
    reported, setback = clock(4, numerics), clock(200, numerics)
    recognized = clock(24, numerics, origin=reported)
    assert starts('incident.reported') == pytest.approx([float(reported)], rel=TIME)
    assert starts('responders.recognized') == pytest.approx([float(recognized)], rel=TIME)
    assert starts('juneau.observed_setback') == pytest.approx(
        [float(setback)] if has_report else [], rel=TIME
    )
    restored = starts('juneau.controls_back')
    lost, samples, cleared = (
        starts(f'juneau.{name}') for name in ('pressure_lost', 'sampling_starts', 'cleared')
    )
    assert len(restored) == (2 if has_report else 1)
    assert recognized < restored[0] < setback
    # Each restoration gives the customers their normal use again, so the sampling starts at once.
    assert all(any(t == pytest.approx(sample) for sample in samples) for t in restored)
    # Each advisory ends a clearance time after its sampling starts, and the report adds one only when observed.
    assert len(lost) == len(samples) == len(cleared)
    assert cleared == pytest.approx([float(clock(48, numerics, origin=t)) for t in samples], rel=TIME)
    assert any(t >= setback for t in lost) == has_report
    if has_report:
        assert setback < restored[1] < 330
    keys = ['juneau.controls', 'juneau.controls_added', 'juneau.controls_work', 'juneau.controls_done']
    state, added, pending, done = napkin.read(record, model.program, keys, [0, 4, 199, 200, 330])
    assert state.values == ('INTACT', 'WIPED', 'RESTORED', 'WIPED' if has_report else 'RESTORED', 'RESTORED')
    assert added.values == (0, 600, 600, 760 if has_report else 600, 760 if has_report else 600)
    assert [work + used for work, used in zip(pending.values, done.values)] == pytest.approx(
        added.values, abs=1e-8
    )
