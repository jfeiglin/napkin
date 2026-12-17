"""The problem of the selection order of a declared solver's set at an instant, by the rules of the
solve library (`napkin/engine/solve/`). `Former` makes it for the way of the set (`declared.py`). Its
base class, `Sharing`, holds the steps that read the network of the set: the unknowns of the flows,
the rows of their legs, of the endpoints and of the stores, and the claims. `Former` adds the results,
the constraints and the objectives of the solver. Local sharing makes no problem: rule E gives the
values of its parts (`engine/sharing.py`), and the problem fixes the flows that the solver does not
name at those values. The problem holds:

- **unknowns**: each flow of the set, with its request as its target and one canonical unit of its
  dimension as its reference scale (so flows of two dimensions that trade off are each divided by one
  canonical unit): a directed flow's rate within [0, its capacity], a route's signed rate within its
  capacity on the magnitude, a flow with legs' served fraction within [0, 1], with its target one
  when a leg asks (zero, and the fraction held at zero, when none does) and each leg within its own
  capacity; each other result within its domain, its reference as its target (a stored number's
  initializer, which the run evaluates at its first solve, or an unknown's own initializer, zero
  without one), and as its scale its declared scale, else its finite width, else one canonical unit;
- **rows**: each store that rests on a bound (what leaves a store at its lower bound must also
  arrive, what arrives at a store at its upper bound must also leave, and a store at both bounds,
  such as one held at [0, 0], balances: one row `==`), each endpoint's capacity, and each relation
  of `constraints`;
- **objectives**, in written order, maximized ones negated;
- **the flows that the solver does not name**: each keeps local sharing (spec, "What a solver
  decides"): its unknown is fixed at its value by rule E, with every flow of the set as local sharing
  has it, at the flags of the problem (`network.Instant.local`). A part of local sharing that has no
  answer stops the run by its kind, with what to name; where these values leave the hard rows no
  answer, the solve stops by name, with them (`declared.py`). A part whose value is not the one
  state of rule E gives its note (`Instant.notes`), which the trace shows at each answer of the
  solver, as the lines show theirs (`kept_notes`);
- **claims**: each positive request of a flow that the solver names (a route's in the direction of
  its sign, a flow with legs' on its fraction, as a request of one), and of an endpoint that one of
  them can serve, in tiers by their layers (`network.solver_layers`): an endpoint's `priority(...)`
  orders its flows' claims, a junction of the solver's own passes the layers of its inflows to its
  outflows, and an endpoint claims its request in each layer of its flows, over those of that layer
  and earlier ones (ruling R5 of change 36). The solver's own sharing acts in
  each tier across endpoints: a solver of the four requested rates of the spec's junctions gives A,
  B and C 1/3 each, while B and C, which an onward pipe ranked after A serves, wait for A. The
  preferred classes of an endpoint that has a request carry it first (spec: "A preferred route has
  first access to useful requested work, up to the outstanding claim it serves"): after every tier,
  as much of the request as can be on its first class, then on its first two, and so on, each a
  claim alone in a tier of its own.

The expressions of the solver read its unknowns as symbols (`Affine`): a formula, a reduction or a
dynamic read that reads an unknown is expanded where it is read, a keyed read whose key and keys are
known numbers reads the member that it selects (the checks refuse one keyed by an unknown, as the
spec leaves it out), and any other value is a number of the instant, read from the run. The forms
are those of the spec: affine `==`, `<=` and `>=`, their conjunction, `all(...)` and sums, products
and quotients by known numbers, a membership `x in [lo, hi]` (the chain `lo <= x <= hi` of its two
relations, once the ends that the solve knows are checked as every evaluation of a membership checks
them: a reversed interval stops the run by the name of its failure, `ops.REVERSED`), and positive
parts (`max` of an unknown is `a + max(0, b - a)`, one INTERNAL unknown of the library for each),
where they are convex: minimized, or on the small side of `<=`. A strict relation, `!=`, `or`,
`any`, `not` of a relation, a relation under a condition, `min` of an unknown, a product of two
unknowns, a division by one, another function of one, and a selection or a count of members by one
are refused by the checks of every program before it runs (`program/solvers.py`): the run asserts
that it meets none of them. A request or a capacity of the set that reads one fails the run with a
diagnostic that names the solver and the form. An expression is a fold (`fold.fold`) whose
arithmetic is the linear form of the core (`core/linear.py`), with no recursion: a chain of formulas
that read an unknown is followed to its end, each formula once at an instant.
"""

from __future__ import annotations

import math
from fractions import Fraction

import numpy as np
import scipy.sparse as sp

from ...core import expr as nodes
from ...core import linear as forms
from ...core import ops
from ...core.comparisons import collapsed_interval
from ...core.errors import ExpressionError, digits
from ...core.fold import PARTS
from ...program.proofs import always
from ..failures import UNREAD, InternalFault, SimulationError
from ..requests import breach, within_band, zero_or_more
from ..solve import FLOW, OTHER, Problem
from .collections import none_selected, selected
from .family import Columns
from .kept import holds
from .lines import asked_of, exempt_of
from .network import (
    BACKWARD,
    FORWARD,
    IN,
    LEG,
    LEGS,
    OUT,
    ROUTE,
    SIDES,
    Asked,
    Instant,
    carrying,
    is_claim,
    no_request,
    physical_capacities,
    solver_layers,
)
from .plan import DEFINED, FORMULA, LATE, OPENED, RANKED
from .reads import lazily
from .region import UNHELD, Region


class Affine:
    """`constant + sum(terms[j] * x_j)` over the columns of a problem."""

    __slots__ = ('constant', 'terms')

    def __init__(self, terms=None, constant=0.0):
        self.terms = terms if terms is not None else {}
        self.constant = float(constant)

    def plus(self, other, sign=1.0):
        """self + sign * other, for an Affine or a number."""
        if not isinstance(other, Affine):
            return Affine(dict(self.terms), self.constant + sign * _number(other))
        terms = dict(self.terms)
        for column, value in other.terms.items():
            terms[column] = terms.get(column, 0.0) + sign * value
        return Affine(terms, self.constant + sign * other.constant)

    def times(self, factor):
        """self * factor, for a number."""
        factor = _number(factor)
        if factor == 0:
            return Affine({}, 0.0)
        return Affine(
            {column: value * factor for column, value in self.terms.items()}, self.constant * factor
        )


def _row_name(key):
    """A row of the problem in words: ('store', name, 'lower') is `name lower`."""
    return ' '.join(str(part) for part in key)


def _number(value):
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise SimulationError(f'a solver reads {value!r} where a number is expected', kind='solver_language')
    return float(value)


def _affine(value):
    return value if isinstance(value, Affine) else Affine({}, _number(value))


class Sharing:
    """The steps of the problem of a declared solver's set that read the network of the set (see the
    module): the unknown of each flow, the rows of its legs, of the endpoints and of the stores that
    rest on a bound, the claims in their tiers, and the preferred classes. `Sharing` is only the base
    class of `Former`, which adds the results, the constraints and the objectives between the steps,
    and gives what the steps read of the solver: `where`, the name of the problem in a diagnostic,
    `_route_request`, `_place` and `_no_request`. Local sharing makes no problem (rule E,
    `engine/sharing.py`): it gives the values of the flows that the solver does not name, and
    `_flows` fixes their unknowns at them (`kept`)."""

    def __init__(self, net):
        self.net = net

    def _begin(self):
        """Start a program: no unknown, no row and no positive part yet."""
        self.problem_, self.cols, self.convex, self.parts = Problem(), {}, set(), {}
        self.pending, self.rows = [], []  # positive parts (key, Affine), rows (key, terms, lower, upper)

    def _instant(self, requests, capacity, carries, lower, kept):
        """What the program reads of the instant: the request and the capacity of each connection, the
        connections that can carry flow (`network.carrying`), whose structure ranks the claims, the
        stores at their lower bound, and the value of each flow that the solver does not name ({flow
        number: value}, `kept`)."""
        net = self.net
        self.requests, self.capacity, self.carries, self.kept = requests, capacity, carries, kept
        self.mine = np.array([f not in kept for f in range(len(net.flows))], dtype=bool)
        # The endpoints rank the flows that the solver names among themselves: the others are fixed.
        self.layer = solver_layers(net, self.mine, lower, carries)
        self.classes = None  # the priority classes among them (`_ranked`)

    def _flows(self, flows):
        """The unknown of each flow of `flows` (numbers of the network), the rows of its legs and its
        claim, in the tier of its layer: gives the (terms, request, layer) of each claim. A flow that
        the solver does not name has its unknown fixed at its value (`kept`), and no claim."""
        net, problem, requests, capacity = self.net, self.problem_, self.requests, self.capacity
        claims = []
        for f in flows:
            flow = net.flows[f]
            mine = net.conns.of(f).tolist() if not net.plain else [f]
            kind = int(net.kinds[f])
            name = f'{flow}.served_fraction' if kind == LEGS else f'{flow}.actual_rate'
            if f in self.kept:
                value = self.kept[f]
                self.cols[name] = problem.unknown(('flow', flow), value, value, FLOW, value)
                continue
            layer = int(self.layer[f])
            if kind == LEGS:
                asks = bool(is_claim(requests[mine]).any())
                column = problem.unknown(
                    ('flow', flow), 0.0, 1.0 if asks else 0.0, FLOW, 1.0 if asks else 0.0
                )
                for c in mine:
                    if math.isfinite(capacity[c]) and is_claim(requests[c]):
                        self.rows.append(
                            (
                                ('leg', net.connections[c]),
                                {column: float(requests[c])},
                                -math.inf,
                                capacity[c],
                            )
                        )
                if asks:
                    claims.append(({column: 1.0}, 1.0, layer))
            elif kind == ROUTE:
                signed = self._route_request(f, mine)
                cap = capacity[mine[0]]
                column = problem.unknown(('flow', flow), -cap, cap, FLOW, signed)
                if is_claim(abs(signed)):
                    claims.append(({column: 1.0 if signed > 0 else -1.0}, abs(signed), layer))
            else:
                column = problem.unknown(
                    ('flow', flow), 0.0, capacity[mine[0]], FLOW, float(requests[mine[0]])
                )
                if is_claim(requests[mine[0]]):
                    claims.append(({column: 1.0}, float(requests[mine[0]]), layer))
            self.cols[name] = column
        return claims

    def _endpoints(self, ends, claims):
        """The capacity row of each endpoint of `ends`, {(side, store): (request, capacity or None)},
        and its claims, added to `claims` (`_flows`): one in each layer of the flows that the solver
        names there that can carry flow, over its flows of that layer or an earlier one and those
        that the solver does not name, fixed at their values (ruling R5 of change 36). Gives its
        preferred classes, each (its place in the order of the preferred classes, terms, amount)."""
        net, carries = self.net, self.carries
        preferred = []
        for (side, s), (wanted, cap) in ends.items():
            store = net.stores[s]
            here = net.ends[side].of(s).tolist()
            total = self._total(here)
            if cap is not None and math.isfinite(cap):
                self._relation(total.plus(cap, -1.0), '<=', ('end', store, SIDES[side]))
            if is_claim(wanted):
                serving = {c: int(self.layer[net.of[c]]) for c in here if carries[c] and self.mine[net.of[c]]}
                for layer in sorted(set(serving.values())):  # the last is the whole claim
                    terms = self._total([c for c in here if serving.get(c, 0) <= layer]).terms
                    claims.append((terms, wanted, layer))
                # The preferred routes of the aggregate request carry it first, class after class
                # (spec: "A preferred route has first access to useful requested work, up to the
                # outstanding claim it serves"): as much of it as can be on the first class, then on
                # the first two, after every tier of fair sharing.
                carried = Affine()
                for members in self._ranked((side, s))[:-1]:
                    carried = carried.plus(self._total(list(members)))
                    preferred.append(((self._place(s), side), dict(carried.terms), wanted))
        return preferred

    def _refuse_requests(self, ends):
        """A request at an endpoint of `ends` that a route meets: the form that the language of a
        solver does not have (`_no_request`), found before local sharing reads the flows."""
        net = self.net
        for (side, s), (wanted, _) in ends.items():
            if is_claim(wanted):
                here = net.ends[side].of(s).tolist()
                route = next((c for c in here if int(net.roles[c]) in (FORWARD, BACKWARD)), None)
                if route is not None:
                    self._no_request(side, s, int(net.of[route]))

    def _ranked(self, end):
        """The priority classes of an endpoint among its connections that can carry flow."""
        if self.classes is None:
            self.classes = self.net.ranking(self.carries)
        return self.classes.get(end, ())

    def _stores(self, stores, lower, upper):
        """The row of each store of `stores` that rests on a bound: what leaves a store at its lower
        bound must also arrive, what arrives at a store at its upper bound must also leave, and a
        store at both bounds balances."""
        net = self.net
        for s in stores:
            if not (lower[s] or upper[s]):
                continue
            store = net.stores[s]
            balance = Affine()
            for c in net.ends[IN].of(s).tolist():
                balance = balance.plus(self._signed(c))
            for c in net.ends[OUT].of(s).tolist():
                balance = balance.plus(self._signed(c), -1.0)
            if lower[s] and upper[s]:
                # A store held at both bounds balances: one equality, not two rows of one sign each,
                # which leave the distance step a slack on a row that the other row repeats (at
                # 30,000 places a Newton system of 316k unknowns instead of 233k, P1)
                self._relation(balance, '==', ('store', store, 'held'))
            elif lower[s]:
                self._relation(balance.times(-1.0), '<=', ('store', store, 'lower'))
            else:
                self._relation(balance, '<=', ('store', store, 'upper'))

    def _finish(self, claims, preferred, objectives=()):
        """The program from its steps: the positive parts, the rows, the objectives (terms each, in
        order), the claims in the tiers of their layers, and after them each preferred class in a tier
        of its own, in their order (one claim alone in a tier is served as far as it can be)."""
        problem = self.problem_
        made = self._parts()
        problem.rows(
            [key for key, _, _, _ in self.rows],
            _matrix([made(terms) for _, terms, _, _ in self.rows], len(problem.keys)),
            [low for _, _, low, _ in self.rows],
            [high for _, _, _, high in self.rows],
        )
        for terms in objectives:
            problem.minimize(made(terms))
        tiers = {layer: k for k, layer in enumerate(sorted({layer for _, _, layer in claims}))}
        for terms, wanted, layer in claims:
            problem.claim(made(terms), wanted, tiers[layer])
        for k, (_, terms, wanted) in enumerate(sorted(preferred, key=lambda item: item[0])):
            problem.claim(made(terms), wanted, len(tiers) + k)
        return problem

    def _parts(self):
        """Make the positive parts of the problem, in one block for each depth (a part of an
        expression that holds parts comes after them); gives the map from the terms of an Affine,
        whose parts are placeholders (negative columns), to terms over the problem's columns."""
        problem, column = self.problem_, {}
        depth = {}
        for p, (_, affine) in enumerate(self.pending):
            depth[-(p + 1)] = 1 + max((depth[j] for j in affine.terms if j < 0), default=0)
        for level in sorted(set(depth.values())):
            places = [p for p in range(len(self.pending)) if depth[-(p + 1)] == level]
            terms = [{column.get(j, j): v for j, v in self.pending[p][1].terms.items()} for p in places]
            found = problem.positive_parts(
                [self.pending[p][0] for p in places],
                _matrix(terms, len(problem.keys)),
                [self.pending[p][1].constant for p in places],
            )
            column.update({-(p + 1): int(j) for p, j in zip(places, found.tolist())})

        def made(terms):
            return {column.get(j, j): v for j, v in terms.items()}

        return made

    def _term(self, c):
        """The nonnegative rate of a connection: a directed flow's rate, a leg's fraction times its
        request, the positive part of a route's rate in the direction of its leg."""
        net = self.net
        f, role = int(net.of[c]), int(net.roles[c])
        column = self.cols[self._flow_name(f)]
        if role == LEG:
            return Affine({column: float(self.requests[c])})
        if role == FORWARD:
            return self._positive(('leg rate', net.connections[c]), Affine({column: 1.0}))
        if role == BACKWARD:
            return self._positive(('leg rate', net.connections[c]), Affine({column: -1.0}))
        return Affine({column: 1.0})

    def _signed(self, c):
        """The same rate with its sign kept: a route counts once, on its forward leg."""
        net = self.net
        role = int(net.roles[c])
        if role == FORWARD:
            return Affine({self.cols[self._flow_name(int(net.of[c]))]: 1.0})
        if role == BACKWARD:
            return Affine()
        return self._term(c)

    def _total(self, connections):
        total = Affine()
        for c in connections:
            total = total.plus(self._term(c))
        return total

    def _flow_name(self, f):
        flow = self.net.flows[f]
        return f'{flow}.served_fraction' if int(self.net.kinds[f]) == LEGS else f'{flow}.actual_rate'

    def _positive(self, key, affine):
        """max(0, affine) as an INTERNAL unknown of the problem, one for each key: a placeholder (a
        negative column) until the problem's parts are made together (`_parts`)."""
        if not affine.terms:
            return max(affine.constant, 0.0)
        column = self.parts.get(key)
        if column is None:
            column = self.parts[key] = -(len(self.pending) + 1)
            self.pending.append((key, affine))
            self.convex.add(column)
        return Affine({column: 1.0})

    def _relation(self, affine, op, key):
        """The row `affine <= 0` or `affine == 0`."""
        affine = _affine(affine)
        if any(affine.terms.get(j, 0.0) < 0 for j in self.convex) or (
            op == '==' and any(j in self.convex for j in affine.terms)
        ):
            raise SimulationError(
                f'{key[1] if len(key) > 1 else key}: a positive part on the large side of a relation, in '
                f'{self.where} (not convex)',
                kind='solver_language',
            )
        self.rows.append((key, affine.terms, -affine.constant if op == '==' else -math.inf, -affine.constant))


# The doors of the reads of the run of a problem (`Former._of_run`).
COLUMNS, VALUE, REGION, PRESENT, REFERENCE = 'columns', 'value', 'region', 'present', 'reference'
CLOCK = 'clock'  # the time of the problem, which an expression of the problem reads by the name `t`
# The tables of the plan that a former reads whole (`kept.reached`): the definitions of the values that
# its problem reads, the allocations of its endpoints, and the settings of its flows and endpoints.
WHOLE = frozenset({(DEFINED,), (RANKED,), (OPENED,), (LATE,)})


def _flags(flags):
    return np.asarray(flags, dtype=bool).tobytes()


def _alike(found, before):
    """Whether a read of the run gives what it gave before: a value of the same type, bit for bit for
    an array and for a number (0.0 and -0.0 are two values, and a NaN is the NaN that it was)."""
    if isinstance(before, np.ndarray):
        return (
            isinstance(found, np.ndarray)
            and found.dtype == before.dtype
            and found.shape == before.shape
            and found.tobytes() == before.tobytes()
        )
    if type(found) is not type(before):
        return False
    if isinstance(before, float):
        return found.hex() == before.hex()
    return bool(found == before)


class _Formed:
    """The last problem that a former formed, with what it was formed from: what the former was made
    from (`Former.basis`), the flags of the stores, whether the state is one that the way accepts, the
    region with its branches and its keyed rows, the number of the changes of the plan of the run up
    to where it last served (`RunPlan.structure`) with what the former read of the plan (`facts`,
    `kept.reached`), and each read of the run in its order, (door, what, time, the value read)
    (`Former._of_run`). The time is no part of it: a problem holds no time, and an expression of the
    problem that reads the time reads it at a door of its own (`CLOCK`), as one of these reads. With it: the requests of the problem, whether a request was below zero at a trial
    state (`Former.below`), the flows that the solver does not name (`Former.kept_flows`), and what
    the way made of the problem (`made`: `DeclaredWay._formed`). A copy of a former (a projection of a
    run at a stop, `saved.py`) keeps no problem: it forms its own. A former of a set that is made again
    can take the problem of the set of its solver that left (`Former.adopt`)."""

    __slots__ = (
        'accepted',
        'basis',
        'below',
        'born',
        'facts',
        'kept_flows',
        'lower',
        'made',
        'problem',
        'reads',
        'region',
        'requests',
        'rows',
        'signs',
        'structure',
        'upper',
    )

    def __init__(self, former, lower, upper):
        region = self.region = former.region
        self.basis, self.lower, self.upper = former.basis, _flags(lower), _flags(upper)
        self.born, self.facts = former.born, former.facts
        self.accepted, self.structure = former.accepted, len(former.plan.structure)
        self.signs, self.rows = (None, None) if region is None else (dict(region.signs), dict(region.rows))
        self.reads, self.below, self.requests, self.problem, self.made = [], False, None, None, None
        self.kept_flows = None

    def __deepcopy__(self, memo):
        return None

    def taken(self, former):
        """This problem as the last problem of another former of its solver, on the region of that
        former and at the structure of the plan now (`Former.adopt`). What the former that formed it
        read of the plan stays its own (`born`, `facts`)."""
        found = _Formed.__new__(_Formed)
        for name in _Formed.__slots__:
            setattr(found, name, getattr(self, name))
        found.region, found.structure = former.region, len(former.plan.structure)
        return found

    def serves(self, former, lower, upper):
        """Whether everything that the problem was formed from, except the values that it read of the
        run and the time, is as it was: no change of the plan since reaches what the former that
        formed it, or this former, read of the plan (`kept.holds`). Where none does, the problem holds
        to the last change."""
        region = former.region
        if not (
            self.accepted is former.accepted
            and self.region is region
            and self.lower == _flags(lower)
            and self.upper == _flags(upper)
            and (region is None or (self.signs == region.signs and self.rows == region.rows))
        ):
            return False
        plan = former.plan
        if not holds(plan, self.structure, self.facts) or (
            former.facts is not self.facts and not holds(plan, self.structure, former.facts)
        ):
            return False
        self.structure = len(plan.structure)
        return True


class Former(Sharing):
    """The problem of a declared solver's set at an instant (see the module). One former serves an
    instance of the way: what each name reads is found once."""

    def __init__(self, run, connected, net, connections):
        super().__init__(net)
        self.run, self.plan = run, run.plan
        self.declared = run.plan.solvers[connected.solver]
        self.where = f'the solver {self.declared.id}'
        self.connected, self.connections = connected, connections
        self.columns = Columns(run)
        defined = {name for name in connected.formulas if run.plan._is_rate(name)}
        self.region = Region(defined=defined) if defined else None
        plan = self.plan
        # The engine names that are unknowns of the problem: the value of each flow, and the results.
        self.unknown = {}
        self.named = set(self.declared.flows)  # the flows whose values the solver determines
        self.undecided = set()  # the values of the set's other flows, which local sharing gives
        # Those flows by their numbers, and (a flow, the words) of each note of rule E at their values,
        # in the last problem (`_kept`).
        self.kept_flows, self.kept_notes = [], []
        for flow in net.flows:
            found = plan.flows[flow]
            name = f'{flow}.served_fraction' if found.kind == 'legs' else f'{flow}.actual_rate'
            self.unknown[name] = ('flow', flow)
            if flow not in self.named:
                self.undecided.add(name)
        for name in connected.results:
            self.unknown[name] = ('value', name)
        self.conditional = any(nodes.names(node) - always(node) for node in self.declared.nodes(plan))
        self.consulted = set()
        self._reads = {}
        self._names = {}  # what each name that reads an unknown gives at the instant (`_name`)
        self._table = self._handlers()  # the handler of each operation in a value (`value`)
        self._touch = None  # the place of each store in the oracle's order (`_place`)
        # The rule of the sign of a request (`engine.requests`): whether the problem is made at a
        # state that the way accepts (a trial state of `MovingDeclared` is none), and whether a
        # request was below zero at a trial state since the way last tested an accepted one.
        self.accepted, self.below = True, False
        self.exempt = exempt_of(net)
        # What the former is made from that no read of a problem holds: its set, and the classes of
        # priority at its endpoints, which the run read where it made the network (`Run.classes_of`).
        # A problem of another former of the solver serves it only where these are the same (`adopt`).
        self.basis = (connected, net.classes)
        # The change of the plan of the run from which the former reads the plan, and what it read of
        # the plan since (`kept.reached`), to form a problem or to find whether a name reads an unknown
        # (`reads_unknown`, which keeps what it finds): the sources of the dynamic collections whose
        # members it read (`RunPlan.consulting`), and the tables that it reads whole (`WHOLE`).
        self.born, self.facts = len(plan.structure), set(WHOLE)
        # The last problem formed or served (`_Formed`); the last problem formed at a state that the
        # way accepts and the last formed at a trial state, by `accepted` (`problems`, which `same`
        # reads); and the reads of the run of the problem that is being formed (`_of_run`); None
        # while none is.
        self.formed = self._log = None
        self.problems = {}

    # ---- whether a name reads an unknown -------------------------------------------------------

    def reads_unknown(self, name):
        """Whether a value reads an unknown of the problem, through formulas, reductions and the
        members of dynamic reads."""
        found = self._reads.get(name)
        if found is None:
            if name in self.unknown:
                found = True
            else:
                consulted = set()
                with self.plan.consulting(consulted):
                    expanded = self.plan.field_inputs(self.plan.reads_now(self.plan.expanded(name)))
                self.facts |= consulted
                found = any(leaf in self.unknown for leaf in expanded.leaves)
            self._reads[name] = found
        return found

    def _symbolic(self, node):
        return any(self.reads_unknown(name) for name in nodes.names(node) if name != 't')

    def _no_request(self, side, s, route):
        """A request at an endpoint that a route meets: a form that the language of a solver does not
        have (`network.no_request`)."""
        raise SimulationError(no_request(self.net, side, s, route, self.where), kind='solver_language')

    # ---- the problem -------------------------------------------------------------------------------

    def problem(self, t, lower, upper):
        """The problem (`solve.Problem`) at time t, with the stores flagged on their lower and upper
        bounds; the request of each connection is `requests`. The former keeps it with what it was
        formed from (`_Formed`), as the last problem at its kind of state (`problems`), which `same`
        reads."""
        self.formed = None
        self.problems.pop(self.accepted, None)
        formed = _Formed(self, lower, upper)
        below, self.below, self._log = self.below, False, formed.reads
        consulted = set()
        try:
            with self.plan.consulting(consulted):
                formed.problem = self._form(t, lower, upper)
        finally:
            formed.below, self.below, self._log = self.below, below or self.below, None
            self.facts |= consulted
        formed.requests, formed.kept_flows = self.requests, self.kept_flows
        self.formed = self.problems[formed.accepted] = formed
        return formed.problem

    def adopt(self, kept):
        """The last problems of a set of the solver that left (`kept`, `Ways.left_problem`: one at
        each kind of state, or None) become the last problems of this former, which has none. A
        problem does so where the former is made from what it was formed from: the same set and the
        same classes of priority (`basis`), and a region on the same defined rates or no region, as
        its former had; and where no change of the plan since its former was made can make it
        another problem (`_unchanged`). Each other thing that it was formed from, and each value that
        it read, `same` compares when the way asks for a problem, as for a problem of its own."""
        if not kept or any(found is not None for found in self.problems.values()):
            return
        region = self.region
        for found in kept:
            before = found.region
            if found.basis != self.basis or (region is None) != (before is None):
                continue
            if region is not None and frozenset(region.defined) != frozenset(before.defined):
                continue
            if self._unchanged(found.born, found.facts):
                self.problems[found.accepted] = found.taken(self)

    def _unchanged(self, since, facts):
        """Whether no change of the plan of the run after the change `since` can make what a former
        that reads the plan from there finds of it, and the problems that it forms, other than they
        were: no change since reaches what the former read of the plan (`facts`, `kept.holds`). So a
        change of the members of a dynamic collection that it read, a definition, an allocation of an
        endpoint, a setting that an occurrence opened and an endpoint that a run declared late make
        them other (`WHOLE`); a store that starts to move between moments, the scales of the values of
        a new occurrence and a finish of an occurrence do not."""
        return holds(self.plan, since, facts)

    def same(self, t, lower, upper):
        """The last problem that the former formed at its kind of state (`problems`), where it is the
        problem at time t with the stores flagged so; else None. It is that problem where what it was
        formed from is as it was: the flags, whether the state is one that the way accepts, the
        region and its branches, the structure of the plan (`_Formed.serves`), and each value that it
        read of the run, which is read again here, at time t, in the same order (`_of_run`). What a
        problem reads next follows from what it read before, and a problem holds no time, so reads
        that are all the same give the same problem, at any time. A problem that reads the time reads
        it at a door of its own (`CLOCK`): it is that problem only at its own time. The former is then
        as the forming of that problem at time t leaves it: its time, its requests, the mark of a
        request below zero at a trial state (`below`), and the flows that the solver does not name
        (`kept_flows`). A read that fails gives None: the problem is formed again, which gives the
        failure its words."""
        last = self.problems.get(self.accepted)
        if last is None or not last.serves(self, lower, upper):
            return None
        try:
            for door, what, _, found in last.reads:
                if not _alike(self._of_run(door, what, t), found):
                    return None
        except (*UNREAD, SimulationError):
            return None
        self.t, self.requests, self.below = t, last.requests, self.below or last.below
        self.kept_flows, self.formed = last.kept_flows, last
        return last

    def _form(self, t, lower, upper):
        """The problem of `problem`, formed."""
        net, declared = self.net, self.declared
        self.t = t
        self._begin()
        self.consulted.clear()
        self._names = {}  # what each name that reads an unknown gives at this instant (`_name`)
        requests = self.asked(t)
        capped = [k for k, c in enumerate(self.connections) if c.capacity is not None]
        capacity = np.full(len(self.connections), math.inf)
        if capped:
            # A capacity below zero inside the band of `capacity >= 0` counts as zero, and one below it
            # by more stops the run (change 50): the hard bounds [0, capacity] of a flow, and
            # [-capacity, capacity] of a route, are then one point.
            names = [self.connections[k].capacity for k in capped]
            capacity[capped] = zero_or_more(
                self._settings(names, t),
                within=within_band(self.plan.units.comparisons, [nodes.ref(name) for name in names]),
            )
        bad = np.isnan(capacity) | (capacity < 0)
        if bad.any():
            k = int(np.flatnonzero(bad)[0])
            raise SimulationError(
                f'{self.connections[k].name}: a capacity that is {digits(capacity[k])} at {digits(t)} h',
                kind='bad_setting',
            )
        self.requests = requests
        ends = self._ends(t)
        # The connections that can carry flow at t: the structure that the order of the claims reads.
        end_capacity = None
        for (side, s), (_, cap) in ends.items():
            if cap is not None and not cap > 0:
                if end_capacity is None:
                    end_capacity = np.full((2, len(net.stores)), math.inf)
                end_capacity[side, s] = cap
        carries = carrying(net, requests, capacity, end_capacity)
        self._refuse_requests(ends)
        kept = self._kept(requests, capacity, ends, lower, upper)
        self._instant(
            requests, physical_capacities(net, capacity, slice(None), lower, upper), carries, lower, kept
        )
        claims = self._flows(range(len(net.flows)))
        for name in self.connected.results:
            self.cols[name] = self._result(name)
        preferred = self._endpoints(ends, claims)
        self._stores(range(len(net.stores)), lower, upper)
        for origin, node in declared.constraints:
            seen = {}
            for affine, op, label in _relations(self.value(node), origin):
                # A row is named by where it comes from, so it keeps its key while others join or leave.
                seen[label] = seen.get(label, -1) + 1
                self._relation(affine, op, ('relation', origin, *label, seen[label]))
        objectives = []
        for sense, node, origin in declared.objectives:
            found = self.value(node)
            if not isinstance(found, Affine):
                _number(found)  # a constant objective ranks nothing
                continue
            terms = found.terms if sense == 'minimize' else {j: -v for j, v in found.terms.items()}
            if any(terms.get(j, 0.0) < 0 for j in self.convex):
                raise SimulationError(
                    f'{origin}: an objective that maximizes a positive part, in the solver {declared.id} '
                    '(not convex)',
                    kind='solver_language',
                )
            objectives.append(terms)
        return self._finish(claims, preferred, objectives)

    def _kept(self, requests, capacity, ends, lower, upper):
        """{flow number: value} of each flow of the set that the solver does not name: its value by
        local sharing (rule E), with every flow of the set as local sharing has it, at the flags of
        the problem (`network.Instant.local`). Only the coupled parts that hold such a flow are
        solved. A part with no answer stops the run by its kind, with what to name. The notes of the
        parts that rule E answers with a note are `kept_notes`, which the trace shows with the answer
        of the problem (`DeclaredWay._trace_answer`)."""
        net = self.net
        unnamed = [f for f, flow in enumerate(net.flows) if flow not in self.named]
        self.kept_flows, self.kept_notes = unnamed, []
        if not unnamed:
            return {}
        end_request = np.zeros((2, len(net.stores)))
        end_capacity = np.full((2, len(net.stores)), math.inf)
        for (side, s), (wanted, cap) in ends.items():
            end_request[side, s] = wanted
            if cap is not None:
                end_capacity[side, s] = cap
        instant = Instant(net, Asked(requests, capacity, end_request, end_capacity), lower, upper)
        try:
            found = instant.local(unnamed)
        except SimulationError as failure:
            raise SimulationError(
                f'{failure}; the solver {self.declared.id} does not name every flow there, and a flow that '
                'it does not name keeps local sharing: name them in its solve_for to decide them',
                kind=failure.kind,
                details=failure.details,
            ) from None
        self.kept_notes = [(net.flows[f], words) for f, words in instant.notes]
        return dict(zip(unnamed, found.tolist()))

    def kept_words(self, arrays):
        """The words that name the flows that the solver does not name, at the values of local sharing
        that the problem fixes, and the rows of `arrays` (the problem's) that they meet: what a solve
        that has no answer adds to its message (`declared.py`). None where the solver names every
        flow."""
        if not self.kept_flows:
            return None
        at = {key: j for j, key in enumerate(arrays.keys)}
        columns = [at[('flow', self.net.flows[f])] for f in self.kept_flows]
        met = np.flatnonzero(abs(arrays.A[:, columns]).sum(axis=1) > 0)
        rows = ', '.join(_row_name(arrays.row_keys[i]) for i in met.tolist()) or 'none'
        values = ', '.join(
            f'{self.net.flows[f]} = {digits(arrays.lower[j])}' for f, j in zip(self.kept_flows, columns)
        )
        return (
            f'the flows that it does not name keep local sharing ({values}), and meet its rows ({rows}): '
            'name them in its solve_for to decide them'
        )

    def _route_request(self, f, mine):
        """The signed request of route f, as the program writes it."""
        flow = self.net.flows[f]
        signed = float(self._settings([self.plan.flows[flow].request], self.t)[0])
        if not math.isfinite(signed):
            raise SimulationError(
                f'{flow}: a request that is {digits(signed)} at {digits(self.t)} h', kind='bad_setting'
            )
        return signed

    def _place(self, s):
        """The place of a store in the order in which the oracle meets the stores of a problem: by
        the first connection that meets it, its flows in their order of creation, a connection's
        source before its sink."""
        found = self._touch
        if found is None:
            net, plan = self.net, self.plan
            found = self._touch = {}
            order = sorted(range(len(net.source)), key=lambda c: (plan.number(net.flows[int(net.of[c])]), c))
            for place, c in enumerate(order):
                for end, which in ((int(net.source[c]), 0), (int(net.sink[c]), 1)):
                    if end >= 0:
                        found.setdefault(end, (place, which))
        return found[s]

    def _result(self, name):
        """The column of a result that is no flow: its domain, its reference and its scale."""
        run, plan = self.run, self.plan
        value = plan.values[name]
        reader = self._reader()

        def current(node):
            return self._known_value(node, reader)

        def number(node, what, *, endpoint=False):
            if node is None:
                return None
            found = run.range_endpoint(node, current) if endpoint else current(node)
            if isinstance(found, bool) or not isinstance(found, int | float | Fraction) or math.isnan(found):
                raise SimulationError(f'{name}: {what} is {found!r}, not a number', kind='not_finite')
            return float(found)

        low = number(value.lower, 'its lower bound', endpoint=True)
        high = number(value.upper, 'its upper bound', endpoint=True)
        if name not in run.ways.references or self._own_unknown(name):
            run.ways.refer(name, number(value.node, 'its reference'))
        reference = self._of_run(REFERENCE, name, self.t)
        scale = number(value.scale, 'its scale')
        lower = -math.inf if low is None else low
        upper = math.inf if high is None else high
        if lower > upper:
            own = abs(scale) if scale is not None else plan.comparison_quantity(name).unit
            point = collapsed_interval(plan.units.comparisons.factor, own, lower, upper)
            if point is not None:
                lower = upper = point[0]
        if scale is None:
            width = upper - lower
            scale = width if math.isfinite(width) and width > 0 else 1.0
        return self.problem_.unknown(('value', name), lower, upper, OTHER, reference, abs(scale))

    def _own_unknown(self, name):
        """Whether a result is an unknown of the solver's own, whose preferred value it evaluates at
        each solve (a stored number keeps the reference of its initializer, evaluated once)."""
        key = self.plan.values[name].key
        return len(key.steps) == 2 and f'{key.owner}.{key.steps[0]}' == self.declared.id

    def _ends(self, t):
        """{(side, store): (request, capacity)} of the endpoints of the set's stores that have one."""
        plan, net = self.plan, self.net
        found, names = {}, []
        place = {store: s for s, store in enumerate(net.stores)}
        for (store, side), end in plan.ends.items():
            if store in place and (end.capacity is not None or plan.settled(end)):
                names.append(((SIDES.index(side), place[store]), end))
        if not names:
            return found
        settings = [end.request for _, end in names]
        settings += [end.capacity for _, end in names if end.capacity is not None]
        # A request or a capacity below zero inside the band of `request >= 0` or `capacity >= 0` counts
        # as zero, and one below it by more stops the run (changes 48 and 50).
        values = zero_or_more(
            self._settings(settings, t),
            within=within_band(self.plan.units.comparisons, [nodes.ref(name) for name in settings]),
        ).tolist()
        requests, caps = values[: len(names)], iter(values[len(names) :])
        for (where, end), wanted in zip(names, requests):
            cap = next(caps) if end.capacity is not None else None
            if not math.isfinite(wanted) or wanted < 0 or (cap is not None and (math.isnan(cap) or cap < 0)):
                limit = 'no capacity' if cap is None else f'the capacity {digits(cap)}'
                raise SimulationError(
                    f'{end.store}.{end.side}: the request {digits(wanted)} and {limit} at {digits(t)} h: '
                    'a request and a capacity must be finite and not below zero by more than their band',
                    kind='bad_setting',
                )
            found[where] = (wanted, cap)
        return found

    # ---- expressions with unknowns ----------------------------------------------------------------

    def _of_run(self, door, what, t):
        """One read of the run at time t, at one of its doors: the values of names as an array
        (`COLUMNS`, `Columns.at`), the value of a name (`VALUE`, `Run.value`), its value on the
        branches of the region (`REGION`, `Run.in_region`), the names of the entries that a reduction
        of resolved entries keeps now (`PRESENT`, `Collection.present`), the reference that the run
        holds of a result (`REFERENCE`, `Ways.references`, which `_result` gives), and the time itself,
        which an expression of the problem reads by the name `t` (`CLOCK`, `_reader`). A problem
        reads the state of the run and the time here and nowhere else, and a problem that is being
        formed keeps each read in its order (`problem`), so that `same` can make the reads again."""
        if door == CLOCK:
            found = float(t)
        elif door == COLUMNS:
            found = self.columns.at(what, t)
        elif door == REGION:
            found = self.run.in_region(what, t, self.region)
        elif door == VALUE:
            found = self.run.value(what, t, at_keys=True)
        elif door == PRESENT:
            found = what.asked(what.present(self.run))
        else:
            found = self.run.ways.references.get(what)
        if self._log is not None:
            self._log.append((door, what, t, found))
        return found

    def _reader(self):
        """The read of a name of an expression at the time of the problem: the time itself for the
        name `t` (`CLOCK`), which is no branch input, and each other name at the door of its value."""
        t, of_run = self.t, self._of_run
        door = VALUE if self.region is None else REGION

        def read(name):
            return of_run(CLOCK if name == 't' else door, name, t)

        if not self.conditional:
            return read

        def observed(name):
            if name != 't':
                self.consulted.add(name)
            return read(name)

        return observed

    def asked(self, t):
        """The request of each connection at time t, by the rule of its sign (`engine.requests`):
        tested where the problem is made at a state that the way accepts (`accepted`)."""
        self.t = t
        raw = np.array(self._settings([c.request for c in self.connections], t), float)
        within = authored = None
        if np.any((raw < 0) & ~self.exempt):
            if self.accepted:
                of = [nodes.ref(c.request) for c in self.connections]
                within = within_band(self.plan.units.comparisons, of)
                if self.region is not None and self.region.signs:
                    # A held branch can continue below zero past its switch: the request that the
                    # program writes decides there.
                    def authored(k):
                        return self._of_run(VALUE, self.connections[k].request, t)
            else:
                self.below = True
        return asked_of(self.net, raw, t, accepted=self.accepted, within=within, authored=authored)

    def breach(self, t):
        """The place of the first request at time t, with the branches that the segment holds, that is
        below zero by more than its band (`requests.breach`), or None: a read for a watch of a step
        (`MovingDeclared._breaches`), which changes nothing that the problem holds."""
        before, self.t = self.t, t
        try:
            raw = np.array(self._settings([c.request for c in self.connections], t), float)
        finally:
            self.t = before
        of = [nodes.ref(c.request) for c in self.connections]
        return breach(raw, within=within_band(self.plan.units.comparisons, of), exempt=self.exempt)

    def _settings(self, names, t):
        if self.region is None:
            return self._of_run(COLUMNS, names, t)
        read = self._reader()
        return np.array([read(name) for name in names])

    def _known_value(self, node, read):
        """The value of a node that reads no unknown. Its evaluation gets no time: it reads the name
        `t` with `read`, as each other name (`_reader`), so the time is a read of the problem."""
        if self.region is not None:
            node = self.region.expression(node)
        return lazily(node, read, self.plan.units)

    def value(self, node):
        """The value of a node at the instant: a number, a yes/no or a text where it reads no
        unknown; else an `Affine` (a number where its unknowns cancel), or the relations of a test (a
        list of (Affine, op, label)). It is a fold of the node (`fold.fold`) whose arithmetic is the
        linear form of the core (`core/linear.py`), with the solver's own analyses on top (`_table`):
        a name that reads an unknown (`_name`), the relations of a comparison, a conjunction and a
        membership, `max` as an epigraph, and the forms that the language of a solver refuses. Each
        formula that reads an unknown is folded in the place of its name, with no recursion, so a
        chain of formulas of any length reads the unknown at its end; what each such name gives is
        found once at the instant."""
        if not self._symbolic(node):
            return self._known_value(node, self._reader())
        return _plain(forms.form(node, self._known, self._constant, self._test, self._table))

    def _known(self, node):
        """What the fold of a value (`value`) settles: a part that reads no unknown is its value at the
        instant (a number as its form), a name that reads one what the name gives (`_name`)."""
        if not self._symbolic(node):
            return _form(self._known_value(node, self._reader()))
        if isinstance(node, nodes.Ref):
            return self._name(node.name)
        return PARTS

    def _constant(self, node):
        """The number of a factor or a divisor that reads no unknown, from its form."""
        return forms.number((yield node))

    def _test(self, node):
        """The yes/no of the test of a conditional, which reads no unknown (the checks refuse a
        relation under a condition)."""
        test = _plain((yield node))
        if isinstance(test, list | Affine):
            raise self._unchecked('a relation under a condition')
        return bool(test)

    def _handlers(self):
        """The handler of each operation in a value (`value`): an operation with a linear rule
        (`ops.Operation.linear`) by that rule of the core, the arithmetic with the solver's checks on
        top (`_arithmetic`) and the branch of a test; the relations of a comparison, of `and`, of
        `all(...)` and of a membership, `max` as an epigraph; each other operation of an unknown is
        one that the checks refuse."""

        def unchecked(what):
            def handler(_, node):
                raise self._unchecked(what if isinstance(what, str) else what(node))

            return handler

        rules = {
            'sum': self._arithmetic('sum'),
            'product': self._arithmetic('product'),
            'quotient': self._arithmetic('quotient'),
            'choice': forms.RULES['choice'],
        }
        table = dict.fromkeys(
            ops.OPERATIONS, unchecked(lambda node: f'the function {node.function} of an unknown')
        )
        table.update(
            {
                **{
                    name: rules[operation.linear]
                    for name, operation in ops.OPERATIONS.items()
                    if operation.linear is not None
                },
                'not': unchecked('not of a relation or of an unknown'),
                'pow': unchecked(lambda node: f'the operation {node.op} of an unknown'),
                **dict.fromkeys(('eq', 'ne', 'lt', 'le', 'gt', 'ge'), self._compared),
                **dict.fromkeys(('and', 'or'), self._joined),
                'all': self._all,
                'within': self._membership,
                'max': self._greatest,
                'min': unchecked('min of an unknown'),
            }
        )
        return ops.handlers('the value of a declared solver', table)

    def _arithmetic(self, rule):
        """The handler of an operation whose form is a rule of the core (`core/linear.py`, `rule`), with
        the checks of the solver before it: no arithmetic on a relation, a number where one is
        expected, no product of two unknowns, no division by an unknown or by zero."""
        core = forms.RULES[rule]

        def handler(hooks, node):
            found = []
            for part in node.children:
                found.append((yield part))
            if any(isinstance(value, list) for value in found):
                raise self._unchecked('arithmetic on a relation')
            for value in found:
                _numeric(value)
            if rule == 'product' and all(forms.number(value) is None for value in found):
                raise self._unchecked('a product of two unknowns')
            if rule == 'quotient':
                divisor = forms.number(found[1])
                if divisor is None:
                    raise self._unchecked('a division by an unknown')
                if divisor == 0:
                    raise SimulationError(
                        f'a division by zero in the solver {self.declared.id}', kind='evaluation'
                    )
            return (yield from core(hooks, node))

        return handler

    def _compared(self, _, node):
        values = []
        for part in node.operands:
            values.append(_plain((yield part)))
        return self._chain(node, values, ())

    def _joined(self, _, node):
        return (yield from self._each(node.values, node.op))

    def _all(self, _, node):
        return (yield from self._each(node.args, 'and'))

    def _each(self, parts, op):
        """`and` (or `all(...)`) of relations and yes/no values: their relations, a no that can never
        hold; `or` of yes/no values (the checks refuse a disjunction of relations)."""
        found = []
        for part in parts:
            value = _plain((yield part))
            if op == 'or' and isinstance(value, list | Affine):
                raise self._unchecked('a disjunction')
            if isinstance(value, list):
                found += value
            elif op == 'and' and not value:
                return [(Affine({}, 1.0), '<=', ())]  # false can never hold
            elif op == 'or' and value:
                return True
        return found if op == 'and' else False

    def _greatest(self, _, node):
        values = []
        for part in node.args:
            values.append((yield part))
        keys = [('max', nodes.text(node), k) for k in range(1, len(values))]
        return self._epigraph(values, keys, every=False)

    def _epigraph(self, values, keys, every):
        """The greatest of `values` (of the fold): each next one as the greatest before it plus the
        positive part of their gap (`_positive`), an INTERNAL unknown of the library where the gap
        reads one (each with its key of `keys`); of two numbers, the greater, unless `every`."""
        best = values[0]
        for key, value in zip(keys, values[1:]):
            if every or _unknown(best) or _unknown(value):
                gap = forms.added(_numeric(value), forms.scaled(_numeric(best), -1))
                best = forms.added(_numeric(best), _form(self._positive(key, _affine_of(gap))))
            else:
                best = _form(max(_plain(best), _plain(value)))
        return best

    def _chain(self, node, values, label):
        """The relations of a chain of comparisons of `values`, each pair once (`_compare`)."""
        found = []
        for op, left, right, a, b in zip(node.ops, node.operands, node.operands[1:], values, values[1:]):
            found += _compare(op, a, b, left, right, label, self)
        return found

    def _membership(self, _, node):
        """A membership `x in [lo, hi]` that reads an unknown (`expr.membership`): x and its ends are
        read once, the ends that the instant knows are checked as every evaluation of a membership
        checks them (a reversed interval is an error that names itself, `ops.REVERSED`; spec: "Reversed
        bounds are an error"), and the membership is the chain `lo <= x <= hi` of its relations."""
        chain, _, _ = nodes.membership(node)
        values = []
        for part in node.args:
            values.append(_plain((yield part)))
        x, low, high = values
        if not isinstance(low, Affine | list) and not isinstance(high, Affine | list):
            if self.plan.units.comparisons.ordered('gt', node.args[1], node.args[2], low, high):
                raise ExpressionError(f'{ops.REVERSED}: [{low!r}, {high!r}]')
            if low > high:
                low = high = high + (low - high) / 2
        return self._chain(chain, [low, x, high], ())

    def _unchecked(self, what):
        """The fault of a form that the checks of every program refuse before it runs
        (`program/solvers.py`): a defect of the engine or of those checks, not of the program
        (`InternalFault`)."""
        return InternalFault(f'{what} in the solver {self.declared.id}, which the checks of a program refuse')

    def _name(self, name):
        """What a name that reads an unknown gives (the unknown, or what a formula, a reduction or a
        dynamic read gives of it: a computation of the fold of `value`), found once at the instant."""
        if self.conditional:
            self.consulted.add(name)
        found = self._names.get(name)
        if found is None:
            found = self._names[name] = yield from self._named(name)
        return found

    def _named(self, name):
        if name in self.undecided:
            raise self._unchecked(f'{name}, which it does not determine')
        if name in self.cols:
            return {self.cols[name]: (1.0, 1.0)}
        value = self.plan.values[name]
        if value.kind == FORMULA or (self.region and name in self.region.defined):
            found = yield value.node
            if isinstance(found, list):
                return [(affine, op, (name, *label)) for affine, op, label in found]
            return found
        collection = self.plan.collections.get(name)
        if collection is None:
            raise self._unchecked(f'{name}, which the problem reads as an unknown')
        # A filter and a key read the time with the reader too (`_known_value`): they get no time.
        if collection.dynamic:
            # Members that change in a run, which known numbers keep and select.
            members = self.plan.members(collection.source)
            if any(self.reads_unknown(control) for control in collection.controls(members, self.plan)):
                raise self._unchecked(f'{collection.quoted}: a filter or a key that reads an unknown')
            read, units = self._reader(), self.plan.units
            if collection.selects:
                held = self.region.keyed(name) if self.region is not None else UNHELD
                if held is None:
                    raise none_selected(collection, read, units, None)
                if held is not UNHELD:
                    return (yield nodes.ref(held))
                point = collection.member_at(members, self.plan, read, None, units, at_keys=True)
                return (yield nodes.ref(self.plan.project(point, collection.steps)))
            members = collection.selected(members, read, units, None, self.plan)
            names = [self.plan.project(point, collection.steps) for point in members]
            return (yield from self._reduced(collection.op, names, collection.spelled))
        if not collection.selects:
            # A reduction of resolved entries: the values of the entries that its where keeps.
            names = self._of_run(PRESENT, collection, self.t)
            return (yield from self._reduced(collection.op, names, collection.spelled))
        # A keyed read that selects its member from known numbers reads that member's value.
        if self._symbolic(collection.key) or any(
            self.reads_unknown(read) for read in collection.reads() - set(collection.names)
        ):
            raise self._unchecked(f'{collection.quoted}: a lookup keyed by an unknown')
        held = self.region.keyed(name) if self.region is not None else UNHELD
        if held is not UNHELD and held is not None:
            return (yield nodes.ref(held))
        entry = None if held is None else selected(collection, self._reader(), self.plan.units, None)
        if entry is None:
            # As the same read of known numbers (`collections._looked_up`): the run stops with `evaluation`.
            raise none_selected(collection, self._reader(), self.plan.units, None)
        return (yield nodes.ref(collection.names[entry]))

    def _reduced(self, op, names, spelled):
        """What a sum, an `all` or a `max` of the values of `names` gives (a computation of the fold of
        `value`)."""
        if op == 'sum':
            total = {}
            for name in names:
                found = yield nodes.ref(name)
                if isinstance(found, list):
                    raise self._unchecked(f'{spelled}: a sum of relations')
                total = forms.added(total, _numeric(found))
            return total
        if op == 'all':
            found = []
            for name in names:
                value = _plain((yield nodes.ref(name)))
                if isinstance(value, list):
                    found += [(affine, o, label or (name,)) for affine, o, label in value]
                elif not value:
                    return [(Affine({}, 1.0), '<=', (name,))]
            return found
        if op == 'max':
            values = []
            for name in names:
                values.append((yield nodes.ref(name)))
            if not values:
                # As `max` of known numbers (`collections.combined`): the run stops with `evaluation`.
                raise ExpressionError(f'{spelled}: max of an empty collection has no value')
            return self._epigraph(values, [('max', spelled, name) for name in names[1:]], every=True)
        raise self._unchecked(f'{spelled}: {op} of an unknown')


def _form(value):
    """A value as the fold of `Former.value` holds it: a number or an `Affine` as its linear form
    (`core/linear.py`, the constant times `ONE`), anything else as itself."""
    if isinstance(value, Affine):
        found = {column: (v, v) for column, v in value.terms.items()}
        if value.constant:
            found[forms.ONE] = (value.constant, value.constant)
        return found
    if isinstance(value, bool) or not isinstance(value, int | float):
        return value
    return {forms.ONE: (float(value), float(value))}


def _plain(value):
    """A value of the fold as `Former` reads it: a form that reads an unknown is an `Affine`, one that
    reads none its number; a relation, a yes/no or a text is itself."""
    if not isinstance(value, dict):
        return value
    affine = _affine_of(value)
    return affine if affine.terms else affine.constant


def _affine_of(form):
    """The `Affine` of a form of the fold."""
    return Affine(
        {column: lo for column, (lo, _) in form.items() if column is not forms.ONE},
        form.get(forms.ONE, forms.NONE)[0],
    )


def _unknown(value):
    """Whether a value of the fold reads an unknown."""
    return isinstance(value, dict) and any(column is not forms.ONE for column in value)


def _numeric(value):
    """A value of the fold that arithmetic reads: a form, or a number where one is expected."""
    return value if isinstance(value, dict) else _form(_number(value))


def _compare(op, a, b, left, right, label, former):
    """The relations of `a op b`, or the yes/no of two numbers."""
    if not isinstance(a, Affine) and not isinstance(b, Affine):
        if isinstance(a, list) or isinstance(b, list):
            raise former._unchecked('a comparison of a relation')
        return (
            []
            if former.plan.units.comparisons.ordered(op, left, right, a, b)
            else [(Affine({}, 1.0), '<=', label)]
        )
    if op in ('lt', 'gt', 'ne'):
        spelling = {'lt': '<', 'gt': '>', 'ne': '!='}[op]
        raise former._unchecked(f'the relation {spelling}')
    if op == 'le':
        return [(_difference(a, b), '<=', label)]
    if op == 'ge':
        return [(_difference(b, a), '<=', label)]
    return [(_difference(a, b), '==', label)]


def _difference(a, b):
    """The `Affine` of `a - b`, for an `Affine` or a number each (`core/linear.py`)."""
    return _affine_of(forms.added(_numeric(_form(a)), forms.scaled(_numeric(_form(b)), -1)))


def _relations(found, origin):
    """The relations of a constraint's value: a yes holds, a no can never hold."""
    if isinstance(found, list):
        return found
    if isinstance(found, Affine):
        raise InternalFault(f'{origin}: a constraint that is a number, which the checks of a program refuse')
    return [] if found else [(Affine({}, 1.0), '<=', ())]


def _matrix(rows, width):
    """A sparse matrix of the rows given as {column: coefficient}, `width` columns wide."""
    count = sum(len(terms) for terms in rows)
    at, columns, values = np.empty(count, np.int64), np.empty(count, np.int64), np.empty(count)
    k = 0
    for i, terms in enumerate(rows):
        n = len(terms)
        at[k : k + n] = i
        columns[k : k + n] = np.fromiter(terms.keys(), np.int64, n)
        values[k : k + n] = np.fromiter(terms.values(), float, n)
        k += n
    return sp.csr_array((values, (at, columns)), shape=(len(rows), width))
