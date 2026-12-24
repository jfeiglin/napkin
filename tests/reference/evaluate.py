"""Reading an expression against a state.

One evaluator serves four readers:

- a stage, a guard or an initializer reads plain values at the present instant; a request or a capacity
  of a flow, a leg or an endpoint, a rate, reads each ordered comparison, key of a keyed read and order
  of two keys within its band on the side in force (`Run.in_force`, `sided`), also through the formulas
  and the keyed reads that it reads: the value that the step of the flow uses then;
- a report reads the same way from a recorded frame; a request or a capacity of a flow, a leg or an
  endpoint, a rate, reads each ordered comparison, key of a keyed read and order of two keys that the
  step of the frame read on the side that it read (`View.sides`, `sided`), also through the formulas
  and the keyed reads that it reads: the value that the step used, also within the band;
- the assembly of a solve reads its own unknowns as symbols (`Lin`), so that a constraint or an
  objective comes out as rows;
- the search for the next moment reads `t`, each moving store and each moving rate as a polynomial
  in the time since the moment (mode 'germ'). A comparison then answers for the instants just
  after the moment, and notes the first time at which its answer can change: the root of its
  difference, or where the difference leaves its band (`order`). An ordered comparison of a rate,
  or a key of a keyed read and the order of two keys, that the step before held on a side keeps that
  side within its band where the difference goes on moving in the direction in which it moved at the
  end of that step, and its answer changes at its root (`kept_side`): the side from which the state
  comes, then the side to which it crossed. Where the moment stops the difference or turns it, the
  step starts on the band, where the two operands are equal. A look of a moment that reads the
  stores held still, before it knows how they move after the moment (the first look of a settling,
  `Run.carried`), reads such a comparison of a rate within its band on the side in force, as a read
  at the present does (`Run.in_force`). Where the stores move after the moment, the settling reads
  it again with the motion; where nothing moves, that read stands. For a comparison of a watched
  condition (a trigger, a reset, a gate or an assertion), it is the entry of the difference into its
  band where that changes the answer, more than the crossing tolerance before the root (`entry`);
  within its band, at its root too where the difference moves to a side on which the answer is
  another, it answers as within the band up to the exit from the band on that side, where its answer
  changes just after the moment of the exit. A rate that the condition reads reads its own
  comparisons as its step does, not with the band of the condition (change 46). A key of a keyed
  read that a watched condition reads outside a rate is read as a formula that is no rate reads it:
  the read selects a member from the entry of the key into the band of the member's key (`keyed`),
  as a keyed read by the time does from the entry of the time into the band of a key time, and
  keeps it up to the exit of the key from that band below, where its answer changes just after the
  moment of the exit (a condition that holds there acts at the first float time past it,
  `Run._stops`); a rate reads it at the root, as its step does.

There is no absent value (decision D4). A field declared without a value fails when it is read; a
setting of a flow or an endpoint that the model left out reads as its default (a request of zero,
proportional sharing) or fails (a capacity, which then sets no limit). Stages and firings read the
rates and results last shared, at the moment's time. Setup has no shared value to read.
"""

import itertools
import math
from dataclasses import dataclass, field
from fractions import Fraction
from types import SimpleNamespace

from .errors import Diagnostic, NotCovered, RunFailed
from .model import E, Unknown, scale_of, show
from .order import Lin, Rel, relation
from .poly import Poly, first_positive_together, plain, poly

# --- what an expression can name while a model runs -------------------------------------------------


@dataclass(eq=False)
class Ent:
    """One entity of the run."""

    id: str
    template: object
    number: int


@dataclass(eq=False)
class Occ:
    """One occurrence: one start of a bound event."""

    number: int
    ent: Ent
    event: object
    ordinal: int  # 1 for the first start of this bound event, 2 for the second
    args: tuple
    step: int = 0
    due: object = None  # the time of its next stage, when one is scheduled
    waiting: bool = False  # at an `until` gate
    met_stores: set[str] = field(default_factory=set)  # locals met by a live flow or committed move

    @property
    def label(self):
        """The name of the occurrence, such as `grinder.refill#2`."""
        return f'{self.ent.id}.{self.event.name}#{self.ordinal}'


@dataclass(frozen=True)
class Cell:
    """A stored value: a field of an entity, a local of an occurrence, a setting of a flow."""

    owner: object
    name: str


@dataclass(frozen=True)
class End:
    """`store.outflow` or `store.inflow`."""

    cell: Cell
    side: str


@dataclass(frozen=True)
class Res:
    """A flow, leg or endpoint rate, a served fraction, a solved field or a solver's own result."""

    var: tuple


@dataclass(frozen=True)
class Sol:
    """A solver declared on an entity."""

    ent: Ent
    name: str


@dataclass(eq=False)
class Bound:
    """An event bound to its receiver."""

    ent: Ent
    event: object


@dataclass(eq=False)
class FlowRT:
    """A flow of the run. kind: 'directed', 'reversible' or 'legs'."""

    number: int
    decl: object
    owner: object
    scope: object
    kind: str
    src: object = None  # a Cell, or None for SOURCE
    dst: object = None  # a Cell, or None for SINK
    legs: dict = field(default_factory=dict)
    label: str = ''


@dataclass(eq=False)
class LegRT:
    """One leg: `forward` or `backward` of a reversible flow, or a named leg."""

    number: int
    flow: FlowRT
    name: str
    src: object
    dst: object
    decl: object = None

    @property
    def label(self):
        """The name of the leg, such as `net.link.forward`."""
        return f'{self.flow.label}.{self.name}'


@dataclass
class Scope:
    """Where names resolve: the receiver, the occurrence, and extra names (captures, solver inputs)."""

    this: object = None
    occ: object = None
    extra: dict = field(default_factory=dict)


@dataclass(eq=False)
class FormulaV:
    """A retained calculation with the scope that it was written in."""

    expr: E
    scope: Scope


@dataclass(eq=False)
class Pending:
    """A starting value that setup has not computed yet."""

    compute: object
    busy: bool = False


class Unset:
    """What a field declared without a value holds. It is no model value: a read of it fails."""

    def __repr__(self):
        return 'unset'


UNSET = Unset()


@dataclass(frozen=True)
class Failed:
    """The recorded reason why a formula of an occurrence could not be evaluated at its finish
    (decision D7). A read of the frozen field raises it again."""

    reason: str


@dataclass(frozen=True)
class Dist:
    """A distribution. For 'categorical', `params` holds (member, probability) pairs in declared order."""

    kind: str
    params: tuple


@dataclass(frozen=True)
class Alloc:
    """An allocation value: priority classes of connections, first class first."""

    classes: tuple


class Coll:
    """A collection of (key, key owner, current value) triples.
    Projection changes the value and retains the owner of the key. Rekeying makes the current
    member the owner, whose field supplies the comparison scale and whose creation breaks ties."""

    __slots__ = ('items', 'key_field', 'source')

    def __init__(self, items, key_field=None):
        self.items = tuple(items)
        self.key_field = key_field
        self.source = None


@dataclass
class Departure:
    """A grouped comparison and the outgoing side to read while the incoming crumb remains."""

    at: Fraction
    through: Fraction
    gap: Fraction
    side: int
    curve: Poly | None = None


@dataclass
class KeptSide:
    """The side that a step held for an ordered comparison of a rate, or for a key of a keyed read
    (`Ev.kept_side`): the time at which the step ends, the difference of the comparison there, the side,
    1 or -1, and the direction in which the difference moved there, 1 or -1 (`Ev.motion`)."""

    at: Fraction
    gap: Fraction
    side: int
    direction: int


class _Boundary:
    def __init__(self, name):
        self.name = name

    def __repr__(self):
        return self.name


SOURCE, SINK = _Boundary('SOURCE'), _Boundary('SINK')
ITEM = '<item>'  # the bare name of the member that the test of a `where` is about; no model can spell it
# The failure of a membership whose interval is reversed when it is read, by the words that every
# evaluator of a program gives it.
REVERSED = 'the interval of a membership test is reversed'
REVERSED_CLIP = 'the interval of a clip is reversed'


# The functions whose value is no fraction, on floats; `pow` is `x ** n`.
FUNCTIONS = {
    'exp': math.exp,
    'expm1': math.expm1,
    'ln': math.log,
    'log1p': math.log1p,
    'sqrt': math.sqrt,
    'erf': math.erf,
    'pow': math.pow,
}


# The side of its band (1 above, -1 below) from which a difference that enters the band changes the
# answer of its comparison: `x >= 5 L` changes where `x` comes into the band from below
# (docs/language/numerics.md, "The band rule").
EDGES = {'>=': (-1,), '<': (-1,), '<=': (1,), '>': (1,), '==': (-1, 1), '!=': (-1, 1)}


def _difference(x, y):
    """The difference of two operands, as a polynomial in the time since the moment where one moves."""
    return plain(poly(x) - poly(y)) if isinstance(x, Poly) or isinstance(y, Poly) else x - y


def _rate(p, tau):
    """The rate of change of the polynomial `p` at the time `tau` after the moment."""
    return sum((k * c * tau ** (k - 1) for k, c in enumerate(p.c) if k), Fraction(0))


def kept(values):
    """Every distinct value of a selection, including possible divisors after an offset."""
    return tuple(dict.fromkeys(values))


def largest(values):
    """The size of a number that no quantity supplies: the largest of its values; one, the size of its
    unit, where the run gives it."""
    return Fraction(1) if values is None else max((abs(value) for value in values), default=Fraction(0))


class NeedsSettle(Exception):
    """A delay reads a computed result: its evaluation finishes after the round settles."""


class View:
    """The state that an expression reads: the live state of a run, or a recorded frame."""

    def __init__(self):
        self.t = Fraction(0)
        self.cells = {}  # Cell -> value
        self.results = None  # var -> value of the last settlement. None before the first one.
        self.occs = {}  # (Ent, event name) -> list of Occ
        self.live = []  # the flows that are connected now, in creation order
        self.made = []  # every flow made so far, in creation order
        self.entered = {}  # Cell -> the time at which it took its value
        self.bounds = {}  # Cell -> (lo, hi)
        self.held_drifts = set()  # held stocks that book a physical net below the release threshold
        self.levels = {}  # Cell -> Poly, the level of a moving store after this moment
        self.rates = {}  # var -> Poly, a rate after this moment
        # The side that the step from this moment read in each ordered comparison of a rate, key of a
        # keyed read and order of two keys (`Ev.sided`), by its key (`Ev.contact_key`): a rate that a
        # report reads from the frame reads them (`Ev.cell`).
        self.sides = {}

    def copy(self):
        """A copy that later changes of this view leave as it is: a frame of the record."""
        v = View()
        v.t, v.cells = self.t, dict(self.cells)
        v.results = None if self.results is None else dict(self.results)
        v.occs = {k: list(o) for k, o in self.occs.items()}
        v.live, v.entered, v.bounds = list(self.live), dict(self.entered), dict(self.bounds)
        v.made = list(self.made)
        v.levels, v.rates = dict(self.levels), dict(self.rates)
        v.held_drifts = self.held_drifts.copy()
        v.sides = dict(self.sides)
        return v


def label(x):
    """The name of a run object, for a message."""
    if isinstance(x, Cell):
        return f'{label(x.owner)}.{x.name}'
    if isinstance(x, End):
        return f'{label(x.cell)}.{x.side}'
    if isinstance(x, Sol):
        return f'{x.ent.id}.{x.name}'
    if isinstance(x, Ent):
        return x.id
    if isinstance(x, tuple):  # a var
        if x[0] == 'local':
            return f'{label(x[1])}.{x[2]}'
        return label(x[1]) + {'rate': '.actual_rate', 'frac': '.served_fraction', 'cell': ''}[x[0]]
    return getattr(x, 'label', None) or repr(x)


def _rate_setting(c):
    """Whether a cell is a rate: the request or the capacity of a flow, a leg or an endpoint."""
    return c.name in ('request', 'capacity') and isinstance(c.owner, (FlowRT, LegRT, End))


@dataclass
class InForce:
    """The sides of the comparisons of the rates in force at the present (`Run.in_force`), by the key of
    each comparison (`Ev.contact_key`), and whether a value that the step into the moment moved meets a
    comparison where it gets there (`arriving`: the opening stages of a moment, before its settling)."""

    sides: dict
    arriving: bool

    def get(self, key):
        return self.sides.get(key)


class Ev:
    """An evaluator: one state, one scope, one mode."""

    numeric = False  # whether it reads curves (`numeric.NumericEv`)

    def __init__(
        self,
        run,
        view,
        scope,
        mode='instant',
        tx=None,
        unknowns=None,
        shared=None,
        may_draw=False,
        defer=False,
        owner=None,
    ):
        self.run, self.view, self.scope, self.mode, self.tx = run, view, scope or Scope(), mode, tx
        self.unknowns = unknowns
        self.operands = {}
        self.formula_scopes = {}
        self.shared = shared or SimpleNamespace(
            stops=[],
            contacts=[],
            contact_reads=None,
            strict=False,
            positive=True,
            watched=False,
            busy=[],
            may_draw=may_draw,
            defer=defer,
            in_formula=0,
            rating=0,  # how deep the evaluation is in rates (`_rate_setting`)
            probing_faces=False,
            reading=None,  # the sides of the step of a frame that a report reads (`View.sides`)
            rate_sides=None,  # those sides, in the evaluation of a rate that the report reads
            owner=owner,  # the firing of a trigger that executes this evaluation, if any (R-A2-17)
        )

    def fork(self, scope):
        """The same evaluator in another scope."""
        return self.run.Ev(self.run, self.view, scope, self.mode, self.tx, self.unknowns, self.shared)

    # --- the three ways to read ------------------------------------------------------------------

    def ref(self, e):
        """What an expression names: a cell, a flow, a collection, or a plain value."""
        if e._k == 'call':  # a call needs its node: it is the site of a draw
            return self._call(e, *e._a)
        return getattr(self, '_' + e._k)(*e._a)

    def val(self, e):
        """The value of an expression."""
        target = self.ref(e)
        if isinstance(target, Coll) and e._k in ('where', 'call', 'attr'):
            # A named view keeps the source of its possible members, including excluded rows.
            target.source = e, self.scope
        if e._k in ('name', 'attr') or isinstance(target, Coll):
            self.operands[id(e)] = target
        return self.deref(target)

    def num(self, e):
        """The value of an expression that must be a number."""
        v = self.val(e) if isinstance(e, E) else self.deref(e)
        if isinstance(v, (bool, str)) or not isinstance(v, (Fraction, Poly, Lin, int)):
            raise RunFailed(f'{show(e)} must be a number, and is {v!r}')
        return v

    def truth(self, e):
        """A condition that decides something: it must be yes or no."""
        v = self.val(e)
        if not isinstance(v, bool):
            raise RunFailed(f'the condition {show(e)} is not yes or no: {v!r}')
        return v

    def deref(self, x):
        """The value that a reference names: a cell read, a result read, or itself."""
        if isinstance(x, Cell):
            return self.cell(x)
        if isinstance(x, Res):
            return self.result(x.var)
        return x

    def raw(self, c):
        """What a cell holds, as stored: a value, a formula, or None for a setting left out."""
        if self.tx is not None and c in self.tx.writes:
            v = self.tx.writes[c]
        elif c in self.view.cells:
            v = self.view.cells[c]
        else:
            raise RunFailed(f'{label(c)} does not exist')
        return self.run.force(c) if isinstance(v, Pending) else v

    def cell(self, c):
        """The value of a cell: a stored value, a formula evaluated now, or an unknown of the solve."""
        if self.unknowns is not None and ('cell', c) in self.unknowns:
            return Lin.var(('cell', c))
        if c in self.run.solved_cells:
            return self.result(('cell', c))
        v = self.raw(c)
        if v is None:  # a setting of a flow or an endpoint that the model left out
            if c.name == 'request':
                return Fraction(0)
            if c.name == 'allocation':
                return Alloc(())
            raise RunFailed(f'{label(c)} is not declared: it sets no limit and has no value to read')
        if v is UNSET:
            raise RunFailed(f'{label(c)} is read before it has a value')
        if isinstance(v, Failed):
            raise RunFailed(v.reason)
        if isinstance(v, FormulaV):
            if c in self.shared.busy:
                raise Diagnostic(f'the formula {label(c)} reads itself')
            self.shared.busy.append(c)
            self.shared.in_formula += 1
            rate = _rate_setting(c)
            self.shared.rating += rate
            sides, watched = self.shared.rate_sides, (self.shared.watched, self.shared.strict)
            if sides is None and rate:
                if self.shared.reading is not None:
                    # A rate that a report reads: the value that the step of the frame used (`sided`).
                    self.shared.rate_sides = self.shared.reading
                elif self.mode == 'instant' and self.unknowns is None and self.view is self.run.view:
                    # A rate that the run reads at the present: the value that its step uses (`sided`).
                    self.shared.rate_sides = self.run.in_force()
                elif self.mode == 'germ':
                    # A rate that a watched condition reads after the moment (a trigger, a reset, a gate
                    # or an assertion): the value that its step uses, so its own comparisons read as the
                    # step reads them (`sided`), not with the band of the condition (change 46).
                    self.shared.watched = self.shared.strict = False
            try:
                evaluator = self.formula_scopes[c] = self.fork(v.scope)
                return evaluator.val(v.expr)
            finally:
                self.shared.busy.pop()
                self.shared.in_formula -= 1
                self.shared.rating -= rate
                self.shared.rate_sides = sides
                self.shared.watched, self.shared.strict = watched
        if self.shared.contact_reads is not None and c in self.run.stores:
            self.shared.contact_reads.add(c)
        if self.mode == 'germ' and c in self.view.levels:
            level = self.view.levels[c]
            return level(0) if self.shared.probing_faces and c in self.view.held_drifts else plain(level)
        return v

    def setting(self, c):
        """A setting of a flow or an endpoint as the network reads it: None when it was left out.
        Either way it is an input of the calculation that reads it."""
        if c not in self.view.cells and not (self.tx is not None and c in self.tx.writes):
            return None
        return None if self.raw(c) is None else self.cell(c)

    def result(self, var):
        """A computed result: a rate, a served fraction, or an unknown of a solver."""
        if self.unknowns is not None and var in self.unknowns:
            return Lin.var(var)
        if self.shared.defer:
            raise NeedsSettle()
        if self.view.results is None:
            raise RunFailed(f'{label(var)} is read before its first solve')
        owner = var[1]
        if isinstance(owner, End):
            flows = (
                self.view.live
                if self.unknowns is not None
                else (key[1] for key in self.view.results if isinstance(key[1], FlowRT))
            )
            return sum((self.result(('rate', c)) for c, _ in self.run.incident(flows, owner)), Fraction(0))
        if isinstance(owner, LegRT):
            if owner.decl is None:
                rate = self.result(('rate', owner.flow))
                return self.pos(rate if owner.name == 'forward' else -rate)
            fraction = ('frac', owner.flow)
            if self.unknowns is not None and fraction in self.unknowns:
                return Lin.var(fraction) * self.cell(Cell(owner, 'request'))
            if self.run.settling:
                self.run.pull(fraction)
        elif self.run.settling:
            self.run.pull(var)
        if var in self.view.rates:
            if self.shared.contact_reads is not None and not self.view.rates[var].constant:
                self.shared.contact_reads.add(var)
            if self.mode == 'germ':
                return plain(self.view.rates[var])
        if var in self.view.results:
            return self.view.results[var]
        if var[0] in ('rate', 'frac'):
            return Fraction(0)  # the last settlement included no such flow
        if var[0] == 'cell':
            return self.view.cells[var[1]]
        raise RunFailed(f'{label(var)} is read before its first solve')

    # --- leaves ----------------------------------------------------------------------------------

    def _const(self, v):
        return v

    def _this(self):
        if self.scope.this is None:
            raise RunFailed('`this` has no entity here')
        return self.scope.this

    def _t(self):
        if self.shared.contact_reads is not None:
            self.shared.contact_reads.add('t')
        return Poly([self.view.t, 1]) if self.mode == 'germ' else self.view.t

    def _name(self, n):
        s, run = self.scope, self.run
        if n in s.extra:
            return s.extra[n]
        if s.occ is not None:
            part = run.any_part(s.occ, n) if s.occ.ordinal < 0 else None  # `Run.any_occurrence`
            if part is not None:
                return part
            c = Cell(s.occ, n)
            if c in self.view.cells or (self.tx is not None and c in self.tx.writes):
                return c
            if (s.occ, n) in run.flow_at:
                return run.flow_at[s.occ, n]
        if n in run.ents:
            return run.ents[n]
        if n in run.model.templates:
            return ('template', n)
        if n in run.tables:
            return ('table', n)
        if n == 'SOURCE':
            return SOURCE
        if n == 'SINK':
            return SINK
        raise RunFailed(f'the name {n} is not known here')

    def _attr(self, base, name):
        return self.attr(self.ref(base), name)

    def _member(self, id):
        """A member named by its id (`sites.clinic`), whatever names the scope has."""
        if id not in self.run.ents:
            raise RunFailed(f'no member is named {id!r}')
        return self.run.ents[id]

    def natural_collection(self, members):
        """A collection with the natural key that the run gives each member."""
        return Coll((self.run.key_of(m, self.view), m, m) for m in members)

    def _instances(self, template):
        """`Template.instances`, keyed by creation number."""
        return self.natural_collection(x for x in self.run.ents.values() if x.template.name == template)

    def _occurrence(self, receiver, event, n):
        """The start number n, from 0, of an event on a receiver: `tank.receive#0` in a key."""
        occs = self.view.occs.get((self._member(receiver), event), [])
        if n >= len(occs):
            raise RunFailed(f'{receiver}.{event}#{n} has not started by t = {self.view.t} h')
        return occs[n]

    def _where(self, source, test):
        """`source.where(test)`: the members for which the test holds, with their keys. The test
        reads the member as the bare name `ITEM`, and the enclosing scope as it is."""
        c = self.val(source)
        if not isinstance(c, Coll):
            raise RunFailed(f'{show(source)}.where(...) needs a collection')
        kept = []
        for item in c.items:
            scope = Scope(self.scope.this, self.scope.occ, {**self.scope.extra, ITEM: item[2]})
            if self.fork(scope).truth(test):
                kept.append(item)
        return Coll(kept, c.key_field)

    def attr(self, obj, name):
        """The field, flow, event, solver or setting called `name` of what `obj` names."""
        run, view = self.run, self.view
        if isinstance(obj, Cell):
            if name in ('outflow', 'inflow'):
                return End(obj, name)
            obj = self.cell(obj)
        if isinstance(obj, Res):
            obj = self.result(obj.var)
        if isinstance(obj, Coll):
            return Coll(((k, m, self.attr(v, name)) for k, m, v in obj.items), obj.key_field)
        if isinstance(obj, Ent):
            c = Cell(obj, name)
            if c in view.cells:
                return c
            if (obj, name) in run.flow_at:
                return run.flow_at[obj, name]
            for ev in obj.template.events:
                if ev.name == name:
                    return Bound(obj, ev)
            if any(s.name == name for s in obj.template.solvers):
                return Sol(obj, name)
        elif isinstance(obj, Occ):
            part = run.any_part(obj, name) if obj.ordinal < 0 else None  # `Run.any_occurrence`
            if part is not None:
                return part
            c = Cell(obj, name)
            if c in view.cells or (self.tx is not None and c in self.tx.writes):
                return c
            if (obj, name) in run.flow_at:
                return run.flow_at[obj, name]
        elif isinstance(obj, Bound):
            if name == 'occurrences':
                return self.natural_collection(view.occs.get((obj.ent, obj.event.name), ()))
        elif isinstance(obj, FlowRT):
            if name in obj.legs:
                return obj.legs[name]
            if obj.kind == 'legs':
                if name == 'served_fraction':
                    return Res(('frac', obj))
                raise Diagnostic(
                    f'{obj.label}.{name}: a flow with legs has no {name}; read a leg, or served_fraction'
                )
            if name == 'actual_rate':
                return Res(('rate', obj))
            if name in ('capacity', 'request'):
                return Cell(obj, name)
            if name in ('source', 'sink'):
                end = obj.src if name == 'source' else obj.dst
                return end if end is not None else (SOURCE if name == 'source' else SINK)
        elif isinstance(obj, LegRT):
            if name == 'actual_rate':
                return Res(('rate', obj))
            if name == 'request':
                if obj.decl is not None:
                    return Cell(obj, 'request')
                q = self.cell(Cell(obj.flow, 'request'))  # a leg view of a reversible flow
                return self.pos(q if obj.name == 'forward' else -q)
            if name == 'capacity':
                return Cell(obj if obj.decl is not None else obj.flow, 'capacity')
            if name in ('source', 'sink'):
                return obj.src if name == 'source' else obj.dst
        elif isinstance(obj, End):
            if name == 'flows':
                return self.natural_collection(x for x, _ in run.incident(view.live, obj))
            if name == 'actual_rate':
                return Res(('rate', obj))
            if name in ('capacity', 'request', 'allocation'):
                c = Cell(obj, name)
                if c not in view.cells and not (self.tx is not None and c in self.tx.writes):
                    view.cells[c] = None  # a setting that the model left out, until a stage writes one
                return c
        elif isinstance(obj, Sol):
            return Res(('local', obj, name))
        elif isinstance(obj, Dist):
            return run.describe(obj, name)
        elif isinstance(obj, tuple) and obj[0] == 'template' and name == 'instances':
            return self._instances(obj[1])
        elif isinstance(obj, tuple) and obj[0] == 'table' and f'{obj[1]}.{name}' in run.ents:
            return run.ents[f'{obj[1]}.{name}']
        raise RunFailed(f'{label(obj)} has no {name}')

    def pos(self, x):
        """max(x, 0) in the mode of this evaluator."""
        if isinstance(x, Lin):
            return collapse(x.positive())
        if isinstance(x, Poly):
            return x if self.sign(x) > 0 else Fraction(0)
        return max(x, Fraction(0))

    def contact_key(self, operands):
        return self.scope.this, self.scope.occ, self.scope.extra.get(ITEM), *operands

    def outgoing(self, d, operands):
        if self.mode != 'germ' or not self.run.departures or operands is None:
            return None
        kept = self.run.departures.get(self.contact_key(operands))
        if kept is None:
            return None
        initial = d(0) if isinstance(d, Poly) else d
        if kept.at != self.view.t or not initial:
            return None
        if initial != kept.gap:
            # A stage or checkpoint edit changed an operand before re-sharing.
            return None
        if isinstance(d, Poly):
            kept.curve = d
            return (d - initial).sign_after() or kept.side
        return kept.side

    def kept_side(self, key, x, y, operands):
        """The side that the step before this moment held for the ordered comparison `key` of a rate, or
        of two keys of a keyed read, of `x` and `y` (`Run.kept_sides`), where the difference at the
        moment is the one at the end of that step and goes on moving in the direction in which it moved
        there (`motion`); else 0. A stage, an edit or a contact that changed what it compares starts it
        again, as at the start of the run; so does a moment that stops the difference or turns it."""
        kept = self.run.kept_sides.get(key)
        d = _difference(x, y)
        initial = d(0) if isinstance(d, Poly) else d
        if kept is None or kept.at != self.view.t or kept.gap != initial:
            return 0
        return kept.side if self.motion(x, y, operands, 0) == kept.direction else 0

    def motion(self, x, y, operands, tau):
        """The direction in which the difference of `x` and `y` moves at the time `tau` after the moment:
        1 or -1 where the rates of the two differ by more than their comparison band (the comparison
        factor times the largest of the floor of the comparison, per hour, and the two rates), else 0:
        at rest (docs/language/numerics.md, "The band rule")."""
        rates = [_rate(poly(value), tau) for value in (x, y)]
        width = self.band(*operands, *rates)
        change = rates[0] - rates[1]
        return 1 if change > width else -1 if change < -width else 0

    def sided(self, x, y, operands, edges=()):
        """The order of `x` and `y` (`order`; `edges`: of a watched condition). In a rate, with the side
        that the step before held (`kept_side`), which the next moment keeps where the difference goes on
        moving (`Run.kept_sides`): a comparison of numbers, a key of a keyed read and the order of two
        keys. A rate that a report reads from a frame reads the side that the step of the frame read
        (`View.sides`); one that the run reads at the present reads, inside the band, the side in force
        (`Run.in_force`). So does a rate that a look of a moment reads before it knows how the stores
        move after the moment (`Run.carried`), where the stores are held still: what it compares does
        not move there, and the side in force is the side that the step uses until the moment decides
        (`network.settle`)."""
        held = self.shared.rate_sides
        if (
            held is None
            and self.mode == 'germ'
            and not self.shared.watched
            and not self.run.carried
            and not isinstance(x, Poly)
            and not isinstance(y, Poly)
        ):
            held = self.run.in_force()
            if held.get(self.contact_key(operands)) and abs(x - y) <= self.band(*operands, x, y):
                self.run.assumed = True  # an answer rests on the side in force (`network._moving`)
        if held is not None:
            found = held.get(self.contact_key(operands))
            if not isinstance(held, InForce):
                # A rate that a report reads from a frame: the side that the step of the frame read, where
                # it read one; else the comparison band, as in a formula.
                if found is not None:
                    return found
            elif found and abs(x - y) <= self.band(*operands, x, y):
                # A rate that the run reads at the present, inside the band: the side in force, or, before
                # the moment decides, the side to which the value that the step into it moved crosses,
                # from the root on (`Run.in_force`).
                return -found if held.arriving and (x - y) * found <= 0 else found
        sided = self.mode == 'germ' and not self.shared.watched
        key = self.contact_key(operands) if sided else None
        kept = self.kept_side(key, x, y, operands) if sided else 0
        s = self.order(x, y, operands, edges, kept)
        if sided and not self.shared.probing_faces:
            self.run.sides_read[key] = s, _difference(x, y), lambda tau: self.motion(x, y, operands, tau)
        return s

    def keyed(self, x, key, operands):
        """The order of the key `x` of a keyed read and the key of a member (`sided`). A watched condition
        that reads it outside a rate reads it as a formula that is no rate does, with the band, as the
        comparison `x >= key` (`EDGES`): where `x` moves toward the key, the read selects the member
        from where `x` enters the band of the key, more than the crossing tolerance before the root
        (`entry`); where `x` moves away below the key, it keeps the member to where `x` leaves the band
        below the key. That is where its answer changes. A rate reads it at the root, as its step does
        (docs/language/numerics.md, "The band rule")."""
        stops, contacts = len(self.shared.stops), len(self.shared.contacts)
        formula = self.shared.watched and not self.shared.rating
        s = self.sided(x, key, operands, EDGES['>='] if formula else ())
        if isinstance(x, Poly) and formula:
            entry = self.entry('>=', x, key, operands, plain(poly(x) - poly(key)))
            if entry is not None:
                del self.shared.stops[stops:], self.shared.contacts[contacts:]
                self.shared.stops.append(entry)
        return s

    def sign(self, d, operands=None):
        """The sign of a difference. For a moving value: the sign just after the moment, and the
        first time at which it can change is noted as a stop."""
        d = plain(d)
        outgoing = self.outgoing(d, operands)
        if not isinstance(d, Poly):
            return outgoing if outgoing is not None else (d > 0) - (d < 0)
        root = d.first_root()
        if (
            outgoing is not None
            and isinstance(root, Fraction)
            and self.view.t + root <= self.run.departures[self.contact_key(operands)].through
            and d.sign_after() != outgoing
        ):
            # The group already consumed the first physical crossing. Locate any later root.
            following = d(Poly([root, 1])).first_root()
            root = None if following is None else root + following
        if root is not None:
            self.shared.stops.append(root)
            if operands is not None:
                self.shared.contacts.append((root, self.scope, operands, d))
        if operands is not None and self.view.held_drifts and not self.shared.probing_faces:
            # Locate the true root above. For the branch at a held bound, use
            # the admissible movement of both operands while evaluating all
            # other state and time dependencies on their actual trajectory.
            probe = self.run.Ev(self.run, self.view, self.scope, self.mode, self.tx, self.unknowns)
            probe.shared.probing_faces = True
            left, right = (poly(probe.num(e)) for e in operands)
            motion = left - right
            if (
                motion.c != d.c
                and (motion.constant or not d.c[0])
                and abs(d.c[0]) <= probe.band(*operands, left(0), right(0))
            ):
                return 0 if motion.constant else motion.sign_after()
        return outgoing if outgoing is not None else d.sign_after()

    # --- operators -------------------------------------------------------------------------------

    def _op(self, sym, a, b):
        if sym in ('and', 'or'):
            return self.logic(sym, a, b)
        if sym in ('==', '!=') and isinstance(self.scope.extra.get(ITEM), (FlowRT, LegRT)):
            for operand in (a, b):
                if operand._k == 'attr':
                    base, field = operand._a
                    if field in ('source', 'sink') and base._k == 'name' and base._a == (ITEM,):
                        # A flow filter compares its end with the named store or with its other end.
                        return (self.ref(a) == self.ref(b)) == (sym == '==')
        x, y = self.val(a), self.val(b)
        if sym in ('==', '!=', '<=', '>=', '<', '>'):
            return self.compare(sym, x, y, (a, b))
        x, y = self.same_kind(x, y, sym)
        try:
            if sym == '+':
                return collapse(x + y)
            if sym == '-':
                return collapse(x - y)
            if sym == '*':
                return collapse(x * y)
            return collapse(x / y)
        except ZeroDivisionError:
            raise RunFailed(f'a division by zero in {show(a)} / {show(b)}') from None
        except TypeError:
            raise RunFailed(f'{show(a)} {sym} {show(b)} cannot be computed from {x!r} and {y!r}') from None

    def same_kind(self, x, y, sym=None):
        """Refuse to mix an unknown of a solve with a value that moves between moments. `sym` is the operation
        of arithmetic that takes the two, if any."""
        if (isinstance(x, Lin) and isinstance(y, Poly)) or (isinstance(x, Poly) and isinstance(y, Lin)):
            raise NotCovered('a coefficient of a solve that moves between two moments')
        return x, y

    def now(self, x):
        """A setting as an assembly takes it: here the value itself, which may be a polynomial."""
        return x

    def operand(self, expression, member=None):
        """Own scale and unit size of a compared value, independently of the engine. No floor depends
        on the state of a run: a read that can select among sides, members or definitions has the
        largest of their floors, of every member and every definition that the program can make; what
        an occurrence holds has its event's declared floor (docs/language/numerics.md)."""
        if isinstance(expression, Cell | Res):
            member = expression
            kind, args = 'member', ()
        elif isinstance(expression, E):
            kind, args = expression._k, expression._a
        else:
            return Fraction(0), Fraction(1), {}
        if kind == 'const':
            return Fraction(0), expression._unit_size, {}
        if member is None and kind in ('attr', 'call'):
            selection = self.selection(expression)
            if selection is not None:
                if len(selection) == 1 and isinstance(selection[0], Cell | Res):
                    return self.operand(selection[0])  # the same quantity, including cancellation
                return self.selected(expression, selection)
        if member is not None or kind in ('attr', 'name'):
            ref = member
            if ref is None:
                ref = (
                    self.operands[id(expression)] if id(expression) in self.operands else self.ref(expression)
                )

            def quantity(floor, unit):
                return floor, unit, {ref: floor}

            target = ref.var[1] if isinstance(ref, Res) else ref.owner if isinstance(ref, Cell) else None
            if isinstance(target, Sol):
                solver = next(s for s in target.ent.template.solvers if s.name == target.name)
                local = next(u for u in solver.solve_for if isinstance(u, Unknown) and u.name == ref.var[2])
                if local.scale is not None:
                    owner = self.fork(Scope(target.ent))
                    scope = Scope(target.ent, extra={n: owner.ref(e) for n, e in solver.inputs.items()})
                    return quantity(abs(owner.fork(scope).num(local.scale)), local.unit_size)
                return quantity(local.unit_size, local.unit_size)
            field = self.run.fields.get(ref) if isinstance(ref, Cell) else None
            unit = self.run.model.units.get(field.unit) if field is not None else None
            unit = unit or (scale_of(field.unit) if field is not None and field.unit else Fraction(1))
            if isinstance(target, End):
                spelled = self.run.fields[target.cell].unit
                unit = self.run.model.units.get(spelled) or (scale_of(spelled) if spelled else Fraction(1))
            if isinstance(target, (FlowRT, LegRT)):
                decl = target.decl or target.flow.decl
                unit = Fraction(1) if isinstance(ref, Res) and ref.var[0] == 'frac' else decl.unit_size
            declared = self.run.declared(ref, unit)
            if declared is not None:  # what an occurrence holds
                return quantity(*declared)
            if field is not None and field.scale is not None:
                captured = self.run.own_scales.get(ref)
                owner = self.fork(self.run.scope_of(ref.owner))
                return quantity(abs(owner.num(field.scale)) if captured is None else captured, unit)
            definitions = self.definitions(ref) if isinstance(ref, Cell) else ()
            if len(definitions) == 1:
                formula = definitions[0]
                evaluator = self.formula_scopes.get(ref) or self.fork(formula.scope)
                own, _, terms = evaluator.operand(formula.expr)
                return own, unit, terms
            if definitions:  # a value that stages can define again: the largest of every definition
                sizes = []
                for formula in definitions:
                    if formula is None:  # a number in place of a formula
                        sizes.append(unit)
                        continue
                    evaluator = self.fork(formula.scope)
                    own, _, terms = evaluator.operand(formula.expr)
                    sizes.append(own if terms else largest(evaluator.sides(formula.expr)))
                return quantity(max(sizes), unit)
            return quantity(unit, unit)
        if kind == 'op':
            sym, a, b = args
            left, left_unit, lterms = self.operand(a)
            right, right_unit, rterms = self.operand(b)
            if sym == '+' or sym == '-':
                terms = lterms.copy()
                for quantity, size in rterms.items():
                    terms[quantity] = terms.get(quantity, 0) + (size if sym == '+' else -size)
                floor = max(map(abs, terms.values()), default=max(left, right))
                return floor, right_unit if rterms and not lterms else left_unit, terms
            unit = left_unit * right_unit if sym == '*' else left_unit / right_unit
            if not rterms and lterms:
                return self.scaled(expression, sym, left, lterms, unit, self.sides(b))
            if sym == '*' and not lterms and rterms:
                return self.scaled(expression, sym, right, rterms, unit, self.sides(a))
            numerator = largest(self.sides(a)) if rterms and not lterms else left
            floor = left * right if sym == '*' else numerator / right if right else 0
            return floor, unit, {expression: floor} if lterms or rterms else {}
        if kind == 'neg':
            floor, unit, terms = self.operand(args[0])
            return floor, unit, {k: -size for k, size in terms.items()}
        if kind == 'if':  # one operand with the largest floor of its sides, whatever the condition
            arms = [(arm, *self.operand(arm)) for arm in args[1:]]
            if not any(terms for *_, terms in arms):
                return Fraction(0), arms[0][2], {}
            size = max(floor if terms else largest(self.sides(arm)) for arm, floor, _, terms in arms)
            return size, next(unit for _, _, unit, terms in arms if terms), {expression: size}
        if kind == 'fn' and args[0] in ('min', 'max', 'sum', 'abs', 'clip') and args[1]:
            if len(args[1]) == 1 and args[0] in ('min', 'max', 'sum'):
                found = self.collection(args[1][0])
                if found is not None and found[1]:
                    return self.selected(expression, [value for _, _, value in found[0].items])
            parts = []
            for part in args[1]:
                target = self.operands.get(id(part))
                if target is None and part._k in ('attr', 'name', 'where', 'coll'):
                    target = self.ref(part)
                if isinstance(target, Coll):
                    parts.extend(self.operand(part, value) for _, _, value in target.items)
                else:
                    parts.append(self.operand(part))
            if not parts:
                return Fraction(0), Fraction(1), {}
            if args[0] == 'sum':
                terms = {}
                for _, _, projection in parts:
                    for key, size in projection.items():
                        terms[key] = terms.get(key, 0) + size
                return max(map(abs, terms.values()), default=parts[0][0]), parts[0][1], terms
            contributors = [part for part in parts if part[2]]
            kept = contributors or parts
            floor = max(part[0] for part in kept)
            return floor, kept[0][1], {expression: floor} if contributors else {}
        if kind == 'fn' and args[0] in FUNCTIONS:
            floor, unit, terms = self.operand(args[1][0])
            if not terms:
                return Fraction(0), unit, {}
            exponents = (0.5,) if args[0] == 'sqrt' else (1,) if args[0] != 'pow' else self.sides(args[1][1])
            if exponents in ((1,), (Fraction(1),)):
                return floor, unit, {expression: floor}
            sizes = (
                [1.0]
                if exponents is None
                else [float(floor) ** float(k) for k in exponents if floor or k >= 0]
            )
            size = Fraction(max(sizes, default=0.0))
            return size, size, {expression: size}
        return Fraction(1), Fraction(1), {expression: Fraction(1)}

    def scaled(self, expression, sym, size, terms, unit, values):
        """A quantity times or divided by a number that no quantity supplies (`values`, from `sides`):
        scaled by it where the program fixes it; else one contribution of the largest size that its
        values give, of the smallest but zero for a divisor; a division by zero adds nothing."""
        if values is not None and len(values) == 1 and (sym == '*' or values[0]):
            factor = values[0] if sym == '*' else 1 / values[0]
            return size * abs(factor), unit, {k: amount * factor for k, amount in terms.items()}
        if sym == '*':
            size *= largest(values)
            return size, unit, {expression: size}
        divisors = [Fraction(1)] if values is None else [abs(value) for value in values if value]
        size = size / min(divisors) if divisors else Fraction(0)
        return size, unit, {expression: size}

    def sides(self, expression):
        """The values that a number that no quantity supplies can take: one where the program fixes
        it, each of its sides where it selects among sides or definitions, None where the run gives
        it (a test, a count, a value of the run)."""
        if isinstance(expression, Cell):
            definitions = self.definitions(expression)
            if not definitions:
                return None
            found = [None if f is None else self.fork(f.scope).sides(f.expr) for f in definitions]
            return None if None in found else kept(value for values in found for value in values)
        if not isinstance(expression, E):
            return None
        kind, args = expression._k, expression._a
        if kind == 'const':
            value = args[0]
            return (value,) if isinstance(value, (int, Fraction)) and not isinstance(value, bool) else None
        choices = args[1:] if kind == 'if' else self.selection(expression)
        if choices is not None:
            found = [self.sides(arm) for arm in choices]
            return None if None in found else kept(value for values in found for value in values)
        if kind in ('name', 'attr'):
            try:
                target = self.ref(expression)
            except RunFailed:
                return None
            return self.sides(target) if isinstance(target, Cell) else None
        if kind == 'neg':
            found = self.sides(args[0])
            return None if found is None else kept(-value for value in found)
        if kind == 'op' and args[0] in ('+', '-', '*', '/'):
            sym, a, b = args
            x, y = self.sides(a), self.sides(b)
            if x is None or y is None:
                return None
            operation = {
                '+': lambda p, q: p + q,
                '-': lambda p, q: p - q,
                '*': lambda p, q: p * q,
                '/': lambda p, q: p / q,
            }[sym]
            return kept(operation(p, q) for p in x for q in y if sym != '/' or q)
        if kind == 'fn' and args[0] in ('min', 'max', 'abs', 'clip') and args[1]:
            found = [self.sides(part) for part in args[1]]
            if None in found:
                return None
            if args[0] == 'abs':
                return kept(abs(value) for value in found[0])
            if args[0] == 'clip':
                return kept(
                    min(max(x, low), high) if low <= high else (low + high) / 2
                    for x, low, high in itertools.product(*found)
                    if low <= high or low - high <= self.band(*args[1][1:], low, high)
                )
            pick = min if args[0] == 'min' else max
            results = found[0]
            for values in found[1:]:
                results = kept(pick(x, y) for x in results for y in values)
            return results
        return None

    def definitions(self, cell):
        """Every definition that the program can make of a value (`Run.definitions_of`): a formula, or
        None for a number in place of one; none for a value that never holds a formula."""
        return self.run.definitions_of(cell)

    def selection(self, expression):
        """The members that a keyed read (`c.at(k).x`, `c.at(k)`) can select. A literal creation
        number can name just one member under the configured band. A collection that grows during
        the run counts every member that the program can make. None for any other read."""
        steps = []
        while expression._k == 'attr':
            steps.append(expression._a[1])
            expression = expression._a[0]
        if expression._k != 'call' or expression._a[1] != 'at':
            return None
        found = self.collection(expression._a[0])
        if found is None:
            return None
        collection, changing = found
        (key,) = expression._a[2]
        items = collection.items
        if not changing and collection.key_field is None and key._k == 'const':
            selected = self.keyed_member(collection, key, self.num(key))
            if selected is not None:  # a missing lookup fails only if the run reads it
                items = (selected,)
        members = []
        for _, _, value in items:
            member = value
            for step in reversed(steps):
                member = self.attr(member, step)
            members.append(member)
        return members

    def selected(self, expression, members):
        """A read that selects among members: one operand with the largest of their floors, where a
        member that no quantity supplies counts with the size of its values."""
        found = [(value, *self.operand(value)) for value in members if isinstance(value, Cell | Res)]
        contributing = [unit for _, _, unit, terms in found if terms]
        if not contributing:
            return Fraction(0), Fraction(1), {}
        size = max(floor if terms else largest(self.sides(value)) for value, floor, _, terms in found)
        return size, contributing[0], {expression: size}

    def collection(self, expression):
        """The members that a read of a collection can select, whatever its tests and keys, and whether
        it selects among them: by a test, or as a collection that grows during the run, whose members
        are every member that the program can make: any occurrence of its event (`Run.any_occurrence`),
        or each flow that can meet its endpoint (`Run.flows_ever`). None for what is no collection."""
        kind, args = expression._k, expression._a
        if kind == 'where' or (kind == 'call' and args[1] in ('where', 'by')):
            found = self.collection(args[0])
            if found is None:
                return None
            if kind == 'where' and args[1]._k == 'const':
                return found if args[1]._a[0] else (Coll(()), found[1])
            if kind == 'call' and args[1] == 'by':
                # A field key cannot be narrowed by a literal creation number.
                return Coll(found[0].items, args[2][0]._a[0]), found[1]
            return found[0], True
        if kind == 'attr':
            if args[1] == 'occurrences':
                bound = self.ref(args[0])
                if not isinstance(bound, Bound):
                    return None
                occ = self.run.any_occurrence(bound.ent, bound.event)
                return Coll(((0, occ, occ),)), True
            if args[1] == 'flows':
                end = self.ref(args[0])
                if isinstance(end, End):
                    flows = self.run.incident(self.run.flows_ever(end), end)
                    return self.natural_collection(x for x, _ in flows), True
            found = self.collection(args[0])
            if found is not None:
                items = ((k, m, self.attr(v, args[1])) for k, m, v in found[0].items)
                return Coll(items, found[0].key_field), found[1]
        if kind not in ('attr', 'name', 'coll', 'instances', 'member'):
            return None
        try:
            found = self.ref(expression)
        except RunFailed:
            return None
        if isinstance(found, Cell):  # a named collection
            found = self.view.cells.get(found)
            if isinstance(found, Coll) and found.source is not None:
                source, scope = found.source
                return self.fork(scope).collection(source)
        return (found, False) if isinstance(found, Coll) else None

    def band(self, a, b, x, y):
        left, _, named_left = self.operand(a)
        right, _, named_right = self.operand(b)
        floor = (
            left
            if named_left and not named_right
            else right
            if named_right and not named_left
            else max(left, right)
        )
        return max(self.run.config.rtol, self.run.config.atol_factor) * max(floor, abs(x), abs(y))

    def order(self, x, y, operands, edges=(), kept=0):
        """The relative order of two keys or comparison operands, including a moving tie. `edges`: of
        a comparison of a watched condition, the sides of its band at which its answer changes
        (`EDGES`). `kept`: of an ordered comparison of a rate, the side that the step before held
        (`kept_side`)."""
        a, b = poly(x), poly(y)
        difference = plain(a - b)
        outgoing = self.outgoing(difference, operands)
        if outgoing is not None:
            return self.sign(difference, operands)
        initial = a.c[0] - b.c[0]
        width = self.band(*operands, a.c[0], b.c[0])
        if abs(initial) > width:
            return self.sign(difference, operands)
        if initial * kept > 0:
            # Within its band, on the side that the step before held: the step holds that side, and
            # it changes where the difference reaches the surface, its root (docs/language/numerics.md,
            # "The band rule"). After a crossing, that is the side to which the state crossed (change 38).
            return self.sign(difference, operands)
        if a.c == b.c or (a.constant and b.constant):
            return 0
        factor = max(self.run.config.rtol, self.run.config.atol_factor)
        if not initial:
            # At physical equality consider the first order at which the motions differ.
            # Resolve a real departure immediately, independently of the requested horizon.
            # Nearly identical moving operands can remain tied up to a later band exit. A watched
            # condition keeps its answer within its band, at its root too, where the difference moves
            # to a side on which its answer changes (`edges`): it changes only where the difference
            # leaves its band on that side (docs/language/numerics.md, "The band rule"). On another
            # side its answer is the same within the band and past it.
            for k, delta in enumerate((a - b).c[1:], 1):
                if delta:
                    da = a.c[k] if k < len(a.c) else 0
                    db = b.c[k] if k < len(b.c) else 0
                    if abs(delta) > factor * max(abs(da), abs(db)) and difference.sign_after() not in edges:
                        return self.sign(difference, operands)
                    break

        # An exit is an open interval on which signed gap exceeds every part of
        # factor * max(floor, abs(a), abs(b)). A zero inside that band is no event.
        floor_width = self.band(*operands, 0, 0)
        exits = []
        for side in (-1, 1):
            gap = (a - b) * side
            bounds = (floor_width, a * factor, -a * factor, b * factor, -b * factor)
            edge = first_positive_together(gap - bound for bound in bounds)
            if edge is not None:
                exits.append(edge)
        if not exits:
            return 0
        at = min(exits)
        if not at:
            # The trajectory is already leaving its edge. Locate its next physical
            # crossing so a later scheduled moment can group that contact.
            return self.sign(difference, operands)
        self.shared.stops.append(at)
        return 0

    def entry(self, sym, x, y, operands, d):
        """Where the difference `d` of a comparison of a watched condition, outside its band now,
        enters its band at an edge at which the answer of the comparison changes (`EDGES`), more than
        the crossing tolerance before its first root, or with no root: the contact of the comparison,
        where its answer changes and the stock keeps its level (docs/language/numerics.md, "The band
        rule"; docs/design/decisions.md, change 46). None where it has no such entry: its contact is
        its root, where the run puts the stock on the threshold."""
        a, b = poly(x), poly(y)
        initial = d.c[0]
        if abs(initial) <= self.band(*operands, a.c[0], b.c[0]):
            return None
        side = 1 if initial > 0 else -1
        if side not in EDGES[sym]:
            return None
        factor = max(self.run.config.rtol, self.run.config.atol_factor)
        gap = d * side
        bounds = (self.band(*operands, 0, 0), a * factor, -a * factor, b * factor, -b * factor)
        entries = [found for bound in bounds if (found := (gap - bound).first_root()) is not None]
        if not entries:
            return None
        entry = min(entries, key=float)
        root = d.first_root()
        if root is not None and entry + self.run.config.crossing >= root:
            return None
        return entry

    def compare(self, sym, x, y, texts):
        """A comparison: a relation of a solve, a yes or no, or the sign just after a moment."""
        if isinstance(x, Lin) or isinstance(y, Lin):
            x, y = self.same_kind(x, y)
            return relation(x, sym, y)
        plain_kinds = (bool, str, Ent, Occ, FlowRT, LegRT)
        if isinstance(x, plain_kinds) or isinstance(y, plain_kinds):
            if sym not in ('==', '!='):
                raise RunFailed(
                    f'{show(texts[0])} {sym} {show(texts[1])}: only == and != compare these values'
                )
            return (x is y or x == y) == (sym == '==')
        d = plain(poly(x) - poly(y)) if isinstance(x, Poly) or isinstance(y, Poly) else x - y
        if isinstance(d, Poly) and self.shared.strict:
            closed = sym in ('<=', '>=', '==')
            if closed != self.shared.positive:
                raise Diagnostic(
                    f'a strict threshold on a value that changes continuously: {show(texts[0])} {sym} '
                    f'{show(texts[1])} has no first instant; use an inclusive threshold'
                )
        stops, contacts = len(self.shared.stops), len(self.shared.contacts)
        # An ordered comparison of a rate holds a side from one step to the next (`kept_side`). The
        # answer of `==` and `!=` within the band is the same on its two sides.
        edges = EDGES[sym] if self.shared.watched else ()
        s = self.sided(x, y, texts, edges) if sym not in ('==', '!=') else self.order(x, y, texts, edges)
        if isinstance(d, Poly) and self.shared.watched:
            entry = self.entry(sym, x, y, texts, d)
            if entry is not None:
                # The contact is the band entry: no root, and no level to put the stock on.
                del self.shared.stops[stops:], self.shared.contacts[contacts:]
                self.shared.stops.append(entry)
        return {'==': s == 0, '!=': s != 0, '<=': s <= 0, '>=': s >= 0, '<': s < 0, '>': s > 0}[sym]

    def logic(self, sym, a, b):
        """`and` and `or`, read left to right; in a solve, a conjunction of relations."""
        x = self.val(a)
        if isinstance(x, (Rel, list)):
            if sym == 'or':
                raise Diagnostic('unsupported in a solver: a disjunction')
            return _rows(x) + _rows(self.val(b))
        if x is (sym == 'or'):
            return x  # true or ..., false and ...: the right side is not read
        y = self.val(b)
        if isinstance(y, (Rel, list)):
            if sym == 'or' or x is not True:
                raise Diagnostic('unsupported in a solver: a relation under a condition')
            return _rows(y)
        if not isinstance(x, bool) or not isinstance(y, bool):
            raise RunFailed(f'{show(a)} {sym} {show(b)} needs two yes-or-no values')
        return y

    def _neg(self, a):
        return collapse(-self.val(a))

    def _not(self, a):
        self.shared.positive = not self.shared.positive
        try:
            x = self.val(a)
        finally:
            self.shared.positive = not self.shared.positive
        if isinstance(x, (Rel, list)):
            raise Diagnostic('unsupported in a solver: not')
        return not x

    def _if(self, cond, then, other):
        c = self.val(cond)
        if isinstance(c, (Rel, list)):
            raise Diagnostic('unsupported in a solver: a choice that reads an unknown')
        return self.ref(then if c else other)

    def _in(self, x, lo, hi):
        """`lo <= x <= hi`, a chain of two comparisons that reads x once."""
        return self.between(self.val(x), self.val(lo), self.val(hi), x, lo, hi)

    def _within(self, x, lo, hi):
        """`x in [lo, hi]`, a membership (spec, "Units, comparisons and layout"): x and each end are
        read once. An interval is reversed only where its lower end is above its upper end by more
        than their band (docs/language/numerics.md, "Intervals and bounds"). One that is reversed when
        it is read, or just after, fails the run by name, and the first time from which ends that move
        are reversed is a stop. Fixed ends that are inverted inside their band give an unknown of a
        solve one point, their midpoint (ends that move between two moments are no coefficient of a
        solve that the oracle covers, `same_kind`)."""
        v, low, high = self.val(x), self.val(lo), self.val(hi)
        # Ends that are unknowns of a solve are relations, which no interval orders.
        if isinstance(low, (Fraction, Poly, int)) and isinstance(high, (Fraction, Poly, int)):
            start = self.reversed_from(low, high, (lo, hi))
            if start == 0:
                raise RunFailed(f'{REVERSED}: {show(E("within", x, lo, hi))} reads [{low}, {high}]')
            if start is not None:
                self.shared.stops.append(start)
            gap = plain(poly(low) - poly(high))
            if isinstance(v, Lin) and isinstance(gap, (int, Fraction)) and gap > 0:
                return relation(v, '==', (low + high) / 2)
        return self.between(v, low, high, x, lo, hi)

    def reversed_from(self, low, high, operands):
        """The first time from which the interval [low, high] is reversed: where its lower end is above
        its upper end by more than every part of their band, `factor * max(floor, |low|, |high|)`
        (docs/language/numerics.md, "Intervals and bounds"). 0 means now or just after; None, never on
        the motion of the ends."""
        a, b = poly(low), poly(high)
        factor = max(self.run.config.rtol, self.run.config.atol_factor)
        bounds = (self.band(*operands, 0, 0), a * factor, -a * factor, b * factor, -b * factor)
        return first_positive_together(a - b - bound for bound in bounds)

    def between(self, v, low, high, x, lo, hi):
        first = self.compare('>=', v, low, (x, lo))
        second = self.compare('<=', v, high, (x, hi))
        if isinstance(first, Rel) or isinstance(second, Rel):
            return _rows(first) + _rows(second)
        return first and second

    def _formula(self, expr):
        return FormulaV(expr, self.scope)

    def _coll(self, items):
        return self.natural_collection(self.val(i) for i in items)

    def _dist(self, kind, params):
        return Dist(kind, tuple(self.num(p) for p in params))

    def _categorical(self, outcomes):
        """`categorical(FIXED: 1, FAILED: 3)`: nonnegative weights, scaled by their sum to the
        probabilities 1/4 and 3/4. Weights that are all zero stay as they are: a draw from them
        fails, as for eligible outcomes whose total is zero (`Run._outcome`), and a person may still
        pick an eligible outcome, since eligibility and probability are independent (D1)."""
        params = tuple((member, self.num(p)) for member, p in outcomes)
        if any(p < 0 for _, p in params):
            raise Diagnostic(
                f'categorical({", ".join(f"{m}: {p}" for m, p in params)}): the weights must be nonnegative'
            )
        total = sum(p for _, p in params)
        if total > 0:
            params = tuple((member, p / total) for member, p in params)
        return Dist('categorical', params)

    def _priority(self, items):
        classes = []
        for i in items:
            v = self.val(i)
            if isinstance(v, Coll):  # a keyed projection: lower keys first, equal keys share a class
                classes += self.ranked(v)
            else:
                classes.append((v,))
        return Alloc(tuple(classes))

    def ranked(self, c):
        """The classes of a keyed projection: lower keys first, equal keys in one class. A key that moves
        orders the members as it moves (docs/design/decisions.md, change 52): two keys compare as the two
        sides of a comparison of a rate do (`sided`), so the order changes where they cross. Keys that
        cross and that the order after the crossing moves back have no order that holds: the members share
        the access so that their keys stay equal, which the settling refuses here (`network._moving`) and
        the numerical mode finds."""
        if not any(isinstance(k, Poly) for k, _, _ in c.items):
            return [
                tuple(self.deref(x) for k, _, x in c.items if k == key)
                for key in sorted({k for k, _, _ in c.items})
            ]
        return self.classes(c, self.pair_side)

    def pair_side(self, one, other):
        """The order of the keys of two members, each (key, the cell of the key)."""
        return self.sided(one[0], other[0], (one[1], other[1]))

    def classes(self, c, side):
        """The members of a keyed projection by the number of members before each: `side` gives the order of two
        (`pair_side`)."""
        keys = [(k, self.attr(m, c.key_field) if c.key_field else k) for k, m, _ in c.items]
        before = [0] * len(keys)
        for i, j in itertools.combinations(range(len(keys)), 2):
            order = side(keys[i], keys[j])
            before[i] += order > 0
            before[j] += order < 0
        return [
            tuple(self.deref(x) for n, (_, _, x) in zip(before, c.items) if n == place)
            for place in sorted(set(before))
        ]

    def _proportional(self):
        return Alloc(())

    # --- the producer of a value for a branch: a draw --------------------------------------------------

    def producer(self, node):
        """The distribution of `d.draw()`."""
        dist = self.val(node._a[0])
        if not isinstance(dist, Dist):
            raise RunFailed(f'{show(node)} needs a distribution, and reads {dist!r}')
        return dist

    def produce(self, node, eligible=None):
        """Execute a draw. `eligible` lists the outcomes that the guards of a `switch` allow; anywhere
        else every outcome is eligible."""
        if self.shared.in_formula or not self.shared.may_draw:
            raise Diagnostic(f'{show(node)}: a formula, a condition or a report cannot draw')
        return self.run.draw(self.producer(node), node, self, eligible)

    # --- methods of a path ---------------------------------------------------------------------------

    def _call(self, node, base, method, args):
        if method == 'draw':
            return self.produce(node)
        c = self.val(base)
        if not isinstance(c, Coll):
            raise RunFailed(f'{show(base)}.{method}(...) needs a collection')
        if method == 'where':
            name = args[0]._a[0]
            if len(args) == 1:
                keep = [self.deref(self.attr(value, name)) is True for _, _, value in c.items]
            else:
                rhs = self.val(args[2])
                fields = (self.attr(value, name) for _, _, value in c.items)
                keep = [
                    self.compare(args[1]._a[0], self.deref(field), rhs, (field, args[2])) for field in fields
                ]
            return Coll((i for i, k in zip(c.items, keep) if k), c.key_field)
        if method == 'by':
            field = args[0]._a[0]
            keyed = []
            for _, _, value in c.items:
                member = self.deref(value)  # A projected entity link is stored in a cell.
                keyed.append((self.num(self.attr(member, field)), member, value))
            return Coll(keyed, field)
        if method == 'at':
            x = self.num(args[0])
            found = self.keyed_member(c, args[0], x)
            if found is None:
                at = x(0) if isinstance(x, Poly) else x
                empty = ' (the collection is empty)' if not c.items else ''
                raise RunFailed(f'{show(base)}.at({show(args[0])}): no member at or below {at}{empty}')
            return found[2]
        raise RunFailed(f'{show(base)}.{method}(...) is not a method of a collection')

    def keyed_member(self, c, selector, x):
        """The greatest key at or below x, with ties going to the later-created member."""
        found = None
        for item in c.items:
            key = self.attr(item[1], c.key_field) if c.key_field else item[0]
            if self.keyed(x, item[0], (selector, key)) < 0:
                continue
            if found is None:
                found = item
                continue
            previous = self.attr(found[1], c.key_field) if c.key_field else found[0]
            order = self.sided(item[0], found[0], (key, previous))
            if order > 0 or (order == 0 and item[1].number > found[1].number):
                found = item
        return found

    # --- functions ---------------------------------------------------------------------------------

    def _fn(self, name, args):
        if name in ('max', 'min'):
            return self.extreme(name, args)
        if name in ('sum', 'count', 'any', 'all'):
            return self.reduce(name, args[0])
        if name == 'since':
            b = self.val(args[0])
            occs = self.view.occs.get((b.ent, b.event.name), ()) if isinstance(b, Bound) else None
            if not occs:
                raise RunFailed(f'since({show(args[0])}) is read before the first occurrence')
            return self._t() - self.view.cells[Cell(occs[-1], 'started')]
        if name == 'elapsed':
            c = self.ref(args[0])
            if not isinstance(c, Cell):
                raise RunFailed(f'elapsed({show(args[0])}) needs a stored state')
            return self._t() - self.run.entered(c, self.tx, self.view)
        if name == 'abs':
            x = self.num(args[0])
            return x if self.sign(x, (args[0], E('const', Fraction(0)))) >= 0 else -x
        if name == 'clip':
            return self.clip(*args)
        if name in FUNCTIONS:
            return self.smooth(name, [self.num(a) for a in args])
        raise RunFailed(f'the function {name} is not known')

    def smooth(self, name, values):
        """A function whose values are no fractions (`FUNCTIONS`): only the numerical mode has it."""
        raise NotCovered(f'the function {name}: the exact mode computes in fractions')

    def clip(self, x, lo, hi):
        """`clip(x, lo, hi)`: x held inside the interval [lo, hi] (docs/language/values-and-types.md),
        as `min(max(x, lo), hi)`. Its ends are an interval (docs/language/numerics.md, "Intervals and
        bounds"), read as a membership reads its ends (`_within`): ends reversed when they are read, or
        just after, fail the run by name, and the first time from which ends that move are reversed is
        a stop. Ends inverted inside their band give their midpoint where they are read at rest: in a
        formula that is no rate. A rate reads what its step uses (change 49): `min(max(x, lo), hi)` on
        the sides of x that the step holds, also inside the band of inverted ends. That is lo where the
        step holds x below both ends, and hi where it holds x below lo alone
        (`napkin/engine/continuous/integrate.py`), which changes where lo passes hi: a stop."""
        value, low, high = (self.num(a) for a in (x, lo, hi))
        ends = isinstance(low, (Fraction, Poly, int)) and isinstance(high, (Fraction, Poly, int))
        rate = self.shared.rating > 0
        if ends:
            start = self.reversed_from(low, high, (lo, hi))
            if start == 0:
                raise RunFailed(
                    f'{REVERSED_CLIP}: {show(E("fn", "clip", [x, lo, hi]))} reads [{low}, {high}]'
                )
            if start is not None:
                self.shared.stops.append(start)
            if not rate and self.sign(low - high) > 0:
                return plain((low + high) * Fraction(1, 2))
        if self.sign(value - low, (x, lo)) < 0:
            if rate and ends and self.sign(low - high) > 0:
                if self.mode == 'germ' and isinstance(plain(value - high), Poly):
                    return high if self.sign(value - high, (x, hi)) > 0 else low
                return high
            return low
        return high if self.sign(value - high, (x, hi)) > 0 else value

    def extreme(self, name, args):
        """`min` or `max` over scalars and the members of collections."""
        vs = []
        for a in args:
            v = self.val(a)
            if isinstance(v, Coll):
                vs.extend((None, self.deref(x)) for _, _, x in v.items)
            else:
                vs.append((a, v))
        if not vs:  # an empty collection and no scalar beside it: there is no value to give (D4)
            raise RunFailed(f'{name}({", ".join(show(a) for a in args)}) reads an empty collection')
        if any(isinstance(v, Lin) for _, v in vs):
            vs = [(a, self.now(v)) for a, v in vs]
        owner, best = vs[0]
        for a, v in vs[1:]:
            if isinstance(best, Lin) or isinstance(v, Lin):
                if name == 'min':
                    raise Diagnostic('unsupported in a solver: min of an unknown (not convex)')
                best = collapse(best + (lin_of(v) - best).positive())
            else:
                operands = (a, owner) if a is not None and owner is not None else None
                if (self.sign(plain(poly(v) - poly(best)), operands) > 0) == (name == 'max'):
                    owner, best = a, v
        return best

    def reduce(self, name, arg):
        """`sum`, `count`, `any` or `all` over a collection."""
        c = self.val(arg)
        if not isinstance(c, Coll):
            raise RunFailed(f'{name}({show(arg)}) needs a collection')
        vs = [self.deref(x) for _, _, x in c.items]
        if name == 'count':
            if any(isinstance(v, (Fraction, int, Poly, Lin)) and not isinstance(v, bool) for v in vs):
                raise Diagnostic(f'count({show(arg)}) counts members or true values; use sum for a total')
            return Fraction(sum(1 for v in vs if v is not False))
        if name == 'sum':
            return collapse(sum(vs, Fraction(0)))  # zero over nothing
        if any(isinstance(v, (Rel, list)) for v in vs):
            if name == 'any':
                raise Diagnostic('unsupported in a solver: any(...)')
            return [r for v in vs if v is not True for r in _rows(v)]
        return any(vs) if name == 'any' else all(vs)  # false and true over nothing


def collapse(x):
    """A symbolic value that holds no unknown, or a constant polynomial, as its plain number."""
    if isinstance(x, Lin) and x.known:
        return x.k
    return plain(x)


def lin_of(x):
    """A number as a constant `Lin`; a `Lin` unchanged."""
    return x if isinstance(x, Lin) else Lin(k=x)


def _rows(x):
    """The relations of a constraint value. A plain `false` can never hold."""
    if isinstance(x, list):
        return x
    if isinstance(x, Rel):
        return [x]
    if x is True:
        return []
    return [Rel(Lin(k=1), '<=')]
