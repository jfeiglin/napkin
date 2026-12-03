"""Triggers, resets and gates: the conditions that a run reads at each round, and the moments between
which their answers can change.

**A trigger** belongs to its event on one receiver (`plan.Trigger`) and exists for the whole run,
before the event ever starts. The conditions of each round (`conditions`) read every trigger, reset
and gate on the settled state:

- a trigger that is not armed rearms: with no reset, when its condition is false, or false just
  after now (it is then armed for a later visit, but not at this time); with `reset when C`, when
  C holds; with `reset after D`, once the time that its firing captured has come;
- an armed trigger whose condition holds fires: its captures take their values in written order,
  its body starts its event, it is disarmed, and a `reset after D` captures D;
- a gate (`until C`) releases its occurrence when C holds.

Then each assertion over state is checked on that settled state (`check`), and the firings act, by
receiver and declaration, and the released gates go on, in the order in which their occurrences
were made: what they start is the next round's, which settles it. A firing reads after the firings
before it: its captures, the arguments of its start, the entry and the delay of what it starts and
its `reset after D` read the rates of the sharing that preceded the firings (docs/design/decisions.md, change 27),
and a delay that reads a rate waits for the next settling
(`occurrences.py`). A manual start of the event consumes nothing of its trigger. A draw of a firing
(in a capture, in the start's arguments, in `reset after D`) is keyed by the firing's number
(`chance.py`).

**An assertion over state** (spec, "Assertions and their timing"; R-A2-15) must hold after every
round on its settled state, within the tolerance of what it reads. Between moments its watch
locates changes at the edges of the comparison band, through the inclusive horizon. Each contact
checks the complete assertion on the settled state. An assertion makes no stock placement.

**Reading a condition.** Numeric operands within the band of their own scales compare equal
(docs/design/decisions.md, change 29). This applies to stored and moving values alike. A boolean
formula is read through its expression, so its comparisons are read the same way, and so is a
membership `x in [lo, hi]` (the program's `within`): it is evaluated, so that a reversed interval
fails the run by name where it is read, then read as its chain `lo <= x <= hi`. `and` and `or`
read their terms left to right up to the one that decides, a conditional its selected side, and a
side its names as its evaluation asks for them (`reads.py`): a read with no value on a side that is
not taken (`since(e)` before the first start) fails nothing, and a comparison on such a side has no
contact to predict until it can be read.

**When an answer can change.** What holds between moments changes at the commits and settlings of
the moments, and every condition is read in every round. Between moments, each watched condition
(the condition of every trigger, the reset of a disarmed trigger, the gate of a waiting occurrence,
each assertion over state) gives the first time after now at which one of its comparisons on moving
values can change its answer (`predict`). Where a comparison is affine in what it reads and each
read is a line (the time; a store on its line; a rate of the family or of the lines, which holds
between their events), that is the root of its line: of a comparison whose only moving read is the
time (`t`, `since(e)`, the time less the newest start, or `elapsed(x)`), the time at which it
changes in exact arithmetic, as the clock builds a time (`moment.Clock`); of one store on its line,
its start plus its distance over its rate (their closed forms). So a condition on sets whose rates
hold between moments is exact.

**Values that turn** (docs/design/decisions.md, change 20). Where a read moves on a curve, the comparison is certified
step by step (`_contact`). Its difference d, the left side less the right, is a sum of what moves
with weights that hold between moments (`_weights`, which reads the still parts now), and its
physical crossing is where d reaches zero. A trigger or gate that fires there puts its
single store on the threshold, including through an invertible formula. For several stores the
incoming trajectory must satisfy the comparison's band at the canonical moment. A near approach
without a physical crossing can still change the comparison at the edge of its band. The window
is cut at the ends of the steps of the sets that it reads
(`breaks`), and each piece is read from the form of their solutions (`motion`,
`continuous/dense.py`: the cubic of a step of Radau's dense output, the closed form of compartments,
or a line). The form gives the rate of d at the start of the piece, how far that rate can move over
the piece, and the most that d can move over it (the bound on its rate over the piece, integrated
over the piece), so:

- an edge farther from d than the most that d can move over the piece, with the margins of what the
  run reads and of roundoff, is not reached there: d at the start of the piece is the form's sum
  and the parts that hold, read once at now, so a far piece costs no read;
- where the rate of d keeps its sign over the piece, its ends decide, and a crossing is found by
  bisection on the dense output to the crossing tolerance;
- elsewhere d may turn near an edge: the piece is halved, and each half is read again from the same
  output (no step of the integrator, no evaluation of a rate), until each piece is certain or
  shorter than the crossing tolerance, whose end then decides.

So an excursion inside one step is found, though the step's ends do not show it. A value that comes
within b of its threshold without crossing it enters the band, and the moment there reads the
condition within tolerance: a trigger fires there marked as a near-tie (below), or misses within
tolerance. The run stops with a diagnostic that names what it cannot certify: a side that is no such
sum (a product of moving values, a branch on one), a rate of a set that moves, a store of a set
whose way gives no form (a declared solver whose problem moves: unless it alone is read and only
rises or only falls, when the ends of the window decide), and a value that stays within roundoff of
an edge for more than `_HALVINGS` halvings of one step. `any` and `all` of yes/no values are read
through their members' comparisons; a sum is affine where its members are, and a count, a least or
a greatest value of what moves is not. A keyed read whose key or members move changes by steps that
the engine does not locate: a watched condition that reads one stops the run with a diagnostic.

That time is a moment, and so is an event of a way that changes what a watched condition reads (a
rate that jumps). The prediction holds within the window of the ways that it reads and is made again
after it. A strict comparison whose difference moves has no first instant: the run stops with a
diagnostic when such a condition is watched, never polling.

**Near-ties** (change 10). A tiny difference can flip a discrete outcome; the engine does not
compute it more precisely, it marks it. A condition whose answer was decided by a numeric comparison
with sides that differ by no more than their comparison band, now
and an instant later (`AFTER`), was decided within tolerance of its threshold: its trace entry has the
detail `near`, one (origin, comparison, difference, tolerance) for each such comparison that decides
its answer (`moment.near_ties`), the difference and the tolerance in canonical units. A firing
also records `band_entry` for a deciding comparison whose answer would change with zero band.
It keeps that row in `near` even when the sides move apart immediately after the firing. Sides that move
through the boundary, as at a crossing, differ by more an instant later: the answer then follows from
when they cross, and is no near-tie. So are marked:

- a firing, in its entry `fire`;
- an armed trigger whose condition is false, in an entry `miss` ("came within tolerance of its
  threshold and did not fire"). A trigger is read in every round, so a near-tie that holds from
  moment to moment would repeat: a `miss` is written when its near-ties differ from those of the
  trigger's last `miss` since it last fired. That memory is what the trace says (`_missed`), so a
  run restored from a checkpoint has it too. A comparison whose sides differ by more than the widest
  tolerance of the run has no near-tie, so a condition far from its threshold costs no more;
- a gate's release, in an entry `release` of the occurrence at the gate.

A stage's guard, an `if` and the guard of a case are marked the same way in the entry of their commit,
and a false guard in an entry `skip` of the stage that ran nothing (`moment.py`), with no instant
later: a stage reads its test once. A gate that stays shut is read again in every round, and is not
marked.
"""

from __future__ import annotations

import heapq
import math
import sys
from dataclasses import dataclass
from fractions import Fraction
from itertools import pairwise

from ...core import expr as nodes
from ...core.comparisons import against, signed_gap
from ...core.errors import ExpressionError
from ...program.record import Unavailable
from ..continuous import dense
from ..continuous.dense import Motion
from ..continuous.integrate import crossing_time, switch_time
from ..continuous.walk import walked
from ..failures import SimulationError
from .family import Family
from .lines import Lines
from .moment import Tx, in_unit, near_ties
from .plan import FORMULA, LOOKUP, RATE, REDUCE
from .reads import lazily

# The comparisons of `napkin/core/expr`, as functions of the difference of their sides and of the
# tolerance of what they read.
_CLOSED = {'le', 'ge', 'eq'}
# The edges of the band at which the answer of each comparison can change: `low` where the difference
# crosses -band (the answer of `d >= -band`), `high` where it crosses band (of `d <= band`).
_EDGES = {
    'ge': ('low',),
    'lt': ('low',),
    'le': ('high',),
    'gt': ('high',),
    'eq': ('low', 'high'),
    'ne': ('low', 'high'),
}
_ROUNDOFF = 64 * sys.float_info.epsilon  # the roundoff of a difference, relative to its terms
_HALVINGS = 4096  # the most halvings of one step that the prediction of a comparison reads
AFTER = 1e-6  # hours after now at which a condition is read "just after"


@dataclass(eq=False)
class State:
    """A trigger of one receiver in a run: whether it is armed, when it rearms after a `reset after`,
    the time at which a visit cannot fire it, and how often it fired."""

    plan: object
    armed: bool = True
    rearm_at: float | None = None
    blocked_at: float | None = None
    firings: int = 0


class Triggers:
    """The triggers and the watched conditions of one run (see the module)."""

    def __init__(self, run):
        self.run, self.plan = run, run.plan
        self.states = [State(trigger) for trigger in run.plan.triggers]
        self.contacts = []  # (time, watched key, version)
        self.witnesses = {}  # watched key -> (time, condition, physical crossings, band-entry reads)
        self.windows = []  # (time, watched key, version): the end of the window of a prediction
        self.version = {}  # watched key -> the version of its prediction
        self.readers = {}  # engine name -> the watched keys that read it
        # (origin, member) of a trigger -> the near-ties of its last `miss` since it last fired, made
        # from the trace when first needed, so that a restored run has it as the trace gives it.
        self.missed = None

    # ---- reading --------------------------------------------------------------------------------

    def holds(self, node, t=None, band=True):
        """The truth of a condition now (or at time t inside the window of the ways)."""
        return bool(self._truth(node, self.run.now if t is None else t, band))

    def _truth(self, node, t, band, close=None):
        """The truth of a condition at time t; a comparison read on the way whose sides differ by no
        more than the widest tolerance of the run is added to `close`, when it is given, so that a
        condition with none has no near-tie to look for. It is read through boolean formulas with no
        recursion (`walk.walked`)."""
        return walked(self._truth_of(node, t, band, close))

    def _truth_of(self, node, t, band, close):
        """The computation of `_truth`: each part through a boolean formula is one that it yields."""
        plan, run = self.plan, self.run
        if isinstance(node, nodes.Const):
            return node.value
        if isinstance(node, nodes.Ref):
            found = plan.values.get(node.name)
            if found is not None and found.kind == FORMULA and found.boolean and node.name not in run.frozen:
                return (yield self._truth_of(found.node, t, band, close))
            return _known(run.value(node.name, t))
        if isinstance(node, nodes.BoolOp):
            decides = node.op == 'or'  # the answer of a term that decides the whole
            for part in node.values:
                if bool((yield self._truth_of(part, t, band, close))) == decides:
                    return decides
            return not decides
        if isinstance(node, nodes.Unary) and node.op == 'not':
            return not (yield self._truth_of(node.operand, t, band, close))
        if isinstance(node, nodes.IfElse):
            test = yield self._truth_of(node.test, t, band, close)
            return (yield self._truth_of(node.body if test else node.orelse, t, band, close))
        membership = nodes.membership(node)
        if membership is not None:
            # The membership itself first, which fails by name where its interval is reversed; then
            # its chain `lo <= x <= hi`, read within tolerance as any comparison.
            self.side(node, t)
            return (yield self._truth_of(membership[0], t, band, close))
        if isinstance(node, nodes.Compare):
            for left, op, right in zip(node.operands, node.ops, node.operands[1:]):
                a, b = self.side(left, t), self.side(right, t)
                if isinstance(a, bool | str) or isinstance(b, bool | str):
                    found = (a == b) if op == 'eq' else (a != b) if op == 'ne' else None
                    if found is None:
                        raise ExpressionError(f'{nodes.notation(node)}: only == and != compare these values')
                else:
                    if band or close is not None:
                        difference, tolerance = plan.units.comparisons.gap_band(
                            left, right, a, b, lambda n: self.side(n, t)
                        )
                    else:
                        difference, tolerance = float(a) - float(b), 0.0
                    if close is not None and against('eq', difference, tolerance):
                        close.append(node)
                    found = against(op, difference, tolerance if band else 0.0)
                if not found:
                    return False
            return True
        return self.side(node, t)

    def side(self, node, t):
        """The value of a side of a comparison at time t, which reads only what its evaluation takes
        (`reads.py`)."""
        return lazily(node, lambda name: self.run.value(name, t), self.plan.units, t)

    def _just_after(self, t, *parts):
        """Sample all operands at one time inside their prepared trajectories.
        During settlement a continuing step can end before t + AFTER. Preparing
        a new step here would use an unsettled field."""
        later = t + AFTER
        for name in self.moving_reads(*parts) - {'t'}:
            way = self._giver(name)
            if way is not None:
                later = min(later, way.probe_until)
        return max(t, later)

    def path_side(self, node, t):
        """A side read on the installed trajectories, also at the present time. At the present the
        run reads a stock's accepted ledger balance, which can differ from its trajectory in the
        last places. A contact search follows the trajectory, so it starts from the trajectory:
        otherwise a sign that differs only in roundoff is a crossing that never happens."""
        run = self.run

        def read(name):
            if t == run.now and name in run.ways.set_of and name not in run.written:
                return run.ways.value(name, t)
            return run.value(name, t)

        return lazily(node, read, self.plan.units, t)

    def near(self, node, origin, t, *, firing=None):
        """The near-ties of a condition that holds at time t (see the module): sides within the
        tolerance of what they read, now and an instant later."""

        def later(left, right):
            # A side that cannot be read an instant later is not shown to move through: it stays marked.
            try:
                at = self._just_after(t, left, right)
                a, b = self.side(left, at), self.side(right, at)
            except (ExpressionError, ArithmeticError, LookupError):
                return 0.0
            return signed_gap(a, b)

        def band_entry(left, right, a, b):
            witness = self.run.consumed.get((firing, nodes.text(left), nodes.text(right), a, b))
            return witness is None or witness[1] != t

        return near_ties(
            node,
            origin,
            self.plan,
            self.run.frozen,
            lambda side: self.side(side, t),
            later,
            band_entry=band_entry if firing is not None else None,
        )

    def gap_band(self, left, right, t, gap=None):
        def read(node):
            return self.side(node, t)

        return self.plan.units.comparisons.gap_band(left, right, read(left), read(right), read, gap)

    def within(self, left, right, t, gap):
        return against('eq', *self.gap_band(left, right, t, gap))

    def moving_reads(self, *parts, through_rates=True):
        """The engine names that the nodes read, through formulas, that move between moments: the
        time, the stores of the sets, and the rates of flows."""
        run, plan = self.run, self.plan
        found = set()
        for part in parts:
            expanded = plan.reads_now(
                plan.field_inputs(plan.expansion(part)) if through_rates else plan.expansion(part)
            )
            if expanded.time:
                found.add('t')
            for name in expanded.leaves:
                value = plan.values.get(name)
                if name in run.ways.set_of or (value is not None and value.kind == RATE):
                    found.add(name)
                elif name in run.ways.result_of and run.ways.sets[run.ways.result_of[name]][0].moves:
                    found.add(name)  # a result of a solver whose problem moves between moments
        return found

    # ---- the conditions of a round ------------------------------------------------------------------

    def conditions(self):
        """Read every trigger, reset and gate on the settled state, with the near-ties of each that
        fires or releases, and check each assertion over state there (`check`); then act (see the
        module)."""
        run = self.run
        t = run.now
        fires = []
        for state in self.states:
            trigger = state.plan
            if not state.armed:
                reset = trigger.reset
                if reset is None:
                    if not self.holds(trigger.test):
                        state.armed = True
                    elif not self.holds(trigger.test, self._just_after(t, trigger.test)):
                        state.armed, state.blocked_at = True, t
                elif reset[0] == 'when':
                    state.armed = self.holds(reset[1])
                elif state.rearm_at is not None and run.clock.due(state.rearm_at, t, run.moment.round == 1):
                    state.armed = True  # its time has come, by the clock (`moment.Clock`)
            if state.armed and state.blocked_at != t:
                close = []
                if self._truth(trigger.test, t, True, close):
                    near = self.near(trigger.test, trigger.origin, t)
                    band_entry = (
                        self.near(trigger.test, trigger.origin, t, firing=trigger.key) if close else ()
                    )
                    fires.append((state, near, band_entry))
                elif close:
                    self.miss(trigger)
        releases = []
        for live in run.occurrences.waiting():
            step = live.plan.event.steps[live.step]
            node = run.occurrences.node(step.test, live.plan.scope, step.origin)
            if self.holds(node):
                releases.append((live, step.origin, self.near(node, step.origin, t)))
        self.check()
        for state, near, band_entry in fires:
            self.fire(state, near, band_entry)
        for live, origin, near in releases:
            if live.waiting:
                if near:
                    run.recorder.entry(t, 'release', origin, live.id, near=near)
                run.occurrences.reach(live, live.step + 1)

    def miss(self, trigger):
        """An armed trigger whose condition is false: an entry `miss` when it came within tolerance of
        its threshold (`near`, now and an instant later), unless the trigger's last `miss` since it
        last fired has the same near-ties, so that a near-tie that holds from moment to moment is in
        the trace once."""
        run = self.run
        near = self.near(trigger.test, trigger.origin, run.now)
        if not near:
            return
        missed = self._missed()
        if missed.get((trigger.origin, trigger.member)) != near:
            missed[(trigger.origin, trigger.member)] = near
            run.recorder.entry(run.now, 'miss', trigger.origin, trigger.member, near=near)

    def _missed(self):
        """The near-ties of the last `miss` of each trigger since it last fired, as the trace has them."""
        if self.missed is None:
            self.missed = {}
            for entry in self.run.recorder.trace:
                if entry.kind == 'fire':
                    self.missed.pop((entry.part, entry.owner), None)
                elif entry.kind == 'miss':
                    self.missed[(entry.part, entry.owner)] = entry.detail('near')
        return self.missed

    def fire(self, state, near, band_entry):
        """A firing: the captures in written order, the start of the event, the reset; `near` are the
        near-ties of its condition as the conditions read it. A draw of the firing is keyed by its
        number (`chance.py`). Its rates are those of the preceding sharing, also after an earlier firing started a flow."""
        run, moment = self.run, self.run.moment
        trigger = state.plan
        run.chance.firing[trigger.key] = state.firings + 1
        tx = Tx(trigger.member, stage=False)
        for name, node in trigger.captures:
            value, direct, dependencies = moment.argument(node, tx)
            run.env[name] = value
            tx.captures[name] = {name: direct, **dependencies}
        tx.near = (*near, *(tie for tie in band_entry if tie not in near))
        moment.execute(trigger.body, tx, trigger.scope)
        state.armed, state.firings = False, state.firings + 1
        if trigger.reset is not None and trigger.reset[0] == 'after':
            # The time at which it rearms is the clock's: exact from the duration (`moment.Clock`).
            duration = run.clock.value(trigger.reset[1], run.value, run.now)
            if isinstance(duration, bool) or not isinstance(duration, int | float | Fraction) or duration < 0:
                shown = in_unit(
                    run.plan.units, float(duration) if isinstance(duration, Fraction) else duration, 'h'
                )
                raise SimulationError(
                    f'{trigger.origin}: reset after {shown}, which is no duration', kind='bad_duration'
                )
            state.rearm_at = run.clock.later(run.now, duration)
        del run.chance.firing[trigger.key]
        details = tx.details()
        if band_entry:
            details['band_entry'] = band_entry
        run.recorder.entry(run.now, 'fire', trigger.origin, trigger.member, **details)
        self._missed().pop((trigger.origin, trigger.member), None)
        moment.again = True
        moment.commit(tx)

    def check(self):
        """Check each complete assertion on the settled state, including a predicted band exit."""
        t = self.run.now
        for origin, member, node in self.plan.checks:
            if not self.holds(node):
                owner = f' for {member}' if member else ''
                raise SimulationError(
                    f'{origin}: the assertion does not hold{owner} at t = {t:g} h', kind='assertion'
                )

    def next_timer(self):
        """The earliest time after now at which a disarmed trigger rearms, or None."""
        return min((at for at, _ in self.rearms()), default=None)

    def rearms(self):
        """Timers that may fire their trigger again when they expire."""
        for index, state in enumerate(self.states):
            if not state.armed and state.rearm_at is not None and state.rearm_at > self.run.now:
                yield state.rearm_at, ('when', index)

    # ---- watching -------------------------------------------------------------------------------------

    def watched(self):
        """Each watched condition: (key, node)."""
        run = self.run
        found = []
        for index, state in enumerate(self.states):
            found.append((('when', index), state.plan.test))
            if not state.armed and state.plan.reset is not None and state.plan.reset[0] == 'when':
                found.append((('reset', index), state.plan.reset[1]))
        for live in run.occurrences.waiting():
            step = live.plan.event.steps[live.step]
            found.append((('gate', live.id), run.occurrences.node(step.test, live.plan.scope, step.origin)))
        for index, (_, _, node) in enumerate(self.plan.checks):
            found.append((('assert', index), node))
        return found

    def reads_any(self, names):
        """Whether a watched condition reads any of `names`."""
        return any(name in self.readers for name in names)

    def predict_all(self):
        """Predict from the settled state once all rounds, gate changes and rearms are complete."""
        self.contacts, self.windows, self.version, self.readers = [], [], {}, {}
        self.witnesses.clear()
        watched = self.watched()
        for key, node in watched:
            self._index(key, node)
        self.run.ways.schedule_deadlines()
        for key, node in watched:
            self._watch(key, node)

    def invalidate(self, names):
        """Expire predictions that read a changed name, including contacts on surviving trajectories."""
        keys = {key for name in names for key in self.readers.get(name, ())}
        for key in keys:
            self.version[key] += 1
            self.witnesses.pop(key, None)
        return keys

    def predict(self, names):
        """The next contact again of the watched conditions that read `names`, and of those whose
        window has ended."""
        keys = self.invalidate(names)
        windows, now = self.windows, self.run.now
        while windows and windows[0][0] <= now:
            _, key, version = heapq.heappop(windows)
            if self.version.get(key) == version:
                keys.add(key)
        if keys:
            for key, node in self.watched():
                if key in keys:
                    self._index(key, node)
                    self._watch(key, node)

    def next_contact(self):
        """The time of the earliest predicted contact, or inf."""
        contacts = self.contacts
        while contacts and contacts[0][2] != self.version.get(contacts[0][1]):
            heapq.heappop(contacts)
        return contacts[0][0] if contacts else math.inf

    def _index(self, key, node):
        reads = self.plan.reads_now(self.plan.expansion(node))
        for name in set(reads.leaves) | set(reads.formulas):
            self.readers.setdefault(name, set()).add(key)

    def _watch(self, key, node):
        version = self.version[key] = self.version.get(key, 0) + 1
        at, until, witnesses, band_reads = self._next(node, strict=key[0] != 'assert')
        if witnesses or band_reads:
            self.witnesses[key] = at, node, witnesses, band_reads
        else:
            self.witnesses.pop(key, None)
        if math.isfinite(at):
            heapq.heappush(self.contacts, (at, key, version))
        elif math.isfinite(until):
            heapq.heappush(self.windows, (until, key, version))

    def _atoms(self, node, positive=True):
        """The comparisons of a condition, through its boolean formulas, each with its polarity
        (whether `not` turns it over), found with no recursion (`walk.walked`)."""
        return walked(self._atoms_of(node, positive))

    def _atoms_of(self, node, positive):
        """The computation of `_atoms`: each part through a boolean formula is one that it yields."""
        found = self.plan.values
        if isinstance(node, nodes.Ref):
            value = found.get(node.name)
            if (
                value is not None
                and value.kind == FORMULA
                and value.boolean
                and node.name not in self.run.frozen
            ):
                return (yield self._atoms_of(value.node, positive))
            if value is not None and value.kind == REDUCE and value.boolean:
                # `any` or `all` of yes/no values changes only where one of its members does.
                reduction = self.plan.reductions[node.name]
                atoms = []
                for k in self.run.kept_of(node.name) if reduction.names else ():
                    atoms += yield self._atoms_of(nodes.ref(reduction.names[k]), positive)
                return atoms
            return []
        if isinstance(node, nodes.Unary) and node.op == 'not':
            return (yield self._atoms_of(node.operand, not positive))
        membership = nodes.membership(node)
        if membership is not None:
            return (yield self._atoms_of(membership[0], positive))  # its chain `lo <= x <= hi`
        if isinstance(node, nodes.Compare):
            return [
                (left, op, right, positive)
                for left, op, right in zip(node.operands, node.ops, node.operands[1:])
            ]
        atoms = []
        for child in node.children:
            atoms += yield self._atoms_of(child, positive)
        return atoms

    def _next(self, node, strict=True):
        """The first time after now at which a comparison of the condition on moving values can change
        its answer (inf for none), and the end of the window in which that holds. A strict threshold
        on a moving value has no first instant at which it holds (`strict`); an assertion fails at the
        first instant at which it does not, which either form has."""
        run = self.run
        now, earliest, window = run.now, math.inf, math.inf
        witnesses = []
        band_reads = set()
        node = walked(self._reachable(node, assertion=not strict))
        atoms = self._atoms(node)
        moving_atoms = []
        for atom in atoms:
            direct = self.moving_reads(atom[0], atom[2], through_rates=False)
            if not direct or not all(run.ways.held_rate(name) for name in direct):
                moving_atoms.append(atom)
        parts = (
            [node]
            if len(atoms) == len(moving_atoms)
            else [part for a, _, b, _ in moving_atoms for part in (a, b)]
        )
        stepping = self._moving_lookups(*parts)
        if stepping:
            raise SimulationError(
                f'the first contact of {nodes.notation(node)} cannot be certified: it reads {stepping[0]}, a '
                'keyed read whose key or members move between moments, which changes by steps that the '
                'engine does not locate; compare what it is keyed by with the keys, or use an inspection '
                'schedule',
                kind='contact_uncertified',
            )
        for left, op, right, positive in moving_atoms:
            moving = self.moving_reads(left, right)
            if not moving:
                continue
            until = self._window(moving)
            window = min(window, until)
            if until <= now:
                continue
            try:
                start = self.path_side(left, now) - self.path_side(right, now)
                linear = strict and (
                    self._linear(moving)
                    and _affine(left, moving, self.plan)
                    and _affine(right, moving, self.plan)
                )
                end = self.side(left, until) - self.side(right, until) if linear else None
            except (TypeError, ValueError):
                continue  # sides that are no numbers
            if not strict:
                # Assertions observe the logical comparison, including at equality on entry.
                # A change in an atom schedules a settled read of the complete assertion.
                # It supplies no physical crossing or stock placement.
                until = min(until, self.plan.horizon)
                if until > now:
                    root = self._assertion_contact(left, op, right, moving, now, until, float(start))
                    if root is not None:
                        earliest = min(earliest, root)
                continue
            if linear and start == end:
                continue
            if strict and (op in _CLOSED) != positive:
                raise SimulationError(
                    f'a strict threshold on a value that changes continuously: '
                    f'{nodes.notation(left)} {_SPELLING[op]} {nodes.notation(right)} has no first instant; use an '
                    'inclusive threshold',
                    kind='strict_threshold',
                )
            if linear:
                # A comparison on its boundary now changes its answer just after now, which this
                # moment reads (`holds` just after); else the root of its line, however near.
                root = self._exact_root(left, right, moving, now)
                if root is None:
                    root = now + start / (start - end) * (until - now)
                if self.within(left, right, now, start) or root <= now:
                    continue
                if root > until:
                    if not run.clock.within(root, until):
                        continue
                    root = self._continued_root(left, right, moving, until)
                physical = True
            else:
                root = self._contact(left, op, right, moving, now, until, float(start), physical=True)
                physical = root is not None
                if root is None:
                    # A turning or asymptotic value can enter the comparison band without ever
                    # reaching the threshold. It may fire there, but it has no level to snap.
                    root = self._contact(left, op, right, moving, now, until, float(start))
                    if root is not None and run.clock.within(root, until):
                        crossing = self._continued_root(left, right, moving, until)
                        if crossing is not None:
                            root, physical = crossing, True
            if root is not None and physical and not self.holds(node, root):
                # At a steep physical crossing adjacent clock floats can straddle
                # the entire amount band. Use the earliest representable time at
                # which the complete inclusive guard observes its outgoing state.
                after = math.nextafter(root, math.inf)
                if self.holds(node, after):
                    root = after
            if root is not None and root <= earliest:
                if root < earliest:
                    witnesses.clear()
                    band_reads.clear()
                earliest = root
                if physical:
                    witnesses.append((left, right))
                else:
                    band_reads.update(moving)
        return earliest, window, tuple(witnesses), band_reads

    def _assertion_contact(self, left, op, right, moving, now, until, start):
        """Watch the logical edge. With two moving operands the band can turn while their
        difference stays constant. Its width is the maximum of five affine sides: the floor
        width and the two signs of each operand times the factor. For a gap within an edge,
        one side that covers it is enough until that side ceases to do so. For a gap outside
        the edge, any side can admit it. A change schedules a fresh read of the whole assertion."""
        comparisons = self.plan.units.comparisons

        def floor_control(node):
            changing = self.moving_reads(node, through_rates=False)
            if any(not self.run.ways.held_rate(name) for name in changing):
                raise SimulationError(
                    f'the first contact of {nodes.notation(left)} {_SPELLING[op]} {nodes.notation(right)} '
                    f'cannot be certified: its comparison floor reads {nodes.notation(node)}, which moves '
                    'between moments',
                    kind='contact_uncertified',
                )
            return self.side(node, now)

        fixed = comparisons.band_floor(left, right, floor_control)
        # If just one operand moves, each signed edge is monotone in that operand for a factor < 1.
        if comparisons.factor < 1 and (not self.moving_reads(left) or not self.moving_reads(right)):
            return self._contact(left, op, right, moving, now, until, start)
        sides = [(fixed, nodes.const(fixed))]
        for operand in (left, right):
            value = float(self.path_side(operand, now))
            for factor in (comparisons.factor, -comparisons.factor):
                sides.append((factor * value, nodes.binary('mul', nodes.const(factor), operand)))
        gap = nodes.binary('sub', left, right)
        largest = max(sides, key=lambda item: item[0])
        first = None
        for edge in _EDGES[op]:
            distance, residual = (start, gap) if edge == 'high' else (-start, nodes.unary('neg', gap))
            for width, side in [largest] if distance <= largest[0] else sides:
                limit = min(until, first) if first is not None else until
                at = self._contact(residual, 'le', side, moving, now, limit, distance - width, zero_band=True)
                if at is not None:
                    first = at
        return first

    def _reachable(self, node, assertion=False):
        """Remove a held short-circuit prefix for this prediction. A discrete write
        rebuilds the prediction from the original expression and its full dependencies."""
        if isinstance(node, nodes.Ref):
            found = self.plan.values.get(node.name)
            if (
                found is not None
                and found.kind == FORMULA
                and found.boolean
                and node.name not in self.run.frozen
            ):
                return (yield self._reachable(found.node, assertion))
        if assertion and isinstance(node, nodes.Unary) and node.op == 'not':
            return nodes.unary('not', (yield self._reachable(node.operand, assertion)))
        if assertion and isinstance(node, nodes.IfElse):
            test = yield self._reachable(node.test, assertion)
            if self.holds(test):
                return nodes.if_else(test, (yield self._reachable(node.body, assertion)), nodes.const(False))
            return nodes.if_else(test, nodes.const(False), (yield self._reachable(node.orelse, assertion)))
        if not isinstance(node, nodes.BoolOp):
            return node
        decides = node.op == 'or'
        for i, operand in enumerate(node.values):
            part = yield self._reachable(operand, assertion)
            if self.moving_reads(part) or self._moving_lookups(part):
                if assertion:
                    active = [part]
                    for other in node.values[i + 1 :]:
                        if self.holds(active[-1]) == decides:
                            break
                        active.append((yield self._reachable(other, assertion)))
                    return nodes.boolean(node.op, active) if len(active) > 1 else part
                if i == 0 and part == operand:
                    return node
                remaining = (part, *node.values[i + 1 :])
                return nodes.boolean(node.op, remaining) if len(remaining) > 1 else part
            if self.holds(part) == decides:
                return nodes.const(decides)
        return nodes.const(not decides)

    def _continued_root(self, left, right, moving, end):
        """A separate stock threshold may land a few ulps after the dense endpoint
        of a physical switch. Certify its crossing in the incoming time band before
        treating the comparison as a mere near approach."""
        run = self.run
        stocks = moving if 't' not in moving else moving - {'t'}
        if not stocks or not stocks <= run.plan.moving:
            return None
        ways = {name: run.ways.instance_of(name) for name in stocks}
        through = run.clock.apart(end)
        if not any(
            end in getattr(way, 'cap_turns', ()) or any(way.contacts_at(end, through))
            for way in ways.values()
        ):
            return None
        tx = Tx('')

        def gap(at):
            tx.writes = {name: way.incoming_level(name, at) for name, way in ways.items()}
            read = lambda name: run.value(name, at, tx)  # noqa: E731
            return lazily(left, read, self.plan.units, at) - lazily(right, read, self.plan.units, at)

        first, last = gap(end), gap(through)
        if first != 0 and last != 0 and (first > 0) == (last > 0):
            return None
        return crossing_time(gap, end, through, accepted=(first, last))

    def separate_contacts(self, t, through):
        """Witnesses inside the time window whose stock cannot join this moment."""
        if self.next_contact() <= through:
            for at, _, pairs, _ in self.witnesses.values():
                if (
                    at != t
                    and self.run.clock.within(at, t)
                    and any(not self.anchor(None, *pair, t, at) for pair in pairs)
                ):
                    yield at

    def arrival_at(self, t, levels):
        """Give the physical placements and the moving names that reached a comparison band.
        A band entry can change the outgoing rates even when the stock keeps its balance."""
        changed, crossings = set(), []
        if self.next_contact() > self.run.clock.apart(t):
            return levels, changed, crossings
        for key, (at, test, pairs, band_reads) in self.witnesses.items():
            if not self.run.clock.within(at, t) or at > self.run.arrival_through:
                continue
            changed.update(band_reads)
            if not pairs or key[0] not in ('when', 'gate'):
                continue
            if key[0] == 'when' and not self.states[key[1]].armed:
                continue
            if not self.holds(test, at):
                continue
            for left, right in pairs:
                if at == t or self.anchor(None, left, right, t, at):
                    self.anchor(levels, left, right, t, at)
                    if key[0] == 'when':
                        crossings.append((self.states[key[1]].plan.key, left, right, at))
        return levels, changed, crossings

    def landed(self, crossings, t):
        """Keep the accepted operands of each physically located firing threshold at this moment.
        A later stage can change either operand before the firing reads it."""
        for firing, left, right, at in crossings:
            key = (firing, nodes.text(left), nodes.text(right), self.side(left, t), self.side(right, t))
            self.run.consumed[key] = at, t

    def anchor(self, levels, left, right, t, located):
        """The single-store level implied by a contact, or verification of a multi-store contact.
        Affine aliases give the same correction as the underlying store. For several stores the
        only admissible state is the one their flows reached on the incoming trajectory.
        With no destination dict, test whether this crossing can join a different time."""
        # Locating a rate can use its defining stock or clock expression. Reading
        # the resulting rate does not give a trigger ownership of that inventory.
        moving = self.moving_reads(left, right, through_rates=False)
        stocks = moving if moving <= self.plan.moving else moving & self.plan.moving
        if not stocks:
            return True
        tx = Tx('')
        tx.writes = {name: self.run.ways.instance_of(name).incoming_level(name, t) for name in stocks}
        if len(moving) > 1 and levels is None and located != t:
            # Two fast stocks can nearly cancel in a comparison. A clock or
            # another moving operand cannot widen either stock's own band.
            for name, actual in tx.writes.items():
                target = self.run.ways.instance_of(name).incoming_level(name, located)
                if abs(actual - target) > self.run.comparison_band(name, actual, target):
                    return False

        def side(node):
            return lazily(node, lambda name: self.run.value(name, t, tx), self.plan.units, t)

        a, b = side(left), side(right)
        if len(moving) == 1:
            (name,) = moving
            if _affine(left, moving, self.plan) and _affine(right, moving, self.plan):
                slope = self._weights(left, moving, t).get(name, 0.0) - self._weights(right, moving, t).get(
                    name, 0.0
                )
                if not slope:
                    return True
                value = tx.writes[name] - (a - b) / slope
            else:
                # Invert on the branch containing the physical root, even if the canonical
                # clock lies on its other side. Only the one underlying inventory varies.
                at_root = self.run.ways.instance_of(name).incoming_level(name, located)

                def residual(level):
                    tx.writes[name] = level
                    return side(left) - side(right)

                value = _inverse_level(at_root, self.run.bounds[name], residual)
            if levels is None:
                actual = self.run.ways.instance_of(name).incoming_level(name, t)
                return abs(value - actual) <= self.run.comparison_band(name, value, actual)
            levels.add(name, value, at=located)
            tx.writes[name] = value
            a, b = side(left), side(right)
        gap, band = self.plan.units.comparisons.gap_band(left, right, a, b, side)
        if levels is None:
            return not against('ne', gap, band)
        if against('ne', gap, band):
            raise SimulationError(
                f'the crossing of {nodes.notation(left)} and {nodes.notation(right)} at {t:g} h '
                f'cannot be certified: residual {gap:g} exceeds the comparison band {band:g}',
                kind='contact_uncertified',
            )

    def switching_time(self, left, right, moving, outgoing, affine):
        """A held equality ends when it leaves its band. An open side ends on its physical return."""
        now = self.run.now
        until = self._window(moving)
        if until <= now:
            return None
        pair, units = (left, right), self.plan.units

        def reader(t):
            return lambda node: self.side(node, t)

        if not affine:
            ways = {self._giver(name) for name in moving if name != 't'}
            breaks = sorted({at for way in ways if hasattr(way, 'breaks') for at in way.breaks(now, until)})
            for s, e in pairwise((now, *breaks, until)):
                at = switch_time(pair, reader, s, e, units, outgoing)
                if at is not None:
                    return at
            return None
        if self._linear(moving):
            if outgoing == 0:
                return switch_time(pair, reader, now, until, units, outgoing)
            start = self.side(left, now) - self.side(right, now)
            end = self.side(left, until) - self.side(right, until)
            if start == end:
                return None
            exact = self._exact_root(left, right, moving, now)
            if exact is None:
                exact = now + start / (start - end) * (until - now)
            return switch_time(pair, reader, now, until, units, outgoing, accepted=(start, end), exact=exact)
        start = self.side(left, now) - self.side(right, now)
        op = {-1: 'ge', 0: 'eq', 1: 'le'}[outgoing]
        return self._contact(left, op, right, moving, now, until, start, outgoing=outgoing)

    def _contact(
        self, left, op, right, moving, now, until, start, outgoing=None, physical=False, *, zero_band=False
    ):
        """The first time in (now, until] at which a comparison of values on curves can change its
        answer, read within its band, or None: step by step, each piece of a step skipped, decided by
        its ends, or halved (see the module). `start` is its difference now."""
        # Search the modeled interval first. Only a contact still missing there
        # needs the incoming continuation through the horizon's coincidence band.
        horizon = self.plan.horizon
        if now < horizon < until:
            at = self._contact(
                left, op, right, moving, now, horizon, start, outgoing, physical, zero_band=zero_band
            )
            if at is not None:
                return at
            start = self.side(left, horizon) - self.side(right, horizon)
            now = horizon
        spelled = f'{nodes.notation(left)} {_SPELLING[op]} {nodes.notation(right)}'
        crossing = self.plan.numerics.crossing
        read = {now: start}
        widths = {}

        def width(t):
            if outgoing or physical or zero_band:
                return 0.0
            if t not in widths:
                widths[t] = float(self.gap_band(left, right, t)[1])
            return widths[t]

        def difference(t):
            # The difference as the run reads it at time t, on the dense output of its sets.
            found = read.get(t)
            if found is None:
                found = read[t] = float(self.side(left, t)) - float(self.side(right, t))
            return found

        edges = _EDGES[op]
        before = {edge: False if outgoing else _side(edge, start, width(now)) for edge in edges}
        motion, breaks = self._forms(left, right, moving, now, until, spelled)
        halvings, offset = [0], None

        def root(edge, s, e, speed=None):
            if physical:
                return crossing_time(
                    difference, s, e, within=lambda at, gap: self.within(left, right, at, gap)
                )
            if outgoing == 0:
                return switch_time(
                    (left, right), lambda t: lambda node: self.side(node, t), s, e, self.plan.units, 0
                )
            if outgoing:
                return crossing_time(
                    difference,
                    s,
                    e,
                    side=outgoing,
                    speed=speed,
                    within=lambda at, gap: self.within(left, right, at, gap),
                )
            return self._bisect(difference, edge, width, before[edge], s, e)

        def first(s, e):
            """The first change in (s, e], a piece inside one form of each read, where the answer has
            not changed before s."""
            piece = motion(s, e)
            # The difference at s is the form's sum and the parts that hold, which the read now gives:
            # within twice the margin of what the run reads, and the roundoff of each.
            at = piece.value + offset
            band = width(s)
            roundoff = _ROUNDOFF * (piece.size + abs(at) + abs(offset) + band)
            reach = piece.change * (1 + _ROUNDOFF) + 2 * piece.margin + roundoff
            reach += abs(width(e) - band)
            near = [edge for edge in edges if abs(at - _EDGE[edge] * band) <= reach]
            if not near:
                return None  # every edge is farther than the difference can move here
            if piece.spread == 0 or abs(piece.rate) > piece.spread or e - s <= crossing:
                # Its rate keeps its sign (or the piece is within the crossing tolerance): its ends decide.
                if physical and abs(difference(e)) <= roundoff and abs(difference(e)) < abs(at):
                    # It reaches zero at the end of the piece within its roundoff, whose sign depends on
                    # the platform's arithmetic: a store that empties at a step's end. It crosses there.
                    return e
                changed = [edge for edge in near if _side(edge, difference(e), width(e)) != before[edge]]
                if not changed:
                    return None
                if outgoing is None and not physical and e - s <= crossing:
                    return e
                speed = abs(piece.rate) + piece.spread if abs(piece.rate) > piece.spread else None
                return min(root(edge, s, e, speed) for edge in changed)
            halvings[0] += 1
            if halvings[0] > _HALVINGS:
                raise SimulationError(
                    f'the first contact of {spelled} cannot be certified: its difference stays within '
                    f'the roundoff of its threshold through {_HALVINGS} halvings of a step from '
                    f't = {s:g} h; compare a value that moves away from its threshold, or use an '
                    'inspection schedule',
                    kind='contact_uncertified',
                )
            middle = 0.5 * (s + e)
            found = first(s, middle)
            return found if found is not None else first(middle, e)

        found = None
        if motion is None:
            # One store that only rises or only falls, whose way gives no form: the ends decide.
            changed = [edge for edge in edges if _side(edge, difference(until), width(until)) != before[edge]]
            found = min(
                (root(edge, now, until) for edge in changed),
                default=None,
            )
        else:
            points = [now, *breaks, until]
            offset = start - motion(now, points[1]).value
            for s, e in pairwise(points):
                halvings[0] = 0
                found = first(s, e)
                if found is not None:
                    break
        # A change just after now is read at the first instant that the engine tells apart from now:
        # what is due before it is due at now (`moment.Clock`).
        if outgoing is not None or physical:
            return found if found is not None and found > now else None
        return None if found is None else min(max(found, self.run.clock.apart(now)), until)

    def _forms(self, left, right, moving, now, until, spelled):
        """How the difference of a comparison's sides moves through the window (see the module): a
        function (s, e) -> its `Motion` over a piece inside one form of each read, and the times
        inside the window at which a form changes; (None, ()) for one store that only rises or only
        falls, of a way that gives no form. What the engine cannot bound stops the run by name."""
        plan, ways = self.plan, self.run.ways
        if not (_affine(left, moving, plan) and _affine(right, moving, plan)):
            raise SimulationError(
                f'the first contact of {spelled} cannot be certified: a side is no sum of what moves '
                'between moments with weights that hold between them (it multiplies, divides by or '
                'branches on such a value), so the engine has no bound on how far it moves in a step; '
                'compare such a sum, or use an inspection schedule',
                kind='contact_uncertified',
            )
        weights = self._weights(left, moving, now)
        for name, weight in self._weights(right, moving, now).items():
            weights[name] = weights.get(name, 0.0) - weight
        live = [name for name, weight in weights.items() if weight != 0]
        lines, curved, formless = [], {}, []  # lines: (weight, value, rate, since)
        for name in live:
            weight = weights[name]
            if name == 't':
                lines.append((weight, 0.0, 1.0, 0.0))
                continue
            if name in ways.set_of:
                line = ways.linear(name)
                instance = ways.instance_of(name)
                if line is not None:
                    lines.append((weight, *line))
                elif hasattr(instance, 'motion'):
                    curved.setdefault(instance, {})[name] = weight
                else:
                    formless.append(name)
                continue
            value = plan.values.get(name)
            instance = self._giver(name)
            held = (
                instance is None or isinstance(instance, Family | Lines) or getattr(instance, 'lines', False)
            )
            if value is not None and value.kind == RATE and held:
                continue  # a rate of the family or of the lines holds through the window
            raise SimulationError(
                f'the first contact of {spelled} cannot be certified: it reads {name}, which moves on a '
                'curve that the engine does not bound between moments (a rate of a set whose rates move, '
                'or a result of a solver whose problem moves); compare the stores that it moves, or use '
                'an inspection schedule',
                kind='contact_uncertified',
            )
        if formless:
            if live == formless[:1] and ways.monotone(formless[0]):
                return None, ()
            raise SimulationError(
                f'the first contact of {spelled} cannot be certified: it reads {formless[0]}, a store of a '
                'set whose way gives the engine no form of its steps (a declared solver whose problem '
                'moves), and is not one store that only rises or only falls; compare such a store, or use '
                'an inspection schedule',
                kind='contact_uncertified',
            )
        breaks = sorted({at for instance in curved for at in instance.breaks(now, until)})

        def motion(s, e):
            found = Motion()
            for weight, value, rate, since in lines:
                found += dense.line(weight * (value + rate * (s - since)), weight * rate, e - s)
            for instance, part in curved.items():
                found += instance.motion(part, s, e)
            return found

        return motion, breaks

    def _weights(self, node, moving, t):
        """The weight of each moving name in an affine node (`_affine`), through formulas and the sums
        of their kept entries: {name: weight}, with what holds between moments read at time t, found
        with no recursion (`walk.walked`)."""
        found = {}
        walked(self._weights_of(node, moving, t, 1.0, found))
        return found

    def _weights_of(self, node, moving, t, scale, found):
        """The computation of `_weights`: each part through a formula or a sum is one that it yields."""
        plan = self.plan
        if not (_reads(node, plan) & (moving | {'t'})):
            return
        if isinstance(node, nodes.Ref):
            value = plan.values.get(node.name)
            if node.name in moving or node.name == 't':
                found[node.name] = found.get(node.name, 0.0) + scale
            elif (
                value is not None
                and value.kind in (FORMULA, RATE)
                and value.node is not None
                and node.name not in self.run.frozen
            ):
                yield self._weights_of(value.node, moving, t, scale, found)
            elif value is not None and value.kind == REDUCE:
                names = plan.reductions[node.name].names  # a sum, which `_affine` admits
                for k in self.run.kept_of(node.name):
                    yield self._weights_of(nodes.ref(names[k]), moving, t, scale, found)
        elif isinstance(node, nodes.Unary):
            yield self._weights_of(node.operand, moving, t, -scale if node.op == 'neg' else scale, found)
        elif node.op in ('add', 'sub'):
            yield self._weights_of(node.left, moving, t, scale, found)
            yield self._weights_of(node.right, moving, t, -scale if node.op == 'sub' else scale, found)
        elif node.op == 'div':
            yield self._weights_of(node.left, moving, t, scale / float(self.side(node.right, t)), found)
        elif _reads(node.left, plan) & (moving | {'t'}):  # a product with one side that holds
            yield self._weights_of(node.left, moving, t, scale * float(self.side(node.right, t)), found)
        else:
            yield self._weights_of(node.right, moving, t, scale * float(self.side(node.left, t)), found)

    def _bisect(self, difference, edge, width, before, low, high):
        """The first time in (low, high] at which a difference that moves one way leaves the side
        `before` of an edge, to within the crossing tolerance: bisection, which keeps the change
        between its ends (the side at `low` is `before`, at `high` the other)."""
        crossing = self.plan.numerics.crossing
        while high - low > crossing:
            middle = 0.5 * (low + high)
            if middle in (low, high):
                break
            if _side(edge, difference(middle), width(middle)) == before:
                low = middle
            else:
                high = middle
        return high

    def _exact_root(self, left, right, moving, now):
        """The root of a comparison whose only moving read is the time (`t`, `since(e)` or
        `elapsed(x)` against what holds), which the clock gives exactly (`moment.Clock`): the sides
        are affine in the time, so their difference at now and an hour later, in exact arithmetic,
        gives the time at which it is zero; so `since(e) >= 0.2 h` after a start at 0.1 h changes at
        0.3 h, as `t >= 0.3 h` does. Or the root of one store on its line against what holds, the
        line's start plus its distance over its rate. None for any other comparison."""
        run, ways = self.run, self.run.ways
        if moving == {'t'}:
            clock = run.clock

            def difference(t):
                read = lambda name: run.value(name, now)  # noqa: E731 (what holds, now)
                return clock.value(left, read, t) - clock.value(right, read, t)

            try:
                begin = clock.exact(now)
                start = difference(begin)
                slope = difference(begin + 1) - start
                return None if slope == 0 else float(begin - start / slope)
            except (ExpressionError, ArithmeticError, TypeError, ValueError, LookupError):
                return None  # sides that exact arithmetic does not read: the line's root
        for side, other in ((left, right), (right, left)):
            if not isinstance(side, nodes.Ref) or moving != {side.name}:
                continue
            line = ways.linear(side.name) if side.name in ways.set_of else None
            if line is not None and line[1] != 0:
                value, slope, since = line
                return since + (float(self.side(other, now)) - value) / slope
        return None

    def _moving_lookups(self, *parts):
        """The keyed reads that the nodes read, through formulas, that move between moments."""
        plan, ways = self.plan, self.run.ways
        found = set()
        for part in parts:
            leaves = (
                plan.reads_now(plan.field_inputs(plan.expansion(part))).leaves | plan.expansion(part).stepped
            )
            found |= {leaf for leaf in leaves if leaf in plan.keyed and plan.lookup_moves(leaf, ways.set_of)}
        return sorted(found)

    def _giver(self, name):
        """The instance that moves a read (`moving_reads`), by what the read is, not by its spelling:
        a store's set, a rate's flow's set, or the set of the declared solver of a result (its own
        unknown, or a stored number that it determines); None for the time."""
        ways = self.run.ways
        if name in ways.set_of:
            return ways.instance_of(name)
        if name in ways.result_of:
            return ways.sets[ways.result_of[name]][1]
        return ways.instance_of(name.rsplit('.', 1)[0])

    def _window(self, moving):
        """The time until which the trajectories of the moving reads hold: the next moment that the
        run knows, or the next event of an instance that moves one of them."""
        until = self.run.limit
        for name in moving:
            instance = None if name == 't' else self._giver(name)
            if instance is not None:
                until = min(until, instance.peek())
        return until

    def _linear(self, moving):
        """Whether each moving read is a line through the window: the time, a store on a line, or a
        rate of the family or of the lines, which holds between their events. A result of a solver
        whose problem moves is none."""
        ways = self.run.ways
        for name in moving:
            if name == 't':
                continue
            if name in ways.set_of:
                if ways.linear(name) is None:
                    return False
                continue
            instance = self._giver(name)
            if name in ways.result_of or (
                instance is not None
                and not (isinstance(instance, Family | Lines) or getattr(instance, 'lines', False))
            ):
                return False
        return True


_SPELLING = {'le': '<=', 'ge': '>=', 'lt': '<', 'gt': '>', 'eq': '==', 'ne': '!='}
_EDGE = {'low': -1.0, 'high': 1.0}  # the place of each edge of a band, in bands


def _side(edge, difference, band):
    """The side of an edge of the band on which a difference lies: whether `difference >= -band` for
    the low edge, and whether `difference <= band` for the high one (`_COMPARE`)."""
    return difference >= -band if edge == 'low' else difference <= band


def _inverse_level(center, bounds, residual):
    """The representable level nearest a located, locally invertible, single-store root."""
    first = residual(center)
    if first == 0:
        return center
    distance = math.ulp(center)
    low = high = center
    for _ in range(54):  # from one ulp through the scale of the contact
        low, high = max(bounds[0], center - distance), min(bounds[1], center + distance)
        a, b = residual(low), residual(high)
        if a == 0:
            return low
        if b == 0:
            return high
        if (a > 0) != (b > 0):
            while True:
                mid = low + 0.5 * (high - low)
                if mid in (low, high):
                    return low if abs(a) <= abs(b) else high
                gap = residual(mid)
                if gap == 0:
                    return mid
                if (a > 0) == (gap > 0):
                    low, a = mid, gap
                else:
                    high, b = mid, gap
        distance *= 2
    return center  # a tangent; the caller still verifies its residual at the located level


def _affine(node, moving, plan):
    """Whether a node is affine in the moving names that it reads, through formulas, found with no
    recursion (`walk.walked`)."""
    return walked(_affine_of(node, moving, plan))


def _affine_of(node, moving, plan):
    """The computation of `_affine`: each part through a formula or a sum is one that it yields."""
    if isinstance(node, nodes.Const):
        return True
    if isinstance(node, nodes.Ref):
        value = plan.values.get(node.name)
        if value is not None and value.kind == LOOKUP:
            # A keyed read is a step in what it reads: affine only where nothing that it reads moves.
            return not (_reads(node, plan) & (moving | {'t'}))
        if value is not None and value.kind == REDUCE:
            # A sum of affine values is affine; a count, a least or a greatest value steps or bends.
            reduction = plan.reductions[node.name]
            if reduction.op == 'sum' and reduction.names is not None:
                for name in reduction.names:
                    if not (yield _affine_of(nodes.ref(name), moving, plan)):
                        return False
                return True
            return not (_reads(node, plan) & (moving | {'t'}))
        if (
            node.name in moving
            or node.name == 't'
            or value is None
            or value.node is None
            or value.kind not in (FORMULA, RATE)
        ):
            return True
        return (yield _affine_of(value.node, moving, plan))
    if isinstance(node, nodes.Unary) and node.op in ('neg', 'pos'):
        return (yield _affine_of(node.operand, moving, plan))
    if isinstance(node, nodes.Binary):
        if node.op in ('add', 'sub'):
            return bool((yield _affine_of(node.left, moving, plan))) and bool(
                (yield _affine_of(node.right, moving, plan))
            )
        still = [not (_reads(part, plan) & (moving | {'t'})) for part in (node.left, node.right)]
        if node.op == 'mul':
            if not (still[0] or still[1]):
                return False
            for part in (node.left, node.right):
                if not (yield _affine_of(part, moving, plan)):
                    return False
            return True
        if node.op == 'div':
            return still[1] and bool((yield _affine_of(node.left, moving, plan)))
    return not (_reads(node, plan) & (moving | {'t'}))


def _reads(node, plan):
    """The names that a node reads, through formulas, with the time."""
    expanded = plan.field_inputs(plan.expansion(node))
    return set(expanded.leaves) | ({'t'} if expanded.time else set())


def _known(value):
    """A value that a condition can read: an `Unavailable` one raises its reason (D7)."""
    if isinstance(value, Unavailable):
        raise ExpressionError(value.reason)
    return value
