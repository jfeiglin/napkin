"""One run played through its checkpoints (docs/design/decisions.md, change 15): `Session`.

A session plays one run of a program under a configuration. It sets breakpoints at locations of the
compiled program (an event, a stage or a statement, for every occurrence or for one member or one
occurrence: `napkin/program/checkpoint.py`), runs to the first stop (`advance`), shows the checkpoint
(`view`: where the run stopped, in which occurrence, what runs next and the values that the caller
asks for, each in its declared unit with its label), makes the caller's edits there (`edit`) and goes
on, to the next stop or to the end. A member's title (`title "DC Water"`, docs/design/decisions.md, change 19) comes from
the side table, for a caller that names the member (`title`, `View.title`, `Shown.title`). The
engine stops, edits and resumes (`napkin/engine/timeline/checkpoints.py`) and checks each edit; it
knows no player and no permission.
What a stop shows, and which edits a person may make, is the caller's: `napkin play` is one caller.

**Saving.** `save` writes the checkpoint at which the session waits, with its edits, and `load`
goes on from it in a fresh process: the run is made again from the checkpoint's saved state, and
nothing before the stop runs again (`napkin/engine/timeline/saved.py`, docs/design/decisions.md,
change 39). A resumed run with no further edit gives the record of the run that did not stop, bit for
bit (`docs/language/numerics.md`, "Reproducibility"). A checkpoint of another program, of another
version of the engine or of another configuration is refused by name.

**What a stop shows.** The values at a stop are those of the checkpoint's state, and any other value
(a formula, a rate) is read from the record so far at the time of the stop (`napkin.engine.read`),
each in its declared unit: what the run committed before the stage that stopped, since a stage
commits only at its end. An edit made at the stop is listed with the stop (`View.edits`) and takes
effect as the run goes on: one before a stage commits at once, one before a statement joins its
stage. So are the draws that the stage made before the stop (`View.drawn`), which it makes again,
with the same keys, when it runs again.
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

from .engine.digest import engine_digest
from .engine.timeline import Plan, Run, dumps, loads, read
from .engine.timeline.plan import name_of
from .engine.timeline.record import declaration, key_of, unit_of
from .program import parts as p
from .program.artifact import Location, SideTable, program_digest
from .program.checkpoint import Checkpoint, CheckpointError, Edit, Stop
from .program.record import Entry

# The kinds of the values that a view shows by default: those that hold a number, a yes/no, an enum
# member, a text or a link, and not a collection or a distribution.
SHOWN = (p.INPUT, p.STATE, p.FORMULA, p.LINK)


@dataclass(frozen=True)
class Shown:
    """A value at a stop: its path, its value in its declared unit (a number, a yes/no, an enum member,
    a text, a link's member, or `Unavailable` with its reason), its unit (`''` for none), its label
    (None for none), whether an edit can change it (a live stored value), the members of its enum
    (None for a value of no enum), and the title of its member (of an occurrence's value, its
    receiver's; None for none and for a value of the root)."""

    path: str
    value: Any
    unit: str
    label: str | None
    editable: bool
    choices: tuple[str, ...] | None = None
    title: str | None = None


@dataclass(frozen=True)
class View:
    """A stop as a session shows it: the stop (why, the breakpoint, the location that the run stopped
    before, the occurrence and its member, the time, the round, its hit and the stage that runs again
    from its start), the place of that location in the source (None without a side table), the
    stages that run next in the round from the one that stopped, as (occurrence, stage), the values
    asked for, the edits made at this stop, the trace entries of the draws that the stage made
    before the stop (each with its value as the trace holds it), which it makes again with the same
    keys when it runs again, and the title of the stop's member (None for none, and in the setup)."""

    stop: Stop
    where: Location | None
    next: tuple[tuple[str, str], ...]
    values: tuple[Shown, ...]
    edits: tuple[Edit, ...]
    drawn: tuple[Entry, ...] = ()
    title: str | None = None


class Session:
    """One run of a program under a configuration, played through its checkpoints (see the module).

    `breakpoints` are where it stops; `table` is the program's side table (`napkin.program.artifact.SideTable`), which gives a location
    its place in the source and a value its label. An unknown location, or one in a trigger's body,
    is refused when the session is made (`CheckpointError`), and so is a part that the engine does not
    run (`Outside`), a formula that reads itself through a key where the plan meets it (a
    `SimulationError` of the kind `reads_itself`) and a configuration that the program cannot take.

    - `checkpoint`: the checkpoint at which the run waits, or None;
    - `record`: the record of the run once it reached its end, else None.
    """

    def __init__(self, program, configuration, breakpoints=(), *, table=None):
        self._begin(program, table, Run(Plan.of(program, configuration), tuple(breakpoints)), breakpoints)

    def _begin(self, program, table, run, breakpoints):
        self.program, self.table = program, table if table is not None else SideTable()
        self.breakpoints = tuple(breakpoints)
        self._run = run
        self.checkpoint = self.record = None

    @classmethod
    def restored(cls, program, checkpoint, *, configuration=None, table=None):
        """The session that goes on from a checkpoint of a run of `program`, in this process or
        another, waiting at its stop: the run is made again from its saved state. A checkpoint of
        another program or of another version of the engine is refused by name (`CheckpointError`),
        as `napkin.engine.resume` refuses it, and so is one of another configuration than
        `configuration` (when it is given), with the fields that differ."""
        if program_digest(program) != program_digest(checkpoint.program):
            raise CheckpointError('the checkpoint is of another program: the SHA-256 of its bytes differs')
        if engine_digest() != checkpoint.engine:
            raise CheckpointError(
                'the checkpoint was made by another version of the engine: resume it with that version'
            )
        if not checkpoint.saved:
            raise CheckpointError('the checkpoint holds no saved state of the engine')
        if configuration is not None and configuration != checkpoint.configuration:
            differ = [
                item.name
                for item in fields(configuration)
                if getattr(configuration, item.name) != getattr(checkpoint.configuration, item.name)
            ]
            raise CheckpointError(
                f'the checkpoint is of another run: it differs in its {" and ".join(differ)}'
            )
        session = cls.__new__(cls)
        run = Run.restored(Plan.of(program, checkpoint.configuration), checkpoint)
        session._begin(program, table, run, checkpoint.breakpoints)
        session.checkpoint = checkpoint
        return session

    @classmethod
    def load(cls, path, program, *, configuration=None, table=None):
        """The session that goes on from the checkpoint file at `path` (`save`), as `restored`. A
        file that is no checkpoint is refused (`CheckpointError`); one that cannot be read raises
        OSError."""
        checkpoint = loads(Path(path).read_bytes())
        return cls.restored(program, checkpoint, configuration=configuration, table=table)

    # ---- playing ----------------------------------------------------------------------------------

    @property
    def configuration(self):
        """The configuration of the run."""
        return self._run.plan.configuration

    def advance(self):
        """Go on to the next stop, from the start or from the stop at which the run waits, and give
        its checkpoint (also `checkpoint`); or None, once the run reached its end (`record`)."""
        if self.record is not None:
            raise CheckpointError('the run reached its end: no stop follows')
        found = self._run.resume() if self.checkpoint is not None else self._run.run()
        if isinstance(found, Checkpoint):
            self.checkpoint = found
            return found
        self.checkpoint, self.record = None, found
        return None

    def edit(self, path, value):
        """Give a live stored value a new value at the stop at which the run waits: `path` names it as
        the model does (`depot.request_pump#0.order`, or a record key), and `value` is in its declared
        unit (a number in that unit, an enum member by its name, a yes/no, a text). The engine checks
        it (a stored value, not a parameter or a built-in field of an occurrence, of its type and
        within its bounds, not of a finished occurrence) and refuses one that does not hold
        (`CheckpointError`), with nothing changed. Gives the checkpoint with the edit."""
        self._waiting()
        self.checkpoint = self._run.edit(key_of(self.program, path), value)
        return self.checkpoint

    def save(self, path):
        """Write the checkpoint at which the run waits, with its edits, to `path`
        (`napkin.engine.timeline.dumps`): whole or not at all, through a new file in the same
        folder. `load` goes on from it, in this process or another."""
        data = dumps(self._waiting())
        path = Path(path)
        handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f'.{path.name}.', suffix='.tmp')
        try:
            with os.fdopen(handle, 'wb') as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise

    def _waiting(self):
        if self.checkpoint is None:
            raise CheckpointError('the session waits at no stop')
        return self.checkpoint

    # ---- showing ----------------------------------------------------------------------------------

    def view(self, paths=None):
        """The stop at which the run waits (`View`), with the values of `paths` (each a path as the
        model names it), or by default the values of the stop's member and of its occurrence (of the
        root, in the setup) that hold a number, a yes/no, an enum member, a text or a link, without
        the built-in fields of the occurrence. A value that the checkpoint's state holds is read
        there; any other (a formula, a rate) from the record so far at the time of the stop. A path
        that names no value is a KeyError."""
        checkpoint = self._waiting()
        stop, state = checkpoint.stop, checkpoint.state
        keys = [key_of(self.program, path) for path in (self.shown_paths(stop) if paths is None else paths)]
        held = dict(state.values)
        readings = iter(
            read(checkpoint.record, self.program, [key for key in keys if name_of(key) not in held], [stop.t])
        )
        active = {occurrence.id: occurrence.active for occurrence in state.occurrences}
        values = []
        for key in keys:
            if name_of(key) in held:
                # The state holds canonical units, and a distribution in its own unit.
                value, (unit, scale) = held[name_of(key)], unit_of(self.program, key)
                if isinstance(value, int | float) and not isinstance(value, bool):
                    value = value / scale
            else:
                reading = next(readings)
                value, unit = reading.values[0], reading.unit
            values.append(self._shown(key, value, unit, active))
        edits = tuple(edit for edit in checkpoint.edits if edit.hit == stop.hit)
        drawn = tuple(
            entry
            for entry in checkpoint.record.entries('draw')
            if (entry.t, entry.round, entry.owner) == (stop.t, stop.round, stop.owner)
        )
        return View(
            stop, self.where(stop.at), state.pending, tuple(values), edits, drawn, self.title(stop.member)
        )

    def where(self, origin):
        """The place of a location in the source (`napkin.program.artifact.Location`: its kind, its
        file, line and column, its label), or None when the side table does not have it."""
        try:
            return self.table.location(origin)
        except KeyError:
            return None

    def title(self, owner):
        """The title of a member by its id, or of an occurrence's receiver (`depot.request_pump#0` is of
        `depot`), from the side table; None for none, and for the root (`''`)."""
        member = owner.rsplit('#', 1)[0].rpartition('.')[0] if '#' in owner else owner
        return self.table.title(member) if member else None

    def shown_paths(self, stop):
        """The paths that a view shows by default at a stop (see `view`)."""
        program = self.program
        if not stop.owner:
            return [value.name for value in program.root if value.kind in SHOWN]
        template = program.member(stop.member)[0]
        found = [f'{stop.member}.{value.name}' for value in template.values if value.kind in SHOWN]
        event = template.part(stop.owner.rsplit('#', 1)[0].rsplit('.', 1)[1])
        for value in (*event.params, *event.locals):
            if isinstance(value, p.Value) and value.kind in SHOWN:
                found.append(f'{stop.owner}.{value.name}')
        return found

    def _shown(self, key, value, unit, active):
        """A value at a stop as a view shows it (`Shown`)."""
        part, fixed = _declared(self.program, key)
        location = self.where(part.origin) if part is not None else None
        # A value of an occurrence that has not started, or that finished, takes no edit.
        live = active.get(key.owner, False) if '#' in key.owner else True
        editable = (
            isinstance(part, p.Value) and part.kind == p.STATE and not fixed and len(key.steps) == 1 and live
        )
        choices = None
        if isinstance(getattr(part, 'type', None), p.EnumType):
            choices = tuple(self.program.enum(part.type.enum).members)
        label = location.label if location is not None else None
        return Shown(name_of(key), value, unit, label, editable, choices, self.title(key.owner))


def _declared(program, key):
    """(the part of the program that declares the value at a key, `declaration`: a value, a solver's
    own unknown, the store of an endpoint or a ledger, a flow or a leg, the event of a built-in
    occurrence field, or None for a status display; whether it is a parameter or a built-in field of an occurrence,
    which its start gives). A key that names no value is a KeyError."""
    found = declaration(program, key)
    part = found.part if found.what != 'status' else None
    return part, found.what in ('parameter', 'builtin')


__all__ = ['Session', 'Shown', 'View']
