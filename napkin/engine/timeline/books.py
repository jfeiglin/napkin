"""The books of the stocks: the one level of each stock, and what that level misses
(docs/design/decisions.md, change 37).

The level of a stock is the float of its method: the state of its integrator, the line of a line
method, the closed form of Component (`Way.level_at`). An assignment stores a float, and a move takes
one float from its source and gives the same float to its destination (`moment.py`). The amounts of
the legs make no level: the books read them to test the levels.

**A contact** (`place`) puts the level of a stock exactly on its bound, or on the threshold that a
crossing implies. The method's level there misses that target by the residue of the contact. The books
add it to the residue of the stock and test it with the band of a residue (`numerics.residue_band`):
the largest of the band of the stock at its target, the one test of a stock on its bound
(`numerics.bound_band`, with the comparison factor and the floor of the larger of the stock's own scale
and the size of the target), the roundoff of its traffic (`traffic`: what its legs carried since the
books last read it, and its moves so far), and what its level moves within the precision of the time of
the contact (`rate`). A residue outside its band stops the run (`contact_residue`). A stock that meets
distinct targets at once keeps its level, which must be in the band of each: a tie, which the record
reports (a `settle` entry of the part `stock placement`).

**A move** that leaves an end outside its range within the band of a residue of the stock at its bound,
with the traffic of its moves (`moved`), puts that end on the bound, and the other end moves by the
amount (`Moment.move`): the difference is a residue of the end, which the books add (`book`). An
assignment takes the same test, as a move of the change that it writes (`Moment.assigned`); what it
writes is the level of the stock, so it leaves no residue.

**A step** (`step`, at each moment, before its stages; `retire`, where a set leaves its instance): the
change of the level of each stock since the books last read it is the amount of its inflows less that
of its outflows (`Way._transferred`), apart from what a contact or a write put there; the difference is
the residue of the step. The books add it to the residue of the stock and test it with the band of a
residue (`numerics.residue_band`). That band is the largest of the band of the stock over the step (the
comparison factor times the largest of its scale, its two levels and the amount that went through it),
the roundoff of the sums that the step compares (its two levels, and the amounts of the legs from the
start of the instance at both reads), and what the legs move within the precision of the times of the
two reads (twice what went through the stock per hour of the step, times the precision of each time).
That roundoff grows with what went through the stock in the instance: after 1e8 L, an amount comes in
steps of 1.5e-8 L, more than the band of a level of 1 L. The amount of a request on the clock reads the
decimal of a time (`transfers.ClockLeg`), and the level the float: at 1e8 L/h near 1 h, they differ by
up to 1.1e-8 L at each read. A residue outside its band is a defect of a method (`internal`).

The record holds the residue of each stock that has one (`Manifest.residues`). A checkpoint holds the
books, but not the time of each mark (`saved.py`). A restored mark is at the stop, where the books last
read its stock or after it, so the band of its next step can only be wider.
"""

import math

from ...core.errors import digits
from ..failures import SimulationError
from ..numerics import residue_band


class Books:
    """The residues of the stocks of one run, and where the books last read each level."""

    def __init__(self, run):
        self.run = run
        self.residues = {}  # stock -> the sum of the residues of its contacts and its steps
        # A stock of a set -> [its level, the amounts in and out of its legs from the start of its
        # instance, its legs in and out] where the books last read it: its level there has the jumps of
        # its contacts and writes since. A stock whose set leaves its instance (`retire`), or that no
        # set holds (`held`), has none: the books read the next instance from its start.
        self.marks = {}
        # A stock with a mark -> the time of its mark: where the books last read it, or the start of its
        # instance. A checkpoint does not save it: a restored mark is at the stop (`saved.py`).
        self.times = {}
        # A stock whose set left its instance -> its level there, where the next instance starts it.
        self.starts = {}
        self.decided = None  # (time, {stock: level}) of the last contacts placed (`install`)

    # ---- contacts ----------------------------------------------------------------------------------

    def band(self, name, target, level, traffic=0.0, rate=0.0, t=0.0):
        """The band of a residue of a stock at a target (`numerics.residue_band`), with the amounts
        `traffic` in and out of the stock, and the rate `rate` of its level at a contact at t; with
        neither, the band of the stock there."""
        run = self.run
        floor = max(run.own_scale(name), abs(target))
        return float(residue_band(run.plan.units.comparisons.factor, floor, level, traffic, rate, t))

    def traffic(self, name, way, t):
        """The amounts in and out of a stock of a set: what its legs carried from where the books last
        read it to t, and its moves in the run so far (`moved`)."""
        mark = self._mark(name)
        into, out = self._amounts(way, mark[3], t)
        return (into - mark[1]) + (out - mark[2]) + self.moved(name)

    def moved(self, name):
        """The amounts of the moves of a stock in the run so far, from the trace (`Moment.move`). A read
        of the books tests what the legs carried, and takes the level that a move left as it is: the
        roundoff of the move stays in the level."""
        total = 0.0
        for entry in self.run.recorder.trace:
            if entry.kind == 'move':
                ends = entry.detail('source'), entry.detail('destination')
                if name in ends and ends[0] != ends[1]:
                    total += entry.detail('amount')
        return total

    def rate(self, name, way, t):
        """The rate of the level of a stock of a set on its incoming trajectory at t: what its inflows
        carry less what its outflows carry, just before t, as its way gives them (`Way.incoming_rates`)."""
        into, out = self._mark(name)[3]
        before = math.nextafter(t, -math.inf) if t else t
        rates = way.incoming_rates(before)
        return sum(rates(leg) for leg in into) - sum(rates(leg) for leg in out)

    def place(self, levels, t):
        """Put the stocks of the targets `levels` (`contacts.Placements`) on them at t. Gives (the level
        of each stock, the stocks put on a target). A stage's write or a stock outside a set takes its
        target as it is."""
        run = self.run
        others = getattr(levels, 'others', {})
        decided, placed, outside, ties = {}, set(), [], []
        for name, target in levels.items():
            if name in run.written or name not in run.ways.set_of:
                decided[name] = target
                placed.add(name)
                continue
            way = run.ways.instance_of(name)
            level = way.incoming_level(name, t)
            targets = (target, *others.get(name, ()))
            traffic = rate = 0.0
            if any(abs(each - level) > self.band(name, each, level) for each in targets):
                # Read only past the band of the stock.
                traffic, rate = self.traffic(name, way, t), self.rate(name, way, t)
            outside += [
                (name, each, level, traffic, rate)
                for each in targets
                if abs(each - level) > self.band(name, each, level, traffic, rate, t)
            ]
            if len(targets) > 1:
                decided[name] = level
                ties.append((name, level, targets, traffic, rate))
                continue
            decided[name] = target
            placed.add(name)
            self.jump(name, target - level)
            self.book(name, target - level)
        if outside:
            outside.sort()
            readings = ', '.join(
                f'{name} misses {digits(target)} by {digits(target - level)}, outside its band '
                f'{digits(self.band(name, target, level, traffic, rate, t))}'
                for name, target, level, traffic, rate in outside
            )
            raise SimulationError(
                f'a contact at {digits(t)} h cannot put its stocks on their levels: {readings}',
                kind='contact_residue',
                details={'placements': tuple(found[:3] for found in outside)},
            )
        for name, level, targets, traffic, rate in sorted(ties):
            # A tie, which the record reports (docs/design/decisions.md, change 29, rule 5).
            run.recorder.entry(
                t,
                'settle',
                'stock placement',
                near=tuple(
                    (
                        name,
                        f'{name} == {each:.17g}',
                        level - each,
                        self.band(name, each, level, traffic, rate, t),
                    )
                    for each in targets
                ),
                placements=tuple((name, level, each) for each in targets),
            )
        self.decided = t, decided
        return decided, placed

    def install(self, way, state, names):
        """Put the stores `names` that a contact due now meets on the levels of the last placement
        (`place`), in a method's state `state`; gives their names."""
        run = self.run
        at, decided = self.decided or (None, {})
        levels = decided if run.now == at else run.bound_at
        for name in names:
            if name in levels:
                state[way.place[name]] = levels[name]
        return list(names)

    # ---- writes -------------------------------------------------------------------------------------

    def jump(self, name, change):
        """The level of a stock of a set moves by `change` at once: a contact or a write, not its
        legs."""
        if change:
            self._mark(name)[0] += change

    def book(self, name, residue):
        """Add a residue to the residue of a stock: of a contact, of a step, or of an end of a move that
        a move put on its bound (`Moment.move`)."""
        self.residues[name] = self.residues.get(name, 0.0) + residue

    def external(self, name, value, tx):
        """What an edit at a stop moves into a stock (`checkpoints.py`): its new level less its level
        before, in the stage `tx` or now; 0 for any other value."""
        run = self.run
        if name not in run.plan.stocks or isinstance(value, bool) or not isinstance(value, int | float):
            return 0
        before = run.moment.stage_level(name, tx) if tx is not None else run.level(name)
        return float(value) - before

    # ---- steps --------------------------------------------------------------------------------------

    def _amounts(self, way, legs, t):
        """The amounts that the legs `legs` (in, out) of a stock carried from the start of its instance
        to t."""
        return tuple(sum(float(way._transferred(name, t)) for name in side) for side in legs)

    def _mark(self, name):
        """Where the books last read the level of a stock of a set; for a new instance, the level at
        which it started the stock (where the last set left it, else its value outside a set), with no
        amount yet."""
        mark = self.marks.get(name)
        if mark is None:
            start = self.starts.pop(name, None)
            # The legs of the instance, also while a stage changes the flows of the stock.
            legs = tuple(tuple(self.run.stock_state.incident(name, side)) for side in ('inflow', 'outflow'))
            level = self.run.env[name] if start is None else start
            mark = self.marks[name] = [level, 0.0, 0.0, legs]
            self.times[name] = self.run.ways.instance_of(name).amounts.start
        return mark

    def step(self, t):
        """At a moment at t, before its stages: the residue of the step of each stock of a set since the
        books last read it."""
        run = self.run
        stocks = run.plan.stocks
        for name in run.ways.set_of:
            if name in stocks:
                way = run.ways.instance_of(name)
                if way is not None:
                    self._close(name, way, t, run.level(name, t))

    def retire(self, name, t, level):
        """The set of a stock leaves its instance at t, where its level is `level`: the residue of its last
        step; its next instance starts it there."""
        way = self.run.ways.instance_of(name)
        if way is not None:
            self._close(name, way, t, level)
        self.marks.pop(name, None)
        self.times.pop(name, None)
        self.starts[name] = level

    def held(self, name):
        """A stock is held between moments, outside any set: none of its instances starts it."""
        self.marks.pop(name, None)
        self.times.pop(name, None)
        self.starts.pop(name, None)

    def _close(self, name, way, t, level):
        mark = self._mark(name)
        before, inflow, outflow, legs = mark
        since = self.times[name]
        into, out = self._amounts(way, legs, t)
        residue = (level - before) - ((into - inflow) - (out - outflow))
        if residue:
            run = self.run
            floor = max(run.own_scale(name), abs(before), (into - inflow) + (out - outflow))
            # The sums that the step compares: its two levels, and the amounts from the start of the
            # instance where the books last read the stock and at t.
            sums = abs(before) + abs(level) + abs(inflow) + abs(into) + abs(outflow) + abs(out)
            # What went through the stock per hour from its mark. A restored mark is at the stop, at or
            # after where the books read the stock: a step to the stop itself has no bound.
            moved = abs(into - inflow) + abs(out - outflow)
            mean = moved / (t - since) if t > since else math.inf if moved else 0.0
            band = float(
                residue_band(
                    run.plan.units.comparisons.factor, floor, level, sums, mean=mean, reads=(since, t)
                )
            )
            if abs(residue) > band:
                raise SimulationError(
                    f'{name}: its level moves {digits(level - before)} from {digits(before)} by '
                    f'{digits(t)} h, while its legs move {digits((into - inflow) - (out - outflow))}: '
                    f'the residue {digits(residue)} is outside its band {digits(band)}',
                    kind='internal',
                )
            self.book(name, residue)
        mark[:3] = level, into, out
        self.times[name] = t

    # ---- the record ---------------------------------------------------------------------------------

    def totals(self):
        """The residue of each stock that has one, in the order of their names (`Manifest.residues`)."""
        return tuple((name, total) for name, total in sorted(self.residues.items()) if total)
