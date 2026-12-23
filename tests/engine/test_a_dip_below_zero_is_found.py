"""A setting that goes below zero stops the run at the first time at which it is so, on every method
(docs/language/flows-and-solvers.md; docs/engine/README.md, "A negative setting"): also where it is so only
just before a switch."""

import pytest

from napkin.engine import methods_for, run
from napkin.model.compile import compile_text
from napkin.program.config import METHODS, Configuration, Request

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}
BAND = 1e-9  # of the comparison with zero, for a rate of the scale 1 L/h
SOLVER = """    share = solver:
        solve_for:
            this.meter.actual_rate
"""
AT = 0.812345  # h: no time that a method reads for another reason


def stops(text):
    """{method: (the time, the kind) of the failure} on the engine's choice and each method that holds
    every set of the program."""
    program = compile_text(text, UNITS).program
    held = methods_for(program, Configuration(Request(2))).values()
    found = {}
    for method in (None, *(m for m in METHODS if all(m in listed for listed in held))):
        failure = run(program, Configuration(Request(2), method=method)).failure
        found[method] = failure and (failure.t, failure.detail('kind'))
    return found


def meter(setting, value, sink='SINK', solver='', body=''):
    other = 'capacity = 5 L/h' if setting == 'request' else 'request = 1 L/h'
    return f"""plant:
    water: L = 10 L
{body}    flow meter: SOURCE -> {sink}
        {setting} = {value}
        {other}
{solver}"""


@pytest.mark.parametrize('solver', ['', SOLVER], ids=['local', 'solver'])
@pytest.mark.parametrize('sink', ['SINK', 'this.water'], ids=['pipe', 'stock'])
@pytest.mark.parametrize('setting', ['request', 'capacity'])
@pytest.mark.parametrize('gap', ['0.000000005', '0.00000001', '0.0000001'])
def test_a_setting_that_is_below_zero_just_before_a_switch_stops_the_run_there(gap, setting, sink, solver):
    """The setting falls at 1 L/h each hour, and is -gap at the switch, which gives it 1 L/h. The gap is
    less than the tolerance to which a method places a change, or more."""
    value = f'formula(({AT} - {gap} - (t / (1 h))) * (1 L/h) if t < {AT} h else 1 L/h)'
    found = stops(meter(setting, value, sink, solver))
    assert len(found) > 1
    (at, kind), *others = found.values()
    assert kind == 'bad_setting' and at == pytest.approx(AT - float(gap) + BAND, abs=1e-15)
    assert others == [(at, kind)] * len(others)


@pytest.mark.parametrize('sink', ['SINK', 'this.water'], ids=['pipe', 'stock'])
def test_a_side_that_the_program_leaves_before_it_fails_stops_nothing(sink):
    """At the switch the falling side is zero, and past it that side has no meaning: it is below zero on
    the clock, and has no value under the root."""
    for side in ('(0.812345 - (t / (1 h))) * (1 L/h)', 'sqrt(0.812345 - (t / (1 h))) * (1 L/h)'):
        found = stops(meter('request', f'formula({side} if t < {AT} h else 1 L/h)', sink))
        assert set(found.values()) == {None}


@pytest.mark.parametrize('solver', ['', SOLVER], ids=['local', 'solver'])
def test_a_side_that_a_level_leaves_before_it_fails_stops_nothing(solver):
    """The tank falls through 9.187655 L at 1 L/h. The engine finds the switch to within a tolerance, and the
    side above it has a value below zero, or none, past it."""
    drain = '    flow drain: this.water -> SINK\n        request = 1 L/h\n'
    for side in ('(this.water - 9.187655 L) / (1 h)', 'sqrt((this.water - 9.187655 L) / (1 L)) * (1 L/h)'):
        value = f'formula({side} if this.water > 9.187655 L else 1 L/h)'
        found = stops(meter('request', value, 'SINK', solver, drain))
        assert set(found.values()) == {None} and (solver or len(found) > 1)
