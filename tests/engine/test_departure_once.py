"""After a move at a moment, the step starts on the side of a switch that the moved state is on, on each
method that holds a store whose rates move."""

import pytest

from napkin.engine import read, run
from tests.engine.test_threshold_transfer_placement import use_method

SOURCE = """scenario "A switch read again after a move"
    horizon 2 h
yard:
    stock: L = 1 L in [0,]
    drained: L = 0 L
    flow drain: this.stock -> this.drained
        request = formula(1 L/h if this.stock > 0.5 L else 0.25 L/h)
    take = event():
        after 0.25 h:
            move 0.1 L from this.stock to this.drained
yard.take.start()
"""


@pytest.mark.parametrize('method', ['component', 'sparse'])
def test_a_step_after_a_move_starts_on_the_side_of_the_switch_that_the_moved_state_is_on(method):
    """The stock falls at 1 L/h from 1 L to 0.75 L at 0.25 h, where the take moves 0.1 L: 0.65 L, above
    the switch at 0.5 L. So the drain goes on at 1 L/h, the stock comes to 0.5 L at 0.4 h, and from
    there the drain is 0.25 L/h: 0.35 L at 1 h, 0.1 L at 2 h. What the stock loses, the drained store
    gains."""
    model = use_method(SOURCE, method, 'drain')
    record = run(model.program, model.configuration)
    assert record.failure is None
    times = [0.1, 0.3, 0.4, 1.0, 2.0]
    stock, drained, rate = read(
        record, model.program, ['yard.stock', 'yard.drained', 'yard.drain.actual_rate'], times
    )
    assert stock.values == pytest.approx([0.9, 0.6, 0.5, 0.35, 0.1], abs=1e-9)
    assert [a + b for a, b in zip(stock.values, drained.values, strict=True)] == pytest.approx([1.0] * 5)
    assert rate.values[:2] == pytest.approx([1.0, 1.0]) and rate.values[3:] == pytest.approx([0.25, 0.25])
