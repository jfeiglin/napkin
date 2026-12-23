"""A run that stops at a time t records the rates of the last complete sharing at t, on every method and
at every t, and the settings that a stage wrote (docs/engine/README.md, "When a run stops"): a settling that
fails gives no rate, and a sharing that no step followed is not lost."""

import pytest

from napkin.engine import read, run
from napkin.engine.timeline import methods_for
from napkin.model.compile import compile_text
from napkin.program.config import Configuration, Request
from napkin.program.record import Key
from tests.reference.from_program import run_of, values_at

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}

PAIR = """plant:
    water: L = 1 L in [0 L,]
    tide: L = 0 L
    flow rise: SOURCE -> this.tide
        request = 1 L/h
    flow meter: SOURCE -> {sink}
        request = {meter}
    flow other: {partner} -> SINK
        request = 0.5 L/h
    change = event():
        after {at} h:
            {before}this.meter.request = 4 L/h
            this.other.request = -1 L/h
plant.change.start()
"""

READER = """plant:
    water: L = 0 L
    flow meter: SOURCE -> SINK
        request = 1 L/h
        capacity = 3 L/h
    flow feed: SOURCE -> this.water
        request = formula(this.meter.actual_rate + 2 L/h)
    edit = event():
        after {at} h:
            this.meter.request = -1 L/h
plant.edit.start()
"""

# A first round of the moment settles with 3 L/h before the round that fails.
FIRST_ROUND = 'this.meter.request = 3 L/h\n        after 0 h:\n            '


def rates_at_the_stop(text, method, names, at):
    """What the record holds of the rates `names` at the time of the stop, `at`."""
    program = compile_text(text, UNITS).program
    record = run(program, Configuration(Request(2), method=method))
    assert record.failure is not None and record.failure.t == at
    assert record.failure.detail('kind') == 'bad_setting'
    return [series.values[0] for series in read(record, program, names, [at])]


def methods(text):
    """No choice, and each method that can hold every set of the program."""
    program = compile_text(text, UNITS).program
    per_set = methods_for(program, Configuration(Request(2))).values()
    return [None, *sorted(set.intersection(*(set(found) for found in per_set)))]


MOVING = 'formula(2 L/h + 0 L/h * (this.tide / 1 L))\n        capacity = 100 L/h'


@pytest.mark.parametrize('at', [0, 1])
@pytest.mark.parametrize('partner', ['SOURCE', 'this.water'])
@pytest.mark.parametrize('sink', ['SINK', 'this.water'])
@pytest.mark.parametrize('meter', ['2 L/h', MOVING])
@pytest.mark.parametrize('before, last', [('', 2.0), (FIRST_ROUND, 3.0)])
def test_the_rate_of_a_failed_settling_is_not_recorded(at, partner, sink, meter, before, last):
    text = PAIR.format(at=at, partner=partner, sink=sink, meter=meter, before=before)
    found = {
        method: rates_at_the_stop(text, method, ['plant.meter.actual_rate', 'plant.other.actual_rate'], at)
        for method in methods(text)
    }
    assert found == {method: [last, 0.5] for method in found}


# A sharing completes with the meter at 3 L/h, and the run stops later at that time; or the stage that
# asks 3 L/h commits, and the run stops before its settling.
STOPS = {
    'a statement of a later round': (
        'after 0 h:\n            this.x = 1 L * (1 L / (this.x - this.x))',
        '',
        1.0,
    ),
    'the settling of another set': ('after 0 h:\n            this.other.request = -1 L/h', '', 1.0),
    'a stage of the same round': ('', 'plant.late.start()', 0.0),
}

LATER = """plant:
    water: L = 1 L in [0 L,]
    tide: L = 0 L
    pool: L = 9 L in [0 L,]
    x: L = 1 L
    flow rise: SOURCE -> this.tide
        request = 1 L/h
    flow meter: SOURCE -> {sink}
        request = {two}
        capacity = 100 L/h
    flow other: this.pool -> SINK
        request = 0.5 L/h
    change = event():
        after {at} h:
            this.meter.request = {three}
        {later}
    late = event():
        after {at} h:
            this.x = 1 L * (1 L / (this.x - this.x))
plant.change.start()
{start}
"""


@pytest.mark.parametrize('stop', STOPS)
@pytest.mark.parametrize('at', [0, 1])
@pytest.mark.parametrize('sink', ['SINK', 'this.water'])
@pytest.mark.parametrize('moves', [False, True])
def test_a_stop_keeps_a_sharing_that_no_step_followed(stop, at, sink, moves):
    later, start, gain = STOPS[stop]
    two, three = (f'formula({n} L/h + this.tide / 10 h)' if moves else f'{n} L/h' for n in (2, 3))
    text = LATER.format(at=at, sink=sink, two=two, three=three, later=later, start=start)
    program = compile_text(text, UNITS).program
    wanted = 2 + gain + (at / 10 if moves else 0)
    for method in methods(text):
        record = run(program, Configuration(Request(2), method=method))
        assert record.failure.t == at
        (meter,) = read(record, program, ['plant.meter.actual_rate'], [at])
        assert meter.values[0] == pytest.approx(wanted, rel=1e-9), method


@pytest.mark.parametrize('at', [0, 1])
def test_a_reader_of_a_failed_set_keeps_its_rate(at):
    text = READER.format(at=at)
    names = ['plant.meter.actual_rate', 'plant.feed.actual_rate']
    found = {method: rates_at_the_stop(text, method, names, at) for method in methods(text)}
    assert found == {method: [1.0, 3.0] for method in found}


@pytest.mark.parametrize(
    'text, names, wanted',
    [
        (
            PAIR.format(at=1, partner='SOURCE', sink='SINK', meter='2 L/h', before=''),
            ('meter', 'other'),
            [2, 0.5],
        ),
        (READER.format(at=1), ('meter', 'feed'), [1, 3]),
    ],
)
def test_the_reference_gives_the_same(text, names, wanted):
    program = compile_text(text, UNITS).program
    reference, failure = run_of(program, Configuration(Request(2)))
    assert failure is not None
    keys = [Key('plant', (name, 'actual_rate')) for name in names]
    given = values_at(reference, program, keys, [1])
    assert [float(given[key][0]) for key in keys] == wanted


@pytest.mark.parametrize('method', ['lines', 'sparse', None])
def test_the_settings_of_the_stage_stay(method):
    text = PAIR.format(at=1, partner='SOURCE', sink='SINK', meter='2 L/h', before='')
    assert rates_at_the_stop(text, method, ['plant.meter.request', 'plant.other.request'], 1) == [4.0, -1.0]


@pytest.mark.parametrize('method', ['lines', 'sparse', None])
def test_a_first_settling_that_fails_gives_no_rate(method):
    text = PAIR.format(at=1, partner='SOURCE', sink='SINK', meter='2 L/h', before='').replace(
        '0.5 L/h', '-1 L/h'
    )
    program = compile_text(text, UNITS).program
    record = run(program, Configuration(Request(2), method=method))
    assert record.failure.t == 0
    (meter,) = read(record, program, ['plant.meter.actual_rate'], [0])
    assert not isinstance(meter.values[0], float)
