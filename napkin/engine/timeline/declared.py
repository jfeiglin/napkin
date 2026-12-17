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

A problem that reads what moves (a store of the set through a setting, a relation or a domain, the
time, or a rate or a result of another set that moves between moments) runs on `MovingDeclared`: its
rates follow the state, solved at each trial state of the integration loop (`continuous/loop.py`), in
a set of any size (change 3). Each evaluation of the rates counts against the budget of evaluations of
the run (`Numerics.max_evaluations`), as an evaluation of the rates of Component and Sparse does.

The answer is the library's, as it is: each number that a basis or an active set gives is exact
(`solve.exact`), so at a vertex the answer has the numbers of the vertex, as exact arithmetic gives,
and it holds each row and bound that it rests on to the roundoff of its terms.

One `solve.Solver` serves each declared solver for the whole run (`Ways.kept`): each solve makes a
fresh HiGHS instance from the problem, and starts from the basis of the last solve, which the solver
holds by the keys of the unknowns and rows, so members that join and leave the set join and leave the
basis. Keys are engine names: `('flow', name)`, `('value', name)`, a positive part by the text of its
node, a row by its store, endpoint, leg or relation.

A solve that cannot give the answer of the selection order (`SolveFailure`: infeasible, unbounded,
a budget exceeded, a numerical failure) stops the run there, naming the solver, the step and the
time, before a trigger or a report can read a partial answer: nothing of the failed solve is
published. Where the hard constraints have no answer and the solver does not name every flow of its
set, the message also names those flows, at the values of local sharing that the problem fixes, and
the rows that they meet (`Former.kept_words`). The failure (`solve_failed`) gives the name of the
failure of the solve and its step in its details (`solve`, `step`).
"""

from __future__ import annotations

import hashlib
import math
from contextlib import contextmanager
from itertools import pairwise

import numpy as np
from scipy.integrate import OdeSolution

from ...core import expr as nodes
from ...core.errors import ExpressionError, digits
from .. import failures
from ..allocation import StockFaces
from ..continuous import dense, integrate, loop
from ..continuous.transfers import HeldAmounts, MovingAmounts
from ..failures import InternalFault, SimulationError
from ..locate import CROSSING, first_change
from ..numerics import HIGHS_FEASIBILITY
from ..solve import INFEASIBLE, SolveFailure
from ..surfaces import (
    REPEL,
    REST,
    difference,
    held_flags,
    held_nets,
    leaving,
    record_tie,
    released_exactly,
    stepping,
)
from ..surfaces import text as switch_text
from .contacts import continued_lines, put_bounds, put_lines
from .former import Former
from .held import HeldLines
from .lines import LineState
from .network import (
    DIRECT,
    IN,
    OUT,
    network_of,
)
from .plan import DECLARED, FORMULA, MOVING_DECLARED, RATE
from .reads import lazily
from .record import fitted
from .region import Region, key_surfaces
from .way import MovingTransfers, Way, rate_switches, switch_texts

# What a probe of a switch meets where the state cannot read it, or where a side has no answer.
_UNREAD = (*failures.UNREAD, SimulationError)


class DeclaredWay(HeldLines):
    """One connected set of a declared solver, as a way of a run (`ways.py`), from the time `t` on
    (see the module). Its rates hold between its events, unless its problem moves (`moves`)."""

    method = DECLARED
    _last_reads = None  # the branch inputs of the last answer that the trace holds (`_trace_answer`)
    lines = None  # the lines of its stores, while its problem holds (`LineState`)
    # Its state (`Way.state`): the lines of its stores (`LineState`, whose values where they start are
    # the values of the arguments), its answer and the requests of its problem; `restored` makes the
    # rates that its lines carry again.
    saved = 'lines.since lines.slope lines.version lines.due value results former.requests alive amounts'
    derived = (
        't0 sets keys key connected plan run recorder declared stores net recorded former leg_rows flows '
        'y lines place row lower upper faces carried _last_reads'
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
        each flow, {result: value}, the arrays of the problem, which its test of a tie reads
        (`_face_rates`), and what the trace shows with it: `_formed`). A problem equal to the one that
        the solver answered last is not solved again. Used at the trial states of a moving set
        (`MovingDeclared`), which traces its own solves."""
        problem, arrays, signature, traced = self._formed(t, lower, upper)
        last = self.run.ways.last.get(self.declared.id)
        if last is not None and last[0] == signature:
            return *self._values(arrays, last[1]), arrays, traced
        x = self._solved(t, problem, arrays)
        self.run.ways.answered(self.declared.id, signature, x)
        return *self._values(arrays, x), arrays, traced

    def _formed(self, t, lower, upper):
        """(the problem at time t with the stores flagged on their bounds, its arrays, its digest, and
        what the trace shows with its answer: the branch inputs that the problem read, where its
        settings branch, and the notes of rule E at the flows that the solver does not name;
        `_trace_answer`). The former holds these of the last problem that it formed only, so each
        answer keeps those of its own problem. A checkpoint holds the digest as data (`saved.py`).

        The last problem that the former formed serves again, not formed and its digest not made
        again, where what it was formed from is as it was (`Former.same`): a solver that is asked two
        times with the same inputs forms its problem one time, also at two times where the problem
        does not read the time. A set that is made again starts with the last problem of the set of its
        solver that left, where it is made from the same set (`Ways.left_problem`, `Former.adopt`), so
        a set that a moment makes again does not form again a problem that did not change. The checked
        run (`failures.FAST_PATHS_CHECKED`) forms it again and compares."""
        former = self.former
        if former.formed is None:
            former.adopt(self.run.ways.left_problem(self.declared.id))
        last = former.same(t, lower, upper)
        if last is None or last.made is None:
            return self._form(t, lower, upper)
        if failures.FAST_PATHS_CHECKED:
            made, again = last.made, self._form(t, lower, upper)
            if again[2:] != made[2:]:
                raise InternalFault(
                    f'the solver {self.declared.id} kept a problem at t = {digits(t)} h that is not the '
                    'problem that it forms there'
                )
            return again
        return last.made

    def _form(self, t, lower, upper):
        """What `_formed` gives, of a problem that the former forms now, which keeps it with the
        problem (`former._Formed.made`)."""
        former = self.former
        problem = self._problem(t, lower, upper)
        arrays = problem.arrays()
        traced = (tuple(sorted(former.consulted)) if former.conditional else None, tuple(former.kept_notes))
        made = former.formed.made = problem, arrays, _signature(arrays), traced
        return made

    def _problem(self, t, lower, upper):
        """The problem at time t with the stores flagged on their bounds (`Former.problem`). A value
        that cannot be evaluated, and a problem that the builder refuses, stop the run with a kind."""
        declared = self.declared
        try:
            return self.former.problem(t, lower, upper)
        except ExpressionError as problem:
            raise SimulationError(
                f'{problem} [the solver {declared.id}, t = {digits(t)} h]', kind='evaluation'
            ) from None
        except ValueError as problem:
            raise SimulationError(
                f'the solver {declared.id} at t = {digits(t)} h: {problem}', kind='solve_refused'
            ) from None

    def _solved(self, t, problem, arrays):
        """The answer of a problem by the selection order, on the solver that the run keeps."""
        run, declared = self.run, self.declared
        kept = run.ways.solver(declared.id)
        try:
            found = kept.solve(problem)
        except SolveFailure as failure:
            words = self.former.kept_words(arrays) if failure.name == INFEASIBLE else None
            raise SimulationError(
                f'the solver {declared.id} cannot answer at t = {digits(t)} h: {failure}'
                + (f'; {words}' if words else ''),
                kind='solve_failed',
                details={'solve': failure.name, 'step': failure.step},
            ) from None
        return found.x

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
        self.next_course()
        values = self.lines.values(t)
        answer, low, high, arrays = self._settled(t, *self.faces.flags(values))
        changed = self._publish(t, *answer)
        return self._lines(t, low, high, forced, arrays), changed

    def _trace_answer(self, t, traced, *, solved):
        """Keep the branch inputs of committed answers, including a change that reuses the same LP, and
        each note of rule E at the flows that the solver does not name (`Former.kept_notes`), as the
        lines keep theirs (`Lines._noted`): those of the problem of the answer (`traced`, `_formed`)."""
        declared = self.declared
        reads, notes = traced
        if self.former.conditional:
            if not solved and self._last_reads is None:
                # A way that is built again, also from a checkpoint, can keep the last answer at its
                # first instant: the recorder keeps the branch inputs of that answer, as the trace holds
                # them, so no answer scans the trace (`Recorder.answered`).
                self._last_reads = self.recorder.answered(declared.origin, declared.member)
            if solved or self._last_reads != reads:
                kind = 'solve' if solved else 'solver_reads'
                self.recorder.entry(t, kind, declared.origin, declared.member, reads=reads)
            self._last_reads = reads
        elif solved:
            self.recorder.entry(t, 'solve', declared.origin, declared.member)
        for flow, words in notes:
            self.recorder.entry(t, 'settle', flow, sharing=words)

    def _settled(self, t, low, high):
        """The answer at time t with the stores flagged on their bounds (`low`, `high`) where it holds
        them there: a store on one bound that the answer moves off is released, and the problem is
        solved again without that bound, until the flags stay. A store that the steps through t moved
        toward a bound inside its band, to its level on the lines at t (`Run.approaching`), is free where
        the answer goes on moving it there (`surfaces.held_flags`); the solver then solves the problem
        with it free, whatever answer it keeps. The answer is then the one that holds just after t,
        whatever moments other sets have, as the oracle's (`tests/reference/network.py`, `solve`); it
        matters where the local sharing of a flow that it does not name reads the bound.
        Where the answer with a released store free moves it back past its bound, no answer holds just
        after t,
        and the run stops by name (docs/design/decisions.md, change 10: a run that cannot answer stops with a named
        failure), as local sharing does (`network.Instant.settle`).

        The solver keeps the problem that it settled on and its answer (`Ways.last`), which serve
        again, unsolved, where the problem is that one, as formed or with the bounds released that
        the kept answer moves off. The kept answer is tested at the flags of the problem as formed.
        Where the problem with those bounds released is the kept one, the kept answer is tested again
        at it, its own problem, and serves only where the same stores leave; else the solver answers
        the problem as formed, as where no released problem is the kept one. The trace shows only what
        the run did: the ties of a test where the solver uses its answer (`_tied`), and a solve that
        runs once, as one of the run's, with the branch inputs and the notes of the problem of its
        answer (`_formed`), not of a problem formed after it; the test of a tie of an answer reads its
        problem too (`_face_rates`). Gives the answer (flows, results), the lower and upper faces
        retained by that answer, and the arrays of its problem."""
        ways, sid = self.run.ways, self.declared.id
        going = np.array(self.run.approaching(self.stores, t, self.lines.values(t)), dtype=int)
        problem, arrays, signature, traced = self._formed(t, low, high)
        last = ways.last.get(sid)
        approached = bool(((going > 0) & high | (going < 0) & low).any())
        # A kept answer of other unknowns (a flow joined or left since) answers no problem here.
        if last is not None and len(last[1]) == len(arrays.keys) and not approached:
            answer = self._values(arrays, last[1])
            ties = []
            leaving = self._moved(answer[0], low ^ high, low, arrays, ties, inward=True)
            if last[0] == signature:
                self._tied(ties)
                self._trace_answer(t, traced, solved=False)
                return answer, low & ~leaving, high & ~leaving, arrays
            if leaving.any():
                released = self._formed(t, low & ~leaving, high & ~leaving)
                if released[2] == last[0]:
                    ties = []
                    again = self._moved(answer[0], low ^ high, low, released[1], ties, inward=True)
                    if np.array_equal(again, leaving):
                        self._tied(ties)
                        self._trace_answer(t, released[3], solved=False)
                        return answer, low & ~leaving, high & ~leaving, released[1]
        x = self._solved(t, problem, arrays)
        # The release rule of every method (`surfaces.held_flags`), with the problem formed and solved
        # again whenever the flags change. A store on both of its bounds stays there.
        pinned = low & high
        solved = {
            'flags': (low.copy(), high.copy()),
            'answer': (signature, x, self._values(arrays, x)),
            'arrays': arrays,
            'traced': traced,
        }

        def nets(one_low, one_high, watched):
            full_low, full_high = one_low | pinned, one_high | pinned
            flags = solved['flags']
            if not (np.array_equal(full_low, flags[0]) and np.array_equal(full_high, flags[1])):
                again = self._formed(t, full_low, full_high)
                found = self._solved(t, again[0], again[1])
                solved['flags'] = (full_low.copy(), full_high.copy())
                solved['answer'] = (again[2], found, self._values(again[1], found))
                solved['arrays'], solved['traced'] = again[1], again[3]
            return self._used_rates(solved['answer'][2][0], watched, solved['arrays'])

        rests = self.faces.rests(going)
        one_low, one_high = held_flags(
            low & ~pinned,
            high & ~pinned,
            nets,
            lambda i: self.stores[i],
            *self._who(),
            going=going,
            rests=rests,
        )
        low, high = one_low | pinned, one_high | pinned
        signature, x, (flows, results) = solved['answer']
        ways.answered(sid, signature, x)
        self._trace_answer(t, solved['traced'], solved=True)
        return (flows, results), low, high, solved['arrays']

    def _who(self):
        """The words of this solver in the failure of `surfaces.held_flags`."""
        return f'the solver {self.declared.id} has no answer that holds', 'its answer'

    def _moved(self, flows, stores, low, arrays, ties, inward):
        """The flags of the stores of `stores` (each on its lower bound where `low` holds, else on its
        upper) that the values of the flows, an answer of the problem whose arrays are `arrays`, move
        off their bound (`inward`) or past it, by more than the common departure margin on total
        traffic. The ties of the test go to `ties` (`_face_rates`)."""
        if not stores.any():
            return stores
        net = self._face_rates(flows, stores, arrays, ties=ties)
        off = np.where(low, net, -net)
        return stores & (off > 0 if inward else off < 0)

    def _tied(self, ties):
        """Publish the ties of a test of an answer that the solver uses (`_face_rates`): the trace shows
        only what the run did, not the test of a kept answer that does not serve (`_settled`)."""
        for tie in ties:
            record_tie(self.recorder, self.former.t, *tie)

    def _used_rates(self, flows, held, arrays):
        """`_face_rates` of an answer that the solver uses, with its ties in the trace (`_tied`)."""
        ties = []
        rates = self._face_rates(flows, held, arrays, ties=ties)
        self._tied(ties)
        return rates

    def _face_rates(self, flows, held, arrays, requests=None, *, ties=None):
        """The signed rate allowed to take each stock away from a held face, from the values of the
        flows: an answer of the problem whose arrays are `arrays` (`Problem.arrays`). Its test of a tie
        reads the values that this problem fixes or bounds, so it reads the problem of the answer, not
        the last problem that the former formed (a problem formed after the answer: `_settled`). The
        requests are the former's (`Former.requests`), unless given: those of every problem formed at
        the time of the answer, which do not depend on the flags (`Former.asked`). A test that the
        roundoff of the rates leaves unresolved is a tie: where `ties` is a list, it goes there, as
        what `record_tie` publishes after the time, and the caller publishes the ties of an answer that
        the solver uses (`_tied`)."""
        requests = self.former.requests if requests is None else requests
        carried = self.physical_rates(flows, requests)
        inward, outward = self._totals(carried)
        delta, traffic = inward - outward, inward + outward
        ends = self.net.ends

        def terms(i):
            return carried[ends[IN].of(i)], carried[ends[OUT].of(i)]

        result = held_nets(delta, traffic, held, terms)
        # Only a small difference of opposing measured legs needs a second solve.
        # A value taken directly from an authored request or hard bound is known.
        candidates = (
            held & (self.lower != self.upper) & (traffic > 0) & (np.abs(delta) <= HIGHS_FEASIBILITY * traffic)
        )
        column = None
        for i in np.flatnonzero(candidates).tolist():
            legs = np.concatenate((ends[IN].of(i), ends[OUT].of(i)))
            if (self.net.roles[legs] == DIRECT).all() and np.array_equal(carried[legs], requests[legs]):
                continue
            if column is None:
                column = {key: j for j, key in enumerate(arrays.keys)}
            positions = [column['flow', self.flows[self.net.of[c]]] for c in legs]
            if all(
                self.net.roles[c] == DIRECT
                and carried[c] in (arrays.target[j], arrays.lower[j], arrays.upper[j])
                for c, j in zip(legs, positions)
            ):
                continue
            incoming, outgoing = terms(i)
            # The answer is exact where a basis or an active set gives it (`solve.exact`): each rate
            # is known to its own roundoff.
            error = sum(math.ulp(float(carried[c])) for c in legs)
            result[i], unresolved = released_exactly(incoming, outgoing, error)
            if unresolved and ties is not None:
                ties.append((self.stores[i], delta[i], traffic[i], error))
        return result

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

    def _lines(self, t, held_low, held_high, forced, arrays):
        """Start again the line of each store whose rate changed (or that is `forced`: the indices of
        stores that were put on a bound), from its value at t; gives the stores whose lines changed.
        `arrays` are those of the problem of the present answer (`_settled`), which the test of a store
        that it moves past its bound reads (`_face_rates`)."""
        net, lines = self.net, self.lines
        rate = self.physical_rates(self.value)
        for row in np.flatnonzero(self.carried != rate):
            self.amounts.change(row, t, self.carried[row])
        self.carried = rate
        changed = []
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
                    if self._used_rates(self.value, selected, arrays)[s]:
                        raise SimulationError(
                            f'{store}: the solver {self.declared.id} moves it past its bound at {digits(t)} h',
                            kind='past_bound',
                        )
                # A store held on its bound reads its bound: its rate is zero (`books.py`).
                slope = 0.0
            if self._restarted(s, value, t, slope, forced):
                changed.append(store)
        return changed

    # ---- the interface of a way (`ways.py`) --------------------------------------------------------

    def begin(self):
        """Solve at the start of the instance, and start each store's line."""
        self._solve(self.t0, forced=range(len(self.stores)))

    def retire(self, key):
        """The set leaves its instance: nothing of it moves from now on. Its last problem is the run's
        until the build that follows, for a set of the solver that it makes (`Ways.leave_problem`)."""
        self.alive = False
        self.next_course()
        if self.lines is not None:
            self.lines.end()
        self.run.ways.leave_problem(self.declared.id, self.former.problems)

    def _carried(self, name):
        row = self.leg_rows[name]
        return row, self.carried[row]

    def level_at(self, name, t):
        """The value of a store on its line at time t, or of a result."""
        if name not in self.place:
            return self.results[name]
        return super().level_at(name, t)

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
        """The next lines that reach their bounds, where the run stands (`Run._settle_event`): the
        stores are put on them, and the problem is solved again. Gives the stores whose lines and the
        rates and results whose values change."""
        reach = self.peek()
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
        self.next_course()
        return stores, stores


class Segment:
    """A segment of a moving set: from `start` to `end`, its dense output (`state(t)`), the events of
    its last step (`loop.accept_step`; none at the end of the window), whether it is plain: one
    that ends at no event before the end of the window, at the last step that the loop accepted
    before it stopped the run, and whether it ends where the next step of a way that it follows ends
    (`followed`, `MovingDeclared.following`)."""

    def __init__(self, start, end, solution, event, plain=False, openings=None):
        self.start, self.end, self.solution, self.event = start, end, solution, event
        self.plain = plain
        self.followed = False
        # The levels of the stores at which the history of a held problem's segment opens: at its start,
        # or at the moment that kept it last (`MovingDeclared.cut`); read while the run stands there
        # (`MovingDeclared._pieces`).
        self.openings = openings

    def due(self, through):
        """Contacts on the last trial step in the settled instant's time band."""
        return [event for event in self.event or () if event[0] <= through]


class MovingDeclared(MovingTransfers, DeclaredWay):
    """A declared solver's set whose problem reads what moves between moments: a store of the set,
    through a request, a capacity, a relation or a domain, or the time. Its rates follow the state, as
    every rate that reads a moving quantity does (spec, "A rate can follow a moving quantity"; D3).
    The integration loop integrates its stores (`continuous/loop.py`), and its field is the answer of
    the selection order at each trial state of a step, solved by the solver of the set (`Ways.kept`) and
    not traced (spec, "Rounds": evaluations at trial states are separate from the once-in-a-round rule).
    The rules of the loop hold: an evaluation that fails at a trial state makes the step shorter, the
    step cap reads the field inside a long step, and the stall rule and the progress rule stop the run
    by kind. A segment is the steps of the loop from one event to the next (`_next`). A moment that
    leaves the segment as it is keeps the rest of it, as the sparse integrator keeps the rest of its
    step (`cut`, `MovingTransfers.outlasts`). A trial state is read within the stores' bounds (a store
    that the solver puts a tolerance past a bound is at its bound: `_held`). The flags of the bounds
    hold through a segment: a held store moves at the rate that the departure comparison gives it away
    from its bound (`_moving`). A segment ends where a store reaches a bound, where a held store leaves
    the band of its bound (`StockFaces.armed`) or its held comparison, and where a physical comparison
    changes branch; the problem is solved there with the new flags (a traced solve). Its pieces are
    fitted to each segment (`record.fitted`): the stores from the dense output of the loop, the rates
    and the results from solves at the fitted times.

    Each evaluation of the rates is a whole solve, and SciPy's Jacobian by differences costs one for
    each store, so a step costs a few solves times the stores. A set of any size runs (change 3): each
    evaluation of the rates counts against the run's budget of evaluations
    (`Numerics.max_evaluations`, `_integrated_rates`), and a run that needs more stops by name
    (`evaluation_budget`). It never holds a moving rate at its value of the last moment (D3: a large
    valid model may stop with an explicit failure of time; it never freezes a moving rate).

    A request below zero at a trial state counts as zero, and stops nothing; the loop tests the
    requests at the state that it accepts (`_test_requests`), by the rule of their sign
    (`engine.requests`), and a watch of each step ends it at the first time at which a request is below
    zero by more than its band (`_breaches`), where the next segment stops the run.

    A problem that reads a rate or a result of another set that moves between moments follows that
    set (`following`, `ways.Ways.integration`): a segment ends by the end of the next step of each way
    that it follows, and its trial states read their rates on those steps. Nothing happens where such
    a step ends: the answer there is untraced, and the next segment starts from the state there (`step`),
    as after a cut. A set of stores that reads the rates of a moving solver stops the run
    (`moving_read`)."""

    method = MOVING_DECLARED
    samples_at_opening = True
    _unread = _UNREAD
    # Its state (`Way.state`) beyond the state of its step (`MovingTransfers`): the flags of its stores,
    # the branches and keyed rows of its region, which `restored` installs again, and the rest of a
    # segment that a moment kept (`kept`).
    saved = 'low high region.signs region.rows kept'
    derived = (
        'region switch_layers switch_origins jumps held_problem still_rows atol step_atol rtol cap_turns '
        'prefix snapped trial armed following rated'
    )

    def __init__(self, run, sets, values, t, keys, saved=None):
        super().__init__(run, sets, values, t, keys, saved)
        self.evaluations = 0  # the evaluations of the rates (`_integrated_rates`)
        self.brief, self.brief_from = 0, None  # the steps in a row shorter than a moment (`loop.stalled`)
        self.last_step = None  # the first step of the next solver (`loop.solver`)
        self.t = self.t0
        self.held_comparisons = None
        self.low, self.high = self.faces.flags(self.y)
        self.pending = self.prefix = None
        self.snapped = False  # wait at the moment until the other ways have arrived
        self.trial = None
        self.armed = None  # the bounds that the stores of the segment watch (`_bounds`)
        numerics = self.plan.numerics
        # Radau already scales its relative term with the current inventory. The absolute
        # floor belongs to the unit and must be the same when this instance is restored.
        self.atol = np.array([run.amount_tolerance(name) for name in self.stores])
        self.amounts = MovingAmounts(len(self.leg_rows), t, None)
        self.amounts.clock_legs(self.leg_rows, self.place, self.plan, run.env)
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
        # The rows of the stores of the set that the problem reads, where these are all that it reads of
        # what moves between moments: no time, no stepped value, no rate or result of another set and
        # no store of another set; else None (`_still`). A problem that reads nothing that moves between
        # moments holds (`held_problem`).
        moved = dependencies.leaves & self.plan.moving
        self.still_rows = (
            None
            if dependencies.time
            or dependencies.stepped
            or self.connected.rates
            or not moved.issubset(self.place)
            else np.array(sorted(self.place[name] for name in moved), dtype=int)
        )
        self.held_problem = self.still_rows is not None and not len(self.still_rows)
        # The ways that give the rates and results that move which the problem reads, by name: each
        # segment ends by the end of their next steps (`peek`), and reads their rates on them.
        self.following = run.ways.producers(self.connected.rates)
        formulas = {
            name: value.node
            for name in dependencies.formulas | {node.name for node in fields}
            if (value := self.plan.values.get(name)) is not None and value.kind in (FORMULA, RATE)
        }

        def moving(node):
            # What a node reads now (`Plan.reads_now`, as `Triggers.moving_reads` reads it).
            expansion = self.plan.reads_now(self.plan.field_inputs(self.plan.expansion(node)))
            return (
                expansion.time
                or not expansion.leaves.isdisjoint(self.place)
                or not (expansion.leaves | expansion.formulas).isdisjoint(self.following)
            )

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
        keyed = (pair for name in self.region.lookups for pair in self.region.lookup_surfaces(name))
        self.jumps = stepping(sources, formulas, keyed)
        if defined or self.following:
            # The problem reads what it reads at the time of the trial state, through the region
            # (`Former._reader`): a rate that it follows moves inside a step.
            self.former.region = self.region
        self.switch_origins = integrate.flow_switches(settings.items(), formulas, moving)
        # The settings that read a switch or a keyed read on the sides of a segment (`note_rates`).
        names = [name for flow in self.flows for name in self.plan.settings_of(self.plan.flows[flow])]
        self.rated = rate_switches(self.plan, names, set(lookups))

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
        """Install the sides of the switches of the region from the state at time t (`surfaces.py`),
        layer by layer (`integrate.switch_layers`, by `MovingTransfers._switch_signs`): a fixed clock,
        the side that it gives; off its band, the side where a switch is; a contact, the case of its
        changes over a short time on its two sides along the solver's answers (`surfaces.case`,
        `surfaces.leaving`, by differences: `surfaces.difference`). A switch whose rates do not step (of
        `min`, `max`, `clip` or `abs`) gives one rate on its two sides at the switch: it takes the side
        to which the answers move it, or its band, all of them along one field. Where the state cannot
        read a contact over the short time, or a side has no answer there, the segment reads its
        comparison at each state.
        The solver's answers do not rest on a switch: where the state would rest on one, the run stops
        (`method_cannot_hold`)."""
        region = self.region
        self.held_comparisons = None
        if not region.surfaces:
            return
        self.former.region = region
        region.set({}, {})
        comparisons = self.plan.units.comparisons
        _, _, clocks = integrate.clock_sides(
            region.surfaces, t, self._side(t, self.y), self._operand_moves, contacted
        )

        def choose(signs):
            region.set(signs, region.selected_rows(self.run, signs, self._side(t, self.y)))

        def fields():
            y, missed = self._held(self.y), set()

            def slope(pair):
                def changes(at, state, rates):
                    try:
                        return difference(pair, self._side, at, state, rates, comparisons.factor)
                    except _UNREAD:
                        missed.add(pair)
                        return math.nan, math.inf

                return changes

            def along(pairs):
                ways = leaving(
                    [slope(pair) for pair in pairs], self._branch_rates, t, y, self._branch_rates(t, y)
                )
                return dict(zip(pairs, ways, strict=True))

            return along, missed, _UNREAD

        def cased(pair, found, minus, plus):
            if found == REST:
                raise SimulationError(
                    loop.stopped(
                        t,
                        f'the state rests on the switch {switch_text(pair)}, where each side moves it onto '
                        'the switch (docs/design/decisions.md, change 38), and the solver '
                        f'{self.declared.id} does not average its answers on a switch',
                    ),
                    kind='method_cannot_hold',
                )
            if found == REPEL:
                self.recorder.entry(t, 'repel', switch_text(pair), sides=(minus, plus))
            return 0 if found == REPEL else found

        signs = dict(clocks)
        choose(signs)
        self.held_comparisons = self._held_comparisons(t, self._held(self.y))
        self._switch_signs(t, self.y, signs, clocks, lambda pair: pair in contacted, choose, fields, cased)
        if region.lookups:
            rows, ranks = region.rank_members(
                self.run,
                region.signs,
                t,
                self.y,
                self._side,
                self._branch_rates,
                self._operand_moves,
                contacted,
            )
            region.set(region.signs | ranks, rows)
        self.note_rates(t, region.signs, region.rows)

    def _held_flags(self):
        return self.low, self.high

    def _operand_moves(self, node):
        return self.run.triggers.moving_reads(node)

    def _event_store(self, row):
        """An event of a step names a store by its name."""
        return self.stores[row]

    def _event_words(self, owner, kind):
        return f'a {kind} event of {owner}'

    def _stopped_way(self):
        return f' (the solver {self.declared.id})'

    def _located(self):
        return self.pending.event or ()

    def answers_at(self, t, incoming, flows):
        """Publish every result of one trial answer, including the requests carried by its legs."""
        if self.pending is None:
            return super().answers_at(t, incoming, flows)
        # Prepare the fit before the stages change any inputs. Commit it only after the
        # entire incoming answer succeeds, including the solve at the endpoint.
        pieces = list(self._pieces(t)) if incoming and t > self.t else None
        answer = self._at(t, self._state(t))
        if pieces is not None:
            self.prefix = t, pieces, answer
        flows, results, _, requests, _ = answer
        return self._published(flows, results, requests)

    def _held(self, y):
        """A state within the stores' bounds, preserving the accepted coordinates of held stores: what the
        problem reads at a trial state, which the solver may put a tolerance past a bound that a store
        reaches in the step (the step then ends there, `_bounds`)."""
        return self.faces.trial(np.asarray(y[: len(self.stores)], dtype=float))

    def _net(self, flows):
        """The rate of change of each store from the values of the flows."""
        inflow, outflow = self._through(flows)
        return inflow - outflow

    def _at(self, t, y):
        """(flows, results, the rate of each store, the requests, the arrays of the problem) at a trial
        state: the answer of an untraced solve there, with the stores flagged on their bounds as the
        segment holds them."""
        self.trial, self.former.accepted = self._held(y), False
        try:
            flows, results, arrays, _ = self.answer(float(t), self.low, self.high)
            return flows, results, self._net(flows), self.former.requests, arrays
        finally:
            self.trial, self.former.accepted = None, True

    def _read(self, t, y):
        """The answer at a trial state for a read of the way (`rate_at`, `level_at`, `drift`): the answer
        of `_at`, after which what a checkpoint holds of the solver is as it was: the requests of the
        problem that the former formed last, the last answer of the solver and the basis where its next
        solve starts (`Ways.held_answer`). So a read of the way changes nothing that a later step
        solves, or that a checkpoint saves."""
        ways, name, former = self.run.ways, self.declared.id, self.former
        requests, held = former.requests, ways.held_answer(name)
        try:
            return self._at(t, y)
        finally:
            former.requests = requests
            ways.answer_again(name, held)

    def _trial(self, t, y):
        """The answer at a trial state of a step (`_at`), and whether the branches that the segment holds
        gave it. Past its switch, a branch that the segment holds can have no answer (a limit `<= fmax(0
        L/h, x)` held on x, where x falls below zero): the program's own branches answer there, as the
        request that the program writes does past its switch (`Former.asked`). So the step goes on past
        the switch, and the segment ends at the switch, which `_switches` finds on the step."""
        try:
            return self._at(t, y), True
        except loop.FAILED as problem:
            region = self.region
            if failures.is_budget(problem) or not (region.signs or region.rows):
                raise
            held = region.signs, region.rows
            region.set({}, {})
            try:
                return self._at(t, y), False
            except loop.FAILED:
                raise problem from None
            finally:
                region.set(*held)

    def _branch_rates(self, t, y):
        """Use the solved departure decision when picking a side, preserving the physical integrals."""
        flows, _, net, requests, arrays = self._at(t, y)
        held = self.low | self.high
        return self._face_rates(flows, held, arrays, requests) if held.any() else net

    def _derivative(self, t, y):
        """The rate of each store at a trial state (`_moving`)."""
        flows, _, net, requests, arrays = self._at(t, y)
        return self._moving(flows, net, requests, arrays)

    def _moving(self, flows, net, requests, arrays):
        """The rate of each store from an answer, as the loop integrates it: a free store moves at its
        net rate; a store held on one bound at the rate that the departure comparison allows it away
        from that bound (`_face_rates`), zero where the comparison keeps it there (`books.py`); a store
        held on both of its bounds stays. So a held store leaves the band of its bound (the event
        `release` of `StockFaces.armed`) only where the rule of every method releases it
        (`surfaces.held_flags`)."""
        held = self.low | self.high
        if not held.any():
            return net
        rate = self._face_rates(flows, held, arrays, requests)
        rate[self.low & self.high] = 0.0
        return rate

    def _integrated_rates(self, t, y):
        """The field of the loop at a trial state: the rate of each store (`_moving`), then the
        physical rate of each leg, whose amount the state integrates from the start of the segment
        (the legs never enter the problem; only the accepted dense prefix is booked). Each evaluation
        counts against the budget of evaluations of the run."""
        self._spend(1)
        return self._field(t, y)[0]

    def _field(self, t, y):
        """The field at a trial state (`_integrated_rates`, which counts it), and whether the branches
        that the segment holds gave its answer (`_trial`)."""
        (flows, _, net, requests, arrays), held = self._trial(t, y)
        moving = self._moving(flows, net, requests, arrays)
        return np.concatenate((moving, self.physical_rates(flows, requests))), held

    def _read_field(self, solution):
        """The field of the reads of the step cap inside the step of the dense `solution` (`loop.Cap`):
        the field of the loop (`_integrated_rates`). Where the problem reads nothing that moves in the
        step (`_still`), each read forms the same problem, with the flags and the branches that the
        segment holds, and the solver gives it the same answer, so the first read keeps the field
        (`_held_read`) and a later read takes it again (`_again`). With `failures.FAST_PATHS_CHECKED`
        each read is made, and must give what the step keeps."""
        if not self._still(solution):
            return self._integrated_rates
        kept = None

        def read(t, y):
            nonlocal kept
            if kept is None:
                change, kept = self._held_read(t, y)
            elif failures.FAST_PATHS_CHECKED:
                change = self._integrated_rates(t, y)
                self._same_read(kept, change, t)
            else:
                change = self._again(kept, t)
            return change

        return read

    def _still(self, solution):
        """Whether the problem reads nothing that moves in the step of the dense `solution`: it reads no
        value that moves between moments other than the stores of its set (`still_rows`), and each of
        these that it reads keeps its value through the step (its row of the step's polynomial is zero,
        so the dense output gives it the value at the start of the step at each time)."""
        rows = self.still_rows
        return rows is not None and not np.any(solution.Q[rows])

    def _held_read(self, t, y):
        """A read of the field (`_integrated_rates`), and what a later read of the step takes again of
        it (`_again`): the field, the requests of its problem, and whether a request of its problem was
        below zero at the trial state (`Former.below`). None where the program's own branches gave the
        answer (`_trial`): each read of the step is then made."""
        former = self.former
        self._spend(1)
        before, former.below = former.below, False
        try:
            change, held = self._field(t, y)
        finally:
            below, former.below = former.below, before or former.below
        return change, ((change.copy(), former.requests, below) if held else None)

    def _again(self, kept, t):
        """A read of the field at time t in a step whose reads give one answer (`kept`, `_held_read`):
        what a read leaves, with no problem formed or read. It counts as an evaluation, and the former is
        as the read of its problem at time t leaves it (`Former.same`): its time, the requests of the
        problem, and the mark of a request below zero. It gives the field, an array of its own."""
        change, requests, below = kept
        self._spend(1)
        former = self.former
        former.t, former.requests = float(t), requests
        if below:
            former.below = True
        return change.copy()

    def _same_read(self, kept, change, t):
        """Stop where a read of the field that the step made again at time t gives another answer than
        the one that the step keeps (`failures.FAST_PATHS_CHECKED`)."""
        held, requests, _ = kept
        if not (np.array_equal(change, held) and np.array_equal(self.former.requests, requests)):
            raise InternalFault(
                f'the solver {self.declared.id} kept a read of the step cap at t = {digits(t)} h that is not '
                'the read there'
            )

    def _pattern(self):
        """The sparse pattern of the Jacobian of the field: each rate can read each store, and no rate
        reads the amount of a leg, so SciPy's differences move only the stores."""
        size = len(self.stores) + len(self.leg_rows)
        pattern = np.zeros((size, size))
        pattern[:, : len(self.stores)] = 1.0
        return pattern

    # ---- segments ----------------------------------------------------------------------------------

    def _settle(self, t, contacts=(), departing=()):
        """At time t: a store held on a bound whose answer moves it off is released, until the
        flags hold; then the answer there is the present (a traced solve). Where the answer with a
        released store free moves it back past its bound, no answer holds just after t: the run
        stops by name (`DeclaredWay._settled`). A store that the steps through t moved toward a bound
        inside its band is free where the answer goes on moving it there (`Run.approaching`)."""
        self.next_course()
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
                flows, _, arrays, _ = answered['answer']
                return self._used_rates(flows, watched, arrays)
            finally:
                self.trial = None

        going = np.array(self.run.approaching(self.stores, t, self.y), dtype=int)
        self.low, self.high = held_flags(
            self.low,
            self.high,
            nets,
            lambda i: self.stores[i],
            *self._who(),
            going=going,
            rests=self.faces.rests(going),
        )
        flows, results, _, traced = answered['answer']
        self._trace_answer(t, traced, solved=True)
        changed = self._publish(t, flows, results)
        if self.held_problem:
            self.amounts.held_solution(self.physical_rates(flows), t)
        for s, store in enumerate(self.stores):
            self.recorder.add(store, t, float(self.y[s]), 0.0)
        return changed

    def _next(self, until):
        """The next segment from the present: the steps of the integration loop toward `until`
        (`loop.accept_step`), to the end of the window or to the first event of a step, which ends the
        segment there. A time at which a request on the clock meets a hard limit on the clock
        (`cap_turns`, `_turns`) ends the step there, a kink of the answers (`loop.KINK`), and the segment
        with it: the pieces of the record are fitted to each segment (`_pieces`), so none spans the
        kink. Where the loop stops the run in a step after steps that it accepted, the segment ends at
        the last of them (a plain one, which the run commits), and the next segment starts there. The
        segment is a trial from the time of the way, and each of its steps a trial from the time of the
        solver (`Run.trial`)."""
        numerics = self.plan.numerics
        start = self.t
        with self.run.trial(start):
            self.former.below = False
            solver = loop.solver(
                self._integrated_rates,
                start,
                np.concatenate((self.y, np.zeros(len(self.leg_rows)))),
                until,
                step=self.last_step,
                rtol=self.rtol,
                atol=self.step_atol,
                sparsity=self._pattern(),
            )
            self._test_requests(start, self.y)  # the start of the segment, which the solver evaluated
            cap = loop.Cap(
                self.run.cap,
                self._read_field,
                self.rtol,
                self.step_atol,
                numerics.crossing,
                rows=self._compared,
            )
            self.armed = self.faces.armed(self.low, self.high, releases=self.y)
            guard = self.guard_for(self.region.signs)
            times, outputs, plain = [start], [], False
            while True:
                try:
                    with self.run.trial(float(solver.t)):
                        step, events = loop.accept_step(
                            solver,
                            (self._bounds, self._releases, self._switches, self._turns, self._breaches),
                            guard=guard,
                            counter=self,
                            crossing=numerics.crossing,
                            failed=self._failed,
                            first=start,
                            cap=cap,
                            accepted=self._test_requests,
                        )
                except SimulationError:
                    if not outputs:
                        raise
                    plain = True
                    break
                times.append(float(step.solution.t))
                outputs.append(step.solution)
                if step.ended or solver.status == 'finished' or events:
                    break
            # A kink ends the segment with no event of it: the problem is solved there again (`step`).
            events = [event for event in events if event[2] != loop.KINK]
            # The level of each store at the start: a held problem records its line from there.
            openings = dict(zip(self.stores, self._held(self.y).tolist())) if self.held_problem else None
        if plain:
            return Segment(start, times[-1], OdeSolution(times, outputs), None, True, openings)
        return Segment(start, step.end, OdeSolution(times, outputs), events, False, openings)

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

    # The watches of a step (`loop.accept_step`): each gives (time, owner, kind) on the dense solution of
    # the step.

    def _breaches(self, solution, start, end, y):
        """The first time on the step at which a request is below zero by more than its band (the rule of
        its sign, `engine.requests`), where a trial state of the step had a request below zero
        (`Former.below`): read at each time of `loop.reads` and located between two reads to the
        crossing tolerance (`locate.first_change`), as `Sparse._breaches` does. Each read is of the
        request that the segment holds (`Former.breach`), at the state that the problem reads there
        (`_held`), and is an observation: it charges no evaluation. A switch that changes before it ends
        the step first. Else the step ends at that time, and so does the segment: the next segment,
        which starts there, stops the run there with the kind `bad_setting` (`_test_requests`;
        docs/design/decisions.md, change 48)."""
        former = self.former
        if not former.below:
            return
        found = {}

        def breached(t):
            """The place of the first request that stops the run at time t, or None."""
            if t not in found:
                trial = self.trial
                try:
                    self.trial = self._held(solution(t))
                    found[t] = former.breach(t)
                except loop.FAILED:
                    found[t] = None  # a read that fails, as an evaluation of the step can, finds none
                finally:
                    self.trial = trial
            return found[t]

        def kept(t):
            return 1.0 if breached(t) is None else -1.0

        if breached(start) is not None:
            return  # the test of the state that the step starts from stands
        crossing = self.plan.numerics.crossing
        for before, after in pairwise(loop.reads(start, end, self.run.cap)):
            if breached(after) is not None:
                at = first_change(
                    kept, before, after, place=CROSSING, crossing=crossing, accepted=(1.0, -1.0)
                )
                at = after if at is None or breached(at) is None else at
                yield at, former.connections[breached(at)].name, 'request'
                return

    def _bounds(self, solution, start, end, y):
        """The stores that reach a bound, and the held stores that leave the band of theirs (`armed`)."""
        for at, row, kind in self.armed.crossings(solution, start, end):
            yield at, self.stores[row], kind

    def _turns(self, solution, start, end, y):
        """The first time on the step at which a request on the clock meets a hard limit on the clock
        (`turn_in`): a kink of the answers (`loop.KINK`)."""
        at = self.turn_in(start, end)
        if at is not None:
            yield self._turn(at)

    def _switches(self, solution, start, end, y):
        """The physical comparisons that change branch on the step, and the bands of equality that the
        state leaves: each read at each time of `loop.reads` (the start of the step, each multiple of the
        step cap inside it, its end), and located between the two reads where its side changes."""

        def reader(t):
            return self._side(t, solution(t))

        reads = list(pairwise(loop.reads(start, end, self.run.cap)))
        for pair, sign in self.region.signs.items():
            for before, after in reads:
                at = integrate.switch_time(pair, reader, before, after, self.plan.units, sign)
                if at is not None:
                    yield at, pair, 'switch' if sign else 'band exit'
                    break

    def _state(self, t):
        """The state of the stores at time t, each within its bounds (`_held`): at the time of the way and
        before it, its present state; after it, on the next segment."""
        segment = self.pending
        if segment is None or t <= self.t:
            return self._held(self.y)
        return self._held(self._dense(segment.solution, min(t, segment.solution.ts[-1])))

    def _pieces(self, end):
        """Fit the incoming stores, flow rates and solver results using their segment's inputs, from the
        time of the way to `end`: from the start of the segment, or from the moment that kept it last
        (`cut`)."""
        start = self.t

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
        """Book the incoming segment through `end`, before the stages of a moment there: from the time of
        the way, which is the start of the segment or the moment that kept it last (`cut`), each part
        of the segment once."""
        segment = self.pending
        if segment is None or end <= max(self.t, self.amounts.through):
            return
        if self.amounts.through != self.t:
            raise InternalFault(
                f'the legs are booked through {digits(self.amounts.through)} h, not through the time of '
                f'the way, {digits(self.t)} h'
            )
        self._book(segment.solution, self.t, end)

    def _transfer_amount(self, solution, start, end):
        """What the legs carry from start to end of a segment: they are integrated with the stores, from
        the start of the segment, and read through the kept state (`_dense`). From a later start (the
        moment that kept the segment last, `cut`), what they carried to end less what they carried to
        start. The books take it (`commit_through`), and a read of the pending segment, which keeps the
        last amounts (`_pending_amounts`, `_amounts`)."""
        carried = self._dense(solution, end)[len(self.stores) :]
        if start == solution.t_min:
            return carried
        return carried - self._dense(solution, start)[len(self.stores) :]

    def record_through(self, end, recorder=None):
        """Record the incoming answer, to the booked position at most, while the trial solves still see
        their original inputs."""
        end = min(end, self.amounts.through)
        if self.pending is None or end <= self.t or self.reached(end):
            return
        pieces = self.prefix[1] if self.prefix is not None and self.prefix[0] == end else self._pieces(end)
        self._record_pieces(pieces, end, recorder)

    def _commit(self, end):
        """Apply the incoming prefix, then bring the stores to the moment."""
        self.advance(end)
        self.y = self._state(end)
        self.t = end
        self.pending = self.prefix = None
        self.next_course()

    # ---- the interface of a way (`ways.py`) --------------------------------------------------------

    def begin(self):
        """The answer at the start of the instance; the first segment is made when the run asks."""
        self._settle(self.t0, self.run.consumed_in(self.region.surfaces, self.t0))

    def make_next(self):
        """Make the next segment, where the way has none (`_next`): to the end of the window, and of
        the next step of each way that it follows (`following`), which makes its own first."""
        if self.snapped or self.pending is not None:
            return
        window = self.run.limit
        followed = dict.fromkeys(self.following.values())
        for way in followed:
            way.make_next()
        until = min((window, *(way.peek() for way in followed)))
        if self.t >= until:
            return  # a way that it follows commits its step that ends here first
        self.pending = self._next(until)
        self.pending.followed = until < window
        self.next_course()

    def peek(self):
        """The end of the next segment (`make_next`), or inf for a way with none: a read."""
        return math.inf if self.snapped or self.pending is None else self.pending.end

    def arrive(self, t, through):
        """`Way.arrive`: the way has no queue of lines to prune (`HeldLines.arrive`). Its next
        segment is made between moments (`Ways.make_next`), and a way with none there has none
        here: the ways that it follows arrive after it (`Ways.cut_order`), so their next steps end
        where they ended."""
        return Way.arrive(self, t, through)

    def step(self, levels=()):
        """Commit the next segment; at an event a store meets or leaves its bound, and the problem
        is solved there. Gives the stores and the rates and results that change, and whether an
        event ended the segment (a plain segment, which ends before a failure, has none). Where the
        segment ends at no event, at the end of a step of a way that it follows, the answer there is
        untraced, as at a cut (`cut`)."""
        segment = self.pending
        passing = segment.followed and not segment.event and not segment.plain
        answer = self._at(segment.end, self._state(segment.end)) if passing else None
        self._commit(segment.end)
        due = segment.due(self.run.clock.reach(segment.end))
        if due:
            self._put_contacts(due)
        for name in levels:
            if name in self.place:
                self.y[self.place[name]] = levels[name]
        if passing:
            self._present(answer)
        if segment.plain or passing:
            return list(self.stores), sorted(set(self.recorded) | set(self.connected.results)), False
        contacted = {pair: at for at, pair, kind in due if kind == 'switch'}
        departing = [name for _, name, kind in due if kind == 'release']
        changed = self._settle(segment.end, contacted, departing)
        return list(self.stores), sorted(set(changed) | set(self.recorded)), bool(segment.event)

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
                if kind in ('release', 'band exit', 'request'):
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
        """The run stands at time t. A segment that the moment keeps (`MovingTransfers.outlasts`: it goes on
        past the band of t with no contact in it) keeps its rest, as a step of the sparse integrator
        does (`Sparse.cut`): the moment books and records it through t before its stages
        (`Ways.accept_incoming`), since its record solves its problem again and a stage can write
        what the problem reads; the stores stand at their levels on the segment there, and the answer
        there is the present. No new curve starts at t, and the course of the set holds. The rest of
        the segment is the plain data that a checkpoint saves (`kept`). Any other segment ends at t:
        the segment up to t is committed, the answer there is the present, and the next segment starts
        there; a segment that starts at t is made again after the moment."""
        segment = self.pending
        self.snapped = False
        if segment is None:
            return
        if self.outlasts(t):
            if t > self.t:
                answer = self._answer_at(t)
                first = segment.start == self.t
                self.advance(t)
                self.y, self.t, self.prefix = self._state(t), t, None
                if self.held_problem:
                    segment.openings = dict(zip(self.stores, self._held(self.y).tolist()))
                self._present(answer)
                if first:
                    self.kept = self.kept  # the numbers that a way made again from the data holds
            return
        if t <= self.t:
            self.pending = None
            self.next_course()
            return
        answer = self._answer_at(t)
        self._commit(t)
        self._present(answer)

    def _answer_at(self, t):
        """The answer at time t on the next segment (`_at`): the one that the opening of a moment there
        gave (`answers_at`), else a solve there."""
        if self.prefix is not None and self.prefix[0] == t:
            return self.prefix[2]
        return self._at(t, self._state(t))

    def _present(self, answer):
        """An answer at the time of the way (`_at`) is the present: the values of its flows, its results
        and the requests of its problem."""
        flows, results, _, self.former.requests, _ = answer
        self.value[:] = flows
        self.results.update(results)

    @property
    def kept(self):
        """The rest of a segment that a moment kept (`cut`), as plain data (numbers, texts, yes/no, None and
        tuples of them), which a checkpoint saves: its start, its end, whether it is plain and whether it
        ends where a step of a way that it follows ends, the times of its steps and the dense output of
        each (`_output_data`), its events (`_event_data`), and the levels at which the history of a held
        problem opens. None where no moment kept the segment."""
        segment = self.pending
        if segment is None or not segment.start < self.t:
            return None
        solution, openings = segment.solution, segment.openings
        return (
            (
                'segment',
                (float(segment.start), float(segment.end), bool(segment.plain), bool(segment.followed)),
            ),
            ('times', tuple(solution.ts.tolist())),
            ('steps', tuple(map(self._output_data, solution.interpolants))),
            ('events', None if segment.event is None else tuple(map(self._event_data, segment.event))),
            (
                'openings',
                None if openings is None else tuple((name, float(openings[name])) for name in openings),
            ),
        )

    @kept.setter
    def kept(self, data):
        """Install a kept segment from its data (`kept`): a way that a checkpoint makes again does at load,
        and the live way does where a moment first keeps the segment, so that both hold the same
        numbers. Each switch of its events is the switch of the region of the way."""
        found = dict(data)
        start, end, plain, followed = found['segment']
        steps = [self._output_of(parts, notes) for parts, notes in found['steps']]
        pairs = {switch_texts(pair): pair for pair in (*self.region.surfaces, *self.region.signs)}
        events = found['events']
        if events is not None:
            events = [self._event_of(event, pairs) for event in events]
        openings = found['openings']
        segment = Segment(
            start,
            end,
            OdeSolution(found['times'], steps),
            events,
            plain,
            None if openings is None else dict(openings),
        )
        segment.followed = followed
        self.pending = segment

    def _pending_amounts(self, t):
        return self._amounts(self.pending.solution, self.amounts.through, t)

    def _incoming_state(self, t):
        segment = self.pending
        return None if segment is None or t <= self.t else self._dense(segment.solution, t)

    def _state_through(self, t):
        """The state at time t that the segment through t gives, as the way commits it there (`_commit`,
        `cut`)."""
        if self.pending is None or t <= self.t:
            return self.y if t == self.t else None
        return self._state(t)

    def _switch_field(self, t, y):
        return self._branch_rates(t, y)

    @contextmanager
    def _trial_reads(self):
        """Reads at a trial state (`MovingTransfers.held_sides`), after which what a checkpoint holds of
        the solver is as it was, as after a read of the way (`_read`)."""
        ways, name, former = self.run.ways, self.declared.id, self.former
        requests, held = former.requests, ways.held_answer(name)
        try:
            yield
        finally:
            former.requests = requests
            ways.answer_again(name, held)

    def level_at(self, name, t):
        """The value of a store, or of a result, at a time inside the present window; of a store,
        before the next segment is made (at a moment), along its present rate (`drift`)."""
        s = self.place.get(name)
        if s is not None:
            if self.trial is not None:
                return float(self.trial[s])
            if self.pending is None and t > self.t:
                return self._drifted(s, t)
            return float(self._state(t)[s])
        if self.pending is None or t <= self.t:
            return self.results[name]
        return self._read(t, self._state(t))[1][name]

    def drift(self):
        """The rate of each store at the present state, a store held on a bound at zero: what a
        condition read after a moment, at the first time that the run tells apart from it
        (`Clock.apart`), follows before the next segment is made, as a line follows its rate. It is the
        answer of an untraced solve there, which a read makes (`_read`)."""
        flows, _, net, requests, arrays = self._read(self.t, self.y)
        return self._moving(flows, net, requests, arrays)

    def breaks(self, start, end):
        """The times strictly between start and end at which the form of the next segment changes:
        the ends of its steps."""
        segment = self.pending
        if segment is None:
            return []
        return [float(at) for at in segment.solution.ts.tolist() if start < at < end]

    def motion(self, weights):
        """How the sum of the stores of `weights` ({store: weight}) moves over a piece inside one step
        of the next segment (`continuous/dense.py`), as the function of a piece (`Way.motion`): the
        cubic of the step of the loop that holds the piece, which the run reads as it is; before
        that segment, the present state."""
        rows, w = self._weighted(weights)
        forms = {}

        def piece(start, end):
            segment = self.pending
            if segment is None or end <= self.t:
                return dense.held(self._held(self.y)[rows], w)
            solution = segment.solution
            k = int(np.searchsorted(solution.ts, 0.5 * (start + end), side='right')) - 1
            output = solution.interpolants[min(max(k, 0), len(solution.interpolants) - 1)]
            return self._form_of(forms, output, rows, w)(start, end)

        return piece

    def rate_at(self, name, t):
        """What the solver gives of a flow at a time inside the present window."""
        f = self.row[name.rsplit('.', 1)[0]]
        if self.pending is None or t <= self.t:
            return float(self.value[f])
        return float(self._read(t, self._state(t))[0][f])

    def _present_state(self):
        """The state of the stores, each within its bounds (`_held`)."""
        return self._held(self.y)


class _Asked:
    """The requests of the connections, as `Network.carried` reads them."""

    def __init__(self, request):
        self.request = request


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
