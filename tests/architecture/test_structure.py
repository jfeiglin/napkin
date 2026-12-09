"""What is kept of the structure of a run is dropped by a complete signal of change.

A finding about the structure of a run is kept with the facts that it read (`kept.Kept`): the
dynamic collections whose members it consulted, and the names that it asked the registry of the sets
for. The answer is right for as long as each change of these facts
reaches the table that keeps it. Three rules make the signal complete.

- Each method of the plan of a run that changes a table names the change (`RunPlan.structure`).
- The members of a dynamic collection are read at doors that say which collection a finding
  consulted (`RunPlan.consulting`); no other code of the engine reads their tables.
- The names that the sets hold change at two methods of the registry, and each says so
  (`Ways.registered`).
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENGINE = ROOT / 'napkin' / 'engine'
PLAN = ENGINE / 'timeline' / 'plan.py'
WAYS = ENGINE / 'timeline' / 'ways.py'

# The methods of a container that change it.
CHANGES = {
    'add',
    'append',
    'clear',
    'discard',
    'extend',
    'insert',
    'pop',
    'popitem',
    'remove',
    'setdefault',
    'update',
}
# The methods of `RunPlan` that change no table of the plan: the first makes the tables, and the
# second says where the sources that a finding consults go.
MAKERS = {'__init__', 'consulting'}
# The tables of the members of the dynamic collections.
MEMBERS = {'end_flows', 'end_history', '_end_points', 'occurrences'}
# The doors: each gives a finding the source that it read.
DOORS = {'members', 'members_ever', 'incident'}
# What else reads the tables of the members, and why no finding about a condition passes there: the
# making of a plan (the first three), the methods that change the tables and name the change, the
# state that a checkpoint saves, and the occurrence that a reference names as its own one starts.
OTHER_READERS = {
    '__init__',
    '_declare_ends',
    'priority',
    'present',
    'joined_ever',
    'load_run_state',
    'occurrence',
    'run_state',
    '_referred',
}


def _class(path, name):
    return next(
        node
        for node in ast.walk(ast.parse(path.read_text()))
        if isinstance(node, ast.ClassDef) and node.name == name
    )


def _methods(found):
    return {node.name: node for node in found.body if isinstance(node, ast.FunctionDef)}


def _of_self(node):
    """Whether a target or a receiver is an attribute of `self`, or an item of one."""
    while isinstance(node, ast.Subscript):
        node = node.value
    return isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == 'self'


def _changes(function):
    """Whether a method assigns or deletes an attribute of `self` or an item of one, or calls a method
    that changes a container on one."""
    for node in ast.walk(function):
        if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign, ast.Delete)):
            targets = node.targets if isinstance(node, (ast.Assign, ast.Delete)) else [node.target]
            flat = [
                each
                for target in targets
                for each in (target.elts if isinstance(target, ast.Tuple) else [target])
            ]
            if any(_of_self(target) for target in flat):
                return True
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in CHANGES
            and _of_self(node.func.value)
        ):
            return True
    return False


def _names_the_change(function):
    """Whether a method appends to `self.structure`."""
    return any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == 'append'
        and isinstance(node.func.value, ast.Attribute)
        and node.func.value.attr == 'structure'
        and _of_self(node.func.value)
        for node in ast.walk(function)
    )


def test_each_method_of_the_plan_of_a_run_that_changes_a_table_names_the_change():
    methods = _methods(_class(PLAN, 'RunPlan'))
    changing = {name for name, function in methods.items() if name not in MAKERS and _changes(function)}
    # The guard reads the methods that a run calls: the list is not empty by a mistake of the reader.
    assert {
        'allocate',
        'present',
        'joined_ever',
        'moves',
        'evaluated',
        'define',
        'take_back',
        'load_run_state',
        'occurrence',
    } <= changing
    assert sorted(name for name in changing if not _names_the_change(methods[name])) == []


def test_the_reader_of_changes_sees_a_change_that_is_not_named():
    """The guard fails for a method that changes a table and names nothing."""
    method = ast.parse('def join(self, name):\n    self.values[name] = None\n').body[0]
    assert _changes(method) and not _names_the_change(method)
    method = ast.parse(
        'def join(self, name):\n    self.moving.add(name)\n    self.structure.append((1, name))\n'
    ).body[0]
    assert _changes(method) and _names_the_change(method)
    assert not _changes(ast.parse('def state(self):\n    return tuple(self.rankings.items())\n').body[0])


def _readers(path):
    """The functions of a module that read a table of the members, by the innermost function."""
    found = set()
    tree = ast.parse(path.read_text())
    functions = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)]
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Attribute) and node.attr in MEMBERS):
            continue
        if node.attr == 'occurrences' and not _of_self(node):
            continue  # the occurrences of a run (`run.occurrences`) are no table of the plan
        around = [f for f in functions if f.lineno <= node.lineno <= f.end_lineno]
        found.add(max(around, key=lambda f: f.lineno).name if around else '<module>')
    return found


def test_the_members_of_a_dynamic_collection_are_read_at_the_doors():
    assert _readers(PLAN) == DOORS | OTHER_READERS
    plan = _methods(_class(PLAN, 'Plan'))
    for name in DOORS:
        told = [
            node
            for node in ast.walk(plan[name])
            if isinstance(node, ast.Attribute) and node.attr == '_consulted' and _of_self(node)
        ]
        calls_a_door = any(
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in DOORS
            and _of_self(node.func)
            for node in ast.walk(plan[name])
        )
        assert told or calls_a_door, name
    others = {
        str(path.relative_to(ROOT))
        for path in sorted(ENGINE.rglob('*.py'))
        if path != PLAN and _readers(path) - {'<module>'} and _plan_tables(path)
    }
    assert others == set()


def _plan_tables(path):
    """Whether a module other than the plan reads `end_flows`, `end_history` or `_end_points`, or the
    occurrences of a plan (`plan.occurrences`, `self.plan.occurrences`)."""
    for node in ast.walk(ast.parse(path.read_text())):
        if not isinstance(node, ast.Attribute):
            continue
        if node.attr in MEMBERS - {'occurrences'}:
            return True
        owner = node.value
        if node.attr == 'occurrences' and (
            (isinstance(owner, ast.Name) and owner.id == 'plan')
            or (isinstance(owner, ast.Attribute) and owner.attr == 'plan')
        ):
            return True
    return False


def test_the_names_of_the_sets_change_at_two_methods_that_say_so():
    """`set_of` and `result_of` get and lose their names in `Ways._register` and `Ways.retire` only,
    and each marks the names as changed (`_stale`), so that `Ways.registered` finds them again."""
    writers = set()
    for path in sorted(ENGINE.rglob('*.py')):
        tree = ast.parse(path.read_text())
        functions = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)]
        for node in ast.walk(tree):
            targets = []
            if isinstance(node, (ast.Assign, ast.Delete)):
                targets = node.targets
            elif isinstance(node, ast.AugAssign):
                targets = [node.target]
            elif (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in CHANGES
            ):
                targets = [node.func.value]
            for target in targets:
                table = target
                while isinstance(table, ast.Subscript):
                    table = table.value
                if not (isinstance(table, ast.Attribute) and table.attr in ('set_of', 'result_of')):
                    continue
                around = [f for f in functions if f.lineno <= node.lineno <= f.end_lineno]
                name = max(around, key=lambda f: f.lineno).name if around else '<module>'
                if name != '__init__' or table is not target:  # a new registry makes its empty tables
                    writers.add((str(path.relative_to(ENGINE)), name))
    assert writers == {('timeline/ways.py', '_register'), ('timeline/ways.py', 'retire')}
    methods = _methods(_class(WAYS, 'Ways'))
    for name in ('_register', 'retire'):
        assert any(
            isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Attribute) and target.attr == '_stale' for target in node.targets)
            and isinstance(node.value, ast.Constant)
            and node.value.value is True
            for node in ast.walk(methods[name])
        ), name


# ---- what a kept finding must not read, and what an instance must not change -------------------------

TIMELINE = ENGINE / 'timeline'
# The tables of the plan of a run whose changes drop no kept finding (`kept.UNREAD`).
UNREAD_TABLES = {'rankings', 'comparison_scales', 'moving'}
# The functions of the plan that read them: the makers of the tables, the methods that change them
# and name the change, the state that a checkpoint saves, and the ranking of an allocation that a
# commit gives. No finding about the structure of a run passes there.
UNREAD_READERS = {'__init__', '_ranking', 'allocate', 'evaluated', 'load_run_state', 'moves', 'run_state'}
# The functions that find what a `Kept` keeps.
FINDERS = {
    'triggers.py': {'_moving_reads', '_lookups_of', '_affine', '_form', '_same_still'},
    'sparse.py': {'_structure'},
}
# The tables of a structure that the instances of a set share (`sparse._Structure`).
SHARED = {'reads', 'jumps', 'switch_layers', 'sided', 'lookup_flows', 'structure'}


def _functions(path):
    return [node for node in ast.walk(ast.parse(path.read_text())) if isinstance(node, ast.FunctionDef)]


def _reads_of_self(function, names):
    return {
        node.attr
        for node in ast.walk(function)
        if isinstance(node, ast.Attribute)
        and node.attr in names
        and isinstance(node.value, ast.Name)
        and node.value.id == 'self'
    }


def test_no_kept_finding_reads_a_table_whose_change_drops_nothing():
    for name in ('plan.py', 'collections.py'):
        functions = _functions(TIMELINE / name)
        readers = set()
        for function in functions:
            inner = [
                f
                for f in functions
                if f is not function and function.lineno <= f.lineno <= function.end_lineno
            ]
            if _reads_of_self(function, UNREAD_TABLES) and not any(
                _reads_of_self(each, UNREAD_TABLES) for each in inner
            ):
                readers.add(function.name)
        assert readers <= UNREAD_READERS, name
    for name, finders in FINDERS.items():
        functions = {function.name: function for function in _functions(TIMELINE / name)}
        assert finders <= functions.keys(), name
        for finder in sorted(finders):
            named = {
                node.attr
                for node in ast.walk(functions[finder])
                if isinstance(node, ast.Attribute) and node.attr in UNREAD_TABLES
            }
            assert named == set(), (name, finder)


def _shared_table(node):
    """The table of a structure that a target or a receiver is, or is inside of: `self.<table>` under
    at least one item or attribute, or None."""
    inside = False
    while isinstance(node, (ast.Subscript, ast.Attribute)) and not (
        isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
    ):
        node, inside = node.value, True
    if inside and isinstance(node, ast.Attribute) and node.attr in SHARED and node.value.id == 'self':
        return node.attr
    return None


def test_an_instance_changes_no_table_of_its_structure():
    """The instances of one structure share its tables (`sparse._Structure`): no method of Sparse or
    of Component writes an item of one, calls a method that changes one, or writes a field of the
    structure."""
    found = []
    for name in ('sparse.py', 'component.py'):
        for function in _functions(TIMELINE / name):
            for node in ast.walk(function):
                tables = []
                if isinstance(node, (ast.Assign, ast.Delete)):
                    targets = [t for target in node.targets for t in getattr(target, 'elts', [target])]
                    tables = [_shared_table(target) for target in targets]
                elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
                    tables = [_shared_table(node.target)]
                elif (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr in CHANGES
                ):
                    receiver = node.func.value
                    direct = (
                        isinstance(receiver, ast.Attribute)
                        and isinstance(receiver.value, ast.Name)
                        and receiver.value.id == 'self'
                        and receiver.attr in SHARED
                    )
                    tables = [receiver.attr if direct else _shared_table(receiver)]
                found += [f'{name}:{node.lineno} {function.name}: self.{table}' for table in tables if table]
    assert found == []


def test_the_reader_of_shared_tables_sees_a_change():
    """The guard fails for a write of an item of a shared table and for a call that changes one."""
    for text in (
        'self.reads[0] = []',
        'self.jumps.add(pair)',
        'self.structure.slopes = {}',
        'del self.sided[0]',
    ):
        node = ast.parse(text).body[0]
        target = node.targets[0] if isinstance(node, (ast.Assign, ast.Delete)) else node.value.func.value
        direct = isinstance(target, ast.Attribute) and target.attr in SHARED
        assert direct or _shared_table(target), text
    assert _shared_table(ast.parse('self.reads = found').body[0].targets[0]) is None
    assert _shared_table(ast.parse('self.deciding[pair] = flows').body[0].targets[0]) is None
