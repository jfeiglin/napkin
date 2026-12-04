"""Each refusal of the engine is a named failure in the record, never an exception from `run()`
(docs/engine/README.md, "When a run stops").

The three programs of docs/audit/repro/uncaught_refusals.py pass the check of a program
(`Builder.finish`), and the engine does not run a part of each: a formula that reads a capacity
that the flow leaves out, a stage that reads it at 1 h, and a stage that assigns a collection. A
refusal of the plan stops the run at 0 h, and the record holds only the failure (`run.refused`); a
refusal that the run meets as it goes stops the run there, with the record so far. HiGHS that
refuses a program of the solve library is a named failure of the library (`SolveFailure`), which a
declared solver gives as `solve_failed`.
"""

from __future__ import annotations

import numpy as np
import pytest
import scipy.sparse as sp

from napkin.engine import read, run
from napkin.engine.failures import Outside, kind_of
from napkin.engine.solve.failures import NUMERICAL, SolveFailure
from napkin.engine.solve.kept import Kept
from napkin.program.build import (
    SINK,
    Builder,
    after,
    assign,
    event,
    flow,
    formula,
    fsum,
    group_of,
    input_,
    literal,
    named,
    q,
    start,
    this,
    value,
)
from napkin.program.config import Configuration, Request

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}
LEFT_OUT = 'a.pipe.capacity, a capacity left out, has no value'


def tank(b):
    """A tank of 10 L, and a pipe out of it at 3 L/h with no capacity."""
    b.entity('s0', value('water', 'L', 10, lower=0, upper=10))
    b.entity('a', flow('pipe', named('s0').water, SINK, request=q(3, 'L/h')))


def failure_of(program):
    record = run(program, Configuration(Request(4)))
    assert record.failure is not None
    return record, record.failure


def test_a_formula_that_reads_a_capacity_left_out_stops_the_run_at_its_start():
    b = Builder(UNITS)
    tank(b)
    b.entity('m', value('seen', 'L/h', formula(named('a').pipe.capacity)))
    record, failure = failure_of(b.finish())
    assert (failure.t, failure.kind, failure.detail('kind')) == (0, 'failure', 'outside')
    assert failure.detail('message') == f'm.seen: {LEFT_OUT}'
    # The plan refuses it: the record holds no history, and its trace only the failure.
    assert record.histories == () and record.trace == (failure,)
    assert (record.manifest.horizon, record.manifest.check_times) == (4, (0.0,))
    assert record.stopped() == f'the run failed at 0 h: m.seen: {LEFT_OUT}'


def test_a_stage_that_reads_a_capacity_left_out_stops_the_run_at_the_stage():
    b = Builder(UNITS)
    tank(b)
    b.entity(
        'ops',
        value('kept', 'L/h', 0),
        event('look', after(q(1, 'h'), assign(this.kept, named('a').pipe.capacity))),
    )
    b.setup(start(named('ops').look))
    program = b.finish()
    record, failure = failure_of(program)
    assert (failure.t, failure.detail('kind')) == (1, 'outside')
    message = failure.detail('message')
    assert message.startswith(f'ops.look.step[0].do[0]: {LEFT_OUT} [stage 1 of ops.look'), message
    assert message.endswith(', t = 1 h]'), message
    # The record holds the run to the stage: 3 L/h out of 10 L.
    (water,) = read(record, program, ['s0.water'], [0, 0.5])
    assert water.values == pytest.approx((10, 8.5), rel=1e-12)


def test_a_guard_that_reads_a_capacity_left_out_stops_the_run_at_the_stage():
    """The run meets the refusal outside the statements of a stage (`Run._go`)."""
    b = Builder(UNITS)
    tank(b)
    b.entity(
        'ops',
        value('kept', 'L/h', 0),
        event(
            'look',
            after(q(1, 'h'), assign(this.kept, q(1, 'L/h')), when=named('a').pipe.capacity > q(0, 'L/h')),
        ),
    )
    b.setup(start(named('ops').look))
    record, failure = failure_of(b.finish())
    assert (failure.t, failure.detail('kind')) == (1, 'outside')
    assert LEFT_OUT in failure.detail('message')
    assert record.histories


def test_a_formula_that_reads_a_capacity_left_out_among_flows_that_change_names_the_member():
    """With a flow of an event, the flows of an endpoint change in the run, and the run projects
    each of them as it reads them (`Plan.project`): the refusal says so, with no empty origin."""
    b = Builder(UNITS)
    tank(b)
    b.entity(
        'm',
        value('seen', 'L/h', formula(fsum(named('s0').water.outflow.flows.capacity))),
        event('spill', flow('out', named('s0').water, SINK, request=q(1, 'L/h')), after(q(1, 'h'))),
    )
    _, failure = failure_of(b.finish())
    assert (failure.t, failure.detail('kind')) == (0, 'outside')
    assert failure.detail('message') == f'a member of a collection that changes in the run: {LEFT_OUT}'


def test_a_stage_that_assigns_a_collection_stops_the_run_at_its_start():
    b = Builder(UNITS)
    pump = b.template('Pump', input_('rate', 'L/h', 1))
    b.member(pump, 'p1')
    b.member(pump, 'p2')
    b.entity(
        'station',
        value('pumps', group_of('Pump'), literal(named('p1'), named('p2'))),
        value('total', 'L/h', formula(fsum(this.pumps.rate))),
        event('drop', after(q(1, 'h'), assign(this.pumps, literal(named('p1'))))),
    )
    record, failure = failure_of(b.finish())
    assert (failure.t, failure.detail('kind')) == (0, 'outside')
    assert failure.detail('message').startswith('station.drop.step[0].do[0]: an assignment of a collection')
    assert record.histories == ()


@pytest.mark.parametrize('found', ['record', 'plan'])
def test_a_formula_that_reads_itself_through_a_key_stops_the_run_with_the_failure_alone(found):
    """m0.total reads the total of the entry that the key 0 selects, which is m0: a value that reads
    itself (`reads_itself`), through a key, which the check of a program does not follow
    (`check.cycles`). The record finds the cycle as it orders its values (`Plan.ordered`), so it cannot
    make a history: it holds the failure alone (`run.alone`). Where the request of a flow reads
    m0.total, the plan finds it as it connects the flow (`Plan.expanded`), and the run gives its
    refusal (`run.refused`)."""
    b = Builder(UNITS)
    node = b.template('Node', value('demand', '', 0), value('total', '', formula(this.demand)))
    pick = literal(named('m0'), named('m1')).at(0).total
    b.member(node, 'm0', demand=1, total=formula(this.demand + pick))
    b.member(node, 'm1', demand=2)
    if found == 'plan':
        b.entity('s0', value('water', 'L', 10, lower=0))
        b.entity('a', flow('pipe', named('s0').water, SINK, request=formula(named('m0').total * q(1, 'L/h'))))
    record, failure = failure_of(b.finish())
    assert (failure.t, failure.detail('kind')) == (0, 'reads_itself')
    assert failure.detail('message') == 'm0.total: a formula that reads itself'
    assert record.histories == () and record.trace == (failure,)


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason='run.py (_starting) raises an AssertionError for a starting value that reads itself '
    'through a key or a collection, which the check of the program passes (docs/known-issues.md)',
)
@pytest.mark.parametrize('through', ['key', 'collection'])
def test_a_starting_value_that_reads_itself_stops_the_run_at_its_start(through):
    """m0.start reads the start of the entry that the key 0 selects, or the sum of the starts of both
    members, and m0 is one of them. The check of the program sees no cycle in a read of a collection,
    so the run finds it as it makes the starting values: a failure of the kind `reads_itself`."""
    b = Builder(UNITS)
    node = b.template('Node', value('demand', '', 0), value('start', '', 0))
    members = literal(named('m0'), named('m1'))
    read = members.at(0).start if through == 'key' else fsum(members.start)
    b.member(node, 'm0', demand=1, start=this.demand + read)
    b.member(node, 'm1', demand=2)
    _, failure = failure_of(b.finish())
    assert (failure.t, failure.detail('kind')) == (0, 'reads_itself')
    assert failure.detail('message').startswith('m0.start: ')


def test_a_forced_method_is_kept_in_the_record_of_a_refusal():
    b = Builder(UNITS)
    tank(b)
    b.entity('m', value('seen', 'L/h', formula(named('a').pipe.capacity)))
    record = run(b.finish(), Configuration(Request(4), method='sparse'))
    assert (record.failure.detail('kind'), record.manifest.method) == ('outside', 'sparse')


def kept(lower=(0.0, 0.0)):
    """The instance of a solve of x + y in [0, 1], each of x and y in [lower, 1]."""
    return Kept(sp.csr_array(np.array([[1.0, 1.0]])), [0.0], [1.0], list(lower), [1.0, 1.0])


@pytest.mark.parametrize(
    ('change', 'refused'),
    [
        (lambda: kept(lower=(np.nan, 0.0)), 'program'),
        (lambda: kept().set_bounds(np.array([0]), np.array([np.nan]), np.array([1.0])), 'bounds of columns'),
        (lambda: kept().set_row_bounds(np.array([0]), np.array([np.nan]), np.array([1.0])), 'bounds of rows'),
    ],
    ids=['program', 'bounds', 'rows'],
)
def test_a_program_that_highs_refuses_is_a_named_failure_of_the_solve(change, refused):
    """HiGHS takes no bound that is not a number and no coefficient that is not finite."""
    with pytest.raises(SolveFailure) as failure:
        change()
    assert (failure.value.name, failure.value.step) == (NUMERICAL, 'the instance of HiGHS')
    assert str(failure.value) == f'numerical in the instance of HiGHS: HiGHS refused the {refused}'


def test_each_error_that_stops_a_run_has_its_kind():
    assert kind_of(Outside('a part')) == 'outside'
    assert kind_of(ZeroDivisionError()) == 'evaluation'
