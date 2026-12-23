"""Small random programs with stocks and flows, each from its seed: for the comparison of the methods
(`test_methods_agree.py`) and for the resumption of a run (`test_restore_is_live.py`).

`random_program(seed)` writes a program as text and compiles it (`Drawn`). A program has one to three
stocks, with an upper bound or without, some empty or full at the start, and one to four flows: a pipe
(`SOURCE -> SINK`), a flow that fills or drains a stock, a link of two stocks, a route, and a flow with
two legs. Flows that meet one stock share it, sometimes by a priority and sometimes below a setting of the
endpoint. Some programs have a declared solver, and some are two or three copies of one part that share a
stock beside their own.

A setting (a request or a capacity) is a number, or a formula that reads the clock, a stored value,
the rate of another flow or a level that moves, and that can switch by the clock or by a level. A setting
can go below zero for a short while (`Draw.setting`): just before a switch by the clock, by less than
1e-7 h, or in a parabola that is below zero for 2 to 20 thousandths of an hour. The time of a switch or of
a dip is a number in the formula, a stored value, or a formula of a stored value.

The stages of the events write settings, formulas, stored values, a count and levels, and move water. One
event fires again and again by the clock, one by a condition (`Draw.condition`), one has a flow of its own, and
one ends the run: the settling of its stage meets a setting below zero. A condition reads a level, a stored
value, a rate, a count or the time since a start or a change. It starts an event, makes its trigger ready again,
holds an occurrence back (`until`) or guards a stage (`after D when C`).

Three profiles divide the programs, because the reference interpreter does not cover all of them
(`tests/reference/from_program.py`): in `steady` the settings are constant between two moments, in `moving`
the requests of flows that nothing else limits move, and `mixed` has everything. A program with a solver has a
dip in each of its two profiles.
"""

from __future__ import annotations

import random
from fractions import Fraction
from typing import NamedTuple

from napkin.engine.timeline.record import key_of
from napkin.model.compile import compile_text

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}
# Hours before a switch by the clock at which a setting goes below zero: under and over the tolerance to
# which a method places a switch (1e-8 h), and more than the band of a setting at zero. That band follows the
# largest number that a formula of the setting holds (docs/language/numerics.md), at most 3 * 1.25 L/h here.
GAPS = ('0.000000005', '0.000000005', '0.00000001', '0.00000005', '0.0000001')


class Drawn(NamedTuple):
    """A random program, and what a comparison reads of it."""

    text: str
    program: object
    configuration: object
    keys: tuple  # the levels, the stored value `seen`, the actual rates and the served fractions
    settings: tuple  # the requests and the capacities that are at least zero
    times: tuple  # each quarter of an hour, and a time off that grid after each
    looks: tuple  # the times of the switches and the dips
    gap: float | None  # the hours for which a setting is below zero before a switch, or None
    breaks: tuple  # the locations at which a run can stop: the stages and their last statements
    edits: tuple  # (path, value): the values that a person can give at a stop
    features: frozenset


class Draw:
    """One program while it is drawn. A path of a part starts with `this.`, or with `pool.` for the stock
    that the copies share."""

    def __init__(self, seed):
        self.rng = random.Random(seed)
        self.kind = self.weighted(steady=4, moving=3, mixed=3)
        self.features = {self.kind}
        self.horizon = 1.5
        self.part, self.members = 'plant', ['plant']  # the part, and its members: the copies, or itself
        self.stocks = {}  # {path: (its level at the start, its upper bound or None)}
        self.flows = {}  # {the path of a directed flow or a leg: (its source, its sink)}
        self.routes = {}  # the same of the routes
        self.pipes = []  # the pipes that read no rate and no level
        self.held = {}  # {the name of a stored value or its formula: (its row, its unit; None: a formula)}
        self.settable = []  # the settings that a stage can write
        self.looks, self.breaks = [], []
        self.solved = self.ticks = False
        self.meters = True  # whether a formula can read a rate: a stage writes none that does
        self.dips = 0  # the weight of a dip
        self.holds = False  # whether no setting switches or moves: a condition can then watch a rate
        self.gap = None  # the hours of a dip before a switch
        self.dipped = None  # the flow whose own setting has the dip

    def chance(self, p):
        return self.rng.random() < p

    def pick(self, *choices):
        return self.rng.choice(choices)

    def weighted(self, **weights):
        return self.rng.choices(list(weights), list(weights.values()))[0]

    # ---- numbers and settings --------------------------------------------------------------------

    def odd(self, low, high):
        return f'{self.rng.uniform(low, high):.6f}'

    def rate(self):
        return self.pick('0.5', '1', '1.5', '2', '3')

    def time(self):
        found = self.odd(0.1, self.horizon - 0.1)
        self.looks.append(found)
        return found

    def number(self, number, unit):
        """A number as a formula reads it: written there, in a stored value, or in a formula of one."""
        name, how = f'c{len(self.held)}', self.weighted(written=2, stored=2, formula=1)
        if how == 'written':
            return f'{number} {unit}'
        self.held[name] = f'{unit} = {number} {unit}', unit
        if how == 'stored':
            return f'this.{name}'
        self.held[f'd{name}'] = f'formula({unit}) = formula(this.{name} * 1)', None
        return f'this.d{name}'

    def smooth(self, own):
        """A rate without a switch, for a setting of a flow between the stocks `own`. A flow of a stock
        reads no rate that a level moves, and a program with a solver reads no level and has no kink: these
        are slow on each method."""
        moving = self.kind != 'steady'
        kind = self.weighted(
            constant=4,
            stored=3,
            clock=(0.5 if self.solved else 3) * moving,
            falling=2 * (moving and not self.solved),
            level=3 * (moving and not self.solved),
            meter=2 if self.meters and self.flows and (not own or self.pipes) else 0,
        )
        self.features.add(kind)
        a, b = self.rate(), self.rate()
        if kind == 'constant':
            return f'{a} L/h'
        if kind == 'stored':
            return f'{self.number(a, "L/h")} * {self.pick("0.5", "1", "1.25")}'
        if kind == 'clock':
            return f'({a} + {self.pick("0.25", "0.5", "1")} * (t / (1 h))) * (1 L/h)'
        if kind == 'falling':
            return f'max(0 L/h, ({a} - {self.pick("0.5", "1")} * (t / (1 h))) * (1 L/h))'
        if kind == 'meter':
            read = self.pick(*(self.pipes if own else self.flows))
            return f'this.{read}.actual_rate * {self.pick("0.25", "0.5", "1")} + {a} L/h'
        others = [stock for stock in self.stocks if stock not in own]
        stock = self.pick(*(others if others and self.chance(0.7) else self.stocks))
        asked = f'{stock} / ({self.pick("2", "4", "5")} h)'
        return asked if self.chance(0.6) else f'min({asked}, {b} L/h)'

    def setting(self, own):
        """The formula of a setting of a flow between the stocks `own`: smooth, with a switch by the
        clock (`at`) or by a level (`over`), or with a dip: below zero just before a switch (`before`),
        below zero in a parabola (`dip`), or a parabola that only comes near zero (`touch`). A program
        has one dip at most. A solver has few switches: one method holds only a problem that holds."""
        dips, few, switch = self.dips, self.solved, 0 if self.holds else 0.4 if self.solved else 1.5
        kind = self.weighted(
            plain=5,
            at=switch,
            over=switch,
            before=(3 if few else 1 if own else 2) * dips,
            dip=(0.3 if few else 1.5) * dips,
            touch=0 if few else dips / 5,
        )
        if kind == 'plain':
            return self.smooth(own)
        self.features.add(kind)
        other = self.smooth(own)
        if kind == 'at':
            return f'{self.smooth(own)} if t < {self.number(self.time(), "h")} else {other}'
        if kind == 'over':
            stock, side = self.pick(*self.stocks), self.pick('<', '<=', '>', '>=')
            return f'{self.smooth(own)} if {stock} {side} {self.odd(0.5, 7)} L else {other}'
        self.dips = 0
        at = self.number(self.time(), 'h')
        if kind == 'before':
            self.gap = self.pick(*GAPS)
            return f'(({at} - t) / (1 h) - {self.gap}) * (1 L/h) if t < {at} else {other}'
        off = f'((t - {at}) / (1 h))'
        depth = self.pick('0.000001', '0.000001', '0.00001', '0.0001')
        return f'({off} * {off} {"+" if kind == "touch" else "-"} {depth}) * ({self.pick("1", "2")} L/h)'

    def written(self, own):
        """A setting as its row holds it: a number, or a formula."""
        found = self.setting(own)
        return found if found.count(' ') == 1 and found.endswith(' L/h') else f'formula({found})'

    # ---- the parts -------------------------------------------------------------------------------

    def settings(self, name, own, indent):
        """The rows of the settings of a directed flow or a leg. The reference interpreter follows a
        request that moves only where no capacity limits the flow, and never that of a leg."""
        moving = self.kind == 'moving'
        dips = self.dips
        asked = f'{self.rate()} L/h' if moving and '.' in name else self.written(own)
        ample = self.solved and self.dips != dips  # a request that crosses a limit of a solver is slow
        limit = '5 L/h' if ample else self.written(own) if not moving and self.chance(0.4) else None
        if self.dips != dips:
            self.dipped = name
        if not own and asked.startswith('formula') and (limit is None or limit.startswith('formula')):
            limit = '9 L/h'  # a flow between no stocks has its unit from a number
        rows = [f'{indent}request = {asked}']
        self.settable.append(f'{name}.request')
        if limit is not None:
            rows.append(f'{indent}capacity = {limit}')
            self.settable.append(f'{name}.capacity')
        return rows

    def flow(self, name):
        """The rows of a flow."""
        two = len(self.stocks) > 1
        kind = self.weighted(pipe=2, fill=2, drain=3, link=2 * two, route=two, legs=two)
        self.features.add(kind)
        a, b = self.rng.sample(list(self.stocks), 2) if two else (*self.stocks, *self.stocks)
        if kind == 'legs':
            rows = [f'    flow {name}:']
            for leg, (source, sink) in (('one', (a, 'SINK')), ('two', ('SOURCE', b))):
                rows.append(f'        flow {leg}: {source} -> {sink}')
                rows += self.settings(f'{name}.{leg}', (a, b), '            ')
                self.flows[f'{name}.{leg}'] = source, sink
            return rows
        if kind == 'route':
            asked = [f'{self.pick("", "-")}{self.rate()} L/h']
            if self.kind == 'mixed':
                turn = self.pick('1', '1.5')
                asked += [
                    f'formula(({self.rate()} - {turn} * (t / (1 h))) * (1 L/h))',
                    f'formula(({a} - {b}) / (4 h))',
                ]
            rows = [f'    flow {name}: {a} <-> {b}', f'        request = {self.pick(*asked)}']
            if self.chance(0.4):
                rows.append(f'        capacity = {self.rate()} L/h')
                self.settable.append(f'{name}.capacity')
            self.settable.append(f'{name}.request')
            self.routes[name] = a, b
            return rows
        source = a if kind in ('drain', 'link') else 'SOURCE'
        sink = b if kind in ('fill', 'link') else 'SINK'
        own = tuple(end for end in (source, sink) if end in self.stocks)
        rows = [f'    flow {name}: {source} -> {sink}', *self.settings(name, own, '        ')]
        if kind == 'pipe' and not any(word in row for row in rows for word in ('actual_rate', *self.stocks)):
            self.pipes.append(name)
        self.flows[name] = source, sink
        return rows

    def stock(self, path):
        """The rows of a stock, once its flows are drawn."""
        level, top = self.stocks[path]
        rows = [f'    {path.partition(".")[2]}: L = {level} L in [0 L,{"" if top is None else f" {top} L"}]']
        ends = dict(self.flows)
        for name, (a, b) in self.routes.items():
            ends |= {f'{name}.forward': (a, b), f'{name}.backward': (b, a)}
        for side, end in (('outflow', 0), ('inflow', 1)):
            met = [name for name, both in ends.items() if both[end] == path]
            if len(met) > 1:
                self.features.add('shared')
            if met and self.kind != 'moving' and self.chance(0.1 if self.solved else 0.3):
                self.features.add('endpoint')
                name, mine = (
                    f'{side}.{self.pick("capacity", "capacity", "request")}',
                    path.startswith('this.'),
                )
                rows.append(f'        {name} = {self.written((path,)) if mine else f"{self.rate()} L/h"}')
                if mine:
                    self.settable.append(f'{path.removeprefix("this.")}.{name}')
            if len(met) > 1 and path.startswith('this.') and self.chance(0.3):
                order = ', '.join(f'this.{name}' for name in self.rng.sample(met, len(met)))
                rows.append(f'        {side}.allocation = priority({order})')
        return rows

    def solver(self):
        """A declared solver of the rates of one or two flows: of the one with the dip, where one has it. A
        limit of the solver that such a request crosses is slow, so that solver has none."""
        whole = [name for name in self.flows if '.' not in name and name not in self.pipes] or self.pipes[-1:]
        if self.dipped in self.flows and '.' not in self.dipped:
            whole = [self.dipped]
        if not whole:
            return []
        self.features.add('solver')
        rates = [
            f'this.{name}.actual_rate' for name in self.rng.sample(whole, min(len(whole), self.pick(1, 1, 2)))
        ]
        rows = ['    plan = solver:', '        solve_for:', *(f'            {rate}' for rate in rates)]
        if self.dipped in whole:
            return rows
        if self.chance(0.7):
            rows += [
                '        constraints:',
                f'            {" + ".join(rates)} <= {self.number(self.rate(), "L/h")}',
            ]
        if self.chance(0.5):
            asked = rates[0].replace('actual_rate', 'request')
            rows += ['        objective:', f'            minimize(max(0 L/h, {asked} - {rates[0]}))']
        return rows

    # ---- the events ------------------------------------------------------------------------------

    def statement(self):
        """The rows of a statement of a stage."""
        stored = [name for name, (_, unit) in self.held.items() if unit is not None]
        mine = [stock for stock in self.stocks if stock.startswith('this.')]
        kind = self.weighted(
            setting=4,
            formula=1.5,
            stored=3 * bool(stored),
            level=1,
            move=len(mine) > 1,
            see=2 * bool(self.flows),
            count=2,
        )
        self.features.add(f'writes {kind}')
        if kind == 'setting':
            return [f'this.{self.pick(*self.settable)} = {self.rate()} L/h']
        if kind == 'formula':
            return [f'this.{self.pick(*self.settable)} = formula({self.setting(tuple(self.stocks))})']
        if kind == 'stored':
            name = self.pick(*stored)
            unit = self.held[name][1]
            return [f'this.{name} = {self.time() if unit == "h" else self.rate()} {unit}']
        if kind == 'count':
            return [self.pick('this.n += 1', 'this.n += 1', 'this.n = 0')]
        if kind == 'level':
            stock = self.pick(*mine)
            return [f'if {stock} < 4 L:', f'    {stock} += {self.pick("0.5", "1.5")} L']
        if kind == 'move':
            a, b = self.rng.sample(mine, 2)
            return [f'if {a} > 1 L and {b} < 4 L:', f'    move 0.5 L from {a} to {b}']
        return [f'this.seen = this.{self.pick(*self.flows)}.actual_rate']

    def condition(self, once=False):
        """A condition, and one that is false while the first is true and that another state can make true
        (None: there is none). A stage reads a guard one time (`once`). Any other condition is watched. The
        engine watches no rate that moves (docs/language/events.md), so a watched rate holds."""
        rates = [name for name, (_, unit) in self.held.items() if unit == 'L/h']
        kind = self.weighted(
            level=3,
            stored=3 * bool(rates),
            rate=2 * bool(self.flows and (once or self.holds)),
            count=2,
            starts=self.ticks,
            since=self.ticks,
            elapsed=bool(rates),
        )
        self.features.add(f'{"if" if once else "when"} {kind}')
        if kind == 'starts':
            return f'count(this.tick.occurrences) >= {self.pick(1, 2)}', None
        if kind == 'since':
            started = 'count(this.tick.occurrences) > 0'
            return f'{started} and since(this.tick) >= {self.odd(0.1, 0.4)} h', None
        if kind == 'elapsed':
            return f'elapsed(this.{self.pick(*rates)}) >= {self.odd(0.3, 0.7)} h', None
        if kind == 'count':
            return f'this.n >= {self.pick(1, 2)}', 'this.n <= 0'
        if kind == 'level':
            read, low, high = self.pick(*self.stocks), self.odd(0.5, 3) + ' L', self.odd(3.5, 5) + ' L'
        else:
            read = self.pick(*(f'this.{name}' for name in rates)) if kind == 'stored' else None
            read = read or f'this.{self.pick(*self.flows)}.actual_rate'
            low, high = self.pick('0.5', '0.75', '1') + ' L/h', self.pick('1.5', '1.75', '2') + ' L/h'
        both = f'{read} <= {low}', f'{read} >= {high}'
        return both if self.chance(0.6) else both[::-1]

    def stage(self, event, number, last=()):
        """The rows of a stage of one to three statements, with the row `last` after them."""
        made = [self.statement() for _ in range(self.rng.randint(1, 3))] + [[row] for row in last]
        origin = f'{event}.step[{number}]'
        self.breaks += [origin, f'{origin}.do[{len(made) - 1}]']
        guard = f' when {self.condition(once=True)[0]}' if not last and self.chance(0.25) else ''
        delay = '0' if last else self.pick('0', '0.25', '0.5')
        return [f'        after {delay} h{guard}:', *(f'            {row}' for rows in made for row in rows)]

    def steps(self, event):
        """The timing steps of an event: one or two stages, sometimes a gate before the last."""
        rows, number = [], 0
        for k in range(self.rng.randint(1, 2)):
            if self.chance(0.2):
                rows.append(f'        until {self.condition()[0]}')
                number += 1
            rows += self.stage(event, number + k)
        return rows

    def event(self, name, when, reset=None):
        """The first rows of an event that starts each time that `when` becomes true."""
        self.features.add(name)
        return [
            f'    {name} = event():',
            *([f'        flow pipe: {self.pick(*self.stocks)} -> SINK'] if name == 'pour' else []),
            *([f'            request = {self.rate()} L/h'] if name == 'pour' else []),
            f'        when {when}:',
            f'            this.{name}.start()',
            *([f'            reset {reset}'] if reset else []),
        ]

    def events(self):
        rows, self.ticks = [], self.chance(0.7)
        if self.ticks:
            first, every = self.pick('0', '0.25', '0.5'), self.pick('0.5', '0.75', '1')
            rows += self.event('tick', f't >= {first} h', f'after {every} h')
            rows += self.steps('tick')
        if self.chance(0.45):
            when, other = self.condition()
            again = self.weighted(other=4 * bool(other), after=2, never=0.5, ceased=2)
            resets = {'other': f'when {other}', 'after': 'after 0.75 h', 'never': 'when false'}
            rows += self.event('watch', when, resets.get(again))
            rows += self.steps('watch')
        if self.chance(0.15):
            rows += self.event('pour', f't >= {self.pick("0.5", "0.75")} h', 'after 0.75 h')
            rows.append('        after 0.5 h')
        names = [name for name in self.settable if name.partition('.')[0] not in self.routes]
        if names and self.chance(0.3):
            at = self.pick('0', '0.5', '1', self.odd(0.2, 1.4))
            rows += self.event('fail', f't >= {at} h', 'when false')
            rows += self.stage('fail', 0, [f'this.{self.pick(*names)} = -1 L/h'])
        return rows

    # ---- the program -----------------------------------------------------------------------------

    def text(self):
        copies = self.pick(2, 2, 3) if self.chance(0.15) else 0
        own = [f'this.s{k}' for k in range(self.rng.choices((1, 2, 3), (3, 4, 2))[0])]
        for path in (*own, *(['pool.water'] if copies else [])):
            top = self.pick(None, None, 8, 12)
            self.stocks[path] = self.pick(0, 1, 2, 5) if top is None else self.pick(0, 1, 4, top), top
        self.solved = self.kind != 'moving' and not copies and self.chance(0.45)
        if (self.solved or self.kind != 'steady') and self.chance(0.6 if self.solved else 0.7):
            self.dips = 2.5
        self.holds = self.kind == 'steady' and not self.dips and self.chance(0.5)
        self.meters = not self.holds
        count = self.rng.choices((1, 2, 3, 4), (2, 4, 3, 1))[0]
        if self.solved and (self.dips or self.kind == 'mixed'):
            self.horizon, count = 0.75, self.pick(1, 1, 2)  # a solver whose problem moves is slow
        flows = [row for k in range(count) for row in self.flow(f'f{k}')]
        self.meters = False
        if self.solved:
            self.dips = 0  # a limit that falls through a rate of the solver is slow
        stocks = {path: self.stock(path) for path in self.stocks}
        parts = [*flows, *(self.solver() if self.solved else ()), *self.events()]
        held = [f'    {name}: {row}' for name, (row, _) in self.held.items()]
        body = [
            '    n = 0',
            '    seen: L/h = 0 L/h',
            *held,
            *(row for path in own for row in stocks[path]),
            *parts,
        ]
        rows = ['scenario "random"', f'    horizon {self.horizon} h']
        if not copies:
            return '\n'.join([*rows, 'plant:', *body]) + '\n'
        self.features.add('copies')
        self.part, self.members = 'Plant', [f'p{k}' for k in range(copies)]
        rows += ['pool:', *stocks['pool.water'], f'{self.part}:', *body]
        for k, member in enumerate(self.members):
            rows += [f'{member}: {self.part}', *([f'    s0 = {self.pick(0, 1, 3)} L'] if k else [])]
        return '\n'.join(rows) + '\n'


def random_program(seed):
    """The program of a seed (`Drawn`)."""
    draw = Draw(seed)
    text = draw.text()
    model = compile_text(text, UNITS)

    def keys(paths):
        found = [path.replace('this.', f'{member}.') for path in paths for member in draw.members]
        return tuple(key_of(model.program, path) for path in dict.fromkeys(found))

    wholes = dict.fromkeys(name.partition('.')[0] for name in draw.flows if '.' in name)
    read = [
        *draw.stocks,
        'this.n',
        'this.seen',
        *(f'this.{name}.actual_rate' for name in (*draw.flows, *draw.routes)),
    ]
    signed = {f'{name}.request' for name in draw.routes}
    settings = [f'this.{name}' for name in draw.settable if name not in signed]
    moments = [Fraction(k, 4) for k in range(int(4 * draw.horizon) + 1)]
    edits = [(f'this.{name}', 1.25) for name, (_, unit) in draw.held.items() if unit is not None]
    edits += [('this.n', 2), *((stock, 2.5) for stock in draw.stocks)]
    return Drawn(
        text,
        model.program,
        model.configuration,
        keys([*read, *(f'this.{name}.served_fraction' for name in wholes)]),
        keys(settings),
        tuple(sorted({*moments, *(moment + Fraction(1, 11) for moment in moments[:-1])})),
        tuple(sorted(map(float, draw.looks))),
        None if draw.gap is None else float(draw.gap),
        tuple(f'{draw.part}.{at}' for at in dict.fromkeys(draw.breaks)),
        tuple((path.replace('this.', f'{draw.members[-1]}.'), value) for path, value in edits),
        frozenset(draw.features),
    )
