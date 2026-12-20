"""One integration loop: `napkin/engine/continuous/loop.py`.

The loop holds the construction of the solver of a moving method, and it accepts each step of it
(`loop.accept_step`): the rate guard steps the solver, then the stall rule, the events and the progress
rule follow. A method supplies its field, its watches and its booking.

The tests here fail when a module of `napkin/` other than the loop makes a Radau solver (SciPy's, or
`scipy_adapter.Sided`, the Radau of the loop) or calls `solve_ivp` (the adapter of the private parts of
SciPy makes none, `test_scipy.py`), and when a class of
a method (`ways.WAYS`), or a class that it inherits, steps a solver itself (`rate_guard.step`, or the
`step` of a solver).
"""

import ast
import inspect
import textwrap
from pathlib import Path
from types import SimpleNamespace

import pytest
from scipy.integrate import Radau

from napkin.engine.continuous import scipy_adapter
from napkin.engine.timeline.way import MovingTransfers
from napkin.engine.timeline.ways import WAYS

ROOT = Path(__file__).resolve().parents[2]
LOOP = 'napkin/engine/continuous/loop.py'
# SciPy's Radau, each Radau of the adapter, and `solve_ivp`.
SOLVERS = (
    'Radau',
    *(
        name
        for name, found in vars(scipy_adapter).items()
        if isinstance(found, type) and issubclass(found, Radau) and found is not Radau
    ),
    'solve_ivp',
)


def _name(function):
    """The name that a call calls: `f` of `f(...)` and of `module.f(...)`."""
    if isinstance(function, ast.Name):
        return function.id
    if isinstance(function, ast.Attribute):
        return function.attr
    return None


def _made(tree):
    """The solvers that a tree makes or calls (`SOLVERS`)."""
    return {
        _name(node.func)
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and _name(node.func) in SOLVERS
    }


def _steps(tree):
    """Whether a tree steps a solver: a call of `rate_guard.step`, or of `step()` with no argument (the
    step of a SciPy solver). A step of the timeline (`way.step(levels)`) has arguments, or is the
    operation of a way."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        owner = node.func.value
        if node.func.attr == 'step' and isinstance(owner, ast.Name) and owner.id == 'rate_guard':
            return True
        if (
            node.func.attr == 'step'
            and isinstance(owner, ast.Name)
            and owner.id == 'solver'
            and not node.args
        ):
            return True
    return False


def _modules():
    for path in sorted((ROOT / 'napkin').rglob('*.py')):
        yield path.relative_to(ROOT).as_posix(), ast.parse(path.read_text(), filename=str(path))


def test_only_the_loop_makes_a_solver():
    assert 'Sided' in SOLVERS
    making = {name for name, tree in _modules() if _made(tree)}
    assert making == {LOOP}, 'a solver is made outside the loop'


def _classes():
    """Each class of a method, and each class of `napkin` that it inherits."""
    seen = {}
    for way in WAYS.values():
        for owner in way.__mro__:
            if owner.__module__.startswith('napkin.'):
                seen[owner.__name__] = owner
    return seen


def test_no_class_of_a_method_steps_a_solver_itself():
    stepping = {
        name
        for name, owner in _classes().items()
        if _steps(ast.parse(textwrap.dedent(inspect.getsource(owner))))
    }
    assert not stepping, f'{sorted(stepping)} step a solver outside the loop'


def test_the_moving_methods_enter_the_loop_in_one_place():
    owner = Path(inspect.getfile(MovingTransfers)).relative_to(ROOT).as_posix()
    uses = [
        (path, name)
        for path, tree in _modules()
        for node in ast.walk(tree)
        if isinstance(node, (ast.Attribute, ast.alias))
        if (name := node.attr if isinstance(node, ast.Attribute) else node.name) in {'accept_step', 'Cap'}
    ]
    assert sorted(uses) == [(owner, 'Cap'), (owner, 'accept_step')]


def test_a_follower_prepares_distinct_producers_before_reading_the_earliest_endpoint():
    seen = []

    class Producer:
        def __init__(self, end):
            self.end = end

        def make_next(self):
            seen.append(self.end)

        def peek(self):
            assert seen == [4, 2]
            return self.end

    first = Producer(4)
    way = SimpleNamespace(following={'a': first, 'b': Producer(2), 'c': first})
    assert MovingTransfers._followed_until(way, 5) == 2
    seen.clear()
    assert MovingTransfers._followed_until(way, 1) == 1


def test_the_loop_steps_the_solver():
    assert _steps(ast.parse((ROOT / LOOP).read_text()))


@pytest.mark.parametrize(
    ('snippet', 'made', 'steps'),
    [
        ('from scipy.integrate import Radau\nsolver = Radau(field, 0.0, y, 1.0)', {'Radau'}, False),
        ('answer = integrate.solve_ivp(field, (0.0, 1.0), y)', {'solve_ivp'}, False),
        ('while solver.t < end:\n    solver.step()', set(), True),
        ('rate_guard.step(way, solver, watches)', set(), True),
        ('way.step(levels)', set(), False),
    ],
)
def test_the_scan_finds_a_second_loop(snippet, made, steps):
    """A second integration loop: a module that makes a solver, or a method that steps one."""
    tree = ast.parse(snippet)
    assert (_made(tree), _steps(tree)) == (made, steps)
