"""Publication choices, and the civilian outputs of the featured responses against the package's oracle."""

from dataclasses import replace
from fractions import Fraction

import pytest

import napkin
from napkin.engine.study import edits_for
from scenarios.heat_wave_blackout.tests.outage import Blackout, Ledger, interruption_costs
from scenarios.heat_wave_blackout.tests.support import model, oracle_values, readings, study
from tests.comparison_bands import clock
from tools.publish.brief import brief_of

# The oracle's closed forms are exact to rounding and its quadratures reach 1e-12, and the engine's
# solver tolerance is 1e-9 relative (as in test_reference.py); the floors are for values near zero.
REL = 1e-6
FLOOR = {
    'crews.restoration_cost': 1e-14,
    **dict.fromkeys(('interruption_cost', 'support_cost', 'clinical_cost', 'economic_loss'), 1e-12),
}
HARMS = ('deaths', 'casualties', 'late_deaths', 'device_admissions', 'thermal_exposure')
ACCOUNTS = (
    'places.admissions',
    'places.person_days',
    'places.place_cost',
    'moves.person_days',
    'moves.cost_per_day',
    'hospitals.cost_per_casualty',
    'interruption_cost',
    'support_cost',
    'clinical_cost',
)
LEDGER = ('supply.resident_hours', 'outstanding_work', 'crews.restoration_cost', 'supply.share_restored')


def test_brief_selects_cooling_responses_to_the_same_outage():
    brief = brief_of(model())
    assert tuple(brief.featured) == ('standard', 'early_cooling')
    assert brief.choice_group == 'Cooling response'
    assert {'supply.resident_hours', 'places.admissions', 'device_admissions'} <= set(brief.show)


def test_private_moves_at_outage_and_outreach_at_hour_one():
    current = model()
    # Keep temperature constant in this opening-round test. The full health
    # and restoration trajectories are compared to the deep independent oracle.
    constant = {
        f'{building}.{field}': 28
        for building in ('homes', 'compound_buildings')
        for field in ('iet_on', 'iet_off_mean')
    }
    inputs = {'moves.start_time': 0, 'outreach.start_time': 1, **constant}
    config = current.configure('standard', edits_for(current, {'set': inputs}))
    record = napkin.run(current.program, replace(config, request=replace(config.request, horizon=1.01)))
    assert record.failure is None, record.failure
    assert [event.t for event in record.entries('fire') if event.part == 'moves.opens.when[0]'] == [0]
    names = [
        'supply.share_restored',
        'residents_under_65.move_well.actual_rate',
        'residents_under_65.moved_h',
    ]
    observed = readings(record, names, [0, record.end])
    assert observed[names[0]] == (0, 0)
    assert observed[names[1]][0] > 0
    assert observed[names[2]][0] == 0
    assert observed[names[2]][1] == pytest.approx(observed[names[1]][0] * record.end)
    assert [event.t for event in record.entries('fire') if event.part == 'outreach.starts.when[0]'] == [1]
    protected = 'device_users_under_65.supported'
    dark = 'device_users_under_65.dark_h'
    outreach = readings(record, [protected, dark], [0.5, 1])
    assert outreach[protected][0] == 0
    assert outreach[protected][1] == pytest.approx(outreach[dark][0] / 2)
    assert outreach[protected][1] > 0

    # Support days accrue at the current number of people away. A direct
    # initialization from this field would freeze the flow's rate at zero.
    headcount, delivered, days = napkin.read(
        record,
        current.program,
        ['moves.people_away', 'moves.add_person_days.actual_rate', 'moves.person_days'],
        [1],
    )
    assert headcount.values[0] > 0 and days.values[0] > 0
    assert delivered.values[0] * float(current.program.unit(delivered.unit).scale) == pytest.approx(
        headcount.values[0] * float(current.program.unit(headcount.unit).scale)
    )


def final(name):
    """The record of a run, its inputs under the oracle's names, its restoration ledger and the outputs
    of the run at its end."""
    record = study(name)
    p = oracle_values(record)
    names = (*HARMS, *LEDGER, *ACCOUNTS, 'economic_loss')
    return record, p, Ledger(p), {path: row[0] for path, row in readings(record, names, [record.end]).items()}


def moved_person_days(world, until):
    """The person-days of the private movers away from home up to `until`: each private pool leaves at a
    constant rate from the start of its exits to their end, and the movers count while power is off and
    the heat goes on."""
    end = min(until, world.ledger.full, world.p['heat_h'])
    hours = 0.0
    for pools in world.pools.values():
        for pool in (pool for pool in pools if hasattr(pool, 'exited')):
            start, stop = pool.start, max(pool.start, pool.exits_end)
            if end > start:
                hours += pool.rate * ((min(end, stop) - start) ** 2 / 2 + (stop - start) * max(0, end - stop))
    return hours / 24


def agrees(value, expected, name):
    return value == pytest.approx(expected, rel=REL, abs=FLOOR.get(name, 1e-6))


def ledger_outputs(record, p, ledger):
    """The outputs that the restoration ledger and the cost of the outage give, at the end of the run."""
    return {
        **{key: ledger.report(record.end)[key] for key in LEDGER[:3]},
        'supply.share_restored': ledger.service(record.end),
        'interruption_cost': interruption_costs(p, ledger.profile, record.end)['interruption_cost'],
    }


@pytest.mark.deep
@pytest.mark.parametrize('name', ['standard', 'early_cooling', 'delayed_cooling'])
def test_the_civilian_outputs_of_a_response_without_powered_places_follow_the_oracle(name):
    record, p, ledger, found = final(name)
    assert p['powered_share'] == 0
    world = Blackout(p, record.end)
    expected = {**world.outputs(record.end), **ledger_outputs(record, p, ledger)}
    # Cooled places without power never open. The support is the person-days of the private moves, and
    # the clinical cost that of each casualty (both in USD; the accounts are in USD billions).
    expected['places.admissions'] = expected['places.person_days'] = 0
    expected['moves.person_days'] = moved_person_days(world, record.end)
    expected['support_cost'] = expected['moves.person_days'] * found['moves.cost_per_day'] / 1e9
    expected['clinical_cost'] = expected['casualties'] * found['hospitals.cost_per_casualty'] / 1e9
    expected['economic_loss'] = sum(
        expected[key]
        for key in ('interruption_cost', 'crews.restoration_cost', 'support_cost', 'clinical_cost')
    )
    for key in (*HARMS, *LEDGER, *ACCOUNTS[:2], 'moves.person_days', *ACCOUNTS[6:], 'economic_loss'):
        assert agrees(found[key], expected[key], key), (name, key, found[key], expected[key])


@pytest.mark.deep
def test_powered_places_admit_people_and_harm_no_more_than_the_same_response_without_power():
    # The same response, the one difference the power of the places: the same inputs of the oracle and
    # the same timing of the places.
    record, p, ledger, found = final('powered_places')
    other, unpowered, _, without = final('early_cooling')
    assert p['powered_share'] == 1 and unpowered['powered_share'] == 0
    assert {k: v for k, v in p.items() if k != 'powered_share'} == {
        k: v for k, v in unpowered.items() if k != 'powered_share'
    }
    timing = ['places.start_delay', 'places.moves_per_hour']
    assert readings(record, timing, [0]) == readings(other, timing, [0])
    for key, expected in ledger_outputs(record, p, ledger).items():
        assert agrees(found[key], expected, key), key
    size = ['places.capacity_share', 'places.powered_share', 'supply.people_served']
    places = 1
    for values in readings(record, size, [0]).values():
        places *= values[0]
    assert 0 < found['places.admissions'] <= places * (1 + 1e-9)
    for key in HARMS:
        assert found[key] <= without[key] * (1 + REL), key
    assert found['deaths'] < without['deaths']
    support = (
        found['places.person_days'] * found['places.place_cost']
        + found['moves.person_days'] * found['moves.cost_per_day']
    )
    assert agrees(found['support_cost'], support / 1e9, 'economic_loss')
    assert agrees(
        found['clinical_cost'],
        found['casualties'] * found['hospitals.cost_per_casualty'] / 1e9,
        'economic_loss',
    )
    assert agrees(
        found['economic_loss'],
        sum(
            found[key]
            for key in ('interruption_cost', 'crews.restoration_cost', 'support_cost', 'clinical_cost')
        ),
        'economic_loss',
    )


@pytest.mark.deep
def test_delayed_protections_change_cooling_access_during_the_same_outage():
    paths = (
        'places.admissions',
        'compound.gates',
        'confined_under_65.formal_h',
        'residents_under_65.backup_share',
        'residents_under_65.private_share',
        'supply.share_restored',
    )

    def endpoints(name):
        return {path: row[-1] for path, row in readings(study(name), paths, [39]).items()}

    usual = endpoints('delayed_cooling')
    powered = endpoints('delayed_cooling_with_power')
    access = endpoints('delayed_cooling_with_access')
    backup = endpoints('delayed_cooling_with_backup')
    assert usual['places.admissions'] == 0
    assert powered['places.admissions'] > 0 and access['places.admissions'] > 0
    assert powered['compound.gates'] == 'CLOSED' and access['compound.gates'] == 'OPEN'
    assert powered['confined_under_65.formal_h'] == 0 < access['confined_under_65.formal_h']
    assert backup['residents_under_65.backup_share'] == backup['residents_under_65.private_share'] == 0.25
    assert all(
        state['supply.share_restored'] == pytest.approx(usual['supply.share_restored'])
        for state in (powered, access, backup)
    )


@pytest.mark.deep
@pytest.mark.parametrize(
    ('name', 'accepted', 'restored_at'),
    [
        ('standard', 0, 40),
        ('fixed_inspections', 3, 49),
        ('clearance_inspections', 2, 46),
        ('rapid_fixed_inspections', 1, 43),
        ('acknowledged_stop', 1, 43),
    ],
)
def test_named_exercises_account_for_interruption_work_in_the_time_of_service_return(
    name, accepted, restored_at
):
    record = study(name)
    numerics = model().configuration.numerics
    # Nominal repair begins at hour 25 and takes 15 switching hours. Each separate
    # admitted report adds a two-hour hold and one hour of priority reinspection.
    paths = ['incident.accepted', 'crews.rework_caused', 'crews.rework_done', 'crews.rework_left']
    found = readings(record, [*paths, 'supply.share_restored'], [record.end])
    assert found['incident.accepted'] == found['crews.rework_caused'] == (accepted,)
    # The reinspection done and what its queue keeps are what the reports caused, with the residue of
    # the contacts of the queue with its bound (docs/design/decisions.md, change 37): the books balance.
    (done,), (left,) = found['crews.rework_done'], found['crews.rework_left']
    residue = dict(record.manifest.residues).get('crews.rework_left', 0.0)
    assert done + left - residue == accepted
    if name == 'clearance_inspections':
        # A follow-up report waits until `rework_left <= 0 h` holds: where the queue enters the band of
        # 0 h (scale 100 h: 1e-7 h), 1e-7 h before it is empty at 1 h/h. The queue keeps its level there
        # (change 46). That moment only starts the next report: it changes nothing about the motion of
        # the queue, so the crews go on, and the queue meets its bound 0 h at its root (change 47), at the
        # stage that ends the task, and goes on it there, as in the other runs below. The two tasks start
        # 2 h after their reports, at 28 h less 2.6e-8 h and at 35 h less 1.26e-7 h (the second report
        # comes 4 h after the first entry into the band), and each ends 1 h later in the same binade of
        # floats ([16 h, 32 h) and [32 h, 64 h)): the flow carries exactly 1 h of each. So the crews redo
        # the 2 h of the two reports, the queue is empty, and the contacts leave no residue.
        assert residue == 0
        assert left == 0
    else:
        # A report holds the work for its duration, and the crews then redo its work, from the end of
        # the hold to a stage that long after. The first report comes where `t >= first_report` holds
        # (`clock`: 26 h less 2.6e-8 h), and each next one its interval later, so the two times of a
        # task are not whole hours: the flow carries the difference of their floats, and at the stage
        # the queue meets its bound and goes on it, with the rest as its residue (change 37).
        inputs = ['first_report', 'interval', 'inspection_duration', 'inspection_work']
        given = readings(record, [f'incident.{part}' for part in inputs], [0])
        first, interval, duration, work = (given[f'incident.{part}'][0] for part in inputs)
        carried = 0.0
        for k in range(accepted):
            begins = clock(first, numerics) + k * Fraction(interval) + Fraction(duration)
            carried += float(begins + Fraction(work)) - float(begins)
        assert left == 0 and done == carried
    assert found['supply.share_restored'] == (1,)
    marks = [e.t for e in record.entries('start') if e.part == 'supply.come_back']
    assert marks == pytest.approx([restored_at])
