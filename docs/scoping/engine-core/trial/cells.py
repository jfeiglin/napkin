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
from bisect import bisect_right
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


class Linked:
    """What the link of a program or of a kind of occurrence makes, once and in one order. The state of a run
    refers to it by its number (`Cells.linked`)."""

    number = None


# ---- definitions ------------------------------------------------------------------------------------------------


class Formula(Linked):
    """An expression as a definition, for every frame that uses it. `at` gives, for each name that it reads,
    whether its slot is in the frame, and its place."""

    def __init__(self, cells, node, kind):
        cells.enter(self)
        self.cells, self.node, self.made = cells, node, {}
        names = [n for n in sorted(X.names(node)) if n not in cells.plan.draws]
        self.at = {n: cells.place(n, kind) for n in names}
        inside = any(own for own, _ in self.at.values())
        self.fixed = None if inside else tuple(i for _, i in self.at.values())
        text = Writer(cells.units, cells.tools, self.name).write(node).text
        self.function = cells.tools.compiled(f'f=lambda V,b: {text}', 'f', DRAW=cells.draw)

    def name(self, n):
        if n not in self.at:
            return f'DRAW({n!r},b)'
        inside, i = self.at[n]
        return f'V[b+{i}]' if inside else f'V[{i}]'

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
            found = self.made[key] = Held(writer, self.node, self.cells.tools)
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
    of its key or its natural key, and the slots that it reads."""

    __slots__ = ('base', 'key', 'key_slot', 'reads', 'slot', 'tests')

    def __init__(self, slot, tests, base, key_slot, key, reads):
        self.slot, self.tests, self.base, self.key_slot, self.key = slot, tests, base, key_slot, key
        self.reads = tuple(r for r in (slot, key_slot, *reads) if r is not None)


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
        self.places = {}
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
        self.function = cells.tools.compiled(f'f=lambda V,b,m: {text}', 'f')

    def name(self, n):
        frame, i = self.places[n]
        return f'V[{frame}+{i}]' if frame else f'V[{i}]'

    def value(self, V, b, m):
        return self.function(V, b, m)

    def reads(self, b, m):
        return [i + {'b': b, 'm': m, '': 0}[frame] for frame, i in self.places.values()]


class Group:
    """The members of a collection at the moment: a definition of its own slot, whose value is a number that grows
    with each change. So the reads that share members (`Fold`) read one slot; a member that joins is linked once, and
    a read in a new frame does not enter the members again.

    `reading` counts the slots that the members read. The members that no longer change are not in it: their part of
    an answer is in `past`, or, where a key can still select them, in `ordered`, by their key."""

    def __init__(self, rule, b, key):
        self.rule, self.b, self.origin, self.source = rule, b, key, key[1]
        self.members, self.count = {}, 0  # {number: member}, in order of creation
        self.live, self.reading = {}, {}  # the numbers of the members that can change; {slot: its reads}
        self.past = []  # of the members that no longer change: the parts of their sum, or their one answer
        self.ordered, self.sorted = (
            ([], []),
            None,
        )  # keys and numbers: of the members that stay; of all that count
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
            self.join(Member(absolute(name), tests, b, absolute(key_slot), key, reads))

    def close(self):
        """No read needs the members of this frame any more."""
        cells = self.rule.cells
        cells.define(self.slot, None, self.b)
        del cells.groups[self.origin]
        cells.folds.get(self.source, {}).pop(self, None)
        self.members, self.live, self.reading, self.ordered, self.sorted = {}, {}, {}, ([], []), None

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
        started = one.base + one.kind.started if self.source[0] == 'occurrences' else None
        slot = started if c.op == 'latest' else cells.project(one, c.steps) if c.steps else None
        key = cells.project(one, (c.by,)) if c.by else started
        number = self.join(Member(slot, tuple(reversed(tests)), one.base, key, one.number, reads))
        if one.folds is None:  # an occurrence that is over
            self.retire(number, one)
        else:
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
        self.live[number], self.sorted = None, None
        self.count += 1
        for r in member.reads:
            if r not in self.reading:
                cells.link(r, self.slot)
            self.reading[r] = self.reading.get(r, 0) + 1
        cells.changed(self.slot)
        return number

    def leave(self, number):
        member = self.members.get(number)
        if member is not None:
            self.rule.cells.before(self.slot)
            self.settle(number, member)
            del self.members[number]
            self.sorted = None
            self.rule.cells.changed(self.slot)

    def settle(self, number, member):
        """The group does not read the slots of a member any more."""
        del self.live[number]
        for r in member.reads:
            self.reading[r] -= 1
            if not self.reading[r]:
                del self.reading[r]
                self.rule.cells.unlink(r, self.slot)

    def retire(self, number, one):
        """The occurrence of a member is finished, so its values hold for ever. The member goes where a test that
        reads only them fails. Where the member reads nothing else, its part of the answer is kept in its place, or
        its key in the order of the keys. So a read costs little for the occurrences that are over."""
        member, V, op = self.members.get(number), self.rule.cells.V, self.rule.op
        if member is None:
            return
        frame = range(one.base, one.base + len(one.kind.at))
        own = [test for test in member.tests if all(r in frame for r in test.reads(self.b, member.base))]
        try:
            stays = all(test.value(V, self.b, member.base) for test in own)
            if stays:
                if len(own) < len(member.tests) or any(r not in frame for r in member.reads):
                    return
                if op in ('at', 'latest'):
                    if op == 'at' and self.rule.asked is not None:
                        row = float(self.key(V, member)), number
                        keys, numbers = self.ordered
                        at = bisect_right(keys, row[0])
                        while at and keys[at - 1] == row[0] and numbers[at - 1] > number:
                            at -= 1
                        keys.insert(at, row[0])
                        numbers.insert(at, number)
                    self.settle(number, member)
                    self.sorted = None
                    return
                if member.slot is not None and V[member.slot] is MISSING:
                    return
                self.keep(op, None if member.slot is None else V[member.slot])
        except FAULTS:
            return
        self.settle(number, member)
        del self.members[number]
        self.sorted = None

    def keep(self, op, v):
        """Take the value of a member into the answer of the past."""
        past = self.past
        if op == 'count':
            past[:] = [(past[0] if past else 0) + (1 if v is None or v else 0)]
        elif op in ('any', 'all'):
            past[:] = [(any if op == 'any' else all)([*past, bool(v)])]
        elif op in ('min', 'max'):
            past[:] = [(min if op == 'min' else max)([*past, v])]
        else:  # the parts of an exact sum, none of which overlaps another
            x, parts = float(v), []
            for y in past:
                big, small = (x, y) if abs(x) >= abs(y) else (y, x)
                x = big + small
                rest = small - (x - big)
                if rest:
                    parts.append(rest)
            past[:] = [*parts, x]

    def kept(self, V, newest=False):
        """The members that the tests keep: (number, member), in the order of their creation or from the newest."""
        b, live = self.b, self.live
        for number, member in reversed(self.members.items()) if newest else self.members.items():
            if number in live:
                for test in member.tests:
                    if not (
                        test.value(V, b, member.base) if test.__class__ is MemberTest else test.value(V, b)
                    ):
                        break
                else:
                    yield number, member
            else:
                yield number, member

    def key(self, V, member):
        return member.key if member.key_slot is None else V[member.key_slot]

    def order(self, V):
        """(the keys that hold, the numbers of their members), sorted; of equal keys the later one is last."""
        if self.sorted is None:
            members = self.members
            if any(members[number].tests for number in self.live):
                rows = [(number, member) for number, member in self.kept(V) if number in self.live]
            else:
                rows = [(number, members[number]) for number in self.live]
            rows = [(float(m.key if m.key_slot is None else V[m.key_slot]), number) for number, m in rows]
            if self.ordered[0]:
                rows += zip(*self.ordered)  # the sort takes a part that is in order as it is
            rows.sort()
            self.sorted = [k for k, _ in rows], [number for _, number in rows]
        return self.sorted

    # ---- as a definition

    def reads(self, b):
        return self.reading

    def value(self, V, b):
        """Another number for each change of what the members read."""
        self.sorted = None
        return V[self.slot] + 1

    def held(self, moves, banded=False):
        return HeldGroup()


class HeldGroup:
    """The members of a collection of which a value moves: each read looks at the members itself (`HeldFold`)."""

    count, text, tied = 0, None, False

    def meets(self, j):
        return False

    def loose(self, V, b, S, c, j):
        return 0.0

    def many(self, V, b, S, c):
        return 0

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


class Fold:
    """A read of a collection in a frame, over the members of a `Group`. `slot` is the slot that it defines; None for
    the members that a target of a statement selects."""

    def __init__(self, rule, b, group):
        self.rule, self.b, self.group, self.slot = rule, b, group, None

    def drop(self):
        """Nothing reads by it any more."""
        self.slot = None
        self.group.folds.pop(self, None)
        if not self.group.folds and self.group.origin[2] is not None:
            self.group.close()

    def reads(self, b):
        asked = self.rule.asked
        return (self.group.slot, *(asked.reads(b) if asked is not None else ()))

    # ---- the value

    def value(self, V, b):
        op, group = self.rule.op, self.group
        if op == 'at':
            return V[self.selected(V)[1].slot]
        if op == 'latest':
            for _, member in group.kept(V, True):
                return V[member.slot]
            raise NoValue('no occurrence yet')
        past, got = group.past, [None if m.slot is None else V[m.slot] for _, m in group.kept(V)]
        if op == 'count':
            return (past[0] if past else 0) + sum(1 for v in got if v is None or v)
        got = [*past, *got]
        if op == 'sum':
            return math.fsum(got)
        if op in ('any', 'all'):
            return (any if op == 'any' else all)([bool(v) for v in got])
        if not got:
            raise NoValue('an extreme of nothing')
        return (min if op == 'min' else max)(got)

    def selected(self, V):
        """(number, member) with the greatest key at or below the key that the read asks, of equal keys the one
        created later; with no key, the newest."""
        asked, side, group = self.rule.asked, self.rule.cells.tools.side, self.group
        if asked is None:
            best = next(group.kept(V, True), None)
        else:
            x, (keys, numbers) = asked.value(V, self.b), group.order(V)
            k = bisect_right(keys, x)
            while k < len(keys) and side(x, keys[k], 0.0) >= 0:
                k += 1
            while k > 1 and side(keys[k - 2], keys[k - 1], 0.0) == 0 and numbers[k - 2] > numbers[k - 1]:
                k -= 1
            best = (numbers[k - 1], group.members[numbers[k - 1]]) if k else None
        if best is None:
            raise NoValue('no member at or below the key')
        return best

    # ---- a step

    def held(self, moves, banded=False):
        """How a step holds the read (`HeldFold`)."""
        moving, group = self.rule.cells.moving, self.group
        live = [group.members[number] for number in group.live]
        for member in live:
            projected = {member.slot, member.key_slot}
            if any(moving[r] for r in member.reads if r not in projected):
                raise NotCovered('a where that reads what moves between moments')
        if self.rule.op != 'at':
            return HeldFold(self)
        if self.rule.asked is None:
            return HeldFold(self)
        if any(m.key_slot is not None and moving[m.key_slot] for m in live):
            return HeldRace(self)
        return HeldTable(self)


class HeldFold:
    """A read of a collection while its values move: a sum is affine, an extreme has a jet, and a yes/no or a count
    changes only as its members do."""

    count, text, tied = 0, None, False

    def meets(self, j):
        """See `emit.Held.meets`."""
        return False

    def loose(self, V, b, S, c, j):
        """See `emit.Held.loose`."""
        return 0.0

    def level(self, V, b, S, c, j):
        """See `emit.Held.level`."""
        return self.fold.rule.asked.value(V, b)

    def many(self, V, b, S, c):
        """See `emit.Held.many`."""
        op, fold = self.fold.rule.op, self.fold
        if op not in ('sum', 'min', 'max') or self.__class__ is not HeldFold:
            return self.value(V, b, S, c)
        parts = [*(V[member.slot] for _, member in fold.group.kept(V)), *fold.group.past]
        if op == 'sum':
            return sum(parts)
        return functools.reduce(np.minimum if op == 'min' else np.maximum, parts)

    def __init__(self, fold):
        self.fold = fold

    def start(self, V, b, S, c):
        """The choices that hold at a state, where the state alone decides them."""

    def rests(self, j, k):
        """See `emit.Held.rests`: the key above one place is the key of the next."""
        return True

    def place(self, S, c, j):
        """See `emit.Held.place`."""
        return c, S[c]

    def value(self, V, b, S, c):
        return self.fold.value(V, b)

    def gaps(self, V, b, S, c):
        return []

    def side_of(self, S, c):
        return ()

    def outputs(self, sums, V, b, S, c, slots):
        """(the quantity of the value, what each choice compares): see `emit.Held.outputs`."""
        op, fold = self.fold.rule.op, self.fold
        mine = [member.slot for _, member in fold.group.kept(V)]
        if op in ('any', 'all'):
            return None, []
        if op == 'count':
            if any(slot is not None and fold.rule.cells.moving[slot] for slot in mine):
                raise NotCovered('a count of yes/no values that move')
            return Quantity({}, float(fold.value(V, b))), []
        if op in ('latest', 'at'):
            return self.read(sums, V, mine[-1]) if mine else None, []
        parts = [self.read(sums, V, slot) for slot in mine]
        if op == 'sum':
            return add([*parts, Quantity({}, math.fsum(fold.group.past))]), []
        parts += [Quantity({}, float(v)) for v in fold.group.past]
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
    """A keyed read whose keys hold: `S[c]` is the place, in the order of the keys, of the member in force. The key
    that the read asks stays at or above its key, and below the next."""

    count, tied = 2, True  # its two gaps; `tied`: an equal key counts as passed

    def start(self, V, b, S, c):
        group = self.fold.group
        if group.rule.cells.moving[group.slot]:  # else a change gives the group another value
            group.sorted = None
        x = self.fold.rule.asked.value(V, b)
        S[c] = bisect_right(self.fold.group.order(V)[0], x) - 1

    def value(self, V, b, S, c):
        if S[c] < 0:
            raise NoValue('no member at or below the key')
        return V[self.fold.group.members[self.fold.group.order(V)[1][S[c]]].slot]

    def gaps(self, V, b, S, c):
        keys, k = self.fold.group.order(V)[0], S[c]
        x = self.fold.rule.asked.value(V, b)
        return [x - keys[k] if k >= 0 else None, x - keys[k + 1] if k + 1 < len(keys) else None]

    def side_of(self, S, c):
        return 1, -1

    def turn(self, S, c, j, side):
        S[c] += -1 if j == 0 else 1

    def sides_at(self, place, seen):
        """See `emit.Held.sides_at`: the asked key rests on the key between two places."""
        low = min(value for _, value in seen)
        if {value for _, value in seen} != {low, low + 1}:
            raise NotCovered('a rest of a keyed read on more than two members')
        return 1, place, low, low + 1

    widths = (0.0, 0.0)

    def outputs(self, sums, V, b, S, c, slots):
        fold, k = self.fold, S[c]
        keys, numbers = fold.group.order(V)
        asked = fold.rule.asked
        reads = asked.reads(b)
        moves = tuple(fold.rule.cells.moving[r] for r in reads)
        held = asked.held(moves)
        if held.count:
            raise NotCovered('a key with a switch')
        x, _ = held.outputs(sums, V, b, S, c, [r for r, m in zip(reads, moves) if m])
        gaps = []
        for place in (k, k + 1):
            if x is None or not 0 <= place < len(keys):
                gaps.append((None,))
            else:
                key = Quantity({}, keys[place])
                gaps.append((add([x, key], [1.0, -1.0]), x, key))
        return self.read(sums, V, fold.group.members[numbers[k]].slot) if k >= 0 else None, gaps


class HeldRace(HeldFold):
    """A keyed read whose keys move: `S[c]` is the number of the member in force, -1 for none. Another member takes
    over where its key is at or below the asked key and at or above the key in force; so the first gap is that of
    the asked key above the key in force, and the second is how far the best other member is from taking over."""

    count, tied = 2, True
    widths = (0.0, 0.0)

    def start(self, V, b, S, c):
        x, best = self.fold.rule.asked.value(V, b), None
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
        x, now = self.fold.rule.asked.value(V, b), S[c]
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
        x = self.fold.rule.asked.value(V, self.fold.b)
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
        asked = fold.rule.asked
        reads = asked.reads(b)
        moves = tuple(cells.moving[r] for r in reads)
        held = asked.held(moves)
        if held.count:
            raise NotCovered('a key with a switch')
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
        self.framed = set()  # the rules for which each frame has members of its own, by a test
        self.elapsed = {}  # {slot: the slot of the time of its last change}
        self.changed_at = {}  # {slot: the time of the last commit that changed it}
        self._formulas, self._nodes, self._projected, self._tests, self._plain = {}, {}, {}, {}, {}
        self._bands = {}
        self.frames = {}  # {the id of an occurrence: the id of the first of its kind}, whose names the plan has
        self.drawing = None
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

    def band(self, i):
        """The width of the comparison of slot i with zero."""
        name = self.names[i]
        if name is None:
            return 0.0  # a part of a definition: what reads it has the band
        if '#' in name:
            at = name.index('.', name.index('#'))
            name = self.frames[name[:at]] + name[at:]
        if name not in self._bands:
            try:
                floor = float(self.units.comparisons.floor(X.ref(name), X.const(0.0)))
            except Exception:  # a name with no unit of its own has no floor
                floor = 0.0
            self._bands[name] = self.tools.factor * floor
        return self._bands[name]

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
        if i in self.cell and i not in stale:
            stale.add(i)
            if i in self.users:
                self.before(i)
                self.polled[i] = None
        watch = self.watching.get(i)
        if watch is not None:
            self.look[watch] = None
        while waiting:
            r = waiting.pop()
            for j in readers.get(r, ()):
                if j not in stale and legs.get(j, r) == r:
                    if j in self.users:
                        self.before(j)
                        self.polled[j] = None
                    stale.add(j)
                    waiting.append(j)
                    watch = self.watching.get(j)
                    if watch is not None:
                        self.look[watch] = None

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
