"""Paired timings of two builds of napkin on the slow models: python -m tools.bench.paired BASE
CANDIDATE OUT [--pairs N] [--case NAME].

BASE and CANDIDATE are the folders of two clean checkouts of napkin, for example two worktrees. The
cases are the timing set of `tools/verify.py` (`TIMING`): the slow models of the catalogue, and the
prototype at three horizons. A sample runs one case in a fresh process of one build, through the
build's own verification workload, with the run store off and one thread for the linear algebra.
It keeps the seconds of the run, its failure and a digest of its record. A run that stops before its
horizon is a failed sample, in the words of `measure.stopped` (its time and its kind), with no
seconds: no ratio is made of it, and its case does not pass.

Each case has N pairs of samples (3 by default), in alternating order: BASE then CANDIDATE, CANDIDATE
then BASE, and so on. The ratio of a case is the median of the ratios CANDIDATE/BASE of its pairs. A
case passes when each sample completed, paired records agree and its ratio is at most `LIMIT`.
Use `tools/verify.py` to diagnose differences.

Each sample is one line of OUT/samples.jsonl, and OUT/builds.json gives the commit of each build. The
same command again keeps each sample that OUT holds, so a campaign continues after an interruption. The
builds, cases and number of pairs must match the original campaign. The exit status is 1 when a
case does not pass.

Take the samples alone on the machine, with the same Python and the same power settings throughout.

`campaign` and `order` take the samples of the speed gate too (`gate.py`), which gives its own way to
take one.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import subprocess
import sys
from pathlib import Path

from tools.bench.measure import LONGEST, SHOWN, shortened, stop_words
from tools.verify import TIMING

# The largest median ratio CANDIDATE/BASE of the seconds of a run that a case passes with.
LIMIT = 1.05
# One thread for the linear algebra of a sample.
THREADS = {name: '1' for name in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS')}
# One sample: the case of the timing set named by argv[1], through the build's own capture, with the
# failure of its record, if it has one, as [time, kind, words] (`reported`).
SAMPLE = """
import hashlib, json, sys, time
from napkin.engine import run
from tools import verify
(case,) = [case for case in verify.TIMING if case.name == sys.argv[1]]
# Match capture_one's timed region. Full verification separately checks the readings and
# invariants. Neither is used by a pair and both can dwarf the time of the run.
model = verify._model(case)
configuration = verify._configuration(model, case, verify._keys(model, case))
start = time.perf_counter()
result = run(model.program, configuration)
seconds = time.perf_counter() - start
text = verify._text(result)
view = json.loads(text)
failure = view.get('failure') if isinstance(view, dict) else None
stop = None
if failure is not None:
    t, details = failure['t'], dict(failure['details'])
    t = t['fraction'][0] / t['fraction'][1] if isinstance(t, dict) else t
    stop = [t, details.get('kind'), details.get('message')]
record = hashlib.sha256(json.dumps(text, sort_keys=True).encode()).hexdigest()
print(json.dumps({'seconds': seconds, 'error': None, 'stop': stop, 'record': record}))
"""


def commit(build):
    """The commit of the clean checkout `build`. Changes to the package, workloads or tools stop the command."""
    changes = git(build, 'status', '--porcelain')
    if changes:
        raise SystemExit(f'{build} has changes: use a clean worktree')
    return git(build, 'rev-parse', 'HEAD')


def git(folder, *arguments):
    return subprocess.run(
        ['git', '-C', str(folder), *arguments], capture_output=True, text=True, check=True
    ).stdout.strip()


def sample(build, case):
    """One sample of `case` in a fresh process of `build`: {'seconds', 'error', 'record'}."""
    found, error = launched(build, ['-c', SAMPLE, case])
    return {'seconds': None, 'error': error, 'record': None} if error else reported(found)


def launched(build, arguments, timeout=None):
    """(what it printed, its error) of a fresh Python process of a build: the process runs in the folder
    of the build, with the run store off and one thread for the linear algebra, and its last line is one
    JSON value. A process that fails gives its last words as the error, and one that takes more than
    `timeout` seconds raises `subprocess.TimeoutExpired`."""
    environment = {
        **os.environ,
        **THREADS,
        'PYTHONPATH': str(build),
        'NAPKIN_STORE': 'off',
        'PYTHONDONTWRITEBYTECODE': '1',
    }
    done = subprocess.run(
        [sys.executable, '-B', *arguments],
        cwd=build,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
    )
    if done.returncode:
        said = done.stderr.strip().splitlines()
        return None, said[-1] if said else f'exit {done.returncode}'
    return json.loads(done.stdout.splitlines()[-1]), None


def reported(found):
    """A sample as the campaign keeps it, from what `SAMPLE` printed: a run that stopped before its
    horizon is a failure in the words of `measure.stopped`, with no seconds."""
    found = dict(found)
    stop = found.pop('stop', None)
    if stop is not None and not found['error']:
        found.update(seconds=None, error=shortened(stop_words(*stop), LONGEST))
    return found


def order(pair):
    """The builds of a pair in the order of their samples: BASE first in the pairs 0, 2, ..."""
    return ('base', 'candidate') if pair % 2 == 0 else ('candidate', 'base')


def samples(out):
    """The samples that OUT holds."""
    path = Path(out) / 'samples.jsonl'
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line]


def campaign(builds, out, cases, pairs, take=None, plan=None):
    """Take each sample of `cases` that OUT does not hold, case by case, and add it to OUT. `builds` is
    {'base': folder, 'candidate': folder}, or one of the two; OUT/builds.json gives their commits.

    `take(name, case, pair)` takes one sample of the build `name`, as `sample` does by default. `plan`
    holds the settings of the campaign that a second command must not change: here the limit."""
    take = take or (lambda name, case, pair: sample(builds[name], case))
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    cases = list(cases)
    if len(set(cases)) != len(cases):
        raise SystemExit('Each timing case must be selected once')
    identity = {
        'cases': cases,
        'pairs': pairs,
        **({'limit': LIMIT} if plan is None else plan),
        **{name: commit(build) for name, build in builds.items()},
        'python': platform.python_version(),
        'machine': platform.platform(),
    }
    held = out / 'builds.json'
    if held.exists():
        if json.loads(held.read_text(encoding='utf-8')) != identity:
            raise SystemExit(f'{out} has other builds, environment, cases or pair count. Use a new folder')
    elif (out / 'samples.jsonl').exists():
        raise SystemExit(f'{out} already contains samples without a campaign definition')
    else:
        held.write_text(json.dumps(identity, indent=2) + '\n', encoding='utf-8')
    schedule = (
        (case, pair, build)
        for case in cases
        for pair in range(pairs)
        for build in order(pair)
        if build in builds
    )
    for row in samples(out):
        if (row['case'], row['pair'], row['build']) != next(schedule, None):
            raise SystemExit(f'{out} contains samples outside the scheduled sequence')
    with (out / 'samples.jsonl').open('a', encoding='utf-8') as file:
        for case, pair, build in schedule:
            found = {'case': case, 'pair': pair, 'build': build, **take(build, case, pair)}
            file.write(json.dumps(found) + '\n')
            file.flush()
            took = (
                f'failed: {shortened(found["error"], SHOWN)}'
                if found['error']
                else f'{found["seconds"]:.2f} s'
            )
            print(f'{case}  pair {pair + 1}  {build}: {took}', flush=True)


def summary(found, cases, pairs):
    """(lines, passed): for each case of `cases`, its median ratio and its paired ratios, PASS or FAIL,
    and its notes; and True when each case passes."""
    lines, passed = [], True
    for case in cases:
        taken = {(row['pair'], row['build']): row for row in found if row['case'] == case}
        ratios, notes = [], []
        for pair in range(pairs):
            base, candidate = taken.get((pair, 'base')), taken.get((pair, 'candidate'))
            if base is None or candidate is None:
                notes.append(f'pair {pair + 1} is not complete')
            elif base['error'] or candidate['error']:
                notes.append(f'pair {pair + 1} failed: {base["error"] or candidate["error"]}')
            else:
                ratios.append(candidate['seconds'] / base['seconds'])
                if base['record'] != candidate['record']:
                    notes.append(f'pair {pair + 1}: the two records differ')
        median = statistics.median(ratios) if len(ratios) == pairs else None
        good = not notes and median is not None and median <= LIMIT
        passed = passed and good
        shown = 'none' if median is None else f'{median:.3f}'
        each = ', '.join(f'{ratio:.3f}' for ratio in ratios)
        lines.append(f'{"PASS" if good else "FAIL"}  {case}: {shown} ({each}; limit {LIMIT})')
        lines += [f'      {note}' for note in notes]
    return lines, passed


def positive(text):
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError('must be a whole number from 1')
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(prog='python -m tools.bench.paired', description=__doc__.split('\n')[0])
    parser.add_argument('base', type=Path, help='the folder of the clean checkout of the base build')
    parser.add_argument(
        'candidate', type=Path, help='the folder of the clean checkout of the candidate build'
    )
    parser.add_argument('out', type=Path, help='the folder of the samples')
    parser.add_argument('--pairs', type=positive, default=3, help='the pairs of samples of each case (3)')
    names = [case.name for case in TIMING]
    parser.add_argument('--case', action='append', choices=names, help='only this case (repeatable)')
    options = parser.parse_args(argv)
    cases = options.case or names
    builds = {'base': options.base.resolve(), 'candidate': options.candidate.resolve()}
    campaign(builds, options.out, cases, options.pairs)
    lines, passed = summary(samples(options.out), cases, options.pairs)
    print('\n'.join(lines))
    return 0 if passed else 1


if __name__ == '__main__':
    raise SystemExit(main())
