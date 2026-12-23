"""A segment whose rates hold runs on a line, with no solver (`Sparse._line`, `loop.line_step`).

The settings of a set can read a stock that moves and still hold between two moments: a request that
steps with the level reads the level, and its value stays the same until the level passes the step.
Where every setting of a set holds, the sharing gives the same rates at each time, so each stock moves
on a line and the step to the next event is exact. Where one of them moves, the solver integrates the
set. The rule asks what the settings read (`Vector.hold`) and no more: no name, no count and no shape
of a set enters it. No method has a formula of its own for a kind of model.

- **A tank of steps.** It drains at 2 L/h above 5 L and at 1 L/h at 5 L and below, from 10 L. It is at
  5 L at 2.5 h, where the step is within the band of the comparison (a part in 1e9 of the level, at
  2 L/h: 2.5e-9 h), and it is empty 5 h later.
- **Two tanks in one set.** The first tank asks by its steps and drains into the second, which asks by
  its level, `level / 4 h`. So the set moves: the second tank follows `y' = 2 - y / 4` from 10 L.
- **A chain of tanks**, each draining in proportion to its level at one of three rates. The exact levels
  are the first column of `exp(A t)`, with the matrix `A` of the rates (`scipy.linalg.expm`). The solver
  gives them within its tolerance.
"""

import dataclasses
import math

import numpy as np
import pytest
from scipy.linalg import expm

from napkin.engine import read, run
from napkin.engine.continuous import loop
from napkin.engine.timeline import dumps, loads, resume
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint, Checkpoint
from napkin.program.config import METHODS, ConfigurationError
from tests.engine.resume_parity import assert_resume_parity

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}
STEPS = """scenario "A tank of steps"
    horizon 9 h
tank:
    water: L = 10 L in [0, 20]
    flow drain: this.water -> SINK
        request = formula(2 L/h if this.water > 5 L else 1 L/h)
"""
PAUSED = (
    STEPS
    + """    pause = event():
        after {stop}
tank.pause.start()
"""
)
SHARED = """scenario "Two tanks"
    horizon 9 h
first:
    water: L = 10 L in [0, 20]
    flow drain: this.water -> second.water
        request = formula(2 L/h if this.water > 5 L else 1 L/h)
second:
    water: L = 10 L in [0, 40]
    flow drain: this.water -> SINK
        request = formula(this.water / 4 h)
"""


def level(record, program, name, t):
    (series,) = read(record, program, [name], [t])
    return series.values[0]


def compiled(text):
    model = compile_text(text, units=UNITS)
    return model.program, model.configuration


def forced(configuration, method):
    return dataclasses.replace(configuration, method=method)


@pytest.fixture
def solvers(monkeypatch):
    """The times at which the loop made a solver."""
    made, new = [], loop.solver

    def counted(field, t, *args, **kwargs):
        made.append(t)
        return new(field, t, *args, **kwargs)

    monkeypatch.setattr(loop, 'solver', counted)
    return made


@pytest.mark.parametrize('method', [None, 'sparse'])
def test_a_set_whose_rates_hold_while_its_stocks_move_has_no_solver(method, solvers):
    program, configuration = compiled(STEPS)
    record = run(program, forced(configuration, method))
    assert record.failure is None
    assert solvers == []
    for t, exact in ((1.0, 8.0), (2.5, 5.0), (4.5, 3.0), (7.4, 0.1), (8.0, 0.0)):
        assert level(record, program, 'tank.water', t) == pytest.approx(exact, abs=2e-8)
    (pieces,) = (history.pieces for history in record.histories if str(history.key) == 'tank.water')
    assert all(piece.curve is None for piece in pieces)  # each a line
    assert [piece.rate for piece in pieces[1:]] == [-2.0, -1.0, 0.0]  # after the value of the start


def test_a_set_with_one_setting_that_moves_goes_to_the_solver(solvers):
    program, configuration = compiled(SHARED)
    record = run(program, configuration)
    assert record.failure is None
    assert solvers
    # y' = 2 - y / 4 from 10 L: y = 8 + 2 e^(-t / 4), while the first tank is above 5 L.
    assert level(record, program, 'second.water', 2.0) == pytest.approx(8 + 2 * math.exp(-0.5), rel=1e-7)


@pytest.mark.parametrize('stop', ['1 h', '2.5 h', '6 h'])
def test_a_line_that_a_checkpoint_saves_goes_on_as_the_live_run(stop, solvers):
    """The checkpoint holds a line as a line, so the run made again from it has its floats."""
    program, configuration = compiled(PAUSED.format(stop=stop))
    live = run(program, configuration)
    stopped = run(program, configuration, (Breakpoint('tank.pause.step[0]'),))
    assert isinstance(stopped, Checkpoint)
    assert_resume_parity(live, resume(program, loads(dumps(stopped))))
    assert solvers == []


@pytest.mark.parametrize('n', [3, 12, 40])
def test_the_levels_of_a_chain_are_its_exact_solution_within_the_tolerance_of_the_solver(n):
    rates = [0.05 * (1 + k % 3) for k in range(n)]
    lines = ['scenario "A chain"', '    horizon 40 h', 'chain:']
    lines += [f'    c{k}: L = {int(k == 0)} L in [0,] scale 1 L' for k in range(n + 1)]
    for k, rate in enumerate(rates):
        lines += [f'    flow f{k}: this.c{k} -> this.c{k + 1}']
        lines += [f'        request = formula(this.c{k} * {rate!r} / 1 h)']
    program, configuration = compiled('\n'.join(lines) + '\n')
    record = run(program, configuration)
    assert record.failure is None
    matrix = np.zeros((n + 1, n + 1))
    for k, rate in enumerate(rates):
        matrix[k, k] -= rate
        matrix[k + 1, k] += rate
    # The solver holds the error of each step within rtol of the level and atol of its scale of 1 L.
    tolerance = 20 * (configuration.numerics.rtol + configuration.numerics.atol_factor)
    for t in (1.0, 7.3, 20.0, 40.0):
        exact = expm(matrix * t)[:, 0]
        levels = np.array([level(record, program, f'chain.c{k}', t) for k in range(n + 1)])
        assert np.abs(levels - exact).max() < tolerance
        assert levels.sum() == pytest.approx(1.0, abs=1e-12)


HELD = STEPS.replace(' if this.water > 5 L else 1 L/h', '')  # a drain of 2 L/h, which Lines can hold


@pytest.mark.parametrize(
    ('old', 'method', 'text'), [('component', 'sparse', STEPS), ('family', 'lines', HELD)]
)
def test_a_configuration_takes_the_older_name_of_a_method(old, method, text):
    program, configuration = compiled(text)
    renamed = forced(configuration, old)
    assert renamed == forced(configuration, method) and renamed.method == method
    assert old not in METHODS
    record = run(program, renamed)
    assert record.failure is None and record == run(program, forced(configuration, method))
    with pytest.raises(ConfigurationError):
        forced(configuration, old[:-1])
