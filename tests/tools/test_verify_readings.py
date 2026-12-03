"""The verifier's comparison of readings (`tools/verify.py`, `readings`): what `read` gives of each listed
value at each time must stay the same, each number within the verifier's value rule."""

from tools import verify


def captured(values, paths=('tank.water', 'tank.alarm'), times=(0.0, 1.0)):
    return {'paths': list(paths), 'times': list(times), 'values': values}


BASE = captured([[1.0, 2.0], [False, True]])


def test_equal_readings_agree():
    assert verify.readings(BASE, BASE, {}) == ([], [])
    assert verify.readings(BASE, BASE, {}, exact=True) == ([], [])


def test_a_number_within_the_value_rule_is_a_note_and_one_beyond_it_a_difference():
    within = captured([[1.0, 2.0 + 1e-6], [False, True]])
    stops, notes = verify.readings(BASE, within, {})
    assert stops == [] and notes == ['readings differ by up to 1e-06 (tank.water at 1.0 h)']
    assert verify.readings(BASE, within, {}, exact=True)[0] == [
        'tank.water at 1.0 h: 2.0, now 2.000001 (by 1e-06, relative 5e-07)'
    ]
    beyond = captured([[1.0, 2.1], [False, True]])
    assert verify.readings(BASE, beyond, {})[0] == [
        'tank.water at 1.0 h: 2.0, now 2.1 (by 0.1, relative 0.0476)'
    ]


def test_another_yes_no_an_unavailable_value_or_another_list_differs():
    assert verify.readings(BASE, captured([[1.0, 2.0], [False, False]]), {})[0]
    unavailable = captured([[{'unavailable': 'the record stops at 0.5 h'}, 2.0], [False, True]])
    assert verify.readings(unavailable, BASE, {})[0]
    (stop,) = verify.readings(BASE, captured([[1.0, 2.0]], paths=('tank.water',)), {})[0]
    assert stop.startswith('the values read differ: 1 gone')
    assert verify.readings(BASE, captured([[1.0, 2.0], [False, True]], times=(0.0, 2.0)), {})[0]
