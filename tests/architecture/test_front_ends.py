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

The scan reads a code wherever the source holds it: as a string, either branch of a conditional, a
variable that holds one, or an argument for a parameter that becomes the code, as the checker's
`store(..., side)` once received `'move_end'`. A code of the checker that the scan cannot read fails
the test too (`unread`), so that no code escapes it.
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
        'filter, a draw and a priority by their parts, with no call to count the arguments of',
        {'history', 'call', 'reduction', 'keyed', 'drawn', 'allocation'},
    ),
    'distribution': (
        'the analysis counts the arguments of the call of a distribution as the text writes them, and '
        'the outcomes of a categorical by their names; a program holds the parameters of a distribution',
        {'categorical', 'distribution'},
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


def _callee(call):
    """The name of the function or the method that a call calls (`fail` of `self.fail(...)`)."""
    func = call.func
    if isinstance(func, ast.Attribute):
        return func.attr
    return func.id if isinstance(func, ast.Name) else None


def _strings(node):
    """The strings that an expression at the place of a code can be: a string, either branch of a
    conditional, or an item of the tuple, list or set that a code is compared with."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return {node.value}
    if isinstance(node, ast.IfExp):
        return _strings(node.body) | _strings(node.orelse)
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return set().union(*map(_strings, node.elts))
    return set()


def _assigned(target, value, name):
    """The expressions that an assignment `target = value` gives to the variable `name`."""
    if isinstance(target, ast.Name) and target.id == name:
        return [value]
    if isinstance(target, ast.Tuple) and isinstance(value, ast.Tuple):
        return [item for each, item in zip(target.elts, value.elts) if _assigned(each, item, name)]
    return []


def _starred(node):
    """The codes of the refusals written out as tuples in a starred argument
    (`*_at(where, ('code', message))`): the first item of each tuple."""
    tuples = (each for each in ast.walk(node) if isinstance(each, ast.Tuple) and each.elts)
    return set().union(*(_strings(each.elts[0]) for each in tuples))


def _parameters(function):
    """The names of the parameters of a function that a call gives by position, `self` left out."""
    names = [arg.arg for arg in (*function.args.posonlyargs, *function.args.args)]
    return names[1:] if names[:1] == ['self'] else names


def checker_codes(source=None):
    """The codes with which the checker refuses (`check.py`, or `source`): each string at the place
    of a code, and the codes of the parts of a solver. A code is at the place of a code where it is
    the first argument of a `fail` call or the first item of a tuple written in one, the first item
    of a returned tuple (a refusal that a function gives), a value of a variable or of a parameter
    named `code` (assigned to it, compared with it, its default, or an argument for it at a call of a
    function of the checker), or an argument for a parameter that a function passes on to one of
    these places (as `store(end, scope, where, what, 'flow_end')` would)."""
    tree = ast.parse(CHECK.read_text() if source is None else source)
    codes = {code for code, _ in check.SOLVER_PARTS.values()} if source is None else set()
    places = []
    functions = [node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
    for function in functions:
        names = [arg.arg for arg in (*function.args.posonlyargs, *function.args.args)]
        defaults = zip(reversed(names), reversed(function.args.defaults))
        keywords = zip(function.args.kwonlyargs, function.args.kw_defaults)
        places += [value for name, value in defaults if name == 'code']
        places += [value for arg, value in keywords if arg.arg == 'code' and value is not None]
    passes = _passes(functions, lambda call: _callee(call) == 'fail', lambda name: name == 'code')
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if _callee(node) == 'fail' and node.args:
                places.append(node.args[0])
                codes |= _starred(node.args[0]) if isinstance(node.args[0], ast.Starred) else set()
            places += [node.args[index] for index in passes.get(_callee(node), ()) if index < len(node.args)]
            places += [keyword.value for keyword in node.keywords if keyword.arg == 'code']
        elif isinstance(node, ast.Return) and isinstance(node.value, ast.Tuple) and node.value.elts:
            places.append(node.value.elts[0])
        elif isinstance(node, ast.Assign):
            places += [each for target in node.targets for each in _assigned(target, node.value, 'code')]
        elif isinstance(node, ast.Compare):
            sides = [node.left, *node.comparators]
            if any(isinstance(side, ast.Name) and side.id == 'code' for side in sides):
                places += sides
    for place in places:
        codes |= _strings(place)
    return codes


def _passes(functions, refuses, named):
    """For each function name, the positions of the parameters that become the code of a refusal:
    a parameter named as `named` says, or one that the function passes as the first argument of a
    call that `refuses`, or passes on to such a parameter of another function."""
    passes = {}
    for function in functions:
        names = _parameters(function)
        passes.setdefault(function.name, set()).update(i for i, name in enumerate(names) if named(name))
    changed = True
    while changed:
        changed = False
        for function in functions:
            names = _parameters(function)
            for node in ast.walk(function):
                if not isinstance(node, ast.Call):
                    continue
                given = [node.args[0]] if refuses(node) and node.args else []
                given += [node.args[i] for i in passes.get(_callee(node), ()) if i < len(node.args)]
                for arg in given:
                    if isinstance(arg, ast.Name) and arg.id in names:
                        index = names.index(arg.id)
                        if index not in passes[function.name]:
                            passes[function.name].add(index)
                            changed = True
    return passes


def unread(source):
    """The `fail` calls of the checker (`source`) whose code the scan cannot read: a code that is no
    string, no conditional of them, no variable named `code` and no refusal that a function gives
    (`*_at(where, no_store(...))`, whose code the function returns)."""

    def readable(node):
        if isinstance(node, ast.IfExp):
            return readable(node.body) and readable(node.orelse)
        if isinstance(node, ast.Starred):
            return isinstance(node.value, ast.Call)
        named = isinstance(node, ast.Name) and node.id == 'code'
        return named or (isinstance(node, ast.Constant) and isinstance(node.value, str))

    return [
        f'check.py:{node.lineno}: {ast.unparse(node.args[0])}'
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call) and _callee(node) == 'fail' and node.args and not readable(node.args[0])
    ]


def refusals(source, codes):
    """(code, function, line) of each refusal of `source` that writes one of `codes` itself: the
    function is the outermost one around it (a method of the resolver). The code is written as a
    string, a conditional of them, a variable of the function that holds one, a tuple in a starred
    argument, or an argument for a parameter of a function of `source` that becomes the code of its
    refusal (a helper that refuses with the code that it takes)."""
    tree = ast.parse(source)
    functions = [node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
    passes = _passes(functions, lambda call: _callee(call) in REFUSALS, lambda name: False)
    found = set()

    def written(first, inner):
        if isinstance(first, ast.Starred):
            return _starred(first.value)
        if isinstance(first, ast.Name) and inner is not None:
            assigned = (
                value
                for node in ast.walk(inner)
                if isinstance(node, ast.Assign)
                for target in node.targets
                for value in _assigned(target, node.value, first.id)
            )
            return set().union(*map(_strings, assigned))
        return set() if isinstance(first, (ast.Tuple, ast.List, ast.Set)) else _strings(first)

    def visit(node, function, inner):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                visit(child, function or child.name, child)
                continue
            if isinstance(child, ast.Call):
                given = [child.args[0]] if _callee(child) in REFUSALS and child.args else []
                given += [child.args[i] for i in passes.get(_callee(child), ()) if i < len(child.args)]
                for arg in given:
                    found.update((code, function, child.lineno) for code in written(arg, inner) & codes)
            visit(child, function, inner)

    visit(tree, None, None)
    return sorted(found, key=lambda each: (each[2], each[0]))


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


def test_the_scan_reads_the_code_of_each_refusal_of_the_checker():
    assert not unread(CHECK.read_text()), (
        'the scan cannot read the code of these refusals of the checker: write the code as a string, '
        'or hold it in a variable or a parameter named `code`\n' + '\n'.join(unread(CHECK.read_text()))
    )


def test_the_scan_reads_a_code_that_a_helper_of_the_checker_takes():
    snippet = """
def no_store(code, what):
    one = 'one stored number' if code == 'flow_end' else 'one store'
    return code, f'{what}: {one}'


class Checker:
    def store(self, end, what, code):
        self.fail(*_at(end, no_store(code, what)))

    def ends(self, end, kind):
        self.store(end, 'an end', kind)

    def statement(self, end, plain):
        self.ends(end, 'move_end')
        self.store(end, 'the source', code='route_end')
        self.fail('unit' if plain else 'type', end, 'a rule of units')
        self.fail(*_at(end, ('trigger_start', 'a tuple written out')))
        code = 'cycle'
        self.fail(code, end, 'a code in a variable')
"""
    assert checker_codes(snippet) == {
        'flow_end',
        'move_end',
        'route_end',
        'unit',
        'type',
        'trigger_start',
        'cycle',
    }
    assert unread(snippet) == []
    assert unread('def f(self, rule):\n    self.fail(rule[0], "x", "y")\n') == ['check.py:2: rule[0]']


def test_the_scan_finds_a_copy_of_a_rule_of_the_checker():
    snippet = """
class Resolver:
    def keyed(self, node):
        self.fail('where_live', 'a copy of the rule of the checker', node)
        self.fail('arguments', 'a rule of the analysis', node)

    def literal(self, node):
        self.fail(*check.literal_twice(), node)
        raise Refused('duplicate_literal', 'a copy', node)

    def transfer(self, node, plain):
        code = 'move_end' if plain else 'unit'
        self.fail(code, 'a copy in a variable', node)
        self.fail(*('move_end', 'a copy written as a tuple'), node)
        self.refuse_end('flow_end', node)

    def refuse_end(self, kind, node):
        self.fail(kind, 'a copy through a helper', node)
"""
    found = refusals(snippet, checker_codes())
    assert [(code, function) for code, function, _ in found] == [
        ('where_live', 'keyed'),
        ('arguments', 'keyed'),
        ('duplicate_literal', 'literal'),
        ('move_end', 'transfer'),
        ('unit', 'transfer'),
        ('move_end', 'transfer'),
        ('flow_end', 'transfer'),
    ]
    assert copies(found) == [
        "semantic.py:4 keyed: 'where_live'",
        "semantic.py:9 literal: 'duplicate_literal'",
        "semantic.py:13 transfer: 'move_end'",
        "semantic.py:14 transfer: 'move_end'",
        "semantic.py:15 transfer: 'flow_end'",
    ]
