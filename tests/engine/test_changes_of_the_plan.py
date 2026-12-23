"""A change of the plan of a run makes again what it can make different, and nothing else.

A run keeps what it found until what it read changes: the prediction of each watched condition
(`Triggers.forecasts`, `tests/engine/test_kept_predictions.py`), what it found of the structure of
the conditions (`Triggers.kept`), and the last problem of a declared solver (`Former`). The plan of
the run is a part of what these read: the definition of each name that a condition reads, through
its formulas; the members of each dynamic collection that it reads; and the occurrences that own a
name that it reads, whose formulas freeze where they finish. The run names each change of its plan
(`RunPlan.structure`), and one rule says what a change reaches (`kept.reached`): a kept finding is
found again where a change since it was found reaches what it read, and at no other change.

The programs:

- `moments(n)`: a store `b` fills at 1 L/h. The `n` stages of `work`, one at each hour, start an
  occurrence of `job` (at each third hour) or of `ping` (at each other hour). A `ping` finishes where
  it starts, and its formula `own` freezes there. A `job` finishes one hour after it starts, and its
  formula `share` freezes there. Four conditions are watched: `t >= 1000 h` reads no collection;
  `count` of the occurrences of `job` reads their members; `sum` of the `share` of the occurrences of
  `job` reads their members and their formulas, and so does the formula `shared`, which a fourth
  condition reads. Each moment changes the plan, and no condition reads `ping`.
- `kind(name)`: a store `b` fills at 1 L/h, and the stage of `work` at 2 h changes one thing: a
  definition of a value (`defined`); a capacity of a flow that was there before, which an occurrence
  opens (`opened`); an endpoint that a read declares late, of the tank of an occurrence that starts
  (`late`); the allocation of an endpoint (`ranked`); a store that starts to move (`moves`); the flows of
  an endpoint, which the flow of an occurrence joins (`joined`); the scales of the values of an
  occurrence that starts (`scaled`); a value that `elapsed` reads (`changed`); a
  distribution that a `.mean` reads (`described`); and an input of a declared solver, whose result a
  condition reads (`result`). The last three change a value, not the plan. Two conditions read nothing
  that the change changes (`t >= 1000 h` and `b >= 1000 L`), and one condition reads what it changes.

Each program runs three ways: keeping its predictions, making each prediction again at each moment
(as the run did before A1), and with the checked run (`failures.FAST_PATHS_CHECKED`), which makes each
kept prediction again and stops with an `InternalFault` where the two differ.
"""

from collections import Counter, defaultdict
from itertools import pairwise

import pytest

from napkin.core import expr as nodes
from napkin.engine import failures
from napkin.engine.timeline import Plan, Run, dumps, loads, resume
from napkin.engine.timeline.declared import _DeclaredSolver
from napkin.engine.timeline.former import Former
from napkin.engine.timeline.plan import (
    DEFINED,
    FINISHED,
    LATE,
    MEMBERS,
    MOVES,
    OPENED,
    RANKED,
    SCALED,
)
from napkin.engine.timeline.triggers import Triggers
from napkin.model.compile import compile_text
from napkin.program.canonical import value_bytes
from napkin.program.checkpoint import Checkpoint
from tests.engine.test_checkpoints import in_a_fresh_process, stages
from tests.engine.test_kept_predictions import as_before
from tests.engine.test_run_scans import flags, solving, way_of

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}


def moments(n):
    """The program of `n` stages (see the module); `n` is a multiple of 3."""
    stages_ = ''.join(
        f'        after 1 h:\n            this.{"job" if k % 3 == 0 else "ping"}.start()\n'
        for k in range(1, n + 1)
    )
    return f"""scenario "Occurrences that a condition does not read"
    horizon {n + 2} h
yard:
    a: L = 1000 L in [0,]
    b: L = 0 L in [0,]
    flow ab: this.a -> this.b
        request = 1 L/h
    shared = formula(sum(this.job.occurrences.share))
    ping = event():
        own = formula(2 * this.b)
        after 0 h
    job = event():
        share = formula(this.b)
        after 1 h
    late = event():
        when t >= 1000 h:
            this.late.start()
    crowd = event():
        when count(this.job.occurrences) >= 1000:
            this.crowd.start()
    sharing = event():
        when sum(this.job.occurrences.share) >= 1000 L:
            this.sharing.start()
    held = event():
        when this.shared >= 1000 L:
            this.held.start()
    work = event():
{stages_}yard.work.start()
"""


TIME = "t >= q(1000, 'h')"
COUNT = 'yard|count(this.job.occurrences) >= 1000'
SUM = "yard|sum(this.job.occurrences.share) >= q(1000, 'L')"
SHARED = "yard.shared >= q(1000, 'L')"
FULL = "yard.b >= q(1000, 'L')"

TEMPLATE = """scenario "A change of the plan"
    horizon 6 h
TOP
yard:
    a: L = 100 L in [0,]
    b: L = 0 L in [0,]
    seen: L = 0 L
    flow ab: this.a -> this.b
        request = 1 L/h
    late = event():
        when t >= 1000 h:
            this.late.start()
    full = event():
        when this.b >= 1000 L:
            this.full.start()
EXTRA
    work = event():
        after 1 h:
            this.seen = 1 L
        after 1 h:
            CHANGE
        after 1 h:
            this.seen = 2 L
yard.work.start()
SETUP
"""
# Each kind: (what the program declares before `yard`, what `yard` declares more, the change at 2 h,
# what the setup does more, the kinds of the changes of the plan at 2 h, the condition that reads
# what the change changes).
KINDS = {
    'defined': (
        '',
        """    shown = formula(this.b)
    showing = event():
        when this.shown >= 1000 L:
            this.showing.start()""",
        'this.shown = formula(2 * this.b)',
        '',
        {DEFINED},
        "yard.shown >= q(1000, 'L')",
    ),
    'opened': (
        """Site:
    water: L = 100 L in [0,]
    got: L = 0 L in [0,]
    flow use: this.water -> this.got
        request = 10 L/h
site: Site""",
        """    cap = event(target: Site):
        after 0 h:
            target.use.capacity = 5 L/h
    getting = event():
        when site.got >= 1000 L:
            this.getting.start()""",
        'this.cap.start(site)',
        '',
        {OPENED, MEMBERS, FINISHED},
        "site.got >= q(1000, 'L')",
    ),
    'late': (
        '',
        """    job = event():
        tank: L = 20 L
        flow first: tank -> SINK
            request = 2 L/h
        after 100 h
    total = formula(sum(this.job.occurrences.tank.inflow.actual_rate))
    summed = event():
        when this.total > 1 L/h:
            this.summed.start()""",
        'this.job.start()',
        'yard.job.start()',
        {LATE, MEMBERS, MOVES},
        "yard.total > q(1, 'L/h')",
    ),
    'ranked': (
        '',
        """    water: L = 20 L in [0 L,]
        outflow.capacity = 3 L/h
        outflow.allocation = priority(this.second)
    flow first: this.water -> SINK
        request = 2 L/h
    flow second: this.water -> SINK
        request = 4 L/h
    low = event():
        when this.water <= 1 L:
            this.low.start()""",
        'this.water.outflow.allocation = priority(this.first)',
        '',
        {RANKED},
        "yard.water <= q(1, 'L')",
    ),
    'moves': (
        '',
        """    c: L = 50 L in [0,]
    drain = event():
        flow out: this.c -> SINK
            request = 1 L/h
        after 100 h
    empty = event():
        when this.c <= 1 L:
            this.empty.start()""",
        'this.drain.start()',
        '',
        {MOVES, MEMBERS},
        "yard.c <= q(1, 'L')",
    ),
    'joined': (
        '',
        """    c: L = 50 L in [0,]
    drain = event():
        flow out: this.c -> SINK
            request = 1 L/h
        after 100 h
    crowd = event():
        when this.b >= 1000 L * count(this.c.outflow.flows) + 1000 L:
            this.crowd.start()""",
        'this.drain.start()',
        '',
        {MOVES, MEMBERS},
        "yard.b >= q(1000, 'L') * yard|count(this.c.outflow.flows) + q(1000, 'L')",
    ),
    'scaled': (
        '',
        """    batch = event():
        level: L = 1 L scale 5 L
        after 100 h
    heavy = event():
        when sum(this.batch.occurrences.level) >= 1000 L:
            this.heavy.start()""",
        'this.batch.start()',
        '',
        {SCALED, MEMBERS},
        "yard|sum(this.batch.occurrences.level) >= q(1000, 'L')",
    ),
    'changed': (
        '',
        """    x: L = 0 L
    old = event():
        when elapsed(this.x) >= 1000 h:
            this.old.start()""",
        'this.x = 5 L',
        '',
        set(),
        "t - yard.x|changed >= q(1000, 'h')",
    ),
    'described': (
        '',
        """    demand_of = uniform(1 L, 3 L)
    typical = event():
        when this.b >= 100 * this.demand_of.mean:
            this.typical.start()""",
        'this.demand_of = uniform(10 L, 20 L)',
        '',
        set(),
        'yard.b >= 100 * yard.demand_of.mean',
    ),
    'result': (
        '',
        """    staff_hours: h = 100 h
    staffing = solver:
        inputs:
            available = this.staff_hours
        solve_for:
            care: h in [0 h, available]
        objective:
            maximize(care)
    busy = event():
        when this.b >= this.staffing.care * 1 L/h:
            this.busy.start()""",
        'this.staff_hours = 120 h',
        '',
        set(),
        "yard.b >= yard.staffing.care * q(1, 'L/h')",
    ),
}


def kind(name):
    top, extra, change, setup, _, _ = KINDS[name]
    return (
        TEMPLATE.replace('TOP', top).replace('EXTRA', extra).replace('CHANGE', change).replace('SETUP', setup)
    )


PROGRAMS = {'moments': moments(6), **{name: kind(name) for name in KINDS}}


def machine(text, *breakpoints):
    model = compile_text(text, UNITS)
    return Run(Plan.of(model.program, model.configuration), breakpoints)


def test_literal_comparisons_follow_definition_changes_undo_and_restore():
    plan = machine(kind('defined')).plan
    name = 'yard.shown'
    node = nodes.ref(name)
    literal = plan.units.comparisons.literal_value
    assert literal(node) is None  # reads yard.b
    before = plan.savepoint((name,), ())
    plan.define(name, nodes.const(3), 1, 0)
    assert literal(node) == 3
    saved = dict(plan.run_state())
    plan.take_back(before)
    assert literal(node) is None and name not in plan.defined

    other = machine(kind('defined')).plan
    assert other.units.comparisons.literal_value(node) is None
    other.load_run_state(saved)
    assert other.units.comparisons.literal_value(node) == 3
    assert other.version == 1 and other.structure.count((DEFINED, None)) == 1


def searched(text):
    """Each search of the next contact of a condition (`Triggers._next`), as the time of each, by the
    text of the condition; the kinds of the changes of the plan of the run (`RunPlan.structure`) that
    each moment made, by its time: those named after the predictions of the moment before and up to
    its own; and the record."""
    found, marks = defaultdict(list), {}
    search, predict = Triggers._next, Triggers.predict_all

    def counting(self, node, *args, **kwargs):
        found[nodes.text(node)].append(self.run.now)
        return search(self, node, *args, **kwargs)

    def predicting(self):
        marks.setdefault(self.run.now, len(self.run.plan.structure))
        return predict(self)

    live = machine(text)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Triggers, '_next', counting)
        patch.setattr(Triggers, 'predict_all', predicting)
        record = live.run()
    times, structure = sorted(marks), live.plan.structure
    changes = {
        then: {what for what, _ in structure[marks[before] : marks[then]]} for before, then in pairwise(times)
    }
    return found, changes, record


@pytest.mark.parametrize('n', [6, 18])
def test_a_condition_that_reads_no_occurrence_is_searched_once_whatever_the_number_of_moments(n):
    found, changes, record = searched(moments(n))
    assert record.failure is None
    starts = [float(k) for k in range(3, n + 1, 3)]
    finishes = [k + 1 for k in starts]
    # Each stage starts an occurrence, and each `ping` and each `job` finishes.
    assert all(MEMBERS in changes[float(k)] for k in range(1, n + 1))
    assert all(FINISHED in changes[float(k)] for k in range(1, n + 2) if k % 3)
    assert found[TIME] == [0]
    # The count of the occurrences of `job` at the start and where one starts: its members change.
    assert found[COUNT] == [0, *starts]
    # The sum of their shares, and the formula that reads it, also where one finishes: its share
    # freezes. A `ping` that finishes, whose formula freezes, makes none again.
    assert found[SUM] == found[SHARED] == sorted([0, *starts, *finishes])


@pytest.mark.parametrize('name', sorted(KINDS))
def test_a_change_makes_again_the_predictions_that_read_what_it_changed_and_no_other(name):
    *_, kinds, reads = KINDS[name]
    found, changes, record = searched(kind(name))
    assert record.failure is None
    assert changes[2.0] == kinds  # what the change at 2 h changed of the plan
    assert found[reads] == [0, 2]
    assert found[TIME] == [0]
    # In `opened`, one instance of the ways holds the lines of the sets of `site` and of `yard`: the set
    # of the flow whose capacity opened is made again, and the course of the set of `yard` holds
    # (`Way.course_of`, `tests/engine/test_sets_of_one_instance.py`).
    assert found[FULL] == [0]


@pytest.mark.parametrize('name', sorted(PROGRAMS))
def test_the_run_that_keeps_its_predictions_is_the_run_that_makes_each_again(name, monkeypatch):
    text = PROGRAMS[name]
    kept = machine(text).run()
    assert kept.failure is None
    monkeypatch.setattr(failures, 'FAST_PATHS_CHECKED', True, raising=False)
    checked = machine(text).run()
    assert checked.failure is None and value_bytes(checked) == value_bytes(kept)
    monkeypatch.setattr(failures, 'FAST_PATHS_CHECKED', False, raising=False)
    as_before(monkeypatch)
    assert value_bytes(machine(text).run()) == value_bytes(kept)


def test_a_run_that_stops_at_each_moment_and_resumes_is_the_run_straight_through_bit_for_bit(tmp_path):
    """A checkpoint holds each kept prediction, and a run that resumes finds again what each read of
    the plan (`Triggers.load`): it keeps what the run that did not stop keeps."""
    n = 6
    model = compile_text(moments(n), UNITS)
    straight = machine(moments(n)).run()
    made = machine(moments(n), *stages('yard.work', n))
    found, stops = made.run(), []
    while isinstance(found, Checkpoint):
        stops.append(found)
        found = made.resume()
    assert len(stops) == n
    assert value_bytes(found) == value_bytes(straight)
    expected = [*stops[1:], found]
    for stop, then in zip(stops, expected, strict=True):
        again = resume(model.program, loads(dumps(stop)))
        if isinstance(then, Checkpoint):
            assert dumps(again) == dumps(then)
        else:
            assert value_bytes(again) == value_bytes(then)
    for then, fresh in zip(expected, in_a_fresh_process(model.program, stops, tmp_path), strict=True):
        if isinstance(then, Checkpoint):
            assert dumps(fresh) == dumps(then)
        else:
            assert value_bytes(fresh) == value_bytes(then)


def test_a_resumed_run_keeps_the_predictions_of_its_checkpoint():
    n = 6
    model = compile_text(moments(n), UNITS)
    made = machine(moments(n), *stages('yard.work', 2))
    stop = made.run()
    assert isinstance(stop, Checkpoint)
    found = defaultdict(list)
    search = Triggers._next

    def counting(self, node, *args, **kwargs):
        found[nodes.text(node)].append(self.run.now)
        return search(self, node, *args, **kwargs)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Triggers, '_next', counting)
        again = Run.restored(Plan.of(model.program, model.configuration), loads(dumps(stop)))
        record = again.resume()
        while isinstance(record, Checkpoint):
            record = again.resume()
    assert record.failure is None
    assert found[TIME] == []  # the prediction of the checkpoint holds to the horizon
    assert found[COUNT] == [3.0, 6.0]


def test_a_problem_of_a_solver_holds_through_the_changes_of_the_plan_that_it_does_not_read(monkeypatch):
    """The last problem of a declared solver (`Former.same`): a change of the members of a collection
    that it did not read, a store that starts to move, the scales of new values and a finish of an
    occurrence leave it as it was; a definition of a value forms it again."""
    formed = Counter()
    problem, asked = Former.problem, _DeclaredSolver._formed

    def counted(self, *args):
        formed['formed'] += 1
        return problem(self, *args)

    def counted_asked(self, *args):
        formed['asked'] += 1
        return asked(self, *args)

    monkeypatch.setattr(Former, 'problem', counted)
    monkeypatch.setattr(_DeclaredSolver, '_formed', counted_asked)
    live = solving()
    assert live.run().failure is None
    way = way_of(live)
    low, high = flags(way)
    first = way._formed(0.25, low, high)
    formed.clear()
    structure = live.plan.structure
    for change in [
        (MEMBERS, ('occurrences', 'nobody', 'nothing')),
        (MOVES, 'nobody.water'),
        (SCALED, ('nobody.water',)),
        (FINISHED, 'nobody.nothing#0'),
    ]:
        structure.append(change)
        assert way._formed(0.25, low, high) is first
    assert formed == {'asked': 4}
    structure.append((DEFINED, 'nobody.water'))
    assert way._formed(0.25, low, high) is not first
    assert formed == {'asked': 5, 'formed': 1}
