"""The family: every connected set of one flow whose rate reads nothing that moves, run together on
arrays (R-A4a-04, "arrays").

Such a flow asks one rate from moment to moment: `min(request, capacity)` holds between the moments
of the run, since its request and its capacity read inputs, fixed values and keyed reads that change
only at their key times. So each of its stores is a line between moments, and the flow delivers what
it asks until a store at one of its ends reaches the bound that holds it back: its source at a lower
bound, or its sink at an upper bound. From then on the flow delivers nothing, as the continuous
engine has it for one flow at a bound; a flow from a full store into a full store, which nothing
drains, delivers nothing either (`network.py`: room). Each flow is a row of the family:

- `begin()` evaluates the rates of every row as columns (`Columns`) and starts their lines;
- `peek()` and `step()` take, in time order, each row whose store reaches its bound: the store is put
  on its bound exactly, and the flow stops.

The recorder takes a piece of each store and of each actual rate at each change of its line, and a
piece of a request or a capacity that is a formula at each change of its value: all are exact.

`Columns` gives the values of engine names at a time as arrays: a formula that the members of a
template share is evaluated once over the rows (`napkin/core/arrays.values`) with each of its names
read as a column when the evaluation first reads it, and any other value is read from the start of
the run, or from the keyed read by the time that holds it. A column with no value for a row that
another row's branch reads makes each row evaluate by itself, reading only its own branch
(`reads.py`). The values are found with no recursion (`fold.walked`): an evaluation that reads a
formula, a reduction, a keyed read or a column that this read has not found yet asks for it
(`Pending`), which is found first on the driver's stack, and evaluates again with the reads that it
made kept; so a chain of formulas of any length is read to its end, and each value once in a read.
"""

from __future__ import annotations

import heapq
import math

import numpy as np

from ...core import arrays
from ...core import expr as nodes
from ...core.errors import ExpressionError, digits
from ...core.fold import walked
from .. import sharing
from ..allocation import StockFaces
from ..continuous.transfers import HeldAmounts
from ..failures import InternalFault, SimulationError
from ..requests import requests, within_band, zero_or_more
from .contacts import put_bounds
from .held import HeldLines, HeldState, due_through
from .plan import FAMILY, FORMULA, Pending
from .reads import Reads, lazily


class Columns:
    """The values of engine names at a time (see the module), for one run."""

    def __init__(self, run):
        self.run, self.plan = run, run.plan

    def one(self, name, t):
        """The value of one engine name at time t."""
        return walked(self._one(name, float(t), _Known(), set()))

    def at(self, names, t):
        """The values of engine names at time t, as an array in their order."""
        return walked(self._at(list(names), float(t), _Known(), set()))

    def _derived(self, name):
        """Whether a value is computed from others where it is read: a formula, or a read of resolved
        entries (a reduction or a keyed read)."""
        collection = self.plan.collections.get(name)
        if collection is not None:
            return not collection.dynamic
        value = self.plan.values.get(name)
        return value is not None and value.kind == FORMULA

    def _one(self, name, t, known, waiting):
        """The computation of `one` (`fold.walked`). `known` keeps what this read found, a value or
        the error that it raised (`_Failed`), which a later read of it raises again; a value that
        waits for itself (`waiting`) reads itself."""
        plan, run = self.plan, self.run
        if name == 't':
            return t
        value = plan.values.get(name)
        kind = value.kind if value is not None else None
        if kind == FORMULA:
            return (
                yield from self._evaluated(
                    name, lambda read: lazily(value.node, read, plan.units, t), t, known, waiting
                )
            )
        collection = plan.collections.get(name)
        if collection is None or collection.dynamic:
            return run.value_of(name, at_keys=True)
        members = collection.present(run, at_keys=True)  # as the step reads it
        if members.stepped is not None:
            return (yield self._one(members.stepped.name_at(t), t, known, waiting))
        if collection.selects:
            return (
                yield from self._evaluated(
                    name,
                    lambda read: collection.value(read, plan.units, t, members, at_keys=True),
                    t,
                    known,
                    waiting,
                )
            )
        # The values of the kept entries of a reduction, found together over the rows.
        asked = collection.asked(members)
        found = yield self._at(asked, t, known, waiting)
        return collection.value(dict(zip(asked, found)).__getitem__, plan.units, t, members)

    def _evaluated(self, name, evaluate, t, known, waiting):
        """The value of `evaluate(read)`, for `yield from`: each derived value that it reads and that
        this read has not found yet (`Pending`) is found first, then it evaluates again, with what it
        read kept."""
        own = {}

        def read(each):
            found = own.get(each, _MISSING)
            if found is not _MISSING:
                return found
            if not self._derived(each):
                found = t if each == 't' else self.run.value_of(each, at_keys=True)
            else:
                found = known.read(each)
            own[each] = found
            return found

        waiting.add(name)
        while True:
            try:
                found = evaluate(read)
            except Pending as pending:
                yield from self._found(pending.names, t, known, waiting)
                continue
            waiting.discard(name)
            return found

    def _found(self, names, t, known, waiting):
        """Find each of `names` that this read has not, or the error that it raises (`_Failed`)."""
        for each in names:
            if each in known:
                continue
            if each in waiting:
                raise SimulationError(
                    f'{each}: a value that reads itself at t = {digits(t)} h', kind='reads_itself'
                )
            try:
                if isinstance(each, tuple):  # a column of a formula that rows share (`_at`)
                    known[each] = yield self._at(list(each[1]), t, known, waiting)
                else:
                    known[each] = yield self._one(each, t, known, waiting)
            except Exception as problem:  # raised where the evaluation reads it, as a call raises
                if isinstance(problem, InternalFault):  # a fault of the engine leaves now
                    raise
                known[each] = _Failed(problem)

    def _at(self, names, t, known, waiting):
        """The computation of `at` (`fold.walked`)."""
        plan = self.plan
        unique = list(dict.fromkeys(names))
        found, groups = {}, {}
        for name in unique:
            value = plan.values.get(name)
            if value is not None and value.kind == FORMULA and value.shape is not None:
                groups.setdefault(id(value.shape), []).append(name)
            elif name in known:
                found[name] = known.read(name)
            else:
                found[name] = yield self._one(name, t, known, waiting)
        for members in groups.values():
            first = plan.values[members[0]]
            columns = {
                read: tuple(dict(plan.values[name].binding)[read] for name in members)
                for read, _ in first.binding
            }

            def column(read, columns=columns):
                # A column is made when the evaluation over the rows first reads it (`reads.py`): one
                # that this read has not found is found first (`Pending`).
                return known.read(('column', columns[read]))

            env = Reads(frozenset(columns), column)
            while True:
                try:
                    computed = arrays.values(first.shape, env, plan.units, len(members), columns)
                except Pending as pending:
                    yield from self._found(pending.names, t, known, waiting)
                    continue
                except ExpressionError:
                    # A column with no value for some row, which another row's branch reads: each
                    # row by itself reads only its own branch.
                    computed = []
                    for name in members:
                        computed.append((yield self._one(name, t, known, waiting)))
                break
            computed = np.broadcast_to(np.asarray(computed), (len(members),))
            for name, number in zip(members, computed.tolist()):
                found[name] = number
        return np.array([found[name] for name in names])


_MISSING = object()


class _Failed:
    """The error that a value raised where a read of `Columns` found it: a later read of it in that
    read raises it again."""

    __slots__ = ('problem',)

    def __init__(self, problem):
        self.problem = problem


class _Known(dict):
    def read(self, key):
        if key not in self:
            raise Pending(key)
        found = self[key]
        if isinstance(found, _Failed):
            raise found.problem
        return found


class _RowLines(HeldState):
    """The lines of the stores of a family, as what reads the lines of a method reads them
    (`held.HeldState`). The family holds the arrays, which a checkpoint saves by their names
    (`Family.saved`), so the state reads them there. An event of the lines is that of a row, a flow:
    an entry of `due` is (time, row, version, the stores that reach a bound), and `version` has a
    number for each row."""

    def __init__(self, family):
        self.family = family

    y = property(lambda self: self.family.y)
    since = property(lambda self: self.family.since)
    slope = property(lambda self: self.family.slope)
    version = property(lambda self: self.family.version)
    due = property(lambda self: self.family.due)

    def bounds(self, k, bounded):
        """(store, kind) of each store of `bounded` that row k puts on a bound: its source reaches
        its lower bound, its sink its upper bound."""
        source = self.family.source[k]
        for end in bounded:
            yield end, 'lower bound' if end == source else 'upper bound'

    def contacts(self, through):
        """(time, store, kind) of each store that a present row puts on a bound through `through`."""
        for reach, k, version, bounded in due_through(self.due, through):
            if version == self.version[k]:
                for end, kind in self.bounds(k, bounded):
                    yield reach, end, kind


class Family(HeldLines):
    """Rows of the family of one run, from the time `t` on (see the module). `keys` are the ids that
    the run gives the sets, one for each row."""

    method, gathers, holds_rates = FAMILY, True, True
    # Its state (`Way.state`): the lines of its stores and the rates of its rows, those of the sets that
    # left it too, as they are; the constructor makes the rest from its arguments.
    saved = 'y since slope asked wanted rate version due settings dead alive amounts'
    derived = (
        't0 sets keys set_rows plan recorder columns flows stores source sink lower upper faces requests '
        'capped capacities recorded stepped place row lines'
    )

    def __init__(self, run, sets, values, t, keys, saved=None):
        plan = self.plan = run.plan
        self.t0 = float(t)
        self.sets = list(sets)  # its sets, one for each row, which a checkpoint names (`saved.py`)
        self.keys = list(keys)
        self.set_rows = {key: k for k, key in enumerate(keys)}
        self.run, self.recorder, self.columns = run, run.recorder, Columns(run)
        flows = [plan.flows[connected.flows[0]] for connected in sets]
        self.flows = [flow.name for flow in flows]
        stores = sorted({end for flow in flows for end in (flow.source, flow.sink) if end is not None})
        place = {name: k for k, name in enumerate(stores)}
        self.stores = stores
        self.source = np.array([place[flow.source] if flow.source else -1 for flow in flows], dtype=np.int64)
        self.sink = np.array([place[flow.sink] if flow.sink else -1 for flow in flows], dtype=np.int64)
        self.y = np.array([float(values[name]) for name in stores])
        self.since = np.zeros(len(stores))  # the time at which the line of each store starts
        self.slope = np.zeros(len(stores))
        self.lines = _RowLines(self)  # the lines, as the interface of a method reads them
        self.lower = np.array([run.bounds[name][0] for name in stores])
        self.upper = np.array([run.bounds[name][1] for name in stores])
        self.faces = StockFaces.of(run, stores, self.lower, self.upper)
        self.requests = [flow.request for flow in flows]
        self.capped = [k for k, flow in enumerate(flows) if flow.capacity is not None]
        self.capacities = [flows[k].capacity for k in self.capped]
        # A request or a capacity that is a formula has its pieces from the family.
        self.recorded = [
            (k, name) for k, name in enumerate(self.requests) if plan.values[name].kind == FORMULA
        ]
        self.recorded += [
            (k, name) for k, name in zip(self.capped, self.capacities) if plan.values[name].kind == FORMULA
        ]
        self.recorder.formulas.update(name for _, name in self.recorded)
        self.stepped = frozenset(name for connected in sets for name in connected.stepped)
        self.asked = np.full(len(flows), np.nan)
        self.wanted = np.zeros(len(flows))  # the request of each flow, before its capacity
        self.amounts = HeldAmounts(t, len(flows))
        self.rate = np.zeros(len(flows))
        self.version = np.zeros(len(flows), dtype=np.int64)
        self.due = []  # (time, row, version) of the rows whose store reaches its bound
        self.settings = {}  # the formula values recorded last, by name
        self.place = place
        self.row = {name: k for k, name in enumerate(self.flows)}
        self.dead = np.zeros(len(flows), dtype=bool)  # the rows of sets that left the family
        self.alive = bool(len(flows))

    def __len__(self):
        return len(self.flows)

    @property
    def value(self):
        """What the family gives of each flow, by its row: its actual rate."""
        return self.rate

    # ---- the rates ------------------------------------------------------------------------------

    def _asked(self, t):
        """What each flow asks at time t, a moment, which the family accepts: its request, within its
        capacity, by the rule of the sign of a request (`engine.requests`)."""
        asked = np.array(self.columns.at(self.requests, t), dtype=float)
        self.wanted = asked.copy()
        if self.capped:
            # A capacity below zero inside the band of `capacity >= 0` counts as zero (change 50); a
            # free pipe keeps any capacity.
            capped = np.array(self.capped, dtype=np.int64)
            free = (self.source[capped] < 0) & (self.sink[capped] < 0)
            found = zero_or_more(
                self.columns.at(self.capacities, t),
                within=within_band(
                    self.plan.units.comparisons, [nodes.ref(name) for name in self.capacities]
                ),
                exempt=free,
            )
            bad = (found < 0) & ~free
            if bad.any():
                j = int(np.flatnonzero(bad)[0])
                raise SimulationError(
                    f'{self.flows[int(capped[j])]}: a capacity that is {digits(found[j])} at {digits(t)} h',
                    kind='bad_setting',
                )
            asked[self.capped] = np.minimum(asked[self.capped], found)
        if not np.all(np.isfinite(asked)):
            bad = [self.flows[k] for k in np.flatnonzero(~np.isfinite(asked))]
            raise SimulationError(f'Nonfinite flow rates at {digits(t)} h: {bad}', kind='bad_setting')
        if np.any(asked < 0):
            plan = self.plan
            of = [plan.flows[name].rate for name in self.flows]
            within = within_band(plan.units.comparisons, of)
            asked = requests(asked, t, self.flows, accepted=True, within=within)
        if self.recorded:
            names = [name for _, name in self.recorded]
            for name, number in zip(names, self.columns.at(names, t).tolist()):
                if self.settings.get(name) != number:
                    self.settings[name] = number
                    self.recorder.add(name, t, number, 0.0)
        return asked

    def _start(self, k, t):
        """Row k delivers what it asks from time t, unless a bound holds it back (`sharing.Single`):
        its stores start their lines there, and the time at which one reaches its bound is due. A store
        that the lines through t moved toward that bound inside its band (`Run.approaching`) is free where
        the row goes on moving it there by more than the band of its rate (`StockFaces.rest`); else the
        row stops or turns it there, and it counts as on the bound (`surfaces.held_flags`)."""
        source, sink, asked = self.source[k], self.sink[k], self.asked[k]
        ends = [end for end in (source, sink) if end >= 0]
        for end in ends:
            self.y[end], self.since[end] = self.lines.value(end, t), t
        empty = source >= 0 and self.faces.at_lower(source, self.y[source])
        full = sink >= 0 and self.faces.at_upper(sink, self.y[sink])
        moves = source != sink  # a flow from a store into itself moves nothing
        down = empty and moves and self._going(source, t) < 0
        up = full and moves and self._going(sink, t) > 0
        while True:
            rate = sharing.share(sharing.Single(asked, empty and not down, full and not up, source == sink))
            stops_down = down and not rate > self.faces.rest(source, -1)
            stops_up = up and not rate > self.faces.rest(sink, 1)
            if not (stops_down or stops_up):
                break
            down, up = down and not stops_down, up and not stops_up
        if t > self.t0 and rate != self.rate[k]:
            self.amounts.change(k, t, self.rate[k])
        self.rate[k] = rate
        self.version[k] += 1
        if source >= 0:
            self.slope[source] = -rate
        if sink >= 0:
            # A flow from a store into itself moves nothing.
            self.slope[sink] = 0.0 if sink == source else rate
        for end in ends:
            self._piece(end, self.y[end], t, self.slope[end])
        self.recorder.add(f'{self.flows[k]}.actual_rate', t, rate, 0.0)
        if rate > 0 and source != sink:
            # The store that reaches its bound first; on a tie, both.
            reach, bounded = math.inf, ()
            for end in ends:
                at = self._contact(end, self.y[end], t, self.slope[end])
                if at < reach:
                    reach, bounded = at, (int(end),)
                elif at == reach:
                    bounded += (int(end),)
            if self._due(reach):
                heapq.heappush(self.due, (reach, k, int(self.version[k]), bounded))

    def _going(self, s, t):
        """`Run.approaching` of store s at its value at time t."""
        return self.run.approaching((self.stores[s],), t, (self.y[s],))[0]

    def begin(self):
        """Every row from its start."""
        t = self.t0
        self.next_course()
        self.asked = self._asked(t)
        for k in range(len(self.flows)):
            self._start(k, t)

    # ---- the interface of a way (`ways.py`) ------------------------------------------------------

    def _carried(self, name):
        row = self.row[name]
        return row, 0 if self.dead[row] else self.rate[row]

    def retire(self, key):
        """The set `key` leaves the family: its row has no event and no refresh from now on."""
        k = self.set_rows[key]
        self.amounts.change(k, self.run.now, self.rate[k])
        self.dead[k] = True
        self.version[k] += 1
        self.alive = not self.dead.all()
        self.next_course((key,))

    def peek_of(self, key):
        """The time of the next event of the row of the set `key`, or inf: the events of the other rows
        change nothing that a read of it gives (`Way.peek_of`)."""
        return self.lines.peek_of({self.set_rows[key]})

    def answers_at(self, t, incoming, flows):
        return {f'{flow}.actual_rate': float(self.rate[self.row[flow]]) for flow in flows}

    def step(self, levels=()):
        """The next row that reaches its bound: the store is put on its bound, and the flow stops
        there. Gives the stores and the rates that change. The course of the set of the row grows,
        and so does that of each row whose store starts its line again (`Way.next_course`)."""
        self.lines.prune()
        reach, k, _, bounded = heapq.heappop(self.due)
        for end in (self.source[k], self.sink[k]):
            if end >= 0:
                self.y[end], self.since[end] = self.lines.value(end, reach), reach
        put_bounds(self, self.y, self._bounds(reach, k, bounded))
        rows = {k}
        for name in levels:
            # A store whose grouped placement kept its incoming level starts its line again there.
            if name in self.place:
                end = self.place[name]
                self.y[end], self.since[end] = levels[name], reach
                rows.update(np.flatnonzero((self.source == end) | (self.sink == end)).tolist())
        self._start(k, reach)
        self.next_course(self.keys[row] for row in sorted(rows))
        stores = [self.stores[end] for end in (self.source[k], self.sink[k]) if end >= 0]
        return stores, [f'{self.flows[k]}.actual_rate'], True

    def _bounds(self, reach, k, bounded):
        for end, kind in self.lines.bounds(k, bounded):
            yield reach, self.stores[end], kind

    def snap(self, t=None, through=None):
        """Put the rows whose contact is due on their bounds at the moment's time. The course of the set
        of each grows (`Way.next_course`)."""
        changed, met, rows = [], [], []
        self.lines.prune()
        while self.due:
            reach, k, _, bounded = heapq.heappop(self.due)
            rows.append(k)
            at = reach if t is None else t
            for end in (self.source[k], self.sink[k]):
                if end >= 0:
                    self.y[end], self.since[end] = self.lines.value(end, at), at
                    self.slope[end] = 0.0
                    changed.append(self.stores[end])
            met.extend(put_bounds(self, self.y, self._bounds(reach, k, bounded)))
            self.version[k] += 1
            if through is None:
                break
            self.lines.prune()
            if not self.due or self.due[0][0] > through:
                break
        self.next_course(self.keys[k] for k in rows)
        return changed, met
