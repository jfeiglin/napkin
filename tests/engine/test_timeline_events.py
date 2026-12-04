"""The event cases of the old timeline tests (`tests/engine/test_timeline.py`, whose other cases wait
for their own port): a crossing that its own stage writes back, the order of the instances of a
template at one time, and writes and moves that miss a bound by roundoff. A start value, of the run
or of an occurrence, is a write with no traffic, and a store of an occurrence finishes empty within the
roundoff of the amounts that went through it (docs/design/decisions.md, change 37).

The expected values are worked by hand from the rules of rounds (D5) and of moves (spec, "Expressions
and instantaneous transfers").
"""

from __future__ import annotations

import math

import pytest

from napkin.engine import read, run
from napkin.engine.failures import SimulationError
from napkin.engine.timeline import Plan, Run
from napkin.program.build import (
    SINK,
    SOURCE,
    Builder,
    add,
    after,
    assign,
    event,
    flow,
    formula,
    input_,
    local,
    move,
    named,
    param,
    q,
    reset_when,
    start,
    subtract,
    t,
    this,
    value,
    when,
)
from napkin.program.config import Configuration, InputValue, Quantity, Request

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}


def test_a_crossing_that_its_stage_writes_back_fires_again_at_each_visit():
    """The level rises at 1 L/h, and `drain` takes 2 L each time it reaches 2 L, while a mode says
    that it may: at 2, 4, ... 20 h. In the round after a firing, the drain's stage sets the mode high
    and empties the level, and `reset` sets the mode low again: the condition of `drain` is then
    false (the level is 0), so it does not fire a second time at that time."""
    b = Builder(UNITS)
    states = b.enum('enum[LOW, HIGH]', 'LOW', 'HIGH')
    b.entity(
        'tank',
        value('level', 'L', 0, lower=0, upper=10),
        value('total', 'L', 0),
        value('mode', states, states.LOW),
        flow('fill', SOURCE, this.level, request=q(1, 'L/h')),
        event(
            'drain',
            when((this.mode == states.LOW) & (this.level >= q(2, 'L')), start(this.drain)),
            after(
                q(0, 'h'),
                assign(this.mode, states.HIGH),
                add(this.level, q(-2, 'L')),
                add(this.total, q(2, 'L')),
            ),
        ),
        event(
            'reset',
            when(this.mode == states.HIGH, start(this.reset)),
            after(q(0, 'h'), assign(this.mode, states.LOW)),
        ),
    )
    program = b.finish()
    record = run(program, Configuration(Request(20)))
    assert record.failure is None, record.failure
    drains = [entry.t for entry in record.entries('fire', 'tank.drain.when[0]')]
    assert drains == pytest.approx([2.0 * k for k in range(1, 11)], abs=1e-9)
    total, level = read(record, program, ['tank.total', 'tank.level'], [20.0])
    assert total.values == (20.0,) and level.values == pytest.approx((0.0,), abs=1e-12)


def test_the_occurrences_of_the_instances_of_a_template_go_in_the_order_of_the_instances():
    """Two instances of a template start their event at the same time by their clocks, and each
    stage reads what the one before it committed. `zulu` is the first instance and `alpha` the first
    by name: with `zulu` first the pot is 0 * 2 + 1 = 1 and then 1 * 3 + 1 = 4; with `alpha` first it
    would be 1 and then 1 * 2 + 1 = 3."""
    b = Builder(UNITS)
    pot = b.entity('pot', value('level', '', 0))
    hand = b.template(
        'Hand',
        input_('factor', '', 2),
        event(
            'take',
            when(t >= q(1, 'h'), start(this.take), reset=reset_when(False)),
            after(q(0, 'h'), assign(pot.level, pot.level * this.factor + 1)),
        ),
    )
    b.member(hand, 'zulu', factor=2)
    b.member(hand, 'alpha', factor=3)
    program = b.finish()
    record = run(program, Configuration(Request(2)))
    assert [entry.owner for entry in record.entries('start', 'Hand.take')] == ['zulu.take#0', 'alpha.take#0']
    assert read(record, program, ['pot.level'], [2.0])[0].values == (4.0,)


def yard(taken):
    """A yard whose stage writes `0.3 - 0.1 - 0.2` (about -2.8e-17 in doubles) into a store with a
    lower bound of 0, and moves `taken` of a store of 1 L into another."""
    b = Builder(UNITS)
    b.entity(
        'yard',
        input_('taken', 'L', 0.5),
        value('left', 'L', 1, lower=0),
        value('full', 'L', 1, lower=0),
        value('got', 'L', 0, lower=0),
        event(
            'step',
            param('amount', 'L'),
            after(
                q(0, 'h'),
                assign(this.left, q(0.3, 'L') - q(0.1, 'L') - q(0.2, 'L')),
                move(local.amount, this.full, this.got),
            ),
        ),
    )
    b.setup(start(named('yard').step, named('yard').taken))
    program = b.finish()
    configuration = Configuration(Request(1), inputs=(InputValue('yard', 'taken', Quantity(taken, 'L')),))
    return program, run(program, configuration)


def test_a_write_can_land_on_its_bound_and_a_move_preserves_the_authored_remainder():
    assert 0.3 - 0.1 - 0.2 < 0
    program, record = yard(1 - 1e-12)
    assert record.failure is None, record.failure
    left, full, got = read(record, program, ['yard.left', 'yard.full', 'yard.got'], [1.0])
    assert (left.values, got.values) == ((0.0,), (0.999999999999,))
    # A stock holds a float (docs/design/decisions.md, change 37): the remainder is 1 less the float of
    # 0.999999999999, a difference that floats hold exactly, and so it misses 1e-12 by the rounding of
    # that float, at most half a unit in the last place of 1.
    assert full.values == pytest.approx((1e-12,), rel=0, abs=math.ulp(1.0) / 2)


def test_a_move_of_more_than_a_store_holds_fails():
    _, record = yard(1.5)
    assert record.failure.detail('kind') == 'outside_range' and record.failure.t == 0


@pytest.mark.parametrize('write', ['-=', '=', 'move'])
def test_an_assignment_and_a_move_of_one_amount_have_one_band(write):
    """1e8 L go through a store of 0.1 L and back: the float of its level is about 6e-9 L short of 0.1 L,
    the roundoff of the bulk. Taking 0.1 L from it by `-=`, by `=` or by a move misses its lower bound by
    as much, more than the band of the store at 0 but within the roundoff of the amounts that made its
    level (docs/design/decisions.md, change 37): each write puts it on the bound (`Moment.ranged`)."""
    taken = {
        '-=': subtract(this.store, q(0.1, 'L')),
        '=': assign(this.store, this.store - q(0.1, 'L')),
        'move': move(q(0.1, 'L'), this.store, this.out),
    }[write]
    b = Builder(UNITS)
    b.entity(
        'yard',
        value('store', 'L', 0.1, lower=0),
        value('bulk', 'L', 10**8, lower=0),
        value('out', 'L', 0, lower=0),
        event(
            'trip',
            after(
                q(1, 'h'),
                move(q(10**8, 'L'), this.bulk, this.store),
                move(q(10**8, 'L'), this.store, this.bulk),
            ),
            after(q(1, 'h'), taken),
        ),
    )
    b.setup(start(named('yard').trip))
    program = b.finish()
    record = run(program, Configuration(Request(2)))
    assert record.failure is None, record.failure
    store, bulk = read(record, program, ['yard.store', 'yard.bulk'], [2.0])
    assert (store.values, bulk.values) == ((0.0,), (1e8,))


def test_stock_assignment_reads_the_prior_move_through_the_stages_live_formula():
    b = Builder(UNITS)
    yard = b.entity(
        'yard',
        value('tank', 'L', 10**16, lower=0),
        value('litre', 'L', 1, lower=0),
        value('bulk', 'L', 0, lower=0),
        value('receipt', 'L', 0, lower=0),
        value('live', 'L', formula(this.litre)),
        event(
            'transfer',
            after(
                q(1, 'h'),
                move(q(1, 'L'), this.litre, this.tank),
                assign(this.live, formula(this.tank + q(1, 'L'))),
                assign(this.tank, this.live + q(1, 'L')),
                move(q(10**16, 'L'), this.tank, this.bulk),
                move(q(3, 'L'), this.tank, this.receipt),
            ),
        ),
    )
    b.setup(start(yard.transfer))
    program = b.finish()
    record = run(program, Configuration(Request(1)))
    assert record.failure is None, record.failure
    tank, receipt = read(record, program, ['yard.tank', 'yard.receipt'], [1])
    assert (tank.values, receipt.values) == ((0,), (3,))


def tanks(high=10.000000005, low=-5e-10):
    """A tank that starts at `high` in [0 L, 10 L] and drains at 1 L/h, one that starts at `low` there
    and fills at 1 L/h, and a mark there, a stored number that no flow or move meets, at 10.000000005 L.
    Each reads its start from an input that the configuration sets: the check of a program refuses an
    authored start outside its range."""
    b = Builder(UNITS)
    b.entity(
        'yard',
        *(input_(f'{name}_start', 'L', 5) for name in ('high', 'low', 'mark')),
        value('high', 'L', this.high_start, lower=0, upper=10),
        value('low', 'L', this.low_start, lower=0, upper=10),
        value('mark', 'L', this.mark_start, lower=0, upper=10),
        flow('drain', this.high, SINK, request=q(1, 'L/h')),
        flow('fill', SOURCE, this.low, request=q(1, 'L/h')),
    )
    starts = {'high': high, 'low': low, 'mark': 10.000000005}
    inputs = tuple(InputValue('yard', f'{name}_start', Quantity(each, 'L')) for name, each in starts.items())
    return b.finish(), Configuration(Request(1), inputs=inputs)


def test_a_start_value_within_the_band_of_its_bound_starts_on_it():
    """A start value is a write with no traffic: 10.000000005 L misses the top of [0 L, 10 L] by 5e-9 L,
    within the band of the value there (1e-9 times 10 L), and -5e-10 L misses its bottom within the
    band there (1e-9 times the 1 L of its unit). Each starts on its bound, and a stock opens on it
    exactly (`Run.start_ranged`)."""
    program, configuration = tanks()
    record = run(program, configuration)
    assert record.failure is None, record.failure
    found = read(record, program, ['yard.high', 'yard.low', 'yard.mark'], [0.0, 1.0])
    assert [each.values for each in found] == [(10.0, 9.0), (0.0, 1.0), (10.0, 10.0)]
    engine = Run(Plan.of(program, configuration))
    engine.prepare()
    assert [engine.stock_state.openings[name][0] for name in ('yard.high', 'yard.low')] == [10, 0]


@pytest.mark.parametrize('name, start', [('high', 10.00000002), ('low', -2e-9)])
def test_a_start_value_past_the_band_of_its_bound_stops_the_run(name, start):
    """10.00000002 L misses the top of [0 L, 10 L] by 2e-8 L, twice the band of the value there, and
    -2e-9 L misses its bottom by twice the band there: the run stops at its start."""
    record = run(*tanks(**{name: start}))
    assert record.failure is not None and record.failure.t == 0
    assert record.failure.detail('kind') == 'outside_range'
    other = 'low' if name == 'high' else 'high'
    assert f'yard.{name}' in record.failure.detail('message')
    assert f'yard.{other}' not in record.failure.detail('message')


@pytest.mark.parametrize('batch', [10.000000005, 10.00000002])
def test_a_local_of_an_occurrence_starts_on_its_bound_within_the_band_of_the_value_there(batch):
    """A local of an occurrence starts as a start value of the run does. A batch of 10.000000005 L in
    [0 L, 10 L], from the argument of its start, starts on 10 L, also as the store that a move empties,
    which opens on its exact initializer: the move of all of it gives the yard 10 L. A batch of
    10.00000002 L stops the run at the start of its occurrence."""
    b = Builder(UNITS)
    b.entity(
        'yard',
        value('bulk', 'L', 0, lower=0),
        event(
            'job',
            param('amount', 'L'),
            value('batch', 'L', local.amount, lower=0, upper=10),
            after(q(1, 'h'), move(local.batch, local.batch, this.bulk)),
        ),
    )
    b.setup(start(named('yard').job, q(batch, 'L')))
    program = b.finish()
    record = run(program, Configuration(Request(2)))
    if batch > 10.00000001:
        assert record.failure is not None and record.failure.t == 0
        assert record.failure.detail('kind') == 'outside_range'
        assert 'yard.job#0.batch' in record.failure.detail('message')
        return
    assert record.failure is None, record.failure
    (bulk,) = read(record, program, ['yard.bulk'], [2.0])
    assert bulk.values == (10.0,)


@pytest.mark.parametrize('taken', [0.4, 0.39999])
def test_a_store_of_an_occurrence_finishes_empty_within_the_roundoff_of_its_traffic(taken):
    """1e8 L and 0.4 L go into the batch of a job and out again, `taken` of the 0.4 L. With all of it,
    the float of its level keeps 6e-9 L: past the band of the batch at 0 L (1e-9 L), within the
    roundoff of the amounts that went through it (32 units of the float epsilon times 2e8 L, 1.4e-6 L):
    the job finishes, as it does in exact sums. With 1e-5 L left, past that roundoff, it cannot finish
    (`retirement`)."""
    b = Builder(UNITS)
    b.entity(
        'yard',
        value('bulk', 'L', 10**8, lower=0),
        value('small', 'L', 0.4, lower=0),
        event(
            'job',
            value('batch', 'L', 0, lower=0),
            after(
                q(1, 'h'),
                move(q(10**8, 'L'), this.bulk, local.batch),
                move(q(0.4, 'L'), this.small, local.batch),
                move(q(10**8, 'L'), local.batch, this.bulk),
                move(q(taken, 'L'), local.batch, this.small),
            ),
        ),
    )
    b.setup(start(named('yard').job))
    program = b.finish()
    record = run(program, Configuration(Request(2)))
    if taken < 0.4:
        assert record.failure is not None and record.failure.t == 1
        assert record.failure.detail('kind') == 'retirement'
        return
    assert record.failure is None, record.failure
    batch, bulk = read(record, program, ['yard.job#0.batch', 'yard.bulk'], [2.0])
    assert 1e-9 < batch.values[0] < 1e-8 and bulk.values == (1e8,)


def ranged_entries():
    """A run of a yard whose input `limit` and the parameter `amount` of its event `take` each have the
    range [0 L, 10 L], at its start: the configuration sets the input to 5 L."""
    b = Builder(UNITS)
    b.entity(
        'yard',
        input_('limit', 'L', 0, lower=0, upper=10),
        event('take', param('amount', 'L', lower=q(0, 'L'), upper=q(10, 'L')), after(q(1, 'h'))),
    )
    inputs = (InputValue('yard', 'limit', Quantity(5, 'L')),)
    engine = Run(Plan.of(b.finish(), Configuration(Request(2), inputs=inputs)))
    engine.prepare()
    return engine


@pytest.mark.parametrize('number', [math.inf, -math.inf, math.nan])
def test_a_number_that_is_not_finite_is_outside_every_finite_range(number):
    """The band of a range's end at an infinite number is infinite, and no number is within that of a
    NaN: a number that is not finite has no band, as a start value has none (`Run.start_ranged`). An
    input outside its range [0 L, 10 L] is refused (`Run.admitted`), and a parameter there stops the
    run at the start of its occurrence. No program gives such a number: the configuration takes a
    finite quantity, and an evaluation gives a finite number, so the run is given it directly here."""
    engine = ranged_entries()
    assert engine.admitted('yard.limit', *engine.bounds['yard.limit'], 10.000000005)
    assert not engine.admitted('yard.limit', *engine.bounds['yard.limit'], number)
    with pytest.raises(SimulationError) as stopped:
        engine.occurrences.register('yard', 'take', (number,))
    assert stopped.value.kind == 'outside_range'
