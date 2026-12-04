"""The comparison of a run with its converged answer (`tools/converge.py`): the worst difference of the
readings, relative to the converged value and to the size of its series."""

import pytest

from tools import converge


def test_the_worst_difference_is_relative_to_the_converged_value_above_the_floor_and_to_the_scale():
    """Series `a` is 100 at its largest. At 1 h the converged 1e-6 is below the floor (1e-3 of 100), so it
    gives only a difference relative to the scale; at 2 h, 50.5 against 50 is 1 % of the value and
    0.5 % of the scale. The time 3 h is read only by the run. Series `b` is zero when converged: it has
    no size to compare with."""
    converged = {
        'paths': ['a', 'b'],
        'times': [0.0, 1.0, 2.0],
        'values': [[100.0, 1e-6, 50.0], [0.0, 0.0, 0.0]],
    }
    own = {
        'paths': ['a', 'b'],
        'times': [0.0, 1.0, 2.0, 3.0],
        'values': [[100.0, 2e-6, 50.5, 7.0], [0.0, 1.0, 0.0, 0.0]],
    }
    (relative, path, t, found, best), scaled = converge.worst(own, converged)
    assert (relative, path, t, found, best) == (pytest.approx(0.01), 'a', 2.0, 50.5, 50.0)
    assert scaled == pytest.approx(0.005)
    assert (converge.band(relative), converge.band(0.0)) == ('>0.0001', '<=1e-10')


def test_a_case_runs_with_its_numerics_and_converged(monkeypatch):
    """A case of the verifier runs twice: as it is, and with the converged tolerances over its own."""
    case = converge.verify.Case('fixture:sparse_tank', 'fixture:sparse_tank', numerics=(('rtol', 1e-6),))
    seen = []

    def readings(model, record):
        seen.append(record.manifest.numerics)
        return {'paths': [], 'times': [], 'values': []}

    monkeypatch.setattr(converge.verify, '_readings', readings)
    converge.readings(case)
    assert [(n.rtol, n.atol_factor) for n in seen] == [(1e-6, pytest.approx(1e-10)), (1e-12, 1e-13)]
