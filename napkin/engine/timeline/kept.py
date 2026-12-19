"""What a run found of its structure, kept until what it read changes, and the one rule of what a
change of the plan of a run can make different.

Some findings of a run read the plan of the run: which reads of a condition move
(`Triggers.moving_reads`), which switching surfaces the settings of a set have (`Sparse`), the
prediction of a condition (`Triggers.forecasts`), a read of a round (`Triggers._read_once`), the
problem of a declared solver (`Former`). Such a finding is right until what it read changes. Each
says what it read of the plan, as a set of facts:

- the source of each dynamic collection whose members it consulted. The plan of a run gives a
  finding these sources (`RunPlan.consulting`), at the doors that read the members;
- each name that it read: its value, its definition or its scale, and each name that it is under
  (`tank.water` of `tank.water.outflow.request`, `a.use` of `a.use.actual_rate`): the stores and the
  flows that a name is of (`consulted`). A finding about the structure gives the names that it asked
  the registry of the sets for (`Kept.names`);
- each occurrence that owns a name that it read, or that the question names (`owners`), as
  (`FINISHED`, the occurrence): a value, a flow or a store of the occurrence, or a read that it
  derives;
- each table of the plan that it reads whole, as (the kind of a change of that table,): a finding
  that does not say which entries of the table it read.

The plan of a run names each change that the run makes of it (`RunPlan.structure`). The one rule of
what a change can make different is `reached`: it gives the facts that name what the change changed,
and a change can make a finding different where the finding read one of them:

- a change of the members of a dynamic collection (`MEMBERS`): its source;
- a finish of an occurrence (`FINISHED`): (`FINISHED`, the occurrence). Its formulas freeze (their
  values hold from then on), its conditions are read no more, and its flows and its stores left
  their sets;
- a definition of a value (`DEFINED`): its name and the table of the definitions. A restore of a run
  (`DEFINED`, None) gives each table again, and reaches every finding (`EVERY`);
- the declared scales that a run evaluated (`SCALED`): their names and the table of the scales;
- a setting that an occurrence opens on a flow or an endpoint that was there before (`OPENED`), an
  endpoint that a run declares of a store that was there before (`LATE`), an allocation of an
  endpoint (`RANKED`) and a store that starts to move between moments (`MOVES`): the entry (the kind,
  what it is about) and the table (the kind,).

So a finding that read the members of a collection, a name or an occurrence is made again where they
change, and at no other change; a finding that reads a table whole is made again at each change of
that table. What a finding reads of the sets themselves (the rate of a flow, the level of a store)
is no part of the plan: the course of each set that it read says where that changes
(`Way.course_of`).

What an occurrence declares is new: no finding that was made before it read it. So a start of an
occurrence changes, for what was found before, the members of the collections that it joins, the
settings that it opens on what was there before (`OPENED`), and the endpoints that it declares of
stores that were there before (`LATE`), and nothing else.

The registry of the sets gives one object for the names that its sets hold until these names change
(`Ways.registered`). A name that joins or leaves a set makes a finding different where the finding
read the name.

A finding that a run keeps from a position of the plan asks whether it holds there (`holds`), or,
for many findings at a time, through one reader of the changes (`Since`, `Kept.follow`). A `Kept`
holds findings about the structure, each with its facts. They read the definitions of values and the
settings of flows and endpoints whole (`READ`):

- a change of the members of a dynamic collection drops the findings that consulted it;
- a name that joins or leaves a set drops the findings that asked for it;
- a finish of an occurrence drops the findings about it, and the entries about it of each table
  (`forget`);
- a definition of a value, a setting that an occurrence opens, and an endpoint that a run declares
  late, drop every finding;
- an allocation and a store that starts to move drop nothing: whether a store moves is asked of the
  registry of the sets, by name. The scales that a run evaluated drop the findings that read one of
  their names, which are new where a run evaluates them.

The checked run (`failures.FAST_PATHS_CHECKED`) finds each kept finding again at each use, and a
finding that differs from the kept one is a fault of the engine.
"""

from ...program.record import occurrence_owner
from .. import failures
from ..failures import InternalFault
from .plan import DEFINED, FINISHED, LATE, MEMBERS, OPENED, SCALED

# What a change reaches where it gives each table of the plan again (a restore): every finding.
EVERY = None
# The tables that a finding about the structure reads whole (`Kept`): the definitions of the values,
# which it reads through expansions, and the settings of the flows and the endpoints.
READ = frozenset({(DEFINED,), (OPENED,), (LATE,)})


def reached(what, about):
    """What a change of the plan of a run, as `RunPlan.structure` names it, can make different: the
    facts that name what it changed (see the module), or `EVERY`. A finding that read one of these
    facts can be other than it was after the change; a finding that read none of them is not."""
    if what == MEMBERS:
        return (about,)
    if what == FINISHED:
        return ((FINISHED, about),)
    if what == DEFINED:
        return EVERY if about is None else (about, (DEFINED,))
    if what == SCALED:
        return (*about, (SCALED,))
    return ((what, about), (what,))


def holds(plan, since, facts):
    """Whether no change of the plan of a run named after the position `since` of its list
    (`RunPlan.structure`) reaches `facts` (`reached`). `facts` None: the finding read the whole plan,
    and each change reaches it."""
    structure = plan.structure
    if since == len(structure):
        return True
    if facts is None:
        return False
    for index in range(since, len(structure)):
        found = reached(*structure[index])
        if found is EVERY or not facts.isdisjoint(found):
            return False
    return True


def consulted(sources, names):
    """The facts of a finding that consulted the members of the dynamic collections `sources` and read
    `names` (see the module): each source; each name, and each name that it is under, up to a read
    that a name derives (`|`) or an item of a where (`@`); and (`FINISHED`, the occurrence) for each
    occurrence that owns one of the names (`owners`)."""
    names = set(names)
    facts = set(sources)
    facts.update(names)
    for name in names:
        cut = min((at for at in (name.find('|'), name.find('@')) if at >= 0), default=len(name))
        cut = name.rfind('.', 0, cut)
        while cut > 0:
            facts.add(name[:cut])
            cut = name.rfind('.', 0, cut)
    facts.update((FINISHED, owner) for owner in owners(names))
    return frozenset(facts)


def owners(names):
    """The occurrences that own one of `names`: of a value, a flow, a setting or a store of an
    occurrence (`yard.job#2.tank`), and of a read that it derives (`yard.job#2|sum(...)`, and an item
    of a where, `yard.job#2@a|...`: `occurrence_owner`)."""
    found = set()
    for name in names:
        owner = occurrence_owner(name)
        if owner is not None:
            found.add(owner)
    return found


class Since:
    """Whether findings that a run keeps hold (`holds`), each from the position of the plan of the run
    and the object of the names of the sets (`Ways.registered`) at which it was made or last held.
    Each change of the plan is read one time, for all the findings: the last change that reached
    each fact (`reached`). Many findings ask from one position at the end of a moment: for them, the
    facts that the changes since that position reach are one set."""

    __slots__ = ('changed', 'every', 'last', 'left', 'names', 'plan', 'read', 'registered', 'start')

    def __init__(self, plan, names):
        self.plan, self.names = plan, names
        # How many changes of the plan were read; the position of the last change that reached each
        # fact, and of the last one that reached every finding; the facts that the changes reach from
        # the position `start` to the last one read.
        self.read, self.last, self.every = 0, {}, -1
        self.start, self.changed = 0, set()
        # The names of the sets now, and the names that joined or left them since an earlier object.
        self.registered, self.left = None, {}

    def holds(self, position, registered, facts):
        """Whether no change of the plan since `position`, and no name that joined or left a set since
        the names of the sets were `registered`, reaches `facts` (`reached`). `facts` None: the
        finding read the whole plan, and each change reaches it."""
        structure = self.plan.structure
        end = len(structure)
        if position != end:
            if facts is None:
                return False
            if end != self.read:
                last, changed = self.last, set()
                for index in range(self.read, end):
                    found = reached(*structure[index])
                    if found is EVERY:
                        self.every = index
                        continue
                    changed.update(found)
                    for fact in found:
                        last[fact] = index
                self.start, self.changed, self.read = self.read, changed, end
            if self.every >= position:
                return False
            if position == self.start:
                if not self.changed.isdisjoint(facts):
                    return False
            else:
                last = self.last
                if any(last.get(fact, -1) >= position for fact in facts):
                    return False
        now = self.names()
        if registered is not now:
            if facts is None:
                return False
            if self.registered is not now:
                self.registered, self.left = now, {}
            left = self.left.get(registered)
            if left is None:
                left = self.left[registered] = (registered[0] ^ now[0]) | (registered[1] ^ now[1])
            if not left.isdisjoint(facts):
                return False
        return True


def changes(plan, position):
    """The facts reached since `position`, the occurrences that finished, and whether to rebuild
    a finding that reads the tables of `READ` whole. The recorder and `Kept` follow the same rules."""
    changed, finished = set(), set()
    for index in range(position, len(plan.structure)):
        what, about = plan.structure[index]
        found = reached(what, about)
        if found is EVERY or not READ.isdisjoint(found):
            return changed, finished, True
        changed.update(found)
        if what == FINISHED:
            finished.add(about)
    return changed, finished, False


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

    def get(self, key, find, about=()):
        """What `find(facts)` gives. It reads the structure of the run, and adds to `facts` each name
        that it asks the registry of the sets for; the plan adds the collections whose members it
        consults. `about` gives the names that the question names, when a finding is made: the
        finish of an occurrence that owns one of them drops it (`owners`)."""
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
        facts.update((FINISHED, owner) for owner in owners(about))
        self.found[key] = (found, facts)
        for fact in facts:
            self.read_by.setdefault(fact, set()).add(key)
        return found

    def table(self, key, make, about=()):
        """(the table of `key`, whether it was kept): `make()` gives a new one, which has the set
        `sources` of the dynamic collections that its findings consulted, and `forget(occurrences)`,
        which drops its entries about these occurrences. It is dropped when the members of one of its
        sources change, or a value gets a definition, or an occurrence that owns one of the names
        `about` (those that `key` names) finishes; an occurrence that finishes drops the entries
        about it."""
        self.follow()
        found = self.tables.get(key)
        if found is not None:
            return found, True
        found = self.tables[key] = make()
        found.sources.update((FINISHED, owner) for owner in owners(about))
        return found, False

    def follow(self):
        """Drop what a change since the last call can make different (`reached`): of the plan of the
        run (`RunPlan.structure`) or of the names that the sets hold (`names`). Each finding reads the
        tables of `READ` whole."""
        structure = self.plan.structure
        registered = None if self.names is None else self.names()
        if len(structure) == self.followed and registered is self.registered:
            return
        changed, finished, everything = changes(self.plan, self.followed)
        self.followed = len(structure)
        before, self.registered = self.registered, registered
        if before is not None and before is not registered:
            changed.update(before[0] ^ registered[0], before[1] ^ registered[1])
        if everything:
            self.found.clear()
            self.tables.clear()
            self.read_by.clear()
            return
        read_by = self.read_by
        for fact in changed:
            for key in read_by.pop(fact, ()):
                for other in self.found.pop(key)[1]:
                    keys = read_by.get(other)
                    if keys is not None:
                        keys.discard(key)
                        if not keys:
                            del read_by[other]
        for key in [key for key, table in self.tables.items() if not table.sources.isdisjoint(changed)]:
            del self.tables[key]
        if finished:
            for table in self.tables.values():
                table.forget(finished)
