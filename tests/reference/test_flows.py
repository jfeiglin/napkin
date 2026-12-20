"""Flows that no solver determines: each endpoint shares among its own flows by its own rule.

The rows of the acceptance table of `spec.md` on local allocation, reversible routes, flows with
legs and flows that join and leave during a run. The expected numbers are the spec's, or worked by
hand in the docstring of the test."""

from fractions import Fraction as F

import pytest

from tests.reference.errors import NotCovered, RunFailed
from tests.reference.model import (
    SINK,
    SOURCE,
    Endpoint,
    Model,
    N,
    after,
    count,
    event,
    flow,
    formula,
    fsum,
    if_,
    leg,
    legs,
    lit,
    priority,
    proportional,
    route,
    set_,
    solver,
    start,
    t,
    this,
    until,
    value,
)
from tests.reference.run import Run


def test_tank_empties_at_two_hours_forty():
    """8 L at 3 L/h (capacity 5 L/h) empties at 8/3 h; then the rate is 0 and the settings stay."""
    m = Model()
    m.entity('tank', fields=[value('water', 8, 0, 20, readonly=True)])
    m.entity('clinic', flows=[flow('delivery', N.tank.water, SINK, capacity=5, request=3)])
    r = Run(m, horizon=4).run()
    assert r.read(N.clinic.delivery.actual_rate, 0) == 3
    assert r.read(N.tank.water, 2) == 2
    assert F(8, 3) in [f.t for f in r.frames]
    assert r.read(N.tank.water, F(8, 3)) == 0
    assert r.read(N.clinic.delivery.actual_rate, F(8, 3)) == 0
    assert r.read(N.clinic.delivery.capacity, 4) == 5
    assert r.read(N.clinic.delivery.request, 4) == 3
    assert r.conservation()['balanced']


@pytest.mark.parametrize('upper', [False, True], ids=['source-floor', 'destination-capacity'])
@pytest.mark.parametrize('extra', [0, F(1, 10**12)], ids=['at-band-edge', 'outside-band'])
def test_a_bound_band_changes_allocation_and_preserves_the_authored_balance(upper, extra):
    # The scale of 1,000 gives this stock a comparison band of exactly 1/1,000,000.
    distance = F(1, 10**6) + extra
    initial = 10 - distance if upper else distance
    m = Model()
    m.entity('tank', fields=[value('water', initial, 0, 10, scale=lit(1000))])
    source, destination = (SOURCE, N.tank.water) if upper else (N.tank.water, SINK)
    m.entity('plant', flows=[flow('pipe', source, destination, request=1)])
    r = Run(m, horizon=1).run()
    assert r.read(N.plant.pipe.actual_rate, 0) == (1 if extra else 0)
    assert r.read(N.tank.water, 0) == initial
    assert r.read(N.tank.water, 1) == ((10 if upper else 0) if extra else initial)
    assert r.conservation()['balanced']


def test_a_grouped_empty_contact_puts_the_stock_on_its_bound_and_books_the_residue():
    """The scheduled event at 2.6666666666 h groups with the contact of a with its lower bound at
    8/3 h, where a holds a crumb of 1e-10 L. The contact puts a on 0 L: the crumb is the residue of the
    contact (docs/design/decisions.md, change 37), and the pipe carried what its rate gave."""
    at = F('2.6666666666')
    crumb = 4 - F(3, 2) * at
    m = Model()
    m.entity('a', fields=[value('stock', 4, 0, 4)])
    m.entity('b', fields=[value('stock', 9, 0, 9)])
    m.entity(
        'plant',
        flows=[
            flow('pipe', N.a.stock, N.b.stock, capacity=F(3, 2), request=F(3, 2)),
            flow('use', N.b.stock, SINK, capacity=F(3, 2), request=F(3, 2)),
        ],
        events=[event('tick', steps=[after(at)])],
    )
    m.setup.append(start(N.plant.tick))
    run = Run(m, horizon=4).run()
    assert not [entry for entry in run.trace if entry.kind == 'near-tie']
    assert crumb == F(1, 10**10) and run.residues() == {'a.stock': -crumb}
    for end in (at, F(3), F(4)):
        assert run.read(N.a.stock, end) == 0
        assert run.read(N.b.stock, end) == 9 - F(3, 2) * (end - at)
        assert run.read(N.plant.pipe.actual_rate, end) == 0
    assert run.conservation()['balanced']


def gate_near_a_clock(direction, scale, room):
    """A stock that starts 1e-10 L behind 0 L and moves at 1 L/h toward a gate at 1 L (`direction` 1)
    or -1 L (-1), so that it reaches the gate 1e-10 h after a clock at 1 h; with the scale `scale`;
    run to 1 h."""
    crumb = F(1, 10**10)
    m = Model()
    stock = N.yard.water
    source, destination = (SOURCE, stock) if direction > 0 else (stock, SINK)
    wait = until(stock >= 1) if direction > 0 else until(stock <= -1)
    m.entity(
        'yard',
        fields=[value('water', -direction * crumb, scale=lit(scale))],
        flows=[flow('pipe', source, destination, request=1, capacity=1 + room)],
        events=[event('watch', steps=[wait]), event('clock', steps=[after(1)])],
    )
    m.setup += [start(N.yard.watch), start(N.yard.clock)]
    return Run(m, horizon=1).run()


@pytest.mark.parametrize('direction', [-1, 1], ids=['drain', 'fill'])
@pytest.mark.parametrize('room', [F(1, 9), 0], ids=['room', 'no-room'])
def test_a_grouped_contact_puts_the_stock_on_its_threshold_whatever_the_room_of_its_pipe(direction, room):
    """At 1 h the stock is 1e-10 from its threshold, and the clock groups the contact with it. The
    contact puts the stock on the threshold, whether or not its pipe has room to carry the
    difference: the 1e-10 is the residue of the contact (change 37). With the scale 1 L the band of
    the gate, 1e-9 L, lasts 1e-9 h at 1 L/h, less than the crossing tolerance: the contact is the
    root."""
    crumb = F(1, 10**10)
    stock = N.yard.water
    run = gate_near_a_clock(direction, 1, room)
    assert run.read(stock, 1) == direction
    assert run.residues() == {'yard.water': direction * crumb}
    assert run.conservation()['balanced']
    assert not [e for e in run.trace if e.kind == 'near-tie']


@pytest.mark.parametrize('direction', [-1, 1], ids=['drain', 'fill'])
@pytest.mark.parametrize('room', [F(1, 9), 0], ids=['room', 'no-room'])
def test_a_gate_releases_where_the_stock_enters_the_band_of_its_threshold(direction, room):
    """With the scale 1000 L the band of the gate is 1e-6 L, which lasts 1e-6 h at 1 L/h, more than
    the crossing tolerance: the gate releases where the stock enters it (docs/language/numerics.md,
    "The band rule"), 1e-6 h before its root at 1 h + 1e-10 h, and not at the clock. The stock keeps
    its level there (docs/design/decisions.md, change 46): it is 1e-10 L short of the threshold at
    1 h, and no contact puts it on the threshold."""
    crumb = F(1, 10**10)
    stock = N.yard.water
    run = gate_near_a_clock(direction, 1000, room)
    assert run.times('release') == [1 + crumb - F(1, 10**6)]
    assert run.read(stock, 1) == direction * (1 - crumb)
    assert run.residues() == {}
    assert run.conservation()['balanced']


def test_a_quadratic_stock_goes_on_its_threshold_at_a_grouped_contact():
    """Water is t + t², and its threshold raw + raw² with raw = 1 + 1e-10 h: the clock at 1 h groups
    the contact. The contact puts the water on the threshold, and the pipes carry what their rates
    give: the difference is the residue of the contact (change 37)."""
    raw = 1 + F(1, 10**10)
    target = raw + raw**2
    m = Model()
    m.entity(
        'yard',
        fields=[value('water', 0)],
        flows=[
            flow('held', SOURCE, N.yard.water, request=1, capacity=F('1.02')),
            flow('ramp', SOURCE, N.yard.water, request=formula(2 * t)),
        ],
        events=[event('watch', steps=[until(N.yard.water >= target)]), event('clock', steps=[after(1)])],
    )
    m.setup += [start(N.yard.watch), start(N.yard.clock)]
    run = Run(m, horizon=1).run()
    assert run.read(N.yard.water, 1) == target
    assert run.residues() == {'yard.water': target - 2}
    amounts = {row[3]: row[6] for row in run.ledger if row[0] == 'flow'}
    assert amounts == {'yard.held': 1, 'yard.ramp': 1}
    assert run.conservation()['balanced']


def test_a_contact_in_a_wide_window_puts_the_stock_on_its_threshold():
    """Water follows (t-1)² - 9/4 and first reaches zero at 5/2 h. It is at -5/4 L at the start, falls,
    and comes back at 2 h. With a crossing window of 5/2 h and a band of 5/4 L, the horizon at 9/4 h
    groups the contact at 5/2 h: the water goes on 0 L, and the 11/16 L that it misses is the residue
    of the contact (change 37). Each flow carries what its rate gives."""
    m = Model()
    stock = N.yard.water
    m.entity(
        'yard',
        fields=[value('water', -F(5, 4), scale=lit(F(25, 2)))],
        flows=[
            flow('held', SOURCE, stock, request=1, capacity=F(5, 4)),
            flow('ramp', SOURCE, stock, request=formula(2 * t)),
            flow('drain', stock, SINK, request=3),
            flow('signal', SOURCE, SINK, request=formula(if_(stock < 0, 1, 2))),
        ],
    )
    end = F(9, 4)
    run = Run(m, horizon=end, crossing=F(5, 2), rtol=F(1, 10)).run()
    assert [run.read(stock, at) for at in (0, 1, 2)] == [-F(5, 4), -F(9, 4), -F(5, 4)]
    assert run.read(stock, end) == 0
    assert run.residues() == {'yard.water': F(11, 16)}
    amounts = {row[3]: row[6] for row in run.ledger if row[0] == 'flow'}
    assert amounts['yard.held'] == end
    assert amounts['yard.ramp'] == end**2
    assert amounts['yard.drain'] == 3 * end
    assert run.conservation()['balanced']


def reversible(request):
    m = Model()
    m.entity('west', fields=[value('water', 10, 0, 100)])
    m.entity('east', fields=[value('water', 10, 0, 100)])
    m.entity('net', flows=[route('link', N.west.water, N.east.water, request=request)])
    return Run(m, horizon=1).run()


def test_reversible_route_backward():
    """At -3 L/h the forward leg reads 0 and the backward leg 3 L/h; each endpoint holds its leg."""
    r = reversible(-3)
    assert r.read(N.net.link.actual_rate, 0) == -3
    assert r.read(N.net.link.forward.actual_rate, 0) == 0
    assert r.read(N.net.link.backward.actual_rate, 0) == 3
    assert (r.read(N.west.water, 1), r.read(N.east.water, 1)) == (13, 7)
    assert r.read(count(N.west.water.outflow.flows), 0) == 1
    assert r.read(fsum(N.west.water.inflow.flows.actual_rate), 0) == 3
    assert r.read(N.west.water.outflow.actual_rate, 0) == 0


def test_reversible_route_at_zero():
    r = reversible(0)
    assert r.read(N.net.link.forward.actual_rate, 0) == r.read(N.net.link.backward.actual_rate, 0) == 0


def three_requests(cap_at):
    m = Model()
    seven = lit(7)
    m.entity(
        'a',
        fields=[
            value(
                'water',
                1000,
                0,
                1000,
                outflow=Endpoint(request=lit(10), capacity=seven if cap_at == 'source' else None),
            )
        ],
    )
    m.entity(
        'b',
        fields=[
            value(
                'water',
                0,
                0,
                1000,
                inflow=Endpoint(request=lit(6), capacity=seven if cap_at == 'sink' else None),
            )
        ],
    )
    m.entity(
        'net', flows=[flow('pipe', N.a.water, N.b.water, request=8, capacity=7 if cap_at == 'pipe' else None)]
    )
    return Run(m, horizon=1).run()


def test_one_pipe_three_requests():
    """The source, the pipe and the sink request 10, 8 and 6 L/h: the least transfer serving all is 10."""
    r = three_requests(None)
    assert r.read(N.net.pipe.actual_rate, 0) == 10
    assert (r.read(N.b.water, 1), r.read(N.a.water, 1)) == (10, 990)


@pytest.mark.parametrize('cap_at', ['source', 'pipe', 'sink'])
def test_one_pipe_capped_at_seven(cap_at):
    """A hard cap of 7 L/h at any of the three scopes: 7 L/h, and shortfalls of 3, 1 and 0."""
    r = three_requests(cap_at)
    rate = r.read(N.net.pipe.actual_rate, 0)
    assert rate == 7
    assert (10 - rate, 8 - rate, max(0, 6 - rate)) == (3, 1, 0)
    assert (r.read(N.a.water, 1), r.read(N.b.water, 1)) == (993, 7)


def test_junction_carries_through_a_store_held_at_zero():
    """A junction carries 8 W through a store held at [0, 0] Wh."""
    m = Model()
    m.entity(
        'junction',
        fields=[value('power', 0, 0, 0)],
        flows=[flow('supply', SOURCE, this.power, capacity=8), flow('use', this.power, SINK, request=8)],
    )
    r = Run(m, horizon=1).run()
    assert r.read(N.junction.supply.actual_rate, 0) == r.read(N.junction.use.actual_rate, 0) == 8
    assert r.read(N.junction.power, 1) == 0
    c = r.conservation()
    assert c['from_source'] == c['to_sink'] == 8 and c['balanced']


def reservoir(alloc):
    m = Model()
    m.entity(
        'reservoir', fields=[value('water', 20, 0, 20, outflow=Endpoint(capacity=lit(10), allocation=alloc))]
    )
    m.entity('hospital', flows=[flow('delivery', N.reservoir.water, SINK, request=8)])
    m.entity('garden', flows=[flow('delivery', N.reservoir.water, SINK, request=12)])
    r = Run(m, horizon=3).run()
    return r, (r.read(N.hospital.delivery.actual_rate, 0), r.read(N.garden.delivery.actual_rate, 0))


@pytest.mark.parametrize(
    'alloc, expected',
    [(priority(N.hospital.delivery, N.garden.delivery), (8, 2)), (proportional(), (4, 6)), (None, (4, 6))],
    ids=['priority', 'proportional', 'default'],
)
def test_reservoir_limited_to_ten(alloc, expected):
    """A reservoir limited to 10 L/h, requests of 8 and 12: priority 8 and 2, proportional 4 and 6
    (the default); either way 20 L empty in 2 h."""
    r, got = reservoir(alloc)
    assert got == expected
    assert r.read(N.reservoir.water, 2) == 0
    assert 2 in [f.t for f in r.frames]


def test_common_sink_requests_once():
    """A sink requests 6 L/h from main and backup with priority(main, backup); main is capped at 4."""
    m = Model()
    m.entity(
        'clinic',
        fields=[
            value(
                'water',
                0,
                0,
                100,
                inflow=Endpoint(request=lit(6), allocation=priority(N.pipes.main, N.pipes.backup)),
            )
        ],
    )
    m.entity(
        'pipes',
        flows=[flow('main', SOURCE, N.clinic.water, capacity=4), flow('backup', SOURCE, N.clinic.water)],
    )
    r = Run(m, horizon=1).run()
    assert (r.read(N.pipes.main.actual_rate, 0), r.read(N.pipes.backup.actual_rate, 0)) == (4, 2)
    assert r.read(N.clinic.water.inflow.actual_rate, 0) == 6


def test_a_request_on_each_pipe_is_two_claims():
    """The contrast that the spec draws: 6 L/h requested on each pipe is two claims, 4 and 6."""
    m = Model()
    m.entity('clinic', fields=[value('water', 0, 0, 100)])
    m.entity(
        'pipes',
        flows=[
            flow('main', SOURCE, N.clinic.water, capacity=4, request=6),
            flow('backup', SOURCE, N.clinic.water, request=6),
        ],
    )
    r = Run(m, horizon=1).run()
    assert (r.read(N.pipes.main.actual_rate, 0), r.read(N.pipes.backup.actual_rate, 0)) == (4, 6)


def two_junctions(with_c=True, solver_over_four=False, solver_over_feed=False):
    """1 L/h reaches a junction with two pipes of 1 L/h: one serves A, one feeds a second junction
    where B (and C) request 1 L/h; a provider's solver may determine the four requesting rates, or
    the feed alone."""
    m = Model()
    m.entity(
        'first',
        fields=[value('water', 0, 0, 0)],
        flows=[
            flow('feed', SOURCE, this.water, capacity=1),
            flow('to_a', this.water, SINK, request=1),
            flow('onward', this.water, N.second.water, request=1),
        ],
    )
    ends = [flow('to_b', this.water, SINK, request=1)] + (
        [flow('to_c', this.water, SINK, request=1)] if with_c else []
    )
    m.entity('second', fields=[value('water', 0, 0, 0)], flows=ends)
    if solver_over_four:
        inputs = {'a': N.first.to_a, 'onward': N.first.onward, 'b': N.second.to_b, 'c': N.second.to_c}
        solve_for = [N.a.actual_rate, N.onward.actual_rate, N.b.actual_rate, N.c.actual_rate]
        m.entity('provider', solvers=[solver('share', inputs=inputs, solve_for=solve_for)])
    if solver_over_feed:
        inputs, solve_for = {'feed': N.first.feed}, [N.feed.actual_rate]
        m.entity('provider', solvers=[solver('upstream', inputs=inputs, solve_for=solve_for)])
    r = Run(m, horizon=1).run()
    names = [N.first.to_a, N.second.to_b] + ([N.second.to_c] if with_c else [])
    return tuple(r.read(x.actual_rate, 0) for x in names)


def test_two_junctions_share_locally():
    """The first junction sends half down each pipe; the second splits its half: 1/2, 1/4, 1/4.
    Without C, B gets 1/2: adding C changes B's share and not A's."""
    assert two_junctions() == (F(1, 2), F(1, 4), F(1, 4))
    assert two_junctions(with_c=False) == (F(1, 2), F(1, 2))


def test_two_junctions_under_one_solver_share_fairly():
    """One solver over the four requesting flows, with no objective: fair sharing across all of its
    claims gives 1/3 L/h to A, B and C."""
    assert two_junctions(solver_over_four=True) == (F(1, 3), F(1, 3), F(1, 3))


def test_a_solver_of_the_feed_alone_leaves_the_junctions_their_local_sharing():
    """The owner's rule after G2: a solver decides only the rates that it names. One that names the
    feed alone sends its 1 L/h, and the junctions split it as they do without a solver: the claims of
    the pipes, which it does not name, keep their levels of local sharing. 1/2, 1/4, 1/4."""
    assert two_junctions(solver_over_feed=True) == (F(1, 2), F(1, 4), F(1, 4))


def full(flows):
    """A tank of 10 L that is full, with its flows."""
    return dict(fields=[value('water', 10, 0, 10)], flows=flows)


def test_two_full_tanks_in_series_pass_a_transfer_through_both():
    """1 L/h fills the upper tank, which passes 1 L/h to the lower, which drains 1 L/h; both are full.
    Each request is served, and both stay full: the drain makes room in the lower tank, the pipe
    takes it and makes room in the upper one, and the fill takes that."""
    m = Model()
    m.entity('down', **full([flow('drain', this.water, SINK, request=1)]))
    m.entity(
        'up',
        **full(
            [
                flow('fill', SOURCE, this.water, request=1),
                flow('pass_on', this.water, N.down.water, request=1),
            ],
        ),
    )
    r = Run(m, horizon=2).run()
    for x in (N.up.fill, N.up.pass_on, N.down.drain):
        assert r.read(x.actual_rate, 1) == 1
    assert (r.read(N.up.water, 2), r.read(N.down.water, 2)) == (10, 10)


def test_room_passed_upstream_through_two_full_tanks_is_shared_locally():
    """The mirror of the two junctions: a full tank whose drain can take 1 L/h is filled from A and
    by a pipe from a second full tank, which B and C fill; each asks 1 L/h. The first tank shares its
    room of 1 L/h between A and the pipe, 1/2 each; the second shares the 1/2 that the pipe takes
    between B and C, 1/4 each. The claims into the second tank wait for those into the first."""
    m = Model()
    m.entity(
        'first',
        **full([flow('drain', this.water, SINK, capacity=1), flow('from_a', SOURCE, this.water, request=1)]),
    )
    m.entity(
        'second',
        **full(
            [
                flow('onward', this.water, N.first.water, request=1),
                flow('from_b', SOURCE, this.water, request=1),
                flow('from_c', SOURCE, this.water, request=1),
            ],
        ),
    )
    r = Run(m, horizon=1).run()
    found = [
        r.read(x.actual_rate, 0) for x in (N.first.from_a, N.second.onward, N.second.from_b, N.second.from_c)
    ]
    assert found == [F(1, 2), F(1, 2), F(1, 4), F(1, 4)]


def test_a_pipe_between_two_full_tanks_that_nothing_drains_carries_nothing():
    m = Model()
    m.entity('low', **full([]))
    m.entity('high', **full([flow('pass_on', this.water, N.low.water, request=1)]))
    r = Run(m, horizon=1).run()
    assert r.read(N.high.pass_on.actual_rate, 0) == 0 and r.read(N.high.water, 1) == 10


def test_a_ring_of_full_tanks_has_more_than_one_answer():
    """Two full tanks that fill each other: each takes in the room that the other passes on, so every
    rate up to the request of 1 passes around the ring. Rule E has more than one answer, and so has
    one class at each endpoint."""
    m = Model()
    m.entity('x', **full([flow('there', this.water, N.y.water, request=1)]))
    m.entity('y', **full([flow('back', this.water, N.x.water, request=1)]))
    with pytest.raises(NotCovered, match=r'rule E has more than one answer for the flows x\.there, y\.back'):
        Run(m, horizon=1).run()


def test_upstream_supply_first_with_legs():
    """Local sharing across a flow with legs, worked by hand. x is empty and receives 1/h. Its
    outflow shares between a (1/h) and the leg x -> y of `feed` (1/h, with a second leg reserve ->
    used): 1/2 each. y, empty, splits its 1/2 between c and d: 1/4 each."""
    m = Model()
    for name in ('x', 'y', 'a', 'c', 'd', 'used'):
        m.entity(name, fields=[value('stock', 0, 0)])
    m.entity('reserve', fields=[value('stock', 100, 0)])
    m.entity(
        'net',
        flows=[
            flow('supply', SOURCE, N.x.stock, capacity=1),
            flow('a_flow', N.x.stock, N.a.stock, request=1),
            legs(
                'feed',
                leg('there', N.x.stock, N.y.stock, request=1),
                leg('use', N.reserve.stock, N.used.stock, request=1),
            ),
            flow('c_flow', N.y.stock, N.c.stock, request=1),
            flow('d_flow', N.y.stock, N.d.stock, request=1),
        ],
    )
    r = Run(m, horizon=1).run()
    got = {name: r.read(getattr(N, name).stock, 1) for name in ('x', 'y', 'a', 'c', 'd', 'used')}
    assert got == {'x': 0, 'y': 0, 'a': F(1, 2), 'c': F(1, 4), 'd': F(1, 4), 'used': F(1, 2)}


@pytest.mark.parametrize('order', [('x', 'y'), ('y', 'x')])
def test_a_flow_with_legs_spanning_two_endpoints(order):
    """x receives 0.6/h and y 1/h; a takes from x, c from y, and b has a leg at each. At x, a and b
    share 0.6: 0.3 each. b's leg at y is then held at 0.3, and c takes the rest of y: 0.7. The
    order in which x and y are declared changes nothing."""
    m = Model()
    for name in (*order, 'a', 'b', 'b_y', 'c'):
        m.entity(name, fields=[value('stock', 0, 0)])
    m.entity(
        'net',
        flows=[
            flow('sx', SOURCE, N.x.stock, capacity=F(3, 5)),
            flow('sy', SOURCE, N.y.stock, capacity=1),
            flow('a_flow', N.x.stock, N.a.stock, request=1),
            legs(
                'b_flow',
                leg('at_x', N.x.stock, N.b.stock, request=1),
                leg('at_y', N.y.stock, N.b_y.stock, request=1),
            ),
            flow('c_flow', N.y.stock, N.c.stock, request=1),
        ],
    )
    r = Run(m, horizon=1).run()
    got = {name: r.read(getattr(N, name).stock, 1) for name in ('x', 'y', 'a', 'b', 'b_y', 'c')}
    assert got == {'x': 0, 'y': 0, 'a': F(3, 10), 'b': F(3, 10), 'b_y': F(3, 10), 'c': F(7, 10)}


def restore(labor, work, plan=()):
    m = Model()
    m.entity(
        'crew',
        fields=[value('hours', 1000, 0, 1000, outflow=Endpoint(capacity=lit(2))), value('used', 0, 0, 1000)],
    )
    m.entity(
        'site',
        fields=[value('controls_work', 1000, 0, 1000), value('controls_done', 0, 0, 1000)],
        flows=[
            legs(
                'restore',
                leg('labor', N.crew.hours, N.crew.used, request=labor),
                leg('work', this.controls_work, this.controls_done, request=work),
            )
        ],
        events=[event('plan', steps=list(plan))],
    )
    m.setup = [start(N.site.plan)]
    return Run(m, horizon=3).run()


def served(r, at):
    s = N.site.restore
    return (r.read(s.served_fraction, at), r.read(s.labor.actual_rate, at), r.read(s.work.actual_rate, at))


@pytest.mark.parametrize(
    'labor, work, expected',
    [(4, 8, (F(1, 2), 2, 4)), (0, 8, (1, 0, 8)), (0, 0, (0, 0, 0))],
    ids=['half service', 'zero and eight', 'zero and zero'],
)
def test_legs(labor, work, expected):
    """Legs that request 4 and 8 with labor limited to 2: half service, 2 and 4. Legs that request
    0 and 8 with ample capacity: 0 and 8, fraction 1. Legs that request 0 and 0: fraction 0."""
    assert served(restore(labor, work), 0) == expected


@pytest.mark.parametrize('request_rate', [F(-9, 10**10), F(-1, 10**9)])
def test_a_leg_inside_the_band_serves_zero_and_keeps_the_authored_request(request_rate):
    run = restore(request_rate, 2)
    assert run.read(N.site.restore.labor.request, 0) == request_rate
    assert served(run, 0) == (1, 0, 2)
    assert run.read(N.crew.used, 3) == 0
    assert run.read(N.site.controls_done, 3) == 6


def test_a_leg_just_outside_the_band_fails():
    with pytest.raises(RunFailed, match=r'site\.restore\.labor: a request below zero'):
        restore(F(-11, 10**10), 2)


def test_a_leg_request_that_crosses_zero():
    plan = [
        after(1, [set_(N.site.restore.labor.request, 0)]),
        after(1, [set_(N.site.restore.labor.request, 4)]),
    ]
    r = restore(4, 8, plan)
    assert [served(r, at) for at in (F(1, 2), F(3, 2), F(5, 2))] == [
        (F(1, 2), 2, 4),
        (1, 0, 8),
        (F(1, 2), 2, 4),
    ]
    assert r.read(N.site.controls_done, 3) == 4 + 8 + 4


def deliveries():
    deliver = event(
        'deliver', locals=[flow('pipe', this.water, SINK, request=formula(this.pace))], steps=[after(1, [])]
    )
    plan = event(
        'plan',
        steps=[
            after(1, [start(this.deliver)]),  # A runs from 1 h to 2 h
            after(F(3, 2), [set_(this.pace, 5)]),  # at 2.5 h the formula would now give 5
            after(F(1, 2), [set_(this.pace, 2), start(this.deliver)]),  # B runs from 3 h to 4 h
        ],
    )
    m = Model()
    m.entity('tank', fields=[value('water', 100, 0, 100), value('pace', 2)], events=[deliver, plan])
    m.setup = [start(N.tank.plan)]
    return Run(m, horizon=5).run()


def test_flows_created_during_a_run():
    """Deliveries A and B, each owning one pipe of 2 L/h: occurrences 0, 1, 1, 2; current flows 0,
    1, 0, 1. Between A and B the read through A gives its frozen 2 L/h."""
    r = deliveries()
    tank = N.tank
    row = (
        count(tank.deliver.occurrences),
        count(tank.water.outflow.flows),
        fsum(tank.water.outflow.flows.request),
    )
    got = [
        (*(r.read(x, at) for x in row), r.read(tank.water.outflow.actual_rate, at))
        for at in (0.5, 1.5, 2.5, 3.5)
    ]
    assert got == [(0, 0, 0, 0), (1, 1, 2, 2), (1, 0, 0, 0), (2, 1, 2, 2)]
    newest = tank.deliver.occurrences.at(t)
    assert r.read(newest.pipe.request, 2.5) == 2  # A's final request, though pace is now 5
    assert r.read(newest.pipe.actual_rate, 2.5) == 0
    assert r.read(newest.started, 3.5) == 3  # B, the newest start
    assert r.read(tank.water, 5) == 96


def shared_limit():
    deliver = event('deliver', locals=[flow('pipe', this.water, SINK, request=2)], steps=[after(2, [])])
    plan = event('plan', steps=[after(0, [start(this.deliver)]), after(1, [start(this.deliver)])])
    m = Model()
    m.entity(
        'tank',
        fields=[value('water', 100, 0, 100, outflow=Endpoint(capacity=lit(3)))],
        events=[deliver, plan],
    )
    m.setup = [start(N.tank.plan)]
    return m


def rates(r):
    return [
        [v for _, _, v in r.read(N.tank.water.outflow.flows.actual_rate, at).items]
        for at in (0.5, 1.5, 2.5, 3.5)
    ]


def test_a_shared_limit_as_occurrences_join_and_leave():
    """A shared limit of 3 L/h, each occurrence requests 2 L/h: A alone 2; A and B 1.5 each; B alone 2;
    then none."""
    r = Run(shared_limit(), horizon=4).run()
    assert rates(r) == [[2], [F(3, 2), F(3, 2)], [2], []]
    assert r.read(count(N.tank.water.outflow.flows), 3.5) == 0
    assert r.read(N.tank.water, 4) == 100 - (2 + 3 + 2)


def test_each_moment_equals_a_problem_formed_fresh():
    """The published rates equal those of a run that keeps no cache of earlier problems."""

    class NoCache(dict):
        def __setitem__(self, key, value):
            pass

    fresh = Run(shared_limit(), horizon=4)
    fresh.cache = NoCache()
    assert rates(fresh.run()) == rates(Run(shared_limit(), horizon=4).run())


def batch(endpoint, request=2, later=()):
    """An occurrence of `job` whose own store `stock` holds 10 L, with `endpoint` as its outflow;
    two flows, `first` into a and `second` into b, each request `request` (None: nothing). The
    occurrence waits for its store to be empty. At 11 h the plant runs the statements `later`."""
    job = event(
        'job',
        locals=[
            value('stock', 10, 0, outflow=endpoint),
            flow('first', N.stock, this.a, request=request),
            flow('second', N.stock, this.b, request=request),
        ],
        steps=[until(N.stock <= 0)],
    )
    plant = [value('a', 0), value('b', 0), value('limit', 1)]
    m = Model()
    m.entity('plant', fields=plant, events=[job, event('later', steps=[after(11, list(later))])])
    m.setup = [start(N.plant.job), start(N.plant.later)]
    return Run(m, horizon=12)


JOB = N.plant.job.occurrences.at(t)


@pytest.mark.parametrize(
    'endpoint, asks, first, second',
    [
        (Endpoint(capacity=lit(1)), 2, F(1, 2), F(1, 2)),
        (Endpoint(capacity=lit(1), allocation=priority(N.second)), 2, 0, 1),
        (Endpoint(request=lit(1)), None, F(1, 2), F(1, 2)),
    ],
)
def test_an_endpoint_of_an_occurrences_own_store(endpoint, asks, first, second):
    """The store of an occurrence has endpoints as a member's store has. Its 10 L leave at 1 L/h in
    all: a capacity of 1 L/h shared by two requests of 2 L/h gives 1/2 and 1/2 L/h; with
    `priority(second)`, second takes the whole 1 L/h; a request of 1 L/h on the endpoint, whose
    flows ask nothing, is split equally. So at 4 h the store holds 6 L, a holds 4 h * first and b
    4 h * second; the store is empty at 10 h, and the occurrence finishes then."""
    r = batch(endpoint, asks).run()
    assert (r.read(JOB.first.actual_rate, 4), r.read(JOB.second.actual_rate, 4)) == (first, second)
    assert (r.read(JOB.stock, 4), r.read(N.plant.a, 4), r.read(N.plant.b, 4)) == (6, 4 * first, 4 * second)
    assert r.times('done', 'plant.job#0') == [10]
    assert (r.read(N.plant.a), r.read(N.plant.b)) == (10 * first, 10 * second)


def test_the_inflow_of_an_occurrences_own_store():
    """An occurrence's empty store with `inflow.capacity = 1 L/h` receives from two flows out of
    SOURCE that ask 2 L/h each: 1/2 L/h each, so it holds 4 L at 4 h."""
    job = event(
        'job',
        locals=[
            value('stock', 0, 0, inflow=Endpoint(capacity=lit(1))),
            flow('first', SOURCE, N.stock, request=2),
            flow('second', SOURCE, N.stock, request=2),
        ],
        steps=[after(10, [])],
    )
    m = Model()
    m.entity('plant', events=[job])
    m.setup = [start(N.plant.job)]
    r = Run(m, horizon=4).run()
    assert (r.read(JOB.first.actual_rate, 2), r.read(JOB.second.actual_rate, 2)) == (F(1, 2), F(1, 2))
    assert r.read(JOB.stock, 4) == 4


def test_the_endpoint_of_a_finished_occurrence_is_frozen():
    """D7: the capacity `formula(this.limit)` of the store keeps the 1 L/h that it had at the finish
    (10 h) when the limit becomes 5 L/h at 11 h, and a stage that writes it after the finish fails."""
    r = batch(Endpoint(capacity=formula(this.limit)), later=[set_(this.limit, 5)]).run()
    assert (r.read(JOB.stock.outflow.capacity), r.read(N.plant.limit)) == (1, 5)
    write = set_(this.job.occurrences.at(t).stock.outflow.capacity, 3)
    with pytest.raises(RunFailed, match=r'plant\.job#0\.stock\.outflow\.capacity belongs to the finished'):
        batch(Endpoint(capacity=lit(1)), later=[write]).run()


def delivery_table(shared, b_at=0):
    """Two deliveries of 20 L at 10 L/h each, from a shared supply limited to 10 L/h or from batches."""
    if shared:
        locals_ = [flow('pipe', this.supply, N.dest.water, request=10)]
        wait = until(N.dest.water >= N.amount)
    else:
        locals_ = [value('batch', N.amount, 0, N.amount), flow('pipe', N.batch, N.dest.water, request=10)]
        wait = until(N.batch <= 0)
    deliver = event('deliver', params=['amount', 'dest'], locals=locals_, steps=[wait])
    plan = event(
        'plan', steps=[after(0, [start(this.deliver, 20, N.a)]), after(b_at, [start(this.deliver, 20, N.b)])]
    )
    m = Model()
    m.entity('a', fields=[value('water', 0, 0, 100)])
    m.entity('b', fields=[value('water', 0, 0, 100)])
    limit = Endpoint(capacity=lit(10)) if shared else None
    m.entity('site', fields=[value('supply', 40, 0, 40, outflow=limit)], events=[deliver, plan])
    m.setup = [start(N.site.plan)]
    r = Run(m, horizon=5).run()
    done = [e[1] for e in r.trace if e[0] == 'done' and e[2].startswith('site.deliver')]
    return r, done


def at_a_and_b(r, at):
    return r.read(N.a.water, at), r.read(N.b.water, at)


def test_delivery_table():
    """Separate batches: 10 and 10 at 1 h, both done at 2 h. A shared supply: 5 and 5, done at 4 h.
    B a hour later: 10 and 0 at 1 h, then 15/5, 20/10 and 20/20, done at 3 h and 4 h."""
    r, done = delivery_table(False)
    assert at_a_and_b(r, 1) == (10, 10) and done == [2, 2]
    r, done = delivery_table(True)
    assert at_a_and_b(r, 1) == (5, 5) and done == [4, 4]
    r, done = delivery_table(True, b_at=1)
    assert [at_a_and_b(r, h) for h in (1, 2, 3, 4)] == [(10, 0), (15, 5), (20, 10), (20, 20)]
    assert done == [3, 4] and r.conservation()['balanced']
