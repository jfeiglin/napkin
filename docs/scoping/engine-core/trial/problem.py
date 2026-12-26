"""The problem of a declared solver, as numbers that follow from slots.

`Statement` reads what a solver declares: its relations, its objectives and the domains of its results. It follows
each formula and each read of a collection that reads an unknown, down to the unknowns. Each largest part that reads
no unknown is a number of a slot: of the value that it names, or of a hidden slot with the part as its definition. So
the switches of such a part are held and guarded as those of any other formula.

What is left is affine in the unknowns, with coefficients that are sums of products of slots (a **poly**). `Layout`
puts it together with the rows and the claims of the flows, for one **pattern**: which stocks are on a bound, which
requests and capacities are above zero, and the answer of each test. In one pattern every number of the problem is a
poly, so `Layout.at` finds all of them at once from the slots, and `Point.problem` states them to the solve library
(`napkin/engine/solve/`) in the order of the present engine.
"""

from __future__ import annotations

import numpy as np
import scipy.sparse as sp

from napkin.core import expr as X
from napkin.core.comparisons import collapsed_interval
from napkin.core.evaluation import value as folded
from napkin.engine.failures import SimulationError
from napkin.engine.numerics import SUM_ROUNDOFF
from napkin.engine.solve import FLOW, INTERNAL, OTHER, Problem
from napkin.engine.solve.scaled import row_max
from napkin.engine.timeline import network as engine

from . import NotCovered
from .allocate import LEGS, ROUTE
from .cells import HUGE, Fold, Formula, Linked
from .emit import FAULTS, MISSING, NoValue
from .jets import INF

LEAST = 1e-12  # the part of the size of its terms by which a margin may be below zero
RAISED = 1e-6  # the least part of its row that the solve library is sure to see: ten times the tolerance of its rows
ONE = ()  # the product of no slot
REST = None  # the column of the part of an affine form that has no unknown


# ---- numbers and affine forms over slots -------------------------------------------------------------------------


def number(v):
    """The poly of a number."""
    return {ONE: float(v)}


def of_slot(i):
    """The poly of a slot."""
    return {(i,): 1.0}


def poly_sum(a, b, sign=1.0):
    found = dict(a)
    for k, v in b.items():
        found[k] = found.get(k, 0.0) + sign * v
    return found


def poly_product(a, b):
    found = {}
    for p, v in a.items():
        for q, w in b.items():
            k = tuple(sorted(p + q))
            found[k] = found.get(k, 0.0) + v * w
    return found


def plus(a, b, sign=1.0):
    """The affine form `a + sign * b`; a form is {column: its poly}, with the rest under `REST`."""
    found = dict(a)
    for column, poly in b.items():
        found[column] = poly_sum(found.get(column, {}), poly, sign)
    return found


def times(a, poly):
    return {column: poly_product(p, poly) for column, p in a.items()}


def known(a):
    """Whether a form has no unknown."""
    return all(column is REST for column in a)


def done(generator):
    """The value of a computation that asks for others by `yield`, with no recursion."""
    stack, value = [generator], None
    while stack:
        try:
            asked = stack[-1].send(value)
        except StopIteration as stop:
            stack.pop()
            value = stop.value
            continue
        stack.append(asked)
        value = None
    return value


# ---- what a solver declares --------------------------------------------------------------------------------------


class Statement(Linked):
    """A declared solver of the program over the slots of a run. `flows` are the slots of the flows that it names,
    `results` the slots of its other results and `domains` for each of them the numbers of its range, its reference
    and its scale."""

    def __init__(self, cells, declared):
        cells.enter(self)
        self.cells, self.declared, plan = cells, declared, cells.plan
        self.where = f'the solver {declared.id}'
        self.flows = [cells.slot[plan.flows[n].primary] for n in declared.flows]
        self.results = [cells.slot[n] for n in declared.values]
        self.unknown = {*self.flows, *self.results}
        self.numbers = {}  # {(the id of a part, its frame): (its poly or its bool, the part)}
        self.initial, self.domains = (
            [],
            [],
        )  # (a slot, the initializer that gives it once) of each stored number
        self.scan()
        self.domains = [self.domain(n) for n in declared.values]

    def domain(self, name):
        """(the lower bound, the upper bound, the reference, the scale) of a result, each a poly or None. The
        reference of a stored number is its initializer, evaluated once (`refer`): its slot keeps it."""
        value, cells = self.cells.plan.values[name], self.cells
        parts = [None if x is None else self.of(x, None, 0) for x in (value.lower, value.upper, value.scale)]
        own = len(value.key.steps) == 2 and f'{value.key.owner}.{value.key.steps[0]}' == self.declared.id
        if value.node is None:
            reference = number(0.0)
        elif own or not X.names(value.node):
            reference = self.of(value.node, None, 0)
        else:
            reference = of_slot(cells.add(None, MISSING))
            self.initial.append((next(iter(reference))[0], value.node))
        return parts[0], parts[1], reference, parts[2]

    def refer(self):
        """Evaluate the references that hold from the first solve on."""
        for i, node in self.initial:
            if self.cells.V[i] is MISSING:
                try:
                    self.cells.V[i] = float(self.cells.formula(node, None).value(self.cells.V, 0))
                except FAULTS as error:
                    raise NoValue(str(error)) from None

    # ---- what reads an unknown

    def symbolic(self, i):
        """Whether slot i reads an unknown, through any number of definitions."""
        found, cell = self.scanned, self.cells.cell
        waiting = [i]
        while waiting:
            j = waiting[-1]
            if j in found:
                waiting.pop()
            elif j in self.unknown or j not in cell:
                found[j] = j in self.unknown
            else:
                more = [r for r in cell[j][2] if r not in found]
                if not more:
                    found[j] = any(found[r] for r in cell[j][2])
                elif len(waiting) > 5 * len(self.cells.V) + 100:
                    raise SimulationError(
                        f'{self.cells.names[j]}: a formula that reads itself', kind='reads_itself'
                    )
                waiting += more
        return found[i]

    def slot(self, name, at, b):
        """The slot of a name of a definition whose names are at the places `at`, in the frame b."""
        if at is None:
            return self.cells.slot_of(name, None, 0)
        inside, i = at[name]
        return b + i if inside else i

    def reads_unknown(self, node, at, b):
        return any(self.symbolic(self.slot(n, at, b)) for n in X.names(node))

    # ---- the parts that read no unknown

    def of(self, node, at, b):
        """The poly of a part that reads no unknown; for a yes/no that is written out, a bool."""
        if isinstance(node, X.Ref):
            return of_slot(self.slot(node.name, at, b))
        key = id(node), b
        if key not in self.numbers:
            if X.names(node):
                found = of_slot(self.hidden(node, b))
            else:
                v = folded(node, {}, self.cells.units)
                found = v if isinstance(v, bool) else number(v)
            self.numbers[key] = found, node
        return self.numbers[key][0]

    def inverse(self, node, at, b):
        """The poly of one over a part that reads no unknown."""
        return self.of(X.binary('div', X.const(1.0), node), at, b)

    def hidden(self, node, b):
        """A slot of its own for a part of a definition."""
        cells = self.cells
        if cells.run.telling:
            raise NotCovered('a definition of a solver that a run changes')
        i = cells.add(None, MISSING)
        cells.define(i, cells.formula(node, cells.run.framed[b].kind if b else None), b)
        return i

    # ---- every slot that the problem can read

    def scan(self):
        """Find the slots that the problem can read, on every branch and of every member: `reads` hold a number or a
        yes/no, and `folds` gives the members of each read of a collection that the problem reads one by one."""
        self.scanned, self.reads, self.folds = {}, {}, {}
        seen, declared = set(), self.declared
        waiting = [(node, None, 0) for _, node in declared.constraints]
        waiting += [(node, None, 0) for _, node, _ in declared.objectives]

        def take(poly):
            if poly.__class__ is dict:
                for product in poly:
                    self.reads.update(dict.fromkeys(product))

        def follow(i):
            if not self.symbolic(i):
                self.reads[i] = None
            elif i not in seen and i not in self.unknown:
                seen.add(i)
                definition, frame, _ = self.cells.cell[i]
                if definition.__class__ is Formula:
                    waiting.append((definition.node, definition.at, frame))
                elif definition.__class__ is Fold:
                    self.members(i, definition, frame, follow)
                else:
                    raise NotCovered('what a distribution says of an unknown of a solver')

        while waiting:
            node, at, b = waiting.pop()
            if not self.reads_unknown(node, at, b):
                take(self.of(node, at, b))
            elif isinstance(node, X.Ref):
                follow(self.slot(node.name, at, b))
            elif (
                isinstance(node, X.Binary) and node.op == 'div' and not self.reads_unknown(node.right, at, b)
            ):
                take(self.inverse(node.right, at, b))
                waiting.append((node.left, at, b))
            else:
                waiting += [(child, at, b) for child in node.children]
        for domain in self.domains:
            for poly in domain:
                take(poly)
        return self.reads

    def same(self):
        """Whether each collection has the members that `scan` found."""
        return all(tuple(self.cells.cell[i][0].group.members) == there for i, there in self.folds.items())

    def members(self, i, fold, b, follow):
        """The slots of the members of a read of a collection that reads an unknown."""
        members = fold.group.members
        self.folds[i] = tuple(members)
        controls = [] if fold.rule.asked is None else list(fold.rule.asked.reads(b))
        for member in members.values():
            controls += [r for r in member.reads if r != member.slot]
        if any(self.symbolic(r) for r in controls):
            raise NotCovered('a filter or a key that reads an unknown of a solver')
        self.reads.update(dict.fromkeys(controls))
        for member in members.values():
            if member.slot is not None:
                follow(member.slot)


class Walk:
    """The relations and the objectives of a statement for one answer of each test. `tests` gives the answers by the
    slots of the tests, and `kept` the members that count of each read of a collection; what they do not give is read
    from the slots. A positive part `max(0, e)` is a column below zero, `-1 - k` for the k-th of `parts`."""

    def __init__(self, statement, tests=(), kept=()):
        self.statement, self.cells = statement, statement.cells
        self.given = dict(tests), dict(kept)
        self.tests, self.kept, self.parts, self.named, self.found = {}, {}, [], {}, {}
        self.rows, self.objectives = [], []
        declared = statement.declared
        for origin, node in declared.constraints:
            seen = {}
            for form, op, label in self.stated(done(self.value(node, None, 0))):
                seen[label] = seen.get(label, -1) + 1  # a row keeps its key while others come and go
                self.rows.append((('relation', origin, *label, seen[label]), form, op))
        for sense, node, origin in declared.objectives:
            form = done(self.value(node, None, 0))
            if not known(form):
                form.pop(REST, None)
                self.objectives.append((origin, form if sense == 'minimize' else times(form, number(-1.0))))

    def holds(self, V):
        """Whether each test has now the answer that the walk took."""
        cells = self.cells
        return all(V[i] is v for i, v in self.tests.items()) and all(
            chosen(cells.cell[i][0], V) == v for i, v in self.kept.items()
        )

    def truth(self, found):
        """The yes/no of a part that reads no unknown."""
        if found.__class__ is bool:
            return found
        ((i,),) = found
        if i not in self.tests:
            v = self.given[0][i] if i in self.given[0] else self.cells.V[i]
            if v is MISSING:
                raise NoValue('a test that has no value')
            self.tests[i] = bool(v)
        return self.tests[i]

    def relations(self, found):
        """The relations of the value of a constraint: a yes holds, and a no can never hold."""
        if found.__class__ is list:
            return found
        return [] if self.truth(found) else [({REST: number(1.0)}, '<=', ())]

    def stated(self, part):
        """The relations of the value of a part (`value`)."""
        return self.relations(part[REST] if part.__class__ is dict else part)

    # ---- the value of a part: a form, a list of relations, or the poly or bool of a part that reads no unknown

    def value(self, node, at, b):
        """A computation (`done`) of the value of a part."""
        read = self.statement
        if not read.reads_unknown(node, at, b):
            found = read.of(node, at, b)
            return found if found.__class__ is bool else {REST: found}
        if isinstance(node, X.Ref):
            return (yield self.of(read.slot(node.name, at, b)))
        if isinstance(node, X.IfElse):
            test = yield self.value(node.test, at, b)
            if test.__class__ is list or (test.__class__ is dict and not known(test)):
                raise NotCovered('a relation under a condition of a solver')
            holds = self.truth(test if test.__class__ is bool else test[REST])
            return (yield self.value(node.body if holds else node.orelse, at, b))
        if isinstance(node, X.Binary) and node.op == 'div':
            if read.reads_unknown(node.right, at, b):
                raise NotCovered('a division by an unknown of a solver')
            return times((yield self.value(node.left, at, b)), read.inverse(node.right, at, b))
        parts = []
        for child in node.children:
            parts.append((yield self.value(child, at, b)))
        if isinstance(node, X.Compare):
            return self.chain(node.ops, parts)
        if isinstance(node, X.BoolOp) or (isinstance(node, X.Call) and node.function == 'all'):
            if getattr(node, 'op', 'and') == 'or':
                raise NotCovered('a relation of a solver under or')
            return self.both(parts)
        name = node.op if isinstance(node, (X.Unary, X.Binary)) else node.function
        if name == 'within':
            return self.chain(('le', 'le'), [parts[1], parts[0], parts[2]])
        if name == 'max':
            text = X.text(node) if not b else (X.text(node), b)
            return self.greatest(parts, [('max', text, k) for k in range(1, len(parts))])
        if name in ('neg', 'pos'):
            return times(parts[0], number(-1.0)) if name == 'neg' else parts[0]
        if name in ('add', 'sub'):
            return plus(parts[0], parts[1], 1.0 if name == 'add' else -1.0)
        if name == 'sum':
            return self.total(parts)
        if name == 'mul':
            one, other = parts if known(parts[1]) else reversed(parts)
            if not known(other):
                raise NotCovered('a product of two unknowns of a solver')
            return times(one, other[REST])
        raise NotCovered(f'{name} of an unknown of a solver')

    def of(self, i):
        """A computation of the value of a slot."""
        if i in self.found:
            return self.found[i]
        read = self.statement
        if i in read.unknown:
            found = {i: number(1.0)}
        elif not read.symbolic(i):
            found = {REST: of_slot(i)}
        else:
            definition, b, _ = self.cells.cell[i]
            if definition.__class__ is Formula:
                found = yield self.value(definition.node, definition.at, b)
                if found.__class__ is list:
                    found = [(form, op, (self.cells.names[i], *label)) for form, op, label in found]
            else:
                found = yield self.fold(i, definition)
        self.found[i] = found
        return found

    def fold(self, i, fold):
        """A computation of what a read of a collection gives of its members."""
        if i not in self.kept:
            self.kept[i] = self.given[1][i] if i in self.given[1] else chosen(fold, self.cells.V)
        op, names = fold.rule.op, self.cells.names
        kept, past = self.kept[i]
        slots, parts = [fold.group.members[k].slot for k in kept], []
        for slot in slots:
            parts.append((yield self.of(slot)))
        parts += [v if v.__class__ is bool else {REST: number(v)} for v in past]
        if op in ('at', 'latest'):
            return parts[0]
        if op == 'sum':
            return self.total(parts)
        if op == 'max' and parts:
            return self.greatest(
                parts,
                [
                    ('max', names[i], key)
                    for key in ([names[slot] for slot in slots] + ['past'])[1 : len(parts)]
                ],
            )
        if op == 'all':
            found = []
            for key, part in zip([names[slot] for slot in slots] + ['past'], parts):
                found += [(form, o, label or (key,)) for form, o, label in self.stated(part)]
            return found
        raise NotCovered(f'{op} of an unknown of a solver')

    def total(self, parts):
        """The sum of forms."""
        found = {}
        for form in parts:
            for column, poly in form.items():
                mine = found.setdefault(column, {})
                for product, v in poly.items():
                    mine[product] = mine.get(product, 0.0) + v
        return found

    def both(self, parts):
        """The relations of `and`, or of `all`."""
        found = []
        for part in parts:
            if part.__class__ is dict and not known(part):
                raise NotCovered('an unknown of a solver where a relation is expected')
            found += self.stated(part)
        return found

    def chain(self, ops, values):
        """The relations of a chain of comparisons."""
        found = []
        for op, a, b in zip(ops, values, values[1:]):
            if op in ('lt', 'gt', 'ne'):
                raise NotCovered('a strict relation of a solver')
            if known(a) and known(b):
                raise NotCovered('a comparison of two numbers in a chain of a solver')
            found.append(
                (plus(b, a, -1.0) if op == 'ge' else plus(a, b, -1.0), '==' if op == 'eq' else '<=', ())
            )
        return found

    def greatest(self, parts, keys):
        """The greatest of some forms: each next one as the greatest before it and the positive part of the gap."""
        never = [known(form) and form[REST].get(ONE, 0.0) <= -HUGE and len(form[REST]) == 1 for form in parts]
        if any(never) and not all(never):  # the value of a member that a test leaves out
            keys = [key for key, out in zip([('max', 'first', parts and keys[0]), *keys], never) if not out][
                1:
            ]
            parts = [form for form, out in zip(parts, never) if not out]
        best = parts[0]
        for key, form in zip(keys, parts[1:]):
            best = plus(best, {self.positive(key, plus(form, best, -1.0)): number(1.0)})
        return best

    def positive(self, key, form):
        """The column of `max(0, form)`: one for each key."""
        if key not in self.named:
            self.parts.append((key, form))
            self.named[key] = -len(self.parts)
        return self.named[key]


def chosen(fold, V):
    """The numbers of the members that count in a read of a collection, and the part of those that no longer change."""
    group = fold.group
    try:
        if fold.rule.op in ('at', 'latest'):
            group.renew()  # the index of these holds keys, which read no unknown
        if fold.rule.op == 'at':
            return (fold.selected(V)[0],), ()
        if fold.rule.op == 'latest':
            best = group.newest(V)
            return ((best[0],) if best else ()), ()
        return tuple(k for k, _ in group.kept(V)), ()
    except FAULTS as error:
        raise NoValue(str(error)) from None


# ---- the problem in one pattern ----------------------------------------------------------------------------------


class Layout:
    """The problem of a set in one pattern (see the module). `made` is the set (`decide.DecidedSet`), and `pattern`
    is `(H, asks, opens, wants, rooms, tests, kept)`: the bounds of its stocks; of each connection whether it asks
    something and whether its capacity is above zero; the same of each endpoint that has a request or a capacity;
    and the answers of the tests (`Walk`)."""

    def __init__(self, made, pattern, walk=None):
        self.made, self.pattern = made, pattern
        H, asks, opens, wants, rooms, tests, kept = pattern
        self.walk = walk or Walk(made.statement, tests, kept)
        self.keys, self.kinds, self.columns = [], [], {}
        self.bounds, self.targets, self.scales = [], [], []  # polys of each column
        self.rows, self.claims, self.parts = (
            [],
            [],
            [],
        )  # (key, form, op or 'leg'), (form, request, tier), forms
        self.leg_rates = {}
        self.index, self.coefs, self.products, self.size = [], [], [], 0
        self.network(H, asks, opens, wants, rooms)
        self.finish()

    # ---- the steps of the present engine (`former.Former`), in its order

    def network(self, H, asks, opens, wants, rooms):
        """The unknowns of the flows and of the results, the rows of the flows and of the relations, and the
        claims."""
        made, net = self.made, self.made.sharing.engine_network()
        flags = np.zeros((2, len(net.stores)), dtype=bool)
        for s, h in zip(made.stocks, H):
            flags[0, s], flags[1, s] = bool(h & 1), bool(h & 2)
        room = np.ones((2, len(net.stores)))
        for ((side, s), _, _), there in zip(made.limits, rooms):
            room[side, s] = float(there)
        asked, opened = np.array(asks, dtype=float), np.array(opens, dtype=float)
        carries = engine.carrying(net, asked, opened, room)
        opened = engine.physical_capacities(net, opened, slice(None), *flags) if len(asks) else opened
        named = np.array([k not in made.undecided for k in range(len(made.kinds))], dtype=bool)
        layer = engine.solver_layers(net, named, flags[0], carries)
        claims, zero = [], number(0.0)
        for k, js in enumerate(made.groups):
            key, slot = ('flow', made.names[k]), made.outputs[k]
            if k in made.undecided:
                value = of_slot(made.undecided[k])
                self.unknown(key, slot, value, value, FLOW, value)
                continue
            if made.kinds[k] == LEGS:
                asked = number(1.0 if any(asks[j] for j in js) else 0.0)
                self.unknown(key, slot, zero, asked, FLOW, asked)
                for j in js:
                    if made.capacities[j] is not None and asks[j]:
                        rate = {
                            slot: self.request(j),
                            REST: poly_product(self.capacity(j, opened), number(-1.0)),
                        }
                        self.rows.append((('leg', made.conns[j]), rate, '<='))
                if asked[ONE]:
                    claims.append(({slot: number(1.0)}, number(1.0), layer[k]))
                continue
            top, wanted = self.capacity(js[0], opened), self.request(js[0]) if asks[js[0]] else zero
            if made.kinds[k] == ROUTE:
                if asks[js[1]]:
                    wanted = poly_sum(wanted, self.request(js[1]), -1.0)
                self.unknown(key, slot, poly_product(top, number(-1.0)), top, FLOW, wanted)
                if asks[js[0]] or asks[js[1]]:
                    way = number(1.0 if asks[js[0]] else -1.0)
                    claims.append(({slot: way}, poly_product(wanted, way), layer[k]))
                continue
            self.unknown(key, slot, zero, top, FLOW, wanted)
            if asks[js[0]]:
                claims.append(({slot: number(1.0)}, wanted, layer[k]))
        for name, slot, (low, high, reference, scale) in zip(
            made.statement.declared.values, made.statement.results, made.statement.domains
        ):
            ends = number(-INF) if low is None else low, number(INF) if high is None else high
            self.unknown(('value', name), slot, *ends, OTHER, reference, scale)
        ranked = self.endpoints(net, claims, carries, named, layer, wants)
        for s, h in zip(made.stocks, H):
            if h:
                net_rate = {}
                for side, sign in ((1, 1.0), (0, -1.0)):
                    for j in made.sharing.at.get((side, s), ()):
                        net_rate = plus(net_rate, self.rate(j, signed=True), sign)
                name = made.sharing.stocks[s]
                if h == 3:
                    self.rows.append((('store', name, 'held'), net_rate, '=='))
                elif h == 1:
                    self.rows.append((('store', name, 'lower'), times(net_rate, number(-1.0)), '<='))
                else:
                    self.rows.append((('store', name, 'upper'), net_rate, '<='))
        self.rows += self.walk.rows
        places = {n: k for k, n in enumerate(sorted({int(n) for _, _, n in claims}))}
        self.claims = [(form, wanted, places[int(n)]) for form, wanted, n in claims]
        self.claims += [(form, wanted, len(places) + k) for k, (form, wanted) in enumerate(ranked)]

    def endpoints(self, net, claims, carries, named, layer, wants):
        """The rows and the claims of the endpoints; the claims of their preferred classes, in their order."""
        made, preferred, ranked = self.made, [], None
        ends = {}
        for end, i, _ in made.wants:
            ends.setdefault(end, [None, None])[0] = i
        for end, i, _ in made.limits:
            ends.setdefault(end, [None, None])[1] = i
        asked = {end: a for (end, _, _), a in zip(made.wants, wants)}
        for (side, s), (want, limit) in sorted(ends.items()):
            here, name = made.sharing.at[side, s], made.sharing.stocks[s]
            if limit is not None:
                total = self.walk.total([self.rate(j) for j in here])
                total = plus(total, {REST: of_slot(limit)}, -1.0)
                self.rows.append((('end', name, engine.SIDES[side]), total, '<='))
            if want is None or not asked[side, s]:
                continue
            serving = {j: int(layer[net.of[j]]) for j in here if carries[j] and named[net.of[j]]}
            for n in sorted(set(serving.values())):
                form = self.walk.total([self.rate(j) for j in here if serving.get(j, 0) <= n])
                claims.append((form, of_slot(want), n))
            ranked = net.ranking(carries) if ranked is None else ranked
            carried = []
            for members in ranked.get((side, s), ())[:-1]:
                carried += [self.rate(j) for j in members]
                place = min((j, side) for (side, e), js in made.sharing.at.items() if e == s for j in js)
                preferred.append(((place, side), self.walk.total(carried), of_slot(want)))
        return [(form, want) for _, form, want in sorted(preferred, key=lambda row: row[0])]

    def unknown(self, key, slot, low, high, kind, target, scale=None):
        self.columns[slot] = len(self.keys)
        self.keys.append(key)
        self.kinds.append(kind)
        self.bounds.append((low, high))
        self.targets.append(target)
        self.scales.append(number(1.0) if kind == FLOW else scale)

    def request(self, j):
        """What a connection asks in its direction."""
        poly = of_slot(self.made.requests[j])
        return poly_product(poly, number(-1.0)) if self.made.backward[j] else poly

    def capacity(self, j, opened):
        i = self.made.capacities[j]
        return number(0.0) if not opened[j] else number(INF) if i is None else of_slot(i)

    def rate(self, j, signed=False):
        """The rate of a connection as a form: of a route the positive part of its rate in the direction of the leg,
        or with `signed` its rate, on its forward leg."""
        made = self.made
        k = made.sharing.owner[j]
        slot, kind = made.outputs[k], made.kinds[k]
        if kind == LEGS:
            return {slot: self.request(j)} if self.pattern[1][j] else {}
        if kind != ROUTE:
            return {slot: number(1.0)}
        if signed:
            return {} if made.backward[j] else {slot: number(1.0)}
        if j not in self.leg_rates:
            form = {slot: number(-1.0 if made.backward[j] else 1.0)}
            self.leg_rates[j] = self.walk.positive(('leg rate', made.conns[j]), form)
        return {self.leg_rates[j]: number(1.0)}

    # ---- the numbers of the problem

    def number(self, poly):
        """The place of a poly among the numbers of the problem."""
        for product, v in poly.items():
            self.index.append(self.size)
            self.coefs.append(v)
            self.products.append(product)
        self.size += 1
        return self.size - 1

    def finish(self):
        """The columns, the rows and the claims as arrays of places among the numbers. The positive parts come after
        the other columns, a part that reads others after them, and their rows come first."""
        n, parts = len(self.keys), self.walk.parts
        depth = {}
        for k, (_, form) in enumerate(parts):
            depth[-1 - k] = 1 + max((depth[c] for c in form if c is not REST and c < 0), default=0)
        order = sorted(depth, key=lambda c: (depth[c], -c))
        self.columns.update((c, n + k) for k, c in enumerate(order))
        self.levels = np.flatnonzero(np.diff([0, *(depth[c] for c in order), len(order) + 1])).tolist()
        self.n, self.first, self.m = n + len(order), len(order), len(order) + len(self.rows)
        entries, low, high = [], [], []
        minus, self.infinite = number(-1.0), number(INF)
        for r, c in enumerate(order):
            entries.append((r, n + r, number(1.0)))
            form = parts[-1 - c][1]
            entries += [
                (r, self.columns[x], poly_product(p, minus)) for x, p in form.items() if x is not REST
            ]
            low.append(form.get(REST, number(0.0)))
            high.append(self.infinite)
        for r, (_, form, op) in enumerate(self.rows, len(order)):
            entries += [(r, self.columns[x], p) for x, p in form.items() if x is not REST]
            edge = poly_product(form.get(REST, number(0.0)), minus)
            low.append(edge if op == '==' else number(-INF))
            high.append(edge)
        # The columns and the rows whose two sides are one number in every state, by their items (`decide.Active`).
        self.equal = [('l', j) for j, (a, b) in enumerate(self.bounds) if a == b]
        self.equal += [('L', r) for r, (a, b) in enumerate(zip(low, high)) if a == b]
        self.row_keys = [('positive part', parts[-1 - c][0]) for c in order]
        self.row_keys += [key for key, _, _ in self.rows]
        self.part_keys = [parts[-1 - c][0] for c in order]
        width = [None if s is None else self.number(s) for s in self.scales]
        self.scale_at = np.array([-1 if i is None else i for i in width], dtype=int)
        self.low_at = self.places([low for low, _ in self.bounds])
        self.high_at = self.places([high for _, high in self.bounds])
        self.target_at = self.places(self.targets)
        self.row_low_at, self.row_high_at = self.places(low), self.places(high)
        self.A = _Pattern(self, entries, (self.m, self.n))
        claims = [
            (r, self.columns[x], p)
            for r, (form, _, _) in enumerate(self.claims)
            for x, p in form.items()
            if x is not REST
        ]
        self.F = _Pattern(self, claims, (len(self.claims), self.n))
        self.request_at = self.places([wanted for _, wanted, _ in self.claims])
        self.tiers = [tier for _, _, tier in self.claims]
        costs = [
            (r, self.columns[x], p)
            for r, (_, form) in enumerate(self.walk.objectives)
            for x, p in form.items()
        ]
        self.C = _Pattern(self, costs, (len(self.walk.objectives), self.n))
        self.kind = np.array([*self.kinds, *[INTERNAL] * self.first], dtype=np.int8)
        self.sizes = np.zeros(self.n)  # that of the unit of each rate
        for slot, j in self.columns.items():
            if self.kind[j] == FLOW:
                self.sizes[j] = self.unit(slot)
        # The numbers as sums of products of slots.
        slots = {ONE: 0}
        for product in self.products:
            for i in product:
                slots.setdefault(i, len(slots))
        self.slots = [i for i in slots if i is not ONE]
        deep = max(map(len, self.products), default=0)
        self.factors = np.zeros((deep, len(self.products)), dtype=int)
        for k, product in enumerate(self.products):
            for d, i in enumerate(product):
                self.factors[d, k] = slots[i]
        # The numbers that multiply the unknowns, by the row of each, and which of them move.
        parts = self.A, self.F, self.C
        self.multiply = np.concatenate([part.at for part in parts])
        counts = np.concatenate([np.diff(part.indptr) for part in parts])
        self.lines = np.repeat(np.arange(len(counts)), counts)
        places = set(self.multiply.tolist())
        by = {i: None for product, k in zip(self.products, self.index) if k in places for i in product}
        move = {k for product, k in zip(self.products, self.index) if product}
        self.movers = np.array([n for n, k in enumerate(self.multiply.tolist()) if k in move], dtype=int)
        self.by = list(by)  # the slots that the numbers follow that multiply the unknowns
        # The numbers that keep the problem convex: those of a positive part in a relation or in an objective.
        inner = [self.C.at[self.kind[self.C.indices] == INTERNAL]]
        inner.append(self.A.at[self.A.indptr[self.first] :])
        inner[1] = inner[1][self.kind[self.A.indices[self.A.indptr[self.first] :]] == INTERNAL]
        self.convex = np.concatenate(inner)
        self.coefs, self.index = np.array(self.coefs), np.array(self.index, dtype=int)
        self.out = [self.columns[i] for i in self.made.outputs]
        self.ways = self.signs()
        there = np.array(
            [1.0, *map(self.unit, self.slots)]
        )  # each number where each slot is the unit of its own
        self.units = np.bincount(self.index, np.abs(self.coefs) * there[self.factors].prod(axis=0), self.size)

    def unit(self, slot):
        """The size of the unit of a slot."""
        return self.made.cells.least(slot) / self.made.cells.tools.factor

    def signs(self):
        """The slots whose sign the pattern takes, the sign of each, 1 or -1, and the size of its unit."""
        made, (_, asks, opens, wants, rooms, _, _) = self.made, self.pattern
        found = {}
        for i, back, asked in zip(made.requests, made.backward, asks):
            found[i, back != asked] = None
        for i, there in zip(made.capacities, opens):
            if i is not None:
                found[i, there] = None
        for ends, answers in ((made.wants, wants), (made.limits, rooms)):
            found.update(((i, there), None) for (_, i, _), there in zip(ends, answers))
        units = np.array([self.unit(i) for i, _ in found])
        return [i for i, _ in found], np.array([1.0 if way else -1.0 for _, way in found]), units

    def edges_of(self, items):
        """The places of the bounds of some items (`decide.Active`) in `Point.edges`."""
        n, m = self.n, self.m
        base = {'l': 0, 'u': n, 'L': 2 * n, 'U': 2 * n + m, 's': 2 * n + 2 * m}
        zero = 2 * n + 2 * m + len(self.claims)
        return np.array([base[item[0]] + item[1] if item[0] in base else zero for item in items], dtype=int)

    def places(self, polys):
        return np.array([self.number(p) for p in polys], dtype=int)

    def at(self, V, none=None):
        """The numbers of the problem at a state of the slots. `none`: see `Point`."""
        there = np.empty(len(self.slots) + 1)
        there[0], there[1:] = 1.0, [V[i] for i in self.slots]
        found = self.coefs
        for row in self.factors:
            found = found * there[row]
        return Point(self, np.bincount(self.index, weights=found, minlength=self.size), found, none)


class _Pattern:
    """A sparse matrix whose entries are numbers of a layout: their places, and where each goes."""

    def __init__(self, layout, entries, shape):
        self.shape = shape
        entries = sorted(((r, c, layout.number(p)) for r, c, p in entries), key=lambda e: e[:2])
        self.at = np.array([i for _, _, i in entries], dtype=int)
        self.indptr = np.append(
            0, np.cumsum(np.bincount([r for r, _, _ in entries], minlength=shape[0]))
        ).astype(int)
        self.indices = np.array([c for _, c, _ in entries], dtype=int)
        self.last = self.size = None

    def of(self, numbers):
        """The matrix for the numbers of a layout; its `size`, the absolute values, stays with it."""
        data = numbers[self.at]
        if self.last is None or not np.array_equal(data, self.last.data):
            self.last = sp.csr_array((data, self.indices, self.indptr), shape=self.shape)
            self.size = abs(self.last)
        return self.last


def larger(M):
    """The coefficients of a matrix, each of its sign and, where it is any, at least `RAISED` of the largest of its
    row."""
    least = RAISED * np.repeat(row_max(M), np.diff(M.indptr))
    return np.where(np.abs(M.data) < least, np.sign(M.data) * least, M.data)


class Point:
    """The numbers of a problem at one state, as the arrays of `Layout` place them. A number that multiplies an unknown
    has a `share` of the largest of its row, and one that is only the roundoff of the others is `none`: it is zero.
    An answer that is kept keeps which are none (`decide.Active`)."""

    def __init__(self, layout, numbers, terms, none=None):
        self.layout, self.raw, self.terms = layout, numbers, terms
        self.gross = np.bincount(layout.index, weights=np.abs(terms), minlength=layout.size)
        self.share = numbers[layout.multiply]
        if len(self.share):
            most = np.zeros(layout.lines[-1] + 1)
            np.maximum.at(most, layout.lines, np.abs(self.share))
            self.share = self.share / np.where(most > 0, most, 1.0)[layout.lines]
        self.none = np.abs(self.share) <= SUM_ROUNDOFF if none is None else none
        self.numbers = numbers = numbers.copy()
        numbers[layout.multiply[self.none]] = 0.0
        # The weight of a positive part that is below zero by its rounding is zero.
        low = layout.convex[(numbers[layout.convex] < 0) & self.weightless(layout.convex)]
        numbers[low] = 0.0
        inner, zeros = np.zeros(layout.first), np.zeros(layout.first)
        self.lower = np.concatenate((numbers[layout.low_at], inner))
        self.upper = np.concatenate((numbers[layout.high_at], inner + INF))
        self.target = np.concatenate((numbers[layout.target_at], zeros))
        self.row_lower, self.row_upper = numbers[layout.row_low_at], numbers[layout.row_high_at]
        self.request = numbers[layout.request_at]
        scale = np.where(layout.scale_at < 0, np.nan, np.abs(numbers[layout.scale_at]))
        others = np.flatnonzero(layout.kind == OTHER)
        for j in others.tolist():
            low, high = self.lower[j], self.upper[j]
            if low > high:
                factor = layout.made.cells.tools.factor
                near = collapsed_interval(factor, 1.0 if np.isnan(scale[j]) else scale[j], low, high)
                if near is not None:
                    self.lower[j] = self.upper[j] = low = high = near[0]
            if np.isnan(scale[j]):
                scale[j] = high - low if 0 < high - low < INF else 1.0
        self.scale = np.concatenate((scale, np.ones(layout.first)))
        self.A, self.F = layout.A.of(numbers), layout.F.of(numbers)
        self.A_size, self.F_size = layout.A.size, layout.F.size
        self.whole = self.wide = self.edge = None
        self.edges = np.concatenate(  # the number on which an item of an answer rests (`Layout.edges_of`)
            [self.lower, self.upper, self.row_lower, self.row_upper, self.request, [0.0]]
        )

    def weightless(self, places):
        """Whether some numbers are zero but for the rounding of the terms that give them."""
        return np.abs(self.raw[places]) <= LEAST * np.maximum(self.gross, self.layout.units)[places]

    def keeping(self, none):
        """The same state with others that are none."""
        same = np.array_equal(none, self.none)
        return self if same else Point(self.layout, self.raw, self.terms, none)

    def rows(self, dense):
        """The rows of all bounds, rows and claims over the unknowns (`Layout.edges_of`), as an array or CSR."""
        if self.whole is None:
            unit = sp.eye_array(self.layout.n, format='csr')
            self.whole = sp.vstack([unit, self.A, self.F], format='csr')
        if not dense:
            return self.whole
        if self.wide is None:
            self.wide = self.whole.toarray()
        return self.wide

    def edge_sizes(self):
        """The size of the terms of each of the `edges`."""
        if self.edge is not None:
            return self.edge
        layout, size = self.layout, self.gross
        inner = np.zeros(layout.first)
        parts = layout.low_at, layout.high_at, layout.row_low_at, layout.row_high_at, layout.request_at
        low, high, *rest = (size[at] for at in parts)
        self.edge = np.concatenate([low, inner, high, inner, *rest, [0.0]])
        return self.edge

    def fixed(self):
        """The numbers that multiply the unknowns, as bytes: the ranks hold while these do."""
        layout, numbers = self.layout, self.numbers
        return b''.join(numbers[part.at].tobytes() for part in (layout.A, layout.F, layout.C))

    def raises(self):
        """Whether `problem` has a number that `raised` makes larger."""
        return bool(((np.abs(self.share) < RAISED) & ~self.none).any())

    def without(self):
        """The same state without the numbers that `raised` makes larger."""
        return self.keeping(self.none | (np.abs(self.share) < RAISED))

    def problem(self, raised=False):
        """The problem for the solve library; with `raised`, one in which no coefficient is too small for it."""
        layout, problem = self.layout, Problem()
        A, costs, first, n = self.A, layout.C.of(self.numbers), layout.first, layout.n - layout.first
        if raised:
            A, costs = (sp.csr_array((larger(M), M.indices, M.indptr), shape=M.shape) for M in (A, costs))
        convex = layout.kind == INTERNAL
        part = A[first:].tocoo()
        both = np.isfinite(self.row_lower[first:])
        wrong = convex[part.col] & ((part.data < 0) | (both[part.row] & (part.data != 0)))
        if wrong.any():
            row = layout.row_keys[first + int(part.row[wrong][0])]
            raise SimulationError(
                f'{row[1]}: a positive part on the large side of a relation, in {layout.made.statement.where} (not '
                'convex)',
                kind='solver_language',
            )
        problem.unknowns(
            layout.keys, self.lower[:n], self.upper[:n], layout.kind[:n], self.target[:n], self.scale[:n]
        )
        for a, b in zip(layout.levels, layout.levels[1:]):
            rows = sp.csr_array(-A[a:b, : n + a])
            problem.positive_parts(layout.part_keys[a:b], rows, self.row_lower[a:b])
        problem.rows(layout.row_keys[first:], A[first:], self.row_lower[first:], self.row_upper[first:])
        for k, (origin, _) in enumerate(layout.walk.objectives):
            cost = costs[[k]].toarray()[0]
            if (cost[convex] < 0).any():
                raise SimulationError(
                    f'{origin}: an objective that maximizes a positive part, in {layout.made.statement.where} (not '
                    'convex)',
                    kind='solver_language',
                )
            problem.minimize(cost)
        F = self.F
        for k, (wanted, tier) in enumerate(zip(self.request.tolist(), layout.tiers)):
            a, b = F.indptr[k], F.indptr[k + 1]
            problem.claim(dict(zip(F.indices[a:b].tolist(), F.data[a:b].tolist())), wanted, tier)
        return problem
