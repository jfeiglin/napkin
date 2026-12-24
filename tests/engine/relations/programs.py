"""The models to which the tests apply the relations: random programs, and small texts by hand with the
constructs that the random programs do not draw.

`SOURCES` has a function for each source: a number gives a case. **Another generator needs one line there**, a
function that takes a seed and gives a `Case` of its text, for example:

    'language': lambda seed: Case(program(seed), UNITS),
"""

from __future__ import annotations

from types import SimpleNamespace

from napkin.program.config import Configuration, Request
from tests.engine.language import programs as language
from tests.engine.networks import HORIZON, network
from tests.engine.random_programs import UNITS as PLAIN
from tests.engine.random_programs import random_program
from tests.engine.relations.runs import Case

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}, 'kg': {'mass': 1}}
HOURS = 'from_hour,factor\n0,1\n1,3\n2,0.5\n4,2\n'

TEXTS = {
    'a table by the clock, and by a level': """scenario "x"
    horizon 6 h
Step:
    from_hour: h
    factor = 1
steps: Step from "steps.csv"
Mark:
    above: L
    rate: L/h
low: Mark
    above = 0 L
    rate = 1 L/h
high: Mark
    above = 4 L
    rate = 3 L/h
yard:
    tank: L = 2 L in [0 L, 9 L]
    flow fill: SOURCE -> this.tank
        request = formula(2 L/h * Step.instances.by(from_hour).at(t).factor)
    flow drain: this.tank -> SINK
        request = formula(Mark.instances.by(above).at(this.tank).rate)
""",
    'feedback, a route and a room with no space': """scenario "x"
    horizon 4 h
left:
    water: L = 9 L in [0 L, 10 L]
    warm = 0.5
    flow leak: this.water -> SINK
        request = formula(this.water / (6 h))
right:
    water: L = 1 L in [0 L, 10 L]
    junction: L = 0 L in [0 L, 0 L]
    flow level: left.water <-> this.water
        request = formula((left.water - this.water) / (2 h))
        capacity = 3 L/h
    flow into: SOURCE -> this.junction
        request = formula(1 L/h + 0.25 L/h * t / (1 h))
    flow out: this.junction -> this.water
        request = 1.2 L/h
    heat = event(gain: 1):
        after 1.5 h:
            left.warm += gain
        until this.water >= 3 L
        after 1 h:
            left.leak.request = formula(left.warm * left.water / (3 h))
right.heat.start(0.25)
""",
    'legs, a request of an endpoint and a push': """scenario "x"
    horizon 4 h
shop:
    dough: kg = 4 kg in [0 kg,]
    water: L = 3 L in [0 L,]
        outflow.capacity = 2.5 L/h
    basin: L = 0 L in [0 L, 2 L]
        inflow.request = formula(1 L/h if t < 3 h else 0 L/h)
    flow mix:
        flow wet: this.water -> SINK
            request = 1.5 L/h
        flow dry: this.dough -> SINK
            request = 2 kg/h
    flow rinse: this.water -> this.basin
        request = 0.75 L/h
    flow empty: this.basin -> SINK
        request = 0.25 L/h
    flow water_in: SOURCE -> this.water
        request = formula(max(0 L/h, (3 L - this.water) / (1 h)))
    turn = event():
        when this.basin >= 1.5 L:
            this.turn.start()
            reset when this.basin <= 0.5 L
        after 0.25 h:
            move 1 L from this.basin to this.water
            this.dough += 0.5 kg
""",
    'members that share by a key that a stage writes': """scenario "x"
    horizon 5 h
source:
    stock: L = 20 L in [0 L,]
        outflow.capacity = 3 L/h
        outflow.allocation = priority(Vessel.instances.by(want).fill)
    open = 0
Vessel:
    content: L = 1 L in [0 L, 9 L]
    want = this.content / (1 L)
    flow fill: source.stock -> this.content
        request = 2 L/h
    flow use: this.content -> SINK
        request = formula(0.05 L/h * sum(Vessel.instances.want))
    full = event():
        when this.content >= 4 L:
            this.full.start()
        after 0.5 h:
            this.want += 5
            source.open += 1
first: Vessel
second: Vessel
    content = 2 L
third: Vessel
    content = 4 L
""",
    'draws of members, of occurrences and of the setup': """scenario "x"
    horizon 10 h
pool = uniform(0.5 L/h, 1 L/h).draw()
Machine:
    skill = uniform(0.8, 1.2).draw()
    repair = lognormal(1 h, 1.4)
    kind: enum[GOOD, BAD] = GOOD
    made: L = 0 L in [0 L,]
    lost = 0
    flow make: SOURCE -> this.made
        request = formula(pool * this.skill if this.kind == GOOD else 0 L/h)
    breaks = event():
        long = this.repair.draw()
        when this.kind == GOOD:
            this.breaks.start()
        after exponential_or():
            this.kind = BAD
        after long:
            this.kind = GOOD
            this.lost += 1
            switch categorical(LOW: 0.4, HIGH: 0.6).draw():
                LOW:
                    this.made -= 0.1 * this.made
                HIGH:
                    this.lost += 0.5
one: Machine
two: Machine
""".replace('exponential_or()', 'triangular(0.5 h, 1 h, 3 h).draw()'),
    'three flows that share a limited end': """scenario "x"
    horizon 3 h
bath:
    pool: L = 6 L in [0 L, 12 L]
        outflow.capacity = 3 L/h
    basin: L = 0 L in [0 L,]
    gone: L = 0 L in [0 L,]
    share = formula(this.wash.actual_rate / (1 L/h))
    flow wash: this.pool -> this.basin
        request = 2 L/h
    flow rinse: this.pool -> this.gone
        request = formula(3 L/h - 0.4 L/h * t / (1 h))
    flow leak: this.pool -> SINK
        request = 1 L/h
        capacity = 0.5 L/h
    flow back: this.basin -> SINK
        request = 0.5 L/h
    flow fill: SOURCE -> this.pool
        request = 1 L/h
    turn = event():
        when this.basin >= 1 L:
            this.turn.start()
        after 0.5 h:
            this.leak.capacity = 1 L/h * this.share
""",
    'a solver of rates and an unknown': """scenario "x"
    horizon 5 h
plant:
    clean: L = 6 L in [0 L,]
    grey: L = 6 L in [0 L,]
    ask = formula(3 L/h if t < 2 h else 1.5 L/h)
    flow a: this.clean -> SINK
        capacity = 2 L/h
    flow b: this.grey -> SINK
        capacity = 0.75 L/h
    plan = solver:
        inputs:
            first = this.a
            other = this.b
            ask = this.ask
        solve_for:
            first.actual_rate
            other.actual_rate
            short: L/h = 0 L/h in [0 L/h, 9 L/h] scale 1 L/h
        constraints:
            first.actual_rate + other.actual_rate + short == ask
        objective:
            minimize(short)
            minimize(first.actual_rate)
""",
    'occurrences with a stock and a flow of their own': """scenario "x"
    horizon 7 h
yard:
    supply: L = 8 L in [0 L,]
        outflow.capacity = 3 L/h
    done = 0
    late = formula(since(yard.trip) / (1 h) if count(yard.trip.occurrences) > 0 else 0)
    trip = event(size: L):
        load: L = 0 L in [0 L, 4 L]
        flow fill: yard.supply -> load
            request = 2 L/h
        until load >= size
        after 0.5 h:
            this.done += 1
            move load from load to yard.supply
    again = event():
        when count(yard.trip.occurrences) < 4:
            this.again.start()
            reset after 1 h
        after 0.25 h:
            yard.trip.start(1 L + 0.5 L * this.done)
yard.trip.start(2 L)
""",
    'a condition that must hold': """scenario "x"
    horizon 5 h
tank:
    level: L = 3 L in [0 L, 10 L]
    flow drain: this.level -> SINK
        request = formula(0.5 L/h * (1 + t / (1 h)))
    low = event():
        when this.level <= 2 L:
            this.low.start()
        after 0.5 h:
            this.level += 1 L
    assert this.level > 0.5 L
""",
    'two firings at one time': """scenario "x"
    horizon 4 h
Bell:
    rung = 0
    seen = 0
    ring = event():
        when t >= 1 h:
            this.ring.start()
        when t >= 3 h:
            this.ring.start()
        after 0 h:
            this.rung += 1
            hall.order = 2 * hall.order + this.rung + this.weight
    weight = 1
north: Bell
south: Bell
    weight = 2
hall:
    order = 1
    calls = 0
    count_calls = event():
        when north.rung >= 1 and south.rung >= 1:
            this.count_calls.start()
        after 0 h:
            this.calls += 1
    quiet = formula(elapsed(hall.order) >= 0.5 h)
""",
}

# Two tanks that share a source, the emptiest first: the order of the two changes when their levels meet, and no
# stage runs then.
MOVING_KEY = """scenario "x"
    horizon 10 h
source:
    stock: L = 100 L in [0 L,]
        outflow.capacity = 3 L/h
        outflow.allocation = priority(Tank.instances.by(level).fill)
Tank:
    level: L = 1 L in [0 L,]
    flow fill: source.stock -> this.level
        request = 3 L/h
first: Tank
second: Tank
    level = 4 L
"""

# A tank that drains above 3 L, through a number that a reduction reads: it rests at 3 L.
SWITCH_IN_A_SUM = """scenario "x"
    horizon 4 h
Tank:
    level: L = 1 L in [0 L,]
    high = formula(1 if this.level >= 3 L else 0)
    flow fill: SOURCE -> this.level
        request = 1 L/h
    flow drain: this.level -> SINK
        request = formula(2 L/h * sum(Tank.instances.high))
one: Tank
"""

# Two stages at one time give two members one rank again. A stop between the stages sees two ranks.
RANKS_OF_ONE_TIME = """scenario "x"
    horizon 2 h
source:
    stock: L = 20 L in [0 L,]
        outflow.capacity = 3 L/h
        outflow.allocation = priority(Tank.instances.by(rank).fill)
Tank:
    level: L = 1 L in [0 L,]
    rank = 0
    flow fill: source.stock -> this.level
        request = 2 L/h
    flow drain: this.level -> SINK
        request = formula(0.1 L/h * this.level / (1 L))
    later = event():
        after 0.5 h:
            this.rank += 5
first: Tank
second: Tank
first.later.start()
second.later.start()
"""


# Two stages at one time replace a formula that has a switch. A stop between the stages has one of each.
CAPACITY_OF_ONE_TIME = """scenario "x"
    horizon 1 h
pool:
    water: L = 0 L in [0 L,]
Tank:
    level: L = 4 L in [0 L,]
        outflow.capacity = formula(1 L/h if t < 0.2 h else 2 L/h)
    flow drain: this.level -> pool.water
        request = 3 L/h
    close = event():
        after 0 h:
            this.level.outflow.capacity = 0.5 L/h
first: Tank
second: Tank
first.close.start()
second.close.start()
"""

# Two flows share a limited end, and the capacity of the smaller one falls to zero and rises again. The level of
# the tank does not show how the two flows divide the total.
SHARE_THAT_NO_STOCK_SHOWS = """scenario "x"
    horizon 2 h
tank:
    water: L = 9 L in [0 L,]
        outflow.capacity = 0.75 L/h
    flow small: this.water -> SINK
        request = 1.5 L/h
        capacity = formula(((t - 1 h) / (1 h)) * ((t - 1 h) / (1 h)) * (1 L/h))
    flow large: this.water -> SINK
        request = 3 L/h
"""


# One flow of a tank reads a rate that is constant, and another one a rate that moves with the clock.
TWO_READERS_OF_RATES = """scenario "x"
    horizon 1 h
tank:
    a: L = 5 L in [0 L,]
    b: L = 0 L in [0 L,]
    c: L = 9 L in [0 L,]
    flow fill: SOURCE -> this.b
        request = formula(0.1 L/h * t / (1 h))
    flow warm: this.a -> SINK
        request = 1 L/h
    flow drain: this.c -> SINK
        request = formula(this.warm.actual_rate + 1 L/h)
    flow take: this.c -> SINK
        request = formula(this.fill.actual_rate + 1 L/h)
"""


def text_case(number, seed=None):
    """One of the texts by hand."""
    text = list(TEXTS.values())[number % len(TEXTS)]
    return Case(text, UNITS, tables={'steps.csv': HOURS} if 'steps.csv' in text else {}, seed=seed)


def network_case(seed):
    """A small network, which `networks.py` builds without a text."""
    program, _, _ = network(seed)
    made = SimpleNamespace(program=program, configuration=Configuration(Request(HORIZON)))
    return Case(f'network {seed}', PLAIN, made=made)


# {the name of a source: a function from a number to a case}
SOURCES = {
    'plants': lambda seed: Case(random_program(seed).text, PLAIN),
    'networks': network_case,
    'language': lambda seed: Case(language.program(seed), language.UNITS),
    'texts': text_case,
}
# The random sources of the tests. The programs of `language` draw from the whole language, and the present engine
# stops on some of them (docs/known-issues.md), so a test asks for them only by name.
RANDOM = ('plants', 'networks')
