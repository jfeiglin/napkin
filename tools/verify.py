"""Check that an engine change keeps the results of the runs: python -m tools.verify COMMAND.

- `capture OUT [--set quick|all|timing|repro] [--jobs N]`: run each case of the set with this checkout
  and write one file for each case to the folder OUT.
- `baseline COMMIT OUT [--set ...] [--jobs N]`: the same, with a clean worktree of COMMIT.
- `compare BASE OTHER [--exact]`: compare two captures, case by case.
- `changed BASE OTHER [--exact]`: list the cases whose result differs, one line for each with the first
  difference and its size, and count them by kind (`KINDS`). A commit that changes answers gives this
  list.
- `check BASE [--set ...] [--jobs N] [--exact]`: capture this checkout to a temporary folder, compare it
  with BASE, and then list the cases that changed, as `changed` does.
- `digest`: write one line of JSON with the digests that tell if a tier of tests must run again
  (`digests`).

The sets: `quick` (the examples, the fixtures, and each model of the catalogue to 24 h), `all` (each
model of the catalogue and each of its runs to its horizon, a selected record of each, and the
prototype), `timing` (the slow models), and `repro` (each model of `docs/audit/repro` with its default
run and horizon: a case that fails is a result too).

Compare captures of the same machine only: two platforms can differ in the last bits of their maths.

**A capture** of a case holds the run's record as JSON (`_view`), its time, and, for a case with
breakpoints, each checkpoint of the stops and the record of the run resumed from them, each stop
through the bytes of its file, as another process would. It keeps each checkpoint as the process that
loads its file sees it: the first line of the file, then the checkpoint as JSON, with the program by
its digest and the saved state as text (`_checkpoint`). A checkpoint holds the hash of the engine's
code (`Checkpoint.engine`), which every edit of the engine changes: the capture checks that the hash is
the one of the code that made it, and keeps the checkpoint with that field blanked. A capture of this
version holds `capture: 2`. One of the first version, made before the checkpoint file of canonical
bytes, left out of its JSON the fields of a manifest or of a configuration that held their defaults;
read (`_load`), it holds them.

A capture also holds **the readings** of the record and of the resumed record: what `read` gives of each
value that the record lists (`commands.run.held`), at up to 64 of its check times and 65 even times. A
change of what a record stores (not of the values it gives) must keep them.

**The exact comparison** (`--exact`) wants the same bytes: each record, each checkpoint, each resumed
record, and the same readings. On a difference it shows the first history, trace entry or field that
differs.

**The numerical comparison** (the default) checks what a change within tolerance must keep:

- decisions: the trace entries that are decisions (`DECISIONS`), in order, with the same kind, part and
  owner, and times that agree within `MOVED`; the failure; the near-ties, which it lists;
- values: each history of the base at the start and the middle of each piece of either side, within
  `RELATIVE` times the largest of the history's scale and the two values, or within the engine's own
  absolute tolerance for the value (`ATOL_FACTOR` times its comparison scale in the record, or one unit),
  which a value that is only roundoff around zero needs. A time in the window of a jump that moved (the
  two times of the jump, padded by `crossing`) is not compared: the decision check already says where
  the jump went. A history that only the new record holds is a difference; one that only the base
  holds is a note, and the readings decide;
- readings: the same values read at the same times, each number within the same rule.

**The invariants.** A capture also holds the violations of the rules that each record must obey,
whatever the change (`invariants`): a list of texts, empty when each rule holds, None for a case that
fails and in a capture from before the rules. `compare`, `changed` and `check` give each violation of
the new capture as a difference, in both modes. The rules read the record with the public readers only
(`Record`, `Reader`, `declaration`). In the tolerances, `factor` is the comparison factor of the run
(`Numerics.comparison_factor` of `Manifest.numerics`, the larger of `rtol` and `atol_factor`), `atol` is the run's
`Numerics.atol_factor`, and the scale of a value is its declared scale (the record keeps it), else one
of its declared unit.

- **bounds**: a stored number stays in its constant range at the start and the end of each piece of its
  history and at each extreme of a curved piece, within the comparison band of the run,
  `factor * max(scale, |level|, |bound|)`. The rule does not read a bound that reads other values: the
  run sets it from their values when its value starts, and the record does not keep these apart.
- **conservation**: over each piece [a, b] of the history of a stock, the change of its level is the
  amount of its inflow minus the amount of its outflow (the integrals of the actual rates of its two
  endpoints), within
  `factor * max(scale, |level(a)|, |level(b)|, |in| + |out|) + atol * (scale_in + scale_out) * (b - a)`:
  the band of the run for the levels and the amounts, plus the tolerance to which a record fits a rate
  (`atol` times the scale of the rate) over the piece. The amounts are first the Gauss-Legendre sums
  of the rates that the reader gives (`_quadrature`). These sums are exact for a rate that is a sum of
  rates of the record when no piece of these starts in [a, b]. If the change is more than half the
  tolerance from them, the rule integrates the fit of each rate (`Reader.history`), exactly over each
  piece of the fit. The fit cuts at each piece of what the rate reads. Only this second check gives a
  violation. The rule does not read a stock when the record does not list each endpoint that the
  stock has (a selected record).
- **capacities**: the actual rate of a flow, of a leg or of an endpoint (the size of the signed rate of
  a route) is not more than its capacity, at the middle of each piece of the rate and of a held
  capacity, within `factor * max(|rate|, |capacity|, floor_rate, floor_capacity)`. A floor is the
  comparison scale of a value at that time (`Reader.comparison_floor`, change 29): its declared scale
  or one unit, or for a formula the largest contribution of the values that it reads. The rule does
  not read a piece that is shorter than twice the crossing tolerance of the run (`Numerics.crossing`):
  it reads no time near a moment at which the rate or a held capacity changes (`_times`).
- **requests**: the served fraction of a flow with legs is in [0, 1] within `factor * max(1, |f|)`, at
  the same times. The actual rate of a leg is its served fraction times its request (a formula), so no
  rule reads it against its request. The request of a directed flow, of a route and of an endpoint is
  soft: the actual rate can be more (the objective of a solver, an endpoint that pulls), so no rule
  reads it.

A violation is `RULE PATH at T h: what`, the first one of each value, for at most `KEPT` values of a
rule; one of a resumed record starts with `resumed`; `unreadable: ...` says that the rules cannot read
the record.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import gzip
import hashlib
import json
import math
import numbers
import os
import subprocess
import sys
import tempfile
import time
from bisect import bisect_right
from dataclasses import MISSING, dataclass, fields, is_dataclass, replace
from decimal import Decimal
from fractions import Fraction
from itertools import pairwise
from pathlib import Path

import numpy as np
from numpy.polynomial import chebyshev

ROOT = Path(__file__).resolve().parents[1]
DECISIONS = ('start', 'finish', 'commit', 'fire', 'move', 'failure', 'draw')
# The kinds of a difference (`compare_one`), in the order that `changed` counts them: a case that fails
# on one side only or with another error, a rule that the new record breaks, a decision of the trace
# (its order or its time, the failure, the stops), and a value (a history, a reading, another field).
KINDS = ('error', 'invariant', 'decision', 'value', 'missing')
MOVED = 1e-6  # h, plus 1e-9 of the time: two decision times that agree
RELATIVE = 1e-4
# The absolute tolerance factor of the default numerical settings (`Numerics().atol_factor`), which
# every case runs with (a record holds the settings of its run, `Manifest.numerics`): two values within
# it times the value's scale agree, whatever the history's own size.
ATOL_FACTOR = 1e-10
QUICK_HOURS = 24.0
QUICK_SHORTER = {'heat_wave_blackout': 2.0}  # its first hours are slow; 0b measures it alone
UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}


@dataclass(frozen=True)
class Case:
    name: str
    source: str  # a path of the checkout, or 'fixture:NAME'
    run: str | None = None
    hours: float | None = None  # a shorter horizon
    keys: tuple[str, ...] = ()  # a selected record of these paths
    pieces: int | None = None  # a budget of pieces
    breakpoints: tuple[str, ...] = ()
    numerics: tuple[tuple[str, float], ...] = ()  # other numerical settings (`--rtol`, `--atol-factor`)


# ---- the cases -------------------------------------------------------------------------------------

FIXTURES = {
    # Two rounds at one moment: the second clears what the first wrote (tests/engine/test_budget_rule.py).
    'two_rounds': """scenario "Two rounds at the same moment"
    horizon 2 h
box:
    x = 0
    reading = formula(2 * this.x)
    tick = event():
        after 1 h:
            this.x = 1
            this.clear_flag.start()
    clear_flag = event():
        after 0 h:
            this.x = 0
box.tick.start()
""",
    # A stock with a moment inside its step: the model of tests/engine/test_sparse_prefix.py, which
    # runs it on Sparse. Here it runs on the method that the plan chooses, Component since L3.
    'sparse_tank': """scenario "A moment inside a step"
    horizon 2 h
tank:
    water: L = 10 L
    flow fill: SOURCE -> this.water
        request = formula(1 L/h + t * 1 L/h/h)
    flow drain: this.water -> SINK
        request = formula(0.5 L/h + t * 0.25 L/h/h)
    tick = event():
        after 1 h:
            this.pause.start()
    pause = event():
        after 0 h
tank.tick.start()
""",
    # Pieces that a budget stops (tests/engine/test_budget_rule.py).
    'budget_tank': """scenario "A stock with unpublished incoming pieces"
    horizon 2 h
tank:
    water: L = 10 L
    flow fill: SOURCE -> this.water
        request = formula(1 L/h + t * 1 L/h/h)
    flow spare: SOURCE -> this.water
        request = 0.1 L/h
    flow drain: this.water -> SINK
        request = formula(0.5 L/h + t * 0.25 L/h/h)
clock:
    marker = 0
    tick = event():
        after 0.75 h:
            this.marker = 1
        after 0.25 h:
            this.marker = 2
clock.tick.start()
""",
    # A stock that a member reads after its producer retired (tests/engine/test_late_recording.py).
    'meter': """scenario "Meter filled before the first observation"
    horizon 1 h
yard:
    meter: L = 1 L
    pump = event():
        flow first: SOURCE -> this.meter
            request = formula(this.meter / (1 h))
        flow second: SOURCE -> this.meter
            request = formula(this.meter / (1 h))
        after 0.2 h
    prior = formula(this.meter * 3)
    worker = event():
        observation = formula(this.prior + 1 L)
        after 0.2 h
    total = formula(sum(this.worker.occurrences.observation))
    clock = event():
        after 0.3 h:
            this.worker.start()
    watch = event():
        after 0.3 h
yard.pump.start()
yard.clock.start()
yard.watch.start()
""",
}

FIXTURE_CASES = (
    Case('fixture:two_rounds', 'fixture:two_rounds', keys=('box.reading',), pieces=1),
    Case(
        'fixture:two_rounds@break',
        'fixture:two_rounds',
        keys=('box.reading',),
        pieces=1,
        breakpoints=('box.clear_flag.step[0]',),
    ),
    Case('fixture:sparse_tank@break', 'fixture:sparse_tank', breakpoints=('tank.pause.step[0]',)),
    Case('fixture:budget_tank', 'fixture:budget_tank', keys=('tank.water',), pieces=4),
    # A budget that is just enough, and a stop before the end. Each moving way ends a piece at each
    # moment, where its solver starts again, so 7 pieces are just enough: 6 stop the run at 1 h.
    Case(
        'fixture:budget_tank@break',
        'fixture:budget_tank',
        keys=('tank.water',),
        pieces=7,
        breakpoints=('clock.tick.step[0]',),
    ),
    Case('fixture:meter@break', 'fixture:meter', keys=('yard.total',), breakpoints=('yard.watch.step[0]',)),
)

PROTOTYPE = 'prototypes/cyber_workforce_sketch/model.scn'
TIMING = (
    Case('timing:heat_wave', 'scenarios/heat_wave_blackout'),
    Case('timing:washington_dc', 'scenarios/water_controls_wipe/variants/washington_dc'),
    Case('timing:juneau', 'scenarios/water_controls_wipe/variants/juneau'),
    Case('timing:cyber_wartime', 'scenarios/cyber_learning_loop/model.scn', run='wartime'),
    Case('timing:prototype_0.5y', PROTOTYPE, hours=4380.0),
    Case('timing:prototype_1y', PROTOTYPE, hours=8760.0),
    Case('timing:prototype_5y', PROTOTYPE, hours=43800.0),
)


def _examples():
    return [
        Case(f'example:{p.name}', str(p.relative_to(ROOT)))
        for p in sorted((ROOT / 'examples').iterdir())
        if (p / 'model.scn').exists()
    ]


def _catalogue():
    """(owner, entry, run names) of each model of the catalogue."""
    sys.path.insert(0, str(ROOT))
    from napkin import load_scenario
    from tools import catalogue

    found = []
    for owner, entry in catalogue.entries(ROOT).items():
        model = load_scenario(str(entry))
        found.append((owner, str(Path(entry).relative_to(ROOT)), [run.name for run in model.declared.runs]))
    return found


def _repro():
    """One case for each model of the audit's reproductions, with its default run and horizon."""
    return [
        Case(f'repro:{p.stem}', str(p.relative_to(ROOT)))
        for p in sorted((ROOT / 'docs' / 'audit' / 'repro').glob('*.scn'))
    ]


def cases(chosen):
    if chosen == 'timing':
        return list(TIMING)
    if chosen == 'repro':
        return _repro()
    found = _examples() + list(FIXTURE_CASES)
    for owner, entry, runs in _catalogue():
        if chosen == 'quick':
            hours = QUICK_SHORTER.get(owner, QUICK_HOURS)
            found.append(Case(f'{owner}@{hours:g}h', entry, hours=hours))
            continue
        found.append(Case(owner, entry))
        found += [Case(f'{owner}:{run}', entry, run=run) for run in runs]
        found.append(Case(f'{owner}@selected', entry, keys=('*',)))
    if chosen == 'all':
        found.append(Case('prototype@0.5y', PROTOTYPE, hours=4380.0))
    return found


# ---- capturing -------------------------------------------------------------------------------------


def _model(case):
    import napkin
    from napkin.model.compile import compile_text

    if case.source.startswith('fixture:'):
        return compile_text(FIXTURES[case.source.split(':', 1)[1]], UNITS)
    return napkin.load_scenario(str(ROOT / case.source))


def _configuration(model, case, keys):
    configuration = model.configure(case.run) if case.run is not None else model.configuration
    request = configuration.request
    if case.hours is not None:
        request = replace(request, horizon=min(float(request.horizon), case.hours))
    if keys:
        request = replace(request, everything=False, keys=keys)
    if case.pieces is not None:
        request = replace(request, pieces=case.pieces)
    numerics = replace(configuration.numerics, **dict(case.numerics))
    return replace(configuration, request=request, numerics=numerics)


def _keys(model, case):
    from napkin.commands.run import named
    from napkin.engine import run
    from napkin.engine.timeline.record import key_of

    if not case.keys:
        return ()
    paths = case.keys
    if paths == ('*',):
        # Three named values, spread over the sorted names of a full run: no choice of this tree's code.
        whole = run(model.program, _configuration(model, replace(case, keys=()), ()))
        names = sorted(named(model, whole))
        paths = tuple(dict.fromkeys(names[i] for i in (0, len(names) // 2, len(names) - 1))) if names else ()
    return tuple(key_of(model.program, path) for path in paths)


CAPTURE = 2  # the version of a capture (see the module)


def _view(value):
    """A value of a run (a record, a checkpoint) as JSON data, which the comparisons read: a record (a
    dataclass) as an object with the name of its class (`$`) and its fields in order, a tuple or a list
    as a list, a fraction or a decimal number as {"fraction": [numerator, denominator]}, a float that is
    not finite as {"float": its repr}, and a number of numpy as Python's."""
    if type(value).__module__ == 'numpy' and hasattr(value, 'item'):
        value = value.item()
    if value is None or isinstance(value, str | bool | int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else {'float': repr(value)}
    if isinstance(value, Decimal):
        value = Fraction(value)
    if isinstance(value, Fraction):
        return {'fraction': [value.numerator, value.denominator]}
    if isinstance(value, tuple | list):
        return [_view(item) for item in value]
    if is_dataclass(value) and not isinstance(value, type):
        return {
            '$': type(value).__name__,
            **{item.name: _view(getattr(value, item.name)) for item in fields(value)},
        }
    raise TypeError(f'a run holds no {type(value).__name__}')


def _text(value):
    return json.dumps(_view(value), allow_nan=False, separators=(',', ':'))


def _checkpoint(raw, loaded, engine):
    """A checkpoint, from the bytes of its file and from what `loads` gives of them, as a capture keeps
    it: the first line of the file, then the checkpoint as JSON (`_view`) with the hash of its engine
    blanked (it must be `engine`), its program by its digest and its saved state as text."""
    if loaded.engine != engine:
        raise ValueError(f'a checkpoint holds the engine hash {loaded.engine!r}, not {engine!r}')
    program, saved = loaded.program, loaded.saved
    if not isinstance(program, str):  # the program itself: its digest names it
        from napkin.program.artifact import Artifact

        program = Artifact(program).digest
    if isinstance(saved, bytes):  # canonical bytes
        saved = saved.decode('latin-1')
    return (
        raw.partition(b'\n')[0].decode()
        + '\n'
        + _text(replace(loaded, engine='<engine>', program=program, saved=saved))
    )


def _reading(value):
    """A value that `read` gives, as JSON: a number, a yes/no, a text, or an unavailable value."""
    if isinstance(value, bool | str) or value is None:
        return value
    if isinstance(value, int | float):
        return float(value)
    reason = getattr(value, 'reason', None)
    return {'unavailable': reason} if reason is not None else repr(value)


def _readings(model, record):
    """What `read` gives of every value that the record lists (`held`) at up to 64 of its check times
    and 65 even times: what a change of what a record stores must keep."""
    from napkin.commands.run import held
    from napkin.engine import read
    from napkin.engine.timeline.plan import name_of

    end = float(record.end)
    checks = [float(t) for t in (record.manifest.check_times or ()) if float(t) <= end]
    if len(checks) > 64:
        checks = [checks[round(k * (len(checks) - 1) / 63)] for k in range(64)]
    times = sorted({*checks, *(end * k / 64 for k in range(65))})
    paths = list(held(record, model.program))
    rows = read(record, model.program, paths, times)
    reader = _reader(record, model.program)
    return {
        'paths': paths,
        'times': times,
        'values': [[_reading(v) for v in row.values] for row in rows],
        # The values that the reader works out from what they read: their readings decide, whatever
        # history a record keeps of them.
        'worked_out': sorted(
            name
            for name in {*paths, *(name_of(history.key) for history in record.histories)}
            if name in reader.plan.values and reader.evaluates(name)
        ),
    }


def _reader(record, program):
    """The reader of a record, which every read of it shares (`Reader.of`). The tree of a commit before
    it (a `baseline` of an older commit runs this file there) makes one."""
    from napkin.engine.timeline.record import Reader

    return Reader.of(record, program) if hasattr(Reader, 'of') else Reader(record, program)


def _engine_digest():
    """The digest of the engine that runs (`napkin/engine/digest.py`). The tree of a commit before the
    one digest (a `baseline` of an older commit runs this file there) has only the hash of its
    checkpoints."""
    try:
        from napkin.engine.digest import engine_digest
    except ImportError:
        from napkin.engine.timeline.checkpoints import _engine_version as engine_digest
    return engine_digest()


def capture_one(case):
    from napkin.engine import run
    from napkin.program.checkpoint import Breakpoint
    from napkin.session import Session

    try:
        from napkin.engine.timeline import dumps, loads
    except ImportError:  # the tree of a commit before the checkpoint file of canonical bytes (`baseline`)
        from napkin.program.checkpoint import dumps, loads

    os.environ.setdefault('NAPKIN_STORE', 'off')
    data = {
        'case': case.name,
        'capture': CAPTURE,
        'error': None,
        'record': None,
        'checkpoints': [],
        'resumed': None,
    }
    start = time.perf_counter()
    try:
        model = _model(case)
        keys = _keys(model, case)
        configuration = _configuration(model, case, keys)
        began = time.perf_counter()
        record = run(model.program, configuration)
        data['seconds'] = time.perf_counter() - began
        data['record'] = _text(record)
        data['readings'] = _readings(model, record)
        began = time.perf_counter()
        data['invariants'] = _invariants(model, record, configuration.numerics)
        spent = time.perf_counter() - began
        if case.breakpoints:
            engine = _engine_digest()
            session = Session(model.program, configuration, [Breakpoint(at) for at in case.breakpoints])
            checkpoint = session.advance()
            while checkpoint is not None:
                raw = dumps(checkpoint)
                loaded = loads(raw)
                data['checkpoints'].append(_checkpoint(raw, loaded, engine))
                session = Session.restored(model.program, loaded)
                checkpoint = session.advance()
            data['resumed'] = _text(session.record)
            data['resumed_readings'] = _readings(model, session.record)
            began = time.perf_counter()
            resumed = _invariants(model, session.record, configuration.numerics)
            data['invariants'] += [f'resumed {line}' for line in resumed]
            spent += time.perf_counter() - began
        data['invariant_seconds'] = spent
    except Exception as problem:  # a case that fails is a result too
        data['error'] = f'{type(problem).__name__}: {problem}'
        data['invariants'] = None
    data.setdefault('seconds', time.perf_counter() - start)
    return data


def _file(out, name):
    return Path(out) / (name.replace('/', '_').replace(':', '_').replace('@', '_at_') + '.json.gz')


def capture(out, chosen, jobs, numerics=()):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    found = [replace(case, numerics=numerics) for case in cases(chosen)]
    with concurrent.futures.ProcessPoolExecutor(max_workers=jobs) as pool:
        for data in pool.map(capture_one, found):
            _file(out, data['case']).write_bytes(gzip.compress(json.dumps(data).encode()))
            broken = data.get('invariants')
            said = f'{len(broken)} invariants broken: {broken[0][:120]}' if broken else ''
            print(f'{data["seconds"]:8.2f}s  {data["case"]}  {data["error"] or said}', flush=True)
    return out


def baseline(commit, out, chosen, jobs):
    out = Path(out).resolve()
    with tempfile.TemporaryDirectory() as folder:
        tree = Path(folder) / 'tree'
        subprocess.run(['git', '-C', str(ROOT), 'worktree', 'add', '--detach', str(tree), commit], check=True)
        try:
            # The baseline's own code runs its cases; this file chooses them and compares.
            (tree / 'tools' / 'verify.py').write_bytes(Path(__file__).read_bytes())
            command = [
                sys.executable,
                '-B',
                '-m',
                'tools.verify',
                'capture',
                str(out),
                '--set',
                chosen,
                '--jobs',
                str(jobs),
            ]
            subprocess.run(command, cwd=tree, check=True)
        finally:
            subprocess.run(['git', '-C', str(ROOT), 'worktree', 'remove', '--force', str(tree)], check=True)


# ---- the invariants --------------------------------------------------------------------------------

RULES = ('bounds', 'conservation', 'capacities', 'requests')
KEPT = 8  # the values of one rule whose first violation a capture keeps
SIDES = ('outflow', 'inflow')
# Gauss-Legendre points and weights on [-1, 1] (`_quadrature`): five points integrate a polynomial of
# degree 9 exactly, and a piece of a record has degree 8 or less.
GAUSS = tuple(zip(*(column.tolist() for column in np.polynomial.legendre.leggauss(5))))


def _invariants(model, record, numerics):
    """The violations of the rules (`invariants`), or one text that says why the rules cannot read the
    record: the tree of an older commit can lack a reader that they use (`baseline`)."""
    try:
        return invariants(model, record, numerics)
    except Exception as problem:
        return [f'unreadable: {type(problem).__name__}: {problem}']


def invariants(model, record, numerics):
    """The violations of the rules that each record must obey (see the module), as texts: none when
    each rule holds."""
    reader = _reader(record, model.program)
    factor = float(record.manifest.numerics.comparison_factor)
    scales = dict(record.manifest.comparison_scales)
    end = float(record.end)
    stocks = list(_stocks(record, model.program))
    found = {
        'bounds': _bounds(stocks, reader, factor, scales, end),
        'conservation': _conservation(stocks, reader, factor, float(numerics.atol_factor), scales, end),
        **_limits(model.program, reader, factor, float(numerics.crossing), end),
    }
    return [line for rule in RULES for line in _kept(rule, found[rule])]


def _kept(rule, found):
    """The violations of one rule as a capture keeps them, from (key, time, what): the first of each
    value, for at most `KEPT` values, and then how many other values break the rule."""
    first = {}
    for key, t, what in found:
        first.setdefault(str(key), (t, what))
    kept = [f'{rule} {path} at {t:.12g} h: {what}' for path, (t, what) in list(first.items())[:KEPT]]
    if len(first) > KEPT:
        kept.append(f'{rule} of {len(first) - KEPT} other values')
    return kept


def _real(value):
    """A number of a record or of a reader as a float; None for any other value (a yes/no, a text, an
    unavailable value) and for an infinite one (a capacity that a flow does not declare)."""
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def _spans(history, end):
    """(piece, a, b) for each piece of a history up to `end`: from its time to the time of the next
    piece, and the last piece to `end`."""
    pieces = history.pieces
    for k, piece in enumerate(pieces):
        a = float(piece.t)
        if a > end:
            return
        b = float(pieces[k + 1].t) if k + 1 < len(pieces) else end
        yield piece, a, max(a, min(b, end))


def _scale(reader, key, scales):
    """The scale of a value in canonical units: its declared scale, which the record keeps, else one
    of its declared unit."""
    found = scales.get(str(key))
    return abs(float(found if found is not None else reader.checked(key)[1]))


def _stocks(record, program):
    """(history, declaration) of each stored number that the record holds."""
    from napkin.engine.timeline.record import declaration
    from napkin.program import parts

    for history in record.histories:
        try:
            found = declaration(program, history.key)
        except KeyError:
            continue
        stored = found.what == 'value' and found.part.kind == parts.STATE
        if stored and isinstance(found.part.type, parts.Number):
            yield history, found


def _constant(side, reader):
    """The value of one side of a range in canonical units; None for an open side and for a side that
    reads other values."""
    from napkin.expressions import evaluate

    if side is None or side.reads:
        return None
    return _real(evaluate(side.node, {}, reader.units))


def _extremes(piece, a, b, lower, upper):
    """The times in [a, b] at which a piece of a history can be farthest out of a range: its two ends,
    and the extremes of a curve between them when the curve can reach a bound. The increase of a
    series `S(x) - S(-1)` on [-1, 1] is at most twice the sum of the sizes of its coefficients after the
    first."""
    if b <= a:
        return [a]
    times = [a, b]
    if piece.curve is None:
        return times
    t0, length = float(piece.t), float(piece.curve.length)
    series = np.asarray(piece.curve.coefficients, dtype=float)
    lo, hi = (2.0 * (t - t0) / length - 1.0 for t in (a, b))
    value, reach = _real(piece.value), 2.0 * float(np.abs(series[1:]).sum())
    if value is not None and hi <= 1.0 and lower <= value - reach and value + reach <= upper:
        return times
    if len(series) > 2:
        for root in chebyshev.chebroots(chebyshev.chebder(series)):
            if abs(root.imag) <= 1e-12 and lo < root.real < hi:
                times.append(t0 + (root.real + 1.0) * length / 2.0)
    return times


def _bounds(stocks, reader, factor, scales, end):
    """(key, time, what) where a stored number is out of its constant range by more than the band."""
    found = []
    for history, declared in stocks:
        ends = [_constant(side, reader) for side in (declared.part.lower, declared.part.upper)]
        if ends == [None, None]:
            continue
        lower = -math.inf if ends[0] is None else ends[0]
        upper = math.inf if ends[1] is None else ends[1]
        scale = _scale(reader, history.key, scales)
        for piece, a, b in _spans(history, end):
            for t in _extremes(piece, a, b, lower, upper):
                level = _real(piece.at(t))
                if level is None or lower <= level <= upper:
                    continue
                bound = lower if level < lower else upper
                if abs(level - bound) > factor * max(scale, abs(level), abs(bound)):
                    found.append((history.key, t, f'{level!r} is out of its range [{ends[0]}, {ends[1]}]'))
    return found


def _integral(pieces, starts, a, b):
    """The integral from a to b of a history of numbers (its pieces and their times), exact over each
    piece: a line, or a value plus the increase of a Chebyshev series, `S(x) - S(-1)` with
    `x = 2 (t - t0) / length - 1`, whose integral is `length / 2 * (I(x(v)) - I(x(u)))` for an
    antiderivative I of S. A time before the first piece adds nothing. None for a piece that holds no
    number."""
    total = 0.0
    k = max(bisect_right(starts, a) - 1, 0)
    while k < len(pieces) and starts[k] < b:
        piece, t0 = pieces[k], starts[k]
        u, v = max(t0, a), min(starts[k + 1] if k + 1 < len(pieces) else b, b)
        k += 1
        if v <= u:
            continue
        value = _real(piece.value)
        if value is None:
            return None
        if piece.curve is None:
            rate = float(piece.rate or 0.0)
            total += value * (v - u) + 0.5 * rate * ((v - t0) ** 2 - (u - t0) ** 2)
            continue
        length = float(piece.curve.length)
        series = np.asarray(piece.curve.coefficients, dtype=float)
        lo, hi = chebyshev.chebval([2.0 * (t - t0) / length - 1.0 for t in (u, v)], chebyshev.chebint(series))
        total += (value - float(chebyshev.chebval(-1.0, series))) * (v - u) + 0.5 * length * float(hi - lo)
    return total


def _quadrature(reader, rate, a, b):
    """The integral of a rate from a to b from the values that the reader gives at the points of
    `GAUSS`: exact when the rate is a polynomial of degree 9 or less on [a, b], as a sum of rates of
    the record is when no piece of these starts between a and b. None when one of the values is no
    number."""
    half, total = 0.5 * (b - a), 0.0
    for point, weight in GAUSS:
        value = _real(reader.value(rate, a + (point + 1.0) * half))
        if value is None:
            return None
        total += weight * value
    return half * total


def _endpoints(key, reader, listed, scales):
    """{side: (key, scale)} of the actual rate of each endpoint of a stock that a flow meets (`SIDES`);
    None when the record does not list one of them (`listed`, `Reader.keys`)."""
    from napkin.program.record import Key

    found = {}
    for side in SIDES:
        rate = Key(key.owner, (*key.steps, side, 'actual_rate'))
        try:
            reader.checked(rate)
        except KeyError:
            continue  # no flow meets the stock on this side
        if rate not in listed:
            return None
        found[side] = (rate, _scale(reader, rate, scales))
    return found


def _balance(start, stop, amounts, factor, scale, fitted):
    """What the flows of a stock bring over a piece (its net amount from the amounts of its sides),
    how far that is from the change of its level, and the tolerance (see the module)."""
    net = amounts.get('inflow', 0.0) - amounts.get('outflow', 0.0)
    gross = sum(abs(amount) for amount in amounts.values())
    return net, abs(stop - start - net), factor * max(scale, abs(start), abs(stop), gross) + fitted


def _conservation(stocks, reader, factor, atol, scales, end):
    """(key, time, what) where the change of a stock over a piece of its history is not what its flows
    bring, beyond the tolerance (see the module): first with the amounts of `_quadrature`, and for a
    piece that they leave more than half the tolerance from its change, with the integrals of the rates
    that the reader fits (`Reader.history`), exact over each piece of the fit."""
    listed = set(reader.keys())
    found = []
    for history, _ in stocks:
        sides = _endpoints(history.key, reader, listed, scales)
        if not sides:
            continue
        scale = _scale(reader, history.key, scales)
        fitted = atol * sum(size for _, size in sides.values())
        exact = {}  # side -> the pieces of the fit of its rate and their times, made when a piece needs them
        for piece, a, b in _spans(history, end):
            if b <= a:
                continue
            start, stop = _real(piece.at(a)), _real(piece.at(b))
            if start is None or stop is None:
                continue
            amounts = {side: _quadrature(reader, rate, a, b) for side, (rate, _) in sides.items()}
            if None not in amounts.values():
                _, gap, tolerance = _balance(start, stop, amounts, factor, scale, fitted * (b - a))
                if gap <= 0.5 * tolerance:
                    continue
            for side, (rate, _) in sides.items():
                if side not in exact:
                    pieces = reader.history(rate).pieces
                    exact[side] = (pieces, [float(each.t) for each in pieces])
            amounts = {side: _integral(pieces, starts, a, b) for side, (pieces, starts) in exact.items()}
            if None in amounts.values():
                continue
            net, gap, tolerance = _balance(start, stop, amounts, factor, scale, fitted * (b - a))
            if gap > tolerance:
                found.append(
                    (
                        history.key,
                        a,
                        f'to {b:.12g} h its level changes by {stop - start!r} and its flows bring {net!r}, '
                        f'more than {tolerance:.3g} apart',
                    )
                )
    return found


def _times(reader, keys, end, crossing):
    """The times at which a rule reads a value: the middle of each piece of the histories of the keys
    (as the reader gives them; none of a value that the record keeps no history of) that is longer
    than twice the crossing tolerance. A piece starts at a moment. Near a moment, a formula can have a
    value that the run gives it neither before nor after the moment: the run decides a comparison of
    a stock at a bound by where the stock goes, and the reader by its level (water_controls_wipe,
    washington_dc, at 36.09 h)."""
    times = set()
    for key in keys:
        try:
            history = reader.history(key)
        except KeyError:
            continue
        times.update(0.5 * (a + b) for _, a, b in _spans(history, end) if b - a > 2.0 * crossing)
    return sorted(times)


def _limits(program, reader, factor, crossing, end):
    """{'capacities': ..., 'requests': ...}: (key, time, what) where an actual rate is more than its
    capacity by more than the band, or a served fraction is out of [0, 1]."""
    from napkin.engine.timeline.record import declaration
    from napkin.program import parts
    from napkin.program.record import Key

    found = {'capacities': [], 'requests': []}
    listed = reader.keys()
    names = set(listed)
    for key in listed:
        last = key.steps[-1] if key.steps and key.store is None else None
        if last == 'served_fraction':
            for t in _times(reader, [key], end, crossing):
                fraction = _real(reader.value(key, t))
                band = factor * max(1.0, abs(fraction or 0.0))
                if fraction is not None and not -band <= fraction <= 1.0 + band:
                    found['requests'].append((key, t, f'{fraction!r} is out of [0, 1]'))
            continue
        if last != 'capacity':
            continue
        declared = declaration(program, key)
        leg = declared.what == 'leg' and declared.part.kind != parts.REVERSIBLE  # of a flow with legs
        if not (leg or declared.what in ('flow', 'endpoint')):
            continue
        rate = Key(key.owner, (*key.steps[:-1], 'actual_rate'))
        if rate not in names:
            continue
        signed = declared.what == 'flow' and declared.part.kind == parts.REVERSIBLE
        held = [] if reader.evaluates(str(key)) else [key]
        for t in _times(reader, [rate, *held], end, crossing):
            actual, limit = _real(reader.value(rate, t)), _real(reader.value(key, t))
            if actual is None or limit is None:
                continue
            excess = (abs(actual) if signed else actual) - limit
            if excess <= factor * max(abs(actual), abs(limit)):
                continue
            floors = [reader.comparison_floor(each, t) for each in (rate, key)]
            band = factor * max(abs(actual), abs(limit), *(floor for floor in floors if floor is not None))
            if excess > band:
                found['capacities'].append(
                    (rate, t, f'{actual!r} is more than its capacity {limit!r} by {excess:.3g}')
                )
    return found


# ---- comparing -------------------------------------------------------------------------------------


def _load(path):
    """A capture; one of the first version with each field that its JSON left out (`_whole`)."""
    data = json.loads(gzip.decompress(Path(path).read_bytes()))
    if data.get('capture') == CAPTURE:
        return data

    def whole(text):
        if text is None:
            return None
        head, newline, body = text.rpartition('\n')  # a checkpoint's first line, then its JSON
        return head + newline + json.dumps(_whole(json.loads(body)), allow_nan=False, separators=(',', ':'))

    record, resumed = (whole(data[name]) for name in ('record', 'resumed'))
    checkpoints = [whole(text) for text in data['checkpoints']]
    return {**data, 'record': record, 'resumed': resumed, 'checkpoints': checkpoints}


def _whole(data):
    """The JSON of a value of a capture of the first version, with each field of a configuration or a
    manifest that it left out because it held its default (the method that the engine chooses, no
    residues, no coverage note) at that default, in the order of the fields."""
    from napkin.program.config import Configuration
    from napkin.program.record import Manifest

    if isinstance(data, list):
        return [_whole(item) for item in data]
    if not isinstance(data, dict):
        return data
    data = {name: _whole(item) for name, item in data.items()}
    kind = {'Configuration': Configuration, 'Manifest': Manifest}.get(data.get('$'))
    if kind is None:
        return data
    made = {'$': data['$']}
    for item in fields(kind):
        if item.name in data:
            made[item.name] = data[item.name]
        else:
            made[item.name] = _view(item.default_factory() if item.default is MISSING else item.default)
    return {**made, **data}  # a field that the class no longer has stays, at the end


def _number(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, dict) and 'fraction' in value:
        numerator, denominator = value['fraction']
        return numerator / denominator
    if isinstance(value, dict) and 'float' in value:
        return float(value['float'])
    return None


def _series(coefficients, u):
    after = latest = 0.0
    for c in reversed(coefficients[1:]):
        latest, after = c + 2.0 * u * latest - after, latest
    return coefficients[0] + u * latest - after if coefficients else 0.0


def _at(pieces, starts, t):
    """The value of a history (its JSON pieces) at time t: a number, or another value as JSON."""
    i = bisect_right(starts, t) - 1
    if i < 0:
        return 'before'
    piece = pieces[i]
    elapsed = t - _number(piece['t'])
    base = _number(piece['value'])
    if base is None:
        return json.dumps(piece['value'], sort_keys=True)
    curve = piece.get('curve')
    if curve:
        length, c = float(curve['length']), curve['coefficients']
        return base + _series(c, 2.0 * elapsed / length - 1.0) - _series(c, -1.0)
    return base + float(_number(piece['rate']) or 0.0) * elapsed


def _path(name):
    """The engine name of a history's key (JSON)."""
    key = json.loads(name)
    return '.'.join((key['owner'], *key['steps']))


def _histories(record):
    return {json.dumps(h['key'], sort_keys=True): h['pieces'] for h in record['histories']}


def _jumps(pieces, starts):
    """The times at which a history jumps (its value at a piece's start is not where the piece before
    ends)."""
    found = []
    for k in range(1, len(pieces)):
        t = _number(pieces[k]['t'])
        before = _at(pieces[k - 1 : k], starts[k - 1 : k], t)
        here = _number(pieces[k]['value'])
        if isinstance(before, float) and here is not None:
            if abs(before - here) > RELATIVE * max(abs(before), abs(here), 1e-300):
                found.append(t)
        elif before != json.dumps(pieces[k]['value'], sort_keys=True):
            found.append(t)
    return found


def _windows(a, b, crossing):
    """The windows of the jumps that moved: each jump of one side to the nearest of the other."""
    windows = []
    for one, other in ((a, b), (b, a)):
        for t in one:
            near = min(other, key=lambda s: abs(s - t), default=None)
            if near is not None and near != t:
                windows.append((min(t, near) - crossing, max(t, near) + crossing))
    return windows


def moved(s, t):
    """Whether two times of one decision differ by more than `MOVED` plus 1e-9 of the time: they do not
    agree."""
    return abs(s - t) > MOVED + 1e-9 * abs(s)


def _by(a, b):
    """The size of the difference of two numbers: absolute, and relative to the larger."""
    size = abs(a - b)
    largest = max(abs(a), abs(b))
    return f'by {size:.3g}' + (f', relative {size / largest:.3g}' if largest and math.isfinite(size) else '')


def numerical(base, other, crossing=1e-8, worked_out=frozenset()):
    """The differences of two records (JSON) that a change within tolerance must not make, each (kind,
    text) (`KINDS`), and notes. The histories of the values in `worked_out` (engine names) are left to
    the readings."""
    stops, notes = [], []
    decisions = [[e for e in r['trace'] if e['kind'] in DECISIONS] for r in (base, other)]
    worst = 0.0
    for k, (x, y) in enumerate(zip(*decisions)):
        same = (x['kind'], x['part'], x['owner']) == (y['kind'], y['part'], y['owner'])
        if same and x['kind'] == 'draw' and x['details'] != y['details']:
            same = False  # a draw is decided by its value
        if not same:
            stops.append(
                (
                    'decision',
                    f'decision {k} differs: {x["kind"]} {x["part"]} {x["owner"]} at {x["t"]} h, now '
                    f'{y["kind"]} {y["part"]} {y["owner"]} at {y["t"]} h',
                )
            )
            break
        s, t = _number(x['t']), _number(y['t'])
        worst = max(worst, abs(s - t))
        if moved(s, t):
            stops.append(
                (
                    'decision',
                    f'decision {k} moved by {abs(s - t):.3g} h: {x["kind"]} {x["part"]} {x["owner"]} from '
                    f'{x["t"]} to {y["t"]} h',
                )
            )
    if len(decisions[0]) != len(decisions[1]) and not stops:
        stops.append(('decision', f'{len(decisions[0])} decisions, now {len(decisions[1])}'))
    if worst:
        notes.append(f'decision times moved by up to {worst:.3g} h')
    failures = [
        None if r['failure'] is None else (r['failure']['kind'], r['failure']['part']) for r in (base, other)
    ]
    if failures[0] != failures[1]:
        stops.append(('decision', f'failure {failures[0]}, now {failures[1]}'))
    ties = [
        [(e['kind'], e['part'], e['owner']) for e in r['trace'] if any(n == 'near' for n, _ in e['details'])]
        for r in (base, other)
    ]
    if ties[0] != ties[1]:
        notes.append(f'near-ties: {len(ties[0])}, now {len(ties[1])}')
    histories = [
        {name: pieces for name, pieces in _histories(r).items() if _path(name) not in worked_out}
        for r in (base, other)
    ]
    scales = dict(map(tuple, base['manifest'].get('comparison_scales', ())))
    new = [_path(name) for name in sorted(histories[1].keys() - histories[0].keys())]
    if new:
        stops.append(('value', f'histories that only the new record holds: {new[:3]}'))
    gone = [_path(name) for name in sorted(histories[0].keys() - histories[1].keys())]
    if gone:
        notes.append(
            f'{len(gone)} histories that the new record does not hold (its readings decide): {gone[:3]}'
        )
    skipped = 0
    for name in sorted(histories[0].keys() & histories[1].keys()):
        p, q = histories[0][name], histories[1][name]
        if p == q:
            continue
        ps, qs = [_number(x['t']) for x in p], [_number(x['t']) for x in q]
        windows = _windows(_jumps(p, ps), _jumps(q, qs), crossing)
        times = sorted(set(ps) | set(qs))
        grid = times + [0.5 * (s + t) for s, t in pairwise(times)]
        values = [v for v in (_at(p, ps, t) for t in grid) if isinstance(v, float)]
        scale = max(map(abs, values), default=0.0)
        path = _path(name)
        floor = ATOL_FACTOR * scales.get(path, 1.0)
        for t in grid:
            if any(lo <= t <= hi for lo, hi in windows):
                skipped += 1
                continue
            a, b = _at(p, ps, t), _at(q, qs, t)
            if isinstance(a, float) and isinstance(b, float):
                if abs(a - b) > max(RELATIVE * max(scale, abs(a), abs(b)), floor):
                    stops.append(('value', f'{path} at {t} h: {a!r}, now {b!r} ({_by(a, b)})'))
                    break
            elif a != b:
                stops.append(('value', f'{path} at {t} h: {a}, now {b}'))
                break
    if skipped:
        notes.append(f'{skipped} times in the windows of moved jumps')
    return stops, notes


def readings(base, other, scales, exact=False):
    """The differences of two captures' readings (`_readings`), and the largest difference of a
    number, as notes. A value only in one side, or other times, is a difference."""
    stops, notes = [], []
    if base['paths'] != other['paths']:
        gone = [p for p in base['paths'] if p not in other['paths']]
        new = [p for p in other['paths'] if p not in base['paths']]
        return [f'the values read differ: {len(gone)} gone {gone[:3]}, {len(new)} new {new[:3]}'], notes
    if base['times'] != other['times']:
        return [f'the times read differ: {len(base["times"])}, now {len(other["times"])}'], notes
    worst = (0.0, None)
    for path, xs, ys in zip(base['paths'], base['values'], other['values'], strict=True):
        numbers = [abs(v) for v in xs if isinstance(v, float) and v == v]
        scale = max(numbers, default=0.0)
        floor = ATOL_FACTOR * scales.get(path, 1.0)
        for t, a, b in zip(base['times'], xs, ys, strict=True):
            if isinstance(a, float) and isinstance(b, float) and not exact:
                difference = abs(a - b) if a == a and b == b else (0.0 if a != a and b != b else float('inf'))
                if difference > worst[0]:
                    worst = (difference, f'{path} at {t} h')
                if difference > max(RELATIVE * max(scale, abs(a), abs(b)), floor):
                    stops.append(f'{path} at {t} h: {a!r}, now {b!r} ({_by(a, b)})')
                    break
            elif a != b and not (isinstance(a, float) and isinstance(b, float) and a != a and b != b):
                size = f' ({_by(a, b)})' if isinstance(a, float) and isinstance(b, float) else ''
                stops.append(f'{path} at {t} h: {a!r}, now {b!r}{size}')
                break
    if worst[0]:
        notes.append(f'readings differ by up to {worst[0]:.3g} ({worst[1]})')
    return stops, notes


def _size(a, b):
    """The size of the difference of two pieces of a history or two trace entries (JSON): of their
    times, else of their values, of their rates or of the coefficients of their curves."""
    if a is None or b is None:
        return 'one side has none'
    for field in ('t', 'value', 'rate'):
        x, y = _number(a.get(field)), _number(b.get(field))
        if x is not None and y is not None and x != y:
            return f'its {"time" if field == "t" else field} {_by(x, y)}'
    curves = [(piece.get('curve') or {}).get('coefficients') for piece in (a, b)]
    if all(curves) and len(curves[0]) == len(curves[1]) and curves[0] != curves[1]:
        size = max(abs(_number(x) - _number(y)) for x, y in zip(*curves, strict=True))
        return f'its curve by {size:.3g}'
    return 'not in a number'


def _first_difference(x, y):
    """The first history or trace entry of two records (JSON) that differs, with its size, or of the
    records of two checkpoints, or else the first field: (kind, text)."""
    if 'histories' not in x:
        if x.get('record') != y.get('record'):
            kind, text = _first_difference(x['record'], y['record'])
            return kind, f'its record: {text}'
        field = next((field for field in x if x[field] != y.get(field)), None)
        return 'value', 'the bytes differ' if field is None else f'field {field} differs'
    for name, pieces in _histories(x).items():
        other = _histories(y).get(name)
        if other != pieces:
            if other is None:
                return 'value', f'history {_path(name)} is gone'
            k = next(
                (i for i, (a, b) in enumerate(zip(pieces, other)) if a != b), min(len(pieces), len(other))
            )
            a, b = (each[k] if k < len(each) else None for each in (pieces, other))
            return 'value', f'history {_path(name)}, piece {k} ({_size(a, b)}): {a} -> {b}'
    for k, (a, b) in enumerate(zip(x['trace'], y['trace'])):
        if a != b:
            return 'decision', f'trace entry {k} ({_size(a, b)}): {a} -> {b}'
    if len(x['trace']) != len(y['trace']):
        return 'decision', f'{len(x["trace"])} trace entries, now {len(y["trace"])}'
    for field in x:
        if x[field] != y.get(field):
            return ('decision' if field == 'failure' else 'value'), f'field {field} differs'
    return 'value', 'the bytes differ'


def _identity(violation):
    """What a violation of an invariant names: its record, its rule and its value."""
    return violation.partition(' at ')[0]


def _broken(base, other):
    """The invariants that the new capture breaks, each a difference (the base can break it too); the
    ones that only the base breaks, as notes."""
    new, old = other.get('invariants') or [], base.get('invariants') or []
    before = {_identity(line) for line in old}
    now = {_identity(line) for line in new}
    too = ' (the base breaks it too)'
    stops = [('invariant', f'invariant {line}{too if _identity(line) in before else ""}') for line in new]
    notes = [f'an invariant that only the base breaks: {line}' for line in old if _identity(line) not in now]
    return stops, notes


def _results(base, other, exact):
    """The differences of the results of a case (`compare_one`) and its notes."""
    if base['error'] or other['error']:
        if base['error'] == other['error']:
            return [], [f'both fail: {base["error"]}']
        return [('error', f'error {base["error"]!r}, now {other["error"]!r}')], []
    pairs = [('record', base['record'], other['record']), ('resumed', base['resumed'], other['resumed'])]
    if len(base['checkpoints']) != len(other['checkpoints']):
        return [('decision', f'{len(base["checkpoints"])} checkpoints, now {len(other["checkpoints"])}')], []
    pairs += [
        (f'checkpoint {k}', a, b) for k, (a, b) in enumerate(zip(base['checkpoints'], other['checkpoints']))
    ]
    stops, notes = [], []
    for label, a, b in pairs:
        if a == b:
            continue
        if a is None or b is None:
            stops.append(('value', f'{label}: one side has none'))
            continue
        x = json.loads(a.partition('\n')[2] if label.startswith('checkpoint') else a)
        y = json.loads(b.partition('\n')[2] if label.startswith('checkpoint') else b)
        if exact:
            kind, text = _first_difference(x, y)
            stops.append((kind, f'{label}: {text}'))
            continue
        if label.startswith('checkpoint'):
            x, y = x['record'], y['record']
        worked_out = frozenset((other.get('readings') or {}).get('worked_out', ()))
        found, said = numerical(x, y, worked_out=worked_out)
        stops += [(kind, f'{label}: {text}') for kind, text in found]
        notes += [f'{label}: {s}' for s in said]
    for label in ('readings', 'resumed_readings'):
        a, b = base.get(label), other.get(label)
        if a is None and b is None:
            continue
        if a is None or b is None:
            notes.append(f'{label}: only one side has them')
            continue
        record = json.loads(base['record' if label == 'readings' else 'resumed'])
        scales = dict(map(tuple, record['manifest'].get('comparison_scales', ())))
        found, said = readings(a, b, scales, exact)
        stops += [('value', f'{label}: {s}') for s in found]
        notes += [f'{label}: {s}' for s in said]
    return stops, notes


def compare_one(base, other, exact):
    """(the case's differences, each (kind, text) (`KINDS`), its notes): those of its results, then the
    invariants that the new capture breaks, in either mode."""
    stops, notes = _results(base, other, exact)
    broken, said = _broken(base, other)
    return stops + broken, notes + said


def differences(base, other, exact):
    """Each case of the capture BASE with its differences in OTHER (`compare_one`): (case, stops,
    notes, seconds in BASE, seconds in OTHER), a case that OTHER does not hold with one stop of the
    kind `missing`; and the cases that only OTHER holds."""
    base, other = Path(base), Path(other)
    found = []
    for path in sorted(base.glob('*.json.gz')):
        x = _load(path)
        if not (other / path.name).exists():
            stops = [('missing', 'the new capture does not hold it')]
            found.append((x['case'], stops, [], x.get('seconds', 0.0), 0.0))
            continue
        y = _load(other / path.name)
        found.append((x['case'], *compare_one(x, y, exact), x.get('seconds', 0.0), y.get('seconds', 0.0)))
    new = [_load(path)['case'] for path in sorted(other.glob('*.json.gz')) if not (base / path.name).exists()]
    return found, new


def compare(found, exact):
    """Print the differences of each case (`differences`), its notes, and the slowest cases; the number
    of cases that differ."""
    failed = 0
    timings = []
    for case, stops, notes, a, b in found:
        if any(kind == 'missing' for kind, _ in stops):
            print(f'MISSING  {case}')
            failed += 1
            continue
        timings.append((case, a, b))
        if stops:
            failed += 1
            print(f'DIFFERS  {case}')
            for _, line in stops[:5]:
                print(f'    {line[:300]}')
        for line in notes[:3]:
            print(f'   note  {case}: {line[:300]}')
    total = [sum(t[1] for t in timings), sum(t[2] for t in timings)]
    print(
        f'{len(found) - failed} of {len(found)} cases agree ({"exact" if exact else "numerical"}); '
        f'run time {total[0]:.1f} s -> {total[1]:.1f} s'
    )
    slow = sorted(timings, key=lambda t: -t[1])[:8]
    for case, a, b in slow:
        print(f'   time  {case}: {a:.2f} s -> {b:.2f} s')
    return failed


def changed(found, new, exact):
    """Print each case whose result differs (`differences`), one line with its first difference and
    the size of it, and their count by kind (`KINDS`); the number of these cases."""
    counts = dict.fromkeys(KINDS, 0)
    for case, stops, *_ in found:
        if stops:
            kind, text = stops[0]
            counts[kind] += 1
            print(f'{case}: {text[:300]}')
    total = sum(counts.values())
    kinds = ', '.join(f'{count} {kind}' for kind, count in counts.items() if count)
    more = f' and {len(new) - 5} more' if len(new) > 5 else ''
    print(
        f'{total} of {len(found)} cases changed ({"exact" if exact else "numerical"})'
        + (f': {kinds}' if total else '')
        + (f'; only in the new capture: {", ".join(new[:5])}{more}' if new else '')
    )
    return total


# ---- the digests -----------------------------------------------------------------------------------


def _part(name):
    """The part of the digests (`digests`) that a file of the checkout belongs to, by its path."""
    head = name.partition('/')[0]
    if head == 'napkin':
        return 'package'
    if head == 'tests' or name == 'conftest.py' or (head == 'scenarios' and '/tests/' in f'/{name}'):
        return 'tests'
    return 'tools' if head == 'tools' else 'other'


def digests():
    """The digests that tell if a tier of tests must run again: of the engine (`engine_digest`, which
    checkpoints and the run store give), and of the files that git sees in the checkout (tracked, or
    new and not ignored) in four parts: the package (`napkin/`), the tests (`tests/`, the `tests`
    folders of `scenarios/` and `conftest.py`), the tools (`tools/`), and the other files (the models,
    the documents and the settings, which the tests read too). `combined` covers them all: a tier
    whose combined digest is the one of its last pass has nothing new to test."""
    from napkin.engine.digest import PACKAGE, digest_of, engine_digest

    if PACKAGE != ROOT / 'napkin':
        raise SystemExit(f'the engine of {PACKAGE} is not the one of this checkout: set PYTHONPATH to {ROOT}')
    command = ['git', 'ls-files', '--cached', '--others', '--exclude-standard', '-z']
    listed = subprocess.run(command, cwd=ROOT, capture_output=True, check=True).stdout.decode().split('\0')
    parts = {'package': [], 'tests': [], 'tools': [], 'other': []}
    for name in sorted(set(listed)):
        if name and (ROOT / name).is_file():
            parts[_part(name)].append(ROOT / name)
    found = {'engine': engine_digest(), **{part: digest_of(paths, ROOT) for part, paths in parts.items()}}
    found['combined'] = hashlib.sha256(json.dumps(found, sort_keys=True).encode()).hexdigest()
    return found


def main(argv=None):
    parser = argparse.ArgumentParser(prog='python -m tools.verify', description=__doc__.split('\n')[0])
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('capture', 'baseline', 'check'):
        command = commands.add_parser(name)
        if name == 'baseline':
            command.add_argument('commit')
        command.add_argument('folder')
        command.add_argument('--set', default='quick', choices=('quick', 'all', 'timing', 'repro'))
        command.add_argument('--jobs', type=int, default=max(1, (os.cpu_count() or 2) - 1))
        command.add_argument('--rtol', type=float, help='another relative tolerance for every case')
        command.add_argument('--atol-factor', type=float, help='another absolute tolerance factor')
        if name == 'check':
            command.add_argument('--exact', action='store_true')
    for name in ('compare', 'changed'):
        command = commands.add_parser(name)
        command.add_argument('base')
        command.add_argument('other')
        command.add_argument('--exact', action='store_true')
    commands.add_parser('digest')
    options = parser.parse_args(argv)
    numerics = tuple(
        (name, value)
        for name, value in (
            ('rtol', getattr(options, 'rtol', None)),
            ('atol_factor', getattr(options, 'atol_factor', None)),
        )
        if value is not None
    )
    if options.command == 'capture':
        capture(options.folder, options.set, options.jobs, numerics)
        return 0
    if options.command == 'baseline':
        baseline(options.commit, options.folder, options.set, options.jobs)
        return 0
    if options.command == 'digest':
        print(json.dumps(digests(), sort_keys=True))
        return 0
    if options.command == 'compare':
        found, _ = differences(options.base, options.other, options.exact)
        return 1 if compare(found, options.exact) else 0
    if options.command == 'changed':
        found, new = differences(options.base, options.other, options.exact)
        return 1 if changed(found, new, options.exact) else 0
    with tempfile.TemporaryDirectory() as folder:
        capture(folder, options.set, options.jobs, numerics)
        found, new = differences(options.folder, folder, options.exact)
        failed = compare(found, options.exact)
        print()
        changed(found, new, options.exact)
        return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
