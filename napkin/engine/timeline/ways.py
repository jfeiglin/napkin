"""The ways of a run: the instances that run its connected sets between moments, and what a moment
does to them.

A connected set runs on one of four methods (`plan.Connected.method`): lines (`lines.py`), the sparse
integrator (`sparse.py`), or one of the two of a declared solver (`declared.py`). `Ways` holds
the instances of a run, each of one or more sets, and gives every engine of the run the same few
operations:

- the value of a store and the rate of a flow at a time inside the present window of its instance;
- `make_next()`, which makes the next step or segment of each instance at one place, between two
  moments (`Run.ahead`); `peek()`, the time of the next event inside an instance (a store that
  reaches or leaves a bound, the end of a segment or of a step of the solver), a read; and `step()`,
  which commits it;
- `decide()`, the door where each way that moves and has no step decides the start of its next
  segment, in each settling of a moment (`Moment.settle`); a way decides there, where it starts and
  where it makes its next step, and no read decides (`Sparse.decide`);
- `publish`, at the places of a moment only (`_hold`, `opening`, `sample`): a read of an answer
  (`shared_value`) reads what the run published;
- `cut(t)`: an instance whose next segment or step was made past a moment commits it up to there;
- `build(sets, values, t)` and `retire(ids)`.

**Moments change sets by rebuilding them.** An occurrence's flows join and leave the network at
moments, a stage writes a store or a value that a rate reads, and a rate that another set reads
changes. The sets that such a change touches are retired from their instances at the moment, the
connected sets of what they held (with the flows that joined, without those that left) are found
again (`plan.connect`), and new instances start from the state there; every other set goes on in its
instance. So a connected set gains and loses members at moments, and each way takes it as it is:

- **lines** hold many sets in one instance: a retired set's rows are dead in it (no event, no
  refresh), and the touched sets of one moment form one new instance of them for each level (below);
- **a sparse set** and **a declared solver's set** are one set each: the instance
  goes, and a new one starts. A declared solver keeps its `solve.Solver` for the whole run (`kept`),
  with its last problem and answer (`last`), and the references of its stored numbers.

**Levels.** A set whose requests or capacities, or whose solver's problem, read the actual rates or
the results of another set settles after it: its level is one more than the levels of the sets that
it reads. Instances are made level by level, so a setting reads rates that are settled, and each
affected solver is solved once, in dependency order. A rate or a result that another set reads
changes at a moment or at an event of its instance; the sets that read it are touched then. A set
whose settings read a rate that moves between moments (of a sparse set, or of a
set that follows one) integrates with that set (D3): the sets run in one instance of the sparse
integrator, level by level, each reading the rates that the levels before it give at the same time
and state, and a moment that builds one of them again builds them all. A set of a declared solver
whose problem moves runs alone: a set that would follow it, or that it would follow, stops the run
by name.

**A rate read in a round** (D5; docs/design/decisions.md, change 27): in a moment the stages commit
first and the flows are shared again after, so while the stages of a round run, and its conditions
once a firing has changed something, every rate and result that the settling decides (of local
sharing as of a declared solver, a flow from SOURCE to SINK too) is the one of the last settling.
Each affected set publishes its numeric answers after the sharing. An untouched sparse
set publishes the answers of its incoming segment at the moment's time where the run arrives there
(`opening`), and, in a moment that an event makes, the answers of its next segment after the first
settling, where it decided (`sample`); a read reads what the set published. A flow that joins
reads zero and a flow that leaves keeps its opening rate until the settling retires it.
"""

from __future__ import annotations

import heapq
import math
from bisect import insort
from contextlib import contextmanager
from copy import copy, deepcopy
from dataclasses import dataclass, replace
from graphlib import TopologicalSorter
from itertools import chain

from ...core import expr as nodes
from ...core.errors import ExpressionError
from ...core.fold import walked
from ...core.union_find import UnionFind
from ..failures import InternalFault, SimulationError
from ..solve import Solver
from .declared import DeclaredWay, MovingDeclared
from .kept import Kept
from .lines import Lines
from .plan import ROUTE, applies, choose, holds, refusal
from .reads import Held
from .sparse import Sparse
from .way import Lifecycle

# The classes in installation order, keyed by the method name a checkpoint saves (`config.METHODS`).
WAYS = {way.method: way for way in (Lines, Sparse, DeclaredWay, MovingDeclared)}


def moves(connected):
    """Whether the rates of a connected set move between moments: what the class of its method says
    (`Way.moves`). This is the one place that asks it of a set; an instance says it of itself."""
    return WAYS[connected.method].moves


def _added(total, amount):
    """Propagate the first unreadable connection to the endpoint total."""
    if type(total) is Held:
        return total
    if type(amount) is Held:
        return amount
    return total + amount


@dataclass(frozen=True)
class Placement:
    """How new connected sets run together (`Ways.placed`): the sets, each with its method; the
    level of each; the new sets whose rates or results each reads, by their indexes; the groups of the
    indexes of the sets that integrate in one instance, in the order of their first sets; the refusal of
    each set that its method cannot hold, by its index; and what is wrong with the sets on every method, or
    None. A run with either stops."""

    sets: list
    levels: list
    suppliers: list
    joined: list
    refused: dict
    problem: SimulationError | None

    def failure(self):
        """The failure that stops a run of these sets, or None."""
        return next(iter(self.refused.values()), self.problem)


def _batches(placement):
    """The set indices of each instance in installation order, and whether they integrate together.
    An instance takes each rate that holds as it finds it, so it comes after the instances of the new sets
    that it reads (`_depths`). Of one depth, the sets that integrate together come first, then those that
    run in one instance (`Way.gathers`), then each set of no declared solver, then each set of one, in
    their order."""
    made, level = placement.sets, placement.levels
    batches = {}
    for members, depth in zip(placement.joined, _depths(placement), strict=True):
        batches.setdefault(depth, []).append(members)
    for depth in sorted(batches):
        gathered, alone = [], []
        for members in batches[depth]:
            if len(members) > 1:
                yield sorted(members, key=level.__getitem__), True
                continue
            (index,) = members
            (gathered if WAYS[made[index].method].gathers else alone).append(index)
        if gathered:
            yield gathered, False
        for index in sorted(alone, key=lambda index: made[index].solver is not None):
            yield [index], False


def _depths(placement):
    """The depth of each group of `Placement.joined`: more than that of each other group that it reads.
    A set alone has its level at least. A group that integrates together reads rates that hold, of sets
    at any level, beside those that its own sets give it."""
    group_of = {index: k for k, members in enumerate(placement.joined) for index in members}
    reads = {
        k: {group_of[supplier] for index in members for supplier in placement.suppliers[index]} - {k}
        for k, members in enumerate(placement.joined)
    }
    depths = [0 if len(members) > 1 else placement.levels[members[0]] for members in placement.joined]
    for k in TopologicalSorter(reads).static_order():
        depths[k] = max([depths[k], *(depths[supplier] + 1 for supplier in reads[k])])
    return depths


class Ways:
    """The instances of the ways of one run (see the module)."""

    def __init__(self, run):
        self.run, self.plan = run, run.plan
        self.sets = {}  # set id -> (Connected, its instance)
        self.set_of = {}  # store or flow -> the id of its set
        self.levels = {}  # set id -> its level
        self.readers = {}  # engine name -> the ids of the sets whose settings read it
        self.result_of = {}  # a result of a declared solver that is no rate -> the id of its set
        self.kept, self.last = {}, {}  # solver id -> its `solve.Solver`; -> (last problem, answer)
        # Solver id -> the last problems that a set of the solver formed (`Former.problems`), where
        # the set left since the last build: a set of the solver that the next build makes takes them
        # (`left_problem`). A build drops those that it does not take, a checkpoint holds none, and a
        # projection has its own (`former._Formed`).
        self.left = {}
        self.references = {}  # a stored number that a solver determines -> its reference
        self.instances = []
        # The first set id of each instance whose answers the run samples (`sample`): the time at which
        # it last published them, or None.
        self.sampled = {}
        self.moving_solvers = {}  # set ids of solvers whose incoming record needs its prepared prefix
        self.followers = set()  # ids of sets that sample another instance's incoming segment
        self.grouped = set()  # the ids of the sets that integrate with others in one instance
        self._next = 0
        # A count that grows at each change of what the ways give a read at the time of the run: an
        # instance that publishes, a set that leaves or joins, an observation or a cut of a moment
        # (`Triggers._read_once`).
        self.version = 0
        # What `registered` found, and whether a set joined or left since (`_register`, `retire`).
        self._registered, self._stale = None, True
        # The sets that a prediction reads while it is made, each with its course at the first read
        # (`noted`, `course`), or None while no prediction is made.
        self.noting = None
        # What the constructors of the instances found of the structure of their sets, each kept
        # until what it read changes, or an occurrence that owns a name of its key finishes
        # (`kept.Kept`, `Sparse._structure`).
        self.structures = Kept(run.plan)
        # The queue of next events (`make_next`, `peek`): the rank of each instance in cut order
        # (None: to find again), a heap of (time, rank, entry, instance) for the instances whose next
        # event holds, the entry of each such instance, and the instances that `make_next` asks, in
        # cut order.
        self._ranks = None
        self._due, self._held, self._asked = [], {}, []
        self._entries = 0

    # ---- what the ways hold now ----------------------------------------------------------------

    def registered(self):
        """Which names the sets hold: (each store and each flow of a set, each result of a declared
        solver whose problem moves between moments). It is one object from a change of these names to
        the next: a set that leaves and is made again with the same names changes none of them, so
        what was found of the names stays (`kept.Kept.follow`)."""
        if self._stale:
            self._stale = False
            found = (
                frozenset(self.set_of),
                frozenset(name for name in self.result_of if self.moving_result(name)),
            )
            if found != self._registered:
                self._registered = found
        return self._registered

    def instance_of(self, name):
        """The instance that holds a store or a flow, or None."""
        found = self.set_of.get(name)
        if found is None:
            return None
        if self.noting is not None:
            self.note(found)
        return self.sets[found][1]

    def rater(self, name):
        """The instance of a way that moves whose steps read the setting `name` on the sides of its
        switches (`Way.rated`), or None: a request or a capacity of one of its flows, of a leg of one of
        them (`flow.leg.request`), or of an endpoint at one of its stores (`store.inflow.capacity`). A
        read of the run reads such a rate on those sides (`Run.value`)."""
        for owner in (name.rsplit('.', 1)[0], name.rsplit('.', 2)[0]):
            key = self.set_of.get(owner)
            instance = None if key is None else self.sets[key][1]
            if instance is not None and any(rate == name for rate, _, _ in instance.rated):
                return instance
        return None

    def course(self, key):
        """The course of the set `key` in its instance (`Way.course_of`), or None where no instance
        holds it: what a prediction keeps of each set that it read, and compares (`Triggers`)."""
        found = self.sets.get(key)
        return None if found is None or found[1] is None else found[1].course_of(key)

    def note(self, key):
        """While a prediction is made (`noting`): the set `key` is read, with its course (`course`),
        and so is each set whose stores its instance follows (`Way.following`): what the instance
        gives reads their steps."""
        noting = self.noting
        if key in noting:
            return
        noting[key] = self.course(key)
        found = self.sets.get(key)
        instance = None if found is None else found[1]
        if instance is not None:
            for name in instance.following:
                found = self.set_of.get(name)
                if found is not None:
                    self.note(found)

    @contextmanager
    def noted(self, found):
        """While this holds, each set that a read of the ways asks for joins `found` (`note`)."""
        noting, self.noting = self.noting, found
        try:
            yield
        finally:
            self.noting = noting

    def value(self, store, t):
        """The value of a store of a set at a time inside its present window."""
        return self.instance_of(store).level_at(store, t)

    def rate(self, name, t):
        """An actual rate or a served fraction (`flow.actual_rate`, `flow.served_fraction`) at a
        time. The installed way gives the rate until the next settling, including for a flow
        whose occurrence finished in this round. A flow with no installed way reads zero."""
        instance = self.instance_of(name.rsplit('.', 1)[0])
        return 0.0 if instance is None else instance.rate_at(name, t)

    def held_rate(self, name):
        """Whether the active expression for a rate holds through the present segment."""
        way = self.instance_of(name.rsplit('.', 1)[0])
        return way is not None and (way.holds_rates or name in way.held_rates)

    def publish(self, instance, t, incoming=False, flows=None, held=False):
        """Publish one allocation and the endpoint totals it supplies. When sampling an incoming
        answer, defer an evaluation failure until a read needs that answer."""
        self.version += 1
        run = self.run
        try:
            answers = instance.answers_at(t, incoming, flows)
        except (SimulationError, ExpressionError, ArithmeticError) as problem:
            if not held:
                raise
            answers = dict.fromkeys(chain(*instance.outputs(flows)), Held(problem))
        run.share(answers)
        ends = {}
        for flow in instance.flows if flows is None else flows:
            for connection in run.plan.flows[flow].connections:
                amount = answers[f'{connection.name}.actual_rate']
                for store, side in ((connection.source, 'outflow'), (connection.sink, 'inflow')):
                    if store is not None:
                        ends[store, side] = _added(ends.get((store, side), 0.0), amount)
        for (store, side), installed in ends.items():
            total = installed
            # Only partial refreshes need the unchanged neighbours. At opening the installed
            # connections still carry the round's answer even if a stage changed membership.
            if flows is not None:
                total = 0
                for c in run.plan.incident(store, side):
                    total = _added(total, run.published.get(f'{c}.actual_rate', 0.0))
            run.share({f'{store}.{side}.actual_rate': total})
        if self.is_deferred(instance):
            self._sampled(instance, t)

    def shared_value(self, name):
        """A numeric answer of the last sharing: a read. A set whose answers move between moments
        published those of this moment where the run arrived (`opening`, `sample`), from its held
        inputs, branch choices and membership, before a stage wrote; so what a read gives does not
        depend on the reads before it."""
        found = self.run.published.get(name, 0.0)
        if type(found) is Held:
            raise found.problem
        return found

    def changed(self):
        """The published answers changed (`Run.share`): the version grows."""
        self.version += 1

    def opening(self, t):
        """The run arrives at a moment at time t: each way whose answers move between moments
        publishes those of t, before a stage reads or writes. A moving solver also prepares the fit
        of its incoming record there, before the stages write its inputs."""
        for key in self.moving_solvers:
            self.publish(self.sets[key][1], t, incoming=True)
        self.sample(t, every=True)

    def sample(self, t, every=False):
        """Each set that defers recording its step publishes its answers
        of time t, one time for the moment: every such set at an arrival (`opening`, `every`), and,
        where an event of a way is the moment, each set that its first settling did not build, after
        that settling (`Moment.settle`), where every way stands there and has decided (`decide`). A
        set that published at t is not asked again. A failure of their evaluation is held there
        (`Ways.publish`): it stops the run where a read takes one of them (`shared_value`), and an
        answer that no read takes fails nothing, as the side that the own contact of a step leaves,
        at that contact."""
        for key, at in self.sampled.items():
            if every or at != t:
                self.publish(self.sets[key][1], t, incoming=True, held=True)

    def result(self, name, t):
        """A result of a declared solver that is no rate: a stored number that it determines or an
        unknown of its own."""
        key = self.result_of[name]
        if self.noting is not None:
            self.note(key)
        return self.sets[key][1].level_at(name, t)

    def linear(self, store):
        """(value, rate, since) of a store whose line holds until its instance's next event, or
        None for a store that moves on a curve."""
        return self.instance_of(store).linear(store)

    def monotone(self, store):
        """Whether a store of a set only supplies or only receives the connections of its set, so
        that it only falls or only rises between moments."""
        connected = self.sets[self.set_of[store]][0]
        sides = set()
        for flow in connected.flows:
            found = self.plan.flows[flow]
            if found.kind == ROUTE and store in (found.source, found.sink):
                return False  # a signed rate moves it either way
            for connection in found.connections:
                if connection.source == store:
                    sides.add('out')
                if connection.sink == store:
                    sides.add('in')
        return len(sides) <= 1

    def cut_order(self):
        """A set records its rates before a supplier discards the segment those rates read."""
        if not self.followers:
            return self.instances
        readers = [self.sets[key][1] for key in sorted(self.followers, key=self.levels.get, reverse=True)]
        first = set(readers)
        return [*readers, *(way for way in self.instances if way not in first)]

    def decide(self, touched=()):
        """Each way that moves and has no step decides the start of its next segment, where it has not
        decided it (`Way.decide`), in the order of the instances, but those of the sets `touched`,
        which a settling builds again; a way that follows others asks them first. The run asks in each
        settling of a moment, after the cut of its arrival and before the sets that the settling touched
        are built again (`Moment.settle`), and where a checkpoint makes the ways again
        (`saved.restore`). So each read of the moment after the cut finds each way decided, and the
        place of each decision and of its entries in the trace is the same whatever the run reads and
        wherever it stops. A decision changes what a read of its way gets: the version grows where a
        way decided, and only there, so a kept read of a later round stays (`Triggers._read_once`)."""
        decided = False
        for instance in self.instances:
            if not any(key in touched for key in instance.keys):
                decided = instance.decide() or decided
        if decided:
            self.version += 1

    def make_next(self):
        """Each instance makes its next step or segment, where it has none (`Way.make_next`): the one
        place where the run asks, between two moments (`Run.ahead`), so that the next event of a way
        is a read for the run (`peek`) and for a prediction (`Triggers._window`). The instances are
        asked in cut order (`cut_order`), and a way that follows others asks them first. The queue
        keeps the time of each instance whose next event holds from here (`Way.holds_peek`), until
        the instance steps (`stepped`) or the run passes a moment (`requeue`); the others are asked
        again at the next call: a way whose producer commits its due step first makes its step
        after it."""
        if self._ranks is None:
            order = self.cut_order()
            self._ranks = {instance: rank for rank, instance in enumerate(order)}
            self._due, self._held, self._asked = [], {}, list(order)
        asked = []
        for instance in self._asked:
            instance.make_next()
            if instance.holds_peek:
                self._entries += 1
                self._held[instance] = self._entries
                heapq.heappush(self._due, (instance.peek(), self._ranks[instance], self._entries, instance))
            else:
                asked.append(instance)
        self._asked = asked
        self._void_heads()

    def _void_heads(self):
        """The queue starts with the entry of an instance whose next event holds, or is empty."""
        due, held = self._due, self._held
        while due and held.get(due[0][3]) != due[0][2]:
            heapq.heappop(due)

    def peek(self):
        """(the time of the next event of an instance, the instance), or (inf, None); of instances
        whose next events come at one time, the first in cut order (`cut_order`). A read of the
        head of the queue that `make_next` keeps: an instance that has no next step has no event."""
        due = self._due
        return (due[0][0], due[0][3]) if due and due[0][0] < math.inf else (math.inf, None)

    def stepped(self, instance):
        """The instance stepped through its next event: its entry leaves the queue, and `make_next`
        asks it again."""
        if self._held.pop(instance, None) is not None:
            insort(self._asked, instance, key=self._ranks.__getitem__)
            self._void_heads()

    def requeue(self):
        """The run is past a moment, where every instance stood: each finds its next event again
        (`make_next`)."""
        self._ranks = None

    def window(self, at, through):
        """Only a deferred step can end partway through the contact window. Check the rest
        of its band before reading its contacts, retaining the order of the instances."""
        for way in self.instances:
            if self.is_deferred(way):
                way.lookahead(at, through)
            yield way

    def coalesced_clock(self, at, first):
        """A solitary internal event settles in its set. When another physical root meets an
        authored clock, its exact time anchors both, including across independent sets."""
        if not any(first.timing_events(at)):
            return None
        run = self.run
        through = run.clock.reach(at)
        pairs = {}
        for instance in self.window(at, through):
            pairs.update((pair, located) for located, pair in instance.crossed_operands(at, through))
        clocks = []
        for pair, located in pairs.items():
            for clock, threshold in (pair, pair[::-1]):
                if (
                    isinstance(clock, nodes.Ref)
                    and clock.name == 't'
                    and not run.triggers.moving_reads(threshold)
                ):
                    clocks.append(located)
                    break
        if clocks and (
            len(pairs) > 1
            or any(
                kind in ('lower bound', 'upper bound')
                for instance in self.instances
                for _, _, kind in instance.contacts_at(at, through)
            )
        ):
            return min(clocks)
        return None

    def accept_incoming(self, t, *, terminal=False):
        """Book all moving transfers before recording any history. A moving solver records
        before a stage can change its inputs. A failure closes every step, including a
        deferred one, as far as its rates are available, and records the sharing of each way that
        took no step (`openings`)."""
        if terminal:
            self.run.recorder.anchors(t, self.openings(t, self.instances))
        records = []
        for way in self.cut_order():
            if not way.moves or (not terminal and way.stands(t)):
                continue
            end = min(t, way.probe_until) if terminal else t
            way.commit_through(end)
            if way.key in self.moving_solvers:
                records.append((way.record_through, end))
            elif terminal:
                records.append((way.record_accepted, t))
        for record, end in records:
            record(end)

    def is_deferred(self, way):
        return way.moves and way.key in self.sampled

    def deferred(self):
        """Steps that can have a booked prefix absent from the recorder, consumers first."""
        return (way for way in self.cut_order() if self.is_deferred(way))

    def unrecorded(self, t):
        """The ways whose booked history through t has not reached the recorder."""
        return (way for way in self.deferred() if way.has_unrecorded(t))

    def common_boundary(self, t):
        """At an internal step end, any other moving suppliers must have recorded through t."""
        return len(self.sampled) + len(self.moving_solvers) <= 1 or all(
            self.sets[key][1].reached(t)
            for registry in (self.sampled, self.moving_solvers)
            for key in registry
        )

    def project(self, recorder, t):
        """Give `recorder` (the terminal or a checkpoint's) the booked history through t that it lacks."""
        for way in self.unrecorded(t):
            way.record_through(t, recorder)

    def projection_cuts(self, t):
        """A checkpoint closes deferred steps on a private copy, leaving continuing steps alone."""
        return (way for way in self.deferred() if not way.stands(t))

    def cut(self, t):
        """Every instance stands at time t. Give the stores brought to a bound by the cut."""
        self.version += 1
        met = set()
        for instance in self.cut_order():
            met.update(instance.cut(t) or ())
        return met

    def observe(self, t, limits=None, through=None):
        """Observe each affected instance, with the contacts due only for an ordinary arrival."""
        self.version += 1
        changed = set()
        for way in self.cut_order():
            if way.stands(t):
                continue
            bound = limits.get(way, through) if limits is not None else None
            changed.update(way.observe(t, bound))
        return changed

    def switched(self, t):
        """The switches of rates that the states of the ways reached at time t, where every instance
        stands (`cut`): the flows that must rebuild at the settling. Each
        way whose rates move between moments says which of its switches its window reached at its
        end (`switched_at(t)`); a way whose rates hold between moments reaches none."""
        return {flow for instance in self.instances for flow in instance.switched_at(t)}

    def finish(self, t, moment=True):
        """At the horizon: each instance stands there and the lines settle what left a bound. Where
        the horizon is a moment that a run that goes on has too (`moment`: a stage, a timer, a key
        time or a contact is due there), a set whose rates move that was built there records its state
        there, with the rates that its first segment would start with; at a horizon that is no other
        moment, the sets whose segments merely end there hold their values in their pieces, as a
        longer run's segments through it do. So a value at the horizon reads the same in a run that
        ends there as in one that goes on."""
        self.cut(t)
        for instance in self.instances:
            if moment or not instance.moves:
                instance.finish(t)

    def touched_by(self, names):
        """The ids of the sets that hold or read any of `names`."""
        found = set()
        for name in names:
            if name in self.set_of:
                found.add(self.set_of[name])
            if name in self.result_of:
                found.add(self.result_of[name])
            found |= self.readers.get(name, set())
        return found

    def group_members(self, touched):
        """Sets that share the trajectory of any touched group."""
        instances = {self.sets[key][1] for key in touched & self.grouped}
        return {self.set_of[name] for instance in instances for name in instance.flows}

    def moving_sources(self, sets):
        """The ids of the sets now whose rates move between moments and that the settings of the
        connected sets `sets` of stores read, and of those whose rates or levels a pipe that runs with
        them reads (`_with_stores`): they integrate with them (`build`). Another pipe and a declared
        solver's set follow such a set where it is (`placed`). A rate names its set by its flow
        and a result by its solver. In a run whose flows join and leave, the actual rate of an endpoint
        is a read of the flows there, which names none, but a setting that reads it reads their rates
        now too (`Plan.settings_reads`): flows of the set of its store, which a moment that changes
        them builds again. So the settling (`Moment._region`) builds each such set again, and
        `placed` meets no moving rate of a set that stays."""
        found = set()
        for index in self._with_stores(sets):  # another set follows its producer's installed trajectory
            for name in sets[index].rates:
                if name in self.plan.moving:  # the level of a store, which a pipe reads
                    found.update({self.set_of[name]} if name in self.set_of else ())
                    continue
                key = self.result_of.get(name)
                if key is None:
                    key = self.set_of.get(name.rsplit('.', 1)[0])
                if key is not None and self.moving(key):
                    found.add(key)
        return found

    def _with_stores(self, sets):
        """The indexes of the connected sets of no declared solver that integrate at the states of a set
        of stores where their rates move: each set of stores, and each pipe with no stock whose rates one
        of them reads, also through other such pipes. What such a pipe reads moves at those states too."""
        giver = {name: index for index, connected in enumerate(sets) for name in self._given(connected)}
        found = [index for index, connected in enumerate(sets) if connected.stores and not connected.solver]
        seen = set(found)
        for index in found:  # the list grows by the pipes that the walk meets
            for name in sorted(sets[index].rates):
                supplier = giver.get(name)
                if supplier is not None and supplier not in seen and sets[supplier].solver is None:
                    seen.add(supplier)
                    found.append(supplier)
        return found

    def moving_result(self, name):
        """Whether a name is a result of a declared solver whose problem moves between moments."""
        key = self.result_of.get(name)
        return key is not None and moves(self.sets[key][0])

    def moving(self, key):
        """Whether the rates of a set now move between moments."""
        return moves(self.sets[key][0])

    def producers(self, names):
        """The installed trajectories supplying changing stocks, rates or results in name order.

        Sparse pipes and declared solvers follow these producers through each trial step. A stock
        can change even when the rates of its set are constant.
        """
        found = {}
        for name in sorted(names):
            if name in self.plan.moving:
                key = self.set_of.get(name)
                if key is not None and (instance := self.sets[key][1]) is not None:
                    found[name] = instance
                continue
            owners = {self.result_of.get(name), *(self.set_of.get(name.rsplit('.', n)[0]) for n in (1, 2))}
            for key in sorted(owners - {None}):
                connected, instance = self.sets[key]
                if instance is not None and self.moving(key) and name in self._given(connected):
                    found[name] = instance
        return found

    def touched_outside(self, names, instance):
        """The ids of the sets that hold or read any of `names`, outside an instance: the sets that
        integrate in one instance read one another's rates there, at each state, with no moment."""
        return {key for key in self.touched_by(names) if self.sets[key][1] is not instance}

    def readers_of_rates(self, ids):
        """The ids of the sets that read an actual rate, a served fraction or a result of the sets
        `ids`."""
        found = set()
        for key in ids:
            connected = self.sets[key][0]
            for name in self._given(connected):
                found |= self.readers.get(name, set())
        return found - set(ids)

    def unsettled(self):
        """The ids of the sets that the changes of the round in progress touch, and of each set that reads
        their rates, also through others: the next settling builds them again (`Moment._region`)."""
        found = self.touched_by(self.run.changed_names())
        while readers := self.readers_of_rates(found):
            found |= readers
        return found

    def _given(self, connected):
        """What a set gives that other sets may read: the rates of its flows and of its endpoints,
        and the results of its solver."""
        return (*self.plan.outputs(connected), *connected.stores)

    # ---- rebuilding sets -------------------------------------------------------------------------

    def restart_at_moment(self, affected, made, changed_names, joined, left):
        """Replace the region found by Moment.settle. Other installed Radau groups may continue. Where
        the region cannot be made, the record keeps the last complete sharing (`_withdraw`)."""
        run, t = self.run, self.run.now
        stay = set()
        if affected or made or left:
            gone = [self.sets[key][0] for key in sorted(affected)]
            for connected in (*gone, *made):
                changed_names.update(self._given(connected))
            unrecorded = self.openings(t, dict.fromkeys(self.sets[key][1] for key in sorted(affected)))
            shared = run.published if made else {}
            legs = {
                rate: shared[rate]
                for connected in gone
                for flow in connected.flows
                for rate in self.plan.leg_rates(flow)
                if rate in shared
            }
            values = self.retire(affected, t)
            mark = self._next, self._recorded_of(gone, made), unrecorded
            values.update(run.bound_at)
            values.update(run.written)
            for connected in made:
                for store in connected.stores:
                    stay.add(store)
                    if store not in values:
                        values[store] = float(run.value(store))
                    self.plan.moves(store)
            for store, value in values.items():
                if store not in stay:
                    run.hold(store, value)
            # In the order of their names: a set of names has another order in each process.
            for flow in sorted(left):
                run.flow_left(flow)
            for flow in sorted(joined):
                if flow not in left:
                    run.tolerate(self.plan.flows[flow])
        run.settled()
        # The opening contacts have already supplied the incoming placements. Retiring a
        # group removed its pending physical contacts. Expire its watched predictions before
        # installing any outgoing steps, including steps that publish a new rate immediately.
        run.contacts = ()
        run.triggers.invalidate(changed_names)
        try:
            if made:
                self.build(made, values, t)
            else:
                self.left = {}  # no set that left is made again: their problems go (`left_problem`)
        except Exception:
            self._withdraw(*mark)
            run.recorder.refused = legs
            for store, value in values.items():
                if store in stay:
                    run.hold(store, value)  # the stages of the moment committed it
            raise
        finally:
            if affected or made or left:
                # A rate that no way that moves reads on its sides now reads its switches with their
                # bands (`Recorder.close_sides`).
                run.recorder.close_sides(
                    t, {rate for instance in self.instances for rate, _, _ in instance.rated}
                )
        run.bound_at = {}
        return stay

    def _recorded_of(self, gone, made):
        """The place in the record before the sets `made` replace the sets `gone`, for `_withdraw`. The
        levels of the stocks are no part of a sharing: they stay."""
        names = {name for connected in (*gone, *made) for name in self.plan.outputs(connected)}
        return self.run.recorder.savepoint(names, (), None)

    def _withdraw(self, first, recorded, unrecorded):
        """A settling failed: no set from the id `first` on is in force. They leave, with what they
        gave the record, and it holds the rates of the last complete sharing (`openings`)."""
        self.version += 1
        for key in [key for key in self.sets if key >= first]:
            self._leave(key)
        self.instances = [way for way in self.instances if max(way.keys) < first]
        recorder = self.run.recorder
        recorder.discard(recorded)
        recorder.anchors(self.run.now, unrecorded)

    def openings(self, t, ways):
        """The rates at time t of those of `ways` that took no step since a settling at t made them. The
        first step of a way that moves gives them to the record; a run that stops at t, or a settling
        that replaces the way there and fails, makes no step."""
        published = self.run.published
        return [(name, published[name]) for way in ways if way.unopened(t) for name in way.recorded]

    def retire(self, ids, t):
        """The sets `ids` leave their instances at time t; gives the values of their stores there, in
        the order of the sets' ids (a set of ids has no order of its own)."""
        self.version += 1
        values = {}
        retiring = sorted(ids)
        # A delivered rate can read another retiring group's incoming step.
        # Materialize all outgoing spans while every supplier is still installed.
        for key in retiring:
            way = self.sets[key][1]
            if way.moves:
                way.advance(t)
        for key in retiring:
            connected, instance = self.sets[key]
            for store in connected.stores:
                values[store] = level = self.run.level(store, t)
                self.run.books.retire(store, t, level)  # the books read its last step (`books.py`)
            self._leave(key)
            instance.retire(key)
        for stock in values:
            self.run.stock_state.ends.pop((stock, 'inflow'), None)
            self.run.stock_state.ends.pop((stock, 'outflow'), None)
        self.instances = [instance for instance in self.instances if instance.alive]
        return values

    def _leave(self, key):
        """The set `key` leaves the registries."""
        self._stale = True
        connected, _ = self.sets.pop(key)
        self.sampled.pop(key, None)
        self.moving_solvers.pop(key, None)
        for name in (*connected.stores, *connected.flows):
            if self.set_of.get(name) == key:
                del self.set_of[name]
        for name in connected.results:
            if self.result_of.get(name) == key:
                del self.result_of[name]
        for name in connected.reads:
            found = self.readers.get(name)
            if found is not None:
                found.discard(key)
        self.levels.pop(key, None)
        self.grouped.discard(key)
        self.followers.discard(key)

    def build(self, sets, values, t):
        """Check all dependencies before installing any set. Install each instance after those whose
        rates it reads (`_batches`)."""
        self.version += 1
        if not sets:
            self.left = {}
            return []
        placement = self.placed(sets)
        if (failure := placement.failure()) is not None:
            raise failure
        made, level = placement.sets, placement.levels
        created = []
        for members, together in _batches(placement):
            keys = [self._register(made[index], level[index]) for index in members]
            if together:
                self.grouped.update(keys)
            group = [made[index] for index in members]
            instance = WAYS[group[0].method](self.run, group, values, t, keys)
            self._hold(instance, keys)
            created.append(instance)
        # Each new set of a solver took the problem of the set that left at its start (`_hold`).
        self.left = {}
        return created

    def placed(self, sets):
        """How new connected sets run (`Placement`): the one place that gives a set its method. A set
        of stores whose settings read a rate of another new set that moves between moments integrates
        with it, in one instance, and so does a pipe with no stock whose rates such a set reads
        (`_with_stores`), with the set of a store whose level it reads too. Another pipe that reads such a
        rate, of a new set or of a set that stays, integrates alone, and follows the steps of that set
        (`Sparse`). A declared solver's
        set that reads such a rate moves, and follows those steps too (`MovingDeclared`). A set of
        stores reads no moving rate of a set that stays: the settling builds that set again with it
        (`moving_sources`). One that reads a rate or a result of a declared solver's set whose problem
        moves is a problem on every method (`moving_read`); where the problem holds still, and the
        configuration forces MovingDeclared, that method cannot hold the solver's set."""
        rate_sets = {}  # the rates and results of the sets that stay, by the set that gives each
        if any(connected.rates for connected in sets):
            for key, (connected, _) in self.sets.items():
                for name in self._given(connected):
                    rate_sets[name] = key
        made = list(sets)
        new_rates = {}
        for index, connected in enumerate(made):
            for name in self._given(connected):
                new_rates[name] = index
        suppliers = [{new_rates[name] for name in connected.rates if name in new_rates} for connected in made]
        level = [None] * len(made)
        circles = []  # the sets at which the walk of the reads of a set comes back to it

        def level_of(index, path):
            """The level of a new set, as a computation of `fold.walked`, so that a chain of sets that
            read the rates of the next is no limit: each new set whose rates it reads is one that it
            yields. `path` holds the sets on the way to it, which the driver walks depth first, in the
            order of the names of the rates: a cycle is found at the same set in every process."""
            if level[index] is not None:
                return level[index]
            if index in path:
                circles.append(index)
                return 0
            path.add(index)
            found = 0
            for name in sorted(made[index].rates):
                if name in new_rates:
                    found = max(found, (yield level_of(new_rates[name], path)) + 1)
                elif name in rate_sets:
                    found = max(found, self.levels[rate_sets[name]] + 1)
            path.discard(index)
            level[index] = found
            return found

        for index in range(len(made)):
            walked(level_of(index, set()))
        joined = [[index] for index in range(len(made))]
        refused = {}
        if circles:
            first = made[circles[0]]
            problem = SimulationError(
                f'{first.name}: requests or capacities of '
                "connected sets that read one another's actual rates or results: a relation between "
                'the rates of two calculations needs one declared solver that owns them both, '
                'which states it as a constraint',
                kind='rate_relation',
            )
            return Placement(made, level, suppliers, joined, refused, problem)
        # A set whose settings read a rate of another set that moves between moments integrates
        # with it, on the sparse integrator, level by level (`Sparse`): they are one instance.
        problem, forced = None, self.plan.configuration.method
        together = UnionFind(len(made))
        within = set(self._with_stores(made))
        # The sets whose levels a pipe reads at the states of a set of stores integrate with them.
        read = {name for index in within if not made[index].stores for name in made[index].rates}
        moving = [False] * len(made)  # whether the rates of each new set move between moments
        # Whether each reads a rate that moves, or its levels integrate with a pipe.
        follows = [not read.isdisjoint(connected.stores) for connected in made]
        for index in sorted(range(len(made)), key=lambda index: level[index]):
            connected = made[index]
            moving[index] = (
                connected.moves
                or follows[index]
                or (forced is not None and applies(forced, connected) and WAYS[forced].moves)
            )
            for name in sorted(connected.rates):  # a failure names the first rate in this order
                owner = new_rates.get(name)
                producer = rate_sets.get(name)
                if not (
                    moving[owner] if owner is not None else producer is not None and self.moving(producer)
                ):
                    continue
                follows[index] = moving[index] = True
                if index not in within:
                    continue  # it follows the steps of the producer
                if owner is None:
                    # The settling built the set that gives it again with this one (`moving_sources`).
                    raise InternalFault(f'{name}: a moving rate of a set that stays, read by new stores')
                if made[owner].solver is None:
                    together.join(index, owner)
                elif not (made[owner].moves or follows[owner]):
                    refused.setdefault(owner, refusal(forced, made[owner]))
                elif problem is None:
                    problem = SimulationError(
                        f'{connected.flows[0]}: a request or a capacity of a set of stores reads {name}, a '
                        "rate or a result of a declared solver's set that moves between moments. The "
                        'engine does not integrate a set of stores with a moving solver (docs/known-issues.md)',
                        kind='moving_read',
                    )
        for index, found in enumerate(made):
            connected = replace(found, moves=found.moves or follows[index])
            method = choose(connected, forced)
            if not holds(method, connected):
                refused.setdefault(index, refusal(method, connected))
            made[index] = replace(connected, method=method)
        return Placement(made, level, suppliers, together.groups(), refused, problem)

    def _register(self, connected, depth, key=None):
        """A new set: its id, its level and what it reads; a restored set keeps its own id
        (`saved.py`)."""
        if key is None:
            key = self._next
            self._next += 1
        self._stale = True
        self.sets[key] = (connected, None)
        self.levels[key] = depth
        for name in (*connected.stores, *connected.flows):
            self.set_of[name] = key
        for name in connected.results:
            self.result_of[name] = key
        for name in connected.reads:
            self.readers.setdefault(name, set()).add(key)
        return key

    def _held_by(self, instance, keys):
        """The sets `keys` are held by `instance`: of a new instance, a restored one, and one that takes
        the place of another (`replace`)."""
        for key in keys:
            self.sets[key] = (self.sets[key][0], instance)

    def _enrol(self, instance, keys, *, sampled_at=None):
        """An instance holds its sets: the registries name it."""
        self._held_by(instance, keys)
        self.instances.append(instance)
        if instance.following:
            self.followers.add(instance.key)
        if instance.lifecycle is Lifecycle.EAGER:
            self.moving_solvers[instance.key] = None
        elif instance.lifecycle is Lifecycle.DEFERRED:
            self._sampled(instance, sampled_at)

    def _sampled(self, instance, t):
        """Last sample time, including the opening answer restored from a checkpoint."""
        self.sampled[instance.key] = t

    def _hold(self, instance, keys):
        """An instance holds its sets, and starts."""
        self._enrol(instance, keys)
        instance.prepare_clock_rates(observe=True)
        instance.begin()
        self.publish(instance, self.run.now)

    # ---- the registries of a run that is made again, of a projection, and of the solvers -------
    #
    # Each registry of the sets and of the instances changes in this module, and in no other: a new set
    # (`build`), one that leaves (`retire`), and the methods below.

    def restore_sets(self, following, grouped, sets):
        """The sets of a checkpoint (`saved.py`), each with its own id and its level, before their
        instances: `following` is the id of the next new set, and `grouped` are the ids of the sets
        that integrate with others."""
        self._next, self.grouped = following, set(grouped)
        for key, level, connected in sets:
            self._register(connected, level, key)

    def restore_instance(self, instance, keys):
        """An instance of a checkpoint holds its sets again. It does not start: its state is that of
        the checkpoint, and the answers that the run published are its sample of the present time."""
        self._enrol(instance, keys, sampled_at=self.run.now)

    def restore_solvers(self, references, last, kept):
        """The registries of the declared solvers of a checkpoint, after its instances: the reference
        of each stored number, the last answer of each solver (the solver, the signature of its
        problem, the answer), and a new `solve.Solver` for each solver that the run kept, with the
        basis of its last answer (None: it kept none)."""
        self.references = dict(references)
        self.last = {name: (signature, x) for name, signature, x in last}
        for name, basis in kept:
            made = self._new_solver(name)
            if basis is not None:
                made.basis = basis

    def replace(self, cut):
        """Each instance of `cut` (its place among the instances, the ids of its sets, the instance)
        takes the place of the one that a checkpoint restored: the instance at the cut of its arrival
        (`Run.finish_arrival`). A set that follows a replaced instance follows the new one."""
        self.version += 1
        replaced = {self.instances[k]: instance for k, _, instance in cut}
        for k, keys, instance in cut:
            self.instances[k] = instance
            self._held_by(instance, keys)
        for key in self.followers:
            inputs = self.sets[key][1].following
            inputs.update((name, replaced[way]) for name, way in inputs.items() if way in replaced)

    def projection(self, run, memo):
        """The ways of a projection `run` of the run (`saved.at_stop`): they name `run`, and hold a
        copy of each instance. `memo` holds what a copy shares with the run, and an instance that
        needs no copy as itself (`copy.deepcopy`). It keeps no problem of a set that left (`left`), as
        a copy of a former keeps none. The other registries are those of the run."""
        view = copy(self)
        view.run, view.left = run, {}
        view.instances = [deepcopy(way, memo) for way in self.instances]
        view.sets = {key: (connected, memo[id(way)]) for key, (connected, way) in self.sets.items()}
        return view

    def solver(self, name):
        """The `solve.Solver` that the run keeps for the declared solver `name`: made at its first
        solve, or for a checkpoint, and kept from one solve to the next."""
        kept = self.kept.get(name)
        return self._new_solver(name) if kept is None else kept

    def _new_solver(self, name):
        """A new `solve.Solver` that the run keeps for the declared solver `name`: at its first solve
        (`solver`), and for a checkpoint (`restore_solvers`)."""
        made = self.kept[name] = Solver(self.plan.configuration.budgets)
        return made

    def leave_problem(self, name, problems):
        """The last problems that a set of the declared solver `name` formed, by the kind of state
        (`Former.problems`), as the set leaves its instance (`DeclaredWay.retire`)."""
        kept = tuple(found for found in problems.values() if found is not None)
        if kept:
            self.left[name] = kept

    def left_problem(self, name):
        """The last problems of a set of the declared solver `name` that left since the last build, for
        the new set of the solver, which takes them (`_DeclaredSolver._formed`); None where none is."""
        return self.left.pop(name, None)

    def answered(self, name, signature, x):
        """The declared solver `name` answered the problem of `signature` with `x`: its last answer,
        which a problem of the same signature takes with no solve."""
        self.last[name] = (signature, x)

    def held_answer(self, name):
        """What a solve of the declared solver `name` changes of what the run keeps (`answered`,
        `Solver.solve`): (its last answer, its solver, the basis where its next solve starts)."""
        solver = self.kept.get(name)
        return self.last.get(name), solver, None if solver is None else solver.basis

    def answer_again(self, name, held):
        """The last answer of the declared solver `name`, its solver and the basis of that solver are
        again those of `held` (`held_answer`): a read at a trial state solved there
        (`MovingDeclared._read`), and keeps nothing of it."""
        last, solver, basis = held
        if last is None:
            self.last.pop(name, None)
        else:
            self.last[name] = last
        if solver is None:
            self.kept.pop(name, None)
        else:
            self.kept[name] = solver
            solver.start_from(basis)

    def refer(self, name, reference):
        """The reference of a stored number that a solver determines: its value when the solver first
        reads it, or when the solver takes it as an unknown of its own."""
        self.references[name] = reference
