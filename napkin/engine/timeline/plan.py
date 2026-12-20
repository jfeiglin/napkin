"""The plan of a run: what the engine runs of a program, under one configuration (`Plan.of`).

A plan reads a program (`napkin/program`) and gives each value that a run holds a name of the engine
and an expression over those names: a node of `napkin/core/expr`, whose names are engine names. The
continuous engine and the record read these names; nothing reads the spelling of a path.

A plan is made once and changes nothing after: from the end of its constructor each of its tables is
immutable (`_frozen`), so that many runs can start from one plan. A run changes a plan of its own
(`RunPlan`), which copies each table that a run changes, in its order: what its occurrences declare
(`RunPlan.occurrence`), the definitions that its commits give (`RunPlan.define`), the allocations
and the connections of its endpoints (`allocate`, `present`), the stores that move (`moves`), the
declared scales that it evaluates (`evaluated`), and what its reads find once. A checkpoint saves the
state of the run as data and a restore loads it (`RunPlan.run_state`, `load_run_state`); a reader of
a record declares the occurrences of the record in a plan of its own.

- **Names.** A value is named by its key in the record (`record.Key`): `tank.water`,
  `sites.clinic.level`; the actual rate, the request and the capacity of a flow
  `clinic.delivery.actual_rate`, `clinic.delivery.request`, `clinic.delivery.capacity`; a value of
  the root by its own name. The continuous engine knows a flow by `clinic.delivery`. A draw is named
  by the member that executes it and its site. A reduction and a keyed read are named by their
  spelling, after the member that they depend on (`|sum(Place.instances.stock)` for one that reads
  no `this`), and have no key in the record.
- **Paths.** A path is resolved once for each member that reads it, through the pools of the
  program (`pools.py`): a link step goes to the member that the link names, a collection is a list
  of entries (`collections.Entries`) and a step from a collection projects each entry. An entity
  that an expression reads (`this`, `item.destination`) is the text of its member's id: entities
  compare by identity. A `where` test is resolved for each entry; its constant parts are folded
  here, and `T.instances.where(link == this)` takes its entries from the reverse index of the link.
  A `where` over flows compares the ends of each member, `item.source` and `item.sink`, by
  identity with a store (`collections.MemberFilter`, `_ends`): each such comparison is answered for each
  flow here, or, over the flows of an endpoint whose members change in a run, for each member as
  the dynamic read reads it (`Collection.keep`).
- **Reads of collections.** A reduction, a keyed read and a dynamic read are each one
  `collections.Collection`, in `collections` by its engine name (`_collect`), which every evaluator
  reads through it. A reduction whose where reads what can change is a formula over its members
  instead (`Collection.formula`).
- **Kinds.** An input is fixed for the run: the configuration's value, or its default. A stored value
  starts from its initializer. Each of these, a link (the id of the member that it names), a draw,
  and a request or a capacity that is captured once, is evaluated at the start of the run, in the
  order of what it reads. A formula, a reduction, a keyed read, and a request or a capacity written
  as a formula, is evaluated at each read. A request left out is zero; a capacity left out sets no
  limit and has no value.
- **Status displays.** A member's status display is the formula `member.status` (key `('status',)`),
  whose value is the text `case[k]` of the case that applies: the first whose condition holds, else
  the last. The run reads it nowhere; the record follows it, and a report reads the rating and the
  text of its case.
- **Draws** (`Drawn`, `chance.py`) are named by their owner and their site
  (`machine.check#0|machine.check.step[0].do[0].draw[0]`): the member, the occurrence or the trigger
  that executes them (`''` for the root and the setup). A draw of a path reads the present
  distribution of a distribution-valued value: the configuration's, its default, or what a stage
  assigned it since. An input that the configuration sets skips the draws of its default (D2).
- **`elapsed`.** `elapsed(x)` is the node `t - x|changed`, where `x|changed` (kind CHANGED) is the
  time at which the stored value x last changed at a commit, or its start, so it moves as the time
  does. It reads a stored value: an input, a stored value, a link or a captured setting, of a
  member, of the root or of an occurrence.
- **Keyed reads.** `.at(t)` on keys that the inputs fix is stepped (`stepped`): it selects a member
  at each key of its collection, its key times, which go on the timeline of the run, and reads that
  member's value as it is then. A rate and the step of a way read it so, at the key times
  (`reads_at_keys`); a formula that is no rate compares the time with the keys with their band, so
  it selects a member from where the time enters the band of its key time, which goes on the
  timeline where a watched condition reads it (`watched_keys`). Any other keyed read (a key that reads a value, which a stage may
  write or a flow may move, or a function of the time; keys that move) is evaluated where it is
  read, from what it reads, which its expansion follows: a set that reads it is built again when
  what it reads is written, and moves when that moves (`lookup_moves`); its rates then run on the
  sparse integrator, which holds the member that it selects through a segment and ends the segment
  where it selects another.
- **Flows** (`Flow`) are of three kinds, and meet the stores by their connections (`Connection`):
  a directed flow is its one connection, with its actual rate; a reversible route
  (`west.water <-> east.water`) has one signed actual rate, positive from its first end to its
  second, within its capacity on the magnitude, and a signed request, and its legs `forward` and
  `backward` are its two connections, whose actual rates and requests are the formulas
  `max(x, 0)` and `max(-x, 0)` of the route's; a flow with legs has one `served_fraction` and its
  legs are its connections, each with its own request, capacity and unit, and the actual rate
  `served_fraction * max(request, 0)`, a formula. `.source` and `.sink` of a directed flow, a leg of a
  route or a leg of a flow with legs name the store at that end (at SOURCE or SINK they hold no
  value, and the check of the program refuses a read of one). A route ends at stores only; a store
  is a tally only by its use, when no flow takes from it, and the route takes from both of its
  ends, so no end of a route is one.
- **Endpoints.** A stored number that supplies a connection has `outflow`, one that receives has
  `inflow` (`End`): a request (zero when left out), a capacity (none when left out), the actual rate
  (the sum of its connections' actual rates, a formula) and `flows`, the collection of its
  connections keyed by their creation numbers (from one: a flow, then each of its legs, as the
  oracle numbers them). The plan declares each endpoint that the program configures, reads or names
  in a statement before the run needs it (`_declare_ends`), so that the sets of its store read it:
  a stage may give one that nothing configured an allocation or a request. A `priority(...)`
  allocation is kept as its items (`rankings`): a connection (a directed flow or a leg), or a
  projection of a keyed collection of flows, whose keys the run reads at its start; a route or a flow
  with legs named whole is an error of the setup.
- **Connected sets.** A flow joins the ends of its connections, and a request or a capacity, of a
  connection or of an endpoint at its ends, that reads a store, through formulas, reductions or
  directly, joins that store to the flow's set: what a rate reads that moves is in its own set.
  Each set has its way (`Connected.way`), which `choose` gives it: the method that the configuration
  forces (`Configuration.method`), where it applies to the set, else the engine's own rule. By that
  rule a set of one directed flow with no endpoint settings whose
  rates read nothing that moves runs on arrays with every other such set (`family.py`); any other
  set whose rates read nothing that moves runs on lines (`lines.py`), at any size; a set whose rates
  move runs as one component (`component.py`), whose segments take a closed form where one holds,
  when its flows are directed and no keyed read that it reads moves, whatever its size and its
  endpoint settings; any other runs on the sparse integrator (`sparse.py`). A stored value that no
  flow meets holds its value between moments. A directed flow
  with no store at either end moves nothing, and its set gives `min(request, capacity)` on lines or
  follows its moving inputs, settles as every rate does and stops at zero with its occurrence. A
  request or a capacity may read an
  actual rate or a served fraction of another set (`Connected.rates`), which settles first; of its
  own set it has no answer of local sharing, and is refused. `connect` finds the sets of any flows,
  at the start and at each moment that changes them.
- **Events.** Each member's events (`events`) and the triggers of each of them on it (`Trigger`,
  with its condition, captures and reset as nodes) are known from the start. An occurrence is
  made in a run (`RunPlan.occurrence`): its parameters, its built-in fields `started`, `done` and `active`,
  its locals and the requests and capacities of its flows are values named under its id
  (`tank.receive#0.remaining`), its flows and their legs take the next creation numbers, and its
  bare names are its `Frame`. A restore and a reader declare the occurrences that a run made from
  their ids, arguments, starts and references (`RunPlan.declare_occurrence`).
- **Statements.** Each expression and path of the statements and steps is bound once (`bound`,
  `resolved`): those of the setup and of the triggers when the plan is made, those of the steps of an
  occurrence when the plan declares it. So what a statement names (a draw, a reduction, the time of a
  change) is named before the statement runs, and no read of a run names a value. A part that the
  plan refuses as it binds it stops the run where the run first reads it (`_early`, `_late`).
- **Dynamic reads.** A read of a collection whose members change in a run (`Collection.dynamic`): the
  occurrences of an event (`count(this.refill.occurrences)`, `.occurrences.at(t)`, the time of the
  newest start, which `since(e)` reads: `since(e)` is the node `t - ` that time, so it moves as the
  time does) and,
  when events own flows, the flows of an endpoint and its actual rate. `members` gives the members
  now, `members_at` at a time of a record, and `project` the value that a member projects. Its
  members change only at moments, but what they project can move between them: a set that reads
  one that moves so runs on no component, which would hold it as one number (`dynamic_moves`).
- **Assertions** over inputs (`asserts`) are checked once, at the start of the run; an assertion that
  reads anything else is over state (`checks`), and the run checks it after every round, just after
  every moment and between moments (`triggers.py`). Enum members and texts are values that compare
  with `==` and `!=`.
- **Declared solvers** (`Declared`, `solvers`): a solver of a member is named `member.solver`; its
  inputs and its own unknowns are the bare names of its scope, so its relations and objectives are
  nodes over engine names. Its own unknowns, and the stored numbers that its `solve_for` names, are
  values of kind RESULT (`results`), and the flows whose rates it determines are `solved_flows`.
  `connect` makes its set (way `DECLARED`, `declared.py`): its flows, every flow that shares a store
  with them, and the stores that its problem reads and that move. A request or a capacity that reads
  a rate of its own set is a relation between unknowns of one calculation, which only a declared
  solver states, as a relation of its own: the run fails, naming the rate.

- **Definitions.** A commit that gives a formula, a request or a capacity `= formula(...)` gives it
  a new definition from then on, and a number written to a request or a capacity that was a formula
  captures it (`RunPlan.define`): what reads it reads the new one, and the trace keeps each definition
  (the detail `defines` of a commit), from which a reader reads the value of each time
  (`definitions_of`).

A part that the engine does not run is refused by name (`Outside`) with its reason: an assignment
of a collection in a stage (links are fixed for the run), and type errors that the program's check
lets through.
"""

from __future__ import annotations

import dataclasses
import functools
import math
from bisect import bisect_right
from contextlib import contextmanager
from copy import copy
from dataclasses import dataclass, replace
from itertools import islice, pairwise
from operator import itemgetter
from types import MappingProxyType

from ...core import expr as nodes
from ...core.comparisons import Binding
from ...core.errors import ExpressionError
from ...core.fold import walked
from ...core.union_find import UnionFind
from ...core.units import rational
from ...expressions import UnitSystem, evaluate
from ...program import parts as p
from ...program.check import Found, Scope, resolved, statement_expressions
from ...program.config import METHODS, ConfigurationError, Quantity
from ...program.record import Key, occurrence_owner
from ...program.refs import (
    By,
    Distribution,
    Draw,
    Elapsed,
    EnumValue,
    Expr,
    Formula,
    Instances,
    Item,
    Literal,
    Local,
    Lookup,
    Named,
    Path,
    Reduce,
    Root,
    Since,
    This,
    Time,
    Where,
    quoted,
    spelled,
)
from ..failures import InternalFault, MissingMember, NoValue, Outside, SimulationError
from .collections import Collection, Entries, Keys, MemberFilter, OccurrenceHistory, member_at
from .floors import Floors
from .pools import pools_of

# The kinds of the values of a plan.
INPUT = 'input'  # fixed for the run
STATE = 'state'  # stored: from its initializer; a store of a connected set moves
CAPTURE = 'capture'  # a request or a capacity captured once, at the start
FORMULA = 'formula'  # evaluated at each read
RATE = 'rate'  # the actual rate of a flow, which the continuous engine gives
LINK = 'link'  # fixed: the id of the member that a link names, a text
# A read of a collection, evaluated at each read, has one of three kinds. An evaluator reads it through
# its `collections.Collection` (`Plan.collections`), not by its kind.
REDUCE = 'reduce'  # a reduction of resolved entries
LOOKUP = 'lookup'  # a keyed read `.at(x)` of resolved entries
DYNAMIC = 'dynamic'  # a read of a collection whose members change in a run

# What a run changed of its plan, as `RunPlan.structure` names each change with what it is about.
MEMBERS = 'members'  # the members of a dynamic collection, now or ever: its source
DEFINED = 'defined'  # the definition of a value (None: a restore, which gives each table of `run_state`)
RANKED = 'ranked'  # the allocation of an endpoint: (store, side)
MOVES = 'moves'  # a store that moves between moments from now on
SCALED = 'scaled'  # declared scales that the run evaluated: the names of their values
# A setting that a run opened, on a flow or an endpoint that was there before: a capacity of a flow
# or a leg (its name), or a capacity or a setting of an endpoint ((store, side)).
OPENED = 'opened'
LATE = 'late'  # an endpoint that a run declared, of a store that was there before: (store, side)
FINISHED = 'finished'  # an occurrence that finished: its id. It changes no table of the plan
CHANGED = 'changed'  # the time at which a stored value last changed at a commit (`elapsed`)
DESCRIBED = 'described'  # `.mean` or `.std` of a distribution-valued value (`Plan.described`)
RESULT = 'result'  # a value that a declared solver determines (`Plan.results`): its answer
STARTS = (INPUT, STATE, CAPTURE, LINK)  # the kinds that the start of a run evaluates once
FIXED = (INPUT, LINK)  # what an assertion over inputs may read
BUILTINS = p.OCCURRENCE_PROPERTIES
SIDES = ('outflow', 'inflow')  # the endpoints of a stored number
# The methods of a connected set (`choose`): `Connected.way` is one of the first five, and a set of a
# declared solver on MovingDeclared is `DECLARED` with `Connected.moves` (`method_of`).
FAMILY, LINES, COMPONENT, SPARSE, DECLARED, MOVING_DECLARED = METHODS
SOLVED = (DECLARED, MOVING_DECLARED)  # the methods of a set of a declared solver; the others are plain
# The kinds of a flow (`Flow.kind`), and the roles of a connection (`Connection.role`).
DIRECTED, ROUTE, LEGS = 'directed', 'route', 'legs'
DIRECT, FORWARD, BACKWARD, LEG = 'direct', 'forward', 'backward', 'leg'


def name_of(key):
    """The engine name of a record key: its owner and its steps, joined by dots (the root has no
    owner)."""
    return '.'.join((key.owner, *key.steps) if key.owner else key.steps)


def _positive_part(node):
    """A directed connection carries only the positive part of its input."""
    return nodes.call('max', [node, nodes.const(0.0)])


@dataclass(frozen=True)
class Value:
    """A value that a run holds. `node` is its expression over engine names: evaluated once at the
    start for an input, a stored value or a captured request or capacity, and at each read for a
    formula. A locally allocated pipe has its request within its capacity. Other rates, reductions
    and keyed reads have none. `unit` is the spelling of the declared
    unit (`''` for a plain number or a yes/no). `shape` and `binding` are the expression as its
    template writes it and the engine name of each of its names, so that the members of a family
    are evaluated together over arrays (`family.py`); a value whose expression reads an entity has
    no shape."""

    name: str
    key: Key | None
    kind: str
    node: nodes.Node | None
    unit: str = ''
    boolean: bool = False
    lower: nodes.Node | None = None  # an input's admitted range, or a stored value's bounds
    upper: nodes.Node | None = None
    scale: nodes.Node | None = None  # a stored value's numerical scale (D8)
    given: bool = False  # an input that the configuration sets
    shape: nodes.Node | None = None
    binding: tuple[tuple[str, str], ...] = ()
    leg_allocation: nodes.Node | None = None

    @property
    def local_rate(self):
        """Only a locally allocated SOURCE to SINK rate has its own expression."""
        return self.kind == RATE and self.node is not None

    def read_node(self, node=None):
        """The expression to evaluate after choosing branches or a historical definition.
        The allocation floor belongs here. Putting it in the raw definition would introduce
        a switch into the model and hide affine expressions from the trigger locator."""
        if self.leg_allocation is not None:
            return self.leg_allocation
        node = self.node if node is None else node
        return _positive_part(node) if self.local_rate else node

    def redefined(self, node):
        """The value after a formula assignment, or a captured scalar in its place."""
        return replace(self, kind=CAPTURE if node is None else FORMULA, node=node, shape=None, binding=())


class _DefinitionHistory(list):
    """A declaration and its replacements, ordered by time and then by writer.

    A live run needs only the order of its writes. A reader uses trace positions so a captured
    evaluation can see an earlier write at the same time. Checkpoints keep the order alone.
    """

    def __init__(self, start, original):
        super().__init__([((start, -1), original)])

    def write(self, t, node, writer=None):
        value = self[-1][1].redefined(node)
        self.append(((t, len(self) if writer is None else writer), value))
        return value

    def state(self, name):
        ((start, _), _), *writes = self
        return name, start, tuple((t, value.node) for (t, _), value in writes)

    def _index(self, position):
        return bisect_right(self, position, key=itemgetter(0)) - 1

    def replacement(self, position):
        index = self._index(position)
        return self[index] if index > 0 else None  # the declaration has no writer

    def intervals(self, start, end):
        """Settled definitions intersecting [start, end], each valid up to its next write."""
        for k in range(max(0, self._index((start, math.inf))), len(self)):
            (epoch, writer), value = self[k]
            if epoch > end:
                break
            following = self[k + 1][0][0] if k + 1 < len(self) else math.inf
            if following > epoch:
                yield epoch, following, value, writer == -1


def boolean_formula(name, value, frozen):
    """The node of the boolean formula that the name `name` of a condition reads through, or None: its
    value `value` (None: it has none) is a formula of yes or no, and no edit froze the name (`frozen`),
    which makes it the value that it has. A condition reads a name through its formula here alone
    (`tests/architecture/test_single_homes.py`)."""
    if value is not None and value.kind == FORMULA and value.boolean and name not in frozen:
        return value.node
    return None


@dataclass(frozen=True)
class Drawn:
    """A draw (`chance.py`): its engine name (`owner|site`), what it draws (a `Distribution`, or the
    engine name of a distribution-valued value, whose present distribution a run reads when it
    draws), its site, and its owner: the member, the occurrence or the trigger that executes it
    (`''` for the root and the setup)."""

    name: str
    source: Distribution | str
    site: str
    owner: str


@dataclass(frozen=True)
class Connection:
    """What meets the stores of a flow (`network.py`): a directed flow itself, a leg of a route
    (`forward` from its first end to its second, `backward` the other way) or a leg of a flow with
    legs. Its engine name, the engine names of its ends (None for SOURCE or SINK), of its request and
    of its capacity (None when it has none; a leg of a route reads the route's signed request and its
    capacity on the magnitude), its unit and its role."""

    name: str
    source: str | None
    sink: str | None
    request: str
    capacity: str | None
    unit: str
    role: str = DIRECT


@dataclass(frozen=True)
class Flow:
    """A flow: its engine id, its kind (`DIRECTED`, `ROUTE` or `LEGS`) and its connections. A
    directed flow and a route have the engine names of their ends (a route's first and second, None
    for SOURCE or SINK), of their request (a route's is signed) and of their capacity (None when it
    has none), and their unit; a flow with legs has its legs, each a connection."""

    name: str
    source: str | None
    sink: str | None
    request: str | None
    capacity: str | None
    unit: str
    kind: str = DIRECTED
    legs: tuple[Connection, ...] = ()

    @property
    def primary(self):
        """The value assigned to this flow, distinct from the physical rates on its legs."""
        return f'{self.name}.served_fraction' if self.kind == LEGS else f'{self.name}.actual_rate'

    @property
    def connections(self):
        """Its connections, in their order of creation: one for a directed flow, `forward` and
        `backward` for a route, and the legs of a flow with legs."""
        if self.kind == DIRECTED:
            return (Connection(self.name, self.source, self.sink, self.request, self.capacity, self.unit),)
        if self.kind == ROUTE:
            ends = ((FORWARD, self.source, self.sink), (BACKWARD, self.sink, self.source))
            return tuple(
                Connection(f'{self.name}.{role}', a, b, self.request, self.capacity, self.unit, role)
                for role, a, b in ends
            )
        return self.legs

    @property
    def rate(self):
        """The rate that a directed flow asks of the continuous engine: its request, within its
        capacity."""
        request = nodes.ref(self.request)
        if self.capacity is None:
            return request
        return nodes.call('min', [request, nodes.ref(self.capacity)])


@dataclass(frozen=True)
class End:
    """An endpoint of a stored number, `store.outflow` or `store.inflow`: the engine names of its
    request, its capacity (None when it has none) and its actual rate, its flows in their order
    of creation, and the origin of its settings (of its store, when it has none)."""

    store: str
    side: str
    request: str
    capacity: str | None
    actual_rate: str
    flows: tuple[str, ...]
    origin: str = ''


@dataclass(frozen=True)
class Group:
    """What the choice of the method of a connected set reads of the set (`choose`): its name (its
    first flow, or its solver); whether a declared solver owns it; whether it moves (its settings, or
    its solver's problem, read the time or a stock that moves); its number of stocks; whether it is
    one directed flow, and whether all its flows are directed; whether an endpoint of its stocks has
    a setting (`Plan.settled`); whether a keyed read or a dynamic read that it reads moves (`looked`:
    `Plan.lookup_moves`, `Plan.dynamic_moves`); and whether it integrates
    with another set (`Ways.integration`): it reads a rate of another set that moves between moments,
    or another set reads its rates so."""

    name: str
    solver: bool
    moves: bool
    stores: int
    single: bool
    directed: bool
    settled: bool
    looked: bool
    integrates: bool = False


def holds(method, group):
    """Whether a method can hold a connected set (docs/engine/methods.md). Declared holds a declared
    solver's set whose problem does not move, and MovingDeclared every declared solver's set. Of the
    other sets: Sparse holds each; Lines each that does not move; Family each that does not move and
    is one directed flow with no endpoint settings; Component each with stocks whose flows are
    directed and that reads no keyed or dynamic read that moves, at any size and with any endpoint
    settings: a closed form holds each such read as one number through its segment, and a segment
    that takes no closed form runs as on Sparse. A set that integrates with another runs with it on
    Sparse."""
    if method in SOLVED:
        return group.solver and (method == MOVING_DECLARED or not group.moves)
    if group.solver:
        return False
    if method == SPARSE:
        return True
    if group.integrates:
        return False
    if method == COMPONENT:
        return group.stores > 0 and group.directed and not group.looked
    return not group.moves and (method == LINES or (group.single and not group.settled))


def choose(group, forced=None):
    """The method of a connected set (docs/engine/methods.md, "How the plan chooses a method"): the
    method `forced` (`Configuration.method`) where it applies to the set, a plain method to a set of
    no declared solver and Declared or MovingDeclared to a declared solver's, else the engine's own
    rule. A forced method that cannot hold a set that it applies to (`holds`) stops the run, and
    names the set: no other method runs it."""
    if forced is not None and (forced in SOLVED) == group.solver:
        if not holds(forced, group):
            raise SimulationError(
                f'{group.name}: the method {forced}, which the configuration chooses, cannot hold this '
                'connected set (docs/engine/methods.md)',
                kind='method_cannot_hold',
            )
        return forced
    if group.solver:
        return MOVING_DECLARED if group.moves else DECLARED
    if group.integrates:
        return SPARSE
    if not group.stores:  # a pipe with no stock at either end
        return SPARSE if group.moves else LINES
    if not group.moves:
        return FAMILY if group.single and not group.settled else LINES
    return COMPONENT if holds(COMPONENT, group) else SPARSE


@dataclass(frozen=True)
class Connected:
    """A connected set of stores and flows, the formulas and reductions that its rates read, each
    after those that it reads, the keyed reads by the time that they read, and its way: `FAMILY`,
    `LINES`, `COMPONENT`, `SPARSE` or `DECLARED` (see the module). `rates` are the actual rates
    and served fractions of other sets, and the results of other declared solvers, that its
    settings read, so it settles after them; `reads` is every engine name that its settings read,
    through formulas, reductions and dynamic reads, so that a moment knows which writes touch it. A
    set of a declared solver has its id (`solver`), its results other than rates (`results`), and
    whether what its problem reads moves between moments (`moves`), or whether it runs on
    MovingDeclared. `group` is what the choice of its way read of it (`choose`), when the plan made
    it; a set that a checkpoint restores has none, and keeps its way."""

    stores: tuple[str, ...]
    flows: tuple[str, ...]
    formulas: tuple[str, ...]
    stepped: tuple[str, ...]
    way: str
    rates: frozenset
    reads: frozenset
    solver: str | None
    results: tuple[str, ...]
    moves: bool
    group: Group | None = dataclasses.field(default=None, compare=False, repr=False)


def method_of(connected):
    """The method of a connected set: its way, or MovingDeclared for `DECLARED` with `moves`."""
    return MOVING_DECLARED if connected.way == DECLARED and connected.moves else connected.way


@dataclass(frozen=True, slots=True)
class _WatchedKeys:
    steps: frozenset[str]
    selectors: frozenset[str]


@dataclass(frozen=True)
class Expanded:
    """What a value or a node reads through formulas and reductions: the values that it reads that
    are none of these (`leaves`), the formulas and reductions on the way (`formulas`), the keyed
    reads by the time (`stepped`), and whether it reads the time otherwise (`time`)."""

    leaves: frozenset = frozenset()
    formulas: frozenset = frozenset()
    stepped: frozenset = frozenset()
    time: bool = False

    @staticmethod
    def union(parts):
        """What all of several expansions read (one pass: no set is copied for each part)."""
        leaves, formulas, stepped, time = set(), set(), set(), False
        for part in parts:
            leaves |= part.leaves
            formulas |= part.formulas
            stepped |= part.stepped
            time = time or part.time
        return Expanded(frozenset(leaves), frozenset(formulas), frozenset(stepped), time)


class Pending(Exception):
    """A computation over the dependency graph asks for values that are not known yet (`names`, in
    the order in which it reads them): its driver computes them first and runs it again (`walked`)."""

    def __init__(self, *names):
        super().__init__(*names)
        self.names = names


class _Unnamed(Exception):
    """The resolution of a named collection needs another that is not resolved yet (`Plan._named`):
    its key, its init, the scope that declares it and the origin that reads it."""

    def __init__(self, key, init, scope, origin):
        super().__init__(key)
        self.key, self.init, self.scope, self.origin = key, init, scope, origin


class _Refused:
    """What binding a part of a statement or a step raised (`Plan._early`): the run raises it where it
    first reads the part (`Plan._late`)."""

    __slots__ = ('problem',)

    def __init__(self, problem):
        self.problem = problem


def _renamed(node, names):
    """A node with each of its names replaced by the node that `names` gives it."""
    if isinstance(node, nodes.Ref):
        return names[node.name]
    if isinstance(node, nodes.Const):
        return node
    if isinstance(node, nodes.Unary):
        return nodes.unary(node.op, _renamed(node.operand, names))
    if isinstance(node, nodes.Binary):
        return nodes.binary(node.op, _renamed(node.left, names), _renamed(node.right, names))
    if isinstance(node, nodes.Compare):
        return nodes.compare(node.ops, [_renamed(part, names) for part in node.operands])
    if isinstance(node, nodes.BoolOp):
        return nodes.boolean(node.op, [_renamed(part, names) for part in node.values])
    if isinstance(node, nodes.IfElse):
        return nodes.if_else(*(_renamed(part, names) for part in (node.test, node.body, node.orelse)))
    if isinstance(node, nodes.Call):
        return nodes.call(node.function, [_renamed(part, names) for part in node.args])
    raise Outside(f'an expression node of kind {type(node).__name__}')


@functools.cache
def _uses(item, start):
    """Whether a read, a path or a start reads the start of kind `start` (This or Item)."""
    if isinstance(item, Path):
        return _uses(item.start, start)
    if isinstance(item, (This, Item, Local)):
        return isinstance(item, start)
    if isinstance(item, Literal):
        return any(_uses(path, start) for path in item.items)
    if isinstance(item, Where):
        return _uses(item.source, start) or any(_uses(read, start) for _, read in item.test.reads)
    if isinstance(item, By):
        return _uses(item.source, start)
    if isinstance(item, Lookup):
        return _uses(item.source, start) or any(_uses(read, start) for _, read in item.key.reads)
    if isinstance(item, Reduce):
        return _uses(item.source, start)
    if isinstance(item, Since):
        return _uses(item.event, start)
    return False


@dataclass(frozen=True)
class Frame:
    """The bare names of an occurrence, of a trigger or of a solver: its id (`tank.receive#0`,
    `grinder.refill.when[0]`), the point that each name stands for (`('value', engine name)`,
    `('flow', engine name)` or `('member', id)` of an entity parameter), and the scope of the check
    (`check.Scope`) in which its expressions resolve."""

    owner: str
    names: dict
    scope: Scope


@dataclass(frozen=True)
class Trigger:
    """A trigger of one receiver: its key (`grinder.refill.when[0]`), its origin, its receiver and
    the event that it starts; its condition, its captures (engine name and node, in written order)
    and its reset (`('when', node)` or `('after', node)`, or None) as nodes over engine names; its
    body, which a firing executes in `scope` (the captures are its frame)."""

    key: str
    origin: str
    member: str
    event: str
    test: nodes.Node
    captures: tuple
    reset: tuple | None
    body: tuple
    scope: tuple


@dataclass(frozen=True)
class Declared:
    """A declared solver of one member (spec, "An entity owns its solver"): its id (`provider.
    dispatch`), its origin and its member; the flows whose rates or served fractions it determines,
    and its other results (`values`: the stored numbers that it determines and its own unknowns,
    values of kind RESULT); its relations (origin, node) and its objectives (sense, node, origin),
    nodes over engine names, read in the scope of the solver (its inputs and unknowns are its bare
    names)."""

    id: str
    origin: str
    member: str
    flows: tuple[str, ...]
    values: tuple[str, ...]
    constraints: tuple
    objectives: tuple

    def nodes(self, plan):
        """Every node of the problem other than the settings of its flows: the relations, the
        objectives, and the bounds, references and scales of its results."""
        found = [node for _, node in self.constraints] + [node for _, node, _ in self.objectives]
        for name in self.values:
            value = plan.values[name]
            found += [
                part for part in (value.node, value.lower, value.upper, value.scale) if part is not None
            ]
        return found


@dataclass(frozen=True)
class Occurrence:
    """An occurrence of an event as a plan holds it: its id, its receiver, its event and its scope;
    the engine names of its values in the order in which its entry gives them a value (D14: its
    parameters, its built-in fields, then its locals and the plain settings of its flows in written
    order); its stored numbers, its flows and its formulas, which freeze at its finish; the occurrences
    that its references name, and its arguments. Its id, its time of start (`started`), its arguments
    and its references make it again (`RunPlan.occurrence`)."""

    id: str
    member: str
    event: p.Event
    scope: tuple
    initial: tuple
    stores: tuple
    flows: tuple
    formulas: tuple
    references: tuple = ()
    args: tuple = ()


class Plan:
    """See the module. `values` are in the order of the program: the root's, then each template's
    members in their order; `draws`, `flows` and `sets` likewise. Once made, a plan changes nothing:
    each of its tables is immutable (`_frozen`), and a run changes a copy of its own (`RunPlan`)."""

    # The sets of the findings that say what they consult, the innermost last: each takes the source
    # of a dynamic collection whose members the finding reads (`RunPlan.consulting`). A made plan
    # has none.
    _consulted = ()

    def __init__(self, program, configuration):
        self.program, self.configuration = program, configuration
        self.paths = resolved(program)  # what each path names, as the check of the program resolves it
        self.horizon = float(configuration.request.horizon)
        self.numerics = configuration.numerics
        # Each unit at the exact scale of the program, so that a quantity converts once, rounded once
        # (`core.units`): 20 min is the float of 1/3 h.
        self.units = UnitSystem(
            {unit.name: {'dimensions': dict(unit.dimension), 'scale': unit.scale} for unit in program.units}
        )
        # Each declared scale that the run evaluates: at its start, of each value of a member or of the
        # root (the floors read these), and at an occurrence's start, of its values (`Run.own_scale`).
        self.comparison_scales = {}
        self.floors = Floors(self)  # the floor of each value, from the program alone
        self.units.comparisons.factor = self.numerics.comparison_factor
        self.units.comparisons.named = self.comparison_quantity
        self.units.comparisons.concrete_definitions = True
        self.pools = pools_of(program)
        self.values, self.draws, self.flows, self.distributions = {}, {}, {}, {}
        self.changed = {}  # the engine name of a CHANGED value -> the stored value that it follows
        self.changed_of = {}  # a stored value -> the engine name of its CHANGED value
        self.described = {}  # `d.mean` or `d.std` -> (the distribution-valued value, `mean` or `std`)
        self.described_of = {}  # a distribution-valued value -> the engine names of its `.mean`, `.std`
        # The engine name of each read of a collection -> its `collections.Collection`, in the order in
        # which the plan names them (`_collect`).
        self.collections = {}
        self.ends, self.rankings = {}, {}  # (store, side) -> End; -> the items of a priority(...)
        self.connections = {}  # the engine name of each connection -> its `Connection`
        # The engine name of each flow and of each connection -> (what it is, its Flow or
        # Connection): `directed`, `route` and `legs` name a flow, `forward`, `backward` and `leg` a
        # connection of a route or of a flow with legs.
        self._parts = {}
        self._numbers = {}  # the creation number of each flow and connection, from 0 (its key)
        # (origin, the member that it belongs to, its node): over inputs, checked once; over state
        # (`checks`), checked after every round and moment and watched between moments.
        self.asserts, self.checks = [], []
        self.failures = []  # the errors of the setup that the plan finds: the run fails with them
        self._making = True  # until the plan is made: an error that it finds then waits in `failures`
        self._derived = {}  # (owner, read) -> the engine name of a reduction or a keyed read
        # (the id of a named collection's init, the owner of its scope) -> what it names (`_named`).
        self._collection_points = {}
        # What the plan is finding now, which a nested search of the same kind waits for: `naming`, a
        # named collection (`_named`); `expanding`, an expansion (`_expansion_of`); and `binding`, a part
        # of a statement or a step, whose errors wait for the run's first read of it (`_early`).
        self._busy = set()
        self._chosen_of = {}  # a shared key sequence and its predicates -> natural key index
        self._fixed_filters = {}  # test tuple identity -> (tuple, whether all operands are immutable)
        self._fixed_lookups = {}  # the keyed reads that the inputs were found to fix (`_fixed`)
        self._expanded = {}
        # A node that reads several names -> what it reads (`expansion`), kept from its second read on,
        # until a definition changes; and the nodes read once so far.
        self._expansions, self._read_once = {}, set()
        self._places = {}  # the place of each value in `values`, for `ordered`
        self._given = {(item.member, item.name): item for item in configuration.inputs}
        self._copies = []  # (distribution-valued value, the value whose distribution it copies, origin)
        # A value that a commit gave a new definition -> [(time, its `Value` from then on)], the
        # first its own from its start (`define`). Reads under these definitions keep their version.
        self.defined, self._version = {}, 0
        # (a collection that reads no `this`, steps) -> entries and their projected values
        # (`_keyed`); (ids of those) -> what they read that can change (`_members_part`)
        self._shared, self._members = {}, {}
        self._statements = {s.origin: s for s, _ in self.paths.statements.scoped}  # `definitions_of`
        # (the id of an expression or a path of a statement or a step, the owner of its scope) -> (its
        # node over engine names, or what the path names; the expression or the path), bound once
        # (`bind`): at the end of the plan for the setup and the triggers, at its declaration for an
        # occurrence (`occurrence`).
        self._nodes, self._points = {}, {}
        # (the id of a where over members that change in a run, a member) -> the test of the where bound
        # to that member, and the where (`member_test`).
        self._member_tests = {}
        self._refuse_parts()
        self._occurrence_settings = _occurrence_settings(self.paths)
        self.events = {}  # (member id, event name) -> (template, row, member, Event)
        self.occurrences = {}  # (member id, event name) -> points indexed by start time
        self.frames = {}  # occurrence id -> its scope (template, row, member, Frame)
        self.end_flows = {}  # (store, side) -> the connections present at a dynamic endpoint
        self._end_points = {}  # (store, side) -> current member points, until membership changes
        self.end_history = {}  # (store, side) -> every connection that was ever present there
        self.solvers = {}  # the id of each declared solver -> its `Declared`
        self.results = {}  # a value of kind RESULT -> the id of the solver that determines it
        self.solved_flows = {}  # a flow whose rate a declared solver determines -> its id
        self.shared = set()  # calculated leg and endpoint rates, read as whole answers
        self._settings_index = ({}, {})
        # With flows of events, every endpoint's collection of flows changes in a run.
        self.dynamic_ends = any(
            isinstance(part, p.Flow)
            for template in program.templates
            for event in template.events
            for part in event.locals
        )
        # The values of each scope, then the flows, whose ends are values, then the expressions of
        # each: an expression may read a part that comes later.
        self._declared, self._planned = [], False
        # The stores of the program and of its occurrences -> (their value, their scope); the
        # connections that meet each endpoint (store, side) from the start; the endpoints whose
        # request or capacity a statement sets (`_declare_ends`); the stocks, and the locals of events
        # that are stocks in each occurrence (`_stock_targets`).
        self._stores, self._incident, self._set_ends = {}, {}, set()
        self.stocks, self._stock_locals = set(), set()
        members = [
            (template, row, member)
            for template in program.templates
            for row, member in enumerate(template.members)
        ]
        for template, row, member in members:
            for event in template.events:
                self.events[(member.id, event.name)] = (template, row, member, event)
                self.occurrences[(member.id, event.name)] = OccurrenceHistory()
        for value in program.root:
            self._declare(value, None)
        for scope in members:
            for value in scope[0].values:
                self._declare(value, scope)
            if scope[0].status is not None:
                self._declare_status(scope[0].status, scope)
        for scope in members:
            for flow in scope[0].flows:
                self._declare_flow(flow, scope)
        self._declare_ends(members)
        self._stock_targets(members)
        for scope in members:
            for solver in scope[0].solvers:
                self._declare_solver(solver, scope)
        unused = sorted(f'{member}.{name}'.lstrip('.') for member, name in self._given)
        if unused:
            raise ConfigurationError(f'no input of the program has these names: {", ".join(unused)}')
        self._copied()
        for name, found in list(self.distributions.items()):
            # The `.mean` and `.std` of a distribution of a member or of the root, which a caller may read.
            for which in ('mean', 'std') if found.family != 'categorical' else ():
                self._described(name, which)
        for make in self._declared:
            make()
        self._planned = True  # what is declared from now on is made at once (`end_of`)
        for check in program.asserts:
            self._assertion(check, None)
        for scope in members:
            for check in scope[0].asserts:
                self._assertion(check, scope)
        self.triggers = [
            self._trigger(scope, event, index)
            for scope in members
            for event in scope[0].events
            for index in range(len(event.triggers))
        ]
        self.moving = self._moving()
        self.sets = tuple(self.connect(list(self.flows), self.moving))
        self.asserts = self._classify_asserts()
        self._bind(program.setup, None)
        for trigger in self.triggers:
            self._bind(trigger.body, trigger.scope)
        self._making = False
        for name, value in list(vars(self).items()):
            setattr(self, name, _frozen(value))

    def comparison_quantity(self, name, lookup=None):
        """The value's unit, its floor and the formula that supplies its value now (`lookup(name)` gives
        the value as a transaction or a reader sees it). The floor follows from the program alone
        (`floors.Floors`): no floor depends on the state of a run."""
        unit, floor = self.floors.of(name)
        value = self.values.get(name) if lookup is None else lookup(name)
        definition = value.node if value is not None and value.kind == FORMULA else None
        if definition is None and name in self.collections:
            definition = self.collections[name].definition(self)
        return Binding(unit, floor, definition)

    @classmethod
    def of(cls, program, configuration):
        """The plan of a run of a program under a configuration."""
        return cls(program, configuration)

    # ---- what this slice refuses ----------------------------------------------------------------

    def _refuse_parts(self):
        """The assignment of a collection in a stage, which the language does not have: a
        collection's members are links to them, fixed for the run."""
        for statement, _ in self.paths.statements.scoped:
            if isinstance(statement, p.Assign) and isinstance(statement.value, Path):
                raise Outside(
                    f'{statement.origin}: an assignment of a collection in a stage: a collection holds links to '
                    'its members, and links are fixed for the run (spec: "A link is set by its '
                    'initializer, by a table or by a `change`, and no stage assigns one")'
                )

    def _assertion(self, check, scope):
        """An assertion of the root (`scope` None) or of a member, in `asserts` until the connected
        sets are known (`_refuse_reads` moves each that is over state to `checks`)."""
        member = scope[2].id if scope is not None else ''
        node = self.node(check.test, scope, check.origin)
        self.asserts.append((check.origin, member, node))

    def fail(self, problem):
        """An error of the setup that the plan finds (a `SimulationError`): the run fails with it at its
        start, or now when the run has started (a part of an occurrence is planned when the occurrence
        starts). One in a part of a statement or a step that the plan binds stops the run where it
        first reads that part (`_early`)."""
        if not self._making or 'binding' in self._busy:
            raise problem
        self.failures.append(problem)

    def _classify_asserts(self):
        """The assertions over inputs: one that reads what is not fixed by the inputs is over state
        (`checks`)."""
        fixed = []
        for check in self.asserts:
            (fixed if self._fixed(self.expansion(check[2])) else self.checks).append(check)
        return fixed

    def _fixed(self, found, *, current=False):
        """Whether what an expansion reads is fixed by the inputs: inputs, links, and keyed reads
        with a fixed key of what is fixed (followed on a list, with no recursion). A formula with
        a possible writer is fixed at most until the next definition (`current`)."""
        todo, seen = [found], set()
        while todo:
            part = todo.pop()
            if part.time or part.stepped:
                return False
            if not current and part.formulas and not self.floors.writable.isdisjoint(part.formulas):
                return False
            lookups = []
            for leaf in part.leaves:
                value = self.values.get(leaf)
                if value is None or value.kind in FIXED:
                    continue  # a draw, which only an input's initializer executes
                if leaf not in self.collections or not self.collections[leaf].indexed:
                    return False
                lookups.append(leaf)
            for leaf in lookups:
                key = leaf, current
                if key not in self._fixed_lookups and key not in seen:
                    seen.add(key)
                    todo.append(self.lookup_reads(leaf))
        self._fixed_lookups.update(dict.fromkeys(seen, True))
        return True

    def fixed_filter(self, name):
        """Whether the kept entries of a read of resolved entries can be reused across states and
        historical reads. Only direct reads of immutable fields qualify. A formula can be redefined
        even if its opening is constant."""
        return self._fixed_tests(self.collections[name].tests)

    def _fixed_tests(self, tests):
        found = self._fixed_filters.get(id(tests))
        if found is None:
            fixed = all(
                read in self.values and self.values[read].kind in FIXED
                for test in tests
                if test is not None
                for read in nodes.names(test)
            )
            found = self._fixed_filters[id(tests)] = (tests, fixed)
        return found[1]

    def _members_part(self, keyed, values):
        """What the members of a keyed read read that the inputs do not fix (`Expanded`): of their
        keys and their tests, or (`values`) of the values that they project; each found once for
        members that several keyed reads share, and only when it is asked for (whether the keys
        are fixed reads no value). What the inputs fix never changes, so nothing needs to know that
        it is read."""
        key = (id(keyed.tests), id(keyed.keys), id(keyed.names), values)
        found = self._members.get(key)
        if found is None:
            if values:
                reads = set(keyed.names)
            else:
                reads = {name for test in keyed.tests if test is not None for name in nodes.names(test)}
                reads |= {each for each in keyed.keys if isinstance(each, str)}
            expansions = [self.expanded(read) for read in sorted(reads)]
            found = Expanded.union([part for part in expansions if not self._fixed(part)])
            found = (found, keyed)  # the keyed read keeps the ids of its tuples
            self._members[key] = found
        return found[0]

    def fixed_keys(self, name):
        """Whether a keyed read can share its index until a new definition is installed."""
        if not self.fixed_filter(name):
            return False
        found = self._members_part(self.collections[name], False)
        return self._fixed(found, current=True)

    def stepped(self, name):
        """Whether a keyed read is by the time with keys that the inputs fix: it selects a member at
        each of its key times, which are moments of the run, and reads that member's value then
        (`collections.Stepped`). Any other keyed read is evaluated where it is read."""
        return self.collections[name].by_time and self.fixed_keys(name)

    def lookup_reads(self, name):
        """What a keyed read reads that can change (`Expanded`): its key, and what its members read
        that the inputs do not fix (of a stepped one, the values of its members only). A constant key
        over the natural keys of entries that no test filters selects one entry when the plan is made
        (re-audit 15): the read reads that entry alone, so a value that the others read is no cycle."""
        keyed = self.collections[name]
        values = self._members_part(keyed, True)
        if self.stepped(name):
            return values
        return Expanded.union([self._members_part(keyed, False), values, self.expansion(keyed.key)])

    def watched_keys(self, roots):
        """Classify the keyed reads reachable from the watched names in one walk, including filters,
        projections and past members. Stop at a rate, which reads keys on the side of its step.
        The run schedules band entries for fixed time keys. For other selectors, the predictor
        checks which keys or filters move (`region.key_surfaces`)."""
        steps, selectors, seen = set(), set(), set()
        todo = sorted(roots)
        while todo:
            name = todo.pop()
            if name in seen:
                continue
            seen.add(name)
            collection = self.collections.get(name)
            if collection is not None:
                if collection.indexed and self.stepped(name):
                    steps.add(name)
                elif collection.selects and collection.key is not None:
                    selectors.add(name)
                todo.extend(sorted(collection.reads(self) - seen))
                continue
            value = self.values.get(name)
            if value is not None and value.kind == FORMULA and not self.is_rate(name):
                todo.extend(sorted(nodes.names(value.node) - {'t'} - seen))
        return _WatchedKeys(frozenset(steps), frozenset(selectors))

    def reads_at_keys(self, name, found=None):
        """Whether the value `name` reads, through formulas, reductions and keyed reads, a keyed read that
        the step of a way reads at its keys, with no band (`found`: its expansion, `expanded`): one by
        the time over keys that the inputs fix (`stepped`), or one of members that change in a run by
        their natural keys (`collections.member_at`). A rate that reads one reads it so too
        (`Run._sides_of`, `Reader._stepping`)."""
        found = self.expanded(name) if found is None else found
        if found.stepped:
            return True
        for leaf in found.leaves:
            collection = self.collections.get(leaf)
            if (
                collection is not None
                and collection.dynamic
                and collection.selects
                and collection.by is None
                and collection.key is not None
            ):
                return True
        return False

    def _natural_member(self, entries, key):
        """The member of a constant creation number under this plan's comparisons.
        False below the first key, None where only the run knows which member to read."""
        if not isinstance(key, nodes.Const):
            if nodes.names(key):
                return None
            value = self.units.comparisons.literal_value(key)
            if value is None:
                return None
            key = nodes.const(value)
        if isinstance(key.value, bool | str):
            return None
        keys, tests = entries.keys, entries.tests
        identity = id(keys), id(tests)
        found = self._chosen_of.get(identity)
        if found is None:
            natural = all(test is None for test in tests) and all(type(k) is int for k in keys)
            found = self._chosen_of[identity] = (keys, tests, Keys(keys, natural=True) if natural else None)
        index = found[2]
        if index is None:
            return None
        place = index.natural_member(self.units, key)
        return False if place is None else entries.points[place]

    def lookup_moves(self, name, moving):
        """Whether `name` is a keyed read of resolved entries that changes between moments, where
        `moving` holds the stores that do: the value of a member that it can select moves, or, for one
        that is not stepped, its key or a key of its members does, the time included (a stepped one
        changes its member only at its key times, which are moments)."""
        if name not in self.collections or not self.collections[name].indexed:
            return False
        found = self.reads_now(self.lookup_reads(name))
        return found.time or any(leaf in moving for leaf in found.leaves)

    def dynamic_moves(self, name, moving):
        """Whether `name` is a read of members that change in a run whose value changes between
        moments, where `moving` holds the stores that do: what selects and keeps its members now, or
        what they project, reads one of those stores or the time (`reads_now`). Its members change
        only at moments."""
        if not self._changing(name):
            return False
        found = self.reads_now(Expanded(leaves=frozenset({name})))
        return found.time or any(leaf in moving for leaf in found.leaves)

    def _number_flow(self, name):
        self._numbers[name] = len(self._numbers)

    def number(self, name):
        """The creation number of a flow or a connection, from 0: its natural key."""
        return self._numbers[name]

    def creation_number(self, point):
        """Tie order of the member or flow on which a static collection defines its key."""
        kind, name = point
        if kind == 'member':
            return self.program.member(name)[1]
        return self.number(name)

    def _is_rate(self, name):
        value = self.values.get(name)
        return value is not None and value.kind == RATE

    # ---- the values and the flows ---------------------------------------------------------------

    def _add(self, value):
        if value.name in self.values or value.name in self.flows:
            raise Outside(f'{value.name}: two values that the engine names alike')
        self.values[value.name] = value

    def size(self):
        """How much the plan has named: a read that names a value, a draw or a derived read grows it."""
        return len(self.values), len(self.draws), len(self._derived), len(self.failures)

    @staticmethod
    def owner_of(scope):
        """The owner of the values of a scope: an occurrence's id, a member's id, or the root's."""
        if scope is None:
            return ''
        return scope[3].owner if len(scope) > 3 else scope[2].id

    def _declare(self, value, scope):
        """A value of the root (`scope` None), of one member ((template, row, member)) or of an
        occurrence ((template, row, member, frame))."""
        member = scope[2] if scope is not None else None
        local = scope is not None and len(scope) > 3
        key = Key(self.owner_of(scope), (value.name,))
        name = name_of(key)
        if value.kind == p.COLLECTION:
            return  # a collection has no value of its own: a path that steps into it reads its init
        if value.kind == p.LINK:
            if member is None:
                raise Outside(
                    f'{value.origin}: a link of the root, which the language does not have: a link '
                    'belongs to an entity or a template (at the top level, `name: Template` is a member)'
                )
            target = self.program.template(value.type.template)
            linked = target.members[member.link(value.name)].id
            self._add(Value(name, key, LINK, nodes.const(linked)))
            return
        own = member.value(value.name) if member is not None and not local else None
        init = own if own is not None else value.init
        if isinstance(value.type, p.DistributionType):
            self._declare_distribution(value, scope, name, init)
            return
        if not isinstance(value.type, (p.Number, p.Bool, p.EnumType, p.Text)):
            raise InternalFault(
                f'{value.origin}: a value of type {type(value.type).__name__}, which the check passed'
            )
        unit = value.type.unit if isinstance(value.type, p.Number) else ''
        boolean = isinstance(value.type, p.Bool)
        given = self._given.pop((key.owner, value.name), None)
        if given is not None and value.kind != p.INPUT:
            raise ConfigurationError(f'{name} is no input: a configuration sets only inputs')
        kind = {p.INPUT: INPUT, p.STATE: STATE, p.FORMULA: FORMULA}[value.kind]

        def make():
            shape, binding = None, ()
            if given is not None:
                node = self._given_node(given, name, unit, boolean, value.type)
            else:
                expression = init.expr if kind == FORMULA else init
                node, binding = self._bound(expression, scope, value.origin)
                shape = expression.node if binding is not None else None
            bounds = [
                self.node(bound, scope, value.origin) if bound is not None else None
                for bound in (value.lower, value.upper)
            ]
            scale = self.node(value.scale, scope, value.origin) if value.scale is not None else None
            self.values[name] = Value(
                name, key, kind, node, unit, boolean, *bounds, scale, given is not None, shape, binding or ()
            )

        self._add(Value(name, key, kind, None, unit, boolean))
        self._declared.append(make)

    def _declare_status(self, status, scope):
        """The status display of one member: a formula whose value is the text `case[k]` of the first
        case whose condition holds, the last case's when none does, so the record follows the case that
        applies at each time, as it follows any formula, and a report reads its rating and its text."""
        key = Key(scope[2].id, ('status',))
        name = name_of(key)

        def make():
            node = nodes.const(f'case[{len(status.cases) - 1}]')
            for k in range(len(status.cases) - 2, -1, -1):
                case = status.cases[k]
                node = nodes.if_else(
                    self.node(case.test, scope, case.origin), nodes.const(f'case[{k}]'), node
                )
            self.values[name] = Value(name, key, FORMULA, node)

        self._add(Value(name, key, FORMULA, None))
        self._declared.append(make)

    def _declare_distribution(self, value, scope, name, init):
        """A distribution-valued value: the configuration's distribution, or its default, written in
        place or, through a path, the distribution of another such value at the start."""
        given = self._given.pop((self.owner_of(scope), value.name), None)
        if given is not None:
            if value.kind != p.INPUT:
                raise ConfigurationError(f'{name} is no input: a configuration sets only inputs')
            if not isinstance(given.value, Distribution):
                raise ConfigurationError(f'{name} is distribution-valued: it takes a distribution')
            init = given.value
        if isinstance(init, Path):
            point = self.resolve(init, scope, value.origin)
            self._copies.append((name, point[1], value.origin))
            return
        if not isinstance(init, Distribution):
            raise InternalFault(f'{value.origin}: a distribution-valued value that is no distribution')
        self.distributions[name] = init

    def _copied(self):
        """The distributions that paths name, once those that they name are known."""
        pending = list(self._copies)
        self._copies.clear()
        while pending:
            left = [item for item in pending if item[1] not in self.distributions]
            for name, target, _ in pending:
                if target in self.distributions:
                    self.distributions[name] = self.distributions[target]
            if len(left) == len(pending):
                raise InternalFault(
                    f'{left[0][2]}: {left[0][1]} holds no distribution, and the check passed it'
                )
            pending = left

    def _given_node(self, given, name, unit, boolean, value_type=None):
        """The node of the value that a configuration gives an input, in canonical units (D2). Its
        unit is a spelling of the program's table, or a unit of the library given whole. An enum
        input takes a member of its enum, and a text input a text."""
        found = given.value
        if isinstance(value_type, p.EnumType):
            members = self.program.enum(value_type.enum).members
            if not isinstance(found, EnumValue) or found.member not in members:
                raise ConfigurationError(f'{name} takes a member of {value_type.enum}, not {found!r}')
            return nodes.const(found.member)
        if isinstance(value_type, p.Text):
            if not isinstance(found, str):
                raise ConfigurationError(f'{name} is a text: it takes a text, not {found!r}')
            return nodes.const(found)
        if boolean:
            if not isinstance(found, bool):
                raise ConfigurationError(f'{name} is a yes/no: it takes true or false, not {found!r}')
            return nodes.const(found)
        if not isinstance(found, Quantity) or isinstance(found.number, bool):
            raise ConfigurationError(f'{name} is a number in {unit or "no unit"}: it takes a quantity')
        try:
            declared = self.program.unit(unit)
            written = found.unit if isinstance(found.unit, p.Unit) else self.program.unit(found.unit)
        except KeyError:
            raise ConfigurationError(
                f'{name}: the unit {found.unit!r} is not in the program; '
                'give a unit of the library with its dimension and scale'
            ) from None
        if not declared.compatible(written):
            raise ConfigurationError(
                f'{name} is in {unit or "no unit"}: {written.name or "no unit"} does not convert'
            )
        if found.number == 0:
            return nodes.const(float(found.number))  # preserve the sign of zero
        try:
            # An override and the same quantity in model text round once, after conversion.
            scaled = float(rational(found.number) * rational(written.scale))
        except (ValueError, OverflowError):
            unit_name = written.name or 'no unit'
            raise ConfigurationError(f'{name}: expected a finite quantity in {unit_name}') from None
        return nodes.const(scaled)

    def _declare_flow(self, flow, scope):
        """A flow of one member: its ends, its requests and capacities, and what the run gives of it:
        the actual rate of a directed flow and the signed actual rate of a route, which the network
        gives, and the served fraction of a flow with legs. The rates of the legs are formulas of
        these: `max(rate, 0)` forward and `max(-rate, 0)` backward on a route (and so are their
        requests, of the route's signed request), and the fraction times the positive part of the
        leg's request on a flow with legs."""
        owner = self.owner_of(scope)
        name = name_of(Key(owner, (flow.name,)))
        self._number_flow(name)
        if flow.kind == p.LEGS:
            fraction = name_of(Key(owner, (flow.name, 'served_fraction')))
            self._add(Value(fraction, Key(owner, (flow.name, 'served_fraction')), RATE, None, ''))
            legs = []
            for leg in flow.legs:
                steps, origin = (flow.name, leg.name), leg.origin or flow.origin
                ends = [self._end(end, scope, origin) for end in (leg.source, leg.sink)]
                request, capacity = self._settings(leg, steps, scope, origin)
                made = Connection(name_of(Key(owner, steps)), *ends, request, capacity, leg.unit, LEG)
                rate = Key(owner, (*steps, 'actual_rate'))
                # Keep the allocation floor out of branch selection, as for a local rate.
                # Both operands are references, so only their definitions can switch.
                served, raw = nodes.ref(fraction), nodes.ref(request)
                node = nodes.binary('mul', served, raw)
                allocated = nodes.binary('mul', served, _positive_part(raw))
                self.shared.add(name_of(rate))
                self._add(Value(name_of(rate), rate, FORMULA, node, leg.unit, leg_allocation=allocated))
                self._parts[made.name] = (LEG, made)
                self._number_flow(made.name)
                legs.append(made)
            made = Flow(name, None, None, None, None, '', LEGS, tuple(legs))
            self._parts[name] = (LEGS, made)
            self.flows[name] = made
            return
        ends = [self._end(end, scope, flow.origin) for end in (flow.source, flow.sink)]
        request, capacity = self._settings(flow, (flow.name,), scope, flow.origin)
        rate = Key(owner, (flow.name, 'actual_rate'))
        if flow.kind == p.REVERSIBLE:
            if None in ends:
                raise InternalFault(f'{flow.origin}: a reversible route that ends at SOURCE or SINK')
            made = Flow(name, *ends, request, capacity, flow.unit, ROUTE)
            self._add(Value(name_of(rate), rate, RATE, None, flow.unit))
            for leg in made.connections:
                for which, signed in (('actual_rate', name_of(rate)), ('request', request)):
                    part = nodes.ref(signed) if leg.role == FORWARD else nodes.unary('neg', nodes.ref(signed))
                    key = Key(owner, (flow.name, leg.role, which))
                    node = _positive_part(part)
                    if which == 'actual_rate':
                        self.shared.add(name_of(key))
                    self._add(Value(name_of(key), key, FORMULA, node, flow.unit))
                self._parts[leg.name] = (leg.role, leg)
                self._number_flow(leg.name)
            self._parts[name] = (ROUTE, made)
            self.flows[name] = made
            return
        made = Flow(name, *ends, request, capacity, flow.unit)
        self._parts[name] = (DIRECTED, made)
        node = made.rate if made.source is None and made.sink is None else None
        self._add(Value(name_of(rate), rate, RATE, node, flow.unit))
        self.flows[name] = made

    def _settings(self, flow, steps, scope, origin):
        """The engine names of the request (zero when left out) and of the capacity (None when left
        out) of a flow or a leg, declared as values under the key steps `steps`."""
        owner = self.owner_of(scope)
        names = {}
        for which in ('request', 'capacity'):
            setting = getattr(flow, which)
            if setting is None and which == 'capacity':
                continue
            key = Key(owner, (*steps, which))
            names[which] = name_of(key)
            kind = FORMULA if isinstance(setting, Formula) else CAPTURE
            self._add(Value(name_of(key), key, kind, None, flow.unit))

            def make(setting=setting, key=key, kind=kind):
                shape, binding = None, ()
                if setting is None:
                    node = nodes.const(0)  # a request left out is zero
                else:
                    expression = setting.expr if isinstance(setting, Formula) else setting
                    node, binding = self._bound(expression, scope, origin)
                    shape = expression.node if binding is not None else None
                self.values[name_of(key)] = Value(
                    name_of(key), key, kind, node, flow.unit, shape=shape, binding=binding or ()
                )

            self._declared.append(make)
        return names['request'], names.get('capacity')

    def _end(self, end, scope, origin):
        """The engine name of a stored number at an end of a flow, or None for SOURCE and SINK."""
        if isinstance(end, p.Outside):
            return None
        point = self.resolve(end, scope, origin)
        found = self.values.get(point[1]) if point[0] == 'value' else None
        if found is None or found.kind != STATE or found.boolean:
            raise Outside(f'{origin}: an end of a flow that is no stored number of this slice')
        return point[1]

    def _declare_ends(self, members):
        """The endpoints that the program sets, those that a stage, a trigger or the setup names
        (`_named_ends`), configured or not, and every endpoint of a stored number that a flow of a
        member, or of an event of a member (`_reached`), meets on that side: each is in the network
        from the start, so that a stage may set its allocation or its request and the sets of its
        store read it, and a caller may read it whatever else reads it (spec: a stored quantity gains
        an `outflow` scope when it supplies a flow; "Any named value can be reported"; "Flows created
        during a run"). An endpoint that a formula reads is declared when its path is read
        (`end_of`), as the plan is made; one that a path names only through an occurrence, when the
        occurrence starts."""
        self._open_capacities(self.program.setup, [None], local=False)
        for template in self.program.templates:
            for event in template.events:
                self._open_capacities(
                    event, [scope for scope in members if scope[0] is template], local=False
                )
        for flow in self.flows.values():
            for connection in flow.connections:
                self.connections[connection.name] = connection
                for side, end in zip(SIDES, (connection.source, connection.sink)):
                    if end is not None:
                        self._incident.setdefault((end, side), []).append(connection.name)
        if self.dynamic_ends:
            self.end_flows.update((pair, list(flows)) for pair, flows in self._incident.items())
            self.end_history.update((pair, list(flows)) for pair, flows in self._incident.items())
        met = set(self._incident) | {
            (point[1], side)
            for scope in members
            for event in scope[0].events
            for flow in event.locals
            if isinstance(flow, p.Flow)
            for leg in flow.legs or (flow,)
            for end, side in flow_sides(leg)
            for point in self._reached(end, scope, event, flow.origin)
            if point[0] == 'value'
        }
        self.stocks.update(store for store, _ in met)
        scopes = [(value, None) for value in self.program.root]
        scopes += [(value, scope) for scope in members for value in scope[0].values]
        for value, scope in scopes:
            store = name_of(Key(scope[2].id if scope is not None else '', (value.name,)))
            self._stores[store] = (value, scope)
            for side in SIDES:
                if getattr(value, side) is not None or (store, side) in met:
                    self.end_of(store, side, value.origin)
        self._name_ends(self.program.setup, [None], local=False)
        for template in self.program.templates:
            for event in template.events:
                self._name_ends(event, [scope for scope in members if scope[0] is template], local=False)

    def _stock_targets(self, members):
        """A stock is an endpoint of a flow or a move anywhere in the program. Occurrence names
        do not yet exist: retain the slot's role and instantiate it along with each occurrence."""
        paths = resolved(self.program)
        by_template = {}
        for scope in members:
            by_template.setdefault(scope[0].name, []).append(scope)

        def target(path, context, scopes, origin):
            if not isinstance(path, Path):
                return
            found = paths.found(path, context)
            if (
                found is None
                or found.kind != 'value'
                or found.part.kind != p.STATE
                or not isinstance(found.part.type, p.Number)
            ):
                return
            if isinstance(found.owner, p.Event):
                self._stock_locals.add(id(found.part))
                return
            # Resolve fixed member paths and entity parameters, following their actual links.
            reached = False
            for scope in scopes if _uses(path, This) else (None,):
                for point in self._reached(path, scope, context.event, origin):
                    points = point[1].points if point[0] == 'many' else (point,)
                    if point[0] in ('value', 'many'):
                        reached = True
                        self.stocks.update(each[1] for each in points if each[0] == 'value')
            if not reached and isinstance(found.owner, p.Template):
                # A runtime selection from a template can choose any instance of its declaration.
                for member in found.owner.members:
                    self.stocks.add(name_of(Key(member.id, (found.part.name,))))

        for statement, context in self.paths.statements.scoped:
            if isinstance(statement, p.Move):
                scopes = (
                    by_template.get(context.template.name, ()) if context.template is not None else (None,)
                )
                for path in (statement.source, statement.destination):
                    target(path, context, scopes, statement.origin)

        for template in self.program.templates:
            scopes = by_template.get(template.name, ())
            for event in template.events:
                context = Scope(template, event)
                for part in event.locals:
                    if isinstance(part, p.Flow):
                        for leg in part.legs or (part,):
                            for path in (leg.source, leg.sink):
                                target(path, context, scopes, part.origin)

    def is_stock(self, key, part):
        """Whether a declared value has a stock ledger, including an occurrence yet to start."""
        return name_of(key) in self.stocks or ('#' in key.owner and id(part) in self._stock_locals)

    def _name_ends(self, part, scopes, local):
        """Declare the endpoints that the statements and the conditions of `part` (the setup's
        statements, or an event) name, resolved in each scope of `scopes` that runs them: the paths
        from `this`, a member, the root or the instances of a template (`local` false), or from the
        bare names of an occurrence (`local`). A path from anything else (a where, a keyed read), and
        one that does not resolve here or names no endpoint, is resolved when it runs,
        as before."""
        starts = (Local,) if local else (This, Named, Root, Instances)
        for path, side, origin, sets in _named_ends(part, self.paths.statements.of(part)):
            if not isinstance(path.start, starts):
                continue
            for scope in scopes:
                try:
                    point = self.resolve(path, scope, origin)
                    for each in point[1].points if point[0] == 'many' else (point,):
                        if each[0] == 'value' and each[1] in self._stores:
                            self.end_of(each[1], side, origin)
                            if sets:
                                self._mark_set(each[1], side)
                            if sets == 'capacity':
                                self._open_end_capacity(each[1], side)
                except Outside:
                    continue

    def _open_capacities(self, part, scopes, local):
        """A flow's capacity that the model leaves out and that a statement of `part` sets (the setup's
        statements, or an event, from the starts that `_name_ends` takes) is a value of its own: no
        limit until a stage sets it (spec: "Omission imposes no extra throughput limit"; "an event ...
        assigns its capacity a rate"), held as the number of no limit (`math.inf`, which a checkpoint
        holds as `{"float": "inf"}`) until a stage writes another. A read of it before then gives no
        limit."""
        starts = (Local,) if local else (This, Named, Root, Instances)
        for path, origin in _set_capacities(self.paths.statements.of(part)):
            if not isinstance(path.start, starts):
                continue
            for scope in scopes:
                try:
                    point = self.resolve(path, scope, origin)
                except Outside:
                    continue
                for each in point[1].points if point[0] == 'many' else (point,):
                    if each[0] == 'flow':
                        self._open_capacity(each[1])

    def _open_capacity(self, name):
        """The capacity of no limit of the flow or the leg `name`, where it has none (`_open_capacities`),
        in the place of that flow or leg, and of its connections where the plan holds them: those of a
        flow that was there before the occurrence that opens it (`RunPlan.occurrence`), whose
        endpoints a write of the capacity changes (`setting_ends`)."""
        what, found = self._parts[name]
        if what not in (DIRECTED, ROUTE, LEG) or found.capacity is not None:
            return
        own = self.values[found.request].key
        key = Key(own.owner, (*own.steps[:-1], 'capacity'))
        self._add(Value(name_of(key), key, CAPTURE, nodes.const(math.inf), found.unit))
        made = replace(found, capacity=name_of(key))
        self._parts[name] = (what, made)
        if what == LEG:
            parent = self.flows[name.rsplit('.', 1)[0]]
            legs = tuple(made if leg.name == name else leg for leg in parent.legs)
            flow = self.flows[parent.name] = replace(parent, legs=legs)
        else:
            flow = self.flows[name] = made
        held = [connection for connection in flow.connections if connection.name in self.connections]
        for connection in held:
            self.connections[connection.name] = connection
        if held:
            self._settings_index[0].clear()  # the index holds the connections that it read
        self._names_change(OPENED, name)

    def _open_end_capacity(self, store, side):
        """The capacity of no limit of an endpoint that a statement sets, where it has none."""
        end = self.ends[(store, side)]
        if end.capacity is not None:
            return
        own = self.values[end.request].key
        key = Key(own.owner, (*own.steps[:-1], 'capacity'))
        self._add(Value(name_of(key), key, CAPTURE, nodes.const(math.inf), self.values[end.request].unit))
        self.ends[(store, side)] = replace(end, capacity=name_of(key))
        self._names_change(OPENED, (store, side))

    def _mark_set(self, store, side):
        """An endpoint that a statement sets (`settled`), where it was not one."""
        if (store, side) not in self._set_ends:
            self._set_ends.add((store, side))
            self._names_change(OPENED, (store, side))

    def _names_change(self, what, about):
        """A change of a table of the plan once it is made, of what was there before: (what it is, what
        it is about), as `RunPlan.structure` names it. The plan of a program keeps no list of its
        changes: what a run keeps is found of the plan of the run."""

    def _reached(self, end, scope, event, origin):
        """The points that an end of a flow of an event can name, from the member `scope`: of a path
        from the member or the root, its point; of a path from an entity parameter of the event, the
        point from each member of the template that the parameter's type allows. Any other end names
        a store of an occurrence, which the occurrence makes (`occurrence`)."""
        if not isinstance(end, Path):
            return []  # SOURCE or SINK
        # A filter, a sort or a lookup can select only members of its source. Membership of
        # their stock slots is defined before the runtime selector has a value.
        while isinstance(end.start, (Where, By, Lookup)):
            end = end.start.source.then(*end.steps)
        if isinstance(end.start, Literal):
            return [
                point
                for item in end.start.items
                for point in self._reached(item.then(*end.steps), scope, event, origin)
            ]
        if isinstance(end.start, (This, Named, Root, Instances)):
            return [self.resolve(end, scope, origin)]
        if event is None:
            return []
        entities = {each.name: each.type for each in event.params if isinstance(each.type, p.EntityType)}
        found = entities.get(end.start.name) if isinstance(end.start, Local) else None
        if found is None:
            return []
        members = self.program.template(found.template).members
        return [self.resolve(Path(Named(member.id), end.steps), scope, origin) for member in members]

    def end_of(self, store, side, origin):
        """The endpoint `side` of a stored number, declared on its first use. One declared once the
        plan is made (a path that only a run resolves, through a where or a keyed read) is made at
        once, and its request, which nothing configured, is the formula zero, which a read evaluates
        and which needs no starting value."""
        if (store, side) in self.ends:
            return self.ends[(store, side)]
        value, scope = self._stores[store]
        flows = tuple(self._incident.get((store, side), ()))
        setting = getattr(value, side)
        if setting is None and not flows and not self.dynamic_ends:
            # The check refuses a side that no flow of the template meets (`check.Resolver.met`); a
            # flow that meets one member of a template meets no other.
            raise Outside(f'{origin}: {store}.{side}: no flow meets it, and it has no settings')
        found = self.values.get(store)
        if found is None or found.kind != STATE or found.boolean:
            raise InternalFault(f'{value.origin}: {side} of a value that is no stored number')
        first = len(self._declared)
        self._declare_end(store, value, scope, side, setting or p.Endpoint(), flows, late=self._planned)
        if self._planned:
            makers = self._declared[first:]
            del self._declared[first:]
            for make in makers:
                make()
        return self.ends[(store, side)]

    def _declare_end(self, store, value, scope, side, setting, flows, late=False):
        owner = self.owner_of(scope)
        # With no flow yet, the unit of the store per hour.
        unit = self.connections[flows[0]].unit if flows else f'{getattr(value.type, "unit", "") or "1"}/h'
        origin = setting.origin or value.origin
        names = {}
        for which in ('request', 'capacity'):
            expression = getattr(setting, which)
            if expression is None and which == 'capacity':
                continue
            key = Key(owner, (value.name, side, which))
            kind = FORMULA if isinstance(expression, Formula) or (late and expression is None) else CAPTURE
            names[which] = name_of(key)
            self._add(Value(name_of(key), key, kind, None, unit))

            def make(expression=expression, key=key, kind=kind):
                shape, binding = None, ()
                if expression is None:
                    node = nodes.const(0)  # a request left out is zero
                else:
                    written = expression.expr if isinstance(expression, Formula) else expression
                    node, binding = self._bound(written, scope, origin)
                    shape = written.node if binding is not None else None
                self.values[name_of(key)] = Value(
                    name_of(key), key, kind, node, unit, shape=shape, binding=binding or ()
                )

            self._declared.append(make)
        rate = Key(owner, (value.name, side, 'actual_rate'))
        self.shared.add(name_of(rate))
        if self.dynamic_ends:
            # The flows present at the endpoint change in a run: its actual rate is their sum then.
            spelling = f'{store}.{side}.actual_rate'
            self._collect(
                Collection(
                    name_of(rate),
                    'sum',
                    spelling,
                    spelling,
                    source=('flows', store, side),
                    steps=('actual_rate',),
                ),
                unit,
                key=rate,
            )
        else:
            total = None
            for flow in flows:
                part = nodes.ref(f'{flow}.actual_rate')
                total = part if total is None else nodes.binary('add', total, part)
            total = total if total is not None else nodes.const(0.0)
            self._add(Value(name_of(rate), rate, FORMULA, total, unit))
        self.ends[(store, side)] = End(
            store, side, names['request'], names.get('capacity'), name_of(rate), flows, origin
        )
        self._names_change(LATE, (store, side))
        if isinstance(setting.allocation, p.Priority):
            self._declared.append(lambda: self._ranking(store, side, setting.allocation, scope, origin))

    def _ranking(self, store, side, allocation, scope, origin):
        """The items of a `priority(...)`, which name connections: ('one', connection) or ('keyed',
        ((key, connection), ...)), where a key is the engine name of a value or a creation number."""
        points = ((path, self.resolve(path, scope, origin)) for path in allocation.items)
        self.rankings[store, side] = self.priority(store, side, points, origin)
        self._names_change(RANKED, (store, side))

    def priority(self, store, side, points, origin):
        """Rank concrete directed connections, including a stage's keyed occurrence selections."""
        items = []
        for path, point in points:
            if point[0] == 'flow':
                items.append(('one', point[1]))
            elif point[0] == 'many' and all(each[0] == 'flow' for each in point[1].points):
                entries = point[1]
                items.append(('keyed', tuple(zip(entries.keys, (each[1] for each in entries.points)))))
            else:
                raise InternalFault(
                    f'{origin}: priority({quoted(path)}) names no flow, and the check passed it'
                )
        mine = set(self.ends[(store, side)].flows)
        mine.update(self.end_flows.get((store, side), ()))
        for item in items:
            named = [item[1]] if item[0] == 'one' else [flow for _, flow in item[1]]
            for flow in named:
                if flow not in mine:
                    whole = self._parts[flow][0] in (ROUTE, LEGS)
                    self.fail(
                        SimulationError(
                            f'{origin}: priority(...) at {store}.{side} names {flow}, which is not a flow of '
                            f'that endpoint{"; name its leg of that direction" if whole else ""}',
                            kind='priority_flow',
                        )
                    )
        return tuple(items)

    # ---- definitions that commits give ----------------------------------------------------------

    @property
    def version(self):
        """The version of the definitions read by the run and recorder."""
        return self._version

    def original(self, name):
        """A value as the program declares it, before any commit gave it a new definition."""
        found = self.defined.get(name)
        return found[0][1] if found else self.values[name]

    def definitions_of(self, trace):
        """The definitions of each changed name as ((time, trace index), Value) pairs.
        Its declaration precedes all writes at its start. The index identifies the writer
        even when two commits at one time surround a captured evaluation."""
        found = {}
        for index, entry in enumerate(trace):
            if entry.kind not in ('commit', 'fire') or not (defines := entry.detail('defines')):
                continue
            scope = self._scope_of(entry)
            for name, origin in defines:
                statement = self._statements[origin]
                node = (
                    self.node(statement.value.expr, scope, origin)
                    if isinstance(statement.value, Formula)
                    else None
                )
                if name not in found:
                    found[name] = _DefinitionHistory(self.start_of(name), self.original(name))
                found[name].write(float(entry.t), node, index)
        return found

    def _scope_of(self, entry):
        """The scope in which the statements of a commit or of a firing of a trace ran: the
        occurrence's, the trigger's, or the setup's (None)."""
        if entry.kind == 'fire':
            return next(
                trigger.scope
                for trigger in self.triggers
                if trigger.origin == entry.part and trigger.member == entry.owner
            )
        return self.frames[entry.owner] if entry.owner else None

    def start_of(self, name):
        """The time from which a value exists: 0, or the start of the occurrence that owns it."""
        owner = self.occurrence_of(name)
        return 0.0 if owner is None else float(self.values[f'{owner}.started'].node.value)

    def reads_ever(self, name):
        """The names that a value reads under any definition that it had in the run."""
        found = set(self.reads(name))
        for _, value in self.defined.get(name, ()):
            if value.node is not None:
                found |= set(nodes.names(value.node)) - {'t'}
        return found

    # ---- events -------------------------------------------------------------------------------

    def _declare_solver(self, solver, scope):
        """A declared solver of one member (`Declared`). Its own unknowns are values of kind RESULT
        under the solver's name (`clinic.staffing.care`): each with its domain, its preferred value
        (`node`, zero when it has none) and its scale. Its inputs and unknowns are the bare names of
        its scope (a `Frame` with the solver's id), so its expressions read the values that the
        inputs name. What `solve_for` names, its relations and its objectives are found once every
        value of the program is known: a flow's rate or served fraction, or a stored number, which
        becomes a value of kind RESULT whose initializer is its reference in every solve."""
        template, row, member = scope
        sid = f'{member.id}.{solver.name}'
        frame = Frame(sid, {}, Scope(template, solver=solver))
        inner = (template, row, member, frame)
        own = []
        for unknown in solver.unknowns:
            key = Key(member.id, (solver.name, unknown.name))
            name = name_of(key)
            frame.names[unknown.name] = ('value', name)
            unit = unknown.type.unit if isinstance(unknown.type, p.Number) else ''
            self._add(Value(name, key, RESULT, None, unit))
            self.results[name] = sid
            own.append((name, unknown))

        def make():
            for binding in solver.inputs:
                frame.names[binding.name] = self.resolve(
                    binding.source, scope, binding.origin or solver.origin
                )
            values = []
            for name, unknown in own:
                origin = unknown.origin or solver.origin
                parts = [
                    self.node(part, inner, origin) if part is not None else None
                    for part in (unknown.init, unknown.lower, unknown.upper, unknown.scale)
                ]
                self.values[name] = replace(
                    self.values[name],
                    node=parts[0] or nodes.const(0.0),
                    lower=parts[1],
                    upper=parts[2],
                    scale=parts[3],
                )
                values.append(name)
            flows = []
            for entry in solver.solve_for:
                point = self.resolve(entry, inner, solver.origin)
                points = point[1].points if point[0] == 'many' else (point,)
                for each in points:
                    found = self.values.get(each[1]) if each[0] == 'value' else None
                    taken = self.results.get(each[1]) or self.solved_flows.get(each[1].rsplit('.', 1)[0])
                    if found is not None and taken is not None and taken != sid:
                        self.fail(
                            SimulationError(
                                f'{solver.origin}: {each[1]} has two writers: {taken} and {sid}',
                                kind='two_writers',
                            )
                        )
                    elif taken == sid:
                        continue  # named again, by an input: the solver is its one writer
                    elif found is not None and found.kind == RATE:
                        flow = each[1].rsplit('.', 1)[0]
                        # RATE is the independent coordinate of a flow. Its optional expression is
                        # the local sharing of a boundary pipe; the solver now supplies its rate.
                        if found.node is not None:
                            self.values[each[1]] = replace(found, node=None)
                        self.solved_flows[flow] = sid
                        flows.append(flow)
                    elif found is not None and found.kind == STATE and not found.boolean:
                        # The stored number is the solver's result; its initializer is its reference.
                        self.values[each[1]] = replace(found, kind=RESULT)
                        self.results[each[1]] = sid
                        values.append(each[1])
                    else:
                        raise InternalFault(
                            f'{solver.origin}: a solver cannot determine {quoted(entry)}, and the check passed it'
                        )
            constraints = tuple(
                (
                    constraint.origin or solver.origin,
                    self.node(constraint.test, inner, constraint.origin or solver.origin),
                )
                for constraint in solver.constraints
            )
            objectives = tuple(
                (
                    objective.sense,
                    self.node(objective.expr, inner, objective.origin or solver.origin),
                    objective.origin or f'{solver.origin}.objective[{k}]',
                )
                for k, objective in enumerate(solver.objective)
            )
            self.solvers[sid] = Declared(
                sid,
                solver.origin or sid,
                member.id,
                tuple(dict.fromkeys(flows)),
                tuple(dict.fromkeys(values)),
                constraints,
                objectives,
            )

        self._declared.append(make)

    def _trigger(self, scope, event, index):
        """A trigger of an event of one receiver (`Trigger`). Its captures are named under the
        trigger's key; each firing sets them."""
        template, row, member = scope
        trigger = event.triggers[index]
        key = f'{member.id}.{event.name}.when[{index}]'
        frame = Frame(key, {}, Scope(template, trigger=trigger))
        inner = (template, row, member, frame)
        captures = []
        for capture in trigger.captures:
            # A capture is held by the run, which sets it at each firing: it is no value of the plan.
            name = f'{key}.{capture.name}'
            frame.names[capture.name] = ('value', name)
            captures.append((name, self.node(capture.init, inner, capture.origin or trigger.origin)))
        reset = None
        if trigger.reset is not None:
            reset = (trigger.reset.kind, self.node(trigger.reset.expr, inner, trigger.origin))
        test = self.node(trigger.test, inner, trigger.origin)
        return Trigger(
            key, trigger.origin, member.id, event.name, test, tuple(captures), reset, trigger.body, inner
        )

    def _flow_settings(self, name):
        """The engine names of the requests and capacities of a flow (or of its legs), in order."""
        found = []
        for which in ('request', 'capacity'):
            for each in (f'{name}.{which}', *(f'{leg}.{which}' for leg in self._legs_of(name))):
                if each in self.values and each not in found:
                    found.append(each)
        return found

    def _legs_of(self, name):
        flow = self.flows.get(name)
        if flow is None or flow.kind != LEGS:
            return ()
        return tuple(leg.name for leg in flow.legs)

    # ---- expressions ----------------------------------------------------------------------------

    def node(self, expression, scope, origin, item=None):
        """The node of an expression of a scope, with engine names; `item` is the point of the member
        that the test of a `where` is about (`('member', id)`)."""
        return self._bound(expression, scope, origin, item)[0]

    # ---- the statements and the steps, bound once -------------------------------------------------

    def bound(self, expression, scope, origin):
        """The node of an expression of a statement or a step in a scope (`node`), which the plan bound
        once: the setup's and the triggers' when it was made, an occurrence's when it was declared
        (`_bind`). So no read in a run names a value of the plan: a run's plan is what its program, its
        configuration and its occurrences make (docs/design/decisions.md, change 39)."""
        return self._late(self._nodes, expression, scope, origin, self.node)

    def resolved(self, path, scope, origin):
        """What a path of a statement in a scope names (`resolve`), found once, as `bound`."""
        return self._late(self._points, path, scope, origin, self.resolve)

    def _late(self, found, part, scope, origin, make):
        """What `_once` gives, for a read of a run: one that names a value is an error of the engine. A
        part whose binding raised (`_early`) raises the same now."""
        size = self.size()
        made = self._once(found, part, scope, origin, make)
        if isinstance(made, _Refused):
            raise made.problem
        if self.size() != size:
            what = quoted(part) if isinstance(part, Path) else 'an expression'
            raise InternalFault(
                f'{origin}: {what} names a value that the plan did not bind when it was made or when its '
                'occurrence was declared'
            )
        return made

    @staticmethod
    def _once(found, part, scope, origin, make):
        key = (id(part), Plan.owner_of(scope))
        made = found.get(key)
        if made is None:
            # The part is kept with what it gives, so that its id names it while the plan lasts.
            made = found[key] = (make(part, scope, origin), part)
        return made[0]

    def _node_once(self, expression, scope, origin):
        return self._early(self._nodes, expression, scope, origin, self.node)

    def _point_once(self, path, scope, origin):
        return self._early(self._points, path, scope, origin, self.resolve)

    def _early(self, found, part, scope, origin, make):
        """`_once` as the plan binds a statement or a step (`_bind`): what the part gives, or else what
        finding it raised (an error of the setup too, `fail`), kept for the run to raise where it
        first reads the part (`_late`). So the plan refuses a part of a statement when the run first
        reads it, as it did when it bound each part there: a part that the run never reads stops no
        run (`failures.KINDS`, 'outside')."""
        key = (id(part), Plan.owner_of(scope))
        made = found.get(key)
        if made is None:
            self._busy.add('binding')
            try:
                value = make(part, scope, origin)
            except Exception as problem:  # the run raises it at its first read of the part (`_late`)
                if isinstance(problem, InternalFault):  # a fault of the engine leaves now
                    raise
                value = _Refused(problem)
            finally:
                self._busy.discard('binding')
            made = found[key] = (value, part)
        return made[0]

    def _bind(self, statements, scope):
        """Bind each expression and path of statements in a scope, in the order in which a stage reads
        them (`moment.py`): the target of an assignment, then its value; the amount of a move, then its
        ends; the event of a start, then its arguments; the test of an `if`, then its bodies; the guards
        of a switch, its selector, then its bodies."""
        for statement, _ in self.paths.statements.of(statements):
            origin = statement.origin
            if isinstance(statement, p.Switch):
                # Bind guards first with their own origins, unlike the source-order read inventory.
                for case in statement.cases:
                    if case.guard is not None:
                        self._node_once(case.guard, scope, case.origin)
                self._node_once(statement.selector, scope, origin)
                continue
            if isinstance(statement, p.Assign):
                self._bind_point(statement.target, scope, origin)
                if isinstance(statement.value, p.Priority):
                    for item in statement.value.items:
                        self._bind_point(item, scope, origin)
            elif isinstance(statement, p.Start):
                self._point_once(statement.event, scope, origin)
            for expression in statement_expressions(statement):
                self._node_once(expression, scope, origin)
            if isinstance(statement, p.Move):
                self._bind_point(statement.source, scope, origin)
                self._bind_point(statement.destination, scope, origin)

    def _bind_point(self, path, scope, origin):
        """Bind a path that a statement writes or names (`moment.Moment.statement_point`): through a
        keyed read of a collection whose members change in a run, its source and its key, from whose
        member the run steps; else the path."""
        if isinstance(path.start, Lookup):
            source = self._point_once(path.start.source, scope, origin)
            if isinstance(source, _Refused):
                return  # the run stops at its source (`moment.Moment.statement_point`)
            if source[0] == 'dynamic' and not source[2]:
                self._node_once(path.start.key, scope, origin)
                return
        self._point_once(path, scope, origin)

    def _bind_steps(self, event, scope):
        """Bind the steps of an occurrence of an event: the delay, the guard and the statements of each
        stage, and the test of each gate."""
        for step in event.steps:
            if isinstance(step, p.Until):
                self._node_once(step.test, scope, step.origin)
                continue
            self._node_once(step.delay, scope, step.origin)
            if step.guard is not None:
                self._node_once(step.guard, scope, step.origin)
            self._bind(step.body, scope)

    def _bound(self, expression, scope, origin, item=None, answered=()):
        """The node of an expression with engine names, and the engine name of each of its names
        (None when it reads an entity, whose name becomes a text). The names `answered` have no read
        and stay as they are (`_ends`)."""
        if not isinstance(expression, Expr):
            raise InternalFault(f'{origin}: an initializer of kind {type(expression).__name__} for a value')
        names = {name: nodes.ref(name) for name in answered}
        binding = {}
        for name, read in expression.reads:
            try:
                node = self._reading(read, scope, origin, item)
            except MissingMember as missing:
                # A missing owner invalidates this read (including a nested collection),
                # but a branch not taken never asks for its value.
                node = nodes.ref(missing.value)
            names[name] = node
            if binding is not None and not isinstance(read, EnumValue):
                if isinstance(node, nodes.Ref):
                    binding[name] = node.name
                else:
                    binding = None
        node = _renamed(expression.node, names)
        return node, (None if binding is None else tuple(sorted(binding.items())))

    def _reading(self, read, scope, origin, item):
        """The node that replaces one read in a bound expression."""
        if isinstance(read, Time):
            return nodes.ref('t')
        if isinstance(read, Path):
            point = self.resolve(read, scope, origin, item)
            if point[0] == 'value':
                return nodes.ref(point[1])
            if point[0] in ('member', 'occurrence'):
                return nodes.const(point[1])
            raise InternalFault(f'{origin}: {quoted(read)} gives no value, and the check passed it')
        if isinstance(read, Reduce):
            return nodes.ref(self._reduction(read, scope, origin, item))
        if isinstance(read, Draw):
            return nodes.ref(self._draw(read, scope, origin))
        if isinstance(read, Elapsed):
            changed = self._changed(read, scope, origin, item)
            return nodes.binary('sub', nodes.ref('t'), nodes.ref(changed))
        if isinstance(read, EnumValue):
            return nodes.const(read.member)
        if isinstance(read, Since):
            point = self.resolve(read.event, scope, origin, item)
            if point[0] != 'event':
                raise InternalFault(f'{origin}: {quoted(read)} of what is no event, and the check passed it')
            found = self._dynamic(read, 'latest', ('occurrences', point[1], point[2]), (), scope, item)
            return nodes.binary('sub', nodes.ref('t'), nodes.ref(found))
        raise InternalFault(f'{origin}: the read {quoted(read)}, which the check passed')

    # ---- paths ------------------------------------------------------------------------------------

    def resolve(self, path, scope, origin, item=None):
        """What a path names, for a member's (`scope` = (template, row, member)) or the root's
        expression: `('value', engine name)`, `('member', id)`, `('flow', engine name)` of a flow or
        a connection, or `('many', Entries)`. What its start and each of its steps name is the
        check's (`check.resolved`): the plan follows it on the members."""
        chain = self.paths.of(path, self._checked(scope, item)).chain
        if isinstance(path.start, Lookup):
            return self._keyed(path, scope, origin, item, chain)
        if chain[-1] is None:
            raise InternalFault(f'{origin}: {quoted(path)} names nothing, and the check passed it')
        point = self._start(path.start, chain[0], scope, origin, item)
        for step, found in zip(path.steps, chain[1:], strict=True):
            point = self._step(point, step, found, origin)
        return point

    def steps(self, point, steps, origin):
        """The point that steps from a member of a collection name (`_step`), each step as the check
        names it from what that member is (`_found_of`)."""
        found = self._found_of(point)
        for step in steps:
            found = self.paths.step(found, step)
            if found is None:
                raise InternalFault(f'{origin}: the step {step} of {point} names nothing')
            point = self._step(point, step, found, origin)
        return point

    def _checked(self, scope, item=None):
        """The scope of the check (`check.Scope`) of an expression of a scope of the plan, with what
        the member of a where (`item`, a point) is."""
        if scope is None:
            checked = Scope()
        elif len(scope) > 3:
            checked = scope[3].scope
        else:
            checked = Scope(scope[0])
        return checked if item is None else replace(checked, item=self._found_of(item))

    def _found_of(self, point):
        """What a member of a collection is, as the check names it (`check.Found`): a member of its
        template, an occurrence of its event, or a flow of an endpoint."""
        if point[0] == 'member':
            return Found('member', self.program.member(point[1])[0])
        if point[0] == 'occurrence':
            checked = self.frames[point[1]][3].scope
            return Found('occurrence', checked.event, checked.template)
        if point[0] == 'flow':
            return Found('flow')
        raise InternalFault(f'{point}: no member of a collection')

    def _start(self, start, found, scope, origin, item):
        """The point of the start of a path, which names `found` (`check.Found`)."""
        if isinstance(start, This):
            return ('member', scope[2].id)
        if isinstance(start, Root):
            return ('root',)
        if isinstance(start, Named):
            return ('member', start.id)
        if isinstance(start, Item):
            return item
        if isinstance(start, Instances):
            ids = [member.id for member in found.part.members]
            points = tuple(('member', id) for id in ids)
            return (
                'many',
                Entries(found.part.name, points, (None,) * len(ids), tuple(range(len(ids))), True),
            )
        if isinstance(start, Literal):
            return ('many', self._literal(start, scope, origin, item))
        if isinstance(start, Where):
            source = self.resolve(start.source, scope, origin, item)
            if source[0] == 'dynamic':
                return self._dynamic_where(source, start, scope, origin)
            if source[0] != 'many':
                raise Outside(f'{origin}: {quoted(start.source)} is no collection')
            return ('many', self._where(source[1], start.test, scope, origin))
        if isinstance(start, By):
            source = self.resolve(start.source, scope, origin, item)
            if source[0] == 'dynamic' and not source[2]:
                return (*source[:4], start.key)
            if source[0] != 'many':
                raise Outside(f'{origin}: {quoted(start.source)} is no collection')
            entries, key = source[1], self.paths.step(replace(found, many=False), start.key)
            # A projection preserves the previous keys and their tie order. A new key
            # belongs to the member at this point, which may be reached through a link.
            indexed = zip(entries.points, entries.tests)
            if not entries.whole:
                indexed = sorted(indexed, key=lambda entry: self.creation_number(entry[0]))
            points, tests, keys = [], [], []
            for point, test in indexed:
                keyed = self._step(point, start.key, key, origin)
                if keyed[0] != 'value':
                    raise Outside(f'{origin}: `by({start.key})`, which names no value')
                points.append(point)
                tests.append(test)
                keys.append(keyed[1])
            return ('many', Entries(entries.template, tuple(points), tuple(tests), tuple(keys)))
        if isinstance(start, Local):
            return self._bare(scope[3].names[start.name], scope, origin)
        raise InternalFault(f'{origin}: the start of a path {type(start).__name__}, which the check passed')

    def _bare(self, point, scope, origin):
        """The point that a bare name of a scope stands for: what it names, or, for a named
        collection, the collection that its init names in that scope (`_named`)."""
        return self._named(point[1], scope, origin) if point[0] == p.COLLECTION else point

    def _named(self, init, scope, origin):
        """A named collection (`tanks = Tank.instances`, of the root, of a member or of an event) is
        the collection that its init names, resolved in the scope that declares it, once: every read
        over it is the read over the collection written in its place (re-audit 15). A collection
        named from another (`c2 = c1.where(...)`, a node's `kids` from its child's) resolves on an
        explicit stack, so a chain of them is no limit: a resolution that needs one not resolved yet
        stops (`_Unnamed`), that one resolves first, and it starts again."""
        key = (id(init), self.owner_of(scope))
        found = self._collection_points.get(key)
        if found is not None:
            return found
        if 'naming' in self._busy:
            raise _Unnamed(key, init, scope, origin)
        stack = [(key, init, scope, origin)]
        self._busy.add('naming')
        try:
            while stack:
                top = stack[-1]
                try:
                    point = self.resolve(top[1], top[2], top[3])
                except _Unnamed as needed:
                    if any(needed.key == each[0] for each in stack):
                        raise Outside(f'{needed.origin}: a collection that names itself (a cycle)') from None
                    stack.append((needed.key, needed.init, needed.scope, needed.origin))
                    continue
                self._collection_points[top[0]] = point
                stack.pop()
        finally:
            self._busy.discard('naming')
        return self._collection_points[key]

    def _step(self, point, name, found, origin):
        """The point that a step from a point names: what the check names (`found`, a `check.Found`)
        on the point's member."""
        kind, named = point[0], found.kind
        if kind == 'root':
            if found.part.kind == p.COLLECTION:
                return self._named(found.part.init, None, origin)
            return ('value', name)
        if kind == 'member' and named == 'value':
            part = found.part
            if part.kind in (p.LINK, p.COLLECTION):
                template, row = self.program.member(point[1])
                member = template.members[row]
                if part.kind == p.COLLECTION:
                    return self._named(member.value(name) or part.init, (template, row, member), origin)
                target = self.program.template(part.type.template)
                return ('member', target.members[member.link(name)].id)
            return ('value', f'{point[1]}.{name}')
        if kind == 'member' and named in ('flow', 'event', 'solver'):
            return ('flow', f'{point[1]}.{name}') if named == 'flow' else (named, point[1], name)
        if kind == 'solver' and named == 'unknown':
            return ('value', f'{point[1]}.{point[2]}.{name}')
        if kind == 'event' and named == 'occurrence':
            return ('dynamic', ('occurrences', point[1], point[2]), (), None, None)
        if kind == 'dynamic':
            return ('dynamic', point[1], point[2] + (name,), *point[3:])
        if kind == 'occurrence' and named == 'property':
            return ('value', f'{point[1]}.{name}')  # a built-in field
        if kind == 'occurrence':
            return self._bare(self.frames[point[1]][3].names[name], self.frames[point[1]], origin)
        if kind == 'flow':
            return self._flow_step(point[1], name, found, origin)
        if kind == 'many':
            entries = point[1]
            points = tuple(self._step(each, name, found, origin) for each in entries.points)
            return ('many', replace(entries, points=points, whole=False))
        if kind == 'value' and named == 'endpoint':
            self.end_of(point[1], name, origin)
            return ('end', point[1], name)
        if kind == 'value' and named == 'property':
            return ('value', self._described(point[1], name))  # its mean or its standard deviation
        if kind == 'end' and named == 'flow':
            end = self.ends[(point[1], point[2])]
            if self.dynamic_ends:
                return ('dynamic', ('flows', point[1], point[2]), (), None, None)
            points = tuple(('flow', flow) for flow in end.flows)
            keys = tuple(self.number(flow) for flow in end.flows)
            return ('many', Entries(None, points, (None,) * len(points), keys))
        if kind == 'end' and name == 'allocation':
            return ('allocation', point[1], point[2])
        if kind == 'end':
            end = self.ends[(point[1], point[2])]
            value = {'request': end.request, 'capacity': end.capacity, 'actual_rate': end.actual_rate}[name]
            if value is None:
                raise Outside(f'{origin}: {point[1]}.{point[2]}.capacity, a capacity left out, has no value')
            return ('value', value)
        raise InternalFault(f'{origin}: the step {name} of a {kind} names a {named}, and the check passed it')

    def _flow_step(self, name, step, found, origin):
        """The point that a step from a flow or a connection names (`found`, the check's): a leg of a
        route or of a flow with legs, a value of it, or the store at one of its ends (`.source`,
        `.sink`)."""
        what, made = self._parts[name]
        if found.kind in ('leg', 'flow'):
            return ('flow', f'{name}.{step}')
        if step == 'served_fraction':
            return ('value', f'{name}.served_fraction')
        if step in ('source', 'sink'):
            return ('value', made.source if step == 'source' else made.sink)
        if step == 'capacity' and what in (FORWARD, BACKWARD):
            # A flow of an endpoint can be a leg of a route, whose capacity is the route's.
            raise Outside(
                f'{origin}: {name}.capacity: a leg of a route has no capacity of its own: read the route'
            )
        if step == 'capacity':
            if made.capacity is None:
                raise Outside(f'{origin}: {name}.capacity, a capacity left out, has no value')
            return ('value', made.capacity)
        return ('value', f'{name}.{step}')

    def _many(self, path, scope, origin, item):
        point = self.resolve(path, scope, origin, item)
        if point[0] != 'many':
            raise Outside(f'{origin}: {quoted(path)} is no collection')
        return point[1]

    def _literal(self, literal, scope, origin, item):
        """`<a, b>`: the members that the paths name, in their order of creation, each once. One that
        names a member twice is an error of the setup (`fail`, kind `member_twice`)."""
        found, template = {}, None
        for path in literal.items:
            point = self.resolve(path, scope, origin, item)
            if point[0] != 'member':
                raise Outside(f'{origin}: {quoted(path)} in a literal is no member')
            owner, row = self.program.member(point[1])
            template = owner.name
            if point[1] in found:
                self.fail(
                    SimulationError(
                        f'{origin}: the literal {quoted(Path(literal))} names {point[1]} twice',
                        kind='member_twice',
                    )
                )
            found[point[1]] = row
        ids = sorted(found, key=found.get)
        return Entries(
            template, tuple(('member', id) for id in ids), (None,) * len(ids), tuple(found[id] for id in ids)
        )

    def _where(self, entries, test, scope, origin):
        """The entries that a where test keeps: its constant parts folded, the rest per entry. Over
        flows, the comparisons of their ends are answered for each flow (`_ends`)."""
        reverse = self._reverse(entries, test, scope)
        if reverse is not None:
            return reverse
        points, tests, keys, ends, answered = [], [], [], None, {}
        for point, before, key in zip(entries.points, entries.tests, entries.keys):
            if point[0] == 'value':
                raise Outside(
                    f'{origin}: a where over values, which the language leaves out: a collection holds '
                    'entities, flows or occurrences; put the value on a member and reduce the field'
                )
            if point[0] == 'flow':
                if ends is None:
                    ends = self._ends(test, scope, origin)
                if point not in answered:
                    answered[point] = ends.bind(self, point)
                node = answered[point]
            elif point[0] == 'member':
                node = self.node(test, scope, origin, item=point)
            else:
                raise InternalFault(
                    f'{origin}: a where over a collection of {point[0]}s, which the check passed'
                )
            if not nodes.names(node):
                if not evaluate(node, {}, self.units):
                    continue
                node = None
            if before is not None and node is None:
                node = before
            elif before is not None:
                # A where of a where keeps both tests, in order: one flat conjunction, so a chain of
                # narrowings (`c2 = c1.where(...)`) makes no deeper node (re-audit 15).
                terms = (
                    [*before.values] if isinstance(before, nodes.BoolOp) and before.op == 'and' else [before]
                )
                if node not in terms:
                    terms.append(node)
                node = nodes.boolean('and', terms)
            points.append(point)
            tests.append(node)
            keys.append(key)
        return Entries(entries.template, tuple(points), tuple(tests), tuple(keys))

    def _reverse(self, entries, test, scope):
        """The entries of `T.instances.where(link == this)` from the reverse index of the link, or
        None for any other test."""
        node = test.node
        if scope is None or not isinstance(node, nodes.Compare) or list(node.ops) != ['eq']:
            return None
        if not all(isinstance(part, nodes.Ref) for part in node.operands):
            return None
        reads = [test.read(part.name) for part in node.operands]
        this = [read for read in reads if read == Path(This())]
        linked = [read for read in reads if isinstance(read, Path) and isinstance(read.start, Item)]
        if len(this) != 1 or len(linked) != 1 or len(linked[0].steps) != 1:
            return None
        if not entries.whole:
            return None
        pool, field = self.pools[entries.template], linked[0].steps[0]
        if field not in pool.links or pool.links[field][0] != scope[0].name:
            return None
        rows = pool.back(field).of(scope[1]).tolist()
        return Entries(
            entries.template,
            tuple(entries.points[row] for row in rows),
            (None,) * len(rows),
            tuple(entries.keys[row] for row in rows),
        )

    def _dynamic_where(self, source, start, scope, origin):
        """Bind the enclosing operands now and the fields of each new member on demand."""
        if source[2]:
            raise Outside(f'{origin}: a where needs a collection of members')
        if source[1][0] == 'flows':
            test = self._ends(start.test, scope, origin)
        else:
            test = MemberFilter(lambda plan, point: plan.node(start.test, scope, origin, item=point))
        return (*source[:3], replace(test, before=source[3]), source[4])

    def _ends(self, test, scope, origin):
        """The test of a where over flows (`collections.MemberFilter`): each comparison of an end of the
        member (`item.source`, `item.sink`) by `==` or `!=` with a stored number of the scope, or
        with the member's other end, is an atom that each flow answers by identity; the rest of the
        test is bound as any expression of the scope. An end read in any other way is refused."""
        atoms = []

        def end(part):
            read = test.read(part.name) if isinstance(part, nodes.Ref) else None
            return isinstance(read, Path) and isinstance(read.start, Item)

        def side(part):
            read = test.read(part.name)
            if end(part):
                if read.steps not in (('source',), ('sink',)):
                    raise InternalFault(
                        f'{origin}: {quoted(read)} in a where over flows, which the check passed'
                    )
                return ('end', read.steps[0])
            point = self.resolve(read, scope, origin) if isinstance(read, Path) else None
            found = self.values.get(point[1]) if point is not None and point[0] == 'value' else None
            if found is None or found.kind != STATE or found.boolean:
                raise InternalFault(
                    f'{origin}: {quoted(read)} beside an end of a flow, which the check passed'
                )
            return ('store', point[1])

        def folded(node):
            if isinstance(node, nodes.Compare) and any(end(part) for part in node.operands):
                if list(node.ops) not in (['eq'], ['ne']) or not all(
                    isinstance(part, nodes.Ref) for part in node.operands
                ):
                    raise InternalFault(
                        f'{origin}: {nodes.notation(node)} of an end of a flow, which the check passed'
                    )
                atoms.append((node.ops[0], *(side(part) for part in node.operands)))
                return nodes.ref(f'?{len(atoms) - 1}')
            if isinstance(node, nodes.Ref):
                if end(node):
                    raise InternalFault(
                        f'{origin}: an end of a flow alone in a where, which the check passed'
                    )
                return node
            if isinstance(node, nodes.Const):
                return node
            if isinstance(node, nodes.Unary):
                return nodes.unary(node.op, folded(node.operand))
            if isinstance(node, nodes.Binary):
                return nodes.binary(node.op, folded(node.left), folded(node.right))
            if isinstance(node, nodes.Compare):
                return nodes.compare(node.ops, [folded(part) for part in node.operands])
            if isinstance(node, nodes.BoolOp):
                return nodes.boolean(node.op, [folded(part) for part in node.values])
            if isinstance(node, nodes.IfElse):
                return nodes.if_else(*(folded(part) for part in (node.test, node.body, node.orelse)))
            return nodes.call(node.function, [folded(part) for part in node.args])

        node = folded(test.node)
        left = nodes.names(node)
        rest = Expr(node, tuple((name, read) for name, read in test.reads if name in left))
        answered = [f'?{k}' for k in range(len(atoms))]
        bound = self._bound(rest, scope, origin, answered=answered)[0]
        outer = {name: nodes.ref(name) for name in nodes.names(bound) if name not in answered}

        def bind(plan, point):
            if not atoms:
                return bound
            connection = plan.connections[point[1]]
            ends = {
                'source': connection.source if connection.source is not None else ('SOURCE',),
                'sink': connection.sink if connection.sink is not None else ('SINK',),
            }
            names = dict(outer)
            for k, (op, *sides) in enumerate(atoms):
                a, b = (ends[field] if kind == 'end' else field for kind, field in sides)
                names[f'?{k}'] = nodes.const((a == b) == (op == 'eq'))
            return _renamed(bound, names)

        return MemberFilter(bind)

    def member_test(self, keep, point):
        """The test of a where over members that change in a run (`collections.MemberFilter`), bound
        to one member that this plan holds: bound once, and kept with the where, so that its id names
        it while the plan lasts."""
        key = (id(keep), point)
        found = self._member_tests.get(key)
        if found is None:
            found = self._member_tests[key] = (keep.bind(self, point), keep)
        return found[0]

    def _derived_name(self, read, scope, item):
        """The engine name of a reduction or a keyed read: its spelling, after the member that it
        reads through `this` and the member of a where that it reads through `item`."""
        owner = scope[2].id if scope is not None and _uses(read, This) else ''
        if scope is not None and len(scope) > 3 and _uses(read, Local):
            owner = scope[3].owner
        if item is not None and _uses(read, Item):
            owner = f'{owner}@{item[1]}'
        key = (owner, read)
        if key in self._derived:
            return key, self._derived[key]
        name = f'{owner}|{spelled(read)}'
        while name in self.values:
            name += "'"
        return key, name

    def _reduction(self, read, scope, origin, item):
        """The engine name of a reduction, which the plan holds in `reductions`."""
        key, name = self._derived_name(read, scope, item)
        if key in self._derived:
            return name
        point = self.resolve(read.source, scope, origin, item)
        if point[0] == 'dynamic':
            return self._dynamic(read, read.op, point[1], point[2], scope, item, *point[3:])
        entries = self._many(read.source, scope, origin, item)
        names = entries.names
        if names is None and (
            read.op != 'count' or any(point[0] not in ('member', 'flow') for point in entries.points)
        ):
            raise InternalFault(f'{origin}: {quoted(read)} of members or flows, which the check passed')
        if names is not None and not entries.points and read.op == 'count':
            names = None
        self._derived[key] = name
        reduction = Collection(name, read.op, spelled(read), quoted(read), tests=entries.tests, names=names)
        unit = self._unit_of(names[0]) if names and read.op in ('sum', 'min', 'max') else ''
        boolean = read.op in ('any', 'all')
        if self._fixed_tests(entries.tests):
            self._collect(reduction, unit, boolean)
        else:
            fallback = None
            if read.op in ('min', 'max'):
                # An extremum has no identity. Repeating a retained value preserves its answer.
                # If none qualifies, the lookup raises at the read, just like an empty extremum.
                selected = f'{name}|retained'
                retained = Collection(
                    selected,
                    'at',
                    f'{reduction.spelled}: {read.op} of an empty collection',
                    f'{reduction.quoted}: {read.op} of an empty collection',
                    tests=entries.tests,
                    keys=tuple(range(len(names))),
                    names=names,
                    key=nodes.const(len(names)),
                )
                self._collect(retained, unit)
                fallback = nodes.ref(selected)
            self._add(Value(name, None, FORMULA, reduction.formula(fallback), unit, boolean))
        return name

    def _keyed(self, path, scope, origin, item, chain):
        """Bind a fixed creation number to the member before following its path. A store,
        event, link or collection keeps its identity. Other keys select a value on each read."""
        key, name = self._derived_name(path, scope, item)
        if key in self._derived:
            return ('value', name)
        lookup = path.start
        by_time = isinstance(lookup.key.node, nodes.Ref) and isinstance(
            lookup.key.read(lookup.key.node.name), Time
        )
        # The members of a collection that reads no `this` are the same for every member that reads
        # it with its own key: they are found once, and shared (`_members_part`).
        shared = not any(_uses(lookup.source, kind) for kind in (This, Item, Local))
        found = self._shared.get((lookup.source, path.steps)) if shared else None
        if found is None:
            source = self.resolve(lookup.source, scope, origin, item)
            if source[0] == 'dynamic':
                if source[2]:
                    raise Outside(f'{origin}: {quoted(path)} needs a collection of members')
                timed = by_time and source[1][0] == 'occurrences' and source[4] is None
                selector = None if timed else self.node(lookup.key, scope, origin, item)
                dynamic = self._dynamic(
                    path, 'at', source[1], path.steps, scope, item, *source[3:], selector=selector
                )
                return ('value', dynamic)
            if source[0] != 'many':
                raise Outside(f'{origin}: {quoted(lookup.source)} is no collection')
            found = source[1], None
            if shared:
                self._shared[(lookup.source, path.steps)] = found
        entries, names = found
        x = self.node(lookup.key, scope, origin, item)
        point = self._natural_member(entries, x)
        if point is False:
            # An empty lookup has no dependencies and fails only when evaluated. Keep
            # its identity distinct from a successful binding to a member's property.
            missing = key, 'missing'
            if missing not in self._derived:
                self._collect(Collection(name, 'at', spelled(path), quoted(path), (), (), (), x), '')
                self._derived[missing] = name
            raise MissingMember(f'{quoted(path)} selects no member', self._derived[missing])
        if point is not None:
            for step, stepped in zip(path.steps, chain[1:], strict=True):
                point = self._step(point, step, stepped, origin)
            return point
        if names is None:
            points = entries.points
            for step, stepped in zip(path.steps, chain[1:], strict=True):
                points = tuple(self._step(each, step, stepped, origin) for each in points)
            if any(each[0] != 'value' for each in points):
                raise Outside(f'{origin}: {quoted(path)} needs a fixed member')
            names = tuple(each[1] for each in points)
            if shared:
                self._shared[(lookup.source, path.steps)] = entries, names
        self._derived[key] = name
        unit = self._unit_of(names[0]) if names else ''
        boolean = bool(names) and self.values[names[0]].boolean
        self._collect(
            Collection(
                name,
                'at',
                spelled(path),
                quoted(path),
                tests=entries.tests,
                keys=entries.keys,
                names=names,
                key=x,
                by_time=by_time,
            ),
            unit,
            boolean,
        )
        return ('value', name)

    def _dynamic(self, read, op, source, steps, scope, item, keep=None, by=None, selector=None):
        """The engine name of a read of a collection whose members change in a run; `keep` is the test
        of a where over its flows (`_ends`)."""
        key, name = self._derived_name(read, scope, item)
        if key in self._derived:
            return name
        self._derived[key] = name
        unit, boolean = self._projected_type(source, tuple(steps))
        if op in ('any', 'all', 'count', 'latest'):
            unit, boolean = '', op in ('any', 'all')
        self._collect(
            Collection(
                name,
                op,
                spelled(read),
                quoted(read),
                key=selector,
                source=source,
                steps=tuple(steps),
                keep=keep,
                by=by,
            ),
            unit,
            boolean,
        )
        return name

    def _collect(self, collection, unit, boolean=False, key=None):
        """Hold a read of a collection (`collections.Collection`) in `collections`, with its value."""
        self.collections[collection.name] = collection
        if collection.dynamic:
            kind = DYNAMIC
        elif collection.selects:
            kind = LOOKUP
        else:
            kind = REDUCE
        self._add(Value(collection.name, key, kind, None, unit, boolean))

    def _projected_type(self, source, steps):
        """Unit and boolean kind of a projected value, including before the first member arrives."""
        if not steps:
            return '', False
        field = steps[0]
        if source[0] == 'flows':
            if steps in (('request',), ('capacity',), ('actual_rate',)):
                return self._unit_of(self.ends[source[1:]].request), False
        elif len(steps) == 1:
            if field in ('done', 'active'):
                return '', True
            if field == 'started':
                return 'h', False
            event = self.events[(source[1], source[2])][3]
            part = next((part for part in (*event.params, *event.locals) if part.name == field), None)
            if isinstance(part, p.Value):
                return _type_of(part.type)
        return '', False

    def project(self, point, steps):
        """The engine name that the steps from a member of a dynamic collection name. A refusal that
        the steps meet (a capacity that a flow of an endpoint leaves out) names the member, whose read
        the run makes as it goes."""
        point = self.steps(point, steps, 'a member of a collection that changes in the run')
        if point[0] != 'value':
            raise InternalFault(f'{point}: a member of a collection read whole, and the check passed it')
        return point[1]

    def _unit_of(self, name):
        value = self.values.get(name)
        return value.unit if value is not None else ''

    def _source(self, source, scope, origin):
        """What a draw draws: a distribution written in place, or the engine name of a
        distribution-valued value."""
        if isinstance(source, Distribution):
            return source
        point = self.resolve(source, scope, origin)
        if point[0] != 'value' or point[1] not in self.distributions:
            raise InternalFault(f'{origin}: a draw of {quoted(source)}, which holds no distribution')
        return point[1]

    def _draw(self, read, scope, origin):
        """The engine name of a draw (`Drawn`), keyed by its owner and its site."""
        owner = self.owner_of(scope)
        name = f'{owner}|{read.site}'
        if name not in self.draws:
            self.draws[name] = Drawn(name, self._source(read.source, scope, origin), read.site, owner)
        return name

    def _stored(self, read, path, scope, origin, item):
        """The engine name of the stored value that `elapsed` reads: a value that a run holds (an
        input, a stored value, a link or a captured setting), of a member, of the root or of an
        occurrence."""
        point = self.resolve(path, scope, origin, item)
        found = self.values.get(point[1]) if point[0] == 'value' else None
        if found is None or found.kind not in STARTS:
            self.fail(
                SimulationError(
                    f'{origin}: {quoted(read)} reads a stored value, and {quoted(path)} is none',
                    kind='not_stored',
                )
            )
            return None
        return point[1]

    def _changed(self, read, scope, origin, item):
        """The engine name of the time at which the value that `elapsed` reads last changed at a
        commit (a value of kind CHANGED)."""
        stored = self._stored(read, read.value, scope, origin, item)
        if stored is None:
            return 't'  # the run fails at its start
        name = f'{stored}|changed'
        if name not in self.values:
            self._add(Value(name, None, CHANGED, None, ''))
            self.changed[name], self.changed_of[stored] = stored, name
        return name

    def _described(self, distribution, which):
        """The engine name of the mean or the standard deviation of a distribution-valued value (a
        value of kind DESCRIBED, recorded under its path: it reads no draw, and changes when a stage
        replaces the distribution)."""
        name = f'{distribution}.{which}'
        if name not in self.values:
            found = self.distributions[distribution]
            if found.family == 'categorical':
                raise InternalFault(f'{distribution}: the {which} of a categorical, which the check passed')
            owner, _, field = distribution.rpartition('.') if '.' in distribution else ('', '', distribution)
            self._add(Value(name, Key(owner, (field, which)), DESCRIBED, None, found.unit))
            self.described[name] = (distribution, which)
            self.described_of.setdefault(distribution, []).append(name)
        return name

    # ---- what a value reads --------------------------------------------------------------------------

    def reads(self, name):
        """The names that the value `name` reads, directly (a read of a collection: what it reads,
        `Collection.reads`, but of a keyed read of resolved entries what can change of what it reads,
        `lookup_reads`)."""
        collection = self.collections.get(name)
        if collection is not None and not collection.indexed:
            return collection.reads(self)
        if collection is not None:
            found = self.lookup_reads(name)
            return set(found.leaves | found.formulas | found.stepped) - {name}
        if name in self.changed:
            return {self.changed[name]}
        node = self.values[name].node
        return set() if node is None else set(nodes.names(node)) - {'t'}

    def members_ever(self, source, start=0):
        """The points of every member that a dynamic collection had in the run so far, from
        position `start` in its history. Both histories grow only at the end."""
        if source[0] == 'occurrences':
            history = self.members(source)
            return history[start:] if start else history
        if self._consulted:
            self._consulted[-1].add(source)
        history = self.end_history.get((source[1], source[2]), ())
        return [('flow', history[k]) for k in range(start, len(history))]

    occurrence_of = staticmethod(occurrence_owner)

    def members_at(self, source, value, t=None):
        """The points of the members of a dynamic collection at the time at which `value` reads: the
        occurrences that have started, or the connections of members and of active occurrences.
        `value(name)` raises `NoValue`, the record's signal, for a value that does not exist yet."""
        if source[0] == 'occurrences':
            history = self.members(source)
            if t is not None:
                return history.through(t)

            def future(point):
                try:
                    value(f'{point[1]}.started')
                except NoValue:
                    return True
                return False

            return history.prefix(bisect_right(history, False, key=future))
        found = []
        for point in self.members_ever(source):
            owner = self.occurrence_of(point[1])
            if owner is not None:
                try:
                    if not value(f'{owner}.active'):
                        continue
                except NoValue:
                    continue
            found.append(point)
        return found

    def expanded(self, name):
        """What a value reads through formulas and reductions (`Expanded`): a formula and a read of
        resolved entries are followed, any other value is a leaf. Each is found once, after what it
        reads (`walked`): a read of one that is not found yet inside the finding of another asks for
        it (`Pending`)."""
        found = self._expanded.get(name)
        if found is not None:
            if found is _VISITING:
                raise SimulationError(f'{name}: a formula that reads itself', kind='reads_itself')
            return found
        if name == 't':
            return Expanded(time=True)
        value = self.values.get(name)
        collection = self.collections.get(name)
        if value is None or (value.kind != FORMULA and (collection is None or collection.dynamic)):
            return Expanded(leaves=frozenset({name}))
        if 'expanding' in self._busy:
            raise Pending(name)
        return walked(self._expansion_of(name))

    def _expansion_of(self, name):
        """The computation of `expanded(name)` (`walked`): found again once each expansion that it
        asks for is found."""
        self._expanded[name] = _VISITING
        value = self.values[name]
        collection = self.collections.get(name)
        try:
            if collection is not None and not collection.selects:
                # Keep our place while the walker expands a member of a wide reduction. It expands
                # them in the order of their names: a cycle through them fails at the same formula in
                # every process.
                parts = []
                for read in sorted(self.reads(name)):
                    self._busy.add('expanding')
                    try:
                        part = self.expanded(read)
                    except Pending:
                        part = yield self._expansion_of(read)
                    parts.append(part)
                found = Expanded.union(parts)
            else:
                while True:
                    self._busy.add('expanding')
                    try:
                        found = (
                            self.expansion(value.node) if value.kind == FORMULA else self.lookup_reads(name)
                        )
                        break
                    except Pending as pending:
                        (read,) = pending.names
                        yield self._expansion_of(read)
        except BaseException:
            self._expanded.pop(name, None)
            raise
        finally:
            self._busy.discard('expanding')
        if collection is not None and collection.selects and self.stepped(name):
            found = Expanded(found.leaves, found.formulas, found.stepped | {name}, found.time)
        elif collection is not None and collection.selects:
            # Any other keyed read is evaluated where it is read, from what it reads: it is a leaf
            # beside them, so that what holds values between moments holds it too.
            found = Expanded(found.leaves | {name}, found.formulas, found.stepped, found.time)
        else:
            found = Expanded(found.leaves, found.formulas | {name}, found.stepped, found.time)
        self._expanded[name] = found
        return found

    def expansion(self, node):
        """What a node reads through formulas and reductions (`Expanded`). Of a node that reads one name
        (with the time or not), it is what that name reads (`expanded`): no set is copied. Of a node
        that reads several, it is kept from its second read on, when its names all have their values,
        until a commit defines a value again (`define`). So the definition of a formula, which only its
        expansion reads, keeps no copy of what its names read, and a node that many values read is
        found twice."""
        found = self._expansions.get(node)
        if found is not None:
            return found
        names = nodes.names(node)
        read = sorted(names - {'t'})
        if len(read) == 1:
            found = self.expanded(read[0])
            if 't' in names and not found.time:
                found = Expanded(found.leaves, found.formulas, found.stepped, True)
            return found
        found = Expanded.union([Expanded(time='t' in names), *(self.expanded(name) for name in read)])
        if all(name == 't' or name in self.values for name in names):
            if node in self._read_once:
                self._read_once.discard(node)
                self._expansions[node] = found
            else:
                self._read_once.add(node)
        return found

    def expansion_of(self, names):
        """What several values read through formulas and reductions (`Expanded`)."""
        return Expanded.union(self.expanded(name) for name in names)

    def rigid(self, flow, held):
        """Whether a flow provably never carries more than its request now: its capacity is its
        request at every state, or both hold between moments and the capacity holds at most the
        request (`held(name)` gives what a captured setting or an input holds now, which a stage may
        have written). The capacity is the request at every state where both give one value
        (`formula(this.use.request)` gives the request: `meaning`), or are formulas of one
        expression."""
        if flow.capacity is None:
            return False
        request, capacity = self.meaning(flow.request), self.meaning(flow.capacity)
        if request.name == capacity.name:
            return True
        if request.kind == FORMULA or capacity.kind == FORMULA:
            return request.kind == capacity.kind and request.node == capacity.node
        if request.kind in (CAPTURE, INPUT) and capacity.kind in (CAPTURE, INPUT):
            return float(held(capacity.name)) <= float(held(request.name))
        return False

    def meaning(self, name):
        """The value that a name gives at every state: its own, or, for a formula that only names
        another value, what that value gives."""
        value, seen = self.values[name], {name}
        while (
            value.kind == FORMULA
            and isinstance(value.node, nodes.Ref)
            and value.node.name in self.values
            and value.node.name not in seen
        ):
            seen.add(value.node.name)
            value = self.values[value.node.name]
        return value

    # ---- the connected sets ---------------------------------------------------------------------

    def settings_of(self, flow):
        """The engine names of what a flow's value reads: the request and capacity of each of its
        connections, and the request and capacity of the endpoints at their ends."""
        return list(dict.fromkeys(name for c in flow.connections for name in self.connection_settings(c)))

    def connection_settings(self, connection):
        """The rate settings of one physical connection and its two endpoints."""
        yield connection.request
        if connection.capacity is not None:
            yield connection.capacity
        for side, store in zip(SIDES, (connection.source, connection.sink)):
            end = self.ends.get((store, side))
            if end is not None:
                yield end.request
                if end.capacity is not None:
                    yield end.capacity

    def is_rate(self, name):
        """Whether the engine name `name` is a rate: the request or the capacity of a connection (of a
        flow, a pipe, a route or a leg, `setting_ends`) or of an endpoint (`connection_settings`)."""
        if self.setting_ends(name):
            return True
        value = self.values.get(name)
        steps = () if value is None or value.key is None else value.key.steps
        if len(steps) < 2 or steps[-1] not in ('request', 'capacity') or steps[-2] not in SIDES:
            return False
        end = self.ends.get((name.rsplit('.', 2)[0], steps[-2]))
        return end is not None and name in (end.request, end.capacity)

    def settled(self, end):
        """Whether an endpoint has a capacity or a request that is not left out, or one that a run can
        give it: a statement that sets its request or its capacity (an edit changes stored values
        only). The way of its sets follows what a run can make of it, not its start value."""
        request = self.values[end.request]
        return (
            end.capacity is not None
            or (end.store, end.side) in self._set_ends
            or not (isinstance(request.node, nodes.Const) and request.node.value == 0)
        )

    def _moving(self):
        """The stores that the flows of the program meet, whose levels move: the connected sets of the
        program (`sets`) connect their flows (see the module)."""
        return {
            end
            for flow in self.flows.values()
            for connection in flow.connections
            for end in (connection.source, connection.sink)
            if end
        }

    def incident(self, store, side):
        """The connections present at a side of a store now, in their order of creation."""
        if self._consulted:
            self._consulted[-1].add(('flows', store, side))
        found = self.end_flows if self.dynamic_ends else self._incident
        return tuple(found.get((store, side), ()))

    def members(self, source):
        """The points of the members of a dynamic collection now: every occurrence of an event that
        has started, or the connections present at an endpoint. A finding that says what it consulted
        (`RunPlan.consulting`) gets the source, here, in `members_ever` and in `incident`: the reads of
        the members."""
        if self._consulted:
            self._consulted[-1].add(source)
        if source[0] == 'occurrences':
            return self.occurrences[source[1:]]
        endpoint = source[1:]
        if endpoint not in self._end_points:
            self._end_points[endpoint] = tuple(('flow', c) for c in self.end_flows.get(endpoint, ()))
        return self._end_points[endpoint]

    def settings_reads(self, flow):
        """What the settings of a flow read (`Expanded`), through the members of their dynamic reads
        now (`reads_now`)."""
        found = self.reads_now(self.expansion_of(self.settings_of(flow)))
        if flow.kind == DIRECTED and flow.source is None and flow.sink is None:
            return found
        return self.field_inputs(found)

    def inputs_now(self, found):
        """What an expansion reads now: through its dynamic reads (`reads_now`) and through the fields of
        the rates that it reads (`field_inputs`). The one rule for what an input reads at this time."""
        return self.field_inputs(self.reads_now(found)) if found.leaves else found

    def field_inputs(self, found):
        """The leaves of a stock's field. A rate defined solely by its request and capacity is
        arithmetic on the trial state, including when that field changes the stock it reads. The walk
        takes the rates in the order of their names (`_in_turn`): what their reads consult first, and
        the formula at which a cycle through them fails, are the same in every process."""
        values, formulas = self.values, set()

        def fields(names):
            return _in_turn(
                name for name in names if (value := values.get(name)) is not None and value.local_rate
            )

        parts, pending = [found], fields(found.leaves)
        while pending:
            name = pending.pop()
            if name in formulas:
                continue
            formulas.add(name)
            inner = self.reads_now(self.expansion(values[name].node))
            pending.extend(fields(inner.leaves))
            parts.append(inner)
        if not formulas:
            return found
        all_reads = Expanded.union(parts)
        return Expanded(
            all_reads.leaves - formulas, all_reads.formulas | formulas, all_reads.stepped, all_reads.time
        )

    def reads_now(self, found):
        """An expansion with what the members of its dynamic reads project now, and what those read,
        beside the names of the dynamic reads themselves: the expansion itself, where it has none. The
        walk takes the dynamic reads in the order of their names (`_in_turn`), and so declares what
        their members project (`project`) in the same order in every process."""
        seen, pending = set(), _in_turn(leaf for leaf in found.leaves if self._changing(leaf))
        if not pending:
            return found
        parts = [found]
        while pending:
            name = pending.pop()
            if name in seen:
                continue
            seen.add(name)
            for consulted_name in sorted(self.collections[name].consulted(self)):
                inner = self.expanded(consulted_name)
                parts.append(inner)
                pending += _in_turn(leaf for leaf in inner.leaves if self._changing(leaf))
        return Expanded.union(parts)

    def reads_none_of(self, node, names, found):
        """Whether what a node reads now holds none of `names` (`t` for the time): the leaves of
        `reads_now(field_inputs(expansion(node)))`, and the time if that reads it. The linear form of a
        trigger asks this of each of its parts (`triggers._form`). A node reads now what its names read
        now, together. A formula reads what its definition reads; a reduction, what its entries, their
        keys and their tests read (`reads`, as `_expansion_of` follows them); any other value, what
        each leaf of its expansion reads now. So each node and each name is found once (`found` keeps
        them, for calls with these `names` while the members of the dynamic reads do not change), and
        a part of a chain of formulas costs the names that it reads, not the length of the chain."""
        known = found.get(node)
        if known is None:
            known = walked(self._none_in_node(node, names, found))
        return known

    def _none_in_node(self, node, names, found):
        """The computation of `reads_none_of` for a node (`walked`): the time, then its names."""
        read = nodes.names(node)
        known = not ('t' in read and 't' in names)
        if known:
            known = yield from self._none_in_names(sorted(read - {'t'}), names, found)
        found[node] = known
        return known

    def _none_in_names(self, read, names, found):
        """The computation of `reads_none_of` for the names `read` (`walked`), each kept in `found`: of a
        formula, its definition; of a reduction, each of its reads (both found after them); of any
        other value (a leaf of its own, a keyed read), each leaf of its expansion, through what that
        leaf reads now (`reads_now`, `field_inputs`), found at once."""
        for name in read:
            known = found.get(name)
            if known is None:
                expanded = self.expanded(name)
                if name not in expanded.formulas:  # no formula and no reduction (`_expansion_of`)
                    known = not (expanded.time and 't' in names) and all(
                        self._none_in_leaf(leaf, names) for leaf in sorted(expanded.leaves)
                    )
                elif name not in self.collections:  # a formula
                    definition = self.values[name].node
                    known = found.get(definition)
                    if known is None:
                        known = yield self._none_in_node(definition, names, found)
                else:  # a reduction
                    known = yield self._none_in_names(sorted(self.reads(name)), names, found)
                found[name] = known
            if not known:
                return False
        return True

    def _none_in_leaf(self, leaf, names):
        """Whether what a leaf of an expansion reads now (`reads_now`, `field_inputs`) holds none of
        `names` (`reads_none_of`)."""
        now = self.reads_now(self.field_inputs(Expanded(leaves=frozenset({leaf}))))
        return not (now.time and 't' in names) and now.leaves.isdisjoint(names)

    def _changing(self, name):
        """Whether `name` is a read of a collection whose members change in a run."""
        collection = self.collections.get(name)
        return collection is not None and collection.dynamic

    def _settling(self, name):
        """Whether `name` is a read of the actual rates or the served fractions of the flows of an
        endpoint whose flows change in a run, which settles with them."""
        collection = self.collections.get(name)
        return collection is not None and collection.reads_rates

    def connect(self, flows, moving, solvers=None):
        """The connected sets of some flows (`Connected`): a flow joins the stores at its ends and
        the stores of `moving` that its settings read (through formulas, reductions and the members
        of dynamic reads), and the flows that one declared solver determines are one set, with the
        solver, whose way is `DECLARED`; a solver that determines no flow of `flows` is a set of its
        own when it is one of `solvers` (all of them when that is None). A set that two solvers
        would share fails, naming both: one solver must own the joint decision. A setting that reads
        an actual rate, a served fraction or a result of another set makes the set settle after that
        one; of its own set, it is a relation between the unknowns of one calculation, which only a
        declared solver can state, as a relation of its own."""
        components = UnionFind()
        joined = {}  # the stores of `moving` that some leaves read -> the same, joined once

        def moving_of(leaves):
            """The stores of `moving` among some leaves. The first time that a set of such stores
            comes, they are joined together: what reads them joins the first of them."""
            stores = frozenset(filter(moving.__contains__, leaves))
            found = joined.get(stores)
            if found is None:
                found = joined[stores] = tuple(stores)
                for a, b in pairwise(found):
                    components.join(('store', a), ('store', b))
            return found

        reads, near = {}, {}  # near: the stores of `moving` that a flow's settings or a problem read
        storeless = set()
        for name in flows:
            flow = self.flows[name]
            components.find(name)
            for connection in flow.connections:
                for end in (connection.source, connection.sink):
                    if end is not None:
                        components.join(('store', end), name)
            found = reads[name] = self.settings_reads(flow)
            if flow.kind == DIRECTED and flow.source is None and flow.sink is None:
                storeless.add(name)
            elif stores := near.setdefault(name, moving_of(found.leaves)):
                components.join(('store', stores[0]), name)
            if name in self.solved_flows:
                components.join(('solver', self.solved_flows[name]), name)
        problems = {}  # what the problem of each solver reads beyond the settings of its flows
        mine = {item[1] for item in components if isinstance(item, tuple) and item[0] == 'solver'}
        for sid in sorted(mine | set(self.solvers if solvers is None else solvers)):
            components.find(('solver', sid))
            found = problems[sid] = self.field_inputs(
                self.reads_now(Expanded.union(self.expansion(node) for node in self.solvers[sid].nodes(self)))
            )
            if stores := near.setdefault(('solver', sid), moving_of(found.leaves)):
                components.join(('store', stores[0]), ('solver', sid))
        sets, stores_of, owner = {}, {}, {}
        for item in components:
            if isinstance(item, tuple) and item[0] == 'solver':
                key = components.find(item)
                sets.setdefault(key, ([], []))
                if key in owner:
                    self.fail(
                        SimulationError(
                            f'two solvers meet in one calculation: {owner[key]} and {item[1]}; one solver '
                            'must own the joint decision',
                            kind='two_solvers',
                        )
                    )
                owner[key] = item[1]
        added = set()  # (a set, the id of some stores that `moving_of` joined): added once

        def add(key, stores):
            if stores and (key, id(stores)) not in added:
                added.add((key, id(stores)))
                stores_of.setdefault(key, set()).update(stores)

        for sid in problems:
            add(components.find(('solver', sid)), near[('solver', sid)])
        for name in flows:
            key = components.find(name)
            sets.setdefault(key, ([], []))[1].append(name)
            for connection in self.flows[name].connections:
                for end in (connection.source, connection.sink):
                    if end is not None:
                        stores_of.setdefault(key, set()).add(end)
            if name not in storeless:
                add(key, near[name])
        place = self._place_of()
        for key, (stores, _) in sets.items():
            stores.extend(sorted(stores_of.get(key, ()), key=place))
        made = []
        for key, (stores, members) in sets.items():
            sid = owner.get(key)
            found = Expanded.union(reads[flow] for flow in members)
            own = {f'{flow}.actual_rate' for flow in members} | {
                f'{flow}.served_fraction' for flow in members
            }
            for flow in members:
                own |= {f'{c.name}.actual_rate' for c in self.flows[flow].connections}
            rates = {leaf for leaf in found.leaves if self._is_rate(leaf) or leaf in self.results}
            rates |= {leaf for leaf in found.leaves if self._settling(leaf)}
            results = self.solvers[sid].values if sid is not None else ()
            own |= set(results)
            mine = sorted(rates & own) + sorted(leaf for leaf in rates if self._rate_of_store(leaf, stores))
            if mine:
                self.fail(
                    SimulationError(
                        f'{members[0] if members else sid}: a request or a capacity that reads {mine[0]}, an '
                        'unknown of its own calculation: a relation between rates needs a declared solver, '
                        'which states it as a constraint',
                        kind='rate_relation',
                    )
                )
            if sid is not None:
                # The problem of the solver reads its relations, objectives and the domains of its
                # results too; its own unknowns are no inputs.
                found = Expanded.union([self.reads_now(found), problems.get(sid) or Expanded()])
                rates = {
                    leaf
                    for leaf in found.leaves
                    if leaf not in own
                    and (self._is_rate(leaf) or leaf in self.results or self._settling(leaf))
                }
            moves = found.time or any(leaf in moving for leaf in found.leaves)
            settled = any(
                self.settled(self.ends[(store, side)])
                for store in stores
                for side in SIDES
                if (store, side) in self.ends
            )
            # A route and a flow with legs are unknowns of the network: lines or the sparse integrator.
            directed = all(self.flows[flow].kind == DIRECTED for flow in members)
            # A keyed read or a dynamic read that moves between moments is evaluated at each state: no
            # component holds it as a number of its segment.
            looked = any(
                self.lookup_moves(leaf, moving) or self.dynamic_moves(leaf, moving)
                for leaf in found.leaves | found.stepped
            )
            if not storeless.isdisjoint(members):
                # A pipe with no stock of its own follows the changing stores on their installed
                # segments. Their levels are dependencies in the same order as moving rate reads.
                rates.update(leaf for leaf in found.leaves if leaf in moving and leaf not in stores)
            group = Group(
                (members or (sid,))[0],
                sid is not None,
                moves,
                len(stores),
                len(members) == 1 and directed,
                directed,
                settled,
                looked,
            )
            try:
                method = choose(group, self.configuration.method)
            except SimulationError as refusal:
                self.fail(refusal)
                method = choose(group)  # the run stops at its start, with the refusal
            way = DECLARED if method == MOVING_DECLARED else method
            if sid is not None:
                moves = method == MOVING_DECLARED
            made.append(
                Connected(
                    tuple(stores),
                    tuple(members),
                    tuple(self.ordered(found.formulas)),
                    tuple(sorted(found.stepped)),
                    way,
                    frozenset(rates),
                    self._connection_reads(found, own),
                    sid,
                    results,
                    moves,
                    group,
                )
            )
        return made

    def _connection_reads(self, found, own):
        """The full dependency list, including selection fields fixed for the run.

        Stepper eligibility uses the smaller numeric expansion from lookup_reads. A field
        can be fixed and still be consulted when selecting a row. `Collection.reads` supplies
        the same conservative candidates to the planner and to selective recording.
        """
        names = found.leaves | found.formulas | found.stepped
        pending = [name for name in names if self._indexed(name)]
        seen = set()
        extra = set()
        while pending:
            name = pending.pop()
            if name in seen:
                continue
            seen.add(name)
            for field in self.collections[name].reads() - names - extra:
                extra.add(field)
                part = self.expanded(field)
                dependencies = part.leaves | part.formulas | part.stepped
                extra.update(dependencies)
                pending.extend(other for other in dependencies if self._indexed(other) and other not in seen)
        names |= extra
        return names - own

    def _indexed(self, name):
        """Whether `name` is a keyed read of resolved entries (`Collection.indexed`)."""
        collection = self.collections.get(name)
        return collection is not None and collection.indexed

    def setting_ends(self, name):
        """The endpoints (store, side) of the connections whose request or capacity is `name`. The index
        is found again where the plan holds another number of connections, and after a capacity that
        a run opened changed a connection (`_open_capacity` drops it)."""
        if len(self._settings_index[0]) != len(self.connections):
            index = {}
            for connection in self.connections.values():
                for setting in (connection.request, connection.capacity):
                    if setting is not None:
                        for side, store in zip(SIDES, (connection.source, connection.sink)):
                            if store is not None:
                                index.setdefault(setting, []).append((store, side))
            known, found = self._settings_index
            known.clear()
            known.update(self.connections)
            found.clear()
            found.update(index)
        return self._settings_index[1].get(name, ())

    def outputs(self, connected):
        """The rates, endpoint totals and declared results supplied to other sets."""
        for flow in connected.flows:
            yield from self.rates_of_flow(flow)
        yield from connected.results

    def rates_of_flow(self, flow):
        """The engine names of what the network gives of a flow, which other sets may read: its
        actual rate or its served fraction, and the actual rates of the endpoints at its ends."""
        found = self.flows[flow]
        names = [found.primary]
        for connection in found.connections:
            for side, store in zip(SIDES, (connection.source, connection.sink)):
                end = self.ends.get((store, side)) if store is not None else None
                if end is not None:
                    names.append(end.actual_rate)
        return names

    def _rate_of_store(self, name, stores):
        """Whether a dynamic read is the actual rate of an endpoint of one of `stores`."""
        dynamic = self.collections.get(name)
        return (
            dynamic is not None
            and dynamic.dynamic
            and dynamic.source[0] == 'flows'
            and dynamic.source[1] in stores
        )

    def names_since(self, count):
        """The names added after the first `count` in declaration order. A plan never removes a
        name, so taking the suffix from the end visits only the newly declared values."""
        names = list(islice(reversed(self.values), len(self.values) - count))
        names.reverse()
        return names

    def _place_of(self):
        """The place of each value in `values`, as a key of a sort."""
        count = len(self._places)
        if count != len(self.values):
            self._places.update((name, place) for place, name in enumerate(self.names_since(count), count))
        return self._places.__getitem__

    def ordered(self, formulas, ever=False):
        """Formulas and reductions in an order in which each comes after those that it reads (with
        `ever`, under any definition that it had in the run)."""
        done, order = set(), []
        formulas = set(formulas)
        reads = self.reads_ever if ever else self.reads
        # Depth first on an explicit stack: a name is placed once what it reads is.
        for first in sorted(formulas, key=self._place_of()) if formulas else ():
            stack, path = [(first, None)], set()
            while stack:
                name, waiting = stack[-1]
                if waiting is None:
                    if name in done:
                        stack.pop()
                        continue
                    if name in path:
                        raise SimulationError(f'{name}: a formula that reads itself', kind='reads_itself')
                    path.add(name)
                    waiting = [read for read in sorted(reads(name), reverse=True) if read in formulas]
                    stack[-1] = (name, waiting)
                if waiting:
                    stack.append((waiting.pop(), None))
                    continue
                stack.pop()
                path.discard(name)
                done.add(name)
                order.append(name)
        return order


class RunPlan(Plan):
    """The plan of one run (see the module): the plan of its program, with a copy of each table that a
    run changes, in the same order, which the run alone changes. It holds the occurrences that the run
    declares and what each adds (`occurrence`), the definitions that its commits give (`define`), the
    allocations of its endpoints (`allocate`), the connections present at each endpoint whose flows
    change in a run (`present`), the stores that move (`moves`) and the declared scales that it
    evaluates (`evaluated`). It also holds what its reads find once: the expansions, the members of
    a dynamic read now, the test of a where bound to each member, and the like. A run makes one
    (`Run`), and so does a restore of a run (`saved.restore`, through the run) and a reader of a
    record (`record.Reader`). The plan of the program changes nothing.

    Each method that changes a table of the plan in a run names the change in `structure`, in order:
    (what it is, what it is about), as `MEMBERS` and the names beside it say. A method of `Plan` names
    it through `_names_change`, which this class fills. A finish of an occurrence is named too
    (`finished`), though it changes no table. What reads the plan and keeps
    what it found reads the list from where it last stood, and drops what a change can make
    different: one rule says what that is, from what the finding read (`kept.reached`). A finding
    that reads the members of a dynamic collection says so (`consulting`), so that a change of the
    members of one collection drops what consulted that one.

    A value, a flow, a store, an endpoint or a collection that an occurrence declares (`occurrence`)
    is new: nothing that was found before read it, and what reads it later is found then. So a change
    of one of them while the occurrence is declared names nothing. But an occurrence can also change
    what was there before: it can open a capacity of a flow or a leg, or a capacity or a setting of an
    endpoint, of a member or of the root that a statement of its event sets (`_open_capacity`,
    `_open_end_capacity`, `_mark_set`: `OPENED`), and it or a read can declare an endpoint of a
    store that was there before (`end_of`, `_declare_end`: `LATE`). These are named. A capacity that
    an occurrence opens takes its value of no limit in the run, and the set of its flow or of its
    store is made again, so that a write of the capacity changes the set (`Run.opened`)."""

    def __init__(self, plan):
        # What a run only reads, as the plan holds it: the program and its configuration, the events,
        # the triggers, the declared solvers, the assertions and the connected sets of the start.
        vars(self).update(vars(plan))
        # The units, the comparisons and the floors of the run, which read the run's tables.
        self.units = copy(plan.units)
        self.units.comparisons = plan.units.comparisons.rebound(self.units, self.comparison_quantity)
        self.floors = plan.floors.copied(self)
        # What its occurrences add, and the state of the run besides (`run_state`).
        self.comparison_scales = plan.comparison_scales.copy()
        self.values, self.draws, self.flows = plan.values.copy(), plan.draws.copy(), plan.flows.copy()
        self.distributions, self.collections = plan.distributions.copy(), plan.collections.copy()
        self.changed, self.changed_of = plan.changed.copy(), plan.changed_of.copy()
        self.described, self.described_of = plan.described.copy(), _lists(plan.described_of)
        self.ends, self.rankings = plan.ends.copy(), plan.rankings.copy()
        self.connections, self._parts = plan.connections.copy(), plan._parts.copy()
        self._numbers, self.frames = plan._numbers.copy(), plan.frames.copy()
        self._stores, self._derived = plan._stores.copy(), plan._derived.copy()
        self.shared, self.stocks, self._set_ends = set(plan.shared), set(plan.stocks), set(plan._set_ends)
        self.moving = set(plan.moving)
        self.occurrences = {key: found.copied() for key, found in plan.occurrences.items()}
        self.defined = {name: copy(history) for name, history in plan.defined.items()}
        self.end_flows, self.end_history = _lists(plan.end_flows), _lists(plan.end_history)
        # What an occurrence declares passes through these, as it did as the plan was made; the makers
        # of what it declares wait on `_declared` until its values are known (`end_of`).
        self._given, self._copies = plan._given.copy(), list(plan._copies)
        self._busy, self._declared = set(plan._busy), []
        # What its reads find once.
        self._nodes, self._points = plan._nodes.copy(), plan._points.copy()
        self._member_tests = plan._member_tests.copy()
        self._expanded, self._expansions = plan._expanded.copy(), plan._expansions.copy()
        self._read_once = set(plan._read_once)
        self._fixed_lookups, self._fixed_filters = plan._fixed_lookups.copy(), plan._fixed_filters.copy()
        self._members, self._shared = plan._members.copy(), plan._shared.copy()
        self._chosen_of = plan._chosen_of.copy()
        self._collection_points, self._places = plan._collection_points.copy(), plan._places.copy()
        self._end_points = plan._end_points.copy()
        known, found = plan._settings_index
        self._settings_index = (known.copy(), _lists(found))
        # Each change of a table above that a method below made, in order (see the class), and the
        # sets of the findings that say what they consult (`consulting`).
        self.structure, self._consulted = [], []
        self._declaring = []  # the occurrence that `occurrence` declares now, last

    def _names_change(self, what, about):
        """Name a change in `structure` (see the class), except a change of a flow, a leg, a store or
        an endpoint of the occurrence that the run declares now (`occurrence`), which is new."""
        name = about if isinstance(about, str) else about[0]
        if not self._declaring or self.occurrence_of(name) != self._declaring[-1]:
            self.structure.append((what, about))

    @contextmanager
    def consulting(self, sources):
        """While this holds, the source of each dynamic collection whose members a finding reads
        (`members`, `members_ever`, `incident`) joins `sources`; at its end, the finding around it,
        if there is one, consulted them too. A change of the members of one of them (`structure`,
        `MEMBERS`) can make what was found different (`kept.reached`)."""
        self._consulted.append(sources)
        try:
            yield
        finally:
            self._consulted.pop()
            if self._consulted and self._consulted[-1] is not sources:
                self._consulted[-1] |= sources

    # ---- what the run changes of its endpoints and its stores ---------------------------------------

    def allocate(self, store, side, ranking):
        """Install an endpoint's resolved priority, or restore proportional sharing."""
        if ranking is None:
            self.rankings.pop((store, side), None)
        else:
            self.rankings[(store, side)] = ranking
        self.structure.append((RANKED, (store, side)))

    def present(self, flow, joins):
        """A flow of an occurrence joins the collections of the endpoints that it meets (`joins`), or
        leaves them: the connections present at each endpoint, each connection that was ever present
        there, and the flows of its `End`. Gives (the endpoint (store, side), the connections present
        there before) for each connection of the flow at each of its ends, in order."""
        before = []
        for connection in self.flows[flow].connections:
            for side, store in zip(SIDES, (connection.source, connection.sink)):
                if store is None:
                    continue
                present = self.end_flows.setdefault((store, side), [])
                before.append(((store, side), tuple(present)))
                if joins:
                    present.append(connection.name)
                    self.end_history.setdefault((store, side), []).append(connection.name)
                else:
                    present.remove(connection.name)
                self._end_points.pop((store, side), None)
                end = self.ends.get((store, side))
                if end is not None:
                    self.ends[(store, side)] = replace(end, flows=tuple(present))
                self.structure.append((MEMBERS, ('flows', store, side)))
        return before

    def joined_ever(self, flow):
        """Each connection of a flow of an occurrence in the history of the endpoints that it meets
        (`members_ever`), as a reader declares the occurrences that a record's trace starts, of a run
        that it does not run (`record.Reader`)."""
        for connection in self.flows[flow].connections:
            for side, store in zip(SIDES, (connection.source, connection.sink)):
                if store is not None:
                    self.end_history.setdefault((store, side), []).append(connection.name)
                    self.structure.append((MEMBERS, ('flows', store, side)))

    def moves(self, store):
        """A store that a connected set made at a moment holds (`ways.Ways.restart_at_moment`): it
        moves between moments from then on."""
        if store not in self.moving:
            self.moving.add(store)
            self.structure.append((MOVES, store))

    def evaluated(self, scales):
        """The declared scales that the run evaluated ({engine name: scale}, or (name, scale) pairs),
        which the floors read (`floors.Floors`): of the values of the program at the start of the run
        (`Run.start`), of the values of an occurrence at its start (`occurrences.Occurrences`), and as
        a restore and a reader find them."""
        scales = dict(scales)
        self.comparison_scales.update(scales)
        self.structure.append((SCALED, tuple(scales)))

    def finished(self, occ):
        """An occurrence finished (`occurrences.Occurrences.complete`): its flows left their endpoints
        before (`present`). The finish changes no table of the plan. But its formulas froze, its
        conditions are read no more, and its flows and its stores are in no set, so what keeps a
        finding about one of its names drops it (`kept.reached`). A later read of the name finds it
        again."""
        self.structure.append((FINISHED, occ))

    # ---- definitions that commits give ----------------------------------------------------------

    def opened_pipe(self, name):
        """The locally shared pipe whose capacity was omitted at declaration, if any."""
        if not name.endswith('.capacity'):
            return None
        flow = self.flows.get(name.removesuffix('.capacity'))
        if flow is None or flow.kind != DIRECTED or flow.capacity != name:
            return None
        if self.values[f'{flow.name}.actual_rate'].node is None:
            return None
        initial = self.original(name).node
        return flow if isinstance(initial, nodes.Const) and initial.value == math.inf else None

    def composed_rate(self, name, at):
        """The rate expression in force at a settled anchor. Before its first assignment,
        an opened capacity is infinite and cannot be an operand of the expression."""
        flow = self.flows[name.removesuffix('.actual_rate')]
        history = self.defined.get(flow.capacity)
        value = self.values[name]
        if history and self.opened_pipe(flow.capacity) and history.replacement((at, math.inf)) is None:
            return value.read_node(nodes.ref(flow.request))
        return value.read_node()

    def define(self, name, node, t, start):
        """A commit gives a value a new definition from time t on: a `formula(...)` (its node over
        engine names), or for a request or a capacity that was a formula, a captured number (node
        None), which the run holds. `start` is the time from which the value exists. What reads the
        value reads the new definition from then on: the expansions are found again."""
        if name not in self.defined:
            self.defined[name] = _DefinitionHistory(start, self.values[name])
        self.values[name] = self.defined[name].write(t, node)
        self._definitions_changed(name)

    def _definitions_changed(self, name, count=1):
        """Invalidate reads after a write, an undo or a restore (all names). Undo advances the
        version too, so that no read made during a failed commit survives it."""
        # Rebuild the arithmetic seen by stock fields and the recorder together.
        for key in self.defined if name is None else (name,):
            if (flow := self.opened_pipe(key)) is not None:
                rate = f'{flow.name}.actual_rate'
                node = flow.rate if key in self.defined else nodes.ref(flow.request)
                self.values[rate] = replace(self.values[rate], node=node)
        self._version += count
        self._expanded.clear()
        self._expansions.clear()
        self._read_once.clear()
        self.units.comparisons.invalidate_definitions()  # a literal operand can name it; no floor changes
        self._fixed_lookups.clear()
        self._members.clear()  # what the members of a keyed read read is found again too
        self.structure.append((DEFINED, name))

    def savepoint(self, writes, allocations):
        """Only the rankings and definition histories this commit can change."""
        rankings = {(store, side): self.rankings.get((store, side)) for store, side, _ in allocations}
        return rankings, {name: len(self.defined.get(name, ())) for name in writes}

    def take_back(self, saved):
        """Restore each value directly from its history, including the original before a first write."""
        rankings, counts = saved
        for (store, side), ranking in rankings.items():
            self.allocate(store, side, ranking)
        for name, count in counts.items():
            found = self.defined.get(name)
            if found is None or len(found) == count:
                continue
            if count:
                del found[count:]
                self.values[name] = found[-1][1]
            else:
                self.values[name] = found[0][1]
                del self.defined[name]
            self._definitions_changed(name)

    # ---- what a run changes of the plan, as data ------------------------------------------------

    def run_state(self):
        """What a run changed of the plan besides its occurrences, which a checkpoint saves
        (`saved.py`): the definitions that commits gave (`define`: the start of the value, then the
        time and the node of each), the allocations of the endpoints (`allocate`), the connections
        present at each endpoint whose flows change in a run and each connection that was ever
        present there, the flows of each endpoint, and the stores that move."""
        return (
            (
                'definitions',
                tuple(history.state(name) for name, history in self.defined.items()),
            ),
            ('rankings', tuple(self.rankings.items())),
            ('end_flows', tuple((end, tuple(flows)) for end, flows in self.end_flows.items())),
            ('end_history', tuple((end, tuple(flows)) for end, flows in self.end_history.items())),
            ('ends', tuple((end, found.flows) for end, found in self.ends.items())),
            ('moving', tuple(sorted(self.moving))),
        )

    def load_run_state(self, found):
        """Give a plan whose run's occurrences it declared what `run_state` gave. What reads a value
        that a commit defined again reads its definition: the expansions are found again (`define`)."""
        count = 0
        for name, start, definitions in found['definitions']:
            history = self.defined[name] = _DefinitionHistory(start, self.values[name])
            for t, node in definitions:
                self.values[name] = history.write(t, node)
            count += len(definitions)
        self._definitions_changed(None, count)
        self.rankings.clear()
        self.rankings.update(found['rankings'])
        self.end_flows.clear()
        self.end_flows.update((end, list(flows)) for end, flows in found['end_flows'])
        self.end_history.clear()
        self.end_history.update((end, list(flows)) for end, flows in found['end_history'])
        self._end_points.clear()
        for end, flows in found['ends']:
            self.ends[end] = replace(self.end_of(*end, ''), flows=flows)
        self.moving.clear()
        self.moving.update(found['moving'])

    # ---- the occurrences that the run declares ---------------------------------------------------

    def occurrence(self, member, event_name, index, args, started, references=(), read_entry=None):
        """The values and flows of a new occurrence of an event on a member (`Occurrence`), the
        `index`-th start of that event on it: its parameters take the arguments (an entity's id for
        an entity parameter), `started` the time of its start, `done` false and `active` true. What it
        declares is new; what it changes of what was there before is named (see the class)."""
        self._declaring.append(f'{member}.{event_name}#{index}')
        try:
            return self._occurrence(member, event_name, index, args, started, references, read_entry)
        finally:
            self._declaring.pop()

    def _occurrence(self, member, event_name, index, args, started, references, read_entry):
        template, row, receiver, event = self.events[(member, event_name)]
        occ = f'{member}.{event_name}#{index}'
        frame = Frame(occ, {}, Scope(template, event))
        scope = (template, row, receiver, frame)
        initial = []
        for param, arg in zip(event.params, args):
            key = Key(occ, (param.name,))
            if isinstance(param.type, p.EntityType):
                self._add(Value(name_of(key), key, LINK, nodes.const(arg)))
                frame.names[param.name] = ('member', arg)
            else:
                bounds = [
                    self.node(bound, scope, param.origin) if bound is not None else None
                    for bound in (param.lower, param.upper)
                ]
                self._add(Value(name_of(key), key, STATE, nodes.const(arg), *_type_of(param.type), *bounds))
                frame.names[param.name] = ('value', name_of(key))
            initial.append(name_of(key))
        for field, kind, value in (
            ('started', INPUT, started),
            ('done', STATE, False),
            ('active', STATE, True),
        ):
            key = Key(occ, (field,))
            self._add(Value(name_of(key), key, kind, nodes.const(value), '', field != 'started'))
            initial.append(name_of(key))
        self.frames[occ] = scope  # a reference of its own locals may name it
        references = dict(references)
        for part in event.locals:
            if isinstance(part, p.Value) and isinstance(part.type, p.OccurrenceType):
                frame.names[part.name] = self._referred(part, scope, occ, started, references, read_entry)
                continue
            if isinstance(part, p.Value) and part.kind == p.COLLECTION:
                # A named collection is the collection that its init names, in this scope (`_named`).
                frame.names[part.name] = (p.COLLECTION, part.init)
                continue
            kind = 'flow' if isinstance(part, p.Flow) else 'value'
            frame.names[part.name] = (kind, name_of(Key(occ, (part.name,))))
        first = len(self._declared)
        for part in event.locals:
            if isinstance(part, p.Value) and not isinstance(part.type, p.OccurrenceType):
                self._declare(part, scope)
        flows = []
        for part in event.locals:
            if isinstance(part, p.Flow):
                self._declare_flow(part, scope)
                flows.append(name_of(Key(occ, (part.name,))))
        settings = self._occurrence_settings.get(id(event), ())
        self._open_capacities(event, [scope], local=True)
        for field, _ in settings:
            if field[-1] not in SIDES:
                self._open_capacity(name_of(Key(occ, field)))
        for name in flows:
            if name in self.flows:
                for connection in self.flows[name].connections:
                    self.connections[connection.name] = connection
        for part in event.locals:
            # The endpoints of a store of the occurrence: each that it sets, and each that its own flows
            # meet, a value from its start whatever reads it; those that a statement names follow
            # (`_name_ends`).
            store = name_of(Key(occ, (part.name,)))
            found = self.values.get(store) if isinstance(part, p.Value) else None
            if found is not None and found.kind == STATE and not found.boolean:
                self._stores[store] = (part, scope)  # a stored number of the occurrence: it has endpoints
            met = {
                side: tuple(
                    connection.name
                    for name in flows
                    if name in self.flows
                    for connection in self.flows[name].connections
                    if store == (connection.source if side == 'outflow' else connection.sink)
                )
                for side in SIDES
            }
            if isinstance(part, p.Value) and (
                part.outflow is not None or part.inflow is not None or any(met.values())
            ):
                if found is None or found.kind != STATE or found.boolean:
                    raise InternalFault(f'{part.origin}: an endpoint of a value that is no stored number')
                for side in SIDES:
                    if getattr(part, side) is not None or met[side]:
                        self._declare_end(
                            store, part, scope, side, getattr(part, side) or p.Endpoint(), met[side]
                        )
        self._name_ends(event, [scope], local=True)
        for field, property_name in settings:
            if field[-1] in SIDES:
                store, side = name_of(Key(occ, field[:-1])), field[-1]
                self.end_of(store, side, event.origin)
                self._mark_set(store, side)
                if property_name == 'capacity':
                    self._open_end_capacity(store, side)
        self._copied()
        makers = self._declared[first:]
        del self._declared[first:]
        for make in makers:
            make()
        stores, formulas = [], []
        for part in event.locals:
            name = name_of(Key(occ, (part.name,)))
            if isinstance(part, p.Value) and (
                isinstance(part.type, p.OccurrenceType) or part.kind == p.COLLECTION
            ):
                continue  # a reference names an occurrence, and a collection its members: no value
            if isinstance(part, p.Value):
                value = self.values.get(name)
                if value is None or value.kind != FORMULA:
                    # A `formula(...)` local takes no value at the entry: it is read where something
                    # reads it, and freezes when its occurrence finishes (spec.md:634, D7, D14).
                    initial.append(name)
                for side in SIDES:
                    end = self.ends.get((name, side))
                    for setting in (end.request, end.capacity) if end is not None else ():
                        if setting is not None:
                            (formulas if self.values[setting].kind == FORMULA else initial).append(setting)
                if value is None:
                    # A distribution, then its `.mean` and `.std`, which a caller may read, from the start.
                    found = self.distributions[name]
                    for which in ('mean', 'std') if found.family != 'categorical' else ():
                        initial.append(self._described(name, which))
                    continue
                if value.kind == STATE and isinstance(part.type, p.Number):
                    stores.append(name)
                    self._stores[name] = (part, scope)
                    if id(part) in self._stock_locals:
                        self.stocks.add(name)
                elif value.kind == FORMULA:
                    formulas.append(name)
                continue
            for setting in self._flow_settings(name):
                (formulas if self.values[setting].kind == FORMULA else initial).append(setting)
        self.occurrences[(member, event_name)].append(occ, started)
        self.structure.append((MEMBERS, ('occurrences', member, event_name)))
        self._bind_steps(event, scope)
        flows = tuple(name for name in flows if name in self.flows)
        return Occurrence(
            occ,
            member,
            event,
            scope,
            tuple(initial),
            tuple(stores),
            flows,
            tuple(formulas),
            tuple(references.items()),
            tuple(args),
        )

    def _referred(self, value, scope, occ, t, references, read_entry):
        """The occurrence that a reference to one (`parts.OccurrenceType`) names from the entry of its
        own occurrence `occ` on, which it keeps after later starts (spec, "A finished occurrence is a
        stable record"): of `e.occurrences.at(t)`, the newest that has started then, the one that
        enters included; of an earlier reference, the one that it names. A read through it steps from
        that occurrence (`_step`): live while it runs, frozen once it finishes (D7)."""
        path, origin = value.init, value.origin
        if isinstance(path.start, Lookup) and not path.steps:
            key = path.start.key
            source = self.resolve(path.start.source, scope, origin)
            timed = isinstance(key.node, nodes.Ref) and isinstance(key.read(key.node.name), Time)
            if source[0] != 'dynamic' or source[1][0] != 'occurrences' or source[2]:
                raise Outside(f'{origin}: {value.name} refers to no occurrence of an event at the time t')
            _, member, event = source[1]
            made = self.occurrences[member, event]
            entering = ('occurrence', occ) if occ.rpartition('#')[0] == f'{member}.{event}' else None
            timed = timed and source[4] is None
            selector = None if timed else self.node(key, scope, origin)
            if value.name in references:
                return ('occurrence', references[value.name])

            try:
                point = member_at(
                    made,
                    source[1],
                    selector,
                    lambda name: read_entry(name, scope),
                    self.units,
                    t,
                    quoted(path),
                    self,
                    *source[3:],
                    entering=entering,
                )
            except ExpressionError as problem:
                raise SimulationError(f'{origin}: {problem}', kind='evaluation') from problem
            if not timed or source[3] is not None:
                references[value.name] = point[1]
            return point
        found = self.resolve(path, scope, origin)
        if found[0] != 'occurrence':
            raise InternalFault(f'{origin}: {value.name} refers to no occurrence, and the check passed it')
        return found

    def declare_occurrence(self, occ, args, started, references=()):
        """The occurrence of an id (`member.event#index`) that a run made, declared from what the run
        gave it (`occurrence`): its arguments, the time of its start and the occurrences that its
        references name. A restore declares so the occurrences of a checkpoint (`saved.restore`), and a
        reader those that the trace of a record starts (`record.Reader`), in their order of creation."""
        head, index = occ.rsplit('#', 1)
        member, event = head.rsplit('.', 1)
        return self.occurrence(member, event, int(index), args, started, references)


def _lists(table):
    """A copy of a table of lists, with a copy of each list: the same entries, in the same order."""
    return {key: list(entries) for key, entries in table.items()}


def _frozen(value):
    """A table of a plan made immutable, with the same entries in the same order: a dict a mapping that
    reads it (`MappingProxyType`), a list a tuple, a set a frozenset, a history of occurrences one that
    no occurrence joins, and each table that it holds so; anything else as it is, a tuple that holds
    no table included."""
    if isinstance(value, dict):
        return MappingProxyType({key: _frozen(entry) for key, entry in value.items()})
    if isinstance(value, list):
        return tuple(_frozen(entry) for entry in value)
    if isinstance(value, set):
        return frozenset(value)
    if isinstance(value, OccurrenceHistory):
        return OccurrenceHistory(tuple(value.points), tuple(value.starts), value.stop)
    if isinstance(value, tuple):
        found = tuple(_frozen(entry) for entry in value)
        return value if all(made is entry for made, entry in zip(found, value)) else found
    return value


_VISITING = Expanded(frozenset({'<visiting>'}))


def _in_turn(names):
    """Names in the reverse of their order: a walk that pops them from the end takes them in the order
    of their names, which no set decides (`field_inputs`, `reads_now`)."""
    return sorted(names, reverse=True)


def flow_sides(flow):
    """Endpoint keys in flow order, for a program flow or a planned one. A route meets both sides."""
    forward = (flow.source, 'outflow'), (flow.sink, 'inflow')
    if flow.kind in (p.REVERSIBLE, ROUTE):
        return *forward, (flow.source, 'inflow'), (flow.sink, 'outflow')
    return forward


def _type_of(value_type):
    """(unit, boolean) of a type of a value: a number's unit, or '' for a yes/no, an enum or a text."""
    return (value_type.unit if isinstance(value_type, p.Number) else '', isinstance(value_type, p.Bool))


# ---- what a program holds, for the refusals ---------------------------------------------------------


def _occurrence_settings(paths):
    """Settings written through occurrence references. Declare a slot before installing the
    owner's flows. Each executing statement chooses which instance to write."""
    found = {}
    for statement, scope in paths.statements.scoped:
        if not isinstance(statement, p.Assign):
            continue
        path = statement.target
        if len(path.steps) < 2 or path.steps[-1] not in ('capacity', 'request', 'allocation'):
            continue
        owner = paths.found(Path(path.start, path.steps[:-1]), scope)
        if owner is None or not isinstance(owner.owner, p.Event):
            continue
        if owner.kind == 'flow' and path.steps[-1] == 'capacity' and owner.part is not None:
            field = (owner.part.name,) if owner.of is None else (owner.of.part.name, owner.part.name)
        elif owner.kind == 'endpoint':
            field = (owner.part.name, owner.name)
        else:
            continue
        slots = found.setdefault(id(owner.owner), [])
        setting = (field, path.steps[-1])
        if setting not in slots:
            slots.append(setting)
    return found


def _set_capacities(statements):
    """Assignments to the capacity of a flow or leg, not of an endpoint."""
    for statement, _ in statements:
        if isinstance(statement, p.Assign):
            target = statement.target
            if target.steps[-1:] == ('capacity',) and set(SIDES).isdisjoint(target.steps):
                yield Path(target.start, target.steps[:-1]), statement.origin


def _named_ends(part, statements):
    """(the path to a store, the side, the origin) of each path that names an endpoint
    (`store.outflow` or `store.inflow` and what follows) in `part`: the setup's statements, or an
    event's stages, waits and triggers, with their delays, guards, conditions and captures."""
    found = []
    if isinstance(part, p.Event):
        for step in part.steps:
            if isinstance(step, p.Until):
                found.append((step.origin, step.test))
                continue
            found += [(step.origin, x) for x in (step.delay, step.guard) if x is not None]
        for trigger in part.triggers:
            found += [(trigger.origin, trigger.test), *((trigger.origin, c.init) for c in trigger.captures)]
            found += [(trigger.origin, trigger.reset.expr)] if trigger.reset is not None else []
    targets = set()  # the ids of the paths that an assignment writes
    for statement, _ in statements:
        if isinstance(statement, p.Assign):
            found.append((statement.origin, statement.target))
            targets.add(id(statement.target))
        found.extend((statement.origin, x) for x in statement_expressions(statement))
    for origin, item in found:
        if isinstance(item, Path):
            paths = [item]
        elif isinstance(item, Expr):
            paths = [read for _, read in item.reads if isinstance(read, Path)]
        else:
            continue
        for path in paths:
            for k, step in enumerate(path.steps):
                if step in SIDES:
                    after = path.steps[k + 1 :]
                    sets = (
                        after[0] if id(path) in targets and after in (('request',), ('capacity',)) else None
                    )
                    yield Path(path.start, path.steps[:k]), step, origin, sets
                    break
