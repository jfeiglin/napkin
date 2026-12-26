"""The moments of a run: what happens at one time, and when the next one is.

A **moment** is a time at which something happens. It has rounds. Each round runs the stages that are due (`stage`),
shares the rates again where a stage changed what they read (`settle`), and reads the conditions that a change
reached (`conditions`): a trigger that holds fires, a gate that holds lets its occurrence go on. The moment ends with
the first round that changes nothing.

Between two moments, `advance` takes the first thing of an **agenda** of four heaps: a stage that is due, a trigger
that is armed again at a time, the end of the step of a component, and the change of a watched condition. So each
independent part of a model costs what it does itself, and nothing costs per hour of the run.

An **occurrence** of an event has a frame of slots, laid out by its `Kind`: what the plan makes of the first
occurrence of an event for some entities serves all the later ones.
"""

from __future__ import annotations

import heapq
import math
from bisect import insort
from collections import Counter
from itertools import islice
from types import SimpleNamespace

from napkin.core.units import rational
from napkin.engine.failures import SimulationError, kind_of
from napkin.engine.timeline.plan import LATE, OPENED
from napkin.engine.timeline.run import Run as Start
from napkin.program import parts as p

from . import Mutual, NotCovered
from .cells import Cells, Group, Linked, own_scale
from .decide import Decision
from .emit import MISSING, NoValue
from .jets import INF
from .network import SIDE, FlowRule, Network
from .problem import Statement
from .state import Log
from .statements import Statements
from .watch import Watch


def latest(names, count):
    """The names of a table that came after the first `count`, in their order."""
    return [*islice(reversed(names), len(names) - count)][::-1]


class Kind(Linked):
    """The layout and the parts of the occurrences of one event of one receiver, for some entities as arguments."""

    def __init__(self, run, member, event, args, index, entry):
        cells, plan = run.cells, run.plan
        cells.enter(self)
        for part in plan.events[member, event][3].locals:
            if isinstance(part, p.Value) and isinstance(part.type, p.OccurrenceType):
                raise NotCovered('a reference to an occurrence')  # each occurrence has another
        before = len(plan.values), len(plan.distributions)
        made = plan.occurrence(member, event, index, args, run.now, read_entry=entry)
        self.id, self.member, self.event, self.scope, self.at = made.id, member, made.event, made.scope, {}
        self.selections = []
        mine = [n for n in latest(plan.values, before[0]) if n.startswith((made.id + '.', made.id + '|'))]
        mine += [
            n
            for n in latest(plan.distributions, before[1])
            if n.startswith(made.id + '.') and n not in plan.values
        ]
        self.at = {n: k for k, n in enumerate(mine)}
        self.tails = [n[len(made.id) :] for n in mine]
        self.keys = [plan.values[n].key if n in plan.values else None for n in mine]
        run.sync()
        self.started = self.at[f'{made.id}.started']
        first = made.initial[: len(made.event.params) + 3]  # the arguments, `started`, `done` and `active`
        self.first = [self.at[n] for n in first]
        self.stores = [self.at[n] for n in made.stores]
        self.frozen = [self.at[n] for n in dict.fromkeys((*made.formulas, *made.initial)) if n in self.at]
        value = run.statements.value
        self.cells, self.initial, self.changed = [], [], []
        for n in mine:
            v = plan.values.get(n)
            if n in plan.collections or (v is not None and v.kind in ('formula', 'described')):
                self.cells.append((self.at[n], cells.definition(n, self)))
                if n not in made.formulas and not n.endswith('actual_rate'):
                    self.frozen.append(self.at[n])
            elif v is not None and v.kind == 'changed':
                self.changed.append((self.at[plan.changed[n]], self.at[n]))
        for n in made.initial:
            v = plan.values.get(n)
            if v is None:
                self.initial.append(SimpleNamespace(at=self.at[n], given=plan.distributions[n]))
            elif v.kind != 'described':
                self.initial.append(
                    SimpleNamespace(
                        at=self.at[n],
                        given=None,
                        value=None if n in first else value(v.node, self),
                        ends=[None if x is None else value(x, self) for x in (v.lower, v.upper)],
                        scale=None if v.scale is None else value(v.scale, self),
                        unit=(cells.units.scale(v.unit) if v.unit else 1.0) if n in made.stores else None,
                        boolean=v.boolean,
                    )
                )
        self.flows = [FlowRule(cells, plan.flows[n], self) for n in made.flows]
        self.ends, self.ranks = [], []
        for end in ((store, side) for store in made.stores for side in SIDE):
            if end in plan.ends:
                e = plan.ends[end]
                capacity = None if e.capacity is None else self.at[e.capacity]
                self.ends.append((SIDE[end[1]], self.at[end[0]], self.at[e.request], capacity))
            if end in plan.rankings:
                self.ranks.append((SIDE[end[1]], self.at[end[0]], plan.rankings[end]))
        self.steps = [self.step(run, step, made.scope) for step in made.event.steps]

    def step(self, run, step, scope):
        """What a step of the event needs: a delay with its stage, or the test of a gate."""
        plan, statements = run.plan, run.statements
        if not isinstance(step, p.After):
            node = plan.bound(step.test, scope, step.origin)
            return SimpleNamespace(origin=step.origin, gate=run.cells.formula(node, self), delay=None)
        node = plan.bound(step.delay, scope, step.origin)
        return SimpleNamespace(
            origin=step.origin,
            gate=None,
            reads=run.cells.formula(node, self).reads,
            delay=statements.value(node, self),
            guard=None if step.guard is None else statements.bound(step.guard, scope, step.origin, self),
            body=statements.body(step.body, scope, self),
        )


class Occurrence:
    """An occurrence: its id, its kind and the base of its frame, its number, the step that it is at and when that
    is due, its flows, and the condition of the gate at which it waits."""

    __slots__ = (
        'args',
        'base',
        'done',
        'due',
        'flows',
        'gate',
        'id',
        'kind',
        'number',
        'point',
        'step',
    )


class Trigger(Linked):
    """A trigger: its rule, whether it is armed, when it is armed again after a time, how often it fired, and its
    conditions."""

    def __init__(self, run, rule):
        run.cells.enter(self)
        self.rule, self.armed, self.at, self.fired = rule, True, None, 0
        self.test = self.reset = None


class Phase:
    """Where a moment is, as data: the round, its stages in their order, and the next of them."""

    def __init__(self, setup):
        self.setup, self.opening, self.round, self.queue, self.k = setup, True, 0, [], 0
        self.at = 'setup' if setup else 'round'


class Run:
    """A run of a program under a configuration (see the module)."""

    def __init__(self, plan, breaks=None):
        self.started = Start(plan)  # the start of the present engine: its values, its bounds and its draws
        self.started.start()
        self.plan, self.breaks = self.started.plan, breaks
        # A request that reads a rate of the set of its own flow in the plan. The core joins fewer flows to one set, and
        # finds itself which of them read each other (`Mutual`).
        self.related = [error for error in self.plan.failures if kind_of(error) == 'rate_relation']
        self.plan.failures = [error for error in self.plan.failures if kind_of(error) != 'rate_relation']
        self.started.check()
        plan, self.configuration = self.plan, plan.configuration
        self.count, self.log = Counter(), Log(self)
        n = plan.numerics
        self.numerics = SimpleNamespace(
            rtol=n.rtol,
            atol_factor=n.atol_factor,
            crossing=n.crossing,
            max_step=n.max_step,
            horizon=plan.horizon,
        )
        self.now, self.again, self.owner, self.phase, self.begun = 0.0, False, '', None, False
        self.cells = Cells(self)
        self.cells.drawing = self.draw
        self.network = Network(self.cells, self.numerics)
        self.statements = Statements(self)
        self.stages, self.steps, self.hits, self.timers = [], [], [], []  # the agenda
        self.kinds, self.occurrences, self.framed, self.active = {}, {}, {}, Counter()
        self.waiting, self.made, self.selecting = [], 0, {}
        self.watches, self.free, self.todo, self.retry, self.searched = 0, [], {}, {}, 0
        self.moves, self.starting, self.story, self.telling = [], [], [], False
        self.kind = None
        self.link()

    # ---- the link

    def link(self):
        """The slots, the definitions, the flows and the statements of the program."""
        cells, plan, network, env = self.cells, self.plan, self.network, self.started.env
        # The plan finds these when they are first read, and some of them add values.
        triggers, checks, _, rankings, _ = plan.triggers, plan.checks, plan.asserts, plan.rankings, plan.sets
        for name in plan.values:
            cells.add(
                name, env.get(name, MISSING), self.started.bounds.get(name), own_scale(self.started, name)
            )
        for name, distribution in plan.distributions.items():
            if name not in cells.slot:
                cells.add(name, distribution)
        for rule in triggers:
            for name, _ in rule.captures:
                cells.add(name, MISSING)
        for end in plan.ends:
            self.endpoint(*end)
        for (store, side), items in rankings.items():
            network.ranks[SIDE[side], cells.slot[store]] = network.ranking(items, None, 0, '')
        self.flows = {
            name: FlowRule(cells, flow, None).make(0, name) for name, flow in list(plan.flows.items())
        }
        for flow in self.flows.values():
            network.join(flow)
        for name in list(plan.values):
            cells.declare(name)
        for declared in plan.solvers.values():
            network.join(Decision(cells, Statement(cells, declared)))
        self.triggers = [Trigger(self, rule) for rule in triggers]
        value = self.statements.value
        for k, trigger in enumerate(self.triggers):
            rule = trigger.rule
            trigger.test = self.watch(cells.formula(rule.test, None), 0, 'test', k)
            if rule.reset and rule.reset[0] == 'when':
                trigger.reset = self.watch(cells.formula(rule.reset[1], None), 0, 'reset', k)
            trigger.body = self.statements.body(rule.body, rule.scope, None)
            trigger.captures = [(cells.slot[n], value(node, None)) for n, node in rule.captures]
            trigger.after = value(rule.reset[1], None) if rule.reset and rule.reset[0] == 'after' else None
        self.checks = [
            (c, self.watch(cells.formula(c[2], None), 0, 'check', k)) for k, c in enumerate(checks)
        ]
        self.setup = self.statements.body(plan.program.setup, None, None)
        self.keep(i for i in range(len(cells.V)) if i not in cells.rates)
        for e in self.started.recorder.trace:
            if e.kind == 'draw':
                self.log.trace.append((e.t, e.round, e.kind, e.part, e.owner, e.details))
        self.telling = True

    def endpoint(self, store, side):
        """The network gets an endpoint of a stock of the program as the plan has it."""
        cells, e = self.cells, self.plan.ends[store, side]
        if store in cells.slot:
            capacity = None if e.capacity is None else cells.place(e.capacity, None)[1]
            self.network.ends[SIDE[side], cells.slot[store]] = cells.place(e.request, None)[1], capacity

    def sync(self):
        """The endpoints, and the capacities of the flows, of the program that the plan made since the last call:
        a statement of an event can open one."""
        cells, plan = self.cells, self.plan
        changes, plan.structure = plan.structure, []
        for what, about in changes:
            if what not in (OPENED, LATE):
                continue
            if not isinstance(about, str):
                self.endpoint(*about)
                continue
            flow = self.flows[about if about in self.flows else about.rsplit('.', 1)[0]]
            for c, one in zip(plan.flows[flow.name].connections, flow.connections):
                if c.capacity is not None and one.capacity is None:
                    one.capacity = cells.place(c.capacity, None)[1]
                    cells.touched[flow.primary] = None

    def watch(self, formula, b, what, which):
        """Watch a condition from now on, in a slot of its own."""
        cells = self.cells
        i = self.free.pop() if self.free else cells.add(None, MISSING)
        cells.V[i] = MISSING
        self.watches += 1
        watch = cells.watching[i] = Watch(cells, i, what, which, self.watches)
        cells.define(i, formula, b)
        cells.look[watch] = None
        return watch

    def unwatch(self, watch):
        """Nothing waits for a condition any more: its slot is free."""
        cells = self.cells
        watch.close()
        del cells.watching[watch.slot]
        cells.look.pop(watch, None)
        self.todo.pop(watch, None)
        cells.define(watch.slot, None, 0)
        self.free.append(watch.slot)

    # ---- occurrences

    def register(self, member, event, args):
        """Start an occurrence: its values in their order, its flows, and its first step."""
        cells, network, limits = self.cells, self.network, self.configuration.limits
        key = member, event
        mine = self.occurrences.setdefault(key, [])
        if len(mine) >= limits.max_occurrences or self.active[key] >= limits.max_active:
            raise SimulationError(f'{member}.{event}: too many occurrences', kind='occurrence_limit')
        entities = tuple(
            a for a, q in zip(args, self.plan.events[key][3].params) if isinstance(q.type, p.EntityType)
        )
        kind = self.kinds.get((key, entities))
        if kind is None:
            kind = self.kinds[key, entities] = self.kind_of(member, event, args, len(mine))
        self.active[key] += 1
        self.made += 1
        o = Occurrence()
        o.id, o.kind, o.base, o.number = f'{member}.{event}#{len(mine)}', kind, len(cells.V), self.made
        o.point, o.args, o.flows = ('occurrence', kind.id), tuple(args), []
        o.gate, o.done, o.step, o.due = None, False, 0, None
        V, b, now = cells.V, o.base, self.now
        cells.frames[o.id], self.framed[b] = kind.id, o
        for tail in kind.tails:
            cells.add(o.id + tail, MISSING)
        self.owner, self.kind = o.id, kind
        for i, v in zip(kind.first, (*args, now, False, True)):
            V[b + i] = v
        for source, i in kind.changed:
            cells.elapsed[b + source], V[b + i] = b + i, now
        for side, e, request, capacity in kind.ends:
            network.ends[side, b + e] = b + request, None if capacity is None else b + capacity
        for i, definition in kind.cells:
            cells.define(b + i, definition, b)
        for part in kind.initial:
            self.enter(o, b + part.at, part, b)
        self.keep(range(b, b + len(kind.at)))
        for side, e, items in kind.ranks:
            network.ranks[side, b + e] = network.ranking(items, kind, b, o.id)
        for rule in kind.flows:
            flow = rule.make(b, o.id + rule.flow.name[len(kind.id) :])
            V[flow.primary] = 0.0
            o.flows.append(flow)
            network.join(flow)
        mine.append(o)
        cells.members.setdefault(key, {})[o.number] = o
        self.entry('start', kind.event.origin, o.id, (('args', o.args),))
        for fold in list(cells.folds.get(('occurrences', *key), ())):
            fold.enter(o)
        self.again = True
        self.reach(o, 0)

    def enter(self, o, i, part, b):
        """The value i of an occurrence starts: its value, its range and its scale."""
        cells, V = self.cells, self.cells.V
        if part.given is not None:
            V[i] = part.given
            return
        v = V[i] if part.value is None else part.value(b)
        if part.value is not None and not part.boolean and v.__class__ is int:
            v = float(v)
        low, high = (end if f is None else f(b) for f, end in zip(part.ends, (-INF, INF)))
        cells.bounds[i] = low, high
        if part.scale is not None:
            cells.scales[i] = abs(float(part.scale(b)))
        elif part.unit is not None:
            cells.scales[i] = max(part.unit, abs(v), *(abs(x) for x in (low, high) if abs(x) < INF))
        v = cells.within(i, v, low, high)
        cells.mark(i)
        V[i] = v

    def kind_of(self, member, event, args, index):
        """The kind of an occurrence, from its first one. What it read is kept, so that a resumed run makes it
        again (`state.py`)."""
        cells, read = self.cells, {}

        def entry(n, scope):
            read[n] = v = cells.pull(cells.slot[n])
            return v

        size, self.telling = len(cells.V), False
        kind = Kind(self, member, event, args, index, entry)
        self.telling = True
        self.story.append(('kind', size, member, event, tuple(args), index, self.now, tuple(read.items())))
        return kind

    def remake(self, member, event, args, index, now, read):
        """Make a kind of the run that this one resumes."""
        self.now, known = now, dict(read)
        key = member, event
        entities = tuple(
            a for a, q in zip(args, self.plan.events[key][3].params) if isinstance(q.type, p.EntityType)
        )
        self.kinds[key, entities] = Kind(self, member, event, args, index, lambda n, scope: known[n])

    def reach(self, o, step):
        """The occurrence comes to a step: it waits at a gate, or for the time of a stage."""
        o.step, o.due = step, None
        if step >= len(o.kind.steps):
            self.finish(o)
            return
        found = o.kind.steps[step]
        if found.gate is not None:
            o.gate = self.watch(found.gate, o.base, 'gate', o)
            self.again = True
            return
        rated, others = self.reads_of(found.reads(o.base))
        if rated:  # it waits until the rates are shared again
            self.waiting.append((o, others))
        else:
            self.schedule(o)

    def reads_of(self, slots):
        """Whether these slots read the rate of a flow, and the values of the other slots that they read."""
        cells, seen, waiting, rated = self.cells, {}, list(slots), False
        while waiting:
            i = waiting.pop()
            if i in cells.rates:
                rated = True
            elif i not in seen:
                seen[i] = None
                if i in cells.cell:
                    waiting += cells.cell[i][2]
        return rated, [(i, cells.V[i]) for i in sorted(seen) if i not in cells.cell]

    def schedule(self, o):
        """The stage of an occurrence is due after its delay."""
        self.owner, self.kind = o.id, o.kind
        v = o.kind.steps[o.step].delay(o.base)
        if not 0 <= v < INF:
            raise SimulationError(f'the delay of {o.id} is {v}', kind='bad_duration')
        o.due = float(rational(self.now) + rational(v))
        heapq.heappush(self.stages, (o.due, o.number, o))

    def finish(self, o):
        """The occurrence ends: its values stay as they are, and its flows stop."""
        cells, network, kind, b = self.cells, self.network, o.kind, o.base
        for i in kind.stores:
            if b + i in network.met:
                v = cells.pull(b + i)
                if abs(v) > 2 * cells.tools.factor * cells.scales[b + i]:
                    raise SimulationError(
                        f'{o.id} cannot finish: its store still holds {v}', kind='retirement'
                    )
        frozen = [b + i for i in kind.frozen if b + i in cells.cell]
        for i in frozen:
            cells.pull(i)
        for i in frozen:
            if i in cells.cell:
                v = cells.pull(i)
                cells.define(i, None, 0)
                cells.write(i, v)
        for flow in o.flows:
            network.leave(flow)
        o.done = True
        self.active[kind.member, kind.event.name] -= 1
        done, active = kind.first[-2:]
        cells.write(b + done, True)
        cells.write(b + active, False)
        for rule in kind.selections:
            fold = self.selecting.pop((rule.number, b), None)
            if fold is not None:
                fold.drop()
        self.entry('finish', kind.event.origin, o.id)
        self.record()
        self.again = True

    def selection(self, rule, b):
        """The members among which a target selects, kept from its first use in a frame."""
        found = self.selecting.get((rule.number, b))
        if found is None:
            found = self.selecting[rule.number, b] = rule.fold(b)
        return found

    # ---- stages

    def each(self, body, b):
        """Run statements in a frame."""
        for origin, do in body:
            if self.breaks is not None and self.phase.at != 'conditions':
                self.breaks.statement(origin, b)
            do(b)

    def execute(self, body, b, owner, kind):
        """Run the statements of the setup, of a stage or of a firing: what it writes, moves and starts."""
        cells = self.cells
        self.moves, self.starting, self.owner, self.kind = [], [], owner, kind
        cells.old, cells.written, cells.defined = {}, {}, {}
        self.each(body, b)

    def commit(self, kind, part, owner):
        """The entry of a stage or of a firing, the moves that it made, and the occurrences that it started."""
        defined = self.cells.defined
        details = (('defines', tuple(defined.items())),) if defined else ()
        moves, starting = self.moves, self.starting
        if kind is not None:
            self.entry(kind, part, owner, details)
        for origin, amount, source, destination in moves:
            self.entry(
                'move',
                origin,
                self.owner,
                (('amount', amount), ('source', source), ('destination', destination)),
            )
        self.record()
        for member, event, args in starting:
            self.register(member, event, args)
            self.record()
        self.owner = ''

    def record(self):
        """Keep what was written since the last call, and the time of the last change of each value."""
        cells, now = self.cells, self.now
        old, cells.old = cells.old, {}
        for i, v in old.items():
            w = cells.V[i]
            if v is MISSING or w is MISSING or v.__class__ is not w.__class__ or v != w:
                cells.changed_at[i] = now
                self.log.change(i, now)
                if i in cells.elapsed:
                    cells.write(cells.elapsed[i], now)
        written, cells.written, cells.old = cells.written, {}, {}
        self.keep(written)
        for i in written:
            self.keep([r for r in cells.readers.get(i, ()) if cells.described(r)])

    def keep(self, slots):
        """The log keeps the values of slots now: of stored values, and of what a distribution says."""
        cells = self.cells
        for i in slots:
            if i in cells.cell:
                if cells.described(i):
                    self.log.write(i, self.now, cells.pull(i))
            else:
                self.log.write(i, self.now, cells.V[i])

    def entry(self, kind, part, owner, details=(), at=None):
        """An entry of the trace, at the present time or at a contact of a component before the next one."""
        inside = self.phase if at is None or at == self.now else None
        at = self.now if at is None else at
        self.log.trace.append((at, inside.round if inside else 0, kind, part, owner, details))

    def told(self, sets, t):
        """The entries of the declared solvers of some sets that solved since the last call, for the time t."""
        for made in sets:
            if made.decides and made.solved:
                declared, made.solved = made.statement.declared, 0
                self.entry('solve', declared.origin, declared.member, at=t)

    def draw(self, name, b, eligible=None):
        """The value of a draw that a stage makes, by the mode of the run."""
        d, cells, kind = self.plan.draws[name], self.cells, self.kind
        owner = self.owner or d.owner
        source = d.source if not isinstance(d.source, str) else cells.V[cells.slot_of(d.source, kind, b)]
        v = self.started.chance.value(source, f'{d.site}|{owner}', eligible, d.site)
        self.entry('draw', d.site, owner, (('value', v),))
        return v

    def stage(self, o):
        """Run the stage of an occurrence that is due, and go to its next step."""
        step = o.kind.steps[o.step]
        if self.breaks is not None:
            self.breaks.stage(o, step)
        self.owner, self.kind = o.id, o.kind
        ran = step.guard is None or step.guard(o.base)
        self.execute(step.body if ran else (), o.base, o.id, o.kind)
        self.commit('commit' if ran else None, step.origin, o.id)
        self.reach(o, o.step + 1)

    # ---- a moment

    def moment(self, setup=False):
        """Everything that happens at the present time."""
        phase = self.phase = self.phase or Phase(setup)
        now, crossing = self.now, self.numerics.crossing
        self.count['moments'] += 1
        if phase.at == 'setup':
            if self.breaks is not None:
                self.breaks.setup()
            self.execute(self.setup, 0, '', None)
            self.commit(None, '', '')
            self.again = False
            self.settle(False)
            phase.at = 'conditions'
            self.conditions()
            phase.at = 'round'
        while True:
            if phase.at == 'round':
                queue, limit = [], now + crossing if phase.opening else now
                while self.stages and self.stages[0][0] <= limit:
                    insort(queue, heapq.heappop(self.stages)[1:], key=lambda row: row[0])
                if not queue and not self.again and (phase.setup or not phase.opening):
                    break
                phase.round += 1
                if phase.round > self.configuration.limits.max_rounds:
                    raise SimulationError(f'more than {phase.round - 1} rounds at {now}', kind='round_limit')
                phase.first, phase.opening = phase.opening and not phase.setup, False
                self.again, phase.queue, phase.k, phase.at = False, [o for _, o in queue], 0, 'stages'
            while phase.k < len(phase.queue):
                self.stage(phase.queue[phase.k])
                phase.k += 1
            self.settle(phase.first)
            phase.at = 'conditions'
            self.conditions()
            phase.at = 'round'
        self.phase = None

    def settle(self, opening):
        """Share again the rates of the components that a change of the round reaches; at the opening of a moment also
        of those whose step ends there."""
        cells, network, hit = self.cells, self.network, {}
        network.written(cells.dirty)
        while cells.polled or cells.touched or network.new or network.left:
            polled, cells.polled = cells.polled, {}
            for i in polled:
                if i in cells.cell and i in cells.users:
                    if not cells.moving[i]:
                        cells.pull(i)
                    elif cells.cell[i][0].__class__ is Group:
                        cells.cell[i][0].renew()
            if cells.touched or network.new or network.left:
                hit.update(dict.fromkeys(network.relink()))
        self.record()  # the rates of the flows that left
        if opening:
            limit, kept = self.now + self.numerics.crossing, []
            while self.steps and self.steps[0][0] <= limit:
                row = heapq.heappop(self.steps)
                if row[2] == row[3].version and row[3].joins(self.now):
                    hit[row[3]] = None
                else:
                    kept.append(row)
            for row in kept:
                heapq.heappush(self.steps, row)
        dirty, cells.dirty = cells.dirty, {}
        for i in dirty:
            hit.update(cells.users.get(i, {}))
        for component in sorted((c for c in hit if c.version >= 0), key=lambda c: c.number):
            component.restart()
            for i in (*component.stocks, *component.outputs):
                cells.mark(i)
            self.plan_step(component)
        cells.V[0] = self.now
        cells.dirty, cells.polled = {}, {}
        waiting, self.waiting = self.waiting, []
        for o, others in waiting:
            if self.reads_of(o.kind.steps[o.step].reads(o.base))[1] != others:
                raise NotCovered('a delay that reads a rate, and a value that its round changes later')
            self.schedule(o)

    def plan_step(self, component):
        """The end of the present step of a component enters the agenda."""
        if component.end < self.numerics.horizon:
            heapq.heappush(self.steps, (component.end, component.number, component.version, component))

    def read(self, watch):
        """The answer of a condition now."""
        v = self.cells.pull(watch.slot)
        if v is MISSING:
            raise SimulationError(f'a condition has no value at {self.now}', kind='evaluation')
        return v

    def conditions(self):
        """Read the conditions that a change of the round reached; then fire, and let the gates go."""
        cells, now, crossing = self.cells, self.now, self.numerics.crossing
        look, cells.look = cells.look, {}
        due, self.retry = self.retry, {}
        gates, checks = [], []
        for watch in look:
            watch.reset(now)
            self.todo[watch] = None
            if watch.what in ('test', 'reset'):
                due[watch.which] = None
            else:
                (gates if watch.what == 'gate' else checks).append(watch)
        while self.timers and self.timers[0][0] <= now + crossing:
            due[heapq.heappop(self.timers)[1]] = None
        fires = []
        for k in sorted(due):
            trigger = self.triggers[k]
            if not trigger.armed:
                reset = trigger.rule.reset
                if reset is None:
                    trigger.armed = not self.read(trigger.test)
                elif reset[0] == 'when':
                    trigger.armed = bool(self.read(trigger.reset))
                else:
                    trigger.armed = now >= trigger.at - crossing
                if trigger.armed:
                    self.waits_anew(trigger)
            if trigger.armed and self.read(trigger.test):
                fires.append((k, trigger))
        ready = [watch for watch in sorted(gates, key=lambda w: w.which.number) if self.read(watch)]
        for watch in sorted(checks, key=lambda w: w.number):
            if not self.read(watch):
                raise SimulationError(
                    f'{self.checks[watch.which][0][0]} does not hold at {now}', kind='assertion'
                )
        for k, trigger in fires:
            self.fire(k, trigger)
        for watch in ready:
            o = watch.which
            self.unwatch(watch)
            o.gate, self.again = None, True
            self.reach(o, o.step + 1)

    def waits_anew(self, trigger):
        """A trigger is armed, or fired: its conditions are searched for another answer from now on."""
        for watch in (trigger.test, trigger.reset):
            if watch is not None:
                watch.reset(self.now)
                self.todo[watch] = None

    def fire(self, k, trigger):
        """A trigger fires: its captures, then its statements."""
        cells, rule = self.cells, trigger.rule
        trigger.fired += 1
        self.owner, self.kind = f'{rule.key}!{trigger.fired}', None
        owner = self.owner
        captured = [(i, f(0)) for i, f in trigger.captures]
        for i, v in captured:
            cells.write(i, v)
        self.record()
        self.execute(trigger.body, 0, owner, None)
        trigger.armed = False
        if trigger.after is not None:
            v = trigger.after(0)
            if not 0 <= v < INF:
                raise SimulationError(f'the time of the reset of {rule.key} is {v}', kind='bad_duration')
            trigger.at = float(rational(self.now) + rational(v))
            heapq.heappush(self.timers, (trigger.at, k))
        self.retry[k] = None
        self.waits_anew(trigger)
        self.again = True
        self.commit('fire', rule.origin, rule.member)

    # ---- the next moment

    def waits(self, watch):
        """The answer of a condition for which the run waits, or None."""
        if watch.what == 'gate':
            return True
        if watch.what == 'check':
            return False
        trigger = self.triggers[watch.which]
        if watch.what == 'reset':
            return None if trigger.armed else True
        return True if trigger.armed else False if trigger.rule.reset is None else None

    def seek(self, watch):
        """Search a condition over the present steps of what it reads, up to the first time at which it has the answer
        for which the run waits."""
        want = self.waits(watch)
        if want is None or watch.hit is not None or not self.cells.moving[watch.slot]:
            return
        if watch.items is None:
            watch.open()
        while True:
            limit = min([self.numerics.horizon, *(c.end for c in watch.components)])
            if limit <= watch.clear:
                return
            t = watch.search(limit, self.numerics.crossing)
            if t is None:
                return
            if watch.halts and t <= self.now:
                raise SimulationError(
                    f'{self.cells.names[watch.slot] or "a condition"}: a strict threshold on a value that moves has no '
                    'first instant',
                    kind='strict_threshold',
                )
            t, v = self.peek(watch, t)
            if watch.halts or v is MISSING or bool(v) is want:
                watch.hit = t
                heapq.heappush(self.hits, (t, watch.number, watch.version, watch))
                return

    def peek(self, watch, t, settled=False):
        """(the time, the answer of a condition there), a rounding later where the answer at the levels of that
        time is not yet the one of the sides that the search found."""
        cells, now, step = self.cells, self.now, 4e-16 * (1 + t)
        first = t
        while True:
            cells.now, cells.V[0] = t, t
            cells.epoch += 1
            v = cells.pull(watch.slot)
            held = v if settled else watch.held()
            if held is v or (held is not MISSING and v is not MISSING and held == v):
                break
            if t - first >= self.numerics.crossing or t >= self.numerics.horizon:
                break
            t, step = min(t + step, self.numerics.horizon), 4 * step
        cells.now, cells.V[0] = now, now
        cells.epoch += 1
        return t, v

    def advance(self):
        """The time of the next moment. Each component is integrated at least to there, and no further than it
        must be."""
        now, known, steps = self.now, self.numerics.horizon, self.steps
        if self.stages:
            known = min(known, self.stages[0][0])
        if self.timers:
            known = min(known, max(self.timers[0][0], now))
        held = []  # the steps that end just before the known moment, in a contact that is a part of it
        try:
            return self.found(known, held)
        finally:
            for row in held:
                heapq.heappush(steps, row)

    def found(self, known, held):
        """The time of the next moment, where `known` is that of the first that the agenda gives."""
        now, crossing, network = self.now, self.numerics.crossing, self.network
        steps, hits = self.steps, self.hits
        while True:
            while steps and steps[0][2] != steps[0][3].version:
                heapq.heappop(steps)
            while hits and hits[0][2] != hits[0][3].version:
                heapq.heappop(hits)
            end, change = steps[0][0] if steps else INF, hits[0][0] if hits else INF
            if now < end < known and steps[0][3].joins(known):
                held.append(heapq.heappop(steps))
            elif end <= now:
                if network.spent(steps[0][3]):
                    return now
                self.integrate(heapq.heappop(steps)[3])
            elif self.todo:
                todo, self.todo = self.todo, {}
                for watch in sorted(todo, key=lambda w: w.number):
                    if watch.version >= 0:
                        self.seek(watch)
            elif end < min(change, known):
                if network.spent(steps[0][3]):
                    known = end
                else:
                    self.integrate(heapq.heappop(steps)[3])
            elif change > known:
                return known
            else:
                return self.joined(max(change, math.nextafter(now + crossing, INF)), hits[0][3], known)

    def joined(self, t, watch, known):
        """The time of the moment of a change at t: that of the next known moment, where the change is within the
        tolerance of a contact before it and still holds there."""
        self.cells.look[watch] = None
        if t < known - self.numerics.crossing:
            return t
        if t >= known:
            return known
        there, here = self.peek(watch, known, True)[1], self.peek(watch, t, True)[1]
        return known if there is here or there == here else t

    def integrate(self, component):
        """The next step of a component. A step that fails ends the run where it starts."""
        try:
            component.next()
        except (SimulationError, NotCovered):
            self.now = max(self.now, component.end)
            raise
        self.plan_step(component)
        self.cells.V[0] = self.now
        self.cells.epoch += 1  # the slots held the values of trial states
        for watch in component.watches:
            self.todo[watch] = None

    # ---- the run

    def go(self):
        """Run to the horizon, or to the failure that stops the run (`log.failure`)."""
        horizon, cells = self.numerics.horizon, self.cells
        try:
            if not self.begun:
                self.begun = True
                self.moment(True)
            elif self.phase is not None:
                self.moment()
            while self.now < horizon:
                t = self.advance()
                self.now = cells.now = cells.V[0] = t
                cells.epoch += 1
                limit = t + self.numerics.crossing
                while self.hits and self.hits[0][0] <= limit:
                    _, _, version, watch = heapq.heappop(self.hits)
                    if version == watch.version:
                        cells.look[watch] = None
                self.moment()
        except (SimulationError, NoValue, Mutual) as error:
            if isinstance(error, Mutual):
                if not self.related:
                    raise
                error = self.related[0]
            details = tuple((getattr(error, 'details', None) or {}).items())
            self.log.failure = str(error), getattr(error, 'kind', 'evaluation'), details
        for component in self.network.components:
            component.record(min(self.now, component.end))
            if self.now >= component.kept:
                self.log.last(component)
        return self
