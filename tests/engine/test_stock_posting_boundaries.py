"""Whole-balance precision through adjustments, checkpoint edits and recorded cutoffs.

A stock holds the float of its level (docs/design/decisions.md, change 37): each small amount here is a
unit in the last place of the stock that it reaches, which that float holds.
"""

from dataclasses import replace
from fractions import Fraction

import pytest

from napkin.engine.timeline import Plan, Run, read, resume
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint, dumps, loads
from napkin.program.record import Key
from tests.engine.resume_parity import assert_resume_parity

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}
CASH = Fraction(1, 2**28)  # a unit in the last place of 2e7 L, written exactly below
STOCK = """scenario "Inventory edits"
    horizon 1 h
yard:
    tank: L = 10000000 L in [0 L,]
    cash: L = 0.0000000037252902984619140625 L in [0 L,]
    bulk: L = 0 L
    refund: L = 0 L
    flow inactive: SOURCE -> this.tank
        request = 0 L/h
    adjust = event():
        after 0.25 h:
            move this.cash from this.cash to this.tank
        after 0.75 h:
            BODY
yard.adjust.start()
"""


def test_a_stock_increment_then_decrement_keeps_the_carried_remainder():
    actions = [
        'this.tank += 1 L',
        'this.tank -= 1 L',
        'move 10000000 L from this.tank to this.bulk',
        'move this.tank from this.tank to this.refund',
    ]
    model = compile_text(STOCK.replace('BODY', '\n            '.join(actions)), UNITS)
    record = Run(Plan.of(model.program, model.configuration)).run()
    assert record.failure is None, record.failure
    assert [row.values for row in read(record, model.program, ['yard.tank', 'yard.refund'], [1])] == [
        (0,),
        (float(CASH),),
    ]


@pytest.mark.parametrize('replacement', [10_000_000, 10_000_001])
@pytest.mark.parametrize('stop', ['yard.adjust.step[1]', 'yard.adjust.step[1].do[0]'])
def test_checkpoint_edit_books_its_difference_from_the_physical_balance(replacement, stop):
    model = compile_text(STOCK.replace('BODY', 'this.bulk = 1 L'), UNITS)
    live = Run(Plan.of(model.program, model.configuration), (Breakpoint(stop),))
    live.run()
    checkpoint = live.edit('yard.tank', replacement)
    saved = dumps(checkpoint)
    record = live.resume()
    assert_resume_parity(model.program, model.configuration, record, resume(model.program, loads(saved)))
    assert record.failure is None, record.failure
    expected = float(replacement - 10_000_000 - CASH)
    tank, external = read(record, model.program, ['yard.tank', 'yard.tank.external'], [0.5, 1])
    assert tank.values == (float(10_000_000 + CASH), replacement)
    assert external.values == (0, expected)


TRANSFERRING_STOCK = """scenario "Horizon"
    horizon 1 h
plant:
    pool: L = 10000000 L
    donor: L = 1 L
    flow leg: this.donor -> this.pool
        request = formula(0.1 L/h * (t / (1 h)))
    reported_pool = formula(this.pool)
"""


@pytest.mark.parametrize('sparse', [False, True])
def test_recorded_stock_at_horizon_ends_its_trajectory_at_the_level(sparse):
    """The level of a stock at the horizon is the state of its method at the end of the last step; the
    record holds the trajectory of that step, which ends there to the roundoff of the step, and a formula
    that reads the stock records the same (docs/design/decisions.md, change 37)."""
    model = compile_text(TRANSFERRING_STOCK, UNITS)
    # The sparse integrator, or the engine's own choice (`Configuration.method`).
    machine = Run(Plan.of(model.program, replace(model.configuration, method='sparse' if sparse else None)))
    record = machine.run()
    assert record.failure is None, record.failure
    delivered = Fraction(1, 20)
    for name, balance in (('plant.pool', 10_000_000 + delivered), ('plant.donor', 1 - delivered)):
        level = machine.level(name, 1)
        assert level == pytest.approx(float(balance), rel=1e-15, abs=1e-15)
        (recorded,) = read(record, model.program, [name], [1])[0].values
        assert recorded == pytest.approx(level, rel=1e-15, abs=1e-15)
    assert (
        read(record, model.program, ['plant.reported_pool'], [1])[0].values
        == read(record, model.program, ['plant.pool'], [1])[0].values
    )


@pytest.mark.parametrize('cutoff', ['horizon', 'checkpoint', 'failure'])
def test_selected_stock_alias_shows_the_level_at_an_inclusive_cutoff(cutoff):
    source = TRANSFERRING_STOCK
    if cutoff != 'horizon':
        source += """    zero = 0
    inspect = event():
        after 0.5 h:
            this.zero = 1 / this.zero
plant.inspect.start()
"""
    model = compile_text(source, UNITS)
    model = replace(model, configuration=replace(model.configuration, method='sparse'))
    key, pool = Key('plant', ('reported_pool',)), Key('plant', ('pool',))
    request = replace(
        model.configuration.request,
        horizon=0.5 if cutoff == 'horizon' else 1,
        everything=False,
        keys=(key, pool),
    )
    stops = (Breakpoint('plant.inspect.step[0].do[0]'),) if cutoff == 'checkpoint' else ()

    def observe(request):
        run = Run(Plan.of(model.program, replace(model.configuration, request=request)), stops)
        result = run.run()
        return loads(dumps(result)).record if cutoff == 'checkpoint' else result

    record = observe(request)
    assert record.end == 0.5
    if cutoff == 'failure':
        assert 'division by zero' in record.failure.detail('message')
    else:
        assert record.failure is None
    stock = record.history(pool)
    # The integral of 0.1 t through half an hour is 1/80 L. The record keeps no history of the alias:
    # its reader reads the stock's level at the cutoff, the float of its method.
    assert stock.at(0.5) == float(10_000_000 + Fraction(1, 80))
    assert read(record, model.program, [str(key)], [0.5])[0].values == (stock.at(0.5),)
    assert not any(history.key == key for history in record.histories)
    charged = len(stock.pieces)
    assert stock.charged_pieces() == charged
    assert observe(replace(request, pieces=charged)) == record


def test_rebound_stock_alias_chain_keeps_its_prefix_across_a_checkpoint():
    model = compile_text(
        TRANSFERRING_STOCK
        + """    watched: formula(L) = formula(this.donor)
    copy = formula(this.watched)
    inspect = event():
        after 0.25 h:
            this.watched = formula(this.pool)
        after 0.25 h
plant.inspect.start()
""",
        UNITS,
    )
    config = replace(model.configuration, method='sparse')
    live = Run(Plan.of(model.program, config), (Breakpoint('plant.inspect.step[1]'),))
    checkpoint = loads(dumps(live.run()))
    assert checkpoint.stop.t == 0.5
    early = [0, 0.1, 0.2]
    for record in (checkpoint.record, live.resume(), resume(model.program, checkpoint)):
        assert record.failure is None
        donor, pool = read(record, model.program, ['plant.donor', 'plant.pool'], [*early, record.end])
        for found in read(record, model.program, ['plant.watched', 'plant.copy'], [*early, record.end]):
            assert found.values == (*donor.values[:3], pool.values[3])


def test_rebinding_a_constant_to_an_equal_stock_keeps_what_it_reads():
    model = compile_text(
        """scenario "An equal opening"
    horizon 1 h
plant:
    pool: L = 2 L
    watched: formula(L) = formula(2 L)
    opening = 0 L/h
    flow fill: SOURCE -> this.pool
        request = formula(this.opening)
    inspect = event():
        after 0.5 h:
            this.watched = formula(this.pool)
        after 0.25 h:
            this.opening = 1 L/h
plant.inspect.start()
""",
        UNITS,
    )
    config = model.configuration
    early = Run(Plan.of(model.program, replace(config, request=replace(config.request, horizon=0.25)))).run()
    whole = Run(Plan.of(model.program, config)).run()
    assert early.failure is whole.failure is None
    # The record keeps no history of `watched` (a formula in each definition): its reader gives 2 L,
    # then the pool, 2.25 L at 1 h.
    times = [0, 0.1, 0.25]
    assert read(early, model.program, ['plant.watched'], times)[0].values == (2, 2, 2)
    assert read(whole, model.program, ['plant.watched'], times)[0].values == (2, 2, 2)
    assert read(whole, model.program, ['plant.watched', 'plant.pool'], [1])[0].values == (2.25,)


def test_two_external_edits_keep_their_small_net_transfer_after_a_restore():
    model = compile_text(
        """scenario "Two external transfers"
    horizon 1 h
yard:
    tank: L = 0 L
    got: L = 0 L
    mark = event():
        after 0.25 h
        after 0.5 h:
            move 1 L from this.tank to this.got
yard.mark.start()
""",
        UNITS,
    )
    stops = tuple(Breakpoint(f'yard.mark.step[{k}]') for k in range(2))
    machine = Run(Plan.of(model.program, model.configuration), stops)
    machine.run()
    # 10**16 + 2 L and 2 L: floats that hold the small net transfer of the two edits.
    machine.edit('yard.tank', Fraction(10**16 + 2))
    machine.resume()
    saved = machine.edit('yard.tank', 2)
    for record in (machine.resume(), resume(model.program, loads(dumps(saved)))):
        assert record.failure is None
        external = read(record, model.program, ['yard.tank.external'], [0, 0.5, 1])[0]
        assert external.values == (0, 1e16 + 2, 2)
