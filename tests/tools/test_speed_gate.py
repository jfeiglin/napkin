"""The speed gate by kind of work (`tools/bench/gate.py`): each kind compiles and runs at its small size,
through the measurement of the gate itself (`probe.py`); the growth, the ratios and the verdict of made-up
samples; and a run that the limit ends. No test judges a duration of the engine."""

import copy
import gzip
import json
import os
import subprocess
import sys

import pytest

from tools import verify
from tools.bench import families, gate, paired, probe

LIMITS = {'limit': 100.0, 'ratio': 1.05, 'growth': gate.powers([])}


@pytest.mark.parametrize('kind', list(families.FAMILIES))
def test_each_kind_runs_at_its_small_size_and_gives_its_answers(kind, tmp_path):
    """The mode of the gate that shows that each program still compiles, runs to its end and has answers
    to compare."""
    (case,) = gate.cases([kind], 'small', models=False)
    kept = tmp_path / 'answers.gz'
    found = probe.measured(gate.job(case, tmp_path, answers=kept, limit=600))
    assert found['stop'] is None and found['seconds'] > 0 and not found['over']
    assert found['counts']['pieces'] > 0
    answers = json.loads(gzip.decompress(kept.read_bytes()))
    assert answers and gate.disagreements(answers, copy.deepcopy(answers)) == []
    assert all(
        any(isinstance(v, float) for row in each['readings']['values'] for v in row) for each in answers
    )


def test_each_kind_has_a_small_and_a_large_size_and_a_limit_of_its_growth():
    for family in families.FAMILIES.values():
        assert len(family.sizes) >= 2 and list(family.sizes) == sorted(set(family.sizes))
        assert family.work(family.sizes[-1]) > family.work(family.sizes[0]) > 0
        assert family.growth >= 1


def test_the_decisions_of_the_answers_are_those_of_verify():
    assert probe.DECISIONS == verify.DECISIONS


# ---- the samples ----------------------------------------------------------------------------------------


def rows(base, candidate, **more):
    """The rows of a campaign from {case: the seconds of each repeat}, or a text for an error."""
    found = []
    for name, side in (('base', base), ('candidate', candidate)):
        for case, taken in side.items():
            for pair, each in enumerate(taken):
                failed = isinstance(each, str)
                found.append(
                    {
                        'case': case,
                        'pair': pair,
                        'build': name,
                        'seconds': None if failed else each,
                        'error': each if failed else None,
                        'over': failed and each.startswith('over'),
                        **more,
                    }
                )
    return found


def answered(out, case, base=(1.0, 2.0), candidate=(1.0, 2.0), start=3.0, moved=0.0):
    """Write the answers of the two builds for a case: two readings of one value, and one start."""
    (out / 'answers').mkdir(exist_ok=True)
    for name, values, t in (('base', base, start), ('candidate', candidate, start + moved)):
        entry = {'t': t, 'kind': 'start', 'part': 'a.go', 'owner': 'a#1', 'details': []}
        found = {
            'trace': [entry],
            'failure': None,
            'histories': [],
            'manifest': {'comparison_scales': []},
            'readings': {'paths': ['a.x'], 'times': [1.0, 2.0], 'values': [list(values)]},
        }
        gate.answers_file(out, case, name).write_bytes(gzip.compress(json.dumps([found]).encode()))


@pytest.fixture
def small_and_large():
    """The two cases of a kind whose work is in proportion to its size, and its sizes."""
    small, large = families.FAMILIES['smooth'].sizes
    return gate.case_name('smooth', small), gate.case_name('smooth', large), large / small


def judge(found, out, chosen, limits=LIMITS):
    return gate.verdict(gate.judged(found, out, chosen, limits))


def test_equal_builds_pass_and_a_slower_one_fails_at_either_size(tmp_path, small_and_large):
    small, large, grown = small_and_large
    for case in (small, large):
        answered(tmp_path, case)
    base = {small: [1.0, 1.1, 1.0], large: [grown] * 3}
    lines, passed = judge(rows(base, base), tmp_path, [small, large])
    assert passed and lines[-1] == 'PASS' and lines[1].startswith('PASS  smooth')
    for case in (small, large):
        slower = {**base, case: [1.06 * each for each in base[case]]}
        lines, passed = judge(rows(base, slower), tmp_path, [small, large])
        assert not passed and lines[-1] == 'FAIL: smooth'
        assert f'{case} takes 1.060 of the base' in lines[2]


def test_a_candidate_whose_time_grows_faster_than_the_work_fails(tmp_path, small_and_large):
    small, large, grown = small_and_large
    for case in (small, large):
        answered(tmp_path, case)
    found = {small: [1.0], large: [grown**1.5]}
    assert gate.growth('smooth', dict(zip(families.FAMILIES['smooth'].sizes, (1.0, grown**1.5)))) == (
        pytest.approx(1.5)
    )
    lines, passed = judge(rows(found, found), tmp_path, [small, large])
    assert not passed and 'grows with the power 1.50 of the work' in lines[2]
    # The limit is an argument: of each kind, of one kind, or none.
    for asked in (['1.6'], ['smooth=1.6'], ['off'], ['1.1', 'smooth=off']):
        assert judge(rows(found, found), tmp_path, [small, large], {**LIMITS, 'growth': gate.powers(asked)})[
            1
        ]


def test_the_growth_of_a_kind_with_three_sizes_is_the_larger_of_two():
    assert gate.growth('held_solver', {10: 1.0, 100: 10.0, 1000: 1000.0}) == pytest.approx(2)
    assert gate.growth('held_solver', {10: 1.0, 100: None, 1000: 1000.0}) is None


def test_a_cut_base_is_a_bound_and_a_cut_candidate_fails(tmp_path, small_and_large):
    small, _, _ = small_and_large
    over = 'over 100 s'
    lines, passed = judge(rows({small: [over]}, {small: [20.0]}), tmp_path, [small])
    assert passed and '<0.200' in lines[1] and 'its answers are not compared' in lines[2]
    # Nearly as slow as the limit: the base takes more than that, so the candidate passes; slower than the
    # limit is no pass of any kind, and a base that is cut is no fast base.
    for base in ([1.0], [over]):
        lines, passed = judge(rows({small: base}, {small: [over]}), tmp_path, [small])
        assert not passed and f'{small}: over 100 s' in lines[2]


def test_a_failed_or_a_missing_sample_fails_its_kind(tmp_path, small_and_large):
    small, _, _ = small_and_large
    answered(tmp_path, small)
    stopped = 'the run stops at 1 h (evaluation): no value'
    for base, candidate, said in (
        ([1.0], [stopped], stopped),
        ([stopped], [1.0], 'the base gives no time'),
        ([1.0, 1.0], [1.0], 'not complete'),
        ([1.0], [], 'not complete'),
    ):
        lines, passed = judge(rows({small: base}, {small: candidate}), tmp_path, [small])
        assert not passed and said in lines[2]


@pytest.mark.parametrize(
    ('other', 'agrees'),
    [
        ({'candidate': (1.0, 2.0 + 1e-6)}, True),
        ({'candidate': (1.0, 2.1)}, False),
        ({'moved': 1e-8}, True),
        ({'moved': 1e-3}, False),
    ],
)
def test_a_fast_wrong_answer_fails(tmp_path, small_and_large, other, agrees):
    small, _, _ = small_and_large
    found = rows({small: [1.0]}, {small: [0.1]})
    lines, passed = judge(found, tmp_path, [small])
    assert not passed and 'no answers to compare' in lines[2]
    answered(tmp_path, small, **other)
    lines, passed = judge(found, tmp_path, [small])
    assert passed is agrees and (agrees or 'other answers' in lines[2])


def test_the_worst_kind_is_first_and_the_mean_is_geometric(tmp_path):
    kinds = {'smooth': 0.5, 'clock': 1.0, 'rest': 0.25}
    cases = {gate.case_name(name, families.FAMILIES[name].sizes[0]): ratio for name, ratio in kinds.items()}
    for case in cases:
        answered(tmp_path, case)
    found = rows({case: [2.0] for case in cases}, {case: [2 * ratio] for case, ratio in cases.items()})
    lines, passed = judge(found, tmp_path, list(cases))
    assert passed and [line.split()[1] for line in lines[1:4]] == ['clock', 'smooth', 'rest']
    assert lines[4] == 'Geometric mean of 3 of 3 kinds: 0.500'


def test_the_large_models_are_one_line_with_their_geometric_mean(tmp_path):
    models = [case.name for case in verify.TIMING]
    assert gate.cases([], models=True) == models
    for case in models:
        answered(tmp_path, case)
    base = {case: [1.0] for case in models}
    # One model may be slower than the limit where the mean is within it.
    candidate = {**base, models[0]: [1.2]}
    lines, passed = judge(rows(base, candidate), tmp_path, models)
    assert passed and len(lines) == 3 and f'{1.2 ** (1 / len(models)):.3f}' in lines[1]
    lines, passed = judge(rows(base, {case: [1.1] for case in models}), tmp_path, models)
    assert not passed and 'the geometric mean is 1.100 of the base' in lines[2]
    answered(tmp_path, models[1], candidate=(1.0, 3.0))
    lines, passed = judge(rows(base, base), tmp_path, models)
    assert not passed and f'{models[1]}: other answers' in lines[2]


def test_the_table_of_one_build_shows_the_growth_and_uneven_repeats(small_and_large):
    small, large, grown = small_and_large
    counts = {'counts': {'moments': 4, 'trace': 9, 'pieces': 70}}
    lines = gate.table(rows({small: [1.0, 1.2], large: [grown, grown]}, {}, **counts), [small, large])
    assert '1.10~' in lines[1] and lines[1].split()[-2:] == ['4', '70']
    assert '~' not in lines[2]
    lines = gate.table(rows({small: [1.0], large: ['over 100 s']}, {}), [small, large])
    assert 'over 100 s' in lines[2]


# ---- a campaign -----------------------------------------------------------------------------------------


def test_a_build_names_its_folder_and_its_engine(tmp_path):
    assert gate.Build.of(str(tmp_path)) == gate.Build(tmp_path, 'napkin.engine')
    assert gate.Build.of(f'{tmp_path}@napkin.other') == gate.Build(tmp_path, 'napkin.other')
    assert gate.Build.of(f'{tmp_path}/a@b/c').folder == tmp_path / 'a@b' / 'c'


def test_a_comparison_takes_its_samples_in_turn_and_judges_them(tmp_path, monkeypatch, capsys):
    taken = []
    monkeypatch.setattr(paired, 'commit', lambda build: f'commit of {build}')

    def sample(build, case, limit, answers=None):
        taken.append((build.engine, answers is not None))
        if answers is not None:
            answered(tmp_path, case)
        return {'seconds': 1.0 if build.engine == 'napkin.engine' else 0.5, 'error': None, 'over': False}

    monkeypatch.setattr(gate, 'sample', sample)
    command = ['compare', str(tmp_path), 'here', 'here@napkin.other', '--kind', 'smooth', '--size', 'small']
    assert gate.main([*command, '--repeats', '2']) == 0
    old, new = 'napkin.engine', 'napkin.other'
    assert taken == [(old, True), (new, True), (new, False), (old, False)]
    assert 'Geometric mean of 1 of 1 kinds: 0.500' in capsys.readouterr().out
    assert gate.main([*command, '--repeats', '2', '--ratio', '0.4']) == 1 and len(taken) == 4
    with pytest.raises(SystemExit, match='other builds'):
        gate.main([*command, '--repeats', '2', '--limit', '5'])


def test_the_measurement_of_a_process_ends_at_its_limit(tmp_path):
    """A process of its own, through the command line of the probe: the same job completes within a large
    limit and is over a small one."""
    case = gate.case_name('smooth', families.FAMILIES['smooth'].sizes[0])
    build = gate.Build(verify.ROOT)
    assert gate.sample(build, case, limit=0.05) == {'seconds': None, 'error': 'over 0.05 s', 'over': True}
    lost = gate.sample(gate.Build(verify.ROOT, 'napkin.no_such_engine'), case, limit=1)
    assert lost['error'].startswith('ModuleNotFoundError') and lost['seconds'] is None and not lost['over']


def test_the_probe_imports_nothing_of_the_gate(tmp_path):
    """The probe runs in the folder of another build, whose tools can be older: it loads with no module of
    `tools`."""
    code = (
        'import runpy, sys\n'
        f'runpy.run_path({str(gate.PROBE)!r})\n'
        'assert not [name for name in sys.modules if name.partition(".")[0] in ("tools", "napkin")]'
    )
    environment = {name: value for name, value in os.environ.items() if name != 'PYTHONPATH'}
    subprocess.run([sys.executable, '-B', '-P', '-c', code], cwd=tmp_path, env=environment, check=True)
