"""A read is fixed only if its value and what selects that value stay fixed."""

from dataclasses import replace

import pytest

from napkin.core import expr as nodes
from napkin.engine.report import Lag, report
from napkin.engine.timeline import Plan, Run, dumps, loads, methods_for, read, resume, run
from napkin.engine.timeline.collections import Collection
from napkin.engine.timeline.plan import COMPONENT, DECLARED, FAMILY, LINES, MOVING_DECLARED, SPARSE
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint, Checkpoint
from napkin.program.reach import reach
from tests.engine.resume_parity import assert_resume_parity

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}

SCHEDULE = """scenario "Schedule"
    horizon 4 h
Table:
    hour = formula(0 h)
    input pace: L/h = 0 L/h
first: Table
second: Table
    hour = formula(2 h)
    pace = 10 L/h
tank:
    water: L = 0 L
    seen: L/h = 0 L/h
    flow fill: SOURCE -> this.water
        request = formula(Table.instances.by(hour).at(t).pace)
{solver}    shift = event():
        after 1 h:
            second.hour = formula(3 h)
        after 0.5 h:
            this.seen = this.fill.request
tank.shift.start()
"""

SOLVER = """    share = solver:
        inputs:
            out = this.fill
        solve_for:
            out.actual_rate
"""


@pytest.mark.parametrize('method', (FAMILY, LINES, COMPONENT, SPARSE, DECLARED, MOVING_DECLARED))
def test_a_redefined_key_moves_the_step_of_a_rate(method):
    solver = SOLVER if method in (DECLARED, MOVING_DECLARED) else ''
    model = compile_text(SCHEDULE.format(solver=solver), UNITS)
    assert method in methods_for(model.program, model.configuration)['tank.fill']
    config = replace(model.configuration, method=method)
    straight = run(model.program, config)
    live = Run(Plan.of(model.program, config), (Breakpoint('tank.shift.step[1]'),))
    stop = live.run()
    assert isinstance(stop, Checkpoint) and stop.record.end == 1.5
    for record in (straight, live.resume(), resume(model.program, loads(dumps(stop)))):
        assert record.failure is None, record.failure
        water, request = read(record, model.program, ['tank.water', 'tank.fill.request'], [4, 0, 2, 2.5, 3])
        assert water.values == pytest.approx((10, 0, 0, 0, 0))
        assert request.values == (10, 0, 0, 0, 10)
        assert_resume_parity(straight, record)


def test_a_stage_can_read_a_new_schedule_before_committing_it():
    source = SCHEDULE.format(solver='').replace(
        'second.hour = formula(3 h)\n        after 0.5 h:', 'second.hour = formula(1 h)'
    )
    model = compile_text(source, UNITS)
    record = run(model.program, model.configuration)
    assert record.failure is None
    seen, water = read(record, model.program, ['tank.seen', 'tank.water'], [1, 4])
    assert seen.values == (10, 10)
    assert water.values == (0, 30)


def test_a_schedule_changes_only_from_the_redefinition_on():
    source = SCHEDULE.format(solver='').replace('after 1 h:', 'after 2.5 h:')
    model = compile_text(source, UNITS)
    record = run(model.program, model.configuration)
    assert record.failure is None
    water, rate = read(record, model.program, ['tank.water', 'tank.fill.request'], [4, 2, 2.5, 3])
    assert water.values == (15, 0, 5, 5)
    assert rate.values == (10, 10, 0, 10)


@pytest.mark.parametrize(
    'expression, at',
    [
        ('Table.instances.by(hour).at(2.5 h).pace > 0 L/h', 1),
        ('Table.instances.by(hour).at(t).pace < 10 L/h', 3),
    ],
)
def test_a_watched_condition_follows_a_new_key(expression, at):
    model = compile_text(SCHEDULE.format(solver='') + f'assert {expression}\n', UNITS)
    record = run(model.program, model.configuration)
    assert record.failure is not None and record.failure.detail('kind') == 'assertion'
    assert record.failure.t == at


@pytest.mark.parametrize('read_level', ['plant.level', 'plant.relay', 'sum(Plant.instances.level)'])
def test_assertions_watch_an_initially_constant_formula_that_can_be_redefined(read_level):
    model = compile_text(
        f"""scenario "Assertion"
    horizon 2 h
Plant:
    level = formula(1)
    relay = formula(this.level)
plant: Plant
owner:
    update = event(target: Plant):
        after 1 h:
            target.level = formula(-1)
owner.update.start(plant)
assert {read_level} > 0
""",
        UNITS,
    )
    record = run(model.program, model.configuration)
    assert record.failure is not None and record.failure.detail('kind') == 'assertion'
    assert record.failure.t == 1


def lagged(model, record, name):
    return report(record, model.program, model.configuration, [name], [2], lags={name: Lag(0, 2)}).values[0]


@pytest.mark.parametrize(
    'test, rtol, fires',
    [
        ('count(this.unstarted.occurrences) == 1e-10', 1e-9, True),
        ('1e-10 == count(this.unstarted.occurrences)', 1e-9, True),
        ('count(this.unstarted.occurrences) == 1e-8', 1e-9, False),
        ('count(this.unstarted.occurrences) == 1e-8', 1e-7, True),
        ('0 == 1e-10', 1e-9, False),
    ],
)
def test_a_count_of_zero_keeps_its_comparison_floor_in_the_reach_proof(test, rtol, fires):
    model = compile_text(
        f"""scenario "Reach"
    horizon 2 h
plant:
    total: number = 5
    unstarted = event():
        after 1 h
    update = event():
        when {test}:
            this.update.start()
            reset when false
        after 1 h:
            this.total -= 1
""",
        UNITS,
    )
    cfg = model.configuration
    model = replace(model, configuration=replace(cfg, numerics=replace(cfg.numerics, rtol=rtol)))
    record = run(model.program, model.configuration)
    assert record.failure is None
    assert read(record, model.program, ['plant.total'], [0, 2])[0].values == (5, 4 if fires else 5)
    assert reach(model.program, model.configuration).events['plant.update'][0] is fires
    total = lagged(model, record, 'plant.total')
    assert total.lag == (None if fires else Lag(0, 2))
    assert total.values == pytest.approx((4 if fires else 5,))
    assert any(part.origin == 'plant.update' and part.exercised is fires for part in total.trail)


@pytest.mark.parametrize('alias', [False, True])
@pytest.mark.parametrize(
    'path, before, after', [('yard.rate', 12, 2), ('yard.choice', 10, 2), ('yard.nested', 12, 10)]
)
def test_a_fixed_field_of_a_changing_selection_can_fall(alias, path, before, after):
    filtered = 'Site.instances.where(limit > this.clock)'
    ranked = 'Site.instances.by(rank)'
    model = compile_text(
        f"""scenario "Filters"
    horizon 2 h
Site:
    input limit: number = 1
    input priority: number = 10
    rank: number = 0
early: Site
    rank = 1
late: Site
    limit = 4
    priority = 2
yard:
    clock: number = 0
    sites = {filtered}
    ranked = {ranked}
    rate = formula(sum({'this.sites' if alias else filtered}.priority))
    choice = formula({'this.ranked' if alias else ranked}.at(1).priority)
    nested = formula(sum(Site.instances.where(limit < {'this.ranked' if alias else ranked}.at(1).priority).priority))
    change = event():
        after 1 h:
            this.clock = 2
            early.rank = 2
yard.change.start()
""",
        UNITS,
    )
    record = run(model.program, model.configuration)
    assert record.failure is None
    assert read(record, model.program, [path], [0, 2])[0].values == (before, after)
    result = lagged(model, record, path)
    assert result.lag is None and result.values == (after,)


@pytest.mark.parametrize('source', ['Entry.instances', '<second, first>', 'entries'])
def test_a_literal_key_inside_a_band_can_select_the_falling_sibling(source):
    model = compile_text(
        f"""scenario "Creation numbers"
    horizon 2 h
Entry:
    level: number = 10
first: Entry
second: Entry
entries = Entry.instances
result = formula({source}.at(0.9999999995).level)
owner:
    change = event():
        after 1 h:
            second.level = 2
owner.change.start()
""",
        UNITS,
    )
    record = run(model.program, model.configuration)
    assert record.failure is None
    assert read(record, model.program, ['result'], [0, 2])[0].values == (10, 2)
    result = lagged(model, record, 'result')
    assert result.lag is None and result.values == (2,)


@pytest.mark.parametrize('key, moving', [('t', False), ('t + 1 h', True)])
def test_the_clock_and_prediction_walk_each_watch_once_per_definition(monkeypatch, key, moving):
    source = SCHEDULE.format(solver='') + f'assert Table.instances.by(hour).at({key}).pace < 11 L/h\n'
    model = compile_text(source, UNITS)
    walk = Plan.watched_keys
    visits = []

    def counted(plan, roots):
        visits.append((plan.version, roots))
        return walk(plan, roots)

    monkeypatch.setattr(Plan, 'watched_keys', counted)
    live = Run(Plan.of(model.program, model.configuration))
    assert live.run().failure is None
    _, _, condition = live.plan.checks[0]
    roots = nodes.names(condition)
    assert bool(live.triggers.banded(again=True)) != moving
    assert bool(live.triggers._keyed(condition)) == moving
    assert visits == [(0, roots), (1, roots)]


def test_a_watch_classifies_shared_keys_once_and_stops_at_a_rate(monkeypatch):
    model = compile_text(
        SCHEDULE.format(solver='').replace(
            '    flow fill:',
            """    base = formula(Table.instances.by(hour).at(t).pace)
    variable = formula(Table.instances.by(hour).at(t + 1 h).pace)
    both = formula(this.base + this.variable)
    alias = formula(this.both)
    flow fill:""",
        ),
        UNITS,
    )
    original = Plan.of(model.program, model.configuration)
    live = Run(original)
    plan = live.plan
    reads = Collection.reads
    visited = []

    def counted(self, plan):
        visited.append(self)
        return reads(self, plan)

    monkeypatch.setattr(Collection, 'reads', counted)
    found = live.triggers._watched_keys((nodes.ref('tank.both'), nodes.ref('tank.alias')))
    assert found.steps == {plan.values['tank.base'].node.name}
    assert found.selectors == {plan.values['tank.variable'].node.name}
    assert len(visited) == 2
    # Another expression with the same watched names needs the same classification.
    again = live.triggers._watched_keys((nodes.ref('tank.alias'), nodes.ref('t'), nodes.ref('tank.both')))
    assert again == found and len(visited) == 2
    hidden = live.triggers._watched_keys((nodes.ref('tank.fill.request'),))
    assert not hidden.steps and not hidden.selectors
    assert len(visited) == 2

    roots = (nodes.ref('tank.alias'),)
    before = plan.savepoint(('tank.alias',), ())
    assert live.triggers._watched_keys(roots) == found
    plan.define('tank.alias', nodes.ref('tank.base'), 1, 0)
    changed = live.triggers._watched_keys(roots)
    assert changed.steps == found.steps and not changed.selectors
    saved = dict(plan.run_state())
    plan.take_back(before)
    assert live.triggers._watched_keys(roots) == found

    restored = Run(original)
    assert restored.triggers._watched_keys(roots) == found
    restored.plan.load_run_state(saved)
    assert restored.triggers._watched_keys(roots) == changed
