"""The slots of a run, the definitions that fill them, and what is out of date.

Each value of a run has a **slot**: a number in the list `V`. The values of an occurrence are a **frame**: a row of
slots from a base `b`, in the order that its kind gives (`moment.Kind`), so that a definition is compiled once for
all the occurrences of a kind.

A slot holds its value, or has a **definition**, which says how its value follows from other slots. A definition is
a formula, the description of a distribution, or a read of a collection (`Fold`) or its members (`Group`). `Cells.cell` holds, for each slot
with a definition, the definition, its frame and the slots that it reads; so a formula that a stage assigns, a
member that joins a collection and a declared formula are one kind of data.

**Marks and pulls.** A write marks what reads the slot, through any number of definitions, as out of date
(`mark`). A read brings a slot up to date with what it needs (`pull`). Nothing else is evaluated. A slot that
**moves** between moments (it reads the time, a stock that a flow meets, or the rate of a flow) is up to date for
one moment only (`stamp`), and its stocks and rates come from the component that integrates them.

Before what a component reads changes, the component is brought to the present (`before`): it writes its levels and
rates by the mode that ends here, and records its step.
"""

from __future__ import annotations

import functools
import math
from bisect import bisect_left, bisect_right, insort
from operator import itemgetter
from types import SimpleNamespace

import numpy as np

from napkin.core import expr as X
from napkin.core.errors import ExpressionError
from napkin.core.evaluation import value as folded
from napkin.engine.failures import SimulationError
from napkin.engine.timeline.chance import described

from . import NotCovered, jets, quiet
from .emit import FAULTS, MISSING, Comparisons, Held, NoValue, Writer
from .guards import Node, Quantity, add
from .jets import INF

HUGE = 1.7e308  # the extreme of no member, and past the size of any value
LARGE = 1e290  # the largest number in an exact sum: the parts of a sum of any length stay finite
first = itemgetter(0)


class Linked:
    """What the link of a program or of a kind of occurrence makes, once and in one order. The state of a run
    refers to it by its number (`Cells.linked`)."""

    number = None


def named(slots, i):
    """The name of slot i in a generated text, by its order there; `slots` gives the name of each slot."""
    return slots.setdefault(i, f'i{len(slots)}')


# ---- definitions ------------------------------------------------------------------------------------------------


class Formula(Linked):
    """An expression as a definition, for every frame that uses it. `at` gives, for each name that it reads,
    whether its slot is in the frame, and its place."""

    def __init__(self, cells, node, kind):
        cells.enter(self)
        self.cells, self.node, self.made, self.slots = cells, node, {}, {}
        names = [n for n in sorted(X.names(node)) if n not in cells.plan.draws]
        self.at = {n: cells.place(n, kind) for n in names}
        inside = any(own for own, _ in self.at.values())
        self.fixed = None if inside else tuple(i for _, i in self.at.values())
        text = Writer(cells.units, cells.tools, self.name).write(node).text
        self.function = cells.tools.compiled('V,b', text, self.slots)

    def name(self, n):
        if n not in self.at:
            return f'DRAW({n!r},b)'
        inside, i = self.at[n]
        return f'V[b+{i}]' if inside else f'V[{named(self.slots, i)}]'

    def reads(self, b):
        """The slots that it reads in a frame."""
        if self.fixed is not None:
            return self.fixed
        return tuple(b + i if inside else i for inside, i in self.at.values())

    def value(self, V, b):
        """Its value, or `NoValue`."""
        try:
            v = self.function(V, b)
        except FAULTS as error:
            raise NoValue(str(error)) from None
        if v.__class__ is float and not -HUGE < v < HUGE:
            raise NoValue('no finite value')
        return v

    def held(self, moves, banded=False):
        """Its functions while the reads that `moves` marks move (`emit.Held`)."""
        key = moves, banded
        found = self.made.get(key)
        if found is None:
            reads = [n for n, m in zip(self.at, moves) if m]
            plain = {n for n in reads if self.cells.plain(n)}
            writer = Writer(self.cells.units, self.cells.tools, self.name, reads, True, banded, plain)
            found = self.made[key] = Held(writer, self.node, self.cells.tools, self.slots)
            found.origin = self.number, moves, banded
        return found


class Described(Linked):
    """What a distribution says: its mean, its median or another of its numbers."""

    def __init__(self, cells, source, which, kind):
        cells.enter(self)
        self.units, self.which, self.source = cells.units, which, cells.place(source, kind)

    def reads(self, b):
        inside, i = self.source
        return (b + i if inside else i,)

    def value(self, V, b):
        return described(V[self.reads(b)[0]], self.units, self.which)

    def held(self, moves, banded=False):
        raise NotCovered('a distribution that moves between moments')


class Member:
    """A member of a collection: the slot that it projects (None: a member alone), its tests, its frame, the slot
    of its key or its natural key, the slots that it reads, and those of them that say its place in the group."""

    __slots__ = ('base', 'key', 'key_slot', 'places', 'reads', 'slot', 'tests')

    def __init__(self, op, slot, tests, base, key_slot, key, reads):
        self.slot, self.tests, self.base, self.key_slot, self.key = slot, tests, base, key_slot, key
        self.reads = tuple(dict.fromkeys(r for r in (slot, key_slot, *reads) if r is not None))
        mine = {'at': (key_slot,), 'latest': ()}.get(op, (slot,))
        self.places = tuple(r for r in (*mine, *reads) if r is not None)


class Collection(Linked):
    """The rule of a read of a collection: its operation, the key that it asks, and where its members come from."""

    def __init__(self, cells, collection, kind):
        cells.enter(self)
        self.cells, self.collection, self.kind = cells, collection, kind
        self.op = collection.op
        self.asked = None if collection.key is None else cells.formula(collection.key, kind)
        self.members = []
        if collection.source is None:
            keys = collection.keys or [0] * len(collection.tests)
            names = collection.names or [None] * len(collection.tests)
            for name, test, key in zip(names, collection.tests, keys):
                formula = None if test is None else cells.formula(test, kind)
                self.members.append(
                    (
                        None if name is None else cells.place(name, kind),
                        () if formula is None else (formula,),
                        cells.place(key, kind) if isinstance(key, str) else None,
                        key,
                    )
                )

        # Whether its members differ from frame to frame: by a slot or a test of the frame that reads them.
        self.own = any(
            (name is not None and name[0])
            or (key_slot is not None and key_slot[0])
            or any(formula.fixed is None for formula in tests)
            for name, tests, key_slot, _ in self.members
        )

    @functools.cached_property
    def sided(self):
        """Whether the key that it asks can have a switch."""
        return self.asked is not None and self.asked.held((True,) * len(self.asked.at)).count > 0

    @property
    def framed(self):
        return self.own or self.number in self.cells.framed

    def group(self, b):
        """The members in a frame: those of an earlier read by this rule, or those of the moment."""
        cells, source = self.cells, None
        if self.collection.source is not None:
            kind, owner, *side = self.collection.source
            source = ('occurrences', owner, *side)
            if kind != 'occurrences':
                source = 'flows', ('outflow', 'inflow').index(side[0]), cells.slot_of(owner, self.kind, b)
        key = self.number, source, b if self.framed else None
        if key not in cells.groups:
            Group(self, b, key).open()
            if key not in cells.groups:  # a test of a member reads the frame (`Group.split`)
                return self.group(b)
        return cells.groups[key]

    def fold(self, b):
        """A read by this rule in a frame."""
        group = self.group(b)
        found = Fold(self, b, group)
        group.folds[found] = None
        return found


class MemberTest:
    """A `where` for the members of one kind: it reads slots of the frame of the member (`m`) and of the reader."""

    def __init__(self, cells, node, kind, member_kind):
        self.places, self.slots = {}, {}
        self.framed = False  # whether it reads the frame of the reader
        self.origin = None  # (the number of a rule, the place of the test in it, the member, its kind)
        for n in sorted(X.names(node)):
            if member_kind is not None and n in member_kind.at:
                self.places[n] = 'm', member_kind.at[n]
            else:
                inside, i = cells.place(n, kind)
                self.places[n] = 'b' if inside else '', i
                self.framed = self.framed or inside
        text = Writer(cells.units, cells.tools, self.name).write(node).text
        self.function = cells.tools.compiled('V,b,m', text, self.slots)

    def name(self, n):
        frame, i = self.places[n]
        return f'V[{frame}+{i}]' if frame else f'V[{named(self.slots, i)}]'

    def value(self, V, b, m):
        return self.function(V, b, m)

    def reads(self, b, m):
        return [i + {'b': b, 'm': m, '': 0}[frame] for frame, i in self.places.values()]


class Group:
    """The members of a collection: a definition of its own slot, whose value is a number that grows with each
    change. So the reads that share members (`Fold`) read one slot, and a member that joins is linked once.

    It is an index that follows the changes. A write of what a member reads puts the member in `changed`
    (`Cells.mark`), and only these are read again (`value`): the row of a member, which is its value or its key, goes
    in the exact sum (`parts`), in the count of the yes (`true`) or in the order (`order`: pairs of a row and the
    number of the member). So a read costs what changed since the last one, not the number of the members. The
    members of which a row moves between moments, or has no number, are `apart`: each read looks at them."""

    def __init__(self, rule, b, key):
        self.rule, self.b, self.origin, self.source = rule, b, key, key[1]
        self.members, self.count = {}, 0  # {number: member}, in order of creation
        self.reading, self.hot = {}, {}  # {slot: {the numbers of the members that read it}}; those that move
        self.changed, self.apart, self.rows = {}, {}, {}  # numbers; numbers; {number: its row in the index}
        self.parts, self.true, self.order = [], 0, []
        self.version = 0  # how often the index changed
        self.folds, self.slot = {}, None  # its reads

    def open(self):
        """Take a slot, and the members of the moment."""
        cells, rule, b = self.rule.cells, self.rule, self.b
        cells.groups[self.origin] = self
        self.slot = cells.add(None, 0)
        cells.define(self.slot, self, b)
        if self.source is not None:
            cells.folds.setdefault(self.source, {})[self] = None
            for one in list(cells.present(self.source)):
                if self.origin in cells.groups:
                    self.enter(one)
            return

        def absolute(place):
            return None if place is None else b + place[1] if place[0] else place[1]

        for name, tests, key_slot, key in rule.members:
            reads = [r for formula in tests for r in formula.reads(b)]
            self.join(Member(rule.op, absolute(name), tests, b, absolute(key_slot), key, reads))

    def close(self):
        """No read needs the members of this frame any more."""
        cells = self.rule.cells
        for number in list(self.members):
            self.leave(number)
        cells.define(self.slot, None, self.b)
        del cells.groups[self.origin]
        cells.folds.get(self.source, {}).pop(self, None)

    # ---- the members

    def enter(self, one):
        """A member of a collection whose members change: an occurrence, or a connection at an endpoint."""
        rule, cells, tests, reads = self.rule, self.rule.cells, [], []
        c, keep = rule.collection, rule.collection.keep
        depth = 0
        while keep is not None:
            test = cells.member_test(keep, one, rule.kind)
            if test and test.origin is None:
                test.origin = rule.number, depth, one.point, one.kind and one.kind.number
            keep, depth = keep.before, depth + 1
            if test is False:
                return
            if test is not None:
                if test.framed and not rule.framed:
                    self.split(one)
                    return
                tests.append(test)
                reads += test.reads(self.b, one.base)
        occurs = self.source[0] == 'occurrences'
        started = one.base + one.kind.started if occurs else None
        slot = started if c.op == 'latest' else cells.project(one, c.steps) if c.steps else None
        key = cells.project(one, (c.by,)) if c.by else started
        number = self.join(Member(c.op, slot, tuple(reversed(tests)), one.base, key, one.number, reads))
        if not occurs:  # an occurrence stays a member, a connection leaves with its flow
            one.folds.append((self, number))

    def split(self, one):
        """A test of a member reads the frame of the reader: from now on, each frame has members of its own."""
        cells, folds = self.rule.cells, list(self.folds)
        cells.framed.add(self.rule.number)
        for fold in folds:
            fold.group = self.rule.group(fold.b)
            fold.group.folds[fold] = None
            if fold.slot is not None:
                cells.define(fold.slot, fold, fold.b)
        self.close()

    def join(self, member):
        cells, number = self.rule.cells, self.count
        cells.before(self.slot)
        self.members[number] = member
        self.count += 1
        for r in member.reads:
            if r not in self.reading:
                self.reading[r] = {}
                cells.link(r, self.slot)
                cells.indexes.setdefault(r, {})[self] = None
                if cells.moving[r]:
                    self.hot[r] = None
            self.reading[r][number] = None
        self.changed[number] = None
        cells.changed(self.slot)
        return number

    def leave(self, number):
        member, cells = self.members.get(number), self.rule.cells
        if member is None:
            return
        cells.before(self.slot)
        self.take_out(number)
        self.changed.pop(number, None)
        for r in member.reads:
            del self.reading[r][number]
            if not self.reading[r]:
                del self.reading[r]
                self.hot.pop(r, None)
                cells.unlink(r, self.slot)
                del cells.indexes[r][self]
        del self.members[number]
        cells.changed(self.slot)

    def turn(self, r):
        """The slot r moves between moments from now on, or no longer (`Cells.moves`)."""
        if self.rule.cells.moving[r]:
            self.hot[r] = None
        else:
            self.hot.pop(r, None)
        for number in self.reading[r]:
            self.take_out(number)
            self.changed[number] = None
        self.rule.cells.mark(self.slot)

    # ---- the index

    def row(self, V, member):
        """What the index holds of a member: its value or its key, a yes/no as 1 or 0; None where a test leaves it
        out."""
        op, slot = self.rule.op, member.slot
        if not self.keeps(V, member):
            return None
        if op == 'latest':
            return 0
        if op == 'at':
            return 0 if self.rule.asked is None else float(self.key(V, member))
        if op in ('count', 'any', 'all'):
            return 1 if slot is None or V[slot] else 0
        if V[slot] is MISSING:
            raise NoValue('a member that has no value')
        return float(V[slot]) if op == 'sum' else V[slot]

    def keeps(self, V, member):
        """Whether the tests keep a member."""
        b = self.b
        for test in member.tests:
            if not (test.value(V, b, member.base) if test.__class__ is MemberTest else test.value(V, b)):
                return False
        return True

    def key(self, V, member):
        return member.key if member.key_slot is None else V[member.key_slot]

    def put_in(self, number, row):
        """The row of a member enters the index."""
        op = self.rule.op
        self.rows[number] = row
        if op == 'sum':
            self.parts = summed(self.parts, row)
        elif op in ('count', 'any', 'all'):
            self.true += row
        else:
            insort(self.order, (row, number))

    def take_out(self, number):
        """A member is not in the index any more."""
        op, row = self.rule.op, self.rows.pop(number, None)
        self.version += 1
        self.apart.pop(number, None)
        if row is None:
            return
        if op == 'sum':
            self.parts = summed(self.parts, -row)
        elif op in ('count', 'any', 'all'):
            self.true -= row
        else:
            del self.order[bisect_left(self.order, (row, number))]

    def ordered(self, V):
        """The pairs of a key and the number of its member, in their order; of equal keys the later one is last."""
        if not self.apart:
            return self.order
        rows = [(self.row(V, member), number) for number, member in self.loose(V)]
        return sorted([*self.order, *rows])

    def equals(self, rows, k):
        """The first and the last place of the keys that are equal to that at a place of `ordered`."""
        side, low, high = self.rule.cells.tools.side, k, k
        while low and side(rows[low - 1][0], rows[low][0], 0.0) == 0:
            low -= 1
        while high + 1 < len(rows) and side(rows[high][0], rows[high + 1][0], 0.0) == 0:
            high += 1
        return low, high

    def loose(self, V):
        """(number, member) of the members that are apart and that the tests keep."""
        members = self.members
        return [(n, members[n]) for n in sorted(self.apart) if self.keeps(V, members[n])]

    def newest(self, V):
        """(number, member) of the newest member that the tests keep, or None."""
        best = self.order[-1][1] if self.order else -1
        for number in sorted(self.apart, reverse=True):
            if number > best and self.keeps(V, self.members[number]):
                best = number
                break
        return None if best < 0 else (best, self.members[best])

    def kept(self, V):
        """(number, member) of all the members that the tests keep, in the order of their creation. It reads no value of
        a member, so the index can wait for one that is not known yet: the tests of what changed are asked again."""
        changed, apart, rows = self.changed, self.apart, self.rows
        return [
            (n, m)
            for n, m in self.members.items()
            if (self.keeps(V, m) if n in changed or n in apart else n in rows)
        ]

    # ---- as a definition

    def reads(self, b):
        return self.reading

    def asks(self):
        """The slots that must be up to date before the group is: those that move, and those of what changed."""
        return dict.fromkeys((*self.hot, *(r for n in self.changed for r in self.members[n].reads)))

    def renew(self):
        """Read again the members that changed."""
        cells, exact = self.rule.cells, self.rule.op == 'sum'
        changed, self.changed = self.changed, {}
        for number in changed:
            member = self.members[number]
            self.take_out(number)
            try:
                if any(map(cells.moving.__getitem__, member.places)):
                    row = math.nan
                else:
                    for r in member.places:
                        cells.pull(r)
                    row = self.row(cells.V, member)
            except FAULTS:
                row = math.nan  # each read finds again that it has no value
            if row is None:
                continue
            if row != row or (exact and not abs(row) < LARGE):
                self.apart[number] = None
            else:
                self.put_in(number, row)

    def value(self, V, b):
        """Another number for each change of what the members read."""
        self.renew()
        return V[self.slot] + 1

    def held(self, moves, banded=False):
        return Choiceless()


def summed(parts, x):
    """The parts of an exact sum with one more number: none overlaps another, so `math.fsum` of them is the sum of the
    numbers, rounded once, in whatever order they came and went."""
    found = []
    for y in parts:
        big, small = (x, y) if abs(x) >= abs(y) else (y, x)
        x = big + small
        rest = small - (x - big)
        if rest:
            found.append(rest)
    return [*found, x] if x else found


class Choiceless:
    """How a step holds a definition that has no choice of its own: what `emit.Held` says of its choices, for none. It
    is that of the members of a collection of which a value moves: each read looks at the members itself (`HeldFold`)."""

    count, text, tied, widths, ways = 0, None, False, (), None

    def counting(self, V, b, S, c):
        """See `emit.Held.counting`. Its value rises with each of its reads (None)."""

    def meets(self, j):
        return False

    def loose(self, V, b, S, c, j):
        return 0.0

    def many(self, V, b, S, c):
        return self.value(V, b, S, c)

    def start(self, V, b, S, c):
        pass

    def value(self, V, b, S, c):
        return 0

    def gaps(self, V, b, S, c):
        return []

    def side_of(self, S, c):
        return ()

    def outputs(self, sums, V, b, S, c, slots):
        return None, []


class Asked:
    """The key that a read asks, where it has a switch: it has a slot and a definition of its own, so its switch is a
    choice as each other is. For the read it is the value of this slot."""

    count = 0

    def __init__(self, cells, formula, b):
        free = cells.run.free
        self.slot = free.pop() if free else cells.add(None, MISSING)
        cells.V[self.slot] = MISSING
        cells.define(self.slot, formula, b)

    def drop(self, cells):
        cells.define(self.slot, None, 0)
        cells.run.free.append(self.slot)

    def reads(self, _):
        return (self.slot,)

    def value(self, V, _):
        if V[self.slot] is MISSING:
            raise NoValue('the key has no value')
        return V[self.slot]

    def held(self, _):
        return self

    def outputs(self, sums, V, b, S, c, slots):
        return sums.found.get(self.slot) if slots else Quantity({}, float(V[self.slot])), []


class Fold:
    """A read of a collection in a frame, over the members of a `Group`. `slot` is the slot that it defines; None for
    the members that a target of a statement selects."""

    def __init__(self, rule, b, group):
        self.rule, self.b, self.group, self.slot = rule, b, group, None
        self.asked = Asked(rule.cells, rule.asked, b) if rule.sided else rule.asked

    def drop(self):
        """Nothing reads by it any more."""
        self.slot = None
        if self.asked.__class__ is Asked:
            self.asked.drop(self.rule.cells)
        self.group.folds.pop(self, None)
        if not self.group.folds and self.group.origin[2] is not None:
            self.group.close()

    def reads(self, b):
        return (self.group.slot, *(self.asked.reads(b) if self.asked is not None else ()))

    # ---- the value

    def value(self, V, b):
        op, group = self.rule.op, self.group
        if op == 'at':
            return V[self.selected(V)[1].slot]
        if op == 'latest':
            best = group.newest(V)
            if best is None:
                raise NoValue('no occurrence yet')
            return V[best[1].slot]
        got = [group.row(V, member) for _, member in group.loose(V)]
        if op == 'sum':
            return math.fsum([*group.parts, *got])
        if op in ('count', 'any', 'all'):
            true = group.true + sum(got)
            return true if op == 'count' else true > 0 if op == 'any' else true == len(group.rows) + len(got)
        got = [*self.extreme(), *got]
        if not got:
            raise NoValue('an extreme of nothing')
        return (min if op == 'min' else max)(got)

    def extreme(self):
        """The extreme of the members in the index, or nothing."""
        order = self.group.order
        return [order[0 if self.rule.op == 'min' else -1][0]] if order else []

    def selected(self, V):
        """(number, member) with the greatest key at or below the key that the read asks, of equal keys the one
        created later; with no key, the newest."""
        asked, side, group = self.asked, self.rule.cells.tools.side, self.group
        if asked is None:
            best = group.newest(V)
        else:
            x, rows = asked.value(V, self.b), group.ordered(V)
            k = bisect_right(rows, x, key=first)
            while k < len(rows) and side(x, rows[k][0], 0.0) >= 0:
                k += 1
            best = None
            if k:
                low, high = group.equals(rows, k - 1)
                newest = max(number for _, number in rows[low : high + 1])
                best = newest, group.members[newest]
        if best is None:
            raise NoValue('no member at or below the key')
        return best

    # ---- a step

    def held(self, moves, banded=False):
        """How a step holds the read (`HeldFold`)."""
        group, race = self.group, False
        group.renew()
        for r in group.hot:
            for member in map(group.members.get, group.reading[r]):
                if any(r in test.reads(self.b, member.base) for test in member.tests):
                    raise NotCovered('a where that reads what moves between moments')
                race = race or member.key_slot == r
        if self.rule.op != 'at' or self.asked is None:
            return HeldFold(self)
        return HeldRace(self) if race else HeldTable(self)


class HeldFold(Choiceless):
    """A read of a collection while its values move: a sum is affine, an extreme has a jet, and a yes/no or a count
    changes only as its members do."""

    def level(self, V, b, S, c, j):
        """See `emit.Held.level`."""
        return self.fold.asked.value(V, b)

    def many(self, V, b, S, c):
        """See `emit.Held.many`."""
        op, fold = self.fold.rule.op, self.fold
        if op not in ('sum', 'min', 'max') or self.__class__ is not HeldFold:
            return self.value(V, b, S, c)
        parts = [V[i] for i in self.moved(V)]
        if op == 'sum':
            return sum([*parts, *fold.group.parts])
        return functools.reduce(np.minimum if op == 'min' else np.maximum, [*parts, *fold.extreme()])

    def __init__(self, fold):
        self.fold, self.slots, self.seen = fold, (), None

    def rests(self, j, k):
        """See `emit.Held.rests`: the key above one place is the key of the next."""
        return True

    def place(self, S, c, j):
        """See `emit.Held.place`."""
        return c, S[c]

    def moved(self, V):
        """The slots of the members that count, of those that a sum or an extreme must read each time. No test reads
        what moves, so they stay as long as the group does not change."""
        group = self.fold.group
        if self.seen != group.version:
            self.slots, self.seen = [member.slot for _, member in group.loose(V)], group.version
        return self.slots

    def value(self, V, b, S, c):
        op, fold = self.fold.rule.op, self.fold
        if op == 'sum':
            return math.fsum([*fold.group.parts, *map(V.__getitem__, self.moved(V))])
        if op in ('min', 'max'):
            got = [*fold.extreme(), *map(V.__getitem__, self.moved(V))]
            if got:
                return min(got) if op == 'min' else max(got)
        return fold.value(V, b)

    def outputs(self, sums, V, b, S, c, slots):
        """(the quantity of the value, what each choice compares): see `emit.Held.outputs`."""
        op, fold = self.fold.rule.op, self.fold
        if op in ('any', 'all'):
            return None, []
        if op in ('latest', 'at'):
            best = fold.group.newest(V)
            return self.read(sums, V, best[1].slot) if best else None, []
        mine = self.moved(V)
        if op == 'count':  # it holds while the sides under its members do
            return Quantity({}, float(fold.value(V, b))), []
        parts = [self.read(sums, V, slot) for slot in mine]
        if op == 'sum':
            return add([*parts, Quantity({}, math.fsum(fold.group.parts))]), []
        parts += [Quantity({}, float(v)) for v in fold.extreme()]
        if any(q is None for q in parts) or not parts:
            return None, []
        name = 'smaller' if op == 'min' else 'larger'

        def extreme(operation):
            return lambda ranges, _: [functools.reduce(operation, ranges)]

        node = Node(parts, (), extreme(jets.OPERATIONS[name]), extreme(quiet.OPERATIONS[name]))
        return Quantity({}, 0.0, (((node, 0), 1.0),)), []

    def read(self, sums, V, slot):
        """The quantity of a slot."""
        if self.fold.rule.cells.moving[slot]:
            return sums.found.get(slot)
        v = V[slot]
        return None if v is MISSING or isinstance(v, (str, bool)) else Quantity({}, float(v))


class HeldTable(HeldFold):
    """A keyed read whose keys hold: `S[c]` is the place, in the order of the keys, of the key in force: the last of
    those that are equal, of which the member created last is read. The key that the read asks stays at or above
    this key, and below the next."""

    count, tied = 2, True  # its two gaps; `tied`: an equal key counts as passed

    def start(self, V, b, S, c):
        rows = self.fold.group.ordered(V)
        k = bisect_right(rows, self.fold.asked.value(V, b), key=first) - 1
        S[c] = k if k < 0 else self.fold.group.equals(rows, k)[1]

    def around(self, rows, k):
        """The places of the key in force and of the next one, None for one that is not there."""
        here = self.fold.group.equals(rows, k)[0] if k >= 0 else None
        return here, k + 1 if k + 1 < len(rows) else None

    def value(self, V, b, S, c):
        if S[c] < 0:
            raise NoValue('no member at or below the key')
        return V[self.member(self.fold.group.ordered(V), S[c]).slot]

    def member(self, rows, k):
        """The member created last of those with the key at a place."""
        group = self.fold.group
        return group.members[max(number for _, number in rows[group.equals(rows, k)[0] : k + 1])]

    def gaps(self, V, b, S, c):
        rows = self.fold.group.ordered(V)
        x = self.fold.asked.value(V, b)
        return [None if k is None else x - rows[k][0] for k in self.around(rows, S[c])]

    def side_of(self, S, c):
        return 1, -1

    def turn(self, S, c, j, side):
        group = self.fold.group  # its keys hold, so all are in the index
        if j == 0:
            S[c] = group.equals(group.order, S[c])[0] - 1
        else:
            S[c] = group.equals(group.order, S[c] + 1)[1]

    def sides_at(self, place, seen):
        """See `emit.Held.sides_at`: the asked key rests on the key between two places."""
        group, places = self.fold.group, {value for _, value in seen}
        low = min(places)
        high = group.equals(group.order, low + 1)[1] if low + 1 < len(group.order) else None
        if places != {low, high}:
            raise NotCovered('a rest of a keyed read on more than two members')
        return 1, place, low, high

    widths = (0.0, 0.0)

    def outputs(self, sums, V, b, S, c, slots):
        fold, k = self.fold, S[c]
        rows = fold.group.ordered(V)
        asked = fold.asked
        reads = asked.reads(b)
        moves = tuple(fold.rule.cells.moving[r] for r in reads)
        held = asked.held(moves)
        x, _ = held.outputs(sums, V, b, S, c, [r for r, m in zip(reads, moves) if m])
        gaps = []
        for place in self.around(rows, k):
            if x is None or place is None:
                gaps.append((None,))
            else:
                key = Quantity({}, rows[place][0])
                gaps.append((add([x, key], [1.0, -1.0]), x, key))
        return self.read(sums, V, self.member(rows, k).slot) if k >= 0 else None, gaps


class HeldRace(HeldFold):
    """A keyed read whose keys move: `S[c]` is the number of the member in force, -1 for none. Another member takes
    over where its key is at or below the asked key and at or above the key in force; so the first gap is that of
    the asked key above the key in force, and the second is how far the best other member is from taking over."""

    count, tied = 2, True
    widths = (0.0, 0.0)

    def start(self, V, b, S, c):
        x, best = self.fold.asked.value(V, b), None
        for number, member in self.fold.group.kept(V):
            k = self.fold.group.key(V, member)
            if k <= x and (best is None or k >= best[0]):
                best = k, number
        S[c] = -1 if best is None else best[1]

    def value(self, V, b, S, c):
        if S[c] < 0:
            raise NoValue('no member at or below the key')
        return V[self.fold.group.members[S[c]].slot]

    def ahead(self, V, x, now):
        """(how far the best other member is past the member in force, its number)."""
        fold, best = self.fold, (None, -1)
        for number, member in fold.group.kept(V):
            if number != now:
                k = fold.group.key(V, member)
                gap = x - k if now < 0 else min(x - k, k - fold.group.key(V, fold.group.members[now]))
                if best[0] is None or gap > best[0]:
                    best = gap, number
        return best

    def gaps(self, V, b, S, c):
        x, now = self.fold.asked.value(V, b), S[c]
        return [
            None if now < 0 else x - self.fold.group.key(V, self.fold.group.members[now]),
            self.ahead(V, x, now)[0],
        ]

    def side_of(self, S, c):
        return 1, -1

    def rests(self, j, k):
        """See `emit.Held.rests`: the asked key can still leave the members between which the state rests."""
        return j == k

    def sides_at(self, place, seen):
        """See `emit.Held.sides_at`: two members take over from each other."""
        first, both = next((value for j, value in seen if j), None), {value for _, value in seen}
        if first is None or len(both) != 2 or len(self.fold.group.members) != 2:
            raise NotCovered('a rest of a keyed read on more than two members')
        return 1, place, first, next(value for value in both if value != first)

    def turn(self, S, c, j, side):
        V, now = self.fold.rule.cells.V, S[c]
        x = self.fold.asked.value(V, self.fold.b)
        if j:
            S[c] = self.ahead(V, x, now)[1]
            return
        under = [
            (k, n)
            for n, m in self.fold.group.kept(V)
            for k in [self.fold.group.key(V, m)]
            if n != now and k <= x
        ]
        S[c] = max(under)[1] if under else -1

    def outputs(self, sums, V, b, S, c, slots):
        fold, now, cells = self.fold, S[c], self.fold.rule.cells
        asked = fold.asked
        reads = asked.reads(b)
        moves = tuple(cells.moving[r] for r in reads)
        held = asked.held(moves)
        x, _ = held.outputs(sums, V, b, S, c, [r for r, m in zip(reads, moves) if m])

        def key(member):
            if member.key_slot is None:
                return Quantity({}, float(member.key))
            return self.read(sums, V, member.key_slot)

        mine = None if now < 0 else key(fold.group.members[now])
        parts = []
        for number, member in fold.group.kept(V):
            if number != now:
                k = key(member)
                parts.append(
                    (add([x, k], [1.0, -1.0]), None if mine is None else add([k, mine], [1.0, -1.0]))
                )
        found = [(None,), (None,)]
        if mine is not None:
            found[0] = add([x, mine], [1.0, -1.0]), x, mine
        if parts:

            def best(ranges, _):
                total = None
                for j in range(0, len(ranges), 2):
                    one = ranges[j] if ranges[j + 1] is None else jets.smaller(ranges[j], ranges[j + 1])
                    total = one if total is None else jets.larger(total, one)
                return [total]

            inputs = [q for pair in parts for q in pair]
            zero = Quantity({}, 0.0)
            found[1] = Quantity({}, 0.0, (((Node(inputs, (), best), 0), 1.0),)), zero, zero
        return None if now < 0 else self.read(sums, V, fold.group.members[now].slot), found


def own_scale(started, name):
    """The scale of a value. The settings of an endpoint that the model does not state have a rate per hour as their
    unit, which a model can have no name for. Such a value has no range, so nothing reads its scale."""
    try:
        return started.own_scale(name)
    except ExpressionError:
        return 1.0


def differs(a, b):
    """Whether a slot gets another value: another kind of value, or another number."""
    return a is not b and (a is MISSING or b is MISSING or a.__class__ is not b.__class__ or a != b)


# ---- the slots --------------------------------------------------------------------------------------------------


class Cells:
    """The slots of a run (see the module), over the plan of its program."""

    def __init__(self, run):
        self.run, self.plan, self.units = run, run.plan, run.plan.units
        self.tools = Comparisons(self.units.comparisons.factor)
        self.linked = []  # what the link made, in its order
        self.V, self.names, self.bounds, self.scales = [], [], [], []
        self.moving, self.stamp = [], []
        self.slot = {}  # {name: slot} of the values that are in no frame
        self.cell, self.readers = {}, {}  # {slot: (definition, frame, reads)}, {slot: {reader: count}}
        self.stale, self.epoch, self.now = set(), 0, 0.0
        self.home, self.users = {}, {}  # {stock or rate: its component}, {slot: the components that read it}
        self.rates = set()  # the slots of the rates of flows
        self.legs = {}  # {the slot of the rate of a leg: that of its flow}
        self.watching, self.look = {}, {}  # {slot: the condition there}, the conditions to read again
        self.dirty, self.touched = {}, {}  # slots with another value, and with another definition
        self.polled = {}  # out of date slots that a component reads and that hold between moments
        self.folds, self.members, self.meet = (
            {},
            {},
            {},
        )  # reads by source; occurrences; connections at an end
        self.old, self.written, self.defined = (
            {},
            {},
            {},
        )  # what the present stage changed (`moment.Run.commit`)
        self.groups = {}  # {(the number of a rule, its source, the frame or None): the members}
        self.indexes = {}  # {slot: the groups of which a member reads it}
        self.framed = set()  # the rules for which each frame has members of its own, by a test
        self.elapsed = {}  # {slot: the slot of the time of its last change}
        self.changed_at = {}  # {slot: the time of the last commit that changed it}
        self._formulas, self._nodes, self._projected, self._tests, self._plain = {}, {}, {}, {}, {}
        self._bands = {}
        self.frames = {}  # {the id of an occurrence: the id of the first of its kind}, whose names the plan has
        self.drawing = None
        self.tools.names['DRAW'] = self.draw
        self.add('t', 0.0)
        self.moving[0] = True

    # ---- slots and names

    def add(self, name, value, bounds=None, scale=1.0):
        """A new slot."""
        i = len(self.V)
        self.V.append(value)
        self.names.append(name)
        self.bounds.append(bounds or (-INF, INF))
        self.scales.append(scale)
        self.moving.append(False)
        self.stamp.append(-1)
        if name is not None and '#' not in name:
            self.slot[name] = i
        return i

    def enter(self, made):
        """Give a thing of the link its number."""
        made.number = len(self.linked)
        self.linked.append(made)

    def place(self, name, kind):
        """(whether the slot of a name is in the frame of a kind, its place there or its slot)."""
        if kind is not None and name in kind.at:
            return True, kind.at[name]
        if name not in self.slot:
            self.late(name)
        return False, self.slot[name]

    def slot_of(self, name, kind, b):
        inside, i = self.place(name, kind)
        return b + i if inside else i

    def late(self, name):
        """A name of the plan that came after the start: of an entity that an occurrence names."""
        plan = self.plan
        if '#' in name:
            raise NotCovered('a name of one occurrence outside of it')
        if self.run.telling:  # a resumed run finds it again (`state.py`)
            self.run.story.append(('late', len(self.V), name))
        if name in plan.values:
            self.slot[name] = i = self.add(name, MISSING, None, own_scale(self.run.started, name))
            self.declare(name)
            value = plan.values[name]
            if i not in self.cell and value.node is not None and value.kind != 'rate':
                self.V[i] = self.run.statements.value(value.node, None)(0)
        elif name in plan.distributions:
            self.slot[name] = self.add(name, plan.distributions[name])
        else:
            raise NotCovered(f'the name {name}')

    def widths(self, i):
        """(the width of the comparison of slot i with zero, the least size at which it counts as a rate of the steps).
        The first can be far larger: a formula with a steep factor has the band of its slope, which says how near two
        values are equal, and not how exact a rate is. The second is that of the size of its unit at most."""
        name = self.names[i]
        if name is None:
            return 0.0, 0.0  # a part of a definition: what reads it has the band
        if '#' in name:
            at = name.index('.', name.index('#'))
            name = self.frames[name[:at]] + name[at:]
        if name not in self._bands:
            comparisons, factor = self.units.comparisons, self.tools.factor
            try:
                floor = float(comparisons.floor(X.ref(name), X.const(0.0)))
                size = float(self.plan.comparison_quantity(name).unit)
            except Exception:  # a name with no unit of its own has no floor
                floor = size = 0.0
            self._bands[name] = factor * floor, factor * min(floor, size)
        return self._bands[name]

    def band(self, i):
        """The width of the comparison of slot i with zero."""
        return self.widths(i)[0]

    def least(self, i):
        """The least size at which slot i counts as a rate of the steps."""
        return self.widths(i)[1]

    def plain(self, name):
        """Whether a name holds a text or a yes/no, by its definition."""
        if name in self._plain:
            return self._plain[name]
        self._plain[name] = False  # a name that reads itself fails when it is read
        value, collection = self.plan.values.get(name), self.plan.collections.get(name)
        if collection is not None:
            found = collection.op in ('any', 'all')
            if collection.op == 'at' and collection.names:
                found = self.plain(collection.names[0])
        else:
            found = value is not None and (
                value.boolean or (value.node is not None and self._texts(value.node))
            )
        self._plain[name] = found
        return found

    def _texts(self, node):
        while isinstance(node, X.IfElse):
            node = node.body
        if isinstance(node, X.Const):
            return isinstance(node.value, (str, bool))
        return isinstance(node, X.Ref) and self.plain(node.name)

    # ---- definitions

    def formula(self, node, kind):
        """The definition of an expression in the frames of a kind, made once."""
        key = id(node), id(kind)
        if key not in self._formulas:
            self._formulas[key] = Formula(self, node, kind), node, kind
        return self._formulas[key][0]

    def _node(self, thing, make):
        """The expression of a part of the plan, made once, so that its formula is made once."""
        if id(thing) not in self._nodes:
            self._nodes[id(thing)] = thing, make()
        return self._nodes[id(thing)][1]

    def definition(self, name, kind):
        """What defines the value of a name (a definition, or a `Collection`, which gives a fold for each frame),
        or None for a value that is held."""
        value, c = self.plan.values.get(name), self.plan.collections.get(name)
        if c is not None:
            if c.source is None and c.op in ('min', 'max'):
                empty = X.const(HUGE if c.op == 'min' else -HUGE)
                return self.formula(self._node(c, lambda: c.formula(empty)), kind)
            if c.source is None and c.op != 'at' and (len(c.tests) < 8 or any(c.tests)):
                return self.formula(self._node(c, c.formula), kind)
            return self._rule(c, kind)
        if value is None:
            return None
        if value.kind == 'described':
            source, which = self.plan.described[name]
            return Described(self, source, which, kind)
        if value.kind == 'formula':
            return self.formula(self._node(value, value.read_node), kind)
        return None

    def _rule(self, collection, kind):
        key = id(collection), id(kind), 'rule'
        if key not in self._formulas:
            self._formulas[key] = Collection(self, collection, kind), collection, kind
        return self._formulas[key][0]

    def declare(self, name):
        """Give a name that is in no frame its definition of the program."""
        i = self.slot[name]
        if self.plan.values[name].kind == 'changed':
            source = self.slot_of(self.plan.changed[name], None, 0)
            self.elapsed[source] = i
            self.V[i] = self.changed_at.get(source, 0.0)
            return
        found = self.definition(name, None)
        if found is not None:
            self.define(i, found, 0)

    def define(self, i, definition, b):
        """Slot i has a definition in the frame b from now on; None: it holds the value that it has."""
        self.before(i)
        self._install(i, definition, b)

    def described(self, i):
        """Whether slot i is what a distribution says."""
        return i in self.cell and self.cell[i][0].__class__ is Described

    def _install(self, i, definition, b):
        old = self.cell.pop(i, None)
        if old is not None:
            for r in old[2]:
                self.unlink(r, i)
            if old[0].__class__ is Fold and old[0] is not definition:
                old[0].drop()
        if definition is not None:
            if definition.__class__ is Collection:
                definition = definition.fold(b)
            if definition.__class__ is Fold:
                definition.slot = i
            reads = definition.reads(b)
            for r in reads:
                self.link(r, i)
            self.cell[i] = definition, b, reads
        self.touched[i] = None
        self.mark(i)
        if definition is None:
            self.stale.discard(i)

    def link(self, r, i):
        readers = self.readers.setdefault(r, {})
        readers[i] = readers.get(i, 0) + 1

    def unlink(self, r, i):
        readers = self.readers[r]
        readers[i] -= 1
        if not readers[i]:
            del readers[i]

    def changed(self, i):
        """The members of the group at slot i changed."""
        self.touched[i] = None
        self.mark(i)

    def moves(self, i, moves):
        """Slot i moves between moments from now on, or no longer."""
        if self.moving[i] != moves:
            self.moving[i] = moves
            for group in list(self.indexes.get(i, ())):
                group.turn(i)

    def moved(self, i):
        """Whether a read of the definition of slot i moves."""
        definition, _, reads = self.cell[i]
        return (
            bool(definition.hot)
            if definition.__class__ is Group
            else any(map(self.moving.__getitem__, reads))
        )

    # ---- members

    def present(self, source):
        """The members of a source now: the occurrences of an event, or the connections of an endpoint."""
        if source[0] == 'occurrences':
            return self.members.get(source[1:], {}).values()
        return self.meet.get(source[1:], {}).values()

    def project(self, member, steps):
        """The slot of a value of a member."""
        key = member.point, steps
        if key not in self._projected:
            self._projected[key] = self.place(self.plan.project(member.point, steps), member.kind)
        inside, i = self._projected[key]
        return member.base + i if inside else i

    def member_test(self, keep, member, kind):
        """The test of a `where` for a member: None where it holds by what is fixed, False where it does not."""
        key = id(keep), member.point, id(kind)
        if key not in self._tests:
            node = self.plan.member_test(keep, member.point)
            if X.names(node):
                found = MemberTest(self, node, kind, member.kind)
            else:
                found = None if folded(node, {}, self.units) else False
            self._tests[key] = found, keep, kind
        return self._tests[key][0]

    def test_of(self, origin):
        """The test with an origin (`MemberTest.origin`), for a resumed run."""
        rule, depth, point, kind = origin
        rule = self.linked[rule]
        keep = rule.collection.keep
        for _ in range(depth):
            keep = keep.before
        member = SimpleNamespace(point=point, kind=None if kind is None else self.linked[kind])
        test = self.member_test(keep, member, rule.kind)
        test.origin = origin
        return test

    # ---- marks and pulls

    def before(self, i):
        """What reads slot i, or integrates it, comes to the present before the slot changes."""
        for component in list(self.users.get(i, ())):
            component.bring()

    def mark(self, i):
        """Slot i, if it has a definition, and all that reads it are out of date. The rate of a leg stays in force until
        the rates are shared again: a change of its request does not reach it, and one of its flow does."""
        waiting, stale, readers, legs = [i], self.stale, self.readers, self.legs
        indexes = self.indexes
        if i in self.cell and i not in stale:
            stale.add(i)
            if i in legs:
                self.unlegged(i)
            if i in self.users:
                self.before(i)
                self.polled[i] = None
        watch = self.watching.get(i)
        if watch is not None:
            self.look[watch] = None
        while waiting:
            r = waiting.pop()
            for group in indexes.get(r, ()):
                group.changed.update(group.reading[r])
                if group.slot in self.users:
                    self.polled[group.slot] = None
            for j in readers.get(r, ()):
                if j not in stale and legs.get(j, r) == r:
                    if j in self.users:
                        self.before(j)
                        self.polled[j] = None
                    stale.add(j)
                    if j in legs:
                        self.unlegged(j)
                    waiting.append(j)
                    watch = self.watching.get(j)
                    if watch is not None:
                        self.look[watch] = None

    def unlegged(self, i):
        """The rate of a leg is out of date: its component gives it a value again before the next change."""
        home = self.home.get(self.legs[i])
        if home is not None:
            home.legged_at = None

    def old_value(self, i):
        """Whether slot i is out of date."""
        if i in self.cell:
            return i in self.stale or (self.moving[i] and self.stamp[i] != self.epoch)
        return self.moving[i] and self.stamp[i] != self.epoch and i in self.home

    def pull(self, i):
        """Bring slot i up to date, with what it reads, and give its value."""
        V = self.V
        if not self.old_value(i):
            return V[i]
        stack = [i]
        while stack:
            j = stack[-1]
            if not self.old_value(j):
                stack.pop()
                continue
            found = self.cell.get(j)
            if found is None:
                self.home[j].level(j in self.rates)
                stack.pop()
                continue
            definition, b, reads = found
            if definition.__class__ is Group:
                reads = definition.asks()
            moving = any(map(self.moving.__getitem__, reads))
            more = (
                [r for r in reads if self.old_value(r)] if moving or not self.stale.isdisjoint(reads) else ()
            )
            if more:
                if len(stack) > 5 * len(V):
                    raise SimulationError(
                        f'{self.names[j]}: a formula that reads itself', kind='reads_itself'
                    )
                stack += more
                continue
            stack.pop()
            self.stale.discard(j)
            self.stamp[j] = self.epoch
            try:
                v = definition.value(V, b)
            except FAULTS:
                v = MISSING
            if differs(V[j], v):
                V[j] = v
                if j in self.users and not self.moving[j]:
                    self.dirty[j] = None
        return V[i]

    def write(self, i, v):
        """Slot i holds the value v from now on."""
        self.pull(i)
        self.before(i)
        old = self.V[i]
        self.old.setdefault(i, old)
        self.mark(i)
        self.V[i] = v
        self.dirty[i] = None
        self.written[i] = None

    def put(self, i, v):
        """Write a number within its range; past it by more than the band, the run stops."""
        low, high = self.bounds[i]
        self.write(i, self.within(i, v, low, high))

    def within(self, i, v, low, high):
        """A number, or the end of its range where it is past the end by the band at most."""
        if v.__class__ in (float, int) and not low <= v <= high:
            end = low if v < low else high
            if not abs(v - end) <= self.tools.factor * max(self.scales[i], abs(v), abs(end)):
                raise SimulationError(
                    f'{self.names[i]} = {v} is outside its range at {self.now}', kind='outside_range'
                )
            v = float(end)
        return v

    def draw(self, name, b):
        """The value of a draw that a stage makes (`moment.Run.draw`)."""
        return self.drawing(name, b)
