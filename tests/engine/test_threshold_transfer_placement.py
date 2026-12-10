"""A grouped stock threshold puts its stock on it, and each leg keeps the amount of its trajectory: what
the stock misses there is the residue of its contact (docs/design/decisions.md, change 37). The
reference interpreter does the same, in exact numbers."""

from dataclasses import replace
from fractions import Fraction

import pytest

from napkin.engine.timeline import Plan, Run, dumps, loads
from napkin.model.compile import compile_text
from napkin.program.canonical import value_bytes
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
    levels = {'tank': 2, 'first': 7 - sign * at / 2, 'second': 7 - sign * 3 * at / 2, 'other': 7 + sign * at}
    oracle, error = run_of(model.program, model.configuration)
    assert error is None, error
    assert oracle.conservation()['balanced']
    for name, value in levels.items():
        assert value_at(oracle, model.program, Key('yard', (name,)), at) == value, name
    assert oracle.residues() == {'yard.tank': sign * correction}
    run = Run(Plan.of(model.program, model.configuration), (Breakpoint('yard.clock.step[0]'),))
    stop = run.run()
    assert isinstance(stop, Checkpoint), stop
    way = run.ways.instance_of('yard.large')
    assert way.method == method
    # The engine, as the reference interpreter, puts the tank on it and keeps the amounts of all legs.
    assert run.level('yard.tank', float(at)) == 2
    assert run.books.residues['yard.tank'] == pytest.approx(float(sign * correction), rel=0, abs=1e-13)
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
    amounts = {'yard.ab': 1, 'yard.elsewhere': 1}
    if resting:
        amounts['yard.refill'] = 2
    assert {row[3]: row[6] for row in oracle.ledger if row[0] == 'flow' and row[2] == 1} == amounts
    assert oracle.residues() == {'yard.b': approaching - 1}
    firings = [1] if resting else [1, 1]
    assert [entry.t for entry in oracle.trace if entry.kind == 'fire'] == firings
    run = Run(Plan.of(model.program, model.configuration), (Breakpoint('yard.clock.step[0]'),))
    assert isinstance(run.run(), Checkpoint)
    way = run.ways.instance_of('yard.ab')
    assert way.method == method
    # The engine, as the reference interpreter, puts b on its threshold and leaves a on its own; both
    # legs keep the amounts of their trajectories.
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
    assert run.ways.instance_of(leg).method == method
    assert oracle.view.t == record.end == 1
    target = Fraction(threshold)
    outside = target > 1 + Fraction(1, 10**9)
    separate = Fraction('1.9999999999')
    actions = [] if outside else ['yard.watch.when[0]']
    actions += ['yard.other.when[0]']
    assert error is None and record.failure is None
    # The engine, as the reference interpreter, puts the basin on its threshold, and the leg keeps the
    # litre of its trajectory, the whole allowance of the lot: the difference is the residue of the
    # contact.
    assert next(iter(oracle.transferred.values())) == 1
    assert sum(run.occurrences.transferred[('yard.old#0.saved', 'outflow')]) == 1
    if outside:
        assert run.ways.instance_of(leg).transferred(leg, 1) == 1
    assert run.level('yard.old#0.saved', 1) == 99
    # Outside its band, the basin keeps the level of its method.
    exact = {'basin': 1 if outside else target, 'separate': separate}
    assert oracle.residues() == {
        name: amount
        for name, amount in [('yard.basin', exact['basin'] - 1), ('yard.separate', separate - 2)]
        if amount
    }
    levels = {name: float(amount) for name, amount in exact.items()}
    residues = {'basin': levels['basin'] - 1, 'separate': float(separate - 2)}
    for name, amount in exact.items():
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
    expected = (('yard.a', 3, 3), ('yard.a', 3, second))
    assert problem is None and record.failure is None
    reference_ties = [e for e in oracle.trace if e.kind == 'near-tie' and e.label == 'stock placement']
    ties = [e for e in record.entries('settle') if e.part == 'stock placement']
    if within:
        # The engine, as the reference interpreter, puts each stock on its own target. Only a stock with
        # two targets keeps its level, a tie that both report.
        if same:
            (oracle_tie,) = reference_ties
            assert tuple(oracle_tie.placements) == expected and oracle_tie.t == 1
            # The tie keeps the level of the method of a, within roundoff of 3 L.
            (tie,) = ties
            placements = tie.detail('placements')
            assert [(name, target) for name, _, target in placements] == [
                (name, float(target)) for name, _, target in expected
            ]
            assert [level for _, level, _ in placements] == pytest.approx([3, 3], rel=0, abs=2e-15)
            assert tie.t == 1 and tie.detail('near')
        else:
            assert not reference_ties and not ties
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
    exact = {'a': 3, 'b': second if within and not same else 1, 'separate': separate}
    for name, amount in exact.items():
        key = Key('yard', (name,))
        assert value_at(oracle, model.program, key, 1) == amount
        level = run.level('yard.' + name, 1)
        assert level == pytest.approx(float(amount), rel=0, abs=2e-15)
        assert record.history(key).at(1) == pytest.approx(float(amount), rel=0, abs=2e-15)
    residues = dict(record.manifest.residues)
    assert residues['yard.separate'] == pytest.approx(float(separate - 2), rel=0, abs=2e-15)
    assert oracle.residues() == {
        'yard.separate': separate - 2,
        **({'yard.b': -late} if within and not same else {}),
    }
    if within and same:
        assert run.ways.instance_of('yard.ab').transferred('yard.ab', 1) == pytest.approx(1, rel=0, abs=2e-15)
    elif within:
        # The pipe keeps the litre of its trajectory, and b misses its target by the residue of its contact.
        assert run.level('yard.b', 1) == float(second)
        assert residues['yard.b'] == pytest.approx(-float(late), rel=0, abs=2e-15)
    assert sum(row[6] for row in oracle.ledger if row[0] == 'flow' and row[3] == 'yard.ab') == 1


# Two targets of `a` that meet at 1 h, and two later stages that read `a`.
TIE = """scenario "A tie, then two later reads"
    horizon 3 h
yard:
    a: L = 4 L
    b: L = 0 L
    seen: L = 0 L
    again: L = 0 L
    flow ab: this.a -> this.b
        request = 1 L/h
    watcha = event():
        when this.a <= 3 L:
            this.watcha.start()
        after 0 h
    watchb = event():
        when this.a <= 3.0000000001 L:
            this.watchb.start()
        after 0 h
    clock = event():
        after 2 h:
            this.seen = this.a
        after 0.5 h:
            this.again = this.a
yard.clock.start()
"""


@pytest.mark.parametrize('method', ['family', 'lines', 'component', 'sparse', 'declared', 'moving_declared'])
def test_a_stock_that_kept_its_level_at_a_tie_reads_its_own_level_at_each_later_moment(method):
    """Two targets of `a` meet at 1 h, so `a` keeps the level of its method there, 3 L, which the run
    holds for that moment (`Run.opening_level`). `a` goes on at -1 L/h. A
    stage at 2 h and one at 2.5 h read `a`: 2 L and 1.5 L, the level of its method at each of those
    moments, not the level that the moment at 1 h kept."""
    model = use_method(TIE, method, 'ab')
    oracle, problem = run_of(model.program, model.configuration)
    run = Run(Plan.of(model.program, model.configuration))
    record = run.run()
    assert problem is None and record.failure is None
    (tie,) = [e for e in record.entries('settle') if e.part == 'stock placement']
    assert tie.t == pytest.approx(1, rel=0, abs=1e-9)
    for name, at, amount in (('seen', 2.25, 2), ('again', 2.75, Fraction(3, 2))):
        key = Key('yard', (name,))
        assert value_at(oracle, model.program, key, at) == amount
        assert record.history(key).at(at) == pytest.approx(float(amount), rel=0, abs=1e-9)
    assert run.level('yard.a', 3) == pytest.approx(1, rel=0, abs=1e-9)


TIE_STAGES = ('yard.watcha.step[0]', 'yard.watcha.step[1]', 'yard.watcha.step[2]', 'yard.watcha.step[3]')


@pytest.mark.parametrize('method', ['family', 'lines', 'component', 'sparse', 'declared', 'moving_declared'])
def test_a_stock_that_kept_its_level_at_a_tie_reads_each_write_of_that_moment(method):
    """Two targets of `a` meet at 1 h, so the arrival keeps the level of its method there
    (`Run.opening_level`). In that moment a stage writes 10 L to `a` and the next one reads it, then a
    stage writes 20 L and the next one reads it: each read is the write before it, as the reference
    gives, and the second write moves `a` from 10 L. A run stopped at each stage of that moment and
    resumed from its file gives the record of the straight run, bit for bit."""
    text = """scenario "A tie, then a write and a read in its moment"
    horizon 3 h
yard:
    a: L = 4 L
    b: L = 0 L
    seen: L = 0 L
    again: L = 0 L
    flow ab: this.a -> this.b
        request = 1 L/h
    watcha = event():
        when this.a <= 3 L:
            this.watcha.start()
        after 0 h:
            this.a = 10 L
        after 0 h:
            this.seen = this.a
        after 0 h:
            this.a = 20 L
        after 0 h:
            this.again = this.a
    watchb = event():
        when this.a <= 3.0000000001 L:
            this.watchb.start()
        after 0 h
"""
    model = use_method(text, method, 'ab')
    oracle, problem = run_of(model.program, model.configuration)

    def plan():
        return Plan.of(model.program, model.configuration)

    record = Run(plan()).run()
    assert problem is None and record.failure is None
    (tie,) = [e for e in record.entries('settle') if e.part == 'stock placement']
    assert tie.t == pytest.approx(1, rel=0, abs=1e-9)
    for name, amount in (('seen', 10), ('again', 20)):
        key = Key('yard', (name,))
        assert value_at(oracle, model.program, key, 2) == amount
        assert record.history(key).at(2) == amount
    # a leaves 20 L at 1 L/h from the tie on.
    assert record.history(Key('yard', ('a',))).at(3) == pytest.approx(18, rel=0, abs=1e-9)
    assert_each_stop_resumes(plan, TIE_STAGES, value_bytes(record))


def assert_each_stop_resumes(plan, stops, straight):
    """A run stopped at each of `stops`, resumed in place and from its file, gives the record
    `straight`; with an edit of the stock `a` at the stop, the two resumed runs give one record."""

    def finish(found, go):
        while isinstance(found, Checkpoint):
            found = go(found)
        return value_bytes(found)

    for stop in stops:
        for edit in (None, 7.0):
            run = Run(plan(), (Breakpoint(stop),))
            found = run.run()
            assert isinstance(found, Checkpoint) and found.stop.at == stop
            if edit is not None:
                found = run.edit('yard.a', edit)
            fresh = finish(found, lambda stopped: Run.restored(plan(), loads(dumps(stopped))).resume())
            in_place = finish(run.resume(), lambda _: run.resume())
            assert fresh == in_place
            if edit is None:
                assert fresh == straight


@pytest.mark.parametrize('method', ['family', 'lines', 'component', 'sparse', 'declared', 'moving_declared'])
def test_a_stop_in_the_opening_stages_of_a_tie_resumes_as_the_run_goes_on(method):
    """Two targets of `a` meet where a stage of `clock` comes due, at 1 h, so a stop there is in the
    opening stages of the moment and keeps the level of the tie. The stage reads `a`, the next one
    writes 10 L and the last one reads it. A run stopped at each stage of that moment, resumed in
    place and from its file, gives the record of the straight run; with an edit of `a` at the stop,
    the two resumed runs give one record."""
    text = """scenario "A tie at a stage"
    horizon 3 h
yard:
    a: L = 4 L
    b: L = 0 L
    seen: L = 0 L
    again: L = 0 L
    flow ab: this.a -> this.b
        request = 1 L/h
    watcha = event():
        when this.a <= 3 L:
            this.watcha.start()
        after 0 h
    watchb = event():
        when this.a <= 3.0000000001 L:
            this.watchb.start()
        after 0 h
    clock = event():
        after 1 h:
            this.seen = this.a
        after 0 h:
            this.a = 10 L
        after 0 h:
            this.again = this.a
yard.clock.start()
"""
    model = use_method(text, method, 'ab')

    def plan():
        return Plan.of(model.program, model.configuration)

    run = Run(plan())
    record = run.run()
    assert record.failure is None
    (tie,) = [e for e in record.entries('settle') if e.part == 'stock placement']
    assert tie.t == 1
    stopped = Run(plan(), (Breakpoint('yard.clock.step[0]'),))
    stopped.run()
    assert stopped.arriving and stopped.opening_level('yard.a', 1) is not None
    assert record.history(Key('yard', ('again',))).at(2) == 10
    stops = ('yard.clock.step[0]', 'yard.clock.step[1]', 'yard.clock.step[2]', 'yard.watcha.step[0]')
    assert_each_stop_resumes(plan, stops, value_bytes(record))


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
    # The engine, as the reference interpreter, puts the basin on its threshold when the contact groups,
    # and the other endpoint keeps its level: no leg moves (docs/design/decisions.md, change 37).
    sign = -1 if upper else 1
    exact = {'basin': 1 + sign * offset if within else 1, 'other': initial, 'separate': separate}
    for name, level in exact.items():
        assert run.level('yard.' + name, 1) == pytest.approx(float(level), rel=0, abs=2e-15), name
    assert isinstance(stop, Checkpoint)
    record = run.resume()
    assert error is None and record.failure is None
    assert record.end == oracle.view.t == 1
    for name, expected in exact.items():
        key = Key('yard', (name,))
        assert value_at(oracle, model.program, key, 1) == expected
        assert record.history(key).at(1) == pytest.approx(float(expected), rel=0, abs=2e-15)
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
    for name, balance in [('b', pool), ('receipt', gap), ('a', 0)]:
        assert value_at(oracle, model.program, Key('yard', (name,)), at) == balance
    assert oracle.residues() == {'yard.a': -gap}
    # The move takes one float from b, which rounds to its level, and gives it to the receipt. The stage
    # joins the contact of a with its floor, which puts a on it: the room of 1e-10 L that its method
    # leaves there is the residue of the contact (docs/design/decisions.md, change 37), in the engine as
    # in the reference interpreter.
    assert run.level('yard.b', float(at)) == float(pool)
    assert run.level('yard.receipt', float(at)) == float(gap)
    assert run.level('yard.a', float(at)) == 0
    assert run.books.residues['yard.a'] == pytest.approx(-float(gap), rel=0, abs=2e-15)
    record = run.resume()
    assert record.failure is None and record.end == 1.25
    assert run.level('yard.a', record.end) == 0
