"""The declared decisions of a program: what a solver may say about what it determines.

A solver (spec, "An entity owns its solver") determines the fields that its `solve_for` names (stored
numbers, the rates of flows and routes, served fractions) and its new unknowns. Its constraints and
its objectives are the language of a convex problem: affine `==`, `<=` and `>=` relations, their
conjunction (`and`, `all(...)`), and objectives that are affine, or that are sums of positive parts
(`max(0 W, request - actual_rate)`) to minimize. `Builder.finish` checks this on every program, of a
model text or of a test, after the program's own checks (`check.check`), because the program says
plainly what each read reaches (`check.resolved`). Each refusal is a `check.Diagnostic` at the origin
of the part:

- **A form that the language leaves out** (`solver_form`): a strict inequality, `!=`, a
  disjunction, `any(...)`, `count(...)` or `not` of a relation, a relation under a condition (`C and
  rel`, a chain with a known pair, `rel if C else ...`), a choice whose test reads an unknown, a
  selection of members that reads one (the test of a `where`, the key of a lookup and the keys of
  the members that it selects from), and a domain, a preferred value or a scale that reads one.
- **A nonlinear problem** (`nonlinear`): a product of two unknowns, a division by an unknown, a
  power or a function of one other than `max`, `min` of one, and a positive part that is negated,
  subtracted, scaled by a negative number written in place, nested in another, on the large side of
  a relation or maximized. (A yes/no or a member of an enum that a solver would choose, the
  yes-or-no problem, is refused where it is declared, as the other refusals of an unknown and of a
  `solve_for` entry are: by the checker and by `semantic.py`, with one code and one message each,
  `check.SOLVER_PARTS`.)
- **A missing participant** (`participant`): a rate that a constraint or an objective reads (the
  `actual_rate` of a flow, a route, a leg or an endpoint, a served fraction) and that its solver
  does not determine; and a constraint or an objective that reads nothing that its solver
  determines. A rate of the instant is the decision's own or no part of it.
- **Two solvers in one connected set** (`two_solvers`): two solvers, or the solvers of two members of
  one template, whose determined rates lie in one connected set of flows and stores (flows that share
  a store, as far as they reach) would choose rates that compete, so the model is refused with both
  named: one coordinating solver must own the joint decision. This is the oracle's rule of one
  solver for each calculation. The flows of entities and of events count, with ends resolved member
  by member through links; an end through an event's parameter is known only at a start, and the run
  refuses two solvers that such a flow joins. What is read live joins sets too, as the run joins
  them at its start (`Plan.connect`): a solver, or a formula of a request or a capacity of a flow of
  an entity or of an endpoint at its ends, that reads a stored number which a flow of an entity
  moves joins that flow's set, and two solvers that such reads join are refused with both named.
  These rules follow only the reads that they resolve exactly. A read through a `where`, a `by` or
  a lookup, through a rate or a setting of a flow, or through the members of a dynamic collection,
  a bound of a store that a solver determines, and the settings of a flow of an event join nothing
  here: the run refuses, with the kind `two_solvers`, the solvers that they join
  (docs/compiler.md).

What a read is for a solve: an unknown of the solver, or a stored value or a rate that it determines,
is affine; anything else is known, a coefficient read at each solve (another solver's results are
known: they settle first, in dependency order). A formula is read through, its template's body and
each member's own, in the scope of its owner. The classes are per template, not per member, so a
check of participants is conservative: a rate of one member stands for the same rate of every member.
"""

from __future__ import annotations

import dataclasses
from itertools import pairwise

from ..core import expr as nodes
from ..core import ops, signs
from ..core.fold import PARTS
from . import check
from . import parts as p
from .refs import (
    By,
    Expr,
    Formula,
    Instances,
    Literal,
    Local,
    Lookup,
    Named,
    Path,
    Reduce,
    Root,
    This,
    Where,
    spelled,
)

# What an expression is for a solve, in rising order: known for the solve; affine in what the solver
# determines; affine with positive parts (convex); a conjunction of affine relations (a constraint).
KNOWN, AFFINE, CONVEX, RELATION = range(4)


class _Refused(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


class _Unsettled(Exception):
    """A formula whose class the classification of another one reads before it is known
    (`_Decision.settle`)."""

    def __init__(self, key, body, scope):
        super().__init__(key)
        self.key, self.body, self.scope = key, body, scope


def problems(program):
    """The refusals of the declared decisions of a program, each a `check.Diagnostic`, in the order
    of its templates and solvers."""
    found = []
    checker = _Checker(program)
    for template in program.templates:
        for solver in template.solvers:
            found.extend(_Decision(checker, template, solver).problems())
    found.extend(_connected(program, checker.paths))
    return found


class _Checker:
    """What every decision of a program shares: its paths resolved (`check.resolved`), the template
    of each event, and the incidence of each endpoint (the rate of each flow incident there, for an
    endpoint's total)."""

    def __init__(self, program):
        self.program = program
        self.paths = check.resolved(program)
        self.event_template = {}
        self.incidence = {}  # (store key, side) -> [(rate key, reversible)]
        for template in program.templates:
            scope = check.Scope(template)
            for flow in template.flows:
                self.incident(flow, template.name, scope)
            for event in template.events:
                self.event_template[id(event)] = template
                inner = check.Scope(template, event)
                for local in event.locals:
                    if isinstance(local, p.Flow):
                        self.incident(local, event.origin, inner)

    def incident(self, flow, owner, scope):
        rate = ('rate', owner, flow.name)
        reversible = flow.kind == p.REVERSIBLE
        for connection in flow.legs if flow.kind == p.LEGS else (flow,):
            sides = (('outflow', connection.source), ('inflow', connection.sink))
            if reversible:  # a route takes from and gives to both of its ends
                sides += (('inflow', connection.source), ('outflow', connection.sink))
            for side, end in sides:
                if not isinstance(end, Path):
                    continue
                store = self.paths.found(end, scope)
                if store is not None and store.kind == 'value':
                    key = ('value', check.owner_key(store.owner), store.part.name)
                    self.incidence.setdefault((key, side), []).append((rate, reversible))


class _Decision:
    """One solver of a template: the keys of what it determines (in the form of the program's check
    of `solve_for`), and the class of each of its expressions."""

    def __init__(self, checker, template, solver):
        self.checker, self.solver = checker, solver
        self.paths = checker.paths
        self.scope = check.Scope(template, solver=solver)
        self.rates, self.values = set(), set()
        for entry in solver.solve_for:
            found = self.paths.found(entry, self.scope)
            if found is None:
                continue
            if found.kind == 'value':
                self.values.add(('value', check.owner_key(found.owner), found.part.name))
            elif found.kind == 'property' and found.of.kind == 'flow' and found.of.part is not None:
                self.rates.add(('rate', check.owner_key(found.of.owner), found.of.part.name))
        # The class of each formula that has one, and the formulas being settled (`settle`).
        self.formulas, self.open = {}, {}

    def problems(self):
        """The refusals of this solver's domains, constraints and objectives."""
        out = []

        def classified(expression, origin):
            try:
                return self.expr(expression, self.scope)
            except _Refused as refused:
                out.append(check.Diagnostic(refused.code, origin, refused.message))
                return None

        for unknown in self.solver.unknowns:
            for what, expression in (
                ('domain', unknown.lower),
                ('domain', unknown.upper),
                ('preferred value', unknown.init),
                ('scale', unknown.scale),
            ):
                if classified(expression, unknown.origin) not in (KNOWN, None):
                    out.append(
                        check.Diagnostic(
                            'solver_form',
                            unknown.origin,
                            f'the {what} of {unknown.name} reads what the solver determines: write the '
                            'relation under constraints',
                        )
                    )
        for constraint in self.solver.constraints:
            if classified(constraint.test, constraint.origin) == KNOWN:
                out.append(
                    check.Diagnostic(
                        'participant',
                        constraint.origin,
                        'the constraint reads nothing that its solver determines, so it constrains no '
                        'answer: relate what solve_for names',
                    )
                )
        for objective in self.solver.objective:
            found = classified(objective.expr, objective.origin)
            if found == KNOWN:
                out.append(
                    check.Diagnostic(
                        'participant',
                        objective.origin,
                        'the objective reads nothing that its solver determines, so it ranks no answer',
                    )
                )
            elif found == CONVEX and objective.sense == 'maximize':
                out.append(
                    check.Diagnostic(
                        'nonlinear',
                        objective.origin,
                        'maximize of a positive part is not convex: minimize the shortfall instead, as '
                        'minimize(max(0 W, request - actual_rate))',
                    )
                )
        return out

    # ---- expressions ----------------------------------------------------------------------------

    def expr(self, expression, scope):
        """The class of an expression of the program in a scope: KNOWN, AFFINE, CONVEX or RELATION."""
        if not isinstance(expression, Expr):
            return KNOWN
        return self.node(expression.node, expression, scope)

    def node(self, node, expression, scope):
        if isinstance(node, nodes.Ref):
            return self.read(expression.read(node.name), scope)
        if isinstance(node, nodes.Unary):
            found = self.node(node.operand, expression, scope)
            if node.op == 'not' and found == RELATION:
                raise _Refused(
                    'solver_form', 'not of a relation is left out: a solver enforces each relation'
                )
            if node.op == 'neg' and found == CONVEX:
                raise _Refused('nonlinear', 'the negative of a positive part is not convex')
            return found
        if isinstance(node, nodes.Binary):
            return self.binary(node, expression, scope)
        if isinstance(node, nodes.Compare):
            return self.compare(node, expression, scope)
        if isinstance(node, nodes.BoolOp):
            found = [self.node(value, expression, scope) for value in node.values]
            return self.joined(node.op, found)
        if isinstance(node, nodes.IfElse):
            if self.node(node.test, expression, scope) != KNOWN:
                raise _Refused(
                    'solver_form',
                    'a choice whose test reads what the solver determines is left out: the test of an '
                    'if in a solver is known',
                )
            found = [self.node(item, expression, scope) for item in (node.body, node.orelse)]
            if RELATION in found:
                raise _Refused(
                    'solver_form', 'a relation under a condition is left out: a solver enforces each relation'
                )
            return max(found)
        if isinstance(node, nodes.Call):
            return self.call(node, expression, scope)
        return KNOWN

    def binary(self, node, expression, scope):
        left, right = (self.node(item, expression, scope) for item in (node.left, node.right))
        if node.op in ('add', 'sub'):
            if node.op == 'sub' and right == CONVEX:
                raise _Refused('nonlinear', 'a positive part that is subtracted is not convex')
            return max(left, right)
        if node.op == 'mul':
            if left != KNOWN and right != KNOWN:
                raise _Refused(
                    'nonlinear', 'a product of two values that the solver determines is not affine'
                )
            known = node.left if left == KNOWN else node.right
            if CONVEX in (left, right) and _sign(known) < 0:
                raise _Refused('nonlinear', 'a positive part times a negative number is not convex')
            return max(left, right)
        if node.op == 'div':
            if right != KNOWN:
                raise _Refused('nonlinear', 'a division by a value that the solver determines is not affine')
            if left == CONVEX and _sign(node.right) < 0:
                raise _Refused('nonlinear', 'a positive part divided by a negative number is not convex')
            return left
        if left != KNOWN or right != KNOWN:
            raise _Refused('nonlinear', 'a power of a value that the solver determines is not affine')
        return KNOWN

    def compare(self, node, expression, scope):
        found = [self.node(item, expression, scope) for item in node.operands]
        return self.chain(node.ops, found)

    def chain(self, ops, found):
        """A chain of comparisons (`ops` between the classes `found` of its operands): KNOWN, or the
        conjunction of the relation of each pair."""
        if RELATION in found:
            raise _Refused('solver_form', 'a comparison of a relation is left out: write the relations apart')
        if max(found) == KNOWN:
            return KNOWN
        for op, left, right in zip(ops, found, found[1:]):
            if max(left, right) == KNOWN:
                raise _Refused(
                    'solver_form',
                    'a relation under a condition is left out: a chain of comparisons in a solver relates '
                    'what it determines in each pair',
                )
            if op in ('lt', 'gt'):
                raise _Refused('solver_form', 'a strict inequality is left out of a solver: write <= or >=')
            if op == 'ne':
                raise _Refused('solver_form', '!= is left out of a solver: it enforces ==, <= and >=')
            if (
                (op == 'le' and right == CONVEX)
                or (op == 'ge' and left == CONVEX)
                or (op == 'eq' and CONVEX in (left, right))
            ):
                raise _Refused(
                    'nonlinear',
                    'a positive part on the large side of a relation, or in an equality, is not convex',
                )
        return RELATION

    def joined(self, op, found):
        """`and` or `or` of values, or `all(...)` (`and`) of the members of a projection."""
        if RELATION not in found:
            return KNOWN
        if op == 'or':
            raise _Refused('solver_form', 'a disjunction is left out of a solver: it enforces each relation')
        if KNOWN in found:
            raise _Refused(
                'solver_form', 'a relation under a condition is left out: a solver enforces each relation'
            )
        return RELATION

    def call(self, node, expression, scope):
        if node.function == 'q':
            return KNOWN
        found = [self.node(arg, expression, scope) for arg in node.args]
        if max(found, default=KNOWN) == KNOWN:
            return KNOWN
        if node.function == 'within':
            # `x in [lo, hi]`: the chain `lo <= x <= hi`, a relation of each pair; the ends that a
            # solve knows are checked when it reads them (`ops.REVERSED`).
            return self.chain(('le', 'le'), [found[1], found[0], found[2]])
        if node.function == 'max':
            return self.positive(found)
        if node.function == 'sum':
            return max(found)
        if node.function in ('all', 'any'):
            if node.function == 'any' and RELATION in found:
                raise _Refused('solver_form', 'any(...) of relations is left out: a solver enforces each one')
            return self.joined('and', found)
        if node.function == 'min':
            raise _Refused('nonlinear', 'min of a value that the solver determines is not convex')
        raise _Refused('nonlinear', f'{node.function} of a value that the solver determines is not affine')

    def positive(self, found):
        """`max(...)` of values of which one at least is affine: a positive part, which is convex."""
        if CONVEX in found:
            raise _Refused('nonlinear', 'a positive part of a positive part is left out of a solver')
        return CONVEX

    # ---- reads ----------------------------------------------------------------------------------

    def read(self, read, scope):
        if isinstance(read, Path):
            self.keys(read, scope)
            return self.found(self.paths.found(read, scope), read)
        if not isinstance(read, Reduce):
            return KNOWN  # the time, a member of an enum, a history read: known for a solve
        self.keys(read.source, scope)
        element = self.found(self.paths.found(read.source, scope), read.source)
        if read.op == 'count' and element != KNOWN:
            raise _Refused('solver_form', 'count(...) of relations is left out: a solver enforces each one')
        if element == KNOWN:
            return KNOWN
        if read.op == 'sum':
            return element
        if read.op == 'max':
            return self.positive([element])
        if read.op == 'min':
            raise _Refused('nonlinear', 'min of values that the solver determines is not convex')
        if read.op == 'any':
            raise _Refused('solver_form', 'any(...) of relations is left out: a solver enforces each one')
        return element  # all(...): the conjunction of the relations of the members

    def keys(self, path, scope):
        """What selects the members on the way of a path is known: a lookup's key and the keys of the
        members that it selects from, and the test of each `where` (the run selects them before it
        solves). An input of the solver selects in the scope of its template."""
        start = path.start
        if isinstance(start, Lookup):
            if self.expr(start.key, scope) != KNOWN or self.member_keys(start.source, scope, path) != KNOWN:
                raise _Refused(
                    'solver_form', 'a lookup keyed by a value that the solver determines is left out'
                )
            self.keys(start.source, scope)
        elif isinstance(start, Where):
            found = self.paths.of(path, scope).chain[0]  # the collection that the test selects from
            item = None if found is None else dataclasses.replace(found, many=False)
            if self.expr(start.test, dataclasses.replace(scope, item=item)) != KNOWN:
                raise _Refused(
                    'solver_form',
                    'a where whose test reads what the solver determines is left out: the test of a '
                    'where in a solver is known',
                )
            self.keys(start.source, scope)
        elif isinstance(start, By):
            self.keys(start.source, scope)
        elif isinstance(start, Literal):
            for item in start.items:
                self.keys(item, scope)
        elif isinstance(start, Local):
            bound = self.input_of(start, scope)
            if bound is not None:
                self.keys(*bound)

    def member_keys(self, source, scope, path):
        """The class of the keys of the members that a lookup selects from: the field that the last
        `by` on its way names (members without one are keyed by their order, which is known). A
        lookup that reads the field that keys it (`by(k).at(x).k`) is no exception: the run selects
        its member before the solve, by the values that the keys have then. The way goes through
        each `where`, and from an input of the solver on through its source (`input_of`)."""
        while True:
            start = source.start
            if isinstance(start, Where):
                source = start.source
            elif isinstance(start, Local) and (bound := self.input_of(start, scope)) is not None:
                source, scope = bound
            else:
                break
        if not isinstance(source.start, By):
            return KNOWN
        found = self.paths.of(source, scope).chain[0]  # the collection that the `by` keys
        if found is None:
            return KNOWN
        member = dataclasses.replace(found, many=False)
        return self.found(self.paths.step(member, source.start.key), path)

    def input_of(self, start, scope):
        """Of a bare name that names an input of the solver, its source and the scope of its template,
        in which the input selects its members; None for any other bare name."""
        bound = self.paths.bare(start.name, scope)
        if bound is None or bound.kind != 'input':
            return None
        return bound.part.source, check.Scope(scope.template)

    def found(self, found, path):
        """The class of what a path names (one member's, or each member's of a projection)."""
        if found is None:
            return KNOWN
        if found.kind == 'unknown':
            return AFFINE if found.owner is self.solver else KNOWN
        if found.kind == 'value':
            if found.part.kind == p.FORMULA:
                return self.formula(found)
            key = ('value', check.owner_key(found.owner), found.part.name)
            return AFFINE if key in self.values else KNOWN
        if found.kind == 'property' and found.name in check.RATES:
            return self.rate(found.of, path)
        return KNOWN

    def formula(self, found):
        """A formula read through: its template's body and each member's own, in its owner's scope."""
        owner, name = found.owner, found.part.name
        if isinstance(owner, p.Template):
            scope = check.Scope(owner)
            bodies = [found.part.init, *(member.value(name) for member in owner.members)]
        elif isinstance(owner, p.Event):
            scope = check.Scope(self.checker.event_template.get(id(owner)), owner)
            bodies = [found.part.init]
        else:
            scope = check.Scope()
            bodies = [found.part.init]
        result = KNOWN
        for body in {id(body): body for body in bodies if isinstance(body, Formula)}.values():
            key = (id(body), check.owner_key(owner))
            if key not in self.formulas:
                if key in self.open:
                    continue  # a formula that reads itself: the run refuses it, and it adds nothing here
                if self.open:
                    raise _Unsettled(key, body, scope)
                self.settle(key, body, scope)
            result = max(result, self.formulas[key])
        return result

    def settle(self, key, body, scope):
        """The class of a formula, and of each formula that it reads through, each before the one that
        reads it, on an explicit stack (`open`, the formulas being settled, in order), so that a chain
        of formulas costs no depth of calls: a formula that the one on top reads and whose class is
        not known yet goes on top, and the one under it is classified again from its start."""
        self.open[key] = (body, scope)
        try:
            while self.open:
                top = next(reversed(self.open))
                body, scope = self.open[top]
                try:
                    self.formulas[top] = self.expr(body.expr, scope)
                except _Unsettled as unsettled:
                    self.open[unsettled.key] = (unsettled.body, unsettled.scope)
                    continue
                del self.open[top]
        finally:
            self.open.clear()

    def rate(self, of, path):
        """A rate of the instant, which the solver must determine: of a flow, a route or a flow with
        legs (affine), of a leg of a route (the positive part of the route's rate), of a leg of a flow
        with legs (its fraction times its request), or the total of an endpoint over its flows."""
        if of.kind == 'leg':
            self.need(('rate', check.owner_key(of.owner), of.part.name), path)
            return CONVEX
        if of.kind == 'flow' and of.part is None:
            return self.endpoint(of.of, path)
        if of.kind == 'flow':
            parent = of.of if of.of is not None and of.of.kind == 'flow' else of
            self.need(('rate', check.owner_key(parent.owner), parent.part.name), path)
            return AFFINE
        if of.kind == 'endpoint':
            return self.endpoint(of, path)
        return KNOWN

    def endpoint(self, end, path):
        store = ('value', check.owner_key(end.owner), end.part.name)
        incident = self.checker.incidence.get((store, end.name), [])
        for rate, _ in incident:
            self.need(rate, path)
        if not incident:
            return KNOWN
        return CONVEX if any(reversible for _, reversible in incident) else AFFINE

    def need(self, rate, path):
        if rate not in self.rates:
            raise _Refused(
                'participant',
                f'`{spelled(path)}` takes part in the decision of {self.solver.origin}, which does not '
                f'determine {rate[1]}.{rate[2]}: name its rate under solve_for',
            )


# ---- one solver for each connected set -----------------------------------------------------------


def _connected(program, paths):
    """`two_solvers`: the solvers whose determined rates lie in one connected set of flows and stores,
    member by member, and, when none does, the solvers that what is read live joins (`_coupled`).
    Nothing to do with fewer than two solvers on members."""
    instances = [
        (template, row, solver)
        for template in program.templates
        for solver in template.solvers
        for row in range(len(template.members))
    ]
    if len(instances) < 2:
        return []
    rows = _Rows(program, paths)
    parent = {}

    def find(node):
        parent.setdefault(node, node)
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for template in program.templates:
        scope = check.Scope(template)
        for row in range(len(template.members)):
            for flow in template.flows:
                rows.join(flow, flow.name, (template.name, row), scope, find, parent)
            for event in template.events:
                inner = check.Scope(template, event)
                for local in event.locals:
                    if isinstance(local, p.Flow):
                        rows.join(
                            local, f'{event.name}.{local.name}', (template.name, row), inner, find, parent
                        )
    owners, out = {}, []
    for template in program.templates:
        for solver in template.solvers:
            scope = check.Scope(template, solver=solver)
            # An entry that names the same places at every member is walked once.
            shared = {entry: None for entry in solver.solve_for if not _own(entry, scope, paths)}
            for row in range(len(template.members)):
                name, places = f'{template.members[row].id}.{solver.name}', []
                for entry in solver.solve_for:
                    if entry not in shared:
                        places += rows.walk(entry, (template.name, row), scope)
                        continue
                    if shared[entry] is None:
                        shared[entry] = rows.walk(entry, (template.name, row), scope)
                    places += shared[entry]
                sets = {find(('flow', *place[1:])) for place in places if place[0] == 'rate'}
                other = next(
                    (found for found in (owners.setdefault(each, name) for each in sets) if found != name),
                    None,
                )
                if other is not None:
                    out.append(
                        check.Diagnostic(
                            'two_solvers',
                            solver.origin,
                            f'{other} and {name} would choose rates that compete in one connected set '
                            'of flows and stores: one coordinating solver must own the joint decision',
                        )
                    )
                    break  # one refusal for each solver
    return out or _coupled(program, paths)


def _coupled(program, paths):
    """`two_solvers` by what is read live, at the start of a run, as `Plan.connect` joins: a flow of
    an entity joins the stores at its ends and, unless it has no store at either end, the stores
    that its settings read live (a formula of its request or its capacity, or of those of an
    endpoint at its ends); a solver joins the flows that it determines and the stores that its
    problem reads live (its relations, its objectives, and the domains, preferred values and scales
    of its unknowns). A store joins a reader only when a flow of an entity moves it, and the stores
    that one read reaches join each other. Each walk is exact (`_Rows` with `exact`), so each set
    here lies in one set of the run, which refuses two solvers in one set."""
    rows = _Rows(program, paths, exact=True)
    reads = _Reads(program, paths, rows)
    parent, joined, moving, settings = {}, {}, set(), []

    def find(node):
        parent.setdefault(node, node)
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    def union(a, b):
        parent[find(a)] = find(b)

    def join(found, node, kept=None):
        """Join a node with the places of `found` (a frozenset), those of `kept` alone if given. The
        places of one read are joined with each other once (`joined`), as the run joins them."""
        key = (found, kept is None)
        if key not in joined:
            chosen = [place for place in found if kept is None or place in kept]
            for a, b in pairwise(chosen):
                union(a, b)
            joined[key] = chosen[0] if chosen else None
        if joined[key] is not None:
            union(node, joined[key])

    for template in program.templates:
        scope = check.Scope(template)
        for row in range(len(template.members)):
            at = (template.name, row)
            for flow in template.flows:
                node, live = ('flow', *at, flow.name), []
                find(node)
                for connection in flow.legs if flow.kind == p.LEGS else (flow,):
                    live += [
                        (setting.expr, at, scope)
                        for setting in (connection.request, connection.capacity)
                        if isinstance(setting, Formula)
                    ]
                    ends = [(connection.source, 'outflow'), (connection.sink, 'inflow')]
                    if flow.kind == p.REVERSIBLE:  # a route takes from and gives to both of its ends
                        ends += [(connection.source, 'inflow'), (connection.sink, 'outflow')]
                    for end, side in ends:
                        if not isinstance(end, Path):
                            continue
                        for place in rows.walk(end, at, scope):
                            if place[0] == 'value':
                                moving.add(place)
                                union(place, node)
                                live += reads.endpoint(place, side)
                if flow.kind != p.DIRECTED or any(isinstance(end, Path) for end in (flow.source, flow.sink)):
                    settings.append((node, live))
    for node, live in settings:
        for expression, at, scope in live:
            join(reads.of(expression, at, scope), node, moving)
    for template in program.templates:
        for solver in template.solvers:
            scope = check.Scope(template, solver=solver)
            problem = [
                part
                for part in (
                    *(constraint.test for constraint in solver.constraints),
                    *(objective.expr for objective in solver.objective),
                    *(
                        part
                        for unknown in solver.unknowns
                        for part in (unknown.init, unknown.lower, unknown.upper, unknown.scale)
                    ),
                )
                if isinstance(part, Expr)
            ]
            # An entry that names the same places at every member is walked once.
            shared = {entry: None for entry in solver.solve_for if not _own(entry, scope, paths)}
            for row in range(len(template.members)):
                at = (template.name, row)
                node = ('solver', *at, solver.name)
                find(node)
                for entry in solver.solve_for:
                    found = shared.get(entry)
                    if found is None:
                        found = frozenset(
                            ('flow', *place[1:])
                            for place in rows.walk(entry, at, scope)
                            if place[0] == 'rate'
                        )
                        if entry in shared:
                            shared[entry] = found
                    join(found, node)
                for expression in problem:
                    join(reads.of(expression, at, scope), node, moving)
    owners, out = {}, []
    for template in program.templates:
        for solver in template.solvers:
            for row in range(len(template.members)):
                name = f'{template.members[row].id}.{solver.name}'
                other = owners.setdefault(find(('solver', template.name, row, solver.name)), name)
                if other != name:
                    out.append(
                        check.Diagnostic(
                            'two_solvers',
                            solver.origin,
                            f'{other} and {name} meet in one calculation through what is read live: a '
                            'solver, or a formula of a request or a capacity, that reads a stored number '
                            "which a flow moves joins that flow's set: one coordinating solver must own "
                            'the joint decision',
                        )
                    )
                    break  # one refusal for each solver
    return out


class _Reads:
    """What expressions read live at a member, for the sets of the start of a run (`_coupled`): the
    places of the values that they read (`_Rows`, exact), through formulas (a template's body or a
    member's own, in the scope of its owner) to the values that are no formula. A formula that reads
    itself adds nothing more. An expression whose reads name the same places at every member
    (`_own`) is read once; a chain of formulas of any length needs no recursion of Python."""

    def __init__(self, program, paths, rows):
        self.paths, self.rows = paths, rows
        self.root = {value.name: value for value in program.root}
        self.found, self.direct, self.owned = {}, {}, {}

    def of(self, expression, at, scope):
        """The places of the values that are no formula that an expression reads live at the member
        `at` (a frozenset)."""
        top = self._key(expression, at, scope)
        if top in self.found:
            return self.found[top]
        open_ = {top: (expression, at, scope)}  # being read, in order: the last on top
        while open_:
            key = next(reversed(open_))
            places, waiting = self._direct(key, *open_[key]), None
            leaves, parts = set(), []
            for place in places:
                body = self.body(place)
                if body is None:
                    leaves.add(place)
                    continue
                inner = self._key(*body)
                if inner in self.found:
                    parts.append(self.found[inner])
                elif inner not in open_:  # one that is open reads itself: it adds nothing more
                    waiting = (inner, body)
                    break
            if waiting is not None:
                open_[waiting[0]] = waiting[1]
                continue
            del open_[key]
            if not leaves and len(parts) == 1:
                self.found[key] = parts[0]  # one formula read through: its frozenset, shared
            else:
                self.found[key] = frozenset(leaves).union(*parts)
        return self.found[top]

    def body(self, place):
        """The formula that a place of a value reads through, as (expression, member, scope), or
        None: a value that is no formula, or a member's own value of a formula that is none."""
        if place[0] != 'value':
            return None
        _, template_name, row, name = place
        if not template_name:
            value = self.root.get(name)
            if value is None or value.kind != p.FORMULA or not isinstance(value.init, Formula):
                return None
            return value.init.expr, None, check.Scope()
        template = self.rows.templates[template_name]
        value = template.part(name)
        if not isinstance(value, p.Value) or value.kind != p.FORMULA:
            return None
        own = template.members[row].value(name)
        body = value.init if own is None else own
        return (body.expr, (template_name, row), check.Scope(template)) if isinstance(body, Formula) else None

    def endpoint(self, place, side):
        """The live settings of the endpoint `side` of the store at a place: each formula of its
        request and of its capacity, as (expression, member, scope)."""
        _, template_name, row, name = place
        if template_name:
            template = self.rows.templates[template_name]
            value, at, scope = template.part(name), (template_name, row), check.Scope(template)
        else:
            value, at, scope = self.root.get(name), None, check.Scope()
        endpoint = getattr(value, side, None) if isinstance(value, p.Value) else None
        if endpoint is None:
            return []
        return [
            (setting.expr, at, scope)
            for setting in (endpoint.request, endpoint.capacity)
            if isinstance(setting, Formula)
        ]

    def _key(self, expression, at, scope):
        """An expression read at a member, by the member only when its reads depend on it."""
        held = (id(expression), id(scope.template), id(scope.solver))
        own = self.owned.get(held)
        if own is None:
            own = self.owned[held] = any(_own(source, scope, self.paths) for source in _sources(expression))
        return (*held, at if own else None)

    def _direct(self, key, expression, at, scope):
        """The places of the values that an expression reads at a member, without reading through."""
        found = self.direct.get(key)
        if found is None:
            found = self.direct[key] = [
                place
                for source in _sources(expression)
                for place in self.rows.walk(source, at, scope)
                if place[0] == 'value'
            ]
        return found


def _sources(expression):
    """The paths that an expression reads: each path, and the source of each reduction."""
    for _, read in expression.reads:
        source = read.source if isinstance(read, Reduce) else read
        if isinstance(source, Path):
            yield source


def _own(path, scope, paths):
    """Whether what a path names depends on the member that reads it: it starts at `this`, or a
    collection, a key or an input of the solver on its way does (what a bare name declares is the
    checker's, `check.Paths.bare`)."""
    start = path.start
    if isinstance(start, This):
        return True
    if isinstance(start, Local):
        bound = paths.bare(start.name, scope)
        if bound is None or bound.kind != 'input':
            return False
        return _own(bound.part.source, check.Scope(scope.template), paths)
    if isinstance(start, (Where, By, Lookup)):
        return _own(start.source, scope, paths)
    if isinstance(start, Literal):
        return any(_own(item, scope, paths) for item in start.items)
    return False


class _Rows:
    """The places that a path names at one member: members as ('member', template, row), stored
    values as ('value', template, row, name) (the root's at row 0 of ''), flows as ('flow', template,
    row, name, flow), and their rates as ('rate', template, row, name). A `where`, a `by` and a
    lookup stand for every member of their source, or, in an `exact` walk, for none: an exact walk
    names only places that the run names too. What the start and each step of a path name is the
    checker's (`check.resolved`): the walk follows it on each member, through the member's links and
    the members of its collections."""

    def __init__(self, program, paths, exact=False):
        self.program, self.paths, self.exact = program, paths, exact
        self.templates = {template.name: template for template in program.templates}

    def join(self, flow, name, at, scope, find, parent):
        """Join a flow of a member with the stores at its ends."""
        node = find(('flow', *at, name))
        for connection in flow.legs if flow.kind == p.LEGS else (flow,):
            for end in (connection.source, connection.sink):
                if isinstance(end, Path):
                    for place in self.walk(end, at, scope):
                        if place[0] == 'value':
                            parent[find(place)] = node

    def walk(self, path, at, scope):
        """The places that a path of a scope names at the member `at` ((template, row), or None)."""
        chain = self.paths.of(path, scope).chain
        current = self.start(path.start, chain[0], at, scope)
        for name, found in zip(path.steps, chain[1:], strict=True):
            current = [each for place in current for each in self.step(place, name, found)]
        return current

    def start(self, start, found, at, scope):
        """The places of the start of a path, which names `found` (`check.Found`)."""
        if isinstance(start, This):
            return [('member', *at)] if at is not None else []
        if isinstance(start, Root):
            return [('root',)]
        if isinstance(start, Named):
            try:
                template, row = self.program.member(start.id)
            except KeyError:
                return []
            return [('member', template.name, row)]
        if isinstance(start, Instances):
            if found is None:
                return []
            return [('member', found.part.name, row) for row in range(len(found.part.members))]
        if isinstance(start, Literal):
            return [place for item in start.items for place in self.walk(item, at, scope)]
        if isinstance(start, (Where, By, Lookup)):
            return [] if self.exact else self.walk(start.source, at, scope)
        if isinstance(start, Local):
            bound = self.paths.bare(start.name, scope)
            if bound is not None and bound.kind == 'input':
                return self.walk(bound.part.source, at, check.Scope(scope.template))
        # An unknown of a solver, or a parameter or a local of an occurrence: no place of a member.
        return []

    def step(self, place, name, found):
        """The places that one step names from a place: what the step names (`found`, the checker's
        `check.Found`, None for nothing) on the place's member."""
        if found is None:
            return []
        kind = place[0]
        if kind == 'root':
            value = found.part
            if value.kind == p.COLLECTION:
                return self.walk(value.init, None, check.Scope()) if isinstance(value.init, Path) else []
            return [('value', '', 0, name)]
        if kind == 'member':
            _, template_name, row = place
            if found.kind == 'value':
                part, template = found.part, self.templates[template_name]
                member = template.members[row]
                if part.kind == p.LINK:
                    target = member.link(name)
                    return [] if target is None else [('member', part.type.template, target)]
                if part.kind == p.COLLECTION:
                    init = member.value(name) or part.init
                    if not isinstance(init, Path):
                        return []
                    return self.walk(init, (template_name, row), check.Scope(template))
                return [('value', template_name, row, name)]
            if found.kind == 'flow':
                return [('flow', template_name, row, name, found.part)]
            if found.kind == 'event':
                return [('event', template_name, row, found.part)]
            return []
        if kind == 'flow':
            if found.kind == 'property' and name in check.RATES:
                return [('rate', *place[1:4])]
            if found.kind in ('leg', 'flow'):  # a leg of a route, or of a flow with legs
                return [('leg', *place[1:4])]
            return []
        if kind == 'leg':
            return [('rate', *place[1:])] if found.kind == 'property' and name == 'actual_rate' else []
        if kind == 'event':
            return [('occurrences', *place[1:])] if found.kind == 'occurrence' else []
        if kind == 'occurrences':
            _, template_name, row, event = place
            if found.kind == 'flow':
                return [('flow', template_name, row, f'{event.name}.{name}', found.part)]
            if found.kind == 'value':
                return [('value', template_name, row, f'{event.name}.{name}')]
        return []


def _sign(node):
    """The sign of a number written in place (`-2`, `q(-2, 'W')`, `1/2`) by the sign of the core
    (`core/signs.py`), or 0 for any other node."""
    return signs.of(node, _written) or 0


def _written(node):
    """What the sign of a number written in place knows of a node (`signs.of`): the sign of a number,
    the parts of a negation, a quotient and a quantity, and nothing of any other node."""
    if isinstance(node, nodes.Const):
        number = isinstance(node.value, (int, float)) and not isinstance(node.value, bool)
        return signs.of_number(node.value) if number else None
    return PARTS if ops.operation_of(node) in ('neg', 'div', 'q') else None
