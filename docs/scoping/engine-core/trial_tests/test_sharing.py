"""The shares of the trial core: the proof of one state against the exact search, and arms against closed forms."""

import math
import random

import pytest

from napkin.engine import SimulationError, read
from napkin.model.compile import compile_text
from tests.engine.random_programs import UNITS
from tests.trial.test_rests import resumed
from trial import door
from trial.allocate import Sharing


def instant(seed, together=False):
    """A set of a few flows of each kind between a few stocks, with bounds, capacities, requests and ranks. The legs
    of a flow are `together` where most of them are at one end."""
    r = random.Random(seed)
    n, small = r.randint(1, 4), r.random() < 0.4

    def amount():
        return float(r.choice([0.5, 1, 1, 2, 3])) if small else r.uniform(0.1, 3)

    def end():
        return r.randrange(n) if r.random() < 0.7 else -1

    kinds, connections, source, sink, requests, capacities = [], [], [], [], [], []

    def add(a, b, request, capacity):
        source.append(a)
        sink.append(b)
        requests.append(request)
        capacities.append(capacity)
        return len(source) - 1

    for _ in range(r.randint(2, 7)):
        kind = r.choices(['route', 'legs', 'directed'], [0.15, 0.4 if together else 0.2, 0.65])[0]
        if kind == 'route' and n > 1:
            (a, b), q, c = (
                r.sample(range(n), 2),
                r.choice([-1, 0, 1]) * amount(),
                r.choice([math.inf, amount()]),
            )
            js = [add(a, b, max(q, 0.0), c), add(b, a, max(-q, 0.0), c)]
        else:
            kind, js = ('directed' if kind == 'route' else kind), []
            at_one = r.randrange(n)
            for _ in range(r.randint(1, 3) if kind == 'legs' else 1):
                a, b = end(), end()
                if together and kind == 'legs' and r.random() < 0.8:
                    a, b = at_one, -1
                b = -1 if a == b else b
                js.append(
                    add(a, b, amount() if r.random() < 0.9 else 0.0, r.choice([math.inf, math.inf, amount()]))
                )
        kinds.append(kind)
        connections.append(js)
    at, owner = {}, {j: k for k, js in enumerate(connections) for j in js}
    for j, ends in enumerate(zip(source, sink)):
        for side, e in enumerate(ends):
            if e >= 0:
                at.setdefault((side, e), []).append(j)
    limits, wants, tiers = {}, {}, {}
    for e, js in at.items():
        if r.random() < 0.25:
            limits[e] = 2 * amount()
        if r.random() < 0.15 and all(kinds[owner[j]] != 'route' for j in js):
            wants[e] = 2 * amount()
        if r.random() < 0.25 and len(js) > 1:
            tiers[e] = [[j] for j in r.sample(js, r.randint(1, len(js)))]
    bounds = [[s for s in range(n) if r.random() < part] for part in (0.45, 0.35)]
    names = [f'f{k}' for k in range(len(kinds))], [f's{s}' for s in range(n)]
    return Sharing(*names, kinds, connections, source, sink, tiers), (
        requests,
        capacities,
        limits,
        wants,
        *bounds,
    )


@pytest.mark.parametrize('together', [False, True])
def test_a_state_with_a_proof_is_the_only_one_that_the_exact_search_finds(together):
    proved = 0
    for seed in range(500):
        made, amounts = instant(seed, together)
        found = made.known(*amounts)
        if found is None:
            continue
        proved += 1
        try:
            values = made.searched(*amounts)
        except SimulationError as error:
            raise AssertionError(seed) from error
        assert not [words for words in made.notes if 'too large' not in words], seed
        made.notes.clear()
        assert found.values == pytest.approx(values, rel=1e-8, abs=1e-8), seed
    assert proved > 300


def test_a_changed_bound_gives_what_a_new_solution_gives():
    for seed in range(300):
        made, (*settings, lower, upper) = instant(seed)
        r = random.Random(seed)
        for _ in range(4):
            s = r.randrange(len(made.stocks))
            side = r.choice([lower, upper])
            side.remove(s) if s in side else side.append(s)
            try:
                want = instant(seed)[0].solve(*settings, lower, upper).values
            except SimulationError:
                break
            assert made.solve(*settings, lower, upper).values == pytest.approx(want, rel=1e-12, abs=1e-12), (
                seed
            )


@pytest.fixture
def counted(monkeypatch):
    """The exact searches of a run."""
    count = []
    search = Sharing.searched
    monkeypatch.setattr(Sharing, 'searched', lambda self, *amounts: count.append(1) or search(self, *amounts))
    return count


def levels(body, times, names, horizon=2):
    model = compile_text(f'scenario "x"\n    horizon {horizon} h\n{body}', UNITS)
    record = door.run(model.program, model.configuration)
    assert record.failure is None
    return [list(found.values) for found in read(record, model.program, names, times)]


def test_shares_in_proportion_to_moving_requests(counted):
    """Two requests 1 + t and 3 - t share 2 L/h: they get (1 + t) / 2 and (3 - t) / 2."""
    body = """a:
    from_: L = 100 L in [0 L,]
        outflow.capacity = 2 L/h
        outflow.allocation = proportional()
    one: L = 0 L in [0 L,]
    two: L = 0 L in [0 L,]
    flow f: this.from_ -> this.one
        request = formula(1 L/h + t * 1 L/h / (1 h))
    flow g: this.from_ -> this.two
        request = formula(3 L/h - t * 1 L/h / (1 h))
"""
    times = [0.3, 1.1, 2.0]
    one, two = levels(body, times, ['a.one', 'a.two'])
    assert one == pytest.approx([(t + t * t / 2) / 2 for t in times], rel=1e-8)
    assert two == pytest.approx([(3 * t - t * t / 2) / 2 for t in times], rel=1e-8)
    assert not counted


def test_a_rank_whose_marginal_member_changes(counted):
    """Three members ask 2 t each, in ranks, of 3 L/h: from 0.5 h on the last gets less, from 0.75 h on nothing,
    and from 1.5 h on the second gets nothing too."""
    flows = '\n'.join(
        f"""    n{k}: L = 0 L in [0 L,]
    flow f{k}: this.from_ -> this.n{k}
        request = formula(t * 2 L/h / (1 h))"""
        for k in range(3)
    )
    body = f"""a:
    from_: L = 100 L in [0 L,]
        outflow.capacity = 3 L/h
        outflow.allocation = priority(this.f0, this.f1, this.f2)
{flows}
"""
    first, second, third = (values[0] for values in levels(body, [2.0], ['a.n0', 'a.n1', 'a.n2']))
    # f0 = min(2t, 3); f1 = min(2t, 3 - f0); f2 = the rest of 3, up to 2t.
    assert first == pytest.approx(1.5**2 + 3 * 0.5, rel=1e-8)
    assert second == pytest.approx(0.75**2 + (3 * 0.75 - (1.5**2 - 0.75**2)), rel=1e-8)
    assert third == pytest.approx(0.5**2 + (3 * 0.25 - 2 * (0.75**2 - 0.5**2)), rel=1e-8)
    assert not counted


def test_a_ring_of_full_stocks_passes_a_moving_inflow_on(counted):
    """Each stock of a ring is full, so what comes in goes on to the next one, and out at the one place that can take
    more than it asks: the end gets all that comes in."""
    body = """a:
    x: L = 1 L in [0 L, 1 L]
    y: L = 1 L in [0 L, 1 L]
    z: L = 1 L in [0 L, 1 L]
    end: L = 0 L in [0 L,]
    flow come: SOURCE -> this.x
        request = formula(1 L/h + t * 1 L/h / (1 h))
    flow f: this.x -> this.y
        request = 0.5 L/h
    flow g: this.y -> this.z
        request = 0.5 L/h
    flow back: this.z -> this.x
        request = 0.25 L/h
        capacity = 0.25 L/h
    flow go: this.z -> this.end
        request = 0.1 L/h
"""
    ((end,), (x,)) = levels(body, [2.0], ['a.end', 'a.x'])
    assert end == pytest.approx(4.0, rel=1e-8)
    assert x == pytest.approx(1.0, rel=1e-12)
    assert not counted


def test_a_route_that_an_empty_stock_pulls_against_its_request(counted):
    """The route asks to carry water out of an empty stock that nothing else fills: it brings what the outflow takes,
    which moves."""
    body = """a:
    full: L = 100 L in [0 L,]
    empty: L = 0 L in [0 L,]
    end: L = 0 L in [0 L,]
    flow r: this.empty <-> this.full
        request = 1 L/h
    flow go: this.empty -> this.end
        request = formula(1 L/h + t * 1 L/h / (1 h))
"""
    ((end,), (full,)) = levels(body, [2.0], ['a.end', 'a.full'])
    assert end == pytest.approx(4.0, rel=1e-8)
    assert full == pytest.approx(96.0, rel=1e-8)
    assert not counted


def test_a_route_that_its_ends_could_turn(counted):
    """An empty stock gets 1 L/h and sends 1 L/h on. A pump takes t from it, and it asks its ways in for that. The
    pump is one of them if it turns, but then the stock lacks nothing. So the pump does not turn."""
    body = """a:
    low: L = 0 L in [0 L,]
    side: L = 50 L in [0 L,]
    out: L = 0 L
    flow in_: SOURCE -> this.low
        request = 1 L/h
    flow pump: this.low <-> this.side
        request = formula(t * 1 L/h / (1 h))
    flow use: this.low -> this.out
        request = 1 L/h
"""
    side, out = levels(body, [1.0, 2.0], ['a.side', 'a.out'])
    assert side == pytest.approx([50.5, 52.0], rel=1e-9)
    assert out == pytest.approx([1.0, 2.0], rel=1e-9)


def test_a_stock_that_leaves_its_bound_leaves_the_rates_as_they_are():
    """The pump asks for 1.2 L/h out of `side`, which is empty, so it waits. When `tank` is full, its three ways out
    share the 2 L/h: 8/15, 14/15 and 8/15. So `side` fills. With water there the pump could also turn and carry its
    1.2 L/h into the full tank. But nothing asks it to: the motion goes on in the state that it has."""
    body = """a:
    tank: L = 0 L in [0 L, 4 L]
    side: L = 0 L in [0 L, 50 L]
    flow come: SOURCE -> this.tank
        request = 2 L/h
    flow drain: this.tank -> SINK
        request = 0 L/h
        capacity = 3 L/h
    flow use: this.tank -> SINK
        request = 0.4 L/h
    flow pump: this.tank <-> this.side
        request = -1.2 L/h
        capacity = 2.3 L/h
"""
    (side,) = levels(body, [3.5, 8.0], ['a.side'], horizon=10)
    assert side == pytest.approx([8 / 15, 8 / 15 * 5.5], rel=1e-9)


def test_a_push_that_could_turn_a_route_ends_the_one_answer():
    """`full` stays full while 1 L/h by the link and 0.5 L/h by the fill ask into it and the drain takes 1 - t / 2. From
    1 h on the drain takes less than the fill alone brings. So there is a second state: the fill turns the link, which
    carries 0.5 - (1 - t / 2) away. Neither state is the greatest, and the run ends there."""
    body = """a:
    full: L = 12 L in [0 L, 12 L]
    other: L = 20 L in [0 L,]
    flow link: this.full <-> this.other
        request = -1 L/h
    flow drain: this.full -> SINK
        request = formula(1 L/h - 1 L/h * (t / (2 h)))
    flow fill: SOURCE -> this.full
        request = 0.5 L/h
"""
    model = compile_text(f'scenario "x"\n    horizon 1.5 h\n{body}', UNITS)
    record = door.run(model.program, model.configuration)
    assert record.failure.detail('kind') == 'sharing_undetermined'
    assert float(record.end) == pytest.approx(1.0, rel=1e-8)


LEGS = """a:
    pool: L = 0 L in [0 L,]
    used: L = 0 L in [0 L,]
    pumped: L = 0 L in [0 L,]
    flow feed: SOURCE -> this.pool
        request = 1 L/h
        capacity = 1 L/h
    flow use: this.pool -> this.used
        request = 5 L/h
    flow pump:
        flow draw: this.pool -> this.pumped
            request = 2 L/h
        flow back: SOURCE -> this.pool
            request = formula({})
"""


def test_a_flow_with_legs_begins_to_bring_more_than_it_takes():
    """The pump takes 2 and brings 1 + t. Until 1 h it is a net draw on the empty pool, and both draws get the part f
    with 5 f + 2 f = 1 + (1 + t) f, so f = 1 / (6 - t). From 1 h on it is a net gain, so nothing holds it: it runs in
    full, and the use gets 1 + (1 + t) - 2 = t."""
    used, pumped = levels(LEGS.format('1 L/h + 1 L/h * (t / (1 h))'), [1.0, 2.0], ['a.used', 'a.pumped'])
    part = math.log(6 / 5)
    assert used == pytest.approx([5 * part, 5 * part + 1.5], rel=1e-7)
    assert pumped == pytest.approx([2 * part, 2 * part + 2], rel=1e-7)


def test_a_flow_with_legs_begins_to_take_more_than_it_brings():
    """The pump takes 2 and brings 3 - t: in full until 1 h, where the use gets 2 - t; then f = 1 / (4 + t)."""
    used, pumped = levels(LEGS.format('3 L/h - 1 L/h * (t / (1 h))'), [1.0, 2.0], ['a.used', 'a.pumped'])
    part = math.log(6 / 5)
    assert used == pytest.approx([1.5, 1.5 + 5 * part], rel=1e-7)
    assert pumped == pytest.approx([2, 2 + 2 * part], rel=1e-7)


def test_the_net_of_a_flow_with_legs_changes_its_sign_at_a_junction():
    """`one` brings 2 and takes 1; `two` brings 1 + t and takes 2. Until 1 h `two` takes the net 1 - t and `one` brings
    just that. From 1 h on both bring more than they take, and nothing can pass."""
    body = """a:
    node: L = 0 L in [0 L, 0 L]
    end: L = 0 L in [0 L,]
    flow one:
        flow bring: SOURCE -> this.node
            request = 2 L/h
        flow take: this.node -> this.end
            request = 1 L/h
    flow two:
        flow bring: SOURCE -> this.node
            request = formula(1 L/h + 1 L/h * (t / (1 h)))
        flow take: this.node -> SINK
            request = 2 L/h
"""
    (end,) = levels(body, [0.5, 1.0, 2.0], ['a.end'])
    assert end == pytest.approx([0.375, 0.5, 0.5], rel=1e-7)


@pytest.mark.parametrize('asked', ['-1 L/h', 'formula(0 L/h - 1 L/h * (t / (1 h)))'])
def test_a_stock_that_nothing_asks_is_not_taken_as_free_where_that_leaves_no_answer(asked):
    """The route q between two junctions asks nothing. With k free, q could bring j whatever the use wants, and there is
    no one answer. But k is empty and nothing fills it: q carries nothing, and the use pulls its 0.5 L/h out of the tank
    through r, against the request of r."""
    body = f"""a:
    tank: L = 50 L in [0 L, 90 L]
    j: L = 0 L in [0 L, 0 L]
    k: L = 0 L in [0 L, 0 L]
    end: L = 0 L in [0 L,]
    flow r: this.tank <-> this.j
        request = {asked}
    flow use: this.j -> this.end
        request = 0.5 L/h
    flow q: this.j <-> this.k
"""
    end, tank = levels(body, [1.0], ['a.end', 'a.tank'], horizon=1)
    assert end + tank == pytest.approx([0.5, 49.5], rel=1e-9)


def test_two_ways_to_set_the_levels_where_only_one_has_an_inverse():
    """The mixer brings a = 4 - 2 t - 2 t^2 and takes b = 2 + 4 t (1 - t) of a stock that is empty, whose outflow
    carries C = 1 + 8 t (1 - t) at most. `use` gets what the mixer leaves, so the part f of the mixer solves
    f b + f (a - b) = C: f = C / a, until a = b at (3 - sqrt(5)) / 2 h. After that nothing comes."""
    u = '(t / (1 h))'
    body = f"""a:
    tank: L = 0 L in [0 L, 900 L]
        outflow.capacity = formula(1 L/h + 8 L/h * {u} * (1 - {u}))
    flow mixer:
        flow one: SOURCE -> this.tank
            request = formula(max(0 L/h, 3 L/h - 2 L/h * {u} * {u}))
        flow two: SOURCE -> this.tank
            request = formula(max(0 L/h, 1 L/h - 2 L/h * {u}))
        flow out: this.tank -> SINK
            request = formula(2 L/h + 4 L/h * {u} * (1 - {u}))
    flow use: this.tank -> SINK
        request = formula(3 L/h - 1 L/h * {u})
"""
    part, use = levels(body, [0.2, 0.45], ['a.mixer.served_fraction', 'a.use.actual_rate'], horizon=1)
    assert part == pytest.approx([2.28 / 3.52, 0], abs=1e-9)
    assert use == pytest.approx([2.28 / 3.52 * 0.88, 0], abs=1e-9)


def test_a_rate_that_comes_to_zero_is_the_same_zero_after_a_resume():
    """The pump brings 1 L/h to `far` and 1.5 L/h to `near`, which is full after 0.075 h: its two pipes then carry the
    1.5 L/h away by the one that can. From 1 h on `far` is full, so the pump stands and the pipes carry 0.0: a float, as
    at the start, also where an event makes one of them ask."""
    resumed("""scenario "x"
    horizon 6 h
plant:
    far: L = 0 L in [0 L, 1 L]
        inflow.request = 1 L/h
    empty: L = 0 L in [0 L, 1.5 L]
    full: L = 4.5 L in [3 L, 4.5 L]
    near: L = 0.8875 L in [0 L, 1 L]
    flow drain: this.near -> SINK
    flow pipe: this.near -> this.full
    flow pump:
        flow one: SOURCE -> this.far
            request = 1 L/h
        flow two: SOURCE -> this.near
            request = 1.5 L/h
    flow spare: this.empty -> this.far
    poke = event():
        when t >= 4 h:
            this.poke.start()
        after 0 h:
            this.pipe.request = 0.5 L/h
""")


def test_a_request_of_an_endpoint_and_a_face_that_both_set_the_ways_out_of_a_stock():
    """`on` and `back` make a circle through two junctions. With nothing in it, `b` asks 2 L/h of its ways out, which
    share the 0 L/h that come. With 2 L/h in it, `back` has its capacity, `b` asks no more of `waste`, and `on` brings the
    2 L/h of `back` on. Each flow carries at least as much there, so that is the answer."""
    body = """a:
    a: L = 0 L in [0 L, 0 L]
    b: L = 0 L in [0 L, 0 L]
        outflow.request = 2 L/h
    flow back: this.b -> this.a
        capacity = 2 L/h
    flow waste: this.b -> SINK
        capacity = 6 L/h
    flow on: this.a -> this.b
        request = 4 L/h
        capacity = 4 L/h
"""
    names = ['a.back.actual_rate', 'a.waste.actual_rate', 'a.on.actual_rate']
    assert levels(body, [0.5], names) == [[2.0], [0.0], [2.0]]


@pytest.mark.parametrize(('capacity', 'answers'), [('capacity = 12 L/h', 0), ('capacity = 13 L/h', 1)])
def test_a_junction_whose_two_sides_want_the_same(capacity, answers):
    """The main brings 12 L/h, which is what the use takes. Where 12 is all that the use can take, the junction can also
    take v less of the main and as much of the spare, for each v up to 2: then the main and the spare have the same 2 L/h
    beyond their requests of 8 and 0. No state is the greatest. Where the use can take more, the face of the junction does
    not limit the main, as something that it feeds is not at its limit."""
    body = f"""a:
    node: L = 0 L in [0 L, 0 L]
    tank: L = 100 L in [0 L, 200 L]
        outflow.request = 12 L/h
    flow spare: SOURCE -> this.node
        capacity = 5 L/h
    flow main: this.tank -> this.node
        request = 8 L/h
        capacity = 20 L/h
    flow use: this.node -> SINK
        request = 12 L/h
        {capacity}
"""
    model = compile_text(f'scenario "x"\n    horizon 1 h\n{body}', UNITS)
    record = door.run(model.program, model.configuration)
    if not answers:
        assert record.failure.detail('kind') == 'sharing_undetermined'
        return
    assert record.failure is None
    ((main,), (spare,)) = levels(body, [0.5], ['a.main.actual_rate', 'a.spare.actual_rate'])
    assert (main, spare) == (12.0, 0.0)


def test_two_nets_that_come_to_zero_at_the_end_of_the_run():
    """The net of `one` at the junction is 8 t (1 - t), and that of `two` is 2 + t^2 - (0.5 + 2.5 t) = (1 - t) (1.5 - t).
    Both bring more than they take, so nothing passes, up to 1 h, where both are zero and the run ends."""
    u = '(t / (1 h))'
    body = f"""a:
    node: L = 0 L in [0 L, 0 L]
    side: L = 450 L in [0 L, 900 L]
    flow one:
        flow take: this.node -> SINK
            request = 1 L/h
        flow bring: SOURCE -> this.node
            request = formula(1 L/h + 8 L/h * {u} * (1 - {u}))
    flow two:
        flow bring: SOURCE -> this.node
            request = formula(2 L/h + 1 L/h * {u} * {u})
        flow take: this.node -> this.side
            request = formula(0.5 L/h + 2.5 L/h * {u})
"""
    assert levels(body, [0.5, 1.0], ['a.side'], horizon=1) == [[450.0, 450.0]]


def test_a_circle_whose_junction_takes_from_one_way_in_what_it_pulls_by_the_other():
    """What leaves `b` is 3 L/h. `on` can bring 2 L/h of it, as the return has 4/6 of the 3. But `on` can also bring v
    less, for each v up to 0.5: then the return, which only `on` carries off, is v less, the use v more, and `b` pulls v
    more from the spare, whose amount beyond its request is still not above that of `on`. No state is the greatest."""
    body = """a:
    a: L = 0 L in [0 L, 0 L]
    b: L = 0 L in [0 L, 0 L]
        outflow.capacity = 3 L/h
        outflow.request = 4 L/h
    flow on: this.a -> this.b
        capacity = 3 L/h
    flow spare: SOURCE -> this.b
        request = 0 L/h
    flow back:
        flow only: this.b -> this.a
            request = 4 L/h
    flow use: this.b -> SINK
        request = 2 L/h
        capacity = 7 L/h
"""
    model = compile_text(f'scenario "x"\n    horizon 1 h\n{body}', UNITS)
    assert door.run(model.program, model.configuration).failure.detail('kind') == 'sharing_undetermined'
