"""A mechanism of the engine has one home, and its other users call it.

(The operations that the methods that move share have their rule with the other rules of the classes
of the methods: `tests/architecture/test_ways.py`.)

- The errors that the read of an expression of the program raises at a state that cannot read it
  are named at one place (`failures.UNREAD`): no other code of the engine lists them. (A probe that
  also gives up on a failure of the run lists that failure with them, in its own module, where the
  rule of the plain errors reads it: `tests/architecture/test_failures.py`.)
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENGINE = ROOT / 'napkin' / 'engine'
FAILURES = ENGINE / 'failures.py'

# What the read of an expression raises at a state that cannot read it (`failures.UNREAD`).
UNREAD = {'ExpressionError', 'TypeError', 'ValueError', 'ArithmeticError', 'LookupError'}


def _sources():
    for path in sorted(ENGINE.rglob('*.py')):
        yield path, ast.parse(path.read_text(encoding='utf-8'))


def _where(found):
    return {str(path.relative_to(ROOT)): lines for path, lines in found if lines}


def _listed(tree, names):
    """The lines of the tuples of a module that list the names `names`, each of them and no other."""
    return [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Tuple)
        and names == {each.id for each in node.elts if isinstance(each, ast.Name)}
    ]


def test_the_errors_of_a_side_that_the_state_cannot_read_are_listed_once():
    found = _where((path, _listed(tree, UNREAD)) for path, tree in _sources())
    home = str(FAILURES.relative_to(ROOT))
    assert set(found) == {home} and len(found[home]) == 1


def test_the_reader_of_the_lists_sees_a_list_in_a_handler():
    tree = ast.parse(
        'A = (ExpressionError, TypeError, ValueError, ArithmeticError, LookupError)\n'
        'try:\n    pass\n'
        'except (LookupError, ExpressionError, TypeError, ValueError, ArithmeticError):\n    pass\n'
        'B = (ExpressionError, TypeError)\n'
        'C = (ExpressionError, TypeError, ValueError, ArithmeticError, LookupError, SimulationError)\n'
    )
    assert _listed(tree, UNREAD) == [1, 4]
