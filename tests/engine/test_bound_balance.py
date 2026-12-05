"""A stock that rests on its upper bound.

A stock on a bound whose inflow equals its outflows has a rate of zero. The sum of its flows keeps
the roundoff of its terms, so the computed rate is a few units in the last place of those flows, of
either sign. Local sharing holds such a stock on its bound exactly (`timeline/lines.py`).

The model is a tank that starts full, with one inflow from outside and two outflows that share it.
The inflow is 1.1 times the first outflow, the second outflow is a tenth of the first, and all the
rates are constant: the three numbers do not add to zero in doubles for every demand.
"""

import pytest

from napkin.engine import read, run
from napkin.program.build import (
    SOURCE,
    Builder,
    endpoint,
    flow,
    input_,
    priority,
    proportional,
    q,
    this,
    value,
)
from napkin.program.config import Configuration, Request

HORIZON = 40
UNITS = {'h': {'time': 1}, 'person': {'people': 1}}


def tank(demand, order=None):
    """The full tank; `order` names the outflows of a priority allocation, first to last."""
    allocation = proportional() if order is None else priority(*(getattr(this, name) for name in order))
    b = Builder(UNITS)
    b.entity(
        's',
        input_('demand', 'person/h', demand, lower=0, upper=1e9),
        value(
            'tank',
            'person',
            100,
            lower=0,
            upper=100,
            outflow=endpoint(capacity=q(1e12, 'person/h'), allocation=allocation),
        ),
        value('used', 'person', 0, lower=0),
        value('lost', 'person', 0, lower=0),
        flow('fill', SOURCE, this.tank, request=this.demand * 1.1),
        flow('deliver', this.tank, this.used, request=this.demand),
        flow('leak', this.tank, this.lost, request=this.demand / 10),
    )
    return b.finish(), Configuration(Request(HORIZON))


# The first demand leaves a residual above zero (1.1 d - d - d / 10 is 1.9e-9 in doubles): the run
# stopped with it. The others leave none, or one below zero.
@pytest.mark.parametrize('demand', [10304732.104954248, 1e7 / 3, 12345.678, 0.7, 7.0])
@pytest.mark.parametrize('order', [None, ('deliver', 'leak'), ('leak', 'deliver')])
def test_a_full_tank_whose_inflow_equals_its_outflows_stays_full(demand, order):
    """The tank stays at its bound, exactly, and each outflow moves its rate times the time. What
    came in is what went out: the residual of the roundoff is far below the last place that the
    closed form can tell."""
    program, configuration = tank(demand, order)
    record = run(program, configuration)
    assert record.failure is None
    tank_, used, lost = (
        reading.values[0] for reading in read(record, program, ['s.tank', 's.used', 's.lost'], [HORIZON])
    )
    assert tank_ == 100.0
    assert used == pytest.approx(demand * HORIZON, rel=1e-12)
    assert lost == pytest.approx(demand / 10 * HORIZON, rel=1e-12)
    assert used + lost == pytest.approx(demand * 1.1 * HORIZON, rel=1e-12)
