"""A component: one connected set of stores and flows whose rates move, where the plan expects
closed forms (docs/engine/methods.md, "How the plan chooses a method").

- `Network`: what the closed forms read of a set (`continuous/kernels.py`): its stores and their
  kinds and bounds, its flows with their rates and ends, and the formulas that the rates read, with
  the values that do not move between moments as literals (`Network.of`).
- `ComponentWay`: the set as a way of a run. It is Sparse (`sparse.py`), with one difference: at the
  start of each segment, where the structure of the segment proves a closed form, the constant rates
  of `kernels.Affine` or the linear compartments of `kernels.MatrixExponential`, the segment is that
  closed form as far as the first bound that a store reaches, and no solver integrates it
  (`ComponentWay._closed`). Every other segment runs on the integration loop
  (`continuous/loop.py`), with the field, the local sharing and the events of Sparse.
"""

from __future__ import annotations

import contextlib
import copy
import math
from dataclasses import dataclass, replace

import numpy as np

from ...core.errors import ExpressionError
from ...expressions import names_in
from ..continuous import dense, loop
from ..continuous.kernels import Affine, Classifier, MatrixExponential, affine_segment, compartment_solution
from ..continuous.system import Context
from ..continuous.walk import walked
from ..failures import SimulationError
from .collections import node_of
from .plan import COMPONENT
from .sparse import Sparse


@dataclass(frozen=True)
class NetFlow:
    rate: object
    source: str | None
    target: str | None


@dataclass(frozen=True)
class NetQuantity:
    kind: str


class Network:
    """See the module. `kinds` gives each store the kind that the continuous engine reads: `stock`
    (a store with a lower bound of zero that flows draw on), `cumulative` (a store that flows only
    fill: it never falls) or `state`."""

    def __init__(self, name, names, kinds, lower, upper, flows, computed, evolving, parameters, store_names):
        self.name = name
        self.state_ids = tuple(names)
        self.index = index = {name: i for i, name in enumerate(self.state_ids)}
        self.quantities = {name: NetQuantity(kinds[name]) for name in names}
        self.lower, self.upper = np.array(lower, dtype=float), np.array(upper, dtype=float)
        self.monotone = np.array([kinds[name] == 'cumulative' for name in names], dtype=bool)
        self.flows = dict(flows)
        self.flow_ids = tuple(self.flows)
        self.computed = dict(computed)
        self.evolving = set(evolving)
        self.flow_matrix = np.zeros((len(names), len(self.flows)))
        self.legs = {name: ([], [], []) for name in names}
        self.flows_of = {name: [] for name in names}
        for key, flow in self.flows.items():
            for end in dict.fromkeys((flow.source, flow.target)):
                if end:
                    self.flows_of[end].append((key, flow))
        for j, flow in enumerate(self.flows.values()):
            source, target = flow.source, flow.target
            if source:
                self.flow_matrix[index[source], j] -= 1
                self.legs[source][0].append((j, target))
                if not target:
                    self.legs[source][2].append(j)
            if target:
                self.flow_matrix[index[target], j] += 1
                self.legs[target][1].append((j, source))
                if not source:
                    self.legs[target][2].append(j)
        self.abs_flow_matrix = np.abs(self.flow_matrix)
        # The inputs and the other values that do not move between moments, which `of` reads.
        self.parameters = tuple(parameters)
        self.zero_floor_stocks = np.array(
            [self.lower[i] == 0 and kinds[name] == 'stock' for i, name in enumerate(names)], dtype=bool
        )
        self.store_names = frozenset(store_names)
        # The names that each expression reads are found once.
        self._expanded, self._reads = {}, {}

    def of(self, numerics, units, cap, atol, slack, values):
        """The system of one run: its numerical settings, its step cap, the absolute tolerance and
        the lower slack of each store, and the values of the inputs that it reads, which its
        generated programs hold as literals."""
        own = copy.copy(self)
        own.cfg, own.units = numerics, units
        own.max_step = cap
        own.atol, own.ledger_slack = np.array(atol, dtype=float), np.array(slack, dtype=float)
        own.values = {name: values[name] for name in self.parameters}
        hidden = set(self.state_ids) | self.store_names | set(self.computed) | {'t'}
        own.known = {name: value for name, value in own.values.items() if name not in hidden}
        own.analysis = {}
        return own

    @property
    def bounds(self):
        return self.lower, self.upper, self.ledger_slack, self.atol

    # The names that an expression reads through formulas, as the continuous engine reads them.
    def read(self, name):
        """The code of a generated program of the run, `program(Y, T, S, V, R)`, that reads a name that
        is not a literal: the time T, an entry of the store S, a store of the state Y or an input of V."""
        if name == 't':
            return 'T', False
        if name in self.store_names:
            return f'S[{name!r}]', False
        if name in self.index:
            return f'Y[{self.index[name]}]', False
        if name in self.values:
            return f'V[{name!r}]', False
        return f'_missing({name!r})', True

    def expanded_frozen(self, expr):
        """The names other than formulas that an expression reads, through formulas, as one shared
        frozen set (`expanded_names`)."""
        found = self._expanded.get(expr)
        if found is None:
            found = self._expanded[expr] = walked(self._expand(expr, set()))[0]
        return found

    def expanded_names(self, expr):
        """The names other than formulas that an expression reads, through formulas: its stores,
        its inputs and the time, which is what its readers ask of it (whether it reads what moves).
        Followed with no recursion (`walk.walked`), so a chain of formulas is no limit, and each
        formula keeps its own once, shared with the formula above it where that adds none, so a
        chain costs no more than its links (re-audit 15)."""
        return set(self.expanded_frozen(expr))

    def _expand(self, expr, path):
        """The names other than formulas that `expr` reads through formulas, and whether a formula on
        the path reached itself (a plan refuses such a formula, so this is a guard), as a computation
        of `walk.walked`: each formula that it reads and that is not known yet (`_reads`) is one that
        it yields. `path` holds the formulas on the way to it, which the driver walks depth first."""
        leaves, found, cyclic = set(), [], False
        for name in names_in(expr):
            if name not in self.computed:
                leaves.add(name)
                continue
            if name in path:
                cyclic = True
                continue
            kept = self._reads.get(name)
            if kept is None:
                path.add(name)
                try:
                    kept, hit = yield self._expand(self.computed[name], path)
                finally:
                    path.discard(name)
                cyclic |= hit
                if not hit:
                    self._reads[name] = kept
            found.append(kept)
        if len(found) == 1 and leaves <= found[0]:
            return found[0], cyclic
        return frozenset(leaves.union(*found)), cyclic


@dataclass
class _Start:
    """What the closed forms read of the state at the start of a segment: the time, the levels, and the
    bounds that hold stores ({(row, 'min' or 'max')})."""

    time: float
    y: np.ndarray
    active_bounds: set


class _Rates:
    """What the closed forms read of the field of a set (`kernels`): the rate of each store at a time
    and a state, from the field of Sparse, and what each flow delivers there (`delivered`, in the
    order of the flows of the system); the values of the formulas there (`environment`)."""

    def __init__(self, way):
        self.way, self.delivered = way, None

    def environment(self, t, y):
        return self.way.context.environment(t, y, self.way.store)

    def rates(self, t, y):
        way = self.way
        change = way.field(t, y)
        self.delivered = way.last_carried[way.flow_rows].astype(float)
        return change


class ComponentWay(Sparse):
    """One connected set whose rates move, from the time `t` on (see the module): a segment from the
    present is a closed form where its structure proves one (`_closed`), and the integration loop
    with the field of Sparse integrates it where it does not."""

    method = COMPONENT
    # Its state beyond that of Sparse: what the closed forms read of the run when it was built
    # (`captured`): the values of the inputs that do not move, and the reasons of those that have none,
    # which the constructor reads again.
    saved = 'captured'
    derived = 'system context store flow_rows'

    def __init__(self, run, sets, values, t, keys, saved=None):
        super().__init__(run, sets, values, t, keys, saved)
        plan, numerics = run.plan, run.plan.numerics
        (connected,) = self.sets
        stores = list(connected.stores)
        sources = {plan.flows[flow].source for flow in connected.flows}
        sinks = {plan.flows[flow].sink for flow in connected.flows}
        kinds = {}
        for name in stores:
            if name in sinks and name not in sources:
                kinds[name] = 'cumulative'
            elif run.bounds[name][0] == 0:
                kinds[name] = 'stock'
            else:
                kinds[name] = 'state'
        flows = {
            name: NetFlow(plan.flows[name].rate, plan.flows[name].source, plan.flows[name].sink)
            for name in connected.flows
        }
        computed = {}
        for name in connected.formulas:
            if name in plan.reductions:
                try:
                    node = node_of(plan.reductions[name], run.kept_of(name))
                except ExpressionError as problem:
                    raise SimulationError(str(problem), kind='evaluation') from None
            else:
                node = plan.values[name].node
            computed[name] = node
        leaves = set()
        for flow in flows.values():
            leaves |= plan.field_inputs(plan.expansion(flow.rate)).leaves
        stepped = set(connected.stepped)
        captured = None if saved is None else saved['captured']
        if captured is None:
            known, missing = {}, {}
            for name in sorted(name for name in leaves if name not in stores and name not in stepped):
                try:
                    known[name] = run.held(name)
                except ExpressionError as problem:
                    # A value that has none now (`since(e)` before the first start): a rate fails
                    # where it reads it, on a side that it takes (`continuous/system.Formulas`).
                    missing[name] = str(problem)
        else:
            known, missing = dict(captured[0]), dict(captured[1])  # what it had (`saved.py`)
        # What it read when it was built, which holds while it lasts and a checkpoint saves.
        self.captured = (known, missing)
        parameters = sorted(known)
        network = Network(
            stores[0],
            stores,
            kinds,
            [run.bounds[name][0] for name in stores],
            [run.bounds[name][1] for name in stores],
            flows,
            computed,
            set(stores),
            parameters,
            stepped,
        )
        atol = [numerics.atol_factor * run.own_scale(name) for name in stores]
        slack = [
            a + (numerics.rtol * run.own_scale(name) if kinds[name] == 'cumulative' else 0.0)
            for a, name in zip(atol, stores)
        ]
        self.system = network.of(numerics, plan.units, run.cap, atol, slack, known)
        self.system.faces = self.faces
        self.context = Context(
            stores,
            {name: known[name] for name in parameters},
            [(name, computed[name]) for name in connected.formulas],
            plan.units,
            self.system.bounds,
            missing,
        )
        # The keyed reads by the time, which hold through the life of the set: a set whose keyed read
        # selects a value that moves runs on Sparse (`plan.connect`). One that has no value is left
        # out: a rate that reads it fails.
        self.store = {}
        for name in stepped:
            with contextlib.suppress(ExpressionError):
                self.store[name] = run.value(run.stepped_of(name).name_at(t), t)
        self.flow_rows = np.array([self.leg_rows[name] for name in self.system.flow_ids], dtype=np.int64)

    def _closed(self, until):
        """The segment from the present as far as `until` at most, where its structure proves a closed
        form (`kernels`): the constant rates of `Affine`, or the linear compartments of
        `MatrixExponential`. It ends at the first bound that a store reaches, where it puts the store
        (its contacts). None where no closed form holds: the loop integrates the segment."""
        s = self.system
        bounds = {(i, 'min') for i in np.flatnonzero(self.lower_flags).tolist()}
        bounds |= {(i, 'max') for i in np.flatnonzero(self.upper_flags).tolist()}
        start = _Start(self.t, self.y.copy(), bounds)
        rates = _Rates(self)
        descriptors = [
            ('bound', (i, bound))
            for i in range(len(self.y))
            for bound, limit in (('min', s.lower[i]), ('max', s.upper[i]))
            if math.isfinite(limit)
            and (i, bound) not in bounds
            and not (bound == 'min' and s.monotone[i] and self.y[i] >= limit)
        ]
        try:
            derivative = rates.rates(self.t, self.y)
            classifier = Classifier(s, start, rates.environment)
            exact = affine_segment(s, start, classifier, derivative, descriptors, until)
            if exact is not None:
                exact[1].leg_rates = rates.delivered
            else:
                exact, _ = compartment_solution(s, start, rates, classifier, until, descriptors)
        except ExpressionError:
            # A closed form reads a fixed part that has no value now, on a side that the rates do not
            # take (spec: a conditional evaluates only its selected side): the loop integrates it.
            return None
        if exact is None or not exact[0] > self.t:
            return None
        end, solution, targets = exact
        y = np.array(solution(end), dtype=float)
        contacts = []
        for i, limit in sorted(targets.items()):
            y[i] = limit
            contacts.append((end, i, 'lower bound' if limit == s.lower[i] else 'upper bound'))
        return loop.Step(self.t, end, solution, y, bool(contacts)), contacts

    def observe(self, t, through=None):
        """As Sparse, and a closed form starts again at each moment: its step is cut at t, and the next
        segment starts from the state there, as a run resumed from a checkpoint at t starts. So a run
        resumed at a moment gives the record of the run that never stopped, bit for bit, where its
        sets are closed forms."""
        changed = super().observe(t, through)
        pending = self.pending
        if (
            pending is not None
            and isinstance(pending.solution, (Affine, MatrixExponential))
            and pending.start < t < pending.end
        ):
            self.cut(t)
        return changed

    def _accept(self, solution, start, end):
        if not isinstance(solution, (Affine, MatrixExponential)):
            super()._accept(solution, start, end)
        elif start < end:
            if self.amounts.clocks:
                self.amounts.select_clocks(self.lower_flags.__getitem__, self.upper_flags.__getitem__)
            self.accept_amounts(start, end, self._transfer_amount(solution, start, end))

    def _transfer_amount(self, solution, start, end):
        """What the legs carry from start to end inside a step: on a closed form, the integral of its
        rates (`Affine`: the rates of its start; `MatrixExponential.amounts`)."""
        if not isinstance(solution, (Affine, MatrixExponential)):
            return super()._transfer_amount(solution, start, end)
        single = self.amounts.single
        if isinstance(solution, Affine):
            if single is not None:
                row, sign = single
                return sign * solution.slope[row] * (end - start)
            found = np.zeros(len(self.leg_rows))
            found[self.flow_rows] = solution.leg_rates * (end - start)
            return found
        before = solution.amounts(start - solution.start, single)
        after = solution.amounts(end - solution.start, single)
        if single is not None:
            return after - before
        found = np.zeros(len(self.leg_rows))
        found[self.flow_rows] = after - before
        return found

    def linear(self, store):
        """The line of a store through the next step where it is one of constant rates, else None."""
        pending = self.pending
        if pending is not None and isinstance(pending[2], Affine):
            k = self.place[store]
            return float(pending[2].initial[k]), float(pending[2].slope[k]), float(pending[2].start)
        return None

    def motion(self, weights, start, end):
        """How the sum of the stores of `weights` ({store: weight}) moves from start to end inside the
        next step (`continuous/dense.py`): a line, the closed form of compartments, or the cubic of a
        step of the solver."""
        pending = self.pending
        if pending is None or not isinstance(pending[2], (Affine, MatrixExponential)):
            return super().motion(weights, start, end)
        rows = np.array([self.place[name] for name in weights], dtype=np.int64)
        w = np.array(list(weights.values()), dtype=float)
        solution = pending[2]
        if isinstance(solution, MatrixExponential):
            return dense.of_exponential(solution, rows, w, start, end)
        rate = float(w @ solution.slope[rows])
        return replace(dense.held(solution(start)[rows], w), rate=rate, change=abs(rate) * (end - start))

    def _step_state(self, t, *, incoming=False):
        pending = self.pending
        if pending is not None and isinstance(pending[2], (Affine, MatrixExponential)) and t <= pending[0]:
            return pending[2].initial  # the state at the start of the closed form
        return super()._step_state(t, incoming=incoming)
