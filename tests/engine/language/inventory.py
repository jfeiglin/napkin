"""The constructs of the language that a program holds.

`constructs(program, configuration)` walks a compiled program and gives the names of its constructs, each a
name of `CONSTRUCTS`. A name that the walk makes and that `CONSTRUCTS` does not hold is an error, so the list
is the whole language as the walk sees it.

There are two layers.

**The records.** `RECORDS` holds each class of `napkin/program/parts.py` and `napkin/program/refs.py` with its
fields, `OPERATIONS` each operation of `napkin/core/ops.py`, and `WORDS` each set of names that a field of a
record takes (the kinds of a value and of a flow, the reductions, the families of distributions). The names
`part Flow`, `ref Where` and `op sqrt` come from them. `test_language.py` compares these tables with the
modules, so a new class, field, name or operation fails the test until this file says what it means.

**The variants.** One class can mean several things: a request that is a number and one that moves with a level
are both an `Expr`. The walk names each variant that changes what a run must do. It resolves each path by the
one resolver of the program (`check.resolved`), and it follows formulas, also those that a stage installs, to
learn what an expression reads (`Walk.reads`).

The words of the names:

- **A stock** is a stored number that a flow meets. **A stored value** is any other.
- **To move** is to change between two moments: an expression moves when it reads the time, a stock, `since` or
  `elapsed`. **To hold** is not to move.
- **A curve** is a function that is no polynomial (`CURVED`) of an argument that moves.
- **A setting** is a request or a capacity. Its holder is a flow, a route, a leg, or one side of a stock.

The names are static: a program that holds a construct need not run it. This module reads nothing of
`napkin.engine`.
"""

from __future__ import annotations

import dataclasses
from itertools import chain, product
from typing import NamedTuple

from napkin.core import expr as nodes
from napkin.core.union_find import UnionFind
from napkin.program import parts as p
from napkin.program import refs as r
from napkin.program.check import Scope, resolved

# ---- the records -----------------------------------------------------------------------------------

# {module: {class: its fields}}
RECORDS = {
    'part': {
        'Unit': 'name dimension scale',
        'Enum': 'name members',
        'Bool': '',
        'Text': '',
        'Number': 'unit',
        'EnumType': 'enum',
        'EntityType': 'template',
        'CollectionType': 'template',
        'DistributionType': 'of',
        'OccurrenceType': 'template event',
        'Proportional': '',
        'Priority': 'items',
        'Endpoint': 'capacity request allocation origin',
        'Value': 'name kind type init lower upper readonly scale outflow inflow origin',
        'Outside': 'name',
        'Flow': 'name kind source sink unit request capacity legs origin',
        'Assign': 'target op value origin',
        'Move': 'amount source destination origin',
        'Start': 'event args origin',
        'If': 'test then orelse origin',
        'Case': 'member body guard origin',
        'Switch': 'selector cases orelse origin',
        'After': 'delay body guard origin',
        'Until': 'test origin',
        'Reset': 'kind expr',
        'Trigger': 'test body captures reset origin',
        'Event': 'name params locals steps triggers origin',
        'Binding': 'name source origin',
        'Constraint': 'test origin',
        'Objective': 'sense expr origin',
        'Solver': 'name inputs solve_for unknowns constraints objective origin',
        'StatusCase': 'rating test origin',
        'Status': 'cases origin',
        'Assert': 'test origin',
        'Member': 'id values links',
        'Template': 'name values flows events solvers status asserts members origin',
        'Program': 'units enums templates root setup asserts',
    },
    'ref': {
        'This': '',
        'Root': '',
        'Item': '',
        'Named': 'id',
        'Local': 'name',
        'Instances': 'template',
        'Literal': 'items',
        'Where': 'source test',
        'By': 'source key',
        'Lookup': 'source key',
        'Path': 'start steps',
        'Time': '',
        'EnumValue': 'enum member',
        'Reduce': 'op source',
        'Distribution': 'family params unit enum outcomes',
        'Draw': 'source site',
        'Since': 'event',
        'Elapsed': 'value',
        'Expr': 'node reads',
        'Formula': 'expr',
    },
}
OPERATIONS = (
    *('neg', 'pos', 'not', 'and', 'or', 'eq', 'ne', 'lt', 'le', 'gt', 'ge', 'if', 'add', 'sub', 'mul', 'div'),
    *('pow', 'min', 'max', 'sum', 'any', 'all', 'clip', 'within', 'abs', 'sqrt', 'exp', 'expm1', 'ln'),
    *('log1p', 'erf', 'q'),
)
# The names that the fields of the records take, by the name of their tuple in the two modules.
WORDS = {
    'KINDS': ('input', 'state', 'formula', 'link', 'collection', 'distribution'),
    'REDUCTIONS': ('sum', 'count', 'any', 'all', 'min', 'max'),
    'FAMILIES': ('uniform', 'triangular', 'pert', 'loguniform', 'normal', 'lognormal', 'categorical'),
    'RATINGS': ('ok', 'degraded', 'failed', 'inactive'),
    'OCCURRENCE_PROPERTIES': ('started', 'done', 'active'),
}
CURVED = ('pow', 'sqrt', 'exp', 'expm1', 'ln', 'log1p', 'erf')
SHAPED = ('abs', 'clip', 'min', 'max', 'div', 'mul')

# ---- the variants ----------------------------------------------------------------------------------

HOLDERS = ('flow', 'route', 'leg', 'outflow', 'inflow')
SETTINGS = ('request', 'capacity')
# What an expression can read (`Walk.reads`). The reads of the first group move.
MOVES = ('time', 'stock', 'since', 'elapsed')
READS = (*MOVES, 'stored value', 'rate', 'key', 'curve', 'collection', 'result', 'input')
WATCHED = ('trigger', 'reset', 'gate', 'assertion')
MEMBERS = ('members', 'occurrences', 'flows')
WATCHED_READS = (*READS[:-1], 'a constant')
# A flow has no field that is a yes/no.
NO_REDUCTION = {('any', 'flows'), ('all', 'flows')}


def _a(holder):
    return f'an {holder}' if holder[0] in 'aeiou' else f'a {holder}'


def _names(text):
    """The names of a text, which writes a comma after each."""
    return tuple(' '.join(name.split()) for name in text.split(',') if name.strip())


VARIANTS = {
    'values': (
        *(
            f'{kind} of the root'
            for kind in ('stored value', 'formula', 'input', 'collection', 'distribution')
        ),
        *(
            f'{kind} of a member'
            for kind in ('stored value', 'formula', 'input', 'collection', 'distribution')
        ),
        *_names("""
            stored value of an event, formula of an event, link, parameter, parameter that names a member,
            reference to an occurrence, readonly value, bool, enum, text, plain number, quantity, scaled unit,
            distribution of an enum, scale, scale that reads a value, formula with a scale,
            formula that reads a later local, range with a lower end, range with an upper end,
            range with two ends, junction, range that reads a value, range of an input, range of a parameter,
            stock that starts empty, stock that starts full, chain of 8 stocks or more,
            template of several members, own value of a member, own formula of a member,
            own distribution of a member, input override, sampled run, read of an input"""),
    ),
    'distributions': (
        *(f'distribution {family}' for family in WORDS['FAMILIES']),
        *_names("""
            distribution with bounds, mean of a distribution, std of a distribution, draw,
            draw in an initializer, draw in a local, draw in a statement, draw in a capture,
            draw in an argument, draw in a delay, draw in a switch, draw of a named distribution"""),
    ),
    'flows': (
        *(
            f'{holder} {setting} that is {form}'
            for holder, setting in product(HOLDERS, SETTINGS)
            for form in ('a number', 'a formula that holds', 'a formula that moves')
        ),
        *_names("""
            SOURCE -> stock, stock -> SINK, stock -> stock, SOURCE -> SINK, route, legs, 2 legs,
            3 legs or more, flow through a link, flow of an event, stock of an event, route of an event,
            legs of an event, endpoint setting, setting of a stock of an event, priority,
            priority by a key, priority by a moving key, priority of a side of a route, priority of a leg"""),
    ),
    'rates': (
        *(f'rate with {op} of what moves' for op in (*CURVED, *SHAPED)),
        *_names("""
            rate by its own level, rate by another level, rate by the clock, rate by a stored value,
            rate by a key, rate by a collection, rate that reads a rate, rate that reads a setting,
            rate that reads a result, curved rate, narrow peak, peak by the clock, peak by a level,
            peak by the clock and a level, rest on a switch, switch by the clock, switch by a level"""),
    ),
    'reads': _names("""
        read of the actual rate of a flow, read of the actual rate of a route, read of the actual rate of a leg,
        read of the actual rate of an endpoint, read of a side of a route, read of a served fraction,
        read of a request, read of a capacity, read of a stock at an end of a flow, read through a link,
        read through a parameter that names a member,
        read of a result of a solver, read through a reference to an occurrence, since, elapsed,
        since or elapsed, started, done, active"""),
    'statements': (
        *(f'write of the {setting} of {_a(holder)}' for holder, setting in product(HOLDERS, SETTINGS)),
        *_names("""
            write of a stored value, write of a stock, write of a bool, write of an enum, write of a text,
            write of a local, write of a parameter, write of a formula, write of a distribution,
            write of an allocation, write of priority, write of proportional, write of a setting of an event,
            installed formula, installed number, write with =, write with +=, write with -=,
            write through a reference, write through a lookup, write through a reference to an occurrence,
            write through a parameter, write through a link, move, move at a stock of an event,
            start in the setup, start in a stage, start in a trigger, start with arguments,
            start on a collection, start by a chosen order, if, if with else, switch, switch on a value,
            switch on a draw, switch with else, case with a guard, case with no body"""),
    ),
    'steps': _names("""
        stage, wait, stage at once, stage with a guard, delay that is fixed, delay that is drawn,
        delay that is calculated, delay that reads a rate, gate, several stages, event with no step,
        trigger, several triggers, several starts of a trigger, capture, no reset, reset by a condition,
        reset after a time, reset never, reset that reads a capture"""),
    'conditions': (
        *(f'{place} that reads {what}' for place, what in product(WATCHED, WATCHED_READS)),
        *(f'status {rating}' for rating in WORDS['RATINGS']),
        *_names("""
            assertion, assertion of a member, assertion of the root, strict comparison of what moves,
            status"""),
    ),
    'collections': (
        *(
            f'{op} of {of}'
            for op, of in product(WORDS['REDUCTIONS'], MEMBERS)
            if (op, of) not in NO_REDUCTION
        ),
        *(f'lookup of {of}' for of in MEMBERS),
        *_names("""
            count of true values, reduction of what changes, collection literal, empty collection,
            named collection, where, where by a link, where over occurrences, where over flows, by an input,
            by a stored value, by a key that moves, by over occurrences, by over flows, keyed read,
            lookup by the time, lookup by a level, lookup by a rate, lookup by a stored value,
            lookup by a fixed key, latest occurrence"""),
    ),
    'solvers': _names("""
        solver, solver of rates, solver of a flow, solver of a route, solver of a served fraction,
        solver of a stored number, solver over a collection, solver of several members, new unknown,
        unknown with a domain, unknown with a preferred value, unknown with a scale, solver that holds,
        solver that moves, solver with no constraint, constraint ==, constraint <=, constraint >=,
        constraint and, constraint membership, constraint all, minimize, maximize, several objectives,
        positive part in an objective"""),
}
CONSTRUCTS = (
    *(f'{module} {name}' for module, classes in RECORDS.items() for name in classes),
    *(f'op {name}' for name in OPERATIONS),
    *chain.from_iterable(VARIANTS.values()),
)
KNOWN = frozenset(CONSTRUCTS)


def constructs(program, configuration=None):
    """The names of the constructs of a program, and of a run of it when its configuration is given."""
    found = _Walk(program).run()
    if configuration is not None:
        if configuration.inputs:
            found.add('input override')
        if configuration.mode == 'sampled':
            found.add('sampled run')
    unknown = found - KNOWN
    if unknown:
        raise LookupError(f'constructs that the inventory does not list: {", ".join(sorted(unknown))}')
    return frozenset(found)


class What(NamedTuple):
    """What an expression reads, through each formula: the words of `READS`, the stocks (the parts, by
    identity), and the operations that have an argument that moves."""

    words: frozenset = frozenset()
    stocks: frozenset = frozenset()
    moved: frozenset = frozenset()

    def __or__(self, other):
        return What(*(a | b for a, b in zip(self, other, strict=True)))

    @property
    def moves(self):
        return not self.words.isdisjoint(MOVES)


NOTHING = What()


def _expression(init):
    """The expression of an initializer, a setting or an assigned value, or None."""
    return init.expr if isinstance(init, r.Formula) else init if isinstance(init, r.Expr) else None


def _number(node):
    """The number of a node that holds one written number, in the unit that it is written in, or None."""
    if isinstance(node, nodes.Call) and node.function == 'q':
        return _number(node.args[0])
    if (
        isinstance(node, nodes.Const)
        and isinstance(node.value, int | float)
        and not isinstance(node.value, bool)
    ):
        return node.value
    return None


class _Walk:
    def __init__(self, program):
        self.program = program
        self.paths = resolved(program)
        self.found = set()
        self.kept = {}  # (an expression, its scope) -> What
        self.open = set()  # the formulas that the walk is inside
        # The definitions that a stage can install: {(the part, the setting or None): [(expression, scope)]}
        self.installed = {}
        for statement, scope in self.paths.definitions:
            target = self.paths.found(statement.target, scope)
            if target is not None:
                self.installed.setdefault(self.place(target), []).append(
                    (_expression(statement.value), scope)
                )
        # The stocks: the stored numbers at which a flow or a move ends, by identity.
        self.stocks = set()
        for flow, scope in self.flows():
            for leg in flow.legs or (flow,):
                self.stocks.update(id(end.part) for end in self.ends(leg, scope) if end is not None)

    @staticmethod
    def place(found):
        """What a path names as a key: a value or an unknown, or the part and the setting of a property."""
        if found.kind == 'property':
            return id(found.of.part), found.of.name, found.name
        return id(found.part), '', ''

    def flows(self):
        for template in self.program.templates:
            for flow in template.flows:
                yield flow, Scope(template)
            for event in template.events:
                for part in event.locals:
                    if isinstance(part, p.Flow):
                        yield part, Scope(template, event)

    def ends(self, flow, scope):
        """What the source and the sink of a flow or a leg name: None for SOURCE and SINK."""
        return [
            None if isinstance(end, p.Outside) else self.paths.found(end, scope)
            for end in (flow.source, flow.sink)
        ]

    def add(self, *names):
        self.found.update(names)

    # ---- what an expression reads ------------------------------------------------------------------

    def reads(self, value, scope):
        """What an expression or a formula reads (`What`)."""
        expression = _expression(value)
        if expression is None:
            return NOTHING
        key = (id(expression), id(scope.template), id(scope.event), id(scope.trigger), id(scope.solver))
        if key in self.kept:
            return self.kept[key][1]
        if key in self.open:  # a formula that a stage installs can read itself through a rate
            return NOTHING
        self.open.add(key)
        by_name = {name: self.read(read, scope) for name, read in expression.reads}
        moved, folded = set(), {}

        def fold(node):
            if node in folded:
                return folded[node]
            if isinstance(node, nodes.Ref):
                found = by_name[node.name].moves
            else:
                found = any([fold(child) for child in node.children])
                if found:
                    moved.add(self.operation(node))
                    if self.curved(node):
                        moved.add('curve')
            folded[node] = found
            return found

        fold(expression.node)
        found = NOTHING
        for each in by_name.values():
            found |= each
        found |= What(frozenset({'curve'} & moved), moved=frozenset(moved - {'curve'}))
        self.open.discard(key)
        self.kept[key] = expression, found  # the expression stays alive, so its identity is its own
        return found

    @staticmethod
    def operation(node):
        if isinstance(node, nodes.Compare):
            return node.ops[0]
        if isinstance(node, nodes.IfElse):
            return 'if'
        return node.function if isinstance(node, nodes.Call) else node.op

    def curved(self, node):
        """Whether the operation of a node is a curve: a whole power that is not below zero is none."""
        if isinstance(node, nodes.Binary) and node.op == 'pow':
            power = _number(node.right)
            return power is None or power < 0 or power != int(power)
        return self.operation(node) in CURVED

    def read(self, read, scope):
        """What one read of an expression reads."""
        if isinstance(read, r.Time):
            return What(frozenset({'time'}))
        if isinstance(read, r.Since):
            return What(frozenset({'since'}))
        if isinstance(read, r.Elapsed):
            return What(frozenset({'elapsed'}))
        if isinstance(read, r.Reduce):
            return What(frozenset({'collection'})) | self.path(read.source, scope)
        if isinstance(read, r.Path):
            return self.path(read, scope)
        return NOTHING

    def path(self, path, scope):
        """What a read of a path reads: the value that it names, by each definition that the value can
        have, and the key of each lookup on the way."""
        found = NOTHING
        start = path.start
        while isinstance(start, r.Lookup | r.Where | r.By):
            if isinstance(start, r.Lookup):
                found |= What(frozenset({'key'})) | self.reads(start.key, scope)
                if isinstance(start.source.start, r.By) and not start.source.steps:
                    member = self.paths.found(start.source, scope)
                    key = member and self.paths.step(
                        dataclasses.replace(member, many=False), start.source.start.key
                    )
                    if key is not None:
                        found |= self.named(key, scope)
            start = start.source.start
        named = self.paths.found(path, scope)
        return found if named is None else found | self.named(named, scope)

    def named(self, named, scope):
        """What a read of what a path names reads."""
        if named.kind == 'unknown':
            return What(frozenset({'result'}))
        if named.kind == 'property':
            if named.name in ('actual_rate', 'served_fraction'):
                return What(frozenset({'rate'}))
            if named.name in SETTINGS:
                found = NOTHING
                for expression, inner in self.settings(named):
                    found |= self.reads(expression, inner)
                return found
            return NOTHING
        if named.kind != 'value':
            return NOTHING
        value, owner = named.part, self.scope(named.owner)
        if value.kind == p.INPUT:
            return What(frozenset({'input'}))
        if value.kind == p.FORMULA:
            found = self.reads(value.init, owner)
            for expression, inner in self.installed.get((id(value), '', ''), ()):
                found |= self.reads(expression, inner)
            for member in getattr(named.owner, 'members', ()):
                own = member.value(value.name)
                if own is not None:
                    found |= self.reads(own, owner)
            return found
        if value.kind == p.STATE and isinstance(value.type, p.Number) and id(value) in self.stocks:
            return What(frozenset({'stock'}), frozenset({id(value)}))
        return What(frozenset({'stored value'})) if value.kind == p.STATE else NOTHING

    def settings(self, named):
        """The definitions of the setting that a property names: its own and those that a stage installs."""
        holder = named.of.part
        if holder is None:  # a flow of an endpoint: any flow can be one
            return
        own = getattr(
            getattr(holder, named.of.name) if named.of.kind == 'endpoint' else holder, named.name, None
        )
        if own is not None:
            yield own, self.scope(named.of.owner)
        yield from self.installed.get(self.place(named), ())

    def scope(self, owner):
        """The scope of the parts that a template or an event declares."""
        if isinstance(owner, p.Template):
            return Scope(owner)
        for template in self.program.templates:
            for event in template.events:
                if event is owner:
                    return Scope(template, event)
                if any(trigger is owner for trigger in event.triggers):
                    return Scope(template, trigger=owner)
        return Scope()

    # ---- the walk ----------------------------------------------------------------------------------

    def run(self):
        self.records(self.program, set())
        for value in self.program.root:
            self.value(value, Scope(), 'the root')
        for template in self.program.templates:
            self.template(template)
        self.body(self.program.setup, Scope(), 'the setup')
        for each in self.program.asserts:
            self.add('assertion', 'assertion of the root')
            self.condition('assertion', each.test, Scope())
        self.connected()
        return self.found

    def records(self, part, seen):
        """The class of each record of the program, and the operation of each node."""
        if isinstance(part, tuple):
            for each in part:
                self.records(each, seen)
            return
        if isinstance(part, nodes.Node):
            if part in seen:
                return
            seen.add(part)
            if isinstance(part, nodes.Compare):
                self.add(*(f'op {op}' for op in part.ops))
            elif not isinstance(part, nodes.Const | nodes.Ref):
                self.add(f'op {self.operation(part)}')
            for child in part.children:
                self.records(child, seen)
            return
        if not dataclasses.is_dataclass(part):
            return
        module = 'part' if type(part).__module__ == p.__name__ else 'ref'
        self.add(f'{module} {type(part).__name__}')
        for field in dataclasses.fields(part):
            self.records(getattr(part, field.name), seen)
        if isinstance(part, r.Distribution):
            self.add(f'distribution {part.family}')
            if len(part.params) == 4:
                self.add('distribution with bounds')

    def template(self, template):
        scope = Scope(template)
        if len(template.members) > 1:
            self.add('template of several members')
        for member in template.members:
            for _, init in member.values:
                kind = 'formula' if isinstance(init, r.Formula) else 'value'
                self.add(f'own {"distribution" if isinstance(init, r.Distribution) else kind} of a member')
                self.inner(_expression(init), scope, 'an initializer')
        for value in template.values:
            self.value(value, scope, 'a member')
        for flow in template.flows:
            self.flow(flow, scope)
        for event in template.events:
            self.event(event, template)
        for solver in template.solvers:
            self.solver(solver, template)
        if template.status is not None:
            self.add('status')
            for case in template.status.cases:
                self.add(f'status {case.rating}')
                self.inner(case.test, scope)
        for each in template.asserts:
            self.add('assertion', 'assertion of a member')
            self.condition('assertion', each.test, scope)

    def value(self, value, scope, owner):
        """A value of the root, a member or an event."""
        kind = {p.STATE: 'stored value'}.get(value.kind, value.kind)
        self.add(kind if value.kind == p.LINK else f'{kind} of {owner}')
        self.typed(value)
        if value.readonly and value.kind != p.LINK:
            self.add('readonly value')
        self.bounds(value, scope)
        if value.scale is not None:
            self.add('scale')
            if value.kind == p.FORMULA:
                self.add('formula with a scale')
            if self.reading(value.scale):
                self.add('scale that reads a value')
            self.inner(value.scale, scope)
        if isinstance(value.init, r.Path):
            self.collection(value.init, scope)
        else:
            self.inner(_expression(value.init), scope, 'a local' if owner == 'an event' else 'an initializer')
        for side in ('outflow', 'inflow'):
            endpoint = getattr(value, side)
            if endpoint is None:
                continue
            for name in SETTINGS:
                setting = getattr(endpoint, name)
                if setting is not None:
                    self.add('endpoint setting')
                    if owner == 'an event':
                        self.add('setting of a stock of an event')
                    self.setting(
                        side,
                        name,
                        setting,
                        scope,
                        (value if side == 'inflow' else None, value if side == 'outflow' else None),
                    )
            self.allocation(endpoint.allocation, scope)

    def typed(self, value):
        kind = value.type
        if isinstance(kind, p.Number):
            self.add('quantity' if kind.unit else 'plain number')
            if self.program.unit(kind.unit).scale != 1:
                self.add('scaled unit')
        elif isinstance(kind, p.DistributionType):
            if isinstance(kind.of, p.EnumType):
                self.add('distribution of an enum')
        else:
            words = {
                p.Bool: 'bool',
                p.Text: 'text',
                p.EnumType: 'enum',
                p.OccurrenceType: 'reference to an occurrence',
            }
            if type(kind) in words:
                self.add(words[type(kind)])

    @staticmethod
    def reading(expression):
        return any(not isinstance(read, r.EnumValue) for _, read in expression.reads)

    def bounds(self, value, scope):
        low, high = value.lower, value.upper
        ends = [end for end in (low, high) if end is not None]
        for end in ends:
            if self.reading(end):
                self.add('range that reads a value')
            self.inner(end, scope)
        if not ends:
            return
        self.add(
            'range with two ends'
            if len(ends) == 2
            else 'range with a lower end'
            if low
            else 'range with an upper end'
        )
        if value.kind == p.INPUT:
            self.add('range of an input')
        if id(value) not in self.stocks:
            return
        numbers = [None if end is None else _number(end.node) for end in (low, high)]
        start = _number(value.init.node) if isinstance(value.init, r.Expr) else None
        if numbers[0] is not None and numbers[0] == numbers[1]:
            self.add('junction')
        elif start is not None and start == numbers[0]:
            self.add('stock that starts empty')
        elif start is not None and start == numbers[1]:
            self.add('stock that starts full')

    # ---- expressions -------------------------------------------------------------------------------

    def inner(self, expression, scope, place=None):
        """The reads of an expression. `place` names the place of a draw."""
        if expression is None:
            return
        if self.reads(expression, scope).words & {'input'}:
            self.add('read of an input')
        for _, read in expression.reads:
            if isinstance(read, r.Path):
                self.reading_of(read, scope)
            elif isinstance(read, r.Reduce):
                self.reduction(read, scope)
            elif isinstance(read, r.Draw):
                self.add('draw', f'draw in {place}')
                if isinstance(read.source, r.Path):
                    self.add('draw of a named distribution')
                    self.reading_of(read.source, scope)
            elif isinstance(read, r.Since):
                self.add('since', 'since or elapsed')
            elif isinstance(read, r.Elapsed):
                self.add('elapsed', 'since or elapsed')

    def reading_of(self, path, scope):
        """The variants of the read of a path."""
        self.collection(path, scope)
        chain_ = self.paths.of(path, scope).chain
        named = chain_[-1]
        if named is None:
            return
        for before in chain_[:-1]:
            if before.kind == 'value' and isinstance(before.part.type, p.EntityType):
                through = 'parameter that names a member' if isinstance(before.owner, p.Event) else 'link'
                self.add(f'read through a {through}')
            if before.kind == 'value' and isinstance(before.part.type, p.OccurrenceType):
                self.add('read through a reference to an occurrence')
        if named.kind == 'unknown':
            self.add('read of a result of a solver')
        self.property(named)

    def property(self, named):
        """The variants of the read of a property: of a flow, a leg, an endpoint, an occurrence or a
        distribution."""
        if named is None or named.kind != 'property':
            return
        name, of = named.name, named.of
        if name in ('mean', 'std'):
            self.add(f'{name} of a distribution')
        elif name in ('started', 'done', 'active'):
            self.add(name)
        elif name in SETTINGS:
            self.add(f'read of a {name}')
        elif name == 'served_fraction':
            self.add('read of a served fraction')
        elif name in ('source', 'sink'):
            self.add('read of a stock at an end of a flow')
        elif name == 'actual_rate' and of.kind == 'leg':
            self.add('read of a side of a route')
        elif name == 'actual_rate' and of.kind == 'endpoint':
            self.add('read of the actual rate of an endpoint')
        elif name == 'actual_rate':
            route = of.part is not None and of.part.kind == p.REVERSIBLE
            what = 'leg' if of.of is not None and of.part is not None else 'route' if route else 'flow'
            self.add(f'read of the actual rate of a {what}')

    def of_what(self, named):
        """What a collection holds: a word of `MEMBERS`."""
        while (
            named.of is not None
            and named.kind != 'occurrence'
            and not (named.kind == 'flow' and named.part is None)
        ):
            named = named.of
        if named.kind == 'flow' and named.part is None:
            return 'flows'
        if named.kind == 'occurrence' or isinstance(named.owner, p.Event):
            return 'occurrences'
        return 'members'

    def reduction(self, read, scope):
        self.reading_of(read.source, scope)
        named = self.paths.found(read.source, scope)
        if named is None:
            return
        of = self.of_what(named)
        self.add(f'{read.op} of {of}')
        if of != 'members':
            self.add('reduction of what changes')
        if read.op == 'count' and (
            named.kind == 'property' or (named.kind == 'value' and isinstance(named.part.type, p.Bool))
        ):
            self.add('count of true values')

    def collection(self, path, scope):
        """The variants of the collections on the way of a path."""
        named = self.paths.found(path, scope)
        chain_ = self.paths.of(path, scope).chain
        if any(
            each is not None and each.kind == 'value' and each.part.kind == p.COLLECTION for each in chain_
        ):
            self.add('named collection')
        start = path.start
        if isinstance(start, r.Literal):
            self.add('collection literal' if start.items else 'empty collection')
        if not isinstance(start, r.Where | r.By | r.Lookup):
            return
        source = self.paths.found(start.source, scope)
        self.collection(start.source, scope)
        if named is None or source is None:
            return
        of = self.of_what(source)
        member = dataclasses.replace(source, many=False)
        if isinstance(start, r.Where):
            self.add('where')
            if of != 'members':
                self.add(f'where over {of}')
            for _, read in start.test.reads:
                if isinstance(read, r.Path) and read.start == r.ITEM:
                    field = self.paths.found(read, dataclasses.replace(scope, item=member))
                    self.property(field)
                    if field is not None and field.kind == 'value' and field.part.kind == p.LINK:
                        self.add('where by a link')
        elif isinstance(start, r.By):
            if of != 'members':
                self.add(f'by over {of}')
            key = self.paths.step(member, start.key)
            if key is not None:
                what = self.named(key, scope)
                self.add(
                    'by a key that moves'
                    if what.moves
                    else 'by a stored value'
                    if 'stored value' in what.words
                    else 'by an input'
                )
        else:
            self.add('keyed read', f'lookup of {of}')
            what = self.reads(start.key, scope)
            if 'time' in what.words:
                self.add('lookup by the time')
                if of == 'occurrences' and isinstance(start.key.node, nodes.Ref):
                    self.add('latest occurrence')
            if 'stock' in what.words:
                self.add('lookup by a level')
            if 'rate' in what.words:
                self.add('lookup by a rate')
            if 'stored value' in what.words:
                self.add('lookup by a stored value')
            if what.words <= {'input'}:
                self.add('lookup by a fixed key')
            self.inner(start.key, scope)

    # ---- flows and rates ---------------------------------------------------------------------------

    def flow(self, flow, scope):
        event = scope.event is not None
        if event:
            self.add('flow of an event')
        if flow.kind == p.LEGS:
            self.add('legs', '2 legs' if len(flow.legs) == 2 else '3 legs or more')
            if event:
                self.add('legs of an event')
        elif flow.kind == p.REVERSIBLE:
            self.add('route')
            if event:
                self.add('route of an event')
        for leg in flow.legs or (flow,):
            holder = 'leg' if flow.legs else 'route' if flow.kind == p.REVERSIBLE else 'flow'
            source, sink = self.ends(leg, scope)
            if holder != 'route':
                left = 'SOURCE' if source is None else 'stock'
                self.add(f'{left} -> {"SINK" if sink is None else "stock"}')
            for end in (leg.source, leg.sink):
                if isinstance(end, r.Path) and any(
                    each.kind == 'value' and each.part.kind == p.LINK
                    for each in self.paths.of(end, scope).chain
                ):
                    self.add('flow through a link')
            ends = tuple(None if end is None else end.part for end in (source, sink))
            for name in SETTINGS:
                setting = getattr(leg, name)
                if setting is not None:
                    self.setting(holder, name, setting, scope, ends)
                for expression, inner in self.installed.get((id(leg), '', name), ()):
                    self.rate(expression, inner, ends)

    def setting(self, holder, name, setting, scope, ends):
        what = self.reads(setting, scope)
        form = 'a number'
        if isinstance(setting, r.Formula):
            form = 'a formula that moves' if what.moves else 'a formula that holds'
        self.add(f'{holder} {name} that is {form}')
        self.inner(_expression(setting), scope, 'an initializer')
        if isinstance(setting, r.Formula):
            self.rate(setting.expr, scope, ends)

    def rate(self, expression, scope, ends):
        """The variants of the formula of a setting of a flow whose source and sink are `ends`."""
        what = self.reads(expression, scope)
        own = {id(end) for end in ends if end is not None}
        if what.stocks & own:
            self.add('rate by its own level')
        if what.stocks - own:
            self.add('rate by another level')
        for word, name in (
            ('time', 'rate by the clock'),
            ('rate', 'rate that reads a rate'),
            ('result', 'rate that reads a result'),
            ('key', 'rate by a key'),
            ('collection', 'rate by a collection'),
            ('stored value', 'rate by a stored value'),
            ('curve', 'curved rate'),
        ):
            if word in what.words:
                self.add(name)
        for op in what.moved & {*CURVED, *SHAPED}:
            self.add(f'rate with {op} of what moves')
        if any(
            isinstance(read, r.Path) and read.steps[-1:] in (('request',), ('capacity',))
            for _, read in expression.reads
        ):
            self.add('rate that reads a setting')
        for node, inner in self.unfolded(expression, scope):
            if isinstance(node, nodes.IfElse):
                self.switched(node, inner, ends)

    def unfolded(self, expression, scope, seen=None):
        """Each node of an expression and of the formulas that it reads, with an expression that holds its
        names and its scope."""
        seen = set() if seen is None else seen
        if id(expression) in seen:
            return
        seen.add(id(expression))
        for node in nodes.walk(expression.node):
            yield node, (expression, scope)
        for _, read in expression.reads:
            named = self.paths.found(read, scope) if isinstance(read, r.Path) else None
            if named is not None and named.kind == 'value' and named.part.kind == p.FORMULA:
                yield from self.unfolded(named.part.init.expr, self.scope(named.owner), seen)

    def switched(self, node, place, ends):
        """The variants of a choice in a rate: what switches it, a peak, and a rest."""
        expression, scope = place
        test = r.Expr(
            node.test, tuple((n, read) for n, read in expression.reads if n in nodes.names(node.test))
        )
        what = self.reads(test, scope)
        if 'time' in what.words:
            self.add('switch by the clock')
        if 'stock' in what.words:
            self.add('switch by a level')
        windows = [
            each
            for each in nodes.walk(node.test)
            if (isinstance(each, nodes.Call) and each.function == 'within')
            or (isinstance(each, nodes.BoolOp) and each.op == 'and')
        ]
        if windows:
            by = set()
            for window in windows:
                inner = r.Expr(
                    window, tuple((n, read) for n, read in expression.reads if n in nodes.names(window))
                )
                by |= self.reads(inner, scope).words & {'time', 'stock'}
            if by:
                self.add('narrow peak')
                self.add(
                    'peak by the clock and a level'
                    if len(by) == 2
                    else 'peak by the clock'
                    if by == {'time'}
                    else 'peak by a level'
                )
        # A state can rest where the rate of a flow is higher on the side from which the flow moves its
        # own stock to the switch.
        arms = _number(node.body), _number(node.orelse)
        if None in arms or not isinstance(node.test, nodes.Compare) or len(node.test.ops) != 1:
            return
        left = r.Expr(node.test.operands[0], test.reads)
        if not isinstance(node.test.operands[0], nodes.Ref) or node.test.ops[0] in ('eq', 'ne'):
            return
        stocks = self.reads(
            r.Expr(left.node, tuple(x for x in test.reads if x[0] == left.node.name)), scope
        ).stocks
        below, above = arms if node.test.ops[0] in ('lt', 'le') else arms[::-1]
        source, sink = ends
        if (sink is not None and stocks == {id(sink)} and below > above) or (
            source is not None and stocks == {id(source)} and above > below
        ):
            self.add('rest on a switch')

    def allocation(self, allocation, scope):
        if not isinstance(allocation, p.Priority):
            return
        self.add('priority')
        for item in allocation.items:
            named = self.paths.found(item, scope)
            if named is None:
                continue
            if named.kind == 'leg':
                self.add('priority of a side of a route')
            elif named.of is not None:
                self.add('priority of a leg')
            if isinstance(item.start, r.By):
                self.add('priority by a key')
                source = self.paths.found(item.start.source, scope)
                key = self.paths.step(dataclasses.replace(source, many=False), item.start.key)
                self.collection(item, scope)
                if key is not None and self.named(key, scope).moves:
                    self.add('priority by a moving key')

    def connected(self):
        """The size of the sets of stocks of the members that the flows of the members connect."""
        rows = UnionFind()
        for template in self.program.templates:
            scope = Scope(template)
            for number, flow in product(range(len(template.members)), template.flows):
                ends = [end for leg in flow.legs or (flow,) for end in (leg.source, leg.sink)]
                stocks = [
                    self.member_stock(end, scope, template, number) for end in ends if isinstance(end, r.Path)
                ]
                stocks = [stock for stock in stocks if stock is not None]
                for stock in stocks:
                    rows.join(stock, stocks[0])
        if max(map(len, rows.groups()), default=0) >= 8:
            self.add('chain of 8 stocks or more')

    def member_stock(self, end, scope, template, number):
        """The stock at an end of a flow of one member, as (the member's id, the name of the stock)."""
        member = template.members[number]
        if isinstance(end.start, r.Named):
            template, number = self.program.member(end.start.id)
            member = template.members[number]
        elif not isinstance(end.start, r.This):
            return None
        for step in end.steps[:-1]:
            value = template.part(step)
            if value is None or value.kind != p.LINK:
                return None
            number = member.link(step)
            template = self.program.template(value.type.template)
            member = template.members[number]
        return member.id, end.steps[-1]

    # ---- events ------------------------------------------------------------------------------------

    def event(self, event, template):
        scope = Scope(template, event)
        for param in event.params:
            self.add('parameter')
            if isinstance(param.type, p.EntityType):
                self.add('parameter that names a member')
            self.typed(param)
            if param.lower is not None or param.upper is not None:
                self.add('range of a parameter')
                self.bounds(param, scope)
        below = {part.name for part in event.locals}
        for part in event.locals:
            below.discard(part.name)
            if isinstance(part, p.Flow):
                self.flow(part, scope)
                continue
            if part.kind == p.FORMULA and any(
                isinstance(read, r.Path) and isinstance(read.start, r.Local) and read.start.name in below
                for _, read in part.init.expr.reads
            ):
                self.add('formula that reads a later local')
            if id(part) in self.stocks:
                self.add('stock of an event')
            if isinstance(part.type, p.OccurrenceType):
                self.typed(part)
                self.reading_of(part.init, scope) if isinstance(part.init, r.Path) else self.inner(
                    part.init, scope
                )
                continue
            self.value(part, scope, 'an event')
        if not event.steps:
            self.add('event with no step')
        if len([step for step in event.steps if isinstance(step, p.After)]) > 1:
            self.add('several stages')
        for step in event.steps:
            self.step(step, scope)
        if len(event.triggers) > 1:
            self.add('several triggers')
        for trigger in event.triggers:
            self.trigger(trigger, Scope(template, trigger=trigger))

    def step(self, step, scope):
        if isinstance(step, p.Until):
            self.add('gate')
            self.condition('gate', step.test, scope)
            return
        self.add('stage' if step.body else 'wait')
        drawn = any(isinstance(read, r.Draw) for _, read in step.delay.reads)
        self.add(
            'delay that is drawn'
            if drawn
            else 'delay that is calculated'
            if step.delay.reads
            else 'delay that is fixed'
        )
        if 'rate' in self.reads(step.delay, scope).words:
            self.add('delay that reads a rate')
        if _number(step.delay.node) == 0:
            self.add('stage at once')
        self.inner(step.delay, scope, 'a delay')
        if step.guard is not None:
            self.add('stage with a guard')
            self.inner(step.guard, scope)
        self.body(step.body, scope, 'a stage')

    def trigger(self, trigger, scope):
        self.add('trigger')
        self.condition('trigger', trigger.test, scope)
        if len(trigger.body) > 1:
            self.add('several starts of a trigger')
        for capture in trigger.captures:
            self.add('capture')
            self.typed(capture)
            self.inner(_expression(capture.init), scope, 'a capture')
        self.body(trigger.body, scope, 'a trigger')
        if trigger.reset is None:
            self.add('no reset')
        elif trigger.reset.kind == 'after':
            self.add('reset after a time')
            self.inner(trigger.reset.expr, scope, 'a delay')
        elif trigger.reset.expr.node == nodes.const(False):
            self.add('reset never')
        else:
            self.add('reset by a condition')
            self.condition('reset', trigger.reset.expr, scope)
        if trigger.reset is not None and any(
            isinstance(read, r.Path) and isinstance(read.start, r.Local)
            for _, read in trigger.reset.expr.reads
        ):
            self.add('reset that reads a capture')

    def condition(self, place, test, scope):
        """What a condition that the run watches reads."""
        what = self.reads(test, scope)
        words = what.words - {'input'} or {'a constant'}
        self.add(*(f'{place} that reads {word}' for word in words))
        self.inner(test, scope)
        for node in nodes.walk(test.node):
            if isinstance(node, nodes.Compare) and what.moves and {'lt', 'gt'} & set(node.ops):
                self.add('strict comparison of what moves')

    def body(self, statements, scope, place):
        for each in statements:
            if isinstance(each, p.Assign):
                self.assign(each, scope)
            elif isinstance(each, p.Move):
                self.add('move')
                self.inner(each.amount, scope, 'a statement')
                if any(
                    found is not None and isinstance(found.owner, p.Event)
                    for found in (self.paths.found(end, scope) for end in (each.source, each.destination))
                ):
                    self.add('move at a stock of an event')
            elif isinstance(each, p.Start):
                self.add(f'start in {place}')
                if each.args:
                    self.add('start with arguments')
                named = self.paths.found(each.event, scope)
                if named is not None and named.many:
                    self.add('start on a collection')
                    self.collection(each.event, scope)
                    if isinstance(each.event.start, r.By):
                        self.add('start by a chosen order')
                for arg in each.args:
                    self.inner(arg, scope, 'an argument')
            elif isinstance(each, p.If):
                self.add('if')
                self.inner(each.test, scope)
                self.body(each.then, scope, place)
                if each.orelse:
                    self.add('if with else')
                    self.body(each.orelse, scope, place)
            else:
                self.switch(each, scope, place)

    def switch(self, switch, scope, place):
        self.add('switch')
        drawn = any(isinstance(read, r.Draw) for _, read in switch.selector.reads)
        self.add('switch on a draw' if drawn else 'switch on a value')
        self.inner(switch.selector, scope, 'a switch')
        for case in switch.cases:
            if case.guard is not None:
                self.add('case with a guard')
                self.inner(case.guard, scope)
            if not case.body:
                self.add('case with no body')
            self.body(case.body, scope, place)
        if switch.orelse:
            self.add('switch with else')
            self.body(switch.orelse, scope, place)

    def assign(self, statement, scope):
        chain_ = self.paths.of(statement.target, scope).chain
        named = chain_[-1]
        self.add(f'write with {statement.op}')
        self.through(statement.target, chain_)
        value = statement.value
        if isinstance(value, p.Priority | p.Proportional):
            self.add(
                'write of an allocation',
                'write of ' + ('priority' if isinstance(value, p.Priority) else 'proportional'),
            )
            self.allocation(value, scope)
            return
        if isinstance(value, r.Distribution):
            self.add('write of a distribution')
            return
        self.inner(_expression(value), scope, 'a statement')
        if named.kind == 'property':
            of = named.of
            holder = (
                of.name
                if of.kind == 'endpoint'
                else 'leg'
                if of.of is not None
                else 'route'
                if of.part.kind == p.REVERSIBLE
                else 'flow'
            )
            self.add(f'write of the {named.name} of {_a(holder)}')
            self.add('installed formula' if isinstance(value, r.Formula) else 'installed number')
            if isinstance(of.owner, p.Event):
                self.add('write of a setting of an event')
            if of.kind == 'endpoint' and isinstance(value, r.Formula):
                self.rate(value.expr, scope, (of.part, None) if of.name == 'outflow' else (None, of.part))
            return
        part = named.part
        if part.kind == p.FORMULA:
            self.add('write of a formula', 'installed formula')
            return
        words = {p.Bool: 'a bool', p.EnumType: 'an enum', p.Text: 'a text'}
        if type(part.type) in words:
            self.add(f'write of {words[type(part.type)]}')
        if isinstance(named.owner, p.Event):
            self.add('write of a parameter' if part in named.owner.params else 'write of a local')
        else:
            self.add('write of a stock' if id(part) in self.stocks else 'write of a stored value')

    def through(self, target, chain_):
        """How a write reaches its target."""
        names = []
        if isinstance(target.start, r.Lookup):
            names.append('write through a lookup')
        for found in chain_[:-1]:
            if found.kind == 'value' and isinstance(found.part.type, p.OccurrenceType):
                names.append('write through a reference to an occurrence')
            elif found.kind == 'value' and isinstance(found.part.type, p.EntityType):
                parameter = isinstance(found.owner, p.Event)
                names.append('write through a parameter' if parameter else 'write through a link')
        if names:
            self.add('write through a reference', *names)

    # ---- solvers -----------------------------------------------------------------------------------

    def solver(self, solver, template):
        scope = Scope(template, solver=solver)
        self.add('solver')
        if len(template.members) > 1:
            self.add('solver of several members')
        for path in solver.solve_for:
            named = self.paths.found(path, scope)
            if named is None:
                continue
            if named.many:
                self.add('solver over a collection')
            if named.kind != 'property':
                self.add('solver of a stored number')
            elif named.name == 'served_fraction':
                self.add('solver of a served fraction', 'solver of rates')
            else:
                route = named.of.part.kind == p.REVERSIBLE
                self.add(f'solver of a {"route" if route else "flow"}', 'solver of rates')
        for unknown in solver.unknowns:
            self.add('new unknown')
            self.typed(unknown)
            if unknown.lower is not None or unknown.upper is not None:
                self.add('unknown with a domain')
            if unknown.init is not None:
                self.add('unknown with a preferred value')
            if unknown.scale is not None:
                self.add('unknown with a scale')
        what = NOTHING
        for each in solver.constraints:
            what |= self.reads(each.test, scope)
            self.inner(each.test, scope)
            self.constraint(each.test.node, each.test, scope)
        if not solver.constraints:
            self.add('solver with no constraint')
        if len(solver.objective) > 1:
            self.add('several objectives')
        for each in solver.objective:
            what |= self.reads(each.expr, scope)
            self.add(each.sense)
            self.inner(each.expr, scope)
            if any(node == 'max' for node in self.ops_of(each.expr, scope)):
                self.add('positive part in an objective')
        for path in solver.solve_for:
            named = self.paths.found(path, scope)
            if named is not None and named.kind == 'property' and named.name == 'actual_rate':
                flow = named.of
                for name in SETTINGS:
                    setting = getattr(flow.part, name)
                    if setting is not None:
                        what |= self.reads(setting, self.scope(flow.owner))
        self.add('solver that moves' if what.moves else 'solver that holds')

    def ops_of(self, expression, scope):
        for node, _ in self.unfolded(expression, scope):
            if not isinstance(node, nodes.Const | nodes.Ref):
                yield self.operation(node)

    def constraint(self, node, expression, scope):
        """The relation at the head of a constraint."""
        words = {'eq': '==', 'le': '<=', 'ge': '>='}
        if isinstance(node, nodes.Compare):
            self.add(*(f'constraint {words[op]}' for op in node.ops if op in words))
        elif isinstance(node, nodes.BoolOp):
            self.add('constraint and')
            for each in node.values:
                self.constraint(each, expression, scope)
        elif isinstance(node, nodes.Call) and node.function == 'within':
            self.add('constraint membership')
        elif isinstance(node, nodes.Ref):
            read = expression.read(node.name)
            if isinstance(read, r.Reduce) and read.op == 'all':
                self.add('constraint all')
