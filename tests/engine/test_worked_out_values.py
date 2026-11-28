"""What a record keeps of a value that its reader works out (`record.stored`): no history of a formula, a
collection, a keyed or a dynamic read, or the time of a change; the reader reads each of them from what
the record keeps. The recorder fits a formula during the run only for a source-to-sink rate that reads it.
And what reports and the run command list and read of such values (`Reader.history`, `Reader.keys`)."""

import textwrap

import pytest

from napkin.commands.run import held
from napkin.engine import read, run
from napkin.engine.report import report
from napkin.engine.timeline.plan import CHANGED, DYNAMIC, FORMULA, LOOKUP, REDUCE, Plan
from napkin.engine.timeline.record import Reader, Recorder, key_of, stored
from napkin.model.compile import compile_text
from napkin.program import parts as p
from napkin.program.config import Configuration, Request
from tests.helpers import ALL_SCENARIO_IDS, catalogue_model

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}

WORKED_OUT = """scenario "Worked-out values"
    horizon 4 h
Table:
    input hour: h = 0 h
    input pace: L/h = 1 L/h
first: Table
yard:
    x: L = 0 L
    count = 0
    flow fill: SOURCE -> this.x
        request = 1 L/h
    double = formula(2 * this.x)
    job = event(amount: L):
        after 1 h
    total = formula(sum(this.job.occurrences.amount))
    latest = formula(this.job.occurrences.at(t).amount)
    paced = formula(Table.instances.by(hour).at(t).pace)
    paces = formula(sum(Table.instances.pace))
    age = formula(elapsed(this.count))
    ticks = event():
        after 1 h:
            this.job.start(2 L)
            this.count = 1
        after 1 h:
            this.job.start(5 L)
yard.ticks.start()
"""
PATHS = ('yard.double', 'yard.total', 'yard.latest', 'yard.paced', 'yard.paces', 'yard.age')
TIMES = (0, 0.5, 1, 1.5, 2, 3, 4)


@pytest.fixture(scope='module')
def worked_out():
    model = compile_text(WORKED_OUT, UNITS)
    record = run(model.program, model.configuration)
    assert record.failure is None
    return model, record


def test_each_kind_that_the_reader_works_out_keeps_no_history_and_reads_its_values(worked_out):
    model, record = worked_out
    program, plan = model.program, Plan.of(model.program, model.configuration)
    kept = {str(history.key) for history in record.histories}
    kinds = {value.kind for name, value in plan.values.items() if not stored(plan, name)}
    assert {FORMULA, REDUCE, LOOKUP, DYNAMIC, CHANGED} <= kinds
    assert not any(name in kept for name in plan.values if not stored(plan, name))
    readings = [reading.values for reading in read(record, program, PATHS, TIMES)]
    no_job = readings[2][0]
    assert readings == [
        (0, 1, 2, 3, 4, 6, 8),
        (0, 0, 2, 2, 7, 7, 7),
        (no_job, no_job, 2, 2, 5, 5, 5),
        (1, 1, 1, 1, 1, 1, 1),
        (1, 1, 1, 1, 1, 1, 1),
        (0, 0.5, 0, 0.5, 1, 2, 3),
    ]
    assert 'no occurrence has started' in no_job.reason
    # The reader gives the same values through a curve of each, as reports read them.
    reader = Reader(record, program)
    for path, values in zip(PATHS, readings, strict=True):
        history = reader.history(key_of(program, path))
        assert [history.at(t) for t in TIMES[2:]] == pytest.approx(values[2:], abs=1e-9), path


def test_the_run_command_lists_every_value_that_the_record_keeps_or_its_reader_works_out(worked_out):
    model, record = worked_out
    assert held(record, model.program) == [
        'first.hour',
        'first.pace',
        'yard.age',
        'yard.count',
        'yard.double',
        'yard.fill.actual_rate',
        'yard.fill.request',
        'yard.latest',
        'yard.paced',
        'yard.paces',
        'yard.total',
        'yard.x',
        'yard.x.inflow.actual_rate',
        'yard.x.inflow.request',
        'yard.job#0.active',
        'yard.job#0.amount',
        'yard.job#0.done',
        'yard.job#0.started',
        'yard.job#1.active',
        'yard.job#1.amount',
        'yard.job#1.done',
        'yard.job#1.started',
        'yard.ticks#0.active',
        'yard.ticks#0.done',
        'yard.ticks#0.started',
        'yard.x.external',
    ]
    # Without the program, only the histories that the record keeps.
    assert 'yard.double' not in held(record) and 'yard.x' in held(record)


def counted_formulas(monkeypatch, source):
    calls = []
    original = Recorder.formula

    def counted(recorder, name, *args, **kwargs):
        calls.append(name)
        return original(recorder, name, *args, **kwargs)

    monkeypatch.setattr(Recorder, 'formula', counted)
    model = compile_text(source, UNITS)
    record = run(model.program, model.configuration)
    assert record.failure is None
    return calls


def test_the_recorder_fits_a_formula_only_for_a_source_to_sink_rate_that_reads_it(monkeypatch):
    assert counted_formulas(monkeypatch, WORKED_OUT) == []
    metered = WORKED_OUT.replace(
        '    double = formula(2 * this.x)\n',
        '    double = formula(2 * this.x)\n'
        '    flow meter: SOURCE -> SINK\n'
        '        request = formula(this.double / 1 h)\n'
        '        capacity = 1000 L/h\n',
    )
    assert set(counted_formulas(monkeypatch, metered)) == {'yard.double', 'yard.meter.request'}


def catalogue_flows(program):
    for template in program.templates:
        for flow in (*template.flows, *(part for e in template.events for part in e.locals)):
            if isinstance(flow, p.Flow):
                yield from (flow, *flow.legs)


@pytest.mark.parametrize('scenario_id', ALL_SCENARIO_IDS)
def test_no_catalogue_model_has_a_flow_from_source_to_sink(scenario_id):
    """Only a source-to-sink rate reads a fitted formula, so no run of a catalogue model fits one."""
    program = catalogue_model(scenario_id).program
    assert [
        flow.origin for flow in catalogue_flows(program) if flow.source == p.SOURCE and flow.sink == p.SINK
    ] == []


LEGS = """scenario "Legs"
    horizon 2 h
site:
    hours: L = 10 L in [0,]
    used: L = 0 L
    work: L = 40 L in [0,]
    done: L = 0 L
    flow restore:
        flow labor: this.hours -> this.used
            request = 4 L/h
        flow job: this.work -> this.done
            request = 8 L/h
    flow idle:
        flow labor: this.hours -> this.used
            request = 0 L/h
        flow job: this.work -> this.done
            request = 0 L/h
"""


def test_a_report_says_which_flow_with_legs_moved_from_the_rates_that_its_reader_works_out():
    model = compile_text(textwrap.dedent(LEGS), UNITS)
    configuration = Configuration(Request(2))
    record = run(model.program, configuration)
    assert record.failure is None
    # The rate of a leg is the served fraction times its request: the record keeps no history of it.
    assert not any(history.key.steps[-1] == 'actual_rate' for history in record.histories)
    (done,) = report(record, model.program, configuration, ['site.done'], [2], model=model.declared).values
    assert done.values == pytest.approx((16,))
    flows = {used.origin: (used.exercised, used.why) for used in done.trail if used.kind == 'flow'}
    assert flows == {
        'site.restore.job': (True, 'it moved material'),
        'site.idle.job': (False, 'it moved nothing in this run'),
    }
