"""The sparse integrator: a connected set whose rates move, of any size (D3), on one network, or
several sets that integrate together because the settings of one read the moving rates of another.

A set runs here when a request or a capacity of its flows or endpoints reads a store that moves (or
the time), and it is no component of the continuous engine (`plan.py`, `Connected.way`): it has a
route or a flow with legs, or a keyed read that moves. Its state is the vector of its stores; its
rates at a time and a state are the local sharing of the network (`network.Instant`) of what its
connections and endpoints ask there. One evaluation touches only the nonzeros: the settings are
computed by a schedule, made once for the installed branches, that computes each value after the
values that it reads, each formula with its compiled code (`Vector`); the sharing of the flows that
meet no bound is one array operation, and the change of each store is one product with the sparse
incidence of the connections. A setting reads only the sides that it takes (`reads.py`): a value
that fails, or that has none now (`since(e)` before the first start), is held, and it fails only an
evaluation whose taken side reads it. A route's signed request may cross zero: its legs carry the
positive parts of its rate, which stays continuous.

Sets that integrate together are levels: the settings of a level read the rates that the levels
before it give, and since the sets share no store, local sharing settles them level by level at each
time and state (the stores of the levels before a flow are in the pattern of what it reads). A keyed
read of the settings whose key or members move holds the member that it selects through a segment,
which ends where the read selects another, found to within the crossing tolerance, or none below its
first key: a rate that reads none has no value, and the run stops at the root of that key
(`region.key_surfaces`, `Run._evaluated`).

SciPy's Radau integrates it step by step, with the sparse pattern of its Jacobian: the stores that the
settings of a flow read, joined across each coupled part. The flags of the bounds hold through a
segment, and a store held on a bound is read at its bound. A segment ends where a store reaches a
bound, or where a store held on a bound leaves it; the step is cut at that time, found in the step's
dense output to within the crossing tolerance of the run, the store is put on its bound, and a new
segment starts from there with its flags. A segment takes a side of each switch of its settings from
the state at its start, or rests on the switches whose two sides each move the state onto them, at the
average of their rates that keeps them at zero (`_classify`, `surfaces.py`; docs/design/decisions.md,
change 38); it ends where a switch changes side or where a rest ends. A step, and not its segment,
ends where the sharing changes which limit binds: there the rates of the flows are continuous and
have a kink (`_kinks`, `sharing.Limits`). The step reads which limits bind where it evaluated the
network (its start, its nodes and the reads of its step cap), by the band rule: a limit that the rates
meet at the start of the step, or that they stay within the band of, makes no kink. The first arrival
of a limit at the rates is located at its root, or is exact where a request on the clock meets a hard
limit on the clock (`capacity_turns`), and the loop takes the step again from its start to it
(`loop.accept_step`). A failure in an evaluation is timed at the step where it happens. A failure of
the solver, or `numerics.STALLED_STEPS` steps in a row each shorter than the crossing tolerance
(`chattering`), stops the run.

The recorder takes the pieces of the stores and of what the network gives of each flow (an actual
rate, a route's signed rate, a served fraction) that the record keeps: one piece of each for each
Radau step, from what the step computed (`record.collocated`). A store's piece is the step's dense
cubic. A flow's is the cubic through what the network gave at the step's start and at its three
collocation nodes (`transfers.CollocationRates`): over the whole step it moves what the step's books
hold, and no step spans a kink of the sharing, so the piece reads no node past one. Those are the
rates of the state that the step accepted, to the tolerance of Newton's iteration: where the rates that Newton's last iteration sampled make the books miss the step's
change of the stores by more, the step reads them again at its stage values (`_sample`, `_missed`),
and where those still miss, the loop takes the step again (`loop.accept_step`). Where the flow
jumped at the start (a flow that begins to ask), its piece is the quadratic through the nodes, which
the step integrated. The record evaluates no rate again, so a rate that
fails only between the nodes is not seen, as the books do not see it. A set with no stores has no solver: it fits what the network gives on each
accepted interval by reading it there (`record.fitted`). Sets built at a horizon that is a moment of a run that goes
on too take their values there, with the flags that a new segment would find (`finish`): a read at
the horizon of a run that ends there is the read of a run that goes on, whose first step of the sets
starts there. A reader of a condition that watches the stores reads the form of the next step
(`motion`: the cubic of its dense output, `continuous/dense.py`).
"""

from __future__ import annotations

import math
from bisect import bisect_left
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from functools import partial
from itertools import pairwise, takewhile
from operator import is_, itemgetter

import numpy as np
import scipy.sparse as sp

from ...core import expr as nodes
from ...core.errors import ExpressionError, digits
from ...core.evaluation import ARITHMETIC, failure
from ...core.evaluation import function as evaluation_function
from ...core.units import UnitRegistry, UnitSystem
from ...program.record import Unavailable
from .. import failures, sharing
from ..allocation import StockFaces
from ..continuous import dense, integrate, loop
from ..continuous.scipy_adapter import C, end_at
from ..continuous.transfers import CollocationRates, MovingAmounts, radau_amount
from ..failures import InternalFault, SimulationError
from ..locate import ARRIVAL, CROSSING, OUTSIDE, Line, first_change, rule
from ..numerics import FIT_LEAST_TOLERANCE, FIT_RATE_TOLERANCE, REQUEST_MOST, SUM_ROUNDOFF, bound_band
from ..requests import breach, within_band, zero_or_more
from ..surfaces import (
    REPEL,
    REST,
    UNKNOWN,
    Parts,
    Rest,
    Slope,
    control,
    difference,
    equivalent_control,
    held_flags,
    held_nets,
    leaving,
    stepping,
)
from ..surfaces import text as switch_text
from .collections import Members, combined, none_selected, selected
from .contacts import put_bounds
from .lines import asked_of, exempt_of
from .network import IN, OUT, SIDES, Asked, Instant, network_of
from .plan import FORMULA, SPARSE
from .reads import Held, lazily
from .record import collocated, fitted
from .region import Region, key_surfaces
from .way import MovingTransfers, Way, rate_switches, switch_texts


def _opening(row):
    return row[0]


def _part(alpha, j):
    """α_j of a rest, or 0 where its equivalent control has no answer (`Sparse._rest_ends`)."""
    return 0.0 if alpha is None else float(alpha[j])


class _RateSample(Exception):
    def __init__(self, at, problem):
        self.at, self.problem = at, problem


_MISSING = object()
# A kept read of the values of a set with no stores leaves the instant as it was (`Sparse._read_values`).
_NO_INSTANT = object()


@dataclass
class _Structure:
    """What the constructor of a set finds of the structure of its instance, and of no value
    (`Sparse._structure`): the stores that the settings of each flow read (`reads`), whether no
    setting reads the time or a stepped value (`timeless`), the keyed reads of the settings that
    move (`switching`), the switching surfaces of the settings (`surfaces`) and of their keyed reads
    (`lookups`), the switches at which a rate steps (`jumps`), the flows that each switch decides
    (`deciding`) and that read each keyed read (`lookup_flows`, None with no keyed read), the layers
    of the switches (`switch_layers`), the names that their sides read (`sided`) and the settings that
    read a switch or a keyed read on the sides of a segment (`rated`, `way.rate_switches`). An instance
    reads these and changes none: the flows of `deciding` and of `lookup_flows` are tuples, and an
    instance takes a copy of `deciding` and of `lookups`, which it can add to. `slopes` keeps the
    rate of change of each switch that an instance asked for (`slope`), and `parts` the large parts
    of their derivatives by their names (`surfaces.Parts`): the structure adds to them, and they are
    no part of what two structures compare."""

    reads: list
    timeless: bool
    switching: tuple
    surfaces: object
    lookups: dict
    jumps: frozenset
    deciding: dict
    lookup_flows: dict | None
    switch_layers: object
    sided: list
    rated: tuple
    slopes: dict = field(compare=False)
    parts: Parts = field(compare=False)

    def slope(self, pair, place, meaning):
        """The rate of change of a switch along a field (`surfaces.Slope`), made at its first use and
        kept for the instances of the structure. The checked run compares a kept one with the one
        that the instance asks for (`failures.FAST_PATHS_CHECKED`)."""
        found = self.slopes.get(pair)
        if found is None:
            found = self.slopes[pair] = Slope(pair, place, meaning, self.parts)
        elif failures.FAST_PATHS_CHECKED and not found.same(place, meaning):
            raise InternalFault(
                f'{switch_text(pair)}: a kept derivative of a switch differs from the derivative now'
            )
        return found


class _Reader:
    """The values of nodes at one time and state (`Sparse._side`), read the first time that one is asked
    for."""

    __slots__ = ('read', 'side', 'state', 't')

    def __init__(self, side, t, state):
        self.side, self.t, self.state, self.read = side, t, state, None

    def __call__(self, node):
        if self.read is None:
            self.read = self.side(self.t, self.state)
        return self.read(node)


# What a step of a schedule computes (`Vector.schedule`).
_FORMULA, _STORE, _CONSTANT, _RATE, _TRAJECTORY, _TIME, _REDUCTION, _OTHER, _CYCLE = range(9)


class Vector:
    """The values of engine names at a time and a state of a set's stores (see the module). `stores`
    are the names of the state, in its order; `held` gives, for a keyed read that an instance holds
    through its segment, the entry that it selects (`Sparse`). A value that holds between moments is
    read once, when it is first compiled or met (`constants`: its value, or the reason why it has
    none), or taken from `given`, the constants that a restored instance had (`saved.py`). A yes/no,
    an enum member or a text is held as it is, and an array that holds one holds objects.

    A derived value (a formula, a template's member, a reduction, a keyed read) is computed by a
    schedule: the steps that compute a set of names, made once for the installed branches, each value
    after what it reads (`schedule`). An evaluation runs them in order (`_Evaluation`)."""

    def __init__(self, run, stores, held=None, rates=None, given=None, following=None, defined=()):
        self.run, self.plan = run, run.plan
        self.place = {name: k for k, name in enumerate(stores)}
        self.held = {} if held is None else held
        # Names supplied by earlier levels. Their values belong to a particular evaluation.
        self.rates = frozenset(rates or ())
        self.given = given
        self.following, self.defined = following or {}, defined
        self.constants = {}  # name -> (value, None), or (nan, the reason why it has no value)
        self.branches = {}
        # The installations of the branches, which a rest installs in turn (`choose`): their nodes, for the
        # life of the vector, and their schedules, for the segment.
        self._installed = {}
        self.nodes = {}  # a formula -> its node with the installed branches, where they change it
        self.formulas = {}  # the definitions this installed set shares, until rebuilt
        self._kinds = {}  # name -> how an evaluation gets it (`_kind`)
        # A tuple of names -> its schedule for the installed branches; and the identity of a fixed
        # list (`_lists`) -> its schedule, so that the list is not read again to find it.
        self._schedules = {}
        self._lists = {}  # the identity of each list of `compiled` -> the list, which this holds
        self._step_depends = {}  # a tuple of names -> what each step of its schedule depends on (`steady`)
        # The bit of what a value that can change at each time depends on (`_dependencies`).
        self._always = 1 << len(self.place)
        # What the installations of every segment share (`_branch`, `_depends`, `_step`): a formula's node
        # with the sides of its own switches, and what a step of a node reads and computes.
        self._branch_keys, self._branched, self._node_reads, self._formula_steps = {}, {}, {}, {}
        self._node_names = {}  # a node -> its names (`_names`), with the time
        self._made = {}  # (names, installed nodes, held entries) -> their schedule
        self._entries = {}  # a reduction -> its kept entries
        # A keyed read that the instance holds (`held`) as a read of resolved entries, whose places `held`
        # gives (`collections.resolved`, `Sparse._entries_of`); else the plan's read.
        self.resolved = {}
        self._met = set()  # the names whose kinds a compile has found, with what they read
        units = self.plan.units
        self.registry = units if isinstance(units, UnitRegistry) else UnitSystem(units)

    def constant(self, name):
        """(the value now of a name that holds between moments, or nan, and None or the reason)."""
        if self.given is not None and name in self.given:
            found = self.given[name]
        else:
            try:
                value = self.run.value_of(name, at_keys=True)  # as the step reads it
            except ExpressionError as problem:
                # A value that has none now (`since(e)` before the first start): what reads it fails
                # where its evaluation takes it, and no sooner.
                found = (math.nan, str(problem))
            else:
                plain = isinstance(value, bool | str) or not isinstance(value, int | float)
                found = (value if plain else float(value), None)
        self.constants[name] = found
        return found

    def _kind(self, name):
        """How an evaluation gets a name: a leaf (`store`, `rate` of an earlier level, `time`,
        `constant`, read once) or a derived value (`formula`, `member` of a template's shared
        formula, `reduction`, `stepped` keyed read by the time, `lookup`, `dynamic` read of the
        members that its collection has now). A dynamic read is never a constant: what its members
        project can move between moments, as the actual rate of a flow of an earlier level does."""
        found = self._kinds.get(name)
        if found is None:
            value = self.plan.values.get(name)
            kind = value.kind if value is not None else None
            collection = self.plan.collections.get(name)
            if name in self.place:
                found = 'store'
            elif name in self.rates:
                found = 'rate'
            elif name == 't':
                found = 'time'
            elif name in self.following:
                found = 'trajectory'
            elif kind == FORMULA or (name in self.defined and value is not None and value.node is not None):
                self.formulas[name] = value
                found = 'member' if value.shape is not None else 'formula'
            elif collection is not None and collection.dynamic:
                members = tuple(self.plan.members(collection.source))
                self._entries[name] = members  # the installed membership, until the next sharing
                found = 'dynamic'
            elif collection is not None and not (collection.dynamic or collection.selects):
                found = 'reduction'
            elif collection is not None and collection.indexed:
                found = 'stepped' if self.plan.stepped(name) else 'lookup'
            else:
                found = 'constant'
                if name not in self.constants:
                    self.constant(name)
            self._kinds[name] = found
        return found

    def compiled(self, names):
        """A function (t, y, rates) -> the array of the values of `names`, in their order. Each value
        that they may read is met now, on an explicit stack, so that the constants are read when the
        instance is made (a keyed read that moves meets its members as it reads them)."""
        names = tuple(names)
        self._lists[id(names)] = names
        stack = [name for name in names if name not in self._met]
        while stack:
            name = stack.pop()
            if name in self._met:
                continue
            self._met.add(name)
            stack.extend(read for read in self._reads(name) if read not in self._met)
        self.schedule(names)
        plain = any(
            self._kind(name) == 'constant' and isinstance(self.constants[name][0], bool | str)
            for name in names
        )
        kind = object if plain else float

        def values(t, y, rates=None, steady=None):
            evaluation = _Evaluation(self, t, y, rates)
            if steady is None:
                return evaluation.gathered(names, kind)
            evaluation.environment.update(steady.kept)
            if steady.template is not None:
                return evaluation.moved(steady)
            found = evaluation.gathered(names, kind)
            if not steady.kept:
                steady.keep(names, found, self.schedule(names), evaluation.environment)
            return found

        return values

    def steady(self, names, moving):
        """What the evaluations of `names` keep through the reads of one step of the solver, where the
        stores of the mask `moving` move and the others keep their values (`_Steady`). A value of their
        schedule holds through the step where it depends on no store that moves and on no value that can
        change at each time (`_dependencies`). None when every value moves."""
        moved = int.from_bytes(np.packbits(moving, bitorder='little').tobytes(), 'little') | self._always
        still = tuple(name for name, depends in self._dependencies(names) if not depends & moved)
        return _Steady(still) if still else None

    def _dependencies(self, names):
        """The steps of the schedule of `names` (`schedule`), each with the stores that its value depends on
        through what it reads (a formula, its names: `_names`; a reduction, its entries), as the bits of
        their places, with the bit `_always` where it depends on a value that can change at each time: the
        time, a rate of an earlier level, a value of another way (a trajectory), a keyed or a dynamic
        read, or a value that the schedule does not compute before it. Found once for the installed
        branches."""
        key = tuple(names)
        found = self._step_depends.get(key)
        if found is None:
            always = self._always
            depends, steps = {'t': always}, []
            for name, kind, what in self.schedule(key):
                if kind == _STORE:
                    bits = 1 << what
                elif kind == _CONSTANT:
                    bits = 0
                elif kind in (_FORMULA, _REDUCTION):
                    bits = 0
                    for read in self._names_of(what[0]) if kind == _FORMULA else self._depends(name):
                        bits |= depends.get(read, always)
                else:
                    bits = always
                depends[name] = bits
                steps.append((name, bits))
            found = self._step_depends[key] = tuple(steps)
        return found

    def _reads(self, name):
        """What an evaluation of a derived value may read, which a compile meets."""
        plan, kind = self.plan, self._kind(name)
        if kind == 'formula':
            return sorted(nodes.names(self.formulas[name].node) - {'t'})
        if kind == 'member':
            return [bound for _, bound in self.formulas[name].binding if bound != 't']
        if kind == 'dynamic':
            dynamic = plan.collections[name]
            members = self._entries[name]
            reads = dynamic.controls(members, plan)
            if dynamic.steps:
                reads.update(plan.project(member, dynamic.steps) for member in members)
            return sorted(reads - {'t'})
        if kind == 'reduction':
            reduction = plan.collections[name]
            return [] if reduction.names is None else [reduction.names[k] for k in self._kept(name)]
        if kind == 'stepped':
            return list(self.run.stepped_of(name).names)
        return []

    def _kept(self, name):
        """The kept entries of a reduction, found once."""
        found = self._entries.get(name)
        if found is None:
            found = self._entries[name] = self.run.kept_of(name)
        return found

    def choose(self, signs):
        """Install branch choices on the expressions that read their switching operands, with the
        schedules that the evaluations make for them (`schedule`). An installation keeps its nodes, and its
        schedules until the next segment (`forget`): the corners of a rest take turns at each evaluation
        (`Sparse._rested`), and the probes of the decisions of segments install the same sides again. The
        vector keeps its own copy of the sides that it installs: a caller that changes `signs` afterwards
        (`MovingTransfers._switch_signs` adds the sides of each layer to one dict) changes nothing that it
        holds, and the next call with them installs them."""
        if signs == self.branches:
            return
        self.branches = dict(signs)
        key = frozenset(signs.items())
        found = self._installed.get(key)
        if found is None or found[0] != len(self.formulas):
            installed = {}
            if signs:
                for name, definition in self.formulas.items():
                    node = self._branch(definition.node, signs)
                    if node is not definition.node:
                        installed[name] = node
            found = self._installed[key] = (len(self.formulas), installed, {}, {})
        _, self.nodes, self._schedules, self._step_depends = found

    def _branch(self, node, signs):
        """A formula's node with the branches of `signs` (not empty: `integrate.branch_expression`), found
        once for each set of the sides of the switches that it reads (`integrate.branch_keys`), which is
        all that it depends on: an installation of a probe changes the nodes of a few formulas."""
        keys = self._branch_keys.get(node)
        if keys is None:
            keys = self._branch_keys[node] = integrate.branch_keys(node)
        key = (node, *(signs.get(pair, _MISSING) for pair in keys))
        found = self._branched.get(key)
        if found is None:
            found = self._branched[key] = integrate.branch_expression(node, signs)
        return found

    def forget(self):
        """A new segment: no branch is installed, and the schedules of the installations of the last go, as
        the entries that the instance holds can change. Their nodes stay, and so do the schedules that
        installations share (`_made`), by their nodes and entries."""
        self.branches, self.nodes, self._schedules, self._step_depends = {}, {}, {}, {}
        for _, _, schedules, reads in self._installed.values():
            schedules.clear()
            reads.clear()

    def node(self, name):
        """A formula's node with the installed branches."""
        return self.nodes.get(name, self.formulas[name].node)

    def schedule(self, names):
        """The steps that compute `names` for the installed branches, made once: each value that they
        may read, after what it reads (a walk, with no recursion), as a step of its kind. A test that
        reads only constants takes its arm here, so the other arm's values are not scheduled. A value
        on its own path (which the plan refuses for a formula) is a step that fails where it runs. The
        installations with the same nodes and the same entries of the keyed reads that the instance holds
        share their steps (`_made`), in each segment: the sides of other switches can give them, as a
        comparison `<=` gives the same branch on its threshold and below it. A list that `compiled`
        holds (`_lists`) finds its steps by its identity: no name of it is read."""
        held = id(names)
        found = self._schedules.get(held)
        if found is not None:
            return found
        key = tuple(names)
        found = self._schedules.get(key)
        if found is None:
            same = (key, frozenset(self.nodes.items()), frozenset(self.held.items()))
            found = self._made.get(same)
            if found is None:
                found = self._made[same] = self._walk(key)
            self._schedules[key] = found
        if held in self._lists:
            # The vector holds the list, so no other object has its identity.
            self._schedules[held] = found
        return found

    def _walk(self, key):
        """The steps that compute the names of `key` (`schedule`)."""
        steps, done, path = [], set(), set()
        stack = [(name, False) for name in reversed(key)]
        while stack:
            name, ready = stack.pop()
            if ready:
                path.discard(name)
                done.add(name)
                steps.append(self._step(name))
                continue
            if name in done:
                continue
            if name in path:
                done.add(name)
                steps.append((name, _CYCLE, None))
                continue
            path.add(name)
            stack.append((name, True))
            stack.extend((read, False) for read in reversed(self._depends(name)) if read not in done)
        return tuple(steps)

    def _depends(self, name):
        """What a step reads that a schedule computes before it: for a formula, the names of its
        installed node, except the arms that a constant test does not take; for a keyed read that
        the instance holds, its entry; for the others, what `_reads` meets. A read that a step finds
        only as it runs is computed then (`_Evaluation.value`)."""
        kind = self._kind(name)
        if kind in ('formula', 'member'):
            node = self.node(name)
            found = self._node_reads.get(node)
            if found is None:
                found = self._node_reads[node] = tuple(sorted(self._names_of(node) - {'t'}))
            return found
        if kind in ('lookup', 'dynamic') and name in self.held:
            entry, keyed = self.held[name], self.resolved.get(name) or self.plan.collections[name]
            return [keyed.names[entry]] if entry is not None else sorted(nodes.names(keyed.key) - {'t'})
        if kind in ('reduction', 'dynamic', 'stepped'):
            return self._reads(name)
        return []

    def _names_of(self, node):
        """The names of a node (`_names`), found once for the life of the vector, as its constants hold."""
        found = self._node_names.get(node)
        if found is None:
            found = self._node_names[node] = frozenset(self._names(node))
        return found

    def _names(self, node):
        """The names of a node, without the arm of an if whose test reads only constants and holds."""
        found, stack = set(), [node]
        while stack:
            part = stack.pop()
            if isinstance(part, nodes.Ref):
                found.add(part.name)
            elif isinstance(part, nodes.IfElse):
                taken = self._fixed(part.test)
                if taken is None:
                    stack.extend(part.children)
                else:
                    stack.extend((part.test, part.body if taken else part.orelse))
            else:
                stack.extend(part.children)
        return found

    def _fixed(self, test):
        """The truth of a test that reads only constants that have values, or None. It reads the names
        of the test in their order, and keeps each constant that it reads first (`constant`) in that
        order, up to the first name that is not a constant with a value."""
        names = sorted(nodes.names(test) - {'t'})
        if not names or any(self._kind(name) != 'constant' or self.constants[name][1] for name in names):
            return None
        try:
            truth = lazily(test, lambda name: self.constants[name][0], self.plan.units)
        except Exception:  # its evaluation fails where a run takes it
            return None
        return truth if isinstance(truth, bool) else None

    def _step(self, name):
        kind = self._kind(name)
        if kind in ('formula', 'member'):
            node = self.node(name)
            found = self._formula_steps.get((name, node))
            if found is None:
                found = self._formula_steps[name, node] = (name, _FORMULA, (node, evaluation_function(node)))
            return found
        if kind == 'store':
            return (name, _STORE, self.place[name])
        if kind == 'constant':
            value, reason = self.constants[name]
            if reason is not None:
                value = Held(ExpressionError(reason))
            elif isinstance(value, Unavailable):
                value = Held(ExpressionError(value.reason))
            return (name, _CONSTANT, value)
        if kind == 'rate':
            return (name, _RATE, None)
        if kind == 'time':
            return (name, _TIME, None)
        if kind == 'trajectory':
            # The step names the instance that gives the value only through `following`, which the
            # ways keep up to date where a restore replaces an instance (`Ways.replace`): a schedule
            # outlives the instance that it was made with.
            way = self.following[name]
            return (name, _TRAJECTORY, name in way.stores or name in self.run.ways.result_of)
        if kind == 'reduction':
            reduction = self.plan.collections[name]
            entries = self._kept(name)
            names = None if reduction.names is None else tuple(reduction.names[k] for k in entries)
            return (name, _REDUCTION, (reduction, len(entries), names))
        return (name, _OTHER, kind)

    def other(self, name, kind, evaluation):
        """A dynamic read, a keyed read by the time or a keyed lookup, whose reads an evaluation
        finds as it runs (`_Evaluation.value`)."""
        plan, t, read = self.plan, evaluation.t, evaluation.value
        if kind == 'stepped':
            stepped = self.run.stepped_of(name)
            return read(stepped.name_at(self.held.get(name, t)))
        keyed = plan.collections[name]
        if name in self.held:
            # The entry that the instance holds through its segment; none below the first key.
            entry = self.held[name]
            if entry is None:
                raise none_selected(keyed, read, plan.units, t)
            return read((self.resolved.get(name) or keyed).names[entry])
        if kind == 'dynamic':
            return keyed.value(read, plan.units, t, Members(self._entries[name]), plan, at_keys=True)
        # Of keys that the inputs fix, the index that the run holds (`Run.index_for`).
        found = self.run.index_for(name)
        members = None if found is None else Members(found[1], found[0])
        return float(keyed.value(read, plan.units, t, members))


class _Environment(dict):
    """The values of one evaluation by name, which the compiled code of a formula reads. A comparison's
    scale can read a value that its formula does not (`Reads.for_scale`): it is computed then."""

    __slots__ = ('evaluation',)

    def for_scale(self, node):
        for name in nodes.names(node):
            if name not in self:
                # Held in the environment if it fails: it fails where the scale reads it.
                with suppress(Exception):
                    self.evaluation.value(name)
        return self


class _Evaluation:
    """One evaluation of a vector at a time `t` and a state `y` (see `Vector`): the values that it
    computed, each once, in its environment, and those that failed, held there (`Held`)."""

    __slots__ = ('environment', 'rates', 't', 'vector', 'y')

    def __init__(self, vector, t, y, rates=None):
        self.vector, self.t, self.y = vector, t, y
        self.rates = rates
        self.environment = _Environment(t=float(t))
        self.environment.evaluation = self

    def value(self, name):
        """The value of a name in this evaluation, computed with what it reads if it is not yet."""
        found = self.environment.get(name, _MISSING)
        if found is _MISSING:
            self.run(self.vector.schedule((name,)))
            found = self.environment[name]
        if isinstance(found, Held):
            raise found.problem
        return found

    def gathered(self, names, kind):
        """The array of the values of `names`: the first that failed raises its failure."""
        self.run(self.vector.schedule(names))
        return np.array(_unheld(list(map(self.environment.__getitem__, names))), dtype=kind)

    def moved(self, steady):
        """`gathered` for the names of `steady` after its first evaluation (`_Steady.keep`): the steps of
        their schedule that move, and the array of that evaluation with the values of the names that
        move. The others hold no failure, so the first of these that failed raises its failure."""
        self.run(steady.steps)
        moved = _unheld(list(map(self.environment.__getitem__, steady.moved)))
        found = steady.template.copy()
        found[steady.at] = np.array(moved, dtype=float)
        return found

    def run(self, steps):
        """Compute each step that this evaluation has not, in its order. A step that fails is held."""
        environment, vector = self.environment, self.vector
        registry, y, t = vector.registry, self.y, self.t
        for name, kind, what in steps:
            if name in environment:
                continue
            try:
                if kind == _FORMULA:
                    node, function = what
                    try:
                        found = float(function(environment, registry))
                    except (ExpressionError, SimulationError):
                        raise
                    except ARITHMETIC as exc:
                        raise ExpressionError(f'`{nodes.notation(node)}`: {failure(exc)}') from exc
                elif kind == _STORE:
                    found = float(y[what])
                elif kind == _CONSTANT:
                    found = what
                elif kind == _RATE:
                    found = self.rates[name]
                elif kind == _TIME:
                    found = float(t)
                elif kind == _TRAJECTORY:
                    way = vector.following[name]
                    found = way.level_at(name, t) if what else way.rate_at(name, t)
                elif kind == _REDUCTION:
                    reduction, count, members = what
                    values = (
                        [None] * count if members is None else [environment[member] for member in members]
                    )
                    found = float(combined(reduction.op, values, reduction.spelled))
                elif kind == _CYCLE:
                    raise SimulationError(
                        f'{name}: a value that reads itself at t = {digits(t)} h', kind='reads_itself'
                    )
                else:
                    found = vector.other(name, what, self)
            except Exception as problem:  # raised where a read of it takes it, as a call raises
                if isinstance(problem, InternalFault):  # a fault of the engine leaves now
                    raise
                found = Held(problem)
            environment[name] = found


def _unheld(values):
    """The list `values`, where none of them holds a failure (`Held`): else the first that does raises it."""
    if Held in map(type, values):
        raise next(value for value in values if type(value) is Held).problem
    return values


def _same_array(found, kept):
    """Whether two answers of the network are the same, bit for bit (`Sparse._read_values`)."""
    if found.dtype != kept.dtype or found.shape != kept.shape:
        return False
    return found.tolist() == kept.tolist() if found.dtype == object else found.tobytes() == kept.tobytes()


class _Steady:
    """The values that the evaluations of some names keep through the reads of one step of the solver
    (`Vector.steady`): the names of their schedule that do not move in the step (`still`), and their
    values from the first evaluation that gave all of them (`kept`), which each later one starts
    from (`Vector.compiled`). Each is the value that a new evaluation gives, bit for bit: it reads the
    same values. Where the names are numbers, a later evaluation runs only the steps of their schedule
    that move (`steps`), and its array is that of the first (`template`) with the values of the names
    that move (`moved`, at their places `at`)."""

    __slots__ = ('at', 'kept', 'moved', 'steps', 'still', 'template')

    def __init__(self, still):
        self.still, self.kept = still, {}
        self.at = self.moved = self.steps = self.template = None

    def keep(self, names, found, steps, environment):
        """Keep what the first evaluation that gave each of `names` found in its `environment`, with
        `steps`, the schedule of the names, and `found`, their array."""
        kept = self.kept = {name: environment[name] for name in self.still}
        if found.dtype == float:
            self.steps = tuple(step for step in steps if step[0] not in kept)
            at = [k for k, name in enumerate(names) if name not in kept]
            self.at, self.moved = np.array(at, dtype=np.intp), tuple(names[k] for k in at)
            self.template = found.copy()


class _Near:
    """The evaluations of `names` of a vector, with its installed branches, at times and states near those
    of the first (`steady`): each keeps the values of the first that read no store that moved from its
    state, nor the time (`Vector.steady`), as the reads of a step of the solver keep them, bit for bit.
    A probe of a decision moves few stores of the state where it starts (`Sparse._fields`)."""

    __slots__ = ('first', 'names', 'state', 'vector')

    def __init__(self, vector, names):
        self.vector, self.names, self.first, self.state = vector, names, None, None

    def steady(self, y):
        """The `_Steady` of an evaluation at the state y, or None. The first keeps each value that it gives,
        and a later one where it gave all of them (`_Steady.keep`): a store moved where its float differs."""
        vector, first = self.vector, self.first
        if first is None:
            self.state = y.copy()
            self.first = vector.steady(self.names, np.zeros(len(y), dtype=bool)) or False
            return self.first or None
        if not (first and first.kept):
            return None
        found = vector.steady(self.names, y.view(np.int64) != self.state.view(np.int64))
        if found is not None:
            found.kept = {name: first.kept[name] for name in found.still}
        return found


def identifiable_network(net, connections, plan):
    """In an acyclic network with a fixed split at each source, every leg is
    determined by stock increments. In topological order the known gross inflow
    minus the store's change gives its gross outflow, split in the same fixed
    proportions. Radau's existing stage integrals therefore inherit stock error
    control. The caller excludes capacities/rankings and a receiving upper face.
    """
    if np.any(net.source < 0) or net.classes:
        return False
    interior = net.sink >= 0
    source, sink = net.source[interior], net.sink[interior]
    if np.any(source == sink):
        return False
    if np.any(source > sink):
        count = net.counts.shape[1]
        graph = sp.csr_array((np.ones(len(source)), (source, sink)), shape=(count, count))
        if (
            sp.csgraph.connected_components(graph, directed=True, connection='strong', return_labels=False)
            != count
        ):
            return False

    def constant(node):
        if isinstance(node, nodes.Const):
            return True
        return (
            isinstance(node, nodes.Ref)
            and node.name in plan.values
            and plan.values[node.name].kind in ('input', 'parameter')
        )

    shapes = {}
    for k in np.flatnonzero(net.counts[OUT, net.source] > 1).tolist():
        node = plan.values[connections[k].request].node
        if node is None:
            return False
        if isinstance(node, nodes.Binary) and node.op == 'mul':
            if constant(node.left):
                node = node.right
            elif constant(node.right):
                node = node.left
        source = connections[k].source
        if shapes.setdefault(source, node) != node:
            return False
    return True


class Sparse(MovingTransfers, Way):
    """Connected sets on the sparse integrator from the time `t` on (see the module), a way of a run
    (`ways.py`): one set, or the sets of `sets` in the order of their levels (the run's levels of
    their ids `keys`), where the settings of a set read the rates of a set of an earlier level that
    move, so that they integrate together. A moment books and records its step through there. A step
    that goes on past the band of the moment keeps the rest, with the decision of its segment, and its
    solver goes (`cut`, `kept`); any other step ends there. The next step starts a new solver from the
    state of the step at its end (`loop.solver`), as a way that a checkpoint makes again does.
    Settlement retires a group whose equations changed and retains the others."""

    method = SPARSE
    sample_on_read = True
    records_on_arrival = False  # its step is recorded when it ends, or when a reader needs it
    looks_ahead = True  # a step of its solver can end inside the band of a moment (`lookahead`)
    last_carried = None  # the carried rates of the last evaluation of the field (`field`)
    last_rates = None  # (the carried rates, the primary rates, the instant) of that evaluation
    # The notes of rule E of the sharing of the evaluations that a decision collects (`_given`, `_flags`),
    # else None.
    sharing_notes = None
    # The instant of the last evaluation of the network (`values`), None at a rest or with no network.
    given = None
    # The last answer of the network (`_answer`) and the last net rates (`_net`), each with what it is a
    # function of, as bytes.
    answered = netted = None
    # The reads of the step cap inside a step and their samples (`_read_field`): (the dense solution of
    # the step, {time: sample}).
    cap_reads = None
    # The start of the step of the solver whose kink the way found last, and the time of the kink: the
    # step that the loop takes again ends there (`_kinks`). A new solver has none (`_new_solver`).
    kink_cut = None
    # The last answer of the network to a read of the rates (`_read_values`): (what it is a function of,
    # as numbers and bytes; the objects of the decision that it read; the values; the rates of the
    # connections; the instant that it left, or `_NO_INSTANT`; the notes of rule E of its sharing;
    # whether a request was below zero).
    _rates_read = None
    # Its state (`Way.state`) beyond the state of its step (`MovingTransfers`): the levels of its stores,
    # the constants that it read (`vector.constants`, which the constructor reads again), the branches
    # and keyed entries that it selected, which `restored` installs again, and the rest of a step that a
    # moment kept, with the decision of its segment (`kept`), and the course at which it last decided
    # (`_at_course`).
    saved = 'y vector.constants selected signs selection held_rates amounts kept decision_course'
    derived = (
        'sets keys set_levels key alive solver step_cap _history_end _history_rows _drift '
        'plan run recorder stores place net recorded flows leg_rows capture stepped capped end_settings '
        'following vector outputs decided decision_cost unpaid cap_turns setting_names settings '
        'size request_nodes exempt setting_ranges setting_within unbanded below constant_requests identifiable levels lower upper faces atol '
        'incidence traffic reads timeless key_times through_stores held_levels '
        'lower_flags upper_flags kept_stores kept_flows node_moves region surfaces deciding switching labels '
        'rank_switches lookup_flows sided _sides_of switch_layers armed_faces first contact_clocks '
        'contacted contacts band_contacts rest noted jumps slopes parts structure last_carried last_rates held_since '
        'held_slopes '
        'sharing_notes kept_limit limits given answered netted cap_reads kink_cut rate_rows _rates_read'
    )

    def __init__(self, run, sets, values, t, keys, saved=None):
        plan = self.plan = run.plan
        sets, keys = list(sets), list(keys)
        # The level of each set, from the lowest (`ways.Ways.levels`).
        levels = [run.ways.levels[key] - run.ways.levels[keys[0]] for key in keys]
        self.sets, self.keys, self.set_levels = sets, keys, levels  # which a checkpoint names (`saved.py`)
        self.key, self.alive = keys[0], True
        self.solver = self.step_cap = self.pending = None
        self._history_end = None
        self._history_rows = None
        self.last_step = None
        # The limit of the step cap of the solver that made a step that a moment kept (`kept`), which the
        # next solver of its decision starts from (`_new_solver`).
        self.kept_limit = None
        self._drift = None  # the rates of the stores at the present state, once read (`drift`)
        self.run, self.recorder = run, run.recorder
        stores = [store for connected in sets for store in connected.stores]
        place = self.place = {name: k for k, name in enumerate(stores)}
        self.net, connections, self.recorded = network_of(run, sets, stores)
        self.stores, self.flows = stores, list(self.net.flows)
        single = None
        if len(connections) == 1:
            source, sink = self.net.source[0], self.net.sink[0]
            if source != sink:
                single = (sink, 1) if sink >= 0 else (source, -1)
        self.amounts = MovingAmounts(len(connections), t, single)
        self.leg_rows = {connection.name: k for k, connection in enumerate(connections)}
        self.rate_rows = {name: k for k, name in enumerate(self.recorded)}  # the row of each rate
        self.capture = None
        # The keyed reads by the time, in the order of their names: `select` holds them in that order.
        self.stepped = tuple(sorted({name for connected in sets for name in connected.stepped}))
        self.capped = [k for k, connection in enumerate(connections) if connection.capacity is not None]
        self.end_settings = []  # (side, store, which)
        configured_ends = False
        names = [connection.request for connection in connections]
        names += [connections[k].capacity for k in self.capped]
        # The level of each setting: of its connection's set, or of its endpoint's store's set.
        level_of = [levels[int(k)] for k in self.net.flow_sets.tolist()]
        level_of += [level_of[k] for k in self.capped]
        for (store, side), end in plan.ends.items():
            if store in place:
                configured_ends = configured_ends or plan.settled(end)
                for which in ('request', 'capacity'):
                    if getattr(end, which) is not None:
                        self.end_settings.append((SIDES.index(side), place[store], which))
                        names.append(getattr(end, which))
                        level_of.append(levels[int(self.net.store_sets[place[store]])])
        # A keyed read of the settings that moves holds the entry that it selects through a
        # segment, which ends where it selects another (`_switch`). The rates of a level that a later
        # level reads are evaluated on the same trial state (`_prefix`).
        self.selection = {}
        earlier = [name for k, name in enumerate(self.recorded) if levels[self._set_of_flow(k)] < max(levels)]
        # An empty state reads the installed steps of its producers, including declared answers.
        # No source changes integrator or gains another stock merely because a pipe reads its value.
        # It holds them in the order of the names of the rates: it asks them in that order.
        self.following = {}
        if not stores:
            ways = run.ways
            for name in sorted(sets[0].rates):
                key_of = ways.set_of.get(name, ways.result_of.get(name))
                if key_of is None:
                    key_of = ways.set_of.get(name.rsplit('.', 1)[0])
                if key_of is not None and (name in plan.moving or ways.moving(key_of)):
                    self.following[name] = ways.sets[key_of][1]
        defined = [name for name in self.recorded if not stores and plan.values[name].node is not None]
        formulas = {name for connected in sets for name in connected.formulas}
        vector = self.vector = Vector(
            run,
            stores,
            self.selection,
            earlier,
            None if saved is None else saved['vector.constants'],
            self.following,
            {name for name in formulas if plan._is_rate(name)} | set(defined),
        )
        self.outputs = vector.compiled(defined) if defined else None
        self.held_rates = set()
        self.selected = False
        # A stateful way decides its start once for each start state (`_start`): its door can decide
        # first (`decide`, in a settling), and the step that starts from that decision pays for its
        # evaluations.
        self.decided, self.decision_cost, self.unpaid = False, 0, None
        self.decision_course = None

        # Where the sharing of a step changes which limit binds, the step ends (`_kinks`): the limits of
        # rule E of the network, with the endpoints of two connections or more that have a setting,
        # and the times at which a request on the clock meets a hard limit on the clock.
        self.cap_turns = self.capacity_turns() if self.capped or configured_ends else ()
        ends = sorted({(side, s) for side, s, _ in self.end_settings if self.net.counts[side][s] >= 2})
        scale = [run.own_scale(f'{name}.actual_rate') for name in self.net.connections]
        self.limits = sharing.Limits(self.net, ends, scale) if stores else None
        self.setting_names = tuple(names)
        self.settings = vector.compiled(names)
        self.size = len(names)
        # The rule of the sign of a request (`engine.requests`): the node of each request, for its
        # band, the connections that it exempts, and whether a request was below zero at an
        # evaluation since the last accepted state (`_test_requests`).
        self.request_nodes = [nodes.ref(name) for name in names[: len(connections)]]
        self.exempt = exempt_of(self.net)
        self.below = False
        # The range of each other setting (`_asked`), out of which it stops the run, as nan does: a
        # capacity is zero or more (any value on a free pipe), the request of an end is finite and zero
        # or more, and its capacity zero or more. A capacity or the request of an end below zero inside
        # the band of `capacity >= 0` or `request >= 0` counts as zero (`engine.requests.zero_or_more`;
        # changes 48 and 50): the node of each setting, for its band, and the capacities of free pipes,
        # which keep any value.
        free = self.net.free_pipe[np.array(self.capped, dtype=np.intp)]
        of_ends = np.array([which == 'request' for _, _, which in self.end_settings], dtype=bool)
        self.setting_ranges = (
            np.r_[np.where(free, -math.inf, 0.0), np.zeros(len(of_ends))],
            np.r_[np.full(len(free), math.inf), np.where(of_ends, REQUEST_MOST, math.inf)],
        )
        self.setting_within = within_band(
            plan.units.comparisons, [nodes.ref(name) for name in names[len(connections) :]]
        )
        self.unbanded = np.r_[free, np.zeros(len(of_ends), dtype=bool)]
        if self.stores:
            self.amounts.clock_legs(self.net.connections, place, plan, run.env)
        self.constant_requests = self.held_settings(plan, names) or (
            self.amounts.all_clock and all(len(leg.polynomial) == 2 for leg in self.amounts.clocks.values())
        )
        self.identifiable = (
            self.amounts.single is None
            and self.net.plain
            and self.stores
            and not (self.capped or configured_ends or self.amounts.all_clock)
            and identifiable_network(self.net, connections, plan)
        )
        # Each level: the places of its settings, their values, and the rates that it gives.
        self.levels = []
        if max(levels) > 0:
            for level in sorted(set(levels)):
                at = [k for k, found in enumerate(level_of) if found == level]
                gives = [
                    (k, name) for k, name in enumerate(self.recorded) if levels[self._set_of_flow(k)] == level
                ]
                self.levels.append(
                    (np.array(at, dtype=np.int64), vector.compiled([names[k] for k in at]), gives)
                )
        self.y = np.array([float(values[name]) for name in stores])
        self.lower = np.array([run.bounds[name][0] for name in stores])
        self.upper = np.array([run.bounds[name][1] for name in stores])
        self.faces = StockFaces.of(run, stores, self.lower, self.upper)
        # Radau already scales its relative term with the current inventory. The absolute
        # floor belongs to the unit and must be the same when this instance is restored.
        self.atol = np.array([run.amount_tolerance(name) for name in stores])
        self.t = float(t)
        net = self.net
        self.incidence = sp.csr_array(
            (
                np.r_[-np.ones(np.sum(net.source >= 0)), np.ones(np.sum(net.sink >= 0))],
                (
                    np.r_[net.source[net.source >= 0], net.sink[net.sink >= 0]],
                    np.r_[np.flatnonzero(net.source >= 0), np.flatnonzero(net.sink >= 0)],
                ),
            ),
            shape=(len(stores), len(connections)),
        )
        self.traffic = abs(self.incidence)
        # The stores that the settings of each flow read, and those of the endpoints at its ends; a
        # flow whose settings read the rates of an earlier level reads its stores too. The field is
        # `timeless` when no setting reads the time, a stepped value or a producer that moves: then
        # it changes only with the state (`loop.Cap`).
        formulas = {
            name: plan.values[name].node
            for name in formulas
            if getattr(plan.values.get(name), 'node', None) is not None
        }

        def moves(node):
            # What a node reads now: through formulas, and what the members of its dynamic reads project
            # now (`Plan.reads_now`, as `Triggers.moving_reads` reads them).
            found = plan.expansion(node)
            if stores and vector.defined:
                found = plan.field_inputs(found)
            found = plan.reads_now(found)
            return found.time or any(
                leaf in place or leaf in vector.rates or leaf in self.following for leaf in found.leaves
            )

        self.node_moves = moves
        # What depends on the structure of the instance and on no value (`_Structure`): found one time
        # for its sets, the names of its settings and the names that it takes from other instances,
        # and kept until what it read changes, or an occurrence that owns one of its stores, its
        # flows or these names finishes (`Ways.structures`, `kept.Kept`).
        structure = self.structure = run.ways.structures.get(
            (
                'sets',
                tuple(sets),
                tuple(levels),
                tuple(names),
                tuple(defined),
                tuple(earlier),
                frozenset(self.following),
                tuple(self.flows),
            ),
            lambda facts: self._structure(names, defined, formulas, moves),
            (*stores, *self.flows, *names, *defined, *earlier, *self.following),
        )
        self.reads = structure.reads
        self.timeless = self.outputs is None and not self.following and structure.timeless
        self.evaluations = 0
        self.key_times = sorted({float(at) for name in self.stepped for at in run.stepped_of(name).times})
        self.through_stores = (self.net.counts[0] > 0) & (self.net.counts[1] > 0)
        self.held_comparisons = None
        self.held_levels = self.y
        self.lower_flags = np.zeros(len(stores), dtype=bool)
        self.upper_flags = np.zeros(len(stores), dtype=bool)
        # Every trajectory is recorded whatever the request (`Recorder.refresh_needed`).
        self.kept_stores = list(range(len(stores)))
        self.kept_flows = list(range(len(self.recorded)))
        self.brief, self.brief_from = 0, None  # the steps in a row shorter than a moment (`_count`)
        # The switching surfaces of the settings (`integrate.surfaces_of`): a segment takes a side of
        # each, or rests on one, from the state at its start (`_classify`), ends where one changes side
        # (`_turns`) or where its rest ends (`_rest_ends`), and a moment at the end of a step finds the
        # ones that it reached there (`switched_at`). A surface's sides are read through their names.
        self.region = Region(structure.surfaces, dict(structure.lookups))
        vector.resolved = {name: self.region.entries(name) for name in self.region.lookups}
        self.switching = [(name, self._selector(self._entries_of(name))) for name in structure.switching]
        self.jumps = structure.jumps
        self.surfaces = self.region.surfaces
        self.deciding = dict(structure.deciding)
        if structure.lookup_flows is not None:
            self.lookup_flows = structure.lookup_flows
        self.labels = {}
        if not stores:
            from .triggers import _affine

            for pair in self.surfaces:
                a, b = pair
                found = plan.expansion_of(set(nodes.names(a)) | set(nodes.names(b)))
                moving = found.leaves & self.following.keys()
                affine = (
                    moving <= plan.moving and _affine(a, plan.moving, plan) and _affine(b, plan.moving, plan)
                )
                if found.time:
                    moving = moving | {'t'}
                self.labels[pair] = (moving, affine, f'switch ({nodes.text(a)}, {nodes.text(b)})')
                self.deciding[pair] = tuple(self.flows)
        self.switch_layers = structure.switch_layers
        self.sided = structure.sided
        self._sides_of = vector.compiled(self.sided) if self.sided else None
        self.signs = {}  # the side of each switch that the present step holds (`_turns`)
        self.rest = None  # the switches at rest through the present segment (`surfaces.Rest`)
        self.noted = []  # the entries of the rests and repelling switches of a decision (`_classify`)
        # The rate of change of each switch along a field that this instance asked for (`_slope`): the
        # structure keeps each (`surfaces.Slope`), with the large parts of their derivatives, each read
        # by its name (`surfaces.Parts`, `_side`).
        self.slopes = {}
        self.parts = structure.parts
        self.contact_clocks = run.consumed_in(self.surfaces, t)
        self.contacted = tuple(self.contact_clocks)
        self.contacts = []  # located contacts on the pending smooth step
        # Contacts that a look ahead found in the rest of the moment's time band, after the pending
        # step (`lookahead`): read with the step's own until the step goes.
        self.band_contacts = []

    def _structure(self, names, defined, formulas, moves):
        """What the constructor finds of the structure of the instance (`_Structure`), from the names
        of its settings, the rates that it defines, the nodes of its formulas and which nodes move
        (`moves`). It reads the plan of the run, the network of the instance and the levels of its
        sets, and no value."""
        plan, place, levels = self.plan, self.place, self.set_levels
        # The stores that the settings of each flow read, and those of the endpoints at its ends; a
        # flow whose settings read the rates of an earlier level reads its stores too. No setting
        # reads the time or a stepped value where `timeless`.
        reads, timeless = [], True
        for f, flow in enumerate(self.flows):
            found = plan.settings_reads(plan.flows[flow])
            timeless = timeless and not (found.time or found.stepped)
            mine = {place[name] for name in found.leaves if name in place}
            level = levels[self._set_of_flow(f)]
            if level > 0:
                mine |= {k for k in range(len(place)) if levels[int(self.net.store_sets[k])] < level}
            reads.append(sorted(mine))

        def nodes_of(settings):
            return [
                plan.values[name].node
                for name in settings
                if getattr(plan.values.get(name), 'node', None) is not None
            ]

        surfaces = integrate.surfaces_of(nodes_of([*names, *defined]), formulas, moves)
        lookups = key_surfaces(plan, plan.expansion_of(names).leaves, moves, formulas)
        # The keyed reads that move, whose entries a segment holds (`select`): of resolved entries, and of
        # members that change in a run whose keys the segment crosses (`key_surfaces`).
        switching = tuple(
            name
            for name in sorted(plan.expansion_of(names).leaves)
            if name in plan.collections
            and (
                (plan.collections[name].indexed and not plan.stepped(name) and plan.lookup_moves(name, place))
                or (name in lookups and plan.collections[name].dynamic)
            )
        )
        region = Region(surfaces, lookups)
        keyed = (pair for name in region.lookups for pair in region.lookup_surfaces(name))
        jumps = stepping(nodes_of([*names, *defined]), formulas, keyed)
        deciding = integrate.flow_switches(
            ((name, nodes_of(plan.settings_of(plan.flows[name]))) for name in self.flows), formulas, moves
        )
        lookup_flows = None
        if region.lookups:
            lookup_flows = {}
            for flow in self.flows:
                fields = plan.settings_reads(plan.flows[flow])
                for name in fields.leaves & region.lookups.keys():
                    lookup_flows.setdefault(name, []).append(flow)
                    for pair in region.lookup_surfaces(name):
                        deciding.setdefault(pair, []).append(flow)
            lookup_flows = {name: tuple(flows) for name, flows in lookup_flows.items()}
        deciding = {pair: tuple(flows) for pair, flows in deciding.items()}
        sided = {name for a, b in region.surfaces for name in (*nodes.names(a), *nodes.names(b))}
        # The keyed reads whose entries a segment holds (`select`, `_rank`): by the time, that move, and
        # whose keys the switches order.
        held = {*self.stepped, *switching, *region.lookups}
        return _Structure(
            reads,
            timeless,
            switching,
            surfaces,
            lookups,
            jumps,
            deciding,
            lookup_flows,
            integrate.switch_layers(region.surfaces, formulas),
            sorted(sided - {'t'}),
            rate_switches(plan, names, held),
            {},
            Parts(plan.units.comparisons.literal_value),
        )

    def _selector(self, keyed):
        """A function (t, y) -> the entry that a keyed read selects there (None below its first
        key), from what its key, its members' keys and their tests read. The read moves, so its keys
        take their sorted order, and the entry changes at the root of a key (`collections.selected`)."""
        plan = self.plan
        index = self.run.index_for(keyed.name) if keyed is plan.collections[keyed.name] else None

        def select(t, y):
            trial = self._probe(t, y)
            return selected(keyed, trial.value, plan.units, t, index, banded=False)

        return select

    def select(self, t, y):
        """Each keyed read that moves holds the entry that it selects at time t and state y: at the start
        of a segment (`_decide`), or where an analysis reads the field (`dynamics/field.py`)."""
        y = self.faces.trial(y)
        self.selection.clear()
        self.selection.update(dict.fromkeys(self.stepped, t))
        for name, select in self.switching:
            self.selection[name] = select(t, y)

    def _switch(self, solution, start, end, name, select):
        """The first time in (start, end] at which a keyed read selects another entry than the one
        that it holds through the segment, to within the crossing tolerance; or None. The step reads
        it at each time of `loop.reads`, and halves the interval between the read that finds another
        entry and the read before it (or the whole step, where that finds a time between the two
        reads, as for a step with no read between its ends). Here the observation is the selected row
        identity, including
        filters and ranking. A numeric key surface exposed by a moving segment is located with the
        other operands in `_turns`."""
        if name in self.region.lookups:
            return None  # numeric eligibility and ranking comparisons own its switches
        held = self.selection[name]
        crossing = self.plan.numerics.crossing

        def kept(t):
            return 1.0 if select(t, solution(t)) == held else -1.0

        def changed(left, right):
            # The entry that it holds at left, another at right (`locate.first_change`).
            return first_change(kept, left, right, place=CROSSING, crossing=crossing, accepted=(1.0, -1.0))

        for before, after in pairwise(loop.reads(start, end, self.run.cap)):
            if select(after, solution(after)) == held:
                continue
            if before > start and select(end, solution(end)) != held:
                # The search of the whole step, as for a step with no read between its ends, where
                # it finds a time between the two reads.
                at = changed(start, end)
                if before < at <= after:
                    return at
            return changed(before, after)
        return None

    def _set_of_flow(self, f):
        """The place in `sets` of the set of the flow `f`."""
        return int(self.net.flow_sets[int(self.net.first[f]) if not self.net.plain else f])

    # ---- the field --------------------------------------------------------------------------------

    def asked(self, t, y, accepted=False, steady=None):
        """What the connections and the endpoints ask at time t and state y: at a state that the
        set accepts (`accepted`), or at a trial state (`_asked`). `steady` (`_Steady`, a set of one
        level) holds the values of the settings that do not move in a step (`_read_field`)."""
        if self.levels:
            found, rates = self._prefix(t, y)
            at, settings, _ = self.levels[-1]
            found[at] = settings(t, y, rates)
            return self._asked(found, t, y, rates, accepted)
        return self._asked(self.settings(t, y, steady=steady), t, y, accepted=accepted)

    def _prefix(self, t, y):
        """Settle upstream levels in order at this time and state. The returned rates belong
        to this probe even when another evaluation runs before a later operand is read."""
        found, rates = np.zeros(self.size), {}
        for at, settings, gives in self.levels[:-1]:
            found[at] = settings(t, y, rates)
            asked = self._asked(found, t, y, rates)
            values = Instant(self.net, asked, self.lower_flags, self.upper_flags).values()
            rates.update((name, float(values[k])) for k, name in gives)
        return found, rates

    def _probe(self, t, y):
        rates = self._prefix(t, y)[1] if self.levels else None
        return _Evaluation(self.vector, t, y, rates)

    def _asked(self, found, t, y, rates=None, accepted=False):
        """What the connections and the endpoints ask, from the values of their settings. Each request
        follows the rule of its sign (`engine.requests`): tested at a state that the set accepts, and
        zero where it is below zero at a trial state, which `below` notes for the test of the accepted
        state at the end of the step (`_test_requests`) and for the watch of the step (`_breaches`)."""
        count, size = len(self.stores), len(self.net.source)
        if self.vector.nodes and np.any(found[size:] < 0):
            # A smooth continuation of max(0, x) can be negative outside the current
            # segment. Local sharing has a zero floor on service. Keep its floor there
            # only when the authored setting is valid at the trial state: zero or more, or inside
            # the band of zero by the rule of its sign (`engine.requests.zero_or_more`).
            with self._authored():
                trial = _Evaluation(self.vector, t, y, rates)
                for k in np.flatnonzero(found[size:] < 0) + size:
                    if self.setting_within(k - size, float(trial.value(self.setting_names[k]))):
                        found[k] = 0.0
        within = authored = None
        if np.any((found[:size] < 0) & ~self.exempt):
            if accepted:
                within, authored = self._rule(t, y, rates)
            else:
                self.below = True
        request = asked_of(self.net, found[:size], t, accepted=accepted, within=within, authored=authored)
        if np.any(found[size:] < 0):
            found[size:] = zero_or_more(found[size:], within=self.setting_within, exempt=self.unbanded)
        low, high = self.setting_ranges
        if not ((low <= found[size:]) & (found[size:] <= high)).all():
            raise SimulationError(
                f'{self.stores[0]}: a capacity or a request below zero at {digits(t)} h', kind='bad_setting'
            )
        capacity = np.full(size, math.inf)
        capacity[self.capped] = found[size : size + len(self.capped)]
        end_request, end_capacity = np.zeros((2, count)), np.full((2, count), math.inf)
        for (side, s, which), number in zip(self.end_settings, found[size + len(self.capped) :].tolist()):
            (end_request if which == 'request' else end_capacity)[side, s] = number
        return Asked(request, capacity, end_request, end_capacity)

    @contextmanager
    def _authored(self):
        """The settings as the program writes them, with no branch held, for an evaluation."""
        vector = self.vector
        held = vector.nodes, vector._schedules
        try:
            vector.nodes, vector._schedules = {}, {}
            yield
        finally:
            vector.nodes, vector._schedules = held

    def _rule(self, t, y, rates):
        """(within, authored) of the rule of the sign of a request at time t and state y
        (`engine.requests`): the band of zero of each request, and the request that the program
        writes, where the segment holds a branch."""
        units = self.plan.units
        within = within_band(units.comparisons, self.request_nodes)
        authored = None
        if self.vector.nodes:

            def authored(k):
                with self._authored():
                    return _Evaluation(self.vector, t, y, rates).value(self.setting_names[k])

        return within, authored

    def _test_requests(self, t, y):
        """Test what the connections ask at a state that the set accepts, at time t: the rule of the
        sign of a request (`engine.requests`) stops the run where one is below zero by more than its
        band. A state where no request was below zero at any evaluation (`below`) needs no test."""
        if self.below:
            self.below = False
            self.asked(*self._held(t, y), accepted=True)

    @property
    def arguments(self):
        return self.sets, self.keys, self.t, dict(zip(self.stores, self.y.tolist(), strict=True))

    def restored(self):
        """A group that had selected its branches installs them again (`choose`); its keyed reads keep
        the entries that they had selected."""
        if self.selected:
            selection = dict(self.selection)
            self.choose(self.signs)
            self.selection.update(selection)

    @property
    def kept(self):
        """The rest of a step that a moment kept (`cut`), as plain data (numbers, texts, yes/no, None and
        tuples of them), which a checkpoint saves: the step and its dense output (`_solution_data`), its
        contacts and those that a look ahead found after it, the end of its history in the recorder, and
        the decision of its segment: the flags of the bounds and the levels that they hold, the switches
        at rest, the lines of the held rates (`_record`), the branches of the field and of the switches,
        the switches that a keyed read ranks, the switches that the segment reached, and the limit of the
        step cap of the solver that made the step (`loop.Limit`), which the next solver of the decision
        starts from. None where no step waits without its solver."""
        pending = self.pending
        if pending is None or self.solver is not None or not self.stores:
            return None
        start, end, solution, y, ended = pending
        line = ranks = None
        if self.constant_requests:
            line = float(self.held_since), tuple(self.held_slopes.tolist())
        if self.region.lookups:
            ranks = tuple(
                (switch_texts(pair), tuple(sorted(flows))) for pair, flows in self.rank_switches.items()
            )
        return (
            ('step', (float(start), float(end), tuple(y.tolist()), bool(ended))),
            ('solution', self._solution_data(solution)),
            ('contacts', tuple(map(self._event_data, self.contacts))),
            ('band', tuple(map(self._event_data, self.band_contacts))),
            ('recorded', self.recorded_through),
            ('flags', (tuple(self.lower_flags.tolist()), tuple(self.upper_flags.tolist()))),
            ('levels', tuple(self.held_levels.tolist())),
            ('rest', None if self.rest is None else tuple(map(switch_texts, self.rest.pairs))),
            ('line', line),
            (
                'branches',
                tuple((switch_texts(pair), int(sign)) for pair, sign in self.vector.branches.items()),
            ),
            ('region', tuple((switch_texts(pair), int(sign)) for pair, sign in self.region.signs.items())),
            ('ranks', ranks),
            ('contacted', tuple(map(switch_texts, self.contacted))),
            ('clocks', tuple((switch_texts(pair), float(at)) for pair, at in self.contact_clocks.items())),
            ('limit', self.kept_limit),
        )

    @kept.setter
    def kept(self, data):
        """Install a kept step from its data (`kept`): a way that a checkpoint makes again does at load,
        and the live way does when a moment keeps the step, so that both hold the same numbers. The
        branches of the field and of the switches are installed again from their data."""
        found = dict(data)
        pairs = {switch_texts(pair): pair for pair in (*self.surfaces, *self.signs)}
        start, end, y, ended = found['step']
        solution = self._solution_of(found['solution'])
        self.pending = loop.Step(start, end, solution, np.array(y, dtype=float), ended)
        self.contacts = [self._event_of(event, pairs) for event in found['contacts']]
        self.band_contacts = [self._event_of(event, pairs) for event in found['band']]
        self.recorded_through = found['recorded']
        lower, upper = found['flags']
        self.lower_flags, self.upper_flags = np.array(lower, dtype=bool), np.array(upper, dtype=bool)
        self.held_levels = np.array(found['levels'], dtype=float)
        self.armed_faces = self.faces.armed(self.lower_flags, self.upper_flags, releases=self.held_levels)
        if found['line'] is not None:
            self.held_since, slopes = found['line']
            self.held_slopes = np.array(slopes, dtype=float)
        self.vector.forget()
        self.vector.choose({pairs[text]: sign for text, sign in found['branches']})
        rest = found['rest']
        self.rest = None if rest is None else Rest((pairs[text] for text in rest), self.vector.branches)
        self.region.set({pairs[text]: sign for text, sign in found['region']}, {})
        if found['ranks'] is not None:
            self.rank_switches = {pairs[text]: set(flows) for text, flows in found['ranks']}
        self.contacted = tuple(pairs[text] for text in found['contacted'])
        self.contact_clocks = {pairs[text]: at for text, at in found['clocks']}
        self.kept_limit = found['limit']
        self._history_span()

    def _solution_data(self, solution):
        """The dense output of a step of the solver as plain data (`kept`): the parts from which
        `scipy_adapter.step_solution` makes it again (`_output_data`), what the network gave at the start
        and at the nodes of the step (`CollocationRates`: its samples, whose carried rates are the rates
        of its legs), and the notes of the rate guard (`rate_guard.mark`)."""
        samples = tuple(
            (tuple(carried.tolist()), tuple(rates.tolist())) for carried, rates, *_ in solution.samples
        )
        parts, notes = self._output_data(solution)
        return ('radau', *parts, samples, notes)

    def _solution_of(self, data):
        """The dense output of a step again from its plain data (`_solution_data`)."""
        _, t_old, t, y_old, q, samples, notes = data
        solution = self._output_of((t_old, t, y_old, q), notes)
        solution.samples = tuple(
            (np.array(carried, dtype=float), np.array(primary, dtype=float), None)
            for carried, primary in samples
        )
        solution.leg_rates = tuple(sample[0] for sample in solution.samples[1:])
        return solution

    def answers_at(self, t, incoming, flows):
        """The answers of the set at time t (`Way.answers_at`): of its incoming step, or, where it has no
        step, of the decision of its next segment, which its door made (`decide`). A read: it decides
        nothing (`_decided`)."""
        pending = self.pending
        y = self.y if pending is None else self._dense(pending[2], t)
        self._decided()
        with self._reading_rates():
            primary, carried = self._read_values(t, y)
        numbers = primary if self.net.plain else np.concatenate((primary, carried))
        return dict(zip(self.answer_names(), map(float, numbers)))

    def answer_names(self):
        """The names of the answers of the set (`answers_at`), in their order: the value of each flow
        that it records, then, where its network is not plain, the rate of each connection."""
        if self.net.plain:
            return tuple(self.recorded)
        return (*self.recorded, *(f'{name}.actual_rate' for name in self.net.connections))

    @contextmanager
    def _reading_rates(self):
        """Observations of a trajectory use no solver evaluations, even at the limit."""
        spent, unpaid = self.evaluations, self.unpaid
        self.evaluations = self.unpaid = None
        try:
            yield
        finally:
            self.evaluations, self.unpaid = spent, unpaid

    def values(self, t, y, steady=None):
        """What the network gives of each flow at time t and state y, with the flags of the segment,
        and the rate of each connection (`steady`: `asked`). On a rest, what it gives at rest
        (`_rested`): each corner of the rest is an evaluation."""
        self._count(1 if self.rest is None else len(self.rest.corners))
        t, trial = self._held(t, y)
        if self.outputs is not None:
            values = self.outputs(t, trial)
            return values, values
        if self.rest is not None:
            found = self._rested(t, trial)
            self.given = None  # the blend of the corners of the rest is the answer of no instant
            return found
        return self._given(t, trial, steady)

    def _read_values(self, t, y):
        """What the network gives at time t and state y (`values`) for a read of the run (`rate_at`,
        `incoming_rates`, `answers_at`), as read-only arrays. A moment reads one rate or one leg at each
        read, at one time and state, and each read needs the whole network: the last answer is kept
        (`_rates_read`). It is a function of the time, the state and the decision of the segment: the
        flags of the stores, the installed branches, the entries that the keyed reads hold, the sides
        of the region, and the rest and its α. The settings read the constants that the instance read
        once (`Vector.constant`) and the tables that the run holds for the whole run. A read where
        these are those of the last, bit for bit and with the same objects, takes the answer again:
        it counts as `values` does (`_count`), and leaves the instant, the notes of its sharing where a
        decision collects them, and a request below zero, as `values` does. The α of a rest is that
        after the read: a read from there finds it again. A new decision drops the answer (`_decide`).
        A set with no stores that follows the steps
        of other ways (`following`) evaluates at each read: what it reads of them can change with no
        change of its own key. The checked run (`failures.FAST_PATHS_CHECKED`) evaluates each read
        again and stops where the answer differs from the kept one."""
        if self.following:
            return self.values(t, y)
        kept = self._rates_read
        if kept is not None and self._same_decision(kept, t, y):
            _, _, primary, carried, instant, notes, below = kept
            if failures.FAST_PATHS_CHECKED:
                found = self.values(t, y)
                if not (_same_array(found[0], primary) and _same_array(found[1], carried)):
                    raise InternalFault(
                        f'{self.stores[0] if self.stores else self.recorded[0]}: a read of the rates at '
                        f'{digits(t)} h gives {found[0].tolist()}, the read that the set keeps '
                        f'{primary.tolist()}'
                    )
                return primary, carried
            self._count(1 if self.rest is None else len(self.rest.corners))
            if below:
                self.below = True
            if instant is not _NO_INSTANT:
                self.given = instant
            if self.sharing_notes is not None:
                self.sharing_notes += notes
            return primary, carried
        outer, before = self.sharing_notes, self.below
        self.sharing_notes, self.below = [], False
        try:
            primary, carried = self.values(t, y)
        finally:
            notes, below = self.sharing_notes, self.below
            self.sharing_notes, self.below = outer, before or below
            if outer is not None:
                outer += notes
        primary.flags.writeable = False
        if carried is not primary:
            carried.flags.writeable = False
        instant = _NO_INSTANT if self.outputs is not None else self.given
        self._rates_read = (*self._decision_key(t, y), primary, carried, instant, notes, below)
        return primary, carried

    def _decision_key(self, t, y):
        """What a read of the rates at time t and state y is a function of (`_read_values`): (the
        numbers and the bytes, the objects that are the same objects)."""
        lower, upper, rest, region = self.lower_flags, self.upper_flags, self.rest, self.region
        numbers = (
            t,
            y.tobytes(),
            lower.tobytes(),
            upper.tobytes(),
            tuple(self.selection.items()),
            None if rest is None else rest.alpha.tobytes(),
        )
        objects = (lower, upper, rest, self.vector.nodes, self.vector.branches, region.signs, region.rows)
        return numbers, objects

    def _same_decision(self, kept, t, y):
        """Whether a read of the rates at time t and state y reads what the kept read `kept` read."""
        numbers, objects = self._decision_key(t, y)
        return kept[0] == numbers and all(map(is_, kept[1], objects))

    def _count(self, count):
        """Count `count` evaluations of the rates: against the budget of the run, which stops it when
        it is spent, or, for a reader of the run, as evaluations that no budget pays
        (`_reading_rates`)."""
        if self.evaluations is not None:
            self._spend(count)
        elif self.unpaid is not None:
            self.unpaid += count

    def _given(self, t, trial, steady=None):
        """What the network gives of each flow at time t and the state `trial`, with the branches that
        the vector installs, and the rate of each connection. Each evaluation makes its own instant
        (`network.Instant`), which `given` holds until the next one: where a decision collects them
        (`sharing_notes`, `_flags`), the notes of rule E of its sharing go there. The sharing of the
        upstream levels of a probe (`_prefix`) gives only the rates that later settings read, with the
        settings of later levels not yet found: its notes are not of the answer and do not go there."""
        asked = self.asked(t, trial, steady=steady)
        instant, values, carried = self._answer(asked)
        self.given = instant
        if self.sharing_notes is not None:
            self.sharing_notes += instant.notes
        return values, carried

    def _answer(self, asked):
        """The instant of the network where the connections and the endpoints ask `asked`, with the flags
        of the stores, its values and the rates that the connections carry. An instant is a function of
        what is asked and of the flags (`network.Instant`): where they are those of the last, bit for
        bit, with the same flags, the evaluation takes its answer again (`answered`), as one in every
        four of the reads of a step does, where the settings that the stores that move read do not
        change. The arrays are copies, which the caller may change."""
        lower, upper = self.lower_flags, self.upper_flags
        key = (
            asked.request.tobytes(),
            asked.capacity.tobytes(),
            asked.end_request.tobytes(),
            asked.end_capacity.tobytes(),
            lower.tobytes(),
            upper.tobytes(),
        )
        found = self.answered
        if found is None or found[0] != key or found[1].lower is not lower or found[1].upper is not upper:
            instant = Instant(self.net, asked, lower, upper)
            values = instant.values()
            found = self.answered = (key, instant, values, self.net.carried(values, asked))
        _, instant, values, carried = found
        return instant, values.copy(), carried.copy()

    def _rested(self, t, trial):
        """What the network gives at rest (`surfaces.Rest`) at time t and the state `trial`: α of the
        rest there, from σ of each switch at each corner (`_corners`), and the values and the rates of
        the connections at each corner, blended with it."""
        rest = self.rest
        given, sides = self._corners(t, trial)
        rest.update(sides)
        return rest.blend([values for values, _ in given]), rest.blend([carried for _, carried in given])

    def _corners(self, t, trial):
        """What the network gives at each corner of the rest at time t and the state `trial` (`_given`),
        and σ of each switch of the rest at each corner (switches by corners), along the rates of the
        stores there (`_slope`)."""
        rest, vector = self.rest, self.vector
        installed = vector.branches
        given = []
        try:
            for corner in rest.corners:
                vector.choose(corner)
                given.append(self._given(t, trial))
        finally:
            vector.choose(installed)
        sides = np.empty((len(rest.pairs), len(given)))
        read = _Reader(self._side, t, trial)
        for c, (_, carried) in enumerate(given):
            rates = self._net(carried)
            for i, pair in enumerate(rest.pairs):
                sides[i, c] = self._slope(pair, t, trial, rates, carried, read)[0]
        return given, sides

    def _slope(self, pair, t, trial, rates, carried, read):
        """(σ, its band) of a switch at time t and the state `trial`, along the rates of the stores
        `rates`, which carry `carried` on the connections (`surfaces.Slope`): by its derivative, read
        with `read`, or by a difference along the rates (`surfaces.difference`) with the reads of the
        sides of `read` (`_Reader.side`)."""
        slope = self.slopes.get(pair)
        if slope is None:
            slope = self.slopes[pair] = self.structure.slope(pair, self.place, self._meaning)
        factor = self.plan.units.comparisons.factor
        if slope.nodes is None:
            return difference(pair, read.side, t, trial, rates, factor)
        return slope.along(read, rates, self.traffic @ np.abs(carried), factor)

    def _meaning(self, name):
        """What a name gives to the derivative of a switch (`surfaces.gradient`): a formula, its node over
        engine names (a member of a template's formula too); a value that holds through the segment, None;
        any other value, `surfaces.UNKNOWN`."""
        kind = self.vector._kind(name)
        if kind in ('formula', 'member'):
            return self.vector.formulas[name].node
        if kind == 'constant':
            return None
        return UNKNOWN

    def field(self, t, y, *, allocation=False, watched=None, steady=None):
        primary, carried = self.values(t, y, steady)
        self.last_carried, self.last_rates = carried, (carried, primary, self.given)
        return self._net(carried, allocation=allocation, watched=watched)

    def rates(self, t, y):
        """The rates at the time t and the state `y` for a reader of the run (`Way.rates`): the field
        (`field`) with no branch installed, no rest, no store on a bound, and the entries that the
        keyed reads select at t and `y` (`select`), then the test of the requests at a state that the
        set accepts (`_test_requests`). The branches, the entries, the flags, the rest and the last
        rates of the instance are as they were after it, and its evaluations count for no budget
        (`_reading_rates`)."""
        vector, region = self.vector, self.region
        branches, signs, rows, selection = vector.branches, region.signs, region.rows, dict(self.selection)
        kept = (
            self.rest,
            self.lower_flags,
            self.upper_flags,
            self.below,
            self.given,
            self.sharing_notes,
            self.last_carried,
            self.last_rates,
        )
        try:
            self.choose({})
            self.rest = self.sharing_notes = None
            self.lower_flags = np.zeros(len(self.stores), dtype=bool)
            self.upper_flags = np.zeros(len(self.stores), dtype=bool)
            self.below = False
            self.select(t, y)
            with self._reading_rates():
                rates = self.field(t, y)
                self._test_requests(t, y)
            return rates
        finally:
            vector.choose(branches)
            region.set(signs, rows)
            self.selection.clear()
            self.selection.update(selection)
            (
                self.rest,
                self.lower_flags,
                self.upper_flags,
                self.below,
                self.given,
                self.sharing_notes,
                self.last_carried,
                self.last_rates,
            ) = kept

    def _sample(self, t, y):
        """What an evaluation of the field at time t and state y samples (`field`, `CollocationRates`):
        the rates that the connections carry, what the network gives, and its instant (`given`, which
        decides which limits bind: `_kinks`). It counts as an evaluation (`values`) and changes nothing
        else: the last rates of the field stay."""
        primary, carried = self.values(t, y)
        return carried, primary, self.given

    def _missed(self, change, amounts):
        """What the books of a step miss of the change of each store (`CollocationRates.settle`): its
        change less what the amounts of its legs give it, beyond the roundoff of that sum (SUM_ROUNDOFF
        of its gross: the change and the amounts of the legs at the store). A held store misses nothing:
        its net is zero where it stays (`_net`), and its legs balance to the roundoff of their shares."""
        missed = change - self.incidence @ amounts
        roundoff = SUM_ROUNDOFF * (np.abs(change) + self.traffic @ np.abs(amounts))
        missed = np.sign(missed) * np.maximum(np.abs(missed) - roundoff, 0.0)
        missed[self.lower_flags | self.upper_flags] = 0.0
        return missed

    def _read_field(self, solution):
        """The field of the reads of the step cap inside the step of the dense `solution` (`loop.Cap`):
        with `allocation=True`, the rates of the field of the solver for the stores that the cap
        compares, with no physical net of a held store that stays (`_net`), which is most of the cost
        of a read. A store whose row of the step's polynomial is zero keeps its value through the step,
        so each setting that reads only such stores and values that hold keeps the value of the first
        read (`Vector.steady`), and a read evaluates only the settings that move. The sample of each
        read goes to `cap_reads`, where the step reads which limits bind there (`_kinks`).

        Where no setting moves in the step, each read asks the same of the network and gets the same
        answer, so the first read keeps it (`_held_read`) and a later read takes it again (`_again`).
        With `failures.FAST_PATHS_CHECKED` each read is made, and must give what the step keeps."""
        steady = None
        if not self.levels and self.rest is None:
            steady = self.vector.steady(self.setting_names, np.any(solution.Q, axis=1))
        field = partial(self.field, allocation=True, steady=steady)
        reads = None
        if self.limits is not None:
            reads = {}
            self.cap_reads = solution, reads
        kept = None

        def read(t, y):
            nonlocal kept
            if kept is None:
                change = field(t, y)
                kept = self._held_read(steady, change)
            elif failures.FAST_PATHS_CHECKED:
                change = field(t, y)
                self._same_read(kept, change, t)
            else:
                change = self._again(kept)
            if reads is not None:
                reads[t] = self.last_rates
            return change

        return read

    def _held_read(self, steady, change):
        """What the reads of the step cap keep of the read of the field that gave `change`, with the
        steady values `steady` of the step (`_read_field`), or None where a later read can give another
        answer. A read is a function of the settings, of the flags of the stores and, for some sets, of
        the time and the state. It is a function of the settings and the flags only, which hold through
        the reads of a step, where:

        - each setting holds through the step (`_Steady`: no setting moves), so the set has one level
          and no rest (`_read_field`);
        - the set has no values of its own at the time and the state (`outputs`);
        - no capacity or end setting is below zero where a branch is installed: such a setting is read
          again as the program writes it, at the state of the read (`_asked`).

        Kept: the instant, the values of the network, the rates of the connections, the net change of
        the stores, and whether a request was below zero (`below`)."""
        if steady is None or steady.template is None or len(steady.moved) or self.outputs is not None:
            return None
        size = len(self.net.source)
        settings = steady.template
        if self.vector.nodes and np.any(settings[size:] < 0):
            return None
        carried, primary, instant = self.last_rates
        below = bool(np.any((settings[:size] < 0) & ~self.exempt))
        return instant, primary.copy(), carried.copy(), change.copy(), below

    def _again(self, kept):
        """A read of the field at a time and a state of a step whose reads give one answer (`kept`,
        `_held_read`): what `field` leaves, in its order, with no evaluation of a setting. It counts as
        an evaluation (`_count`); it notes a request below zero; it leaves the instant, the notes of
        its sharing where a decision collects them, and the last rates, as arrays of its own. It gives
        the net change of the stores, an array of its own."""
        instant, primary, carried, change, below = kept
        self._count(1)
        if below:
            self.below = True
        self.given = instant
        if self.sharing_notes is not None:
            self.sharing_notes += instant.notes
        carried = carried.copy()
        self.last_carried, self.last_rates = carried, (carried, primary.copy(), instant)
        return change.copy()

    def _same_read(self, kept, change, t):
        """Stop where a read of the field that the step made again at the time t gives another answer
        than the one that the step keeps (`failures.FAST_PATHS_CHECKED`)."""
        _, primary, carried, held, _ = kept
        found = self.last_rates
        if not (
            np.array_equal(change, held)
            and np.array_equal(found[0], carried)
            and np.array_equal(found[1], primary)
        ):
            raise InternalFault(
                f'{self.stores[0]}: a read of the step cap at {digits(t)} h gives {change.tolist()}, '
                f'the read that its step keeps {held.tolist()}'
            )

    def _net(self, carried, *, allocation=False, watched=None):
        """The net rate into each store. The departure comparison applies to the held stores, or to
        `watched` where given (`surfaces.held_flags` also compares the stores that it just released). A
        function of the carried rates and of the stores compared: where they are those of the last, bit
        for bit, it is that of the last (`netted`), a copy, which the caller may change."""
        compared = self.lower_flags | self.upper_flags if watched is None else watched
        key = (carried.tobytes(), compared.tobytes())
        found = self.netted
        if found is None or found[0] != key:
            change = self.incidence @ carried
            if compared.any():
                # On a held face, proportional shares can sum a last bit above the inflow.
                # Use the same flow-balance roundoff as Lines; an interior level keeps its headroom.
                change = held_nets(
                    change,
                    self.traffic @ np.abs(carried),
                    compared,
                    lambda i: (carried[self.net.ends[IN].of(i)], carried[self.net.ends[OUT].of(i)]),
                )
            found = self.netted = (key, change)
        return found[1].copy()

    def _held(self, t, y):
        """The time and state that the settings read at time t and state y. A held store
        keeps its accepted coordinate, including any remainder inside the bound's band."""
        return t, self.faces.trial(y)

    def _side(self, t, y, steady=None, eager=True):
        """A function: the value of a side of a switch (a node of `surfaces`), or of its derivative, at
        time t and state y. A large part of a derivative is read by its name (`surfaces.Parts`): its
        value at t and y, the first time that one is asked for. `steady` (`_Steady`, `_steady_sides`)
        holds the values of the sides that do not move in a step. With `eager`, the sides that the rates
        read are read together at the start (`_sides_of`); else each name as it is asked for."""
        trial = self._probe(t, y)
        sides = self._sides_of if eager else None
        found = dict(zip(self.sided, sides(t, y, trial.rates, steady))) if sides else {}
        units, parts = self.plan.units, self.parts.nodes

        def read(name):
            if name not in found:
                part = parts.get(name)
                # The selected arm of a named formula can ask for a comparison-scale
                # dependency outside the switch operands. Use the same trial state.
                found[name] = (
                    trial.value(name)
                    if part is None
                    else lazily(self.region.expression(part), read, units, t)
                )
            return found[name]

        return lambda node: float(lazily(self.region.expression(node), read, units, t))

    def choose(self, signs):
        """Install the same branches in the vector field and in its switch operands, and the entries that
        the keyed reads select on them (`_select_rows`). The keys of a read read none of its entries:
        where the entries that the branches before held leave a side that the rates read with no value
        (none, below a first key), the keys are read name by name (`_side`)."""
        self.vector.choose(signs)
        self.region.set(signs, {})
        if signs and self.region.lookups:
            try:
                operand = self._side(self.t, self.y)
            except failures.UNREAD:
                operand = self._side(self.t, self.y, eager=False)
            self._select_rows(self.region.selected_rows(self.run, signs, operand))

    def _select_rows(self, rows):
        """The entries that the keyed reads of the region select (`Region.selected_rows`,
        `Region.rank_members`), held in `selection` by their places: None where one selects none, below
        its first key, where the value of the read fails (`Vector.other`)."""
        for name, row in rows.items():
            self.selection[name] = None if row is None else self.region.entries(name).names.index(row)

    def _entries_of(self, name):
        """The keyed read `name` that the instance holds, as a read of resolved entries: the region's
        (`Region.entries`), else the plan's."""
        return self.region.entries(name) if name in self.region.lookups else self.plan.collections[name]

    def _branch_rates(self, t, y):
        """An unresolved or held face cannot choose an outgoing branch from its booked roundoff."""
        return self.field(t, y, allocation=True)

    def _classify(self, clocks, rested=()):
        """The side of each switch that the segment holds (`signs`), and the switches at rest on it
        (`rest`), from the state at its start (`surfaces.py`), layer by layer: the inner switches first,
        whose sides the outer ones read (`integrate.switch_layers`). A fixed clock holds the side that it
        gives (`clocks`). Off its band, a switch takes the side where it is; a contact takes the case of
        its rates of change on its two sides (`MovingTransfers._cases`, along `_fields`), and several at
        rest take the answer of their equivalent control (`surfaces.equivalent_control`): the layers are
        walked by `MovingTransfers._switch_signs`. A switch at which a rate steps (`jumps`) is
        a contact only on the switch: where its two sides are equal to their roundoff
        (`surfaces.on_switch`), where the step before located it (`contacted`), or where the segment
        before rests on it (`rested`). Elsewhere in its band it keeps the side that the steps through t
        held, where its gap at t is the one at their end and moves on in the direction in which it moved
        there (`MovingTransfers._kept`), also where a moment builds the set again; else it holds its
        band, as its comparison does there, to its first exit (the band rule, docs/language/numerics.md).
        The entries of the trace of the rests, with α, and of the repelling switches go to `noted`. A
        switch that the state cannot read is one that the segment does not read."""
        t = self.t
        trial = self.faces.trial(self.y)
        signs, resting, self.noted = dict(clocks), [], []
        self.choose(signs)
        self.held_comparisons = self._held_comparisons(t, trial)

        def cased(pair, found, minus, plus):
            if found == REPEL:
                self.noted.append((pair, 'repel', {'sides': (minus, plus)}))
            if found == REST:
                resting.append(pair)
            return 0 if found in (REST, REPEL) else found

        self._switch_signs(
            t,
            trial,
            signs,
            clocks,
            lambda pair: pair in self.contacted or pair in rested,
            self.choose,
            lambda: self._fields(trial),
            cased,
        )
        self.signs = signs
        if resting:
            self.rest = Rest(resting, signs)
            _, sides = self._corners(t, trial)
            self.rest.alpha = equivalent_control(sides, t, self.rest.pairs)
            for i, pair in enumerate(self.rest.pairs):
                minus, plus = float(sides[i, i + 1]), float(sides[i, 0])
                self.noted.append(
                    (pair, 'rest', {'alpha': float(self.rest.alpha[i]), 'sides': (minus, plus)})
                )

    def _fields(self, trial):
        """The field along which the contacts of a layer find their cases (`MovingTransfers._cases`):
        (along, the switches whose change the state cannot read there, the errors of such a read).
        `along(pairs)` gives the change of each switch over a short time along the field from the trial
        state, with the switches on the signs that `choose` installed (`surfaces.leaving`). A switch
        whose change the state cannot read there (a formula with no value at a state of the short time)
        joins the second."""
        t, unread = self.t, set()

        def slope(pair, side_at):
            def changes(at, y, rates):
                try:
                    return self._slope(pair, at, y, rates, self.last_carried, _Reader(side_at, at, y))
                except failures.UNREAD:
                    unread.add(pair)
                    return math.nan, math.inf

            return changes

        def along(pairs):
            # The switches of one field read the sides at each time and state of it once (`_side`), and
            # the evaluations of the field and of the sides keep what does not move from the first (`_Near`).
            reads = {}
            sides = _Near(self.vector, self.sided) if self._sides_of is not None else None
            plain = not self.levels and self.rest is None and self.outputs is None
            settings = _Near(self.vector, self.setting_names) if plain else None

            def side_at(at, y):
                key = (at, y.tobytes())
                if key not in reads:
                    reads[key] = self._side(at, y, None if sides is None else sides.steady(y))
                return reads[key]

            def rates(at, y):
                steady = None if settings is None else settings.steady(self.faces.trial(y))
                return self.field(at, y, allocation=True, steady=steady)

            slopes = [slope(pair, side_at) for pair in pairs]
            ways = leaving(slopes, rates, t, trial, rates(t, trial))
            return dict(zip(pairs, ways, strict=True))

        return along, unread, failures.UNREAD

    def _held_flags(self):
        return self.lower_flags, self.upper_flags

    def _operand_moves(self, node):
        return self.node_moves(node)

    def _event_store(self, row):
        """An event of a step names a store by its row."""
        return row

    def _trace(self, pair, kind, **details):
        """The entry of the trace of a switch that the segment rests on (`rest`) or leaves by the side rule
        (`repel`), with the flows that read it: once at its time."""
        part = switch_text(pair)
        for entry in reversed(self.recorder.trace):
            if entry.t != self.t:
                break
            if entry.kind == kind and entry.part == part:
                return
        self.recorder.entry(self.t, kind, part, flows=tuple(self.deciding.get(pair, ())), **details)

    def _noted_sharing(self, notes):
        """The entries of the trace of the notes of rule E of a decision (`_flags`), as the lines trace
        theirs (`Lines._noted`): each once at its time."""
        for f, words in notes:
            flow = self.flows[f]
            if not any(
                entry.kind == 'settle' and entry.part == flow and entry.detail('sharing') == words
                for entry in takewhile(lambda entry: entry.t == self.t, reversed(self.recorder.trace))
            ):
                self.recorder.entry(self.t, 'settle', flow, sharing=words)

    def _turns(self, solution, start, end):
        """The changes of the switches on one accepted step: each (time, pair, kind) at which a switch
        leaves the side that the segment holds (`signs`: an open side, 1 or -1, or its band, 0). A
        switch of a set with no stores has its own search (`Triggers.switching_time`); every other
        switch is read on the dense solution of the step (`_changes`). A switch at rest ends where its α
        reaches 0 or 1 (`_rest_ends`): its difference moves off zero only by the error of the steps."""
        found, watched = [], {}
        resting = () if self.rest is None else self.rest.pairs
        for pair, sign in self.signs.items():
            if pair in resting:
                continue
            if pair in self.labels:
                moving, affine, _ = self.labels[pair]
                at = self.run.triggers.switching_time(*pair, moving, sign, affine)
                if at is not None and start < at <= end:
                    found.append((at, pair, 'switch' if sign else 'band exit'))
            else:
                watched[pair] = sign
        if watched:
            found.extend(self._changes(watched, solution, start, end))
        return found

    def _steady_sides(self, solution):
        """What the reads of the switches keep through the step of the dense `solution` (`Vector.steady`):
        a store whose row of the step's polynomial is zero keeps its value through the step, so each side
        of a switch (`sided`) that reads only such stores and values that hold keeps the value of the
        first read, as the reads of the step cap do (`_read_field`). None where nothing holds, or where
        the solution is no polynomial of the solver."""
        if self._sides_of is None or not dense.is_step(solution):
            return None
        return self.vector.steady(self.sided, np.any(solution.Q, axis=1))

    def _unmoved(self, pair, still):
        """Whether a step keeps both sides of the switch `pair`: each name that their installed
        expressions read is of the values `still` that hold through it (`_steady_sides`), and neither
        reads the time. Its gap and its band are then those of the start of the step at each read."""
        names = nodes.names(self.region.expression(pair[0])) | nodes.names(self.region.expression(pair[1]))
        return 't' not in names and names <= still

    def _changes(self, watched, solution, start, end):
        """The changes of the switches `watched` ({pair: the side that the segment holds}) on one
        accepted step, which reads each of them at each time of `loop.reads` (docs/audit/README.md, 3.2:
        a change between two reads of the ends of a step is lost) and tests the side that it holds by
        the band rule (`locate.rule`, docs/language/numerics.md), in the band of the operands:

        - an open side that the step starts on ends at a switch when a read finds the difference at
          zero or past it: its root between the two reads (`locate.first_change`); a fixed clock, and a
          store on a line against a fixed value, have an exact time (`_held_root`);
        - an open side whose start is on its band, at its surface or past it, makes no event at the
          start: a read past the band on the other side ends it at a band exit, the first time past the
          band after the read before; after a read past the band on its own side, it ends at a switch
          as above. A start past the band on the other side (a moment that groups a switch holds its
          far side from up to the crossing tolerance before its time) is read the same way, with the
          far edge one band beyond its start;
        - a band ends at a band exit, the first time out of it after the read before (one band beyond
          the start on the side where a start out of the band is).

        A switch that the step holds from its start (on its open side, or in its band) is first searched
        on the whole step, as a step with no read between its ends is: that time holds where it is
        between the two reads (`located`). A switch that the start cannot read is one that the step does
        not read (`_classify`). One that a later read cannot read ends at a band exit at the
        first time at which it cannot be read. A change that cannot be located stops the run by name.
        The reads stop at the first read after a change: a later change does not come first.

        A read computes only the sides that move in the step (`_steady_sides`), and each side once. A
        switch whose sides the step does not move (`_unmoved`) has the gap and the band of its start at
        each read, so no read finds it past an edge of the band rule: the reads skip it. Where nothing
        that the switches read moves and no read can fail (one level, whose reads evaluate nothing
        else), the step reads such a switch at its start only."""
        units = self.plan.units
        comparisons = units.comparisons
        readers = {}
        steady = self._steady_sides(solution)
        still = frozenset(() if steady is None else steady.still)

        def reader(t):
            found = readers.get(t)
            if found is None:
                side, values = self._side(t, solution(t), steady), {}

                def found(node):
                    value = values.get(node)
                    if value is None:
                        value = values[node] = side(node)
                    return value

                readers[t] = found
            return found

        def gap(pair, t):
            read = reader(t)
            return read(pair[0]) - read(pair[1])

        def band(pair):
            """The comparison band of a switch at a time, in the units of its operands."""

            def width(t):
                read = reader(t)
                return float(comparisons.gap_band(*pair, read(pair[0]), read(pair[1]), 0.0)[1])

            return width

        def unread(pair):
            def fails(t):
                try:
                    gap(pair, t)
                except failures.UNREAD:
                    return -1.0
                return 1.0

            return fails

        events, held = [], {}  # held: {pair: (the edges that the step watches, the gap at the last read)}
        starts = {}  # the gap at the start of each switch that the step holds from its start
        reader(start)
        ends = []  # the stores' rates at the step's two ends, once, when a switch needs them
        # The switches that the reads skip, and whether the step reads them at its start only.
        unmoved, quiet = set(), steady is not None and not self.levels and still.issuperset(self.sided)
        for pair, sign in watched.items():
            try:
                first = gap(pair, start)
                if sign and first * sign > 0:
                    exact = integrate.fixed_clock(pair, reader(start), self.node_moves)
                    if exact is None:
                        exact = self._held_root(pair, first, solution, start, end, reader, ends)
                    if exact is not None and start < exact <= end:
                        events.append((exact, pair, 'switch'))
                        continue
                width = band(pair)
                start_band = width(start)
            except failures.UNREAD:
                continue
            value = first * sign if sign else first
            if self._unmoved(pair, still):
                if quiet:
                    continue
                unmoved.add(pair)
            held[pair] = rule(1 if sign else 0, value, width, start_band), first
            if value > 0 if sign else abs(value) <= start_band:
                starts[pair] = first

        def located(pair, before, t, whole, part):
            """The time of a change of `pair` that the read at t finds after the read before: the time
            that the search of the whole step finds (`whole`, the search of a step with no read
            between its ends), where it is in (before, t]; else the time that the search between the
            two reads finds (`part`)."""
            if whole is not None and (before, t) != (start, end):
                with suppress(*failures.UNREAD):
                    at = whole()
                    if at is not None and before < at <= t:
                        return at
            return self._locate(pair, part, before, t)

        for before, t in pairwise(loop.reads(start, end, self.run.cap)):
            if not held or any(at <= before for at, _, _ in events):
                break
            reader(t)
            for pair, (edges, last) in list(held.items()):
                if pair in unmoved:
                    continue
                sign = watched[pair]
                try:
                    now = gap(pair, t)
                    value = now * sign if sign else now
                    passed = next((edge for edge in edges if edge.past(value, t)), None)
                except failures.UNREAD:
                    fails = unread(pair)

                    def unreadable(fails=fails, before=before, t=t):
                        return first_change(fails, before, t, place=OUTSIDE, accepted=(1.0, -1.0))

                    events.append((self._locate(pair, unreadable, before, t), pair, 'band exit'))
                    del held[pair]
                    continue
                if passed is None:
                    held[pair] = edges, now
                    continue
                if passed.then:
                    # Out of the band on its own side: it ends at its next arrival at the surface.
                    held[pair] = passed.then, now
                    continue
                del held[pair]
                first = starts.get(pair)
                if passed.kind == ARRIVAL:
                    within = integrate.contact_band(pair, reader, units)

                    def crossing(low, high, accepted, pair=pair, sign=sign, within=within):
                        return first_change(
                            lambda at: gap(pair, at),
                            low,
                            high,
                            held=None,
                            side=sign,
                            accepted=accepted,
                            within=within,
                        )

                    whole = None
                    if first is not None:

                        def whole(crossing=crossing, pair=pair, first=first):
                            return crossing(start, end, (first, gap(pair, end)))

                    part = partial(crossing, before, t, (last, now))
                    events.append((located(pair, before, t, whole, part), pair, 'switch'))
                else:

                    def exit_(low, high, pair=pair, sign=sign, edges=edges):
                        return first_change(lambda at: gap(pair, at), low, high, held=sign, edges=edges)

                    whole = None
                    if not sign and first is not None:

                        def whole(exit_=exit_):
                            return exit_(start, end)

                    part = partial(exit_, before, t)
                    events.append((located(pair, before, t, whole, part), pair, 'band exit'))
        return events

    @staticmethod
    def _locate(pair, find, start, end):
        """The time in (start, end] that `find()` gives for a change of the switch `pair` between two
        reads of a step. A search that cannot give one stops the run by name."""
        try:
            at = find()
        except failures.UNREAD as problem:
            at, why = None, f': {problem}'
        else:
            why = ''
        if at is None or not start < at <= end:
            raise SimulationError(
                f'the switch ({nodes.text(pair[0])}, {nodes.text(pair[1])}) changes its side between '
                f'{start!r} h and {end!r} h, and the time of the change cannot be found{why}',
                kind='contact_uncertified',
            )
        return at

    def _held_root(self, pair, first, solution, start, end, reader, ends):
        """The crossing of a store with a fixed threshold when the store moves at one rate through
        the whole step: the start plus the gap over that rate. A root search on the dense output
        lands a place or two to either side of it, and which side depends on the platform's
        arithmetic. None unless the rate is the same at both ends and the root is in the band, and where
        the rates have no value at an end of the step (a line that ends where they have none,
        `loop.accept_step`): the reads of the step find the root then."""
        sides = [
            (self.place[node.name], direction)
            for node, other, direction in ((pair[0], pair[1], 1), (pair[1], pair[0], -1))
            if isinstance(node, nodes.Ref) and node.name in self.place and not self.node_moves(other)
        ]
        if not sides:
            return None
        k, direction = sides[0]
        if not ends:
            try:
                with self._reading_rates():
                    ends.extend(self._net(self.values(at, solution(at))[1]) for at in (start, end))
            except failures.UNREAD:
                ends[:] = None, None
        if ends[0] is None or ends[1] is None:
            return None
        rate = ends[0][k]
        if not rate or rate != ends[1][k]:
            return None
        at = first_change(None, start, end, exact=Line(start, first, direction * rate), held=None)
        if at is None:
            return None
        read = reader(at)
        if not integrate.contact_band(pair, reader, self.plan.units)(at, read(pair[0]) - read(pair[1])):
            return None
        return at

    def switched_at(self, t):
        """The settings whose actual switching root was reached at this instant."""
        if t != self.t:
            return set()
        return {flow for pair in self.contacted for flow in self.deciding.get(pair, ())}

    def decide(self, paid=False):
        """The door where the way decides the start of its next segment when it has no step (`_start`):
        where it starts (`begin`), where it makes its next step (`_prepare_step`), where it stands at the
        horizon (`finish`), and in each settling of a moment, for each way that stays there, and where a
        checkpoint makes the ways again (`Ways.decide`). A way that follows others asks them to decide
        first, as what it decides reads them. A read decides nothing: it reads what the door decided
        (`_decided`), so the place of a decision and of its entries in the trace does not depend on
        what the run reads, or on where it stops. The step that starts from the decision pays for its
        evaluations (`paid`: here, else at its start, `_pay_decision`), and a way without stores decides
        again there, as its producers can have moved since; at the other places a decided way stays as it
        is. Gives whether this way or one that it follows decided here (a step that starts from the
        decision decides or reads it, `paid`): a decision changes what a read of the way gets."""
        if self.pending is not None or self.solver is not None:
            return False
        found = False
        for way in dict.fromkeys(self.following.values()):
            found = way.decide() or found
        if paid:
            self._at_course(self._start())
            return True
        if self.decided or (self.outputs is not None and self.selected):
            return found
        with self._reading_rates():
            self._at_course(self._start())
        return True

    def _at_course(self, decided):
        """A decision that the door made (`decide`, `decided`) is a function of the state at the start of
        its segment: the first decision at a course changes what the reads give, and the course grows
        (`Way.course`). A decision again at the same course changes nothing: a way that a checkpoint
        made again decides again from its saved state (`decided` is derived, `decision_course` is
        saved), and a way without stores decides at each call, where what changes is the steps of its
        producers, which have courses of their own. The sets of the way move together: each change
        grows the course of each of them, and that of its first set is the course of the way."""
        if decided and self.decision_course != self.course_of(self.key):
            self.next_course()
            self.decision_course = self.course_of(self.key)

    def _decided(self):
        """A read of a way that has no step reads the decision of its next segment, which the door made
        (`decide`). A way that has neither is a fault of the engine: a read never decides."""
        if (
            self.pending is None
            and self.solver is None
            and not self.decided
            and not (self.outputs is not None and self.selected)
        ):
            raise InternalFault(
                f'a read of the set {self.key} at {digits(self.t)} h finds no step and no decision of its '
                'next segment: a way decides at its door (Sparse.decide)'
            )

    def _start(self):
        """Where a step starts: the entries that the keyed reads hold, the flags of the bounds, and the
        sides of the switches and the rest on them (`_classify`), from the door only (`decide`). A
        stateful way decides once for each start state: the door can decide before the step does (in a
        settling, `Ways.decide`), and the step reads that decision and pays for its evaluations then
        (`_pay_decision`). A way without stores reads its producers just after t, and their steps can
        change between two steps, so it decides at each call. Gives whether it decided (`_decide`)."""
        if self.outputs is not None and self.selected:
            return False
        if not self.stores:
            self._decide()
            self.decided = True
            return True
        if self.decided:
            return False
        unpaid = self.evaluations is None
        if unpaid:
            self.unpaid = 0
        try:
            self._decide()
            cost = self.unpaid
        finally:
            if unpaid:
                self.unpaid = None
        self.decided, self.decision_cost = True, cost if unpaid else 0
        return True

    def _pay_decision(self):
        """The step that starts from a decision that the door made with no payment (`decide`: where the
        way starts, or in a settling) pays for its evaluations, as if it had decided itself."""
        cost, self.decision_cost = self.decision_cost, 0
        if cost and self.evaluations is not None:
            self._spend(cost, each=True)

    def _undecide(self):
        """The start state changes: its decision and an unpaid cost of it go."""
        self.decided, self.decision_cost = False, 0

    def _decide(self):
        """The decision of a segment from the state at its start: the entries of the keyed reads, the
        sides of the fixed clocks, the flags of the bounds, the sides of the switches and the rest on
        them (`_classify`), and the flags again with those sides. A rest decided with flags that these
        change is decided again with them: a store that its bound holds at the level of a switch moves
        at its held rate there, so the switch takes the side that holds, or rests at the α of the held
        rates. The trace then records the rests and the repelling switches of the segment. The answer
        that the last read of the rates kept goes (`_read_values`). Where a rate of the program's own
        branches has no value at the start, the first flags give way to those of the sides: a square root
        just past its root, on the side that the band reads there, where the switch keeps the side that the
        steps through the start held (`MovingTransfers._kept`), has no value on a side that the segment does
        not take. A rate that has no value with the sides that it takes stops the run there."""
        self._rates_read = None
        self.vector.forget()
        self.choose({})
        rested, self.rest = (() if self.rest is None else self.rest.pairs), None
        if self.run.consumed:
            self.contact_clocks.update(self.run.consumed_in(self.surfaces, self.t))
            self.contacted = tuple(dict.fromkeys((*self.contacted, *self.contact_clocks)))
        self.select(self.t, self.y)
        # The clock switches before the new segment decides which stores stay on their bounds.
        _, _, clocks = integrate.clock_sides(
            self.surfaces,
            self.t,
            self._side(self.t, self.y),
            self.node_moves,
            consumed=self.contact_clocks,
        )
        self.choose(clocks)
        try:
            notes = self._flags()
        except failures.UNREAD:
            notes = None  # no value on the program's own branches: the flags of the sides settle (see above)
        self._classify(clocks, rested)
        self._rank()
        if notes is None or (self.signs and any(mask.any() for mask in self.faces.flags(self.y))):
            decided = self.lower_flags, self.upper_flags
            notes = self._flags()  # compute bound release with the actual outgoing branches installed
            if self.rest is not None and not (
                np.array_equal(decided[0], self.lower_flags) and np.array_equal(decided[1], self.upper_flags)
            ):
                self.rest = None
                self._classify(clocks, rested)
                self._rank()
        if self._traced():
            for pair, kind, details in self.noted:
                self._trace(pair, kind, **details)
            self._noted_sharing(notes)
        self.note_rates(self.t, self.signs, self._held_rows())
        if self.outputs is not None:
            self.held_rates = {name for name in self.recorded if self._holds(name)}
            self.selected = True

    @property
    def rated(self):
        """The settings that read a switch or a keyed read on the sides of a segment (`_Structure`)."""
        return self.structure.rated

    def _held_rows(self):
        """The entry that each keyed read of the settings holds through the segment (`selection`), by its
        engine name: of a keyed read by the time, the entry at the time that it holds; None below the
        first key."""
        rows = {}
        for name, held in self.selection.items():
            if name in self.stepped:
                try:
                    rows[name] = self.run.stepped_of(name).name_at(held)
                except ExpressionError:
                    rows[name] = None
            elif held is not None:
                rows[name] = self._entries_of(name).names[held]
        return rows

    def _rank(self):
        """The rows of the moving keyed reads on the sides of the segment, and the key comparisons that
        certify them (`Region.rank_members`)."""
        if not self.region.lookups:
            return
        rows, ranks = self.region.rank_members(
            self.run,
            self.signs,
            self.t,
            self.y,
            self._side,
            self._branch_rates,
            self.node_moves,
            self.contacted,
        )
        self.signs.update(ranks)
        self._select_rows(rows)
        self.rank_switches = {
            pair: {flow for name in names for flow in self.lookup_flows.get(name, ())}
            for pair, names in self.region.rank_owners.items()
        }

    def _holds(self, name):
        """Whether the chosen arithmetic reads only values held on this segment. It walks the names of
        each node in their order, and keeps each constant that it reads first (`constant`) in that
        order, up to the first name that does not hold."""
        seen, pending = set(), [name]
        while pending:
            key = pending.pop()
            if key in seen:
                continue
            seen.add(key)
            kind = self.vector._kind(key)
            if kind in ('member', 'formula'):
                node = self.vector.nodes.get(key, self.vector.formulas[key].node)
                pending.extend(sorted(nodes.names(node), reverse=True))  # popped in the order of the names
            elif key in self.selection:
                if kind == 'stepped':
                    pending.append(self.run.stepped_of(key).name_at(self.selection[key]))
                elif self.selection[key] is not None:
                    pending.append(self._entries_of(key).names[self.selection[key]])
            elif kind != 'constant':
                return False
        return True

    def pattern(self, t, y):
        """The sparse pattern of the Jacobian for the flags of the segment, from the state y at time t."""
        net, count = self.net, len(self.stores)
        instant = Instant(
            net,
            self.asked(t, self.faces.trial(y)),
            self.lower_flags,
            self.upper_flags,
        )
        reads = [list(found) for found in self.reads]
        coupled = [f for f in range(len(self.flows)) if instant.coupled(f)]
        for part in instant.parts(coupled):
            joined = sorted({s for f in part for s in self.reads[f]})
            for f in part:
                reads[f] = joined
        rows, columns = [], []
        for c, f in enumerate(net.of.tolist()):
            for end in (net.source[c], net.sink[c]):
                if end >= 0:
                    rows += [end] * len(reads[f])
                    columns += reads[f]
        rows += list(range(count))
        columns += list(range(count))
        return sp.csr_array((np.ones(len(rows)), (rows, columns)), shape=(count, count))

    # ---- the segments -----------------------------------------------------------------------------

    def _flags(self):
        """The flags of a new segment: a store on a bound is held there while its sharing keeps it,
        by the rule of every method (`surfaces.held_flags`): where its sharing with it free moves it back
        past the bound that it left, no rates hold just after the moment and the run stops by name.
        Gives the notes of rule E of the sharing with the flags that hold (`_given`), which the trace
        shows with the decision (`_decide`). A store that the steps through the start moved toward a
        bound inside its band is free where its sharing goes on moving it there (`Run.approaching`)."""
        y = self.y
        at_lower, at_upper = self.faces.flags(y)
        going = np.array(self.run.approaching(self.stores, self.t, y), dtype=int)
        self.held_levels = y

        def nets(low, high, watched):
            self.lower_flags, self.upper_flags = low, high
            self.sharing_notes = []
            return self.field(self.t, y, allocation=True, watched=watched)

        try:
            self.lower_flags, self.upper_flags = held_flags(
                at_lower, at_upper, nets, lambda i: self.stores[i], going=going, rests=self.faces.rests(going)
            )
            notes = self.sharing_notes
        finally:
            self.sharing_notes = None

        self.armed_faces = self.faces.armed(self.lower_flags, self.upper_flags, releases=self.held_levels)
        if self.constant_requests:
            self.amounts.held_solution(self.last_carried, self.t)
            self.held_since = self.t
            self.held_slopes = self._net(self.last_carried)
        return notes

    def _collocated(self, solution):
        """Whether the dense `solution` of a step gives the recorder one piece of each value for the
        whole step from what it computed (`_record`): a step of the solver of a set with stores, whose
        books sampled the network at its start and at its nodes (`CollocationRates.finish` gives each
        step of the solver its `samples`, None where they did not). A set with no stores has no solver
        (its step holds its state); `component.ComponentWay` also has closed forms."""
        return bool(self.stores) and solution.samples is not None

    def _record(self, solution, start, end):
        """Build the incoming history on its original smooth interval using this installation. A
        solver's step gives one piece of each value from what it computed (`record.collocated`): a
        store's dense cubic, through its start and its nodes, and a flow's cubic through what the
        network gave there (`transfers.CollocationRates`), or where the flow jumped at the start, the
        quadratic through the nodes that the step integrated (`_collocated`). Another step reads what
        the network gives on the interval (`record.fitted`)."""
        samples = solution.samples if self._collocated(solution) else None
        if self.constant_requests:
            if start == self.held_since:
                for k in self.kept_stores:
                    yield self.stores[k], [(start, float(self.held_levels[k]), float(self.held_slopes[k]))]
        elif self.kept_stores:

            def states(times):
                return np.array([solution(at)[self.kept_stores] for at in times])

            if samples is not None:
                times = solution.t_old + solution.h * np.concatenate(([0.0], C))
                columns = collocated(solution.t_old, solution.h, states(times))
            else:
                tolerance = np.maximum(self.atol[self.kept_stores], FIT_LEAST_TOLERANCE)
                columns = fitted(states, start, end, tolerance, [self.stores[k] for k in self.kept_stores])
            for k, rows in zip(self.kept_stores, columns, strict=True):
                yield self.stores[k], rows

        if self.kept_flows and not self._composed():
            tolerance = np.array(
                [self.recorder.tolerance.get(self.recorded[k], FIT_RATE_TOLERANCE) for k in self.kept_flows]
            )
            if samples is not None:
                rows = np.array([sample[1][self.kept_flows] for sample in samples])
                columns = collocated(solution.t_old, solution.h, rows, jumps=tolerance)
                for k, pieces in zip(self.kept_flows, columns, strict=True):
                    yield self.recorded[k], pieces
                return

            def delivered(times):
                rows = []
                for at in times:
                    try:
                        rows.append(self.values(at, solution(at))[0][self.kept_flows])
                    except (SimulationError, ExpressionError, ArithmeticError) as problem:
                        raise _RateSample(float(at), problem) from problem
                return np.array(rows)

            with self._reading_rates():
                columns = fitted(
                    delivered, start, end, tolerance, [self.recorded[k] for k in self.kept_flows]
                )
            for k, rows in zip(self.kept_flows, columns, strict=True):
                yield self.recorded[k], rows

    def _composed(self):
        """Whether the record composes the rates of a step from the histories of what they read, with
        no sample of the network on the step (`Recorder._rate_interval`): the outputs of a set with no
        stores, where they hold, or have no switch and no stepped read (`_anchor`)."""
        return self.outputs is not None and (bool(self.held_rates) or not (self.surfaces or self.stepped))

    def _fit_incoming(self, start, end):
        """The fit of the pending step from start to end for the record (`_record`), as far as the
        network gives its rates: (the end of the fit, its rows, and the failure of the rates there, or
        None where the fit reaches `end`). A sample that has no value limits the fit. The first time at
        which the rates have no value is located once (`_first_failure`), and the span before it is
        fitted once: a fit never starts again for each failed sample."""
        problem = None
        while end > start:
            try:
                return end, tuple(self._record(self.pending[2], start, end)), problem
            except _RateSample as failure:
                # All samples lie strictly before the right endpoint.
                if not start <= failure.at < end:
                    raise InternalFault(
                        f'a rate sample at {digits(failure.at)} h, outside the fit from {digits(start)} h '
                        f'to {digits(end)} h'
                    ) from failure
                end, problem = self._first_failure(start, failure)
        return start, (), problem

    def _first_failure(self, start, failure):
        """(the first time at which the network gives no rates on the pending step, the failure there),
        between `start` and the sample that failed (`failure`, a `_RateSample`): the first
        representable time at which a sample fails, after one at which it has a value, by halving
        (`locate.first_change`, placed `OUTSIDE`). So each sample of a fit that ends there is before
        it, and has a value where the rates have none from one time on. A step that has no rates at
        its start gives its start."""
        solution, found = self.pending[2], {failure.at: failure.problem}

        def valued(at):
            """1 where the network gives the rates at the time `at`, and -1 where it has none."""
            if at not in found:
                try:
                    with self._reading_rates():
                        self.values(at, solution(at))
                    found[at] = None
                except (SimulationError, ExpressionError, ArithmeticError) as problem:
                    found[at] = problem
            return 1.0 if found[at] is None else -1.0

        first = failure.at
        if valued(start) < 0:
            first = start
        elif first > start:
            located = first_change(valued, start, first, place=OUTSIDE, accepted=(1.0, -1.0))
            if located is not None and valued(located) < 0:
                first = located
        return float(first), found[first].with_traceback(None)

    def _valued_end(self):
        """(the end of the pending step, None) where the network gives the rates at that end, and else
        what `_first_failure` gives from there: the read of a step that no solver made at its end, as
        the last node of a step of the solver is at its end. It is the one read of the rates of a step
        that the record composes (`_composed`), and it sees past the last sample of a fit."""
        pending = self.pending
        try:
            with self._reading_rates():
                self.values(pending.end, pending.solution(pending.end))
        except (SimulationError, ExpressionError, ArithmeticError) as problem:
            return self._first_failure(pending.start, _RateSample(float(pending.end), problem))
        return pending.end, None

    def _valid_end(self):
        """The end of the pending step that no solver made (a set with no stores, a closed form of
        `component.ComponentWay`), once its record is made (`_incoming_rows`). Such a step reads its
        rates only for its record, so the samples of the fit of the record find a rate that has no
        value from a time of the step on, and a read at the end of the step (`_valued_end`) one that
        loses it after the last sample, or where the record composes the rates and reads no sample
        (`_composed`). Where the end finds an earlier failure, the span before it is fitted once.
        The side that the own contact of the step leaves may have no value at that contact, which is
        known to within the crossing tolerance (`Numerics.crossing`): a failure that close to it is
        the contact, and the step keeps its end. Else the step ends at the failure: the run arrives
        there, as it arrives at the end of the last step that a solver accepts before a rate fails,
        and the next step, which has no rates at its start, stops the run there
        (`loop.rate_failure`). Each history ends at the stop: no read of the record follows a piece
        past it."""
        end, rows, problem = self._incoming_rows()
        pending = self.pending
        if problem is None:
            end, problem = self._valued_end()
            if problem is not None and pending.ended and pending.end - end <= self.plan.numerics.crossing:
                end, problem = pending.end, None
            elif problem is not None and pending.start < end and not self._composed():
                failure = problem
                end, rows, problem = self._fit_incoming(pending.start, end)
                problem = failure if problem is None else problem
        if problem is None or end >= pending.end:
            return pending.end
        if end <= pending.start:
            raise loop.rate_failure(pending.start, problem) from None
        self.pending = loop.Step(pending.start, end, pending.solution, np.array(pending.solution(end)), False)
        self.contacts, self.band_contacts = [], []
        self._history_end, self._history_rows = end, (end, rows, None)
        return end

    def _incoming_rows(self):
        """Every view of this step reads the same grid and polynomial coefficients. A solver's step
        has one piece of each value for the whole step (`_record`), which covers each prefix and a
        coalesced contact beyond its end; a set with no stores fits its interval, and extends it to
        the moment that its end joins. That extension is the moment, not a span of the step: where
        the rates of the step have no value on it (the side that a contact of the step leaves), the
        rows end where they have one, as at the own contact of a step (`_valid_end`). The next step
        starts at the moment, with the decisions made there; where it has no rates there, it stops
        the run there (`loop.rate_failure`)."""
        if self._history_rows is None:
            if self._collocated(self.pending[2]):
                rows = tuple(self._record(self.pending[2], self.pending[0], self._history_end))
                self._history_rows = math.inf, rows, None
            else:
                self._history_rows = self._fit_incoming(self.pending[0], self._history_end)
        end, rows, problem = self._history_rows
        # A coalesced contact can extend the dense step to the authored clock.
        # All observations use that actual extension, including the terminal flush.
        extension = max(self.pending[1], self.t)
        if extension > end and problem is None:
            reached, extra, problem = self._fit_incoming(end, extension)
            if problem is not None and self.run.clock.within(end, extension):
                reached, problem = extension, None
            self._history_rows = reached, rows + extra, problem
        return self._history_rows

    def has_unrecorded(self, t):
        """A positive part of the pending step through t has not yet reached the recorder. A step of the
        solver gives the recorder one piece of each value for the whole step (`_record`): once a cut
        inside it recorded the step (`cut`), the recorder holds it as far as its end."""
        if self.pending is None:
            return False
        start, end, solution = self.pending[:3]
        after = start if self.recorded_through is None else max(start, self.recorded_through)
        if after > start and self.t <= end and self._collocated(solution):
            return False
        return after < min(t, max(end, self.t))

    def trajectory_rows(self, t):
        """Canonical unposted openings strictly before t, shared by demand views and the live recorder."""
        if not self.has_unrecorded(t):
            return
        start, pending_end = self.pending[:2]
        t = min(t, max(pending_end, self.t))
        after = start if self.recorded_through is None else max(start, self.recorded_through)
        end, rows, problem = self._incoming_rows()
        if problem is not None and t > end:
            raise problem
        for name, pieces in rows:
            first = 0 if after == start else bisect_left(pieces, after, key=_opening)
            limit = len(pieces) if t >= end else bisect_left(pieces, t, key=_opening)
            if first == limit:
                continue
            yield name, pieces if first == 0 and limit == len(pieces) else pieces[first:limit]

    def record_through(self, t, recorder=None):
        """Write a pending prefix, to the booked position at most. A detached recorder leaves the live
        history frontier unchanged."""
        if not self.has_unrecorded(t):
            return
        t = min(t, self.t)
        self._record_pieces(self.trajectory_rows(t), float(t), recorder)

    def record_accepted(self, t):
        """At a failure at time t, once the step is booked to t (`Ways.record_accepted`): record the
        booked prefix, as far as its rate history can be read (`_incoming_rows`)."""
        t = min(t, self.t)
        if self.has_unrecorded(t):
            end, _, problem = self._incoming_rows()
            self.record_through(min(t, end) if problem is not None else t)

    def _history_span(self):
        """The end of the pending step, whose rows the recorder makes once (`_incoming_rows`)."""
        self._history_end = self.pending[1]
        self._history_rows = None

    def commit_through(self, t):
        """Pay the physical transfer through t once, independent of history observations."""
        if self.pending is None:
            return
        start, end, solution, _, _ = self.pending
        start = max(start, self.t)
        if t <= start:
            return
        self._accept(solution, start, t)
        self.t = float(t)
        self.y = self.pending[3] if t == end else np.array(self._dense(solution, t), dtype=float)
        self._drift = None
        self._undecide()

    def _event_words(self, name, kind):
        """An event of a step in the words of a stop (`_failed`): a change of a key, a kink of the
        sharing, or, for a store, its level against the band of its bound (`numerics.bound_band`)."""
        if kind == 'key':
            return f'a change of the key {name}'
        if kind == loop.KINK:
            return f'a kink of the sharing ({name})'
        lower = kind == 'lower bound' or (kind == 'release' and self.lower_flags[name])
        bound = float((self.lower if lower else self.upper)[name])
        floor = (self.faces.low_floor if lower else self.faces.high_floor)[name]
        level = float(self.y[name])
        band = float(bound_band(self.faces.factor, floor, level))
        side = 'lower' if lower else 'upper'
        return (
            f'a {kind} event of {self.stores[name]}, whose level {level!r} is '
            f'{level - bound!r} from its {side} bound {bound!r}, against a band of {band!r}'
        )

    # ---- the interface of a way (`ways.py`) ------------------------------------------------------

    def begin(self):
        """Decide the start of the first segment (`decide`): an algebraic output pays for it, as it pays
        for its anchor at its sharing (its smooth span reads its input histories); the first step of any
        other way pays for it at its start."""
        self.decide(paid=self.outputs is not None)
        if self.outputs is not None:
            self._anchor()

    def _anchor(self):
        numbers = self.values(self.t, self.y)[0]
        for k in self.kept_flows:
            name = self.recorded[k]
            held = name in self.held_rates or self.surfaces or self.stepped
            self.recorder.add(name, self.t, float(numbers[k]), 0.0 if held else None)

    def retire(self, key):
        """The set leaves the run's ways."""
        self.alive = False
        self.next_course()

    def make_next(self, limit=None):
        """Make the next step of the solver, where the way has none: a store that reaches a bound,
        or leaves the bound that holds it, ends it there. A trial of a look ahead makes its steps to
        `limit` at the latest (`lookahead`)."""
        if self.pending is not None:
            # A prepared step stays valid until its end or a moment that touches the way (`stands`).
            return
        # A way with stores keeps its step across a moment that leaves it as it is (`stands`): only its
        # own events and the band of the horizon end the step. A way without stores ends its step at
        # each moment, at the band of the run's next known moment at the latest (`Run.limit`).
        bound = self.run.clock.reach(self.plan.horizon) if self.stores else self.run.limit
        self._prepare_step(bound if limit is None else min(limit, bound))

    def peek(self):
        """The end of the next step of the solver (`make_next`), or inf for a way with none: a read."""
        return math.inf if self.pending is None else self.pending[1]

    def _snapshot(self):
        """What a trial step changes, for `_restore`: the step with its contacts and history, the
        rate samples of the step, the evaluations and the state of the step. Committed transfers,
        history and positions are not part of a trial, nor the time of the run (`Run.trial`)."""
        return (
            self.capture,
            (
                self.last_carried,
                self.brief,
                self.brief_from,
                self.last_step,
                self.contacts,
                self.band_contacts,
                self.pending,
                self._history_end,
                self._history_rows,
                self.evaluations,
                self.decided,
                self.decision_cost,
                self.course if self.course is None else dict(self.course),
                self.decision_course,
            ),
        )

    def _restore(self, snapshot):
        """Discard a trial (`_snapshot`): what it changed is as it was, and none of its evaluations is
        charged. The way drops its solver: its next step starts a new one."""
        capture, fields = snapshot
        (
            self.last_carried,
            self.brief,
            self.brief_from,
            self.last_step,
            self.contacts,
            self.band_contacts,
            self.pending,
            self._history_end,
            self._history_rows,
            self.evaluations,
            self.decided,
            self.decision_cost,
            self.course,
            self.decision_course,
        ) = fields
        self.solver, self.capture = None, capture

    def _closed(self, until):
        """A segment from the present that a closed form gives, with no step of the solver, as a
        pending step and its contacts: none here (`component.ComponentWay` has closed forms)."""
        return None

    def _new_solver(self, t, y, until, *, test=True, limit=None):
        """A new solver of the segment from the state y at time t toward `until` (`loop.solver`), with
        the first step `last_step`, the rates of its steps (`CollocationRates`) and its step cap
        (`loop.Cap`). It tests what the connections ask at its start (`test`), as a new segment does;
        a trial past the end of a kept step does not, as the step tested its end (`lookahead`). The
        solver that goes on from a kept step with its decision starts from the limit of the step cap of
        the solver that made the step (`limit`, `kept`), as that solver would have gone on."""
        numerics = self.plan.numerics
        opening = []

        def field(at, state):
            change = self.field(at, state)
            if not opening:  # Radau's first evaluation, at its start, before any step
                opening.append((at, self.last_rates))
            return change

        # Time-keyed rows remain selected until the scheduled key. The incoming trial
        # may extend through its time band to bracket a simultaneous store bound.
        self.below = False
        self.kink_cut = None
        self.solver = loop.solver(
            field,
            t,
            y.copy(),
            until,
            step=self.last_step,
            rtol=numerics.rtol,
            atol=self.atol,
            sparsity=self.pattern(t, y),
        )
        if test:
            self._test_requests(t, y)  # the start of the segment, which Radau evaluated
        self.capture = CollocationRates(
            self.solver,
            lambda: self.last_rates,
            opening[0],
            legs=itemgetter(0),
            again=self._sample,
            missed=self._missed,
        )
        # The cap compares the stores that no bound holds, and each held store that the field moves
        # off its bound (`_compared`), with the field of `_read_field`.
        self.step_cap = loop.Cap(
            self.run.cap,
            self._read_field,
            numerics.rtol,
            self.atol,
            numerics.crossing,
            rows=self._compared,
            timeless=self.timeless,
        )
        if limit is not None:
            held = self.step_cap.limit
            held.allowed, held.wait, held.after = limit
        self.first = t

    def _prepare_step(self, until):
        """The next step of the way, toward `until`, as its pending step; none where the way stands
        at `until` already, or where a producer commits its due step first."""
        if self.t >= until:
            return
        if not self.stores:
            choose = not self.selected
            self.decide(paid=True)
            if choose and self.outputs is not None:
                self._anchor()
            # Each producer has its next step before this one reads its end, in the order of the
            # names of its rates (`following`), which no place in memory decides.
            followed = dict.fromkeys(self.following.values())
            for way in followed:
                way.make_next()
            until = min((until, *(way.peek() for way in followed)))
            if until <= self.t:
                return  # the producer commits its due step before the next window
            with self.run.trial(self.t):
                self.contacts, self.band_contacts = list(self._turns(lambda at: self.y, self.t, until)), []
            end = min((at for at, _, _ in self.contacts), default=until)
            self.pending = loop.Step(self.t, end, lambda at: self.y, self.y, bool(self.contacts))
            self._history_span()
            self._valid_end()
            self.next_course()
            return
        if self.solver is None:
            self.decide(paid=True)
            self._pay_decision()
            self.below = False
            limit, self.kept_limit = self.kept_limit, None
            closed = self._closed(until) if self.rest is None else None
            if closed is not None:
                self._test_requests(self.t, self.y)  # the start of the segment, which it evaluated
                self.pending, self.contacts = closed
                self.band_contacts = []
                self._history_span()
                self._valid_end()
                self.next_course()
                return
            self._new_solver(self.t, self.y, until, limit=limit)
        solver = self.solver
        # The timeline opens its next window: the solver goes on toward its new bound. Radau stops
        # exactly at its bound: where only the window of the run ended there, the accepted state, the
        # Jacobian and the control of the step size stay valid.
        end_at(solver, until)
        self.below = False
        # A step that an event cuts ends at another state than the one that the solver accepted: the
        # next segment starts there and tests it (`_test_requests`). The step is a trial at the time
        # of the solver, ahead of the run in a look ahead (`lookahead`).
        with self.run.trial(solver.t):
            self.pending, self.contacts = loop.accept_step(
                solver,
                (
                    self._faces,
                    self._keys,
                    self._releases,
                    self._switches,
                    self._rest_ends,
                    self._kinks,
                    self._breaches,
                ),
                guard=self.guard_for(self.region.signs),
                counter=self,
                crossing=self.plan.numerics.crossing,
                failed=self._failed,
                first=self.first,
                cap=self.step_cap,
                capture=self.capture,
                accepted=self._test_requests,
            )
        self.band_contacts = []
        self._history_span()
        self.next_course()

    # The watches of a step (`loop.accept_step`): each gives (time, owner, kind) on the dense solution of
    # the step.

    def _faces(self, solution, start, end, y):
        """The stores that reach or leave a bound on the step (`armed_faces`, by the band rule): on the
        lines of their held rates where the requests hold through the segment (`constant_requests`: the
        record and the cut put the stores on them), else on the dense output of the step."""
        if self.constant_requests:
            return self.armed_faces.on_lines(self.held_since, self.held_levels, self.held_slopes, start, end)
        return self.armed_faces.crossings(solution, start, end, y)

    def _keys(self, solution, start, end, y):
        """The keys of the keyed reads that change on the step."""
        for name, select in self.switching:
            at = self._switch(solution, start, end, name, select)
            if at is not None:
                yield at, name, 'key'

    def _switches(self, solution, start, end, y):
        """The switches that change on the step (`_turns`)."""
        return self._turns(solution, start, end)

    def _rest_ends(self, solution, start, end, y):
        """The end of the rest of the segment on the step (`surfaces.Rest`): the first time at which an α
        reaches 0 or 1, read at each time of `loop.reads` and located between two reads
        (`locate.first_change`). The reads are observations: they charge no evaluation."""
        rest = self.rest
        if rest is None:
            return
        found = {}

        def alpha(t):
            if t not in found:
                with self._reading_rates():
                    found[t] = control(self._corners(t, self.faces.trial(solution(t)))[1])
            return found[t]

        for before, after in pairwise(loop.reads(start, end, self.run.cap)):
            ends = []
            at = alpha(after)
            for j, pair in enumerate(rest.pairs):
                if at is None or at[j] <= 0:
                    ends.append((pair, lambda t, j=j: _part(alpha(t), j)))
                if at is None or at[j] >= 1:
                    ends.append((pair, lambda t, j=j: 1 - _part(alpha(t), j)))
            located = []
            for pair, part in ends:
                time = first_change(part, before, after, held=1)
                if time is not None:
                    located.append((time, pair, 'rest end'))
            if located:
                yield min(located, key=itemgetter(0))
                return

    def _breaches(self, solution, start, end, y):
        """The first time on the step at which a request is below zero by more than its band (the rule of
        its sign, `engine.requests`), where an evaluation of the step found a request below zero
        (`below`): read at each time of `loop.reads` and located between two reads to the crossing
        tolerance (`locate.first_change`). The reads are observations: they charge no evaluation. Each
        read is of the request that the segment holds: up to the first change of a switch or a key on
        the step, which ends the step first (`loop.accept_step`), that is the request in force. Where no
        change comes first, the step ends at that time, and the next segment, which starts there, stops
        the run there with the kind `bad_setting` (`_test_requests`; docs/design/decisions.md, change
        48). On a rest, each read is that of the test at the end of a step (`_test_requests`)."""
        if not self.below:
            return
        within = within_band(self.plan.units.comparisons, self.request_nodes)
        found = {}

        def breached(t):
            """The place of the first request that stops the run at time t (`requests.breach`), or None."""
            if t not in found:
                try:
                    with self._reading_rates():
                        values = self._requests_at(*self._held(t, solution(t)))
                    found[t] = breach(values, within=within, exempt=self.exempt)
                except loop.FAILED:
                    found[t] = None  # a read that fails, as an evaluation of the step can, finds none
            return found[t]

        def kept(t):
            return 1.0 if breached(t) is None else -1.0

        if breached(start) is not None:
            return  # the test of the state that the step starts from stands
        crossing = self.plan.numerics.crossing
        for before, after in pairwise(loop.reads(start, end, self.run.cap)):
            if breached(after) is not None:
                at = first_change(
                    kept, before, after, place=CROSSING, crossing=crossing, accepted=(1.0, -1.0)
                )
                at = after if at is None or breached(at) is None else at
                yield at, self.net.connections[breached(at)], 'request'
                return

    def _requests_at(self, t, y):
        """The requests of the connections at time t and state y, as their settings give them, before
        the rule of their sign (`asked`)."""
        if not self.levels:
            return self.settings(t, y)[: len(self.net.source)]
        found, rates = self._prefix(t, y)
        at, settings, _ = self.levels[-1]
        found[at] = settings(t, y, rates)
        return found[: len(self.net.source)]

    def _kinks(self, solution, start, end, y):
        """The first kink of the sharing on the step (`loop.KINK`): a time at which the sharing changes
        which limit binds (`sharing.Limits`), where the values of the flows have a kink, so that the step
        ends there and no piece of the record of a flow spans it. Where a request on the clock meets a
        hard limit on the clock, the time is known (`turn_in`); any other kink is found from what the step
        evaluated (`_arrival`). The step that the loop takes again to the kink that this watch found ends
        there (`loop.accept_step`): the watch reads no kink on it (`kink_cut`)."""
        reads, self.cap_reads = self.cap_reads, None
        if self.kink_cut == (start, solution.t):
            return
        reads = reads[1] if reads is not None and reads[0] is solution else {}
        turn = self.turn_in(start, end)
        # A kink that the step reads before a turn comes first; the turn itself has its exact time.
        found = self._arrival(solution, start, end if turn is None else math.nextafter(turn, start), reads)
        if found is None and turn is not None:
            found = self._turn(turn)
        if found is not None:
            self.kink_cut = start, found[0]
            yield found

    def _arrival(self, solution, start, until, reads):
        """The first arrival of a limit at the rates on the step up to `until`, as a kink, or None. The
        step reads the instant of each evaluation that it made: at its start, at the reads of its step
        cap (`reads`: {time: sample}, `_read_field`) and at its nodes (`CollocationRates`). A limit
        binds at a read where its slack is within its roundoff, and leaves its band where its slack is
        past its band (`Limits.margins`).
        By the band rule (docs/language/numerics.md), a limit within its band at the start of the step
        makes no event there, and one that stays in its band makes none on the step: a limit arrives
        where a read finds it bound after the read before did not, and after the start or a read found
        it out of its band. A limit of zero that rates of zero meet has no roundoff, and does not bind:
        flows that stop there stop at an event of their stores (`CollocationRates.stops`). The first
        arrival of the limits that arrive between the same two reads is the root of the least of their
        slacks less their roundoffs (`locate.first_change`), on fresh evaluations at states of the dense
        solution, which are observations. A segment at rest has no instant of its own (`values`), and
        none is read."""
        limits, capture = self.limits, self.capture
        if limits is None or self.rest is not None or capture is None or capture.last is None:
            return None
        reads = dict(reads)
        for at in (*(solution.t_old + solution.h * C[:2]), solution.t):
            reads[at] = capture.samples[at]
        times = sorted(at for at in reads if start < at <= until)
        samples = [capture.last[1], *(reads[at] for at in times)]
        if any(sample[2] is None for sample in samples):
            return None
        factor = self.plan.units.comparisons.factor
        slack, roundoff, band = limits.margins([s[2] for s in samples], [s[0] for s in samples], factor)
        gap = slack - roundoff
        armed = np.logical_or.accumulate(slack > band, axis=0)
        arrivals = armed[:-1] & (gap[:-1] > 0) & (gap[1:] <= 0) & (roundoff[1:] > 0)
        found = np.flatnonzero(arrivals.any(axis=1))
        if not found.size:
            return None
        j = int(found[0])
        arrived = np.flatnonzero(arrivals[j])
        before = start if j == 0 else times[j - 1]
        ends = float(gap[j, arrived].min()), float(gap[j + 1, arrived].min())
        at = self._arrived(solution, arrived, before, times[j], ends)
        return at, limits.name(int(arrived[0])), loop.KINK

    def _arrived(self, solution, arrived, before, t, ends):
        """The first time in (before, t] at which a limit of `arrived` arrives at the rates (`_arrival`):
        the root of the least of their slacks less their roundoffs, which is above zero at the read
        before and not at t (`ends`)."""
        limits, factor = self.limits, self.plan.units.comparisons.factor
        below = self.below

        def gap(at):
            with self._reading_rates():
                carried = self.values(at, solution(at))[1]
            self.below = below
            slack, roundoff, _ = limits.margins([self.given], [carried], factor)
            return float(np.min(slack[0, arrived] - roundoff[0, arrived]))

        return first_change(gap, before, t, held=1, accepted=ends)

    def _transfer_amount(self, solution, start, end):
        """The amount of each leg over the accepted step from start to end, for the record: the
        collocation quadrature of its rates at the nodes of the step (`transfers.radau_amount`)."""
        return radau_amount(solution, end, self.amounts.single, start=start)

    def _accept(self, solution, start, end):
        if self.stores and start < end:
            self._book(solution, start, end)

    def _pending_end(self):
        return self.pending[1]

    def _pending_amounts(self, t):
        return self._amounts(self.pending[2], self.amounts.through, t)

    def step(self, levels=()):
        """Commit the next step: the stores and the rates of the set move through it. The rest of a step
        that a moment kept (`cut`: it booked the start of the step) that ends with no contact (a kink of
        its sharing is none: `_kinks`) goes on with the decision of its segment (`kept`), as a step of a
        solver that no moment cut goes on with its own, and its stores stay on the lines of their held
        rates (`_record`). Any other end of a step decides again."""
        start, end, _, y, ended = self.pending
        kept = self.solver is None and start < self.t
        self.advance(end)
        self.pending, self._history_rows, self._drift = None, None, None
        self.next_course()
        for name in levels:
            if name in self.place:
                y[self.place[name]] = levels[name]
        self.t, self.y = end, y
        if kept and not (ended or levels):
            self.decided, self.decision_cost = True, 0
        else:
            self._undecide()
            self.kept_limit = None
        self.contacted = tuple(pair for at, pair, kind in self._located() if at == end and kind == 'switch')
        self.band_contacts = []
        self.contact_clocks = {pair: at for pair, at in self.contact_clocks.items() if at >= end}
        if ended:
            self.solver = None
            self.selected = False
        return list(self.stores), list(self.recorded), ended

    def lookahead(self, t, through):
        """A numerical step can end between the anchored moment and the far edge of its band.
        Search the rest of the band for an independently due physical contact. The first step
        still owns the dense state at the moment. All trial steps after it end with this round. A step
        that a moment kept has no solver (`cut`): a trial solver starts at its end, with the decision
        of its segment. A step whose solver an earlier look ahead took keeps what that one found."""
        pending = self.pending
        if pending is None or pending[4] or not t <= pending[1] < through:
            return
        kept_step = self.solver is None and self.capture is None and self._collocated(pending[2])
        if self.solver is None and not kept_step:
            return
        limit = min(through, self.run.limit)
        if pending[1] >= limit:
            return
        snapshot = self._snapshot()
        try:
            if kept_step:
                self._new_solver(pending[1], pending[3], limit, test=False, limit=self.kept_limit)
                self.first = pending[0]  # the progress rule reads the start of the kept step
            while self.pending[1] < limit and not self.pending[4]:
                self.pending = None
                self.make_next(limit)
            found = self.contacts
        finally:
            # A trial charges nothing and leaves nothing. The solver goes: kept, it would stand at the
            # end of the trial while the pending step can snap before its end.
            self._restore(snapshot)
        self.band_contacts = found
        return found

    def _located(self):
        """The contacts of the pending step, and those that a look ahead found after it."""
        return (*self.contacts, *self.band_contacts)

    def kink_at(self, t):
        return super().kink_at(t) or any(at == t and kind == loop.KINK for at, _, kind in self._located())

    def timing_events(self, through):
        if self.pending is not None:
            yield from self._events(through)

    def _events(self, through):
        for at, owner, kind in self._located():
            if at <= through:
                if kind in ('lower bound', 'upper bound'):
                    yield at, self.stores[owner], kind
                elif kind == 'switch' and owner in self.labels:
                    yield at, self.recorded[0], self.labels[owner][2]
                elif kind == 'switch' and self.region.lookups and owner in self.rank_switches:
                    for flow in self.rank_switches[owner]:
                        yield at, flow, kind
                elif kind == 'switch':
                    for flow in self.deciding.get(owner, ()):
                        yield at, flow, kind
                elif kind == 'key':
                    yield at, owner, 'switch'

    def _on_contacts(self, through, y):
        met = put_bounds(self, y, self._events(through))
        return met

    def snap(self, t=None, through=None):
        """Commit the incoming piece at the moment's time and put its due stores on their bounds."""
        start, end, solution, y, ended = self.pending
        at = end if t is None else t
        through = end if through is None else through
        if at != end:
            y = np.array(solution(at), dtype=float)
        met = self._on_contacts(through, y)
        located = self._located()
        self.pending = loop.Step(start, at, solution, y, ended)
        stores, rates, _ = self.step()
        self.contacted = tuple(pair for when, pair, kind in located if when <= through and kind == 'switch')
        return stores + rates, met

    def finish(self, t):
        """At the horizon, where the run stands (`ways.finish`): sets built there, which have made no
        step (and so no evaluation, which a checkpoint keeps), record the kept stores and rates of
        the state there, with the selections and the flags of a new segment, as the first step of a
        run that goes on would from there; sets that have made steps hold their values there in
        their pieces. The evaluations count for no budget of the run."""
        if self.pending is not None or self.t != t or self.outputs is not None:
            return
        self.decide()
        with self._reading_rates():
            values, carried = self.values(t, self.y)
        slopes = self.incidence @ carried  # the rate of each store there
        for k in self.kept_stores:
            self.recorder.add(self.stores[k], t, float(self.y[k]), float(slopes[k]))
        for k in self.kept_flows:
            self.recorder.add(self.recorded[k], t, float(values[k]), 0.0)

    def observe(self, t, through=None):
        """The run stands at a moment at time t. At an ordinary arrival, a contact due in its band
        settles (`snap`), and the step ends there. A step that ends at the moment where its segment
        ends, or where its sharing changes which limit binds (`kink_at`), changes the rates of its
        flows there: the moment builds its set again from there. Then the way stands at t (`cut`): it
        keeps the rest of a step that goes on past the band of t, or ends the step at t. A way that a
        checkpoint at t makes again holds the same step, so a run that resumes at a moment gives the
        record of the run that did not stop, bit for bit."""
        changed = ()
        if through is not None and self.pending is not None:
            end = self.pending[1]
            contact = any(self.contacts_at(t, through))
            if end <= t or contact:
                intrinsic = contact or self.pending[4] or self.kink_at(end)
                found, met = self.snap(t, through)
                changed = (*found, *met) if intrinsic else ()
        self.cut(t)
        return changed

    def stands(self, t):
        """Whether a moment at time t leaves the way as it is (`Way.stands`): the rest of a step that an
        earlier moment kept (`cut`), with the decision of its segment, is one that this moment keeps
        too (`MovingTransfers.outlasts`: it goes on past the band of t with no contact in it), and the
        way has booked nothing at t. The moment neither books, records, cuts nor decides it again. A
        way that a checkpoint at t makes again holds the same step (`kept`), so both runs start the
        same solvers (docs/design/decisions.md, change 39)."""
        pending = self.pending
        if pending is None or self.solver is not None or not self.stores or not pending[0] < self.t < t:
            return False
        return self.outlasts(t)

    def cut(self, t):
        """The run stands at time t. The work of the step through t is booked and recorded, and the
        solver goes. A step that the moment keeps (`MovingTransfers.outlasts`: it goes on past the band of
        t with no contact in it) keeps the rest, with the decision of its segment (`kept`): the next
        step starts a new solver at its end. Any other step ends at t: the next step starts a new
        solver there, from the state of the step at t. A way that a checkpoint at t makes again holds
        the same step, and so starts the same solvers (docs/design/decisions.md, change 39)."""
        pending = self.pending
        if pending is not None:
            self.advance(min(t, pending[1]))
            if t > pending[0]:
                self.contacted = ()
            if self.stores and self.outlasts(t):
                if self.solver is not None:
                    limit = self.step_cap.limit
                    self.kept_limit = float(limit.allowed), limit.wait, limit.after
                self.solver = self.capture = self.step_cap = self._drift = None
                self.band_contacts = []
                self._undecide()
                self.kept = self.kept  # the numbers that a way made again from the data holds
                return
            if self.constant_requests:
                # Its stores move on the lines of their held rates (`_record`): the next step starts
                # on them, not on the sum of the steps of the solver, which differs by round-off.
                self.y = self.held_levels + self.held_slopes * (self.t - self.held_since)
            self._history_rows = None
            self.pending = None
            self.next_course()
        self.solver, self._drift, self.band_contacts = None, None, []
        self.kept_limit = None
        self._undecide()

    def _step_state(self, t, *, incoming=False):
        """Read the pending step. An incoming contact can read beyond its end."""
        if self.pending is None or not self.stores:
            return self.y
        start, end, solution, _, _ = self.pending
        if t <= start:
            # A moment can commit a prefix and advance self.y inside this step.
            return solution.y_old
        return self._dense(solution, t if incoming else min(t, end))

    def _incoming_state(self, t):
        return None if self.pending is None else self._step_state(t, incoming=True)

    def _state_through(self, t):
        """The state at time t that the step through t gives, as the way commits it there
        (`commit_through`, `snap`): at its end, the state of the solver there. A way without stores
        has no state of its own."""
        pending = self.pending
        if not self.stores or pending is None or t <= self.t:
            return self.y if not self.stores or t == self.t else None
        _, end, solution, y, _ = pending
        return y if t == end else self._dense(solution, t)

    def _segment_signs(self):
        return self.signs

    def _switch_field(self, t, y):
        return self.field(t, y, allocation=True)

    @contextmanager
    def _trial_reads(self):
        """Reads at a trial state (`MovingTransfers.held_sides`): they count for no budget of the run
        (`_reading_rates`), and the marks that the reads of its sharing and of its field leave hold as
        they were."""
        below, given, carried, rates = self.below, self.given, self.last_carried, self.last_rates
        try:
            with self._reading_rates():
                yield
        finally:
            self.below, self.given, self.last_carried, self.last_rates = below, given, carried, rates

    def incoming_rates(self, t):
        # An incoming read must not call _start: it can be part of closing the
        # old face constraints while the outgoing branch is being selected.
        y = self._step_state(t, incoming=True)
        with self._reading_rates():
            carried = self._read_values(t, y)[1]
        return lambda name: float(carried[self.leg_rows[name]])

    def level_at(self, store, t):
        """The value of a store at time t: at the present time, inside the next step, or, before that
        step is made (at a moment), along the store's present rate (`drift`)."""
        k = self.place[store]
        if self.pending is None and t > self.t:
            return self._drifted(k, t)
        return float(self._step_state(t)[k])

    def drift(self):
        """The rate of each store at the present state: what a condition read after a moment, at the
        first time that the run tells apart from it (`Clock.apart`), follows before the next step is
        made, as a line follows its rate. The evaluation counts for no budget of the run."""
        if self._drift is None:
            self._decided()  # the rates that the next step starts with
            with self._reading_rates():
                self._drift = self.field(self.t, self.y)
        return self._drift

    def rate_at(self, name, t):
        """What the network gives of a flow at time t (an actual rate, a route's signed rate or a
        served fraction)."""
        y = self._step_state(t)
        self._decided()  # where the way has no step: the rates that the next step starts with
        with self._reading_rates():
            return float(self._read_values(t, y)[0][self.rate_rows[name]])

    def _present_state(self):
        """The state of the stores, as the step stands."""
        return self.y

    def breaks(self, start, end):
        """None: the next step of the solver is one form, the cubic of its dense output."""
        return []

    def motion(self, weights):
        """How the sum of the stores of `weights` ({store: weight}) moves inside the next step, from
        its dense output (`continuous/dense.py`, `_motion_of`), which the run reads as it is: the
        function of a piece (`Way.motion`). Before a step is made the stores hold."""
        rows, w = self._weighted(weights)
        forms = {}

        def piece(start, end):
            pending = self.pending
            if pending is None:
                return dense.held(self.y[rows], w)
            return self._form_of(forms, pending[2], rows, w)(start, end)

        return piece
