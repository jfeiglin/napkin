"""The record holds a value of an occurrence that reads a read which the plan derives for the occurrence.

A reduction, a where or an item of a where that an occurrence reads through a parameter or a local is a
value of the plan with a name of its own: its owner, `|` and its spelling (`yard.cap#0|sum(...)`, and
`yard.cap#0@a|...` for an item: `Plan._derived_name`). The record holds a value of the occurrence from
its start, and it waits on the start of the occurrence that owns the value
(`Recorder._wanted_of`), which `occurrence_owner` finds in the name. The spelling holds dots, so the
owner is the text before `|`: a record that took it up to the first dot after `#` waited on no
occurrence that starts, and the request of a flow that read such a value was missing in the record
while the occurrence ran.

Each case gives the request of a flow from SOURCE to SINK of the occurrence by one read. Each history of
the occurrence in the record holds a value in each piece. The request and the rate of the flow in the
record are, at each time from the start, the values that the reader of the record works out from what
they read (`Reader`).
"""

import pytest

from napkin.engine.timeline import Plan, Run
from napkin.engine.timeline.record import read
from napkin.model.compile import compile_text
from napkin.program.record import Key, Unavailable, occurrence_owner

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}
PROGRAM = """scenario "Derived reads of an occurrence"
    horizon 4 h
Site:
    water: L = 100 L in [0,]
    got: L = 0 L in [0,]
    spare: L = 0 L in [0,]
    flow use: this.water -> this.got
        request = 10 L/h
    flow spill: this.water -> this.spare
        request = 6 L/h
a: Site
b: Site
yard:
    cap = event(target: Site):
        pick: L = 0 L
        held: L = 5 L in [0,]
        since_held = formula(elapsed(held))
        flow out: SOURCE -> SINK
            capacity = 1000 L/h
            request = formula(READ)
        after 1 h:
            pick = uniform(1 L, 2 L).draw()
            held = 2 L
        after 1 h:
            target.use.request = 4 L/h
    work = event():
        after 1 h:
            this.cap.start(a)
yard.work.start()
"""
# Each read, and the request that it gives at 2 h, while the occurrence runs.
READS = {
    'a count': ('count(target.water.outflow.flows) * 1 L/h', 2),
    'a sum': ('sum(target.water.outflow.flows.request)', 16),
    'a sum over a where': ('sum(target.water.outflow.flows.where(sink == target.got).request)', 10),
    'a greatest value': ('max(target.water.outflow.flows.request)', 10),
    'a least value': ('min(target.water.outflow.flows.request)', 6),
    'an item of a where': (
        'count(Site.instances.where(count(water.outflow.flows.where(sink == target.got)) > 0)) * 1 L/h',
        1,
    ),
}
TIMES = [k / 4 for k in range(4, 17)]  # from the start of the occurrence, 1 h, to the horizon
OCCURRENCES = ('yard.cap#0', 'yard.work#0')


def run(spelled):
    model = compile_text(PROGRAM.replace('READ', spelled), UNITS)
    found = Run(Plan.of(model.program, model.configuration), ())
    return model, found, found.run()


@pytest.mark.parametrize('case', sorted(READS))
def test_a_value_of_an_occurrence_that_reads_a_derived_read_is_in_its_record(case):
    spelled, request = READS[case]
    model, _, record = run(spelled)
    assert record.failure is None
    held = [history for history in record.histories if history.key.owner == 'yard.cap#0']
    for history in held:
        assert [piece for piece in history.pieces if isinstance(piece.value, Unavailable)] == []
    flow = [Key('yard.cap#0', ('out', step)) for step in ('request', 'actual_rate')]
    assert {history.key for history in held} >= set(flow)
    for key, reading in zip(flow, read(record, model.program, [str(key) for key in flow], TIMES)):
        assert [record.value(key, t) for t in TIMES] == list(reading.values)
    assert record.value(flow[0], 2) == request


def test_the_occurrence_of_each_name_of_a_run_is_the_owner_that_starts_it():
    """Each name of the plan of a run that starts with the ID of an occurrence is of that occurrence:
    a value, a flow and its settings, the time of a change (`|changed`), a reduction, a where and an
    item of a where (`@`), and a draw. No other name is of an occurrence."""
    _, found, record = run(READS['an item of a where'][0])
    assert record.failure is None
    names = [*found.plan.values, *found.plan.draws]
    derived = [name for name in names if '|' in name]
    assert any('@' in name for name in derived) and any(name in found.plan.draws for name in derived)
    for name in names:
        owners = [owner for owner in OCCURRENCES if name.startswith(tuple(owner + mark for mark in '.|@'))]
        assert occurrence_owner(name) == (owners[0] if owners else None), name
