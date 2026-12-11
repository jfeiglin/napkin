"""Service balances, repair and advisory properties across the water family.

The historical model predicted extra work from two actors' behavior. The current package accepts an
observed field report. The corresponding controls check zero extra work without a report, the exact
work it adds when supplied and an unchanged report when recognition is moved earlier. Civilian water,
resident, hospital, crew, parts and wholesale accounting are still checked from each utility's run.
"""

from collections import Counter

import pytest

import napkin
from scenarios.water_controls_wipe.tests import family
from scenarios.water_controls_wipe.tests.water_service import person_days
from tests.comparison_bands import TIME, clock
from tests.helpers import catalogue_model, catalogue_study

RUN = 'delayed_none'
PLACES = family.places()
# Full trajectories of the largest network take several minutes. Exercise a single utility
# and a buyer with two suppliers in regular CI. The deep suite checks every other variant.
REGULAR_PLACES = {'water_controls_wipe:lumberton', 'water_controls_wipe:jamestown'}
PORTFOLIO = [pytest.param(sid, marks=[] if sid in REGULAR_PLACES else [pytest.mark.deep]) for sid in PLACES]
SHAPES = [
    sid
    for sid in (
        'water_controls_wipe:washington_dc',
        'water_controls_wipe:jamestown',
        'water_controls_wipe:lumberton',
    )
    if sid in PLACES
]
# Places where a system's stored water runs out while its plants still make what its own customers use.
KEPT_SERVICE = [
    pytest.param(sid, marks=[] if sid == 'water_controls_wipe:richmond' else [pytest.mark.deep])
    for sid in ('water_controls_wipe:richmond', 'water_controls_wipe:cape_may', 'water_controls_wipe:lehigh')
    if sid in PLACES
]
# Places whose systems supply hospitals.
WITH_HOSPITALS = [param for param in PORTFOLIO if family.hospitals(param.values[0])]
# Places with a buyer that has two sellers or more.
SEVERAL_SELLERS = [
    sid
    for sid in PLACES
    if max(Counter(buyer for _, buyer in family.ties(sid).values()).values(), default=0) >= 2
]
TIMES = (0, 24, 72, 168, 336, 720, 1440)
ACCOUNTS = (
    'people_followed',
    'people_interrupted_now',
    'people_under_advisory',
    'restored_share',
    'person_days_lost',
    'hospital_hours_constrained',
)


def completed(sid, settings=None, run=RUN):
    edits = {'set': settings} if settings else None
    record = catalogue_study(sid, edits, runs=[run])[run]
    assert record.end == catalogue_model(sid).configuration.request.horizon and record.failure is None
    return record


def samples(sid, record, keys, hours):
    return {row.path: row.values for row in napkin.read(record, catalogue_model(sid).program, keys, hours)}


def at(sid, record, keys, hour):
    return {path: readings[0] for path, readings in samples(sid, record, keys, [hour]).items()}


def for_systems(sid, **fields):
    return {f'{system}.{name}': value for system in family.systems(sid) for name, value in fields.items()}


def hourly(record):
    return [float(hour) for hour in range(int(record.end) + 1)]


def started(record, event):
    """The times at which each occurrence of an event starts."""
    return [entry.t for entry in record.entries('start') if entry.owner.split('#')[0] == event]


@pytest.mark.parametrize('sid', PORTFOLIO)
def test_each_resident_is_counted_once_and_the_accounts_are_bounded(sid):
    record = completed(sid)
    horizon = record.end
    hours = [*(t for t in TIMES if t < horizon), horizon]
    populations = [f'{home}.population' for home in family.homes(sid).values()]
    facilities = [f'{hospital}.facilities' for hospital in family.hospitals(sid).values()]
    data = at(sid, record, [*populations, *facilities], 0)
    people = sum(data[k] for k in populations)
    hospitals = sum(data[k] for k in facilities)
    readings = samples(sid, record, ACCOUNTS, hours)
    for hour, (followed, interrupted, advisory, served, days, hospital_hours) in zip(
        hours, zip(*readings.values(), strict=True), strict=True
    ):
        assert followed == pytest.approx(people, rel=1e-12)
        assert 0 <= interrupted <= people + 1e-6
        assert 0 <= advisory <= people + 1e-6
        assert 0 <= served <= 1 + 1e-9
        assert 0 <= days <= people * hour / 24 + 1e-6
        assert 0 <= hospital_hours <= hospitals * hour + 1e-6


@pytest.mark.parametrize('sid', PORTFOLIO)
def test_delivered_and_unserved_water_partition_normal_use(sid):
    record = completed(sid)
    for system in family.systems(sid):
        # Authored units are Mgal/day for demand, Mgal for the stocks and hours for the clock.
        keys = [f'{system}.{measure}' for measure in ('demand', 'delivered', 'unserved')]
        demand, delivered, unserved = at(sid, record, keys, record.end).values()
        assert delivered + unserved == pytest.approx(demand * record.end / 24, rel=1e-6, abs=1e-6), system
        assert unserved >= 0


@pytest.mark.parametrize('sid', PORTFOLIO)
def test_the_person_days_follow_the_unserved_water(sid):
    record = completed(sid)
    expected = 0
    for system, home in family.homes(sid).items():
        paths = [f'{home}.population', f'{system}.demand', f'{system}.unserved']
        people, daily_demand, unserved = at(sid, record, paths, record.end).values()
        expected += person_days(people, 24 * unserved / daily_demand)
    assert at(sid, record, ['person_days_lost'], record.end)['person_days_lost'] == pytest.approx(
        expected, rel=1e-6, abs=1e-6
    )


@pytest.mark.parametrize('sid', PORTFOLIO)
def test_extra_controls_work_requires_an_observed_service_report(sid):
    record = completed(sid)
    starts = [e.owner for e in record.entries('start') if '.observed_setback#' in e.owner]
    assert not starts
    assert at(sid, record, ['rework_caused'], record.end)['rework_caused'] == 0


@pytest.mark.parametrize('sid', PORTFOLIO)
def test_every_advisory_ends_by_the_end_of_the_run(sid):
    for run in catalogue_model(sid).declared.runs:
        record = completed(sid, run=run.name)
        assert at(sid, record, ['people_under_advisory'], record.end)['people_under_advisory'] == 0, run.name


@pytest.mark.deep
@pytest.mark.parametrize('sid', SHAPES)
def test_a_reported_controls_outage_that_stops_no_water_interrupts_nobody(sid):
    settings = for_systems(sid, treat_disabled=0, pump_disabled=0)
    utility = family.systems(sid)[0]
    settings.update(
        {
            f'{utility}.has_setback': True,
            f'{utility}.setback_at': '4 h',
            f'{utility}.setback_work': '10 work_h',
        }
    )
    record = completed(sid, settings)
    keys = ['person_days_lost', 'unserved_volume', 'economic_loss', 'people_under_advisory', 'rework_caused']
    vals = at(sid, record, keys, record.end)
    assert list(vals.values()) == pytest.approx([0, 0, 0, 0, 10], abs=1e-9)


@pytest.mark.deep
@pytest.mark.parametrize('sid', SHAPES)
def test_operators_who_meet_use_by_hand_bridge_the_outage(sid):
    record = completed(sid, for_systems(sid, manual_share=1, pump_disabled=0, activation_delay=0.25))
    measures = at(sid, record, ['person_days_lost', 'unserved_volume', 'restored_share'], record.end)
    assert list(measures.values()) == pytest.approx([0, 0, 1], abs=1e-9)


@pytest.mark.deep
@pytest.mark.parametrize('sid', SHAPES)
def test_an_unstaffed_repair_queue_keeps_its_outstanding_controls_work(sid):
    record = completed(sid, {'controls_crew.capacity': 0})
    for system in family.systems(sid):
        keys = [
            f'{system}.{field}'
            for field in ('controls_load', 'controls_work', 'controls_done', 'rework_caused')
        ]
        load, remaining, done, extra = at(sid, record, keys, record.end).values()
        assert (remaining, done, extra) == pytest.approx((load, 0, 0), abs=1e-6)


@pytest.mark.deep
@pytest.mark.parametrize('sid', SHAPES)
def test_earlier_recognition_keeps_the_supplied_field_report_and_its_work(sid):
    utility = family.systems(sid)[0]
    reported = f'{utility}.observed_setback'
    common = {
        f'{utility}.has_setback': True,
        f'{utility}.setback_at': '4 h',
        f'{utility}.setback_work': '10 work_h',
    }
    keys = [f'{utility}.rework_caused', 'rework_caused']
    numerics = catalogue_model(sid).configuration.numerics
    for recognition in (1, 24):
        record = completed(
            sid, {**common, 'responders.recognition_time': recognition, 'responders.removal_time': 1}
        )
        onset = {e.owner.split('#')[0]: e.t for e in record.entries('start')}
        # The report comes where `t >= incident.begins` holds, the recognition where `since(incident.reported)
        # >= recognition_time` holds, and the field report where `t >= 4 h` holds: each where the time enters
        # its band (`clock`). A band of 1e-9 h (1 h) or 4e-9 h (4 h) is shorter than the crossing tolerance,
        # so those hold at the hour; 24 h holds 2.4e-8 h before its hour.
        (begins,) = at(sid, record, ['incident.begins'], 0).values()
        recognized = clock(recognition, numerics, origin=clock(begins, numerics))
        assert [onset['responders.recognized'], onset[reported]] == pytest.approx(
            [float(recognized), float(clock(4, numerics))], rel=TIME
        )
        for readings in samples(sid, record, keys, [3, 4, record.end]).values():
            assert readings == pytest.approx([0, 10, 10])


@pytest.mark.deep
@pytest.mark.parametrize(
    'sid', [s for s in SHAPES if any(seller in family.homes(s) for seller, _ in family.ties(s).values())]
)
def test_a_seller_short_of_water_serves_its_own_customers_first(sid):
    sellers = {seller for seller, _ in family.ties(sid).values()}
    settings = {
        **for_systems(sid, pump_disabled=0),
        **{f'{seller}.manual_ready': False for seller in sellers},
    }
    record = completed(sid, settings)
    crew_clocks = [
        'responders.recognition_time',
        *(f'controls_crew.{stage}_time' for stage in ('request', 'approval', 'travel', 'orientation')),
    ]
    at_work = sum(at(sid, record, crew_clocks, 0).values())
    early, late = 0.75 * at_work, 0.9 * at_work
    checked = 0
    for seller in sellers:
        bought, demand = at(sid, record, [f'{seller}.bought', f'{seller}.demand'], 0).values()
        if bought >= demand:
            continue
        keys = [f'{seller}.{k}' for k in ('finished', 'exported', 'delivered')]
        stock, exported, delivered = samples(sid, record, keys, [early, late]).values()
        assert stock[0] == pytest.approx(0, abs=1e-6)
        assert exported[1] - exported[0] == pytest.approx(0, abs=1e-6)
        assert delivered[1] - delivered[0] == pytest.approx(bought * (late - early) / 24, rel=1e-6)
        checked += 1
    assert checked


@pytest.mark.deep
def test_no_spares_and_a_late_batch_hold_the_replacement_work():
    sid = 'water_controls_wipe:jamestown'
    if sid not in PLACES:
        pytest.skip('the selected variants do not include the replacement-parts example')
    record = completed(sid, {'parts.spares_on_hand': 0, 'parts.lead_time': '4000 h'})
    loads = at(sid, record, [f'{s}.replace_load' for s in family.systems(sid)], 0)
    required = sum(loads.values())
    assert required > 0
    assert at(sid, record, ['work_remaining'], record.end)['work_remaining'] >= required * (1 - 1e-9)
    default = completed(sid)
    assert at(sid, default, ['work_remaining'], default.end)['work_remaining'] == pytest.approx(0, abs=1e-5)


@pytest.mark.parametrize('sid', PORTFOLIO)
def test_customers_who_lose_water_are_under_an_advisory(sid):
    """Each hour in which a system's customers get less than their normal use ends under the system's
    boil-water advisory. The advisory starts when they lose water, and it ends no sooner than a clearance
    time after their normal use comes back, which is longer than an hour."""
    record = completed(sid)
    hours = hourly(record)
    short = 0
    for system in family.systems(sid):
        unserved, status = samples(
            sid, record, [f'{system}.unserved', f'{system}.use_status'], hours
        ).values()
        for i in range(1, len(hours)):
            if unserved[i] > unserved[i - 1] + 1e-9:
                short += 1
                assert status[i] == 'BOIL_WATER', (system, hours[i])
    assert short


@pytest.mark.parametrize('sid', KEPT_SERVICE)
def test_customers_who_keep_their_normal_use_get_no_advisory(sid):
    """With the pumps still moving water, operators who make by hand what their own customers use keep
    them in full service when the stored water runs out: the system cuts its sales, and its pressure
    holds, so it issues no advisory."""
    record = completed(sid, for_systems(sid, pump_disabled=0))
    hours = hourly(record)
    emptied = 0
    for system in family.systems(sid):
        keys = [f'{system}.{name}' for name in ('finished', 'unserved', 'use_status')]
        stock, unserved, status = samples(sid, record, keys, hours).values()
        if unserved[-1] > 1e-9:
            continue
        emptied += min(stock) <= 1e-9
        assert set(status) == {'POTABLE'}, system
        assert not started(record, f'{system}.pressure_lost'), system
    assert emptied


@pytest.mark.parametrize('sid', PORTFOLIO)
def test_an_advisory_ends_a_clearance_time_after_normal_use_comes_back(sid):
    """Each advisory ends a clearance time after its last sampling starts: where `elapsed(clearance) >=
    clearance_time` holds, which is where the time since the sampling enters its band (`clock`). The
    sampling starts when the customers get their normal use again, and they lose no water while the
    laboratory tests it."""
    model = catalogue_model(sid)
    numerics = model.configuration.numerics
    for run in model.declared.runs:
        record = completed(sid, run=run.name)
        for system in family.systems(sid):
            (clearance,) = at(sid, record, [f'{system}.clearance_time'], 0).values()
            sampled = started(record, f'{system}.sampling_starts')
            cleared = started(record, f'{system}.cleared')
            assert len(cleared) == len(started(record, f'{system}.pressure_lost')), (run.name, system)
            for end in cleared:
                ends = {t: float(clock(clearance, numerics, origin=t)) for t in sampled}
                begins = [t for t in sampled if end == pytest.approx(ends[t], rel=TIME)]
                assert len(begins) == 1, (run.name, system, end)
                (unserved,) = samples(sid, record, [f'{system}.unserved'], [begins[0], end]).values()
                assert unserved[1] == pytest.approx(unserved[0], abs=1e-9), (run.name, system, end)


@pytest.mark.parametrize('sid', WITH_HOSPITALS)
def test_hospitals_are_short_of_water_only_once_their_reserves_run_out(sid):
    """With nobody to run the plants by hand and emergency water too scarce for the hospitals,
    deliveries start while the hospitals still hold reserves. The hospitals use their reserves for what
    the deliveries do not bring, so their critical care is short of water only once a reserve is empty."""
    settings = {
        **for_systems(sid, manual_ready=False),
        'relief.approved_supply': '0.001 Mgal/day',
        'relief.start_delay': '0 h',
    }
    record = completed(sid, settings)
    hours = hourly(record)
    (state,) = samples(sid, record, ['relief.state'], hours).values()
    both = short = 0
    for hospital in family.hospitals(sid).values():
        keys = [f'{hospital}.{name}' for name in ('reserve', 'request', 'constrained_hours')]
        reserve, request, constrained = samples(sid, record, keys, hours).values()
        for i in range(1, len(hours)):
            if reserve[i] > 1e-9:
                assert constrained[i] == pytest.approx(constrained[i - 1], abs=1e-9), (hospital, hours[i])
                both += state[i] == 'ACTIVE' and request[i] > 0
        short += constrained[-1] > 0
    assert both and short


@pytest.mark.parametrize('sid', SEVERAL_SELLERS)
def test_a_buyer_with_several_sellers_takes_no_more_water_than_it_needs(sid):
    """One seller of a buyer with several sellers has spare water for half of its connection once its
    stored water is used up. The buyer asks the other sellers for the rest, never for more in all than it
    needs and refills, and each system keeps its water balance: the water that it held, made, bought and
    received is the water that it delivered, sent, sold, lost or still holds."""
    ties = family.ties(sid)
    buyer = next(b for b, n in Counter(b for _, b in ties.values()).items() if n >= 2)
    own = [tie for tie, (_, b) in ties.items() if b == buyer]
    default = completed(sid)
    for tie in own:
        seller = ties[tie][0]
        keys = [*(f'{seller}.{name}' for name in ('demand', 'bought', 'nameplate')), f'{tie}.capacity']
        demand, bought, nameplate, capacity = at(sid, default, keys, 0).values()
        share = (demand + capacity / 2 - bought) / nameplate if nameplate > 0 else -1
        if 0 < share < 1:
            break
    else:
        pytest.fail(f'no seller of {buyer} can have spare water for half of its connection')
    record = completed(sid, {f'{seller}.manual_share': share, f'{seller}.storage': '0.01 Mgal'})
    times = [24.0, 72.0, 120.0, record.end]
    (available,) = samples(sid, record, [f'{tie}.available'], times).values()
    assert any(0 < value < 1 for value in available)
    asks = samples(sid, record, [f'{t}.ask' for t in own], times).values()
    need, refill = samples(sid, record, [f'{buyer}.need', f'{buyer}.refill'], times).values()
    for i, t in enumerate(times):
        assert sum(row[i] for row in asks) <= (need[i] + refill[i]) * (1 + 1e-9), t
    fields = ('finished', 'produced', 'bought_in', 'purchased', 'delivered', 'exported', 'sold_out', 'lost')
    for system in family.systems(sid):
        rows = samples(sid, record, [f'{system}.{name}' for name in fields], [0.0, *times])
        stock, made, bought_in, received, delivered, sent, sold, lost = rows.values()
        for i, t in enumerate(times, start=1):
            held = stock[0] + made[i] + bought_in[i] + received[i]
            gone = stock[i] + delivered[i] + sent[i] + sold[i] + lost[i]
            assert held == pytest.approx(gone, rel=1e-6, abs=1e-6), (system, t)
