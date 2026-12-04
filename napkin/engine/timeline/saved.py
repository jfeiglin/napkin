"""The state of a run as data, and the run made again from it (docs/design/decisions.md, change 15).

A checkpoint (`napkin/program/checkpoint.py`) holds, beside the logical state that a caller reads,
the state of the engine at the stop (`save`). A fresh process makes the run again from it
(`restore`) and goes on from there: nothing before the stop runs twice. Everything that the future
of a run reads is here, or is made again from what is here by the same code:

- **the plan**: the program's plan, made again (`Plan.of`), then each change that the run made to it,
  in order (`Plan.log`): the occurrences, the first reads of expressions that named values (so the
  values are named in the same order), the definitions and allocations of commits, the flows that
  joined and left, and the stores that started to move. An expression is named by its place in a
  walk of the program's setup and events (`_expressions`).
- **the run**: the values that it holds, their bounds, sizes and scales, the frozen formulas, the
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
  path that its class declares saved, with its value; and each declared solver's program and basis
  (`solve.Solver`) with its last problem (a digest) and answer.

An unaffected live Radau solver can continue its step across a moment. At a restart the live
solver can reuse its last step size. A restored solver selects its first step. The two runs then
agree as the resume guarantee says (`docs/language/numerics.md`, "Reproducibility"). The engine also
starts a new moving-solver segment
(`declared.MovingDeclared.cut`), renews the HiGHS instance with its basis (`solve.Solver.renew`),
and calculates trigger predictions again. After a restore, the engine processes the sets in the
same order (`moment.Moment.settle`). A way is made again by its constructor from its arguments and
its saved state (`_made`); what its class declares derived, the constructor and `Way.restored` make
again from that state. The instances of the family and of the lines hold the rows of sets that left
them, and a restored instance holds the same rows, so each name in its saved ledger has its row
again. Caches are made again as the run reads.

The data of each part is a tuple of (name, value) fields: numbers, texts, tuples, and the records of
`napkin/program/checkpoint.py`. An array is a tuple of its numbers; a sparse matrix is (its shape,
`indptr`, `indices`, `data`). A value of the state of a way is None, a yes/no, a number or a text as
it is, and anything else a tuple of the name of its kind and its parts (`_state_data`).
"""

from __future__ import annotations

import heapq
from copy import copy, deepcopy
from dataclasses import fields, is_dataclass
from decimal import Decimal
from fractions import Fraction

import numpy as np
import scipy.sparse as sp

from ...core import expr as nodes
from ...core.errors import ExpressionError
from ...program.refs import Expr, Path
from ..continuous import highs
from ..continuous.transfers import ClockLeg, HeldAmounts, MovingAmounts
from ..failures import SimulationError
from ..solve.kept import Kept
from ..solve.solver import Budget, Solver
from .network import Asked
from .occurrences import Live
from .plan import Connected
from .stocks import RestingAmounts, RestingRates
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


# ---- the program's expressions ------------------------------------------------------------------


def _expressions(program):
    """The expressions and paths of the program's setup and events, in the order of a walk of their
    records: a run names an expression of a log entry by its place here."""
    found, seen = [], set()

    def walk(value):
        if isinstance(value, Expr | Path) and id(value) not in seen:
            seen.add(id(value))
            found.append(value)
        if isinstance(value, tuple | list):
            for item in value:
                walk(item)
        elif is_dataclass(value) and not isinstance(value, type):
            for item in fields(value):
                walk(getattr(value, item.name))

    walk(program.setup)
    for template in program.templates:
        walk(template.events)
    return found


# ---- data of engine records -----------------------------------------------------------------------


def _array(values):
    return tuple(np.asarray(values).tolist())


def _matrix(matrix):
    matrix = sp.csr_array(matrix)
    return (tuple(matrix.shape), _array(matrix.indptr), _array(matrix.indices), _array(matrix.data))


def _csr(data):
    shape, indptr, indices, values = data
    return sp.csr_array(
        (np.array(values, dtype=float), np.array(indices, dtype=np.int32), np.array(indptr, dtype=np.int32)),
        shape=tuple(shape),
    )


def _set(connected):
    """A connected set as data."""
    return (
        connected.stores,
        connected.flows,
        connected.formulas,
        connected.stepped,
        connected.way,
        tuple(sorted(connected.rates)),
        tuple(sorted(connected.reads)),
        connected.solver,
        connected.results,
        connected.moves,
    )


def _connected(data):
    stores, flows, formulas, stepped, way, rates, reads, solver, results, moves = data
    return Connected(
        tuple(stores),
        tuple(flows),
        tuple(formulas),
        tuple(stepped),
        way,
        frozenset(rates),
        frozenset(reads),
        solver,
        tuple(results),
        moves,
    )


def _pairs(mapping):
    return tuple(mapping.items())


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
    were, and the live ways keep their pending segments. A restored run installs the end states
    after its held stages."""
    run.ways.sample_at_stop(run.now)
    if run.saved_arrival is not None:
        return run.recorder.projection(), run.saved_arrival
    # A later round can stop after the transfers were booked but before the
    # corresponding histories were requested. Only the checkpoint needs those pieces.
    if not run.arriving and not any(
        not way.records_on_arrival and way.pending is not None and way.t < run.now
        for way in run.ways.instances
    ):
        recorder = run.recorder.projection()
        run.ways.project(recorder, run.now)
        return recorder, None
    projected = copy(run)
    projected.stock_state = copy(run.stock_state)
    projected.stock_state.run = projected
    projected.stock_state.balances = dict(run.stock_state.balances)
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
    ways = projected.ways = copy(run.ways)
    ways.run = projected
    for way in run.ways.instances:
        if way.solver is not None:
            memo[id(way.solver)] = way.solver  # pending dense output is read; Radau takes no step
        if not way.moves and not any(way.timing_events(run.clock.apart(run.now))):
            memo[id(way)] = way  # a line with no due bound has no cut
    ways.instances = [deepcopy(way, memo) for way in run.ways.instances]
    ways.sets = {key: (connected, memo[id(way)]) for key, (connected, way) in run.ways.sets.items()}
    projected.arrival_limits = {memo[id(way)]: end for way, end in run.arrival_limits.items()}
    projected.finish_arrival()
    for way in ways.instances:
        if not way.records_on_arrival:
            way.cut(run.now)  # the observation booked its step (`Ways.observe`)
    deltas = []
    levels = {}
    for k, (live, preview) in enumerate(zip(run.ways.instances, projected.ways.instances, strict=True)):
        if live is preview:
            continue
        before = dict(_instance(live)[2])
        arrival = _state_value(before['arrival'])
        if arrival is not None:
            preview.arrival = arrival  # the live rates, which the cut of the preview ends
        delta = tuple((path, data) for path, data in _instance(preview)[2] if before[path] != data)
        if delta:
            deltas.append((k, delta))
        if live.moves:
            levels.update((name, live.accepted_level(name, run.now)) for name in live.stores)
    return recorder, (tuple(deltas), tuple(sorted(projected.moved - run.moved)), _pairs(levels))


def save(run, recorder, arrival):
    """The state of a run that a breakpoint stopped, as data (see the module)."""
    plan = run.plan
    index = {id(found): k for k, found in enumerate(_expressions(plan.program))}
    log = []
    for entry in plan.log:
        if entry[0] in ('node', 'resolve'):
            log.append((entry[0], index[id(entry[1])], entry[2], entry[3]))
        elif entry[0] == 'define':
            _, name, source, t, start = entry
            source = None if source is None else (index[id(source[0])], source[1], source[2])
            log.append(('define', name, source, t, start))
        else:
            log.append(entry)
    occurrences, moment, breaks = run.occurrences, run.moment, run.breaks
    held = moment.held
    if isinstance(held, tuple):
        held = (tuple(live.id for live in held[0]), held[1])
    return (
        ('log', tuple(log)),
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
                ('stocks', _pairs(run.stock_state.balances)),
                ('stock_ranges', _pairs(run.stock_state.ranges)),
                ('incoming_ends', _pairs(run.stock_state.ends)),
                ('published', _pairs(run.published)),
                ('arrival', arrival),
                ('contacts', run.contacts),
                ('consumed', _pairs(run.consumed)),
                ('separate', run.clock.separate),
                ('bounds_at_arrival', _pairs(run.bound_at)),
                ('changed', tuple(sorted(run.changed, key=repr))),  # a set, in one order
                # The rate settings outside the explicit-time check, which the record's note counts: the
                # run's own, as its record can end before the stop.
                ('unchecked_time_rates', _pairs(run.unchecked_time_rates)),
                ('moved', tuple(sorted(run.moved))),
                ('joined', tuple(run.joined)),
                ('left', tuple(run.left)),
                ('waiting', tuple(_set(connected) for connected in run.waiting)),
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
                ('edits', tuple(breaks.edits)),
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
            tuple(
                (state.armed, state.rearm_at, state.blocked_at, state.firings)
                for state in run.triggers.states
            ),
        ),
        (
            'moment',
            (('phase', moment.phase), ('again', moment.again), ('round', moment.round), ('held', held)),
        ),
        ('ways', _ways(run.ways)),
    )


def _ways(ways):
    """The sets, the instances and the solvers of the ways (see the module)."""
    return (
        ('next', ways._next),
        ('grouped', tuple(sorted(ways.grouped))),
        (
            'sets',
            tuple((key, ways.levels[key], _set(connected)) for key, (connected, _) in ways.sets.items()),
        ),
        ('instances', tuple(_instance(instance) for instance in ways.instances)),
        ('references', _pairs(ways.references)),
        ('last', tuple((solver, digest, _array(x)) for solver, (digest, x) in ways.last.items())),
        ('kept', tuple((solver, _solver(found)) for solver, found in ways.kept.items())),
    )


def _solver(solver):
    """A declared solver's program and basis between two solves (`solve.Solver.renew`)."""
    kept = solver._kept
    instance = None
    if kept is not None:
        basis = kept.s.getBasis()
        instance = (
            _matrix(kept.A),
            _array(kept.row_lower),
            _array(kept.row_upper),
            _array(kept.lower),
            _array(kept.upper),
            (tuple(int(each) for each in basis.col_status), tuple(int(each) for each in basis.row_status))
            if basis.valid
            else None,
        )
    return (
        ('columns', tuple(solver._columns)),
        ('rows', tuple(solver._rows)),
        ('scale', _array(solver._scale)),
        ('A', _matrix(solver._A)),
        ('instance', instance),
    )


def _instance(instance):
    """An instance of a way as data: its method (`ways.WAYS`), the ids of its live sets, and its state
    (`Way.state`): the arguments of its constructor, then each saved path with its value."""
    ways = instance.run.ways
    keys = tuple(key for key in instance.keys if key in ways.sets and ways.sets[key][1] is instance)
    saved, _ = instance.state()
    state = (('arguments', instance.arguments), *((path, _at(instance, path)) for path in saved))
    return instance.method, keys, tuple((path, _state_data(value)) for path, value in state)


def _at(owner, path):
    """The value of a path of the state of a way: None where a member on the path is None."""
    for name in path.split('.'):
        if owner is None:
            return None
        owner = getattr(owner, name)
    return owner


# ---- the state of a way as data -------------------------------------------------------------------

# The objects of the ledger in the state of a way, as they are (packages D2 and D2c replace them), by
# name, each with the attributes that a restored one makes again, and how.
_LEDGER = {
    kind.__name__: (kind, again)
    for kind, again in (
        (HeldAmounts, {}),
        (MovingAmounts, {}),
        (ClockLeg, {}),
        (RestingAmounts, {'time': lambda: None, 'cache': dict}),
        (RestingRates, {}),
    )
}
# The records in the state of a way, by name.
_RECORDS = {'Asked': Asked}
_PLAIN = (str, bool, int, float, Fraction)
_GROUPS = {'tuple': tuple, 'list': list, 'set': set, 'frozenset': frozenset}


def _state_data(value):
    """A value of the state of a way as data (see the module): None, a yes/no, a number or a text as it
    is; anything else a tuple of the name of its kind and its parts."""
    if isinstance(value, np.generic):
        return ('number', value.dtype.str, value.item())
    if value is None or type(value) in _PLAIN:
        return value
    if isinstance(value, Decimal):
        return ('decimal', str(value))
    if isinstance(value, np.ndarray) and value.dtype != object:
        return ('array', value.dtype.str, value.shape, tuple(value.ravel().tolist()))
    kind = type(value).__name__
    if _GROUPS.get(kind) is type(value):
        items = (_state_data(item) for item in value)
        return (kind, tuple(sorted(items, key=repr) if isinstance(value, set | frozenset) else items))
    if type(value) is dict:
        return ('dict', tuple((_state_data(key), _state_data(item)) for key, item in value.items()))
    if isinstance(value, nodes.Node):
        return ('node', kind, tuple(_state_data(getattr(value, name)) for name in value.FIELDS))
    if type(value) is Connected:
        return ('connected', _set(value))
    if _RECORDS.get(kind) is type(value):
        parts = tuple((item.name, _state_data(getattr(value, item.name))) for item in fields(value))
        return ('record', kind, parts)
    if kind in _LEDGER and _LEDGER[kind][0] is type(value):
        again = _LEDGER[kind][1]
        parts = tuple((name, _state_data(item)) for name, item in vars(value).items() if name not in again)
        return ('object', kind, parts)
    raise TypeError(f'the state of a way holds no {kind}')


def _node_kinds():
    """Each kind of a node of an expression, by its name."""
    found, todo = {}, [nodes.Node]
    while todo:
        kind = todo.pop()
        found[kind.__name__] = kind
        todo.extend(kind.__subclasses__())
    return found


def _state_value(data):
    """The value that `_state_data` gave as data."""
    if not isinstance(data, tuple):
        return data
    kind, *parts = data
    if kind == 'number':
        dtype, value = parts
        return np.dtype(dtype).type(value)
    if kind == 'decimal':
        return Decimal(parts[0])
    if kind == 'array':
        dtype, shape, values = parts
        return np.array(values, dtype=np.dtype(dtype)).reshape(tuple(shape))
    if kind in _GROUPS:
        return _GROUPS[kind](_state_value(item) for item in parts[0])
    if kind == 'dict':
        return {_state_value(key): _state_value(item) for key, item in parts[0]}
    if kind == 'node':
        name, found = parts
        return nodes.made(_node_kinds()[name], *(_state_value(item) for item in found))
    if kind == 'connected':
        return _connected(parts[0])
    if kind == 'record':
        name, found = parts
        return _RECORDS[name](**{key: _state_value(item) for key, item in found})
    if kind == 'object':
        name, found = parts
        made, again = _LEDGER[name]
        value = made.__new__(made)
        vars(value).update((key, _state_value(item)) for key, item in found)
        vars(value).update((key, start()) for key, start in again.items())
        return value
    raise ValueError(f'no value of the state of a way of the kind {kind}')


# ---- restore ------------------------------------------------------------------------------------------


def _scope(plan, owner):
    """The scope of an owner of a log entry: the root's, a member's or an occurrence's."""
    if not owner:
        return None
    if '#' in owner:
        return plan.frames[owner]
    template, row = plan.program.member(owner)
    return (template, row, template.members[row])


def restore(run, data):
    """Make a fresh run of a plan (`run`, not started) the run whose state `data` holds (`save`)."""
    plan, parts = run.plan, dict(data)
    expressions = _expressions(plan.program)
    plan.started = run.started = True
    made, log = {}, []
    for saved in parts['log']:
        kind, entry = saved[0], saved
        if kind == 'occurrence':
            _, member, event, number, args, started, references = entry
            found = plan.occurrence(member, event, number, tuple(args), started, references)
            made[found.id] = found
        elif kind in ('node', 'resolve'):
            _, k, owner, origin = entry
            read = run.occurrences.node if kind == 'node' else run.moment.resolved
            read(expressions[k], _scope(plan, owner), origin)
            entry = (kind, expressions[k], owner, origin)
        elif kind == 'define':
            _, name, source, t, start = entry
            node = None
            if source is not None:
                source = (expressions[source[0]], source[1], source[2])
                node = run.occurrences.node(source[0], _scope(plan, source[1]), source[2])
            plan.define(name, node, t, start)
            entry = ('define', name, source, t, start)
        elif kind == 'allocate':
            _, store, side, ranking = entry
            plan.allocate(store, side, ranking)
        elif kind == 'present':
            run._present(entry[1], entry[2])
        elif kind == 'moving':
            plan.moving.add(entry[1])
        log.append(entry)
    # The log of the restored plan, which a later checkpoint holds again; the reads above logged
    # some of its entries a second time.
    plan.log = log
    _run(run, dict(parts['run']))
    _recorder(run.recorder, dict(parts['recorder']))
    for entry in run.recorder.trace:
        if entry.kind == 'finish':
            plan.frozen_scales.update(entry.detail('scales') or ())
    run.chance.kept = set(dict(parts['draws'])['kept'])
    found = dict(parts['breaks'])
    breaks = run.breaks
    breaks.hits, breaks.edits, breaks.done = found['hits'], list(found['edits']), set(found['done'])
    breaks.start, breaks.next = found['start'], found['next']
    _occurrences(run, dict(parts['occurrences']), made)
    for state, (armed, rearm_at, blocked_at, firings) in zip(
        run.triggers.states, parts['triggers'], strict=True
    ):
        state.armed, state.rearm_at, state.blocked_at, state.firings = armed, rearm_at, blocked_at, firings
    found = dict(parts['moment'])
    moment = run.moment
    moment.phase, moment.again, moment.round = found['phase'], found['again'], found['round']
    held = found['held']
    if isinstance(held, tuple):
        held = ([run.occurrences.live[name] for name in held[0]], held[1])
    moment.held = held
    _restore_ways(run, dict(parts['ways']))


def _run(run, found):
    run.now, run.limit = found['now'], found['limit']
    run.accepted = run.now
    run.env = {'t': run.now, **dict(found['env'])}
    run.bounds = {name: tuple(bounds) for name, bounds in found['bounds']}
    run.scales, run.sizes = dict(found['scales']), dict(found['sizes'])
    run.plan.comparison_scales.update(
        (name, abs(value)) for name, value in run.scales.items() if value is not None
    )
    run.frozen = dict(found['frozen'])
    run.changes = {name: list(times) for name, times in found['changes']}
    run.written = dict(found['written'])
    run.stock_state.balances = dict(found['stocks'])
    run.stock_state.ranges = dict(found['stock_ranges'])
    run.stock_state.ends = dict(found['incoming_ends'])
    run.published = dict(found['published'])
    run.saved_arrival = found['arrival']
    if run.saved_arrival is not None:
        run.arriving = True
        run.opening_levels = dict(run.saved_arrival[2])
    run.contacts, run.bound_at = tuple(found['contacts']), dict(found['bounds_at_arrival'])
    run.consumed = dict(found['consumed'])
    run.clock.separate = found['separate']
    run.changed, run.moved = set(found['changed']), set(found['moved'])
    run.unchecked_time_rates = dict(found['unchecked_time_rates'])
    run.joined, run.left = list(found['joined']), list(found['left'])
    run.waiting = [_connected(data) for data in found['waiting']]


def _recorder(recorder, found):
    recorder.pieces = {name: list(pieces) for name, pieces in found['pieces']}
    recorder.trace = list(found['trace'])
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
    for name, number, started, step, due, version, waiting, active, met in found['live']:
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
        node = occurrences.node(step.delay, live.plan.scope, step.origin)
        values = {leaf: _uncaptured(value) for leaf, value in captured}
        occurrences.awaiting.append((live, version, node, step, values))


def _restore_ways(run, found):
    ways = run.ways
    ways._next, ways.grouped = found['next'], set(found['grouped'])
    for key, level, data in found['sets']:
        ways._register(_connected(data), level, key)
    deltas = {} if run.saved_arrival is None else dict(run.saved_arrival[0])
    for k, (method, keys, data) in enumerate(found['instances']):
        instance = _made(run, method, dict(data), observe=True)
        for key in keys:
            ways.sets[key] = (ways.sets[key][0], instance)
        ways.instances.append(instance)
        if instance.following:
            ways.followers.add(instance.key)
        if instance.sample_on_read:
            ways.sampled[instance.key] = run.now
        elif instance.samples_at_opening:
            ways.moving_solvers[instance.key] = None
        if k in deltas:
            projected = _made(run, method, dict((*data, *deltas[k])), observe=False)
            if instance.moves:
                instance.arrival_amounts = projected.amounts
            run.cut_at_resume.append((k, keys, projected))
    ways.references = dict(found['references'])
    ways.last = {solver: (digest, np.array(x, dtype=float)) for solver, digest, x in found['last']}
    budgets = run.plan.configuration.budgets
    for solver, saved in found['kept']:
        made = ways.kept[solver] = Solver(
            Budget(budgets.fair_programs, budgets.newton_steps, budgets.qp_iterations)
        )
        data = dict(saved)
        made._columns, made._rows = list(data['columns']), list(data['rows'])
        made._scale, made._A = np.array(data['scale'], dtype=float), _csr(data['A'])
        if data['instance'] is not None:
            A, row_lower, row_upper, lower, upper, basis = data['instance']
            if basis is not None:
                basis = (
                    [highs.HighsBasisStatus(each) for each in basis[0]],
                    [highs.HighsBasisStatus(each) for each in basis[1]],
                )
            made._kept = Kept.of(
                _csr(A),
                np.array(row_lower, dtype=float),
                np.array(row_upper, dtype=float),
                np.array(lower, dtype=float),
                np.array(upper, dtype=float),
                basis,
            )


def _made(run, method, data, *, observe):
    """An instance of a way made again from its state (`_instance`), without its begin: by its
    constructor from its arguments and its saved state, each saved path with its value again (`_put`),
    then what derives from those (`Way.restored`)."""
    way = WAYS[method]
    state = {path: _state_value(found) for path, found in data.items()}
    sets, keys, t, values = state['arguments']
    instance = way(run, sets, values, t, keys, state)
    saved, _ = way.state()
    for path in saved:
        _put(instance, path, state[path])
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
