"""The allocated vector field of a run: rates, allocation where a bound holds a stock, and the
structural Jacobian pattern."""

from __future__ import annotations

import math

import numpy as np

from ...expressions import ExpressionError, compile_program, evaluate, names_in
from .. import departure
from ..allocation import Allocation
from ..failures import SimulationError
from ..requests import requests, within_band
from .integrate import branch_expression
from .system import Formulas


def finite(value, where, diagnostics):
    value = float(value)
    if not math.isfinite(value):
        raise SimulationError(f'Nonfinite {where}', diagnostics, kind='bad_setting')
    return value


class Field:
    """The rate of every quantity at one time and state. The rates that the flows ask are
    allocated where an active bound holds a stock."""

    def __init__(self, system, run, context):
        self.system = system
        self.run = run
        self.context = context  # the formulas, the diagnostics and the settings (`system.Context`)
        self.leg_rates = None
        self.guard_for = None
        self.paired_requests = None
        self.physical_face_net = None
        self.branches = {}
        # Whether a trial state asked a rate below zero since the last test of the states that the
        # solver accepted (`accepted`).
        self.below = False
        self._expressions = {}
        self._program = None
        self._pattern = None
        # The faces change only between segments; their arrays serve every evaluation of a segment.
        self._faces = {}
        self._value_programs = {}  # `values_program`, by its sources
        # What each flow delivers of what it asks at the active bounds (`engine/allocation.py`).
        self.allocation = Allocation(system)

    def choose(self, signs):
        if signs != self.branches:
            self.branches = signs
            self._expressions.clear()
            self._program = None

    def expression(self, node):
        if not self.branches:
            return node
        if node not in self._expressions:
            self._expressions[node] = branch_expression(node, self.branches)
        return self._expressions[node]

    def environment(self, at, state):
        return self.context.environment(at, state, self.run.store)

    def branch_environment(self, at, state):
        """A root's operands or a slow rate evaluation, with nested formula branches held."""
        if not self.branches:
            return self.environment(at, state)
        context = self.context
        data = {**context.values, **dict(zip(context.states, state)), **self.run.store, 't': at}
        return Formulas(
            data,
            {name: self.expression(node) for name, node in context.order},
            context.missing,
            context.units,
        )

    def operands(self, at, state):
        """Read switch operands, including named formulas, on the installed branches."""
        env = self.branch_environment(at, state)
        return lambda node: float(evaluate(self.expression(node), env, self.system.units))

    def compiled(self, at, state):
        """The rate that each flow asks, from one generated program of the run that computes the
        formulas that the rates read: the inputs are literals in it, and it reads the time, the store
        and the state directly."""
        s = self.system
        if self._program is None:
            outputs = [f.rate for f in s.flows.values()]
            order = [(name, self.expression(node)) for name, node in self._formulas_for(outputs)]
            outputs = [self.expression(node) for node in outputs]

            def read(name):
                # The state is checked once, before the program runs (below).
                if name in s.index:
                    return f'Y[{s.index[name]}]', True
                return s.read(name)

            try:
                self._program = compile_program(
                    order,
                    outputs,
                    constants=s.known,
                    units=s.units,
                    read=read,
                    arguments=('Y', 'T', 'S', 'V', 'R'),
                    write=False,
                    lean=True,  # a failure goes to the interpreted path, which reports it
                )
            except (SyntaxError, RecursionError, ValueError):
                self._program = False  # a program too deep for Python: the interpreter evaluates each value
        if not self._program or not np.all(np.isfinite(state)):
            return None  # the interpreted path reports a value that is not finite
        try:
            out = np.array(
                self._program(state.tolist(), float(at), self.run.store, s.values, s.units), dtype=float
            )
        except (ArithmeticError, ValueError, TypeError, KeyError):
            return None  # the interpreted path reports the failing expression
        if not np.all(np.isfinite(out)):
            return None
        return out

    def _formulas_for(self, sources):
        """The formulas that `sources` read, directly or through other formulas, in their order."""
        needed, pending = set(), list(sources)
        computed = dict(self.context.order)
        while pending:
            for name in names_in(pending.pop()):
                if name in computed and name not in needed:
                    needed.add(name)
                    pending.append(computed[name])
        return [(name, source) for name, source in self.context.order if name in needed]

    def values_program(self, sources):
        """`values(at, state)`: the values of `sources` from one generated program that reads the
        time, the store and the state directly and computes only the formulas that they read, with
        the semantics of evaluating them in an environment; None when it cannot be made."""
        s, run = self.system, self.run
        key = (tuple(sources), tuple(self.branches.items()))
        program = self._value_programs.get(key)
        if program is None:
            try:
                program = compile_program(
                    [(name, self.expression(node)) for name, node in self._formulas_for(sources)],
                    list(sources),
                    constants=s.known,
                    units=s.units,
                    read=s.read,
                    arguments=('Y', 'T', 'S', 'V', 'R'),
                    write=False,
                )
            except (SyntaxError, RecursionError, ValueError):
                program = False
            self._value_programs[key] = program
        if not program:
            return None
        return lambda at, state: program(state.tolist(), float(at), run.store, s.values, s.units)

    def _face_arrays(self, key):
        run = self.run
        found = self._faces.get(key)
        if found is None:
            zero = np.array(sorted(run.zero_faces), dtype=int)
            right = np.array(sorted(run.right_faces), dtype=int)
            found = self._faces[key] = (zero, right, np.nextafter(self.system.lower[right], np.inf))
        return found

    def rates(self, at, state, *, trial=False, allocation=False, watched=None):
        """The rate of each state. The departure comparison applies to the states on their active
        bounds, or to `watched` where given (`departure.settle` also compares the states that it just
        released)."""
        s, run = self.system, self.run
        lower, flows = s.lower, s.flows
        diagnostics = self.context.diagnostics
        run.evaluations += 1
        if run.evaluations > s.cfg.max_evaluations:
            raise SimulationError(
                'Numerical evaluation budget exceeded', diagnostics, kind='evaluation_budget'
            )
        # Integrators evaluate rejected internal stages outside the physical
        # domain. Extend the vector field using boundary values for those trial
        # stages only; stored/accepted states are never clipped and are checked.
        trial_state = s.faces.trial(state)
        # The faces and bounds hold through the evaluation; their keys are read once.
        zero_key = frozenset(run.zero_faces)
        zero_faces, right_faces, right_floor = self._face_arrays((zero_key, frozenset(run.right_faces)))
        bound_key = (frozenset(run.active_bounds), zero_key)
        trial_state[zero_faces] = lower[zero_faces]
        trial_state[right_faces] = np.maximum(trial_state[right_faces], right_floor)
        # A switch that the state crosses at the start of the segment is read on its far side while
        # the state is within its tolerance (`integrate.starting_sides`).
        for i, low, high, number in () if self.branches else run.switches:
            if low <= trial_state[i] <= high:
                trial_state[i] = number
        if not self.branches and run.clock is not None and run.clock[0] <= at <= run.clock[1]:
            at = run.clock[2]
        # The rates of the states that are no flow: a component has none.
        base = np.zeros(len(run.y))
        requested = self.compiled(at, trial_state)
        if requested is None:
            # The one-expression path names the failing expression. A failure here is a numerical
            # failure of the run, never a root-location failure to retry with smaller steps.
            try:
                env = self.branch_environment(at, trial_state)
                requested = np.array(
                    [
                        finite(evaluate(self.expression(f.rate), env, s.units), f'flow {name}', diagnostics)
                        for name, f in flows.items()
                    ]
                )
            except ExpressionError as exc:
                raise SimulationError(
                    f'Rate evaluation failed at {at:g} h: {exc}', diagnostics, kind='evaluation'
                ) from exc
        # The sign of a request (`engine.requests`): a trial state integrates the request as it is, a
        # smooth continuation below zero included; an accepted state follows the rule (`accepted`).
        extended = trial and bool(np.any(requested < 0))
        if extended:
            self.below = True
        elif not trial and np.any(requested < 0):
            requested = self._requests(at, trial_state, requested)
        # The rates of the states, and the rates that the flows deliver, after the bounds.
        if self.paired_requests is not None and run.active_bounds:
            self.paired_requests(at, trial_state, requested, run.active_bounds)
        derivative, self.delivered = self.allocation.allocated(
            state, base, requested, run.active_bounds, run.zero_faces, bound_key
        )
        if run.active_bounds or watched is not None:
            held = np.zeros(len(state), dtype=bool)
            for row, _ in run.active_bounds:
                held[row] = True
            compared = held if watched is None else np.asarray(watched, dtype=bool)
        else:
            held = compared = None
        if compared is not None and compared.any():
            traffic = s.abs_flow_matrix @ np.abs(self.delivered) + np.abs(base)

            def terms(i):
                incoming, outgoing = [], []
                for sign, side in ((1, incoming), (-1, outgoing)):
                    side.extend(self.delivered[s.flow_matrix[i] == sign])
                    if sign * base[i] > 0:
                        side.append(sign * base[i])
                return incoming, outgoing

            derivative = departure.rates(derivative, traffic, compared, terms)
            if self.physical_face_net is not None and not allocation and held.any():
                for row in np.flatnonzero(
                    held & (derivative == 0) & (traffic > 0) & (s.lower != s.upper)
                ).tolist():
                    derivative[row] = self.physical_face_net(row, self.delivered)
        if not extended and np.any(derivative[s.monotone] < 0):
            name = next(name for i, name in enumerate(s.state_ids) if s.monotone[i] and derivative[i] < 0)
            raise SimulationError(f'Nondecreasing state {name} has a negative rate', kind='internal')
        return derivative

    def accepted(self, times, states):
        """Test the requests at the states that the solver accepted in a segment (`times[k]`,
        `states[:, k]`, k from 1) by the rule of their sign (`engine.requests`): the first state at
        which a request is below zero by more than its band stops the run. Only a segment in which a
        trial state asked a rate below zero is read (`below`). These evaluations test the segment:
        they count for no budget of the run."""
        if not self.below:
            return
        self.below = False
        run = self.run
        evaluations = run.evaluations
        try:
            for k in range(1, len(times)):
                run.evaluations = evaluations
                self.rates(float(times[k]), states[:, k])
        finally:
            run.evaluations = evaluations

    def _requests(self, at, state, requested):
        """What the flows ask at an accepted state, by the rule of the sign of a request
        (`engine.requests`). A held branch can continue below zero past its switch: there the
        request that the program writes, read with no branch held, decides."""
        s = self.system
        flows = [s.flows[name].rate for name in s.flow_ids]
        read = self.operands(at, state)
        authored = None
        if self.branches:
            env = self.environment(at, state)

            def authored(j):
                return evaluate(flows[j], env, s.units)

        within = within_band(s.units.comparisons, flows, read)
        return requests(requested, at, s.flow_ids, accepted=True, within=within, authored=authored)

    def jacobian_pattern(self):
        """Structural Jacobian sparsity, widened across the flows that share a stock."""
        if self._pattern is not None:
            return self._pattern
        s = self.system
        index, flows = s.index, s.flows
        matrix = np.eye(len(s.state_ids), dtype=bool)

        def dependency(expr):
            return [index[name] for name in s.expanded_names(expr) if name in index]

        def rows_of(flow):
            return [index[x] for x in (flow.source, flow.target) if x]

        linked = {}
        flow_rows, flow_dependencies = {}, {}
        for name, flow in flows.items():
            deps = dependency(flow.rate)
            deps += [index[flow.source]] if flow.source else []
            flow_rows[name], flow_dependencies[name] = rows_of(flow), deps
            for r in rows_of(flow):
                for j in deps:
                    matrix[r, j] = True
            for endpoint in (flow.source, flow.target):
                if endpoint:
                    linked.setdefault(endpoint, set()).add(name)
        # The flows that share a stock form one dependency component: a restriction at the stock
        # propagates through them all.
        components = []
        for members in linked.values():
            merged = set(members)
            remaining = []
            for component in components:
                if component & merged:
                    merged.update(component)
                else:
                    remaining.append(component)
            components = [*remaining, merged]
        for members in components:
            rows = [r for name in members for r in flow_rows[name]]
            deps = [j for name in members for j in flow_dependencies[name]]
            for r in rows:
                for j in deps:
                    matrix[r, j] = True
        self._pattern = matrix
        return matrix
