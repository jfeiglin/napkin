"""Defensive attention and recovery under observed pressure, independent of its source."""

from dataclasses import replace
from math import exp, inf
from pathlib import Path

import pytest

from napkin.engine import edits_for, read, run
from napkin.model import load_scenario
from tools import catalogue
from tools.publish.brief import brief_of
from tools.publish.readings import render

FOLDER = Path(__file__).resolve().parents[1]
YEAR = 8760
# Four observed workloads: the reference, none, a sustained high one with defensive tooling and lasting
# improvement, and a pulse with a faster adjustment.
CASES = {
    'reference': {},
    'quiet': {'observations.initial': 0, 'observations.during': 0, 'observations.later': 0},
    'response': {
        'observations.initial': 4,
        'observations.during': 4,
        'observations.later': 4,
        'defenders.hardening_rate': 0.05,
        'defenders.ai_hardening': 0.5,
        'observations.uptake': 0.6,
    },
    'pulse': {'observations.during': 5, 'observations.later': 0.5, 'defenders.calm_rate': 3},
}
YEARS = (0, 0.25, 0.75, 1, 1.5, 2, 3, 5, 12, 25)
INPUTS = (
    'observations.initial',
    'observations.during',
    'observations.later',
    'observations.change_at',
    'observations.duration',
    'observations.uptake',
    'defenders.alert_now',
    'defenders.calm_rate',
    'defenders.attention_cap',
    'defenders.hardening_rate',
    'defenders.ai_hardening',
    'defenders.close_gain',
)


@pytest.fixture(scope='module')
def model():
    compiled = load_scenario(FOLDER / 'model.scn')
    assert not compiled.reports
    return compiled


def replay(model, changes, max_step=None):
    config = model.configure(edits=edits_for(model, {'set': changes}))
    if max_step is not None:
        config = replace(config, numerics=replace(config.numerics, max_step=max_step))
    record = run(model.program, config)
    assert record.stop is None and record.end == 25 * YEAR
    return record


def inputs(model, record):
    """The inputs of a run in execution units (hours), by path."""
    return {
        row.path: row.values[0] * (float(model.program.unit(row.unit).scale) if row.unit else 1)
        for row in read(record, model.program, INPUTS, [0])
    }


def equations(x, t):
    """The five readings of the defensive equations at `t` hours, from the inputs `x`: the observed
    pressure (one level before the change, one during it, one after it), the sustained attention that it
    calls for (a saturating response, today's level at the reference workload), the attention that
    relaxes toward that level at the adjustment rate from today's level, the hardening (a yearly
    improvement and a gain in proportion to the uptake) and the remediation pace."""
    change, end = x['observations.change_at'], x['observations.change_at'] + x['observations.duration']
    levels = (
        (change, x['observations.initial']),
        (end, x['observations.during']),
        (inf, x['observations.later']),
    )
    alert, cap, rate = x['defenders.alert_now'], x['defenders.attention_cap'], x['defenders.calm_rate']

    def target(pressure):
        return alert * cap * pressure / (pressure + cap - 1)

    attention, start = alert, 0.0
    for until, pressure in levels:
        goal = target(pressure)
        attention = goal + (attention - goal) * exp(-rate * (min(t, until) - start))
        if t <= until:
            break
        start = until
    pressure = next(level for until, level in levels if t < until)
    uptake = x['observations.uptake']
    return (
        pressure,
        target(pressure),
        attention,
        x['defenders.hardening_rate'] * t + x['defenders.ai_hardening'] * uptake,
        1 + x['defenders.close_gain'] * uptake,
    )


@pytest.mark.parametrize('case', CASES)
def test_the_defensive_readings_follow_their_equations(model, case):
    record = replay(model, CASES[case])
    x = inputs(model, record)
    paths = [
        'observations.pressure',
        'defenders.attention_target',
        'defenders.alertness',
        'defenders.hardening',
        'defenders.closing',
    ]
    hours = [year * YEAR for year in YEARS]
    actual = read(record, model.program, paths, hours)
    assert all(row.unit == 'ratio' for row in actual)
    for index, (year, t) in enumerate(zip(YEARS, hours, strict=True)):
        for row, expected in zip(actual, equations(x, t), strict=True):
            assert row.values[index] == pytest.approx(expected, rel=1e-7, abs=1e-8), (case, year, row.path)


def test_attention_follows_the_pulse_and_recovers_on_both_step_limits(model):
    changes = CASES['pulse']
    years = [0, 1 - 1e-4, 1, 1.25, 1.75, 2, 2.25, 3, 6, 25]
    high = 0.05 * 6 * 5 / (5 + 6 - 1)
    low = 0.05 * 6 * 0.5 / (0.5 + 6 - 1)
    end_of_pulse = high + (0.05 - high) * exp(-3)
    for step in (7 * 24, 24):
        record = replay(model, changes, step)
        pressure, attention = read(
            record, model.program, ['observations.pressure', 'defender_attention'], [t * YEAR for t in years]
        )
        assert pressure.values == tuple(1 if t < 1 else 5 if t < 2 else 0.5 for t in years)
        for t, observed in zip(years, attention.values, strict=True):
            if t <= 1:
                expected = 0.05
            elif t <= 2:
                expected = high + (0.05 - high) * exp(-3 * (t - 1))
            else:
                expected = low + (end_of_pulse - low) * exp(-3 * (t - 2))
            assert observed == pytest.approx(expected, abs=2e-9), (step, t, observed, expected)


def test_brief_reports_the_defensive_observations_and_the_two_distinct_indices(model):
    assert brief_of(model).show == (
        'observations.pressure',
        'defenders.attention_target',
        'defender_attention',
        'defenders.hardening',
        'defenders.closing',
    )
    record = replay(model, CASES['response'])
    attention, hardening, remediation = read(
        record,
        model.program,
        ['defender_attention', 'defenders.hardening', 'defenders.closing'],
        [0, 5 * YEAR, 25 * YEAR],
    )
    assert attention.values[0] < attention.values[1] < attention.values[2]
    assert hardening.values == pytest.approx([0.3, 0.55, 1.55])
    assert remediation.values == pytest.approx([2.2] * 3)


def test_catalogue_entry_and_leaf_share_the_defensive_equations(model):
    entry = catalogue.entries()['cyber_learning_loop']
    assert entry.parent == FOLDER.parent
    canonical = load_scenario(entry)
    assert not canonical.reports
    strategic = run(canonical.program, canonical.configure('no_ai'))
    leaf = replay(model, {})
    times = [year * YEAR for year in YEARS]
    paths = brief_of(model).show
    for left, right in zip(
        read(strategic, canonical.program, paths, times), read(leaf, model.program, paths, times), strict=True
    ):
        assert left.path == right.path and left.values == pytest.approx(right.values)
    assert render(model) == (FOLDER / 'results/readings.md').read_text()
