"""The floor of each value of a plan for the comparisons that read it (`Plan.comparison_quantity`), from
the program alone: no floor depends on the state of a run (D6, docs/language/numerics.md).

- A value with a declared scale has that scale. A scale that reads a value is evaluated once, when the
  run starts (`Plan.comparison_scales`, which `Run.start` fills).
- A parameter or a local of an event, a flow of an event, and what each holds, have the floor of the
  declared scale, else the size of the declared unit, the same for each occurrence. A declared scale
  that reads a value counts with the largest value that the program gives it, else with that size.
- A value that a stage can define again has the largest floor of every definition that the program can
  make, the declared one first (`Floors.definitions`). A number captured in place of a formula counts
  with the size of the value's unit.
- A read of a collection that grows during the run has the largest floor of every member that the
  program can make (`Floors.members`): each occurrence of its event, and each flow at its endpoint, of
  a member or of an event whose end can name its store.

Each floor is found once. A read of a definition that names what only an occurrence holds (a flow or a
collection of the occurrence, a path through a stored value of it) counts with the size of the unit
of what it reads; a read through a parameter that names a member, with the largest floor of what it
can name on each member of the parameter's template.
"""

from __future__ import annotations

from contextlib import contextmanager

from ...core import expr as nodes
from ...core.comparisons import Comparisons
from ...expressions import evaluate
from ...program import parts as p
from ...program.check import Scope
from ...program.record import occurrence_owner
from ...program.refs import Elapsed, Expr, Formula, Local, Named, Path, Reduce, Root, This, spelled
from ..failures import InternalFault, Outside, SimulationError
from . import plan as plans

# What resolving the target or a read of a definition raises where the program names a value that has
# none (a capacity left out) or the run fails: such a read counts with the size of its unit. A plain
# error of that resolution is a defect of the engine, which leaves (`tests/engine/test_floor_definitions.py`).
UNRESOLVED = (Outside, SimulationError)


class Floors:
    """The floors of one plan's values (see the module), each found once."""

    def __init__(self, plan):
        self.plan = plan
        self._found = {}  # engine name -> (unit size, floor source)
        self._leaves = {}  # a name for what the plan holds under no name -> (unit size, floor source)
        self._members = {}  # (collection source, steps) -> the nodes of every member that it can have
        self._writers = None
        self._definitions = None
        self._event_flows = None
        self._probe = None
        # How the start of a run evaluates a declared scale that reads a value (`evaluating`).
        self._scales = []

    def copied(self, plan):
        """These floors for a run's plan (`plan.RunPlan`), which reads the declared scales that its run
        evaluates: what they have found so far, in tables of their own. What they find once for the
        whole program, and do not change after, they share."""
        found = Floors(plan)
        found._found, found._leaves = dict(self._found), dict(self._leaves)
        found._members = dict(self._members)
        found._writers = self._writers
        found._definitions, found._event_flows = self._definitions, self._event_flows
        return found

    @contextmanager
    def evaluating(self, scale_of):
        """While the start of a run evaluates its values (`Run.start`), a floor that reads a declared
        scale that reads a value asks the run for it: `scale_of(name, node)`, once."""
        self._scales.append(scale_of)
        try:
            yield
        finally:
            self._scales.pop()

    def of(self, name):
        """(unit size, floor source) of an engine name: a number, the node of a formula whose floor it
        has, or the nodes of the sides among which it can select."""
        found = self._found.get(name)
        if found is None:
            found = self._found[name] = self._floor(name)
        return found

    def _floor(self, name):
        plan = self.plan
        if name in self._leaves:
            return self._leaves[name]
        owner = occurrence_owner(name)
        if owner is not None and '|' not in name:
            return self._declared(owner, name)
        if name not in plan.values:
            return 1.0, 1.0
        value = plan.original(name)
        unit = self._unit(value.unit)
        if value.scale is not None:
            return unit, self._scale(name, value.scale)
        sides = self._sides(name, value, unit)
        if sides is not None:
            return unit, sides
        if name in plan.collections:
            floor = plan.collections[name].floor(plan, unit)
            if floor is not None:
                return unit, floor
        return unit, unit

    def _unit(self, spelling):
        return self.plan.units.scale(spelling) if spelling else 1.0

    def _scale(self, name, scale):
        """A value's declared scale, as the start of the run evaluates it, or as the program writes it
        where it reads no value."""
        plan = self.plan
        found = plan.comparison_scales.get(name)
        if found is None and not nodes.names(scale):
            found = float(evaluate(scale, {}, plan.units))
        if found is None:
            if not self._scales:
                raise InternalFault(f'{name}: a declared scale that reads a value, before the run starts')
            found = self._scales[-1](name, scale)
        return abs(found)

    # ---- what an occurrence holds -----------------------------------------------------------------

    def _declared(self, owner, name):
        """(unit size, floor) of what an occurrence holds (`member.event#k.rest`, or `#*` for any
        occurrence): of a parameter or a local, its declared scale, else its unit's size; of a flow or
        anything else, the size of its unit."""
        plan = self.plan
        steps = name[len(owner) + 1 :].split('.')
        member, _, event_name = owner.rpartition('#')[0].rpartition('.')
        declared = plan.events.get((member, event_name))
        event = declared[3] if declared is not None else None
        part = (
            next((x for x in (*event.params, *event.locals) if x.name == steps[0]), None) if event else None
        )
        value = plan.values.get(name)
        if value is not None:
            unit = self._unit(value.unit)
        elif isinstance(part, p.Flow):
            flow = next((leg for leg in part.legs if leg.name == steps[1]), part) if len(steps) > 2 else part
            unit = 1.0 if steps[-1] == 'served_fraction' else self._unit(flow.unit)
        elif isinstance(part, p.Value) and len(steps) == 1:
            unit = self._unit(plans._type_of(part.type)[0])
        else:
            unit = 1.0
        if isinstance(part, p.Value) and len(steps) == 1 and part.scale is not None:
            return unit, self._declared_scale(part.scale, unit)
        return unit, unit

    def _declared_scale(self, scale, unit):
        """The floor of a parameter or a local with a declared scale: its value where it reads no value;
        else the largest value that the program gives it, a choice among numbers the largest of them;
        else the size of the unit."""
        if not scale.reads:
            return abs(float(evaluate(scale.node, {}, self.plan.units)))
        if self._probe is None:
            # Every name is a number that the run gives (`Comparisons._sides`).
            self._probe = Comparisons(self.plan.units, named=lambda name: (1.0, 1.0))
        sides = self._probe._sides(scale.node)
        return unit if sides is None else float(Comparisons._largest(sides))

    # ---- every definition -------------------------------------------------------------------------

    def _sides(self, name, value, unit):
        """The floor source of a value that holds a formula or that a stage can define again: every
        definition that the program can make, the declared one first; None for a value that never holds
        a formula."""
        made = self.definitions().get(name, ())
        declared = value.node if value.kind == plans.FORMULA else None
        if declared is None and all(node is None for node in made):
            return None
        sides = list(dict.fromkeys(self._captured(name, unit) if n is None else n for n in (declared, *made)))
        return sides[0] if len(sides) == 1 else tuple(sides)

    def _captured(self, name, unit):
        """A node for a number captured in place of a value's formula: a quantity of its unit's size."""
        leaf = f'{name}|a captured number'
        self._leaves[leaf] = unit, unit
        return nodes.ref(leaf)

    def _possible_definitions(self):
        """Bind each assignment to its possible targets once. Classifying a read must not
        evaluate or bind a future formula just to learn whether it can replace that read."""
        if self._writers is None:
            targets, writers = set(), []
            for statement, checked in self.plan.paths.definitions:
                for scope in self._scopes(checked):
                    names = self._targets(statement.target, scope, statement.origin)
                    if names:
                        targets.update(names)
                        writers.append((names, statement, scope))
            self._writers = frozenset(targets), writers
        return self._writers

    @property
    def writable(self):
        """The member and root values that a stage can define again."""
        return self._possible_definitions()[0]

    def definitions(self):
        """{engine name: [node, ...]} of every definition that a stage of the program can make of a value
        of a member or of the root: the node of a formula over engine names, None for a number in place
        of a formula (of a request or a capacity). A stage of an event counts on each member that has
        the event, its reads of the occurrence standing for every occurrence (`_frame`). A definition
        of what an occurrence holds counts nowhere: its event declares its floor."""
        if self._definitions is None:
            self._definitions = False  # a definition whose node asks for a floor would loop
            found = {}
            for names, statement, scope in self._possible_definitions()[1]:
                node = None
                if isinstance(statement.value, Formula):
                    node = self._node(statement.value.expr, scope, statement.origin)
                for name in names:
                    found.setdefault(name, []).append(node)
            self._definitions = found
        if self._definitions is False:
            raise InternalFault('a definition of a stage reads a floor while the plan finds them')
        return self._definitions

    def _scopes(self, checked):
        """The scopes of the plan in which a body of the program runs: the setup's, or of each member
        with the event, in a frame of any of its occurrences; none for a trigger, which only starts."""
        if checked.trigger is not None:
            return []
        if checked.event is None:
            return [None]
        return (
            (checked.template, row, member, self._frame(member.id, checked.event, checked.template))
            for row, member in enumerate(checked.template.members)
        )

    @staticmethod
    def _frame(member, event, template):
        """The frame of any occurrence of an event of a member (`#*`): its parameters and locals that
        hold a number, a yes/no or a text, by the names that `_declared` reads."""
        owner = f'{member}.{event.name}#*'
        names = {
            part.name: ('value', f'{owner}.{part.name}')
            for part in (*event.params, *event.locals)
            if isinstance(part, p.Value)
            and part.kind != p.COLLECTION
            and not isinstance(part.type, (p.EntityType, p.OccurrenceType, p.DistributionType))
        }
        return plans.Frame(owner, names, Scope(template, event))

    def _targets(self, target, scope, origin):
        """The engine names that an assignment's target can name in a scope: of a path from the
        member, a member or the root, its value; of one that the run selects (by a parameter that names
        a member, a key or a test), the value on each member of its template; none of what an
        occurrence holds."""
        plan = self.plan
        if isinstance(target.start, (This, Named, Root)):
            try:
                point = plan.resolve(target, scope, origin)
            except UNRESOLVED:
                return ()
            return (point[1],) if point[0] == 'value' and occurrence_owner(point[1]) is None else ()
        template = self._template_of(target, scope)
        if template is None:
            return ()  # what an occurrence holds
        return tuple(
            node.name for node in self._each_member(template, target.steps, origin) if '#' not in node.name
        )

    def _template_of(self, path, scope, many=True):
        """The template of the members that the start of a path can name: of a parameter that names a
        member, its type's; of a member or (with `many`) of members of a collection, theirs; else
        None."""
        start = self.plan.paths.of(Path(path.start), self.plan._checked(scope)).found
        if start is None:
            return None
        if start.kind == 'member' and (many or not start.many):
            return start.part
        if start.kind == 'value' and isinstance(start.part.type, p.EntityType):
            return self.plan.program.template(start.part.type.template)
        return None

    def _each_member(self, template, steps, origin):
        """The refs of the values that the steps name from each member of a template."""
        found = []
        for member in template.members:
            try:
                point = self.plan.steps(('member', member.id), steps, origin)
            except UNRESOLVED:
                continue
            if point[0] == 'value':
                found.append(nodes.ref(point[1]))
        return tuple(found)

    def _node(self, expression, scope, origin):
        """The node of a definition's formula over engine names (`Plan.node`), each read of the
        occurrence standing for every occurrence: a parameter or a local by the name that `_declared`
        reads, a read through a parameter that names a member by what it can name on each member, any
        other read of the occurrence by the size of its unit."""
        plan = self.plan
        frame = scope[3] if scope is not None and len(scope) > 3 else None
        names = {}
        for name, read in expression.reads:
            bare = isinstance(read, Path) and isinstance(read.start, Local) and not read.steps
            if frame is not None and not (bare and read.start.name in frame.names) and _of_occurrence(read):
                names[name] = self._read_of_occurrence(read, scope, origin)
                continue
            try:
                names[name] = plan._bound(Expr(nodes.ref(name), ((name, read),)), scope, origin)[0]
            except UNRESOLVED:
                names[name] = self._sized(read, scope)
        return plans._renamed(expression.node, names)

    def _read_of_occurrence(self, read, scope, origin):
        if isinstance(read, Path):
            template = self._template_of(read, scope, many=False)
            if template is not None:
                members = self._each_member(template, read.steps, origin)
                if members:
                    leaf = f'{scope[3].owner}|{spelled(read)}'
                    self._leaves[leaf] = self._domain(read, scope), members
                    return nodes.ref(leaf)
        return self._sized(read, scope)

    def _sized(self, read, scope):
        """A node for a read that counts with the size of its unit."""
        size = self._domain(read, scope)
        owner = scope[3].owner if scope is not None and len(scope) > 3 else scope[2].id if scope else ''
        leaf = f'{owner}|{spelled(read)}|its unit'
        self._leaves[leaf] = size, size
        return nodes.ref(leaf)

    def _domain(self, read, scope):
        """The size of the unit of what a read gives: of a path, of its domain; of a sum, a least or a
        largest value, of what it reduces; one for a count, a test, a time and anything else."""
        path = read if isinstance(read, Path) else read.source if isinstance(read, Reduce) else None
        if path is None or (isinstance(read, Reduce) and read.op not in ('sum', 'min', 'max')):
            return 1.0
        try:
            domain = self.plan.paths.of(path, self.plan._checked(scope)).domain
        except UNRESOLVED:
            return 1.0
        scale = getattr(domain, 'scale', None)
        return float(scale) if scale else 1.0

    # ---- every member -----------------------------------------------------------------------------

    def members(self, source, steps):
        """The nodes of what the steps name from every member that a collection that grows during the
        run can have (`Collection.floor`): of the occurrences of an event, from any occurrence of it
        (`_declared`), or through a parameter that names a member, from each member of its template; of
        the flows of an endpoint, from each flow of a member that meets it and from any flow of an event
        whose end can name its store."""
        key = source, tuple(steps)
        found = self._members.get(key)
        if found is None:
            if source[0] == 'occurrences':
                found = self._occurrences(source[1], source[2], tuple(steps))
            else:
                found = self._flows(source[1], source[2], tuple(steps))
            self._members[key] = found
        return found

    def _occurrences(self, member, event_name, steps):
        if not steps:
            return ()
        event = self.plan.events[(member, event_name)][3]
        param = next((x for x in event.params if x.name == steps[0]), None)
        if param is not None and isinstance(param.type, p.EntityType):
            template = self.plan.program.template(param.type.template)
            return self._each_member(template, steps[1:], 'a member that an occurrence can name')
        return (nodes.ref(f'{member}.{event_name}#*.' + '.'.join(steps)),)

    def _flows(self, store, side, steps):
        plan = self.plan
        found = [
            nodes.ref(plan.project(('flow', connection), steps))
            for connection in plan._incident.get((store, side), ())
        ]
        owner = occurrence_owner(store)
        if owner is None:
            flows = self.event_flows().get((store, side), ())
        else:
            member, _, event_name = owner.rpartition('#')[0].rpartition('.')
            local = store[len(owner) + 1 :]
            flows = [
                flow
                for flow, end, at in _event_flows(member, event_name, plan.events[(member, event_name)][3])
                if at == side and isinstance(end, Path) and isinstance(end.start, Local)
                if end.start.name == local and not end.steps
            ]
        found += [nodes.ref('.'.join((flow, *steps))) for flow in flows]
        return tuple(dict.fromkeys(found))

    def event_flows(self):
        """{(store, side): [the name of any flow of an event whose end can name the store, `#*`]}, found
        once: from each member that has the event (`Plan._reached`)."""
        if self._event_flows is None:
            found = {}
            plan = self.plan
            for (member_id, event_name), (template, row, member, event) in plan.events.items():
                for flow, end, side in _event_flows(member_id, event_name, event):
                    origin = event.origin or event.name
                    for point in plan._reached(end, (template, row, member), event, origin):
                        if point[0] == 'value':
                            found.setdefault((point[1], side), []).append(flow)
            self._event_flows = found
        return self._event_flows


def _of_occurrence(read):
    """Whether a read of a definition in a stage of an event reads what the occurrence holds."""
    if isinstance(read, Elapsed):
        return plans._uses(read.value, Local)
    return plans._uses(read, Local)


def _event_flows(member, event_name, event):
    """(the name of the flow or leg of any occurrence, its end, the side at which it meets that end) of
    each flow of an event."""
    for part in event.locals:
        if isinstance(part, p.Flow):
            for leg in part.legs or (part,):
                name = f'{member}.{event_name}#*.{part.name}' + (f'.{leg.name}' if part.legs else '')
                for end, side in plans.flow_sides(leg):
                    yield name, end, side
