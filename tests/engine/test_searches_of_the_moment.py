"""A prediction whose contact cannot be the next moment is not searched again from now.

At the end of each moment, a prediction that gives a time up to the band of the next moment that the
run knows (`Run.limit`: a clock, a key time, a stage or the horizon) is searched again from now, in
the window to that moment (`Triggers._of_the_moment`): where a search places a crossing depends on
its window, and so each contact that the run acts on is placed by the search from the moment before
it. With no clock, the next moment that the run knows is the horizon. Then each prediction whose
contact is still to come was searched again at each moment, and n conditions whose contacts come one
after the other made a number of searches that grows as n squared.

A search from now places each change of a prediction at or after a bound that the prediction keeps
(`Triggers._due`): for a curve and for the exit of a comparison from its band, the walk gives it with
the change that it places, the crossing tolerance and the rounding of the read over the slope of the
difference before it (`locate.first_change`, `locate.spread`); for a line, the range of its root
(`Triggers._root_range`), which is the root where the root is exact (of the time, or of a store on
its line). So a prediction whose comparisons are lines and curves with the window of the search from
now (`Triggers._bounded`) is searched from now only where that bound can be in the band of the
earliest contact that the run holds after the searches from now (`Triggers._later`): only there can
its contact be the next moment. Where each root is exact (`Triggers._exactly`), the prediction gives
what its search from now gives, bit for bit, at each time before its contact; else, up to the band of
the earliest contact (triggers.py, "A prediction that need not be searched from now").

The programs: n tanks, each of which fills at 1 L/h from 0 L on the method of the run, and watches
one condition, which comes true at k h for the k-th tank: `t >= k h` (on the time) or
`this.water >= k L` (on a moving store). There is no clock, and the horizon is at n + 0.5 h. The
band of the k-th condition is 1e-9 times k, in h or in L. From k = 11 it lasts more than the crossing
tolerance (1e-8 h), and the condition comes true where its difference enters its band, at k less
1e-9 times k h (docs/language/numerics.md, "The band rule"). The entry of a line whose root is
exact is exact too (`Triggers._line_entry`): a search from each time before it, in a window that ends
at the same time, finds it, bit for bit.

- On the time, each condition is searched a number of times that does not depend on n, on each
  method.
- On a moving store, each condition is searched from now (the search of the moment) a number of
  times that does not depend on n, on each method. On the sparse integrator and on the moving
  declared solver the store moves on a curve, whose prediction is searched from now only where the
  bound of its change can be in the band of the earliest contact: so the number does not grow with n
  there either.
- On a moving store, each prediction is made again a number of times that does not depend on n: a
  prediction is made again only where the course of a set that it reads grows (`Way.course_of`). On
  the lines each tank left its bound 0 L, and its part is solved again at the next event of the
  lines, of any set (`Lines.stale`): that solve gives it the same line, and the course of its set
  holds (`Lines._reached`). A moment that touches nothing that a moving solver reads keeps the rest
  of its segment (`MovingDeclared.cut`, `MovingTransfers.outlasts`), and the course of its set holds.
  On the sparse integrator each step is a new curve of each set of its group: the test expects that
  failure.
- On a moving store, each condition is made again and searched, in all, a number of times that does
  not depend on n. On the sparse integrator each step is a new curve of each set of its group, and
  its prediction is made again there: the test expects that failure.
- Where what a condition reads changes, its prediction is made again: on the lines, where the part
  of a store that left its bound is solved again at the event of another store of its set, and on a
  moving solver, where it decides again with a store on its bound.
- Each program is the run that makes each prediction at each moment, bit for bit, and the checked
  run (`failures.FAST_PATHS_CHECKED`), which makes the search from now of each prediction that the
  run does not search again and compares it, bit for bit, gives the same record.
- A prediction on a curve that the run does not search again from now gives what that search gives
  up to the band of the earliest contact, and not past it: a checked run that compares all that it
  gives, as of exact roots, stops there.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import replace

import pytest

from napkin.core import expr as nodes
from napkin.engine import failures, run
from napkin.engine.failures import InternalFault
from napkin.engine.timeline import Plan, Run
from napkin.engine.timeline.plan import DECLARED, LINES, MOVING_DECLARED, SPARSE
from napkin.engine.timeline.triggers import Triggers
from napkin.model.compile import compile_text
from napkin.program.canonical import value_bytes
from napkin.program.config import METHODS
from tests.engine.test_kept_predictions import as_before

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}
SIZES = (8, 24)
TESTS = {'time': 't >= {k} h', 'store': 'this.water >= {k} L'}


def conditions(n, on, method):
    """The program of n tanks whose conditions are `on` the time or a store, on `method`; a declared
    solver gives the rate of the flow of each tank on the declared methods."""
    tanks = ''.join(
        f"""tank{k}:
    water: L = 0 L in [0,] scale 1 L
    fired: number = 0
    flow fill: SOURCE -> this.water
        request = 1 L/h
    full = event():
        when {TESTS[on].format(k=k)}:
            this.full.start()
        after 0 h:
            this.fired = 1
"""
        for k in range(1, n + 1)
    )
    source = f'scenario "Conditions one after the other"\n    horizon {n + 0.5} h\n{tanks}'
    if method in (DECLARED, MOVING_DECLARED):
        source += 'owner:\n' + ''.join(
            f"""    share{k} = solver:
        inputs:
            pipe = tank{k}.fill
        solve_for:
            pipe.actual_rate
"""
            for k in range(1, n + 1)
        )
    case = compile_text(source, UNITS)
    return case.program, replace(case.configuration, method=method)


def searched(program, configuration):
    """Each search of each condition (`Triggers._next`), by its text: all of them, and those of the
    moment (`Triggers._of_the_moment`); and the record and the methods of the ways of the run."""
    found, of_the_moment, inside = Counter(), Counter(), []
    search, moment = Triggers._next, Triggers._of_the_moment

    def counting(self, node, *args, **kwargs):
        found[nodes.text(node)] += 1
        if inside:
            of_the_moment[nodes.text(node)] += 1
        return search(self, node, *args, **kwargs)

    def marking(self, *args, **kwargs):
        inside.append(True)
        try:
            return moment(self, *args, **kwargs)
        finally:
            inside.pop()

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Triggers, '_next', counting)
        patch.setattr(Triggers, '_of_the_moment', marking)
        made = Run(Plan.of(program, configuration))
        record = made.run()
    return found, of_the_moment, record, {way.method for way in made.ways.instances}


def fired(record):
    return sorted(entry.t for entry in record.trace if entry.kind == 'fire')


def contacts(n, numerics):
    """Where the condition of the k-th tank comes true, for k = 1 ... n: where its difference enters
    its band, k less the comparison factor times k, where that is more than the crossing tolerance
    before k; else at k."""
    factor, crossing = numerics.comparison_factor, numerics.crossing
    return [k * (1 - factor) if k * factor > crossing else k for k in range(1, n + 1)]


def most(counts):
    return max(counts.values(), default=0)


def checked_runs(on, method, monkeypatch):
    """The records of the program of 24 conditions, 14 of which come true at their band entry: the
    run, the checked run, and the run that makes each prediction at each moment; and the searches of
    the first two."""
    program, configuration = conditions(SIZES[-1], on, method)
    found, _, record, _ = searched(program, configuration)
    with monkeypatch.context() as patch:
        patch.setattr(failures, 'FAST_PATHS_CHECKED', True, raising=False)
        again, _, checked, _ = searched(program, configuration)
    as_before(monkeypatch)
    return record, checked, run(program, configuration), found, again


@pytest.mark.parametrize('method', METHODS)
def test_a_condition_on_the_time_is_searched_a_number_of_times_that_does_not_grow_with_n(method):
    counts = []
    for n in SIZES:
        program, configuration = conditions(n, 'time', method)
        found, _, record, ways = searched(program, configuration)
        assert record.failure is None and ways == {method}
        assert fired(record) == pytest.approx(contacts(n, configuration.numerics), rel=1e-12)
        assert len(found) == n
        counts.append(most(found))
    assert counts[0] == counts[-1]


@pytest.mark.parametrize('method', METHODS)
def test_a_condition_on_a_store_is_searched_from_now_a_number_of_times_that_does_not_grow_with_n(method):
    counts = []
    for n in SIZES:
        program, configuration = conditions(n, 'store', method)
        found, of_the_moment, record, ways = searched(program, configuration)
        assert record.failure is None and ways == {method}
        # A curve, and a line whose root is not exact, place the entry to the crossing tolerance.
        expected = contacts(n, configuration.numerics)
        assert fired(record) == pytest.approx(expected, rel=0, abs=configuration.numerics.crossing)
        assert len(found) == n
        counts.append(most(of_the_moment))
    assert counts[0] == counts[-1]


@pytest.mark.parametrize('on', sorted(TESTS))
@pytest.mark.parametrize('method', METHODS)
def test_the_run_and_the_checked_run_are_the_run_that_makes_each_prediction_again(on, method, monkeypatch):
    record, checked, before, found, again = checked_runs(on, method, monkeypatch)
    assert record.failure is None
    assert value_bytes(checked) == value_bytes(record)
    assert value_bytes(before) == value_bytes(record)
    # On the time, the checked run makes the search from now of each prediction that the run does not
    # search again.
    assert on != 'time' or sum(again.values()) > sum(found.values())


def left_their_bound(program, configuration):
    """The stores of the lines that left their bound and whose parts the next event of the lines
    solves again (`Lines.stale`), where the run first predicts."""
    found, predict = [], Triggers.predict_all

    def predicting(self):
        if not found:
            found.append(
                sorted(
                    way.stores[s] for way in self.run.ways.instances if way.method == LINES for s in way.stale
                )
            )
        return predict(self)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Triggers, 'predict_all', predicting)
        assert run(program, configuration).failure is None
    return found[0]


NEW_CURVES = 'each step of the integrator is a new curve of each set of its group'


@pytest.mark.parametrize(
    'method',
    [
        pytest.param(method, marks=pytest.mark.xfail(strict=True, reason=NEW_CURVES))
        if method == SPARSE
        else method
        for method in METHODS
    ],
)
def test_a_prediction_on_a_store_is_made_again_a_number_of_times_that_does_not_grow_with_n(method):
    """Each prediction that the run makes of a condition (`Triggers._predicted`), not the searches of the
    moment: a prediction is made again only where what it read changed. On the moving declared solver
    the moments of the other tanks touch nothing that the solver of a tank reads, so the segment of the
    tank goes on through them and the prediction on its store holds."""
    counts = []
    for n in SIZES:
        made, predict = Counter(), Triggers._predicted

        def making(self, node, *args, **kwargs):
            made[nodes.text(node)] += 1
            return predict(self, node, *args, **kwargs)

        program, configuration = conditions(n, 'store', method)
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(Triggers, '_predicted', making)
            _, _, record, ways = searched(program, configuration)
        assert record.failure is None and ways == {method}
        expected = contacts(n, configuration.numerics)
        assert fired(record) == pytest.approx(expected, rel=0, abs=configuration.numerics.crossing)
        assert len(made) == n
        counts.append(most(made))
    assert counts[0] == counts[-1]


@pytest.mark.parametrize(
    'method',
    [
        pytest.param(method, marks=pytest.mark.xfail(strict=True, reason=NEW_CURVES))
        if method == SPARSE
        else method
        for method in METHODS
    ],
)
def test_a_condition_on_a_store_is_made_again_a_number_of_times_that_does_not_grow_with_n(method):
    """Each search of a condition, the search that the run keeps and the search of the moment: a
    prediction is made again only where what it read changed, and searched from now only where its
    contact can be the next moment. On the lines each tank left its bound 0 L, and its part is solved
    again at the next event of the lines: that solve gives the same line, and the course of its set
    holds."""
    counts = []
    for n in SIZES:
        program, configuration = conditions(n, 'store', method)
        if method == LINES:
            assert len(left_their_bound(program, configuration)) == n
        found, _, record, ways = searched(program, configuration)
        assert record.failure is None and ways == {method}
        # Where its difference enters its band (`contacts`), to the crossing tolerance on a curve.
        expected = contacts(n, configuration.numerics)
        assert fired(record) == pytest.approx(expected, rel=0, abs=configuration.numerics.crossing)
        assert len(found) == n
        counts.append(most(found))
    assert counts[0] == counts[-1]


# Two sets of one instance of the lines: `second.s` starts on its lower bound and fills from
# `second.u`, which empties at 2 h, when `first.r` empties too. The capacity of the outflow of `first.r`
# makes each moment of the lines solve whole parts (`Lines.closed`).
SOLVED_AGAIN = """scenario "A part solved again"
    horizon 4 h
first:
    r: L = 2 L in [0,]
        outflow.capacity = 5 L/h
    flow drain: this.r -> SINK
        request = 1 L/h
second:
    u: L = 2 L in [0,]
    s: L = 0 L in [0,]
    flow pass: this.u -> this.s
        request = 1 L/h
    full = event():
        when this.s >= 3 L:
            this.full.start()
"""
# A tank that a moving solver drains into another until it is empty at 2 h: the solver decides there
# again, with the tank on its bound.
DECIDED = """scenario "A decision of a moving solver"
    horizon 4 h
tank:
    water: L = 2 L in [0,]
    out: L = 0 L in [0,]
    flow drain: this.water -> this.out
        request = 1 L/h
    full = event():
        when this.out >= 3 L:
            this.full.start()
owner:
    share = solver:
        inputs:
            pipe = tank.drain
        solve_for:
            pipe.actual_rate
"""


@pytest.mark.parametrize(
    ('text', 'method', 'condition'),
    [(SOLVED_AGAIN, LINES, "second.s >= q(3, 'L')"), (DECIDED, MOVING_DECLARED, "tank.out >= q(3, 'L')")],
    ids=['lines', 'moving_declared'],
)
def test_where_what_a_condition_reads_changes_its_prediction_is_made_again(
    text, method, condition, monkeypatch
):
    """On the lines, the part of `second.s`, which left its bound, is solved again at 2 h, the event of
    `first.r`, where `second.u` meets its bound too: `pass` stops, and the line of `s` changes there. On
    the moving solver the tank meets its bound at 2 h, and the solver decides again there. The
    prediction is made again there, and each run is the run that makes each prediction at each moment,
    bit for bit, also in the checked run."""
    model = compile_text(text, UNITS)
    configuration = replace(model.configuration, method=method)
    if method == LINES:
        assert left_their_bound(model.program, configuration) == ['second.s']
    times = []
    search = Triggers._next

    def counting(self, node, *args, **kwargs):
        if nodes.text(node) == condition:
            times.append(self.run.now)
        return search(self, node, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Triggers, '_next', counting)
        record = run(model.program, configuration)
    assert record.failure is None and fired(record) == []
    assert 0.0 in times and any(t == pytest.approx(2.0) for t in times)
    with monkeypatch.context() as patch:
        patch.setattr(failures, 'FAST_PATHS_CHECKED', True, raising=False)
        assert value_bytes(run(model.program, configuration)) == value_bytes(record)
    as_before(monkeypatch)
    assert value_bytes(run(model.program, configuration)) == value_bytes(record)


def test_the_checked_run_refuses_a_prediction_on_a_curve_that_is_not_searched_again(monkeypatch):
    """A prediction on a curve that the run does not search from now gives what the search from now
    does not give past the band of the earliest contact: a checked run that compares all that it gives,
    as if its roots were exact, stops there."""
    program, configuration = conditions(8, 'store', SPARSE)
    monkeypatch.setattr(Triggers, '_exactly', lambda self, forecast: not forecast.volatile)
    monkeypatch.setattr(failures, 'FAST_PATHS_CHECKED', True, raising=False)
    failure = run(program, configuration).failure
    assert failure is not None and failure.detail('kind') == InternalFault.kind
