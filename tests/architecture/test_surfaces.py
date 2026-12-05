"""The side of a switch and the bound of a stock have one home: `napkin/engine/surfaces.py`.

At a contact, the signs of the rates of change of a switch on its two sides, σ− and σ+, decide what a
segment does: it crosses, it rests on the switch with the α of Filippov, σ+ / (σ+ - σ−), or it leaves by
the side rule (docs/design/decisions.md, change 38). A store on its bound is held there unless its net
rate releases it (`RELEASE_FACTOR`, change 10). surfaces.py writes each of these rules once (`classify`,
`control`, `released`, `held_flags`), and every method asks it. The tests here read the source of
`napkin/` and fail when a module other than surfaces.py

- classifies a switch by the signs of its two sides: a chained comparison of two values on the two sides
  of zero, `a > 0 > b` or `a < 0 < b`;
- computes an α of Filippov: the quotient of a value by its difference from another, `a / (a - b)` or
  `-a / (b - a)`;
- reads a factor of those rules: `RELEASE_FACTOR` and `RELEASE_EXACT_FACTOR` (the release of a bound) or
  `SLIDING_CONDITION` (the conditioning of a rest), which numerics.py defines.

A chain with an inclusive end (`low <= 0 <= high`: an interval that holds zero, `core/intervals.py`; a
bracket of a root, `locate.py`) classifies no switch, and the tests leave it alone, as they leave a
fraction of an interval (`(t - a) / (b - a)`).
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOME = 'napkin/engine/surfaces.py'
NUMERICS = 'napkin/engine/numerics.py'
# The factors of the rules of surfaces.py, which numerics.py defines.
FACTORS = {'RELEASE_FACTOR', 'RELEASE_EXACT_FACTOR', 'SLIDING_CONDITION'}


def _modules():
    for path in sorted((ROOT / 'napkin').rglob('*.py')):
        yield path.relative_to(ROOT).as_posix(), ast.parse(path.read_text(), filename=str(path))


def _zero(node):
    return isinstance(node, ast.Constant) and not isinstance(node.value, bool) and node.value == 0


def _sides(node):
    """Whether a comparison puts two values on the two sides of zero: `a > 0 > b`, `a < 0 < b`."""
    return (
        isinstance(node, ast.Compare)
        and len(node.ops) == 2
        and _zero(node.comparators[0])
        and type(node.ops[0]) is type(node.ops[1])
        and isinstance(node.ops[0], ast.Gt | ast.Lt)
    )


def _alpha(node):
    """Whether an expression is the quotient of a value by its difference from another: `a / (a - b)`, or
    `-a / (b - a)`."""
    if not (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div)):
        return False
    below, above = node.right, node.left
    if not (isinstance(below, ast.BinOp) and isinstance(below.op, ast.Sub)):
        return False
    if isinstance(above, ast.UnaryOp) and isinstance(above.op, ast.USub):
        return ast.dump(above.operand) == ast.dump(below.right)
    return ast.dump(above) == ast.dump(below.left)


def _found(tree):
    """What a module does of the rules of surfaces.py: (line, what)."""
    found = []
    for node in ast.walk(tree):
        if _sides(node):
            found.append((node.lineno, f'the sides of a switch: {ast.unparse(node)}'))
        elif _alpha(node):
            found.append((node.lineno, f'an alpha of Filippov: {ast.unparse(node)}'))
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in FACTORS:
            found.append((node.lineno, f'a factor of surfaces.py: {node.id}'))
        elif isinstance(node, ast.Attribute) and node.attr in FACTORS:
            found.append((node.lineno, f'a factor of surfaces.py: {node.attr}'))
        elif isinstance(node, ast.ImportFrom):
            found += [
                (node.lineno, f'a factor of surfaces.py: {each.name}')
                for each in node.names
                if each.name in FACTORS
            ]
    return found


def test_no_module_but_surfaces_py_classifies_a_switch_or_releases_a_bound():
    found = [
        f'{path}:{line}: {what}' for path, tree in _modules() if path != HOME for line, what in _found(tree)
    ]
    assert not found, 'a rule of surfaces.py outside it:\n' + '\n'.join(found)


def test_the_guard_finds_the_rules_that_it_forbids():
    """The detectors find the classification and the factors of surfaces.py itself, and the spellings
    of each rule in a snippet: so a module that held one would fail the test above. numerics.py only
    defines the factors."""
    home = [what for _, what in _found(ast.parse((ROOT / HOME).read_text()))]
    assert any(what.startswith('the sides of a switch') for what in home)
    assert {what.removeprefix('a factor of surfaces.py: ') for what in home} >= FACTORS
    assert _found(ast.parse((ROOT / NUMERICS).read_text())) == []
    spellings = [
        'if lower > 0 > upper:\n    rest = True\n',
        'repel = minus < 0 < plus\n',
        'alpha = plus / (plus - minus)\n',
        'alpha = -sigma[1] / (sigma[0] - sigma[1])\n',
        'from .numerics import RELEASE_FACTOR\n',
        'band = numerics.SLIDING_CONDITION * error\n',
    ]
    for text in spellings:
        assert len(_found(ast.parse(text))) == 1, text
    others = [
        'inside = low <= 0 <= high\n',
        'bracket = first < 0 <= final\n',
        'within = 0 < x < 1\n',
        'fraction = (t - a) / (b - a)\n',
        'opposite = a * b < 0\n',
        'RELEASE_FACTOR = 1e-12\n',
    ]
    for text in others:
        assert _found(ast.parse(text)) == [], text
