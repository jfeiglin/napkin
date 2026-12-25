"""The shares of the trial core: the proof of one state against the exact search, and arms against closed forms."""

import math
import random

import pytest

from napkin.engine import SimulationError, read
from napkin.model.compile import compile_text
from tests.engine.random_programs import UNITS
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
