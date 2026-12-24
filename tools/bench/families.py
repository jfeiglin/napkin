"""The synthetic families of the benchmark: one family for each kind of work of the engine.

A family is a function `text(n, draw)` that gives the main file of a program of size `n` (1 or more), in
the language of docs/language/README.md. Its docstring says which work it stresses. The kinds come from
the language and from what can cost time, and not from the catalogue: the names are generic (`Cell`,
`tank`, `chain`), no family is a model of the catalogue, and none reads a library.

The numbers of a program come from a seed: `draw` is a generator of random numbers that the seed and the
name of the family start (`Family.package`). So one seed gives one program, and another seed gives another
program of the same kind.

`FAMILIES` gives each family its two sizes for the speed gate (`gate.py`), or three for the declared
solvers, and what the gate must know of it (`Family`). `write(family, n, folder)` writes
`<folder>/<family>_<n>/model.scn`, with its units and its tables beside it. The harness writes the
programs into a temporary folder: no file of a family is kept in the checkout.

Each value of the family `reading` has a `record`, because a report gives the evidence of each value that
it reads. The other families have only the record of the prelude of a file, which no value cites.
"""

from __future__ import annotations

import json
import random
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

RECORD = 'record shape: assumption "A synthetic model of the benchmark, with no source."\n'
# The one unit of the families that the prelude lacks: each stock of a family holds litres.
UNITS = {'L': {'dimensions': {'volume': 1}, 'scale': 1, 'description': 'One litre.'}}
SEED = 20261224  # the seed of the programs, and of the draws of a run of them


def _file(title, horizon, *blocks):
    """The text of a main file: the scenario line, the blocks of the program, the record."""
    head = (
        f'scenario "{title}"\n    summary "A synthetic model of the benchmark."\n'
        f'    horizon {horizon}\n    scope "Nothing: the model is synthetic."\n'
    )
    return '\n'.join((head, *(block.strip('\n') + '\n' for block in blocks), RECORD))


def _table(header, rows):
    """The text of a table: its header and its rows, each a sequence of cells."""
    return '\n'.join([header, *(','.join(map(str, row)) for row in rows)]) + '\n'


def _in(draw, low, high):
    """A number of three decimals between two others."""
    return round(draw.uniform(low, high), 3)


# ---- sets whose rates move ---------------------------------------------------------------------------


def smooth(n, draw):
    """Two stocks whose rates read the product of their levels, over `n` h, with no event. The levels
    swing round a point and never settle.

    It stresses the steps of a smooth nonlinear set, and nothing else."""
    birth, meet, grow, die = _in(draw, 0.08, 0.12), _in(draw, 0.015, 0.025), 0.01, _in(draw, 0.25, 0.35)
    return _file(
        'A smooth nonlinear set',
        f'{n} h',
        f"""
pair:
    first: L = 40 L in [0 L,] scale 100 L
    second: L = 9 L in [0 L,] scale 100 L
    flow birth: SOURCE -> this.first
        request = formula({birth} * this.first / (1 h))
    flow meet: this.first -> SINK
        request = formula({meet} * this.first * (this.second / (1 L)) / (1 h))
    flow grow: SOURCE -> this.second
        request = formula({grow} * this.first * (this.second / (1 L)) / (1 h))
    flow die: this.second -> SINK
        request = formula({die} * this.second / (1 h))
""",
    )


def stiff(n, draw):
    """A chain of `n` compartments. The flow out of each one saturates with its content, so no flow is
    linear, and the flows out of the odd compartments are about 1000 times as fast as the others.

    It stresses stiffness: the fast compartments settle in minutes and the slow ones in days, so an
    explicit method needs steps of the fast time over the whole run."""
    speeds = [_in(draw, 0.01, 0.03) * (1000 if k % 2 == 0 else 1) for k in range(n)]
    stores = [f'    c{k}: L = {1 if k == 0 else 0.01} L in [0 L,] scale 1 L' for k in range(n)]
    flows = [
        f'    flow f{k}: this.c{k} -> {f"this.c{k + 1}" if k + 1 < n else "SINK"}\n'
        f'        request = formula({speed:g} * (1 L/h) * this.c{k} / (0.5 L + this.c{k}))'
        for k, speed in enumerate(speeds)
    ]
    return _file('A stiff chain', '240 h', '\n'.join(('chain:', *stores, *flows)))


def compartments(n, draw):
    """A chain of `n` compartments, each of which drains in proportion to its content.

    It stresses a linear set, whose rates move with the levels and whose levels have a closed form."""
    stores = [f'    c{k}: L = {1 if k == 0 else 0} L in [0 L,] scale 1 L' for k in range(n)]
    flows = [
        f'    flow f{k}: this.c{k} -> {f"this.c{k + 1}" if k + 1 < n else "SINK"}\n'
        f'        request = formula(this.c{k} / ({_in(draw, 5, 20)} h))'
        for k in range(n)
    ]
    return _file('A linear chain of compartments', '240 h', '\n'.join(('chain:', *stores, *flows)))


def formulas(n, draw):
    """A chain of `n` formulas: each reads the formula before it, once, and the level of a stock. Three
    flows read the last formula, the middle one and the first.

    It stresses the evaluation of formulas: each evaluation of the rates needs the whole chain."""
    chain = '\n'.join(
        f'    f{k} = formula(({f"this.f{k - 1}" if k > 1 else 0} + {_in(draw, 0.5, 1.5)} * this.full)'
        f' / (1 + this.full))'
        for k in range(1, n + 1)
    )
    return _file(
        'Many formulas',
        '240 h',
        f"""
tank:
    level: L = 1 L in [0 L,] scale 1 L
    seen: L = 0 L in [0 L,] scale 10 L
    noted: L = 0 L in [0 L,] scale 10 L
    full = formula(this.level / (1 L))
{chain}
    flow drain: this.level -> SINK
        request = formula({_in(draw, 0.01, 0.03)} * this.f{n} * (1 L/h))
    flow see: SOURCE -> this.seen
        request = formula({_in(draw, 0.01, 0.03)} * this.f{max(1, n // 2)} * (1 L/h))
    flow note: SOURCE -> this.noted
        request = formula({_in(draw, 0.01, 0.03)} * this.f1 * (1 L/h))
""",
    )


def dense(n, draw):
    """`n` stocks in one set, where the rate of each stock reads the level of every other stock through a
    member of its own for each ordered pair.

    It stresses a dense set: `n` x `n` terms at each evaluation, and a Jacobian with no zero entry."""
    nodes = [(f'n{k}', _in(draw, 1, 5)) for k in range(n)]
    pairs = [(f'nodes.n{i}', f'nodes.n{j}', _in(draw, 0, 0.05)) for i in range(n) for j in range(n) if i != j]
    text = _file(
        'A dense set',
        '100 h',
        """
Node:
    input start: L = 1 L
    x: L = this.start in [0 L,] scale 10 L
    pull = formula(sum(Pair.instances.where(goal == this).pull))
    flow gain: SOURCE -> this.x
        request = formula(max(0 L/h, this.pull))
    flow drop: this.x -> SINK
        request = formula(max(0 L/h, -this.pull) + this.x / (50 h))
Pair:
    goal: Node
    root: Node
    input weight = 0
    pull = formula(this.weight * (this.root.x - this.goal.x) / (1 h) / (1 + this.root.x / (5 L)))
nodes: Node from "nodes.csv"
pairs: Pair from "pairs.csv"
""",
    )
    # A set of one stock has no pair, and a table has at least one row: the stock then reads itself.
    pairs = pairs or [('nodes.n0', 'nodes.n0', 0)]
    return text, {'nodes.csv': _table('id,start: L', nodes), 'pairs.csv': _table('goal,root,weight', pairs)}


def coupled(n, draw):
    """`n` stocks in one set, where each rate reads the sum of all levels, and `n` watched levels: when a
    stock passes its own level, its event halves the gain of that stock.

    It stresses the search of contacts in a set that moves as one: each contact changes the rates of all
    `n` stocks, and the number of contacts grows with `n` too."""
    rows = [(_in(draw, 0.1, 2), _in(draw, 0.05, 0.1), _in(draw, 4, 40)) for _ in range(n)]
    text = _file(
        'A coupled set with watched levels',
        '200 h',
        """
Region:
    input start: L = 1 L
    input pace: ratio/h = 0.1 ratio/h
    input mark: L = 10 L
    x: L = this.start in [0 L,] scale 100 L
    gain = 1
    flow grow: SOURCE -> this.x
        request = formula(this.gain * this.pace * this.x * max(0, 1 - whole.mean / (60 L)))
    flow fade: this.x -> SINK
        request = formula(this.x / (400 h))
    cross = event():
        when this.x >= this.mark:
            this.cross.start()
            reset when false
        after 0 h:
            this.gain = 0.5 * this.gain
whole:
    mean = formula(sum(Region.instances.x) / count(Region.instances))
regions: Region from "regions.csv"
""",
    )
    return text, {'regions.csv': _table('start: L,pace: ratio/h,mark: L', rows)}


# ---- many parts that do not read one another ----------------------------------------------------------


def independent(n, draw):
    """`n` small sets that share nothing: each has two stocks and three flows, of which one switches at
    times of its own, and a stock that can be full.

    It stresses independent parts: the work that a moment of one set makes for the others is waste."""
    rows = [(_in(draw, 0.5, 2), _in(draw, 5, 20), _in(draw, 10, 40)) for _ in range(n)]
    text = _file(
        'Many small sets',
        '200 h',
        """
Cell:
    input feed: L/h = 1 L/h
    input pace: h = 10 h
    input period: h = 20 h
    open: bool = true
    upper: L = 5 L in [0 L, 12 L] scale 12 L
    lower: L = 0 L in [0 L,] scale 8 L
    flow fill: SOURCE -> this.upper
        request = formula(this.feed if this.open else 0 L/h)
    flow pass_on: this.upper -> this.lower
        request = formula(this.upper / this.pace)
    flow leave: this.lower -> SINK
        request = formula(0.3 * this.feed)
    turn = event():
        when t >= this.period:
            this.turn.start()
            reset after this.period
        after 0 h:
            this.open = not this.open
cells: Cell from "cells.csv"
""",
    )
    return text, {'cells.csv': _table('feed: L/h,pace: h,period: h', rows)}


def conditions(n, draw):
    """`n` parts that share nothing, each with a watched level. The rates of one half of the parts are
    linear in the levels, and those of the other half are not. A part that passes its level says so.

    It stresses watched conditions on independent parts, linear and nonlinear."""
    rows = [(_in(draw, 0.5, 2), _in(draw, 1, 4), _in(draw, 5, 15)) for _ in range(n)]
    shared = """
    input feed: L/h = 1 L/h
    input mark: L = 2 L
    input pace: h = 10 h
    upper: L = 10 L in [0 L,] scale 10 L
    lower: L = 0 L in [0 L,] scale 10 L
    alarms = 0
    flow fill: SOURCE -> this.upper
        request = this.feed
    flow leave: this.lower -> SINK
        request = formula(this.lower / (0.5 * this.pace))
    note = event():
        when this.lower >= this.mark:
            this.note.start()
        after 0 h:
            this.alarms += 1
    flow go: this.upper -> this.lower
"""
    blocks, files = [], {}
    for first, name, rate in (
        (0, 'Linear', 'this.upper / this.pace'),
        (1, 'Curved', 'this.upper * (this.upper / (10 L)) / this.pace'),
    ):
        if rows[first::2]:
            table = f'{name.lower()}.csv'
            blocks.append(f'{name}:{shared}        request = formula({rate})')
            blocks.append(f'{name.lower()}_parts: {name} from "{table}"')
            files[table] = _table('feed: L/h,mark: L,pace: h', rows[first::2])
    return _file('Many watched conditions', '300 h', *blocks), files


def members(n, draw):
    """`n` members of one template, the rows of a table, with formulas and no flow. Each member raises
    its flag once, at a time of its own; an event that needs every flag counts them, and one value adds a
    formula of each member.

    It stresses the members of a template and the reads of all of them: each moment changes one member,
    and an engine that reads the whole collection again makes a run grow with the square of `n`."""
    rows = [(_in(draw, 1, 99), _in(draw, 0.5, 2)) for _ in range(n)]
    text = _file(
        'Many members of a template',
        '100 h',
        f"""
Cell:
    input due: h = 1 h
    input size: L = 1 L
    flag: bool = false
    held = formula(this.size if this.flag else 0 L)
    raise_flag = event():
        when t >= this.due:
            this.raise_flag.start()
            reset when false
        after 0 h:
            this.flag = true
watch:
    alarm: bool = false
    held = formula(sum(Cell.instances.held))
    sound = event():
        when count(Cell.instances.flag) >= {n}:
            this.sound.start()
        after 0 h:
            this.alarm = true
cells: Cell from "cells.csv"
""",
    )
    return text, {'cells.csv': _table('due: h,size: L', rows)}


# ---- events -------------------------------------------------------------------------------------------


def events(n, draw):
    """Twelve members with a clock each, over `n` h: each ring draws a delay and an outcome, and then
    starts an event of another member, moves an amount to a third one, or changes its own level.

    It stresses events: occurrences, draws, branches, starts and moves, with no flow. The number of
    moments grows with `n`."""
    count = 12
    rows = [
        (f'a{k}', _in(draw, 0.3, 0.9), f'actors.a{(7 * k + 3) % count}', f'actors.a{(k + 1) % count}')
        for k in range(count)
    ]
    text = _file(
        'Many events',
        f'{n} h',
        """
Actor:
    input force = 0.5
    other: Actor
    next: Actor
    level: L = 100 L in [0 L, 100 L]
    purse: L = 10 L in [0 L,]
    mode: enum[PUSH, GIVE, REST] = REST
    full = formula(this.level > 0 L)
    turn = event():
        plan: enum[PUSH, GIVE, REST] = REST
        when t >= 1 h:
            this.turn.start()
            reset after 1 h
        after uniform(0 h, 0.9 h).draw():
            plan = categorical(PUSH: 0.4, GIVE: 0.3, REST: 0.3).draw()
            this.mode = plan
            switch plan:
                PUSH when this.full:
                    this.other.take.start(uniform(0 L, 10 L).draw() * this.force)
                GIVE when this.purse >= 1 L:
                    move 1 L from this.purse to this.next.purse
                REST:
                    this.level = min(100 L, this.level + 3 L)
                else:
                    this.purse += 0.1 L
    take = event(amount: L):
        after 0.05 h:
            this.level = max(0 L, this.level - amount)
crowd:
    full = formula(count(Actor.instances.full))
    wealth = formula(sum(Actor.instances.purse))
actors: Actor from "actors.csv"
""",
    )
    return text, {'actors.csv': _table('id,force,other,next', rows)}


def occurrences(n, draw):
    """An event that starts `n` times, whose occurrences stay in the collections that other parts read:
    the least of a field, the count of the active ones, a sum of a formula, and the occurrence that a
    key selects.

    It stresses collections over many occurrences, active and finished."""
    price = f'uniform({_in(draw, 1, 5)} L, {_in(draw, 80, 100)} L)'
    return _file(
        'Collections over many occurrences',
        f'{0.5 * n + 0.25} h',
        f"""
market:
    input price: distribution(L) = {price}
    trades = 0
    turnover: L = 0 L
    best = formula(min(this.offer.occurrences.ask) if count(this.offer.occurrences) > 0 else 0 L)
    open_offers = formula(count(this.offer.occurrences.active))
    asked = formula(sum(this.offer.occurrences.live_ask))
    offer = event():
        ask: L = this.price.draw()
        sold: bool = false
        live_ask = formula(0 L if sold else ask)
        when t >= 0.5 h:
            this.offer.start()
            reset after 0.5 h
        until sold
    buyer = event():
        limit: L = this.price.draw()
        when t >= 0.7 h:
            this.buyer.start()
            reset after 0.9 h
        after 0 h when count(this.offer.occurrences) > 0 and min(this.offer.occurrences.ask) <= limit:
            if this.offer.occurrences.by(ask).at(limit).active:
                this.turnover += this.offer.occurrences.by(ask).at(limit).ask
                this.offer.occurrences.by(ask).at(limit).sold = true
                this.trades += 1
""",
    )


def structure(n, draw):
    """An event that starts `n` times. Each occurrence has a stock and two flows of its own, which join
    the set of a tank and leave it, and each start installs another formula in the outflow of the tank.

    It stresses a structure that changes: flows and stocks that come and go, and definitions that a
    stage replaces."""
    return _file(
        'A structure that changes',
        f'{0.5 * n + 5} h',
        f"""
tank:
    water: L = 100 L in [0 L, 200 L] scale 200 L
        outflow.capacity = 12 L/h
    done: L = 0 L in [0 L,] scale 1000 L
    trips = 0
    share = {_in(draw, 0.01, 0.03)}
    flow fill: SOURCE -> this.water
        request = {_in(draw, 9, 11)} L/h
    flow leak: this.water -> SINK
        request = formula(this.share * this.water / (1 h))
    active_trips = formula(count(this.trip.occurrences.active))
    trip = event():
        left: L = uniform(2 L, 8 L).draw() in [0 L,] scale 10 L
        flow load: tank.water -> SINK
            request = 1.5 L/h
        flow pour: left -> tank.done
            request = 2 L/h
        when t >= 0.5 h and this.trips < {n}:
            this.trip.start()
            reset after 0.5 h
        after 0 h:
            this.trips += 1
            this.share = uniform(0.01, 0.05).draw()
            if this.water > 100 L:
                this.leak.request = formula(this.share * this.water / (1 h))
            else:
                this.leak.request = formula(min(this.water, 50 L) * this.share / (1 h))
        after 1 h
        until left <= 0 L
""",
    )


# ---- sharing, routes and buffers ----------------------------------------------------------------------


def network(n, draw):
    """`n` stocks in one connected set, each joined to the next one, and every second one to an earlier
    one too, by flows whose requests hold. Twenty times in the run, all the requests change together.

    It stresses one large connected set whose rates hold: each level is a line between two changes, and
    each change gives the whole set other rates."""
    stores = '\n'.join(f'    s{k}: L = {_in(draw, 900, 1100)} L in [0 L,] scale 1000 L' for k in range(n))
    ends = [(k, k + 1) for k in range(n - 1)] + [(k, draw.randrange(k)) for k in range(2, n, 2)]
    flows = '\n'.join(
        f'    flow f{k}: this.s{a} -> this.s{b}\n        request = formula({_in(draw, 0.5, 1.5)} * this.pace)'
        for k, (a, b) in enumerate(ends)
    )
    return _file(
        'A connected set whose rates hold',
        '100 h',
        f"""
net:
    pace: L/h = 1 L/h
{stores}
{flows}
    flow start: SOURCE -> this.s0
        request = formula(this.pace)
    flow finish: this.s{n - 1} -> SINK
        request = formula(this.pace)
    change = event():
        when t >= 4.7 h:
            this.change.start()
            reset after 4.7 h
        after 0 h:
            this.pace = uniform(0.5 L/h, 3 L/h).draw()
""",
    )


def sharing(n, draw):
    """Two tanks with `n` flows out of each. One serves its flows in proportion to what they ask, and the
    other in the order of a `priority(...)`. Each flow asks more as its user has taken more, a capacity
    caps the outflow, and the tanks run empty, so that the flows then share the inflow.

    It stresses local sharing at a cap and at a bound, with many flows whose requests move."""
    asks = [_in(draw, 10, 30) for _ in range(n)]
    whole = round(sum(asks))

    def tank(name, order):
        uses = '\n'.join(
            f'    used_{k}: L = 0 L in [0 L,] scale 1000 L\n    flow use_{k}: this.water -> this.used_{k}\n'
            f'        request = formula({ask} L/h * (1 + this.used_{k} / (200 L + this.used_{k})))'
            for k, ask in enumerate(asks)
        )
        return f"""
{name}:
    water: L = {8 * whole} L in [0 L,] scale {8 * whole} L
        outflow.capacity = {0.8 * whole:g} L/h
        outflow.allocation = {order}
    flow fill: SOURCE -> this.water
        request = {0.25 * whole:g} L/h
        capacity = {0.25 * whole:g} L/h
{uses}
"""

    order = f'priority({", ".join(f"this.use_{k}" for k in range(n))})'
    return _file('Sharing at a bound', '48 h', tank('fair', 'proportional()'), tank('ranked', order))


def held_routes(n, draw):
    """A ring of `n` stocks joined by routes whose requests hold. Every second stock limits what leaves
    it, and each other one what enters it, so the rates depend on one another round the ring. Ten times
    in the run, the supplies change.

    It stresses routes and a ring of rates that depend on one another, with rates that hold."""
    return _ring(n, draw, moving=False)


def moving_routes(n, draw):
    """A ring of `n` stocks joined by routes that follow the difference of the levels, up to a capacity.
    Ten times in the run, the supplies change.

    It stresses routes and a ring whose rates move, with a limit that some routes meet."""
    return _ring(n, draw, moving=True)


def _ring(n, draw, moving):
    """The program of `held_routes` and of `moving_routes`: a ring from three stocks, else a line. The
    stocks stay off their bounds: between two empty stocks a route can carry any rate either way, and a
    ring of them then has no answer (docs/language/flows-and-solvers.md, rule E)."""
    sites = [
        (f's{k}', _in(draw, 1, 2), _in(draw, 1, 2), _in(draw, 80, 120), _in(draw, 2, 4)) for k in range(n)
    ]
    links = [
        (f'sites.s{k}', f'sites.s{(k + 1) % n}', _in(draw, -2, 2), _in(draw, 1, 3))
        for k in range(n if n > 2 else n - 1)
    ]
    limits = """
        outflow.capacity = formula(this.most if this.leaves else 100 L/h)
        inflow.capacity = formula(100 L/h if this.leaves else this.most)"""
    text = _file(
        'A ring of routes',
        '100 h',
        f"""
Site:
    input supply: L/h = 1 L/h
    input need: L/h = 1 L/h
    input start: L = 100 L
    input most: L/h = 3 L/h
    input leaves: bool = true
    water: L = {'this.start' if moving else '1000 L'} in [0 L,] scale 100 L{'' if moving else limits}
    flow bring: SOURCE -> this.water
        request = formula(this.supply * season.factor)
    flow take: this.water -> SINK
        request = this.need
Link:
    a: Site
    b: Site
    input push: L/h = 1 L/h
    input most: L/h = 1 L/h
    flow carry: this.a.water <-> this.b.water
        request = formula({'(this.a.water - this.b.water) / (4 h)' if moving else 'this.push'})
        capacity = this.most
season:
    factor = 1
    turn = event():
        when t >= 9.3 h:
            this.turn.start()
            reset after 9.3 h
        after 0 h:
            this.factor = uniform(0.6, 1.4).draw()
sites: Site from "sites.csv"
{'links: Link from "links.csv"' if links else ''}
""",
    )
    sites = [(*site, 'true' if k % 2 == 0 else 'false') for k, site in enumerate(sites)]
    files = {'sites.csv': _table('id,supply: L/h,need: L/h,start: L,most: L/h,leaves', sites)}
    if links:
        files['links.csv'] = _table('a,b,push: L/h,most: L/h', links)
    return text, files


def buffers(n, draw):
    """A chain of `n` small buffers behind a supply that stops and starts every 6 h. Each buffer asks to
    pass on a little less than the one before it, so each one fills within a few hours of a start, holds
    back the one before it, and runs empty in its turn after a stop.

    It stresses a chain of buffers whose rates hold: contacts with a bound, whose number grows with `n`,
    and each of which changes the rates of a part of the chain."""
    asks = [round(3 - 2 * (k + draw.random()) / n, 4) for k in range(n)]
    sizes = [round((a - b) * draw.uniform(0.5, 3), 4) for a, b in pairwise([3, *asks])]
    stores = '\n'.join(f'    b{k}: L = 0 L in [0 L, {size} L] scale {size} L' for k, size in enumerate(sizes))
    flows = '\n'.join(
        f'    flow s{k}: this.b{k} -> {f"this.b{k + 1}" if k + 1 < n else "SINK"}\n        request = {ask} L/h'
        for k, ask in enumerate(asks)
    )
    return _file(
        'A chain of buffers',
        '60 h',
        f"""
line:
    on: bool = true
{stores}
    flip = event():
        when t >= 6 h:
            this.flip.start()
            reset after 6 h
        after 0 h:
            this.on = not this.on
    flow start: SOURCE -> this.b0
        request = formula(3 L/h if this.on else 0 L/h)
{flows}
""",
    )


# ---- time ---------------------------------------------------------------------------------------------


def time_table(n, draw):
    """A table of `n` hourly readings, which the requests of twelve flows read by `.at(t)`, over `n` h.

    It stresses time tables: each row is a moment, and each read selects one row of `n`."""
    readings = [(k, _in(draw, 0.2, 1.8), _in(draw, 0.2, 1.8)) for k in range(n)]
    cells = [(_in(draw, 0.5, 2), _in(draw, 8, 25)) for _ in range(6)]
    text = _file(
        'A time table',
        f'{n} h',
        """
Reading:
    input hour: h = 0 h
    input feed = 1
    input use = 1
Cell:
    input size: L/h = 1 L/h
    input pace: h = 10 h
    water: L = 10 L in [0 L, 40 L] scale 40 L
    flow fill: SOURCE -> this.water
        request = formula(this.size * Reading.instances.by(hour).at(t).feed)
    flow use: this.water -> SINK
        request = formula(this.water / this.pace * Reading.instances.by(hour).at(t).use)
readings: Reading from "readings.csv"
cells: Cell from "cells.csv"
""",
    )
    return text, {
        'readings.csv': _table('hour: h,feed,use', readings),
        'cells.csv': _table('size: L/h,pace: h', cells),
    }


def clock(n, draw):
    """`n` flows into one stock, each with a request that is another function of the time: a wave of
    lines, a decay, a step at an hour of its own, or a power.

    It stresses settings that the clock drives, which move with no level."""
    shapes = (
        lambda: f'1 + {_in(draw, 0.2, 0.9)} * (1 - 2 * abs(t / (100 h) - {_in(draw, 0.2, 0.8)}))',
        lambda: f'exp(-(t / ({_in(draw, 20, 80)} h)))',
        lambda: f'{_in(draw, 0.5, 1)} if t < {_in(draw, 10, 90)} h else {_in(draw, 1, 2)}',
        lambda: f'(t / (100 h)) ** {draw.choice((2, 3))}',
    )
    flows = '\n'.join(
        f'    flow f{k}: SOURCE -> this.water\n        request = formula((1 L/h) * ({shapes[k % 4]()}))'
        for k in range(n)
    )
    return _file(
        'Settings driven by the clock',
        '100 h',
        f"""
tank:
    water: L = 10 L in [0 L,] scale 100 L
{flows}
    flow leave: this.water -> SINK
        request = formula(this.water / (20 h))
""",
    )


def quiet(n, draw):
    """One stock that drains slowly over `n` h, with four events at equal distances.

    It stresses a long quiet time: between two events almost nothing moves, and the run only has to
    pass."""
    return _file(
        'A long quiet time',
        f'{n} h',
        f"""
vault:
    charge: L = 10 L in [0 L,] scale 10 L
    lost: L = 0 L in [0 L,] scale 10 L
    flow leak: this.charge -> this.lost
        request = formula(this.charge * (1 + {_in(draw, 0.2, 0.4)} * this.charge / (10 L)) / (500 h))
    top = event():
        when t >= {0.22 * n:.3f} h:
            this.top.start()
            reset after {0.22 * n:.3f} h
        after 0 h:
            this.charge += 5 L
""",
    )


def rest(n, draw):
    """A room that a heater holds at a mark that moves, over `n` h: the heater is on below the mark and
    off above it, so the room rests on the switch.

    It stresses a rest on a switch, where the rate is the one that keeps the level on it."""
    return _file(
        'A rest on a switch',
        f'{n} h',
        f"""
room:
    warm: L = 0 L in [0 L,] scale 20 L
    mark = formula(10 L + {_in(draw, 2, 4)} L * (1 - 2 * abs(t / ({n} h) - 0.5)))
    flow heat: SOURCE -> this.warm
        request = formula({_in(draw, 4, 6)} L/h if this.warm < this.mark else 0 L/h)
    flow leak: this.warm -> SINK
        request = formula(this.warm / (10 h))
""",
    )


# ---- declared solvers ----------------------------------------------------------------------------------


def held_solver(n, draw):
    """A declared solver over `n` places and their routes. Every fourth place has a supply, the supply is
    short, and each route has a capacity of its own. The solver serves the most, then shares. Once in the
    run, the needs change.

    It stresses a declared solver whose problem holds between moments: the size of one problem."""
    places = [(f'p{k}', _in(draw, 2, 6) if k % 4 == 0 else 0, _in(draw, 0.5, 2.5)) for k in range(n)]
    ends = [(k, draw.randrange(max(0, k - 20), k)) for k in range(1, n)]
    ends += [(k, draw.randrange(k)) for k in range(5, n, 5)]
    links = [(f'places.p{a}', f'places.p{b}', _in(draw, 3, 6)) for a, b in dict.fromkeys(ends or [(0, 0)])]
    text = _file(
        'A declared solver that holds',
        '6 h',
        """
Place:
    input most: L/h = 0 L/h
    input need: L/h = 1 L/h
    water: L = 0 L in [0 L, 0 L]
    want = formula(this.need * season.factor)
    flow supply: SOURCE -> this.water
        capacity = this.most
    flow use: this.water -> SINK
        request = formula(this.want)
        capacity = formula(this.want)
    unmet = formula(max(0 L/h, this.use.request - this.use.actual_rate))
Link:
    a: Place
    b: Place
    input most: L/h = 1 L/h
    flow carry: this.a.water <-> this.b.water
        capacity = this.most
season:
    factor = 1
    turn = event():
        when t >= 5 h:
            this.turn.start()
            reset after 5 h
        after 0 h:
            this.factor = uniform(0.7, 1.3).draw()
provider:
    plan = solver:
        inputs:
            places = Place.instances
            links = Link.instances
        solve_for:
            places.supply.actual_rate
            places.use.actual_rate
            links.carry.actual_rate
        objective:
            minimize(sum(places.unmet))
places: Place from "places.csv"
links: Link from "links.csv"
""",
    )
    return text, {
        'places.csv': _table('id,most: L/h,need: L/h', places),
        'links.csv': _table('a,b,most: L/h', links),
    }


def moving_solver(n, draw):
    """A declared solver over `n` places that share two resources. Each place asks for what refills its
    stock, so the requests move with the levels, and twice in the run the uses change.

    It stresses a declared solver whose problem moves between moments."""
    places = [(_in(draw, 0.5, 1.5), _in(draw, 0.4, 1.4), _in(draw, 0.4, 1.6)) for _ in range(n)]
    text = _file(
        'A declared solver that moves',
        '0.1 h',
        f"""
Place:
    input first = 1
    input second = 1
    input need: L/h = 1 L/h
    stock: L = 10 L in [0 L, 50 L] scale 50 L
    flow make: SOURCE -> this.stock
        request = formula(max(0 L/h, (50 L - this.stock) / (10 h)))
        capacity = 5 L/h
    flow use: this.stock -> SINK
        request = formula(this.need * season.factor)
    load_first = formula(this.first * this.make.actual_rate)
    load_second = formula(this.second * this.make.actual_rate)
    short = formula(max(0 L/h, this.make.request - this.make.actual_rate))
season:
    factor = 1
    turn = event():
        when t >= 0.04 h:
            this.turn.start()
            reset after 0.04 h
        after 0 h:
            this.factor = uniform(0.7, 1.3).draw()
plant:
    plan = solver:
        inputs:
            places = Place.instances
        solve_for:
            places.make.actual_rate
        constraints:
            sum(places.load_first) <= {2 * n} L/h
            sum(places.load_second) <= {1.8 * n:g} L/h
        objective:
            minimize(sum(places.short))
places: Place from "places.csv"
""",
    )
    return text, {'places.csv': _table('first,second,need: L/h', places)}


# ---- around a run --------------------------------------------------------------------------------------


def short_runs(n, draw):
    """A small program that a study runs `n` times, each time with another seed and another value of its
    input: jobs that arrive, wait for a server, and finish.

    It stresses many short runs of one program: what a run costs before and after its steps."""
    return _file(
        'Many short runs',
        '20 h',
        f"""
shop:
    input load = 1 in [0, 10]
    issued = 0
    finished = 0
    waited: h = 0 h
    work: L = 0 L in [0 L,] scale 100 L
    flow serve: SOURCE -> this.work
        request = formula(min(3, this.issued - this.finished) * (1 L/h))
    arrive = event():
        when t >= {_in(draw, 0.4, 0.6)} h:
            this.arrive.start()
            reset after {_in(draw, 0.4, 0.6)} h
        after uniform(0 h, 1 h).draw():
            this.job.start()
    job = event():
        ticket = 0
        came: h = t
        after 0 h:
            ticket = this.issued
            this.issued += 1
        until ticket < this.finished + 3
        after 0 h:
            this.waited += t - came
        after this.load * lognormal(1.2 h, 1.6).draw():
            this.finished += 1
""",
    )


def reading(n, draw):
    """A run of twenty cells with events, whose values a caller then reads and reports, with their
    evidence, at `n` times.

    It stresses the reader and the report of a record, and not the run."""
    rows = [(_in(draw, 0.5, 2), _in(draw, 0.3, 1.2), _in(draw, 10, 40)) for _ in range(20)]
    text = _file(
        'Reading a record',
        '200 h',
        """
Cell:
    input feed: L/h = 1 L/h  @shape
    input pace: L/h = 1 L/h  @shape
    input period: h = 20 h  @shape
    open: bool = true  @shape
    water: L = 5 L in [0 L, 12 L] scale 12 L  @shape
    share = formula(this.water / (12 L))  @shape
    flow fill: SOURCE -> this.water  @shape
        request = formula(this.feed if this.open else 0 L/h)
    flow leave: this.water -> SINK  @shape
        request = this.pace
    turn = event():
        when t >= this.period:
            this.turn.start()
            reset after this.period
        after 0 h:
            this.open = not this.open
whole:
    water = formula(sum(Cell.instances.water))  @shape
    most = formula(max(Cell.instances.share))  @shape
    open_cells = formula(count(Cell.instances.open))  @shape
cells: Cell from "cells.csv"
""",
    )
    return text, {'cells.csv': _table('feed: L/h @shape,pace: L/h @shape,period: h @shape', rows)}


@dataclass(frozen=True)
class Family:
    """One family: the function that gives the text of its program (or the text and its tables, {name:
    text}), and what the speed gate must know of it:

    - `sizes`: the sizes that the gate runs, from the small to the large;
    - `work(n)`: what a program of size `n` asks for, up to a factor: the count that the time of a good
      engine grows with. The gate compares the growth of the time with the growth of this;
    - `growth`: the largest power of the work that the time may grow with;
    - `task`: what the gate times: one `run`, the `runs` of a study, or the `report` of a record;
    - `sampled`: whether a run draws from a seed; else each draw is its median;
    - `varies`: the member and the name of the input that the runs of a study change.
    """

    text: Callable
    sizes: tuple[int, ...]
    work: Callable[[int], float] = float
    growth: float = 1.15
    task: str = 'run'
    sampled: bool = False
    varies: tuple[str, ...] = ()

    @property
    def name(self):
        return self.text.__name__

    @property
    def stresses(self):
        """What the family is and what it stresses: the docstring of its function, on one line."""
        return ' '.join((self.text.__doc__ or '').split())

    def package(self, n, seed=SEED) -> Mapping[str, str]:
        """The files of the program of size `n`: {name: text}."""
        made = self.text(n, random.Random(f'{seed} {self.name}'))
        text, files = made if isinstance(made, tuple) else (made, {})
        return {'model.scn': text, 'units.json': json.dumps(UNITS, indent=1), **files}


def _square(n):
    return float(n) ** 2


FAMILIES = {
    family.name: family
    for family in (
        Family(smooth, (50, 500)),
        Family(stiff, (10, 60)),
        Family(compartments, (20, 100)),
        Family(formulas, (10, 150)),
        Family(dense, (5, 24), _square),
        Family(coupled, (5, 25), _square),
        Family(independent, (2, 10)),
        Family(conditions, (3, 15)),
        Family(members, (100, 400)),
        Family(events, (50, 300), sampled=True),
        Family(occurrences, (100, 500), sampled=True),
        Family(structure, (20, 300), sampled=True),
        Family(network, (150, 1000), sampled=True),
        Family(sharing, (10, 100)),
        Family(held_routes, (5, 8), sampled=True),
        Family(moving_routes, (10, 60), sampled=True),
        # A contact of one buffer can change the rates of a part of the chain: more than in proportion.
        Family(buffers, (120, 600), growth=1.5),
        Family(time_table, (20, 150)),
        Family(clock, (4, 80)),
        Family(quiet, (2000, 30000)),
        Family(rest, (400, 3000)),
        Family(held_solver, (10, 300, 3000), sampled=True),
        Family(moving_solver, (10, 60), sampled=True),
        Family(short_runs, (4, 60), task='runs', sampled=True, varies=('shop', 'load')),
        Family(reading, (200, 2000), task='report'),
    )
}


def write(family, n, folder, seed=SEED):
    """Write the program of size `n` of the family named `family` into `<folder>/<family>_<n>/` and
    return the path of its main file. An unknown family raises KeyError, and a size below 1
    ValueError."""
    found = FAMILIES[family]
    if isinstance(n, bool) or not isinstance(n, int) or n < 1:
        raise ValueError(f'the size of a family is a whole number from 1: {n!r}')
    target = Path(folder) / f'{family}_{n}'
    target.mkdir(parents=True, exist_ok=True)
    for name, text in found.package(n, seed).items():
        (target / name).write_text(text, encoding='utf-8')
    return target / 'model.scn'
