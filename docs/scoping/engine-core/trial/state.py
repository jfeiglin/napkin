"""The log of a run, its state as data, and its breakpoints.

**The log** keeps what the record needs: the pieces of each slot, the trace, and the times of the changes. A piece is
plain data: a time and a value, and for one that moves its rate, or the Chebyshev series of the step.

**The state** of a run is the content of the objects of `classes` and of the four parts of the run (`PARTS`). What the
link of the program and of the kinds of occurrence makes is not in it: a resumed run links again in the same order
(`Run.story`), and the state names each part by its number (`cells.Linked`). So the state is a table of objects, each
with its fields, in canonical bytes (`napkin.program.canonical`).

**A breakpoint** stops a run before a stage or a statement. The state is that of the start of the stage, and the
resumed run does the stage again: its draws are keyed, so they are the same.
"""

from __future__ import annotations

import math
from collections import Counter
from functools import partial
from types import SimpleNamespace

import numpy as np
from scipy.integrate import DOP853, Radau
from scipy.integrate._ivp.base import ConstantDenseOutput
from scipy.integrate._ivp.radau import RadauDenseOutput
from scipy.integrate._ivp.rk import Dop853DenseOutput

from napkin.engine.timeline.checkpoints import Breaks as Checks
from napkin.engine.timeline.plan import name_of
from napkin.engine.timeline.run import Run as Engine
from napkin.engine.timeline.saved import KINDS
from napkin.program.canonical import decode, value_bytes
from napkin.program.checkpoint import CheckpointError, Stop
from napkin.program.record import Key

from . import NotCovered, jets
from .emit import MISSING, Held
from .pools import summed


class Log:
    """What a run did. `pieces` gives for each slot rows (time, value), (time, value, rate), or (time, value,
    length, series)."""

    def __init__(self, run):
        self.run = run
        self.pieces, self.trace, self.changes, self.external, self.failure = {}, [], {}, {}, None

    def put(self, i, row):
        """A piece begins: it takes the place of those of the same time."""
        rows = self.pieces.setdefault(i, [])
        while rows and rows[-1][0] >= row[0]:
            rows.pop()
        if len(row) > 2 or not rows or len(rows[-1]) > 2 or not same(rows[-1][1], row[1]):
            rows.append(row)

    def write(self, i, t, v):
        """Slot i holds v from t on."""
        if v is not MISSING and self.run.cells.names[i] is not None:
            self.put(i, (t, v))

    def change(self, i, t):
        """A commit changed slot i."""
        if i in self.run.cells.elapsed:
            self.changes.setdefault(i, []).append(t)

    def step(self, component, a, b):
        """The levels and the rates of a component moved from a to b by its present step."""
        if component.line is not None:
            line = component.line
            for k in line.new:
                y, d = line.y[k], line.d[k]
                self.put(component.logged[k], (line.since[k], y, d) if d else (line.since[k], y))
            for i in line.turned:
                self.put(i, (a, line.rates[i]))
            line.new, line.turned = {}, {}
            return
        length = component.full - component.start
        for slots, c in ((component.logged, component.levels), (component.outputs, component.values)):
            flat = np.ptp(c, axis=0) <= 1e-14 * np.maximum(np.abs(c[0]), 1e-300)
            series = (jets.SERIES @ c).T.tolist()
            for i, still, row, v in zip(slots, flat.tolist(), series, c[0].tolist()):
                self.put(i, (a, v) if still else (a, v, length, tuple(row)))

    def last(self, component):
        """The levels and the rates at the end of the run."""
        cells = self.run.cells
        for i in (*component.own, *component.outputs):
            if cells.stamp[i] == cells.epoch:
                self.write(i, self.run.now, cells.V[i])

    def whole(self):
        """The pieces of each slot, those of a pool (`pools.py`) from those of its parts."""
        found, parts = {}, {}
        for i, rows in self.pieces.items():
            if i.__class__ is tuple:
                parts.setdefault(i[0], []).append(rows)
            else:
                found[i] = rows
        for i, some in parts.items():
            found[i] = summed(found[i], some, self.run.now)
        return found


def same(a, b):
    """Whether two values are the same, bit for bit."""
    if a.__class__ is not b.__class__ or a != b:
        return False
    return a.__class__ is not float or math.copysign(1, a) == math.copysign(1, b)


# ---- breakpoints ------------------------------------------------------------------------------------------------


class Paused(Exception):
    """A run stops at a breakpoint: its `Stop`, and its state."""

    def __init__(self, stop, saved):
        super().__init__(stop.at)
        self.stop, self.saved = stop, saved


class Breaks:
    """The breakpoints of a run, its hits, and the edits that a person made at its stops. The first `passing` hits
    pass, each with its edits."""

    def __init__(self, breakpoints, edits=(), passing=0):
        self.breakpoints, self.edits, self.passing = tuple(breakpoints), tuple(edits), passing
        self.at = {}
        for breakpoint in self.breakpoints:
            self.at.setdefault(breakpoint.at, []).append(breakpoint)
        self.run, self.hits, self.next, self.saved = None, 0, '', None

    def begin(self, origin, others=()):
        """A stage or the setup starts: its state is kept where a breakpoint can stop it."""
        self.next = origin
        needed = any(at.startswith(origin) or at in others for at in self.at)
        self.saved = save(self.run) if needed else None

    def setup(self):
        self.begin('setup')

    def stage(self, o, step):
        """A stage is due: a breakpoint at it, or at its event where it is the first step, stops it."""
        places = (step.origin, o.kind.event.origin) if o.step == 0 else (step.origin,)
        self.begin(step.origin, places)
        for at in places:
            if self.meets(at, step.origin, o.id, o.kind.member):
                self.run.record()
                return

    def statement(self, origin, b):
        """A statement of a stage or of the setup is about to run."""
        if origin in self.at:
            o = self.run.framed.get(b) if self.run.kind is not None else None
            self.meets(origin, origin, o.id if o else '', o.kind.member if o else '')

    def meets(self, at, place, owner, member):
        """A hit, where a breakpoint `at` is for this owner: it passes, or it stops the run."""
        run = self.run
        for breakpoint in self.at.get(at, ()):
            if breakpoint.owner not in ('', owner, member):
                continue
            self.hits += 1
            now, turn = run.now, run.phase.round
            stop = Stop('breakpoint', breakpoint, place, owner, member, now, turn, self.hits, self.next)
            if self.hits > self.passing:
                raise Paused(stop, self.saved)
            for edit in self.edits:
                if edit.hit == self.hits:
                    self.edit(stop, edit)
            return True
        return False

    def edit(self, stop, edit):
        """A person gives a stored value another value."""
        run, cells = self.run, self.run.cells
        name = name_of(edit.target) if isinstance(edit.target, Key) else edit.target
        i = next((i for i, found in enumerate(cells.names) if found == name), None)
        if i is None or i in cells.cell or i in cells.rates:
            raise CheckpointError(f'{name}: an edit changes a stored value')
        if name not in run.plan.values:
            raise NotCovered('an edit of a value of an occurrence that the run made')
        old = cells.pull(i)
        # The rules of today's engine for an edit, over what they read of a run.
        there = SimpleNamespace(
            plan=run.plan,
            present=lambda _: old,
            bounds={name: cells.bounds[i]},
            stock_state=SimpleNamespace(bounds=lambda _: cells.bounds[i]),
            occurrences=SimpleNamespace(frozen=lambda _: None),  # `Checkpoint.edit` refuses these
        )
        there.range_endpoint = partial(Engine.range_endpoint, there)
        _, v = Checks.checked(SimpleNamespace(run=there), edit)
        cells.put(i, v)
        new = cells.V[i]
        details = ('breakpoint', stop.breakpoint.at), ('target', name), ('old', old), ('new', new)
        run.entry('edit', stop.at, stop.owner, details)
        if i in run.network.met:
            rows = run.log.external.setdefault(i, [])
            rows.append((run.now, (rows[-1][1] if rows else 0.0) + new - old))


# ---- the state as data ------------------------------------------------------------------------------------------

# The fields of the parts of a run that its state holds; the link makes the others again.
PARTS = {
    'run': (
        'now', 'again', 'owner', 'phase', 'begun', 'stages', 'steps', 'hits', 'timers', 'kinds', 'occurrences',
        'framed', 'active', 'waiting', 'made', 'selecting', 'watches', 'free', 'todo', 'retry', 'count',
        'flows', 'story',
    ),
    'cells': (
        'V', 'names', 'bounds', 'scales', 'moving', 'stamp', 'slot', 'cell', 'readers', 'stale', 'epoch', 'now',
        'home', 'rates', 'legs', 'users', 'watching', 'look', 'dirty', 'touched', 'polled', 'folds', 'members', 'meet',
        'elapsed', 'changed_at', 'frames', 'groups', 'framed', 'indexes',
    ),
    'network': ('ends', 'ranks', 'met', 'components', 'made', 'new', 'left', 'count', 'pools', 'whole'),
    'log': ('pieces', 'trace', 'changes', 'external'),
}  # fmt: skip
# What a restored object makes again when it needs it: {its class: {the field: its value until then}}.
AGAIN = {
    'Component': {
        'guards': None,
        'came': None,
        'loud': None,
        'reached': None,
        'found': None,
        'heard': None,
        'refusal': None,
        'proof': None,
        'sharers': None,
        'floors': None,
        'louds': None,
        'nets': None,
        'shown': None,
        'reaching': None,
        'legged': None,
        'carried': None,
        'served': None,
        'columns': None,
        'gapped': None,
        'gapping': None,
        'models': None,
        'far': None,
        'fits': None,
        'legged_at': None,
        'margins': None,
        'moved': None,
        'ready': None,
    },
    'Arm': {'arrays': None, 'last': None},
    'FlowSet': {'state': lambda: (0, None)},
    'LocalSet': {'state': lambda: (0, None), 'parts': dict},
    'Sharing': {'plans': dict, 'islands': dict, 'proofs': dict, 'units': dict, 'network': None, 'last': None},
    'Watch': {'checks': None},
    'DecidedSet': {'layouts': dict, 'walks': list, 'follows': None, 'last': None, 'margin': None},
}
DOP853_FIELDS = ('t_old', 't', 'y', 'f', 'h_abs', 'h_previous', 'y_old', 'status', 'max_step')
RADAU_FIELDS = (
    't_old', 't', 'y', 'f', 'h_abs', 'h_abs_old', 'error_norm_old', 'y_old', 'status', 'J', 'jac_factor',
    'current_jac', 'LU_real', 'LU_complex', 'Z', 'max_step',
)  # fmt: skip
DENSE = Dop853DenseOutput, RadauDenseOutput, ConstantDenseOutput


def classes():
    """The classes of the objects that a state holds, by name."""
    from . import allocate, arms, cells, component, decide, flows, lines, moment, pools, rests, watch

    found = (
        cells.Member, cells.Group, cells.Asked, cells.Fold, cells.Choiceless, cells.HeldFold, cells.HeldTable, cells.HeldRace, flows.Connection,
        flows.Flow, flows.FlowSet, flows.Item, lines.Lines, component.Component, allocate.Sharing,
        allocate.Web, allocate.Unit, allocate.Members, arms.Arm,
        moment.Occurrence, moment.Phase, watch.Watch, decide.Decision, decide.DecidedSet, decide.LocalSet, decide.Active,
        allocate.Rank, pools.Pool, rests.Rest, rests.Block, rests.Ladder,
    )  # fmt: skip
    return {kind.__name__: kind for kind in found}


def parts_of(run):
    return {'run': run, 'cells': run.cells, 'network': run.network, 'log': run.log}


def fields_of(value):
    """The names of the fields of an object, in their order."""
    slots = getattr(type(value), '__slots__', None)
    return sorted(k for k in slots if hasattr(value, k)) if slots else sorted(value.__dict__)


class Writer:
    """Turns the objects of a run into a table of plain data."""

    def __init__(self, run):
        from .cells import Linked, MemberTest

        self.linked, self.test = Linked, MemberTest
        self.known = {id(part): ('part', name) for name, part in parts_of(run).items()}
        self.known[id(run.numerics)] = 'part', 'numerics'
        self.classes, self.table, self.waiting = classes(), [], []

    def data(self, v):
        """The data of a value: a number or a text as it is, a list as a list, and all else as a tuple with its
        kind first."""
        kind = v.__class__
        if v is None or kind in (bool, int, float, str):
            return v
        if v is MISSING:
            return ('missing',)
        if kind is tuple:
            return ('tuple', *map(self.data, v))
        if kind is list:
            return [self.data(x) for x in v]
        if kind in (dict, Counter):
            return (kind.__name__, *((self.data(k), self.data(x)) for k, x in v.items()))
        if kind is set:
            return ('set', *sorted(v))
        if id(v) in self.known:
            return self.known[id(v)]
        if isinstance(v, self.linked):
            return 'linked', v.number
        if kind is Held:
            number, moves, banded = v.origin
            return 'held', number, self.data(moves), banded
        if kind is self.test:
            return 'test', self.data(v.origin)
        if kind in (DOP853, Radau):
            names = DOP853_FIELDS if kind is DOP853 else RADAU_FIELDS
            sol = self.data(v.sol) if kind is Radau else None
            return 'solver', kind is DOP853, self.data(tuple(getattr(v, k) for k in names)), sol
        if kind in DENSE:
            last = {0: ('y_old', 'F'), 1: ('y_old', 'Q'), 2: ('value',)}[DENSE.index(kind)]
            return ('dense', DENSE.index(kind), v.t_old, v.t, *(getattr(v, k) for k in last))
        if kind.__name__ in self.classes:
            found = self.known[id(v)] = 'object', len(self.table)
            self.table.append(None)
            self.waiting.append(v)
            return found
        return 'value', v  # a number of numpy, an array, a distribution

    def objects(self):
        """(the class, the fields) of each object that the data so far names, and of those that these name."""
        done = 0
        while done < len(self.waiting):
            v = self.waiting[done]
            again = AGAIN.get(type(v).__name__, {})
            row = tuple((k, self.data(getattr(v, k))) for k in fields_of(v) if k not in again)
            self.table[done] = type(v).__name__, row
            done += 1
        return tuple(self.table)


def save(run):
    """The state of a run in canonical bytes."""
    writer = Writer(run)
    parts = tuple(
        (name, tuple((k, writer.data(getattr(part, k))) for k in PARTS[name]))
        for name, part in parts_of(run).items()
    )
    triggers = tuple(
        (q.armed, q.at, q.fired, writer.data(q.test), writer.data(q.reset)) for q in run.triggers
    )
    checks = tuple(writer.data(watch) for _, watch in run.checks)
    hits = run.breaks.hits if run.breaks else 0
    return value_bytes((hits, parts, triggers, checks, writer.objects()))


class Loader:
    """Makes the objects of a run again from the table of `Writer`."""

    def __init__(self, run, table):
        self.run, self.cells, self.table = run, run.cells, table
        self.parts = {**parts_of(run), 'numerics': run.numerics}
        kinds = classes()
        self.made = [kinds[name].__new__(kinds[name]) for name, _ in table]

    def fill(self):
        """Give each object its fields. The solvers come last: SciPy makes one from a whole component."""
        solvers = []
        for one, (name, row) in zip(self.made, self.table):
            for k, make in AGAIN.get(name, {}).items():
                setattr(one, k, make() if callable(make) else make)
            for k, v in row:
                if v.__class__ is tuple and v[0] == 'solver':
                    solvers.append((one, v))
                    one.solver = None
                else:
                    setattr(one, k, self.value(v))
        for component, v in solvers:
            component.solver = self.solver(component, v)

    def value(self, v):
        if v.__class__ is list:
            return [self.value(x) for x in v]
        if v.__class__ is not tuple:
            return v
        what, *rest = v
        if what == 'tuple':
            return tuple(map(self.value, rest))
        if what in ('dict', 'Counter'):
            found = {self.value(k): self.value(x) for k, x in rest}
            return found if what == 'dict' else Counter(found)
        if what == 'dense':
            return DENSE[rest[0]](*rest[1:])
        return {
            'missing': lambda: MISSING,
            'set': lambda: set(rest),
            'part': lambda: self.parts[rest[0]],
            'linked': lambda: self.cells.linked[rest[0]],
            'held': lambda: self.cells.linked[rest[0]].held(self.value(rest[1]), rest[2]),
            'test': lambda: self.cells.test_of(self.value(rest[0])),
            'object': lambda: self.made[rest[0]],
            'value': lambda: rest[0],
        }[what]()

    def solver(self, component, v):
        """A solver of SciPy that goes on where the saved one was. Its constructor asks for rates, which it does not
        need."""
        _, explicit, data, sol = v
        found = dict(zip(DOP853_FIELDS if explicit else RADAU_FIELDS, self.value(data)))
        n, scale = component.numerics, component.scale if component.stocks else np.ones(1)
        atol, y = n.atol_factor * scale, np.array(found['y'], dtype=float)
        component.asleep = True
        make = DOP853 if explicit else Radau
        made = make(component.field, 0.0, y, n.horizon, rtol=n.rtol, atol=atol, first_step=n.horizon)
        component.asleep = False
        for k, x in found.items():
            setattr(made, k, x)
        if not explicit:
            made.sol = self.value(sol)
        return made


def restore(run, saved):
    """Bring a run that has only its link to a saved state."""
    hits, parts, triggers, checks, table = decode(saved, KINDS)
    cells, parts = run.cells, {name: dict(rows) for name, rows in parts}
    blank = Loader(run, ())
    for what, size, *rest in blank.value(parts['run']['story']):
        while len(cells.V) < size:
            cells.add(None, MISSING)
        if what == 'late' and rest[0] in cells.slot:  # an earlier one of these made it
            continue
        run.telling = False
        cells.late(rest[0]) if what == 'late' else run.remake(*rest)
        run.telling = True
    loader = Loader(run, table)
    loader.fill()
    for name, part in parts_of(run).items():
        for k in PARTS[name]:
            setattr(part, k, loader.value(parts[name][k]))
    for trigger, (armed, at, fired, test, reset) in zip(run.triggers, triggers):
        trigger.armed, trigger.at, trigger.fired = armed, at, fired
        trigger.test, trigger.reset = loader.value(test), loader.value(reset)
    for i, (definition, b, _) in cells.cell.items():  # what a group reads changes in its place
        cells.cell[i] = definition, b, definition.reads(b)
    run.checks = [(rule, loader.value(watch)) for (rule, _), watch in zip(run.checks, checks)]
    if run.breaks is not None:
        run.breaks.hits = hits
    return run
