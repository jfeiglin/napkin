"""Validate a focused change, or explicitly request the complete repository check.

Scenario changes select their readers, owned tests, central scenario contracts and
owned summaries. They use one test process to reuse compiled models. Documentation
changes run lint only. Shared-code changes require --tests PATH or explicit --all;
they never silently launch the full catalogue. --plan shows the stages without work.

--tests PATH runs only the requested pytest paths and lint, without rendering summaries.
Repeat it for several paths. --deep adds matching deep tests.
--skip-summaries reuses existing publication results for a focused scenario check.

The evidence stage compiles each selected package (every one with --all) and fails when a value of
it rests on no record, the compiler's `no_record` warning (the evidence rule, change 16), or is not
the datum that its record cites, its `datum` warning: another number, or a value that only the run
computes, which a datum, being a number, cannot be.

--touched checks the changes since the merge base of HEAD with --base REV (default: the branch of
the repair, `TOUCHED_BASE`). It runs ruff on the changed Python files, the tests marked `smoke`, and
then the tests that guard the changed source files (`tools/guards.py`) with the tests of `ALWAYS`
that exist, each with 2 workers. It does not run a changed test file for itself: check it with
--tests PATH. --touched --plan shows the selection.

--all retains the complete tests and catalogue publication comparison.
--all --deep also runs exhaustive admission tests and replays three stored simulations.
--release adds release metadata, current declared spread studies, the everyday tier on the oldest
Python that napkin admits (`OLDEST`, --oldest-python PATH) and wheel checks and uses an empty run
store. The current publication check covers briefs, readings, source dossiers and the source manifest.

The run store reuses simulations, not compilation or rendering. A cache hit is not a
promise of a fast full-catalogue check. Use targeted tests during development and run
exhaustive validation only when it is needed.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path, PurePosixPath

from . import catalogue, guards
from .catalogue import ROOT

# The variable that selects the scenarios of the tests (tests/selection.py).
SELECTION = 'NAPKIN_TEST_SCENARIOS'
# One thread for the linear algebra of each process: the test workers already use every core.
THREADS = {name: '1' for name in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS')}
# The folders and files that the full lint reads.
LINTED = ('napkin', 'tools', 'tests', 'scenarios', 'docs', 'conftest.py')
# The touched tier (--touched): its default base, its pytest workers, and the tests that it runs for
# any change, when they exist.
TOUCHED_BASE = 'claude/beautiful-mayer-k9x8gb'
TOUCHED_JOBS = 2
ALWAYS = ('tests/audit/', 'tests/engine/test_differential.py', 'tests/architecture/test_general.py')
# A line that marks a test function `smoke` (the marker of pyproject.toml).
SMOKE = re.compile(r'^\s*@pytest\.mark\.smoke\b', re.MULTILINE)
# The oldest Python that `pyproject.toml` admits (`requires-python`): a release also runs the everyday
# tier on it (`oldest`), which leaves out the catalogue test.
OLDEST = (3, 12)
CATALOGUE_TEST = 'scenarios/tests/test_catalogue.py'


def run(command, cwd=ROOT, environment=None):
    """Run one command in the checkout, its output streaming through; return its exit status."""
    environment = {
        key: value
        for key, value in {
            **os.environ,
            **THREADS,
            'PYTHONDONTWRITEBYTECODE': '1',
            **(environment or {}),
        }.items()
        if value is not None
    }
    return subprocess.run([str(part) for part in command], cwd=cwd, env=environment, check=False).returncode


def python(*arguments):
    return [sys.executable, '-B', *arguments]


def lint(paths=LINTED):
    """Ruff's check and its format check of `paths` (none: nothing to do)."""
    if not paths:
        return 0
    return run(python('-m', 'ruff', 'check', *paths)) or run(
        python('-m', 'ruff', 'format', '--check', *paths)
    )


def tests(marker, scope=None, *, paths=(), jobs=None):
    """Run explicit paths or selected scenario contracts; full coverage is explicit."""
    if scope == () and not paths:
        return 0
    selection = {SELECTION: None if scope is None else ','.join(scope)}
    focused = scope is not None and not paths
    workers = jobs if jobs is not None else (0 if scope is not None or paths else 'auto')
    # Package properties in one file can share the same completed scenario on a worker.
    schedule = ['--dist=loadfile'] if scope is None and not paths and marker == 'not deep' else []
    return run(
        python(
            '-m',
            'pytest',
            '-q',
            '-p',
            'no:cacheprovider',
            '-n',
            str(workers),
            *schedule,
            '--maxfail=1',
            '--focused' if focused else '--no-focused',
            *(['--all-scenarios'] if scope is None else []),
            '--scenario-selection',
            '*' if scope is None else ','.join(scope),
            *(['--result-cache-scope=test'] if focused else []),
            '--durations=0',
            '--durations-min=10',
            '-m',
            marker,
            *(['--'] if paths else []),
            *paths,
        ),
        environment=selection,
    )


def verify_store():
    """Three stored runs, simulated again, are the same bit for bit. They run in a process of their
    own (`--verify-store`), which starts with one thread for the linear algebra (`run`)."""
    return run(python('-m', 'tools.check', '--verify-store', '3'))


def stored_runs_again(number):
    """Simulate `number` stored runs again and compare each with the store: 0 when none differs."""
    from napkin import store

    return 1 if store.verify(store.default_directory(), number) else 0


def summaries(scope=None, jobs=4, spreads=False):
    """Check current briefs, readings and dossiers. A full check also verifies the manifest. Sampling
    replays the current declared spreads at their authored sizes when requested."""
    if scope == ():
        return 0
    publish = python(
        '-m', 'tools.publish', '--check', '--jobs', str(jobs), *(['--sample-spreads'] if spreads else [])
    )
    if scope is None:
        return run(publish)
    selected = [part for sid in scope for part in ('--scenario', sid)]
    return run([*publish, *selected])


def changed_files(base='main'):
    """The files that differ from the merge base of HEAD with `base` (or `origin/<base>`): committed,
    staged, unstaged and new. None when git cannot tell."""

    def git(*arguments):
        done = subprocess.run(['git', *arguments], cwd=ROOT, capture_output=True, text=True, check=False)
        return done.stdout.splitlines() if done.returncode == 0 else None

    for reference in (base, f'origin/{base}'):
        found = git('merge-base', 'HEAD', reference)
        if found:
            break
    else:
        return None
    tracked = git('diff', '--name-only', '--no-renames', found[0])
    new = git('ls-files', '--others', '--exclude-standard')
    if tracked is None or new is None:
        return None
    return sorted({name for name in (*tracked, *new) if name})


def smoke_files(root=ROOT):
    """The test files of `tests/` and `scenarios/` that mark a test function `smoke` (`SMOKE`)."""
    files = sorted([*(root / 'tests').rglob('test_*.py'), *(root / 'scenarios').rglob('test_*.py')])
    return [
        path.relative_to(root).as_posix() for path in files if SMOKE.search(path.read_text(encoding='utf-8'))
    ]


def touched(changed, root=ROOT):
    """The selection of the touched tier for the changed paths `changed` (`changed_files`), a dict:

    - `lint`: the changed Python files that still exist;
    - `smoke`: the test files that mark a test `smoke` (`smoke_files`);
    - `tests`: the tests that guard the changed source files (`guards.guarding`), and the tests of
      `ALWAYS` that exist;
    - `guarded` and `unguarded`: the changed Python files that are not test files, with a pattern of
      `guards.GUARDS` and with none;
    - `changed_tests`: the changed test files, which the tier does not run for themselves."""
    python_files = [path for path in changed if path.endswith('.py')]
    sources = [path for path in python_files if not PurePosixPath(path).name.startswith('test_')]
    guarded = [path for path in sources if guards.patterns_of(path)]
    return {
        'lint': [path for path in python_files if (root / path).is_file()],
        'smoke': smoke_files(root),
        'tests': guards.distinct([*guards.guarding(guarded), *(p for p in ALWAYS if (root / p).exists())]),
        'guarded': guarded,
        'unguarded': [path for path in sources if path not in guarded],
        'changed_tests': [path for path in python_files if path not in sources],
    }


def readers_of(root=ROOT):
    """{owner: the owners whose models read a file of its folder} (`catalogue.readers`): each owner with
    a model reads its own folder, and the folder of a family's modules is read by the models that use
    them."""
    return catalogue.readers(root)


def scope_of(paths, scenario_ids, readers=None):
    """(scope, reason): the scenarios whose checks cover every change in `paths`, or None when the
    change needs the whole check, with the reason in words. A change in the folder of an owner
    (`catalogue.owner_of`) covers the scenarios that read the folder (`readers`, {owner: scenarios}; by
    default each scenario reads only its own folder), so a change in a folder of modules covers the
    scenarios that use them."""
    if not paths:
        return None, 'no file differs from main'
    readers = readers if readers is not None else {sid: (sid,) for sid in scenario_ids}
    scope = set()
    for path in paths:
        parts = PurePosixPath(path).parts
        owner = catalogue.owner_of(path)
        if owner is not None:
            if not readers.get(owner):
                return None, f'{path} is in the folder of a scenario that is gone, or of no scenario'
            scope |= set(readers[owner])
        elif not path.endswith('.md') or not (
            len(parts) == 1
            or parts[0] == 'docs'
            or PurePosixPath(path).is_relative_to(catalogue.DOCS)
            or path == catalogue.INDEX
        ):
            # The written docs: those at the root, the engine's in docs/, the catalogue's in
            # scenarios/docs/ and its index. Data in a folder of docs (the source manifest) is read by
            # the tests, so it is not documentation: it needs the tests that read it.
            return None, f'{path} is outside the scenario folders and the written docs'
    names = ', '.join(sorted(scope)) or 'no scenario'
    return tuple(sorted(scope)), f'every change is in the docs or in the folder of {names}'


def unsupported(scope=None, root=ROOT):
    """{owner: [message]} of each owner of the catalogue at `root` that runs as a model of its own
    (`catalogue.entries`), or of those that `scope` names, whose model a record does not support: the
    warnings of the evidence rule (docs/design/decisions.md, change 16), the reports of its compile
    with the code `no_record`, a value that rests on no record, or `datum`, a value that differs from a
    datum that its record cites (`napkin.model.support`), each at its file and line. A model being
    explored still runs with them, but a scenario package of the catalogue has none. A model that does
    not compile gives its first problem, since its evidence cannot be read."""
    from napkin.model.compile import load_scenario
    from napkin.model.language.problems import LanguageError
    from napkin.model.support import CODE, DATUM

    def place(problem):
        file = Path(problem.file)
        return f'{file.relative_to(root).as_posix() if file.is_relative_to(root) else file}:{problem.line}'

    found = {}
    for name, entry in catalogue.entries(root).items():
        if scope is not None and name not in scope:
            continue
        try:
            reports = load_scenario(entry).reports
        except LanguageError as error:
            first = error.problems[0]
            found[name] = [
                f'{place(first)}: it does not compile, so its evidence is not read: {first.message}'
            ]
            continue
        warned = [f'{place(item)}: {item.message}' for item in reports if item.code in (CODE, DATUM)]
        if warned:
            found[name] = warned
    return found


def evidence(scope=None, root=ROOT):
    """The stage of the evidence rule: 0 when a record supports every value of each selected package
    (`unsupported`), else 1, with each warning."""
    if scope == ():
        return 0
    found = unsupported(scope, root)
    for name, messages in found.items():
        count = len(messages)
        print(f'{name}: {count} {"part" if count == 1 else "parts"} without the support of a record')
        for message in messages:
            print(f'  {message}')
    return 1 if found else 0


def catalogue_problems(model):
    """The problems of a model of the catalogue against the catalogue's own rules, which the language
    leaves open (scenarios/docs/catalogue.md): each output says whom it covers, with a scope of its own or the
    scope on the scenario line. Each problem names the output as the file names it."""

    from tools.publish.brief import brief_of, reported_paths, shown, value_note

    if model.declared.scenario.scope is not None:
        return []
    paths = dict.fromkeys([*(reported_paths(model) or ()), *shown(brief_of(model), model)])
    return [
        {
            'code': 'catalogue',
            'path': name,
            'message': 'an output of the catalogue says whom it covers: give it scope "…", or the scenario one',
        }
        for name in paths
        if value_note(model, 'reporting', name, 'scope') is None
    ]


def release_notes():
    """The package version has notes under its heading in CHANGELOG.md, and a v* tag at HEAD names it."""
    from napkin import __version__

    notes, keep = [], False
    for line in (ROOT / 'CHANGELOG.md').read_text(encoding='utf-8').splitlines():
        if line.startswith('## '):
            keep = line == f'## {__version__}' or line.startswith(f'## {__version__} ')
        elif keep:
            notes.append(line)
    if not any(line.strip() for line in notes):
        print(f'CHANGELOG.md has no notes under a "## {__version__}" heading')
        return 1
    tags = subprocess.run(
        ['git', 'tag', '--points-at', 'HEAD'], cwd=ROOT, capture_output=True, text=True, check=False
    ).stdout.split()
    versions = [tag for tag in tags if re.fullmatch(r'v\d+\.\d+\.\d+.*', tag)]
    if versions and f'v{__version__}' not in versions:
        print(f'The tag {versions[0]} at HEAD does not name the package version {__version__}')
        return 1
    print(f'Release {__version__}: notes found; tag HEAD v{__version__} once the check passes')
    return 0


def build_leftovers(root):
    """The folders of an earlier build in the checkout `root`: `build/` and each `*.egg-info`. A
    leftover `build/lib/napkin/scenarios` goes into the next wheel, as `pip wheel` builds in the tree."""
    return [path for path in [root / 'build', *sorted(root.glob('*.egg-info'))] if path.exists()]


def remove_build_leftovers(root):
    """Delete the folders of an earlier build in the checkout `root` (`build_leftovers`)."""
    for path in build_leftovers(root):
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()


def wheel():
    """Build the wheel and install it in a fresh environment outside the checkout, then run the smoke
    test there (`tests/release/wheel_smoke.py`).

    It deletes `build/` and `*.egg-info` before the build, and again after it. The commands of the
    fresh environment run from its temporary folder, without the `PYTHON*` variables of this
    process: a `PYTHONPATH` that holds the checkout would show its modules, and a `*.egg-info` there
    reads as an installed `napkin-sim`, which pip then does not install."""
    remove_build_leftovers(ROOT)
    try:
        with tempfile.TemporaryDirectory(prefix='napkin-wheel-') as name:
            temporary = Path(name)
            dist, environment = temporary / 'dist', temporary / 'venv'
            build = python(
                '-m', 'pip', 'wheel', '--no-build-isolation', '--no-deps', ROOT, '--wheel-dir', dist
            )
            if run(build, cwd=ROOT):
                return 1
            remove_build_leftovers(ROOT)

            def fresh(command):
                return run(command, cwd=temporary, environment=isolated())

            if fresh([sys.executable, '-m', 'venv', environment]):
                return 1
            interpreter = venv_python(environment)
            wheels = sorted(dist.glob('*.whl'))
            return (
                fresh([interpreter, '-m', 'pip', 'install', '-c', ROOT / 'requirements.lock', *wheels])
                or fresh([interpreter, '-m', 'pip', 'check'])
                or fresh([interpreter, '-I', ROOT / 'tests/release/wheel_smoke.py', ROOT])
            )
    finally:
        remove_build_leftovers(ROOT)


def isolated():
    """The environment of a command in a fresh environment of Python: without the `PYTHON*` variables
    of this process, which would show it the modules of the checkout."""
    return {key: None for key in os.environ if key.startswith('PYTHON') and key != 'PYTHONDONTWRITEBYTECODE'}


def venv_python(environment):
    """The interpreter of the virtual environment in the folder `environment`."""
    return environment / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')


def oldest(interpreter=None):
    """The everyday tier on the oldest Python that `pyproject.toml` admits (`OLDEST`): `interpreter`, or
    `python3.12` on the PATH. It makes a fresh environment outside the checkout with the locked
    requirements, and runs the tests of the checkout there, with the run store off, so that each run
    is calculated on that Python. An interpreter of another version, or none, fails the stage."""
    version = '.'.join(map(str, OLDEST))
    found = interpreter or shutil.which(f'python{version}')
    if found is None:
        print(f'No interpreter of Python {version} on the PATH: give one with --oldest-python PATH')
        return 1
    with tempfile.TemporaryDirectory(prefix='napkin-oldest-') as name:
        temporary = Path(name)
        environment = temporary / 'venv'
        if run([found, '-m', 'venv', environment], cwd=temporary, environment=isolated()):
            return 1
        interpreter = venv_python(environment)
        same = f'import sys; sys.exit(sys.version_info[:2] != {OLDEST!r})'
        if run([interpreter, '-c', same], cwd=temporary, environment=isolated()):
            print(f'{found} is not Python {version}')
            return 1
        install = [interpreter, '-m', 'pip', 'install', '-r', ROOT / 'requirements.lock']
        if run(install, cwd=temporary, environment=isolated()):
            return 1
        everyday = ['-m', 'not deep', f'--ignore={CATALOGUE_TEST}']
        options = ['-q', '-p', 'no:cacheprovider', '-n', 'auto', '--maxfail=1', *everyday]
        return run(
            [interpreter, '-B', '-m', 'pytest', *options],
            environment={**isolated(), 'PYTHONPATH': str(ROOT), 'NAPKIN_STORE': 'off'},
        )


def stored_runs():
    """The number of runs in the run store, or None when it is off."""
    from napkin import store

    directory = store.default_directory()
    if directory is None or not directory.is_dir():
        return None if directory is None else 0
    return sum(1 for _ in directory.glob('??/*.run'))


def positive_integer(text):
    """A positive worker count at the CLI boundary."""
    try:
        value = int(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError('must be a positive integer') from exc
    if value < 1:
        raise argparse.ArgumentTypeError('must be a positive integer')
    return value


def worker_count(text):
    try:
        value = int(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError('must be a nonnegative integer') from exc
    if value < 0:
        raise argparse.ArgumentTypeError('must be a nonnegative integer')
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        '--scenario', action='append', metavar='ID', help='Check this scenario (repeatable), not the changes'
    )
    parser.add_argument('--all', action='store_true', help='Check everything, whatever the changes')
    parser.add_argument('--deep', action='store_true', help='Also run the deep tests (pytest -m deep)')
    parser.add_argument(
        '--tests',
        action='append',
        metavar='PATH',
        help='Run only these pytest paths or node IDs (repeatable)',
    )
    parser.add_argument(
        '--test-jobs',
        type=worker_count,
        metavar='N',
        help='Pytest workers; 0 runs in one process (default for focused checks)',
    )
    parser.add_argument(
        '--skip-summaries',
        action='store_true',
        help='Reuse existing summaries without comparing a fresh render',
    )
    parser.add_argument(
        '--spreads',
        action='store_true',
        help='Also run the current declared spreads at their authored sample counts. A release does this.',
    )
    parser.add_argument(
        '--plan', action='store_true', help='Show the scope and stages without running checks'
    )
    parser.add_argument(
        '--release',
        action='store_true',
        help='The check of a release: notes, --deep, an empty store, the oldest Python, the wheel',
    )
    parser.add_argument(
        '--oldest-python',
        metavar='PATH',
        help=f'With --release: the interpreter of Python {".".join(map(str, OLDEST))} (default: from the PATH)',
    )
    parser.add_argument(
        '--publish-jobs',
        type=positive_integer,
        default=None,
        metavar='N',
        help='Publication workers (default: 1 for selected scenarios, 4 for the full catalogue)',
    )
    parser.add_argument(
        '--touched',
        action='store_true',
        help='Lint the changed files, run the smoke tests and the tests that guard the changed modules',
    )
    parser.add_argument(
        '--base',
        metavar='REV',
        help=f'With --touched: the changes since the merge base of HEAD with REV (default {TOUCHED_BASE})',
    )
    # The stage "Stored runs" of a deep check runs this in a process of its own (`verify_store`).
    parser.add_argument('--verify-store', type=positive_integer, metavar='N', help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.verify_store:
        from napkin import store

        if store.default_directory() is None:
            parser.error('the store is off (NAPKIN_STORE=off)')
        return stored_runs_again(args.verify_store)
    if args.base and not args.touched:
        parser.error('--base needs --touched')
    if args.oldest_python and not args.release:
        parser.error('--oldest-python needs --release')
    if args.touched:
        if args.all or args.scenario or args.tests or args.release or args.deep:
            parser.error(
                '--touched selects its own tests: do not combine it with --all, --scenario, --tests, '
                '--deep or --release'
            )
        return touched_check(parser, args.base or TOUCHED_BASE, args.test_jobs, args.plan)
    if args.all and (args.scenario or args.tests):
        parser.error('--all cannot be combined with --scenario or --tests')
    for test_path in args.tests or ():
        source = test_path.split('::', 1)[0]
        if not source or source.startswith('-') or not (ROOT / source).exists():
            parser.error(f'--tests must name an existing path or node ID: {test_path!r}')
    if args.release and (args.scenario or args.all or args.tests or args.skip_summaries):
        parser.error('a release checks everything; do not restrict tests, scenarios or summaries')
    if args.release:
        scope, reason = (
            None,
            'the current release checks tests, publications, declared spreads, notes and wheel',
        )
    elif args.all:
        scope, reason = None, '--all'
    elif args.scenario:
        # An owner covers the scenarios that read its folder: a scenario covers itself, and the folder of
        # a family's modules the scenarios of the family (`catalogue.covered`).
        readers = readers_of()
        unknown = sorted(set(args.scenario) - set(readers))
        if unknown:
            parser.error(f'no scenario folder for {", ".join(unknown)}')
        scope, reason = catalogue.covered(args.scenario, readers), 'named with --scenario'
    elif args.tests:
        scope, reason = None, 'explicit test paths only'
    else:
        changed = changed_files()
        readers = readers_of()
        scope, reason = (
            (None, 'git cannot list the changes')
            if changed is None
            else scope_of(changed, tuple(readers), readers)
        )
        if scope is None:
            parser.error(
                f'{reason}; choose --tests PATH, --scenario ID, or --all explicitly (use --plan to inspect the stages)'
            )
    scope_label = (
        ('explicit test paths' if args.tests else 'everything')
        if scope is None
        else ', '.join(scope) or 'no scenario'
    )
    print(f'Scope: {scope_label} ({reason})')
    paths_only = bool(args.tests and not args.all and not args.release)
    deep = args.deep or args.release
    publish_jobs = args.publish_jobs if args.publish_jobs is not None else (4 if scope is None else 1)
    with_summaries = not args.skip_summaries and not paths_only and scope != ()
    test_options = {'paths': tuple(args.tests or ()), 'jobs': args.test_jobs}
    steps = [
        *([('Release notes', release_notes)] if args.release else []),
        ('Lint', lint),
        *(
            [
                (
                    'Python tests (including deep)' if deep else 'Python tests',
                    lambda: tests('' if deep else 'not deep', scope, **test_options),
                )
            ]
            if scope != () or args.tests
            else []
        ),
        *(
            [(f'Python tests on Python {".".join(map(str, OLDEST))}', lambda: oldest(args.oldest_python))]
            if args.release
            else []
        ),
        *([('Evidence', lambda: evidence(scope))] if not paths_only and scope != () else []),
        *([('Stored runs', verify_store)] if deep and scope is None and not paths_only else []),
        *(
            [
                (
                    'Committed summaries',
                    lambda: summaries(scope, publish_jobs, spreads=args.spreads or args.release),
                )
            ]
            if with_summaries
            else []
        ),
        *([('Wheel', wheel)] if args.release else []),
    ]
    print('Stages: ' + ', '.join(label for label, _ in steps))
    if args.tests:
        print('Test paths: ' + ', '.join(args.tests))
    elif scope:
        print(
            'Tests: owned scenario/family tests and marked scenario contracts; unrelated central tests excluded'
        )
    print(
        'Pytest workers: '
        + str(
            args.test_jobs
            if args.test_jobs is not None
            else (0 if scope is not None or args.tests else 'auto')
        )
    )
    if not with_summaries:
        print('Summary comparison: not selected')
    if args.plan:
        return 0
    return execute(steps, release=args.release)


def execute(steps, release=False):
    """Run the stages `steps`, a list of (label, function), in order, and stop at the first that
    fails: 0 when all pass, else 1. A release uses an empty run store."""
    with tempfile.TemporaryDirectory(prefix='napkin-release-store-') as empty:
        if release:
            # A release never depends on stored runs: every run is simulated afresh.
            os.environ['NAPKIN_STORE'] = empty
        before = stored_runs()
        started = time.monotonic()
        for label, step in steps:
            print(f'[check {time.monotonic() - started:6.1f}s] {label}', flush=True)
            if step():
                print(f'[check {time.monotonic() - started:6.1f}s] {label}: FAILED')
                return 1
        after = stored_runs()
    print(f'[check {time.monotonic() - started:6.1f}s] All checks passed')
    if before is not None and after is not None:
        print(f'The check simulated {max(0, after - before)} runs; the run store holds {after}.')
    return 0


def touched_check(parser, base, jobs, plan):
    """The touched tier (--touched): print its selection (`touched`) for the changes since the merge
    base of HEAD with `base`, then run it unless `plan`."""
    changed = changed_files(base)
    if changed is None:
        parser.error(f'git cannot list the changes since the merge base of HEAD with {base}')
    selected = touched(changed)
    jobs = TOUCHED_JOBS if jobs is None else jobs
    stages = [
        ('Lint of the changed files', 'lint', lambda: lint(selected['lint'])),
        ('Smoke tests', 'smoke', lambda: tests('smoke', paths=selected['smoke'], jobs=jobs)),
        # The smoke stage already ran the smoke tests.
        (
            'Guarding tests',
            'tests',
            lambda: tests('not deep and not smoke', paths=selected['tests'], jobs=jobs),
        ),
    ]
    steps = [(label, step) for label, key, step in stages if selected[key]]
    count = len(changed)
    print(
        f'Scope: {count} changed {"file" if count == 1 else "files"} (since the merge base of HEAD with {base})'
    )
    for label, key in (
        ('Guarded modules', 'guarded'),
        ('Not guarded (no pattern in tools/guards.py; check their tests with --tests PATH)', 'unguarded'),
        ('Changed tests (not run for themselves; check them with --tests PATH)', 'changed_tests'),
        ('Lint', 'lint'),
        ('Smoke test files (pytest -m smoke)', 'smoke'),
        ('Guarding tests', 'tests'),
    ):
        print(f'{label}: {len(selected[key]) or "none"}')
        for path in selected[key]:
            print(f'  {path}')
    print('Stages: ' + ', '.join(label for label, _ in steps))
    print(f'Pytest workers: {jobs}')
    if plan:
        return 0
    return execute(steps)


if __name__ == '__main__':
    raise SystemExit(main())
