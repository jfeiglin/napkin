"""The steps of a component: the start of a mode, the arms that hold in it, the solver, and the polynomials of a
step.

A step is a part of one step of the solver. Its levels are those of the solver, and its rates are read at nine
times (`sample`): eight give the polynomials, and the last says how far they are from the rates. `holds.py` says up to
where the step is right. There it ends, and where that is a change of the mode
the component decides again (`settle.py`)."""

from __future__ import annotations

import math

import numpy as np
from scipy.integrate import DOP853, Radau
from scipy.integrate._ivp.base import ConstantDenseOutput

from napkin.engine.failures import SimulationError
from napkin.engine.numerics import STALLED_STEPS

from . import NotCovered, jets
from .allocate import LEGS, ROUTE, Unproved
from .arms import Arm
from .emit import FAULTS
from .holds import AGAIN, APART, BENT, ROUGH, SHORTEST
from .jets import INF
from .lines import Lines
from .margins import Margins

LATER = 1e-11, 1e-9, 1e-8  # of the size of a time: how far after a time its arm is read, the last a crossing
STIFF_EACH = 20  # steps between two looks at the stiffness
BEARS = 4.5  # a step of DOP853 that its stability holds is between this and 6.4, its limit, over the largest growth
HELD = 3  # looks in a row
PARTS = 12  # the times in a row that a step is cut for the polynomials of its rates


class Stepping:
    """The part of a component that makes its steps (see the module)."""

    def begin(self, t, y, going=False):
        """Decide at t, and start to integrate from there."""
        self.cells.run.count['starts'] += 1
        if self.kept < t:
            self.record(t)
        y, d = self.decide(t, y, going)
        for made in self.sets:
            made.sharing.decided()
        self.y0, self.begun, self.decided, self.pending = y, t, True, False
        self.start = self.end = self.full = self.reach = self.kept = t
        m = self.solver
        if m is not None and m.t_old is not None:
            # A solver makes no step more than 10 times as long as the last.
            self.stride = float(m.h_abs) if m.h_abs < 9 * (m.t - m.t_old) else INF
        self.short = self.short if going else 0
        self.cells.run.told(self.sets, t)
        if self.moves and self.deciders:
            d = self.lead(t, y, d)
        self.arms(t, y, d)
        if self.moves:
            self.line = None
            self.hold(y)
            if going and self.pursued(t, y):
                return
            horizon, self.sol = self.numerics.horizon, None
            reach = [
                (low - v) / r if r < 0 else (high - v) / r
                for v, r, low, high in zip(y, d, self.low, self.high)
                if r
            ]
            first = min([horizon - t, self.stride, *reach])
            self.solver = self.integrator(t, y or [0.0], max(first, 1e-6))
        else:
            rates = {i: self.cells.V[i] for i in self.outputs}
            self.solver, self.sol, self.line = None, None, Lines(t, y, d, rates, self)

    def pursued(self, t, y):
        """Whether the last step of the solver, which goes on past t, is right in the new mode too. A flow that takes over
        from another one at its switch can leave each net rate as it was. Then the solver needs no new start: the rest of
        its step is a step like any other, which `refused` compares with the integral of its rates. First the rates at
        its end say whether that is worth a look."""
        m, sol = self.solver, self.sol
        if sol is None or not t < sol.t or sol.t != m.t or (self.stocks and y != sol(t).tolist()):
            return False
        there, n = self.field(m.t, m.y), self.numerics
        if self.stocks:  # a level that is held does not move at all
            bears = np.where(self.still, 0.0, n.atol_factor * self.scale + n.rtol * np.abs(m.y))
            if not (np.abs(there - m.f) * (m.t - t) <= bears).all():
                return False
        self.cells.run.count['pursued'] += 1
        m.f, self.reach = there, sol.t
        return True

    def arms(self, t, y, d):
        """What each set holds during the steps from t, at each corner of the rests that it reads: its rates, where its
        settings and the shares that divide its ends hold, or else its arm.

        At t itself two things can set the same rate, as where one takes over from the other. So the arm is the one
        a little later on the present motion. A tie that this does not resolve is a slow one: the arm ends when it
        is past its edge, and the next one is right. Where the rule has no answer at any of these times, the run ends
        there: the state at t can be the only one because a stock that leaves its bound was still on it."""
        self.unproved, curved, unproved, refusal = None, [], None, None
        bending, V = {*map(id, self.bending)}, self.cells.V
        for made in self.sets:
            made.held, made.asked = {}, None
            if made in self.deciders:
                continue
            for n, (found, values) in self.corners_of(made):
                rates = found
                made.turn(n)
                if id(made) in bending or any(rank.divides for rank in made.sharing.ranks):
                    curved.append((made, n))
                    continue
                self.show(n)
                if rates is None:
                    rates = []
                    for v, kind, js in zip(values, made.kinds, made.groups):
                        if kind == LEGS:
                            rates += [v * V[made.requests[j]] for j in js]
                        elif kind == ROUTE:
                            rates += [max(v, 0.0), max(-v, 0.0)]
                        else:
                            rates.append(v)
                made.held[n] = rates, values
        self.show(0)
        for later in (*(n * (1 + t) for n in LATER), 0.0) if curved else ():
            if self.directed('keep', t + later, [v + later * r for v, r in zip(y, d)]) is None:
                refusal = refusal or self.refusal
                continue
            try:
                for made, n in curved:
                    self.show(n)
                    made.turn(n)
                    made.held[n] = made.keep(V, self.corners[n][1])
            except NotCovered as problem:  # what just begins is still a tie: later it is none
                unproved = problem
                continue
            finally:
                self.show(0)
            if self.evaluate(t, y) is None:
                continue
            if all(made.held[n].holds(made.held[n].last, 1e-7, max(made.bands)) for made, n in curved):
                break
        if any(n not in made.held for made, n in curved):
            raise unproved or refusal or NotCovered(Unproved.what)

    def corners_of(self, made):
        """(the number of a corner, (the rate of each connection or None, the value of each flow)) of each corner of the
        rests that a set reads, after `evaluate`."""
        if self.ready is None:
            return [(0, (None, [self.cells.V[i] for i in made.outputs]))]
        mix = self.ready.mixes.get(made)
        return list(zip([0] if mix is None else mix.corners, self.ready.cached[made]))

    def armed(self):
        """(a set, an arm that it holds) for each corner."""
        return [(made, arm) for made in self.sets for arm in made.held.values() if arm.__class__ is Arm]

    def integrator(self, t, y, first):
        """A solver from a state. It starts afresh, with a Jacobian of its own: a stop can change the rates."""
        n = self.numerics
        scale = self.scale if self.stocks else np.ones(1)
        if not n.horizon > t:
            return None
        return (Radau if self.stiff else DOP853)(
            self.field,
            t,
            np.array(y, dtype=float),
            n.horizon,
            rtol=n.rtol,
            atol=n.atol_factor * scale,
            first_step=min(first, n.horizon - t),
        )

    def next(self):
        """The next step, up to the first guard that it passes."""
        horizon, run = self.numerics.horizon, self.cells.run
        self.record(self.end)
        if self.guards is None:  # a resumed run finds them again
            self.evaluate(self.begun, self.y0)
            self.hold(self.y0)
        if self.pending and (self.line is None or not self.contact()):
            self.begin(self.end, self.at(self.end), going=self.decided)
        self.version += 1
        run.count['steps'] += 1
        if self.line is not None:
            self.straight(horizon)
            return
        while True:
            if self.end < self.reach:  # the rest of a step
                self.start, self.full = self.end, self.reach
            else:
                self.stiffen()
                solver = self.solver
                solver.step()
                if self.again:  # an end that joined no flows can limit some at a corner of the rests
                    self.begin(self.end, self.at(self.end), going=True)
                    continue
                if solver.status == 'failed':
                    self.end_of_field(float(solver.t), solver.y.tolist())
                    return
                self.start, self.full = float(solver.t_old), float(solver.t)
                self.reach, self.sol = self.full, solver.dense_output()
                self.pace = self.reach - self.start
            found = AGAIN
            while found is AGAIN and self.sample():
                found = self.checked()
            if found not in (AGAIN, APART, BENT):
                break
            if self.reach == self.sol.t:  # a rate has no value inside a step whose ends have one
                self.reach = 0.5 * (self.start + self.reach)
            y = self.sol(self.start) if self.start > self.sol.t_old else self.solver.y_old
            if self.sol.t - self.start <= SHORTEST * (1 + self.start):  # no shorter one says more
                self.end_of_field(self.start, y.tolist())
                return
            if found is APART:
                self.stiffen(refused=True)
            self.solver = self.integrator(self.start, y, self.reach - self.start)
            self.reach = self.end = self.start
        self.ended, self.end = None, self.full
        self.tops = np.maximum(self.tops, np.abs(self.values[:, : len(self.outputs)]).max(axis=0))
        if self.loud:
            np.maximum.at(self.crests, self.louds, np.abs(self.heard).max(axis=0))
        if found is not None:
            self.end, self.pending = found, True
        self.short = self.short + 1 if self.end - self.start < self.numerics.crossing else 0
        if self.short == STALLED_STEPS:
            raise SimulationError(
                f'{STALLED_STEPS} steps in a row at {self.end} are each shorter than the crossing tolerance: the rates '
                'switch without end, or one of them has no end',
                kind='chattering',
            )

    def end_of_field(self, t, y):
        """The solver has no step from t: a rate has no value past it, or no step is short enough. Where a branch
        ends on its switch, the component goes on from the switch itself; else the run ends there."""
        if self.unproved:
            raise NotCovered(self.unproved)
        if self.ended is not None and t - self.ended <= 1e-12 * (1 + t):
            ahead = self.evaluate(t + 1e-13 * (1 + t), y)
            if ahead is None:
                raise SimulationError(f'a rate has no value past {t}', kind='evaluation')
            raise SimulationError(f'integration failed at {t}', kind='integration_failed')
        self.ended = t
        self.evaluate(t, y)
        gaps = {(item.slot, j, n): (gap, w) for gap, _, w, _, item, j, n in self.gaps()}
        for guard in self.guards:
            if guard.what == 'side':
                gap, width = gaps.get(guard.key, (None, 0.0))
                if gap is not None and abs(gap) <= width:
                    self.meet_sides([guard])
        self.start = self.end = self.full = self.reach = t
        self.sol = ConstantDenseOutput(t, t, np.array(y, dtype=float))
        self.levels, self.pending = None, True

    def sample(self, cuts=PARTS):
        """The polynomials of the step: of the levels from the solver, and of the rates from reads. False where a
        rate has no value at a read. They are those of a shorter part of the step where they are not near the
        rates, or where the ends of the margins are not clear or one lies in the first half: this changes no level."""
        length = self.full - self.start
        if length <= SHORTEST * (1 + self.full):
            cuts = 0
        self.margins = Margins(self.holders())
        values, heard, nets = [], [], []
        self.legged = np.zeros(len(self.shown) + 1)  # the largest sizes in the step of the requests of legs
        self.served = np.ones(len(self.loud))  # the largest part of each setting that its flows carry
        carried = []  # the rate of each connection
        V = self.cells.V
        for part in jets.TIMES:
            t = float(self.start + part * length)
            x = self.evaluate(t, self.sol(t).tolist())
            if x is None:
                return False
            values.append([V[i] for i in self.outputs])
            seen = [{}]  # the values of the definitions at the other corners
            if self.rests:
                values[-1] += self.ready.found[: len(self.rests)].tolist()
                seen = self.ready.seen
            heard.append([seen[n].get(i, V[i]) if n else V[i] for n, i in self.loud] + self.gaps_now())
            for one in seen if self.shown else ():
                np.maximum(
                    self.legged[:-1], [abs(one.get(i, V[i])) for i in self.shown], out=self.legged[:-1]
                )
            carried.append(x)
            self.moved = self.net(x)
            self.margins.read()
            if self.moves and cuts > 1 and part < 0.5 and self.margins.passed():
                self.full = t
                return self.sample(cuts - 1)
            nets.append([0.0 if h else v for h, v in zip(self.still, self.moved[0])])
        values, asks = np.array(values, dtype=float), np.array(heard, dtype=float).reshape(len(heard), -1)
        ks, js = self.carried
        if len(ks):
            most, asked = np.array(carried)[:, js], np.abs(asks[:, ks])
            self.served[ks] = 0.0
            part = np.divide(most, asked, out=np.ones_like(asked), where=most < asked)
            np.maximum.at(self.served, ks, part.max(axis=0))
        clear = self.margins.clear()
        if self.moves and cuts > 1 and (not clear or (jets.missed(values) > self.near(values)).any()):
            self.full = self.start + 0.5 * length
            return self.sample(cuts - 1)
        self.values, self.heard = jets.fitted(values), asks
        self.levels = np.zeros((jets.DEGREE + 1, 0))
        if self.stocks:
            t, whole = self.sol.t_old, self.sol.t - self.sol.t_old
            self.levels = jets.dense(self.sol)
            if self.start > t or self.full < self.sol.t:
                self.levels = jets.restricted(self.levels, (self.start - t) / whole, (self.full - t) / whole)
        self.nets = jets.fitted(np.array(nets, dtype=float).reshape(len(jets.TIMES), -1))
        return True

    def gaps_now(self):
        """The gaps that are not affine at the state last read; NaN for one that has no value."""
        V, found = self.cells.V, []
        for item, j in self.gapping:
            try:
                gap = item.held.gaps(V, item.b, self.S, item.c)[j]
            except FAULTS:
                gap = None
            found.append(math.nan if gap is None else gap)
        return found

    def leaves(self):
        """The coefficients of each leaf over the step, by its slot."""
        found = {0: (self.start + jets.RAMP * (self.full - self.start)).tolist()}
        found.update(zip(self.stocks, self.levels.T.tolist()))
        found.update(zip(self.outputs, self.values.T.tolist()))
        return found

    def near(self, values):
        """How far the polynomial of each rate may be from it, for reads of the rates: by the largest rate that the flow
        had since the component began, so that the tail of a peak costs no more than what it moves. A share of a rest
        is a part of one."""
        more = len(self.rests)
        tops = np.concatenate((self.tops, np.ones(more)))
        bands = np.concatenate((self.bands, np.zeros(more)))
        return np.maximum(ROUGH * np.maximum(np.abs(values).max(axis=0, initial=0.0), tops), bands)

    def stiffen(self, refused=False):
        """Change to Radau where the stability of DOP853 holds its steps: `HELD` looks in a row find the step times the
        largest growth of the rates (three turns of the power iteration) past what DOP853 bears. One long step alone
        says nothing. It looks after `STIFF_EACH` steps, and at each one that is `refused`, as its levels do not move by
        the integral of its rates: in a stiff set the steps between two of these can be short."""
        m = self.solver
        if self.stiff or m.t_old is None or not self.stocks:
            return
        self.tried = 0 if refused else self.tried + 1
        if self.tried < STIFF_EACH and not refused:
            return
        v = np.random.default_rng(0).standard_normal(len(m.y))
        growth = 0.0
        for _ in range(3):
            v = 1e-7 * v / (np.linalg.norm(v) + 1e-300)
            w = (self.field(m.t, m.y + v * self.scale) - m.f) / self.scale
            growth, v = np.linalg.norm(w) / 1e-7, w
        if not BEARS < (m.t - m.t_old) * growth < INF:  # also where the rates have no value
            self.tried = self.held = 0
            return
        self.held += 1
        if self.held == HELD:
            self.cells.run.count['stiff'] += 1
            self.stiff = True
            self.solver = self.integrator(m.t, m.y, m.h_abs)
