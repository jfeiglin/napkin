"""A located contact puts its stock on its bound, and each leg keeps the amount of its trajectory
(docs/design/decisions.md, change 37)."""

from dataclasses import replace
from fractions import Fraction

import pytest

from napkin.engine.timeline import Plan, Run
from napkin.engine.timeline.component import ComponentWay
from napkin.engine.timeline.declared import DeclaredWay, MovingDeclared
from napkin.engine.timeline.family import Family
from napkin.engine.timeline.lines import Lines
from napkin.engine.timeline.sparse import Sparse
from napkin.model.compile import compile_text

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}
# The method that each test runs on (`Configuration.method`).
METHOD = {
    Family: 'family',
    Lines: 'lines',
    ComponentWay: 'component',
    Sparse: 'sparse',
    DeclaredWay: 'declared',
    MovingDeclared: 'moving_declared',
}


def touching(method, direction, horizon=0.5):
    single = method is Family
    if direction == 'outflow':
        stock, other = '1 L in [0 L,]', '0 L'
        pipe = 'this.stock -> this.'
        ends = [pipe + 'one', pipe + 'two']
    else:
        stock, other = '0 L in [,1 L]', '1 L'
        ends = ['this.one -> this.stock', 'this.two -> this.stock']
    text = f"""scenario "Contact sharing"
    horizon {horizon} h
plant:
    stock: L = {stock}
    one: L = {other}
    two: L = {other}
    flow first: {ends[0]}
        request = {3 if single else 1} L/h
"""
    if not single:
        text += f'    flow second: {ends[1]}\n        request = 2 L/h\n'
    if method in (DeclaredWay, MovingDeclared):
        text += """provider:
    share = solver:
        inputs:
            pipe = plant.first
        solve_for:
            pipe.actual_rate
"""
    model = compile_text(text, UNITS)
    machine = Run(Plan.of(model.program, replace(model.configuration, method=METHOD[method])))
    result = machine.run()
    assert result.failure is None, result.failure
    assert type(machine.ways.instance_of('plant.first')) is method
    return machine


@pytest.mark.parametrize('method', [Family, Lines, ComponentWay, Sparse, DeclaredWay, MovingDeclared])
@pytest.mark.parametrize('direction', ['outflow', 'inflow'])
def test_contact_preserves_the_unequal_incoming_shares_and_both_ends(method, direction):
    machine = touching(method, direction)
    end = 0.5
    parts = [Fraction(1)] if method is Family else [Fraction(1, 3), Fraction(2, 3)]
    assert machine.level('plant.stock', end) == (direction == 'inflow')
    residue = machine.books.residues.get('plant.stock', 0.0)
    assert abs(residue) <= machine.books.band('plant.stock', float(direction == 'inflow'), 0.0)
    for name, store, amount in zip(('first', 'second'), ('one', 'two'), parts):
        way = machine.ways.instance_of('plant.' + name)
        posted = way.transferred('plant.' + name, end)
        assert float(posted) == pytest.approx(float(amount), rel=0, abs=2e-15)
        level = float(posted) if direction == 'outflow' else 1 - float(posted)
        assert machine.level('plant.' + store, end) == pytest.approx(level, rel=0, abs=2e-15)
