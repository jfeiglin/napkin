"""Lines: the connected sets whose rates read nothing that moves, run together on one network, at any
size (R-A4a-04, "lines").

The requests and capacities of such a set, of its flows and of its endpoints, change only at key
times. So its rates hold from moment to moment, and each store is a straight line between moments. A
moment is a key time, or the time at which a line reaches a bound. At a moment, only the coupled parts
that the change reaches are solved again (`network.Instant`): the parts of the flows at the store
that met its bound, of the flows whose requests or capacities changed, and of the stores that left a
bound since they were last solved. Every other store keeps its line, so the cost of a moment does not
grow with the number of rows.

The rates of a moment are those that hold just after it (`network.Instant.settle`), as the oracle
settles them, so a run is the same whether a moment falls on it or not: a store rests on a bound
while it holds exactly that value and its sharing keeps it there; one that its sharing moves off a
bound is free just after, and its part is solved with it free (where that would move it back past its
bound, no rates hold just after, and the run stops by name). A store that the closed form of groups
moves off a bound (below), which a release would not change, leaves it, and its part is solved again
at the next moment of the lines (the horizon is one), from where it is then. That solve gives the part
the values that it has, so it changes no line and no rate: a change of the lines grows the course of
the sets whose lines or rates it changes, and of no other (`Lines._reached`).

**Downstream only.** Where every flow of the sets is directed and rigid (it never carries more than
its request: `Plan.rigid`) and no endpoint has a capacity or a request, every part has the closed
form of groups in supply order (`sharing.groups`) while no store rests on its upper bound with
inflows and no flow asks less than a claim (`sharing.downstream`): the outflows of a store at its
lower bound share what flows in, every other flow carries its request within its capacity. A flow's
rate then depends only on what is upstream of it. So when a store meets or leaves its bound, only
the outflows of that store, and of the stores at their lower bound downstream of it, change; a
moment solves those groups alone, upstream first, with the same arithmetic (`sharing.Downstream`),
and every other rate is the one that the whole part would give again. This holds while every solve
of the sets has been of a closed form: once the selection order solves a part, or a store rests on
its upper bound with inflows, moments solve whole parts.

The recorder takes a piece of each store at each change of its line, and a piece of what the network
gives of each flow (`Flows`: an actual rate, a route's signed rate, a served fraction) at each change
of it: all are exact.
"""

from __future__ import annotations

import heapq
import math

import numpy as np

from ...core import expr as nodes
from ...core.errors import digits
from .. import sharing
from ..allocation import StockFaces
from ..continuous.transfers import HeldAmounts
from ..failures import SimulationError
from ..requests import requests, within_band, zero_or_more
from ..surfaces import held_net
from .contacts import continued_lines, put_lines
from .family import Columns
from .held import HeldLines, HeldState, due_through
from .network import BACKWARD, FORWARD, IN, OUT, SIDES, Asked, Instant, network_of
from .plan import LINES


class LineState(HeldState):
    """The line of each store of a way whose values hold between moments (Lines, and a declared
    solver whose problem holds): from its value `y` at the time `since`, the store moves at the rate
    `slope` (`held.HeldState`, which reads the lines). `y` is the array that the way holds as its own
    `y`, which the stocks read. A new line or a contact changes the `version` of the line; `due` is
    the heap of (time, store, version) of the lines that reach a bound. Only the operations here
    change a line: the way's own, and the contacts of the way (`contacts.py`)."""

    def __init__(self, y, since):
        self.y, self.since = y, since
        self.slope = np.zeros(len(y))
        self.version = np.zeros(len(y), dtype=np.int64)
        self.due = []

    def start(self, s, value, t, slope):
        """Store s starts a new line at time t, from `value` at the rate `slope`."""
        self.y[s], self.since[s], self.slope[s] = value, t, slope
        self.version[s] += 1

    def reaches(self, s, reach):
        """The present line of store s reaches a bound at the time `reach`."""
        heapq.heappush(self.due, (reach, s, int(self.version[s])))

    def drop(self, s):
        """The present line of store s has no event from now on."""
        self.version[s] += 1

    def end(self):
        """No line has an event from now on."""
        self.due = []

    def contacts(self, through):
        """(time, store, kind) of each present line that reaches a bound through `through`."""
        for reach, s, version in due_through(self.due, through):
            if version == self.version[s]:
                yield reach, s, 'lower bound' if self.slope[s] < 0 else 'upper bound'

    def meet(self, t=None, through=None, invalidate=True):
        """Each line that is due through `through` (with no cutoff, the next one) meets its bound,
        and holds there from time t (or from the time at which it meets it); unless `invalidate` is
        false, its old prediction goes. Gives (time, store, kind) of each."""
        met = []
        while True:
            self.prune()
            if not self.due or (through is not None and self.due[0][0] > through):
                break
            at, s, _ = heapq.heappop(self.due)
            met.append((at, s, 'lower bound' if self.slope[s] < 0 else 'upper bound'))
            self.since[s], self.slope[s] = at if t is None else t, 0.0
            if invalidate:
                self.version[s] += 1
            if through is None:
                break
        return met

    def restart(self, levels, t):
        """The stores of `levels` ({store: value}) start their lines again at time t from their
        values, at their rates. Gives the stores."""
        for s, level in levels.items():
            self.y[s], self.since[s] = level, t
        return list(levels)


class Lines(HeldLines):
    """Sets of one run that run on lines, from the time `t` on (see the module). `keys` are the
    ids that the run gives the sets."""

    method, gathers, holds_rates = LINES, True, True
    # Its state (`Way.state`): the lines of its stores (`LineState`, whose values where they start are
    # the values of the arguments), what it asked and its rates, the flags of its stores (`instant`),
    # and its members, those of the sets that left it too, as they are; the constructor makes the rest
    # from its arguments, and the instant from the saved flags.
    saved = (
        'lines.since lines.slope lines.version lines.due value rate asked instant.lower instant.upper '
        'instant.selected stale selected closed members flows_of dead dead_flows alive amounts'
    )
    derived = (
        't0 sets keys plan recorder columns net recorded flows stores requests request_nodes capped '
        'capacities end_settings stepped y lines lower upper faces instant place row leg_rows owner '
        'flow_owner stopped'
    )

    def __init__(self, run, sets, values, t, keys, saved=None):
        plan = self.plan = run.plan
        self.t0 = float(t)
        self.sets = list(sets)  # its sets, which a checkpoint names (`saved.py`)
        keys = self.keys = list(keys)
        self.run, self.recorder, self.columns = run, run.recorder, Columns(run)
        stores = [name for connected in sets for name in connected.stores]
        place = {name: k for k, name in enumerate(stores)}
        self.net, connections, self.recorded = network_of(run, sets, stores)
        self.flows, self.stores = self.net.flows, stores
        self.requests = [connection.request for connection in connections]
        self.request_nodes = [nodes.ref(name) for name in self.requests]  # for the band of each request
        self.capped = [k for k, connection in enumerate(connections) if connection.capacity is not None]
        self.capacities = [connections[k].capacity for k in self.capped]
        self.end_settings = []  # (side, store, which, engine name)
        for (store, side), end in plan.ends.items():
            if store in place:
                self.end_settings.append((SIDES.index(side), place[store], 'request', end.request))
                if end.capacity is not None:
                    self.end_settings.append((SIDES.index(side), place[store], 'capacity', end.capacity))
        self.stepped = frozenset(name for connected in sets for name in connected.stepped)
        self.y = np.array([float(values[name]) for name in stores])
        self.lines = LineState(self.y, np.zeros(len(stores)))
        self.lower = np.array([run.bounds[name][0] for name in stores])
        self.upper = np.array([run.bounds[name][1] for name in stores])
        self.faces = StockFaces.of(run, stores, self.lower, self.upper)
        self.value = np.zeros(len(self.flows))  # what the network gives of each flow
        self.amounts = HeldAmounts(t, len(connections))
        self.rate = np.zeros(len(connections))  # the rate of each connection
        self.stale = set()  # the stores that left a bound since their part was solved
        # (a time, the stores that go on toward a bound at it that the solve there stops: `_stops`). Only
        # a solve at that time reads it, and one that finds a store that goes on stopped adds it; a
        # restored instance solves again what it reads.
        self.stopped = (None, frozenset())
        # What the lines asked, and the instant of their flags, which a restored instance has (`saved`).
        self.asked = None if saved is None else saved['asked']
        self.instant = None
        if self.asked is not None:
            self.instant = Instant(self.net, self.asked, saved['instant.lower'], saved['instant.upper'])
        # Whether a moment may solve downstream only (see the module).
        self.closed = (
            self.net.plain
            and all(
                plan.rigid(plan.flows[flow], run.held)
                for flow in self.flows
                if plan.flows[flow].source is not None or plan.flows[flow].sink is not None
            )
            and not any(plan.settled(end) for (store, _), end in plan.ends.items() if store in place)
        )
        self.selected = False  # whether the general path of rule E has answered a part (`Instant.selected`)
        self.place = place
        self.row = {name: k for k, name in enumerate(self.flows)}
        self.leg_rows = (
            self.row if self.net.plain else {name: k for k, name in enumerate(self.net.connections)}
        )
        # The stores of each set, by its id, and the stores whose sets left the lines; the set of each
        # store and of each flow.
        self.members = {key: [place[name] for name in connected.stores] for key, connected in zip(keys, sets)}
        self.owner = [key for key, connected in zip(keys, sets) for _ in connected.stores]  # by store
        self.flow_owner = {
            self.row[name]: key for key, connected in zip(keys, sets) for name in connected.flows
        }
        self.dead = np.zeros(len(stores), dtype=bool)
        self.dead_flows = np.zeros(len(self.flows), dtype=bool)
        self.flows_of = {
            key: [self.row[name] for name in connected.flows] for key, connected in zip(keys, sets)
        }
        self.alive = bool(self.members)

    def __len__(self):
        return len(self.flows)

    # ---- what is asked --------------------------------------------------------------------------

    def _asked(self, t):
        """What the connections and the endpoints ask at time t, a moment, which the lines accept."""
        columns, count = self.columns, len(self.stores)
        within = within_band(self.plan.units.comparisons, self.request_nodes)
        raw = np.array(columns.at(self.requests, t), dtype=float)
        request = asked_of(self.net, raw, t, accepted=True, within=within)
        capacity = np.full(len(self.rate), math.inf)
        # A capacity or the request of an end below zero inside the band of `capacity >= 0` or
        # `request >= 0` counts as zero (changes 48 and 50).
        comparisons = self.plan.units.comparisons
        if self.capped:
            capacity[self.capped] = zero_or_more(
                columns.at(self.capacities, t),
                within=within_band(comparisons, [nodes.ref(name) for name in self.capacities]),
                exempt=self.net.free_pipe[self.capped],
            )
        end_request, end_capacity = np.zeros((2, count)), np.full((2, count), math.inf)
        if self.end_settings:
            found = columns.at([name for *_, name in self.end_settings], t).tolist()
            for (side, s, which, name), number in zip(self.end_settings, found):
                setting = number
                if number < 0:
                    setting = zero_or_more([number], within=within_band(comparisons, [nodes.ref(name)]))[0]
                (end_request if which == 'request' else end_capacity)[side, s] = setting
        for what, numbers, finite in (
            ('capacity', capacity, False),
            ('outflow or inflow request', end_request, True),
            ('outflow or inflow capacity', end_capacity, False),
        ):
            bad = np.isnan(numbers) | (numbers < 0) | (np.isinf(numbers) if finite else False)
            if numbers is capacity:
                bad &= ~self.net.free_pipe
            if bad.any():
                where = np.argwhere(bad)[0]
                part = (
                    self.net.connections[where[0]]
                    if numbers.ndim == 1
                    else f'{self.stores[where[1]]}.{SIDES[where[0]]}'
                )
                raise SimulationError(
                    f'{part}: a {what} that is {digits(numbers[tuple(where)])} at {digits(t)} h',
                    kind='bad_setting',
                )
        return Asked(request, capacity, end_request, end_capacity)

    # ---- lines ------------------------------------------------------------------------------------

    def _flags(self, stores, t):
        """Set the flags of stores from their values at time t. A store that goes on toward a bound
        inside its band (`_going`) is free."""
        for s in stores:
            value = self.lines.value(s, t)
            going = self._going(s, t, value)
            self.instant.lower[s] = self.faces.at_lower(s, value) and going >= 0
            self.instant.upper[s] = self.faces.at_upper(s, value) and going <= 0

    def _going(self, s, t, value):
        """The direction in which the lines through t moved store s toward a bound inside its band, at its
        value there (`Run.approaching`): 1 toward its upper bound, -1 toward its lower; 0 for none, and
        where the solve at t stopped it (`_stops`)."""
        at, stopped = self.stopped
        if at == t and s in stopped:
            return 0
        return self.run.approaching((self.stores[s],), t, (value,))[0]

    def _stops(self, t, solved):
        """Whether the parts `solved` ((part, its stores, the values of its flows) of each) stop a store
        that goes on toward a bound (`_going`): where its net rate with it free, from the values of its
        flows, moves it on toward that bound by no more than the band of its rates (`StockFaces.rest`,
        within the roundoff of its flows: `surfaces.held_net`), it counts as on the bound, as the rule of
        every method has it (`surfaces.held_flags`). Such a store is kept for t (`stopped`), and the
        parts are solved again with it flagged."""
        net, value = self.net, None
        stopped = set()
        for _, stores, _ in solved:
            for s in stores:
                going = self._going(s, t, self.lines.value(s, t))
                if not going:
                    continue
                if value is None:
                    value = self.value.copy()
                    for part, _, found in solved:
                        value[part] = found
                incoming = net.carried(value, self.asked, net.ends[IN].of(s))
                outgoing = net.carried(value, self.asked, net.ends[OUT].of(s))
                inflow, outflow = float(incoming.sum()), float(outgoing.sum())
                moves = held_net(inflow - outflow, inflow + outflow, lambda: (incoming, outgoing))
                if not going * moves > self.faces.rest(s, going):
                    stopped.add(s)
        if not stopped:
            return False
        at, before = self.stopped
        self.stopped = (t, frozenset(stopped | (before if at == t else set())))
        return True

    def _solve(self, t, seeds):
        """Solve the parts of the flows `seeds` at time t; gives the stores whose flows changed. Where the
        parts stop a store that goes on toward a bound (`_stops`), they are solved again with it flagged,
        and the solve that it stopped leaves no mark: its count of general solves and its notes go."""
        instant = self.instant
        selected, notes = instant.selected, len(instant.notes)
        while True:
            solved = self._parts(t, seeds)
            if not self._stops(t, solved):
                break
            instant.selected = selected
            del instant.notes[notes:]
        self._noted(t)
        net, touched = self.net, set()
        for part, stores, found in solved:
            for g, value in zip(part, found.tolist()):
                if value != self.value[g]:
                    self.value[g] = value
                    self.recorder.add(self.recorded[g], t, value, 0.0)
            # A leg's rate follows its request too, which can change while its fraction holds.
            mine = np.concatenate([net.conns.of(g) for g in part]) if not net.plain else np.array(part)
            rates = net.carried(self.value, self.asked, mine)
            for c in mine[rates != self.rate[mine]].tolist():
                self.amounts.change(c, t, self.rate[c])
                for s in (net.source[c], net.sink[c]):
                    if s >= 0:
                        touched.add(int(s))
            self.rate[mine] = rates
            for s in stores:
                self.stale.discard(s)
        return touched

    def _parts(self, t, seeds):
        """The parts of the flows `seeds` at time t, each settled (`network.Instant.settle`): (the part,
        its stores, the values of its flows) of each, in the order in which they are solved."""
        instant, net = self.instant, self.net
        solved, done = [], set()
        pending = [int(f) for f in seeds]

        def ends(flows):
            return {
                int(s)
                for g in flows
                for c in ([g] if net.plain else net.conns.of(g).tolist())
                for s in (net.source[c], net.sink[c])
                if s >= 0
            }

        while pending:
            f = pending.pop()
            if f in done:
                continue
            # The flags of the stores of the part are the state at t; a change of a flag can widen or
            # narrow the part, so the part is found again until its flags hold. The seed's own ends
            # are in its part: their flags are set first.
            self._flags(ends([f]), t)
            while True:
                part = instant.part(f)
                stores = ends(part)
                before = [(bool(instant.lower[s]), bool(instant.upper[s])) for s in stores]
                self._flags(stores, t)
                if before == [(bool(instant.lower[s]), bool(instant.upper[s])) for s in stores]:
                    break
            solved.append((part, stores, np.array(instant.settle(part))))  # a copy: the next part is solved
            done.update(part)
        return solved

    def _noted(self, t):
        """Trace each answer of rule E that is not its one fixed point, with the words of its note
        (`Instant.notes`, `sharing.general`): the greatest of several, the one that one class at each
        endpoint gives, or the state that the sweeps of a part too large for the exact search reach."""
        for f, words in self.instant.notes:
            self.recorder.entry(t, 'settle', self.flows[f], sharing=words)
        self.instant.notes.clear()

    def _lines(self, t, stores, forced=()):
        """Start again the line of each store whose rate changed (or that is `forced`), from its
        value at t."""
        net, instant, lines = self.net, self.instant, self.lines
        for s in sorted(set(stores) | set(forced)):
            incoming, outgoing = self.rate[net.ends[IN].of(s)], self.rate[net.ends[OUT].of(s)]
            inflow, outflow = float(incoming.sum()), float(outgoing.sum())
            slope = inflow - outflow
            value = lines.value(s, t)
            low, high = self.faces.at_lower(s, value), self.faces.at_upper(s, value)
            if (low or high) and not self._going(s, t, value):
                # A store that goes on toward its bound is free: its line meets the bound at its root.
                # A store at its bound, held or released (`Instant.settle`): a rate within the
                # roundoff of its flows holds it there, at a rate of zero (`books.py`).
                slope = held_net(slope, inflow + outflow, lambda: (incoming, outgoing))
                if (low and slope < 0) or (high and slope > 0):
                    raise SimulationError(
                        f'{self.stores[s]}: local sharing moves it past its bound at {digits(t)} h',
                        kind='past_bound',
                    )
                if slope != 0.0 and (instant.lower[s] or instant.upper[s]):
                    # Held by the closed form of groups (`_downstream`), which a release would not
                    # change: it leaves all the same, and its part is solved again at the next moment.
                    self.stale.add(s)
            self._restarted(s, value, t, slope, forced)

    # ---- moments ----------------------------------------------------------------------------------

    def begin(self):
        """Every set from its start."""
        self.next_course()
        t = self.t0
        self.asked = self._asked(t)
        count = len(self.stores)
        self.instant = Instant(self.net, self.asked, np.zeros(count, dtype=bool), np.zeros(count, dtype=bool))
        while True:
            # A set that a moment builds again can stop a store that goes on toward a bound (`_stops`): the
            # instant is solved again with it flagged, and the solve that it stopped leaves no mark.
            self._flags(range(count), t)
            self.value = self.instant.values(after=True)
            if not self._stops(t, [(np.arange(len(self.flows)), range(count), self.value)]):
                break
            self.instant.selected = 0
            self.instant.notes.clear()
        self._noted(t)
        self.selected = bool(self.instant.selected)
        self.rate = self.net.carried(self.value, self.asked)
        for k, name in enumerate(self.recorded):
            self.recorder.add(name, t, float(self.value[k]), 0.0)
        self._lines(t, (), forced=range(count))

    def _moment(self, t, seeds, forced=()):
        """Solve again the parts of the flows `seeds` and of the stores that left a bound, or, where
        a moment may, the groups downstream of the stores `forced` and of those (see the module)."""
        net = self.net
        touched = None
        if self.closed and not self.selected and not seeds and not self._approached(t):
            touched = self._downstream(t, set(forced) | self.stale)
        if touched is None:
            seeds = set(seeds)
            for s in set(self.stale) | set(forced):
                seeds.update(net.of[net.ends[OUT].of(s)].tolist())
                seeds.update(net.of[net.ends[IN].of(s)].tolist())
            touched = self._solve(t, sorted(seeds)) if seeds else set()
            self.selected = self.selected or bool(self.instant.selected)
        self._lines(t, touched, forced)

    def _approached(self, t):
        """Whether a store of the lines went on toward a bound inside its band through t (`_going`): the
        moment solves whole parts then, which stop it where they do not move it on (`_stops`)."""
        place = self.place
        return any(
            self._going(place[name], t, self.lines.value(place[name], t))
            for name in self.run.approaches
            if name in place
        )

    def _downstream(self, t, changed):
        """The groups downstream of the stores `changed`, whose flags are set again at t, upstream
        first (see the module, and `sharing.Downstream`); gives the stores whose flows changed. The
        stores that the groups reach are flagged at t as a part's stores are. None, with no rate
        changed, where a store rests on its upper bound with inflows, where the stores at their lower
        bound pass supply around a ring, or where an outflow asks less than a claim
        (`sharing.downstream`): the whole parts are solved then."""
        instant, net = self.instant, self.net
        lower, upper = instant.lower, instant.upper
        self._flags(changed, t)
        flagged = set(changed)
        region = set(changed)
        stack = list(region)
        while stack:
            for d in net.sink[net.ends[OUT].of(stack.pop())].tolist():
                if d >= 0 and d not in flagged:
                    flagged.add(d)
                    self._flags((d,), t)
                    if lower[d]:
                        region.add(d)
                        stack.append(d)
        if (upper & (net.counts[IN] > 0)).any():
            return None
        part = sharing.Downstream(instant, sorted(region), self.value)
        found = sharing.share(part)
        if found is None:
            return None  # a ring, or a request that is no claim: the whole parts answer it
        touched = set()
        for f, rate in zip(part.flows, found.tolist()):
            if rate != self.value[f]:
                self.amounts.change(f, t, self.rate[f])
                self.value[f] = self.rate[f] = rate
                self.recorder.add(self.recorded[f], t, rate, 0.0)
                touched.update(int(e) for e in (net.source[f], net.sink[f]) if e >= 0)
        self.stale -= flagged
        return touched

    def _moved(self, t, forced=()):
        """A moment of the lines at time t (`_moment`) for the stores `forced`, and the course of each
        set whose lines or rates it changed grows (`_reached`). Gives the stores whose lines started
        again and the flows whose values changed, as indexes."""
        versions, values, rates = self.lines.version.copy(), self.value.copy(), self.rate.copy()
        self._moment(t, (), forced=forced)
        stores = np.flatnonzero(self.lines.version != versions).tolist()
        flows = np.flatnonzero(self.value != values).tolist()
        carried = self.net.of[np.flatnonzero(self.rate != rates)].tolist()
        self.next_course(self._reached(stores, (*flows, *carried)))
        return stores, flows

    def finish(self, t):
        """At the horizon, as at any moment: the parts of the stores that left a bound are solved
        again, so the values read at the horizon follow the state there."""
        self.stale -= {s for s in self.stale if self.dead[s]}
        self._moved(t)

    # ---- the interface of a way (`ways.py`) ------------------------------------------------------

    def _carried(self, name):
        row = self.leg_rows[name]
        return row, 0 if self.dead_flows[self.net.of[row]] else self.rate[row]

    def retire(self, key):
        """The set `key` leaves the lines: its stores have no event from now on."""
        self.next_course(self._reached(self.members[key]))
        for s in self.members.pop(key):
            self.dead[s] = True
            self.lines.drop(s)
            self.stale.discard(s)
        for f in self.flows_of.pop(key):
            for c in (f,) if self.net.plain else self.net.conns.of(f):
                self.amounts.change(c, self.run.now, self.rate[c])
            self.dead_flows[f] = True
        self.alive = bool(self.members)

    def answers_at(self, t, incoming, flows):
        answers = {}
        for flow in flows:
            row = self.row[flow]
            answers[self.recorded[row]] = float(self.value[row])
            if not self.net.plain:
                for c in self.net.conns.of(row):
                    answers[f'{self.net.connections[c]}.actual_rate'] = float(self.rate[c])
        return answers

    def step(self, levels=()):
        """The next line that reaches its bound, where the run stands (`Run._settle_event`): the store
        is put on its bound, and the parts of its flows are solved again. Gives the stores whose lines
        and the rates whose values change. The moment solves again the parts of the store, of the
        stores whose lines start again (`levels`) and of the stores that left a bound (`stale`), and
        the course of each set whose lines or rates it changed grows (`_moved`)."""
        reach = self.peek()
        (store,) = put_lines(self, invalidate=False)
        s = self.place[store]
        forced = (s, *continued_lines(self, levels, reach)) if levels else (s,)
        stores, flows = self._moved(reach, forced)
        return [self.stores[k] for k in stores], [self.recorded[g] for g in flows], True

    def snap(self, t=None, through=None):
        """Put each due store on its bound at the time of the moment. The course of the set of each grows
        (`_reached`)."""
        met = put_lines(self, t, through)
        self.next_course(self._reached([self.place[name] for name in met]))
        return met, met

    def peek_of(self, key):
        """The time of the next event of the lines of the stores of the set `key`, or inf
        (`Way.peek_of`). A store that left a bound has its part solved again at the next event of the
        lines, of any set (`stale`), but that solve gives it the same line (`_reached`): the next event
        of its set is the next event of its own lines too."""
        return self.lines.peek_of(set(self.members[key]))

    def _reached(self, stores, flows=()):
        """The ids of the sets whose course a change grows (`Way.next_course`), in their order: the sets
        of the stores `stores` (indexes of `place`) whose lines it started again, ended or put on a
        bound, and of the flows `flows` (rows of `value`) whose values or rates it changed. A change
        reaches no other set.

        A store that left a bound (`stale`) has its part solved again at the next moment of the lines,
        of any set, from where it is then: off its bound, with its flag cleared. Its flag gave no value
        of its part another number. On the closed form of groups, the outflows of a store at its lower
        bound that their requests do not empty carry their requests within their capacities, as those
        of a free store do (`sharing.downstream`, `sharing.water`). On the general path, a store that
        its net rate moves off a bound and that couples its connections is free at once
        (`network.Instant.settle`), so one that left a bound there couples none, and its flag is in no
        point of its part. The flags of the other stores of its part hold until an event of theirs,
        and an event at the time of the moment is a store that the moment puts on its bound too
        (`step`). So that solve gives the part the values that it has: it changes no line and reaches
        no set, and the window of a prediction on its set does not end there (`peek_of`). The course
        of each set grows where a moment changes one of its lines or values (`_moved`), so a solve
        that changed one all the same would grow it there, at an event that the run meets before any
        time after it."""
        return sorted({*(self.owner[s] for s in stores), *(self.flow_owner[f] for f in flows)})


def exempt_of(net):
    """The connections whose request may be below zero: the legs of a route (the request that the
    route's sign names may cross zero) and the free pipes (`requests`)."""
    if net.plain:
        return net.free_pipe
    return (net.roles == FORWARD) | (net.roles == BACKWARD) | net.free_pipe


def asked_of(net, raw, t, *, accepted, within=None, authored=None):
    """The requests of the connections from the values of their request names at time t: a leg of a
    route reads the positive part of the route's signed request in its direction, and any other
    request follows the rule of its sign at a state that the method accepts or at a trial state
    (`engine.requests.requests`, which gives `within` and `authored`)."""
    if not np.isfinite(raw).all():
        k = int(np.flatnonzero(~np.isfinite(raw))[0])
        raise SimulationError(
            f'{net.connections[k]}: a request that is {digits(raw[k])} at {digits(t)} h', kind='bad_setting'
        )
    request = requests(
        raw, t, net.connections, accepted=accepted, within=within, exempt=exempt_of(net), authored=authored
    )
    if not net.plain:
        forward, backward = net.roles == FORWARD, net.roles == BACKWARD
        request[forward] = np.maximum(raw[forward], 0.0)
        request[backward] = np.maximum(-raw[backward], 0.0)
    return request
