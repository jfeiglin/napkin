"""A round reads again only the conditions whose inputs changed.

At a moment, the rounds go on while a condition acts (it fires or releases) or a stage is due, and
each round reads every trigger, reset, gate and assertion on the settled state (`Triggers.conditions`).
A condition reads what its evaluation takes: values that the run holds, levels and rates of the ways,
the structure of the plan. In a round after the first, a condition whose reads did not change since
it was read last at this time gives what it gave: each value that it read has the stamp that it had
(`Run.stamps`), and the ways, the frozen formulas and the structure of the plan are as they were
(`Triggers._read_once`). The state machine of the triggers runs in every round as before.

The program: at 1 h a stage sets `a`. The trigger of `first` (a >= 1) fires in that round, and its
stage sets `b` in the next; there the trigger of `second` (b >= 1) fires, and its stage sets `seen`
in a third round, in which nothing acts. The assertion (`c <= 5`) reads `c`, which nothing writes,
and the trigger of `idle` (`d >= 1`) reads `d`, which nothing writes either: each is read in the
first round of the moment only. The trigger of `second` is read in the first round and again in the
second, after `b` changed; in the third, where it is disarmed, its read now is the read of the
second. No trigger reads after now: one that fired is ready again where a round reads its condition
false (`Triggers._read_round`).
"""

from __future__ import annotations

from collections import Counter

from napkin.core import expr as nodes
from napkin.engine import run
from napkin.engine.timeline.triggers import Triggers
from napkin.program.build import (
    SOURCE,
    Builder,
    after,
    assertion,
    assign,
    count,
    event,
    flow,
    formula,
    named,
    q,
    start,
    this,
    until,
    value,
    when,
)
from napkin.program.config import Configuration, Request
from tests.engine.test_checkpoints import UNITS


def program():
    b = Builder(UNITS)
    b.entity(
        'plant',
        value('a', '', 0),
        value('b', '', 0),
        value('c', '', 0),
        value('d', '', 0),
        value('seen', '', 0),
        assertion(this.c <= 5),
        event('tick', after(q(1, 'h'), assign(this.a, 1))),
        event('first', when(this.a >= 1, start(this.first)), after(q(0, 'h'), assign(this.b, 1))),
        event('second', when(this.b >= 1, start(this.second)), after(q(0, 'h'), assign(this.seen, 1))),
        event('idle', when(this.d >= 1, start(this.idle)), after(q(0, 'h'), assign(this.seen, 2))),
    )
    b.setup(start(named('plant').tick))
    return b.finish()


def counted(monkeypatch, made):
    """The comparisons that the rounds of a run of the program `made` read, by their text and the time
    of the run, and the firings of the run."""
    found = Counter()
    compared = Triggers._compared

    def counting(self, t, band, close, node):
        if self.run.moment.phase == 'conditions':
            found[nodes.text(node), self.run.now, t == self.run.now] += 1
        return compared(self, t, band, close, node)

    monkeypatch.setattr(Triggers, '_compared', counting)
    record = run(made, Configuration(Request(2)))
    assert record.failure is None
    fired = [(entry.t, entry.round, entry.part) for entry in record.trace if entry.kind == 'fire']
    return found, fired


def test_a_condition_whose_reads_did_not_change_is_not_read_again_in_a_later_round(monkeypatch):
    found, fired = counted(monkeypatch, program())
    assert [(t, round_, part) for t, round_, part in fired] == [
        (1.0, 1, 'plant.first.when[0]'),
        (1.0, 2, 'plant.second.when[0]'),
    ]
    now = {text: count for (text, t, at_now), count in found.items() if t == 1.0 and at_now}
    later = {text: count for (text, t, at_now), count in found.items() if t == 1.0 and not at_now}
    assert now == {'plant.c <= 5': 1, 'plant.d >= 1': 1, 'plant.b >= 1': 2, 'plant.a >= 1': 1}
    assert later == {}


def changes():
    """At 1 h a stage sets `a`, and the trigger of `more` fires. Its stage, in the next round, starts a
    second occurrence of `job` and sets `r`, the factor of the request of `fill`: the members of the
    occurrences of `job` change, and the set of `water` starts again with a rate of 3 L/h. The trigger
    of `pair` (two occurrences of `job`) reads the members of a collection, which it consulted, and the
    trigger of `fast` (a rate of 2 L/h or more) reads a rate of the ways, and not `r`: each is read
    again in that round, and fires there. The two occurrences of `job` wait at one gate, which the plan
    bound once for the scope of `plant` (`RunPlan.bound`): it reads `cleared`, which nothing writes, and
    is read in the first round only."""
    b = Builder(UNITS)
    b.entity(
        'plant',
        value('a', '', 0),
        value('r', '', 1),
        value('cleared', '', 0),
        value('seen', '', 0),
        value('water', 'L', 0, lower=0, upper=100),
        flow('fill', SOURCE, this.water, request=formula(this.r * q(1, 'L/h'))),
        event('tick', after(q(1, 'h'), assign(this.a, 1))),
        event('job', until(this.cleared >= 1)),
        event(
            'more', when(this.a >= 1, start(this.more)), after(q(0, 'h'), start(this.job), assign(this.r, 3))
        ),
        event(
            'pair',
            when(count(this.job.occurrences) >= 2, start(this.pair)),
            after(q(0, 'h'), assign(this.seen, 1)),
        ),
        event(
            'fast',
            when(this.fill.actual_rate >= q(2, 'L/h'), start(this.fast)),
            after(q(0, 'h'), assign(this.seen, 2)),
        ),
    )
    b.setup(start(named('plant').tick), start(named('plant').job))
    return b.finish()


def test_a_condition_is_read_again_after_a_change_of_a_collection_or_of_the_ways_that_it_read(monkeypatch):
    found, fired = counted(monkeypatch, changes())
    assert fired == [
        (1.0, 1, 'plant.more.when[0]'),
        (1.0, 2, 'plant.pair.when[0]'),
        (1.0, 2, 'plant.fast.when[0]'),
    ]
    now = {text: count for (text, t, at_now), count in found.items() if t == 1.0 and at_now}
    assert now == {
        'plant.a >= 1': 1,
        'plant|count(this.job.occurrences) >= 2': 2,
        "plant.fill.actual_rate >= q(2, 'L/h')": 2,
        'plant.cleared >= 1': 1,
    }
