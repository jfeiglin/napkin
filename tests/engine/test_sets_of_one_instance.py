"""A prediction holds through a change of another set of its instance of the ways.

One instance of the ways can hold the lines of several connected sets: the family and the lines run
the sets of one level that a build makes in one instance (`Way.gathers`), and the sets that integrate
together run in one instance of the sparse integrator. A prediction keeps the course of each set that
it read (`Way.course_of`), and the window of its search ends at the next event of each set that it
reads (`Way.peek_of`). So a set that is made again, and an event of a set, make again the predictions
that read that set, and no other.

The program: the set of `site` (a flow `use` from `water` to `got`, whose request reads `rate`) and
the set of `yard` (a flow `ab` from `a` to `b`) run in one instance. A condition watches
`yard.b >= 1000 L`, which no change of `site` reaches. Three changes of `site`:

- `made`: a stage at 2 h writes `site.rate`, which the set of `site` reads: it is made again there;
- `moment`: `site.water` reaches its bound at 3 h, and a condition reads `site.got`: the event is a
  moment, and it makes the set of `site` again;
- `event`: `site.water` reaches its bound at 3 h, and no condition reads what changes: the event
  settles in its instance.

On the family and on the lines the prediction on `yard` is made one time. Where the flow of `yard`
reads the actual rate of `use` (`READING`), the set of `yard` reads the set of `site` (a build makes
it at the next level, in another instance), and each change makes the prediction on `yard` again. The flow of `yard` on the sparse integrator reads the actual rate of `use`, which moves: the two sets integrate together, in one
instance. They are made again together, and each step of the integrator moves both, so a change of
one is a change of the other there.

Each program runs three ways: keeping its predictions, making each prediction again at each moment
(as the run did before A1), and with the checked run (`failures.FAST_PATHS_CHECKED`), which makes each
kept prediction again and stops with an `InternalFault` where the two differ.
"""

from collections import defaultdict
from dataclasses import replace

import pytest

from napkin.core import expr as nodes
from napkin.engine import failures
from napkin.engine.timeline import Plan, Run, dumps, loads
from napkin.engine.timeline.plan import FAMILY, LINES, SPARSE
from napkin.engine.timeline.triggers import Triggers
from napkin.model.compile import compile_text
from napkin.program.canonical import value_bytes
from napkin.program.checkpoint import Breakpoint, Checkpoint
from tests.engine.test_kept_predictions import as_before

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}

TEXT = """scenario "Two sets in one instance"
    horizon 6 h
site:
    rate: L/h = 10 L/h
    water: L = WATER in [0,]
    got: L = START in [0,]
    flow use: this.water -> this.got
        request = REQUEST
yard:
    a: L = 100 L in [0,]
    b: L = START in [0,]
    seen: L = 0 L
    flow ab: this.a -> this.b
        request = YARD
    full = event():
        when this.b >= 1000 L:
            this.full.start()
WATCHING    work = event():
        after 2 h:
            CHANGE
yard.work.start()
"""
# The method of the sets, the request of `use`, the request of `ab` and the method that the
# configuration forces (None: the plan chooses it).
METHODS = {
    FAMILY: ('formula(this.rate)', '1 L/h', None),
    LINES: ('formula(this.rate)', '1 L/h', LINES),
    SPARSE: ('formula(this.rate * sqrt(this.water / 100 L))', 'formula(site.use.actual_rate / 10)', None),
}
GETTING = """    getting = event():
        when site.got >= 1000 L:
            this.getting.start()
"""
# Each change: the water of `site`, the stage at 2 h, the condition on `site`, the time of the change.
CHANGES = {
    'made': ('100 L', 'site.rate = 5 L/h', GETTING, 2.0),
    'moment': ('30 L', 'this.seen = 1 L', GETTING, 3.0),
    'event': ('30 L', 'this.seen = 1 L', '', 3.0),
}
YARD, SITE = "yard.b >= q(1000, 'L')", "site.got >= q(1000, 'L')"
# A request of `ab` that reads the set of `site`.
READING = 'formula(site.use.actual_rate / 10)'


def program(method, change, start='1 L', reading=None):
    """The program of a method and a change; `start` is the value of `site.got` and of `yard.b` at
    the start, and `reading` the request of `ab` in place of that of the method."""
    request, yard, forced = METHODS[method]
    yard = yard if reading is None else reading
    water, stage, watching, _ = CHANGES[change]
    text = TEXT.replace('REQUEST', request).replace('YARD', yard).replace('WATER', water)
    text = text.replace('START', start)
    model = compile_text(text.replace('CHANGE', stage).replace('WATCHING', watching), UNITS)
    configuration = model.configuration
    if forced is not None:
        configuration = replace(configuration, method=forced)
    return model.program, configuration


def machine(method, change, *breakpoints, start='1 L', reading=None):
    made, configuration = program(method, change, start, reading)
    return Run(Plan.of(made, configuration), breakpoints)


def searched(live, resumed=False):
    """Each search of the next contact of a condition (`Triggers._next`), as its time, by the text of
    the condition; the sets of `yard` and of `site` with their instances where the run first predicts
    (`Triggers.predict_all`); and the record of the run (`resumed`: of a run that a checkpoint made
    again)."""
    found, first = defaultdict(list), []
    search, predict = Triggers._next, Triggers.predict_all

    def counting(self, node, *args, **kwargs):
        found[nodes.text(node)].append(self.run.now)
        return search(self, node, *args, **kwargs)

    def predicting(self):
        if not first:
            ways = self.run.ways
            first.extend(ways.sets[ways.set_of[store]] for store in ('yard.b', 'site.got'))
        return predict(self)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Triggers, '_next', counting)
        patch.setattr(Triggers, 'predict_all', predicting)
        record = live.resume() if resumed else live.run()
        while isinstance(record, Checkpoint):
            record = live.resume()
    return found, first, record


@pytest.mark.parametrize('change', sorted(CHANGES))
@pytest.mark.parametrize('method', [FAMILY, LINES])
def test_a_change_of_another_set_of_the_instance_keeps_the_prediction(method, change):
    found, ((yard, held), (site, holder)), record = searched(machine(method, change))
    assert record.failure is None
    assert held is holder and held.method == yard.way == site.way == method  # one instance of the method
    assert found[YARD] == [0]
    if CHANGES[change][2]:
        assert found[SITE] == [0, CHANGES[change][3]]  # its set is made again there


@pytest.mark.parametrize('change', sorted(CHANGES))
@pytest.mark.parametrize('method', [FAMILY, LINES])
def test_a_change_of_a_set_that_the_prediction_reads_makes_it_again(method, change, monkeypatch):
    found, _, record = searched(machine(method, change, reading=READING))
    assert record.failure is None
    assert found[YARD] == [0, CHANGES[change][3]]
    monkeypatch.setattr(failures, 'FAST_PATHS_CHECKED', True, raising=False)
    checked = machine(method, change, reading=READING).run()
    assert checked.failure is None and value_bytes(checked) == value_bytes(record)
    monkeypatch.setattr(failures, 'FAST_PATHS_CHECKED', False, raising=False)
    as_before(monkeypatch)
    assert value_bytes(machine(method, change, reading=READING).run()) == value_bytes(record)


@pytest.mark.parametrize('method', [FAMILY, LINES])
@pytest.mark.parametrize('change', ['moment', 'event'])
def test_a_store_that_left_a_bound_keeps_its_prediction_through_an_event_of_another_set(method, change):
    """`yard.b` starts on its lower bound, and fills. On the lines, a store that left a bound has its
    part solved again at the next event of the lines, of any set (`Lines.stale`): here the event of
    `site` at 3 h. That solve gives `yard.b` the same line, so the course of its set holds, and the next
    event of its set is the next event of its own lines (`Lines.peek_of`). The family solves each row by
    itself."""
    found, _, record = searched(machine(method, change, start='0 L'))
    assert record.failure is None
    assert found[YARD] == [0]


@pytest.mark.parametrize('change', sorted(CHANGES))
def test_the_sets_that_integrate_together_change_together(change):
    found, ((_, held), (_, holder)), record = searched(machine(SPARSE, change))
    assert record.failure is None
    assert held is holder and held.method == SPARSE
    # Each step of the integrator moves both sets: a prediction on one is made again at each step.
    assert len(found[YARD]) > 2
    if CHANGES[change][2]:
        assert found[SITE] == found[YARD]


def test_the_sets_that_integrate_together_are_made_again_together():
    live = machine(SPARSE, 'made')
    found, _, record = searched(live)
    assert record.failure is None
    keys = {store: live.ways.set_of[store] for store in ('yard.b', 'site.got')}
    assert keys['yard.b'] != keys['site.got'] and min(keys.values()) >= 2  # both made again at 2 h
    assert 2.0 in found[YARD] and 2.0 in found[SITE]


@pytest.mark.parametrize('start', ['0 L', '1 L'])
@pytest.mark.parametrize('change', sorted(CHANGES))
@pytest.mark.parametrize('method', sorted(METHODS))
def test_the_run_that_keeps_its_predictions_is_the_run_that_makes_each_again(
    method, change, start, monkeypatch
):
    kept = machine(method, change, start=start).run()
    assert kept.failure is None
    monkeypatch.setattr(failures, 'FAST_PATHS_CHECKED', True, raising=False)
    checked = machine(method, change, start=start).run()
    assert checked.failure is None and value_bytes(checked) == value_bytes(kept)
    monkeypatch.setattr(failures, 'FAST_PATHS_CHECKED', False, raising=False)
    as_before(monkeypatch)
    assert value_bytes(machine(method, change, start=start).run()) == value_bytes(kept)


@pytest.mark.parametrize('change', sorted(CHANGES))
@pytest.mark.parametrize('method', [FAMILY, LINES])
def test_a_resumed_run_keeps_the_prediction_on_the_other_set(method, change):
    """A checkpoint holds the course of each set of an instance (`Way.course`): the run that resumes
    from a stop at the stage keeps the prediction of the checkpoint, and is the run straight through."""
    straight = machine(method, change).run()
    stop = machine(method, change, Breakpoint('yard.work.step[0]')).run()
    assert isinstance(stop, Checkpoint)
    made, configuration = program(method, change)
    found, _, record = searched(Run.restored(Plan.of(made, configuration), loads(dumps(stop))), resumed=True)
    assert found[YARD] == []
    assert value_bytes(record) == value_bytes(straight)
