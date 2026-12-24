"""One random generator of programs for the whole language.

`program(seed, want=())` gives a program as text. The same seed and the same `want` always give the same text.
`want` names constructs of `inventory.CONSTRUCTS` that the program must hold. `compiled(text)` compiles it with
the units of this module (`UNITS`), and takes the inputs that its named run sets, where the text has one.
`compiled(text, sample=7)` makes the run the sample of seed 7, which no text can say.

A program is drawn from the grammar of the language and from nothing else. Its parts:

- **Groups.** A group is a set of stocks of one dimension that flows can join. A flow never leaves its group.
  A setting reads the rates of earlier groups only, so no rate depends on itself, and each group has at most
  one declared solver.
- **Scales.** Each group has a size (an amount), and the program has a horizon. A rate is a part of the size in a
  part of the horizon, so stocks fill, empty and cross thresholds in the run, whatever the numbers are.
- **Numbers.** `_Draw.number` draws an expression of a plain number that is never below zero, with its
  interval. It reads stored values, inputs, the time, levels, rates, keyed reads, reductions and formulas, and
  joins them with the operations. A setting is such a number times a rate, so its sign holds.
- **Modes.** In a `held` group no setting moves between two moments. In a `clock` group the settings follow
  the time in polynomials. In a `free` group they can do anything. The mode says where a condition can watch a
  rate, and it lets the reference interpreter follow a part of the programs.
- **Main constructs.** `MAIN` holds the constructs that change most of what a run does. A program draws some of
  them, and `want` can name any. Each has its own place in the drawing, so any two of them can meet.

Most programs run to their end: a trigger rearms after a part of the horizon, a stage starts only events that are
declared before its own, and a trigger on a value that a stage writes acts after a delay. The others stop for a
reason that the language gives, such as a solver that has no answer. A test of a run has to accept a stop.
"""

from __future__ import annotations

import dataclasses
import math
import random
import re
from dataclasses import dataclass, field
from fractions import Fraction
from functools import lru_cache
from itertools import pairwise
from typing import NamedTuple

from napkin.model.compile import compile_text
from napkin.program.config import SAMPLED
from tests.engine.language.inventory import CURVED, KNOWN, constructs

UNITS = {
    'h': {'time': 1},
    'min': ({'time': 1}, Fraction(1, 60)),
    'day': ({'time': 1}, 24),
    'L': {'volume': 1},
    'mL': ({'volume': 1}, Fraction(1, 1000)),
    'kL': ({'volume': 1}, 1000),
    'kg': {'mass': 1},
    'g': ({'mass': 1}, Fraction(1, 1000)),
    'Wh': {'energy': 1},
    'W': {'energy': 1, 'time': -1},
    'kW': ({'energy': 1, 'time': -1}, 1000),
}
# For each dimension of a stock: the units of an amount and of a rate, each with its size.
DIMENSIONS = (
    ((('L', 1), ('mL', 1e-3), ('kL', 1e3)), (('L/h', 1), ('mL/min', 0.06), ('kL/day', 1000 / 24))),
    ((('kg', 1), ('g', 1e-3)), (('kg/h', 1), ('g/min', 0.06), ('kg/day', 1 / 24))),
    ((('Wh', 1),), (('W', 1), ('kW', 1e3), ('Wh/h', 1))),
)
HORIZONS = (0.5, 1, 1.5, 2, 3, 4, 6, 10, 12, 24, 48, 100, 168)  # h
SIZES = (0.5, 1, 2, 5, 8, 10, 40, 100, 500)
WIDTHS = (1e-5, 1e-4, 1e-3, 1e-2, 1e-1)  # of a narrow peak: a part of the horizon, or of the size of a stock

# {a main construct: (how likely a program is to draw it, why it is here)}
MAIN = {
    'rate by its own level': (0.35, 'the feedback that makes a rate a differential equation'),
    'curved rate': (0.2, 'a rate with no closed form in polynomials'),
    'narrow peak': (0.12, 'a rate that a step can jump over'),
    'rest on a switch': (0.12, 'the average of two sides that a switch can hold'),
    'rate that reads a rate': (0.2, 'an order between the groups that share'),
    'route': (0.25, 'a rate with a sign, and a flow at both sides of a stock'),
    'legs': (0.25, 'one fraction for several flows'),
    'junction': (0.2, 'a stock with no room, whose rates balance at each instant'),
    'endpoint setting': (0.3, 'a limit or a claim that several flows share'),
    'priority': (0.3, 'an order of the claims'),
    'priority by a moving key': (0.08, 'an order that changes between moments'),
    'flow of an event': (0.3, 'a connection that comes and goes'),
    'stock of an event': (0.15, 'a stock that must be empty when its occurrence finishes'),
    'installed formula': (0.25, 'a definition that a stage replaces'),
    'write of an allocation': (0.12, 'an order that a stage replaces'),
    'move': (0.25, 'a jump of two levels at once'),
    'write through a reference': (0.12, 'a target that the run finds'),
    'start on a collection': (0.12, 'one statement that starts several occurrences'),
    'gate': (0.25, 'an occurrence that waits for a condition'),
    'switch': (0.2, 'a branch by a member of an enum'),
    'draw': (0.25, 'a value that the mode, the seed and the place decide'),
    'since or elapsed': (0.25, 'the history of an event or of a value'),
    'lookup by the time': (0.2, 'a value that steps at key times'),
    'lookup by a level': (0.12, 'a value that steps where a level meets a key'),
    'reduction of what changes': (0.25, 'a collection that grows or that flows join and leave'),
    'flow through a link': (0.12, 'a network that the members give'),
    'solver of rates': (0.15, 'a joint decision'),
    'solver over a collection': (0.08, 'a joint decision of any size'),
    'new unknown': (0.1, 'a value that only a solver gives'),
    'assertion': (0.25, 'a condition that must hold for the whole run'),
    'chain of 8 stocks or more': (0.06, 'a set of rates that grows'),
}
# The main constructs that need a rate that moves with a level, or a function that the reference
# interpreter does not have: a plain program has none.
FREE = {
    'rate by its own level',
    'curved rate',
    'rest on a switch',
    'priority by a moving key',
    'lookup by a level',
}
RESERVED = ('move', 'reset', 'done')  # words of the language that `_Draw.name` could make
# (what the inventory says that a condition reads, the kind of `_Draw.condition` that gives it)
KINDS = (
    ('since', 'history'),
    ('elapsed', 'history'),
    ('curve', 'bend'),
    ('a constant', 'fixed'),
    ('collection', 'count'),
    ('key', 'key'),
    ('rate', 'rate'),
    ('result', 'result'),
)
# {a construct: the function of `_Draw.curve` that gives it}
CURVES = {
    f'{head}{op}{tail}': {'pow': 'power'}.get(op, op)
    for op in CURVED
    for head, tail in (('op ', ''), ('rate with ', ' of what moves'))
}
# The constructs of an occurrence that a value of another one names.
SAVED = (
    'part OccurrenceType',
    'reference to an occurrence',
    'read through a reference to an occurrence',
    'write through a reference to an occurrence',
)
# {a construct: the kind of the statement that gives it}
STATEMENTS = {
    'write of a parameter': 'local',
    'write of a local': 'local',
    'write of a distribution': 'distribution',
    'write of a setting of an event': 'own setting',
    'write of a bool': 'flag',
    'write of an enum': 'flag',
    'write of a text': 'flag',
    'write of a formula': 'formula value',
    'if with else': 'branch',
}
# {a construct: the kind of `_Draw.rate_read` that gives it}
SETTING_READS = dict.fromkeys(
    ('rate that reads a setting', 'read of a request', 'read of a capacity'), 'setting'
)
# The names of the constructs of one setting: its holder, its name, and its form.
SETTING = re.compile(
    r'(?=.*?(?P<name>request|capacity))(?=.*?\b(?P<holder>flow|route|leg|outflow|inflow)\b)'
    r'(?:write of the \w+ of an? \w+|\w+ \w+ that is (?P<form>.*))'
)
# {a main construct: parts of the names of the other constructs that a program draws with it}
HELPS = {
    'curved rate': (*(f'op {op}' for op in CURVED), 'rate with'),
    'write through a reference': (*SAVED, 'names a member', 'write through', 'link'),
    'reduction of what changes': (
        'at an end of a flow',
        'started',
        'done',
        'active',
        'ref Where',
        'ref Item',
        'reads collection',
        'of occurrences',
        'of flows',
        'where',
        'over occurrences',
        'over flows',
    ),
    'rate that reads a rate': (
        'at an end of a flow',
        'of an endpoint',
        'that reads a result',
        'that reads a setting',
        'the actual rate',
        'read of a',
    ),
    'flow through a link': ('through a link',),
    'installed formula': ('write of a formula', 'write of the'),
    'write of an allocation': ('write of pr',),
    'flow of an event': ('of a setting of an event', 'of an event'),
    'start on a collection': ('by a chosen order', 'of several members'),
    'switch': ('switch with', 'switch on', 'part Case', 'part Switch', 'in a switch', 'case'),
    'assertion': ('part Assert', 'assertion that'),
    'solver over a collection': (
        'ref Where',
        'ref Item',
        'where',
        'constraint all',
        'of members',
        'collection',
    ),
    'draw': ('ref Draw', 'distribution', 'draw'),
    'stock of an event': ('stock of an event',),
    'since or elapsed': ('since', 'elapsed'),
    'solver of rates': ('imize', 'objective', 'served fraction', 'solver of', 'constraint'),
    'new unknown': ('a stored number', 'of several members', 'result', 'unknown'),
    'lookup by the time': ('reads key',),
    'gate': ('gate that',),
    'route': ('route',),
    'legs': ('leg ', 'a leg', 'legs', 'served fraction'),
    'rate by its own level': ('that moves',),
    'narrow peak': ('peak',),
    'priority': ('priority',),
    'endpoint setting': ('of an outflow', 'of an inflow'),
}
TRIES = 200  # the drawings of `program` until one holds what `want` names

CLOCK, LEVEL, CURVE, JUMP, RATE, KEY, COUNT, HISTORY = (
    'clock',
    'level',
    'curve',
    'jump',
    'rate',
    'key',
    'count',
    'history',
)
# What the setting of a flow can read, by the mode of its group.
MODES = {
    'held': frozenset({KEY, COUNT, RATE}),
    'clock': frozenset({KEY, COUNT, RATE, CLOCK}),
    'free': frozenset({KEY, COUNT, RATE, CLOCK, LEVEL, CURVE, JUMP, HISTORY}),
}
STILL = frozenset({KEY, COUNT, RATE})
ANY = MODES['free']


def program(seed, want=()):
    """A random program as text, which holds each construct that `want` names (`inventory.CONSTRUCTS`).

    Any two main constructs (`MAIN`) are drawn on purpose. For another construct the generator draws again
    until a program holds it. LookupError says that no drawing did."""
    want = tuple(want)
    unknown = [name for name in want if name not in KNOWN]
    if unknown:
        raise ValueError(f'no construct of the inventory: {", ".join(unknown)}')
    main = {name for name in want if name in MAIN}
    others = [name for name in want if name not in MAIN]
    main |= {name for name, parts in HELPS.items() if any(part in each for part in parts for each in others)}
    for turn in range(TRIES):
        text = _Draw(f'{seed}/{turn}' if turn else seed, main, want).text()
        if not want:
            return text
        model = compiled(text)
        if constructs(model.program, model.configuration).issuperset(want):
            return text
    raise LookupError(f'no program of seed {seed} holds {", ".join(want)} in {TRIES} drawings')


@lru_cache(maxsize=1)
def _model(text, run):
    return compile_text(text, UNITS, run=run)


def compiled(text, sample=None):
    """The compiled model of a program (`napkin.model.compile.Compiled`), with the configuration of its
    named run where it declares one. The run is a median run, or the sample of a seed."""
    run = text.partition('\nruns:\n    ')[2].partition(' = ')[0] or None
    model = _model(text, run)
    if sample is None:
        return model
    configuration = dataclasses.replace(model.configuration, mode=SAMPLED, seed=sample)
    return dataclasses.replace(model, configuration=configuration)


# ---- the parts of a program while it is drawn --------------------------------------------------------


@dataclass
class _Owner:
    """An entity, or a template with its members."""

    name: str
    members: tuple  # the names of the members: the entity itself, or the instances
    values: list = field(default_factory=list)
    parts: list = field(default_factory=list)  # the rows of its flows, solvers, events and assertions
    own: dict = field(default_factory=dict)  # {a member: its own rows}

    @property
    def template(self):
        return self.members != (self.name,)


@dataclass
class _Value:
    """A named value that an expression can read. `owner` is None for a value of the root, and an event for a
    parameter or a local of it. `ref` is the quantity by which a read of it is a plain number from `low` to
    `high` ('' for a plain number), and `rank` the last group whose rates it reads."""

    owner: object
    name: str
    kind: str  # 'number', 'bool', 'enum' or 'text'
    ref: str = ''
    low: float = 0
    high: float = 2
    words: frozenset = frozenset()
    rank: int = -1
    writable: bool = False
    members: tuple = ()  # of an enum
    write: object = None  # () -> the text of a new value
    formula: bool = False  # whether a stage can replace it


@dataclass
class _Stock:
    owner: object  # an `_Owner`, or the `_Event` of a local stock
    name: str
    group: object
    level: float  # parts of the size of the group
    low: float | None
    high: float | None
    solved: bool = False
    rows: dict = field(default_factory=dict)  # {'outflow.capacity': its text}
    ends: dict = field(default_factory=lambda: {'outflow': [], 'inflow': []})  # the names of the flows there


@dataclass
class _Flow:
    """A directed flow, a route, or a leg of a flow with legs (`parent`)."""

    owner: object
    name: str
    kind: str  # 'flow', 'route' or 'leg'
    source: _Stock | None
    sink: _Stock | None
    group: object
    parent: str = ''
    solved: bool = False
    settings: dict = field(default_factory=dict)  # {'request': its text}

    @property
    def path(self):
        return f'{self.parent}.{self.name}' if self.parent else self.name


@dataclass
class _Group:
    number: int
    units: tuple
    size: float
    rate: float  # the size in one horizon
    mode: str
    stocks: list = field(default_factory=list)
    flows: list = field(default_factory=list)
    solver: bool = False
    routes: bool = False
    steps: bool = False  # whether a setting steps at key times
    open: bool = False  # whether another group can read the rates of a solver whose problem moves

    @property
    def still(self):
        """Whether a condition can watch the rates of the group: the engine watches a rate that holds."""
        return self.mode == 'held' and not self.steps


@dataclass
class _Slot:
    """A setting that a flow, a leg or a side of a stock can have: a stage can write it."""

    holder: object  # a `_Flow` or a `_Stock`
    name: str  # 'request', or 'outflow.request' of a stock
    group: _Group

    @property
    def kind(self):
        """The holder and the name of the setting, as the inventory names them."""
        if isinstance(self.holder, _Stock):
            return tuple(self.name.split('.'))
        return self.holder.kind, self.name

    @property
    def signed(self):
        return self.name == 'request' and self.holder.kind == 'route'


@dataclass
class _Event:
    owner: _Owner
    name: str
    number: int
    params: list = field(default_factory=list)  # (the row, `_Value` or None, how to draw an argument)
    locals: list = field(default_factory=list)  # `_Value`
    rows: list = field(default_factory=list)  # of the locals and the flows
    triggers: list = field(default_factory=list)
    steps: list = field(default_factory=list)
    started: bool = False
    entity: tuple | None = None  # (a parameter that names a member, its template)
    size: _Value | None = None  # a numeric local that others read and write
    pipe: _Flow | None = None
    kind: str = 'plain'


class _Place(NamedTuple):
    """Where an expression stands: the member that `this` names, the groups whose rates it can read (those
    before `rank`), what else it can read, and the event whose names it sees."""

    owner: object
    rank: float
    allow: frozenset
    event: object = None
    named: bool = True  # whether a part of it can be a formula with a name
    formulas: bool = True  # whether it reads formulas that a stage can replace: a new one of these reads none


class _Number(NamedTuple):
    """The text of an expression of a plain number, and the interval of its values."""

    text: str
    low: float
    high: float


def _decimal(number, digits=4):
    """A number as a decimal text with no exponent."""
    if number == 0:
        return '0'
    places = max(0, digits - 1 - math.floor(math.log10(abs(number))))
    text = f'{number:.{places}f}'
    return text.rstrip('0').rstrip('.') if '.' in text else text


def _indented(rows):
    return [f'    {row}' for row in rows]


class _Draw:
    """One program while it is drawn."""

    def __init__(self, seed, main=(), want=()):
        self.rng = random.Random(seed)
        self.names, self.want = set(), want
        # The settings that `want` names: (their holder, their name, their form).
        self.asked = [
            (found['holder'], found['name'], found['form'] or 'a number')
            for found in map(SETTING.fullmatch, want)
            if found is not None
        ]
        self.horizon = self.pick(*HORIZONS)
        plain = not FREE & set(main) and self.chance(0.45)
        eager = self.pick(0.3, 0.7, 1, 1.5)  # how many main constructs a program draws
        self.on = {
            name
            for name, (weight, _) in MAIN.items()
            if self.chance(weight * eager) and not (plain and name in FREE)
        } | set(main)
        self.sought = {kind for word, kind in KINDS for name in want if name.endswith(f' reads {word}')}
        self.plain = plain
        self.entities, self.templates = [], []
        self.groups, self.values, self.events = [], [], []
        self.root = []  # the rows of the root
        self.asserts, self.setup, self.inputs = [], [], []
        self.slots = []
        self.readings = self.sites = self.pipes = None

    # ---- choices ---------------------------------------------------------------------------------

    def has(self, *names):
        return any(name in self.on for name in names)

    def chance(self, p):
        return self.rng.random() < p

    def pick(self, *choices):
        return self.rng.choice(choices)

    def weighted(self, **weights):
        return self.rng.choices(list(weights), [float(weight) for weight in weights.values()])[0]

    def asks(self, kinds):
        """The kind that a construct of `want` names in {a construct: a kind of drawing}, or None."""
        return next((kind for name, kind in kinds.items() if name in self.want), None)

    def some(self, items, low=1, high=None):
        items = list(items)
        return self.rng.sample(items, self.rng.randint(low, min(len(items), high or len(items))))

    def name(self, capital=False):
        while True:
            count = self.pick(2, 2, 3)
            found = ''.join(self.pick(*'bdfgklmnprstvz') + self.pick(*'aeiou') for _ in range(count))
            if found not in self.names and found not in RESERVED:
                self.names.add(found)
                return found.capitalize() if capital else found

    # ---- quantities ------------------------------------------------------------------------------

    def part(self, low, high):
        """A number from `low` to `high`: on a grid of eighths in most cases, so that times and levels meet."""
        if self.chance(0.6):
            found = [k / 8 for k in range(math.ceil(low * 8), math.floor(high * 8) + 1)]
            if found:
                return self.pick(*found)
        return round(self.rng.uniform(low, high), 4)

    def hours(self, part):
        """A time or a duration: a part of the horizon, with 7 digits in the unit of the text. It is in minutes
        or days only where that is the same time as in hours: two times that differ by less than the
        smallest time that a run tells apart would make a different run on each judge."""
        hours = part * self.horizon
        unit, size = self.pick(('h', 1), ('h', 1), ('h', 1), ('min', Fraction(1, 60)), ('day', 24))
        text = _decimal(hours / size, 7)
        if Fraction(text) * size != Fraction(short := _decimal(hours, 7)):
            unit, text = 'h', short
        return f'{text} {unit}'

    def amount(self, group, part):
        unit, size = self.pick(group.units[0][0], group.units[0][0], *group.units[0])
        return f'{_decimal(part * group.size / size)} {unit}'

    def rate(self, group, part):
        unit, size = self.pick(group.units[1][0], group.units[1][0], *group.units[1])
        return f'{_decimal(part * group.rate / size)} {unit}'

    # ---- paths -----------------------------------------------------------------------------------

    def path(self, owner, name, place):
        """A path to a part of an owner from a place: `this.x`, `member.x`, a bare name of an event, or of
        the root."""
        if owner is None or isinstance(owner, _Event):
            return name
        if place.owner is owner and (owner.template or self.chance(0.6)):
            return f'this.{name}'
        return f'{self.pick(*owner.members)}.{name}'

    def visible(self, owner, place):
        """Whether a place can name a part of an owner."""
        return owner is place.event or not isinstance(owner, _Event)

    def stock_path(self, stock, place):
        return self.path(stock.owner, stock.name, place)

    # ---- numbers ---------------------------------------------------------------------------------

    def readable(self, place, kind='number'):
        """The values of a kind that an expression at a place can read."""
        found = [
            value for value in self.values if value.kind == kind and (place.formulas or not value.formula)
        ]
        if place.event is not None:
            found += [value for value in place.event.locals if value.kind == kind]
            found += [value for _, value, _ in place.event.params if value is not None and value.kind == kind]
        return [value for value in found if value.words <= place.allow and self.known(value, place)]

    def known(self, value, place):
        """Whether a setting at a place can read a value: a result of a solver of an earlier group only."""
        return value.rank < 0 or place.rank == math.inf or self.groups[value.rank] in self.heard(place)

    def read(self, value, place):
        """The read of a number as a plain number."""
        path = self.path(value.owner, value.name, place)
        return _Number(f'{path} / ({value.ref})' if value.ref else path, value.low, value.high)

    def flows_read(self, place):
        return [
            flow for group in self.heard(place) for flow in group.flows if self.visible(flow.owner, place)
        ]

    def heard(self, place):
        """The groups whose rates an expression at a place can read. A group that holds hears held groups."""
        held = place.rank < len(self.groups) and self.groups[int(place.rank)].mode == 'held'
        return [
            group
            for group in self.groups
            if group.number < place.rank
            and (group.mode == 'held' or not held)
            and (group.still or not group.solver or group.open)
            and (self.crossed == 'rates' or place.rank == math.inf)
        ]

    def levels(self, place):
        alone = self.apart(place)
        return [
            stock
            for group in self.groups
            if not alone or group.number == place.rank
            for stock in group.stocks
            if not isinstance(stock.owner, _Event)
        ]

    def apart(self, place):
        """Whether a setting here reads the levels of its own group only: a level of another group joins the
        two sets of rates. A joined set has one solver at most, and no setting of it reads a rate of it."""
        solvers = sum(group.solver for group in self.groups)
        return place.rank < math.inf and (self.crossed == 'rates' or solvers > 1)

    def level(self, place, stock=None):
        """The level of a stock as a part of the size of its group."""
        stock = stock or self.pick(*self.levels(place))
        high = stock.high if stock.high is not None else 50
        size = self.amount(stock.group, 1)
        read = f'{self.stock_path(stock, place)} / ({size})'
        return _Number(read if stock.low is not None else f'max(0, {read})', 0, high)

    def clock(self):
        return _Number(f't / ({self.hours(1)})', 0, 1)

    def rate_read(self, place):
        """The rate of a flow, of a side of a route, of a side of a stock, or a served fraction."""
        flow = self.pick(*self.flows_read(place))
        path, one = self.path(flow.owner, flow.path, place), self.rate(flow.group, 1)
        kind = self.weighted(
            rate=5, side=2 * (flow.kind == 'route'), fraction=flow.kind == 'leg', end=1, setting=1.5
        )
        asked = self.asks(
            {
                'read of a side of a route': 'side',
                'read of a served fraction': 'fraction',
                'read of the actual rate of an endpoint': 'end',
                **SETTING_READS,
            }
        )
        if asked in ('setting', 'end', {'route': 'side', 'leg': 'fraction'}.get(flow.kind)):
            kind = asked
        if kind == 'fraction':
            return _Number(f'{path.rpartition(".")[0]}.served_fraction', 0, 1)
        settings = [name for name, text in flow.settings.items() if text]
        if kind == 'setting' and settings and flow.kind != 'route':
            return _Number(f'max(0, {path}.{self.pick(*settings)} / ({one}))', 0, 10)
        ends = [
            (stock, side)
            for stock, side in ((flow.source, 'outflow'), (flow.sink, 'inflow'))
            if stock is not None and self.visible(stock.owner, place)
        ]
        if kind == 'end' and ends:
            stock, side = self.pick(*ends)
            if LEVEL in place.allow and stock.low is not None and not self.apart(place) and self.chance(0.4):
                end = 'source' if side == 'outflow' else 'sink'
                end = f'forward.{end}' if flow.kind == 'route' else end
                return _Number(f'{path}.{end} / ({self.amount(stock.group, 1)})', 0, stock.high or 50)
            return _Number(f'{self.stock_path(stock, place)}.{side}.actual_rate / ({one})', 0, 10)
        if flow.kind == 'route':
            if kind == 'side':
                return _Number(f'{path}.{self.pick("forward", "backward")}.actual_rate / ({one})', 0, 10)
            return _Number(f'abs({path}.actual_rate / ({one}))', 0, 10)
        return _Number(f'{path}.actual_rate / ({one})', 0, 10)

    def keyed(self, place, by=None):
        """A keyed read: a reading by the time, a level, a rate, a stored value or a fixed key, or the
        member with the greatest value of a formula."""
        table, still = self.readings, place._replace(allow=place.allow & STILL, named=False)
        stored = [value for value in self.readable(still) if value.high <= 10]
        by = by or self.weighted(
            time=3,
            level=3 * (LEVEL in place.allow and bool(self.levels(place))),
            rate=RATE in place.allow and bool(self.flows_read(place)),
            stored=2 * bool(stored),
            fixed=1,
        )
        name = f'{table["owner"].name}.instances'
        factor, low, high = table['factor']
        if by == 'time':
            if place.rank < len(self.groups):
                self.groups[int(place.rank)].steps = True
            if self.chance(0.5):
                return _Number(f'{name}.by({table["hour"]}).at(t).{factor}', low, high)
            return _Number(f'{name}.by({table["key"]}).at({self.clock().text}).{factor}', low, high)
        key = {
            'level': lambda: self.level(place).text,
            'rate': lambda: self.rate_read(place).text,
            'stored': lambda: self.read(self.pick(*stored), place).text,
            'fixed': lambda: _decimal(self.part(0, 1.5)),
        }[by]()
        by_key = f'.by({self.pick(table["key"], table["mark"])})' if self.chance(0.8) else ''
        return _Number(f'{name}{by_key}.at({key}).{factor}', low, high)

    def members(self, place, live=True):
        """A collection of the sites: all, some by a test, a literal, or a named one."""
        sites, name = self.sites, f'{self.sites["owner"].name}.instances'
        kind = self.weighted(all=4, rank=1, flag=1, link=1, literal=1, named=1)
        kind = self.asks({'where by a link': 'link'}) or kind
        if kind == 'rank':
            return f'{name}.where({sites["rank"]} {self.pick(">=", "<", "!=")} {self.pick(1, 2)})'
        if kind == 'flag':
            return f'{name}.where({sites["flag"]})'
        if kind == 'link':
            at = (
                'this'
                if place.owner is sites['owner'] and self.chance(0.5)
                else self.pick(*sites['owner'].members)
            )
            return f'{name}.where({sites["link"]} == {at})'
        if kind == 'literal':
            return f'<{", ".join(self.some(sites["owner"].members))}>'
        return self.pick(*sites['named']) if kind == 'named' else name

    def counted(self, place, moving=None):
        """A reduction of members, of occurrences or of the flows of a stock, as a number."""
        sites, events = self.sites, [event for event in self.events if event.owner.template is False]
        ends = [
            (stock, side)
            for group in self.heard(place)
            for stock in group.stocks
            if not isinstance(stock.owner, _Event)
            for side, met in stock.ends.items()
            if met
        ]
        occurrences = any(name.endswith(' of occurrences') for name in self.want)
        kind = self.weighted(
            members=2 * (sites is not None and not moving),
            occurrences=(8 if occurrences else 2) * bool(events),
            flows=1.5 * bool(ends) * (RATE in place.allow),
            none=0.01,
        )
        if kind == 'members':
            count = len(sites['owner'].members)
            of, value = self.members(place), sites['number']
            what = self.weighted(sum=2, count=1, true=1, least=1, most=1)
            if what == 'sum':
                return _Number(f'sum({of}.{value.name}) / {count}', 0, value.high)
            if what == 'count':
                return _Number(f'count({of}) / {count}', 0, 1)
            if what == 'true':
                return _Number(f'count({of}.{sites["live"].name}) / {count}', 0, 1)
            name = f'{sites["owner"].name}.instances'
            return _Number(f'{"min" if what == "least" else "max"}({name}.{value.name})', 0, value.high)
        if kind == 'occurrences':
            event = self.pick(*events)
            of = f'{self.path(event.owner, event.name, place)}.occurrences'
            what = self.weighted(count=2, field=2, started=0.7, size=2 * (event.size is not None))
            if what == 'count':
                return _Number(f'min(count({of}), 4) / 4', 0, 1)
            if what == 'field':
                return _Number(f'min(count({of}.{self.pick("done", "active")}), 4) / 4', 0, 1)
            if what == 'started':
                return _Number(
                    f'min(count({of}.where(started >= {self.hours(self.part(0, 0.5))})), 4) / 4', 0, 1
                )
            size, how = event.size, self.pick('sum', 'min', 'max', 'latest', 'where', 'by')
            if how == 'sum':
                return _Number(f'min(sum({of}.{size.name}), 4) / 4', 0, 1)
            if how == 'where' and event.params:
                where = [
                    value.name
                    for _, value, _ in event.params
                    if value is not None and value.kind == 'number' and not value.ref
                ]
                if where:
                    return _Number(f'min(sum({of}.where({where[0]} >= 0.5).{size.name}), 4) / 4', 0, 1)
            read = f'{of}.at(t).{size.name}' if how == 'latest' else f'{of}.by({size.name}).at(5).{size.name}'
            if how in ('min', 'max'):
                read = f'{how}({of}.{size.name})'
            return _Number(f'({read} if count({of}) > 0 else 1)', 0, 2)
        if kind == 'flows':
            stock, side = self.pick(*ends)
            of, one = f'{self.stock_path(stock, place)}.{side}.flows', self.rate(stock.group, 1)
            what = self.weighted(count=2, rate=2, most=1, request=1, at=0.7, ends=0.7)
            if what == 'count':
                return _Number(f'count({of}) / 4', 0, 5)
            if what == 'ends':
                other = 'sink' if side == 'outflow' else 'source'
                stocks = [
                    each
                    for each in stock.group.stocks
                    if not isinstance(each.owner, _Event) and not each.owner.template
                ]
                if stocks:
                    return _Number(
                        f'count({of}.where({other} == {self.stock_path(self.pick(*stocks), place)})) / 2',
                        0,
                        5,
                    )
            if what == 'at':
                return _Number(
                    f'{of}.by(actual_rate).at({self.rate(stock.group, 1000)}).actual_rate / ({one})', 0, 10
                )
            how = {'rate': 'sum', 'request': 'sum'}.get(what, self.pick('min', 'max'))
            read = 'request' if what == 'request' and not stock.group.routes else 'actual_rate'
            return _Number(f'max(0, {how}({of}.{read}) / ({one}))', 0, 10)
        return _Number('1', 1, 1)

    def history(self, place):
        """`since` of an event or `elapsed` of a value, as a part of the horizon."""
        events = [event for event in self.events if not event.owner.template or event.owner is place.owner]
        if events and self.chance(0.6):
            path = self.path((event := self.pick(*events)).owner, event.name, place)
            return _Number(
                f'(since({path}) / ({self.hours(1)}) if count({path}.occurrences) > 0 else 1)', 0, 1
            )
        value = self.pick(*[value for value in self.values if value.writable])
        return _Number(f'elapsed({self.path(value.owner, value.name, place)}) / ({self.hours(1)})', 0, 1)

    def test(self, place, watched=False):
        """A yes/no of values that hold: a flag, a member of an enum, a text, a link, or a comparison."""
        still = place._replace(allow=place.allow & STILL, named=False)
        found = [value for kind in ('bool', 'enum', 'text') for value in self.readable(still, kind)]
        if found and self.chance(0.6):
            value = self.pick(*found)
            path = self.path(value.owner, value.name, place)
            if value.kind == 'bool':
                text = f'{self.pick("", "", "not ")}{path}'
            elif value.kind == 'enum':
                text = f'{path} {self.pick("==", "==", "!=")} {self.pick(*value.members)}'
            else:
                text = f'{path} {self.pick("==", "!=")} "{self.pick("north", "south")}"'
        elif self.sites is not None and self.chance(0.3):
            sites, name = self.sites, f'{self.sites["owner"].name}.instances'
            text = self.pick(
                f'any({name}.{sites["live"].name})',
                f'all({name}.{sites["live"].name})',
                f'{self.pick(*sites["owner"].members)}.{sites["link"]} == {self.pick(*sites["owner"].members)}',
            )
        else:
            number = self.read(self.pick(*self.readable(still)), place)
            bound = _decimal(self.part(0.25, 1.5))
            text = self.pick(
                f'{number.text} {self.pick(">=", "<=", "<", ">")} {bound}',
                f'{number.text} in [0.25, {bound}]' if float(bound) > 0.25 else f'{number.text} >= {bound}',
            )
        if self.chance(0.12):
            return f'({text}) {self.pick("and", "or")} ({self.test(place)})'
        return text

    def switch(self, place):
        """A yes/no by which a rate jumps: by the time, or by a level."""
        if LEVEL in place.allow and self.chance(0.5) and self.levels(place):
            stock = self.pick(*self.levels(place))
            top = stock.high if stock.high is not None else 1.5
            return f'{self.stock_path(stock, place)} {self.pick("<", "<=", ">", ">=")} {self.amount(stock.group, top * self.part(0.1, 0.9))}'
        return f't {self.pick("<", "<=", ">", ">=")} {self.hours(self.part(0.1, 0.9))}'

    def atom(self, place):
        allow = place.allow
        readable = self.readable(place)
        kind = self.weighted(
            constant=2,
            value=4 * bool(readable),
            clock=2 * (CLOCK in allow),
            level=3 * (LEVEL in allow and bool(self.levels(place))),
            rate=1.5
            * (RATE in allow and bool(self.flows_read(place)) and self.has('rate that reads a rate')),
            key=1.5 * (KEY in allow and self.readings is not None),
            count=COUNT in allow and self.has('reduction of what changes', 'solver over a collection'),
            history=HISTORY in allow and self.has('since or elapsed'),
        )
        if kind == 'constant':
            number = self.part(0.25, 1.5)
            return _Number(_decimal(number), number, number)
        if kind == 'value':
            return self.read(self.pick(*readable), place)
        if kind == 'clock':
            return self.clock()
        return {
            'level': self.level,
            'rate': self.rate_read,
            'key': self.keyed,
            'count': self.counted,
            'history': self.history,
        }[kind](place)

    def number(self, place, depth=0):
        """A random expression of a plain number that is not below zero."""
        deep = depth < 2
        kind = self.weighted(
            atom=4,
            scaled=1,
            sum=deep,
            product=deep,
            least=0.8 * deep,
            most=0.5 * deep,
            gap=0.7 * deep,
            clip=0.6 * deep,
            abs=0.5 * deep,
            ratio=0.5 * deep,
            choice=1.2 * deep,
            jump=deep * (JUMP in place.allow or CLOCK in place.allow),
            curve=1.5 * deep * (CURVE in place.allow and self.has('curved rate')),
        )
        if kind == 'atom':
            return self.atom(place)
        a = self.number(place, depth + 1)
        if kind == 'scaled':
            k = self.part(0.25, 1.25)
            return _Number(f'{_decimal(k)} * ({a.text})', k * a.low, k * a.high)
        if kind == 'curve':
            return self.curve(a)
        b = self.number(place, depth + 1)
        if kind == 'sum':
            return _Number(f'({a.text}) + ({b.text})', a.low + b.low, a.high + b.high)
        if kind == 'product':
            return _Number(f'({a.text}) * ({b.text})', a.low * b.low, a.high * b.high)
        if kind == 'least':
            return _Number(f'min({a.text}, {b.text})', min(a.low, b.low), min(a.high, b.high))
        if kind == 'most':
            return _Number(f'max({a.text}, {b.text})', max(a.low, b.low), max(a.high, b.high))
        if kind == 'gap':
            return _Number(f'max(0, ({a.text}) - ({b.text}))', 0, a.high)
        if kind == 'clip':
            low = self.part(0, 0.5)
            high = low + self.part(0.25, 1)
            return _Number(f'clip({a.text}, {_decimal(low)}, {_decimal(high)})', low, high)
        if kind == 'abs':
            return _Number(f'abs(({a.text}) - ({b.text}))', 0, max(a.high, b.high))
        if kind == 'ratio':
            return _Number(f'({a.text}) / ({b.text} + 0.5)', 0, 2 * a.high)
        test = self.switch(place) if kind == 'jump' else self.test(place)
        return _Number(f'({a.text} if {test} else {b.text})', min(a.low, b.low), max(a.high, b.high))

    def curve(self, a):
        """A function of a number that is no polynomial."""
        kind = self.asks(CURVES) or self.pick(*CURVES.values(), 'rise')
        high = min(a.high, 50)
        if kind == 'exp':
            return _Number(f'exp(-({a.text}))', 0, 1)
        if kind == 'rise':
            return _Number(f'1 - exp(-({a.text}))', 0, 1)
        if kind == 'sqrt':
            return _Number(f'sqrt({a.text})', 0, math.sqrt(high))
        if kind == 'power':
            power = self.pick('0.5', '1.5', '2', '0.7')
            return _Number(f'({a.text}) ** {power}', 0, high ** float(power))
        if kind == 'expm1':
            return _Number(f'expm1(min({a.text}, 1))', 0, math.e - 1)
        if kind == 'erf':
            return _Number(f'erf({a.text})', 0, 1)
        return _Number(f'ln(1 + ({a.text}))' if kind == 'ln' else f'log1p({a.text})', 0, math.log(1 + high))

    def named(self, number, place):
        """A number, at times by the name of a new formula of the member that owns the place."""
        if not (
            place.named and isinstance(place.owner, _Owner) and place.event is None and self.chance(0.25)
        ):
            return number
        name = self.name()
        hint = f' scale {self.pick(1, 2)}' if self.chance(0.15) else ''
        kind = self.pick('', '', ': formula(1)')
        place.owner.values.append(f'{name}{kind} = formula({number.text}){hint}')
        return _Number(f'this.{name}', number.low, number.high)

    # ---- settings --------------------------------------------------------------------------------

    def place_of(self, slot, owner=None, event=None):
        """Where the formula of a setting stands: in its holder, or in a stage of an event of `owner`."""
        group = slot.group
        allow = MODES[group.mode] - ({KEY} if self.readings is None else set())
        return _Place(owner or slot.holder.owner, group.number, allow, event, named=owner is None)

    def setting(self, slot, place, special=None):
        """The text of a setting: a number, or a formula."""
        group, capacity = slot.group, slot.name.endswith('capacity')
        rate = self.rate(group, self.part(0.5, 3) if capacity else self.part(0.25, 2.5))
        own = [
            stock
            for stock in (getattr(slot.holder, 'source', None), getattr(slot.holder, 'sink', None))
            if stock is not None and self.visible(stock.owner, place)
        ] or ([slot.holder] if isinstance(slot.holder, _Stock) else [])
        if special is not None:
            return special(slot, place, own, rate)
        if self.chance({'held': 0.5, 'clock': 0.3, 'free': 0.15}[group.mode]):
            sign = '-' if slot.signed and self.chance(0.5) else ''
            return f'{sign}{rate}'
        number = self.number(place)
        if number.high > 4:
            number = _Number(f'min({number.text}, {self.pick(2, 3, 4)})', number.low, 4)
        number = self.named(number, place)
        if slot.signed:
            if LEVEL in place.allow and len(own) == 2 and self.chance(0.5):
                a, b = (self.stock_path(stock, place) for stock in own)
                return f'formula(({a} - {b}) / ({self.hours(self.part(0.25, 2))}))'
            return f'formula(({number.text} - {_decimal(self.part(0.25, 1))}) * ({rate}))'
        if LEVEL in place.allow and own and self.has('rate by its own level') and self.chance(0.4):
            return self.feedback(slot, place, own, rate)
        return f'formula(({number.text}) * ({rate}))'

    def feedback(self, slot, place, own, rate):
        """A rate by the level of the flow's own stock."""
        stock = self.pick(*own)
        path, tau = self.stock_path(stock, place), self.hours(self.part(0.2, 2))
        read = path if stock.low is not None else f'max(0 {stock.group.units[0][0][0]}, {path})'
        if stock is getattr(slot.holder, 'sink', None) or self.chance(0.2):
            top = self.amount(stock.group, stock.high or self.part(0.5, 2))
            return f'formula(max({top} - {path}, 0) / ({tau}))'
        return self.pick(f'formula({read} / ({tau}))', f'formula(min({read} / ({tau}), {rate}))')

    def curved(self, slot, place, own, rate):
        """A rate that is a curve of a level or of the time."""
        base = self.level(place, self.pick(*own)) if own and self.chance(0.7) else self.clock()
        return f'formula(({self.named(self.curve(base), place).text}) * ({rate}))'

    def peak(self, slot, place, own, rate):
        """A rate that is high only in a narrow window of the time, of a level, or of both."""
        at = self.part(0.1, 0.9)
        stocks = own or self.levels(place)
        level = LEVEL in place.allow and bool(stocks)
        by = self.weighted(clock=3, level=2 * level, both=level)
        if level:
            by = self.asks({'peak by a level': 'level', 'peak by the clock and a level': 'both'}) or by
        reads = []  # (what the window reads, its lower end, its width, the unit)
        if by != 'level':
            reads.append(('t', at * self.horizon, self.horizon, 'h'))
        if by != 'clock':
            stock = self.pick(*stocks)
            size, unit = stock.group.size, stock.group.units[0][0][0]
            reads.append((self.stock_path(stock, place), (stock.high or 1.5) * at * size, size, unit))
        tests, offs = [], []
        for read, low, whole, unit in reads:
            width = self.pick(*WIDTHS) * self.rng.uniform(0.5, 1) * whole
            a, b = f'{_decimal(low, 9)} {unit}', f'{_decimal(low + width, 9)} {unit}'
            tests.append(f'{read} in [{a}, {b}]' if self.chance(0.3) else f'{read} >= {a} and {read} <= {b}')
            offs.append(f'exp(-(({read} - {a}) / ({_decimal(width, 9)} {unit})) ** 2)')
        base = self.rate(slot.group, self.part(0.25, 1))
        if CURVE in place.allow and self.chance(0.3):  # a smooth peak, and a step in its window
            return (
                f'formula({base} + ({rate}) * ({" * ".join(offs)}) * (1 if {" and ".join(tests)} else 0.9))'
            )
        return f'formula({rate} if {" and ".join(tests)} else {base})'

    def resting(self, slot, place, own, rate):
        """A rate that is high only on the side of a level from which the flow moves the level back."""
        stock = self.pick(*own)
        fills = stock is slot.holder.sink
        level = self.amount(stock.group, (stock.high or 1.5) * self.part(0.25, 0.75))
        low = self.rate(slot.group, self.pick(0, 0, 0.1))
        test = f'{self.stock_path(stock, place)} {self.pick("<", "<=") if fills else self.pick(">", ">=")} {level}'
        return f'formula({rate} if {test} else {low})'

    def metered(self, slot, place, own, rate):
        """A rate that reads the rate of an earlier group."""
        read = self.rate_read(place)
        results = [value for value in self.readable(place) if RATE in value.words]
        if results and 'rate that reads a result' in self.want:
            read = self.read(self.pick(*results), place)
        return f'formula(({read.text} * {self.pick("0.25", "0.5", "1")} + 0.25) * ({rate}))'

    def by_key(self, by):
        def made(slot, place, own, rate):
            return f'formula(({self.keyed(place, by).text}) * ({rate}))'

        return made

    # ---- the members, the stocks and the flows -----------------------------------------------------

    def group(self, mode):
        """A new group. The groups are numbered in the order in which their rates can be read."""
        units = self.pick(*DIMENSIONS)
        size = self.pick(*SIZES)
        made = _Group(len(self.groups), units, size, size / self.horizon, mode, open=self.chance(0.1))
        self.groups.append(made)
        return made

    def stock(self, owner, group, junction=False, starts=None):
        """A stock with its bounds and its level at the start, in parts of the size of its group."""
        low, high = 0, self.pick(None, None, 1, 1.5, 2)
        level = self.weighted(empty=1.5, full=high is not None, inside=4)
        level = (
            {'empty': 0, 'full': high, 'inside': self.part(0.25, 0.875)}[level] if starts is None else starts
        )
        if junction:
            low = high = level = 0
        elif self.chance(0.05):
            low = None
        found = _Stock(owner, self.name(), group, level, low, high)
        group.stocks.append(found)
        return found

    def flow(self, owner, group, source, sink, kind='flow', parent='', name=None, event=None):
        """A flow or a leg between two stocks (None: SOURCE or SINK), known to its group and its ends."""
        found = _Flow(event or owner, name or self.name(), kind, source, sink, group, parent)
        group.flows.append(found)
        for stock, side in ((source, 'outflow'), (sink, 'inflow')):
            if stock is not None:
                stock.ends[side].append(found)
                if kind == 'route':
                    stock.ends['inflow' if side == 'outflow' else 'outflow'].append(found)
        group.routes |= kind == 'route'
        for setting, weight in (('request', 1), ('capacity', 0.35)):
            if self.chance(weight) or (source is None and sink is None):
                found.settings[setting] = None
                if event is None:
                    self.slots.append(_Slot(found, setting, group))
        return found

    def legs(self, owner, group, stocks, event=None):
        """A flow with two to four legs. At least one of them meets a stock."""
        parent, made = self.name(), []
        for k in range(self.pick(2, 2, 3, 4)):
            source, sink = self.pick(None, *stocks), self.pick(None, *stocks)
            if source is sink:
                source, sink = (
                    (source or self.pick(*stocks), None) if k == 0 or self.chance(0.8) else (None, None)
                )
            made.append(self.flow(owner, group, source, sink, 'leg', parent, event=event))
        return made

    def network(self, group, owners, count, chain):
        """The stocks of a group of entities, and their flows."""
        stocks = [self.stock(self.pick(*owners), group) for _ in range(count)]
        if self.junctions and (group.mode != 'held' or self.chance(0.2) or group is self.last):
            self.junctions = False
            middle = self.stock(self.pick(*owners), group, junction=True)
            stocks.insert(self.rng.randint(0, len(stocks)), middle)
            before, after = [stock for stock in stocks if stock is not middle], self.pick(None, *stocks)
            self.flow(self.pick(*owners), group, self.pick(None, *before), middle)
            self.flow(self.pick(*owners), group, middle, after if after is not middle else None)
        if chain:
            for a, b in pairwise(stocks):
                kind = 'route' if self.has('route') and self.chance(0.3) else 'flow'
                self.flow(self.pick(*owners), group, a, b, kind)
            self.flow(self.pick(*owners), group, stocks[-1], None)
        elif len(stocks) > 1 and self.routes:
            self.routes = False
            self.flow(self.pick(*owners), group, *self.rng.sample(stocks, 2), 'route')
        for _ in range(self.rng.randint(1, 2) if chain else self.rng.randint(len(stocks), len(stocks) + 2)):
            kind = self.weighted(drain=3, fill=2, link=2 * (len(stocks) > 1))
            a, b = sorted(self.rng.sample(range(len(stocks)), 2)) if len(stocks) > 1 else (0, 0)
            source = None if kind == 'fill' else stocks[a]
            sink = stocks[b] if kind != 'drain' else None
            self.flow(self.pick(*owners), group, source, sink)
        return stocks

    def make_sites(self, mode, chain):
        """The template of the sites with its members, a stock in each, a hub that serves them, and the
        connections that links name."""
        group = self.group(mode)
        count = self.rng.randint(8, 24) if chain else self.rng.randint(2, 5)
        owner = _Owner(self.name(capital=True), tuple(self.name() for _ in range(count)))
        self.templates.append(owner)
        stock = self.stock(owner, group)
        names = {key: self.name() for key in ('rank', 'flag', 'link', 'number', 'live', 'named')}
        moving = self.has('priority by a moving key')
        number = _Value(
            owner, names['number'], 'number', writable=True, write=lambda: _decimal(self.part(0, 2))
        )
        live = _Value(owner, names['live'], 'bool', writable=True)
        self.values += [
            number,
            live,
            _Value(owner, names['rank'], 'number', high=3),
            _Value(owner, names['flag'], 'bool'),
        ]
        owner.values += [
            f'input {names["rank"]} = 0',
            f'input {names["flag"]}: bool = {self.pick("true", "false")}',
            f'{names["link"]}: {owner.name}',
            f'{names["number"]} = {_decimal(self.part(0, 2))} in [0, 2]',
            f'{names["live"]}: bool = {self.pick("true", "false")}',
        ]
        load, spread = self.name(), self.name()
        owner.values.append(
            f'{load}: formula(1) = formula(0.5 * this.{names["rank"]} + this.{names["number"]})'
        )
        self.values.append(_Value(owner, load, 'number', high=3.5, formula=True))
        self.formulas.append((owner, load, False))
        if self.has('draw'):
            owner.values.append(f'{spread} = {self.distribution()}')
            self.spreads.append((owner, spread))
        for k, member in enumerate(owner.members):
            rows = [f'{names["link"]} = {self.pick(*owner.members)}']
            if self.chance(0.8):
                rows.append(f'{names["rank"]} = {self.pick(0, 1, 2, 3)}')
            if self.chance(0.4):
                rows.append(f'{names["flag"]} = {self.pick("true", "false")}')
            if self.chance(0.15):
                rows.append(f'{load} = formula({self.pick("1.5", "0.5")} * this.{names["number"]})')
            if self.has('draw') and self.chance(0.3):
                rows.append(f'{spread} = {self.distribution()}')
            if self.chance(0.5) and stock.high != 0:
                top = stock.high if stock.high is not None else 1.5
                rows.append(
                    f'{stock.name} = {self.amount(group, top * self.pick(0, 0.25, 0.5, 0.75, 1) if k else top * 0.5)}'
                )
            owner.own[member] = rows
        named = f'{names["named"]}: <{owner.name}> = <{", ".join(self.some(owner.members))}>'
        first = self.pick(None, *self.entities)
        (self.root if first is None else first.values).append(named)
        whole = names['named'] if first is None else f'{first.name}.{names["named"]}'
        names['named'], names['picked'] = [whole], whole
        if self.chance(0.15):
            bare, holder = self.name(), self.pick(*self.entities)
            holder.values.append(f'{bare}: <{owner.name}> = <>')
            names['named'].append(f'{holder.name}.{bare}')
        self.sites = {'owner': owner, 'stock': stock, 'group': group, **names, 'number': number, 'live': live}
        one = self.rng.random()
        # Each side of the collection has a flow that a solver over it can name.
        hub = None
        if moving or self.has('solver over a collection') or one < 0.6:
            hub = self.stock(self.pick(*self.entities), group, starts=self.part(0.5, 1))
            self.sites['pull'] = self.flow(owner, group, hub, stock)
            self.sites['hub'] = hub
        if hub is None or self.chance(0.6):
            self.flow(owner, group, stock, None)
        if hub is None and self.chance(0.4):
            self.flow(owner, group, None, stock)
        if hub is not None and self.chance(0.4):
            self.flow(self.pick(*self.entities), group, None, hub)
        if moving:
            gap, top = self.name(), stock.high if stock.high is not None else 2
            path = f'this.{stock.name}'
            owner.values.append(
                f'{gap} = formula({path} / ({self.amount(group, 1)}))'
                if self.chance(0.5)
                else f'{gap} = formula(abs({self.amount(group, top)} - {path}) / ({self.amount(group, 1)}))'
            )
            self.sites['gap'] = gap
        if chain or self.has('flow through a link'):
            self.connect(owner, group, stock, chain)

    def connect(self, sites, group, stock, chain):
        """A template of connections, whose links name the sites at its ends."""
        members = sites.members
        pairs = list(pairwise(members))
        if not chain:
            pairs = [
                tuple(sorted(self.rng.sample(members, 2), key=members.index))
                for _ in range(self.rng.randint(1, 3))
            ]
        pipes = _Owner(self.name(capital=True), tuple(self.name() for _ in pairs))
        self.templates.append(pipes)
        origin, destination = self.name(), self.name()
        pipes.values += [f'{origin}: {sites.name}', f'{destination}: {sites.name}']
        for member, (a, b) in zip(pipes.members, pairs, strict=True):
            pipes.own[member] = [f'{origin} = {a}', f'{destination} = {b}']
        ends = [
            _Stock(sites, f'{link}.{stock.name}', group, stock.level, stock.low, stock.high)
            for link in (origin, destination)
        ]
        kind = 'route' if self.routes and self.chance(0.6) else 'flow'
        self.routes = self.routes and kind == 'flow'
        carry = self.flow(pipes, group, *ends, kind)
        for end in ends:
            end.owner = pipes  # a formula of the connection reads the site through its link
        self.pipes = {'owner': pipes, 'flow': carry, 'ends': (origin, destination)}

    def make_readings(self):
        """A template of readings, each with a key as a number, an hour, a key that a stage writes, and a
        factor. The first key is zero, so no read is below it."""
        count = self.rng.randint(2, 6)
        owner = _Owner(self.name(capital=True), tuple(self.name() for _ in range(count)))
        self.templates.append(owner)
        key, hour, mark, factor = (self.name() for _ in range(4))
        owner.values += [
            f'input {key} = 0',
            f'input {hour}: h = 0 h',
            f'{mark} = 0 in [0,]',
            f'input {factor} = 1',
        ]
        steps = [0, *sorted(self.part(0.05, 1.2) for _ in owner.members[1:])]
        for k, (member, at) in enumerate(zip(owner.members, steps, strict=True)):
            rows = [f'{factor} = {_decimal(self.part(0.25, 2))}']
            if k:
                rows += [
                    f'{key} = {_decimal(at)}',
                    f'{hour} = {_decimal(at * self.horizon, 7)} h',
                    f'{mark} = {_decimal(at)}',
                ]
            owner.own[member] = rows
        self.readings = {'owner': owner, 'key': key, 'hour': hour, 'mark': mark, 'factor': (factor, 0.25, 2)}

    def make_values(self, owner):
        """The values of an entity: numbers, a flag, a member of an enum, a text, inputs and distributions."""

        def add(row, value):
            owner.values.append(row)
            self.values.append(value)

        for _ in range(self.rng.randint(1, 3)):
            name, kind = self.name(), self.pick('stored', 'stored', 'input')
            if owner is self.entities[0] and all(value.write is None for value in self.values):
                kind = 'stored'  # each stage has a value that it can write
            group = self.pick(*self.groups)
            what = self.weighted(plain=3, rate=2, amount=1, time=0.5)
            text = {
                'plain': _decimal,
                'rate': lambda k, group=group: self.rate(group, k),
                'amount': lambda k, group=group: self.amount(group, k),
                'time': self.hours,
            }[what]
            ref = '' if what == 'plain' else text(1)
            unit = {
                'plain': '',
                'rate': f': {group.units[1][0][0]}',
                'amount': f': {group.units[0][0][0]}',
                'time': ': h',
            }[what]
            start, scale = self.part(0.25, 1.5), f' scale {text(1)}' if self.chance(0.15) else ''
            limits = f' in [{text(0)}, {text(2)}]' if self.chance(0.6) else ''
            if kind == 'stored' and self.chance(0.12):  # an end or a scale that reads another value
                wide = self.name()
                owner.values.append(f'{self.pick("", "input ")}{wide}{unit} = {text(2)}')
                limits, scale = self.pick(
                    (f' in [{text(0)}, this.{wide}]', scale), (limits, f' scale this.{wide}')
                )
            if kind == 'input' and what in ('plain', 'time') and self.dues('draw', 0.3):
                add(
                    f'input {name}{unit} = {self.distribution(what == "time")}.draw()',
                    _Value(owner, name, 'number', ref),
                )
            elif kind == 'input':
                add(f'input {name}{unit} = {text(start)}{limits}{scale}', _Value(owner, name, 'number', ref))
                self.inputs.append((owner, name, lambda text=text: text(self.part(0.25, 1.5))))
            else:
                add(
                    f'{name}{unit} = {text(start)}{limits}{scale}',
                    _Value(
                        owner,
                        name,
                        'number',
                        ref,
                        writable=True,
                        write=lambda text=text: text(self.part(0.25, 1.75)),
                    ),
                )
        if self.chance(0.4):
            name, kind = self.name(), self.pick('', '', 'input ')
            add(
                f'{kind}{name}: bool = {self.pick("true", "false")}',
                _Value(owner, name, 'bool', writable=not kind),
            )
            if kind:
                self.inputs.append((owner, name, lambda: self.pick('true', 'false')))
        if self.has('switch') or self.chance(0.3):
            name, kind = self.name(), self.pick('', '', 'input ')
            members = tuple(self.name().upper() for _ in range(self.pick(2, 3)))
            add(
                f'{kind}{name}: enum[{", ".join(members)}] = {self.pick(*members)}',
                _Value(owner, name, 'enum', members=members, writable=not kind),
            )
            if kind:
                self.inputs.append((owner, name, lambda: self.pick(*members)))
        texts = 'write of a text' in self.want
        if texts or self.chance(0.2):
            name, kind = self.name(), '' if texts else self.pick('', 'input ')
            add(
                f'{kind}{name}: text = "{self.pick("north", "south")}"',
                _Value(owner, name, 'text', writable=not kind),
            )
            if kind:
                self.inputs.append((owner, name, lambda: self.pick('"north"', '"south"')))

    def dues(self, name, p):
        """Whether to draw a construct at a place: with probability `p` where the program has it."""
        return self.has(name) and self.chance(p)

    def distribution(self, time=False):
        """A distribution of numbers from about 0.2 to 1.5, or of times of a part of the horizon."""

        def text(number):
            return f'{_decimal(number * self.horizon / 4, 6)} h' if time else _decimal(number)

        a, b, c = sorted(self.rng.uniform(0.2, 1.5) for _ in range(3))
        b, c = b + 0.01, c + 0.02
        family = self.pick('uniform', 'triangular', 'pert', 'loguniform', 'normal', 'lognormal')
        if self.plain and self.chance(0.9):  # the families that the reference interpreter draws
            family = self.pick('uniform', 'normal')
            if family == 'normal':
                return f'normal({text(b)}, {text(b / 8)})'
        if family in ('uniform', 'loguniform'):
            return f'{family}({text(a)}, {text(c)})'
        if family in ('triangular', 'pert'):
            return f'{family}({text(a)}, {text(b)}, {text(c)})'
        spread = text(b / 8) if family == 'normal' else _decimal(self.rng.uniform(1.1, 1.6))
        return f'{family}({text(b)}, {spread}, {text(0.5 * a)}, {text(2 * c)})'

    # ---- solvers ---------------------------------------------------------------------------------

    def make_solver(self, group, owner, collection):
        """A declared solver of a group, owned by an entity: of the rates of some of its flows, or of the
        flows of a collection, with relations that zero rates satisfy, so that it has an answer."""
        group.solver = True
        place = _Place(
            owner, group.number, frozenset({KEY, COUNT} if self.readings else {COUNT}), named=False
        )
        inputs, solve, rates, relations, objectives = [], [], [], [], []
        limit = self.rate(group, self.part(0.25, 2))
        if self.chance(0.6):
            limit = self.limit(owner, group, place)
        if collection:
            sites, bound = self.sites, self.name()
            inputs.append(
                f'{bound} = {self.pick(sites["owner"].name + ".instances", sites["owner"].name + ".instances", sites["picked"])}'
            )
            named = [flow for flow in group.flows if flow.owner is sites['owner'] and flow.kind == 'flow']
            for flow in named if self.chance(0.7) else self.some(named):
                flow.solved = True
                solve.append(f'{bound}.{flow.name}.actual_rate')
                rates.append(f'sum({bound}.{flow.name}.actual_rate)')
                if self.chance(0.6):
                    ok = self.name()
                    sites['owner'].values.append(
                        f'{ok} = formula(this.{flow.name}.actual_rate <= {self.rate(group, self.part(0.25, 1))} * (0.5 + this.{sites["rank"]}))'
                    )
                    relations.append(f'all({bound}.{ok})')
                if 'request' in flow.settings and self.chance(0.6):
                    unmet, zero = self.name(), self.rate(group, 0)
                    sites['owner'].values.append(
                        f'{unmet} = formula(max({zero}, this.{flow.name}.request - this.{flow.name}.actual_rate))'
                    )
                    of = self.pick(bound, f'{bound}.where({sites["flag"]})')
                    objectives.append(f'minimize(sum({of}.{unmet}))')
        else:
            whole = [
                flow for flow in group.flows if not isinstance(flow.owner, _Event) and not flow.owner.template
            ]
            for flow in whole if self.chance(0.6) else self.some(whole, high=3):
                if flow.solved:
                    continue
                bound = self.name()
                path = self.path(flow.owner, flow.path, place).removesuffix(
                    f'.{flow.name}' if flow.parent else ''
                )
                inputs.append(f'{bound} = {path}')
                if flow.parent:
                    for leg in group.flows:
                        leg.solved |= leg.parent == flow.parent and leg.owner is flow.owner
                    solve.append(f'{bound}.served_fraction')
                    relations.append(f'{bound}.served_fraction in [0, {self.pick("0.5", "0.75", "1")}]')
                    if self.chance(0.5):
                        objectives.append(f'maximize({bound}.served_fraction)')
                    continue
                flow.solved = True
                solve.append(f'{bound}.actual_rate')
                rates.append(f'{bound}.actual_rate')
                if 'request' in flow.settings and flow.kind == 'flow' and self.chance(0.5):
                    objectives.append(
                        f'minimize(max({self.rate(group, 0)}, {bound}.request - {bound}.actual_rate))'
                    )
        if rates:
            total = ' + '.join(rates)
            form = self.weighted(least=3, most=0.7, both=1, none=1)
            if form in ('least', 'both'):
                relations.append(f'{total} <= {limit}')
            if form == 'most':
                relations.append(f'{limit} >= {total}')
            if form == 'both':
                relations[-1] += f' and {rates[0]} <= {self.rate(group, self.part(0.5, 2))}'
            if len(rates) > 1 and self.chance(0.3):
                relations.append(
                    f'{rates[0]} {self.pick("<=", "==")} {self.pick("0.5", "1", "2")} * {rates[1]}'
                )
            if self.chance(0.3):
                objectives.append(f'minimize({total})')
        if self.dues('new unknown', 0.6):
            self.unknown(solve, relations, objectives, inputs, owner)
        self.solver_rows(owner, inputs, solve, relations, objectives, group.number)

    def limit(self, owner, group, place):
        """A limit of a solver: a formula of the owner, which holds between two moments."""
        name = self.name()
        number = self.number(place, depth=1)
        owner.values.append(
            f'{name} = formula(({number.text} + 0.25) * ({self.rate(group, self.part(0.25, 1.5))}))'
        )
        return f'this.{name}'

    def unknown(self, solve, relations, objectives, inputs, owner):
        """Two new unknowns or more, whose relations always have an answer."""
        names = [self.name() for _ in range(self.pick(2, 2, 3))]
        width = self.pick(2, 5, 10)
        stored = (
            names[-1] if self.chance(0.8 if 'solver of a stored number' in self.want else 0.25) else None
        )  # a stored number that the solver determines
        for name in names:
            low = self.pick(0, 0, -width)
            self.unknown_names.append((owner, name, low, width))
            if name == stored:
                owner.values.append(f'{name} = {max(low, 0)} in [{low}, {width}]')
                solve.append(f'this.{name}')
                continue
            hints = f' = {self.pick(0, 1)}' if self.chance(0.4) else ''
            scale = f' scale {self.pick(1, 2)}' if self.chance(0.4) else ''
            solve.append(f'{name}: 1{hints} in [{low}, {width}]{scale}')
        names = [f'this.{name}' if name == stored else name for name in names]
        total = self.name()
        source = self.pick(
            *[
                value
                for value in self.values
                if value.kind == 'number' and value.owner is not None and not value.ref and value.high <= 3
            ]
            or [None]
        )
        if source is None:
            total = _decimal(self.part(0.5, 2))
        else:
            inputs.append(f'{total} = {self.path(source.owner, source.name, _Place(owner, 0, STILL))}')
        relations.append(f'{" + ".join(names)} {self.pick("==", ">=")} {total}')
        if self.chance(0.5):
            relations.append(f'{names[0]} <= {self.pick("0.5", "1", "2")} * {names[1]} + 1')
        if self.chance(0.6):
            sense = self.pick('minimize', 'maximize')
            objectives.append(f'{sense}({self.pick("2 * ", "")}{names[0]})')
        self.stored = stored

    def solver_rows(self, owner, inputs, solve, relations, objectives, rank=-1):
        """The rows of a solver. Its unknowns become values that an expression can read, a rate only where
        they are not below zero."""
        name = self.name()
        rows = [f'{name} = solver:']
        if inputs:
            rows += ['    inputs:', *(f'        {row}' for row in inputs)]
        rows += ['    solve_for:', *(f'        {row}' for row in solve)]
        if relations:
            rows += ['    constraints:', *(f'        {row}' for row in relations)]
        if objectives:
            rows += ['    objective:', *(f'        {row}' for row in objectives)]
        owner.parts += rows
        found, self.unknown_names = self.unknown_names, []
        for owner_, unknown, low, high in found:
            path = unknown if unknown == self.stored else f'{name}.{unknown}'
            self.results.append((owner_, path))
            if low >= 0:
                self.values.append(
                    _Value(owner_, path, 'number', high=high, words=frozenset({RATE}), rank=rank)
                )

    # ---- events ----------------------------------------------------------------------------------

    def make_event(self, owner, kind):
        """The names, the parameters, the locals and the flows of an event, before any expression of the
        program is drawn, so that each expression can read its occurrences."""
        event = _Event(owner, self.name(), len(self.events), kind=kind)
        self.events.append(event)
        for _ in range(self.pick(0, 0, 1, 2)):
            self.parameter(event, self.pick('plain', 'plain', 'time', 'bool', 'text'))
        if kind == 'named' or (self.sites is not None and self.chance(0.15)):
            self.parameter(event, 'member')
        if kind in ('sized', 'tap', 'batch') or self.chance(0.3):
            name = self.name()
            given = [
                value
                for _, value, _ in event.params
                if value is not None and value.kind == 'number' and not value.ref
            ]
            init = given[0].name if given and self.chance(0.6) else _decimal(self.part(0, 2))
            if self.dues('draw', 0.3):
                init = f'{self.distribution()}.draw()'
            event.size = _Value(event, name, 'number', writable=True, write=lambda: _decimal(self.part(0, 2)))
            if self.chance(0.3):  # a formula that reads a local below it
                late = self.name()
                event.rows.append(f'{late} = formula({name} * 0.5 + 0.25)')
                event.locals.append(_Value(event, late, 'number', high=1.25))
            event.rows.append(f'{name} = {init}{self.pick("", " in [0, 2]")}')
            event.locals.append(event.size)
        if self.chance(0.2):
            name, members = self.name(), tuple(self.name().upper() for _ in range(2))
            event.rows.append(f'{name}: enum[{", ".join(members)}] = {members[0]}')
            event.locals.append(_Value(event, name, 'enum', members=members, writable=True))
        return event

    def parameter(self, event, kind):
        name = self.name()
        if kind == 'member':
            template = self.sites['owner']
            event.entity = name, template
            event.params.append(
                (f'{name}: {template.name}', None, lambda place: self.pick(*template.members))
            )
            return
        if kind == 'plain':
            row = f'{name}: 1{self.pick("", " in [0, 2]", " in [0,]")}'
            value = _Value(event, name, 'number', writable=True, write=lambda: _decimal(self.part(0, 2)))

            def argument(place):
                if self.dues('draw', 0.3):
                    return f'{self.distribution()}.draw()'
                if self.ready and self.chance(0.4):
                    still = place._replace(allow=STILL - {KEY}, event=None, named=False)
                    return f'min({self.number(still, depth=1).text}, 2)'
                return _decimal(self.part(0, 2))

        elif kind == 'time':
            row = f'{name}: h{self.pick("", " in [0 h,]")}'
            value = _Value(
                event,
                name,
                'number',
                self.hours(1),
                high=0.25,
                writable=True,
                write=lambda: self.hours(self.part(0.02, 0.2)),
            )

            def argument(place):
                return (
                    f'{self.distribution(time=True)}.draw()'
                    if self.dues('draw', 0.3)
                    else self.hours(self.part(0.02, 0.2))
                )

        else:
            row = f'{name}: {kind}'
            value = _Value(event, name, kind, writable=True)

            def argument(place):
                return self.pick('true', 'false') if kind == 'bool' else self.pick('"north"', '"south"')

        event.params.append((row, value, argument))

    def tap(self, event, group, kind):
        """A flow of an event at the stocks of the entities of a group, with the rows of its settings."""
        stocks = [
            stock
            for stock in group.stocks
            if not isinstance(stock.owner, _Event) and not stock.owner.template
        ]
        if not stocks:
            stocks = [stock for stock in group.stocks if stock.owner is event.owner]
        if kind == 'batch':
            batch = _Stock(event, self.name(), group, 0, 0, 2)
            sink = self.pick(None, *stocks)
            flow = self.flow(event.owner, group, batch, sink, event=event)
            flow.settings = {'request': None}
            event.pipe, event.batch, event.supply = flow, batch, self.pick(*stocks)
            return
        what = self.weighted(drain=3, fill=2, link=len(stocks) > 1, route=0.5 * (len(stocks) > 1), legs=0.5)
        if len(stocks) > 1:
            what = self.asks({'route of an event': 'route', 'legs of an event': 'legs'}) or what
        if what == 'legs':
            self.legs(event.owner, group, stocks, event=event)
            event.pipe = group.flows[-1]
            return
        a, b = self.rng.sample(stocks, 2) if len(stocks) > 1 else (stocks[0], stocks[0])
        source, sink = (a if what != 'fill' else None), (b if what != 'drain' else None)
        event.pipe = self.flow(
            event.owner, group, source, sink, 'route' if what == 'route' else 'flow', event=event
        )

    def event_flow_rows(self, event):
        """The rows of the local stock and of the flows of an event."""
        flows = [flow for group in self.groups for flow in group.flows if flow.owner is event]
        place, rows, seen = _Place(event.owner, 0, frozenset(), event, named=False), [], set()
        if event.kind == 'batch':
            batch = event.batch
            size = self.amount(batch.group, 2)
            rows.append(
                f'{batch.name}: {batch.group.units[0][0][0]} = {self.amount(batch.group, 0)} in [{self.amount(batch.group, 0)}, {size}]'
            )
            if self.chance(0.5):
                rows.append(
                    f'    {self.pick("outflow.capacity", "outflow.request")} = {self.rate(batch.group, self.part(2, 5))}'
                )
            rows += self.directed(event.pipe, place, f'{self.rate(batch.group, self.part(2, 8))}')
            return rows
        for flow in flows:
            if not flow.parent:
                rows += self.directed(flow, place)
            elif flow.parent not in seen:
                seen.add(flow.parent)
                rows.append(f'flow {flow.parent}:')
                for leg in flows:
                    if leg.parent == flow.parent:
                        rows += _indented(self.directed(leg, place))
        return rows

    def directed(self, flow, place, asked=None):
        """The rows of a flow, a route or a leg, with the settings that it has. The setting of a flow of an
        event is drawn here, where its locals can be read."""
        ends = [
            outside if stock is None else self.stock_path(stock, place)
            for stock, outside in ((flow.source, 'SOURCE'), (flow.sink, 'SINK'))
        ]
        rows = [f'flow {flow.name}: {ends[0]} {"<->" if flow.kind == "route" else "->"} {ends[1]}']
        for name in flow.settings:
            text = flow.settings[name]
            if text is None:
                slot = _Slot(flow, name, flow.group)
                text = asked or self.setting(
                    slot, self.place_of(slot, flow.owner.owner, flow.owner)._replace(named=False)
                )
                if None is flow.source is flow.sink and name == 'capacity':
                    text = self.rate(flow.group, 4)
                flow.settings[name] = text
            rows.append(f'    {name} = {text}')
        return rows

    def condition(self, place, watched=True):
        """(a condition, one that is false while the first is true, or None)."""
        holds = [
            flow
            for group in self.groups
            if group.still
            for flow in group.flows
            if not isinstance(flow.owner, _Event) and (not flow.owner.template or flow.owner is place.owner)
        ]
        numbers = [
            value for value in self.values if value.writable and value.kind == 'number' and value.high == 2
        ]
        flags = [value for value in self.values if value.writable and value.kind in ('bool', 'enum')]
        levels = self.levels(place)
        weights = dict(
            time=2,
            level=4 * bool(levels),
            stored=2 * bool(numbers),
            flag=1.5 * bool(flags),
            rate=2 * bool(holds),
            history=4 * self.has('since or elapsed'),
            key=2 * (self.readings is not None),
            count=2 * self.has('reduction of what changes'),
            curve=0.7 * (not self.plain),
            bend=0.05,
            fixed=0.15,
            result=2 * bool(self.results),
            both=1,
        )
        kind = self.weighted(
            **{name: weight * (40 if name in self.sought else 1) for name, weight in weights.items()}
        )
        if kind == 'time':
            return f't >= {self.hours(self.part(0.1, 0.9))}', None
        low, high = self.part(0.1, 0.6), self.part(0.7, 1.4)
        if kind == 'fixed':
            return '2 > 1', '1 > 2'
        if kind == 'bend':  # a curve of what moves
            read = self.level(place) if levels and self.chance(0.5) else self.clock()
            both = f'exp(-({read.text})) >= 0.8', f'exp(-({read.text})) <= 0.5'
        elif kind == 'level':
            stock = self.pick(*levels)
            top = stock.high if stock.high is not None else 1
            path = self.stock_path(stock, place)
            both = (
                f'{path} <= {self.amount(stock.group, low * top)}',
                f'{path} >= {self.amount(stock.group, min(high, 1) * top)}',
            )
        elif kind in ('stored', 'curve'):
            value = self.pick(*numbers) if numbers else None
            read = 'exp(-1)' if value is None else self.read(value, place).text
            if kind == 'curve':
                read = self.pick(f'sqrt({read})', f'exp(-({read}))', f'({read}) ** 1.5')
            both = f'{read} <= {_decimal(low)}', f'{read} >= {_decimal(high)}'
        elif kind == 'flag':
            value = self.pick(*flags)
            path = self.path(value.owner, value.name, place)
            if value.kind == 'enum':
                a, b = self.rng.sample(value.members, 2)
                return f'{path} == {a}', f'{path} == {b}'
            return (path, f'not {path}') if self.chance(0.5) else (f'not {path}', path)
        elif kind == 'rate':
            flow = self.pick(*holds)
            side = f'.{self.pick("forward", "backward")}' if flow.kind == 'route' and self.chance(0.6) else ''
            path = f'{self.path(flow.owner, flow.path, place)}{side}.actual_rate'
            both = f'{path} <= {self.rate(flow.group, low)}', f'{path} >= {self.rate(flow.group, high)}'
        elif kind == 'history':
            events = [
                event for event in self.events if not event.owner.template or event.owner is place.owner
            ]
            if events and self.chance(0.6):
                event = self.pick(*events)
                path = self.path(event.owner, event.name, place)
                return (
                    f'count({path}.occurrences) > 0 and since({path}) >= {self.hours(self.part(0.1, 0.5))}',
                    None,
                )
            if self.chance(0.9):
                value = self.pick(*[value for value in self.values if value.writable])
                return (
                    f'elapsed({self.path(value.owner, value.name, place)}) >= {self.hours(self.part(0.1, 0.5))}',
                    None,
                )
            return f'{self.history(place).text} >= {_decimal(self.part(0.1, 0.5))}', None
        elif kind == 'key':
            read = self.keyed(place._replace(allow=STILL | {LEVEL}), None if watched else 'time').text
            both = f'{read} <= {_decimal(low)}', f'{read} >= {_decimal(high)}'
        elif kind == 'count':
            events = [event for event in self.events if not event.owner.template]
            if not events:
                return f't >= {self.hours(low)}', None
            event = self.pick(*events)
            path = f'{self.path(event.owner, event.name, place)}.occurrences'
            return self.pick(
                f'count({path}) >= {self.pick(1, 2, 3)}',
                f'count({path}.done) >= 1',
                f'any({path}.active)',
                f'all({path}.done)',
            ), None
        elif kind == 'result':
            owner, name = self.pick(*self.results)
            path = self.path(owner, name, place)
            both = f'{path} <= {_decimal(low)}', f'{path} >= {_decimal(high)}'
        else:
            first, _ = self.condition(place, watched)
            second, _ = self.condition(place, watched)
            return f'({first}) {self.pick("and", "or")} ({second})', None
        return both if self.chance(0.6) else both[::-1]

    # ---- the stages ------------------------------------------------------------------------------

    def after_place(self, event):
        """Where a statement of a stage of an event stands: it reads anything that holds a value."""
        lost = set() if self.readings else {KEY}
        return _Place(event.owner, math.inf, ANY - {JUMP, CURVE, HISTORY} - lost, event, named=False)

    def statement(self, event, place, need=None):
        """The rows of one statement of a stage: of the construct `need`, or of any kind."""
        numbers = [value for value in self.values if value.write is not None]
        flags = [
            value
            for value in self.readable(place, 'bool')
            + self.readable(place, 'enum')
            + self.readable(place, 'text')
            if value.writable
        ]
        mine = [
            value
            for value in (*event.locals, *(value for _, value, _ in event.params if value))
            if value.write is not None
        ]
        shared = [
            stock for stock in self.levels(place) if stock.low == 0 and stock.high != 0 and not stock.solved
        ]
        earlier = [other for other in self.events[: event.number]]
        slots = [slot for slot in self.slots if self.visible(slot.holder.owner, place)]
        kinds = {
            'value': 3 * bool(numbers),
            'flag': 1.5 * bool(flags),
            'setting': 2.5 * bool(slots),
            'installed formula': 1.5 * bool(slots) * self.has('installed formula'),
            'own setting': event.kind == 'tap',
            'formula value': self.has('installed formula') and bool(self.formulas),
            'stock': bool(shared),
            'move': self.has('move') and len(shared) > 1,
            'write of an allocation': self.has('write of an allocation') and bool(self.shared_sides()),
            'distribution': 0.5 * bool(self.spreads),
            'start': 1.5 * bool(earlier),
            'branch': 1,
            'switch': 1.5 * self.has('switch'),
            'local': bool(mine),
            'key': 0.7 * (self.readings is not None),
            'write through a reference': self.has('write through a reference') and self.sites is not None,
            'start on a collection': self.has('start on a collection')
            and event.owner is not getattr(self.sites_event, 'owner', None),
            'draw': self.has('draw') and bool(numbers),
        }
        asked = self.asks(STATEMENTS)
        if need is None and asked is not None and kinds[asked] and self.chance(0.6):
            need = asked
        words = {name.replace(' ', '_'): weight for name, weight in kinds.items()}
        kind = need or self.weighted(**words).replace('_', ' ')
        made = getattr(self, f'_{kind.replace(" ", "_")}')
        return made(event, place)

    def _value(self, event, place):
        value = self.pick(*[value for value in self.values if value.write is not None])
        return self.changed(value, place)

    def _local(self, event, place):
        found = [
            value
            for value in (*event.locals, *(value for _, value, _ in event.params if value))
            if value.write is not None
        ]
        return self.changed(self.pick(*found), place)

    def changed(self, value, place):
        """The rows that change a number: `=`, or `+=` and `-=` within its range."""
        path, one = self.path(value.owner, value.name, place), value.ref
        kind = self.pick('number', 'expression', 'more', 'less')
        if value.high < 2:  # a duration
            return [f'{path} = {value.write()}']
        if kind == 'number':
            return [f'{path} = {value.write()}']
        half = f'0.5 * ({one})' if one else '0.5'
        if kind == 'expression':
            number = self.number(place, depth=1)
            text = f'min({number.text}, 2)'
            return [f'{path} = {text} * ({one})' if one else f'{path} = {text}']
        if kind == 'more':
            return [f'if {path} <= {half} * 2:', f'    {path} += {half}']
        return [f'if {path} >= {half} * 2:', f'    {path} -= {half}']

    def _flag(self, event, place):
        found = [
            value
            for kind in ('bool', 'enum', 'text')
            for value in self.readable(place, kind)
            if value.writable
        ]
        value = self.pick(*found)
        path = self.path(value.owner, value.name, place)
        if value.kind == 'bool':
            return [f'{path} = {self.pick("true", "false", f"not {path}", f"({self.test(place)})")}']
        if value.kind == 'enum':
            lots = [name for each, name in self.lots if each is value]
            if lots and self.chance(0.5):
                return [f'{path} = {self.path(value.owner, lots[0], place)}.draw()']
            if self.dues('draw', 0.4):
                return [f'{path} = {self.outcomes(value.members)}.draw()']
            return [f'{path} = {self.pick(*value.members)}']
        return [f'{path} = "{self.pick("north", "south")}"']

    def outcomes(self, members):
        return f'categorical({", ".join(f"{name}: {_decimal(self.part(0.1, 1))}" for name in members)})'

    def slot_path(self, slot, place):
        holder = slot.holder
        name = holder.path if isinstance(holder, _Flow) else holder.name
        return f'{self.path(holder.owner, name, place)}.{slot.name}'

    def _setting(self, event, place, formula=False):
        slots = self.slots
        if formula:
            slots = [slot for slot in slots if slot.group.mode != 'held' or slot.group.number > 0] or slots
        slot = self.pick(
            *([slot for slot in slots if slot.kind in {each[:2] for each in self.asked}] or slots)
        )
        inner = self.place_of(slot, owner=event.owner)
        path = self.slot_path(slot, place)
        if not formula:
            sign = '-' if slot.signed and self.chance(0.4) else ''
            return [
                f'{path} = {sign}{self.rate(slot.group, self.pick(0, self.part(0.25, 2), self.part(0.25, 2)))}'
            ]
        for _ in range(20):
            text = self.setting(slot, inner)
            if text.startswith('formula'):
                return [f'{path} = {text}']
        return [f'{path} = formula({self.rate(slot.group, 1)})']

    def _own_setting(self, event, place):
        """A write of a setting of the flow of the occurrence."""
        flow = event.pipe
        text = self.rate(flow.group, self.part(0.25, 2))
        return [
            f'{flow.path}.{self.pick(*flow.settings)} = {text if self.chance(0.6) else f"formula({text})"}'
        ]

    def _installed_formula(self, event, place):
        return self._setting(event, place, formula=True)

    def _formula_value(self, event, place):
        owner, name, flag = self.pick(*self.formulas)
        lost = {KEY} if self.readings is None else set()
        inner = _Place(event.owner, 0, STILL - lost, named=False, formulas=False)
        text = self.test(inner) if flag else f'min({self.number(inner, depth=1).text}, 2)'
        return [f'{self.path(owner, name, place)} = formula({text})']

    def _stock(self, event, place):
        shared = [
            stock for stock in self.levels(place) if stock.low == 0 and stock.high != 0 and not stock.solved
        ]
        stock, part = self.pick(*shared), self.pick(0.1, 0.25, 0.5)
        path, amount = self.stock_path(stock, place), self.amount(stock.group, part)
        kind = self.pick('more', 'more', 'less', 'set')
        if stock.readonly:
            return self._value(event, place)
        if kind == 'set':
            return [f'{path} = {self.amount(stock.group, (stock.high or 1) * self.part(0, 1))}']
        if kind == 'less':
            return [f'if {path} >= {amount}:', f'    {path} -= {amount}']
        if stock.high is None:
            return [f'{path} += {amount}']
        return [
            f'if {path} <= {self.amount(stock.group, stock.high - part - 0.01)}:',
            f'    {path} += {amount}',
        ]

    def _move(self, event, place):
        """A move between two stocks of one group that have room for it."""
        by_group = {}
        for stock in self.levels(place):
            if stock.high != 0 and stock.low == 0:
                by_group.setdefault(stock.group.number, []).append(stock)
        found = [stocks for stocks in by_group.values() if len(stocks) > 1]
        if found:
            a, b = self.rng.sample(self.pick(*found), 2)
        else:
            single = [stock for stocks in by_group.values() for stock in stocks]
            a = self.pick(*single) if single else self.spare(self.last, 1)
            b = self.spare(a.group, 0)
        part = self.pick(0.1, 0.2, 0.25)
        amount, source, sink = (
            self.amount(a.group, part),
            self.stock_path(a, place),
            self.stock_path(b, place),
        )
        if source == sink:
            return self._stock(event, place)
        room = f' and {sink} <= {self.amount(b.group, b.high - part - 0.01)}' if b.high is not None else ''
        return [f'if {source} >= {amount}{room}:', f'    move {amount} from {source} to {sink}']

    def spare(self, group, level):
        """A new stock that only a move changes."""
        found = _Stock(self.entities[0], self.name(), group, level, 0, None)
        row = f'{found.name}: {group.units[0][0][0]} = {self.amount(group, level)} in [0,]'
        found.owner.values.append(row)
        return found

    def shared_sides(self):
        """The sides of the stocks of the entities at which two flows or more of the members meet."""
        found = []
        for group in self.groups:
            for stock in group.stocks:
                if isinstance(stock.owner, _Event) or stock.owner.template:
                    continue
                for side, met in stock.ends.items():
                    if len(self.claims(stock, side)) > 1 or any(
                        flow.owner.template for flow in met if not isinstance(flow.owner, _Event)
                    ):
                        found.append((stock, side))
        return found

    def claims(self, stock, side):
        return [flow for flow in stock.ends[side] if not isinstance(flow.owner, _Event)]

    def order(self, stock, side, place, moving=False):
        """`priority(...)` of some of the flows at one side of a stock."""
        items = []
        claims = self.claims(stock, side)
        for flow in self.rng.sample(claims, self.rng.randint(1, len(claims))) if not moving else claims:
            tail = (
                ''
                if flow.kind != 'route'
                else '.forward'
                if (stock is flow.source) == (side == 'outflow')
                else '.backward'
            )
            if flow.owner.template and flow.owner is not stock.owner:
                key = self.sites['gap'] if moving else self.sites['rank']
                items.append(f'{flow.owner.name}.instances.by({key}).{flow.name}{tail}')
            else:
                items.append(self.path(flow.owner, flow.path, place) + tail)
        return f'priority({", ".join(items)})'

    def _write_of_an_allocation(self, event, place):
        stock, side = self.pick(*self.shared_sides())
        new = 'proportional()' if self.chance(0.3) else self.order(stock, side, place)
        return [f'{self.stock_path(stock, place)}.{side}.allocation = {new}']

    def _distribution(self, event, place):
        owner, name = self.pick(*self.spreads)
        return [f'{self.path(owner, name, place)} = {self.distribution()}']

    def _draw(self, event, place):
        value = self.pick(*[value for value in self.values if value.write is not None])
        path = self.path(value.owner, value.name, place)
        source = self.distribution()
        if self.spreads and self.chance(0.5):
            owner, name = self.pick(*self.spreads)
            source = self.path(owner, name, place)
        drawn = f'min({source}.draw(), 2)'
        return [f'{path} = {drawn} * ({value.ref})' if value.ref else f'{path} = {drawn}']

    def arguments(self, event, place):
        return ', '.join(argument(place) for _, _, argument in event.params)

    def _start(self, event, place):
        other = self.pick(*self.events[: event.number])
        other.started = True
        return [f'{self.path(other.owner, other.name, place)}.start({self.arguments(other, place)})']

    def _start_on_a_collection(self, event, place):
        other, sites = self.sites_event, self.sites
        other.started = True
        name = f'{sites["owner"].name}.instances'
        of = self.pick(name, f'{name}.by({sites["rank"]})', f'{name}.where({sites["flag"]})', *sites['named'])
        return [f'{of}.{other.name}.start({self.arguments(other, place)})']

    def _branch(self, event, place):
        rows = [f'if {self.condition(place, watched=False)[0]}:', *_indented(self._value(event, place))]
        if self.chance(0.5):
            rows += ['else:', *_indented(self._value(event, place))]
        return rows

    def _switch(self, event, place):
        enums = self.readable(place, 'enum')
        drawn = not enums or self.dues('draw', 0.5)
        members = tuple(self.name().upper() for _ in range(self.pick(2, 3)))
        if not drawn:
            value = self.pick(*enums)
            members = value.members
            rows = [f'switch {self.path(value.owner, value.name, place)}:']
        else:
            rows = [f'switch {self.outcomes(members)}.draw():']
        listed = self.some(members, low=max(1, len(members) - 1))
        for member in listed:
            guard = f' when {self.condition(place, watched=False)[0]}' if self.chance(0.25) else ''
            rows.append(f'    {member}{guard}:')
            if self.chance(0.85):
                rows += _indented(_indented(self._value(event, place)))
        if self.chance(0.4):
            rows += ['    else:', *_indented(_indented(self._value(event, place)))]
        return rows

    def _key(self, event, place):
        """A write of a key of a reading that a keyed read can use."""
        table = self.readings
        member = self.pick(*table['owner'].members[1:])
        return [f'{member}.{table["mark"]} = {_decimal(self.part(0, 1.25))}']

    def _write_through_a_reference(self, event, place):
        """A write through a lookup of an occurrence, a saved reference to one, or a parameter that names a
        member."""
        found = [
            other
            for other in self.events[: event.number]
            if other.size is not None and not other.owner.template
        ]
        ways = [*(['lookup', 'saved'] if found else []), *(['parameter'] * 2 if event.entity else [])]
        saved = dict.fromkeys(SAVED, 'saved') if found else {}
        way = self.asks({**saved, 'write through a link': 'link'}) or self.pick('link', *ways)
        if way == 'link':
            sites = self.sites
            path = f'{self.pick(*sites["owner"].members)}.{sites["link"]}'
            return [f'{path}.{sites["number"].name} = {_decimal(self.part(0, 2))}']
        if way == 'parameter':
            name, _ = event.entity
            sites = self.sites
            pull = [flow for flow in sites['group'].flows if flow.owner is sites['owner']]
            flow = self.pick(*pull)
            return self.pick(
                [f'{name}.{sites["number"].name} = {_decimal(self.part(0, 2))}'],
                [f'{name}.{sites["live"].name} = not {name}.{sites["live"].name}'],
                [
                    f'{name}.{flow.path}.{self.pick(*flow.settings)} = {self.rate(flow.group, self.part(0.25, 2))}'
                ],
            )
        other = self.pick(*found)
        path = f'{self.path(other.owner, other.name, place)}.occurrences'
        if way == 'lookup':
            return [
                f'if count({path}) > 0:',
                f'    if {path}.at(t).active:',
                f'        {path}.at(t).{other.size.name} {self.pick("= 1", "= 0.5", "= 1.5")}',
            ]
        # The occurrence that saves the reference starts here, where the other event has an occurrence.
        holder, saved = self.name(), self.name()
        seen = f'this.{self.seen[1]}' if self.seen else None
        rows = [
            f'{holder} = event():',
            f'    {saved} = {self.pick(*other.owner.members)}.{other.name}.occurrences.at(t)',
            f'    after {self.hours(self.part(0.02, 0.1))}:',
            f'        if {saved}.active:',
            f'            {saved}.{other.size.name} = {_decimal(self.part(0, 2))}',
        ]
        if seen is None:
            name = self.name()
            self.entities[0].values.append(f'{name} = 0')
            self.seen = self.entities[0], name
        rows.append(f'        {self.seen[0].name}.{self.seen[1]} = {saved}.{other.size.name}')
        self.pick(*self.entities).parts += rows
        owner = next(owner for owner in self.entities if rows[0] in owner.parts)
        return [f'if count({path}) > 0:', f'    {owner.name}.{holder}.start()']

    def delay(self, event, place, soon=True):
        """The delay of a step: fixed, a parameter, drawn, or calculated from numbers and rates."""
        times = [value for _, value, _ in event.params if value is not None and value.ref and value.high < 2]
        holds = [
            flow
            for flow in self.flows_read(place)
            if flow.group.mode == 'held' and flow.kind == 'flow' and not isinstance(flow.owner, _Event)
        ]
        kind = self.weighted(
            fixed=5,
            now=1.5 * soon,
            given=4 * bool(times),
            drawn=2 * self.has('draw'),
            number=1,
            rate=0.7 * bool(holds),
        )
        if kind == 'now':
            return '0 h'
        if kind == 'given':
            return self.pick(*times).name
        if kind == 'drawn':
            return f'{self.distribution(time=True)}.draw()'
        if kind == 'number':
            number = self.number(place, depth=1)
            return f'(0.02 + 0.1 * min({number.text}, 2)) * ({self.hours(1)})'
        if kind == 'rate':
            flow = self.pick(*holds)
            path = self.path(flow.owner, flow.path, place)
            return f'(0.02 + 0.1 * min({path}.actual_rate / ({self.rate(flow.group, 1)}), 2)) * ({self.hours(1)})'
        return self.hours(self.part(0.02, 0.25))

    def stage(self, event, place, needs, soon=True):
        """The rows of a stage of one to three statements."""
        guard = f' when {self.condition(place, watched=False)[0]}' if not needs and self.chance(0.2) else ''
        rows = [f'after {self.delay(event, place, soon)}{guard}:']
        for need in needs or [None] * self.pick(1, 1, 2, 3):
            rows += _indented(self.statement(event, place, need))
        return rows

    def body(self, event):
        """The rows of an event: its locals, its flows, its triggers and its steps."""
        place, needs = self.after_place(event), self.needs.get(event.number, [])
        gated = 'gate' in needs
        needs = [need for need in needs if need != 'gate']
        rows = [*event.rows, *self.event_flow_rows(event)]
        watched, steps = event.watched, []
        if event.kind == 'batch':
            batch, supply = event.batch, event.supply
            amount, source = self.amount(batch.group, self.part(0.1, 0.5)), self.stock_path(supply, place)
            steps += [
                f'after {self.delay(event, place)}:',
                f'    if {source} >= {amount}:' if supply.low == 0 else '    if true:',
                f'        move {amount} from {source} to {batch.name}',
                f'until {batch.name} <= {self.amount(batch.group, 0)}',
            ]
            if supply.high == 0:  # a junction gives nothing at once
                steps[1:3] = [f'    {batch.name} += {amount}']
        elif event.kind == 'tap':
            steps.append(f'after {self.hours(self.part(0.05, 0.3))}')
        if gated:
            if self.chance(0.3) and not watched:
                steps += self.stage(event, place, [])
            steps.append(f'until {self.condition(place._replace(allow=place.allow - {RATE}))[0]}')
        if not needs and not steps and (self.chance(0.08) or 'event with no step' in self.want):
            pass  # an event with no step finishes when it starts
        elif needs or not steps or self.chance(0.5):
            steps += self.stage(event, place, needs, soon=not watched)
        if self.chance(0.3):
            steps += (
                self.stage(event, place, []) if self.chance(0.7) else [f'after {self.delay(event, place)}']
            )
        event.rows = [
            f'{event.name} = event({", ".join(row for row, _, _ in event.params)}):',
            *_indented(rows + event.triggers + steps),
        ]
        event.owner.parts += event.rows

    def trigger(self, event, watched):
        """The rows of a trigger of an event: by the clock, or by a condition."""
        place = _Place(
            event.owner, math.inf, ANY - {JUMP, CURVE} - (set() if self.readings else {KEY}), named=False
        )
        when, other = self.condition(place) if watched else (f't >= {self.hours(self.part(0, 0.7))}', None)
        rows = [f'when {when}:']
        captured = None
        if self.chance(0.15):
            captured = self.name()
            rows.append(f'    {captured} = t + {self.hours(self.part(0.15, 0.4))}')
        elif self.chance(0.1):
            taken = (
                self.distribution() + '.draw()'
                if self.has('draw')
                else self.read(self.pick(*self.readable(place._replace(allow=frozenset()))), place).text
            )
            rows.append(f'    {self.name()} = {taken}')
        for _ in range(self.pick(1, 1, 1, 1, 2)):
            rows.append(f'    this.{event.name}.start({self.arguments(event, place)})')
        resets = any(name.startswith('reset that') for name in self.want)
        if watched and self.chance(0.7 if resets else 0.07):
            other = self.condition(place)[0]
        reset = self.weighted(after=3, never=1, none=1.5, other=4 * bool(other), captured=5 * bool(captured))
        rows += {
            'after': [f'    reset after {self.hours(self.part(0.12, 0.5))}'],
            'never': ['    reset when false'],
            'none': [],
            'other': [f'    reset when {other}'],
            'captured': [f'    reset when t >= {captured}'],
        }[reset]
        return rows

    # ---- the rest of a program -------------------------------------------------------------------

    def assertion(self, owner):
        """An assertion that holds by the rules of the language: the owner of `this` is a member, or none."""
        place = _Place(owner, math.inf, STILL - (set() if self.readings else {KEY}), named=False)
        stocks = [stock for stock in self.levels(place) if stock.low == 0]
        numbers = [value for value in self.values if value.kind == 'number' and value.high == 2]
        holds = [
            flow
            for group in self.groups
            if group.still
            for flow in group.flows
            if not isinstance(flow.owner, _Event)
        ]
        kind = self.weighted(
            stock=3 * bool(stocks),
            stored=2 * bool(numbers),
            time=0.5,
            rate=1.5 * bool(holds),
            history=1.5 * self.has('since or elapsed'),
            key=self.readings is not None,
            count=1.5 * self.has('reduction of what changes'),
            curve=0.5 * bool(numbers) * (not self.plain),
            bend=8 if 'bend' in self.sought else 0.05,
            result=1.5 * bool(self.results),
            fixed=0.4,
        )
        if kind == 'stock':
            stock = self.pick(*stocks)
            path = self.stock_path(stock, place)
            if stock.high is None:
                return f'{path} >= {self.amount(stock.group, 0)}'
            return f'{path} in [{self.amount(stock.group, 0)}, {self.amount(stock.group, stock.high)}]'
        if kind in ('stored', 'curve'):
            read = self.read(self.pick(*numbers), place).text
            return f'{read} <= 100' if kind == 'stored' else f'exp(-abs({read})) <= 1'
        if kind == 'bend':
            return f'exp(-({self.clock().text})) <= 1'
        if kind == 'rate':
            flow = self.pick(*holds)
            path, one = self.path(flow.owner, flow.path, place), self.rate(flow.group, 1000)
            return f'{path}.actual_rate <= {one}'
        if kind == 'history':
            return f'{self.history(place).text} >= 0'
        if kind == 'key':
            return f'{self.keyed(place).text} <= 2'
        if kind == 'count':
            return f'{self.counted(place, moving=True).text} <= 1000'
        if kind == 'result':
            owner, name = self.pick(*self.results)
            return f'{self.path(owner, name, place)} <= 100'
        return f't <= {self.hours(2)}' if kind == 'time' else f'{self.pick(2, 3)} > 1'

    def form(self, form):
        """How to draw a setting of a form that `want` names."""

        def made(slot, place, own, rate):
            if form == 'a number':
                return rate
            return (
                f'formula(({self.clock().text}) * ({rate}))' if form.endswith('moves') else f'formula({rate})'
            )

        return made

    def endpoint(self, stock, side, name=None, special=None):
        """The settings of a side of a stock. A request there stands only where no route meets the stock."""
        routed = any(flow.kind == 'route' for flow in stock.ends[side])
        name = f'{side}.{name or ("capacity" if routed or self.chance(0.65) else "request")}'
        if routed and name.endswith('request'):
            return
        if not stock.ends[side] or name in stock.rows:
            return
        slot = _Slot(stock, name, stock.group)
        self.slots.append(slot)
        stock.rows[name] = self.setting(slot, self.place_of(slot), special)

    def special(self, name, made, fits):
        """Give one setting that fits the drawing of a main construct."""
        if not self.has(name):
            return
        found = [
            slot
            for slot in self.slots
            if isinstance(slot.holder, _Flow) and slot.holder.settings[slot.name] is None and fits(slot)
        ]
        if found:
            slot = self.pick(*found)
            slot.holder.settings[slot.name] = self.setting(slot, self.place_of(slot), made)

    def rows_of_stock(self, stock):
        unit = stock.group.units[0][0][0]
        ends = ['' if end is None else self.amount(stock.group, end) for end in (stock.low, stock.high)]
        limits = f' in [{ends[0]}, {ends[1]}]'.replace(', ]', ',]') if any(ends) else ''
        mark = 'readonly ' if stock.readonly else ''
        scale = f' scale {self.amount(stock.group, 1)}' if self.chance(0.12) else ''
        rows = [f'{mark}{stock.name}: {unit} = {self.amount(stock.group, stock.level)}{limits}{scale}']
        return rows + [f'    {name} = {text}' for name, text in stock.rows.items()]

    def plan(self):
        """Which event has each statement that the program needs: {the number of the event: names}."""
        self.needs = {}
        last = self.events[-1].number if self.events else None
        for need in (
            'installed formula',
            'write of an allocation',
            'move',
            'switch',
            'draw',
            'gate',
            'start on a collection',
            'write through a reference',
        ):
            if not self.has(need):
                continue
            found = [event.number for event in self.events if event.kind in ('plain', 'named', 'tap')]
            if need == 'start on a collection':
                found = [number for number in found if number > self.sites_event.number]
            if need == 'write through a reference':
                found = [event.number for event in self.events if event.kind == 'named']
            self.needs.setdefault(self.pick(*found) if found else last, []).append(need)

    def text(self):
        """The whole program."""
        self.entities = [
            _Owner(name, (name,)) for name in (self.name() for _ in range(self.pick(1, 2, 2, 3)))
        ]
        self.unknown_names, self.results, self.formulas, self.spreads = [], [], [], []
        self.crossed = 'rates' if self.has('rate that reads a rate') or self.chance(0.5) else 'levels'
        self.last = None
        self.seen, self.stored, self.lots = None, None, []
        self.sites_event, self.ready = None, False
        chain = self.has('chain of 8 stocks or more')
        by_sites = (
            'flow through a link',
            'start on a collection',
            'solver over a collection',
            'priority by a moving key',
            'write through a reference',
        )
        sites = self.has(*by_sites) or self.chance(0.15)
        long_sites = chain and (sites or self.chance(0.4))
        self.routes, self.junctions = self.has('route'), self.has('junction')
        still = lambda: self.weighted(held=9 if self.plain else 3, clock=1)  # noqa: E731
        side = self.has('rate that reads a rate', 'solver of rates') or self.chance(0.2)
        pipe = self.chance(0.25)
        if pipe:
            self.flow(self.pick(*self.entities), self.group(still() if self.plain else 'free'), None, None)
        solved = None
        if side:
            solved = self.group('held' if self.has('solver of rates') and self.chance(0.85) else still())
            self.network(solved, self.entities, self.pick(1, 2, 3), False)
        if sites or long_sites:
            free = self.has('priority by a moving key') or (
                not self.plain and not self.has('solver over a collection') and self.chance(0.6)
            )
            self.make_sites(
                'free'
                if free
                else 'held'
                if self.has('solver over a collection') and self.chance(0.9)
                else still(),
                long_sites,
            )
        main = self.last = self.group(still() if self.plain else 'free')
        count = (
            self.rng.randint(8, 28)
            if chain and not long_sites
            else self.rng.choices((1, 2, 3, 4), (2, 4, 3, 1))[0]
        )
        if self.routes or self.has('write of an allocation'):
            count = max(count, 2)
        self.network(main, self.entities, count, chain and not long_sites)
        if self.has('legs'):
            group = self.pick(
                *[group for group in self.groups if any(not stock.owner.template for stock in group.stocks)]
            )
            self.legs(
                self.pick(*self.entities),
                group,
                [stock for stock in group.stocks if not stock.owner.template],
            )
        if self.has('rest on a switch'):
            stock = self.pick(*[stock for stock in main.stocks if stock.high != 0])
            stock.low = 0
            fills = self.chance(0.6)
            self.rest = self.flow(
                self.pick(*self.entities), main, *((None, stock) if fills else (stock, None))
            )
            against = self.flow(self.pick(*self.entities), main, *((stock, None) if fills else (None, stock)))
            against.settings['request'] = self.rate(main, self.part(0.1, 0.25))
        if self.has('priority', 'write of an allocation') and not self.shared_sides():
            stock = self.pick(*[stock for stock in main.stocks if stock.high != 0])
            for _ in range(2):
                self.flow(self.pick(*self.entities), main, stock, None)
        for group in self.groups:
            for stock in group.stocks:
                stock.readonly = stock.high != 0 and self.chance(0.1)
        if self.has('lookup by the time', 'lookup by a level') or self.chance(0.12):
            self.make_readings()
        for owner in self.entities:
            self.make_values(owner)
        self.make_spare()
        self.make_events()
        self.make_solvers(solved)
        self.settings()
        self.finish()
        return self.rendered()

    def make_spare(self):
        """The formulas and the distributions that a stage can replace, and the values of the root."""
        inner = _Place(None, 0, STILL - ({KEY} if self.readings is None else set()), named=False)
        for _ in range(2 if self.has('installed formula') else self.chance(0.2)):
            owner, name, flag = self.pick(*self.entities), self.name(), self.chance(0.3)
            place = inner._replace(owner=owner)
            text = self.test(place) if flag else f'min({self.number(place, depth=1).text}, 2)'
            owner.values.append(f'{name}: formula({"bool" if flag else "1"}) = formula({text})')
            self.formulas.append((owner, name, flag))
            self.values.append(
                _Value(
                    owner,
                    name,
                    'bool' if flag else 'number',
                    words=frozenset({KEY}) & inner.allow,
                    formula=True,
                )
            )
        if self.chance(0.005) or 'op sum' in self.want:  # a chain of terms that is one operation
            self.root.append(f'{self.name()} = formula({" + ".join(["t / (1 h)"] * 160)})')
        if self.has('draw') or self.chance(0.1):
            name = self.name()
            self.root.append(f'{name} = {self.distribution()}')
            self.spreads.append((None, name))
            enums = [value for value in self.values if value.kind == 'enum' and value.writable]
            if enums:
                value, name = self.pick(*enums), self.name()
                value.owner.values.append(f'{name} = {self.outcomes(value.members)}')
                self.lots.append((value, name))
            owner, name = self.pick(*self.entities), self.name()
            owner.values.append(f'{name} = {self.distribution()}')
            self.spreads.append((owner, name))
            if self.chance(0.5):
                moments, given = self.name(), self.name()
                owner.values.append(f'input {given} = {self.distribution()}')
                owner.values.append(
                    f'{moments} = {self.pick("this." + name, "this." + given)}.{self.pick("mean", "std")}'
                )
        if self.chance(0.4):
            name, kind = self.name(), self.pick('', 'input ')
            self.root.append(f'{kind}{name} = {_decimal(self.part(0.25, 1.5))} in [0, 2]')
            self.values.append(
                _Value(
                    None,
                    name,
                    'number',
                    writable=not kind,
                    write=None if kind else lambda: _decimal(self.part(0, 2)),
                )
            )

    def make_events(self):
        """The events that the program needs and some more, by their names, parameters, locals and flows."""
        groups = [group for group in self.groups if any(not stock.owner.template for stock in group.stocks)]
        if self.has('start on a collection'):
            self.sites_event = self.make_event(self.sites['owner'], 'plain')
        kinds = ['tap'] * self.has('flow of an event') + ['batch'] * self.has('stock of an event')
        kinds += ['sized', 'named'] if self.has('write through a reference') else []
        needed = self.has(
            'gate',
            'switch',
            'draw',
            'move',
            'installed formula',
            'write of an allocation',
            'start on a collection',
        )
        kinds += ['plain'] * self.pick(1 if needed or not kinds else 0, 1, 2)
        if len(kinds) == 1 and kinds[0] == 'plain' and not needed and self.chance(0.1):
            kinds = []
        for kind in kinds:
            owner = self.pick(*self.entities)
            if kind == 'plain' and self.sites is not None and self.chance(0.15) and self.sites_event is None:
                owner = self.sites['owner']
            event = self.make_event(owner, kind)
            if kind in ('tap', 'batch'):
                self.tap(event, self.pick(*groups), kind)

    def make_solvers(self, solved):
        if self.has('solver over a collection'):
            self.make_solver(self.sites['group'], self.pick(*self.entities), collection=True)
        if self.has('solver of rates') and solved is not None:
            self.make_solver(solved, self.pick(*self.entities), collection=False)
        if self.has('new unknown') and not self.results:
            solve, relations, objectives, inputs, owner = (
                [],
                [],
                [],
                [],
                self.pick(*self.entities, *([self.sites['owner']] if self.sites else [])),
            )
            self.unknown(solve, relations, objectives, inputs, owner)
            self.solver_rows(owner, inputs, solve, relations, objectives)
        moving = [group for group in self.groups if group.solver and group.mode != 'held']
        if moving:  # a result that moves cannot be watched
            self.results = []

    def settings(self):
        """The settings of the flows of the members and of the sides of the stocks."""
        free = lambda slot: slot.group.mode == 'free'  # noqa: E731
        plain = lambda slot: not slot.signed  # noqa: E731
        if self.has('rest on a switch'):
            slot = next(slot for slot in self.slots if slot.holder is self.rest and slot.name == 'request')
            slot.holder.settings['request'] = self.setting(slot, self.place_of(slot), self.resting)
        for holder, name, form in self.asked:
            found = [
                slot
                for slot in self.slots
                if slot.kind == (holder, name) and slot.holder.settings[name] is None
            ]
            if found:
                slot = self.pick(*found)
                slot.holder.settings[name] = self.setting(slot, self.place_of(slot), self.form(form))
        self.special(
            'rate by its own level',
            self.feedback,
            lambda slot: free(slot) and plain(slot) and (slot.holder.source or slot.holder.sink),
        )
        self.special(
            'rate that reads a rate',
            self.metered,
            lambda slot: (
                plain(slot)
                and self.flows_read(self.place_of(slot))
                and (
                    'rate that reads a result' not in self.want
                    or any(RATE in value.words for value in self.readable(self.place_of(slot)))
                )
            ),
        )
        self.special('curved rate', self.curved, lambda slot: free(slot) and plain(slot))
        self.special(
            'lookup by a level',
            self.by_key('level'),
            lambda slot: free(slot) and plain(slot) and self.levels(self.place_of(slot)),
        )
        self.special('lookup by the time', self.by_key('time'), plain)
        self.special('narrow peak', self.peak, plain)
        for slot in self.slots:
            holder = slot.holder
            if holder.settings[slot.name] is None:
                holder.settings[slot.name] = self.setting(slot, self.place_of(slot))
            if holder.source is holder.sink is None and slot.name == 'capacity':
                holder.settings['capacity'] = self.rate(slot.group, 4)  # a flow of no stock has its unit here
        sides = [
            (stock, side)
            for group in self.groups
            for stock in group.stocks
            for side in ('outflow', 'inflow')
            if not isinstance(stock.owner, _Event) and self.claims(stock, side)
        ]
        for holder, name, form in self.asked:
            for stock, side in sides:
                if holder == side:
                    self.endpoint(stock, side, name, self.form(form))
        if self.has('endpoint setting'):
            for stock, side in self.some(sides, high=3):
                self.endpoint(stock, side)
        shared = self.shared_sides()
        if self.has('priority'):
            for stock, side in self.some(shared, high=2):
                stock.rows[f'{side}.allocation'] = self.order(stock, side, _Place(stock.owner, 0, STILL))
        if self.has('priority by a moving key'):
            hub = self.sites['hub']
            hub.rows['outflow.allocation'] = self.order(
                hub, 'outflow', _Place(hub.owner, 0, STILL), moving=True
            )
            hub.rows.setdefault('outflow.capacity', self.rate(hub.group, self.part(0.5, 1.5)))

    def finish(self):
        """The bodies of the events, how each starts, and the assertions, displays and formulas."""
        self.ready = True
        self.plan()
        for event in reversed(self.events):
            event.watched = self.chance(0.9 if self.sought else 0.45)
            triggered = event.watched or self.chance(0.4) or (event is self.events[-1] and self.chance(0.7))
            if event.owner.template and event is self.sites_event:
                triggered = event.watched = False
            if triggered:
                event.triggers = self.trigger(event, event.watched)
                if self.chance(0.12):
                    event.triggers += self.trigger(event, False)
            self.body(event)
            event.started |= triggered
        self.ready = False
        place = _Place(None, math.inf, ANY - (set() if self.readings else {KEY}), named=False)
        for event in self.events:
            if not event.started or self.chance(0.25):
                self.setup.append(
                    f'{self.pick(*event.owner.members)}.{event.name}.start({self.arguments(event, place)})'
                )
        self.ready = True
        if self.has('reduction of what changes'):
            self.root.append(f'{self.name()} = formula({self.counted(place, moving=True).text})')
        if self.has('since or elapsed'):
            self.root.append(f'{self.name()} = formula({self.history(place).text})')
        for _ in range(self.pick(0, 1, 1, 2)):
            owner = self.pick(None, *self.entities)
            text = f'{self.name()} = formula({self.number(place._replace(owner=owner)).text})'
            (self.root if owner is None else owner.values).append(text)
        for _ in range(self.pick(1, 2, 3) if self.has('assertion') else 0):
            owner = self.pick(None, *self.entities, *([self.sites['owner']] if self.sites else []))
            (self.asserts if owner is None else owner.parts).append(f'assert {self.assertion(owner)}')
        for owner in self.entities:
            if self.chance(0.12):
                rest = place._replace(owner=owner)
                ratings = self.some(('ok', 'degraded', 'failed', 'inactive'), low=2)
                owner.parts += [f'status {rating} when {self.condition(rest)[0]}' for rating in ratings[:-1]]
                owner.parts.append(f'status {ratings[-1]}')

    def rendered(self):
        """The text of the program from its parts."""
        rows = ['scenario "random"', f'    horizon {_decimal(self.horizon)} h']
        blocks = []
        for owner in (*self.templates, *self.entities):
            block = [f'{owner.name}:', *_indented(owner.values)]
            for group in self.groups:
                for stock in group.stocks:
                    if stock.owner is owner:
                        block += _indented(self.rows_of_stock(stock))
            block += _indented(self.flow_rows(owner)) + _indented(owner.parts)
            blocks.append(block)
            if owner.template:
                blocks += [
                    [f'{member}: {owner.name}', *_indented(owner.own.get(member, []))]
                    for member in owner.members
                ]
        self.rng.shuffle(blocks)
        rows += self.root + [row for block in blocks for row in block] + self.asserts + self.setup
        if self.inputs and self.chance(0.4):
            chosen = [
                f'{self.pick(*owner.members)}.{name} = {value()}  @fixture'
                for owner, name, value in self.some(self.inputs)
            ]
            rows += [
                'options "Inputs":',
                '    "Other inputs":',
                *_indented(_indented(chosen)),
                'runs:',
                '    other = "Other inputs"',
                'record fixture: assumption "A random value."',
            ]
        return '\n'.join(rows) + '\n'

    def flow_rows(self, owner):
        """The rows of the flows of an entity or a template."""
        place, rows, seen = _Place(owner, 0, frozenset()), [], set()
        flows = [flow for group in self.groups for flow in group.flows if flow.owner is owner]
        for flow in flows:
            if not flow.parent:
                rows += self.directed(flow, place)
            elif flow.parent not in seen:
                seen.add(flow.parent)
                rows.append(f'flow {flow.parent}:')
                for leg in flows:
                    if leg.parent == flow.parent:
                        rows += _indented(self.directed(leg, place))
        return rows
