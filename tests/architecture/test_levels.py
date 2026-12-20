"""The level of a stock is one float, the float of its method (docs/design/decisions.md, change 37;
`napkin/engine/timeline/books.py`).

A method holds the level of each of its stocks as its own float: the state of Radau, the line of a held
rate, the closed form of Component. A move adds and subtracts one float, and the books check a step
against the amounts of its legs in floats. Exact arithmetic (`Fraction`, `Decimal`, `rational`) stays
where an exact number is the answer (`EXACT` gives the reason of each function): a literal of the
model and its unit, and an override (rounded once); the clock of the moments; the opening of a stock
and its bounds (rounded once into its level); an edit of a checkpoint; the sign of a gap or of a turn
of a cubic at a crossing; the affine form of a captured value, for the time at which a request meets a
hard limit; the test of a release before cancellation; the exact search of rule E; the entry of a line
whose root is exact into its band; the gap and the band of a near tie, as the record writes them; and
the amounts of the legs and of the transfers, and the allowance of a finished store, which the record
keeps.

The test here fails when a function of the engine that `EXACT` does not list reads exact arithmetic,
and when a function of the list no longer does.
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENGINE = ROOT / 'napkin' / 'engine'
NAMES = {'Fraction', 'Decimal', 'rational'}

AMOUNT = 'the amount of a leg or of a transfer, which the record keeps, never a level'
CLOCK = 'the exact clock of the moments'
CROSSING = 'the sign of a gap or of a turn of a cubic at a crossing, which floats cannot tell'
LITERAL = 'an exact literal of the model, or the exact scale of its unit'
OPENING = 'the opening of a stock and its bounds, exact, rounded once into its level (`Stocks.open`)'
RELEASE = 'the test of a release on the accepted rates before cancellation (`surfaces.released_exactly`)'
SEARCH = (
    'the exact search of rule E, in exact fractions of the floats of a part: its levels, its corners '
    'and its test of a fixed point (`sharing._Search`, the ruling R3 under change 36)'
)
ENTRY = (
    'the time at which a line whose root is exact enters its band, from its sides in exact fractions '
    'of the clock or of the floats of the line and of what holds: the same from each origin, as a '
    'prediction of exact roots needs (`Triggers._line_entry`, docs/design/decisions.md, change 46); '
    'in exact ratios of integers, with the decimal of the factor and the floor of the band '
    '(`_band_entry`), and in fractions for the checked run (`Triggers._entry_lines`, `_exact_sides`); '
    'and the earliest time at which the run can read it within its band (`Triggers._entry_bound`)'
)
# Each function of the engine that reads exact arithmetic, and why: `path::qualified name`, with
# `<module>` for the top of a module.
EXACT = {
    'napkin/engine/continuous/transfers.py::MovingAmounts.clock_legs': AMOUNT,
    'napkin/engine/continuous/transfers.py::MovingAmounts.held_solution': AMOUNT,
    'napkin/engine/continuous/transfers.py::MovingAmounts.numerical': AMOUNT,
    'napkin/engine/continuous/transfers.py::_clock_polynomial': AMOUNT,
    'napkin/engine/continuous/transfers.py::_gauss_rule': AMOUNT,
    'napkin/engine/continuous/transfers.py::certified_amount': AMOUNT,
    'napkin/engine/continuous/transfers.py::clock_primitive': AMOUNT,
    'napkin/engine/continuous/transfers.py::held_elapsed': AMOUNT,
    'napkin/engine/continuous/transfers.py::polynomial_amount': AMOUNT,
    'napkin/engine/locate.py::_signed.gap': CROSSING,
    'napkin/engine/locate.py::_subdivide_turns': 'signs of a clock polynomial derivative at a turn',
    'napkin/engine/locate.py::_turn_sign': CROSSING,
    'napkin/engine/locate.py::_turns': CROSSING,
    'napkin/engine/numerics.py::<module>': RELEASE + ': its exact factor (`RELEASE_EXACT_FACTOR`)',
    'napkin/engine/report.py::_near_ties': 'the gap and the band of a near tie, as the record writes them',
    'napkin/engine/sharing.py::_Search._check': SEARCH,
    'napkin/engine/sharing.py::_Search._leaf': SEARCH,
    'napkin/engine/sharing.py::_Search._settle': SEARCH,
    'napkin/engine/sharing.py::_Search._target': SEARCH,
    'napkin/engine/sharing.py::_exact': SEARCH,
    'napkin/engine/sharing.py::_points': SEARCH,
    'napkin/engine/sharing.py::_points.holds': SEARCH,
    'napkin/engine/sharing.py::_rays': SEARCH,
    'napkin/engine/sharing.py::_rays.homogeneous': SEARCH,
    'napkin/engine/sharing.py::_rows': SEARCH,
    'napkin/engine/sharing.py::_solve_linear': SEARCH,
    'napkin/engine/sharing.py::_value': SEARCH,
    'napkin/engine/surfaces.py::released_exactly': RELEASE,
    'napkin/engine/timeline/checkpoints.py::Breaks.checked': 'an edit of a checkpoint: a decimal of its text',
    'napkin/engine/timeline/former.py::Former._result.number': LITERAL,
    'napkin/engine/timeline/moment.py::Clock.exact': CLOCK,
    'napkin/engine/timeline/moment.py::Clock.later': CLOCK,
    'napkin/engine/timeline/moment.py::Clock.value.exact': CLOCK,
    'napkin/engine/timeline/moment.py::_ExactUnits.normalize': LITERAL,
    'napkin/engine/timeline/moment.py::in_unit': LITERAL,
    'napkin/engine/timeline/occurrences.py::Occurrences._schedule': LITERAL,
    'napkin/engine/timeline/occurrences.py::Occurrences.carried': AMOUNT
    + ': the allowance of a finished store',
    'napkin/engine/timeline/plan.py::Plan._given_node': LITERAL + ': an override, rounded once',
    'napkin/engine/timeline/record.py::Declaration': LITERAL,
    'napkin/engine/timeline/record.py::Recorder._advance': AMOUNT,
    'napkin/engine/timeline/record.py::_number': LITERAL,
    'napkin/engine/timeline/record.py::in_unit': LITERAL,
    'napkin/engine/timeline/stocks.py::Stocks._bounds': OPENING,
    'napkin/engine/timeline/stocks.py::Stocks.amount.parts': OPENING,
    'napkin/engine/timeline/stocks.py::Stocks.bounds': OPENING,
    'napkin/engine/timeline/stocks.py::Stocks.open': OPENING,
    'napkin/engine/timeline/triggers.py::Triggers._entry_bound': ENTRY,
    'napkin/engine/timeline/triggers.py::Triggers._entry_lines': ENTRY,
    'napkin/engine/timeline/triggers.py::_band_entry': ENTRY,
    'napkin/engine/timeline/triggers.py::_exact_sides': ENTRY,
    'napkin/engine/timeline/triggers.py::Triggers.fire': LITERAL,
    'napkin/engine/timeline/way.py::MovingTransfers.capacity_turns.affine': (
        'an exact affine form of a captured value, for the exact time of a kink of the sharing, where a '
        'request on the clock meets a hard limit on the clock'
    ),
    'napkin/engine/timeline/way.py::Way.watch_leg': AMOUNT,
}


def _exact(tree):
    """{the qualified name of each function of a module that reads exact arithmetic (`NAMES`): its lines},
    with `<module>` for the top of the module."""
    found = {}

    def visit(node, where):
        for child in ast.iter_child_nodes(node):
            inner = where
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                inner = f'{where}.{child.name}' if where else child.name
            if (isinstance(child, ast.Name) and child.id in NAMES) or (
                isinstance(child, ast.Attribute) and child.attr in NAMES
            ):
                found.setdefault(where or '<module>', []).append(child.lineno)
            visit(child, inner)

    visit(tree, '')
    return found


def test_the_engine_reads_exact_arithmetic_only_where_an_exact_number_is_the_answer():
    found = {
        f'{path.relative_to(ROOT).as_posix()}::{where}'
        for path in sorted(ENGINE.rglob('*.py'))
        for where in _exact(ast.parse(path.read_text(), str(path)))
    }
    assert sorted(found - set(EXACT)) == []
    assert sorted(set(EXACT) - found) == []  # a function that no longer reads it leaves the list


def test_the_scan_finds_a_level_in_exact_arithmetic():
    """A second level: a method, or a helper of a move, that holds a level as an exact number."""
    snippet = (
        'class Lines(Way):\n'
        '    def level_at(self, store, t):\n'
        '        return Fraction(self.level0[store]) + Fraction(self.rate[store]) * (t - self.t0)\n'
        'def moved(level, amount):\n'
        '    return float(rational(level) - rational(amount))\n'
        'def plain(level, amount):\n'
        '    return level - amount\n'
    )
    assert set(_exact(ast.parse(snippet))) == {'Lines.level_at', 'moved'}
