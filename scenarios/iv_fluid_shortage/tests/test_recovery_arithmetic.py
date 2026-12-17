"""The recovery of the named runs and of four edited responses against the arithmetic of the model: the
times of the recovery events, the fluid of the two reserves and of the deliveries, the release team's
work, the patients, the costs and the clinical outcomes reported after their delay."""

import math
from fractions import Fraction

import pytest

import napkin
from napkin.engine import edits_for
from napkin.engine.report import Lag, report
from napkin.program.config import Numerics
from napkin.program.record import Unavailable
from scenarios.iv_fluid_shortage.tests.clinical_industrial_damage_support import model, record
from tests.comparison_bands import TIME, band, change, clock

pytestmark = pytest.mark.deep

HOURS = (0, 6, 24, 72, 168, 240, 360, 504, 528, 672, 696, 720, 888.25, 1008, 1224.25, 1248.25, 1440)
# The seven named runs, and four responses edited from them: more staff and an earlier product check, a
# three-day hospital buffer without outside rescue, no release, and late emergency procurement.
CASES = {
    'near_ideal': ('near_ideal', {}),
    'subpar': ('subpar', {}),
    'minimal': ('minimal', {}),
    'subpar_persistent': ('subpar_persistent', {}),
    'subpar_persistent_human': ('subpar_persistent_human', {}),
    'near_ideal_persistent': ('near_ideal_persistent', {}),
    'minimal_persistent': ('minimal_persistent', {}),
    'staff_and_check': (
        'subpar_persistent',
        {'release_team.pace': 1.4, 'manufacturer.time_to_find': 180, 'release_team.product_work': 200},
    ),
    'hospital_buffer': ('subpar', {'hospitals.days_on_hand': 3, 'hospitals.rescue_capacity': 0}),
    'closed_release': ('subpar', {'manufacturer.release_allowed': False}),
    'late_procurement': ('subpar', {'hospitals.start_delay': 210}),
}
INPUTS = (
    'manufacturer.study_length',
    'manufacturer.containment_time',
    'manufacturer.release_allowed',
    'manufacturer.reset_delay',
    'manufacturer.time_to_find',
    'manufacturer.value_added_rate',
    'manufacturer.recovery_cost',
    'hospitals.start_delay',
    'hospitals.days_on_hand',
    'hospitals.rescue_capacity',
    'hospitals.procedure_volume',
    'hospitals.procedure_value',
    'release_team.ordinary_work',
    'release_team.pace',
    'release_team.records_work',
    'release_team.product_work',
    'records.initial_review',
    'records.released_lot',
    'records.sample_delay',
    'deliveries.lead_time',
    'deliveries.daily_supply',
    'deliveries.shipping_cost',
    'other_makers.daily_supply',
    'resuscitation_reserve.daily_need',
    'other_care_reserve.daily_need',
    'resuscitation_patients.course_volume',
    'high_risk_patients.share',
    'high_risk_patients.untreated_risk',
    'high_risk_patients.treated_risk',
    'high_risk_patients.serious_share',
    'high_risk_patients.harm_delay',
)
EVENTS = (
    'hospitals.emergency_procurement',
    'manufacturer.containment_complete',
    'release_team.restart_release',
    'deliveries.first_arrival',
    'manufacturer.records_restored',
    'manufacturer.discrepancy_confirmed',
    'release_team.reconciled_against_product',
    'deliveries.arrival_after_reconciliation',
)
STOCKS = (
    'resuscitation_reserve.stock',
    'other_care_reserve.stock',
    'resuscitation_reserve.used',
    'other_care_reserve.used',
    'resuscitation_reserve.held',
    'other_care_reserve.held',
    'release_team.ordinary_left',
    'release_team.to_reconcile',
    'release_team.reserve',
    'release_team.work_done',
    'deliveries.supply_left',
    'resuscitation_patients.eligible',
    'resuscitation_patients.timely',
    'resuscitation_patients.unserved',
    'high_risk_patients.eligible',
    'high_risk_patients.rescued',
    'high_risk_patients.unresolved',
    'resuscitation_reserve.deficit',
    'other_care_reserve.deficit',
)
# Reported after the clinical reporting delay.
CLINICAL = (
    'high_risk_patients.deaths',
    'high_risk_patients.serious_survivors',
    'high_risk_patients.casualties',
)
OUTCOMES = (
    'manufacturer.hours_out',
    'manufacturer.output_loss',
    'manufacturer.recovery_loss',
    'resuscitation_reserve.deficit',
    'other_care_reserve.deficit',
    'other_care_reserve.shortage_days',
    'deliveries.shipping_loss',
    'resuscitation_patients.unserved',
    'high_risk_patients.rescued',
    'high_risk_patients.unresolved',
    *CLINICAL,
    'fluid_sent_elsewhere',
    'procedure_loss',
    'loss_bn',
    'people_needing_courses',
    'timely_courses',
    'release_work_done',
)


# The times of the model follow the band rule (docs/language/numerics.md), with the default numerical
# settings. A comparison of the time (`since(x) >= D`, `t >= D`) holds from D (1 - 1e-9) after x, where
# 1e-9 D is longer than the crossing tolerance, else from D after x (`clock`). A queue of work (scale
# 1000 work_h) ends its stage where it enters the band of 0, 1e-6 work_h, 1e-6 / pace h before it is
# empty, and a reserve (scale 9000 L) runs out where it enters the band of 0, 9e-6 L (`change`). The
# event there stops the motion: the team does no more of that work, and the reserve gives no more than
# what comes in. So each keeps that level: a stock at rest inside its band counts as on its bound
# (docs/design/decisions.md, change 29, rule 3). The delay of a stage (`after D`) has no band, and a
# stock that a step still moves toward its bound arrives at it at its root (change 47). The stocks move
# on lines, so each of these times is exact, to the rounding of the times of a record (`TIME`).
NUMERICS = Numerics()
WORK = 1000
RESERVE = 9000


def executed(m, rows):
    """{path: its values} of read or reported rows in execution units (hours, litres, people, work hours,
    US dollars): a number times the scale of its unit; a yes/no, a member of an enum or an unavailable
    value as it is."""

    def scaled(value, unit):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return value
        return value * float(m.program.unit(unit).scale) if unit else value

    return {row.path: [scaled(value, row.unit) for value in row.values] for row in rows}


def overlap(a, b, c, d):
    """The length of the overlap of the intervals [a, b] and [c, d]."""
    return max(0.0, min(b, d) - max(a, c))


def events(x):
    """The hour of each recovery event in the study, and the stages of the release team's work. Hospitals
    start emergency procurement after their delay, and the containment ends after its time. The release
    team does its ordinary work (with any routine records work) at its pace; an additional records task
    joins its queue at procurement, after the ordinary work. Release restarts once the team is ready,
    procurement has started and the containment is complete, if release is allowed. Fluid arrives after
    the shipping lead, and the records service is back after the reset delay. A lot that needs a check is
    sampled after the sample delay and the discrepancy is found after the time to find. The team then does
    the product work; replacements are released once that work and the records service are done, and
    arrive after the lead.

    Each delay but the sample delay (the delay of a stage) is a comparison of the time since its start
    (`clock`). Each stage of work ends where its queue enters the band of 0 (`change`), and the event
    there stops the team, so the queue keeps that level (change 29, rule 3): so the product work, which
    joins the queue that the records task left in its band, ends its size over the pace after the hold.
    A stage is (the time at which its work joins the queue, its start, its work, its end)."""
    pace, lead = Fraction(x['release_team.pace']), Fraction(x['deliveries.lead_time'])
    procurement = clock(x['hospitals.start_delay'], NUMERICS)
    containment = clock(x['manufacturer.containment_time'], NUMERICS)
    additional = x['records.initial_review'] == 'ADDITIONAL'
    records = Fraction(x['release_team.records_work'])
    ordinary = Fraction(x['release_team.ordinary_work']) + (0 if additional else records)
    stages = [(0, 0, ordinary, change(0, -pace, NUMERICS, start=ordinary, scale=WORK))]
    if additional and records > 0:
        start = max(stages[0][3], procurement)
        stages.append((procurement, start, records, change(0, -pace, NUMERICS, start, records, scale=WORK)))
    times = {'hospitals.emergency_procurement': procurement, 'manufacturer.containment_complete': containment}
    if x['manufacturer.release_allowed']:
        restart = max(stages[-1][3], procurement, containment)
        restored = clock(x['manufacturer.reset_delay'], NUMERICS, origin=restart)
        times |= {
            'release_team.restart_release': restart,
            'deliveries.first_arrival': clock(lead, NUMERICS, origin=restart),
            'manufacturer.records_restored': restored,
        }
        if x['records.released_lot'] == 'NEEDS_CHECK':
            sampled = restart + Fraction(x['records.sample_delay'])
            found = clock(x['manufacturer.time_to_find'], NUMERICS, origin=sampled)
            product = Fraction(x['release_team.product_work'])
            # The queue holds the band that the records task left, if one came: `work_ready` stopped the
            # team where the queue entered its band (change 29, rule 3).
            kept = band(0, NUMERICS, WORK) if len(stages) > 1 else 0
            stages.append(
                (found, found, product, change(0, -pace, NUMERICS, found, kept + product, scale=WORK))
            )
            # `reconciled_against_product` ends the product work where its queue enters the band, and
            # stops the team there, only once the records service is back. In each case the service is
            # back by then, so the queue keeps the band. Where it came later, the team would work on, and
            # the queue would meet 0 at its root (change 47): this arithmetic does not have that case.
            assert restored <= stages[-1][3]
            reconciled = max(stages[-1][3], restored)
            times |= {
                'manufacturer.discrepancy_confirmed': found,
                'release_team.reconciled_against_product': reconciled,
                'deliveries.arrival_after_reconciliation': clock(lead, NUMERICS, origin=reconciled),
            }
    end = x['manufacturer.study_length']
    return (
        {event: float(time) for event, time in times.items() if time <= end},
        [tuple(float(time) for time in stage) for stage in stages],
    )


def without_release(stock, drain, hours):
    """A reserve without released fluid for some hours: the stock it has left and the need that goes
    unmet. Its stock falls at `drain`, its need less the outside supply that comes in, until it runs out
    where it enters the band of 0 (`change`). The stage of `runs_out` stops the fall there: the reserve
    gives no more than what comes in. So it keeps that level (change 29, rule 3), and from then on that
    much of its need goes unmet."""
    empty = max(0.0, float(change(0, -drain, NUMERICS, start=stock, scale=RESERVE)))
    return stock - drain * min(hours, empty), drain * max(0.0, hours - empty)


def reserve(x, times, need, drain, t):
    """The stock, the held fluid, the unmet need and the need that nothing meets, of a reserve at `t`, in
    litres. It starts with the days on hand of its need. From the first arrival, released fluid (half of
    the deliveries, which the model asserts is the need) meets its need, and its stock holds. A confirmed
    discrepancy sets aside the released fluid that it received, as far as its stock goes; it is then
    without released fluid until the replacements arrive. Where released fluid is due and the deliveries
    are empty (`drawn`), the reserve gives its need from its stock. A stock above its band gives it down
    to 0, which it meets at its root (change 47). A stock at rest inside its band, where `runs_out`
    stopped it, counts as on its bound, 0, and gives nothing (change 29, rule 3). No need goes unmet
    then, as the use of the reserve asks for the need."""
    first = times.get('deliveries.first_arrival', math.inf)
    stock, unmet = without_release(x['hospitals.days_on_hand'] * need, drain, min(t, first))
    held = 0.0
    hold = times.get('manufacturer.discrepancy_confirmed', math.inf)
    if hold <= t:
        held = min(stock, x['deliveries.daily_supply'] / 2 * (hold - first))
        again = min(t, times.get('deliveries.arrival_after_reconciliation', math.inf))
        stock, more = without_release(stock - held, drain, again - hold)
        unmet += more
    dry = need * (released(times, t) - drawn(x, times, t))
    given = min(dry, stock) if stock > float(band(0, NUMERICS, RESERVE)) else 0.0
    return stock - given, held, unmet, dry - given


def released(times, t):
    """The hours up to `t` with released fluid: from the first arrival to a hold, and from the arrival
    of the replacements."""
    first = times.get('deliveries.first_arrival', math.inf)
    hold = times.get('manufacturer.discrepancy_confirmed', math.inf)
    again = times.get('deliveries.arrival_after_reconciliation', math.inf)
    return overlap(first, hold, 0, t) + overlap(again, math.inf, 0, t)


def planned(x):
    """The released fluid that the deliveries plan for the study, in litres: their daily supply for the
    whole study where a review or a check comes, else from the earliest receipt of the nominal hours."""
    return x['deliveries.daily_supply'] * (
        x['manufacturer.study_length']
        if x['records.initial_review'] == 'ADDITIONAL' or x['records.released_lot'] == 'NEEDS_CHECK'
        else max(
            0.0,
            x['manufacturer.study_length']
            - x['deliveries.lead_time']
            - max(
                x['hospitals.start_delay'],
                (x['release_team.ordinary_work'] + x['release_team.records_work']) / x['release_team.pace'],
                x['manufacturer.containment_time'],
            ),
        )
    )


def drawn(x, times, t):
    """The hours up to `t` in which the deliveries send released fluid, at their daily supply: the hours
    with released fluid until their planned fluid is gone. A stock arrives at its bound at its root (a
    bound has no band entry), so the deliveries are empty at the root and hold there. In `minimal` the
    first arrival comes 1.69e-6 h before the earliest receipt of the nominal hours (840 h less 1e-6 / 0.6
    h, and 24 h less 2.4e-8 h), and the study ends 1.44e-6 h before 1440 h: the deliveries are empty
    2.5e-7 h before the study ends."""
    return min(released(times, t), planned(x) / x['deliveries.daily_supply'])


def work(x, stages, t):
    """The release team's accounts at `t`, in work hours. The team does its stages (`events`) in their
    order at its pace: the ordinary work from the start, then an additional records task, which moves from
    the reserve at procurement, and the product work, which moves from the reserve at a confirmed
    discrepancy. Each stage ends with the band of 0 in its queue, where the event that ends it stops the
    team (`events`)."""
    pace = x['release_team.pace']
    additional = x['records.initial_review'] == 'ADDITIONAL'
    product = (
        x['release_team.product_work'] if additional or x['records.released_lot'] == 'NEEDS_CHECK' else 0.0
    )
    (_, _, ordinary, qualified), *tasks = stages
    accounts = {
        'release_team.ordinary_left': ordinary - pace * min(t, qualified),
        'release_team.reserve': (x['release_team.records_work'] if additional else 0.0) + product,
        'release_team.to_reconcile': 0.0,
        'release_team.work_done': pace * min(t, qualified),
    }
    for moved, start, size, end in tasks:
        if moved <= t:
            done = pace * overlap(start, end, 0, t)
            accounts['release_team.reserve'] -= size
            accounts['release_team.to_reconcile'] += size - done
            accounts['release_team.work_done'] += done
    return accounts


def state(x, times, stages, t):
    """The stocks and outcomes of the model at `t`, in execution units. The study ends where `t >=
    study_length` holds (`clock`, 1.44e-6 h before 1440 h): the needs, the supplies and the time out of
    operation stop there, and their stocks keep their levels. The release team works on."""
    end = x['manufacturer.study_length']
    accounts = work(x, stages, t)
    t = min(t, float(clock(end, NUMERICS)))
    need, other_need = x['resuscitation_reserve.daily_need'], x['other_care_reserve.daily_need']
    outside, course = x['other_makers.daily_supply'], x['resuscitation_patients.course_volume']
    share, drain = x['high_risk_patients.share'], need - outside
    stock, held, deficit, idle = reserve(x, times, need, drain, t)
    other_stock, other_held, other_deficit, other_idle = reserve(x, times, other_need, other_need, t)
    used = need * t - deficit - idle
    total, timely, unserved = need * end / course, used / course, deficit / course
    # Courses are missed at one rate, so the hours of missed courses since procurement are the unmet need
    # since then over that rate. Rescue takes the high-risk share of them, up to its capacity.
    since = deficit - reserve(x, times, need, drain, min(t, times['hospitals.emergency_procurement']))[2]
    rescued = min(share * drain / course, x['hospitals.rescue_capacity']) * since / drain
    first = times.get('deliveries.first_arrival', math.inf)
    values = {
        'resuscitation_reserve.stock': stock,
        'other_care_reserve.stock': other_stock,
        'resuscitation_reserve.used': used,
        'other_care_reserve.used': other_need * t - other_deficit - other_idle,
        'resuscitation_reserve.held': held,
        'other_care_reserve.held': other_held,
        **accounts,
        'deliveries.supply_left': planned(x) - x['deliveries.daily_supply'] * drawn(x, times, t),
        'resuscitation_patients.eligible': total - timely - unserved,
        'resuscitation_patients.timely': timely,
        'resuscitation_patients.unserved': unserved,
        'high_risk_patients.eligible': share * (total - unserved),
        'high_risk_patients.rescued': rescued,
        'high_risk_patients.unresolved': share * unserved - rescued,
        'resuscitation_reserve.deficit': deficit,
        'other_care_reserve.deficit': other_deficit,
        'manufacturer.hours_out': t,
        'manufacturer.output_loss': t * x['manufacturer.value_added_rate'],
        'manufacturer.recovery_loss': x['manufacturer.recovery_cost'] if t > 0 else 0.0,
        'other_care_reserve.shortage_days': other_deficit / other_need,
        'deliveries.shipping_loss': x['deliveries.shipping_cost'] if first <= t else 0.0,
        'fluid_sent_elsewhere': outside * released(times, t),
        'procedure_loss': other_deficit / x['hospitals.procedure_volume'] * x['hospitals.procedure_value'],
        'people_needing_courses': total,
        'timely_courses': timely,
    }
    values['release_work_done'] = values['release_team.work_done']
    values['loss_bn'] = sum(
        values[path]
        for path in (
            'manufacturer.output_loss',
            'manufacturer.recovery_loss',
            'deliveries.shipping_loss',
            'procedure_loss',
        )
    )
    return values


def clinical(x, unresolved):
    """The deaths above the risk with treatment, the serious survivors and their sum, of the unresolved
    high-risk patients."""
    deaths = unresolved * (x['high_risk_patients.untreated_risk'] - x['high_risk_patients.treated_risk'])
    serious = unresolved * x['high_risk_patients.serious_share']
    return dict(zip(CLINICAL, (deaths, serious, deaths + serious), strict=True))


@pytest.mark.parametrize('label', CASES)
def test_recovery_events_stocks_and_reported_outcomes_follow_the_arithmetic_of_the_model(label):
    name, edits = CASES[label]
    r = record(name, **edits)
    m = model()
    assert r.end == HOURS[-1] and r.failure is None
    x = {path: values[0] for path, values in executed(m, napkin.read(r, m.program, INPUTS, [0])).items()}
    times, stages = events(x)
    for event in EVENTS:
        starts = [entry.t for entry in r.entries('start') if entry.owner.split('#')[0] == event]
        assert starts == pytest.approx([times[event]] if event in times else [], rel=TIME), (label, event)
    stocks = executed(m, napkin.read(r, m.program, STOCKS, HOURS))
    delay = x['high_risk_patients.harm_delay']
    config = m.configure(name, edits_for(m, {'runs': {name: edits}}))
    shown = report(r, m.program, config, OUTCOMES, HOURS, dict.fromkeys(CLINICAL, Lag(delay, delay)))
    outcomes = executed(m, shown.values)
    for i, t in enumerate(HOURS):
        expected = state(x, times, stages, t)
        for path in STOCKS:
            assert stocks[path][i] == pytest.approx(expected[path], rel=1e-8, abs=1e-6), (label, t, path)
        if t >= delay:
            expected |= clinical(x, state(x, times, stages, t - delay)['high_risk_patients.unresolved'])
        for path in OUTCOMES:
            value = outcomes[path][i]
            if path in CLINICAL and t < delay:
                assert isinstance(value, Unavailable), (label, t, path)
            else:
                assert value == pytest.approx(expected[path], rel=1e-8, abs=1e-6), (label, t, path)
