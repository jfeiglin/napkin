"""The reads of the step cap that a set of Sparse makes in a long step (`Sparse._read_field`).

A step of the solver that is longer than the step cap is used only where the field at each half
interval of the cap agrees with the step (`loop.Cap.used`). A set asks its settings at the first read
of a step by itself (`Sparse.asked`), and at the later reads some together (`Sparse._asked_at`): the
values of the settings at each time, on the values that do not move (`Vector.steady`), and one check of
them all. What follows is the field of each read, one after the other. The run that asks at each read by
itself gives the same record, the same count of evaluations, the same times of the reads and the same
checkpoint.
"""

from dataclasses import replace
from itertools import repeat

import pytest

from napkin.engine import dumps
from napkin.engine.continuous import loop
from napkin.engine.timeline import Plan, Run
from napkin.engine.timeline.sparse import Sparse, _Evaluation
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint, Checkpoint
from napkin.program.config import Configuration, Request
from tests.comparison_bands import changes_between
from tests.engine.resume_parity import first_difference

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}
# The request of `ab` holds; that of `out` reads the store `b`, which moves in each step.
MOVING = """scenario "A rate that moves"
    horizon 48 h
yard:
    a: L = 100 L in [0,]
    b: L = 0 L in [0,]
    seen: L = 0 L
    flow ab: this.a -> this.b
        request = 1 L/h
    flow out: this.b -> SINK
        request = formula(0.5 L/h + this.b / (4000 h))
    pause = event():
        when t >= 30 h:
            this.pause.start()
        after 0 h:
            this.seen = this.b
"""
# The store `c` drains, by less than a rounding of its level in the run. The request of `ab` reads it.
CREEPING = MOVING.replace('request = 1 L/h', 'request = formula(1 L/h + this.half / (1000 h))').replace(
    '    pause = event',
    """    c: L = 100 L in [0,]
    half = formula(this.c / 2)
    flow leak: this.c -> SINK
        request = formula(this.c / (1e20 h))
    pause = event""",
)
FAILING = MOVING.replace(
    'flow out: this.b -> SINK', 'flow out: this.b -> SINK\n        capacity = {capacity}'
)


def machine(text, *breakpoints):
    model = compile_text(text, UNITS)
    return Run(Plan.of(model.program, replace(model.configuration, method='sparse')), breakpoints)


@pytest.fixture
def steps(monkeypatch):
    """One entry for each step that the cap tests in the runs that follow: how many times the cap
    read the field in it (`reads`), how many times the set called `Sparse.asked` for these reads
    (`asked`), and the times of the reads that the step kept (`times`)."""
    found, inside = [], [False]
    used, apart, asked, arrival = loop.Cap.used, loop.apart, Sparse.asked, Sparse._arrival

    def counted_used(self, solution, start, end):
        found.append({'reads': 0, 'asked': 0, 'times': None})
        inside[0] = True
        try:
            return used(self, solution, start, end)
        finally:
            inside[0] = False

    def counted_apart(*args, **kwargs):
        found[-1]['reads'] += 1
        return apart(*args, **kwargs)

    def counted_asked(self, *args, **kwargs):
        if inside[0]:
            found[-1]['asked'] += 1
        return asked(self, *args, **kwargs)

    def kept_arrival(self, solution, start, until, reads):
        if found:
            found[-1]['times'] = sorted(reads)
        return arrival(self, solution, start, until, reads)

    monkeypatch.setattr(loop.Cap, 'used', counted_used)
    monkeypatch.setattr(loop, 'apart', counted_apart)
    monkeypatch.setattr(Sparse, 'asked', counted_asked)
    monkeypatch.setattr(Sparse, '_arrival', kept_arrival)
    return found


def test_the_reads_of_a_step_after_the_first_ask_together(steps):
    record = machine(MOVING).run()
    assert record.failure is None
    read = [step for step in steps if step['reads']]
    assert max(step['reads'] for step in read) > 10
    assert [step['asked'] for step in read] == [1] * len(read)
    # Each read left its sample for the step.
    assert all(len(step['times']) == step['reads'] for step in read if step['times'] is not None)


def test_the_reads_together_and_each_read_by_itself_give_one_run(steps, monkeypatch):
    # The band of `t >= 30 h` lasts longer than the crossing tolerance: the pause is where t enters it.
    earliest, latest = changes_between(30, 1, Configuration(Request(48)).numerics)

    def outcome():
        del steps[:]
        live = machine(MOVING, Breakpoint('yard.pause.step[0]'))
        stop = live.run()
        assert isinstance(stop, Checkpoint) and earliest <= stop.stop.t <= latest
        (way,) = {live.ways.instance_of(name) for name in ('yard.a', 'yard.b')}
        saved, evaluations = dumps(stop), way.evaluations
        record = live.resume()
        assert record.failure is None
        (way,) = {live.ways.instance_of(name) for name in ('yard.a', 'yard.b')}
        return record, saved, evaluations, way.evaluations, [(s['reads'], s['times']) for s in steps]

    together = outcome()
    monkeypatch.setattr(Sparse, '_asked_at', lambda *_: repeat(None))
    alone = outcome()
    assert first_difference(together[0], alone[0]) is None
    assert together[1:] == alone[1:]
    assert together[2] > 0


def test_a_value_whose_reads_hold_is_not_computed_again(monkeypatch):
    """The solution moves `c`, but no read finds another level of it: what reads `c` alone takes its value
    from the read before, with the bits of a new evaluation. The request that reads `b` is computed."""
    moved, run, computed, kept, new = _Evaluation.moved, _Evaluation.run, [], set(), set()

    def seen(self, steps):
        computed.extend(step[0] for step in steps)
        run(self, steps)

    def checked(self, steady):
        del computed[:]
        found = moved(self, steady)
        new.update(computed)
        kept.update({step[0] for step, _ in steady.steps} - set(computed))
        fresh = _Evaluation(self.vector, self.t, self.y, self.rates)
        fresh.update(steady.kept)
        run(fresh, [step for step, _ in steady.steps])
        assert all(self[step[0]].hex() == fresh[step[0]].hex() for step, _ in steady.steps)
        return found

    monkeypatch.setattr(_Evaluation, 'run', seen)
    monkeypatch.setattr(_Evaluation, 'moved', checked)
    record = machine(CREEPING).run()
    assert record.failure is None
    assert kept == {'yard.half', 'yard.ab.request', 'yard.leak.request'}
    assert new == {'yard.b', 'yard.c', 'yard.out.request'}


@pytest.mark.parametrize(
    'low', ['1 + sqrt(X * X - 0.03)', '100 * (X * X) - 3'], ids=['no value', 'below zero']
)
def test_a_setting_that_fails_at_one_read_of_a_step_stops_the_run_as_its_read_alone_does(low, monkeypatch):
    """The capacity has no value, or is below zero, where `b` is within 0.17 L of 10 L: the step takes more
    than half an hour through there, so a read of the step cap finds it, in a step whose own points do
    not: the capacity binds nowhere else."""
    text = FAILING.format(capacity=f'formula(({low.replace("X", "((this.b - 10 L) / 1 L)")}) * 1 L/h)')
    asked_at, refused = Sparse._asked_at, []

    def seen(self, times, states, steady):
        found = asked_at(self, times, states, steady)
        if type(found) is repeat and steady.template is not None:
            refused.extend(times.tolist())
        return found

    def outcome():
        record = machine(text).run()
        failure = record.failure
        return record, (failure.t, failure.detail('kind'), str(failure))

    monkeypatch.setattr(Sparse, '_asked_at', seen)
    together = outcome()
    assert refused
    monkeypatch.setattr(Sparse, '_asked_at', lambda *_: repeat(None))
    alone = outcome()
    assert first_difference(together[0], alone[0]) is None
    assert together[1] == alone[1]
