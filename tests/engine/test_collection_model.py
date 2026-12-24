"""The acceptance model of the reads of collections (`timeline/collections.py`; review e2, F6 and F7):
one model, written here as text, that reads collections in the ways that the shipped models do not.

- **Keyed reads** of the rows of a table: by a constant key, by a key between two keys, and by the
  time, with two rows at one key time (of equal keys the later row wins).
- **A `where` that reads the time**: a reduction whose kept members change in the run is a formula
  over its members (`Collection.formula`).
- **A `where` over flows**: the flows of an endpoint that end at one store, which a priority shares.
- **A declared solver** whose objective is a sum over the members of a template.
- **The pipe of review e2, F7**: `SOURCE -> SINK` flows whose requests read a sum, a least value and
  a count of the members of a template. The recorder makes the history of each such reduction
  (`Recorder._reduction`).

The reference interpreter runs the model without its pipe: it does not cover a request that changes
continuously on a flow that a capacity limits. The values of the pipe come from closed forms.
"""

import pytest

from napkin.engine import run
from napkin.engine.timeline import Plan, Run
from napkin.model.compile import compile_text
from napkin.program.record import Key
from tests.audit.repro import UNITS, message, values
from tests.reference.from_program import run_of, values_at

# The model's values are lines and steps: the engine gives them to roundoff.
EXACT = {'rel': 1e-12, 'abs': 1e-12}

HEAD = """\
scenario "Reads of collections"
    horizon 10 h

"""
TANKS = """\
Tank:
    input rank = 0
    input fill_rate: L/h = 1 L/h
    level: L = 0 L in [0 L,]
    flow fill: SOURCE -> this.level
        request = this.fill_rate
    full = formula(this.level >= 5 L)

tanks: Tank from "tanks.csv"

"""
PIPE = """\
pipe:
    flow carry: SOURCE -> SINK
        request = formula(sum(Tank.instances.level) / (10 h))
        capacity = 100 L/h
    flow least: SOURCE -> SINK
        request = formula(min(Tank.instances.level) / (10 h))
        capacity = 100 L/h
    flow counted: SOURCE -> SINK
        request = formula(count(Tank.instances.full) * 1 L/h)
        capacity = 100 L/h
    total = formula(sum(Tank.instances.level))
    lowest = formula(min(Tank.instances.level))
    full = formula(count(Tank.instances.full))

"""
KEYED = """\
Reading:
    input hour: h = 0 h
    input factor = 1

readings: Reading from "readings.csv"

feeder:
    water: L = 0 L in [0 L,]
    flow fill: SOURCE -> this.water
        request = formula(1 L/h * Reading.instances.by(hour).at(t).factor)

watch:
    second = formula(Tank.instances.by(rank).at(2).level)
    between = formula(Tank.instances.by(rank).at(2.5).level)
    later_level = formula(sum(Tank.instances.where(rank * 1 h >= t).level))
    later_count = formula(count(Tank.instances.where(rank * 1 h >= t)))

"""
FLOWS = """\
ranked:
    water: L = 30 L in [0 L,]
        outflow.capacity = 10 L/h
        outflow.allocation = priority(clinic.first, garden.take, clinic.second)

clinic:
    stored: L = 0 L in [0 L,]
    flow first: ranked.water -> this.stored
        request = 4 L/h
    flow second: ranked.water -> this.stored
        request = 4 L/h

garden:
    flow take: ranked.water -> SINK
        request = 3 L/h

gauge:
    to_clinic = formula(count(ranked.water.outflow.flows.where(sink == clinic.stored)))
    clinic_rate = formula(sum(ranked.water.outflow.flows.where(sink == clinic.stored).actual_rate))

"""
SOLVER = """\
Consumer:
    stored: L = 0 L in [0 L,]
    flow draw: SOURCE -> this.stored
        request = 6 L/h
        capacity = 6 L/h
    unmet = formula(max(0 L/h, this.draw.request - this.draw.actual_rate))

a: Consumer
b: Consumer
c: Consumer

provider:
    sharing = solver:
        inputs:
            consumers = Consumer.instances
            first = a.draw
            second = b.draw
            third = c.draw
        solve_for:
            first.actual_rate
            second.actual_rate
            third.actual_rate
        constraints:
            first.actual_rate + second.actual_rate <= 4 L/h
            second.actual_rate + third.actual_rate <= 5 L/h
        objective:
            minimize(sum(consumers.unmet))
"""
MODEL = HEAD + TANKS + PIPE + KEYED + FLOWS + SOLVER
COVERED = HEAD + TANKS + KEYED + FLOWS + SOLVER  # what the reference interpreter covers
TABLES = {
    # Levels t, 2t and 4t L: full at 5 h, 2.5 h and 1.25 h.
    'tanks.csv': 'id,rank,fill_rate: L/h\nlow,1,1\nmiddle,2,2\nhigh,3,4\n',
    # Two rows at 1 h: the later one, 5, applies from 1 h to 2 h.
    'readings.csv': 'hour: h,factor\n0,1\n1,2\n1,5\n2,3\n',
}
TIMES = [0, 0.5, 1, 1.3, 1.5, 2, 2.4, 2.6, 3, 4, 4.9, 5.1, 7.5, 10]


def compiled(text):
    return compile_text(text, UNITS, tables=TABLES)


@pytest.fixture(scope='module')
def model():
    """The compiled model and the record of its run."""
    found = compiled(MODEL)
    record = run(found.program, found.configuration)
    assert record.failure is None, message(record)
    return found, record


def check(model, path, times, expected):
    found, record = model
    assert values(found.program, record, path, times) == pytest.approx(expected, **EXACT), path


def test_the_parts_of_the_model_reach_the_code_that_they_cover(model):
    """The set of the solver is a declared solver. Each pipe moves with the levels that its request
    reads, so the recorder makes the history of each reduction that it reads."""
    found, _ = model
    plan = Plan.of(found.program, found.configuration)
    sets = {flow: s for s in Run(plan).ways.placed(plan.sets).sets for flow in s.flows}
    assert {sets[draw].method for draw in ('a.draw', 'b.draw', 'c.draw')} == {'declared'}
    assert {sets[f'pipe.{flow}'].method for flow in ('carry', 'least', 'counted')} == {'sparse'}


def count_full(t):
    """How many of the levels t, 2t and 4t L are at 5 L or more."""
    return sum(rate * t >= 5 for rate in (1, 2, 4))


def test_a_pipe_whose_requests_read_a_sum_a_least_value_and_a_count(model):
    """The levels are t, 2t and 4t L: their sum is 7t L and their least value t L. The high tank is
    full from 1.25 h, the middle one from 2.5 h and the low one from 5 h."""
    lines = [0, 1, 2, 4.5, 7, 10]
    check(model, 'pipe.total', lines, [7 * t for t in lines])
    check(model, 'pipe.carry.actual_rate', lines, [0.7 * t for t in lines])
    check(model, 'pipe.lowest', lines, lines)
    check(model, 'pipe.least.actual_rate', lines, [0.1 * t for t in lines])
    steps = [0, 1, 1.3, 2.4, 2.6, 4.9, 5.1, 10]
    assert [count_full(t) for t in steps] == [0, 0, 1, 1, 2, 2, 3, 3]
    check(model, 'pipe.full', steps, [count_full(t) for t in steps])
    check(model, 'pipe.counted.actual_rate', steps, [count_full(t) for t in steps])


def test_keyed_reads_of_the_rows_of_tables(model):
    """The key 2 selects the middle tank, and so does the key 2.5: no tank has a key between. By the
    time, the fill follows the readings: 1 L/h, then 5 L/h from 1 h (the later of the two rows at
    1 h), then 3 L/h from 2 h."""
    check(model, 'watch.second', TIMES, [2 * t for t in TIMES])
    check(model, 'watch.between', TIMES, [2 * t for t in TIMES])
    rates = [1 if t < 1 else 5 if t < 2 else 3 for t in TIMES]
    check(model, 'feeder.fill.actual_rate', TIMES, rates)
    water = [t if t <= 1 else 1 + 5 * (t - 1) if t <= 2 else 6 + 3 * (t - 2) for t in TIMES]
    check(model, 'feeder.water', TIMES, water)


def test_a_where_that_reads_the_time(model):
    """The tank of rank r is kept until r h: the three tanks until 1 h, the middle and high ones until
    2 h, the high one until 3 h."""
    times = [0, 0.5, 1.3, 1.5, 2.4, 2.6, 3.5, 10]
    kept = [[1, 2, 4] if t < 1 else [2, 4] if t < 2 else [4] if t < 3 else [] for t in times]
    check(model, 'watch.later_count', times, [len(rates) for rates in kept])
    check(model, 'watch.later_level', times, [sum(rates) * t for rates, t in zip(kept, times)])


def test_a_where_over_the_flows_of_an_endpoint(model):
    """The outflow of 10 L/h serves the clinic's first flow, 4 L/h, then the garden, 3 L/h, then the
    clinic's second flow with the rest, 3 L/h. The where finds the two flows to the clinic, 7 L/h,
    until the 30 L run out at 3 h."""
    check(model, 'gauge.to_clinic', TIMES, [2] * len(TIMES))
    check(model, 'gauge.clinic_rate', TIMES, [7 if t < 3 else 0 for t in TIMES])
    check(model, 'clinic.second.actual_rate', TIMES, [3 if t < 3 else 0 for t in TIMES])
    check(model, 'ranked.water', TIMES, [max(0, 30 - 10 * t) for t in TIMES])
    check(model, 'clinic.stored', TIMES, [7 * min(t, 3) for t in TIMES])


def test_a_declared_solver_whose_objective_reduces_the_members_of_a_template(model):
    """docs/language/flows-and-solvers.md, "Two bottlenecks": with the total shortfall first, the
    solver serves 9 L/h, which needs b = 0 L/h."""
    for member, rate in zip('abc', (4, 0, 5)):
        check(model, f'{member}.draw.actual_rate', TIMES, [rate] * len(TIMES))
        check(model, f'{member}.unmet', TIMES, [6 - rate] * len(TIMES))
        check(model, f'{member}.stored', TIMES, [rate * t for t in TIMES])


ORACLE = [
    Key('watch', ('second',)),
    Key('watch', ('between',)),
    Key('watch', ('later_level',)),
    Key('watch', ('later_count',)),
    Key('feeder', ('fill', 'actual_rate')),
    Key('feeder', ('water',)),
    Key('gauge', ('to_clinic',)),
    Key('gauge', ('clinic_rate',)),
    Key('clinic', ('first', 'actual_rate')),
    Key('clinic', ('second', 'actual_rate')),
    Key('garden', ('take', 'actual_rate')),
    Key('ranked', ('water',)),
    Key('clinic', ('stored',)),
    Key('a', ('draw', 'actual_rate')),
    Key('b', ('draw', 'actual_rate')),
    Key('c', ('draw', 'actual_rate')),
    Key('c', ('stored',)),
]


def test_the_model_without_its_pipe_agrees_with_the_reference_interpreter(model):
    found, record = model
    covered = compiled(COVERED)
    oracle, failure = run_of(covered.program, covered.configuration)
    assert failure is None, failure
    expected = values_at(oracle, covered.program, ORACLE, TIMES)
    for key in ORACLE:
        path = '.'.join((key.owner, *key.steps))
        engine = values(found.program, record, path, TIMES)
        assert engine == pytest.approx([float(value) for value in expected[key]], **EXACT), path
