"""A run keeps what it found while nothing that it read changed: the next contact of a condition, the reads
of a round, the parts that hold (docs/engine/methods.md, "The contact prediction of a condition"). Each
change of what a condition reads must drop what read it, or the run goes on with an old answer.

One program meets each kind of change on each method, while conditions watch each kind of read. The checked
run (`failures.FAST_PATHS_CHECKED`) makes each kept answer again, and stops with a fault of the engine
where the two differ.
"""

from dataclasses import replace

import pytest

from napkin.engine import failures, methods_for, run
from napkin.engine.timeline.ways import WAYS
from napkin.model.compile import compile_text
from napkin.program.canonical import value_bytes

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}
# The water empties after 6 h, and fills its tank after 8 h: it rests on each bound between two changes.
CHANGES = (
    'this.fill.request = 2 L/h',
    'this.rate = 3 L/h',
    'this.water += 2 L',
    'move 1 L from this.store to this.water',
    'this.job.start()',
    'this.water = 1 L',
    'this.mark = 1 L',
    'this.fill.request = formula(4 * this.rate)',
    'this.mark = 2 L',
    'this.water.outflow.capacity = 1 L/h',
    'this.rate = 1 L/h',
    'this.water.outflow.capacity = 6 L/h',
)
LEVELS = (
    'this.water <= 8 L',
    'this.water >= 11 L',
    'this.store >= 11 L',
    'this.store >= 16 L',
    'this.store >= 20 L + this.mark',
    'this.water >= 5 L * count(this.water.outflow.flows)',
    'this.water <= 3 L + 4 L * count(this.job.occurrences)',
)
RATES = ('this.drain.actual_rate <= 1.7 L/h', 'this.water.outflow.actual_rate >= 2.2 L/h')
SOLVER = """    plan = solver:
        solve_for:
            this.fill.actual_rate
            this.drain.actual_rate
        constraints:
            this.drain.actual_rate <= this.rate
"""
# The request of the drain, and its solver.
FORMS = (
    ('formula(this.rate)', ''),
    ('formula(this.water / (4 h))', ''),
    ('formula(this.rate * sqrt(this.water / 4 L))', ''),
    ('4 L/h', SOLVER),
)


def program(request, solver, watched):
    events = ''.join(
        f'    seen{k} = event():\n        when {condition}:\n            this.seen{k}.start()\n'
        f'        after 0 h:\n            this.hits += 1\n'
        for k, condition in enumerate(watched)
    )
    stages = ''.join(f'        after 1 h:\n            {change}\n' for change in CHANGES)
    return (
        'scenario "Kept answers"\n    horizon 14 h\nyard:\n    water: L = 10 L in [0, 16]\n'
        '    store: L = 0 L in [0,]\n    rate: L/h = 2 L/h\n    mark: L = 0 L\n    hits: number = 0\n'
        '    flow fill: SOURCE -> this.water\n        request = 1 L/h\n'
        '        capacity = formula(this.fill.request)\n'
        f'    flow drain: this.water -> this.store\n        request = {request}\n{solver}'
        '    job = event():\n        flow leak: yard.water -> SINK\n            request = 0.5 L/h\n'
        f'        after 2.5 h\n{events}    work = event():\n{stages}yard.work.start()\n'
    )


def _cases():
    """(program, method) of each form of the program on each method that can hold it. A run refuses a
    condition on a rate that moves between moments: only the methods whose rates hold watch the rates."""
    for request, solver in FORMS:
        held = compile_text(program(request, solver, (*LEVELS, *RATES)), UNITS)
        moving = compile_text(program(request, solver, LEVELS), UNITS)
        (listed,) = methods_for(held.program, held.configuration).values()
        for method in listed:
            name = f'{method}: {request}' + ', solved' * bool(solver)
            yield pytest.param(moving if WAYS[method].moves else held, method, id=name)


@pytest.mark.parametrize(('model', 'method'), tuple(_cases()))
def test_a_kept_answer_is_the_answer_that_the_run_would_find_now(model, method, monkeypatch):
    configuration = replace(model.configuration, method=method)
    kept = run(model.program, configuration)
    assert kept.failure is None, kept.failure
    monkeypatch.setattr(failures, 'FAST_PATHS_CHECKED', True)
    checked = run(model.program, configuration)
    assert checked.failure is None, checked.failure
    assert value_bytes(checked) == value_bytes(kept)
