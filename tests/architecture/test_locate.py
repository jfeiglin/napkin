"""Every search for a crossing in the engine has one home: `napkin/engine/locate.py`.

A crossing is the first time at which a surface of a run changes: a stock reaches its bound, a
comparison changes its answer, a held stock is released, a keyed read selects another entry. One
locator places each of them by the band rule (`docs/language/numerics.md`). The tests here read the
source of `napkin/` and fail when a module other than locate.py

- imports a root finder of SciPy (`brentq`, `bisect`, `ridder`, `toms748`, `newton`, `root_scalar` and
  the others of `scipy.optimize`), or reads one as an attribute of `scipy.optimize`;
- holds a bisection in the engine: a loop that sets a name to the middle of two others, and then one of
  those two to it or to the middle itself, which narrows a bracket around a change.

The module `bisect` of the standard library searches sorted lists (`record.py`, `report.py`,
`sparse.py`): it finds no crossing, and the tests leave it alone. A loop that halves a cell to fit a
curve or to prove a bound keeps both halves (the fits of `timeline/record.py`,
`continuous/rate_guard.py`): it narrows no bracket. The packages other than the engine search for the
size of a drawing (`napkin/draw`) and the edge of a basin in the space of parameters (`napkin/dynamics`),
which are not crossings of a run.
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOME = 'napkin/engine/locate.py'

# The root finders of `scipy.optimize`: those of one variable, and those of a system.
FINDERS = {
    'bisect',
    'brenth',
    'brentq',
    'fixed_point',
    'fsolve',
    'newton',
    'ridder',
    'root',
    'root_scalar',
    'toms748',
}

# The bisections of the engine outside locate.py, by module and function, with the reason of each.
EXEMPT = {
    ('napkin/engine/timeline/record.py', '_switches'): (
        'the reader of a record locates a change of a recorded yes/no or text between the points of its '
        'fit, after the run: a search of the record, which the run does not read'
    ),
}


def _modules(root='napkin'):
    for path in sorted((ROOT / root).rglob('*.py')):
        yield path.relative_to(ROOT).as_posix(), ast.parse(path.read_text(), filename=str(path))


def _optimize(node):
    """Whether an expression names `scipy.optimize`: `optimize` or `scipy.optimize`."""
    if isinstance(node, ast.Name):
        return node.id == 'optimize'
    return isinstance(node, ast.Attribute) and node.attr == 'optimize'


def _finders(tree):
    """The root finders of SciPy that a tree imports or reads, with their lines."""
    found = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.ImportFrom)
            and not node.level
            and (node.module or '').startswith('scipy.optimize')
        ):
            found += [(node.lineno, alias.name) for alias in node.names if alias.name in FINDERS | {'*'}]
        elif isinstance(node, ast.Attribute) and node.attr in FINDERS and _optimize(node.value):
            found.append((node.lineno, node.attr))
    return found


def _names(node):
    """The names of an expression that is a name, or a tuple of them (None for another expression)."""
    if isinstance(node, ast.Name):
        return [node.id]
    if isinstance(node, ast.Tuple):
        return [element.id if isinstance(element, ast.Name) else None for element in node.elts]
    return None


def _half(node):
    """The expression that a halving takes: x for `0.5 * x`, `x * 0.5`, `x / 2`."""
    if not isinstance(node, ast.BinOp):
        return None
    left, right = node.left, node.right
    if isinstance(node.op, ast.Mult) and isinstance(left, ast.Constant) and left.value == 0.5:
        return right
    if isinstance(node.op, ast.Mult) and isinstance(right, ast.Constant) and right.value == 0.5:
        return left
    if isinstance(node.op, ast.Div) and isinstance(right, ast.Constant) and right.value == 2:
        return left
    return None


def _middle(node):
    """The two ends of a middle: {a, b} for `0.5 * (a + b)` (and its other spellings) or for
    `a + 0.5 * (b - a)`; None for another expression."""
    half = _half(node)
    if isinstance(half, ast.BinOp) and isinstance(half.op, ast.Add):
        ends = [_names(half.left), _names(half.right)]
        if all(end is not None and len(end) == 1 for end in ends):
            return {ends[0][0], ends[1][0]}
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        for start, rest in ((node.left, node.right), (node.right, node.left)):
            width = _half(rest)
            if (
                isinstance(start, ast.Name)
                and isinstance(width, ast.BinOp)
                and isinstance(width.op, ast.Sub)
                and isinstance(width.right, ast.Name)
                and isinstance(width.left, ast.Name)
                and width.right.id == start.id
            ):
                return {start.id, width.left.id}
    return None


def _assignments(loop):
    """The pairs (target, value) of the names that a loop sets, its walrus included, without the
    bodies of the functions that it defines."""
    pending, found = [loop], []
    while pending:
        node = pending.pop()
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda | ast.ClassDef):
                continue
            pending.append(child)
        if isinstance(node, ast.Assign):
            pairs = [(target, node.value) for target in node.targets]
        elif isinstance(node, ast.AnnAssign | ast.NamedExpr) and node.value is not None:
            pairs = [(node.target, node.value)]
        else:
            continue
        for target, value in pairs:
            if (
                isinstance(target, ast.Tuple)
                and isinstance(value, ast.Tuple)
                and len(target.elts) == len(value.elts)
            ):
                found += zip(target.elts, value.elts)
            else:
                found.append((target, value))
    return [(target.id, value) for target, value in found if isinstance(target, ast.Name)]


def _bisections(tree):
    """The bisections of a tree: (line, function) of each loop that narrows a bracket by its middle."""
    found = []

    def visit(node, function):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                visit(child, child.name)
                continue
            if isinstance(child, ast.While | ast.For):
                pairs = _assignments(child)
                middles = {name: ends for name, value in pairs if (ends := _middle(value))}
                narrowed = any(
                    (target in middles.get(value.id, ()) if isinstance(value, ast.Name) else False)
                    or target in (_middle(value) or ())
                    for target, value in pairs
                )
                if narrowed:
                    found.append((child.lineno, function))
            visit(child, function)

    visit(tree, None)
    return found


def test_the_root_finders_of_scipy_are_read_only_by_the_locator():
    found = [
        f'{path}:{line}: {name}' for path, tree in _modules() if path != HOME for line, name in _finders(tree)
    ]
    assert not found, 'a root finder of SciPy outside locate.py:\n' + '\n'.join(found)


def test_the_engine_bisects_only_in_the_locator():
    found = [
        f'{path}:{line}: {function}'
        for path, tree in _modules('napkin/engine')
        if path != HOME
        for line, function in _bisections(tree)
        if (path, function) not in EXEMPT
    ]
    assert not found, 'a bisection outside locate.py:\n' + '\n'.join(found)


def test_each_exemption_is_still_a_bisection():
    """An exemption that names no bisection any more goes from the list."""
    present = {
        (path, function) for path, tree in _modules('napkin/engine') for _, function in _bisections(tree)
    }
    assert set(EXEMPT) <= present, sorted(set(EXEMPT) - present)


def test_the_guard_finds_the_searches_that_it_forbids():
    """The detectors find the bisections and the root finder of the locator itself, and the spellings
    of a bisection: so a module that held one would fail the tests above."""
    tree = ast.parse((ROOT / HOME).read_text())
    assert _bisections(tree)
    spellings = [
        'while b - a > t:\n    m = 0.5 * (a + b)\n    if f(m): b = m\n    else: a = m\n',
        'while b - a > t:\n    m = (a + b) / 2\n    a, fa = m, f(m)\n',
        'for _ in range(60):\n    m = a + 0.5 * (b - a)\n    b = m\n',
        'while (m := a + (b - a) / 2) not in (a, b):\n    a = m\n',
        'while b - a > t:\n    a = 0.5 * (a + b)\n',
    ]
    for text in spellings:
        assert _bisections(ast.parse(text)), text
    kept = 'while cells:\n    a, b = cells.pop()\n    m = 0.5 * (a + b)\n    cells += [(a, m), (m, b)]\n'
    assert not _bisections(ast.parse(kept))
    assert _finders(
        ast.parse('from scipy.optimize import brentq\nimport scipy.optimize\nscipy.optimize.ridder')
    )
