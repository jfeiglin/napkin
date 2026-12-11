"""The state of a run as data, and the run made again from it (docs/design/decisions.md, change 15).

A checkpoint (`napkin/program/checkpoint.py`) holds, beside the logical state that a caller reads,
the state of the engine at the stop (`save`). A fresh process makes the run again from it
(`restore`) and goes on from there: nothing before the stop runs twice. Everything that the future
of a run reads is here, or is made again from what is here by the same code:

- **the plan**: the program's plan, made again (`Plan.of`); each occurrence that the run declared,
  declared again in the order of creation from its id, its arguments, its start and its references
  (`RunPlan.declare_occurrence`), which binds its statements as the live run bound them; then what else
  the run changed of the plan, as data (`RunPlan.run_state`): the definitions and allocations of commits,
  the connections present at the endpoints whose flows change, and the stores that move.
- **the run**: the values that it holds, their bounds, sizes and scales, the frozen formulas, the
  books of the stocks (`books.Books`: the residue of each stock, and where the books last read each
  level; the level of a stock is its method's, in the state of its way), the
  times of the changes that `elapsed` reads, what the round in progress wrote and changed, the next
  moment that it knows and the time; the record so far as the recorder holds it (the pieces of
  each value and the trace); the draws of the stage that stopped, and the hits and edits of the
  breakpoints. A stop in the opening stages also keeps the published numeric rates and results and
  the direct store levels at the moment. Its recorder includes the incoming prefix. The saved
  changes to the ways' physical states install that prefix after the held stages commit;
- **the occurrences** (where each waits, the steps due, the delays that wait for the round's
  settling), **the triggers** (armed, rearm, firings) and **the moment** (its round, the stages held);
- **the ways**: each connected set by its id and level; each instance by its method (`ways.WAYS`),
  the ids of its live sets and its state (`Way.state`): the arguments of its constructor, then each
  path that its class declares saved, with its value (the course of each of its sets, `Way.course`,
  too); and each declared solver's program and basis (`solve.Solver`) with its last problem (a
  digest) and answer;
- **the predictions** that the run keeps (`Triggers.saved`): each with its condition, the time from
  which it searched, what it found of each comparison, and what it read (the names, and the course
  of each set of the ways). The restore loads them last (`Triggers.load`), and makes no
  prediction: what each read holds from there as the stamps, the plan and the ways of the process
  give it, so the run that resumes keeps the predictions that the run that did not stop keeps.

At each moment, each way that moves books its step through the moment, and its solver stops. A step or
a segment that goes on past the band of the moment, with no contact of its set in that band
(`MovingTransfers.outlasts`), keeps the rest, with the decision of its segment, as plain data
(`Sparse.kept`, `MovingDeclared.kept`), and the next step starts a new solver at its end; any other
step ends at the moment, and the next step starts a new solver there. The new solver starts from the
state of the step (`way.MovingTransfers`: the time, the levels, the first step of the next solver, the
evaluations, the count of the stall rule, the held comparisons; `continuous/loop.py`). A checkpoint
saves that state and the step that a way keeps, and a restored way starts its solvers from them, so the
live run and the restored run make the same steps (change 39).
A declared solver makes a fresh HiGHS instance for each solve, from the basis that it holds as data
(`solve.Solver`), so a restored solver answers as the solver that did not stop. After a restore, the
engine processes the sets in the same order (`moment.Moment.settle`). A way is made again by its constructor from its arguments and
its saved state (`_made`); what its class declares derived, the constructor and `Way.restored` make
again from that state. The instances of the family and of the lines hold the rows of sets that left
them, and a restored instance holds the same rows, so each leg in its saved amounts has its row
again. Caches are made again as the run reads.

The state is a tuple of parts, each a tuple of (name, value) fields, and `save` gives it in canonical
bytes (`napkin/program/canonical.py`), the one serializer of napkin: each value as it is, of its own
type (a number of numpy, an array, a collection, a node, a record of the program's contract, a
connected set, the asks of a set), and the objects that hold the amounts of the legs of a way by
their attributes (`OBJECTS`). `restore` reads the bytes back (`KINDS`), and refuses bytes of another
shape by the name of the part or the field that differs (`_parts`).
"""

from __future__ import annotations

import heapq
from copy import copy, deepcopy

from ...core.errors import ExpressionError
from ...program.artifact import RECORDS
from ...program.canonical import Malformed, decode, named, value_bytes
from ..continuous.transfers import ClockLeg, HeldAmounts, MovingAmounts
from ..failures import SimulationError
from ..solve.solver import Basis
from .network import Asked
from .occurrences import Live
from .plan import Connected
from .reads import Held
from .ways import WAYS

_ERRORS = {
    kind.__name__: kind
    for kind in (
        ExpressionError,
        ArithmeticError,
        ZeroDivisionError,
        ValueError,
        LookupError,
    )
}

# The objects that hold the amounts of the legs of a way (`continuous/transfers.py`), which the state of
# a way holds by their attributes: a restored one has the same attributes.
OBJECTS = (HeldAmounts, MovingAmounts, ClockLeg)
# The classes that the saved state holds: the records of the program's contract, the connected sets
# and the asks of the ways, and the objects above.
KINDS = named(*RECORDS.values(), Connected, Asked, *OBJECTS)


def _bytes(value):
    """The canonical bytes of a value of the saved state."""
    return value_bytes(value, OBJECTS)


# The parts of a state, in their order (`_state`): `restore` refuses a state of another shape by name
# (`_parts`).
PARTS = (
    'plan',
    'run',
    'recorder',
    'draws',
    'breaks',
    'occurrences',
    'triggers',
    'moment',
    'ways',
    'predictions',
)


def decoded(saved):
    """The state that the bytes of `save` hold, as data (see the module)."""
    return decode(saved, KINDS)


class _Fields(dict):
    """The fields of a part of a state, by name: one that the part lacks is `Malformed`, by its name and
    the part's, when the restore reads it."""

    def __init__(self, part, fields):
        super().__init__(fields)
        self.part = part

    def __missing__(self, name):
        raise Malformed(f'the part {self.part} of a state has no field {name}')


def _parts(saved, triggers):
    """{part: its fields (`_Fields`), or for the triggers their entries} of the bytes of a state. The
    state must hold the parts of `PARTS` in their order, each a tuple of (name, value) fields, and the
    triggers an entry for each of the `triggers` of the plan: bytes of another shape are `Malformed`,
    by the name of what differs."""
    found = decoded(saved)
    if not (isinstance(found, tuple) and all(isinstance(part, tuple) and len(part) == 2 for part in found)):
        raise Malformed(f'a state is a tuple of the parts {", ".join(PARTS)}, each a (name, value) pair')
    names = tuple(name for name, _ in found)
    if names != PARTS:
        raise Malformed(
            f'a state has the parts {", ".join(PARTS)}, in this order, not {", ".join(map(str, names))}'
        )
    parts = {}
    for name, value in found:
        if name == 'triggers':
            if not (isinstance(value, tuple) and len(value) == triggers):
                raise Malformed(
                    f'the part triggers of a state holds an entry for each of the {triggers} triggers'
                )
            parts[name] = value
        elif name == 'predictions':
            if not (
                isinstance(value, tuple) and all(isinstance(each, tuple) and len(each) == 2 for each in value)
            ):
                raise Malformed('the part predictions of a state holds a (key, prediction) entry for each')
            parts[name] = value
        elif isinstance(value, tuple) and all(isinstance(each, tuple) and len(each) == 2 for each in value):
            parts[name] = _Fields(name, value)
        else:
            raise Malformed(f'the part {name} of a state is a tuple of (name, value) fields')
    return parts


# ---- data of engine records -----------------------------------------------------------------------


def _pairs(mapping):
    return tuple(mapping.items())


def _published(published):
    """The answers that the ways published, as data: a number, or the failure that a publication
    holds (`reads.Held`) as its error (`_captured`)."""
    return tuple(
        (name, _captured(found.problem) if type(found) is Held else found)
        for name, found in published.items()
    )


def _unpublished(data):
    """What `_published` saved."""
    return {name: Held(_uncaptured(found)) if type(found) is tuple else found for name, found in data}


def _captured(found):
    """A value that a delay captured, or the error that reading it raised, as data (a failure with its
    kind)."""
    if isinstance(found, SimulationError):
        return ('error', type(found).__name__, str(found), found.kind)
    if isinstance(found, Exception):
        return ('error', type(found).__name__, str(found))
    return ('value', found)


def _uncaptured(data):
    """What `_captured` saved. An error of a type that `_ERRORS` does not name is a failure: of its
    kind, or `evaluation`."""
    if data[0] != 'error':
        return data[1]
    if data[1] in _ERRORS:
        return _ERRORS[data[1]](data[2])
    if len(data) > 3:
        return SimulationError(data[2], kind=data[3])
    return SimulationError(data[2], kind='evaluation')


# ---- save ---------------------------------------------------------------------------------------------


def at_stop(run):
    """Project the incoming record and physical end states into checkpoint data. The checkpoint
    records from a projection of the recorder, so a pause leaves the run's own histories as they
    were, and the live ways keep their pending segments. A projection of the run holds tables of
    values of its own (`Run.projected`), so it writes none of the run. A restored run installs the
    end states after its held stages."""
    if run.saved_arrival is not None:
        return run.recorder.projection(), run.saved_arrival
    # A later round can stop after the transfers were booked but before the
    # corresponding histories were requested. Only the checkpoint needs those pieces. A way that the
    # moment leaves as it is (`Way.stands`) has booked no further, and has no cut.
    if not run.arriving and not any(
        not way.records_on_arrival and way.pending is not None and way.t < run.now and not way.stands(run.now)
        for way in run.ways.instances
    ):
        recorder = run.recorder.projection()
        run.ways.project(recorder, run.now)
        return recorder, None
    projected = run.projected()  # the tables of its values are its own (`Run.projected`)
    projected.stock_state = copy(run.stock_state)
    projected.stock_state.run = projected
    projected.stock_state.openings = dict(run.stock_state.openings)
    projected.stock_state.ranges = dict(run.stock_state.ranges)
    projected.stock_state.ends = dict(run.stock_state.ends)
    projected.recorder = recorder = run.recorder.projection(projected)
    projected.moved = set(run.moved)
    memo = {
        id(run): projected,
        id(run.plan): run.plan,
        id(run.plan.units): run.plan.units,
        id(run.recorder): recorder,
    }
    for solver in run.ways.kept.values():
        memo[id(solver)] = solver  # the cut uses the prepared prefix; no solve is committed
    for way in run.ways.instances:
        if way.solver is not None:
            memo[id(way.solver)] = way.solver  # pending dense output is read; Radau takes no step
        if (not way.moves and not any(way.timing_events(run.clock.reach(run.now)))) or way.stands(run.now):
            memo[id(way)] = way  # a line with no due bound, or a way that the moment leaves, has no cut
    ways = projected.ways = run.ways.projection(projected, memo)
    projected.arrival_limits = {memo[id(way)]: end for way, end in run.arrival_limits.items()}
    projected.finish_arrival()
    for way in ways.instances:
        if not way.records_on_arrival and not way.stands(run.now):
            way.cut(run.now)  # the observation booked its step (`Ways.observe`)
    deltas = []
    levels = {}
    for k, (live, preview) in enumerate(zip(run.ways.instances, projected.ways.instances, strict=True)):
        if live is preview:
            continue
        before = {path: _bytes(value) for path, value in _instance(live)[2]}
        delta = tuple((path, value) for path, value in _instance(preview)[2] if _bytes(value) != before[path])
        if delta:
            deltas.append((k, delta))
        if live.moves:
            levels.update((name, live.accepted_level(name, run.now)) for name in live.stores)
    return recorder, (tuple(deltas), tuple(sorted(projected.moved - run.moved)), _pairs(levels))


def _books(books):
    """The books of the stocks as data (`books.Books`): the residue of each stock, where the books
    last read each level and its legs, the levels at which the next instances start their stocks,
    and the last contacts placed."""
    decided = books.decided
    return (
        ('residues', _pairs(books.residues)),
        ('marks', tuple((name, tuple(mark)) for name, mark in books.marks.items())),
        ('starts', _pairs(books.starts)),
        ('decided', None if decided is None else (decided[0], _pairs(decided[1]))),
    )


def save(run, recorder, arrival):
    """The state of a run that a breakpoint stopped, in canonical bytes (see the module)."""
    return _bytes(_state(run, recorder, arrival))


def _state(run, recorder, arrival):
    """The state of a run that a breakpoint stopped, as data (see the module)."""
    occurrences, moment, breaks = run.occurrences, run.moment, run.breaks
    held = moment.held
    if isinstance(held, tuple):
        held = (tuple(live.id for live in held[0]), held[1])
    return (
        ('plan', run.plan.run_state()),
        (
            'run',
            (
                ('now', run.now),
                ('limit', run.limit),
                ('env', tuple((name, value) for name, value in run.env.items() if name != 't')),
                ('bounds', _pairs(run.bounds)),
                ('scales', _pairs(run.scales)),
                ('sizes', _pairs(run.sizes)),
                ('frozen', _pairs(run.frozen)),
                ('changes', tuple((name, tuple(times)) for name, times in run.changes.items())),
                ('written', _pairs(run.written)),
                ('openings', _pairs(run.stock_state.openings)),
                ('stock_ranges', _pairs(run.stock_state.ranges)),
                ('incoming_ends', _pairs(run.stock_state.ends)),
                ('books', _books(run.books)),
                ('published', _published(run.published)),
                ('arrival', arrival),
                ('contacts', run.contacts),
                ('consumed', _pairs(run.consumed)),
                # In the order of the texts of the switches, which is that of no set.
                ('sides', tuple(sorted(run.sides.items()))),
                # In the order of the names of the stores, which is that of no set.
                ('approaches', tuple(sorted(run.approaches.items()))),
                ('separate', run.clock.separate),
                ('bounds_at_arrival', _pairs(run.bound_at)),
                ('changed', tuple(sorted(run.changed, key=repr))),  # a set, in one order
                # The rate settings outside the explicit-time check, which the record's note counts: the
                # run's own, as its record can end before the stop.
                ('unchecked_time_rates', _pairs(run.unchecked_time_rates)),
                ('moved', tuple(sorted(run.moved))),
                ('joined', tuple(run.joined)),
                ('left', tuple(run.left)),
                ('waiting', tuple(run.waiting)),
            ),
        ),
        (
            'recorder',
            (
                ('pieces', tuple(recorder.saved_pieces(run.now))),
                ('trace', tuple(recorder.trace)),
                ('constants', _pairs(recorder.constants)),
                ('tolerance', _pairs(recorder.tolerance)),
                ('formulas', tuple(sorted(recorder.formulas))),
                ('round', recorder.round),
                ('fit_ends', tuple(recorder.fits.ends)),
                ('wanted', None if recorder._wanted is None else tuple(sorted(recorder._wanted))),
                (
                    'transfers',
                    tuple((name, start, tuple(moved)) for name, (start, moved) in recorder.transfers.items()),
                ),
            ),
        ),
        ('draws', (('kept', tuple(sorted(run.chance.kept))),)),
        (
            'breaks',
            (
                ('hits', breaks.hits),
                ('done', tuple(sorted(breaks.done))),
                ('start', breaks.start),
                ('next', breaks.next),
            ),
        ),
        (
            'occurrences',
            (
                ('made', occurrences.made),
                ('transferred', _pairs(occurrences.transferred)),
                (
                    'live',
                    tuple(
                        (
                            live.id,
                            live.plan.args,
                            live.plan.references,
                            live.number,
                            live.started,
                            live.step,
                            live.due,
                            live.version,
                            live.waiting,
                            live.active,
                            tuple(sorted(live.met)),
                        )
                        for live in occurrences.live.values()
                    ),
                ),
                ('schedule', tuple(occurrences.schedule)),
                (
                    'of_event',
                    tuple(
                        (key, tuple(live.id for live in found)) for key, found in occurrences.of_event.items()
                    ),
                ),
                ('gates', tuple(occurrences.gates)),
                (
                    'awaiting',
                    tuple(
                        (
                            live.id,
                            version,
                            next(k for k, each in enumerate(live.plan.event.steps) if each is step),
                            tuple((leaf, _captured(found)) for leaf, found in captured.items()),
                        )
                        for live, version, _, step, captured in occurrences.awaiting
                    ),
                ),
            ),
        ),
        (
            'triggers',
            tuple((state.armed, state.rearm_at, state.firings) for state in run.triggers.states),
        ),
        (
            'moment',
            (('phase', moment.phase), ('again', moment.again), ('round', moment.round), ('held', held)),
        ),
        ('ways', _ways(run.ways)),
        ('predictions', run.triggers.saved()),
    )


def _ways(ways):
    """The sets, the instances and the solvers of the ways (see the module)."""
    return (
        ('next', ways._next),
        ('grouped', tuple(sorted(ways.grouped))),
        (
            'sets',
            tuple((key, ways.levels[key], connected) for key, (connected, _) in ways.sets.items()),
        ),
        ('instances', tuple(_instance(instance) for instance in ways.instances)),
        ('references', _pairs(ways.references)),
        ('last', tuple((solver, digest, x) for solver, (digest, x) in ways.last.items())),
        ('kept', tuple((solver, _solver(found)) for solver, found in ways.kept.items())),
    )


def _solver(solver):
    """A declared solver's state between two solves: the basis that its next solve starts from
    (`solve.Basis`), the status of each column and row by its key, or None."""
    basis = solver.basis
    if basis is None:
        return None
    return (('columns', tuple(basis.columns.items())), ('rows', tuple(basis.rows.items())))


def _instance(instance):
    """An instance of a way as data: its method (`ways.WAYS`), the ids of its live sets, and its state
    (`Way.state`): the arguments of its constructor, then each saved path with its value."""
    ways = instance.run.ways
    keys = tuple(key for key in instance.keys if key in ways.sets and ways.sets[key][1] is instance)
    saved, _ = instance.state()
    return (
        instance.method,
        keys,
        (('arguments', instance.arguments), *((path, _at(instance, path)) for path in saved)),
    )


def _at(owner, path):
    """The value of a path of the state of a way: None where a member on the path is None."""
    for name in path.split('.'):
        if owner is None:
            return None
        owner = getattr(owner, name)
    return owner


# ---- restore ------------------------------------------------------------------------------------------


def restore(run, saved):
    """Make a fresh run of a plan (`run`, not started) the run whose state the bytes `saved` hold
    (`save`). The edits of the run are its checkpoint's (`Breaks.restored`). Bytes that hold no state
    of the shape that `save` gives are `Malformed`, by name (`_parts`)."""
    plan, parts = run.plan, _parts(saved, len(run.triggers.states))
    run.started = True
    # The declared scales that the run evaluated, which the floors read (`floors.Floors`), first.
    plan.evaluated((name, abs(value)) for name, value in parts['run']['scales'] if value is not None)
    # Each occurrence, in the order in which the run made them, from its id, its arguments, its time of
    # start and the occurrences that its references name (`RunPlan.declare_occurrence`); then what the run
    # changed of the plan besides (`RunPlan.run_state`).
    made = {}
    for name, args, references, _, started, *_ in parts['occurrences']['live']:
        made[name] = plan.declare_occurrence(name, args, started, references)
    plan.load_run_state(parts['plan'])
    _run(run, parts['run'])
    _recorder(run.recorder, parts['recorder'])
    run.chance.kept = set(parts['draws']['kept'])
    found = parts['breaks']
    breaks = run.breaks
    breaks.hits, breaks.done = found['hits'], set(found['done'])
    breaks.start, breaks.next = found['start'], found['next']
    _occurrences(run, parts['occurrences'], made)
    for state, (armed, rearm_at, firings) in zip(run.triggers.states, parts['triggers'], strict=True):
        state.armed, state.rearm_at, state.firings = armed, rearm_at, firings
    found = parts['moment']
    moment = run.moment
    moment.phase, moment.again, moment.round = found['phase'], found['again'], found['round']
    held = found['held']
    if isinstance(held, tuple):
        held = ([run.occurrences.live[name] for name in held[0]], held[1])
    moment.held = held
    _restore_ways(run, parts['ways'])
    if run.saved_arrival is None:
        # After the cut of its arrival, each way that has no step decided the start of its next
        # segment (`Moment.settle`): it decides it again from its saved state, at its door
        # (`Ways.decide`), before a read. At a stop before that cut, the ways stand as they arrived,
        # the cut makes them again (`Ways.replace`), and the settling decides.
        run.ways.decide()
    # Last: what each kept prediction read holds from here, as this process gives it.
    run.triggers.load(parts['predictions'])


def _run(run, found):
    run.stand_at(found['now'])
    run.limit = found['limit']
    run.load_values(
        dict(found['env']),
        dict(found['frozen']),
        {name: list(times) for name, times in found['changes']},
        dict(found['written']),
        _unpublished(found['published']),
    )
    run.bounds = {name: tuple(bounds) for name, bounds in found['bounds']}
    run.scales, run.sizes = dict(found['scales']), dict(found['sizes'])
    run.stock_state.openings = dict(found['openings'])
    run.stock_state.ranges = dict(found['stock_ranges'])
    run.stock_state.ends = dict(found['incoming_ends'])
    _restore_books(run.books, dict(found['books']))
    run.saved_arrival = found['arrival']
    if run.saved_arrival is not None:
        run.arriving = True
        run.opening = run.now, dict(run.saved_arrival[2])
    run.contacts, run.bound_at = tuple(found['contacts']), dict(found['bounds_at_arrival'])
    run.consumed = dict(found['consumed'])
    run.sides = dict(found['sides'])
    run.approaches = dict(found['approaches'])
    run.clock.separate = found['separate']
    run.changed, run.moved = set(found['changed']), set(found['moved'])
    run.unchecked_time_rates = dict(found['unchecked_time_rates'])
    run.joined, run.left = list(found['joined']), list(found['left'])
    run.waiting = list(found['waiting'])


def _restore_books(books, found):
    """The books as `_books` gave them."""
    books.residues = dict(found['residues'])
    books.marks = {name: list(mark) for name, mark in found['marks']}
    # The time of each mark (`Books.times`): the stop. The books read each stock of a set at each moment
    # that the ways arrive at, before its stages; where they read it earlier, the stop widens its band.
    books.times = dict.fromkeys(books.marks, books.run.now)
    books.starts = dict(found['starts'])
    decided = found['decided']
    books.decided = None if decided is None else (decided[0], dict(decided[1]))


def _recorder(recorder, found):
    recorder.pieces = {name: list(pieces) for name, pieces in found['pieces']}
    recorder.load_trace(found['trace'])
    recorder.constants = dict(found['constants'])
    recorder.tolerance = dict(found['tolerance'])
    recorder.formulas = set(found['formulas'])
    recorder.round = found['round']
    recorder.fits.ends = list(found['fit_ends'])
    # A full record retains every value (None); a selected one, the values that it saved.
    recorder._wanted = None if found['wanted'] is None else set(found['wanted'])
    recorder.transfers = {name: (start, list(moved)) for name, start, moved in found['transfers']}


def _occurrences(run, found, made):
    occurrences = run.occurrences
    occurrences.made = found['made']
    occurrences.transferred = dict(found['transferred'])
    occurrences.live = {}
    for name, _, _, number, started, step, due, version, waiting, active, met in found['live']:
        occurrences.live[name] = Live(
            made[name], number, started, step, due, version, waiting, active, set(met)
        )
    occurrences.schedule = [tuple(entry) for entry in found['schedule']]
    heapq.heapify(occurrences.schedule)
    occurrences.of_event = {
        tuple(key): [occurrences.live[name] for name in names] for key, names in found['of_event']
    }
    occurrences.gates = {name: occurrences.live[name] for name in found['gates']}
    occurrences.awaiting = []
    for name, version, k, captured in found['awaiting']:
        live = occurrences.live[name]
        step = live.plan.event.steps[k]
        node = run.plan.bound(step.delay, live.plan.scope, step.origin)
        values = {leaf: _uncaptured(value) for leaf, value in captured}
        occurrences.awaiting.append((live, version, node, step, values))


def _restore_ways(run, found):
    ways = run.ways
    ways.restore_sets(found['next'], found['grouped'], found['sets'])
    deltas = {} if run.saved_arrival is None else dict(run.saved_arrival[0])
    for k, (method, keys, data) in enumerate(found['instances']):
        instance = _made(run, method, dict(data), observe=True)
        ways.restore_instance(instance, keys)
        if k in deltas:
            # Its own copy of each value: the instance holds the others, and the run its arrival.
            projected = _made(run, method, deepcopy(dict((*data, *deltas[k]))), observe=False)
            if instance.moves:
                instance.arrival_amounts = projected.amounts
            run.cut_at_resume.append((k, keys, projected))
    kept = [(solver, _basis(saved)) for solver, saved in found['kept']]
    ways.restore_solvers(found['references'], found['last'], kept)


def _basis(saved):
    """The basis of a declared solver from its saved state (`_solver`), or None."""
    if saved is None:
        return None
    data = dict(saved)
    return Basis(data['columns'], data['rows'])


def _made(run, method, data, *, observe):
    """An instance of a way made again from its state (`_instance`), without its begin: by its
    constructor from its arguments and its saved state, each saved path with its value again (`_put`),
    then what derives from those (`Way.restored`)."""
    way = WAYS[method]
    sets, keys, t, values = data['arguments']
    instance = way(run, sets, values, t, keys, data)
    saved, _ = way.state()
    for path in saved:
        _put(instance, path, data[path])
    instance.restored()
    instance.prepare_clock_rates(observe=observe)
    return instance


def _put(owner, path, value):
    """Give a path of the state of a way its saved value. A member that holds a dict or a set keeps it,
    with the saved items, as another part of the instance can hold it too; a path through a member that
    is None takes no value."""
    *members, name = path.split('.')
    for member in members:
        owner = getattr(owner, member)
        if owner is None:
            return
    held = getattr(owner, name, None)
    if held is value:
        return
    if type(held) in (dict, set) and type(held) is type(value):
        held.clear()
        held.update(value)
    else:
        setattr(owner, name, value)
