"""The checker (`napkin/program/check.py`): each malformed program is refused with its code.

Each case builds the smallest program that breaks one invariant that an engine relies on, and
`finish()` refuses it with the code of that invariant and the origin of the part. Two cases that the
builders cannot write (a node with a name that has no read, a constant None) change a record of a
valid program. The tests that follow show what the rules permit: the forms that the spec gives as the
right way to write what a refused case tried. The last tests read the paths of a program resolved
(`check.resolved`), the one table by which the checker and the proofs know what each path names.
"""

import re
import textwrap
from dataclasses import replace

import pytest

import napkin.program.build as builders
import napkin.program.check as checker
from napkin.core import expr as nodes
from napkin.core import units
from napkin.program import parts as p
from napkin.program.build import (
    BOOL,
    SINK,
    SOURCE,
    Builder,
    add,
    after,
    assign,
    case,
    categorical,
    draw,
    elapsed,
    endpoint,
    event,
    flow,
    formula,
    fsum,
    given,
    group_of,
    input_,
    item,
    link,
    literal,
    local,
    minimize,
    move,
    named,
    param,
    priority,
    q,
    rating,
    ref_to,
    reset_when,
    route,
    since,
    solve_for,
    solver,
    start,
    status,
    switch,
    t,
    this,
    uniform,
    unknown,
    until,
    value,
    when,
)
from napkin.program.check import Found, ProgramError, Scope, check
from napkin.program.config import Configuration, Request
from napkin.program.proofs import Proofs
from napkin.program.refs import THIS, Distribution, Expr, Formula, Local, Named, Path

from .examples import UNITS


def refusals(make):
    """The refusals of the program that `make` declares on a builder."""
    b = Builder(UNITS)
    make(b)
    with pytest.raises(ProgramError) as caught:
        b.finish()
    return caught.value.diagnostics


def tank(b, *parts, readonly=False, **values):
    """The entity `tank`, with a store `water` and the parts and the member's values given."""
    return b.entity('tank', value('water', 'L', 8, lower=0, readonly=readonly), *parts, **values)


def solved_twice(b):
    supply = tank(b, flow('fill', SOURCE, this.water, capacity=q(1, 'L/h')))
    for name in ('one', 'two'):
        b.entity(name, solver('s', given('fill', supply.fill), solve_for(local.fill.actual_rate)))


def solved_and_assigned(b):
    b.entity(
        'plan',
        value('level', '', 0),
        solver('s', solve_for(this.level)),
        event('push', after(q(1, 'h'), assign(this.level, 3))),
    )


def stored_and_solved(b):
    tank(b, flow('drain', this.water, SINK, request=q(1, 'L/h')), solver('s', solve_for(this.water)))


def live_where(b):
    site = b.template('Site', value('need', '', 1))
    b.root(value('total', '', formula(fsum(site.instances.where(item.need > 0).need))))


def enum_outside(b):
    gate = b.enum('Gate', 'OPEN', 'SHUT')
    b.entity('door', value('state', gate, gate.AJAR))


def case_outside(b):
    outcome = b.enum('Outcome', 'FIXED')
    b.entity('m', event('go', after(q(1, 'h'), switch(draw(categorical(outcome, FIXED=1)), case('BROKEN')))))


def twice_in_literal(b):
    b.template('Pump')
    b.member('Pump', 'first')
    b.entity('station', value('pumps', group_of('Pump'), literal(named('first'), named('first'))))


def route_bare_in_priority(b):
    tank(
        b,
        value('other', 'L', 0, outflow=endpoint(allocation=priority(this.link))),
        route('link', this.other, this.water, unit='L/h'),
    )


def priority_elsewhere(b):
    tank(
        b,
        value('other', 'L', 0),
        flow('out', this.water, SINK),
        flow('into', SOURCE, this.other),
        value('spare', 'L', 0, outflow=endpoint(allocation=priority(this.out, this.into))),
    )


def priority_of_nothing(b):
    """A stage that gives the outflow of a store a priority over a flow that names nothing."""
    tank(
        b,
        flow('drain', this.water, SINK, request=q(1, 'L/h')),
        event('go', after(q(1, 'h'), assign(this.water.outflow.allocation, priority(this.nothing)))),
    )


GO = 'tank.go.step[0].do[0]'  # the first statement of the first stage of `tank.go`
DRAIN = flow('drain', this.water, SINK, request=q(1, 'L/h'))
FILL = flow('fill', SOURCE, this.water, request=q(1, 'L/h'))
FROM_F = formula(fsum(this.water.outflow.flows.where(item.source == this.f).actual_rate))
OUT_OF_F = value('r', 'L/h', formula(this.f.outflow.actual_rate))
STATIONS = builders.TemplateHandle('Station').instances
PUMPS = builders.TemplateHandle('Pump').instances


def with_categorical(b):
    """A categorical distribution `d` over a new enum."""
    kind = b.enum('Kind', 'A', 'B')
    return (value('d', builders.dist_of(kind), categorical(kind, A=1, B=1)),)


def pumps(b, *parts):
    """Two members of `Pump`, a station of each, and the root's parts given."""
    pump = b.template('Pump', input_('rate', 'L/h', 1))
    b.member(pump, 'p1')
    b.member(pump, 'p2')
    station = b.template('Station', value('pumps', group_of('Pump'), literal(named('p1'), named('p2'))))
    b.member(station, 's1')
    b.root(*parts)


# (code, what the case declares, the origin that the refusal names)
CASES = [
    ('range', lambda b: b.root(value('hold', 'h', 1, lower=q(60, 'h'), upper=q(1, 'h'))), 'hold'),
    ('unknown_name', lambda b: tank(b, flow('drain', this.waterr, SINK, request=q(1, 'L/h'))), 'tank.drain'),
    ('unknown_name', lambda b: b.entity('tank', value('water', 'L', 8), volume=3), 'tank'),
    ('unknown_name', lambda b: b.root(value('total', 'L', formula(named('nowhere').water))), 'total'),
    ('unknown_name', lambda b: tank(b, event('go', after(q(1, 'h'), start(this.water)))), GO),
    ('unknown_name', priority_of_nothing, GO),
    ('duplicate_name', lambda b: tank(b, value('water', 'L', 2)), 'tank'),
    ('duplicate_name', lambda b: (b.entity('a'), b.member('a', 'a')), 'members'),
    ('unknown_unit', lambda b: b.entity('tank', value('water', 'gal', 8)), 'tank.water'),
    ('kind', lambda b: b.entity('gate', value('open', BOOL, True, lower=0)), 'gate.open'),
    ('kind', lambda b: tank(b, value('pick', 'L', 0, lower=0, upper=formula(this.water))), 'tank.pick'),
    (
        'kind',
        lambda b: tank(b, value('ready', BOOL, False, outflow=endpoint(capacity=q(1, 'L/h')))),
        'tank.ready',
    ),
    ('link_unset', lambda b: (b.entity('place'), b.entity('route', link('origin', 'place'))), 'route'),
    (
        'link_unset',
        lambda b: (b.entity('place'), b.entity('route', link('origin', 'place'), origin='nowhere')),
        'route',
    ),
    ('no_value', lambda b: (b.template('Pump', input_('rate', 'L/h')), b.member('Pump', 'pump')), 'pump'),
    (
        'no_value',
        lambda b: tank(b, event('go', value('left', 'L'), until(local.left <= q(0, 'L')))),
        'tank.go.left',
    ),
    ('two_writers', solved_twice, 'one.s'),
    ('two_writers', solved_and_assigned, 'plan.s'),
    ('two_writers', stored_and_solved, 'tank.s'),
    (
        'readonly_write',
        lambda b: tank(b, event('go', after(q(1, 'h'), add(this.water, q(2, 'L')))), readonly=True),
        GO,
    ),
    (
        'fixed_write',
        lambda b: tank(
            b, input_('rate', 'L/h', 1), event('go', after(q(1, 'h'), assign(this.rate, q(2, 'L/h'))))
        ),
        GO,
    ),
    (
        'fixed_write',
        lambda b: tank(
            b,
            flow('drain', this.water, SINK),
            event('go', after(q(1, 'h'), assign(this.drain.source, this.water))),
        ),
        GO,
    ),
    (
        'fixed_write',
        lambda b: tank(
            b,
            link('next', 'tank'),
            event('go', after(q(1, 'h'), assign(this.next, named('tank')))),
            next=named('tank'),
        ),
        GO,
    ),
    (
        'result_write',
        lambda b: tank(
            b,
            flow('drain', this.water, SINK),
            event('go', after(q(1, 'h'), assign(this.drain.actual_rate, q(1, 'L/h')))),
        ),
        GO,
    ),
    (
        'result_write',
        lambda b: tank(b, solver('s', unknown('x', '')), event('go', after(q(1, 'h'), assign(this.s.x, 1)))),
        GO,
    ),
    (
        'assign_value',
        lambda b: tank(b, value('open', BOOL, False), event('go', after(q(1, 'h'), add(this.open, True)))),
        GO,
    ),
    (
        'assign_value',
        lambda b: tank(
            b,
            value('low', BOOL, formula(this.water <= q(1, 'L'))),
            event('go', after(q(1, 'h'), assign(this.low, True))),
        ),
        GO,
    ),
    ('flow_end', lambda b: tank(b, input_('rate', 'L', 1), flow('drain', this.rate, SINK)), 'tank.drain'),
    ('flow_end', lambda b: tank(b, flow('back', SINK, this.water)), 'tank.back'),
    (
        'flow_end',
        lambda b: tank(b, value('level', 'L', formula(this.water * 2)), flow('drain', this.level, SINK)),
        'tank.drain',
    ),
    (
        'parameter_end',
        lambda b: tank(
            b,
            event(
                'go',
                param('amount', 'L'),
                flow('pipe', local.amount, SINK, request=q(1, 'L/h')),
                after(q(1, 'h')),
            ),
        ),
        'tank.go.pipe',
    ),
    (
        'parameter_end',
        lambda b: tank(
            b, event('go', param('amount', 'L'), after(q(0, 'h'), move(q(1, 'L'), local.amount, this.water)))
        ),
        GO,
    ),
    ('route_end', lambda b: tank(b, route('link', SOURCE, this.water, unit='L/h')), 'tank.link'),
    ('route_end', lambda b: tank(b, route('link', this.water, SINK, unit='L/h')), 'tank.link'),
    (
        'flow_units',
        lambda b: tank(b, value('sand', 'g', 0), flow('mix', this.water, this.sand, unit='L/h')),
        'tank.mix',
    ),
    ('flow_units', lambda b: b.entity('outside', flow('through', SOURCE, SINK)), 'outside.through'),
    ('flow_units', lambda b: tank(b, flow('drain', this.water, SINK, unit='g/h')), 'tank.drain'),
    (
        'move_end',
        lambda b: tank(
            b,
            value('level', 'L', formula(this.water * 2)),
            event('go', after(q(0, 'h'), move(q(1, 'L'), this.level, this.water))),
        ),
        GO,
    ),
    (
        'unit',
        lambda b: tank(
            b,
            value('sand', 'g', 0, lower=0),
            event('go', after(q(0, 'h'), move(q(1, 'L'), this.water, this.sand))),
        ),
        GO,
    ),
    ('formula_draws', lambda b: tank(b, value('next', 'h', formula(draw(uniform(1, 3, 'h'))))), 'tank.next'),
    (
        'formula_draws',
        lambda b: tank(b, event('go', when(draw(uniform(0, 1)) >= 0.5, start(this.go)))),
        'tank.go.when[0]',
    ),
    (
        'formula_draws',
        lambda b: tank(b, event('go', until(this.water <= draw(uniform(0, 1, 'L'))))),
        'tank.go.step[0]',
    ),
    (
        'trigger_start',
        lambda b: tank(b, event('other'), event('go', when(t >= q(1, 'h'), start(this.other)))),
        'tank.go.when[0]',
    ),
    (
        'trigger_start',
        lambda b: tank(b, value('n', '', 0), event('go', when(t >= q(1, 'h'), add(this.n, 1)))),
        'tank.go.when[0]',
    ),
    (
        'local_order',
        lambda b: tank(b, event('go', value('doubled', '', local.half * 2), value('half', '', 1))),
        'tank.go.doubled',
    ),
    (
        'local_order',
        lambda b: tank(
            b, event('go', flow('pipe', this.water, SINK, request=local.rate), value('rate', 'L/h', 1))
        ),
        'tank.go.pipe',
    ),
    (
        'solve_for',
        lambda b: tank(b, flow('drain', this.water, SINK), solver('s', solve_for(this.drain.request))),
        'tank.s',
    ),
    (
        'solve_for',
        lambda b: tank(
            b,
            value('other', 'L', 1),
            route('link', this.water, this.other, unit='L/h'),
            solver('s', solve_for(this.link.forward.actual_rate)),
        ),
        'tank.s',
    ),
    ('nonlinear', lambda b: tank(b, solver('s', unknown('open', BOOL))), 'tank.s.open'),
    ('type', lambda b: tank(b, solver('s', unknown('note', builders.TEXT))), 'tank.s.note'),
    ('kind', lambda b: tank(b, solver('s', value('kept', 'L', formula(this.water)))), 'tank.s.kept'),
    ('priority_item', route_bare_in_priority, 'tank.other.outflow'),
    ('priority_item', priority_elsewhere, 'tank.spare.outflow'),
    ('enum_member', enum_outside, 'door.state'),
    ('enum_member', case_outside, 'm.go.step[0].do[0].BROKEN'),
    ('distribution', lambda b: tank(b, value('d', None, Distribution('uniform', (1, 2, 3), 'h'))), 'tank.d'),
    ('distribution', lambda b: tank(b, value('d', None, Distribution('poisson', (1,), 'h'))), 'tank.d'),
    ('distribution', lambda b: tank(b, value('later', 'L', this.water.draw())), 'tank.later'),
    (
        'distribution',
        lambda b: tank(b, value('pause', 'h', draw(uniform(5, 1, 'h')))),
        'tank.pause',
    ),
    ('unit', lambda b: tank(b, value('mixed', 'L', formula(this.water + q(2, 'h')))), 'tank.mixed'),
    ('unit', lambda b: tank(b, value('pause', 'h', this.water)), 'tank.pause'),
    ('unit', lambda b: tank(b, event('go', after(q(3, 'L')))), 'tank.go.step[0]'),
    ('unit', lambda b: tank(b, flow('drain', this.water, SINK, request=2)), 'tank.drain.request'),
    ('type', lambda b: tank(b, value('low', BOOL, formula(this.water < True))), 'tank.low'),
    ('type', lambda b: tank(b, event('go', after(q(1, 'h'), switch(this.water, case('A'))))), GO),
    ('cycle', lambda b: tank(b, value('a', 'L', formula(this.b)), value('b', 'L', this.a)), 'tank.a'),
    ('collection', lambda b: tank(b, value('total', 'L', formula(fsum(this.water)))), 'tank.total'),
    ('duplicate_literal', twice_in_literal, 'station.pumps'),
    ('where_live', live_where, 'total'),
    (
        'status_fallback',
        lambda b: tank(
            b,
            status(
                rating('ok', when=this.water > q(1, 'L')), rating('degraded', when=this.water <= q(1, 'L'))
            ),
        ),
        'tank.status',
    ),
    (
        'status_fallback',
        lambda b: tank(b, status(rating('ok'), rating('degraded', when=this.water <= q(1, 'L')))),
        'tank.status',
    ),
    (
        'arguments',
        lambda b: tank(
            b, event('pour', param('amount', 'L')), event('go', after(q(0, 'h'), start(this.pour)))
        ),
        GO,
    ),
    # What the plan refused at the start of a run, which the check of a program refuses now.
    ('type', lambda b: tank(b, DRAIN, value('seen', 'L/h', formula(this.drain))), 'tank.seen'),
    ('type', lambda b: tank(b, FILL, value('seen', 'L', formula(this.fill.source))), 'tank.seen'),
    ('type', lambda b: tank(b, DRAIN, value('r', 'L/h', formula(this.water.outflow.flows))), 'tank.r'),
    ('type', lambda b: tank(b, DRAIN, value('r', 'L/h', formula(this.water.outflow.allocation))), 'tank.r'),
    ('type', lambda b: tank(b, DRAIN, value('r', 'L/h', formula(fsum(this.water.outflow.flows)))), 'tank.r'),
    (
        'type',
        lambda b: tank(b, DRAIN, value('f', 'L', formula(q(1, 'L'))), value('r', 'L/h', FROM_F)),
        'tank.r',
    ),
    ('type', lambda b: pumps(b, value('s', '', formula(fsum(PUMPS)))), 's'),
    ('unknown_name', lambda b: tank(b, value('low', 'L', formula(this.water.lower))), 'tank.low'),
    ('flow_end', lambda b: tank(b, value('f', 'L', formula(q(1, 'L'))), OUT_OF_F), 'tank.r'),
    ('flow_end', lambda b: tank(b, value('r', 'L/h', formula(this.water.outflow.actual_rate))), 'tank.r'),
    ('collection', lambda b: pumps(b, value('s', 'L/h', formula(fsum(STATIONS.pumps.rate)))), 's'),
    ('kind', lambda b: pumps(b, value('e', ref_to('Pump'), named('p1'))), 'e'),
    ('kind', lambda b: tank(b, value('d', builders.dist_of('L'), this.water)), 'tank.d'),
    ('type', lambda b: b.entity('m', *with_categorical(b), value('s', '', formula(this.d.mean == 0))), 'm.s'),
]


@pytest.mark.parametrize(
    ('code', 'make', 'part'), CASES, ids=[f'{case[0]}-{index}' for index, case in enumerate(CASES)]
)
def test_a_malformed_program_is_refused_with_its_code(code, make, part):
    found = refusals(make)
    assert code in {each.code for each in found}, found
    assert part in {each.part for each in found if each.code == code}, found


def test_each_code_has_a_case():
    """Each code that the checker documents is checked here; two by a changed record below."""
    documented = set()
    for line in checker.__doc__.splitlines():
        if line.startswith('- `'):
            documented.update(re.findall(r'`(\w+)`', line.split(':')[0]))
    assert len(documented) == 35
    assert documented - {'unbound_symbol', 'none_value'} == {case[0] for case in CASES}


def valid():
    b = Builder(UNITS)
    tank(b, value('level', 'L', formula(this.water * 2)))
    return b.finish()


def with_level(program, init):
    """The valid program, with the formula `level` given another initializer."""
    template = program.template('tank')
    values = tuple(replace(each, init=init) if each.name == 'level' else each for each in template.values)
    return replace(program, templates=(replace(template, values=values),))


def test_a_valid_program_has_no_refusal():
    assert check(valid()) == ()


def test_a_name_without_its_read_is_refused():
    node = nodes.binary('mul', nodes.ref('this.water'), nodes.const(2))
    program = with_level(valid(), Formula(Expr(node)))
    assert {each.code for each in check(program)} == {'unbound_symbol'}


def test_a_constant_none_is_refused():
    """D4: the language has no none value."""
    program = with_level(valid(), Formula(Expr(nodes.const(None))))
    assert 'none_value' in {each.code for each in check(program)}


def test_what_the_rules_permit():
    """The forms that the spec gives in place of the refused ones: a flow and a checked move change a
    readonly stock (spec, "How to declare, read and change a value"); an event that must draw from one
    tank takes the tank and uses its field (D13); a retained formula may read a later local (D14); a
    trigger starts its own event with a captured value; a where filters on an input; `since` and
    `elapsed` read an event and a value."""
    b = Builder(UNITS)
    site = b.template('Site', input_('critical', BOOL, False), value('need', '', 1))
    b.member(site, 'north', critical=True)
    keeper = b.entity(
        'keeper',
        value('water', 'L', 8, lower=0, readonly=True),
        value('spare', 'L', 0, lower=0, readonly=True),
        flow('drain', this.water, SINK, request=q(1, 'L/h')),
        event('top_up', after(q(0, 'h'), move(q(1, 'L'), this.water, this.spare))),
        event(
            'pour',
            param('source', ref_to('keeper')),
            value('rate', 'L/h', formula(local.later / q(1, 'h'))),
            value('later', 'L', 2),
            flow('pipe', local.source.water, SINK, request=formula(local.rate)),
            after(q(1, 'h')),
        ),
        event(
            'watch',
            param('level', 'L'),
            when(
                this.water <= q(4, 'L'),
                start(this.watch, local.seen),
                captures=(value('seen', 'L', this.water),),
                reset=reset_when(False),
            ),
        ),
    )
    b.root(
        value('critical_need', '', formula(fsum(site.instances.where(item.critical).need))),
        value('since_top_up', 'h', formula(since(keeper.top_up))),
        value('still', 'h', formula(elapsed(keeper.water))),
    )
    b.setup(start(keeper.top_up), start(keeper.pour, keeper))
    assert check(b.finish()) == ()


def test_a_move_joins_two_stores_of_one_dimension_in_two_units():
    """A move between stores of two units of one dimension (Wh and kWh) joins two stores of one
    dimension, as the analysis of a model text accepts it."""
    b = Builder(UNITS)
    b.entity(
        'battery',
        value('charge', 'Wh', 5, lower=0),
        value('bank', 'kWh', 0, lower=0),
        event('go', after(q(0, 'h'), move(q(1, 'Wh'), this.charge, this.bank))),
    )
    assert check(b.finish()) == ()


def test_the_example_of_the_builders_docstring_finishes():
    """The tank of `build.py`'s docstring, as it is written there."""
    source = builders.__doc__.split('::', 1)[1].split('An expression is written', 1)[0]
    scope = {}
    exec(textwrap.dedent(source), scope)
    program = scope['program']
    assert [template.name for template in program.templates] == ['tank', 'clinic']
    assert program.template('clinic').flows[0].unit == 'L/h'


def test_a_solver_reads_its_unknowns_by_name():
    b = Builder(UNITS)
    b.entity('plan', solver('s', unknown('x', '', lower=0), minimize(local.x)))
    assert check(b.finish()) == ()


def test_a_solver_that_names_one_value_twice_is_its_one_writer():
    """Spec, "Solver and execution contract": one writer determines each result. A solver that names
    a stored number twice in `solve_for`, once by its path and once through an input that names it, is
    still its one writer: the check refused it as "two writers: plan.s, plan.s", and the run as a
    value that no solver can determine. The run holds the solver's answer, 3 L; a stage that writes
    the value too is a second writer."""
    from napkin.engine.timeline import read, run
    from napkin.program.build import constraint
    from napkin.program.config import Configuration, Request

    b = Builder(UNITS)
    b.entity(
        'plan',
        value('level', 'L', 5, lower=0),
        solver(
            's',
            given('lvl', this.level),
            solve_for(this.level),
            solve_for(local.lvl),
            constraint(this.level == q(3, 'L')),
        ),
    )
    program = b.finish()
    assert check(program) == ()
    (level,) = read(run(program, Configuration(Request(1))), program, ['plan.level'], [0, 1])
    assert level.values == pytest.approx((3, 3), abs=1e-9)
    two = Builder(UNITS)
    solved_and_assigned(two)
    with pytest.raises(ProgramError, match=r'plan\.level has two writers: plan\.s, plan\.push'):
        two.finish()


def filled(b, name, *values):
    """A tank `name` whose store `water` a flow `fill` fills, with the settings of the store given."""
    return b.entity(
        name,
        value('water', 'L', 1, lower=0, upper=20, **dict(values)),
        flow('fill', SOURCE, this.water, capacity=q(5, 'L/h')),
    )


def read_by_two(read):
    """Two tanks, each filled by a flow that a solver of its own determines (`a.own` the first's,
    `b.own` the second's), and what `read(b, first, second)` adds, which may read the first's water."""

    def make(b):
        first = filled(b, 'first')
        second = filled(b, 'second', *read(b, first, None, 'store'))
        problem = read(b, first, second, 'problem')
        for name, tank, extra in (('a', first, ()), ('b', second, problem)):
            b.entity(
                name,
                solver(
                    'own',
                    given('x', tank.fill),
                    *extra,
                    solve_for(local.x.actual_rate),
                    builders.maximize(local.x.actual_rate),
                ),
            )
        read(b, first, second, 'entities')

    return make


def solver_reads(b, first, second, where):
    if where != 'problem':
        return ()
    limit = builders.constraint(local.x.actual_rate <= local.level / q(1, 'h'))
    return (given('level', first.water), limit)


def request_reads(captured=False):
    def read(b, first, second, where):
        if where == 'entities':
            request = first.water / q(1, 'h')
            b.entity(
                'drain', flow('out', second.water, SINK, request=request if captured else formula(request))
            )
        return ()

    return read


def formula_reads(b, first, second, where):
    if where == 'entities':
        gauge = b.entity('gauge', value('level', 'L', formula(first.water * 2)))
        b.entity('drain', flow('out', second.water, SINK, request=formula(gauge.level / q(1, 'h'))))
    return ()


def endpoint_reads(b, first, second, where):
    return (('inflow', endpoint(capacity=formula(first.water / q(1, 'h')))),) if where == 'store' else ()


def storeless_reads(b, first, second, where):
    if where == 'entities':
        b.entity('pipe', flow('out', SOURCE, SINK, request=formula(first.water / q(1, 'h')), unit='L/h'))
    return ()


def unmoved_reads(b, first, second, where):
    if where == 'problem':
        still = b.entity('still', value('water', 'L', 3))
        limit = builders.constraint(local.x.actual_rate <= local.level / q(1, 'h'))
        return (given('level', still.water), limit)
    return ()


def solvers_of_no_flow(b):
    """Two solvers that determine no flow, each with a relation that reads a store that a flow moves."""
    first = filled(b, 'first')
    for name in ('a', 'b'):
        b.entity(
            name,
            value('pick', 'L', 0),
            solver(
                'own',
                given('level', first.water),
                solve_for(this.pick),
                builders.constraint(this.pick <= local.level),
                builders.maximize(this.pick),
            ),
        )


JOINED = [
    read_by_two(solver_reads),
    read_by_two(request_reads()),
    read_by_two(formula_reads),
    read_by_two(endpoint_reads),
    solvers_of_no_flow,
]


@pytest.mark.parametrize('make', JOINED, ids=['solver', 'request', 'formula', 'endpoint', 'no_flow'])
def test_two_solvers_that_a_live_read_joins_are_refused_as_the_run_refuses_them(make, monkeypatch):
    """A solver, or a formula of a request or a capacity of a flow or of an endpoint, that reads a
    stored number that a flow moves joins that flow's set (`Plan.connect`): two solvers that such a
    read joins are refused with both named. Unchecked, the run refuses the same at its start."""
    from napkin.engine import run
    from napkin.program import solvers

    (found,) = refusals(make)
    assert found.code == 'two_solvers' and 'a.own and b.own meet in one calculation' in found.message
    monkeypatch.setattr(solvers, '_coupled', lambda program, paths: [])
    b = Builder(UNITS)
    make(b)
    failure = run(b.finish(), Configuration(Request(1))).failure
    assert failure.t == 0 and failure.detail('kind') == 'two_solvers', failure


@pytest.mark.parametrize(
    'read',
    [request_reads(captured=True), storeless_reads, unmoved_reads],
    ids=['captured', 'storeless', 'unmoved'],
)
def test_a_read_that_joins_no_moving_store_joins_no_solvers(read):
    """A request captured once reads nothing live; the settings of a flow with no store at either end
    join no set; a store that no flow moves joins nothing. The run joins none of them either."""
    from napkin.engine import run

    b = Builder(UNITS)
    read_by_two(read)(b)
    assert run(b.finish(), Configuration(Request(1))).failure is None


FIRST, SECOND = named('first'), named('second')


def owned(problem=(), *, owner=(), first=(), others=()):
    """Two tanks, each filled by a flow that a solver of its own determines (`a.own` fills `first`,
    `b.own` fills `second`); `b.own` has the parts `problem`, its entity the parts `owner`, `first`
    the parts `first`, and each of `others` adds parts to the builder."""

    def make(b):
        b.entity(
            'first',
            value('water', 'L', 1, lower=0, upper=20),
            flow('fill', SOURCE, this.water, capacity=q(5, 'L/h')),
            *first,
        )
        filled(b, 'second')
        for name, tank, extra, parts in (('a', 'first', (), ()), ('b', 'second', problem, owner)):
            fill = given('x', named(tank).fill)
            rate = local.x.actual_rate
            b.entity(name, *parts, solver('own', fill, *extra, solve_for(rate), builders.maximize(rate)))
        for other in others:
            other(b)

    return make


def limited(name, source, reading):
    """An input of `b.own` and a limit of its fill by what it reads."""
    return (given(name, source), builders.constraint(local.x.actual_rate <= reading))


def pipe(b):
    """A flow with no store at either end, whose request reads the store of `first`."""
    b.entity('pipe', flow('out', SOURCE, SINK, request=formula(FIRST.water / q(1, 'h')), unit='L/h'))


def drain(request):
    def add(b):
        b.entity('drain', flow('out', SECOND.water, SINK, request=formula(request)))

    return add


def at_one_hour(name, event_part, *args):
    """The event `go` of the entity `name`, with `event_part`, which lasts 5 h; a stage starts it at
    1 h."""

    def add(b):
        b.entity(name, event('go', *event_part, after(q(5, 'h'))))
        b.entity('starter', event('kick', after(q(1, 'h'), start(named(name).go, *args))))
        b.setup(start(named('starter').kick))

    return add


def occurrences(b):
    b.entity('spill', event('go', value('seen', 'L', formula(FIRST.water)), after(q(5, 'h'))))
    b.setup(start(named('spill').go))


# Each join that the rules of the solvers do not follow, and the time at which the run refuses it.
RUN_JOINS = {
    'where': (
        owned(
            limited('pool', literal(FIRST).where(item.size > q(0, 'L')), fsum(local.pool.water) / q(1, 'h')),
            first=(input_('size', 'L', 20),),
        ),
        0,
    ),
    'by': (owned(limited('pool', literal(FIRST).by('water'), fsum(local.pool.water) / q(1, 'h'))), 0),
    'lookup': (
        owned(limited('pool', literal(FIRST).by('water'), local.pool.at(t * q(1, 'L/h')).water / q(1, 'h'))),
        0,
    ),
    'setting': (owned(limited('p', named('pipe').out, local.p.request), others=(pipe,)), 0),
    'rate': (owned(others=(pipe, drain(named('pipe').out.actual_rate))), 0),
    'dynamic': (
        owned(
            limited('runs', named('spill').go.occurrences, fsum(local.runs.seen) / q(1, 'h')),
            others=(occurrences,),
        ),
        0,
    ),
    'bound': (
        owned(
            (solve_for(this.pick), builders.maximize(this.pick)),
            owner=(value('pick', 'L', 0, lower=0, upper=FIRST.water),),
        ),
        0,
    ),
    'event_flow': (
        owned(
            others=(
                at_one_hour(
                    'spill', [flow('out', SECOND.water, SINK, request=formula(FIRST.water / q(1, 'h')))]
                ),
            )
        ),
        1,
    ),
    'parameter_end': (
        owned(
            others=(
                at_one_hour(
                    'mover',
                    [
                        param('there', ref_to('first')),
                        flow('out', SECOND.water, local.there.water, request=q(1, 'L/h')),
                    ],
                    FIRST,
                ),
            ),
        ),
        1,
    ),
}


@pytest.mark.parametrize(('make', 'at'), RUN_JOINS.values(), ids=RUN_JOINS)
def test_two_solvers_that_only_the_run_joins_stop_the_run_with_their_kind(make, at):
    """The rules of the solvers follow only the reads that they resolve exactly (docs/compiler.md):
    the program passes them, and the run joins the two sets, at its start or at the moment that
    connects the flow, and stops with the kind `two_solvers`."""
    from napkin.engine import run

    b = Builder(UNITS)
    make(b)
    failure = run(b.finish(), Configuration(Request(2))).failure
    assert (failure.t, failure.detail('kind')) == (at, 'two_solvers'), failure
    assert 'a.own' in failure.detail('message') and 'b.own' in failure.detail('message')


def test_a_message_names_the_part():
    found = refusals(lambda b: tank(b, flow('drain', this.waterr, SINK, request=q(1, 'L/h'))))
    assert any('this.waterr' in each.message for each in found)
    assert str(ProgramError(found)).startswith('unknown_name at tank.drain')


def test_a_message_writes_the_key_of_a_lookup_as_a_model_writes_it():
    """A refusal quotes a read as the author of a model writes it (`refs.quoted`): the key of a lookup
    is `2 L`, where the name of the read in a node writes `q(2, 'L')` (`refs.spelled`)."""

    def make(b):
        place = b.template('Place', input_('size', 'L', 1))
        b.member(place, 'north', size=q(2, 'L'))
        tank(b, value('found', 'L', formula(place.instances.by('size').at(q(2, 'L')).depth)))

    (found,) = refusals(make)
    assert (found.code, found.message) == (
        'unknown_name',
        "`Place.instances.by(size).at(2 L).depth`: 'depth' names nothing",
    )


def test_a_categorical_outcome_is_a_member_of_its_enum():
    b = Builder(UNITS)
    outcome = b.enum('Outcome', 'FIXED', 'FAILED')
    b.entity('m', value('d', None, categorical(outcome, FIXED=1, BROKEN=1)))
    with pytest.raises(ProgramError) as caught:
        b.finish()
    assert {each.code for each in caught.value.diagnostics} == {'enum_member'}


def test_a_flow_of_an_event_may_end_at_an_entity_parameters_store():
    """D13: `source: Tank` and `source.water` is the way to draw from a particular tank."""
    b = Builder(UNITS)
    keeper = b.entity(
        'keeper',
        value('water', 'L', 8, lower=0),
        event(
            'pour',
            param('source', p.EntityType('keeper')),
            flow('pipe', local.source.water, SINK),
            after(q(1, 'h')),
        ),
    )
    b.setup(start(keeper.pour, keeper))
    assert check(b.finish()) == ()


def located_tank():
    """A tank with an input, a link to a place, a flow, an event that takes a place and a solver
    with two inputs; and two formulas that read the size of the place that a lookup by size finds,
    by a fixed key and by a key that moves."""
    b = Builder(UNITS)
    place = b.template('Place', input_('size', 'L', 1), value('level', 'L', 0))
    b.member(place, 'north', size=q(2, 'L'))
    b.member(place, 'south', size=q(3, 'L'))
    by_size = place.instances.by('size')
    tank(
        b,
        input_('rate', 'L/h', 1),
        link('home', 'Place'),
        flow('drain', this.water, SINK, request=q(1, 'L/h')),
        event('go', param('spot', ref_to('Place')), after(q(1, 'h'))),
        value('steady', 'L', formula(by_size.at(this.home.size).size)),
        value('moving', 'L', formula(by_size.at(this.water).size)),
        solver(
            's', given('cap', this.home.size), given('now', this.water), unknown('x', 'L'), minimize(local.x)
        ),
        home='north',
    )
    return b.finish()


def formula_read(template, name):
    """The one path that the formula `name` of a template reads."""
    ((_, path),) = template.part(name).init.expr.reads
    return path


def test_the_paths_of_a_program_are_resolved_once():
    """`check.resolved(program)`: what each path names in a scope, at its start and at each step
    (`chain`), and the type and unit of a read of it (`domain`), found once for each program and read
    by the checker and the proofs alike. What gives an expression no value, a flow, has no domain; a
    path that names nothing ends in None, without a refusal."""
    program = located_tank()
    paths = checker.resolved(program)
    assert checker.resolved(program) is paths
    assert Proofs(program, Configuration(Request(1))).paths is paths
    tank_, place = program.template('tank'), program.template('Place')
    on_tank = Scope(tank_)
    water = paths.of(Path(THIS, ('water',)), on_tank)
    assert paths.of(Path(THIS, ('water',)), on_tank) is water
    assert water.chain == (Found('member', tank_), Found('value', tank_.part('water'), tank_))
    assert water.domain == units.Unit((('volume', 1),))
    linked = Found('value', tank_.part('home'), tank_)
    size = paths.of(Path(THIS, ('home', 'size')), on_tank)
    assert size.chain[1:] == (linked, Found('value', place.part('size'), place))
    assert paths.of(Path(THIS, ('home',)), on_tank).domain == units.Unit(kind='entity of Place')
    rate = units.Unit((('time', -1), ('volume', 1)))
    assert paths.of(Path(THIS, ('drain', 'request')), on_tank).domain == rate
    assert paths.of(Path(THIS, ('drain',)), on_tank).domain is None
    nowhere = paths.of(Path(THIS, ('nowhere',)), on_tank)
    assert (nowhere.chain, nowhere.domain, nowhere.fixed) == ((Found('member', tank_), None), None, False)
    # A bare name of a solver's input is its binding, and a path from it names what its source names.
    in_solver = Scope(tank_, solver=tank_.part('s'))
    assert paths.bare('cap', in_solver) == Found('input', tank_.part('s').inputs[0], tank_.part('s'))
    assert paths.found(Path(Local('cap')), in_solver) == size.found


def test_a_path_is_fixed_when_it_names_what_is_fixed_by_what_is_fixed():
    """The one rule of fixedness. A path names what keeps one value for the run when it names a
    member, an input or a link (`check.fixed`); it is fixed (`Resolved.fixed`) when it also selects
    that by what is fixed: not through the occurrences of an event, which a start adds to, a lookup
    by a fixed key, an input of a solver by a fixed source."""
    program = located_tank()
    paths = checker.resolved(program)
    tank_ = program.template('tank')
    on_tank, in_solver = Scope(tank_), Scope(tank_, solver=tank_.part('s'))
    spot = Path(Named('tank'), ('go', 'occurrences', 'spot'))
    # (path, scope, whether it names what is fixed, whether it is fixed)
    cases = [
        (Path(THIS), on_tank, True, True),  # a member
        (Path(THIS, ('water',)), on_tank, False, False),  # a stored value
        (Path(THIS, ('rate',)), on_tank, True, True),  # an input
        (Path(THIS, ('home',)), on_tank, True, True),  # a link
        (Path(THIS, ('home', 'size')), on_tank, True, True),  # an input of the member linked
        (Path(THIS, ('home', 'level')), on_tank, False, False),
        (Path(THIS, ('steady',)), on_tank, False, False),  # a formula, whatever it reads
        (Path(THIS, ('drain',)), on_tank, False, False),
        (formula_read(tank_, 'steady'), on_tank, True, True),  # found by a fixed key
        (formula_read(tank_, 'moving'), on_tank, True, False),  # found by a key that moves
        (spot, Scope(), True, False),  # the place that each occurrence of `go` takes
        (Path(Local('cap')), in_solver, True, True),  # an input of a solver bound to an input
        (Path(Local('now')), in_solver, False, False),
        (Path(Local('x')), in_solver, False, False),  # an unknown of the solver
    ]
    for path, scope, names_fixed, fixed in cases:
        resolved = paths.of(path, scope)
        assert (checker.fixed(resolved.found), resolved.fixed) == (names_fixed, fixed), path


def test_statements_share_one_order_with_their_scopes_branches_and_expression_reads():
    b = Builder(UNITS)
    mode = b.enum('Mode', 'HOLD', 'POUR')
    update = assign(this.level, formula(this.water))
    pour = move(q(1, 'L'), this.water, this.spare)
    choice = switch(this.mode, case(mode.HOLD, update, when=this.on), case(mode.POUR, pour))
    body = after(q(1, 'h'), builders.if_(this.on, [choice]))
    trigger = when(this.on, start(this.run, local.seen), captures=(value('seen', 'L', this.water),))
    tank = b.entity(
        'tank',
        value('water', 'L', 8, lower=0),
        value('spare', 'L', 0, lower=0),
        value('level', 'L', formula(q(0, 'L'))),
        value('mode', mode, mode.POUR),
        value('on', BOOL, True),
        event('run', param('seen', 'L'), body, trigger),
    )
    b.setup(start(tank.run, tank.water))
    program = b.finish()
    paths = checker.resolved(program)
    template = program.template('tank')
    run = template.events[0]
    (trigger,) = run.triggers
    rows = paths.statements.of(run)
    assert [branch for _, branch in rows] == [False, True, True, True, False]
    branch, choice, update, pour, fire = (s for s, _ in rows)
    assert [scope for _, scope in paths.statements.scoped] == [
        Scope(),
        *([Scope(template, run)] * 4),
        Scope(template, trigger=trigger),
    ]
    assert paths.definitions == ((update, Scope(template, run)),)
    assert [tuple(checker.statement_expressions(s)) for s, _ in rows] == [
        (branch.test,),
        (choice.selector, choice.cases[0].guard),
        (update.value.expr,),
        (pour.amount,),
        fire.args,
    ]


def test_statement_inventory_accepts_copies_and_walks_nested_defaults_as_bodies():
    b = Builder(UNITS)
    mode = b.enum('Mode', 'OFF', 'ON')
    fallback = builders.if_(this.on, [assign(this.count, 1)], [assign(this.count, 2)])
    choice = switch(this.mode, case(mode.OFF, assign(this.count, 3)), orelse=[fallback])
    b.entity(
        'meter',
        value('mode', mode, mode.ON),
        value('on', BOOL, True),
        value('count', '', 0),
        event('choose', after(q(1, 'h'), choice)),
    )
    program = b.finish()
    rows = checker.resolved(program).statements
    (event_,) = program.template('meter').events
    body = event_.steps[0].body
    (choice,) = body
    (fallback,) = choice.orelse
    expected = (
        (choice, False),
        (choice.cases[0].body[0], True),
        (fallback, True),
        (fallback.then[0], True),
        (fallback.orelse[0], True),
    )
    assert rows.of(replace(event_)) == rows.of(tuple(list(body))) == expected
    assert rows.of(choice.orelse) == ((fallback, False), *expected[3:])
    assert rows.of(fallback.orelse) == ((fallback.orelse[0], False),)
    assert rows.of(()) == ()
