"""Relations between two runs of one model: another horizon, another step cap, another choice of what to
record, a stop on the way. The runs must agree.

Each relation takes a `Case` and the engine to ask, and gives the list of the differences, with the tolerance of
`runs.differences`; a stop on the way must give the same bytes.
"""

from __future__ import annotations

import os
import pickle
import random
import subprocess
import sys
import tempfile
from dataclasses import replace
from fractions import Fraction
from pathlib import Path

from napkin.model.language import nodes as n
from napkin.model.language.problems import LanguageError
from napkin.program.canonical import value_bytes
from napkin.program.checkpoint import Breakpoint, Checkpoint
from napkin.program.parts import After
from napkin.program.record import Key
from tests.engine.relations.broken import Broken
from tests.engine.relations.runs import MOVED, NotApplicable, differences
from tests.engine.relations.tree import mapped, walk
from tests.engine.relations.writing import (
    SETTINGS,
    decimal,
    idle_text,
    is_instance,
    is_literal,
    is_stored,
    lines,
    moments,
    templates_of,
)

ROOT = Path(__file__).parents[3]


def longer(case, engine, factor=1.7):
    """**A longer horizon** keeps the run up to the first horizon.

    "The horizon is an inclusive cutoff" and "The end of the run makes no completion" (docs/language/events.md,
    "Rounds at one time"): no rule reads the horizon before it. The comparison ends just before the first horizon, because a
    decision there can stand on either side of it."""
    first = engine.answer(case)
    other = engine.answer(replace(case, horizon=case.end * factor))
    return differences(first, other, until=case.end - 2 * MOVED)


def stepped(case, engine, factor=0.31):
    """**A smaller step cap** gives the same run.

    "A smaller `max_step` makes the engine check the field and the conditions more often inside a long step"
    (docs/language/numerics.md, "The configuration of a run"): it adds places to look, and changes no rule."""
    cap = case.configuration.numerics.max_step
    return differences(engine.answer(case), engine.answer(replace(case, step=cap * factor)))


def selected(case, engine, seed=0):
    """**Another selection of what to record** gives the same values and the same decisions.

    "An empty event, a selection of what to record, or a checkpoint and resume must give the same decision"
    (docs/design/decisions.md, change 27)."""
    whole = engine.answer(case)
    keys = random.Random(seed).sample(whole.keys, min(3, len(whole.keys)))
    if not keys:
        raise NotApplicable('the model has no value to record')
    # A record of some keys refuses a key of an occurrence before it starts, so the members give them.
    members = {member.id for template in case.program.templates for member in template.members} | {''}
    keys = tuple(key for key in keys if key.owner in members)
    return differences(whole, engine.answer(replace(case, keys=keys)), keys=keys)


def restarted(case, engine, part=0.55):
    """**A model that starts with the values that a run has at some time** goes on as that run. The text gives
    each stored value the value of the run at that time, and reads the time `t` as `t` and that time.

    "Each read evaluates it with the values that it reads at that time" (docs/language/values-and-types.md,
    "Formulas"), and the sharing of a moment reads the settings, the levels and the bounds of that moment: no
    rule reads the way there. So an order of the
    claims, a side of a switch or a bound that the run keeps from an earlier moment is a fault.

    Events, triggers and occurrences have a history, which no text can give. So the relation takes them out of
    the model, and says nothing about a model whose other parts read them. It says
    nothing about a run that stops: a setting can be below zero for less than the crossing tolerance, and then
    the rounding of the time decides whether the run meets it."""
    bare = [
        replace(item, members=tuple(m for m in item.members if not isinstance(m, n.Event)))
        if isinstance(item, n.Entity)
        else item
        for item in case.tree.items
        if not isinstance(item, n.Start)
    ]
    bare = case.written(replace(case.tree, items=tuple(bare)))
    try:
        first = engine.answer(bare)
    except LanguageError:
        raise NotApplicable('a part of the model reads an event') from None
    if any(isinstance(node, n.Call) and node.function in ('since', 'elapsed') for node in walk(bare.tree)):
        raise NotApplicable('a part of the model reads the history of a value')
    start = round(first.end * part, 9)
    if first.stop is not None:
        raise NotApplicable('the run stops')
    templates = templates_of(bare.tree)

    def carried(line):
        """Whether a line declares a value that a run can change: a flow changes a `readonly` value too."""
        plain = (
            replace(line, modifier='')
            if isinstance(line, n.Declaration) and line.modifier == 'readonly'
            else line
        )
        return is_stored(plain, templates)

    def literal(owner, name):
        """The value of the run at that time, as a text gives it."""
        reading, *_ = engine.read(first.record, first.program, [Key(owner, (name,))], [start])
        (value,) = reading.values
        if isinstance(value, bool) or not hasattr(value, '__float__'):
            return None
        shown = f'{decimal(Fraction(float(value)))} {reading.unit}'.strip()
        return lines(f'x = {shown}\n')[0].value

    def fixed(node):
        """Whether an expression has the same value at each time."""
        return is_literal(node) or isinstance(node, (n.Name, n.Bool, n.Text, n.Formula))

    def check(node):
        settings = [x for x in walk(node) if isinstance(x, n.Property) and x.path[-1] in SETTINGS]
        ranges = [b for x in walk(node) if isinstance(x, n.Range) for b in (x.low, x.high) if b is not None]
        if not all(map(fixed, [*(x.value for x in settings), *ranges])):
            raise NotApplicable('a setting or a range takes its value at the start')

    def moved(owner, line):
        """The line of a stored value, with the value at that time."""
        found = literal(owner, line.name) if carried(line) else None
        return line if found is None else replace(line, value=found)

    items, holders = [], {}
    for item in bare.tree.items:
        if isinstance(item, n.Entity) and item.name in templates:
            holders[item.name] = [m.name for m in item.members if carried(m)]
    for item in bare.tree.items:
        check(item)
        if isinstance(item, n.Table) and holders.get(item.template):
            raise NotApplicable('the members of a table hold stored values')
        found = item
        if isinstance(item, n.Entity) and item.name not in templates:
            found = replace(item, members=tuple(moved(item.name, m) for m in item.members))
        elif is_instance(item, templates):
            held = {name: literal(item.name, name) for name in holders[item.type.name]}
            held = {name: value for name, value in held.items() if value is not None}
            given = [x for x in item.properties if x.path not in {(name,) for name in held}]
            given += [n.Property((name,), value) for name, value in held.items()]
            found = replace(item, properties=tuple(given))
        elif isinstance(item, n.Declaration):
            found = moved('', item)
        items.append(found)
    later = lines(f'x = {start!r} h\n')[0].value
    tree = mapped(
        replace(bare.tree, items=tuple(items)), lambda x: n.Binary('+', x, later) if x == n.Name('t') else x
    )
    other = engine.answer(
        bare.written(tree, horizon=first.end - start, step=bare.configuration.numerics.max_step)
    )
    # With no event, each draw is one of a declared value: both runs make it, at their start.
    return differences(first.after(start), other, decided=lambda decision: decision.kind != 'draw')


def stages(program):
    """The origin of each stage of a program, in the order of the program."""
    return [
        step.origin
        for template in program.templates
        for event in template.events
        for step in event.steps
        if isinstance(step, After)
    ]


def stopped(case, engine, breakpoints):
    """The checkpoints of a run that stops at each breakpoint and goes on from each, and its record."""
    found, checkpoints = engine.run(case, breakpoints), []
    while isinstance(found, Checkpoint):
        checkpoints.append(found)
        found = engine.resume(case, found)
    return checkpoints, found


def where(expected, found):
    """Where two records differ first, as text."""
    for name in ('trace', 'histories', 'failure', 'manifest'):
        x, y = getattr(expected, name), getattr(found, name)
        if value_bytes(x) == value_bytes(y):
            continue
        if isinstance(x, tuple) and isinstance(y, tuple):
            for k, (one, other) in enumerate(zip(x, y)):
                if value_bytes(one) != value_bytes(other):
                    return f'{name}[{k}]: {str(one)[:300]}, and {str(other)[:300]}'
            return f'{name}: {len(x)} entries, and {len(y)}'
        return f'{name}: {str(x)[:300]}, and {str(y)[:300]}'
    return 'the same parts, in other bytes'


def resumed(case, engine):
    """**A run that stops and resumes** gives, byte for byte, the record of the run that does not stop: with a
    stop at the start of each stage, and at times between, which an event that changes nothing gives.

    "If you resume without an edit, the record is the record of the run that did not stop, bit for bit"
    (docs/language/numerics.md, "Reproducibility"). So there is no tolerance."""
    found, cases = [], [case]
    if case.made is None:
        cases.append(idle_text(case, moments(engine.answer(case), 2))[0])
    for asked in cases:
        origins = stages(asked.program)
        if not origins:
            continue
        try:
            checkpoints, record = stopped(asked, engine, [Breakpoint(origin) for origin in origins])
        except Exception as error:  # an engine that raises here has another answer than the run
            found.append(f'the run does not resume: {type(error).__name__}: {error}')
            continue
        expected = engine.answer(asked).record
        if checkpoints and value_bytes(record) != value_bytes(expected):
            found.append(f'after {len(checkpoints)} stops, {where(expected, record)}')
    return found


def resumed_elsewhere(case, engine, stop=0, hash_seed=4321):
    """**A checkpoint that another process resumes** gives, byte for byte, the record of the run that did not
    stop, also when the process hashes its texts in another order. The run of the whole model there gives these
    bytes too.

    "A run resumed from the file in another process makes the run again from that state alone, and gives the
    same record", and "The same run is deterministic" (docs/language/numerics.md, "Reproducibility"). So there is no tolerance. The process asks the public door,
    or the broken engine of `broken.py` that `engine` is."""
    origins = stages(case.program)
    expected = engine.answer(case).record
    first = engine.run(case, [Breakpoint(origin) for origin in origins]) if origins else expected
    for _ in range(stop):
        if isinstance(first, Checkpoint):
            first = engine.resume(case, first)
    with tempfile.TemporaryDirectory() as made:
        folder = Path(made)
        (folder / 'case').write_bytes(pickle.dumps(replace(case)))
        saved = isinstance(first, Checkpoint)
        if saved:
            engine.save(first, folder / 'checkpoint')
        fault = [engine.door.fault.__name__] if isinstance(engine.door, Broken) else []
        environment = {**os.environ, 'PYTHONHASHSEED': str(hash_seed), 'NAPKIN_STORE': 'off'}
        environment['PYTHONPATH'] = str(ROOT)
        done = subprocess.run(
            [sys.executable, '-m', 'tests.engine.relations.elsewhere', str(folder), *fault],
            env=environment, cwd=ROOT, capture_output=True, text=True, check=False,
        )  # fmt: skip
        if done.returncode:
            return [f'the other process failed: {done.stderr[-600:]}']
        here = value_bytes(expected)
        found = []
        if (folder / 'whole').read_bytes() != here:
            found.append('the whole run in another process has other bytes')
        if saved and (folder / 'resumed').read_bytes() != here:
            found.append(f'the run that resumes in another process has other bytes, from {first.stop}')
        return found
