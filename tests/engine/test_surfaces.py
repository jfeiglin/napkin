"""The switches of a moving set: how a segment meets one, and the rest on it (`napkin/engine/surfaces.py`;
docs/design/decisions.md, change 38).

The oracles: the table of the cases of σ− and σ+, closed forms of the change of a difference along a
field (a polynomial in the time, which the step of the classical Runge-Kutta method follows exactly
to the fourth degree), the solution of the equivalent control by hand, and models whose rest has a
closed form: two relays that reach their switches at once, each at its own α, and two switches on one
surface, whose average rates have no unique answer.
"""

import math
from dataclasses import replace

import numpy as np
import pytest

from napkin.core import expr as nodes
from napkin.engine import read, run
from napkin.engine.failures import SimulationError
from napkin.engine.surfaces import (
    PART_SIZE,
    REPEL,
    REST,
    UNKNOWN,
    Parts,
    Rest,
    case,
    classify,
    control,
    difference,
    equivalent_control,
    gradient,
    leaving,
    sign,
)
from napkin.engine.timeline.reads import lazily
from napkin.expressions import evaluate
from napkin.model.compile import compile_text

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}
STOCK = (nodes.ref('stock'), nodes.const(10.0))


@pytest.mark.parametrize(
    ('lower', 'upper', 'found'),
    [
        (1, 1, 1),  # crossing, up
        (-1, -1, -1),  # crossing, down
        (1, -1, REST),  # each side moves the state onto the switch
        (-1, 1, REPEL),  # each side moves the state away
        (0, 0, 0),  # along the switch on both sides
        (1, 0, 1),  # the lower side moves the state onto the switch, the upper side along it
        (0, -1, -1),
        (-1, 0, 0),  # one side moves the state away, the other along the switch
        (0, 1, 0),
    ],
)
def test_the_case_of_a_switch_is_the_table_of_its_two_signs(lower, upper, found):
    assert classify(lower, upper) == found


def test_a_rest_or_a_repelling_switch_that_a_tangent_makes_is_the_side_of_the_threshold():
    """A side whose σ at the contact is in its band, or turns within the short time, decides by its
    change over that time; a rest or a repelling switch that this makes is the side of the threshold,
    and the step leaves its band where the first derivatives decide."""
    band = 1e-12
    assert case((1, (2.0, band)), (-1, (-1.0, band))) == REST
    assert case((-1, (-2.0, band)), (1, (1.0, band))) == REPEL
    assert case((1, (0.0, band)), (-1, (-1.0, band))) == 0  # tangent on the lower side
    assert case((1, (-1e-11, band)), (-1, (-1.0, band))) == 0  # σ− turns within the short time
    assert case((1, (0.0, band)), (1, (0.0, band))) == 1  # a crossing that a tangent decides
    assert (sign(1e-12, 1e-12), sign(-2e-12, 1e-12), sign(2e-12, 1e-12)) == (0, -1, 1)


class Field:
    """A field of rates of change of a state, counting its evaluations."""

    def __init__(self, rates):
        self.rates, self.calls = rates, 0

    def __call__(self, t, y):
        self.calls += 1
        return np.asarray(self.rates(t, y), dtype=float)


def slope_of(g, gradient_of):
    """(σ, its band) along a field of g(t, y), whose gradient (by t, by y) gives `gradient_of`."""

    def slope(t, y, rates):
        by_t, by_y = gradient_of(t, y)
        parts = np.asarray(by_y) * rates
        return float(np.sum(parts) + by_t), 1e-9 * float(np.sum(np.abs(parts)) + abs(by_t))

    return slope


def test_a_crossing_leaves_on_the_side_of_its_first_derivative_with_one_more_evaluation():
    field = Field(lambda t, y: [2.0])
    slope = slope_of(None, lambda t, y: (0.0, [1.0]))
    assert leaving((slope,), field, 0.0, np.zeros(1), field(0.0, np.zeros(1))) == [(1, (2.0, 2e-9))]
    assert field.calls == 2  # the rates at the contact, and at the end of the short time


def test_a_tangent_leaves_on_the_side_of_its_second_derivative():
    """g = (x - 1/2)², and x rises at 1: σ = 2 (x - 1/2) is zero at x = 1/2, and the second derivative
    is 2. A level a little below the touch, where σ is beyond its band but the second derivative turns it
    within the short time, leaves on the same side."""
    slope = slope_of(None, lambda t, y: (0.0, [2 * (y[0] - 0.5)]))
    for x in (0.5, 0.5 - 1e-11):
        field = Field(lambda t, y: [1.0])
        ((found, (sigma, _)),) = leaving((slope,), field, 0.5, np.array([x]), field(0.5, np.array([x])))
        assert found == 1 and sigma == pytest.approx(2 * (x - 0.5), abs=1e-27) and abs(sigma) < 1e-10
        assert field.calls == 2  # the first two rates are equal: the state moves on the line


def test_a_tangent_of_the_fourth_order_leaves_on_the_side_of_its_fourth_derivative():
    """a = t², b = t³ and c = t⁴ from rest at 0 (a' = 2t, b' = 3a, c' = 4b): σ of c is zero at the start,
    and so are its second and third derivatives. The state of the step of the classical Runge-Kutta
    method is exact for these polynomials: σ there is 4 h³, beyond its band, with 5 more evaluations."""
    field = Field(lambda t, y: [2 * t, 3 * y[0], 4 * y[1]])
    slope = slope_of(None, lambda t, y: (0.0, [0.0, 0.0, 1.0]))
    ((found, (sigma, _)),) = leaving((slope,), field, 0.0, np.zeros(3), field(0.0, np.zeros(3)))
    assert found == 1 and sigma == 0
    assert field.calls == 6


def test_switches_along_one_field_share_its_evaluations():
    """Along the same field, a switch on a leaves at the second order (a'' = 2) and a switch on c at the
    fourth: the field is evaluated 6 times for both, as for c alone."""
    field = Field(lambda t, y: [2 * t, 3 * y[0], 4 * y[1]])
    on_a = slope_of(None, lambda t, y: (0.0, [1.0, 0.0, 0.0]))
    on_c = slope_of(None, lambda t, y: (0.0, [0.0, 0.0, 1.0]))
    found = leaving((on_a, on_c), field, 0.0, np.zeros(3), field(0.0, np.zeros(3)))
    assert [way for way, _ in found] == [1, 1]
    assert field.calls == 6


@pytest.mark.parametrize('rising', [False, True], ids=['still', 'curving'])
def test_a_store_that_the_switch_does_not_read_cannot_stop_or_slow_its_departure(rising):
    """a and b start equal, and a stays still or curves up from rest; c is read by no switch, and its
    rate is only roundoff. The side reads only the difference of a and b, with at most 6 evaluations of
    the rates."""
    t0 = 3.1
    field = Field(lambda t, y: [rising * (t - t0), 0.0, ((1e3 + t) - 1e3) - t])
    slope = slope_of(None, lambda t, y: (0.0, [1.0, -1.0, 0.0]))
    ((found, _),) = leaving((slope,), field, t0, np.zeros(3), field(t0, np.zeros(3)))
    assert found == (1 if rising else 0)
    assert field.calls <= 6


def test_a_difference_along_a_field_is_of_the_second_order():
    """g = a³ - t along a' = 1 from a = 2 at t = 1: σ = 3 a² - 1 = 11. The difference of the second order
    meets it to the roundoff of its operands over its step, far below the error of a difference of the
    first order (about h times the second derivative, 6 a h)."""

    def side_at(t, y):
        return lambda node: y[0] ** 3 if node == 'left' else t

    sigma, band = difference(('left', 'right'), side_at, 1.0, np.array([2.0]), np.array([1.0]), 1e-9)
    assert sigma == pytest.approx(11.0, abs=1e-8)
    assert 0 < band < 1e-7


def test_the_derivative_of_a_switch_goes_through_the_formulas_that_it_reads():
    """g = level - target, with the formula target = 1 + t²: its derivative by the level is 1 and by
    the time -2t. A value that holds through the segment adds nothing; a value whose derivative the
    engine does not have leaves the switch with none, for a difference along the field."""
    level, target = nodes.ref('level'), nodes.ref('target')
    meanings = {
        'target': nodes.binary('add', nodes.const(1.0), nodes.binary('mul', nodes.ref('t'), nodes.ref('t')))
    }
    meanings['height'] = None
    found = gradient((level, target), {'level': 0}, lambda name: meanings.get(name, UNKNOWN))
    values = {key: evaluate(node, {'t': 3.0, 'level': 2.0}, {}) for key, node in found.items()}
    assert values == {0: 1, 't': -6.0}
    assert set(gradient((level, nodes.ref('height')), {'level': 0}, meanings.get)) == {0}
    assert gradient((level, nodes.ref('other')), {'level': 0}, lambda name: UNKNOWN) is None


def test_a_large_part_of_a_derivative_is_read_by_its_name_and_keeps_its_value():
    """The chain rule writes a part of a derivative many times (`Parts`): a part of PART_SIZE nodes or
    more is read by a name, once, and the derivative keeps its value to the last bit. A switch keeps
    its operands as they are (a region keys its branch by them); a small part, and a part that is
    literal, stay where they are."""
    a, b, c = nodes.ref('a'), nodes.ref('b'), nodes.ref('c')
    part = fixed = a
    for k in range(PART_SIZE):
        part = nodes.binary('add', nodes.binary('mul', part, b), nodes.const(k / 7))
        fixed = nodes.binary('add', nodes.binary('mul', fixed, c), nodes.const(k / 7))
    switch = nodes.call('max', [part, b])
    small = nodes.binary('mul', a, b)
    root = nodes.binary(
        'mul', nodes.binary('add', part, switch), nodes.binary('sub', part, nodes.binary('add', small, fixed))
    )
    parts = Parts(lambda node: 1.0 if 'b' not in nodes.names(node) else None)
    named = parts.named(root)
    values = {'a': 0.5, 'b': 1.25, 'c': 0.75}

    def read(name):
        return values[name] if name in values else lazily(parts.nodes[name], read, {})

    assert lazily(named, read, {}) == evaluate(root, values, {})
    assert not set(nodes.names(named)) & set(values)  # it reads its large parts by their names
    assert switch in parts.nodes.values()  # with its operands as they are
    assert nodes.binary('add', small, fixed) in parts.nodes.values()


def test_the_equivalent_control_of_one_switch_is_the_average_that_keeps_it_at_zero():
    """The relay of the audit (4.5): σ− = 1 L/h, σ+ = -2 L/h, so α = σ+ / (σ+ - σ−) = 2/3."""
    sides = np.array([[-2.0, 1.0]])  # σ at corner 0 (upper) and corner 1 (lower)
    assert equivalent_control(sides, 5.0, [STOCK]) == pytest.approx([2 / 3], rel=1e-15)
    rest = Rest([STOCK], {})
    assert rest.corners == ({STOCK: 1}, {STOCK: -1})
    rest.update(sides)
    assert rest.blend([np.array([0.0, 2.0]), np.array([3.0, 2.0])]) == pytest.approx([2.0, 2.0])


def test_the_equivalent_control_of_two_switches_solves_its_system():
    """σ_i at corner 0 (both upper) is b_i; at corner j (switch j lower), b_i + A_ij. With A = [[3, 1],
    [1, 4]] and b = [-2, -1], α = -A⁻¹ b = (7/11, 1/11)."""
    other = (nodes.ref('other'), nodes.const(5.0))
    b = np.array([-2.0, -1.0])
    a = np.array([[3.0, 1.0], [1.0, 4.0]])
    sides = np.column_stack([b, b[:, None] + a])
    assert control(sides) == pytest.approx([7 / 11, 1 / 11], rel=1e-14)
    assert equivalent_control(sides, 1.0, [STOCK, other]) == pytest.approx([7 / 11, 1 / 11], rel=1e-14)
    rest = Rest([STOCK, other], {})
    assert rest.corners == ({STOCK: 1, other: 1}, {STOCK: -1, other: 1}, {STOCK: 1, other: -1})


@pytest.mark.parametrize(
    ('a', 'b', 'said'),
    [
        ([[3.0, 3.0], [3.0, 3.0]], [-4.0, -4.0], 'singular'),  # two switches on one surface
        ([[1.0, 1.0], [1.0, 1.0 + 1e-9]], [-1.0, -1.0], 'condition number'),  # not well conditioned
        ([[3.0, 0.0], [0.0, 4.0]], [-6.0, -1.0], 'alphas would be 2, 0.25'),  # α outside [0, 1]
    ],
    ids=['singular', 'ill-conditioned', 'outside'],
)
def test_switches_that_rest_at_once_with_no_unique_average_stop_the_run_by_name(a, b, said):
    b = np.array(b)
    sides = np.column_stack([b, b[:, None] + np.array(a)])
    other = (nodes.ref('other'), nodes.const(5.0))
    with pytest.raises(SimulationError) as stopped:
        equivalent_control(sides, 5.0, [STOCK, other])
    assert stopped.value.kind == 'sliding_undetermined'
    message = str(stopped.value)
    assert 'stock against 10.0' in message and 'other against 5.0' in message
    assert said in message


RELAYS = """scenario "Two relays that reach their switches at once"
    horizon 12 h
plant:
    a: L = 20 L
    b: L = 10 L
    flow make_a: SOURCE -> this.a
        request = formula(3 L/h if this.a <= 10 L else 0 L/h)
    flow sell_a: this.a -> SINK
        request = 2 L/h
    flow make_b: SOURCE -> this.b
        request = formula(4 L/h if this.b <= 5 L else 0 L/h)
    flow sell_b: this.b -> SINK
        request = 1 L/h
    flow link: this.a -> this.b
        request = 0 L/h
"""


@pytest.mark.parametrize('method', [None, 'sparse'], ids=['component', 'sparse'])
def test_two_relays_that_reach_their_switches_at_once_rest_each_at_its_own_alpha(method):
    """a falls at 2 L/h to 10 L and b at 1 L/h to 5 L, both at 5 h. There a rests with α = 2/3 (σ− = 1,
    σ+ = -2) and b with α = 1/4 (σ− = 3, σ+ = -1): make_a gives 2 L/h and make_b 1 L/h, what each sells."""
    model = compile_text(RELAYS, UNITS)
    configuration = replace(model.configuration, method=method)
    record = run(model.program, configuration)
    assert record.failure is None
    rests = {
        entry.part: (entry.t, dict(entry.details)['alpha']) for entry in record.trace if entry.kind == 'rest'
    }
    assert set(rests) == {'plant.a against 10 L', 'plant.b against 5 L'}
    assert rests['plant.a against 10 L'] == (pytest.approx(5, abs=1e-12), pytest.approx(2 / 3, rel=1e-12))
    assert rests['plant.b against 5 L'] == (pytest.approx(5, abs=1e-12), pytest.approx(1 / 4, rel=1e-12))
    keys = ['plant.a', 'plant.b', 'plant.make_a.actual_rate', 'plant.make_b.actual_rate']
    found = [reading.values for reading in read(record, model.program, keys, [2, 8, 12])]
    assert found == [
        pytest.approx((16, 10, 10), abs=1e-12),
        pytest.approx((8, 5, 5), abs=1e-12),
        pytest.approx((0, 2, 2), abs=1e-12),
        pytest.approx((0, 1, 1), abs=1e-12),
    ]


def test_two_switches_on_one_surface_have_no_unique_average_and_stop_the_run_by_name():
    """`stock <= 10 L` and `stock - 5 L <= 5 L` are one surface: at 10 L each rests (σ− = 2, σ+ = -1 L/h
    with the other on its threshold), and the equivalent control of the two has the matrix [[3, 3],
    [3, 3]], which is singular. The engine does not choose an average: the run stops at 2.5 h, where the
    stock reaches 10 L."""
    model = compile_text(
        """scenario "Two switches on one surface"
    horizon 12 h
plant:
    stock: L = 20 L
    flow make: SOURCE -> this.stock
        request = formula(3 L/h if this.stock <= 10 L else 0 L/h)
    flow more: SOURCE -> this.stock
        request = formula(3 L/h if this.stock - 5 L <= 5 L else 0 L/h)
    flow sell: this.stock -> SINK
        request = 4 L/h
""",
        UNITS,
    )
    record = run(model.program, model.configuration)
    assert record.failure is not None
    assert record.failure.detail('kind') == 'sliding_undetermined'
    assert record.failure.t == pytest.approx(2.5, abs=1e-12)
    message = record.failure.detail('message')
    assert 'plant.stock against 10 L' in message and 'plant.stock - 5 L against 5 L' in message
    assert math.isfinite(record.failure.t)


METER = """scenario "A meter on a level that starts in the band of its threshold"
    horizon 1 h
plant:
    level: L = {start} L in [0,] scale 100000 L
    delivery: L = 0 L
    flow fill: SOURCE -> this.level
        request = 0.0002 L/h
    flow meter: SOURCE -> this.delivery
        request = formula(1 L/h if this.level > 5 L else 0 L/h)
"""


@pytest.mark.parametrize('method', [None, 'sparse'], ids=['component', 'sparse'])
@pytest.mark.parametrize(
    ('start', 'opens'),
    [('5.00005', 0.25), ('5', 0.0), ('5.0000000000001', 0.0)],
    ids=['in-its-band', 'on-its-switch', 'on-its-switch-to-roundoff'],
)
def test_a_comparison_holds_its_band_off_its_switch_and_takes_its_side_on_it(method, start, opens):
    """The band of `level > 5 L` is 1e-4 L (the scale 1e5 L), and the level rises at 2e-4 L/h. From
    5.00005 L, half the band above 5 L, the comparison is at equality, false, until the level leaves the
    band at 5.0001 L at 0.25 h (the band rule): the meter opens there. From 5 L, on the switch,
    σ− = σ+ = 2e-4 L/h, so the level crosses it (change 38): the meter opens at 0 h. 1e-13 L above 5 L is
    on the switch to the roundoff of the size of its band (`surfaces.on_switch`)."""
    model = compile_text(METER.format(start=start), UNITS)
    record = run(model.program, replace(model.configuration, method=method))
    assert record.failure is None
    (delivery,) = read(record, model.program, ['plant.delivery'], [0.2, 0.5, 1.0])
    assert delivery.values == pytest.approx([max(t - opens, 0.0) for t in (0.2, 0.5, 1.0)], abs=1e-9)


KEYS = """scenario "Two keys of a keyed read that move apart inside their band"
    horizon 1 h
Tank:
    input price: L/h = 1 L/h
    level: L = 10 L in [0,] scale 100000 L
first: Tank
    price = 3 L/h
second: Tank
    price = 5 L/h
    level = {second} L
yard:
    total: L = 0 L
    flow meter: SOURCE -> this.total
        request = formula(Tank.instances.by(level).at(100 L).price)
    flow shift: second.level -> first.level
        request = 0.00015 L/h
"""
KEYS_SOLVER = """owner:
    share = solver:
        inputs:
            meter = yard.meter
            shift = yard.shift
        solve_for:
            meter.actual_rate
            shift.actual_rate
"""


@pytest.mark.parametrize('solver', [False, True], ids=['sparse', 'moving_declared'])
@pytest.mark.parametrize(
    ('second', 'totals'),
    [('10.00005', (1.25, 3.25, 4.0)), ('10', (0.75, 2.25, 3.0)), ('10.0000000000001', (0.75, 2.25, 3.0))],
    ids=['in-their-band', 'on-their-switch', 'on-their-switch-to-roundoff'],
)
def test_two_moving_keys_are_equal_in_their_band_off_the_switch_and_take_their_side_on_it(
    solver, second, totals
):
    """The meter asks the price of the greatest level; of equal levels, of the later tank (second). The
    band of the two levels is 1e-4 L (the scale 1e5 L), and g = first - second rises at 3e-4 L/h: σ− =
    σ+ = 3e-4 L/h, as the meter moves neither level. From g = -5e-5 L, half the band below the switch,
    the levels are equal until g leaves the band at 1e-4 L at 0.5 h: 5 L/h, then 3 L/h, so the total is
    1.25, 3.25 and 4 L at 0.25, 0.75 and 1 h (the side of σ gives 3 L/h from 0 h). On the switch, or a
    roundoff from it, the levels cross at once (change 38): 3 L/h from 0 h."""
    text = KEYS.format(second=second) + (KEYS_SOLVER if solver else '')
    model = compile_text(text, UNITS)
    record = run(model.program, model.configuration)
    assert record.failure is None
    (total,) = read(record, model.program, ['yard.total'], [0.25, 0.75, 1.0])
    assert total.values == pytest.approx(totals, abs=1e-9)
