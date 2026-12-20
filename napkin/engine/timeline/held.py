"""What the methods whose values hold between moments share: the family, the lines, and a declared
solver whose problem holds.

Between two moments, each store of such a method moves on a line: from its value at the time at which
the line starts, at the rate of the line. A line ends at the next moment that changes its rate, or at
the time at which its store reaches a bound. `HeldState` holds the lines and reads them. `HeldLines`
is the part of the interface of a method (`way.Way`) that only reads the lines, which each of the three
methods does the same way, with one definition here; the restart of a line that the lines and the
solver share is here too (`HeldLines._restarted`). What differs stays with the method: which events
its lines have (`contacts` of its state), and how it finds the rates of a moment.
"""

from __future__ import annotations

import heapq
import math
from abc import abstractmethod

import numpy as np

from ..failures import InternalFault
from .way import Allocation, Way


def on_line(value, rate, since, t):
    """The value at time t of a line that has the value `value` at the time `since` and moves at
    `rate`: of one store, or of each store of arrays. It is the one arithmetic of a line
    (`tests/architecture/test_ways.py`): its readers (`HeldState.value`, `HeldState.values`) and a
    reader of the lines that a way gives (`Triggers._forms`) call it."""
    return value + rate * (t - since)


def due_through(heap, through):
    """Entries at or before the cutoff, pruning entire subtrees of the time heap."""
    pending = [0] if heap else []
    while pending:
        k = pending.pop()
        if heap[k][0] > through:
            continue
        yield heap[k]
        pending.extend(i for i in (2 * k + 1, 2 * k + 2) if i < len(heap))


class HeldState:
    """The lines of the stores of a method whose values hold between moments: from its value `y` at
    the time `since`, a store moves at the rate `slope`. `due` is the heap of the events of the lines.
    An entry of it starts with (time, index, version): it holds while its version is the `version` of
    its index, so a line that changes makes its old entries void with no search of the heap. A class
    that derives from this one says what an index is, changes the lines, and gives their contacts
    (`contacts(through)`: (time, store, kind) of each line that reaches a bound through a time)."""

    def value(self, s, t):
        """The value of store s at time t, on its line."""
        return on_line(self.y[s], self.slope[s], self.since[s], t)

    def values(self, t):
        """The value of each store at time t, on its line."""
        return on_line(self.y, self.slope, self.since, t)

    def line(self, s):
        """The line of store s: (value, rate, since)."""
        return float(self.y[s]), float(self.slope[s]), float(self.since[s])

    def prune(self):
        """Drop the void entries at the head of the queue. A writer of the lines does it before it
        takes the head (`meet`, `Family.step`, `Family.snap`), and a way before the run reads its
        next event (`HeldLines.make_next`, `HeldLines.observe`): the queue is saved, so no read
        changes it."""
        due = self.due
        while due and due[0][2] != self.version[due[0][1]]:
            heapq.heappop(due)

    def peek(self):
        """The time of the next event of the lines, or inf: a read. The head of the queue holds
        where a writer left it (`prune`); behind a void head, the first entry that holds is the
        earliest of those that hold."""
        due = self.due
        if not due:
            return math.inf
        if due[0][2] == self.version[due[0][1]]:
            return due[0][0]
        return min((entry[0] for entry in due if entry[2] == self.version[entry[1]]), default=math.inf)

    def peek_of(self, indexes):
        """The time of the next event of the lines of `indexes` (a set of indexes), or inf: a read.
        The earliest entry of the queue that holds, of one of them."""
        version = self.version
        return min(
            (entry[0] for entry in self.due if entry[1] in indexes and entry[2] == version[entry[1]]),
            default=math.inf,
        )


class HeldLines(Way):
    """The interface of a method whose values hold between moments, where it reads the lines of its
    stores: `lines` is their state (`HeldState`), and `value` is what the method gives of each flow,
    by its row (`row`)."""

    net = None  # A family has no network to solve.

    def allocation(self, t, incoming):
        return Allocation(self.value, None if self.net is None or self.net.plain else self.rate)

    def level_at(self, store, t):
        """The value of a store at time t, on its present line."""
        return float(self.lines.value(self.place[store], t))

    def rate_at(self, name, t):
        """What the method gives of a flow: its actual rate, a route's signed rate, or a served
        fraction."""
        return float(self.value[self.row[name.rsplit('.', 1)[0]]])

    def linear(self, store):
        """The line of a store: (value, rate, since)."""
        return self.lines.line(self.place[store])

    def approaches(self, t):
        """`Way.approaches` on the lines of the stores at t: a store held on a bound has the rate zero
        there, or one that moves it off, so only a free store moves toward a bound."""
        lines = self.lines
        if lines is None or not len(self.stores):
            return ()
        values = lines.values(t)
        going = self.faces.approaching(values, lines.slope, None, t)
        return [(self.stores[i], float(values[i]), int(going[i])) for i in np.flatnonzero(going).tolist()]

    def make_next(self):
        """The queue of the lines starts with an entry that holds (`HeldState.prune`): a line holds
        to its next event, so there is no step to make."""
        self.lines.prune()

    def peek(self):
        """The time of the next event of the lines, or inf: a read."""
        return self.lines.peek()

    def observe(self, t, through=None):
        """Prune only on an arrival, before `snap` takes the head of the queue."""
        if through is not None:
            self.lines.prune()
        return super().observe(t, through)

    def timing_events(self, through):
        """The contacts of the present lines with their bounds through a time, coincident ones too."""
        for at, s, kind in self.lines.contacts(through):
            yield at, self.stores[s], kind

    def cut(self, t):
        """Nothing to commit: a line holds to its next event."""

    def _transferred(self, name, t):
        """The amount that the connection `name` carried from the instance's start to t, at most the
        present time: the books of its row, with the rate that it carries now (`_carried`)."""
        if t > self.run.now:
            raise InternalFault('transfer requested outside the accepted interval')
        row, rate = self._carried(name)
        return self.amounts.amount(row, t, rate)

    @abstractmethod
    def _carried(self, name):
        """(row, rate): the row of the books of the connection `name`, and the rate that it carries
        now (none where its set left)."""

    def _restarted(self, s, value, t, slope, forced):
        """Store s moves at the rate `slope` from `value` at time t. Unless its line has that rate
        already and the store is not `forced`, its line starts again there: the recorder takes its
        piece, and the time at which it reaches a bound, where the run reaches that time, is due.
        Gives whether the line started again."""
        lines = self.lines
        if slope == lines.slope[s] and s not in forced:
            return False
        lines.start(s, value, t, slope)
        self._piece(s, value, t, slope)
        reach = self._contact(s, value, t, slope)
        if self._due(reach):
            lines.reaches(s, reach)
        return True

    def _piece(self, s, value, t, slope):
        """The recorder takes the piece of store s that starts at time t: its value and its rate."""
        self.recorder.add(self.stores[s], t, float(value), float(slope))

    def _contact(self, s, value, t, slope):
        """The time at which store s reaches a bound, from `value` at time t at the rate `slope`."""
        return self.faces.contact(s, value, slope, t, self.stores[s])

    def _due(self, reach):
        """Whether a contact at the time `reach` is due: the run reaches that time."""
        return reach <= self.run.clock.reach(self.plan.horizon)
