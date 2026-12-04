"""Direct boundary cases for the signed coordinates of a Radau collocation step."""

import math
from types import SimpleNamespace

import numpy as np
import pytest

from napkin.engine.continuous.dense import bound_crossings


def step(initial, coefficients):
    return SimpleNamespace(t_old=2.0, h=4.0, y_old=np.array(initial), Q=np.array(coefficients))


@pytest.mark.parametrize('scale', [2.0**-800, 1.0, 2.0**800])
@pytest.mark.parametrize('sign', [-1, 1])
def test_exact_tangency_and_adjacent_strict_miss(scale, sign):
    # -(3x - 1)² touches from below at 1/3; its time is not representable.
    output = step([-scale * sign], [[6 * scale * sign, -9 * scale * sign, 0]])
    got = bound_crossings(output, 2, 6, [0], [0], [sign])
    assert len(got) == 1 and got[0][1] == 0
    assert got[0][0] == pytest.approx(2 + 4 / 3, abs=1e-14)
    output.y_old[0] = math.nextafter(output.y_old[0], -sign * math.inf)
    assert bound_crossings(output, 2, 6, [0], [0], [sign]) == []


@pytest.mark.parametrize('sign', [-1, 0, 1])
def test_small_cubic_term_controls_whether_a_quadratic_reaches_its_face(sign):
    # The finite extremum is near 1/2, and a nonzero cubic creates a second
    # extremum very far outside the step. It still determines the sign at 1/2.
    output = step([-0.25], [[1, -1, sign * 2.0**-800]])
    got = bound_crossings(output, 2, 6, [0], [0], [1])
    if sign < 0:
        assert got == []
    else:
        assert len(got) == 1 and got[0][0] == pytest.approx(4.0, abs=1e-14)


def test_repeated_stock_faces_sort_by_time_and_only_count_arrivals_inside_the_interval():
    output = step([0, 0], [[1, -1, 0], [1, 0, 0]])
    faces = ([0, 0, 1], [1 / 8, 3 / 16, 1 / 8], [-1, 1, 1])
    got = bound_crossings(output, 2, 6, *faces)
    assert [k for _, k in got] == [2, 1, 0]
    times = [2.5, 3.0, 2 + 2 * (1 + math.sqrt(0.5))]
    assert [t for t, _ in got] == pytest.approx(times, abs=1e-14)
    assert bound_crossings(output, 3.5, 6, *faces) == [got[-1]]
    assert bound_crossings(output, 2, 2.25, *faces) == []


def test_accepted_state_supplies_the_endpoint_sign_in_both_directions():
    output = step([-1.0, -1.0], [[math.nextafter(1, 0), 0, 0], [1, 0, 0]])
    faces = ([0, 1], [0, 0], [1, 1])
    assert bound_crossings(output, 2, 6, *faces) == [(6, 1)]
    assert bound_crossings(output, 2, 6, *faces, accepted_end=[0, -(2.0**-53)]) == [(6, 0)]


def test_initially_stationary_and_inward_faces_remain_free_until_an_actual_return():
    output = step([0, 0, 0, 0], [[0, 0, 0], [-1, 0, 0], [-1, 2, 0], [1, 0, 0]])
    assert bound_crossings(output, 2, 6, range(4), [0] * 4, [1] * 4) == [(2, 3), (4, 2)]


def test_a_small_nonzero_bound_survives_subtraction_from_a_much_larger_initial_level():
    # (1-2x)² reaches a small positive lower bound before its minimum and
    # never reaches the matching negative bound. Both rounded initial gaps are 1.
    face = 2.0**-58
    output = step([1.0], [[-4, 4, 0]])
    got = bound_crossings(output, 2, 6, [0, 0], [face, -face], [-1, -1])
    assert len(got) == 1 and got[0][1] == 0
    assert got[0][0] == pytest.approx(2 + 2 * (1 - math.sqrt(face)), abs=1e-14)


def test_a_positive_arrival_too_close_to_represent_advances_from_a_late_start():
    output = step([-1e-9], [[1, 0, 0]])
    start, end = 2.0**30, 2.0**30 + 1
    output.t_old, output.h = start, end - start
    assert bound_crossings(output, start, end, [0], [0], [1]) == [(math.nextafter(start, end), 0)]


def test_touching_from_the_exterior_does_not_arm_a_new_outward_contact():
    # (2x-1)² touches from above then keeps rising on the exterior side.
    output = step([1.0], [[-4, 4, 0]])
    assert bound_crossings(output, 2, 6, [0], [0], [1]) == []


def band_exit(amplitude, band):
    """The first x in (0, 2/3) where amplitude x^2 (1 - x) reaches the band."""
    low, high = 0.0, 2 / 3
    for _ in range(200):
        middle = (low + high) / 2
        low, high = (middle, high) if amplitude * middle * middle * (1 - middle) < band else (low, middle)
    return high


@pytest.mark.parametrize('direction', [-1, 1])
@pytest.mark.parametrize('accepted', [None, [0.0]])
def test_a_departure_inside_the_band_of_its_face_is_no_event(direction, accepted):
    # x²(1-x) peaks at 4/27 of its amplitude. A row that starts on its face makes no event at its start:
    # an outward lobe inside the band is none, and a lobe past the band is an event where it leaves it.
    band = 1e-9
    for amplitude in (6e-9, 9e-9):
        output = step([0.0], [[0.0, amplitude * direction, -amplitude * direction]])
        got = bound_crossings(output, 2, 6, [0], [0], [direction], [band], accepted_end=accepted)
        if amplitude * 4 / 27 < band:
            assert got == []
        else:
            assert len(got) == 1 and got[0][1] == 0
            assert got[0][0] == pytest.approx(2 + 4 * band_exit(amplitude, band), rel=0, abs=1e-12)
        # The opposite face sees an inward departure. Past the band it returns at the endpoint.
        got = bound_crossings(output, 2, 6, [0], [0], [-direction], [band], accepted_end=accepted)
        assert got == ([(6, 0)] if amplitude * 4 / 27 > band else [])


@pytest.mark.parametrize('sign', [-1, 1])
def test_inward_release_has_a_distinct_level_when_the_band_rounds_away(sign):
    from napkin.engine.allocation import StockFaces

    level = np.array([1230980.1235242249])
    low, high = np.array([sign > 0]), np.array([sign < 0])
    faces = StockFaces(level - 1, level + 1, [1.0], 1e-9)
    armed = faces.armed(low, high, releases=level)
    assert armed.kinds == ('release',)
    assert armed.levels[0] == math.nextafter(level[0], sign * math.inf)


def test_a_held_stock_watches_the_edge_of_the_band_of_its_bound_and_a_free_one_its_bounds():
    from napkin.engine.allocation import StockFaces

    faces = StockFaces(np.array([1.0, 1.0]), np.array([5.0, 5.0]), [1.0, 1.0], 1e-9)
    armed = faces.armed(np.array([True, False]), np.array([False, False]), releases=np.array([1.0, 3.0]))
    assert armed.kinds == ('lower bound', 'upper bound', 'release')
    assert armed.rows.tolist() == [1, 1, 0]
    assert armed.levels.tolist() == [1.0, 5.0, 1.0 + 1e-9]
    assert armed.directions.tolist() == [-1, 1, 1]
    assert armed.bands.tolist() == [1e-9, 5e-9, 0.0]


def test_a_monotone_departure_from_a_face_is_an_event_where_it_leaves_the_band():
    for coordinate in (1.5, 0.0):
        band = 1e-9 * max(1.0, coordinate)
        output = step([coordinate], [[2 * band, 0.0, 0.0]])
        assert bound_crossings(output, 2, 3, [0], [coordinate], [1], [band]) == []
        assert bound_crossings(output, 2, 6, [0], [coordinate], [1], [band]) == [(pytest.approx(4.0), 0)]
        # Without a band, the face is exact: the step leaves it at once.
        assert bound_crossings(output, 2, 3, [0], [coordinate], [1]) == [(2, 0)]


@pytest.mark.parametrize('direction', [-1, 1])
@pytest.mark.parametrize('accepted_end', [False, True])
def test_initial_rounding_excursion_does_not_hide_a_later_real_return(direction, accepted_end):
    level = 4.0
    band = 1e-9 * level
    epsilon = 2.0**-30
    for cubic in (0.0, 2.0):
        # The first maximum of eps*x - x² + a*x³ is far inside the band of the
        # stock's face. Both cubics then leave the band inward. Only the cubic
        # with a positive last term returns to the face from the interior.
        output = step([level], [[direction * epsilon, -direction, direction * cubic]])
        end = [level + direction * (epsilon - 1 + cubic)] if accepted_end else None
        result = bound_crossings(output, 2, 6, [0], [level], [direction], [band], accepted_end=end)
        if cubic == 0:
            assert result == []
        else:
            x = (1 + math.sqrt(1 - 8 * epsilon)) / 4
            assert len(result) == 1 and result[0][1] == 0
            assert result[0][0] == pytest.approx(2 + 4 * x, rel=0, abs=2e-15)
    # Increase the first slope until the initial outward lobe leaves the band: the event is where
    # it leaves it, after the start. The edge of the band is a float near the face.
    slope = 2.0**-10
    output = step([level], [[direction * slope, -direction, 0.0]])
    edge = (level + direction * band - level) * direction
    x = (slope - math.sqrt(slope * slope - 4 * edge)) / 2
    assert bound_crossings(output, 2, 6, [0], [level], [direction], [band]) == [
        (pytest.approx(2 + 4 * x, rel=0, abs=1e-15), 0)
    ]


@pytest.mark.parametrize('direction', [-1, 1])
def test_small_inward_turn_preserves_the_time_of_a_real_outward_crossing(direction):
    # The stock does not become a separate float on the first inward lobe,
    # but its genuine outward lobe starts at x=eps, later than the initial time.
    epsilon = 2.0**-30
    output = step([4.0], [[-direction * epsilon, direction, 0.0]])
    assert bound_crossings(output, 2, 6, [0], [4.0], [direction]) == [(2 + 4 * epsilon, 0)]
