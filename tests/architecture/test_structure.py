"""What is kept of the structure of a run is dropped by a complete signal of change.

A finding about the structure of a run is kept with the facts that it read (`kept.Kept`): the
dynamic collections whose members it consulted, the names that it asked the registry of the sets
for, and the occurrences that own a name that it is about. The answer is right for as long as each
change of these facts reaches the table that keeps it. Four rules make the signal complete.

- Each method of the plan (`Plan` and `RunPlan`) that can run once the plan is made, and that
  changes a table of it, names the change with a kind that names a change of that table
  (`RunPlan.structure`, `Plan._names_change`), or adds to the table under a name that is new, or
  changes a table of its own work, which no finding keeps.
- The members of a dynamic collection are read at doors that say which collection a finding
  consulted (`RunPlan.consulting`); no other code of the engine reads their tables, but the code
  listed with the reason why no finding passes there.
- The names that the sets hold change at two methods of the registry, and each says so
  (`Ways.registered`).
- One rule says what a change of the plan reaches (`kept.reached`), and only its home reads the
  changes to decide whether a finding holds: a kept prediction, a read of a round, a problem of a
  declared solver and a finding about the structure ask it (`kept.holds`, `kept.Since`,
  `kept.Kept.follow`).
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
    'invalidate_definitions',
    'pop',
    'popitem',
    'remove',
    'setdefault',
    'update',
}
# The methods of a container that give what it holds: a local bound to what one gives is bound to the
# table (`_aliases`).
GIVES = {'get', 'setdefault', 'items', 'values', 'pop'}

# ---- the changes of the tables of a plan once it is made ------------------------------------------

# The methods of the plan that run only while it is made: the constructors, and the methods that only
# they call (the guard checks this).
MAKING = {
    '__init__',
    '_assertion',
    '_classify_asserts',
    '_declare_ends',
    '_declare_solver',
    '_declare_status',
    '_refuse_parts',
    '_stock_targets',
    '_trigger',
}
# Each table of the plan whose change can make a kept finding wrong, with the kinds of the entries of
# `RunPlan.structure` that name a change of it (`kept.Kept.follow`). `DEFINED` names a restore too,
# which gives each table of `RunPlan.run_state` (`load_run_state`).
NAMED = {
    'occurrences': {'MEMBERS'},
    'end_flows': {'MEMBERS', 'DEFINED'},
    'end_history': {'MEMBERS', 'DEFINED'},
    'ends': {'MEMBERS', 'OPENED', 'LATE', 'DEFINED'},
    'flows': {'OPENED'},
    'connections': {'OPENED'},
    '_parts': {'OPENED'},
    '_set_ends': {'OPENED'},
    'rankings': {'RANKED', 'DEFINED'},
    'moving': {'MOVES', 'DEFINED'},
    'comparison_scales': {'SCALED'},
    'values': {'DEFINED'},
    'defined': {'DEFINED'},
    '_version': {'DEFINED'},
}
# The methods that add to a table under a name that is new, so that no finding read it before: a
# value (`_add` refuses a name that the plan holds), and the value that a maker gives a name that it
# added; a flow, a store, a connection, a frame and a stock of the occurrence that the run declares
# (`occurrence`), whose values are new; a collection, a draw, a distribution, a mean or a standard
# deviation, the time of the last change of a value (`elapsed`), a derived read and its key, and a
# creation number, each named where a read first names it.
ADDERS = {
    '_add': {'values'},
    '_declare': {'values'},
    '_settings': {'values'},
    '_declare_end': {'values', 'shared'},
    '_declare_flow': {'flows', '_parts', 'shared'},
    '_occurrence': {'_stores', 'connections', 'frames', 'stocks'},
    '_collect': {'collections'},
    '_copied': {'distributions'},
    '_declare_distribution': {'distributions'},
    '_described': {'described', 'described_of'},
    '_draw': {'draws'},
    '_changed': {'changed', 'changed_of'},
    '_dynamic': {'_derived'},
    '_keyed': {'_derived', '_shared'},
    '_reduction': {'_derived'},
    '_number_flow': {'_numbers'},
}
# The tables of the work of the plan, which no finding keeps: what its reads find once of the tables
# above and drop where these change (the expansions, the members of a keyed read, the points of a
# collection, the tests of a where, the literals of the comparisons, ...), the work of a method (the
# names in progress, the makers that wait, the sources that a finding consults, the occurrence that
# is declared now), the failures of the setup, and the list of the changes itself.
WORK = {
    '_busy',
    '_chosen_of',
    '_collection_points',
    '_consulted',
    '_copies',
    '_declared',
    '_declaring',
    '_end_points',
    '_expanded',
    '_expansions',
    '_fixed_filters',
    '_fixed_lookups',
    '_given',
    '_member_tests',
    '_members',
    '_places',
    '_read_once',
    '_settings_index',
    'failures',
    'structure',
    'units',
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


def _names(target):
    """The locals that a target binds."""
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, ast.Starred):
        return _names(target.value)
    if isinstance(target, (ast.Tuple, ast.List)):
        return [name for each in target.elts for name in _names(each)]
    return []


def _table(node, aliases):
    """The table that an expression is, or is inside of: `X` of `self.X` under any items and
    attributes, and of what a container method gives of one (`GIVES`), or the table of a local bound
    to one (`aliases`); else None."""
    while True:
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in GIVES:
            node = node.func.value
        elif isinstance(node, ast.Subscript) or (
            isinstance(node, ast.Attribute) and not isinstance(node.value, ast.Name)
        ):
            node = node.value
        else:
            break
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        return node.attr if node.value.id == 'self' else aliases.get(node.value.id)
    if isinstance(node, ast.Name):
        return aliases.get(node.id)
    return None


def _aliases(function):
    """The locals of a function bound to a table of `self` or to what it holds, by an assignment or
    the iteration of a loop or a comprehension: local -> table."""
    found = {}
    while True:
        size = len(found)
        for node in ast.walk(function):
            if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
                table = _table(node.value, found)
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for name in (name for target in targets for name in _names(target)) if table else ():
                    found[name] = table
            elif isinstance(node, (ast.For, ast.comprehension)):
                table = _table(node.iter, found)
                for name in _names(node.target) if table else ():
                    found[name] = table
        if len(found) == size:
            return found


def _changes(function):
    """The tables that a function changes: it assigns, deletes or augments one, an item or an
    attribute of one, or calls a method that changes a container (`CHANGES`) on one, directly or
    through a local bound to it (`_aliases`)."""
    aliases, found = _aliases(function), set()
    for node in ast.walk(function):
        targets = []
        if isinstance(node, (ast.Assign, ast.Delete)):
            targets = [each for target in node.targets for each in getattr(target, 'elts', [target])]
        elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
            targets = [node.target]
        elif (
            isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in CHANGES
        ):
            targets = [ast.Subscript(node.func.value, ast.Constant(0))]  # what it calls the method on
        for target in targets:
            if isinstance(target, (ast.Subscript, ast.Attribute)) or (
                isinstance(node, ast.AugAssign) and isinstance(target, ast.Name)
            ):
                table = _table(target, aliases)
                if table is not None:
                    found.add(table)
    return found


def _named_kinds(function):
    """The kinds of the entries of `RunPlan.structure` that a function names directly, through
    `self._names_change(KIND, ...)` or through the shared definition invalidation."""
    found = set()
    for node in ast.walk(function):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.args):
            continue
        receiver, first = node.func.value, node.args[0]
        of_self = isinstance(receiver, ast.Name) and receiver.id == 'self'
        if of_self and node.func.attr == '_definitions_changed':
            found.add('DEFINED')
            continue
        if of_self and node.func.attr == '_names_change':
            kind = first
        elif (
            node.func.attr == 'append'
            and _table(receiver, {}) == 'structure'
            and isinstance(first, ast.Tuple)
        ):
            kind = first.elts[0]
        else:
            continue
        # A bare DEFINED entry does not invalidate expansions or advance the version.
        if isinstance(kind, ast.Name) and (kind.id != 'DEFINED' or function.name == '_definitions_changed'):
            found.add(kind.id)
    return found


def _unnamed(function, name):
    """What a method that can run once the plan is made changes and does not name: each table that
    it changes (`_changes`) that is not work (`WORK`), that it does not add a new name to
    (`ADDERS`), and whose change it does not name with a kind of `NAMED`."""
    kinds = _named_kinds(function)
    return sorted(
        f'{name}: {table}'
        for table in _changes(function) - WORK - ADDERS.get(name, set())
        if not (NAMED.get(table, set()) & kinds)
    )


def _plan_methods():
    """The methods of `Plan` and of `RunPlan` that can run once a plan is made: those of `MAKING`
    excepted (`RunPlan.__init__` copies the tables of a plan that is made)."""
    found = {f'Plan.{name}': function for name, function in _methods(_class(PLAN, 'Plan')).items()}
    found.update(
        (f'RunPlan.{name}', function) for name, function in _methods(_class(PLAN, 'RunPlan')).items()
    )
    return {name: function for name, function in found.items() if name.split('.')[1] not in MAKING}


def _self_calls(function):
    return {
        node.func.attr
        for node in ast.walk(function)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == 'self'
    }


def test_the_methods_of_the_making_of_a_plan_run_only_while_it_is_made():
    """A method of `MAKING` is called by the methods of `MAKING` alone, and no other module names it."""
    methods = {**_methods(_class(PLAN, 'Plan')), **_methods(_class(PLAN, 'RunPlan'))}
    assert methods.keys() >= MAKING
    callers = {
        (name, called)
        for name, function in methods.items()
        for called in _self_calls(function) & MAKING
        if name not in MAKING
    }
    assert callers == set()
    named = {
        (str(path.relative_to(ROOT)), node.attr)
        for path in sorted(ENGINE.rglob('*.py'))
        if path != PLAN
        for node in ast.walk(ast.parse(path.read_text()))
        if isinstance(node, ast.Attribute) and node.attr in MAKING - {'__init__'}
    }
    assert named == set()


# Some methods that change a table that a change names, and what they change of it: the list of
# `_changes` is not empty by a mistake of the reader.
SEEN = {
    'RunPlan.allocate': {'rankings'},
    'RunPlan.present': {'end_flows', 'end_history', 'ends'},
    'RunPlan.define': {'values', 'defined'},
    'RunPlan._definitions_changed': {'_version', 'structure'},
    'RunPlan.take_back': {'values', 'defined'},
    'RunPlan.load_run_state': {'values', 'rankings', 'end_flows', 'end_history', 'ends', 'moving'},
    'RunPlan._occurrence': {'occurrences'},
    'Plan._open_capacity': {'flows', '_parts', 'connections'},
    'Plan._open_end_capacity': {'ends'},
    'Plan._mark_set': {'_set_ends'},
    'Plan._declare_end': {'ends'},
    'Plan._ranking': {'rankings'},
}


def test_each_change_of_a_table_of_a_plan_that_is_made_is_named():
    methods = _plan_methods()
    changing = {name: _changes(function) for name, function in methods.items()}
    for name, tables in SEEN.items():
        assert tables <= changing[name], name
    assert [
        each for name, function in sorted(methods.items()) for each in _unnamed(function, name.split('.')[1])
    ] == []
    # Each table that a method changes is in one of the lists above, and each name of a list is a
    # table that a method changes, or a method of the plan.
    known = WORK | NAMED.keys() | {table for tables in ADDERS.values() for table in tables}
    changed = {table for tables in changing.values() for table in tables}
    assert sorted(changed - known) == []
    assert sorted(known - changed) == []
    assert sorted(ADDERS.keys() - {name.split('.')[1] for name in methods}) == []


def test_the_plan_of_a_run_fills_the_hook_that_names_a_change():
    """`Plan._names_change` changes nothing; `RunPlan._names_change` adds to `structure`; each kind
    that a method names is a kind of `plan.py`."""
    plan, run = (_methods(_class(PLAN, name))['_names_change'] for name in ('Plan', 'RunPlan'))
    assert len(plan.body) == 1 and isinstance(plan.body[0].value, ast.Constant)  # its docstring
    assert _changes(run) == {'structure'}
    constants = {
        target.id
        for node in ast.parse(PLAN.read_text()).body
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    named = {
        kind
        for name, function in _plan_methods().items()
        if name != 'RunPlan._names_change'
        for kind in _named_kinds(function)
    }
    assert named == {kind for kinds in NAMED.values() for kind in kinds} | {'FINISHED'}
    assert named <= constants


def test_the_reader_of_changes_sees_a_change_that_is_not_named():
    """The guard fails for a method that changes a table and names nothing, or names a kind that does
    not name a change of that table, directly or through a local bound to the table."""

    def unnamed(text):
        function = ast.parse(text).body[0]
        return _unnamed(function, function.name)

    assert unnamed('def join(self, name):\n    self.values[name] = None\n') == ['join: values']
    assert unnamed(
        'def join(self, name):\n    self.flows[name] = 1\n    self._names_change(MEMBERS, name)\n'
    ) == ['join: flows']
    assert unnamed('def join(self, name):\n    found = self.defined.get(name)\n    del found[1:]\n') == [
        'join: defined'
    ]
    assert unnamed('def put(self):\n    self._version += 1\n') == ['put: _version']
    assert unnamed(
        'def put(self, name):\n    self.values[name] = x\n    self.structure.append((DEFINED, name))'
    ) == ['put: values']
    assert (
        unnamed('def put(self, name):\n    self.values[name] = x\n    self._definitions_changed(name)') == []
    )
    assert unnamed(
        'def put(self, name):\n    self.values[name] = x\n    other._definitions_changed(name)'
    ) == ['put: values']
    assert unnamed('def join(self, name):\n    for end in self.ends.values():\n        end.flows += 1\n') == [
        'join: ends'
    ]
    assert (
        unnamed('def join(self, name):\n    self.flows[name] = 1\n    self._names_change(OPENED, name)\n')
        == []
    )
    assert (
        unnamed(
            'def join(self, name):\n    self.moving.add(name)\n    self.structure.append((MOVES, name))\n'
        )
        == []
    )
    assert unnamed('def _add(self, value):\n    self.values[value.name] = value\n') == []
    assert unnamed('def state(self):\n    return tuple(self.rankings.items())\n') == []
    assert unnamed('def join(self, name):\n    self.tables[name] = 1\n') == ['join: tables']


# ---- the members of the dynamic collections ------------------------------------------------------------

# The tables of the members of the dynamic collections.
MEMBERS = {'end_flows', 'end_history', '_end_points', 'occurrences'}
# The doors: each gives a finding the source that it read.
DOORS = {'members', 'members_ever', 'incident'}
# What else reads the tables of the members, or the flows of an endpoint (`End.flows`, `_end_flows`),
# and why no finding about a condition passes there: the making of a plan (the first three), the
# methods that change the tables and name the change, the state that a checkpoint saves, the
# occurrence that a reference names as its own one starts, and the step to the flows of an endpoint
# where the flows of no endpoint change in a run (`dynamic_ends` false; else the step reads the
# members at a door).
OTHER_READERS = {
    '__init__',
    '_declare_ends',
    'priority',
    'present',
    'joined_ever',
    'load_run_state',
    '_occurrence',
    'run_state',
    '_referred',
    '_step',
}
# The functions of other modules that read the flows of an endpoint, and why no kept finding passes
# there: the priority classes and the ties of the sharing of an endpoint, which a moment reads at once.
OUTSIDE_READERS = {('timeline/run.py', 'classes_of'), ('timeline/moment.py', 'split_ties')}


def _innermost(functions, node):
    around = [f for f in functions if f.lineno <= node.lineno <= f.end_lineno]
    return max(around, key=lambda f: f.lineno) if around else None


def _end_flows(function):
    """The reads of the flows of an endpoint in a function: `.flows` of an item or a `get` of a table
    `ends` (`plan.ends[...]`, `self.ends.get(...)`), or of a local bound to one."""

    def an_end(node, bound):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'get':
            node = node.func.value
        elif isinstance(node, ast.Subscript):
            node = node.value
        elif isinstance(node, ast.Name):
            return node.id in bound
        else:
            return False
        return isinstance(node, ast.Attribute) and node.attr == 'ends'

    bound = set()
    for node in ast.walk(function):
        if isinstance(node, ast.Assign) and an_end(node.value, bound):
            bound.update(name for target in node.targets for name in _names(target))
        elif isinstance(node, (ast.For, ast.comprehension)):
            source = node.iter
            if (
                isinstance(source, ast.Call)
                and isinstance(source.func, ast.Attribute)
                and source.func.attr in ('items', 'values')
                and isinstance(source.func.value, ast.Attribute)
                and source.func.value.attr == 'ends'
            ):
                target = node.target
                if source.func.attr == 'items' and isinstance(target, ast.Tuple):
                    target = target.elts[-1]
                bound.update(_names(target))
    return [
        node
        for node in ast.walk(function)
        if isinstance(node, ast.Attribute) and node.attr == 'flows' and an_end(node.value, bound)
    ]


def _readers(path):
    """The functions of a module that read a table of the members, or the flows of an endpoint, by the
    innermost function."""
    found = set()
    tree = ast.parse(path.read_text())
    functions = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)]
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Attribute) and node.attr in MEMBERS):
            continue
        if node.attr == 'occurrences' and not _of_self(node):
            continue  # the occurrences of a run (`run.occurrences`) are no table of the plan
        around = _innermost(functions, node)
        found.add(around.name if around else '<module>')
    for function in functions:
        for node in _end_flows(function):
            if _innermost(functions, node) is function:
                found.add(function.name)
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
    # `_step` reads the flows of an endpoint only where no endpoint has flows that change in a run.
    step = _methods(_class(PLAN, 'Plan'))['_step']
    read = min(node.lineno for node in _end_flows(step))
    (test,) = [
        node
        for node in ast.walk(step)
        if isinstance(node, ast.If)
        and isinstance(node.test, ast.Attribute)
        and node.test.attr == 'dynamic_ends'
        and isinstance(node.body[-1], ast.Return)
    ]
    assert test.end_lineno < read
    others = {
        (str(path.relative_to(ENGINE)), name)
        for path in sorted(ENGINE.rglob('*.py'))
        if path != PLAN
        for name in _outside_readers(path)
    }
    assert others == OUTSIDE_READERS


def test_the_reader_of_members_sees_the_flows_of_an_endpoint():
    """The guard sees a read of the flows of an endpoint through an item of the table, a `get` of it,
    a local bound to one, or the iteration of the table."""
    for text in (
        'def f(plan):\n    return plan.ends[k].flows\n',
        'def f(self):\n    return self.ends.get(k).flows\n',
        'def f(plan):\n    end = plan.ends[k]\n    return end.flows\n',
        'def f(plan):\n    return [end.flows for (store, side), end in plan.ends.items()]\n',
        'def f(run):\n    return [end.flows for end in run.plan.ends.values()]\n',
    ):
        assert _end_flows(ast.parse(text).body[0]), text
    assert not _end_flows(ast.parse('def f(plan):\n    return plan.flows[k].flows\n').body[0])


def _outside_readers(path):
    """The functions of a module other than the plan that read `end_flows`, `end_history` or
    `_end_points`, the occurrences of a plan (`plan.occurrences`, `self.plan.occurrences`), or the
    flows of an endpoint."""
    tree = ast.parse(path.read_text())
    functions = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)]
    found = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute):
            continue
        owner = node.value
        if node.attr in MEMBERS - {'occurrences'} or (
            node.attr == 'occurrences'
            and (
                (isinstance(owner, ast.Name) and owner.id == 'plan')
                or (isinstance(owner, ast.Attribute) and owner.attr == 'plan')
            )
        ):
            around = _innermost(functions, node)
            found.add(around.name if around else '<module>')
    for function in functions:
        if any(_innermost(functions, node) is function for node in _end_flows(function)):
            found.add(function.name)
    return found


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
# The tables of the plan of a run that no finding about the structure reads (`kept.Kept`): a change of
# one reaches no such finding through the table (`kept.reached`, `kept.READ`). Whether a store moves
# is asked of the registry of the sets, by name, and the names whose scales a run evaluated are new.
UNREAD_TABLES = {'rankings', 'comparison_scales', 'moving'}
# The functions of the plan that read them: the makers of the tables, the methods that change them
# and name the change, the state that a checkpoint saves and the old ranking before a commit.
# No finding about the structure of a run passes there.
UNREAD_READERS = {
    '__init__',
    '_ranking',
    'allocate',
    'evaluated',
    'load_run_state',
    'moves',
    'run_state',
    'savepoint',
}
# The functions that find what a `Kept` keeps.
FINDERS = {
    'triggers.py': {'_moving_reads', '_lookups_of', '_affine', '_form', '_same_still'},
    'sparse.py': {'_structure'},
}
# The tables of a structure that the instances of a set share (`sparse._Structure`), by the
# attributes that lead to each from an instance: the structure itself, and its tables that the
# instance holds. The structure adds to its own caches (`_Structure.slope`).
SHARED = {
    ('reads',),
    ('jumps',),
    ('switch_layers',),
    ('sided',),
    ('lookup_flows',),
    ('parts',),
    ('structure',),
}
# The tables that an instance copies from its structure: it can write an item of its copy, but not
# inside an item, which the structure shares.
COPIED = {('deciding',), ('region', 'lookups')}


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


def _chain(node, aliases):
    """The steps from `self` to a target or a receiver: the names of its attributes, and `[]` for an
    item or for what a container method gives (`GIVES`), through a local bound to one (`aliases`); or
    None for one that is not of `self`."""
    steps = []
    while True:
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in GIVES:
            steps.append('[]')
            node = node.func.value
        elif isinstance(node, ast.Subscript):
            steps.append('[]')
            node = node.value
        elif isinstance(node, ast.Attribute):
            steps.append(node.attr)
            node = node.value
        elif isinstance(node, ast.Name):
            found = () if node.id == 'self' else aliases.get(node.id)
            return None if found is None else found + tuple(reversed(steps))
        else:
            return None


def _chains(function):
    """The locals of a function bound to what is under `self`, by an assignment or the iteration of a
    loop or a comprehension: local -> the steps to it (`_chain`)."""
    found = {}
    while True:
        size = len(found)
        for node in ast.walk(function):
            if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
                chain = _chain(node.value, found)
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for name in (name for target in targets for name in _names(target)) if chain else ():
                    found.setdefault(name, chain)
            elif isinstance(node, (ast.For, ast.comprehension)):
                chain = _chain(node.iter, found)
                for name in _names(node.target) if chain is not None else ():
                    found.setdefault(name, (*chain, '[]'))
        if len(found) == size:
            return found


def _shared_table(chain):
    """The table of a structure that a write at the steps `chain` is inside of: a write under one of
    `SHARED`, or under an item of one of `COPIED`; else None."""
    if chain is None:
        return None
    for path in SHARED:
        if chain[: len(path)] == path and len(chain) > len(path):
            return '.'.join(path)
    for path in COPIED:
        if chain[: len(path)] == path and len(chain) > len(path) + 1:
            return '.'.join(path)
    return None


def _shared_writes(function):
    """The tables of a structure that a function writes inside of: it assigns, deletes or augments
    under one, or calls a method that changes a container (`CHANGES`) on one, directly or through a
    local bound to it."""
    aliases, found = _chains(function), []
    for node in ast.walk(function):
        chains = []
        if isinstance(node, (ast.Assign, ast.Delete)):
            targets = [each for target in node.targets for each in getattr(target, 'elts', [target])]
            chains = [_chain(target, aliases) for target in targets if not isinstance(target, ast.Name)]
        elif isinstance(node, ast.AugAssign):  # in place, on a local bound to a list
            chain = _chain(node.target, aliases)
            chains = [(*chain, '[]') if chain and isinstance(node.target, ast.Name) else chain]
        elif isinstance(node, ast.AnnAssign) and not isinstance(node.target, ast.Name):
            chains = [_chain(node.target, aliases)]
        elif (
            isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in CHANGES
        ):
            chain = _chain(node.func.value, aliases)
            chains = [None if chain is None else (*chain, '[]')]
        found += [(node.lineno, table) for table in map(_shared_table, chains) if table]
    return found


def test_an_instance_changes_no_table_of_its_structure():
    """The instances of one structure share its tables (`sparse._Structure`): no method of Sparse or
    of Component writes under one, or under an item of the copies that an instance makes of two of
    them, or calls a method that changes one, directly or through a local bound to it. The flows of
    `deciding` and of `lookup_flows` are tuples, which no write changes."""
    found = [
        f'{name}:{line} {function.name}: self.{table}'
        for name in ('sparse.py', 'component.py')
        for function in _functions(TIMELINE / name)
        for line, table in _shared_writes(function)
    ]
    assert found == []


def test_the_reader_of_shared_tables_sees_a_change():
    """The guard fails for a write under a shared table, for a call that changes one, for a write under
    an item of a copy, and for each of these through a local."""

    def tables(text):
        return [table for _, table in _shared_writes(ast.parse(f'def f(self, pair):\n    {text}\n').body[0])]

    for text, table in (
        ('self.reads[0] = []', 'reads'),
        ('self.jumps.add(pair)', 'jumps'),
        ('self.structure.slopes = {}', 'structure'),
        ('del self.sided[0]', 'sided'),
        ('self.parts.nodes[pair] = None', 'parts'),
        ('self.deciding[pair].append(0)', 'deciding'),
        ('self.region.lookups[pair][0].append(0)', 'region.lookups'),
        ('self.lookup_flows[pair] += (0,)', 'lookup_flows'),
        ('kept = self.structure.slopes\n    kept[pair] = None', 'structure'),
        ('found = self.deciding.get(pair)\n    found.append(0)', 'deciding'),
        ('for flows in self.deciding.values():\n        flows += [0]', 'deciding'),
        ('reads = self.reads[0]\n    reads += [0]', 'reads'),
    ):
        assert tables(text) == [table], text
    for text in (
        'self.reads = found',
        'self.deciding[pair] = (0,)',
        'self.region.lookups[pair] = ((), ())',
        'self.slopes[pair] = None',
        'found = dict(self.deciding)\n    found[pair] = 0',
    ):
        assert tables(text) == [], text


# ---- the one rule of what a change of the plan reaches -------------------------------------------------

# The home of the one rule of what a change of the plan of a run can make different (`kept.reached`):
# the one module that reads the changes (`RunPlan.structure`) to decide whether a finding holds.
HOME = Path('timeline') / 'kept.py'
# The other functions that read the changes, with the reason why no finding is decided there. The
# plan names each change (`append`, in `plan.py`), and a position in the list (`len`) reads none.
STRUCTURE_READERS = {
    # A start of an occurrence gives the run the settings that it opened on what was there before
    # (`Run.opened`), which takes the value of each capacity that opened: it changes the run.
    (Path('timeline') / 'occurrences.py', 'register'),
}


def _of_plan(node, in_plan):
    """Whether `node` is the plan of a run: a name `plan`, an attribute `plan`, or `self` in the plan."""
    return (
        (isinstance(node, ast.Name) and node.id == 'plan')
        or (isinstance(node, ast.Attribute) and node.attr == 'plan')
        or (in_plan and isinstance(node, ast.Name) and node.id == 'self')
    )


def _structure_reads(tree, in_plan=False):
    """(the function, the line) of each read of the changes of the plan (`structure`) in `tree` that is
    no position (`len`) and, in the plan (`in_plan`), names no change (`append`) and makes no list."""
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    found = []
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Attribute) and node.attr == 'structure' and _of_plan(node.value, in_plan)
        ):
            continue
        parent = parents.get(node)
        if (
            isinstance(parent, ast.Call)
            and isinstance(parent.func, ast.Name)
            and parent.func.id == 'len'
            and parent.args == [node]
        ):
            continue
        if in_plan and (
            isinstance(node.ctx, ast.Store) or (isinstance(parent, ast.Attribute) and parent.attr == 'append')
        ):
            continue
        function = parent
        while function is not None and not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function = parents.get(function)
        found.append((None if function is None else function.name, node.lineno))
    return found


def test_only_the_home_of_the_rule_reads_the_changes_of_the_plan():
    """One rule says whether a change of the plan of a run since a position can make a finding
    different (`kept.reached`, `kept.holds`, `kept.Since`, `kept.Kept.follow`): no other module reads
    the changes (`RunPlan.structure`) but the functions of `STRUCTURE_READERS`, and no module has a
    second spelling of the rule (`changed_since`)."""
    found, readers = [], set()
    for path in sorted((ROOT / 'napkin').rglob('*.py')):
        tree = ast.parse(path.read_text())
        name = path.relative_to(ENGINE) if path.is_relative_to(ENGINE) else path.relative_to(ROOT)
        for node in ast.walk(tree):
            if (isinstance(node, ast.FunctionDef) and node.name == 'changed_since') or (
                isinstance(node, ast.Attribute) and node.attr == 'changed_since'
            ):
                found.append(f'{name}:{node.lineno} changed_since')
        if name == HOME:
            continue
        for function, line in _structure_reads(tree, in_plan=path == PLAN):
            if (name, function) in STRUCTURE_READERS:
                readers.add((name, function))
            else:
                found.append(f'{name}:{line} {function}: the changes of the plan')
    assert found == []
    assert readers == STRUCTURE_READERS  # each listed reader is there


def test_the_reader_of_the_changes_of_the_plan_sees_a_read():
    """The guard fails for a read of the changes of the plan that decides, directly or through a local,
    and for a list that a module other than the plan makes; a position and a named change are no read."""

    def reads(text, in_plan=False):
        return [function for function, _ in _structure_reads(ast.parse(text), in_plan)]

    assert reads('def f(self, at):\n    return any(w for w, _ in self.run.plan.structure[at:])\n') == ['f']
    assert reads('def f(plan, at):\n    changes = plan.structure\n    return changes[at:]\n') == ['f']
    assert reads('def f(self):\n    for change in self.plan.structure:\n        pass\n') == ['f']
    assert reads('def f(self):\n    self.plan.structure = []\n') == ['f']
    assert reads('def f(self):\n    return self.structure[-1]\n', in_plan=True) == ['f']
    assert reads('def f(self, at):\n    return at == len(self.run.plan.structure)\n') == []
    assert reads('def f(self):\n    self.structure.append((MOVES, 1))\n', in_plan=True) == []
    assert reads('def f(self):\n    self.structure = []\n', in_plan=True) == []
    assert reads('def f(self):\n    return self.structure[0]\n') == []  # not of a plan
