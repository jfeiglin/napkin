"""What a run found of its structure, kept until what it read changes.

Some findings of a run read the structure of the run and no value: which reads of a condition move
(`Triggers.moving_reads`), which switching surfaces the settings of a set have (`Sparse`). Such a
finding is right until the structure that it read changes. A `Kept` holds findings of this kind,
each with the facts that it read:

- the source of each dynamic collection whose members the finding consulted. The plan of a run
  gives a finding these sources (`RunPlan.consulting`), at the doors that read the members;
- each name that the finding asked the registry of the sets for (`names`), where the findings of
  the table ask it. The finding adds these names to its facts itself.

The plan of a run names each change that the run makes of it (`RunPlan.structure`), and the registry
gives one object for the names that its sets hold until these names change (`Ways.registered`). A
table follows both (`follow`), from where it last stood:

- a change of the members of a dynamic collection drops the findings that consulted it;
- a name that joins or leaves a set drops the findings that asked for it;
- a definition of a value drops every finding, as what each value reads is found again;
- a change of the plan that no kept finding reads drops nothing (`UNREAD`).

A value, a flow or a collection that an occurrence declares is new: no finding that was made before
it read it. So a start of an occurrence changes, for what was found before, the members of the
collections that it joins and nothing else.

The checked run (`failures.FAST_PATHS_CHECKED`) finds each kept finding again at each use, and a
finding that differs from the kept one is a fault of the engine.
"""

from .. import failures
from ..failures import InternalFault
from .plan import MEMBERS, MOVES, RANKED, SCALED

# The changes of the plan of a run that no kept finding reads: an allocation orders how an endpoint
# shares, a scale sets a tolerance, and whether a store moves is asked of the registry of the sets,
# by name, or is a part of what a finding is asked for.
UNREAD = frozenset({RANKED, SCALED, MOVES})


class Kept:
    """The findings of one kind about the structure of a run (see the module): `get` gives a
    finding, found one time until a fact that it read changes, and `table` a table of findings that
    says itself which dynamic collections its findings consulted."""

    __slots__ = ('followed', 'found', 'names', 'plan', 'read_by', 'registered', 'tables')

    def __init__(self, plan, names=None):
        self.plan = plan
        # A function that gives the names that the sets hold (`Ways.registered`), where the findings
        # of the table ask the registry for names; else None.
        self.names = names
        self.found = {}  # what was asked -> (what was found, the facts that it read)
        self.tables = {}  # what was asked -> a table with the sources that its findings consulted
        self.read_by = {}  # a fact -> what was asked of the findings that read it
        # How far the table followed the changes of the plan, and the names that it followed.
        self.followed, self.registered = 0, None

    def get(self, key, find):
        """What `find(facts)` gives. It reads the structure of the run, and adds to `facts` each name
        that it asks the registry of the sets for; the plan adds the collections whose members it
        consults."""
        if len(self.plan.structure) != self.followed or (
            self.names is not None and self.names() is not self.registered
        ):
            self.follow()
        kept = self.found.get(key)
        if kept is not None and not failures.FAST_PATHS_CHECKED:
            return kept[0]
        facts = set()
        with self.plan.consulting(facts):
            found = find(facts)
        if kept is not None:
            if found != kept[0]:
                raise InternalFault(
                    f'{key[0]}: a kept finding about the structure differs from the finding now'
                )
            return kept[0]
        self.found[key] = (found, facts)
        for fact in facts:
            self.read_by.setdefault(fact, set()).add(key)
        return found

    def table(self, key, make):
        """(the table of `key`, whether it was kept): `make()` gives a new one, which has the set
        `sources` of the dynamic collections that its findings consulted. It is dropped when the
        members of one of them change, or a value gets a definition."""
        self.follow()
        found = self.tables.get(key)
        if found is not None:
            return found, True
        found = self.tables[key] = make()
        return found, False

    def follow(self):
        """Drop what a change since the last call can make different: of the plan of the run
        (`RunPlan.structure`) or of the names that the sets hold (`names`)."""
        structure = self.plan.structure
        registered = None if self.names is None else self.names()
        if len(structure) == self.followed and registered is self.registered:
            return
        changed, everything = set(), False
        for what, about in structure[self.followed :]:
            if what == MEMBERS:
                changed.add(about)
            elif what not in UNREAD:
                everything = True  # a definition: what each value reads is found again
        self.followed = len(structure)
        before, self.registered = self.registered, registered
        if before is not None and before is not registered:
            changed.update(before[0] ^ registered[0], before[1] ^ registered[1])
        if everything:
            self.found.clear()
            self.tables.clear()
            self.read_by.clear()
            return
        for fact in changed:
            for key in self.read_by.pop(fact, ()):
                for other in self.found.pop(key)[1]:
                    if other != fact and other in self.read_by:
                        self.read_by[other].discard(key)
        for key in [key for key, table in self.tables.items() if not table.sources.isdisjoint(changed)]:
            del self.tables[key]
