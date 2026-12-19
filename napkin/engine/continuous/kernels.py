"""The segment classifier and the exact kernels: constant-rate (affine) segments and positive linear
compartment segments, solved by their matrix exponential.

The matrix exponential (`expm`) is the scaling and squaring of the [13/13] Pade approximant
(Higham, "The scaling and squaring method for the matrix exponential revisited", 2005), made of
NumPy's products and one solve. SciPy's `expm` gives the same to rounding, but its compiled routine
took 4 to 10 ms for a 4 x 4 matrix where OpenBLAS runs on several threads on a loaded machine (7 us
on one): a linear chain of three compartments, whose record reads the exponential at each point of
each fit, took 9 to 12 s."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from ...core import expr as nodes
from ...core import linear as forms
from ...core import ops, signs
from ...core.errors import ExpressionError
from ...core.fold import PARTS, walked
from ...expressions import evaluate, names_in

# The coefficients of the [13/13] Pade approximant of the exponential, and the largest 1-norm for
# which it holds to double precision (Higham 2005, table 2.3).
_PADE = (
    64764752532480000.0,
    32382376266240000.0,
    7771770303897600.0,
    1187353796428800.0,
    129060195264000.0,
    10559470521600.0,
    670442572800.0,
    33522128640.0,
    1323241920.0,
    40840800.0,
    960960.0,
    16380.0,
    182.0,
    1.0,
)
_THETA = 5.371920351148152


def expm(matrix):
    """The exponential of a square matrix (see the module)."""
    a = np.asarray(matrix, dtype=float)
    norm = float(np.abs(a).sum(axis=0).max()) if a.size else 0.0
    squarings = max(0, math.ceil(math.log2(norm / _THETA))) if norm > _THETA else 0
    a = a / 2.0**squarings
    b, eye = _PADE, np.eye(len(a))
    a2 = a @ a
    a4 = a2 @ a2
    a6 = a2 @ a4
    u = a @ (a6 @ (b[13] * a6 + b[11] * a4 + b[9] * a2) + b[7] * a6 + b[5] * a4 + b[3] * a2 + b[1] * eye)
    v = a6 @ (b[12] * a6 + b[10] * a4 + b[8] * a2) + b[6] * a6 + b[4] * a4 + b[2] * a2 + b[0] * eye
    found = np.linalg.solve(v - u, v + u)
    for _ in range(squarings):
        found = found @ found
    return found


# The closed-form solutions of a segment, as values rather than closures so a record of them pickles.
@dataclass
class Affine:
    start: float
    initial: np.ndarray
    slope: np.ndarray

    def __call__(self, at):
        return self.initial + self.slope * (at - self.start)


@dataclass
class MatrixExponential:
    """The exact solution of a positive linear compartment segment, y' = A y + c from `initial` at
    `start`.

    A quantity whose rate reads no quantity (its row of A is zero) moves on a straight line,
    y + c (t - start). Only the others need the exponential, of the augmented matrix
    [[A, c], [0, 0]] of themselves and the quantities that they read (`columns`, in order of the
    state): the `block`. These quantities read no others, so the block alone gives their values, as
    the exponential of the whole augmented matrix does. `rows` are the places in `columns` of the
    quantities whose rates read quantities.
    """

    start: float
    initial: np.ndarray
    slope: np.ndarray
    columns: np.ndarray
    rows: np.ndarray
    block: np.ndarray

    def __post_init__(self):
        self._velocity = self.block[:-1, :-1] @ self.initial[self.columns] + self.block[:-1, -1]

    def _exponential(self, elapsed, column, *, twice=False):
        """The last column gives the integral of exp(A t) column, once or twice, divided
        by the returned factor. Scale *after* multiplying by elapsed so neither large rates
        nor long steps force extra squarings. A factor of 10^12 would add 40 squarings,
        amplifying roundoff at each one. The physical block remains intact for checkpoints."""
        n = len(column)
        width = n + (2 if twice else 1)
        matrix = np.zeros((width, width))
        matrix[:n, :n] = self.block[:-1, :-1] * elapsed
        source = column * elapsed
        scale = float(np.max(np.abs(source), initial=1.0))
        matrix[:n, n] = source / scale
        if twice:
            # The second integral also scales linearly in its own time column.
            matrix[n, n + 1] = 1
            scale *= elapsed
        return expm(matrix), scale

    @staticmethod
    def moved(linear):
        """The quantities whose rates read quantities, and those with the quantities that they read (the
        `rows` and the `columns` of the block), of the matrix A of a segment."""
        moving = np.flatnonzero(np.any(linear != 0, axis=1))
        return moving, np.union1d(moving, np.flatnonzero(np.any(linear[moving] != 0, axis=0)))

    @classmethod
    def of(cls, matrix, dimension, start, state):
        """The solution from `state` at `start` of the augmented matrix [[A, c], [0, 0]] of a segment."""
        linear, constant = matrix[:dimension, :dimension], matrix[:dimension, dimension]
        moving, columns = cls.moved(linear)
        block = np.zeros((len(columns) + 1, len(columns) + 1))
        block[:-1, :-1] = linear[np.ix_(columns, columns)]
        block[:-1, -1] = constant[columns]
        return cls(start, state.copy(), constant.copy(), columns, np.searchsorted(columns, moving), block)

    def amounts(self, elapsed, single):
        """Integrate the certified affine leg rates on the same compartment trajectory. The integrals
        of the velocity v of the start are columns of the exponential of an augmented matrix, linear in
        v (`_exponential`)."""
        columns, velocity = self.columns, self._velocity
        if single is not None:
            row, sign = single
            k = np.searchsorted(columns, row)
            if k == len(columns) or columns[k] != row:
                return sign * self.slope[row] * elapsed
            if len(velocity) == 1:
                slope = self.block[0, 0]
                span = math.expm1(slope * elapsed) / slope if slope else elapsed
                return sign * velocity[0] * span
            # Integrating y' = exp(A t) v directly avoids subtracting two large inventories.
            shifted, scale = self._exponential(elapsed, velocity)
            return sign * scale * shifted[k, -1]
        amounts = self.initial_rates * elapsed
        if self.leg_terms:
            # Integrate displacement from y(0) for r(t) = r(0) + F (y(t) - y(0)).
            # The final column of this exponential is the double integral of exp(A t) v.
            augmented, scale = self._exponential(elapsed, velocity, twice=True)
            integrated = self.slope * (elapsed * elapsed / 2)
            integrated[columns] = scale * augmented[:-2, -1]
            for leg, terms in self.leg_terms:
                amounts[leg] += sum(rate * integrated[k] for k, rate in terms.items())
        return amounts

    def __call__(self, at):
        elapsed = at - self.start
        state = self.initial + self.slope * elapsed
        if len(self.rows):
            # A balanced block stays exactly at its initial levels, including through a restart.
            moved = self.initial[self.columns]
            if self._velocity.any():
                matrix, scale = self._exponential(elapsed, self.block[:-1, -1])
                moved = matrix @ np.append(moved, scale)
            state[self.columns[self.rows]] = moved[self.rows]
        return state


# The operations that have a value wherever their arguments have one (`Classifier._safe`). An exponential
# is not one: it makes a number too large to hold of a small argument (`exp(710)`).
_SAFE = frozenset({'neg', 'pos', 'not', 'add', 'sub', 'mul', 'min', 'max', 'abs', 'sum'})
# The comparisons with zero after which a branch knows that the compared part is not zero.
_NONZERO_AFTER = frozenset({'gt', 'lt', 'ne'})


class Classifier:
    """What moves in one segment. A flow that carries nothing in the current discrete mode leaves its
    quantities stationary; an expression that reads only stationary names does not move. The
    classification is syntactic: no probe guesses it. Its proofs follow the formulas that an
    expression reads on the drivers of the core (`fold.fold`, `fold.walked`), as the compartment's
    affine forms do, so a chain of formulas is no limit.

    A rate is zero for the segment (`proven_zero`) where its sign is zero (`core/signs.py`), and each part
    that the run evaluates has a value through the segment (`_safe`). The second rule is no sign: a sign
    is of the values that a part has, and says nothing where the part has none. The run evaluates each
    part of a rate on the branch that it takes, and a closed form evaluates none, so it must not hide the
    failure of one (a divisor that reaches zero): `_safe` is the one place of that rule."""

    def __init__(self, system, run, environment):
        s = self.system = system
        self.dynamic_dependencies = s.evolving | {'t'}
        self.env = environment(run.time, run.y)  # time and state are fixed for this classification
        # The sign of each node (`signs.of`) and whether each formula has a value with the facts of a
        # branch (`_safe`): both valid while dynamic_dependencies is unchanged.
        self._signs, self._domains = {}, {}
        # The formulas on the way to this one, of a sign and of a domain: guards, as a plan has no cycle.
        self._inlined, self._proving = set(), set()
        # Propagate states proven stationary in the current discrete mode.
        # A state may occur in another expression yet remain constant until the
        # next event; treating every declared derivative as permanently dynamic
        # would turn a five-year inactive tail into 43,800 needless steps.
        bounds = run.active_bounds
        self._stationary(bounds, self._asks)
        # A flow whose rate is proved zero still carries what local sharing raises it to (`carriers`).
        # Where such a flow meets a store that the proof holds, the proof starts again from the
        # carriers.
        held = s.evolving - self.dynamic_dependencies
        if held and any({s.flows[key].source, s.flows[key].target} & held for key in self.carriers(bounds)):
            self.dynamic_dependencies, self._signs, self._domains = s.evolving | {'t'}, {}, {}
            self._stationary(bounds, lambda blocked: self.carriers(bounds).__contains__)

    def _asks(self, blocked):
        """Whether a flow carries, as the first proof reads it: its rate is not proved zero, and it is
        not of `blocked`."""
        flows = self.system.flows
        return lambda key: key not in blocked and not self.proven_zero(flows[key].rate)

    def _stationary(self, active_bounds, carrying):
        """Take each stationary store from the dynamic dependencies: a store that no flow carries,
        and a store at its lower bound that no flow fills, whose outflows are then blocked.
        `carrying(blocked)` tells whether a flow carries, with the blocked flows."""
        s, index = self.system, self.system.index
        blocked_flows = set()
        while True:
            carries = carrying(blocked_flows)
            stationary = set()
            for name in self.dynamic_dependencies - {'t'}:
                connected = s.flows_of[name]
                if not any(carries(key) for key, flow in connected):
                    stationary.add(name)
                elif (index[name], 'min') in active_bounds and not any(
                    carries(key) for key, flow in connected if flow.target == name
                ):
                    # At the lower face, allocation admits no withdrawal without
                    # incoming mass. With zero inflow the coordinate stays fixed.
                    stationary.add(name)
            if not stationary:
                return
            self.dynamic_dependencies -= stationary
            blocked_flows.update(
                key
                for key, flow in s.flows.items()
                if flow.source in stationary and (index[flow.source], 'min') in active_bounds
            )
            # A proof reads the moving names only through the names that its expression reads (its
            # parts and the formulas that it calls read no others), so only a proof whose expression
            # reads a name that has just stopped moving can change.
            still = s.expanded_frozen
            self._signs = {
                node: sign for node, sign in self._signs.items() if still(node).isdisjoint(stationary)
            }
            self._domains = {
                key: shown for key, shown in self._domains.items() if still(key[0]).isdisjoint(stationary)
            }

    def carriers(self, active_bounds):
        """The flows that can carry in this segment, as local sharing gives rates
        (`timeline/network.py`): the largest set of flows of which each is open (its capacity is not
        proved zero), asked (its rate is not proved zero, or an endpoint that it meets has a request
        that is not) or raised by a flow of the set, and supplied by one. A flow out of a store at its
        lower bound raises the inflows of that store (what leaves it must arrive), and a flow into a
        store at its upper bound raises the outflows of that store (what arrives must leave). A flow
        out of a store at its lower bound is supplied only by a flow of the set into it. A flow
        outside the set carries nothing."""
        s = self.system
        held = {(s.state_ids[i], bound) for i, bound in active_bounds}
        claimed = {end for end, (request, _) in s.ends.items() if not self.proven_zero(request)}
        asked = {
            key
            for key, flow in s.flows.items()
            if (flow.source, 'outflow') in claimed
            or (flow.target, 'inflow') in claimed
            or not self.proven_zero(flow.rate)
        }
        found = {
            key
            for key, flow in s.flows.items()
            if flow.capacity is None or not self.proven_zero(flow.capacity)
        }

        def into(store):
            return any(key in found for key, flow in s.flows_of[store] if flow.target == store)

        def out_of(store):
            return any(key in found for key, flow in s.flows_of[store] if flow.source == store)

        def holds(key):
            flow = s.flows[key]
            raised = ((flow.target, 'min') in held and out_of(flow.target)) or (
                (flow.source, 'max') in held and into(flow.source)
            )
            supplied = (flow.source, 'min') not in held or into(flow.source)
            return (key in asked or raised) and supplied

        pending = list(found)
        while pending:
            key = pending.pop()
            if key not in found or holds(key):
                continue
            found.discard(key)
            flow = s.flows[key]
            for end in (flow.source, flow.target):
                if end is not None:
                    pending.extend(other for other, _ in s.flows_of[end] if other in found)
        return found

    def proven_zero(self, expr):
        """Whether an expression (a node) is zero through this segment (see the class). The formulas
        that it reads are followed with no recursion (`fold.fold`, `fold.walked`), so a chain of them is
        no limit."""
        if signs.of(expr, self._known, self._test, self._signs) != 0:
            return False
        return walked(self._safe(expr, frozenset()))

    def _static(self, node):
        """Whether the segment moves no name that a part reads, so the part keeps its value of now."""
        return self.system.expanded_frozen(node).isdisjoint(self.dynamic_dependencies)

    def _now(self, node):
        """The value of a part now, or None where it has none."""
        try:
            return evaluate(node, self.env, self.system.units)
        except ExpressionError:
            return None

    def _known(self, node):
        """What the sign of an expression reads of the segment (`signs.of`): a part that the segment does
        not move has the sign of its value now; a store, the sign that its bounds give; a formula, the
        sign of its expression, in its place."""
        s = self.system
        if self._static(node):
            value = self._now(node)
            real = isinstance(value, (int, float)) and value == value  # not a text, nor NaN
            return signs.of_number(value) if real else None
        if isinstance(node, nodes.Ref):
            name = node.name
            if name in s.index:
                i = s.index[name]
                return 1 if s.lower[i] >= 0 else -1 if s.upper[i] <= 0 else None
            if name in s.computed and name not in self._inlined:
                return self._formula(name)
            return None
        return PARTS

    def _formula(self, name):
        """The sign of a formula's expression, folded in the place of a reference to it."""
        self._inlined.add(name)
        try:
            return (yield self.system.computed[name])
        finally:
            self._inlined.discard(name)

    def _test(self, node):
        """The yes/no of a test that the segment does not move, or None."""
        if not self._static(node):
            return None
        value = self._now(node)
        return None if value is None else bool(value)

    def _fixed_nonzero(self, node):
        """Whether a part keeps a value of now that is not zero."""
        if not self._static(node):
            return False
        value = self._now(node)
        return value is not None and value != 0

    def _safe(self, node, facts):
        """Whether a part has a value at each time of the segment where the run evaluates it, as a
        computation of `fold.walked` (see the class). `facts` holds the parts that its branch knows not
        to be zero: in `y / x if x > 0 else 0`, the divisor of the body. A part that the segment does not
        move has its value of now, and a formula the value of its expression. Each other part needs
        arguments with a value, and an operation that has a value wherever its arguments have one
        (`_SAFE`), a quotient whose divisor is not zero (fixed, or by a fact), a power that its contract
        admits (`_power_held`), or a choice whose branches have one; any other operation is not shown to
        have a value. Each formula is shown once for each set of facts (`_domains`)."""
        if self._static(node):
            return True
        if isinstance(node, nodes.Ref):
            name = node.name
            computed = self.system.computed
            if name not in computed:
                return True
            if name in self._proving:
                return False  # a guard: a plan has no cycle
            key = (computed[name], facts)
            if key not in self._domains:
                self._proving.add(name)
                try:
                    self._domains[key] = yield self._safe(computed[name], facts)
                finally:
                    self._proving.discard(name)
            return self._domains[key]
        operation = ops.operation_of(node)
        if operation == 'if':
            taken = self._test(node.test)
            if taken is not None:
                return (yield self._safe(node.body if taken else node.orelse, facts))
            if self._static(node.test):
                return False  # a fixed test with no value now
            known = facts | self._nonzero_after(node.test)
            return (yield self._safe(node.body, known)) and (yield self._safe(node.orelse, facts))
        if operation == 'div':
            if not (node.right in facts or self._fixed_nonzero(node.right)):
                return False
        elif operation == 'pow':
            if not self._power_held(node.left, node.right):
                return False
        elif operation not in _SAFE:
            return False
        for part in node.children:
            if not (yield self._safe(part, facts)):
                return False
        return True

    def _power_held(self, base, exponent):
        """Whether a power has a value by its contract (`ops.OPERATIONS['pow']`) and is not too large to
        hold: a fixed exponent from 0 to 1, so that the size of the power is at most 1 or the size of its
        base (a larger exponent makes a number too large to hold of a small base: `2 ** 1024`), and a
        base that is never below zero (`signs.of`) unless the exponent is 0 or 1."""
        power = self._now(exponent) if self._static(exponent) else None
        if not (isinstance(power, (int, float)) and 0 <= power <= 1):
            return False
        return power in (0, 1) or signs.of(base, self._known, self._test, self._signs) in (0, 1)

    def _nonzero_after(self, test):
        """The part that a test `x > 0`, `x < 0` or `x != 0` (with a fixed zero) knows not to be zero on
        its branch, as a set."""
        if not (isinstance(test, nodes.Compare) and len(test.ops) == 1 and test.ops[0] in _NONZERO_AFTER):
            return frozenset()
        left, right = test.operands
        return frozenset((left,)) if self._static(right) and self._now(right) == 0 else frozenset()

    def dynamic(self, expr):
        """Whether ``expr`` can change between moments in this segment. The formulas that it reads
        are followed with no recursion (`fold.walked`)."""
        return walked(self._moves(expr, set()))

    def _moves(self, expr, seen):
        """The computation of `dynamic`; `seen` holds the formulas on the way to this one."""
        s = self.system
        if self.proven_zero(expr):
            return False
        for name in names_in(expr):
            if name in self.dynamic_dependencies:
                return True
            if name in s.computed and name not in seen:
                seen.add(name)
                try:
                    moves = yield self._moves(s.computed[name], seen)
                finally:
                    seen.discard(name)
                if moves:
                    return True
        return False


def _moves_held(run, moved):
    """Whether a closed form moves a store that the segment holds on a bound (`run.active_bounds`);
    `moved` tells of each store whether the closed form moves it. No closed form holds then.

    A segment holds a store with a flag, and the network reads the flags at each time of the segment:
    they give the rates of the record, and each rate that the run reads inside the segment. The flags
    are those of the rates only while each held store stays on its bound. A closed form that moves a
    held store has the right levels and stale flags. The integration loop takes such a segment, and
    ends it where the store leaves the band of its bound (`StockFaces.armed`), so the next segment
    starts with the store free and can be a closed form."""
    return any(moved[i] for i, _ in run.active_bounds)


def _shares_held(system, run, field, moving):
    """Whether local sharing gives a flow at a group of held stores another rate than it asks, where
    a flow at that group moves with the state (`moving`: the positions of the flows of the system
    whose form reads a store). No closed form of compartments holds then.

    A closed form takes each flow at its own form, with what local sharing gave at the start frozen
    in its constant (`compartment_solution`). At a store that the segment holds on a bound, local
    sharing clips the flows, or a pull or a push raises one to its capacity, and the shares that it
    gives then move with the state where a flow there moves: a held store whose row is zero keeps
    its level, but not the rates that its flows deliver. A pull or a push passes through a held store
    and not through a free one, so the held stores that a flow joins are one group. Where each flow at
    a group carries at the start what it asks (`field.asked`, bit for bit), the zero rows of the group
    balance what its flows ask at every state of the segment, and local sharing changes none of them;
    where no flow at the group moves, the shares of the start hold."""
    held = {i for i, _ in run.active_bounds}
    if not held:
        return False
    index = system.index
    ends = [
        [index[end] for end in (flow.source, flow.target) if end and index[end] in held]
        for flow in system.flows.values()
    ]
    group = {i: i for i in held}

    def root(i):
        while group[i] != i:
            i = group[i]
        return i

    for met in ends:
        if len(met) == 2:
            group[root(met[0])] = root(met[1])
    moves, changed = set(), set()
    for j, met in enumerate(ends):
        if met:
            joined = root(met[0])
            if j in moving:
                moves.add(joined)
            if field.asked is None or field.delivered[j] != field.asked[j]:
                changed.add(joined)
    return not moves.isdisjoint(changed)


def affine_segment(system, run, classifier, derivative, descriptors, end):
    """The constant-rate solution up to the first bound crossing, or None when a rate moves within
    the segment.

    Returns the segment end, the solution and the bounds that the solution reaches at that end.

    It moves no store that the segment holds on a bound (`_moves_held`), and else it is None. No known
    state of a run gives it one: the flags of a segment hold a store only where its rate is zero at
    the start (`surfaces.held_flags`, `Sparse._net`), and an affine segment keeps the rates of its
    start. The test stays, as the loop integrates such a segment right.
    """
    s, y, time = system, run.y, run.time
    if any(classifier.dynamic(f.rate) for f in s.flows.values()):
        return None
    # The rates of the start, which local sharing gave, hold as far as the first bound only where
    # what it read holds: the rates of the flows and the settings of their endpoints.
    if any(classifier.dynamic(setting) for setting in s.endpoint_settings):
        return None
    if _moves_held(run, derivative != 0):
        return None
    stops = []
    exact_targets = []
    for kind, desc in descriptors:
        if kind == 'bound':
            i, bound = desc
            limit = s.lower[i] if bound == 'min' else s.upper[i]
            desired_sign = -1 if bound == 'min' else 1
            if derivative[i] * desired_sign > 0:
                crossing = s.faces.contact(i, y[i], derivative[i], time, s.state_ids[i])
                stops.append(crossing)
                exact_targets.append((crossing, i, limit))
    end = min([end] + [stop for stop in stops if stop <= end])
    targets = {i: limit for at, i, limit in exact_targets if abs(at - end) <= s.cfg.crossing}
    return end, Affine(time, y.copy(), derivative.copy()), targets


def repayment_shapes(system):
    """Each `min(debt / a, max(zero, cash - floor) / b)` of a formula, with two different quantities
    for the debt and the cash, in the order of the formulas: (node, debt, cash, [zero, floor, a, b]).
    These are the possible arms of a coupled repayment (`compartment_solution`). They read only the
    run's expressions, so a run finds them once.
    """
    s = system
    if 'repayment' in s.analysis:
        return s.analysis['repayment']
    shapes = []
    for formula in s.computed.values():
        for node in nodes.breadth_first(formula):
            if not (isinstance(node, nodes.Call) and node.function == 'min' and len(node.args) == 2):
                continue
            left, right = node.args
            if not (
                isinstance(left, nodes.Binary)
                and left.op == 'div'
                and isinstance(right, nodes.Binary)
                and right.op == 'div'
            ):
                continue
            debt = nodes.text(left.left)
            if debt not in s.index:
                continue
            cash_arm = right.left
            if not (
                isinstance(cash_arm, nodes.Call) and cash_arm.function == 'max' and len(cash_arm.args) == 2
            ):
                continue
            zero, excess = cash_arm.args
            if not (isinstance(excess, nodes.Binary) and excess.op == 'sub'):
                continue
            cash = nodes.text(excess.left)
            if cash not in s.index or debt == cash:
                continue
            shapes.append((node, debt, cash, [zero, excess.right, left.right, right.right]))
    s.analysis['repayment'] = tuple(shapes)
    return s.analysis['repayment']


def _kept(form):
    """A form of a rate (`core/linear.py`) without the terms whose coefficient is zero; its constant
    (the term `ONE`) stays."""
    return {term: bounds for term, bounds in form.items() if term is forms.ONE or bounds[0] != 0}


def _affine(form):
    """(the constant, {row: coefficient}) of a form of a rate whose coefficients are numbers."""
    return form.get(forms.ONE, forms.NONE)[0], {
        term: lo for term, (lo, _) in form.items() if term is not forms.ONE
    }


def compartment_solution(system, run, field, classifier, end, descriptors):
    """Exact positive linear compartment kernel, established structurally.

    Algebraic extraction preserves live discrete branches. Constant terms
    follow the allocated field; exact coefficient cancellation is used when
    every transaction has inward boundary rates. Constant caps admit a
    nonincreasing affine arm. A coupled repayment admits debt control while
    its conservation certificate holds. The aggregate matrix preserves the
    resulting positive compartments for the entire segment.

    Returns the segment end, the solution and the bounds that it reaches at that end, or None where
    no closed form of compartments holds, where it would move a store that the segment holds on a
    bound (`_moves_held`), where local sharing gives a flow at held stores a rate that moves
    (`_shares_held`): the integration loop integrates the segment then. The closed form holds at any
    number of stores, as its mathematics does: no size of the system decides it (the cost of each
    way, docs/design/measurements.md).
    """
    s = system
    if s.ends:
        # Compartments read each flow by its own rate. Local sharing reads the settings of an
        # endpoint too, and its capacity or its request can change a rate inside the segment.
        return None
    start, state = run.time, run.y
    units, index, lower, upper = s.units, s.index, s.lower, s.upper
    flows = s.flows
    proven_zero, dynamic_dependencies = classifier.proven_zero, classifier.dynamic_dependencies
    env = field.environment(start, state)
    aliases = dict(s.computed)
    static_names = set(env) - dynamic_dependencies - set(aliases)
    repayment_certificates = {}
    coverage = {}
    decreasing_caps = {}

    def repayment_certificate(debt, cash, constants):
        """Extract a repayment arm for subsequent whole-field certification.

        No active flow lowers cash-debt. With cash-debt>=floor>=0 and a>=b>0,
        the cash arm dominates the debt arm for the entire segment.
        """
        if any(s.expanded_names(n) & dynamic_dependencies for n in constants):
            return None
        z, floor, a, b = [float(evaluate(n, env, units)) for n in constants]
        if z != 0 or floor < 0 or not a >= b > 0:
            return None
        if lower[index[cash]] != 0 or lower[index[debt]] != 0:
            return None
        if math.isfinite(upper[index[cash]]) or math.isfinite(upper[index[debt]]):
            return None
        weights = {cash: 1.0, debt: -1.0}
        moved = []  # what each active flow adds to cash-debt for each unit of its rate
        for flow in flows.values():
            if proven_zero(flow.rate):
                continue
            moved.append(weights.get(flow.target, 0) - weights.get(flow.source, 0))
        if any(weight < 0 for weight in moved):
            return None
        if state[index[cash]] - state[index[debt]] >= floor:
            coverage[cash] = debt
            return 0.0, {index[debt]: 1 / a}
        return None

    for node, debt, cash, constants in repayment_shapes(s):
        certificate = repayment_certificate(debt, cash, constants)
        if certificate:
            repayment_certificates[node] = certificate

    def known(node):
        """What the form of a rate (`linear`) settles itself: a part that the segment does not move is
        its number, a store its row, and a formula the form of its expression, in its place."""
        if s.expanded_frozen(node).isdisjoint(dynamic_dependencies):
            value = float(evaluate(node, env, units))
            return {forms.ONE: (value, value)}
        if isinstance(node, nodes.Ref):
            if node.name in aliases and node.name not in inlined:
                return formula(node.name)
            if node.name in index:
                return {index[node.name]: (1.0, 1.0)}
            raise forms.Nonlinear(node.name)
        return PARTS

    inlined = set()  # the formulas on the way to this one: a guard, as a plan has no cycle

    def formula(name):
        """The form of a formula's expression: none where the expression is proved zero, else its terms
        that are not zero."""
        if proven_zero(aliases[name]):
            return {}
        inlined.add(name)
        try:
            found = yield aliases[name]
        finally:
            inlined.discard(name)
        return _kept(found)

    def number(node):
        """The number of a factor of a product or of a divisor: its form, where it has no term."""
        return forms.number((yield node))

    def test(node):
        """The yes/no of a test that reads only what the segment does not move."""
        return bool(evaluate(node, env, units)) if s.expanded_frozen(node) <= static_names else None

    def capped(_, node):
        """A selection of a branch on top of the form (`forms.form`): a `min` is the arm that a repayment
        certificate gives, or its arm that holds below a constant cap now and is never below zero
        (`decreasing_caps` keeps it below the cap through the segment)."""
        certificate = repayment_certificates.get(node)
        if certificate:
            return {column: (value, value) for column, value in certificate[1].items()}
        if len(node.args) != 2:
            raise forms.Nonlinear(nodes.notation(node))
        first = yield node.args[0]
        second = yield node.args[1]
        if forms.number(first) is not None and forms.number(second) is None:
            cap, arm = first, second
        elif forms.number(second) is not None and forms.number(first) is None:
            cap, arm = second, first
        else:
            raise forms.Nonlinear(nodes.notation(node))
        constant, coefficients = _affine(arm)
        value = constant + sum(v * state[k] for k, v in coefficients.items())
        if value <= forms.number(cap) and constant >= 0 and all(v >= 0 for v in coefficients.values()):
            decreasing_caps[node] = constant, coefficients
            return arm
        raise forms.Nonlinear(nodes.notation(node))

    table = ops.handlers('the form of a rate of compartments', {**forms.TABLE, 'min': capped})

    def linear(expr):
        """The affine form of a rate (`core/linear.py`): (its constant, {row: coefficient}), with each
        live branch, or None where no affine form writes it. The formulas that it reads are followed
        with no recursion (`fold.fold`)."""
        if proven_zero(expr):
            return 0.0, {}
        try:
            return _affine(_kept(forms.form(expr, known, number, test, table)))
        except forms.Nonlinear:
            return None

    dimension = len(state)
    matrix = np.zeros((dimension + 1, dimension + 1))
    leg_terms = []
    nominal_constant = np.zeros(dimension)
    for j, flow in enumerate(flows.values()):
        expr = flow.rate
        if proven_zero(expr):
            continue
        form = linear(expr)
        if form is None:
            return None
        constant, coefficients = form
        if constant < 0 or any(v < 0 for v in coefficients.values()):
            return None
        if coefficients:
            leg_terms.append((j, coefficients))
        for endpoint, sign in ((flow.source, -1), (flow.target, 1)):
            if endpoint:
                row = index[endpoint]
                nominal_constant[row] += sign * constant
                for column, coefficient in coefficients.items():
                    matrix[row, column] += sign * coefficient
    linear_part = matrix[:dimension, :dimension]
    matrix[:dimension, dimension] = field.rates(start, state) - linear_part @ state
    # When the aggregate field of the requested linear transactions points
    # inward at every zero face, coefficient cancellation supplies the
    # constant term exactly in expression algebra.
    # This keeps a balanced pass-through queue stationary at its zero face.
    nominal_positive = all(
        nominal_constant[i] >= 0
        and all(
            linear_part[i, k] >= 0
            for k in range(dimension)
            if k != i and not (s.state_ids[i] in coverage and k == index[coverage[s.state_ids[i]]])
        )
        for i in range(dimension)
        if np.any(linear_part[i])
    )
    nominal_positive = nominal_positive and all(
        nominal_constant[i] >= 0 if bound == 'min' else nominal_constant[i] <= 0
        for i, bound in run.active_bounds
        if not np.any(linear_part[i])
    )
    if nominal_positive:
        matrix[:dimension, dimension] = nominal_constant
    # A nonnegative coefficient guarantees a nonnegative contribution only while its driver
    # stays nonnegative. Check each leg, including terms that cancel in the aggregate field.
    # A driver on a descending line needs a bound that stops it before it can go negative.
    drivers = {k for _, terms in leg_terms for k in terms}
    drivers.update(k for _, terms in decreasing_caps.values() for k in terms)
    for k in drivers:
        if state[k] < 0 or (not linear_part[k].any() and matrix[k, dimension] < 0 and lower[k] < 0):
            return None
    for _constant, coefficients in decreasing_caps.values():
        weights = np.zeros(dimension)
        for column, coefficient in coefficients.items():
            weights[column] = coefficient
        slope = weights @ matrix[:dimension]
        # A nonnegative affine rate below its constant cap stays below it
        # when every coefficient of its derivative is nonpositive.
        if np.any(slope > 0):
            # A positive closed ancestor block also preserves a componentwise
            # nonpositive initial velocity: v'=T v and exp(Tt) is positive.
            # Each ancestor stock and therefore this nonnegative affine rate
            # then decreases, even when it receives another declining queue.
            ancestors = set(coefficients)
            pending = list(ancestors)
            while pending:
                i = pending.pop()
                if s.monotone[i] or lower[i] != 0:
                    return None
                if matrix[i, dimension] < 0 or any(linear_part[i, k] < 0 for k in range(dimension) if k != i):
                    return None
                for k in np.nonzero(linear_part[i])[0]:
                    if k not in ancestors:
                        ancestors.add(int(k))
                        pending.append(int(k))
            columns = sorted(ancestors)
            initial_velocity = (
                linear_part[np.ix_(columns, columns)] @ state[columns] + matrix[columns, dimension]
            )
            if np.any(initial_velocity > 0):
                return None
    for i in range(dimension):
        row = linear_part[i]
        if not np.any(row):
            continue
        if math.isfinite(upper[i]) or (math.isfinite(lower[i]) and lower[i] != 0):
            return None
        # An outward constant, however small, can empty a stock over a long segment. Only a
        # genuinely inward or zero field at zero justifies skipping the contact below.
        allowed_negative = index[coverage[s.state_ids[i]]] if s.state_ids[i] in coverage else i
        if matrix[i, dimension] < 0 or any(
            row[k] < 0 for k in range(dimension) if k not in (i, allowed_negative)
        ):
            return None
    exact_targets = []
    # A store that the segment holds on a bound stays there, or no closed form holds: a row of the
    # matrix moves it, and so does a constant rate. And the flows at it keep their own forms, or
    # local sharing gives them rates that move, which the frozen shares of the start do not.
    if _moves_held(run, np.any(linear_part, axis=1) | (matrix[:dimension, dimension] != 0)):
        return None
    if _shares_held(s, run, field, {j for j, _ in leg_terms}):
        return None
    for kind, desc in descriptors:
        if kind == 'bound':
            i, bound = desc
            # Positive compartments preserve zero lower bounds. Other
            # bounds are eligible only on established constant-rate rows.
            if bound == 'min' and lower[i] == 0 and np.any(matrix[i, :dimension]):
                continue
            slope = matrix[i, dimension]
            target = lower[i] if bound == 'min' else upper[i]
            toward = -1 if bound == 'min' else 1
            if slope * toward > 0:
                crossing = s.faces.contact(i, state[i], slope, start, s.state_ids[i])
                exact_targets.append((crossing, i, target))
                end = min(end, crossing)
    targets = {i: target for at, i, target in exact_targets if abs(at - end) <= s.cfg.crossing}
    solution = MatrixExponential.of(matrix, dimension, start, state)
    solution.initial_rates = field.delivered
    solution.leg_terms = leg_terms
    return end, solution, targets
