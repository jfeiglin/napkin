"""A leg's capacity that crosses its request beside an empty store: a level that HiGHS finds within
its tolerance takes what the hard rows allow, and the run goes on."""

import pytest

from napkin.engine import read, run
from napkin.program.build import SOURCE, Builder, flow, formula, legs, q, t, this, value
from napkin.program.config import Configuration, Request
from napkin.program.record import Key

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}


def collection_and_processing(asked, start, slope, made, used):
    """Collection and processing are flows with legs. Collection's labor leg asks `asked` L/h within a
    capacity of `start + slope * t` L/h, and its work leg brings `made` L/h into an empty store.
    Processing's labor leg asks `asked` L/h, and its work leg takes `used` L/h out of that store,
    more than collection brings. So the store stays empty, and it couples the two served fractions:
    processing is served made / used of collection's fraction, which is min(1, capacity / asked)."""
    b = Builder(UNITS)
    process = b.entity(
        'process',
        value('waiting', 'L', 0, lower=0),
        value('hours', 'L', 0, lower=0),
        value('done', 'L', 0, lower=0),
        legs(
            'activity',
            flow('labor', SOURCE, this.hours, request=q(asked, 'L/h')),
            flow('completed', this.waiting, this.done, request=q(used, 'L/h')),
        ),
    )
    capacity = formula(q(start, 'L/h') + q(slope, 'L/h/h') * t)
    b.entity(
        'collect',
        value('hours', 'L', 0, lower=0),
        legs(
            'activity',
            flow('labor', SOURCE, this.hours, request=q(asked, 'L/h'), capacity=capacity),
            flow('completed', SOURCE, process.waiting, request=q(made, 'L/h')),
        ),
    )
    return b.finish()


def capped(asked, start, slope, horizon):
    """The integral of min(asked, start + slope * t) from 0 to `horizon`, which the line crosses once,
    at (asked - start) / slope."""
    crossing = (asked - start) / slope

    def line(a, b):
        return start * (b - a) + slope * (b * b - a * a) / 2

    if slope > 0:
        return line(0, crossing) + asked * (horizon - crossing)
    return asked * crossing + line(crossing, horizon)


@pytest.mark.parametrize(
    ('asked', 'start', 'slope', 'made', 'used', 'horizon'),
    [
        pytest.param(2, 0, 1, 1, 2, 4, id='rises at 2 h'),
        # Each run passes the crossing in about 10 s, at the sizes of the prototype in 40 s.
        pytest.param(
            146.1187214611872,
            0,
            1,
            0.0071587,
            0.0089732,
            300,
            id='rises at the sizes of the prototype',
            marks=pytest.mark.deep,
        ),
        pytest.param(3, 4, -1, 1, 2, 2, id='falls at 1 h', marks=pytest.mark.deep),
        pytest.param(2, 3.5, -0.5, 1, 2, 5, id='falls at 3 h', marks=pytest.mark.deep),
    ],
)
def test_a_leg_capacity_that_crosses_its_request_beside_an_empty_store(
    asked, start, slope, made, used, horizon
):
    """A leg's capacity crosses its request, and an empty store couples its flow with legs to a
    second one (the cyber workforce prototype stopped at the crossing with "the rows of fair sharing:
    the hard rows have no answer"). At the moment of the crossing the leg can carry 1 - 1e-8 of what
    it asks: HiGHS can serve collection in full there, and that level lies past the capacity, which
    a later program of fair sharing then finds. The run goes on, and its amounts are the integrals
    of the served fractions."""
    program = collection_and_processing(asked, start, slope, made, used)
    record = run(program, Configuration(Request(horizon)))
    assert record.failure is None, record.failure.detail('message')
    names = (('collect', 'hours'), ('process', 'hours'), ('process', 'done'), ('process', 'waiting'))
    found = [
        reading.values[0] for reading in read(record, program, [Key(e, (v,)) for e, v in names], [horizon])
    ]
    served = capped(asked, start, slope, horizon) / asked  # collection's served fraction, integrated
    expected = [asked * served, asked * made / used * served, made * served, 0.0]
    assert found == pytest.approx(expected, rel=1e-9, abs=1e-12)
