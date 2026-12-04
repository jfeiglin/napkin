"""The code that models can reach and that only synthetic tests ran (audit 6.7), reached here through
the language. Each model is text in this file. Each answer comes from a closed form, or from the
matrix exponential of mpmath.

Where the code of a row runs only on one method, the test forces that method
(`Configuration.method`) and checks that the set runs on it, so that a change of the engine's own
choice of method keeps the test on its code. Every other model runs with the method that the plan
chooses. A test that fails today is a strict xfail that names the section of the audit and the package
of the repair that changes its answer.
"""

import math
from dataclasses import replace

import mpmath
import numpy as np
import pytest

from napkin import store
from napkin.dynamics import SADDLE, STABLE, equilibria, vector_field
from napkin.engine import run
from napkin.engine.timeline import Plan, Run, resume
from napkin.model.compile import compile_text
from napkin.model.language.problems import LanguageError
from napkin.program import artifact
from napkin.program.checkpoint import Breakpoint, Checkpoint, dumps, loads
from napkin.program.config import Configuration, Request
from napkin.program.record import Key, Unavailable
from napkin.session import Session
from tests.audit.repro import CLOSE, UNITS, message, values
from tests.store_entries import on_disk

# Rates that local sharing or a solver gives as constants, and sums of them: right to roundoff.
EXACT = {'rel': 1e-12, 'abs': 1e-12}


def xfail(reason):
    return pytest.mark.xfail(strict=True, reason=reason)


def compiled(text, tables=None):
    return compile_text(text, UNITS, tables=tables)


def ran(text, tables=None, forced=None):
    """The compiled model of a text, and the record of its run, on the method `forced` where it is
    given (`Configuration.method`)."""
    model = compiled(text, tables)
    record = Run(Plan.of(model.program, replace(model.configuration, method=forced))).run()
    assert record.failure is None, message(record)
    return model, record


def method(model, flow, forced=None):
    """The method of the set of a flow in a run that forces `forced` (none: the plan's choice), and
    whether the rates of the set move."""
    configuration = replace(model.configuration, method=forced)
    (found,) = [s for s in Plan.of(model.program, configuration).sets if flow in s.flows]
    return found.way, found.moves


def check(model, record, path, times, expected, tolerance=CLOSE):
    assert values(model.program, record, path, times) == pytest.approx(expected, **tolerance), path


def decay(start, scale):
    """start e^(-t/scale), as a function of t."""
    return lambda t: start * math.exp(-t / scale)


# --- Declared solvers and routes: timeline/declared.py, engine/solve/, program/solvers.py --------

CONSUMERS = """\
scenario "Three consumers behind two limits"
    horizon 4 h

Consumer:
    stored: L = 0 L in [0 L,]
    flow draw: SOURCE -> this.stored
        request = 6 L/h
        capacity = 6 L/h
    unmet = formula(max(0 L/h, this.draw.request - this.draw.actual_rate))

a: Consumer
b: Consumer
c: Consumer

provider:
    sharing = solver:
        inputs:
            consumers = Consumer.instances
            first = a.draw
            second = b.draw
            third = c.draw
        solve_for:
            first.actual_rate
            second.actual_rate
            third.actual_rate
        constraints:
            first.actual_rate + second.actual_rate <= 4 L/h
            second.actual_rate + third.actual_rate <= 5 L/h
"""
OBJECTIVE = """\
        objective:
            minimize(sum(consumers.unmet))
"""
SHORTFALL_FIRST = CONSUMERS + OBJECTIVE


@pytest.mark.parametrize(
    ('text', 'rates'), [(CONSUMERS, (2, 2, 3)), (SHORTFALL_FIRST, (4, 0, 5))], ids=['fair', 'shortfall']
)
def test_a_solver_shares_two_limits_among_three_consumers(text, rates):
    """docs/language/flows-and-solvers.md, "Two bottlenecks". Fair sharing raises the three rates to
    2 L/h, and then only c can rise, to 3 L/h. With the total shortfall first, the solver serves 9 L/h,
    which needs b = 0 L/h."""
    model, record = ran(text, forced='declared')
    assert method(model, 'a.draw', 'declared') == ('declared', False)
    for member, rate in zip('abc', rates):
        check(model, record, f'{member}.draw.actual_rate', [0, 2], [rate, rate], EXACT)
        check(model, record, f'{member}.stored', [4], [4 * rate], EXACT)
        check(model, record, f'{member}.unmet', [1], [6 - rate], EXACT)


SHARED_LEVEL = """\
scenario "A solver shares a draw that the level of a tank limits"
    horizon 10 h

tank:
    water: L = 100 L in [0 L,]

east:
    flow take: tank.water -> SINK
        request = 100 L/h

west:
    flow take: tank.water -> SINK
        request = 100 L/h

provider:
    sharing = solver:
        inputs:
            level = tank.water
            one = east.take
            two = west.take
        solve_for:
            one.actual_rate
            two.actual_rate
        constraints:
            one.actual_rate + two.actual_rate <= level / (10 h)
"""


def test_a_solver_whose_limit_reads_a_stock_moves_with_it():
    """The limit of the problem is water / 10 h, so MovingDeclared runs the set. Fair sharing gives
    each flow half of it: water = 100 e^(-t/10) L, and each rate is 5 e^(-t/10) L/h."""
    model, record = ran(SHARED_LEVEL, forced='moving_declared')
    assert method(model, 'east.take', 'moving_declared') == ('declared', True)
    times = [1, 5, 10]
    check(model, record, 'tank.water', times, [decay(100, 10)(t) for t in times])
    for path in ('east.take.actual_rate', 'west.take.actual_rate'):
        check(model, record, path, times, [decay(5, 10)(t) for t in times])


ROUTE = """\
scenario "A route that levels two tanks"
    horizon 4 h

west:
    water: L = 10 L in [0 L, 20 L]

east:
    water: L = 0 L in [0 L, 20 L]

channel:
    flow link: west.water <-> east.water
        request = formula((west.water - east.water) / (2 h))
"""


def test_a_route_levels_two_tanks():
    """The difference d of the two levels falls as d' = -d: d = 10 e^(-t) L. The route carries d / 2
    from west to east, and its backward leg carries nothing."""
    model, record = ran(ROUTE)
    times = [1, 2, 4]
    check(model, record, 'west.water', times, [5 + decay(5, 1)(t) for t in times])
    check(model, record, 'east.water', times, [5 - decay(5, 1)(t) for t in times])
    check(model, record, 'channel.link.actual_rate', times, [decay(5, 1)(t) for t in times])
    check(model, record, 'channel.link.backward.actual_rate', times, [0, 0, 0])


# --- Keyed reads, a `where` over flows, tables, endpoint requests, allocations --------------------

TABLES = """\
scenario "Pumps from a table, and a fill that follows hourly readings"
    horizon 4 h

Pump:
    input rank = 0
    input rate: L/h = 0 L/h
    level: L = 0 L in [0 L,]
    flow fill: SOURCE -> this.level
        request = this.rate

pumps: Pump from "pumps.csv"

Reading:
    input hour: h = 0 h
    input factor = 1

readings: Reading from "readings.csv"

tank:
    water: L = 0 L in [0 L,]
    flow fill: SOURCE -> this.water
        request = formula(1 L/h * Reading.instances.by(hour).at(t).factor)

watch:
    second = formula(Pump.instances.by(rank).at(2).rate)
    upper = formula(sum(Pump.instances.where(rank >= 2).level))
"""
PUMPS = 'id,rank,rate: L/h\np1,2,2\np2,1,1\np3,3,4\n'
READINGS = 'hour: h,factor\n0,1\n1,2\n2,3\n'


def test_keyed_reads_of_the_rows_of_tables():
    """The pump of rank 2 is p1, at 2 L/h. The pumps of rank 2 and more fill at 2 + 4 = 6 L/h. The
    readings step the fill of the tank to 1, 2 and 3 L/h at 0, 1 and 2 h."""
    model, record = ran(TABLES, {'pumps.csv': PUMPS, 'readings.csv': READINGS})
    check(model, record, 'watch.second', [0, 3], [2, 2], EXACT)
    check(model, record, 'watch.upper', [0, 1, 4], [0, 6, 24], EXACT)
    check(model, record, 'pumps.p3.level', [4], [16], EXACT)
    check(model, record, 'tank.fill.actual_rate', [0.5, 1.5, 2.5], [1, 2, 3], EXACT)
    check(model, record, 'tank.water', [0.5, 1, 1.5, 2, 3, 4], [0.5, 1, 2, 3, 6, 9], EXACT)


ENDPOINTS = """\
scenario "Requests on endpoints, a where over flows and a shared outflow"
    horizon 3 h

source:
    water: L = 100 L in [0 L,]
        outflow.request = 10 L/h

sink:
    water: L = 0 L in [0 L,]
        inflow.request = 6 L/h

pipe:
    flow carry: source.water -> sink.water
        request = 8 L/h

reservoir:
    water: L = 20 L in [0 L, 20 L]
        outflow.capacity = 10 L/h
        outflow.allocation = proportional()
    rank_hospital = event():
        when t >= 1 h:
            this.rank_hospital.start()
            reset when false
        after 0 h:
            this.water.outflow.allocation = priority(hospital.delivery, garden.delivery)

hospital:
    flow delivery: reservoir.water -> SINK
        request = 8 L/h

garden:
    flow delivery: reservoir.water -> SINK
        request = 12 L/h

ranked:
    water: L = 20 L in [0 L, 20 L]
        outflow.capacity = 10 L/h
        outflow.allocation = priority(clinic.first, clinic.second)

clinic:
    stored: L = 0 L in [0 L,]
    flow first: ranked.water -> this.stored
        request = 8 L/h
    flow second: ranked.water -> this.stored
        request = 12 L/h

watch:
    to_clinic = formula(count(ranked.water.outflow.flows.where(sink == clinic.stored)))
    clinic_rate = formula(sum(ranked.water.outflow.flows.where(sink == clinic.stored).actual_rate))
"""


def test_requests_on_endpoints_and_the_allocations_of_an_outflow():
    """docs/language/flows-and-solvers.md. The pipe carries 10 L/h, the least rate that serves the
    three requests. The reservoir shares 10 L/h in proportion, 4 and 6 L/h, until the stage at 1 h
    puts the hospital first: 8 and 2 L/h. It is empty at 2 h. The clinic's first flow takes 8 L/h and
    the second the remaining 2 L/h, and the where finds both flows."""
    model, record = ran(ENDPOINTS)
    exact = [
        ('pipe.carry.actual_rate', [0, 1, 2.5], [10, 10, 10]),
        ('source.water', [1, 3], [90, 70]),
        ('sink.water', [1], [10]),
        ('hospital.delivery.actual_rate', [0, 0.5, 1.5, 2.5], [4, 4, 8, 0]),
        ('garden.delivery.actual_rate', [0.5, 1.5, 2.5], [6, 2, 0]),
        ('reservoir.water', [1, 2, 3], [10, 0, 0]),
        ('clinic.first.actual_rate', [1, 2.5], [8, 0]),
        ('clinic.second.actual_rate', [1, 2.5], [2, 0]),
        ('watch.to_clinic', [1], [2]),
        ('watch.clinic_rate', [1, 2.5], [10, 0]),
        ('clinic.stored', [3], [20]),
    ]
    for path, times, expected in exact:
        check(model, record, path, times, expected, EXACT)


# --- The history of a reduction that a pipe reads: Recorder._reduction ---------------------------

REDUCTIONS = """\
scenario "Pipes whose requests read a sum, a greatest value and a count"
    horizon 10 h

Tank:
    input fill_rate: L/h = 1 L/h
    level: L = 0 L in [0 L,]
    flow fill: SOURCE -> this.level
        request = this.fill_rate
    full = formula(this.level >= 5 L)

one: Tank

two: Tank
    fill_rate = 2 L/h

pipe:
    flow carry: SOURCE -> SINK
        request = formula(sum(Tank.instances.level) / (10 h))
        capacity = 100 L/h
    flow peak: SOURCE -> SINK
        request = formula(max(Tank.instances.level) / (10 h))
        capacity = 100 L/h
    flow counted: SOURCE -> SINK
        request = formula(count(Tank.instances.full) * 1 L/h)
        capacity = 100 L/h
    total = formula(sum(Tank.instances.level))
    most = formula(max(Tank.instances.level))
    full = formula(count(Tank.instances.full))
"""


def test_pipes_whose_requests_read_reductions():
    """The levels are t and 2t L. Their sum is 3t L, their greatest value 2t L, and two.level reaches
    5 L at 2.5 h, one.level at 5 h."""
    model, record = ran(REDUCTIONS)
    times = [0, 1, 5, 10]
    check(model, record, 'pipe.total', times, [3 * t for t in times], EXACT)
    check(model, record, 'pipe.carry.actual_rate', times, [0.3 * t for t in times], EXACT)
    check(model, record, 'pipe.peak.actual_rate', times, [0.2 * t for t in times], EXACT)
    check(model, record, 'pipe.most', [3], [6], EXACT)
    counts = [1, 2.4, 2.6, 4.9, 5.1, 9], [0, 0, 1, 1, 2, 2]
    check(model, record, 'pipe.counted.actual_rate', *counts, EXACT)
    check(model, record, 'pipe.full', *counts, EXACT)


# --- The certificate of the closed form "coupled repayment": continuous/kernels.py:392-494 -------

REPAYMENT = """\
scenario "A debt repaid from the cash above a floor"
    horizon {horizon} h

loan:
    debt: L = 100 L in [0 L,]
    cash: L = {cash} L in [0 L,]
    flow pay: this.debt -> SINK
        request = formula(min(this.debt / (10 h), max(0 L, this.cash - 50 L) / (5 h)))
    flow income: SOURCE -> this.cash
        request = 1 L/h
"""


def test_a_debt_that_the_cash_covers_is_repaid_in_closed_form():
    """cash - debt starts at 400 L, above the floor of 50 L, and no flow lowers it. So the debt arm
    is the least: pay = debt / 10 h, debt = 100 e^(-t/10) L, and cash = 500 + t L. The certificate of
    Component gives this closed form."""
    model, record = ran(REPAYMENT.format(horizon=20, cash=500), forced='component')
    assert method(model, 'loan.pay', 'component') == ('component', True)
    times = [5, 10, 20]
    check(model, record, 'loan.debt', times, [decay(100, 10)(t) for t in times])
    check(model, record, 'loan.pay.actual_rate', times, [decay(10, 10)(t) for t in times])
    check(model, record, 'loan.cash', times, [500 + t for t in times])


def test_a_debt_repaid_first_from_the_cash_above_the_floor():
    """The cash starts at 60 L, so the cash arm is the least: pay = (10 + t) / 5 L/h, and
    debt = 100 - 2t - t^2/10 L. The two arms are equal at t1 = 20 (sqrt(3) - 1) h. Then the debt arm
    holds: debt = debt(t1) e^(-(t - t1)/10). The certificate refuses the start, and holds from where
    cash - debt passes the floor."""
    model, record = ran(REPAYMENT.format(horizon=30, cash=60), forced='component')
    t1 = 20 * (math.sqrt(3) - 1)
    at_t1 = 100 - 2 * t1 - t1 * t1 / 10

    def debt(t):
        return 100 - 2 * t - t * t / 10 if t <= t1 else at_t1 * math.exp(-(t - t1) / 10)

    times = [5, 10, t1, 20, 30]
    check(model, record, 'loan.debt', times, [debt(t) for t in times])
    check(model, record, 'loan.pay.actual_rate', [5, 20], [3, debt(20) / 10])


# --- RateGuard._order; a stock that leaves its bound on Component --------------------------------

RELEASE = """\
scenario "A stock held on its bound until its inflow passes its outflow"
    horizon 12 h

other:
    level: L = 0 L in [0 L,]
    flow grow: SOURCE -> this.level
        request = formula((50 L - this.level) / (5 h))

tank:
    water: L = 0 L in [0 L,]
    flow fill: SOURCE -> this.water
        request = formula(other.level / (10 h))
        capacity = formula(other.level / (10 h))
    flow drain: this.water -> SINK
        request = 3 L/h
        capacity = 3 L/h
"""


def test_a_stock_leaves_its_bound_when_its_inflow_passes_its_outflow():
    """The fill is 5 (1 - e^(-t/5)) L/h. The tank stays empty, with drain = fill, until the fill
    passes 3 L/h at t* = 5 ln 2.5 h. Then water = 2 (t - t*) + 25 e^(-t/5) - 10 L. The run is on
    Component. No model that package V3 tried runs the body of `RateGuard._order`."""
    model, record = ran(RELEASE, forced='component')
    assert method(model, 'tank.fill', 'component') == ('component', True)
    released = 5 * math.log(2.5)

    def water(t):
        return 0 if t <= released else 2 * (t - released) + 25 * math.exp(-t / 5) - 10

    times = [2, 4, 6, 8, 12]
    check(model, record, 'tank.water', times, [water(t) for t in times])
    check(model, record, 'tank.drain.actual_rate', [2, 6], [5 * (1 - math.exp(-2 / 5)), 3])


# --- The refusals of the plan (timeline/plan.py) that a model can reach ---------------------------

LEFT_OUT = {
    'formula': """\
a:
    flow pipe: tank.water -> SINK
        request = 3 L/h

m:
    seen = formula(a.pipe.capacity)
""",
    'stage': """\
a:
    flow pipe: tank.water -> SINK
        request = 3 L/h

ops:
    kept: L/h = 0 L/h
    look = event():
        after 1 h:
            this.kept = a.pipe.capacity

ops.look.start()
""",
    'endpoint': """\
a:
    flow pipe: tank.water -> SINK
    seen = formula(tank.water.outflow.capacity)
""",
}


@pytest.mark.parametrize('body', list(LEFT_OUT.values()), ids=list(LEFT_OUT))
def test_a_model_that_reads_a_capacity_left_out(body):
    """A formula or a stage reads a capacity that the model leaves out (audit 3.6). The compiler refuses
    the model, or the run ends with a recorded failure that names its kind: no exception leaves `run()`."""
    text = 'scenario "A capacity left out"\n    horizon 4 h\n\ntank:\n    water: L = 10 L in [0 L,]\n'
    try:
        model = compiled(text + '        outflow.request = 2 L/h\n\n' + body)
    except LanguageError:
        return
    record = run(model.program, model.configuration)
    assert record.failure is not None
    assert record.failure.detail('kind')


# --- The closed form by a matrix exponential: continuous/kernels.py (MatrixExponential) -----------

EXCHANGE = """\
scenario "A ring of three tanks and a chain of three tanks"
    horizon 10 h

a:
    marker: L = 0 L
    look = event():
        after 3 h:
            this.marker = 1 L
    water: L = 10 L in [0 L,]
    flow ahead: this.water -> b.water
        request = formula(this.water / (2 h))

b:
    water: L = 0 L in [0 L,]
    flow ahead: this.water -> c.water
        request = formula(this.water / (5 h))

c:
    water: L = 0 L in [0 L,]
    flow ahead: this.water -> a.water
        request = formula(this.water / (3 h))

p:
    water: L = 10 L in [0 L,]
    flow feed: SOURCE -> this.water
        request = 2 L/h
    flow ahead: this.water -> q.water
        request = formula(this.water / (2 h))

q:
    water: L = 0 L in [0 L,]
    flow ahead: this.water -> r.water
        request = formula(this.water / (5 h))

r:
    water: L = 0 L in [0 L,]
    flow drain: this.water -> SINK
        request = formula(this.water / (3 h))

a.look.start()
"""
# y' = A y + c for each set, in L and h, from the levels at 0 h.
RING = [[-1 / 2, 0, 1 / 3], [1 / 2, -1 / 5, 0], [0, 1 / 5, -1 / 3]], [0, 0, 0], [10, 0, 0]
CHAIN = [[-1 / 2, 0, 0], [1 / 2, -1 / 5, 0], [0, 1 / 5, -1 / 3]], [2, 0, 0], [10, 0, 0]


def exchanged(system, t):
    """The levels at t of y' = A y + c: the matrix exponential of [[A, c], [0, 0]] t, by mpmath."""
    matrix, constant, start = system
    with mpmath.workdps(30):
        block = mpmath.zeros(4, 4)
        for i in range(3):
            for k in range(3):
                block[i, k] = mpmath.mpf(matrix[i][k])
            block[i, 3] = mpmath.mpf(constant[i])
        found = mpmath.expm(block * t) * mpmath.matrix([*start, 1])
        return [float(found[i]) for i in range(3)]


def check_exchange(model, record):
    times = [1, 5, 10]
    for names, system in (('abc', RING), ('pqr', CHAIN)):
        levels = [exchanged(system, t) for t in times]
        for k, name in enumerate(names):
            check(model, record, f'{name}.water', times, [level[k] for level in levels])


def test_linear_exchanges_in_closed_form():
    """Component runs both sets. Each rate is linear in the levels, so a matrix exponential gives each
    segment."""
    model, record = ran(EXCHANGE, forced='component')
    assert method(model, 'a.ahead', 'component') == ('component', True)
    assert method(model, 'p.ahead', 'component') == ('component', True)
    check_exchange(model, record)


# --- A set that reads the rates of another set: ways.py:555-603 ---------------------------------

FOLLOW = """\
scenario "Sets that read the rate of another set"
    horizon 10 h

first:
    water: L = 10 L in [0 L,]
    flow drain: this.water -> SINK
        request = formula(this.water / (10 h))

second:
    water: L = 0 L in [0 L,]
    flow follow: SOURCE -> this.water
        request = formula(first.drain.actual_rate)

meter:
    flow echo: SOURCE -> SINK
        request = formula(2 * first.drain.actual_rate)
        capacity = 100 L/h
"""


def test_sets_that_read_the_rate_of_another_set():
    """first.water = 10 e^(-t/10) L drains at e^(-t/10) L/h. second fills at that rate, and the meter
    carries twice that rate."""
    model, record = ran(FOLLOW)
    times = [0, 1, 5, 10]
    check(model, record, 'first.water', times, [decay(10, 10)(t) for t in times])
    check(model, record, 'second.water', times, [10 - decay(10, 10)(t) for t in times])
    check(model, record, 'second.follow.actual_rate', times, [decay(1, 10)(t) for t in times])
    check(model, record, 'meter.echo.actual_rate', times, [decay(2, 10)(t) for t in times])


FOLLOWING_SOLVER = """\
scenario "A solver whose flow asks the rate of a set that moves"
    horizon 10 h

first:
    water: L = 10 L in [0 L,]
    flow drain: this.water -> SINK
        request = formula(this.water / (10 h))

east:
    stored: L = 0 L in [0 L,]
    flow take: SOURCE -> this.stored
        request = formula(first.drain.actual_rate)

west:
    stored: L = 0 L in [0 L,]
    flow take: SOURCE -> this.stored
        request = 5 L/h

provider:
    limit: L/h = 4 L/h
    sharing = solver:
        inputs:
            limit = this.limit
            one = east.take
            two = west.take
        solve_for:
            one.actual_rate
            two.actual_rate
        constraints:
            one.actual_rate + two.actual_rate <= limit
"""


@xfail('audit 6.7, found by package V3; package L2')
def test_a_solver_whose_flow_asks_the_rate_of_a_set_that_moves():
    """A request can read the rate of another set (docs/language/flows-and-solvers.md). Today the run
    stops at 0 h: the engine runs no declared solver that follows a set that moves. With
    r = e^(-t/10), fair sharing of 4 L/h serves both requests by one fraction 4 / (5 + r): east gets
    4r / (5 + r) L/h, so east.stored = 40 ln(6 / (5 + r)) L, and west.stored = 4t L - east.stored."""
    model, record = ran(FOLLOWING_SOLVER)
    times = [1, 5, 10]
    east = [40 * math.log(6 / (5 + math.exp(-t / 10))) for t in times]
    check(model, record, 'east.stored', times, east)
    check(model, record, 'west.stored', times, [4 * t - e for t, e in zip(times, east)])


# --- Local trials of Sparse and their prediction: sparse.py:1534-1551, occurrences.py:381-477,
# --- ways.py:301-356 ------------------------------------------------------------------------------

HOURLY = """\
scenario "A smooth set beside a set that a stage changes each hour"
    horizon 10 h

slow:
    water: L = 100 L in [0 L,]
    flow first: this.water -> SINK
        request = formula(this.water / (20 h))
    flow second: this.water -> SINK
        request = formula(this.water / (20 h))

fast:
    level: L = 0 L in [0 L,]
    rate: L/h = 1 L/h
    flow fill: SOURCE -> this.level
        request = formula(this.rate)
    tick = event():
        after 1 h:
            this.rate += 1 L/h
            this.tick.start()

fast.tick.start()
"""


def fast_level(t):
    """The level of `fast` at t: its rate is k L/h in hour k."""
    whole = math.floor(t)
    return whole * (whole + 1) / 2 + (whole + 1) * (t - whole)


def test_a_smooth_set_steps_past_the_stages_of_another_set():
    """The stage of each hour writes only fast.rate, so the prediction leaves the deadline of slow at
    the horizon, and Sparse tries steps past the hours (its local trials). slow.water =
    100 e^(-t/10) L."""
    model, record = ran(HOURLY, forced='sparse')
    assert method(model, 'slow.first', 'sparse') == ('sparse', True)
    times = [1, 5, 10]
    check(model, record, 'slow.water', times, [decay(100, 10)(t) for t in times])
    times = [1, 2, 3, 4.5, 10]
    check(model, record, 'fast.level', times, [fast_level(t) for t in times], EXACT)
    check(model, record, 'fast.rate', [0.5, 1.5, 9.5], [1, 2, 10], EXACT)


# --- Resume from saved state; the budget of pieces; edited runs in the store ----------------------


def test_a_run_resumed_from_its_saved_state_is_the_run_that_never_stopped():
    """The stage of a.look stops the run at 3 h. The run made again from the saved state of the
    checkpoint, after `dumps` and `loads`, gives the record of the run that never stopped, bit for
    bit, and the closed forms of both sets."""
    model = compiled(EXCHANGE)
    straight = run(model.program, model.configuration)
    found = Run(Plan.of(model.program, model.configuration), (Breakpoint('a.look.step[0]'),)).run()
    assert isinstance(found, Checkpoint)
    assert found.stop.t == 3
    resumed = resume(model.program, loads(dumps(found)))
    assert resumed == straight
    check_exchange(model, resumed)


@pytest.mark.parametrize('budget', [3, 5, 8])
def test_a_record_ends_where_its_budget_of_pieces_ends(budget):
    """fast.level has one piece in each hour. The record ends at the last whole hour whose pieces fit
    the budget, with a failure that names the budget. Each value before that end is right, and each
    read at the end or later is unavailable. A stock can have one more point at the end of a record
    (program/record.py, "The budget"), so the end is at budget - 1 h or budget h."""
    model = compiled(HOURLY)
    request = Request(10, everything=False, keys=(Key('fast', ('level',)),), pieces=budget)
    record = run(model.program, Configuration(request))
    assert record.failure is not None
    assert record.failure.detail('budget') == budget
    assert record.end in (budget - 1, budget)
    before = [t + 0.5 for t in range(int(record.end))]
    check(model, record, 'fast.level', before, [fast_level(t) for t in before], EXACT)
    after = values(model.program, record, 'fast.level', [record.end, record.end + 0.5])
    assert all(isinstance(value, Unavailable) for value in after)


EDITED = """\
scenario "A fill whose rate a session edits"
    horizon 8 h

tank:
    level: L = 0 L in [0 L,]
    rate: L/h = 1 L/h
    marker: L = 0 L
    flow fill: SOURCE -> this.level
        request = formula(this.rate)
    look = event():
        after 4 h:
            this.marker = 1 L

tank.look.start()
"""


def test_an_edited_run_through_the_store(tmp_path):
    """A session stops before the stage at 4 h and sets the rate to 3 L/h. The store runs the log of
    the session once, and keeps its record: the second request reads it. level = t L to 4 h, then
    4 + 3 (t - 4) L."""
    model = compiled(EDITED)
    session = Session(model.program, model.configuration, (Breakpoint('tank.look.step[0]'),))
    assert session.advance().stop.t == 4
    session.edit('tank.rate', 3)
    assert session.advance() is None
    with store.use(tmp_path):
        first, wrote = on_disk(tmp_path, lambda: store.run(model.program, model.configuration, session.log))
        second, read = on_disk(tmp_path, lambda: store.run(model.program, model.configuration, session.log))
    assert wrote == {'read': 0, 'written': 1} and read == {'read': 1, 'written': 0}
    assert first == second == session.record
    check(model, second, 'tank.level', [2, 4, 6, 8], [2, 4, 10, 16], EXACT)


# --- napkin.dynamics -----------------------------------------------------------------------------

GROWTH = """\
scenario "Logistic growth beside a chain of tanks"
    horizon 10 h

pop:
    x: L = 0.1 L in [0 L,]
    flow born: SOURCE -> this.x
        request = formula(this.x / (5 h))
    flow die: this.x -> SINK
        request = formula(this.x * this.x / (10 L) / (5 h))

p:
    water: L = 10 L in [0 L,]
    flow feed: SOURCE -> this.water
        request = 2 L/h
    flow ahead: this.water -> q.water
        request = formula(this.water / (2 h))

q:
    water: L = 0 L in [0 L,]
    flow ahead: this.water -> r.water
        request = formula(this.water / (5 h))

r:
    water: L = 0 L in [0 L,]
    flow drain: this.water -> SINK
        request = formula(this.water / (3 h))
"""


def test_the_field_and_the_equilibria_of_a_model():
    """x' = x (10 - x) / 50 has its equilibria at 0 L, unstable with eigenvalue 1/5, and at 10 L,
    stable with eigenvalue -1/5. The chain rests at p, q, r = 4, 10, 6 L, with eigenvalues -1/2, -1/5
    and -1/3."""
    model = compiled(GROWTH)
    field = vector_field(model.program, model.configuration)
    assert field.names == ('pop.x', 'p.water', 'q.water', 'r.water')
    assert field(np.array([5.0, 4.0, 5.0, 3.0]), 0.0) == pytest.approx([0.5, 0, 1, 0], abs=1e-12)
    found = equilibria(field, box={'pop.x': (0.0, 20.0)})
    assert [item.stability for item in found] == [SADDLE, STABLE]
    chain = [-1 / 2, -1 / 3, -1 / 5]
    for item, x, growth in zip(found, (0, 10), (1 / 5, -1 / 5)):
        assert item.state == pytest.approx([x, 4, 10, 6], abs=1e-6)
        assert sorted(item.eigenvalues.real) == pytest.approx(sorted([*chain, growth]), abs=1e-6)


# --- The artifact file of a program: program/artifact.py:257-360, canonical.py:126-253 ------------


@pytest.mark.parametrize(
    ('text', 'tables'),
    [(SHORTFALL_FIRST, None), (TABLES, {'pumps.csv': PUMPS, 'readings.csv': READINGS}), (ENDPOINTS, None)],
    ids=['solver', 'tables', 'endpoints'],
)
def test_a_program_written_to_its_file_and_read_again_runs_the_same(tmp_path, text, tables):
    """The file of a program holds its canonical bytes and its side table. The program read from the
    file is the program, and its run gives the same record, bit for bit."""
    model = compiled(text, tables)
    path = tmp_path / 'model.napkin'
    model.artifact().save(path)
    loaded = artifact.load(path)
    assert loaded.program == model.program
    assert loaded.table == model.table
    assert loaded.digest == model.artifact().digest
    assert run(loaded.program, model.configuration) == run(model.program, model.configuration)
