"""The speed gate: the CPU time of the engine by kind of work.

    python -B -m tools.bench.gate measure OUT [BUILD] [options]
    python -B -m tools.bench.gate compare OUT BASE CANDIDATE [options]

A kind of work is a family of `families.py`: a program made as text, with nothing of the catalogue in it.
The gate runs each kind at its two sizes (three for the declared solvers), and the seven large models of
the timing set of `tools/verify.py`, which count together as one line, the geometric mean.

`measure` measures one build and shows, for each kind, the time at each size, the growth of the time
against the growth of the work, and the failure of a run that stops. `compare` measures two builds in turn,
judges the candidate and ends with PASS or FAIL. Its exit status is 1 for a FAIL.

**A build** is the folder of a clean checkout, or FOLDER@MODULE for another engine in it: a module with
`run(program, configuration)`, and with its own `read` and `report` if it has them. The default module is
`napkin.engine`. So two engines of one checkout compare as two checkouts do.

**A sample** is the CPU time (`time.process_time`) of the timed part of one program, in a fresh process,
one process at a time, with one thread for the linear algebra and the run store off (`probe.py`). The
compile is not in it. The samples of two builds alternate as in `paired.py`, whose campaign this is: the
same command again keeps the samples that OUT holds and goes on. A run gets `--limit` seconds of CPU time.
One that passes them is recorded as over the limit, with no time.

**The growth** of a kind from one size to the next is the power of the work that the time grows with:
log(time / time) / log(work / work), where the family says what the work of a size is (`Family.work`). A
kind with three sizes has the larger of its two growths. 1 is in proportion to the work.

**The rules of a PASS.** Each one is judged for each kind:

- the candidate finishes each run within the limit, at each size;
- it takes at most `--ratio` times the time of the base (1.05) at each size: the median of the ratios of
  the pairs. Where the base passes the limit, the candidate has a ratio below its time over the limit,
  shown with `<`. A base that is over the limit is never taken as fast, and a candidate over it fails;
- its growth is at most the limit of the kind (`Family.growth`, or `--growth`);
- the answers of the two builds agree: the same decisions in the same order at times that agree, and the
  same readings within the tolerances of `tools/verify.py` (`numerical` and `readings`). A fast wrong
  answer is a FAIL.

The seven models pass together: each one finishes with the same answers, and the geometric mean of their
ratios is within `--ratio`. The table has the worst kind first, and the last lines give the geometric mean
of the kinds and the verdict. A sample that varies by more than 10% between its repeats has a `~`: take it
again on a quiet machine. A small size takes a second or less in some kinds, and there the noise alone can
be over 5%: before you believe a narrow FAIL, take the kind again with more `--repeats`.

The samples are in OUT/samples.jsonl, the builds and the settings in OUT/builds.json, and the answers of
the first pair in OUT/answers. Run nothing else that loads the machine at the same time.
"""

from __future__ import annotations

import argparse
import gzip
import json
import math
import re
import statistics
import subprocess
import tempfile
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path

from tools import verify
from tools.bench import paired, probe
from tools.bench.families import FAMILIES, SEED, write
from tools.bench.measure import LONGEST, SHOWN, shortened, stop_words

ENGINE = 'napkin.engine'
RATIO = paired.LIMIT
LIMIT = 120.0  # the seconds of CPU time of one run
SPREAD = 1.10  # the largest over the least of the repeats of a sample that needs no other look
MODELS = 'large models'
# A process gets this many times its limit, and `SLACK` seconds, of the clock: the compile and the
# answers are outside the limit, and another process can hold the processor.
CLOCK, SLACK = 4, 900
PROBE = Path(probe.__file__).resolve()


# ---- the samples ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Build:
    """A build: the folder of its checkout, and the module of its engine."""

    folder: Path
    engine: str = ENGINE

    @classmethod
    def of(cls, text):
        """The build that `FOLDER` or `FOLDER@MODULE` names."""
        found = re.fullmatch(r'(.+)@([A-Za-z_][\w.]*)', text)
        folder, engine = found.groups() if found else (text, ENGINE)
        return cls(Path(folder).resolve(), engine)


def case_name(family, n):
    """The name of the case of a kind at a size."""
    return f'{family}@{n}'


def cases(kinds, size='all', models=True):
    """The cases of a campaign: each kind at the sizes that `size` asks for (`small`, `large`: the last, or
    `all`), then the large models."""
    chosen = {'small': slice(0, 1), 'large': slice(-1, None), 'all': slice(None)}[size]
    found = [case_name(name, n) for name in kinds for n in FAMILIES[name].sizes[chosen]]
    return found + ([case.name for case in verify.TIMING] if models else [])


def job(case, folder, engine=ENGINE, limit=LIMIT, answers=None):
    """The job of `probe.py` for a case, whose program is written into `folder`."""
    asked = {'engine': engine, 'limit': limit, 'answers': answers and str(answers)}
    family, _, n = case.partition('@')
    if family not in FAMILIES:
        return {**asked, 'case': case, 'task': 'run'}
    found = FAMILIES[family]
    return {
        **asked,
        'path': str(write(family, int(n), folder)),
        'task': found.task,
        'count': int(n),
        'seed': SEED if found.sampled else None,
        'varies': found.varies,
    }


def sample(build, case, limit, answers=None):
    """One sample of a case in a fresh process of a build: its `seconds` of CPU time, or None with its
    `error`, `over` for a run that the limit ended, and its `counts`."""
    with tempfile.TemporaryDirectory(prefix='napkin-gate-') as folder:
        asked = json.dumps(job(case, folder, build.engine, limit, answers))
        try:
            found, error = paired.launched(
                build.folder, ['-P', str(PROBE), asked], timeout=CLOCK * limit + SLACK
            )
        except subprocess.TimeoutExpired:
            found, error = {'over': True}, None
    if error:
        return {'seconds': None, 'error': shortened(error, LONGEST), 'over': False}
    if found['over']:
        return {'seconds': None, 'error': f'over {limit:g} s', 'over': True}
    stop = found.pop('stop')
    if stop is not None:
        return {'seconds': None, 'error': shortened(stop_words(*stop), LONGEST), 'over': False}
    return {**found, 'error': None}


def answers_file(out, case, name):
    return Path(out) / 'answers' / f'{case.replace(":", "_")}.{name}.json.gz'


def campaign(builds, out, chosen, repeats, limit):
    """Take the samples of the cases that OUT does not hold (`paired.campaign`). `builds` gives a `Build`
    for `base`, for `candidate`, or for both. The first repeat keeps its answers."""
    (Path(out) / 'answers').mkdir(parents=True, exist_ok=True)

    def take(name, case, pair):
        kept = answers_file(out, case, name) if pair == 0 else None
        return sample(builds[name], case, limit, kept)

    paired.campaign(
        {name: build.folder for name, build in builds.items()},
        out,
        chosen,
        repeats,
        take,
        {'seconds': limit, 'seed': SEED, 'engines': {name: build.engine for name, build in builds.items()}},
    )


# ---- what the samples say -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Times:
    """The samples of one case and one build: the seconds of each repeat (None for one that failed), the
    first error, whether each repeat is over the limit, and the counts of the work."""

    seconds: tuple[float | None, ...]
    error: str | None = None
    over: bool = False
    counts: dict | None = None

    @property
    def median(self):
        return None if self.error or not self.seconds else statistics.median(self.seconds)

    @property
    def uneven(self):
        """Whether the repeats differ by more than `SPREAD`."""
        return self.median is not None and max(self.seconds) > SPREAD * min(self.seconds)

    def shown(self):
        if self.median is None:
            return self.error if self.over else 'FAILED' if self.error else '-'
        return f'{self.median:.2f}{"~" if self.uneven else ""}'


def times(rows, case, build):
    """The `Times` of a case and a build in the rows of a campaign."""
    mine = [row for row in rows if (row['case'], row['build']) == (case, build)]
    errors = [row['error'] for row in mine if row['error']]
    return Times(
        tuple(row['seconds'] for row in mine),
        errors[0] if errors else None,
        bool(mine) and all(row.get('over') for row in mine),
        next((row['counts'] for row in mine if row.get('counts')), None),
    )


def growth(family, found):
    """The largest growth of a kind between two sizes that follow one another: the power of its work that
    its time grows with (see the module). `found` is {size: seconds or None}; None where no two sizes that
    follow one another have a time."""
    work = FAMILIES[family].work
    powers = [
        math.log(found[b] / found[a]) / math.log(work(b) / work(a))
        for a, b in pairwise(sorted(found))
        if found[a] and found[b]
    ]
    return max(powers, default=None)


@dataclass(frozen=True)
class Ratio:
    """The time of the candidate over that of the base: the median of the pairs, or, where the base is over
    the limit, a number that the ratio is below (`bound`)."""

    value: float
    bound: bool = False

    def __str__(self):
        return f'{"<" if self.bound else ""}{self.value:.3f}'


def ratio(base, candidate, limit):
    """The `Ratio` of two `Times`, or None where the samples give none."""
    if candidate.median is None:
        return None
    if base.over:
        return Ratio(candidate.median / limit, bound=True)
    if base.median is None or len(base.seconds) != len(candidate.seconds):
        return None
    return Ratio(statistics.median(b / a for a, b in zip(base.seconds, candidate.seconds, strict=True)))


def mean(ratios):
    """The geometric mean of some ratios, below which it lies if one of them is a bound."""
    if not ratios:
        return None
    return Ratio(
        math.exp(statistics.fmean(math.log(each.value) for each in ratios)), any(r.bound for r in ratios)
    )


def differences(out, case):
    """The differences of the answers of the two builds for a case, as texts, and None where one of them
    holds no answers. Each run of a study has answers of its own."""
    files = [answers_file(out, case, name) for name in ('base', 'candidate')]
    if not all(path.exists() for path in files):
        return None
    return disagreements(*(json.loads(gzip.decompress(path.read_bytes())) for path in files))


def disagreements(base, other):
    """The differences of two lists of answers (`probe._answers`), one for each record."""
    if len(base) != len(other):
        return [f'{len(base)} records, now {len(other)}']
    found = []
    for a, b in zip(base, other, strict=True):
        stops, _ = verify.numerical(a, b)
        found += [text for _, text in stops]
        scales = dict(map(tuple, a['manifest']['comparison_scales']))
        found += verify.readings(a['readings'], b['readings'], scales)[0]
        if a.get('trails') != b.get('trails'):
            found.append('the evidence trails differ')
    return found


# ---- the verdict ----------------------------------------------------------------------------------------


@dataclass
class Line:
    """The judgement of one kind, or of the large models together: its sizes with the times of the base and
    of the candidate, its ratios, the growth of the base and of the candidate, and why it does not pass."""

    name: str
    sizes: list
    ratios: list
    grown: tuple = (None, None)
    most: float | None = None
    reasons: list = field(default_factory=list)
    notes: list = field(default_factory=list)

    @property
    def whole(self):
        """The geometric mean of the ratios of its sizes."""
        return mean([each for each in self.ratios if each is not None])

    @property
    def worst(self):
        """The order of the table: what does not pass first, a kind with no ratio before the others, then
        the largest ratio."""
        largest = max((each.value for each in self.ratios if each is not None), default=math.inf)
        return (not self.reasons, None not in self.ratios, -largest)


def judged(rows, out, chosen, limits):
    """The `Line` of each kind of the cases and of the large models, the worst first. `limits` holds the
    `limit` of a run in seconds, the largest `ratio`, and `growth`: {kind: the largest growth}."""
    found = []
    models = [case for case in chosen if '@' not in case]
    for name in dict.fromkeys(case.partition('@')[0] for case in chosen if '@' in case):
        mine = [case for case in chosen if case.partition('@')[0] == name]
        line = _line(rows, out, name, mine, limits)
        line.grown = tuple(
            growth(
                name, {int(case.partition('@')[2]): pair[k].median for case, pair in zip(mine, line.sizes)}
            )
            for k in (0, 1)
        )
        line.most = limits['growth'].get(name)
        if line.most is not None and line.grown[1] is not None and line.grown[1] > line.most:
            line.reasons.append(f'the time grows with the power {line.grown[1]:.2f} of the work')
        for case, each in zip(mine, line.ratios, strict=True):
            if each is not None and each.value > limits['ratio']:
                line.reasons.append(f'{case} takes {each} of the base')
        found.append(line)
    if models:
        line = _line(rows, out, MODELS, models, limits)
        if line.whole is not None and line.whole.value > limits['ratio']:
            line.reasons.append(f'the geometric mean is {line.whole} of the base')
        found.append(line)
    return sorted(found, key=lambda line: line.worst)


def _line(rows, out, name, mine, limits):
    """The line of some cases, with what each case alone decides: that it finishes, and its answers."""
    pairs = [(times(rows, case, 'base'), times(rows, case, 'candidate')) for case in mine]
    line = Line(name, pairs, [ratio(*pair, limits['limit']) for pair in pairs])
    for case, (base, candidate), each in zip(mine, pairs, line.ratios, strict=True):
        if candidate.error:
            line.reasons.append(f'{case}: {shortened(candidate.error, SHOWN)}')
        elif base.error and not base.over:
            line.reasons.append(f'{case}: the base gives no time: {shortened(base.error, SHOWN)}')
        elif each is None:
            line.reasons.append(f'{case}: the samples are not complete')
        else:
            differ = differences(out, case)
            if differ:
                line.reasons.append(f'{case}: other answers: {shortened(differ[0], SHOWN)}')
            elif differ is None and base.over:
                line.notes.append(f'{case}: the base is over the limit, so its answers are not compared')
            elif differ is None:
                line.reasons.append(f'{case}: no answers to compare')
    return line


def verdict(lines):
    """(the printed lines, passed) of the judgement of a comparison."""
    text = [f'{"":4}  {"kind":15}  {"base s":>24}  {"candidate s":>24}  {"ratio":>21}  growth (limit)']
    for line in lines:
        sides = [' '.join(pair[k].shown() for pair in line.sizes) for k in (0, 1)]
        if line.name == MODELS:
            sides = [_mean_seconds([pair[k] for pair in line.sizes]) for k in (0, 1)]
            ratios = str(line.whole or '-')
        else:
            ratios = ' '.join('-' if each is None else str(each) for each in line.ratios)
        grown = ' -> '.join('-' if power is None else f'{power:.2f}' for power in line.grown)
        limit = '' if line.most is None else f' ({line.most:g})'
        head = 'FAIL' if line.reasons else 'PASS'
        text.append(
            f'{head}  {line.name:15}  {sides[0]:>24}  {sides[1]:>24}  {ratios:>21}  '
            f'{"" if line.name == MODELS else grown + limit}'.rstrip()
        )
        text += [f'      {reason}' for reason in line.reasons] + [f'      {note}' for note in line.notes]
    kinds = [line for line in lines if line.name != MODELS]
    known = [line.whole for line in kinds if line.whole is not None]
    failed = [line.name for line in lines if line.reasons]
    if kinds:
        text.append(f'Geometric mean of {len(known)} of {len(kinds)} kinds: {mean(known) or "none"}')
    text.append(f'FAIL: {", ".join(failed)}' if failed else 'PASS')
    return text, not failed


def _mean_seconds(found):
    """The geometric mean of the seconds of the large models, as the table shows it."""
    if any(each.median is None for each in found):
        return 'not each one finished'
    return f'{math.exp(statistics.fmean(math.log(each.median) for each in found)):.2f}'


def table(rows, chosen, name='base'):
    """The printed lines of `measure`: a row for each kind at each size, then the large models."""
    text = [f'{"kind":15}  {"size":>7}  {"CPU s":>10}  {"growth":>6}  {"moments":>8}  {"pieces":>8}']
    models = [case for case in chosen if '@' not in case]
    for family in dict.fromkeys(case.partition('@')[0] for case in chosen if '@' in case):
        found = {
            int(case.partition('@')[2]): times(rows, case, name)
            for case in chosen
            if case.partition('@')[0] == family
        }
        power = growth(family, {n: each.median for n, each in found.items()})
        for n, each in found.items():
            grown = f'{power:.2f}' if power is not None and n == max(found) else ''
            text.append(f'{family:15}  {n:7}  {each.shown():>10}  {grown:>6}{_counts(each)}')
            if each.error and not each.over:
                text.append(f'      {shortened(each.error, SHOWN)}')
    seven = [times(rows, case, name) for case in models]
    for case, each in zip(models, seven, strict=True):
        text.append(f'{case:24}  {each.shown():>10}  {"":6}{_counts(each)}'.rstrip())
    if seven:
        text.append(f'{MODELS}, geometric mean: {_mean_seconds(seven)} s')
    return text


def _counts(found):
    if not found.counts:
        return ''
    return f'  {found.counts["moments"]:8}  {found.counts["pieces"]:8}'


# ---- the command ----------------------------------------------------------------------------------------


def powers(asked):
    """{kind: the largest growth} from the `--growth` options: `off`, POWER for each kind, or KIND=POWER."""
    found = {name: family.growth for name, family in FAMILIES.items()}
    for text in asked:
        name, _, power = text.rpartition('=')
        if name and name not in FAMILIES:
            raise argparse.ArgumentTypeError(f'no kind {name!r}')
        for each in [name] if name else FAMILIES:
            found[each] = None if power == 'off' else float(power)
    return found


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog='python -m tools.bench.gate',
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    commands = parser.add_subparsers(dest='command', required=True)
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument('--repeats', type=paired.positive, default=3, help='the repeats of each run (3)')
    shared.add_argument('--limit', type=float, default=LIMIT, help='seconds of CPU time of a run (120)')
    shared.add_argument(
        '--kind', action='append', choices=tuple(FAMILIES), help='only this kind (repeatable)'
    )
    shared.add_argument('--size', choices=('small', 'large', 'all'), default='all', help='the sizes (all)')
    shared.add_argument('--no-models', action='store_true', help='leave the seven large models out')
    alone = commands.add_parser('measure', parents=[shared], help='measure one build')
    alone.add_argument('out', type=Path, help='the folder of the samples')
    alone.add_argument('build', type=Build.of, nargs='?', default=Build(verify.ROOT), help='the build (this)')
    both = commands.add_parser('compare', parents=[shared], help='judge a candidate against a base')
    both.add_argument('out', type=Path, help='the folder of the samples')
    both.add_argument('base', type=Build.of, help='the build of the base: FOLDER or FOLDER@MODULE')
    both.add_argument('candidate', type=Build.of, help='the build of the candidate')
    both.add_argument('--ratio', type=float, default=RATIO, help='the largest ratio of a kind (1.05)')
    both.add_argument(
        '--growth',
        action='append',
        default=[],
        metavar='[KIND=]POWER',
        help='the largest growth of a kind or of each one, or `off` (the limit of each family)',
    )
    options = parser.parse_args(argv)
    chosen = cases(options.kind or FAMILIES, options.size, not options.no_models and not options.kind)
    if options.command == 'measure':
        campaign({'base': options.build}, options.out, chosen, options.repeats, options.limit)
        print('\n'.join(table(paired.samples(options.out), chosen)))
        return 0
    try:
        limits = {'limit': options.limit, 'ratio': options.ratio, 'growth': powers(options.growth)}
    except (ValueError, argparse.ArgumentTypeError) as problem:
        parser.error(str(problem))
    builds = {'base': options.base, 'candidate': options.candidate}
    campaign(builds, options.out, chosen, options.repeats, options.limit)
    lines, passed = verdict(judged(paired.samples(options.out), options.out, chosen, limits))
    print('\n'.join(lines))
    return 0 if passed else 1


if __name__ == '__main__':
    raise SystemExit(main())
