"""Each refusal rule of the two front ends is written once (docs/compiler.md, "One set of rules").

The checker of a program (`napkin/program/check.py`) holds the rules of a program, and refuses every
program by them, wherever it was written. The analysis of a model text (`napkin/model/semantic.py`)
refuses by a rule of the program only where it must refuse before the program exists, and then
through a function of `check`, which gives the code and the words of the refusal; the analysis gives
its place in the text (`self.fail(*check.no_store(...), node)`).

So the analysis writes no code of the checker's at a refusal of its own (`self.fail`, `self.report`,
`Refused`, `Problem`), except where the rule is its own: what only the analysis does, which `KEPT`
lists with the reason of each, as the table of docs/compiler.md does. The test fails when the
analysis refuses with a code of the checker's that `KEPT` does not allow, and when an entry of `KEPT`
no longer names a refusal of the analysis.
"""

import ast
from pathlib import Path

from napkin.program import check

ROOT = Path(__file__).resolve().parents[2]
CHECK = ROOT / 'napkin' / 'program' / 'check.py'
SEMANTIC = ROOT / 'napkin' / 'model' / 'semantic.py'

# The calls by which the analysis refuses, with the code as their first argument.
REFUSALS = {'fail', 'report', 'Refused', 'Problem'}

INFERENCE = (
    'the analysis infers the type and the unit of what the text writes, and a program holds them '
    'declared: it refuses what it cannot type before there is a program'
)
NAMES = (
    'the analysis resolves the names of the text before any part exists, and a program holds its '
    'paths resolved'
)
# Each code of the checker's that the analysis also refuses with by a rule of its own: the reason,
# and the functions of `semantic.Resolver` that refuse with it (None: any, for the inference).
KEPT = {
    'type': (INFERENCE, None),
    'unit': (INFERENCE, None),
    'unknown_name': (NAMES, None),
    'arguments': (
        'the analysis reads a call by its function, and a program holds a history, a reduction, a '
        'filter, a distribution, a draw and a priority by their parts, with no call to count the '
        'arguments of',
        {'history', 'call', 'reduction', 'keyed', 'categorical', 'distribution', 'drawn', 'allocation'},
    ),
    'collection': (
        'the analysis types collections: an empty literal takes its type from its place, a reduction '
        'reduces a projection, a collection is no input, and a read of an end of the flows of a '
        'collection is a store; a program holds them typed',
        {'reduction', 'literal', 'declaration', 'initializer', 'end'},
    ),
    'cycle': (
        'a value of a template whose type its own resolution needs: only the analysis infers types',
        {'value'},
    ),
    'enum_member': (
        'a bare member of an enum takes its enum from its place: only the analysis infers it',
        {'member_of'},
    ),
    'flow_end': (
        'a read of an end of a flow (`f.source`), which the analysis writes as the path of the store: '
        'a program has no such read',
        {'end'},
    ),
    'range': (
        'a range or a scale on what is no number, or on a member: a program holds a range only on a '
        'number value',
        {'param', 'finish', 'instance'},
    ),
}


def checker_codes():
    """The codes with which the checker refuses: of its `fail` calls, of the refusals that its
    functions return, and of the parts of a solver."""
    codes = {code for code, _ in check.SOLVER_PARTS.values()}
    for node in ast.walk(ast.parse(CHECK.read_text(), str(CHECK))):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'fail':
            first = node.args[0] if node.args else None
        elif isinstance(node, ast.Return) and isinstance(node.value, ast.Tuple) and node.value.elts:
            first = node.value.elts[0]
        else:
            continue
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            codes.add(first.value)
    return codes


def refusals(source, codes):
    """(code, function, line) of each refusal of `source` that writes one of `codes` itself: the
    function is the outermost one around it (a method of the resolver)."""
    found = []

    def visit(node, function):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                visit(child, function or child.name)
                continue
            if isinstance(child, ast.Call) and _callee(child) in REFUSALS and child.args:
                first = child.args[0]
                if isinstance(first, ast.Constant) and first.value in codes:
                    found.append((first.value, function, child.lineno))
            visit(child, function)

    visit(ast.parse(source), None)
    return found


def _callee(call):
    func = call.func
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id == 'self':
        return func.attr
    return func.id if isinstance(func, ast.Name) else None


def copies(found):
    """The refusals that `KEPT` does not allow."""
    wrong = []
    for code, function, line in found:
        reason, functions = KEPT.get(code, (None, set()))
        if reason is None or (functions is not None and function not in functions):
            wrong.append(f'semantic.py:{line} {function}: {code!r}')
    return wrong


def test_the_analysis_refuses_by_a_rule_of_the_program_only_through_check():
    found = refusals(SEMANTIC.read_text(), checker_codes())
    assert not copies(found), (
        'the analysis refuses with a code of the checker, by a copy of its rule: call the function of '
        '`check` that gives the refusal, or list the rule in KEPT with its reason\n'
        + '\n'.join(copies(found))
    )


def test_each_kept_refusal_is_still_one_of_the_analysis_and_a_code_of_the_checker():
    codes = checker_codes()
    found = refusals(SEMANTIC.read_text(), codes)
    stale = []
    for code, (_, functions) in KEPT.items():
        if code not in codes:
            stale.append(f'{code}: no code of the checker')
        for function in sorted(functions or {None}):
            if not any(each[0] == code and function in (None, each[1]) for each in found):
                stale.append(f'{code}: {function or "the analysis"} refuses with it no longer')
    assert not stale, stale


def test_the_scan_finds_a_copy_of_a_rule_of_the_checker():
    snippet = """
class Resolver:
    def keyed(self, node):
        self.fail('where_live', 'a copy of the rule of the checker', node)
        self.fail('arguments', 'a rule of the analysis', node)

    def literal(self, node):
        self.fail(*check.literal_twice(), node)
        raise Refused('duplicate_literal', 'a copy', node)
"""
    found = refusals(snippet, checker_codes())
    assert [(code, function) for code, function, _ in found] == [
        ('where_live', 'keyed'),
        ('arguments', 'keyed'),
        ('duplicate_literal', 'literal'),
    ]
    assert copies(found) == [
        "semantic.py:4 keyed: 'where_live'",
        "semantic.py:9 literal: 'duplicate_literal'",
    ]
