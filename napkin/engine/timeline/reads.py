"""The names of an expression as its evaluation reads them (spec, "since(e) is an ordinary duration":
Boolean operators short-circuit left to right, and a conditional evaluates only its selected side).

The code of a node (`napkin/core/evaluation`) reads a name only where its evaluation gets to it: the
side of `a if c else b` that the test selects, and the terms of `and` and `or` up to the one that
decides. `Reads` is the environment that gives each name then, and not before: it reads the name
from the run (or from a record) when the evaluation first asks for it, and keeps it. So a read that
has no value, on a side that is not taken, never happens and fails nothing, and a draw there draws
nothing (`chance.py`). A value that is `Unavailable` (D7) raises its reason where it is read.

Each evaluation of an expression of the engine reads its names through `Reads`: in a stage, at an
entry, in a condition, in a setting or a formula of each way of running, in the test of a collection,
at the start of a run, and in the reader of a record. An evaluation over arrays (`napkin/core/arrays`)
asks for each column as it gets to it, so a column that no instance's branch reads is never made.

What an evaluation read is what it asked for: `Reads.found` (with `t`), which the reader of a record
keeps for each value at each time that it evaluates (`record.Reader`), so a report says exercised for
what a value read, and not for a side that it did not take. Of an evaluation that it did not see (a
rate, a guard or a condition that the run evaluated), a reader knows only what every evaluation of
the expression reads (`napkin.program.proofs.always`): the names outside the sides of a choice and
the later terms of `and`, `or` and a chain of comparisons.
"""

from __future__ import annotations

from collections.abc import Mapping

from ...core import expr as nodes
from ...core.errors import ExpressionError, digits
from ...core.evaluation import checked_value
from ...core.units import UnitRegistry, UnitSystem
from ...program.record import Unavailable
from ..failures import InternalFault, Pending, SimulationError

_MISSING = object()


class Held:
    """The value of a name whose computation failed: any use of it raises that failure, so a value
    that no read takes fails nothing, as a lazy read would. An evaluation of the network holds the
    failure of a name in its environment (`sparse._Evaluation`), and the answers that a set publishes
    where the run arrives at a moment hold the failure of their evaluation (`Ways.publish`), which a
    read of one of them raises (`Ways.shared_value`)."""

    __slots__ = ('problem',)

    def __init__(self, problem):
        self.problem = problem

    def _raise(self, *_):
        raise self.problem

    __float__ = __bool__ = __index__ = __int__ = __neg__ = __pos__ = __abs__ = _raise
    __add__ = __radd__ = __sub__ = __rsub__ = __mul__ = __rmul__ = _raise
    __truediv__ = __rtruediv__ = __floordiv__ = __rfloordiv__ = __mod__ = __rmod__ = _raise
    __pow__ = __rpow__ = __lt__ = __le__ = __gt__ = __ge__ = __eq__ = __ne__ = _raise
    __hash__ = object.__hash__


class Dependencies(dict):
    """One lazy read at time t. The evaluator supplies two operations: lookup(name, known)
    reads a leaf or asks known.read for a dependency, and derive(name, known) computes a
    missing dependency on the stack of fold.walked. A dependency can be a whole column."""

    __slots__ = ('derive', 'lookup', 't', 'waiting')

    def __init__(self, t, derive, lookup):
        self.t, self.derive, self.lookup = t, derive, lookup
        self.waiting = set()

    def read(self, name):
        found = self.get(name, _MISSING)
        if found is _MISSING:
            raise Pending(name)
        if type(found) is Held:
            raise found.problem
        return found

    def evaluate(self, name, expression, observations=None):
        """Retry only after supplying the requested dependencies. Each expression keeps
        the leaves it already read. A batch can include failures its caller never reads."""
        own = {}
        asked = observations.setdefault(name, {}) if observations is not None else None

        def read(each):
            if asked is not None:
                asked[each] = None
            found = own.get(each, _MISSING)
            if found is _MISSING:
                found = own[each] = self.lookup(each, self)
            return found

        self.waiting.add(name)
        try:
            while True:
                try:
                    return expression(read)
                except Pending as pending:
                    missing = pending.names
                for each in missing:
                    if each in self:
                        continue
                    if each in self.waiting:
                        raise SimulationError(
                            f'{each}: a value that reads itself at t = {digits(self.t)} h',
                            kind='reads_itself',
                        )
                    try:
                        self[each] = yield self.derive(each, self)
                    except Exception as problem:
                        if isinstance(problem, InternalFault):
                            raise
                        self[each] = Held(problem)
        finally:
            # An array evaluation can retry failed columns one row at a time.
            self.waiting.discard(name)


# What a kept read of a round reads besides the names of values (`Run.reading`, `Triggers._read_once`):
# the state of the ways, which changes where `Ways.version` grows, and a draw, which no kept answer
# gives again.
THE_WAYS = object()
DRAWN = object()


class Reads(Mapping):
    """The names `names` of a node, each read with `read(name)` when the evaluation first asks for it,
    and the time `t` (none when `t` is None)."""

    __slots__ = ('found', 'names', 'read')

    def __init__(self, names, read, t=None):
        self.names, self.read = names, read
        self.found = {} if t is None else {'t': float(t)}

    def __getitem__(self, name):
        found = self.found.get(name, _MISSING)
        if found is _MISSING:
            if name not in self.names:
                raise KeyError(name)
            found = self.read(name)
            if isinstance(found, Unavailable):
                raise ExpressionError(found.reason)
            self.found[name] = found
        return found

    def for_scale(self, node):
        """A named operand's formula can choose an arm using names outside its caller."""
        names = nodes.names(node)
        if names <= self.names:
            return self
        extended = Reads(self.names | names, self.read)
        extended.found = self.found
        return extended

    def __contains__(self, name):
        return name in self.found or name in self.names

    def __iter__(self):
        return iter({*self.found, *self.names})

    def __len__(self):
        return len({*self.found, *self.names})


def lazily(node, read, units, t=None):
    """The value of a node whose names are read with `read(name)` as its evaluation asks for them:
    the checked value of the node (`evaluation.checked_value`), whose failures name the expression.
    The node is a node of the engine, so it passes none of the checks of a source that a program
    writes (`expressions.evaluate`)."""
    registry = units if isinstance(units, UnitRegistry) else UnitSystem(units)
    return checked_value(node, Reads(nodes.names(node), read, t), registry)


def decided(node, formula, value, compared, kept=None):
    """The answer of a condition, decided through its boolean structure as the language reads it: a
    name through the boolean formula that defines it, the terms of `and` and `or` up to the one that
    decides, the selected side of a choice, and a membership as its chain `lo <= x <= hi`, once the
    membership itself is evaluated (a reversed interval fails by name). This is the one walk of a
    condition that answers it: the truth of a condition (`Triggers._truth`) and its near-ties
    (`moment.near_ties`) differ in how they read a part, which they give:

    - `formula(name)`: the node of the boolean formula that the name reads through, or None;
    - `value(part)`: the answer of a part with no boolean structure (a name, a constant, a call);
    - `compared(chain)`: the answer of a chain of comparisons.

    With `kept`, a list that `compared` adds to (what it found of the comparisons that it read), the
    list holds at the end what the parts that decide the answer added: every term of a true `and`
    or of a false `or`, since each one turned the other way would turn the answer; else only the
    term that stopped it.

    It is a computation of `fold.walked`: each part through a boolean formula is one that it yields,
    so a chain of them is no limit of Python's."""
    if isinstance(node, nodes.Ref):
        found = formula(node.name)
        if found is not None:
            return (yield decided(found, formula, value, compared, kept))
        return value(node)
    if isinstance(node, nodes.BoolOp):
        decides = node.op == 'or'  # the answer of a term that decides the whole
        start = 0 if kept is None else len(kept)
        for part in node.values:
            mark = 0 if kept is None else len(kept)
            if bool((yield decided(part, formula, value, compared, kept))) == decides:
                if kept is not None:
                    del kept[start:mark]
                return decides
        return not decides
    if isinstance(node, nodes.Unary) and node.op == 'not':
        return not (yield decided(node.operand, formula, value, compared, kept))
    if isinstance(node, nodes.IfElse):
        test = yield decided(node.test, formula, value, compared, kept)
        return (yield decided(node.body if test else node.orelse, formula, value, compared, kept))
    membership = nodes.membership(node)
    if membership is not None:
        value(node)
        return (yield decided(membership[0], formula, value, compared, kept))
    if isinstance(node, nodes.Compare):
        return compared(node)
    return value(node)
