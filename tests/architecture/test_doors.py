"""What a run keeps of its trace and of the last problem of a solver stays right by its doors.

The recorder keeps, of its trace, the total of the amounts of the moves of each stock, the
occurrences that started and the branch inputs of the last answer of each solver (`Recorder.moved`,
`Recorder.started`, `Recorder.answered`). They are right for as long as each change of the trace
passes a method of the recorder that keeps them. A former keeps the last problem that it formed with
each value that it read of the run (`Former.same`). The problem is right for as long as the former
reads the state of the run at one method, which keeps each read.

- The trace of a recorder changes in the methods of the recorder that keep its totals, and nowhere
  else in the engine.
- The books, the index of the histories and the ways of the declared solvers read the totals, not
  the trace.
- A former names its run in the method that reads it (`Former._of_run`), in its constructor, and in
  the method that gives a result its reference, whose read of the reference passes `_of_run`.
- Outside its module, the attributes of a former that the engine assigns are those that `Former.same`
  compares or gives again.
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENGINE = ROOT / 'napkin' / 'engine'
TIMELINE = ENGINE / 'timeline'
RECORD = TIMELINE / 'record.py'
FORMER = TIMELINE / 'former.py'

# The methods of a list that change it.
CHANGES = {'append', 'clear', 'extend', 'insert', 'pop', 'remove', 'reverse', 'sort'}
# The methods of the recorder at which its trace changes: it starts empty, an entry joins it, a
# failed commit takes its last entries back, a checkpoint gives its own, and a projection copies it.
TRACE_DOORS = {'__init__', 'entry', 'take_back', 'load_trace', 'projection'}
# The methods of a former that name its run: the constructor, the door of its reads, and the method
# that gives a result its reference (it writes the reference and asks for the exact value of a literal
# bound, which reads no state of a run; it reads the reference at the door).
RUN_READERS = {'__init__', '_of_run', '_result'}
# What `_result` may ask of the run.
RESULT_ASKS = {'range_endpoint', 'ways'}
# The attributes of a former that its way assigns: `Former.same` compares the first two with those
# of the last problem, and gives the other three again.
GIVEN = {'accepted', 'region', 'below', 'requests', 't'}


def _tree(path):
    return ast.parse(path.read_text(encoding='utf-8'))


def _functions(tree):
    """(the name of each function of a module, the function), a method by its own name."""
    return [
        (node.name, node)
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
    ]


def _is_trace(node):
    return isinstance(node, ast.Attribute) and node.attr == 'trace'


def _changes_trace(node):
    """Whether a statement or a call changes the list that an attribute `trace` holds, or gives the
    attribute another list."""
    if isinstance(node, ast.Assign | ast.AugAssign | ast.AnnAssign):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        for target in targets:
            for part in ast.walk(target):
                if _is_trace(part) and isinstance(part.ctx, ast.Store):
                    return True
                if isinstance(part, ast.Subscript) and _is_trace(part.value):
                    return True
    if isinstance(node, ast.Delete):
        return any(_is_trace(part) for target in node.targets for part in ast.walk(target))
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in CHANGES
        and _is_trace(node.func.value)
    )


def _trace_changers(tree):
    """The names of the functions of a module that change a trace, innermost function first."""
    found = set()
    for name, function in _functions(tree):
        inner = {
            id(node)
            for child in ast.walk(function)
            if child is not function and isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef)
            for node in ast.walk(child)
        }
        if any(_changes_trace(node) for node in ast.walk(function) if id(node) not in inner):
            found.add(name)
    return found


def test_the_trace_of_a_recorder_changes_at_the_methods_that_keep_its_totals():
    assert _trace_changers(_tree(RECORD)) == TRACE_DOORS
    others = {
        str(path.relative_to(ROOT)): changers
        for path in sorted((ROOT / 'napkin').rglob('*.py'))
        if path != RECORD and (changers := _trace_changers(_tree(path)))
    }
    assert others == {}


def test_each_door_of_the_trace_keeps_the_totals():
    """`entry` counts the entry, `take_back` takes each entry back, and the other three make or copy
    the four tables (the sides of each rate too, `Recorder.note_sides`)."""
    recorder = next(
        node for node in ast.walk(_tree(RECORD)) if isinstance(node, ast.ClassDef) and node.name == 'Recorder'
    )
    methods = {node.name: node for node in recorder.body if isinstance(node, ast.FunctionDef)}

    def names(method):
        return {node.attr for node in ast.walk(methods[method]) if isinstance(node, ast.Attribute)}

    assert '_count' in names('entry')
    assert '_discount' in names('take_back')
    for method in ('__init__', 'load_trace', 'projection'):
        assert {'_moved', '_started', '_answers', '_sides'} <= names(method), method


def test_the_books_and_the_index_of_the_histories_read_no_trace():
    for module in ('books.py', 'declared.py'):
        assert not [node for node in ast.walk(_tree(TIMELINE / module)) if _is_trace(node)], module
    prepare = next(function for name, function in _functions(_tree(RECORD)) if name == '_prepare_histories')
    assert not [node for node in ast.walk(prepare) if _is_trace(node)]


def _run_uses(tree):
    """{a function of the module: the attributes that it asks of `self.run`, None for a use of the run
    itself}, with a local name that a function binds to `self.run` followed."""
    found = {}
    for name, function in _functions(tree):
        bound = {'run'} if name == '__init__' else set()
        for node in ast.walk(function):
            if isinstance(node, ast.Assign):
                targets = node.targets[0].elts if isinstance(node.targets[0], ast.Tuple) else node.targets
                values = node.value.elts if isinstance(node.value, ast.Tuple) else [node.value]
                for target, value in zip(targets, values):
                    if isinstance(target, ast.Name) and _is_self_run(value):
                        bound.add(target.id)
        uses = set()
        parents = {id(child): node for node in ast.walk(function) for child in ast.iter_child_nodes(node)}
        for node in ast.walk(function):
            if _is_self_run(node) or (isinstance(node, ast.Name) and node.id in bound and name != '__init__'):
                parent = parents.get(id(node))
                if isinstance(parent, ast.Attribute) and parent.value is node:
                    uses.add(parent.attr)
                elif not isinstance(parent, ast.Assign | ast.Tuple):
                    uses.add(None)
            elif isinstance(node, ast.Name) and node.id in bound and name == '__init__':
                uses.add(None)
        if uses:
            found[name] = uses
    return found


def _is_self_run(node):
    return (
        isinstance(node, ast.Attribute)
        and node.attr == 'run'
        and isinstance(node.value, ast.Name)
        and node.value.id == 'self'
    )


def test_a_former_reads_the_state_of_its_run_at_one_method():
    uses = _run_uses(_tree(FORMER))
    assert set(uses) == RUN_READERS
    assert uses['_result'] == RESULT_ASKS
    # The vector reader of the settings holds the run too: only the door asks it.
    columns = {
        name
        for name, function in _functions(_tree(FORMER))
        for node in ast.walk(function)
        if isinstance(node, ast.Attribute) and node.attr == 'columns'
    }
    assert columns == {'__init__', '_of_run'}


def test_the_reader_of_the_uses_of_a_run_sees_each_form():
    tree = ast.parse(
        'class A:\n'
        '    def direct(self):\n'
        '        return self.run.value(1)\n'
        '    def bound(self):\n'
        '        run, plan = self.run, self.plan\n'
        '        return run.level(2)\n'
        '    def passed(self):\n'
        '        return present(self.run)\n'
        '    def none(self):\n'
        '        return self.plan\n'
    )
    assert _run_uses(tree) == {'direct': {'value'}, 'bound': {'level'}, 'passed': {None}}


def _former_assignments(tree):
    """Include the request flags written through the shared moving-step driver."""

    def request_state(expr):
        return (
            isinstance(expr, ast.Call)
            and isinstance(expr.func, ast.Attribute)
            and expr.func.attr == '_request_state'
        )

    aliases = {
        target.id
        for statement in ast.walk(tree)
        if isinstance(statement, ast.Assign) and request_state(statement.value)
        for target in statement.targets
        if isinstance(target, ast.Name)
    }
    found = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute) or not isinstance(node.ctx, ast.Store):
            continue
        owner = node.value
        if (
            (isinstance(owner, ast.Name) and (owner.id == 'former' or owner.id in aliases))
            or (isinstance(owner, ast.Attribute) and owner.attr == 'former')
            or request_state(owner)
        ):
            found.add(node.attr)
    return found


def test_a_way_assigns_of_its_former_what_the_kept_problem_compares_or_gives_again():
    assigned = set()
    for path in sorted(ENGINE.rglob('*.py')):
        if path != FORMER:
            assigned |= _former_assignments(_tree(path))
    assert assigned == GIVEN
    tree = ast.parse('a.former.x = 1\nformer.y, b = 2, 3\nc.former.z += 1\nd = e.former.w\n')
    assert _former_assignments(tree) == {'x', 'y', 'z'}
    tree = ast.parse('self._request_state().x = 1\nflags = obj._request_state()\nflags.y = 2')
    assert _former_assignments(tree) == {'x', 'y'}


def test_the_reader_of_the_changes_of_a_trace_sees_each_form():
    tree = ast.parse(
        'def assigned(r):\n    r.trace = []\n'
        'def appended(r):\n    r.trace.append(1)\n'
        'def cut(r):\n    del r.trace[2:]\n'
        'def item(r):\n    r.trace[0] = 1\n'
        'def read(r):\n    return len(r.trace), list(r.trace), r.trace[-1]\n'
        'def outer(r):\n    def inner():\n        r.trace.clear()\n    return inner\n'
    )
    assert _trace_changers(tree) == {'assigned', 'appended', 'cut', 'item', 'inner'}
