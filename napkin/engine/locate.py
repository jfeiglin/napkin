"""Where a surface of a run changes inside a step: one locator, `first_change`, with the rule of the band
(docs/language/numerics.md, "The band rule" and "Where a change is placed"). Every root search, halving
and closed-form crossing of the engine is here (tests/architecture/test_locate.py).

A surface is a value g(t) whose side a way reads: a stock against its bound or against the level at which
it is held (`allocation.StockFaces`, `bound_crossings`), the two sides of a switch inside a rate
(`continuous.integrate.switch_time`, `timeline.sparse`), of a trigger's comparison (`timeline.triggers`)
or of a held comparison (`integrate.exits_of_held_comparisons`), the entry that a keyed read selects
(`Sparse._switch`), the amount of an occurrence against its allowance (`timeline.occurrences`), and,
after the run, a recorded yes/no or text between the points of its fit (`record._switches`).
`first_change` gives the first time in a step (start, end] at which g passes an edge (`Edge`) that the
step watches.

**The band rule** (`rule`). A step holds one side of its surface, g > 0 (`held=1`, or -1 for g < 0), or
its band, |g| <= band (`held=0`). In the sign of the side that it holds:

- a step that starts on its side, g > 0, watches the arrival at the surface, g <= 0;
- a step that starts on the band, at the surface or past it (-band <= g <= 0), makes no event at its
  start. Its event is the first exit from the band past the surface (g < -band) or, after an exit from
  the band on its own side (g > band), the first arrival at the surface;
- a step that starts past the band on the far side (g < -band: a moment that groups a switch holds its
  far side from up to the crossing tolerance before its time) watches the same edges, with the far
  edge one band beyond its start;
- a step that holds the band watches its exits, g < -band and g > band; one that starts outside the
  band, the same, with the edge on that side one band beyond its start.

**How a change is found**, from the most exact form that the caller gives:

- `exact`: a time that the caller knows (the clock of a switch on the time alone); or g in closed form,
  a line (`Line`: the time of a level is the line's start plus the distance over its rate, or the
  secant of its two ends) or the cubic of a row of a Radau step (`Cubic`: split at its extrema, its
  sign decided in exact arithmetic near zero, so a tangency counts and a miss narrower than the
  rounding of its evaluation does not);
- `motion`: a bound on how g moves over each piece of the step (`dense.Motion`), for a certified walk:
  a piece whose edges are farther than g can move is skipped, a piece on which the rate of g keeps its
  sign is decided by its ends, and any other piece is halved, to `PREDICTION_HALVINGS` halvings;
- neither: the ends of the step decide; the caller reads g at times close enough (`loop.reads`).

**How a change is placed**, once an edge is bracketed (`place`):

- `ROOT`: the root of g, by Brent's method to ROOT_TOLERANCE, absolute and relative (`_root`), then by
  halving to adjacent instants where the band of the operands asks for it (`within`);
- `OUTSIDE`: the first instant past the edge, by halving (`_outside`); the exits of the band rule;
- `CROSSING`: to within the crossing tolerance of the run, the first time read past the edge
  (`_crossing`): a trigger's comparison, a keyed read, a recorded yes/no or text;
- a function `(edge, s, e, speed)`: the caller's own placement, which locates again with this module.

**Two searches of one change.** A search reads g at the times at which it samples and halves, and those
times depend on where it starts and where its window ends. Where g is read within the rounding of its
values, the read does not tell its sign: two searches of the same reads can place one change apart by
the width of that stretch, the rounding of the read over the slope of g, which no tolerance of a
placement bounds (`spread`). So the certified walk tells, for each edge, the earliest time at which a
search of the same reads from a later start, in a window that ends no later, can place a change there
(`first_change`, `early`). It tells it over the pieces that it walks, up to the end of the piece of the
change that it gives: an edge has no bound of its own past there, so a caller takes the bound of one
edge alone only where g cannot come back to that edge past that change. The walk's own model of a
read is the bound of its pieces: on a piece, each read of g is within `read` of the form of g, whose
value at the start is the value of the walk there (`read` is twice the margin of what the run reads
and the roundoff of the terms, `DIFFERENCE_ROUNDOFF`); the rate of the form is within `spread` of its
rate at the start; and an edge moves by at most what it moves between the ends of the piece. In the
sign of an edge, where a read is past it at a distance of zero or more:

- a skipped piece lowers no bound: each read there is within `reach` of the form at the start, which
  is farther than that from each edge, so each read is short of each edge;
- on a piece that its ends decide with no change at an edge, g is monotone, so each read inside is
  short of the edge where the form at the start and the read at the end (that is within `read` of the
  form) are both short of it by more than `read` and what the edge moves. Else, where the form comes
  toward the edge at least at `slope` over the piece, a read past the edge is near the end: at most
  `spread(0, d + 2 read + moved, slope)` before it, where d is how far the read at the end is past the
  edge (below zero: short of it), and not before the start of the piece. Where the form moves away
  from the edge at least at `slope`, on the first piece of a crossing, a read past the edge is at most
  `spread(0, d + read + moved, slope)` after the start, where d is how far the form at the start is
  past the edge: a search from a later start past there places no change on the piece, and one from
  a start before there can (`STRETCH`). Else the piece bounds the edge to its start;
- where the walk places a change at an edge on a monotone piece, by halving to the crossing tolerance
  (`_crossing`), the time one tolerance before the placement is short of the edge. The form rises
  toward the edge at least at `slope` (the rate at the start less `spread`), so each read past the
  edge is at most `spread(tolerance, 2 read + moved, slope)` before the placement, and not before the
  start of the piece. On a piece on which g can turn (one that the crossing tolerance cuts), the piece
  bounds the edge to its start.

Another search reads the same g and places a crossing only where its read is past an edge
(`_crossing`). Each read before the first piece that bounds the edge is short of it, so the search
places none before the bound of the edge.

**A root** is a placement of the caller's own that gives its tolerance and the band of the operands
over a piece (`widen`). A search places a root within ROOT_TOLERANCE of a change of the sign of the
read, or where the read is within the band of the operands (`_root`, `within`). The second can be
before the first read past the edge, on a piece of that search that starts before the piece of this
walk. So the bound of a root takes the band too:

- a piece on which a read can be past the edge or within its band bounds the edge to the start of the
  piece less the tolerance: a change of the sign of a read is on the piece or after it, and so is a
  read within the band, where the pieces before are clear of the band (below). Where the form is
  monotone and comes toward the edge at least at `slope`, the piece bounds the edge to the later of
  that and where the form can come within the band, `read` and what the edge moves of the edge, less
  the tolerance: `spread(tolerance, d + 2 read + moved + band, slope)` before the end of the piece,
  where d is how far past the edge the read at the end is, or before the root that the walk places
  there, where d is how far from the edge the read at the root is;
- the first time that a piece bounds a root of an edge so, each piece that the walk passed before it
  must keep each read short of the edge by more than the band of the operands over that piece. Where
  one does not, the first such piece bounds the edge to its start;
- a placement that gives no bound (`ROOT`, `OUTSIDE`, a function with no `widen`) bounds nothing.

So a root of another search comes no earlier than the bound of its edge: each read past the edge or
within its band is on a piece that bounds the edge, or after the first such piece. A search that is no
walk (the ends decide) bounds nothing.

**A settle** (`settles`). The walk places a change at the end of a piece where its read is within the
roundoff of zero and nearer to zero than the form at the start: a store that empties at a step's
end. Another search settles only at the end of a piece of its own where its read is within its own
roundoff: `DIFFERENCE_ROUNDOFF` of the terms at the start of its piece. These are the sum of the terms
of g there, which is at most the size of the piece of this walk there and what it can grow over that
piece (`dense.Motion`); the value of g there, at most the value of the walk at the start of that piece,
its `reach`, and `read`; its offset, at most the offset of the walk and `read`; and the levels of its
edges, at most those of the walk there and what they move. The walk keeps the largest of each over the
pieces up to each piece, and `DIFFERENCE_ROUNDOFF` more for the rounding of their sum (`grow`): so it
bounds that roundoff. Then, by None for each edge:

- a piece on which each read is farther from zero than that roundoff bounds nothing;
- the first piece on which a read can be within it bounds a settle to its start: no read before it is
  within that roundoff. Where the form comes toward zero at least at `slope` over the piece, it bounds a
  settle to where the form can come within that roundoff and `read` of zero:
  `spread(0, d + read + roundoff, slope)` before the end of the piece, or before the change that the
  walk gives on it, where d is how far past zero the form can be there. Where that is at or after
  that end, the piece bounds nothing, and the next piece is the first.

The piece of the walk's own settle is such a piece, and it bounds its edges as a piece with no change.

**Where g has no value.** A search reads g at times ahead of the run. A read of g that has no value
(`failures.UNREAD`: an argument outside the domain of a function, a keyed read that selects no member)
at a time past the start of the search is the end of what the search sees, as the rates that have no
value end a step of the solver (`loop.accept_step`). The search finds the first time at which g has no
value, by halving from the last time at which it read a value to adjacent representable times
(`_Sight.edge`), and searches again up to the time before it. It gives the first change there, and else
the first time at which g has no value. So the step of the caller ends there or before, the run arrives
there, and the next read of g there stops the run with the kind `evaluation`, at a time that the run
reached. A read of g that has no value at the start of the search raises: the run stands there. A
search that meets such a time bounds nothing for another search (`early`).

`first_change` with `held=None` and no edges is the root of g between two times that bracket it
(`crossing_time`). Also here: `bound_crossings`, the first changes of the rows of a Radau step at their
faces; `inverse_level`, the representable level nearest the root of a residual of one store, and
`next_to_root`, the level next to that root on the side that the run reached.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from fractions import Fraction
from functools import partial
from itertools import pairwise

import numpy as np
from scipy.optimize import brentq

from ..core.errors import digits
from .continuous.dense import is_step
from .failures import UNREAD, SimulationError
from .numerics import (
    ARRIVAL_ROOT_ITERATIONS,
    ARRIVAL_ROOT_TOLERANCE,
    CUBIC_ROUNDOFF,
    DIFFERENCE_ROUNDOFF,
    ENCLOSURE_WIDENING,
    PREDICTION_HALVINGS,
    ROOT_TOLERANCE,
    SHORT_ROOT_TOLERANCE,
    SIGNED_LEAST,
    TURN_ROUNDOFF,
)

# How a change is placed (see the module).
ROOT, OUTSIDE, CROSSING = 'root', 'outside', 'crossing'
# The key (STRETCH, edge) of `early` (`first_change`): the end of the stretch at the start of the walk in
# which a search from a later start before that end can place a crossing at the edge, and one from a
# start past it cannot (see the module, "Two searches of one change").
STRETCH = 'stretch'
# What a change is: an arrival at a level (`>=`), or an exit strictly past it (`>`).
ARRIVAL, EXIT = 'arrival', 'exit'


@dataclass(frozen=True)
class Edge:
    """A level that a surface passes when `sign * (g - level)` is at least zero (an arrival) or above
    zero (an exit). The level is a number or a function of the time (a band that moves with what it
    compares). `place` overrides the placement of the search (an exit of the band rule is placed
    `OUTSIDE`), and `then` holds the edges that the step watches after this one: the edges of the band
    rule after an exit from the band on the step's own side."""

    level: object = 0.0
    sign: int = -1
    kind: str = ARRIVAL
    place: str | None = None
    then: tuple = field(default=(), compare=False)

    def at(self, t):
        return self.level(t) if callable(self.level) else self.level

    def past(self, value, t):
        """Whether a value of the surface at time t is past the edge."""
        distance = self.sign * (value - self.at(t))
        return distance > 0 if self.kind == EXIT else distance >= 0


def spread(tolerance, roundoff, slope):
    """How far before the change that one search placed another search of the same reads can place it
    (see the module, "Two searches of one change"): the tolerance of its placement, and the width over
    which the rounding of the read hides the sign of a difference that moves at least at `slope`:
    `roundoff`, the most by which the read can miss the difference against its edge, over that slope.
    Unbounded where the slope is not above zero. The one home of that bound: the certified walk
    (`_Search.walk`) and the root of a line through two reads (`timeline.triggers`) take it."""
    if not slope > 0:
        return math.inf
    return tolerance + roundoff / slope


def _negated(band):
    return (lambda t: -band(t)) if callable(band) else -band


def rule(held, value, band, start_band=None):
    """The edges that a step watches by the band rule (see the module), from the value of its surface at
    its start in the sign of the side that it holds (`held=1`), or of its band (`held=0`). `band` is a
    number or a function of the time; `start_band`, its value at the start (by default `band`): an edge
    set by the start does not move."""
    start_band = band if start_band is None else start_band
    if held:
        if value > 0:
            return (Edge(0.0, -1, ARRIVAL),)
        far = _negated(band) if value >= -start_band else value - start_band
        inside = Edge(band, 1, EXIT, OUTSIDE, then=(Edge(0.0, -1, ARRIVAL),))
        return (Edge(far, -1, EXIT, OUTSIDE), inside)
    low = _negated(band) if value >= -start_band else value - start_band
    high = band if value <= start_band else value + start_band
    return (Edge(low, -1, EXIT, OUTSIDE), Edge(high, 1, EXIT, OUTSIDE))


@dataclass(frozen=True)
class Line:
    """A surface on a line: `value` at the time `at`, moving at `rate`; or through two points, `value`
    at `at` and `final` at `until` (`through`). `origin` is the level of the surface in the line's units:
    g = the line - origin. The values can be fractions (a clock in exact arithmetic)."""

    at: object
    value: object
    rate: object = None
    origin: object = 0
    until: object = None
    final: object = None

    @classmethod
    def through(cls, at, value, until, final):
        return cls(at, value, None, 0, until, final)

    def slope(self):
        return self.rate if self.rate is not None else self.final - self.value

    def __call__(self, t):
        """The value of the surface at time t: the line less its origin."""
        if self.rate is not None:
            return self.value + self.rate * (t - self.at) - self.origin
        return self.value + (self.final - self.value) * ((t - self.at) / (self.until - self.at)) - self.origin

    def root(self, level=0):
        """The time at which the line reaches a level, in its own units: the start plus the distance over
        the rate, or for a line through two points, their secant."""
        if self.rate is None:
            return self.at + (self.value - level) / (self.value - self.final) * (self.until - self.at)
        return self.at + (level - self.value) / self.rate


@dataclass(frozen=True)
class Cubic:
    """A row of a Radau step against a level: the row is `initial + c x + b x^2 + a x^3` in the fraction
    `x` of the step, from `start` to `end`; the surface is `direction * (row - level)`, past the level
    where it is positive (a face: an upper bound has direction 1). `last` is the accepted value of the
    surface at the end of the step, which takes precedence over the cubic there."""

    initial: float
    level: float
    direction: float
    c: float
    b: float
    a: float
    start: float
    end: float
    last: float | None = None


def first_change(
    g,
    start,
    end,
    motion=None,
    band=0.0,
    exact=None,
    *,
    held=1,
    edges=None,
    place=ROOT,
    side=None,
    accepted=None,
    within=None,
    speed=None,
    breaks=(),
    crossing=0.0,
    name='a surface',
    settles=False,
    early=None,
    later=None,
    widen=None,
):
    """The first change of the surface g on the step (start, end], or None (see the module).

    - `g`: the value of the surface at a time (a float); `held`: the side that the step holds (1: g > 0,
      -1: g < 0, 0: the band). `edges`, in that sign, replace those of the band rule (`rule`). `held=None`
      with no edges asks for the root of g in the step, where the caller knows its sign changes (`side`:
      the side that it leaves, if one; as `crossing_time`).
    - `motion`, with `breaks`: a function (s, e) -> `dense.Motion` of g over a piece inside one form, and
      the times inside the step at which a form changes, for the certified walk; `exact`: a known time,
      a `Line` or a `Cubic`.
    - `band`: a number or a function of the time. `place`: ROOT, OUTSIDE, CROSSING or a function
      `(edge, s, e, speed)`; `within(t, g)`: whether a root is close enough for the operands' band;
      `crossing`: the crossing tolerance, for CROSSING and for the shortest piece of the walk.
    - `accepted`: the values of g at start and end that the step accepted, which take precedence over g
      there; `speed`: a bound on the rate of g near its root (a monotone piece of the walk).
    - `name`: what the walk names when it cannot certify a piece (`contact_uncertified`); `settles`: a
      value that reaches zero at the end of a piece within its roundoff changes there (a store that
      empties at a step's end, whose sign there depends on the platform's arithmetic).
    - `early`: a dict, which the search lowers to the earliest time at which a search of the same g from
      a later start, in a window that ends no later, can place a change at each edge (see the module, "Two
      searches of one change"): by the edge, and by None for each edge (a settle, or a change at a
      crossing tolerance); the walk's own bound, and minus infinity for a search that is no walk. By
      (STRETCH, edge), the end of a stretch at the start of the walk on which only a search from a start
      before that end can place a crossing (`STRETCH`); `widen`: for a placement of the caller's own, a
      function (s, e) -> (its tolerance, the band of the operands over the piece (s, e): how far from its
      edge a read can be where a search places a root, beyond the roundoff of the read). `later`: a
      list, to which the search puts each step that lowers `early`, in its order, as a function of no
      arguments, and does not do it: the caller does the steps where it needs the bound. The steps do
      not change where the search places a change.

    A `Cubic` is located in the fraction of its step (`start` and `end` of the call are its own).

    An undefined read (`failures.UNREAD`) or a supplier with an invalid setting past `start`
    limits the search to the readable prefix. Return its first change if there is one, or
    the first unreadable time. A failure at `start` raises."""
    if isinstance(exact, Cubic):
        return _on_cubic(exact, band)
    if end <= start and not isinstance(exact, Line):
        return None
    sight = _Sight(g, start)
    sampled = {} if accepted is None else {start: accepted[0], end: accepted[1]}
    marked = None if later is None else len(later)

    def find(end, early, later):
        """The first change in (start, end], with g read by `sight` (see `first_change`)."""
        value = sight.value
        if held is None and edges is None:
            if isinstance(exact, Line):
                at = exact.root(exact.origin)
                return at if start < at <= end else None
            return _root(value, start, end, side=side, exact=exact, speed=speed, within=within, ends=sampled)
        sign = held if held in (1, -1) else 1
        leaves = held if side is None and edges is None and held else side

        def surface(t):
            """The surface in the sign of the side that the step holds, with the accepted samples at its
            ends."""
            found = sampled.get(t)
            return sign * (value(t) if found is None else found)

        width = band if callable(band) else None
        watched = edges
        if watched is None:
            first = sign * exact(start) if isinstance(exact, Line) else surface(start)
            watched = rule(held, first, band, width(start) if width else band)
            if (
                exact is not None
                and not isinstance(exact, Line)
                and watched[0].kind == ARRIVAL
                and start < exact <= end
            ):
                return exact  # the time that the caller knows, of a surface that the step holds
        if isinstance(exact, Line):
            return _on_line(exact, watched, sign, start, end)
        search = _Search(surface, value, sampled, place, leaves, within, crossing, name, settles, later)
        if motion is not None:
            return search.walk(start, end, watched, motion, breaks, early, widen)
        if early is not None:
            # The ends decide: nothing bounds where another search places one.
            search.lower(_lower, early, None, -math.inf)
        return search.ends(start, end, watched)

    try:
        return find(end, early, later)
    except _Unseen:
        pass
    # g has no value from a time past the start: the search sees up to the first such time.
    if later is not None:
        del later[marked:]
    if early is not None:
        # What the search lowered before it met that time bounds nothing: nothing bounds a search
        # that ends there.
        if later is None:
            _lower(early, None, -math.inf)
        else:
            later.append(partial(_lower, early, None, -math.inf))
    sampled.pop(end, None)
    while True:
        seen, blind = sight.edge()
        if seen <= start:
            return blind
        try:
            found = find(seen, None, None)
        except _Unseen:
            continue
        return blind if found is None else found


class _Unseen(Exception):
    """The signal of a read of g that has no value at a time past the start of a search (`_Sight`)."""


class _Sight:
    """What a search sees of g from `start` (`first_change`): each read of g once at each time, and the
    times past the start at which g has no value (`failures.UNREAD`), where a read gives `_Unseen`."""

    def __init__(self, g, start):
        self.g, self.start, self.read, self.unseen = g, start, {}, set()

    def value(self, t):
        """g as its form gives it, read once at each time; `_Unseen` past the start where it has no
        value. A read with no value at the start raises."""
        found = self.read.get(t)
        if found is None:
            if t in self.unseen:
                raise _Unseen
            try:
                found = self.read[t] = self.g(t)
                return found
            except SimulationError as problem:
                # A supplier can have a valid step up to its first invalid setting.
                # The run must reach that boundary before it can fail there.
                if problem.kind != 'bad_setting' or t <= self.start:
                    raise
            except UNREAD:
                if t <= self.start:
                    raise
            self.unseen.add(t)
            raise _Unseen
        return found

    def valued(self, t):
        """Whether g has a value at the time t."""
        try:
            self.value(t)
        except _Unseen:
            return False
        return True

    def edge(self):
        """(the last time at which g has a value, the first time past it at which it has none) before the
        first time read with none, by halving from the last time read with a value before it to
        adjacent representable times: as far as the halving can tell, g has a value at each time from
        the start to the first, and has none at the second."""
        high = min(self.unseen)
        low = max((t for t in self.read if t < high), default=self.start)
        while (mid := low + 0.5 * (high - low)) not in (low, high):
            if self.valued(mid):
                low = mid
            else:
                high = mid
        return low, high


def crossing_time(gap, start, end, *, accepted=None):
    """The root of gap between start and end, where its sign changes (`first_change` with `held=None`):
    the accepted samples at the ends take precedence over gap there."""
    return first_change(gap, start, end, held=None, accepted=accepted)


class _Search:
    """The search of one surface on a step: by its ends, or by the certified walk (see the module)."""

    def __init__(self, surface, value, sampled, place, side, within, crossing, name, settles, later=None):
        self.surface, self.value, self.sampled, self.place, self.side = surface, value, sampled, place, side
        self.within, self.crossing, self.name, self.settles = within, crossing, name, settles
        # What the walk keeps for `early`: the pieces that it passed with no change (`clear`), the edges
        # that it bounded (`lower_root`), the scale of the roundoff of another search (`grow`), and
        # whether a piece bounded a settle of another search (`apart`); and where the steps that make
        # them go (`lower`).
        self.passed, self.bounded, self.scale, self.apart_done = [], set(), [0.0, 0.0], False
        self.later = later

    def lower(self, step, *args):
        """A step of the bound of the walk (`early`): done now, or put on the list `later` of the caller
        (`first_change`) in its order. Only the steps of the bound read and change what the walk keeps
        for `early`, so the walk places each change where it places it with no bound."""
        if self.later is None:
            step(*args)
        else:
            self.later.append(partial(step, *args))

    def ends(self, start, end, edges):
        """The first change where the ends decide: an edge past at the end, placed inside the step. An
        exit on the step's own side cannot change it before the end: the next step watches what follows."""
        last = self.surface(end)
        found = [self.placed(edge, start, end) for edge in edges if not edge.then and edge.past(last, end)]
        found = [at for at in found if at is not None]
        return min(found, default=None)

    def placed(self, edge, s, e, speed=None):
        """The time of the change of one edge, which is past at e and not at s."""
        place = edge.place or self.place
        if callable(place):
            return place(edge, s, e, speed)
        if place == CROSSING:
            return _crossing(lambda t: edge.past(self.surface(t), t), s, e, self.crossing)
        if place == OUTSIDE:
            return first_true(lambda t: edge.past(self.surface(t), t), s, e)
        if callable(edge.level) or edge.level != 0:
            return _root(lambda t: self.surface(t) - edge.at(t), s, e, side=-edge.sign, within=self.within)
        return _root(self.value, s, e, side=self.side, speed=speed, within=self.within, ends=self.sampled)

    def walk(self, start, end, edges, motion, breaks, early=None, widen=None):
        """The certified walk over the pieces between the breaks: each piece skipped, decided by its ends,
        or halved. An edge with `then` is an exit on the step's own side: the walk goes on from it with
        the edges that follow. Where `early` is a dict, it lowers the earliest time at which a search of
        the same reads from a later start can place a change at each edge (see the module, "Two searches
        of one change", `bound`)."""
        points = [start, *(at for at in breaks if start < at < end), end]
        offset = self.surface(start) - motion(start, points[1]).value
        crossing = self.crossing
        halvings = [0]

        def first(s, e, edges):
            piece = motion(s, e)
            # The value at s is the form's sum and the parts that hold, which the read at the start
            # gives: within twice the margin of what the run reads, and the roundoff of each.
            at = piece.value + offset
            band = max(abs(edge.at(s)) for edge in edges)
            roundoff = DIFFERENCE_ROUNDOFF * (piece.size + abs(at) + abs(offset) + band)
            reach = piece.change * (1 + DIFFERENCE_ROUNDOFF) + 2 * piece.margin + roundoff
            read = 2 * piece.margin + roundoff
            near = [edge for edge in edges if abs(at - edge.at(s)) <= reach + abs(edge.at(e) - edge.at(s))]
            monotone = piece.spread == 0 or abs(piece.rate) > piece.spread
            settles = early is not None and self.settles
            if settles and (monotone or not near or e - s <= crossing):
                self.lower(self.grow, s, e, piece, at, reach, read, band, edges, offset)
            if not near:
                if early is not None:
                    self.lower(self.passed.append, (s, e, at, None, reach, read))
                    if settles:
                        self.lower(self.apart, early, s, e, piece, at, None, reach, read, e, None, monotone)
                return None  # every edge is farther than the surface can move here
            if monotone or e - s <= crossing:
                # Its rate keeps its sign (or the piece is within the crossing tolerance): its ends decide.
                last = self.surface(e)
                ended = last if monotone else None  # g is monotone between the form at s and this read
                if self.settles and abs(last) <= roundoff and abs(last) < abs(at):
                    # It reaches zero at the end of the piece within its roundoff, whose sign depends on
                    # the platform's arithmetic: a store that empties at a step's end. It crosses there.
                    if early is not None:
                        self.lower(
                            self.bound, early, s, e, piece, at, last, near, (), read, widen, s == start
                        )
                        self.lower(self.apart, early, s, e, piece, at, ended, reach, read, e, last, monotone)
                    return e, None
                changed = [edge for edge in near if edge.past(last, e)]
                if not changed:
                    if early is not None:
                        self.lower(
                            self.bound, early, s, e, piece, at, last, near, (), read, widen, s == start
                        )
                        self.lower(self.passed.append, (s, e, at, ended, reach, read))
                        if settles:
                            self.lower(
                                self.apart, early, s, e, piece, at, ended, reach, read, e, last, monotone
                            )
                    return None
                if self.place == CROSSING and e - s <= crossing:
                    if early is not None:
                        self.lower(_lower, early, None, s)
                    return e, changed[0]
                speed = abs(piece.rate) + piece.spread if abs(piece.rate) > piece.spread else None
                found = [(self.placed(edge, s, e, speed), edge) for edge in changed]
                if early is not None:
                    self.lower(self.bound, early, s, e, piece, at, last, near, found, read, widen, s == start)
                found = [item for item in found if item[0] is not None]
                change = min(found, key=lambda item: item[0], default=None)
                if settles:
                    # A settle of another search before the change that this walk gives.
                    time = e if change is None else change[0]
                    self.lower(self.apart_to, early, s, e, piece, at, reach, read, time, last, monotone)
                return change
            halvings[0] += 1
            if halvings[0] > PREDICTION_HALVINGS:
                raise SimulationError(
                    f'the first contact of {self.name} cannot be certified: its difference stays within '
                    f'the roundoff of its threshold through {PREDICTION_HALVINGS} halvings of a step from '
                    f't = {digits(s)} h; compare a value that moves away from its threshold, or use an '
                    'inspection schedule',
                    kind='contact_uncertified',
                )
            middle = 0.5 * (s + e)
            found = first(s, middle, edges)
            return found if found is not None else first(middle, e, edges)

        k = 0
        while k < len(points) - 1:
            s, e = points[k], points[k + 1]
            halvings[0] = 0
            found = first(s, e, edges)
            if found is None:
                k += 1
                continue
            at, edge = found
            if edge is None or not edge.then:
                return at
            # An exit on the step's own side: the rest of the step watches the edges that follow.
            edges, points = edge.then, [at, *points[k + 1 :]]
            k = 0
            if at >= end:
                return None
        return None

    def bound(self, early, s, e, piece, at, last, near, found, read, widen, first):
        """Lower `early` by what a piece that its ends decide bounds (see the module, "Two searches of
        one change"): `at`, the form at s, and `last`, the read at e, of the surface; the edges `near` it;
        the changes that the walk placed on it (`found`: (time or None, edge)); `read`, the most by which a
        read misses the form here; `first`, whether the piece starts the walk. Each edge in the sign in
        which it is past."""
        monotone = piece.spread == 0 or abs(piece.rate) > piece.spread
        placed = {id(edge): time for time, edge in found}
        for edge in near:
            moved = abs(edge.at(e) - edge.at(s))
            # The least rate of the surface toward the edge over the piece.
            toward = edge.sign * piece.rate - piece.spread
            kind = edge.place or self.place
            root = callable(kind) and widen is not None  # a placement of the caller's own, with its bound
            if id(edge) not in placed:
                # g is monotone between its form at s and its read at e, within `read` of each: each read
                # inside is short of the edge where both are short of it by twice `read` and what it moves.
                ending = edge.sign * (last - edge.at(e))
                furthest = max(edge.sign * (at - edge.at(s)), ending + read)
                if monotone and furthest + moved < -read:
                    continue
                away = -edge.sign * piece.rate - piece.spread
                if monotone and away > 0 and first and kind == CROSSING:
                    # g moves away from the edge over the piece: a read past it is near the start.
                    stretch = s + spread(0.0, edge.sign * (at - edge.at(s)) + read + moved, away)
                    early[STRETCH, edge] = max(early.get((STRETCH, edge), -math.inf), min(e, stretch))
                    continue
                # Where g comes toward the edge over the piece, a read past it is near the end, where the
                # read at the end is within `read` of the form (a root, as for a placement, below).
                if kind == CROSSING:
                    lower = e - spread(0.0, ending + 2 * read + moved, toward) if monotone else -math.inf
                    _lower(early, edge, max(s, min(e, lower)))
                elif root:
                    tolerance, width = widen(s, e)
                    lower = -math.inf
                    if monotone:
                        lower = min(e, e - spread(tolerance, ending + 2 * read + moved + width, toward))
                    self.lower_root(early, edge, s, tolerance, lower, widen)
                else:
                    _lower(early, edge, -math.inf)  # `ROOT`, `OUTSIDE`, a function with no `widen`
                continue
            time = placed[id(edge)]
            if kind == CROSSING:
                # Before s, the pieces that the walk passed bound where a read is past the edge.
                lower = -math.inf
                if time is not None and monotone:
                    lower = time - spread(self.crossing, 2 * read + moved, toward)
                _lower(early, edge, max(s, lower))
            elif root:
                # The read at the root is within the band of the operands, or next to a change of its
                # sign: the form there is that far from the edge, and `read` more.
                tolerance, width = widen(s, e)
                lower = -math.inf
                if time is not None and monotone:
                    width += abs(self.surface(time) - edge.at(time))
                    lower = time - spread(tolerance, 2 * read + moved + width, toward)
                self.lower_root(early, edge, s, tolerance, lower, widen)
            else:
                _lower(early, edge, -math.inf)  # `ROOT`, `OUTSIDE`, a function with no `widen`

    def lower_root(self, early, edge, s, tolerance, lower, widen):
        """Lower the bound of an edge whose root states its bound (`widen`) by a piece that starts at s
        and on which a read can be past the edge or within the band of its operands: a root of another
        search on the piece comes after `lower`, and one next to a change of the sign of a read on the
        piece after s less its tolerance. The first time, also to the start of the first piece that the
        walk passed on which a read can be within the band of the edge (`clear`)."""
        if id(edge) not in self.bounded:
            self.bounded.add(id(edge))
            for passed in self.passed:
                if not self.clear(edge, passed, widen):
                    _lower(early, edge, passed[0])
                    break
        _lower(early, edge, max(s - tolerance, lower))

    @staticmethod
    def clear(edge, passed, widen):
        """Whether each read on a piece that the walk passed is short of an edge by more than the band
        of the operands over the piece (`widen`). `passed`: the piece (s, e), the form at s, the read at
        e where g is monotone on the piece (or None), and how far a read can be from the form at s, and
        from the form."""
        s, e, at, last, reach, read = passed
        moved = abs(edge.at(e) - edge.at(s))
        start = edge.sign * (at - edge.at(s))
        short = -start - reach - moved
        if last is not None:
            short = max(short, -(max(start, edge.sign * (last - edge.at(e)) + read) + moved + read))
        return short > 0 and short > widen(s, e)[1]

    def grow(self, s, e, piece, at, reach, read, band, edges, offset):
        """Take a piece into the scale of the roundoff with which another search finds a settle on it or
        after it (`apart`): of the sum of the terms of g, the form at the start of a piece of its own
        and the levels of its edges there (each at most what it can be on this piece), and twice what
        its read at its own start can miss the form."""
        moved = max(abs(edge.at(e) - edge.at(s)) for edge in edges)
        scale = self.scale
        scale[0] = max(scale[0], piece.size + piece.grows + abs(at) + reach + band + moved)
        scale[1] = max(scale[1], 2 * read + abs(offset))

    def apart_to(self, early, s, e, piece, at, reach, read, time, last, monotone):
        """`apart` up to the change that the walk gives on a piece (s, e), or its end (`time`), with the
        read there: `last`, the read at e, or a read at `time`."""
        there = last if time == e else self.surface(time)
        self.apart(early, s, e, piece, at, None, reach, read, time, there, monotone)

    def apart(self, early, s, e, piece, at, last, reach, read, time, there, monotone):
        """Lower the bound of a settle of another search (`early`, by None) by a piece (s, e) up to the
        time of the change that the walk gives on it, or its end (`time`, and the read there, `there`, if
        the walk made it). Another search settles where its read is within its own roundoff of zero,
        which is at most `roundoff` (`grow`). Nothing where each read on the piece is farther from zero
        than that; else, as the pieces before are, no earlier than s, and where g comes toward zero over
        the piece, no earlier than where its form can come within that roundoff and `read` of zero
        before `time`. `last`: the read at e, where g is monotone on the piece."""
        if self.apart_done:
            return  # a piece before this one bounds a settle to its start or later
        roundoff = DIFFERENCE_ROUNDOFF * sum(self.scale) * (1 + DIFFERENCE_ROUNDOFF)  # and its rounding
        distance = abs(at) - reach
        if last is not None and at * last > 0:
            distance = max(distance, min(abs(at), abs(last) - read) - read)
        if distance > roundoff:
            return
        side = math.copysign(1.0, at)
        toward = -side * piece.rate - piece.spread
        lower = -math.inf
        if monotone and at:
            # How far past zero the form can be at `time`, toward zero from the side of s: at most what it
            # moves from s, and `read` more than the read there.
            ahead = piece.change * (1 + DIFFERENCE_ROUNDOFF) - abs(at)
            if there is not None:
                ahead = min(ahead, read - side * there)
            lower = time - spread(0.0, ahead + read + roundoff, toward)
            if lower >= time:
                return  # its form is farther from zero than that up to `time`
        self.apart_done = True
        _lower(early, None, max(s, lower))


def _lower(early, edge, time):
    """Lower the bound of an edge in `early` to `time` (`first_change`): None for each edge."""
    early[edge] = min(early.get(edge, math.inf), time)


def _root(gap, start, end, *, side=None, exact=None, speed=None, within=None, ends=None):
    """The root of gap in (start, end] (see `first_change`, `held=None`). A switch that holds `side` must
    leave that open side there. At either end the accepted samples (`ends`: {time: value}) take precedence
    over dense interpolation, which can round a bracket away there."""
    ends = ends or {}
    first = ends[start] if start in ends else gap(start)
    if side is not None and first * side <= 0:
        return None
    if exact is not None and start < exact <= end:
        return exact
    last = ends[end] if end in ends else gap(end)
    if side is not None and last * side > 0:
        return None
    if first == 0:
        return start
    if last == 0:
        return end

    def difference(at):
        if at == start:
            return first
        if at == end:
            return last
        value = gap(at)
        if speed is not None and value * first < 0:
            # On a monotone piece a candidate on the outgoing side is already the physical
            # crossing to the locator's time precision if the incoming side is that close.
            width = ROOT_TOLERANCE * (1 + abs(at))
            if abs(value) <= speed * width and (at - width <= start or gap(at - width) * first >= 0):
                return 0.0
        return value

    at = brentq(difference, start, end, xtol=ROOT_TOLERANCE, rtol=ROOT_TOLERANCE)
    if at == start and math.nextafter(start, end) >= end:
        return end
    if at == start:
        # The absolute timestamp can round a positive interval to zero. Locate the short interval
        # relative to its start; it occupies at least the following representable time.
        length = brentq(
            lambda h: difference(start + h),
            0,
            end - start,
            xtol=math.ulp(start) if start else SHORT_ROOT_TOLERANCE,
            rtol=ROOT_TOLERANCE,
        )
        at = max(math.nextafter(start, end), start + length)
    if within is not None and not within(at, gap(at)):
        # A narrow operand band can require a much tighter root than the time tolerance.
        # Refine on the same dense trajectory down to adjacent representable instants.
        low, high = start, end
        while low < high:
            mid = low + 0.5 * (high - low)
            if mid in (low, high):
                # A change is in (start, end]: next to a start, at the first instant past it.
                return high if low == start else min((low, high), key=lambda t: abs(gap(t)))
            residual = gap(mid)
            if within(mid, residual):
                return mid
            if (residual > 0) == (first > 0):
                low = mid
            else:
                high = mid
    return at


def first_true(predicate, start, end):
    """The first representable time at which `predicate` holds, in a bracket where it does not hold at the
    start and holds at the end."""
    while (mid := start + 0.5 * (end - start)) not in (start, end):
        if predicate(mid):
            end = mid
        else:
            start = mid
    return end


def _crossing(changed, low, high, crossing):
    """The first time in (low, high] at which `changed` holds, where it does not at low and does at high,
    to within the crossing tolerance: halving, which keeps the change between its ends."""
    while high - low > crossing:
        middle = 0.5 * (low + high)
        if middle in (low, high):
            break
        if changed(middle):
            high = middle
        else:
            low = middle
    return high


def _on_line(line, edges, sign, start, end):
    """The first change of a surface on a line: the time of each edge in closed form, at least the next
    instant after the start. An arrival is at the level; an exit, at the first float past it in the
    line's units. A line moves one way, so an exit on the step's own side ends the search."""
    slope = sign * line.slope()
    found = []
    for edge in edges:
        if edge.then or edge.sign * slope <= 0:
            continue  # it moves away from this edge, or out of the band on its own side
        level = line.origin + sign * edge.at(start)
        if edge.kind == EXIT:
            level = math.nextafter(level, math.copysign(math.inf, edge.sign * sign))
        at = max(math.nextafter(start, math.inf), line.root(level))
        if at <= end:
            found.append(at)
    return min(found, default=None)


def _turns(c, b, a):
    """The extrema of c*x + b*x² + a*x³, each with whether it is a minimum."""
    scale = max(abs(a), abs(b), abs(c))
    if not scale:
        return ()
    # Normalize before forming squares. The q form of the quadratic retains
    # the finite root when the cubic term approaches zero.
    aa, bb, cc = 3 * (a / scale), b / scale, c / scale
    if aa == 0:
        return ((-cc / (2 * bb), b > 0),) if bb else ()
    discriminant = bb * bb - aa * cc
    if abs(discriminant) <= TURN_ROUNDOFF * (bb * bb + abs(aa * cc)):
        # A double root of the derivative is a stationary inflection, not a turn.
        exact = Fraction(b) ** 2 - 3 * Fraction(a) * Fraction(c)
        if exact <= 0:
            return ()
        discriminant = float(exact / Fraction(scale) ** 2)
    if discriminant <= 0:
        return ()
    q = -bb - math.copysign(math.sqrt(discriminant), bb)
    left, right = sorted((q / aa, cc / q))
    return ((left, a < 0), (right, a > 0))


def clock_turns(primitive, start, end):
    """Interior extrema of the rate with exact clock antiderivative `primitive`.

    The turns only schedule reads. The authored setting and its band decide whether a read fails.
    """

    def derivative(coefficients):
        return [k * c for k, c in enumerate(coefficients) if k]

    if primitive is None or start >= end:
        return ()
    rate = derivative(primitive)
    while rate and not rate[-1]:
        rate.pop()
    if len(rate) <= 2:
        return ()
    if len(rate) <= 4:
        try:
            turns = _turns(rate[1], rate[2], rate[3] if len(rate) == 4 else 0)
        except (OverflowError, ZeroDivisionError):
            # An exact coefficient can vanish on conversion to float. Use subdivision below.
            pass
        else:
            times = {float(t) for t, _ in turns if start < t < end}
            return tuple(sorted(t for t in times if start < t < end))
    slope = derivative(rate)
    if min(slope) >= 0 or max(slope) <= 0:  # clock times are nonnegative
        return ()
    return tuple(sorted({t for t in _subdivide_turns(slope, start, end) if start < t < end}))


def _subdivide_turns(slope, start, end):
    """Locate the sign changes of a higher degree derivative by exact Bernstein subdivision.

    On [lo, hi] each Bernstein basis function is positive in the interior. If all coefficients
    have the same sign the whole interval is clear. Otherwise split down to adjacent clock
    values. A multiple root at a split is a turn only where its two sides have opposite signs.
    """
    lo, hi = Fraction(start), Fraction(end)
    # Horner in the Bernstein basis: multiplying by t raises the degree by one, interpolating
    # adjacent coefficients with the two ends of the clock interval.
    row = [slope[-1]]
    for constant in reversed(slope[:-1]):
        n = len(row)
        row = [
            constant + ((n - i) * lo * a + i * hi * b) / n
            for i, (a, b) in enumerate(zip([*row, 0], [0, *row]))
        ]
    scale = math.lcm(*(c.denominator for c in row))
    pending = [(lo, hi, [int(c * scale) for c in row])]

    def positive(values):
        return next(c > 0 for c in values if c)

    while pending:
        lo, hi, row = pending.pop()
        if min(row) >= 0 or max(row) <= 0:
            continue
        mid = (lo + hi) / 2
        a, b = float(lo), float(hi)
        if math.nextafter(a, math.inf) >= b:
            if positive(row) != positive(reversed(row)):
                # The derivative at the rounding boundary tells which clock value is nearer.
                between = (Fraction(a) + Fraction(b)) / 2
                value = slope[-1]
                for c in reversed(slope[:-1]):
                    value = value * between + c
                if value:
                    yield b if (value > 0) == positive(row) else a
                else:
                    yield float(between)
            continue
        # De Casteljau at the midpoint. Scale both halves by 2**degree to keep integers.
        left, right = [], []
        while row:
            left.append(row[0] << (len(row) - 1))
            right.append(row[-1] << (len(row) - 1))
            row = [a + b for a, b in pairwise(row)]
        if not left[-1] and positive(reversed(left)) != positive(reversed(right)):
            yield float(mid)
        pending.extend(((lo, mid, left), (mid, hi, right[::-1])))


def _turn_sign(d, c, b, a, minimum):
    """Sign of the cubic at the mathematical extremum, even for a double contact.

    Substitution of a derivative root in the cubic gives (B ± 2*D**1.5)/(27*a²),
    with B and D below. Comparing squares exactly distinguishes a touch from a
    miss narrower than the error of evaluating the polynomial at a rounded time.
    """
    d, c, b, a = map(Fraction, (d, c, b, a))
    if a == 0:
        value = d - c * c / (4 * b)
    else:
        det = b * b - 3 * a * c
        base = 27 * a * a * d - 9 * a * b * c + 2 * b**3
        if minimum:
            value = base * base - 4 * det**3 if base >= 0 else -1
        else:
            value = 4 * det**3 - base * base if base <= 0 else 1
    return (value > 0) - (value < 0)


def _signed(initial, level, sign, c, b, a):
    """The signed coordinate `sign * (row - level)` of a cubic at x, rounded, or decided exactly where it
    is within the roundoff of its terms (at an extremum: `minimum` says which), and its value at 0."""
    d = (initial - level) * sign
    exact_d = None

    def gap(x, minimum=None):
        nonlocal exact_d
        value = ((a * x + b) * x + c) * x + d
        size = ((abs(a) * x + abs(b)) * x + abs(c)) * x + abs(d)
        if abs(value) > CUBIC_ROUNDOFF * size:
            return value
        if exact_d is None:
            # Subtracting a small nonzero bound from a much larger initial
            # value can lose the bound. Retain both original operands here.
            exact_d = (Fraction(initial) - Fraction(level)) * int(sign)
        if minimum is not None:
            side = _turn_sign(exact_d, c, b, a, minimum)
            return math.copysign(max(abs(value), SIGNED_LEAST), side) if side else 0.0
        at = Fraction(x)
        exact = ((Fraction(a) * at + Fraction(b)) * at + Fraction(c)) * at + exact_d
        rounded = float(exact)
        return rounded if rounded or not exact else math.copysign(SIGNED_LEAST, 1 if exact > 0 else -1)

    return gap, d


def _first_arrival(initial, level, sign, c, b, a, start, end, last):
    """First arrival from the negative side of one signed coordinate cubic in (start, end], or at the start
    where it starts on its level and leaves it at once."""
    gap, d = _signed(initial, level, sign, c, b, a)
    before = start
    first = d if start == 0 else gap(start)
    stops = [(x, minimum) for x, minimum in _turns(c, b, a) if start < x < end]
    stops.append((end, None))
    for after, minimum in stops:
        final = last if after == end and last is not None else gap(after, minimum)
        if before == start and first == 0 and final > 0:
            return before
        if first < 0 <= final:
            if final == 0:
                return after

            # The stored step endpoints can differ from the collocation curve by
            # roundoff; preserve their signs at the ends of the monotone bracket.
            def bracket(x):
                if x == before:
                    return first
                if x == after:
                    return final
                return gap(x)

            return brentq(
                bracket, before, after, xtol=ARRIVAL_ROOT_TOLERANCE, maxiter=ARRIVAL_ROOT_ITERATIONS
            )
        before, first = after, final
    return None


def _on_cubic(cubic, band):
    """The first change of a face of a Radau row by the band rule: each edge is the first arrival of the
    cubic at its level, in the direction in which it passes it. An exit past the band of a face is at
    least the next instant after the start (with no band the face is exact: a row that starts on it and
    leaves it changes at once)."""
    initial, level, direction = cubic.initial, cubic.level, cubic.direction
    c, b, a = cubic.c, cubic.b, cubic.a
    start, end, last = cubic.start, cubic.end, cubic.last
    gap, d = _signed(initial, level, direction, c * direction, b * direction, a * direction)
    outward = d if start == 0 else gap(start)

    def arrival(edge, x):
        # The surface of the rule is -outward: `edge.sign * (surface - L) >= 0` is the arrival of the
        # cubic at `level - L * direction` in the direction `sigma`.
        sigma = -edge.sign * direction
        shift = edge.at(x)
        final = None if last is None else -edge.sign * (last + shift)
        found = _first_arrival(
            initial, level - shift * direction, sigma, c * sigma, b * sigma, a * sigma, x, end, final
        )
        if found is not None and edge.kind == EXIT and band > 0 and not edge.then:
            found = max(found, math.nextafter(start, math.inf))
        return found

    # A row past the band of its face (which a free stock is not) changes only where it comes back.
    edges = rule(1, -outward, band) if outward <= band else (Edge(0.0, -1, ARRIVAL),)
    if len(edges) == 1:
        return arrival(edges[0], start)
    found = sorted((at, k) for k, edge in enumerate(edges) if (at := arrival(edge, start)) is not None)
    if not found:
        return None
    at, k = found[0]
    if not edges[k].then:
        return at
    after = arrival(edges[k].then[0], at)
    return after if after is not None else next((t for t, j in found if j != k), None)


def bound_crossings(output, start, end, rows, levels, directions, bands=None, *, accepted_end=None):
    """First outward arrivals at the supplied stock faces in a Radau step or subinterval.

    Return (physical time, position in rows), in chronological order. A repeated
    row can name both faces. Each candidate cubic is split at its extrema: its
    endpoints alone can miss a complete excursion. An exact tangency approached
    from the interior counts. A stationary face or an inward departure does not.
    `bands` gives the band of each face (`numerics.bound_band`; none where it is
    not given): a row follows the band rule (`first_change`). When supplied,
    accepted_end is the accepted full state at end.
    """
    if end <= start or not len(rows) or not is_step(output):
        return []
    rows, levels, directions = np.asarray(rows), np.asarray(levels), np.asarray(directions)
    bands = np.zeros(len(rows)) if bands is None else np.asarray(bands, dtype=float)
    coefficients = output.Q[rows]
    offsets = output.y_old[rows] - levels
    # On x in [0,1], the distance from y_old is at most the sum of the absolute
    # coefficients. Round the enclosure outward, then inspect just the nearby
    # moving rows (including ones whose accepted endpoint certifies a contact).
    # A row in its band can leave it past its face: its band widens the enclosure.
    reach = np.abs(coefficients).sum(axis=1)
    nearby = (reach > 0) & (np.abs(offsets) <= np.nextafter((reach + bands) * ENCLOSURE_WIDENING, np.inf))
    final = None
    if accepted_end is not None:
        final = (np.asarray(accepted_end)[rows] - levels) * directions
        incoming = offsets * directions
        nearby |= (incoming < 0) & (final >= 0)
    lo, hi = (start - output.t_old) / output.h, (end - output.t_old) / output.h
    found = []
    for k in np.flatnonzero(nearby & np.isfinite(levels)).tolist():
        c, b, a = coefficients[k].tolist()
        cubic = Cubic(
            float(output.y_old[rows[k]]),
            float(levels[k]),
            float(directions[k]),
            c,
            b,
            a,
            lo,
            hi,
            float(final[k]) if final is not None else None,
        )
        at = first_change(None, lo, hi, exact=cubic, band=float(bands[k]))
        if at is not None:
            if at == lo:
                time = start
            elif at == hi:
                time = end
            else:
                # A positive elapsed time can round back to the absolute start
                # of a late step. Retain forward progress in physical time.
                time = max(math.nextafter(start, end), min(end, output.t_old + at * output.h))
            found.append((float(time), k))
    return sorted(found)


def inverse_level(center, bounds, residual):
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


def next_to_root(level, residual, reached):
    """The level of one store next to the root of its residual, on the side of the level that the run
    `reached` (the incoming level at the crossing): `level` or its neighbour across the root. None where
    the root is not next to `level`. No level of the store is nearer the root: the residual there is the
    roundoff of the values that it compares, which can exceed a band smaller than that roundoff (a
    quotient, or a formula with no unit and a small scale)."""
    here = residual(level)
    if here == 0:
        return level
    if not math.isfinite(here):
        return None
    side = residual(reached)
    if side == 0:
        return reached
    for toward in (-math.inf, math.inf):
        neighbour = math.nextafter(level, toward)
        there = residual(neighbour)
        if there == 0:
            return neighbour
        if (there > 0) != (here > 0):
            return neighbour if (side > 0) == (there > 0) else level
    return None
