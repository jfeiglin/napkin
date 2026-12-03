"""The historical workforce anchors, mission work accounts and institutional review."""

from math import exp
from pathlib import Path

import pytest

import napkin
from napkin import store

FOLDER = Path(__file__).resolve().parents[1]
YEAR = 8760
# The headcounts of revision 8488047 that the payroll groups keep in proportion (record `pool_accounts`):
# the experts outside research, and the operators and collection specialists among them. The operators of
# the single-share option are its historical alternative.
NONRESEARCH = 39318.95
OPERATORS = 4213.629823936893
ONE_SHARE_OPERATORS = 4190.533498434527
COLLECTION = 32213.1645
RUNS = (
    'ai_fast',
    'no_ai',
    'ai_slow',
    'ai_fast_lessons',
    'surge_today',
    'ai_reversal',
    'dispersed',
    'dispersed_no_ai',
    'defenders_ai',
    'wartime',
    'analysts_one_share',
    'slow_spy_planning',
)
INPUTS = (
    'leadership.experts',
    'researchers.share',
    'analysts.load_now',
    'analysts.one_share',
    'ai_tools.pace',
    'ai_tools.progress_time',
    'ai_tools.review_time',
    'ai_tools.reversal_start',
    'ai_tools.reversal_depth',
    'ai_tools.reversal_time',
    'observations.uptake',
    'defenders.hardening_rate',
    'defenders.ai_hardening',
    'defenders.close_gain',
)


@pytest.fixture(scope='module')
def model():
    compiled = napkin.load_scenario(FOLDER)
    assert not compiled.reports
    assert {r.name for r in compiled.declared.runs} == set(RUNS)
    return compiled


def completed(model, name):
    config = model.configure(name)
    record = store.run(model.program, config)
    assert record.stop is None and record.end == config.request.horizon
    return record


def executed(model, record, paths, times):
    """{path: its values at the times in execution units (people, hours)}."""
    return {
        row.path: [
            value * (float(model.program.unit(row.unit).scale) if row.unit else 1) for value in row.values
        ]
        for row in napkin.read(record, model.program, paths, times)
    }


def inputs(model, record):
    """The inputs of a run in execution units, by path."""
    return {path: values[0] for path, values in executed(model, record, INPUTS, [0]).items()}


def payroll(x):
    """The payroll groups at the start: the research share of the experts, the other groups in the
    proportions of revision 8488047, the analysts the rest, and their capacity at their load."""
    researchers = x['leadership.experts'] * x['researchers.share']
    rest = x['leadership.experts'] - researchers
    operators = rest * (ONE_SHARE_OPERATORS if x['analysts.one_share'] else OPERATORS) / NONRESEARCH
    collection = rest * COLLECTION / NONRESEARCH
    analysts = rest - operators - collection
    return {
        'leadership.experts': x['leadership.experts'],
        'researchers.people': researchers,
        'operators.people': operators,
        'collection_specialists.people': collection,
        'analysts.people': analysts,
        'analysts.capacity': analysts / x['analysts.load_now'],
    }


def paths_in_time(x, t):
    """The adoption curves at `t` hours (general progress and the slower review progress, each a
    saturating curve less a reversal from its start), and the hardening and remediation pace that the
    adoption sets: the larger of the external uptake and the general progress."""
    reversal = x['ai_tools.reversal_depth'] * (
        1 - exp(-max(t - x['ai_tools.reversal_start'], 0) / x['ai_tools.reversal_time'])
    )

    def curve(time):
        return min(max(x['ai_tools.pace'] * (1 - exp(-t / time) - reversal), 0), 1)

    progress = curve(x['ai_tools.progress_time'])
    adoption = max(x['observations.uptake'], progress)
    return {
        'ai_tools.progress': progress,
        'ai_tools.review_progress': curve(x['ai_tools.review_time']),
        'defenders.hardening': x['defenders.hardening_rate'] * t + x['defenders.ai_hardening'] * adoption,
        'defenders.closing': 1 + x['defenders.close_gain'] * adoption,
    }


@pytest.mark.deep
@pytest.mark.parametrize('name', RUNS)
def test_payroll_and_time_paths_follow_the_historical_equations(model, name):
    r = completed(model, name)
    x = inputs(model, r)
    staff = payroll(x)
    groups = executed(model, r, list(staff), [0])
    assert sum(groups[path][0] for path in list(staff)[1:5]) == pytest.approx(
        x['leadership.experts'], rel=1e-12
    )
    for path, (value,) in groups.items():
        assert value == pytest.approx(staff[path], rel=1e-10, abs=1e-12), path
    years = (0, 1, 4, 10, 12, 15, 25)
    series = executed(model, r, list(paths_in_time(x, 0)), [year * YEAR for year in years])
    for i, year in enumerate(years):
        expected = paths_in_time(x, year * YEAR)
        for path, values in series.items():
            assert values[i] == pytest.approx(expected[path], rel=1e-10, abs=1e-12), (year, path)


@pytest.mark.parametrize('run,interval', [('ai_fast', 1), ('wartime', 0.25)])
def test_each_review_accounts_for_completed_work_and_updates_the_service_track_record(model, run, interval):
    record = completed(model, run)
    times = [i * interval * YEAR for i in range(round(25 / interval) + 1)]
    paths = [
        'effects_program.work_rate',
        'effects_program.completed',
        'surveillance_program.work_rate',
        'surveillance_program.completed',
        'governance.track_record',
        'governance.reliance',
        'governance.opening_rate',
        'governance.service_threshold',
    ]
    ev, ec, sv, sc, scores, reliance, opening, threshold = [
        v.values for v in napkin.read(record, model.program, paths, times)
    ]
    assert ec[0] == sc[0] == scores[0] == 0
    assert opening[0] == ev[0] > 0
    for i in range(1, len(times)):
        assert ec[i] - ec[i - 1] == pytest.approx(interval * ev[i - 1], rel=1e-8)
        assert sc[i] - sc[i - 1] == pytest.approx(interval * sv[i - 1], rel=1e-8)
        qualified = ev[i - 1] >= opening[0] * threshold[0]
        assert scores[i] == pytest.approx(
            qualified + (scores[i - 1] - qualified) * exp(-interval / 3), abs=1e-10
        )
        assert reliance[i] == (scores[i] >= 0.7)


def test_reversal_can_reduce_institutional_reliance_after_initial_uptake(model):
    record = completed(model, 'ai_reversal')
    (score,) = napkin.read(
        record, model.program, ['governance.track_record'], [12 * YEAR, 15 * YEAR, 25 * YEAR]
    )
    assert score.values[0] > 0 and score.values[2] < score.values[0]


@pytest.mark.parametrize('demand,burden,availability', [(20, 12, 0.9), (2000, 24, 0.9), (320, 12, 0)])
def test_aggregate_counts_obey_demand_labour_and_availability(model, demand, burden, availability):
    from dataclasses import replace

    from napkin.engine import edits_for

    edits = edits_for(
        model,
        {
            'set': {
                'national_volume.annual_demand': f'{demand} operations/year',
                'national_volume.work_per_case': f'{burden} staff_years/operations',
                'national_volume.availability': availability,
            }
        },
    )
    config = model.configure('ai_fast', edits)
    config = replace(config, request=replace(config.request, horizon=2 * YEAR))
    record = store.run(model.program, config)
    assert record.stop is None and record.end == 2 * YEAR
    paths = ['effects_program.work_rate', 'attacks_per_year', 'total_attacks']
    work, rate, cumulative = [
        v.values for v in napkin.read(record, model.program, paths, [0, YEAR, 2 * YEAR])
    ]
    assert rate == pytest.approx([availability * min(demand, people / burden) for people in work])
    assert cumulative == pytest.approx([0, rate[0], rate[0] + rate[1]])
