"""Both scalar and template reads resolve their dependencies through the same walk."""

import pytest

from napkin.core.fold import walked
from napkin.engine import InternalFault, SimulationError
from napkin.engine.failures import Pending
from napkin.engine.timeline import Plan, Run
from napkin.engine.timeline.former import Columns
from napkin.engine.timeline.reads import Dependencies
from napkin.model.compile import compile_text
from napkin.program.config import Configuration, Request


def test_a_shared_dependency_is_computed_once_per_walk_in_scalars_and_columns(monkeypatch):
    model = compile_text(
        """Plant:
    input k = 1
    scaled = formula(this.k * 2)
    more = formula(this.scaled + this.k)
    plus = formula(this.scaled + this.more)
first: Plant
second: Plant
    k = 2
yard:
    check = formula(first.plus + first.scaled)
""",
        {'h': {'time': 1}},
    )
    live = Run(Plan.of(model.program, Configuration(Request(1))))
    live.prepare()
    calls = []
    original = Dependencies.evaluate

    def counted(self, name, *args):
        calls.append(name)
        return original(self, name, *args)

    monkeypatch.setattr(Dependencies, 'evaluate', counted)
    observations = {}
    assert live.value('yard.check', observations=observations) == 7
    assert list(observations['yard.check']) == ['first.plus', 'first.scaled']
    assert calls.count('first.scaled') == 1
    calls.clear()
    columns = Columns(live, live.plan.sets)
    assert columns.at(['first.plus', 'second.plus'], 0).tolist() == [5, 10]
    assert calls.count(('first.scaled', 'second.scaled')) == 1


def test_a_batch_defers_only_the_failure_of_the_unread_member():
    def derive(name, known):
        def value(read):
            if name == 'bad':
                raise ZeroDivisionError
            if name == 'fault':
                raise InternalFault('test fault')
            return 4

        return known.evaluate(name, value)

    known = Dependencies(0, derive, lambda name, known: known.read(name))

    def batch(unread):
        def evaluate(read):
            if unread not in known:
                raise Pending(unread, 'good')
            return read('good')

        return walked(known.evaluate('sum', evaluate))

    assert batch('bad') == 4
    with pytest.raises(ZeroDivisionError):
        known.read('bad')
    with pytest.raises(InternalFault):
        batch('fault')
    assert not known.waiting


def test_a_real_cycle_is_rejected_and_a_failed_attempt_releases_the_name():
    def derive(name, known):
        return known.evaluate(name, lambda read: read('first') if name == 'second' else 4)

    known = Dependencies(0, derive, lambda name, known: known.read(name))
    with pytest.raises(SimulationError) as failure:
        walked(known.evaluate('first', lambda read: read('second')))
    assert failure.value.kind == 'reads_itself'
    assert not known.waiting
    assert walked(known.evaluate('retry', lambda read: read('first'))) == 4
