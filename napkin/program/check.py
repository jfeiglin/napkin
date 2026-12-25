"""The checker: the invariants of a program that an engine relies on, each refused with a code.

`check(program)` gives the diagnostics of a program in the order in which it meets them; a program
with none can run. `build.Builder.finish` runs it and raises `ProgramError` with them. Each
diagnostic has a code, the origin of the part that breaks the rule, and a message that names it.
`reports(program)` gives the setup's reports, which refuse nothing: equal keys in a keyed view that
`.at(...)` reads (`equal_keys`), and a lookup below the first key at a known lower bound
(`below_first_key`).

The resolver (`Resolver.resolve`) gives what a path names (`Found`) in the scope of the part that
holds it: the receiver's template, an event's parameters and locals, a trigger's captures, a
solver's inputs and unknowns, the member of a `where`. It resolves each step by what precedes it,
never by the spelling of a name, so it serves the engine and the oracle as it serves the checker.

**The paths of a program, resolved** (`resolved(program)`, a `Paths`), are the one resolution that
every reader of a program shares, made once for each program and kept. `paths.of(path, scope)`
gives a path resolved in a scope (`Resolved`): what its start and each of its steps name (`chain`,
a `Found` each, as `Resolver.chain` finds them), the type and unit of a read of it (`domain`, in
the algebra of `core.units`), and whether it is fixed for the run (`fixed`: it names a member, an
input or a link, `fixed`, through no occurrences of an event, and selects it by lookups of fixed
keys). `paths.bare(name, scope)` gives what a bare name declares, and `paths.step(found, name)` what
one step names from what a path named. The checker types each read by it (`typed`); `proofs.Proofs`
follows each step that it names member by member; the setup's reports read it.

The codes:

- `unknown_name`: a path, a member's value, a link or a start that names nothing in its scope.
- `unbound_symbol`: a name of a node with no read, or a read with no name in the node.
- `none_value`: a constant None; the language has no `none` (D4).
- `duplicate_name`: two templates, enums, members, or parts of one scope with one name.
- `unknown_unit`: a unit spelling that is not in the program's table.
- `range`: fixed endpoints of a numeric declaration reversed beyond its comparison band.
- `kind`: a record whose kind and contents disagree (a formula without a `Formula`, a range on a
  yes/no, a flow with legs and ends, a parameter with an initializer, an unknown rating, a reference
  to an occurrence that is no local of an event or starts from no path of an occurrence of its
  event, `parts.OccurrenceType`; a stored value, an input or a formula that holds members, which
  a link or a collection holds, or a distribution, which a distribution or an input holds; an
  unknown of a solver that is not stored).
- `link_unset`, `no_value`: a member that leaves a link without a row, or a value with no starting
  value (D4).
- `two_writers`: a value or a rate that a solver determines and a stage, a second solver or a flow
  also writes. A flow's actual rate is the engine's, or one solver's.
- `readonly_write`, `fixed_write`, `result_write`, `assign_value`: an assignment to a readonly
  value; to what is fixed for the run (an input, a link, a flow's end, an event) or once its
  occurrence enters (a reference to an occurrence); to what the run
  computes (an actual rate, a served fraction, a solver's unknown, an occurrence's built-in); or of
  a value of the wrong form (a scalar into a formula, `+=` on a yes/no).
- `flow_end`, `parameter_end`, `route_end`, `flow_units`, `move_end`: a flow's end that is no stored
  number, or `SINK` as a source; a parameter as an end (D13); `SOURCE` or `SINK` at an end of a
  reversible route; ends of two dimensions, or a rate whose unit is not the end's per time; a
  move's end that is no stored number; a path to the outflow or the inflow of what is no stored
  number, or of a side that no flow can meet and no setting sets (`Resolver.met`).
- `formula_draws`: a draw in a formula, or in a condition that is read again (a
  trigger, a reset, a gate, a where, a status, an assertion, a solver).
- `trigger_start`: a trigger that does anything but start its own event.
- `local_order`: a plain initializer of an event local, or a plain property of an event's flow,
  that reads a local declared below it (D14).
- `solve_for`, `nonlinear`: an entry of `solve_for` that a solver cannot determine (a leg, which
  follows its route's rate or its flow's fraction; an endpoint's total, which follows its flows; a
  flow of an event, which begins and ends in the run;
  anything but a stored number, the actual rate of a directed flow or of a route and the served
  fraction of a flow with legs); a yes/no or a member of an enum that a solver would choose, as an
  unknown or as an entry of `solve_for` (`nonlinear`, the yes-or-no problem). A model text gives
  these refusals, and those of an input of a solver, with the same codes and words (`SOLVER_PARTS`).
- `priority_item`: a `priority(...)` item that is not a flow or a leg at that endpoint.
- `enum_member`, `distribution`: a member that is not in its enum; a distribution with an unknown
  family or the wrong parameters, or whose parameters break its family's rule
  (`distribution_rule`: `uniform(min, max)` needs min below max).
- `unit`, `type`: an expression that breaks a rule of units of its operations (`core.units`: `+`
  of litres and hours, `exp` of litres), or whose place takes another unit or type (an initializer,
  a bound, a request, a delay, an assignment, a test that is no yes/no); `unit` among numbers and
  `type` otherwise. A bare zero has every unit of a number (`typed`). Also `unit`: a move between
  two stores of two dimensions (`move_units`). Also `type`: a read of what gives no value (a flow,
  an endpoint, an event, a solver, an allocation, `SOURCE` or `SINK`), a sum, a min or a max of
  what are no numbers, a `where` over flows that reads an end of a flow other than in `==` or `!=`
  with a stored number or with the other end, and an unknown of a solver that is no number, no
  yes/no and no member of an enum.
- `cycle`: starting values that read each other: a value needs what its initializer reads, and a
  formula what it reads, member by member through the links of each row (`cycles`).
- `collection`, `duplicate_literal`, `where_live`: one thing where a collection is needed or the
  reverse, or a projection of collections; a member twice in a literal; a `where` that tests a
  member's live state.
- `status_fallback`: a status display whose last case is not its one unconditional case; and
  `duplicate_name` for a template with a display and a part named `status`, which the record of a
  member's display takes (`member.status`).
- `arguments`: a start with another number of arguments than its event has parameters.
"""

from __future__ import annotations

import dataclasses
import math
import sys
from collections import Counter, OrderedDict
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from functools import cached_property
from typing import Any

from ..core import expr as nodes
from ..core import ops, units
from ..core.comparisons import ORDER, outside_authored_range
from ..core.errors import digits
from ..core.literals import EXACT, Literals, node_parts
from . import parts as p
from .config import Numerics
from .refs import (
    FAMILIES,
    ITEM,
    REDUCTIONS,
    THIS,
    By,
    Distribution,
    Draw,
    Elapsed,
    EnumValue,
    Expr,
    Formula,
    Instances,
    Item,
    Literal,
    Local,
    Lookup,
    MemberOrder,
    Named,
    Path,
    Reduce,
    Root,
    Since,
    This,
    Time,
    Where,
    drawn_distribution,
    numeric_support,
    quoted,
)

ROOT_OWNER = ''  # the owner key of the root's values


def _silent(code, part, message):
    """The refusals of a resolver that only looks."""


class _NoValue(Exception):
    """A read of an expression that gives no value (`_Checker.read_domains`), with its reason."""


@dataclass(frozen=True)
class Diagnostic:
    """A refusal: its code, the origin of the part, and a message that names the part."""

    code: str
    part: str
    message: str


class ProgramError(ValueError):
    """A program that breaks an invariant; `diagnostics` has each refusal."""

    def __init__(self, diagnostics):
        self.diagnostics = tuple(diagnostics)
        super().__init__('\n'.join(f'{d.code} at {d.part}: {d.message}' for d in self.diagnostics))


@dataclass(frozen=True)
class Found:
    """What a path names. `kind` is `member` (a member of the template `part`), `root`, `value`,
    `flow` (`part` None for any flow of an endpoint's `flows`), `leg` (`forward` or `backward` of
    the route `part`), `endpoint` (`name` is `outflow` or `inflow` of the value `part`), `event`,
    `occurrence` (of the event `part`), `solver`, `unknown` or `property` (`name` of `of`); and
    `input`, the binding `part` of an input of a solver, which only `Resolver.bare` gives (a path
    from it names what its source names). `owner` is the template, event, trigger or solver that
    declares `part`, or ROOT_OWNER. `many` says that it is a collection, or a projection over one."""

    kind: str
    part: Any = None
    owner: Any = ROOT_OWNER
    many: bool = False
    name: str = ''
    of: Found | None = None


@dataclass(frozen=True)
class Scope:
    """Where an expression is: the receiver's template, and the event, trigger or solver whose bare
    names it reads, and what `ITEM` names inside a `where`."""

    template: p.Template | None = None
    event: p.Event | None = None
    trigger: p.Trigger | None = None
    solver: p.Solver | None = None
    item: Found | None = None


class _Statements:
    """Statements in source order, with their declaration scope (`scoped`) or branch flag (`of`).
    A trigger belongs to its event but has its own scope, distinct from an occurrence's."""

    def __init__(self, program):
        self.scoped = [(statement, Scope()) for statement, _ in _statements(program.setup)]
        for template in program.templates:
            for event in template.events:
                for body, trigger in self._bodies(event):
                    scope = Scope(template, event) if trigger is None else Scope(template, trigger=trigger)
                    self.scoped.extend((statement, scope) for statement, _ in _statements(body))

    @staticmethod
    def _bodies(event):
        for step in event.steps:
            if isinstance(step, p.After):
                yield step.body, None
        for trigger in event.triggers:
            yield trigger.body, trigger

    def of(self, part):
        """The branch flag is relative to the given body or event, including any nested body.
        Walk the statements directly without hashing their expression trees."""
        if isinstance(part, p.Event):
            return tuple(row for body, _ in self._bodies(part) for row in _statements(body))
        return tuple(_statements(part))


def _statements(body, branch=False):
    """Each statement of a body, with whether it is inside a branch."""
    for statement in body:
        yield statement, branch
        if isinstance(statement, p.If):
            yield from _statements(statement.then, True)
            yield from _statements(statement.orelse, True)
        elif isinstance(statement, p.Switch):
            for case in statement.cases:
                yield from _statements(case.body, True)
            yield from _statements(statement.orelse, True)


def statement_expressions(statement):
    """Only the expressions read directly by a statement, in source order. Assignment targets,
    move endpoints and the event of a start are paths with their own rules."""
    if isinstance(statement, p.Assign):
        value = statement.value
        if isinstance(value, Formula):
            yield value.expr
        elif isinstance(value, Expr):
            yield value
    elif isinstance(statement, p.Move):
        yield statement.amount
    elif isinstance(statement, p.Start):
        yield from statement.args
    elif isinstance(statement, p.If):
        yield statement.test
    elif isinstance(statement, p.Switch):
        yield statement.selector
        yield from (case.guard for case in statement.cases if case.guard is not None)


def defines(statement):
    """Whether the statement can install a formula or replace a rate's formula by a number."""
    return isinstance(statement, p.Assign) and (
        isinstance(statement.value, Formula)
        or (
            isinstance(statement.value, Expr) and statement.target.steps[-1:] in (('request',), ('capacity',))
        )
    )


def owner_key(owner):
    """The name of the scope that declares a part: a template's name, or the origin of an event, a
    trigger or a solver, or ROOT_OWNER."""
    if isinstance(owner, p.Template):
        return owner.name
    return owner if isinstance(owner, str) else owner.origin


def entity_template(value_type):
    """The template that a link, an entity parameter or a collection value names, or None."""
    if isinstance(value_type, (p.EntityType, p.CollectionType)):
        return value_type.template
    return None


def fixed(found):
    """Whether what a path names keeps one value for the run: a member (or a collection of members),
    an input or a link, or a projection of these. The rule of fixedness: a `where` can also read
    what is fixed for the life of its member (`Resolver.fixed_test`), and a path is fixed when it
    also selects what it names by what is fixed (`Resolved.fixed`)."""
    if found.kind == 'member':
        return True
    return found.kind == 'value' and found.part.kind in (p.INPUT, p.LINK)


def _categorical(found):
    """Whether a path names a value that holds a distribution of members of an enum."""
    return (
        found.kind == 'value'
        and isinstance(found.part.type, p.DistributionType)
        and not isinstance(found.part.type.of, p.Number)
    )


def _outside_end(found):
    """Whether a property names an end of a flow, or of a leg of a route, that is SOURCE or SINK."""
    parent, side = found.of, found.name
    if side not in FIXED_PROPERTIES or parent.kind not in ('flow', 'leg') or parent.part is None:
        return False
    if parent.kind == 'leg' and parent.name == 'backward':
        side = 'sink' if side == 'source' else 'source'
    return isinstance(getattr(parent.part, side), p.Outside)


# What each part that gives no value is, and what a read of it reads instead (`_no_value`).
NO_VALUE = {
    'flow': 'a flow is no value: read its actual_rate, request or capacity',
    'legs': 'a flow with legs is no value: read its served_fraction, or the actual_rate of a leg',
    'flows': 'the flows of an outflow or an inflow are no value: reduce them, or test their ends in a where',
    'leg': 'a leg of a route is no value: read its actual_rate or request',
    'endpoint': 'an outflow or an inflow is no value: read its actual_rate, request or capacity',
    'event': 'an event is no value: read its occurrences, or since(...) of it',
    'solver': 'a solver is no value: read one of the unknowns that it declares',
    'allocation': 'an allocation is no value: it is set under the store, as outflow.allocation = priority(...)',
}


def _no_value(found):
    """Why a read of what a path names gives no value, in words (`NO_VALUE`)."""
    kind = found.kind
    if kind == 'flow' and found.part is None:
        kind = 'flows'
    elif kind == 'flow' and found.part.kind == p.LEGS:
        kind = 'legs'
    elif kind == 'property' and found.name == 'allocation':
        kind = 'allocation'
    elif kind == 'property' and found.name in FIXED_PROPERTIES:
        return f'the {found.name} of a flow of an endpoint is a store, which a where over flows compares'
    return NO_VALUE.get(kind, f'{found.name or found.kind} gives no value')


def _what(found):
    """What a path names, in words, for the refusal of it where a collection or a flow is wanted: the
    type of a value (`L`, `a yes/no`), an endpoint's collection of flows, or the kind of a part."""
    if found.kind == 'flow' and found.part is None:
        return "an endpoint's collection of flows"
    named = found.kind
    if found.kind == 'value':
        kind = found.part.type
        if isinstance(kind, p.Number):
            return kind.unit or 'a plain number'
        if isinstance(kind, (p.EnumType, p.EntityType)):
            return f'a member of {kind.enum if isinstance(kind, p.EnumType) else kind.template}'
        words = {p.Bool: 'a yes/no', p.Text: 'a text'}.get(type(kind))
        if words is not None:
            return words
        named = found.part.kind
    return f'an {named}' if named[:1] in ('a', 'e', 'i', 'o', 'u') else f'a {named}'


def _many_what(found):
    """What a path names, in words, where one stored number is wanted: as `_what` says, or a
    projection over a collection (`a projection of L`), or a collection of the members of a template."""
    named = _what(found)
    if not found.many or found.kind == 'flow':
        return named
    if found.kind == 'value':
        return f'a projection of {named}'
    return f'a collection of {found.part.name}' if found.kind == 'member' else f'a collection of {named}'


def _own_kind(event, name):
    """What a bare name of an event is, in words: a parameter, a flow or a local of it."""
    if any(param.name == name for param in event.params):
        return 'a parameter'
    local = next((part for part in event.locals if part.name == name), None)
    return 'a flow' if isinstance(local, p.Flow) else 'a local'


def _written_end(end):
    """An end of a flow as the text writes it: SOURCE, SINK or the path of a store."""
    if isinstance(end, p.Outside):
        return end.name
    return quoted(end) if isinstance(end, Path) else 'nothing'


FLOW_PROPERTIES = ('actual_rate', 'request', 'capacity', 'source', 'sink')
ENDS_COMPARED = 'an end of a flow is a store, compared with == or != to a stored number or to the other end'
ROUTE_PROPERTIES = ('actual_rate', 'request', 'capacity')
LEG_VIEW_PROPERTIES = ('actual_rate', 'request', 'source', 'sink')
ENDPOINT_PROPERTIES = ('actual_rate', 'capacity', 'request', 'allocation')
FIXED_PROPERTIES = ('source', 'sink')
RATES = ('actual_rate', 'served_fraction')  # the rates that a `solve_for` entry can name
SETTABLE_PROPERTIES = ('request', 'capacity', 'allocation')
# What a flow with legs reads, or refuses with what to read instead: no leg takes one of these names.
LEGS_READ = ('served_fraction', 'actual_rate', 'request', 'capacity')
TIME = units.Unit((('time', 1),))  # the domain of a time: a delay, `t`, `since(...)`

# What each rule of units (`ops.UNIT_RULES`) takes, for the refusal of an operation that breaks it.
RULE_WORDS = {
    'number': 'takes a number',
    'condition': 'takes yes/no values',
    'compared': 'compares two values of one type and one dimension, and orders only numbers',
    'choice': 'takes a yes/no test and two branches of one type and one dimension',
    'same': 'takes numbers of one dimension',
    'product': 'takes numbers',
    'quotient': 'takes numbers',
    'power': 'takes a plain exponent, written in place for a base with a dimension',
    'root': 'takes a number',
    'plain': 'takes a plain number',
    'literal': 'takes a number and the name of a unit',
    'membership': 'takes numbers of one dimension',
}


class Resolver:
    """Resolves paths of one program. `fail(code, part, message)` takes each refusal, and the
    resolver checks what a path holds on the way (a `where` test, a `by` key, a lookup's key); with
    none, the resolver only looks. `paths` is the program's paths resolved (`resolved`), by which
    the resolver takes a second look at a path."""

    def __init__(self, program, fail=None, paths=None):
        self.program = program
        self.fail = fail or _silent
        self.checks = fail is not None
        self._paths = paths
        self._met = None  # (id of a stored number, side) that a flow can meet (`met`)
        self.templates = {template.name: template for template in program.templates}
        self.members = {}
        for template in program.templates:
            for member in template.members:
                self.members.setdefault(member.id, template)

    @property
    def paths(self):
        """The paths of the program resolved (`resolved`)."""
        if self._paths is None:
            self._paths = resolved(self.program)
        return self._paths

    def resolve(self, path, scope, where, retained=None):
        """What a path names in a scope, or None after a diagnostic. `retained` names the place of a
        condition that is read again, where no draw may be."""
        return self.chain(path, scope, where, retained)[-1]

    def chain(self, path, scope, where='', retained=None):
        """What a path names at its start and at each of its steps, a `Found` each: None from the
        part that names nothing on, after a diagnostic."""
        found = self.start(path.start, scope, where, retained)
        chain = [found]
        for step in path.steps:
            if found is not None:
                following = self.step(found, step)
                if following is None:
                    self.fail('unknown_name', where, f'`{quoted(path)}`: {step!r} names nothing')
                elif self.checks:
                    self.stepped(found, following, path, where)
                found = following
            chain.append(found)
        return tuple(chain)

    def stepped(self, found, following, path, where):
        """The rules of one step that names something: a projection of collections is no collection,
        a store (a stored number) has the endpoints, and SOURCE and SINK hold no value."""
        if found.many and following.kind == 'value' and isinstance(following.part.type, p.CollectionType):
            self.fail(*_at(where, nested_collection(quoted(path), following.part.name)))
        elif following.kind == 'endpoint' and found.part.kind != p.STATE:
            self.fail(*_at(where, no_endpoint(quoted(path), found.part.name)))
        elif following.kind == 'property' and following.name in ('mean', 'std') and _categorical(found):
            self.fail(
                'type',
                where,
                f'`{quoted(path)}`: a categorical has no {following.name}: its outcomes are no numbers',
            )
        elif following.kind == 'property' and _outside_end(following):
            self.fail('type', where, f'`{quoted(path)}` is SOURCE or SINK, which holds no value')
        elif following.kind == 'endpoint' and not self.met(found.part, following.name):
            self.fail(
                'flow_end',
                where,
                f'`{quoted(path)}`: no flow meets the {following.name} of {found.part.name}, and it has no '
                'settings: a stored number that a flow meets has an outflow and an inflow',
            )

    def met(self, value, side):
        """Whether a flow can meet one side of a stored number, or the number sets that side: a flow
        of a template meets the store that each of its ends names, a route both sides of each. A flow
        of an event can meet any store, since its ends bind when it starts."""
        if getattr(value, side) is not None:
            return True
        if self._met is None:
            templates = self.program.templates
            dynamic = any(isinstance(part, p.Flow) for t in templates for e in t.events for part in e.locals)
            self._met = True if dynamic else set()
            for template in () if dynamic else templates:
                for flow in template.flows:
                    for leg in flow.legs or (flow,):
                        for end, sides in ((leg.source, ('outflow',)), (leg.sink, ('inflow',))):
                            found = self.paths.found(end, Scope(template)) if isinstance(end, Path) else None
                            if found is not None and found.kind == 'value':
                                both = ('outflow', 'inflow') if flow.kind == p.REVERSIBLE else sides
                                self._met.update((id(found.part), each) for each in both)
        return self._met is True or (id(value), side) in self._met

    def start(self, start, scope, where, retained):
        if isinstance(start, This):
            if scope.template is None:
                self.fail('unknown_name', where, '`this` has no receiver here')
                return None
            return Found('member', scope.template)
        if isinstance(start, Root):
            return Found('root')
        if isinstance(start, Item):
            if scope.item is None:
                self.fail('unknown_name', where, 'a member of a where is read outside a where')
            return scope.item
        if isinstance(start, Named):
            template = self.members.get(start.id)
            if template is None:
                self.fail('unknown_name', where, f'no member has the id {start.id!r}')
                return None
            return Found('member', template)
        if isinstance(start, Local):
            return self.local(start.name, scope, where)
        if isinstance(start, Instances):
            template = self.templates.get(start.template)
            if template is None:
                self.fail('unknown_name', where, f'no template {start.template!r}')
                return None
            return Found('member', template, many=True)
        if isinstance(start, Literal):
            return self.literal(start, scope, where, retained)
        operation = {Where: '.where(...)', By: '.by(...)', Lookup: '.at(...)'}.get(type(start), '')
        source = self.collection(start.source, scope, where, retained, operation)
        if source is None:
            return None
        if isinstance(start, Where):
            if self.checks:
                item = dataclasses.replace(source, many=False)
                inner = dataclasses.replace(scope, item=item)
                self.check_expr(start.test, inner, where, retained or 'a where test')
                self.fixed_test(start.test, inner, where)
                if source.kind == 'flow' and isinstance(start.test, Expr):
                    self.flow_ends(start.test, inner, where)
            return source
        if isinstance(start, By):
            if self.checks and self.step(dataclasses.replace(source, many=False), start.key) is None:
                self.fail('unknown_name', where, f'`by({start.key})`: no such field of a member')
            return source
        if isinstance(start, Lookup):
            if self.checks:
                self.lookup_key(start, source, scope, where, retained)
            return dataclasses.replace(source, many=False)
        raise TypeError(f'no start: {type(start).__name__}')

    def lookup_key(self, lookup, source, scope, where, retained):
        self.check_expr(lookup.key, scope, where, retained)

    def collection(self, path, scope, where, retained, operation=''):
        """What a path names, which must be a collection (`as_collection`): what `operation` (a filter,
        a key or a selection, as `.where(...)`) takes."""
        found = self.resolve(path, scope, where, retained)
        collection = self.as_collection(found)
        if found is not None and collection is None:
            self.fail(*_at(where, no_collection(quoted(path), _what(found), operation)))
        return collection

    def as_collection(self, found):
        """What a path names as a collection: a collection or a projection over one, or the members
        that a value holding a collection names (`this.pumps`); None for anything else."""
        if found is None or found.many:
            return found
        if found.kind == 'value' and isinstance(found.part.type, p.CollectionType):
            return Found('member', self.templates.get(found.part.type.template), many=True)
        return None

    def literal(self, literal, scope, where, retained):
        templates = set()
        for item in literal.items:
            found = self.resolve(item, scope, where, retained)
            if found is not None and found.kind == 'value' and isinstance(found.part.type, p.EntityType):
                found = Found('member', self.templates.get(found.part.type.template))
            if found is None or found.kind != 'member' or found.many:
                if found is not None:
                    self.fail(*_at(where, literal_item(quoted(item))))
                continue
            templates.add(found.part.name)
        if len(set(literal.items)) < len(literal.items):
            self.fail(*_at(where, literal_twice()))
        if len(templates) > 1:
            self.fail(*_at(where, literal_templates(templates)))
        if not templates:
            return Found('member', None, many=True)
        return Found('member', self.templates[templates.pop()], many=True)

    def local(self, name, scope, where):
        """What a bare name names (`bare`): an input of the solver names what its source names."""
        found = self.bare(name, scope)
        if found is None:
            self.fail('unknown_name', where, f'no bare name {name!r} in this scope')
        elif found.kind == 'input':
            # The solver's own check refuses a broken source once, at its binding.
            return self.paths.found(found.part.source, Scope(scope.template))
        return found

    def bare(self, name, scope):
        """What a bare name declares in a scope, as a `Found` whose owner declares it, or None: an
        input (`input`, the binding) or an unknown of the solver, a capture of the trigger, or a
        parameter, a local or a flow of the event."""
        if scope.solver is not None:
            for binding in scope.solver.inputs:
                if binding.name == name:
                    return Found('input', binding, scope.solver)
            for unknown in scope.solver.unknowns:
                if unknown.name == name:
                    return Found('unknown', unknown, scope.solver)
        if scope.trigger is not None:
            for capture in scope.trigger.captures:
                if capture.name == name:
                    return Found('value', capture, scope.trigger)
        if scope.event is not None:
            for part in (*scope.event.params, *scope.event.locals):
                if part.name == name:
                    return Found('value' if isinstance(part, p.Value) else 'flow', part, scope.event)
        return None

    def step(self, found, name):
        """What a step from what a path has named so far names, or None."""
        kind, many = found.kind, found.many
        if kind == 'root':
            value = self.program.root_value(name)
            return None if value is None else Found('value', value, ROOT_OWNER)
        if kind == 'member':
            part = found.part.part(name) if found.part is not None else None
            if isinstance(part, p.Value):
                return Found('value', part, found.part, many)
            if isinstance(part, p.Flow):
                return Found('flow', part, found.part, many)
            if isinstance(part, p.Event):
                return Found('event', part, found.part, many)
            if isinstance(part, p.Solver):
                return Found('solver', part, found.part, many)
            return None
        if kind == 'value':
            value = found.part
            if isinstance(value.type, p.OccurrenceType):
                event = self.occurrence_event(value.type)
                return (
                    None if event is None else self.step(Found('occurrence', event[1], event[0], many), name)
                )
            target = entity_template(value.type)
            if target is not None:
                collection = isinstance(value.type, p.CollectionType)
                member = Found('member', self.templates.get(target), many=many or collection)
                return self.step(member, name)
            if isinstance(value.type, p.Number) and name in ('outflow', 'inflow'):
                return Found('endpoint', value, found.owner, many, name)
            if isinstance(value.type, p.DistributionType) and name in ('mean', 'std'):
                return Found('property', many=many, name=name, of=found)
            return None
        if kind == 'endpoint':
            if name == 'flows':
                return Found('flow', None, found.owner, True, of=found)
            if name in ENDPOINT_PROPERTIES:
                return Found('property', many=many, name=name, of=found)
            return None
        if kind == 'flow':
            flow = found.part
            if flow is None or flow.kind == p.DIRECTED:
                names = FLOW_PROPERTIES
            elif flow.kind == p.REVERSIBLE:
                if name in ('forward', 'backward'):
                    return Found('leg', flow, found.owner, many, name)
                names = ROUTE_PROPERTIES
            else:
                for leg in flow.legs:
                    if leg.name == name:
                        return Found('flow', leg, found.owner, many, of=found)
                names = ('served_fraction',)
            return Found('property', many=many, name=name, of=found) if name in names else None
        if kind == 'leg':
            return Found('property', many=many, name=name, of=found) if name in LEG_VIEW_PROPERTIES else None
        if kind == 'event':
            return Found('occurrence', found.part, found.owner, True) if name == 'occurrences' else None
        if kind == 'occurrence':
            for part in (*found.part.params, *found.part.locals):
                if part.name == name:
                    kind = 'value' if isinstance(part, p.Value) else 'flow'
                    return Found(kind, part, found.part, many)
            if name in p.OCCURRENCE_PROPERTIES:
                return Found('property', many=many, name=name, of=found)
            return None
        if kind == 'solver':
            for unknown in found.part.unknowns:
                if unknown.name == name:
                    return Found('unknown', unknown, found.part, many)
            return None
        return None

    def occurrence_event(self, value_type):
        """(template, event) that an `OccurrenceType` names, or None."""
        template = self.templates.get(value_type.template)
        event = template.part(value_type.event) if template is not None else None
        return (template, event) if isinstance(event, p.Event) else None

    def fixed_test(self, test, scope, where):
        """A member filter can read what is fixed for the run (`fixed`: a member, its inputs and its
        links), and what is fixed for the life of its member: a flow's ends, an occurrence's start
        arguments and its start time."""
        for name, read in test.reads:
            if not isinstance(read, Path) or read.start != ITEM:
                continue
            found = self.paths.found(read, scope)
            if found is None or fixed(found):
                continue
            if found.kind == 'value':
                settled = isinstance(found.owner, p.Event) and found.part in found.owner.params
            else:
                settled = found.kind == 'property' and (
                    found.name in FIXED_PROPERTIES
                    or (found.name == 'started' and found.of.kind == 'occurrence')
                )
            if not settled:
                flows = scope.item is not None and scope.item.kind == 'flow'
                self.fail(*_at(where, live_in_where(name, flows)))

    def flow_ends(self, test, scope, where):
        """The test of a where over flows compares an end of its member (`item.source`, `item.sink`) by
        `==` or `!=` with the other end or with a stored number, which each flow answers by identity
        (spec, "Endpoints")."""

        def end(node):
            read = test.read(node.name) if isinstance(node, nodes.Ref) else None
            return isinstance(read, Path) and read.start == ITEM and read.steps in (('source',), ('sink',))

        def compared(node):
            if isinstance(node, nodes.Compare) and any(end(part) for part in node.operands):
                if list(node.ops) not in (['eq'], ['ne']) or not all(
                    isinstance(part, nodes.Ref) for part in node.operands
                ):
                    self.fail('type', where, f'{nodes.notation(node)}: {ENDS_COMPARED}')
                    return
                for part in node.operands:
                    read = None if end(part) else test.read(part.name)
                    found = self.paths.found(read, scope) if isinstance(read, Path) else None
                    if read is not None and not (
                        found is not None
                        and found.kind == 'value'
                        and found.part.kind == p.STATE
                        and isinstance(found.part.type, p.Number)
                    ):
                        self.fail('type', where, f'`{quoted(read)}` beside an end of a flow: {ENDS_COMPARED}')
            elif end(node):
                self.fail('type', where, f'`{quoted(test.read(node.name))}` alone: {ENDS_COMPARED}')
            else:
                for child in node.children:
                    compared(child)

        compared(test.node)

    def check_expr(self, expression, scope, where, retained=None):
        """Check an expression: its names, its constants, its units and each of its reads."""
        if expression is None:
            return
        if not isinstance(expression, Expr):
            self.fail('kind', where, f'an expression is expected, not {type(expression).__name__}')
            return
        named = {name for name, _ in expression.reads}
        if nodes.names(expression.node) != named:
            loose = sorted(nodes.names(expression.node) ^ named)
            self.fail('unbound_symbol', where, f'names without their reads: {", ".join(loose)}')
        for node in nodes.walk(expression.node):
            if isinstance(node, nodes.Const) and node.value is None:
                self.fail('none_value', where, 'a constant None: the language has no none value')
            if isinstance(node, nodes.Call) and node.function == 'q' and len(node.args) == 2:
                unit = node.args[1]
                if isinstance(unit, nodes.Const) and isinstance(unit.value, str):
                    self.unit(unit.value, where)
        for _, read in expression.reads:
            self.check_read(read, scope, where, retained)

    def check_read(self, read, scope, where, retained):
        if isinstance(read, Time):
            return
        if isinstance(read, Path):
            self.resolve(read, scope, where, retained)
        elif isinstance(read, EnumValue):
            self.enum_member(read.enum, read.member, where)
        elif isinstance(read, Reduce):
            if read.op not in REDUCTIONS:
                self.fail('kind', where, f'no reduction {read.op!r}')
            self.collection(read.source, scope, where, retained)
        elif isinstance(read, Draw):
            if retained:
                self.fail(
                    'formula_draws',
                    where,
                    f'{retained} is read again, and a read never draws: store `{quoted(read)}` in a local',
                )
            self.drawn(read.source, scope, where)
        elif isinstance(read, Since):
            found = self.resolve(read.event, scope, where, retained)
            if found is not None and (found.kind != 'event' or found.many):
                self.fail('kind', where, f'`{quoted(read.event)}` is no event')
        elif isinstance(read, Elapsed):
            found = self.resolve(read.value, scope, where, retained)
            if found is not None and found.kind != 'value':
                self.fail('kind', where, f'`{quoted(read.value)}` is no value')
        else:
            self.fail('kind', where, f'no read: {type(read).__name__}')

    def drawn(self, source, scope, where):
        """The source of a draw: a distribution, or a value that holds one."""
        if isinstance(source, Distribution):
            self.distribution(source, where)
            return
        found = self.resolve(source, scope, where)
        if found is not None and not (
            found.kind == 'value' and isinstance(found.part.type, p.DistributionType) and not found.many
        ):
            self.fail('distribution', where, f'`{quoted(source)}` holds no distribution')

    def distribution(self, item, where, expected=None):
        counts = FAMILIES.get(item.family)
        if counts is None:
            self.fail('distribution', where, f'no family of distributions {item.family!r}')
        elif item.family == 'categorical':
            if not item.outcomes or len(item.outcomes) != len(item.params):
                self.fail('distribution', where, 'a categorical needs one weight for each outcome')
            refusal = categorical_weights(item.params, item.outcomes)
            if refusal is not None:
                self.fail(*_at(where, refusal))
            for outcome in item.outcomes:
                self.enum_member(item.enum, outcome, where)
        elif len(item.params) not in counts:
            self.fail(
                'distribution', where, f'{item.family} takes {" or ".join(map(str, counts))} parameters'
            )
        elif item.family in DISTRIBUTION_PARAMETERS and not all(_number(each) for each in item.params):
            self.fail(*_at(where, numbers_in_place(item.family)))
        elif item.family in DISTRIBUTION_PARAMETERS:
            refusal = parameter_rule(item.family, item.params, quoted(item))
            if refusal is not None:
                self.fail(*_at(where, refusal))
        if item.family != 'categorical':
            self.unit(item.unit, where)

        if isinstance(expected, p.DistributionType):
            if item.family == 'categorical':
                if expected.of != p.EnumType(item.enum):
                    self.fail('type', where, f'expected {expected.of}, but the categorical gives {item.enum}')
            elif not isinstance(expected.of, p.Number):
                self.fail('type', where, f'expected {expected.of}, but {item.family} gives numbers')
            else:
                actual = self.unit(item.unit, where)
                target = self.unit(expected.of.unit, where)
                if actual is not None and target is not None and not actual.compatible(target):
                    self.fail('unit', where, f'expected a distribution in {target.name}, not {actual.name}')

    def enum_member(self, enum, member, where):
        try:
            members = self.program.enum(enum).members
        except KeyError:
            self.fail('enum_member', where, f'no enum {enum!r}')
            return
        if member not in members:
            self.fail(*_at(where, not_member(member, enum, members)))

    def unit(self, name, where):
        try:
            return self.program.unit(name)
        except KeyError:
            self.fail('unknown_unit', where, f'no unit {name!r} in the program')
            return None

    def domain(self, kind):
        """A program type in the unit algebra of `core.units`, by which the checker types expressions: a
        number has the dimension of its unit, and each other type is a kind of its own."""
        if isinstance(kind, p.Number):
            return units.Unit(self.program.unit(kind.unit).dimension)
        if kind == p.BOOL:
            return units.BOOLEAN
        if kind == p.TEXT:
            return units.STRING
        if isinstance(kind, p.DistributionType):
            outcome = self.domain(kind.of)
            return units.Unit(outcome.dimensions, kind=f'distribution of {outcome.kind}')
        if isinstance(kind, p.EnumType):
            return units.Unit(kind=f'enum {kind.enum}')
        if isinstance(kind, p.EntityType):
            return units.Unit(kind=f'entity of {kind.template}')
        if isinstance(kind, p.CollectionType):
            return units.Unit(kind=f'collection of {kind.template}')
        if isinstance(kind, p.OccurrenceType):
            return units.Unit(kind=f'occurrence of {kind.template}.{kind.event}')
        return units.Unit(kind=str(kind))

    def result_domain(self, found):
        """The type of one resolved path or of one element in a reduction."""
        if found.kind in ('value', 'unknown'):
            return self.domain(found.part.type)
        if found.kind == 'member':
            return self.domain(p.EntityType(found.part.name))
        if found.kind == 'occurrence':
            return self.domain(p.OccurrenceType(found.owner.name, found.part.name))
        if found.kind == 'property':
            parent = found.of
            if found.name in ('mean', 'std'):
                return self.domain(parent.part.type.of)
            if found.name in ('started', 'done', 'active'):
                return units.Unit((('time', 1),)) if found.name == 'started' else units.BOOLEAN
            if found.name == 'served_fraction':
                return units.NUMBER
            if found.name in FIXED_PROPERTIES and parent.part is not None:
                side = found.name
                if parent.kind == 'leg' and parent.name == 'backward':
                    side = 'sink' if side == 'source' else 'source'
                if isinstance(getattr(parent.part, side), Path):
                    # A flow has the unit of either store per hour (checked by rate_unit).
                    return self.domain(p.Number(parent.part.unit)).multiply(units.Unit((('time', 1),)))
                raise KeyError(f'{found.name} is SOURCE or SINK')  # refused at its step (`stepped`)
            if found.name in ('actual_rate', 'request', 'capacity'):
                if parent.part is None:
                    parent = parent.of  # any connection of this endpoint
                if parent.kind == 'endpoint':
                    return self.domain(parent.part.type).multiply(units.Unit((('time', 1),)), divide=True)
                return self.domain(p.Number(parent.part.unit))
        raise units.ExpressionError(_no_value(found))

    def named_domain(self, found):
        """The domain of a read of what a path names: a collection or a projection over one by the kind
        of its members, and anything else by its type (`result_domain`)."""
        if found.many and found.kind == 'member':
            if found.part is None:
                return units.Unit(kind='untyped collection')
            return self.domain(p.CollectionType(found.part.name))
        value = self.result_domain(found)
        return units.Unit(value.dimensions, kind=f'projection of {value.kind}') if found.many else value


# ---- the paths of a program, resolved ---------------------------------------------------------------


@dataclass(frozen=True, eq=False)
class Resolved:
    """A path resolved in a scope (`Paths.of`). `chain` holds what its start and each of its steps
    name, a `Found` each, with None from the part that names nothing on; `found` is what the path
    names. `domain` is the type and unit of a read of it (`Resolver.named_domain`), None for what
    gives an expression no value (a flow, an event, an endpoint, a solver, a type whose unit the
    program lacks). `fixed` says that it is fixed for the run: it names what `fixed` says is fixed,
    through no occurrences of an event (a start adds one), and its start selects it by what is
    fixed: each lookup by a fixed key, each source of a collection, and an input of a solver by its
    source, each so."""

    chain: tuple
    fixed: bool
    domain: units.Unit | None

    @property
    def found(self):
        """What the path names, or None."""
        return self.chain[-1]


class Paths:
    """The paths of one program resolved (`resolved(program)`): each path in each scope once, by the
    checker's resolver (`Resolver.chain`), with its domain and its fixedness (`Resolved`). A path is
    known by its value and a scope by its parts, so equal paths of one scope share one entry."""

    def __init__(self, program):
        self.program = program
        self.resolver = Resolver(program, paths=self)
        self._resolved = {}

    @cached_property
    def statements(self):
        return _Statements(self.program)

    @cached_property
    def definitions(self):
        """Every possible definition in its declaration scope, including every branch."""
        return tuple((statement, scope) for statement, scope in self.statements.scoped if defines(statement))

    def of(self, path, scope):
        """A path resolved in a scope (`Resolved`), found once."""
        key = (path, _scope_key(scope))
        found = self._resolved.get(key)
        if found is None:
            chain = self.resolver.chain(path, scope)
            last = chain[-1]
            named = last is not None and fixed(last) and self._steady(path, scope, chain)
            found = self._resolved[key] = Resolved(chain, named, self._domain(last))
        return found

    def found(self, path, scope):
        """What a path names in a scope (`Found`), or None."""
        return self.of(path, scope).found

    def bare(self, name, scope):
        """What a bare name declares in a scope (`Resolver.bare`)."""
        return self.resolver.bare(name, scope)

    def step(self, found, name):
        """What one step names from what a path named (`Resolver.step`), or None."""
        return self.resolver.step(found, name)

    def fixed_reads(self, expression, scope):
        """Whether each read of an expression is fixed for the run: a member of an enum, or a path that
        is (`Resolved.fixed`)."""
        return all(
            isinstance(read, EnumValue) or (isinstance(read, Path) and self.of(read, scope).fixed)
            for _, read in expression.reads
        )

    def _domain(self, found):
        if found is None:
            return None
        try:
            return self.resolver.named_domain(found)
        except (KeyError, units.ExpressionError):
            return None

    def fixed_selector(self, start, scope, found, keys):
        """Whether a filter or the effective key of a lookup is fixed. A projection without a
        lookup uses the members regardless of the keys a `by` would give them."""
        if found is None:
            return False
        item = dataclasses.replace(found, many=False)
        if isinstance(start, Where):
            return self.fixed_reads(start.test, dataclasses.replace(scope, item=item))
        if isinstance(start, By) and keys:
            field = self.step(item, start.key)
            return field is not None and fixed(field)
        return True

    def _steady(self, path, scope, chain, keys=False):
        """Whether a path selects what it names by what is fixed for the run (`Resolved.fixed`)."""
        for each in chain:
            if each is None:
                continue
            if each.kind == 'occurrence' and each.many:
                return False
            # The binding of a named collection can differ by member. Only the walk
            # on the actual member (Proofs._points) can follow its keys and filters.
            if each.kind == 'value' and each.part.kind == p.COLLECTION:
                return False
        start, sources = path.start, ()
        if isinstance(start, Lookup):
            if not self.fixed_reads(start.key, scope):
                return False
            keys = True
            sources = ((start.source, scope),)
        elif isinstance(start, (Where, By)):
            if not self.fixed_selector(start, scope, chain[0], keys):
                return False
            if isinstance(start, By):
                keys = False
            sources = ((start.source, scope),)
        elif isinstance(start, Literal):
            sources = tuple((item, scope) for item in start.items)
        elif isinstance(start, Local):
            bound = self.resolver.bare(start.name, scope)
            if bound is not None and bound.kind == 'input':
                sources = ((bound.part.source, Scope(scope.template)),)
        return all(
            self._steady(source, inner, self.of(source, inner).chain, keys) for source, inner in sources
        )


def _scope_key(scope):
    """A scope by the identity of its parts, which its program holds."""
    return (id(scope.template), id(scope.event), id(scope.trigger), id(scope.solver), _found_key(scope.item))


def _found_key(found):
    if found is None:
        return None
    return (found.kind, id(found.part), id(found.owner), found.many, found.name, _found_key(found.of))


# The paths resolved of the last programs that asked, by the program itself: the checker, the proofs
# and the setup's reports of one program read one table. The program is held with its table, so that
# no other object can take its place in the memory.
_PROGRAMS = 8
_programs = OrderedDict()


def resolved(program):
    """The paths of a program resolved (`Paths`), made once for each of the last programs that asked:
    the one interface by which a reader of a program learns what each of its paths names."""
    kept = _programs.get(id(program))
    if kept is None or kept[0] is not program:
        kept = _programs[id(program)] = (program, Paths(program))
        while len(_programs) > _PROGRAMS:
            _programs.popitem(last=False)
    _programs.move_to_end(id(program))
    return kept[1]


# ---- the rules of distributions ------------------------------------------------------------------

# The parameters of each family of numbers in their order (spec, "Distributions"), for its rule
# (`distribution_rule`).
DISTRIBUTION_PARAMETERS = {
    'uniform': ('min', 'max'),
    'triangular': ('min', 'mode', 'max'),
    'pert': ('min', 'mode', 'max'),
    'loguniform': ('min', 'max'),
    'normal': ('mean', 'sd', 'min', 'max'),
    'lognormal': ('median', 'gsd', 'min', 'max'),
}


def distribution_rule(family, params):
    """What the parameters of a distribution of numbers break of its family's rule, as the words that
    follow `needs` in its refusal, or None when they hold it. The parameters are in one unit (a
    lognormal's gsd is plain), so `uniform(1 day, 20 h)` compares 24 h with 20 h. The rules are those
    by which the engine draws (`napkin.distributions`): a bounded normal or lognormal keeps some
    probability between its bounds, or no draw has a meaning. Each parameter is read exactly
    (`rational`), so `triangular(0.1 h, 6 min, 1 h)` has its mode at its minimum."""
    a = dict(zip(DISTRIBUTION_PARAMETERS[family], map(units.rational, params)))
    rule = _parameter_rule(family, a)
    if rule is not None or family == 'uniform':
        return rule
    # These families divide by their spread, or take a logarithm, at execution precision.
    # Two distinct authored values can round to the same float, or a positive value to zero.
    rounded = {name: float(value) for name, value in a.items()}
    rule = _parameter_rule(family, rounded)
    if rule is not None:
        return f'{rule} at execution precision'
    if family not in ('normal', 'lognormal') or 'min' not in a:
        return None
    if family == 'normal':
        low, high = ((rounded[end] - rounded['mean']) / rounded['sd'] for end in ('min', 'max'))
    else:
        spread, centre = math.log(rounded['gsd']), math.log(rounded['median'])
        low = (math.log(rounded['min']) - centre) / spread if rounded['min'] > 0 else -math.inf
        high = (math.log(rounded['max']) - centre) / spread
    return None if _mass(low, high) > 0 else 'bounds that hold some probability'


def _parameter_rule(family, a):
    """The order and sign requirements of a distribution in one unit."""
    if family == 'uniform':
        return None if a['min'] < a['max'] else 'min below max'
    if family in ('triangular', 'pert'):
        held = a['min'] <= a['mode'] <= a['max'] and a['min'] < a['max']
        return None if held else 'min <= mode <= max, with min below max'
    if family == 'loguniform':
        return None if 0 < a['min'] < a['max'] else '0 < min < max'
    if family == 'normal':
        if a['sd'] <= 0:
            return 'sd above 0'
        if 'min' in a and a['min'] >= a['max']:
            return 'min below max'
    else:
        if a['median'] <= 0:
            return 'median above 0'
        if a['gsd'] <= 1:
            return 'gsd above 1'
        if 'min' in a and not 0 <= a['min'] < a['max']:
            return '0 <= min < max'
    return None


def _mass(low, high):
    """The probability of a standard normal between two bounds, from its smaller tail, as the engine
    reckons it (`napkin.distributions`): 0 when it underflows."""
    root = math.sqrt(2)
    if low > 0:
        return (math.erfc(low / root) - math.erfc(high / root)) / 2
    return (math.erfc(-high / root) - math.erfc(-low / root)) / 2


# ---- the refusals of the parts of a solver ----------------------------------------------------------

# The code and the words of each refusal of an unknown, a `solve_for` entry or an input of a solver,
# which both front ends give (`solver_part`): `semantic.py` for a model text, `_Checker.solver` and
# `build.given` for a program. A solver chooses numbers: a yes/no or a member of an enum (`kind`)
# that it would choose is a yes-or-no problem. A leg follows its route's rate or its flow's fraction,
# and an endpoint's total its flows. An input follows a path, so a calculation goes in a formula.
SOLVER_PARTS = {
    'chosen': (
        'nonlinear',
        '{subject} is {kind}: a solver chooses numbers, and a yes-or-no problem is left out of the language',
    ),
    'number': ('type', 'the unknown {name} is a number: declare it with a unit or as a plain number'),
    'route_leg': ('solve_for', "{entry} follows its route's one signed rate: name {parent}.actual_rate"),
    'leg': (
        'solve_for',
        '{entry} is a leg, served at the fraction of its flow: name {parent}.served_fraction',
    ),
    'endpoint': (
        'solve_for',
        '{entry} is the total of an endpoint, which follows its flows: name the actual_rate of each flow',
    ),
    'event_flow': (
        'solve_for',
        '{entry} is of a flow of an event, which begins and ends with an occurrence: a solver determines '
        'the flows of entities',
    ),
    'determined': (
        'solve_for',
        'a solver cannot determine {entry}: name a stored number, the actual_rate of a flow or a route, '
        'or a served_fraction',
    ),
    'calculation': (
        'solver_input',
        'the input {name} names a value, a flow, a member or a collection by its path: put a calculation '
        'in a formula of the entity, and name the formula',
    ),
    'time': ('solver_input', 'the input {name} names the time, which a solver reads as t'),
}


def solver_part(rule, **places):
    """The code and the message of the refusal `rule` of a part of a solver (`SOLVER_PARTS`)."""
    code, words = SOLVER_PARTS[rule]
    return code, words.format(**places)


def chosen_kind(enum=None):
    """The `kind` of the refusal `chosen`: a yes/no, or a member of the enum named `enum`."""
    return 'a yes/no' if enum is None else f'a member of {enum}'


# ---- the rules that the analysis of a model text also applies ---------------------------------------
# Each gives the code and the words of a refusal. The checker refuses a program by them, and
# `model/semantic.py` a model text where it must refuse before the program exists, at the line and
# the column of the text that breaks the rule (docs/compiler.md, "One set of rules").


def _at(part, refusal):
    """The arguments of a diagnostic (code, part, message) of a refusal (code, message) at a part."""
    code, message = refusal
    return code, part, message


def exact_text(number):
    """A number for a message: an exact terminating decimal, otherwise its fraction."""
    number = Fraction(number)
    denominator = number.denominator
    if denominator == 1:
        return str(number.numerator)
    twos = (denominator & -denominator).bit_length() - 1
    remaining = denominator >> twos
    fives = 0
    while remaining % 5 == 0:
        remaining //= 5
        fives += 1
    if remaining != 1:
        return str(number)
    places = max(twos, fives)
    coefficient = number.numerator * (10**places // denominator)
    return str(Decimal(f'{coefficient}e-{places}'))


def fixed_end(target):
    """An assignment to an end of a flow (`f.source`, `f.sink`), which is fixed for the run. The text
    reads an end as the store at that end, so its analysis refuses the target as it is written."""
    return (
        'fixed_write',
        f'`{target}` is the store at an end of a flow, and the ends of a flow are fixed for the run: '
        'assign to the store by its own path',
    )


def no_store(what, end, template=None, projection=False):
    """An end of a flow (`what`) that is no stored number: a projection over a collection
    (`projection`), a name that the members of `template` do not have, or what is no stored number.
    The rates of a flow are the unit of its ends per time, so the analysis refuses an end that is no
    number before the program exists."""
    if projection:
        return 'flow_end', f'{what}, `{end}`, is a projection: an end of a flow is one stored number'
    if template is not None:
        return 'flow_end', f'{what}, `{end}`, is no stored number of {template}'
    return 'flow_end', f'{what}, `{end}`, is no stored number: a flow ends at a stored value, SOURCE or SINK'


# What a parameter of an event is, at an end of a flow or of a move (D13).
_VALUE_COPY = (
    'a value copy that holds no stock: an event that takes from a store takes its entity, as '
    '`source: Tank`, and uses `source.water` (D13)'
)


def parameter_end(what, end):
    """An end of a flow or of a move that is a parameter of an event: a value copy, which holds no
    stock."""
    return 'parameter_end', f'{what}, `{end}`, is a parameter, {_VALUE_COPY}'


def move_end(side, end, named, parameter=False):
    """An end of a move that is no stored number (`side`: a move takes `from` one store and gives
    `to` the other): `named` says what the path `end` names, in the words of the front end that
    refuses it (its unit, a yes/no, a member, a projection, a flow, an event). The amount of a move
    takes its unit from the stores, so the analysis refuses such an end before the program exists,
    a parameter of the event too (`parameter`), with the code of the checker's rule (`parameter_end`)."""
    verb = 'takes from' if side == 'from' else 'gives to'
    code = 'parameter_end' if parameter else 'move_end'
    if parameter:
        named = f'a parameter, {_VALUE_COPY}'
    return code, f'a move {verb} a stored number, and `{end}` is {named}'


def move_units(source, destination):
    """A move between two stores of two dimensions (their units, `source` and `destination`): a move
    takes its amount from one store and gives it to the other, so both hold one dimension, in one
    unit or in two. The analysis of a model text types the amount by the stores, so it refuses the
    move before the program exists."""
    return 'unit', f'a move joins two stores of one dimension: {source} and {destination}'


def no_endpoint(path, name):
    """The outflow or the inflow of a value that is no stored number."""
    return 'flow_end', f'`{path}`: {name} is no stored number: a store has an outflow and an inflow'


def declared_twice(what, name, first=''):
    """A name declared twice where it names one part (`what`: a part of a template, a leg of a flow,
    a parameter or a local of an event, a capture, a name of a solver). The analysis refuses the
    second before the program exists, since two parts of one path are no program, and names the line
    of the first (`first`)."""
    after = f'; the first is {first}' if first else ''
    return 'duplicate_name', f'{what} is declared twice: {name}{after}'


def route_claim(item):
    """An item of a priority (`item`, as it is written) that is a reversible route, which is no claim
    at one endpoint. The analysis refuses each item of a priority at the item, inside its line."""
    return (
        'priority_item',
        f'`{item}` is a reversible route, which is no claim at one endpoint: name its leg in the '
        'direction of this endpoint, as `link.forward` or `link.backward`',
    )


def legs_claim(item):
    """An item of a priority (`item`, as it is written) that is a flow with legs, which is no claim at
    one endpoint."""
    return (
        'priority_item',
        f'`{item}` is a flow with legs, which is no claim at one endpoint: name its leg at this '
        'endpoint, as `restore.labor`',
    )


def no_claim(named):
    """An item of a priority that is no flow, a leg or a projection of either (`named`: what it names,
    in words: the type of a value, an endpoint's collection of flows, an item as it is written)."""
    return (
        'priority_item',
        f'priority(...) ranks flows, or a projection of flows (`customers.by(rank).delivery`), not {named}',
    )


def claimed_twice():
    """A priority that names one flow twice."""
    return 'priority_item', 'priority(...) names each flow once'


def no_value(name, local=False):
    """A value with no starting value (D4): one that an annotation declares (an entity's value, whose
    only member is the entity, which the analysis refuses at the value's line), or a local of an
    event (`local`), which has its starting value."""
    if local:
        return (
            'no_value',
            f'{name} is a local of an event, which has its starting value: {name}: type = value',
        )
    return 'no_value', f'{name} has no starting value: an annotation gives no value (D4)'


def member_no_value(member, name, template):
    """A member (`member`) that gives no value `name`, which its template leaves without one. The
    analysis refuses it at the member, at its line with no column."""
    return 'no_value', f'{member} gives no {name}, which {template} leaves without a value'


def link_unset(member, name):
    """A member (`member`) that sets no link `name`, since there is no none value. The analysis
    refuses it at the member, at its line with no column."""
    return 'link_unset', f'{member} sets no {name}: a link names a member, and there is no none value'


def reversed_interval(what, ends=()):
    """An interval whose two ends, fixed when the model compiles, are reversed (`what`: the range of a
    value, the domain of an unknown, the interval of a test; `ends`: the two ends as the text writes
    them). The analysis refuses it at the interval, inside its line."""
    shown = f': [{ends[0]}, {ends[1]}]' if ends else ''
    return 'range', f'{what} is reversed{shown}'


def outside_range(value, side, name):
    """A value fixed when the model compiles (`value`, as it is written) above or below (`side`) the
    range of the value `name`. The analysis refuses one that it places inside a line: a member's own
    value, a cell, the constant of an option, the starting value of an unknown."""
    return 'range', f'{value} is {side} the range of {name}'


def unitless_rate(flow, source, sink):
    """A flow (`flow`, from `source` to `sink`, as written) whose rates have no unit: no end is a store
    and no setting is written with its unit. The analysis gives a flow the type of its rates, so it
    refuses one with none."""
    return 'flow_units', f'flow {flow}: {source} -> {sink} needs a rate written with its unit'


def not_member(member, enum, members, value=None):
    """A member that its enum does not have (`enum`, as the program names it: as `enum[OPEN, CLOSED]`,
    or by another name, which the message follows with its `members`), or that a cell of the value
    `value` names. The analysis refuses one at the member inside its line, and adds the members that
    it is close to."""
    shown = str(enum) if str(enum).startswith('enum[') else f'{enum} ({", ".join(members)})'
    if value is not None:
        return 'enum_member', f'{value} is {shown}, and {member!r} is no member of it'
    return 'enum_member', f'{member} is not a member of {shown}'


def literal_item(item):
    """An item of a collection literal (`<a, b>`, `item` as it is written) that is no member."""
    return 'collection', f'`{item}` in a literal is no member'


def literal_templates(templates):
    """A collection literal whose members are of two templates or more."""
    return 'collection', f'a literal of two templates: {", ".join(sorted(templates))}'


def literal_twice():
    """A collection literal that names a member twice."""
    return 'duplicate_literal', 'a literal names a member twice'


def no_collection(path, named, operation=''):
    """What a filter, a key, a selection or a reduction (`operation`, as `.where(...)`) takes as its
    collection (`path`, as it is written) and is none, but `named` (what it names, in words)."""
    takes = f': {operation} takes a collection of members' if operation else ''
    return 'collection', f'`{path}` is {named}, which is no collection{takes}'


def nested_collection(path, name):
    """A projection (`path`, as it is written) of a part `name` that is a collection on each member."""
    return (
        'collection',
        f'`{path}`: {name} is a collection on each member, and a projection of collections is no '
        'collection: reduce it on the member, then reduce that value',
    )


def live_in_where(name, flows=False):
    """A read (`name`, as the test writes it) of what is live in the test of a where, which tests what
    is fixed for each member; a where over flows (`flows`) compares their ends. The analysis refuses
    one at the read inside its line."""
    if flows:
        advice = 'a where over flows compares their ends, as `sink == clinic.water`'
    else:
        advice = 'for a live test, put a yes/no formula on the member and reduce it'
    return 'where_live', f'where tests what is fixed for each member, and `{name}` is not: {advice}'


def values_cycle(chain):
    """Values whose starting values read each other (`chain`: their names, the first again at the
    end), which have no order."""
    return 'cycle', f'{" reads ".join(chain)}: the values on a cycle have no order'


def start_arguments(event, params, given):
    """A start of an event (`event`, its path) with another number of arguments (`given`) than the
    event's parameters (`params`, their names)."""
    wanted = f'{len(params)} argument{"" if len(params) == 1 else "s"} ({", ".join(params) or "none"})'
    return 'arguments', f'{event} takes {wanted}, not {given}'


def numbers_in_place(family, outcome=None):
    """A distribution whose parameters are not all numbers written in place (`outcome`: the outcome of
    a categorical whose weight is none): the program holds them as numbers, and an input that holds
    a distribution is what a run changes (D2)."""
    if outcome is not None:
        return 'distribution', f'the weight of {outcome} is a plain number written in place'
    return (
        'distribution',
        f'the parameters of {family} are numbers written in place, as `uniform(1 h, 3 h)`: an input '
        'that holds a distribution is what a run changes (D2)',
    )


def categorical_weights(weights, outcomes):
    """The rule of the weights of a categorical (of its `outcomes`, in their order): none is negative
    and not all are zero, as a run holds them too (a weight too small for a float draws as zero). The
    refusal, or None when they hold it."""
    for index, weight in enumerate(weights):
        if weight < 0:
            outcome = outcomes[index] if index < len(outcomes) else f'outcome {index + 1}'
            return (
                'distribution',
                f'the weight of {outcome} is below zero: the weights of a categorical are nonnegative, '
                'not all zero',
            )
    if not any(weights):
        return 'distribution', 'the weights of a categorical are nonnegative, not all zero'
    if all(_drawn_as_zero(weight) for weight in weights):
        return 'distribution', 'the weights of a categorical are all zero at execution precision'
    return None


def _drawn_as_zero(weight):
    try:
        return float(weight) == 0
    except OverflowError:
        return False


def parameter_rule(family, params, written):
    """The refusal of the parameters of a distribution of numbers (`written`, as the text writes it)
    that break its family's rule (`distribution_rule`), or None when they hold it."""
    broken = distribution_rule(family, params)
    if broken is None:
        return None
    names = ', '.join(DISTRIBUTION_PARAMETERS[family][: len(params)])
    return 'distribution', f'{written}: {family}({names}) needs {broken}'


class _Checker(Resolver):
    """The checks of `check`, over every part of one program, with the writers of each value."""

    def __init__(self, program, selected=None):
        self.selected = selected
        self.diagnostics = []
        super().__init__(
            program, lambda code, part, message: self.diagnostics.append(Diagnostic(code, part, message))
        )
        self.literals = Literals(
            node_parts, lambda unit: program.unit(unit).scale, Numerics().comparison_factor
        )
        self.solved = {}  # the key of a value or a rate -> the origins of the solvers that set it
        self.assigned = {}  # the key of a value -> the origins of the statements that assign it
        self.ends = {}  # the key of a store -> the origins of the flows and moves that name it

    def run(self):
        program = self.program
        self.unique([u.name for u in program.units], 'units', 'a unit')
        self.unique([e.name for e in program.enums], 'enums', 'an enum')
        self.unique([t.name for t in program.templates], 'templates', 'a template')
        self.unique([m.id for t in program.templates for m in t.members], 'members', 'a member id')
        for unit in program.units:
            if unit.scale <= 0:
                self.fail('unknown_unit', unit.name, f'the unit {unit.name!r} has no positive scale')
        root = Scope()
        self.unique([v.name for v in program.root], 'root', 'a root value')
        for value in program.root:
            self.value(value, root, members=None)
        for template in program.templates:
            self.template(template)
        for statement in program.setup:
            self.statement(statement, root)
        for check in program.asserts:
            self.check_expr(check.test, root, check.origin, 'an assertion')
            self.typed(check.test, root, check.origin, units.BOOLEAN, 'an assertion')
        self.writers()
        if not self.diagnostics:
            self.cycles()
        return tuple(self.diagnostics)

    def unique(self, names, where, what):
        twice = sorted(name for name, count in Counter(names).items() if count > 1)
        for name in twice:
            self.fail(*_at(where, declared_twice(what, name)))

    # ---- templates and their members ---------------------------------------------------------------

    def template(self, template):
        scope = Scope(template)
        names = [
            part.name
            for group in (template.values, template.flows, template.events, template.solvers)
            for part in group
        ]
        self.unique(names, template.origin, f'a part of {template.name}')
        for value in template.values:
            self.value(value, scope, template.members)
        for flow in template.flows:
            self.flow(flow, scope)
        for event in template.events:
            self.event(event, template)
        for solver in template.solvers:
            self.solver(solver, template)
        if template.status is not None:
            self.status(template.status, scope)
        for check in template.asserts:
            self.check_expr(check.test, scope, check.origin, 'an assertion')
            self.typed(check.test, scope, check.origin, units.BOOLEAN, 'an assertion')
        for member in template.members:
            self.member(member, template)

    def member(self, member, template):
        for name, init in member.values:
            value = template.part(name)
            if not isinstance(value, p.Value):
                self.fail('unknown_name', member.id, f'{name!r} is no value of {template.name}')
            elif value.kind == p.LINK:
                self.fail('kind', member.id, f'the link {name!r} is set by its row, in links')
            else:
                self.init(value, init, Scope(template), member.id)
        for name, row in member.links:
            value = template.part(name)
            if not isinstance(value, p.Value) or value.kind != p.LINK:
                self.fail('unknown_name', member.id, f'{name!r} is no link of {template.name}')
                continue
            target = self.templates.get(entity_template(value.type))
            if target is not None and not 0 <= row < len(target.members):
                self.fail(
                    'link_unset',
                    member.id,
                    f'the link {name!r} names row {row} of {target.name}, which has none',
                )
        for value in template.values:
            if value.kind == p.LINK and member.link(value.name) is None:
                self.fail(*_at(member.id, link_unset(member.id, value.name)))
            elif value.kind != p.LINK and value.init is None and member.value(value.name) is None:
                self.fail(*_at(member.id, member_no_value(member.id, value.name, template.name)))

    # ---- values -------------------------------------------------------------------------------------

    def value(self, value, scope, members, parameter=False):
        """A value of a template (with its members), of the root (members None), or of an event."""
        where = value.origin
        prior = len(self.diagnostics)
        if value.kind not in p.KINDS:
            self.fail('kind', where, f'no kind of value {value.kind!r}')
            return
        self.type(value.type, where)
        number = isinstance(value.type, p.Number)
        if (value.lower is not None or value.upper is not None or value.scale is not None) and not number:
            self.fail('kind', where, f'a range or a scale on {value.name!r}, which is no number')
        if (value.outflow is not None or value.inflow is not None) and not (number and value.kind == p.STATE):
            self.fail('kind', where, f'endpoint settings on {value.name!r}, which is no stored number')
        if value.kind == p.LINK and not isinstance(value.type, p.EntityType):
            self.fail('kind', where, f'the link {value.name!r} names no template')
        if (
            isinstance(value.type, (p.EntityType, p.CollectionType))
            and not parameter
            and value.kind not in (p.LINK, p.COLLECTION)
        ):
            self.fail(
                'kind',
                where,
                f'{value.name!r} ({value.kind}) holds members of {value.type.template}: a link holds a member, '
                'and a collection its members',
            )
            return
        if isinstance(value.type, p.DistributionType) and value.kind not in (p.INPUT, p.DISTRIBUTION):
            self.fail(
                'kind',
                where,
                f'{value.name!r} ({value.kind}) holds a distribution: a distribution or an input holds one',
            )
            return
        if isinstance(value.type, p.OccurrenceType) and (
            scope.event is None or parameter or value.kind != p.STATE or members is not None
        ):
            self.fail(
                'kind', where, f'{value.name!r} refers to an occurrence: only a local of an event holds one'
            )
            return
        if parameter or value.kind == p.LINK:
            if value.init is not None:
                self.fail('kind', where, f'{value.name!r} takes its value from its argument or its row')
        elif value.init is None and members is None:
            self.fail(*_at(where, no_value(value.name, local=scope.event is not None)))
        elif value.init is not None:
            self.init(value, value.init, scope, where)
        for bound in (value.lower, value.upper, value.scale):
            self.check_expr(bound, scope, where)
            if number:
                self.typed(bound, scope, where, self.expected(value.type), f'the range of {value.name}')
        if number and len(self.diagnostics) == prior:
            self.closed_range(value)
        for endpoint in (value.outflow, value.inflow):
            if endpoint is not None:
                self.endpoint(endpoint, value, scope)

    def closed_range(self, value):
        """Check endpoints that authoring fixes, in the declared quantity's scale."""
        if value.lower is None or value.upper is None:
            return
        lo = self.literals.value(value.lower.node)
        hi = self.literals.value(value.upper.node)
        if not isinstance(lo, Fraction) or not isinstance(hi, Fraction):
            return
        floor = (
            self.program.unit(value.type.unit).scale
            if value.scale is None
            else self.literals.value(value.scale.node)
        )
        if isinstance(floor, Fraction) and self.literals.ordered('gt', lo, hi, floor=abs(floor)):
            self.fail(*_at(value.origin, reversed_interval(f'the range of {value.name}')))

    def init(self, value, init, scope, where):
        """An initializer of a value: its form must fit the value's kind."""
        expected = {
            p.FORMULA: (Formula,),
            p.COLLECTION: (Path,),
            p.DISTRIBUTION: (Distribution, Path),
            p.INPUT: (Distribution,) if isinstance(value.type, p.DistributionType) else (Expr,),
        }.get(value.kind, (Path,) if isinstance(value.type, p.OccurrenceType) else (Expr,))
        if not isinstance(init, expected):
            self.fail('kind', where, f'{value.name!r} ({value.kind}) cannot start from {type(init).__name__}')
            return
        if isinstance(value.type, p.OccurrenceType):
            found = self.resolve(init, scope, where)
            if found is not None and found.kind == 'value' and found.part.type == value.type:
                return  # another reference to an occurrence of the event
            event = self.occurrence_event(value.type)
            if found is not None and (
                found.kind != 'occurrence' or found.many or event is None or found.part != event[1]
            ):
                self.fail(
                    'kind',
                    where,
                    f'{value.name!r} refers to an occurrence of {value.type.template}.{value.type.event}: it starts '
                    f'from the path of one, not `{quoted(init)}`',
                )
            return
        if isinstance(init, Formula):
            self.check_expr(init.expr, scope, where, 'a formula')
            self.typed(init, scope, where, self.expected(value.type), f'the formula of {value.name}')
        elif isinstance(init, Distribution):
            self.distribution(init, where, value.type)
        elif isinstance(init, Path):
            if value.kind == p.COLLECTION:
                self.collection(init, scope, where, None)
            elif isinstance(value.type, p.DistributionType):
                self.drawn(init, scope, where)
            else:
                self.resolve(init, scope, where)
        else:
            self.check_expr(init, scope, where)
            self.typed(init, scope, where, self.expected(value.type), f'the initializer of {value.name}')
            if isinstance(value.type, p.Number) and (value.lower is not None or value.upper is not None):
                self.initial_range(value, init, where)

    def initial_range(self, value, init, where):
        """Check a fixed declaration or row in canonical units; live operands are checked by the run."""
        try:
            declared_unit = self.program.unit(value.type.unit)
        except KeyError:
            return  # The type checker reports the unknown unit.

        def exact(expr):
            if not isinstance(expr, Expr):  # none, or a record that `check_expr` refuses
                return None
            try:
                result = self.literals.value(expr.node)
            except (KeyError, ArithmeticError, ValueError):
                return None
            return result if isinstance(result, Fraction) else None

        low, high = exact(value.lower), exact(value.upper)
        source = drawn_distribution(init)
        if value.kind == p.INPUT and source is not None:
            ends = numeric_support(source.family, source.params)
            if ends is not None:
                unit = self.unit(source.unit, where)
                if unit is not None and not units.support_fits(ends, unit.scale, low, high):
                    shown = [exact_text(end) if isinstance(end, Fraction) else str(end) for end in ends]
                    self.fail(
                        'range',
                        where,
                        f'the range of {value.name} must hold the support of its distribution, '
                        f'[{shown[0]}, {shown[1]}] {source.unit}'.rstrip(),
                    )
            return
        at = exact(init)
        if at is not None:
            floor = declared_unit.scale if value.scale is None else exact(value.scale)
            side = outside_authored_range(Numerics().comparison_factor, at, low, high, floor)
            if side:
                self.fail(*_at(where, outside_range('the initial value', side, value.name)))

    def type(self, value_type, where):
        if isinstance(value_type, p.Number):
            self.unit(value_type.unit, where)
        elif isinstance(value_type, p.EnumType):
            if value_type.enum not in {enum.name for enum in self.program.enums}:
                self.fail('enum_member', where, f'no enum {value_type.enum!r}')
        elif isinstance(value_type, (p.EntityType, p.CollectionType)):
            if value_type.template not in self.templates:
                self.fail('unknown_name', where, f'no template {value_type.template!r}')
        elif isinstance(value_type, p.DistributionType):
            self.type(value_type.of, where)
        elif isinstance(value_type, p.OccurrenceType):
            if self.occurrence_event(value_type) is None:
                self.fail('unknown_name', where, f'no event {value_type.template}.{value_type.event}')
        elif not isinstance(value_type, (p.Bool, p.Text)):
            self.fail('kind', where, f'no type: {type(value_type).__name__}')

    def endpoint(self, endpoint, value, scope):
        where = endpoint.origin or value.origin
        rate = self.expected(value.type) if isinstance(value.type, p.Number) else None
        if rate is not None:
            rate = rate.multiply(TIME, divide=True)
        for name, setting in (('capacity', endpoint.capacity), ('request', endpoint.request)):
            place = f'{endpoint.origin}.{name}' if endpoint.origin else where
            self.setting(setting, scope, place, rate, f'the {name} of an endpoint of {value.name}')
        if isinstance(endpoint.allocation, p.Priority):
            side = 'source' if endpoint is value.outflow else 'sink'
            store = (owner_key(scope.event or scope.template), value.name)
            items = endpoint.allocation.items
            for item in items:
                self.priority_item(item, side, store, scope, where)
            if len(set(items)) < len(items):
                self.fail(*_at(where, claimed_twice()))
        elif not isinstance(endpoint.allocation, p.Proportional):
            self.fail('kind', where, 'an allocation is priority(...) or proportional()')

    def setting(self, setting, scope, where, rate=None, what=''):
        """A request or a capacity: captured once, or a live formula; a rate of the domain `rate`."""
        if isinstance(setting, Formula):
            self.check_expr(setting.expr, scope, where, 'a formula')
        else:
            self.check_expr(setting, scope, where)
        self.typed(setting, scope, where, rate, what)

    def priority_item(self, item, side, store, scope, where):
        """An item of a priority at an endpoint: a flow or a leg whose `side` is that store."""
        found = self.resolve(item, scope, where)
        if found is None:
            return
        if found.kind == 'leg':
            route = found.part
            end = route.source if (found.name == 'forward') == (side == 'source') else route.sink
            flow_owner = found.owner
        elif found.kind == 'flow' and found.part is not None and found.part.kind == p.DIRECTED:
            end, flow_owner = getattr(found.part, side), found.owner
        else:
            kind = found.part.kind if found.kind == 'flow' and found.part is not None else None
            if kind == p.REVERSIBLE:
                refusal = route_claim(quoted(item))
            elif kind == p.LEGS:
                refusal = legs_claim(quoted(item))
            else:
                refusal = no_claim(_what(found))
            self.fail(*_at(where, refusal))
            return
        if self.store_key(end, self.scope_of(flow_owner)) != store:
            self.fail('priority_item', where, f'`{quoted(item)}` is not at this endpoint')

    def scope_of(self, owner):
        """The scope of a template's or an event's own parts."""
        if isinstance(owner, p.Event):
            template = next((t for t in self.program.templates if owner in t.events), None)
            return Scope(template, owner)
        return Scope(owner if isinstance(owner, p.Template) else None)

    def store_key(self, end, scope):
        """(owner key, name) of the store that a flow's end names, or None; with no diagnostic."""
        if not isinstance(end, Path):
            return None
        found = self.paths.found(end, scope)
        if found is None or found.kind != 'value':
            return None
        return (owner_key(found.owner), found.part.name)

    # ---- flows ----------------------------------------------------------------------------------------

    def flow(self, flow, scope):
        where = flow.origin
        if flow.kind == p.LEGS:
            if (
                flow.source is not None
                or flow.sink is not None
                or flow.request is not None
                or flow.capacity is not None
                or not flow.legs
            ):
                self.fail('kind', where, 'a flow with legs has its legs and nothing else')
            self.unique([leg.name for leg in flow.legs], where, f'a leg of {flow.name}')
            for leg in flow.legs:
                if leg.name in LEGS_READ:
                    self.fail(
                        'reserved',
                        leg.origin,
                        f'a leg is not named {leg.name}: {flow.name}.{leg.name} reads the flow with legs',
                    )
                if leg.kind != p.DIRECTED:
                    self.fail('kind', leg.origin, 'a leg is a directed flow')
                self.flow(leg, scope)
            return
        if flow.kind not in (p.DIRECTED, p.REVERSIBLE) or flow.legs:
            self.fail('kind', where, f'no kind of flow {flow.kind!r}')
            return
        units = []
        for side, end in (('source', flow.source), ('sink', flow.sink)):
            if flow.kind == p.REVERSIBLE and isinstance(end, p.Outside):
                self.fail(
                    'route_end',
                    where,
                    f'a reversible route cannot end at {end.name}: both ends supply and receive',
                )
            elif isinstance(end, p.Outside):
                if end != (p.SOURCE if side == 'source' else p.SINK):
                    self.fail('flow_end', where, f'{end.name} cannot be the {side} of a flow')
            elif isinstance(end, Path):
                found = self.store(end, scope, where, f'the {side} of {flow.name!r}')
                if found is not None:
                    units.append(found.part.type.unit)
                    self.ends.setdefault((owner_key(found.owner), found.part.name), []).append(where)
            else:
                self.fail('flow_end', where, f'{flow.name!r} has no {side}')
        self.rate_unit(flow, units, where)
        rate = self.expected(p.Number(flow.unit)) if flow.unit else None
        for name, setting in (('request', flow.request), ('capacity', flow.capacity)):
            self.setting(setting, scope, f'{where}.{name}', rate, f'the {name} of {flow.name}')

    def store(self, end, scope, where, what, side=None):
        """The stored number that a path names, or None after a diagnostic: at an end of a flow
        (`what`), or of a move (`side`: a move takes `from` one store and gives `to` the other), a
        parameter of the event (`parameter_end`) or what is no stored number (`flow_end`,
        `move_end`)."""
        found = self.resolve(end, scope, where)
        if found is None:
            return None
        value = found.part if found.kind == 'value' else None
        if (
            value is not None
            and scope.event is not None
            and value in scope.event.params
            and found.owner is scope.event
        ):
            self.fail(*_at(where, parameter_end(what, quoted(end))))
            return None
        if value is None or found.many or value.kind != p.STATE or not isinstance(value.type, p.Number):
            if side is None:
                refusal = no_store(what, quoted(end), projection=found.many)
            else:
                refusal = move_end(side, quoted(end), _many_what(found))
            self.fail(*_at(where, refusal))
            return None
        return found

    def rate_unit(self, flow, units, where):
        """The unit of a flow's rates is its ends' unit per time; two ends have one dimension."""
        rate = self.unit(flow.unit, where) if flow.unit else None
        if not flow.unit:
            ends = [_written_end(end) for end in (flow.source, flow.sink)]
            self.fail(*_at(where, unitless_rate(flow.name, *ends)))
        stores = [self.unit(unit, where) for unit in units]
        stores = [unit for unit in stores if unit is not None]
        if len(stores) == 2 and not stores[0].compatible(stores[1]):
            self.fail('flow_units', where, f'the ends of {flow.name!r} are in {units[0]} and {units[1]}')
        if rate is not None and stores:
            per_time = dict(stores[0].dimension)
            per_time['time'] = per_time.get('time', 0) - 1
            if tuple(sorted((k, v) for k, v in per_time.items() if v)) != rate.dimension:
                self.fail(
                    'flow_units',
                    where,
                    f'the rates of {flow.name!r} in {flow.unit} are not {units[0]} per time',
                )

    # ---- events --------------------------------------------------------------------------------------

    def event(self, event, template):
        scope = Scope(template, event)
        names = [part.name for part in (*event.params, *event.locals)]
        self.unique(names, event.origin, f'a parameter or a local of {event.origin or event.name}')
        for part in (*event.params, *event.locals):
            if part.name in p.OCCURRENCE_PROPERTIES:
                self.fail('reserved', part.origin, f'{part.name!r} is a built-in field of an occurrence')
        for param in event.params:
            if param.kind not in (p.STATE, p.LINK):
                self.fail('kind', param.origin, f'the parameter {param.name!r} is a value or an entity')
            self.value(param, scope, None, parameter=True)
        for index, part in enumerate(event.locals):
            if isinstance(part, p.Flow):
                self.flow(part, scope)
                plain = [s for s in (part.request, part.capacity) if isinstance(s, Expr)]
                plain += [s for leg in part.legs for s in (leg.request, leg.capacity) if isinstance(s, Expr)]
            else:
                if part.kind in (p.INPUT, p.LINK):
                    self.fail('kind', part.origin, f'the local {part.name!r} is no input or link')
                self.value(part, scope, None)
                # Plain endpoint settings take their values just after the store's initializer.
                self.local_order(
                    event,
                    index + 1,
                    part,
                    [
                        setting
                        for end in (part.inflow, part.outflow)
                        if end is not None
                        for setting in (end.capacity, end.request)
                        if isinstance(setting, Expr)
                    ],
                )
                plain = [s for s in (part.init, part.lower, part.upper) if isinstance(s, (Expr, Path))]
            self.local_order(event, index, part, plain)
        for step in event.steps:
            if isinstance(step, p.After):
                self.check_expr(step.delay, scope, step.origin)
                self.typed(step.delay, scope, step.origin, TIME, 'the delay of a stage')
                self.check_expr(step.guard, scope, step.origin)
                self.typed(step.guard, scope, step.origin, units.BOOLEAN, 'the condition of a stage')
                for statement in step.body:
                    self.statement(statement, scope)
            elif isinstance(step, p.Until):
                self.check_expr(step.test, scope, step.origin, 'a gate')
                self.typed(step.test, scope, step.origin, units.BOOLEAN, 'a gate')
            else:
                self.fail('kind', event.origin, f'no step: {type(step).__name__}')
        for trigger in event.triggers:
            self.trigger(trigger, template, event)

    def local_order(self, event, index, part, plain):
        """D14: a plain initializer reads parameters and the locals above it, never one below."""
        above = {param.name for param in event.params} | {local.name for local in event.locals[:index]}
        below = {local.name for local in event.locals[index:]} - above
        for expression in plain:
            for name in sorted(_locals_read(expression) & below):
                self.fail(
                    'local_order',
                    part.origin,
                    f'{part.name} reads {name}, a local declared below it: a plain initializer runs in '
                    'written order (D14), and a formula(...) is read later',
                )

    def trigger(self, trigger, template, event):
        scope = Scope(template, trigger=trigger)
        self.check_expr(trigger.test, scope, trigger.origin, 'a trigger')
        self.typed(trigger.test, scope, trigger.origin, units.BOOLEAN, 'the condition of a trigger')
        self.unique([capture.name for capture in trigger.captures], trigger.origin, 'a capture')
        for capture in trigger.captures:
            self.value(capture, scope, None)
        own = Path(THIS, (event.name,))
        for statement in trigger.body:
            if not isinstance(statement, p.Start) or statement.event != own:
                self.fail(
                    'trigger_start',
                    trigger.origin,
                    f'a trigger only starts its own event, `this.{event.name}`',
                )
            self.statement(statement, scope)
        if trigger.reset is not None:
            where = f'{trigger.origin}.reset'
            if trigger.reset.kind not in ('when', 'after'):
                self.fail('kind', where, 'a reset is `when` or `after`')
            when = trigger.reset.kind == 'when'
            self.check_expr(trigger.reset.expr, scope, where, 'a reset' if when else None)
            self.typed(trigger.reset.expr, scope, where, units.BOOLEAN if when else TIME, 'a reset')

    # ---- statements ----------------------------------------------------------------------------------

    def statement(self, statement, scope):
        where = statement.origin
        if isinstance(statement, p.Assign):
            self.assign(statement, scope)
        elif isinstance(statement, p.Move):
            self.check_expr(statement.amount, scope, where)
            stores = []  # the unit and the domain of each end that is a store
            for side, end in (('from', statement.source), ('to', statement.destination)):
                found = self.store(end, scope, where, 'an end of a move', side)
                if found is not None:
                    self.ends.setdefault((owner_key(found.owner), found.part.name), []).append(where)
                    stores.append((found.part.type.unit, self.expected(found.part.type)))
            domains = [domain for _, domain in stores if domain is not None]
            if len(domains) == 2 and not domains[0].compatible(domains[1]):
                self.fail(*_at(where, move_units(stores[0][0], stores[1][0])))
            amount = domains[0] if domains else None
            self.typed(statement.amount, scope, where, amount, 'the amount of a move')
        elif isinstance(statement, p.Start):
            found = self.resolve(statement.event, scope, where)
            if found is not None and found.kind != 'event':
                self.fail('unknown_name', where, f'`{quoted(statement.event)}` names no event')
            elif found is not None and len(statement.args) != len(found.part.params):
                event = found.part.origin or quoted(statement.event)
                params = [param.name for param in found.part.params]
                self.fail(*_at(where, start_arguments(event, params, len(statement.args))))
            for index, arg in enumerate(statement.args):
                self.check_expr(arg, scope, where)
                if found is not None and found.kind == 'event' and index < len(found.part.params):
                    self.argument(arg, found.part.params[index], scope, where)
        elif isinstance(statement, p.If):
            self.check_expr(statement.test, scope, where)
            self.typed(statement.test, scope, where, units.BOOLEAN, 'the test of an if')
            for inner in (*statement.then, *statement.orelse):
                self.statement(inner, scope)
        elif isinstance(statement, p.Switch):
            self.check_expr(statement.selector, scope, where)
            selected = self.typed(statement.selector, scope, where)
            if selected is not None and not selected.kind.startswith('enum '):
                self.fail('type', where, f'a switch selects a member of an enum, not {self.shown(selected)}')
            enum = self.selector_enum(statement.selector, scope)
            self.unique([case.member for case in statement.cases], where, 'a case')
            for case in statement.cases:
                if enum is not None:
                    self.enum_member(enum, case.member, case.origin)
                self.check_expr(case.guard, scope, case.origin)
                self.typed(case.guard, scope, case.origin, units.BOOLEAN, 'the guard of a case')
                for inner in case.body:
                    self.statement(inner, scope)
            for inner in statement.orelse:
                self.statement(inner, scope)
        else:
            self.fail('kind', getattr(statement, 'origin', ''), f'no statement: {type(statement).__name__}')

    @cached_property
    def argument_units(self):
        return units.UnitSystem(
            {u.name: {'dimensions': dict(u.dimension), 'scale': u.scale} for u in self.program.units}
        )

    def read_domain(self, read, scope):
        if isinstance(read, Time | Since | Elapsed):
            return units.Unit((('time', 1),))
        if isinstance(read, EnumValue):
            return self.domain(p.EnumType(read.enum))
        if isinstance(read, Draw):
            if isinstance(read.source, Distribution):
                source = read.source
                kind = p.EnumType(source.enum) if source.family == 'categorical' else p.Number(source.unit)
                return self.domain(kind)
            found = self.paths.found(read.source, scope)
            if (
                found is not None
                and found.kind == 'value'
                and isinstance(found.part.type, p.DistributionType)
            ):
                return self.domain(found.part.type.of)
        if isinstance(read, Reduce):
            found = self.as_collection(self.paths.found(read.source, scope))
            if found is None:
                return None
            if read.op == 'count' and (
                found.kind in ('member', 'occurrence', 'flow', 'leg')
                or (found.kind == 'value' and isinstance(found.part.type, p.EntityType))
            ):
                return units.NUMBER
            try:
                element = self.result_domain(found)
            except units.ExpressionError:
                element = units.Unit(kind=found.kind)
            if read.op in ('count', 'any', 'all'):
                if element != units.BOOLEAN:
                    raise units.ExpressionError(f'{read.op} needs a projection of yes/no values')
                return units.NUMBER if read.op == 'count' else units.BOOLEAN
            if element.kind != 'number':
                raise units.ExpressionError(f'{read.op} needs a projection of numbers')
            return element
        if isinstance(read, Path):
            named = self.paths.of(read, scope)
            if named.found is not None:
                # A read that gives no value has none (`Resolved.domain`): its reason is raised again.
                return named.domain if named.domain is not None else self.named_domain(named.found)
        return None  # the ordinary path check diagnoses this read

    def expression_domain(self, expr, scope):
        names = {name: self.read_domain(read, scope) for name, read in expr.reads}
        if any(kind is None for kind in names.values()):
            return None
        return self.unit_of(expr.node, names)

    def unit_of(self, node, names):
        """The domain of a node by the rules of units (`core.units.unit_of`), with the domain of each
        name in `names`. The rules read numbers that floats hold: a node with an exact number that
        no float holds (a fraction, or a whole number beyond every float, as the front end writes
        `1e-344` of a table: `1 / 10**344`) is read with each such number as a float of its sign
        (`_floated`)."""
        try:
            return units.unit_of(node, names, self.argument_units)[0]
        except (units.ExpressionError, OverflowError):
            if not any(_unfloated(part) for part in nodes.walk(node)):
                raise
        return units.unit_of(_floated(node), names, self.argument_units)[0]

    # ---- the units and the types of expressions ----------------------------------------------------

    def typed(self, expression, scope, where, expected=None, what='the value'):
        """The domain of an expression, or of a formula's (`domain`), with its rules checked: the rules
        of units of each operation (`core.units.unit_of`, the one inference of units, over the domain
        of each read, `read_domain`), and that its place takes it, `expected` (anything for None). A
        bare zero has every unit of a number. A broken rule is refused at the operation that breaks
        it (`broken_rule`); a value of another unit or type than its place takes is refused with
        both, `unit` among numbers and `type` otherwise. Gives None when the domain is not known: a
        read that resolves to nothing, a collection read whole and an unknown unit each have their
        own refusal."""
        if isinstance(expression, Formula):
            expression = expression.expr
        if not isinstance(expression, Expr) or nodes.names(expression.node) != {
            name for name, _ in expression.reads
        }:
            return None  # a name without its read has its own refusal
        try:
            names = self.read_domains(expression, scope)
        except _NoValue as error:
            self.fail('type', where, f'{what} reads {error}')
            return None
        if names is None:
            return None
        try:
            actual = self.unit_of(expression.node, names)
        except KeyError:
            return None
        except (units.ExpressionError, ArithmeticError):
            broken = self.broken_rule(expression.node, names)
            if broken is not None:
                code, rule = broken
                self.fail(code, where, f'{what}, `{nodes.notation(expression.node)}`: {rule}')
            return None
        if expected is None or actual.compatible(expected):
            return actual
        if actual == units.ZERO and expected.kind == 'number':
            return expected
        code = 'unit' if actual.kind in ('number', 'zero') and expected.kind == 'number' else 'type'
        self.fail(
            code,
            where,
            f'{what} is {self.shown(expected)}, and `{nodes.notation(expression.node)}` is {self.shown(actual)}',
        )
        return None

    def read_domains(self, expression, scope):
        """The domain of each read of an expression, or None when a read has none that an operation
        can take: a path that names nothing, or a collection or a projection read whole. A read of
        what gives no value (`_no_value`), or a reduction of what are no numbers or no yes/no values,
        raises `_NoValue` with its reason."""
        found = {}
        for name, read in expression.reads:
            try:
                kind = self.read_domain(read, scope)
            except units.ExpressionError as error:
                raise _NoValue(f'`{quoted(read)}`: {error}') from None
            except (KeyError, ArithmeticError):
                return None
            if kind is None or kind.kind.startswith(('projection', 'collection', 'untyped')):
                return None
            found[name] = kind
        return found

    def broken_rule(self, node, names):
        """(code, words) of the first operation of an expression, from the inside out and from the
        left, that breaks its rule of units (`ops.UNIT_RULES`): `arguments` for their number, `unit`
        when its operands are numbers, `type` when one is not. None for a unit that the program does
        not have, which has its own refusal."""
        for part in _inside_out(node):
            if isinstance(part, nodes.Ref):
                continue
            try:
                self.unit_of(part, names)
                continue
            except KeyError:
                return None
            except (units.ExpressionError, ArithmeticError) as error:
                failure = str(error)
            if isinstance(part, nodes.Call) and part.function == 'q' and len(part.args) == 2:
                unit = part.args[1]
                if (
                    isinstance(unit, nodes.Const)
                    and isinstance(unit.value, str)
                    and unit.value not in {each.name for each in self.program.units}
                ):
                    return None
            name = ops.operation_of(part)
            operation = ops.OPERATIONS.get(name)
            if operation is None:
                return 'type', failure
            if 'argument' in failure or operation.arity not in (None, len(part.children)):
                return 'arguments', f'{name} {failure.split(" ", 1)[-1]}'
            operands = []
            for child in part.children:
                try:
                    operands.append(self.unit_of(child, names))
                except (KeyError, units.ExpressionError, ArithmeticError):
                    return 'type', failure
            plain = all(each.kind in ('number', 'zero') for each in operands)
            shown = ', '.join(self.shown(each) for each in operands)
            return ('unit' if plain else 'type'), f'{name} {RULE_WORDS[operation.units]}, not {shown}'
        return None

    def expected(self, value_type):
        """The domain of a place of a type, which an expression gives; None for a type that no
        expression gives (an entity, a collection, an occurrence, a distribution) or of an unknown
        unit, which has its own refusal."""
        if not isinstance(value_type, (p.Number, p.Bool, p.Text, p.EnumType)):
            return None
        try:
            return self.domain(value_type)
        except KeyError:
            return None

    def shown(self, kind):
        """A domain in words, for a message: a number by a unit of the program of its dimension (one
        of scale 1 first), a plain number, a yes/no, a text, or the kind of another type."""
        if kind.kind == 'zero':
            return 'a zero'
        if kind.kind == 'boolean':
            return 'a yes/no'
        if kind.kind == 'string':
            return 'a text'
        if kind.kind.startswith('enum '):
            return f'a member of {kind.kind[5:]}'
        if kind.kind != 'number':
            return f'an {kind.kind}' if kind.kind[0] in 'aeiou' else f'a {kind.kind}'
        dimension = dict(kind.dimensions)
        if not dimension:
            return 'a plain number'
        named = [unit for unit in self.program.units if dict(unit.dimension) == dimension]
        if named:
            return min(named, key=lambda unit: unit.scale != 1).name
        if dimension == {'time': 1}:
            return 'a time'
        spelled = '*'.join(
            base if power == 1 else f'{base}^{power}' for base, power in sorted(dimension.items())
        )
        return f'a number of the dimension {spelled}'

    # ---- the order of starting values ----------------------------------------------------------------

    def cycles(self):
        """The starting values of the root and of each member follow what they read (spec,
        "Model-level initializers follow their value dependencies"): a value needs what its
        initializer reads, its member's own or its template's, and a formula what it reads. A read
        reaches a value through `this`, the root, a member named by its id, and the links of each row,
        which are fixed for the run, so mutual links are no cycle, and neither is a template that
        reads itself through its other members. A cycle has no order, and is refused (`cycle`) at a
        value on it, with its chain, once for each set of values on a cycle. A read of a collection,
        of a flow, of an event or of a solver reaches no value here (the plan refuses a formula that
        reads itself through one, `Plan.ordered`)."""
        rows = {
            member.id: (template.name, row)
            for template in self.program.templates
            for row, member in enumerate(template.members)
        }
        root = {value.name: value for value in self.program.root}
        nodes_ = [('', -1, value.name) for value in self.program.root]
        nodes_ += [
            (template.name, row, value.name)
            for template in self.program.templates
            for row in range(len(template.members))
            for value in template.values
        ]
        done, on_cycle = set(), set()
        for first in nodes_:
            if first in done:
                continue
            path, places, stack = [], {}, [(first, None)]
            while stack:
                node, pending = stack[-1]
                if pending is None:
                    if node in done:
                        stack.pop()
                        continue
                    places[node] = len(path)
                    path.append(node)
                    pending = list(reversed(self.needs(node, rows, root)))
                    stack[-1] = (node, pending)
                if pending:
                    after = pending.pop()
                    if after in places:
                        chain = path[places[after] :]
                        if not on_cycle.intersection(chain):
                            on_cycle.update(chain)
                            self.cycle(chain, root)
                    elif after not in done:
                        stack.append((after, None))
                    continue
                stack.pop()
                path.pop()
                del places[node]
                done.add(node)

    def needs(self, node, rows, root):
        """The values that the starting value of a node reads (`cycles`), in the order of its reads."""
        owner, row, name = node
        if owner == '':
            init = root[name].init
        else:
            template = self.templates[owner]
            init = template.members[row].value(name)
            if init is None:
                init = template.part(name).init
        if isinstance(init, Formula):
            init = init.expr
        if not isinstance(init, Expr):
            return []
        found = []
        for _, read in init.reads:
            reached = self.reached(read, node, rows, root) if isinstance(read, Path) else None
            if reached is not None and reached not in found:
                found.append(reached)
        return found

    def reached(self, read, node, rows, root):
        """The value that a path reads from a node, through the links of each row, or None."""
        if isinstance(read.start, This) and node[0] != '':
            at = node[:2]
        elif isinstance(read.start, Root):
            at = ('', -1)
        elif isinstance(read.start, Named) and read.start.id in rows:
            at = rows[read.start.id]
        else:
            return None
        for index, step in enumerate(read.steps):
            value = root.get(step) if at[0] == '' else self.templates[at[0]].part(step)
            if not isinstance(value, p.Value):
                return None
            if index == len(read.steps) - 1:
                return None if value.kind == p.LINK else (*at, step)
            if value.kind != p.LINK or at[0] == '':
                return None
            target = self.templates.get(entity_template(value.type))
            row = self.templates[at[0]].members[at[1]].link(step)
            if target is None or row is None or not 0 <= row < len(target.members):
                return None
            at = (target.name, row)
        return None

    def cycle(self, chain, root):
        """The refusal of a cycle of starting values, at its first value, with its chain."""

        def named(node):
            owner, row, name = node
            return name if owner == '' else f'{self.templates[owner].members[row].id}.{name}'

        owner, _, name = chain[0]
        origin = root[name].origin if owner == '' else self.templates[owner].part(name).origin
        self.fail(*_at(origin, values_cycle([named(node) for node in (*chain, chain[0])])))

    @cached_property
    def member_orders(self):
        return {t.name: MemberOrder(m.id for m in t.members) for t in self.program.templates}

    def lookup_key(self, lookup, source, scope, where, retained):
        """A fixed, natural key can name its selected member directly after validation. A filter,
        projection, occurrence, or explicit rekey keeps its lookup for the run."""
        super().lookup_key(lookup, source, scope, where, retained)
        path = lookup.source
        if source.kind != 'member' or source.part is None or path.steps:
            return
        if not isinstance(path.start, (Instances, Literal)):
            return
        try:
            domain = self.expression_domain(lookup.key, scope)
        except KeyError:
            return  # an unknown unit or field has its own diagnostic
        except (units.ExpressionError, ArithmeticError) as error:
            self.fail('type', where, f'a member creation number must be numeric: {error}')
            return
        if domain is None:
            return
        if not (domain.compatible(units.NUMBER) or domain == units.ZERO):
            self.fail(
                'unit' if domain.kind == 'number' else 'type',
                where,
                'a member creation number must be dimensionless',
            )
            return
        if self.selected is None:
            return
        subset = None
        if isinstance(path.start, Literal):
            if not all(_named(each) for each in path.start.items):
                return
            subset = (each.start.id for each in path.start.items)
        at = self.literals.value(lookup.key.node)
        if not isinstance(at, Fraction):
            return
        member = self.member_orders[source.part.name].select(at, subset)
        if member is not None:
            self.selected[lookup] = Named(member)

    def argument(self, arg, parameter, scope, where):
        """A start supplies a value of the declared parameter's type in the caller's scope."""
        if not isinstance(arg, Expr):
            return
        try:
            actual = self.expression_domain(arg, scope)
            if actual is None:
                return
            expected = self.domain(parameter.type)
        except KeyError:
            return  # an unknown unit or field has its own diagnostic
        except (units.ExpressionError, ArithmeticError) as error:
            self.fail('arguments', where, f'argument for {parameter.name!r}: {error}')
            return
        if actual.compatible(expected) or (actual == units.ZERO and expected.kind == 'number'):
            return
        code = 'unit' if actual.kind == expected.kind == 'number' else 'type'
        target = parameter.type.unit or 'a number' if isinstance(parameter.type, p.Number) else expected.kind
        supplied = actual.kind
        if actual.kind == 'number':
            supplied = (
                ' * '.join(name if power == 1 else f'{name}^{power}' for name, power in actual.dimensions)
                or 'a plain number'
            )
        self.fail(
            code, where, f'the parameter {parameter.name} expects {target}, and the argument gives {supplied}'
        )

    def selector_enum(self, selector, scope):
        """The enum of a switch's selector, when the selector is one read whose enum is known."""
        if not isinstance(selector.node, nodes.Ref) or len(selector.reads) != 1:
            return None
        read = selector.reads[0][1]
        if isinstance(read, EnumValue):
            return read.enum
        source = read.source if isinstance(read, Draw) else read
        if isinstance(source, Distribution):
            return source.enum or None
        if isinstance(source, Path):
            found = self.paths.found(source, scope)
            if found is not None and found.kind == 'value':
                value_type = found.part.type
                if isinstance(value_type, p.DistributionType):
                    value_type = value_type.of
                if isinstance(value_type, p.EnumType):
                    return value_type.enum
        return None

    def assign(self, statement, scope):
        """An assignment: first what a statement may assign, by which operation and with which form of
        value (`writable`); then its value: its names, a draw in a formula, the lifetime of what a
        formula reads, and its unit and type, which its target takes."""
        where, target = statement.origin, statement.target
        found = self.resolve(target, scope, where)
        if found is not None and not self.writable(statement, found):
            return
        value = statement.value
        if isinstance(value, Formula):
            self.check_expr(value.expr, scope, where, 'a formula')
            self.lifetime(target, value, scope, where)
        elif isinstance(value, Distribution):
            self.distribution(
                value, where, found.part.type if found is not None and found.kind == 'value' else None
            )
        elif isinstance(value, Path):
            self.resolve(value, scope, where)
        elif isinstance(value, p.Priority):
            for item in value.items:
                self.resolve(item, scope, where)
        elif isinstance(value, Expr):
            self.check_expr(value, scope, where)
        if found is not None and isinstance(value, (Expr, Formula)):
            wanted = None
            if found.kind == 'value':
                wanted = self.expected(found.part.type)
            elif found.kind == 'property' and found.name in ('request', 'capacity'):
                try:
                    wanted = self.result_domain(found)
                except (KeyError, units.ExpressionError):
                    wanted = None
            self.typed(value, scope, where, wanted, f'the value assigned to `{quoted(target)}`')
        if found is not None and found.kind == 'value':
            self.assigned.setdefault((owner_key(found.owner), found.part.name), []).append(where)

    def writable(self, statement, found):
        """Whether a statement may assign what its target names (`found`), by its operation and with
        the form of its value; else False after its refusal. A projection is no one value
        (`collection`); the ends of a flow, an input, a link, an entity, an event and a reference to
        an occurrence are fixed (`fixed_write`); what the run computes and a solver's unknown are
        results (`result_write`); a readonly value takes no statement (`readonly_write`); and a
        formula takes `formula(...)`, a distribution another, an allocation `priority(...)` or
        `proportional()`, and only a number `+=` or `-=` (`assign_value`)."""
        where, target, value = statement.origin, statement.target, statement.value
        if statement.op not in ('=', '+=', '-='):
            self.fail('kind', where, f'no assignment {statement.op!r}')
        if found.many:
            self.fail('collection', where, f'`{quoted(target)}` is a projection, which no statement assigns')
            return False
        if found.kind == 'property':
            if found.name in FIXED_PROPERTIES:
                self.fail(*_at(where, fixed_end(quoted(target))))
            elif found.name not in SETTABLE_PROPERTIES or found.of.kind == 'leg':
                self.fail(
                    'result_write', where, f'the run computes `{quoted(target)}`; no statement assigns it'
                )
            elif found.name == 'allocation':
                if statement.op != '=':
                    self.fail('assign_value', where, f'an allocation takes =, not {statement.op}')
                elif not isinstance(value, (p.Priority, p.Proportional)):
                    self.fail('assign_value', where, 'an allocation takes priority(...) or proportional()')
                else:
                    return True
            elif not isinstance(value, (Expr, Formula)) or (
                isinstance(value, Formula) and statement.op != '='
            ):
                self.fail(
                    'assign_value',
                    where,
                    f'`{quoted(target)}` takes a formula with =, not {statement.op}'
                    if isinstance(value, Formula)
                    else f'`{quoted(target)}` takes a rate or a formula',
                )
            else:
                return True
            return False
        if found.kind == 'unknown':
            self.fail(
                'result_write',
                where,
                f'`{quoted(target)}` is a result of the solver {found.owner.origin or found.owner.name}, '
                'read-only to its callers: change its inputs',
            )
            return False
        if found.kind != 'value':
            self.fail('fixed_write', where, f'`{quoted(target)}` is no value that a statement can assign')
            return False
        part = found.part
        if part.kind in (p.INPUT, p.LINK) or isinstance(part.type, p.EntityType):
            self.fail('fixed_write', where, f'`{quoted(target)}` is fixed for the run')
            return False
        if isinstance(part.type, p.OccurrenceType):
            self.fail(
                'fixed_write', where, f'`{quoted(target)}` refers to an occurrence, set when its own enters'
            )
            return False
        if part.readonly:
            self.fail(
                'readonly_write',
                where,
                f'`{quoted(target)}` is readonly; a flow or a move can still change a stock',
            )
            return False
        form = {p.FORMULA: Formula, p.DISTRIBUTION: Distribution, p.COLLECTION: Path}.get(part.kind, Expr)
        if not isinstance(value, form) or (
            statement.op != '=' and not (form is Expr and isinstance(part.type, p.Number))
        ):
            self.fail('assign_value', where, self.value_form(quoted(target), part, statement.op, value))
            return False
        return True

    def value_form(self, target, part, op, value):
        """Why a statement gives the value `part` (`target`, as written) no value of this form by the
        operation `op`, in words: a formula keeps a calculation, a distribution and a collection take
        another by `=`, and only a number takes `+=` or `-=`."""
        if part.kind == p.FORMULA:
            return f'`{target}` keeps a calculation: a stage gives it formula(...) with ='
        if part.kind in (p.DISTRIBUTION, p.COLLECTION):
            return f'`{target}` holds a {part.kind}: a stage gives it another with ='
        if isinstance(value, Formula):
            return f'`{target}` keeps no calculation: a stage gives it a value'
        domain = self.expected(part.type)
        if isinstance(value, Expr) and domain is not None:
            return f'`{target}` is {self.shown(domain)}, which takes =, not {op}'
        return f'`{target}` ({part.kind}) cannot take {op} {type(value).__name__}'

    def lifetime(self, target, formula, scope, where):
        """A formula that a stage installs on a place that outlives the stage's occurrence may not read
        one of the occurrence's own names (spec, "State owned by an invocation"). A place lives as long
        as the owner of the target that it resolves to: a bare name of the occurrence, and a step from
        it to the settings of its own flows and stores, is the occurrence's; a step from a parameter
        that names an entity, a local that names another occurrence or a collection reaches a place of
        that thing, and any other start (`this`, a member, the root) a place that lives for the run."""
        if scope.event is None:
            return
        if isinstance(target.start, Local) and not self.refers(target.start.name, scope):
            return
        shown = quoted(target)
        for name in sorted(self.own_names(formula.expr, scope)):
            self.fail(
                'lifetime',
                where,
                f'`{shown}` outlives the occurrence of {scope.event.origin}, and its formula reads `{name}`, '
                f'{_own_kind(scope.event, name)} of the occurrence, which ends with it: give `{shown}` the '
                f'value now (`{shown} = ...` without formula), or read only what lives as long as it',
            )

    def refers(self, name, scope):
        """Whether a bare name of an event refers to something else than the occurrence: a parameter
        that names an entity, a local that names another occurrence, a collection."""
        found = self.paths.found(Path(Local(name), ()), scope)
        if found is None or found.kind != 'value':
            return False
        return isinstance(found.part.type, (p.EntityType, p.OccurrenceType, p.CollectionType))

    def own_names(self, expression, scope):
        """The bare names of the occurrence that an expression reads, at any depth of its reads: the
        start of a path, and the paths, keys and tests of its collections."""
        found, pending = set(), [read for _, read in expression.reads]
        while pending:
            read = pending.pop()
            if isinstance(read, (Reduce, Since)):
                read = read.source if isinstance(read, Reduce) else read.event
            elif isinstance(read, Elapsed):
                read = read.value
            elif isinstance(read, Draw):
                read = read.source
            if not isinstance(read, Path):
                continue
            start = read.start
            if isinstance(start, Local) and scope.event is not None:
                found.add(start.name)
            elif isinstance(start, (Where, Lookup)):
                pending.append(start.source)
                pending += [
                    inner for _, inner in (start.test if isinstance(start, Where) else start.key).reads
                ]
            elif isinstance(start, By):
                pending.append(start.source)
            elif isinstance(start, Literal):
                pending += list(start.items)
        return found

    # ---- solvers, displays ------------------------------------------------------------------------------

    def solver(self, solver, template):
        scope = Scope(template, solver=solver)
        self.unique(
            [b.name for b in solver.inputs] + [u.name for u in solver.unknowns],
            solver.origin,
            f'a name of the solver {solver.origin or solver.name}',
        )
        for binding in solver.inputs:
            self.resolve(binding.source, Scope(template), binding.origin)
        for unknown in solver.unknowns:
            prior = len(self.diagnostics)
            if unknown.kind != p.STATE:
                self.fail(
                    'kind',
                    unknown.origin,
                    f'the unknown {unknown.name} is of the kind {p.STATE}, not {unknown.kind}',
                )
            elif isinstance(unknown.type, (p.Bool, p.EnumType)):
                code, message = solver_part(
                    'chosen',
                    subject=f'the unknown {unknown.name}',
                    kind=chosen_kind(getattr(unknown.type, 'enum', None)),
                )
                self.fail(code, unknown.origin, message)
            elif not isinstance(unknown.type, p.Number):
                code, message = solver_part('number', name=unknown.name)
                self.fail(code, unknown.origin, message)
            for part in (unknown.init, unknown.lower, unknown.upper, unknown.scale):
                self.check_expr(part, scope, unknown.origin, f'the unknown {unknown.name}')
                self.typed(
                    part, scope, unknown.origin, self.expected(unknown.type), f'the unknown {unknown.name}'
                )
            self.type(unknown.type, unknown.origin)
            if len(self.diagnostics) == prior:
                self.closed_range(unknown)
        for entry in solver.solve_for:
            self.solve_for(entry, scope, solver)
        for constraint in solver.constraints:
            where = f'{constraint.origin}.test'
            self.check_expr(constraint.test, scope, where, 'a constraint')
            self.typed(constraint.test, scope, where, units.BOOLEAN, 'a constraint')
        for objective in solver.objective:
            if objective.sense not in ('minimize', 'maximize'):
                self.fail(
                    'kind', objective.origin, f'an objective minimizes or maximizes, not {objective.sense!r}'
                )
            self.check_expr(objective.expr, scope, objective.origin, 'an objective')
            found = self.typed(objective.expr, scope, objective.origin)
            if found is not None and found.kind not in ('number', 'zero'):
                self.fail('type', objective.origin, f'an objective is a number, not {self.shown(found)}')

    def solve_for(self, entry, scope, solver):
        """An entry of `solve_for`: a stored number, the actual rate of a directed flow or of a route,
        or the served fraction of a flow with legs."""
        found = self.resolve(entry, scope, solver.origin)
        if found is None:
            return
        key = None
        if found.kind == 'value' and found.part.kind == p.STATE and isinstance(found.part.type, p.Number):
            key = ('value', owner_key(found.owner), found.part.name)
        elif found.kind == 'property' and found.of.kind == 'flow' and found.of.part is not None:
            flow, parent = found.of.part, found.of.of
            names = ('served_fraction',) if flow.kind == p.LEGS else ('actual_rate',)
            mine = isinstance(found.of.owner, p.Template)  # a flow of an event has the event
            if found.name in names and mine and not (parent is not None and parent.kind == 'flow'):
                key = ('rate', owner_key(found.of.owner), flow.name)
        if key is None:
            code, message = self.undetermined(entry, found)
            self.fail(code, solver.origin, message)
            return
        # One solver that names a value twice (by its path and through an input) is its one writer.
        writers = self.solved.setdefault(key, [])
        if solver.origin not in writers:
            writers.append(solver.origin)

    @staticmethod
    def undetermined(entry, found):
        """The code and the message of a `solve_for` entry that names what a solver cannot determine
        (`SOLVER_PARTS`), by the rules of a model text in their order (`semantic.Resolver.determined`).
        The refusal of a leg names its route or its flow by the path to the leg, or by its name where
        an input names the leg."""
        written = quoted(entry)
        parent = quoted(Path(entry.start, entry.steps[:-2])) if len(entry.steps) > 1 else None
        of = found.of if found.kind == 'property' and found.name in RATES else None
        rate = of is not None and found.name == 'actual_rate'
        if rate and of.kind == 'leg':
            return solver_part('route_leg', entry=written, parent=parent or of.part.name)
        if rate and of.kind == 'flow' and of.of is not None and of.of.kind == 'flow':
            return solver_part('leg', entry=written, parent=parent or of.of.part.name)
        if of is not None and of.kind == 'endpoint':
            return solver_part('endpoint', entry=written)
        if of is not None and of.kind == 'flow' and isinstance(of.owner, p.Event):
            return solver_part('event_flow', entry=written)
        value_type = found.part.type if found.kind == 'value' and found.part.kind == p.STATE else None
        if isinstance(value_type, (p.Bool, p.EnumType)):
            return solver_part('chosen', subject=written, kind=chosen_kind(getattr(value_type, 'enum', None)))
        return solver_part('determined', entry=written)

    def writers(self):
        """One writer for each value: a solver's result has no other solver, stage or flow."""
        for key, solvers in self.solved.items():
            others = solvers[1:]
            if key[0] == 'value':
                others += self.assigned.get(key[1:], []) + self.ends.get(key[1:], [])
            if others:
                self.fail(
                    'two_writers',
                    solvers[0],
                    f'{key[1]}.{key[2]} has two writers: {", ".join(solvers[:1] + others)}',
                )

    def status(self, status, scope):
        if scope.template.part('status') is not None:
            self.fail(
                'duplicate_name', status.origin, 'a template with a status display has no part named status'
            )
        for index, case in enumerate(status.cases):
            if case.rating not in p.RATINGS:
                self.fail('kind', case.origin, f'a rating is one of {", ".join(p.RATINGS)}')
            last = index == len(status.cases) - 1
            if (case.test is None) != last:
                self.fail(
                    'status_fallback',
                    status.origin,
                    'the last case of a status, and only it, has no condition',
                )
            self.check_expr(case.test, scope, case.origin, 'a status')
            self.typed(case.test, scope, case.origin, units.BOOLEAN, 'the condition of a status')


def _number(value):
    """Whether a value is a number written in place: an int, a float or a fraction."""
    return isinstance(value, (int, float, Fraction)) and not isinstance(value, bool)


def _unfloated(node):
    """Whether a node is a number that the rules of units read only as a float: a fraction, or a
    whole number beyond every float."""
    value = node.value if isinstance(node, nodes.Const) else None
    if isinstance(value, Fraction):
        return True
    return isinstance(value, int) and not isinstance(value, bool) and abs(value) > sys.float_info.max


def _floated(node):
    """A node with each exact number that no float holds (`_unfloated`) as a float of its sign: the float
    nearest it, the smallest float of its sign for one nearer zero than every float, the largest for
    one beyond every float."""
    if isinstance(node, nodes.Const):
        value = node.value
        if not _unfloated(node) or value == 0:
            return node
        sign = -1.0 if value < 0 else 1.0
        try:
            number = float(value)
        except OverflowError:
            number = sign * sys.float_info.max
        return nodes.const(number or sign * math.ulp(0.0))
    if isinstance(node, nodes.Ref):
        return node
    parts = [_floated(part) for part in node.children]
    if isinstance(node, nodes.Unary):
        return nodes.unary(node.op, *parts)
    if isinstance(node, nodes.Binary):
        return nodes.binary(node.op, *parts)
    if isinstance(node, nodes.Compare):
        return nodes.compare(node.ops, parts)
    if isinstance(node, nodes.BoolOp):
        return nodes.boolean(node.op, parts)
    if isinstance(node, nodes.IfElse):
        return nodes.if_else(*parts)
    if isinstance(node, nodes.Call):
        return nodes.call(node.function, parts)
    return node


def _inside_out(node):
    """The nodes of an expression, each after its parts, from the left."""
    order, stack = [], [(node, False)]
    while stack:
        part, ready = stack.pop()
        if ready:
            order.append(part)
            continue
        stack.append((part, True))
        stack.extend((child, False) for child in reversed(part.children))
    return order


def _locals_read(expression):
    """The bare names that an expression reads, also inside its collections and keyed reads; or that
    a path reads (the initializer of a reference to an occurrence)."""
    found = set()

    def path(item):
        start = item.start
        if isinstance(start, Local):
            found.add(start.name)
        elif isinstance(start, Literal):
            for inner in start.items:
                path(inner)
        elif isinstance(start, (Where, By, Lookup)):
            path(start.source)
            if isinstance(start, (Where, Lookup)):
                found.update(_locals_read(start.test if isinstance(start, Where) else start.key))

    for _, read in ((None, expression),) if isinstance(expression, Path) else expression.reads:
        for item in (
            read,
            getattr(read, 'source', None),
            getattr(read, 'event', None),
            getattr(read, 'value', None),
            getattr(read, 'actor', None),
        ):
            if isinstance(item, Path):
                path(item)
    return found


def check(program, *, selected=None):
    """The diagnostics of a program. If supplied, `selected` collects fixed member reads for the
    builder to specialize once all parts have passed."""
    return _Checker(program, selected).run()


def fixed_links(program, pending):
    """Bind pending builder link paths with the same validated member selection as a formula.
    An invalid or dynamic target leaves the link unset for the ordinary checker to diagnose."""
    selected = {}
    checker = _Checker(program, selected)
    targets = {}
    for (owner, member, name), path in pending.items():
        template = checker.templates[owner]
        prior = len(checker.diagnostics)
        found = checker.resolve(path, Scope(template), member + '.' + name)
        chosen = selected.get(path.start)
        if (
            chosen is not None
            and len(checker.diagnostics) == prior
            and found is not None
            and found.kind == 'member'
            and not path.steps
            and found.part.name == template.part(name).type.template
        ):
            targets.setdefault(member, {})[name] = checker.member_orders[found.part.name].numbers[chosen.id]
    return targets


# ---- the setup's reports ------------------------------------------------------------------------------


def reports(program):
    """The setup's reports of a checked program: what it says of a program before a run, refusing
    nothing (spec, "Collections, keys and projections"). Each is a `Diagnostic`:

    - `equal_keys`, at the member that wins: members of a keyed view that `.at(...)` reads have one
      key. Of equal keys a lookup reads the member created later, the later row of the program, and
      the report names it. A `where` limits the check to the members that pass its test.
    - `below_first_key`, at the part that reads the lookup: its key has a known lower bound (a
      number, `t` from 0 h, or a stored value or an input with a lower bound) below the first key of
      its view, or the view is empty. Such a read fails when it is evaluated.

    The views are those that the program fixes before a run: `Template.instances`, a literal of
    named members, a collection value of the root, and `where` and `by` of a view. A key, or a
    `where` test, is known when the member's value of each field that it reads is a number, a
    yes/no or a text written in place (its own, or its template's initializer); the inputs keep the
    program's values, before a configuration overrides them. A view whose test is not known for
    every member takes no part, nor a member whose key is not known, nor a lookup by an unkeyed
    view (its creation numbers are distinct)."""
    return tuple(_Reports(program).run())


class _Reports:
    """The reports of `reports`, each at most once: a tie once for each view, a lookup below its
    first key once for each place that reads it."""

    def __init__(self, program):
        self.program = program
        self.paths = resolved(program)
        self.done = set()

    def run(self):
        for scope, origin, lookup in _lookups(self.program):
            yield from self.lookup(scope, origin, lookup)

    def lookup(self, scope, origin, lookup):
        view = lookup.source
        field = _key_field(view)
        found = None if field is None else self.members(view)
        if found is None:
            return
        template, rows = found
        part = template.part(field)
        if not isinstance(part, p.Value) or not isinstance(part.type, p.Number):
            return
        unit = part.type.unit
        keys = {row: self.written(template, template.members[row], field) for row in rows}
        known = sorted((key, row) for row, key in keys.items() if key is not None)
        if ('tie', view) not in self.done:
            self.done.add(('tie', view))
            ties = {}
            for key, row in known:
                ties.setdefault(key, []).append(template.members[row].id)
            for key, ids in ties.items():
                if len(ids) > 1:
                    yield Diagnostic(
                        'equal_keys',
                        ids[-1],
                        f'{", ".join(ids)} have the key {_quantity(key, unit, self.program)} in '
                        f'`{quoted(view)}`, which `.at(...)` reads: of equal keys it reads the member '
                        f'created later, {ids[-1]}',
                    )
        lowest = self.lower(lookup.key, scope)
        if lowest is None or ('below', origin, lookup) in self.done or None in keys.values():
            return
        self.done.add(('below', origin, lookup))
        reader = f'`{quoted(Path(lookup))}`'
        if not known:
            yield Diagnostic(
                'below_first_key',
                origin,
                f'{reader} reads an empty collection: such a read fails when it is evaluated',
            )
        elif lowest < known[0][0]:
            yield Diagnostic(
                'below_first_key',
                origin,
                f'{reader} reads at {_quantity(lowest, unit, self.program)} at the least, below the '
                f'first key {_quantity(known[0][0], unit, self.program)}: such a read fails when it '
                'is evaluated',
            )

    def members(self, path):
        """(template, rows) of a view that the program fixes before a run, with the rows that pass
        its `where` tests in row order (the order of creation), or None."""
        start = path.start
        if isinstance(start, Root) and len(path.steps) == 1:
            value = self.program.root_value(path.steps[0])
            if value is None or value.kind != p.COLLECTION or not isinstance(value.init, Path):
                return None
            return self.members(value.init)
        if path.steps:
            return None
        if isinstance(start, Instances):
            template = self.paths.resolver.templates.get(start.template)
            return None if template is None else (template, list(range(len(template.members))))
        if isinstance(start, Literal):
            if not start.items or not all(_named(item) for item in start.items):
                return None
            try:
                found = [self.program.member(item.start.id) for item in start.items]
            except KeyError:
                return None
            return found[0][0], sorted(row for _, row in found)
        if isinstance(start, By):
            return self.members(start.source)
        if isinstance(start, Where):
            found = self.members(start.source)
            if found is None:
                return None
            template, rows = found
            kept = []
            for row in rows:
                passed = self.passes(start.test, template, template.members[row])
                if passed is None:
                    return None
                if passed:
                    kept.append(row)
            return template, kept
        return None

    def written(self, template, member, name):
        """The exact value of a member's field written in place (its own initializer, or its
        template's), or None."""
        part = template.part(name)
        if not isinstance(part, p.Value) or part.kind not in (p.INPUT, p.STATE):
            return None
        init = member.value(name)
        init = part.init if init is None else init
        return _exact(init.node, {}, self.program) if isinstance(init, Expr) and not init.reads else None

    def passes(self, test, template, member):
        """Whether a member passes a `where` test that reads only its fields written in place, or
        None."""
        values = {}
        for name, read in test.reads:
            if not (isinstance(read, Path) and read.start == ITEM and len(read.steps) == 1):
                return None
            values[name] = self.written(template, member, read.steps[0])
            if values[name] is None:
                return None
        found = _exact(test.node, values, self.program)
        return found if isinstance(found, bool) else None

    def lower(self, key, scope):
        """The known lower bound of a lookup's key, exact in the canonical unit, or None: a number,
        `t` (a run starts at 0 h), or a stored value or an input with a lower bound written in
        place."""
        if not key.reads:
            found = _exact(key.node, {}, self.program)
            return None if isinstance(found, (bool, str)) else found
        if not isinstance(key.node, nodes.Ref) or len(key.reads) != 1:
            return None
        read = key.reads[0][1]
        if isinstance(read, Time):
            return Fraction(0)
        if not isinstance(read, Path):
            return None
        found = self.paths.found(read, scope)
        if found is None or found.kind != 'value' or found.many:
            return None
        value = found.part
        if value.kind not in (p.INPUT, p.STATE) or not isinstance(value.lower, Expr) or value.lower.reads:
            return None
        bound = _exact(value.lower.node, {}, self.program)
        return None if isinstance(bound, (bool, str)) else bound


def _named(path):
    return isinstance(path.start, Named) and not path.steps


def _key_field(path):
    """The field that keys a view (`c.by(hour)`, or a `where` of one), or None."""
    while not path.steps and isinstance(path.start, Where):
        path = path.start.source
    return path.start.key if not path.steps and isinstance(path.start, By) else None


def _lookups(program):
    """(scope, origin, lookup) of each `.at(...)` of a program: in its templates' parts and members,
    in its root, its setup and its assertions."""
    for template in program.templates:
        scope = Scope(template)
        status = (template.status,) if template.status is not None else ()
        for part in (*template.values, *template.flows, *template.asserts, *status):
            yield from _found_in(part, scope, part.origin)
        for event in template.events:
            yield from _found_in(
                (event.params, event.locals, event.steps), Scope(template, event), event.origin
            )
            for trigger in event.triggers:
                yield from _found_in(trigger, Scope(template, trigger=trigger), trigger.origin)
        for solver in template.solvers:
            yield from _found_in(solver, Scope(template, solver=solver), solver.origin)
        for member in template.members:
            yield from _found_in(member.values, scope, member.id)
    for part in (*program.root, *program.setup, *program.asserts):
        yield from _found_in(part, Scope(), part.origin)


def _found_in(value, scope, origin):
    """The lookups inside a record, a tuple or a read, each with the origin of the nearest part."""
    if isinstance(value, Lookup):
        yield scope, origin, value
    if isinstance(value, Expr):
        # Most expressions of a large table read nothing: only their reads can hold a lookup.
        for _, read in value.reads:
            yield from _found_in(read, scope, origin)
    elif isinstance(value, tuple):
        for each in value:
            yield from _found_in(each, scope, origin)
    elif dataclasses.is_dataclass(value) and not isinstance(value, type):
        here = getattr(value, 'origin', '') or origin
        for item in dataclasses.fields(value):
            yield from _found_in(getattr(value, item.name), scope, here)


# The arithmetic of two numbers that `_exact` computes, by the exact arithmetic of the core.
_ARITHMETIC = ('add', 'sub', 'mul', 'div')


def _exact(node, values, program):
    """The exact value of a node whose names are in `values`: a number (a Fraction in the canonical
    unit of its dimension, as `q(number, unit)` scales it), a yes/no or a text; or None when a part
    of it is not known, or is not one of these operations."""
    if isinstance(node, nodes.Const):
        value = node.value
        if isinstance(value, (bool, str)):
            return value
        return Fraction(value) if isinstance(value, (int, float)) else None
    if isinstance(node, nodes.Ref):
        return values.get(node.name)
    if isinstance(node, nodes.Call) and node.function == 'q' and len(node.args) == 2:
        number, unit = _exact(node.args[0], values, program), node.args[1]
        if not isinstance(number, Fraction) or not isinstance(unit, nodes.Const):
            return None
        try:
            return number * program.unit(unit.value).scale
        except KeyError:
            return None
    parts = [_exact(child, values, program) for child in node.children]
    if any(part is None for part in parts):
        return None
    numbers = all(isinstance(part, Fraction) for part in parts)
    if isinstance(node, nodes.Unary):
        if node.op == 'not':
            return not parts[0] if isinstance(parts[0], bool) else None
        return (-parts[0] if node.op == 'neg' else parts[0]) if numbers else None
    if isinstance(node, nodes.Binary) and node.op in _ARITHMETIC:
        return EXACT[node.op](*parts) if numbers else None
    if isinstance(node, nodes.Compare):
        if not numbers and node.ops not in (('eq',), ('ne',)):
            return None
        return all(ORDER[op](a, b) for op, a, b in zip(node.ops, parts, parts[1:]))
    if isinstance(node, nodes.BoolOp) and all(isinstance(part, bool) for part in parts):
        return all(parts) if node.op == 'and' else any(parts)
    return None


def _quantity(value, unit, program):
    """A canonical value written in a unit, for a message: `10 h`, `0.5 kW`."""
    number = value / program.unit(unit).scale
    written = str(number.numerator) if number.denominator == 1 else digits(number)
    return f'{written} {unit}'.strip()
