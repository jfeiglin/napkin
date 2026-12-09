"""A mechanism of the engine has one home, and its other users call it.

(The operations that the methods that move share have their rule with the other rules of the classes
of the methods: `tests/architecture/test_ways.py`.)

- The registries of the sets and of the instances of a run (`Ways`: which instance holds a set,
  which set holds a name, the solvers that the run keeps, ...) change in `timeline/ways.py` and in
  no other module: a new set, a restored one and a projection pass the same methods.
- The answer of a condition is decided through its boolean structure in one function
  (`reads.decided`): the terms of `and` and `or` up to the one that decides, the selected side of a
  choice, a membership as its chain. The truth of a condition and its near-ties give that function
  their own reading of a comparison.
- Whether the rates of a connected set move between moments has one definition: the class of the
  set's method says it (`Way.moves`), and `ways.moves` asks the class of the method of a set
  (`plan.method_of`). No other module lists the methods that move, and none joins the way of a set
  with its flag again.
- The budget of evaluations of a run is counted at one place (`MovingTransfers._spend`), which
  alone reads the budget. The failure of a spent budget is made at one place
  (`failures.budget_spent`), and one function says whether a failure is that one
  (`failures.is_budget`): the name of its kind and its words are in `failures.py` and in no other
  module of the engine.
- No module of the engine asks an error for an attribute `kind` that it may not have: the kind of a
  failure is `failures.kind_of`, and the failure of the budget is `failures.is_budget`.
- One function says whether a dense output is that of a step of the solver, with its polynomial, or
  that of a step of no length (`dense.is_step`): no other code asks an output for its attribute `Q`.
- A line of a store starts again at one place (`HeldLines._restarted`): the recorder takes its piece
  and its next contact is due there, for the lines and for a declared solver whose problem holds.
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
WAYS = ENGINE / 'timeline' / 'ways.py'
PLAN = ENGINE / 'timeline' / 'plan.py'
WAY = ENGINE / 'timeline' / 'way.py'
DENSE = ENGINE / 'continuous' / 'dense.py'
BUDGET_KIND = 'evaluation_budget'
BUDGET_WORDS = 'Numerical evaluation budget exceeded'
# The methods of a list, a dict or a set that change it.
CHANGES = {
    'add',
    'append',
    'clear',
    'difference_update',
    'discard',
    'extend',
    'insert',
    'intersection_update',
    'pop',
    'popitem',
    'remove',
    'reverse',
    'setdefault',
    'sort',
    'symmetric_difference_update',
    'update',
}

# What the read of an expression raises at a state that cannot read it (`failures.UNREAD`).
UNREAD = {'ExpressionError', 'TypeError', 'ValueError', 'ArithmeticError', 'LookupError'}


def _sources():
    for path in sorted(ENGINE.rglob('*.py')):
        yield path, ast.parse(path.read_text(encoding='utf-8'))


def _where(found):
    return {str(path.relative_to(ROOT)): lines for path, lines in found if lines}


def _calls(tree, method):
    """(line, the function that holds it) of each call of a method `method` of an object in a module."""
    found = []

    def visit(node, inside):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            inside = node.name
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == method:
            found.append((node.lineno, inside))
        for child in ast.iter_child_nodes(node):
            visit(child, inside)

    visit(tree, None)
    return found


def test_a_line_of_a_store_starts_again_at_one_place():
    """`reaches` gives a line the time of its next contact: the one function that starts a line again
    calls it."""
    found = {
        str(path.relative_to(ROOT)): [inside for _, inside in calls]
        for path, tree in _sources()
        if (calls := _calls(tree, 'reaches'))
    }
    assert found == {'napkin/engine/timeline/held.py': ['_restarted']}


def test_the_reader_of_the_calls_names_the_function_of_each():
    tree = ast.parse(
        'class A:\n'
        '    def one(self):\n        self.lines.reaches(1, 2)\n'
        '    def two(self):\n        def inner():\n            lines.reaches(3, 4)\n        return reaches(5)\n'
    )
    assert _calls(tree, 'reaches') == [(3, 'one'), (6, 'inner')]


def _registries():
    """The registries of `Ways`: each attribute that its constructor makes, but the run and the plan."""
    tree = ast.parse(WAYS.read_text(encoding='utf-8'))
    (ways,) = [node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == 'Ways']
    (made,) = [node for node in ways.body if isinstance(node, ast.FunctionDef) and node.name == '__init__']
    return {
        node.attr
        for node in ast.walk(made)
        if isinstance(node, ast.Attribute)
        and isinstance(node.ctx, ast.Store)
        and isinstance(node.value, ast.Name)
        and node.value.id == 'self'
    } - {'run', 'plan'}


def _registry(node, names, aliases):
    """The registry of `Ways` that an expression names, below any index: `x.ways.sets`, `ways.sets`,
    or a local name that the function gave one (`aliases`). None for any other expression."""
    while isinstance(node, ast.Subscript):
        node = node.value
    if isinstance(node, ast.Name):
        return aliases.get(node.id)
    if isinstance(node, ast.Attribute) and node.attr in names:
        base = node.value
        if (isinstance(base, ast.Name) and base.id == 'ways') or (
            isinstance(base, ast.Attribute) and base.attr == 'ways'
        ):
            return node.attr
    return None


def _registry_writes(tree, names):
    """(line, the registry) of each place of a module that changes a registry of `Ways`: an assignment
    of it or of an item of it, a deletion, or a call of a method that changes it; also through a local
    name that holds it."""
    found = []
    functions = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)]
    for scope in [tree, *functions]:
        aliases = {}
        for node in ast.walk(scope):
            if isinstance(node, ast.Assign):
                held = _registry(node.value, names, {}) if isinstance(node.value, ast.Attribute) else None
                for target in node.targets:
                    if isinstance(target, ast.Name) and held is not None:
                        aliases[target.id] = held
        for node in ast.walk(scope):
            targets = ()
            if isinstance(node, ast.Assign | ast.Delete):
                targets = node.targets
            elif isinstance(node, ast.AugAssign | ast.AnnAssign):
                targets = (node.target,)
            elif (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in CHANGES
                and (held := _registry(node.func.value, names, aliases)) is not None
            ):
                found.append((node.lineno, held))
            for target in targets:
                for each in target.elts if isinstance(target, ast.Tuple | ast.List) else (target,):
                    if isinstance(each, ast.Name):
                        continue  # a local name takes a registry: the alias, which the calls above read
                    held = _registry(each, names, aliases)
                    if held is not None:
                        found.append((node.lineno, held))
    return sorted(set(found))


def test_the_registries_of_the_ways_change_in_their_module_only():
    names = _registries()
    assert {'sets', 'set_of', 'instances', 'kept', 'last', 'references', 'sampled'} <= names
    found = _where(
        (path, _registry_writes(tree, names))
        for path in sorted((ROOT / 'napkin').rglob('*.py'))
        if path != WAYS
        for tree in [ast.parse(path.read_text(encoding='utf-8'))]
    )
    assert found == {}


def test_the_reader_of_the_registries_sees_each_form_of_a_change():
    names = {'sets', 'last', 'instances', 'followers'}
    tree = ast.parse(
        'def one(run, ways):\n'
        '    ways.sets[1] = 2\n'
        '    run.ways.last = {}\n'
        '    run.ways.instances.append(3)\n'
        '    del self.run.ways.sets[4]\n'
        '    a, ways.followers = 5, set()\n'
        'def two(run):\n'
        '    held = run.ways.last\n'
        '    held[6] = 7\n'
        '    held.update(x=8)\n'
        'def reads(run, ways):\n'
        '    seen = ways.sets\n'
        '    return seen.get(9), run.ways.last[10], len(ways.instances), other.sets.append(11)\n'
    )
    assert _registry_writes(tree, names) == [
        (2, 'sets'),
        (3, 'last'),
        (4, 'instances'),
        (5, 'sets'),
        (6, 'followers'),
        (9, 'last'),
        (10, 'last'),
    ]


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


def _walks_of_a_condition(tree):
    """The functions of a module that answer a condition through its boolean forms: each innermost
    function that names the class of a boolean operation (`BoolOp`) and reads a membership as its
    chain (`membership`), and makes no boolean operation (`boolean`: a function that makes one
    writes an expression again, and answers none)."""
    found = []
    for function in ast.walk(tree):
        if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        inner = {
            id(node)
            for child in ast.walk(function)
            if child is not function
            and isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda)
            for node in ast.walk(child)
        }
        named = {
            node.attr if isinstance(node, ast.Attribute) else node.id
            for node in ast.walk(function)
            if id(node) not in inner and isinstance(node, ast.Attribute | ast.Name)
        }
        made = {
            node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id
            for node in ast.walk(function)
            if id(node) not in inner
            and isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute | ast.Name)
        }
        if {'BoolOp', 'membership'} <= named and 'boolean' not in made:
            found.append(function.name)
    return found


def test_the_answer_of_a_condition_is_decided_in_one_function():
    found = {
        path.relative_to(ROOT).as_posix(): walks
        for path, tree in _sources()
        if (walks := _walks_of_a_condition(tree))
    }
    assert found == {'napkin/engine/timeline/reads.py': ['decided']}


def test_the_reader_of_the_walks_sees_a_walk_in_a_function_inside_another():
    tree = ast.parse(
        'def outer(node):\n'
        '    def walk(part):\n'
        '        if isinstance(part, nodes.BoolOp):\n'
        '            return any(walk(each) for each in part.values)\n'
        '        return nodes.membership(part)\n'
        '    return walk(node)\n'
        'def other(part):\n'
        '    return isinstance(part, nodes.BoolOp)\n'
        'def written_again(part):\n'
        '    if isinstance(part, nodes.BoolOp):\n'
        '        return nodes.boolean(part.op, part.values)\n'
        '    return nodes.membership(part)\n'
    )
    assert _walks_of_a_condition(tree) == ['walk']


def _methods():
    """The names that the plan gives the methods of a connected set (`plan.METHODS`)."""
    for node in ast.parse(PLAN.read_text(encoding='utf-8')).body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Name) and node.value.id == 'METHODS':
            return {name.id for name in node.targets[0].elts}
    raise AssertionError('the plan names its methods in one assignment from METHODS')


def _lists_of_methods(tree, methods):
    """The lines of a module that ask whether a method is one of several that it lists: a test `in`
    or `not in` against a list that names two or more methods."""
    found = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Compare) and any(isinstance(op, ast.In | ast.NotIn) for op in node.ops)):
            continue
        for listed in node.comparators:
            if isinstance(listed, ast.Tuple | ast.List | ast.Set):
                named = [part for part in listed.elts if isinstance(part, ast.Name) and part.id in methods]
                if len(named) > 1:
                    found.append(node.lineno)
    return found


def _joins_of_way_and_flag(tree):
    """The lines of a module that join the way of a set with its flag `moves` in one boolean test,
    which is what `plan.method_of` does."""
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.BoolOp):
            read = {part.attr for part in ast.walk(node) if isinstance(part, ast.Attribute)}
            if {'way', 'moves'} <= read:
                found.append(node.lineno)
    return found


def _flags_of_registered_sets(tree):
    """The lines of a module that read the flag `moves` of a set of the registry of the sets
    (`sets[key][0].moves`), where `Ways.moving` and `Ways.moving_result` answer."""
    return [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and node.attr == 'moves'
        and isinstance(node.value, ast.Subscript)
        and isinstance(node.value.slice, ast.Constant)
        and node.value.slice.value == 0
    ]


def test_the_methods_that_move_are_listed_by_no_module():
    methods = _methods()
    assert methods == {'FAMILY', 'LINES', 'COMPONENT', 'SPARSE', 'DECLARED', 'MOVING_DECLARED'}
    found = [
        (
            path,
            sorted(
                {
                    *_lists_of_methods(tree, methods),
                    *_joins_of_way_and_flag(tree),
                    *_flags_of_registered_sets(tree),
                }
            ),
        )
        for path, tree in _sources()
        if path != PLAN
    ]
    assert _where(found) == {}


def test_the_reader_of_the_lists_of_methods_sees_a_list_and_a_join():
    tree = ast.parse(
        'a = connected.way in (COMPONENT, SPARSE)\n'
        'b = connected.way not in [FAMILY, LINES]\n'
        'c = connected.way in (COMPONENT,)\n'
        'for way in (FAMILY, LINES):\n'
        '    pass\n'
        'd = connected.way == DECLARED and connected.moves\n'
        'e = connected.way == DECLARED and moving[index]\n'
    )
    methods = {'FAMILY', 'LINES', 'COMPONENT', 'SPARSE', 'DECLARED', 'MOVING_DECLARED'}
    assert _lists_of_methods(tree, methods) == [1, 2]
    assert _joins_of_way_and_flag(tree) == [6]
    assert _flags_of_registered_sets(ast.parse('a = ways.sets[key][0].moves\nb = instance.moves\n')) == [1]


def _docstrings(tree):
    """The nodes of the docstrings of a module: they tell, and are no code."""
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                found.add(id(first.value))
    return found


def _texts(tree, wanted):
    """The lines of the string constants of a module that hold `wanted`, its docstrings left out."""
    told = _docstrings(tree)
    return [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and wanted in node.value
        and id(node) not in told
    ]


def _probes(tree, function, attribute):
    """The lines of the calls `function(x, 'attribute', ...)` of a module."""
    return [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == function
        and len(node.args) >= 2
        and isinstance(node.args[1], ast.Constant)
        and node.args[1].value == attribute
    ]


def _reads_of(tree, attribute):
    """(line, the function that holds it) of each read of an attribute `attribute` in a module."""
    found = []

    def visit(node, inside):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            inside = node.name
        if isinstance(node, ast.Attribute) and node.attr == attribute:
            found.append((node.lineno, inside))
        for child in ast.iter_child_nodes(node):
            visit(child, inside)

    visit(tree, None)
    return found


def test_the_budget_of_evaluations_is_counted_at_one_place():
    readers = {
        path.relative_to(ROOT).as_posix(): sorted({inside for _, inside in found})
        for path, tree in _sources()
        if (found := _reads_of(tree, 'max_evaluations'))
    }
    assert readers == {WAY.relative_to(ROOT).as_posix(): ['_spend']}


def test_the_failure_of_a_spent_budget_has_one_home():
    kinds = _where((path, _texts(tree, BUDGET_KIND)) for path, tree in _sources())
    words = _where((path, _texts(tree, BUDGET_WORDS)) for path, tree in _sources())
    home = str(FAILURES.relative_to(ROOT))
    assert set(kinds) == {home}
    assert set(words) == {home} and len(words[home]) == 1


def test_no_module_asks_an_error_for_a_kind_that_it_may_not_have():
    probes = _where(
        (path, _probes(tree, 'getattr', 'kind') + _probes(tree, 'hasattr', 'kind'))
        for path, tree in _sources()
    )
    assert probes == {}


def test_one_function_asks_whether_a_dense_output_has_a_polynomial():
    probes = _where(
        (path, _probes(tree, 'hasattr', 'Q') + _probes(tree, 'getattr', 'Q')) for path, tree in _sources()
    )
    home = str(DENSE.relative_to(ROOT))
    assert set(probes) == {home} and len(probes[home]) == 1


def test_the_readers_of_the_texts_and_the_probes_see_each_form():
    tree = ast.parse(
        '"""evaluation_budget in a docstring."""\n'
        'def f(problem, output):\n'
        '    """evaluation_budget."""\n'
        "    if getattr(problem, 'kind', None) == 'evaluation_budget':\n"
        "        return hasattr(output, 'Q')\n"
        "    return getattr(problem, 'other', None), kind_of(problem), plan.numerics.max_evaluations\n"
    )
    assert _texts(tree, BUDGET_KIND) == [4]
    assert _probes(tree, 'getattr', 'kind') == [4]
    assert _probes(tree, 'hasattr', 'Q') == [5]
    assert _reads_of(tree, 'max_evaluations') == [(6, 'f')]
