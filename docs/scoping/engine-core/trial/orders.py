"""The order of ranks by keys that move (change 52): `Order` finds it at a decision of a component.

A `Ladder` (`rests.py`) holds the entries of keys that rank together, in blocks. A step keeps the blocks, and ends
where two of them meet. The members that meet, or that start equal, are a `Meeting`. It finds who goes first from how
the keys move (their **speed**; for a key that reads a rate of its own members, their value):

1. All are one rank and share in proportion. Where the keys stay equal so, by themselves or because the state rests on
   other surfaces, this is the answer. But a switch whose surface is that of two equal keys is no rest while the side
   of its equality holds with the shares of rule 2 (`Order.stands`). Where what a member gets does not move its key, or
   moves it the other way, the ranks follow the speeds, and equal speeds stay one rank.
2. Else the ranks drive the keys together. The members rest on their equal keys: each has the share that keeps them
   equal, by the search that finds the shares of the other surfaces (`rests.Rests.solve`). A member that cannot carry
   its share falls behind, so it goes first; one that would need less than nothing goes last. So a meeting has tiers,
   each with shares of its own, and at the end no tier is faster than the next. Members whose keys the other surfaces
   keep equal whatever the shares are have one share together, which they divide in proportion (`Order.group`).
"""

from __future__ import annotations

import itertools
import math

import numpy as np

from napkin.core.union_find import UnionFind
from napkin.engine.failures import SimulationError

from . import NotCovered
from .allocate import Rank
from .emit import MISSING
from .guards import Guard, add, toward
from .rests import Block, Ladder, Slope, key_of, leaves, parallel, push

EQUAL = 1e-9  # the part of its size by which two speeds, or a share and what a member can carry, differ and are equal
UNSHARED = 'equal keys at an end of a declared solver, which its rates can move'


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
    for block in blocks:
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
                        entries = [block.lead[k] for k, _ in some]
                        rank = Rank(at[some[0][0]][0], block, end, entries, [j for _, j in some])
                        block.ranks.append((number, rank))
                        tiers.append(rank)
            if any(len(tier) for tier in tiers):
                found[end] = tiers
        if found != made.sharing.tiers:
            made.ranked()
        made.sharing.rank(found)
    c.ready = None


def known(c, one, other, values):
    """How near two keys (their slopes and values) are known: as the numbers, and as the levels behind them."""
    a, b = one.at(c.cells.V), other.at(c.cells.V)
    size = math.fsum(abs(a.get(i, 0.0) - b.get(i, 0.0)) * v for i, v in zip(c.stocks, c.scale))
    return max(1e-300, c.cells.tools.factor * max(size, *map(abs, values)))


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
                away = known(c, Slope(keys[a]), Slope(keys[b]), (now[a], now[b])) + 2 * abs(gap)
                guards.append(Guard('order', (number, a, b), q, -away, away, root=None))
            else:
                guards.append(toward('order', (number, a, b), q, gap, 1, width))

        for one, following in itertools.pairwise(ladder.blocks):
            compare(one.members[0], following.members[0], False)
        for block in ladder.blocks:
            for m in block.members:
                first = block.members[0] if block.shares is None else block.lead[m]
                if m != first:
                    compare(first, m, True)
    return guards


class Meeting:
    """Members whose keys are equal, while their order is not found: `tiers` of them, the first first. The members of a
    tier share so that their keys stay equal while the `phase` is 'rest'."""

    def __init__(self, members, phase='equal'):
        self.members, self.phase, self.seen = list(members), phase, set()
        self.block = Block(self.members)
        self.blocks, self.tiers = [self.block], [self.members]
        self.lead = {}  # the members that share in proportion, as other surfaces keep their keys equal (`Block`)

    def state(self):
        return self.phase, tuple(map(tuple, self.tiers)), tuple(self.lead.items())

    def spread(self, tiers):
        """Take these tiers, each with its block."""
        self.tiers = tiers
        self.blocks = [
            Block(tier, self.phase == 'rest', {m: self.lead[m] for m in tier if m in self.lead})
            for tier in tiers
        ]


class Order:
    """The search of the order of all ladders of a component at one decision."""

    def __init__(self, component, met, going):
        self.c, self.parts, self.meetings = component, [list(x.blocks) for x in component.ladders], []
        self.entries = [m for ladder in component.ladders for m in ladder.entries]
        self.fresh = {n for n in range(len(self.parts)) if not going}
        self.stood = {}  # {the key of a rest that was left for the tie on its surface: the meeting, until it rests again}
        for what, key in met if going else ():
            if what == 'share':
                continue
            number = key[0]
            if component.ladders[number].instant:
                self.fresh.add(number)
            elif what == 'order':
                self.merge(number, key[1:])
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

    def renew(self):
        """Give the component the blocks of the present parts."""
        c = self.c
        for ladder, parts in zip(c.ladders, self.parts):
            ladder.blocks = [
                block for part in parts for block in (part.blocks if isinstance(part, Meeting) else [part])
            ]
        give_tiers(c)

    # ---- the search

    def ranked(self):
        """Whether the blocks had to be sorted by the values of their keys: at a start, before any motion counts."""
        c = self.c
        found = c.quantities(0)[0]
        self.slopes = [{m: Slope(key_of(c, m, found)) for m in ladder.entries} for ladder in c.ladders]
        for number, ladder in enumerate(c.ladders):
            self.reads(ladder, self.slopes[number])
            if number in self.fresh or not self.sorted(number):
                self.fresh.discard(number)
                self.sort(number)
                self.renew()
                return True
        return False

    def changed(self, d, gross):
        """Whether the order had to change, by the net and the gross rates of the present one."""
        c = self.c
        if not c.ladders:
            return False
        self.d, self.gross = d, gross
        if self.ranked():
            return True
        if self.returned():
            return True
        for number in range(len(c.ladders)):
            for part in self.parts[number]:
                if not isinstance(part, Meeting) and part.shares is not None and self.parted(part):
                    meeting = self.meet(number, part.members, [part], phase='rest')
                    meeting.spread(meeting.tiers)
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
        if any(self.together(number) for number in range(len(c.ladders))):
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
        slopes, last = self.slopes[number], None
        for part in self.parts[number]:
            if self.c.ladders[number].instant and isinstance(part, Meeting):
                return True
            row = sorted(((self.value(number, m), n) for n, m in enumerate(part.members)))
            (low, a), (high, b) = ((v, part.members[n]) for v, n in (row[0], row[-1]))
            pairs = [((low, a), (high, b))] + ([((low, a), last)] if last else [])
            for (v, m), (w, k) in pairs:
                if w - v > 1000 * known(self.c, slopes[m], slopes[k], (v, w)):
                    return False
            last = high, b
        return True

    def together(self, number):
        """Whether two parts have equal keys that stay equal, as on other surfaces that the component has come to since:
        then they are one meeting from now on."""
        slopes = self.slopes[number]
        for one, other in itertools.pairwise(self.parts[number]):
            a, b = (x.tiers if isinstance(x, Meeting) else [x.members] for x in (one, other))
            a, b = a[-1][-1], b[0][0]
            values = self.value(number, a), self.value(number, b)
            if values[1] - values[0] <= known(self.c, slopes[a], slopes[b], values):
                (u, size), (v, more) = self.speed(number, a), self.speed(number, b)
                if abs(u - v) <= EQUAL * max(size, more):
                    self.meet(number, [*one.members, *other.members], [one, other])
                    return True
        return False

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

    def parted(self, block):
        """{a member of a block that rests: the side on which it leaves the block}."""
        ready = self.c.ready
        some = ((ready.unknowns[n], side) for n, side, _ in ready.parted)
        return {member: side for (_, _, mine, member), side in some if mine is block}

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
        """{member: 1, 0 or -1}: whether its key moves up with what it gets, does not move with it, or moves down."""
        c, found = self.c, {}
        slopes = self.slopes[meeting.number]
        pushes = {m: ({}, {}) for m in meeting.members}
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
                c.show(corner)
                for entry, j in zip(rank.entries, rank.js):
                    if rank.most[corner][j] > 0:
                        push(c, c.sets[n], starts[n], j, 1.0, *pushes[entry])
        c.show(0)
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
            self.unmoved(meeting, self.slopes[number])
            found = groups(meeting.members)
            if len(found) == 1:  # the keys stay equal by themselves, or by other surfaces
                if self.stands(meeting):
                    return True
                meeting.phase = 'found'
                return False
            ways = self.answers(meeting)
            rest = any(way > 0 for way in ways.values()) and not any(way < 0 for way in ways.values())
            meeting.phase = 'rest' if rest else 'order'
            meeting.spread([meeting.members] if rest else found)
            return True
        near = EQUAL * scale
        ends = [(min(some), max(some)) for some in ([speeds[m][0] for m in tier] for tier in meeting.tiers)]
        if meeting.phase == 'order':
            if any(high - low > near for low, high in ends) or any(
                one[1] > other[0] + near for one, other in itertools.pairwise(ends)
            ):
                meeting.spread(groups(meeting.members))
                return True
            meeting.phase = 'found'
            return False
        if self.split(meeting, speeds):
            return True
        if any(high - low > near for low, high in ends):  # in proportion the keys are not equal
            raise SimulationError(
                f'the equal keys of {self.names(meeting)} at {self.c.cells.V[0]} rest on other surfaces, and more than one '
                'set of shares holds them',
                kind='sliding_undetermined',
            )
        tiers = []
        for n, tier in enumerate(meeting.tiers):  # where the first are faster, they come together
            if n and ends[n - 1][1] > ends[n][0] + near:
                tiers[-1] = [*tiers[-1], *tier]
            else:
                tiers.append(tier)
        if len(tiers) < len(meeting.tiers):
            meeting.spread(tiers)
            return True
        meeting.phase, blocks = 'found', []
        for block, (low, _) in zip(meeting.blocks, ends):  # those of one speed share in proportion
            if blocks and block.shares is blocks[-1][0].shares is None and low <= blocks[-1][1] + near:
                blocks[-1] = Block(blocks[-1][0].members + block.members), low
            else:
                blocks.append((block, low))
        joined, meeting.blocks = len(blocks) < len(meeting.blocks), [block for block, _ in blocks]
        return joined

    def split(self, meeting, speeds):
        """Whether members leave the tiers that share: those that go first and last, each by its speed."""
        tiers = []
        for tier, block in zip(meeting.tiers, meeting.blocks):
            sides = self.parted(block) if block.shares is not None else {}
            for side in ('front', None, 'back'):
                some = [m for m in tier if sides.get(block.lead[m]) == side]
                tiers += [some] if some and side is None else [[m] for m in sorted(some, key=speeds.get)]
        if len(tiers) == len(meeting.tiers):
            return False
        meeting.spread(tiers)
        return True

    def stands(self, meeting):
        """A switch whose surface is that on which two of the keys are equal has a side that holds, that of its equality,
        where the shares of the keys hold them there. So it is no rest (change 38) before this is tried."""
        c, V = self.c, self.c.cells.V
        slopes = [self.slopes[meeting.number][m].at(V) for m in meeting.members]
        for rest in c.rests:
            if rest.what == 'bound' or rest.key in self.stood:
                continue
            (row,), _, _ = c.gradients([rest.choices[0][:2]])
            some = [slope for slope in slopes if row and not row.keys().isdisjoint(slope)]
            if any(
                parallel(row, {i: one.get(i, 0.0) - other.get(i, 0.0) for i in {**one, **other}})
                for one, other in itertools.combinations(some, 2)
            ):
                self.stood[rest.key] = meeting
                c.leave([(rest, 'lower')])
                for item, j, *_ in rest.choices:
                    c.turn(item, j, 0, 0)
                self.again(meeting, 'rest')
                return True
        return False

    def group(self, meeting):
        """The members of a tier whose keys the other surfaces keep equal, whatever the shares are, share in proportion:
        the motion of the difference of two such keys follows from the motions of those surfaces. Whether there were
        any that did not so far."""
        c, V, rows, before = self.c, self.c.cells.V, [], len(meeting.lead)
        for rest, slope in zip(c.rests, c.ready.slopes):
            rows.append({c.stocks[rest.stock]: 1.0} if slope is None else slope.at(V))
        leaves = {i: n for n, i in enumerate([0, *c.stocks])}

        def vector(weights):
            found = np.zeros(len(leaves))
            for i, w in weights.items():
                if i in leaves and not (i and c.H[c.place[i]]):
                    found[leaves[i]] = w
            return found

        held = np.array([vector(row) for row in rows]).reshape(-1, len(leaves)).T
        for block in meeting.blocks:
            keys, first = {m: vector(self.slopes[meeting.number][m].at(V)) for m in block.members}, []
            for m in block.members if block.shares is not None else ():
                for one in first:
                    way = keys[m] - keys[one]
                    left = way - held @ np.linalg.lstsq(held, way)[0] if held.size else way
                    if np.abs(left).max() <= EQUAL * max(np.abs(keys[m]).max(), np.abs(keys[one]).max()):
                        meeting.lead[m] = one
                        break
                else:
                    first.append(m)
        if len(meeting.lead) == before:
            return False
        meeting.spread(meeting.tiers)
        self.renew()
        return True

    def returned(self):
        """Whether a rest came back that was left so: its side did not hold, and the keys share in proportion."""
        for rest in self.c.rests:
            meeting = self.stood.get(rest.key)
            if meeting in self.meetings:
                self.stood[rest.key] = None
                self.again(meeting, 'equal')
                return True
        return False

    def again(self, meeting, phase):
        """Look for the places of the members of a meeting from the start."""
        meeting.phase = phase
        meeting.seen.clear()
        meeting.lead.clear()
        meeting.spread([meeting.members])
        if phase == 'equal':
            meeting.blocks = [meeting.block]
        self.renew()

    def relieved(self):
        """No shares hold the equal keys, or not only one set of them. A block that was equal up to now meets again. Where
        the keys stay equal whatever the shares are, by other surfaces, the members share in proportion."""
        ready = self.c.ready
        if self.returned():
            return True
        for number, parts in enumerate(self.parts):
            for part in parts:
                if isinstance(part, Meeting):
                    if self.split(part, ready.speeds):
                        self.renew()
                        return True
                    shared = ready.loose and any(block.shares is not None for block in part.blocks)
                    if shared and (self.stands(part) or self.group(part)):
                        return True
                elif part.shares is not None:
                    self.meet(number, part.members, [part])
                    self.renew()
                    return True
        return False
