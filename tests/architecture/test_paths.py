"""A path of a program has one resolver: the check of the program (`napkin/program/check.py`), which
publishes what each path names in each scope (`check.resolved`, `Paths.of(path, scope).chain`). The
plan (`napkin/engine/timeline/plan.py`) and the proofs (`napkin/program/proofs.py`) read it, and map
what it names onto the members (a link to its member, a collection to its members, an event to its
occurrences); neither resolves a path again.

So neither module:

- makes a resolver of its own (`check.Resolver`);
- looks up a step by its name in the program: a part of a template (`Template.part`) or a value of the
  root (`Program.root_value`);
- walks a step without what the check names for it: each `_step` takes the check's `Found` (`found`);
- refuses what the check refuses: a program that the check passed has no type error, and the plan
  checks what the check holds with a fault of the engine (an `InternalFault` that names the fault),
  never with a refusal of a kind of the program.
"""

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
READERS = (ROOT / 'napkin' / 'engine' / 'timeline' / 'plan.py', ROOT / 'napkin' / 'program' / 'proofs.py')
LOOKUPS = ('part', 'root_value')


def tree(module):
    return ast.parse(module.read_text(), filename=str(module))


def _resolves(tree):
    """Whether a module makes a resolver of its own: it names `Resolver`."""
    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    names |= {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
    return 'Resolver' in names


def _lookups(tree):
    """The lines where a module looks up a step by its name (`LOOKUPS`)."""
    return [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in LOOKUPS
    ]


def _steps(tree):
    """{the name of each step of a module (`_step`, `_flow_step`): whether it takes what the check
    names (`found`)}, with their lines."""
    return {
        (node.name, node.lineno): 'found' in [arg.arg for arg in node.args.args]
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name in ('_step', '_flow_step')
    }


@pytest.mark.parametrize('module', READERS, ids=lambda module: module.name)
def test_a_reader_of_paths_makes_no_resolver(module):
    assert not _resolves(tree(module))


@pytest.mark.parametrize('module', READERS, ids=lambda module: module.name)
def test_a_reader_of_paths_looks_up_no_step_by_its_name(module):
    assert not _lookups(tree(module)), f'{module.name}: lines {_lookups(tree(module))}'


@pytest.mark.parametrize('module', READERS, ids=lambda module: module.name)
def test_each_step_of_a_reader_of_paths_takes_what_the_check_names(module):
    steps = _steps(tree(module))
    assert steps
    assert [where for where, takes in steps.items() if not takes] == [], module.name


def test_the_scan_finds_a_second_resolver_of_paths():
    """A reader that resolves a path itself: with a resolver of its own, by a lookup of a step by its
    name, or with a step that does not take what the check names."""
    assert _resolves(ast.parse('names = check.Resolver(program).names(scope)'))
    assert _lookups(ast.parse("member = template.part('water')")) == [1]
    assert _lookups(ast.parse("member = program.root_value('tank')")) == [1]
    assert _steps(ast.parse('def _step(self, node, scope):\n    return node')) == {('_step', 1): False}
    assert _steps(ast.parse('def _step(self, node, found):\n    return found')) == {('_step', 1): True}


def test_the_plan_refuses_no_type_error_that_the_check_refuses():
    text = READERS[0].read_text()
    assert '(a type error)' not in text


# The words of a failure of the plan that finds a part that the check of the program passed, and that
# the plan cannot read.
PASSED = 'the check passed'


def _held(tree):
    """The failures of a module that say that the check of the program passed what they find: (line,
    the kind of the failure, or the type of the error where it gives no kind)."""
    found = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call)):
            continue
        call = node.exc
        words = ''.join(
            each.value
            for each in ast.walk(call)
            if isinstance(each, ast.Constant) and isinstance(each.value, str)
        )
        if PASSED not in words:
            continue
        kind = next((keyword.value for keyword in call.keywords if keyword.arg == 'kind'), None)
        name = getattr(call.func, 'id', getattr(call.func, 'attr', None))
        found.append((node.lineno, kind.value if isinstance(kind, ast.Constant) else name))
    return found


def test_the_plan_checks_what_the_check_holds_with_a_fault_of_the_engine():
    held = _held(tree(READERS[0]))
    assert len(held) > 10  # the scan finds the checks of the plan
    assert [each for each in held if each[1] != 'InternalFault'] == []


def test_the_scan_finds_a_refusal_of_what_the_check_holds():
    """A check of what the check of the program holds that refuses the program: with a kind of the
    program, as a part that the engine does not run, as an `AssertionError`, or as a failure of the
    kind `internal`, which the handlers of the failures of a run take."""
    snippets = [
        "raise SimulationError(f'{origin}: {path} names nothing, and the check passed it', kind='outside_range')",
        "raise Outside(f'{origin}: a where over flows, which the check passed')",
        "raise AssertionError(f'{origin}: {path} names nothing, and the check passed it')",
        "raise SimulationError(f'{origin}: {path} names nothing, and the check passed it', kind='internal')",
        "raise InternalFault(f'{origin}: {path} names nothing, and the check passed it')",
        "raise SimulationError(f'{name}: a formula that reads itself', kind='reads_itself')",
    ]
    assert [_held(ast.parse(each)) for each in snippets] == [
        [(1, 'outside_range')],
        [(1, 'Outside')],
        [(1, 'AssertionError')],
        [(1, 'internal')],
        [(1, 'InternalFault')],
        [],
    ]


def _branch_walks(module):
    """Catch a read of either branch body, even if a walker omits the other kind entirely.
    A path's then(...) extends a path. A switch's case guards bind separately from its bodies."""
    for function in ast.walk(module):
        if not isinstance(function, ast.FunctionDef):
            continue
        called = {n.func for n in ast.walk(function) if isinstance(n, ast.Call)}
        attributes = [n for n in ast.walk(function) if isinstance(n, ast.Attribute)]
        forms = {n.attr for n in attributes} | {n.id for n in ast.walk(function) if isinstance(n, ast.Name)}
        cases = {
            loop.target.id
            for loop in ast.walk(function)
            if isinstance(loop, (ast.For, ast.comprehension))
            and isinstance(loop.target, ast.Name)
            and any(isinstance(n, ast.Attribute) and n.attr == 'cases' for n in ast.walk(loop.iter))
        }
        bodies = [n.value for n in attributes if n.attr == 'body']
        if (
            any(n.attr == 'then' and n not in called for n in attributes)
            or (forms & {'If', 'Switch'}
            and forms & {'orelse', 'body'})
            or any(isinstance(n, ast.Name) and n.id in cases for n in bodies)
            or any(
                isinstance(n, ast.Subscript)
                and isinstance(n.value, ast.Attribute)
                and n.value.attr == 'cases'
                for n in bodies
            )
        ):
            yield function.name


@pytest.mark.parametrize('module', (*READERS, READERS[0].with_name('checkpoints.py')), ids=lambda m: m.name)
def test_static_readers_share_the_checkers_statement_walk(module):
    assert not list(_branch_walks(tree(module)))


def test_the_scan_finds_an_independent_statement_walk_but_allows_switch_binding():
    source = """
def walk(s):
    if isinstance(s, p.If):
        yield from walk(s.then)
    elif isinstance(s, Switch):
        yield from walk(s.orelse)

def bind(s):
    if isinstance(s, p.Switch):
        bind_guards(s.cases)
"""
    assert list(_branch_walks(ast.parse(source))) == ['walk']


@pytest.mark.parametrize(
    'broken',
    [
        'if isinstance(s, p.If): yield from walk(s.then)',
        'if isinstance(s, p.Switch): yield from walk(s.orelse)',
        'for arm in s.cases: yield from walk(arm.body)',
        'yield from walk(s.cases[0].body)',
    ],
)
def test_a_walk_of_only_one_kind_of_branch_is_still_a_second_walk(broken):
    assert list(_branch_walks(ast.parse(f'def walk(s):\n    {broken}'))) == ['walk']
