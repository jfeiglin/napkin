"""The choice of the method of each connected set (docs/engine/methods.md): the engine's own rule, a
method that the configuration forces (`Configuration.method`), and the methods that can hold each set
of a run (`napkin.engine.methods_for`)."""

import itertools
from dataclasses import replace

import pytest

from napkin.engine import methods_for, read, run
from napkin.engine.failures import SimulationError
from napkin.engine.numerics import COMPONENT_MOST_STORES
from napkin.engine.timeline import Plan, Run, resume
from napkin.engine.timeline.component import ComponentWay
from napkin.engine.timeline.family import Family
from napkin.engine.timeline.lines import Lines
from napkin.engine.timeline.plan import SOLVED, Group, choose, holds
from napkin.engine.timeline.sparse import Sparse
from napkin.model.compile import compile_text
from napkin.program.canonical import configuration_bytes
from napkin.program.checkpoint import Breakpoint, Checkpoint, dumps, loads
from napkin.program.config import METHODS, Configuration, ConfigurationError, Request
from tests.engine.resume_parity import assert_resume_parity

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}
TANK = """scenario "A tank"
    horizon 4 h
tank:
    water: L = 10 L in [0, 20]
    flow drain: this.water -> SINK
        request = {request}
    pause = event():
        after 1 h
tank.pause.start()
"""
SOLVER = """scenario "A solver"
    horizon 4 h
tank:
    water: L = 10 L in [0, 20]
    flow drain: this.water -> SINK
        request = 4 L/h
    plan = solver:
        solve_for:
            this.drain.actual_rate
        constraints:
            this.drain.actual_rate <= {limit}
"""


def groups():
    """A group of each combination of the facts that the choice reads."""
    for solver, moves, stores, single, directed, settled, looked, once, integrates in itertools.product(
        (False, True),
        (False, True),
        (0, 1, COMPONENT_MOST_STORES, COMPONENT_MOST_STORES + 1),
        *[(False, True)] * 6,
    ):
        yield Group('a.flow', solver, moves, stores, single, directed, settled, looked, once, integrates)


def documented(group):
    """The rule of docs/engine/methods.md, "How the plan chooses a method", and the sets that
    integrate with another, which run together on the sparse integrator (`ways.py`)."""
    if group.solver:
        return 'moving_declared' if group.moves else 'declared'
    if group.integrates:
        return 'sparse'
    if not group.stores:
        return 'sparse' if group.moves else 'lines'
    if not group.moves:
        return 'family' if group.single and not group.settled else 'lines'
    if (
        group.directed
        and not group.settled
        and not group.looked
        and group.stores <= COMPONENT_MOST_STORES
        and group.once
    ):
        return 'component'
    return 'sparse'


def test_the_engine_chooses_by_the_documented_rule_a_method_that_holds_the_set():
    for group in groups():
        method = choose(group)
        assert method == documented(group), group
        assert holds(method, group), group


@pytest.mark.parametrize('forced', METHODS)
def test_a_forced_method_runs_each_set_that_it_applies_to_or_names_the_set_it_cannot_hold(forced):
    for group in groups():
        if (forced in SOLVED) != group.solver:
            assert choose(group, forced) == choose(group), group  # it does not apply to the set
        elif holds(forced, group):
            assert choose(group, forced) == forced, group
        else:
            with pytest.raises(SimulationError, match=rf'^a\.flow: the method {forced}, ') as refused:
                choose(group, forced)
            assert refused.value.kind == 'method_cannot_hold'


def test_a_configuration_takes_only_the_names_of_the_six_methods():
    assert Configuration(Request(1)).method is None
    for method in METHODS:
        assert Configuration(Request(1), method=method).method == method
    with pytest.raises(ConfigurationError, match=r"the method is one of family, .*, not 'radau'"):
        Configuration(Request(1), method='radau')


def test_a_configuration_with_no_method_has_the_bytes_of_one_before_the_field():
    plain = Configuration(Request(1))
    assert b'method' not in configuration_bytes(plain)
    assert configuration_bytes(replace(plain, method='sparse')) != configuration_bytes(plain)


@pytest.mark.parametrize(
    ('request_', 'listed'),
    [
        ('3 L/h', ('family', 'lines', 'component', 'sparse')),
        ('formula(this.water / (5 h))', ('component', 'sparse')),
    ],
    ids=['held', 'moving'],
)
def test_each_method_that_can_hold_the_set_gives_the_same_levels(request_, listed):
    model = compile_text(TANK.format(request=request_), UNITS)
    assert methods_for(model.program, model.configuration) == {'tank.drain': listed}
    kinds = {'family': Family, 'lines': Lines, 'component': ComponentWay, 'sparse': Sparse}
    levels = {}
    for method in listed:
        machine = Run(Plan.of(model.program, replace(model.configuration, method=method)))
        record = machine.run()
        assert record.failure is None, (method, record.failure)
        assert type(machine.ways.instance_of('tank.drain')) is kinds[method]
        assert record.manifest.method == method
        (levels[method],) = read(record, model.program, ['tank.water'], [0.5, 2, 4])
    first = levels[listed[0]].values
    for method in listed[1:]:
        assert levels[method].values == pytest.approx(first, rel=1e-7, abs=1e-9), method


def test_a_method_that_cannot_hold_a_set_stops_the_run_at_its_start_and_names_the_set():
    model = compile_text(TANK.format(request='formula(this.water / (5 h))'), UNITS)
    for method in ('family', 'lines'):
        record = run(model.program, replace(model.configuration, method=method))
        assert record.failure is not None and record.failure.t == 0
        assert record.failure.detail('kind') == 'method_cannot_hold'
        assert record.failure.detail('message').startswith(f'tank.drain: the method {method}, ')


@pytest.mark.parametrize(('limit', 'listed'), [('2 L/h', ('declared', 'moving_declared'))])
def test_a_declared_method_applies_to_the_sets_of_a_declared_solver(limit, listed):
    model = compile_text(SOLVER.format(limit=limit), UNITS)
    assert methods_for(model.program, model.configuration) == {'tank.drain': listed}
    for method in listed:
        record = run(model.program, replace(model.configuration, method=method))
        assert record.failure is None, (method, record.failure)
        (water,) = read(record, model.program, ['tank.water'], [4])
        assert water.values == pytest.approx((2,), abs=1e-9)
    for method in (
        'family',
        'lines',
        'component',
        'sparse',
    ):  # a plain method: the solver's set keeps its own
        record = run(model.program, replace(model.configuration, method=method))
        assert record.failure is None, (method, record.failure)


def test_a_moving_problem_cannot_run_on_declared():
    model = compile_text(SOLVER.format(limit='this.water / (2 h)'), UNITS)
    assert methods_for(model.program, model.configuration) == {'tank.drain': ('moving_declared',)}
    record = run(model.program, replace(model.configuration, method='declared'))
    assert record.failure is not None and record.failure.t == 0
    assert record.failure.detail('kind') == 'method_cannot_hold'
    assert record.failure.detail('message').startswith('tank.drain: the method declared, ')


def test_a_checkpoint_keeps_the_method_and_a_resumed_run_uses_it():
    model = compile_text(TANK.format(request='3 L/h'), UNITS)
    stop = (Breakpoint('tank.pause.step[0]'),)
    plain = run(model.program, model.configuration, stop)
    assert isinstance(plain, Checkpoint) and plain.configuration.method is None
    assert b'"method"' not in dumps(plain)  # a run that forces no method has the bytes it had before
    config = replace(model.configuration, method='sparse')
    checkpoint = loads(dumps(run(model.program, config, stop)))
    assert checkpoint.configuration.method == 'sparse'
    restored = Run.restored(Plan.of(model.program, checkpoint.configuration), checkpoint)
    assert type(restored.ways.instance_of('tank.drain')) is Sparse
    record = resume(model.program, checkpoint)
    assert record.failure is None and record.manifest.method == 'sparse'
    assert_resume_parity(model.program, config, run(model.program, config), record)
