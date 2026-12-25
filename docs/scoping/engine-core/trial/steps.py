"""The steps of a component: the start of a mode, the arms that hold in it, the solver, and the polynomials of a
step.

A step is a part of one step of the solver. Its levels are those of the solver, and its rates are read at eight
times (`sample`). `holds.py` says up to where it is right. There the step ends, and where that is a change of the mode
the component decides again (`settle.py`)."""

from __future__ import annotations

import math

import numpy as np
from scipy.integrate import DOP853, Radau

from napkin.engine.failures import SimulationError

from . import NotCovered, jets
from .allocate import LEGS, ROUTE
from .arms import Arm
from .guards import ULP
from .holds import AGAIN, APART, ROUGH
from .jets import INF
from .margins import Margins

LATER = 1e-11, 1e-9, 1e-8  # of the size of a time: how far after a time its arm is read, the last a crossing
STIFF_EACH = 20  # steps between two looks at the stiffness
PARTS = 12  # the times in a row that a step is cut for the polynomials of its rates


class Line:
    """The step of rates that hold."""

    def __init__(self, t, y, d):
        self.t, self.y, self.d = t, y, d

    def __call__(self, t):
        return np.array([a + b * (t - self.t) for a, b in zip(self.y, self.d)])


class Stepping:
    """The part of a component that makes its steps (see the module)."""

    def begin(self, t, y, going=False):
        """Decide at t, and start to integrate from there."""
        self.cells.run.count['starts'] += 1
        if self.kept < t:
            self.record(t)
        y, d = self.decide(t, y, going)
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
            self.line = self.sol = None
            self.hold(y)
            horizon = self.numerics.horizon
            reach = [
                (low - v) / r if r < 0 else (high - v) / r
                for v, r, low, high in zip(y, d, self.low, self.high)
                if r
            ]
            first = min([horizon - t, self.stride, *reach])
            self.solver = self.integrator(t, y or [0.0], max(first, 1e-6))
        else:
            self.solver, self.line = None, Line(t, y, d)
            self.rate = [self.cells.V[i] for i in self.outputs]

    def arms(self, t, y, d):
        """What each set holds during the steps from t, at each corner of the rests that it reads: its rates, where its
        settings and the shares that divide its ends hold, or else its arm.

        At t itself two things can set the same rate, as where one takes over from the other. So the arm is the one
        a little later on the present motion. A tie that this does not resolve is a slow one: the arm ends when it
        is past its edge, and the next one is right."""
        self.unproved, curved, unproved = None, [], None
        bending, V = {*map(id, self.bending)}, self.cells.V
        for made in self.sets:
            made.held = {}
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
            if all(made.held[n].holds(made.held[n].last, 1e-7) for made, n in curved):
                break
        if unproved is not None and any(n not in made.held for made, n in curved):
            raise unproved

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
        if self.pending:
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
            if found is not AGAIN and found is not APART:
                break
            if self.reach == self.sol.t:  # a rate has no value inside a step whose ends have one
                self.reach = 0.5 * (self.start + self.reach)
            y = self.sol(self.start) if self.start > self.sol.t_old else self.solver.y_old
            if found is APART and self.start == self.sol.t_old:
                self.stiffen(self.sol.t - self.start)
            self.solver = self.integrator(self.start, y, self.reach - self.start)
            self.reach = self.end = self.start
        self.ended, self.end = None, self.full
        self.tops = np.maximum(self.tops, np.abs(self.values[:, : len(self.outputs)]).max(axis=0))
        if self.loud:
            np.maximum.at(self.crests, self.louds, np.abs(self.heard).max(axis=0))
        if found is not None:
            self.short = self.short + 1 if found - self.start < self.numerics.crossing else 0
            self.end, self.pending = found, True
            if self.short > 1000:
                raise SimulationError(f'the rates switch without end at {found}', kind='chattering')

    def straight(self, horizon):
        """The step of rates that hold: to the first bound, which its stock reaches exactly."""
        line, end, hits = self.line, horizon, []
        for k, v in enumerate(line.d):
            edge = self.low[k] if v < 0 else self.high[k] if v > 0 else INF
            if abs(edge) < INF:
                hits.append((max(line.t + (edge - line.y[k]) / v, math.nextafter(line.t, INF)), k))
        if hits:
            end = min(end, min(hits)[0])
            self.landed = tuple(k for t, k in hits if t <= end + ULP * (1 + end))
        self.start, self.end, self.full, self.reach, self.sol = line.t, end, end, end, line
        self.levels = None
        self.pending = end < horizon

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
                    self.turned += (guard.key,)
        self.start = self.end = self.full = self.reach = t
        self.sol = Line(t, y, [0.0] * len(y))
        self.levels, self.pending = None, True

    def sample(self, cuts=PARTS):
        """The polynomials of the step: of the levels from the solver, and of the rates from reads. False where a
        rate has no value at a read. They are those of a shorter part of the step where they are not near the
        rates, or where the ends of the arms are not clear: this changes no level."""
        length = self.full - self.start
        if length <= 1e-13 * (1 + self.full):
            cuts = 0
        self.margins = Margins(self.holders())
        values, heard, nets = [], [], []
        self.legged = np.zeros(len(self.shown) + 1)  # the largest sizes in the step of the requests of legs
        V = self.cells.V
        for part in jets.READS:
            t = float(self.start + part * length)
            x = self.evaluate(t, self.sol(t).tolist())
            if x is None:
                return False
            values.append([V[i] for i in self.outputs])
            seen = [{}]  # the values of the definitions at the other corners
            if self.rests:
                values[-1] += self.ready.found[: len(self.rests)].tolist()
                seen = self.ready.seen
            heard.append([seen[n].get(i, V[i]) if n else V[i] for n, i in self.loud])
            for one in seen if self.shown else ():
                np.maximum(
                    self.legged[:-1], [abs(one.get(i, V[i])) for i in self.shown], out=self.legged[:-1]
                )
            self.moved = self.net(x)
            self.margins.read()
            nets.append([0.0 if h else v for h, v in zip(self.still, self.moved[0])])
        values = np.array(values, dtype=float)
        clear = self.margins.clear()
        if self.moves and cuts > 1 and (not clear or (np.abs(jets.LAST @ values) > self.near(values)).any()):
            self.full = self.start + 0.5 * length
            return self.sample(cuts - 1)
        self.values, self.heard = jets.fitted(values), np.array(heard, dtype=float).reshape(len(values), -1)
        self.levels = np.zeros((jets.DEGREE + 1, 0))
        if self.stocks:
            t, whole = self.sol.t_old, self.sol.t - self.sol.t_old
            self.levels = jets.dense(self.sol)
            if self.start > t or self.full < self.sol.t:
                self.levels = jets.restricted(self.levels, (self.start - t) / whole, (self.full - t) / whole)
        self.nets = jets.fitted(np.array(nets, dtype=float).reshape(len(jets.READS), -1))
        return True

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

    def stiffen(self, refused=None):
        """Change to Radau where the stability of DOP853 holds its steps: the step times the largest growth of the
        rates (three turns of the power iteration) is past what DOP853 bears. A step whose levels do not move by the
        integral of its rates is `refused`: it is a stiff one where that product is past one, as the rates then make
        the error of the levels larger, and no shorter step ends this."""
        self.tried += 1
        m = self.solver
        if self.stiff or m.t_old is None or not self.stocks or (self.tried < STIFF_EACH and refused is None):
            return
        self.tried = 0
        v = np.random.default_rng(0).standard_normal(len(m.y))
        growth = 0.0
        for _ in range(3):
            v = 1e-7 * v / (np.linalg.norm(v) + 1e-300)
            w = (self.field(m.t, m.y + v * self.scale) - m.f) / self.scale
            growth, v = np.linalg.norm(w) / 1e-7, w
        if (m.t - m.t_old) * growth > 3 if refused is None else refused * growth > 1:
            self.cells.run.count['stiff'] += 1
            self.stiff = True
            if refused is None:
                self.solver = self.integrator(m.t, m.y, m.h_abs)
