"""Occurrences: the starts of events in a run, what each holds, and how it goes through its steps.

An occurrence is made when a start registers: at the commit of the stage or of the setup that queued
it, or at a firing of a trigger (`moment.py`). The plan gives it its values and flows under its id,
`receiver.event#n`, the n-th start of that event on that receiver from 0 (`plan.RunPlan.occurrence`).
Its entry gives them values in written order (D14): its parameters take the arguments, which the
caller evaluated (each within its parameter's entry bounds), `started` the time, `done` false and
`active` true, then each local and each plain setting of its flows its initializer, which reads what
is above it; a draw there is the occurrence's (`chance.py`), and a local distribution is its own. A
stored number of an occurrence takes its size there, and its bounds. A parameter is admitted within
the band of its bound (`Run.admitted`); a local starts as a write with no traffic does, on its bound
within the band of the value there (`Run.start_ranged`). Past the band, the run stops. Its flows join
the network at the settling of the round (`ways.py`).

Then it goes through its steps in order (spec, "Time, waiting and completion"):

- `after D` captures D when the step is reached, a finite duration from zero, and is due D later:
  its stage commits then (`moment.py`). D and the time at which it is due are the clock's
  (`moment.Clock`): D is evaluated in exact arithmetic and added to the time exactly, so 0.1 h and
  then 0.2 h is due at 0.3 h exactly, and the first round of a moment takes each step due within the
  time tolerance after it, as due at it; a step reached during the moment with a delay above zero
  is due later, at its own moment. Stages due together commit in the order in which their
  occurrences were made (D5). A D that reads a rate or a result takes them from the next settling
  (docs/design/decisions.md, change 27): a D that a stage reaches, from the new share of its round,
  and one that the conditions of a round reach (a start of a firing, a release), from the next new
  share, so that a solve that the round affects gives its settled answer; what else it reads is
  captured when the step is reached (`delays`);
- `until C` is a gate: the occurrence waits there until the conditions of a round find C true
  (`triggers.py`), and goes on in that round.

At the end of its steps it finishes normally (`complete`). Each of its stores that a flow or a move
met, its own or another occurrence's, must be empty, within the band of a residue of the store at
zero: the band of the store there, or the roundoff of the amounts that went through it
(`Books.band`, `Books.traffic`). Else the run fails and names the occurrence, the store, the amount
and its unit, and the time (retirement). Each of its formulas, the settings of its flows included,
keeps the value that it has then, or the reason why it has none (D7). Its flows leave the network at
the settling of the round, and read zero from then on. `done` becomes true and `active` false: the
occurrence is a stable record.

**A finished occurrence is frozen** (docs/design/decisions.md, change 24 b, amended at change 29). An assignment
and an authored move of any nonzero amount fail by name (`writable`). For each physical store of
a finished occurrence, `carried` counts the inventory through each side after retirement. The sum
over all its present connections and all elapsed segments has one conservation allowance in that
store's unit. A settled rate over no time transfers nothing. A flow joining or leaving cannot reset
the sum. The first excess ends the run with the responsible connection, direction and occurrence.

The limits of a runaway run (D6) are checked before each start: `max_occurrences` starts of one
event, and `max_active` occurrences of one event alive at once, whose message names the oldest
and the step at which it waits.
"""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass, field
from fractions import Fraction
from functools import cache
from itertools import pairwise

from ...core import expr as nodes
from ...core.errors import ExpressionError, digits
from ...core.units import rational
from ...program import parts as p
from ...program.record import Unavailable
from ..failures import NeedsSettlement, SimulationError
from ..locate import first_change
from .moment import Defined, in_unit, quantity, span
from .plan import CAPTURE, CHANGED, DESCRIBED, FORMULA, SIDES, STATE
from .reads import lazily


def _flow_of(plan, connection):
    """The flow of a connection: a directed flow is its own, a leg of a route or of a flow with legs
    is named after its flow."""
    return connection if connection in plan.flows else connection.rsplit('.', 1)[0]


@dataclass(eq=False)
class Live:
    """An occurrence in a run: its plan, its number of creation, the step that it is at (and the
    time at which that step is due, with a version for the schedule), whether it waits at a gate,
    whether it is active, and the stores of it that a flow or a move met."""

    plan: object
    number: int
    started: float
    step: int = 0
    due: float | None = None
    version: int = 0
    waiting: bool = False
    active: bool = True
    met: set = field(default_factory=set)

    @property
    def id(self):
        return self.plan.id


@dataclass
class Delay:
    """The bindings of a delay while it waits for a result.

    The delay uses the same reads as a stage: its captured values and definitions stand in for
    the stage's writes. The first read stops only if it actually asks for an unsettled result.
    Keep any draws made on the way. The next read sees the new share through those same bindings.
    """

    writes: dict = field(default_factory=dict)
    defined: set = field(default_factory=set)
    members: dict = field(default_factory=dict)
    rate_sides: dict = field(default_factory=dict)
    units: object = field(default=None, compare=False)  # derived by Run.units_for

    def value(self, run, node):
        def read(name):
            value = run.value(name, tx=self)
            if name in run.plan.draws:
                self.writes[name] = value
            return value

        return run.clock.value(node, read, run.now, comparisons=run.units_for(self).comparisons)

    def capture(self, run, node):
        """Keep the bindings the delay may read, without evaluating its formulas or draws.
        Follow collections directly: the expansion used for scheduling omits keys that are
        fixed under the current definitions, but a sibling stage can replace those definitions."""
        plan = run.plan
        pending, seen = sorted(nodes.names(node)), {'t'}
        while pending:
            name = pending.pop()
            if name in seen:
                continue
            seen.add(name)
            if name in plan.shared:
                continue  # the result as a whole comes from the new share
            if name in plan.draws:
                source = plan.draws[name].source
                if isinstance(source, str):
                    self.writes[source] = run.chance.distribution(source)
                continue
            value = plan.values[name]
            if name in run.frozen:
                self.writes[name] = run.frozen[name]
            elif value.kind == FORMULA:
                self.writes[name] = Defined(value.node)
                self.defined.add(name)
                sided = run._sides_of(name, run.now)
                if sided is not None:
                    self.rate_sides[name] = dict(sorted(sided.sides.items())), sided.arriving
                pending.extend(sorted(plan.reads(name)))
            elif value.kind in (STATE, CAPTURE, CHANGED):
                self.writes[name] = run.value(name)
                if value.kind == CAPTURE:
                    self.defined.add(name)
            elif value.kind == DESCRIBED:
                source, _ = plan.described[name]
                self.writes[source] = run.chance.distribution(source)
            elif name in plan.collections:
                collection = plan.collections[name]
                source = collection.source
                if source is None:
                    pending.extend(sorted(collection.reads(plan)))
                else:
                    if source not in self.members:
                        members = plan.members(source)
                        self.members[source] = len(members) if source[0] == 'occurrences' else tuple(members)
                    pending.extend(sorted(collection.consulted(plan)))


class Occurrences:
    """The occurrences of one run (see the module)."""

    def __init__(self, run):
        self.run, self.plan = run, run.plan
        self.live = {}  # id -> Live
        self.made = 0
        self.schedule = []  # (due, number, id, version) of the steps that wait for their time
        self.active = {}  # (member, event) -> id -> active occurrence, in creation order
        self.gates = {}  # id -> an occurrence that waits at a gate
        self.awaiting = []  # delays that wait for the round's settling (`delays`)
        # The stores of finished occurrences that a present connection may meet (`carried`), found
        # when first asked from the occurrences that the run holds (`watched`).
        self._watched = None
        self.transferred = {}  # (retired store, direction) -> amounts booked since retirement

    # ---- starts -----------------------------------------------------------------------------------

    def add(self, live):
        """Index a new or restored occurrence. The plan's occurrence history counts all starts."""
        self.live[live.id] = live
        if live.active:
            key = live.plan.member, live.plan.event.name
            self.active.setdefault(key, {})[live.id] = live

    def discard_starts(self, before):
        """A failed commit ends the run. Its declarations remain in the plan, but no child stays active."""
        for live in reversed(self.live.values()):
            if live.number <= before:
                break
            if live.active:
                self._retire(live)

    def _retire(self, live):
        live.active = False
        del self.active[live.plan.member, live.plan.event.name][live.id]

    def register(self, member, event, args, evidence=None):
        """A start becomes an occurrence (see the module); gives it."""
        run, plan = self.run, self.plan
        t = run.now
        index = len(plan.members(('occurrences', member, event)))
        self._limits(member, event, index)
        early = {}

        def read_entry(name, scope):
            # The reference is bound while the plan names the new occurrence's parts. Its key
            # may read a value captured earlier at this very entry. Evaluate that initializer once.
            owner = scope[3].owner
            if name in early:
                return early[name]
            if not name.startswith(owner + '.'):
                return run.value(name)
            declared = plan.values.get(name)
            if declared is not None and isinstance(declared.node, nodes.Const):
                return declared.node.value  # a parameter or built-in of this entry
            parts = plan.events[member, event][3].locals
            part = next((local for local in parts if f'{owner}.{local.name}' == name), None)
            if not isinstance(part, p.Value) or not isinstance(
                part.type, (p.Number, p.Bool, p.EnumType, p.Text)
            ):
                return run.value(name)
            expression = part.init.expr if part.kind == p.FORMULA else part.init
            node = plan.node(expression, scope, part.origin)
            number = lazily(node, lambda n: read_entry(n, scope), plan.units, t)
            if part.kind != p.FORMULA:
                early[name] = number
            return number

        named = len(plan.structure)
        made = plan.occurrence(member, event, index, args, t, read_entry=read_entry)
        run.opened(plan.structure[named:])  # what it opened of what was there before
        self.made += 1
        live = Live(made, self.made, t)
        self.add(live)
        for name in made.initial:
            self._enter(name, made, early)
        for name in made.stores:
            if name in plan.stocks:
                run.stock_state.open(name, run.env[name], node=plan.values[name].node)
                # It opens on the exact value of its initializer, which starts within its range too.
                self._ranged(name, run.env[name])
        for flow in made.flows:
            for connection in plan.flows[flow].connections:
                for end in (connection.source, connection.sink):
                    if end is not None:
                        # A store of an occurrence that it meets is retired as met (`complete`); one
                        # of a finished occurrence is watched from its settling on (`carried`).
                        self.met(end)
                        if self.frozen(end) is not None:
                            self.watched().add(end)
            run.flow_joins(flow)
        details = {'args': tuple(args)}
        if evidence is not None:
            origin, caller, arguments = evidence
            details['arguments'] = (
                origin,
                caller,
                tuple(
                    (param.name, *reads) for param, reads in zip(made.event.params, arguments, strict=True)
                ),
            )
        if made.references:
            details['references'] = made.references
        run.recorder.entry(t, 'start', made.event.origin, made.id, **details)
        run.changed.add(('occurrences', member, event))
        if run.moment.phase == 'conditions':
            run.moment.again = True
        self.reach(live, 0)
        return live

    def _enter(self, name, made, early):
        """One value of an occurrence takes its value at the entry, in written order: each of its
        initial values (`plan.Occurrence.initial`), which hold no `formula(...)` local, a retained
        calculation that is read where something reads it after the entry, so that it may name a local
        below it or a value that has none yet (spec.md:634, D14), and that freezes when its occurrence
        finishes (`complete`)."""
        run, plan = self.run, self.plan
        if name in plan.distributions:
            run.put(name, plan.distributions[name])  # a distribution of the occurrence, to draw from
            return
        value = plan.values[name]
        if value.kind == DESCRIBED:  # the `.mean` or the `.std` of a distribution of the occurrence
            run.recorder.add(name, run.now, run.chance.described(name), 0.0)
            return
        number = early[name] if name in early else run.initial(value.node)
        if not value.boolean and isinstance(number, int | float) and not isinstance(number, bool):
            number = float(number)
        if value.scale is not None:
            # Its own scale (`Run.own_scale`); its comparison floor is its event's (`floors.Floors`).
            run.scales[name] = float(run.truth(value.scale))
            plan.evaluated({name: abs(run.scales[name])})
        bounds = [None, None]
        for k, bound in enumerate((value.lower, value.upper)):
            if bound is not None:
                bounds[k] = run.range_endpoint(bound, run.truth)
        if bounds != [None, None] or name in made.stores:
            low, high, number = run.initial_range(name, *bounds, number)
            run.bounds[name] = low, high
            parameter = value.key.steps[0] in (each.name for each in made.event.params)
            number = self._ranged(name, number, parameter)
        if name in made.stores:
            unit = plan.units.scale(value.unit) if value.unit else 1.0
            size = max([unit, abs(number)] + [abs(b) for b in bounds if b is not None and math.isfinite(b)])
            run.sizes[name] = size
            run.recorder.tolerance[name] = run.amount_tolerance(name)
        run.put(name, number)
        run.recorder.add(name, run.now, number, 0.0)

    def _ranged(self, name, number, parameter=False):
        """The number with which a value of an occurrence with a range starts (see the module): a
        parameter `number` within the band of its bound (`Run.admitted`), a local on its bound within
        the band of the value there (`Run.start_ranged`). Past the band, the run stops."""
        run, plan = self.run, self.plan
        low, high = run.bounds[name]
        if parameter:
            kept = number if run.admitted(name, low, high, number) else None
        else:
            kept = run.start_ranged(name, number)
        if kept is None:
            raise SimulationError(
                f'{name} = {quantity(plan, name, number)} is outside its range '
                f'{span(plan, name, low, high)} at t = {digits(run.now)} h',
                kind='outside_range',
            )
        return kept

    def _limits(self, member, event, starts):
        """`max_occurrences` and `max_active` (D6), before one more start."""
        limits, t = self.run.plan.configuration.limits, self.run.now
        name = f'{member}.{event}'
        if starts >= limits.max_occurrences:
            raise SimulationError(
                f'{name} would start {starts + 1} times by t = {digits(t)} h: the limit max_occurrences '
                f'is {limits.max_occurrences} starts of one event',
                kind='occurrence_limit',
            )
        active = self.active.get((member, event), {})
        if len(active) >= limits.max_active:
            oldest = next(iter(active.values()))
            raise SimulationError(
                f'{len(active)} occurrences of {name} are active at once (max_active = '
                f'{limits.max_active}) and one more starts at t = {digits(t)} h. The oldest, {oldest.id}, '
                f'started at {digits(oldest.started)} h and waits at {self._where(oldest)}.',
                kind='occurrence_limit',
            )

    def _where(self, live):
        """The step at which an occurrence waits, for a message."""
        step = live.plan.event.steps[live.step]
        if isinstance(step, p.Until):
            return f'`until {nodes.notation(step.test.node)}` (step {live.step + 1})'
        due = f', due at {digits(live.due)} h' if live.due is not None else ''
        return f'`after {nodes.notation(step.delay.node)}` (step {live.step + 1}{due})'

    # ---- steps ------------------------------------------------------------------------------------

    def reach(self, live, index):
        """An occurrence comes to its step `index`: a delay is captured, a gate waits, or it
        finishes."""
        run = self.run
        live.step, live.waiting, live.due = index, False, None
        live.version += 1
        self.gates.pop(live.id, None)
        steps = live.plan.event.steps
        if index >= len(steps):
            self.complete(live)
            return
        step = steps[index]
        if run.moment.phase == 'conditions':
            run.moment.again = True
        if isinstance(step, p.Until):
            live.waiting = True
            self.gates[live.id] = live  # its condition is watched from the end of the moment
            return
        node = self.plan.bound(step.delay, live.plan.scope, step.origin)
        delay = Delay()
        try:
            duration = delay.value(run, node)
        except NeedsSettlement:
            delay.capture(run, node)
            self.awaiting.append((live, live.version, node, step, delay))
        else:
            self._schedule(live, duration, step)

    def _schedule(self, live, delay, step):
        """A step is due `delay` after now, by the clock (`moment.Clock`)."""
        run = self.run
        if (
            isinstance(delay, bool)
            or not isinstance(delay, int | float | Fraction)
            or not math.isfinite(delay)
            or delay < 0
        ):
            shown = in_unit(self.plan.units, float(delay) if isinstance(delay, Fraction) else delay, 'h')
            raise SimulationError(
                f'the delay {nodes.notation(step.delay.node)} of {live.id} must be a duration that is not '
                f'negative, and is {shown} at t = {digits(run.now)} h',
                kind='bad_duration',
            )
        live.due = run.clock.later(run.now, delay)
        heapq.heappush(self.schedule, (live.due, live.number, live.id, live.version))

    def delays(self):
        """After the settling of a round: each delay that waits for rates and results takes its
        value, from what it captured and what settled, and its stage is due that much later."""
        waiting, self.awaiting = self.awaiting, []
        for live, version, node, step, delay in waiting:
            if live.version == version:
                self._schedule(live, delay.value(self.run, node), step)

    def next_due(self):
        """The time of the next step that waits for its time, or None."""
        schedule = self.schedule
        while schedule and schedule[0][3] != self.live[schedule[0][2]].version:
            heapq.heappop(schedule)
        return schedule[0][0] if schedule else None

    def due(self, t, opening):
        """The occurrences whose steps are due at the moment of time t, in the order in which they
        were made (D5): by the clock (`moment.Clock`), as the moment begins (`opening`, its first
        round) or within it."""
        found, clock = [], self.run.clock
        while self.next_due() is not None and clock.due(self.schedule[0][0], t, opening):
            _, _, occ, _ = heapq.heappop(self.schedule)
            found.append(self.live[occ])
        return sorted(found, key=lambda live: live.number)

    def met(self, store):
        """A move or a flow meets a store: one of an occurrence must be empty when it finishes."""
        if store not in self.plan.stocks:
            return
        found = self.plan.values.get(store)
        owner = found.key.owner if found is not None and found.key is not None else ''
        if owner in self.live:
            self.live[owner].met.add(store)

    def frozen(self, name):
        """The finished occurrence that owns an engine name, or None: its values are frozen."""
        owner = self.plan.occurrence_of(name)
        live = self.live.get(owner) if owner is not None else None
        return owner if live is not None and not live.active else None

    def writable(self, name, writer, amount=None):
        """The one check of a write or a transfer that lands on an engine name (see the module): an
        assignment (`amount` None) always writes, and an authored move writes for any nonzero amount.
        A write to a value of a finished occurrence fails the run, naming the value, its occurrence
        and the writer."""
        owner = self.frozen(name)
        if owner is None:
            return
        if amount == 0:
            return
        raise SimulationError(
            f'{writer}: {name} belongs to the finished occurrence {owner}, which is frozen', kind='frozen'
        )

    def watched(self):
        """The stores of finished occurrences that a present connection may meet: kept as stores
        finish and flows join (`complete`, `register`), and found once from the finished occurrences
        by a run that a checkpoint restored, which keeps no more than its occurrences (`saved.py`)."""
        if self._watched is None:
            self._watched = {store for live in self.live.values() if not live.active for store in live.met}
        return self._watched

    def carried(self, start, end):
        """Book each direction's inventory since retirement over the accepted segment. An amount
        allowance belongs to the store and covers all segments and all its connections."""
        if end <= start or not self.watched():
            return
        run = self.run
        crossings, watched, windows = [], {}, {}
        for store in sorted(self.watched()):
            present = False
            allowance = rational(self.plan.numerics.atol_factor) * rational(run.own_scale(store))
            for side in SIDES:
                shares = []
                for connection in self.plan.incident(store, side):
                    way = run.ways.instance_of(_flow_of(self.plan, connection))
                    if way is None:
                        continue
                    if connection not in watched:
                        watched[connection] = way, cache(way.watch_leg(connection, start))
                    shares.append(connection)
                if not shares:
                    continue
                present = True
                key = store, side
                # Segment edges are chosen on the incoming trajectories. A cut never samples a
                # replacement occurrence or any allocation installed by the next stage.
                edges = sorted(
                    {
                        start,
                        end,
                        *(at for c in shares for at in watched[c][0].breaks(start, end)),
                    }
                )
                exact, measured = self.transferred.get(key, (0, 0))
                for a, b in pairwise(edges):
                    portions = [watched[c][1](a, b) for c in shares]
                    fixed, curved = map(sum, zip(*portions))
                    remaining = allowance - exact - fixed
                    if float(measured + curved) > float(remaining) if measured or curved else remaining < 0:
                        left = max(0, allowance - exact - measured)

                        def excess(t):
                            return float(sum(sum(watched[c][1](a, t)) for c in shares) - left)

                        if not left:
                            at = a
                        elif excess(b) <= 0:
                            at = b
                        else:
                            # The amount rises through the allowance: its root, placed as every
                            # root of a crossing is (`locate.first_change`).
                            at = first_change(excess, a, b, held=None)
                        # A leg that starts at zero can still cause this crossing. A permanently
                        # idle leg has no positive measure anywhere on the offending smooth span.
                        contributors = [c for c, part in zip(shares, portions) if sum(part) > 0]
                        crossings.append((at, store, side, contributors))
                        break
                    exact += fixed
                    measured += curved
                windows[key] = exact, measured
            if not present:
                self.watched().discard(store)
        cutoff = min((item[0] for item in crossings), default=end)
        if not crossings:
            self.transferred.update(windows)
            return
        violations = tuple(
            (store, side, c)
            for at, store, side, contributors in crossings
            if run.clock.within(at, cutoff)
            for c in contributors
        )
        self._violation(cutoff, violations)

    def _failure(self, cutoff, violations):
        run = self.run
        messages = []
        for store, side, connection in violations[:5]:
            rate = f'{connection}.actual_rate'
            amount = in_unit(self.plan.units, run.value(rate, cutoff), self.plan.values[rate].unit)
            direction = 'out of' if side == 'outflow' else 'into'
            owner = self.frozen(store)
            messages.append(
                f'the flow {connection} carries {amount} {direction} {store} at t = {digits(cutoff)} h: '
                f'{store} belongs to the finished occurrence {owner}, which is frozen'
            )
        if len(violations) > 5:
            messages.append(f'{len(violations) - 5} more violations')
        return SimulationError('; '.join(messages), kind='frozen', details={'violations': violations})

    def _violation(self, cutoff, violations):
        problem = self._failure(cutoff, violations)
        self.run.ways.cut(cutoff)
        self.run.stand_at(cutoff)
        raise problem

    def waiting(self):
        """The occurrences that wait at a gate, in the order in which they were made."""
        return sorted(self.gates.values(), key=lambda live: live.number)

    # ---- the finish ---------------------------------------------------------------------------------

    def _traffic(self, store, t):
        """The amounts in and out of a store at t (`Books.traffic`): what the legs of its set carried
        since the books last read it, and its moves so far; for a store that no set holds, its moves."""
        run = self.run
        way = run.ways.instance_of(store)
        return run.books.moved(store) if way is None else run.books.traffic(store, way, t)

    def complete(self, live):
        """Normal completion (see the module)."""
        run, plan, t = self.run, self.plan, self.run.now
        made = live.plan
        books = run.books
        for store in made.stores:
            if store not in live.met:
                continue
            left = float(run.value(store))
            # Empty within the band of a residue of the store at zero. Its traffic is read only past
            # the band of the store there.
            if abs(left) <= books.band(store, 0.0, left):
                continue
            if abs(left) > books.band(store, 0.0, left, self._traffic(store, t)):
                raise SimulationError(
                    f'{made.id} cannot finish at t = {digits(t)} h: its store {store} still holds '
                    f'{quantity(plan, store, left)}. Wait for it to drain, move the rest to a named stock, '
                    'or send it to SINK.',
                    kind='retirement',
                )
        # What is a formula at the finish freezes: a stage may have given a request or a capacity a
        # formula, or a number in place of one. Its floor stays its event's (`floors.Floors`).
        observations = {}
        for name in dict.fromkeys((*made.formulas, *made.initial)):
            found = plan.values.get(name)  # none for a distribution-valued local
            if found is None or found.kind != FORMULA:
                continue
            try:
                frozen = run.value(name, observations=observations)
            except (ExpressionError, ArithmeticError, SimulationError) as problem:
                frozen = Unavailable(
                    f'{name} was not available when {made.id} finished at t = {digits(t)} h: {problem}'
                )
            run.freeze(name, frozen)
            run.recorder.add(name, t, frozen, 0.0)
        for flow in made.flows:
            run.flow_leaves(flow)
        plan.finished(made.id)
        self._retire(live)
        # A flow of another occurrence that still meets one of its stores writes it where it carries
        # a rate, from the settling of this round on (`carried`).
        self.watched().update(
            store for store in made.stores if any(plan.incident(store, side) for side in SIDES)
        )
        for name, value in ((f'{made.id}.done', True), (f'{made.id}.active', False)):
            run.put(name, value)
            run.recorder.add(name, t, value, 0.0)
            run.changed.add(name)
        run.changed.add(('occurrences', made.member, made.event.name))
        details = (
            {'reads': tuple((name, tuple(reads)) for name, reads in observations.items())}
            if observations
            else {}
        )
        run.recorder.entry(t, 'finish', made.event.origin, made.id, **details)
        if run.moment.phase == 'conditions':
            run.moment.again = True
