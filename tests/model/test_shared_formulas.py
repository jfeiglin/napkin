"""Formulas that many formulas read: an analysis reads each one once, and gives the answer of the
definition, which follows every way to a formula.

The plan follows the formulas that an expression reads, to say whether an assertion reads only
what is fixed for the run (`Plan.asserts`). It keeps what it found for a formula. The
chain of 40 formulas, each reading the one before it twice, is in `tests/language/test_collections.py`.
"""

import textwrap

from napkin.engine.timeline import Plan
from napkin.model.compile import compile_text
from napkin.program.config import Configuration, Request
from tests.program.examples import UNITS

DIAMOND = """
    s:
        input p: person = 2 person
        w: person = 5 person
        shared = formula({shared})
        left = formula(this.shared + this.p)
        right = formula(this.shared + this.shared)
        top = formula(this.left + this.right)
        apart = formula(this.p + this.p)
    """


def fixed(shared, order):
    """{formula: whether the assertion that reads it is fixed}, with the assertions in `order`."""
    text = textwrap.dedent(DIAMOND.format(shared=shared))
    text += ''.join(f'assert s.{name} >= 0 person\n' for name in order)
    model = compile_text(text, UNITS)
    fixed = {origin for origin, _, _ in Plan.of(model.program, Configuration(Request(1))).asserts}
    return {name: f'assert[{i}]' in fixed for i, name in enumerate(order)}


def test_one_formula_on_a_stock_makes_each_assertion_that_reaches_it_one_over_state():
    """A diamond: `top` reads `left` and `right`, and both read `shared`. The answer for `top` is the
    same when another assertion has read `left`, `right` or `shared` before it."""
    names = ['shared', 'left', 'right', 'top', 'apart']
    for order in (names, names[::-1], ['top', 'apart', 'shared', 'right', 'left']):
        assert fixed('this.p', order) == dict.fromkeys(order, True)
        # Only `apart` does not reach the stock.
        assert fixed('this.w', order) == {name: name == 'apart' for name in order}
