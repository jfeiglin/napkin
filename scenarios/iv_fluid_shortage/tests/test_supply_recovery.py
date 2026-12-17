"""Recovery, finite work queues, transport and physical lot holds."""

import math
from fractions import Fraction

import pytest

from napkin.program.config import Numerics
from scenarios.iv_fluid_shortage.tests.clinical_industrial_damage_support import readings, record, starts
from tests.comparison_bands import ROUNDING, TIME, band, change, clock

WORK = (
    'release_team.ordinary_left',
    'release_team.to_reconcile',
    'release_team.reserve',
    'release_team.work_done',
)
# The times of the scenario follow the band rule (docs/language/numerics.md), with the default
# numerical settings. Its clocks compare times in h: `since(x) >= D` holds from D (1 - 1e-9) after x,
# where 1e-9 D is longer than the crossing tolerance (`clock`). Its work stocks have the scale
# 1000 work_h, so a stage of work ends where its stock enters the band of 0, 1e-6 work_h, 1e-6 / pace h
# before the stock is empty (`change`). The event that ends the stage stops that work there, so the
# stock keeps its level at the entry of its band (`keeps`): a stock at rest inside its band counts as on
# its bound (docs/design/decisions.md, change 29, rule 3). A stock that the team still works on where it
# enters its band meets 0 at its root (change 47), and keeps nothing. The delays of stages (`after D`)
# have no band. The stocks move on lines, and a comparison of the time, or of one stock on its line
# with what holds, has its change from the line in exact arithmetic: each time below is exact, to the
# rounding of the times (`TIME`).
NUMERICS = Numerics()


def procured(delay=72):
    """When the hospitals start emergency procurement: `since(manufacturer.stops_shipping) >= delay`,
    from 0 h."""
    return clock(delay, NUMERICS)


def ready(pace, *stages):
    """When the release team, from 0 h, ends its stages of work one after the other at `pace`."""
    at = Fraction(0)
    for work in stages:
        at = change(0, -pace, NUMERICS, origin=at, start=work, scale=1000)
    return at


def keeps(rate, at, scale=1000, added=0):
    """The level of a stock with the scale `scale` that entered the band of 0 at `rate` before the time
    `at`, where a stage stopped its motion, with `added` since: the band, to the rate times the rounding
    of the time of the entry. Inside its band and at rest, the stock counts as on its bound and keeps
    that level (docs/design/decisions.md, change 29, rule 3)."""
    return pytest.approx(float(band(0, NUMERICS, scale) + added), abs=rate * ROUNDING * math.ulp(float(at)))


def on_time(times):
    return pytest.approx([float(t) for t in times], rel=TIME)


@pytest.mark.parametrize(
    ('run', 'pace', 'stages', 'total'),
    [
        ('near_ideal', 2, [504], 504),
        ('subpar', 1, [504], 504),
        ('minimal', 0.6, [504], 504),
        ('near_ideal_persistent', 2, [504, 168], 1008),
        ('subpar_persistent', 1, [504, 168], 1008),
        ('subpar_persistent_human', 1, [504, 168], 1008),
        ('minimal_persistent', 0.6, [504, 168], 1008),
    ],
)
def test_named_runs_keep_qualification_work_and_shipping_lead(run, pace, stages, total):
    r = record(run)
    events = starts(r)
    # Procurement and containment come before the work is done: the release comes where the work ends.
    release = ready(pace, *stages)
    assert [events['release_team.restart_release'], events['deliveries.first_arrival']] == on_time(
        [release, clock(24, NUMERICS, origin=release)]
    )
    at = events['release_team.restart_release']
    hours = sorted({0, 0.001, 72, 168, 1440, *events.values()})
    work = readings(r, WORK, hours)
    assert all(sum(parts) == pytest.approx(total) for parts in zip(*work.values(), strict=True))
    assert work[WORK[0]][0] == 504
    # At the release the ordinary work keeps its band, and so does the reconciliation work of a
    # persistent run: the event that ends each stage (`ready_without_changes` or `ordinary_work_done`,
    # then `work_ready`) sets a state in which the team does no more of that work, so its queue stops
    # where it enters its band (change 29, rule 3). The product work stays in the reserve.
    i = hours.index(at)
    assert work[WORK[0]][i] == keeps(pace, release)
    assert work[WORK[1]][i] == (keeps(pace, release) if len(stages) == 2 else 0)
    assert work[WORK[2]][i] == total - sum(stages)


@pytest.mark.parametrize('procurement', [60, 63, 72])
def test_review_before_at_or_after_ordinary_completion_is_done_before_release(procurement):
    r = record(
        'subpar_persistent',
        **{
            'hospitals.start_delay': procurement,
            'manufacturer.containment_time': 80,
            'release_team.pace': 8,
            'records.released_lot': 'CLEAR',
        },
    )
    events = starts(r)
    release = max(80, max(63, procurement) + 168 / 8)
    assert events['release_team.restart_release'] == pytest.approx(release)
    assert events['deliveries.first_arrival'] == pytest.approx(release + 24)
    assert readings(r, WORK, [release])[WORK[-1]] == pytest.approx([672])
    assert 'manufacturer.discrepancy_confirmed' not in events


def test_zero_extra_work_and_simultaneous_containment_still_require_physical_transport():
    r = record(
        'subpar_persistent',
        **{
            'release_team.records_work': 0,
            'release_team.pace': 2.1,
            'manufacturer.containment_time': 240,
            'hospitals.start_delay': 240,
            'records.released_lot': 'CLEAR',
        },
    )
    events = starts(r)
    assert [
        events[n]
        for n in (
            'release_team.ready_without_changes',
            'hospitals.emergency_procurement',
            'manufacturer.containment_complete',
            'release_team.restart_release',
            'deliveries.first_arrival',
        )
    ] == pytest.approx([240, 240, 240, 240, 264])
    assert readings(r, WORK, [100])[WORK[0]] == pytest.approx([294])
    assert 'release_team.ordinary_work_done' not in events


def test_routine_review_can_include_a_finite_extra_task():
    r = record(**{'release_team.records_work': 24})
    assert readings(r, WORK, [0])[WORK[0]] == pytest.approx([528])
    assert [starts(r)['deliveries.first_arrival']] == on_time([clock(24, NUMERICS, origin=ready(1, 528))])


def test_disabled_release_keeps_qualified_inventory_and_courses_accounted():
    r = record(**{'manufacturer.release_allowed': False})
    assert 'deliveries.first_arrival' not in starts(r)
    counts = readings(
        r,
        [
            'resuscitation_patients.eligible',
            'resuscitation_patients.timely',
            'resuscitation_patients.unserved',
        ],
        [1440],
    )
    assert sum(values[0] for values in counts.values()) == pytest.approx(18000)


def test_product_check_posts_the_hold_and_the_reconciliation_work_in_one_stage():
    r = record(
        'subpar_persistent',
        **{'manufacturer.time_to_find': 24, 'release_team.product_work': 24, 'manufacturer.reset_delay': 168},
    )
    # The product check starts 0.25 h after the release and finds the discrepancy 24 h later. The team
    # reconciles the 24 work_h before the records service is back, 168 h after the release, so the
    # reconciliation ends then, and the fluid arrives 24 h later.
    release = ready(1, 504, 168)
    hold = clock(24, NUMERICS, origin=release + Fraction('0.25'))
    reconciled = clock(168, NUMERICS, origin=release)
    times = starts(r)
    assert [
        times[event]
        for event in (
            'manufacturer.discrepancy_confirmed',
            'release_team.reconciled_against_product',
            'deliveries.arrival_after_reconciliation',
        )
    ] == on_time([hold, reconciled, clock(24, NUMERICS, origin=reconciled)])
    keys = [
        *WORK,
        'deliveries.state',
        'resuscitation_reserve.stock',
        'resuscitation_reserve.held',
        'other_care_reserve.held',
    ]
    found = times['manufacturer.discrepancy_confirmed']
    at = [
        found - 0.001,
        found,
        found + 1,
        times['release_team.reconciled_against_product'],
        times['deliveries.arrival_after_reconciliation'],
    ]
    obs = readings(r, keys, at)
    assert obs['deliveries.state'] == ('ARRIVING', 'HELD', 'HELD', 'HELD', 'ARRIVING')
    # The reconciliation work keeps its band where `work_ready` stops the team, before the release
    # (change 29, rule 3), and the hold moves the 24 work_h of the product work into it: 24 work_h and
    # the band at the hold, 23 work_h and the band 1 h later. `reconciled_against_product` waits for the
    # records service too, which is back 168 h after the release. So where the queue enters its band,
    # 24 h after the hold, the team works on, and the queue meets 0 at its root, 1e-6 h later
    # (change 47). It is empty from then on: at the reconciliation and at the arrival.
    stopped = [keeps(1, at[-1], added=work) for work in (0, 24, 23)]
    assert list(obs[WORK[1]]) == [*stopped, 0, 0]
    assert obs[WORK[2]][:2] == pytest.approx([24, 0])
    assert obs['resuscitation_reserve.held'][:2] == pytest.approx([0, 6.25])
    # The reserve for other care ran empty at 360 h less its band (scale 9000 L: 9e-6 L at 25 L/h).
    # The stage of `runs_out` stops its use there, and from the first arrival the deliveries give what
    # it uses: it rests inside its band and keeps that level (change 29, rule 3). The hold sets it
    # aside.
    assert list(obs['other_care_reserve.held'][:2]) == [0, keeps(25, found, scale=9000)]
    assert obs['resuscitation_reserve.stock'][0] - obs['resuscitation_reserve.stock'][1] == pytest.approx(
        6.25
    )


@pytest.mark.parametrize('reset_delay', [0, 168, 24.25])
def test_credentials_are_revoked_on_a_confirmed_hold_or_the_scheduled_reset(reset_delay):
    r = record(
        'subpar_persistent',
        **{'manufacturer.time_to_find': 24, 'manufacturer.reset_delay': reset_delay},
    )
    # The scheduled reset comes `reset_delay` after the release (a band of 1e-9 h at 0 h is shorter than
    # the crossing tolerance: at the release itself). The hold comes 24 h after the product check, 0.25 h
    # after the release: with 24.25 h, the reset comes 2.5e-10 h before the hold, as the band of 24.25 h
    # is that much longer than the band of 24 h.
    release = ready(1, 504, 168)
    reset = clock(reset_delay, NUMERICS, origin=release)
    hold = clock(24, NUMERICS, origin=release + Fraction('0.25'))
    assert [entry.t for entry in r.entries('start', 'manufacturer.credentials_reset')] == on_time([reset])
    revoking = ('manufacturer.credentials_reset', 'manufacturer.discrepancy_confirmed')
    revoked = min(entry.t for entry in r.entries('start') if entry.part in revoking)
    assert [revoked] == on_time([min(reset, hold)])
    values = readings(r, ['release_systems.credentials'], [revoked - 0.001, revoked, 1440])
    assert values['release_systems.credentials'] == ('UNCHANGED', 'RESET', 'RESET')


def test_holding_an_empty_reserve_uses_its_accepted_balance():
    from napkin.engine import edits_for
    from napkin.engine.timeline import run
    from scenarios.iv_fluid_shortage.tests.clinical_industrial_damage_support import model

    m = model()
    changes = {'manufacturer.time_to_find': 24, 'manufacturer.reset_delay': 168}
    config = m.configure('subpar_persistent', edits_for(m, {'set': changes}))
    r = run(m.program, config)
    assert r.failure is None and r.end == 1440
    hold = starts(r)['manufacturer.discrepancy_confirmed']
    assert [starts(r)['manufacturer.credentials_reset']] == on_time(
        [clock(168, NUMERICS, origin=ready(1, 504, 168))]
    )
    assert readings(r, ['release_systems.credentials'], [hold])['release_systems.credentials'] == ('RESET',)
    at_hold = readings(r, ['other_care_reserve.held', 'resuscitation_reserve.held'], [hold])
    # The empty reserve for other care keeps its band (scale 9000 L), where it ran empty at 25 L/h: the
    # stage of `runs_out` stopped its use there, and it rests inside its band (change 29, rule 3).
    assert list(at_hold['other_care_reserve.held']) == [keeps(25, hold, scale=9000)]
    assert at_hold['resuscitation_reserve.held'] == pytest.approx([6.25])


@pytest.mark.parametrize(
    ('name', 'notices', 'reviews', 'clearance'),
    [
        ('fixed_quality_review', [0, 240], [0, 336], 672),
        ('followup_quality_review', [0, 576], [0, 576], 912),
        ('expedited_quality_review', [0, 240], [0, 240], 408),
    ],
)
def test_quality_review_clock_enters_release_and_downstream_product_checks(name, notices, reviews, clearance):
    """The notices, the reviews and the clearance come the given hours after the start of emergency
    procurement. The release comes when the work is ready and the notices are cleared, the later of the
    two (containment comes before both)."""
    r = record(name)
    assert r.failure is None and r.end == 1440
    procurement = procured()
    assert [e.t for e in r.entries('start', 'quality_review.notice')] == on_time(
        [procurement + h for h in notices]
    )
    assert [e.t for e in r.entries('start', 'quality_review.review')] == on_time(
        [procurement + h for h in reviews]
    )
    release = max(procurement + clearance, ready(1, 504, 168))
    events = starts(r)
    assert [
        events[event]
        for event in (
            'release_team.restart_release',
            'deliveries.first_arrival',
            'manufacturer.credentials_reset',
            'manufacturer.discrepancy_confirmed',
        )
    ] == on_time(
        [
            release,
            clock(24, NUMERICS, origin=release),
            clock(24, NUMERICS, origin=release),
            clock(216, NUMERICS, origin=release + Fraction('0.25')),
        ]
    )
    result = readings(r, ['quality_review.cleared_at', 'quality_review.completed'], [r.end])
    assert list(result['quality_review.cleared_at']) == on_time([procurement + clearance])
    assert result['quality_review.completed'] == (2,)


def test_seeded_reviews_compare_both_schedules_and_staffing_under_the_same_demand():
    from napkin.spread import spread
    from scenarios.iv_fluid_shortage.tests.clinical_industrial_damage_support import model

    paths = ['quality_review.effort', 'quality_review.gap', 'quality_review.cleared_at']
    m = model()
    by_run = {}
    for name, capacity in [
        ('fixed_quality_review', 1),
        ('followup_quality_review', 1),
        ('expedited_quality_review', 2),
    ]:
        result = spread(m, paths, run=name, samples=3, seed=23)
        assert result.refused is None and len(result.samples) == 3
        demand = {}
        for sample in result.samples:
            (effort,), (gap,), (cleared,) = sample.values
            assert 288 <= effort <= 384 and 180 <= gap <= 300
            demand[sample.seed] = effort, gap
            duration = effort / capacity
            second_start = duration + gap if name == 'followup_quality_review' else max(gap, duration)
            assert cleared == pytest.approx(float(procured()) + second_start + duration, abs=1e-8, rel=0)
        by_run[name] = demand
    fixed = by_run['fixed_quality_review']
    assert fixed == by_run['expedited_quality_review'] == by_run['followup_quality_review']
    assert len({effort for effort, _ in fixed.values()}) == len({gap for _, gap in fixed.values()}) == 3


@pytest.mark.parametrize(('window', 'accepted', 'cleared'), [(240, 1, 336), (241, 2, 1008)])
def test_intake_closes_at_the_named_hour_and_review_effort_changes_clearance(window, accepted, cleared):
    """The follow-up notice comes 240 h after the start of emergency procurement: within a window of
    241 h, and not within a window of 240 h (inside the band of 240 h, `<` does not hold). The reviews
    clear the notices `cleared` hours after that start."""
    r = record(
        'fixed_quality_review',
        **{'quality_review.intake_window': window, 'quality_review.followup_effort': 2},
    )
    assert r.failure is None and r.end == 1440
    values = readings(
        r, ['quality_review.received', 'quality_review.completed', 'quality_review.cleared_at'], [1440]
    )
    assert values['quality_review.received'] == values['quality_review.completed'] == (accepted,)
    assert list(values['quality_review.cleared_at']) == on_time([procured() + cleared])


@pytest.mark.parametrize(
    ('name', 'limit', 'notices', 'reviews', 'clearance'),
    [
        ('fixed_quality_review', 1, [10], [10], 178),
        ('fixed_quality_review', 3, [10, 58, 106], [10, 178, 346], 514),
        ('followup_quality_review', 3, [10, 226, 442], [10, 226, 442], 610),
        ('fixed_quality_review', 3, [], [], None),
    ],
)
def test_notice_limit_and_first_delay_follow_the_procurement_clock(name, limit, notices, reviews, clearance):
    """The notices, the reviews and the clearance come the given hours after the start of emergency
    procurement, 60 h after the stop."""
    r = record(
        name,
        **{
            'hospitals.start_delay': 60,
            'quality_review.first_delay': 10,
            'quality_review.notice_limit': limit,
            'quality_review.capacity': 2,
            'quality_review.interval': 48,
            'quality_review.intake_window': 960 if notices else 9,
        },
    )
    assert r.failure is None and r.end == 1440
    procurement = procured(60)
    assert [e.t for e in r.entries('start', 'quality_review.notice')] == on_time(
        [procurement + h for h in notices]
    )
    assert [e.t for e in r.entries('start', 'quality_review.review')] == on_time(
        [procurement + h for h in reviews]
    )
    cleared = starts(r).get('quality_review.clearance')
    assert cleared is None if clearance is None else [cleared] == on_time([procurement + clearance])


def test_notice_arriving_as_a_review_finishes_starts_one_new_review():
    r = record(
        'fixed_quality_review',
        **{
            'quality_review.notice_limit': 3,
            'quality_review.capacity': 2,
            'quality_review.interval': 168,
        },
    )
    assert r.failure is None and r.end == 1440
    # Each notice comes 168 h after the one before, as a review of 168 h finishes.
    hours = on_time([procured() + h for h in (0, 168, 336)])
    assert [e.t for e in r.entries('start', 'quality_review.notice')] == hours
    assert [e.t for e in r.entries('start', 'quality_review.review')] == hours
    assert [starts(r)['quality_review.clearance']] == on_time([procured() + 504])


def test_future_notice_has_no_effect_on_release_inventory_or_supply():
    baseline = record('subpar_persistent_human')
    future = record(
        'fixed_quality_review', **{'quality_review.first_delay': 1440, 'records.released_lot': 'CLEAR'}
    )
    assert future.failure is None and future.end == baseline.end == 1440
    assert 'quality_review.notice' not in starts(future)
    for event in (
        'release_team.restart_release',
        'deliveries.first_arrival',
        'manufacturer.credentials_reset',
    ):
        assert starts(future)[event] == starts(baseline)[event]
    paths = ['deliveries.delivery_rate', 'other_care_reserve.stock', 'other_care_reserve.deficit']
    assert readings(future, paths, [72, 671, 672, 695, 696, 1440]) == readings(
        baseline, paths, [72, 671, 672, 695, 696, 1440]
    )


def test_late_notice_pauses_and_resumes_hospital_supply_after_transport():
    r = record(
        'fixed_quality_review',
        **{
            'quality_review.notice_limit': 1,
            'quality_review.first_delay': 700,
            'records.released_lot': 'CLEAR',
        },
    )
    assert r.failure is None and r.end == 1440
    events = starts(r)
    release = ready(1, 504, 168)
    assert [events['release_team.restart_release'], events['deliveries.first_arrival']] == on_time(
        [release, clock(24, NUMERICS, origin=release)]
    )
    # The notice comes 700 h after the start of procurement, and its review of 336 h clears it. Each of
    # the two documentation updates reaches the hospitals 24 h after it.
    notice, cleared = events['quality_review.notice'], events['quality_review.clearance']
    assert [notice, cleared] == on_time([procured() + 700, procured() + 1036])
    times = [notice - 1, notice, notice + 23, notice + 24, cleared, cleared + 23, cleared + 24]
    values = readings(
        r, ['quality_review.cleared', 'deliveries.available', 'other_care_reserve.unmet_rate'], times
    )
    assert values['quality_review.cleared'] == (True, False, False, False, True, True, True)
    assert values['deliveries.available'] == (True, True, True, False, False, False, True)
    assert values['other_care_reserve.unmet_rate'] == pytest.approx([0, 0, 0, 25, 25, 25, 0])
