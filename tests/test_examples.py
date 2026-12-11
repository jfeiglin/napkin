"""Run the example packages and compare their public readings with independent calculations."""

import json
import math
import re
import shutil
import tomllib
from fractions import Fraction
from itertools import product
from pathlib import Path

import pytest

import napkin
from napkin.engine import SamplingSettings
from napkin.model.language.format import format_text
from napkin.model.language.problems import LanguageError
from napkin.model.library import vocabulary_path
from napkin.paths import ENTRY
from napkin.program.checkpoint import Breakpoint
from tests.comparison_bands import ROUNDING, TIME, band, change, changes_between, clock

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / 'examples'
FOLDERS = sorted(folder for folder in EXAMPLES.iterdir() if (folder / ENTRY).is_file())
PRELUDE = json.loads((ROOT / 'napkin/std/units.json').read_text())
YEAR = PRELUDE['year']['scale']
OUTPUTS = {
    'incident_response_tempo': ('attack.admitted', 'attack.blocked', 'queue.pending', 'queue.completed'),
    'piano_tuners': ('tunings_done',),
    'reservoir': ('reservoir.spilled', 'reservoir.risk_time'),
}
PIANO = EXAMPLES / 'piano_tuners'
RESERVOIR = EXAMPLES / 'reservoir'
SWITCH = 'operator.decide.step[0].do[1]'
ORDER = 'operator.decide#0.order'


def configure(model, settings):
    if not settings:
        return model.configuration
    return model.configure(
        edits={'schema_version': napkin.SCHEMA_VERSION, 'model_hash': model.model_hash, 'set': settings}
    )


def test_the_examples_are_found():
    assert {folder.name for folder in FOLDERS} >= OUTPUTS.keys()


@pytest.mark.parametrize('folder', FOLDERS, ids=lambda folder: folder.name)
def test_an_example_compiles_and_its_default_study_finishes_with_finite_outputs(folder):
    models = napkin.load_package(folder)
    assert tuple(models) == (folder.name,)
    model = models[folder.name]
    assert not model.reports
    records = napkin.study(model)
    assert set(records) == ({r.name for r in model.declared.runs} or {None})
    for name, record in records.items():
        assert record.failure is None and record.end == model.configuration.request.horizon
        reported = napkin.report(
            record,
            model.program,
            model.configure(name),
            OUTPUTS[folder.name],
            [record.end],
            table=model.table,
        )
        assert all(math.isfinite(row.values[0]) for row in reported.values)


@pytest.mark.parametrize('folder', FOLDERS, ids=lambda folder: folder.name)
def test_an_example_is_its_own_formatted_text(folder):
    text = (folder / ENTRY).read_text()
    assert format_text(text) == text


@pytest.mark.parametrize('folder', FOLDERS, ids=lambda folder: folder.name)
def test_each_input_and_output_rests_on_a_record_written_in_place_and_no_source(folder):
    model = napkin.load_scenario(folder)
    paths = [
        value.origin
        for template in model.program.templates
        for value in template.values
        if value.kind == 'input'
    ]
    for path in [*paths, *OUTPUTS[folder.name]]:
        (basis,) = model.table.evidence(path)
        assert not basis.name and not basis.claims and not basis.rests_on and basis.explanation, path
        assert basis.kind in {'assumption', 'identity', 'convention'}, path
    assert all(
        e.kind in {'assumption', 'identity', 'convention'}
        for loc in model.table.locations
        for e in loc.evidence
    )
    assert vocabulary_path(folder / ENTRY) is None
    assert not (folder / 'evidence').exists()


def test_piano_tuners_declares_exactly_the_units_that_it_uses():
    model = napkin.load_scenario(PIANO)
    custom = json.loads((PIANO / 'units.json').read_text())
    parts = {part for unit in model.program.units for part in re.findall(r'[A-Za-z_]\w*', unit.name)}
    assert parts - PRELUDE.keys() == custom.keys()
    for name, declaration in custom.items():
        assert dict(model.program.unit(name).dimension) == declaration['dimensions']


def test_piano_tuners_does_not_compile_without_its_units(tmp_path):
    shutil.copytree(PIANO, tmp_path / 'piano_tuners', ignore=shutil.ignore_patterns('units.json'))
    with pytest.raises(LanguageError) as caught:
        napkin.load_scenario(tmp_path / 'piano_tuners')
    assert any(p.code == 'unit' and 'tuner' in p.message for p in caught.value.problems)


def test_the_rate_of_the_tuners_is_in_a_composed_unit_with_no_entry():
    model = napkin.load_scenario(PIANO)
    template, _ = model.program.member('tuners')
    rate = next(v for v in template.values if v.name == 'rate')
    custom = json.loads((PIANO / 'units.json').read_text())
    assert rate.type.unit == 'tunings/tuner/year' and rate.type.unit not in custom | PRELUDE
    assert model.program.unit(rate.type.unit).scale == Fraction(1, YEAR)


def tunings_done(need, rate, staff, hours):
    return min(need, rate * staff * hours / YEAR)


@pytest.mark.parametrize(
    'settings',
    [{}, {'tuners.staff': 2, 'tuners.rate': 700}, {'tuners.staff': 8, 'tuners.need': 3000}],
    ids=['default', 'fewer tuners', 'the tunings run out'],
)
def test_the_tunings_done_are_the_rate_times_the_tuners_times_the_time(settings):
    model = napkin.load_scenario(PIANO)
    record = napkin.run(model.program, configure(model, settings))
    assert record.failure is None and record.end == YEAR
    times = [YEAR / 2, YEAR]
    need, rate, staff, done, due, total = napkin.read(
        record,
        model.program,
        ['tuners.need', 'tuners.rate', 'tuners.staff', 'tuners.done', 'tuners.due', 'tunings_done'],
        times,
    )
    for i, t in enumerate(times):
        expected = tunings_done(need.values[i], rate.values[i], staff.values[i], t)
        assert total.values[i] == pytest.approx(expected, rel=1e-9)
        assert due.values[i] + done.values[i] == pytest.approx(need.values[i], rel=1e-12)


def test_each_sample_of_the_tuners_draws_its_rate_and_holds_the_closed_form():
    model = napkin.load_scenario(PIANO)
    samples = napkin.monte_carlo(
        model.program,
        model.configuration,
        ['tuners.need', 'tuners.rate', 'tuners.staff', 'tuners.done'],
        [YEAR],
        SamplingSettings(8, 7),
    ).samples
    rates = []
    for sample in samples:
        assert sample.stopped is None
        (need,), (rate,), (staff,), (done,) = sample.values
        assert 600 <= rate <= 1200
        assert done == pytest.approx(tunings_done(need, rate, staff, YEAR), rel=1e-9)
        rates.append(rate)
    assert len(set(rates)) == 8


def test_the_reservoir_is_one_run_with_an_operator_who_sees_and_chooses():
    model = napkin.load_scenario(RESERVOIR)
    assert not model.declared.options and not model.declared.runs
    assert tomllib.loads((RESERVOIR / 'roles.toml').read_text())['entities']['operator'] == 'operator'
    assert 'operator' in tomllib.loads((RESERVOIR / 'style.toml').read_text())['role']['operator']
    session = napkin.Session(model.program, model.configuration, [Breakpoint(SWITCH)], table=model.table)
    session.advance()
    observed = session.view(['reservoir.water', ORDER])
    assert observed.stop.at == SWITCH and observed.stop.t == pytest.approx(40)
    level, choice = observed.values
    assert (level.path, level.unit, level.value) == ('reservoir.water', 'fraction', pytest.approx(0.7))
    assert choice.editable and choice.choices == ('OPEN', 'WAIT') and choice.value == 'OPEN'


def hours_at_risk(start, slope, hours, threshold):
    if not slope:
        return hours if start >= threshold else 0
    crossing = min(hours, max(0, (threshold - start) / slope))
    return hours - crossing if slope > 0 else crossing


# The three published example configurations plus the migration sweep.
SETTINGS = [
    ('0.06', '0.15', '0.8', '0.7'),
    ('0.07', '0.1', '0.7', '0.7'),
    ('0.08', '0.05', '0.8', '0.75'),
    *(
        (a, b, c, '0.7')
        for a, b, c in product(('0.03', '0.06'), ('0.06', '0.15'), ('0.6', '0.7', '0.8'))
        if (a, b, c) != ('0.06', '0.15', '0.8')
    ),
]


@pytest.mark.parametrize('inflow,spillway,risk,level', SETTINGS)
def test_the_water_of_the_reservoir_balances_and_follows_the_operator(inflow, spillway, risk, level):
    model = napkin.load_scenario(RESERVOIR)
    edits = dict(
        zip(
            ('reservoir.inflow', 'reservoir.spillway', 'reservoir.risk', 'operator.level'),
            map(float, (inflow, spillway, risk, level)),
            strict=True,
        )
    )
    configuration = configure(model, edits)
    record = napkin.run(model.program, configuration)
    assert record.failure is None and record.end == 120
    incoming, release = Fraction(inflow) / 24, Fraction(spillway) / 24
    threshold, opening_level, start = Fraction(risk), Fraction(level), Fraction('0.6')
    # The water has the scale 1, so `water >= level` has the band 1e-9 (docs/language/numerics.md, "The
    # comparison band"). The storm passes it in 1e-9 / incoming h, 3e-7 h or more, longer than the
    # crossing tolerance: the operator decides where the water enters the band. The set of the water
    # moves (`at_risk` reads the water), so the engine places the decision to the crossing tolerance
    # after the entry (`changes_between`). From the decision on, the water follows the flows. At the
    # decision it keeps its level, within the band of the opening level, and a comparison with the risk
    # level reads it as the opening level.
    earliest, latest = changes_between(opening_level, incoming, configuration.numerics, start=start, scale=1)
    (decision,) = [e.t for e in record.entries('fire', 'operator.decide.when[0]')]
    assert earliest <= decision <= latest
    opens = Fraction(decision)
    times = (0, 24, 40, 60, 80, 96, 120)
    water, spilled, risk_time = napkin.read(
        record, model.program, ['reservoir.water', 'reservoir.spilled', 'reservoir.risk_time'], times
    )
    for i, at in enumerate(times):
        closed = min(opens, at)
        opened = at - closed
        level_now = start + incoming * at - release * opened
        duration = hours_at_risk(start, incoming, closed, threshold) + hours_at_risk(
            opening_level, incoming - release, opened, threshold
        )
        assert water.values[i] == pytest.approx(float(level_now), rel=1e-9)
        assert spilled.values[i] == pytest.approx(float(release * opened), rel=1e-9)
        assert water.values[i] + spilled.values[i] == pytest.approx(float(start + incoming * at), rel=1e-9)
        assert risk_time.values[i] == pytest.approx(float(duration), abs=1e-6)


def test_an_operator_who_waits_lets_no_water_out_and_is_at_risk_for_longer():
    model = napkin.load_scenario(RESERVOIR)
    session = napkin.Session(model.program, model.configuration, [Breakpoint(SWITCH)])
    session.advance()
    session.edit(ORDER, 'WAIT')
    session.advance()
    waited = session.record
    default = napkin.run(model.program, model.configuration)
    assert waited.failure is None and default.failure is None and waited.end == default.end == 120
    times = (40, 80, 120)
    water, spilled, risk = napkin.read(
        waited, model.program, ['reservoir.water', 'reservoir.spilled', 'reservoir.risk_time'], times
    )
    assert water.values == pytest.approx((0.7, 0.8, 0.9))
    assert spilled.values == (0, 0, 0)
    assert risk.values == pytest.approx((0, 0, 40), abs=1e-6)
    (usual_risk,) = napkin.read(default, model.program, ['reservoir.risk_time'], times)
    assert all(a <= b + 1e-6 for a, b in zip(usual_risk.values, risk.values, strict=True))


@pytest.mark.parametrize(
    ('name', 'contained_at', 'admitted', 'blocked', 'work_at_containment'),
    [
        ('standard', 9, 3, 4, 1),
        ('rapid_response', 3, 1, 6, 0),
        ('frequent_attempts', 9, 9, 16, 12),
        ('frequent_with_rapid_response', 3, 3, 22, 4),
    ],
)
def test_attack_and_response_clocks_set_the_workload(
    name, contained_at, admitted, blocked, work_at_containment
):
    model = napkin.load_scenario(EXAMPLES / 'incident_response_tempo')
    record = napkin.run(model.program, model.configure(name))
    assert record.failure is None
    paths = ['response.phase', *OUTPUTS['incident_response_tempo']]
    phase, arrived, stopped, pending, completed = napkin.read(
        record, model.program, paths, [contained_at, 24]
    )
    assert phase.values == ('CONTAINED', 'CONTAINED')
    assert arrived.values == (admitted, admitted)
    assert stopped.values[-1] == blocked
    assert pending.values == pytest.approx((work_at_containment, 0))
    assert completed.values[-1] == pytest.approx(2 * admitted)


def recovery_attempts(work, detection, containment, numerics):
    """The attempts of a run that links the next attempt to the recovery, by the band rule, and how
    many of them come before containment.

    Each admitted attempt adds `work` to the queue. `queue.recover` waits until the queue is empty
    (`until this.pending <= 0 h`) and starts the next attempt 1 h later. The queue has the scale 24 h,
    so that comparison has the band 2.4e-8 h at 0 h. The crew clears the queue at 1 h an hour from the
    detection and passes the band in 2.4e-8 h, longer than the crossing tolerance: the gate releases
    where the queue enters the band (`change`), and the queue keeps that level, the band (change 46).
    So the first release comes the work less 2.4e-8 h after the detection, and each later one comes the
    work after its attempt. Containment blocks an attempt from where `since(response.detect) >=
    containment` holds (`clock`), and the sequence ends there."""
    kept = band(0, numerics, scale=24)
    attempts, queue, origin = [Fraction(0)], Fraction(work), Fraction(detection)
    while attempts[-1] < clock(containment, numerics, origin=detection):
        attempts.append(change(0, -1, numerics, origin=origin, start=queue, scale=24) + 1)
        queue, origin = kept + work, attempts[-1]
    return attempts, len(attempts) - 1


@pytest.mark.parametrize(
    ('run', 'work', 'detection', 'containment', 'admitted'),
    [
        # Attempts at 0 h, then at 6 and 9 h less 2.4e-8 h: the third comes before containment at 9 h
        # less 6e-9 h, and containment blocks the fourth, at 12 h less 2.4e-8 h.
        ('recovery_linked', 2, 3, 6, 3),
        # Attempts at 0 h, then at 7 and 11 h less 2.4e-8 h: containment blocks the third.
        ('recovery_linked', 3, 3, 6, 2),
        # Attempts at 0 h, then at 4 h less 2.4e-8 h: containment at 3 h blocks the second.
        ('recovery_linked_rapid', 2, 1, 2, 1),
    ],
)
def test_recovery_timing_determines_when_the_next_attempt_arrives(
    run, work, detection, containment, admitted
):
    from napkin.engine import edits_for

    model = napkin.load_scenario(EXAMPLES / 'incident_response_tempo')
    edits = edits_for(model, {'set': {'attack.work_per_attempt': f'{work} h'}})
    configuration = model.configure(run, edits)
    record = napkin.run(model.program, configuration)
    assert record.failure is None
    attempts, before = recovery_attempts(work, detection, containment, configuration.numerics)
    assert before == admitted
    assert [entry.t for entry in record.entries('start') if entry.part == 'attack.attempt'] == pytest.approx(
        [float(t) for t in attempts], rel=TIME
    )
    results = napkin.read(
        record, model.program, ['attack.admitted', 'attack.blocked', 'queue.pending', 'queue.completed'], [24]
    )
    arrived, blocked, pending, completed = (row.values[0] for row in results)
    assert (arrived, blocked) == (admitted, 1)
    # The queue keeps the level at which it entered its band: the band, less the rate times the
    # rounding of the time of that entry. The work that the crew did is the rest of the work admitted.
    kept = band(0, configuration.numerics, scale=24)
    assert kept - ROUNDING * math.ulp(24) <= pending <= kept
    assert completed + pending == pytest.approx(work * admitted, rel=TIME)
