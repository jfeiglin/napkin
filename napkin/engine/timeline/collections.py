"""The reads of collections: one object for each (`Collection`), and the two rules of the language
that they follow, each written once, here.

A collection is a list of entries, in the order of creation of their members (spec, "Collections,
keys and projections"). Each entry has its member, the `where` tests that keep it (one node over
engine names, or None), its key (an engine name after `by(field)`, else the member's natural key:
its row, the creation number of a flow, the start of an occurrence) and, after a projection, the
engine name of the value that it projects. A `where` reads only what is fixed for each member
(links, inputs, the ends of flows; the program's check refuses the rest). An enclosing operand or an
occurrence argument can change, so selection reads its current value.

A `where` over flows (`MemberFilter`) tests the ends of each member: `item.source` and `item.sink` are the
stores at them, or none at SOURCE and SINK, and compare with `==` or `!=` by identity, as entities
do (spec, "What each scope can see": a connection reads its two endpoint identities). Each such
comparison is answered for each flow, so the test of an entry is the rest of the test, with those
answers in place. Over the flows of an endpoint whose members change in a run, the answers are found
as each member is read, from the ends of its connection, which never change.

**A read of a collection** (`Collection`) is one object, which the plan holds (`Plan.collections`)
and every evaluator reads through it: the run and its ways, the record and its reader. It has three
parts:

- **Its members at a time.** The plan resolves the entries of a collection of members and flows, and
  of their projections, when it is made: `tests`, `keys` and `names` hold, for each entry in its
  order, the test of its where or None, its key (an engine name or the member's row) and the engine
  name of its value (`names` None for a count of members). The members of the occurrences of an
  event, or of the flows of an endpoint whose flows change in a run (`source`, `dynamic`), are found
  at each read (`Plan.members`, `Plan.members_at`): each projects `steps`, `keep` is its where, and
  `by` its key field. What a caller holds of the members now (the kept entries, the index of their
  keys, the entry that a read by the time selects) is `Members` (`Collection.present`).
- **Its selection by key** (`op` `at`): the entry with the greatest key at or below the key of the
  read (`key`, x), of equal keys the one created later; below the first key, or on an empty
  collection, it fails when it is read. x the time `t` (`by_time`) on keys that the inputs fix
  selects its entry only at the keys, its key times (`Plan.stepped`, `Stepped`); any other x, and
  keys that change, select it where the read is evaluated. The keyed reads of one collection share
  its entries, its kept entries and, where the inputs fix its keys, its index (`Plan.lookup_reads`,
  `Run.index_for`).
- **Its reduction** (`op` in REDUCTIONS): `sum`, `count`, `any`, `all`, `min` or `max` of its kept
  entries. An empty `sum` is zero in its unit, `count` zero, `any` false and `all` true; `min` and
  `max` of an empty collection fail when they are read (D4). A sum adds in the shape of a pairwise
  tree (`trees.Pairwise`), so its bits depend on the present values only. `latest` of the
  occurrences of an event is the start of the newest (`since(e)`).

A reduction of resolved entries whose where reads what can change is not held as a read: it is a
formula over its members (`Collection.formula`), each member's value only while its test holds, so
that integration and event detection see the same comparisons as each read.

**The two rules**, each written once:

- *Which entries a where keeps* (`where`): each entry whose test holds, in their order; an entry with
  no test is kept.
- *Which entry a key selects* (`at_or_below`): of keys in a stable order, the last at or below x: the
  greatest key at or below x, and of equal keys the one created later. `Keys` is the index of the
  keys of a collection, sorted once, stably; `greatest` is the same rule over comparisons that only
  the caller can make (a key on a trajectory, with its comparison band: `region.Region`).

`history_of` gives the pieces of a reduction over the histories of its members: a sum of lines is a
line, which two pairwise trees follow from moment to moment, and a count or a least value of values
that hold between moments is followed by an integer or by a tree.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from itertools import islice

import numpy as np

from ...core import expr as nodes
from ...core.comparisons import Binding, SelectedScale
from ...core.errors import ExpressionError
from ...program.record import Curve, Unavailable
from ...program.refs import REDUCTIONS
from .reads import lazily
from .trees import Pairwise

# The projections of a member that settle with the flows of an endpoint (`Collection.reads_rates`).
RATES = (('actual_rate',), ('served_fraction',))


# ---- the two rules -------------------------------------------------------------------------------


def where(entries, holds):
    """Which entries a where keeps (spec, "Collections, keys and projections"): of `entries`, pairs
    (an entry, its test) in their order, each entry whose test is None (no where) or holds
    (`holds(entry, test)` is true), in their order, lazily."""
    return (entry for entry, test in entries if test is None or holds(entry, test))


def kept(tests, value, units):
    """The places of the entries whose where tests (`tests`, one for each entry, or None) hold
    (`where`), from `value(name)`, the value of an engine name."""
    return list(where(enumerate(tests), lambda _, test: lazily(test, value, units)))


def at_or_below(keys, x, *, key=None, hi=None):
    """Which entry a key selects (spec, "Collections, keys and projections"): of keys in a stable order
    (equal keys in their order of creation), the place of the last key at or below x, which is the
    greatest key at or below x and, of equal keys, the one created later; -1 below the first. `key`
    gives the key of each item of a list, `hi` the number of its items to read."""
    if isinstance(keys, np.ndarray):
        return int(np.searchsorted(keys, x, side='right')) - 1
    return bisect_right(keys, x, 0, len(keys) if hi is None else hi, key=key) - 1


def greatest(entries, eligible, compare):
    """The rule of `at_or_below` where only the caller can compare two keys (`region.Region`: a key on
    a trajectory, with its comparison band): of `entries` in their order of creation, those whose key
    is at or below the key of the read (`eligible(entry)`), the one with the greatest key, and of equal
    keys the one created later. Each later entry replaces the one found so far unless the side of the
    found key less its own, `compare(found, entry)`, is positive; a side that is not known (None) keeps
    the one found so far. None when no entry is eligible."""
    candidates = (entry for entry in entries if eligible(entry))
    winner = next(candidates, None)
    for challenger in candidates:
        direction = compare(winner, challenger)
        if direction is not None and direction <= 0:
            winner = challenger
    return winner


class Keys:
    """The index of the keys of the kept entries of a collection (`at_or_below`): `keys` holds one
    number for each entry, in their order of creation, and are sorted once, stably, so that equal keys
    keep that order."""

    def __init__(self, keys):
        keys = np.asarray(keys, dtype=float)
        self.order = np.argsort(keys, kind='stable')  # equal keys keep their order of creation
        self.sorted = keys[self.order]

    def find(self, x):
        """The entry that a key x selects (`at_or_below`), or None below the first key."""
        place = at_or_below(self.sorted, x)
        return None if place < 0 else int(self.order[place])

    def times(self):
        """The distinct keys, in order: the times at which a lookup by the time changes."""
        return np.unique(self.sorted)


@dataclass(frozen=True)
class Stepped:
    """A keyed read by the time with keys that the inputs fix (`Plan.stepped`): the engine name of the
    value of the entry that it selects from each distinct key of its kept entries (`times`) to the next;
    it reads that value, as it is then. Below the first key it fails."""

    spelled: str
    times: np.ndarray
    names: tuple

    def place(self, t):
        """The place of the key interval of time t (`at_or_below`), or an ExpressionError below the
        first key."""
        place = at_or_below(self.times, t)
        if place < 0:
            raise ExpressionError(f'{self.spelled}: no member has a key at or below {t:g}')
        return place

    def name_at(self, t):
        """The engine name of the value that the read selects at time t."""
        return self.names[self.place(t)]


# ---- the members -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Entries:
    """A collection while a plan resolves a path. For each entry: the point that its path has
    reached (`('member', id)`, `('flow', engine name)` of a flow or a connection, or `('value',
    engine name)`: a link step moves an entry to the linked member, a value step projects it), its
    where tests and its key."""

    template: str | None
    points: tuple
    tests: tuple[nodes.Node | None, ...]
    keys: tuple[str | int, ...]
    whole: bool = False  # every member of the template, in its order: `T.instances`

    @property
    def names(self):
        """The engine names of the projected values, or None while an entry names no value."""
        if all(point[0] == 'value' for point in self.points):
            return tuple(point[1] for point in self.points)
        return None


@dataclass(eq=False)
class MemberFilter:
    """A filter bound to each realized member. Cache its expression, whose operands remain live."""

    bind: Callable
    before: MemberFilter | None = None
    _nodes: dict = field(default_factory=dict)

    def node(self, point):
        if point not in self._nodes:
            self._nodes[point] = self.bind(point)
        return self._nodes[point]

    def keeps(self, point, value, units, t):
        if self.before is not None and not self.before.keeps(point, value, units, t):
            return False
        return bool(lazily(self.node(point), value, units, t))

    def kept(self, members, value, units, t):
        """The members that the filter keeps (`where`), in their order: the test of each is the filter
        bound to it."""
        return list(
            where(((member, self) for member in members), lambda m, test: test.keeps(m, value, units, t))
        )

    def reads(self, members):
        """Operands read by any of the filters on the supplied members."""
        found = self.before.reads(members) if self.before is not None else set()
        for point in members:
            found.update(nodes.names(self.node(point)))
        return found


@dataclass
class OccurrenceHistory(Sequence):
    """Occurrence points and their immutable start times, in creation order. A historical
    selection shares both arrays and limits its visible prefix."""

    points: list = field(default_factory=list)
    starts: list = field(default_factory=list)
    stop: int | None = None

    def __len__(self):
        return len(self.points) if self.stop is None else self.stop

    def __getitem__(self, index):
        places = range(len(self))[index]
        if isinstance(places, range):
            return [self.points[i] for i in places]
        return self.points[places]

    def __iter__(self):
        return islice(self.points, len(self))

    def append(self, owner, started):
        self.points.append(('occurrence', owner))
        self.starts.append(started)

    def prefix(self, count):
        return OccurrenceHistory(self.points, self.starts, count)

    def through(self, time):
        return self.prefix(bisect_right(self.starts, time, 0, len(self)))


@dataclass(frozen=True)
class Members:
    """What a caller holds of the members of a read of a collection now (`Collection.present`): its
    kept entries (the places of resolved entries, or the points of members that change in a run), the
    index of their keys (`Keys`), and, of a keyed read by the time over keys that the inputs fix, the
    entry that it selects in each of its key intervals (`Stepped`). What is None the read finds from
    what it reads."""

    entries: Sequence | None = None
    index: Keys | None = None
    stepped: Stepped | None = None


# ---- the read of a collection --------------------------------------------------------------------


@dataclass(frozen=True)
class Collection:
    """A read of a collection (see the module): its engine name, its operation (`op`, a reduction,
    `at` or `latest`) and its spelling, with its members (`tests`, `keys` and `names` of the entries
    that the plan resolved, or the `source` of members that change in a run with its `steps`, its
    where `keep` and its key field `by`) and the node of its key (`key`; `by_time` when it is the
    time `t`)."""

    name: str
    op: str
    spelled: str
    tests: tuple[nodes.Node | None, ...] | None = None
    keys: tuple[str | int, ...] | None = None
    names: tuple[str, ...] | None = None
    key: nodes.Node | None = None  # None for the current time on a natural occurrence lookup
    by_time: bool = False
    source: tuple | None = None
    steps: tuple[str, ...] = ()
    keep: MemberFilter | None = None
    by: str | None = None

    # ---- what it is

    @property
    def dynamic(self):
        """Whether its members change in a run (`source`), rather than being resolved by the plan."""
        return self.source is not None

    @property
    def selects(self):
        """Whether it selects one entry by its key (`at`), rather than reducing its kept entries."""
        return self.op == 'at'

    @property
    def indexed(self):
        """Whether it selects one of the entries that the plan resolved, through the index of their
        keys (`Keys`): what it selects is the plan's to analyse (`Plan.lookup_reads`)."""
        return self.source is None and self.op == 'at'

    @property
    def reads_rates(self):
        """Whether it projects the actual rates or the served fractions of the flows of an endpoint
        whose flows change in a run: it settles with them."""
        return self.steps[-1:] in RATES

    # ---- what it reads

    def tested(self):
        """The engine names that the where tests of its resolved entries read, not the time."""
        return {name for test in self.tests if test is not None for name in nodes.names(test)} - {'t'}

    def reads(self, plan=None):
        """The engine names that its value can read in the run, not the time: of resolved entries, what
        their tests read, their keys, their values and what its key reads; of members that change in a
        run (with their `plan`), what selects and keeps each member that it ever had, what that member
        projects, and the fields that say when it is a member."""
        if self.source is None:
            found = {name for test in self.tests if test is not None for name in nodes.names(test)}
            found |= {key for key in self.keys or () if isinstance(key, str)} | set(self.names or ())
            if self.key is not None:
                found |= set(nodes.names(self.key))
            return found - {'t'}
        members = plan.members_ever(self.source)
        found = self.controls(members, plan) - {'t'}
        for point in members:
            if self.steps:
                found.add(plan.project(point, self.steps))
            owner = point[1] if point[0] == 'occurrence' else plan.occurrence_of(point[1])
            if owner is not None:
                found |= {f'{owner}.started', f'{owner}.active'}
        return found

    def consulted(self, plan):
        """What a read of members that change in a run consults now: what selects and keeps its members
        now, and what they project."""
        members = plan.members(self.source)
        found = self.controls(members, plan)
        if self.steps:
            found.update(plan.project(point, self.steps) for point in members)
        return found

    def controls(self, members, plan):
        """The names consulted to filter or select these members, before reading their values."""
        found = self.keep.reads(members) if self.keep else set()
        if self.key is not None:
            found.update(nodes.names(self.key))
        if self.op == 'at':
            if self.by is not None:
                found.update(plan.project(point, (self.by,)) for point in members)
            elif self.source[0] == 'occurrences' and self.key is not None:
                found.update(f'{point[1]}.started' for point in members)
        return found

    def asked(self, members, plan=None):
        """The engine names of the values that its reduction reads whatever they are, which a caller
        finds first, together: the values of the kept entries of a reduction of resolved entries, and
        what the members of a read of members that change in a run project, when no where filters
        them; none for `at`, `latest` and a count of members."""
        if self.op not in REDUCTIONS:
            return []
        if self.source is None:
            return [] if self.names is None else [self.names[k] for k in members.entries]
        if self.keep is not None or not self.steps:
            return []
        return [plan.project(point, self.steps) for point in members.entries]

    # ---- its members

    def kept(self, value, units):
        """The places of its resolved entries that their where tests keep (`kept`), from `value(name)`,
        the value of an engine name."""
        return kept(self.tests, value, units)

    def selected(self, members, value, units, t=None):
        """The members that change in a run, of `members`, that its where keeps at this read
        (`MemberFilter.kept`): all of them when it has none."""
        return members if self.keep is None else self.keep.kept(members, value, units, t)

    def member_at(self, members, plan, read, t, units):
        """The member, of `members` that change in a run, that its key selects (`member_at`)."""
        return member_at(
            members, self.source, self.key, read, units, t, self.spelled, plan, self.keep, self.by
        )

    def index(self, value, units, entries=None):
        """The index of the keys of its kept entries (`Keys`), and those entries: the key of an entry is
        the value of an engine name, or its row."""
        entries = self.kept(value, units) if entries is None else entries
        keys = [
            float(known(value(self.keys[k]))) if isinstance(self.keys[k], str) else self.keys[k]
            for k in entries
        ]
        return Keys(keys), entries

    def stepped(self, entries, index):
        """Of a keyed read by the time over keys that the inputs fix (`Plan.stepped`), with its kept
        entries and their index, the entry that it selects from each of their distinct keys to the next
        (`Stepped`)."""
        times = index.times()
        names = tuple(self.names[entries[index.find(key)]] for key in times.tolist())
        return Stepped(self.spelled, times, names)

    def present(self, run, value=None, units=None, fresh=False):
        """Its members now in a run (`Members`), from what the run holds of them (`Run.kept_of`,
        `Run.index_for`, `Run.stepped_of`); with `fresh`, while a stage's own writes can change them,
        what a read finds from `value(name)`: the kept entries of a reduction (a keyed read finds them
        as it reads)."""
        plan = run.plan
        if self.source is not None:
            return Members(plan.members(self.source))
        if self.op != 'at':
            return Members(self.kept(value, units) if fresh else run.kept_of(self.name))
        if fresh:
            return Members()
        if plan.stepped(self.name):
            return Members(stepped=run.stepped_of(self.name))
        found = run.index_for(self.name)
        return Members() if found is None else Members(found[1], found[0])

    # ---- its value

    def value(self, read, units, t, members=None, plan=None):
        """Its value at time t, from `read(name)`, the value of an engine name, and what the caller holds
        of its members (`Members`; of members that change in a run, with their `plan`). What the
        caller does not hold it finds from what it reads."""
        if self.source is not None:
            return dynamic_value(self, members.entries, plan, read, t, units)
        if self.op != 'at':
            return reduced(self, read, units, None if members is None else members.entries)
        if members is not None and members.stepped is not None:
            return read(members.stepped.name_at(t))
        index = None
        if members is not None and members.entries is not None:
            if members.index is not None:
                index = (members.index, members.entries)
            else:
                index = self.index(read, units, members.entries)
        return looked_up(self, read, units, t, index)

    def node(self, entries):
        """The node of a reduction over its kept entries (`node_of`)."""
        return node_of(self, entries)

    def formula(self, fallback=None):
        """The node of a reduction of resolved entries whose where reads what can change, as an ordinary
        formula: each branch reads the projected field only while its member qualifies, so integration
        and event detection see the same comparisons as point and historical evaluations."""
        op = self.op
        if fallback is None:
            fallback = nodes.const({'sum': 0, 'count': False, 'any': False, 'all': True}[op])
        parts = []
        for i, condition in enumerate(self.tests):
            member = nodes.const(True) if self.names is None else nodes.ref(self.names[i])
            parts.append(member if condition is None else nodes.if_else(condition, member, fallback))
        return _aggregate(op, parts, self.spelled)

    def binding(self, plan, unit, units, latest=None):
        """The comparison scale of its value (`core.comparisons.Binding`, `Plan.comparison_quantity`):
        the node of what it selects or reduces, or None where its unit gives the scale. `latest` gives
        the newest occurrence at the time of a reader."""
        if self.source is not None and self.op == 'at':
            if self.key is None and self.keep is None and self.by is None:
                members = plan.occurrences[self.source[1:]]
                point = latest(members) if latest is not None else members[-1] if members else None
                if point is not None:
                    selected_node = nodes.ref(plan.project(point, self.steps))
                    return Binding(unit, selected_node, selected_node)

            def choose(read):
                members = plan.members_at(self.source, read)
                point = self.member_at(members, plan, read, None, units)
                return nodes.ref(plan.project(point, self.steps))

            names = tuple(plan.project(m, self.steps) for m in plan.members_ever(self.source))
            controls = self.reads(plan) - set(names)
            if self.key is not None:
                controls.update(nodes.names(self.key))
            return Binding(unit, SelectedScale(choose, controls, names))
        if self.source is not None and self.op in ('sum', 'min', 'max'):

            def choose(read):
                members = self.selected(plan.members_at(self.source, read), read, units)
                return aggregate_node(self.op, (plan.project(m, self.steps) for m in members), self.spelled)

            names = tuple(plan.project(m, self.steps) for m in plan.members_ever(self.source))
            return Binding(unit, SelectedScale(choose, self.reads(plan) - set(names), names))
        if self.source is not None:
            return None
        if self.op in ('sum', 'min', 'max'):
            if not self.names:
                return Binding(unit, unit)
            if all(test is None for test in self.tests):
                selected_node = node_of(self, range(len(self.tests)))
                return Binding(unit, selected_node, selected_node)

            def choose(read):
                return node_of(self, self.kept(read, units))

            tests = {n for test in self.tests if test is not None for n in nodes.names(test)}
            return Binding(unit, SelectedScale(choose, tests, self.names))
        if self.op != 'at':
            return None
        fixed = plan.chosen(self.name)
        if fixed:
            selected_node = nodes.ref(fixed)
            return Binding(unit, selected_node, selected_node)

        def choose(read):
            k = selected(self, read, units, None)
            if k is None:
                raise ExpressionError(f'{self.spelled}: no member at this key')
            return nodes.ref(self.names[k])

        keys = set(nodes.names(self.key))
        keys.update(k for k in self.keys if isinstance(k, str))
        keys.update(n for test in self.tests if test is not None for n in nodes.names(test))
        return Binding(unit, SelectedScale(choose, keys, self.names))


def member_at(members, source, key, read, units, t, spelled, plan, keep=None, by=None, entering=None):
    """The member that a key selects (`at_or_below`) across active flows or occurrences, of those that
    a where keeps (`MemberFilter.kept`). An occurrence that enters now (`entering`) is the newest."""
    if entering is not None and (keep is not None or by is not None):
        members = [*members, entering]
        entering = None
    if keep is not None:
        members = keep.kept(members, read, units, t)
    if source[0] == 'occurrences' and by is None:
        if key is None and entering is not None:
            return entering
        if key is None and len(members):
            return members[-1]
        if key is not None:
            limit = lazily(key, read, units, t)
            if entering is not None and t <= limit:
                return entering
            if isinstance(members, OccurrenceHistory):
                place = at_or_below(members.starts, limit, hi=len(members))
            else:
                # Filtering preserves start order, including creation order for equal starts.
                place = at_or_below(members, limit, key=lambda m: known(read(f'{m[1]}.started')))
            if place >= 0:
                return members[place]
        raise ExpressionError(f'{spelled}: no occurrence has started at or before the requested time')
    limit = lazily(key, read, units, t)
    keys = [known(read(plan.project(m, (by,)))) if by is not None else plan.number(m[1]) for m in members]
    index = Keys(keys).find(limit)
    if index is None:
        raise ExpressionError(f'{spelled}: no member has a key at or below {limit}')
    return members[index]


def dynamic_value(dynamic, members, plan, value, t, units):
    """The value of a read of members that change in a run, from these members and `value(name)`."""
    op = dynamic.op
    if op == 'at':
        point = dynamic.member_at(members, plan, value, t, units)
        return known(value(plan.project(point, dynamic.steps)))
    members = dynamic.selected(members, value, units, t)
    if op == 'latest':
        if not members:
            raise ExpressionError(f'{dynamic.spelled}: the event has not started')
        return float(known(value(f'{members[-1][1]}.started')))
    if not dynamic.steps:
        return combined(op, [None] * len(members), dynamic.spelled)
    return combined(
        op, [known(value(plan.project(member, dynamic.steps))) for member in members], dynamic.spelled
    )


def known(value):
    """A value that a reduction can take: an `Unavailable` one raises its reason (D7)."""
    if isinstance(value, Unavailable):
        raise ExpressionError(value.reason)
    return value


def combined(op, values, spelled):
    """The reduction `op` of the values of the kept entries (None for `count` of members, where
    `values` are the entries themselves)."""
    if op == 'count':
        return len(values) if values and values[0] is None else sum(1 for value in values if value)
    if op == 'any':
        return any(bool(value) for value in values)
    if op == 'all':
        return all(bool(value) for value in values)
    if op == 'sum':
        return Pairwise([float(value) for value in values]).total if values else 0.0
    if not values:
        raise ExpressionError(f'{spelled}: {op} of an empty collection has no value')
    return min(values) if op == 'min' else max(values)


def reduced(reduction, value, units, entries=None):
    """The value of a reduction of resolved entries from the values of the names that it reads;
    `entries` are the kept entries when they are known."""
    entries = reduction.kept(value, units) if entries is None else entries
    if reduction.names is None:
        return combined(reduction.op, [None] * len(entries), reduction.spelled)
    return combined(reduction.op, [known(value(reduction.names[k])) for k in entries], reduction.spelled)


def selected(keyed, value, units, t, index=None):
    """The entry that a keyed read of resolved entries selects at time t (the place of its member), or
    None below its first key: the time matters to a key that reads it."""
    index, entries = keyed.index(value, units) if index is None else index
    place = index.find(float(lazily(keyed.key, value, units, t)))
    return None if place is None else entries[place]


def looked_up(keyed, value, units, t, index=None):
    """The value of a keyed read of resolved entries at time t (the time matters to a key that reads
    it)."""
    found = selected(keyed, value, units, t, index)
    if found is None:
        x = float(lazily(keyed.key, value, units, t))
        raise ExpressionError(f'{keyed.spelled}: no member has a key at or below {x:g}')
    return value(keyed.names[found])


def node_of(reduction, entries):
    """The node of a reduction over its kept entries, for the generated programs of a component.
    `min` and `max` of no entry have no node: the caller fails the run where a rate reads one."""
    if reduction.names is None:
        return nodes.const(len(entries))
    return aggregate_node(reduction.op, (reduction.names[k] for k in entries), reduction.spelled)


def aggregate_node(op, members, spelled):
    """The scalar expression for an operation on its selected member names."""
    return _aggregate(op, [nodes.ref(name) for name in members], spelled)


def _aggregate(op, names, spelled):
    if op == 'count':
        if not names:
            return nodes.const(0)
        parts = [nodes.if_else(name, nodes.const(1), nodes.const(0)) for name in names]
        return parts[0] if len(parts) == 1 else nodes.call('sum', parts)
    if not names:
        empty = {'sum': 0.0, 'any': False, 'all': True}
        if op in empty:
            return nodes.const(empty[op])
        raise ExpressionError(f'{spelled}: {op} of an empty collection has no value')
    if len(names) == 1:
        return names[0]
    return nodes.call(op, names)


# ---- the history of a reduction ------------------------------------------------------------------


def _changes(histories, end):
    """The pieces of the members, merged by time: (time, member, value, rate), in time order and, at
    one time, in the order of the members and of their pieces."""
    found = []
    for k, pieces in enumerate(histories):
        for t, value, rate in pieces:
            if t <= end:
                found.append((t, k, value, rate))
    found.sort(key=lambda change: (change[0], change[1]))
    return found


def exact_member(op, value, rate):
    """Whether this member's current piece can participate in an exact reduction."""
    if isinstance(rate, Curve) or isinstance(value, (str, Unavailable)):
        return False
    return not isinstance(value, bool) if op == 'sum' else rate == 0


def history_of(reduction, entries, histories, end):
    """The pieces (time, value, rate) of a reduction from the pieces of the values of its kept
    entries (`histories`, one list for each kept entry, as the recorder holds them), or None when no
    exact form applies (a curved piece, a value that is unavailable, a least value of lines): the
    recorder then fits the reduction as it fits a formula."""
    op, count = reduction.op, len(entries)
    if reduction.names is None or not entries:
        return None
    flat = [piece for pieces in histories for piece in pieces]
    if any(not exact_member(op, value, rate) for _, value, rate in flat):
        return None
    changes = _changes(histories, end)
    if op == 'sum':
        # Each member is a line: value(t) = intercept + rate * t. Two trees hold the intercepts and
        # the rates, so the sum at a time reads the present lines only.
        intercepts, rates = Pairwise(np.zeros(count)), Pairwise(np.zeros(count))

        def lines(members, t, values, slopes):
            values, slopes = np.asarray(values, dtype=float), np.asarray(slopes, dtype=float)
            intercepts.set_many(members, values - slopes * t)
            rates.set_many(members, slopes)

        return _walk(changes, count, lines, lambda t: (intercepts.total + rates.total * t, rates.total))
    if op in ('count', 'any', 'all'):
        state = np.zeros(count, dtype=bool)
        total = [0]

        def flag(members, t, values, slopes):
            for k, value in zip(members, values):
                total[0] += int(bool(value)) - int(state[k])
                state[k] = bool(value)

        report = {
            'count': lambda t: (total[0], 0.0),
            'any': lambda t: (total[0] > 0, 0.0),
            'all': lambda t: (total[0] == count, 0.0),
        }[op]
        return _walk(changes, count, flag, report)
    tree = Pairwise(np.full(count, math.inf if op == 'min' else -math.inf), op)
    return _walk(
        changes,
        count,
        lambda members, t, values, slopes: tree.set_many(members, values),
        lambda t: (tree.total, 0.0),
    )


def _walk(changes, count, change, report):
    """The pieces of a reduction of `count` members: at each time at which a member has a piece,
    the changes at that time (`change(members, t, values, rates)`; of a member with two pieces at
    one time, the later), then the reduction there, once every member has a value."""
    pieces, seen, k = [], set(), 0
    while k < len(changes):
        t, at = changes[k][0], {}
        while k < len(changes) and changes[k][0] == t:
            _, member, value, rate = changes[k]
            at[member] = (value, rate)
            k += 1
        members = list(at)
        change(members, t, [at[member][0] for member in members], [at[member][1] for member in members])
        seen.update(members)
        if len(seen) == count:
            pieces.append((t, *report(t)))
    return pieces
