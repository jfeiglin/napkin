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
  changes its entry only at the keys, its key times (`Plan.stepped`): a rate and the step of a way
  select it at the key times (`Stepped`), and a read that is no rate from where the time enters the
  band of a key time (`Keys.find`, `band_entry`). Any other x, and keys that change, select it where
  the read is evaluated. The keyed reads of one collection share its entries, its kept entries and,
  where the inputs fix its keys, its index (`Plan.lookup_reads`, `Run.index_for`). A read whose key
  or keys move between moments meets each key, its first key too: one place says which keys it can
  cross, also of members that change in a run (`resolved`), and a way and a prediction of a watched
  condition hold the entry that it selects between them (`region.key_surfaces`), or none
  (`none_selected`).
- **Its reduction** (`op` in REDUCTIONS): `sum`, `count`, `any`, `all`, `min` or `max` of its kept
  entries. An empty `sum` is zero in its unit, `count` zero, `any` false and `all` true; `min` and
  `max` of an empty collection fail when they are read (D4). A sum adds in the shape of a pairwise
  tree (`trees.pairwise_sum`), so its bits depend on the present values only. `latest` of the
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
  the caller can make (a key on a trajectory, with its comparison band: `region.Region`). A read of
  keys that hold compares them with their comparison band too, as each evaluator does
  (docs/language/numerics.md, "The comparison band"): a key inside the band of x is at or below x, and
  two keys inside the band of each other are equal (`Keys.find`, `key_sides`). The natural keys of
  members that change in a run, the start of an occurrence and the creation number of a flow, hold
  too, and compare so (`member_at`). A rate and the step of a way read a keyed read by the time at its
  key times, and the natural keys with no band, as the step does (`at_keys`, `Plan.reads_at_keys`).
  A read whose key moves through the band keeps the side from which it comes to the root
  (`region.Region`; the band rule): the search of the next change of a moving read, and a read by the
  time in a rate, take the sorted order.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from itertools import islice

import numpy as np

from ...core import expr as nodes
from ...core.comparisons import against
from ...core.errors import ExpressionError, digits
from ...core.units import UnitRegistry
from ...program.record import Unavailable
from ...program.refs import REDUCTIONS
from ..locate import first_true
from .reads import lazily
from .trees import pairwise_sum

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

    def __init__(self, keys, *, natural=False):
        self.natural = natural
        keys = np.asarray(keys, dtype=float)
        self.keys = keys
        self.order = np.argsort(keys, kind='stable')  # equal keys keep their order of creation
        self.sorted = keys[self.order]

    def natural_member(self, units, key):
        """A constant lookup over creation numbers, with the comparisons of this plan."""
        x = float(key.value)
        side = key_sides(units, key, x, lambda i: key_node(int(self.keys[i])), self.keys)
        return self.find(x, side)

    def find(self, x, side=None):
        """The entry that a key x selects (`at_or_below`), or None below the first key. With `side`, the
        comparison band of the keys decides (`greatest`, `key_sides`). For natural keys eligibility is monotone.
        A field used by `by` can have a different scale on each member, so a distant key can be
        eligible even if its nearer neighbor is not. Compare these keys in creation order."""
        if side is not None and not self.natural:
            return greatest(range(len(self.keys)), lambda i: side(None, i) >= 0, side)
        return found_in_order(self.sorted, len(self.sorted), x, side, lambda place: int(self.order[place]))

    @staticmethod
    def in_order(keys, count, x, side=None):
        """`find` over the first `count` of `keys` that are in their sorted order already, equal keys in
        their order of creation (the starts of the occurrences of an event): no sort, and a search of
        the order, unless the band can change the entry (`_near`)."""
        return found_in_order(keys, count, x, side, int)

    def times(self):
        """The distinct keys, in order: the times at which a lookup by the time changes."""
        return np.unique(self.sorted)


def found_in_order(ordered, count, x, side, entry):
    """The entry that a key x selects among the first `count` keys in their sorted order (`ordered`),
    `entry(place)` the entry of the key at a place of that order (`Keys.find`)."""
    place = at_or_below(ordered, x, hi=count)
    if side is not None and _near(ordered, count, x, place, side, entry):
        return greatest(range(count), lambda j: side(None, j) >= 0, side)
    return None if place < 0 else entry(place)


def _near(ordered, count, x, place, side, entry):
    """Whether the band of the keys can change the entry that the sorted order finds for x at `place`
    (`Keys.find`). Eligibility grows with the key, so the next key in the sorted order is the first that
    can be inside the band of x. A read of a rate on the sides in force (`Run._sides_of`) can read a
    key equal to x as above it, and two keys in the sorted order as in the other order: the band
    decides those too."""
    following = place + 1
    if following < count and side(None, entry(following)) >= 0:
        return True
    if place >= 0 and ordered[place] == x and side(None, entry(place)) < 0:
        return True
    return place >= 1 and side(entry(place), entry(place - 1)) <= 0


@dataclass(frozen=True)
class Stepped:
    """A keyed read by the time with keys that the inputs fix (`Plan.stepped`): the engine name of the
    value of the entry that it selects from each distinct key of its kept entries (`times`) to the next;
    it reads that value, as it is then. Below the first key it fails, with the read as a model writes
    it (`quoted`)."""

    quoted: str
    times: np.ndarray
    names: tuple

    def place(self, t):
        """The place of the key interval of time t (`at_or_below`), or an ExpressionError below the
        first key."""
        place = at_or_below(self.times, t)
        if place < 0:
            raise ExpressionError(f'{self.quoted}: no member has a key at or below {digits(t)}')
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


@dataclass(frozen=True, eq=False)
class MemberFilter:
    """A where over members that change in a run: its test bound to each member (`bind(plan,
    point)`), in the plan of the run that reads it, which holds that member and keeps the test bound
    once (`Plan.member_test`). Its operands stay live."""

    bind: Callable
    before: MemberFilter | None = None

    def keeps(self, plan, point, value, units, t):
        if self.before is not None and not self.before.keeps(plan, point, value, units, t):
            return False
        return bool(lazily(plan.member_test(self, point), value, units, t))

    def kept(self, plan, members, value, units, t):
        """The members that the filter keeps (`where`), in their order: the test of each is the filter
        bound to it."""
        return list(
            where(
                ((member, self) for member in members),
                lambda m, test: test.keeps(plan, m, value, units, t),
            )
        )

    def reads(self, plan, members):
        """Operands read by any of the filters on the supplied members."""
        found = self.before.reads(plan, members) if self.before is not None else set()
        for point in members:
            found.update(nodes.names(plan.member_test(self, point)))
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

    def copied(self):
        """A history of its own with the same occurrences, in the same order, which grows apart from this
        one (a run's plan, `plan.RunPlan`)."""
        return OccurrenceHistory(list(self.points), list(self.starts), self.stop)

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
    `at` or `latest`), its spelling (`refs.spelled`) and the read as a model writes it for a message
    (`quoted`, `refs.quoted`), with its members (`tests`, `keys` and `names` of the entries
    that the plan resolved, or the `source` of members that change in a run with its `steps`, its
    where `keep` and its key field `by`) and the node of its key (`key`; `by_time` when it is the
    time `t`)."""

    name: str
    op: str
    spelled: str
    quoted: str = field(compare=False)  # for the text of a message only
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
        return self.member_reads(plan, plan.members_ever(self.source))

    def member_reads(self, plan, members):
        """Dependencies contributed by these members, including their membership and selection.
        The recorder can ask just for the members added since its last boundary."""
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
        found = self.keep.reads(plan, members) if self.keep else set()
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

    def selected(self, members, value, units, t, plan):
        """The members that change in a run, of `members` in the run's `plan`, that its where keeps at
        this read (`MemberFilter.kept`): all of them when it has none."""
        return members if self.keep is None else self.keep.kept(plan, members, value, units, t)

    def member_at(self, members, plan, read, t, units, at_keys=False):
        """The member, of `members` that change in a run, that its key selects (`member_at`)."""
        return member_at(
            members,
            self.source,
            self.key,
            read,
            units,
            t,
            self.quoted,
            plan,
            self.keep,
            self.by,
            at_keys=at_keys,
        )

    def index(self, value, units, entries=None):
        """The index of the keys of its kept entries (`Keys`), and those entries: the key of an entry is
        the value of an engine name, or its row."""
        entries = self.kept(value, units) if entries is None else entries
        keys = [
            float(known(value(self.keys[k]))) if isinstance(self.keys[k], str) else self.keys[k]
            for k in entries
        ]
        return Keys(keys, natural=all(type(self.keys[k]) is int for k in entries)), entries

    def stepped(self, entries, index):
        """Of a keyed read by the time over keys that the inputs fix (`Plan.stepped`), with its kept
        entries and their index, the entry that it selects from each of their distinct keys to the next
        (`Stepped`)."""
        times = index.times()
        names = tuple(self.names[entries[index.find(key)]] for key in times.tolist())
        return Stepped(self.quoted, times, names)

    def present(self, run, value=None, units=None, fresh=False, at_keys=False):
        """Its members now in a run (`Members`), from what the run holds of them (`Run.kept_of`,
        `Run.index_for`, `Run.stepped_of`); with `fresh`, while a stage's own writes can change them,
        what a read finds from `value(name)`: the kept entries of a reduction (a keyed read finds them
        as it reads). A keyed read by the time over keys that the inputs fix selects its entry at its
        key times (`Stepped`) where the read is `at_keys`: a rate, and the step of a way; any other read
        compares the time with the keys with their band (`Keys.find`)."""
        plan = run.plan
        if self.source is not None:
            return Members(plan.members(self.source))
        if self.op != 'at':
            return Members(self.kept(value, units) if fresh else run.kept_of(self.name))
        if at_keys and plan.stepped(self.name):
            if fresh:
                index, entries = self.index(value, units)
                return Members(stepped=self.stepped(entries, index))
            return Members(stepped=run.stepped_of(self.name))
        if fresh:
            return Members()
        found = run.index_for(self.name)
        return Members() if found is None else Members(found[1], found[0])

    # ---- its value

    def value(self, read, units, t, members=None, plan=None, at_keys=False):
        """Its value at time t, from `read(name)`, the value of an engine name, and what the caller holds
        of its members (`Members`; of members that change in a run, with their `plan`). What the
        caller does not hold it finds from what it reads. `at_keys`: a read of a rate or of the step of
        a way, which selects a member that changes in a run by its natural key with no band
        (`member_at`)."""
        if self.source is not None:
            return _dynamic_value(self, members.entries, plan, read, t, units, at_keys)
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
        return _looked_up(self, read, units, t, index)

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

    def floor(self, plan, unit):
        """The floor source of its value for a comparison (`floors.Floors`): of a read that selects among
        members, those members, whose largest floor it has, of members that change in a run every member
        that the program can make (`Floors.members`); of a read of members that no test or key selects
        among, the node of what it reduces or selects; None where its unit gives the floor."""
        if self.source is not None:
            return (
                plan.floors.members(self.source, self.steps)
                if self.op in ('at', 'sum', 'min', 'max')
                else None
            )
        if self.op in ('sum', 'min', 'max'):
            if not self.names:
                return unit
            if all(test is None for test in self.tests):
                return node_of(self, range(len(self.tests)))
            return tuple(map(nodes.ref, self.names))
        if self.op != 'at':
            return None
        return tuple(map(nodes.ref, self.names))

    def definition(self, plan):
        """The formula that supplies its value now (`Plan.comparison_quantity`), which its literal value
        follows: of a read of the newest member of members that change in a run, that member's value;
        of a read of members that no test or key selects among, what it reduces or selects; else
        None."""
        if self.source is not None:
            if self.op != 'at' or self.key is not None or self.keep is not None or self.by is not None:
                return None
            members = plan.members_ever(self.source)
            return nodes.ref(plan.project(members[-1], self.steps)) if members else None
        if self.op in ('sum', 'min', 'max'):
            if self.names and all(test is None for test in self.tests):
                return node_of(self, range(len(self.tests)))
            return None
        return None


def member_at(
    members, source, key, read, units, t, quoted, plan, keep=None, by=None, entering=None, at_keys=False
):
    """The member that a key selects (`at_or_below`) across active flows or occurrences, of those that
    a where keeps (`MemberFilter.kept`). An occurrence that enters now (`entering`) is the newest.
    `quoted` is the read as a model writes it, for the message of a read that selects none. A key
    compares with the keys of the members with their band (`key_sides`): with a field that `by` names,
    and with their natural keys, which hold (the start of an occurrence, the creation number of a
    flow), unless the read is `at_keys`: a rate, and the step of a way, select by the natural keys with
    no band, as the step does."""
    if entering is not None and (keep is not None or by is not None):
        members = [*members, entering]
        entering = None
    if keep is not None:
        members = keep.kept(plan, members, read, units, t)
    if source[0] == 'occurrences' and by is None:
        if key is None and entering is not None:
            return entering
        if key is None and len(members):
            return members[-1]
        if key is not None:
            # The natural key of an occurrence is its start, which holds (`key_node`): a key compares
            # with it with their band, as with any key (`key_sides`).
            limit = float(lazily(key, read, units, t))
            if isinstance(members, OccurrenceHistory):
                starts = members.starts
            else:
                # Filtering preserves start order, including creation order for equal starts.
                starts = [known(read(f'{m[1]}.started')) for m in members]
            count = len(members)
            if entering is not None:  # the newest: it starts now
                starts, members, count = [*islice(starts, count), t], [*members, entering], count + 1
            side = (
                None
                if at_keys
                else key_sides(units, key, limit, lambda i: key_node(float(starts[i])), starts)
            )
            place = Keys.in_order(starts, count, limit, side)
            if place is not None:
                return members[place]
        raise ExpressionError(f'{quoted}: no occurrence has started at or before the requested time')
    limit = lazily(key, read, units, t)
    keys = [known(read(plan.project(m, (by,)))) if by is not None else plan.number(m[1]) for m in members]
    if by is not None:
        side = key_sides(units, key, float(limit), lambda i: nodes.ref(plan.project(members[i], (by,))), keys)
    elif at_keys:
        side = None
    else:  # the creation number of a flow, its natural key
        side = key_sides(units, key, float(limit), lambda i: key_node(keys[i]), keys)
    index = Keys(keys, natural=by is None).find(limit, side)
    if index is None:
        raise ExpressionError(f'{quoted}: no member has a key at or below {digits(limit)}')
    return members[index]


def _dynamic_value(dynamic, members, plan, value, t, units, at_keys=False):
    """The value of a read of members that change in a run, from these members and `value(name)`
    (`at_keys`: `member_at`)."""
    op = dynamic.op
    if op == 'at':
        point = dynamic.member_at(members, plan, value, t, units, at_keys)
        return known(value(plan.project(point, dynamic.steps)))
    members = dynamic.selected(members, value, units, t, plan)
    if op == 'latest':
        if not members:
            raise ExpressionError(f'{dynamic.quoted}: the event has not started')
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
        return pairwise_sum(values)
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


def key_sides(units, key, x, nodes_of, keys):
    """`side(i, j)` for `Keys.find`: the side of the key of entry i (`nodes_of(i)`, `keys[i]`), or of the
    key of the read `key` with the value x where i is None, against the key of entry j, with the
    comparison band of the two (docs/language/numerics.md, "The comparison band"): 1, 0 inside the
    band, or -1. None where `units` has no comparisons (a registry of units alone): the sorted order
    decides."""
    if not isinstance(units, UnitRegistry):
        return None
    comparisons = units.comparisons

    def side(i, j):
        left, a = (key, x) if i is None else (nodes_of(i), float(keys[i]))
        gap, band = comparisons.gap_band(left, nodes_of(j), a, float(keys[j]))
        return 0 if against('eq', gap, band) else 1 if gap > 0 else -1

    return side


def band_entry(units, key, node, at):
    """Where the time enters the band of a key time from below, for a keyed read by the time whose key
    is `key`: the first float time x at which the key `at` (its node `node`) is at or below x with
    their comparison band, as `key_sides` reads it (`Keys.find`). `at` itself where `units` has no
    comparisons. Inside the band the read selects the entry of the key time (docs/language/numerics.md,
    "The band rule")."""
    if not isinstance(units, UnitRegistry):
        return at
    comparisons = units.comparisons

    def reaches(x):
        gap, band = comparisons.gap_band(key, node, x, at)
        return gap >= 0 or against('eq', gap, band)

    # A band containing zero has no later entry in the run. Near zero the algebraic
    # estimate can be many representable times away from where the rounded gap enters.
    if at <= 0 or reaches(0.0):
        return 0.0
    x = max(0.0, float(at - comparisons.band(key, node, at, at)))
    if not reaches(x):
        return first_true(reaches, x, at)
    before = math.nextafter(x, -math.inf)
    return first_true(reaches, 0.0, before) if reaches(before) else x


def selected(keyed, value, units, t, index=None, banded=True):
    """The entry that a keyed read of resolved entries selects at time t (the place of its member), or
    None below its first key: the time matters to a key that reads it. With `banded`, the keys compare
    with their comparison band (`Keys.find`); without, in their sorted order, as the search of the next
    change of a read whose key moves takes them (`Sparse._selector`)."""
    index, entries = keyed.index(value, units) if index is None else index
    x = float(lazily(keyed.key, value, units, t))
    side = None
    if banded:
        side = key_sides(units, keyed.key, x, lambda i: key_node(keyed.keys[entries[i]]), index.keys)
    place = index.find(x, side)
    return None if place is None else entries[place]


def key_node(key):
    """The node of a key: the value of an engine name, or a natural key that holds (the row of a
    resolved entry, the creation number of a flow, the start of an occurrence), a number."""
    return nodes.ref(key) if isinstance(key, str) else nodes.const(key)


def resolved(keyed, plan):
    """A keyed read as a keyed read of resolved entries (`indexed`): the one place that says which keys
    a read can cross, each inner key and the first, below which it selects no member
    (docs/language/values-and-types.md, "Keys"). A keyed read of resolved entries is one. A keyed read
    by a key (`key`) of members that change in a run is one over the members that it has now
    (`Plan.members`), in their order, with the name and the spelling of the read: of each member, the
    test of its where bound to it (`MemberFilter`), its key (the engine name of the field that `by`
    names, else its natural key, which holds: the start of an occurrence, the creation number of a flow)
    and the engine name of what it projects. Its members change only at moments, where the way that
    holds it is made again. None for any other read: a reduction, and the newest occurrence (no key)."""
    if keyed.indexed:
        return keyed
    if not (keyed.dynamic and keyed.selects) or keyed.key is None:
        return None
    members = plan.members(keyed.source)
    filters = []
    keep = keyed.keep
    while keep is not None:
        filters.insert(0, keep)
        keep = keep.before
    tests, keys = [], []
    for place, point in enumerate(members):
        bound = [plan.member_test(each, point) for each in filters]
        tests.append(None if not bound else bound[0] if len(bound) == 1 else nodes.boolean('and', bound))
        if keyed.by is not None:
            keys.append(plan.project(point, (keyed.by,)))
        elif keyed.source[0] == 'occurrences':
            keys.append(float(members.starts[place]))
        else:
            keys.append(plan.number(point[1]))
    return Collection(
        keyed.name,
        'at',
        keyed.spelled,
        keyed.quoted,
        tests=tuple(tests),
        keys=tuple(keys),
        names=tuple(plan.project(point, keyed.steps) for point in members),
        key=keyed.key,
    )


def none_selected(keyed, value, units, t):
    """The failure of a keyed read that selects no member at time t, from `value(name)`, the value of an
    engine name: its key is below the first key, or the collection is empty (spec, "Collections, keys and
    projections"). The run stops with `evaluation` where it reads it."""
    if keyed.dynamic and keyed.source[0] == 'occurrences' and keyed.by is None:
        return ExpressionError(f'{keyed.quoted}: no occurrence has started at or before the requested time')
    x = float(lazily(keyed.key, value, units, t))
    return ExpressionError(f'{keyed.quoted}: no member has a key at or below {digits(x)}')


def _looked_up(keyed, value, units, t, index=None):
    """The value of a keyed read of resolved entries at time t (the time matters to a key that reads
    it)."""
    found = selected(keyed, value, units, t, index)
    if found is None:
        raise none_selected(keyed, value, units, t)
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
