"""A moment that touches nothing that a moving declared solver reads keeps the rest of its segment.

The two methods that move follow one rule (`MovingTransfers.outlasts`): a moment leaves the next step
or segment of a way as it is where the step or segment goes on past the band of the moment and no
contact of the way is due in that band. The sparse integrator keeps the rest of its step there
(`Sparse.cut`, tests/engine/test_sparse_prefix.py). The moving declared solver keeps the rest of its
segment there too (`MovingDeclared.cut`): the moment books and records the segment through its time,
before its stages, and the stores stand at their levels on the segment. No new curve starts at the
moment, so the course of the set holds and a prediction on its stores is kept. A moment that changes
what the solver reads builds its set again (`Moment._region`), and the next segment starts there.

The program: a tank and a pond, each drained by its own solver on the moving declared method, in
proportion to its water. Two alarms of the tank, at 90 L and at 70 L, add to the count of alarms of
the tank, which the pond does not read: the first at once, in a later round of its moment, and the
second 0.1 h later, in the opening stages of a moment of its own, which the run did not know where the
pond made its segment. Or the first alarm opens the valve of the pond, which the drain of the pond
reads. The pond watches a condition that does not come true before the horizon. Or
the pond drains at a constant rate: the problem of its solver reads nothing that moves.

- Where the alarms touch nothing of the pond, the pond integrates one segment, and its prediction is
  made once. A stop at the stage of an alarm holds the rest of that segment as plain data (`kept`), and
  the run that resumes there, in place or from the checkpoint, gives the record of the run that did not
  stop, bit for bit.
- Where the first alarm writes the valve of the pond, the next segment of the pond starts there, and its
  prediction is made again there. The second alarm keeps that segment.
- Each program is the run that makes each prediction at each moment, bit for bit, and the checked
  run (`failures.FAST_PATHS_CHECKED`) gives the same record.
"""

import math
from dataclasses import replace

import pytest

from napkin.core import expr as nodes
from napkin.engine import failures, run
from napkin.engine.timeline import Plan, Run, dumps, loads
from napkin.engine.timeline.declared import MovingDeclared
from napkin.engine.timeline.plan import MOVING_DECLARED
from napkin.engine.timeline.triggers import Triggers
from napkin.model.compile import compile_text
from napkin.program.canonical import value_bytes
from napkin.program.checkpoint import Breakpoint
from tests.engine.resume_parity import assert_resume_parity
from tests.engine.test_kept_predictions import as_before
from tests.engine.test_sparse_prefix import plain

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}
WRITES = {'count': 'this.alarms = 1', 'valve': 'pond.valve = 2'}
DRY = "pond.water <= q(1, 'L')"


def pond_beside_a_tank(write, drain='curve'):
    """The tank holds 100 e^(-t/5) L and the pond 50 e^(-t/2) L until a write of the valve: the alarms
    start at 5 ln(10/9) h and 5 ln(10/7) h, and the pond is dry after the horizon. The first alarm
    writes the count of alarms of the tank, or the valve of the pond (`write`), at once; the second
    writes the count 0.1 h after it starts. With the `held` drain,
    the pond drains at 10 L/h: the problem of its solver reads nothing that moves, and its stores are
    recorded on lines from the levels at which the segment opens (`Segment.openings`)."""
    request = 'formula(this.water * this.valve / 2 h)' if drain == 'curve' else '10 L/h'
    text = f"""scenario "A pond beside a tank"
    horizon 3 h
tank:
    water: L = 100 L in [0,]
    alarms: number = 0
    flow drain: this.water -> SINK
        request = formula(this.water / 5 h)
    low = event():
        when this.water <= 90 L:
            this.low.start()
        after 0 h:
            {WRITES[write]}
    lower = event():
        when this.water <= 70 L:
            this.lower.start()
        after 0.1 h:
            this.alarms = 2
pond:
    water: L = 50 L in [0,]
    valve: number = 1
    flow drain: this.water -> SINK
        request = {request}
    dry = event():
        when this.water <= 1 L:
            this.dry.start()
owner:
    tap = solver:
        inputs:
            pipe = tank.drain
        solve_for:
            pipe.actual_rate
    sink = solver:
        inputs:
            pipe = pond.drain
        solve_for:
            pipe.actual_rate
"""
    case = compile_text(text, UNITS)
    return case.program, replace(case.configuration, method=MOVING_DECLARED)


def alarm_times(record):
    return sorted(entry.t for entry in record.trace if entry.kind == 'fire')


def watched(program, configuration):
    """The record of a run, the times at which each segment of the pond starts (`MovingDeclared._next`)
    and the times at which the condition of the pond is searched (`Triggers._next`)."""
    starts, searches = [], []
    integrate, search = MovingDeclared._next, Triggers._next

    def integrating(self, until):
        if 'pond.water' in self.stores:
            starts.append(self.t)
        return integrate(self, until)

    def searching(self, node, *args, **kwargs):
        if nodes.text(node) == DRY:
            searches.append(self.run.now)
        return search(self, node, *args, **kwargs)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(MovingDeclared, '_next', integrating)
        patch.setattr(Triggers, '_next', searching)
        made = Run(Plan.of(program, configuration))
        record = made.run()
    assert {way.method for way in made.ways.instances} == {MOVING_DECLARED}
    return record, starts, searches


@pytest.mark.parametrize('write', sorted(WRITES))
def test_a_moment_that_touches_nothing_that_the_solver_reads_keeps_its_segment(write, monkeypatch):
    program, configuration = pond_beside_a_tank(write)
    record, starts, searches = watched(program, configuration)
    assert record.failure is None
    low, lower = alarm_times(record)
    assert (low, lower) == pytest.approx((5 * math.log(10 / 9), 5 * math.log(10 / 7)), rel=1e-6)
    # The second alarm touches nothing of the pond: no segment starts there, and the prediction on the
    # pond holds. The first ends the segment of the pond only where it writes the valve.
    expected = [0.0, low] if write == 'valve' else [0.0]
    assert starts == expected and searches == expected
    with monkeypatch.context() as patch:
        patch.setattr(failures, 'FAST_PATHS_CHECKED', True, raising=False)
        assert value_bytes(run(program, configuration)) == value_bytes(record)
    as_before(monkeypatch)
    assert value_bytes(run(program, configuration)) == value_bytes(record)


@pytest.mark.parametrize('drain', ['curve', 'held'])
@pytest.mark.parametrize('alarm', ['low', 'lower'])
def test_a_stop_at_a_moment_that_keeps_the_segment_resumes_bit_for_bit(alarm, drain):
    """At the stage of each alarm, the pond holds the segment that it made at 0 h: it is booked and
    recorded through the moment, and the rest of it is plain data that the checkpoint holds (`kept`).
    At the stage of the first alarm, in a later round of its moment, the arrival kept the segment
    there. At the stage of the second, in the opening stages of its moment, the pond stands where the
    moment of the start of the second alarm kept it, and the arrival keeps it after the stages
    (`Run.finish_arrival`): the checkpoint holds that end of the arrival (`saved.at_stop`). The run
    that resumes there, in place or from the checkpoint, gives the record of the run that did not
    stop, bit for bit."""
    program, configuration = pond_beside_a_tank('count', drain)
    straight = Run(Plan.of(program, configuration)).run()
    live = Run(Plan.of(program, configuration), (Breakpoint(f'tank.{alarm}.step[0]'),))
    stop = live.run()
    way = live.ways.instance_of('pond.water')
    assert way.method == MOVING_DECLARED
    t = stop.stop.t
    assert way.pending.start == 0.0 < way.t <= t < way.pending.end
    assert way.amounts.through == way.recorded_through == t
    assert (way.t == t) == (alarm == 'low')
    assert way.kept is not None and plain(way.kept)
    assert (dict(way.kept)['openings'] is None) == (drain == 'curve')
    again = Run.restored(Plan.of(program, configuration), loads(dumps(stop)))
    assert again.ways.instance_of('pond.water').kept == way.kept
    for resumed in (live.resume(), again.resume()):
        assert_resume_parity(straight, resumed)
        assert value_bytes(resumed) == value_bytes(straight)
