"""A run resumes from its saved state only (docs/design/decisions.md, change 39), and the state of a run
is the run's (docs/audit/README.md, merge 8).

A `Plan` is what its constructor makes of the program and the configuration, and it changes nothing
after: from the end of its constructor each of its tables is immutable (`plan._frozen`). A run changes
a plan of its own (`RunPlan`), which copies each table that a run changes, in its order: what its
occurrences add, the definitions of its commits, the allocations and the connections of its endpoints,
the stores that move; a checkpoint saves them as data and a restore loads them (`RunPlan.run_state`,
`timeline/saved.py`). After construction the only attribute a plan reassigns is the definition
version of a run. No module but plan.py changes what a plan holds. Only `timeline/run.py` moves the time of a run
(`run.now`): a trial of a way reads at its own time inside `Run.trial`, which gives the run its time
back after it. The tables of the values of a run are its own (`_env`, `_frozen`, `_changes`, `_written`,
`_published`): no module but the methods of `Run` names them, and they change at the doors of `Run`
only (`VALUE_DOORS`), which stamp the name that takes a value (`Run.stamps`), or grow the version of
the ways where the published answers change: what was found from a value is found again after a stamp
of its name. A reader gets a view of each table (`run.env`, ...), which no write passes
(`tests/engine/test_run_doors.py`). What the ways give a read changes
where `Ways.version` grows: each method of `Ways` that changes it grows the version, or is called only by
methods that do or that restore a checkpoint. And nothing replays a run: no module of napkin names a
replay. The tests here fail when a module breaks one of these rules.
"""

import ast
import re
from pathlib import Path
from types import MappingProxyType

import pytest

from napkin.core.comparisons import Comparisons
from napkin.core.units import UnitRegistry
from napkin.engine.timeline import Plan, Run, dumps, loads, read
from napkin.engine.timeline.collections import OccurrenceHistory
from napkin.engine.timeline.floors import Floors
from napkin.engine.timeline.plan import RunPlan
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint, Checkpoint
from tests.engine.resume_parity import first_difference

ROOT = Path(__file__).resolve().parents[2]
NAPKIN = ROOT / 'napkin'
PLAN = NAPKIN / 'engine' / 'timeline' / 'plan.py'
RUN = NAPKIN / 'engine' / 'timeline' / 'run.py'

# The methods that change the container that they are called on, and the functions that change the
# container that they are given first.
CHANGES = frozenset(
    {
        'add',
        'append',
        'appendleft',
        'clear',
        'difference_update',
        'discard',
        'extend',
        'extendleft',
        'insert',
        'intersection_update',
        'pop',
        'popitem',
        'popleft',
        'remove',
        'reverse',
        'rotate',
        'setdefault',
        'sort',
        'symmetric_difference_update',
        'update',
    }
)
CHANGING = frozenset(
    {'heapify', 'heappop', 'heappush', 'heappushpop', 'heapreplace', 'insort', 'insort_left', 'insort_right'}
)
# The methods that give an entry of a container, and those whose iteration gives its entries or keys,
# and the functions whose iteration gives the entries of what they are given.
ENTRY = frozenset({'get', 'setdefault'})
ENTRIES = frozenset({'items', 'keys', 'values'})
ITERATING = frozenset({'enumerate', 'iter', 'list', 'reversed', 'sorted', 'tuple', 'zip'})


def _modules():
    for path in sorted(NAPKIN.rglob('*.py')):
        yield path, ast.parse(path.read_text(), str(path))


def _targets(node):
    """What a statement writes: the targets of an assignment or a deletion, item by item."""
    if isinstance(node, ast.Assign):
        found = list(node.targets)
    elif isinstance(node, (ast.AugAssign, ast.AnnAssign, ast.For, ast.AsyncFor, ast.comprehension)):
        found = [node.target]
    elif isinstance(node, ast.withitem):
        found = [node.optional_vars] if node.optional_vars is not None else []
    elif isinstance(node, ast.Delete):
        found = list(node.targets)
    else:
        found = []
    while found:
        target = found.pop()
        if isinstance(target, (ast.Tuple, ast.List)):
            found.extend(target.elts)
        elif isinstance(target, ast.Starred):
            found.append(target.value)
        else:
            yield target


def _named(node, name):
    """Whether `node` is the name `name` or an attribute `name` of something (`plan`, `self.plan`)."""
    return (isinstance(node, ast.Name) and node.id == name) or (
        isinstance(node, ast.Attribute) and node.attr == name
    )


def _writes(tree):
    """(the qualified name of the function, the attribute target) of each write of an attribute."""
    stack = [(tree, '')]
    while stack:
        node, where = stack.pop()
        for child in ast.iter_child_nodes(node):
            inner = where
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                inner = f'{where}.{child.name}' if where else child.name
            for target in _targets(child):
                if isinstance(target, ast.Attribute):
                    yield where, target
            if (
                isinstance(child, ast.Call)
                and isinstance(child.func, ast.Name)
                and child.func.id in ('setattr', 'delattr')
                and child.args
            ):
                yield where, ast.Attribute(child.args[0], '?', ast.Store(), lineno=child.lineno)
            stack.append((child, inner))


def _functions(tree):
    """(qualified name, node) of each function of a module, and of each method of its classes: a
    function that one of them defines is part of it."""
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node.name, node
        elif isinstance(node, ast.ClassDef):
            for child in node.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    yield f'{node.name}.{child.name}', child


def _plan(node, plans):
    """Whether `node` is a plan: the name `plan` or a local bound to a plan (`plans`), an attribute `plan`
    of anything (`self.plan`, `run.plan`), a plan made there (`Plan(...)`, `Plan.of(...)`,
    `RunPlan(...)`) or a copy of one."""
    if isinstance(node, ast.Name):
        return node.id == 'plan' or node.id in plans
    if isinstance(node, ast.Attribute):
        return node.attr == 'plan'
    if isinstance(node, ast.Call):
        made = node.func
        if isinstance(made, ast.Attribute) and made.attr == 'of':
            made = made.value
        if isinstance(made, ast.Name) and made.id in ('Plan', 'RunPlan'):
            return True
        return (
            isinstance(made, ast.Name)
            and made.id == 'copy'
            and bool(node.args)
            and _plan(node.args[0], plans)
        )
    return False


def _held(node, plans, held):
    """Whether `node` is held by a plan: an attribute of a plan, an item or an attribute of what a plan
    holds, an entry of it that `.get` or `.setdefault` gives, or a local bound to one of these (`held`)."""
    if isinstance(node, ast.Name):
        return node.id in held
    if isinstance(node, ast.Attribute):
        return _plan(node.value, plans) or _held(node.value, plans, held)
    if isinstance(node, (ast.Subscript, ast.NamedExpr)):
        return _held(node.value, plans, held)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ENTRY:
        return _held(node.func.value, plans, held)
    return False


def _entries_held(node, plans, held):
    """Whether iterating `node` gives what a plan holds: what a plan holds, its `.items()`, `.keys()` or
    `.values()`, or one of these through `sorted`, `enumerate`, `zip` and the like."""
    if _held(node, plans, held):
        return True
    if not isinstance(node, ast.Call):
        return False
    if isinstance(node.func, ast.Attribute) and node.func.attr in ENTRIES:
        return _held(node.func.value, plans, held)
    return (
        isinstance(node.func, ast.Name)
        and node.func.id in ITERATING
        and any(_entries_held(arg, plans, held) for arg in node.args)
    )


def _names(target):
    """The locals that a target binds: a name, or each name of a tuple or a list of targets."""
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, ast.Starred):
        return _names(target.value)
    if isinstance(target, (ast.Tuple, ast.List)):
        return [name for each in target.elts for name in _names(each)]
    return []


def _bound(function):
    """The locals of a function bound to a plan (`plans`) and those bound to what a plan holds (`held`):
    by an assignment, an assignment expression or the iteration of a loop or a comprehension."""
    plans, held = set(), set()
    while True:
        size = len(plans), len(held)
        for node in ast.walk(function):
            if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
                for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    names = _names(target)
                    if isinstance(target, ast.Name) and _plan(node.value, plans):
                        plans.add(target.id)
                    elif _held(node.value, plans, held):
                        held.update(names)
            elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)) and _entries_held(
                node.iter, plans, held
            ):
                held.update(_names(node.target))
        if (len(plans), len(held)) == size:
            return plans, held


def _changes(function):
    """(line, what changes), in the order of the code, of each change in a function of what a plan
    holds: an item or an attribute of it that is assigned or deleted, a method that changes it
    (`CHANGES`), a function that changes it (`CHANGING`), an augmented assignment of a local bound to
    it; and of each attribute of a plan that it assigns or deletes."""
    plans, held = _bound(function)
    found = []
    for node in ast.walk(function):
        for target in _targets(node):
            if isinstance(target, (ast.Subscript, ast.Attribute)) and (
                _held(target.value, plans, held) or _plan(target.value, plans)
            ):
                found.append((target, ast.unparse(target)))
            elif isinstance(node, ast.AugAssign) and isinstance(target, ast.Name) and target.id in held:
                found.append((target, target.id))
        if isinstance(node, ast.Call):
            called = node.func
            if (
                isinstance(called, ast.Attribute)
                and called.attr in CHANGES
                and _held(called.value, plans, held)
            ):
                found.append((node, ast.unparse(called)))
            name = called.attr if isinstance(called, ast.Attribute) else getattr(called, 'id', None)
            if node.args and (
                (name in CHANGING and _held(node.args[0], plans, held))
                or (name in ('setattr', 'delattr') and _plan(node.args[0], plans))
            ):
                found.append((node, f'{name}({ast.unparse(node.args[0])}, ...)'))
    found.sort(key=lambda each: (each[0].lineno, each[0].col_offset))
    return [(node.lineno, text) for node, text in found]


def test_only_definition_invalidation_reassigns_an_attribute_of_a_constructed_plan():
    """The base plan stays immutable. Only the version of the run's own plan advances."""
    found = []
    for path, tree in _modules():
        where = path.relative_to(ROOT)
        for function, target in _writes(tree):
            owner = function.split('.', 1)[0]
            if path == PLAN and owner in ('Plan', 'RunPlan') and _named(target.value, 'self'):
                if function != f'{owner}.__init__':
                    found.append((where, function, ast.unparse(target)))
            elif _named(target.value, 'plan'):
                found.append((where, function, ast.unparse(target)))
    assert found == [(PLAN.relative_to(ROOT), 'RunPlan._definitions_changed', 'self._version')]


def test_no_module_but_the_plan_changes_what_a_plan_holds():
    """Outside plan.py nothing changes a table of a plan, or what a table holds, or an object that a plan
    holds (its units, its floors): directly (`plan.ends[k] = ...`, `run.plan.moving.add(...)`,
    `del plan.rankings[k]`) or through a local bound to it (`found = plan.end_flows.get(k)`,
    `for found in plan.defined.values()`); and nothing writes an attribute of a plan. A run changes its
    own plan through the methods of `RunPlan` (`allocate`, `present`, `moves`, `define` ...)."""
    found = []
    for path, tree in _modules():
        if path == PLAN:
            continue
        for function, node in _functions(tree):
            for line, change in _changes(node):
                found.append(f'{path.relative_to(ROOT)}:{line} {function}: {change}')
    assert found == []


def test_the_scan_of_changes_finds_each_kind_of_change():
    """The scan of `test_no_module_but_the_plan_changes_what_a_plan_holds` finds each change of what a
    plan holds that the rule names, and no read."""
    source = """
def changes(run, plan, made):
    run.plan.ends[k] = v
    del plan.rankings[k]
    plan.moving.add(store)
    plan.end_flows.setdefault(k, []).append(name)
    found = run.plan.end_flows.get(k)
    found.remove(name)
    for entries in plan.defined.values():
        entries.append(entry)
    for _, entries in sorted(plan.defined.items()):
        entries.clear()
    copied = copy(run.plan)
    copied.values[name] = value
    own = Plan.of(program, configuration)
    own.flows.pop(name)
    plan.units.comparisons = comparisons
    plan.units.comparisons.literals.clear()
    taken = plan.defined[name]
    taken += [name]
    heappush(plan.queue, item)
    plan.horizon = 3
    setattr(plan, 'horizon', 3)
    (kept := plan.occurrences[k]).append(owner, t)


def reads(run, plan):
    found = run.plan.end_flows.get(k)
    total = list(plan.values)
    total.append(1)
    for name in sorted(plan.values):
        names.append(name)
    plan.allocate(store, side, ranking)
    plan.present(flow, joins)
    return found[0], plan.ends.get(k), dict(plan.rankings)
"""
    functions = dict(_functions(ast.parse(source)))
    changed = [change for _, change in _changes(functions['changes'])]
    assert changed == [
        'run.plan.ends[k]',
        'plan.rankings[k]',
        'plan.moving.add',
        'plan.end_flows.setdefault(k, []).append',
        'plan.end_flows.setdefault',
        'found.remove',
        'entries.append',
        'entries.clear',
        'copied.values[name]',
        'own.flows.pop',
        'plan.units.comparisons',
        'plan.units.comparisons.literals.clear',
        'taken',
        'heappush(plan.queue, ...)',
        'plan.horizon',
        'setattr(plan, ...)',
        '(kept := plan.occurrences[k]).append',
    ]
    assert list(_changes(functions['reads'])) == []


def test_only_run_moves_the_time_of_a_run():
    """`run.now` (of `run`, `self.run`, `<x>.run`) is assigned in run.py only. A way that tries a step
    ahead of the run reads at the time of its trial in `Run.trial`, and a module that puts the run at
    a time that it accepted calls `Run.stand_at`."""
    found = []
    for path, tree in _modules():
        if path == RUN:
            continue
        for function, target in _writes(tree):
            if target.attr == 'now' and _named(target.value, 'run'):
                found.append((str(path.relative_to(ROOT)), function, target.lineno))
    assert found == []


# The tables of the values of a run (`timeline/run.py`): the names by which a reader gets a view of
# each, which no write passes, and the names of the tables themselves, which are the run's own.
VALUE_TABLES = frozenset({'env', 'frozen', 'changes', 'written', 'published'})
OWN_TABLES = frozenset(f'_{name}' for name in VALUE_TABLES)
# The methods of `Run` that change its own tables: each stamps the names that take a value
# (`Run._stamp`), or grows the version of the ways where it changes the published answers
# (`Ways.changed`), or makes the tables whole (`Run._tables`).
VALUE_DOORS = frozenset(
    {
        'Run._tables',
        'Run.put',
        'Run.freeze',
        'Run._changed_now',
        'Run.write',
        'Run.settled',
        'Run.share',
        'Run.take_back',
    }
)
# What changes the table or the entry that it is given first (`dict.update(table, ...)`,
# `operator.setitem(table, ...)`), or the one that it is called on (`table.__setitem__`).
CHANGED_BY = CHANGES | CHANGING | {'setitem', 'delitem', '__setitem__', '__delitem__', '__ior__', '__iadd__'}
# The functions that read what they are given, and keep nothing of it that can change it.
READERS = frozenset(
    {'len', 'dict', 'list', 'tuple', 'set', 'frozenset', 'sorted', 'isinstance', 'iter', 'float'}
)


def _called(node):
    """The name of the function or the method that a call calls."""
    found = node.func
    return found.attr if isinstance(found, ast.Attribute) else getattr(found, 'id', None)


def _string(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _table_of_a_run(node, inside_run):
    """Whether an expression is a table of the values of a run: an attribute `env`, `frozen`,
    `changes`, `written` or `published`, or one of these names after a `_`, of anything but a plan and
    the instance of another class (`self` outside `Run`); or such a table that `getattr`, `vars` or
    `__dict__` gives by its name."""
    names = VALUE_TABLES | OWN_TABLES
    if isinstance(node, ast.Attribute) and node.attr in names:
        owner = node.value
    elif isinstance(node, ast.Call) and _called(node) == 'getattr' and len(node.args) > 1:
        if _string(node.args[1]) not in names:
            return False
        owner = node.args[0]
    elif isinstance(node, ast.Subscript) and _string(node.slice) in names:
        found = node.value
        if isinstance(found, ast.Call) and _called(found) == 'vars' and found.args:
            owner = found.args[0]
        elif isinstance(found, ast.Attribute) and found.attr == '__dict__':
            owner = found.value
        else:
            return False
    else:
        return False
    if isinstance(owner, ast.Name) and owner.id == 'self':
        return inside_run
    return not _plan(owner, set())


def _own(node):
    """Whether a table of a run (`_table_of_a_run`) is one of the run's own (`OWN_TABLES`)."""
    if isinstance(node, ast.Attribute):
        return node.attr in OWN_TABLES
    return _string(node.args[1] if isinstance(node, ast.Call) else node.slice) in OWN_TABLES


def _bound_to(target, value, held):
    """The locals that an assignment of `value` to `target` binds to what `held` says is a table or
    an entry of one: each name of a tuple that takes such an item of a tuple, and a name that takes
    such a value, or a tuple or a list with such an item."""
    if (
        isinstance(target, (ast.Tuple, ast.List))
        and isinstance(value, (ast.Tuple, ast.List))
        and len(target.elts) == len(value.elts)
        and not any(isinstance(each, ast.Starred) for each in (*target.elts, *value.elts))
    ):
        return [name for each, item in zip(target.elts, value.elts) for name in _bound_to(each, item, held)]
    if held(value) or (isinstance(value, (ast.Tuple, ast.List)) and any(held(each) for each in value.elts)):
        return _names(target)
    return []


def _value_changes(function, inside_run):
    """(line, what changes) of each change in a function of a table of the values of a run, or of an
    entry of one: an item of it that is assigned or deleted, the table itself replaced (also by
    `setattr` or `delattr`), a method that changes it (`CHANGES`, `__setitem__`), a function that
    changes what it is given first (`dict.update`, `operator.setitem`, `heapq.heappush`); each of these
    through a local name bound to a table or to an entry (by an assignment, an assignment expression, a
    tuple, a loop or a comprehension); and a table of the run's own, or an entry of one, given to a
    call that does not only read it (`READERS`). A view of a table (`run.env`) that a call is given
    raises where the call writes it."""
    held, own = set(), set()

    def base(node):
        """The table or the local below the items and the entries that an expression names, or None."""
        while True:
            if _table_of_a_run(node, inside_run) or (isinstance(node, ast.Name) and node.id in held):
                return node
            if isinstance(node, (ast.Subscript, ast.NamedExpr)):
                node = node.value
            elif (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in ENTRY
            ):
                node = node.func.value
            else:
                return None

    def within(node):
        """Whether an expression is a table, an item of one, or an entry that a method of one gives."""
        return base(node) is not None

    def owned(node):
        """Whether an expression is a table of the run's own, an item or an entry of one."""
        found = base(node)
        return found is not None and (found.id in own if isinstance(found, ast.Name) else _own(found))

    def entries(node, test):
        """Whether iterating `node` gives tables or entries of one (`test`): a table, its `.items()`,
        `.keys()` or `.values()`, a tuple of tables, or one of these through `sorted` and the like."""
        if test(node):
            return True
        if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
            return any(test(each) for each in node.elts)
        if not isinstance(node, ast.Call):
            return False
        if isinstance(node.func, ast.Attribute) and node.func.attr in ENTRIES:
            return test(node.func.value)
        return _called(node) in ITERATING and any(entries(arg, test) for arg in node.args)

    while True:
        size = len(held), len(own)
        for node in ast.walk(function):
            for names, test in ((held, within), (own, owned)):
                if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
                    for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                        names.update(_bound_to(target, node.value, test))
                elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)) and entries(
                    node.iter, test
                ):
                    names.update(_names(node.target))
                elif (
                    isinstance(node, ast.withitem)
                    and node.optional_vars is not None
                    and test(node.context_expr)
                ):
                    names.update(_names(node.optional_vars))
        if (len(held), len(own)) == size:
            break

    # The names that the function binds: a method of one of them changes what it is called on, and a
    # function of a module or of a type (`dict.update`, `operator.setitem`) what it is given first.
    local = {
        node.id
        for node in ast.walk(function)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)
    }
    local.update(argument.arg for argument in ast.walk(function.args) if isinstance(argument, ast.arg))
    found = []
    for node in ast.walk(function):
        for target in _targets(node):
            if isinstance(node, (ast.Assign, ast.AnnAssign, ast.For, ast.comprehension)) and isinstance(
                target, ast.Name
            ):
                continue  # a local name bound to a table: `held`
            if (isinstance(target, ast.Subscript) and within(target.value)) or _table_of_a_run(
                target, inside_run
            ):
                found.append((target, ast.unparse(target)))
            elif isinstance(node, ast.AugAssign) and isinstance(target, ast.Name) and target.id in held:
                found.append((target, target.id))
        if not isinstance(node, ast.Call):
            continue
        called = _called(node)
        function_of = isinstance(node.func, ast.Name) or (
            isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id not in local
        )
        if isinstance(node.func, ast.Attribute) and called in CHANGED_BY and within(node.func.value):
            found.append((node, ast.unparse(node.func)))
        elif (
            (function_of and node.args and called in CHANGED_BY and within(node.args[0]))
            or (
                called in ('setattr', 'delattr')
                and len(node.args) > 1
                and _string(node.args[1]) is not None
                and _table_of_a_run(
                    ast.Attribute(node.args[0], _string(node.args[1]), ast.Load()), inside_run
                )
            )
            or (
                called not in READERS
                and any(owned(each) for each in (*node.args, *(keyword.value for keyword in node.keywords)))
            )
        ):
            found.append((node, ast.unparse(node)))
    found.sort(key=lambda each: (each[0].lineno, each[0].col_offset, each[0].end_col_offset))
    return list(dict.fromkeys((node.lineno, text) for node, text in found))


def _own_tables(tree, path):
    """(line, what) of each place of a module that names a table of a run's own (`OWN_TABLES`): as an
    attribute of anything but the instance of a class (`self` in a class), or as a string
    (`getattr(run, '_env')`, `vars(run)['_env']`) but a slot of a class (`__slots__`, an attribute of
    its instances); but in the methods of `Run` in run.py."""
    found = []

    def walk(node, owner):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                if not (path == RUN and child.name == 'Run'):  # the methods of `Run`
                    walk(child, child.name)
                continue
            if owner is not None and isinstance(child, ast.Assign) and _named(child.targets[0], '__slots__'):
                continue
            if (
                isinstance(child, ast.Attribute)
                and child.attr in OWN_TABLES
                and not (owner is not None and isinstance(child.value, ast.Name) and child.value.id == 'self')
            ) or _string(child) in OWN_TABLES:
                found.append((child, ast.unparse(child)))
            walk(child, owner)

    walk(tree, None)
    found.sort(key=lambda each: (each[0].lineno, each[0].col_offset))
    return [(node.lineno, text) for node, text in found]


def test_only_the_run_names_the_tables_of_its_values():
    """No module of napkin but the methods of `Run` names a table of a run's own (`_env`, `_frozen`,
    `_changes`, `_written`, `_published`): a reader gets a view of each (`run.env`, ...), which no
    write passes."""
    found = {}
    for path, tree in _modules():
        names = _own_tables(tree, path)
        if names:
            found[str(path.relative_to(ROOT))] = names
    assert found == {}


def test_the_values_of_a_run_change_at_its_doors_only():
    """The tables of the values of a run change in the methods `VALUE_DOORS` of `Run`, and in no other
    function of napkin. Outside them a write through a view (`run.env`, ...) raises where it runs, and
    this rule finds it where it is written."""
    found = {}
    for path, tree in _modules():
        for name, function in _functions(tree):
            inside_run = path == RUN and name.startswith('Run.')
            if inside_run and name in VALUE_DOORS:
                continue
            changes = _value_changes(function, inside_run)
            if changes:
                found[f'{path.relative_to(ROOT)}::{name}'] = changes
    assert found == {}


def test_each_door_of_the_values_of_a_run_stamps_or_grows_the_version_of_the_ways():
    """A door that gives a name a value stamps the name (`Run._stamp`); the door that changes the
    published answers grows the version of the ways (`Ways.changed`), which a kept read of a round
    compares; the door that makes the tables whole (`Run._tables`) is called where the run is made,
    restored or projected, and each of these starts the stamps again or copies them. A door that did
    none of these would change a value unseen."""
    functions = dict(_functions(ast.parse(RUN.read_text(), str(RUN))))
    assert functions.keys() >= VALUE_DOORS
    published = set()
    for door in sorted(VALUE_DOORS - {'Run._tables'}):
        called = {_called(node) for node in ast.walk(functions[door]) if isinstance(node, ast.Call)}
        if any('_published' in what for _, what in _value_changes(functions[door], True)):
            published.add(door)
            assert 'changed' in called, door
        else:
            assert '_stamp' in called, door
    assert published == {'Run.share'}
    makers = {
        name
        for name, function in functions.items()
        if any(isinstance(node, ast.Call) and _called(node) == '_tables' for node in ast.walk(function))
    }
    assert makers == {'Run.__init__', 'Run.load_values', 'Run.projected'}
    for maker in sorted(makers):
        written = {
            target.attr
            for node in ast.walk(functions[maker])
            for target in _targets(node)
            if isinstance(target, ast.Attribute)
        }
        assert {'stamps', 'stamped'} & written, maker


def test_the_scan_of_the_values_of_a_run_finds_each_kind_of_change():
    source = """
def changes(run, self, name, value):
    run.env[name] = value
    self.run.frozen[name] = value
    run.changes.setdefault(name, []).append(run.now)
    del run.env[name]
    run.env.update({name: value})
    run.frozen = {}
    env = run.env
    env[name] = value
    env.pop(name)
    held = self.run.changes
    held[name] += [value]
    run.written[name] = value
    run.published.clear()


def names(self, made, name, value):
    projected = copy(made)
    projected.env[name] = value
    owner = self.run
    owner.frozen[name] = value
    env, frozen = owner.env, owner.frozen
    env[name] = value
    frozen.pop(name)
    (found := made.published)[name] = value
    for times in made.changes.values():
        times.append(value)
    for _, times in sorted(made.changes.items()):
        times.clear()
    for table in (made.env, made.written):
        table.pop(name, None)
    pair = (made.env, made.frozen)
    pair[1][name] = value


def forms(run, name, value):
    dict.update(run.env, {name: value})
    operator.setitem(run.frozen, name, value)
    run.env.__setitem__(name, value)
    setattr(run, 'env', {})
    vars(run)['frozen'][name] = value
    getattr(run, 'changes')[name] = [0.0]
    delattr(run, 'published')
    run.__dict__['written'][name] = value
    run._env[name] = value
    run._changes[name].append(value)
    getattr(run, '_frozen')[name] = value


def reads(run, self, name, plan):
    found = run.env[name], run.frozen.get(name), list(run.changes)
    env = run.env
    other = {}
    other[name] = env[name]
    self.env[name] = found
    plan.changes[name] = found
    clock_legs(names, places, plan, run.env)
    for each, times in run.changes.items():
        other[each] = list(times)
    return env.get(name), name in env, len(run.frozen)


def owned(self, name, value):
    found = self._changes.get(name)
    when = found[-1], self._env[name], name in self._frozen, len(self._written), dict(self._published)
    taken = self._written
    taken[name] = value
    found.append(value)
    self._published.clear()
    keep(self._env)
    keep(table=self._frozen)
    return when
"""
    functions = dict(_functions(ast.parse(source)))
    assert [what for _, what in _value_changes(functions['changes'], False)] == [
        'run.env[name]',
        'self.run.frozen[name]',
        'run.changes.setdefault',
        'run.changes.setdefault(name, []).append',
        'run.env[name]',
        'run.env.update',
        'run.frozen',
        'env[name]',
        'env.pop',
        'held[name]',
        'run.written[name]',
        'run.published.clear',
    ]
    assert [what for _, what in _value_changes(functions['names'], False)] == [
        'projected.env[name]',
        'owner.frozen[name]',
        'env[name]',
        'frozen.pop',
        '(found := made.published)[name]',
        'times.append',
        'times.clear',
        'table.pop',
        'pair[1][name]',
    ]
    assert [what for _, what in _value_changes(functions['forms'], False)] == [
        'dict.update(run.env, {name: value})',
        'operator.setitem(run.frozen, name, value)',
        'run.env.__setitem__',
        "setattr(run, 'env', {})",
        "vars(run)['frozen'][name]",
        "getattr(run, 'changes')[name]",
        "delattr(run, 'published')",
        "run.__dict__['written'][name]",
        'run._env[name]',
        'run._changes[name].append',
        "getattr(run, '_frozen')[name]",
    ]
    assert _value_changes(functions['reads'], False) == []
    assert [what for _, what in _value_changes(functions['reads'], True)] == ['self.env[name]']
    assert _value_changes(functions['owned'], False) == []
    assert [what for _, what in _value_changes(functions['owned'], True)] == [
        'taken[name]',
        'found.append',
        'self._published.clear',
        'keep(self._env)',
        'keep(table=self._frozen)',
    ]
    assert [what for _, what in _own_tables(ast.parse(source), RUN)] == [
        'run._env',
        'run._changes',
        "'_frozen'",
        'self._changes',
        'self._env',
        'self._frozen',
        'self._written',
        'self._published',
        'self._written',
        'self._published',
        'self._env',
        'self._frozen',
    ]
    assert _own_tables(ast.parse(source.replace('def owned', 'class Way:\n  def owned')), RUN)[3:] == []


# The functions that make the next step of a way (`Way.make_next`): the one place of the run, between
# two moments (`Run.ahead`, through `Ways.make_next`); a way that follows others, which asks them
# first (`MovingTransfers._followed_until`); and a look ahead, which makes trial
# steps and restores the way after them (`Sparse.lookahead`).
MAKERS = frozenset({'Ways.make_next', 'MovingTransfers._followed_until', 'Sparse.lookahead'})
# The functions that publish the answers of a way (`Ways.publish`): where it starts, where the run
# arrives at a moment, and where an event of a way whose values hold settles in its instance.
PUBLISHERS = frozenset({'Ways._hold', 'Ways.opening', 'Ways.sample', 'Run._settle_event'})
# The reads of the next event of a way and of a published answer, and the windows of a prediction: up
# to the next moment that the run knows, and the window of a prediction that the run keeps.
READS = frozenset({'peek', 'shared_value', '_window', '_kept_window'})
# What a read may not call: a maker of a step, a publisher, the pruning of a queue.
WRITERS = frozenset(
    {
        'make_next',
        '_followed_until',
        '_advance_step',
        '_integrator',
        '_prepare_step',
        '_next',
        'publish',
        'prune',
        'sample',
        'opening',
    }
)


def _callers(attribute, module=None):
    """The qualified names of the functions of napkin (of the module `module` only, a path) that call a
    method `attribute`."""
    found = set()
    for path, tree in _modules():
        if module is not None and path != module:
            continue
        for name, function in _functions(tree):
            if any(
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == attribute
                for node in ast.walk(function)
            ):
                found.add(name)
    return found


def _read_writes(function):
    """(line, what) of each write in a function: an attribute or an item assigned or deleted, a
    method that changes its container (`CHANGES`), a function that changes what it is given
    (`CHANGING`), and a call of a writer of the ways (`WRITERS`)."""
    found = []
    for node in ast.walk(function):
        for target in _targets(node):
            if isinstance(target, (ast.Attribute, ast.Subscript)):
                found.append((node.lineno, ast.unparse(target)))
        if isinstance(node, ast.Call):
            called = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, 'id', '')
            if called in CHANGES | CHANGING | WRITERS:
                found.append((node.lineno, ast.unparse(node.func)))
    return found


def test_only_the_run_between_two_moments_makes_the_next_step_of_a_way():
    """`make_next` is called in `MAKERS` only: no read of the next event of a way, no prediction and
    no read of a rate makes a step."""
    assert _callers('make_next') == MAKERS | {'Run.ahead'}


def test_a_way_publishes_its_answers_at_the_places_of_a_moment_only():
    """`Ways.publish` is called in `PUBLISHERS` only: no read of a rate publishes."""
    assert _callers('publish') == PUBLISHERS


def test_the_next_event_of_a_way_a_published_answer_and_the_window_of_a_prediction_only_read():
    """Each `peek` of the engine, `Ways.shared_value`, `Triggers._window` and `Triggers._kept_window`
    writes nothing and calls no writer of the ways."""
    found, reads = {}, 0
    for path, tree in _modules():
        for name, function in _functions(tree):
            if name.rpartition('.')[2] in READS:
                reads += 1
                writes = _read_writes(function)
                if writes:
                    found[f'{path.relative_to(ROOT)}::{name}'] = writes
    assert reads >= 8 and found == {}


def test_the_scan_of_reads_finds_each_kind_of_write():
    source = """
def peek(self):
    self.due = []
    self.pending[1] = 0
    del self.held[0]
    self.due.pop()
    heapq.heappop(self.due)
    self.make_next()
    self.ways.publish(self, 0)
    return self.pending[1]
"""
    (function,) = ast.parse(source).body
    assert [what for _, what in _read_writes(function)] == [
        'self.due',
        'self.pending[1]',
        'self.held[0]',
        'self.due.pop',
        'heapq.heappop',
        'self.make_next',
        'self.ways.publish',
    ]


# A way that moves and has no step decides the start of its next segment at one door (`Sparse.decide`),
# which calls `Sparse._start`, which calls `Sparse._decide`. The door is open where a way starts
# (`Sparse.begin`), where it makes its next step (`Sparse._prepare_step`), where it stands at the horizon
# (`Sparse.finish`), where a way that follows others asks them to decide first (`Sparse.decide`), and
# for each way that stays in a settling or that a checkpoint makes again (`Ways.decide`, from
# `Moment.settle` and `saved.restore`).
DOORS = frozenset({'Sparse.begin', 'Sparse._prepare_step', 'Sparse.finish', 'Sparse.decide', 'Ways.decide'})
DECIDING = frozenset({'Moment.settle', 'restore'})
# The reads of a way: a rate, a level, the drift of its stores, its answers, and what the network of a
# sparse set gives (`Sparse.values`). A read can keep what it found (`Sparse.drift`), but it decides no
# way, makes no step and publishes nothing.
WAY_READS = frozenset({'rate_at', 'level_at', 'drift', 'answers_at', 'allocation', 'values'})
# What a read of a way may not call: the door and what it calls, the start and the end of a way, which
# open it, and the writers of the ways (`WRITERS`).
DECIDERS = frozenset({'decide', '_start', '_decide', 'begin', 'finish'})
TIMELINE = NAPKIN / 'engine' / 'timeline'


def _decides(function):
    """(line, what) of each call in a function of a decider or of a writer of the ways."""
    found = []
    for node in ast.walk(function):
        if isinstance(node, ast.Call):
            called = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, 'id', '')
            if called in DECIDERS | WRITERS:
                found.append((node.lineno, ast.unparse(node.func)))
    return found


def test_a_way_that_has_no_step_decides_at_one_door():
    """Only the door calls `Sparse._start`, only `Sparse._start` calls `Sparse._decide`, and the door
    is called at its places only. A method `_start` of another module is no decision (`Family._start`
    starts a row of the family)."""
    assert _callers('decide') == DOORS | DECIDING
    assert _callers('_decide') == {'Sparse._start'}
    assert _callers('_start', TIMELINE / 'sparse.py') == {'Sparse.decide'}


def test_a_read_of_a_way_decides_nothing():
    """Each read of a way of the timeline (`WAY_READS`) calls no decider and no writer of the ways."""
    found, reads = {}, 0
    for path in sorted(TIMELINE.glob('*.py')):
        for name, function in _functions(ast.parse(path.read_text(), str(path))):
            if name.rpartition('.')[2] in WAY_READS:
                reads += 1
                calls = _decides(function)
                if calls:
                    found[f'{path.relative_to(ROOT)}::{name}'] = calls
    assert reads >= 15 and found == {}


def test_the_scan_of_the_reads_of_a_way_finds_each_call_of_a_decider():
    source = """
def rate_at(self, name, t):
    self._drift = None
    self._start()
    self.decide()
    way._decide()
    self.begin()
    self.make_next()
    run.ways.publish(self, t)
    finish(t)
    return self.values(t, self.y)[0]
"""
    (function,) = ast.parse(source).body
    assert [what for _, what in _decides(function)] == [
        'self._start',
        'self.decide',
        'way._decide',
        'self.begin',
        'self.make_next',
        'run.ways.publish',
        'finish',
    ]


# What a read of a round gets of the ways changes where an instance publishes, is cut or observed, or
# decides (`Ways.decide`), or where a set joins or leaves the registries that a read consults. Each
# method of `Ways` that does one of these grows `Ways.version`, which a kept read of a round compares
# (`Triggers._read_once`), or is called only by methods that grow it or that restore a checkpoint: a
# moment begins after a restore, and its rounds keep nothing of before (`Triggers.begin`).
WAY_CHANGES = frozenset({'share', 'publish', 'cut', 'observe', 'arrive', 'retire', 'decide'})
CONSULTED = frozenset({'sets', 'instances', 'set_of', 'result_of'})
RESTORES = frozenset({'restore_sets', 'restore_instance', 'restore_solvers'})


def _ways_methods():
    tree = ast.parse((NAPKIN / 'engine' / 'timeline' / 'ways.py').read_text())
    (ways,) = [node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == 'Ways']
    # The constructor makes the empty registries, before any read.
    return {
        node.name: node for node in ways.body if isinstance(node, ast.FunctionDef) and node.name != '__init__'
    }


def _on_self(node):
    """The attribute of `self` that an expression names, below any index, or None."""
    while isinstance(node, ast.Subscript):
        node = node.value
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == 'self':
        return node.attr
    return None


def _changes_what_a_read_gets(method):
    """Whether a method of `Ways` calls a change of an object that is not the ways (`WAY_CHANGES`), or
    writes a registry that a read consults (`CONSULTED`)."""
    for node in ast.walk(method):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            called = node.func
            if called.attr in WAY_CHANGES and not (
                isinstance(called.value, ast.Name) and called.value.id == 'self'
            ):
                return True
            if called.attr in CHANGES and _on_self(called.value) in CONSULTED:
                return True
        for target in _targets(node):
            for each in target.elts if isinstance(target, ast.Tuple | ast.List) else (target,):
                if _on_self(each) in CONSULTED:
                    return True
    return False


def _grows_the_version(method):
    return any(
        isinstance(node, ast.AugAssign) and ast.unparse(node.target) == 'self.version'
        for node in ast.walk(method)
    )


def _unsignalled(methods, outside):
    """The methods that change what a read gets with no growth of the version: neither they nor each of
    their callers (in `Ways`, transitively) grows it or restores a checkpoint. `outside` gives, for a
    method, whether a function outside `Ways` calls it: such a call has no growth of its own."""
    callers = {name: set() for name in methods}
    for name, method in methods.items():
        for node in ast.walk(method):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == 'self'
                and node.func.attr in callers
            ):
                callers[node.func.attr].add(name)

    def signalled(name, seen):
        if _grows_the_version(methods[name]) or name in RESTORES:
            return True
        if name in seen or outside(name) or not callers[name]:
            return False
        return all(signalled(caller, seen | {name}) for caller in callers[name])

    return sorted(
        name
        for name, method in methods.items()
        if _changes_what_a_read_gets(method) and not signalled(name, set())
    )


def test_each_change_of_what_the_ways_give_a_read_grows_their_version():
    methods = _ways_methods()
    changing = {name for name, method in methods.items() if _changes_what_a_read_gets(method)}
    assert {'publish', 'cut', 'observe', 'retire', 'decide', 'replace', '_register', '_enrol'} <= changing
    assert (
        _unsignalled(methods, lambda name: any(not caller.startswith('Ways.') for caller in _callers(name)))
        == []
    )


def test_the_scan_of_the_version_of_the_ways_finds_a_change_with_no_growth():
    source = """
class Ways:
    def __init__(self):
        self.version = 0
    def publish(self, instance):
        self.version += 1
        self.run.share(instance.answers_at(0, False))
    def held(self, instance):
        self._join(instance)
    def _join(self, instance):
        self.instances.append(instance)
    def build(self, instance):
        self.version += 1
        self._make(instance)
    def _make(self, instance):
        self.sets[0] = instance
    def drop(self, key):
        del self.set_of[key]
    def cut(self, t):
        for each in self.instances:
            each.cut(t)
    def restore_sets(self, sets):
        self.sets = dict(sets)
"""
    (ways,) = ast.parse(source).body
    methods = {node.name: node for node in ways.body if isinstance(node, ast.FunctionDef)}
    assert _unsignalled(methods, lambda name: name == 'held') == ['_join', 'cut', 'drop']
    assert _unsignalled(methods, lambda name: False) == ['_join', 'cut', 'drop']
    grows = ast.parse('def held(self, instance):\n    self.version += 1\n    self._join(instance)').body[0]
    assert _unsignalled({**methods, 'held': grows}, lambda name: False) == ['cut', 'drop']


def test_a_trial_reads_at_its_time_and_gives_the_run_its_time_back():
    """What a trial of a way reads reads at the time of the trial (`Run.trial`), and after the trial the
    run stands where it stood, whether the trial ended or raised."""
    model = compile_text(SOURCE, UNITS)
    run = Run(Plan.of(model.program, model.configuration), (Breakpoint('yard.change.step[1]'),))
    assert isinstance(run.run(), Checkpoint) and run.now == run.accepted == 1
    with run.trial(1.5):
        assert run.now == run.value('t') == 1.5
    assert run.now == run.value('t') == 1
    with pytest.raises(ArithmeticError), run.trial(2.5):
        raise ArithmeticError
    assert run.now == run.accepted == 1


def test_no_module_names_a_replay():
    """A run goes on from its saved state only: no module of napkin replays one, or names a replay
    in its code, its text or its comments."""
    found = [
        f'{path.relative_to(ROOT)}:{number}'
        for path in sorted(NAPKIN.rglob('*.py'))
        for number, line in enumerate(path.read_text().splitlines(), 1)
        if re.search('replay', line, re.IGNORECASE)
    ]
    assert found == []


# ---- a plan at run time ----------------------------------------------------------------------------

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}

# A run of this program changes each table of the state of a run: its occurrences declare values,
# flows, endpoints and declared scales, and their flows join the endpoints of the yard; a stage
# redefines a formula and gives an endpoint a new allocation twice; connected sets that occurrences
# make move; a where reads the occurrences of an event.
SOURCE = """scenario "What a run changes"
    horizon 3 h
Site:
    input rank: number = 0
    input weight: L/h = 1 L/h
north: Site
    rank = 1
    weight = 2 L/h
south: Site
    rank = 2
    weight = 3 L/h
yard:
    water: L = 20 L in [0 L,]
        outflow.capacity = 3 L/h
        outflow.allocation = priority(this.second)
    store: L = 0 L
    measure: L = 1 L scale 4 L
    threshold: number = 0
    reading = formula(2 * this.threshold)
    flow first: this.water -> SINK
        request = 2 L/h
    flow second: this.water -> SINK
        request = 4 L/h
    flow fill: SOURCE -> this.store
        request = formula(sum(Site.instances.where(rank >= this.threshold).weight))
    job = event(amount: number, keep: bool):
        tank: L = 1 L in [0 L,]
            outflow.capacity = 1 L/h
        held: L = this.measure scale 7 L
        flow pour: tank -> yard.store
            request = 1 L/h
        after 2 h
    kept = formula(count(this.job.occurrences.where(keep)))
    change = event():
        after 0.5 h:
            this.threshold = 2
            this.reading = formula(3 * this.threshold)
            this.job.start(1, true)
        after 0.5 h:
            this.water.outflow.allocation = priority(this.first)
            this.job.start(2, false)
        after 1 h:
            this.water.outflow.allocation = proportional()
yard.change.start()
yard.job.start(0, true)
"""


def _mutable(value, path):
    """The paths of the containers that can change in a table of a plan, and in what it holds: a dict,
    a list, a set, or a history of occurrences that an occurrence can join."""
    if isinstance(value, (dict, list, set, bytearray)) or (
        isinstance(value, OccurrenceHistory) and not isinstance(value.points, tuple)
    ):
        yield ''.join(path)
    if isinstance(value, (dict, MappingProxyType)):
        for key, entry in value.items():
            yield from _mutable(entry, (*path, f'[{key!r}]'))
    elif isinstance(value, (list, tuple, set, frozenset)):
        for index, entry in enumerate(value):
            yield from _mutable(entry, (*path, f'[{index}]'))


class _Same:
    """An object that a plan holds, equal to that object only; it keeps the object, so that no other
    takes its id."""

    def __init__(self, value):
        self.value = value

    def __eq__(self, other):
        return isinstance(other, _Same) and other.value is self.value

    def __hash__(self):
        return id(self.value)

    def __repr__(self):
        return f'<the {type(self.value).__name__} at {id(self.value):#x}>'


def _held_now(value, seen):
    """What a table of a plan holds, entry by entry in its order, and each object as itself (`_Same`);
    the units, the comparisons and the floors of the plan, which hold tables of their own, attribute
    by attribute."""
    if isinstance(value, (dict, MappingProxyType)):
        return ('map', tuple((key, _held_now(entry, seen)) for key, entry in value.items()))
    if isinstance(value, (list, tuple)):
        return (type(value).__name__, tuple(_held_now(entry, seen) for entry in value))
    if isinstance(value, (set, frozenset)):
        return (type(value).__name__, frozenset(value))
    if isinstance(value, OccurrenceHistory):
        return ('history', _held_now(value.points, seen), _held_now(value.starts, seen), value.stop)
    if isinstance(value, (UnitRegistry, Comparisons, Floors)) and id(value) not in seen:
        seen.add(id(value))
        return (
            type(value).__name__,
            tuple((name, _held_now(entry, seen)) for name, entry in vars(value).items()),
        )
    return _Same(value)


def _state(plan):
    """What a plan holds now: each of its attributes, as `_held_now` sees it."""
    seen = set()
    return {name: _held_now(value, seen) for name, value in vars(plan).items()}


def test_each_table_of_a_plan_is_immutable_once_the_plan_is_made():
    """The tables of a plan, and the tables that they hold, are immutable from the end of its
    constructor: a mapping that reads a dict, a tuple, a frozenset, a history that no occurrence joins."""
    model = compile_text(SOURCE, UNITS)
    plan = Plan.of(model.program, model.configuration)
    assert [path for name, table in vars(plan).items() for path in _mutable(table, (name,))] == []


def test_runs_a_restore_and_a_reader_leave_the_plan_as_it_was_made(monkeypatch):
    """Two runs of one plan, a run that stops at a breakpoint and the run that a restore makes of its
    checkpoint, and a reader of a record each change a plan of their own (`RunPlan`): the plan that they
    are made from holds what it held, to its units, its comparisons and its floors, and the runs of one
    plan give one record."""
    model = compile_text(SOURCE, UNITS)
    plan = Plan.of(model.program, model.configuration)
    made = _state(plan)
    first = Run(plan)
    record = first.run()
    assert record.failure is None
    own = first.plan
    assert isinstance(own, RunPlan) and own is not plan
    # The run changed each table of its state, in a plan of its own.
    assert [len(own.occurrences[key]) for key in plan.occurrences] == [3, 1]
    assert not any(plan.occurrences.values())
    for name in ('values', 'flows', 'connections', 'ends', 'end_flows', 'end_history'):
        assert len(getattr(own, name)) > len(getattr(plan, name)), name
    assert own.defined and own.version == sum(len(history) - 1 for history in own.defined.values())
    assert not plan.defined and plan.version == 0
    assert own.rankings != plan.rankings and own.moving > plan.moving
    assert own.comparison_scales and not plan.comparison_scales
    assert own._member_tests and not plan._member_tests
    assert _state(plan) == made
    assert first_difference(record, Run(plan).run()) is None
    live = Run(plan, (Breakpoint('yard.change.step[1]'),))
    stop = live.run()
    assert isinstance(stop, Checkpoint) and stop.stop.t == 1
    assert first_difference(record, Run.restored(plan, loads(dumps(stop))).resume()) is None
    assert first_difference(record, live.resume()) is None
    assert _state(plan) == made
    # A reader declares the occurrences of the record in a plan of its own, made from this one.
    monkeypatch.setattr(Plan, 'of', classmethod(lambda cls, program, configuration: plan))
    readings = read(
        record, model.program, ['yard.kept', 'yard.reading', 'yard.fill.actual_rate'], [0.25, 1.5]
    )
    assert [reading.values for reading in readings] == [(1, 2), (0, 6), (5, 3)]
    assert _state(plan) == made
