"""A prediction whose contact cannot be the next moment is not searched again from now.

At the end of each moment, a prediction that gives a time up to the band of the next moment that the
run knows (`Run.limit`: a clock, a key time, a stage or the horizon) is searched again from now, in
the window to that moment (`Triggers._of_the_moment`): where a search places a crossing depends on
its window, and so each contact that the run acts on is placed by the search from the moment before
it. With no clock, the next moment that the run knows is the horizon. Then each prediction whose
contact is still to come was searched again at each moment, and n conditions whose contacts come one
after the other made a number of searches that grows as n squared.

A prediction whose comparisons are lines with exact roots (`Triggers._exactly`: of the time, or of a
store on its line) gives what its search from now gives, bit for bit, at each time before its
contact (triggers.py, "A prediction of exact roots"). So it is searched from now only where its
contact can be the next moment: in the band of the earliest contact that the run holds after the
searches from now (`Triggers._later`). Two searches of a curve can place one crossing more than the
time tolerance apart, and no tolerance of the engine bounds that distance: a prediction on a curve
is searched from now as before.

The programs: n tanks, each of which fills at 1 L/h from 0 L on the method of the run, and watches
one condition, which comes true at k h for the k-th tank: `t >= k h` (on the time) or
`this.water >= k L` (on a moving store). There is no clock, and the horizon is at n + 0.5 h.

- On the time, each condition is searched a number of times that does not depend on n, on each
  method.
- On a moving store, each condition is searched from now (the search of the moment) a number of
  times that does not depend on n, on each method. Where a moment changes the course of the set
  that a condition reads (`Way.course_of`: on the lines, each tank left its bound 0 L, and a set
  that leaves grows the course of each set that has a store that left a bound, `Lines._reached`;
  a moving solver changes its course at each moment), its prediction is made again at each moment,
  which is no search of the moment. On the sparse integrator the store moves on a curve, and the
  search of the moment stays, so the number grows with n: the test expects that failure.
- Each program is the run that makes each prediction at each moment, bit for bit, and the checked
  run (`failures.FAST_PATHS_CHECKED`), which makes the search from now of each prediction that the
  run does not search again and compares it, bit for bit, gives the same record.
- A prediction on a curve that the run would not search again from now gives what that search does
  not give, and the checked run stops there.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import replace

import pytest

from napkin.core import expr as nodes
from napkin.engine import failures, run
from napkin.engine.failures import InternalFault
from napkin.engine.timeline import Plan, Run
from napkin.engine.timeline.plan import DECLARED, MOVING_DECLARED, SPARSE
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


def most(counts):
    return max(counts.values(), default=0)


def checked_runs(on, method, monkeypatch):
    """The records of the program of 8 conditions: the run, the checked run, and the run that makes
    each prediction at each moment; and the searches of the first two."""
    program, configuration = conditions(8, on, method)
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
        found, _, record, ways = searched(*conditions(n, 'time', method))
        assert record.failure is None and ways == {method}
        assert fired(record) == pytest.approx(list(range(1, n + 1)), rel=1e-12)
        assert len(found) == n
        counts.append(most(found))
    assert counts[0] == counts[-1]


@pytest.mark.parametrize(
    'method',
    [
        pytest.param(
            method,
            marks=pytest.mark.xfail(
                strict=True,
                reason='a curve: two searches can place one crossing more than the time tolerance apart',
            ),
        )
        if method == SPARSE
        else method
        for method in METHODS
    ],
)
def test_a_condition_on_a_store_is_searched_from_now_a_number_of_times_that_does_not_grow_with_n(method):
    counts = []
    for n in SIZES:
        found, of_the_moment, record, ways = searched(*conditions(n, 'store', method))
        assert record.failure is None and ways == {method}
        assert fired(record) == pytest.approx(list(range(1, n + 1)), rel=1e-9)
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


def test_the_checked_run_refuses_a_prediction_on_a_curve_that_is_not_searched_again(monkeypatch):
    """A prediction on a curve that the run does not search from now (as if its roots were exact)
    gives what the search from now does not give, bit for bit: the checked run stops there."""
    program, configuration = conditions(8, 'store', SPARSE)
    monkeypatch.setattr(Triggers, '_exactly', lambda self, forecast: not forecast.volatile)
    monkeypatch.setattr(failures, 'FAST_PATHS_CHECKED', True, raising=False)
    failure = run(program, configuration).failure
    assert failure is not None and failure.detail('kind') == InternalFault.kind
