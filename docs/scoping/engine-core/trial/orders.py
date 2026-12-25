"""The order of ranks by keys that move (change 52): `Order` finds it at a decision of a component.

A `Ladder` (`rests.py`) holds the entries of keys that rank together, in blocks. A step keeps the blocks, and ends
where two of them meet. The members that meet, or that start equal, are a `Meeting`. It finds who goes first from how
the keys move (their **speed**; for a key that reads a rate of its own members, their value):

1. All are one rank and share in proportion. Where what a member gets does not move its key, or moves it the other
   way, the ranks follow the speeds, and equal speeds stay one rank.
2. Else the ranks drive the keys together. The members rest on their equal keys: each has the share that keeps them
   equal. A member that cannot carry its share falls behind, so it goes first; one that would need less than nothing
   goes last. At the end those that go first are not faster than the rest, and those that go last not slower.
"""

from __future__ import annotations

import itertools
import math

from napkin.core.union_find import UnionFind
from napkin.engine.failures import SimulationError

from . import NotCovered
from .allocate import Rank
from .emit import MISSING
from .guards import Guard, add, toward
from .jets import INF
from .rests import Block, Ladder, Slope, key_of, leaves, push

EQUAL = 1e-9  # the part of its size by which two speeds, or a share and what a member can carry, differ and are equal
UNSHARED = 'equal keys at an end of a declared solver, which its rates can move'
MET = 1e-6  # the same after a step that ended where a member left: its polynomials say the rates to `ROUGH`


def ladders(ordered, moving):
    """The ladders of the keyed items of which a key moves: items with a key in common are in one."""
    joined, entries = UnionFind(), {}
    for ends in ordered:
        for items in ends.values():
            for how, rows in items:
                if how == 'keyed' and any(isinstance(k, int) and moving[k] for k, _ in rows):
                    for k, _ in rows:
                        joined.join(rows[0][0], k)
                        entries[k] = None
    found = {}
    for k in entries:
        found.setdefault(joined.find(k), []).append(k)
    made = []
    for mine in found.values():
        ladder = Ladder(mine)
        ladder.blocks = [Block(mine)]
        made.append(ladder)
    return made


def give_tiers(c):
    """Give each end its tiers, by the keys that hold and by the order of those that move."""
    blocks = [block for ladder in c.ladders for block in ladder.blocks]
    before = {}
    for block in blocks:
        for number, rank in block.ranks:
            before[id(block), number, rank.js[0]] = rank.pinned
        block.ranks = []
    at = {}
    for number, ladder in enumerate(c.ladders):
        for block in ladder.blocks:
            at.update(dict.fromkeys(block.members, (number, block)))
    for number, (made, ends) in enumerate(zip(c.sets, c.ordered)):
        found = {}
        for end, items in ends.items():
            tiers = []
            for how, rows in items:
                if how == 'one':
                    tiers.append([] if rows is None else [rows])
                elif not any(k in at for k, _ in rows):
                    tiers += c.network.by_key(rows)
                else:
                    mine = {}
                    for k, j in rows:
                        mine.setdefault(id(at[k][1]), []).append((k, j))
                    for block in blocks:
                        some = mine.get(id(block))
                        if some is None:
                            continue
                        if len({k for k, _ in some}) == 1 or made.decides:
                            if block.shares is not None and len({k for k, _ in some}) > 1:
                                raise NotCovered(UNSHARED)
                            tiers.append([j for _, j in some])
                            continue
                        pinned = before.get((id(block), number, some[0][1]), {})
                        rank = Rank(
                            at[some[0][0]][0],
                            block,
                            end,
                            [k for k, _ in some],
                            [j for _, j in some],
                            pinned,
                        )
                        block.ranks.append((number, rank))
                        tiers.append(rank)
            if any(len(tier) for tier in tiers):
                found[end] = tiers
        if found != made.sharing.tiers:
            made.ranked()
        made.sharing.rank(found)
    c.ready = None


def order_guards(c):
    """The guards of the order of the keys that move: that of two ranks, and the equal keys of one rank. The arms say
    how long each member of a block that rests can carry its share."""
    guards, F, V = [], c.cells.tools.factor, c.cells.V
    for number, ladder in enumerate(c.ladders):
        keys = {m: key_of(c, m, c.found[0]) for m in ladder.entries}
        now = {m: q and Slope(q).value(V) for m, q in keys.items()}

        def compare(a, b, equal, keys=keys, now=now, number=number):
            q = None if keys[a] is None or keys[b] is None else add([keys[b], keys[a]], [1.0, -1.0])
            if q is None or q.holds:
                return
            gap, width = now[b] - now[a], max(1e-300, F * abs(now[a]), F * abs(now[b]))
            if equal:  # as near as the levels behind the keys are known
                weights = Slope(q).at(V)
                size = math.fsum(abs(weights.get(i, 0.0)) * v for i, v in zip(c.stocks, c.scale))
                away = max(width, F * size) + 2 * abs(gap)
                guards.append(Guard('order', (number, a, b), q, -away, away, root=None))
            else:
                guards.append(toward('order', (number, a, b), q, gap, 1, width))

        for one, following in itertools.pairwise(ladder.blocks):
            compare(one.members[0], following.members[0], False)
        for block in ladder.blocks:
            if block.shares is None:
                for m in block.members[1:]:
                    compare(block.members[0], m, True)
    return guards


class Meeting:
    """Members whose keys are equal, while their order is not found. `front` go first, `inside` share, `back` go
    last. `binding` gives the ends and corners at which the members get less than they can carry."""

    def __init__(self, members, phase='equal', binding=None):
        self.members, self.phase, self.binding, self.seen = list(members), phase, binding, set()
        self.front, self.inside, self.back, self.blocks, self.near = [], list(members), [], [], EQUAL
        self.block = Block(self.members)
        self.blocks = [self.block]

    def state(self):
        return self.phase, tuple(self.front), tuple(self.inside), tuple(self.back)


class Order:
    """The search of the order of all ladders of a component at one decision."""

    def __init__(self, component, met, going):
        self.c, self.parts, self.meetings = component, [list(x.blocks) for x in component.ladders], []
        self.entries = [m for ladder in component.ladders for m in ladder.entries]
        self.fresh = {n for n in range(len(self.parts)) if not going}
        for what, key in met if going else ():
            if what == 'share':
                continue
            number = key[0]
            if component.ladders[number].instant:
                self.fresh.add(number)
            elif what == 'order':
                self.merge(number, key[1:])
            else:
                self.left(number, *key[1:])
        if self.meetings:
            self.renew()

    # ---- the parts of a ladder

    def holder(self, number, member):
        return next(part for part in self.parts[number] if member in part.members)

    def meet(self, number, members, places, **more):
        """A meeting takes the place of some parts."""
        parts = self.parts[number]
        at = min(parts.index(part) for part in places)
        meeting = Meeting(members, **more)
        meeting.number = number
        self.meetings = [one for one in self.meetings if one not in places] + [meeting]
        self.parts[number] = [part for part in parts if part not in places]
        self.parts[number].insert(at, meeting)
        return meeting

    def merge(self, number, members):
        """The blocks of these members meet, with those between them."""
        parts = self.parts[number]
        at = [parts.index(self.holder(number, m)) for m in members]
        some = parts[min(at) : max(at) + 1]
        self.meet(number, [m for part in some for m in part.members], some)

    def left(self, number, member, side):
        """A member leaves the block in which it rests."""
        part = self.holder(number, member)
        if isinstance(part, Meeting):
            if part.phase == 'rest' and member in part.inside:
                self.move(part, member, side)
            return
        binding = {(n, rank.end): {k for k, v in rank.pinned.items() if v} for n, rank in part.ranks}
        meeting = self.meet(number, part.members, [part], phase='rest', binding=binding)
        meeting.near = MET
        self.move(meeting, member, side)

    def move(self, meeting, member, side):
        for some in (meeting.front, meeting.inside, meeting.back):
            if member in some:
                some.remove(member)
        getattr(meeting, side).append(member)
        self.spread(meeting)

    def spread(self, meeting, front=None, back=None):
        """The blocks of a meeting that rests."""
        inside = []
        if meeting.inside:
            shares = None
            if len(meeting.inside) > 1:
                shares = dict.fromkeys(meeting.inside, 1.0 / len(meeting.inside))
            inside = [Block(meeting.inside, shares)]
        front = [[m] for m in meeting.front] if front is None else front
        back = [[m] for m in meeting.back] if back is None else back
        meeting.blocks = [*map(Block, front), *inside, *map(Block, back)]

    def renew(self):
        """Give the component the blocks of the present parts."""
        c = self.c
        for ladder, parts in zip(c.ladders, self.parts):
            ladder.blocks = [
                block for part in parts for block in (part.blocks if isinstance(part, Meeting) else [part])
            ]
        give_tiers(c)
        for meeting in self.meetings:
            for block in meeting.blocks:
                if block.shares is not None:
                    for n, rank in block.ranks:
                        there = meeting.binding.get((n, rank.end), ())
                        rank.pinned = {k: k in there for k in range(len(c.corners))}

    # ---- the search

    def changed(self, d, gross):
        """Whether the order had to change, by the net and the gross rates of the present one."""
        c = self.c
        if not c.ladders:
            return False
        found = c.quantities(0)[0]
        self.slopes = [{m: Slope(key_of(c, m, found)) for m in ladder.entries} for ladder in c.ladders]
        self.d, self.gross = d, gross
        for number, ladder in enumerate(c.ladders):
            self.reads(ladder, self.slopes[number])
            if number in self.fresh or not self.sorted(number):
                self.fresh.discard(number)
                self.sort(number)
                self.renew()
                return True
            for part in self.parts[number]:
                if not isinstance(part, Meeting) and part.shares is not None and self.broken(part):
                    self.meet(number, part.members, [part])
                    self.renew()
                    return True
        for meeting in self.meetings:
            if meeting.phase != 'found' and self.step(meeting):
                if meeting.state() in meeting.seen:
                    raise SimulationError(
                        f'the order of the equal keys of {self.names(meeting)} at {c.cells.V[0]} has no answer that '
                        'holds',
                        kind='sliding_undetermined',
                    )
                meeting.seen.add(meeting.state())
                self.renew()
                return True
        return False

    def names(self, meeting):
        names = self.c.cells.names
        return ', '.join(names[m] or 'a key' if isinstance(m, int) else str(m[0]) for m in meeting.members)

    def reads(self, ladder, slopes):
        """Whether the keys of a ladder read the rates of its own members, which its order sets at once."""
        c, own = self.c, set()
        for made, ends in zip(c.sets, c.ordered):
            for items in ends.values():
                for how, rows in items:
                    if how == 'keyed' and rows and rows[0][0] in ladder.entries:
                        own.update(made.outputs[made.sharing.owner[j]] for _, j in rows)
        rates = {i for s in slopes.values() for i in leaves(s.quantity) if i in c.output_place}
        ladder.instant = bool(rates)
        if rates - own:
            raise NotCovered('a priority by a key that reads the rate of a flow that it does not rank')
        if rates and any(i not in c.output_place for s in slopes.values() for i in leaves(s.quantity)):
            raise NotCovered('a priority by a key that reads a rate and a level')

    def value(self, number, m):
        v = self.slopes[number][m].value(self.c.cells.V)
        if v is MISSING or v != v:
            raise SimulationError(
                f'a key of a priority has no value at {self.c.cells.V[0]}', kind='evaluation'
            )
        return v

    def sorted(self, number):
        """Whether the keys are in the order of the blocks, as near as steps keep them."""
        F = self.c.cells.tools.factor
        high = None
        for part in self.parts[number]:
            if isinstance(part, Meeting):
                values = [self.value(number, m) for m in part.members]
            else:
                values = [self.value(number, m) for m in part.members]
            near = 1000 * F * max(abs(v) for v in values)
            if self.c.ladders[number].instant and isinstance(part, Meeting):
                return True
            if max(values) - min(values) > near or (high is not None and min(values) < high - near):
                return False
            high = max(values)
        return True

    def sort(self, number):
        """The blocks by the values of the keys: those that are equal within their band meet."""
        c, side_of = self.c, self.c.cells.tools.side
        self.meetings = [one for one in self.meetings if one.number != number]
        entries = c.ladders[number].entries
        if c.ladders[number].instant:
            groups = [list(entries)]
        else:
            groups, last = [], None
            for v, k in sorted(((self.value(number, m), n) for n, m in enumerate(entries))):
                if last is None or side_of(v, last, 0.0) > 0:
                    groups.append([])
                    last = v
                groups[-1].append(entries[k])
        self.parts[number] = [Block(group) for group in groups]
        for block in list(self.parts[number]):
            if len(block.members) > 1:
                self.meet(number, block.members, [block])

    def broken(self, block):
        """Whether a member of a block that rests is past what it can carry, or an end starts to limit the block."""
        over, under = self.misfits(block, MET)
        return bool(over or under) or any(
            k not in rank.pinned or (rank.binds.get(k) and not rank.pinned[k])
            for _, rank in block.ranks
            for k in range(len(self.c.corners))
        )

    def misfits(self, block, near):
        """({member: how much more its share gives it than it carries}, {member: how far below zero its share is})."""
        c, over, under = self.c, {}, {}
        for n, rank in block.ranks:
            made = c.sets[n]
            mix = c.ready.mixes.get(made)
            corners = mix.corners if mix is not None else [0]
            for (rates, _), corner in zip(c.ready.cached.get(made, ()), corners):
                given = rank.given(corner)
                if given is None:
                    continue
                most = rank.most[corner]
                size = sum(map(abs, given.values()))
                for entry, j in zip(rank.entries, rank.js):
                    if j not in given:
                        continue
                    more = given[j] - min(most[j], abs(rates[j]) if given[j] > 0 else INF)
                    if more > near * size:
                        over[entry] = over.get(entry, 0.0) + more
                    elif given[j] < -near * size:
                        under[entry] = under.get(entry, 0.0) - given[j]
        return over, under

    def speed(self, number, m):
        """(the speed of a key, its size)."""
        c, slope = self.c, self.slopes[number][m]
        if c.ladders[number].instant:
            v = slope.value(c.cells.V)
            return v, abs(v)
        v = size = 0.0
        for i, w in slope.at(c.cells.V).items():
            if i == 0:
                v, size = v + w, size + abs(w)
            else:
                k = c.place[i]
                if not c.still[k]:
                    v += w * self.d[k]
                size += abs(w) * self.gross[k]
        return v, size

    def answers(self, meeting):
        """{member: 1, 0 or -1}: whether its key moves up with what it gets, does not move with it, or moves down. The
        meeting notes where its members get less than they can carry."""
        c, found = self.c, {}
        slopes = self.slopes[meeting.number]
        pushes, meeting.binding = {m: ({}, {}) for m in meeting.members}, {}
        starts = {}
        first = 0
        for n, made in enumerate(c.sets):
            starts[n], first = first, first + len(made.requests)
        for n, rank in meeting.block.ranks:
            if rank.raised:
                raise NotCovered('equal moving keys at an end that asks for more than its flows')
            made = c.sets[n]
            if any(made.raises(c.cells.V, end) for end, _, js in made.wants if {*js} & {*rank.js}):
                raise NotCovered('equal moving keys of stocks that ask for more than their flows')
            for corner, there in rank.binds.items():
                if there <= 0:
                    continue
                meeting.binding.setdefault((n, rank.end), set()).add(corner)
                c.show(corner)
                for entry, j in zip(rank.entries, rank.js):
                    if rank.most[corner][j] > 0:
                        push(c, c.sets[n], starts[n], j, 1.0, *pushes[entry])
        c.show(0)
        self.unmoved(meeting, slopes)
        for m, (rates, values) in pushes.items():
            up = size = 0.0
            nets = c.net_of(rates)
            for i, w in slopes[m].at(c.cells.V).items():
                more = values.get(i, 0.0) if i in c.output_place else 0.0
                if i in c.place and not c.still[c.place[i]]:
                    more = nets.get(c.place[i], 0.0)
                up, size = up + w * more, size + abs(w * more)
            found[m] = 0 if abs(up) <= 1e-12 * size else 1 if up > 0 else -1
        return found

    def unmoved(self, meeting, slopes):
        """A declared solver divides no share that would hold equal keys. So where they meet at an end of one, they must
        not follow from what it gives, or from what reads that; their speeds then say the order."""
        c, members = self.c, set(meeting.members)
        for made, ends in zip(c.sets, c.ordered):
            meet = set()
            for items in ends.values():
                for how, rows in items:
                    mine = members & {k for k, _ in rows} if how == 'keyed' and made.decides else ()
                    meet.update(mine if len(mine) > 1 else ())
            if not meet:
                continue
            given = {*made.outputs, *(c.stocks[s] for s in made.stocks)}
            for part in c.parts[c.parts.index(made) + 1 :]:
                if part not in c.sets:
                    if not given.isdisjoint(part.moves):
                        given.add(part.slot)
                elif not given.isdisjoint((*part.settings(), *part.more())):
                    given.update(part.outputs, (c.stocks[s] for s in part.stocks))
            if any(given & set(slopes[m].at(c.cells.V)) for m in meet):
                raise NotCovered(UNSHARED)

    def step(self, meeting):
        """One step of the search of a meeting: whether its blocks changed."""
        number = meeting.number
        speeds = {m: self.speed(number, m) for m in meeting.members}
        scale = max(size for _, size in speeds.values())

        def groups(members, near=EQUAL):
            """The members by their speeds, those of one speed together."""
            found, last = [], None
            for m in sorted(members, key=lambda m: speeds[m][0]):
                if last is None or speeds[m][0] - last > near * scale:
                    found.append([])
                    last = speeds[m][0]
                found[-1].append(m)
            return found

        if meeting.phase == 'equal':
            ways = self.answers(meeting)
            if any(way > 0 for way in ways.values()) and not any(way < 0 for way in ways.values()):
                meeting.phase = 'rest'
                meeting.inside = [m for m in meeting.members if ways[m] > 0]
                meeting.back = [m for m in meeting.members if not ways[m]]
                self.spread(meeting)
                return True
            found = groups(meeting.members)
            meeting.phase = 'found' if len(found) == 1 else 'order'
            meeting.blocks = [Block(group) for group in found]
            return len(found) > 1
        if meeting.phase == 'order':
            last = None
            for block in meeting.blocks:
                mine = [speeds[m][0] for m in block.members]
                if (last is not None and min(mine) < last - EQUAL * scale) or max(mine) - min(
                    mine
                ) > EQUAL * scale:
                    meeting.blocks = [Block(group) for group in groups(meeting.members)]
                    meeting.front = [tuple(block.members) for block in meeting.blocks]
                    return True
                last = max(mine)
            meeting.phase = 'found'
            return False
        block = next((b for b in meeting.blocks if b.shares is not None), None)
        if block is not None:
            over, under = self.misfits(block, EQUAL)
            if over or under:
                some, side = (over, 'front') if sum(over.values()) >= sum(under.values()) else (under, 'back')
                for m in some:
                    self.move(meeting, m, side)
                return True
        if meeting.inside:
            middle = [speeds[m][0] for m in meeting.inside]
            low, high = min(middle), max(middle)
        else:
            low, high = -INF, INF
            if meeting.front and meeting.back:
                high = low = max(speeds[m][0] for m in meeting.front)
        near = meeting.near * scale
        wrong = [(speeds[m][0] - low, m) for m in meeting.front if speeds[m][0] > low + near]
        wrong += [(high - speeds[m][0], m) for m in meeting.back if speeds[m][0] < high - near]
        if wrong and (meeting.inside or (meeting.front and meeting.back)):
            self.move(meeting, max(wrong, key=lambda row: row[0])[1], 'inside')
            return True
        self.spread_found(meeting, groups(meeting.front, meeting.near), groups(meeting.back, meeting.near))
        meeting.phase = 'found'
        return True

    def spread_found(self, meeting, front, back):
        """The blocks of a meeting whose members have their places: the shares stay as they are."""
        inside = [b for b in meeting.blocks if b.members and b.members[0] in meeting.inside]
        meeting.blocks = [*map(Block, front), *inside, *map(Block, back)]

    def relieved(self):
        """No shares hold the equal keys: where another end holds a member back from its share, the member leaves."""
        for number, parts in enumerate(self.parts):  # one that was equal up to now meets again
            for part in parts:
                if not isinstance(part, Meeting) and part.shares is not None:
                    self.meet(number, part.members, [part])
                    self.renew()
                    return True
        for meeting in self.meetings:
            block = next((b for b in meeting.blocks if b.shares is not None), None)
            if meeting.phase != 'rest' or block is None:
                continue
            over, _ = self.misfits(block, EQUAL)
            if over:
                self.move(meeting, max(over, key=over.get), 'front')
                if meeting.state() in meeting.seen:
                    return False
                meeting.seen.add(meeting.state())
                self.renew()
                return True
        return False
