"""The run store (`napkin/store.py`): a stored record is the fresh record, bit for bit; the key covers
what a run computes from and its request; a different request has its own entry; a failure is stored; a run with
edits is stored under its log, which its key digests with the code that plays it; a process waits
for a run that another holds; writes are atomic; the size limit removes the least recently used
files, and then each lock file that has no entry and that no process holds; the key names the
version of each library that a run imports; and a run calls only code of the files that its key
digests, the one digest of the engine (`napkin/engine/digest.py`) that a checkpoint names too. The
tests see what the store did on disk: a run that it holds reads its entry, and a run that it does not
hold writes one (`tests.store_entries.on_disk`). The values are worked by hand:
the tank fills at its median rate, 2 L/h, so it holds 2 L for each hour; the dispatch of change 15
(`examples.pump_dispatch`) waits once unattended, and sends its one spare when its order is edited
to SEND."""

from __future__ import annotations

import ast
import fcntl
import multiprocessing
import os
import sys
import textwrap
import threading
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from importlib.metadata import version
from pathlib import Path

import pytest

from napkin import store
from napkin.engine import digest, read
from napkin.engine.digest import engine_digest
from napkin.engine.timeline import run as fresh
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint, CheckpointError
from napkin.program.config import SAMPLED, Configuration, Request
from napkin.program.record import Entry, Key, Manifest, Record, Unavailable
from napkin.session import Session, play
from tests.program.examples import DISPATCH, DISPATCH_SWITCH, EXAMPLES, UNITS, pump_dispatch
from tests.store_entries import LONG_AGO, on_disk

TANK = textwrap.dedent("""\
    scenario "Tank"
        horizon 4 h
    tank:
        input rate: L/h = uniform(1 L/h, 3 L/h).draw()  @measured
            "Inflow"
        water: L = 0 L in [0 L,]
            "Water in the tank"
        level = formula(this.water / 8 L)
        flow fill: SOURCE -> this.water
            request = this.rate
    record measured: source "A gauge reading."
    """)
WATER, LEVEL = Key('tank', ('water',)), Key('tank', ('level',))


def tank(text=TANK):
    return compile_text(text, UNITS)


def water(record, model, times):
    return read(record, model.program, ['tank.water'], times)[0].values


def sampled(model, seed):
    return replace(model.configuration, mode=SAMPLED, seed=seed)


ONE_HOUR = Configuration(Request(1))
# What one run does to the entries of the store (`tests.store_entries.on_disk`): a run that the store
# holds reads its entry, and a run that it does not hold writes one.
READ, WROTE = {'read': 1, 'written': 0}, {'read': 0, 'written': 1}


def dispatch_log(order='SEND'):
    """The dispatch and the log of a session stopped before its switch, its order edited to `order`."""
    program = pump_dispatch()
    session = Session(program, ONE_HOUR, [Breakpoint(DISPATCH_SWITCH, DISPATCH)])
    session.advance()
    session.edit(f'{DISPATCH}.order', order)
    return program, session.log


def sent(record, program):
    return read(record, program, ['sent'], [1])[0].values[0]


def test_a_stored_record_is_the_fresh_record_bit_for_bit(tmp_path):
    model = tank()
    alone = fresh(model.program, model.configuration)
    with store.use(tmp_path):
        cold, first = on_disk(tmp_path, lambda: store.run(model.program, model.configuration))
        warm, second = on_disk(tmp_path, lambda: store.run(model.program, model.configuration))
    assert first == WROTE and second == READ
    assert store.fingerprint(warm) == store.fingerprint(cold) == store.fingerprint(alone)
    assert warm == alone and water(warm, model, [4]) == pytest.approx((8,))


def test_a_label_edit_reuses_a_stored_run(tmp_path):
    """A label is no part of the program: the edited model's run is the stored one."""
    model = tank()
    edited = tank(TANK.replace('"Water in the tank"', '"Water held in the tank"'))
    assert edited.declared != model.declared and edited.program == model.program
    with store.use(tmp_path):
        store.run(model.program, model.configuration)
        again, used = on_disk(tmp_path, lambda: store.run(edited.program, edited.configuration))
    assert used == READ and water(again, edited, [2]) == pytest.approx((4,))


def test_only_the_same_request_hits_with_its_requested_manifest_order(tmp_path):
    model = tank()

    def ask(*keys, horizon=4, pieces=200, everything=False):
        return Configuration(Request(horizon, everything=everything, keys=keys, pieces=pieces))

    requests = (
        ask(WATER, LEVEL),
        ask(WATER),
        ask(WATER, LEVEL, horizon=3),
        ask(WATER, LEVEL, pieces=1),
        ask(WATER, LEVEL, everything=True),
        ask(WATER, WATER, LEVEL),
    )
    with store.use(tmp_path):
        for cfg in requests:
            expected = fresh(model.program, cfg)
            for hit in (False, True):
                found, used = on_disk(tmp_path, lambda cfg=cfg: store.run(model.program, cfg))
                assert used == {'read': int(hit), 'written': int(not hit)}, cfg.request
                assert store.fingerprint(found) == store.fingerprint(expected)
        reversed_ = ask(LEVEL, WATER)
        found, used = on_disk(tmp_path, lambda: store.run(model.program, reversed_))
    assert used == READ
    assert found.manifest.keys == (LEVEL, WATER)
    assert store.fingerprint(found) == store.fingerprint(fresh(model.program, reversed_))


def test_another_seed_runs_again(tmp_path):
    model = tank()
    with store.use(tmp_path):
        first = store.run(model.program, sampled(model, 1))
        other, used = on_disk(tmp_path, lambda: store.run(model.program, sampled(model, 2)))
        _, again = on_disk(tmp_path, lambda: store.run(model.program, sampled(model, 1)))
    assert used == WROTE and again == READ
    # Two seeds draw two rates; each run holds its own rate times 4 h.
    rates = [record.entries('draw')[0].detail('value') for record in (first, other)]
    assert rates[0] != rates[1]
    assert [water(record, model, [4])[0] for record in (first, other)] == pytest.approx(
        [4 * r for r in rates]
    )


def test_a_window_that_the_stored_run_lacks_runs_again(tmp_path):
    """The 4 h full record, the 6 h record, and the 4 h water-only record have their own entries."""
    model = tank()
    to_six = replace(model.configuration, request=Request(6))
    to_four = replace(model.configuration, request=Request(4, everything=False, keys=(WATER,)))
    with store.use(tmp_path):
        store.run(model.program, model.configuration)
        longer, used = on_disk(tmp_path, lambda: store.run(model.program, to_six))
        shorter, again = on_disk(tmp_path, lambda: store.run(model.program, to_four))
        whole, alone = on_disk(tmp_path, lambda: store.run(model.program, model.configuration))
    assert used == again == WROTE
    assert alone == READ
    assert water(longer, model, [6]) == pytest.approx((12,))
    assert shorter == fresh(model.program, to_four) and water(shorter, model, [4]) == pytest.approx((8,))
    assert whole == fresh(model.program, model.configuration)
    # The 4 h record ends before 5 h.
    assert water(shorter, model, [5]) == (
        Unavailable('the record holds no value at 5 h: it reaches to its horizon, 4 h'),
    )


def test_each_selected_value_and_the_full_record_have_their_own_entries(tmp_path):
    model = tank()

    def asking(*keys):
        return replace(model.configuration, request=Request(4, everything=False, keys=keys))

    with store.use(tmp_path):
        store.run(model.program, asking(WATER))
        level, used = on_disk(tmp_path, lambda: store.run(model.program, asking(LEVEL)))
        _, again = on_disk(tmp_path, lambda: store.run(model.program, asking(WATER)))
        _, whole = on_disk(tmp_path, lambda: store.run(model.program, model.configuration))
    assert used == WROTE and again == READ
    assert whole == WROTE  # every value is more than the two
    assert level.manifest == Manifest(4, everything=False, keys=(LEVEL,), check_times=(0, 4))
    assert read(level, model.program, ['tank.level'], [4])[0].values == pytest.approx((1,))
    (unheld,) = water(level, model, [4])
    assert unheld == Unavailable(
        'the record holds no value of tank.water: the request of its run names other values'
    )


def test_a_shorter_request_runs_to_its_own_horizon(tmp_path):
    """An event at 3 h adds 5 L: a request to 2 h gets no entry of it, and its values are those of a
    run to 2 h."""
    model = tank(
        TANK.replace(
            '    flow fill:',
            '    top_up = event():\n        after 3 h:\n            this.water += 5 L\n    flow fill:',
        )
        + 'tank.top_up.start()\n'
    )
    to_two = replace(model.configuration, request=Request(2))
    with store.use(tmp_path):
        stored = store.run(model.program, model.configuration)
        shorter = store.run(model.program, to_two)
    alone = fresh(model.program, to_two)
    assert water(stored, model, [4]) == pytest.approx((13,))
    assert [entry.t for entry in stored.entries('commit')] == [3] and shorter.entries('commit') == ()
    assert shorter.manifest == alone.manifest == Manifest(2, check_times=(0, 2))
    assert water(shorter, model, [0, 1, 2]) == pytest.approx(water(alone, model, [0, 1, 2]), rel=1e-12)


def test_a_failure_is_stored(tmp_path):
    """The median rate, 2 L/h, breaks the assertion at the start: the stored run fails the same way."""
    failing = tank(TANK + 'assert tank.rate <= 1.5 L/h\n')
    with store.use(tmp_path):
        failed, first = on_disk(tmp_path, lambda: store.run(failing.program, failing.configuration))
        again, second = on_disk(tmp_path, lambda: store.run(failing.program, failing.configuration))
    assert failed.failure is not None and failed.failure.t == 0
    assert first == WROTE and second == READ and again == failed


def test_a_run_with_edits_is_stored_under_its_log_and_a_log_without_edits_is_the_plain_run(tmp_path):
    """Edited to SEND, the dispatch sends one pump; unattended it sends none. The run of the log is
    the session's run, bit for bit, and its entry keeps the log."""
    program, log = dispatch_log()
    with store.use(tmp_path):
        edited, first = on_disk(tmp_path, lambda: store.run(program, ONE_HOUR, log))
        again, second = on_disk(tmp_path, lambda: store.run(program, ONE_HOUR, log))
        plain, third = on_disk(tmp_path, lambda: store.run(program, ONE_HOUR))
        untouched, fourth = on_disk(tmp_path, lambda: store.run(program, ONE_HOUR, replace(log, edits=())))
    assert first == third == WROTE and second == fourth == READ
    assert (
        store.fingerprint(again)
        == store.fingerprint(edited)
        == store.fingerprint(play(program, ONE_HOUR, log))
    )
    assert (sent(edited, program), sent(plain, program)) == (1, 0) and untouched == plain
    entry = store._stored(tmp_path, store.key(program, ONE_HOUR, log))
    assert entry['log'] == log and entry['engine'] == engine_digest()
    assert store._stored(tmp_path, store.key(program, ONE_HOUR))['log'] is None


def test_the_key_of_a_log_covers_its_breakpoints_its_edits_and_the_code_that_plays_it(monkeypatch):
    """The digest of the engine covers the session's code, which plays a log. Replay validates every
    expected stop, so the key includes these as well as breakpoints and edits."""
    program, log = dispatch_log()
    base = store.key(program, ONE_HOUR, log)
    assert store.key(program, ONE_HOUR, replace(log, stops=())) != base
    changed = [
        store.key(program, ONE_HOUR, dispatch_log('WAIT')[1]),
        store.key(program, ONE_HOUR, replace(log, breakpoints=(Breakpoint(DISPATCH_SWITCH),))),
        store.key(program, Configuration(Request(1), mode=SAMPLED, seed=3), log),
        store.key(program, ONE_HOUR),
    ]
    monkeypatch.setattr(store, 'engine_digest', lambda: '0' * 64)
    changed.append(store.key(program, ONE_HOUR, log))
    assert len({base, *changed}) == 1 + len(changed)
    assert digest.PACKAGE / 'session.py' in digest.files()


def test_a_log_that_does_not_play_again_stores_nothing(tmp_path):
    program, log = dispatch_log()
    moved = replace(log, stops=(replace(log.stops[0], t=0.5),))
    with store.use(tmp_path), pytest.raises(CheckpointError, match='does not play again'):
        store.run(program, ONE_HOUR, moved)
    assert not list(tmp_path.glob('??/*.run'))


def test_verify_plays_a_stored_log_again(tmp_path, capsys):
    program, log = dispatch_log()
    with store.use(tmp_path):
        store.run(program, ONE_HOUR, log)
    assert store.verify(tmp_path, 1) == []
    (path,) = tmp_path.glob('??/*.run')
    entry = store._read(path)
    entry['log'] = dispatch_log('WAIT')[1]
    store._write(path, entry)
    assert store.verify(tmp_path, 1) == [path]
    assert '1 stored runs run again, 1 differ' in capsys.readouterr().out


def test_what_a_run_computes_from_is_in_its_key_and_no_label_is(monkeypatch):
    model = tank()
    base = store.key(model.program, model.configuration)
    labelled = tank(TANK.replace('"Inflow"', '"The inflow"'))
    assert store.key(labelled.program, labelled.configuration) == base
    changed = [
        store.key(tank(TANK.replace('3 L/h).draw()', '4 L/h).draw()')).program, model.configuration),
        store.key(model.program, sampled(model, 0)),
    ]
    monkeypatch.setattr(store, 'engine_digest', lambda: '0' * 64)
    changed.append(store.key(model.program, model.configuration))
    monkeypatch.undo()
    monkeypatch.setattr(store, '_ENVIRONMENT_BYTES', b'another computer')
    changed.append(store.key(model.program, model.configuration))
    assert len({base, *changed}) == 1 + len(changed)


def test_a_process_waits_for_a_run_that_another_holds_and_reads_it(tmp_path):
    """Another process holds the key's lock and stores the run meanwhile: this one waits, then reads it."""
    model = tank()
    run_key = store.key(model.program, model.configuration)
    found = []

    def ask():
        found.append(store.run(model.program, model.configuration))

    with store.use(tmp_path):
        record = fresh(model.program, model.configuration)
        with store._locked(tmp_path, run_key):
            waiting = threading.Thread(target=ask)
            waiting.start()
            waiting.join(0.3)
            assert waiting.is_alive()
            store._save(tmp_path, run_key, model.program, model.configuration, record)
            entry = store._entry(tmp_path, run_key)
            saved = entry.stat().st_ino
            os.utime(entry, (LONG_AGO, LONG_AGO))
        waiting.join()
    # It read the entry that the other process saved, which it marked as used, and wrote none.
    assert found == [record] and entry.stat().st_ino == saved and entry.stat().st_mtime != LONG_AGO


def test_a_write_is_atomic_and_a_damaged_entry_runs_again(tmp_path):
    model = tank()
    with store.use(tmp_path):
        store.run(model.program, model.configuration)
        (entry,) = tmp_path.glob('??/*.run')
        assert not list(tmp_path.rglob('*.tmp'))
        entry.write_bytes(entry.read_bytes()[:40])
        _, used = on_disk(tmp_path, lambda: store.run(model.program, model.configuration))
        _, again = on_disk(tmp_path, lambda: store.run(model.program, model.configuration))
    assert used == WROTE and again == READ


def test_the_size_limit_removes_the_least_recently_used_files(tmp_path, monkeypatch):
    """Two entries and their program, the first used least recently; a limit that a third entry passes
    and that leaves room for the rest once the first is gone."""
    model = tank()
    with store.use(tmp_path):
        for seed in (0, 1):
            store.run(model.program, sampled(model, seed))
    first, second = sorted(tmp_path.glob('??/*.run'), key=lambda path: path.stat().st_mtime_ns)
    (program,) = tmp_path.glob('programs/*.program')
    for age, path in enumerate((first, second, program)):
        os.utime(path, (1_000_000 + age, 1_000_000 + age))
    sizes = [path.stat().st_size for path in (first, second, program)]
    monkeypatch.setenv('NAPKIN_STORE_LIMIT', str(1.02 * sum(sizes) / 0.9 / 1e9))
    with store.use(tmp_path):
        store.run(model.program, sampled(model, 2))
    remaining = set(tmp_path.glob('??/*.run'))
    assert len(remaining) == 2 and first not in remaining and second in remaining and program.is_file()


def held(path):
    """Whether a process holds the lock file at `path`."""
    try:
        handle = os.open(path, os.O_RDWR)
    except FileNotFoundError:
        return False
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    finally:
        os.close(handle)
    return False


def test_the_size_limit_removes_the_lock_file_of_each_entry_that_goes_and_of_no_entry(tmp_path, monkeypatch):
    """The sweep of the size limit removes the least recently used entry with its lock file, and the
    lock file of a run that stored nothing (a log that does not play again takes its lock, then
    raises). A lock file that a process holds stays: the run that it guards is not done."""
    model = tank()
    program, log = dispatch_log()
    moved = replace(log, stops=(replace(log.stops[0], t=0.5),))
    with store.use(tmp_path):
        for seed in (0, 1):
            store.run(model.program, sampled(model, seed))
        with pytest.raises(CheckpointError):
            store.run(program, ONE_HOUR, moved)
    first, second = sorted(tmp_path.glob('??/*.run'), key=lambda path: path.stat().st_mtime_ns)
    (kept,) = tmp_path.glob('programs/*.program')
    for age, path in enumerate((first, second, kept)):
        os.utime(path, (LONG_AGO + age, LONG_AGO + age))
    sizes = [path.stat().st_size for path in (first, second, kept)]
    monkeypatch.setenv('NAPKIN_STORE_LIMIT', str(1.02 * sum(sizes) / 0.9 / 1e9))
    locks = tmp_path / 'locks'
    failed = store.key(program, ONE_HOUR, moved)
    assert {path.stem for path in locks.glob('*.lock')} == {first.stem, second.stem, failed}
    with store.use(tmp_path), store._locked(tmp_path, 'f' * 64):
        store.run(model.program, sampled(model, 2))
        assert held(locks / f'{"f" * 64}.lock')
    third = store.key(model.program, sampled(model, 2))
    assert {path.stem for path in tmp_path.glob('??/*.run')} == {second.stem, third}
    assert {path.stem for path in locks.glob('*.lock')} == {second.stem, third, 'f' * 64}


def test_a_process_that_waited_on_a_lock_file_that_is_gone_takes_the_file_at_its_path(tmp_path):
    """The sweep removes a lock file that no process holds, and a process can wait on that file while
    the sweep removes it. When that process gets the lock, it holds a file that no other process can
    find. So it takes the lock of the file at the path again, and a process that comes later waits
    for it. Here the holder removes the file before it lets it go, which leaves the waiting process
    in the same state."""
    run_key = 'a' * 64
    path = store._lock_file(tmp_path, run_key)
    inside = []

    def wait():
        with store._locked(tmp_path, run_key):
            inside.append(held(path))

    with store._locked(tmp_path, run_key):
        waiting = threading.Thread(target=wait)
        waiting.start()
        waiting.join(0.3)
        assert waiting.is_alive()
        path.unlink()
    waiting.join()
    assert inside == [True]


def test_the_key_names_the_version_of_each_library_that_the_code_of_a_run_imports():
    """The files of the digest of the engine import numpy, scipy, `highspy` (HiGHS) and `qdldl` (the
    LDL' factorization of `engine/solve/distance.py`), and no other library. The environment of the
    key names the installed version of each, so another version of one of them is another key."""
    imported = set()
    for path in digest.files():
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            if isinstance(node, ast.Import):
                imported.update(alias.name.partition('.')[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                imported.add(node.module.partition('.')[0])
    libraries = sorted(imported - set(sys.stdlib_module_names) - {'napkin'})
    assert libraries == list(store.LIBRARIES) == ['highspy', 'numpy', 'qdldl', 'scipy']
    assert {name: store.ENVIRONMENT[name] for name in libraries} == {
        name: version(name) for name in libraries
    }
    assert repr(sorted(store.ENVIRONMENT.items())).encode() == store._ENVIRONMENT_BYTES


def test_verify_runs_stored_runs_again_and_finds_one_that_differs(tmp_path, capsys):
    model = tank()
    with store.use(tmp_path):
        for seed in (1, 2):
            store.run(model.program, sampled(model, seed))
    assert store.verify(tmp_path, 2) == []
    path = sorted(tmp_path.glob('??/*.run'))[0]
    entry = store._read(path)
    entry['record'] = replace(entry['record'], trace=())
    store._write(path, entry)
    assert store.verify(tmp_path, 2) == [path]
    assert '2 stored runs run again, 1 differ' in capsys.readouterr().out


def test_the_processes_of_a_pool_use_the_store_of_their_parent(tmp_path):
    with store.use(tmp_path):
        options = store.pool_options()
    with ProcessPoolExecutor(1, mp_context=multiprocessing.get_context('spawn'), **options) as pool:
        assert pool.submit(store.current).result() == tmp_path


def test_a_run_calls_only_code_of_the_files_that_its_key_digests():
    """Each package function that a run calls is defined in a file that the digest of the engine
    covers, so a change to any code that a run runs changes every key. The worked examples of the spec
    run every construct that the engine runs."""
    examples = [make() for make in EXAMPLES.values()]
    called = set()

    def profile(frame, event, argument):
        if event == 'call':
            called.add(frame.f_code.co_filename)

    sys.setprofile(profile)
    try:
        for example in examples:
            fresh(example.program, example.configuration)
    finally:
        sys.setprofile(None)
    files = {Path(name).resolve() for name in called}
    package = {path for path in files if path.is_relative_to(store.PACKAGE)}
    covered = set(digest.files())
    assert package and package <= covered, sorted(package - covered)


def test_the_run_of_a_log_calls_only_code_of_the_files_that_its_key_digests():
    """A log played through the session and the engine's checkpoints runs code of the files that the
    digest of the engine covers only."""
    program, log = dispatch_log()
    called = set()

    def profile(frame, event, argument):
        if event == 'call':
            called.add(frame.f_code.co_filename)

    sys.setprofile(profile)
    try:
        play(program, ONE_HOUR, log)
    finally:
        sys.setprofile(None)
    files = {Path(name).resolve() for name in called}
    package = {path for path in files if path.is_relative_to(store.PACKAGE)}
    covered = set(digest.files())
    assert package and package <= covered, sorted(package - covered)


def test_the_digest_of_the_engine_covers_its_three_folders_and_four_files():
    """One digest (`napkin/engine/digest.py`): each `*.py` file of `engine/`, `program/` and `core/`,
    and `__init__.py`, `distributions.py`, `expressions.py` and `session.py`; no file of the compiler,
    of the commands or of the store."""
    names = [path.relative_to(digest.PACKAGE).as_posix() for path in digest.files()]
    folders = sorted(
        path.relative_to(digest.PACKAGE).as_posix()
        for folder in ('engine', 'program', 'core')
        for path in (digest.PACKAGE / folder).rglob('*.py')
    )
    top = ['__init__.py', 'distributions.py', 'expressions.py', 'session.py']
    assert names == sorted([*folders, *top])
    assert 'engine/timeline/plan.py' in names and 'program/record.py' in names and 'core/units.py' in names
    assert not [name for name in names if name.startswith(('model/', 'commands/'))]
    assert 'store.py' not in names


def test_a_byte_or_a_name_of_a_file_changes_the_digest(tmp_path):
    (tmp_path / 'a.py').write_bytes(b'x = 1\n')
    (tmp_path / 'b.py').write_bytes(b'y = 2\n')
    files = [tmp_path / 'b.py', tmp_path / 'a.py']
    base = digest.digest_of(files, tmp_path)
    assert len(base) == 64 and digest.digest_of(list(reversed(files)), tmp_path) == base
    (tmp_path / 'b.py').write_bytes(b'y = 3\n')
    edited = digest.digest_of(files, tmp_path)
    (tmp_path / 'b.py').rename(tmp_path / 'c.py')
    renamed = digest.digest_of([tmp_path / 'a.py', tmp_path / 'c.py'], tmp_path)
    assert len({base, edited, renamed}) == 3


def test_a_checkpoint_and_a_stored_run_name_the_one_digest_of_the_engine(tmp_path):
    """The checkpoint of a stop names the digest that the store keys its runs by."""
    program, log = dispatch_log()
    session = Session(program, ONE_HOUR, [Breakpoint(DISPATCH_SWITCH, DISPATCH)])
    checkpoint = session.advance()
    with store.use(tmp_path):
        store.run(program, ONE_HOUR, log)
    entry = store._stored(tmp_path, store.key(program, ONE_HOUR, log))
    assert (
        checkpoint.engine
        == entry['engine']
        == engine_digest()
        == digest.digest_of(digest.files(), digest.PACKAGE)
    )


def test_the_store_folder_follows_its_settings(monkeypatch, tmp_path):
    """`NAPKIN_STORE` turns the store off or names its folder. Without it, a checkout keeps its runs in
    `.cache/runs`, and an installed package under the user's cache folder (`XDG_CACHE_HOME`)."""
    monkeypatch.setenv('NAPKIN_STORE', 'off')
    assert store.default_directory() is None
    monkeypatch.setenv('NAPKIN_STORE', str(tmp_path / 'elsewhere'))
    assert store.default_directory() == tmp_path / 'elsewhere'
    monkeypatch.delenv('NAPKIN_STORE')
    assert store.default_directory() == store.source_checkout() / '.cache' / 'runs'
    assert store.source_checkout() == store.PACKAGE.parent
    monkeypatch.setattr(store, 'source_checkout', lambda: None)
    monkeypatch.setenv('XDG_CACHE_HOME', str(tmp_path / 'cache'))
    assert store.default_directory() == tmp_path / 'cache' / 'napkin' / 'runs'


def test_a_fingerprint_reads_a_record_and_nothing_else():
    record = Record(Manifest(1), (), (Entry(0.5, 1, 'fire', 'tank.when[0]', 'tank'),))
    assert store.fingerprint(record) == store.fingerprint(replace(record))
    assert store.fingerprint(record) != store.fingerprint(replace(record, trace=()))
    with pytest.raises(TypeError):
        store.fingerprint(object())


# ---- the budget of pieces (the re-audit's row 18) ------------------------------------------------


def test_a_new_budget_runs_once_and_keeps_its_stop(tmp_path):
    model = tank()
    small = replace(model.configuration, request=Request(4, pieces=2))
    with store.use(tmp_path):
        store.run(model.program, model.configuration)
        stopped, first = on_disk(tmp_path, lambda: store.run(model.program, small))
        again, second = on_disk(tmp_path, lambda: store.run(model.program, small))
    assert first == WROTE and second == READ
    assert stopped == again == fresh(model.program, small)
    assert stopped.failure.detail('budget') == 2


def test_cached_replay_validates_breakpoint_time(tmp_path):
    from napkin.program.config import InputValue, Quantity

    model = compile_text(
        """scenario "Replay"
    horizon 4 h
plant:
    input delay: h = 2 h
    count: h = 0 h
    tick = event():
        after this.delay:
            this.count = 1 h

plant.tick.start()
""",
        UNITS,
    )
    logs = []
    for delay in (2, 3):
        config = replace(model.configuration, inputs=(InputValue('plant', 'delay', Quantity(delay, 'h')),))
        session = Session(model.program, config, [Breakpoint('plant.tick.step[0]')])
        assert session.advance().stop.t == delay
        session.edit('plant.count', 2)
        logs.append(session.log)
    config = replace(model.configuration, inputs=(InputValue('plant', 'delay', Quantity(2, 'h')),))
    with store.use(tmp_path):
        with pytest.raises(CheckpointError, match=r'at 3 h.*at 2 h'):
            store.run(model.program, config, logs[1])
        assert store.run(model.program, config, logs[0]).failure is None
        with pytest.raises(CheckpointError, match=r'at 3 h.*at 2 h'):
            store.run(model.program, config, logs[1])
