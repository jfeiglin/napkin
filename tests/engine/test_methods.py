"""The four methods of the connected sets of a run (docs/engine/methods.md). Two questions choose the
method of a set: whether a declared solver owns it, and whether its rates move between moments
(`plan.METHOD_OF`; `tests/architecture/test_general.py` holds that no other property of a set counts).

| | the rates hold | the rates move |
|---|---|---|
| no solver | `lines` | `sparse` |
| a declared solver | `declared` | `moving_declared` |

Here: the instances and the levels in which a run makes its sets; a method that the configuration forces
(`Configuration.method`), and the methods that can hold each set of a run (`napkin.engine.methods_for`);
the levels of sets whose sharing raises or caps their flows; and which flows are rigid, which Lines
reads (`Plan.rigid`)."""

import math
from dataclasses import replace

import pytest

from napkin.engine import dumps, loads, methods_for, read, resume, run
from napkin.engine.timeline import Plan, Run
from napkin.model.compile import compile_text
from napkin.program.canonical import configuration_bytes
from napkin.program.checkpoint import Breakpoint, Checkpoint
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


MIXED = """scenario "Installation order"
    horizon 1 h
pool:
    first: L = 0 L
    second: L = 0 L
    third: L = 0 L
    refill: L = 0 L
    mirror: L = 0 L
    fixed: L = 0 L
    seed: L = 0 L
    warm: L = 0 L
    flow tap: SOURCE -> SINK
        request = 1 L/h
    flow copy: SOURCE -> this.mirror
        request = formula(this.supply.actual_rate)
    flow b: SOURCE -> this.second
        request = formula(this.a.actual_rate)
    flow c: SOURCE -> this.third
        request = formula(this.a.actual_rate)
    flow a: SOURCE -> this.first
        request = formula(t / (1 h) * (1 L/h))
    flow supply: SOURCE -> this.refill
        request = 2 L/h
    flow drip: SOURCE -> SINK
        request = 3 L/h
    flow fixed_fill: SOURCE -> this.fixed
        request = 1 L/h
    flow heating: SOURCE -> this.warm
        request = formula(t / (1 h) * (1 L/h))
    flow open: SOURCE -> SINK
        request = formula(t / (1 h) * (1 L/h))
        capacity = 5 L/h
    flow moving: SOURCE -> this.seed
        request = formula(t / (1 h) * (1 L/h))
    flow still: SOURCE -> SINK
        request = 1 L/h
    dynamic = solver:
        solve_for:
            this.moving.actual_rate
    held = solver:
        solve_for:
            this.still.actual_rate
"""


def test_the_joint_sets_come_first_and_the_lines_of_a_level_share_an_instance():
    model = compile_text(MIXED, UNITS)
    machine = Run(Plan.of(model.program, model.configuration))
    record = machine.run()
    assert record.failure is None
    ways = machine.ways
    assert ways.grouped == {0, 1, 2}
    assert [
        (way.method, [flow.removeprefix('pool.') for flow in way.flows], [ways.levels[k] for k in way.keys])
        for way in ways.instances
    ] == [
        ('sparse', ['a', 'b', 'c'], [0, 1, 1]),  # Producer before its two readers in source order.
        ('lines', ['tap', 'supply', 'drip', 'fixed_fill'], [0, 0, 0, 0]),
        ('sparse', ['heating'], [0]),
        ('sparse', ['open'], [0]),
        ('moving_declared', ['moving'], [0]),  # Both kinds of solver keep their relative order.
        ('declared', ['still'], [0]),
        ('lines', ['copy'], [1]),
    ]
    # b and c integrate a's ramp. The separate copy sees the settled 2 L/h supply.
    names = ['pool.first', 'pool.second', 'pool.third', 'pool.mirror']
    assert [r.values[0] for r in read(record, model.program, names, [1])] == pytest.approx([0.5, 0.5, 0.5, 2])


def test_a_configuration_takes_only_the_names_of_the_methods():
    assert Configuration(Request(1)).method is None
    for method in METHODS:
        assert Configuration(Request(1), method=method).method == method
    with pytest.raises(ConfigurationError, match=r"the method is one of lines, .*, not 'radau'"):
        Configuration(Request(1), method='radau')


def test_a_configuration_with_no_method_has_the_bytes_of_one_before_the_field():
    plain = Configuration(Request(1))
    assert b'method' not in configuration_bytes(plain)
    assert configuration_bytes(replace(plain, method='sparse')) != configuration_bytes(plain)


@pytest.mark.parametrize(
    ('request_', 'listed', 'exact'),
    [
        ('3 L/h', ('lines', 'sparse'), lambda t: max(0, 10 - 3 * t)),
        ('formula(this.water / (5 h))', ('sparse',), lambda t: 10 * math.exp(-t / 5)),
    ],
    ids=['held', 'moving'],
)
def test_each_method_that_can_hold_the_set_gives_its_exact_levels(request_, listed, exact):
    model = compile_text(TANK.format(request=request_), UNITS)
    assert methods_for(model.program, model.configuration) == {'tank.drain': listed}
    for method in listed:
        machine = Run(Plan.of(model.program, replace(model.configuration, method=method)))
        record = machine.run()
        assert record.failure is None, (method, record.failure)
        assert machine.ways.instance_of('tank.drain').method == method
        assert record.manifest.method == method
        (levels,) = read(record, model.program, ['tank.water'], [0.5, 2, 4])
        assert levels.values == pytest.approx([exact(t) for t in (0.5, 2, 4)], rel=1e-7, abs=1e-9), method


def test_a_method_that_cannot_hold_a_set_stops_the_run_at_its_start_and_names_the_set():
    model = compile_text(TANK.format(request='formula(this.water / (5 h))'), UNITS)
    record = run(model.program, replace(model.configuration, method='lines'))
    assert record.failure is not None and record.failure.t == 0
    assert record.failure.detail('kind') == 'method_cannot_hold'
    assert 'tank.drain' in record.failure.detail('message')


@pytest.mark.parametrize(('limit', 'listed'), [('2 L/h', ('declared', 'moving_declared'))])
def test_a_declared_method_applies_to_the_sets_of_a_declared_solver(limit, listed):
    model = compile_text(SOLVER.format(limit=limit), UNITS)
    assert methods_for(model.program, model.configuration) == {'tank.drain': listed}
    for method in listed:
        record = run(model.program, replace(model.configuration, method=method))
        assert record.failure is None, (method, record.failure)
        (water,) = read(record, model.program, ['tank.water'], [4])
        assert water.values == pytest.approx((2,), abs=1e-9)
    for method in ('lines', 'sparse'):  # a plain method: the solver's set keeps its own
        record = run(model.program, replace(model.configuration, method=method))
        assert record.failure is None, (method, record.failure)


def test_a_moving_problem_cannot_run_on_declared():
    model = compile_text(SOLVER.format(limit='this.water / (2 h)'), UNITS)
    assert methods_for(model.program, model.configuration) == {'tank.drain': ('moving_declared',)}
    record = run(model.program, replace(model.configuration, method='declared'))
    assert record.failure is not None and record.failure.t == 0
    assert record.failure.detail('kind') == 'method_cannot_hold'
    assert 'tank.drain' in record.failure.detail('message')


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
    assert restored.ways.instance_of('tank.drain').method == 'sparse'
    record = resume(model.program, checkpoint)
    assert record.failure is None and record.manifest.method == 'sparse'
    assert_resume_parity(run(model.program, config), record)


# Sets whose rates move and are not what their flows ask: local sharing caps them at an endpoint or
# raises them through an empty store or an endpoint's request. Each level is worked by hand.
SHARED = {
    # An outflow capacity of 3 L/h binds at the start: the tank falls at 3 L/h to 10 L at 10/3 h, then
    # as w' = -w/5 - 1, so w = 15 e^(-(t - 10/3)/5) - 5, and it is empty at 10/3 + 5 ln 3 h.
    'binds': (
        """scenario "Basin"
    horizon 10 h
basin:
    water: L = 20 L in [0 L,]
        outflow.capacity = 3 L/h
    flow a: this.water -> SINK
        request = formula(this.water / (5 h))
    flow b: this.water -> SINK
        request = 1 L/h
""",
        'basin.water',
        [1, 10 / 3, 5, 8, 10],
        [17, 10, 15 * math.exp(-1 / 3) - 5, 15 * math.exp(-14 / 15) - 5, 0],
    ),
    # An outflow capacity of 4 L/h binds from 8 L on: w = 20 (1 - e^(-t/2)) to 2 ln(5/3) h, then
    # w = 8 + 6 (t - 2 ln(5/3)).
    'binds_later': (
        """scenario "Tank"
    horizon 3 h
tank:
    water: L = 0 L in [0 L,]
        outflow.capacity = 4 L/h
    flow fill: SOURCE -> this.water
        request = 10 L/h
    flow leak: this.water -> SINK
        request = formula(this.water / (2 h))
""",
        'tank.water',
        [0.5, 1, 2, 3],
        [20 * (1 - math.exp(-0.25)), 20 * (1 - math.exp(-0.5))]
        + [8 + 6 * (t - 2 * math.log(5 / 3)) for t in (2, 3)],
    ),
    # An outflow capacity that reads the tank caps a constant request: w = 20 e^(-t/5).
    'capacity_moves': (
        """scenario "Tank"
    horizon 4 h
tank:
    water: L = 20 L in [0 L,]
        outflow.capacity = formula(this.water / (5 h))
    flow drain: this.water -> SINK
        request = 10 L/h
""",
        'tank.water',
        [1, 2, 4],
        [20 * math.exp(-t / 5) for t in (1, 2, 4)],
    ),
    # An outflow request of 3 L/h raises a flow that asks nothing: a = 10 - 3t, and b, which fills at
    # a / 1 h, holds 10t - 1.5t^2.
    'endpoint_request': (
        """scenario "Raised"
    horizon 2 h
a:
    water: L = 10 L in [0 L,]
        outflow.request = 3 L/h
b:
    water: L = 0 L in [0 L,]
pipe:
    flow out: a.water -> SINK
        request = 0 L/h
    flow fill: SOURCE -> b.water
        request = formula(a.water / (1 h))
""",
        'b.water',
        [0.5, 1, 2],
        [10 * t - 1.5 * t * t for t in (0.5, 1, 2)],
    ),
    # An empty store passes on what its outflow asks (D15): the flow into it, which asks nothing,
    # carries a / 1 h, so a = 10 e^(-t).
    'empty_store': (
        """scenario "Raised"
    horizon 2 h
a:
    water: L = 10 L in [0 L,]
b:
    water: L = 0 L in [0 L,]
pipe:
    flow f: a.water -> b.water
        request = 0 L/h
    flow g: b.water -> SINK
        request = formula(a.water / (1 h))
""",
        'a.water',
        [0.5, 1, 2],
        [10 * math.exp(-t) for t in (0.5, 1, 2)],
    ),
}


@pytest.mark.parametrize(('text', 'path', 'times', 'expected'), SHARED.values(), ids=SHARED)
def test_a_moving_set_whose_sharing_caps_or_raises_its_flows_has_its_exact_levels(
    text, path, times, expected
):
    model = compile_text(text, UNITS)
    assert set(methods_for(model.program, model.configuration).values()) == {('sparse',)}
    record = run(model.program, model.configuration)
    assert record.failure is None, record.failure
    (found,) = read(record, model.program, [path], times)
    assert found.values == pytest.approx(expected, rel=1e-7, abs=1e-9)


# Sets of the same kind whose rates hold through the run, though each reads a store or the time: the level
# is one line.
STEADY = {
    # The request reads an empty tank that nothing feeds, so it holds at 2 L/h, and the outflow capacity
    # of 1 L/h binds through the run: b = 10 - t.
    'holds': (
        """scenario "Capped"
    horizon 4 h
a:
    water: L = 0 L in [0 L,]
    flow out: this.water -> SINK
        request = 1 L/h
b:
    water: L = 10 L in [0 L,]
        outflow.capacity = 1 L/h
    flow out: this.water -> SINK
        request = formula(a.water / (1 h) + 2 L/h)
""",
        'b.water',
        [1, 4],
        [9, 6],
    ),
    # `idle` asks the least of 2 L/h and a formula that is always zero, so it carries nothing: w = 10 - t.
    'asks_zero': (
        """scenario "Idle"
    horizon 4 h
tank:
    water: L = 10 L in [0 L,]
    flow out: this.water -> SINK
        request = 1 L/h
    flow idle: this.water -> SINK
        request = formula(min(this.asked, 2 L/h))
    asked = formula(0 L/h * (max(t, 1 h) / (1 h)) ** 2)
""",
        'tank.water',
        [1, 4],
        [9, 6],
    ),
}


@pytest.mark.parametrize(('text', 'path', 'times', 'expected'), STEADY.values(), ids=STEADY)
def test_a_set_whose_shared_rates_hold_has_its_line_to_roundoff(text, path, times, expected):
    model = compile_text(text, UNITS)
    record = run(model.program, model.configuration)
    assert record.failure is None, record.failure
    (found,) = read(record, model.program, [path], times)
    assert found.values == pytest.approx(expected, rel=1e-12)


PIPES = """scenario "Two pipes"
    horizon 4 h
tank:
    water: L = 10 L in [0 L,]
    use: L = 0 L in [0 L,]
    flow pipe: this.water -> this.use
        request = 2 L/h
        capacity = {pipe}
    flow out: this.use -> SINK
        request = 3 L/h
        capacity = formula(this.out.request)
"""


@pytest.mark.parametrize(
    ('pipe', 'rigid', 'rate'),
    [
        ('formula(this.pipe.request)', True, 2),
        ('2 L/h', True, 2),
        ('1 L/h', True, 1),
        ('formula(2 * this.pipe.request)', False, 3),
        ('4 L/h', False, 3),
    ],
)
def test_a_flow_is_rigid_where_its_capacity_gives_at_most_its_request_at_every_state(pipe, rigid, rate):
    """`Plan.rigid` decides by what a capacity gives: `formula(this.pipe.request)` is the request at
    every state, as a captured capacity at most the request is. Where each flow is rigid, a moment of
    Lines solves downstream only (`Lines.closed`). The empty `use` passes on what `out` asks, 3 L/h,
    up to the capacity of `pipe`: a rigid pipe carries its request or less, so both carry `rate`."""
    model = compile_text(PIPES.format(pipe=pipe), UNITS)
    plan = Plan.of(model.program, model.configuration)
    machine = Run(plan)
    record = machine.run()
    assert record.failure is None, record.failure
    assert machine.plan.rigid(plan.flows['tank.pipe'], machine.held) is rigid
    lines = machine.ways.instance_of('tank.pipe')
    assert lines.method == 'lines' and lines.closed is rigid
    water, out = read(record, model.program, ['tank.water', 'tank.out.actual_rate'], [1, 2])
    assert water.values == pytest.approx([10 - rate, 10 - 2 * rate], rel=1e-12)
    assert out.values == pytest.approx([rate, rate], rel=1e-12)
