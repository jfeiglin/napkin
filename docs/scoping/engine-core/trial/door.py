"""The door of the trial core: `run` a program, `resume` a checkpoint, and `read` a record, with the types of
`napkin.engine`.

What the core does not hold raises `NotCovered`, with the name of the construct: never an answer. A program that the
plan refuses gives a record that failed at 0 h, as the present engine gives one.
"""

from __future__ import annotations

import gc

from napkin.engine import read
from napkin.engine.failures import InternalFault, Outside, SimulationError
from napkin.engine.timeline import Plan
from napkin.engine.timeline.record import requested, stored
from napkin.engine.timeline.run import refused
from napkin.program.checkpoint import Checkpoint, Occurrence, State, Trigger
from napkin.program.record import ChangeHistory, Curve, Entry, History, Key, Manifest, Piece, Record

from . import NotCovered
from .emit import MISSING
from .moment import Run
from .state import Breaks, Paused, restore

ENGINE = 'trial'  # the name of this engine in a checkpoint

__all__ = ['NotCovered', 'read', 'resume', 'run', 'started']


def run(program, configuration, breakpoints=()):
    """One run of a program to its horizon: its record, or the checkpoint of the first breakpoint that stops it."""
    breaks = Breaks(breakpoints) if breakpoints else None
    try:
        made = started(program, configuration, breaks)
    except (Outside, SimulationError, InternalFault) as refusal:
        return refused(configuration, refusal)
    return finished(made)


def started(program, configuration, breaks=None):
    """A run with its link, at 0 h. What the link makes lives as long as the run, and the search for garbage in
    it took a quarter of the time of a program with 3,000 places. So it waits until the link is made, and then
    leaves these objects out (`gc.freeze`) until the run ends."""
    collects = gc.isenabled()
    gc.disable()
    try:
        made = Run(Plan.of(program, configuration), breaks)
        gc.freeze()
    finally:
        if collects:
            gc.enable()
    if breaks is not None:
        breaks.run = made
    return made


def resume(program, checkpoint):
    """Go on with a checkpoint: its record, or the next checkpoint."""
    breaks = Breaks(checkpoint.breakpoints, checkpoint.edits, checkpoint.stop.hit)
    return finished(restore(started(program, checkpoint.configuration, breaks), checkpoint.saved))


def finished(made):
    """Run to the end, or to the next stop."""
    try:
        made.go()
        return record(made)
    except Paused as pause:
        return paused(made, pause)
    finally:
        gc.unfreeze()


def paused(made, pause):
    """The checkpoint of a stop. The run was at the start of the stage when it was saved."""
    stop, breaks = pause.stop, made.breaks
    before = restore(started(made.plan.program, made.configuration, Breaks(breaks.breakpoints)), pause.saved)
    details = ('breakpoint', stop.breakpoint.at), ('hit', stop.hit), ('next', stop.next)
    entry = Entry(stop.t, stop.round, 'pause', stop.at, stop.owner, details)
    return Checkpoint(
        made.plan.program,
        ENGINE,
        made.configuration,
        breaks.breakpoints,
        stop,
        state(before),
        record(before, entry),
        breaks.edits,
        pause.saved,
    )


def state(made):
    """The logical state of a run at a stop: what a person reads and edits."""
    cells, values = made.cells, []
    for i, name in enumerate(cells.names):
        if name is not None and '|' not in name and i not in cells.cell and i not in cells.rates and i:
            values.append((name, None if cells.pull(i) is MISSING else cells.V[i]))
    occurrences = tuple(
        Occurrence(
            o.id, o.kind.member, o.kind.event.name, cells.V[o.base + o.kind.started], o.step, o.due,
            o.gate is not None, not o.done,
        )
        for mine in made.occurrences.values()
        for o in mine
    )  # fmt: skip
    phase = made.phase
    pending = tuple((o.id, o.kind.steps[o.step].origin) for o in phase.queue[phase.k :]) or (('', 'setup'),)
    triggers = tuple(Trigger(q.rule.key, q.armed, q.at, q.fired) for q in made.triggers)
    return State(tuple(values), occurrences, pending, triggers)


def record(made, pause=None):
    """The record of a run from its log."""
    plan, cells, log, histories = made.plan, made.cells, made.log, []
    definitions = {
        name for _, _, _, _, _, details in log.trace for k, v in details if k == 'defines' for name, _ in v
    }
    keys = {}  # {slot: the key of a value of an occurrence}
    for o in made.framed.values():
        for k, tail in enumerate(o.kind.tails):
            key = o.kind.keys[k]
            keys[o.base + k] = Key(o.id, key.steps if key else tuple(tail[1:].split('.')))
    for i, rows in log.whole().items():
        name, key = cells.names[i], keys.get(i)
        if key is None:
            value = plan.values.get(name)
            if value is None or value.key is None or not (stored(plan, name) or name in definitions):
                continue
            key = value.key
        elif '|' in name:
            continue
        pieces = tuple(map(piece, rows))
        if i in cells.elapsed:
            histories.append(ChangeHistory(key, pieces, (rows[0][0], *log.changes.get(i, ()))))
        else:
            histories.append(History(key, pieces))
        if i in log.external:
            ledger = tuple(Piece(t, v) for t, v in dict(log.external[i]).items())
            histories.append(History(Key(key.owner, (*key.steps, 'external')), ledger))
    # An entry of a component at a contact can come before those of the moments up to there.
    trace = [Entry(*row) for row in sorted(log.trace, key=lambda row: row[0])]
    failure = None
    if log.failure is not None:
        words, kind, details = log.failure
        turn = made.phase.round if made.phase else 1
        failure = Entry(made.now, turn, 'failure', '', '', (('message', words), ('kind', kind), *details))
    trace += [entry for entry in (failure, pause) if entry is not None]
    request = made.configuration.request
    manifest = Manifest(
        request.horizon,
        request.everything,
        request.keys,
        tuple(sorted(plan.comparison_scales.items())),
        check_times=(0.0,),
        method=made.configuration.method,
        numerics=made.configuration.numerics,
    )
    found = requested(Record(manifest, tuple(histories), tuple(trace), failure), plan.program)
    if sum(len(history.pieces) for history in found.histories) > request.pieces:
        raise NotCovered('a record past its budget of pieces')
    return found


def piece(row):
    """The piece of a row of the log (`state.Log`)."""
    if len(row) == 4:
        t, v, length, series = row
        return Piece(t, v, 0, Curve(length, series))
    return Piece(*row)
