"""A setting that an occurrence writes through a parameter takes effect as it does through the path of
its member.

A statement can write the request or the capacity of a flow, a route, a leg or an endpoint, and the
allocation of an endpoint (docs/language/events.md, "Assign a value"). A capacity that the model leaves
out is a value of its own once a statement sets it: no limit until a stage writes another
(`Plan._open_capacities`). The plan opens it where it resolves the path of the statement, before the
run starts, and its connected set reads it from the start. A path from a parameter of an event that
names a member (`target.use.capacity`) is resolved only when an occurrence starts: the start opens the
capacity then (`RunPlan.occurrence`). The capacity takes its value of no limit there, and the set of the
flow or of the store is made again at the settling, so that it reads the capacity as the set of the
first program does (`Run.opened`).

Each case runs a program two times: the event `cap` writes through its parameter `target`, which names
the member `a`, and it writes the same path from `a`. The levels and the rates of the two records are
the same at each time, and the setting takes effect: the rate that it limits after the write is the
rate that the rules give. A stage writes at the start of its occurrence, in the same moment, or half
an hour after it.

Two forms are refused, each with its reason (docs/language/events.md): a formula that the statement
installs on the setting must not read the parameter, which ends with the occurrence, and a formula
that reads the capacity finds no value where only a statement through a parameter sets it, as the
plan is made before the member of the parameter is known.
"""

import pytest

from napkin.engine import Outside, dumps, loads
from napkin.engine import run as engine_run
from napkin.engine.timeline import Plan
from napkin.model.compile import compile_text
from napkin.model.language.problems import LanguageError
from napkin.program.checkpoint import Breakpoint
from napkin.session import Session

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}
PROGRAM = """scenario "A setting written through a parameter"
    horizon 4 h
Site:
    water: L = 100 L in [0,]
    got: L = 0 L in [0,]
    spare: L = 0 L in [0,]
FLOWS
a: Site
b: Site
yard:
    cap = event(target: Site):
        after DELAY:
STATEMENTS
    work = event():
        after 1 h:
            this.cap.start(a)
yard.work.start()
"""
# Two flows that leave `water`, each at 10 L/h.
TWO = """    flow use: this.water -> this.got
        request = 10 L/h
    flow spill: this.water -> this.spare
        request = 10 L/h
"""
ONE = """    flow use: this.water -> this.got
        request = 10 L/h
"""
CAPPED = """    shared: L = 100 L in [0,]
        outflow.capacity = 8 L/h
    flow use: this.shared -> this.got
        request = 10 L/h
    flow spill: this.shared -> this.spare
        request = 10 L/h
"""
BOUNDARIES = """    flow use: SOURCE -> SINK
        request = 10 L/h
    flow fill: SOURCE -> this.got
        request = 10 L/h
"""
ROUTE = """    flow link: this.water <-> this.got
        request = 10 L/h
"""
LEGS = """    flow pair:
        flow a: this.water -> this.got
            request = 10 L/h
        flow b: this.water -> this.spare
            request = 10 L/h
"""
# Each case: its flows, the statements of the stage (`X` is the member), and what the rules give
# after the write: (the name of a rate, its value after a write at 1 h, after a write at 1.5 h). A
# formula reads `a.water`, which the two flows of `TWO` drain at 20 L/h: 80 L at 1 h, 70 L at 1.5 h.
CASES = {
    'the capacity of a flow': (TWO, ['X.use.capacity = 5 L/h'], ('a.use.actual_rate', 5, 5)),
    'the capacity of a flow, a formula': (
        TWO,
        ['X.use.capacity = formula(a.water / (20 h))'],
        ('a.use.actual_rate', 4, 3.5),
    ),
    'the capacity of a flow from SOURCE to SINK': (
        BOUNDARIES,
        ['X.use.capacity = 5 L/h'],
        ('a.use.actual_rate', 5, 5),
    ),
    'the capacity of a flow from SOURCE': (
        BOUNDARIES,
        ['X.fill.capacity = 3 L/h'],
        ('a.fill.actual_rate', 3, 3),
    ),
    'the capacity of a route': (ROUTE, ['X.link.capacity = 5 L/h'], ('a.link.actual_rate', 5, 5)),
    'the capacity of a leg': (LEGS, ['X.pair.a.capacity = 5 L/h'], ('a.pair.served_fraction', 0.5, 0.5)),
    'the capacity of an outflow': (TWO, ['X.water.outflow.capacity = 6 L/h'], ('a.use.actual_rate', 3, 3)),
    'the capacity of an outflow, a formula': (
        TWO,
        ['X.water.outflow.capacity = formula(a.water / (20 h))'],
        ('a.use.actual_rate', 2, 1.75),
    ),
    'the capacity of an outflow of one flow': (
        ONE,
        ['X.water.outflow.capacity = 6 L/h'],
        ('a.use.actual_rate', 6, 6),
    ),
    'the capacity of an inflow': (TWO, ['X.got.inflow.capacity = 4 L/h'], ('a.use.actual_rate', 4, 4)),
    'the request of a flow': (TWO, ['X.use.request = 4 L/h'], ('a.use.actual_rate', 4, 4)),
    'the request of a flow, a formula': (
        TWO,
        ['X.use.request = formula(a.water / (20 h))'],
        ('a.use.actual_rate', 4, 3.5),
    ),
    'the request of a route': (ROUTE, ['X.link.request = -4 L/h'], ('a.link.actual_rate', -4, -4)),
    'the request of a leg': (LEGS, ['X.pair.a.request = 20 L/h'], ('a.pair.served_fraction', 1, 1)),
    'the request of an outflow': (
        TWO,
        ['X.use.request = 0 L/h', 'X.spill.request = 0 L/h', 'X.water.outflow.request = 6 L/h'],
        ('a.use.actual_rate', 3, 3),
    ),
    'the request of an inflow': (
        ONE,
        ['X.use.request = 2 L/h', 'X.got.inflow.request = 6 L/h'],
        ('a.use.actual_rate', 6, 6),
    ),
    'the allocation of an outflow': (
        CAPPED,
        ['X.shared.outflow.allocation = priority(X.use, X.spill)'],
        ('a.use.actual_rate', 8, 8),
    ),
}
DELAYS = {'0 h': 1.0, '0.5 h': 1.5}
TIMES = [k / 8 for k in range(33)]  # 0 h to the horizon


def program(flows, statements, member, delay):
    body = '\n'.join(f'            {statement.replace("X", member)}' for statement in statements)
    text = PROGRAM.replace('FLOWS\n', flows).replace('STATEMENTS', body).replace('DELAY', delay)
    return compile_text(text, UNITS)


def run(model):
    return engine_run(model.program, model.configuration, ())


def levels_and_rates(record, model):
    """The value of each stock and of each rate of the record at each time of `TIMES`."""
    stocks = {
        f'{member.id}.{value.name}'
        for template in model.program.templates
        for member in template.members
        for value in template.values
    }
    found = {}
    for history in record.histories:
        name = str(history.key)
        if name in stocks or name.endswith(('.actual_rate', '.served_fraction')):
            found[name] = [record.value(history.key, t) for t in TIMES]
    return found


@pytest.mark.parametrize('delay', sorted(DELAYS))
@pytest.mark.parametrize('case', sorted(CASES))
def test_a_setting_written_through_a_parameter_is_the_setting_written_through_the_member(case, delay):
    flows, statements, (rate, *after) = CASES[case]
    through, direct = (program(flows, statements, member, delay) for member in ('target', 'a'))
    written, expected = run(through), run(direct)
    assert written.failure is None and expected.failure is None
    found = levels_and_rates(written, through)
    assert found == levels_and_rates(expected, direct)
    assert found[rate][TIMES.index(DELAYS[delay])] == after[list(DELAYS).index(delay)]


def test_a_capacity_that_no_stage_wrote_reads_no_limit_through_a_parameter_too():
    """`+=` reads the capacity that it adds to: no limit, which no capacity may hold. Both programs stop
    at that statement with one failure."""
    through, direct = (program(TWO, ['X.use.capacity += 1 L/h'], member, '0 h') for member in ('target', 'a'))
    written, expected = run(through), run(direct)
    assert expected.failure is not None
    assert written.failure == expected.failure


def test_a_formula_that_a_statement_installs_through_a_parameter_must_not_read_it():
    """A setting of the member outlives the occurrence, and the parameter ends with it: the program is
    refused (docs/language/events.md, "State of an occurrence"). The same formula on the path of the
    member reads nothing of the occurrence."""
    statements = ['X.use.capacity = formula(X.water / (20 h))']
    with pytest.raises(LanguageError) as refused:
        program(TWO, statements, 'target', '0 h')
    assert refused.value.codes == ['lifetime']
    assert run(program(TWO, statements, 'a', '0 h')).failure is None


def test_a_formula_reads_a_capacity_left_out_only_where_a_path_of_its_member_sets_it():
    """A statement through a parameter opens the capacity when its occurrence starts, and the plan,
    made before the run, finds no value for a formula that reads it: the program is refused before the
    run, as it is where no statement sets the capacity (docs/language/events.md, "Parameters"). A
    statement on the path of the member opens it when the plan is made."""
    text = PROGRAM.replace('yard:\n', 'yard:\n    seen = formula(a.use.capacity)\n')
    for member, refused in (('target', True), ('a', False)):
        source = text.replace('FLOWS\n', TWO).replace(
            'STATEMENTS', f'            {member}.use.capacity = 5 L/h'
        )
        model = compile_text(source.replace('DELAY', '0 h'), UNITS)
        if refused:
            with pytest.raises(Outside):
                Plan.of(model.program, model.configuration)
        else:
            assert run(model).failure is None


@pytest.mark.parametrize('member', ['a', 'target'])
def test_a_direct_rate_follows_a_capacity_formula_opened_by_a_stage(member):
    model = program(
        """    flow use: SOURCE -> SINK
        request = 2 L/h
""",
        ['X.use.capacity = formula((5 - t / (1 h)) * (1 L/h))'],
        member,
        '0.5 h',
    )
    record = run(model)
    assert record.failure is None
    rates = levels_and_rates(record, model)
    assert rates['a.use.actual_rate'] == pytest.approx([min(2, 5 - t) for t in TIMES])
    assert rates['b.use.actual_rate'] == [2] * len(TIMES)


@pytest.mark.parametrize('capacity', ['3 L/h', 'formula((5 - t / (1 h)) * (1 L/h))'])
def test_a_direct_rate_keeps_its_unlimited_prefix_through_a_restore(capacity):
    model = compile_text(
        f"""scenario "A moving request before a new limit"
    horizon 4 h
plant:
    flow meter: SOURCE -> SINK
        request = 2 L/h
    change = event():
        after 0.5 h:
            this.meter.request = formula((2 + t / (1 h)) * (1 L/h))
        after 1 h:
            this.meter.capacity = {capacity}
        after 1 h
plant.change.start()
""",
        UNITS,
    )
    live = Session(model.program, model.configuration, [Breakpoint('plant.change.step[2]')])
    checkpoint = live.advance()
    assert checkpoint.stop.t == 2.5
    restored = Session.restored(model.program, loads(dumps(checkpoint)))
    expected = [2 if t < 0.5 else 2 + t for t in TIMES if t < 1.5]
    expected.extend(3 if capacity == '3 L/h' else 5 - t for t in TIMES if t >= 1.5)
    for session in (live, restored):
        assert session.advance() is None
        assert session.record.failure is None
        rates = levels_and_rates(session.record, model)
        assert rates['plant.meter.actual_rate'] == pytest.approx(expected)
