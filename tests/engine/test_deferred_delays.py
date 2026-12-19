"""A delay captures the current state and bindings but reads results after the next settling."""

from itertools import pairwise

import pytest

from napkin.engine import read
from napkin.engine.timeline import Plan, Run, dumps, loads, resume, run
from napkin.model.compile import compile_text
from napkin.program.canonical import value_bytes
from napkin.program.checkpoint import Breakpoint, Checkpoint
from napkin.program.config import SAMPLED, Configuration, Request
from tests.reference.from_program import run_of, traced

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}
RATE = 'this.fill.actual_rate / (1 L/h/h)'


def program(delay, extra=''):
    # At 1 h take reaches its delay first. Change replaces its inputs in the same round.
    return compile_text(
        f"""tank:
    water: L = 0 L
    base: h = 2 h
    padding = formula(this.base)
    times = uniform(1 h, 3 h)
    flow fill: SOURCE -> this.water
        request = 1 L/h
{extra}    take = event():
        after 1 h
        after {delay}
    change = event():
        after 1 h:
            this.padding = formula(4 h)
            this.base = 5 h
            this.times = uniform(7 h, 9 h)
            this.fill.request = 3 L/h
    pause = event():
        after 1 h
tank.take.start()
tank.change.start()
tank.pause.start()
""",
        UNITS,
    ).program


def records(model, config):
    """Stop after change, while take still waits. Each route must give the uninterrupted record."""
    straight = run(model, config)
    live = Run(Plan.of(model, config), (Breakpoint('tank.pause.step[0]'),))
    stop = live.run()
    assert isinstance(stop, Checkpoint)
    for rec in (straight, live.resume(), resume(model, loads(dumps(stop)))):
        assert rec.failure is None
        assert value_bytes(rec) == value_bytes(straight)
        yield rec


@pytest.mark.parametrize(
    ('delay', 'finish'),
    [
        (f'this.padding + {RATE}', 6),
        (f'this.base + {RATE}', 6),
        (f'{RATE} + this.times.mean', 6),
        (f'this.padding if {RATE} == 3 h else 0 h', 3),
        (f'(1 h if this.padding == 2 h else 0 h) + {RATE}', 5),
    ],
)
def test_the_delay_keeps_its_formula_and_state_and_takes_the_new_rate(delay, finish):
    model, config = program(delay), Configuration(Request(12))
    oracle, failure = run_of(model, config)
    assert failure is None
    assert traced(oracle, 'finish', 'tank.take') == [(finish, 1)]
    for rec in records(model, config):
        assert [e.t for e in rec.entries('finish', 'tank.take')] == [finish]


@pytest.mark.parametrize('sampled', [False, True])
def test_a_rate_selects_only_one_draw_from_the_captured_distribution(sampled):
    model = program(f'this.times.draw() if {RATE} == 3 h else uniform(9 h, 10 h).draw()')
    config = Configuration(Request(12), mode=SAMPLED, seed=42) if sampled else Configuration(Request(12))
    for rec in records(model, config):
        (draw,) = rec.entries('draw')
        assert draw.part == 'tank.take.step[1].draw[0]'
        duration = draw.detail('value')
        assert 1 <= duration <= 3
        assert rec.entries('finish', 'tank.take')[0].t == pytest.approx(1 + duration)


def test_a_skipped_draw_and_an_unused_failure_are_absent_from_a_deferred_delay():
    model = program(f'uniform(1 h, 2 h).draw() / 0 if {RATE} < 0 h else 1 h')
    config = Configuration(Request(12))
    oracle, failure = run_of(model, config)
    assert failure is None and not any(e.kind == 'draw' for e in oracle.trace)
    for rec in records(model, config):
        assert not rec.entries('draw')
        assert rec.entries('finish', 'tank.take')[0].t == 2


def test_a_draw_made_before_the_first_rate_read_is_reused():
    model = program(f'this.times.draw() + {RATE}')
    for rec in records(model, Configuration(Request(12))):
        (draw,) = rec.entries('draw')
        assert draw.detail('value') == 2
        assert rec.entries('finish', 'tank.take')[0].t == 6


def test_a_lookup_keeps_the_members_present_when_the_delay_was_reached():
    model = compile_text(
        """tank:
    water: L = 0 L
    flow fill: SOURCE -> this.water
        request = 1 L/h
    job = event(base: h):
        duration = formula(base + this.fill.actual_rate / (1 L/h/h))
        after 10 h
    take = event():
        after 1 h
        after this.job.occurrences.at(t).duration
    change = event():
        after 1 h:
            this.job.start(4 h)
            this.fill.request = 3 L/h
    pause = event():
        after 1 h
tank.job.start(2 h)
tank.take.start()
tank.change.start()
tank.pause.start()
""",
        UNITS,
    ).program
    config = Configuration(Request(12))
    oracle, failure = run_of(model, config)
    assert failure is None and traced(oracle, 'finish', 'tank.take') == [(6, 1)]
    for rec in records(model, config):
        assert rec.entries('finish', 'tank.take')[0].t == 6


def test_a_chain_of_formulas_in_a_delay_uses_the_same_stack_as_an_ordinary_read():
    names = [f'pad{i}' for i in range(300)]
    extra = f'    pad0 = formula(this.padding + {RATE})\n'
    extra += ''.join(f'    {a} = formula(this.{b})\n' for b, a in pairwise(names))
    model = program(f'this.{names[-1]}', extra)
    for rec in records(model, Configuration(Request(12))):
        assert rec.entries('finish', 'tank.take')[0].t == 6


def test_a_lookup_keeps_the_key_definitions_from_before_a_sibling_commit():
    model = compile_text(
        """Table:
    hour = formula(0 h)
    input padding: h = 2 h
first: Table
second: Table
    hour = formula(2 h)
    padding = 4 h
tank:
    water: L = 0 L
    flow fill: SOURCE -> this.water
        request = 1 L/h
    padding = formula(Table.instances.by(hour).at(t).padding)
    take = event():
        after 1 h
        after this.padding + this.fill.actual_rate / (1 L/h/h)
    change = event():
        after 1 h:
            second.hour = formula(0.5 h)
            this.fill.request = 3 L/h
    pause = event():
        after 1 h
tank.take.start()
tank.change.start()
tank.pause.start()
""",
        UNITS,
    ).program
    config = Configuration(Request(12))
    oracle, failure = run_of(model, config)
    assert failure is None and traced(oracle, 'finish', 'tank.take') == [(6, 1)]
    for rec in records(model, config):
        assert rec.entries('finish', 'tank.take')[0].t == 6


@pytest.mark.parametrize(
    'request_formula',
    ['Table.instances.by(hour).at(t).pace', '8 L/h if this.water >= 1000 L else 1 L/h'],
)
def test_a_delay_keeps_the_incoming_request_and_takes_the_new_actual_rate(request_formula):
    model = compile_text(
        f"""Table:
    input hour: h = 0 h
    input pace: L/h = 1 L/h
first: Table
second: Table
    hour = 1000 h
    pace = 8 L/h
tank:
    water: L = 0 L
    seen: L/h = 0 L/h
    flow fill: SOURCE -> this.water
        request = formula({request_formula})
    take = event():
        after 999.9999995 h:
            this.seen = this.fill.request
        after (this.fill.request + this.fill.actual_rate) / (1 L/h/h)
    change = event():
        after 999.9999995 h:
            this.fill.request = 3 L/h
    pause = event():
        after 999.9999995 h
tank.take.start()
tank.change.start()
tank.pause.start()
""",
        UNITS,
    ).program
    # Half a band before 1000 h the incoming step still requests 1. The new share gives 3.
    for rec in records(model, Configuration(Request(1012))):
        seen, actual = read(rec, model, ['tank.seen', 'tank.fill.actual_rate'], [999.9999995])
        assert seen.values == (1,) and actual.values == (3,)
        assert rec.entries('finish', 'tank.take')[0].t == pytest.approx(1003.9999995, rel=0, abs=1e-9)
