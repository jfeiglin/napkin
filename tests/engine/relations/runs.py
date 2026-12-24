"""One model, its run on an engine, and the comparison of two runs that must say the same.

- `Case` is a model as text, with its units and its tables. A seed makes its run a sampled run.
- `Engine` is the public door of the engine that a relation asks: `run`, `read` and `resume` of
  `napkin.engine`, and the file of a checkpoint of `napkin.session`. No relation reaches past it, so the same
  relations judge another engine behind the same door.
- `Answer` is what a record says: its decisions, its stop, and the values of each path at any time.
- `differences(a, b)` compares two answers.

**What must agree.** The decisions of a run are its starts, finishes, commits, firings, moves and draws. The
two runs make the same decisions at each part, for each owner, in the same order, and each draw gives the same
value. They stop with the same kind of failure, or neither stops. Each value of the first run has the value of
the second run at each time of a set of times: just after each moment, between two moments, and at a grid.

**The tolerance.** "Other runs agree within tolerance" (docs/language/numerics.md, "Reproducibility"). Two
causes set it. A decision is placed to within `crossing`, 1e-8 h, and a stock moves its rate times that. A
step of the integration keeps `rtol`, 1e-9 of the size of a value, and a run has many steps. `NEAR`, 1e-7,
holds ten of the first and a hundred of the second. The size of a value is its largest absolute value in the
run, and one of its declared unit at least.

A rate that moves agrees within `CURVE`, 1e-4 of its size. Inside a step the record holds "the cubic through what
local sharing gave at the step's start and at its three collocation nodes" (docs/engine/README.md): the cubic
keeps the amount that the flow carried in the step, and between the nodes it can miss the rate by more than
`NEAR`. The levels, which keep the amount, agree within `NEAR`.

Two times agree within `MOVED`, 1e-6 h: a level within `NEAR` of its size reaches a threshold that much earlier
or later where it moves by a tenth of its size in an hour. Within `MOVED` of a jump, each run can be on either
side of the jump: there the values agree when the two runs have a common value in the window.

"A breach below the band stops the run with `bad_setting`" (docs/engine/README.md, "A negative setting"), and the
band is 1e-9 of the scale of the setting. A setting that is a square of the time near its least value leaves that
band up to the square root of twice the band later than it leaves zero, 4.5e-5 h. So two such stops agree within
`BREACH`, 1e-4 h.
"""

from __future__ import annotations

import math
from copy import copy
from dataclasses import dataclass, field, replace
from functools import cached_property
from pathlib import Path

from napkin.model.compile import compile_text
from napkin.program import parts as p
from napkin.program.config import MEDIAN, SAMPLED
from napkin.program.record import Key, Unavailable
from tests.engine.relations import tree

DECISIONS = ('start', 'finish', 'commit', 'fire', 'move', 'draw')
NEAR = 1e-7  # of the size of a value
CURVE = 1e-4  # of the size of a rate
MOVED = 1e-6  # h
BREACH = 1e-4  # h, between two stops of the kind `bad_setting`
GRID = 12  # the times of the grid between 0 h and the end of the run
MOMENTS = 24  # the most moments at which the values are compared


class NotApplicable(Exception):
    """A relation says nothing about this model, with the reason."""


@dataclass(frozen=True)
class Case:
    """A model: its text, its units, its tables ({the file: its text}), and the seed of a sampled run (None: a
    median run). `horizon` (h), `step` (h) and `keys` (the values to record) take the place of those of the
    default run. A model that another front end `made` has a `program` and a `configuration`, and its name as
    `text`: only the relations between its runs read it."""

    text: str
    units: dict = field(hash=False)
    tables: dict = field(default_factory=dict, hash=False)
    seed: int | None = None
    horizon: float | None = None
    step: float | None = None
    keys: tuple[Key, ...] | None = None
    made: object = field(default=None, compare=False)

    @cached_property
    def tree(self):
        """The tree of the text, without what no run reads."""
        if self.made is not None:
            raise NotApplicable('the model has no text')
        return tree.read(self.text)

    @cached_property
    def model(self):
        return self.made or compile_text(self.text, self.units, tables=self.tables)

    def written(self, changed, **others):
        """The case of a changed tree."""
        return replace(self, text=tree.write(changed), **others)

    @property
    def program(self):
        return self.model.program

    @cached_property
    def configuration(self):
        found = self.model.configuration
        found = replace(found, mode=MEDIAN if self.seed is None else SAMPLED, seed=self.seed)
        if self.horizon is not None:
            found = replace(found, request=replace(found.request, horizon=self.horizon))
        if self.step is not None:
            found = replace(found, numerics=replace(found.numerics, max_step=self.step))
        if self.keys is not None:
            found = replace(found, request=replace(found.request, everything=False, keys=self.keys))
        return found

    @property
    def end(self):
        """The horizon of the run, in hours."""
        return self.configuration.request.horizon


class Engine:
    """The public door of an engine: `napkin.engine`, or `door`, an object with its functions."""

    def __init__(self, door=None):
        if door is None:
            from napkin import engine as door
        self.door = door
        self.answers = {}

    def run(self, case, breakpoints=()):
        return self.door.run(case.program, case.configuration, tuple(breakpoints))

    def resume(self, case, checkpoint):
        return self.door.resume(case.program, checkpoint)

    def read(self, record, program, keys, times):
        return self.door.read(record, program, keys, times)

    def save(self, checkpoint, path):
        """Write the file of a checkpoint."""
        from napkin.session import Session

        Session.restored(checkpoint.program, checkpoint).save(Path(path))

    def answer(self, case):
        """The answer to a case. An engine keeps it: many relations ask for the run of one text."""
        units = tuple(sorted((name, repr(unit)) for name, unit in case.units.items()))
        key = (case, units, tuple(sorted(case.tables.items())))
        if key not in self.answers:
            self.answers[key] = Answer(self, case, self.run(case))
        return self.answers[key]


@dataclass(frozen=True)
class Decision:
    """A decision of a run: its time, its kind, the origin of its part, its owner, and the value of a draw."""

    t: float
    kind: str
    part: str
    owner: str
    value: object = None

    @property
    def name(self):
        return self.kind, self.part, self.owner

    def __str__(self):
        drawn = '' if self.value is None else f' = {self.value}'
        return f'{self.kind} {self.part} of {self.owner or "the root"}{drawn} at {self.t!r} h'


class Answer:
    """What the record of a run says (see the module)."""

    def __init__(self, engine, case, record):
        self.engine, self.case, self.record = engine, case, record
        self.program, self.units, self.since = case.program, {}, 0.0
        failure = record.failure
        self.stop = None if failure is None else (failure.detail('kind'), float(failure.t))
        self.end = float(record.end)
        self.decisions = [
            Decision(float(e.t), e.kind, e.part, e.owner, e.detail('value') if e.kind == 'draw' else None)
            for e in record.trace
            if e.kind in DECISIONS
        ]

    @cached_property
    def keys(self):
        """The key of each named value of the run that a report can show: of the top level, of each member and
        of each occurrence, with the rates and the settings of its flows, the unknowns of its solvers, the
        status of the member, and the rates and the settings of each endpoint that the text sets."""
        found = [Key('', steps) for value in self.program.root for steps in steps_of(value)]
        started = {}
        for decision in self.decisions:
            if decision.kind == 'start':
                member, _, event = decision.owner.rpartition('#')[0].rpartition('.')
                started.setdefault((member, event), []).append(decision.owner)
        for template in self.program.templates:
            shared = [steps for part in (*template.values, *template.flows) for steps in steps_of(part)]
            shared += [
                (solver.name, unknown.name) for solver in template.solvers for unknown in solver.unknowns
            ]
            shared += [('status',)] if template.status is not None else []
            for member in template.members:
                found += [Key(member.id, steps) for steps in shared]
                for event in template.events:
                    names = [steps for part in (*event.params, *event.locals) for steps in steps_of(part)]
                    names += [(name,) for name in p.OCCURRENCE_PROPERTIES]
                    for owner in started.get((member.id, event.name), ()):
                        found += [Key(owner, steps) for steps in names]
        return tuple(found)

    def values(self, keys, times):
        """{the key: its values at the times}, each number a float in the canonical unit of its dimension."""
        found, times = {}, [self.since + t for t in times]
        for key, reading in zip(keys, self.engine.read(self.record, self.program, keys, times), strict=True):
            self.units[key] = unit = unit_of(self.program, reading.unit)
            found[key] = [_canonical(value, float(unit.scale)) for value in reading.values]
        return found

    def after(self, start):
        """The answer from a time on, with its time counted from there."""
        found = copy(self)
        found.since, found.end = start, self.end - start
        found.stop = self.stop and (self.stop[0], self.stop[1] - start)
        found.decisions = [replace(d, t=d.t - start) for d in self.decisions if d.t >= start]
        return found

    def unit(self, key):
        """The declared unit of a value (`napkin.program.parts.Unit`)."""
        if key not in self.units:
            self.values([key], [0])
        return self.units[key]


def unit_of(program, spelled):
    """The unit of a reading. The engine spells the unit of a time that it keeps (`h`) and of the rate of an
    endpoint (the unit of its stock per hour), also where the text writes no such unit."""
    try:
        return program.unit(spelled)
    except KeyError:
        amount = p.PLAIN if spelled == 'h' else program.unit(spelled.removesuffix('/h'))
        power = 1 if spelled == 'h' else -1
        return p.Unit(spelled, (*amount.dimension, ('time', power)), amount.scale)


def steps_of(part):
    """The steps from the owner of a part (a value or a flow) to each value that it names."""
    if isinstance(part, p.Value):
        shown = part.kind in (p.INPUT, p.STATE, p.FORMULA) and isinstance(
            part.type, (p.Number, p.Bool, p.EnumType, p.Text)
        )
        found = [(part.name,)] if shown else []
        for side in ('outflow', 'inflow'):
            end = getattr(part, side)
            if end is not None:
                set_here = [name for name in ('request', 'capacity') if getattr(end, name) is not None]
                found += [(part.name, side, name) for name in ('actual_rate', *set_here)]
        return found
    if not isinstance(part, p.Flow):
        return []
    fields = ('actual_rate', 'request', 'capacity')
    if part.legs:
        return [
            (part.name, 'served_fraction'),
            *((part.name, leg.name, x) for leg in part.legs for x in fields),
        ]
    return [(part.name, name) for name in fields]


def _canonical(value, size):
    if isinstance(value, (bool, str, Unavailable)) or not hasattr(value, '__float__'):
        return value
    return float(value) * size


def numeric(value):
    return isinstance(value, float)


def nearness(key):
    """The part of its size within which a value agrees."""
    return CURVE if key.steps[-1] in ('actual_rate', 'served_fraction') else NEAR


def times_of(answers, until):
    """The times at which to compare runs, up to a time: a grid, just after each moment, and between two
    moments. Of more than `MOMENTS` moments it takes as many, spread over the run."""
    moments = sorted({0.0, *(d.t for answer in answers for d in answer.decisions if d.t <= until)})
    apart = [t for t, before in zip(moments, (-1.0, *moments)) if t - before > 4 * MOVED]
    apart = apart[:: 1 + len(apart) // MOMENTS]
    after = [t + 2 * MOVED for t in apart]
    between = [(a + b) / 2 for a, b in zip(apart, [*apart[1:], until])]
    grid = [until * (k + 0.37) / GRID for k in range(GRID)]
    return sorted({t for t in (*after, *between, *grid, until) if 0 <= t <= until})


def same(x, y, slack):
    """Whether two values agree."""
    if numeric(x) and numeric(y):
        return x == y or abs(x - y) <= slack
    if isinstance(x, Unavailable) or isinstance(y, Unavailable):
        return isinstance(x, Unavailable) and isinstance(y, Unavailable)
    return x == y


def common(xs, ys, slack):
    """Whether two runs have a common value in a window: the ranges of their numbers meet, or a value that is
    no number is in both."""
    if all(map(numeric, (*xs, *ys))):
        return max(min(xs), min(ys)) - min(max(xs), max(ys)) <= slack
    return any(same(x, y, slack) for x in xs for y in ys)


def differences(
    first,
    second,
    *,
    name=str,
    part=None,
    keys=None,
    scaled=None,
    clock=1.0,
    until=math.inf,
    made=None,
    decided=None,
):
    """The differences between two answers, as texts (see the module): none when they agree.

    - `name` gives the name in the second answer of the path of a value or an owner of the first, and `part` that
      of the origin of a part (`name` by default).
    - `scaled` gives how many times as large a value of a dimension is in the second run (once by default), and
      a time of the second run is `clock` times that of the first.
    - `keys` are the values to compare, all by default, and `until` ends the comparison (h, in the first run).
    - `made` says of a decision of the first run whether the comparison reads it, and `decided` the same of the
      second run: all of them by default."""
    found = []
    stops = [None if a.stop is None else (a.stop[0], a.stop[1] / k) for a, k in ((first, 1), (second, clock))]
    ends = [t for _, t in filter(None, stops) if t <= until + MOVED]
    until = min(until, first.end, second.end / clock, *ends)
    if ends:
        there = [stop for stop in stops if stop is not None and apart(stop[1], until) <= 0]
        breaches = [stop[1] for stop in stops if stop is not None and stop[0] == 'bad_setting']
        if len(breaches) == 2 and abs(breaches[0] - breaches[1]) <= BREACH:
            there = stops
        if len(there) == 1:
            which, other = (
                ('the first', 'the second') if there[0] is stops[0] else ('the second', 'the first')
            )
            found.append(f'{which} run stops at {there[0][1]!r} h ({there[0][0]}), and {other} does not')
        elif there[0][0] != there[1][0]:
            found.append(f'at {until!r} h one run stops with {there[0][0]}, the other with {there[1][0]}')
    found += _decisions(
        first,
        second,
        name,
        part or name,
        clock,
        until - MOVED if ends else until,
        made,
        decided,
        scaled is None,
    )
    before = until - 2 * MOVED if ends else until
    if before < 0:
        return found
    keys = first.keys if keys is None else tuple(keys)
    names = {key: Key(name(key.owner), tuple(map(name, key.steps))) for key in keys}
    times = times_of((first,), before)
    xs, ys = first.values(keys, times), second.values(list(names.values()), [t * clock for t in times])
    doubtful = []
    for key in keys:
        factor = 1.0 if scaled is None else scaled(dict(first.unit(key).dimension))
        # A member of an enum is its name.
        xs[key] = [name(x) if isinstance(x, str) else x for x in xs[key]]
        other = [y / factor if numeric(y) else y for y in ys[names[key]]]
        peak = max((abs(x) for x in (*xs[key], *other) if numeric(x) and math.isfinite(x)), default=0.0)
        near = nearness(key)
        slack = near * peak
        far = [k for k, (x, y) in enumerate(zip(xs[key], other)) if not same(x, y, slack)]
        if far:
            slack = near * max(peak, float(first.unit(key).scale))
            far = [k for k in far if not same(xs[key][k], other[k], slack)]
        doubtful += [(key, k, xs[key][k], other[k], slack, factor) for k in far]
    told = set()
    for key, k, x, y, slack, factor in doubtful:
        if key in told:
            continue
        window = [t for t in (times[k] - MOVED, times[k], times[k] + MOVED) if 0 <= t <= before]
        mine = [name(x) if isinstance(x, str) else x for x in first.values([key], window)[key]]
        its = second.values([names[key]], [t * clock for t in window])[names[key]]
        if common(mine, [y / factor if numeric(y) else y for y in its], slack):
            continue
        told.add(key)
        by = f' (by {abs(x - y):.3g}, more than {slack:.3g})' if numeric(x) and numeric(y) else ''
        found.append(f'{key} at {times[k]!r} h: {_shown(x)}, and {_shown(y)}{by}')
    return found


def apart(s, t):
    """By how much two times differ past what the comparison allows: zero or less when they agree."""
    return abs(s - t) - MOVED - 1e-9 * abs(s)


def _shown(value):
    return f'no value ({value.reason})' if isinstance(value, Unavailable) else repr(value)


def _decisions(first, second, name, origin, clock, until, made, decided, valued):
    """The differences between the decisions of two answers up to a time (`valued`: the values of the draws
    too)."""
    mine = [
        replace(
            d,
            part=origin(d.part),
            owner=name(d.owner),
            value=name(d.value) if isinstance(d.value, str) else d.value,
        )
        for d in first.decisions
        if made is None or made(d)
    ]
    its = [replace(d, t=d.t / clock) for d in second.decisions if decided is None or decided(d)]
    streams = []
    for run in (mine, its):
        stream = {}
        for decision in run:
            stream.setdefault(decision.name, []).append(decision)
        streams.append(stream)
    found = []
    for part in dict.fromkeys((*streams[0], *streams[1])):
        ours, theirs = (stream.get(part, []) for stream in streams)
        for k in range(max(len(ours), len(theirs))):
            a, b = (run[k] if k < len(run) else None for run in (ours, theirs))
            if min(d.t for d in (a, b) if d is not None) > until - MOVED:
                break
            if a is None or b is None:
                found.append(f'only the {"second" if a is None else "first"} run has {a or b}')
            elif apart(a.t, b.t) > 0:
                found.append(f'{a} in the first run, at {b.t!r} h in the second')
            elif valued and not same(a.value, b.value, NEAR):
                found.append(f'{a} in the first run, {b.value!r} in the second')
            else:
                continue
            break
    return found or _order(mine, its, until)


def _order(first, second, until):
    """The first two decisions that each run makes at one time, in another order. The draws of declared values
    have no order: they follow the dependencies of the values, and each has its own place."""
    places, counts = {}, {}
    for place, decision in enumerate(second):
        count = counts[decision.name] = counts.get(decision.name, -1) + 1
        places[decision.name, count] = place
    counts, before = {}, None
    for decision in first:
        count = counts[decision.name] = counts.get(decision.name, -1) + 1
        if decision.t > until - MOVED:
            break
        if decision.kind == 'draw' and '#' not in decision.owner:
            continue
        place = places[decision.name, count]
        turned = before is not None and before[0].t == decision.t and place < before[1]
        if turned and second[place].t == second[before[1]].t:
            return [f'the first run makes {before[0]} before {decision}, and the second after it']
        before = decision, place
    return []
