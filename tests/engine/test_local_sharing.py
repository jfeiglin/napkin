"""Local sharing on small random networks, against the oracle (`tests/reference/`).

Each case is a network of a few stores (stocked, empty, full, and `[0, 0]` junctions) and a few
directed flows between them and the outside, with random requests and capacities, and endpoints with
capacities, requests and `priority(...)` or `proportional()` allocations. The networks of the second
kind also have reversible routes between two stores, with a signed request, and flows with two legs
served at one fraction; a priority names the legs of a route and the legs of a flow with legs at their
endpoints. The oracle runs the same program in exact fractions by the selection order, so it is an
independent second reading of the rules. The rates, the fractions and the levels must agree at the
start and at moments after it; where the oracle has no answer (`NotCovered`: rule E has more than one
fixed point, none of them the greatest, or a request at an endpoint that a route meets), the engine
stops with a failure that names the flows or the endpoint. A ring of empty stores or of full stores is
no such case: rule E answers it where it has one fixed point.

The engine and the oracle find the fixed points of rule E by an exact search, part by part. Where
rule E has several fixed points and one of them is the greatest, the run uses it (the ruling R2 under
change 36). At a junction, only the side that asks less is raised: the least raise (the ruling R1
under change 36). Where a part is too large for the search of the engine (`SHARING_SEARCH`), the engine
takes the state of rule E that its sweeps reach and notes it in the trace (`LARGE`): where the oracle
has no answer for that part, the note is what the test asks. Where the search of the oracle is too
large, the test has nothing to compare with.

Before the search of a whole part, the engine searches its groups (`sharing._groups_of`): the flows that
are left where each flow of capacity zero, each flow of a face that nothing feeds (an empty stock that
nothing fills, a full one that nothing drains) and each capacity that its members cannot fill leave the
part. Where the groups decide the fixed points, the search of the whole part finds the same ones.

Each method shows the note of rule E in the trace with its answer: Lines, Component and Sparse.
"""

from __future__ import annotations

import random
from itertools import product

import pytest

from napkin.engine import read, run, sharing
from napkin.engine.failures import SearchTooLarge
from napkin.program.build import (
    SINK,
    SOURCE,
    Builder,
    after,
    assign,
    endpoint,
    event,
    flow,
    legs,
    named,
    priority,
    proportional,
    q,
    route,
    start,
    this,
    value,
)
from napkin.program.config import Configuration, Request
from napkin.program.record import Key
from tests.reference.errors import NotCovered
from tests.reference.from_program import run_of, value_at, values_at

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}
TIMES = (0, 0.5, 1, 2, 3)
STORES = {  # start, lower, upper
    'stocked': (10, 0, 100),
    'empty': (0, 0, 100),
    'full': (10, 0, 10),
    'junction': (0, 0, 0),
}


def network(seed, routes=False):
    """A random program: its stores, its flows (each owned by an entity: `f<k>` as `pipe`, and with
    `routes` also `r<k>` as the route `link` and `g<k>` as `restore` with the legs `a` and `b`), and
    the paths to read."""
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

    flows = [directed() for _ in range(rng.randint(2, 6))]
    links, restores = [], []
    if routes:
        for _ in range(rng.randint(1, 2)):
            first, second = rng.sample(ends, 2)
            links.append((first, second, rng.choice([-3, -1, 0, 0.5, 2]), rng.choice([None, 1, 2.5])))
        for _ in range(rng.randint(0, 2)):
            restores.append([directed() for _ in range(2)])
    # The connections at each endpoint, as the paths that name them.
    incident = {(s, side): [] for s in ends for side in ('outflow', 'inflow')}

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
    for k, pair in enumerate(restores):
        for name, (source, sink, _, _) in zip('ab', pair):
            meets(source, sink, getattr(named(f'g{k}').restore, name))
    b = Builder(UNITS)
    for s, kind in enumerate(kinds):
        start, lower, upper = STORES[kind]
        settings = {}
        for side in ('outflow', 'inflow'):
            if rng.random() < 0.4:
                mine = incident[(s, side)]
                allocation = proportional()
                if len(mine) >= 2 and rng.random() < 0.6:
                    allocation = priority(*rng.sample(mine, rng.randint(1, len(mine))))
                settings[side] = endpoint(
                    capacity=rng.choice([None, q(1.5, 'L/h'), q(3, 'L/h')]),
                    request=rng.choice([None, None, q(2, 'L/h'), q(5, 'L/h')]),
                    allocation=allocation,
                )
        b.entity(f's{s}', value('water', 'L', start, lower=lower, upper=upper, **settings))

    def end(s, outside):
        return outside if s is None else named(f's{s}').water

    def rate(number):
        return None if number is None else q(number, 'L/h')

    for k, (source, sink, request, capacity) in enumerate(flows):
        made = flow(
            'pipe', end(source, SOURCE), end(sink, SINK), request=rate(request), capacity=rate(capacity)
        )
        b.entity(f'f{k}', made)
    for k, (first, second, request, capacity) in enumerate(links):
        b.entity(
            f'r{k}',
            route(
                'link', end(first, None), end(second, None), request=rate(request), capacity=rate(capacity)
            ),
        )
    for k, pair in enumerate(restores):
        parts = [
            flow(name, end(source, SOURCE), end(sink, SINK), request=rate(request), capacity=rate(capacity))
            for name, (source, sink, request, capacity) in zip('ab', pair)
        ]
        b.entity(f'g{k}', legs('restore', *parts))
    keys = [Key(f'f{k}', ('pipe', 'actual_rate')) for k in range(len(flows))]
    for k in range(len(links)):
        keys += [Key(f'r{k}', ('link', *steps, 'actual_rate')) for steps in ((), ('forward',), ('backward',))]
    for k in range(len(restores)):
        keys += [Key(f'g{k}', ('restore', 'served_fraction'))]
        keys += [Key(f'g{k}', ('restore', name, 'actual_rate')) for name in 'ab']
    keys += [Key(f's{s}', ('water',)) for s in ends]
    return b.finish(), keys


# What a failure of the engine says where the oracle has no answer of local sharing.
NO_ANSWER = (
    'local sharing: rule E has',
    'a request at an endpoint that the route',
    'switch back and forth at its bound',
)


# What the trace says of a part too large for the exact search of the engine (`sharing.LARGE_NOTE`): its
# answer is the state of rule E that its sweeps reach, not proven to be the only one or the greatest.
LARGE = 'too large for its exact search'
# What the oracle says where its own search is too large (`tests/reference/network.py`).
ORACLE_TOO_LARGE = 'the search of the oracle of rule E is too large'


def large(record, t=None):
    """Whether the trace of a record notes a part too large for the exact search of the engine (at
    time t, where given)."""
    return any(
        LARGE in (entry.detail('sharing') or '') and (t is None or entry.t == pytest.approx(float(t)))
        for entry in record.entries('settle')
    )


def compare(seed, routes=False):
    program, keys = network(seed, routes)
    configuration = Configuration(Request(TIMES[-1]))
    try:
        oracle, failed = run_of(program, configuration)
    except NotCovered as error:
        record = run(program, configuration)
        if record.failure is not None:
            message = record.failure.detail('message')
            assert any(reason in message for reason in NO_ANSWER), message
        if ORACLE_TOO_LARGE in str(error):
            pytest.skip(f'nothing to compare with: {error}')
        if record.failure is None:
            assert large(record), str(error)
        return
    record = run(program, configuration)
    if failed is not None:
        assert record.failure is not None, failed
        return
    assert record.failure is None, record.failure.detail('message')
    exact = values_at(oracle, program, keys, TIMES)
    rows = read(record, program, keys, list(map(float, TIMES)))
    for key, row in zip(keys, rows, strict=True):
        for t, number, expected in zip(TIMES, row.values, exact[key], strict=True):
            assert number == pytest.approx(float(expected), rel=1e-7, abs=1e-7), (seed, str(key), t)


@pytest.mark.parametrize('seed', range(300))
def test_a_small_random_network_shares_as_the_oracle_does(seed):
    compare(seed)


@pytest.mark.deep
@pytest.mark.parametrize('seed', range(300, 2300))
def test_more_random_networks_share_as_the_oracle_does(seed):
    compare(seed)


@pytest.mark.parametrize('seed', range(300))
def test_a_random_network_with_routes_and_legs_shares_as_the_oracle_does(seed):
    compare(seed, routes=True)


@pytest.mark.deep
@pytest.mark.parametrize('seed', range(300, 2300))
def test_more_random_networks_with_routes_and_legs_share_as_the_oracle_does(seed):
    compare(seed, routes=True)


def searched(program, monkeypatch):
    """The parts of a run of a program that go to the exact search of rule E: (instant, flows, routes) of
    each call of `sharing._solved`."""
    found = []
    original = sharing._solved

    def solved(instant, flows, routes):
        found.append((instant, list(flows), list(routes)))
        return original(instant, flows, routes)

    monkeypatch.setattr(sharing, '_solved', solved)
    run(program, Configuration(Request(TIMES[-1])))
    return found


def groups_and_whole(seed, routes, monkeypatch):
    """Where the groups of a part decide its fixed points in a direction of its routes, with one class
    at each point or not (`sharing._by_groups`), the search of the whole part finds the same ones, and
    no continuum, where it is within its limit."""
    for instant, flows, chosen in searched(network(seed, routes)[0], monkeypatch):
        for one, directions in product((False, True), product((1, -1), repeat=len(chosen))):
            model = sharing._Model(instant, flows, dict(zip(chosen, directions)), one, exact=True)
            decided = sharing._by_groups(model)
            if decided is None:
                continue
            search = sharing._Search(model, [0])
            try:
                search.run()
            except SearchTooLarge:
                continue
            assert (search.found, search.continuum, search.endless) == (decided, False, False), seed


@pytest.mark.parametrize('routes', [False, True], ids=['pipes', 'routes'])
@pytest.mark.parametrize('seed', range(100))
def test_where_the_groups_of_a_part_decide_the_search_of_the_whole_part_finds_the_same(
    seed, routes, monkeypatch
):
    groups_and_whole(seed, routes, monkeypatch)


@pytest.mark.deep
@pytest.mark.parametrize('routes', [False, True], ids=['pipes', 'routes'])
@pytest.mark.parametrize('seed', range(100, 1100))
def test_where_the_groups_of_more_parts_decide_the_search_of_the_whole_part_finds_the_same(
    seed, routes, monkeypatch
):
    groups_and_whole(seed, routes, monkeypatch)


def buffer(closed=False):
    """A buffer, empty, takes 2 L/h from its maker and passes it on through `first`, ranked ahead at its
    outflow, and `second`, which asks 1 L/h: into a full tank that nothing drains, or, with `closed`,
    out of the network with a capacity of zero. Its outflow takes at most 2 L/h and asks 1 L/h."""
    b = Builder(UNITS)
    outflow = endpoint(capacity=q(2, 'L/h'), request=q(1, 'L/h'), allocation=priority(named('maker').first))
    water = b.entity('buffer', value('water', 'L', 0, lower=0, upper=100, outflow=outflow)).water
    if closed:
        second = flow('second', water, SINK, request=q(1, 'L/h'), capacity=q(0, 'L/h'))
    else:
        second = flow(
            'second',
            water,
            b.entity('tank', value('water', 'L', 10, lower=0, upper=10)).water,
            request=q(1, 'L/h'),
        )
    b.entity(
        'maker',
        flow('supply', SOURCE, water, request=q(2, 'L/h'), capacity=q(2, 'L/h')),
        flow('first', water, SINK, request=q(2, 'L/h')),
        second,
    )
    return b.finish()


def buffer_rows(program, configuration):
    """The rates of `supply`, `first` and `second` and the level of the buffer at 0, 1 and 2 h, the same
    in the reference, and the notes of rule E in the trace."""
    record = run(program, configuration)
    assert record.failure is None
    keys = [Key('maker', (name, 'actual_rate')) for name in ('supply', 'first', 'second')]
    keys.append(Key('buffer', ('water',)))
    rows = [list(row.values) for row in read(record, program, keys, [0, 1, 2])]
    oracle, failed = run_of(program, configuration)
    assert failed is None
    assert [[float(value_at(oracle, program, key, t)) for t in (0, 1, 2)] for key in keys] == rows
    return rows, [entry.detail('sharing') for entry in record.entries('settle') if entry.detail('sharing')]


@pytest.mark.parametrize('groups', [True, False], ids=['groups', 'whole part'])
def test_a_flow_into_a_full_tank_leaves_the_part_and_the_one_fixed_point_of_its_group_is_the_answer(
    groups, monkeypatch
):
    """The outflow of the buffer (`buffer`) and its stock share both pipes: a cycle, so the part goes to
    the exact search. `second` goes into a full tank that nothing drains, so it carries nothing at each
    fixed point, and the flows that are left make one group without a cycle. Its one fixed point is the
    answer of the part: 2 L/h through `supply` and `first`, none through `second`, and the buffer stays
    empty, as in the reference. The search of the group takes fewer steps than that of the whole part:
    within a limit between the two, the answer has no note; without the groups, it is the state that
    the sweeps reach, with the note of a part past the limit."""
    monkeypatch.setattr(sharing, 'SHARING_SEARCH', 100)
    if not groups:
        monkeypatch.setattr(sharing, '_groups_of', lambda model: None)
    rows, notes = buffer_rows(buffer(), Configuration(Request(2)))
    assert rows == [[2, 2, 2], [2, 2, 2], [0, 0, 0], [0, 0, 0]]
    if groups:
        assert notes == []
    else:
        assert notes and all(note.startswith(sharing.LARGE_NOTE) for note in notes)


def test_a_closed_flow_is_in_no_part_and_the_sweeps_give_the_answer(monkeypatch):
    """With `second` closed (`buffer`), the outflow of the buffer has one connection that can carry flow
    (`network.carrying`), so it shares with no other: the part of the buffer has no cycle, and its sweeps
    give its one fixed point, with no search and no note. When the closed flow was in the part, the part
    went to the exact search."""

    def searched(*_):
        raise AssertionError('the part of the buffer goes to the exact search')

    monkeypatch.setattr(sharing, '_Search', searched)
    rows, notes = buffer_rows(buffer(closed=True), Configuration(Request(2)))
    assert rows == [[2, 2, 2], [2, 2, 2], [0, 0, 0], [0, 0, 0]]
    assert notes == []


def chain():
    """A drains through two rigid pipes, 2 L/h to B and 1 L/h out; B, which holds 1 L, drains at
    3 L/h. No endpoint has a setting, so each moment of the lines solves the groups downstream of the
    store that met its bound only (`Lines._downstream`)."""

    def pipe(name, source, sink, number):
        return flow(name, source, sink, request=q(number, 'L/h'), capacity=q(number, 'L/h'))

    b = Builder(UNITS)
    a = b.entity('a', value('water', 'L', 6, lower=0, upper=100))
    s = b.entity('b', value('water', 'L', 1, lower=0, upper=100))
    b.entity(
        'p', pipe('one', a.water, s.water, 2), pipe('two', a.water, SINK, 1), pipe('three', s.water, SINK, 3)
    )
    return b.finish()


@pytest.mark.parametrize('downstream', [True, False])
def test_the_moments_of_lines_solve_downstream_only_and_give_what_whole_parts_give(downstream, monkeypatch):
    """B falls at 1 L/h and is empty at 1 h; it then passes on the 2 L/h that A gives it. A falls at
    3 L/h and is empty at 2 h, when every pipe stops. The same, whether a moment solves the groups
    downstream of the store that met its bound, or the whole coupled part."""
    from napkin.engine.timeline import lines

    if not downstream:
        original = lines.Lines.__init__

        def whole(self, *args, **kwargs):
            original(self, *args, **kwargs)
            self.closed = False

        monkeypatch.setattr(lines.Lines, '__init__', whole)
    program = chain()
    times = [0, 0.5, 1, 1.5, 2, 3]
    keys = [Key('a', ('water',)), Key('b', ('water',)), Key('p', ('three', 'actual_rate'))]
    record = run(program, Configuration(Request(3)))
    assert record.failure is None
    a, s, three = (reading.values for reading in read(record, program, keys, times))
    assert list(a) == pytest.approx([6, 4.5, 3, 1.5, 0, 0])
    assert list(s) == pytest.approx([1, 0.5, 0, 0, 0, 0])
    assert list(three) == pytest.approx([3, 3, 2, 2, 0, 0])
    oracle, _ = run_of(program, Configuration(Request(3)))
    for key, found in zip(keys, (a, s, three)):
        assert list(found) == pytest.approx([float(value_at(oracle, program, key, t)) for t in times])


def ring(ticks=0):
    """Two empty tanks that pass water to each other through pipes that ask 1 L/h within 1/2 L/h; with
    `ticks`, a ticker that counts that many quarters of an hour, at moments that do not touch the ring."""
    b = Builder(UNITS)
    first = b.entity('first', value('water', 'L', 0, lower=0, upper=10)).water
    second = b.entity('second', value('water', 'L', 0, lower=0, upper=10)).water
    b.entity(
        'pipes',
        flow('there', first, second, request=q(1, 'L/h'), capacity=q(0.5, 'L/h')),
        flow('back', second, first, request=q(1, 'L/h'), capacity=q(0.5, 'L/h')),
    )
    if ticks:
        count = after(q(0.25, 'h'), assign(this.count, this.count + q(1, 'L')))
        b.entity('ticker', value('count', 'L', 0), event('tick', *[count] * ticks))
        b.setup(start(named('ticker').tick))
    return b.finish()


@pytest.mark.parametrize('ticks', [0, 3], ids=['alone', 'beside a ticker'])
@pytest.mark.parametrize('method', ['lines', 'component', 'sparse'])
def test_each_method_traces_the_note_of_rule_e_with_its_answer(method, ticks):
    """The pipes of the ring (`ring`) can carry any common rate up to 1/2 L/h round it: rule E has more
    than one answer, and the greatest, 1/2 L/h, is theirs (the ruling R2), with its note, as in the
    reference. Each method traces the note with its answer: the lines at each moment that touches their
    set (`Lines._noted`), and the component and the sparse integrator, which make an instant of the
    network at each evaluation, with the decision of a segment (`Sparse._noted_sharing`). The trace has
    one entry `settle`, at 0 h of the first flow of the part, whose note names the stores and the flows
    of the part. The moments of a ticker leave the ring's set and its decision as they are
    (`Way.stands`): no method traces the note again there."""
    program = ring(ticks)
    record = run(program, Configuration(Request(1), method=method))
    assert record.failure is None
    keys = [Key('pipes', (name, 'actual_rate')) for name in ('there', 'back')]
    assert [list(row.values) for row in read(record, program, keys, [0, 0.5])] == [[0.5, 0.5]] * 2
    oracle, failed = run_of(program, Configuration(Request(1)))
    assert failed is None
    assert [value_at(oracle, program, key, 0) for key in keys] == [0.5, 0.5]
    (entry,) = [entry for entry in record.entries('settle') if entry.detail('sharing')]
    assert (entry.t, entry.part) == (0, 'pipes.there')
    note = entry.detail('sharing')
    assert note.startswith(sharing.GREATEST_NOTE)
    assert all(name in note for name in ('first.water', 'second.water', 'pipes.there', 'pipes.back'))
