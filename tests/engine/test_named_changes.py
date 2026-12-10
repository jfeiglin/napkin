"""A run names each change that it makes of what its plan held before (`RunPlan.structure`).

What a run keeps of the structure of its plan (`kept.Kept`) is right only while each change of what
it read is named. What an occurrence declares is new, and needs no name. But a start of an occurrence
can also open a capacity of a flow of a member, or a capacity or a setting of an endpoint of a store
of a member, that a statement of its event sets through a parameter; and a read can declare an
endpoint of a store that was there before, once the plan is made. These changes are named, and a
kept table drops what it found before them.
"""

from napkin.engine.timeline import Plan, Run
from napkin.engine.timeline.plan import LATE, MEMBERS, OPENED, RANKED
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint, Checkpoint

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}
# The event `cap` sets settings of the member that its parameter names: the flow `use` and the outflow
# of `water` have no capacity until a start of `cap` opens one. The event `own` sets the capacity of
# its own flow, and the settings of its own store.
PROGRAM = """scenario "Changes of the plan of a run"
    horizon 4 h
Site:
    water: L = 100 L in [0,]
    got: L = 0 L in [0,]
    flow use: this.water -> this.got
        request = 10 L/h
a: Site
yard:
    cap = event(target: Site):
        after 0 h:
            target.use.capacity = 5 L/h
            target.water.outflow.capacity = 8 L/h
    own = event():
        tank: L = 0.5 L in [0,]
        flow empty: tank -> SINK
            request = 1 L/h
        after 0 h:
            empty.capacity = 2 L/h
            tank.outflow.capacity = 3 L/h
        after 1 h
    work = event():
        after 1 h:
            STAGE
        after 1 h
yard.work.start()
"""
OPENS = PROGRAM.replace('STAGE', 'this.cap.start(a)')
OWN = PROGRAM.replace('STAGE', 'this.own.start()')
# A read of the inflows of the stores of the occurrences of `job` declares the inflow of each `tank`,
# which no flow meets, where the read first reaches it: once the occurrence is declared.
LATE_PROGRAM = """scenario "An endpoint declared by a read"
    horizon 3 h
yard:
    result: number = 0
    job = event():
        tank: L = 20 L
        flow first: tank -> SINK
            request = 2 L/h
        after 4 h
    total = formula(sum(this.job.occurrences.tank.inflow.actual_rate))
    alarm = event():
        when this.total > 1 L/h:
            this.alarm.start()
        after 0 h:
            this.result += 1
    feed = event():
        after 1 h:
            this.job.start()
yard.job.start()
yard.feed.start()
"""


def machine(text, *breakpoints):
    model = compile_text(text, UNITS)
    return Run(Plan.of(model.program, model.configuration), breakpoints)


def test_an_occurrence_that_opens_settings_of_a_member_names_each():
    live = machine(OPENS)
    record = live.run()
    assert record.failure is None
    named = [entry for entry in live.plan.structure if entry[0] == OPENED]
    assert named == [(OPENED, 'a.use'), (OPENED, ('a.water', 'outflow')), (OPENED, ('a.water', 'outflow'))]


def test_what_an_occurrence_opens_of_its_own_names_nothing():
    live = machine(OWN)
    record = live.run()
    assert record.failure is None
    assert 'yard.own#0.empty.capacity' in live.plan.values  # it opened its own
    assert [entry for entry in live.plan.structure if entry[0] in (OPENED, LATE, RANKED)] == []
    assert (MEMBERS, ('occurrences', 'yard', 'own')) in live.plan.structure


def test_a_kept_table_drops_what_it_found_before_an_opened_setting(monkeypatch):
    live = machine(OPENS, Breakpoint('yard.work.step[0]'))
    assert isinstance(live.run(), Checkpoint)
    table = live.triggers.kept
    table.found['what was found'] = (None, set())
    table.follow()
    assert 'what was found' in table.found
    live.plan.structure.append((OPENED, 'a.use'))
    table.follow()
    assert 'what was found' not in table.found


def test_an_endpoint_that_a_read_declares_once_the_plan_is_made_is_named():
    live = machine(LATE_PROGRAM)
    record = live.run()
    assert record.failure is None
    assert [entry for entry in live.plan.structure if entry[0] == LATE] == [
        (LATE, ('yard.job#0.tank', 'inflow')),
        (LATE, ('yard.job#1.tank', 'inflow')),
    ]
