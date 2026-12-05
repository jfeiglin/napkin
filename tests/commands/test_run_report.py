"""`napkin run` through the report: a named run and an edit document, reporting lags and their proof,
status displays, near-ties, and how a number and a unit show.

Each expected value is worked by hand: a tank that drains at a constant rate, the closed form of an
exponential and the mean of it over a window, the case of a display by its times, a sum of floats.
"""

from __future__ import annotations

import json
import math
import re
import textwrap
from pathlib import Path

import pytest

from tests.commands.call import TANK, UNITS, napkin, package
from tests.comparison_bands import band_samples
from tests.language.test_solvers import network


def test_frozen_stock_failure_keeps_every_leg_in_python_and_json(tmp_path, capsys):
    from napkin.engine import run
    from napkin.engine.report import report
    from napkin.model.compile import load_scenario

    # Eight legs cross together. Declare inflows first and use non-alphabetic names.
    legs = [('inflow', 'job.batch', 'this.water'), ('outflow', 'this.water', 'job.batch')]
    flows, opens, expected = [], [], []
    for direction, sink, source in legs:
        for suffix in ('z', 'w', 'k', 'a'):
            name = direction + '_' + suffix
            flows.append(f'        flow {name}: {source} -> {sink}\n            request = 0 L/h')
            opens.append(f'            {name}.request = 0.025 L/h')
            expected.append(('tank.retire#0.batch', direction, 'tank.watch#0.' + name))
    model = package(
        tmp_path / 'frozen',
        '\n'.join(
            [
                'scenario "Frozen stock"',
                '    horizon 3 h',
                'tank:',
                '    water: L = 10 L',
                '    retire = event():',
                '        batch: L = 0 L in [0,] scale 1000000000 L',
                '        after 1 h',
                '    watch = event():',
                '        job = this.retire.occurrences.at(t)',
                *flows,
                '        after 1 h:',
                *opens,
                '        after 3 h',
                'tank.retire.start()',
                'tank.watch.start()',
            ]
        )
        + '\n',
        UNITS,
    )
    expected = tuple(expected[4:] + expected[:4])
    compiled = load_scenario(model)
    record = run(compiled.program, compiled.configuration)
    found = report(record, compiled.program, compiled.configuration, ['tank.water'], [0])
    assert found.end == pytest.approx(2)
    assert found.violations == expected
    args = ('run', model, '--value', 'tank.water', '--at', '0h')
    result = napkin(capsys, *args, '--json')
    assert result.code == 1
    assert result.doc['violations'] == [
        {'stock': stock, 'direction': direction, 'leg': leg} for stock, direction, leg in expected
    ]
    result = napkin(capsys, *args)
    assert result.code == 1
    for _, _, leg in expected[:5]:
        assert leg in result.err
    for _, _, leg in expected[5:]:
        assert leg not in result.err
    assert '3 more' in result.err


def test_the_json_document_of_a_run_has_the_keys_that_the_docs_name(tmp_path, capsys):
    """docs/cli.md names each key of the document of `napkin run --json`, and the document has those
    keys and no other."""
    text = (Path(__file__).resolve().parents[2] / 'docs' / 'cli.md').read_text()
    section = text.split('\n## napkin run\n', 1)[1].split('\n## ', 1)[0]
    keys = section.split('prints one document with the keys ', 1)[1].split('Each entry', 1)[0]
    result = napkin(capsys, 'run', package(tmp_path / 'tank', TANK, UNITS), '--json')
    assert result.code == 0, result.err
    assert set(result.doc) == set(re.findall(r'`([a-z_]+)`', keys))


# The tank of the spec, with the clinic's pace an input that two options and two runs set.
PACED = """\
scenario "Paced tank"
    horizon 4 h

record tank_size: assumption "The tank of a test holds 8 L."

tank:
    readonly water: L = 8 in [0, 20]  @tank_size

clinic:
    input pace: L/h = 3 L/h in [0 L/h, 10 L/h]  @pace
        "Pace of the clinic"
    flow delivery: tank.water -> SINK
        capacity = 5 L/h
        request = formula(this.pace)

options "Pace":
    "Fast":
        "The clinic draws fast."
        clinic.pace = 4 L/h  @pace
    "Slow":
        "The clinic draws slowly."
        clinic.pace = 1 L/h  @pace

runs:
    fast = "Fast"
    slow = "Slow"

record pace: assumption "The paces of a test."
"""


def water(found):
    """The text row of `tank.water`: its cells after the path and the unit."""
    row = next(line.split() for line in found.out.splitlines() if line.startswith('tank.water '))
    return row[2:]


def test_a_named_run_takes_its_option(tmp_path, capsys):
    """8 L at 4 L/h is empty at 2 h; at 1 L/h it holds 7 L at 1 h and 4 L at 4 h; the default run
    draws 3 L/h, so 5 L at 1 h and 0 L from 8/3 h."""
    model = package(tmp_path / 'paced', PACED, UNITS)
    found = napkin(capsys, 'run', model, '--run', 'fast', '--at', '1h,2h,4h')
    assert found.code == 0, found.err
    assert found.out.splitlines()[0] == 'Paced tank: the run fast, a median run to 4 h'
    assert water(found) == ['4', '0', '0']
    assert water(napkin(capsys, 'run', model, '--run', 'slow', '--at', '1h,2h,4h')) == ['7', '6', '4']
    assert water(napkin(capsys, 'run', model, '--at', '1h,2h,4h')) == ['5', '2', '0']
    doc = napkin(capsys, 'run', model, '--run', 'slow', '--json', '--value', 'clinic.pace').doc
    assert (doc['run'], doc['values']['clinic.pace']['values']) == ('slow', [1, 1])
    assert doc['values']['clinic.pace']['label'] == 'Pace of the clinic'


def test_a_named_run_cites_the_records_of_its_options_in_its_trail(tmp_path, capsys):
    """The option `Fast` sets the pace and cites a record of its own: the trail of the pace in the run
    `fast` cites it after the input's own record, and the default run, which takes no option, does
    not."""
    text = PACED.replace('clinic.pace = 4 L/h  @pace', 'clinic.pace = 4 L/h  @fast_pace')
    model = package(
        tmp_path / 'paced', text + 'record fast_pace: assumption "A fast pace of a test."\n', UNITS
    )

    def cited(*argv):
        doc = napkin(capsys, 'run', model, '--json', '--value', 'clinic.pace', *argv).doc
        (used,) = doc['values']['clinic.pace']['trail']
        return used['records'], sorted(record['name'] for record in doc['records'])

    assert cited('--run', 'fast') == (['pace', 'fast_pace'], ['fast_pace', 'pace'])
    assert cited() == (['pace'], ['pace'])


def test_a_run_that_the_model_does_not_have_is_a_usage_error(tmp_path, capsys):
    model = package(tmp_path / 'paced', PACED, UNITS)
    found = napkin(capsys, 'run', model, '--run', 'fats')
    assert found.code == 2
    assert '--run fats: no run of the model; did you mean fast?' in found.err
    plain = package(tmp_path / 'plain', PACED.split('options')[0] + 'record pace: assumption "P."\n', UNITS)
    assert 'it has no named run' in napkin(capsys, 'run', plain, '--run', 'fast').err


def edits(tmp_path, body):
    path = tmp_path / 'edits.json'
    path.write_text(json.dumps(body), encoding='utf-8')
    return path


def test_an_edit_document_sets_an_input_and_the_narrower_edit_wins(tmp_path, capsys):
    """`set` gives every run 2 L/h: 6 L at 1 h. An edit of the run `fast` wins over its option and
    over `set`: 0.5 L/h leaves 7.5 L at 1 h. A document with no hash is this model's."""
    model = package(tmp_path / 'paced', PACED, UNITS)
    path = edits(tmp_path, {'set': {'clinic.pace': 2}, 'runs': {'fast': {'clinic.pace': 0.5}}})
    found = napkin(capsys, 'run', model, '--edits', path, '--at', '1h')
    assert found.code == 0, found.err
    assert found.out.splitlines()[0] == f'Paced tank: a median run to 4 h, with the edits of {path}'
    assert water(found) == ['6']
    assert water(napkin(capsys, 'run', model, '--edits', path, '--run', 'fast', '--at', '1h')) == ['7.5']
    assert water(napkin(capsys, 'run', model, '--edits', path, '--run', 'slow', '--at', '1h')) == ['6']


def test_an_edit_document_that_does_not_hold_is_refused_at_its_file(tmp_path, capsys):
    """A document of another revision keeps its hash and is refused; a value outside the input's
    range is refused at its place in the document; a file that is not JSON, at its line."""
    model = package(tmp_path / 'paced', PACED, UNITS)
    other = edits(tmp_path, {'schema_version': '0.0.1', 'model_hash': 'another', 'set': {}})
    found = napkin(capsys, 'run', model, '--edits', other)
    assert found.code == 1
    assert found.err.splitlines() == [
        f'{other}: error: the edits are for another revision of the model [model_hash]'
    ]
    wide = edits(tmp_path, {'set': {'clinic.pace': 11}})
    (problem,) = napkin(capsys, 'run', model, '--edits', wide, '--json').doc['diagnostics']
    assert (problem['file'], problem['message'].split(':')[0]) == (str(wide), 'set/clinic.pace')
    broken = tmp_path / 'broken.json'
    broken.write_text('{\n  "set": {"clinic.pace": 2,}\n}\n', encoding='utf-8')
    found = napkin(capsys, 'run', model, '--edits', broken)
    assert found.code == 1
    assert found.err.startswith(f'{broken}:2:')
    assert found.err.rstrip().endswith('[edits]')
    assert napkin(capsys, 'run', model, '--edits', tmp_path / 'nowhere.json').code == 1


# A decaying stock fills a tally: finished = 100 (1 - e^(-t/10)) person, which never falls; pending
# = 100 e^(-t/10) person falls.
DECAY = """\
scenario "Decay"
    horizon 20 h

s:
    pending: person = 100 person in [0 person,]  @cohort
    finished: person = 0 person in [0 person,]  @cohort
        "People who finished"
    flow finish: this.pending -> this.finished
        request = formula(this.pending / (10 h))

record cohort: assumption "A cohort of 100 people of a test, which finishes at a tenth an hour."
"""


def mean_finished(t, shortest=2, longest=6):
    """The mean of finished over [t - longest, t - shortest], a window within the run: with
    C(x) = 100 (x + 10 (e^(-x/10) - 1)), the integral of finished from 0 to x, the mean is
    (C(t - shortest) - C(t - longest)) / (longest - shortest)."""

    def integral(x):
        return 100 * (x + 10 * math.expm1(-x / 10))

    return (integral(t - shortest) - integral(t - longest)) / (longest - shortest)


def test_a_lag_of_a_value_that_never_falls_is_the_mean_of_its_window(tmp_path, capsys):
    model = package(tmp_path / 'decay', DECAY)
    found = napkin(capsys, 'run', model, '--json', '--at', '0h,1h,8h,20h', '--lag', 's.finished=2h..6h')
    assert found.code == 0, found.err
    finished = found.doc['values']['s.finished']
    assert finished['lag'] == {'shortest': 2, 'longest': 6}
    # A window that begins before 0 h holds no value: the record has no history before the run.
    assert [value['unavailable'][:28] for value in finished['values'][:2]] == [
        'the lag of s.finished at 0 h',
        'the lag of s.finished at 1 h',
    ]
    assert finished['values'][2:] == pytest.approx([mean_finished(t) for t in (8, 20)], rel=1e-8, abs=1e-7)
    assert 's.finish of s' in finished['note']
    text = napkin(capsys, 'run', model, '--at', '8h', '--lag', 's.finished=2h..6h', '--value', 's.finished')
    assert text.code == 0 and text.err == ''
    lines = text.out.splitlines()
    assert lines[2].split() == ['s.finished', '(lag', '2', 'h..6', 'h)', 'person', f'{mean_finished(8):.6g}']
    assert lines[3].startswith(
        's.finished (lag 2 h..6 h): the mean of its history from 6 h to 2 h before each time; it never falls: '
    )


def test_a_fixed_delay_reads_the_value_that_long_before(tmp_path, capsys):
    """One delay of 3 h: at 5 h the value at 2 h, 100 (1 - e^(-0.2)); at 3 h the value at time 0; at
    1 h none, since the record holds no value at -2 h."""
    model = package(tmp_path / 'decay', DECAY)
    found = napkin(capsys, 'run', model, '--json', '--at', '1h,3h,5h', '--lag', 's.finished=3h')
    early, *values = found.doc['values']['s.finished']['values']
    assert 'reads it from -2 h, before the run starts at 0 h' in early['unavailable']
    assert values == pytest.approx([0, 100 * -math.expm1(-0.2)], rel=1e-8, abs=1e-9)


def test_a_lag_of_a_value_that_can_fall_is_a_warning_and_the_plain_read_stays(tmp_path, capsys):
    model = package(tmp_path / 'decay', DECAY)
    found = napkin(
        capsys, 'run', model, '--at', '0h,10h', '--value', 's.pending', '--lag', 's.pending=2h..6h'
    )
    assert found.code == 0
    assert found.err.splitlines() == [
        'warning: the lag is refused: s.pending can fall: s.finish of s takes from what it counts [lag]'
    ]
    row = found.out.splitlines()[2].split()
    assert row[:2] == ['s.pending', 'person']
    assert [float(cell) for cell in row[2:]] == pytest.approx([100, 100 * math.exp(-1)], rel=1e-5)


@pytest.mark.parametrize(
    'lag, message',
    [
        ('s.finished', '--lag takes PATH=FROM..TO'),
        ('s.finishd=2h..6h', 'no named value of the model; did you mean s.finished'),
        ('s.finished=6h..2h', 'from the shorter delay to the longer'),
        ('s.finished=2h..4h..6h', 'from the shorter delay to the longer'),
        ('s.finished=2..6h', 'give the unit of time'),
    ],
)
def test_a_lag_that_is_not_one_is_a_usage_error(tmp_path, capsys, lag, message):
    model = package(tmp_path / 'decay', DECAY)
    found = napkin(capsys, 'run', model, '--lag', lag)
    assert found.code == 2
    assert message in found.err


def test_the_text_of_a_run_builds_no_evidence_trail(tmp_path, capsys, monkeypatch):
    """Repair 12 of the audit (section 3.10): only the JSON document prints the evidence trails, so only
    `--json` builds them, because they cost more than the values. The trail builder is replaced by one
    that fails: the text of the run prints its table, with a lag too, and the JSON document fails."""
    from napkin.engine import report as reporting

    class Refused:
        def __init__(self, *args, **kwargs):
            raise AssertionError('a report built an evidence trail')

    model = package(tmp_path / 'decay', DECAY)
    monkeypatch.setattr(reporting, '_Trail', Refused)
    plain = napkin(capsys, 'run', model, '--at', '8h', '--value', 's.finished')
    assert plain.code == 0 and plain.err == ''
    assert plain.out.splitlines()[2].split() == ['s.finished', 'person', f'{100 * -math.expm1(-0.8):.6g}']
    lagged = napkin(capsys, 'run', model, '--at', '8h', '--lag', 's.finished=2h..6h', '--value', 's.finished')
    assert lagged.code == 0 and lagged.err == ''
    assert lagged.out.splitlines()[2].split()[-1] == f'{mean_finished(8):.6g}'
    with pytest.raises(AssertionError, match='a report built an evidence trail'):
        napkin(capsys, 'run', model, '--json', '--at', '8h')


CREW = """\
scenario "Crews"
    horizon 6 h

crew:
    work_state: enum[WAITING, WORKING, DONE] = WAITING
        "Crew work state"
    status ok when this.work_state == DONE
        "Repairs are complete."
    status degraded when this.work_state == WORKING
        "Crews are carrying out repairs."
    status degraded
        "Crews are waiting for access."
    work = event():
        after 2 h:
            this.work_state = WORKING
        after 2 h:
            this.work_state = DONE

crew.work.start()
"""


def test_a_status_display_shows_the_rating_and_the_text_of_its_case(tmp_path, capsys):
    """The crew waits until 2 h (the fallback), works until 4 h (the second case, which shares its
    rating with the fallback and has its own text), and is done from 4 h (spec, "Model text, status
    cases and evidence")."""
    model = package(tmp_path / 'crew', CREW)
    found = napkin(capsys, 'run', model, '--at', '1h,3h,4h,6h')
    assert found.code == 0, found.err
    lines = found.out.splitlines()
    rows = {line.split()[0]: line.split()[1:] for line in lines[2:4]}
    assert rows == {
        'crew.work_state': ['WAITING', 'WORKING', 'DONE', 'DONE'],
        'crew.status': ['degraded', 'degraded', 'ok', 'ok'],
    }
    assert lines[4:] == [
        'crew.status at 1 h: degraded: Crews are waiting for access.',
        'crew.status at 3 h: degraded: Crews are carrying out repairs.',
        'crew.status at 4 h, 6 h: ok: Repairs are complete.',
    ]
    doc = napkin(capsys, 'run', model, '--json', '--value', 'crew.status', '--at', '3h').doc
    assert doc['values']['crew.status']['values'] == [
        {'rating': 'degraded', 'text': 'Crews are carrying out repairs.', 'case': 'crew.status.case[1]'}
    ]


# 0.1 L and then 0.2 L reach the level 0.3 L of the alarm: in floats, one unit in the last place
# above it.
TOP_UP = """\
scenario "Top up"
    horizon 3 h

tank:
    level: L = 0 L in [0 L,]
    top = event():
        after 1 h:
            this.level += 0.1 L
            this.level += 0.2 L
    alarm = event():
        when this.level >= 0.3 L:
            this.alarm.start()
        after 0 h

tank.top.start()
"""


def test_a_near_tie_of_the_run_is_listed_under_the_table(tmp_path, capsys):
    model = package(tmp_path / 'top', TOP_UP, UNITS)
    found = napkin(capsys, 'run', model, '--at', '3h')
    assert found.code == 0, found.err
    heading, columns, row, pointer = found.out.splitlines()[-4:]
    assert heading == 'Near-ties (1 total, from 1 h to 1 h)'
    assert columns.split() == ['source', 'kind', 'count', 'first', 'last']
    assert row.split() == ['tank.alarm.when[0]', 'fire', '1', '1', 'h', '1', 'h']
    assert pointer == 'See near_ties in napkin run --json for every entry.'
    (tie,) = napkin(capsys, 'run', model, '--json', '--at', '3h').doc['near_ties']
    assert (tie['t'], tie['kind'], tie['part'], tie['owner']) == (1, 'fire', 'tank.alarm.when[0]', 'tank')
    assert tie['difference'] == (0.1 + 0.2) - 0.3


@pytest.mark.parametrize('same_end', [False, True], ids=['two-ends', 'same-end'])
@pytest.mark.parametrize('outside', [False, True], ids=['within-band', 'outside-band'])
def test_a_grouped_placement_reports_each_targets_own_band(tmp_path, capsys, same_end, outside):
    from napkin.engine import run
    from napkin.engine.report import report
    from napkin.model.compile import load_scenario
    from napkin.program.artifact import loads
    from napkin.program.config import Configuration, Request

    gap = 5e-9 if outside else 1e-10
    target = 3 + gap if same_end else 1 - gap
    other = 'yard.a' if same_end else 'yard.b'
    guard = f'this.a <= {target} L' if same_end else f'this.b >= {target} L'
    model = package(
        tmp_path / 'pipe',
        f"""scenario "Two targets on a closed pipe"
    horizon 1 h
yard:
    a: L = 4 L
    b: L = 0 L
    flow pipe: this.a -> this.b
        request = 1 L/h
    first = event():
        when this.a <= 3 L:
            this.first.start()
        after 0 h
    second = event():
        when {guard}:
            this.second.start()
        after 0 h
    clock = event():
        after 1 h
yard.clock.start()
""",
        UNITS,
    )
    result = napkin(capsys, 'run', model, '--json', '--at', '1h', '--value', 'yard.a')
    assert result.code == 0, result.err
    doc = result.doc
    assert doc['values']['yard.a']['values'] == [3]
    assert not doc['stopped']

    artifact = loads(load_scenario(model).artifact().data())
    (model / 'model.scn').unlink()
    config = Configuration(Request(1))
    record = run(artifact.program, config)
    found = report(record, artifact.program, config, ['yard.a'], [1], table=artifact.table)
    assert found.end == 1 and found.stopped == doc['stopped']
    assert found.values[0].values == (3,)
    assert not found.placements and not doc['placements']

    public = {tie.comparison: tie for tie in found.near_ties if tie.kind == 'settle'}
    cli = {row['comparison']: row for row in doc['near_ties'] if row['kind'] == 'settle'}
    assert set(public) == set(cli)
    if outside:
        # The earlier actual contact consumes its own trigger. Neither crossing
        # participates in a simultaneous incompatible placement at the clock.
        assert [entry.t for entry in record.entries('fire', 'yard.second.when[0]')] == pytest.approx(
            [1 - gap], rel=0, abs=2e-12
        )
        assert [entry.t for entry in record.entries('fire', 'yard.first.when[0]')] == [1]
        assert not public
    elif not same_end:
        # Each stock meets one target, and the contact puts it there: what the pipe did not carry is
        # the residue of b (docs/design/decisions.md, change 37). Neither is a tie.
        assert not public
        assert dict(record.manifest.residues)['yard.b'] == pytest.approx(-gap, rel=1e-6, abs=0)
    else:
        # The one stock meets two targets at once: it keeps its level, in the band of each.
        assert set(public) == {'yard.a == 3', f'{other} == {target:.17g}'}
        for comparison, tie in public.items():
            assert tie.message == cli[comparison]['message']
            assert 'within the tolerance' in tie.message
            assert abs(tie.difference) <= tie.tolerance


@pytest.mark.parametrize('checks, omitted', [('zedcba', '1 more source'), ('zfedcba', '2 more sources')])
def test_the_text_counts_five_near_tie_sources_and_the_json_keeps_every_entry(
    tmp_path, capsys, checks, omitted
):
    """At 1 h every guard holds at the boundary. At 2 h guard a falls just below it, then at
    3 h guard z holds at it again. The inclusive guard a still holds at 2 h within the level's band."""
    from napkin.program.config import Configuration, Request

    model_text = (
        'scenario "Checks"\n    horizon 3 h\n\ntank:\n    level: L = 1 L in [0 L, 2 L]\n    total: L = 0 L\n'
    )
    for name in checks:
        model_text += (
            f'    {name} = event():\n'
            '        after 0 h when this.level >= 1 L:\n'
            '            this.total += 1 L\n'
        )
    model_text += '    checks = event():\n        after 1 h:\n'
    model_text += ''.join(f'            this.{name}.start()\n' for name in checks)
    in_band, _ = band_samples(Configuration(Request(3)), 1)
    model_text += f"""\
        after 1 h:
            this.level -= {in_band} L
            this.a.start()
        after 1 h:
            this.level = 1 L
            this.z.start()

tank.checks.start()
"""
    model = package(tmp_path / 'checks', model_text, UNITS)
    found = napkin(capsys, 'run', model, '--value', 'tank.total')
    assert found.code == 0, found.err
    lines = found.out.splitlines()
    start = lines.index(f'Near-ties ({len(checks) + 2} total, from 1 h to 3 h)')
    assert [row.split() for row in lines[start + 2 : -1]] == [
        ['tank.a.step[0]', 'commit', '2', '1', 'h', '2', 'h'],
        ['tank.z.step[0]', 'commit', '2', '1', 'h', '3', 'h'],
        ['tank.b.step[0]', 'commit', '1', '1', 'h', '1', 'h'],
        ['tank.c.step[0]', 'commit', '1', '1', 'h', '1', 'h'],
        ['tank.d.step[0]', 'commit', '1', '1', 'h', '1', 'h'],
    ]
    assert lines[-1] == f'and {omitted}. See near_ties in napkin run --json for every entry.'
    ties = napkin(capsys, 'run', model, '--json', '--value', 'tank.total').doc['near_ties']
    assert [tie['t'] for tie in ties] == [1] * len(checks) + [2, 3]
    assert {(tie['owner'], tie['kind']) for tie in ties} == {
        *((f'tank.{name}#0', 'commit') for name in checks),
        ('tank.a#1', 'commit'),
        ('tank.z#1', 'commit'),
    }


def test_the_text_shows_no_near_tie_section_without_entries(tmp_path, capsys):
    model = package(tmp_path / 'no-alarm', TOP_UP.replace('>= 0.3 L', '>= 1 L'), UNITS)
    found = napkin(capsys, 'run', model, '--at', '3h', '--value', 'tank.level')
    assert found.code == 0, found.err
    assert len(found.out.splitlines()) == 3  # heading, columns and the requested row


def worked_network(tmp_path):
    """The worked network of the spec ("Worked network data and expected rates"), in W and Wh, to
    4 h: the garden route closes at 2 h."""
    text, tables = network()
    folder = package(
        tmp_path / 'network',
        'scenario "Network"\n    horizon 4 h\n' + textwrap.dedent(text),
        {
            'Wh': {'dimensions': {'energy': 1}, 'scale': 1, 'description': 'A watt hour.'},
            'W': {'dimensions': {'energy': 1, 'time': -1}, 'scale': 1, 'description': 'A watt.'},
        },
    )
    for name, body in tables.items():
        (folder / name).write_text(body, encoding='utf-8')
    return folder


def test_a_rate_between_stores_in_wh_shows_in_w_and_a_residue_of_the_solver_as_0(tmp_path, capsys):
    """Spec: the garden sends 4 W to the junction at 0 h and 3 W at 1 h, as the needs halve; once its
    route closes, the route carries 0 W, since its pull is 0. A flow between stores in Wh has its
    rate in Wh/h, which the table of units names W: the number is the same. The solver leaves a
    residue where the answer is 0, far below the run's tolerance of 1e-10 of the 4 W that the rate
    reaches: the text shows 0, and the JSON the record's number."""
    model = worked_network(tmp_path)
    path = 'links.garden_junction.carried.actual_rate'
    found = napkin(capsys, 'run', model, '--value', path, '--at', '0h,1h,3h')
    assert found.code == 0, found.err
    assert found.out.splitlines()[2].split() == [path, 'W', '-4', '-3', '0']
    doc = napkin(capsys, 'run', model, '--json', '--value', path, '--at', '3h').doc
    assert doc['values'][path]['unit'] == 'W'
    (residue,) = doc['values'][path]['values']
    assert abs(residue) <= 1e-10 * 4


@pytest.mark.parametrize(
    'spelling, shown',
    [('Wh/h', 'W'), ('kWh/h', 'kW'), ('L/h', 'L/h'), ('Wh', 'Wh'), ('Wh/Wh', 'Wh/Wh'), ('W*h/h', 'W')],
)
def test_a_composed_unit_shows_as_the_name_of_an_equal_unit(spelling, shown):
    """An equal unit has one dimension and one scale: kWh/h is 1000 Wh per hour, a kW. A plain
    ratio stays as it is written."""
    from napkin.commands.common import unit_shown
    from napkin.model.semantic import Units

    units = Units(
        {
            'h': ({'time': 1}, 1),
            'L': ({'volume': 1}, 1),
            'Wh': ({'energy': 1}, 1),
            'kWh': ({'energy': 1}, 1000),
            'W': ({'energy': 1, 'time': -1}, 1),
            'kW': ({'energy': 1, 'time': -1}, 1000),
            'fraction': ({}, 1),
        }
    )
    assert unit_shown(units, spelling) == shown
