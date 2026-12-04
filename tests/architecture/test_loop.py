"""One integration loop: `napkin/engine/continuous/loop.py`.

The loop holds the construction of the solver of a moving method, and it accepts each step of it
(`loop.accept_step`): the rate guard steps the solver, then the stall rule, the events and the progress
rule follow. A method supplies its field, its watches and its booking.

The tests here fail when a module of `napkin/` other than the loop and the module that holds the SciPy
helpers today (`napkin/engine/solvers.py`) makes a Radau solver or calls `solve_ivp`, and when a class
of a method (`ways.WAYS`), or a class that it inherits, steps a solver itself (`rate_guard.step`, or the
`step` of a solver). The modules and the classes that still do so are listed below, each with the part
of the repair that puts it on the loop. The lists only get shorter: a test fails when an entry has
nothing left to allow.
"""

import ast
import inspect
import textwrap
from pathlib import Path

import pytest

from napkin.engine.timeline.ways import WAYS

ROOT = Path(__file__).resolve().parents[2]
LOOP = 'napkin/engine/continuous/loop.py'
SCIPY = 'napkin/engine/solvers.py'
SOLVERS = ('Radau', 'solve_ivp')
# The modules that make a solver outside the loop, until their method runs on the loop.
MAKERS = {
    'napkin/engine/continuous/integrate.py': "Component's numerical segment (`radau`)",
    'napkin/engine/timeline/declared.py': "MovingDeclared's own driver (`_next`)",
}
# The classes of a method that step a solver themselves, until they run on the loop.
STEPPERS = {'MovingDeclared': 'its own driver (`_next`)'}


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


def test_only_the_loop_and_the_scipy_module_make_a_solver():
    making = {name for name, tree in _modules() if _made(tree)}
    assert LOOP in making
    assert making - {LOOP, SCIPY} <= set(MAKERS), 'a solver is made outside the loop'


@pytest.mark.parametrize('module', sorted(MAKERS))
def test_a_module_listed_as_making_a_solver_still_makes_one(module):
    tree = ast.parse((ROOT / module).read_text())
    assert _made(tree), f'{module} makes no solver now: take it off MAKERS'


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
    assert stepping <= set(STEPPERS), 'a method steps a solver outside the loop'
    assert stepping == set(STEPPERS), f'take {sorted(set(STEPPERS) - stepping)} off STEPPERS'


def test_the_loop_steps_the_solver():
    assert _steps(ast.parse((ROOT / LOOP).read_text()))
