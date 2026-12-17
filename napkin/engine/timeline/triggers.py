"""Triggers, resets and gates: the conditions that a run reads at each round, and the moments between
which their answers can change.

**A trigger** belongs to its event on one receiver (`plan.Trigger`) and exists for the whole run,
before the event ever starts. The conditions of each round (`conditions`) read every trigger, reset
and gate on the settled state:

- a trigger that is not armed rearms: with no reset, when its condition is false (a moment comes
  where its answer changes back, below); with `reset when C`, when C holds; with `reset after D`,
  once the time that its firing captured has come;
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
fails the run by name where it is read, then read as its chain `lo <= x <= hi`. Between moments, the
prediction also reads its ends as a comparison `lo <= hi` with their band: its answer changes where the
interval is reversed (docs/language/numerics.md, "Intervals and bounds"), which is a moment, and the read
of the condition there stops the run, at the first time at which the condition has no value
(docs/engine/README.md, "When a run stops"). `and` and `or`
read their terms left to right up to the one that decides, a conditional its selected side, and a
side its names as its evaluation asks for them (`reads.py`): a read with no value on a side that is
not taken (`since(e)` before the first start) fails nothing, and a comparison on such a side has no
contact to predict until it can be read.

**When an answer can change.** What holds between moments changes at the commits and settlings of
the moments, and every condition is read in every round. In a round after the first, a read whose
reads did not change since it was made at this moment gives what it gave (`_read_once`): no value
that it read was stamped since (`Run.stamps`), the ways give what they gave where it read them
(`Ways.version`), no formula was frozen, and no change of the plan of the run since reaches what it
read of the plan (`kept.reached`): the members of each collection that it consulted, and each table
of the plan, which it reads whole (`_ROUND`). A finish of an occurrence and a change of the members
of another collection reach none (a finish changes no table, and the values that it writes have
stamps). A read that draws is made again. A read keeps what it read as it read it, the names and the
count of the stamps then (`Run.stamped`), and makes no key: a later round that reads the same
condition finds from these whether the read holds (`_holds_yet`). So a read pays for its key only
where a later round asks for it. What a read
finds of the near-ties of a firing (`run.consumed`) changes where the run arrives at a moment only,
before its rounds. The state machine of the triggers runs in every round, on these
answers. Between moments, each watched condition
(the condition of every trigger, the reset of a disarmed trigger, the gate of a waiting occurrence,
each assertion over state) gives the first time after now at which one of its comparisons on moving
values can change its answer (`predict`). Where a comparison is affine in what it reads and each
read is a line (the time; a store on its line; a rate of the family or of the lines, which holds
between their events), the prediction finds the root of its line: of a comparison whose only moving
read is the time (`t`, `since(e)`, the time less the newest start, or `elapsed(x)`), its root in
exact arithmetic, as the clock builds a time (`moment.Clock`); of one store on its line, its start
plus its distance over its rate (their closed forms). So the root of a condition on sets whose rates
hold between moments is exact. Its answer changes where its difference enters its band before that
root, for the time as for a store (below, "Where the answer of a comparison changes"): `t >= 24 h`
at 24 h less 2.4e-8 h.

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
a greatest value of what moves is not. A keyed read in a formula that is no rate whose key or the key
of a member moves changes by steps, where its key enters or leaves the band of the key of a member
(`_keyed`): each key is a comparison of the prediction, `>=` with its band, as is each switch of its
where, `==` (`_key_atoms`), and the prediction reads the entry that the read selects now (`_held`,
`Run.holding`), which holds up to where such a comparison changes its answer, a moment. Past the band
of its first key the read has no value, and the condition fails there.

That time is a moment, and so is an event of a way that changes what a watched condition reads (a
rate that jumps). The prediction holds within the window of the ways that it reads (the ends of their
steps) and is made again after it. A strict comparison whose difference moves has no first instant:
the run stops with a diagnostic when such a condition is watched, never polling.

**Where the answer of a comparison changes** (docs/language/numerics.md, "The band rule"). The
answer of a comparison changes where its difference enters or leaves its band at an edge of the
comparison (`_EDGES`): `x >= 5 L` holds from 5 L less the band. A line and a curve have one rule for
its contact, with one home (`_entry`): the prediction finds the root of the difference (the root of
its line, the crossing of its curve), and where the difference enters its band at such an edge before
the window of that root (`Clock.begins`), with the search of a curve (`_contact`). That entry is the
contact, placed to the crossing tolerance, and the stock stays at the level of its method. Else the
root is the contact, and the engine puts the stock on the threshold there (`_observed`, `anchor`): an
entry in the window of the root is in the crossing tolerance of it, and a difference that crosses
its threshold toward an edge at which its answer does not change (`x >= 5 L` from above) changes
where it leaves its band past the root (below). So a comparison whose band lasts longer than the
crossing tolerance fires where it enters its band, and one that crosses its band faster fires at its
root. A line outside its band at both ends of the search, on one side, is outside between, so the
search does not run for it.

A trigger with no reset rearms where the rounds of a moment read its condition false. A moment comes
where its answer changes back (an exit from its band, `_leaves`, or a write at a moment), so it
rearms there and nowhere else, and no fire comes between two fires but where its answer changed.

**A comparison that a moment read within its band.** A search places a crossing where the difference
is within the band of its operands (`locate.first_change`), which can be a rounding before the root
of the difference as the run reads it, and a stage near a crossing reads the difference within its
band too. The rounds of the moment read the condition within its band and act on its answer, and
that answer changes only where the difference leaves its band at an edge of its comparison
(`_EDGES`). So a comparison that the rounds of a moment read within its band gives no new contact
until its difference leaves its band (`_banded`; docs/language/numerics.md, "Contacts and
placement"), a line and a curve alike: the prediction finds first where the difference leaves its
band (`_leaves`). Where its answer changes there, that exit is its contact (`band`); else its next
contact is searched from there, as from a time outside its band. The predictions made after an event
before the next moment keep the rule while the difference has not left its band (`bands_read`). A band
entry and a change of an assertion are read at the first time that the run tells apart from now, or
at the end of their window where an event of a way that they read comes before it (`_search`).

**What a prediction keeps.** Which reads of a condition move, which keyed reads move, whether a side
is affine in what moves and which parts hold are answers about the structure of the run: they read
the plan of the run and the names that the sets hold, and no value. Each is found one time and kept
with the facts that it read (`kept`, `kept.Kept`): the source of each dynamic collection whose
members it consulted, each name that it asked the registry of the sets for, and each occurrence
that owns a name of its parts (`kept.owners`). A kept answer is dropped when a fact that it read
changes or its occurrence finishes (`kept.reached`), and every answer when a value gets a
definition, a setting opens or an endpoint is declared late (`kept.READ`). So a start of an
occurrence finds again the answers that consulted the occurrences of its event, and no other; a
finish drops the answers about the occurrence. A prediction that holds asks for no answer. What
reads values (the weights of an affine side) is found once from the predictions at the end of a
moment to the next moment (`analysis`). The checked run (`failures.FAST_PATHS_CHECKED`) finds each
kept answer again and compares.

**The predictions that the run keeps.** A prediction is a function of its condition, of what it read
and of the time from which it searched (its origin). The run keeps each one (`forecasts`) with what
it read: the stamp of each name (`Run.stamps`); the course of each set of the ways that it read
(`Way.course_of`, `Ways.noted`), which grows where what the set gives for a time at or after the time
of its instance can change, or its next event (a step made, committed or cut, a decision, a line
started again, a set that leaves); one instance can hold the lines of several sets (the family, the
lines), and a change of one of them leaves the course of the others as it is; what it read of the
plan of the run (`_consulted`): each name that its condition reads, through its formulas, the
members of its dynamic reads and the fields of the rates, each name that these are under, each
occurrence that owns one of them, and the source of each dynamic collection whose members it
consulted; and how far the plan of the run had changed (`RunPlan.structure`) and the names that the
sets held (`Ways.registered`) where it was made or last held. The window of its search ends where
what it reads can change whatever the moments before do: at the next event of each set that it reads
(`Way.peek_of`, not at an event of another set of its instance), at the band of the next key time of
a keyed read by the time, or of the next entry of the time into the band of a key time that a
watched condition reads through formulas that are no rates (`banded`, `Run.key_times`: there that
condition reads the keyed read change), or at the band of the horizon (`_kept_window`), not at the
next moment. At
the end of each moment (`predict_all`) the prediction of each watched condition is kept where all of
these hold, and else it is made again:

- it is of the same condition, it changed nothing while it was made (not `volatile`: it drew, or a
  stamp, an entry of the trace or a course changed, or its search failed and was made again in the
  window to the next moment that the run knows, `_predicted`), and it holds its keys and its bound
  (`keeps`, "The work of a prediction that the run cannot keep", below);
- no stamp or course that it read changed, and no change of the plan and no name that joined or
  left a set since reaches what it read (`kept.reached`, `kept.Since`). So a change of the members
  of a collection that it does not read, a definition of a value that it does not read, and a
  finish of an occurrence that owns no name that it reads (where the formulas of the occurrence
  freeze) keep it. What a setting that opens, an endpoint declared late, an allocation or a store
  that starts to move changes of the ways, the course of each set that it read and the names of
  the sets say;
- nothing that it found came (`_unreached`), in the band of now: no window of its comparisons ended,
  and no root, change or entry into a band came; the difference of each line is on the side of its
  band where it was; and each comparison of an assertion reads the sides of its band that it read
  (`_assertion_choice`, one choice for each comparison).

What a prediction gives up to the next moment (`_gated`: the root that the complete condition reads,
and a crossing that goes on past the end of a window, `_continued_root`) is found at each end of a
moment from the prediction, kept or made, and not again before the next one. After an event that
settles in its instance, the conditions that read what it changed are predicted again (`predict`).
Where a search places a crossing depends on its origin and its window. So where a search from now can
place a change of a prediction, kept or made, up to the band of the next moment that the run knows
(`_due`, below), the prediction is made again from now in the window to that moment, and that one
gives the run its contacts and what it reads to the next moment (`_of_the_moment`): each contact that
the run acts on is placed as a run that makes each prediction at each moment places it, bit for bit.
The run keeps the other.

**Two searches of one change** (`_Atom.early`, `_Atom.width`, `locate.spread`). A search places a
change where its read of the difference passes an edge. Where the difference is read within the
rounding of its values, the read does not tell its sign: a search from another origin, or with
another window, samples other times there, and can place the change before the time that this one
found, by up to the rounding of the read over the slope of the difference. That width does not depend
on the crossing tolerance: two sides of about 3.3 L that round to 4.4e-16 L, whose difference moves at
2e-9 L/h, hide its sign over 22 crossing tolerances. So each prediction that the run keeps, or reads
in `_due`, holds a bound on where a search of the same reads from a later origin, in a window that ends
no later, can place a change:

- of a curve, an assertion, and the entry of a comparison into its band and its exit from it that a
  search places, the walk tells it with the change that it places (`locate.first_change`, `early`,
  "Two searches of one change"): a piece that it skips or that its ends decide out of the reach of
  the rounding bounds nothing, and a change that it places on a piece on which the difference moves
  toward its edge at least at a slope comes after the placement less its tolerance and twice the
  rounding of the read over that slope. A physical root can also be where the read is within the
  band of the operands (`locate._root`), which the bound takes, on the piece and on each piece before
  it (`_search`, `widen`); and a store that empties at the end of a piece of a search, where its read
  is within its roundoff (`settles`), has the bound of that roundoff over the slope. Where the slope
  is not above zero, the start of the piece bounds it;
- the search of an entry ends where the window of the root begins (`_entry`). A search from a later
  origin can find the root later, and search on past there: so the bound of an entry is no later
  than that start;
- of a line whose root is exact, the root. Its entry into its band, where its difference is outside
  its band (`_line_entry`), is at or after the first time at which the run reads its difference
  within its band. A read misses the line in exact arithmetic by a rounding (`_line_read`), so the
  run can read it within its band only from where the line meets its band less that rounding over
  the rate at which it comes to its band (`_entry_bound`). Where the line is outside its band at the
  end of the search too, no search runs, and that bound holds as well;
- of a line whose root is the secant of two reads (`Line.through`), the root of the line in exact
  arithmetic is within the rounding of the reads over the slope of the line (`_line_read`) of that
  secant, more where the root is outside the window of the reads, and a search from now finds its
  secant within that of the same root (`_root_range`). Where it is outside its band at each end of
  the search of its entry, by more than twice the rounding of the read of the difference and of the
  band, the line is outside at each time between, and no search from a later origin places an entry
  there (`_apart_from_band`); else nothing bounds the entry.

`_due` takes those bounds, and not what the prediction placed: a prediction whose contact comes after
the band of the next moment, but a search from now can place before it, is due.

**A prediction that need not be searched from now** (`_bounded`, `_exactly`, `_later`). The next
moment that the run knows can be far: with no clock, it is the horizon. Then each prediction whose
contact is still to come is due at each moment, and n conditions whose contacts come one after the
other make a number of searches that grows as n squared. But only a contact that can be the next
moment needs the search from now. Take a prediction whose comparisons are lines and curves, none that
the rounds of a moment read within its band (`within`), each with the window of the search from now
(`_bounded`):

- the search from now reads the same comparisons: what the prediction read holds (`_unchanged`,
  `_unreached`), or the prediction is made now. It finds each comparison a line or a curve, out of its
  band, of the same reads;
- the window of each comparison up to the next moment that the run knows has the same end: the run
  compares the end of the window of the prediction (`_kept_window`), up to that moment, with the end
  of the window of the search from now (`_window`). A kept window ends at the next event of the set
  (`Way.peek_of`), and the search from now at the next event of its instance (`Way.peek`). Where an
  event of another set of the instance comes first, the two ends differ, and the prediction is due as
  any other;
- so where the bound of each change is after the band of a time, neither the prediction nor the search
  from now gives a time up to that band (`_gated` reads a root up to the band past the end of a
  window), and both give the same window.

So the search from now of such a prediction is needed only where a search from now can place one of
its changes up to the band of the earliest contact that the run holds after the searches from now.
Only those are searched from now, in the window to the next moment that the run knows (`_later`); a
search from now can give a later contact than the prediction, so the run finds that earliest contact
again after them, until no other one is due. Each other gives the run what it found: a time after that
band, or none, as the search from now does. Each contact that a moment acts on is so the contact that
the search from the moment before it places, in that window. The earliest contact holds to the next
moment: an event before it after which the run predicts again (`predict`) is of a set that no
prediction with that contact reads, as its window ends at the next event of each set that it reads.
Where each comparison is a line with an exact root (`_exactly`, `_exact_root`), the prediction gives
the run what its search from now gives, bit for bit, at each time before its contact: the root of the
time is -b/a of the difference a t + b in exact arithmetic, which does not read now, and the root of a
store on its line is a function of the line, which the course of its set holds, and of what holds.
The entry of each line into its band before its root, where its answer changes there (change 46), is
the first float time that the run reads within the band from the entry in exact arithmetic, where the
distance of the difference to zero meets the band of its two sides, which are lines (`_line_entry`;
the sides are what the root read, `_exact_root`, `_ratios`): a function of the lines, of what holds,
and of reads at times from there up to the end of the window, which is the same. Exact ratios of
integers give the float of that entry, as fractions do (`_band_entry`). A search (`_contact`) places
an entry only to the crossing tolerance, at a time that depends on its origin, so it is not used for
such a line. So `_gated` reads each line the same (`_observed`, a read on the same
course at the same root; `_continued_root`, read now in both).

The checked run (`failures.FAST_PATHS_CHECKED`) makes the search from now of each prediction that the
run does not make (`_of_the_moment`, `_later`) and compares what it gives up to the band of the next
moment or of the earliest contact (`_until`), and all that a prediction of exact roots gives, bit for
bit: a difference is a fault of the engine.

**The work of a prediction that the run cannot keep** (`_Forecast.keeps`, `_settled`). The keys of a
prediction (the stamps of what it read, what it read of the plan, `_consulted`) and its bound are
read only where the run keeps it, and its bound also where the run asks, at the moment of its making,
whether a search from now is due (`_due`). A prediction whose window of each comparison is the window
of the search from now is that search (`_searched`): the run gives what it found and asks nothing of
its bound then. A prediction that the next moment reaches (what it found, or the end of a window, in
the band of that moment, `_comes`) is not kept: it is made again there. So a search does its steps of
the bound later, in their order (`locate.first_change`, `later`; `_Bound`), and the run does them,
and makes the keys, only where it needs them: at once for a prediction whose window ends past the
window of the search from now (`_predicted`, `_bound_now`); at the end of the predictions for one
that reads the ways, where the earliest contact, the next event of the ways and the next moment that
the run knows come before what it found (`_settled`); and for one that reads nothing of the ways,
which no event of the ways changes, at the start of the next moment, before the moment changes
anything, where that moment does not reach what it found (`begin`). Each step reads what the search
read, at the times that the search gave it, so the bound is the one that the search would give. A
prediction that something it read changed since it was made gets no keys (`_complete`,
`_as_made`), and the run makes it again, as it would do with the keys. A search in the window to the
next moment that the run knows (`clipped`: the search of the moment, `_of_the_moment`, and a search
that failed, `_predicted`) is never kept, and does no step of the bound and makes no keys. A
checkpoint holds only the predictions that hold their keys: a restored run makes each other again at
its next moment, as the run that did not stop does.

A prediction of a condition that is not watched at the end of a moment goes. A checkpoint holds each
kept prediction whole (`saved`, `load`), and a restore makes no prediction: so a run that resumes,
in its process or in another, keeps what the run that did not stop keeps. The checked run makes
each kept prediction again and compares, to within `KEPT_CONTACT`, and finds each change that the
prediction made again places at or after the bound of the kept one (`_same_forecast`): a difference
is a fault of the engine.

**Near-ties** (change 10). A tiny difference can flip a discrete outcome; the engine does not
compute it more precisely, it marks it. A condition whose answer was decided by a numeric comparison
with sides that differ by no more than their comparison band, now and at the first time that the run
tells apart from now (`_apart`, `Clock.apart`), was decided within tolerance of its threshold: its
trace entry has the
detail `near`, one (origin, comparison, difference, tolerance) for each such comparison that decides
its answer (`moment.near_ties`), the difference and the tolerance in canonical units. A firing
also records `band_entry` for a deciding comparison whose answer would change with zero band.
It keeps that row in `near` even when the sides move apart immediately after the firing. Sides that move
through the boundary, as at a crossing, differ by more at that time: the answer then follows from when
they cross, and is no near-tie. A firing where a slow comparison enters its band is a near-tie: its
sides are still within their band at that time. So are marked:

- a firing, in its entry `fire`;
- an armed trigger whose condition is false, in an entry `miss` ("came within tolerance of its
  threshold and did not fire"). A trigger is read in every round, so a near-tie that holds from
  moment to moment would repeat: a `miss` is written when its near-ties differ from those of the
  trigger's last `miss` since it last fired. That memory is what the trace says (`_missed`), so a
  run restored from a checkpoint has it too. A comparison whose sides differ by more than the widest
  tolerance of the run has no near-tie, so a condition far from its threshold costs no more;
- a gate's release, in an entry `release` of the occurrence at the gate.

A stage's guard, an `if` and the guard of a case are marked the same way in the entry of their commit,
and a false guard in an entry `skip` of the stage that ran nothing (`moment.py`), with no read after
now: a stage reads its test once. A gate that stays shut is read again in every round, and is not
marked.
"""

from __future__ import annotations

import heapq
import math
from bisect import bisect_right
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
from ..locate import (
    ARRIVAL,
    CROSSING,
    EXIT,
    OUTSIDE,
    STRETCH,
    Edge,
    Line,
    first_change,
    inverse_level,
    next_to_root,
    spread,
)
from ..numerics import DIFFERENCE_ROUNDOFF, KEPT_CONTACT, LINE_ROOT_ROUNDOFF, ROOT_TOLERANCE
from .collections import none_selected, resolved, selected
from .held import on_line
from .kept import Kept, Since, consulted, holds, owners
from .moment import Tx, in_unit, near_ties
from .plan import DEFINED, FORMULA, LATE, MOVES, OPENED, RANKED, RATE, SCALED, boolean_formula
from .reads import DRAWN, THE_WAYS, decided, lazily
from .region import key_surfaces

# The comparisons of `napkin/core/expr`, as functions of the difference of their sides and of the
# tolerance of what they read.
_CLOSED = {'le', 'ge', 'eq'}
# The edges of the band at which the answer of each comparison can change: `low` where the difference
# crosses -band (the answer of `d >= -band`), `high` where it crosses band (of `d <= band`).
_EDGE_NAMES = ('low', 'high')
_EDGES = {
    'ge': ('low',),
    'lt': ('low',),
    'le': ('high',),
    'gt': ('high',),
    'eq': ('low', 'high'),
    'ne': ('low', 'high'),
}
_UNKNOWN = object()
# The tables of the plan that a read of a round reads whole (`kept.reached`): it says which members of
# the dynamic collections it consulted (`_Read.sources`), and no other part of the plan.
_ROUND = frozenset((kind,) for kind in (DEFINED, OPENED, LATE, RANKED, MOVES, SCALED))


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


class _Bound(dict):
    """The bound of the changes of one comparison that a search finds (`Triggers._contact`, `early`):
    edge -> the earliest time, as `locate.first_change` lowers it, with the list of the steps that
    lower it (`steps`, `locate.first_change`, `later`), which a prediction does only where the run
    needs its bound (`Triggers._bound_now`). Of a line, `read` and `width`: the most by which a read
    of its difference misses its line, and the width of its root (`Triggers._line_read`), which a
    step of the list gives."""

    __slots__ = ('read', 'steps', 'width')

    def __init__(self, steps):
        super().__init__()
        self.steps, self.read, self.width = steps, math.inf, 0.0


class _Pending:
    """What a prediction made now (`Triggers._next`) needs to hold its bound and its keys (`_Forecast`,
    `keeps`), until the run knows whether it can keep it (`Triggers._settled`, `Triggers.begin`): the
    steps of its bound, in their order
    (`_Bound`; None once they are done), a function that gives its comparisons with their bound once
    they are done, what it read (the names and the sets with their course, `Ways.noted`), and the
    count of the stamps where it was made (`Run.stamped`): a name that it read and that was stamped
    since has a later stamp (`Triggers._as_made`), and the entries that it held of the keyed reads whose
    key moves (`Run.holding`), which its steps hold too."""

    __slots__ = ('finish', 'held', 'names', 'noted', 'stamped', 'steps')

    def __init__(self, steps, finish, names, noted, stamped, held):
        self.steps, self.finish, self.names, self.noted, self.stamped = steps, finish, names, noted, stamped
        self.held = held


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
    and how often it fired."""

    plan: object
    armed: bool = True
    rearm_at: float | None = None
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
    tolerance, with what it read as it read it: the names (`Run.reading`) and the count of the stamps
    then (`Run.stamped`: a name stamped since has a later stamp), the length of the structure of the
    plan of the run and the sources of the collections that it consulted (`RunPlan.consulting`), the
    version of the ways where it read them (else None) and the count of the frozen formulas. It holds
    no key: a later round that reads the same condition finds from these whether the read holds
    (`Triggers._holds_yet`), so a read pays for its key only where a later round asks for it."""

    node: object
    answer: object
    close: tuple
    names: set
    stamped: int
    position: int
    sources: set
    ways: int
    frozen: int


# The kinds of a comparison that a prediction keeps (`_Atom`): its window ended at its origin, its sides
# are no numbers, its difference is a line that does not move, a line, a curve, a comparison of an
# assertion.
_ENDED, _UNREAD, _FLAT, _LINE, _CURVE, _ASSERTED = 'ended', 'unread', 'flat', 'line', 'curve', 'assertion'


class _Atom(NamedTuple):
    """What a prediction found of one comparison of its condition that reads what moves (`_found`): the
    comparison (`left op right`, `positive` where no `not` turns it over), its moving reads, its kind
    (`_ENDED` ... `_ASSERTED`) and the end of the window of its search (`_kept_window`); then, in that
    window from the origin of the prediction:

    - `root`: of a line, the root of its line (also one in the past); of a curve, its first physical
      crossing; of an assertion, the first change of its answer; None for none;
    - `fixed`: the root that the complete condition reads (`_observed`), where it is one;
    - `band`: of a line or a curve, its first entry into its band at an edge at which its answer
      changes, before the window of `root` (`_entry`); of a comparison that the rounds of a moment read
      within its band, where its difference leaves its band at an edge at which its answer changes;
    - `within`: whether the rounds of a moment read the comparison within its band and its difference
      had not left its band at the origin (`_banded`): `root` and `band` are then searched from where
      it leaves its band (`_leaves`), and `root` is none before it;
    - `choice`: of an assertion, the edge of its band that the search follows (`_assertion_choice`);
    - `exit`: where `within`, the time at which its difference leaves its band, or None where it does
      not in the window; the prediction holds until then (`_unreached`);
    - `exact`: of a line, whether its root is exact (`_exact_root`): a search from each origin finds
      it, whatever the end of its window is, and its entry into its band (`_line_entry`) where its
      window ends at the same time (`_exactly`);
    - `early`: the earliest time at which a search of the comparison from a later origin, in a window
      that ends no later, can place a change: its root (of a curve), its entry into its band (of a line
      or a curve, `_entry`), its exit from its band (`_leaves`), a change of an assertion
      (`locate.first_change`, `early`); minus infinity where nothing bounds it, also in a prediction
      that holds no bound (`_Forecast.keeps`), infinity where no such search places one;
    - `stretch`: where a search moved away from an edge from its origin on, the end of the stretch
      at the origin on which a search from a later origin before that end can place a change there,
      and one from an origin past it cannot (`locate.STRETCH`); minus infinity for none;
    - `width`: of a line whose root is not exact, the width over which the rounding of its reads hides
      the sign of its difference (`_line_read`): a search from a later origin finds its root within it of
      the root of its line in exact arithmetic (`_root_range`)."""

    left: object
    op: str
    right: object
    positive: bool
    moving: frozenset
    kind: str
    window: float
    root: float | None = None
    fixed: float | None = None
    band: float | None = None
    within: bool = False
    choice: tuple | None = None
    exit: float | None = None
    exact: bool = False
    early: float = math.inf
    width: float = 0.0
    stretch: float = -math.inf


class _Forecast(NamedTuple):
    """A prediction of a watched condition (`_predicted`): the condition, the part of it that the
    prediction reads (`_reachable`), the time from which it searched (its origin), what it found of
    each comparison (`_Atom`), and what it read: the names (`Run.reading`) and the course of each
    set (`Ways.course`); whether it changed something while it was made (`volatile`: it is never
    kept). Then what tells this process that what it read holds: the stamp of each name
    (`Run.stamps`), the length of the structure of the plan of the run and the names that the sets
    hold (`Ways.registered`) at which it was made or last held, and what it read of the plan
    (`facts`, `Triggers._consulted`); whether its windows end at the next moment that the run
    knows (`clipped`, `_window`); and whether it holds its bound (`_Atom.early`, `_Atom.stretch`,
    `_Atom.width`) and its keys (`stamps`, `facts`), which the run needs to keep it (`keeps`): True
    where it holds both, False where it holds no keys (the run cannot keep it) and its comparisons hold
    no bound, unless the run read it (`_due`); while `_watch` makes it, what it needs to hold them
    (`_Pending`)."""

    node: object
    reduced: object
    origin: float
    atoms: tuple
    names: tuple
    courses: tuple
    volatile: bool
    stamps: tuple
    position: int
    facts: frozenset | None
    registry: object
    clipped: bool = False
    keeps: object = True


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
        # The prediction of each watched condition, kept until what it read changes or what it found is
        # reached (`_kept_forecast`): watched key -> `_Forecast`, in the order in which they were made.
        # A checkpoint saves them (`saved`, `load`). What changed of the plan and of the names of the
        # sets since each was made (`kept.Since`).
        self.forecasts = {}
        self.since = Since(run.plan, run.ways.registered)
        # The time of the moment whose rounds read the conditions, while the predictions at its end are
        # made (`predict_all`), else None; and, while a prediction after an event is made (`_watch`),
        # (left, right) -> `exit` of each comparison that the prediction that it makes again found
        # within its band (`within`): each is read within its band until its difference leaves it
        # (`_banded`).
        self.ended, self.bands_read = None, {}
        # The keys of the predictions made since the last moment that read nothing of the ways and wait
        # for the next moment to get their bound and their keys, or none (`_settled`, `begin`).
        self.waiting = []
        # The keyed reads by the time that the watched conditions read with their band (`banded`), or
        # None: found again after the rounds of each moment.
        self.banded_steps = None

    def begin(self):
        """A moment begins: what the predictions found and what the rounds read hold no more (see the
        module). Before it changes anything, each prediction that waits for it (`waiting`, `_settled`)
        gets its bound and its keys where the moment does not reach what it found (`_comes`), and
        else holds none (`_Forecast.keeps`). At the horizon the run predicts nothing (`Run.ahead`), and
        keeps none."""
        waiting, self.waiting = self.waiting, []
        self.banded_steps = None
        run = self.run
        reach = math.inf if run.now >= self.plan.horizon else run.clock.reach(run.now)
        forecasts = self.forecasts
        for key in waiting:
            forecast = forecasts.get(key)
            if forecast is not None and isinstance(forecast.keeps, _Pending):
                forecasts[key] = (
                    self._complete(forecast)
                    if reach < self._comes(forecast)
                    else forecast._replace(keeps=False)
                )
        self.analysis, self.read = None, {}

    def _kept(self, key, find):
        """What `find()` gives, found once between two moments (`analysis`), at each call inside one.
        What it read, the names (`Run.reading`) and the sets (`Ways.noted`), is read again at each
        call: a prediction that takes what an earlier one found reads what that one read."""
        analysis = self.analysis
        if analysis is None:
            return find()
        run = self.run
        found = analysis.get(key, _UNKNOWN)
        if found is _UNKNOWN:
            names, noted = set(), {}
            reading, run.reading = run.reading, names
            try:
                with run.ways.noted(noted):
                    value = find()
            finally:
                run.reading = reading
            found = analysis[key] = value, names, tuple(noted)
        value, names, noted = found
        if run.reading is not None:
            run.reading.update(names)
        if run.ways.noting is not None:
            for key in noted:
                run.ways.note(key)
        return value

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
            self.read[key] = _Read(
                node,
                answer,
                tuple(found),
                names,
                run.stamped,
                len(run.plan.structure),
                sources,
                run.ways.version if THE_WAYS in names else None,
                len(run.frozen),
            )
        if close is not None:
            close.extend(found)
        return answer

    def _holds_yet(self, kept):
        """Whether nothing that a kept read read changed (see the module). A formula is frozen once,
        where its occurrence finishes, and stays frozen: the count of the frozen formulas grows with
        each. What the read read of the plan (`kept.reached`) is the sources of the collections that
        it consulted and the tables that it reads whole (`_ROUND`), found only where the plan changed
        since. Each stamp is a new count (`Run.stamped`), so a name that has a stamp past the count of
        the read was stamped since."""
        run = self.run
        if (kept.ways is not None and kept.ways != run.ways.version) or kept.frozen != len(run.frozen):
            return False
        if kept.position != len(run.plan.structure) and not holds(
            run.plan, kept.position, frozenset(kept.sources) | _ROUND
        ):
            return False
        stamps, stamped = run.stamps, kept.stamped
        return all(stamps.get(name, 0) <= stamped for name in kept.names if isinstance(name, str))

    def _formula(self, name):
        """The node of the boolean formula that a name of a condition reads through, or None: a name
        that an edit froze is the value that it has."""
        return boolean_formula(name, self.plan.values.get(name), self.run.frozen)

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

    def _apart(self, t, *parts):
        """The time at which a near-tie reads the sides of a comparison after t (`near`): the first
        time that the run tells apart from t (`Clock.apart`), where a change of the answer in the
        window of t is read (`_search`). It reads each operand at one time inside its prepared
        trajectory: during a settling, a step that goes on can end before that time, and to prepare a
        new step there would read a field that is not settled."""
        later = self.run.clock.apart(t)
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
        tolerance of what they read, now and at the first time that the run tells apart from now
        (`_apart`). A read of the rounds is made once while what it read holds (`_read_once`)."""
        if self.in_rounds:
            key = ('near', id(node), origin, t, firing)
            return self._read_once(key, node, None, lambda _: self._near(node, origin, t, firing))
        return self._near(node, origin, t, firing)

    def _near(self, node, origin, t, firing):
        def later(left, right):
            # A side that cannot be read after now is not shown to move through: it stays marked.
            try:
                at = self._apart(t, left, right)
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
                    # Its answer changed back: the moments come where it changes (`predict`).
                    state.armed = not self.holds(trigger.test)
                elif reset[0] == 'when':
                    state.armed = self.holds(reset[1])
                elif state.rearm_at is not None and run.clock.due(state.rearm_at, t, run.moment.round == 1):
                    state.armed = True  # its time has come, by the clock (`moment.Clock`)
            if state.armed:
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
        its threshold (`near`, now and after now), unless the trigger's last `miss` since it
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

    def banded(self, again=False):
        """The keyed reads by the time over keys that the inputs fix that a watched condition reads
        through formulas, reductions and keyed reads that are no rates (`Plan.banded_steps`): the
        condition reads each with its band, so its answer can change where the time enters the band of
        a key time, which the run makes a moment (`Run.key_times`). Found again with `again`, after the
        rounds of a moment (`Run.discrete`), where what is watched can have changed; each condition's
        finding is kept until what it read changes (`kept`)."""
        if again or self.banded_steps is None:
            found = set()
            for _, node in self.watched():
                found |= self.kept.get(
                    ('banded', node),
                    lambda facts, node=node: self.plan.banded_steps(node),
                    _names_of((node,)),
                )
            self.banded_steps = frozenset(found)
        return self.banded_steps

    def reads_any(self, names):
        """Whether a watched condition reads any of `names`."""
        return any(name in self.readers for name in names)

    def predict_all(self):
        """Predict from the settled state once all rounds, gate changes and rearms are complete; what
        the predictions find of the conditions holds from here to the next moment (`analysis`). A
        prediction of the moment before that holds (`_kept_forecast`) is not made again; the others
        are made in the order of the watched conditions, and a prediction of a condition that is not
        watched goes. Where one gives a time up to the next moment, the prediction of the moment
        gives it (`_watch`, `_of_the_moment`). The rounds of the moment read each condition now: a
        comparison that they read within its band gives no new contact until its difference leaves
        its band (`_banded`)."""
        self.analysis = {}
        self.contacts, self.windows, self.version, self.readers = [], [], {}, {}
        self.witnesses.clear()
        watched = self.watched()
        for key, node in watched:
            self._index(key, node)
        self.ended = self.run.now
        try:
            self._watch(watched, kept=True)
        finally:
            self.ended = None
        keys = {key for key, _ in watched}
        for key in [key for key in self.forecasts if key not in keys]:
            del self.forecasts[key]

    def invalidate(self, names):
        """Expire predictions that read a changed name, including contacts on surviving trajectories."""
        keys = {key for name in names for key in self.readers.get(name, ())}
        for key in keys:
            self.version[key] += 1
            self.witnesses.pop(key, None)
        return keys

    def predict(self, names):
        """The next contact again of the watched conditions that read `names`, and of those whose
        window has ended: each is made again."""
        keys = self.invalidate(names)
        windows, now = self.windows, self.run.now
        while windows and windows[0][0] <= now:
            _, key, version = heapq.heappop(windows)
            if self.version.get(key) == version:
                keys.add(key)
        if keys:
            watched = [(key, node) for key, node in self.watched() if key in keys]
            for key, node in watched:
                self._index(key, node)
            self._watch(watched)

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

    def _watch(self, watched, kept=False):
        """The next contact of each watched condition of `watched` ((key, node), in their order) from
        its prediction (`_gated`): the one that the run keeps (`_kept_forecast`, where `kept`), or one
        made now, which the run keeps (`forecasts`). A prediction made now whose windows are those
        of the search from now is that search (`_searched`), and gives the run what it found. Where
        another prediction gives a time up to the next moment that the run knows, the prediction of
        the moment gives it (`_of_the_moment`); of a prediction whose comparisons are lines and curves
        with the window of the search from now (`_bounded`), only where a search from now can place
        one of its changes up to the band of the next moment (`_later`). The run gets the contacts and
        the windows in the order of the conditions. Last, each prediction made now gets its bound and
        its keys only where the run can keep it (`_settled`)."""
        found, later = [], []
        for key, node in watched:
            forecast = self._kept_forecast(key, node) if kept else None
            version = self.version[key] = self.version.get(key, 0) + 1
            strict, made = key[0] != 'assert', forecast is None
            bands = {}
            if self.ended is None:
                previous = self.forecasts.get(key)
                atoms = () if previous is None else previous.atoms
                bands = {(atom.left, atom.right): atom.exit for atom in atoms if atom.within}
            self.bands_read = bands
            try:
                if made:
                    forecast = self._predicted(node, strict=strict)
                    self.forecasts.pop(key, None)
                    self.forecasts[key] = forecast
                if made and self._searched(forecast):
                    given = forecast
                elif self._bounded(forecast):
                    later.append(len(found))
                    given = forecast
                else:
                    given = self._of_the_moment(node, strict, forecast)
                found.append([key, version, node, strict, forecast, made, bands, self._gated(given)])
            finally:
                self.bands_read = {}
        if later:
            self._later(found, later)
        for key, version, node, *_, (at, until, witnesses, band_reads) in found:
            if witnesses or band_reads:
                self.witnesses[key] = at, node, witnesses, band_reads
            else:
                self.witnesses.pop(key, None)
            if math.isfinite(at):
                heapq.heappush(self.contacts, (at, key, version))
            elif math.isfinite(until):
                heapq.heappush(self.windows, (until, key, version))
        self._settled([(key, forecast) for key, _, _, _, forecast, made, *_ in found if made])

    def _searched(self, forecast):
        """Whether the window of each comparison of a prediction made now is the window of the search
        from now, to the next moment that the run knows (`_window`): it is that search
        (`_of_the_moment`)."""
        return all(atom.window == self._window(atom.moving) for atom in forecast.atoms)

    def _settled(self, made):
        """The predictions `made` ((key, prediction)) that `_watch` made now get their bound and their
        keys where the run can keep them, and else hold no keys (`_Forecast.keeps`). The run keeps a
        prediction at a later moment only where no time that it found and no end of its window comes
        in the window of that moment (`_unreached`, `_comes`). The next moment is no earlier than the
        earliest contact that the run holds now and the next moment that the run knows (`Run.limit`),
        nor than the next event of the ways (`Ways.peek`): an event of the ways before it either is it,
        or settles in its instance, after which the run predicts again from a later time (`predict`).
        So a prediction that what it found or the end of its window reaches in the window of that
        earliest time is not kept: its bound and its keys would be work that is not used.

        A prediction that read nothing of the ways (no `THE_WAYS` in what it read, so no set, no stock
        of a set and no rate) reads nothing that an event of the ways changes, and its steps read the
        time of its origin and not the time of the run: it waits for the next moment (`waiting`), and
        gets its bound and its keys there, before the moment changes anything, only where the moment
        does not reach what it found (`begin`). Each other gets them now, as an event of the ways can
        change what its steps read."""
        run = self.run
        clock = run.clock
        contact = self.next_contact()
        soonest = min(clock.reach(min(contact, float(run.ways.peek()[0]))), run.limit)
        forecasts = self.forecasts
        for key, forecast in made:
            pending = forecast.keeps
            if not isinstance(pending, _Pending):
                continue
            comes, ways = self._comes(forecast), THE_WAYS in pending.names
            if (soonest if ways else min(clock.reach(contact), run.limit)) >= comes:
                forecasts[key] = forecast._replace(keeps=False)
            elif ways:
                forecasts[key] = self._complete(forecast)
            else:
                self.waiting.append(key)

    def _of_the_moment(self, node, strict, forecast):
        """The prediction that gives the run its contacts up to the next moment that it knows. A search
        places a crossing to within its tolerance, and where it places it depends on its window: the
        crossing that a search over a longer window places at r can lie a few roundings before the one
        that a search from r finds, so a prediction from r would make a second moment within the band
        of r. So where a prediction gives a time up to the band of the next moment (`_due`), the
        prediction is made again from now in the window to that moment (`_window`), as the run made each
        prediction at each moment: each contact that the run acts on is placed by the search from the
        moment before it. The prediction that the run keeps stays (`forecasts`). A prediction made now
        whose window of each comparison is the window to that moment is that search, which `_watch`
        gives the run as it is (`_searched`).

        A prediction that is not due gives no time up to the band of that moment, and a search from now
        places none there (`_due`): the checked run (`failures.FAST_PATHS_CHECKED`) makes that search
        and compares what the two give up to there, bit for bit (`_until`). The window of a kept
        prediction can end after the window of that search (`_kept_window`, `_window`): what the run
        acts on there is the next moment, after which the prediction is made again or kept by its
        own rule (`_kept_forecast`)."""
        if forecast.clipped:
            return forecast
        if not self._due(forecast):
            if failures.FAST_PATHS_CHECKED:
                cut = self.run.clock.reach(self.run.limit)
                again = self._gated(self._next(node, strict, clipped=True))
                mine, theirs = _until(self._gated(forecast), cut), _until(again, cut)
                if (mine[0], *mine[2:]) != (theirs[0], *theirs[2:]):
                    raise InternalFault(
                        f'{nodes.notation(node)}: a search from now places a change that the prediction '
                        'that the run keeps places after the next moment'
                    )
            return forecast
        return self._next(node, strict, clipped=True)

    def _later(self, found, later):
        """The search of the moment (`_of_the_moment`) of the predictions `later` of `found` (`_watch`),
        whose comparisons are lines and curves with the window of the search from now (`_bounded`).
        Only a contact that can be the next moment needs it: one that can be in the band of the
        earliest contact of the run, after the searches from now. A search from now places each change
        of such a prediction at or after its bound (`_due`: `_Atom.early`, `_root_range`), so a
        prediction needs the search where that bound is up to the band of the end of the window to
        that contact, as it does up to the next moment that the run knows. Each search from now can
        give a later contact than the prediction did, and so make that earliest contact later: the
        run finds the earliest contact again after the searches, until no other prediction is due.
        Each other gives the run what it found: no time up to the band of that contact, as the
        search from now gives none there. That contact holds to the next moment: an event before it
        that the run predicts after (`predict`) changes no set that its prediction reads, which ends
        its window (`_window`), so no contact that the run holds then comes later.

        The checked run (`failures.FAST_PATHS_CHECKED`) makes the search of the moment of each other
        and compares: of exact roots (`_exactly`) all that it gives, bit for bit (see the module), and
        else what it gives up to the band of that contact, bit for bit (`_until`)."""
        run = self.run
        pending = list(later)
        while True:
            earliest = min(self.next_contact(), *(item[-1][0] for item in found))
            bound = min(run.limit, run.clock.reach(earliest))
            due = [index for index in pending if self._due(found[index][4], bound)]
            if not due:
                break
            for index in due:
                _, _, node, strict, forecast, _, bands, _ = found[index]
                self.bands_read = bands
                try:
                    found[index][-1] = self._gated(self._of_the_moment(node, strict, forecast))
                finally:
                    self.bands_read = {}
            pending = [index for index in pending if index not in due]
        if not failures.FAST_PATHS_CHECKED:
            return
        cut = run.clock.reach(bound)
        for index in pending:
            _, _, node, strict, forecast, _, bands, given = found[index]
            self.bands_read = bands
            try:
                again = self._gated(self._next(node, strict, clipped=True))
            finally:
                self.bands_read = {}
            if self._exactly(forecast) and again != given:
                raise InternalFault(
                    f'{nodes.notation(node)}: a prediction of exact roots differs from the search of the moment'
                )
            if _until(again, cut) != _until(given, cut):
                raise InternalFault(
                    f'{nodes.notation(node)}: the search of the moment places a change up to the band of '
                    'the next contact that the prediction does not place'
                )

    def _due(self, forecast, limit=None):
        """Whether a search from now can give a time up to the band of the end of the window to `limit`,
        by default the next moment that the run knows (`Clock.reach`, `Run.limit`): where it places a
        change of a comparison, its root or its entry into its band, its exit from its band or a change
        of an assertion, at or after the earliest time at which a search from a later origin can place
        it (`_Atom.early`), and the root of a line where its root can be (`_root_range`), after now,
        which `_gated` gives the run or reads past the end of that window. Before the end of a stretch at
        the origin of the prediction (`_Atom.stretch`), a search from now can place a change from now
        on. Two searches of one change
        place it apart by up to the rounding of the read over the slope of the difference
        (`locate.spread`), so a prediction whose time is after that band can still be due. An entry
        that a search places before a window of its root that begins in the window of now is read at
        the first time that the run tells apart from now (`_entry`): the search placed it at or after
        its bound and up to the band of now, so that bound is up to the band of the end of the window,
        and the prediction is due."""
        run = self.run
        now, horizon = run.now, self.plan.horizon
        limit = run.limit if limit is None else limit
        for atom in forecast.atoms:
            kind = atom.kind
            if kind in (_ENDED, _UNREAD, _FLAT):
                continue
            until = min(atom.window, limit)
            if kind == _ASSERTED:
                until = min(until, horizon)
            reach = run.clock.reach(until)
            if atom.early <= reach or now < atom.stretch:
                return True
            if kind == _LINE and atom.root is not None:
                low, high = self._root_range(forecast.origin, atom)
                if now < high and low <= reach:
                    return True
        return False

    def _root_range(self, origin, atom):
        """Where a search from now can find the root of the line of a comparison (`_found`), which a
        prediction from `origin` found: (earliest, latest). An exact root is the same from each origin
        (`_exact_root`). Else the root is the secant of the reads of the difference at the ends of the
        window of its search, each within the roundoff of the read of the line in exact arithmetic, so
        the secant is within it in its window and within it times 1 + 2 d / (the length of the window)
        at the distance d outside; its root is within that over the slope (`_Atom.width`) of the root
        of the line, and its arithmetic rounds it (`LINE_ROOT_ROUNDOFF`). A search from now reads the
        same line in a window that ends no later, the end of the window of the search of the moment
        (`_window`), and `_gated` reads a root up to the band of the end of a window (`Clock.reach`)."""
        root = atom.root
        if atom.exact:
            return root, root
        width, window = atom.width, atom.window
        outside = max(origin - root, root - window, 0.0)
        line = width * (1 + 2 * outside / (window - origin)) + LINE_ROOT_ROUNDOFF * (
            abs(root - origin) + abs(root)
        )
        now, crossing = self.run.now, self.run.clock.crossing
        end = self._window(atom.moving)
        far = (
            width * (1 + 2 * crossing / (end - now))
            + LINE_ROOT_ROUNDOFF * (end + crossing - now + abs(root) + line)
            if end > now
            else math.inf
        )
        return root - line - far, root + line + far

    def _bounded(self, forecast):
        """Whether each comparison of a prediction is a line or a curve that the rounds of a moment did
        not read within its band (`within`), and its window up to the next moment that the run knows is
        the window of the search from now (`_window`): then `_gated` gives the window that a search
        from now gives, and where neither gives a time up to the band of a time (`_due`), the same
        (see the module, `_later`). A prediction that changed something while it was made is none."""
        limit = self.run.limit
        return not forecast.volatile and all(
            atom.kind in (_LINE, _CURVE)
            and not atom.within
            and min(atom.window, limit) == self._window(atom.moving)
            for atom in forecast.atoms
        )

    def _exactly(self, forecast):
        """Whether a prediction is bounded (`_bounded`) and each of its comparisons is a line with an
        exact root (`_Atom.exact`): then a search from each later time finds what the prediction found,
        and `_gated` gives the same (see the module, `_later`)."""
        return self._bounded(forecast) and all(atom.kind == _LINE and atom.exact for atom in forecast.atoms)

    # ---- what a prediction keeps ----------------------------------------------------------------------

    def _kept_forecast(self, key, node):
        """The prediction that the run keeps for a watched condition, where it holds: of the same
        condition, with its bound and its keys (`keeps`: made with no change, where the run can keep
        it, `_settled`), and nothing that it read changed since (`_unchanged`), and what it found is
        not reached (`_unreached`); else None. It holds from here: the position of the plan and the
        names of the sets of now are its own. The checked run makes it again and compares
        (`failures.FAST_PATHS_CHECKED`)."""
        forecast = self.forecasts.get(key)
        if (
            forecast is None
            or forecast.node is not node
            or forecast.keeps is not True
            or not self._unchanged(forecast)
            or not self._unreached(forecast)
        ):
            return None
        if failures.FAST_PATHS_CHECKED:
            self._same_forecast(forecast, self._predicted(node, strict=key[0] != 'assert'))
        run = self.run
        forecast = self.forecasts[key] = forecast._replace(
            position=len(run.plan.structure), registry=run.ways.registered()
        )
        return forecast

    def _unchanged(self, forecast):
        """Whether nothing that a prediction read changed since it was made (or loaded, `load`): the
        stamp of each name that it read, the course of each set that it read (`Ways.course`), and no
        change of the plan of the run and no name that joined or left a set since reaches what it read
        of the plan (`facts`, `kept.Since`). So a change of the members of a collection that its
        condition does not read, a definition of a value that it does not read, a finish of an
        occurrence that owns no name that it reads (whose formulas froze), and a change of another set
        of an instance that it read keep it."""
        run = self.run
        if not self.since.holds(forecast.position, forecast.registry, forecast.facts):
            return False
        stamps = run.stamps
        if any(stamps.get(name, 0) != stamp for name, stamp in forecast.stamps):
            return False
        course = run.ways.course
        for key, read in forecast.courses:
            found = course(key)
            if found is None or found != read:
                return False
        return True

    def _unreached(self, forecast):
        """Whether what a prediction found holds at the present time: no window of its comparisons
        ended, and no root, band entry, band exit or change that it found came, in the window of now
        (`Clock.reach`); the difference of each comparison of a line or a curve is within its band now
        where it was at the origin, as the rounds of this moment read it (`_banded`); and each
        assertion reads the edge of its band that it read (`_assertion_choice`)."""
        run = self.run
        now = run.now
        if self._comes(forecast) <= run.clock.reach(now):
            return False
        for atom in forecast.atoms:
            kind = atom.kind
            if kind not in (_LINE, _CURVE, _ASSERTED):
                continue
            try:
                start = self.path_side(atom.left, now) - self.path_side(atom.right, now)
            except (TypeError, ValueError):
                return False
            if kind != _ASSERTED and self.within(atom.left, atom.right, now, start) != atom.within:
                return False
            if kind == _ASSERTED and self._assertion_choice(atom.left, atom.op, atom.right, float(start)) != (
                atom.choice
            ):
                return False
        return True

    def _comes(self, forecast):
        """The earliest time that a prediction found, or the end of the window of one of its
        comparisons: a root, a band entry, a band exit or a change of an assertion (`_Atom`). The root
        of a line can lie before the origin, where it comes to nothing; the other times lie after it.
        The prediction holds no longer than the window of a moment that holds this time
        (`_unreached`)."""
        origin, found = forecast.origin, math.inf
        for atom in forecast.atoms:
            found = min(found, atom.window)
            kind = atom.kind
            if kind not in (_LINE, _CURVE, _ASSERTED):
                continue
            root = None if kind == _LINE and atom.root is not None and atom.root <= origin else atom.root
            for time in (root, atom.band, atom.exit):
                if time is not None:
                    found = min(found, time)
        return found

    def _same_forecast(self, kept, again):
        """The checked run: a kept prediction finds what the prediction made again finds, within
        `KEPT_CONTACT`; a time that one of them finds and the other does not is at the end of the
        window of its search. The prediction made again is a search from a later origin: each change
        that it places is at or after the bound of the kept one (`_Atom.early`), or in the stretch at
        its origin where it is from an origin before its end (`_Atom.stretch`), and the root of each
        line in its window is where its root can be (`_root_range`)."""
        if again.volatile:
            return  # what the prediction made again changed is no answer to compare
        tolerance = KEPT_CONTACT * (1 + abs(self.run.now))
        if kept.reduced is not again.reduced or len(kept.atoms) != len(again.atoms):
            raise InternalFault(
                f'{nodes.notation(kept.node)}: a kept prediction reads other comparisons than one made now'
            )
        for one, other in zip(kept.atoms, again.atoms, strict=True):
            same = (
                one[:7] == other[:7]
                and one.within == other.within
                and one.choice == other.choice
                and one.exact == other.exact
                and _agree(one.root, other.root, one.window, tolerance)
                and _agree(one.band, other.band, one.window, tolerance)
                and _agree(one.exit, other.exit, one.window, tolerance)
            )
            if not same:
                raise InternalFault(
                    f'{nodes.notation(kept.node)}: a kept prediction differs from the prediction made again now'
                )
            if one.kind in (_ENDED, _UNREAD, _FLAT):
                continue
            # Of a line, an exit at an edge at which the answer does not change is no contact (`_found`).
            placed = (other.band,) if one.kind == _LINE else (other.root, other.band, other.exit)
            stretch = one.stretch if again.origin < one.stretch else -math.inf
            beyond = any(found is not None and stretch < found < one.early for found in placed)
            if one.kind == _LINE and one.root is not None and other.root is not None:
                low, high = self._root_range(kept.origin, one)
                beyond = beyond or (
                    again.origin <= other.root <= other.window and not low <= other.root <= high
                )
            if beyond:
                raise InternalFault(
                    f'{nodes.notation(kept.node)}: a search from a later origin places a change before the '
                    'bound of the kept prediction'
                )

    def saved(self):
        """The predictions that the run keeps, as data, for a checkpoint (`saved.py`), in their order:
        each that holds its bound and its keys (`keeps`) and whose reads hold (`_unchanged`), with its
        condition, what it read and what it found: `exit` and `exact` (`_Atom`) where it has them, last,
        so that a comparison with neither is the data that it was before it had the fields. The stamps
        are of this process, and stay."""
        found = []
        for key, forecast in self.forecasts.items():
            if forecast.keeps is not True or not self._unchanged(forecast):
                continue
            atoms = tuple(
                (*atom[:4], tuple(sorted(atom.moving)), *atom[5:_EXIT], *_last_fields(atom))
                for atom in forecast.atoms
            )
            found.append(
                (
                    key,
                    (
                        forecast.node,
                        forecast.reduced,
                        forecast.origin,
                        atoms,
                        forecast.names,
                        forecast.courses,
                    ),
                )
            )
        return tuple(found)

    def load(self, found):
        """The predictions of a checkpoint (`saved`), at the end of its restore (`saved.restore`): what
        each read holds from here, as the stamps, the plan and the ways of this process give it. What
        each read of the plan is found again (`_consulted`): it is what it was, as no change since it
        was made reached it. The stamps start again (`Run.load_values`), so no read of a round and no
        prediction that waits for its keys (`_Read`, `waiting`) holds from before."""
        run = self.run
        self.read, self.waiting = {}, []
        stamps = run.stamps
        made = []
        for key, (node, reduced, origin, atoms, names, courses) in found:
            made.append((tuple(key), node, reduced, origin, atoms, tuple(names), courses))
        facts = {key: self._consulted(node, names) for key, node, _, _, _, names, _ in made}
        position, registry = len(run.plan.structure), run.ways.registered()
        self.forecasts = {}
        for key, node, reduced, origin, atoms, names, courses in made:
            self.forecasts[key] = _Forecast(
                node,
                reduced,
                origin,
                tuple(_Atom(*atom[:4], frozenset(atom[4]), *atom[5:]) for atom in atoms),
                names,
                tuple(map(tuple, courses)),
                False,
                tuple((name, stamps.get(name, 0)) for name in names),
                position,
                facts[key],
                registry,
            )

    def _atoms(self, node):
        """The comparisons of a condition, through its boolean formulas, each with its polarity
        (whether `not` turns it over), found with no recursion (`fold.walked`). A membership gives its
        chain and the comparison of its two ends, where its interval is reversed."""
        return walked(self._atoms_of(node, True))

    def _atoms_of(self, node, positive):
        """The computation of `_atoms`: each part through a boolean formula is one that it yields."""
        if isinstance(node, nodes.Ref):
            formula = self._formula(node.name)
            if formula is not None:
                return (yield self._atoms_of(formula, positive))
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
            # Its chain `lo <= x <= hi`, and its ends, `lo <= hi` with their band, whose answer changes
            # where the interval is reversed and the membership has no value: a moment there reads it,
            # and fails (docs/language/numerics.md, "Intervals and bounds"). Its polarity is its own:
            # `not` turns over the answer of the membership, not where it has a value.
            chain, low, high = membership
            atoms = yield self._atoms_of(chain, positive)
            return [*atoms, (low, 'le', high, True)]
        if isinstance(node, nodes.Compare):
            return [
                (left, op, right, positive)
                for left, op, right in zip(node.operands, node.ops, node.operands[1:])
            ]
        atoms = []
        for child in node.children:
            atoms += yield self._atoms_of(child, positive)
        return atoms

    def _predicted(self, node, strict=True):
        """The prediction of a condition from now (`_Forecast`): the first time after now at which a
        comparison of the condition on moving values can change its answer, each in the window of its
        search (`_kept_window`), with what the prediction read (see the module). A strict threshold on
        a moving value has no first instant at which it holds (`strict`); an assertion fails at the
        first instant at which it does not, which either form has. Where its search fails, it is made
        again in the window up to the next moment that the run knows (`_window`): what that gives,
        or how it fails, is what a search from now to that moment gives, and the prediction is not kept
        (`volatile`). A prediction whose window ends past the window of the search from now
        (`_searched`) holds its bound now, as the run reads it now (`_due`, `_bound_now`); the bound of
        another waits for the end of `_watch`, which makes it only where the run can keep the
        prediction (`_settled`)."""
        try:
            forecast = self._next(node, strict, clipped=False)
            return forecast if self._searched(forecast) else self._bound_now(forecast)
        except (SimulationError, ExpressionError, ArithmeticError):
            return self._next(node, strict, clipped=True)

    def _next(self, node, strict=True, clipped=False):
        """One search of a prediction (`_predicted`, `_of_the_moment`), with what it read: the names
        (`Run.reading`) and the sets (`Ways.noted`). A search in the window to the next moment that the
        run knows (`clipped`) is never kept, and holds no bound and no keys. The bound and the keys of
        another wait (`_Pending`): the run makes them where it needs them (`_bound_now`,
        `_complete`)."""
        run = self.run
        names, noted = set(), {}
        stamped, entries = run.stamped, len(run.recorder.trace)
        steps = None if clipped else []
        reading, run.reading = run.reading, names
        try:
            with run.ways.noted(noted):
                reduced, atoms, finish, held = self._found(node, strict, steps)
        finally:
            run.reading = reading
        if reading is not None:
            reading.update(names)
        course = run.ways.course
        courses = tuple(sorted((key, course(key)) for key in noted))
        volatile = (
            clipped
            or DRAWN in names
            or run.stamped != stamped
            or len(run.recorder.trace) != entries
            or any(course != noted[key] for key, course in courses)
        )
        return _Forecast(
            node,
            reduced,
            run.now,
            atoms,
            tuple(sorted(name for name in names if isinstance(name, str))),
            courses,
            volatile,
            (),
            len(run.plan.structure),
            None,
            run.ways.registered(),
            clipped,
            False if clipped else _Pending(steps, finish, names, noted, run.stamped, held),
        )

    def _as_made(self, forecast):
        """Whether nothing that a prediction made since the last moment read changed since it was made
        (`_complete`, `_Pending`)."""
        run, made = self.run, forecast.keeps.stamped
        stamps, course = run.stamps, run.ways.course
        return (
            len(run.plan.structure) == forecast.position
            and run.ways.registered() is forecast.registry
            and all(stamps.get(name, 0) <= made for name in forecast.names)
            and all(course(key) == read for key, read in forecast.courses)
        )

    def _bound_now(self, forecast):
        """A prediction made now (`_next`) with its bound (`_Atom.early`, `_Atom.stretch`,
        `_Atom.width`): the steps of its bound, done in their order, as the search would do them
        (`_Bound`, `locate.first_change`, `later`). What they read is what the prediction read: the
        names and the sets join its own, and a step that changes something makes the prediction
        volatile, as a search does (`_next`). Each step reads what holds now, as the search did."""
        pending = forecast.keeps
        if not isinstance(pending, _Pending) or pending.steps is None:
            return forecast
        run = self.run
        names, noted = pending.names, pending.noted
        stamped, entries = run.stamped, len(run.recorder.trace)
        reading, run.reading = run.reading, names
        try:
            with run.ways.noted(noted), run.holding(pending.held):
                for step in pending.steps:
                    step()
                atoms = pending.finish()
        finally:
            run.reading = reading
        if reading is not None:
            reading.update(names)
        pending.steps, pending.finish = None, None
        course = run.ways.course
        courses = tuple(sorted((key, course(key)) for key in noted))
        volatile = (
            forecast.volatile
            or DRAWN in names
            or run.stamped != stamped
            or len(run.recorder.trace) != entries
            or any(course != noted[key] for key, course in courses)
        )
        return forecast._replace(
            atoms=atoms,
            names=tuple(sorted(name for name in names if isinstance(name, str))),
            courses=courses,
            volatile=volatile,
        )

    def _complete(self, forecast):
        """A prediction made since the last moment that the run can keep (`_settled`, `begin`), with
        its bound (`_bound_now`) and its keys (`keeps`): the stamp of each name that it read and what
        it read of the plan (`_consulted`). Where it changed something while it was made, or what it
        read changed since, it holds no keys, and the run does not keep it: a name that it read with
        a stamp past the count of the stamps where it was made (`Run.stamped`: so a stamp other than
        its own then), a position of the plan, a registry of the names of the sets, or a course of a
        set that it read (`Ways.course`) that is not the one of its making. A bound that the run cannot
        make is no bound, and the run does not keep the prediction, as `_predicted` does not."""
        run = self.run
        if not self._as_made(forecast):
            return forecast._replace(keeps=False)
        try:
            forecast = self._bound_now(forecast)
        except (SimulationError, ExpressionError, ArithmeticError):
            return forecast._replace(keeps=False)
        if forecast.volatile or not self._as_made(forecast):
            return forecast._replace(keeps=False)
        stamps, read = run.stamps, forecast.names
        return forecast._replace(
            stamps=tuple((name, stamps.get(name, 0)) for name in read),
            facts=self._consulted(forecast.node, read),
            keeps=True,
        )

    def _consulted(self, node, names):
        """What a prediction of a condition read of the plan of the run (`kept.consulted`): the names
        `names` that it read, and what the condition reads now through formulas, reductions, the
        members of its dynamic reads and the fields of the rates (`Plan.inputs_now`): the names (of
        the formulas too, which freeze where their occurrence finishes) and the sources of the dynamic
        collections whose members it consults. Each finding about the structure that the prediction
        asks reads a part of the condition, so it read no more of the plan. None where the plan cannot
        say it: each change of the plan reaches the prediction."""
        plan, sources = self.plan, set()
        try:
            with plan.consulting(sources):
                found = plan.inputs_now(plan.expansion(node))
        except (SimulationError, ExpressionError, ArithmeticError):
            return None
        return consulted(sources, chain(found.leaves, found.formulas, found.stepped, names))

    def _found(self, node, strict, steps):
        """What a prediction finds of each comparison of the condition (`_Atom`), and the part of the
        condition that it reads (`_reachable`). `steps`: a list, to which each step of the bound of
        the comparisons (`_Atom.early`, `_Atom.stretch`, `_Atom.width`) goes, in its order, and is not
        done (`_Bound`); each window ends at the end of its kept window (`_kept_window`). None for a
        search that holds no bound (`clipped`, `_next`): each window ends at the next moment that the
        run knows (`_window`). The comparisons hold no bound (`_Atom.early` minus infinity) until the
        steps are done: then the function that `_found` gives, last, gives them with their bound
        (`_bound_now`)."""
        run = self.run
        now = run.now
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
        # Each key of a keyed read whose key moves is a comparison of the prediction, which reads the
        # entry that the read selects now in its window (`_key_atoms`, `Run.holding`): its answer can
        # change only where such a comparison changes, and the run makes a moment there.
        keyed = self._keyed(*parts)
        held = self._held(keyed)
        for atom in self._key_atoms(keyed):
            direct = self.moving_reads(atom[0], atom[2], through_rates=False)
            if (
                not direct or not all(run.ways.held_rate(name) for name in direct)
            ) and atom not in moving_atoms:
                moving_atoms.append(atom)
        found, bounds = [], []
        with run.holding(held):
            for left, op, right, positive in moving_atoms:
                moving = self.moving_reads(left, right)
                if not moving:
                    continue
                until = self._window(moving) if steps is None else self._kept_window(moving)
                atom = partial(_Atom, left, op, right, positive, frozenset(moving))
                if until <= now:
                    found.append(atom(_ENDED, until))
                    continue
                try:
                    start = self.path_side(left, now) - self.path_side(right, now)
                    linear = strict and (
                        self._linear(moving)
                        and self._is_affine(left, moving)
                        and self._is_affine(right, moving)
                    )
                    end = self.side(left, until) - self.side(right, until) if linear else None
                except (TypeError, ValueError):
                    found.append(atom(_UNREAD, until))
                    continue  # sides that are no numbers
                if not strict:
                    # Assertions observe the logical comparison, including at equality on entry.
                    # A change in an atom schedules a settled read of the complete assertion.
                    # It supplies no physical crossing or stock placement.
                    reach = min(until, self.plan.horizon)
                    root = choice = None
                    early = None if steps is None else _Bound(steps)
                    if reach > now:
                        choice = self._assertion_choice(left, op, right, float(start))
                        root = self._assertion_contact(
                            left, op, right, moving, now, reach, float(start), choice, early
                        )
                    if early is not None:
                        bounds.append((len(found), partial(_asserted_bound, early)))
                    found.append(atom(_ASSERTED, until, root=root, choice=choice, early=-math.inf))
                    continue
                if linear and start == end:
                    found.append(atom(_FLAT, until))
                    continue
                if strict and (op in _CLOSED) != positive:
                    raise SimulationError(
                        f'a strict threshold on a value that changes continuously: '
                        f'{nodes.notation(left)} {_SPELLING[op]} {nodes.notation(right)} has no first instant; use an '
                        'inclusive threshold',
                        kind='strict_threshold',
                    )
                # A comparison that the rounds of a moment read within its band gives no new contact until
                # its difference leaves its band (`_banded`): its search starts where it leaves (`_leaves`),
                # and where its answer changes there, that exit is its contact.
                within = self._banded(left, right, now, start)
                origin, begin, exit, band = now, start, None, None
                # Where a search from a later origin can place a change of the comparison (`_Atom.early`):
                # its exit from its band at each edge (`leaving`), and its root and its entry into its band.
                early, leaving = (None, None) if steps is None else (_Bound(steps), _Bound(steps))
                if within:
                    exit, begin, changes = self._leaves(left, op, right, moving, now, until, start, leaving)
                    origin = None if exit is None or changes else exit
                    band = exit if changes else None
                # Of a curve, the searches of the root and of the entry start where the exit is.
                root, exact, line, cut, sides = None, False, None, False, []
                if linear:
                    # The root of its line, however near: a line within its band crosses it there, and
                    # leaves its band past it.
                    root, exact = self._exact_root(left, right, moving, now, sides)
                    if early is not None:
                        steps.append(
                            partial(
                                self._line_bound,
                                early,
                                left,
                                right,
                                moving,
                                now,
                                until,
                                float(start),
                                float(end),
                                root is None,
                            )
                        )
                    if root is None:
                        root = Line.through(now, start, until, end).root()
                    # A search from a later origin finds the root past its own exit, where it can be.
                    line, cut = root, within and (origin is None or root <= origin)
                    if cut:
                        root = None
                elif origin is not None:
                    root = self._contact(
                        left, op, right, moving, origin, until, float(begin), physical=True, early=early
                    )
                if origin is not None:
                    read = sides[0] if exact else None
                    band = self._entry(
                        left, op, right, moving, origin, until, begin, root, linear, read, early
                    )
                if early is not None:
                    bounds.append((len(found), partial(_bound, early, leaving, op, linear, exact, cut, line)))
                fixed = self._observed(node, root) if root is not None and now < root <= until else root
                kind = _LINE if linear else _CURVE
                found.append(
                    atom(
                        kind,
                        until,
                        root=root,
                        fixed=fixed,
                        band=band,
                        within=within,
                        exit=exit,
                        exact=exact,
                        early=-math.inf,
                    )
                )
        found = tuple(found)

        def finish():
            atoms = list(found)
            for index, bound in bounds:
                atoms[index] = atoms[index]._replace(**bound())
            return tuple(atoms)

        return node, found, finish, held

    def _banded(self, left, right, now, start):
        """Whether the rounds of a moment read a comparison within its band, and its difference (`start`
        now) has not left its band since (docs/language/numerics.md, "Contacts and placement"): it is
        within its band now, and either the moment ends now (`ended`), or the prediction that this one
        makes again after an event found it so and where it leaves its band (`bands_read`) is after now.
        Its answer changes only where its difference leaves its band, so its root within its band is
        no new contact, of a line or of a curve: a search places a crossing where the difference is
        within its band, which can be a rounding before its root, and a stage near a crossing reads it
        within its band too."""
        if not self.within(left, right, now, start):
            return False
        if self.ended == now:
            return True
        exit = self.bands_read.get((left, right), _UNKNOWN)
        return exit is not _UNKNOWN and (exit is None or now < exit)

    def _leaves(self, left, op, right, moving, now, until, start, early=None):
        """Where the difference of a comparison within its band now (`start`) first leaves its band in
        (now, until]: (that time, the difference there, whether the answer of the comparison changes
        there: it leaves at an edge of the comparison, `_EDGES`); (None, None, False) where it does not.
        The exit is read at the first time that the run tells apart from now at the earliest
        (`_search`). `early`: as for `_contact`."""
        exit = self._contact(left, 'eq', right, moving, now, until, float(start), early=early)
        if exit is None:
            return None, None, False
        gap = self.side(left, exit) - self.side(right, exit)
        if self.within(left, right, exit, gap):
            return None, None, False
        return exit, gap, ('low' if gap < 0 else 'high') in _EDGES[op]

    def _entry(
        self,
        left,
        op,
        right,
        moving,
        origin,
        until,
        start,
        root,
        linear,
        sides=None,
        early=None,
    ):
        """The contact of a comparison where its difference (`start` at `origin`) enters its band at an
        edge at which its answer changes (`_EDGES`), in (origin, until] and before the window of its
        root (`root`: the root of its line or the crossing of its curve; None for none): its answer
        changes there (docs/language/numerics.md, "The band rule"), and the stock keeps its level
        (docs/design/decisions.md, change 46). None where it enters its band in the window of its
        root: the root is then in the crossing tolerance of the change, and it is the contact, where
        the engine puts the stock on the threshold (`_gated`). A value that turns, or comes near its
        threshold and never reaches it, can enter its band with no root: the entry is its contact,
        with no level to put the stock on. Where the window of the root begins in the window of now,
        an entry before it is in the window of now, after now: the change is read at the first time
        that the run tells apart from now (`Clock.apart`), as `_search` reads a change in that
        window. One rule and one search for a line and a curve (`_contact`). A line that is outside
        its band at `origin` and at the end of the search, on one side, is outside between, so the
        search does not run: on one side of its root, the distance of its difference to zero less
        its band is concave. A line whose root is exact (`_exact_root`; `sides`, what it read of its
        sides, else None) has its entry in closed form (`_line_entry`), the same from each origin.

        `early`: as for `_contact` (a `_Bound`, whose steps wait), lowered to the earliest time at
        which a search of the entry from a later origin, in a window that ends no later, can place it
        (see the module, "Two searches of one change"): of a search, what its walk tells, and no later
        than the start of the window of the root, past which a search that finds the root later
        searches on; of a line outside its band, where the run can read it within its band
        (`_entry_bound`), with the most by which a read of its difference misses its line
        (`_line_read`, `_Bound.read`)."""
        run = self.run
        clock = run.clock
        soon = False
        if root is not None and origin < root:
            begins = clock.begins(root)
            if early is not None and begins < until:
                early.steps.append(partial(_lower_edges, early, _EDGES[op], begins))
            until = min(until, begins)
            soon = until <= clock.reach(run.now)
        if until <= origin:
            return None
        outside = linear and not self.within(left, right, origin, start)
        edge = 'high' if start > 0 else 'low'
        bounded = early is not None and edge in _EDGES[op]
        exact = sides is not None
        if outside and exact and bounded:
            early.steps.append(partial(self._entry_lowered, early, edge, left, right, sides, origin, start))
        if outside:
            gap = self.side(left, until) - self.side(right, until)
            if not self.within(left, right, until, gap) and (gap > 0) == (start > 0):
                if bounded and not exact:
                    early.steps.append(
                        partial(self._apart_lowered, early, edge, left, right, origin, until, start, gap)
                    )
                return None
        if outside and exact:
            found = self._line_entry(left, op, right, sides, origin, until, start)
        else:
            found = self._contact(left, op, right, moving, origin, until, float(start), early=early)
        # `_search` reads a change no later than the end of its search, here in the window of now.
        return clock.apart(run.now) if soon and found is not None else found

    def _line_entry(self, left, op, right, sides, origin, until, start):
        """Where the difference of a line whose root is exact (`_exact_root`; `sides`, what it read of
        its sides), outside its band at `origin` (`start`), enters its band at an edge at which its
        answer changes, in (origin, until]: the first float time that the run reads within the band
        (`within`) from the entry of the line in exact arithmetic. Its sides are lines (`_exact_sides`),
        and its band is the comparison factor times the largest of the floor and the sizes of its sides
        (docs/language/numerics.md, "The comparison band"): the entry is the first time at which the
        distance of the difference to zero meets one of these five lines. Exact ratios of integers give
        the float of that time (`_band_entry`). The reads from there are of the same lines. So the
        entry is a function of the line, of what holds and of the end of the search, and not of the
        origin: a search from each time before it, in a window that ends at the same time, finds it,
        bit for bit, as it finds an exact root
        (`_exactly`, see the module). A window that ends where the run reads the line within its band
        before that entry gives that end (`_entry_bound`). None where its answer does not change at
        the edge that it meets (`_EDGES`: it changes past the root), or where the run reads it within
        its band only past the end of the search: the window of its root, where its root is its
        contact. The checked run (`failures.FAST_PATHS_CHECKED`) finds the entry in fractions too,
        from the sides at 0 h (`_entry_lines`, `_exact_sides`), and stops where the two differ."""
        if ('high' if start > 0 else 'low') not in _EDGES[op]:
            return None
        comparisons = self.plan.units.comparisons
        sign, after = 1 if start > 0 else -1, math.nextafter(origin, math.inf)
        found = (sides, sign, comparisons.factor, comparisons.floor(left, right), after, until)
        at = _band_entry(*found)
        if failures.FAST_PATHS_CHECKED:
            (d0, d1), bounds = self._entry_lines(left, right, sides, start)
            times = [(p0 - d0) / (d1 - p1) for p0, p1 in bounds if d1 < p1]
            exact = min(max(float(min(times)), after), until) if times else None
            if at != exact:
                raise InternalFault(
                    f'{nodes.notation(left)} {_SPELLING[op]} {nodes.notation(right)}: the entry into its '
                    f'band in ratios of integers is {at}, in fractions {exact}'
                )
        if at is None:
            return None

        def inside(t):
            return self.within(left, right, t, self.side(left, t) - self.side(right, t))

        if not inside(at):
            # The first float time read within the band, after the entry in exact arithmetic: halve
            # from it to a time that the run reads within the band, up to the end of the search.
            low, step = at, self.plan.numerics.crossing
            high = min(at + step, until)
            while not inside(high):
                if high >= until:
                    return None
                step *= 2
                high = min(at + step, until)
            while (middle := low + (high - low) / 2) not in (low, high):
                low, high = (low, middle) if inside(middle) else (middle, high)
            at = high
        return min(max(at, self.run.clock.apart(origin)), until)

    def _entry_lines(self, left, right, sides, start):
        """Of a line whose root is exact (`_exact_root`; `sides`, what it read of its sides), outside its
        band (`start`, its difference): the distance of its difference to zero, and the five lines of
        its band (`_line_entry`), each as (its value at 0 h, its rate), in exact arithmetic."""
        (a0, a1), (b0, b1) = _exact_sides(sides)
        sign = 1 if start > 0 else -1
        comparisons = self.plan.units.comparisons
        factor = Fraction(str(comparisons.factor))
        floor = factor * Fraction(str(comparisons.floor(left, right)))
        bounds = ((floor, 0), (factor * a0, factor * a1), (-factor * a0, -factor * a1))
        bounds += ((factor * b0, factor * b1), (-factor * b0, -factor * b1))
        return (sign * (a0 - b0), sign * (a1 - b1)), bounds

    def _entry_lowered(self, early, edge, left, right, sides, origin, start):
        """A step of the bound of the entry of a line whose root is exact (`_entry`; `sides`, what the
        prediction read of its sides): its edge is lowered to where the run can read it within its band
        (`_entry_bound`)."""
        _lower_edges(early, (edge,), self._entry_bound(left, right, sides, origin, start, early.read))

    def _apart_lowered(self, early, edge, left, right, origin, until, start, end):
        """A step of the bound of the entry of a line whose root is not exact, outside its band at each
        end of its search (`_entry`): nothing bounds its edge where the run can read it within its band
        between (`_apart_from_band`)."""
        if not self._apart_from_band(left, right, origin, until, start, end, early.read):
            early[edge] = -math.inf

    def _entry_bound(self, left, right, sides, origin, start, read):
        """Of a line whose root is exact (`_exact_root`; `sides`, what it read of its sides), outside its
        band at `origin` (`start`): the earliest time from `origin` at which the run can read its
        difference within its band (`within`), so at which a search of its entry from a later origin
        can place it (`_line_entry`, `_entry`; see the module, "Two searches of one change"). A read
        of the difference misses its line by at most `read` (`_line_read`), and a read of the band
        misses the largest of its five lines (`_entry_lines`) by at most the comparison factor times
        that and its own rounding: before the entry the band is below the difference, whose roundoff
        `read` counts 64 times. So where the run reads the difference within its band, its distance to
        one of those lines is at most `rounding`, (2 + the factor) times `read`. A line that the
        distance comes to at a rate does so no earlier than where it meets it less `rounding` over
        that rate; one that the distance does not come to stays at least as far as at `origin`. Minus
        infinity where that is within `rounding`, or where the read is not bounded; infinity where the
        distance comes to none."""
        if not math.isfinite(read):
            return -math.inf
        (d0, d1), bounds = self._entry_lines(left, right, sides, start)
        rounding = Fraction(read) * (2 + Fraction(str(self.plan.units.comparisons.factor)))
        at, found = Fraction(origin), None
        for p0, p1 in bounds:
            if d1 < p1:
                time = (p0 - d0) / (d1 - p1) - rounding / (p1 - d1)
                found = time if found is None else min(found, time)
            elif d0 - p0 + (d1 - p1) * at <= rounding:
                return -math.inf
        return math.inf if found is None else math.nextafter(float(found), -math.inf)

    def _apart_from_band(self, left, right, origin, until, start, end, read):
        """Of a line whose root is not exact, outside its band at `origin` (`start`) and at `until`
        (`end`), on one side: whether the run reads it outside its band at each time between, from each origin
        (`_entry`). The line in exact arithmetic is within `read` of each read of its difference
        (`_line_read`), and its band within (1 + the comparison factor) times `read` of each read of the
        band (`_entry_bound`): where the run reads the line outside its band at each end by more than
        twice the sum, the line is outside by more than the sum at each end, so at each time between,
        as the distance of its difference to zero less its band is concave, and each read there is
        outside."""
        if not math.isfinite(read):
            return False
        rounding = read * (2 + self.plan.units.comparisons.factor)
        for t, read_gap in ((origin, start), (until, end)):
            gap, band = self.gap_band(left, right, t, read_gap)
            if not abs(float(gap)) - float(band) > 2 * rounding:
                return False
        return True

    def _line_bound(self, early, left, right, moving, now, until, start, end, measured):
        """The first step of the bound of a comparison on a line (`_found`): the most by which a read of
        its difference misses its line (`_line_read`, `_Bound.read`), and, of a root that is not
        exact (`measured`), the width over which that rounding hides the sign of its difference
        (`_Atom.width`, `locate.spread`)."""
        read, slope = self._line_read(left, right, moving, now, until, start, end)
        early.read = read
        if measured:
            early.width = spread(0.0, read, slope)

    def _line_read(self, left, right, moving, now, until, start, end):
        """Of a comparison on a line, read at now (`start`) and at the end of its window (`end`, `_found`):
        (the most by which a read of its difference in the window misses its line in exact arithmetic,
        the least rate of that line). Its line is the form of its sides (`_forms`): each read misses it by
        at most the roundoff of the terms of the form, of the parts that hold and of the read, at their
        largest in the window (`DIFFERENCE_ROUNDOFF`, as the walk reads a piece), and its rate is the rate
        of the form less the roundoff of that rate. Of a root that is the secant of the two reads, the
        width over which that rounding hides the sign of the difference is `locate.spread` of the two
        (`_Atom.width`). (Infinity, 0) where the form cannot be read."""
        try:
            motion, _ = self._forms(left, right, moving, now, until, '', _Asked(self.side))
        except SimulationError:
            return math.inf, 0.0
        if motion is None:
            return math.inf, 0.0
        piece = motion(now, until)
        offset = start - piece.value
        read = DIFFERENCE_ROUNDOFF * (piece.size + piece.change + max(abs(start), abs(end)) + abs(offset))
        return read, abs(piece.rate) - DIFFERENCE_ROUNDOFF * piece.change / (until - now)

    def _observed(self, node, root):
        """The time of a physical crossing that the complete condition reads. At a steep crossing,
        adjacent clock floats can straddle the entire amount band: the earliest representable time at
        which the complete inclusive guard observes its outgoing state."""
        if not self.holds(node, root):
            after = math.nextafter(root, math.inf)
            if self.holds(node, after):
                return after
        return root

    def _gated(self, forecast):
        """The first time after now at which a comparison of a prediction can change its answer, up to
        the next moment that the run knows (`Run.limit`): (that time or inf, the end of the window in
        which it holds, the pairs of the sides that cross physically there, the moving reads of a
        band entry there). What each comparison found is read in its window up to that moment, as a
        search from now in that window finds it (see the module). A root that lies past the end of a
        window, within its clock band, is the crossing on the incoming step there (`_continued_root`),
        read now. A keyed read whose key moves reads the entry that it selects now, as the prediction
        read it (`_held`)."""
        run = self.run
        with run.holding(self._held(self._keyed(forecast.reduced))):
            now, limit, horizon = run.now, run.limit, self.plan.horizon
            earliest, window = math.inf, math.inf
            witnesses, band_reads = [], set()
            for atom in forecast.atoms:
                until = min(atom.window, limit)
                window = min(window, until)
                kind = atom.kind
                if until <= now or kind in (_ENDED, _UNREAD, _FLAT):
                    continue
                if kind == _ASSERTED:
                    reach = min(until, horizon)
                    if reach > now and atom.root is not None and atom.root <= reach:
                        earliest = min(earliest, atom.root)
                    continue
                root, physical, continued = None, False, False
                ahead = atom.root is not None and now < atom.root  # a root of a line can be in the past
                if atom.band is not None and atom.band <= until:
                    # A band entry before the window of its root, or a band exit (`_entry`, `_leaves`).
                    root = atom.band
                    if run.clock.within(root, until):
                        crossing = self._continued_root(atom.left, atom.right, atom.moving, until)
                        if crossing is not None:
                            root, physical, continued = crossing, True, True
                elif ahead and atom.root <= until:
                    root, physical = atom.fixed, True
                elif ahead and kind == _LINE and run.clock.within(atom.root, until):
                    root, physical = self._continued_root(atom.left, atom.right, atom.moving, until), True
                    continued = True
                if continued and root is not None:
                    root = self._observed(forecast.reduced, root)
                if root is not None and root <= earliest:
                    if root < earliest:
                        witnesses.clear()
                        band_reads.clear()
                    earliest = root
                    if physical:
                        witnesses.append((atom.left, atom.right))
                    else:
                        band_reads.update(atom.moving)
            return earliest, window, tuple(witnesses), band_reads

    def _assertion_sides(self, left, right):
        """The sides of the band of an assertion whose two sides move (`_assertion_contact`), each
        (its width now, its node): the floor width, and each operand times the factor and times its
        negative; None where one side holds and the factor is below one."""
        comparisons = self.plan.units.comparisons
        # If just one operand moves, each signed edge is monotone in that operand for a factor < 1.
        if comparisons.factor < 1 and (not self.moving_reads(left) or not self.moving_reads(right)):
            return None
        fixed, floor, scaled, _, _ = self._edges(left, right)
        sides = [(fixed, floor)]
        for operand, signed in zip((left, right), scaled, strict=True):
            value = float(self.path_side(operand, self.run.now))
            sides += [(factor * value, side) for factor, side in signed]
        return sides

    def _assertion_choice(self, left, op, right, start):
        """Which sides of the band of an assertion its search follows from now (`_assertion_contact`),
        where `start` is its difference now: the widest side now, and for each edge of the band whether
        the difference is within it, so that that side alone follows the edge; None where the band has
        no such sides (`_assertion_sides`)."""
        sides = self._assertion_sides(left, right)
        if sides is None:
            return None
        largest = max(range(len(sides)), key=lambda k: sides[k][0])
        return largest, tuple(
            (start if edge == 'high' else -start) <= sides[largest][0] for edge in _EDGES[op]
        )

    def _assertion_contact(self, left, op, right, moving, now, until, start, choice, early=None):
        """Watch the logical edge. With two moving operands the band can turn while their
        difference stays constant. Its width is the maximum of five affine sides: the floor
        width and the two signs of each operand times the factor. For a gap within an edge,
        one side that covers it is enough until that side ceases to do so. For a gap outside
        the edge, any side can admit it (`choice`, `_assertion_choice`). A change schedules a fresh
        read of the whole assertion. `early`: as for `_contact`, of each of its searches."""
        if choice is None:
            return self._contact(left, op, right, moving, now, until, start, early=early)
        _, _, _, gap, opposite = self._edges(left, right)
        sides = self._assertion_sides(left, right)
        largest, inside = choice
        first = None
        for edge, covered in zip(_EDGES[op], inside, strict=True):
            distance, residual = (start, gap) if edge == 'high' else (-start, opposite)
            for width, side in [sides[largest]] if covered else sides:
                limit = min(until, first) if first is not None else until
                at = self._contact(
                    residual, 'le', side, moving, now, limit, distance - width, zero_band=True, early=early
                )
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
            formula = self._formula(node.name)
            if formula is not None:
                return (yield self._reachable(formula, assertion))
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
        through = run.clock.reach(end)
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
        if self.next_contact() > self.run.clock.reach(t):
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
            try:
                end = self.side(left, until) - self.side(right, until)
            except failures.UNREAD:
                # The sides have no value at the end of the window: the search ends where they have
                # none from (`locate.first_change`), or at a change before it.
                return switch_time(pair, reader, now, until, units, outgoing)
            if start == end:
                return None
            exact, _ = self._exact_root(left, right, moving, now)
            if exact is None:
                exact = Line.through(now, start, until, end).root()
            return switch_time(pair, reader, now, until, units, outgoing, accepted=(start, end), exact=exact)
        start = self.side(left, now) - self.side(right, now)
        op = {-1: 'ge', 0: 'eq', 1: 'le'}[outgoing]
        return self._contact(left, op, right, moving, now, until, start, outgoing=outgoing)

    def _contact(
        self,
        left,
        op,
        right,
        moving,
        now,
        until,
        start,
        outgoing=None,
        physical=False,
        *,
        zero_band=False,
        early=None,
    ):
        """The first time in (now, until] at which a comparison of values on curves can change its
        answer, read within its band, or None: step by step, each piece of a step skipped, decided by
        its ends, or halved (see the module). `start` is its difference now. The search reads a side
        one time at a time, and asks a way one time (`_Asked`). `early`: a dict, which the search lowers
        to the earliest time at which a search of the comparison from a later origin, in a window that
        ends no later, can place a change at each edge of its band (`_EDGES`, `locate.first_change`,
        `_Atom.early`), and, by (STRETCH, edge), where a search that starts now moves away from the
        edge from now on, the end of the stretch at now on which only a search from a later origin
        before that end can place one (`_Atom.stretch`). A search that starts later (from an exit, past
        the horizon) bounds the edge to its start there."""
        asked = _Asked(self.side)
        value = asked.value
        # Search the modeled interval first. Only a contact still missing there
        # needs the incoming continuation through the horizon's coincidence band.
        horizon = self.plan.horizon
        if now < horizon < until:
            at = self._search(
                left, op, right, moving, now, horizon, start, outgoing, physical, zero_band, asked, early
            )
            if at is not None:
                return at
            try:
                start = value(left, horizon) - value(right, horizon)
            except failures.UNREAD:
                # The sides have no value at the horizon: the search ends at the first time at which
                # they have none (`locate.first_change`, placed `OUTSIDE`).

                def valued(t):
                    try:
                        value(left, t), value(right, t)
                    except failures.UNREAD:
                        return -1.0
                    return 1.0

                return first_change(valued, now, horizon, place=OUTSIDE, accepted=(1.0, -1.0))
            now = horizon
        return self._search(
            left, op, right, moving, now, until, start, outgoing, physical, zero_band, asked, early
        )

    def _search(
        self, left, op, right, moving, now, until, start, outgoing, physical, zero_band, asked, early
    ):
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

        bands = {}

        def operands(t):
            # The band of the operands at t, within which a root ends its search (`within`).
            if t not in bands:
                bands[t] = float(comparisons.gap_band(left, right, value(left, t), value(right, t))[1])
            return bands[t]

        def widen(s, e):
            # A physical root is within ROOT_TOLERANCE of a change of the sign of the read, for each of two
            # searches, or where the read is within the band of the operands, which moves over the piece
            # by at most what it moves between its ends (`locate._root`; the walk bounds an edge so).
            low, high = operands(s), operands(e)
            return 2 * ROOT_TOLERANCE * (1 + max(abs(s), abs(e))), max(low, high) + abs(high - low)

        placed = None if early is None else {}
        later = None if early is None else early.steps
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
            early=placed,
            later=later,
            widen=widen if physical else None,
        )
        if early is not None:
            later.append(
                partial(
                    _placed, early, placed, tuple(zip(before, edges, strict=True)), now, now == self.run.now
                )
            )
        # A change just after now is read at the first time that the run tells apart from now, past the
        # window of now: what is due in that window is due at now (`moment.Clock`).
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
                found += dense.line(weight * on_line(level, rate, since, s), weight * rate, e - s)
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
                entries=lambda keyed: self._selected(keyed, t),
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

    def _exact_root(self, left, right, moving, now, sides=None):
        """The root of a comparison whose only moving read is the time (`t`, `since(e)` or
        `elapsed(x)` against what holds), which the clock gives exactly (`moment.Clock`): the sides
        are affine in the time, so their difference at now and an hour later, in exact arithmetic,
        gives the time at which it is zero; so `since(e) >= 0.2 h` after a start at 0.1 h changes at
        0.3 h, as `t >= 0.3 h` does. Or the root of one store on its line against what holds, the
        line's start plus its distance over its rate. (The root, whether it is exact), or (None,
        False) for any other comparison. Of an exact root, what it read of the sides joins `sides`,
        where it is a list: the sides in exact arithmetic come from it (`_exact_sides`).

        An exact root is the same from each origin, and no window of a search moves it (`_Atom`,
        `_of_the_moment`): the root of the time where exact arithmetic gives the difference whole,
        a t + b, as it is then -b/a whatever now is (a square root gives a float, which rounds where
        now is); and the root of a store, which is a function of the line of the store and of what
        holds."""
        run, ways = self.run, self.run.ways
        if moving == {'t'}:
            clock = run.clock

            read = lambda name: run.value(name, now)  # noqa: E731 (what holds, now)
            try:
                begin = clock.exact(now)
                values = [clock.value(side, read, t) for t in (begin, begin + 1) for side in (left, right)]
                start = values[0] - values[1]
                slope = values[2] - values[3] - start
                if slope == 0:
                    return None, False
                root = Line(begin, start, slope).root()
                exact = not isinstance(root, float)  # a float read rounds where now is
                if exact and sides is not None:
                    sides.append(('time', begin, values))
                return float(root), exact
            except failures.UNREAD:
                return None, False  # sides that exact arithmetic does not read: the line's root
        for side, other in ((left, right), (right, left)):
            if not isinstance(side, nodes.Ref) or moving != {side.name}:
                continue
            line = ways.linear(side.name) if side.name in ways.set_of else None
            if line is not None and line[1] != 0:
                value, slope, since = line
                held = float(self.side(other, now))
                if sides is not None:
                    sides.append(('store', side is left, line, held))
                return Line(since, value, slope).root(held), True
        return None, False

    def _keyed(self, *parts):
        """The keyed reads that the nodes read through formulas that are no rates (`Plan.keyed_reads`) whose
        key or the key of a member moves between moments, or whose where reads what does, with the
        comparisons of their keys and the switches of their where (`region.key_surfaces`, the one place
        that says which keys a read can cross): {name: (the pairs (key, the key of a member), the
        switches, the read of resolved entries)}. Found one time, until what it read changes (`kept`): a
        caller does not change it."""
        return self.kept.get(('keyed', parts), lambda facts: self._keyed_of(parts, facts), _names_of(parts))

    def _keyed_of(self, parts, facts):
        plan = self.plan
        names = set()
        for part in parts:
            names |= plan.keyed_reads(part)
        if not names:
            return {}
        return key_surfaces(
            plan, names, lambda node: bool(self._moving_reads((node,), True, facts)), _Formulas(plan)
        )

    @staticmethod
    def _key_atoms(keyed):
        """The comparisons of the keys of the keyed reads `keyed` (`_keyed`), each once, in their order:
        each key of a read against the key of each member, `>=`, which a read compares with their band
        (docs/language/numerics.md, "The band rule"), so the answer changes where the key enters the band
        of the member's key from below and where it leaves it below; and each switch of a where, `==`,
        whose answer changes at each edge of its band, as a test of the where can."""
        found = {}
        for pairs, guards, _ in keyed.values():
            for a, b in pairs:
                found.setdefault((a, 'ge', b, True), None)
            for a, b in guards:
                found.setdefault((a, 'eq', b, True), None)
        return tuple(found)

    def _held(self, keyed):
        """The entries that the keyed reads `keyed` (`_keyed`) select now, as a formula that is no rate
        reads them (with their band), for a prediction to hold (`Run.holding`): {name: the engine name of
        the entry, or None below its first key}; None where there is none. A read that cannot be read now
        is not held: the condition fails where it reads it."""
        if not keyed:
            return None
        run, plan = self.run, self.plan
        now = run.now
        found = {}
        for name, (_, _, entries) in keyed.items():
            try:
                place = selected(entries, lambda each: run.value(each, now), plan.units, now)
            except (SimulationError, ExpressionError, ArithmeticError):
                continue
            found[name] = None if place is None else entries.names[place]
        return found

    def _selected(self, keyed, t):
        """The engine names of the entries whose form a keyed read takes in a side read at time t
        (`_weights`, `_form`): the entry that a prediction holds (`Run.holding`), else the one that it
        selects at t, as a formula that is no rate reads it; it fails below its first key, as the read
        does there. None for a read of no resolved entries (`collections.resolved`)."""
        run, plan = self.run, self.plan
        held = run.held_entries
        if held is not None and keyed.name in held:
            entry = held[keyed.name]
        else:
            entries = resolved(keyed, plan)
            if entries is None:
                return None
            value = lambda name: run.value(name, t)  # noqa: E731 (a read at t)
            place = selected(entries, value, plan.units, t)
            if place is None:
                raise none_selected(entries, value, plan.units, t)
            entry = entries.names[place]
        if entry is None:
            raise none_selected(keyed, lambda name: run.value(name, t), plan.units, t)
        return [entry]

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

    def _giving(self, name):
        """The id of the set that moves a read (`moving_reads`), by what the read is, not by its
        spelling: a store's set, a rate's flow's set, or the set of the declared solver of a result
        (its own unknown, or a stored number that it determines); None for the time. A prediction that
        is made reads the set (`Ways.note`)."""
        ways = self.run.ways
        key = ways.set_of.get(name)
        if key is None:
            key = ways.result_of.get(name)
        if key is None:
            key = ways.set_of.get(name.rsplit('.', 1)[0])
        if key is not None and ways.noting is not None:
            ways.note(key)
        return key

    def _giver(self, name):
        """The instance that moves a read (`_giving`), or None for the time."""
        key = self._giving(name)
        return None if key is None else self.run.ways.sets[key][1]

    def _window(self, moving):
        """The time until which the trajectories of the moving reads hold: the next moment that the
        run knows, or the next event of an instance that moves one of them. It is the window of the
        search of the moment (`_of_the_moment`), as a run that makes each prediction at each moment
        searches: an event of another set of the instance ends it too."""
        until = self.run.limit
        for name in moving:
            instance = None if name == 't' else self._giver(name)
            if instance is not None:
                until = min(until, instance.peek())
        return until

    def _kept_window(self, moving):
        """The window of the search of a prediction that the run keeps (`_predicted`): the time until
        which the trajectories of the moving reads hold whatever the moments before it do, which do not
        end a step that they leave as it is (`Way.stands`): the next event of the instance that can
        change what a set that moves one of them gives (`Way.peek_of`: not an event of another set of
        the instance), the band of the next time at which a keyed read by the time changes (no write
        marks that change), or the band of the horizon. A moment that changes what the prediction read
        makes it again (`_kept_forecast`)."""
        run = self.run
        until = run.clock.reach(self.plan.horizon)
        keys = run.key_times()
        after = bisect_right(keys, run.now)
        if after < len(keys):
            until = min(until, run.clock.reach(keys[after]))
        sets = run.ways.sets
        for name in moving:
            key = None if name == 't' else self._giving(name)
            instance = None if key is None else sets[key][1]
            if instance is not None:
                until = min(until, instance.peek_of(key))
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


class _Formulas:
    """The nodes of the formulas of a plan by their names, for the switches of the where of a keyed read
    (`integrate.surfaces_of`, `Triggers._keyed`)."""

    __slots__ = ('plan',)

    def __init__(self, plan):
        self.plan = plan

    def __contains__(self, name):
        value = self.plan.values.get(name)
        return value is not None and value.kind == FORMULA and value.node is not None

    def __getitem__(self, name):
        if name not in self:
            raise KeyError(name)
        return self.plan.values[name].node


def _names_of(parts):
    """The names that the nodes `parts` name, read where a kept finding about them is made
    (`kept.Kept.get`): the finish of an occurrence that owns one drops the finding."""
    return (name for part in parts for name in nodes.names(part))


def _affine(node, moving, plan, still=None):
    """Whether a node is affine in the moving names that it reads: whether it has a linear form
    (`_form`) through its formulas and through every entry of a sum of resolved entries (not only
    those that its where keeps now), or what each member of a read of members that change in a run
    projects now, where no where keeps them; and through every entry that a keyed read can select
    (`collections.resolved`), whichever a prediction holds (`Triggers._held`)."""

    def members(reduction):
        if reduction.dynamic and reduction.keep is None:
            return [plan.project(point, reduction.steps) for point in plan.members(reduction.source)]
        return reduction.names

    def entries(keyed):
        found = resolved(keyed, plan)
        return None if found is None else found.names

    try:
        _form(node, moving, plan, members, still=still, entries=entries)
    except forms.Nonlinear:
        return False
    return True


def _form(node, moving, plan, members, followed=None, number=None, still=None, entries=None):
    """The linear form of a side of a comparison in the names that move between moments and the time
    (`core/linear.py`): {name: (weight, weight)}, or `forms.Nonlinear`. What the engine settles on
    top: a part that reads nothing that moves, through formulas, the fields of rates and what the
    members of its dynamic reads project now (`Plan.reads_none_of`, as `Triggers.moving_reads` reads
    them), counts nothing; a moving name or the time counts itself; a formula or a rate counts what
    its definition counts, folded in its place (where `followed(name)`); a sum of members counts what
    the members that `members(reduction)` names count (None for none that it can name), a keyed read
    counts what the entries that `entries(read)` names count (each of them, as a sum of them, for whether
    the node is affine; the entry that it selects, for its weights; None for none that it can name), and
    a count, a least or a greatest value of what moves is none. `number(part)` reads a factor or a divisor that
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
            if reduction.op == 'sum':
                summed = members(reduction)
            elif reduction.selects and entries is not None:
                summed = entries(reduction)
            else:
                summed = None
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


_EXIT = _Atom._fields.index('exit')
_LAST_DEFAULTS = tuple(_Atom._field_defaults[name] for name in _Atom._fields[_EXIT:])


def _last_fields(atom):
    """The fields `exit`, `exact`, `early`, `width` and `stretch` of a comparison that a checkpoint saves
    (`Triggers.saved`): up to the last one that is not its default, so that a comparison with none
    of them is the data that it was before it had them."""
    fields = list(atom[_EXIT:])
    while fields and fields[-1] == _LAST_DEFAULTS[len(fields) - 1]:
        fields.pop()
    return tuple(fields)


def _exact_sides(sides):
    """The two sides of a comparison whose root is exact, from what the root read of them (`_ratios`),
    each as (its value at 0 h, its rate), in exact arithmetic."""
    (at, at_d), *found = _ratios(sides)
    at = Fraction(at, at_d)
    return tuple((Fraction(*value) - Fraction(*rate) * at, Fraction(*rate)) for value, rate in found)


def _band_entry(sides, sign, factor, floor, after, until):
    """The float of the entry of a line whose root is exact into its band (`Triggers._line_entry`;
    `sides`, what the root read of its sides), at least `after` and at most `until`; None where the
    distance of its difference to zero (its difference times `sign`) comes to no line of its band. The
    entry in exact arithmetic is the earliest time at which that distance meets one of the five lines
    of the band, in the order of `Triggers._entry_lines`: the floor (`factor` times `floor`), and
    `factor` times each side and its negative. The numbers are ratios of integers (`_ratios`), and so
    is each sum, product and quotient: the float of the entry is the float of the ratio of two
    integers, which rounds it to the nearest, as the float of a `Fraction` does. The factor and the
    floor are the decimals that write them (`Fraction(str(x))`), as the comparison band reads them."""
    (a, ad), left, right = _ratios(sides)
    (l0, l0d), (l1, l1d) = left
    (r0, r0d), (r1, r1d) = right
    d0, d0d = sign * (l0 * r0d - r0 * l0d), l0d * r0d
    d1, d1d = sign * (l1 * r1d - r1 * l1d), l1d * r1d
    f, fd = Fraction(str(factor)).as_integer_ratio()
    first = None
    for line in range(5):
        if not line:
            g, gd = Fraction(str(floor)).as_integer_ratio()
            (p0, p0d), (p1, p1d) = (f * g, fd * gd), (0, 1)
        else:
            (x0, x0d), (x1, x1d) = left if line <= 2 else right
            scale = f if line % 2 else -f
            (p0, p0d), (p1, p1d) = (scale * x0, fd * x0d), (scale * x1, fd * x1d)
        rate = d1 * p1d - p1 * d1d  # the rate of the distance less that of the line, times d1d p1d
        if rate >= 0:
            continue
        # The time from the time of the sides at which the distance meets the line: (p0 - d0) / (d1 - p1).
        time = ((d0 * p0d - p0 * d0d) * d1d * p1d, p0d * d0d * -rate)
        if first is None or time[0] * first[1] < first[0] * time[1]:
            first = time
    if first is None:
        return None
    n, q = first
    return min(max((a * q + n * ad) / (ad * q), after), until)


def _ratios(sides):
    """Of a line whose root is exact, what the root read of its sides (`Triggers._exact_root`): the time
    at which it reads them, and each side as (its value then, its rate), each number exact, as a ratio
    of two integers (its numerator, its denominator above zero) that no division reduces. Of the time,
    the sides then and an hour later (`Clock.value`); of one store on its line, its line from its time
    (`Ways.linear`), and the other side what holds, each float as its binary value."""
    if sides[0] == 'time':
        _, begin, values = sides
        (a, b), (c, d), (e, f), (g, h) = (value.as_integer_ratio() for value in values)
        return begin.as_integer_ratio(), ((a, b), (e * b - a * f, f * b)), ((c, d), (g * d - c * h, h * d))
    _, on_left, line, held = sides
    value, slope, since = (number.as_integer_ratio() for number in line)
    moves, held = (value, slope), (held.as_integer_ratio(), (0, 1))
    return (since, moves, held) if on_left else (since, held, moves)


def _lower_edges(early, names, time):
    """Lower the bound of each edge `names` of a comparison in `early` to `time` (`_Atom.early`)."""
    for name in names:
        early[name] = min(early.get(name, math.inf), time)


def _placed(early, placed, edges, start, first):
    """The last step of the bound of a search that starts at `start` (`Triggers._search`): each edge
    of the comparison (`edges`: (its name, its `locate.Edge`)) is lowered to what the walk bounds
    (`placed`), and the stretch at the origin that the walk found is kept (`STRETCH`) where the search
    starts at the time of the run (`first`)."""
    for name, edge in edges:
        early[name] = min(early.get(name, math.inf), placed.get(edge, math.inf), placed.get(None, math.inf))
        stretch = placed.get((STRETCH, edge))
        if stretch is not None and first:
            # A later origin is a later moment: past the stretch, a search from it places none there.
            early[STRETCH, name] = max(early.get((STRETCH, name), -math.inf), stretch)
        elif stretch is not None:
            early[name] = min(early[name], start)


def _bound(early, leaving, op, linear, exact, cut, root):
    """The bound of a comparison on a line or a curve (`Triggers._found`), once the steps of its search
    are done (`_Bound`): its fields `early`, `width` and `stretch` (`_Atom`). `leaving`: the bound of
    its exit from its band, `early`: of its root and of its entry; `cut`: a line within its band whose
    root is not past its exit, and `root`, the root of its line. An exit at an edge at which the answer
    changes is a contact; an exit at another edge is where the search of the root and of the entry
    starts, and only a root past it is one. A line that leaves its band at one edge moves away from the
    other, so the bound of the edges at which the answer changes holds alone past an exit at another
    edge (locate, "Two searches of one change"); of a curve, only the bound of each edge. A search from
    a later origin finds the root of a line that is cut past its own exit, where it can be, unless an
    exact root comes before each exit that it can find."""
    changing = _earliest(leaving, _EDGES[op])
    either = _earliest(leaving)
    bound = either
    if linear:
        bound = changing
        if cut:
            bound = changing if exact and root < either else either
    return {'early': min(bound, _earliest(early)), 'width': early.width, 'stretch': _stretch(leaving, early)}


def _asserted_bound(early):
    """The bound of a comparison of an assertion (`Triggers._found`), once the steps of its search are
    done (`_Bound`): its fields `early` and `stretch` (`_Atom`)."""
    return {'early': _earliest(early), 'stretch': _stretch(early)}


def _earliest(early, names=None):
    """The earliest time of a bound of the changes of a comparison (`Triggers._contact`, `early`): of
    its edges `names`, or of each."""
    return min((time for name, time in early.items() if name in (names or _EDGE_NAMES)), default=math.inf)


def _stretch(*found):
    """The end of the latest stretch at the origin in the bounds `found` of the changes of a comparison
    (`Triggers._contact`, `early`, `locate.STRETCH`), or minus infinity."""
    return max(
        (time for early in found for name, time in early.items() if isinstance(name, tuple)),
        default=-math.inf,
    )


def _until(gated, cut):
    """What a prediction gives the run (`Triggers._gated`) up to the time `cut`: its contact with its
    witnesses and the moving reads of a band entry where its contact is up to `cut`, else none; and
    the end of its window."""
    if gated[0] <= cut:
        return gated
    return math.inf, gated[1], (), set()


def _agree(one, other, end, tolerance):
    """Whether two times that two searches of one window found agree (`Triggers._same_forecast`):
    both none, within `tolerance` of each other, or one of them none and the other at the end of the
    window, within `tolerance`."""
    if one is None and other is None:
        return True
    if one is None or other is None:
        return end - (other if one is None else one) <= tolerance
    return abs(one - other) <= tolerance


def _known(value):
    """A value that a condition can read: an `Unavailable` one raises its reason (D7)."""
    if isinstance(value, Unavailable):
        raise ExpressionError(value.reason)
    return value
