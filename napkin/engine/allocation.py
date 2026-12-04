"""The allocation of the flows of a network: what each flow delivers of what it asks.

The requests of the flows are cut to what the active bounds of the stocks allow
(`bound_allocation`). A flow out of a stock that rests on its lower bound gets what comes in. A
flow into a stock at its upper bound is cut. The answer at the bounds is the optimum of one linear
program. A closed form gives it when the stocks decide one after the other (`closed_form`). Else
HiGHS gives it (`linear_program`). `balance` moves a rounding residual of a stock on a bound onto a
material leg.

`Allocation(system)` reads a network through these attributes of `system`, and nothing else of a
run: `state_ids`, `index`, `flow_matrix`, `abs_flow_matrix`, `faces`, `zero_floor_stocks`, `legs`
and `quantities` (each with `kind`). The system of a component (`timeline/component.Network`) is
such a network. The field of a component holds its allocation (`continuous/fields.Field`), as
`timeline/component.Held`. The other ways of the timeline engine use only `StockFaces` of this
module (`sparse.py`, `declared.py`, `family.py`, `lines.py`). The active bounds of a state are an
argument: a set of (row, 'min' or 'max').

The plans and the rows of a network are kept by the content of the bounds and by the flows that ask
anything, so an `Allocation` serves every evaluation of the network.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .continuous import dense
from .failures import SimulationError
from .numerics import bound_band, on_bound
from .solve import highs


@dataclass(frozen=True)
class ArmedFaces:
    """Stock rows and directed levels watched throughout one numerical segment, each with its band
    (`dense.bound_crossings`): the band of the stock at its bound, and none for a release."""

    rows: np.ndarray
    levels: np.ndarray
    directions: np.ndarray
    bands: np.ndarray
    kinds: tuple[str, ...]

    def crossings(self, output, start, end, accepted_end=None):
        for at, i in dense.bound_crossings(
            output, start, end, self.rows, self.levels, self.directions, self.bands, accepted_end=accepted_end
        ):
            yield at, int(self.rows[i]), self.kinds[i]


class StockFaces:
    """Which finite bounds participate in allocation at the stock's own comparison scale.

    Held batches inspect individual touched rows. Moving methods classify their accepted
    state vectors together. Neither operation places a stock or changes its accepted balance.
    """

    @classmethod
    def of(cls, run, stores, lower, upper):
        return cls(lower, upper, [run.own_scale(name) for name in stores], run.plan.units.comparisons.factor)

    def __init__(self, lower, upper, scales, factor):
        self.lower, self.upper, self.factor = lower, upper, factor
        self.low_floor = np.where(np.isfinite(lower), np.maximum(scales, np.abs(lower)), 0.0)
        self.high_floor = np.where(np.isfinite(upper), np.maximum(scales, np.abs(upper)), 0.0)

    def at_lower(self, i, value):
        return bool(on_bound(value, self.lower[i], -1, self.factor, self.low_floor[i]))

    def at_upper(self, i, value):
        return bool(on_bound(value, self.upper[i], 1, self.factor, self.high_floor[i]))

    def trial(self, values):
        """Extend the field to an integrator trial outside its physical domain."""
        return np.clip(values, self.lower, self.upper)

    def contact(self, row, value, slope, at, name):
        """The next physically distinct bound on a held line. A sub-band outward
        residual already at its face can reach a material breach, never that same root again."""
        if slope == 0.0:
            return math.inf
        lower = slope < 0
        target = self.lower[row] if lower else self.upper[row]
        if not math.isfinite(target):
            return math.inf
        distance = (target - value) / slope
        if distance <= 0:
            floor = self.low_floor[row] if lower else self.high_floor[row]
            band = float(bound_band(self.factor, floor, value))
            if abs(value - target) > band:
                raise SimulationError(
                    f'{name}: the accepted transfers move it past its bound at {at:g} h', kind='past_bound'
                )
            beyond = math.nextafter(target + (-band if lower else band), -math.inf if lower else math.inf)
            distance = (beyond - value) / slope
        return max(math.nextafter(at, math.inf), at + distance)

    def bands(self, rows, directions):
        """The band of each stock of `rows` at its lower bound (direction -1) or its upper bound (1):
        the comparison band of the stock there (`numerics.bound_band`)."""
        lower = np.asarray(directions) < 0
        floor = np.where(lower, self.low_floor[rows], self.high_floor[rows])
        return bound_band(self.factor, floor, np.where(lower, self.lower[rows], self.upper[rows]))

    def armed(self, low, high, *, releases=None):
        """Free stocks watch their finite bounds, each with its band (`bands`): a step that starts in
        the band of a bound, at the bound or past it, has no event at its start
        (`dense.bound_crossings`). A held stock (`releases`: the levels at which they are held) watches
        the edge of the band of its bound on the inside, and at least the next float past its level:
        past that edge, the stock is no longer on its bound (`numerics.on_bound`)."""
        free = ~(low | high)
        watches = [
            (free & np.isfinite(self.lower), -1, 'lower bound'),
            (free & np.isfinite(self.upper), 1, 'upper bound'),
        ]
        if releases is not None:
            watches.extend(((low, -1, 'release'), (high, 1, 'release')))
        rows, levels, directions, bands, kinds = [], [], [], [], []
        for mask, side, kind in watches:
            selected = np.flatnonzero(mask)
            band = self.bands(selected, side)
            bound = (self.lower if side < 0 else self.upper)[selected]
            level, direction = bound, side
            if kind == 'release':
                past = np.nextafter(releases[selected], -side * np.inf)
                edge = bound - side * band
                level = np.maximum(edge, past) if side < 0 else np.minimum(edge, past)
                band, direction = np.zeros(selected.size), -side
            rows.append(selected)
            levels.append(level)
            directions.append(np.full(selected.size, direction, dtype=int))
            bands.append(band)
            kinds.extend([kind] * selected.size)
        return ArmedFaces(
            np.concatenate(rows),
            np.concatenate(levels),
            np.concatenate(directions),
            np.concatenate(bands),
            tuple(kinds),
        )

    def flags(self, values, rows=slice(None)):
        """Whether each stock of `rows` is on its lower and on its upper bound (`numerics.on_bound`):
        the flags that `departure.settle` starts from."""
        low = on_bound(values, self.lower[rows], -1, self.factor, self.low_floor[rows])
        high = on_bound(values, self.upper[rows], 1, self.factor, self.high_floor[rows])
        return low, high


class Allocation:
    def __init__(self, system):
        self.system = system
        # The active bounds change only between segments; their arrays, and the boundary rows,
        # adjustable flows and allocation plans built from them, serve every evaluation of a
        # segment. Each is built by the same steps, in the same order, every time.
        self._bounds, self._rows, self._units, self._plans = {}, {}, {}, {}
        self._checked = set()  # the boundary rows and requests that passed `check_policies`
        self._quick = {}  # what `served_in_full` reads, for each set of units of the closed form
        self._low_rows, self._sides = {}, {}  # the faces in order and the active upper bounds (`balance`)

    def allocated(self, state, requested, active_bounds, bound_key=None):
        """(the rate of each state, the rate that each flow delivers) at one state: from the rates
        that the flows ask (`requested`) and the active bounds of the state. `bound_key` is the
        active bounds as a frozenset, when the caller has it."""
        s = self.system
        if bound_key is None:
            bound_key = frozenset(active_bounds)
        # The bounds cut a copy of the requests. So what a flow delivers is never the caller's array,
        # which the caller can change in place (`Field.paired_requests`).
        delivered, faces = self.bound_allocation(state, requested.copy(), bound_key)
        derivative = s.flow_matrix @ delivered
        self.balance(state, delivered, derivative, faces, active_bounds, bound_key)
        return derivative, delivered

    def bound_arrays(self, key):
        """The arrays of the active bounds of `key`, a frozenset: their rows in order and whether
        each is a lower bound."""
        found = self._bounds.get(key)
        if found is None:
            ordered = sorted(key)
            rows = np.array([i for i, _ in ordered], dtype=int)
            is_min = np.array([bound == 'min' for _, bound in ordered], dtype=bool)
            found = self._bounds[key] = (rows, is_min)
        return found

    def boundary_rows(self, bounds, effective):
        """The constraint rows of the effective bounds, in sorted order, and their adjustable flows."""
        s = self.system
        key = (id(bounds), effective.tobytes())
        found = self._rows.get(key)
        if found is None:
            rows, is_min = bounds[0][effective], bounds[1][effective]
            signs = np.where(is_min, -1.0, 1.0)
            a = signs[:, None] * s.flow_matrix[rows]
            adjustable = set(np.nonzero((a > 0).any(axis=0))[0].tolist())
            faces = rows[is_min & s.zero_floor_stocks[rows]]
            found = self._rows[key] = (rows, is_min, signs, a, adjustable, faces)
        return found

    def bound_allocation(self, state, requested, bound_key):
        """(the rates that active state bounds allow, the zero faces to balance): the requests, cut
        where a bound holds a stock."""
        s = self.system
        if not bound_key:
            return requested, frozenset()
        bounds = self.bound_arrays(bound_key)
        bound_rows, bound_is_min = bounds
        at_lower, at_upper = s.faces.flags(state[bound_rows], bound_rows)
        effective = np.where(bound_is_min, at_lower, at_upper)
        if not effective.any():
            return requested, frozenset()
        balanced_faces = set()
        rows, _, _, a, adjustable_rows, faces = self.boundary_rows(bounds, effective)
        # A zero-stock availability constraint clips an outward requested
        # transaction to its incoming material supply. Its allocated zero
        # velocity can carry multiplication/cancellation roundoff.
        if len(faces):
            before_allocation = s.flow_matrix @ requested
            balanced_faces.update(s.state_ids[i] for i in faces[before_allocation[faces] < 0])
        # What each bound row allows besides its flows: a state has no rate but its flows.
        b = np.zeros(len(rows))
        if len(requested) == 0:
            return requested, balanced_faces
        adjustable = ()
        excess = a @ requested - b
        outward = excess > 0
        if np.any(outward) and np.any(
            excess[outward] > 32 * np.finfo(float).eps * (np.abs(a[outward]) @ requested + np.abs(b[outward]))
        ):
            self.check_policies(a, b, requested)
            # Inputs not touching a constrained stock are physical supplies;
            # their rates cannot be reduced to make allocation appear feasible.
            adjustable = adjustable_rows
            separable = self.closed_form(a, b, requested, adjustable)
            if separable is not None:
                requested = separable
                adjustable = ()
        if adjustable:
            requested = self.linear_program(a, b, requested, adjustable)
        return requested, balanced_faces

    def check_policies(self, a, b, requested):
        """Two flows that ask something and compete for one bound row that has a supply stop the
        run: a component has no allocation that shares the row between them. The answer depends
        only on the rows and on which flows request anything, so a check that passed is not
        repeated."""
        active = requested > 0
        supply = (b > 0) | ((a < 0) & active).any(axis=1)
        key = (id(a), active.tobytes(), supply.tobytes())
        if key in self._checked:
            return
        # With no incoming resource, every competing delivery has the unique rate zero.
        if np.any(supply & (((a > 0) & active).sum(axis=1) > 1)):
            raise SimulationError(
                'Competing boundary flows require one explicit common allocation policy',
                kind='method_cannot_hold',
            )
        self._checked.add(key)

    def closed_form(self, a, b, requested, adjustable):
        """The boundary LP's unique optimum when constrained stocks allocate one after another.

        A unit is one adjustable flow that asks anything. Each unit must draw on exactly one
        constrained row; it may feed others. Rows are allocated upstream first, so a downstream
        stock sees the allocated inflow; a cycle falls back to the LP. The units of a row are scaled
        alike, each to min(1, available / what the row's units ask). Serving upstream maximally also
        maximises downstream supply, so this is exactly the optimum the shared-objective LP defines.
        """
        # The units and the allocation order depend only on which flows are requested and on the
        # signs of the unit columns; both are fixed through a segment, so each plan is built once.
        key = (id(adjustable), (requested > 0).tobytes())
        units = self._units.get(key)
        if units is None:
            units = self._units[key] = [j for j in adjustable if requested[j] > 0]
        if self.served_in_full(key, units, a, b, requested):
            return requested
        # Each unit's column: its flow's column of `a`, scaled by its request (`0.0 + ...`, so a
        # negative zero reads as zero).
        matrix = 0.0 + a[:, units] * requested[units]
        signs = matrix.T
        plan_key = (key, (signs > 0).tobytes(), (signs < 0).tobytes())
        plan = self._plans.get(plan_key)
        if plan is None:
            columns = [matrix[:, k] for k in range(len(units))]
            plan = self._plans[plan_key] = self.schedule(self.plan(units, columns, len(b), len(requested)), a)
        if plan is None:
            return None
        steps, fixed, a_fixed = plan
        # The same arithmetic on the same doubles as NumPy scalars, read once as Python floats.
        columns = signs.tolist()
        requested_fixed = requested[fixed]
        fraction = [None] * len(units)
        for r, drawing, entries in steps:
            inflow = sum(-columns[k][r] * fraction[k] for k in drawing)
            available = max(0.0, float(b[r] - a_fixed[r] @ requested_fixed + inflow))
            total = sum(columns[k][r] for k in entries)
            for k in entries:
                fraction[k] = min(1.0, available / total)
        allocated = requested.copy()
        allocated[units] = requested[units] * np.array(fraction, dtype=float)
        return allocated

    def served_in_full(self, key, units, a, b, requested):
        """Whether the closed form serves every unit in full, so that its answer is the request
        itself, found with less work than the closed form: the same fractions from the same
        doubles, with no matrix of every row and unit. Its plan follows from the signs of `a` alone
        when no product of a request with a column of `a` is zero. In any other case, and when a
        unit is cut, the answer is False and the closed form does all of its work.

        In a quiet part of a run a stock rests at a bound with an inflow that equals its outflows
        but for roundoff. The test of the excess (`bound_allocation`) then comes here at each
        evaluation of the field, and each time every unit is served in full."""
        quick = self._quick.get(key)
        if quick is None:
            quick = self._quick[key] = self.quick_plan(key, units, a, len(b), len(requested))
        if not quick:
            return False
        steps, fixed, a_fixed, least = quick
        rates = requested.tolist()
        for j in units:
            if rates[j] < least:
                return False
        requested_fixed = requested[fixed]
        fraction = [None] * len(units)
        # The arithmetic of `closed_form`, on the entries of the matrix that the steps read: each is
        # 0.0 + a[r, j] * requested[j], the product of the same two doubles.
        for r, drawing, entries in steps:
            inflow = sum(-(0.0 + coefficient * rates[j]) * fraction[k] for k, j, coefficient in drawing)
            available = max(0.0, float(b[r] - a_fixed[r] @ requested_fixed + inflow))
            total = sum(0.0 + coefficient * rates[j] for _, j, coefficient in entries)
            for k, _, _ in entries:
                fraction[k] = min(1.0, available / total)
                if fraction[k] != 1.0:
                    return False
        return True

    def quick_plan(self, key, units, a, count, flows_count):
        """What `served_in_full` reads for one set of units, or False when the closed form has no
        plan for them: the steps of the plan with the entries of `a` that they read, the fixed flows
        and their columns, and the least request for which no product with an entry of `a` is
        zero."""
        # The matrix of `closed_form` for requests of 1: it has the signs of the matrix of any
        # requests above `least`, and the plan follows from the signs.
        matrix = 0.0 + a[:, units] * 1.0
        signs = matrix.T
        plan_key = (key, (signs > 0).tobytes(), (signs < 0).tobytes())
        plan = self._plans.get(plan_key)
        if plan is None:
            columns = [matrix[:, k] for k in range(len(units))]
            plan = self._plans[plan_key] = self.schedule(self.plan(units, columns, count, flows_count), a)
        if plan is None:
            return False
        steps, fixed, a_fixed = plan
        entries_of = a[:, units]
        present = np.abs(entries_of[entries_of != 0])
        least = 1e-300 / float(present.min()) if len(present) else 0.0

        def read(r, ks):
            return [(k, units[k], float(a[r, units[k]])) for k in ks]

        return (
            [(r, read(r, drawing), read(r, entries)) for r, drawing, entries in steps],
            fixed,
            a_fixed,
            least,
        )

    def plan(self, units, columns, count, flows_count):
        """The rows each unit draws on and feeds, and the upstream-first order of the rows; None
        when a unit draws on more than one row or the rows form a cycle."""
        source, rows = [], {}
        for k, column in enumerate(columns):
            positive = np.nonzero(column > 0)[0]
            if len(positive) != 1:
                return None
            source.append(int(positive[0]))
            rows.setdefault(int(positive[0]), []).append(k)
        feeds = {
            r: {source[k] for k, column in enumerate(columns) if column[r] < 0 and source[k] != r}
            for r in range(count)
        }
        order, done = [], set()
        while len(done) < count:
            ready = [r for r in range(count) if r not in done and feeds[r] <= done]
            if not ready:
                return None
            order += ready
            done |= set(ready)
        # The units feeding each row, in unit order, so its inflow sums the same terms in turn.
        drawing = {r: [k for k in range(len(units)) if columns[k][r] < 0] for r in range(count)}
        moving = set(units)
        fixed = [j for j in range(flows_count) if j not in moving]
        return rows, order, drawing, fixed

    def schedule(self, plan, a):
        """The steps of a plan (`plan`), worked out once: for each row in order, the units that feed
        it and its units; the fixed flows and their columns of `a`."""
        if plan is None:
            return None
        rows, order, drawing, fixed = plan
        steps = [(r, drawing[r], rows[r]) for r in order if r in rows]
        return steps, fixed, np.ascontiguousarray(a[:, fixed])

    def linear_program(self, a, b, requested, adjustable):
        """The rates that serve the most of what the flows ask, within the bounds.

        Physical constraints solve for u_j = rate_j/request_j, avoiding 1/request
        coefficients from vanishing tails.
        """
        scale = np.where(requested > 0, requested, 1.0)
        limits = [
            (0.0, 1.0) if j in adjustable and r > 0 else (float(r > 0), float(r > 0))
            for j, r in enumerate(requested)
        ]
        a_u = a * scale
        objective_all = -(requested > 0).astype(float)
        solved = highs.solve(objective_all, a_u, b, None, None, limits)
        if not solved.success:
            raise SimulationError(
                f'No feasible allocation at state boundary: {solved.message}', kind='sharing_failed'
            )
        return np.clip(solved.x, 0.0, 1.0) * np.where(requested > 0, requested, 0.0)

    def balance(self, state, requested, derivative, balanced_faces, active_bounds, key=None):
        """Conservative zero-face allocations can leave a sub-ulp residual that would falsely
        release the active availability bound. Balance it against an actual material leg,
        preserving the total and the exact zero face.

        The same holds for a stock that rests on its upper bound. When what comes in equals what
        goes out, the sum of its flows keeps the roundoff of its terms, of either sign. A residual
        above zero would carry the stock past its bound, however small it is, and the run would
        stop. Such a residual is no rate: it is within a few units in the last place of the flows
        that make it, as at a zero face, and it goes to the same kind of leg."""
        s = self.system
        index, definitions, legs = s.index, s.quantities, s.legs
        limit = 32 * np.finfo(float).eps
        # The faces in the order of the states, and the active upper bounds: each is kept, for the
        # set of the faces and for the active bounds (`key`: the active bounds as a frozenset, when
        # the caller has it). Most runs have no active upper bound.
        faces = frozenset(balanced_faces)
        low_in_order = self._low_rows.get(faces)
        if low_in_order is None:
            low_in_order = self._low_rows[faces] = sorted(
                (name for name in faces if name in index), key=index.__getitem__
            )
        key = frozenset(active_bounds) if key is None else key
        max_rows = self._sides.get(key)
        if max_rows is None:
            max_rows = self._sides[key] = sorted(i for i, side in key if side == 'max')
        low, high, balanced_in_order = faces, (), low_in_order
        if max_rows:
            # The stocks that rest on their upper bound, exactly.
            high = {s.state_ids[i] for i in max_rows if s.faces.at_upper(i, state[i])}
            if high:
                balanced_in_order = sorted(high.union(low_in_order), key=index.__getitem__)
        for _ in range(len(balanced_in_order)):
            changed = False
            for name in balanced_in_order:
                i = index[name]
                residual = derivative[i]
                # Most faces balance exactly; the tests that follow read nothing that this one changes.
                if residual == 0:
                    continue
                on_low = name in low and (i, 'min') in active_bounds and s.faces.at_lower(i, state[i])
                if not on_low and name not in high:
                    continue
                scale = float(s.abs_flow_matrix[i] @ requested)
                if abs(residual) > limit * scale:
                    continue
                outs, ins, external = legs[name]
                partner = next(
                    (
                        index[to]
                        for j, to in outs
                        if to
                        and requested[j] > 0
                        and (
                            residual >= 0
                            or definitions[to].kind != 'cumulative'
                            or derivative[index[to]] >= -residual
                        )
                    ),
                    None,
                )
                if partner is None:
                    partner = next(
                        (
                            index[source]
                            for j, source in ins
                            if source
                            and requested[j] > 0
                            and not s.faces.at_lower(index[source], state[index[source]])
                        ),
                        None,
                    )
                external_leg = any(requested[j] > 0 for j in external)
                if partner is None and not external_leg:
                    continue
                derivative[i] = 0.0
                if partner is not None:
                    derivative[partner] += residual
                changed = True
            if not changed:
                break
