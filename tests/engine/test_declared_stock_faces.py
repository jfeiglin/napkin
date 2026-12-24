"""The declared solver decides which stock faces its allocated rates hold or release."""

from collections import Counter
from dataclasses import replace
from fractions import Fraction

import pytest

from napkin.engine import dumps, loads, read
from napkin.engine import run as engine_run
from napkin.engine.timeline import Plan, Run
from napkin.engine.timeline.declared import _DeclaredSolver
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint
from napkin.program.config import Configuration, Request
from tests.engine.test_random_solvers import program
from tests.reference.from_program import run_of, value_at

METHOD = {False: 'declared', True: 'moving_declared'}  # the method of the solver's set, by `moving`


@pytest.fixture(params=[False, True], ids=['held', 'moving'])
def moving(request):
    """Whether the solver's set runs on MovingDeclared, else on Declared (`Configuration.method`)."""
    return request.param


def test_a_declared_face_with_balanced_through_flow_keeps_its_stock(moving):
    # From 3/2 h, 5/6 L/h enters t0 and 1/2 + 1/3 L/h leaves it (t0.f0, which the solver does not
    # name, at its rate of local sharing). Summing the rounded rates gives a positive drift. t1 drains
    # at 1/2 L/h to zero at 6 h. (Seed 875 did the same under rule T; under the ruling R4 of change 36
    # its solver has no answer at 5/2 h.)
    model, keys = program(593)
    config = Configuration(Request(6), method=METHOD[moving])
    oracle, failed = run_of(model, config)
    assert failed is None
    machine = Run(Plan.of(model, config), (Breakpoint('t1.change0.step[0]'),))
    stopped = machine.run()
    restored = Run.restored(Plan.of(model, config), loads(dumps(stopped)))
    times = [Fraction(3), Fraction(9, 2), Fraction(6)]
    for run in (machine, restored):
        record = run.resume()
        assert record.failure is None
        assert (run.ways.instance_of('t1.water').method == 'moving_declared') == moving
        # t0 rests on its empty face, and t1 reaches its own at 6 h: each keeps its level there. What
        # its legs move apart from that level, a few last places when the integrated amounts round
        # differently (another platform), is its residue, inside its band (docs/design/decisions.md,
        # change 37).
        for name in ('t0.water', 't1.water'):
            assert run.level(name, 6) == 0
            residue = run.books.residues.get(name, 0.0)
            assert abs(residue) <= run.comparison_band(name, residue, 0)
        assert not [entry for entry in record.entries('settle') if entry.detail('placements')]
        for key, row in zip(keys, read(record, model, keys, list(map(float, times))), strict=True):
            # A located rate can change on either side of its rounded crossing clock.
            for i in (0, 2) if 'actual_rate' in key.steps else range(3):
                expected = float(value_at(oracle, model, key, times[i]))
                assert row.values[i] == pytest.approx(expected, abs=1e-10)


def test_a_genuine_inward_allocation_leaves_the_face_again_after_a_reset(moving, monkeypatch):
    model = compile_text(
        """scenario "Repeat a release from an empty store"
    horizon 2 h
yard:
    water: L = 0 L in [0,]
    mark = 0
    flow fill: SOURCE -> this.water
        request = formula(1.2 L/h + this.mark * (0 L/h))
    flow drain: this.water -> SINK
        request = 0.2 L/h
    change = event():
        after 1 h:
            this.water = 0 L
            this.mark = 1
        after 0.5 h:
            this.mark = 2
owner:
    share = solver:
        inputs:
            pipe = yard.fill
        solve_for:
            pipe.actual_rate
yard.change.start()
""",
        {'L': {'volume': 1}, 'h': {'time': 1}},
    )
    solved = _DeclaredSolver._solved
    calls = Counter()

    def count(self, t, *args):
        calls[t] += 1
        return solved(self, t, *args)

    monkeypatch.setattr(_DeclaredSolver, '_solved', count)
    record = engine_run(model.program, replace(model.configuration, method=METHOD[moving]))
    assert record.failure is None
    assert read(record, model.program, ['yard.water'], [0.5, 1, 1.5, 2])[0].values == pytest.approx(
        (0.5, 0, 0.5, 1)
    )
    assert calls[0] and calls[1.5] == 0
    if not moving:
        assert calls[1] == 0  # the held solver can reuse its released problem at the empty face


def test_an_unresolved_numerical_departure_is_refined_and_reported_once(moving):
    source = """scenario "A ranked answer on the edge of physical departure"
    horizon 1 h
yard:
    a: L = 0 L in [0, 5 L]
    flow fill: SOURCE -> this.a
        request = 0.75 L/h
    flow drain: this.a -> SINK
        request = 0.75 L/h
    owner = solver:
        inputs:
            inlet = this.fill
            outlet = this.drain
        solve_for:
            inlet.actual_rate
            outlet.actual_rate
        constraints:
            3 * inlet.actual_rate <= 1.5000000000015 L/h
            7 * outlet.actual_rate <= 3.4999999999965 L/h
"""
    model = compile_text(source, {'L': {'volume': 1}, 'h': {'time': 1}})
    machine = Run(Plan.of(model.program, replace(model.configuration, method=METHOD[moving])))
    record = machine.run()
    assert record.failure is None, record.failure
    way = machine.ways.instance_of('yard.a')
    # The stock stays on its face: the net of its legs is the residue of its steps
    # (docs/design/decisions.md, change 37).
    assert machine.level('yard.a', 1) == 0
    net = float(way.transferred('yard.fill', 1)) - float(way.transferred('yard.drain', 1))
    assert machine.books.residues.get('yard.a', 0.0) == pytest.approx(-net, rel=0, abs=1e-15)
    ((entry, detail),) = record.near_ties()
    assert (entry.t, entry.kind, entry.part) == (0, 'settle', 'yard.a')
    assert detail[:2] == ('yard.a', 'stock departure')
    net, gross, threshold, uncertainty = entry.detail('departure')
    assert gross == pytest.approx(1, abs=1e-12)
    assert threshold == 1e-12 * gross
    assert 0 < abs(net - threshold) <= uncertainty
    assert machine.recorder.record(record.end).near_ties() == record.near_ties()
