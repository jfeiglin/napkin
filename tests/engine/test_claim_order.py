"""The claims of a declared solver (`former.Former`, `network.solver_layers`): a flow that the solver
does not name keeps local sharing (rule E), and the endpoints' rules rank the claims of the flows that
it names, in layers that its own junctions pass downstream, with the claim of an endpoint in each
layer of its flows (the owner's rule after G2, docs/design/decisions.md, change 19; change 36 and its
rulings R4 and R5; re-audit row 07).

Two rules, on small random networks with priorities (stocked, empty, full stores and `[0, 0]`
junctions, endpoints with capacities, requests and `priority(...)`, and with reversible routes and
flows with legs in half of them). Each network has a closed tap into each store (capacity zero, no
request), which a provider's solver names, so that every flow is in the solver's calculation; the
solver names nothing else (the reference: local sharing inside the solver, with the same release of
a store that an answer moves off its bound) or a random subset of the flows as well, with no
objective and no relation. Neither compares with the oracle: each compares the engine with itself.

1. A requesting flow that the solver does not name is served as when the solver names nothing
   (spec, "What a solver decides": "A flow that the solver does not name keeps the local sharing of
   its endpoints"), at the bounds that the problem holds (R4). Where the solver's answer moves off its
   bound a store that local sharing holds there, the problem holds the store free, and those flows
   take their rates of local sharing with it free: where the runs part at 0 h, the test compares them
   there with the rates of the network with that store free (seed 422: the outflow of s2 ranks f3
   first, which takes all of its 3 L/h, so only f0 brings water into the full s0, and the drain f4
   takes its request of 1 L/h; s0 leaves its bound, and f0 brings its request of 1 L/h, not 4/9).
   Where those rates move the store back past its bound, no answer holds and the run stops by name
   (`chattering`); where their values leave the solver's rows no answer, it stops with `solve_failed`.
2. Where an endpoint ranks a pipe ahead of another, closing the other (its capacity zero) raises the
   first's rate with the flows named only where it does with none named: naming flows never lets a
   lower-ranked flow, or what it carries onward, take from a flow ranked ahead of it. Three things
   are not this rule's, and the test leaves each to its own rule. Ranks that contradict each other
   share a tier (R-A2-12): a pair whose flows share a layer at an instant of the solved run is not
   compared. A flow that the solver does not name keeps its local rate, and the solver ranks only the
   flows that it names (R4): there, the solver gives the flow ahead at least its local rate or what
   it gets with the other closed, whichever is less. What a flow gets beyond its claims (its request,
   or the request of one of its endpoints) goes by the final distance step, which no rank orders
   (spec, the selection order): the rates are compared up to that claim.

Then the audit's case and its variants, worked by hand: a hospital-first outlet of 1 L/h with a
solver that names the garden alone serves the hospital first (it gave 0 and 1 L/h), shares 1/2 and
1/2 when the outlet is proportional, and the spec's junctions with a solver of B and C alone keep
1/2, 1/4 and 1/4, and with all four named and A ahead of the onward pipe keep A's 1 L/h (the
second junction passes the onward pipe's layer to B and C). And the claim of an endpoint, layer by
layer (R5): a pipe ranked last at an endpoint that makes a request does not hold back the claim of
the pipe ranked first there.
"""

from __future__ import annotations

import random

import numpy as np
import pytest

from napkin.engine import read, run
from napkin.engine.timeline import former
from napkin.engine.timeline.declared import DeclaredWay
from napkin.engine.timeline.network import solver_layers
from napkin.program.build import (
    SINK,
    SOURCE,
    Builder,
    endpoint,
    flow,
    given,
    legs,
    local,
    named,
    priority,
    proportional,
    q,
    route,
    solve_for,
    solver,
    this,
    value,
)
from napkin.program.config import Configuration, Request
from napkin.program.record import Key

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}
TIMES = (0, 0.5, 1, 2, 3)
STORES = {'stocked': (10, 0, 100), 'empty': (0, 0, 100), 'full': (10, 0, 10), 'junction': (0, 0, 0)}
TOLERANCE = (
    1e-6  # the solve library's precision (`numerics.ANSWER_CHECK`) against local sharing's exact rates
)


def drawn(seed, routes=False):
    """The draws of a random network (as `test_local_sharing.network`): (its random generator, the
    kind of each store, the pipes, the routes and the flows with legs, each pipe and leg as (source,
    sink, request, capacity) with store numbers or None)."""
    rng = random.Random(seed)
    count = rng.randint(2, 4)
    kinds = [rng.choice(list(STORES)) for _ in range(count)]
    ends = list(range(count))

    def directed():
        source = rng.choice([None, *ends])
        sink = rng.choice([s for s in [None, *ends] if s != source or s is None])
        if source is None and sink is None:
            sink = rng.choice(ends)
        request = rng.choice([0, 0.5, 1, 2, 3])
        capacity = rng.choice([None, None, 1, 2, 4, 'request'])
        return source, sink, request, request if capacity == 'request' else capacity

    pipes = [directed() for _ in range(rng.randint(2, 6))]
    links, restores = [], []
    if routes:
        for _ in range(rng.randint(1, 2)):
            first, second = rng.sample(ends, 2)
            links.append((first, second, rng.choice([-3, -1, 0, 0.5, 2]), rng.choice([None, 1, 2.5])))
        for _ in range(rng.randint(0, 2)):
            restores.append([directed() for _ in range(2)])
    return rng, kinds, pipes, links, restores


def network(seed, routes=False, named_flows=(), closed=(), ranking=False, extra=None, solved=True, free=()):
    """A random program of local sharing (as `test_local_sharing.network`), with the pipes `closed`
    (their numbers) at capacity zero, a closed tap into each store and a provider's solver that names
    the taps and `named_flows`: (program, the keys of the requesting flows by name, the ranked pairs
    of pipes (a, b, most), where an endpoint ranks a ahead of b and `most` is the largest claim that
    a is in (its request, or the request of one of its endpoints), and the names of every flow). With
    `ranking`, nearly every endpoint has a setting, a priority where it has two connections and a
    capacity, so that ranked flows compete. `extra` adds a closed pipe (source, sink, request), store
    numbers or None, as the flow `x.pipe`; `solved` False leaves out the taps and the solver: local
    sharing. The stores `free` (their numbers) have the bound that they start on 100 L further out, so
    that they start free."""
    rng, kinds, pipes, links, restores = drawn(seed, routes)
    ends = list(range(len(kinds)))
    incident = {(s, side): [] for s in ends for side in ('outflow', 'inflow')}

    def meets(source, sink, item):
        if source is not None:
            incident[(source, 'outflow')].append(item)
        if sink is not None:
            incident[(sink, 'inflow')].append(item)

    for k, (source, sink, _, _) in enumerate(pipes):
        meets(source, sink, (f'f{k}', named(f'f{k}').pipe))
    for k, (first, second, _, _) in enumerate(links):
        meets(first, second, (None, named(f'r{k}').link.forward))
        meets(second, first, (None, named(f'r{k}').link.backward))
    for k, pair in enumerate(restores):
        for name, (source, sink, _, _) in zip('ab', pair):
            meets(source, sink, (None, getattr(named(f'g{k}').restore, name)))

    def rate(number):
        return None if number is None else q(number, 'L/h')

    b = Builder(UNITS)
    ranked, asks = set(), {}
    for s, kind in enumerate(kinds):
        start, lower, upper = STORES[kind]
        if s in free:
            lower = lower - 100 if start == lower else lower
            upper = upper + 100 if start == upper else upper
        settings = {}
        for side in ('outflow', 'inflow'):
            if rng.random() < (0.9 if ranking else 0.4):
                mine = incident[(s, side)]
                allocation = proportional()
                if len(mine) >= 2 and rng.random() < (0.9 if ranking else 0.6):
                    listed = rng.sample(mine, rng.randint(1, len(mine)))
                    allocation = priority(*(path for _, path in listed))
                    rest = [item for item in mine if all(item is not other for other in listed)]
                    classes = [[item] for item in listed] + [rest]
                    for i, ahead in enumerate(classes):
                        for behind in classes[i + 1 :]:
                            ranked.update(
                                (a, c) for a, _ in ahead for c, _ in behind if a is not None and c is not None
                            )
                capacity = rng.choice([1.5, 3] if ranking else [None, 1.5, 3])
                asks[(s, side)] = rng.choice([None, None, 2, 5])
                settings[side] = endpoint(
                    capacity=rate(capacity), request=rate(asks[(s, side)]), allocation=allocation
                )
        b.entity(f's{s}', value('water', 'L', start, lower=lower, upper=upper, **settings))

    def end(s, outside):
        return outside if s is None else named(f's{s}').water

    keys, everything = {}, []
    for k, (source, sink, request, cap) in enumerate(pipes):
        capacity = 0 if k in closed else cap
        b.entity(
            f'f{k}',
            flow(
                'pipe', end(source, SOURCE), end(sink, SINK), request=rate(request), capacity=rate(capacity)
            ),
        )
        everything.append((f'f{k}', named(f'f{k}').pipe, 'actual_rate'))
        if request:
            keys[f'f{k}'] = Key(f'f{k}', ('pipe', 'actual_rate'))
    for k, (first, second, request, capacity) in enumerate(links):
        b.entity(
            f'r{k}',
            route(
                'link', end(first, None), end(second, None), request=rate(request), capacity=rate(capacity)
            ),
        )
        everything.append((f'r{k}', named(f'r{k}').link, 'actual_rate'))
        if request:
            keys[f'r{k}'] = Key(f'r{k}', ('link', 'actual_rate'))
    for k, pair in enumerate(restores):
        parts = [
            flow(name, end(source, SOURCE), end(sink, SINK), request=rate(request), capacity=rate(capacity))
            for name, (source, sink, request, capacity) in zip('ab', pair)
        ]
        b.entity(f'g{k}', legs('restore', *parts))
        everything.append((f'g{k}', named(f'g{k}').restore, 'served_fraction'))
        if any(request for _, _, request, _ in pair):
            keys[f'g{k}'] = Key(f'g{k}', ('restore', 'served_fraction'))
    claims = []
    for a, c in sorted(ranked):
        source, sink, request, _ = pipes[int(a[1:])]
        amounts = [asks.get((source, 'outflow')), asks.get((sink, 'inflow')), request]
        claims.append((a, c, max(amount or 0 for amount in amounts)))
    if extra is not None:
        source, sink, request = extra
        b.entity(
            'x',
            flow('pipe', end(source, SOURCE), end(sink, SINK), request=rate(request), capacity=q(0, 'L/h')),
        )
        everything.append(('x', named('x').pipe, 'actual_rate'))
    if not solved:
        return b.finish(), keys, claims, [name for name, _, _ in everything]
    b.entity('taps', *(flow(f't{s}', SOURCE, named(f's{s}').water, capacity=q(0, 'L/h')) for s in ends))
    mine = [item for item in everything if item[0] in named_flows]
    mine += [(f't{s}', getattr(named('taps'), f't{s}'), 'actual_rate') for s in ends]
    parts = [given(name, path) for name, path, _ in mine]
    parts += [solve_for(getattr(getattr(local, name), field)) for name, _, field in mine]
    b.entity('provider', solver('plan', *parts))
    return b.finish(), keys, claims, [name for name, _, _ in everything]


def chosen(seed, names):
    """A random nonempty subset of the flows for the solver to name, drawn apart from the network."""
    rng = random.Random(10_000 + seed)
    return set(rng.sample(names, rng.randint(1, len(names))))


def rates(program, keys, horizon=TIMES[-1]):
    """{name: the values at TIMES} of `keys`, or None where the run fails."""
    record = run(program, Configuration(Request(horizon)))
    if record.failure is not None:
        return None
    return {name: read(record, program, [key], list(TIMES))[0].values for name, key in keys.items()}


def close(found, expected):
    return all(a == pytest.approx(b, rel=TOLERANCE, abs=TOLERANCE) for a, b in zip(found, expected))


# How a solver stops where the values of local sharing that it fixes hold in no answer (see the module).
STOPS = ('chattering', 'solve_failed')


def held_at_start(program, keys, monkeypatch):
    """`rates` of `keys` in a run of `program`, and the numbers of the stores that the first answer of
    its solver, at 0 h, holds on a bound (the flags that `DeclaredWay._settled` gives)."""
    held = []
    original = DeclaredWay._settled

    def settle(way, t, low, high):
        answer, low, high, arrays = original(way, t, low, high)
        if not held:
            held.append({int(name.split('.')[0][1:]) for name, on in zip(way.stores, low | high) if on})
        return answer, low, high, arrays

    with monkeypatch.context() as patch:
        patch.setattr(DeclaredWay, '_settled', settle)
        found = rates(program, keys)
    return found, held[0] if held else set()


def unnamed_keep_local_sharing(seed, routes, monkeypatch):
    program, keys, _, names = network(seed, routes)
    alone, held = held_at_start(program, keys, monkeypatch)
    if alone is None:
        return  # no answer here (a ring, a request at a route's endpoint)
    mine = chosen(seed, names)
    program = network(seed, routes, mine)[0]
    solved, kept = held_at_start(program, keys, monkeypatch)
    if solved is None:
        failure = run(program, Configuration(Request(TIMES[-1]))).failure
        assert failure.detail('kind') in STOPS, (seed, sorted(mine), failure.detail('message'))
        return
    unnamed = [name for name in keys if name not in mine]
    if all(close(solved[name], alone[name]) for name in unnamed):
        return
    # The runs part at 0 h, where the answer moves off its bound a store that local sharing holds
    # there, and the problem holds it free (R4): the flows that the solver does not name take their
    # rates of local sharing with that store free (seed 422).
    parted = [name for name in unnamed if not close(solved[name][:1], alone[name][:1])]
    freed = held - kept
    assert parted and freed, (seed, sorted(mine), {name: (solved[name], alone[name]) for name in unnamed})
    free = rates(network(seed, routes, free=freed)[0], keys)
    assert free is not None, (seed, sorted(freed))
    for name in unnamed:
        assert close(solved[name][:1], free[name][:1]), (seed, sorted(mine), sorted(freed), name, free[name])


@pytest.mark.parametrize('seed', range(60))
@pytest.mark.parametrize('routes', [False, True], ids=['pipes', 'routes'])
def test_a_flow_that_the_solver_does_not_name_keeps_its_local_sharing(seed, routes, monkeypatch):
    unnamed_keep_local_sharing(seed, routes, monkeypatch)


@pytest.mark.deep
@pytest.mark.parametrize('seed', range(60, 1060))
@pytest.mark.parametrize('routes', [False, True], ids=['pipes', 'routes'])
def test_more_flows_that_the_solver_does_not_name_keep_their_local_sharing(seed, routes, monkeypatch):
    unnamed_keep_local_sharing(seed, routes, monkeypatch)


def priorities_hold(seed, routes, monkeypatch):
    program, keys, ranked, names = network(seed, routes, ranking=True)
    pairs = [(a, c, most) for a, c, most in ranked if a in keys]
    alone = rates(program, keys)
    if alone is None or not pairs:
        return
    mine = chosen(seed, names)
    layers = []  # at each problem of the solved run, {flow: layer} of the named flows that can carry

    def recorded(net, named, lower, carries):
        found = solver_layers(net, named, lower, carries)
        live = np.zeros(len(net.flows), dtype=bool)
        live[net.of[carries]] = True
        layers.append({str(net.flows[f]).split('.')[0]: int(found[f]) for f in np.flatnonzero(named & live)})
        return found

    with monkeypatch.context() as patch:
        patch.setattr(former, 'solver_layers', recorded)
        solved = rates(network(seed, routes, mine, ranking=True)[0], keys)
    assert solved is not None, (seed, sorted(mine))
    for a, c, most in pairs:
        if any(a in found and found.get(c) == found[a] for found in layers):
            # Ranks that contradict each other put the two in one layer, one tier (R-A2-12): seeds
            # 75, 113, 416, 420 and 488, and through a junction of the solver's own 228; with routes
            # 104 and 392.
            continue
        k = int(c[1:])
        shut = rates(network(seed, routes, closed={k}, ranking=True)[0], keys)
        if shut is None or any(x > y + TOLERANCE for x, y in zip(shut[a], alone[a])):
            continue  # local sharing itself lets the lower-ranked pipe take from the other here (a
            # depth that orders them against the rank, or a store that the closing releases)
        shut = rates(network(seed, routes, mine, closed={k}, ranking=True)[0], keys)
        assert shut is not None, (seed, sorted(mine), c)
        if c not in mine:
            # c keeps its local rate, and the solver ranks only the flows that it names (R4): a
            # gets at least its local rate, or what it gets with c closed, whichever is less (seeds
            # 109, 137 and 575).
            for x, y, z in zip(shut[a], solved[a], alone[a]):
                assert y >= min(x, z) - TOLERANCE * (1 + abs(y)), (
                    seed,
                    sorted(mine),
                    a,
                    c,
                    shut[a],
                    solved[a],
                )
            continue
        # What a gets beyond its claims goes by the final distance step, which no rank orders (spec,
        # the selection order, step 4: the excess beyond the requests is split by distance; seed 221
        # with routes).
        for x, y in zip(shut[a], solved[a]):
            assert min(x, most) <= min(y, most) + TOLERANCE * (1 + abs(y)), (
                seed,
                sorted(mine),
                a,
                c,
                shut[a],
                solved[a],
            )


# The seeds of property 2 that fail today, with the reason (docs/known-issues.md): a strict xfail.
# Remove the entry when its cause goes.
KNOWN = {
    ('pipes', 608): 'f0, first at the inflow of the junction s1, claims in the first tier once s0 is '
    "off its lower bound; s1's only outflow f3 must carry it, and the inflow of s0 ranks f3 behind f2: "
    'f2 gets 0.5 L/h, and 1.5 L/h with f3 closed (a claim does not wait for the rank of the pipe '
    "that carries it onward from a junction of the solver's own)",
}


def cases(seeds):
    """(routes, seed) of each of `seeds` with pipes and with routes, as parameters (ids such as
    `pipes-608`), the cases of `KNOWN` a strict xfail."""
    found = []
    for kind in ('pipes', 'routes'):
        for seed in seeds:
            reason = KNOWN.get((kind, seed))
            marks = pytest.mark.xfail(strict=True, raises=AssertionError, reason=reason) if reason else ()
            found.append(pytest.param(kind == 'routes', seed, id=f'{kind}-{seed}', marks=marks))
    return found


@pytest.mark.parametrize('routes, seed', cases(range(40)))
def test_naming_flows_never_lets_a_lower_ranked_one_take_from_a_flow_ranked_ahead(routes, seed, monkeypatch):
    priorities_hold(seed, routes, monkeypatch)


@pytest.mark.deep
@pytest.mark.parametrize('routes, seed', cases(range(40, 640)))
def test_naming_flows_never_lets_lower_ranked_ones_take_from_more_flows_ranked_ahead(
    routes, seed, monkeypatch
):
    priorities_hold(seed, routes, monkeypatch)


# ---- the audit's case and its variants, worked by hand ----------------------------------------------


def outlet(names, policy):
    """A [0, 0] outlet fed 1 L/h, with the hospital's and the garden's deliveries of 1 L/h each, its
    outflow `policy` ('priority': the hospital first; 'proportional') and a solver of `names`."""
    b = Builder(UNITS)
    allocation = (
        priority(named('hospital').delivery, named('garden').delivery)
        if policy == 'priority'
        else proportional()
    )
    out = b.entity(
        'outlet',
        value('water', 'L', 0, lower=0, upper=0, outflow=endpoint(allocation=allocation)),
        flow('feed', SOURCE, this.water, capacity=q(1, 'L/h')),
    )
    for name in ('hospital', 'garden'):
        b.entity(name, flow('delivery', out.water, SINK, request=q(1, 'L/h')))
    parts = [given(name, named(name).delivery) for name in names]
    parts += [solve_for(getattr(local, name).actual_rate) for name in names]
    b.entity('provider', solver('plan', *parts))
    program = b.finish()
    record = run(program, Configuration(Request(1)))
    assert record.failure is None, record.failure
    keys = [Key(name, ('delivery', 'actual_rate')) for name in ('hospital', 'garden')]
    return tuple(reading.values for reading in read(record, program, keys, [0, 0.5]))


@pytest.mark.parametrize(
    'names, policy, expected',
    [
        (('garden',), 'priority', (1, 0)),
        (('hospital',), 'priority', (1, 0)),
        (('hospital', 'garden'), 'priority', (1, 0)),
        (('garden',), 'proportional', (0.5, 0.5)),
        (('hospital',), 'proportional', (0.5, 0.5)),
        (('hospital', 'garden'), 'proportional', (0.5, 0.5)),
    ],
)
def test_an_outlets_rule_ranks_its_flows_whichever_a_solver_names(names, policy, expected):
    """Re-audit row 07: the outlet passes the 1 L/h that its feed brings. Priority gives the hospital
    first access, 1 L/h, and the garden the remainder, none; proportional sharing serves each half of
    its request. The hospital and the garden share the outlet's endpoint, so its rule ranks them
    whichever of them the solver names (a solver of the garden alone gave 0 and 1 L/h)."""
    hospital, garden = outlet(names, policy)
    assert hospital == pytest.approx((expected[0],) * 2, abs=1e-9)
    assert garden == pytest.approx((expected[1],) * 2, abs=1e-9)


def junctions(names, first_policy=None):
    """The spec's junctions ("Sharing is local by default") with a solver of `names` (of to_a,
    onward, to_b, to_c) and the first junction's outflow `first_policy` (None: proportional; 'a':
    A ahead of the onward pipe): the rates of A, onward, B and C at 0 and 0.5 h."""
    b = Builder(UNITS)
    second = b.entity(
        'second',
        value('water', 'L', 0, lower=0, upper=0),
        flow('to_b', this.water, SINK, request=q(1, 'L/h')),
        flow('to_c', this.water, SINK, request=q(1, 'L/h')),
    )
    settings = {}
    if first_policy == 'a':
        settings['outflow'] = endpoint(allocation=priority(named('first').to_a))
    first = b.entity(
        'first',
        value('water', 'L', 0, lower=0, upper=0, **settings),
        flow('feed', SOURCE, this.water, capacity=q(1, 'L/h')),
        flow('to_a', this.water, SINK, request=q(1, 'L/h')),
        flow('onward', this.water, second.water, request=q(1, 'L/h')),
    )
    paths = {'to_a': first.to_a, 'onward': first.onward, 'to_b': second.to_b, 'to_c': second.to_c}
    parts = [given(name, paths[name]) for name in names]
    parts += [solve_for(getattr(local, name).actual_rate) for name in names]
    b.entity('provider', solver('plan', *parts))
    program = b.finish()
    record = run(program, Configuration(Request(1)))
    assert record.failure is None, record.failure
    keys = [Key('first', ('to_a', 'actual_rate')), Key('first', ('onward', 'actual_rate'))]
    keys += [Key('second', ('to_b', 'actual_rate')), Key('second', ('to_c', 'actual_rate'))]
    return [reading.values for reading in read(record, program, keys, [0, 0.5])]


@pytest.mark.parametrize(
    'names, first_policy, expected',
    [
        (('to_b', 'to_c'), None, (0.5, 0.5, 0.25, 0.25)),
        (('to_a', 'to_b', 'to_c'), None, (0.5, 0.5, 0.25, 0.25)),
        (('to_a', 'onward', 'to_b', 'to_c'), None, (1 / 3, 2 / 3, 1 / 3, 1 / 3)),
        (('to_b', 'to_c'), 'a', (1, 0, 0, 0)),
        (('to_a', 'onward', 'to_b', 'to_c'), 'a', (1, 0, 0, 0)),
    ],
    ids=['b-and-c', 'a-b-and-c', 'all-four', 'b-and-c-a-first', 'all-four-a-first'],
)
def test_the_junctions_keep_the_first_junctions_rule_whatever_the_solver_names(names, first_policy, expected):
    """Worked by hand from the spec's junctions: 1 L/h reaches the first junction. Its outflow shares
    between A and the onward pipe by its rule, which ranks them whether the solver names them or not:
    with the onward pipe not named it splits 1/2 and 1/2, and the second junction splits its 1/2
    between B and C, 1/4 each, whatever the solver names downstream (a solver of B and C once took
    the whole 1 L/h for them and left A none). With the four rates named and no priority, the solver
    shares across its endpoints: 1/3 each, the onward pipe carrying 2/3 (spec). With A ahead of the
    onward pipe, A takes the 1 L/h first, and B and C, which the onward pipe serves, wait for what it
    leaves: none."""
    found = junctions(names, first_policy)
    for values, rate in zip(found, expected):
        assert values == pytest.approx((rate, rate), abs=1e-9)


def pool(z_capacity):
    """R5: a pool whose outflow of 3 L/h ranks x, y and z, and a tank whose inflow of 1.5 L/h asks
    5 L/h and ranks x ahead of z. x and z each ask 1 L/h from the pool to the tank (z within
    `z_capacity`), y 2 L/h out of the pool. A solver names the three: their rates at 0 and 0.5 h."""
    b = Builder(UNITS)
    tank = b.entity(
        'tank',
        value(
            'water',
            'L',
            10,
            lower=0,
            upper=100,
            inflow=endpoint(
                capacity=q(1.5, 'L/h'),
                request=q(5, 'L/h'),
                allocation=priority(named('x').pipe, named('z').pipe),
            ),
        ),
    )
    ranks = priority(named('x').pipe, named('y').pipe, named('z').pipe)
    pond = b.entity(
        'pool',
        value('water', 'L', 10, lower=0, upper=100, outflow=endpoint(capacity=q(3, 'L/h'), allocation=ranks)),
    )
    b.entity('x', flow('pipe', pond.water, tank.water, request=q(1, 'L/h')))
    b.entity('y', flow('pipe', pond.water, SINK, request=q(2, 'L/h')))
    b.entity('z', flow('pipe', pond.water, tank.water, request=q(1, 'L/h'), capacity=q(z_capacity, 'L/h')))
    names = ('x', 'y', 'z')
    parts = [given(name, named(name).pipe) for name in names]
    parts += [solve_for(getattr(local, name).actual_rate) for name in names]
    b.entity('provider', solver('plan', *parts))
    program = b.finish()
    record = run(program, Configuration(Request(1)))
    assert record.failure is None, record.failure
    keys = [Key(name, ('pipe', 'actual_rate')) for name in names]
    return [reading.values for reading in read(record, program, keys, [0, 0.5])]


@pytest.mark.parametrize('z_capacity', [1, 0], ids=['z-open', 'z-closed'])
def test_an_endpoints_claim_is_in_each_layer_of_its_flows(z_capacity):
    """Worked by hand (ruling R5 of change 36): the pool ranks x, y, z (layers 1, 2 and 3), and the
    tank's inflow claims its 5 L/h in layer 1 over x, and in layer 3 over x and z. In tier 1, x's own
    claim of 1 L/h and the tank's claim over x raise x to the tank's capacity, 1.5 L/h. In tier 2, y
    takes what is left of the pool's 3 L/h: 1.5 L/h. In tier 3 the tank is full: z gets none.
    Closing z, ranked last at both ends, changes nothing. (Before R5, the tank's one claim, over x
    and z in the first tier, let z's claim take 0.5 L/h of the tank from x; with that one claim in
    the last layer of its flows instead, x would wait for y: 1 and 2 L/h.)"""
    x, y, z = pool(z_capacity)
    assert x == pytest.approx((1.5, 1.5), abs=1e-9)
    assert y == pytest.approx((1.5, 1.5), abs=1e-9)
    assert z == pytest.approx((0, 0), abs=1e-9)
