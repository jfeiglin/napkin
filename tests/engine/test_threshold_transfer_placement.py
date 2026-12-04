"""A grouped stock threshold puts its stock on it, and each leg keeps the amount of its trajectory: what
the stock misses there is the residue of its contact (docs/design/decisions.md, change 37). The
reference interpreter still places that difference on the approaching legs."""

from dataclasses import replace
from fractions import Fraction

import pytest

from napkin.engine.timeline import Plan, Run
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint, Checkpoint
from napkin.program.record import Key
from tests.reference.from_program import run_of, value_at

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}


def use_method(text, name, solved_flow):
    """The compiled model of `text` whose run uses the method `name` (`Configuration.method`). For a
    declared method, a solver of its own solves for the rate of the flow `yard.<solved_flow>`."""
    if name in ('declared', 'moving_declared'):
        text += f"""owner:
    share = solver:
        inputs:
            pipe = yard.{solved_flow}
        solve_for:
            pipe.actual_rate
"""
    model = compile_text(text, UNITS)
    return replace(model, configuration=replace(model.configuration, method=name))


@pytest.mark.parametrize('method', ['component', 'sparse', 'moving_declared'])
@pytest.mark.parametrize('rising', [True, False], ids=['rising', 'falling'])
@pytest.mark.parametrize('gap', [-1, 1], ids=['early', 'late'])
def test_a_grouped_threshold_puts_its_stock_on_it_and_leaves_the_amounts_of_its_legs(method, rising, gap):
    at = Fraction(1) + Fraction(gap, 10_000_000_000)
    time = '0.9999999999' if gap < 0 else '1.0000000001'
    direction = 'first -> this.tank', 'second -> this.tank', 'tank -> this.other'
    if not rising:
        direction = 'tank -> this.first', 'tank -> this.second', 'other -> this.tank'
    comparison = '<' if rising else '>'
    text = f"""scenario "Threshold placement"
    horizon 1.25 h
yard:
    tank: L = {1 if rising else 3} L
    first: L = 7 L
    second: L = 7 L
    other: L = 7 L
    flow small: this.{direction[0]}
        request = 0.5 L/h
    flow large: this.{direction[1]}
        request = 1.5 L/h
    flow opposed: this.{direction[2]}
        request = formula(1 L/h if this.tank {comparison} 2 L else 0.5 L/h)
    clock = event():
        after {time} h
yard.clock.start()
"""
    model = use_method(text, method, 'large')
    sign = 1 if rising else -1
    correction = 1 - at
    small = at / 2 + correction / 4
    large = 3 * at / 2 + 3 * correction / 4
    expected = {'tank': 2, 'first': 7 - sign * small, 'second': 7 - sign * large, 'other': 7 + sign * at}
    oracle, error = run_of(model.program, model.configuration)
    assert error is None, error
    assert oracle.conservation()['balanced']
    for name, value in expected.items():
        assert value_at(oracle, model.program, Key('yard', (name,)), at) == value, name
    run = Run(Plan.of(model.program, model.configuration), (Breakpoint('yard.clock.step[0]'),))
    stop = run.run()
    assert isinstance(stop, Checkpoint), stop
    way = run.ways.instance_of('yard.large')
    assert (
        type(way).__name__
        == {
            'lines': 'Lines',
            'component': 'ComponentWay',
            'sparse': 'Sparse',
            'declared': 'DeclaredWay',
            'moving_declared': 'MovingDeclared',
        }[method]
    )
    # The reference interpreter places the difference on the legs that approach the threshold
    # (`expected`); the engine puts the tank on it and keeps the amounts of all legs.
    assert run.level('yard.tank', float(at)) == 2
    assert run.books.residues['yard.tank'] == pytest.approx(float(sign * correction), rel=0, abs=1e-13)
    levels = {'first': 7 - sign * at / 2, 'second': 7 - sign * 3 * at / 2, 'other': 7 + sign * at}
    for name, value in levels.items():
        assert run.level('yard.' + name, float(at)) == pytest.approx(float(value), rel=0, abs=1e-13), name
    for name, value in [('small', at / 2), ('large', 3 * at / 2), ('opposed', at)]:
        assert float(way.transferred('yard.' + name, float(at))) == pytest.approx(
            float(value), rel=0, abs=1e-13
        ), name


@pytest.mark.parametrize('method', ['lines', 'component', 'sparse', 'declared', 'moving_declared'])
@pytest.mark.parametrize('resting', [False, True], ids=['located-threshold', 'resting-bound'])
def test_a_contact_leaves_a_second_stock_exactly_on_its_threshold(method, resting):
    declarations = (
        """a: L = 0 L in [0 L,]
    flow refill: SOURCE -> this.a
        request = 2 L/h"""
        if resting
        else """a: L = 4 L
    watcha = event():
        when this.a <= 2 L:
            this.watcha.start()
        after 0 h"""
    )
    text = f"""scenario "Intersecting placed thresholds"
    horizon 1.1 h
yard:
    {declarations}
    b: L = 0 L
    flow ab: this.a -> this.b
        request = 1 L/h
    flow elsewhere: this.a -> SINK
        request = 1 L/h
    watchb = event():
        when this.b >= 0.9999999999 L:
            this.watchb.start()
        after 0 h
    clock = event():
        after 1 h
yard.clock.start()
"""
    model = use_method(text, method, 'ab')
    oracle, error = run_of(model.program, model.configuration)
    assert error is None, error
    assert oracle.conservation()['balanced']
    approaching = Fraction('0.9999999999')
    for name, value in [('a', 0 if resting else 2), ('b', approaching)]:
        assert value_at(oracle, model.program, Key('yard', (name,)), Fraction(1)) == value
    amounts = {'yard.ab': approaching, 'yard.elsewhere': 2 - approaching}
    if resting:
        amounts['yard.refill'] = 2
    assert {row[3]: row[6] for row in oracle.ledger if row[0] == 'flow' and row[2] == 1} == amounts
    firings = [1] if resting else [1, 1]
    assert [entry.t for entry in oracle.trace if entry.kind == 'fire'] == firings
    run = Run(Plan.of(model.program, model.configuration), (Breakpoint('yard.clock.step[0]'),))
    assert isinstance(run.run(), Checkpoint)
    way = run.ways.instance_of('yard.ab')
    assert (
        type(way).__name__
        == {
            'lines': 'Lines',
            'component': 'ComponentWay',
            'sparse': 'Sparse',
            'declared': 'DeclaredWay',
            'moving_declared': 'MovingDeclared',
        }[method]
    )
    # The reference interpreter places the difference on the legs (`amounts`). The engine puts b on
    # its threshold and leaves a on its own; both legs keep the amounts of their trajectories.
    assert run.level('yard.a', 1) == (0 if resting else 2)
    assert run.level('yard.b', 1) == float(approaching)
    assert run.books.residues['yard.b'] == pytest.approx(float(approaching - 1), abs=1e-14, rel=0)
    assert float(way.transferred('yard.ab', 1)) == pytest.approx(1, abs=1e-14, rel=0)
    assert float(way.transferred('yard.elsewhere', 1)) == pytest.approx(1, abs=1e-14, rel=0)
    record = run.resume()
    assert record.failure is None, record.failure
    assert [entry.t for entry in record.entries('fire')] == firings


@pytest.mark.parametrize('method', ['family', 'lines', 'component', 'sparse', 'declared', 'moving_declared'])
@pytest.mark.parametrize('threshold', ['0.9999999999', '1', '1.0000000001', '1.000000005'])
def test_a_threshold_fed_by_a_frozen_donor_leaves_the_amount_of_its_leg(method, threshold):
    text = f"""scenario "A grouped threshold draws from a finished lot"
    horizon 1 h
yard:
    basin: L = 0 L
    separate: L = 0 L
    flow fill: SOURCE -> this.separate
        request = 2 L/h
    old = event():
        saved: L = 100 L scale 10000000000 L
        after 0 h
    use = event():
        lot = this.old.occurrences.at(t)
        flow draw: lot.saved -> this.basin
            request = 1 L/h
        after 2 h
    launch = event():
        after 0 h:
            this.use.start()
    watch = event():
        when this.basin >= {threshold} L:
            this.watch.start()
        after 0 h
    other = event():
        when this.separate >= 1.9999999999 L:
            this.other.start()
        after 0 h
yard.old.start()
yard.launch.start()
"""
    if method in ('declared', 'moving_declared'):
        text = text.replace(
            '    old = event():',
            '    flow idle: SOURCE -> this.basin\n        request = 0 L/h\n    old = event():',
        )
    model = use_method(text, method, 'idle')
    oracle, error = run_of(model.program, model.configuration)
    run = Run(Plan.of(model.program, model.configuration))
    record = run.run()
    leg = 'yard.use#0.draw'
    assert (
        type(run.ways.instance_of(leg)).__name__
        == {
            'family': 'Family',
            'lines': 'Lines',
            'component': 'ComponentWay',
            'sparse': 'Sparse',
            'declared': 'DeclaredWay',
            'moving_declared': 'MovingDeclared',
        }[method]
    )
    assert oracle.view.t == record.end == 1
    target = Fraction(threshold)
    outside = target > 1 + Fraction(1, 10**9)
    retained = min(target, 1)
    separate = Fraction('1.9999999999')
    actions = [] if outside else ['yard.watch.when[0]']
    actions += ['yard.other.when[0]']
    assert error is None and record.failure is None
    # The reference interpreter places the difference on the leg, within the allowance of the frozen
    # lot (`retained`). The engine puts the basin on its threshold, and the leg keeps the litre of its
    # trajectory, the whole allowance of the lot: the difference is the residue of the contact.
    assert next(iter(oracle.transferred.values())) == retained
    assert sum(run.occurrences.transferred[('yard.old#0.saved', 'outflow')]) == 1
    if outside:
        assert run.ways.instance_of(leg).transferred(leg, 1) == 1
    assert run.level('yard.old#0.saved', 1) == 99
    # Outside its band, the basin keeps the level of its method.
    levels = {'basin': 1 if outside else float(target), 'separate': float(separate)}
    residues = {'basin': levels['basin'] - 1, 'separate': float(separate - 2)}
    for name, amount in [('basin', retained), ('separate', separate)]:
        key = Key('yard', (name,))
        assert value_at(oracle, model.program, key, 1) == amount
        assert run.level('yard.' + name, 1) == pytest.approx(levels[name], rel=0, abs=2e-15)
        assert record.history(key).at(1) == pytest.approx(levels[name], rel=0, abs=2e-15)
        residue = dict(record.manifest.residues).get('yard.' + name, 0.0)
        assert residue == pytest.approx(residues[name], rel=0, abs=2e-15)
    assert [e.part for e in record.entries('fire') if e.t == 1] == actions
    assert [e.label for e in oracle.trace if e.kind == 'fire' and e.t == 1] == actions
    if outside:
        # With time to continue, the outgoing physical leg really exhausts the frozen allowance.
        config = replace(model.configuration, request=replace(model.configuration.request, horizon=1.1))
        continued, problem = run_of(model.program, config)
        longer = Run(Plan.of(model.program, config)).run()
        assert longer.failure is not None and problem is not None
        assert longer.end == pytest.approx(float(continued.view.t), abs=2e-15, rel=0)
        assert continued.view.t == 1
        assert (
            longer.failure.detail('violations')
            == problem.violations
            == (('yard.old#0.saved', 'outflow', leg),)
        )


@pytest.mark.parametrize('method', ['family', 'lines', 'component', 'sparse', 'declared', 'moving_declared'])
@pytest.mark.parametrize('within', [True, False], ids=['within-band', 'outside-band'])
@pytest.mark.parametrize('same', [False, True], ids=['two-ends', 'same-end'])
def test_two_targets_of_one_stock_keep_its_level_and_targets_of_two_stocks_hold(method, within, same):
    late = Fraction(1, 10**10) if within else Fraction(5, 10**9)
    second = 3 + late if same else 1 - late
    comparison = f'this.a <= {float(second)}' if same else f'this.b >= {float(second)}'
    text = f"""scenario "Contacts on a closed pipe"
    horizon 1 h
yard:
    a: L = 4 L
    b: L = 0 L
    separate: L = 0 L
    flow ab: this.a -> this.b
        request = 1 L/h
    flow independent: SOURCE -> this.separate
        request = 2 L/h
    watcha = event():
        when this.a <= 3 L:
            this.watcha.start()
        after 0 h
    watchb = event():
        when {comparison} L:
            this.watchb.start()
        after 0 h
    watchother = event():
        when this.separate >= 1.9999999999 L:
            this.watchother.start()
        after 0 h
    clock = event():
        after 1 h
yard.clock.start()
"""
    model = use_method(text, method, 'ab')
    oracle, problem = run_of(model.program, model.configuration)
    run = Run(Plan.of(model.program, model.configuration))
    record = run.run()
    assert record.end == oracle.view.t == 1
    expected = tuple(sorted((('yard.a', 3, 3), ('yard.a' if same else 'yard.b', 3 if same else 1, second))))
    assert problem is None and record.failure is None
    reference_ties = [e for e in oracle.trace if e.kind == 'near-tie' and e.label == 'stock placement']
    ties = [e for e in record.entries('settle') if e.part == 'stock placement']
    if within:
        # The reference interpreter cannot place the two ends of the pipe apart; the engine puts each
        # stock on its own target. Only a stock with two targets keeps its level, a tie that both report.
        (oracle_tie,) = reference_ties
        assert tuple(oracle_tie.placements) == expected and oracle_tie.t == 1
        if same:
            # The tie keeps the level of the method of a, within roundoff of 3 L.
            (tie,) = ties
            placements = tie.detail('placements')
            assert [(name, target) for name, _, target in placements] == [
                (name, float(target)) for name, _, target in expected
            ]
            assert [level for _, level, _ in placements] == pytest.approx([3, 3], rel=0, abs=2e-15)
            assert tie.t == 1 and tie.detail('near')
        else:
            assert not ties
    else:
        assert not reference_ties and not ties
        firings = [
            (1 - late, 'yard.watchb.when[0]'),
            (1, 'yard.watcha.when[0]'),
            (1, 'yard.watchother.when[0]'),
        ]
        assert [(e.t, e.label) for e in oracle.trace if e.kind == 'fire'] == firings
        events = record.entries('fire')
        assert [e.part for e in events] == [label for _, label in firings]
        assert [e.t for e in events] == pytest.approx([float(t) for t, _ in firings], abs=1e-14, rel=0)
    # A stock that a contact puts on its target is exactly there; any other keeps the level of its
    # method, within roundoff.
    separate = Fraction('1.9999999999')
    levels = {'a': 3, 'b': float(second) if within and not same else 1, 'separate': float(separate)}
    for name, amount in [('a', 3), ('b', 1), ('separate', separate)]:
        key = Key('yard', (name,))
        assert value_at(oracle, model.program, key, 1) == amount
        level = run.level('yard.' + name, 1)
        assert level == pytest.approx(levels[name], rel=0, abs=2e-15)
        assert record.history(key).at(1) == pytest.approx(levels[name], rel=0, abs=2e-15)
    residues = dict(record.manifest.residues)
    assert residues['yard.separate'] == pytest.approx(float(separate - 2), rel=0, abs=2e-15)
    if within and same:
        assert run.ways.instance_of('yard.ab').transferred('yard.ab', 1) == pytest.approx(1, rel=0, abs=2e-15)
    elif within:
        # The pipe keeps the litre of its trajectory, and b misses its target by the residue of its contact.
        assert run.level('yard.b', 1) == float(second)
        assert residues['yard.b'] == pytest.approx(-float(late), rel=0, abs=2e-15)
    assert sum(row[6] for row in oracle.ledger if row[0] == 'flow' and row[3] == 'yard.ab') == 1


@pytest.mark.parametrize('method', ['lines', 'component', 'sparse', 'declared', 'moving_declared'])
@pytest.mark.parametrize('limit', ['zero-floor', 'positive-floor', 'capacity'])
@pytest.mark.parametrize('within', [True, False], ids=['within-band', 'outside-band'])
def test_a_grouped_contact_leaves_the_other_endpoint_of_its_pipe(method, limit, within):
    upper = limit == 'capacity'
    floor = Fraction(1, 2) if limit == 'positive-floor' else 0
    room = Fraction(1, 10**10 if within else 10**9)
    offset = 5 * room
    initial = 1 - room if upper else floor + room
    stock = f'{float(initial)} L in ' + ('[, 1 L]' if upper else f'[{float(floor)} L,]')
    through = 'this.basin -> this.other' if upper else 'this.other -> this.basin'
    keep = 'this.other -> SINK' if upper else 'SOURCE -> this.other'
    threshold = f'this.basin <= {float(1 - offset)} L' if upper else f'this.basin >= {float(1 + offset)} L'
    text = f"""scenario "Room at the opposite endpoint"
    horizon 1 h
yard:
    other: L = {stock}
    basin: L = {2 if upper else 0} L
    separate: L = 0 L
    flow through: {through}
        request = 1 L/h
    flow steady: {keep}
        request = 1 L/h
        capacity = 1 L/h
    flow additional: SOURCE -> this.separate
        request = 2 L/h
    watch = event():
        when {threshold}:
            this.watch.start()
        after 0 h
    separate_watch = event():
        when this.separate >= 1.9999999999 L:
            this.separate_watch.start()
        after 0 h
    clock = event():
        after 1 h
yard.clock.start()
"""
    model = use_method(text, method, 'through')
    oracle, error = run_of(model.program, model.configuration)
    run = Run(Plan.of(model.program, model.configuration), (Breakpoint('yard.clock.step[0]'),))
    stop = run.run()
    separate = Fraction('1.9999999999')
    through, steady, additional = (
        run.ways.instance_of(name).transferred(name, 1)
        for name in ('yard.through', 'yard.steady', 'yard.additional')
    )
    for actual, expected in [(through, 1), (steady, 1), (additional, 2)]:
        assert float(actual) == pytest.approx(float(expected), rel=0, abs=2e-15)
    # The reference interpreter cannot place the basin past the room of the other endpoint, and keeps
    # it on its trajectory. The engine puts the basin on its threshold when the contact groups, and the
    # other endpoint keeps its level: no leg moves (docs/design/decisions.md, change 37).
    sign = -1 if upper else 1
    levels = {
        'basin': float(1 + sign * offset) if within else 1,
        'other': float(initial),
        'separate': float(separate),
    }
    for name, level in levels.items():
        assert run.level('yard.' + name, 1) == pytest.approx(level, rel=0, abs=2e-15), name
    assert isinstance(stop, Checkpoint)
    record = run.resume()
    assert error is None and record.failure is None
    assert record.end == oracle.view.t == 1
    for name, expected in [('basin', 1), ('other', initial), ('separate', separate)]:
        key = Key('yard', (name,))
        assert value_at(oracle, model.program, key, 1) == expected
        assert record.history(key).at(1) == pytest.approx(levels[name], rel=0, abs=2e-15)
    actions = (['yard.watch.when[0]'] if within else []) + ['yard.separate_watch.when[0]']
    assert [e.part for e in record.entries('fire') if e.t == 1] == actions
    assert [e.label for e in oracle.trace if e.kind == 'fire' and e.t == 1] == actions


@pytest.mark.parametrize('method', ['lines', 'component', 'sparse', 'declared', 'moving_declared'])
def test_a_resting_neighbor_keeps_room_smaller_than_a_float_at_its_ceiling(method):
    text = """scenario "A pass-through stock with a carried remainder"
    horizon 1.25 h
yard:
    a: L = 1 L in [0, 1 L]
    b: L = 4000000 L in [0, 4000000 L]
    receipt: L = 0 L
    flow ab: this.a -> this.b
        request = 1 L/h
        capacity = 1 L/h
    flow drain: this.b -> SINK
        request = 1 L/h
        capacity = 1 L/h
    collect = event():
        after 0 h:
            move 0.0000000001 L from this.b to this.receipt
        after 0.9999999999 h
yard.collect.start()
"""
    model = use_method(text, method, 'ab')
    at, gap = Fraction('0.9999999999'), Fraction('0.0000000001')
    pool = 4_000_000 - gap
    assert float(pool) == 4_000_000
    oracle, error = run_of(model.program, model.configuration)
    assert error is None and oracle.conservation()['balanced']
    run = Run(Plan.of(model.program, model.configuration), (Breakpoint('yard.collect.step[1]'),))
    stopped = run.run()
    assert isinstance(stopped, Checkpoint) and stopped.stop.t == float(at)
    for name, balance in [('b', pool), ('receipt', gap), ('a', gap)]:
        assert value_at(oracle, model.program, Key('yard', (name,)), at) == balance
    # The move takes one float from b, which rounds to its level, and gives it to the receipt. The stage
    # joins the contact of a with its floor, which puts a on it: the room of 1e-10 L that its method
    # leaves there is the residue of the contact (docs/design/decisions.md, change 37).
    assert run.level('yard.b', float(at)) == float(pool)
    assert run.level('yard.receipt', float(at)) == float(gap)
    assert run.level('yard.a', float(at)) == 0
    assert run.books.residues['yard.a'] == pytest.approx(-float(gap), rel=0, abs=2e-15)
    record = run.resume()
    assert record.failure is None and record.end == 1.25
    assert run.level('yard.a', record.end) == 0
