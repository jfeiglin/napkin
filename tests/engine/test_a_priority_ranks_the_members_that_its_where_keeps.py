"""A `priority(...)` of a projection with a where ranks only the members that the where keeps.

A supply of 5 L/h serves tanks that ask 3 L/h each. What the first item keeps is served first; the tanks
that no item names share what is left. The expectations are worked by hand from that.
"""

import pytest

from napkin.engine import dumps, loads, read, resume, run
from napkin.model.compile import compile_text
from napkin.program.canonical import value_bytes
from napkin.program.checkpoint import Breakpoint, Checkpoint

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}
TEXT = """
scenario "zones"
    horizon 4 h
sup:
    s: L = 1000 L in [0,]
        outflow.capacity = 5 L/h
        outflow.allocation = priority({items})
Tank:
    input zone = 1
    w: L = 0 L in [0 L,]
    flow fill: sup.s -> this.w
        request = 3 L/h
        capacity = formula(this.fill.request)
a: Tank
    zone = 1
b: Tank
    zone = 2
c: Tank
    zone = 1
d: Tank
    zone = 3
{more}
"""


def rates(items):
    made = compile_text(TEXT.format(items=items, more=''), UNITS)
    record = run(made.program, made.configuration)
    assert record.failure is None, record.failure
    names = [f'{tank}.fill.actual_rate' for tank in 'abcd']
    return [one.values[0] for one in read(record, made.program, names, [1])]


def kept(test):
    return f'Tank.instances.where({test}).fill'


@pytest.mark.parametrize(
    ('items', 'expected'),
    [
        # Zone 2 takes its 3 L/h, and the three other tanks share the 2 L/h that are left.
        (kept('zone == 2'), [2 / 3, 3, 2 / 3, 2 / 3]),
        # Two filtered items, one after the other: b, then d, which gets what b leaves.
        (f'{kept("zone == 2")}, {kept("zone == 3")}', [0, 3, 0, 2]),
        (f'{kept("zone == 3")}, {kept("zone == 2")}', [0, 2, 0, 3]),
        # A where that keeps none ranks none: the four share alike.
        (kept('zone == 9'), [1.25] * 4),
        # Equal keys share within what the where keeps: a and c in zone 1.
        ('Tank.instances.where(zone == 1).by(zone).fill', [2.5, 0, 2.5, 0]),
    ],
)
def test_only_the_members_that_the_where_keeps_are_ranked(items, expected):
    assert rates(items) == pytest.approx(expected, abs=1e-9)


EVENT = """
clerk:
    seen = 0
    note = event():
        when t >= 2 h:
            this.note.start()
        after 0 h:
            this.seen = 1
"""


def test_a_checkpoint_saves_the_where():
    """The run that goes on from the bytes ranks the members of the saved where."""
    made = compile_text(TEXT.format(items=f'{kept("zone == 2")}, {kept("zone == 3")}', more=EVENT), UNITS)
    stop = run(made.program, made.configuration, (Breakpoint('clerk.note.step[0]'),))
    assert isinstance(stop, Checkpoint)
    found = resume(made.program, loads(dumps(stop)))
    assert value_bytes(found) == value_bytes(run(made.program, made.configuration))
    assert read(found, made.program, ['b.fill.actual_rate', 'd.fill.actual_rate'], [3])[1].values[0] == 2
