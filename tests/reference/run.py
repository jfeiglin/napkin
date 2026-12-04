"""Running a description: what happens at one time, and between two times.

The run goes from moment to moment. A moment is a time at which something discrete can happen.

At a time, rounds (`Run._moment`). One round is:

1. *Stages.* The stages that are due when the round begins commit one after the other (decision
   D5), the stage of the occurrence that started first going first. A later stage sees what an
   earlier one committed: from 20 g, a stage that sets 8 g and then one that adds 4 g leave 12 g.
   A commit publishes the stage's writes and registers the occurrences that it queued; an
   occurrence that has no step left finishes, and its record freezes (decision D7). A write to a
   finished occurrence fails the run (docs/design/decisions.md, change 24 b): an assignment to its field, a move of an
   authored nonzero amount into or out of its store, or a computed flow whose cumulative amount
   in either direction exceeds the store’s allowance (`_frozen_transfer`).
2. *Settle.* Each affected solver shares its results once (`network.settle`). Until then stages
   read the previous settlement's rates and results at this time, also through a formula. A flow
   that joined reads zero. A flow that left keeps its rate until the settlement.
3. *Delays.* A next delay that reads a computed result is finished with the settled result.
4. *Conditions.* Triggers, resets and gates are all read on the settled state; then the firings
   and the released gates take effect, in a fixed order.

A further round follows when anything is due at the same time or was registered in step 4. Setup
is round zero: its statements commit as one stage, then the rates settle and the triggers get their
first check. Three limits protect a run (decision D6): `max_occurrences`, `max_active` and
`max_rounds`, each a field of `Config`.

A breakpoint (`Config.breakpoints`, docs/design/decisions.md, change 15) stops the run before a
statement of a stage, before a stage, or before the first stage of an occurrence of an event, and
`Run.edit` then changes live stored values: of the type and in the range of the value, never of a
finished occurrence, each edit in `edit_log` and in the trace, and a store's edit in the books as a
transfer from or to outside. `Run.resume` runs the paused stage again from its start with the draws
that it made, and applies the edits of each stop of that stage at the stop, in order: an edit inside
a stage joins that stage's writes (the stage sees it, the others when it commits), so two stops in
one stage neither lose the first edit nor apply it twice. An edit before a stage, between two
commits, commits at once. Untouched, the run is the run with no breakpoint: one draw, one child, one
transfer. (The oracle runs the paused stage again from its start, on the state that the stop left
unchanged and with its kept draws, which is the same as going on in place.)

Between two moments every rate is constant, or a known polynomial in time, and each store is
integrated exactly (`network.motion`). The next moment is the earliest of: a stage that is due,
a reset timer, the first contact of a watched condition with its boundary, a store that meets a
bound, and the horizon.
"""

import dataclasses
import hashlib
import itertools
from collections import Counter
from fractions import Fraction
from statistics import NormalDist
from typing import NamedTuple

from . import network
from .errors import Diagnostic, FrozenTransfer, NotCovered, Paused, PlacementConflict, RunFailed
from .evaluate import (
    SINK,
    SOURCE,
    UNSET,
    Bound,
    Cell,
    Coll,
    Departure,
    End,
    Ent,
    Ev,
    Failed,
    FlowRT,
    FormulaV,
    LegRT,
    NeedsSettle,
    Occ,
    Pending,
    Res,
    Scope,
    View,
    label,
    largest,
)
from .exact import solve_affine
from .model import (
    After,
    Assign,
    Branch,
    Config,
    E,
    Flow,
    Move,
    Start,
    Switch,
    Until,
    lit,
    number,
    scale_of,
    show,
)
from .poly import Irrational, Poly, plain
from .stocks import planned_stocks

_MISSING = object()
BUILTIN = ('started', 'done', 'active')


class Entry(NamedTuple):
    """One entry of the trace: its kind ('start', 'done', 'stage' for a stage that ran its body,
    'skip' for one whose guard was false, 'fire', 'solve', 'draw', 'move', 'release',
    'edit', 'moment'), the time, the occurrence, member, trigger or solver that it is about, the step of a
    stage, the round of its time (0 is the setup), and the origin of its part in a program."""

    kind: str
    t: Fraction
    label: str
    step: object = None
    round: int = 0
    origin: str = ''
    placements: tuple = ()
    reason: str = ''
    violations: tuple = ()
    attempts: tuple = ()


def _allowance_root(volume, remaining, lo, hi):
    """A rational point or enclosing interval for the first excess of a positive amount."""
    if not remaining:
        return lo, lo
    residual = volume - (volume(lo) + remaining)
    if len(residual.c) <= 3:
        root = residual(Poly([lo, 1])).first_root()
        if isinstance(root, Fraction):
            return lo + root, lo + root
    # Higher degrees can have an irrational root. Keep both bounds so a nearby
    # crossing-window edge cannot accidentally select or omit a violation.
    while hi - lo > Fraction(1, 10**18):
        middle = (lo + hi) / 2
        sign = residual(middle)
        if not sign:
            return middle, middle
        if sign > 0:
            hi = middle
        else:
            lo = middle
    return lo, hi


class Tx:
    """The uncommitted work of one stage: its writes, its moves and the starts that it queued."""

    def __init__(self, occ=None):
        self.occ = occ
        self.writes = {}
        self.moves = []
        self.starts = []
        self.edited = []  # each staged edit and its contribution from outside, in order


@dataclasses.dataclass(eq=False)
class Trig:
    """The state of one trigger on one receiver."""

    ent: Ent
    event: object
    decl: object
    index: int
    armed: bool = True
    rearm_at: object = None
    caps: dict = dataclasses.field(default_factory=dict)
    blocked_at: object = None
    firings: int = 0

    @property
    def label(self):
        """The name of the trigger, such as `grinder.refill.when[0]`."""
        return f'{self.ent.id}.{self.event.name}.when[{self.index}]'


class Unavailable:
    """What a report shows for a read that has no value at that time: the reason, and no value."""

    def __init__(self, reason):
        self.reason = reason

    def __repr__(self):
        return f'unavailable ({self.reason})'

    def __eq__(self, other):
        return isinstance(other, Unavailable)

    __hash__ = None


class Run:
    """One run of a model: `Run(model, config).run()`, then read its record with `read`."""

    def __init__(self, model, config=None, **options):
        self.model = model
        self.config = config or Config(**options)
        if self.config.horizon is not None:
            self.config.horizon = number(self.config.horizon)
        self.view = View()
        self.ents, self.tables = {}, set()
        self.flow_at = {}  # (owner, name) -> FlowRT, for every flow ever made
        self.fields = {}  # Cell -> its declaration
        self.transferred, self.own_scales = {}, {}
        # What the floors read (docs/language/numerics.md): what the program can make, never the
        # state of the run. Any occurrence of an event and its parts (`any_occurrence`), numbered
        # apart from the run's; the formula that each value is declared with, once the setup has
        # made them all; each definition that a stage can make (`definitions_of`).
        self.anyone, self.any_numbers = {}, itertools.count(-1, -1)
        self.declared_formulas, self.made_definitions = None, None
        self.stores = set()  # cells that hold stock: an end of a flow or of a move
        self.triggers, self.scheduled, self.awaiting = [], [], []
        self.ledger, self.trace, self.frames, self.draws = [], [], [], []
        self.cache = {}
        self.components, self.component_of, self.solved_cells, self.settling = [], {}, set(), None
        self.moving, self.stops = [], []
        self.contacts, self.bound_contacts, self.contact_levels = [], [], {}
        self.contact_targets = {}
        self.departures = {}
        self.flow_numbers, self.occ_numbers = itertools.count(), itertools.count(1)
        self.sites = _sites(model)
        self.error = self.paused = None
        self.held = None  # the rest of a round that a prompt paused, its paused stage first
        self.kept_draws, self.stage_draws = {}, {}
        # Breakpoints: the live list, which a caller may change at a stop; where the run stopped,
        # with the stage's work then (None before a stage) and the edits made there; each stop that
        # the stage that runs again has passed, by (occurrence, step, origin), with its edits.
        self.breakpoints = list(self.config.breakpoints)
        self.stopped, self.stop_edits, self.passed = None, [], {}
        self.edit_log = []
        self.phase = 'setup'
        self.rounds, self.again = 0, False
        self._setup()

    # --- setup -----------------------------------------------------------------------------------

    def _setup(self):
        m, cells = self.model, self.view.cells
        created = Counter()
        for inst in m.instances:
            if inst.id in self.ents:
                raise Diagnostic(f'two instances are named {inst.id}')
            self.ents[inst.id] = Ent(inst.id, m.templates[inst.template], created[inst.template])
            created[inst.template] += 1
            if '.' in inst.id:
                self.tables.add(inst.id.split('.')[0])
        for inst in m.instances:  # starting values follow their dependencies, not the written order
            ent = self.ents[inst.id]
            for f in ent.template.fields:
                self.fields[Cell(ent, f.name)] = f
                cells[Cell(ent, f.name)] = Pending(
                    lambda ent=ent, inst=inst, f=f: self._start_value(ent, inst, f)
                )
        for c in list(cells):
            self.force(c)
        for ent in self.ents.values():
            for decl in ent.template.flows:
                self._make_flow(decl, ent, Scope(ent))
        for ent in self.ents.values():
            for f in ent.template.fields:
                self._endpoints(Cell(ent, f.name), f, Scope(ent))
            for ev in ent.template.events:
                self.view.occs[ent, ev.name] = []
                self.triggers += [Trig(ent, ev, tr, i) for i, tr in enumerate(ev.triggers)]
        stores, self.local_stores = planned_stocks(self)
        for cell in sorted(stores, key=label):
            if isinstance(self.view.cells[cell], Fraction):
                self._open_store(cell)
        self.declared_formulas = {c: v for c, v in self.view.cells.items() if isinstance(v, FormulaV)}

    def _start_value(self, ent, inst, f):
        scope = Scope(ent)
        ev = Ev(self, self.view, scope, may_draw=True)
        given = inst.values.get(f.name, _MISSING)
        cell = Cell(ent, f.name)
        if f.kind == 'link':
            target = f.init if given is _MISSING else given
            if target is None:
                return UNSET
            return self.ents[target] if isinstance(target, str) else ev.val(target)
        if f.kind == 'formula':
            return FormulaV(lit(f.init if given is _MISSING else given), scope)
        key = f'{ent.id}.{f.name}'
        if f.kind == 'input' and key in self.config.inputs:
            v = ev.val(
                lit(self.config.inputs[key])
            )  # an override: the default is not evaluated, and draws nothing
        elif given is not _MISSING:
            v = ev.val(lit(given))
        else:
            v = UNSET if f.init is None else ev.val(f.init)
        return self._range(cell, f, ev, v)

    def _range(self, cell, f, ev, v):
        lo = None if f.lo is None else ev.num(f.lo)
        hi = None if f.hi is None else ev.num(f.hi)
        scale = ev.num(f.scale) if f.scale is not None else self.model.units.get(f.unit)
        self.own_scales[cell] = (
            abs(scale) if scale is not None else scale_of(f.unit) if f.unit else Fraction(1)
        )
        if lo is None and hi is None:
            return v
        if lo is not None and hi is not None and lo > hi:
            band = max(self.config.rtol, self.config.atol_factor) * max(
                self.own_scales[cell], abs(lo), abs(hi)
            )
            if lo - hi > band:
                raise Diagnostic(f'{label(cell)}: the range [{lo}, {hi}] is reversed')
            lo = hi = (hi + lo) / 2
            if abs(v - lo) <= band:
                v = lo
        self.view.bounds[cell] = (lo, hi)
        self._in_range(cell, v)
        return v

    def on_stock_target(self, cell, level, bound):
        """Classify a stock at a bound or threshold without changing its exact inventory."""
        if bound is None:
            return False
        if level == bound:
            return True
        band = max(self.config.rtol, self.config.atol_factor) * max(
            self.own_scales[cell], abs(level), abs(bound)
        )
        return abs(level - bound) <= band

    def stock_band_edge(self, cell, target, direction):
        """The amount at the edge of the stock’s comparison band on the specified side."""
        factor = max(self.config.rtol, self.config.atol_factor)
        scale = max(self.own_scales[cell], abs(target))
        edge = target + direction * factor * scale
        return target / (1 - factor) if abs(edge) > scale and factor < 1 else edge

    def _in_range(self, cell, v):
        """A value outside its range fails the run past the comparison band of its bound (change 29,
        rule 4)."""
        if not isinstance(v, Fraction):
            return
        lo, hi = self.view.bounds.get(cell, (None, None))
        if (lo is None or lo <= v) and (hi is None or v <= hi):
            return
        edge = lo if lo is not None and v < lo else hi
        factor = max(self.config.rtol, self.config.atol_factor)
        if abs(v - edge) > factor * max(self.own_scales[cell], abs(v), abs(edge)):
            raise RunFailed(f'{label(cell)} = {v} is outside its range [{lo}, {hi}] at t = {self.view.t} h')

    def force(self, cell):
        """The starting value of a cell, computed on first need. A cycle is an error."""
        p = self.view.cells[cell]
        if not isinstance(p, Pending):
            return p
        if p.busy:
            raise Diagnostic(f'a cycle among starting values: {label(cell)} needs itself')
        p.busy = True
        self.view.cells[cell] = v = p.compute()
        self.view.entered[cell] = self.view.t
        return v

    def _prop(self, expr, scope):
        """A setting of a flow or of an endpoint: a captured value, or a formula that stays live.
        None when the model left it out."""
        return None if expr is None else Ev(self, self.view, scope, may_draw=True).val(expr)

    def _endpoints(self, cell, decl, scope):
        """The settings of `outflow` and `inflow` written under a store, of a member or of an
        occurrence alike: a capacity and a request as `_prop` gives them, and an allocation that
        stays live (left out, it is proportional)."""
        for side in ('outflow', 'inflow'):
            ep = getattr(decl, side)
            if ep is None:
                continue
            end = End(cell, side)
            settings = {
                'capacity': self._prop(ep.capacity, scope),
                'request': self._prop(ep.request, scope),
                'allocation': None if ep.allocation is None else FormulaV(ep.allocation, scope),
            }
            for name, v in settings.items():
                self.view.cells[Cell(end, name)] = v
                self.view.entered[Cell(end, name)] = self.view.t

    def _make_flow(self, decl, owner, scope):
        ev = Ev(self, self.view, scope)
        cells = self.view.cells

        def end(path):
            x = ev.ref(path)
            if isinstance(x, Cell):
                d = self.fields.get(x)
                held = ev.raw(x)
                if (
                    isinstance(held, FormulaV)
                    or (d is not None and d.kind != 'value')
                    or not isinstance(held, Fraction)
                ):
                    raise Diagnostic(
                        f'{label(x)} cannot be an end of the flow {decl.name}: it is not a stored quantity'
                    )
                return x
            if x is SOURCE or x is SINK:
                return None
            raise Diagnostic(f'{show(path)} cannot be an end of the flow {decl.name}')

        f = FlowRT(
            next(self.flow_numbers), decl, owner, scope, 'directed', label=f'{label(owner)}.{decl.name}'
        )
        if decl.legs:
            f.kind = 'legs'
            for spec in decl.legs:
                leg = LegRT(next(self.flow_numbers), f, spec.name, end(spec.source), end(spec.sink), spec)
                f.legs[spec.name] = leg
                cells[Cell(leg, 'request')] = self._prop(spec.request, scope)
                cells[Cell(leg, 'capacity')] = self._prop(spec.capacity, scope)
        else:
            f.src, f.dst = end(decl.source), end(decl.sink)
            if decl.reversible:
                if f.src is None or f.dst is None:
                    raise Diagnostic(f'{f.label}: SOURCE and SINK cannot be an end of a reversible flow')
                f.kind = 'reversible'
                f.legs['forward'] = LegRT(next(self.flow_numbers), f, 'forward', f.src, f.dst)
                f.legs['backward'] = LegRT(next(self.flow_numbers), f, 'backward', f.dst, f.src)
            cells[Cell(f, 'capacity')] = self._prop(decl.capacity, scope)
            cells[Cell(f, 'request')] = self._prop(decl.request, scope)
        for cell in network.stores_of(f):
            self._meet_store(cell)
        self.flow_at[owner, decl.name] = f
        self.view.live.append(f)
        self.view.made.append(f)
        return f

    def _meet_store(self, cell):
        """A flow joined or a move committed. Its occurrence endpoints must drain before retirement."""
        if isinstance(cell.owner, Occ):
            cell.owner.met_stores.add(cell.name)
        self._open_store(cell)

    def _open_store(self, cell):
        """Record the opening inventory once, including for an endpoint first used by a later event."""
        if cell in self.stores:
            return
        amount = self.view.cells[cell]
        if amount != 0:
            self.ledger.append(('opening', self.view.t, cell, amount))
        self.stores.add(cell)

    # --- the run ---------------------------------------------------------------------------------

    def run(self, until=None):
        """Run to the horizon (or to `until`). A failure raises; `self.error` keeps it. A breakpoint
        stops the run with `self.paused` set: call `resume()`."""
        horizon = self.config.horizon if until is None else number(until)
        if self.paused is not None:
            raise RunFailed(f'the run waits at {self.paused["key"]}: go on with resume()')
        try:
            if self.held is not None:
                self._moment()  # the paused moment goes on
            elif not self.frames:
                self._moment(setup=True)
            while True:
                nxt = self._next_time(horizon)
                if nxt is None:
                    break
                self._advance(nxt)
                self._moment()
        except Paused as p:
            self.paused = p.decision
        except (RunFailed, NotCovered) as e:
            self.error = e
            raise
        return self

    def resume(self):
        """Run on from a breakpoint, with the edits made there. The paused stage commits once."""
        if self.paused is None:
            raise RunFailed('the run waits for nothing')
        self.passed[self.stopped[0]] = self.stop_edits
        self.stopped, self.stop_edits, self.paused = None, [], None
        return self.run()

    def edit(self, owner, name, value):
        """At a breakpoint, change the stored value `name` of a member (its id) or of a live
        occurrence (its label, `depot.request_pump#0`) to `value`, in canonical units or an enum
        member: a value of the same type, in its range. Gives the value that it replaces."""
        if self.paused is None:
            raise RunFailed('a value is edited at a breakpoint')
        view, t = self.view, self.view.t
        cell = self._editable(owner, name)
        tx = self.stopped[1]
        old = next(
            (new for each, new in reversed(self.stop_edits) if each == cell),
            tx.writes.get(cell, view.cells[cell]) if tx is not None else view.cells[cell],
        )
        value = number(value)
        if type(value) is not type(old):
            raise RunFailed(
                f'{owner}.{name}: an edit keeps the type of the value, {old!r}, and {value!r} is another'
            )
        lo, hi = view.bounds.get(cell, (None, None))
        if isinstance(value, Fraction) and (
            (lo is not None and value < lo) or (hi is not None and value > hi)
        ):
            raise RunFailed(
                f'{owner}.{name} = {value} is outside its range [{lo}, {hi}]: an edit keeps the range'
            )
        self.edit_log.append(
            {
                'time': t,
                'breakpoint': self.paused['at'],
                'owner': owner,
                'name': name,
                'old': old,
                'new': value,
            }
        )
        self._note('edit', owner, origin=self.paused['at'])
        if tx is None:  # before a stage, between two commits: the edit commits at once
            if cell in self.stores and isinstance(old, Fraction):
                self.ledger.append(('edit', t, cell, value - old))
            view.cells[cell] = value
            if old != value:
                view.entered[cell] = t
        else:
            self.stop_edits.append((cell, value))
        return old

    def _editable(self, owner, name):
        """The cell of a live stored value, or a refusal that says why it is none."""
        holder = self.ents.get(owner)
        if holder is None:
            holder = next((o for occs in self.view.occs.values() for o in occs if o.label == owner), None)
        if holder is None:
            raise RunFailed(f'{owner} names no member and no occurrence of the run')
        cell = Cell(holder, name)
        declared = self.fields.get(cell)
        if isinstance(holder, Occ) and not self.view.cells[Cell(holder, 'active')]:
            raise RunFailed(f'{owner} has finished: a finished occurrence stays frozen')
        if cell not in self.view.cells or declared is None or declared.kind != 'value':
            what = declared.kind if declared is not None else 'no stored value'
            raise RunFailed(f'{owner}.{name}: an edit changes a live stored value, and this is {what}')
        return cell

    def _stop(self, occ, origin, tx=None, first=False):
        """Before the part `origin` of a stage of `occ` runs (the stage itself with `tx` None, or a
        statement of its work `tx`): stop when a breakpoint names it, or the event at its first
        stage (`first`), unless the stage that runs again has passed this stop, whose edits then
        join the stage's writes."""
        position = (occ.number, occ.step, origin)
        if position in self.passed:
            for cell, value in self.passed[position]:
                old = tx.writes.get(cell, self.view.cells[cell])
                tx.writes[cell] = value
                if isinstance(old, Fraction) and isinstance(value, Fraction):
                    tx.edited.append((cell, value - old))
            return
        names = (origin, occ.event.origin) if first else (origin,)
        hit = next(
            (at for at, who in self.breakpoints if at in names and (who is None or who == occ.label)), None
        )
        if hit is None:
            return
        self.kept_draws = dict(self.stage_draws) if tx is not None else {}  # the stage's draws so far
        self.stopped, self.stop_edits = (position, tx), []
        raise Paused(
            {
                'why': 'breakpoint',
                'key': hit,
                'at': hit,
                'time': self.view.t,
                'member': occ.ent.id,
                'occurrence': occ.label,
                'next': origin,
                'inside': tx is not None,
            }
        )

    def _next_time(self, horizon):
        t = self.view.t
        if horizon is not None and t >= horizon:
            return None
        known = [o.due for o in self.scheduled]
        known += [
            tr.rearm_at
            for tr in self.triggers
            if not tr.armed and tr.rearm_at is not None and tr.rearm_at > t
        ]
        if horizon is not None:
            known.append(horizon)
        times = [t + s for s in self.stops if s > 0] + known
        if not times:
            return None
        first = min(times, key=float)
        if isinstance(first, Irrational):
            raise NotCovered(
                f'the next moment after t = {t} h is a contact at an irrational time (about {float(first):.6g} h)'
            )
        self.contact_levels = {}
        self.contact_targets = {}
        moment = min(known) if known else None
        if moment is None or moment - first > self.config.crossing:
            # An authored clock switch is itself a known instant even without a scheduled stage.
            # Only inspect roots in this window; unrelated expressions need not be evaluated.
            if not any(
                isinstance(root, Fraction) and first < t + root <= first + self.config.crossing
                for root in self.stops
            ):
                return first
            clock_roots = []
            for root, scope, pair, _, _ in self.contacts:
                if isinstance(root, Irrational) or abs(t + root - first) > self.config.crossing:
                    continue
                ev = Ev(self, self.view, scope)
                cells = ev.shared.contact_reads = set()
                ev.num(pair[0])
                ev.num(pair[1])
                if cells == {'t'}:
                    clock_roots.append(t + root)
            moment = min(clock_roots, default=None)
        if moment is not None and self._grouped(moment):
            return moment
        return first

    def _grouped(self, moment):
        """Group only contacts inside the time window and each moving stock's own band.
        An earlier ineligible root must be visited before reconsidering the scheduled instant."""
        view, delta = self.view, moment - self.view.t
        levels, targets, departures = {}, {}, {}
        grouped = False
        for root, cell, bound in self.bound_contacts:
            if isinstance(root, Irrational) or abs(root - delta) > self.config.crossing:
                continue
            if not self.on_stock_target(cell, view.levels[cell](delta), bound):
                if root < delta:
                    return False  # the earlier contact has its own moment
                continue
            grouped = True
            levels[cell] = bound, root
            targets.setdefault(cell, set()).add(bound)
        for root, scope, pair, difference, condition in self.contacts:
            if isinstance(root, Irrational) or abs(root - delta) > self.config.crossing:
                continue
            at_root = view.copy()
            at_root.t += root
            at_root.cells.update((c, p(root)) for c, p in view.levels.items())
            at_root.results.update((v, p(root)) for v, p in view.rates.items())
            if condition is not None and not Ev(self, at_root, scope).truth(condition):
                continue
            ev = Ev(self, at_root, scope)
            cells = ev.shared.contact_reads = set()
            ev.num(pair[0])
            ev.num(pair[1])
            if not cells:
                continue
            fits = all(
                self.on_stock_target(cell, view.levels[cell](delta), at_root.cells[cell])
                for cell in cells
                if cell in view.levels
            )
            if not fits:
                if root < delta:
                    return False
                continue
            if len(cells) == 1 and isinstance(next(iter(cells)), Cell):
                (cell,) = cells
                level = at_root.cells[cell]
                targets.setdefault(cell, set()).add(level)
                levels.setdefault(cell, (level, root))
            elif len(cells) > 1:
                at_root.t = moment
                at_root.cells.update((c, p(delta)) for c, p in view.levels.items())
                at_root.results.update((v, p(delta)) for v, p in view.rates.items())
                a, b = ev.num(pair[0]), ev.num(pair[1])
                if abs(a - b) > ev.band(*pair, a, b):
                    if root < delta:
                        return False
                    continue
            grouped = True
            if condition is None and delta != root:
                side = difference(Poly([root, 1])).sign_after()
                departures[ev.contact_key(pair)] = Departure(
                    moment, moment + self.config.crossing, difference(delta), side
                )
        self.contact_levels, self.contact_targets = levels, targets
        self.departures.update(departures)
        return grouped

    def _placements(self, tau):
        """Directed corrections for all single-store placements, using the incoming polynomials."""
        levels = self.view.levels
        residual = {cell: target - levels[cell](tau) for cell, (target, _) in self.contact_levels.items()}
        pending = [c for c, delta in residual.items() if delta or len(self.contact_targets[c]) > 1]
        if not pending:
            return self.moving, {}
        rates = {name: poly for _, _, poly, name in self.moving}
        legs = sorted(
            (
                leg
                for flow in self.view.live
                for leg in (flow.legs.values() if flow.kind == 'legs' else (flow,))
            ),
            key=lambda leg: leg.number,
        )
        zero = Poly([0])
        moving = [(leg.src, leg.dst, rates.get(leg.label, zero), leg.label) for leg in legs]
        placements = dict(self.contact_levels)
        incidence = {}
        distributions = []
        while pending:
            cell = pending.pop()
            if cell in incidence:
                continue
            target, root = placements[cell]
            signs = incidence[cell] = [int(dst == cell) - int(src == cell) for src, dst, _, _ in moving]
            # The first nonzero derivative on the incoming side gives the direction even at a turn.
            derivative = levels.get(cell, zero)
            earlier = 1
            while not derivative.constant:
                derivative = Poly([i * term for i, term in enumerate(derivative.c) if i])
                direction = earlier * derivative(root)
                if direction:
                    break
                earlier = -earlier
            else:
                lower, upper = self.view.bounds.get(cell, (None, None))
                direction = -1 if target == lower else 1 if target == upper else 0
                if not direction and cell not in self.contact_levels:
                    # A resting neighbor keeps its accepted level, including its residual.
                    direction = -1 if self.on_stock_target(cell, target, lower) else 1
            speeds = [sign * poly(root) for sign, (_, _, poly, _) in zip(signs, moving)]
            weights = [abs(speed) if speed * direction > 0 else 0 for speed in speeds]
            if not any(weights):
                # A pipe can approach zero exactly at contact. The first nonzero
                # incoming polynomial term gives its limiting proportional share.
                terms = [
                    poly(Poly([root, -1])) * (sign * direction)
                    for sign, (_, _, poly, _) in zip(signs, moving)
                ]
                positive = []
                for i, term in enumerate(terms):
                    if term.sign_after() > 0:
                        power = next(k for k, coefficient in enumerate(term.c) if coefficient)
                        positive.append((i, power, term.c[power]))
                if positive:
                    order = min(k for _, k, _ in positive)
                    for i, k, v in positive:
                        if k == order:
                            weights[i] = v
            total = sum(weights)
            distributions.append(
                [Fraction(weight * sign, total or 1) for weight, sign in zip(weights, signs)]
            )
            # The reference omits constant levels from its polynomial table. Follow only
            # adjusted legs to discover an exactly placed or stationary endpoint they can reopen.
            for weight, (src, dst, _, _) in zip(weights, moving):
                if not weight:
                    continue
                for other in (src, dst):
                    if other is None or other in incidence:
                        continue
                    if other not in placements:
                        level = self.view.cells[other]
                        if other in levels or not any(
                            self.on_stock_target(other, level, edge)
                            for edge in self.view.bounds.get(other, ())
                        ):
                            continue
                        placements[other], residual[other] = (level, tau), 0
                    pending.append(other)
        amounts = self._placement_amounts(tau, moving, placements, incidence, distributions, residual)
        return moving, amounts

    def _placement_amounts(self, tau, moving, placements, incidence, distributions, residual):
        """Solve each set of constraints that acts on shared legs independently."""
        cells = list(incidence)
        touched = [{leg[3] for leg, weight in zip(moving, weights) if weight} for weights in distributions]
        candidates = set().union(*touched)
        problems, shared = network.placement_problems(self, candidates)
        stock_legs = {}
        for src, dst, _, name in moving:
            if name not in candidates:
                continue
            for end in (src, dst):
                if end is None:
                    continue
                owner = _holder(end.owner)
                frozen = isinstance(owner, Occ) and not self.view.cells[Cell(owner, 'active')]
                if frozen or any(x is not None for x in self.view.bounds.get(end, ())):
                    stock_legs.setdefault(end, set()).add(name)
        shared.extend(legs for legs in stock_legs.values() if len(legs) > 1)
        adjacent = [set() for _ in cells]
        for j, weights in enumerate(distributions):
            for i, cell in enumerate(cells):
                linked = any(w and s for w, s in zip(weights, incidence[cell]))
                if i != j and (linked or any(legs & touched[i] and legs & touched[j] for legs in shared)):
                    adjacent[i].add(j)
                    adjacent[j].add(i)
        accepted = Counter()
        ties = []
        remaining = set(range(len(cells)))
        while remaining:
            pending = [min(remaining)]
            group = []
            while pending:
                i = pending.pop()
                if i in remaining:
                    remaining.remove(i)
                    group.append(i)
                    pending.extend(adjacent[i] & remaining)
            equations, readings = [], []
            for i in group:
                cell = cells[i]
                target = placements[cell][0]
                actual = target - residual[cell]
                row = [sum(s * w for s, w in zip(incidence[cell], distributions[j])) for j in group]
                for level in self.contact_targets.get(cell, {target}):
                    equations.append((row, level - actual))
                    readings.append((cell, actual, level))
            solution = solve_affine(equations, len(group))
            corrections = {}
            error = None
            if solution is not None:
                for k, (_, _, _, name) in enumerate(moving):
                    amount = sum(
                        distributions[i][k] * coefficient for i, coefficient in zip(group, solution[0])
                    )
                    if amount:
                        corrections[name] = amount
                admission = []
                for i in group:
                    cell = cells[i]
                    if cell in self.contact_levels:
                        target, root = self.contact_levels[cell]
                        if root != tau:
                            admission.append(self._admission_edge(cell, target, root, tau))
                error = self._placement_rule(tau, moving, corrections, problems, admission)
                if error is None:
                    accepted.update(corrections)
                    continue
            details = tuple(sorted((label(cell), actual, target) for cell, actual, target in readings))
            missed = any(not self.on_stock_target(cell, a, b) for cell, a, b in readings)
            ties.append((details, missed, error))
        at = self.view.t + tau
        for details, _, reason in sorted(ties, key=lambda item: item[0]):
            self.trace.append(
                Entry(
                    'near-tie',
                    at,
                    'stock placement',
                    placements=details,
                    reason=str(reason or ''),
                    violations=getattr(reason, 'violations', ()),
                    attempts=getattr(reason, 'attempts', ()),
                )
            )
        if any(missed for _, missed, _ in ties):
            details = tuple(sorted(row for rows, _, _ in ties for row in rows))
            reasons = tuple(sorted({str(reason) for _, _, reason in ties if reason}))
            conflict = PlacementConflict(at, details, reasons)
            frozen = [reason for _, _, reason in ties if isinstance(reason, FrozenTransfer)]
            if frozen:
                gross = self._frozen_error(
                    tau,
                    {v for reason in frozen for v in reason.violations},
                    [a for reason in frozen for a in reason.attempts],
                )
                conflict.violations, conflict.attempts = gross.violations, gross.attempts
            raise conflict
        return accepted

    def _admission_edge(self, cell, target, root, tau):
        """Enclose the start of the connected incoming time/stock band containing this moment.

        An independent observation just before that edge can keep its own physical books.
        A correction may therefore use only the hard-rate room accumulated after it.
        """
        start = max(Fraction(0), root - self.config.crossing)
        level = self.view.levels[cell]
        points = [start, tau]
        if len(level.c) == 3:
            turn = -level.c[1] / (2 * level.c[2])
            if start < turn < tau:
                points.insert(1, turn)
        for i in range(len(points) - 2, -1, -1):
            lo, hi = points[i : i + 2]
            if self.on_stock_target(cell, level(lo), target):
                continue
            # On this monotone piece the first admissible stock value is a rational
            # threshold even if the time when a quadratic reaches it is irrational.
            sign = 1 if level(lo) > target else -1
            boundary = self.stock_band_edge(cell, target, sign)
            if level(hi) == boundary:
                return hi, hi
            time = (level(Poly([lo, 1])) - boundary).first_root()
            if isinstance(time, Fraction):
                return lo + time, lo + time
            # An irrational edge is never rounded into a decision. The hard-row check
            # must give the same answer at both enclosing rational times.
            for _ in range(100):
                mid = (lo + hi) / 2
                if self.on_stock_target(cell, level(mid), target):
                    hi = mid
                else:
                    lo = mid
            return lo, hi
        return start, start

    def _placement_rule(self, tau, moving, corrections, problems, admission):
        """A preferred landing is legal only if its actual transfers obey all hard rules."""
        view = self.view
        changes = Counter()
        for src, dst, _, name in moving:
            if name in corrections:
                changes[src] -= corrections[name]
                changes[dst] += corrections[name]
        for cell, difference in changes.items():
            if cell is None or not difference:
                continue
            lower, upper = view.bounds.get(cell, (None, None))
            start = view.levels[cell](tau) if cell in view.levels else view.cells[cell]
            proposed = start + difference
            if (lower is not None and proposed < lower) or (upper is not None and proposed > upper):
                return RunFailed(
                    f'placement at {view.t + tau} h would put {label(cell)} at {proposed}, '
                    f'outside its range [{lower}, {upper}]'
                )
        failure = network.check_placement(self, problems, tau, moving, corrections)
        if failure is None and admission:
            outside, inside = map(max, zip(*admission, strict=True))
            failure = network.check_placement(self, problems, tau, moving, corrections, start=inside)
            if (
                failure is not None
                and outside != inside
                and network.check_placement(self, problems, tau, moving, corrections, start=outside) is None
            ):
                raise NotCovered('hard-rate room cannot be decided at the irrational stock-band edge')
        return failure or self._frozen_placement(tau, moving, corrections, post=False)

    def _frozen_placement(self, tau, moving, corrections, *, post):
        """Check one simultaneous placement against the gross books of its frozen endpoints."""
        if not corrections:
            return None
        routes = {flow.label for flow in self.view.live if flow.kind == 'reversible'}
        changes, additions = Counter(), {}
        for src, dst, rate, name in moving:
            if name not in corrections:
                continue
            orientation = 1
            leg = name
            if name in routes:
                incoming = rate(Poly([tau, -1])).sign_after()
                orientation = -1 if incoming < 0 else 1
                leg += '.forward' if orientation == 1 else '.backward'
            gross = orientation * corrections[name]
            for cell, sign in ((src, -orientation), (dst, orientation)):
                owner = _holder(cell.owner) if cell is not None else None
                if not isinstance(owner, Occ) or self.view.cells[Cell(owner, 'active')]:
                    continue
                side = 'inflow' if sign > 0 else 'outflow'
                key = cell, side
                changes[key] += gross
                if gross > 0:
                    additions.setdefault(key, []).append((label(cell), side, leg, gross))
        violations = [
            (*item, self.config.atol_factor * self.own_scales[key[0]])
            for key, delta in changes.items()
            if self.transferred.get(key, 0) + delta > self.config.atol_factor * self.own_scales[key[0]]
            for item in additions.get(key, ())
        ]
        if violations:
            return self._frozen_error(tau, [row[:3] for row in violations], violations)
        if post:
            for key, delta in changes.items():
                self.transferred[key] = self.transferred.get(key, 0) + delta
        return None

    def _frozen_error(self, tau, violations, attempts=()):
        order = {c.label: c.number for f in self.view.live for c in network.connections(f)}
        names = sorted(violations, key=lambda v: (v[0], v[1] != 'outflow', order[v[2]]))
        attempted = {row[:3]: row for row in attempts}
        return FrozenTransfer(
            self.view.t + tau, names, [attempted[name] for name in names if name in attempted]
        )

    def _advance(self, nxt):
        """Move every store exactly to the time `nxt`, and account for what each flow carried."""
        view = self.view
        tau = nxt - view.t
        failure = self._frozen_transfer(tau)
        if failure is not None:
            tau, problem = failure
            nxt = view.t + tau
        moving, corrections = self.moving, {}
        if self.contact_levels and failure is None:
            try:
                moving, corrections = self._placements(tau)
                problem = self._frozen_placement(tau, moving, corrections, post=True)
            except RunFailed as rejected:
                problem = rejected
            if problem is not None:
                failure = tau, problem
                moving, corrections = self.moving, {}

        changes = Counter()
        for src, dst, p, name in moving:
            if p.c == (0,) and name not in corrections:
                continue
            amount = p.integral()(tau) + corrections.get(name, 0)
            self.ledger.append(('flow', view.t, nxt, name, src, dst, amount))
            if src is not None:
                changes[src] -= amount
            if dst is not None:
                changes[dst] += amount
        for cell, change in changes.items():
            view.cells[cell] += change
            if failure is None:
                self._in_range(cell, view.cells[cell])
        for var, p in view.rates.items():
            view.results[var] = p(tau)
        # An unrelated stage can arrive after the canonical moment but before the
        # original numerical root. Carry the chosen comparison side through its physical gap.
        for key, kept in tuple(self.departures.items()):
            if kept.at == nxt:
                continue
            if kept.at == view.t and nxt <= kept.through and kept.curve is not None:
                kept.at, kept.gap = nxt, kept.curve(tau)
                kept.curve = None
            else:
                del self.departures[key]
        view.t, view.levels, view.rates = nxt, {}, {}
        if failure is not None:
            raise failure[1]

    def _moment(self, setup=False):
        t = self.view.t
        if self.held is None:
            self._note('moment', '')
            self.rounds = 0
            if setup:  # round zero: the setup statements commit as one stage, then settle and check
                if self.model.setup:
                    # A result may have the path of an ordinary field. Its initializer is no solve.
                    self.solved_cells = {
                        var[1]
                        for _, _, _, claimed in network.declarations(self)
                        for var in claimed
                        if var[0] == 'cell'
                    }
                self.phase = 'stages'
                tx = Tx()
                self._execute(self.model.setup, tx, Scope())
                self._commit(tx)
                self._settle_and_check()
            queue = None
        else:
            queue, self.held = self.held, None  # the rest of the paused round, its paused stage first
        while True:
            if queue is None:
                self.rounds += 1
                if self.rounds > self.config.max_rounds:
                    raise RunFailed(self._round_limit())
                self.again = False
                queue = sorted((o for o in self.scheduled if o.due == t), key=lambda o: o.number)
            self.phase = 'stages'
            while queue:
                try:
                    self._stage(queue[0])
                except Paused:
                    self.held = queue
                    raise
                queue.pop(0)
            queue = None
            self._settle_and_check()
            if not (self.again or self.awaiting or any(o.due == t for o in self.scheduled)):
                break
        self.phase = 'between'
        self.stops = self._stops()
        self.frames.append(self.view.copy())

    def _frozen_transfer(self, tau):
        """Count the material into and out of a retired store separately. The flow polynomials
        are exact between events. A reversible route splits the window where its rate changes sign."""
        groups = {}
        for src, dst, rate, name in self.moving:
            for cell, sign in ((dst, 1), (src, -1)):
                owner = _holder(cell.owner) if cell is not None else None
                if isinstance(owner, Occ) and not self.view.cells[Cell(owner, 'active')]:
                    groups.setdefault(cell, []).append((rate * sign, name, sign))
        if not groups:
            return None
        routes = {f.label for f in self.view.live if f.kind == 'reversible'}
        windows, segments = [], []
        running = self.transferred.copy()
        for cell, flows in groups.items():
            cuts = {Fraction(0), tau}
            for rate, _, _ in flows:
                past = Fraction(0)
                while not rate.constant:
                    root = rate(Poly([past, 1])).first_root()
                    if root is None or root >= tau - past:
                        break
                    if isinstance(root, Irrational):
                        raise NotCovered(
                            f'{label(cell)}: a frozen transfer changes direction at an irrational time'
                        )
                    past += root
                    cuts.add(past)
            allowance = self.config.atol_factor * self.own_scales[cell]
            for lo, hi in itertools.pairwise(sorted(cuts)):
                for sign, side in ((-1, 'outflow'), (1, 'inflow')):
                    carrying = []
                    for p, name, orientation in flows:
                        if p((lo + hi) / 2) * sign > 0:
                            directed = name
                            if name in routes:
                                leg = 'forward' if orientation == sign else 'backward'
                                directed = f'{name}.{leg}'
                            carrying.append((p * sign, directed))
                    if not carrying:
                        continue
                    volume = sum((p.integral() for p, _ in carrying), Poly([0]))
                    key = cell, side
                    previous = running.get(key, Fraction(0))
                    running[key] = previous + volume(hi) - volume(lo)
                    segments.append((key, volume, lo, hi))
                    if previous <= allowance < running[key]:
                        left, right = _allowance_root(volume, allowance - previous, lo, hi)
                        names = [(label(cell), side, name) for _, name in carrying]
                        windows.append((left, right, names))
        if not windows:
            self.transferred = running
            return None
        first_lower = min(left for left, _, _ in windows)
        first_upper = min(right for _, right, _ in windows)
        violations = []
        for left, right, names in windows:
            if right <= first_lower + self.config.crossing:
                violations.extend(names)
            elif left <= first_upper + self.config.crossing:
                raise NotCovered('a frozen crossing cannot be separated from the edge of its time group')
        for key, volume, lo, hi in segments:
            if first_upper > lo:
                amount = volume(min(first_upper, hi)) - volume(lo)
                self.transferred[key] = self.transferred.get(key, 0) + amount
        return first_upper, self._frozen_error(first_upper, violations)

    def _settle_and_check(self):
        self.phase = 'settle'
        network.settle(self)
        self._finish_delays()
        self.phase = 'conditions'
        self._conditions()

    def _round_limit(self):
        t, limit = self.view.t, self.config.max_rounds
        fired = Counter(e[2] for e in self.trace if e[0] == 'fire' and e[1] == t)
        started = Counter(e[2].split('#')[0] for e in self.trace if e[0] == 'start' and e[1] == t)
        again = ', '.join(f'{name} ({n} times)' for name, n in fired.items() if n > 1)
        events = ', '.join(f'{name} ({n} starts)' for name, n in started.items())
        return (
            f'more than {limit} rounds at t = {t} h: the limit max_rounds is {limit} rounds at one time. '
            + (f'Triggers that fired again and again: {again}. ' if again else '')
            + f'Events started at this time: {events or "none"}.'
        )

    # --- step 1: stages ----------------------------------------------------------------------------

    def _note(self, kind, label, step=None, origin=''):
        """Add an entry to the trace, at the time and in the round where the run is."""
        self.trace.append(Entry(kind, self.view.t, label, step, self.rounds, origin))

    def _quantity(self, cell, value):
        """A number of a cell in its declared unit, for a message: `8 L`."""
        declared = self.fields.get(cell)
        unit = declared.unit if declared is not None else ''
        if not unit or not isinstance(value, Fraction):
            return str(value)
        return f'{value / (self.model.units.get(unit) or scale_of(unit))} {unit}'

    def scope_of(self, owner):
        """The scope in which the cells of an owner are read."""
        if isinstance(owner, Occ):
            return Scope(owner.ent, owner)
        if isinstance(owner, (FlowRT, LegRT)):
            return (owner.flow if isinstance(owner, LegRT) else owner).scope
        return Scope(owner)

    def _stage(self, occ):
        """Run one stage and commit it. A prompt in it raises `Paused` and leaves the state as it was."""
        step = occ.event.steps[occ.step]
        if self.breakpoints or self.passed:
            self._stop(occ, step.origin, first=occ.step == 0)
        scope = self.scope_of(occ)
        tx = Tx(occ)
        self.stage_draws = {}
        ran = step.guard is None or Ev(self, self.view, scope, tx=tx).truth(
            step.guard
        )  # the guard is read once, now
        if ran:
            try:
                self._execute(step.body, tx, scope)
            except RunFailed as e:
                raise type(e)(f'{e} [stage {occ.step + 1} of {occ.label}, t = {self.view.t} h]') from None
        self.scheduled.remove(occ)
        occ.due, self.kept_draws = None, {}
        self.passed = {
            where: edits for where, edits in self.passed.items() if where[:2] != (occ.number, occ.step)
        }
        mark = len(self.trace)
        self._note('stage' if ran else 'skip', occ.label, occ.step, step.origin)
        self._commit(tx, mark)
        self._reach(occ, occ.step + 1)

    def _execute(self, statements, tx, scope, owner=None):
        """Run statements in written order into `tx`. `owner` names the firing of a trigger that
        runs its body; elsewhere the scope's occurrence or member owns the draws (R-A2-17)."""
        for s in statements:
            if tx.occ is not None and (self.breakpoints or self.passed):
                self._stop(tx.occ, s.origin, tx)
            ev = Ev(self, self.view, scope, tx=tx, may_draw=True, owner=owner)
            if isinstance(s, Assign):
                self._assign(s, ev, tx)
            elif isinstance(s, Start):
                self._queue(s, ev, tx)
            elif isinstance(s, Move):
                self._move(s, ev, tx)
            elif isinstance(s, Branch):  # decision D11
                self._execute(s.then if ev.truth(s.condition) else s.other, tx, scope, owner)
            elif isinstance(s, Switch):
                self._execute(self._select(s, ev), tx, scope, owner)
            else:
                raise RunFailed(f'{s!r} is not a statement')

    def _queue(self, s, ev, tx):
        """`.start(...)`: the arguments are read once, at the caller, left to right. On a collection
        the members start in the order of its keys, and equal keys in creation order."""
        target = ev.val(s.event)
        args = [ev.val(a) for a in s.args]
        if isinstance(target, Coll):
            members = sorted(
                ((k, self.key_of(m, self.view), ev.deref(v)) for k, m, v in target.items), key=lambda x: x[:2]
            )
            target = [b for _, _, b in members]
        else:
            target = [target]
        for b in target:
            if not isinstance(b, Bound):
                raise RunFailed(f'{show(s.event)}.start(...): not an event')
            tx.starts.append((b, args))

    def _select(self, s, ev):
        """The body that a `switch` runs (decision D1). The guards are read once, before the
        selector. A draw as the selector chooses among the eligible outcomes: those
        whose case has no false guard. With none eligible, the `else` body runs and nothing is drawn."""
        eligible = [c.guard is None or ev.truth(c.guard) for c in s.cases]
        node = s.selector
        if node._k == 'call' and node._a[1] == 'draw':
            dist = ev.producer(node)
            if dist.kind != 'categorical':
                raise RunFailed(f'switch {show(node)}: a switch draws from a categorical distribution')
            barred = {c.value for c, ok in zip(s.cases, eligible) if not ok}
            allowed = [m for m, _ in dist.params if m not in barred]
            if not allowed:
                return s.default or []
            chosen = ev.produce(node, allowed)
        else:
            chosen = ev.val(node)
        for c, ok in zip(s.cases, eligible):
            if ok and c.value == chosen:
                return c.body
        return s.default or []

    def _assign(self, s, ev, tx):
        target = ev.ref(s.target)
        if isinstance(target, Res):
            raise Diagnostic(f'{show(s.target)} is a computed result and has its own writer')
        if not isinstance(target, Cell) or not (target in self.view.cells or target in tx.writes):
            raise RunFailed(f'{show(s.target)} is not a declared, writable value')
        d = self.fields.get(target)
        if d is not None and (d.readonly or d.kind == 'input'):
            raise Diagnostic(
                f'{label(target)} is {"readonly" if d.readonly else "an input"}: it cannot be assigned'
            )
        holder = _holder(target.owner)
        if isinstance(holder, Occ) and not self.view.cells[Cell(holder, 'active')]:
            raise RunFailed(
                f'{label(target)} belongs to the finished occurrence {holder.label}, which is frozen'
            )
        if (isinstance(target.owner, Occ) and target.name in BUILTIN) or target in self.solved_cells:
            raise Diagnostic(f'{label(target)} cannot be assigned')
        value = ev.val(s.value)
        if s.op != '=':
            current = ev.cell(target)
            value = current + value if s.op == '+=' else current - value
        self._in_range(target, value)
        tx.writes[target] = value

    def _move(self, s, ev, tx):
        amount = ev.val(s.amount)
        if not isinstance(amount, Fraction) or amount < 0:
            raise RunFailed(
                f'move {show(s.amount)}: the amount must be a number that is not negative, and is {amount!r}'
            )
        src, dst = ev.ref(s.source), ev.ref(s.destination)
        for c in (src, dst):
            d = self.fields.get(c) if isinstance(c, Cell) else None
            if (
                not isinstance(c, Cell)
                or not isinstance(ev.cell(c), Fraction)
                or (d is not None and d.kind != 'value')
                or isinstance(self.view.cells.get(c), FormulaV)
            ):
                raise Diagnostic(
                    f'move: {show(s.source if c is src else s.destination)} is not a stored quantity'
                )
        for c in dict.fromkeys((src, dst)):
            holder = _holder(c.owner)
            if amount != 0 and isinstance(holder, Occ) and not self.view.cells[Cell(holder, 'active')]:
                raise RunFailed(
                    f'{label(c)} belongs to the finished occurrence {holder.label}, which is frozen'
                )
        if src == dst:
            # One store at both ends: the debit and the credit cancel, so the move writes nothing and
            # checks nothing (its resulting inventory is its own); the books still show it.
            tx.moves.append((src, dst, amount, s.origin))
            return
        after = {src: ev.cell(src) - amount, dst: ev.cell(dst) + amount}
        for c, v in tuple(after.items()):  # both inventories are checked before anything changes
            lo, hi = self.view.bounds.get(c, (None, None))
            edge = lo if lo is not None and v < lo else hi if hi is not None and v > hi else None
            if edge is None:
                continue
            if not self.on_stock_target(c, v, edge):
                raise RunFailed(
                    f'move of {amount} from {label(src)} to {label(dst)} fails: {label(c)} would hold {v}, '
                    f'outside its range [{lo}, {hi}]; nothing is moved'
                )
            # An end within the band of its bound is on it, and the other end still moves the amount
            # (change 29, rules 3 and 4; change 32 under change 37): the commit notes the difference as a
            # write (`_publish`).
            after[c] = edge
        tx.writes.update(after)
        tx.moves.append((src, dst, amount, s.origin))

    def _commit(self, tx, mark=None):
        """Publish the writes of a stage and register the occurrences that it queued. A commit that
        fails is discarded whole, as the engine's: its writes, its moves and its children leave the
        state, and the trace loses what it noted from `mark` (the entry of its stage or firing) on;
        the run stops there, where a read sees what the earlier commits made."""
        view = self.view
        saved = view.copy(), len(self.ledger), len(self.trace) if mark is None else mark
        try:
            self._publish(tx)
        except RunFailed:
            frame, ledger, trace = saved
            view.__dict__.update(frame.__dict__)
            del self.ledger[ledger:], self.trace[trace:]
            raise

    def _publish(self, tx):
        """The writes, the moves and the starts of a commit."""
        view, t = self.view, self.view.t
        moved = Counter()
        for src, dst, amount, origin in tx.moves:
            self._meet_store(src)
            self._meet_store(dst)
            moved[src] -= amount
            moved[dst] += amount
            self.ledger.append(('move', t, src, dst, amount))
            self._note('move', tx.occ.label if tx.occ is not None else '', origin=origin)
        for cell, change in tx.edited:
            if cell in self.stores:
                self.ledger.append(('edit', t, cell, change))
                moved[cell] += change
        for cell, value in tx.writes.items():
            old = view.cells.get(cell)
            if (
                cell in self.stores
                and isinstance(old, Fraction)
                and isinstance(value, Fraction)
                and value - old != moved[cell]
            ):
                self.ledger.append(
                    ('write', t, cell, value - old - moved[cell])
                )  # a direct write: from or to outside
            view.cells[cell] = value
            if old != value:  # `elapsed` restarts only when the committed value differs
                view.entered[cell] = t
        starts, tx.starts, tx.writes, tx.moves = tx.starts, [], {}, []
        for bound, args in starts:
            self._register(bound, args)

    def _register(self, bound, args):
        """A start becomes an occurrence: its copies of the arguments, each within its parameter's
        declared range (spec.md:572), then its locals and flows in written order (decision D14)."""
        view, t, ent, event = self.view, self.view.t, bound.ent, bound.event
        occs = view.occs[ent, event.name]
        self._limits(ent, event, occs)
        if len(args) != len(event.params):
            raise RunFailed(
                f'{ent.id}.{event.name}.start: {len(event.params)} arguments are declared and {len(args)} are given'
            )
        occ = Occ(next(self.occ_numbers), ent, event, len(occs), tuple(args))  # numbered from 0
        for name, v in (('started', t), ('done', False), ('active', True), *zip(event.params, args)):
            view.cells[Cell(occ, name)] = v
            view.entered[Cell(occ, name)] = t
        scope = Scope(ent, occ)
        for name, v in zip(event.params, args):  # each argument within its parameter's range
            if name in event.ranges:
                cell = Cell(occ, name)
                view.cells[cell] = self._range(cell, event.ranges[name], Ev(self, view, scope), v)
        decls = event.locals
        for i, d in enumerate(decls):
            later = _forward(d, decls[i + 1 :])
            if later:
                raise Diagnostic(
                    f'{occ.label}.{d.name}: its initializer names {", ".join(sorted(later))}, declared below it; '
                    'only a formula(...) may name a later local'
                )
            if isinstance(d, Flow):
                self._make_flow(d, occ, scope)
                continue
            cell = Cell(occ, d.name)
            self.fields[cell] = d
            if d.kind == 'formula':
                view.cells[cell] = FormulaV(d.init, scope)
            else:
                ev = Ev(self, view, scope, may_draw=True)
                view.cells[cell] = UNSET if d.init is None else ev.val(d.init)
                view.cells[cell] = self._range(cell, d, ev, view.cells[cell])
            view.entered[cell] = t
            self._endpoints(cell, d, scope)  # an occurrence's own store has endpoints as a member's has
        for name in sorted(self.local_stores.get((ent, event.name), ())):
            cell = Cell(occ, name)
            if isinstance(view.cells.get(cell), Fraction):
                self._open_store(cell)
        occs.append(occ)
        self._note('start', occ.label, origin=event.origin)
        if self.phase == 'conditions':
            self.again = True
        self._reach(occ, 0)
        return occ

    def _limits(self, ent, event, occs):
        """`max_occurrences` and `max_active` (decision D6), checked before one more start."""
        view, t, cfg = self.view, self.view.t, self.config
        name = f'{ent.id}.{event.name}'
        if len(occs) >= cfg.max_occurrences:
            raise RunFailed(
                f'{name} would start {len(occs) + 1} times by t = {t} h: the limit max_occurrences is '
                f'{cfg.max_occurrences} starts of one event'
            )
        running = [o for o in occs if view.cells[Cell(o, 'active')]]
        if len(running) >= cfg.max_active:
            oldest = running[0]
            raise RunFailed(
                f'{len(running)} occurrences of {name} are active at once (max_active = {cfg.max_active}) and one more '
                f'starts at t = {t} h. The oldest, {oldest.label}, started at {view.cells[Cell(oldest, "started")]} h '
                f'and waits at {self._where(oldest)}.'
            )

    def _where(self, occ):
        """The step at which an occurrence waits, for a message."""
        step = occ.event.steps[occ.step]
        if isinstance(step, Until):
            return f'`until {show(step.condition)}` (step {occ.step + 1})'
        due = f', due at {occ.due} h' if occ.due is not None else ''
        return f'`after {show(step.delay)}` (step {occ.step + 1}{due})'

    def _reach(self, occ, i):
        """The occurrence comes to its step i: a delay is captured, a gate waits, or it finishes."""
        occ.step, occ.waiting, occ.due = i, False, None
        if i >= len(occ.event.steps):
            return self._complete(occ)
        step = occ.event.steps[i]
        if self.phase == 'conditions':
            self.again = True
        if isinstance(step, Until):
            occ.waiting = True
            return None
        try:  # ordinary inputs of the delay are captured now; a computed result waits for the settlement
            delay = Ev(self, self.view, self.scope_of(occ), may_draw=True, defer=True).val(step.delay)
        except NeedsSettle:
            self.awaiting.append((occ, self.view.copy()))
        else:
            self._schedule(occ, delay, step)
        return None

    def _schedule(self, occ, delay, step):
        if not isinstance(delay, Fraction) or delay < 0:
            raise RunFailed(
                f'the delay {show(step.delay)} of {occ.label} must be a duration that is not negative, and is {delay!r}'
            )
        occ.due = self.view.t + delay
        self.scheduled.append(occ)

    def _finish_delays(self):
        waiting, self.awaiting = self.awaiting, []
        for occ, snapshot in waiting:
            snapshot.results = self.view.results  # the state as captured, the results as just settled
            step = occ.event.steps[occ.step]
            self._schedule(occ, Ev(self, snapshot, self.scope_of(occ), may_draw=True).val(step.delay), step)

    def _complete(self, occ):
        """Normal completion. A store of the occurrence must be empty, within the comparison band of
        the store at zero (the retirement rule; exact sums leave no roundoff). Each formula of the
        occurrence, its flows' settings included, keeps the result it has now, or the reason why it
        has none (decision D7); then its flows leave their endpoints."""
        view, t = self.view, self.view.t
        factor = max(self.config.rtol, self.config.atol_factor)
        for name in sorted(occ.met_stores):
            cell = Cell(occ, name)
            left = view.cells[cell]
            if abs(left) > factor * max(self.own_scales[cell], abs(left)):
                raise RunFailed(
                    f'{occ.label} cannot finish at t = {t} h: its store {label(cell)} still holds {self._quantity(cell, left)}. '
                    'Wait for it to drain, move the rest to a named stock, or send it to SINK.'
                )
        retiring = [
            cell for cell, v in view.cells.items() if isinstance(v, FormulaV) and _holder(cell.owner) is occ
        ]
        view.cells.update({cell: self._frozen(cell, occ) for cell in retiring})
        for (owner, _), f in list(self.flow_at.items()):
            if owner is occ and f in view.live:
                view.live.remove(f)
        view.cells[Cell(occ, 'done')], view.cells[Cell(occ, 'active')] = True, False
        self._note('done', occ.label, origin=occ.event.origin)
        if self.phase == 'conditions':
            self.again = True

    def _frozen(self, cell, occ):
        """The result that a formula of a finishing occurrence keeps, or the recorded reason. Its floor
        stays its event's (`declared`)."""
        try:
            return plain(Ev(self, self.view, Scope()).cell(cell))
        except RunFailed as e:
            return Failed(
                f'{label(cell)} was not available when {occ.label} finished at t = {self.view.t} h: {e}'
            )

    # --- step 4: conditions ------------------------------------------------------------------------

    def _conditions(self):
        """Read every trigger, reset and gate on the settled state, and check every assertion over
        state there: a round's assertions read its settled state, before its firings start the
        consequences of the next round, which settles them again (spec: "New consequences due at
        the same timestamp start a further round"). Then act, in a fixed order: firings by receiver
        and declaration, then released gates by the age of the occurrence."""
        view, t = self.view, self.view.t
        fires = []
        for trig in self.triggers:
            ev = Ev(self, view, Scope(trig.ent, None, trig.caps))
            reset = trig.decl.reset
            if not trig.armed:
                if reset is None:  # no reset written: the condition must become false first
                    if not ev.truth(trig.decl.when):
                        trig.armed = True
                    elif not self._after(trig.decl.when, ev.scope):
                        trig.armed, trig.blocked_at = True, t  # false just after: armed for a later visit
                elif reset[0] == 'when':
                    trig.armed = ev.truth(reset[1])
                elif trig.rearm_at is not None and t >= trig.rearm_at:
                    trig.armed = True
            if trig.armed and trig.blocked_at != t and ev.truth(trig.decl.when):
                fires.append(trig)
        releases = [
            o
            for o in self._gates()
            if Ev(self, view, self.scope_of(o)).truth(o.event.steps[o.step].condition)
        ]
        self._asserts()
        for trig in fires:
            self._fire(trig)
        for occ in releases:
            self._note('release', occ.label, occ.step)
            self._reach(occ, occ.step + 1)

    def _gates(self):
        return sorted(
            (o for occs in self.view.occs.values() for o in occs if o.waiting), key=lambda o: o.number
        )

    def _after(self, condition, scope):
        """The outgoing truth of a default reset, including its comparison band."""
        network.motion(self)
        ev = Ev(self, self.view, scope, mode='germ')
        ev.shared.rearming = True
        return ev.truth(condition)

    def _fire(self, trig):
        """One firing: its captures, its body, then a `reset after` duration, captured now. The
        firing owns their draws (R-A2-17): `pump.work.when[0]!2` is the second firing, from 1."""
        t = self.view.t
        firing = f'{trig.label}!{trig.firings + 1}'
        caps = {}
        for name, expr in trig.decl.captures:
            ev = Ev(self, self.view, Scope(trig.ent, None, dict(caps)), may_draw=True, owner=firing)
            caps[name] = ev.val(expr)
        tx = Tx()
        self._execute(trig.decl.starts, tx, Scope(trig.ent, None, caps), firing)
        trig.caps, trig.armed, trig.firings = caps, False, trig.firings + 1
        if trig.decl.reset is not None and trig.decl.reset[0] == 'after':
            ev = Ev(self, self.view, Scope(trig.ent, None, caps), may_draw=True, owner=firing)
            trig.rearm_at = t + ev.num(trig.decl.reset[1])
        mark = len(self.trace)
        self._note('fire', trig.label, origin=trig.decl.origin)
        self.again = True
        self._commit(tx, mark)

    def _asserts(self):
        for a in self.model.asserts:
            scope = Scope(self.ents[a.owner]) if a.owner else Scope()
            if not Ev(self, self.view, scope).truth(a.condition):
                raise RunFailed(f'assert {a.text or show(a.condition)} fails at t = {self.view.t} h')

    def _stops(self):
        """The times after this moment at which something can happen without a scheduled stage."""
        view = self.view
        stops = network.motion(self)
        self.contacts = [(*found, None) for found in self.switch_contacts]

        def watch(expr, scope, strict, armed=False):
            ev = Ev(self, view, scope, mode='germ')
            ev.shared.strict = strict
            v = ev.val(expr)
            stops.extend(ev.shared.stops)
            if armed:
                self.contacts.extend((*found, expr) for found in ev.shared.contacts)
            return v

        for trig in self.triggers:
            scope = Scope(trig.ent, None, trig.caps)
            watch(trig.decl.when, scope, True, trig.armed)
            if not trig.armed and trig.decl.reset is not None and trig.decl.reset[0] == 'when':
                watch(trig.decl.reset[1], scope, True)
        for occ in self._gates():
            watch(occ.event.steps[occ.step].condition, self.scope_of(occ), True, True)
        for a in self.model.asserts:  # an assertion on state is also checked just after each moment
            if watch(a.condition, Scope(self.ents[a.owner]) if a.owner else Scope(), False) is False:
                raise RunFailed(f'assert {a.text or show(a.condition)} fails just after t = {view.t} h')
        return stops

    # --- what the evaluator asks of the run ----------------------------------------------------------

    def pull(self, var):
        """Solve the calculation of a result that another calculation reads."""
        network.pull(self, var)

    def incident(self, flows, end):
        """The connections of an endpoint among the given flows."""
        return network.incident(flows, end)

    # --- floors: what the program can make (docs/language/numerics.md) -----------------------------

    def declared(self, ref, unit):
        """(floor, unit size) of what an occurrence holds, the same for each occurrence of its event:
        of a parameter or a local, its declared scale (its value where the program fixes it, else
        the largest value that it can take, else the size of its unit), else the size of its declared
        unit; of a flow, a leg, an endpoint or a built-in value, `unit`, the size of its unit. None
        for what no occurrence holds."""
        target = ref.var[1] if isinstance(ref, Res) else ref.owner if isinstance(ref, Cell) else None
        if not isinstance(_holder(target), Occ):
            return None
        decl = None
        if isinstance(ref, Cell) and isinstance(ref.owner, Occ):
            event = ref.owner.event
            decl = event.declared.get(ref.name) or next(
                (d for d in event.locals if not isinstance(d, Flow) and d.name == ref.name), None
            )
        if decl is None:
            return unit, unit
        size = self.model.units.get(decl.unit) or (scale_of(decl.unit) if decl.unit else Fraction(1))
        if decl.scale is None:
            return size, size
        values = _Fixed(self, self.view, Scope()).sides(decl.scale)
        return (size if values is None else largest(values)), size

    def any_occurrence(self, ent, event):
        """An occurrence that stands for each occurrence of an event of a member: the run never starts
        it, and what it holds has the floors that its event declares (`declared`)."""
        key = ent, event.name
        if key not in self.anyone:
            self.anyone[key] = Occ(next(self.any_numbers), ent, event, -1, ())
        return self.anyone[key]

    def any_part(self, occ, name):
        """What a name of an occurrence of `any_occurrence` names: a parameter, a local or a built-in
        value as a cell, a flow as one that the run never makes; None for any other name. A parameter
        or a local that names a member or an occurrence is not covered."""
        event = occ.event
        decl = next((d for d in event.locals if d.name == name), None)
        if name in event.entity_params or (decl is not None and getattr(decl, 'refers_to', ())):
            raise NotCovered(f'{occ.ent.id}.{event.name}.{name}: what it names, for any occurrence')
        if name in BUILTIN or name in event.params or (decl is not None and not isinstance(decl, Flow)):
            return Cell(occ, name)
        if decl is None:
            return None
        if (occ, name) not in self.anyone:
            self.anyone[occ, name] = self._any_flow(decl, occ, Scope(occ.ent, occ), strict=False)
        return self.anyone[occ, name]

    def _any_scopes(self, occ):
        """The scopes of an occurrence of `any_occurrence`: one for each member that each parameter of
        its event that names a member can name."""
        params = sorted(occ.event.entity_params)
        members = [
            [e for e in self.ents.values() if e.template.name == occ.event.entity_params[p]] for p in params
        ]
        return [Scope(occ.ent, occ, dict(zip(params, chosen))) for chosen in itertools.product(*members)]

    def _any_flows(self, occ):
        """Every flow of an occurrence of `any_occurrence`, with its ends, in each of its scopes."""
        if (occ, None) not in self.anyone:
            self.anyone[occ, None] = [
                self._any_flow(decl, occ, scope)
                for scope in self._any_scopes(occ)
                for decl in occ.event.locals
                if isinstance(decl, Flow)
            ]
        return self.anyone[occ, None]

    def _any_flow(self, decl, occ, scope, strict=True):
        """A flow of an occurrence of `any_occurrence`, with its ends: its settings and its rates have
        its unit's size as their floor (`declared`). An end that the run chooses is not covered, or,
        not `strict`, none."""
        ev = Ev(self, self.view, scope)

        def end(path):
            try:
                found = ev.ref(path)
            except (RunFailed, NotCovered) as e:
                if strict:
                    raise NotCovered(f'{occ.label}.{decl.name}: an end that the run chooses ({e})') from None
                return None
            return found if isinstance(found, Cell) else None

        f = FlowRT(next(self.any_numbers), decl, occ, ev.scope, 'directed', label=f'{occ.label}.{decl.name}')
        if decl.legs:
            f.kind = 'legs'
            for spec in decl.legs:
                leg = LegRT(next(self.any_numbers), f, spec.name, end(spec.source), end(spec.sink), spec)
                f.legs[spec.name] = leg
        else:
            f.src, f.dst = end(decl.source), end(decl.sink)
            if decl.reversible:
                f.kind = 'reversible'
                f.legs['forward'] = LegRT(next(self.any_numbers), f, 'forward', f.src, f.dst)
                f.legs['backward'] = LegRT(next(self.any_numbers), f, 'backward', f.dst, f.src)
        return f

    def flows_ever(self, end):
        """Every flow that the program can make that can meet an endpoint: of an occurrence's store,
        the occurrence's own flows; else each flow of a member and each flow of any occurrence of an
        event of a member (`_any_flows`)."""
        holder = _holder(end.cell.owner)
        if isinstance(holder, Occ):
            if holder.ordinal < 0:
                return self._any_flows(holder)
            return [f for (owner, _), f in self.flow_at.items() if owner is holder]
        found = [f for (owner, _), f in self.flow_at.items() if not isinstance(_holder(owner), Occ)]
        for ent in self.ents.values():
            for event in ent.template.events:
                found += self._any_flows(self.any_occurrence(ent, event))
        return found

    def definitions_of(self, cell):
        """Every definition that the program can make of a value of a member or of the root: the
        formula that it is declared with, then each that a stage can give it (`definitions_ever`),
        None for a number in place of a formula, each once; none for a value that never holds a
        formula. While the setup makes the members, no stage has run: a value has the formula that it
        holds."""
        if self.declared_formulas is None:
            present = self.view.cells.get(cell)
            return (present,) if isinstance(present, FormulaV) else ()
        if self.made_definitions is None:
            self.made_definitions = False  # a target that reads a floor would loop
            self.made_definitions = self.definitions_ever()
        if self.made_definitions is False:
            raise NotCovered('a target of a definition that the run chooses by a comparison')
        made = self.made_definitions.get(cell, ())
        declared = self.declared_formulas.get(cell)
        if declared is None and all(f is None for f in made):
            return ()
        found = {}
        for f in (declared, *made):
            if f is None:
                found.setdefault(None, f)
                continue
            names = tuple(sorted((name, id(value)) for name, value in f.scope.extra.items()))
            found.setdefault((show(f.expr), id(f.scope.this), id(f.scope.occ), names), f)
        return tuple(found.values())

    def definitions_ever(self):
        """{cell: [FormulaV or None, ...]}: each definition that a stage of the program can make of a
        value of a member or of the root, a formula or a number in place of a request's or a
        capacity's formula. A stage of the setup in its scope; a stage of an event on each member
        that has the event, in each scope of any of its occurrences (`_any_scopes`); a trigger only
        starts. A keyed target names each member that its key can select (`Ev.selection`). A
        definition of what an occurrence holds counts nowhere: its event declares its floor."""
        bodies = [(self.model.setup, Scope())]
        for ent in self.ents.values():
            for event in ent.template.events:
                for scope in self._any_scopes(self.any_occurrence(ent, event)):
                    bodies += [(step.body, scope) for step in event.steps if isinstance(step, After)]
        found = {}
        for body, scope in bodies:
            for s in _statements(body):
                if not isinstance(s, Assign) or not isinstance(s.value, E):
                    continue
                formula = s.value._k == 'formula'
                if not formula and not (s.target._k == 'attr' and s.target._a[1] in ('request', 'capacity')):
                    continue
                ev = Ev(self, self.view, scope)
                try:
                    cells = ev.selection(s.target)
                    cells = [ev.ref(s.target)] if cells is None else cells
                except RunFailed as e:
                    raise NotCovered(f'{show(s.target)}: a target that the run chooses ({e})') from None
                for cell in cells:
                    if isinstance(cell, Cell) and not isinstance(_holder(cell.owner), Occ):
                        found.setdefault(cell, []).append(FormulaV(s.value._a[0], scope) if formula else None)
        return found

    def key_of(self, member, view):
        """The natural key of a member: its occurrence's start time, or its zero-based creation number."""
        return view.cells[Cell(member, 'started')] if isinstance(member, Occ) else member.number

    def entered(self, cell, tx, view):
        """The time at which a state took its present value. A write in the stage counts only when
        it differs from the committed value."""
        if tx is not None and cell in tx.writes and tx.writes[cell] != view.cells.get(cell):
            return view.t
        return view.entered.get(cell, Fraction(0))

    # --- draws ---------------------------------------------------------------------------------------

    def _site(self, node):
        """The site of a draw: its place in the model (in a program, the program's site)."""
        return self.sites.get(id(node), show(node))

    def _owner(self, ev):
        """Who executes a draw (R-A2-17): the occurrence (`pump.work#0`), the firing of
        a trigger (`pump.work.when[0]!1`), or the member; the setup belongs to the root, whose id
        is `''` as in a program."""
        s = ev.scope
        if s.occ is not None:
            return s.occ.label
        return ev.shared.owner or (s.this.id if s.this is not None else '')

    def _key(self, node, ev):
        """The key of a draw: its site and its owner, never its place in a stream."""
        return f'{self._site(node)}|{self._owner(ev)}'

    def _uniform(self, key):
        digest = hashlib.sha256(f'{self.config.seed}|{key}'.encode()).digest()
        return Fraction(int.from_bytes(digest[:8], 'big') * 2 + 1, 2**65)

    def draw(self, dist, node, ev, eligible=None):
        """An executed `.draw()`: the median in a median run, a keyed sample in a sampled run. A
        draw that a paused stage made is kept and given again when the stage resumes."""
        key = self._key(node, ev)
        if key in self.kept_draws:
            value = self.kept_draws[key]
        else:
            if dist.kind == 'categorical':
                value = self._outcome(dist, key, eligible)
            elif self.config.mode == 'median':
                value = self.describe(dist, 'median')
            elif dist.kind == 'uniform':
                lo, hi = dist.params
                value = lo + (hi - lo) * self._uniform(key)
            elif dist.kind == 'normal':  # the quantile is a float, made exact to within 1e-9
                mean, std = dist.params
                quantile = NormalDist().inv_cdf(float(self._uniform(key)))
                value = mean + std * Fraction(quantile).limit_denominator(10**9)
            else:
                raise NotCovered(f'a sampled draw of the distribution {dist.kind}')
            self.draws.append((key, value))
            self._note('draw', self._owner(ev), origin=self._site(node))
        self.stage_draws[key] = value
        return value

    def _outcome(self, dist, key, eligible):
        """A draw of a categorical distribution among the eligible outcomes, their probabilities
        scaled to sum to one. A median run takes the most likely, the first declared on a tie."""
        outcomes = [(m, p) for m, p in dist.params if eligible is None or m in eligible]
        total = sum(p for _, p in outcomes)
        if total == 0:
            raise RunFailed(
                f'no eligible outcome has a probability to draw: {", ".join(m for m, _ in outcomes)}'
            )
        if self.config.mode == 'median':
            return max(outcomes, key=lambda mp: mp[1])[0]
        u, reached = self._uniform(key), Fraction(0)
        for m, p in outcomes:
            reached += p / total
            if u < reached:
                return m
        return outcomes[-1][0]

    def describe(self, dist, name):
        """A read-only property of a distribution, which consumes no draw."""
        if dist.kind == 'uniform':
            lo, hi = dist.params
            if name in ('mean', 'median'):
                return (lo + hi) / 2
        elif dist.kind == 'normal':
            if name in ('mean', 'median'):
                return dist.params[0]
            if name == 'std':
                return dist.params[1]
        raise NotCovered(f'{name} of the distribution {dist.kind}')

    # --- what a caller reads -------------------------------------------------------------------------

    def _reading_frame(self, at):
        """The recorded state after the last round at this time, advanced within its piece."""
        at = self.view.t if at is None else number(at)
        frames = [f for f in self.frames if f.t <= at]
        if (self.error is not None or self.paused is not None) and at == self.view.t:
            frame = self.view.copy()  # where the run stopped: what its rounds had committed
        elif not frames or at > self.view.t:
            raise RunFailed(f'the run has no record at t = {at} h')
        else:
            frame = frames[-1].copy()
        tau = at - frame.t
        if tau > 0:
            for cell, p in frame.levels.items():
                frame.cells[cell] = p(tau)
            for var, p in frame.rates.items():
                frame.results[var] = p(tau)
            frame.t, frame.levels, frame.rates = at, {}, {}
        return frame

    def _read(self, expr, frame, owner, unit):
        ev = Ev(self, frame, Scope(self.ents[owner]) if owner else Scope())
        v = ev.val(lit(expr))
        size = Fraction(1) if unit is None else scale_of(unit)
        if isinstance(v, Coll):  # a projection: each member's value, read on the same frame
            return Coll((k, m, _in_unit(plain(ev.deref(x)), size)) for k, m, x in v.items)
        return _in_unit(plain(v), size)

    def read(self, expr, at=None, owner=None, unit=None):
        """The value of an expression at a recorded time, in its requested unit."""
        frame = self._reading_frame(at)
        return self._read(expr, frame, owner, unit)

    def read_many(self, expressions, at=None):
        """Read canonical values on one recorded frame. Each expression has its own evaluator."""
        frame = self._reading_frame(at)
        return [self._read(expr, frame, None, None) for expr in expressions]

    def report(self, expr, times, owner=None, unit=None):
        """What a report shows: the value at each time, or `Unavailable` with the reason. An invalid
        read is the report's affair: it cannot fail the run, which is over."""
        out = []
        for at in times:
            try:
                out.append(self.read(expr, at, owner, unit=unit))
            except RunFailed as e:
                out.append(Unavailable(str(e)))
        return out

    def times(self, kind, name=None):
        """The times of the trace entries of one kind (and one label)."""
        return [e[1] for e in self.trace if e[0] == kind and (name is None or e[2] == name)]

    def conservation(self):
        """The account of every store: what is held equals what came in less what went out."""
        held = sum((self.view.cells[c] for c in self.stores), Fraction(0))
        tot = Counter()
        for e in self.ledger:
            if e[0] == 'flow':
                tot['from_source'] += e[6] if e[4] is None and e[5] is not None else 0
                tot['to_sink'] += e[6] if e[5] is None and e[4] is not None else 0
            elif e[0] in ('opening', 'write'):
                tot[e[0]] += e[3]
            elif e[0] == 'edit':
                tot['write'] += e[3]  # an edit is also a direct transfer from or to outside
        expected = tot['opening'] + tot['write'] + tot['from_source'] - tot['to_sink']
        return {
            'held': held,
            **{k: tot[k] for k in ('opening', 'write', 'from_source', 'to_sink')},
            'balanced': held == expected,
        }


def _in_unit(x, size):
    """A canonical number in the unit of the given size; anything that is not a number unchanged."""
    return x / size if isinstance(x, Fraction) else x


class _Fixed(Ev):
    """An evaluator for which the run gives each value that a name reads: the values that a declared
    scale can take where the program fixes them (`Run.declared`)."""

    def ref(self, e):
        if e._k in ('name', 'attr'):
            raise RunFailed('the run gives it')
        return super().ref(e)


def _statements(body):
    """Each statement of a body, and of the bodies inside it."""
    for s in body:
        yield s
        if isinstance(s, Branch):
            yield from _statements(s.then)
            yield from _statements(s.other)
        elif isinstance(s, Switch):
            for case in s.cases:
                yield from _statements(case.body)
            yield from _statements(s.default or ())


def _holder(owner):
    """The entity or occurrence that holds a cell: a flow's settings belong to the flow's owner,
    an endpoint's settings to the holder of its store."""
    if isinstance(owner, LegRT):
        return owner.flow.owner
    if isinstance(owner, FlowRT):
        return owner.owner
    if isinstance(owner, End):
        return _holder(owner.cell.owner)
    return owner


def _plain_names(e):
    """The bare names that an expression reads, outside any `formula(...)`: a formula is read later."""
    if isinstance(e, E):
        if e._k == 'formula':
            return set()
        return ({e._a[0]} if e._k == 'name' else set()).union(*(_plain_names(a) for a in e._a))
    if isinstance(e, (tuple, list)):
        return set().union(*(_plain_names(a) for a in e))
    return set()


def _forward(d, later):
    """The later declarations of an event that the plain initializers of `d` read (decision D14):
    those of a flow, and of a local with the settings of its endpoints. A formula local, a formula
    setting, or an allocation (read when the rates settle) may name them."""
    if isinstance(d, Flow):
        parts = [d.source, d.sink, d.request, d.capacity]
        parts += [p for one in d.legs for p in (one.source, one.sink, one.request, one.capacity)]
    elif d.kind == 'formula':
        return set()
    else:
        parts = [d.init, d.lo, d.hi]
        parts += [p for ep in (d.outflow, d.inflow) if ep is not None for p in (ep.capacity, ep.request)]
    return {x.name for x in later} & _plain_names(parts)


def _sites(model):
    """A stable name for each place of the model where a draw is written: the site that a
    program gave it, or else its path in the model."""
    sites = dict(model.sites)

    def walk(x, path):
        if isinstance(x, E):
            if x._k == 'call' and x._a[1] == 'draw' and id(x) not in sites:
                sites[id(x)] = path
            for i, a in enumerate(x._a):
                walk(a, f'{path}/{i}')
        elif isinstance(x, (list, tuple)):
            for i, a in enumerate(x):
                walk(a, f'{path}/{getattr(a, "name", i)}')
        elif isinstance(x, dict):
            for k, a in x.items():
                walk(a, f'{path}/{k}')
        elif dataclasses.is_dataclass(x):
            for f in dataclasses.fields(x):
                walk(getattr(x, f.name), f'{path}.{f.name}')

    walk(model.templates, 'template')
    walk(model.setup, 'setup')
    for inst in model.instances:
        walk(inst.values, f'instance/{inst.id}')
    return sites
