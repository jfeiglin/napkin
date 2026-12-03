"""The recovery of the named runs and of four edited responses against the arithmetic of the model: the
times of the recovery events, the fluid of the two reserves and of the deliveries, the release team's
work, the patients, the costs and the clinical outcomes reported after their delay."""

import math

import pytest

import napkin
from napkin.engine import edits_for
from napkin.engine.report import Lag, report
from napkin.program.record import Unavailable
from scenarios.iv_fluid_shortage.tests.clinical_industrial_damage_support import model, record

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
    """The hour of each recovery event in the study. Hospitals start emergency procurement after their
    delay, and the containment ends after its time. The release team does its ordinary work (with any
    routine records work) at its pace; an additional records task joins its queue at procurement,
    after the ordinary work. Release restarts once the team is ready, procurement has started and the
    containment is complete, if release is allowed. Fluid arrives after the shipping lead, and the
    records service is back after the reset delay. A lot that needs a check is sampled after the
    sample delay and the discrepancy is found after the time to find. The team then does the product
    work; replacements are released once that work and the records service are done, and arrive after
    the lead."""
    pace, lead = x['release_team.pace'], x['deliveries.lead_time']
    procurement, containment = x['hospitals.start_delay'], x['manufacturer.containment_time']
    additional = x['records.initial_review'] == 'ADDITIONAL'
    records = x['release_team.records_work']
    ready = (x['release_team.ordinary_work'] + (0.0 if additional else records)) / pace
    if additional and records > 0:
        ready = max(ready, procurement) + records / pace
    times = {'hospitals.emergency_procurement': procurement, 'manufacturer.containment_complete': containment}
    if x['manufacturer.release_allowed']:
        restart = max(ready, procurement, containment)
        restored = restart + x['manufacturer.reset_delay']
        times |= {
            'release_team.restart_release': restart,
            'deliveries.first_arrival': restart + lead,
            'manufacturer.records_restored': restored,
        }
        if x['records.released_lot'] == 'NEEDS_CHECK':
            found = restart + x['records.sample_delay'] + x['manufacturer.time_to_find']
            reconciled = max(found + x['release_team.product_work'] / pace, restored)
            times |= {
                'manufacturer.discrepancy_confirmed': found,
                'release_team.reconciled_against_product': reconciled,
                'deliveries.arrival_after_reconciliation': reconciled + lead,
            }
    return {event: time for event, time in times.items() if time <= x['manufacturer.study_length']}


def without_release(stock, drain, hours):
    """A reserve without released fluid for some hours: the stock it has left and the need that goes
    unmet. Its stock falls at `drain`, its need less the outside supply that comes in, until it is
    empty; from then on that much of its need goes unmet."""
    return max(0.0, stock - drain * hours), drain * max(0.0, hours - stock / drain)


def reserve(x, times, need, drain, t):
    """The stock, the held fluid and the unmet need of a reserve at `t`, in litres. It starts with the
    days on hand of its need. From the first arrival, released fluid (half of the deliveries, which
    the model asserts is the need) meets its need, and its stock holds. A confirmed discrepancy sets
    aside the released fluid that it received, as far as its stock goes; it is then without released
    fluid until the replacements arrive."""
    first = times.get('deliveries.first_arrival', math.inf)
    stock, unmet = without_release(x['hospitals.days_on_hand'] * need, drain, min(t, first))
    held = 0.0
    hold = times.get('manufacturer.discrepancy_confirmed', math.inf)
    if hold <= t:
        held = min(stock, x['deliveries.daily_supply'] / 2 * (hold - first))
        again = min(t, times.get('deliveries.arrival_after_reconciliation', math.inf))
        stock, more = without_release(stock - held, drain, again - hold)
        unmet += more
    return stock, held, unmet


def released(times, t):
    """The hours up to `t` with released fluid: from the first arrival to a hold, and from the arrival
    of the replacements."""
    first = times.get('deliveries.first_arrival', math.inf)
    hold = times.get('manufacturer.discrepancy_confirmed', math.inf)
    again = times.get('deliveries.arrival_after_reconciliation', math.inf)
    return overlap(first, hold, 0, t) + overlap(again, math.inf, 0, t)


def work(x, times, t):
    """The release team's accounts at `t`, in work hours. The ordinary work is done at the team's pace
    from the start. An additional records task moves from the reserve at procurement and is done after
    the ordinary work; the product work moves from the reserve at a confirmed discrepancy and is done
    from then on."""
    pace = x['release_team.pace']
    additional = x['records.initial_review'] == 'ADDITIONAL'
    records = x['release_team.records_work']
    product = (
        x['release_team.product_work'] if additional or x['records.released_lot'] == 'NEEDS_CHECK' else 0.0
    )
    ordinary = x['release_team.ordinary_work'] + (0.0 if additional else records)
    qualified = ordinary / pace
    accounts = {
        'release_team.ordinary_left': ordinary - pace * min(t, qualified),
        'release_team.reserve': (records if additional else 0.0) + product,
        'release_team.to_reconcile': 0.0,
        'release_team.work_done': pace * min(t, qualified),
    }
    procurement = times['hospitals.emergency_procurement']
    tasks = []
    if additional and records > 0 and procurement <= t:
        tasks.append((max(qualified, procurement), records))
    if times.get('manufacturer.discrepancy_confirmed', math.inf) <= t:
        tasks.append((times['manufacturer.discrepancy_confirmed'], x['release_team.product_work']))
    for start, size in tasks:
        done = pace * overlap(start, start + size / pace, 0, t)
        accounts['release_team.reserve'] -= size
        accounts['release_team.to_reconcile'] += size - done
        accounts['release_team.work_done'] += done
    return accounts


def state(x, times, t):
    """The stocks and outcomes of the model at `t`, in execution units."""
    end = x['manufacturer.study_length']
    need, other_need = x['resuscitation_reserve.daily_need'], x['other_care_reserve.daily_need']
    outside, course = x['other_makers.daily_supply'], x['resuscitation_patients.course_volume']
    share, drain = x['high_risk_patients.share'], need - outside
    stock, held, deficit = reserve(x, times, need, drain, t)
    other_stock, other_held, other_deficit = reserve(x, times, other_need, other_need, t)
    total, timely, unserved = need * end / course, (need * t - deficit) / course, deficit / course
    # Courses are missed at one rate, so the hours of missed courses since procurement are the unmet need
    # since then over that rate. Rescue takes the high-risk share of them, up to its capacity.
    since = deficit - reserve(x, times, need, drain, min(t, times['hospitals.emergency_procurement']))[2]
    rescued = min(share * drain / course, x['hospitals.rescue_capacity']) * since / drain
    first = times.get('deliveries.first_arrival', math.inf)
    planned = x['deliveries.daily_supply'] * (
        end
        if x['records.initial_review'] == 'ADDITIONAL' or x['records.released_lot'] == 'NEEDS_CHECK'
        else max(
            0.0,
            end
            - x['deliveries.lead_time']
            - max(
                x['hospitals.start_delay'],
                (x['release_team.ordinary_work'] + x['release_team.records_work']) / x['release_team.pace'],
                x['manufacturer.containment_time'],
            ),
        )
    )
    values = {
        'resuscitation_reserve.stock': stock,
        'other_care_reserve.stock': other_stock,
        'resuscitation_reserve.used': need * t - deficit,
        'other_care_reserve.used': other_need * t - other_deficit,
        'resuscitation_reserve.held': held,
        'other_care_reserve.held': other_held,
        **work(x, times, t),
        'deliveries.supply_left': planned - x['deliveries.daily_supply'] * released(times, t),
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
    times = events(x)
    for event in EVENTS:
        starts = [entry.t for entry in r.entries('start') if entry.owner.split('#')[0] == event]
        assert starts == pytest.approx([times[event]] if event in times else [], abs=1e-6), (label, event)
    stocks = executed(m, napkin.read(r, m.program, STOCKS, HOURS))
    delay = x['high_risk_patients.harm_delay']
    config = m.configure(name, edits_for(m, {'runs': {name: edits}}))
    shown = report(r, m.program, config, OUTCOMES, HOURS, dict.fromkeys(CLINICAL, Lag(delay, delay)))
    outcomes = executed(m, shown.values)
    for i, t in enumerate(HOURS):
        expected = state(x, times, t)
        for path in STOCKS:
            assert stocks[path][i] == pytest.approx(expected[path], rel=1e-8, abs=1e-6), (label, t, path)
        if t >= delay:
            expected |= clinical(x, state(x, times, t - delay)['high_risk_patients.unresolved'])
        for path in OUTCOMES:
            value = outcomes[path][i]
            if path in CLINICAL and t < delay:
                assert isinstance(value, Unavailable), (label, t, path)
            else:
                assert value == pytest.approx(expected[path], rel=1e-8, abs=1e-6), (label, t, path)
