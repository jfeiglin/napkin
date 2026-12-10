"""What the predictions find of the structure of a condition is found one time (`Triggers.kept`).

A prediction asks of each condition which names that it reads move between moments, which keyed
reads move, and whether each side is affine in the names that move. The answers depend on the plan
of the run and on which names the sets hold, and on nothing else: not on a value, and not on the
time. They were found again after each moment. They are now kept until what they read changes:

- a kept answer names each collection whose members it consulted, so a start of an occurrence finds
  again the answers that consulted the occurrences of that event, and no other answer;
- a kept answer names each name that it asked the registry of the sets for, so a name that joins or
  leaves a set finds again the answers that asked for that name; a set that is made again with the
  same names finds nothing again;
- a definition that a commit gives drops every answer, as an answer does not say which definitions
  it read. A prediction of a condition that does not read the value holds (`kept.reached`) and
  asks nothing, so the answers that the predictions that read it ask are found again, and no other;
- a finish of an occurrence drops the answers about it, and the entries about it of the tables of
  the parts that hold, so that what is kept does not grow with the occurrences that finished.

The run that keeps the answers and the run that finds each again and compares
(`failures.FAST_PATHS_CHECKED`) give the same record.
"""

from collections import Counter

import pytest

from napkin.core import expr as nodes
from napkin.engine import failures
from napkin.engine.failures import InternalFault
from napkin.engine.timeline import Plan, Run
from napkin.engine.timeline import triggers as triggers_module
from napkin.engine.timeline.triggers import Triggers
from napkin.engine.timeline.ways import Ways
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint, Checkpoint
from tests.engine.resume_parity import first_difference

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}
# Three watched conditions: one on a store that a flow moves (`b`), one on the count of the
# occurrences of `batch`, and one on a store that no flow of the program meets (`c`). The stages of
# `work` make moments at 1 h, 2 h, 3 h, 4 h and 5 h. The stage at 2 h writes a value that the request
# of the flow reads, so the set of `a` and `b` is made again there, with the same names.
PROGRAM = """scenario "The structure of the conditions"
    horizon 12 h
yard:
    a: L = 100 L in [0,]
    b: L = 0 L in [0,]
    c: L = 50 L in [0,]
    speed: L/h = 1 L/h
    seen: L = 0 L
    full: L = 0 L
    many: L = 0 L
    shown = formula(this.b)
    flow ab: this.a -> this.b
        request = formula(this.speed)
    batch = event(amount: L):
        after 100 h
    drain = event():
        flow out: this.c -> SINK
            request = 1 L/h
        after 100 h
    alarm = event():
        when this.b >= 90 L:
            this.alarm.start()
        after 0 h:
            this.full += 1 L
    crowd = event():
        when count(this.batch.occurrences) >= 3:
            this.crowd.start()
        after 0 h:
            this.many += 1 L
    hold = event(mark: L):
        until this.b >= mark
    low = event():
        when this.c <= 1 L:
            this.low.start()
        after 0 h:
            this.many += 1 L
    work = event():
        after 1 h:
            this.seen = this.b
        after 1 h:
            this.speed = 2 L/h
        after 1 h:
            this.seen = this.b
        after 1 h:
            STAGE
        after 1 h:
            this.seen = this.b
yard.work.start()
"""
QUIET = PROGRAM.replace('STAGE', 'this.seen = this.b')  # no change of structure
START = PROGRAM.replace('STAGE', 'this.batch.start(1 L)')  # an occurrence of `batch` starts at 4 h
JOINS = PROGRAM.replace('STAGE', 'this.drain.start()')  # a flow of an occurrence meets `c` at 4 h
# A commit defines a formula, which a fourth watched condition reads.
DEFINES = PROGRAM.replace('STAGE', 'this.shown = formula(2 * this.b)').replace(
    '    work = event():',
    '    showing = event():\n        when this.shown >= 1000 L:\n            this.showing.start()\n'
    '    work = event():',
)
# Two occurrences wait for `b` from 4 h on, each until a mark of its own, and finish there.
HOLDS = PROGRAM.replace('STAGE', 'this.hold.start(this.b + 1 L)\n            this.hold.start(this.b + 2 L)')


def machine(text, *breakpoints):
    model = compile_text(text, UNITS)
    return Run(Plan.of(model.program, model.configuration), breakpoints)


@pytest.fixture
def found(monkeypatch):
    """What the runs that follow found: 'answers' counts each finding of an answer by what was asked
    ('moving', 'lookups' or 'affine', then the names that the question reads); 'predictions' holds
    the time of each round of predictions, and 'retired' the time of each set that left."""
    answers, predictions, retired = Counter(), [], []
    moving, lookups, affine = Triggers._moving_reads, Triggers._lookups_of, triggers_module._affine
    predict_all, retire = Triggers.predict_all, Ways.retire

    def names(parts):
        return tuple(sorted({name for part in parts for name in nodes.names(part)}))

    def counted_moving(self, parts, through_rates, *args, **kwargs):
        answers['moving', names(parts), through_rates] += 1
        return moving(self, parts, through_rates, *args, **kwargs)

    def counted_lookups(self, parts, *args, **kwargs):
        answers['lookups', names(parts)] += 1
        return lookups(self, parts, *args, **kwargs)

    def counted_affine(node, moving_names, *args, **kwargs):
        answers['affine', names([node]), tuple(sorted(moving_names))] += 1
        return affine(node, moving_names, *args, **kwargs)

    def counted_predictions(self):
        predictions.append(self.run.now)
        return predict_all(self)

    def counted_retire(self, ids, t):
        retired.extend(t for _ in ids)
        return retire(self, ids, t)

    monkeypatch.setattr(Triggers, '_moving_reads', counted_moving)
    monkeypatch.setattr(Triggers, '_lookups_of', counted_lookups)
    monkeypatch.setattr(triggers_module, '_affine', counted_affine)
    monkeypatch.setattr(Triggers, 'predict_all', counted_predictions)
    monkeypatch.setattr(Ways, 'retire', counted_retire)
    return {'answers': answers, 'predictions': predictions, 'retired': retired}


def _of(answers, kind, name):
    """The count of each finding of one kind whose question reads `name`."""
    return [count for key, count in answers.items() if key[0] == kind and name in key[1]]


def test_moments_with_no_change_of_structure_find_each_answer_one_time(found):
    record = machine(QUIET).run()
    assert record.failure is None
    # The run predicts at each moment that a moment follows, and not at the horizon (F2).
    assert found['predictions'] == [0, 1, 2, 3, 4, 5]
    assert found['retired'] == [2]  # the set of `a` and `b` left, and was made again with its names
    assert {kind for kind, *_ in found['answers']} == {'moving', 'lookups', 'affine'}
    assert set(found['answers'].values()) == {1}


def test_a_start_of_an_occurrence_finds_again_what_consulted_its_event(found):
    record = machine(START).run()
    assert record.failure is None
    assert found['predictions'] == [0, 1, 2, 3, 4, 5]
    answers = found['answers']
    batches = 'yard|count(this.batch.occurrences)'
    assert _of(answers, 'moving', batches) == [2, 2]  # through the rates and not, before and after
    assert _of(answers, 'lookups', batches) == [2]
    again = {key for key, count in answers.items() if count > 1}
    assert all(batches in key[1] for key in again)
    assert _of(answers, 'moving', 'yard.b') == [1, 1] and _of(answers, 'moving', 'yard.c') == [1, 1]


def test_a_name_that_joins_a_set_finds_again_what_asked_for_it(found):
    record = machine(JOINS).run()
    assert record.failure is None
    assert found['predictions'] == [0, 1, 2, 3, 4, 5]
    answers = found['answers']
    assert _of(answers, 'moving', 'yard.c') == [2, 2]  # `c` moves from 4 h on: a set holds it
    again = {key for key, count in answers.items() if count > 1}
    assert all('yard.c' in key[1] for key in again)
    assert _of(answers, 'moving', 'yard.b') == [1, 1]
    assert _of(answers, 'moving', 'yard|count(this.batch.occurrences)') == [1, 1]


def test_a_definition_that_a_commit_gives_finds_again_what_the_predictions_that_read_it_ask(found):
    record = machine(DEFINES).run()
    assert record.failure is None
    answers = found['answers']
    assert _of(answers, 'moving', 'yard.shown') == [2, 2]
    assert _of(answers, 'lookups', 'yard.shown') == [2]
    assert _of(answers, 'moving', 'yard.b') == [1, 1] and _of(answers, 'moving', 'yard.c') == [1, 1]
    assert _of(answers, 'moving', 'yard|count(this.batch.occurrences)') == [1, 1]


@pytest.mark.parametrize(
    'text', [QUIET, START, JOINS, DEFINES, HOLDS], ids=['quiet', 'start', 'joins', 'defines', 'holds']
)
def test_the_kept_answers_and_the_answers_found_again_give_one_run(text, found, monkeypatch):
    kept = machine(text).run()
    asked = sum(found['answers'].values())
    found['answers'].clear()
    monkeypatch.setattr(failures, 'FAST_PATHS_CHECKED', True, raising=False)
    again = machine(text).run()
    assert kept.failure is None and first_difference(kept, again) is None
    assert sum(found['answers'].values()) > asked  # the checked run found each kept answer again


def test_the_checked_run_refuses_a_kept_answer_that_differs(monkeypatch):
    monkeypatch.setattr(failures, 'FAST_PATHS_CHECKED', True, raising=False)
    live = machine(QUIET, Breakpoint('yard.work.step[2]'))
    assert isinstance(live.run(), Checkpoint)
    table = live.triggers.kept.found
    key = next(key for key in table if key[0] == 'moving' and table[key][0])
    table[key] = (set(), *table[key][1:])  # the kept answer says that nothing moves
    failure = live.resume().failure
    assert failure is not None and failure.detail('kind') == InternalFault.kind


def _names(found):
    """Each text inside what a table keeps: a key, a fact, or a part of one."""
    if isinstance(found, str):
        yield found
    elif isinstance(found, nodes.Node):
        yield from nodes.names(found)
    elif isinstance(found, (tuple, frozenset, set)):
        for each in found:
            yield from _names(each)


def test_the_findings_about_an_occurrence_are_dropped_when_it_finishes():
    live = machine(HOLDS)
    record = live.run()
    assert record.failure is None
    finished = sorted(
        entry.owner for entry in record.trace if entry.kind == 'finish' and 'hold#' in entry.owner
    )
    assert finished == ['yard.hold#0', 'yard.hold#1']
    table = live.triggers.kept
    table.follow()
    kept = [
        *(name for key, (_, facts) in table.found.items() for name in _names((key, facts))),
        *(name for fact, keys in table.read_by.items() for name in _names((fact, *keys))),
        *(name for key, found in table.tables.items() for name in _names((key, *found, *found.sources))),
    ]
    assert 'yard.b' in kept  # the reader sees the names of what the table keeps
    assert [name for name in kept if 'hold#' in name] == []
