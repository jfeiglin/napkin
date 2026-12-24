"""The numerical mode of the reference (`numeric.py`) and the judge (`judge.py`) against closed forms, each worked
in its test, and against the exact mode on random programs that both cover.

Each closed form is of a motion that the exact mode refuses. The judge gives an estimate of its error: each
test asks that the value is as near as `CLOSE`, and that the estimate says so."""

import math

import pytest

from napkin.engine.timeline.record import key_of
from napkin.model.compile import compile_text
from tests.engine.distribution_oracles import tails
from tests.engine.random_programs import random_program
from tests.reference.curve import STEP
from tests.reference.errors import NotCovered
from tests.reference.from_program import run_of, values_at
from tests.reference.judge import DECISIONS, judged, numerical
from tests.reference.numeric import QUANTILES

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}
CLOSE = 1e-9
SEEDS = range(24)  # of the programs that both modes run


def compiled(body, horizon=10):
    return compile_text(f'scenario "c"\n    horizon {horizon} h\n{body}', UNITS)


def values(body, paths, times, horizon=10, by=numerical, **options):
    """{path: values at the times} of an answer, whose estimate of the error of each value is at most `CLOSE`."""
    model = compiled(body, horizon)
    found = by(model.program, model.configuration, **options)
    assert found.failure is None
    keys = [key_of(model.program, path) for path in paths]
    errors = found.error(keys, times)
    assert all(error <= CLOSE for key in keys for error in errors[key])
    read = found.values(keys, times)
    return {path: [float(x) for x in read[key]] for path, key in zip(paths, keys)}


def near(value):
    return pytest.approx(value, rel=CLOSE, abs=CLOSE)


# --- motion --------------------------------------------------------------------------------------------


def test_the_judge_takes_the_exact_mode_where_it_covers_the_program():
    """At a constant rate the exact mode answers, with no error. A decay has no polynomial."""
    text = """plant:
    s: L = 20 L in [0 L,]
    flow f: this.s -> SINK
        request = formula({rate})
"""
    for rate, exact in (('2 L/h', True), ('this.s / (2 h)', False)):
        model = compiled(text.format(rate=rate))
        assert judged(model.program, model.configuration).exact is exact


def test_a_decay():
    """s' = -s / 2 from 20 L: s = 20 exp(-t / 2)."""
    found = values(
        """plant:
    s: L = 20 L in [0 L,]
    flow f: this.s -> SINK
        request = formula(this.s / (2 h))
""",
        ['plant.s'],
        [1.0, 8.0],
    )
    assert found['plant.s'] == near([20 * math.exp(-0.5), 20 * math.exp(-4)])


def test_a_logistic_growth():
    """s' = s (1 - s / 10) from 1 L: s = 10 / (1 + 9 exp(-t))."""
    found = values(
        """plant:
    s: L = 1 L in [0 L,]
    flow f: SOURCE -> this.s
        request = formula(this.s / (1 h) * (1 - this.s / (10 L)))
""",
        ['plant.s'],
        [1.0, 5.0],
    )
    assert found['plant.s'] == near([10 / (1 + 9 * math.exp(-t)) for t in (1, 5)])


def test_a_tank_that_drains_by_the_root_of_its_level_is_empty_at_a_finite_time():
    """s' = -sqrt(s) from 4 L: s = (2 - t / 2)^2, zero at 4 h and after. The rate has a slope without end there."""
    found = values(
        """plant:
    s: L = 4 L in [0 L,]
    flow f: this.s -> SINK
        request = formula(sqrt(this.s / (1 L)) * (1 L/h))
""",
        ['plant.s', 'plant.f.actual_rate'],
        [1.0, 3.0, 5.0],
        6,
    )
    assert found['plant.s'] == near([2.25, 0.25, 0])
    assert found['plant.f.actual_rate'] == near([1.5, 0.5, 0])


def test_a_stiff_pair():
    """a' = -1000 a + b and b' = 1000 a - 1.5 b, from 0.003 L and 3 L. The rates of the two parts of the motion are
    the roots of x^2 + 1001.5 x + 500 = 0, about -0.5 and -1001 in an hour. With a = p exp(x t) + q exp(y t):
    p + q = 0.003, and x p + y q = a'(0) = 0. Then b = a' + 1000 a."""
    root = math.sqrt(1001.5**2 - 2000)
    y = (-1001.5 - root) / 2
    x = 500 / y
    p = 0.003 * y / (y - x)
    q = 0.003 - p
    found = values(
        """plant:
    a: L = 0.003 L in [0 L,]
    b: L = 3 L in [0 L,]
    flow f: this.a -> this.b
        request = formula(this.a * 1000 / (1 h))
    flow g: this.b -> this.a
        request = formula(this.b / (1 h))
    flow h: this.b -> SINK
        request = formula(this.b / (2 h))
""",
        ['plant.a', 'plant.b'],
        [0.001, 2.0],
        2,
    )
    a, b = [], []
    for t in (0.001, 2):
        slow, fast = p * math.exp(x * t), q * math.exp(y * t)
        a.append(slow + fast)
        b.append((1000 + x) * slow + (1000 + y) * fast)
    assert found == {'plant.a': near(a), 'plant.b': near(b)}


def test_a_rate_that_has_no_value_past_its_switch():
    """s' = 1 + u with u = sqrt(10 - s) below 10 L, and 1 L/h from there. From 6 L, with ds = -2 u du:
    t = 2 (2 - log 3) - 2 (u - log(1 + u)), so the level is 10 L at 2 (2 - log 3) h. No step can go past it."""
    found = values(
        """plant:
    s: L = 6 L in [0 L,]
    flow f: SOURCE -> this.s
        request = formula((1 + sqrt((10 L - this.s) / (1 L))) * (1 L/h) if this.s < 10 L else 1 L/h)
""",
        ['plant.s'],
        [1.0, 6.0],
    )
    first, last = found['plant.s']
    u = math.sqrt(10 - first)
    assert 2 * (2 - math.log(3)) - 2 * (u - math.log(1 + u)) == near(1)
    assert last == near(10 + 6 - 2 * (2 - math.log(3)))


# --- narrow peaks ------------------------------------------------------------------------------------------


def peak(x, width):
    """The integral of exp(-(y / width)^2) from minus infinity to x."""
    return width * math.sqrt(math.pi) / 2 * (1 + math.erf(x / width))


def test_a_peak_by_the_clock():
    """A rate of 10 exp(-((t - 20) / 0.5)^2) L/h: its integral is 10 `peak`. The peak is 1 h wide at 1/e of its
    top, in a run of 40 h."""
    found = values(
        """plant:
    s: L = 0 L in [0 L,]
    flow f: SOURCE -> this.s
        request = formula(exp(-((t - 20 h) / (0.5 h)) * ((t - 20 h) / (0.5 h))) * (10 L/h))
""",
        ['plant.s'],
        [19.9, 20.4, 40.0],
        40,
        narrowest=4,
    )
    assert found['plant.s'] == near([10 * peak(t - 20, 0.5) for t in (19.9, 20.4, 40)])


def test_a_peak_by_a_level():
    """s' = 1 / (1 + 4 exp(-((s - 3) / 0.2)^2)). The variables separate: s + 4 (`peak`(s - 3) - `peak`(-3)) = t."""
    at = [2.9, 3.4, 8.0]
    found = values(
        """plant:
    s: L = 0 L in [0 L,]
    flow f: SOURCE -> this.s
        request = formula((1 L/h) / (1 + 4 * exp(-((this.s - 3 L) / (0.2 L)) * ((this.s - 3 L) / (0.2 L)))))
""",
        ['plant.s'],
        at,
        narrowest=1.5,
    )
    assert [s + 4 * (peak(s - 3, 0.2) - peak(-3, 0.2)) for s in found['plant.s']] == near(at)


def test_a_peak_by_a_level_and_the_clock():
    """a = 2 t. The rate into b is exp(-((a - t - 5) / 0.3)^2), a peak in t - 5: b is `peak`(t - 5)."""
    found = values(
        """plant:
    a: L = 0 L in [0 L,]
    b: L = 0 L in [0 L,]
    flow f: SOURCE -> this.a
        request = 2 L/h
    flow g: SOURCE -> this.b
        request = formula(exp(-((this.a / (1 L) - t / (1 h) - 5) / 0.3) * ((this.a / (1 L) - t / (1 h) - 5) / 0.3)) * (1 L/h))
""",
        ['plant.b'],
        [5.1, 10.0],
        narrowest=2,
    )
    assert found['plant.b'] == near([peak(0.1, 0.3), peak(5, 0.3)])


# --- a rest on a switch ------------------------------------------------------------------------------------


def test_a_level_rests_on_a_switch_with_the_average_rate():
    """From 20 L, 2 L/h leaves until 10 L at 5 h. There, 3 + t L/h would enter, and above it nothing: the level
    rests, and the pump gives 2 L/h, the average that keeps the level."""
    found = values(
        """plant:
    s: L = 20 L in [0 L,]
    flow f: SOURCE -> this.s
        request = formula((3 + t / (1 h)) * (1 L/h) if this.s <= 10 L else 0 L/h)
    flow g: this.s -> SINK
        request = 2 L/h
""",
        ['plant.s', 'plant.f.actual_rate'],
        [4.0, 6.0, 9.0],
    )
    assert found == {'plant.s': near([12, 10, 10]), 'plant.f.actual_rate': near([0, 2, 2])}


def test_a_rest_ends_where_one_side_no_longer_holds_it():
    """The pump gives 6 - t L/h at 10 L or less, and 2 L/h leaves. It holds the level until 4 h, where it gives
    2 L/h. Then the level falls by t - 4: at 6 h it is 10 - 2^2 / 2 = 8 L."""
    found = values(
        """plant:
    s: L = 10 L in [0 L,]
    flow f: SOURCE -> this.s
        request = formula((6 - t / (1 h)) * (1 L/h) if this.s <= 10 L else 0 L/h)
    flow g: this.s -> SINK
        request = 2 L/h
""",
        ['plant.s', 'plant.f.actual_rate'],
        [3.0, 6.0],
        6,
    )
    assert found == {'plant.s': near([10, 8]), 'plant.f.actual_rate': near([2, 0])}


def test_two_levels_rest_on_two_switches_that_need_each_other():
    """Pump f gives 4 L/h at 5 L or less in a, and h gives 6 L/h at 5 L or less in b. a loses 1 L/h to outside and
    1 L/h to b, and b loses 3 L/h. Both rest: f gives 2 L/h, and h gives 3 - 1 = 2 L/h."""
    found = values(
        """plant:
    a: L = 5 L in [0 L,]
    b: L = 5 L in [0 L,]
    flow f: SOURCE -> this.a
        request = formula(4 L/h if this.a <= 5 L else 0 L/h)
    flow g: this.a -> SINK
        request = 1 L/h
    flow c: this.a -> this.b
        request = 1 L/h
    flow h: SOURCE -> this.b
        request = formula(6 L/h if this.b <= 5 L else 0 L/h)
    flow d: this.b -> SINK
        request = 3 L/h
""",
        ['plant.a', 'plant.b', 'plant.f.actual_rate', 'plant.h.actual_rate'],
        [5.0],
    )
    assert [x for (x,) in found.values()] == near([5, 5, 2, 2])


# --- a declared solver whose limits move -------------------------------------------------------------------------


def test_a_solver_whose_limit_and_coefficient_read_a_level():
    """The solver keeps 2 f <= a / (1 h) and gives f its most: a' = -a / 2 from 8 L."""
    found = values(
        """plant:
    a: L = 8 L in [0 L,]
    flow f: this.a -> SINK
        request = 100 L/h
    plan = solver:
        solve_for:
            this.f.actual_rate
        constraints:
            2 * this.f.actual_rate <= this.a / (1 h)
        objective:
            maximize(this.f.actual_rate)
""",
        ['plant.a', 'plant.f.actual_rate'],
        [1.0, 2.0],
        2,
    )
    assert found['plant.a'] == near([8 * math.exp(-0.5), 8 * math.exp(-1)])
    assert found['plant.f.actual_rate'] == near([4 * math.exp(-0.5), 4 * math.exp(-1)])


# --- draws -----------------------------------------------------------------------------------------------------------

FAMILIES = {
    'triangular': ({'min': 1, 'mode': 2, 'max': 5}, 'triangular'),
    'pert': ({'min': 1, 'mode': 2, 'max': 5}, 'pert'),
    'loguniform': ({'min': 1, 'max': 50}, 'loguniform'),
    'normal': ({'mean': 3, 'sd': 2, 'min': 1, 'max': 4}, 'cut normal'),
    'lognormal': ({'median': 3, 'gsd': 2, 'min': 1, 'max': 9}, 'lognormal'),
}


@pytest.mark.parametrize('family', FAMILIES)
def test_the_quantiles_of_a_family_are_the_true_ones(family):
    args, kind = FAMILIES[family]
    for u in (0.01, 0.3, 0.5, 0.99):
        below, _ = tails(family, args, QUANTILES[kind](*args.values(), u))
        assert float(below) == near(u)


def test_a_median_run_draws_the_median():
    """The median of a triangular distribution from 0 to 4 L/h with its mode at 4 L/h: x^2 / 16 = 1 / 2."""
    found = values(
        """plant:
    s: L = 0 L in [0 L,]
    input rate: L/h = triangular(0, 4, 4).draw()
    flow f: SOURCE -> this.s
        request = formula(this.rate)
""",
        ['plant.s'],
        [1.0],
        by=judged,
    )
    assert found['plant.s'] == near([math.sqrt(8)])


# --- what the judge refuses ----------------------------------------------------------------------------------------


def test_two_steps_that_differ_give_no_answer():
    """A peak 0.01 h wide at a node of the first run, with steps of 2 h, and between the nodes of the second, with
    steps of 1 h. The caller did not name the peak."""
    at = 2 + 2 * STEP.x[3]
    model = compiled(
        f"""plant:
    s: L = 0 L in [0 L,]
    flow f: SOURCE -> this.s
        request = formula(exp(-((t - {at:.9f} h) / (0.005 h)) * ((t - {at:.9f} h) / (0.005 h))) * (100 L/h))
"""
    )
    with pytest.raises(NotCovered, match='the two steps'):
        judged(model.program, model.configuration, step=2)


def test_a_rest_on_two_switches_at_one_level_has_no_single_average():
    """Two pumps stop above 10 L, and their two comparisons are written in two ways. Each pair of rates whose sum
    is the 2 L/h that leave keeps the level: nothing says which pair."""
    model = compiled(
        """plant:
    s: L = 10 L in [0 L,]
    flow f: SOURCE -> this.s
        request = formula(3 L/h if this.s <= 10 L else 0 L/h)
    flow g: SOURCE -> this.s
        request = formula(4 L/h if 2 * this.s <= 20 L else 0 L/h)
    flow h: this.s -> SINK
        request = 2 L/h
"""
    )
    with pytest.raises(NotCovered):
        judged(model.program, model.configuration)


# --- the two modes --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize('seed', SEEDS)
def test_the_two_modes_give_one_answer_on_a_random_program(seed):
    """The decisions, their times, the end and the values of the numerical mode are those of the exact one."""
    drawn = random_program(seed)
    try:
        run, failure = run_of(drawn.program, drawn.configuration)
    except NotCovered:
        pytest.skip('the exact mode does not cover the program')
    found = numerical(drawn.program, drawn.configuration)
    assert type(found.failure) is type(failure)
    assert float(found.run.view.t) == pytest.approx(float(run.view.t), abs=1e-7)

    def decisions(run):
        return [(entry.kind, entry.label, entry.step) for entry in run.trace if entry.kind in DECISIONS]

    assert decisions(found.run) == decisions(run)
    moments = {float(frame.t) for each in (run, found.run) for frame in each.frames}
    end = min(run.view.t, found.run.view.t)
    times = [end * k / 23 for k in range(1, 23)]
    times = [at for at in times if all(abs(float(at) - moment) > 1e-6 for moment in moments)]
    keys = (*drawn.keys, *drawn.settings)
    exact, others = values_at(run, drawn.program, keys, times), found.values(keys, times)
    for key in keys:
        numbers = [(float(x), float(y)) for x, y in zip(exact[key], others[key])]
        assert [y for _, y in numbers] == pytest.approx([x for x, _ in numbers], rel=1e-7, abs=1e-7), key
