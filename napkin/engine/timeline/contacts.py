"""The bound values reached by the contacts of an installed segment."""

from operator import itemgetter


class Placements(dict):
    """Located stock targets, retaining distinct simultaneous targets of the same stock."""

    def __init__(self):
        super().__init__()
        self.others = {}
        self.located = {}

    def add(self, name, target, *, at=None):
        if at is not None:
            self.located.setdefault(name, set()).add(at)
        if name not in self:
            self[name] = target
        elif self[name] != target:
            others = self.others.setdefault(name, [])
            if target not in others:
                others.append(target)

    def include(self, levels):
        for name, times in levels.located.items():
            self.located.setdefault(name, set()).update(times)
        for name, target in levels.items():
            self.add(name, target)
            for other in levels.others.get(name, ()):
                self.add(name, other)


def contact_batch(bounds, events):
    """Apply and report coalesced contacts in stock or flow key order.

    Each row retains its located time. Within one key, the surface and then the
    located time distinguish different contacts in the same batch.
    """
    contacts = tuple(sorted(set(events), key=itemgetter(1, 2, 0)))
    levels = Placements()
    for at, name, kind in contacts:
        if kind in ('lower bound', 'upper bound'):
            levels.add(name, bounds[name][kind == 'upper bound'], at=at)
    return contacts, levels


def bound_values(bounds, events):
    """The exact faces of stores whose located contacts are due at this instant."""
    return {
        name: bounds[name][kind == 'upper bound']
        for _, name, kind in events
        if kind in ('lower bound', 'upper bound')
    }


def put_bounds(way, state, events):
    """Snap just the due stores on the levels that the books placed (`books.Books.install`), and return
    their names for the sharing that follows."""
    return way.run.books.install(way, state, bound_values(way.run.bounds, events))


def continued_lines(way, levels, t):
    """Restart just the held lines whose grouped placement kept the incoming level
    (`lines.LineState.restart`)."""
    return way.lines.restart({way.place[name]: levels[name] for name in levels if name in way.place}, t)


def put_lines(way, t=None, through=None, invalidate=True):
    """Anchor each due line on its face and retire its old prediction (`lines.LineState.meet`). With
    no cutoff, take one row, so a Lines step can re-share before the next row is consumed."""
    lines = way.lines
    events = [(at, way.stores[s], kind) for at, s, kind in lines.meet(t, through, invalidate)]
    return put_bounds(way, lines.y, events)
