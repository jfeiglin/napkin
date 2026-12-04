"""The way of a connected set that a declared solver owns (spec: "An entity owns its solver",
"Solver and execution contract"), on lines.

A declared solver determines the rates of the flows that its `solve_for` names, the stored numbers
that it names and its own unknowns, and nothing else (the owner's rule after G2, docs/design/decisions.md, change 19;
spec, "Solver and execution contract": "Flows that no solver determines follow their own
endpoints"). A flow that shares a store with one of its flows is in the same calculation
(`plan.connect`), so that the books of the store still balance: the solver sees it through its
bounds and the rows that it meets (a junction passes no more than its pipes can carry), and its
claim keeps its place of local sharing, so local sharing splits what arrives. A relation or an
objective of the solver that reads such a flow is refused by name: to decide who is served, the
provider names those rates. The problem of the set at an instant is formed from the program by the
rules of the solve library (`napkin/engine/solve/`) in `former.py`.

**Between moments the answer holds** where the problem reads nothing that moves between moments:
the rates are constant and each store is a line, as on the lines (`lines.py`). A store that reaches
a bound is put on it, and the problem is solved again with its row; that is an event of the
instance, and the stores whose lines and the rates and results whose values change are a moment
when a watched condition or another set reads them (`run.next_moment`). A store at its bound whose
answer moves it away is released at once and the problem solved again without its bound
(`DeclaredWay._settled`), so that the answer is the one that holds just after the instant. A moment
that changes what the problem reads (a written input, a flow that joins or leaves, a keyed read at
its key time, a store that met a bound at the moment) builds the set again (`ways.py`), so the
problem is solved once in a round, after the stages commit, in the order of the sets' levels. A
problem equal to the one that the solver settled on last is not solved again, as the oracle caches
it; each solve is an entry `solve` of the trace, at its time and round.

A problem that reads what moves (a store of the set through a setting, a relation or a domain, or
the time) runs on `MovingDeclared`: its rates follow the state, solved at each trial state of an
integrator, in a set of any size (change 3). Each evaluation of the rates that the integrator asks for
counts against the budget of evaluations of the run (`Numerics.max_evaluations`), as an evaluation
of the rates of Component and Sparse does.

The answer is polished (`polished`): put exactly on the bounds and rows that it holds to the
library's tolerance, so that at a vertex its numbers are the vertex's, as exact arithmetic gives.
The polish, and the clip to the bounds, are candidates (`published`): one takes the solver's answer's
place only where it passes the solve's end checks and is no worse on any rank
(`solve.Answer.admits`), and the solver's checked answer is published otherwise.

One `solve.Solver` serves each declared solver for the whole run (`Ways.kept`): each solve makes a
fresh HiGHS instance from the problem, and starts from the basis of the last solve, which the solver
holds by the keys of the unknowns and rows, so members that join and leave the set join and leave the
basis. Keys are engine names: `('flow', name)`, `('value', name)`, a positive part by the text of its
node, a row by its store, endpoint, leg or relation.

A solve that cannot give the answer of the selection order (`SolveFailure`: infeasible, unbounded,
a budget exceeded, a numerical failure) stops the run there, naming the solver, the step and the
time, before a trigger or a report can read a partial answer: nothing of the failed solve is
published.
"""

from __future__ import annotations

import copy
import hashlib
import math

import numpy as np
import scipy.sparse as sp
from scipy.integrate import OdeSolution, Radau
from scipy.sparse.linalg import lsmr, splu

from ...core import expr as nodes
from ...core.errors import ExpressionError
from ...core.units import rational
from .. import departure
from ..allocation import StockFaces
from ..continuous import dense, integrate, rate_guard
from ..continuous.transfers import (
    HeldAmounts,
    MovingAmounts,
    certified_amount,
    clock_primitive,
    polynomial_amount,
)
from ..failures import SimulationError
from ..numerics import ANSWER_CHECK, HIGHS_FEASIBILITY, POLISH_ON_BOUND
from ..solve import FLOW, SolveFailure, Solver
from ..solve.scaled import served_rows
from .contacts import continued_lines, put_bounds, put_lines
from .former import Former, _relations
from .lines import LineState
from .network import (
    BACKWARD,
    DIRECT,
    IN,
    LEG,
    LEGS,
    OUT,
    network_of,
    paired_rates,
)
from .plan import DECLARED, FORMULA, MOVING_DECLARED, RATE
from .reads import lazily
from .record import fitted
from .region import Region, key_surfaces
from .way import MovingTransfers, Way


class _ChangingRow(Exception):
    """A bound on a proposed change cannot be isolated on the accepted interval."""


class DeclaredWay(Way):
    """One connected set of a declared solver, as a way of a run (`ways.py`), from the time `t` on
    (see the module). Its rates hold between its events, unless its problem moves (`moves`)."""

    method = DECLARED
    _last_reads = None  # the branch inputs of the last answer that the trace holds (`_trace_answer`)
    _departure_check = None  # the last recheck of a departure, by its arrays (`_refined_answer`)
    lines = None  # the lines of its stores, while its problem holds (`LineState`)
    # Its state (`Way.state`): the lines of its stores (`LineState`, whose values where they start are
    # the values of the arguments), its answer and the requests of its problem; `restored` makes the
    # rates that its lines carry again.
    saved = 'lines.since lines.slope lines.version lines.due value results former.requests alive amounts'
    derived = (
        't0 sets keys key connected plan run recorder declared stores net recorded former leg_rows flows '
        'y lines place row lower upper faces carried _last_reads _departure_check'
    )

    def __init__(self, run, sets, values, t, keys, saved=None):
        (connected,) = self.sets = list(sets)
        plan = self.plan = run.plan
        self.run, self.key, self.keys, self.connected = run, keys[0], list(keys), connected
        self.t0 = float(t)
        self.recorder = run.recorder
        self.declared = plan.solvers[connected.solver]
        stores = list(connected.stores)
        self.net, connections, self.recorded = network_of(run, [connected], stores)
        self.former = Former(run, connected, self.net, connections)
        self.leg_rows = {c.name: k for k, c in enumerate(connections)}
        if not self.moves:
            self.amounts = HeldAmounts(t, len(connections))
            self.carried = np.zeros(len(connections))
        self.stores, self.flows = stores, list(self.net.flows)
        self.place = {name: s for s, name in enumerate(stores)}
        self.row = {name: f for f, name in enumerate(self.flows)}
        self.y = np.array([float(values[name]) for name in stores])
        if not self.moves:
            self.lines = LineState(self.y, np.full(len(stores), self.t0))
        self.lower = np.array([run.bounds[name][0] for name in stores])
        self.upper = np.array([run.bounds[name][1] for name in stores])
        self.faces = StockFaces.of(run, stores, self.lower, self.upper)
        self.value = np.zeros(len(self.flows))
        self.results = {}
        self.alive = True
        tolerance = run.recorder.tolerance
        factor = plan.numerics.atol_factor
        for name in connected.results:
            tolerance.setdefault(name, factor * run.own_scale(name))

    def restored(self):
        """Held rates carry the physical rates of the saved answer again."""
        if not self.moves:
            self.carried = self.physical_rates(self.value)

    # ---- solving ------------------------------------------------------------------------------------

    def answer(self, t, lower, upper):
        """The answer of the problem at time t with the stores flagged on their bounds: (the value of
        each flow, {result: value}). A problem equal to the one that the solver answered last is not
        solved again. Used at the trial states of a moving set (`MovingDeclared`), which traces its
        own solves."""
        problem, arrays, signature = self._formed(t, lower, upper)
        last = self.run.ways.last.get(self.declared.id)
        if last is not None and last[0] == signature:
            return self._values(arrays, last[1])
        x = self._solved(t, problem, arrays)
        self.run.ways.last[self.declared.id] = (signature, x)
        return self._values(arrays, x)

    def _formed(self, t, lower, upper):
        """(the problem at time t with the stores flagged on their bounds, its arrays, its digest)."""
        problem = self._problem(t, lower, upper)
        arrays = problem.arrays()
        return problem, arrays, _signature(arrays)  # a digest: a checkpoint holds it as data (`saved.py`)

    def _problem(self, t, lower, upper):
        """The problem at time t with the stores flagged on their bounds (`Former.problem`). A value
        that cannot be evaluated, and a problem that the builder refuses, stop the run with a kind."""
        declared = self.declared
        try:
            return self.former.problem(t, lower, upper)
        except ExpressionError as problem:
            raise SimulationError(
                f'{problem} [the solver {declared.id}, t = {t:g} h]', kind='evaluation'
            ) from None
        except ValueError as problem:
            raise SimulationError(
                f'the solver {declared.id} at t = {t:g} h: {problem}', kind='solve_refused'
            ) from None

    def _solved(self, t, problem, arrays):
        """The polished answer of a problem by the selection order, on the solver that the run keeps."""
        run, declared = self.run, self.declared
        kept = run.ways.kept.get(declared.id)
        if kept is None:
            kept = run.ways.kept[declared.id] = Solver(self.plan.configuration.budgets)
        try:
            found = kept.solve(problem)
        except SolveFailure as failure:
            raise SimulationError(
                f'the solver {declared.id} cannot answer at t = {t:g} h: {failure}', kind='solve_failed'
            ) from None
        return published(arrays, found)

    def _values(self, arrays, x):
        """(the value of each flow, {result: value}) of an answer. The unknowns of a problem do not
        depend on the flags of its stores, so an answer serves each problem of the instant."""
        at = {key: j for j, key in enumerate(arrays.keys)}
        flows = np.array([x[at[('flow', flow)]] for flow in self.flows], dtype=float)
        return flows, {name: float(x[at[('value', name)]]) for name in self.connected.results}

    def _publish(self, t, flows, results):
        """The answer of a solve at time t becomes the present; gives the names of the rates and the
        results whose values changed."""
        changed = []
        for f, found in enumerate(flows.tolist()):
            if found != self.value[f] or t == self.t0:
                self.value[f] = found
                self.recorder.add(self.recorded[f], t, found, 0.0)
                changed.append(self.recorded[f])
        for name, found in results.items():
            if found != self.results.get(name):
                self.results[name] = found
                self.recorder.add(name, t, found, 0.0)
                changed.append(name)
        return changed

    def _solve(self, t, forced):
        """Solve from the incoming levels and start the lines on the faces the solution retained."""
        values = self.lines.values(t)
        answer, low, high = self._settled(t, *self.faces.flags(values))
        changed = self._publish(t, *answer)
        return self._lines(t, low, high, forced), changed

    def _trace_answer(self, t, *, solved):
        """Keep the branch inputs of committed answers, including a change that reuses the same LP."""
        declared = self.declared
        if self.former.conditional:
            reads = tuple(sorted(self.former.consulted))
            if not solved and self._last_reads is None:
                # A rebuilt way may reuse a checkpoint's answer at its first instant.
                self._last_reads = next(
                    (
                        entry.detail('reads')
                        for entry in reversed(self.recorder.trace)
                        if entry.kind in ('solve', 'solver_reads')
                        and entry.part == declared.origin
                        and entry.owner == declared.member
                    ),
                    None,
                )
            if solved or self._last_reads != reads:
                kind = 'solve' if solved else 'solver_reads'
                self.recorder.entry(t, kind, declared.origin, declared.member, reads=reads)
            self._last_reads = reads
        elif solved:
            self.recorder.entry(t, 'solve', declared.origin, declared.member)

    def _settled(self, t, low, high):
        """The answer at time t with the stores flagged on their bounds (`low`, `high`) where it holds
        them there: a store on one bound that the answer moves off is released, and the problem is
        solved again without that bound, until the flags stay. The answer is then the one that holds
        just after t, whatever moments other sets have, as the oracle's (`tests/reference/network.py`,
        `solve`); it matters where a claim's level reads the bound (`network.supply_depths`). Where the
        answer with a released store free moves it back past its bound, no answer holds just after t,
        and the run stops by name (docs/design/decisions.md, change 10: a run that cannot answer stops with a named
        failure), as local sharing does (`network.Instant.settle`).

        The solver keeps the problem that it settled on and its answer (`Ways.last`), which serve
        again, unsolved, where the problem is that one, as formed or with the bounds released that
        the kept answer moves off. A solve that runs is traced once, as one of the run's. Gives
        the answer (flows, results) and the lower and upper faces retained by that answer."""
        ways, sid = self.run.ways, self.declared.id
        problem, arrays, signature = self._formed(t, low, high)
        last = ways.last.get(sid)
        # A kept answer of other unknowns (a flow joined or left since) answers no problem here.
        if last is not None and len(last[1]) == len(arrays.keys):
            answer = self._values(arrays, last[1])
            leaving = self._moved(answer[0], low ^ high, low, inward=True)
            if last[0] == signature:
                self._trace_answer(t, solved=False)
                return answer, low & ~leaving, high & ~leaving
            if leaving.any() and self._formed(t, low & ~leaving, high & ~leaving)[2] == last[0]:
                self._trace_answer(t, solved=False)
                return answer, low & ~leaving, high & ~leaving
        x = self._solved(t, problem, arrays)
        # The release rule of every method (`departure.settle`), with the problem formed and solved
        # again whenever the flags change. A store on both of its bounds stays there.
        pinned = low & high
        solved = {'flags': (low.copy(), high.copy()), 'answer': (signature, x, self._values(arrays, x))}

        def nets(one_low, one_high, watched):
            full_low, full_high = one_low | pinned, one_high | pinned
            flags = solved['flags']
            if not (np.array_equal(full_low, flags[0]) and np.array_equal(full_high, flags[1])):
                again = self._formed(t, full_low, full_high)
                found = self._solved(t, again[0], again[1])
                solved['flags'] = (full_low.copy(), full_high.copy())
                solved['answer'] = (again[2], found, self._values(again[1], found))
            return self._face_rates(solved['answer'][2][0], watched, publish=True)

        one_low, one_high = departure.settle(
            low & ~pinned, high & ~pinned, nets, lambda i: self.stores[i], *self._who()
        )
        low, high = one_low | pinned, one_high | pinned
        signature, x, (flows, results) = solved['answer']
        ways.last[sid] = (signature, x)
        self._trace_answer(t, solved=True)
        return (flows, results), low, high

    def _who(self):
        """The words of this solver in the failure of `departure.settle`."""
        return f'the solver {self.declared.id} has no answer that holds', 'its answer'

    def _moved(self, flows, stores, low, inward):
        """The flags of the stores of `stores` (each on its lower bound where `low` holds, else on its
        upper) that the values of the flows move off their bound (`inward`) or past it, by more than
        the common departure margin on total traffic."""
        if not stores.any():
            return stores
        net = self._face_rates(flows, stores, publish=True)
        off = np.where(low, net, -net)
        return stores & (off > 0 if inward else off < 0)

    def _face_rates(self, flows, held, requests=None, *, publish=False):
        """The signed rate allowed to take each stock away from a held face."""
        requests = self.former.requests if requests is None else requests
        carried = self.physical_rates(flows, requests)
        inward, outward = self._totals(carried)
        delta, traffic = inward - outward, inward + outward
        ends = self.net.ends

        def terms(i):
            return carried[ends[IN].of(i)], carried[ends[OUT].of(i)]

        result = departure.rates(delta, traffic, held, terms)
        # Only a small difference of opposing measured legs needs a second solve.
        # A value taken directly from an authored request or hard bound is known.
        candidates = (
            held & (self.lower != self.upper) & (traffic > 0) & (np.abs(delta) <= HIGHS_FEASIBILITY * traffic)
        )
        compared = None
        for i in np.flatnonzero(candidates).tolist():
            legs = np.concatenate((ends[IN].of(i), ends[OUT].of(i)))
            if (self.net.roles[legs] == DIRECT).all() and np.array_equal(carried[legs], requests[legs]):
                continue
            arrays = self.former.problem_.arrays()
            positions = [self.former.cols[self.recorded[self.net.of[c]]] for c in legs]
            if (
                all(
                    self.net.roles[c] == DIRECT
                    and carried[c] in (arrays.target[j], arrays.lower[j], arrays.upper[j])
                    for c, j in zip(legs, positions)
                )
                or _paired_answer(arrays) is not None
            ):
                continue
            if compared is None:
                compared = self._refined_answer(arrays, requests)
            incoming, outgoing = terms(i)
            # Disagreement between the installed solve and the independent, polished
            # solve measures the local error. Each measured coordinate still rounds once.
            error = (
                sum(max(abs(carried[c] - compared[c]), math.ulp(float(carried[c]))) for c in legs)
                if compared is not None
                else float(traffic[i])
            )
            result[i], unresolved = departure.refined(incoming, outgoing, error)
            if unresolved and publish:
                departure.record_tie(
                    self.recorder, self.former.t, self.stores[i], delta[i], traffic[i], error
                )
        return result

    def placement_rows(self, name):
        """Hard relation identities shared by proposed changes on this physical leg."""
        former = self.former
        if not hasattr(former, 'cols'):
            self._problem(self.run.now, *self.faces.flags(self.y))
        rows = getattr(former, 'hard_incidence', None)
        if rows is None:
            rows = former.hard_incidence = {}

            def columns(terms):
                for j in terms:
                    if j >= 0:
                        yield j
                    else:
                        yield from columns(former.pending[-j - 1][1].terms)

            for key, terms, _, _ in former.rows:
                if key[0] == 'relation':
                    for j in set(columns(terms)):
                        rows.setdefault(j, []).append(('relation', self.declared.id, key))
        f = self.net.of[self.leg_rows[name]]
        return rows.get(former.cols[former._flow_name(int(f))], ())

    def placement_relation(self, changes, t, *, rates=False, interval=None):
        """Check the proposed physical incidence against the declared hard rows. An
        equality permits only changes in its null space. Inequalities have the slack
        of the accepted interval; a moving row is checked on its incoming allocation."""
        if not self.declared.constraints:
            return None
        former, net = self.former, self.net
        if not hasattr(former, 'cols'):
            self._problem(t, *self.faces.flags(self.y))
        columns = {}
        for name, delta in changes.items():
            c = self.leg_rows[name]
            f = net.of[c]
            column = former.cols[former._flow_name(int(f))]
            role = net.roles[c]
            if role == LEG:
                fraction = None
                for other in net.conns.of(f):
                    request = former.requests[other]
                    value = changes.get(net.connections[other], 0)
                    if not request:
                        if value:
                            return self.flows[f]
                        continue
                    part = value / rational(request)
                    if fraction is not None and part != fraction:
                        return self.flows[f]
                    fraction = part
                columns[column] = fraction or 0
            else:
                columns[column] = columns.get(column, 0) + (delta if role != BACKWARD else -delta)
        for key, terms, lower, upper in former.rows:
            if key[0] != 'relation':
                continue
            if not rates and self.moves and any(j in columns for j in terms):
                origin = key[1]
                source = dict(self.declared.constraints)[origin]
                dependency = self.plan.field_inputs(self.plan.expansion(source))
                if dependency.time or not dependency.leaves.isdisjoint(self.place):
                    start = self.amounts.through
                    if not self._moving_relation(key, source, columns, terms, start, t):
                        return origin
                    if (
                        interval is not None
                        and interval.start > start
                        and not self._moving_relation(key, source, columns, terms, interval.start, t)
                    ):
                        return origin
                    continue
            delta = sum(rational(coef) * columns[j] for j, coef in terms.items() if j in columns)
            if not delta:
                continue
            if lower == upper:
                return key[1]
            if (delta < 0 and not math.isfinite(lower)) or (delta > 0 and not math.isfinite(upper)):
                continue
            arrays = former.problem_.arrays()
            starts = [self.t0]
            if interval is not None and interval.start > self.t0:
                starts.append(interval.start)
            for start in starts:
                duration = 1 if rates else rational(t) - rational(start)
                value = 0
                for j, coefficient in terms.items():
                    kind, name = arrays.keys[j][:2]
                    if kind == 'flow':
                        f = self.row[name]
                        if rates or net.kinds[f] == LEGS:
                            amount = rational(self.value[f]) * duration
                        else:
                            amount = 0
                            for c in net.conns.of(f):
                                flow_name = net.connections[c]
                                gross = self.raw_transferred(flow_name, t)
                                if start != self.t0:
                                    gross -= self.raw_transferred(flow_name, start)
                                amount += gross * (-1 if net.roles[c] == BACKWARD else 1)
                    elif kind == 'value' and name in self.results:
                        amount = rational(self.results[name]) * duration
                    else:
                        return key[1]
                    value += rational(coefficient) * amount
                if (delta > 0 and value + delta > rational(upper) * duration) or (
                    delta < 0 and value + delta < rational(lower) * duration
                ):
                    return key[1]
        return None

    def _moving_relation(self, key, node, changes, terms, start, end):
        """Integrate a hard row over the same accepted interval as the proposed leg
        posting. Solve the row for an affected flow and integrate its actual limit.
        A second changed flow contributes its mean adjustment over that prefix."""
        if start >= end:
            return False
        changed = [j for j in terms if changes.get(j)]
        if not changed:
            return True
        pivot = max(changed, key=lambda j: abs(terms[j]))
        variables = self.former.problem_.keys
        if variables[pivot][0] != 'flow':
            return False
        flow = self.row[variables[pivot][1]]
        if self.net.kinds[flow] == LEGS:
            return False  # proportional legs already require their common fraction
        duration = rational(end) - rational(start)
        # The independent reader uses the same active expression branches and column
        # numbering as the incoming solve. Its symbolic caches never touch that solve.
        reader = copy.copy(self.former)
        sign = 1 if terms[pivot] > 0 else -1
        equality = self.former.rows and any(
            item == key and lower == upper for item, _, lower, upper in self.former.rows
        )

        def bound(at):
            reader.t, reader._names = at, {}
            reader.convex, reader.parts, reader.pending = set(), {}, []
            found = [item for item in _relations(reader.value(node), key[1]) if item[2] == key[2:-1]]
            if len(found) <= key[-1]:
                raise _ChangingRow
            affine, _, _ = found[key[-1]]
            coefficient = affine.terms.get(pivot, 0.0)
            if coefficient * sign <= 0 or any(j < 0 for j in affine.terms):
                raise _ChangingRow
            other = -affine.constant
            if len(affine.terms) > 1:
                flows, results, *_ = self._at(at, self._state(at))
                for j, factor in affine.terms.items():
                    if j != pivot:
                        kind, name = variables[j][:2]
                        value = flows[self.row[name]] if kind == 'flow' else results[name]
                        other -= factor * (value + float(changes.get(j, 0) / duration))
            return other / coefficient

        primitive = None
        if isinstance(node, nodes.Compare) and len(node.operands) == 2:
            for subject, threshold in (node.operands, node.operands[::-1]):
                if isinstance(subject, nodes.Ref) and reader.cols.get(subject.name) == pivot:
                    primitive = clock_primitive(threshold, self.plan)
                    break
        if primitive is None:
            try:
                limit = certified_amount(
                    bound,
                    start,
                    end,
                    f'{key[1]}: cannot certify the integrated hard relation',
                    self.breaks(start, end),
                )
            except _ChangingRow:
                return False
        else:
            limit = polynomial_amount(primitive, start, end)
        actual = sum(
            (
                self.raw_transferred(self.net.connections[c], end)
                - self.raw_transferred(self.net.connections[c], start)
            )
            * (-1 if self.net.roles[c] == BACKWARD else 1)
            for c in self.net.conns.of(flow)
        )
        proposed = actual + changes[pivot]
        return proposed == limit if equality else sign * proposed <= sign * limit

    def _physical_face_net(self, s, rates):
        """Return the physical drift when leveling the books would break a hard flow rule."""
        return self.run.stock_state.physical_face_net(self, s, rates)

    def _refined_answer(self, arrays, requests):
        """Recheck a cancellation-sensitive rate with a fresh basis and the published rank polish."""
        signature = _signature(arrays)
        cached = self._departure_check
        if cached is None or cached[0] != signature:
            try:
                found = Solver(self.plan.configuration.budgets).solve(self.former.problem_)
            except SolveFailure:
                rates = None
            else:
                x = published(arrays, found)
                value = arrays.A @ x
                error = HIGHS_FEASIBILITY * (abs(arrays.A) @ np.abs(x))
                equal = arrays.row_lower == arrays.row_upper
                authored = np.array([key[0] == 'relation' for key in arrays.row_keys], dtype=bool)
                low = authored & (np.abs(value - arrays.row_lower) <= error)
                high = authored & (np.abs(value - arrays.row_upper) <= error)
                active = equal | low | high
                if active.any():
                    # Refine the equalities and near-active authored constraints. A
                    # candidate is usable only if it also preserves every ranked optimum.
                    hard = arrays.A[active]
                    target = np.where(equal | high, arrays.row_upper, arrays.row_lower)
                    residual = target[active] - hard @ x
                    correction = lsmr(hard, residual, atol=np.finfo(float).eps, btol=np.finfo(float).eps)[0]
                    candidate = x + correction
                    if found.admits(candidate):
                        x = candidate
                flows, _ = self._values(arrays, x)
                rates = self.physical_rates(flows, requests)
            self._departure_check = signature, rates
        return self._departure_check[1]

    def physical_rates(self, flows, requests=None):
        """The nonnegative rate on each directed connection in an actual allocation."""
        requests = self.former.requests if requests is None else requests
        return self.net.carried(flows, _Asked(requests))

    def _through(self, flows, requests=None):
        """(what flows into each store, what flows out of it) from the values of the flows."""
        return self._totals(self.physical_rates(flows, requests))

    def _totals(self, rate):
        net = self.net
        inflow = np.array([rate[net.ends[IN].of(s)].sum() for s in range(len(self.stores))])
        outflow = np.array([rate[net.ends[OUT].of(s)].sum() for s in range(len(self.stores))])
        return inflow, outflow

    def _lines(self, t, held_low, held_high, forced):
        """Start again the line of each store whose rate changed (or that is `forced`: the indices of
        stores that were put on a bound), from its value at t; gives the stores whose lines changed."""
        net, lines = self.net, self.lines
        rate = self.physical_rates(self.value)
        for row in np.flatnonzero(self.carried != rate):
            self.amounts.change(row, t, self.carried[row])
        self.carried = rate
        changed = []
        changed_faces = {}
        for s, store in enumerate(self.stores):
            inflow = float(rate[net.ends[IN].of(s)].sum())
            outflow = float(rate[net.ends[OUT].of(s)].sum())
            slope = inflow - outflow
            value = float(lines.value(s, t))
            low, high = self.faces.at_lower(s, value), self.faces.at_upper(s, value)
            if held_low[s] and held_high[s]:
                # The hard incidence row of a zero-width stock is an equality.
                slope = 0.0
            elif held_low[s] or held_high[s]:
                if (low and slope < 0) or (high and slope > 0):
                    selected = np.zeros(len(self.stores), dtype=bool)
                    selected[s] = True
                    if self._face_rates(self.value, selected, publish=True)[s]:
                        raise SimulationError(
                            f'{store}: the solver {self.declared.id} moves it past its bound at {t:g} h',
                            kind='past_bound',
                        )
                if inflow and outflow:
                    slope = self._physical_face_net(s, rate)
            if (held_low[s] or held_high[s]) and inflow and outflow:
                changed_faces[s] = OUT if low else IN
            elif self.resting_rates is not None and s in self.resting_rates.sides:
                changed_faces[s] = None
            if slope == lines.slope[s] and s not in forced:
                continue
            if t > self.t0 and slope == 0 and s not in forced:
                value = float(self.run.stock_balance(store, t))
            lines.start(s, value, t, slope)
            self.recorder.add(store, t, value, slope)
            changed.append(store)
            reach = self.faces.contact(s, value, slope, t, self.stores[s])
            if reach <= self.run.clock.apart(self.plan.horizon):
                lines.reaches(s, reach)
        self.balance_rates(changed_faces, rate, t)
        return changed

    # ---- the interface of a way (`ways.py`) --------------------------------------------------------

    def begin(self):
        """Solve at the start of the instance, and start each store's line."""
        self._solve(self.t0, forced=range(len(self.stores)))

    def retire(self, key):
        """The set leaves its instance: nothing of it moves from now on."""
        self.alive = False
        if self.lines is not None:
            self.lines.end()

    def _transferred(self, name, t):
        if t > self.run.now:
            raise ValueError('transfer requested outside the accepted interval')
        row = self.leg_rows[name]
        return self.amounts.amount(row, t, self.carried[row])

    def level_at(self, name, t):
        """The value of a store on its line at time t, or of a result."""
        s = self.place.get(name)
        if s is None:
            return self.results[name]
        return float(self.lines.value(s, t))

    def rate_at(self, name, t):
        """What the solver gives of a flow: its actual rate, a route's signed rate, or a served
        fraction."""
        return float(self.value[self.row[name.rsplit('.', 1)[0]]])

    def linear(self, store):
        """The line of a store: (value, rate, since)."""
        return self.lines.line(self.place[store])

    def peek(self):
        """The time at which the next line reaches its bound, or inf."""
        return self.lines.peek()

    def timing_events(self, through):
        """The bound contacts of the current lines, including coincident contacts."""
        for at, s, kind in self.lines.contacts(through):
            yield at, self.stores[s], kind

    def _published(self, flows, results, requests):
        values = dict(zip(self.recorded, map(float, flows), strict=True))
        values.update(results)
        if self.net.plain:
            return values
        carried = self.physical_rates(flows, requests)
        values.update(
            (f'{c.name}.actual_rate', float(rate))
            for c, rate in zip(self.former.connections, carried, strict=True)
            if c.name not in self.row
        )
        return values

    def answers_at(self, t, incoming, flows):
        """The flow values, carried leg rates and results of the current sharing."""
        return self._published(self.value, self.results, self.former.requests)

    def step(self, levels=()):
        """The next lines that reach their bounds: the stores are put on them, and the problem is
        solved again. Gives the stores whose lines and the rates and results whose values change."""
        reach = self.peek()
        self.run.now = reach
        met = [self.place[name] for name in put_lines(self, reach, reach)]
        if levels:
            met.extend(continued_lines(self, levels, reach))
        stores, changed = self._solve(reach, forced=met)
        return stores, changed, True

    def snap(self, t=None, through=None):
        """The next lines reach their bounds at the time of a moment: the stores are put on them, and
        the moment's settling solves the set again (`ways.py`). Gives the stores, as what changed and
        as what met its bound."""
        at = self.peek() if t is None else t
        stores = put_lines(self, at, at if through is None else through)
        return stores, stores

    def cut(self, t):
        """Nothing to commit: a line holds to its next event."""


class Segment:
    """A segment of a moving set: from `start` to `end`, its dense output (`state(t)`), the store
    contacts on its final accepted step (empty at the end of the window), and whether it is plain: one that ends at
    no event before the end of the window, at the last time that answers before a failure."""

    def __init__(self, start, end, solution, event, plain=False, openings=None):
        self.start, self.end, self.solution, self.event = start, end, solution, event
        self.plain = plain
        # The balances of the stores at the start of a held problem's segment, which its history opens
        # with: read when the segment is made, while the ledger stands there (`MovingDeclared._pieces`).
        self.openings = openings

    def due(self, through):
        """Contacts on the last trial step in the settled instant's time band."""
        return [event for event in self.event or () if event[0] <= through]


class MovingDeclared(MovingTransfers, DeclaredWay):
    """A declared solver's set whose problem reads what moves between moments: a store of the set,
    through a request, a capacity, a relation or a domain, or the time. Its rates follow the state, as
    every rate that reads a moving quantity does (spec, "A rate can follow a moving quantity"; D3):
    SciPy's Radau integrates its stores, and the rates at each trial state of a step are the answer
    of the selection order there, solved on the solver's kept instance and not traced (spec,
    "Rounds": evaluations at trial states are separate from the once-in-a-round rule). A segment is
    Radau's steps (`_next`) from one event to the next. A trial state is read within the stores'
    bounds (a store that the integrator puts a tolerance past a bound is at its bound: `_held`). The
    flags of the bounds hold through a segment, and a store held on a bound stays on it; a segment
    ends where a store reaches a bound or where the answer would move a store held on a bound off it,
    and where a physical comparison changes branch. Each contact is located on the incoming dense
    trajectory (`_events`), and the problem
    is solved there with the new flags (a traced solve). A failure of an evaluation is placed at its
    time: the steps are made again shorter, halving, until the failure lies within the crossing
    tolerance of the last step that answered, where the run stops with the record to then (`_next`).
    Its pieces are fitted to each segment (`record.fitted`): the stores from the integrator's dense
    output, the rates and the results from solves at the fitted times.

    Each evaluation of the rates is a whole solve, and Radau's Jacobian by differences costs one for
    each store, so a step costs a few solves times the stores. A set of any size runs (change 3): each
    evaluation of the rates that the integrator asks for counts against the run's budget of
    evaluations (`Numerics.max_evaluations`, `_integrated_rates`), and a run that needs more stops by
    name (`evaluation_budget`).
    It never holds a moving rate at its value of the last moment (D3: a large valid model may stop
    with an explicit failure of time; it never freezes a moving rate).

    A request below zero at a trial state counts as zero, and stops nothing; the step tests the
    requests at the state that it accepts (`_test_requests`), by the rule of their sign
    (`engine.requests`)."""

    method = MOVING_DECLARED
    samples_at_opening = True
    # Its state (`Way.state`): the time and the flags of its stores, its budget of evaluations, and the
    # branches and keyed rows of its region, which `restored` installs again.
    saved = 'time evaluations low high region.signs region.rows held_comparisons'
    derived = (
        'region switch_layers switch_origins held_problem atol step_atol rtol cap_turns prefix snapped '
        'failed trial _cache'
    )

    def __init__(self, run, sets, values, t, keys, saved=None):
        super().__init__(run, sets, values, t, keys, saved)
        self.evaluations = 0  # the evaluations that the integrator asked for (`_integrated_rates`)
        self.time = self.t0
        self.held_comparisons = None
        self.low, self.high = self.faces.flags(self.y)
        self.pending = self.prefix = None
        self.snapped = False  # wait at the moment until the other ways have arrived
        self.failed = None  # the time and state of the last evaluation that failed (`_at`)
        self.trial = None
        self._cache = {}
        numerics = self.plan.numerics
        # Radau already scales its relative term with the current inventory. The absolute
        # floor belongs to the unit and must be the same when this instance is restored.
        self.atol = np.array([run.amount_tolerance(name) for name in self.stores])
        self.amounts = MovingAmounts(len(self.leg_rows), t, None)
        self.amounts.clock_legs(self.leg_rows, self.place, self.plan, run.env)
        self.single_donor(values)
        leg_scales = self.amounts.tolerances(run, (f'{name}.actual_rate' for name in self.leg_rows))
        self.step_atol = np.concatenate((self.atol, leg_scales))
        self.rtol = numerics.rtol
        settings = {
            flow: list(map(nodes.ref, self.plan.settings_of(self.plan.flows[flow]))) for flow in self.flows
        }
        fields = [node for group in settings.values() for node in group]
        sources = self.declared.nodes(self.plan) + fields
        dependencies = self.plan.field_inputs(
            self.plan.expansion_of({name for node in sources for name in nodes.names(node)})
        )
        ceilings = []
        for _, constraint in self.declared.constraints:
            if isinstance(constraint, nodes.Compare) and len(constraint.operands) == 2:
                for subject, threshold in (constraint.operands, constraint.operands[::-1]):
                    if isinstance(subject, nodes.Ref) and subject.name.endswith('.actual_rate'):
                        flow = self.plan.flows.get(subject.name.removesuffix('.actual_rate'))
                        if flow is not None and flow.kind == 'directed':
                            ceilings.append((flow.request, threshold))
        self.cap_turns = self.capacity_turns(ceilings) if dependencies.time else ()
        self.held_problem = not (
            dependencies.time
            or dependencies.stepped
            or self.connected.rates
            or not dependencies.leaves.isdisjoint(self.plan.moving)
        )
        if self.held_problem:
            self.donor = None
        formulas = {
            name: value.node
            for name in dependencies.formulas | {node.name for node in fields}
            if (value := self.plan.values.get(name)) is not None and value.kind in (FORMULA, RATE)
        }

        def moving(node):
            expansion = self.plan.field_inputs(self.plan.expansion(node))
            return expansion.time or not expansion.leaves.isdisjoint(self.place)

        surfaces = [
            pair
            for pair in integrate.surfaces_of(sources, formulas, moving)
            if not any(self.former._symbolic(node) for node in pair)
        ]
        lookups = key_surfaces(
            self.plan, dependencies.formulas | dependencies.stepped | dependencies.leaves, moving, formulas
        )
        defined = self.former.region.defined if self.former.region is not None else ()
        self.region = Region(surfaces, lookups, defined)
        self.switch_layers = integrate.switch_layers(self.region.surfaces, formulas)
        if defined:
            self.former.region = self.region
        self.switch_origins = integrate.flow_switches(settings.items(), formulas, moving)

    def restored(self):
        """The region installs its saved branches and keyed rows again, and the former reads them."""
        super().restored()
        self.region.set(self.region.signs, self.region.rows)
        self.former.region = self.region

    # ---- rates at a state ----------------------------------------------------------------------

    def _side(self, t, y):
        """Read switch operands and their scales in one physical trial state."""
        trial = self._held(y)

        def read(name):
            return self.run.in_region(name, t, self.region)

        def operand(node):
            self.trial = trial
            try:
                return lazily(self.region.expression(node), read, self.plan.units, t)
            finally:
                self.trial = None

        return operand

    def _select(self, t, contacted):
        """Install the shared outgoing branches using the solver's physical velocity."""
        region = self.region
        self.held_comparisons = None
        if not region.surfaces:
            return
        self.former.region = region
        region.set({}, {})
        self._cache.clear()

        side = self._side(t, self.y)

        def choose(signs):
            region.set(signs, region.selected_rows(self.run, signs, side))
            self._cache.clear()

        def reversal(name):
            raise SimulationError(integrate.stopped(t, integrate.reversal_reason(name)), kind='chattering')

        _, _, _, self.held_comparisons = integrate.far_sides(
            region.surfaces,
            self.switch_layers,
            t,
            self.y,
            self.place,
            (self.lower, self.upper),
            self._side,
            self.run.triggers.moving_reads,
            self._branch_rates,
            choose,
            self.plan.units.comparisons,
            physical=self._derivative,
            held=lambda i: self.low[i] or self.high[i],
            reversal=reversal,
            contacted=contacted,
            consumed=contacted,
            stock_at=self.run.stock_state.point,
        )
        if region.lookups:
            rows, ranks = region.rank_members(
                self.run,
                region.signs,
                t,
                self.y,
                self._side,
                self._branch_rates,
                self.place,
                self.run.triggers.moving_reads,
                contacted,
            )
            region.set(region.signs | ranks, rows)
            self._cache.clear()

    def answers_at(self, t, incoming, flows):
        """Publish every result of one trial answer, including the requests carried by its legs."""
        if self.pending is None:
            return super().answers_at(t, incoming, flows)
        # Prepare the fit before the stages change any inputs. Commit it only after the
        # entire incoming answer succeeds, including the solve at the endpoint.
        pieces = list(self._pieces(t)) if incoming and t > self.pending.start else None
        answer = self._at(t, self._state(t))
        if pieces is not None:
            self.prefix = t, pieces, answer
        flows, results, _, requests = answer
        return self._published(flows, results, requests)

    def _held(self, y):
        """A state within the stores' bounds, preserving the accepted coordinates of held stores: what the
        problem reads at a trial state, which the integrator may put a tolerance past a bound that a
        store reaches in the step (the step then ends there, `_event`)."""
        return self.faces.trial(np.asarray(y[: len(self.stores)], dtype=float))

    def _net(self, flows):
        """The rate of change of each store from the values of the flows."""
        inflow, outflow = self._through(flows)
        return inflow - outflow

    def _at(self, t, y):
        """(flows, results, the rate of each store) at a trial state, solved once for each state. The
        answer also reads which stores are held on a bound, so the key holds those flags too."""
        trial = self._held(y)
        key = (float(t), trial.tobytes(), self.low.tobytes(), self.high.tobytes())
        found = self._cache.get(key)
        if found is None:
            self.trial, self.former.accepted = trial, False
            try:
                flows, results = self.answer(float(t), self.low, self.high)
                found = (flows, results, self._net(flows), self.former.requests)
            except (SimulationError, ExpressionError, ArithmeticError):
                self.failed = float(t), np.array(y, copy=True)
                raise
            finally:
                self.trial, self.former.accepted = None, True
            if len(self._cache) > 256:
                self._cache.clear()
            self._cache[key] = found
        return found

    def _branch_rates(self, t, y):
        """Use the solved departure decision when picking a side, preserving the physical integrals."""
        flows, _, net, requests = self._at(t, y)
        held = self.low | self.high
        return self._face_rates(flows, held, requests) if held.any() else net

    def _derivative(self, t, y):
        flows, _, net, requests = self._at(t, y)
        return self._physical_net(net, self.physical_rates(flows, requests))

    def _physical_net(self, net, carried):
        rate = net.copy()
        rate[self.low & self.high] = 0.0
        through = (self.net.counts[IN] > 0) & (self.net.counts[OUT] > 0)
        for s in np.flatnonzero((self.low ^ self.high) & through).tolist():
            rate[s] = self._physical_face_net(s, carried)
        return rate

    def _integrated_rates(self, t, y):
        """Advance gross physical legs with their store derivatives using the same trial solve.
        Only the accepted dense prefix is consumed. The leg coordinates never enter the LP. Each
        evaluation that the integrator asks for counts against the budget of evaluations of the run."""
        self.evaluations += 1
        if self.evaluations > self.plan.numerics.max_evaluations:
            raise SimulationError('Numerical evaluation budget exceeded', kind='evaluation_budget')
        flows, _, net, requests = self._at(t, y)
        carried = self.physical_rates(flows, requests)
        return np.concatenate((self._physical_net(net, carried), carried))

    def _jacobian(self, t, y):
        """Difference the held LP field on a feasible side of each trial coordinate."""
        base = self._integrated_rates(t, y)
        jacobian = np.zeros((len(y), len(y)))
        for k, level in enumerate(y[: len(self.stores)]):
            step = math.sqrt(np.finfo(float).eps) * max(1, abs(level))
            trial = y.copy()
            trial[k] += step
            try:
                rate = self._integrated_rates(t, trial)
            except (SimulationError, ExpressionError, ArithmeticError):
                # A perturbation can make the continued LP infeasible just beyond a switch.
                step = -step
                trial[k] = level + step
                rate = self._integrated_rates(t, trial)
                self.failed = None
            jacobian[:, k] = (rate - base) / step
        return jacobian

    # ---- segments ----------------------------------------------------------------------------------

    def _settle(self, t, contacts=(), departing=()):
        """At time t: a store held on a bound whose answer moves it off is released, until the
        flags hold; then the answer there is the present (a traced solve). Where the answer with a
        released store free moves it back past its bound, no answer holds just after t: the run
        stops by name (`DeclaredWay._settled`)."""
        self.low, self.high = self.faces.flags(self.y)
        for name in departing:
            self.low[self.place[name]] = self.high[self.place[name]] = False
        self._select(t, contacts)
        answered = {}

        def nets(low, high, watched):
            self.low, self.high = low, high
            self.trial = self._held(self.y)
            try:
                answered['answer'] = self.answer(t, low, high)
                return self._face_rates(answered['answer'][0], watched, publish=True)
            finally:
                self.trial = None

        self.low, self.high = departure.settle(
            self.low, self.high, nets, lambda i: self.stores[i], *self._who()
        )
        flows, results = answered['answer']
        self._trace_answer(t, solved=True)
        changed = self._publish(t, flows, results)
        if self.held_problem:
            self.amounts.held_solution(self.physical_rates(flows), t)
        self.set_resting(
            {
                self.stores[s]: float(self.y[s])
                for s in np.flatnonzero(
                    (self.low | self.high) & (self.net.counts[0] > 0) & (self.net.counts[1] > 0)
                ).tolist()
            },
            t,
        )
        for s, store in enumerate(self.stores):
            self.recorder.add(store, t, float(self.y[s]), 0.0)
        return changed

    def _next(self, until):
        """The next segment from the present: Radau's steps toward `until`, to the end of the window,
        or to the first time in a step at which a store reaches a bound or the answer would move a
        store held on a bound off it (`_event`), which ends the segment there. A failure of an
        evaluation is placed at its time, to the crossing tolerance: the steps are made again with a
        bound halfway to the failure until it lies within the tolerance of the last step that
        answered, where the segment ends (a plain one, which the run commits); its next segment then
        fails at once, and the run stops there, with the record to then."""
        numerics = self.plan.numerics
        window, now = until, self.time
        armed = self.faces.armed(self.low, self.high)
        y = np.concatenate((self.y, np.zeros(len(self.leg_rows))))
        times, outputs, event, plain, solver = [now], [], None, False, None
        while True:
            self.run.now, self.failed = now, None
            try:
                # Radau evaluates the rates where it starts, and once more to choose its first step.
                if solver is None:
                    solver = Radau(
                        self._integrated_rates,
                        now,
                        y,
                        until,
                        jac=self._jacobian,
                        rtol=self.rtol,
                        atol=self.step_atol,
                        max_step=numerics.max_step,
                    )
                self.former.below = False
                message = rate_guard.step(solver, self.guard_for(self.region.signs))
                if solver.status == 'failed':
                    raise SimulationError(
                        f'the solver {self.declared.id}: {message} at {now:g} h', kind='integration_failed'
                    )
                start, end = float(solver.t_old), float(solver.t)
                output = solver.dense_output()
                found = self._events(output, start, end, armed)
                if not found:
                    self._test_requests(end, solver.y)  # the state that the step accepts
            except (SimulationError, ExpressionError, ArithmeticError):
                solver = None
                if self.failed is not None and self.failed[0] - now > numerics.crossing:
                    failed_at, trial = self.failed
                    limit = min(failed_at, until)
                    # A continued LP bound may become infeasible beyond its switch. Shorten the
                    # retry to the estimated edge. Only an accepted dense trajectory locates it.
                    edges = self._crossings(
                        lambda at: (
                            y[: len(self.stores)]
                            + (trial[: len(self.stores)] - y[: len(self.stores)])
                            * ((at - now) / (failed_at - now))
                        ),
                        now,
                        limit,
                    )
                    until = min((at for at, _, _ in edges if at < until), default=now + 0.5 * (limit - now))
                    continue
                if not outputs:
                    raise
                plain = True  # the steps that answer, to the failure: the next segment raises it
                break
            times.append(end)
            outputs.append(output)
            if found:
                now, event = found[0][0], found
                break
            now, y = end, np.array(solver.y, dtype=float)
            if solver.status == 'finished':
                if now >= window:
                    break
                solver, until = None, window  # a bound halfway to a failure was met: on to the window
        self.run.now = self.time
        openings = (
            {store: self.run.stock_balance(store, self.time) for store in self.stores}
            if self.held_problem
            else None
        )
        return Segment(self.time, now, OdeSolution(times, outputs), event, plain, openings)

    def _test_requests(self, t, y):
        """Test the requests at the state (t, y) that a step accepts, by the rule of their sign
        (`engine.requests`), where a trial state of the step had a request below zero."""
        former = self.former
        if not former.below:
            return
        former.below = False
        before, self.trial = former.t, self._held(y)
        try:
            former.asked(t)
        finally:
            self.trial, former.t = None, before

    def _events(self, solution, start, end, armed):
        """Locate store contacts and switch operands on this smooth step's dense trajectory."""
        found = [(at, self.stores[row], kind) for at, row, kind in armed.crossings(solution, start, end)]
        for row in np.flatnonzero(self.low | self.high).tolist():

            def departing(t, row=row):
                state = solution(t)
                flows, _, raw, requests = self._at(t, state)
                carried = self.physical_rates(flows, requests)
                traffic = float(
                    carried[self.net.ends[IN].of(row)].sum() + carried[self.net.ends[OUT].of(row)].sum()
                )
                direction = 1 if self.low[row] else -1
                # The rates of the solve library hold to HIGHS_FEASIBILITY: in that of zero, the face
                # rates of the problem formed again decide.
                found = departure.release(direction * raw[row], traffic, HIGHS_FEASIBILITY)
                if found:
                    return found > 0
                mask = np.zeros(len(self.stores), dtype=bool)
                mask[row] = True
                # A state of the dense output between the accepted states: a trial state.
                self.trial, self.former.accepted = self._held(state), False
                try:
                    self._formed(t, self.low, self.high)
                    rate = self._face_rates(flows, mask, requests)[row]
                finally:
                    self.trial, self.former.accepted = None, True
                return direction * rate > 0

            if departing(end):
                # A zero margin can hold over a whole plateau before the rate
                # reverses. Release at its first strictly inward answer.
                at = start if departing(start) else integrate.first_outside(departing, start, end)
                found.append((at, self.stores[row], 'release'))
        if self.held_comparisons:
            for at, row in integrate.exits_of_held_comparisons(
                self.held_comparisons, self.faces.factor, solution, start, end
            ):
                found.append((at, self.stores[row], 'release'))
        found.extend(self._crossings(solution, start, end))
        return sorted(found, key=lambda event: event[0])

    def _crossings(self, solution, start, end):
        """Physical crossings and departures from equality bracketed by one smooth interval."""

        def reader(t):
            return self._side(t, solution(t))

        for pair, sign in self.region.signs.items():
            at = integrate.switch_time(pair, reader, start, end, self.plan.units, sign)
            if at is not None:
                yield at, pair, 'switch' if sign else 'band exit'

    def _state(self, t):
        segment = self.pending
        if segment is None or t <= segment.start:
            return self._held(self.y)
        return self._held(segment.solution(min(t, segment.solution.ts[-1])))

    def _pieces(self, end):
        """Fit the incoming stores, flow rates and solver results using their segment's inputs."""
        start = self.pending.start

        def states(times):
            return np.array([self._state(at) for at in np.asarray(times).tolist()])

        if self.held_problem:
            rates = self._derivative(start, self.y)
            for store, rate in zip(self.stores, rates):
                yield store, [(start, float(self.pending.openings[store]), float(rate))]
        else:
            yield from zip(self.stores, fitted(states, start, end, self.atol, self.stores))
        names = [*self.recorded, *self.connected.results]

        def answers(times):
            rows = []
            for at in np.asarray(times, dtype=float).tolist():
                flows, results, *_ = self._at(at, self._state(at))
                rows.append([*flows, *(results[name] for name in self.connected.results)])
            return np.array(rows, dtype=float)

        first = answers([start])[0]
        tolerance = np.array(
            [
                max(
                    self.recorder.tolerance.get(name, 0.0),
                    HIGHS_FEASIBILITY * max(self.run.own_scale(name), abs(v)),
                )
                for name, v in zip(names, first)
            ]
        )
        if names:
            yield from zip(names, fitted(answers, start, end, tolerance, names))

    def commit_through(self, end):
        """Book the incoming segment through `end`, before the stages of a moment there."""
        segment = self.pending
        if segment is None or end <= max(segment.start, self.amounts.through):
            return
        # The legs are integrated from the segment's start, so a segment is booked once, from there.
        assert self.amounts.through == segment.start, (self.amounts.through, segment.start)
        self.amounts.select_clocks(self.low.__getitem__, self.high.__getitem__)
        self.accept_amounts(segment.start, end, segment.solution(end)[len(self.stores) :])
        self.mark_rates(segment.solution, segment.start, end)

    def record_through(self, end, recorder=None):
        """Record the incoming answer, to the booked position at most, while the trial solves still see
        their original inputs."""
        end = min(end, self.amounts.through)
        if self.pending is None or end <= self.pending.start or self.reached(end):
            return
        pieces = self.prefix[1] if self.prefix is not None and self.prefix[0] == end else self._pieces(end)
        live = recorder is None or recorder is self.recorder
        for name, fitted_pieces in pieces:
            (self.recorder if live else recorder).add_pieces(name, fitted_pieces)
        if live:
            self.recorded_through = end

    def _commit(self, end):
        """Apply the incoming prefix, then bring the stores to the moment."""
        self.advance(end)
        self.y = self._state(end)
        self.time = end
        self.pending = self.prefix = None

    # ---- the interface of a way (`ways.py`) --------------------------------------------------------

    def begin(self):
        """The answer at the start of the instance; the first segment is made when the run asks."""
        self._settle(self.t0, self.run.consumed_in(self.region.surfaces, self.t0))

    def peek(self):
        """The end of the next segment, which is made now if it is not yet (`_next`)."""
        if self.snapped:
            return math.inf
        if self.pending is None:
            until = self.smooth_until(self.time, self.run.limit)
            if self.time >= until:
                return math.inf
            self.pending = self._next(until)
        return self.pending.end

    def step(self, levels=()):
        """Commit the next segment; at an event a store meets or leaves its bound, and the problem
        is solved there. Gives the stores and the rates and results that change, and whether an
        event ended the segment (a plain segment, which ends before a failure, has none)."""
        segment = self.pending
        self._commit(segment.end)
        self.run.now = segment.end
        due = segment.due(self.run.clock.apart(segment.end))
        if due:
            self._put_contacts(due)
        for name in levels:
            if name in self.place:
                self.y[self.place[name]] = levels[name]
        if segment.plain:
            return list(self.stores), sorted(set(self.recorded) | set(self.connected.results)), False
        contacted = {pair: at for at, pair, kind in due if kind == 'switch'}
        departing = [name for _, name, kind in due if kind == 'release']
        changed = self._settle(segment.end, contacted, departing)
        return list(self.stores), sorted(set(changed) | set(self.recorded)), bool(segment.event)

    def detected_switches(self):
        if self.pending is not None:
            yield from ((at, pair) for at, pair, kind in self.pending.event or () if kind == 'switch')

    def _put_contacts(self, due):
        for _, name, kind in due:
            if kind == 'release':
                self.low[self.place[name]] = self.high[self.place[name]] = False
            elif kind in ('lower bound', 'upper bound'):
                (self.low if kind == 'lower bound' else self.high)[self.place[name]] = True
        return put_bounds(self, self.y, due)

    def timing_events(self, through):
        """The physical switches and bounds in the pending segment."""
        if self.pending is not None:
            for at, name, kind in self.pending.due(through):
                if kind in ('release', 'band exit'):
                    continue
                if kind != 'switch':
                    yield at, name, kind
                elif name in self.switch_origins:
                    for flow in self.switch_origins[name]:
                        yield at, flow, kind
                else:
                    a, b = name
                    yield at, self.declared.id, f'switch ({nodes.text(a)}, {nodes.text(b)})'

    def snap(self, t=None, through=None):
        """Commit the incoming segment and coalesced contacts after the round's stages."""
        segment = self.pending
        t = segment.end if t is None else t
        self._commit(t)
        met = self._put_contacts(segment.due(t if through is None else through))
        self.snapped = True
        return [*self.stores, *self.flows, *self.recorded, *self.connected.results], met

    def cut(self, t):
        """The run stands at time t inside the next segment: the segment up to t is committed, and
        the answer there is the present. A segment that starts at t is made again after the moment,
        and the answers of trial states are forgotten, so that none crosses a moment (`saved.py`)."""
        segment = self.pending
        self.snapped = False
        self._cache.clear()
        if segment is None or t <= segment.start:
            self.pending = None
            return
        answer = (
            self.prefix[2] if self.prefix is not None and self.prefix[0] == t else self._at(t, self._state(t))
        )
        self._commit(t)
        flows, results, _, self.former.requests = answer
        self.value[:] = flows
        self.results.update(results)

    def _clock_bounds(self):
        return self.low.__getitem__, self.high.__getitem__

    def _pending_amount(self, row, t):
        return self.pending.solution(t)[len(self.stores) + row]

    def incoming_level(self, name, t):
        if self.pending is not None and self.pending.start < t:
            return float(self.pending.solution(t)[self.place[name]])
        return self.level_at(name, t)

    def level_at(self, name, t):
        """The value of a store, or of a result, at a time inside the present window; of a store,
        before the next segment is made (at a moment), along its present rate (`drift`)."""
        s = self.place.get(name)
        if s is not None:
            if self.trial is not None:
                return float(self.trial[s])
            if self.pending is None and t > self.time:
                return float(self._held(self.y)[s] + (t - self.time) * self.drift()[s])
            return float(self._state(t)[s])
        if self.pending is None or t <= self.pending.start:
            return self.results[name]
        return self._at(t, self._state(t))[1][name]

    def drift(self):
        """The rate of each store at the present state, a store held on a bound at zero: what a
        condition read an instant after a moment (`numerics.JUST_AFTER`) follows before the next segment
        is made, as a line follows its rate. It is the answer of an untraced solve there."""
        return self._derivative(self.time, self.y)

    def breaks(self, start, end):
        """The times strictly between start and end at which the form of the next segment changes:
        the ends of the steps of its integrator."""
        segment = self.pending
        if segment is None:
            return []
        return [float(at) for at in segment.solution.ts.tolist() if start < at < end]

    def motion(self, weights, start, end):
        """How the sum of the stores of `weights` ({store: weight}) moves from start to end, a piece
        inside one step of the next segment (`continuous/dense.py`): the cubic of the step of Radau
        that holds the piece, which the run reads as it is, and a store held on a bound at its bound."""
        rows = np.array([self.place[name] for name in weights], dtype=np.int64)
        w = np.array(list(weights.values()), dtype=float)
        still = np.zeros(len(rows), dtype=bool)
        segment = self.pending
        if segment is None or end <= segment.start:
            return dense.held(self._held(self.y)[rows], w)
        solution = segment.solution
        k = int(np.searchsorted(solution.ts, 0.5 * (start + end), side='right')) - 1
        output = solution.interpolants[min(max(k, 0), len(solution.interpolants) - 1)]
        found = dense.held(self._held(self.y)[rows[still]], w[still])
        if not still.all():
            found += dense.of_step(output, rows[~still], w[~still], start, end)
        return found

    def rate_at(self, name, t):
        """What the solver gives of a flow at a time inside the present window."""
        f = self.row[name.rsplit('.', 1)[0]]
        if self.pending is None or t <= self.pending.start:
            return float(self.value[f])
        return float(self._at(t, self._state(t))[0][f])

    def linear(self, store):
        """None: a store of a moving set is on a curve."""
        return None


class _Asked:
    """The requests of the connections, as `Network.carried` reads them."""

    def __init__(self, request):
        self.request = request


def published(arrays, found, within=ANSWER_CHECK):
    """The answer that a solve publishes: its polish (`polished`) within the bounds, else the
    library's answer within the bounds, else the library's answer as it is. Each change of the
    answer after the solve is a candidate that takes its place only if it passes the solve's own end
    checks and is no worse on any rank (`solve.Answer.admits`: each kept optimum and each objective
    against the answer's, each claim's served fraction against its fair level and the answer's,
    every row and bound, to `within`), and a candidate that fails is dropped. Local sharing publishes
    to SHARING_ROW (`network.Instant._general`)."""
    # A singleton authored equality fixes that unknown independently of any rank
    # or active face. Restore its specified value before testing the polished vector.
    fixed = {}
    for i, key in enumerate(arrays.row_keys):
        if key[0] == 'relation' and arrays.row_lower[i] == arrays.row_upper[i]:
            row = arrays.A[i : i + 1].tocoo()
            if len(row.col) == 1:
                fixed[row.col[0]] = float(rational(arrays.row_upper[i]) / rational(row.data[0]))
    pair = _paired_answer(arrays)
    if pair is not None and found.admits(pair, within):
        return pair
    for answer in (polished(arrays, found.x, found.levels), found.x):
        candidate = np.clip(answer, arrays.lower, arrays.upper)
        for column, value in fixed.items():
            candidate[column] = value
        if found.admits(candidate, within):
            return candidate
    return found.x


def _paired_answer(arrays):
    """Recognize exactly the two individual flow claims and single store incidence of paired_rates.
    Any further relation, objective, aggregate claim or signed unknown uses the general solver."""
    if (
        arrays.n != 2
        or arrays.m != 1
        or arrays.row_keys[0][0] != 'store'
        or arrays.objectives
        or arrays.positive
        or len(arrays.request) != 2
        or any(key[0] != 'flow' for key in arrays.keys)
        or np.any(arrays.lower != 0)
        or arrays.row_upper[0] != 0
        or arrays.row_lower[0] not in (-math.inf, 0)
    ):
        return None
    row = arrays.A.toarray()[0]
    inlet, outlet = (0, 1) if row[0] < 0 else (1, 0)
    if row[inlet] != -1 or row[outlet] != 1:
        return None
    claims = arrays.F.toarray()
    for k in range(2):
        if not any(
            c[k] == 1 and c[1 - k] == 0 and wanted == arrays.target[k]
            for c, wanted in zip(claims, arrays.request, strict=True)
        ):
            return None
    answer = np.empty(2)
    answer[inlet], answer[outlet] = paired_rates(
        arrays.target[inlet],
        arrays.target[outlet],
        arrays.upper[inlet],
        arrays.upper[outlet],
        True,
        arrays.row_lower[0] == 0,
    )
    return answer


def polished(arrays, x, levels):
    """The answer put exactly on the bounds and rows that it holds to within `POLISH_ON_BOUND` of their own
    size, a route that it leaves near zero at zero, its claims that fair sharing held together at
    one level on one fraction, and its claims served in full that it leaves at most at their requests
    on them, by the least change of the other unknowns in the metric of the distance step, each over
    its reference scale, so that an answer that the distance step projected stays its projection (the
    least-norm solution of those rows, by one sparse factorization).

    The library meets its rows to 1e-9 of their size, keeps an optimum to 1e-7 of its size, which
    the later ranks may take, and holds a claim at its level, or where the later ranks have no
    answer so, at its level less 1e-7 (`solve/fair.py`, HIGHS_FEASIBILITY), which the distance step
    may take. In exact arithmetic the claims that one program of fair sharing holds rest on one
    level, which the rows that bind them give, and a claim served in full that is served no more
    rests on its request. So at a vertex the polished answer has the numbers of the vertex, and an
    event time that follows from its rates is what exact arithmetic gives. The polished answer is a
    candidate: `published` gives it only where it passes the solve's end checks.

    Each unknown is near a bound by its own size (`_sizes`, at most the width of its interval), so
    that an idle pipe whose capacity is 1e-7 L/h stays at zero, not at its capacity; and a flow that
    the library serves in full keeps its request, which its claim's row then holds exactly, rather
    than a bound near it (`_served`): a requested delivery of 1e-7 L/h is no rounding of zero. So too
    the terms of a claim served in full that its terms on their bounds would serve short keep their
    values (`_starved`): a delivery of 5e-7 L/h split between two pipes is none either. A route is
    near zero by its own size too, and idle there: zero is where the rates of its legs turn, and a
    junction that a route at -6e-12 L/h meets moves off its bound (seed 168 with routes of
    `tests/engine/test_local_sharing.py`). A row is near its side by the sizes of its own terms, and
    a row that is an equality, such as the books of a store held at both bounds, always holds
    exactly."""
    x = np.array(x, dtype=float)
    lower, upper = arrays.lower, arrays.upper
    size = _sizes(arrays)
    levels = np.asarray(levels, dtype=float)
    kept = _served(arrays, x, levels)
    low = np.isfinite(lower) & (np.abs(x - lower) <= POLISH_ON_BOUND * size) & ~kept
    high = np.isfinite(upper) & (np.abs(x - upper) <= POLISH_ON_BOUND * size) & ~low & ~kept
    kept = _starved(arrays, x, levels, low, high)
    low, high = low & ~kept, high & ~kept
    # A flow near zero inside its bounds (a route) is idle: zero is where its legs' rates turn.
    idle = (arrays.kind == FLOW) & (lower < 0) & (upper > 0) & (np.abs(x) <= POLISH_ON_BOUND * size)
    idle &= ~(low | high | kept)
    found = x.copy()
    found[low], found[high], found[idle] = lower[low], upper[high], 0.0
    low = low | idle
    blocks, sides = [], []
    A = arrays.A
    if A.shape[0]:
        value = A @ found
        own = abs(A) @ size
        equal = arrays.row_lower == arrays.row_upper
        left = np.isfinite(arrays.row_lower) & (
            equal | (np.abs(value - arrays.row_lower) <= POLISH_ON_BOUND * own)
        )
        right = (
            np.isfinite(arrays.row_upper)
            & ~left
            & (np.abs(value - arrays.row_upper) <= POLISH_ON_BOUND * own)
        )
        rows = np.flatnonzero(left | right)
        blocks.append(A[rows])
        sides.append(np.where(left, arrays.row_lower, arrays.row_upper)[rows])
    if len(levels):
        fraction = served_rows(arrays.F, arrays.request)
        served = fraction @ found
        full = np.flatnonzero((levels >= 1.0) & (served <= 1.0 + POLISH_ON_BOUND))
        blocks.append(fraction[full])
        sides.append(np.ones(len(full)))
        groups = {}
        for i, level in enumerate(levels.tolist()):
            # A claim at level zero that its answer serves below zero (a route against its request,
            # `solve/fair.py`) is held only from above: it is on no fraction of a level.
            if level < 1.0 and not (level <= 0.0 and served[i] < 0.0):
                groups.setdefault(level, []).append(i)
        for members in groups.values():
            if len(members) > 1:
                # One program held them at one level: their fractions are equal.
                first = fraction[[members[0]] * (len(members) - 1)]
                blocks.append(sp.csr_array(fraction[members[1:]] - first))
                sides.append(np.zeros(len(members) - 1))
    free = np.flatnonzero(~(low | high))
    if blocks and len(free):
        B = sp.csr_array(sp.vstack(blocks))
        residual = np.concatenate(sides) - B @ found
        if len(residual) and np.abs(residual).max() > 0:
            # The least change in the metric of the distance step, each unknown over its reference
            # scale S, so that a projection of the distance step stays one: d = S e with B S e = r,
            # [[I, (BS)'], [BS, -eps I]] [e; m] = [0; r], which a dependent row leaves nonsingular.
            scale = arrays.scale[free]
            B = sp.csc_array(B[:, free] @ sp.diags_array(scale))
            m, n = B.shape
            K = sp.block_array([[sp.eye_array(n), B.T], [B, -1e-12 * sp.eye_array(m)]], format='csc')
            try:
                move = splu(K).solve(np.r_[np.zeros(n), residual])[:n]
            except RuntimeError:  # a singular system: the answer stays as the library gave it
                return x
            found[free] += scale * move
    return arrays.positive_parts(found)


def _starved(arrays, x, levels, low, high):
    """The unknowns that are terms of a claim that the library serves in full, all of whose terms
    the polish would put on a bound (`low`, `high`) where they would serve it short: the polish
    leaves them off their bounds, and the claim's row holds them on its request."""
    found = np.zeros(arrays.n, dtype=bool)
    if not len(levels):
        return found
    F = sp.csr_array(arrays.F)
    served = (F @ x) / arrays.request
    on = np.where(low, arrays.lower, np.where(high, arrays.upper, x))
    short = (F @ on) / arrays.request < 1.0 - POLISH_ON_BOUND
    snapped = low | high
    for i in np.flatnonzero((levels >= 1.0) & (served <= 1.0 + POLISH_ON_BOUND) & short).tolist():
        terms = F.indices[F.indptr[i] : F.indptr[i + 1]]
        if snapped[terms].all():
            found[terms] = True
    return found


def _sizes(arrays):
    """The own size of each unknown of a problem, by which its answer is near a bound or a row: its
    reference scale (one canonical unit for a flow, in which the library keeps its answer), at most
    the width of its interval, where that is finite and positive."""
    width = arrays.upper - arrays.lower
    return np.where(np.isfinite(width) & (width > 0), np.minimum(arrays.scale, width), arrays.scale)


def _served(arrays, x, levels):
    """The unknowns that are the one term of a claim that the library serves in full, and no more
    than in full: the polish holds each on its request, not on a bound."""
    found = np.zeros(arrays.n, dtype=bool)
    if len(levels):
        F = sp.csr_array(arrays.F)
        served = (F @ x) / arrays.request
        alone = np.flatnonzero((np.diff(F.indptr) == 1) & (levels >= 1.0) & (served <= 1.0 + POLISH_ON_BOUND))
        found[F.indices[F.indptr[alone]]] = True
    return found


def _signature(arrays):
    """What a problem is, to compare it with the one solved last: the SHA-256 of its keys and its
    arrays, which a checkpoint holds as data."""
    parts = [
        tuple(arrays.keys),
        tuple(arrays.row_keys),
        arrays.lower.tobytes(),
        arrays.upper.tobytes(),
        arrays.scale.tobytes(),
        arrays.target.tobytes(),
        arrays.kind.tobytes(),
        arrays.row_lower.tobytes(),
        arrays.row_upper.tobytes(),
        arrays.A.data.tobytes(),
        arrays.A.indices.tobytes(),
        arrays.A.indptr.tobytes(),
        arrays.request.tobytes(),
        arrays.tier.tobytes(),
        arrays.F.data.tobytes(),
        arrays.F.indices.tobytes(),
        arrays.F.indptr.tobytes(),
    ]
    parts += [(np.asarray(c).tobytes(), np.asarray(v).tobytes()) for c, v in arrays.objectives]
    digest = hashlib.sha256()
    for part in parts:
        found = part if isinstance(part, bytes) else repr(part).encode()
        digest.update(b'%d:' % len(found) + found)
    return digest.hexdigest()
