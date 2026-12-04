"""A read of a collection has one home, `napkin/engine/timeline/collections.py`: one object for each read
(`Collection`), which every evaluator reads, and the two rules of the language for collections, each
written there once (spec, "Collections, keys and projections"):

- which entries a `where` keeps (`collections.where`): each entry whose test holds, in their order, and
  an entry with no test;
- which entry a key selects (`collections.at_or_below` and `Keys`; `greatest` where only the caller can
  compare two keys): the greatest key at or below the key, of equal keys the one created later.

So no module of `napkin` outside the collection object:

- names a kind of a read of a collection (`REDUCE`, `LOOKUP`, `DYNAMIC`): the plan defines them, and
  gives the value of each read its kind (`Plan._collect`);
- reads the plan's reads of collections by kind (`Plan.reductions`, `Plan.keyed`, `Plan.dynamic`): each
  reads `Plan.collections`; the plan fills the views by kind (`Plan.__init__`, `Plan._collect`);
- in the timeline, writes either rule again: a filter of entries by their tests that keeps an entry with
  no test, a filter of members by a where over flows (`MemberFilter.keeps`), a search of keys, of the
  starts of occurrences or of key times for the last at or below a key, or a tournament of keys in which
  a later entry replaces the one found so far.

The modules in NOT_YET_MOVED still read the reads of collections by kind. The follow-up of package F5
moves them once the packages that own them now (L2 and S2) are merged, then deletes the set.
"""

import ast
import random
from pathlib import Path

import pytest

from napkin.engine.timeline.collections import Keys, at_or_below, greatest, kept, where

ROOT = Path(__file__).resolve().parents[2]
NAPKIN = ROOT / 'napkin'
TIMELINE = NAPKIN / 'engine' / 'timeline'
HOME = TIMELINE / 'collections.py'
PLAN = TIMELINE / 'plan.py'

# The modules that still read the reads of collections by kind, until the follow-up of package F5.
NOT_YET_MOVED = {TIMELINE / 'sparse.py', TIMELINE / 'component.py', TIMELINE / 'former.py'}

KINDS = {'REDUCE', 'LOOKUP', 'DYNAMIC'}
VIEWS = {'reductions', 'keyed', 'dynamic'}
# The methods of the plan that make the views by kind and give each value of a read its kind.
PLAN_OWN = {'__init__', '_collect'}
# The searches of the selection rule.
SEARCHES = {'bisect', 'bisect_right', 'bisect_left', 'searchsorted'}
# What a search of the selection rule searches: the keys of entries, their sorted index, the starts of
# occurrences, the key times of a keyed read by the time.
KEYS = {'keys', 'sorted', 'starts', 'times'}


def _modules(root):
    return sorted(path for path in root.rglob('*.py') if path != HOME)


def _tree(path):
    return ast.parse(path.read_text(), str(path))


def _where(path, node):
    return f'{path.relative_to(ROOT)}:{node.lineno}'


def _skipped(path, tree):
    """The nodes of plan.py that may name the kinds and the views: the definitions of the kinds, and the
    methods that make the views and give each value its kind."""
    if path != PLAN:
        return set()
    skipped = set()
    for statement in tree.body:
        if isinstance(statement, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id in KINDS for target in statement.targets
        ):
            skipped.update(ast.walk(statement))
        if isinstance(statement, ast.ClassDef) and statement.name == 'Plan':
            for method in statement.body:
                if isinstance(method, ast.FunctionDef) and method.name in PLAN_OWN:
                    skipped.update(ast.walk(method))
    return skipped


def _plan(node, path):
    """Whether a node is a plan: `plan`, `x.plan`, or `self` in plan.py."""
    if isinstance(node, ast.Name):
        return node.id == 'plan' or (path == PLAN and node.id == 'self')
    return isinstance(node, ast.Attribute) and node.attr == 'plan'


def test_no_module_dispatches_on_the_kind_of_a_read_of_a_collection():
    found = []
    for path in _modules(NAPKIN):
        if path in NOT_YET_MOVED:
            continue
        tree = _tree(path)
        skipped = _skipped(path, tree)
        for node in ast.walk(tree):
            if node in skipped:
                continue
            if isinstance(node, ast.Name) and node.id in KINDS:
                found.append(f'{_where(path, node)}: {node.id}')
            elif isinstance(node, ast.Attribute) and node.attr in KINDS:
                found.append(f'{_where(path, node)}: .{node.attr}')
            elif isinstance(node, ast.ImportFrom):
                found += [f'{_where(path, node)}: imports {a.name}' for a in node.names if a.name in KINDS]
            elif isinstance(node, ast.Attribute) and node.attr in VIEWS and _plan(node.value, path):
                found.append(f'{_where(path, node)}: plan.{node.attr}')
    assert not found, 'read through `Plan.collections` and the `Collection`:\n' + '\n'.join(found)


def _tail(node):
    """The last name of an expression: of `a.b.c` `c`, of `a[k]` and `a.tolist()` that of `a`."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Subscript):
        return _tail(node.value)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        return _tail(node.func.value)
    return None


def _keyed_names(tree):
    """The names that a module binds to keys (`times = stepped.times.tolist()`)."""
    return {
        node.targets[0].id
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and not isinstance(node.value, ast.Name)
        and _tail(node.value) in KEYS
    }


def _searches_keys(call, keyed):
    """Whether a call searches keys for the last at or below a key: of the keys of entries, of their
    sorted index, of the starts of occurrences or of key times (`keyed`: names bound to keys), or by
    the start of each member."""
    name = _tail(call.func)
    if name not in SEARCHES or not call.args:
        return False
    if name == 'searchsorted':
        right = any(
            keyword.arg == 'side' and 'right' in ast.unparse(keyword.value) for keyword in call.keywords
        )
        if not right:
            return False
    first = call.args[0]
    if (first.id in keyed) if isinstance(first, ast.Name) else _tail(first) in KEYS:
        return True
    # A search by the start of each member: `key=lambda m: read(f'{m[1]}.started')`.
    return any(keyword.arg == 'key' and 'started' in ast.unparse(keyword.value) for keyword in call.keywords)


def _tests(node):
    """Whether an iterable is the tests of entries: `x.tests`, `tests`, or `enumerate` of one."""
    if isinstance(node, ast.Call) and _tail(node.func) == 'enumerate' and node.args:
        node = node.args[0]
    return _tail(node) == 'tests'


def _keeps_untested(test):
    """Whether a condition keeps an entry with no test: `test is None or ...`."""
    return (
        isinstance(test, ast.BoolOp)
        and isinstance(test.op, ast.Or)
        and any(
            isinstance(value, ast.Compare)
            and isinstance(value.ops[0], ast.Is)
            and isinstance(value.comparators[0], ast.Constant)
            and value.comparators[0].value is None
            for value in test.values
        )
    )


def _tournament(loop):
    """Whether a loop replaces the entry found so far by a later one where a comparison with zero says
    so: `for challenger in ...: if direction <= 0: winner = challenger`."""
    if not isinstance(loop.target, ast.Name):
        return False
    for node in ast.walk(loop):
        if not isinstance(node, ast.If):
            continue
        zero = any(
            isinstance(part, ast.Compare)
            and any(isinstance(op, ast.Lt | ast.LtE | ast.Gt | ast.GtE) for op in part.ops)
            and any(isinstance(side, ast.Constant) and side.value == 0 for side in part.comparators)
            for part in ast.walk(node.test)
        )
        replaced = any(
            isinstance(statement, ast.Assign)
            and isinstance(statement.value, ast.Name)
            and statement.value.id == loop.target.id
            for statement in node.body
        )
        if zero and replaced:
            return True
    return False


def test_no_module_of_the_timeline_writes_a_rule_of_collections_again():
    found = []
    for path in _modules(TIMELINE):
        tree = _tree(path)
        keyed = _keyed_names(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and _searches_keys(node, keyed):
                found.append(f'{_where(path, node)}: a search of keys (`collections.at_or_below`)')
            elif isinstance(node, ast.Call) and _tail(node.func) == 'keeps':
                found.append(f'{_where(path, node)}: a where over flows (`MemberFilter.kept`)')
            elif (
                isinstance(node, ast.comprehension)
                and _tests(node.iter)
                and any(map(_keeps_untested, node.ifs))
            ):
                found.append(f'{_where(path, node.iter)}: a where over tests (`collections.where`)')
            elif isinstance(node, ast.For) and _tests(node.iter):
                if any(isinstance(n, ast.If) and _keeps_untested(n.test) for n in ast.walk(node)):
                    found.append(f'{_where(path, node)}: a where over tests (`collections.where`)')
            elif isinstance(node, ast.For) and _tournament(node):
                found.append(f'{_where(path, node)}: a tournament of keys (`collections.greatest`)')
    assert not found, 'use the rules of `timeline/collections.py`:\n' + '\n'.join(found)


@pytest.mark.parametrize('seed', range(20))
def test_the_two_forms_of_the_selection_rule_agree(seed):
    """`greatest` with numeric comparisons selects what `Keys` and `at_or_below` select: the greatest key at
    or below x, of equal keys the later; nothing below the first key."""
    draw = random.Random(seed)
    keys = [draw.choice([0.0, 1.0, 1.5, 2.0, 2.0, 3.0]) for _ in range(draw.randint(0, 8))]
    index = Keys(keys)
    for x in (-1.0, 0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 4.0):
        expected = index.find(x)
        found = greatest(
            range(len(keys)),
            lambda k, x=x: keys[k] <= x,
            lambda a, b: (keys[a] > keys[b]) - (keys[a] < keys[b]),
        )
        assert found == expected
        order = sorted(range(len(keys)), key=lambda k: keys[k])  # stable: equal keys in their order
        place = at_or_below([keys[k] for k in order], x)
        assert (order[place] if place >= 0 else None) == expected


def test_a_where_keeps_each_entry_whose_test_holds_and_each_with_none():
    tests = (None, 'yes', 'no', None, 'yes')
    assert list(where(enumerate(tests), lambda _, test: test == 'yes')) == [0, 1, 3, 4]
    holds = {'yes': True, 'no': False}
    assert kept((), holds.__getitem__, None) == []
