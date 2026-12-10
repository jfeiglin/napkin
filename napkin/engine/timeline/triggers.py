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
the moments, and every condition is read in every round. In a round after the first, a read whose
reads did not change since it was made at this moment gives what it gave (`_read_once`): each value
that it read has the stamp that it had (`Run.stamps`), the ways give what they gave where it read
them (`Ways.version`), no formula was frozen, and the plan of the run changed no member of a
collection that it consulted and nothing else (`RunPlan.structure`: a finish of an occurrence changes
no table, and the values that it writes have stamps). A read that draws is made again. What a read
finds of the near-ties of a firing (`run.consumed`) changes where the run arrives at a moment only,
before its rounds. The state machine of the triggers runs in every round, on these
answers. Between moments, each watched condition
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

A search keeps what it asked (`_Asked`). It reads a side one time at a time: the difference, the band
that is made from the two sides, and a root that is tested against the band take the same read. It
asks each way one time for the motion of its part (`Way.motion` gives the function of a piece), and
the form of a dense output is made one time, so a piece runs the arithmetic of its form only.

So an excursion inside one step is found, though the step's ends do not show it. A value that comes
within b of its threshold without crossing it enters the band, and the moment there reads the
condition within tolerance: a trigger fires there marked as a near-tie (below), or misses within
tolerance. The run stops with a diagnostic that names what it cannot certify: a side that is no such
sum (a product of moving values, a branch on one), a rate of a set that moves, a store of a set
whose way gives no form (a declared solver whose problem moves: unless it alone is read and only
rises or only falls, when the ends of the window decide), and a value that stays within roundoff of
an edge for more than `PREDICTION_HALVINGS` halvings of one step. `any` and `all` of yes/no values are read
through their members' comparisons; a sum is affine where its members are, and a count, a least or
a greatest value of what moves is not. A keyed read whose key or members move changes by steps that
the engine does not locate: a watched condition that reads one stops the run with a diagnostic.

That time is a moment, and so is an event of a way that changes what a watched condition reads (a
rate that jumps). The prediction holds within the window of the ways that it reads and is made again
after it. A strict comparison whose difference moves has no first instant: the run stops with a
diagnostic when such a condition is watched, never polling.

**What a prediction keeps.** Which reads of a condition move, which keyed reads move, whether a side
is affine in what moves and which parts hold are answers about the structure of the run: they read
the plan of the run and the names that the sets hold, and no value. Each is found one time and kept
with the facts that it read (`kept`, `kept.Kept`): the source of each dynamic collection whose
members it consulted, each name that it asked the registry of the sets for, and each occurrence
that owns a name of its parts (`kept.owners`). A kept answer is dropped when a fact that it read
changes or its occurrence finishes, and every answer when a value gets a definition. So a start of
an occurrence finds again the answers that consulted the occurrences of its event, and no other;
a finish drops the answers about the occurrence. What reads values (the weights of an affine side) is found once from the predictions at the
end of a moment to the next moment (`analysis`). The checked run (`failures.FAST_PATHS_CHECKED`)
finds each kept answer again and compares.

**Near-ties** (change 10). A tiny difference can flip a discrete outcome; the engine does not
compute it more precisely, it marks it. A condition whose answer was decided by a numeric comparison
with sides that differ by no more than their comparison band, now
and an instant later (`JUST_AFTER`), was decided within tolerance of its threshold: its trace entry has the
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
from dataclasses import dataclass
from fractions import Fraction
from functools import partial
from itertools import chain, pairwise
from typing import NamedTuple

from ...core import expr as nodes
from ...core import linear as forms
from ...core.comparisons import against, signed_gap
from ...core.errors import ExpressionError, digits
from ...core.fold import PARTS, walked
from ...program.record import Unavailable
from .. import failures
from ..continuous import dense
from ..continuous.dense import Motion
from ..continuous.integrate import contact_band, switch_time
from ..failures import InternalFault, SimulationError
from ..locate import ARRIVAL, CROSSING, EXIT, Edge, Line, first_change, inverse_level, next_to_root
from ..numerics import JUST_AFTER
from .kept import Kept, owners
from .moment import Tx, in_unit, near_ties
from .plan import FINISHED, FORMULA, MEMBERS, RATE
from .reads import DRAWN, THE_WAYS, decided, lazily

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
_UNKNOWN = object()


class _Still(dict):
    """Which parts and names read nothing that moves, for some moving names (`Plan.reads_none_of`):
    part or name -> whether it holds, with the sources of the dynamic collections whose members
    the findings consulted (`sources`), so that a change of the members of one of them drops the
    table (`kept.Kept.table`)."""

    __slots__ = ('sources',)

    def __init__(self):
        super().__init__()
        self.sources = set()

    def forget(self, occurrences):
        """Drop each entry about one of the occurrences that finished (`kept.Kept.follow`): a part
        that names one of their names, or one of their names."""
        for part in [
            part
            for part in self
            if not occurrences.isdisjoint(owners((part,) if isinstance(part, str) else nodes.names(part)))
        ]:
            del self[part]


class _Held:
    """The names that the sets hold (`Ways.set_of`), for a finding that says which names it asked
    for: each joins `facts` (`kept.Kept.get`)."""

    __slots__ = ('facts', 'held')

    def __init__(self, held, facts):
        self.held, self.facts = held, facts

    def __contains__(self, name):
        self.facts.add(name)
        return name in self.held


@dataclass(eq=False)
class State:
    """A trigger of one receiver in a run: whether it is armed, when it rearms after a `reset after`,
    the time at which a visit cannot fire it, and how often it fired."""

    plan: object
    armed: bool = True
    rearm_at: float | None = None
    blocked_at: float | None = None
    firings: int = 0


class _Asked:
    """What one contact search has asked (`Triggers._contact`), each kept for the search. What a
    search reads holds through it: no moment is made inside one.

    - `value(node, t)`: the value of a node at time t (`Triggers.side`). So the difference of the two
      sides, the band that is made from them, a root that is tested against that band and a weight
      that one of them gives take one read of a side at a time.
    - `motion(way, part)`: the function of a piece that a way gives for the motion of its part of the
      difference (`Way.motion`), for each span of the window that the search walks."""

    __slots__ = ('motions', 'side', 'values')

    def __init__(self, side):
        self.side, self.values, self.motions = side, {}, {}

    def value(self, node, t):
        key = node, t
        found = self.values.get(key, _UNKNOWN)
        if found is _UNKNOWN:
            found = self.values[key] = self.side(node, t)
        return found

    def motion(self, way, part):
        key = way, tuple(part.items())
        found = self.motions.get(key)
        if found is None:
            found = self.motions[key] = way.motion(part)
        return found


class _Read(NamedTuple):
    """A read of a round (`Triggers._read_once`): the condition, its answer and the comparisons within
    tolerance, with what it read: each name with its stamp (`Run.stamps`), the length of the structure
    of the plan of the run, the sources of the collections that it consulted, the version of the ways
    where it read them (else None) and the count of the frozen formulas."""

    node: object
    answer: object
    close: tuple
    stamps: tuple
    position: int
    sources: frozenset
    ways: int
    frozen: int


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
        # What the predictions found of the conditions since the end of the last moment, by what they
        # asked (`_kept`); None inside a moment, which can change it (see the module).
        self.analysis = None
        # The reads of the rounds of the present moment, each with what it read (`_read_once`), and
        # whether the reads of a round are in progress (`conditions`).
        self.read, self.in_rounds = {}, False
        # What was found of the structure of the conditions, each answer with the facts that it read
        # (see the module): which reads move, which keyed reads move, whether a side is affine, and
        # the tables of the parts that hold (`_still`).
        self.kept = Kept(run.plan, run.ways.registered)
        # (left, right) of an assertion whose two sides move -> the nodes of the edges of its band
        # (`_edges`), made one time in a run.
        self.edges = {}

    def begin(self):
        """A moment begins: what the predictions found and what the rounds read hold no more (see the
        module)."""
        self.analysis, self.read = None, {}

    def _kept(self, key, find):
        """What `find()` gives, found once between two moments (`analysis`), at each call inside one."""
        analysis = self.analysis
        if analysis is None:
            return find()
        found = analysis.get(key, _UNKNOWN)
        if found is _UNKNOWN:
            found = analysis[key] = find()
        return found

    # ---- reading --------------------------------------------------------------------------------

    def holds(self, node, t=None, band=True):
        """The truth of a condition now (or at time t inside the window of the ways)."""
        return bool(self._truth(node, self.run.now if t is None else t, band))

    def _truth(self, node, t, band, close=None):
        """The truth of a condition at time t; a comparison read on the way whose sides differ by no
        more than the widest tolerance of the run is added to `close`, when it is given, so that a
        condition with none has no near-tie to look for. It is read through boolean formulas with no
        recursion (`fold.walked`). A read of the rounds is made once while what it read holds
        (`_read_once`): within the band of the comparisons, what `close` gets does not change the
        answer."""
        if self.in_rounds and band:
            return self._read_once(('truth', id(node), t), node, close, partial(self._walk, node, t, band))
        return self._walk(node, t, band, close)

    def _walk(self, node, t, band, close):
        return walked(
            decided(node, self._formula, partial(self._part, t), partial(self._compared, t, band, close))
        )

    def _read_once(self, key, node, close, read):
        """What `read(found)` gives of `node`, with the comparisons within tolerance in `found` (to
        `close`, when it is given), where it was not read at this moment or what it read changed
        since; else what it gave then (see the module). The checked run reads it again and compares
        (`failures.FAST_PATHS_CHECKED`)."""
        run = self.run
        kept = self.read.get(key)
        same = kept is not None and kept.node is node and self._holds_yet(kept)
        if same and not failures.FAST_PATHS_CHECKED:
            if close is not None:
                close.extend(kept.close)
            return kept.answer
        found, names, sources = [], set(), set()
        reading, run.reading = run.reading, names
        try:
            with run.plan.consulting(sources):
                answer = read(found)
        finally:
            run.reading = reading
        if reading is not None:
            reading.update(names)
        if same:
            if (answer, tuple(found)) != (kept.answer, kept.close):
                raise InternalFault(
                    f'{nodes.notation(node)}: a kept read of a round differs from the read now'
                )
        elif DRAWN not in names:
            stamps = run.stamps
            self.read[key] = _Read(
                node,
                answer,
                tuple(found),
                tuple((name, stamps.get(name, 0)) for name in names if isinstance(name, str)),
                len(run.plan.structure),
                frozenset(sources),
                run.ways.version if THE_WAYS in names else None,
                len(run.frozen),
            )
        if close is not None:
            close.extend(found)
        return answer

    def _holds_yet(self, kept):
        """Whether nothing that a kept read read changed (see the module). A formula is frozen once,
        where its occurrence finishes, and stays frozen: the count of the frozen formulas grows with
        each."""
        run = self.run
        if (kept.ways is not None and kept.ways != run.ways.version) or kept.frozen != len(run.frozen):
            return False
        for what, about in run.plan.structure[kept.position :]:
            if what not in (MEMBERS, FINISHED) or about in kept.sources:
                return False
        stamps = run.stamps
        return all(stamps.get(name, 0) == stamp for name, stamp in kept.stamps)

    def _formula(self, name):
        """The node of the boolean formula that a name of a condition reads through, or None: a name
        that an edit froze is the value that it has."""
        found = self.plan.values.get(name)
        if found is not None and found.kind == FORMULA and found.boolean and name not in self.run.frozen:
            return found.node
        return None

    def _part(self, t, node):
        """The answer at time t of a part of a condition that has no boolean structure."""
        if isinstance(node, nodes.Const):
            return node.value
        if isinstance(node, nodes.Ref):
            return _known(self.run.value(node.name, t))
        return self.side(node, t)

    def _compared(self, t, band, close, node):
        """The answer at time t of a chain of comparisons, each read within the tolerance of its
        sides (`band`), up to the link that fails."""
        for left, op, right in zip(node.operands, node.ops, node.operands[1:]):
            a, b = self.side(left, t), self.side(right, t)
            if isinstance(a, bool | str) or isinstance(b, bool | str):
                found = (a == b) if op == 'eq' else (a != b) if op == 'ne' else None
                if found is None:
                    raise ExpressionError(f'{nodes.notation(node)}: only == and != compare these values')
            else:
                if band or close is not None:
                    difference, tolerance = self.plan.units.comparisons.gap_band(left, right, a, b)
                else:
                    difference, tolerance = float(a) - float(b), 0.0
                if close is not None and against('eq', difference, tolerance):
                    close.append(node)
                found = against(op, difference, tolerance if band else 0.0)
            if not found:
                return False
        return True

    def side(self, node, t):
        """The value of a side of a comparison at time t, which reads only what its evaluation takes
        (`reads.py`)."""
        return lazily(node, lambda name: self.run.value(name, t), self.plan.units, t)

    def _just_after(self, t, *parts):
        """Sample all operands at one time inside their prepared trajectories.
        During settlement a continuing step can end before t + JUST_AFTER. Preparing
        a new step here would use an unsettled field."""
        later = t + JUST_AFTER
        for name in self.moving_reads(*parts) - {'t'}:
            way = self._giver(name)
            if way is not None:
                if self.run.reading is not None:
                    self.run.reading.add(THE_WAYS)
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
        tolerance of what they read, now and an instant later. A read of the rounds is made once
        while what it read holds (`_read_once`)."""
        if self.in_rounds:
            key = ('near', id(node), origin, t, firing)
            return self._read_once(key, node, None, lambda _: self._near(node, origin, t, firing))
        return self._near(node, origin, t, firing)

    def _near(self, node, origin, t, firing):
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
        return self.plan.units.comparisons.gap_band(left, right, self.side(left, t), self.side(right, t), gap)

    def within(self, left, right, t, gap):
        return against('eq', *self.gap_band(left, right, t, gap))

    def moving_reads(self, *parts, through_rates=True):
        """The engine names that the nodes read, through formulas, that move between moments: the
        time, the stores of the sets, and the rates of flows. Found one time, until what it read
        changes (`kept`): a caller does not change the set."""
        return self.kept.get(
            ('moving', parts, through_rates),
            lambda facts: self._moving_reads(parts, through_rates, facts),
            _names_of(parts),
        )

    def _moving_reads(self, parts, through_rates, facts):
        run, plan = self.run, self.plan
        found = set()
        for part in parts:
            expanded = plan.reads_now(
                plan.field_inputs(plan.expansion(part)) if through_rates else plan.expansion(part)
            )
            if expanded.time:
                found.add('t')
            facts.update(expanded.leaves)  # each is asked of the registry of the sets
            for name in expanded.leaves:
                value = plan.values.get(name)
                if name in run.ways.set_of or (value is not None and value.kind == RATE):
                    found.add(name)
                elif run.ways.moving_result(name):
                    found.add(name)  # a result of a solver whose problem moves between moments
        return found

    # ---- the conditions of a round ------------------------------------------------------------------

    def conditions(self):
        """Read every trigger, reset and gate on the settled state, with the near-ties of each that
        fires or releases, and check each assertion over state there (`check`); then act (see the
        module)."""
        run = self.run
        t = run.now
        self.in_rounds = True
        try:
            fires, releases = self._read_round(t)
        finally:
            self.in_rounds = False
        for state, near, band_entry in fires:
            self.fire(state, near, band_entry)
        for live, origin, near in releases:
            if live.waiting:
                if near:
                    run.recorder.entry(t, 'release', origin, live.id, near=near)
                run.occurrences.reach(live, live.step + 1)

    def _read_round(self, t):
        """The reads of a round (`conditions`): the triggers that fire, with their near-ties, and the
        gates that release, with theirs; an assertion that fails stops the run."""
        run = self.run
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
            node = run.plan.bound(step.test, live.plan.scope, step.origin)
            if self.holds(node):
                releases.append((live, step.origin, self.near(node, step.origin, t)))
        self.check()
        return fires, releases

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
            run.put(name, value)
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
                    f'{origin}: the assertion does not hold{owner} at t = {digits(t)} h', kind='assertion'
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
            found.append((('gate', live.id), run.plan.bound(step.test, live.plan.scope, step.origin)))
        for index, (_, _, node) in enumerate(self.plan.checks):
            found.append((('assert', index), node))
        return found

    def reads_any(self, names):
        """Whether a watched condition reads any of `names`."""
        return any(name in self.readers for name in names)

    def predict_all(self):
        """Predict from the settled state once all rounds, gate changes and rearms are complete; what
        the predictions find of the conditions holds from here to the next moment (`analysis`)."""
        self.analysis = {}
        self.contacts, self.windows, self.version, self.readers = [], [], {}, {}
        self.witnesses.clear()
        watched = self.watched()
        for key, node in watched:
            self._index(key, node)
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

    def _atoms(self, node):
        """The comparisons of a condition, through its boolean formulas, each with its polarity
        (whether `not` turns it over), found with no recursion (`fold.walked`)."""
        return walked(self._atoms_of(node, True))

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
            reduction = self.plan.collections.get(node.name)
            if reduction is not None and reduction.op in ('any', 'all'):
                # `any` or `all` of yes/no values changes only where one of its members does: its
                # members now, also of a read of members that change in a run (`Collection.asked`).
                atoms = []
                for name in reduction.asked(reduction.present(self.run), self.plan):
                    atoms += yield self._atoms_of(nodes.ref(name), positive)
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
                    self._linear(moving) and self._is_affine(left, moving) and self._is_affine(right, moving)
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
                    root = Line.through(now, start, until, end).root()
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
        # If just one operand moves, each signed edge is monotone in that operand for a factor < 1.
        if comparisons.factor < 1 and (not self.moving_reads(left) or not self.moving_reads(right)):
            return self._contact(left, op, right, moving, now, until, start)
        fixed, floor, scaled, gap, opposite = self._edges(left, right)
        sides = [(fixed, floor)]
        for operand, signed in zip((left, right), scaled, strict=True):
            value = float(self.path_side(operand, now))
            sides += [(factor * value, side) for factor, side in signed]
        largest = max(sides, key=lambda item: item[0])
        first = None
        for edge in _EDGES[op]:
            distance, residual = (start, gap) if edge == 'high' else (-start, opposite)
            for width, side in [largest] if distance <= largest[0] else sides:
                limit = min(until, first) if first is not None else until
                at = self._contact(residual, 'le', side, moving, now, limit, distance - width, zero_band=True)
                if at is not None:
                    first = at
        return first

    def _edges(self, left, right):
        """The nodes of the edges of the band of an assertion whose two sides move
        (`_assertion_contact`): the floor width and its constant, each operand times the factor and
        times its negative ((factor, node), for each operand), the difference of the operands, and its
        negative. They are a function of the two sides and of the units of the plan, so the run keeps
        them: a node that nothing holds is made again (`core/expr.py`), and then what the engine keeps
        by node (what a node reads, the function of a node) is made again with it, at each
        prediction."""
        found = self.edges.get((left, right))
        if found is None:
            comparisons = self.plan.units.comparisons
            fixed = comparisons.band_floor(left, right)
            gap = nodes.binary('sub', left, right)
            found = self.edges[left, right] = (
                fixed,
                nodes.const(fixed),
                tuple(
                    tuple(
                        (factor, nodes.binary('mul', nodes.const(factor), operand))
                        for factor in (comparisons.factor, -comparisons.factor)
                    )
                    for operand in (left, right)
                ),
                gap,
                nodes.unary('neg', gap),
            )
        return found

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
        of a physical switch, or of a kink of the sharing (`Way.kink_at`). Certify its
        crossing in the incoming time band before treating the comparison as a mere near
        approach."""
        run = self.run
        stocks = moving if 't' not in moving else moving - {'t'}
        if not stocks or not stocks <= run.plan.moving:
            return None
        ways = {name: run.ways.instance_of(name) for name in stocks}
        through = run.clock.apart(end)
        if not any(way.kink_at(end) or any(way.contacts_at(end, through)) for way in ways.values()):
            return None
        tx = Tx('')

        def gap(at):
            tx.writes = {name: way.incoming_level(name, at) for name, way in ways.items()}
            read = lambda name: run.value(name, at, tx)  # noqa: E731
            return lazily(left, read, self.plan.units, at) - lazily(right, read, self.plan.units, at)

        first, last = gap(end), gap(through)
        if first != 0 and last != 0 and (first > 0) == (last > 0):
            return None
        return first_change(gap, end, through, held=None, accepted=(first, last))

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
        comparisons = self.plan.units.comparisons
        nearest = False
        if len(moving) == 1:
            (name,) = moving

            def residual(level):
                tx.writes[name] = level
                return side(left) - side(right)

            def reached():
                return self.run.ways.instance_of(name).incoming_level(name, located)

            if self._is_affine(left, moving) and self._is_affine(right, moving):
                slope = self._weights(left, moving, t).get(name, 0.0) - self._weights(right, moving, t).get(
                    name, 0.0
                )
                if not slope:
                    return True
                value = tx.writes[name] - (a - b) / slope
            else:
                # Invert on the branch containing the physical root, even if the canonical
                # clock lies on its other side. Only the one underlying inventory varies.
                value = inverse_level(reached(), self.run.bounds[name], residual)
            if levels is None:
                actual = self.run.ways.instance_of(name).incoming_level(name, t)
                return abs(value - actual) <= self.run.comparison_band(name, value, actual)
            tx.writes[name] = value
            a, b = side(left), side(right)
            if against('ne', *comparisons.gap_band(left, right, a, b)):
                # No level of the store holds a band below the roundoff of the values that it compares:
                # the level next to the root, on the side that the run reached, is the nearest
                # (docs/language/numerics.md, "Where a change is placed").
                found = next_to_root(value, residual, reached())
                if found is not None:
                    value, nearest = found, True
                tx.writes[name] = value
                a, b = side(left), side(right)
            levels.add(name, value)
        gap, band = comparisons.gap_band(left, right, a, b)
        if levels is None:
            return not against('ne', gap, band)
        if against('ne', gap, band) and not nearest:
            raise SimulationError(
                f'the crossing of {nodes.notation(left)} and {nodes.notation(right)} at {digits(t)} h '
                f'cannot be certified: residual {digits(gap)} exceeds the comparison band {digits(band)}',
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
            breaks = sorted({at for way in ways if way is not None for at in way.breaks(now, until)})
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
                exact = Line.through(now, start, until, end).root()
            return switch_time(pair, reader, now, until, units, outgoing, accepted=(start, end), exact=exact)
        start = self.side(left, now) - self.side(right, now)
        op = {-1: 'ge', 0: 'eq', 1: 'le'}[outgoing]
        return self._contact(left, op, right, moving, now, until, start, outgoing=outgoing)

    def _contact(
        self, left, op, right, moving, now, until, start, outgoing=None, physical=False, *, zero_band=False
    ):
        """The first time in (now, until] at which a comparison of values on curves can change its
        answer, read within its band, or None: step by step, each piece of a step skipped, decided by
        its ends, or halved (see the module). `start` is its difference now. The search reads a side
        one time at a time, and asks a way one time (`_Asked`)."""
        asked = _Asked(self.side)
        value = asked.value
        # Search the modeled interval first. Only a contact still missing there
        # needs the incoming continuation through the horizon's coincidence band.
        horizon = self.plan.horizon
        if now < horizon < until:
            at = self._search(
                left, op, right, moving, now, horizon, start, outgoing, physical, zero_band, asked
            )
            if at is not None:
                return at
            start = value(left, horizon) - value(right, horizon)
            now = horizon
        return self._search(left, op, right, moving, now, until, start, outgoing, physical, zero_band, asked)

    def _search(self, left, op, right, moving, now, until, start, outgoing, physical, zero_band, asked):
        """The search of `_contact` in one span of the window, with what the search has asked."""
        comparisons, value = self.plan.units.comparisons, asked.value
        spelled = f'{nodes.notation(left)} {_SPELLING[op]} {nodes.notation(right)}'
        read = {now: start}
        widths = {}

        def width(t):
            if outgoing or physical or zero_band:
                return 0.0
            if t not in widths:
                widths[t] = float(comparisons.gap_band(left, right, value(left, t), value(right, t))[1])
            return widths[t]

        def difference(t):
            # The difference as the run reads it at time t, on the dense output of its sets.
            found = read.get(t)
            if found is None:
                found = read[t] = float(value(left, t)) - float(value(right, t))
            return found

        def reader(t):
            return lambda node: value(node, t)

        # Whether a gap at a time is inside the band of the two sides there (`Triggers.within`).
        within = contact_band((left, right), reader, self.plan.units)

        before = {edge: False if outgoing else _side(edge, start, width(now)) for edge in _EDGES[op]}
        edges = tuple(_edge(edge, side, width) for edge, side in before.items())
        motion, breaks = self._forms(left, right, moving, now, until, spelled, asked)

        def root(edge, s, e, speed=None):
            # The root of the difference itself where the comparison is physical or holds an open
            # side; the exit of the band where it holds an equality (`locate.first_change`).
            if physical:
                return first_change(difference, s, e, held=None, within=within)
            if outgoing == 0:
                return switch_time((left, right), reader, s, e, self.plan.units, 0)
            return first_change(difference, s, e, held=None, side=outgoing, speed=speed, within=within)

        found = first_change(
            difference,
            now,
            until,
            motion,
            held=None,
            edges=edges,
            place=CROSSING if outgoing is None and not physical else root,
            breaks=breaks,
            crossing=self.plan.numerics.crossing,
            name=spelled,
            settles=physical,
        )
        # A change just after now is read at the first instant that the engine tells apart from now:
        # what is due before it is due at now (`moment.Clock`).
        if outgoing is not None or physical:
            return found if found is not None and found > now else None
        return None if found is None else min(max(found, self.run.clock.apart(now)), until)

    def _forms(self, left, right, moving, now, until, spelled, asked):
        """How the difference of a comparison's sides moves through the window (see the module): a
        function (s, e) -> its `Motion` over a piece inside one form of each read, and the times
        inside the window at which a form changes; (None, ()) for one store that only rises or only
        falls, of a way that gives no form. What the engine cannot bound stops the run by name. Each
        way is asked one time in a search for the motion of its part (`asked`, `_Asked`)."""
        plan, ways = self.plan, self.run.ways
        still = self._still(moving)  # which parts hold, for the forms of the sides (`_form`)
        if not (self._is_affine(left, moving) and self._is_affine(right, moving)):
            raise SimulationError(
                f'the first contact of {spelled} cannot be certified: a side is no sum of what moves '
                'between moments with weights that hold between them (it multiplies, divides by or '
                'branches on such a value), so the engine has no bound on how far it moves in a step; '
                'compare such a sum, or use an inspection schedule',
                kind='contact_uncertified',
            )
        weights = self._weights(left, moving, now, still, asked.value)
        for name, weight in self._weights(right, moving, now, still, asked.value).items():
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
                elif instance.moves:
                    curved.setdefault(instance, {})[name] = weight
                else:
                    formless.append(name)
                continue
            value = plan.values.get(name)
            instance = self._giver(name)
            held = instance is None or not instance.moves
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
        moved = [asked.motion(instance, part) for instance, part in curved.items()]

        def motion(s, e):
            found = Motion()
            for weight, level, rate, since in lines:
                found += dense.line(weight * (level + rate * (s - since)), weight * rate, e - s)
            for piece in moved:
                found += piece(s, e)
            return found

        return motion, breaks

    def _weights(self, node, moving, t, still=None, value=None):
        """The weight of each moving name in an affine node (`_affine`): its linear form (`_form`)
        through the formulas that are not frozen and the sums of their kept entries, with what holds
        between moments read at time t: {name: weight}. Found once between two moments for a node, its
        moving names and a time (`_kept`): what holds changes only at a moment. Each caller gets its
        own table. `value` reads a part at a time for a search (`_Asked`)."""
        read = self.side if value is None else value

        def find():
            run, plan = self.run, self.plan
            form = _form(
                node,
                moving,
                plan,
                lambda reduction: reduction.asked(reduction.present(run), plan),
                followed=lambda name: name not in run.frozen,
                number=lambda part: float(read(part, t)),
                still=still,
            )
            return {name: weight for name, (weight, _) in form.items()}

        return dict(self._kept(('weights', node, frozenset(moving), t), find))

    def _is_affine(self, node, moving):
        """Whether a node is affine in the moving names `moving` (`_affine`). Found one time, until
        what it read changes (`kept`): it read what the table of the parts that hold read
        (`_still`), and the members that it consulted itself."""

        def find(facts):
            still = self._still(moving)
            found = _affine(node, moving, self.plan, still)
            facts |= still.sources
            return found

        return self.kept.get(('affine', node, frozenset(moving)), find, chain(moving, _names_of((node,))))

    def _still(self, moving):
        """Which parts and names hold for the moving names `moving` (`_form`): one table, until the
        members of a dynamic collection that a finding in it consulted change, or a value gets a
        definition (`kept`). The checked run finds each kept entry again, once from a moment to the
        next, and compares."""
        key = frozenset(moving)
        found, kept = self.kept.table(key, _Still, key)
        if kept and failures.FAST_PATHS_CHECKED:
            self._kept(('still', key), lambda: self._same_still(found, key))
        return found

    def _same_still(self, still, moving):
        """The checked run: each entry of a kept table (`_still`) is what the plan gives now."""
        watched, again = moving | {'t'}, {}
        for part, known in list(still.items()):
            node = nodes.ref(part) if isinstance(part, str) else part
            if self.plan.reads_none_of(node, watched, again) != known:
                raise InternalFault(f'{part}: a kept answer about what holds differs from the answer now')
        return True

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
                return None if slope == 0 else float(Line(begin, start, slope).root())
            except failures.UNREAD:
                return None  # sides that exact arithmetic does not read: the line's root
        for side, other in ((left, right), (right, left)):
            if not isinstance(side, nodes.Ref) or moving != {side.name}:
                continue
            line = ways.linear(side.name) if side.name in ways.set_of else None
            if line is not None and line[1] != 0:
                value, slope, since = line
                return Line(since, value, slope).root(float(self.side(other, now)))
        return None

    def _moving_lookups(self, *parts):
        """The keyed reads that the nodes read, through formulas, that move between moments. Found
        one time, until what it read changes (`kept`): a caller does not change the list."""
        return self.kept.get(
            ('lookups', parts), lambda facts: self._lookups_of(parts, facts), _names_of(parts)
        )

    def _lookups_of(self, parts, facts):
        plan = self.plan
        held = _Held(self.run.ways.set_of, facts)  # each name that a keyed read asks for is a fact
        found = set()
        for part in parts:
            leaves = (
                plan.reads_now(plan.field_inputs(plan.expansion(part))).leaves | plan.expansion(part).stepped
            )
            found |= {leaf for leaf in leaves if plan.lookup_moves(leaf, held)}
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
            if name in ways.result_of or (instance is not None and instance.moves):
                return False
        return True


_SPELLING = {'le': '<=', 'ge': '>=', 'lt': '<', 'gt': '>', 'eq': '==', 'ne': '!='}


def _side(edge, difference, band):
    """The side of an edge of the band on which a difference lies: whether `difference >= -band` for
    the low edge, and whether `difference <= band` for the high one (`_COMPARE`)."""
    return difference >= -band if edge == 'low' else difference <= band


def _edge(edge, before, width):
    """The edge of the band at which the answer of a comparison changes (`locate.Edge`), from the side
    `before` on which its difference lies now (`_side`): the low edge at -band, the high one at band."""
    if edge == 'low':
        level = lambda t: -width(t)  # noqa: E731
        return Edge(level, -1, EXIT) if before else Edge(level, 1, ARRIVAL)
    return Edge(width, 1, EXIT) if before else Edge(width, -1, ARRIVAL)


def _names_of(parts):
    """The names that the nodes `parts` name, read where a kept finding about them is made
    (`kept.Kept.get`): the finish of an occurrence that owns one drops the finding."""
    return (name for part in parts for name in nodes.names(part))


def _affine(node, moving, plan, still=None):
    """Whether a node is affine in the moving names that it reads: whether it has a linear form
    (`_form`) through its formulas and through every entry of a sum of resolved entries (not only
    those that its where keeps now), or what each member of a read of members that change in a run
    projects now, where no where keeps them."""

    def members(reduction):
        if reduction.dynamic and reduction.keep is None:
            return [plan.project(point, reduction.steps) for point in plan.members(reduction.source)]
        return reduction.names

    try:
        _form(node, moving, plan, members, still=still)
    except forms.Nonlinear:
        return False
    return True


def _form(node, moving, plan, members, followed=None, number=None, still=None):
    """The linear form of a side of a comparison in the names that move between moments and the time
    (`core/linear.py`): {name: (weight, weight)}, or `forms.Nonlinear`. What the engine settles on
    top: a part that reads nothing that moves, through formulas, the fields of rates and what the
    members of its dynamic reads project now (`Plan.reads_none_of`, as `Triggers.moving_reads` reads
    them), counts nothing; a moving name or the time counts itself; a formula or a rate counts what
    its definition counts, folded in its place (where `followed(name)`); a sum of members counts what
    the members that `members(reduction)` names count (None for none that it can name), and a count, a
    least or a greatest value of what moves is none. `number(part)` reads a factor or a divisor that
    holds; without it each is a number that is not zero, which is what `_affine` asks. A test is never
    fixed here: a branch on what moves is none. `still` keeps which parts and names hold, for this
    call or for the calls of one moment with these moving names (what a part reads changes only at a
    moment)."""
    watched = moving | {'t'}
    still = _Still() if still is None else still

    def held(part):
        known = still.get(part)
        if known is None:
            with plan.consulting(still.sources):
                known = plan.reads_none_of(part, watched, still)
        return known

    def known(part):
        if isinstance(part, nodes.Const) or held(part):
            return {}
        if not isinstance(part, nodes.Ref):
            return PARTS
        name = part.name
        if name in watched:
            return {name: (1.0, 1.0)}
        reduction = plan.collections.get(name)
        if reduction is not None:
            summed = members(reduction) if reduction.op == 'sum' else None
            if summed is None:
                raise forms.Nonlinear(name)
            return _summed(summed)
        value = plan.values.get(name)
        if value is None or value.node is None or value.kind not in (FORMULA, RATE):
            return {}
        if followed is not None and not followed(name):
            return {}
        return _defined(value.node)

    def constant(part):
        if not held(part):
            return None
        return 1.0 if number is None else number(part)

    return forms.form(node, known, constant, _untested)


def _defined(node):
    """The form of a definition, folded in the place of the name that it defines (`_form`)."""
    return (yield node)


def _summed(names):
    """The form of a sum of the values of `names` (`_form`)."""
    found = {}
    for name in names:
        found = forms.added(found, (yield nodes.ref(name)))
    return found


def _untested(node):
    return None


def _known(value):
    """A value that a condition can read: an `Unavailable` one raises its reason (D7)."""
    if isinstance(value, Unavailable):
        raise ExpressionError(value.reason)
    return value
