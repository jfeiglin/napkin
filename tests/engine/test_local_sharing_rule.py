"""Local sharing at the moments of a run, against the oracle (spec, "Local allocation", the routes,
the junctions and "Flows created during a run").

The rules, each from the spec:

- **The rates of an instant are those that hold after it.** "At that instant the rate becomes zero"
  (the tank of "Flows and algebraic solvers"), and the engine "follows the rate through the interval"
  (spec, "A rate can follow a moving quantity"). So a store on a bound is held there while its sharing
  keeps it there: where the rates found with it held move it off its bound, it is free just after, and
  its rates are those of local sharing with it free (where those would move it back past its bound,
  it stays held, as a declared solver's store does). So a run does not depend on where its moments
  fall: a stage that changes nothing that the network reads changes no rate.
- **A junction passes what it takes in.** At `[0, 0]` "total inflow equals total outflow", whatever
  meets it: a route, a flow with legs into a full store, a directed flow.
- **No answer is a failure where the flows settle.** Rule E gives the one fixed point of local
  sharing; a ring of stores that pass supply or room around can have more than one (any common rate
  that the ring holds), and whether it has depends on the levels of the stores and on the connections
  that can carry flow, which a setup and a stage can change. So the run stops by name where the flows
  settle with more than one answer there: after the setup, or at the moment it forms. So too where no
  rates hold just after a moment: held at its bound, a store's sharing moves it off, and free, back
  past it (docs/design/decisions.md, change 10: a run that cannot answer stops by name, never with a
  quietly different answer).
- **Every endpoint exists for the whole run.** "A stored quantity gains an `outflow` scope when it
  supplies a flow and an `inflow` scope when it receives one", with a request that "defaults to zero"
  and proportional sharing: a stage may give one that the model never configured an allocation or a
  request.

The rule test: small random networks of stores of every kind (stocked, empty, full, small and `[0, 0]`
junctions), with directed flows, routes between any two of them, flows with legs into full stores,
endpoints with capacities, requests and priorities or none at all, and an operator whose stages set
requests, capacities and allocations (at configured endpoints and at ones that nothing configured),
start an occurrence whose flow joins and later leaves, and write an unrelated value at times between
(a moment that changes nothing that the network reads); the setup now and then sets a store. Rates are
read only after a wait. The oracle (`tests/reference/`) runs the same program in exact fractions: both
runs fail at the same time and for the same reason, or both pass with the same values; straight, and
with a stop before the reading stage and an edit of a store, resumed in place and from the saved state.
The named cases below state each rule with numbers worked by hand. The solvers of the networks of
`test_claim_order` give the oracle searches of rule E that can take minutes: in the everyday tier, its
search has a smaller budget, and the deep tier gives it the whole search.
"""

from __future__ import annotations

import random
from fractions import Fraction

import pytest

from napkin.engine import read, run
from napkin.engine.timeline import Plan, Run, dumps, loads, resume
from napkin.program.build import (
    SINK,
    SOURCE,
    Builder,
    after,
    assign,
    endpoint,
    event,
    flow,
    formula,
    ifelse,
    legs,
    local,
    named,
    priority,
    proportional,
    q,
    route,
    solve_for,
    solver,
    start,
    t,
    this,
    value,
)
from napkin.program.checkpoint import Breakpoint, Checkpoint
from napkin.program.config import Configuration, Request
from napkin.program.record import Key
from tests.engine.test_claim_order import chosen
from tests.engine.test_claim_order import network as claim_network
from tests.engine.test_local_sharing import ORACLE_TOO_LARGE, large
from tests.reference import sharing as rule_e
from tests.reference.errors import NotCovered, RunFailed
from tests.reference.from_program import config_of, model_of, scale_at, value_at, values_at
from tests.reference.run import Run as Oracle

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}
HORIZON = 4
TIMES = [Fraction(k, 4) for k in range(4 * HORIZON + 1)]
STORES = {  # start, lower, upper
    'stocked': (6, 0, 100),
    'empty': (0, 0, 100),
    'full': (10, 0, 10),
    'junction': (0, 0, 0),
    'small': (2, 0, 8),
}
LOOK = 'ops.look.step[0]'  # the reading stage, where the runs with an edit stop
# Where local sharing has no answer, the oracle has none (`NotCovered`, which says why in its words,
# `UNCOVERED`) and the engine stops by the kind of its rule: more than one fixed point of rule E
# (`sharing_undetermined`), a request where a route meets (`sharing_undefined`; the oracle's request with
# a reversible flow at that endpoint), and a store that no rates hold just after a moment (held, they
# move it off its bound; free, back past it: `chattering`).
NO_ANSWER = {'sharing_undetermined', 'sharing_undefined', 'chattering'}
UNCOVERED = ('local sharing: rule E has', 'reversible flow at that', 'switch back and forth at its bound')
BEFORE_SETUP = 'is read before'  # the oracle's words: a result has no value until the setup commits
# The most regimes of one search of rule E of the oracle (`rule_e.BUDGET`) for the solvers of the
# everyday tier. The oracle tries about 1,600 regimes a second, and the solvers of some networks need
# far more: seed 17 with routes, 20 searches of 37,000 to 48,000 regimes each, about 470 s in all.
EVERYDAY_REGIMES = 2_000


def rate(number):
    return None if number is None else q(number, 'L/h')


def network(seed):
    """A random program (see the module): stores `s<k>.water`, flows `f<k>.pipe`, routes `r<k>.link`,
    a flow with legs `g0.restore`, and the operator `ops`. Gives the program, the keys to compare, and
    an edit of a store (its key and a level within its bounds)."""
    rng = random.Random(seed)
    count = rng.randint(2, 4)
    kinds = [rng.choice(list(STORES)) for _ in range(count)]
    ends = list(range(count))
    full = [s for s in ends if kinds[s] == 'full'] or ends

    def directed(into=None):
        source = rng.choice([None, *ends])
        sink = into if into is not None else rng.choice([None, *ends])
        if sink == source:
            sink = None
        if source is None and sink is None:
            sink = rng.choice(ends)
        return source, sink, rng.choice([0, Fraction(1, 2), 1, 2, 4]), rng.choice([None, None, 1, 2, 4])

    flows = [directed() for _ in range(rng.randint(1, 4))]
    links = []
    for _ in range(rng.choice([0, 1, 1, 2])):  # a route between any two stores, of any kind
        first, second = rng.sample(ends, 2)
        links.append((first, second, rng.choice([-2, -1, 0, 1, 2]), rng.choice([None, 1, 4])))
    restores = []
    if rng.random() < 0.4:  # a flow with legs, a leg into a full store more often than not
        into = rng.choice(full) if rng.random() < 0.7 else None
        restores.append([directed(into), directed()])
    incident = {(s, side): [] for s in ends for side in ('outflow', 'inflow')}
    routed = set()  # the endpoints that a route meets: a request there has no answer

    def meets(source, sink, path):
        if source is not None:
            incident[(source, 'outflow')].append(path)
        if sink is not None:
            incident[(sink, 'inflow')].append(path)

    for k, (source, sink, _, _) in enumerate(flows):
        meets(source, sink, named(f'f{k}').pipe)
    for k, (first, second, _, _) in enumerate(links):
        meets(first, second, named(f'r{k}').link.forward)
        meets(second, first, named(f'r{k}').link.backward)
        routed |= {(first, 'outflow'), (first, 'inflow'), (second, 'outflow'), (second, 'inflow')}
    for k, pair in enumerate(restores):
        for name, (source, sink, _, _) in zip('ab', pair):
            meets(source, sink, getattr(named(f'g{k}').restore, name))
    delivered = rng.choice(ends)  # the store that the tap of an occurrence of `deliver` drains
    b = Builder(UNITS)
    for s, kind in enumerate(kinds):
        level, lower, upper = STORES[kind]
        settings = {}
        for side in ('outflow', 'inflow'):
            # Some endpoints are configured; the others exist all the same, and a stage may set them.
            if rng.random() < 0.35:
                mine = incident[(s, side)]
                allocation = proportional()
                if len(mine) >= 2 and rng.random() < 0.6:
                    allocation = priority(*rng.sample(mine, rng.randint(1, len(mine))))
                request = None if (s, side) in routed else rng.choice([None, None, q(1, 'L/h'), q(3, 'L/h')])
                capacity = rng.choice([None, q(1, 'L/h'), q(3, 'L/h')])
                settings[side] = endpoint(capacity=capacity, request=request, allocation=allocation)
        b.entity(f's{s}', value('water', 'L', level, lower=lower, upper=upper, **settings))

    def end(s, outside):
        return outside if s is None else named(f's{s}').water

    for k, (source, sink, request, capacity) in enumerate(flows):
        unit = 'L/h' if source is None and sink is None else ''
        made = flow(
            'pipe',
            end(source, SOURCE),
            end(sink, SINK),
            request=rate(request),
            capacity=rate(capacity),
            unit=unit,
        )
        b.entity(f'f{k}', made)
    for k, (first, second, request, capacity) in enumerate(links):
        made = route(
            'link', end(first, None), end(second, None), request=rate(request), capacity=rate(capacity)
        )
        b.entity(f'r{k}', made)
    for k, pair in enumerate(restores):
        parts = [
            flow(name, end(source, SOURCE), end(sink, SINK), request=rate(request), capacity=rate(capacity))
            for name, (source, sink, request, capacity) in zip('ab', pair)
        ]
        b.entity(f'g{k}', legs('restore', *parts))

    # What a stage changes: requests, capacities, allocations (also at endpoints that nothing
    # configured), and now and then a store, or a start of `deliver`.
    changes = []
    for k, (_, _, _, capacity) in enumerate(flows):
        changes.append(assign(named(f'f{k}').pipe.request, rate(rng.choice([0, 1, 3]))))
        if capacity is not None:
            changes.append(assign(named(f'f{k}').pipe.capacity, rate(rng.choice([0, Fraction(1, 2), 2]))))
    for k in range(len(links)):
        changes.append(assign(named(f'r{k}').link.request, rate(rng.choice([-2, -1, 1, 2]))))
    for k in range(len(restores)):
        changes.append(assign(named(f'g{k}').restore.b.request, rate(rng.choice([0, 1, 3]))))
    for s in ends:
        for side in ('outflow', 'inflow'):
            mine = incident[(s, side)]
            if mine:
                chosen = (
                    priority(*rng.sample(mine, rng.randint(1, len(mine))))
                    if rng.random() < 0.7
                    else proportional()
                )
                changes.append(assign(getattr(named(f's{s}').water, side).allocation, chosen))
        if (s, 'outflow') not in routed and incident[(s, 'outflow')] and rng.random() < 0.3:
            changes.append(assign(named(f's{s}').water.outflow.request, rate(rng.choice([1, 2]))))
    if rng.random() < 0.3:
        s = rng.choice(ends)
        _, lower, upper = STORES[kinds[s]]
        changes.append(assign(named(f's{s}').water, q(rng.choice([lower, upper]), 'L')))
    changes.append(start(this.deliver))

    # What a stage reads after a wait: rates of flows, of a route and of the endpoints.
    reads = [named(f'f{k}').pipe.actual_rate for k in range(len(flows))]
    reads += [named(f'r{k}').link.actual_rate for k in range(len(links))]
    reads += [named(f'g{k}').restore.served_fraction for k in range(len(restores))]
    first = rng.choice([1, 2])
    second = rng.choice([Fraction(1, 2), 1])
    tap = flow('tap', named(f's{delivered}').water, SINK, request=rate(rng.choice([1, 2])))
    picked = rng.sample(reads, min(2, len(reads)))
    looked = [assign(getattr(this, f'seen{k}'), path) for k, path in enumerate(picked)]
    # Each seen value has the unit of what it keeps: a rate in L/h, or a served fraction.
    fractions = reads[len(flows) + len(links) :]
    seen = [('' if any(path is each for each in fractions) else 'L/h') for path in picked] + ['', '']
    b.entity(
        'ops',
        value('mark', '', 0),
        value('seen0', seen[0], -1),
        value('seen1', seen[1], -1),
        event(
            'change',
            after(q(first, 'h'), *rng.sample(changes, rng.randint(1, 2))),
            after(q(second, 'h'), *rng.sample(changes, rng.randint(1, 2))),
        ),
        # A moment that changes nothing that the network reads, at a time between the changes.
        event(
            'quiet',
            after(q(rng.choice([Fraction(1, 2), Fraction(3, 2), Fraction(5, 2)]), 'h'), assign(this.mark, 1)),
        ),
        event('look', after(q(Fraction(15, 4), 'h'), *looked)),
        event('deliver', tap, after(q(rng.choice([1, 2]), 'h'))),
    )
    setup = [start(named('ops').change), start(named('ops').look)]
    if rng.random() < 0.5:
        setup.append(start(named('ops').quiet))
    if rng.random() < 0.2:
        setup.append(start(named('ops').deliver))
    if rng.random() < 0.3:  # the setup sets a store, which can make or break a ring
        s = rng.choice(ends)
        _, lower, upper = STORES[kinds[s]]
        setup.append(
            assign(named(f's{s}').water, q(rng.choice([lower, Fraction(lower + upper, 2), upper]), 'L'))
        )
    rng.shuffle(setup)
    b.setup(*setup)
    keys = [Key(f's{s}', ('water',)) for s in ends] + [Key('ops', (f'seen{k}',)) for k in range(len(picked))]
    edited = rng.choice(ends)
    _, lower, upper = STORES[kinds[edited]]
    return b.finish(), keys, (Key(f's{edited}', ('water',)), rng.choice([lower, upper]))


def oracle_of(program, configuration, stops):
    """The oracle's run of a program: (the run, its failure or None, and the time of a `NotCovered`
    or None), with each stop of `stops` made as in `from_program.run_of`."""
    made = Oracle(model_of(program), config_of(program, configuration))
    made.breakpoints = [(origin, None) for origin, _ in stops]
    try:
        made.run()
        for origin, edits in stops:
            if made.paused is None:
                raise RunFailed(f'the run never stops at {origin}')
            made.breakpoints.remove((origin, None))
            for key, number in edits:
                made.edit(key.owner, key.steps[0], Fraction(number) * scale_at(program, key))
            made.resume()
    except NotCovered as problem:
        return made, problem, made.view.t
    except RunFailed as problem:
        return made, problem, None
    return made, None, None


def engine_records(program, configuration, edit):
    """The engine's records: straight through, or with `edit` made at a stop before the reading stage,
    resumed in place and from the checkpoint's saved state (what a fresh process loads)."""
    if edit is None:
        return [run(program, configuration)]
    made = Run(Plan.of(program, configuration), (Breakpoint(LOOK),))
    found = made.run()
    if not isinstance(found, Checkpoint):
        return [found]
    edited = made.edit(*edit)
    return [made.resume(), resume(program, loads(dumps(edited)))]


def compare(seed, edit=False, method=None):
    program, keys, change = network(seed)
    configuration = Configuration(Request(HORIZON), method=method)
    oracle, failed, uncovered = oracle_of(program, configuration, [(LOOK, [change])] if edit else [])
    if uncovered is None and isinstance(failed, NotCovered):
        return
    exact = None
    for record in engine_records(program, configuration, change if edit else None):
        kind = None if record.failure is None else record.failure.detail('kind')
        if uncovered is not None:
            # No answer: the engine stops at the same time by the kind of its rule, or notes a part too
            # large for its exact search there, which takes the state that its sweeps reach; what the
            # oracle cannot settle for want of a method (anything else) is not compared.
            if not any(reason in str(failed) for reason in UNCOVERED):
                return
            if kind is None:
                assert large(record, uncovered), (seed, str(failed))
            else:
                message = record.failure.detail('message')
                assert kind in NO_ANSWER, (seed, message)
                assert record.failure.t == pytest.approx(float(uncovered)), (seed, str(failed), message)
            horizon = uncovered
        elif failed is not None:
            assert kind is not None, (seed, str(failed))
            message = record.failure.detail('message')
            assert record.failure.t == pytest.approx(float(oracle.view.t)), (seed, str(failed), message)
            assert (kind == 'read_too_early') == (BEFORE_SETUP in str(failed)), (seed, str(failed), message)
            if kind == 'read_too_early':
                assert oracle.view.t == 0, (seed, message)
            horizon = oracle.view.t
        else:
            assert kind is None, (seed, record.failure.detail('message'))
            horizon = Fraction(HORIZON + 1)
        times = [time for time in TIMES if time < horizon]
        if exact is None:
            exact = values_at(oracle, program, keys, times)
        rows = read(record, program, keys, list(map(float, times)))
        for key, row in zip(keys, rows, strict=True):
            for time, number, expected in zip(times, row.values, exact[key], strict=True):
                assert number == pytest.approx(float(expected), rel=1e-9, abs=1e-9), (
                    seed,
                    str(key),
                    float(time),
                )


@pytest.mark.parametrize('seed', range(150))
def test_local_sharing_at_every_moment_is_the_oracles(seed):
    compare(seed)


@pytest.mark.parametrize('seed', range(150))
def test_an_edit_at_a_stop_before_a_read_shares_as_the_oracle_does(seed):
    compare(seed, edit=True)


@pytest.mark.deep
@pytest.mark.parametrize('seed', range(150, 1650))
def test_more_networks_share_at_every_moment_as_the_oracle_does(seed):
    compare(seed)
    compare(seed, edit=True)


# ---- the named cases, worked by hand -----------------------------------------------------------------


def both(program, key, times, horizon=HORIZON, stops=()):
    """The values at a key at `times` of the engine's run and of the oracle's, and their failures."""
    configuration = Configuration(Request(horizon))
    record = run(program, configuration)
    oracle, failed, _ = oracle_of(program, configuration, stops)
    engine = (
        None if record.failure else list(read(record, program, [key], [float(x) for x in times])[0].values)
    )
    exact = None if failed else [float(value_at(oracle, program, key, Fraction(x))) for x in times]
    return engine, exact, record.failure and record.failure.detail('message'), failed


def route_against_its_request(stage=None):
    """`s0` full at 10 L of [0, 10], fed 1/2 L/h from outside; a route s0 <-> s1 that asks 2 L/h from
    s1 to s0, of capacity 1 L/h; `s1` empty, of [0, 100]; and a stage at 2 h, or none."""
    b = Builder(UNITS)
    feed = flow('feed', SOURCE, this.water, request=q(Fraction(1, 2), 'L/h'), capacity=q(4, 'L/h'))
    b.entity('s0', value('water', 'L', 10, lower=0, upper=10), feed)
    b.entity('s1', value('water', 'L', 0, lower=0, upper=100))
    link = route('link', named('s0').water, named('s1').water, request=q(-2, 'L/h'), capacity=q(1, 'L/h'))
    b.entity('r0', link)
    b.entity('ops', value('mark', '', 0), *([event('look', after(q(2, 'h'), stage))] if stage else []))
    if stage:
        b.setup(start(named('ops').look))
    return b.finish()


@pytest.mark.parametrize(
    'stage', [None, assign(named('ops').mark, 1), assign(named('r0').link.capacity, q(1, 'L/h'))]
)
def test_a_route_against_its_request_out_of_a_full_store_carries_what_holds_just_after(stage):
    """The route's claim, 2 L/h from s1 to s0, is served at no state: s0 is full, and the only room
    in it is what the route itself takes out. A fulfilled fraction counts from zero (spec, "Selection
    order": "A positive request measures its fulfilled fraction up to 100%"; the backward leg
    "exposes the positive part of its negation"), so going forward the route's fraction is zero, not
    below, and it may carry against its request to make room for the feed ("An edge may carry more
    than its own request to meet another request"): the feed is served in full, 1/2 L/h, from the
    start, and s1 fills at 1/2 L/h, whatever stage falls at 2 h: 1/2 L at 1 h, 1.25 L at 2.5 h, 2 L
    at 4 h. (Before, the route's fraction was its signed rate over its request, below zero going
    forward: the oracle stopped both at its next moment, the engine at its own.)"""
    program = route_against_its_request(stage)
    engine, exact, failure, failed = both(program, Key('s1', ('water',)), [1, Fraction(5, 2), 4])
    assert failure is None and failed is None
    assert engine == pytest.approx([0.5, 1.25, 2.0], rel=1e-12) and exact == [0.5, 1.25, 2.0]
    engine, exact, _, _ = both(program, Key('r0', ('link', 'actual_rate')), [0, 1, 3])
    assert engine == pytest.approx([0.5, 0.5, 0.5], rel=1e-12) and exact == [0.5, 0.5, 0.5]


def fed(test):
    """A store from 0 L, unbounded above, fed from outside at 1 L/h while `test` holds, else 3 L/h."""
    b = Builder(UNITS)
    request = formula(ifelse(test, q(1, 'L/h'), q(3, 'L/h')))
    b.entity('s0', value('water', 'L', 0, lower=0), flow('feed', SOURCE, this.water, request=request))
    return b.finish()


@pytest.mark.parametrize(
    'test, expected',
    [
        (t <= q(2, 'h'), [1, 2, 5, 8]),  # closed at 2 h, false just after: 3 L/h from 2 h
        (t >= q(2, 'h'), [3, 6, 7, 8]),  # true at 2 h and after: 1 L/h from 2 h
        (this.water <= q(2, 'L'), [1, 2, 5, 8]),  # the store crosses 2 L at 2 h, rising
    ],
)
def test_the_rate_after_a_moment_is_that_of_the_state_just_after_it(test, expected):
    """A comparison at the closed side of its switch at a moment holds there, and not just after: the
    rate over the interval after the moment is the one of the state just after it. So the store gains
    1 L/h to 2 L at 2 h, then 3 L/h: 5 L at 3 h and 8 L at 4 h (the oracle carried the 1 L/h of the
    instant on, 3 L and 4 L)."""
    engine, exact, failure, failed = both(fed(test), Key('s0', ('water',)), [1, 2, 3, 4])
    assert failure is None and failed is None
    assert engine == pytest.approx(expected, rel=1e-9) and exact == expected


def test_withdrawn_junction_request_publishes_zero_while_other_flows_share():
    """Seed 1094. At 1 h the only pipe supplying a zero-volume junction withdraws its request.
    The tank's 1 L/h outflow capacity is divided among requests of 1, 2, 1 and 1/2 L/h.
    Each gets 2/9 of its request. The junction gets zero and its outlets carry zero."""
    program, _, _ = network(1094)
    configuration = Configuration(Request(HORIZON))
    record = run(program, configuration)
    oracle, failure, uncovered = oracle_of(program, configuration, ())
    assert record.failure is None and failure is None and uncovered is None
    at = Fraction(3, 2)
    for key, expected in (
        (Key('f1', ('pipe', 'actual_rate')), 0),
        (Key('s2', ('water',)), 0),
        (Key('f2', ('pipe', 'actual_rate')), 0),
        (Key('r0', ('link', 'actual_rate')), 0),
        (Key('f0', ('pipe', 'actual_rate')), Fraction(4, 9)),
        (Key('f3', ('pipe', 'actual_rate')), Fraction(2, 9)),
        (Key('g0', ('restore', 'a', 'actual_rate')), Fraction(1, 9)),
    ):
        actual = read(record, program, [key], [float(at)])[0].values[0]
        assert actual == pytest.approx(float(expected), rel=1e-12, abs=0)
        assert value_at(oracle, program, key, at) == expected


def test_a_junction_between_a_route_and_legs_into_a_full_store_passes_what_it_takes_in():
    """`j` at [0, 0] meets one route, to the full store `f`: what flows in is what flows out, so the
    route carries exactly zero. The legs draw from the empty store `e`, which nothing feeds: their
    fraction is zero. `f` passes the room of its outflow `out` (4 L/h at most) to the feeds `p1` and
    `p2`, in one tier with it: `out` serves its 2 L/h in full at 4 L/h, and p1 / 2 = p2 / 3 = 4/5, so
    8/5 and 12/5 L/h. (Before, the rounding of the engine's selection left the route at -1.4e-17 L/h,
    and the run stopped: "local sharing moves it past its bound at 0 h".)"""
    b = Builder(UNITS)
    b.entity('j', value('water', 'L', 0, lower=0, upper=0))
    b.entity('f', value('water', 'L', 10, lower=0, upper=10))
    b.entity('e', value('water', 'L', 0, lower=0, upper=100))
    b.entity(
        'r0', route('link', named('j').water, named('f').water, request=q(-2, 'L/h'), capacity=q(3, 'L/h'))
    )
    first = flow('a', named('e').water, named('f').water, request=q(Fraction(1, 3), 'L/h'))
    second = flow('b', named('f').water, SINK, request=q(1, 'L/h'), capacity=q(2, 'L/h'))
    b.entity('g0', legs('restore', first, second))
    b.entity('out', flow('pipe', named('f').water, SINK, request=q(2, 'L/h'), capacity=q(4, 'L/h')))
    b.entity('p1', flow('pipe', SOURCE, named('f').water, request=q(2, 'L/h')))
    b.entity('p2', flow('pipe', SOURCE, named('f').water, request=q(3, 'L/h'), capacity=q(4, 'L/h')))
    program = b.finish()
    for key, expected in (
        (Key('r0', ('link', 'actual_rate')), 0),
        (Key('g0', ('restore', 'served_fraction')), 0),
        (Key('out', ('pipe', 'actual_rate')), 4),
        (Key('p1', ('pipe', 'actual_rate')), Fraction(8, 5)),
        (Key('p2', ('pipe', 'actual_rate')), Fraction(12, 5)),
        (Key('j', ('water',)), 0),
        (Key('f', ('water',)), 10),
    ):
        engine, exact, failure, failed = both(program, key, [0, 1, 3], horizon=3)
        assert failure is None and failed is None
        assert engine == pytest.approx([float(expected)] * 3, rel=1e-12, abs=1e-15)
        assert exact == [float(expected)] * 3


def ring(setup=()):
    """Two stores empty at 0 L of [0, 10] that feed each other at 1 L/h, the second also out at
    1/4 L/h: a ring of stores at their lower bound, which passes on only what it holds."""
    b = Builder(UNITS)
    b.entity(
        's0',
        value('water', 'L', 0, lower=0, upper=10),
        flow('pipe', this.water, named('s1').water, request=q(1, 'L/h')),
    )
    back = flow('pipe', this.water, named('s0').water, request=q(1, 'L/h'))
    out = flow('out', this.water, SINK, request=q(Fraction(1, 4), 'L/h'))
    b.entity('s1', value('water', 'L', 0, lower=0, upper=10), back, out)
    b.entity('ops', value('mark', '', 0))
    b.setup(assign(named('ops').mark, 1), *setup)
    return b.finish()


def test_a_setup_that_breaks_a_ring_runs_and_a_ring_that_leaks_carries_nothing():
    """With s0 at 5 L from the setup there is no ring: s1, at its lower bound, passes on what s0
    sends, and its two outflows ask 5/4 L/h, which the pipe from s0, of no capacity, carries in full
    (a request is soft): s0 loses 5/4 L/h and gains 1 L/h back, 5 - t/4 L. Without, the two empty
    stores pass on what flows in, and s1 shares what s0 sends between the pipe back (4/5) and the
    outflow (1/5): rule E has one fixed point, where nothing flows, so both stores stay empty, also on
    resume from a stop at the first statement of the setup. (Under rule T the ring stopped the run.)"""
    program = ring([assign(named('s0').water, q(5, 'L'))])
    engine, exact, failure, failed = both(program, Key('s0', ('water',)), [0, 1, 2, 4])
    assert failure is None and failed is None
    assert engine == pytest.approx([5, 4.75, 4.5, 4], rel=1e-12) and exact == [5, 4.75, 4.5, 4]
    program = ring()
    engine, exact, failure, failed = both(program, Key('s1', ('water',)), [0, 1, 2, 4])
    assert failure is None and failed is None
    assert engine == [0, 0, 0, 0] and exact == [0, 0, 0, 0]
    made = Run(Plan.of(program, Configuration(Request(HORIZON))), (Breakpoint('setup[0]'),))
    stopped = made.run()
    assert isinstance(stopped, Checkpoint)
    for record in (made.resume(), resume(program, loads(dumps(stopped)))):
        assert record.failure is None
        (water,) = read(record, program, [Key('s0', ('water',))], [0.0, 4.0])
        assert list(water.values) == [0, 0]


def freed():
    """`s` holds 10 L of [0, 100] and drains 6 L/h. The route `r0` from `well` (50 L of [0, 100]) asks
    2 L/h into `s`, of capacity 4 L/h; the route `r1` asks 1 L/h from `s` into `tank`, full at 10 L of
    [0, 10], of capacity 4 L/h. The legs `g` draw 1 L/h from the junction `j` and 1/2 L/h from `s`:
    nothing feeds `j`, so they carry nothing. `ops.look` writes a mark at 15/4 h."""
    b = Builder(UNITS)
    drain = flow('drain', this.water, SINK, request=q(6, 'L/h'))
    b.entity('s', value('water', 'L', 10, lower=0, upper=100), drain)
    b.entity('well', value('water', 'L', 50, lower=0, upper=100))
    b.entity('tank', value('water', 'L', 10, lower=0, upper=10))
    b.entity('j', value('water', 'L', 0, lower=0, upper=0))
    to_s = route('link', named('s').water, named('well').water, request=q(-2, 'L/h'), capacity=q(4, 'L/h'))
    to_tank = route('link', named('tank').water, named('s').water, request=q(-1, 'L/h'), capacity=q(4, 'L/h'))
    b.entity('r0', to_s)
    b.entity('r1', to_tank)
    a = flow('a', named('j').water, SINK, request=q(1, 'L/h'))
    c = flow('b', named('s').water, SINK, request=q(Fraction(1, 2), 'L/h'))
    b.entity('g', legs('restore', a, c))
    b.entity('ops', value('mark', '', 0), event('look', after(q(Fraction(15, 4), 'h'), assign(this.mark, 1))))
    b.setup(start(named('ops').look))
    return b.finish()


def test_an_edit_shares_again_where_the_store_that_an_answer_freed_leaves_two_states():
    """`s` (`freed`) empties at 2.5 h: r0 brings 2 L/h and the drain takes 6. There rule E has one
    state with `tank` held full: the pull of `s` raises its inflows to the 6 L/h of the drain, r0 to
    2 + 2 and r1 to 0 + 2 L/h out of the tank, which leaves its bound; the full tank takes nothing
    that r1 would bring. With the tank free, rule E has a second state: r1 takes 4/7 L/h from `s` into
    the tank, the pull asks 7 L/h, and r0 at its capacity brings 4, which the empty face of `s` shares
    by weight, 4/7 of each request: 24/7 to the drain. r1 has both signs, so no state is the greatest.
    A run that shares nothing again keeps the first: the tank holds 7 L at 4 h. An edit at 15/4 h of
    `j`, which holds 0 L, writes its level, and the engine calculates the rates that depend on it again
    (docs/language/events.md, "Edits"): both the engine and the oracle stop there by name."""
    program = freed()
    configuration = Configuration(Request(HORIZON))
    engine, exact, failure, failed = both(program, Key('tank', ('water',)), [2, Fraction(5, 2), 4])
    assert failure is None and failed is None
    assert engine == pytest.approx([10, 10, 7], rel=1e-12) and exact == [10, 10, 7]
    edit = (Key('j', ('water',)), 0)
    _, failed, uncovered = oracle_of(program, configuration, [(LOOK, [edit])])
    assert uncovered == Fraction(15, 4) and 'rule E has more than one answer' in str(failed)
    records = engine_records(program, configuration, edit)
    assert [(record.failure.t, record.failure.detail('kind')) for record in records] == [
        (3.75, 'sharing_undetermined')
    ] * 2


def tank(change, occurrence=False):
    """A tank of 10 L of [0, 10] with two pipes out, `a` and `c`, whose endpoint nothing configures,
    a stage at 1 h that makes `change`, and with `occurrence` a delivery of 1 L/h for 2 h from the
    setup."""
    b = Builder(UNITS)
    b.entity('s0', value('water', 'L', 10, lower=0, upper=10))
    requests = (q(1, 'L/h'), q(2, 'L/h')) if occurrence else (None, None)
    b.entity('a', flow('pipe', named('s0').water, SINK, request=requests[0]))
    b.entity('c', flow('pipe', named('s0').water, SINK, request=requests[1]))
    tap = flow('tap', named('s0').water, SINK, request=q(1, 'L/h'))
    b.entity('ops', event('change', after(q(1, 'h'), change)), event('deliver', tap, after(q(2, 'h'))))
    b.setup(start(named('ops').change), *([start(named('ops').deliver)] if occurrence else []))
    return b.finish()


def test_an_endpoint_that_only_a_stage_names_is_in_the_network_from_the_start():
    """A stage gives the outflow of the tank, which the model configures nowhere, an allocation, in a
    run where a delivery's flow joins: with stock in the tank every flow carries its request, 4 L/h to
    6 L at 1 h and 2 L at 2 h, when the delivery leaves; then 3 L/h to empty at 2 h 40 min (before,
    "s0.water.outflow.request has no value yet" at 1 h). And a stage gives it a request of 2 L/h, which
    its two pipes, which ask nothing of their own, carry half each: 8 L at 2 h and 4 L at 4 h (before,
    the request was in no set, and nothing flowed). So too for a store of an occurrence: its own stage
    gives its outflow 2 L/h at 1 h, which its pipe carries: 4 L to 1 h, 2 L at 2 h, empty at 3 h, when
    it finishes (before, the tank held its 4 L, and could not finish)."""
    program = tank(assign(named('s0').water.outflow.allocation, priority(named('c').pipe)), occurrence=True)
    engine, exact, failure, failed = both(program, Key('s0', ('water',)), [1, 2, Fraction(5, 2), 3])
    assert failure is None and failed is None
    assert engine == pytest.approx([6, 2, 0.5, 0], rel=1e-12, abs=1e-12) and exact == [6, 2, 0.5, 0]
    program = tank(assign(named('s0').water.outflow.request, q(2, 'L/h')))
    engine, exact, failure, failed = both(program, Key('s0', ('water',)), [1, 2, 4])
    assert failure is None and failed is None
    assert engine == pytest.approx([10, 8, 4], rel=1e-12) and exact == [10, 8, 4]
    engine, exact, _, _ = both(program, Key('a', ('pipe', 'actual_rate')), [Fraction(1, 2), 2])
    assert engine == exact == [0, 1]
    b = Builder(UNITS)
    stage = after(q(1, 'h'), assign(local.tank.outflow.request, q(2, 'L/h')))
    held = value('tank', 'L', 4, lower=0, upper=10)
    b.entity('ops', event('deliver', held, flow('pipe', local.tank, SINK), stage, after(q(2, 'h'))))
    b.setup(start(named('ops').deliver))
    engine, exact, failure, failed = both(b.finish(), Key('ops.deliver#0', ('tank',)), [1, 2, 3, 4])
    assert failure is None and failed is None
    assert engine == pytest.approx([4, 2, 0, 0], abs=1e-12) and exact == [4, 2, 0, 0]


def test_the_way_of_a_set_follows_a_request_that_a_stage_sets_on_an_endpoint():
    """A tank of 20 L with one pipe out at 3 L/h, whose outflow the model leaves out; a stage sets
    the outflow's request to 5 L/h at 1 h. The pipe, which has no capacity, carries the endpoint's
    request (a request is soft: "An edge may carry more than its own request to meet another
    request"): 3 L/h to 17 L at 1 h, then 5 L/h, 12 L at 2 h and 7 L at 3 h, with a solver that
    determines the pipe too. (Before, the set of one flow ran on the arrays of one-flow sets, whose
    way was chosen by the request's start value, zero, and kept 3 L/h: 14 L at 2 h.)"""
    for solved in (False, True):
        b = Builder(UNITS)
        b.entity(
            's0',
            value('water', 'L', 20, lower=0, upper=20),
            flow('pipe', this.water, SINK, request=q(3, 'L/h')),
        )
        b.entity(
            'ops', event('change', after(q(1, 'h'), assign(named('s0').water.outflow.request, q(5, 'L/h'))))
        )
        if solved:
            b.entity('hub', solver('share', solve_for(named('s0').pipe.actual_rate)))
        b.setup(start(named('ops').change))
        engine, exact, failure, failed = both(b.finish(), Key('s0', ('water',)), [1, 2, 3], horizon=3)
        assert failure is None and failed is None
        assert engine == pytest.approx([17, 12, 7], rel=1e-9) and exact == [17, 12, 7]


@pytest.mark.parametrize('seed', range(60))
@pytest.mark.parametrize(
    'regimes', [EVERYDAY_REGIMES, pytest.param(None, marks=pytest.mark.deep)], ids=['everyday', 'whole']
)
def test_a_solver_whose_answer_holds_at_no_state_just_after_a_moment_stops_by_name(
    regimes, seed, monkeypatch
):
    """docs/design/decisions.md, change 10: a run that cannot answer stops with a named failure. Where a declared solver's
    answer moves a store held on a bound off it, and its answer with the store free moves it back
    past it, no answer holds just after the moment: the run stops there, naming the store and the
    solver, in the engine and the oracle alike, as local sharing does (seed 8 with routes: the
    solver of `test_claim_order`'s networks holds s0 full and empties it, and with s0 free fills it
    again; before, both kept the held answer, which held only until the next moment). In the
    everyday tier, the oracle has a smaller budget (`EVERYDAY_REGIMES`): where its search is too large,
    there is nothing to compare with, and the test skips once it has compared the other network of
    the seed. The deep tier compares each seed with the whole search of the oracle."""
    if regimes is not None:
        monkeypatch.setattr(rule_e, 'BUDGET', regimes)
    uncompared = []
    for routes in (False, True):
        _, _, _, names = claim_network(seed, routes, solved=True)
        program = claim_network(seed, routes, chosen(seed, names), solved=True)[0]
        configuration = Configuration(Request(HORIZON))
        _, failed, uncovered = oracle_of(program, configuration, [])
        if ORACLE_TOO_LARGE in str(failed):
            uncompared.append(str(failed))
            continue
        record = run(program, configuration)
        kind = None if record.failure is None else record.failure.detail('kind')
        if uncovered is not None and 'just after the moment' in str(failed):
            assert kind == 'chattering', (seed, str(failed))
            message = record.failure.detail('message')
            assert 'provider.plan' in message, (seed, message)
            assert record.failure.t == pytest.approx(float(uncovered)), (seed, message)
        else:
            assert kind != 'chattering', (seed, record.failure.detail('message'))
    if uncompared:
        pytest.skip(f'nothing to compare with: {"; ".join(uncompared)}')


def solver_of_seed_8():
    """The program and the configuration of the solver of seed 8 of `test_claim_order`, with routes."""
    _, _, _, names = claim_network(8, True, solved=True)
    return claim_network(8, True, chosen(8, names), solved=True)[0], Configuration(Request(HORIZON))


def test_the_solver_of_seed_8_holds_no_answer_just_after_its_start_and_stops_by_name():
    """The case that the property above finds (`solver_of_seed_8`): the run stops at 0 h, naming
    s0.water and the solver (the oracle too: the deep test below)."""
    program, configuration = solver_of_seed_8()
    record = run(program, configuration)
    assert (record.failure.t, record.failure.detail('kind')) == (0, 'chattering')
    message = record.failure.detail('message')
    assert all(name in message for name in ('s0.water', 'provider.plan')), message


@pytest.mark.deep
def test_the_oracle_holds_no_answer_for_the_solver_of_seed_8_just_after_its_start():
    """The oracle stops at 0 h with the solver of seed 8 (`solver_of_seed_8`), as the engine does. Its
    searches of rule E there take about a minute."""
    _, failed, uncovered = oracle_of(*solver_of_seed_8(), [])
    assert uncovered == 0 and 'provider.plan has no answer that holds just after the moment' in str(failed)


@pytest.mark.parametrize('target', ['flow', 'endpoint'])
def test_a_stage_assigns_a_capacity_that_the_model_leaves_out(target, tmp_path):
    """spec: "Omission imposes no extra throughput limit", and "an event ... assigns its capacity a
    rate". A tank of 10 L with one pipe out at 3 L/h; a stage at 1 h gives the pipe, or the tank's
    outflow, a capacity of 1 L/h, which the model left out: 7 L at 1 h, then 1 L/h, 6 L at 2 h and
    4 L at 4 h, straight and stopped at the stage, resumed in place and from the saved state (a
    capacity of no limit until the stage, which the checkpoint holds). Before, the stage raised an
    uncaught `Outside`: "a capacity left out, has no value"."""
    b = Builder(UNITS)
    outflow = {'outflow': endpoint()} if target == 'endpoint' else {}
    b.entity('s0', value('water', 'L', 10, lower=0, upper=10, **outflow))
    b.entity('a', flow('pipe', named('s0').water, SINK, request=q(3, 'L/h')))
    path = named('a').pipe.capacity if target == 'flow' else named('s0').water.outflow.capacity
    b.entity('ops', event('change', after(q(1, 'h'), assign(path, q(1, 'L/h')))))
    b.setup(start(named('ops').change))
    program = b.finish()
    engine, exact, failure, failed = both(program, Key('s0', ('water',)), [1, 2, 4])
    assert failure is None and failed is None
    assert engine == pytest.approx([7, 6, 4], rel=1e-12) and exact == [7, 6, 4]
    made = Run(Plan.of(program, Configuration(Request(HORIZON))), (Breakpoint('ops.change.step[0]'),))
    stopped = made.run()
    assert isinstance(stopped, Checkpoint)
    for record in (made.resume(), resume(program, loads(dumps(stopped)))):
        assert record.failure is None
        assert read(record, program, [Key('s0', ('water',))], [1.0, 2.0, 4.0])[0].values == pytest.approx(
            [7, 6, 4]
        )
