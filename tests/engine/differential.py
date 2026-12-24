"""The differential comparison of the answers to one model: the runs of the engine on each method that can
hold the model, the reference interpreter (`tests/reference/from_program.py`) and the reference of high
precision (`tests/reference/precise.py`).

Each rule of the engine has several implementations, so the method that the plan picks could decide the
answer (docs/audit/README.md, 1.3, 3.3 and 5.1). Each method that can hold a model must give one answer,
and it must be the answer of the references.

- `methods(program, configuration)`: None, the engine's own choice of the method of each connected set,
  and each method of `config.METHODS` that applies to a set of the program and that holds each set that
  it applies to at the start of the run (`napkin.engine.methods_for`).
- `records(program, configuration)`: {method: the record of the run that forces it}.
- `disagreements(a, b, program, configuration, keys, times)`: the differences between two answers to a
  program, as texts. An answer is a record, a run of the reference interpreter as `run_of` gives it (the
  run and its failure), the answer of the judge (`tests/reference/judge.py`, `judged`), or a solution of the
  reference of high precision. At least one of the two is a record. The values are those of `keys` at
  `times`.

Two answers agree when these three rules hold.

**Decisions.** The decisions of an answer are the entries of its trace of the kinds of
`tools.verify.DECISIONS` but the failure: the starts and the finishes of occurrences, the commits of
stages, the firings of triggers, the moves and the draws (`from_program.KINDS` gives the kinds of the
reference interpreter). For each kind and each part (the origin of the part in the program), the two
answers make the same number of decisions, and the times of each, in order, agree within
`tools.verify.MOVED` (`tools.verify.moved`). The reference of high precision makes no decision.

**Values.** At each time, the values of a key agree within 2 tol: tol is the larger of the comparison band
of the value (`band_width` of the comparison factor of the run and the value's own scale, as
`Run.comparison_band` gives it) and the integration tolerance of the run, `rtol * |v| + atol_factor *
scale`. The scale of a value is its declared scale, which the record keeps, else one of its declared unit
(`tools.verify._scale`). The rule of the language for a reading at a moment: "a read at a time gives the
last piece at or before it, so a read at a moment sees what its last round committed"
(`napkin/program/record.py`, the history; docs/language/events.md, "Rounds at one time": "The record
gives 2.4 L/h from 2 h"), and the reference interpreter reads the value "after the last round at that
time" (`from_program.value_at`). So a time within `MOVED` of a decision of either answer is read in both
answers at the latest of these decisions: each gives its value after the moment, the right limit, at one
time. A jump that is no decision (a contact with a bound, a crossing of a switch) moves no time.

**The error of the judge.** Where the exact mode of the reference does not cover a program, the judge gives an
answer of its numerical mode with an estimate of its error: of each value (`Judged.error`), and of the times
of its decisions (`Judged.late`). Each is added to what the comparison allows.

**Failures.** Both answers finish, or both stop with the same kind (the reference interpreter names no
kind: then only the time counts) at times that agree within `MOVED`. Decisions and values are compared
before the earlier stop, by more than `MOVED`. A run that its configuration forces onto a method
(`Configuration.method`) and that stops with the kind `method_cannot_hold` meets a set that the method
cannot hold as the run goes (`plan.choose`, or a limit of the method): it gives no answer from its stop,
and its stop is no disagreement. Where the engine's own choice stops so, the stop is a disagreement.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from fractions import Fraction

from napkin.core.comparisons import band_width
from napkin.engine import methods_for, run
from napkin.engine.failures import Outside
from napkin.engine.timeline import Plan
from napkin.engine.timeline.plan import applies
from napkin.engine.timeline.record import Reader
from napkin.program.config import METHODS
from napkin.program.record import Record, Unavailable
from tests.reference.from_program import KINDS, values_at
from tests.reference.judge import Judged
from tests.reference.precise import Solution
from tools.verify import DECISIONS, _scale, moved

# The kind of a decision of the reference interpreter's trace -> the kind of a record's trace.
REFERENCE = {KINDS[kind]: kind for kind in DECISIONS if kind in KINDS}


def name_of(method):
    """The name of a method in a text: `default` for the engine's own choice."""
    return method or 'default'


def methods(program, configuration):
    """The methods to compare on a program (see the module), None first. A program with a part that the
    engine does not run has the default alone, whose run stops with the kind `outside`."""
    try:
        held = methods_for(program, configuration)
    except Outside:
        return (None,)
    sets = {connected.name: connected for connected in Plan.of(program, configuration).sets}
    found = [None]
    for method in METHODS:
        names = [name for name in held if applies(method, sets[name])]
        if names and all(method in held[name] for name in names):
            found.append(method)
    return tuple(found)


def records(program, configuration):
    """{method: record} of the runs of a program on each method of `methods`."""
    return {
        method: run(program, replace(configuration, method=method))
        for method in methods(program, configuration)
    }


@dataclass(frozen=True)
class Answer:
    """What the comparison reads of one answer: its name; its decisions, {(kind, part): times in order};
    its stop, (the kind of its failure or None, the time) or None; whether the stop is that of a forced
    method that cannot hold a set (`excused`); its values, `reading(keys, times)` -> {key: values}; the errors of
    these values that it estimates, in the same form, or None; and the error of its times, in hours."""

    name: str
    decisions: dict
    stop: tuple | None
    excused: bool
    reading: Callable
    error: Callable | None = None
    late: float = 0.0


def _of_record(record, program):
    decisions = {}
    for entry in record.trace:
        if entry.kind in DECISIONS and entry.kind != 'failure':
            decisions.setdefault((entry.kind, entry.part), []).append(float(entry.t))
    failure, method = record.failure, record.manifest.method
    stop = None if failure is None else (failure.detail('kind'), float(failure.t))
    reader = Reader(record, program)

    def reading(keys, times):
        rows = reader.readings(keys, [float(time) for time in times])
        return {key: list(row.values) for key, row in zip(keys, rows, strict=True)}

    excused = method is not None and stop is not None and stop[0] == 'method_cannot_hold'
    return Answer(name_of(method), decisions, stop, excused, reading)


def _of_reference(found, program):
    oracle, failed = found
    decisions = {}
    for entry in oracle.trace if oracle is not None else ():
        kind = REFERENCE.get(entry.kind)
        if kind is not None:
            decisions.setdefault((kind, entry.origin), []).append(entry.t)
    stop = None if failed is None else (None, float(oracle.view.t) if oracle is not None else 0.0)

    def reading(keys, times):
        return values_at(oracle, program, keys, [Fraction(time) for time in times])

    return Answer('the reference', decisions, stop, False, reading)


def _of_judge(found):
    """The answer of the judge: its run, with the errors that it estimates in its numerical mode."""
    known = _of_reference((found.run, found.failure), found.program)
    if found.exact:
        return known

    def error(keys, times):
        return found.error(keys, [Fraction(time) for time in times])

    return replace(known, name='the judge', error=error, late=found.late)


def _of_solution(solution):
    def value(key, time):
        if key.steps[-1] == 'actual_rate':
            return solution.rate(key.steps[-2], float(time))
        return solution.level(key.steps[-1], float(time))

    def reading(keys, times):
        return {key: [float(value(key, time)) for time in times] for key in keys}

    return Answer('the precise reference', {}, None, False, reading)


def answer(found, program):
    """The `Answer` of a record, of a run of the reference interpreter (the run and its failure, as
    `run_of` gives them), of the judge or of a solution of the reference of high precision."""
    if isinstance(found, Record):
        return _of_record(found, program)
    if isinstance(found, Solution):
        return _of_solution(found)
    if isinstance(found, Judged):
        return _of_judge(found)
    return _of_reference(found, program)


def tolerance(record, program, configuration):
    """tol(key, a, b) of the values of a record (see the module), in the declared unit of the key."""
    reader = Reader(record, program)
    factor = float(record.manifest.numerics.comparison_factor)
    scales = dict(record.manifest.comparison_scales)
    numerics = configuration.numerics

    def tol(key, a, b):
        scale = _scale(reader, key, scales) / float(reader.checked(key)[1])
        integration = numerics.rtol * max(abs(a), abs(b)) + numerics.atol_factor * scale
        return max(band_width(factor, scale, a, b), integration)

    return tol


def _number(value):
    if isinstance(value, bool) or not isinstance(value, int | float | Fraction):
        return None
    return float(value)


def _failures(first, second):
    """The difference of the stops of two answers, and the time before which they are compared (None:
    each time up to the horizon)."""
    stops = [found for found in (first, second) if found.stop is not None]
    if not stops:
        return [], None
    cut = min(found.stop[1] for found in stops)
    late = first.late + second.late
    there = [found for found in stops if found.stop[1] - cut <= late or not moved(found.stop[1], cut)]
    if any(found.excused for found in there):
        return [], cut
    if len(there) == 1:
        (found,) = there
        other = second if found is first else first
        later = f' (it stops at {other.stop[1]} h)' if other.stop is not None else ''
        return [f'{found.name} stops at {cut} h ({found.stop[0]}), and {other.name} does not{later}'], cut
    kinds = [found.stop[0] for found in there]
    if None not in kinds and kinds[0] != kinds[1]:
        return [f'{first.name} stops with {kinds[0]} at {cut} h, {second.name} with {kinds[1]}'], cut
    return [], cut


def disagreements(a, b, program, configuration, keys, times):
    """The differences between two answers to a program (see the module), as texts: none when they
    agree."""
    first, second = answer(a, program), answer(b, program)
    tol = tolerance(next(x for x in (a, b) if isinstance(x, Record)), program, configuration)
    found, cut = _failures(first, second)
    late = first.late + second.late

    def compared(time):
        return cut is None or (time < cut and moved(float(time), cut))

    for kind, part in sorted(first.decisions.keys() | second.decisions.keys()):
        xs = [time for time in first.decisions.get((kind, part), ()) if compared(time)]
        ys = [time for time in second.decisions.get((kind, part), ()) if compared(time)]
        if len(xs) != len(ys):
            found.append(f'{kind} {part}: {len(xs)} in {first.name}, {len(ys)} in {second.name}')
            continue
        for x, y in zip(xs, ys, strict=True):
            if moved(float(x), float(y)) and abs(float(x) - float(y)) > late:
                found.append(f'{kind} {part} at {float(x)} h in {first.name}, {float(y)} h in {second.name}')
                break
    decided = sorted(
        {
            *(t for ts in first.decisions.values() for t in ts),
            *(t for ts in second.decisions.values() for t in ts),
        }
    )
    sampled = [time for time in times if compared(time)]
    if not sampled:
        return found
    at = [max([time, *(d for d in decided if not moved(float(d), float(time)))]) for time in sampled]
    xs, ys = first.reading(keys, at), second.reading(keys, at)
    errors = [answered.error(keys, at) for answered in (first, second) if answered.error is not None]
    for key in keys:
        for n, (time, x, y) in enumerate(zip(sampled, xs[key], ys[key], strict=True)):
            p, q = _number(x), _number(y)
            if p is not None and q is not None:
                bound = 2 * tol(key, p, q) + sum(error[key][n] for error in errors)
                if abs(p - q) > bound:
                    found.append(
                        f'{key} at {float(time)} h: {first.name} {p!r}, {second.name} {q!r} '
                        f'(by {abs(p - q):.3g}, more than {bound:.3g})'
                    )
                    break
            elif not (x == y or (isinstance(x, Unavailable) and isinstance(y, Unavailable))):
                found.append(f'{key} at {float(time)} h: {first.name} {x!r}, {second.name} {y!r}')
                break
    return found
