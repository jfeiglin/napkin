"""A grouped stock target puts its stock on it, and no leg carries more than its capacity gives: the
level of the method misses the target by the residue of the contact (docs/design/decisions.md,
change 37)."""

from fractions import Fraction

import pytest

from napkin.engine.timeline import Plan, Run
from napkin.program.checkpoint import Breakpoint, Checkpoint
from napkin.program.record import Key
from tests.engine.test_threshold_transfer_placement import use_method
from tests.reference.from_program import run_of, value_at


@pytest.mark.parametrize(
    ('setting', 'method'),
    [
        (setting, method)
        for setting in ('pipe', 'inflow', 'outflow')
        for method in ('lines', 'sparse', 'declared', 'moving_declared')
    ]
    + [('pipe', 'component')],
)
@pytest.mark.parametrize(
    'gap', [Fraction('0.0000000001'), Fraction('0.000000005')], ids=['within', 'outside']
)
def test_a_grouped_target_puts_its_stock_on_it_whatever_the_pipe_or_endpoint_capacity(setting, method, gap):
    rising = setting != 'outflow'
    ends = (
        ('this.first -> this.tank', 'this.second -> this.tank')
        if rising
        else (
            'this.tank -> this.first',
            'this.tank -> this.second',
        )
    )
    stock_setting = '' if setting == 'pipe' else f'\n        {setting}.capacity = 1 L/h'
    small_cap = '\n        capacity = 0.25 L/h' if setting == 'pipe' else ''
    large_cap = '\n        capacity = 0.75 L/h' if setting == 'pipe' else ''
    comparison, sign = ('>=', 1) if rising else ('<=', -1)
    target = 1 + sign * gap
    text = f"""scenario "Preserve the accepted capacity at a grouped threshold"
    horizon 1 h
yard:
    tank: L = {0 if rising else 2} L{stock_setting}
    first: L = 10 L
    second: L = 10 L
    flow small: {ends[0]}
        request = 0.25 L/h{small_cap}
    flow large: {ends[1]}
        request = 0.75 L/h{large_cap}
    watch = event():
        when this.tank {comparison} {float(target)} L:
            this.watch.start()
        after 0 h
    clock = event():
        after 1 h
yard.clock.start()
"""
    model = use_method(text, method, 'large')
    oracle, error = run_of(model.program, model.configuration)
    run = Run(Plan.of(model.program, model.configuration), (Breakpoint('yard.clock.step[0]'),))
    stop = run.run()
    totals = {'yard.small': Fraction(1, 4), 'yard.large': Fraction(3, 4)}
    accepted = {name: run.ways.instance_of(name).transferred(name, 1) for name in totals}
    for name, target_amount in totals.items():
        assert float(accepted[name]) == pytest.approx(float(target_amount), rel=0, abs=5e-16)
    # The legs carry their accepted amounts, and no correction. A threshold inside the band of the tank
    # puts the tank on it, whatever the capacities: the gap is the residue of the contact.
    outside = gap > Fraction('0.000000001')
    levels = {
        'tank': (0 if rising else 2) + sign * float(sum(accepted.values())) if outside else float(target),
        'first': 10 - sign * float(accepted['yard.small']),
        'second': 10 - sign * float(accepted['yard.large']),
    }
    for name, level in levels.items():
        assert run.level('yard.' + name, 1) == pytest.approx(level, rel=0, abs=1e-14), name
    assert isinstance(stop, Checkpoint)
    record = run.resume()
    assert record.failure is None and error is None
    assert record.end == oracle.view.t == 1
    assert [entry.t for entry in record.entries('fire')] == ([] if outside else [1])
    assert [entry.t for entry in oracle.trace if entry.kind == 'fire'] == ([] if outside else [1])
    # The exact interpreter puts the tank on its target too, and the legs carry their accepted amounts.
    exact = {'tank': 1 if outside else target, 'first': 10 - sign / 4, 'second': 10 - 3 * sign / 4}
    for name, expected in exact.items():
        key = Key('yard', (name,))
        assert value_at(oracle, model.program, key, 1) == expected
        assert record.history(key).at(1) == pytest.approx(levels[name], rel=0, abs=1e-14), name
    assert {row[3]: row[6] for row in oracle.ledger if row[0] == 'flow' and row[2] == 1} == totals
    assert oracle.residues() == ({} if outside else {'yard.tank': target - 1})
    residue = dict(record.manifest.residues).get('yard.tank', 0.0)
    assert residue == pytest.approx(0 if outside else float(target) - 1, rel=0, abs=1e-14)


@pytest.mark.parametrize('method', ['family', 'lines', 'component', 'sparse', 'declared', 'moving_declared'])
@pytest.mark.parametrize(
    'target', [Fraction('1.0000000001'), Fraction('1.000000005')], ids=['within', 'outside']
)
def test_simultaneous_capped_targets_are_placed_only_within_their_own_band(method, target):
    text = f"""scenario "Two independent hard caps and one cutoff"
    horizon 1 h
yard:
    z: L = 0 L
    a: L = 0 L
    flow z_pipe: SOURCE -> this.z
        request = 1 L/h
        capacity = 1 L/h
    flow a_pipe: SOURCE -> this.a
        request = 1 L/h
        capacity = 1 L/h
    watch_z = event():
        when this.z >= {float(target)} L:
            this.watch_z.start()
        after 0 h
    watch_a = event():
        when this.a >= {float(target)} L:
            this.watch_a.start()
        after 0 h
    clock = event():
        after 1 h
yard.clock.start()
"""
    model = use_method(text, method, 'z_pipe')
    oracle, error = run_of(model.program, model.configuration)
    run = Run(Plan.of(model.program, model.configuration))
    record = run.run()
    assert record.end == oracle.view.t == 1
    assert record.failure is None and error is None
    names = ('yard.a', 'yard.z')
    within = target - 1 <= Fraction(1, 10**9)
    residues = dict(record.manifest.residues)
    for stock in names:
        # Each pipe moves 1 L by 1 h. Inside its band, each stock takes its own target, whatever its
        # cap: the difference is the residue of its contact. Outside it, the stock keeps its level.
        assert run.level(stock, 1) == pytest.approx(float(target) if within else 1, rel=0, abs=2e-15)
        assert residues.get(stock, 0.0) == pytest.approx(float(target) - 1 if within else 0, abs=2e-15)
    if within:
        assert [e.part for e in record.entries('fire')] == ['yard.watch_z.when[0]', 'yard.watch_a.when[0]']
        assert [e.label for e in oracle.trace if e.kind == 'fire'] == [
            'yard.watch_z.when[0]',
            'yard.watch_a.when[0]',
        ]
        # Neither the engine nor the exact interpreter has a tie to report: each stock is on its target.
        assert not [e for e in record.entries('settle') if e.part == 'stock placement']
        assert not [e for e in oracle.trace if e.kind == 'near-tie']
        assert oracle.residues() == {name: target - 1 for name in names}
        for name in names:
            assert value_at(oracle, model.program, Key('yard', (name.split('.')[1],)), 1) == target
    else:
        assert not record.entries('fire') and not [e for e in oracle.trace if e.kind == 'fire']
        assert not [e for e in record.entries('settle') if e.part == 'stock placement']
