"""The paired timings of two builds (`tools/bench/paired.py`): the alternating order of the samples, the
median of the paired ratios against the limit, a campaign that continues, and the builds it refuses."""

import hashlib
import json
import subprocess
import sys

import pytest

from tools.bench import paired

CASES = ['timing:juneau', 'timing:heat_wave']


@pytest.fixture
def builds(monkeypatch):
    """Two builds whose samples take the seconds of `seconds` ({build: seconds}), in the order of
    `taken`; each build has a commit of its own."""
    taken, seconds, records = [], {'base': 10.0, 'candidate': 10.0}, {'base': 'r', 'candidate': 'r'}
    monkeypatch.setattr(paired, 'commit', lambda build: f'commit-{build}')

    def sample(build, case):
        taken.append((case, build))
        return {'seconds': seconds[build], 'error': None, 'record': records[build]}

    monkeypatch.setattr(paired, 'sample', sample)
    return {'base': 'base', 'candidate': 'candidate'}, taken, seconds, records


def test_the_samples_of_a_case_alternate_and_a_second_command_keeps_them(tmp_path, builds):
    folders, taken, _, _ = builds
    paired.campaign(folders, tmp_path, CASES, 3)
    order = ['base', 'candidate', 'candidate', 'base', 'base', 'candidate']
    assert taken == [(case, build) for case in CASES for build in order]
    paired.campaign(folders, tmp_path, CASES, 3)
    assert len(taken) == 12 and len(paired.samples(tmp_path)) == 12
    assert json.loads((tmp_path / 'builds.json').read_text())['candidate'] == 'commit-candidate'


@pytest.mark.parametrize(('seconds', 'passed'), [(10.4, True), (10.5, True), (11.0, False)])
def test_a_case_passes_when_its_median_ratio_is_within_the_limit(tmp_path, builds, seconds, passed):
    folders, _, times, _ = builds
    times['candidate'] = seconds
    paired.campaign(folders, tmp_path, CASES[:1], 3)
    lines, good = paired.summary(paired.samples(tmp_path), CASES[:1], 3)
    assert good is passed
    assert lines[0].startswith('PASS' if passed else 'FAIL')
    assert f'{seconds / 10:.3f}' in lines[0]


def test_the_median_of_the_pairs_decides(tmp_path):
    rows = [
        {'case': 'c', 'pair': pair, 'build': build, 'seconds': seconds, 'error': None, 'record': 'r'}
        for pair, base, candidate in ((0, 10.0, 12.0), (1, 10.0, 10.0), (2, 10.0, 9.0))
        for build, seconds in (('base', base), ('candidate', candidate))
    ]
    lines, passed = paired.summary(rows, ['c'], 3)
    assert passed and lines == ['PASS  c: 1.000 (1.200, 1.000, 0.900; limit 1.05)']


def test_a_failed_missing_or_different_sample_fails_its_case(tmp_path, builds):
    folders, _, _, records = builds
    records['candidate'] = 'other'
    paired.campaign(folders, tmp_path, CASES[:1], 2)
    lines, passed = paired.summary(paired.samples(tmp_path), CASES[:1], 2)
    assert not passed and lines[1:] == [
        '      pair 1: the two records differ',
        '      pair 2: the two records differ',
    ]
    failed = [
        {**row, 'error': 'SimulationError: stop'} if row['pair'] == 0 else row
        for row in paired.samples(tmp_path)
    ]
    lines, passed = paired.summary(failed, CASES[:1], 2)
    assert not passed and lines[0].startswith('FAIL') and 'pair 1 failed: SimulationError: stop' in lines[1]
    lines, passed = paired.summary(paired.samples(tmp_path)[:3], CASES[:1], 2)
    assert not passed and lines[-1] == '      pair 2 is not complete'


def test_a_campaign_refuses_the_folder_of_other_builds(tmp_path, builds, monkeypatch):
    folders, _, _, _ = builds
    paired.campaign(folders, tmp_path, CASES[:1], 1)
    monkeypatch.setattr(paired, 'commit', lambda build: f'new-{build}')
    with pytest.raises(SystemExit, match='other builds'):
        paired.campaign(folders, tmp_path, CASES[:1], 1)


def test_a_build_with_changes_in_its_package_is_refused(tmp_path):
    def git(*arguments):
        subprocess.run(['git', '-C', str(tmp_path), *arguments], check=True, capture_output=True)

    (tmp_path / 'napkin').mkdir()
    (tmp_path / 'napkin' / 'engine.py').write_text('A = 1\n')
    git('init', '-q')
    git('add', '.')
    git('-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '-m', 'start')
    assert len(paired.commit(tmp_path)) == 40
    (tmp_path / 'napkin' / 'engine.py').write_text('A = 2\n')
    with pytest.raises(SystemExit, match='has changes'):
        paired.commit(tmp_path)


def test_the_cases_are_the_timing_set_of_verify():
    from tools.verify import TIMING

    assert set(CASES) <= {case.name for case in TIMING}
    with pytest.raises(SystemExit):
        paired.main(['a', 'b', 'c', '--case', 'timing:none'])


@pytest.mark.parametrize(('cases', 'pairs'), [(CASES, 5), (CASES, 1), (CASES[:1], 3), (CASES[::-1], 3)])
def test_a_campaign_cannot_change_the_sample_plan(tmp_path, builds, cases, pairs):
    folders, taken, _, _ = builds
    paired.campaign(folders, tmp_path, CASES, 3)
    with pytest.raises(SystemExit, match='cases or pair count'):
        paired.campaign(folders, tmp_path, cases, pairs)
    assert len(taken) == len(paired.samples(tmp_path)) == 12


def test_resume_completes_exactly_the_remaining_samples(tmp_path, builds, monkeypatch):
    folders, taken, _, _ = builds
    sample = paired.sample

    def interrupted(build, case):
        if len(taken) == 3:
            raise KeyboardInterrupt
        return sample(build, case)

    monkeypatch.setattr(paired, 'sample', interrupted)
    with pytest.raises(KeyboardInterrupt):
        paired.campaign(folders, tmp_path, CASES, 2)
    monkeypatch.setattr(paired, 'sample', sample)
    paired.campaign(folders, tmp_path, CASES, 2)
    assert taken == [(case, b) for case in CASES for b in ('base', 'candidate', 'candidate', 'base')]

    path = tmp_path / 'samples.jsonl'
    path.write_text(path.read_text() * 2)
    with pytest.raises(SystemExit, match='scheduled sequence'):
        paired.campaign(folders, tmp_path, CASES, 2)


def test_a_paired_sample_has_the_digest_of_the_exact_capture(monkeypatch, capsys):
    from tools import verify

    case = verify.Case('test', 'fixture:two_rounds')
    monkeypatch.setattr(verify, 'TIMING', (case,))
    monkeypatch.setattr(sys, 'argv', ['-c', case.name])
    expected = verify.capture_one(case)
    assert expected['error'] is None
    exec(paired.SAMPLE, {})
    result = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert result['record'] == hashlib.sha256(json.dumps(expected['record']).encode()).hexdigest()
    assert result['error'] is None and result['stop'] is None
