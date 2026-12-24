"""Engines with one wrong rule each: what the relations must report.

A broken engine is the engine under test behind a door that changes one rule: what the program means, a setting of
the run, how a record reads, or how a run resumes. So no fault here names a part inside an engine, and the
faults also show that the relations judge another engine. `FAULTS` gives for each relation the fault that it
must report, and `Broken(fault)` is the door.
"""

from __future__ import annotations

from dataclasses import fields, is_dataclass, replace

from napkin.core import expr as nodes
from napkin.program import parts as p
from napkin.program.checkpoint import Checkpoint
from napkin.program.refs import THIS, Named, Path, Reduce


class Broken:
    """The door of an engine with one wrong rule. `fault` is a class with some of the functions `program`,
    `configuration`, `read` and `resume`."""

    def __init__(self, fault, door=None):
        if door is None:
            from napkin import engine as door
        self.door, self.fault = door, fault

    def program(self, program):
        change = getattr(self.fault, 'program', None)
        return program if change is None else change(program)

    def run(self, program, configuration, breakpoints=()):
        change = getattr(self.fault, 'configuration', None)
        if change is not None:
            configuration = change(program, configuration)
        return self.door.run(self.program(program), configuration, breakpoints)

    def resume(self, program, checkpoint):
        change = getattr(self.fault, 'resume', None)
        if change is not None:
            checkpoint = change(program, checkpoint)
        found = self.door.resume(self.program(program), checkpoint)
        if change is None or isinstance(found, Checkpoint):
            return found
        # The entries of the edits by which the fault works are no part of the wrong rule.
        return replace(found, trace=tuple(entry for entry in found.trace if entry.kind != 'edit'))

    def read(self, record, program, keys, times):
        found = self.door.read(record, program, keys, times)
        change = getattr(self.fault, 'read', None)
        return found if change is None else change(self.door, record, program, keys, times, found)


# ---- changes of a program ---------------------------------------------------------------------------------


def parts(value, change):
    """A part of a program in which `change` gives another for each part, from the inner ones to the outer."""
    if isinstance(value, tuple):
        return tuple(parts(item, change) for item in value)
    if not is_dataclass(value):
        return value
    made = {item.name: parts(getattr(value, item.name), change) for item in fields(value)}
    other = {name: found for name, found in made.items() if found is not getattr(value, name)}
    return change(replace(value, **other) if other else value)


def expression(node, change):
    """An expression in which `change` gives another for each node, from the inner ones to the outer."""

    def of(field):
        if isinstance(field, tuple):
            return tuple(of(item) for item in field)
        return expression(field, change) if isinstance(field, nodes.Node) else field

    return change(nodes.made(type(node), *(of(getattr(node, name)) for name in node.FIELDS)))


def with_node(expr, change):
    """An `Expr`, or the one of a `Formula`, with another node."""
    if isinstance(expr, p.Formula):
        return replace(expr, expr=with_node(expr.expr, change))
    return replace(expr, node=change(expr.node))


def times_number(node, number):
    return nodes.binary('mul', node, nodes.const(number))


def with_tolerance(configuration, tolerance):
    return replace(configuration, numerics=replace(configuration.numerics, rtol=tolerance))


def ranked(program, key):
    """The program in which each endpoint that shares serves its flows one after the other, by `key` of their
    names and their numbers."""

    def in_template(template):
        def at(value):
            if not isinstance(value, p.Value):
                return value
            other = {}
            for side, end in (('outflow', 'source'), ('inflow', 'sink')):
                here = [
                    Path(THIS, (value.name,)),
                    *(Path(Named(m.id), (value.name,)) for m in template.members),
                ]
                flows = [
                    flow.name
                    for flow in template.flows
                    if flow.kind == p.DIRECTED
                    and getattr(flow, end) in (here if len(here) == 2 else here[:1])
                ]
                setting = getattr(value, side) or p.Endpoint()
                if len(flows) > 1 and isinstance(setting.allocation, p.Proportional):
                    order = sorted(range(len(flows)), key=lambda k, flows=flows: key(flows[k], k))
                    items = tuple(Path(THIS, (flows[k],)) for k in order)
                    other[side] = replace(setting, allocation=p.Priority(items))
            return replace(value, **other) if other else value

        return replace(template, values=tuple(map(at, template.values)))

    return replace(program, templates=tuple(map(in_template, program.templates)))


# ---- the faults ---------------------------------------------------------------------------------------------


class ToleranceOfTheWholeModel:
    """The tolerance of a run grows with the number of its flows."""

    def configuration(program, configuration):
        flows = sum(len(template.flows) * len(template.members) for template in program.templates)
        return with_tolerance(configuration, 1e-5 * flows**2)


class LineBetweenMoments:
    """The record keeps the values at the moments, and a report draws a line between two."""

    def read(door, record, program, keys, times, found):
        moments = sorted({0.0, float(record.end), *(float(e.t) for e in record.trace if e.kind == 'commit')})
        kept = door.read(record, program, keys, moments)

        def line(reading, t):
            k = max(k for k, at in enumerate(moments) if at <= t)
            if k + 1 == len(moments):
                return reading.values[k]
            (a, b), (x, y) = moments[k : k + 2], reading.values[k : k + 2]
            return x + (y - x) * (t - a) / (b - a) if isinstance(x, float) and isinstance(y, float) else None

        made = []
        for key, reading, at in zip(keys, found, kept):
            values = [line(at, float(t)) for t in times] if len(key.steps) == 1 else [None] * len(times)
            values = tuple(y if x is None else x for x, y in zip(values, reading.values))
            made.append(replace(reading, values=values))
        return tuple(made)


class RoundedWrite:
    """A stage that writes a number that it reads rounds it."""

    def program(program):
        numbers = {
            value.name
            for template in program.templates
            for value in template.values
            if isinstance(value.type, p.Number) and value.kind == p.STATE
        }

        def rounds(part):
            if isinstance(part, p.Assign) and isinstance(part.value, p.Expr):
                reads = [read for _, read in part.value.reads if isinstance(read, Path)]
                if (
                    isinstance(part.value.node, nodes.Ref)
                    and reads
                    and reads[0].steps[-1:]
                    and reads[0].steps[-1] in numbers
                ):
                    return replace(
                        part, value=with_node(part.value, lambda node: times_number(node, 1 + 1e-5))
                    )
            return part

        return parts(program, rounds)


class FirstDeclaredFirst:
    """An endpoint serves its flows in the order in which the text declares them."""

    def program(program):
        return ranked(program, lambda name, k: k)


class FirstNameFirst:
    """An endpoint serves its flows in the order of their names."""

    def program(program):
        return ranked(program, lambda name, k: name)


class HashOrder:
    """An endpoint serves its flows in the order of a set of their names, which each process has its own of."""

    def program(program):
        return ranked(program, lambda name, k: hash(name))


class SpelledUnit:
    """A literal counts in the first unit of its dimension, whatever its unit."""

    def program(program):
        first = {}
        for unit in program.units:
            first.setdefault(unit.dimension, unit.name)
        names = {unit.name: first[unit.dimension] for unit in program.units}

        def unconverted(node):
            if isinstance(node, nodes.Call) and node.function == 'q':
                return nodes.call('q', (node.args[0], nodes.const(names[node.args[1].value])))
            return node

        def change(part):
            return (
                with_node(part, lambda node: expression(node, unconverted))
                if isinstance(part, p.Expr)
                else part
            )

        return parts(program, change)


class WideBand:
    """Two values are equal within a thousandth of the declared unit."""

    def configuration(program, configuration):
        return replace(configuration, numerics=replace(configuration.numerics, atol_factor=1e-3))


class BandOfOneSize:
    """Two values are equal within one amount, whatever their unit."""

    def configuration(program, configuration):
        sizes = [unit.scale for unit in program.units if dict(unit.dimension).get('time') is None]
        factor = min(1e-2, 1e-3 / float(max(sizes, default=1)))
        return replace(configuration, numerics=replace(configuration.numerics, atol_factor=factor))


class LateStage:
    """A stage runs 0.01 h after it comes due, in a slow model as in a quick one."""

    def program(program):
        hour = next((unit for unit in program.units if dict(unit.dimension) == {'time': 1}), None)
        if hour is None:
            return program
        more = nodes.call('q', (nodes.const(0.01 / float(hour.scale)), nodes.const(hour.name)))

        def late(part):
            if isinstance(part, p.After):
                return replace(
                    part, delay=with_node(part.delay, lambda node: nodes.binary('add', node, more))
                )
            return part

        return parts(program, late)


class RoundedNumber:
    """A setting that is a number is rounded when it is captured."""

    def program(program):
        def rounds(part):
            if isinstance(part, p.Flow):
                other = {
                    name: with_node(getattr(part, name), lambda node: times_number(node, 1 + 1e-4))
                    for name in ('request', 'capacity')
                    if isinstance(getattr(part, name), p.Expr)
                }
                return replace(part, **other)
            return part

        return parts(program, rounds)


class StaleFormula:
    """A named formula keeps the value that it has at 0 h."""

    def program(program):
        def keeps(part):
            if isinstance(part, p.Value) and part.kind == p.FORMULA and isinstance(part.init, p.Formula):
                return replace(part, kind=p.STATE, init=part.init.expr)
            return part

        return parts(program, keeps)


class BandOnOneSide:
    """`a >= b` holds from a thousandth below `b`, and `b <= a` from `b`."""

    def program(program):
        def wide(node):
            if isinstance(node, nodes.Compare) and node.ops == ('ge',):
                left, right = node.operands
                return nodes.compare(['ge'], [times_number(left, 1.001), right])
            return node

        def change(part):
            return with_node(part, lambda node: expression(node, wide)) if isinstance(part, p.Expr) else part

        return parts(program, change)


class ToleranceOfTheHorizon:
    """The tolerance of a run is a part of its horizon."""

    def configuration(program, configuration):
        return with_tolerance(configuration, 1e-4 * float(configuration.request.horizon))


class ToleranceOfTheStep:
    """The tolerance of a run is a part of its step cap."""

    def configuration(program, configuration):
        return with_tolerance(configuration, 1e-3 * float(configuration.numerics.max_step))


class ToleranceOfTheRecord:
    """A run that records some values only is less exact."""

    def configuration(program, configuration):
        return configuration if configuration.request.everything else with_tolerance(configuration, 1e-3)


class RoundedRestore:
    """A checkpoint keeps five digits of each stored number."""

    def resume(program, checkpoint):
        stored = {
            f'{member.id}.{value.name}'
            for template in program.templates
            for value in template.values
            if value.kind == p.STATE
            for member in template.members
        }
        for name, value in checkpoint.state.values:
            if name in stored and isinstance(value, float) and float(f'{value:.5g}') != value:
                checkpoint = checkpoint.edit(name, float(f'{value:.5g}'))
        return checkpoint


def without_ranges(program, chosen):
    """The program in which the stored values of the templates that `chosen` accepts have no range."""

    def change(part):
        if isinstance(part, p.Template) and chosen(part):
            values = [
                replace(v, lower=None, upper=None)
                if v.kind == p.STATE and isinstance(v.type, p.Number)
                else v
                for v in part.values
            ]
            return replace(part, values=tuple(values))
        return part

    return parts(program, change)


class TemplateWithNoRanges:
    """The members of a template do not get the ranges of its values."""

    def program(program):
        return without_ranges(program, lambda template: template.name[0].isupper())


class NoRanges:
    """No stock stops at its bounds."""

    def program(program):
        return without_ranges(program, lambda template: True)


class SharedRequest:
    """The members of a template divide its requests among them."""

    def program(program):
        def change(part):
            if not isinstance(part, p.Template) or len(part.members) < 2:
                return part
            count = 1 / len(part.members)
            flows = [
                flow
                if flow.request is None
                else replace(flow, request=with_node(flow.request, lambda node: times_number(node, count)))
                for flow in part.flows
            ]
            return replace(part, flows=tuple(flows))

        return parts(program, change)


class GreatestOfAll:
    """A `sum` gives the greatest value of its collection."""

    def program(program):
        def change(part):
            return replace(part, op='max') if isinstance(part, Reduce) and part.op == 'sum' else part

        return parts(program, change)


class SmallPipe:
    """A flow carries one of its unit at most."""

    def program(program):
        def change(part):
            if isinstance(part, p.Flow) and part.kind == p.DIRECTED and part.capacity is None:
                one = nodes.call('q', (nodes.const(1), nodes.const(part.unit)))
                return replace(part, capacity=p.Expr(one))
            return part

        return parts(program, change)


class Leak:
    """A stock loses a ten thousandth of a unit in an hour that no flow carries."""

    def read(door, record, program, keys, times, found):
        return tuple(
            replace(
                reading,
                values=tuple(
                    x - 1e-4 * float(t) if isinstance(x, float) else x for x, t in zip(reading.values, times)
                ),
            )
            if len(key.steps) == 1
            else reading
            for key, reading in zip(keys, found)
        )


# {the name of a relation: a fault that it must report}
FAULTS = {
    'joined': ToleranceOfTheWholeModel,
    'idle': LineBetweenMoments,
    'rewritten': RoundedWrite,
    'reordered': FirstDeclaredFirst,
    'renamed': FirstNameFirst,
    'respelled': SpelledUnit,
    'redeclared': WideBand,
    'scaled': BandOfOneSize,
    'slowed': LateStage,
    'constant_formulas': RoundedNumber,
    'named_formulas': StaleFormula,
    'restated': BandOnOneSide,
    'templated': TemplateWithNoRanges,
    'repeated': SharedRequest,
    'expanded': GreatestOfAll,
    'halved': SmallPipe,
    'longer': ToleranceOfTheHorizon,
    'restarted': LineBetweenMoments,
    'stepped': ToleranceOfTheStep,
    'selected': ToleranceOfTheRecord,
    'resumed': RoundedRestore,
    'resumed_elsewhere': HashOrder,
    'conserved': Leak,
    'limited': NoRanges,
    'served': SmallPipe,
}
