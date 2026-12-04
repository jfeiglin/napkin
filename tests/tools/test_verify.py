"""The verifier (`tools/verify.py`): the rules that each record must obey (`invariants`), the list of the
cases that changed (`changed`), the digests that tell if a tier must run again (`digests`) and the set
of the audit's reproductions."""

import gzip
import hashlib
import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from napkin.engine import run
from napkin.engine.digest import engine_digest
from napkin.engine.timeline.record import key_of
from napkin.model.compile import compile_text
from napkin.program.record import Curve, Piece
from tools import verify

ROOT = Path(__file__).resolve().parents[2]

# A stock in a range, a flow under its capacity, and a flow with two legs that one fraction serves.
RULES = """scenario "The rules of a record"
    horizon 2 h
crew:
    hours: L = 10 L in [0 L, 20 L]
    used: L = 0 L
    work: L = 4 L in [0 L,]
    done: L = 0 L
    flow fill: SOURCE -> this.hours
        request = 2 L/h
        capacity = 3 L/h
    flow restore:
        flow labor: this.hours -> this.used
            request = 4 L/h
        flow job: this.work -> this.done
            request = 8 L/h
"""


@pytest.fixture(scope='module')
def ran():
    model = compile_text(RULES, verify.UNITS)
    return model, run(model.program, model.configuration)


def broken(model, record, path, *pieces):
    """The record with other pieces for the history of one path."""
    key = key_of(model.program, path)
    histories = tuple(replace(h, pieces=pieces) if h.key == key else h for h in record.histories)
    assert histories != record.histories
    return replace(record, histories=histories)


def test_the_record_of_a_run_obeys_each_rule(ran):
    model, record = ran
    assert record.failure is None
    assert verify.invariants(model, record, model.configuration.numerics) == []


@pytest.mark.parametrize(
    ('path', 'pieces', 'rules'),
    [
        # The stock falls to -16 L, out of its range, while its flow takes 4 L.
        (
            'crew.work',
            (Piece(0.0, 4.0, -10.0),),
            ('bounds crew.work at 2 h', 'conservation crew.work at 0 h'),
        ),
        # 5 L/h through a flow whose capacity is 3 L/h, which the stock does not receive: the rule reads
        # the middle of the piece.
        ('crew.fill.actual_rate', (Piece(0.0, 5.0),), ('capacities crew.fill.actual_rate at 1 h',)),
        # A fraction of 1.5 serves each leg more than its request.
        (
            'crew.restore.served_fraction',
            (Piece(0.0, 1.5),),
            ('requests crew.restore.served_fraction at 1 h',),
        ),
    ],
)
def test_a_record_that_breaks_a_rule_gives_each_violation(ran, path, pieces, rules):
    model, record = ran
    found = verify.invariants(model, broken(model, record, path, *pieces), model.configuration.numerics)
    for rule in rules:
        assert any(line.startswith(f'{rule}: ') for line in found), (rule, found)


def test_a_violation_within_the_band_of_the_run_is_none(ran):
    """1e-12 L below a bound of 0 L is roundoff: the band of a stock in litres is 1e-9 L."""
    model, record = ran
    within = broken(model, record, 'crew.work', Piece(0.0, 4.0, -8.0), Piece(0.5, -1e-12))
    assert verify.invariants(model, within, model.configuration.numerics) == []


def test_a_rate_that_steps_inside_a_piece_of_its_stock_is_checked_with_its_fit(ran):
    """One line from 10 L to 12 L over the 2 h holds the flows: 4 L in and 2 L out. The outflow stops at
    0.5 h, inside the piece, where the quadrature of the rates is not exact; the fit of each rate cuts
    there."""
    model, record = ran
    line = broken(model, record, 'crew.hours', Piece(0.0, 10.0, 1.0), Piece(2.0, 12.0))
    assert verify.invariants(model, line, model.configuration.numerics) == []


def test_a_rule_reads_the_middle_of_each_piece_away_from_its_moments():
    """A piece starts at a moment: the rules read no piece shorter than twice the crossing tolerance."""
    history = SimpleNamespace(
        pieces=(Piece(0.0, 1.0), Piece(1.0, 2.0), Piece(1.0 + 1e-9, 3.0), Piece(3.0, 4.0))
    )
    reader = SimpleNamespace(history=lambda key: history)
    assert verify._times(reader, ['value'], 4.0, 1e-8) == [0.5, 0.5 * (1.0 + 1e-9 + 3.0), 3.5]


def test_a_rule_keeps_the_first_violation_of_each_value_for_a_few_values():
    found = [(f'tank{k}.water', t, 'out') for k in range(verify.KEPT + 3) for t in (1.0, 2.0)]
    kept = verify._kept('bounds', found)
    assert kept[0] == 'bounds tank0.water at 1 h: out'
    assert kept[-1] == 'bounds of 3 other values' and len(kept) == verify.KEPT + 1


def test_the_integral_of_a_curved_piece_is_exact():
    curve = Curve(2.0, (0.5, 1.0, 0.25, -0.125))
    piece = Piece(1.0, 3.0, 0.0, curve)
    times = np.linspace(1.25, 2.5, 20001)
    values = [piece.at(t) for t in times]
    trapezoid = float(np.sum((np.array(values[1:]) + values[:-1]) * np.diff(times)) / 2)
    assert verify._integral([piece], [1.0], 1.25, 2.5) == pytest.approx(trapezoid, rel=1e-8)
    # A line, and a time before the first piece, which adds nothing.
    assert verify._integral([Piece(1.0, 2.0, 4.0)], [1.0], 0.0, 2.0) == pytest.approx(4.0)


def test_the_extremes_of_a_curved_piece_find_a_dip_between_its_ends():
    """T2 = 2x^2 - 1 is 1 at both ends of [-1, 1] and -1 in the middle."""
    piece = Piece(0.0, 1.0, 0.0, Curve(2.0, (0.0, 0.0, 1.0)))
    times = verify._extremes(piece, 0.0, 2.0, 0.0, np.inf)
    assert min(piece.at(t) for t in times) == pytest.approx(-1.0)
    # Far from its bounds, a curve keeps its two ends only.
    assert verify._extremes(piece, 0.0, 2.0, -10.0, 10.0) == [0.0, 2.0]


# ---- the comparison and the list of the changes ----------------------------------------------------


@pytest.fixture(scope='module')
def captured():
    data = verify.capture_one(
        verify.Case('fixture:sparse_tank@break', 'fixture:sparse_tank', breakpoints=('tank.pause.step[0]',))
    )
    assert data['error'] is None and data['invariants'] == []
    return data


def write(folder, data, case):
    folder.mkdir(exist_ok=True)
    verify._file(folder, case).write_bytes(gzip.compress(json.dumps({**data, 'case': case}).encode()))


def edited(data, change):
    """The capture with its record (JSON) changed in place by `change`."""
    record = json.loads(data['record'])
    change(record)
    return {**data, 'record': json.dumps(record)}


def moved(record):
    entry = next(e for e in record['trace'] if e['kind'] == 'commit')
    entry['t'] = float(entry['t']) + 1e-3


def raised(record):
    history = next(h for h in record['histories'] if h['key']['steps'] == ['water'])
    history['pieces'][-1]['value'] = float(history['pieces'][-1]['value']) * 1.01


def test_changed_lists_each_case_with_its_first_difference_and_counts_its_kind(tmp_path, captured, capsys):
    base, other = tmp_path / 'base', tmp_path / 'other'
    for case in ('same', 'moved', 'raised', 'failed', 'broken', 'gone'):
        write(base, captured, case)
    write(other, captured, 'same')
    write(other, edited(captured, moved), 'moved')
    write(other, edited(captured, raised), 'raised')
    write(other, {**captured, 'error': 'SimulationError: no', 'record': None, 'invariants': None}, 'failed')
    write(
        other,
        {**captured, 'invariants': ['bounds tank.water at 1 h: -1.0 is out of its range [0, None]']},
        'broken',
    )
    write(other, captured, 'new')

    found, new = verify.differences(base, other, exact=False)
    assert new == ['new']
    assert verify.changed(found, new, exact=False) == 5
    lines = capsys.readouterr().out.splitlines()
    assert lines[-1] == (
        '5 of 6 cases changed (numerical): 1 error, 1 invariant, 1 decision, 1 value, 1 missing; '
        'only in the new capture: new'
    )
    shown = dict(line.split(': ', 1) for line in lines[:-1])
    assert set(shown) == {'moved', 'raised', 'failed', 'broken', 'gone'}
    assert shown['moved'].startswith('record: decision') and ' moved by 0.001 h: ' in shown['moved']
    assert shown['raised'].startswith('record: tank.water at ') and '(by ' in shown['raised']
    assert shown['failed'] == "error None, now 'SimulationError: no'"
    assert shown['broken'] == 'invariant bounds tank.water at 1 h: -1.0 is out of its range [0, None]'


def test_a_capture_keeps_each_checkpoint_as_the_process_that_loads_its_file_sees_it(captured):
    assert captured['capture'] == verify.CAPTURE
    (checkpoint,) = captured['checkpoints']
    head, _, body = checkpoint.partition('\n')
    assert head == 'napkin checkpoint 4'
    data = json.loads(body)
    assert data['$'] == 'Checkpoint' and data['engine'] == '<engine>' and len(data['program']) == 64
    # The file holds no record and no logical state: the process that loads it makes them again.
    assert data['record']['$'] == 'Record' and data['state']['$'] == 'State'
    assert isinstance(data['saved'], str)


def left_out(data):
    """JSON as a capture of the first version wrote it: a manifest or a configuration without its method
    when the engine chooses it, and without its residues and its coverage note when it has none."""
    if isinstance(data, list):
        return [left_out(item) for item in data]
    if not isinstance(data, dict):
        return data
    data = {name: left_out(item) for name, item in data.items()}
    if data.get('$') in ('Manifest', 'Configuration'):
        for name in ('method', 'residues', 'unchecked_time_rates'):
            if name in data and not data[name]:
                del data[name]
    return data


def first_version(text):
    head, newline, body = text.rpartition('\n')
    return head + newline + json.dumps(left_out(json.loads(body)), separators=(',', ':'))


def test_a_capture_of_the_first_version_reads_with_the_fields_that_it_left_out(tmp_path, captured):
    old = {name: value for name, value in captured.items() if name != 'capture'}
    old = {
        **old,
        'record': first_version(old['record']),
        'resumed': first_version(old['resumed']),
        'checkpoints': [first_version(text) for text in old['checkpoints']],
    }
    assert old['record'] != captured['record']
    write(tmp_path, old, captured['case'])
    found = verify._load(verify._file(tmp_path, captured['case']))
    for name in ('record', 'resumed', 'checkpoints'):
        assert found[name] == captured[name]


def test_an_exact_difference_gives_its_size_and_a_broken_rule_is_a_difference_in_each_mode(captured):
    (kind, text), *_ = verify.compare_one(captured, edited(captured, raised), exact=True)[0]
    assert kind == 'value' and text.startswith('record: history tank.water, piece ')
    assert '(its value by ' in text
    old = {key: value for key, value in captured.items() if key != 'invariants'}  # a capture before the rules
    bad = {**captured, 'invariants': ['conservation tank.water at 0 h: off']}
    for exact in (False, True):
        assert verify.compare_one(old, bad, exact)[0] == [
            ('invariant', 'invariant conservation tank.water at 0 h: off')
        ]
        assert verify.compare_one(bad, bad, exact)[0] == [
            ('invariant', 'invariant conservation tank.water at 0 h: off (the base breaks it too)')
        ]
        assert verify.compare_one(bad, captured, exact) == (
            [],
            ['an invariant that only the base breaks: conservation tank.water at 0 h: off'],
        )


# ---- the digests and the sets ----------------------------------------------------------------------


def test_the_digests_cover_the_engine_and_every_file_in_four_parts(capsys):
    found = verify.digests()
    parts = {key: value for key, value in found.items() if key != 'combined'}
    assert set(parts) == {'engine', 'package', 'tests', 'tools', 'other'}
    assert found['engine'] == engine_digest()
    assert found['combined'] == hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()
    assert verify.main(['digest']) == 0
    assert json.loads(capsys.readouterr().out) == found


@pytest.mark.parametrize(
    ('name', 'part'),
    [
        ('napkin/engine/digest.py', 'package'),
        ('tests/test_store.py', 'tests'),
        ('conftest.py', 'tests'),
        ('scenarios/tests/test_catalogue.py', 'tests'),
        ('scenarios/heat_wave_blackout/tests/test_answers.py', 'tests'),
        ('tools/check.py', 'tools'),
        ('scenarios/heat_wave_blackout/model.scn', 'other'),
        ('docs/audit/repro/tier.scn', 'other'),
        ('pyproject.toml', 'other'),
    ],
)
def test_each_file_belongs_to_one_part_of_the_digests(name, part):
    assert verify._part(name) == part


def test_the_repro_set_holds_one_case_for_each_model_of_the_audit_with_its_defaults():
    models = sorted((ROOT / 'docs' / 'audit' / 'repro').glob('*.scn'))
    found = verify.cases('repro')
    assert models and [case.source for case in found] == [str(p.relative_to(ROOT)) for p in models]
    assert [case.name for case in found] == [f'repro:{p.stem}' for p in models]
    assert all(case.run is None and case.hours is None and not case.keys for case in found)
