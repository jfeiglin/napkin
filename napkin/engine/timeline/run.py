"""One run of a plan: the values at the start, then moment after moment to the horizon, and the record.

1. **The start** evaluates each input, draw, link, stored value and captured request or capacity once,
   in the order of what it reads, across members (a formula, a reduction or a keyed read that one of
   them reads is evaluated there and then, at time 0). The order is found as the values are asked,
   with no recursion, so a chain through the rows of a large table is no limit: an evaluation that
   asks for a read that is not known yet waits while that read is computed (`Pending`, on the stack
   of `fold.walked`), so a side that its evaluation does not take is never read (`reads.py`). A draw is executed there,
   keyed by its site and its member (`chance.py`); each is an entry of the trace. An input that the configuration sets must lie in its admitted range. A selection over immutable fields
   is evaluated once (`kept_of`), as is the sorted index of the keys of
   each keyed read (`stepped_of`). Then each assertion over inputs is checked once; one that does not
   hold fails the run at the start, as an error of the setup that the plan found does.
2. **The sizes.** A store's size helps set its integrator tolerance (D8): its
   `scale` when it declares one, else the largest of one of its unit, its start value, its finite
   bounds and the largest start value of the stores that flows connect it to. Physical guards and
   fitted histories use the quantity's own scale. A stored number starts within its range, as a write
   with no traffic: on its bound within the band of the value there, and past it the run stops
   (`start_ranged`). A store of an occurrence takes its size when the occurrence starts.
3. **Moments** (`moment.py`): the setup is round zero at time 0, after whose commit every connected
   set starts and the flows first settle; then, at each moment, rounds of stages, the settling of the
   sets that the round touched (`ways.py`), and the conditions (`triggers.py`). Occurrences are in `occurrences.py`.
4. **Between moments** each instance of a way runs its sets (`ways.py`). The next moment is the
   earliest of a stage that is due, a reset timer, a key time of a keyed read by the time, the entry
   of the time into the band of a key time that a watched condition or assertion reads through
   formulas that are no rates (`key_times`, `band_entries`), the horizon (`limit`) and the first
   contact of a watched condition or assertion; an event inside an
   instance (a store that reaches a bound, the end of a segment) before it is committed first, and
   is itself a moment when it changes what a watched condition or another set's setting reads. A
   known moment that is due at a contact or at such an event (`moment.Clock`) is one moment with it,
   at the time that the run knows exactly; there an event only puts its store on its bound, at its
   own time, and the moment's settling solves its set after the stages of the moment, as the oracle
   settles once. A flow present at a store of a finished occurrence carries no rate through each
   window up to the next event or moment (`Occurrences.carried`): the run fails where one does.
5. **The horizon** is an inclusive cutoff: the work due there settles as at any moment, by the
   clock's rule (`moment.Clock`): the last moment is the first at which the horizon is due, and the
   record holds the state that its last round committed. A value there reads as it does in a run
   that goes on (`ways.finish`): where something else is due at the horizon, a run that goes on has
   that moment too, and a set built there records its state with the rates that it settled; where
   the horizon is all (`bare`), the segments that end there hold their values in their pieces.

A stage reads its own direct writes first (`value`). A store follows its set between commits.
Formulas, reductions, keyed reads and dynamic reads use the values and members they read
(`_derived`, on the stack of `fold.walked`). A finished occurrence keeps its frozen formulas.
`changed_at` gives the time of a stored value's last change. Other stored values come from `env`.
A draw executes when an expression of a stage, an entry, a delay or a firing reads it (`truth`).

Every stage and firing reads the rates and results of the last sharing at its time (docs/design/decisions.md, change
27). This includes a flow from SOURCE to SINK. A flow that joins reads zero until the next sharing.
A flow that leaves keeps its last shared rate until then. Setup precedes the first sharing. A read of
a request or a capacity that is a formula, directly or through other formulas, gives the value that
the step of its flow uses at that time (`_sides_of`; docs/language/numerics.md, "The band rule"): each
switch on the side in force, also inside its band, each keyed read by the time at its key times, and
each keyed read of members that change in a run by their natural keys with no band. Before the moment
of its time decides its sides, that is the side of the step into the moment, which meets a switch
where the value gets there. A formula that is no rate reads its comparisons and its keyed reads with
their bands, for every reader: a keyed read by the time selects the entry of a key time from where
the time enters the band of the key time (`_evaluated`, `Keys.find`).

A run that fails stops there: its record holds the failure, as the last entry of its trace, and the
histories to the time at which it stopped, without the stage that failed. Each error that stops a
run is such a failure, with its kind (`FAILURES`, `failures.kind_of`): also a part that the engine
does not run (`Outside`), which the run meets when it first reads the part, and a fault of the
engine (`InternalFault`, the kind `internal`), which only the boundary of a run catches (`_go`,
and `timeline.run` for the plan). A plan that refuses a part or meets a fault gives a record with
no history and only the failure, at 0 h (`refused`). A run whose record cannot make the histories
to its failure gives a record with the failure alone (`alone`): also where the commit of the
arrival or of the cut at its failure meets a failure of its own. The boundary gives a record and
raises no failure. A run that a breakpoint stops gives
its checkpoint, whose record so far ends with a `pause` entry, and `resume` goes on in place
(`checkpoints.py`). A record that stops early gives no value after its stop (`Record.after`).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from contextlib import contextmanager
from copy import copy
from itertools import islice
from types import MappingProxyType

from ...core import expr as nodes
from ...core.comparisons import Comparisons, against, band_width, collapsed_interval
from ...core.errors import ExpressionError, digits
from ...core.fold import walked
from ...expressions import evaluate
from ...program.checkpoint import CheckpointError
from ...program.config import ConfigurationError
from ...program.record import Entry, Manifest, Record, Unavailable
from ..continuous.system import step_cap
from ..failures import InternalFault, NeedsSettlement, Outside, SimulationError, kind_of
from .books import Books
from .chance import Chance
from .checkpoints import Breaks, Stopped
from .collections import Members, band_entry, key_node, none_selected, selected
from .contacts import Placements, contact_batch
from .moment import Arrival, Clock, Defined, Moment, quantity, span
from .occurrences import Delay, Occurrences
from .plan import (
    CHANGED,
    DESCRIBED,
    FORMULA,
    LEGS,
    OPENED,
    RATE,
    RESULT,
    STARTS,
    STATE,
    Pending,
    RunPlan,
)
from .reads import DRAWN, THE_WAYS, lazily
from .record import HistoryFull, Recorder
from .region import UNHELD
from .saved import restore
from .stocks import Stocks
from .triggers import Triggers
from .ways import Ways

_MISSING = object()

# Reads in these phases use the preceding sharing. The settling itself reads the committed inputs.
UNSETTLED = ('stages', 'conditions')
# The errors that stop a run: each is the failure of the run, with its kind (`failures.kind_of`).
FAILURES = (SimulationError, ExpressionError, ArithmeticError, Outside)


def _literal(node, units):
    """The value of a constant or of a quantity `q(number, unit)` (a table's cell, a bound, what a
    configuration gives), as `evaluate` has it, or None for any other node."""
    if isinstance(node, nodes.Const) and isinstance(node.value, (bool, int, float)):
        return node.value
    if (
        isinstance(node, nodes.Call)
        and node.function == 'q'
        and len(node.args) == 2
        and all(isinstance(arg, nodes.Const) for arg in node.args)
        and isinstance(node.args[0].value, (int, float))
        and not isinstance(node.args[0].value, bool)
    ):
        return units.normalize(node.args[0].value, node.args[1].value)
    return None


class _Sided:
    """A read of a rate on the sides of the step in force (`Run._sides_of`): {the texts of a switch
    (`way.switch_texts`): the side that the step holds on it}, and whether the read comes before the
    moment of its time decides its sides (`arriving`). The read is that of a formula on comparisons that
    read those sides (`units`, `_OnSides`)."""

    __slots__ = ('_units', 'arriving', 'sides')

    def __init__(self, sides, arriving):
        self.sides, self.arriving = sides, arriving
        self._units = None  # (the units of a read, those units on the sides)

    def side(self, left, right, gap):
        """The side in force of the comparison of `left` and `right` whose gap is `gap`, inside its band:
        the side that the step holds, or the other side for the two operands in the other order; else 0.
        Before the moment decides (`arriving`), the value that the step into the moment moved meets the
        switch where it gets there (docs/design/decisions.md, change 47): from its root on, the side to
        which it crosses."""
        texts = (nodes.text(left), nodes.text(right))
        found = self.sides.get(texts)
        if found is None:
            found = self.sides.get(texts[::-1])
            if found is None:
                return 0
            found = -found
        return -found if self.arriving and gap * found <= 0 else found

    def units(self, units):
        """`units` with comparisons that read the sides in force (`_OnSides`); with no side, `units`."""
        if not self.sides:
            return units
        if self._units is None or self._units[0] is not units:
            made = copy(units)
            made.comparisons = _OnSides(units.comparisons, self)
            self._units = units, made
        return self._units[1]


class _OnSides:
    """The comparisons of a read of a rate on the sides in force (`_Sided`): an ordered comparison, a key
    of a keyed read and the order of two keys whose two values are inside its band read the side in
    force, where the step holds one; each other comparison reads as `comparisons` read it. `==` and `!=`
    read the band: their answer is the same on the two sides."""

    def __init__(self, comparisons, sided):
        self._comparisons, self._sided = comparisons, sided

    def __getattr__(self, name):
        return getattr(self._comparisons, name)

    def gap_band(self, left, right, a, b, gap=None):
        found = self._comparisons.gap_band(left, right, a, b, gap)
        if against('eq', *found):
            side = self._sided.side(left, right, found[0])
            if side:
                return float(side), 0.0
        return found

    def ordered(self, op, left, right, a, b):
        if (
            op in ('eq', 'ne')
            or isinstance(a, (str, bool))
            or isinstance(b, (str, bool))
            or not (math.isfinite(a) and math.isfinite(b))
        ):
            return self._comparisons.ordered(op, left, right, a, b)
        return against(op, *self.gap_band(left, right, a, b))


class Run:
    """See the module. `breakpoints` stop the run (`checkpoints.py`). The run changes its own plan, made
    from `plan` (`plan.RunPlan`), and no other."""

    def __init__(self, plan, breakpoints=()):
        self.plan = plan = RunPlan(plan)
        self.cap = step_cap(plan.numerics)
        self.recorder = Recorder(plan, {}, {})
        self.recorder.run = self
        self.now = 0.0  # the time of the run; a trial of a way reads at its own time (`trial`)
        self.accepted = 0.0  # the physical cutoff chosen by the timeline
        self.unchecked_time_rates = {}  # mixed time-dependent setting -> first settled installation
        # The tables of the values of the run, its own, which its doors change: the values of the start,
        # and later each value held between moments (`env`); a formula of a finished occurrence -> its
        # value or `Unavailable` (`frozen`, D7); a stored value -> the times of the commits that
        # changed it (`changes`, which `elapsed` reads); a store of a set that a commit of this moment
        # wrote -> its value (`written`); the plain answers of the last sharing, at the current moment
        # (`published`). A reader gets a view of each, which no write passes (`_tables`).
        self._tables({'t': 0.0}, {}, {}, {}, {})
        # How many values the run gave a name (`_stamp`), and for each name that count at its last
        # value: what was found from the value of a name is found again once the name has a later
        # stamp. A checkpoint does not hold them: a run that is made again starts them again
        # (`load_values`), and finds again what it keeps.
        self.stamped, self.stamps = 0, {}
        # What the read of a round in progress reads (`Triggers._read_once`), or None: each name that
        # `value` is asked for joins it, `THE_WAYS` where it reads a level, a rate or a result of the
        # ways, and `DRAWN` where it draws, which no kept answer can give again.
        self.reading = None
        # The kept entries, the keyed reads by the time and the indexes of keys of the collections
        # (by name, and by the tuples that the reads of one collection share); the keys known.
        self._kept, self._stepped, self._indexes, self._known = {}, {}, {}, {}
        self.started = False  # once true, `value_of` reads the present
        self.stock_state = Stocks(self)
        self.books = Books(self)  # the residues of the stocks (`books.py`)
        self.limit = plan.horizon  # the next moment that the run knows (`next_moment`)
        # Whether the last moment is the horizon and nothing else, which a longer run does not have
        # (`ways.finish`); a run stopped at a stage there is not.
        self.bare = False
        self.clock = Clock(plan)  # when something is due (`moment.Clock`)
        self._key_version = plan.version
        self._scheduled = 0  # number of collections already considered for the schedule
        self._keyed = {}  # {key time: the keyed reads by the time that change there}
        # The band entries of the key times of each keyed read by the time (`band_entries`), and the
        # times of `key_times` with the keyed reads whose band entries they hold.
        self._entries, self._timed = {}, None
        # The entries that a prediction of a watched condition holds for the keyed reads whose key moves
        # between moments (`holding`): {name: the engine name of its entry, or None below its first key}.
        self.held_entries = None
        # Of each rate, its expansion and whether it reads a keyed read at its keys (`_sides_of`).
        self._at_keys = {}
        self._sources = (0, {})  # (how many reads of collections the plan names, dynamic ones by source)
        # Written names and changed collections, and the stores and flows due for rebuilding.
        self.arriving = False
        self.saved_arrival = None
        self.cut_at_resume = []
        self.opening = (None, {})  # (the time of an arrival, the levels that it kept): `opening_level`
        self.contacts = ()
        self.arrival_limits = {}
        self.arrival_through = 0.0
        self.consumed = {}  # switch operands or a watched firing's landed operands -> (located time, moment)
        # The texts of each switch that the steps through the present moment hold on a side within its
        # band while its gap moves -> (the time of the moment, the gap of its comparison there, the side,
        # the direction in which the gap moves): `hold_sides`.
        self.sides = {}
        # Each store that the steps through the present moment move toward one of its bounds inside the
        # band of that bound -> (the time of the moment, its level there, 1 toward its upper bound or -1
        # toward its lower): `hold_approaches`.
        self.approaches = {}
        self.bound_at = {}
        self.changed, self.moved = set(), set()
        self.joined, self.left = [], []  # the flows that join and that leave at this moment
        # The sets that wait for the settling of the setup's commit: every set of a run (`prepare`); of
        # a reader's run, those that wait for the solve of the setup (`napkin/engine/field.py`).
        self.waiting = []
        self.checkpoint = None  # the checkpoint of a run stopped at a breakpoint, until `resume`
        self.breaks = Breaks(self, breakpoints)
        self.chance = Chance(self)
        self.ways = Ways(self)
        self.occurrences = Occurrences(self)
        self.triggers = Triggers(self)
        self.moment = Moment(self)

    # ---- the start --------------------------------------------------------------------------------

    def _missing(self, name):
        """The names that a reduction or a keyed read needs and that are not known yet: the tests of
        a collection before its members' values, and of a keyed read the keys of its kept entries and
        its key, then the value of the entry that it finds. Any other value asks for what it reads as
        its expression is evaluated (`_compute`): a branch that is not taken reads nothing, and a read
        that is not known yet stops the evaluation (`Pending`)."""
        plan, env = self.plan, self.env
        if name in plan.draws:
            return []
        value = plan.values[name]
        if value.kind == RATE or name in plan.shared:
            raise SimulationError(
                f'{name} is read before its flows first settle: a starting value reads it, and the '
                'rates settle after the setup; read it through a formula, or capture it in a stage',
                kind='read_too_early',
            )
        if value.kind == RESULT:
            raise SimulationError(
                f'{name} is read before its first solve: a starting value reads it', kind='read_too_early'
            )
        collection = plan.collections.get(name)
        if collection is not None and not collection.dynamic:
            missing = sorted(read for read in collection.tested() if read not in env)
            if missing:
                return missing
            entries = self.kept_of(name)
            if not collection.selects:
                return [read for read in collection.asked(Members(entries)) if read not in env]
            if self._known.get(id(collection.keys)) is not collection.keys:
                reads = {collection.keys[k] for k in entries if isinstance(collection.keys[k], str)}
                missing = sorted(read for read in reads if read not in env)
                if missing:
                    return missing
                # The keys of this collection are known: the keyed reads that share it ask no more.
                self._known[id(collection.keys)] = collection.keys
            found = self._found(name)
            return [] if found is None or found in env else [found]
        return []

    def _found(self, name):
        """The engine name of the value that a keyed read finds at the start, or None."""
        keyed, entries = self.plan.collections[name], self.kept_of(name)
        place = selected(keyed, self.value_of, self.plan.units, 0.0, (self._index(name), entries))
        return None if place is None else keyed.names[place]

    def _compute(self, name):
        """The value of a name at the start, from the values known so far; `Pending` names a read
        that its evaluation asks for and that is not known yet."""
        plan, env = self.plan, self.env
        if name in plan.draws:
            return self.chance.draw(name)
        collection = plan.collections.get(name)
        if collection is not None and collection.dynamic:
            return self.value(name)
        if collection is not None:
            index = self._index(name) if collection.selects else None
            return collection.value(env.__getitem__, plan.units, 0.0, Members(self.kept_of(name), index))
        kind = plan.values[name].kind
        if kind == CHANGED:
            return 0.0
        if kind == DESCRIBED:
            return self.chance.described(name)
        found = _literal(plan.values[name].node, plan.units)
        if found is not None:
            return found
        node = plan.values[name].node
        if isinstance(node, nodes.Ref):
            if node.name not in env:
                raise Pending(node.name)
            return env[node.name]  # a value that names another: no expression to compile
        return evaluate(node, _Known(env), plan.units)

    def value_of(self, name, at_keys=False):
        """The value of an engine name at the start, evaluated once, after what it reads; once the
        run has started, its value now (`value`; `at_keys`: a read of the step of a way)."""
        if self.started:
            return self.value(name, at_keys=at_keys)
        env = self.env
        if name in env:
            return env[name]
        value = self.plan.values.get(name)
        found = _literal(value.node, self.plan.units) if value is not None else None
        if found is not None:
            self.put(name, found)  # a table's cell, a constant: it reads nothing
            return found
        return walked(self._starting(name, set()))

    def _starting(self, name, waiting):
        """The computation of a starting value (`fold.walked`): after what it reads, each computed
        first on the driver's stack, and evaluated again once they are known (`Pending`). A read
        that waits already is one of the values that wait for this one: a cycle."""
        env = self.env
        waiting.add(name)
        while name not in env:
            missing = self._missing(name)
            if not missing:
                try:
                    self.put(name, self._compute(name))
                    break
                except Pending as pending:
                    missing = pending.names
            for read in missing:
                if read in env:
                    continue
                if read in waiting:
                    # The check of a program refuses starting values that read each other (`cycle`),
                    # but not through a key or a collection, whose members only the run knows.
                    raise SimulationError(f'{read}: a starting value that reads itself', kind='reads_itself')
                yield self._starting(read, waiting)
        waiting.discard(name)
        return env[name]

    def classes_of(self, store, side, items, number):
        """The priority classes of an endpoint as the numbers of its flows (`number`): a flow that an
        item names is a class, a keyed projection gives a class for each distinct key, lower keys
        first, and the flows that no item names are the last class. The flows are those of `number`
        that are present: a set made again from a checkpoint saved after a flow joined its endpoint
        has the flows that it was built with, which the settling then builds again (`saved.py`)."""
        mine = [flow for flow in self.plan.ends[(store, side)].flows if flow in number]
        classes, named = [], set()
        for kind, item in items:
            if kind == 'one':
                found = [[item]]
            else:
                keyed = {}
                for key, flow in item:
                    keyed.setdefault(float(self.value_of(key) if isinstance(key, str) else key), []).append(
                        flow
                    )
                found = [keyed[key] for key in sorted(keyed)]
            for written in found:
                members = [flow for flow in written if flow in mine]
                if members:
                    classes.append(tuple(number[flow] for flow in members))
                    named.update(members)
        rest = tuple(number[flow] for flow in mine if flow not in named)
        return tuple(classes) + ((rest,) if rest else ())

    def kept_of(self, name):
        """The places of the entries that the where tests of a read of resolved entries keep
        (`Collection.kept`): the selection is shared only when the members and enclosing operands
        are immutable."""
        found = self._kept.get(name)
        if found is None:
            derived = self.plan.collections[name]
            if not self.plan.fixed_filter(name):
                return derived.kept(self.value_of, self.plan.units)
            shared = self._kept.get(id(derived.tests))
            if shared is None or shared[1] is not derived.tests:
                shared = self._kept[id(derived.tests)] = (
                    derived.kept(self.value_of, self.plan.units),
                    derived.tests,
                )
            found = self._kept[name] = shared[0]
        return found

    def _current_keys(self):
        """Indexes and the schedule derived from them hold only under the same definitions.
        A commit, a rollback and a restore all advance the plan's version."""
        if self._key_version != self.plan.version:
            self._key_version = self.plan.version
            self._indexes.clear()
            self._stepped.clear()
            self._entries.clear()
            self._keyed.clear()
            self._scheduled = 0
            self._timed = None

    def _index(self, name):
        """The current index of the keys of a keyed read's kept entries (`Collection.index`),
        which the keyed reads of one collection share."""
        self._current_keys()
        found = self._indexes.get(name)
        if found is None:
            keyed = self.plan.collections[name]
            shared = self._indexes.get((id(keyed.keys), id(keyed.tests)))
            if shared is None or shared[1] is not keyed.keys:
                made = keyed.index(self.value_of, self.plan.units, self.kept_of(name))[0]
                shared = self._indexes[(id(keyed.keys), id(keyed.tests))] = (made, keyed.keys)
            found = self._indexes[name] = shared[0]
        return found

    def index_for(self, name):
        """(the index of keys, the kept entries) of a keyed read whose keys the inputs fix, which holds
        for the whole run; None for one whose keys change, whose index is made at each read."""
        if not self.plan.fixed_keys(name):
            return None
        return self._index(name), self.kept_of(name)

    def stepped_of(self, name):
        """The stepped keyed read `name` (`collections.Stepped`), from the keys of its kept entries."""
        self._current_keys()
        if name not in self._stepped:
            keyed = self.plan.collections[name]
            self._stepped[name] = keyed.stepped(self.kept_of(name), self._index(name))
        return self._stepped[name]

    def start(self):
        """{engine name: value at the start} of each input, draw, link, stored value and captured
        request or capacity, with an entry of the trace for each draw."""
        plan = self.plan

        def number(node):
            if node is None:
                return None
            found = _literal(node, plan.units)
            if found is not None:
                return float(found)
            return float(lazily(node, self.value_of, plan.units, 0.0))

        self.bounds, self.scales = {}, {}
        resolving = set()

        def scale_of(name, node):
            if name not in self.scales:
                if name in resolving:
                    raise SimulationError(
                        f'{name}: a comparison scale that reads itself', kind='reads_itself'
                    )
                resolving.add(name)
                try:
                    self.scales[name] = abs(number(node))
                    plan.evaluated({name: self.scales[name]})
                finally:
                    resolving.remove(name)
            return self.scales[name]

        # A floor that reads a declared scale that reads a value evaluates it, once (`floors.Floors`).
        with plan.floors.evaluating(scale_of):
            for name, value in plan.values.items():
                if value.kind == DESCRIBED:
                    self.value_of(name)  # recorded from its value at the start
                if value.kind not in STARTS:
                    if value.scale is not None:
                        scale_of(name, value.scale)
                    continue
                found = self.value_of(name)
                lower = self.range_endpoint(value.lower, number)
                upper = self.range_endpoint(value.upper, number)
                self.scales[name] = None if value.scale is None else scale_of(name, value.scale)
                low, high, initial = self.initial_range(name, lower, upper, found)
                self.bounds[name] = low, high
                if initial != found:
                    self.put(name, initial)
                if (
                    value.given
                    and (lower is not None or upper is not None)
                    and not self.admitted(name, low, high, initial)
                ):
                    raise ConfigurationError(
                        f'{name} = {quantity(plan, name, initial)} is outside its admitted range '
                        f'{span(plan, name, low, high)}'
                    )
        for name in sorted(plan.stocks):
            self.stock_state.open(name, self.env[name], node=plan.values[name].node)
        return {name: found for name, found in self.env.items() if name != 't'}

    def check(self):
        """The errors of the setup that the plan found, and the assertions over inputs: each fails
        the run at its start."""
        plan = self.plan
        if plan.failures:
            raise plan.failures[0]
        for origin, member, node in plan.asserts:
            if not lazily(node, self.value_of, plan.units, 0.0):
                raise SimulationError(
                    f'{origin}: the assertion does not hold{f" for {member}" if member else ""}',
                    kind='assertion',
                )

    def own_scale(self, name):
        """The numerical scale of this quantity in its own dimension."""
        scale = self.scales.get(name)
        if scale is not None:
            return abs(scale)
        unit = self.plan.values[name].unit
        return self.plan.units.scale(unit) if unit else 1.0

    def amount_tolerance(self, name):
        """`atol_factor` times the own scale of a quantity: the absolute tolerance of a stock in an
        integrator (`sparse.py`, `declared.py`) and the tolerance of its history in the record
        (`recorder.tolerance`). It is no band: a value at a bound or a target is tested with the band of
        the value there (`Books.band`, `numerics.on_bound`; tests/architecture/test_numerics.py)."""
        return self.plan.numerics.atol_factor * self.own_scale(name)

    def comparison_band(self, name, a, b):
        return band_width(self.plan.units.comparisons.factor, self.own_scale(name), a, b)

    def admitted(self, name, low, high, value):
        """An input or parameter is inside its declared range up to the comparison band. A number
        that is not finite has no band: outside its range, it is past any band (`start_ranged`)."""
        if low <= value <= high:
            return True
        if not math.isfinite(value):
            return False
        end = low if value < low else high
        return abs(value - end) <= self.comparison_band(name, value, end)

    def start_ranged(self, name, value):
        """The number with which a stored value starts, at the start of the run or of its occurrence. A
        start value is a write with no traffic (`Moment.ranged`): inside its range it is `value`; within
        the band of the value at a bound it is the bound, on which a stock opens exactly
        (`Stocks.open`); past that band it is None, and the run stops. An input and a parameter are
        admitted instead (`admitted`)."""
        bounds = self.bounds[name]
        if not math.isfinite(value) and not bounds[0] <= value <= bounds[1]:
            return None  # past any band
        kept = self.moment.ranged(name, value, bounds)
        if kept is not None and kept != value:
            self.put(name, kept)
            opened = self.stock_state.openings.get(name)
            if opened is not None:
                edge = 1 if value > kept else 0
                self.stock_state.openings[name] = self.stock_state.bounds(name)[edge], opened[1]
        return kept

    def range_endpoint(self, node, fallback):
        """The exact canonical quantity of a literal bound, or its evaluated snapshot."""
        if node is not None and not nodes.names(node):
            exact = self.plan.units.comparisons.literal_value(node)
            if exact is not None:
                return exact
        return fallback(node)

    def initial_range(self, name, lower, upper, value):
        """Form a hard range: two slightly inverted authored ends describe a single point."""
        low = -math.inf if lower is None else float(lower)
        high = math.inf if upper is None else float(upper)
        if low > high:
            point = collapsed_interval(self.plan.units.comparisons.factor, self.own_scale(name), low, high)
            if point is None:
                raise SimulationError(f'{name}: the range [{low}, {high}] is reversed', kind='reversed_range')
            low, band = point
            high = low
            if abs(value - low) <= band:
                value = low
        return low, high, value

    def sizes_of(self, values):
        """The size of each stored number (see the module): of a store that a flow meets, and of one
        that a flow of an occurrence or a move may meet later."""
        plan = self.plan
        stores = [
            name
            for name, value in plan.values.items()
            if value.kind == STATE and not value.boolean and isinstance(values.get(name), int | float)
        ]
        parent = {name: name for name in stores}

        def root(name):
            while parent[name] != name:
                parent[name] = parent[parent[name]]
                name = parent[name]
            return name

        for connection in plan.connections.values():
            if connection.source is not None and connection.sink is not None:
                parent[root(connection.source)] = root(connection.sink)
        largest = {}
        for name in stores:
            largest[root(name)] = max(largest.get(root(name), 0.0), abs(values[name]))
        found = {}
        for name in stores:
            if self.scales[name] is not None:
                found[name] = abs(self.scales[name])
                continue
            unit = plan.values[name].unit
            size = max(plan.units.scale(unit) if unit else 1.0, abs(values[name]), largest[root(name)])
            for bound in self.bounds[name]:
                if math.isfinite(bound):
                    size = max(size, abs(bound))
            found[name] = size
        return found

    # ---- the present ----------------------------------------------------------------------------------

    def definition(self, name, tx=None):
        """The definition visible at this read, including any assignment earlier in its stage."""
        value = self.plan.values.get(name)
        if tx is not None and name in tx.defined:
            written = tx.writes[name]
            return value.redefined(written.node if isinstance(written, Defined) else None)
        return value

    def units_for(self, tx):
        """Use the stage's definitions for literal operands and selected members. A later redefinition
        starts a new cache of literal values; the floors, which no definition changes, are the plan's.
        Committed reads keep the plan's cache."""
        plan = self.plan
        if tx is None or not tx.defined:
            return plan.units
        if tx.units is None:
            units = copy(plan.units)

            def lookup(name):
                return self.definition(name, tx)

            units.comparisons = Comparisons(
                units,
                plan.units.comparisons.factor,
                lambda name: plan.comparison_quantity(name, lookup),
            )
            units.comparisons.floors = plan.units.comparisons.floors
            units.comparisons.concrete_definitions = True
            tx.units = units
        return tx.units

    def value(self, name, t=None, tx=None, *, observations=None, at_keys=False):
        """The value of an engine name now, or at a time t inside the present window of the ways (see
        the module); a stage's writes or a delay's captured bindings (`tx`) first.
        `at_keys`: a read of the step of a way, which
        reads a keyed read at its keys, as a rate does (`_derived`)."""
        t = self.now if t is None else float(t)
        plan = self.plan
        reading = self.reading
        if reading is not None:
            reading.add(name)
        if tx is not None and name in tx.writes:
            value = tx.writes[name]
            if isinstance(value, Unavailable):
                raise ExpressionError(value.reason)
            if isinstance(value, Defined):
                return walked(
                    self._derived(name, t, tx, {}, set(), observations=observations, at_keys=at_keys)
                )
            return value
        found = plan.values.get(name)
        kind = found.kind if found is not None else None
        if reading is not None and (
            kind in (RATE, RESULT) or name in plan.shared or name in plan.stocks or name in self.ways.set_of
        ):
            reading.add(THE_WAYS)
        if (
            t == self.now
            and (kind in (RATE, RESULT) or name in plan.shared)
            and (self.moment.phase in UNSETTLED or isinstance(tx, Delay))
        ):
            if isinstance(tx, Delay) and self.moment.phase in UNSETTLED:
                raise NeedsSettlement
            if self.moment.phase == 'stages' and self.moment.round == 0:
                first = (
                    'its first solve'
                    if kind == RESULT or name.rsplit('.', 1)[0] in plan.solved_flows
                    else 'the flows first settle'
                )
                raise SimulationError(
                    f'{name} is read before {first}: the setup reads it', kind='read_too_early'
                )
            if name in self._published:
                return self.ways.shared_value(name)
            if kind != RESULT:
                return 0.0  # a flow that this round added has not shared yet
        if name == 't':
            return t
        if kind == STATE and name in plan.stocks:
            return self.level(name, t)
        if name in self._written:
            return self._written[name]
        if kind is None and name in plan.draws:
            if reading is not None:
                reading.add(DRAWN)
            return self.chance.draw(name, tx=tx)
        if kind == RATE:
            return self.ways.rate(name, t)
        if kind == RESULT:
            if name not in self.ways.result_of:
                raise SimulationError(f'{name} is read before its first solve', kind='read_too_early')
            return self.ways.result(name, t)
        if kind == CHANGED:
            return self.changed_at(name, tx)
        if kind == DESCRIBED:
            if reading is not None:
                reading.add(plan.described[name][0])  # the value whose distribution it describes
            return self.chance.described(name, tx)
        if kind == FORMULA:
            frozen = self._frozen.get(name)
            if frozen is not None:
                if isinstance(frozen, Unavailable):
                    raise ExpressionError(frozen.reason)
                return frozen
        if kind == FORMULA or name in plan.collections:
            return walked(self._derived(name, t, tx, {}, set(), observations=observations, at_keys=at_keys))
        if name in self.ways.set_of:
            return self.ways.value(name, t)
        try:
            return self._env[name]
        except KeyError:
            raise ExpressionError(f'{name} has no value yet') from None

    def level(self, name, t=None):
        """The level of the stock `name` at time t, now by default: every read of the level of a stock
        comes here (`value`, `present`). A stock has one level, the float of its method
        (docs/design/decisions.md, change 37; `books.py`). Its sources, in this order: the write of a
        store of a set in this round (`written`); at the time of the moment, the level that a contact
        placed (`bound_at`), or the one that the placement of a contact kept (`opening_level`); at the
        time that the timeline accepted, the incoming step of the method of its set, continued to the
        moment that it joins (`Way.incoming_level`), unless a declared solver tries its step there or
        the moment settles; else the trajectory of that method (`Way.level_at`); else the value that
        it holds between moments (`env`)."""
        t = self.now if t is None else float(t)
        if name in self._written:
            return self._written[name]
        way = self.ways.instance_of(name) if name in self.ways.set_of else None
        accepted = (
            way is not None
            and t == self.now == self.accepted
            and way.trial is None
            and self.moment.phase != 'settle'
        )
        if t == self.now and name in self.bound_at:
            level = self.bound_at[name]
        elif (kept := self.opening_level(name, t)) is not None:
            level = kept
        elif accepted:
            level = way.incoming_level(name, t)
        elif way is not None:
            return way.level_at(name, t)
        else:
            try:
                return self._env[name]
            except KeyError:
                raise ExpressionError(f'{name} has no value yet') from None
        return level

    def opening_level(self, name, t):
        """The level that the arrival of this moment kept for the stock `name`, for a read at the time
        t, or None: the level of its method where two targets of the stock met (`Books.place`), and
        each accepted level of a restored arrival (`saved.restore`). The table has the time of its
        arrival (`_arrive`), and no read at another time takes it: at a later moment the stock has
        the level of its method there, and so it has in a trial of a way ahead of the run (`trial`).
        It serves the opening stages of its moment, and ends where the arrival is committed
        (`finish_arrival`)."""
        at, levels = self.opening
        return levels.get(name) if t == at == self.now else None

    def _is_derived(self, name, tx):
        """Whether a value is computed from others where it is read: a formula (not frozen), a
        reduction, a keyed or a dynamic read, or a calculation that a stage gave it."""
        if tx is not None and name in tx.writes:
            return isinstance(tx.writes[name], Defined)
        if name in self.plan.shared and (self.moment.phase in UNSETTLED or isinstance(tx, Delay)):
            return False
        if name in self.plan.collections:
            return True
        found = self.plan.values.get(name)
        return found is not None and found.kind == FORMULA and name not in self._frozen

    def in_region(self, name, t, region):
        """Read a calculation on the branches selected for its segment."""
        found = self.plan.values.get(name)
        if (
            name in region.defined
            or name in self.plan.collections
            or (found is not None and found.kind == FORMULA and name not in self._frozen)
        ):
            return walked(self._derived(name, t, None, {}, set(), region))
        return self.value(name, t)

    def _derived(
        self, name, t, tx, known, waiting, region=None, observations=None, sided=None, at_keys=False
    ):
        """The value of a derived value (`_is_derived`) at time t, as a computation of `fold.walked`
        (re-audit 15): what it reads is read as its evaluation asks for it (`reads.py`), and each
        derived value among those that this read has not computed yet (`known`) is computed first,
        on the driver's stack, after which it is evaluated again with the reads that it made kept.
        A reduction, and a dynamic read of every member, asks for all its derived entries at once.
        `known` keeps each derived value of one read of the present, or the error that it raised,
        which a read of it raises again; a value that waits for itself (`waiting`) reads itself.

        A rate that a way that moves reads on the sides of its switches, and a rate that reads a keyed
        read by the time (`_sides_of`), is read on the sides in force (`sided`): what it reads through
        formulas, reductions and keyed reads is read on them too, apart from what the read reads with
        the comparison bands, so it has its own `known` and `waiting`. A way that reads its own rates
        on its region (`region`, `in_region`) reads none. The step of a way reads what it reads at its
        keys (`at_keys`), as a rate does: on no side, where it is no rate that reads sides."""
        if region is None and sided is None:
            sided = self._sides_of(name, t, tx)
            if sided is None and at_keys:
                sided = _Sided({}, False)
            if sided is not None:
                return (yield self._derived(name, t, tx, {}, set(), None, observations, sided))
        own = {}

        def read(each):
            found = own.get(each, _MISSING)
            if found is not _MISSING:
                return found
            if self._is_derived(each, tx) or (region is not None and each in region.defined):
                if each not in known:
                    raise Pending(each)
                found = known[each]
                if isinstance(found, _Failed):
                    raise found.problem
            else:
                found = self.value(each, t, tx)
            own[each] = found
            return found

        take = read
        if observations is not None:
            asked = observations.setdefault(name, {})

            def take(each):
                asked[each] = None
                return read(each)

        waiting.add(name)
        while True:
            try:
                found = self._evaluated(name, t, tx, take, known, region, sided)
            except Pending as pending:
                for each in pending.names:
                    if each in known:
                        continue
                    if each in waiting:
                        raise SimulationError(
                            f'{each}: a value that reads itself at t = {digits(t)} h', kind='reads_itself'
                        ) from None
                    try:
                        known[each] = yield self._derived(
                            each, t, tx, known, waiting, region, observations, sided
                        )
                    except Exception as problem:  # raised where the evaluation reads it, as a call raises
                        if isinstance(problem, InternalFault):  # a fault of the engine leaves now
                            raise
                        known[each] = _Failed(problem)
                continue
            waiting.discard(name)
            return found

    def _evaluated(self, name, t, tx, read, known, region, sided=None):
        """One evaluation of a derived value from `read` (`_derived`), on the sides in force of a rate
        (`sided`); a reduction or a dynamic read of every member first asks for those of its entries
        that this read has not computed."""
        plan = self.plan
        if tx is None or not tx.defined:
            units, value = plan.units, plan.values[name]
        else:
            units, value = self.units_for(tx), self.definition(name, tx)
        if sided is not None:
            units = sided.units(units)
        if value.kind == FORMULA or (region is not None and name in region.defined):
            node = value.node if region is None else region.expression(value.node)
            return read(node.name) if isinstance(node, nodes.Ref) else lazily(node, read, units, t)
        collection = plan.collections[name]
        held = region.keyed(name) if region is not None else UNHELD  # the entry of its segment
        if region is None and sided is None and self.held_entries is not None:
            held = self.held_entries.get(name, UNHELD)  # the entry that a prediction holds
        if held is None:
            # Below its first key on its segment: it has no value (docs/language/values-and-types.md, "Keys").
            raise none_selected(collection, read, units, t)
        if held is not UNHELD:
            return read(held)
        # A read by the time over keys that the inputs fix (`Plan.stepped`) selects its entry at its key
        # times, with no band, in a rate (`sided`) and in the step of a way (`region`), as the step
        # does; any other read compares the time with its keys with their band, as a formula that is no
        # rate does (docs/language/numerics.md, "The band rule"). A definition in this stage
        # can already have changed a key before the commit advances the version.
        fresh = tx is not None and bool(tx.writes) and (bool(tx.defined) or not plan.stepped(name))
        at_keys = sided is not None or region is not None
        if isinstance(tx, Delay) and collection.source in tx.members:
            held = tx.members[collection.source]
            members = Members(plan.members(collection.source).prefix(held) if isinstance(held, int) else held)
        else:
            members = collection.present(self, read, units, fresh=fresh, at_keys=at_keys)
        self._ask(collection.asked(members, plan), tx, known)
        return collection.value(read, units, t, members, plan, at_keys)

    def _ask(self, names, tx, known):
        """Raise `Pending` for the derived names among `names` that the read in progress has not
        computed (`known`): a computation that reads them all asks for them at once, so a reduction
        over thousands of formulas is evaluated once, not once for each."""
        missing = [name for name in dict.fromkeys(names) if name not in known and self._is_derived(name, tx)]
        if missing:
            raise Pending(*missing)

    def _sides_of(self, name, t, tx=None):
        """The sides that the step in force at time t reads in the rate `name`, for a read of the run
        (`_Sided`), or None: a request or a capacity that a way that moves reads on the sides of its
        switches (`Ways.rater`, `Way.rated`) gives at each time the value that the step of the way uses
        then, as the record does (docs/language/numerics.md, "The band rule"). Inside the band of a
        switch, it reads the side that the way holds (`MovingTransfers.held_switches`): the side of its
        segment between moments; at a moment, after the moment decides its sides (its settling), the
        side that it decided; in the opening stages of a moment, before that, the side that the step into
        the moment held, which meets the switch where the value gets there (change 47): from the root on,
        the side to which it crosses. Out of the band, and for a switch that the way holds on no side, it
        reads as a formula does. What the read gives changes where a way decides (`THE_WAYS`). A rate,
        on any method, reads a keyed read by the time at its key times, and a keyed read of members
        that change in a run by their natural keys with no band, as its step does, also after the
        writes of a stage (`Plan.reads_at_keys`, `_evaluated`)."""
        if isinstance(tx, Delay) and name in tx.defined:
            # A sibling may have replaced the rate or one of its dependencies. The captured
            # formula keeps the incoming step's decisions, including exact keys with no switches.
            captured = tx.rate_sides.get(name)
            return None if captured is None else _Sided(*captured)
        plan = self.plan
        found = plan.values.get(name)
        if found is None or found.kind != FORMULA or name in self._frozen or not plan.is_rate(name):
            return None
        way = self.ways.rater(name)
        sides = {} if way is None else way.held_switches()
        if sides:
            if self.reading is not None:
                self.reading.add(THE_WAYS)
            return _Sided(sides, self.arriving and t == self.now and self.moment.phase == 'stages')
        expanded = plan.expanded(name)
        known = self._at_keys.get(name)
        if known is None or known[0] is not expanded:
            known = self._at_keys[name] = (expanded, plan.reads_at_keys(name, expanded))
        if known[1]:
            # A rate that reads a keyed read at its keys, on any method: on no side (`_evaluated`).
            return _Sided(sides, False)
        return None

    def held(self, name):
        """The value now of a name that holds between moments (an input, a parameter of a set), as the
        step of a way reads it (`value`, `at_keys`)."""
        return self.value(name, at_keys=True)

    def initial(self, node):
        """Capture a literal directly (including an omitted capacity's no-limit value), or evaluate
        its expression in the current scope."""
        found = _literal(node, self.plan.units)
        return self.truth(node) if found is None else found

    def truth(self, node, tx=None):
        """The value of a node over engine names now, through a stage's own writes. Each name is read
        when the evaluation asks for it, so a branch that is not taken executes no draw (`reads.py`)."""
        return lazily(node, lambda read: self.value(read, tx=tx), self.units_for(tx), self.now)

    def changed_at(self, name, tx=None):
        """The time at which a stored value last changed at a commit: of a write of this stage that
        differs from the committed value, now (R-A2-08); else of its last change, or its start."""
        stored = self.plan.changed[name]
        if tx is not None and stored in tx.writes and tx.writes[stored] != self.value(stored):
            return float(self.now)
        if self.reading is not None:
            self.reading.add(stored)  # its changes are stamped with its name (`_changed_now`)
        found = self._changes.get(stored)
        return found[-1] if found else self.changed_start(stored)

    def changed_start(self, stored):
        """The time from which a stored value exists: 0, or the start of its occurrence."""
        owner = self.plan.occurrence_of(stored)
        if owner is None:
            return 0.0
        if self.reading is not None:
            self.reading.add(f'{owner}.started')
        return float(self._env[f'{owner}.started'])

    # ---- what a moment changes ---------------------------------------------------------------------

    def present(self, name):
        """The published value of a stage or checkpoint: of a stock, its level now (`level`)."""
        if name in self.plan.stocks:
            return self.level(name)
        if name in self._written:
            return self._written[name]
        if name in self._published:
            return self.ways.shared_value(name)
        return self._env.get(name)

    def write(self, name, value, edit=False):
        """A commit writes a value: a store of a set waits for the settling, any other value holds
        it from now on. A definition (`Defined`), and a number in place of a request's or a
        capacity's formula, changes what the value is from now on (`define`). A write of the value
        that is there changes nothing: no reader of the value reads it again, and its history does
        not change. An `edit` at a stop is the action of a caller, and the engine calculates the rates
        that depend on the value again, also where the edit gives the value that is there
        (docs/language/events.md, "Edits"; `checkpoints.Breaks.apply`)."""
        plan = self.plan
        found = plan.values.get(name)  # none for a distribution-valued value
        if isinstance(value, Defined) or (found is not None and found.kind == FORMULA):
            self.define(name, value.node if isinstance(value, Defined) else None)
            if isinstance(value, Defined):
                return
        if name in plan.stocks:
            before = self.level(name)
            changed = before != value
            if changed and name in self.ways.set_of:
                self.books.jump(name, value - before)  # a write, which no leg moved
        else:
            changed = self._env.get(name, _MISSING) != value
        if not (changed or edit):
            return  # the value that is there: the write changes nothing, and no set is built again for it
        if name in self.ways.set_of:
            self._written[name] = value
            self._stamp(name)
        else:
            self.put(name, value)
            self.recorder.add(name, self.now, value, 0.0)
        self.changed.add(name)
        for described in plan.described_of.get(name, ()):
            # A distribution that a stage replaced has a new mean and standard deviation.
            self.recorder.add(described, self.now, self.chance.described(described), 0.0)
            self.changed.add(described)
        if changed:
            # `elapsed` restarts at a commit that changes the value.
            self._changed_now(name)
            if name in plan.changed_of:
                self.changed.add(plan.changed_of[name])
        found = plan.values.get(name)
        owner = found.key.owner if found is not None and found.key is not None else ''
        if '#' in owner:
            receiver, event = owner.rsplit('#', 1)[0].rsplit('.', 1)
            self.changed.add(('occurrences', receiver, event))
        for end in plan.setting_ends(name):
            self.changed.add(('flows', *end))

    # ---- the doors of the values of the run ----------------------------------------------------
    #
    # The tables of the values of the run are its own (`_env`, `_frozen`, `_changes`, `_written`,
    # `_published`), and they change in the doors below, in `write` and in `settled`, and in no other
    # function (`tests/architecture/test_state.py`). Each door stamps the name that takes a value, or
    # grows the version of the ways where the published answers change (`share`). A reader gets a view
    # of each table (`env`, `frozen`, `changes`, `written`, `published`), which no write passes: a
    # write outside a door raises, whatever name the table has there.

    def _tables(self, env, frozen, changes, written, published):
        """The tables of the values of the run, whole, and the view of each that a reader gets: where
        the run is made, where a restore loads a checkpoint (`load_values`) and where a projection
        copies them (`projected`)."""
        self._env, self._frozen, self._changes = env, frozen, changes
        self._written, self._published = written, published
        self._views = (
            MappingProxyType(env),
            MappingProxyType(frozen),
            _Times(changes),
            MappingProxyType(written),
            MappingProxyType(published),
        )

    @property
    def env(self):
        """The values that the run holds between moments, to read (`put`)."""
        return self._views[0]

    @property
    def frozen(self):
        """The values of the formulas of the finished occurrences, to read (`freeze`)."""
        return self._views[1]

    @property
    def changes(self):
        """The times of the commits that changed each stored value, to read (`_changed_now`): the
        times of a value are a tuple."""
        return self._views[2]

    @property
    def written(self):
        """The writes of the commits of this round to the stores of the sets, to read (`write`)."""
        return self._views[3]

    @property
    def published(self):
        """The plain answers of the last sharing, to read (`share`)."""
        return self._views[4]

    def _stamp(self, name):
        """A name takes a value: what was found from its value before is found again (`stamps`)."""
        self.stamped += 1
        self.stamps[name] = self.stamped

    def put(self, name, value):
        """The run holds `value` for `name` from now on (`env`): a value of the start, a value of an
        occurrence at its entry, a capture of a firing, the opening of a stock, a write of a commit."""
        self._env[name] = value
        self._stamp(name)

    def freeze(self, name, value):
        """A formula of an occurrence that finished holds `value` from now on (`frozen`), which can
        be `Unavailable` (D7)."""
        self._frozen[name] = value
        self._stamp(name)

    def _changed_now(self, name):
        """A commit changed the stored value `name` at the time of the run (`changes`): `elapsed`
        starts again there."""
        self._changes.setdefault(name, []).append(self.now)
        self._stamp(name)

    def share(self, answers):
        """The ways give the reads of the run `answers` (`published`): an instance that publishes
        (`Way.publish`), a flow that leaves (`flow_left`). What a read of a rate or a result gives
        changes, so the version of the ways grows (`Ways.changed`): no kept read of a round gives an
        answer of before."""
        self._published.update(answers)
        self.ways.changed()

    def savepoint(self, names):
        """What a commit of the values `names` can change of the tables of the run, for `take_back`
        (`moment._Savepoint`): the value of each that `env` and `written` hold, and how many times of
        change `changes` holds for each."""
        return (
            tuple(names),
            {name: self._env[name] for name in names if name in self._env},
            {name: self._written[name] for name in names if name in self._written},
            {name: len(self._changes[name]) if name in self._changes else None for name in names},
        )

    def take_back(self, kept):
        """A commit failed (`moment._Savepoint.discard`): each value that it wrote has again in
        `env`, `written` and `changes` what `savepoint` kept (`kept`), and its name is stamped."""
        names, env, written, counts = kept
        for table, before in ((self._env, env), (self._written, written)):
            for name in names:
                table.pop(name, None)
            table.update(before)
        for name, count in counts.items():
            if count is None:
                self._changes.pop(name, None)
            elif name in self._changes:
                del self._changes[name][count:]
        for name in names:
            self._stamp(name)

    def load_values(self, env, frozen, changes, written, published):
        """The tables of the values of a checkpoint (`saved.py`), whole. The stamps start again:
        the run holds nothing that it found from a value before."""
        self._tables({'t': self.now, **env}, frozen, changes, written, published)
        self.stamped, self.stamps = 0, {}

    def projected(self):
        """A copy of the run for the projection of a checkpoint (`saved.at_stop`): it shares the rest
        of the run, and holds a copy of each table of the values and of the stamps, so that what the
        projection writes reaches no table of the run."""
        projected = copy(self)
        projected._tables(
            dict(self._env),
            dict(self._frozen),
            {name: list(times) for name, times in self._changes.items()},
            dict(self._written),
            dict(self._published),
        )
        projected.stamps = dict(self.stamps)
        return projected

    def define(self, name, node):
        """A commit gives a value a new definition: a formula's node, or None for a captured number
        in place of a formula (`RunPlan.define`). What reads the value is touched, so the sets that read
        it are built again and read it so; a record of some keys keeps what the new one reads."""
        plan = self.plan
        plan.define(name, node, self.now, plan.start_of(name))
        self.changed.add(name)
        self.recorder.binding_changed(name, self.now)
        self.recorder.refresh_needed()
        owner = plan.occurrence_of(name)
        if owner is not None:
            receiver, event = owner.rsplit('#', 1)[0].rsplit('.', 1)
            self.changed.add(('occurrences', receiver, event))
        for end in plan.setting_ends(name):
            self.changed.add(('flows', *end))

    def hold(self, store, value):
        """A store that no flow meets any more holds its value."""
        self.put(store, value)
        self.books.held(store)
        self.recorder.add(store, self.now, value, 0.0)

    def opened(self, changes):
        """What a start of an occurrence opened of what the plan held before, among the `changes` that
        its declaration named (`OPENED` in `RunPlan.structure`): a capacity of a flow, a route or a leg,
        or a capacity or a setting of an endpoint, that a statement of its event sets through a
        parameter that names a member. A capacity takes its value of no limit and its range, which has
        no ends, as the start of a run gives them where the plan opens it before the run
        (`Plan._open_capacities`, `start`). The settling makes again the set of the flow or of the
        store, which then reads the setting as the set of such a run does: a write of it changes the
        set."""
        plan = self.plan
        for what, about in changes:
            if what != OPENED:
                continue
            if isinstance(about, str):  # a flow, a route, or a leg, which is in the set of its flow
                found = plan.flows.get(about) or plan.connections[about]
                capacity, holder = found.capacity, about if about in plan.flows else about.rsplit('.', 1)[0]
            else:  # an endpoint (store, side)
                capacity, holder = plan.ends[about].capacity, about[0]
            if capacity is not None and capacity not in self.env:
                low, high, value = self.initial_range(
                    capacity, None, None, self.initial(plan.values[capacity].node)
                )
                self.bounds[capacity] = low, high
                self.put(capacity, value)
                self.recorder.add(capacity, self.now, value, 0.0)
            self.changed.add(holder)

    def flow_joins(self, flow):
        """A flow of an occurrence joins its endpoints' collections; the settling builds its set."""
        self.joined.append(flow)
        self._present(flow, True)

    def flow_leaves(self, flow):
        """A flow of a finished occurrence leaves its endpoints' collections, all together."""
        self.left.append(flow)
        self._present(flow, False)

    def _present(self, flow, joins):
        for (store, side), before in self.plan.present(flow, joins):
            if store in self.ways.set_of and (store, side) not in self.stock_state.ends:
                self.stock_state.ends[store, side] = before
            self.changed.add(('flows', store, side))

    def flow_left(self, flow):
        """Record zero for the departing flow's rate or fraction from this time on, and publish it
        (`share`)."""
        found = self.plan.flows[flow]
        name = f'{flow}.served_fraction' if found.kind == LEGS else f'{flow}.actual_rate'
        answers = {name: 0.0}
        for connection in found.connections:
            answers[f'{connection.name}.actual_rate'] = 0.0
            for side, store in zip(('outflow', 'inflow'), (connection.source, connection.sink)):
                if store is not None and not self.plan.incident(store, side):
                    answers[f'{store}.{side}.actual_rate'] = 0.0
        self.share(answers)
        self.recorder.add(name, self.now, 0.0, 0.0)

    def changed_names(self):
        """The names that the settling must rebuild: the written and moving stores, rates and
        settings, and the reads of any collection whose membership or fields changed."""
        return self.names_for(self.changed) | self.written.keys() | self.moved

    def names_for(self, changes):
        """Resolve written names and collection sources through the current dependency index."""
        names = {item for item in changes if isinstance(item, str)}
        sources = {item for item in changes if isinstance(item, tuple)}
        if sources:
            collections = self.plan.collections
            if self._sources[0] != len(collections):  # the plan names reads as the run reads them
                index = {}
                for name, found in collections.items():
                    if found.dynamic:
                        index.setdefault(found.source, []).append(name)
                self._sources = (len(collections), index)
            names.update(name for source in sources for name in self._sources[1].get(source, ()))
        return names

    def settled(self):
        """The changes of a round are settled. Each store that a commit wrote (`written`) has the
        level of its set from now on, and its name is stamped."""
        for name in self._written:
            self._stamp(name)
        self._written.clear()
        self.joined.clear()
        self.left.clear()
        self.changed.clear()
        self.moved.clear()

    # ---- the run ----------------------------------------------------------------------------------

    def prepare(self):
        """The start of every run: the values at the start, the checks of the setup, the size and the
        bounds of each store, and the tolerances that the record keeps. Gives the values at the start,
        each stored number within its range (`start_ranged`).
        No set starts here: every set waits for the settling of the setup's commit, where the flows
        first settle, so that what local sharing has no answer for (a ring of stores) fails there, from
        the state that the setup leaves, as the oracle has it. A reader of the run at its start starts
        the sets itself (`napkin/engine/field.py`, `at_start`)."""
        plan = self.plan
        values = self.start()
        self.recorder.constants = values
        self.check()
        outside = []
        for name, value in plan.values.items():
            found = values.get(name)
            if value.kind == STATE and not value.boolean and isinstance(found, float | int):
                kept = self.start_ranged(name, found)
                if kept is None:
                    outside.append(name)
                else:
                    values[name] = kept
        if outside:
            raise SimulationError(f'State bounds violated: {outside}', kind='outside_range')
        self.sizes = self.sizes_of(values)
        for name in self.sizes:
            self.recorder.tolerance[name] = self.amount_tolerance(name)
        for flow in plan.flows.values():
            self.tolerate(flow)
        self.started = True
        self.waiting = list(plan.sets)
        return values

    def tolerate(self, flow):
        """The error allowance of the delivered value that the record fits, in its own units."""
        property = 'served_fraction' if flow.kind == LEGS else 'actual_rate'
        name = f'{flow.name}.{property}'
        self.recorder.tolerance[name] = self.plan.numerics.atol_factor * self.own_scale(name)

    def run(self):
        """The record of the run: to the horizon, or to the failure that stopped it; or the checkpoint
        of a breakpoint that stopped it (`checkpoints.py`), which holds the record so far."""
        return self._go(self._start)

    def resume(self):
        """Go on in place past the breakpoint that stopped the run: the stage that stopped runs again
        from its start with the draws that it made, and the edits made at its stops, and commits once
        (`checkpoints.py`). Return the completed record or the next checkpoint. After an unedited
        stop, the run makes the same decisions in the same order, and its values agree within the
        limits in `docs/language/numerics.md`, "Reproducibility"."""
        if self.checkpoint is None:
            raise CheckpointError('the run waits at no stop')
        self.breaks.passing, self.checkpoint = self.checkpoint.stop.hit, None
        return self._go(self._resume)

    def edit(self, target, value):
        """Edit a stored value at the stop where the run waits (`checkpoint.Checkpoint.edit`), in
        place; gives the checkpoint with the edit, which a fresh process resumes as this run goes on."""
        if self.checkpoint is None:
            raise CheckpointError('the run waits at no stop')
        checkpoint = self.checkpoint.edit(target, value)
        self.breaks.edit(checkpoint)
        self.checkpoint = checkpoint
        return checkpoint

    @classmethod
    def restored(cls, plan, checkpoint):
        """The run of a plan that a checkpoint stopped, made again from its saved state (`saved.py`),
        waiting at its stop: `resume` goes on, `edit` edits."""
        made = cls(plan, checkpoint.breakpoints)
        restore(made, checkpoint.saved)
        made.breaks.restored(checkpoint)
        made.checkpoint = checkpoint
        return made

    def _start(self):
        self.prepare()
        self.moment.setup()

    def _resume(self):
        self.moment.resume()

    def _go(self, begin):
        try:
            begin()
            self.loop()
        except HistoryFull as full:
            return full.record
        except Stopped as stopped:
            # The draws that the stopped stage made are in the trace: the stage that runs again keeps them.
            self.chance.kept = {(site, owner) for site, owner, _ in self.chance.made}
            self.checkpoint = self.breaks.checkpoint(stopped.stop)
            return self.checkpoint
        except (*FAILURES, InternalFault) as problem:
            # A fault of the engine stops the run here, as a failure of the kind `internal`: no
            # handler of the engine takes it but the boundary of a run (`failures.InternalFault`).
            found = getattr(problem, 'details', {})
            fields = ('violations', 'placements', 'solve', 'step')
            details = {field: found[field] for field in fields if field in found}
            failure = self.recorder.failure(self.now, str(problem), kind=kind_of(problem), **details)
            try:
                if self.arriving and self.moment.phase == 'stages':
                    self.finish_arrival()
                if 'placements' in details:
                    # A contact that misses its targets (`contact_residue`) rejects the entire batch.
                    # Publish the accepted incoming levels and keep any outgoing stage unrun.
                    self.bound_at.clear()
                    self.accepted = self.now
                    self.ways.cut(self.now)
                self.ways.record_accepted(self.now)
                return self.recorder.record(self.now, failure)
            except FAILURES:
                # The record cannot make the histories to the failure: the commit of the arrival or
                # of the cut there meets a failure of its own, or the record orders its values and
                # finds the failure again (a formula that reads itself through a key, `Plan.ordered`).
                # The boundary of a run gives a record, never the failure.
                return alone(self.plan.configuration, failure)
        return self.recorder.record(self.plan.horizon)

    def loop(self):
        """Moment after moment to the horizon, which is a moment too: the first moment at which it is
        due (`moment.Clock`)."""
        horizon = self.plan.horizon
        while self.now < horizon:
            arrival = self.next_moment()
            if arrival.arrives and self.saved_arrival is None:
                self.ways.accept_incoming(arrival.at)
                self.books.step(arrival.at)
            self.recorder.boundary(arrival.at)
            self.moment.at(arrival)
        self.ways.finish(horizon, not self.bare)

    def stand_at(self, t):
        """The run stands at time t, which it accepted: where the next event of a way settles
        (`_settle_event`), where a restore puts it (`saved.restore`), and where a flow that a
        finished occurrence forbids stops it (`Occurrences._violation`)."""
        self.now = self.accepted = t

    @contextmanager
    def holding(self, entries):
        """A prediction of a watched condition (`Triggers._held`): each keyed read of `entries` reads the
        entry that it gives, which it selects now, at each time that the prediction reads, as the step of
        a way reads the entry of its segment (`_evaluated`); a rate and a way read theirs. The prediction
        holds where the entries hold: each key of the read is a comparison of the prediction, and where
        the key changes its answer, the run makes a moment (`Triggers._found`). None holds none."""
        held, self.held_entries = self.held_entries, entries
        try:
            yield
        finally:
            self.held_entries = held

    @contextmanager
    def trial(self, t):
        """A trial of a way at time t, ahead of the run: a step that its integration tries
        (`Sparse._prepare_step`, `MovingDeclared._next`). What the trial reads reads at t, as a read
        of the run at its time does (`value`, `level`); after the trial, whatever it did, the run
        stands where it stood. Only run.py moves the time of the run."""
        now, self.now = self.now, t
        try:
            yield
        finally:
            self.now = now

    def discrete(self):
        """The next time after now at which a stage is due, a trigger rearms or a keyed read by the
        time changes, or the horizon. What the watched conditions read is found again here, after the
        rounds of a moment (`Triggers.banded`)."""
        self.triggers.banded(again=True)
        found = [self.plan.horizon, self.occurrences.next_due(), self.triggers.next_timer()]
        found += [at for at in self.key_times() if at > self.now]
        return min(at for at in found if at is not None)

    def key_times(self):
        """The times inside the run at which a keyed read by the time that the run reads changes: its
        key times (`_keyed_at`), where a rate and the step of a way read it, and, of each one that a
        watched condition reads through formulas that are no rates (`Triggers.banded`), the entry of
        the time into the band of each key time (`band_entries`), where that condition reads it change
        (docs/language/numerics.md, "The band rule")."""
        banded = self.triggers.banded()
        keyed = self._keyed_at()
        if self._timed is None or self._timed[0] != banded:
            times = set(keyed)
            for name in banded:
                times.update(self.band_entries(name))
            self._timed = (banded, sorted(times))
        return self._timed[1]

    def band_entries(self, name):
        """Where the time enters the band of each key of the keyed read by the time `name` over keys
        that the inputs fix (`collections.band_entry`), inside the run, where that band lasts more than
        the crossing tolerance: a read that is no rate selects the entry of a key from there
        (`_evaluated`). A key whose band lasts no more changes at the key time itself, as the time
        does."""
        self._current_keys()
        found = self._entries.get(name)
        if found is None:
            keyed, units = self.plan.collections[name], self.plan.units
            index, entries = self._index(name), self.kept_of(name)
            times = set()
            for j, k in enumerate(entries):
                at = float(index.keys[j])
                entry = band_entry(units, keyed.key, key_node(keyed.keys[k]), at)
                if 0 < entry <= self.plan.horizon and self.clock.reach(entry) < at:
                    times.add(entry)
            found = self._entries[name] = tuple(times)
        return found

    def keyed_changes(self, t):
        """The keyed reads by the time whose value changes at time t."""
        return self._keyed_at().get(t, ())

    def _keyed_at(self):
        """Key times of all stepped reads, including any added by new occurrences."""
        self._current_keys()
        collections = self.plan.collections
        added = len(collections) - self._scheduled
        if added:
            for name in reversed(list(islice(reversed(collections), added))):
                collection = collections[name]
                if collection.indexed and self.plan.stepped(name):
                    for at in self.stepped_of(name).times.tolist():
                        if 0 < at <= self.plan.horizon:
                            self._keyed.setdefault(float(at), []).append(name)
            self._scheduled += added
            self._timed = None
        return self._keyed

    def next_moment(self):
        """Run the ways to the next moment and give what they reach there (`moment.Arrival`). The next
        event of the ways (`Ways.peek`) that comes before the moment settles in its own instance
        (`_settle_event`), and the run goes on, unless a set or a condition outside the instance reads
        what it changed: then the event is the moment. Else the moment is the known one or the event's
        (`_moment`), with the contacts that join it (`_group`), and the ways arrive there (`_arrive`)."""
        before = self.now
        limit = float(self.discrete())
        self.limit = self.clock.reach(limit)
        while True:
            at, instance = self.ways.peek()
            at = float(at)
            contact = float(self.triggers.next_contact())
            moment, independent, levels = self._moment(at, instance, self._known_moment(limit, contact))
            if at < moment and (
                not self.clock.within(at, moment) or not any(instance.timing_events(self.clock.reach(moment)))
            ):
                arrival = self._settle_event(at, instance, levels)
                if arrival is not None:
                    return arrival
                continue
            return self._arrive(*self._group(moment, independent), before, contact)

    def _known_moment(self, limit, contact):
        """The next moment that the run knows: the earlier of `limit` (the next stage, timer or key time,
        `discrete`) and the next predicted contact. A known moment due at the contact is one moment with
        it (`moment.Clock`), at the time that the run knows exactly: the contact holds there within its
        tolerance."""
        if contact < limit and self.clock.within(contact, limit):
            return limit
        return min(limit, contact)

    def _moment(self, at, instance, moment):
        """(the moment, whether the ways are independent of the event that comes first in them, the
        levels at which the operands of its switches cross) for the next event of the ways, at `at` in
        `instance`, and the known moment `moment`. An event apart from the moment of an instance with no
        stores is the moment: a switch in an output rate ends its suppliers' incoming segments there. Else
        it can anchor an authored clock that another physical root meets (`Ways.coalesced_clock`), and it
        is the moment where a switch of its crosses the level of a store outside the instance."""
        levels = Placements()
        if not (at < moment and not self.clock.within(at, moment)):
            return moment, True, levels
        if not instance.stores and any(instance.timing_events(at)):
            return at, False, levels
        coalesced = self.ways.coalesced_clock(at, instance)
        if coalesced is not None:
            moment = coalesced
        if at < moment and not self.clock.within(at, moment):
            # An internal switch settles its own stores. A correction to a supplier
            # requires all of its readers to re-share at this event.
            for located, pair in instance.crossed_operands(at, at):
                self.triggers.anchor(levels, *pair, at, located)
            if any(
                name not in instance.stores and self.value(name, at) != level
                for name, level in levels.items()
            ):
                return at, False, levels
        return moment, True, levels

    def _settle_event(self, at, instance, levels):
        """The instance steps through its event at `at`, before the moment, with the stores of `levels`
        placed, and settles it in its own set. Gives the moment there (no stage is due at its time:
        nothing arrives) where a set outside the instance or a watched condition reads what changed;
        else None, and the predictions that read it are made again."""
        # A flow at a store of a finished occurrence carries no rate up to the event.
        self.occurrences.carried(self.now, at)
        self.stand_at(at)
        self.hold_sides(at)
        self.hold_approaches(at)
        through = self.clock.reach(at)
        apart = min(instance.separate_contacts(at, through), default=math.inf)
        if apart <= through:
            through = math.nextafter(apart, -math.inf)
        _, faces = contact_batch(self.bounds, instance.contacts_at(at, through))
        faces.include(levels)
        if faces:
            levels = self.books.place(faces, at)[0]
        stores, rates, jumped = instance.step(levels) if levels else instance.step()
        self.ways.stepped(instance)
        self.recorder.boundary(at, internal=True)
        changed = set(stores) | set(rates)
        readers = self.ways.touched_outside(changed if jumped else rates, instance)
        if not jumped:
            readers -= self.ways.followers  # these sets follow each smooth step of their suppliers
        if readers or (jumped and self.triggers.reads_any(changed)):
            # The event is the moment: its first settling decides each way and samples its answers
            # there (`Moment.settle`), before a condition reads them.
            aligned = self.ways.observe(at)
            return Arrival(at, changed | aligned, self.ways.switched(at), arrives=False)
        flows = [name.rsplit('.', 1)[0] for name in rates if name.rsplit('.', 1)[0] in self.plan.flows]
        if jumped and flows and not self.ways.moving(self.ways.set_of[flows[0]]):
            self.ways.publish(instance, at, flows=flows)
        self.ahead(changed)
        return None

    def ahead(self, changed=None):
        """Between two moments, where the run stands: each way has its next step (`Ways.make_next`),
        then the predictions are made from what holds (`triggers.py`). After a moment, where every
        way stood, each way finds its next event again and every condition is predicted; after an
        event that settled in its instance (`changed`: what it changed), the ways with no next step
        make it, and the conditions that read what changed are predicted again. No other place makes
        a step, so a prediction and the next event of the ways only read. At the horizon no moment
        follows: no way makes a step past it, and no condition is predicted."""
        if not self.now < self.plan.horizon:
            return
        if changed is None:
            self.ways.requeue()
        self.ways.make_next()
        if changed is None:
            self.triggers.predict_all()
        else:
            self.triggers.predict(changed)

    def _group(self, moment, independent):
        """The contacts that join the moment, by the clock's rule (`moment.Clock`): a contact inside its
        band that cannot join it (`separate_contacts`) comes first, and the earliest such is the moment
        instead. Gives (the moment, whether the ways are independent of it, the far edge of its band,
        the cutoff of each way whose contacts in the band end before a separate one, the moment that
        was first proposed)."""
        proposed = moment
        while True:
            threshold = self.clock.reach(moment)
            if moment < proposed:
                # An independent clock sits at the proposed later moment. After
                # separating an earlier stock, leave that clock and its stage there.
                threshold = min(threshold, math.nextafter(proposed, -math.inf))
            cutoffs = {}
            earlier = [at for at in self.triggers.separate_contacts(moment, threshold) if at < moment]
            if independent:
                for way in self.ways.instances:
                    if way.looks_ahead:
                        way.lookahead(moment, threshold)
                    first = min(way.separate_contacts(moment, threshold), default=math.inf)
                    if first < moment:
                        earlier.append(first)
                    elif first <= threshold:
                        cutoffs[way] = math.nextafter(first, -math.inf)
            if not earlier:
                return moment, independent, threshold, cutoffs, proposed
            moment, independent = min(earlier), True

    def _arrive(self, moment, independent, through, cutoffs, proposed, before, contact):
        """The ways arrive at the moment that `_group` gave: the contacts that join it (`contact_batch`)
        and the stores that they and the switches that cross there put on their levels (`Books.place`),
        which the state of the moment holds until its opening stages have run (`finish_arrival`). Gives
        its `Arrival`."""
        self.clock.separate = moment if moment < proposed else None
        self.arrival_through = through
        self.arrival_limits = cutoffs
        self.occurrences.carried(self.now, moment)
        self.now = moment
        self.hold_sides(moment)
        self.contacts, faces = contact_batch(
            self.bounds,
            (
                event
                for way in self.ways.instances
                if independent
                for event in way.contacts_at(moment, cutoffs.get(way, through))
            ),
        )
        self.ways.opening(moment)
        self.hold_approaches(moment)
        self.bound_at = dict(faces)
        levels, changed, crossings = self.triggers.arrival_at(moment, faces)
        if self.consumed:
            self.consumed = {pair: times for pair, times in self.consumed.items() if max(times) >= moment}
        if self.contacts or not independent:
            for way in self.ways.instances:
                for located, pair in way.crossed_operands(moment, cutoffs.get(way, through)):
                    self.triggers.anchor(levels, *pair, moment, located)
                    self.consumed[tuple(map(nodes.text, pair))] = located, moment
        self.accepted = moment
        if levels:
            decided, placed = self.books.place(levels, moment)
            # In the order of the placement: a set has another order in each process, and a
            # checkpoint saves these levels in their order.
            self.bound_at = {name: level for name, level in decided.items() if name in placed}
            kept = {name: level for name, level in decided.items() if name not in self.bound_at}
            at, levels = self.opening
            self.opening = moment, ({**levels, **kept} if at == moment else kept)
            self.moved.update(self.bound_at)
        self.triggers.landed(crossings, moment)
        self.arriving = True
        self.bare = (
            moment == self.plan.horizon and not self.contacts and not self._besides(before, moment, contact)
        )
        return Arrival(moment, changed, set(), arrives=True)

    def hold_sides(self, t):
        """The run arrives at a moment or at the event of a way at time t, before a stage, a placement or
        a step there changes the state: each switch at which a rate steps that the steps through t hold
        on a side within its band, off its root, while its difference moves (`Way.held_sides`): with the
        gap of its comparison at t and the direction in which the gap moves there. A way that decides
        its switches at t, also one that the moment builds again, keeps that side where the step after
        continues that motion (`held_side`). Where two ways hold one switch on two sides, with two gaps
        or with two directions, it has no side. A checkpoint saves these sides (`saved.py`). A stock
        against its bound has the same rule (`hold_approaches`)."""
        sides, conflicts = {}, set()
        for way in self.ways.instances:
            for texts, gap, side, direction in way.held_sides(t):
                if gap * side <= 0 or not direction:
                    continue  # on the switch, past it, or at rest: a side that no decision keeps
                found = (t, gap, side, direction)
                if sides.setdefault(texts, found) != found:
                    conflicts.add(texts)
        for texts in conflicts:
            del sides[texts]
        self.sides = sides

    def hold_approaches(self, t):
        """The run arrives at a moment or at the event of a way at time t, before a stage, a placement or
        a step there changes the state: each free stock that a way moves toward one of its bounds inside
        the band of that bound, with its level at t and the direction (`Way.approaches`), which a decision
        at t reads (`approaching`). At a moment the run reads them after the ways publish their answers
        of t (`Ways.opening`), which read the same state, so the state at t is evaluated one time
        (`Way._dense`). A checkpoint saves these stocks (`saved.py`)."""
        self.approaches = {
            name: (t, level, direction)
            for way in self.ways.instances
            for name, level, direction in way.approaches(t)
        }

    def approaching(self, names, t, levels):
        """The direction in which the steps through t moved each store of `names` toward one of its
        bounds inside the band of that bound (`hold_approaches`): 1 toward its upper bound, -1 toward its
        lower, where its level at t (`levels`) is its level there at the end of those steps, so that
        nothing at t changed it; else 0. A way that decides its stores at t leaves such a store free where
        its net rate goes on moving it toward that bound, so that it meets the bound at its root
        (`surfaces.held_flags`); else it counts as on the bound, as at the start of the run. Gives a
        list."""
        found = [0] * len(names)
        if self.approaches:
            for i, name in enumerate(names):
                kept = self.approaches.get(name)
                if kept is not None and kept[0] == t and kept[1] == levels[i]:
                    found[i] = kept[2]
        return found

    def held_side(self, pair, t, gap):
        """(the side of the switch `pair` that the steps through t held, the direction in which its gap
        moved at their end) (`hold_sides`), where its gap at t is the gap there at the end of those
        steps, so that nothing that the switch reads changed at t: a stage, an edit or a placement there
        that changes it gives another gap. The way that decides keeps the side only where its gap moves
        in that direction in the step after (`MovingTransfers._switch_signs`, `surfaces.departing`). A
        switch of the two operands in the other order (`b >= a` of `a <= b`) has the other side, the
        other gap and the other direction. Else (0, 0): the switch holds its band, as at the start of
        the run."""
        texts = tuple(map(nodes.text, pair))
        found, sign = self.sides.get(texts), 1
        if found is None:
            found, sign = self.sides.get(texts[::-1]), -1
        if found is None or found[0] != t or sign * found[1] != gap:
            return 0, 0
        return sign * found[2], sign * found[3]

    def consumed_in(self, surfaces, t):
        """Located switches of this set still consumed at t, including on a rebuilt or restored set."""
        if not self.consumed:
            return {}
        return {
            pair: times[0]
            for pair in surfaces
            if (times := self.consumed.get(tuple(map(nodes.text, pair)))) and max(times) >= t
        }

    def finish_arrival(self):
        """Commit incoming segments after the opening stages; grouped contacts use the moment's time.
        The levels that the arrival kept end here, on a straight and on a restored run alike
        (`opening_level`): from here on, the way of each stock gives its level."""
        if not self.arriving:
            return
        self.arriving = False
        if self.saved_arrival is not None:
            self.ways.replace(self.cut_at_resume)
            self.moved.update(self.saved_arrival[1])
            self.saved_arrival = None
            self.cut_at_resume.clear()
        else:
            t = self.now
            through = self.arrival_through if self.contacts else t
            self.moved.update(self.ways.observe(t, self.arrival_limits, through))
            self.moved.update(self.ways.switched(t))
        self.opening = (None, {})

    def _besides(self, before, t, contact):
        """Whether a moment at time t is due for more than the horizon: a stage, a timer, a key time
        after `before` or a contact due there, so that a run that goes on has it too."""
        found = [self.occurrences.next_due(), self.triggers.next_timer(), contact]
        found += [at for at in self.key_times() if at > before]
        return any(at is not None and self.clock.due(at, t) for at in found)


def refused(configuration, refusal):
    """The record of a run whose plan refuses a part of the program (`Outside`) or a formula that reads
    itself (`Plan.expanded`), or meets a fault of the engine (`InternalFault`): it holds no history,
    and its trace holds only the failure, at 0 h, of the kind of the refusal (`kind_of`)."""
    details = (('message', str(refusal)), ('kind', kind_of(refusal)))
    return alone(configuration, Entry(0.0, 0, 'failure', '', '', details))


def alone(configuration, failure):
    """The record of a run under a configuration that holds no history: its trace holds only the
    entry of its failure."""
    request = configuration.request
    manifest = Manifest(
        request.horizon,
        request.everything,
        request.keys,
        check_times=(0.0,),
        method=configuration.method,
        numerics=configuration.numerics,
    )
    return Record(manifest, (), (failure,), failure)


class _Failed:
    """The error that a derived value raised where a read of the present computed it: a later read
    of it in that read raises it again (`Run._derived`)."""

    __slots__ = ('problem',)

    def __init__(self, problem):
        self.problem = problem


class _Known(Mapping):
    """The values known at the start, as an evaluation of a starting value reads them: a read that
    is not known yet raises `Pending`, so that the start computes it first."""

    __slots__ = ('env',)

    def __init__(self, env):
        self.env = env

    def __getitem__(self, name):
        try:
            return self.env[name]
        except KeyError:
            raise Pending(name) from None

    def __contains__(self, name):
        return True  # each read of the evaluation asks, so that an unknown one is named

    def __iter__(self):
        return iter(self.env)

    def __len__(self):
        return len(self.env)


class _Times(Mapping):
    """The times of the commits that changed each stored value of a run (`Run.changes`), to read: the
    times of a value are a tuple, and no write passes. It names the table as the run does
    (`_changes`), so the rule of the doors finds a reader that reaches the table through it
    (`tests/architecture/test_state.py`)."""

    __slots__ = ('_changes',)

    def __init__(self, changes):
        self._changes = changes

    def __getitem__(self, name):
        return tuple(self._changes[name])

    def __contains__(self, name):
        return name in self._changes

    def __iter__(self):
        return iter(self._changes)

    def __len__(self):
        return len(self._changes)
