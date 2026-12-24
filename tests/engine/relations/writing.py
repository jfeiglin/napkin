"""Relations between two ways to write one model, or a model beside another: the runs must agree.

Each relation takes a `Case` (`runs.py`) and the engine to ask, and gives the list of the differences: empty
when the relation holds. Its docstring gives the sentence of the documents from which it follows, and what may
differ. The tolerance of the values and of the times is that of `runs.differences`, with its reason there. A
relation that says nothing about a model raises `NotApplicable`.

Unless a docstring says more, two things may differ, and no relation reports them: the times by less than
`MOVED`, and the marks of a near-tie, because a comparison inside its band can decide differently when the
steps of the run move (docs/language/numerics.md, "Reproducibility").
"""

from __future__ import annotations

import random
import re
from dataclasses import replace
from fractions import Fraction

from napkin.model.language import nodes as n
from napkin.model.language.parse import DISTRIBUTIONS, parse
from napkin.program.record import Key
from tests.engine.relations.runs import CURVE, MOVED, NotApplicable, apart, differences, numeric, times_of
from tests.engine.relations.tree import FIXED, Renaming, declared, distinct, mapped, own_order, walk, write

SETUP = re.compile(r'^setup\[(\d+)\]')
HEAD = re.compile(r'\w+')
SETTINGS = ('request', 'capacity')


def lines(text):
    """The lines of a text at the top level."""
    return parse(text).items


def fresh(tree, name, units=()):
    """A name like `name` that a tree does not use."""
    taken = {found.name for found in walk(tree) if hasattr(found, 'name')} | set(declared(tree)) | set(units)
    while name in taken or name in FIXED:
        name += '_z'
    return name


def head(decision):
    """The top-level name to which a decision belongs."""
    return HEAD.match(decision.owner or decision.part).group()


def draws(tree):
    return any(isinstance(node, n.Method) and node.name == 'draw' for node in walk(tree))


def templates_of(tree):
    """The names of the templates of a tree."""
    return {item.name for item in tree.items if isinstance(item, n.Entity) and item.name[0].isupper()}


def is_instance(item, templates):
    """Whether a line of the top level is a member of a template, written by hand."""
    return (
        isinstance(item, n.Declaration)
        and item.value is None
        and isinstance(item.type, n.NamedType)
        and item.type.name in templates
    )


# ---- a model beside another ------------------------------------------------------------------------


def joined(first, second, engine):
    """**Two independent models in one text** give for each part what it gives alone: the values, the decisions
    of each part in their order, their times and the draws.

    "Each endpoint shares among its own flows by its own rule" (docs/language/flows-and-solvers.md), and no
    formula, stage or setting of one model reads a value of the other. A stop of one part stops the whole at that time, so the whole stops at the first stop.

    What differs, and why it is no fault: the numbers of the starts of the setup scope (`setup[k]`) and of the
    connections, the rounds of one time, and the order of two decisions of different parts at one time. The
    seed, the place and the owner key a draw. So the names of the second model change first, and that text alone
    is what its part of the whole must give."""
    if first.units != {**first.units, **{k: v for k, v in second.units.items() if k in first.units}}:
        raise NotApplicable('a unit has two sizes')
    a, b = first.tree, second.tree
    names = distinct(b, second.tables, second.units, taken=(*declared(a), *own_order(first.tables)))
    b = names.text(b)
    files = {file: f'z_{file}' for file in second.tables}
    b = mapped(b, lambda node: replace(node, file=files[node.file]) if isinstance(node, n.Table) else node)
    tables = {files[file]: text for file, text in names.tables(second.tables).items()}
    tops = [{item.name for item in tree.items if hasattr(item, 'name')} for tree in (a, b)]
    if tops[0] & tops[1]:
        raise NotApplicable('two members of the top level have one name that cannot change')
    starts = [sum(isinstance(item, n.Start) for item in tree.items) for tree in (a, b)]
    if first.seed is not None and starts[0] and any(draws(i) for i in b.items if isinstance(i, n.Start)):
        raise NotApplicable('a draw in the setup scope has its number in its place')
    settings = {
        'units': {**first.units, **second.units},
        'seed': first.seed,
        'horizon': min(first.end, second.end),
        'step': min(x.configuration.numerics.max_step for x in (first, second)),
    }
    whole = replace(
        first,
        text=write(replace(a, items=(*a.items, *(i for i in b.items if not isinstance(i, n.Scenario))))),
        tables={**first.tables, **tables},
        **settings,
    )
    alone = [
        engine.answer(replace(first, **settings)),
        engine.answer(replace(second, text=write(b), tables=tables, **settings)),
    ]
    found, both = [], engine.answer(whole)
    stops = sorted((x.stop for x in alone if x.stop is not None), key=lambda stop: stop[1])
    if (both.stop is None) != (not stops):
        return [f'the parts stop at {stops}, and the whole at {both.stop}']
    until = settings['horizon']
    if stops:
        near = [kind for kind, t in stops if apart(t, stops[0][1]) <= 0]
        if both.stop[0] not in near or apart(both.stop[1], stops[0][1]) > 0:
            return [f'the parts stop at {stops}, and the whole at {both.stop}']
        until = stops[0][1] - 4 * MOVED

    def later(text):
        return SETUP.sub(lambda found: f'setup[{int(found[1]) + starts[0]}]', text)

    def belongs(k):
        def test(decision):
            start = SETUP.match(decision.part)
            return (int(start[1]) >= starts[0]) == k if start else head(decision) in tops[k]

        return test

    for k, (part, name) in enumerate(zip(alone, (str, later))):
        mine = differences(part, both, name=name, until=until, decided=belongs(k))
        found += [f'{"the second" if k else "the first"} part: {text}' for text in mine]
    return found


IDLE = """{name}:
    seen = 0
    drawn: h = 0 h
    idle = event(delay: h):
        after delay:
            this.seen += 1
            this.drawn = uniform(1 h, 2 h).draw()
"""


def idle_text(case, times):
    """The case with an entity of its own whose event writes, at each of the times, values that nothing reads.
    Gives the case and the name of the entity."""
    name = fresh(case.tree, 'aside', case.units)
    starts = ''.join(f'{name}.idle.start({float(t)!r} h)\n' for t in times)
    items = lines(IDLE.format(name=name) + starts)
    if 'h' not in case.units:
        raise NotApplicable('the text has no hours')
    return case.written(replace(case.tree, items=(*case.tree.items, *items))), name


def moments(answer, most=4):
    """Times at which another event of a run matters: some moments of the run, and times between them."""
    end = answer.end
    at = sorted({d.t for d in answer.decisions if 0 < d.t < end})
    at = at[:: 1 + len(at) // (most // 2)]
    return sorted({*at, *(round(end * x, 9) for x in (0.31, 0.62, 0.87))})


def idle(case, engine, times=None):
    """**An event that writes a value that nothing reads** changes no other value, decision, time or draw, at
    any time: at a moment of the run or between two.

    "A moment where nothing changes for the value changes no answer" (docs/design/decisions.md, change 47), "An
    empty event, a selection of what to record, or a checkpoint and resume must give the same decision"
    (change 27), and a draw of its own "moves no other draw" (docs/language/values-and-types.md, "The run
    mode")."""
    plain = engine.answer(case)
    changed, name = idle_text(case, moments(plain) if times is None else times)
    other = engine.answer(changed)
    return differences(plain, other, decided=lambda d: head(d) != name)


def rewritten(case, engine):
    """**A stage that writes the value that is there** changes no value, decision, time or draw.

    "A stage that writes the value that is there changes nothing, so it builds no set again"
    (docs/language/numerics.md, "The band rule"), and "`elapsed` restarts only when a stage commits a value that
    differs from the value before the stage" (docs/language/events.md, "History of an event"). Each member gets
    an event that writes its stored values, the levels of its stocks too, at some times of the run."""
    plain = engine.answer(case)
    solved = {
        node.name
        for solver in walk(case.tree)
        if isinstance(solver, n.Solver)
        for node in walk(solver.solve_for)
        if isinstance(node, n.Member)
    }
    name, items, found = fresh(case.tree, 'again', case.units), [], False
    for item in case.tree.items:
        if isinstance(item, n.Entity):
            kept = [
                m.name for m in item.members if is_stored(m, templates_of(case.tree)) and m.name not in solved
            ]
            if kept:
                found = True
                rows = ''.join(f'            this.{value} = this.{value}\n' for value in kept)
                event = lines(
                    f'x:\n    {name} = event():\n'
                    + ''.join(
                        f'        when t >= {float(t)!r} h:\n            this.{name}.start()\n'
                        '            reset when false\n'
                        for t in moments(plain)
                    )
                    + f'        after 0 h:\n{rows}'
                )[0].members
                items.append(replace(item, members=(*item.members, *event)))
                continue
        items.append(item)
    if not found:
        raise NotApplicable('no member holds a stored value')
    other = engine.answer(case.written(replace(case.tree, items=tuple(items))))
    return differences(plain, other, decided=lambda d: f'.{name}' not in d.part)


def is_stored(member, templates):
    """Whether a line of an entity declares a stored value that a stage can write."""
    if not isinstance(member, n.Declaration) or member.modifier:
        return False
    if isinstance(member.type, (n.FormulaType, n.DistributionType, n.CollectionType)):
        return False
    if isinstance(member.type, n.NamedType) and member.type.name in templates:
        return False
    value = member.value
    if isinstance(value, (n.Formula, n.Collection)):
        return False
    return not (isinstance(value, n.Call) and value.function in DISTRIBUTIONS)


# ---- the order and the names ------------------------------------------------------------------------


def shuffled(items, rng, held):
    """The items in a random order in which those that `held` accepts keep their order among themselves."""
    order = list(items)
    rng.shuffle(order)
    kept = iter([item for item in items if held(item)])
    return tuple(next(kept) if held(item) else item for item in order)


def reordered(case, engine, seed=0):
    """**Another order of the declarations** changes nothing.

    "Starting values at the top level and in members follow their dependencies, not the order of the file" and
    "The order of the files never decides" (docs/language/values-and-types.md). The sharing of an endpoint and
    the relations of a solver have no order of their own.

    The language gives an order a meaning in these places, and they keep it: the members of a template and the
    rows of a table (their creation numbers), the starts of the setup scope and the triggers ("Occurrences that
    started together go in the order of their `.start` statements"), the steps, the locals and the statements
    of an event, the arguments of `priority(...)`, the objectives of a solver, the cases of a status and of a
    `switch`, and the members of an enum (the first declared wins a tie). A lookup of a flow by its creation
    number reads the order of the flows: the relation says nothing about such a text."""
    if any(isinstance(node, n.Member) and node.name == 'flows' for node in walk(case.tree)) and any(
        isinstance(node, n.Method) and node.name == 'at' for node in walk(case.tree)
    ):
        raise NotApplicable('a text that can look a flow up by its number')
    rng, templates = random.Random(seed), templates_of(case.tree)

    def fires(node):
        return any(isinstance(found, n.Trigger) for found in walk(node))

    def held(item):
        fixed = isinstance(item, (n.Scenario, n.Table, n.Start, n.Use, n.Status))
        return fixed or is_instance(item, templates) or fires(item)

    def moved(node):
        if isinstance(node, n.Entity):
            return replace(node, members=shuffled(node.members, rng, held))
        if isinstance(node, (n.Flow, n.Declaration)):
            node = replace(node, properties=shuffled(node.properties, rng, lambda _: False))
        if isinstance(node, n.Flow):
            return replace(node, legs=shuffled(node.legs, rng, lambda _: False))
        if isinstance(node, n.Solver):
            fields = ('inputs', 'solve_for', 'constraints')
            return replace(node, **{f: shuffled(getattr(node, f), rng, lambda _: False) for f in fields})
        return node

    tree = mapped(case.tree, moved)
    first, rest = tree.items[:1], tree.items[1:]
    other = case.written(replace(tree, items=(*first, *shuffled(rest, rng, held))))
    return differences(engine.answer(case), engine.answer(other))


def renamed(case, engine):
    """**Other names** change nothing. The new names have the opposite alphabetical order.

    No rule of the language reads the spelling of a name, but for two things, which the new names keep: the first letter of a template and of a member of an enum, and the id of a row of a table, whose
    order is the order of the rows (docs/language/values-and-types.md, "Tables"). The name of
    its place keys a draw ("The run mode"), so the relation asks for a median run."""
    keep = own_order(case.tables) | set(case.units)
    names = sorted(name for name in declared(case.tree) if name not in keep)
    taken = keep | FIXED
    other = {}
    for k, name in enumerate(reversed(names)):
        letter = 'V' if name[0].isupper() else 'v'
        found = f'{letter}{k:04d}'
        while found in taken:
            found += '_'
        other[name] = found
    change = Renaming(other)
    median = replace(case, seed=None)
    changed = median.written(change.text(case.tree), tables=change.tables(case.tables))
    return differences(engine.answer(median), engine.answer(changed), name=change.path)


# ---- units and sizes ----------------------------------------------------------------------------------


def sized(unit):
    """(the dimension, the size) of a unit of a table of units."""
    return (unit[0], Fraction(unit[1])) if isinstance(unit, tuple) else (unit, Fraction(1))


def decimal(value):
    """The text of an exact number with a finite decimal."""
    digits = 0
    while value.denominator != 1:
        value, digits = value * 10, digits + 1
        if digits > 400:
            raise NotApplicable('a number has no finite decimal')
    text = str(abs(value.numerator)).rjust(digits + 1, '0')
    text = f'{text[: len(text) - digits]}.{text[len(text) - digits :]}' if digits else text
    return ('-' if value < 0 else '') + text


def spelled(node, factor, unit=None):
    """A literal with `factor` times its number, in another unit run or its own."""
    exact = node.exact * factor
    unit = {} if unit is None else {'unit': unit}
    return replace(node, value=float(exact), exact=exact, written=decimal(exact), **unit)


def thousandths(case):
    """({a unit: the name of its thousandth part}, the units of the text and these)."""
    names, units = {}, dict(case.units)
    for unit, spec in case.units.items():
        dimension, size = sized(spec)
        names[unit] = fresh(case.tree, f'milli_{unit}', units)
        units[names[unit]] = (dimension, size / 1000)
    return names, units


def respelled(case, engine):
    """**Another spelling of the quantities** (`5000 mL` for `5 L`) changes nothing.

    "A quantity is its dimension and its exact value in the canonical unit, not its spelling"
    (docs/language/values-and-types.md, "Units and quantities"), and "An authored literal contributes no floor
    to a comparison, whatever its unit" (docs/language/numerics.md, "Exact literals"). The value of a
    declaration with no type gives it its declared unit, so it keeps its spelling."""
    small, units = thousandths(case)
    kept = kept_literals(case.tree)

    def other(node):
        if isinstance(node, n.Quantity) and id(node) not in kept and node.unit[0][1] in small:
            return spelled(node, 1000, (('', small[node.unit[0][1]]), *node.unit[1:]))
        return node

    return differences(
        engine.answer(case), engine.answer(case.written(mapped(case.tree, other), units=units))
    )


def kept_literals(tree):
    """The identities of the literals that give a declaration or a capture its unit."""
    found = set()
    for node in walk(tree):
        gives = (
            isinstance(node, n.Declaration) and node.type is None and not isinstance(node.value, n.Formula)
        )
        if gives or isinstance(node, n.Capture):
            found |= {id(literal) for literal in walk(node.value) if isinstance(literal, n.Quantity)}
    return found


def redeclared(case, engine):
    """**Smaller declared units** (`water: mL` for `water: L`) change no value beyond the tolerance.

    "Units of display never change an answer" (docs/language/numerics.md, "What a scale can change"). A
    declared unit is part of the model: it is the floor of the comparisons of a value with no scale, so the
    bands become narrower. A decision that a band makes can move by the time that the value takes to cross its
    band, which is less than `MOVED` here."""
    small, units = thousandths(case)
    templates = templates_of(case.tree)
    changed = set()  # the names of the values, of which each declaration changes

    def first(unit):
        while isinstance(unit, n.UnitOp):
            unit = unit.left
        return unit

    def in_thousandths(unit):
        if isinstance(unit, n.UnitOp):
            return replace(unit, left=in_thousandths(unit.left))
        return small[unit]

    def typed(node):
        """Another type of a value, or None for a type with no unit of the text."""
        if isinstance(node, (n.FormulaType, n.DistributionType)):
            of = typed(node.of)
            return None if of is None else replace(node, of=of)
        if isinstance(node, n.NamedType) and node.name in small and node.name not in templates:
            return replace(node, name=small[node.name])
        if isinstance(node, n.UnitType) and first(node.unit) in small:
            return replace(node, unit=in_thousandths(node.unit))
        return None

    def bare(node):
        """A bare number of a declaration, in the smaller unit."""
        if isinstance(node, n.Number):
            return spelled(node, 1000)
        if isinstance(node, n.Unary):
            return replace(node, operand=bare(node.operand))
        if isinstance(node, n.Method) and node.name == 'draw':
            return replace(node, base=bare(node.base))
        if isinstance(node, n.Call) and node.function in DISTRIBUTIONS:
            ratio = 1 if node.function == 'lognormal' else None  # its second number is a ratio
            return replace(node, args=tuple(x if k == ratio else bare(x) for k, x in enumerate(node.args)))
        return node

    def other(node):
        if not isinstance(node, (n.Declaration, n.Param, n.Unknown)):
            return node
        made = typed(node.type)
        if made is None:
            return node
        changed.add(node.name)
        fields = {'type': made}
        for name in ('value', 'scale'):
            if getattr(node, name, None) is not None:
                fields[name] = bare(getattr(node, name))
        if node.range is not None:
            low, high = node.range.low, node.range.high
            fields['range'] = replace(node.range, low=low and bare(low), high=high and bare(high))
        return replace(node, **fields)

    tree = mapped(case.tree, other)
    if any(
        isinstance(x, n.Property) and x.path[-1] in changed and bare(x.value) != x.value for x in walk(tree)
    ):
        raise NotApplicable('a member gives a bare number, whose unit its template declares')
    if case.tables:
        raise NotApplicable('a cell of a table gives a bare number, whose unit its template declares')
    if not changed:
        raise NotApplicable('the text declares no unit')
    return differences(engine.answer(case), engine.answer(case.written(tree, units=units)))


def scaled(case, engine, factor=1000):
    """**A model with each quantity of one dimension `factor` times as large** gives each value `factor` times
    as large, and the same decisions at the same times. The text is the same but for the name of its unit,
    which is larger: so each literal, each floor and each scale grows together.

    Each rule of the language compares two quantities of one dimension, and each tolerance follows a scale: the
    comparison band, the residue of a contact, the rate that keeps a stock on its bound
    (docs/language/numerics.md).

    One rule names a canonical unit: the final distance step of a solver weighs unlike unknowns by it
    (docs/language/flows-and-solvers.md, "The selection order"). So the relation says nothing about a solver
    that determines values of more than one dimension."""
    return in_other_size(case, engine, factor, lambda name: name != 'time')


def slowed(case, engine, factor=4):
    """**A model whose hours are `factor` hours long** does the same, `factor` times as slowly. The text is the
    same but for the name of its unit of time, which is larger.

    The rates, the delays, the horizon and the step cap follow the hour of the text. The crossing tolerance
    (`crossing`) does not, and it is less than `MOVED`. The relation says nothing about a solver that determines
    values of more than one dimension, as `scaled`."""
    return in_other_size(case, engine, factor, lambda name: name == 'time')


def in_other_size(case, engine, factor, chosen):
    """The differences between a case and the case whose units are `factor` times as large in the first
    dimension that `chosen` accepts."""
    specs = {name: sized(unit) for name, unit in case.units.items()}
    dimensions = [name for dimension, _ in specs.values() for name in dimension if chosen(name)]
    if not dimensions:
        raise NotApplicable('the text has no unit of such a dimension')
    grows = dimensions[0]

    def ratio(dimension):
        return float(factor) ** dimension.get(grows, 0)

    # The prelude gives the hour its name, so a unit of another size takes another name.
    names, units = {}, {}
    for name, (dimension, size) in specs.items():
        names[name] = fresh(case.tree, f'large_{name}', case.units) if grows in dimension else name
        units[names[name]] = dimension, size * Fraction(factor) ** dimension.get(grows, 0)
    units.setdefault('h', {'time': 1})  # the compiler asks for it
    program = case.program
    for template in program.templates:
        for solver in template.solvers:
            mixed = {program.unit(x.type.unit).dimension for x in solver.unknowns if x.scale is None}
            legs = any(path.steps[-1] == 'served_fraction' for path in solver.solve_for)
            if len(mixed) + (len(specs) > 2) > 1 or legs:
                raise NotApplicable('a solver that weighs values of more than one dimension')

    def in_unit(unit):
        if isinstance(unit, n.UnitOp):
            return replace(unit, left=in_unit(unit.left), right=in_unit(unit.right))
        return names.get(unit, unit)

    def other(node):
        if isinstance(node, n.Quantity):
            return replace(node, unit=tuple((op, names.get(name, name)) for op, name in node.unit))
        if isinstance(node, n.NamedType) and node.name in names:
            return replace(node, name=names[node.name])
        return replace(node, unit=in_unit(node.unit)) if isinstance(node, n.UnitType) else node

    clock = factor if grows == 'time' else 1
    changed = {'units': units, 'step': case.configuration.numerics.max_step * clock}
    if case.horizon is not None:
        changed['horizon'] = case.horizon * clock
    changed = case.written(mapped(case.tree, other), **changed)
    return differences(engine.answer(case), engine.answer(changed), scaled=ratio, clock=clock)


# ---- numbers, formulas and names of expressions --------------------------------------------------------


def is_literal(node):
    """Whether an expression reads nothing."""
    arithmetic = (n.Number, n.Quantity, n.Unary, n.Binary)
    return all(isinstance(found, arithmetic) for found in walk(node))


def constant_formulas(case, engine):
    """**A number and the formula of that number** give one run, for each request and each capacity: `3 L/h`
    and `formula(3 L/h)`, under a flow or an endpoint and in a stage.

    "A request and a capacity take a number or a formula. A number captures the rate once. A formula follows the
    values that it reads" (docs/language/flows-and-solvers.md, "Request, capacity and actual rate"): this one
    reads none. A direct flow from `SOURCE` to `SINK` needs a number for its unit, so it keeps its capacity."""
    count = 0

    def other(node):
        nonlocal count
        if isinstance(node, n.Flow) and (node.source, node.sink) == (('SOURCE',), ('SINK',)):
            return replace(
                node,
                properties=tuple(as_number(x) if x.path[-1] == 'capacity' else x for x in node.properties),
            )
        setting = isinstance(node, n.Property) and node.path[-1] in SETTINGS
        setting = setting or (
            isinstance(node, n.Assign)
            and node.op == '='
            and isinstance(node.target, n.Member)
            and node.target.name in SETTINGS
        )
        if not setting:
            return node
        if is_literal(node.value):
            count += 1
            return replace(node, value=n.Formula(node.value))
        return node

    def as_number(node):
        found = isinstance(node.value, n.Formula) and is_literal(node.value.body)
        return replace(node, value=node.value.body) if found else node

    tree = mapped(case.tree, other)
    if not count:
        raise NotApplicable('no setting is a number')
    return differences(engine.answer(case), engine.answer(case.written(tree)))


def named_formulas(case, engine, seed=0, most=5):
    """**An expression and a named formula of it** give one run: `formula(this.a / (2 h))`, and
    `formula(this.b)` with `b = formula(this.a / (2 h))`.

    "Each read evaluates it with the values that it reads at that time" (docs/language/values-and-types.md,
    "Formulas"), and "A formula, inline or named, takes its floor from the quantities that it reads"
    (docs/language/numerics.md). A rate that reads a name reads the switches of the formula as its own.

    The relation gives a name to some expressions of the formulas, the settings, the conditions, the guards and
    the delays of the members, at each depth. It leaves an expression that reads a name of an event."""
    rng = random.Random(seed)
    items, count = [], 0
    kinds = (n.Binary, n.IfElse, n.Compare, n.Within, n.BoolOp, n.Call, n.Member)
    tests = (n.Compare, n.Within, n.BoolOp)  # an enum gets its type inside one of these
    never = (n.Method, n.Formula, n.Collection, n.Text)
    for item in case.tree.items:
        if not isinstance(item, n.Entity):
            items.append(item)
            continue
        local = {name for event in item.members if isinstance(event, n.Event) for name in declared(event)}
        places = []
        for node in walk(tuple(m for m in item.members if not isinstance(m, (n.Solver, n.Status)))):
            if isinstance(node, n.Formula):
                places.append(node.body)
            elif isinstance(node, (n.Trigger, n.Gate)):
                places.append(node.test)
            elif isinstance(node, n.Stage):
                places += [node.delay, *([node.guard] if node.guard is not None else [])]
        chosen = {}
        for place in places:
            for node in under(place):
                names = {x.name for x in walk(node) if isinstance(x, n.Name)}
                calls = {x.function for x in walk(node) if isinstance(x, n.Call)}
                if (
                    isinstance(node, kinds)
                    and names - {'t'}
                    and not names & local
                    and not calls & {'priority', 'proportional', *DISTRIBUTIONS}
                    and not any(isinstance(x, never) for x in walk(node))
                    and (not isinstance(node, n.Member) or node.name in ('actual_rate', *stored(item)))
                    and (isinstance(node, tests) or not any(name[0].isupper() for name in names))
                ):
                    chosen[id(node)] = node
        picked = rng.sample(list(chosen.values()), min(most, len(chosen)))
        given = {}
        for node in picked:
            given[id(node)] = fresh(case.tree, f'part_{len(given)}', case.units)
        count += len(given)
        made = []

        def other(node, given=given, made=made):
            if id(node) not in given:
                return node
            made.append(n.Declaration('', given[id(node)], None, n.Formula(node)))
            return n.Member(n.Name('this'), given[id(node)])

        # A node above another chosen node changes its identity, so only the lower one gets a name.
        members = mapped(item.members, other)
        items.append(replace(item, members=(*made, *members)))
    if not count:
        raise NotApplicable('no expression reads the values of its member alone')
    other = engine.answer(case.written(replace(case.tree, items=tuple(items))))
    return differences(engine.answer(case), other)


def stored(entity):
    """The names of the stored values of an entity."""
    return {member.name for member in entity.members if is_stored(member, ())}


def under(node):
    """The expressions of an expression that have a type of their own: not a path below its last name, and not
    an operand that takes its unit from its neighbour."""
    yield node
    if isinstance(node, (n.Member, n.Method, n.Formula)) or (
        isinstance(node, n.Call) and node.function in ('since', 'elapsed')
    ):
        return
    for name in ('operand', 'left', 'right', 'test', 'body', 'orelse', 'value', 'low', 'high'):
        found = getattr(node, name, None)
        if isinstance(found, n.Node):
            yield from under(found)
    for name in ('operands', 'values', 'args'):
        for found in getattr(node, name, ()):
            yield from under(found)


FLIPPED = {'<': '>', '<=': '>=', '>': '<', '>=': '<=', '==': '==', '!=': '!='}
OPPOSITE = {'<': '>=', '<=': '>', '>': '<=', '>=': '<'}


def restated(case, engine):
    """**The same condition or the same sum in other words** gives one run: `b >= a` for `a <= b`, `y if not c
    else x` for `x if c else y`, `b + a`, `b * a`, and the arguments of `min` and `max` in the other order.

    "Inside the band, the operands are equal. So `==`, `<=` and `>=` hold, and `<`, `>` and `!=` do not"
    (docs/language/numerics.md, "The comparison band"): the band has no order of its operands, and a comparison
    inside it is the opposite of its opposite. The run continues on the side of a switch that the rates give,
    not on the arm that stands first (change 38). A sum in another order differs by its roundoff."""

    def other(node):
        if isinstance(node, n.Compare):
            ops = tuple(FLIPPED[op] for op in reversed(node.ops))
            return replace(node, ops=ops, operands=tuple(reversed(node.operands)))
        if isinstance(node, n.IfElse):
            test = node.test
            if isinstance(test, n.Compare) and len(test.ops) == 1 and test.ops[0] in OPPOSITE:
                test = replace(test, ops=(OPPOSITE[test.ops[0]],))
            else:
                test = n.Unary('not', test)
            return replace(node, test=test, body=node.orelse, orelse=node.body)
        if isinstance(node, n.Binary) and node.op in '+*':
            return replace(node, left=node.right, right=node.left)
        if isinstance(node, n.Call) and node.function in ('min', 'max'):
            return replace(node, args=tuple(reversed(node.args)))
        return node

    def outside(node):
        """No change in a solver or a `where`: a relation there has its own form."""
        return isinstance(node, n.Solver) or (isinstance(node, n.Method) and node.name == 'where')

    kept = {id(x) for node in walk(case.tree) if outside(node) for x in walk(node)}
    tree = mapped(case.tree, lambda node: node if id(node) in kept else other(node))
    return differences(engine.answer(case), engine.answer(case.written(tree)))


# ---- templates and members ------------------------------------------------------------------------------


def as_template(tree, item, kind):
    """The lines of an entity written as a template `kind` with one member."""
    member = n.Declaration('', item.name, n.NamedType(kind))
    return replace(item, name=kind), member


def settings_outside(tree):
    """The entities whose settings a line at the top level gives by its path."""
    return {item.path[0] for item in tree.items if isinstance(item, n.Property) and len(item.path) > 2}


def kind_of(case, name):
    return fresh(case.tree, f'Kind_{name}', case.units)


def templated(case, engine):
    """**An entity and a template with one member of the same name** give one run.

    "An **entity**: one member, which is the only member of its own type" (docs/language/values-and-types.md,
    "Members, templates and instances"). The origins of the parts name the template. The place of a draw then
    changes too, and with it the draw of a sampled run: the relation asks for a median run."""
    fixed, kinds, items = settings_outside(case.tree), {}, []
    for item in case.tree.items:
        if isinstance(item, n.Entity) and not item.name[0].isupper() and item.name not in fixed:
            kinds[item.name] = kind_of(case, item.name)
            items += as_template(case.tree, item, kinds[item.name])
        else:
            items.append(item)
    if not kinds:
        raise NotApplicable('the text has no entity')
    median = replace(case, seed=None)
    other = median.written(replace(case.tree, items=tuple(items)))

    def origin(part):
        return HEAD.sub(lambda found: kinds.get(found.group(), found.group()), part, count=1)

    return differences(engine.answer(median), engine.answer(other), part=origin)


def alone(tree, item):
    """Whether an entity and the rest of a text do not read or change one another: the entity names only its own
    values, and the rest names it in the starts of the setup scope alone."""
    inner = {'this', *declared(item)} - {item.name}
    free = {node.name for node in walk(item) if isinstance(node, n.Name) and not node.name[0].isupper()}
    ends = {
        end[0] for node in walk(item) if isinstance(node, n.Flow) for end in (node.source, node.sink) if end
    }
    if (free | ends) - inner - {'t', 'SOURCE', 'SINK'}:
        return False
    if any(
        isinstance(node, n.Member) and node.name in ('instances', 'occurrences') for node in walk(item)
    ) and any(isinstance(node, n.Name) and node.name in templates_of(tree) for node in walk(item)):
        return False
    others = [line for line in tree.items if line is not item and not isinstance(line, n.Start)]
    named = {node.name for node in walk(tuple(others)) if isinstance(node, n.Name)}
    named |= {
        part
        for node in walk(tuple(others))
        if isinstance(node, n.Flow)
        for part in (*node.source, *node.sink)
    }
    named |= {node.path[0] for node in walk(tuple(others)) if isinstance(node, n.Property)}
    return item.name not in named


def repeated(case, engine, count=3):
    """**Equal members that do not interact** each do what one member does, and they change nothing else.

    "A template gives each instance its values, flows, events, solvers, assertions" (docs/language/values-and-
    types.md, "Members, templates and instances"), "Each grinder has its own trigger, with its own state"
    (docs/language/events.md, "Triggers"), and an endpoint shares among its own flows only. A draw has the member
    in its key, so in a sampled run the other members draw other values, and the first member draws the same."""
    if any(draws(item) for item in case.tree.items if isinstance(item, n.Start)):
        raise NotApplicable('a draw in the setup scope has its number in its place')
    fixed = settings_outside(case.tree)
    found = [
        item
        for item in case.tree.items
        if isinstance(item, n.Entity)
        and not item.name[0].isupper()
        and item.name not in fixed
        and alone(case.tree, item)
    ]
    if not found:
        raise NotApplicable('each entity reads or changes another part')
    item = found[0]
    kind = kind_of(case, item.name)
    copies = [fresh(case.tree, f'{item.name}_{k}', case.units) for k in range(1, count)]
    one, many = [], []
    for line in case.tree.items:
        if line is item:
            template, member = as_template(case.tree, item, kind)
            one += [template, member]
            many += [template, member, *(replace(member, name=name) for name in copies)]
            continue
        one.append(line)
        many.append(line)
        if isinstance(line, n.Start) and any(x == n.Name(item.name) for x in walk(line.call.base)):
            for name in copies:
                call = mapped(line.call, lambda x, name=name: n.Name(name) if x == n.Name(item.name) else x)
                many.append(replace(line, call=call))
    first = engine.answer(case.written(replace(case.tree, items=tuple(one))))
    other = engine.answer(case.written(replace(case.tree, items=tuple(many))))
    texts = differences(first, other, decided=lambda d: head(d) not in copies)
    if case.seed is not None and draws(case.tree):
        return texts
    mine = [key for key in first.keys if HEAD.match(key.owner or ' ') and head_of(key) == item.name]
    for name in copies:

        def copied(path, name=name):
            return HEAD.sub(lambda x: name if x.group() == item.name else x.group(), path, count=1)

        found = differences(
            first,
            other,
            name=copied,
            part=str,
            keys=mine,
            decided=lambda d, name=name: head(d) == name,
            made=lambda d: head(d) == item.name,
        )
        texts += [f'the member {name}: {text}' for text in found]
    return texts


def head_of(key):
    return HEAD.match(key.owner).group()


def expanded(case, engine, most=6):
    """**A reduction of the members of a template, and the same calculation over each member by name**, give one
    run: `sum(Tank.instances.level)`, and `one.level + two.level`; `any` and `or`, `all` and `and`, `min`, `max`
    and `count` in the same way.

    A reduction is "`sum`, `count`, `any`, `all`, `min` or `max` of a projection" (docs/language/README.md), and
    "A step between moments reads a switch in a rate by The band rule" (docs/language/numerics.md), with no
    exception for a switch that a reduction reads. The members of a template with a table have no line, and the relation leaves them."""
    members = {name: [] for name in templates_of(case.tree)}
    for item in case.tree.items:
        if is_instance(item, members):
            members[item.type.name].append(n.Name(item.name))
        elif isinstance(item, n.Table):
            members.pop(item.template, None)
    count = 0

    def other(node):
        nonlocal count
        if not isinstance(node, n.Call) or node.function not in REDUCED or len(node.args) != 1:
            return node
        steps, base = [], node.args[0]
        while isinstance(base, n.Member) and base.name != 'instances':
            steps.append(base.name)
            base = base.base
        if not isinstance(base, n.Member) or not isinstance(base.base, n.Name):
            return node
        found = members.get(base.base.name, ())
        if not 0 < len(found) <= most or (node.function == 'count') == bool(steps):
            return node
        count += 1
        if node.function == 'count':
            return n.Number(len(found), exact=Fraction(len(found)), written=str(len(found)))
        values = []
        for member in found:
            value = member
            for step in reversed(steps):
                value = n.Member(value, step)
            values.append(value)
        if len(values) == 1:
            return values[0]
        if node.function == 'sum':
            total = values[0]
            for value in values[1:]:
                total = n.Binary('+', total, value)
            return total
        if node.function in ('any', 'all'):
            return n.BoolOp({'any': 'or', 'all': 'and'}[node.function], tuple(values))
        return replace(node, args=tuple(values))

    kept = {id(x) for node in walk(case.tree) if isinstance(node, n.Solver) for x in walk(node)}
    tree = mapped(case.tree, lambda node: node if id(node) in kept else other(node))
    if not count:
        raise NotApplicable('no reduction takes the members of a template')
    return differences(engine.answer(case), engine.answer(case.written(tree)))


REDUCED = ('sum', 'count', 'any', 'all', 'min', 'max')


# ---- the sharing of a stock -------------------------------------------------------------------------------


def halved(case, engine, seed=0):
    """**A flow, and two flows with half its request and half its capacity**, carry the same.

    "`proportional()` serves the same fraction of each positive claim. It gives what a capped claim cannot use to
    the others" (docs/language/flows-and-solvers.md, "The rules of an allocation"): the two halves have the
    fraction of the whole. In a `priority(...)` the halves stand one after the other in its place, and the
    second gets what the first leaves.

    The relation divides one flow of an entity that asks for a rate, and that drains a stock with no upper bound
    or joins no stock: the document does not say how the push of a full stock divides over the claims. It leaves
    a flow that a solver names, one at an endpoint with a request, and a text that reads the `flows` of an
    endpoint."""
    if any(isinstance(node, n.Member) and node.name == 'flows' for node in walk(case.tree)):
        raise NotApplicable('a text that reads the flows of an endpoint')
    entities = [item for item in case.tree.items if isinstance(item, n.Entity) and not item.name[0].isupper()]
    open_above = {
        (item.name, member.name)
        for item in entities
        for member in item.members
        if isinstance(member, n.Declaration)
        and (member.range is None or member.range.high is None)
        and not any(x.path == ('outflow', 'request') for x in member.properties)
    }
    fixed = settings_outside(case.tree)
    solved = [node for x in walk(case.tree) if isinstance(x, n.Solver) for node in walk(x)]
    solved = {node.name for node in solved if isinstance(node, n.Member)}
    found = [
        (item, member)
        for item in entities
        if item.name not in fixed
        for member in item.members
        if isinstance(member, n.Flow) and (member.arrow, member.sink) == ('->', ('SINK',))
        if member.source == ('SOURCE',) or (*_owned(item.name, member.source),) in open_above
        if any(x.path == ('request',) for x in member.properties) and member.name not in solved
    ]
    if not found:
        raise NotApplicable('no flow drains a stock with no upper bound')
    entity, flow = random.Random(seed).choice(found)
    twin = fresh(case.tree, f'{flow.name}_half', case.units)

    def half(value):
        if isinstance(value, n.Formula):
            return n.Formula(half(value.body))
        if isinstance(value, n.Quantity):  # a flow that joins no stock takes its unit from a literal
            return spelled(value, Fraction(1, 2))
        return n.Binary('/', value, n.Number(2))

    def is_flow(node, inside):
        owner = isinstance(node, n.Member) and node.name == flow.name and node.base
        return owner == n.Name(entity.name) or (inside and owner == n.Name('this'))

    def divided(inside):
        def other(node):
            if isinstance(node, n.Call) and node.function == 'priority':
                pairs = [[x, replace(x, name=twin)] if is_flow(x, inside) else [x] for x in node.args]
                return replace(node, args=tuple(x for pair in pairs for x in pair))
            if isinstance(node, n.Member) and is_flow(node.base, inside):
                return n.Binary('+', node, replace(node, base=replace(node.base, name=twin)))
            if isinstance(node, n.Assign) and isinstance(node.target, n.Binary):
                if node.op != '=':
                    raise NotApplicable('a stage adds to a setting')
                value = half(node.value)
                return tuple(
                    replace(node, target=x, value=value) for x in (node.target.left, node.target.right)
                )
            if inside and isinstance(node, n.Flow) and node.name == flow.name and node.source == flow.source:
                properties = tuple(replace(x, value=half(x.value)) for x in node.properties)
                return tuple(replace(node, name=name, properties=properties) for name in (flow.name, twin))
            return node

        return other

    items = tuple(mapped((item,), divided(item is entity))[0] for item in case.tree.items)
    first, other = engine.answer(case), engine.answer(case.written(replace(case.tree, items=items)))
    parts = {(entity.name, (flow.name, name)) for name in ('actual_rate', *SETTINGS)}
    keys = [key for key in first.keys if (key.owner, key.steps) not in parts]
    # A stage that sets the flow has one statement more, so the origins of its next statements differ.
    texts = differences(first, other, keys=keys, part=_stage, made=_no_statement, decided=_no_statement)
    rate = Key(entity.name, (flow.name, 'actual_rate'))
    halves = [rate, replace(rate, steps=(twin, 'actual_rate'))]
    times = [t for t in times_of((first,), first.end) if t < min(first.end, other.end) - 2 * MOVED]
    whole, both = first.values([rate], times)[rate], other.values(halves, times)
    size = max((x for x in whole if numeric(x)), default=0.0)
    for t, x, y, z in zip(times, whole, *both.values()):
        near = min((abs(t - d.t) for d in first.decisions), default=1.0) > MOVED
        if near and all(map(numeric, (x, y, z))) and abs(x - y - z) > CURVE * max(size, 1.0):
            texts.append(f'{rate} at {t!r} h: {x!r}, and the halves carry {y!r} and {z!r}')
            break
    return texts


def _owned(entity, path):
    return (entity, *path[1:]) if path[0] == 'this' else path


def _stage(origin):
    return origin.partition('.do[')[0]


def _no_statement(decision):
    return '.do[' not in decision.part
