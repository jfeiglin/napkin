"""The comparison policy owns the tables that depend on definitions, bindings and tolerance."""

import ast
from pathlib import Path
from types import CodeType

from napkin.core import ops
from napkin.core.comparisons import Comparisons

NAPKIN = Path(__file__).resolve().parents[2] / 'napkin'
OWNER = NAPKIN / 'core' / 'comparisons.py'
TABLES = {name for name, value in vars(Comparisons(None)).items() if isinstance(value, dict)}
TABLES.update(('literals', 'literal_gaps', 'floors'))  # retired tables


def _accesses(source):
    """Direct table accesses through a registry or a local name for its policy."""
    tree = ast.parse(source)
    aliases = {'comparisons'}

    def policy(node):
        return (
            (isinstance(node, ast.Attribute) and node.attr == 'comparisons')
            or (isinstance(node, ast.Name) and node.id in aliases)
            or (
                isinstance(node, ast.Call)
                and ast.unparse(node.func).split('.')[-1] in {'Comparisons', 'rebound', 'for_row'}
            )
        )

    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and policy(node.value):
            aliases.update(t.id for t in node.targets if isinstance(t, ast.Name))
    return [
        (node.lineno, ast.unparse(node))
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute) and node.attr in TABLES and policy(node.value)
    ]


def test_only_comparisons_manages_its_tables():
    assert [
        (path.relative_to(NAPKIN), line, access)
        for path in NAPKIN.rglob('*.py')
        if path != OWNER and 'comparisons' in (source := path.read_text())
        for line, access in _accesses(source)
    ] == []


def test_the_scan_finds_a_reader_a_writer_and_a_direct_clear():
    assert _accesses('plan.units.comparisons.literals.clear()') == [(1, 'plan.units.comparisons.literals')]
    assert _accesses('view = registry.comparisons\nview._rows[key] = value') == [(2, 'view._rows')]
    assert _accesses('view = Comparisons(units)\nx = view._floors[key]') == [(2, 'view._floors')]
    assert not _accesses('units.comparisons.invalidate_definitions()\nplan.floors.of(name)')


def _exponent_rules(source):
    """Look at folded constants inside each function without executing any of the source."""
    pending = [compile(source, '<power rules>', 'exec')]
    found = []
    while pending:
        for value in pending.pop().co_consts:
            if isinstance(value, CodeType):
                pending.append(value)
            elif value in (ops.EXPONENT_LIMIT, ops.EXPONENT_ERROR):
                found.append(value)
    return found


def test_the_core_power_domain_lives_in_the_operation_contract():
    for bound in ('1024', '2 ** 10', '1 << 10'):
        assert _exponent_rules(f'def check(power):\n    return abs(power) > {bound}') == [1024]
    assert _exponent_rules("raise ValueError('Exponent exceeds supported magnitude 1024')")
    assert not _exponent_rules('if ops.exponent_too_large(power): raise ValueError(ops.EXPONENT_ERROR)')
    assert [
        (path.name, rule)
        for path in (NAPKIN / 'core').glob('*.py')
        if path.name != 'ops.py'
        for rule in _exponent_rules(path.read_text())
    ] == []
