"""The statements of a program, bound once to the slots of the values that they name.

`Statements.body` gives, for the statements of the setup, of a trigger or of a stage, one function of a frame for
each. All names are bound at the link of the program or of a kind of occurrence, so a run finds no new name while it
executes. A function writes at once: a stage that fails ends the run, and a run that stops at a breakpoint is saved as
it was at the start of the stage (`state.py`), so nothing is ever undone.
"""

from __future__ import annotations

import dataclasses

from napkin.core import expr as X
from napkin.engine.failures import SimulationError
from napkin.program import parts as p
from napkin.program.refs import Distribution, Formula, Lookup

from . import NotCovered
from .cells import Collection
from .emit import FAULTS, MISSING
from .jets import INF
from .network import SIDE


@dataclasses.dataclass(frozen=True)
class Selection:
    """The read of a member that a target selects by a key: what `cells.Collection` takes of a collection."""

    source: tuple
    steps: tuple
    keep: object
    by: object
    key: object
    op: str = 'at'
    names: tuple = ()
    tests: tuple = ()
    keys: tuple = ()


class Statements:
    """Binds statements, for the frames of a kind of occurrence (`kind` None: of the program)."""

    def __init__(self, run):
        self.run, self.plan, self.cells, self.network = run, run.plan, run.cells, run.network

    # ---- values

    def value(self, node, kind):
        """The function that reads an expression over engine names in a frame, up to date."""
        cells, formula = self.cells, self.cells.formula(node, kind)

        def read(b):
            for i in formula.reads(b):
                cells.pull(i)
            try:
                v = formula.value(cells.V, b)
            except FAULTS as error:
                raise SimulationError(f'{self.run.owner}: no value: {error}', kind='evaluation') from None
            if v is MISSING:
                raise SimulationError(f'{self.run.owner}: a value that does not exist', kind='evaluation')
            return v

        return read

    def bound(self, expression, scope, origin, kind):
        return self.value(self.plan.bound(expression, scope, origin), kind)

    def target(self, path, scope, origin, kind):
        """The function that gives the slot that a target names in a frame."""
        start = path.start
        if isinstance(start, Lookup):
            source = self.plan.resolved(start.source, scope, origin)
            if source[0] == 'dynamic' and not source[2]:
                return self.selected(path, source, scope, origin, kind)
        point = self.plan.resolved(path, scope, origin)
        if point[0] != 'value':
            raise NotCovered(f'an assignment to {point[0]}')
        inside, i = self.cells.place(point[1], kind)
        return (lambda b: b + i) if inside else lambda b: i

    def selected(self, path, source, scope, origin, kind):
        """The target of an occurrence that a key selects among those of an event."""
        cells, key = self.cells, path.start.key
        timed = (
            isinstance(key.node, X.Ref)
            and key.read(key.node.name).__class__.__name__ == 'Time'
            and source[3] is None
            and source[4] is None
            and source[1][0] == 'occurrences'
        )
        node = None if timed else self.plan.bound(key, scope, origin)
        rule = Collection(cells, Selection(source[1], path.steps, source[3], source[4], node), kind)

        if kind is not None:
            kind.selections.append(rule)

        def find(b):
            fold = self.run.selection(rule, b)
            for r in fold.reads(b):
                cells.pull(r)
            try:
                member = fold.selected(cells.V)[1]
            except FAULTS as error:
                raise SimulationError(f'{self.run.owner}: {error}', kind='evaluation') from None
            one = self.run.framed.get(member.base)
            if one is not None and one.done:
                raise SimulationError(f'{one.id} is finished', kind='frozen')
            return member.slot

        return find

    # ---- statements

    def body(self, statements, scope, kind):
        """[(the origin of a statement, its function)]."""
        kinds = {p.Move: self.move, p.Start: self.start, p.If: self.branch, p.Switch: self.switch}
        found = []
        for q in statements:
            if isinstance(q, p.Assign):
                ranks = isinstance(q.value, (p.Priority, p.Proportional))
                do = (self.allocation if ranks else self.assign)(q, scope, kind)
            else:
                do = kinds[type(q)](q, scope, kind)
            found.append((q.origin, do))
        return found

    def allocation(self, q, scope, kind):
        """`endpoint.allocation = priority(...)` or `proportional()`."""
        network, cells = self.network, self.cells
        if isinstance(q.target.start, Lookup):  # the endpoint of an occurrence that a key selects
            side = SIDE[q.target.steps[-2]]
            at = self.target(dataclasses.replace(q.target, steps=q.target.steps[:-2]), scope, q.origin, kind)
            flows = []
            for x in getattr(q.value, 'items', ()):
                if isinstance(x.start, Lookup):
                    rate = dataclasses.replace(x, steps=(*x.steps, 'actual_rate'))
                    flows.append(self.target(rate, scope, q.origin, kind))
                else:
                    flows.append(self.plan.resolved(x, scope, q.origin)[1])

            def keyed(b):
                names = [cells.names[f(b)][: -len('.actual_rate')] if callable(f) else f for f in flows]
                network.rank(side, at(b), [('one', name) for name in names])

            return keyed
        _, store, end = self.plan.resolved(q.target, scope, q.origin)
        inside, e = cells.place(store, kind)
        items = []
        if isinstance(q.value, p.Priority):
            points = [(x, self.plan.resolved(x, scope, q.origin)) for x in q.value.items]
            items = self.plan.priority(store, end, points, q.origin)

        def do(b):
            network.rank(SIDE[end], b + e if inside else e, network.ranking(items, kind, b, self.run.owner))

        return do

    def assign(self, q, scope, kind):
        """An assignment of a number, of a formula or of a distribution."""
        cells, at = self.cells, self.target(q.target, scope, q.origin, kind)
        if isinstance(q.value, Distribution):
            return lambda b: cells.write(at(b), q.value)
        if isinstance(q.value, Formula):
            formula = cells.formula(self.plan.bound(q.value.expr, scope, q.origin), kind)

            def define(b):
                i = at(b)
                cells.defined[cells.names[i]] = q.origin
                cells.define(i, formula, b)

            return define
        if isinstance(q.value, p.Path):
            raise NotCovered('an assignment of a collection')
        value = self.bound(q.value, scope, q.origin, kind)

        def do(b):
            v, i = value(b), at(b)
            if q.op != '=':
                old = cells.pull(i)
                v = old + v if q.op == '+=' else old - v
            if i in cells.cell:
                cells.pull(i)
                cells.defined[cells.names[i]] = q.origin
                cells.define(i, None, b)
            cells.put(i, v)

        return do

    def move(self, q, scope, kind):
        """A move of an amount from one stock to another."""
        cells, run = self.cells, self.run
        source = self.target(q.source, scope, q.origin, kind)
        destination = self.target(q.destination, scope, q.origin, kind)
        amount = self.bound(q.amount, scope, q.origin, kind)

        def do(b):
            v = float(amount(b))
            if not 0 <= v < INF:
                raise SimulationError(f'a move takes a finite amount, not {v}', kind='bad_amount')
            i, j = source(b), destination(b)
            run.moves.append((q.origin, v, cells.names[i], cells.names[j]))
            self.network.met.update((i, j))
            if i != j and v:
                cells.put(i, cells.pull(i) - v)
                cells.put(j, cells.pull(j) + v)

        return do

    def start(self, q, scope, kind):
        """A start of an event: of one, or of those of the members of a collection, in the order of their keys."""
        run, point = self.run, self.plan.resolved(q.event, scope, q.origin)
        args = [self.bound(e, scope, q.origin, kind) for e in q.args]
        if point[0] == 'many':
            entries = point[1]
            tests = [None if test is None else self.value(test, kind) for test in entries.tests]
            keys = [
                self.value(X.ref(k), kind) if isinstance(k, str) else (lambda b, k=k: k) for k in entries.keys
            ]

            def who(b):
                kept = [k for k, test in enumerate(tests) if test is None or test(b)]
                return [entries.points[k][1:] for _, k in sorted((float(keys[k](b)), k) for k in kept)]

        elif point[0] == 'event':

            def who(b):
                return [point[1:3]]

        else:
            raise NotCovered(f'a start of {point[0]}')

        def do(b):
            given = [f(b) for f in args]
            given = [float(a) if a.__class__ is int else a for a in given]
            run.starting += [(member, event, given) for member, event in who(b)]

        return do

    def branch(self, q, scope, kind):
        test = self.bound(q.test, scope, q.origin, kind)
        then, other = self.body(q.then, scope, kind), self.body(q.orelse, scope, kind)
        return lambda b: self.run.each(then if test(b) else other, b)

    def switch(self, q, scope, kind):
        """A switch over a value, or over a draw: the draw is made among the members whose guards hold."""
        run, cells = self.run, self.cells
        cases = []
        for c in q.cases:
            guard = None if c.guard is None else self.bound(c.guard, scope, c.origin, kind)
            cases.append((guard, c.member, self.body(c.body, scope, kind)))
        other, node = self.body(q.orelse, scope, kind), self.plan.bound(q.selector, scope, q.origin)
        drawn = node.name if isinstance(node, X.Ref) and node.name in self.plan.draws else None
        value = None if drawn else self.value(node, kind)
        source = self.plan.draws[drawn].source if drawn else None
        place = cells.place(source, kind) if isinstance(source, str) else None

        def do(b):
            open_ = [case for case in cases if case[0] is None or case[0](b)]
            if drawn:
                made = source if place is None else cells.V[b + place[1] if place[0] else place[1]]
                barred = {member for _, member, _ in cases} - {member for _, member, _ in open_}
                allowed = [m for m in getattr(made, 'outcomes', ()) if m not in barred]
                v = run.draw(drawn, b, allowed) if allowed else None
            else:
                v = value(b)
            run.each(next((then for _, member, then in open_ if member == v), other), b)

        return do
