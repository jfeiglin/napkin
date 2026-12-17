"""A mechanism of the engine has one home, and its other users call it.

The rules read the syntax of the modules of the engine, with the objects that its names are at run
time where a rule needs them. Each rule has texts of tests that write its step in other spellings,
which it must find, and texts of other code, which it must not.

- The registries of the sets and of the instances of a run (`Ways`: which instance holds a set,
  which set holds a name, the solvers that the run keeps, ...) change in `timeline/ways.py` and in
  no other module: a new set, a restored one and a projection pass the same methods. An instance
  publishes through the ways (`Ways.publish`, which counts the publication). No two functions of
  `ways.py` write a registry with the same value that they compute (a live run and the restore of a
  checkpoint make a kept solver and pair a set with its instance at one function each).
- The answer of a condition is decided through its boolean structure in one function
  (`reads.decided`): the terms of `and` and `or` up to the one that decides, the selected side of a
  choice, a membership as its chain. The truth of a condition and its near-ties give that function
  their own reading of a comparison. The other functions that read the form of a condition are listed
  (`FORMS`), each with what it does with it. Which boolean formula a name of a condition reads through
  is said by one function (`plan.boolean_formula`).
- Whether the rates of a connected set move between moments has one definition: the class of the
  set's method says it (`Way.moves`), and `ways.moves` asks the class of the method of a set
  (`plan.method_of`). No other module lists the methods that move, and none joins the way of a set
  with its flag again.
- The budget of evaluations of a run is counted at one place (`MovingTransfers._spend`), which
  alone reads the budget: no other function changes a count of evaluations to a value that it
  computes. The failure of a spent budget is made at one place (`failures.budget_spent`), and one
  function says whether a failure is that one (`failures.is_budget`): the name of its kind and its
  words are in `failures.py` and in no other module of the engine, no module reads a failure by a part
  of its words or of its kind, and a failure made with a kind that is no text carries the kind of one
  that it holds.
- No module of the engine asks an error for an attribute `kind` that it may not have (`getattr`,
  `hasattr`, a handler of `AttributeError`): the kind of a failure is `failures.kind_of`, and the
  failure of the budget is `failures.is_budget`.
- One function says whether a dense output is that of a step of the solver, with its polynomial, or
  that of a step of no length (`dense.is_step`): no other code asks an output for an attribute that
  only one of the two has, or tests its class, but `scipy_adapter.fast_reads`, which gives the exact
  output of a step its fast reads.
- A line of a store starts again at one place (`HeldLines._restarted`): it starts, the recorder takes
  its piece, and its next contact is due there, for the lines and for a declared solver whose problem
  holds. A row of a family starts again in its own function (`Family._start`), with the same steps
  (`HeldLines._piece`, `_contact`, `_due`).
- The operations that the methods that move share (`MovingTransfers`) are called, not written again:
  the search of the exits from the bands of the held comparisons, the tests of the held stores that
  the clocks of the legs read (`_clock_bounds`), the words of a segment that makes no progress, the
  walk of the layers of the switches (`_switch_signs`) and the cases of their contacts (`_cases`), the
  books of a step (`_book`), the record of its pieces (`_record_pieces`), a level along the drift
  (`_drifted`) and the words of a turn on the clock (`_turn`). A declared solver whose problem moves
  reads the amounts of its legs from its state at one place (`MovingDeclared._transfer_amount`).
  (The rule that a class of a method defines none of them is in `tests/architecture/test_ways.py`.)
- The errors that the read of an expression of the program raises at a state that cannot read it
  are named at one place (`failures.UNREAD`): no other code of the engine lists classes that take
  all of them, under any name, in a tuple, a list, a set, the arguments of a call, a sum of tuples or
  the handlers of one `try`. (A probe that also gives up on a failure of the run lists that failure
  with them, in its own module, where the rule of the plain errors reads it:
  `tests/architecture/test_failures.py`.)
"""

import ast
import builtins
import contextlib
import copy
import functools
import heapq
import importlib
import inspect
from pathlib import Path

import numpy as np

from napkin.core.expr import BoolOp
from napkin.engine.failures import UNREAD
from napkin.program.config import METHODS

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


def _sources():
    for path in sorted(ENGINE.rglob('*.py')):
        yield path, ast.parse(path.read_text(encoding='utf-8'))


def _where(found):
    return {str(path.relative_to(ROOT)): lines for path, lines in found if lines}


def _registries():
    """The registries of `Ways`: each attribute that its constructor makes, but the run and the plan, and
    a memo (`MEMOS`)."""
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
    } - {'run', 'plan', *MEMOS}


# A registry of `Ways` that is a memo (`kept.Kept`) and no state of the run: `get` gives what its finder
# gives, kept or not (`failures.FAST_PATHS_CHECKED` checks that), so the constructor of an instance
# asks it (`Sparse.__init__`).
MEMOS = {'structures'}
# The methods of a registry that read it and change nothing.
READS = {
    'copy',
    'count',
    'difference',
    'get',
    'index',
    'intersection',
    'isdisjoint',
    'issubset',
    'issuperset',
    'items',
    'keys',
    'symmetric_difference',
    'union',
    'values',
    '__contains__',
    '__getitem__',
    '__iter__',
    '__len__',
}
# The functions that read what they are given and keep none of it.
PURE = {
    'all',
    'any',
    'bool',
    'dict',
    'enumerate',
    'frozenset',
    'id',
    'isinstance',
    'iter',
    'len',
    'list',
    'max',
    'min',
    'next',
    'repr',
    'reversed',
    'set',
    'sorted',
    'str',
    'sum',
    'tuple',
    'zip',
}
_FUNCTIONS = ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda
_BINDINGS = (
    ast.Assign | ast.AnnAssign | ast.NamedExpr | ast.For | ast.AsyncFor | ast.comprehension | ast.withitem
)
WAYS_OBJECT = 'ways'  # the kind of an expression that holds a `Ways`


def _arguments(function):
    arguments = function.args
    return [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs]


def _spine(target):
    """The targets that an assignment or a deletion binds: the parts of a tuple or a list, each."""
    if isinstance(target, ast.Tuple | ast.List):
        for each in target.elts:
            yield from _spine(each)
    elif isinstance(target, ast.Starred):
        yield from _spine(target.value)
    else:
        yield target


def _changed_by(target):
    """What an assignment to a target changes: an index changes a registry or an item, an attribute a
    registry only."""
    return ('registry', 'item') if isinstance(target, ast.Subscript) else ('registry',)


def _module_of(path):
    parts = path.relative_to(ROOT).with_suffix('').parts
    return '.'.join(parts[:-1] if parts[-1] == '__init__' else parts)


class _Holders:
    """What the expressions of the modules of napkin hold: a `Ways`, a registry of it (('registry',
    name)), or an item of a registry, which is part of it (('item', name)). A `Ways` is an attribute
    `ways` of any object, a parameter `ways`, `self` in a method of `Ways`, a copy or a projection of a
    `Ways`, and any name or attribute of `self` that a module binds to one; a registry is an attribute of
    a `Ways` that `names` gives; an item is an index of a registry or of an item, what `get` or
    `setdefault` gives of one, and what a loop over one or over its `values` or `items` takes. A name
    takes what it is bound to in each form of a binding (an assignment, also of a tuple, an annotated
    one, a walrus, a loop, a `with`), and a parameter of a function of napkin what a call that the
    module resolves (a function or a class of the module, or one that it imports from napkin) gives
    it."""

    def __init__(self, trees, names):
        self.names, self.trees = names, trees
        self.defined = {}  # (module, name) -> [function]: functions, methods and the `__init__` of classes
        self.imported = {}  # module -> {local name: (module, name)}
        self.methods_of_ways = set()  # id of each method of `Ways`
        self.bodies, self.functions = {}, {}  # the nodes of each scope; the functions of each module
        self.parameters = {}  # id(function) -> {parameter: kind}
        self.attributes = {}  # module -> {attribute of self: kind}
        for path, tree in trees:
            module = _module_of(path)
            self.imported[module] = self._imports(path, tree)
            self.attributes[module] = {}
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                    self.defined.setdefault((module, node.name), []).append(node)
                elif isinstance(node, ast.ClassDef):
                    for each in node.body:
                        if isinstance(each, ast.FunctionDef) and each.name == '__init__':
                            self.defined.setdefault((module, node.name), []).append(each)
                    if node.name == 'Ways' and path == WAYS:
                        self.methods_of_ways |= {
                            id(each) for each in node.body if isinstance(each, ast.FunctionDef)
                        }
        self.moved = True
        while self.moved:
            self.moved = False
            for path, tree in trees:
                for scope, kinds in self.scopes(path, tree):
                    self.moved |= self._learn(_module_of(path), scope, kinds)

    @staticmethod
    def _imports(path, tree):
        package = _module_of(path).split('.')
        if path.name != '__init__.py':
            package = package[:-1]
        found = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                base = package[: len(package) - node.level + 1] if node.level else []
                source = '.'.join([*base, *([node.module] if node.module else [])])
                for alias in node.names:
                    found[alias.asname or alias.name] = (source, alias.name)
        return found

    def scopes(self, path, tree):
        """(scope, {name: kind}) of the module and of each function in it, with the kinds of its names."""
        module = _module_of(path)
        if id(tree) not in self.functions:
            self.functions[id(tree)] = [node for node in ast.walk(tree) if isinstance(node, _FUNCTIONS)]
        for scope in [tree, *self.functions[id(tree)]]:
            kinds = dict(self.parameters.get(id(scope), {}))
            if id(scope) in self.methods_of_ways:
                kinds['self'] = WAYS_OBJECT
            if isinstance(scope, _FUNCTIONS) and any(each.arg == 'ways' for each in _arguments(scope)):
                kinds.setdefault('ways', WAYS_OBJECT)
            for _ in range(2):  # a name bound after its first read in the text, in a loop
                self._bind_all(module, scope, kinds)
            yield scope, kinds

    def _body(self, scope):
        """The nodes of a scope outside the functions that it holds, in the order of the text."""
        if id(scope) not in self.bodies:
            found, stack = [], list(scope.body) if isinstance(scope.body, list) else [scope.body]
            if isinstance(scope, _FUNCTIONS):
                stack += [*scope.args.defaults, *(each for each in scope.args.kw_defaults if each)]
            stack.reverse()
            while stack:
                node = stack.pop()
                found.append(node)
                if not isinstance(node, _FUNCTIONS | ast.ClassDef):
                    stack.extend(reversed(list(ast.iter_child_nodes(node))))
            self.bodies[id(scope)] = found
        return self.bodies[id(scope)]

    def _bind(self, target, kind, kinds, module):
        """Bind a target to a kind; a name keeps a kind that another of its bindings gave it."""
        if isinstance(target, ast.Name):
            if kinds.get(target.id) is None:
                kinds[target.id] = kind
        elif isinstance(target, ast.Starred):
            self._bind(target.value, None, kinds, module)
        elif isinstance(target, ast.Tuple | ast.List):
            pair = kind is not None and kind[0] == 'pair' and len(target.elts) == 2
            for k, each in enumerate(target.elts):
                part = ('item', kind[1]) if kind is not None and (kind[0] == 'item' or (pair and k)) else None
                self._bind(each, part, kinds, module)
        elif (
            isinstance(target, ast.Attribute)
            and isinstance(target.value, ast.Name)
            and target.value.id == 'self'
            and kind is not None
            and self.attributes[module].get(target.attr) is None
        ):
            self.attributes[module][target.attr] = kind
            self.moved = True

    def _bind_pair(self, target, value, kinds, module):
        pair = isinstance(target, ast.Tuple | ast.List) and isinstance(value, ast.Tuple | ast.List)
        if pair and len(target.elts) == len(value.elts):
            for each, part in zip(target.elts, value.elts, strict=True):
                self._bind_pair(each, part, kinds, module)
            return
        self._bind(target, self.kind(value, kinds, module), kinds, module)

    def _looped(self, iterated, kinds, module):
        """What a loop over an expression takes: an item of a registry or of an item, or a pair of a key
        and an item (`items`)."""
        kind = self.kind(iterated, kinds, module)
        if kind is not None and kind[0] in ('registry', 'item'):
            return ('item', kind[1])
        if (
            isinstance(iterated, ast.Call)
            and isinstance(iterated.func, ast.Attribute)
            and iterated.func.attr in ('values', 'items')
        ):
            kind = self.kind(iterated.func.value, kinds, module)
            if kind is not None and kind[0] in ('registry', 'item'):
                return ('item' if iterated.func.attr == 'values' else 'pair', kind[1])
        return None

    def _of(self, scope, kind):
        """The nodes of a scope of a kind (a class or a union of classes of nodes)."""
        key = (id(scope), kind)
        if key not in self.bodies:
            self.bodies[key] = [node for node in self._body(scope) if isinstance(node, kind)]
        return self.bodies[key]

    def _bind_all(self, module, scope, kinds):
        for node in self._of(scope, _BINDINGS):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    self._bind_pair(target, node.value, kinds, module)
            elif isinstance(node, ast.AnnAssign | ast.NamedExpr) and node.value is not None:
                self._bind_pair(node.target, node.value, kinds, module)
            elif isinstance(node, ast.For | ast.AsyncFor | ast.comprehension):
                self._bind(node.target, self._looped(node.iter, kinds, module), kinds, module)
            elif isinstance(node, ast.withitem) and node.optional_vars is not None:
                self._bind(node.optional_vars, self.kind(node.context_expr, kinds, module), kinds, module)

    def kind(self, node, kinds, module):
        """What an expression holds (see the class), or None."""
        if isinstance(node, ast.Name):
            if node.id in kinds:
                return kinds[node.id]
            return WAYS_OBJECT if node.id == 'ways' else None
        if isinstance(node, ast.Attribute):
            if node.attr == 'ways':
                return WAYS_OBJECT
            base = self.kind(node.value, kinds, module)
            if base == WAYS_OBJECT and node.attr in self.names:
                return ('registry', node.attr)
            if isinstance(node.value, ast.Name) and node.value.id == 'self':
                return self.attributes[module].get(node.attr)
            return None
        if isinstance(node, ast.Subscript):
            base = self.kind(node.value, kinds, module)
            return ('item', base[1]) if base is not None and base[0] in ('registry', 'item') else None
        if isinstance(node, ast.NamedExpr):
            return self.kind(node.value, kinds, module)
        if isinstance(node, ast.Call):
            called = node.func
            if isinstance(called, ast.Attribute) and called.attr in ('get', 'setdefault', 'pop'):
                base = self.kind(called.value, kinds, module)
                if base is not None and base[0] in ('registry', 'item'):
                    return ('item', base[1])
            if isinstance(called, ast.Attribute) and called.attr == 'projection':
                return WAYS_OBJECT if self.kind(called.value, kinds, module) == WAYS_OBJECT else None
            name = called.attr if isinstance(called, ast.Attribute) else getattr(called, 'id', None)
            if name in ('copy', 'deepcopy') and node.args:
                return WAYS_OBJECT if self.kind(node.args[0], kinds, module) == WAYS_OBJECT else None
        return None

    def callees(self, call, module):
        """The functions of napkin that a call may run: by its name in the module, or as the module
        imports it (for a class, its `__init__`); none for a call that the modules do not resolve."""
        called = call.func
        if isinstance(called, ast.Name):
            source = self.imported[module].get(called.id)
            if source is not None:
                return self.defined.get(source, [])
            return self.defined.get((module, called.id), [])
        if isinstance(called, ast.Attribute) and isinstance(called.value, ast.Name):
            if called.value.id == 'self':
                return self.defined.get((module, called.attr), [])
            source = self.imported[module].get(called.value.id)
            if source is not None:
                return self.defined.get(('.'.join(source), called.attr), [])
        return []

    def _learn(self, module, scope, kinds):
        """Give the parameters of the functions that the calls of a scope resolve the kinds of their
        arguments: whether any changed. A parameter keeps the kind that a call gave it first, as a name
        keeps its first kind (`_bind`): two calls that give it two kinds do not change it in turn, so
        the passes of the constructor end."""
        changed = False
        for node in self._of(scope, ast.Call):
            given = [(k, self.kind(each, kinds, module)) for k, each in enumerate(node.args)]
            given += [(each.arg, self.kind(each.value, kinds, module)) for each in node.keywords if each.arg]
            given = [(at, kind) for at, kind in given if kind is not None]
            if not given:
                continue
            for function in self.callees(node, module):
                parameters = [*function.args.posonlyargs, *function.args.args]
                bound = isinstance(node.func, ast.Attribute) or function.name == '__init__'
                if bound and parameters and parameters[0].arg in ('self', 'cls'):
                    parameters = parameters[1:]
                by_name = {each.arg for each in (*parameters, *function.args.kwonlyargs)}
                learned = self.parameters.setdefault(id(function), {})
                for at, kind in given:
                    name = (
                        (parameters[at].arg if at < len(parameters) else None) if isinstance(at, int) else at
                    )
                    if name in by_name and learned.get(name) is None:
                        learned[name] = kind
                        changed = True
        return changed

    def changes(self, path, tree):
        """(line, the registry) of each place of a module that changes a registry of `Ways`: an
        assignment or a deletion of it, of an attribute of it, or of an index of it or of an item; a
        call of a method of it that does not only read it (`READS`) or of a method of an item that
        changes a container (`CHANGES`, `__setitem__`, ...); `setattr` or `delattr` of a `Ways`; and the
        registry given to a function that the modules do not resolve and that is no pure reader
        (`PURE`). (An item that is an object, such as an instance, changes itself: the registry holds
        the same object.)"""
        module, found = _module_of(path), []
        for scope, kinds in self.scopes(path, tree):

            def held(node, parts=('registry', 'item')):
                kind = self.kind(node, kinds, module)
                return kind[1] if kind is not None and kind[0] in parts else None

            for node in self._body(scope):
                targets = ()
                if isinstance(node, ast.Assign | ast.Delete):
                    targets = node.targets
                elif isinstance(node, ast.AugAssign | ast.AnnAssign):
                    targets = (node.target,)
                for each in (part for target in targets for part in _spine(target)):
                    if isinstance(each, ast.Subscript | ast.Attribute):
                        base = self.kind(each.value, kinds, module)
                        if (
                            isinstance(each, ast.Attribute)
                            and base == WAYS_OBJECT
                            and each.attr in self.names
                        ):
                            found.append((node.lineno, each.attr))
                        elif (name := held(each.value, _changed_by(each))) is not None:
                            found.append((node.lineno, name))
                if not isinstance(node, ast.Call):
                    continue
                called = node.func
                if isinstance(called, ast.Attribute):
                    kind = self.kind(called.value, kinds, module) or ('', None)
                    changing = called.attr in CHANGES or called.attr.startswith('__')
                    if (kind[0] == 'registry' and called.attr not in READS) or (
                        kind[0] == 'item' and changing
                    ):
                        found.append((node.lineno, kind[1]))
                name = getattr(called, 'id', None)
                if name in ('setattr', 'delattr') and node.args:
                    if self.kind(node.args[0], kinds, module) == WAYS_OBJECT:
                        found.append((node.lineno, ast.unparse(node.args[1]) if len(node.args) > 1 else ''))
                    continue
                if name in PURE or self.callees(node, module):
                    continue
                for each in [*node.args, *(keyword.value for keyword in node.keywords)]:
                    given = each.value if isinstance(each, ast.Starred) else each
                    if (registry := held(given, ('registry',))) is not None:
                        found.append((node.lineno, registry))
        return sorted(set(found))


def _registry_writes(texts, names):
    """{path: [(line, registry), ...]} of the changes of the registries of `Ways` in the modules `texts`
    ({path: source}) outside ways.py (`_Holders.changes`)."""
    trees = [(path, ast.parse(text, str(path))) for path, text in texts.items()]
    holders = _Holders(trees, names)
    return {path: found for path, tree in trees if path != WAYS and (found := holders.changes(path, tree))}


def _napkin():
    return {path: path.read_text(encoding='utf-8') for path in sorted((ROOT / 'napkin').rglob('*.py'))}


def test_the_registries_of_the_ways_change_in_their_module_only():
    names = _registries()
    assert {'sets', 'set_of', 'instances', 'kept', 'last', 'references', 'sampled'} <= names
    found = _registry_writes(_napkin(), names)
    assert {str(path.relative_to(ROOT)): lines for path, lines in found.items()} == {}


def _written_registries(text, path=ENGINE / 'timeline' / 'snippet.py'):
    names = {'sets', 'last', 'kept', 'instances', 'followers', 'readers', 'sampled'}
    return _registry_writes({path: text}, names).get(path, [])


def test_the_reader_of_the_registries_sees_each_form_of_a_change():
    text = (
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
    assert _written_registries(text) == [
        (2, 'sets'),
        (3, 'last'),
        (4, 'instances'),
        (5, 'sets'),
        (6, 'followers'),
        (9, 'last'),
        (10, 'last'),
    ]


# Each text changes a registry of `Ways` outside ways.py in a spelling of its own.
REGISTRY_SPELLINGS = {
    'a tuple of aliases': 'def f(self, signature, x):\n'
    '    kept, last = self.run.ways.kept, self.run.ways.last\n'
    '    last[self.declared.id] = (signature, x)\n',
    'a copy of the ways': 'from copy import copy\n'
    'def at_stop(run, projected):\n    view = copy(run.ways)\n    view.instances = []\n',
    'another name of the ways': 'def f(run, key, instance):\n'
    '    live = run.ways\n    live.sets[key] = (None, instance)\n',
    'a walrus': 'def f(run):\n    if (last := run.ways.last) is not None:\n        last[1] = 2\n',
    'an annotated alias': 'def f(run):\n    last: dict = run.ways.last\n    last[1] = 2\n',
    'a parameter of a helper': 'def _enrolled(registry, instance, key):\n'
    '    registry.sets[key] = (None, instance)\n'
    'def restore(run, instance):\n    _enrolled(run.ways, instance, 1)\n',
    'a registry given to a helper': 'def put(table, key, value):\n    table[key] = value\n'
    'def f(run):\n    put(run.ways.last, 1, 2)\n',
    'an attribute of self': 'class Sample:\n'
    '    def __init__(self, run):\n        self._ways = run.ways\n'
    '    def sample(self, key, t):\n        self._ways.sampled[key] = t\n',
    'setattr': "def f(run):\n    setattr(run.ways, 'last', {})\n",
    'a heap push': 'import heapq\ndef f(run, x):\n    heapq.heappush(run.ways.instances, x)\n',
    'an item through get': 'def f(ways, name, key):\n    ways.readers.get(name, set()).add(key)\n',
    'an item in a loop': 'def f(ways, key):\n    for ids in ways.readers.values():\n        ids.discard(key)\n',
    'an alias of an item': 'def f(ways, name, key):\n    ids = ways.readers[name]\n    ids.add(key)\n',
    'a dunder': 'def f(run):\n    run.ways.last.__setitem__(1, 2)\n',
    'a parameter that two calls give two kinds': 'def put(table):\n    table[1] = 2\n'
    'def f(ways):\n    put(ways.readers[1])\n    put(ways.followers[2])\n',
}


def test_the_reader_of_the_registries_sees_each_spelling_of_a_change():
    assert [name for name, text in REGISTRY_SPELLINGS.items() if not _written_registries(text)] == []


def test_the_reader_of_the_registries_takes_the_reads():
    text = (
        'def f(run, ways, pairs):\n'
        '    seen, last = ways.sets, run.ways.last\n'
        '    for key, (connected, instance) in ways.sets.items():\n'
        '        instance.recorder.add(key)\n'
        '    found = sorted(ways.instances, key=id), list(last.values()), _pairs(ways.references)\n'
        '    run.ways.structures.get(1, len)\n'
        '    ways = {}\n'
        '    ways.update(found)\n'
        '    return seen.get(1), found\n'
        'def _pairs(references):\n'
        '    return sorted(references.items())\n'
    )
    assert _registry_writes({ENGINE / 'snippet.py': text}, {'sets', 'last', 'instances', 'references'}) == {}


def _constant(value):
    """Whether an expression is a constant: a literal, an empty container, a container of literals."""
    if (
        isinstance(value, ast.Call)
        and isinstance(value.func, ast.Name)
        and value.func.id in {'set', 'dict', 'list'}
    ):
        return not value.args and not value.keywords
    try:
        ast.literal_eval(value)
    except ValueError:
        return False
    return True


def _alike(statement, function):
    """The text of a statement with the names of its function (its arguments and the names that it
    binds) in the order of their first use: two statements alike but for those names have one text."""
    local = {
        each.arg for each in (*function.args.posonlyargs, *function.args.args, *function.args.kwonlyargs)
    }
    local |= {
        node.id
        for node in ast.walk(function)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)
    }
    local.discard('self')
    renamed = {}

    class Rename(ast.NodeTransformer):
        def visit_Name(self, node):
            if node.id in local:
                return ast.Name(renamed.setdefault(node.id, f'_{len(renamed)}'), node.ctx)
            return node

    return ast.unparse(Rename().visit(copy.deepcopy(statement)))


def _copied_writes(path, tree, names):
    """{text: [function, ...]} of each change of a registry of `Ways` (`_Holders.changes`) that two
    functions of the module write alike (`_alike`): a value that the module computes again. A change
    to a constant (`_constant`: a flag, a step of a counter, an empty table) computes nothing."""
    lines = {line for line, _ in _Holders([(path, tree)], names).changes(path, tree)}
    found = {}

    def visit(node, where, function):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            where, function = (f'{where}.{node.name}' if where else node.name), node
        elif isinstance(node, ast.ClassDef):
            where = f'{where}.{node.name}' if where else node.name
        written = isinstance(node, ast.Assign | ast.AugAssign | ast.Expr) and node.lineno in lines
        if function is not None and written and not _constant(node.value):
            found.setdefault(_alike(node, function), set()).add(where)
        for child in ast.iter_child_nodes(node):
            visit(child, where, function)

    visit(tree, '', None)
    return {text: sorted(functions) for text, functions in found.items() if len(functions) > 1}


def test_a_registry_of_the_ways_is_written_by_one_function_for_each_value():
    tree = ast.parse(WAYS.read_text(encoding='utf-8'))
    assert _copied_writes(WAYS, tree, _registries()) == {}


# Each text writes a value of a registry of `Ways` in two functions, in a spelling of its own.
COPIED_WRITES = {
    'a solver made twice': 'class Ways:\n'
    '    def solver(self, name):\n'
    '        kept = self.kept[name] = Solver(self.plan.configuration.budgets)\n'
    '        return kept\n'
    '    def restore_solvers(self, kept):\n'
    '        for name, basis in kept:\n'
    '            made = self.kept[name] = Solver(self.plan.configuration.budgets)\n'
    '            made.basis = basis\n',
    'a pair with another name': 'class Ways:\n'
    '    def _enrol(self, instance, keys):\n'
    '        for key in keys:\n'
    '            self.sets[key] = (self.sets[key][0], instance)\n'
    '    def replace(self, cut):\n'
    '        for k, ids, way in cut:\n'
    '            for each in ids:\n'
    '                self.sets[each] = self.sets[each][0], way\n',
    'an item added twice': 'class Ways:\n'
    '    def build(self, instance):\n'
    '        self.instances.append(instance)\n'
    '    def restore_instance(self, way):\n'
    '        self.instances.append(way)\n',
}


def test_the_reader_of_the_copied_writes_sees_each_spelling():
    names = {'kept', 'sets', 'instances', 'version', 'flag'}
    found = {name: _copied_writes(WAYS, ast.parse(text), names) for name, text in COPIED_WRITES.items()}
    assert [name for name, copies in found.items() if not copies] == []
    other = (
        'class Ways:\n'
        '    def build(self, instance):\n'
        '        self.version += 1\n'
        '        self.flag = True\n'
        '        self.kept = {}\n'
        '        self.instances.append(instance)\n'
        '    def retire(self, instance):\n'
        '        self.version += 1\n'
        '        self.flag = True\n'
        '        self.kept = {}\n'
        '        self.instances.remove(instance)\n'
    )
    assert _copied_writes(WAYS, ast.parse(other), names) == {}


def _publications(texts):
    """(path, line) of each call of a method `publish` of napkin whose object is not a `Ways`
    (`_Holders`), but in `Ways.publish`, which publishes the instance that it is given."""
    trees = [(path, ast.parse(text, str(path))) for path, text in texts.items()]
    holders = _Holders(trees, _registries())
    found = []
    for path, tree in trees:
        module = _module_of(path)
        door = [
            id(node)
            for node in ast.walk(tree)
            if path == WAYS
            and isinstance(node, ast.FunctionDef)
            and node.name == 'publish'
            and id(node) in holders.methods_of_ways
        ]
        for scope, kinds in holders.scopes(path, tree):
            for node in holders._body(scope):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == 'publish'
                    and holders.kind(node.func.value, kinds, module) != WAYS_OBJECT
                    and id(scope) not in door
                ):
                    found.append((str(path.relative_to(ROOT)), node.lineno))
    return found


def test_an_instance_publishes_through_the_ways_only():
    """`Ways.publish` counts each publication (`Ways.version`, which a kept read compares) and publishes
    the instance (`Way.publish`): every other call of `publish` is one of a `Ways`."""
    assert _publications(_napkin()) == []


def test_the_reader_of_the_publications_sees_an_instance_that_publishes_itself():
    texts = {
        WAYS: 'class Ways:\n'
        '    def publish(self, instance, t):\n        self.version += 1\n        instance.publish(t)\n'
        '    def _hold(self, instance, t):\n        self.publish(instance, t)\n        instance.publish(t)\n',
        ENGINE / 'timeline' / 'snippet.py': 'def settle(self, instance, at):\n'
        '    self.ways.publish(instance, at)\n    ways = self.run.ways\n    ways.publish(instance, at)\n'
        '    instance.publish(at)\n',
    }
    assert _publications(texts) == [
        ('napkin/engine/timeline/ways.py', 7),
        ('napkin/engine/timeline/snippet.py', 5),
    ]


def _scope_of(tree):
    """The names that the imports at the top of a module bind: the scope of a text of a test."""
    scope = {}
    for node in tree.body:
        if isinstance(node, ast.Import | ast.ImportFrom):
            exec(compile(ast.Module([node], []), '<text>', 'exec'), scope)
    return scope


@functools.cache
def _engine():
    """(path, tree, the globals of the module at run time) of each module of the engine."""
    return tuple((path, tree, vars(importlib.import_module(_module_of(path)))) for path, tree in _sources())


def _listings(tree):
    """(line, the elements) of each list of classes that a module may write: a tuple, a list, a set, the
    arguments of a call, a sum of tuples, and the classes of all the handlers of one `try`."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Tuple | ast.List | ast.Set):
            yield node.lineno, node.elts
        elif isinstance(node, ast.Call):
            yield node.lineno, node.args
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            parts, stack = [], [node]
            while stack:
                part = stack.pop()
                if isinstance(part, ast.BinOp) and isinstance(part.op, ast.Add):
                    stack += [part.left, part.right]
                elif isinstance(part, ast.Tuple | ast.List):
                    parts += part.elts
            yield node.lineno, parts
        elif isinstance(node, ast.Try | ast.TryStar):
            types = [handler.type for handler in node.handlers if handler.type is not None]
            parts = [
                each for kind in types for each in (kind.elts if isinstance(kind, ast.Tuple) else [kind])
            ]
            if types:
                yield types[0].lineno, parts


def _resolved(node, scope):
    """The value that a name or an attribute has in a module (`scope`, its globals), or None."""
    if isinstance(node, ast.Name):
        return scope[node.id] if node.id in scope else getattr(builtins, node.id, None)
    if isinstance(node, ast.Attribute):
        base = _resolved(node.value, scope)
        return getattr(base, node.attr, None) if base is not None else None
    return None


def _listed(tree, scope):
    """The lines of the lists of a module that name by hand classes that take each of the errors of
    `failures.UNREAD` (a class takes an error that is it or derives from it): `(TypeError, ValueError,
    ArithmeticError, LookupError)` takes an `ExpressionError` too, which is a `ValueError`. A starred
    list (`*UNREAD`) is no hand-written name; `Exception` and `BaseException` take everything and list
    nothing."""
    found = set()
    for line, elements in _listings(tree):
        named = [_resolved(each, scope) for each in elements if not isinstance(each, ast.Starred)]
        named = [
            each
            for each in named
            if isinstance(each, type)
            and issubclass(each, BaseException)
            and each not in (Exception, BaseException)
        ]
        if all(any(issubclass(error, each) for each in named) for error in UNREAD):
            found.add(line)
    return sorted(found)


def test_the_errors_of_a_side_that_the_state_cannot_read_are_listed_once():
    found = _where((path, _listed(tree, scope)) for path, tree, scope in _engine())
    home = str(FAILURES.relative_to(ROOT))
    assert set(found) == {home} and len(found[home]) == 1


def test_the_reader_of_the_lists_sees_a_list_in_a_handler():
    text = (
        'from napkin.core.errors import ExpressionError\n'
        'A = (ExpressionError, TypeError, ValueError, ArithmeticError, LookupError)\n'
        'try:\n    pass\n'
        'except (LookupError, ExpressionError, TypeError, ValueError, ArithmeticError):\n    pass\n'
        'B = (ExpressionError, TypeError)\n'
        'C = (ExpressionError, TypeError, ValueError, ArithmeticError, LookupError, SimulationError)\n'
    )
    tree = ast.parse(text)
    assert _listed(tree, _scope_of(tree)) == [2, 5, 8]


# Each text lists the errors of `failures.UNREAD` by hand in a spelling of its own.
LIST_SPELLINGS = {
    'four names that take all five': 'try:\n    pass\nexcept (TypeError, ValueError, ArithmeticError, LookupError):\n'
    '    pass\n',
    'a sixth name': 'from napkin.core.errors import ExpressionError\n'
    'try:\n    pass\n'
    'except (ExpressionError, TypeError, ValueError, ArithmeticError, LookupError, OverflowError):\n    pass\n',
    'a dotted name': 'from napkin.core import errors\n'
    'try:\n    pass\n'
    'except (errors.ExpressionError, TypeError, ValueError, ArithmeticError, LookupError):\n    pass\n',
    'the arguments of a call': 'from contextlib import suppress\nfrom napkin.core.errors import ExpressionError\n'
    'with suppress(ExpressionError, TypeError, ValueError, ArithmeticError, LookupError):\n    pass\n',
    'two handlers': 'from napkin.core.errors import ExpressionError\n'
    'try:\n    pass\nexcept ExpressionError:\n    pass\n'
    'except (TypeError, ValueError, ArithmeticError, LookupError):\n    pass\n',
    'a sum of tuples': 'from napkin.core.errors import ExpressionError\n'
    'A = (ExpressionError, TypeError) + (ValueError, ArithmeticError, LookupError)\n',
    'a list with a recursion': 'from napkin.core.errors import ExpressionError\n'
    '_UNPROVED = (ExpressionError, ArithmeticError, LookupError, TypeError, ValueError, RecursionError)\n',
}


def test_the_reader_of_the_lists_sees_each_spelling_of_the_list():
    found = {}
    for name, text in LIST_SPELLINGS.items():
        tree = ast.parse(text)
        found[name] = _listed(tree, _scope_of(tree))
    assert [name for name, lines in found.items() if not lines] == []
    tree = ast.parse(
        'from napkin.engine import failures\nfrom napkin.engine.failures import UNREAD, SimulationError\n'
        'A = (*UNREAD, SimulationError)\nB = (*failures.UNREAD, RecursionError)\n'
        'try:\n    pass\nexcept (ArithmeticError, LookupError):\n    pass\nexcept Exception:\n    pass\n'
    )
    assert _listed(tree, _scope_of(tree)) == []


# The functions of the engine that read the boolean form of a condition (`_forms`), each with what it
# does with it. `reads.decided` answers a condition at a state, through its terms up to the one that
# decides; each other writes a condition again or reads its form for another end, and answers none. A
# new one goes in this list with its reason, or asks `reads.decided` for the answer.
FORMS = {
    'napkin/engine/timeline/reads.py::decided': 'the answer of a condition at a state: the one walk',
    'napkin/engine/continuous/integrate.py::branch_expression.chosen': (
        'writes an expression again with the choices that a branch takes'
    ),
    'napkin/engine/continuous/integrate.py::branch_expression.comparison': (
        "makes the 'and' of the comparisons of a branch"
    ),
    'napkin/engine/continuous/rate_guard.py::_bind.predicate': (
        'writes a condition again for its proof, each part that does not move as its constant'
    ),
    'napkin/engine/surfaces.py::Parts._read': 'keeps a condition whole where it appears in a part',
    'napkin/engine/surfaces.py::_rebuilt': 'writes a node again from its rebuilt parts',
    'napkin/engine/timeline/former.py::Former._handlers': "the table of the forms: 'and' and 'or' go to `_joined`",
    'napkin/engine/timeline/former.py::Former._all': 'the linear relations of `all(...)`, as a conjunction',
    'napkin/engine/timeline/former.py::Former._each': (
        'the linear relations of a conjunction for a solver; it refuses a disjunction of relations'
    ),
    'napkin/engine/timeline/plan.py::_renamed': 'writes an expression again under other names',
    'napkin/engine/timeline/plan.py::Plan._where': 'joins the tests of a where of a where in one conjunction',
    'napkin/engine/timeline/collections.py::resolved': (
        'joins the tests of the wheres of a keyed read of members that change in a run, bound to a member, '
        'in one conjunction'
    ),
    'napkin/engine/timeline/plan.py::Plan._ends.folded': 'writes the test of a where again with its ends folded',
    'napkin/engine/timeline/stocks.py::Stocks.amount.parts': (
        'the kind of a part of an amount: a condition is a literal or a number'
    ),
    'napkin/engine/timeline/triggers.py::Triggers._reachable': (
        'writes a prediction again without the held prefix of a short circuit'
    ),
}
# The texts by which a function names the boolean form: its operations, and the name of its class.
FORM_TEXTS = {'and', 'or', 'BoolOp'}


def _forms(tree, scope):
    """The qualified names of the innermost functions of a module that read the boolean form of a
    condition: that name the class `BoolOp` of `core.expr` by any name or attribute that resolves to it
    in the module (`scope`, its globals at run time: `nodes.BoolOp`, an import under another name), or
    that write the operation 'and' or 'or' or the name 'BoolOp' as a text (`node.op == 'or'`,
    `type(node).__name__`)."""
    found = set()

    def visit(node, where):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            where = f'{where}.{node.name}' if where else node.name
        if (isinstance(node, ast.Name | ast.Attribute) and _resolved(node, scope) is BoolOp) or (
            isinstance(node, ast.Constant) and node.value in FORM_TEXTS
        ):
            found.add(where)
        for child in ast.iter_child_nodes(node):
            visit(child, where)

    visit(tree, '')
    return found


def test_the_answer_of_a_condition_is_decided_in_one_function():
    found = {
        f'{path.relative_to(ROOT).as_posix()}::{where}'
        for path, tree, scope in _engine()
        for where in _forms(tree, scope)
    }
    assert sorted(found - set(FORMS)) == []
    assert sorted(set(FORMS) - found) == []  # a function that reads the form no more leaves the list


# Each text answers a condition through its boolean form a second time, in a spelling of its own.
WALK_SPELLINGS = {
    'no membership': 'from napkin.core import expr as nodes\n'
    'class Triggers:\n'
    '    def _holds(self, node, t):\n'
    '        if isinstance(node, nodes.BoolOp):\n'
    '            decides = node.op == "or"\n'
    '            for part in node.values:\n'
    '                if bool(self._holds(part, t)) == decides:\n'
    '                    return decides\n'
    '            return not decides\n'
    '        return self.side(node, t)\n',
    'the membership in a helper': 'from napkin.core import expr as nodes\n'
    'def truth(node, t):\n'
    '    if isinstance(node, nodes.BoolOp):\n'
    '        return any(truth(part, t) for part in node.values)\n'
    '    return _leaf(node, t)\n'
    'def _leaf(node, t):\n'
    '    return nodes.membership(node)\n',
    'the class under another name': 'from napkin.core.expr import BoolOp as Both\n'
    'def truth(node, read):\n'
    '    return any(map(read, node.values)) if isinstance(node, Both) else read(node)\n',
    'the operation as a text': 'def truth(node, read):\n'
    "    if getattr(node, 'op', None) in ('and', 'or'):\n"
    '        return all(map(read, node.values))\n'
    '    return read(node)\n',
    'a node made for a message': 'from napkin.core import expr as nodes\n'
    'def truth(node, read):\n'
    '    if isinstance(node, nodes.BoolOp):\n'
    '        for part in node.values:\n'
    '            if not read(part):\n'
    '                raise ValueError(nodes.boolean(node.op, [part]))\n'
    '        return True\n'
    '    return read(node)\n',
}


def test_the_reader_of_the_walks_sees_each_spelling_of_a_walk():
    found = {}
    for name, text in WALK_SPELLINGS.items():
        tree = ast.parse(text)
        found[name] = _forms(tree, _scope_of(tree)) - {''}
    assert [name for name, functions in found.items() if not functions] == []
    tree = ast.parse(
        'def outer(node):\n    def walk(part):\n        return part.op == "or"\n    return walk(node)\n'
    )
    assert _forms(tree, {}) == {'outer.walk'}


# ---- a name of a condition reads through its boolean formula at one place ---------------------------

# The one function that says through which formula a name of a condition reads: a value of the kind
# `FORMULA` that is yes or no (`.boolean`), unless an edit froze the name.
FORMULA_HOME = 'napkin/engine/timeline/plan.py::boolean_formula'


def _formula_tests(tree, scope):
    """The qualified names of the innermost functions of a module that test a value for a boolean formula
    by hand: in one test (the parts of a boolean `and`), or in a test and a test inside its branch, they
    compare the kind of a value with `plan.FORMULA` for equality (`==`, `is`, `in`; by any name or
    attribute that resolves to it, or its text 'formula') and read that the value is yes or no
    (`.boolean`, `getattr(value, 'boolean')`, not under a `not`; the function `core.expr.boolean`,
    which makes a node, is no read)."""
    from napkin.engine.timeline.plan import FORMULA

    def kind(node):
        for each in ast.walk(node):
            if isinstance(each, ast.Compare) and all(
                isinstance(op, ast.Eq | ast.Is | ast.In) for op in each.ops
            ):
                for side in (each.left, *each.comparators):
                    parts = side.elts if isinstance(side, ast.Tuple | ast.List | ast.Set) else [side]
                    if any(
                        (isinstance(part, ast.Name | ast.Attribute) and _resolved(part, scope) == FORMULA)
                        or (isinstance(part, ast.Constant) and part.value == FORMULA)
                        for part in parts
                    ):
                        return True
        return False

    def boolean(node):
        todo = [node]
        while todo:
            each = todo.pop()
            if isinstance(each, ast.UnaryOp) and isinstance(each.op, ast.Not):
                continue
            if isinstance(each, ast.Call):
                called = each.func
                if (
                    isinstance(called, ast.Name)
                    and called.id == 'getattr'
                    and len(each.args) > 1
                    and isinstance(each.args[1], ast.Constant)
                    and each.args[1].value == 'boolean'
                ):
                    return True
                todo.extend(each.args)
                todo.extend(keyword.value for keyword in each.keywords)
                todo.append(called.value if isinstance(called, ast.Attribute) else called)
                continue
            if isinstance(each, ast.Attribute) and each.attr == 'boolean':
                return True
            todo.extend(ast.iter_child_nodes(each))
        return False

    def inner(branch, test):
        return any(
            test(each.test)
            for part in branch
            for each in ast.walk(part)
            if isinstance(each, ast.If | ast.IfExp | ast.While)
        )

    found = set()
    for node, where, _, _ in _placed(tree):
        if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.And):
            if any(kind(value) for value in node.values) and any(boolean(value) for value in node.values):
                found.add(where)
        elif isinstance(node, ast.If | ast.IfExp | ast.While):
            branch = node.body if isinstance(node.body, list) else [node.body]
            if (kind(node.test) and inner(branch, boolean)) or (boolean(node.test) and inner(branch, kind)):
                found.add(where)
    return found


def test_a_name_of_a_condition_reads_through_its_boolean_formula_at_one_place():
    found = {
        f'{path.relative_to(ROOT).as_posix()}::{where}'
        for path, tree, scope in _engine()
        for where in _formula_tests(tree, scope)
    }
    assert sorted(found) == [FORMULA_HOME]


# Each text tests a name for its boolean formula again, in a spelling of its own.
FORMULA_SPELLINGS = {
    'a method': 'from napkin.engine.timeline.plan import FORMULA\n'
    'class Triggers:\n'
    '    def _atoms_of(self, node):\n'
    '        value = self.plan.values.get(node.name)\n'
    '        if value is not None and value.kind == FORMULA and value.boolean:\n'
    '            return value.node\n',
    'tests one inside another': 'from napkin.engine.timeline import plan as plans\n'
    'def formula(value, name, frozen):\n'
    '    if value.kind is plans.FORMULA:\n'
    '        if value.boolean and name not in frozen:\n'
    '            return value.node\n',
    'the kind under another name': 'from napkin.engine.timeline.plan import FORMULA as F\n'
    'def formula(value):\n'
    '    return value.node if value.kind in (F,) and value.boolean else None\n',
    'the kind as a text and a getattr': 'def formula(value):\n'
    "    if value.kind == 'formula' and getattr(value, 'boolean'):\n"
    '        return value.node\n',
    'a function inside a function': 'from napkin.engine.timeline.plan import FORMULA\n'
    'def near_ties(definition, frozen):\n'
    '    def formula(name):\n'
    '        value = definition(name)\n'
    '        return value.node if value.kind == FORMULA and value.boolean else None\n'
    '    return formula\n',
}


def test_the_reader_of_the_formulas_sees_each_spelling():
    found = {}
    for name, text in FORMULA_SPELLINGS.items():
        tree = ast.parse(text)
        found[name] = _formula_tests(tree, _text_scope(text))
    assert [name for name, functions in found.items() if not functions] == []
    assert found['a function inside a function'] == {'near_ties.formula'}
    other = (
        'from napkin.core import expr as nodes\n'
        'from napkin.engine.timeline.plan import FORMULA, STATE\n'
        'def requested(value):\n'
        '    return value.kind == FORMULA\n'
        'def held(value):\n'
        '    return value.kind == STATE and not value.boolean\n'
        'def joined(value, parts):\n'
        '    return nodes.boolean("and", parts) if value.kind == FORMULA else None\n'
        # A record of a formula of numbers, and the evaluation of a value of any kind.
        'def fitted(value, first):\n'
        '    discrete = value.boolean or isinstance(first, bool)\n'
        '    return value.kind == FORMULA and value.node is not None and not discrete\n'
        'def evaluated(value, found):\n'
        '    if value.kind != FORMULA:\n'
        '        return None\n'
        '    return bool(found) if value.boolean else float(found)\n'
    )
    assert _formula_tests(ast.parse(other), _text_scope(other)) == set()


def _methods():
    """The names that the plan gives the methods of a connected set (`plan.METHODS`)."""
    for node in ast.parse(PLAN.read_text(encoding='utf-8')).body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Name) and node.value.id == 'METHODS':
            return {name.id for name in node.targets[0].elts}
    raise AssertionError('the plan names its methods in one assignment from METHODS')


def _method_names():
    """The names of plan.py whose value is a method or a tuple of methods: `COMPONENT`, `SOLVED`, ..."""
    from napkin.engine.timeline import plan

    def method(value):
        return isinstance(value, str) and value in METHODS

    return {
        name
        for name, value in vars(plan).items()
        if name.isupper()
        and (method(value) or (isinstance(value, tuple) and value and all(map(method, value))))
    }


# The functions outside plan.py that name a method, each with its reason; a class of a method names its
# own (`method = SPARSE`) with no entry. A new one goes in this list with its reason, or asks
# `plan.method_of` and `ways.moves`.
METHOD_USES = {
    'napkin/engine/field.py::_waiting': 'the sets of a declared solver, which settle after the setup',
    'napkin/engine/field.py::Field.__init__': 'a set of a declared solver whose problem moves is refused',
    'napkin/engine/timeline/__init__.py::methods_for': 'a method of a declared solver runs the sets of one',
    'napkin/engine/timeline/ways.py::Ways.build': 'the instance that each method of a set makes',
    'napkin/engine/timeline/ways.py::Ways.integration': 'the sets that integrate with a declared solver',
}
# The reads of an attribute `moves` on another object than `self`, outside plan.py and ways.py, by
# (module, function, the object): the flag of a connected set is read by `plan.method_of` and
# `ways.moves` only. A new one goes in this list with its reason.
INSTANCE_MOVES = 'an instance of a way says whether it moves (`Way.moves`)'
TRANSFERS = 'the transfers of a transaction (`Tx.moves`), another attribute of that name'
MOVES_READERS = {
    ('napkin/engine/field.py', 'Field.__init__', 'instance'): INSTANCE_MOVES,
    ('napkin/engine/timeline/saved.py', '_restore_ways', 'instance'): INSTANCE_MOVES,
    ('napkin/engine/timeline/saved.py', 'at_stop', 'live'): INSTANCE_MOVES,
    ('napkin/engine/timeline/saved.py', 'at_stop', 'way'): INSTANCE_MOVES,
    ('napkin/engine/timeline/triggers.py', 'Triggers._forms', 'instance'): INSTANCE_MOVES,
    ('napkin/engine/timeline/triggers.py', 'Triggers._linear', 'instance'): INSTANCE_MOVES,
    ('napkin/engine/timeline/moment.py', 'Moment._publish', 'tx'): TRANSFERS,
    ('napkin/engine/timeline/moment.py', 'Moment.move', 'tx'): TRANSFERS,
    ('napkin/engine/timeline/moment.py', 'Moment.moved', 'tx'): TRANSFERS,
}


def _pairs(target, value):
    """(name, value) of each name that an assignment binds, a tuple of names to a tuple of values."""
    if isinstance(target, ast.Name):
        yield target.id, value
    elif (
        isinstance(target, ast.Tuple) and isinstance(value, ast.Tuple) and len(target.elts) == len(value.elts)
    ):
        for each, part in zip(target.elts, value.elts, strict=True):
            yield from _pairs(each, part)


def _names_a_method(node, imported, names, scope, texts):
    """Whether a node names a method: a name that the module imports from plan.py (`imported`), an
    attribute of the plan module, or a text that is a method in a comparison or a key (`texts`)."""
    from napkin.engine.timeline import plan

    if isinstance(node, ast.Name):
        return isinstance(node.ctx, ast.Load) and node.id in imported
    if isinstance(node, ast.Attribute):
        return node.attr in names and _resolved(node.value, scope) is plan
    return isinstance(node, ast.Constant) and id(node) in texts and node.value in METHODS


def _method_reads(path, tree, scope, names):
    """What a module outside plan.py reads of the methods of the sets: (the uses of the names of the
    methods by function, the reads of `moves` as (function, object), the functions that join the way of
    a set with whether it moves).

    A use of a name of a method (`names`) is a name that the module imports from plan.py under any name,
    an attribute of the plan module (`plan.SPARSE`), and a text that is a method (`'sparse'`) in a
    comparison or as a key of a dict; the value of `method = ...` in a class (the class of a method says
    its own) is none. A read of `moves` is an attribute `moves`, or `getattr(x, 'moves')`, on another
    object than `self`. A join is a function that reads an attribute `way` and reads `moves` or calls
    `moves(...)`."""
    from napkin.engine.timeline import plan

    imported = {
        local
        for local, (source, name) in _Holders._imports(path, tree).items()
        if source == plan.__name__ and name in names
    }
    uses, reads, joins = set(), set(), set()
    own = {
        id(value)
        for kind in ast.walk(tree)
        if isinstance(kind, ast.ClassDef)
        for statement in kind.body
        if isinstance(statement, ast.Assign)
        for target in statement.targets
        for name, value in _pairs(target, statement.value)
        if name == 'method'
    }
    texts = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            texts |= {id(each) for each in ast.walk(node)}
        elif isinstance(node, ast.Dict):
            texts |= {id(each) for each in node.keys if each is not None}

    def visit(node, where, function):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            where = f'{where}.{node.name}' if where else node.name
            if not isinstance(node, ast.ClassDef):
                function = node
        if id(node) in own:
            return
        if _names_a_method(node, imported, names, scope, texts):
            uses.add(where)
        moves = None
        if isinstance(node, ast.Attribute) and node.attr == 'moves' and isinstance(node.ctx, ast.Load):
            moves = node.value
        elif (
            isinstance(node, ast.Call)
            and getattr(node.func, 'id', None) in ('getattr', 'hasattr')
            and len(node.args) > 1
            and isinstance(node.args[1], ast.Constant)
            and node.args[1].value == 'moves'
        ):
            moves = node.args[0]
        if moves is not None and not (isinstance(moves, ast.Name) and moves.id == 'self'):
            reads.add((where, ast.unparse(moves)))
        for child in ast.iter_child_nodes(node):
            visit(child, where, function)

    visit(tree, '', None)
    for function in ast.walk(tree):
        if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        attributes = {node.attr for node in ast.walk(function) if isinstance(node, ast.Attribute)}
        called = {
            getattr(node.func, 'id', getattr(node.func, 'attr', None))
            for node in ast.walk(function)
            if isinstance(node, ast.Call)
        }
        if 'way' in attributes and ('moves' in attributes or 'moves' in called):
            joins.add(function.name)
    return uses, reads, joins


def test_the_methods_that_move_are_listed_by_no_module():
    assert _methods() == {'FAMILY', 'LINES', 'COMPONENT', 'SPARSE', 'DECLARED', 'MOVING_DECLARED'}
    names = _method_names()
    assert names == _methods() | {'SOLVED', 'METHODS'}
    uses, reads, joins = set(), set(), set()
    for path, tree, scope in _engine():
        if path in (PLAN, WAYS):
            continue
        rel = path.relative_to(ROOT).as_posix()
        found = _method_reads(path, tree, scope, names)
        uses |= {f'{rel}::{where}' for where in found[0]}
        reads |= {(rel, *each) for each in found[1]}
        joins |= {f'{rel}::{where}' for where in found[2]}
    ways = ast.parse(WAYS.read_text(encoding='utf-8'))
    uses |= {
        f'{WAYS.relative_to(ROOT).as_posix()}::{where}'
        for where in _method_reads(WAYS, ways, vars(importlib.import_module(_module_of(WAYS))), names)[0]
    }
    assert sorted(uses ^ set(METHOD_USES)) == []
    assert sorted(reads ^ set(MOVES_READERS)) == []
    assert sorted(joins) == []


# Each text asks again whether a set moves, or lists methods, in a spelling of its own.
METHOD_SPELLINGS = {
    'comparisons in a chain': 'from napkin.engine.timeline.plan import COMPONENT, DECLARED, SPARSE\n'
    'def moving(connected):\n'
    '    return connected.way == COMPONENT or connected.way == SPARSE or connected.way == DECLARED\n',
    'a tuple at module level': 'from napkin.engine.timeline.plan import COMPONENT, SPARSE\n'
    'MOVING = (COMPONENT, SPARSE)\n',
    'a frozenset': 'from napkin.engine.timeline.plan import COMPONENT, SPARSE\n'
    'def moving(connected):\n    return connected.way in frozenset((COMPONENT, SPARSE))\n',
    'attributes of the plan': 'from napkin.engine.timeline import plan\n'
    'def moving(connected):\n    return connected.way in (plan.COMPONENT, plan.SPARSE)\n',
    'texts': "def moving(connected):\n    return connected.way in ('component', 'sparse')\n",
    'other names': 'from napkin.engine.timeline.plan import COMPONENT as CLOSED, SPARSE as STIFF\n'
    'def moving(connected):\n    return connected.way in (CLOSED, STIFF)\n',
    'a dict': 'from napkin.engine.timeline.plan import COMPONENT, SPARSE\n'
    'MOVES = {COMPONENT: True, SPARSE: True}\n',
    'a join in an if': 'def _moves(connected):\n'
    "    if connected.way == 'declared':\n        return connected.moves\n    return False\n",
    'a conditional expression': 'def _moves(connected, ways):\n'
    '    return connected.moves if connected.way == ways.DECLARED else ways.WAYS[connected.way].moves\n',
    'local names': 'def _moves(connected, declared):\n'
    '    way, flag = connected.way, connected.moves\n    return way == declared and flag\n',
    'the solver of a set': 'def _moves(connected):\n    return connected.solver is not None and connected.moves\n',
    'an unpacked set': 'def moving(ways, name):\n'
    '    connected, _ = ways.sets[ways.result_of[name]]\n    return connected.moves\n',
    'a loop over the sets': 'def moving(ways):\n'
    '    return [key for key, (connected, _) in ways.sets.items() if connected.moves]\n',
    'a join with the function': 'from napkin.engine.timeline.ways import moves\n'
    'def refused(connected, declared):\n    return moves(connected) and connected.way == declared\n',
}


def test_the_reader_of_the_methods_sees_each_spelling():
    names = _method_names()
    found = {}
    for name, text in METHOD_SPELLINGS.items():
        tree = ast.parse(text)
        path = ENGINE / 'timeline' / 'snippet.py'
        found[name] = any(_method_reads(path, tree, _scope_of(tree), names))
    assert [name for name, seen in found.items() if not seen] == []
    tree = ast.parse(
        'from napkin.engine.timeline.plan import SPARSE\n'
        'class Sparse:\n    method = SPARSE\n    def moving(self, instance):\n'
        '        return self.moves and instance.moves\n'
    )
    assert _method_reads(ENGINE / 'snippet.py', tree, _scope_of(tree), names) == (
        set(),
        {('Sparse.moving', 'instance')},
        set(),
    )


def _docstrings(tree):
    """The nodes of the docstrings of a module: they tell, and are no code."""
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                found.add(id(first.value))
    return found


def _placed(tree):
    """(node, where, the function that holds it, the class that holds it) of each node of a module:
    `where` is the qualified name of the innermost function or class that holds it (`Class.method`),
    or '' at the top of the module."""

    def visit(node, where, function, cls):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            where = f'{where}.{node.name}' if where else node.name
            if isinstance(node, ast.ClassDef):
                cls = node
            else:
                function = node
        yield node, where, function, cls
        for child in ast.iter_child_nodes(node):
            yield from visit(child, where, function, cls)

    yield from visit(tree, '', None, None)


def _unpacked(target, value):
    """(target, value) of each name, attribute or item that an assignment binds: an element of a tuple
    of targets takes its element of a tuple of values of the same length, else the whole value."""
    if isinstance(target, ast.Starred):
        target = target.value
    if isinstance(target, ast.Tuple | ast.List):
        parts = value.elts if isinstance(value, ast.Tuple | ast.List) else ()
        for k, each in enumerate(target.elts):
            yield from _unpacked(each, parts[k] if len(parts) == len(target.elts) else value)
    else:
        yield target, value


def _assignments(node):
    """(target, value) of each target that a statement or an expression assigns (`_unpacked`); an
    augmented assignment gives its target the statement itself, which computes."""
    if isinstance(node, ast.Assign):
        return [pair for target in node.targets for pair in _unpacked(target, node.value)]
    if isinstance(node, ast.AnnAssign | ast.NamedExpr) and node.value is not None:
        return list(_unpacked(node.target, node.value))
    if isinstance(node, ast.AugAssign):
        return [(node.target, node)]
    return []


def _bound(function):
    """{name: [value, ...]} of the values that the assignments of a function give each of its names."""
    found = {}
    for node in ast.walk(function) if function is not None else ():
        for target, value in _assignments(node):
            if isinstance(target, ast.Name):
                found.setdefault(target.id, []).append(value)
    return found


def _through(node, test, bound, seen=frozenset()):
    """Whether an expression holds a node that passes `test`, itself or in a value that a name in it is
    bound to in its function (`bound`)."""
    for each in ast.walk(node):
        if test(each):
            return True
        if (
            isinstance(each, ast.Name)
            and each.id not in seen
            and any(_through(value, test, bound, seen | {each.id}) for value in bound.get(each.id, ()))
        ):
            return True
    return False


def _reaching(bound, test):
    """The names of a function (`bound`, `_bound`) that are bound to a value that holds a node that
    passes `test`, itself or through another such name: what `_through` follows, found once for the
    function."""
    found, changed = set(), True
    while changed:
        changed = False
        for name, values in bound.items():
            if name not in found and any(
                test(each) or (isinstance(each, ast.Name) and each.id in found)
                for value in values
                for each in ast.walk(value)
            ):
                found.add(name)
                changed = True
    return found


def _holds(node, test, reaching):
    """Whether an expression holds a node that passes `test`, or a name of `reaching` (`_reaching`)."""
    return any(test(each) or (isinstance(each, ast.Name) and each.id in reaching) for each in ast.walk(node))


def _is(node, scope, value):
    """Whether a name or an attribute of a module (`scope`, its globals) is the object `value`."""
    return _resolved(node, scope) is value


def _found(rule, trees):
    """{(path, where): {what, ...}} of what a rule (`rule(tree, scope)`, which gives (line, where, what))
    finds in each module."""
    found = {}
    for path, tree, scope in trees:
        for _, where, what in rule(tree, scope):
            found.setdefault((str(path.relative_to(ROOT)), where), set()).add(what)
    return found


def _text_scope(text):
    """The globals of a text of a test, run as a module: it defines its names and imports, and does
    nothing more."""
    scope = {}
    exec(compile(text, '<text>', 'exec'), scope)
    return scope


def _spellings(rule, spellings):
    """The names of the texts of `spellings` ({name: text}) in which a rule finds nothing."""
    return [name for name, text in spellings.items() if not rule(ast.parse(text), _text_scope(text))]


# ---- a line of a store starts again at one place ------------------------------------------------------

# The heap functions that put an entry on a heap.
PUSHES = (heapq.heappush, heapq.heappushpop, heapq.heapreplace)
CROSSING = 'the time at which a segment of a continuous field reaches a bound, which ends it: no line'
# The functions of the engine that take a step of the restart of a line (`_restart_steps`), with the
# steps that each takes and why.
RESTARTS = {
    ('napkin/engine/timeline/held.py', 'HeldLines._restarted'): (
        {'start', 'reaches'},
        'the one restart of a line, for the lines and for a declared solver whose problem holds',
    ),
    ('napkin/engine/timeline/held.py', 'HeldLines._piece'): (
        {'piece'},
        'the piece of a line that starts again, which the recorder takes: for each held method',
    ),
    ('napkin/engine/timeline/held.py', 'HeldLines._contact'): (
        {'contact'},
        'the time at which a line that starts again reaches a bound: for each held method',
    ),
    ('napkin/engine/timeline/held.py', 'HeldLines._due'): (
        {'due'},
        'whether the run reaches the time of a contact, which is then due: for each held method',
    ),
    ('napkin/engine/timeline/lines.py', 'LineState.reaches'): (
        {'push'},
        'the step `reaches` itself: the entry of the line on the heap of the lines',
    ),
    ('napkin/engine/timeline/family.py', 'Family._start'): (
        {'push'},
        'a row of a family starts again: the first time at which a store of the row reaches its bound '
        'is due on the heap of the rows (`Family.due`), which `_RowLines` reads',
    ),
    ('napkin/engine/timeline/sparse.py', 'Sparse.finish'): (
        {'piece'},
        'the line of each kept store at the horizon where its set made no step: no line starts again',
    ),
    ('napkin/engine/continuous/kernels.py', 'affine_segment'): ({'contact'}, CROSSING),
    ('napkin/engine/continuous/kernels.py', 'compartment_solution'): ({'contact'}, CROSSING),
}


def _arity(method):
    """The number of the arguments of a method, `self` left out."""
    return len(inspect.signature(method).parameters) - 1


def _restart_steps(tree, scope):
    """(line, where, step) of each step of the restart of a line in a module (`HeldLines._restarted`):

    - 'start': the line starts again, a call `x.start(...)` with the arguments of `LineState.start`;
    - 'contact': the time at which the line reaches a bound, a call `x.contact(...)` with the arguments
      of `StockFaces.contact`;
    - 'reaches': that time is due (`LineState.reaches`), every attribute `reaches` in any context and
      every text 'reaches' (a method taken and called later, or asked for by its name);
    - 'push': an entry goes on a heap of due events by hand, a push (`heapq.heappush` under any name)
      onto an attribute `due`, or onto a name that is bound to one in its function;
    - 'due': whether the run reaches the time of a contact, a comparison with the end of the window of
      the horizon (`clock.reach(...horizon)`), itself or through a name that is bound to it;
    - 'piece': the recorder takes the piece of the line of a store, a call `x.add(...)` of four
      arguments whose first is a store (an item of `stores`) and whose last, the slope, is no number.

    `start` and `contact` are names that other objects have too (`Run.start`, a thread): their call is a
    step where it has the arguments of the step."""
    from napkin.engine.allocation import StockFaces
    from napkin.engine.timeline.lines import LineState

    arities = {'start': _arity(LineState.start), 'contact': _arity(StockFaces.contact)}
    told = _docstrings(tree)

    def due(each):
        return isinstance(each, ast.Attribute) and each.attr == 'due'

    def horizon(each):
        return (
            isinstance(each, ast.Call)
            and getattr(each.func, 'attr', None) == 'reach'
            and any(getattr(part, 'attr', None) == 'horizon' for arg in each.args for part in ast.walk(arg))
        )

    def store(each):
        return isinstance(each, ast.Subscript) and getattr(each.value, 'attr', None) == 'stores'

    bindings = {}
    found = []
    for node, where, function, _ in _placed(tree):
        step = None
        if id(function) not in bindings:
            bindings[id(function)] = _bound(function)
        if (isinstance(node, ast.Attribute) and node.attr == 'reaches') or (
            isinstance(node, ast.Constant) and node.value == 'reaches' and id(node) not in told
        ):
            step = 'reaches'
        elif isinstance(node, ast.Compare) and any(
            _through(each, horizon, bindings[id(function)]) for each in (node.left, *node.comparators)
        ):
            step = 'due'
        elif isinstance(node, ast.Call) and node.args:
            callee = node.func
            if isinstance(callee, ast.Attribute) and arities.get(callee.attr) == len(node.args) + len(
                node.keywords
            ):
                step = callee.attr
            elif (
                isinstance(callee, ast.Attribute)
                and callee.attr == 'add'
                and len(node.args) == 4
                and _through(node.args[0], store, bindings[id(function)])
                and not (isinstance(node.args[3], ast.Constant) and not isinstance(node.args[3].value, str))
            ):
                step = 'piece'
            elif (
                any(_is(callee, scope, push) for push in PUSHES)
                or getattr(callee, 'attr', getattr(callee, 'id', None)) in {push.__name__ for push in PUSHES}
            ) and _through(node.args[0], due, bindings[id(function)]):
                step = 'push'
        if step is not None:
            found.append((node.lineno, where, step))
    return found


def test_a_line_of_a_store_starts_again_at_one_place():
    """The restart of a line starts it, finds when it reaches a bound and makes that time due
    (`HeldLines._restarted`): no other function takes one of these steps, but the step itself, a row of
    a family, and a segment of a continuous field, which ends where it reaches a bound."""
    found = _found(_restart_steps, _engine())
    assert found == {key: steps for key, (steps, _) in RESTARTS.items()}


# Each text takes a step of the restart of a line in a spelling of its own.
RESTART_SPELLINGS = {
    'the method taken and called later': 'def f(self, s, reach):\n    due = self.lines.reaches\n'
    '    due(s, reach)\n',
    'the method by its name': "def f(self, s, reach):\n    getattr(self.lines, 'reaches')(s, reach)\n",
    'a push onto the heap of the lines': 'import heapq\n\n\ndef f(self, s, reach):\n'
    '    heapq.heappush(self.lines.due, (reach, s, 0))\n',
    'a push under another name onto a name of the heap': 'from heapq import heappush as push\n\n\n'
    'def f(self, s, reach):\n    lines = self.lines\n    due = lines.due\n    push(due, (reach, s, 0))\n',
    'a line started by hand': 'def f(self, s, value, t, slope):\n    lines = self.lines\n'
    '    lines.start(s, value, t, slope)\n',
    'a contact by hand': 'def f(self, s, value, t, slope):\n'
    '    return self.faces.contact(s, value, slope, t, self.stores[s])\n',
    # The steps that the restart of a row of a family wrote again before D9.
    'the horizon by hand': 'def f(self, reach):\n    return reach <= self.run.clock.reach(self.plan.horizon)\n',
    'the horizon through a name, turned over': 'def f(self, reach):\n'
    '    last = self.run.clock.reach(self.plan.horizon)\n    if not last < reach:\n        return reach\n',
    'the piece of a line by hand': 'def f(self, end, t):\n'
    '    self.recorder.add(self.stores[end], t, float(self.y[end]), float(self.slope[end]))\n',
    'the piece through a name': 'def f(self, end, t, rate):\n    name = self.stores[end]\n'
    '    self.run.recorder.add(name, t, self.y[end], -rate)\n',
}


def test_the_reader_of_the_restarts_sees_each_spelling():
    assert _spellings(_restart_steps, RESTART_SPELLINGS) == []
    text = (
        'import heapq\n\n\ndef f(self, run, thread, values):\n    run.start()\n    thread.start()\n'
        '    heapq.heappush(self.schedule, values)\n    return self.start + values.reaches_by\n'
        'def g(self, t, end):\n    if t <= self.run.clock.reach(t):\n        return self.limit\n'
        '    self.recorder.add(self.stores[end], t, float(self.y[end]), 0.0)\n'
        '    self.recorder.add(self.flows[end], t, 1.0, None)\n    self.seen.add(self.stores[end])\n'
    )
    assert _restart_steps(ast.parse(text), _text_scope(text)) == []


# ---- the operations that the methods that move share are called, not written again ----------------------

# The words of the stop of a segment that makes no progress (`MovingTransfers._failed`).
NO_PROGRESS_WORDS = 'the segment ends at its start'
# The words of the kink where a request on the clock meets a hard limit on the clock (`_turn`).
TURN_WORDS = 'a request that meets a hard limit on the clock'
# The one use of each operation (`_shared_sites`): its home.
SHARED_SITES = {
    ('napkin/engine/timeline/way.py', 'MovingTransfers._releases'): {'exits'},
    ('napkin/engine/timeline/way.py', 'MovingTransfers._clock_bounds'): {'flags'},
    ('napkin/engine/timeline/way.py', 'MovingTransfers._failed'): {'words'},
    ('napkin/engine/timeline/way.py', 'MovingTransfers._switch_signs'): {'layers'},
    ('napkin/engine/timeline/way.py', 'MovingTransfers._cases'): {'cases'},
    ('napkin/engine/timeline/way.py', 'MovingTransfers._book'): {'book'},
    ('napkin/engine/timeline/way.py', 'MovingTransfers._turn'): {'turn'},
    ('napkin/engine/timeline/way.py', 'MovingTransfers._drifted'): {'drift'},
    ('napkin/engine/timeline/way.py', 'MovingTransfers._record_pieces'): {'pieces'},
    # A declared solver integrates its legs with its stores: the part of its state past them.
    ('napkin/engine/timeline/declared.py', 'MovingDeclared._transfer_amount'): {'legs'},
    # `select_clocks` gives each leg the tests that it is given.
    ('napkin/engine/continuous/transfers.py', 'MovingAmounts.select_clocks'): {'clocks'},
}


@functools.cache
def _flag_names():
    """The attributes in which the classes of the methods that move hold the flags of their held
    stores: those that a `_held_flags` of the engine gives (`self.lower_flags`, ...)."""
    names = set()
    for _, tree in _sources():
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == '_held_flags':
                for each in ast.walk(node):
                    if isinstance(each, ast.Return) and each.value is not None:
                        names |= {
                            part.attr for part in ast.walk(each.value) if isinstance(part, ast.Attribute)
                        }
    return names


def _shared_sites(tree, scope, flags=None):
    """(line, where, what) of each use in a module of an operation that the methods that move share
    (`MovingTransfers`):

    - 'exits': the search of the exits from the bands of the held comparisons
      (`integrate.exits_of_held_comparisons`), under any name, or its name as a text;
    - 'clocks': a call of `select_clocks` or of `selection` whose arguments are not the tests of the
      held stores (`*self._clock_bounds()`), and `select_clocks` taken without a call;
    - 'flags': a test of a held store made from its flags in a class that has them (`_held_flags`):
      the attribute `__getitem__` of a flag (an attribute that a `_held_flags` gives, `flags`) or of a
      name that is bound to one or to `self._held_flags()`;
    - 'words': a text with the words of the stop of a segment that makes no progress
      (`NO_PROGRESS_WORDS`), in any case and spacing;
    - 'layers': a walk of the layers of the switches of a set (`integrate.switch_layers`): a loop or a
      comprehension over an attribute `switch_layers`, or over a name that is bound to one;
    - 'cases': the case of a contact from its two sides (`surfaces.case`), under any name, or its name
      as the text that `getattr` is given (a text 'case' is a word of other things too);
    - 'book': the amounts of a step or a segment booked (`Way.accept_amounts`): the attribute
      `accept_amounts` in any context, or its name as a text;
    - 'turn': a text with the words of the kink where a request on the clock meets a hard limit on the
      clock (`TURN_WORDS`), in any case and spacing;
    - 'drift': arithmetic with the rate of the stores at the present state (`drift()`), the line that a
      read after a moment (`Clock.apart`) follows;
    - 'pieces': the pieces of a step given to a recorder (`add_pieces`), in any context;
    - 'legs': the amounts of the legs read from a state that holds them after the stores: a slice from
      the count of the stores (`len` of `stores`, itself or through a name) to the end."""
    from napkin.engine import surfaces
    from napkin.engine.continuous import integrate

    flags = _flag_names() if flags is None else flags
    told = _docstrings(tree)
    called = {id(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
    asked = {
        id(node.args[1])
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == 'getattr'
        and len(node.args) > 1
    }

    def flag(each):
        if isinstance(each, ast.Attribute) and each.attr in flags:
            return isinstance(each.value, ast.Name) and each.value.id == 'self'
        return isinstance(each, ast.Call) and getattr(each.func, 'attr', None) == '_held_flags'

    def layers(each):
        return isinstance(each, ast.Attribute) and each.attr == 'switch_layers'

    def drift(each):
        return isinstance(each, ast.Call) and getattr(each.func, 'attr', None) == 'drift'

    def stores(each):
        return (
            isinstance(each, ast.Call)
            and isinstance(each.func, ast.Name)
            and each.func.id == 'len'
            and len(each.args) == 1
            and getattr(each.args[0], 'attr', getattr(each.args[0], 'id', None)) == 'stores'
        )

    def spaced(text):
        return ' '.join(text.lower().split())

    bindings, reaching = {}, {}
    found = []
    for node, where, function, cls in _placed(tree):
        what = None
        if id(function) not in bindings:
            bindings[id(function)] = _bound(function)
            reaching[id(function)] = {
                test: _reaching(bindings[id(function)], test) for test in (layers, drift, stores)
            }
        if isinstance(node, ast.Name | ast.Attribute) and (
            getattr(node, 'attr', getattr(node, 'id', None)) == 'exits_of_held_comparisons'
            or _is(node, scope, integrate.exits_of_held_comparisons)
        ):
            what = 'exits'
        elif isinstance(node, ast.Name | ast.Attribute) and _is(node, scope, surfaces.case):
            what = 'cases'
        elif isinstance(node, ast.Attribute) and node.attr in ('accept_amounts', 'add_pieces'):
            what = 'book' if node.attr == 'accept_amounts' else 'pieces'
        elif isinstance(node, ast.For | ast.AsyncFor | ast.comprehension) and _holds(
            node.iter, layers, reaching[id(function)][layers]
        ):
            what = 'layers'
        elif isinstance(node, ast.BinOp) and _holds(node, drift, reaching[id(function)][drift]):
            what = 'drift'
        elif (
            isinstance(node, ast.Slice)
            and node.lower is not None
            and node.upper is None
            and _holds(node.lower, stores, reaching[id(function)][stores])
        ):
            what = 'legs'
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in told:
            if node.value == 'exits_of_held_comparisons':
                what = 'exits'
            elif node.value in ('accept_amounts', 'add_pieces') or (
                node.value == 'case' and id(node) in asked
            ):
                what = {'case': 'cases', 'accept_amounts': 'book', 'add_pieces': 'pieces'}[node.value]
            elif NO_PROGRESS_WORDS in spaced(node.value):
                what = 'words'
            elif TURN_WORDS in spaced(node.value):
                what = 'turn'
        elif isinstance(node, ast.Call) and getattr(node.func, 'attr', None) in (
            'select_clocks',
            'selection',
        ):
            if [ast.unparse(each) for each in node.args] != ['*self._clock_bounds()'] or node.keywords:
                what = 'clocks'
        elif isinstance(node, ast.Attribute) and node.attr == 'select_clocks' and id(node) not in called:
            what = 'clocks'
        elif (
            isinstance(node, ast.Attribute)
            and node.attr == '__getitem__'
            and cls is not None
            and callable(getattr(scope.get(cls.name), '_held_flags', None))
        ):
            if id(function) not in bindings:
                bindings[id(function)] = _bound(function)
            if _through(node.value, flag, bindings[id(function)]):
                what = 'flags'
        if what is not None:
            found.append((getattr(node, 'lineno', None) or node.iter.lineno, where, what))
    return found


def test_the_operations_that_the_methods_that_move_share_are_called_not_written_again():
    """The classes of the methods that move share the operations of `MovingTransfers` by its methods
    (`tests/architecture/test_ways.py`); a copy of the body of one under another name, or inline, takes
    the same steps: those steps are taken at their home only."""
    flags = _flag_names()
    assert {'lower_flags', 'upper_flags'} <= flags
    found = _found(lambda tree, scope: _shared_sites(tree, scope, flags), _engine())
    assert found == SHARED_SITES


_MOVING = 'from napkin.engine.timeline.way import MovingTransfers\n\n\nclass Copy(MovingTransfers):\n'
# Each text writes again an operation that the methods that move share, in a spelling of its own: the
# first two are the copies of `_clock_bounds` that the sets and the solvers held before D1.
SHARED_SPELLINGS = {
    'the clocks of a set with its own flags': _MOVING + '    def step(self):\n'
    '        self.amounts.select_clocks(self.lower_flags.__getitem__, self.upper_flags.__getitem__)\n',
    'the clocks of a solver with its own flags': _MOVING + '    def step(self):\n'
    '        self.amounts.select_clocks(self.low.__getitem__, self.high.__getitem__)\n',
    'the tests made apart': _MOVING + '    def step(self):\n        lower, upper = self._held_flags()\n'
    '        tests = lower.__getitem__, upper.__getitem__\n        return tests\n',
    'a leg with tests of its own': _MOVING + '    def mode(self, leg):\n'
    '        lower, upper = self._held_flags()\n'
    '        return leg.selection(lambda k: lower[k], lambda k: upper[k])\n',
    'the clocks taken and called later': _MOVING + '    def step(self):\n'
    '        select = self.amounts.select_clocks\n        select(*self._clock_bounds())\n',
    'the search called again': 'from napkin.engine.continuous import integrate\n\n\n'
    'def ends(self, solution, start, end):\n'
    '    found = integrate.exits_of_held_comparisons(self.held_comparisons, self.factor, solution, start, end)\n'
    '    return list(found)\n',
    'the search under another name': 'from napkin.engine.continuous.integrate import exits_of_held_comparisons '
    'as exits\n\n\ndef ends(self, solution, start, end):\n'
    '    return list(exits(self.held_comparisons, self.factor, solution, start, end))\n',
    'the words of the stop again': "def stopped(why, said):\n    return f'{why}: the segment ends at its start, at {said}'\n",
    'the words in another case and spacing': "WORDS = 'The segment  ends at its start'\n",
    # The copies of the layers of the switches and of the case of a contact that Sparse and a moving
    # declared solver held before D9.
    'the layers walked again': _MOVING + '    def signs(self, t, y):\n        found = {}\n'
    '        for layer in self.switch_layers:\n            found.update(dict.fromkeys(layer, 0))\n'
    '        return found\n',
    'the layers through a name': _MOVING + '    def signs(self):\n        layers = self.switch_layers\n'
    '        return [pair for layer in layers for pair in layer]\n',
    'the case of a contact again': 'from napkin.engine.surfaces import case\n\n\ndef side(sides):\n'
    '    return case(*sides)\n',
    'the case under another name': 'from napkin.engine import surfaces as switches\n\n\ndef side(sides):\n'
    '    found = switches.case\n    return found(*sides)\n',
    'the case by its name': 'from napkin.engine import surfaces\n\n\ndef side(sides):\n'
    "    return getattr(surfaces, 'case')(*sides)\n",
    'the amounts booked again': _MOVING + '    def commit(self, start, end, amounts):\n'
    '        self.accept_amounts(start, end, amounts)\n',
    'the booking taken and called later': _MOVING + '    def commit(self, start, end, amounts):\n'
    '        book = self.accept_amounts\n        book(start, end, amounts)\n',
    'the words of the turn again': "def turn(at):\n    return at, 'A request that meets a hard limit on the clock', 'kink'\n",
    'the line of the drift again': _MOVING + '    def level(self, k, t):\n'
    '        return self.y[k] + (t - self.t) * self.drift()[k]\n',
    'the drift through a name': _MOVING + '    def level(self, k, t):\n        rates = self.drift()\n'
    '        return float(self.y[k] + rates[k] * (t - self.t))\n',
    'the pieces given again': _MOVING + '    def record(self, pieces, recorder):\n'
    '        for name, rows in pieces:\n            recorder.add_pieces(name, rows)\n',
    # The copy of the amounts of the legs of a declared solver that its pending reads held after S11.
    'the legs of a state again': _MOVING + '    def amounts(self, t):\n'
    '        return self._dense(self.pending.solution, t)[len(self.stores) :]\n',
    'the legs past a count through a name': _MOVING + '    def amounts(self, solution, t):\n'
    '        count = len(self.stores)\n        state = solution(t)\n        return state[count:]\n',
}


def test_the_reader_of_the_shared_operations_sees_each_spelling():
    assert _spellings(_shared_sites, SHARED_SPELLINGS) == []
    text = _MOVING + (
        '    def step(self, leg):\n        self.amounts.select_clocks(*self._clock_bounds())\n'
        '        self.selection = {}\n        order = sorted(self.stores, key=self.place.__getitem__)\n'
        "        return leg.selection(*self._clock_bounds()), order, 'the segment ends'\n"
        '    def sides(self, t, sides):\n        layers = self.switch_layers\n'
        '        found = self._switch_signs(t, sides, layers)\n        self._book(None, t, t)\n'
        "        rate = self.drift()\n        return found, rate, 'a request that meets a limit', self.case, 'case'\n"
        '    def held(self, y):\n        count = len(self.stores)\n'
        '        return y[: len(self.stores)], y[count : count + 1], self._transfer_amount(None, 0, 1)\n'
    )
    assert _shared_sites(ast.parse(text), _text_scope(text)) == []


# ---- what a failure is, and which a dense output is, is asked at one place -----------------------------

# The functions that ask a dense output which it is (`_asks`), each with why.
OUTPUT_ASKS = {
    ('napkin/engine/continuous/dense.py', 'is_step'): 'the one answer to whether an output is that of a step',
    ('napkin/engine/continuous/scipy_adapter.py', 'fast_reads'): (
        'it gives the exact output of a step of Radau the class of its fast reads (`type(...) is`): an '
        'output of another class keeps its own, also the output of a step that already has it'
    ),
}


@functools.cache
def _output_names():
    """The attributes that tell the dense output of a step of Radau from that of a step of no length
    (`dense.is_step`): those that one of the two has and the other has not, but the names that a class
    of napkin also gives its own objects (`value`, `order`), which ask nothing of an output. A solver
    gives the two: the output of its step, and that of a step of a state of no stores."""
    from scipy.integrate import Radau

    outputs = []
    for start in (np.ones(1), np.zeros(0)):
        solver = Radau(lambda t, y: -y, 0.0, start, 1.0)
        solver.step()
        outputs.append(solver.dense_output())
    step, still = outputs
    given = set()
    for text in _napkin().values():
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store):
                if isinstance(node.value, ast.Name) and node.value.id == 'self':
                    given.add(node.attr)
            elif isinstance(node, ast.ClassDef):
                for statement in node.body:
                    if isinstance(statement, ast.FunctionDef | ast.AsyncFunctionDef):
                        given.add(statement.name)
                    for target, _ in _assignments(statement):
                        if isinstance(target, ast.Name):
                            given.add(target.id)
    return (set(vars(step)) ^ set(vars(still))) - given


def _classes(node, scope):
    """The classes that a name, an attribute or a tuple, list or set of them is in a module."""
    parts = node.elts if isinstance(node, ast.Tuple | ast.List | ast.Set) else [node]
    return [value for each in parts if isinstance(value := _resolved(each, scope), type)]


def _guarded(node, scope):
    """The statements that run under a handler of `AttributeError` (a `try` that names it, or
    `contextlib.suppress(AttributeError)`): the body of the `try` or of the `with`, else none."""
    if isinstance(node, ast.Try | ast.TryStar):
        for handler in node.handlers:
            if handler.type is not None and AttributeError in _classes(handler.type, scope):
                return node.body
    if isinstance(node, ast.With | ast.AsyncWith):
        for item in node.items:
            call = item.context_expr
            if (
                isinstance(call, ast.Call)
                and _is(call.func, scope, contextlib.suppress)
                and any(AttributeError in _classes(each, scope) for each in call.args)
            ):
                return node.body
    return []


def _asks(tree, scope, names, base=None):
    """(line, where, 'asks') of each question of a module to an object about an attribute of `names`
    that it may not have: `hasattr` or `getattr` (under any name) with one of `names`, and a read of one
    under a handler of `AttributeError` (`_guarded`). With a class `base`, also each test of the class
    of an object against a class that derives from `base`: `isinstance`, `issubclass`, `type(x)` or
    `x.__class__` compared (`is`, `==`, `in`), and a class pattern of `match`."""
    found = []
    for node, where, _, _ in _placed(tree):
        asked = False
        if isinstance(node, ast.Call) and len(node.args) > 1:
            if _is(node.func, scope, hasattr) or _is(node.func, scope, getattr):
                asked = isinstance(node.args[1], ast.Constant) and node.args[1].value in names
            elif base is not None and (
                _is(node.func, scope, isinstance) or _is(node.func, scope, issubclass)
            ):
                asked = any(issubclass(each, base) for each in _classes(node.args[1], scope))
        elif guarded := _guarded(node, scope):
            asked = any(
                isinstance(each, ast.Attribute) and each.attr in names
                for statement in guarded
                for each in ast.walk(statement)
            )
        elif base is not None and isinstance(node, ast.Compare):
            sides = [node.left, *node.comparators]
            typed = any(
                (isinstance(side, ast.Call) and _is(side.func, scope, type) and len(side.args) == 1)
                or (isinstance(side, ast.Attribute) and side.attr == '__class__')
                for side in sides
            )
            asked = typed and any(issubclass(each, base) for side in sides for each in _classes(side, scope))
        elif base is not None and isinstance(node, ast.MatchClass):
            asked = any(issubclass(each, base) for each in _classes(node.cls, scope))
        if asked:
            found.append((node.lineno, where, 'asks'))
    return found


def _output_asks(tree, scope):
    from scipy.integrate import DenseOutput

    return _asks(tree, scope, _output_names(), DenseOutput)


def _kind_asks(tree, scope):
    return _asks(tree, scope, {'kind'})


def test_no_module_asks_an_error_for_a_kind_that_it_may_not_have():
    """The kind of a failure is `failures.kind_of`, and the failure of the budget is
    `failures.is_budget`."""
    assert _found(_kind_asks, _engine()) == {}


def test_one_function_asks_whether_a_dense_output_has_a_polynomial():
    assert {'Q', 'y_old'} <= _output_names() and not {'value', 'order'} & _output_names()
    assert set(_found(_output_asks, _engine())) == set(OUTPUT_ASKS)


# Each text asks a dense output which it is, in a spelling of its own.
OUTPUT_SPELLINGS = {
    'the polynomial under a try': 'def f(output):\n    try:\n        output.Q\n    except AttributeError:\n'
    '        return False\n    return True\n',
    'the polynomial under a suppress': 'from contextlib import suppress\n\n\ndef f(output):\n'
    '    with suppress(AttributeError):\n        return output.Q\n',
    'the class of a step of no length': 'from scipy.integrate._ivp.base import ConstantDenseOutput\n\n\n'
    'def f(output):\n    return isinstance(output, ConstantDenseOutput)\n',
    'the exact class of a step': 'from scipy.integrate._ivp.radau import RadauDenseOutput\n\n\n'
    'def f(output):\n    return type(output) is RadauDenseOutput\n',
    'the class by its attribute': 'from scipy.integrate._ivp.radau import RadauDenseOutput\n\n\n'
    'def f(output):\n    return output.__class__ in (RadauDenseOutput,)\n',
    'a class pattern': 'from scipy.integrate._ivp.radau import RadauDenseOutput\n\n\n'
    'def f(output):\n    match output:\n        case RadauDenseOutput():\n            return True\n',
    'another attribute of a step': "def f(output):\n    return hasattr(output, 'y_old')\n",
    'the probe under another name': 'from builtins import hasattr as has\n\n\ndef f(output):\n'
    "    return has(output, 'Q')\n",
}
# Each text asks an error for its kind, in a spelling of its own.
KIND_SPELLINGS = {
    'the kind by getattr': "def f(problem):\n    return getattr(problem, 'kind', None)\n",
    'the kind under a try': 'def f(problem):\n    try:\n        return problem.kind\n'
    '    except (AttributeError, KeyError):\n        return None\n',
    'the probe under another name': 'from builtins import getattr as attribute\n\n\ndef f(problem):\n'
    "    return attribute(problem, 'kind', None)\n",
}


def test_the_readers_of_the_questions_see_each_spelling():
    assert _spellings(_output_asks, OUTPUT_SPELLINGS) == []
    assert _spellings(_kind_asks, KIND_SPELLINGS) == []
    text = (
        'import numpy as np\n\n\ndef f(self, node, output, x):\n'
        "    if hasattr(output, 'order') or getattr(node, 'value', None) or isinstance(x, np.ndarray):\n"
        '        return output(1.0)\n    try:\n        return self.plan.values[x].kind\n'
        '    except KeyError:\n        return type(x) is float\n'
    )
    tree, scope = ast.parse(text), _text_scope(text)
    assert _output_asks(tree, scope) == [] and _kind_asks(tree, scope) == []


# ---- the budget of evaluations, and the failure of a spent budget -----------------------------------

# The functions that make a failure of the run with a kind that is no text (`_made_kinds`), each with
# why: each makes again a failure that it holds, of its kind.
CARRIED_KINDS = {
    (
        'napkin/engine/failures.py',
        'SimulationError.__reduce__',
    ): 'a failure goes through pickle with its kind',
    ('napkin/engine/timeline/saved.py', '_uncaptured'): (
        'it makes again a failure that a checkpoint saved (`_captured`), with the kind that it saved'
    ),
}


def _reads_of(tree, attribute):
    """(line, where, 'reads') of each read of an attribute `attribute` in a module: the attribute in any
    context, and its name as a text (`getattr(x, 'attribute')`, `attrgetter`), docstrings left out."""
    told = _docstrings(tree)
    return [
        (node.lineno, where, 'reads')
        for node, where, _, _ in _placed(tree)
        if (isinstance(node, ast.Attribute) and node.attr == attribute)
        or (isinstance(node, ast.Constant) and node.value == attribute and id(node) not in told)
    ]


def _computes(value, bound, seen=frozenset()):
    """Whether a value that an assignment gives is computed: no value that it carries (0 or None, a
    read of an attribute or an item, a name that is bound to one of these in its function, or one that
    it is not bound in: a parameter)."""
    if isinstance(value, ast.Constant):
        return value.value is not None and value.value != 0
    if isinstance(value, ast.Name):
        return value.id not in seen and any(
            _computes(each, bound, seen | {value.id}) for each in bound.get(value.id, ())
        )
    return not isinstance(value, ast.Attribute | ast.Subscript | ast.Starred)


def _counts(tree, scope):
    """(line, where, 'counts') of each count of evaluations in a module: a change of an attribute
    `evaluations` (an assignment, an augmented one, `setattr`) to a value that it computes
    (`_computes`). A value that it carries is no count: the count starts again (0), stops for a reader
    of the run (None), or is put back as it was."""
    bindings = {}
    found = []
    for node, where, function, _ in _placed(tree):
        pairs = [(target, value) for target, value in _assignments(node) if isinstance(target, ast.Attribute)]
        if isinstance(node, ast.Call) and _is(node.func, scope, setattr) and len(node.args) == 3:
            name = node.args[1]
            if isinstance(name, ast.Constant) and isinstance(name.value, str):
                pairs.append((ast.Attribute(node.args[0], name.value), node.args[2]))
        for target, value in pairs:
            if target.attr == 'evaluations':
                if id(function) not in bindings:
                    bindings[id(function)] = _bound(function)
                if _computes(value, bindings[id(function)]):
                    found.append((node.lineno, where, 'counts'))
    return found


def _texts(tree, wanted):
    """(line, where, 'names') of each string constant of a module that holds `wanted`, its docstrings
    left out."""
    told = _docstrings(tree)
    return [
        (node.lineno, where, 'names')
        for node, where, _, _ in _placed(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and wanted in node.value
        and id(node) not in told
    ]


def _handlers(tree):
    """{id(node): the names of the errors that the handlers around it take} of each node of a module."""
    found = {}
    for handler in ast.walk(tree):
        if isinstance(handler, ast.ExceptHandler) and handler.name:
            for statement in handler.body:
                for node in ast.walk(statement):
                    found.setdefault(id(node), set()).add(handler.name)
    return found


def _read_in_part(tree, scope):
    """(line, where, 'parts') of each read of a failure in part, by its words or by its kind: the words
    of an error that a handler takes (`str(e)`, `repr(e)`, `format(e)`, `e.args`, an f-string of `e`) or
    a kind of an error (`kind_of(...)`, `e.kind`) compared, searched or cut with a method of a text
    (`startswith`, `lower`, ...) or an item (`[...]`), itself or through a name that is bound to it.
    A kind compared whole (`==`, `in` a tuple of kinds) holds the whole text of a kind, which the rule of
    the texts reads; words carried into others (an argument, a part of an f-string or of a sum) read no
    part of them."""
    from napkin.engine import failures

    taken = _handlers(tree)
    parents = {id(child): node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}

    def error(node):
        return isinstance(node, ast.Name) and node.id in taken.get(id(node), ())

    def what(node):
        if isinstance(node, ast.Call) and _is(node.func, scope, failures.kind_of):
            return 'kind'
        if isinstance(node, ast.Attribute) and error(node.value):
            return {'kind': 'kind', 'args': 'words'}.get(node.attr)
        if (
            isinstance(node, ast.Call)
            and len(node.args) == 1
            and error(node.args[0])
            and any(_is(node.func, scope, each) for each in (str, repr, format))
        ):
            return 'words'
        if isinstance(node, ast.JoinedStr) and any(
            isinstance(part, ast.FormattedValue) and error(part.value) for part in node.values
        ):
            return 'words'
        return None

    def in_part(node, kind):
        parent = parents.get(id(node))
        if isinstance(parent, ast.Attribute | ast.Subscript) and parent.value is node:
            return not (kind == 'words' and isinstance(parent, ast.Subscript)) or in_part(parent, kind)
        if isinstance(parent, ast.Compare):
            if kind == 'words':
                return True
            sides = [parent.left, *parent.comparators]
            for k, op in enumerate(parent.ops):
                pair = (sides[k], sides[k + 1])
                if node not in pair:
                    continue
                other = pair[1] if pair[0] is node else pair[0]
                if not isinstance(op, ast.Eq | ast.NotEq | ast.In | ast.NotIn | ast.Is | ast.IsNot):
                    return True
                if isinstance(op, ast.In | ast.NotIn) and isinstance(other, ast.Constant):
                    return True
        return False

    found = []
    for node, where, function, _ in _placed(tree):
        kind = what(node)
        if kind is None:
            continue
        parts = in_part(node, kind)
        parent = parents.get(id(node))
        names = [
            target.id
            for target, value in _assignments(parent)
            if value is node and isinstance(target, ast.Name)
        ]
        if names and function is not None:
            parts = parts or any(
                in_part(each, kind)
                for each in ast.walk(function)
                if isinstance(each, ast.Name) and each.id in names and isinstance(each.ctx, ast.Load)
            )
        if parts:
            found.append((node.lineno, where, 'parts'))
    return found


def _made_kinds(tree, scope):
    """(line, where, 'makes') of each failure of the run that a module makes (`SimulationError`, a class
    that derives from it, or a `functools.partial` of one) with a kind that is no text: a kind that is
    neither a text of a kind nor the kind of an error that a handler around it takes (`kind_of(e)`,
    `e.kind`), which it makes again."""
    from napkin.engine import failures

    taken = _handlers(tree)

    def failure(node):
        value = _resolved(node, scope)
        return isinstance(value, type) and issubclass(value, failures.SimulationError)

    def carried(value):
        if isinstance(value, ast.Constant):
            return isinstance(value.value, str)
        if isinstance(value, ast.Call) and _is(value.func, scope, failures.kind_of) and value.args:
            value = value.args[0]
        elif isinstance(value, ast.Attribute) and value.attr == 'kind':
            value = value.value
        return isinstance(value, ast.Name) and value.id in taken.get(id(value), ())

    found = []
    for node, where, _, _ in _placed(tree):
        if not isinstance(node, ast.Call):
            continue
        made = failure(node.func) or (
            _is(node.func, scope, functools.partial) and bool(node.args) and failure(node.args[0])
        )
        if made and any(
            keyword.arg in ('kind', None) and not carried(keyword.value) for keyword in node.keywords
        ):
            found.append((node.lineno, where, 'makes'))
    return found


def _budget(tree, scope):
    """What the rules of the budget find in a module: the counts of evaluations, the reads of the
    budget, the texts of the failure, its reads in part, and the failures made with a kind that is no
    text."""
    return (
        _counts(tree, scope)
        + _reads_of(tree, 'max_evaluations')
        + _texts(tree, BUDGET_KIND)
        + _texts(tree, BUDGET_WORDS)
        + _read_in_part(tree, scope)
        + _made_kinds(tree, scope)
    )


def test_the_budget_of_evaluations_is_counted_at_one_place():
    """One function counts the evaluations of the rates against the budget of the run, and reads the
    budget (`MovingTransfers._spend`)."""
    spend = {(WAY.relative_to(ROOT).as_posix(), 'MovingTransfers._spend')}
    assert set(_found(_counts, _engine())) == spend
    assert set(_found(lambda tree, scope: _reads_of(tree, 'max_evaluations'), _engine())) == spend


def test_the_failure_of_a_spent_budget_has_one_home():
    """The failure of a spent budget is made at one place (`failures.budget_spent`), and one function
    says whether a failure is that one (`failures.is_budget`): the name of its kind and its words are in
    `failures.py` and in no other module, no other module reads a failure by a part of its words or of its
    kind, and a failure made with a kind that is no text makes again one that it holds."""
    kinds = _where((path, _texts(tree, BUDGET_KIND)) for path, tree in _sources())
    words = _where((path, _texts(tree, BUDGET_WORDS)) for path, tree in _sources())
    home = str(FAILURES.relative_to(ROOT))
    assert set(kinds) == {home}
    assert set(words) == {home} and len(words[home]) == 1
    assert _found(_read_in_part, _engine()) == {}
    assert set(_found(_made_kinds, _engine())) == set(CARRIED_KINDS)


# Each text counts the evaluations, reads the budget, or reads or makes the failure of a spent budget, in
# a spelling of its own.
BUDGET_SPELLINGS = {
    'a second count': 'def f(self, count):\n    self.evaluations += count\n',
    'a count by assignment': 'def f(self, count):\n    self.evaluations = self.evaluations + count\n',
    'a count through a name': 'def f(self, count):\n    spent = self.evaluations\n    spent += count\n'
    '    self.evaluations = spent\n',
    'a count by setattr': "def f(self):\n    setattr(self, 'evaluations', self.evaluations + 1)\n",
    'the budget by its name': "def f(self):\n    return getattr(self.plan.numerics, 'max_evaluations')\n",
    'the words in part': 'def f(run):\n    try:\n        run()\n    except RuntimeError as problem:\n'
    "        return 'exceeded' in str(problem)\n",
    'the words by their start': 'def f(run):\n    try:\n        run()\n    except RuntimeError as problem:\n'
    "        words = str(problem)\n        return words.startswith('Numerical')\n",
    'the words of its arguments': 'def f(run):\n    try:\n        run()\n    except RuntimeError as problem:\n'
    "        return problem.args[0].endswith('exceeded')\n",
    'the words of an f-string': 'def f(run):\n    try:\n        run()\n    except RuntimeError as problem:\n'
    "        return f'{problem}'.lower().count('budget')\n",
    'the kind in part': 'from napkin.engine.failures import kind_of\n\n\ndef f(problem):\n'
    "    return 'budget' in kind_of(problem)\n",
    'the kind by its start': 'def f(run):\n    try:\n        run()\n    except RuntimeError as problem:\n'
    "        return problem.kind.startswith('evaluation_b')\n",
    'the kind cut': 'from napkin.engine import failures\n\n\ndef f(problem):\n'
    "    return failures.kind_of(problem)[-6:] == 'budget'\n",
    'a kind kept apart': 'from napkin.engine.failures import SimulationError\n\n'
    "SPENT = 'evaluation' + '_budget'\n\n\ndef f():\n    return SimulationError('no evaluations left', kind=SPENT)\n",
    'a kind of parts': 'from napkin.engine import failures\n\n\ndef f():\n'
    "    return failures.SimulationError('spent', kind='_'.join(('evaluation', 'budget')))\n",
    'a kind given as a mapping': 'from napkin.engine.failures import SimulationError\n\n\ndef f(given):\n'
    "    return SimulationError('spent', **given)\n",
}


def test_the_readers_of_the_budget_see_each_spelling():
    assert _spellings(_budget, BUDGET_SPELLINGS) == []
    text = (
        'from napkin.engine.failures import SimulationError, kind_of\n\n\n'
        'def f(self, run):\n    spent, unpaid = self.evaluations, self.unpaid\n'
        '    self.evaluations = self.unpaid = None\n    try:\n        run()\n'
        '    except SimulationError as failure:\n'
        "        if kind_of(failure) in ('evaluation', 'outside') or failure.kind == 'internal':\n"
        "            raise SimulationError(f'{failure} at a stage', kind=failure.kind) from None\n"
        "        return str(failure) + ': stopped', SimulationError(str(failure), kind=kind_of(failure))\n"
        '    finally:\n        self.evaluations, self.unpaid = spent, unpaid\n    self.evaluations = 0\n'
    )
    assert _budget(ast.parse(text), _text_scope(text)) == []
