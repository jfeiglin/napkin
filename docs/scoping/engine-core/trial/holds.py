"""How far a step is right: what must hold in the present mode, and the first time at which it does not.

**A step that could hide a peak.** The error control of a solver sees the rates only at its own stages. So each
setting that is not affine is proved to be near the polynomial of its reads everywhere in the step (`quiet.py`). Where
it is not, the step ends before that place, and its levels are compared with the integral of the rates (`agrees`)."""

from __future__ import annotations

import math

import numpy as np

from napkin.engine.failures import SimulationError

from . import NotCovered, jets
from .emit import FAULTS
from .guards import ULP, Guard, Guards, Hull, Sums, toward
from .jets import INF
from .margins import ROUGH, Holder
from .orders import order_guards
from .quiet import Quiet, Walk

OFF = 1e-12  # the part of the gross rate of a held stock that is the roundoff of its net rate
BETWEEN = 10.0  # the tolerances of a step that a level may be off between its ends: 1e-8 of it by the default
SHORTEST = 1e-13  # of the size of a time: a step so short is not cut again
AGAIN, APART, BENT = 'again', 'apart', 'bent'  # what `Component.checked` says of a step that does not stand


class Holding:
    """The part of a component that says how far a step is right (see the module)."""

    def hold(self, y):
        """The guards of the steps from the levels y in the present mode, at each corner of the rests. They stay while
        the mode and the slots that the component reads do."""
        cells, F = self.cells, self.cells.tools.factor
        guards, fixed, self.found, self.loud, self.reached = [], self.fixed(), [], [], []
        for number, S, _, items in self.views():
            self.show(number)
            found, compared = self.quantities(number)
            self.found.append(found)
            if not number:
                for k, i in enumerate(self.stocks):
                    for edge, side in ((self.low[k], 1), (self.high[k], -1)):
                        if not self.H[k] and abs(edge) < INF:
                            width = max(F * self.scale[k], F * abs(edge))
                            guards.append(toward('bound', (k, side), found[i], y[k], side, width, edge))
            for item in items:
                if item.held.count:
                    guards += self.sides(number, item, S, compared[item.slot], fixed)
            here = {item.slot for item in items} if number else {*self.settings, *(i for i, _ in self.signed)}
            for i, width in self.signed:
                if i in here and cells.moving[i] and found.get(i) is not None and not found[i].holds:
                    guards.append(Guard('sign', (number, i), found[i], -width, INF, strict=True))
            needed = set()
            for i in self.settings:
                if i not in here:
                    continue
                if found.get(i) is None:
                    raise NotCovered('a setting that moves and has no bound')
                if found[i].nodes:
                    self.loud.append((number, i))
                    needed.add(i)
            for item in reversed(self.items):
                if item.slot in needed:
                    needed.update(item.moves)
            self.reached.append([item for item in self.items if item.slot in needed])
        self.show(0)
        guards += order_guards(self)
        self.guards = Guards(guards)
        # Of each guard that is not affine, the column of its polynomial (`bounded`): its setting's, or one of its own.
        self.columns, self.gapped = {}, {}
        for guard in guards:
            if guard.what == 'sign' and guard.key in self.loud:
                self.columns[guard] = self.loud.index(guard.key)
            elif guard.what == 'side' and not guard.key[2] and guard.quantity.reaching:
                self.columns[guard] = len(self.loud) + len(self.gapped)
                self.gapped[guard.key[:2]] = guard.quantity
        at = {item.slot: item for item in self.choosing}
        self.gapping = [(at[i], j) for i, j in self.gapped]
        self.proof, count = None, [0] * len(self.stocks)
        for i in dict.fromkeys(i for _, i in self.loud):
            for k in {k for k, *_ in self.touched[i]}:
                count[k] += 1
        # Of each stock, the settings among which its tolerance is divided.
        self.sharers = np.maximum(count, 1)
        rows = [(n, k, a, b) for n, (_, i) in enumerate(self.loud) for k, a, b in self.touched[i]]
        self.shown = list(dict.fromkeys(i for *_, a, b in rows if a is not None for i in (a, b)))
        place = {i: n for n, i in enumerate(self.shown)}
        self.reaching = [
            np.array(column, dtype=int)
            for column in (
                [n for n, *_ in rows],
                [k for _, k, *_ in rows],
                [place.get(a, -1) for *_, a, _ in rows],
                [place.get(b, -1) for *_, b in rows],
            )
        ]
        self.floors = np.array([cells.least(i) for _, i in self.loud])
        at = {i: k for k, i in enumerate(self.settings)}
        self.louds = [at[i] for _, i in self.loud]
        # Of each of these that is only a request of flows: its connections, by their numbers.
        carried, first = {}, 0
        for made in self.sets:
            for j, i in enumerate(made.requests):
                carried.setdefault(i, []).append(None if made.decides else first + j)
            for i in (*made.capacities, *(i for _, i, _ in (*made.limits, *made.wants)), *made.more()):
                carried.setdefault(i, []).append(None)
            first += len(made.requests)
        rows = [
            (k, j)
            for k, (_, i) in enumerate(self.loud)
            if not self.rests and None not in carried[i]
            for j in carried[i]
        ]
        self.carried = np.array(rows, dtype=int).reshape(-1, 2).T

    def holders(self):
        """What holds of the present mode while numbers are not below zero (`margins.py`)."""
        resting = {rest.stock for rest in self.rests}
        held = [k for k, h in enumerate(self.H) if h in (1, 2) and k not in resting]
        ways = np.array([1.0 if self.H[k] == 2 else -1.0 for k in held])

        def off_bound(states):
            net, gross = (np.array(part)[:, held] for part in zip(*states))
            gross = gross.max(axis=0)
            return net * ways, 10 * OFF * gross, ROUGH * gross

        def shares(states):
            mine = np.array(states)
            both = np.full(2 * len(self.rests), 1.0)
            return np.hstack([mine, 1 - mine]), 1e-9 * both, ROUGH * both

        def certified(states):
            m, near, rough = (
                np.array([np.concatenate([one[k] for one in row]) for row in states]) for k in range(3)
            )
            return m, near.max(axis=0), rough.max(axis=0)

        holders = [arm.holder(ROUGH, max(made.bands)) for made, arm in self.armed()]
        if held:
            holders.append(Holder(lambda: self.moved, off_bound))
        if count := len(self.rests):
            ends = {
                n + k * count: [('share', (n, end))]
                for n in range(count)
                for k, end in enumerate(('upper', 'lower'))
            }
            holders.append(Holder(lambda: list(self.ready.found[:count]), shares, ends))
        if self.deciders:
            holders.append(Holder(lambda: [made.margin() for made in self.deciders], certified, known=True))
        return holders

    def quantities(self, number):
        """(the quantity of each slot, what each choice of each item compares) at a corner."""
        V, S = self.cells.V, self.corners[number][0]
        self.show(number)
        sums, compared = Sums([0, *self.stocks, *self.outputs]), {}
        for item in self.items:
            sums.found[item.slot], compared[item.slot] = item.held.outputs(
                sums, V, item.b, S, item.c, item.moves
            )
        return sums.found, compared

    def sides(self, number, item, S, compared, fixed):
        """The guards of the choices of an item at a corner."""
        V, held, guards = self.cells.V, item.held, []
        gaps, sides = held.gaps(V, item.b, S, item.c), held.side_of(S, item.c)
        for j, (gap, side, parts) in enumerate(zip(gaps, sides, compared)):
            if (
                gap is None
                or gap != gap
                or parts[0] is None
                or parts[0].holds
                or (item.slot, j, number) in fixed
            ):
                continue
            width, key = max(held.widths[j], 1e-300), (item.slot, j, number)
            if side:
                guards.append(toward('side', key, parts[0], gap, side, width))
            else:
                size = held.loose(V, item.b, S, item.c, j)
                away = max(width, self.numerics.rtol * size) + abs(gap)
                if not parts[0].nodes:  # what the rounding of the sum of its leaves adds
                    there = math.fsum(w * V[i] for i, w in parts[0].weights.items()) + parts[0].rest
                    away += 2 * abs(there - gap)
                guards.append(Guard('side', key, parts[0], -away, away, root=None))
        return guards

    def checked(self):
        """The first time at which a guard is passed in the step, or None. It counts where the step has seen its settings
        up to there, and its levels are those of its rates. Else `AGAIN`: the step ends before the place that it did not
        see; or `APART` or `BENT` (`refused`): the solver takes a shorter step."""
        self.bounded()
        try:
            found, error = self.passed(), None
        except SimulationError as raised:  # it counts where the step has seen its settings
            found, error = None, raised
        end = self.full if found is None else min(found, self.full)
        if self.beyond(end):
            return AGAIN
        cut = self.unseen(end)
        if cut is not None:
            self.cells.run.count['cuts'] += 1
            self.full = cut
            return AGAIN
        refused = self.refused(end)
        if refused is not None:
            return refused
        if error is not None:
            raise error
        return found

    def beyond(self, end):
        """Whether the largest numbers of the step come only after its end, where a mode that no longer holds can take
        them anywhere: each tolerance is a part of the size of its number, so the step reads itself again, up to a
        time near its end."""
        part = (end - self.start) / (self.full - self.start)
        if part >= 0.25 or not self.moves or end - self.start <= SHORTEST * (1 + end):
            return False
        fits = (self.values, self.fits) if self.loud else (self.values,)
        most, before = (
            np.abs(np.hstack([one if whole else jets.restricted(one, 0.0, part) for one in fits])).max(axis=0)
            for whole in (True, False)
        )
        floors = np.concatenate((self.bands, np.zeros(len(self.rests)), self.floors if self.loud else ()))
        if not (most > BETWEEN * np.maximum(before, floors)).any():
            return False
        self.cells.run.count['beyond'] += 1
        self.full = self.start + 2 * (end - self.start)
        return True

    def passed(self):
        """The first time at which a guard is passed in the step, or None."""
        self.landed, self.turned, self.edges, self.met, hits = (), (), {}, (), []
        near, last = 1e-6 * (self.full - self.start), INF
        more, leaves = self.margins.guards()
        hull = Hull(self.leaves() | leaves, self.full - self.start)
        # Those that come first by their polynomials go first: the others then count only up to there.
        close = [(guard.doubt(self.models.get(guard)), guard) for guard in self.guards.near(hull.leaves)]
        close = sorted((row for row in close if row[0] is not None), key=lambda row: row[0])
        for guard in (*(guard for _, guard in close), *more):
            t = guard.passed(hull, self.start, self.full, last, self.models.get(guard))
            if t is not None:
                hits.append((t, guard))
                last = min(last, t + near + ULP * (1 + t))
        if not hits:
            return None
        ends = [(t, guard.key) for t, guard in hits if guard.what == 'margin']
        t = min((t for t, guard in hits if guard.what != 'margin'), default=INF)
        if ends and min(ends)[0] <= t + near:
            first = self.placed(min(ends)[0], np.array([n for _, n in ends]))
            if first > t + ULP * (1 + t):
                self.met = ()
            t = min(t, first)
        self.cells.run.count['contacts' if len(ends) < len(hits) else 'margins'] += 1
        limit = t + ULP * (1 + t)
        now = [(guard.what, guard.key) for at, guard in hits if at <= limit]
        self.landed = tuple(key[0] for what, key in now if what == 'bound')
        self.meet_sides([guard for at, guard in hits if at <= limit and guard.what == 'side'])
        self.met = (*((what, key) for what, key in now if what == 'order'), *self.met)
        return t

    def meet_sides(self, guards):
        """The step ends at these switches: `edges` are the levels there of the stocks of which a switch reads no other."""
        self.turned += tuple(guard.key for guard in guards)
        for guard in guards:
            if guard.root is not None and not guard.quantity.nodes and len(guard.quantity.weights) == 1:
                ((i, w),) = guard.quantity.weights.items()
                if i in self.place:
                    self.edges[self.place[i]] = -guard.quantity.rest / w

    def placed(self, t, columns):
        """The first time near t at which one of some margins is at its end, by the state there and not by the polynomial
        of its reads. A trial is where the line between the ends of the interval comes to zero, a little before it and
        after it in turn, so that both ends come near. Where that does not halve the interval, the next trial is its
        middle. A margin that is past its edge by no more than its edge is at its end."""

        def left(at):
            x = self.evaluate(at, self.sol(at).tolist())
            if x is None:
                return -INF
            self.moved = self.net(x)
            found = self.margins.left(columns)
            if found.min() < 0:
                self.met = self.margins.met(columns[found < 0].tolist())
            return float(found.min())

        width, low, high = 1e-10 * (1 + t), t, t
        over = under = left(t)
        while under >= 0:
            if high >= self.full:
                return t
            low, over = high, under
            high, width = min(high + width, self.full), 16 * width
            under = left(high)
        while over < 0 and low > self.start and not -1 <= under < 0:
            high, under = low, over
            low, width = max(low - width, self.start), 16 * width
            over = left(low)
        line, side, near = over >= 0, 1, 1e-13 * (1 + high)
        while high - low > near and not -1 <= under < 0:
            length, middle = high - low, 0.5 * (low + high)
            if line and under > -INF:
                there = low + length * over / (over - under) + side * max(1e-3 * length, 0.4 * near)
                middle, side = min(max(there, low + 0.4 * near), high - 0.4 * near), -side
            if not low < middle < high:
                break
            found = left(middle)
            if found < 0:
                high, under = middle, found
            else:
                low, over = middle, found
            line = over >= 0 and (high - low <= 0.5 * length or not line)
        return max(high, math.nextafter(self.start, INF))

    def refused(self, end):
        """None where the levels of the step move by the integral of its rates: within its tolerance at the end of the
        step and at `end`, the state from which the run goes on, and within `BETWEEN` of it at each time before, where
        the order of a dense step is lower. Else the solver takes a shorter step from its start, to `reach`: `APART`
        where the end of the step is off (a solver can pass over a peak, or meet one that this part of its step does not
        have, and nothing else says so), `BENT` where only a time inside is. The next step is one that this error
        bears."""
        if not self.stocks:
            return None
        length, part = self.full - self.start, (end - self.start) / (self.full - self.start)
        levels, rates, n = self.levels, self.nets, self.numerics
        tolerance = n.atol_factor * self.scale + n.rtol * np.maximum(np.abs(levels[0]), np.abs(levels[-1]))
        off = np.abs(levels[-1] - levels[0] - rates.mean(axis=0) * length) / tolerance
        apart = part == 1 and not (off <= 1).all()
        if part < 1:
            levels, rates = jets.restricted(levels, 0.0, part), jets.restricted(rates, 0.0, part)
        moved = np.vstack((levels[:1], levels[0] + np.cumsum(rates, axis=0) * (length * part / len(rates))))
        bent = (np.abs(jets.raised(levels) - moved) / tolerance).max(axis=1)
        worst, cut = float(bent.max()) / BETWEEN, bool(bent[-1] > 1)
        room = 0.9 * max(worst, 1e-9) ** (-1 / (4 if self.stiff else 8))  # by the order of a dense step
        whole = self.start == self.sol.t_old and self.full == self.sol.t
        if not apart and not cut and worst <= 1:
            if whole and length * room < self.solver.h_abs:
                self.solver.h_abs = length * room
                if self.stiff:  # the matrices are those of the longer step
                    self.solver.LU_real = self.solver.LU_complex = None
            return None
        self.cells.run.count['apart'] += 1
        if whole:
            length *= max(room, 0.1) if worst > 1 else min(1.001 * part, 0.9) if part < 1 else 0.5
            length = min(length, 0.5 * (self.full - self.start)) if apart else length
        self.reach = self.start + length
        return APART if apart else BENT

    def bounded(self):
        """Bound how far each setting and each gap that is not affine can be from the polynomial of its reads, over the
        whole step: `far`, and the polynomials `fits` (of the settings) and `models` (of the guards)."""
        self.far, self.models = (), {}
        if not self.columns and not self.loud:
            return
        if self.proof is None:
            bounds = {i: (low, high) for i, low, high in zip(self.stocks, self.low, self.high)}
            settings = [self.found[n][i] for n, i in self.loud]
            self.proof = Quiet([*settings, *self.gapped.values()], bounds)
        self.cells.run.count['pieces'] += 1
        fits, far, count = jets.fitted(self.heard), self.proof.far(self.leaves()), len(self.loud)
        self.models = {guard: (fits[:, k].tolist(), far[k]) for guard, k in self.columns.items()}
        self.heard, self.fits, self.far = self.heard[:, :count], fits[:, :count], far[:count]

    def unseen(self, end):
        """The time before which the step must end, so that it sees each of its settings up to there; None where it does
        up to `end` (`quiet.Quiet.unseen`)."""
        if not self.loud:
            return None
        n = self.numerics
        size = np.maximum(np.abs(self.levels[0]), np.abs(self.levels[-1]))
        sizes = np.maximum(np.abs(self.heard).max(axis=0), self.crests[self.louds])
        heights = np.maximum(ROUGH * sizes, self.floors)
        amounts = np.full(len(self.loud), INF)
        if self.stocks:
            tolerance = (n.atol_factor * self.scale + n.rtol * size) / self.sharers
            k, s, there, here = self.reaching
            ratio = np.where(
                there < 0,
                1.0,
                self.legged[there] / np.maximum(np.maximum(self.legged[here], heights[k]), 1e-300),
            )
            np.minimum.at(amounts, k, tolerance[s] / np.maximum(ratio, 1e-300))
            # Where a flow carries less than its request, as at its capacity, its rate moves by no larger part than the
            # request does: only what it carries counts.
            with np.errstate(over='ignore'):
                amounts /= np.maximum(self.served, 1e-300)
        amounts, heights = amounts.tolist(), heights.tolist()
        reads, start, length = self.fits, self.start, self.full - self.start

        def compare(times):
            basis = jets.bernstein((times - start) / length)
            return self.settings_at(times, basis) - basis @ reads

        walk = Walk(self.proof, amounts, heights, n.crossing / 64, compare)
        found = walk.unseen(self.far, start, end, self.full)
        self.cells.run.count['pieces'] += walk.walked
        return found

    def settings_at(self, times, basis):
        """The settings that are not affine at an array of times of the step, one row for each time: from the levels of
        the solver and the polynomials of the rates, whose values there `basis` gives."""
        V = self.cells.V
        y = np.atleast_2d(self.sol(times))
        saved = {i: V[i] for i in self.slots()}
        V[0] = times
        for i, v, low, high, (a, b) in zip(self.stocks, y, self.low, self.high, self.near_bounds):
            past = (v < low) & (v >= low - (a - low)), (v > high) & (v <= high + (high - b))
            V[i] = np.where(past[0], low, np.where(past[1], high, v))  # as `evaluate` reads it
        for i, v in zip(self.outputs, (basis @ self.values).T):
            V[i] = v
        found = np.empty((len(times), len(self.loud)))
        with np.errstate(all='ignore'):
            for number, items in enumerate(self.reached):
                S = self.corners[number][0]
                for item in items:
                    V[item.slot] = self.many(item, len(times), S)
                for k, (n, i) in enumerate(self.loud):
                    if n == number:
                        found[:, k] = V[i]
        for i, v in saved.items():
            V[i] = v
        self.cells.run.count['compared'] += len(times)
        return found

    def many(self, item, count, S):
        """The values of a definition where the slots that move hold arrays of `count` values; NaN for none."""
        V = self.cells.V
        try:
            return item.held.many(V, item.b, S, item.c)
        except FAULTS:
            pass
        arrays, found = {i: V[i] for i in item.moves}, []
        for n in range(count):
            for i, v in arrays.items():
                V[i] = float(v[n]) if isinstance(v, np.ndarray) else v
            try:
                found.append(item.held.value(V, item.b, S, item.c))
            except FAULTS:
                found.append(math.nan)
        for i, v in arrays.items():
            V[i] = v
        numbers = all(v.__class__ in (float, int) for v in found)
        return np.array(found, dtype=float) if numbers else np.array(found, dtype=object)
