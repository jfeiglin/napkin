"""The mode just after a time: which stocks are held, on which side each choice is, and on what the state rests.

`decide` reads the levels at a time and finds the mode that agrees with its own rates and with the motion that these
give. What comes round again is a **rest** (`rests.py`): each side of a surface leads back to it, so the state stays
on it.

**When a level is on its bound.** There is one rule, in four parts:

1. *At its root.* A level in motion, strictly inside its bound, is on it only where it reaches it (change 47). The band
   of a comparison is for numbers that stand still, and a level that comes within it is still under way.
   Tests: `test_a_level_in_motion_is_not_on_the_bound_that_it_comes_near`.
2. *At its place.* A level that a step brought to a bound, that a switch puts there, that a moment writes within the
   band, or that is past a bound, is exactly on it from there on. Else the rounding of a step would make it leave a
   bound that nothing moves it off, or stay beside one for ever.
   Tests: `test_a_switch_puts_a_level_on_its_bound`, `test_a_level_exactly_on_its_bound_is_held`.
3. *By its net rate.* On its bound a stock is held where its rates with the bound held do not move it off, and free
   where they do. Where the free rates move it back on, the state rests on the bound, with a share as at a switch. A
   switch that is the bound itself has one side, as no level is past a bound: that of the levels within.
   Tests: `test_a_held_level_leaves_where_its_rates_move_it_off`, `test_a_switch_puts_a_level_on_its_bound`.
4. *By what asks.* A stock on its bound that nothing asks anything of is free, unless something asks just after. A
   level that starts to rise later in the step then needs no contact of its own, and one from which something starts
   to draw has nothing to give at once. This is a supposition that saves a contact, and it changes no rate: where the
   rule has no answer with the stock free, the stock is held.
   Tests: `test_an_empty_stock_that_nothing_asks_needs_no_contact`,
   `test_an_empty_stock_that_something_starts_to_ask_is_held`.

The tests are in `tests/trial/test_bounds.py`."""

from __future__ import annotations

import numpy as np

from napkin.engine.failures import SimulationError

from . import NotCovered
from .emit import FAULTS, MISSING
from .guards import ULP
from .holds import OFF
from .orders import Order
from .rests import Rest, Slope, alike, together

AHEAD = 1e-5  # h: how far the motion at a tie is read
ROUND = 1e-13  # the part of its size that a number can be off by its rounding
TURNS = 400  # of the choices at one time


class Settling:
    """The part of a component that finds its mode just after a time (see the module)."""

    def on_bound(self, k, v):
        """The bounds of stock k at which the level v is, within the band."""
        a, b = self.near_bounds[k]
        return (v <= a) | (v >= b) << 1

    def decide(self, t, y, going):
        """The mode just after t from the levels y, and the levels and net rates there. `going`: the component was
        in motion up to t, and no moment wrote its levels."""
        y, was = list(y), list(self.H)
        rests, met, self.met = self.rests, self.met, ()
        if self.rests and not going:
            self.rested([])
        for what, key in met:
            if what == 'share':
                self.leave([(rests[key[0]], key[1])])
        order = Order(self, met, going)
        for k, level in self.edges.items():  # a level that comes to a switch is on it
            y[k] = level
        near = [self.on_bound(k, v) for k, v in enumerate(y)]
        for k, (h, low, high) in enumerate(zip(near, self.low, self.high)):
            if h and (k in self.landed or not low <= y[k] <= high):
                y[k] = low if h & 1 else high
        # A motion that goes on meets a bound at its root, not at its band (change 47).
        passing = {
            k for k, h in enumerate(near) if going and h and not was[k] and self.low[k] < y[k] < self.high[k]
        }
        if not self.rests:
            self.choose(t, y)
        while True:
            self.hold_bounds([0 if k in passing else h for k, h in enumerate(near)])
            d = self.settle(t, y, near, passing, going, order)
            still = (
                set()
            )  # those that do not go on, and those that are at the bound within the rounding of the time
            for k in passing:
                bound, way = (self.low[k], d[k]) if near[k] & 1 else (self.high[k], -d[k])
                least = self.cells.tools.factor * max(self.scale[k], abs(bound))
                if way >= -least or abs(y[k] - bound) <= -way * ULP * (1 + t):
                    y[k] = bound if way < -least else y[k]
                    still.add(k)
            if not still:
                break
            passing -= still
        self.landed, self.turned, self.edges = (), (), {}
        for number, _, _, items in self.views():
            self.show(number)
            here = {item.slot for item in items} if number else ()
            for i, width in self.signed:
                if number and i not in here:
                    continue
                v = self.cells.V[i]
                if v is MISSING:
                    raise SimulationError(f'{self.cells.names[i]} has no value at {t}', kind='evaluation')
                if v < -width and not (going and v >= -width - self.rounding(t, y, i, number)):
                    raise SimulationError(
                        f'{self.cells.names[i]} = {v} is below zero at {t}', kind='bad_setting'
                    )
        self.show(0)
        for rest in self.rests:
            if rest.key not in [one.key for one in rests]:
                self.cells.run.entry('rest', self.surface(rest), '', (('alpha', rest.share),), t)
        return y, [0.0 if h else v for h, v in zip(self.still, d)]

    def rounding(self, t, y, i, number):
        """How far a setting can be off by the rounding of the time and of the levels that a step found: at the root of
        a switch it is this far past zero, on the one side or the other."""
        value, off = self.cells.V[i], 0.0
        for k in (None, *range(len(y))):
            near = [v + (n == k) * ROUND * abs(v) for n, v in enumerate(y)]
            self.evaluate(t if k is not None else t + ROUND * abs(t), near, instant=True)
            self.show(number)
            if self.cells.V[i] is not MISSING:
                off += abs(self.cells.V[i] - value)
        self.evaluate(t, y, instant=True)
        self.show(number)
        return off

    def hold_bounds(self, H):
        """Hold these bounds; one on which the component rests stays so."""
        mine = {rest.stock: rest.held for rest in self.rests if rest.what == 'bound'}
        self.hold_at({k: mine.get(k, h) for k, h in enumerate(H)})

    def hold_at(self, changes):
        """Hold or free some stocks ({its place: its bounds}) at each corner."""
        bounds = {rest.stock for rest in self.rests if rest.what == 'bound'}
        changes = {k: h for k, h in changes.items() if self.H[k] != h}
        for k, h in changes.items():
            self.H[k] = h
            for _, H in self.corners:
                if k not in bounds:
                    H[k] = h
            self.still[k] = bool(h)
        if changes and self.rests:
            self.ready = None

    @property
    def S(self):
        """The sides at the first corner: those of each choice that no rest changes."""
        return self.corners[0][0]

    def rested(self, rests):
        """Rest on these surfaces from now on, and on no other."""
        for rest in rests:
            if rest.what == 'bound':
                self.H[rest.stock] = rest.held
        self.rests, self.corners, self.ready = rests, [(self.S, list(self.H))], None
        for made in self.sets:
            for rank in made.sharing.ranks:
                rank.clear()
        self.still = [bool(h) for h in self.H]

    def leave(self, gone):
        """The component leaves some surfaces, each on its side 'lower' or 'upper', with the sides of that corner."""
        places = [(p, a if side == 'lower' else b) for rest, side in gone for _, _, p, a, b in rest.choices]
        self.S[:] = next((S for S, _ in self.corners if all(S[p] == v for p, v in places)), self.S)
        for place, side in places:
            self.S[place] = side
        for rest, side in gone:
            if rest.what == 'bound':
                self.H[rest.stock] = rest.held if side == 'lower' else 0
        self.rested([one for one in self.rests if all(one is not rest for rest, _ in gone)])

    def turn(self, item, j, side, number):
        """A choice is on another side from now on: at one corner where the rests change it, else at each."""
        varied = self.rests and self.ready is not None and item.slot in self.ready.varied
        for n, (S, _) in enumerate(self.corners):
            if n == number or not varied:
                self.show(n if varied else 0)
                item.held.turn(S, item.c, j, side)
        self.show(0)
        if self.ready is not None:
            self.ready.slopes = None

    def choose(self, t, y):
        """The choices that the state decides alone: the member that each keyed read is on."""
        reads = [item for item in self.choosing if item.held.tied]
        for item in reads:
            self.S[item.c] = -1
        for _ in reads:
            self.evaluate(t, y, instant=True)
            before = [self.S[item.c] for item in reads]
            for item in reads:
                try:
                    item.held.start(self.cells.V, item.b, self.S, item.c)
                except FAULTS:
                    self.S[item.c] = -1
            if before == [self.S[item.c] for item in reads]:
                break

    def settle(self, t, y, near, passing, going, order):
        """Turn the held bounds and sides, the rests and the order of the ranks until each agrees with its state and
        with the motion there; the net rates. Where choices that turn together come round again, they turn one after
        the other (`alone`), which finds sides that hold, if a turn of one leads there. Only what comes round again
        then is a rest."""
        calm, crossed, tried, history, idled = (
            set(),
            {key[0] for key in self.turned},
            {None: self.stands()},
            [],
            set(),
        )
        fallen = set()  # the keyed reads that got back the member whose key is equal
        self.came = []  # all that turned here
        on = {
            (item.slot, j) for rest in self.rests for item, j, *_ in rest.choices
        }  # where the last step rested
        alone, most = False, TURNS + 20 * (len(order.entries) + len(self.choosing) + len(self.stocks))
        for _ in range(most):
            self.unproved = None
            x = self.evaluate(t, y, instant=True)
            if self.again:  # another end can limit its flows at a corner
                self.again, self.ready = False, None
                continue
            if self.unproved:
                raise NotCovered(self.unproved)
            if x is None and self.refusal is not None:
                asleep = {k: near[k] for k in idled if near[k] and not self.H[k]}
                if asleep:  # only supposed free, and the rule has no answer then: they are held, as they were
                    self.hold_at(asleep)
                    continue
            if x is None and self.ready is not None and self.ready.failed:
                if order.relieved():
                    tried.clear()
                    continue
                if self.resolved():
                    continue
                if not self.rests:
                    raise NotCovered('equal moving keys that no shares keep equal')
                raise SimulationError(
                    f'the state rests on {self.resting()} at {t}, and {self.ready.failed}: change the model so '
                    'that the switches rest one at a time',
                    kind='sliding_undetermined',
                )
            if x is not None and order.fresh and order.ranked():
                continue
            gone = self.off_surface()
            if gone is not None:
                self.leave([gone])
                continue
            if x is not None:
                gone = self.past()
                if gone:
                    if not self.strayed(calm):
                        self.leave(gone)
                    continue
                d, gross = self.net(x)
                turned = self.freed(near, passing, d, gross, idled, alone)
                if turned:
                    key = self.mode(), 'bounds'
                    mine = [('bound', k) for k in turned]
                    if key in [row[0] for row in history]:
                        if not alone:
                            alone, history = True, []
                            continue
                        self.rest(t, history, key, mine, tried, near, calm)
                    history.append((key, mine))
                    self.came += mine
                    continue
            wrong, ties = [], []
            for gap, side, width, tied, item, j, n in self.gaps():
                if gap is None or (item.slot, j, n) in calm:
                    continue
                band = 2 * width + 1e-300
                if tied and item.slot in crossed:  # the key that the step has just met, by its rounding
                    band = ROUND * abs(item.held.fold.rule.asked.value(self.cells.V, item.b))
                sign = 0 if abs(gap) <= band else 1 if gap > 0 else -1
                if sign:
                    if sign != side:
                        wrong.append((item, j, sign, n))
                elif not going or gap * side <= 0 or (item.slot, j, n) in self.turned or (item.slot, j) in on:
                    ties.append((gap, side, width, tied, item, j, n))
            if not wrong and x is None:  # a formula can have no value on the one side of a tie, as at `x > 0`
                wrong = [(item, j, 0, n) for _, side, _, tied, item, j, n in ties if side and not tied]
                calm.update((item.slot, j, n) for item, j, _, n in wrong)
                wrong += [  # an equal key counts as passed, where the motion has not said that it falls below
                    (item, j, 1, n)
                    for _, side, _, tied, item, j, n in ties
                    if tied and side < 0 and (item.slot, n) not in fallen
                ]
                fallen.update((item.slot, n) for item, _, side, n in wrong if side)
            if not wrong and x is None:
                raise self.refusal or SimulationError(f'a rate has no value at {t}', kind='evaluation')
            if not wrong and ties:
                wrong = self.led(t, y, d, ties)
            if not wrong:
                if order.changed(d, gross):
                    history, alone = [], False  # other rates: what came before says nothing of them
                    tried.clear()
                    continue
                drawn = self.drawn(t, y, near, passing, d, gross)
                if drawn:
                    self.hold_at({k: near[k] for k in drawn})
                    continue
                leaning = self.leaning(t, y, calm)
                if leaning:
                    self.rest_on(t, (), leaning, tried)
                    continue
                if self.ready is not None:
                    self.ready.keep()
                return d
            if alone and len(wrong) > 1:  # one switch, wherever it stands
                rows, levels, _ = self.gradients([(item, j) for item, j, _, _ in wrong])
                wrong = [
                    one
                    for one, row, level in zip(wrong, rows, levels)
                    if one is wrong[0] or (row and rows[0] and alike(row, rows[0], level, levels[0]))
                ]
            key = self.mode(), tuple((item.slot, j, side, n) for item, j, side, n in wrong)
            mine = [
                ('side', item, j, n, item.held.place(self.corners[n][0], item.c, j))
                for item, j, _, n in wrong
            ]
            if key in [row[0] for row in history]:
                if not alone and len(history) + len(wrong) > 1:
                    alone, history = True, []
                    continue
                if self.rest(t, history, key, mine, tried, near, calm):
                    continue
                calm.update(
                    (item.slot, j, n) for item, j, _, n in wrong
                )  # each side gives the same value here
                wrong = [(item, j, 0, n) for item, j, _, n in wrong]
            history.append((key, mine))
            self.came += mine
            turned = {item.slot for item, _, _, _ in wrong if item.held.tied}
            for rest in list(self.rests):
                if turned.intersection(item.slot for item, *_ in rest.choices):
                    self.leave([(rest, 'lower')])  # a keyed read that leaves its members leaves its rest
            for item, j, side, n in wrong:
                self.turn(item, j, side, n if n < len(self.corners) else 0)
        raise SimulationError(f'the switches at {t} do not settle', kind='chattering')

    def strayed(self, calm):
        """Turn the choices that a rest changes and that are on the wrong side at a corner; whether there was one. Shares
        say nothing before the sides at each corner are those of its state."""
        varied, wrong = self.ready.varied, []
        for gap, side, width, _, item, j, n in self.gaps():
            if gap is None or item.slot not in varied or (item.slot, j, n) in calm:
                continue
            if gap * side < 0 and abs(gap) > 2 * width + 1e-300:
                wrong.append((item, j, 1 if gap > 0 else -1, n))
        for one in wrong:
            self.turn(*one)
        return bool(wrong)

    def freed(self, near, passing, d, gross, idled, alone):
        """Free each held stock that its net rate moves off its bound, and hold each that it moves on; the stocks that
        changed. A stock on its bound is free too while nothing asks anything of it: a level that starts to rise
        because what feeds it does, later in the step, needs no contact of its own; but each only once (`idled`), as the
        others can move a level that is free. One whose level a rest holds on the bound has its rates from the rest."""
        H, changed = self.H, {}
        mine = {rest.stock for rest in self.rests if rest.what == 'bound'}
        for k, h in enumerate(near):
            if not h or k in passing or k in mine:
                continue
            off = d[k] > OFF * gross[k] if h == 1 else d[k] < -OFF * gross[k] if h == 2 else False
            on = (h & 1 and d[k] < -OFF * gross[k]) or (h & 2 and d[k] > OFF * gross[k])
            idle = gross[k] == 0 and k not in idled and all(self.cells.V[i] == 0 for i in self.asks[k])
            if H[k] and (off or idle):
                changed[k] = 0
                if idle:
                    idled.add(k)
            elif not H[k] and on:
                changed[k] = h
            if changed and alone:
                break
        self.hold_at(changed)
        return changed

    def drawn(self, t, y, near, passing, d, gross):
        """The free stocks on their bounds of which nothing asks anything at t, and something does just after, more than
        comes to them. They are held from t on: a level that falls through its band can give one leg of a flow so
        little that the other legs carry far too much. What asks can itself start from nothing. So the state ahead is
        found again from the rates that it has, until this wakes no other stock. Where the rule has no answer there with
        these stocks free, they are held too."""

        def idle(k):
            return gross[k] == 0 and all(self.cells.V[i] == 0 for i in self.asks[k])

        asleep = {k for k, h in enumerate(near) if h and not self.H[k] and k not in passing and idle(k)}
        found, before = [], None
        while asleep and asleep != before and not found:
            ahead = [v if h else v + r * AHEAD for v, r, h in zip(y, d, self.still)]
            x = self.evaluate(t + AHEAD, ahead, instant=True)
            if x is None:
                before, found = asleep, sorted(asleep) if self.refusal is not None else []
                break
            before, (d, gross) = asleep, self.net(x)
            asleep = {k for k in before if idle(k)}
            found = [
                k
                for k in sorted(before - asleep)
                if (near[k] & 1 and d[k] < -OFF * gross[k]) or (near[k] & 2 and d[k] > OFF * gross[k])
            ]
        if before is not None:
            self.evaluate(t, y, instant=True)
        return found

    # ---- the rests

    def mode(self):
        """What the component holds now, to see that it comes back."""
        return tuple(rest.key for rest in self.rests), tuple((tuple(S), tuple(H)) for S, H in self.corners)

    def resting(self):
        """The names of the surfaces on which the component rests."""
        found = [
            f'{"a bound" if rest.what == "bound" else "a switch"} of {self.surface(rest)}'
            for rest in self.rests
        ]
        for ladder in self.ladders:
            for block in ladder.blocks:
                if block.shares is not None:
                    found.append('equal keys')
        return ', '.join(found)

    def surface(self, rest):
        """The name of the stock, or of the definition, on whose bound or switch the component rests."""
        return self.cells.names[self.stocks[rest.stock] if rest.what == 'bound' else rest.choices[0][0].slot]

    def off_surface(self):
        """(a rest, the side on which the state is), where the state is not on the surface: a moment moved it."""
        ready, V = self.ready, self.cells.V
        if not self.rests or ready is None or ready.slopes is None:
            return None
        for rest, slope in zip(self.rests, ready.slopes):
            if slope is None:
                continue
            item, j, _, _, _ = rest.choices[0]
            gap = slope.value(V)
            size = self.numerics.rtol * item.held.loose(V, item.b, self.S, item.c, j)
            if item.held.tied:  # as near as the levels behind the keys are known
                weights = slope.at(V)
                size = self.cells.tools.factor * sum(
                    abs(weights.get(i, 0.0)) * v for i, v in zip(self.stocks, self.scale)
                )
            if abs(gap) > 100 * max(item.held.widths[j], size):
                return rest, 'lower' if gap < 0 else 'upper'
        return None

    def resolved(self):
        """Leave the rests whose surface no longer moves, as bounds hold all its levels: the state is on it by itself, with
        the side that the comparison takes at equality. Whether there was one."""
        held = {0, *(i for i, k in self.place.items() if self.H[k])}
        gone = [
            rest
            for rest, slope in zip(self.rests, self.ready.slopes)
            if slope is not None
            and 0 not in slope.at(self.cells.V)
            and held.issuperset(slope.at(self.cells.V))
        ]
        if gone:
            self.leave([(rest, 'lower') for rest in gone])
        for rest in gone:
            for item, j, *_ in rest.choices:
                self.turn(item, j, 0, 0)
        return bool(gone)

    def past(self):
        """The rests that the state leaves, each with its side (`Rests.solve`)."""
        moved = self.ready.moved if self.rests else ()
        return [(self.rests[n], 'upper' if up else 'lower') for n, up in moved]

    def rest(self, t, history, key, mine, tried, near, calm):
        """The choices came round again: rest on each surface that turned since they were so, but where both sides give
        the same rates. False where there is none."""
        since = [row[0] for row in history].index(key)
        bounds, places = self.surfaces([*mine, *(one for _, some in history[since:] for one in some)])
        if not bounds and not places:
            return False
        inner = self.inner(
            [(item, seen[0][0]) for item, seen in places.values() if not item.held.tied], bounds, near
        )
        if any((item.slot, j, 0) not in calm for item, j, _, _ in inner):
            for item, j, side, k in inner:
                for number in range(len(self.corners)):
                    self.turn(item, j, side, number)
                    calm.add((item.slot, j, number))
                self.hold_at({k: near[k]})
            return True
        one_sided = {(item.slot, j) for item, j, _, _ in inner}
        choices = [
            (item, *item.held.sides_at(place, seen))
            for place, (item, seen) in places.items()
            if (item.slot, seen[0][0]) not in one_sided
        ]
        self.rest_on(t, bounds, choices, tried)
        return True

    def surfaces(self, turned):
        """(the stocks whose bounds turned, {the place in S: (the item, what turned there)})."""
        places = {}
        for _, item, j, _, (place, value) in (one for one in turned if one[0] == 'side'):
            if not item.held.meets(j):
                places.setdefault(place, (item, []))[1].append((j, value))
        return dict.fromkeys(one[1] for one in turned if one[0] == 'bound'), places

    def inner(self, choices, bounds, near):
        """The choices whose switch is the bound of a level that is there, each with the side of the levels within the
        bound, and the place of the stock. No level is past a bound, so such a switch has one side, and the bound holds
        the level with the rates of that side."""
        found, (rows, _, _) = [], self.gradients(choices)
        for (item, j), row in zip(choices, rows):
            if row and len(row) > 1:  # a level that a bound holds all the while does not move the switch
                held = {i for i, k in self.place.items() if self.H[k] and k not in bounds}
                moving = [(i, w) for i, w in row.items() if i not in held]
            else:
                moving = [*(row or {}).items()]
            if len(moving) != 1:
                continue
            ((i, w),) = moving
            k = self.place.get(i)
            if k is not None and near[k] in (1, 2) and k not in {rest.stock for rest in self.rests}:
                found.append((item, j, 1 if (w > 0) == (near[k] == 1) else -1, k))
        return found

    def stands(self):
        """(the stocks whose bounds the component rests on, the choices)."""
        bounds = [rest.stock for rest in self.rests if rest.what == 'bound']
        return bounds, [choice for rest in self.rests for choice in rest.choices]

    def rest_on(self, t, bounds, choices, tried):
        """Rest also on some bounds and at some choices: (the item, the number of the gap, the place in S, the value
        there below the switch, that above it). Where these rests were left before, the state stands on more surfaces:
        the shares of all that were `tried`, or that turned here (`came`), say which of them hold it."""
        bounds, choices = ([*now, *more] for now, more in zip(self.stands(), (bounds, choices)))
        name = frozenset([*bounds, *((item.slot, place) for item, _, place, _, _ in choices)])
        if name in tried:
            bounds = [*bounds, *(k for some, _ in tried.values() for k in some)]
            choices += [choice for _, some in tried.values() for choice in some]
            more, places = self.surfaces(self.came)
            bounds += more
            choices += [
                (item, *item.held.sides_at(place, seen))
                for place, (item, seen) in places.items()
                if not item.held.tied
            ]
        tried[name] = bounds, choices
        rests = [
            Rest('bound', stock=k, held=self.on_bound(k, self.cells.V[self.stocks[k]]))
            for k in dict.fromkeys(bounds)
        ]
        choices = list(
            {(item.slot, place): choice for choice in choices for item, _, place, _, _ in [choice]}.values()
        )
        known = {(item.slot, place) for item, _, place, _, _ in choices}
        for item, _, place, low, _ in choices:
            if item.held.tied:  # its surface is the gap above the member below, so it is read from there
                for S, _ in self.corners:
                    S[place] = low
        rows, levels, _ = self.gradients([(item, j) for item, j, _, _, _ in choices])
        others = [
            (item, j, item.c + j, -1, 1)
            for item in self.items
            for j in range(0 if item.held.tied else item.held.count)
            if (item.slot, item.c + j) not in known and not item.held.meets(j)
        ]
        found = self.gradients([(item, j) for item, j, _, _, _ in others])
        for choice, row, level, gap in zip(
            others, *found
        ):  # the same comparison elsewhere is the same switch
            if not row or abs(gap) > 2 * choice[0].held.widths[choice[1]] + 1e-9 * abs(level):
                continue
            if any(alike(row, one, level, size) for one, size in zip(rows, levels)):
                choices.append(choice)
                rows.append(row)
                levels.append(level)
        before = {
            (item.slot, place): rest.share for rest in self.rests for item, _, place, _, _ in rest.choices
        }
        for group in together(rows, levels):
            found = []
            for n, way in group:
                item, j, place, low, high = choices[n]
                found.append((item, j, place, *((low, high) if way > 0 else (high, low))))
            rests.append(Rest('side', found))
            first = found[0][0].slot, found[0][2]
            rests[-1].share = before[first] if first in before else self.equal_side(rests[-1])
        name = frozenset(rest.key for rest in rests)
        if name in tried:
            self.rests = rests
            raise SimulationError(
                f'the state rests on {self.resting()} at {t}, and no shares of the sides hold it there: change the '
                'model so that the switches rest one at a time',
                kind='sliding_undetermined',
            )
        tried[name] = (), ()
        self.rested(rests)

    def equal_side(self, rest):
        """The share from which the search of a new rest starts: that of the side which its comparisons take at equality,
        where they take one. A state whose sides both hold goes on there (docs/language/numerics.md)."""
        V, S, found = self.cells.V, list(self.S), set()
        for item, _, place, low, high in rest.choices:
            values = []
            for S[place] in (0, low, high):
                try:
                    values.append(item.held.value(V, item.b, S, item.c))
                except (*FAULTS, SimulationError):
                    values.append(None)
            S[place] = self.S[place]
            if not item.held.tied and values[1] != values[2] and values[0] in values[1:]:
                found.add(1.0 if values[0] == values[1] else 0.0)
        return found.pop() if len(found) == 1 else 0.5

    def gradients(self, choices):
        """Of each (item, number of its gap): how the gap moves with each leaf, or None where it does not count, and the
        value of its operand and the gap."""
        V, (rows, levels, gaps) = self.cells.V, ([None] * len(choices) for _ in range(3))
        if not choices:
            return rows, levels, gaps
        for number, (S, _) in enumerate(self.corners):
            _, compared = self.quantities(number)
            for n, (item, j) in enumerate(choices):
                q = compared[item.slot][j][0]
                if rows[n] is None and q is not None:
                    try:
                        slope = Slope(q)
                        rows[n], gaps[n] = slope.at(V), slope.value(V)
                        levels[n] = item.held.level(V, item.b, S, item.c, j)
                    except (*FAULTS, SimulationError, NotCovered):
                        rows[n] = None
            if None not in rows:
                break
        self.show(0)
        return rows, levels, gaps

    def leaning(self, t, y, calm):
        """The choices at whose switches the state stays because it rests on others, where their two sides give other
        rates: each is a switch on which it rests."""
        if not self.rests:
            return []
        place, found = self.place, []
        nets = [self.net_of(push) for push in self.ready.pushes]
        zero = [
            (item, j, n)
            for gap, side, width, tied, item, j, n in self.gaps()
            if gap is not None
            and not side
            and not tied
            and abs(gap) <= 2 * width + 1e-300
            and (item.slot, j, n) not in calm
            and not item.held.meets(j)
        ]
        rows, _, _ = self.gradients([(item, j) for item, j, _ in zero])
        for (item, j, n), row in zip(zero, rows):
            if row and any(net.get(place[i]) and w for net in nets for i, w in row.items() if i in place):
                rates = []
                for side in (-1, 1, 0):
                    self.turn(item, j, side, n)
                    rates.append(self.evaluate(t, y, instant=True))
                low, high, _ = rates
                if low is None or high is None or not np.allclose(low, high, rtol=1e-12, atol=0.0):
                    found.append((item, j, item.c + j, -1, 1))
        return found

    def led(self, t, y, d, ties):
        """The choices at a tie that the motion turns: a gap that moves gives the side to which it moves, and one
        that stands still stays a tie. Where both sides give the same value, a gap that is slow to leave its band
        is a tie too, and one at the end of its band is on that side."""
        ahead = [v if h else v + r * AHEAD for v, r, h in zip(y, d, self.still)]
        x = self.evaluate(t + AHEAD, ahead, instant=True)
        if x is not None:  # with the bend of the motion, which decides where the motion itself is zero
            later = self.net(x)[0]
            ahead = [v if h else v + 0.5 * (r + s) * AHEAD for v, r, s, h in zip(y, d, later, self.still)]
            self.evaluate(t + AHEAD, ahead, instant=True)
        after = {(item.slot, j, n): gap for gap, _, _, _, item, j, n in self.gaps()}
        self.evaluate(t, y, instant=True)
        wrong = []
        for gap, side, width, tied, item, j, n in ties:
            later = after.get((item.slot, j, n))
            move = 0.0 if later is None else later - gap
            want = 0 if abs(move) <= 1e-9 * width + 1e-300 else 1 if move > 0 else -1
            if item.held.meets(j):
                if abs(gap) >= 0.9 * width:
                    want = 1 if gap > 0 else -1
                elif abs(move) * 1e-3 * self.pace <= width * AHEAD:
                    want = 0
            if tied:
                want = 1 if want >= 0 else -1
            if want != side:
                wrong.append((item, j, want, n))
        return wrong

    # ---- what a declared solver rests on

    def lead(self, t, y, d):
        """Give each declared solver what its answer rests on just after t (`decide.Active`); the net rates there. The
        answer at t can be on the edge of two of them. The motion says which one holds: that of the state a little
        ahead, which must give the answer at t too. Where no state ahead does, the rates jump just after t, and what
        holds ahead must hold along its own motion (`driven`). If none does, the answers switch back and forth."""
        before, failures = [self.cells.V[i] for made in self.deciders for i in made.outputs], []
        if all(made.steady(self.cells.V, self.H) for made in self.deciders):
            return d
        for part in (1.0, 1e-2, 1e-4, 1e-7):
            failures.append(self.ahead(t, y, d, part * AHEAD))
            if failures[-1] is None and (now := self.agreed(t, y, before)) is not None:
                return now
        if None not in failures:  # else some state was too near to tell, and what one farther says stands
            raise failures[-1]
        for part in (1.0, 1e-2):
            found = self.driven(t, y, d, part * AHEAD)
            if found is not None:
                return found
        names = ', '.join(made.statement.declared.id for made in self.deciders)
        raise SimulationError(
            f'the answers of {names} at {t} switch back and forth: what holds just after moves the state to where '
            'another holds, and that one back',
            kind='chattering',
        )

    def driven(self, t, y, d, step):
        """The net rates at t by answers that hold at `step` along their own motion, or None where they come back to
        one that did not."""
        seen = []
        while True:
            before = [made.active.key() for made in self.deciders]
            if before in seen or len(seen) > TURNS:
                return None
            seen.append(before)
            x = self.directed('keep', t, y)
            if x is None:
                return None
            d = [0.0 if h else v for h, v in zip(self.still, self.net(x)[0])]
            failure = self.ahead(t, y, d, step)
            if failure is not None:
                raise failure
            if before == [made.active.key() for made in self.deciders]:
                self.directed('keep', t, y)
                return d

    def ahead(self, t, y, d, step):
        """Find what the answers rest on a little ahead along the motion; the failure of the state there, or None."""
        there = [v if h else v + r * step for v, r, h in zip(y, d, self.still)]
        try:
            x = self.directed('look', t + step, there)
        except NotCovered as refused:
            return refused
        if x is not None:
            return None
        return self.refusal or SimulationError(f'a rate has no value just after {t}', kind='evaluation')

    def directed(self, way, t, y):
        """`evaluate` at an instant with the declared solvers told how to find their answers (`decide.DecidedSet`)."""
        for made in self.deciders:
            made.way = way
        try:
            return self.evaluate(t, y, instant=True)
        finally:
            for made in self.deciders:
                made.way = None

    def agreed(self, t, y, before):
        """The net rates at t by what the answers rest on ahead, where these give the values `before`; else None."""
        x = self.directed('keep', t, y)
        if x is None:
            return None
        after = [self.cells.V[i] for made in self.deciders for i in made.outputs]
        bands = [self.cells.least(i) for made in self.deciders for i in made.outputs]
        if any(abs(a - b) > 1e-7 * max(abs(a), abs(b)) + w for a, b, w in zip(before, after, bands)):
            return None
        return [0.0 if h else v for h, v in zip(self.still, self.net(x)[0])]
