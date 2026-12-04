"""A grouped threshold puts its stock on the target, whatever the ceiling of its pipe: the method's
level misses the target by the residue of the contact (docs/design/decisions.md, change 37)."""

import math
from dataclasses import replace
from fractions import Fraction
from types import SimpleNamespace

import numpy as np
import pytest

from napkin.engine.continuous import dense
from napkin.engine.timeline import Plan, Run
from napkin.engine.timeline.stocks import ContactInterval
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint, Checkpoint, dumps, loads

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}


@pytest.mark.parametrize(
    'kind,method',
    [
        ('pipe', 'component'),
        ('pipe', 'sparse'),
        ('pipe', 'moving_declared'),
        ('inflow', 'sparse'),
        ('inflow', 'moving_declared'),
        ('outflow', 'sparse'),
        ('outflow', 'moving_declared'),
        ('equation', 'moving_declared'),
    ],
)
@pytest.mark.parametrize('rises', [True, False], ids=['exhausted', 'headroom'])
@pytest.mark.parametrize('cut', [False, True], ids=['continuous', 'resumed'])
def test_a_grouped_threshold_puts_its_stock_on_the_target_whatever_the_moving_capacity(
    kind, method, rises, cut
):
    cap = 't / (1 h) * (1 L/h)' if rises else '(3 - t / (1 h)) * (1 L/h)'
    target = '0.5000000001' if rises else '1.0000000001'
    stock_cap = f'\n        inflow.capacity = formula({cap})' if kind == 'inflow' else ''
    donor_cap = f'\n        outflow.capacity = formula({cap})' if kind == 'outflow' else ''
    pipe_cap = f'\n        capacity = formula({cap})' if kind == 'pipe' else ''
    text = f"""scenario "Moving capacity of a grouped contact"
    horizon 1 h
yard:
    tank: L = 0 L{stock_cap}
    donor: L = 2 L{donor_cap}
    flow fill: this.donor -> this.tank
        request = {2 if rises else 1} L/h{pipe_cap}
    watch = event():
        when this.tank >= {target} L:
            this.watch.start()
        after 0 h
    clock = event():
        after 1 h
"""
    if cut:
        text += """    cut = event():
        after 0.5 h
yard.cut.start()
"""
    text += 'yard.clock.start()\n'
    if method == 'moving_declared':
        text += """owner:
    share = solver:
        inputs:
            pipe = yard.fill
        solve_for:
            pipe.actual_rate
"""
        if kind == 'equation':
            text += f'        constraints:\n            pipe.actual_rate <= {cap}\n'
    model = compile_text(text, UNITS)
    model = replace(model, configuration=replace(model.configuration, method=method))
    stops = [Breakpoint('yard.clock.step[0]')]
    if cut:
        stops.insert(0, Breakpoint('yard.cut.step[0]'))

    def plan():
        return Plan.of(model.program, model.configuration)

    run = Run(plan(), tuple(stops))
    stop = run.run()
    if cut:
        assert isinstance(stop, Checkpoint) and stop.stop.t == 0.5
        run = Run.restored(plan(), loads(dumps(stop)))
        stop = run.resume()
    assert isinstance(stop, Checkpoint) and stop.stop.t == 1, stop
    way = run.ways.instance_of('yard.fill')
    amount = float(way.transferred('yard.fill', 1))
    # A declared endpoint is itself a numerical solve: the amount of the pipe is within 1e-12 L of
    # its integral. No correction goes on the pipe, whatever its ceiling: the contact puts the tank on
    # its target, 1e-10 L past the level of its method, and the donor keeps its own level.
    assert amount == pytest.approx(0.5 if rises else 1, abs=1e-12, rel=0)
    assert run.level('yard.tank', 1) == float(target)
    assert run.level('yard.donor', 1) == pytest.approx(2 - amount, rel=0, abs=1e-13)
    assert not [entry for entry in run.recorder.trace if entry.detail('placements')]
    record = run.resume()
    assert record.end == 1 and record.failure is None
    assert [entry.t for entry in record.entries('fire')] == [1]
    residues = dict(record.manifest.residues)
    assert residues['yard.tank'] == pytest.approx(float(Fraction(target)) - amount, rel=0, abs=1e-13)


@pytest.mark.parametrize('method', ['component', 'sparse', 'moving_declared'])
def test_a_capacity_that_opens_at_the_cut_moves_nothing_before_it(method):
    from tests.engine.test_threshold_transfer_placement import use_method

    source = """scenario "A hard capacity opens at the cutoff"
    horizon 1 h
yard:
    tank: L = 0 L
    flow fill: SOURCE -> this.tank
        request = 1 L/h
        capacity = formula(1 L/h if t < 1 h else 1000000 L/h)
    watch = event():
        when this.tank >= 1.0000000001 L:
            this.watch.start()
        after 0 h
    clock = event():
        after 1 h
yard.clock.start()
"""
    model = use_method(source, method, 'fill')
    run = Run(Plan.of(model.program, model.configuration))
    record = run.run()
    assert record.failure is None and record.end == 1
    # The capacity that opens at the cut moves nothing before it: the contact puts the tank on its
    # target, and the 1e-10 L is the residue of the contact.
    assert run.level('yard.tank', 1) == 1.0000000001
    assert dict(record.manifest.residues)['yard.tank'] == pytest.approx(1e-10, rel=0, abs=5e-15)
    assert [entry.t for entry in record.entries('fire')] == [1]
    assert not any(entry.detail('reason') for entry in record.entries('settle'))


@pytest.mark.parametrize('knots', [(), (0.5,)])
def test_a_grouped_stock_can_leave_its_band_and_return_without_crossing_its_target(knots):
    # This is a quadratic in Radau's cubic dense-output form. At both ends
    # of [0, 1] it lies inside [-1, 1], but at the turn it is -2.5 L.
    output = SimpleNamespace(t_old=0, h=1, y_old=np.array([-0.5]), Q=np.array([[-8.0, 8.0, 0.0]]))
    way = SimpleNamespace(
        amounts=SimpleNamespace(through=0),
        linear=lambda name: None,
        incoming_level=lambda name, at: -0.5 - 8 * at * (1 - at),
        breaks=lambda start, end: knots,
        motion=lambda weights, a, b: dense.of_step(output, [0], np.array([1.0]), a, b),
    )
    run = SimpleNamespace(
        ways=SimpleNamespace(instance_of=lambda name: way),
        clock=SimpleNamespace(crossing=2),
        comparison_band=lambda name, actual, target: 1,
    )
    located = (1 + math.sqrt(1.25)) / 2  # true zero, just after the moment
    interval = ContactInterval(run, 1.0, [('tank', 0.0, {located})])
    entered = (1 + math.sqrt(0.75)) / 2  # incoming root of level -1
    assert abs(interval.start - entered) <= math.ulp(entered)
    assert way.incoming_level('tank', interval.start) >= -1
