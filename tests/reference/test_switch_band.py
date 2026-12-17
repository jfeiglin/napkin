"""A raw zero inside a moving comparison band cannot change a followed request. A moment inside the band
of a switch that the state reached from one side keeps that side."""

from decimal import Decimal
from fractions import Fraction

import pytest

from napkin.model.compile import compile_text
from napkin.program.config import Configuration, Request
from napkin.program.record import Key
from tests.comparison_bands import band, band_samples
from tests.reference.from_program import run_of, value_at

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}
TOTAL = Key('box', ('total',))
TEN_UNIT_BAND = Decimal(str(band_samples(Configuration(Request(1)), 10, multiples=(1,))[0]))
MODEL = """scenario "An in-band clock crossing"
    horizon {horizon} h
box:
    total: L = 0 L
    flow add: SOURCE -> this.total
        request = formula(1 L/h if {condition} else 0 L/h)
"""


def total(condition, at, horizon=1):
    model = compile_text(MODEL.format(condition=condition, horizon=horizon), UNITS)
    run, failure = run_of(model.program, model.configuration)
    assert failure is None, failure
    return value_at(run, model.program, TOTAL, at)


CROSSED = """scenario "A switch read again within its band"
    horizon 1001 h
tank:
    level: L = {start} L
    flow fill: {ends}
        request = 1 L/h
box:
    total: L = 0 L
    flow add: SOURCE -> this.total
        request = formula(1 L/h if tank.level {op} 1000 L else 0 L/h)
clerk:
    mark: L = 0 L
    look = event():  @note
        after {stage} h:
            this.mark = 1 L
clerk.look.start()
record note: assumption "A stage inside the band that writes nothing that a rate reads."
"""


@pytest.mark.parametrize('side', [-1, 1], ids=['before-the-root', 'past-the-root'])
@pytest.mark.parametrize(
    'op, start, ends, before',
    [
        ('<=', 0, 'SOURCE -> this.level', True),
        ('>', 0, 'SOURCE -> this.level', False),
        ('<', 2000, 'this.level -> SINK', False),
        ('>=', 2000, 'this.level -> SINK', True),
    ],
    ids=['le-rising', 'gt-rising', 'lt-falling', 'ge-falling'],
)
def test_a_moment_inside_the_band_keeps_the_side_that_the_switch_holds(op, start, ends, before, side):
    # The tank moves at 1 L/h and meets 1000 L at 1000 h. The band of the switch there is 1e-9 times
    # 1000 L, 1e-6 L, so the tank is in the band for 1e-6 h on each side of 1000 h. The stage is half a
    # band before or past 1000 h, so its moment is inside the band. In each case, the answer of the
    # comparison inside the band (tied) is not the side that the state holds there.
    half = band(1000, Configuration(Request(1)).numerics) / 2
    stage = Decimal(1000) + side * Decimal(half.numerator) / Decimal(half.denominator)
    model = compile_text(CROSSED.format(op=op, start=start, ends=ends, stage=stage), UNITS)
    run, failure = run_of(model.program, model.configuration)
    assert failure is None, failure
    # The step from the stage holds the side of the step before it: before the root, the side from
    # which the state comes, up to the root; past the root, the side to which the state crossed
    # (docs/language/numerics.md, "The band rule"; change 38). So the switch changes at 1000 h only,
    # and `add` moves 1 L/h for the 1000 h before the root, or for the 1 h from the root to the horizon.
    assert value_at(run, model.program, TOTAL, 1001) == (1000 if before else 1001 - 1000)


@pytest.mark.parametrize(
    'op, start, ends, before',
    [
        ('<=', 0, 'SOURCE -> this.level', True),
        ('>', 0, 'SOURCE -> this.level', False),
        ('<', 2000, 'this.level -> SINK', False),
        ('>=', 2000, 'this.level -> SINK', True),
    ],
    ids=['le-rising', 'gt-rising', 'lt-falling', 'ge-falling'],
)
def test_a_report_reads_a_request_on_the_side_that_its_step_read(op, start, ends, before):
    """A request is a rate: a report reads it as the step of its frame used it, also inside the band of its
    switch (docs/engine/README.md, "The record"). A tenth of a band before the root, the step holds the
    side from which the tank comes; a tenth of a band past it, the side to which it crossed. So the request
    is the actual rate there, where the comparison band reads the two sides as equal."""
    half = band(1000, Configuration(Request(1)).numerics) / 2
    stage = Decimal(1000) + Decimal(half.numerator) / Decimal(half.denominator)
    model = compile_text(CROSSED.format(op=op, start=start, ends=ends, stage=stage), UNITS)
    run, failure = run_of(model.program, model.configuration)
    assert failure is None, failure
    for at, held in ((1000 - half / 5, before), (1000 + half / 5, not before)):
        request = value_at(run, model.program, Key('box', ('add', 'request')), at)
        assert request == value_at(run, model.program, Key('box', ('add', 'actual_rate')), at) == int(held)


MOTION = """scenario "A moment that changes the motion of a switch inside its band"
    horizon 1001 h
tank:
    level: L = 0 L{bound}
    cap: L/h = 3 L/h
    flow fill: SOURCE -> this.level
        request = formula(min(this.cap, 1 L/h))
    flow spill: this.level -> SINK
        request = formula(ops.spill)
box:
    total: L = 0 L
    flow add: SOURCE -> this.total
        request = formula(1 L/h if tank.level {op} 1000 L else 0 L/h)
ops:
    spill: L/h = 0 L/h
    look = event():
        after {stage} h:
            {write}
ops.look.start()
"""
HALF = band(1000, Configuration(Request(1)).numerics) / 2  # half the band at 1000 L, in h at 1 L/h


def decimal(x):
    return Decimal(x.numerator) / Decimal(x.denominator)


def box(op, side, write, bound=''):
    """The box at 1001 h. The tank fills at 1 L/h and meets 1000 L at 1000 h; the box fills at 1 L/h
    while `tank.level <op> 1000 L` holds. A stage half a band before (-1) or past (1) 1000 h writes
    `write`."""
    stage = 1000 + side * HALF
    text = MOTION.format(bound=bound, op=op, stage=decimal(stage), write=write)
    model = compile_text(text, UNITS)
    run, failure = run_of(model.program, model.configuration)
    assert failure is None, failure
    return value_at(run, model.program, TOTAL, 1001)


@pytest.mark.parametrize('side', [-1, 1], ids=['before-the-root', 'past-the-root'])
@pytest.mark.parametrize(
    'spill, before, past',
    [
        # The spill takes half of the fill: the level goes on up at 0.5 L/h, so the step from the stage
        # keeps the side that the step before held, and the switch changes at the root.
        ('0.5 L/h', 1 - HALF, Fraction(1)),
        # The spill takes all of the fill: the level stops inside the band, so the step starts on the
        # band, where the two sides are equal and `>=` holds, to the horizon.
        ('1 L/h', 1 + HALF, Fraction(1)),
        # The spill takes twice the fill: the level turns, so the step starts on the band, and `>=`
        # holds up to the exit from the band below, 1e-6 L under 1000 L.
        ('2 L/h', HALF, 4 * HALF),
    ],
    ids=['goes-on', 'stops', 'turns'],
)
@pytest.mark.parametrize('op', ['>=', '<'])
def test_a_moment_that_stops_or_turns_the_difference_starts_it_on_the_band(op, spill, before, past, side):
    # docs/language/numerics.md, "The band rule": a moment keeps the side that the step before held
    # only where the difference goes on moving in the same direction; where the moment stops it or
    # turns it, the step starts on the band. `<` holds where `>=` does not.
    expected = before if side < 0 else past
    found = box(op, side, f'this.spill = {spill}')
    assert found == (expected if op == '>=' else 1001 - expected)


@pytest.mark.parametrize(
    'write, before',
    [
        # The stage writes the cap that the fill reads, and the fill keeps its rate: the set is built
        # again, and the tank goes on to its bound, which it meets at its root, 1000 h.
        ('tank.cap = 4 L/h', Fraction(1)),
        # The spill takes half of the fill: the tank goes on at 0.5 L/h, and meets its bound half a
        # band past 1000 h.
        ('this.spill = 0.5 L/h', 1 - HALF),
        # The spill takes all of the fill: the tank stops inside the band of its bound, so it counts as
        # on the bound, and `>=` holds from the stage to the horizon.
        ('this.spill = 1 L/h', 1 + HALF),
        # The spill takes twice the fill: the tank turns, and `>=` holds up to the exit from the band
        # below, 1e-6 L under 1000 L.
        ('this.spill = 2 L/h', HALF),
    ],
    ids=['cap', 'goes-on', 'stops', 'turns'],
)
@pytest.mark.parametrize('op', ['>=', '<'])
def test_a_stock_inside_the_band_of_its_bound_meets_it_at_its_root_where_its_motion_goes_on(
    op, write, before
):
    # The tank has the upper bound 1000 L. Half a band before 1000 h, inside the band of the bound, a
    # stage changes what the fill or the spill reads. A stock against its bound follows the band rule
    # of a switch (docs/language/numerics.md, "The band rule"): where the tank goes on toward its bound,
    # it meets the bound at its root, and `>=` changes there; where it stops or turns there, it counts
    # as on the bound ("Intervals and bounds"), and `>=` holds on the band.
    found = box(op, -1, write, ' in [, 1000 L]')
    assert found == (before if op == '>=' else 1001 - before)


KEYED = """scenario "A keyed read at a moment inside its band"
    horizon 1001 h
{members}tank:
    level: L = {start} L
    flow fill: {ends}
        request = 1 L/h
box:
    total: L = 0 L
    flow add: SOURCE -> this.total
        request = formula({rate})
ops:
    mark: L = 0 L
    look = event():
        after {stage} h:
            this.mark = 1 L
ops.look.start()
"""
TIERS = """Tier:
    input threshold: L = 0 L
    input price = 1
k0: Tier
    threshold = 0 L
    price = 1
k1: Tier
    threshold = 1000 L
    price = 2
"""
RANKED = """Unit:
    input price = 1
    key: formula(L) = formula(tank.level)
u0: Unit
    price = 2
u1: Unit
    price = 1
    key = formula(fixed.level)
fixed:
    level: L = 1000 L
"""


KEY = 'Tier.instances.by(threshold).at(tank.level).price * 1 L/h'
RANK = 'Unit.instances.by(key).at(5000 L).price * 1 L/h'


@pytest.mark.parametrize('side', [-1, 1], ids=['before-the-root', 'past-the-root'])
@pytest.mark.parametrize(
    'members, rate, level, ends, expected',
    [
        (TIERS, KEY, 0, 'SOURCE -> this.level', 1002),
        (TIERS, KEY, 2000, 'this.level -> SINK', 2001),
        (RANKED, RANK, 0, 'SOURCE -> this.level', 1002),
        (RANKED, RANK, 2000, 'this.level -> SINK', 2001),
    ],
    ids=['key-rising', 'key-falling', 'order-rising', 'order-falling'],
)
def test_a_key_and_the_order_of_two_keys_keep_their_side_where_the_motion_goes_on(
    members, rate, level, ends, expected, side
):
    # The tank meets 1000 L at 1000 h: the key of the read meets the threshold of `k1`, or the key of
    # `u0` meets that of `u1`. A stage half a band before or past 1000 h writes a mark that no rate
    # reads. The tank goes on moving, so the step from the stage keeps the side that the step before
    # held, as a comparison does, and the read changes at 1000 h only: 1 L/h, then 2 L/h, where the tank
    # rises; 2 L/h, then 1 L/h, where it falls.
    stage = 1000 + side * HALF
    text = KEYED.format(members=members, start=level, ends=ends, rate=rate, stage=decimal(stage))
    model = compile_text(text, UNITS)
    run, failure = run_of(model.program, model.configuration)
    assert failure is None, failure
    assert value_at(run, model.program, TOTAL, 1001) == expected


@pytest.mark.parametrize('clock', ['t', 't * (t / 1 h)'])
def test_the_clocks_can_swap_raw_order_while_the_strict_comparison_stays_false(clock):
    # The raw gap runs from minus one eighth to three eighths of the initial band.
    origin = 10 - TEN_UNIT_BAND / 8
    speed = Decimal('1.75') + TEN_UNIT_BAND / 2
    condition = f'{origin} L + ({clock}) * {speed} L/h > 10 L + ({clock}) * 1.75 L/h'
    assert total(condition, 1) == 0


def test_a_genuine_curved_departure_from_equality_starts_immediately():
    assert total('10 L + 2 L * (t / 1 h) * (t / 1 h) > 10 L', 1) == 1


@pytest.mark.parametrize('horizon', [1, 2])
def test_curved_motion_leaves_a_band_without_a_raw_zero_at_half_an_hour(horizon):
    # A half-band opening plus two bands times t² reaches one band at half an hour.
    condition = f'{10 - TEN_UNIT_BAND / 2} L - {2 * TEN_UNIT_BAND} L * (t / 1 h) * (t / 1 h) < 10 L'
    assert total(condition, 1, horizon) == Fraction(1, 2)


def test_requesting_a_longer_run_preserves_the_prefix_before_a_real_exit():
    # The clocks begin at equality with nearly equal velocities. As they drain
    # towards zero, the band shrinks far enough to distinguish them after hour 6.
    speed = 1 - TEN_UNIT_BAND / 20
    condition = f'10 h - {speed} * t > 10 h - t'
    assert total(condition, 1, 1) == total(condition, 1, 10) == 0
    assert total(condition, 8, 10) > 0


def test_later_created_key_wins_a_moving_tie_even_after_the_older_raw_key_overtakes_it():
    model = compile_text(
        f"""scenario "Two eligible ranks"
    horizon 1 h
Row:
    input origin = 10 h
    input speed = 1
    input price = 8 L/h
    rank = formula(this.origin + this.speed * t)
older: Row
    origin = {10 - TEN_UNIT_BAND / 20} h
    speed = {1 + TEN_UNIT_BAND / 10}
    price = 5 L/h
later: Row
box:
    total: L = 0 L
    flow add: SOURCE -> this.total
        request = formula(Row.instances.by(rank).at(20 h).price)
""",
        UNITS,
    )
    run, failure = run_of(model.program, model.configuration)
    assert failure is None, failure
    assert value_at(run, model.program, TOTAL, 1) == 8


@pytest.mark.parametrize(
    'text',
    [
        # A large stock at its threshold with no first-order motion: y = 1e6 L + t²/2.
        """    stock: L = 1000000 L
    flow fill: SOURCE -> this.stock
        request = formula(t * 1 L/h/h)
    flow tap: SOURCE -> this.other
        request = formula(1 L/h if this.stock > 1000000 L else 0 L/h)
""",
        # Two contacts at once on stocks of very different sizes, both curving from rest.
        """    big: L = 1000000000 L
    small: L = 0.001 L
    flow grow: SOURCE -> this.big
        request = formula(t * 1000 L/h/h)
    flow creep: SOURCE -> this.small
        request = formula(t * 0.000001 L/h/h)
    flow tap: SOURCE -> this.other
        request = formula(1 L/h if this.big > 1000000000 L and this.small > 0.001 L else 0 L/h)
""",
    ],
    ids=['tangency', 'two-scales'],
)
def test_a_curved_departure_from_rest_turns_the_switch_on_at_once(text):
    from napkin.engine import read
    from napkin.engine.timeline import Plan, Run

    model = compile_text(
        'scenario "A curved departure"\n    horizon 1 h\nyard:\n    other: L = 0 L\n' + text, UNITS
    )
    record = Run(Plan.of(model.program, model.configuration)).run()
    assert record.failure is None
    (other,) = read(record, model.program, ['yard.other'], [1])
    assert other.values == pytest.approx((1,))


def test_two_values_that_separate_slowly_from_equality_turn_the_switch_on_at_once():
    from napkin.engine import read
    from napkin.engine.timeline import Plan, Run

    # 2a and 2b start equal; a curves up from rest, so the switch leaves on its upper side at once, by
    # the second derivative of 2a - 2b (`surfaces.leaving`).
    model = compile_text(
        """scenario "Two values that start equal and separate slowly"
    horizon 1 h
yard:
    a: L = 0 L
    b: L = 0 L
    other: L = 0 L
    flow fill: SOURCE -> this.a
        request = formula(t * 1 L/h/h)
    flow tap: SOURCE -> this.other
        request = formula(1 L/h if 2 * this.a > 2 * this.b else 0 L/h)
""",
        UNITS,
    )
    record = Run(Plan.of(model.program, model.configuration)).run()
    assert record.failure is None
    (other,) = read(record, model.program, ['yard.other'], [1])
    assert other.values == pytest.approx((1,))
