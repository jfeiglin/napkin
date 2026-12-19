"""What a read of an instance of the ways gives changes only where its course grows (`Way.course`).

A prediction keeps the course of each set that it read (`Way.course_of`), and holds while each course
holds (`Triggers.forecasts`). So each function of a method that changes what a read of an instance
gives for a time at or after its own time, or the next event of a set (`Way.peek_of`), grows the
course of the sets that it reaches (`Way.next_course`). Which sets a function names is not a thing
that a scan of the source finds: the checked run (`failures.FAST_PATHS_CHECKED`) makes each kept
prediction again and compares, and `tests/engine/test_sets_of_one_instance.py` changes one set of an
instance and keeps the predictions on the others. The reads of an instance are the operations
through which the run and its predictions read it (`READS`); the state of these reads is each
attribute of the instance that they read, through the methods of its class that they call.

The test finds, for each class of a method (`ways.WAYS`) and each function that its instances run
(the first definition of each name through the classes that it inherits), the writes of that state:
an attribute assigned or deleted, a call that changes its container (`test_state.CHANGES`,
`CHANGING`), and a call of a method that changes an object of the timeline (`_changing_methods`:
`self.lines.start(...)` changes the lines). Each function that writes it:

- grows the course, itself or through a method of its class that it calls; or
- is called, in its class, only by functions that grow the course or by functions of this list; or
- puts back what it changed before it returns, so that no read sees it (`UNDONE`): a trial, the
  rates at a state of a reader, a restore; or
- writes only what an evaluation keeps for itself or for the next read at the same time
  (`SCRATCH`), which gives no other value.

A function that grows the course on one of its paths counts as one that grows it: the checked run
(`failures.FAST_PATHS_CHECKED`) makes each kept prediction again and compares, and finds a path that
changes an answer and keeps the course (`tests/engine/test_kept_predictions.py`). The constructor
and the helpers called only during construction make the first state, at course 0.

A run also does not grow the course where it reads or restores: a restored instance has the course
that it had, and a stop and a look ahead change no course (`test_reads_and_a_restore_keep_the_course`).
"""

import ast
import inspect
import textwrap
from dataclasses import replace
from pathlib import Path

import pytest

from napkin.engine.timeline import Plan, Run, dumps, loads
from napkin.engine.timeline.plan import COMPONENT, LINES, MOVING_DECLARED, SPARSE
from napkin.engine.timeline.ways import WAYS
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint, Checkpoint
from tests.architecture.test_state import CHANGES, CHANGING, _targets

ROOT = Path(__file__).resolve().parents[2]
TIMELINE = ROOT / 'napkin' / 'engine' / 'timeline'
# The operations through which the run and its predictions read an instance for a time at or after
# its own (`Ways.value`, `Ways.rate`, `Ways.linear`, `Ways.held_rate`, `Triggers`), and the next event
# of a set (`Triggers._kept_window`).
READS = (
    'level_at',
    'rate_at',
    'linear',
    'peek',
    'peek_of',
    'motion',
    'breaks',
    'contacts_at',
    'kink_at',
    'incoming_level',
    'timing_events',
    'held_rates',
)
MOVING = (COMPONENT, SPARSE)  # the methods of the sparse integrator
# Functions that put back what they changed before they return: the methods whose instances run
# them, and why.
UNDONE = {
    '_restore': (MOVING, 'it puts back the state of a trial (`_snapshot`), its course too'),
    'lookahead': (MOVING, 'its trial steps end with `_restore`'),
    'rates': (MOVING, 'the rates at a state for a reader: it puts back what it changed (`finally`)'),
    'restored': ((*MOVING, MOVING_DECLARED), 'a restore: it makes again what the saved state gives'),
    'kept.setter': (
        (*MOVING, MOVING_DECLARED),
        'the rest of a step or of a segment that a moment keeps, from its data: the same step or segment',
    ),
}
# What an evaluation keeps for itself or for the next read at the same time, so that no read gives
# another value for it: the methods whose instances hold it, and why.
SCRATCH = {
    '_dense_read': ((*MOVING, MOVING_DECLARED), 'the state that the dense output gave at the last time read'),
    '_drift': (MOVING, 'the drift of the step at the last time read, made from the step'),
    'answered': (MOVING, 'the answers of the last evaluation of the field'),
    'below': (MOVING, 'whether a request was below zero in the last evaluation'),
    'evaluations': (MOVING, 'the count of the evaluations, for the budget of the run'),
    'given': (MOVING, 'what the last evaluation gave each flow'),
    'last_carried': (MOVING, 'what the last evaluation carried'),
    'last_rates': (MOVING, 'the rates of the last evaluation'),
    'netted': (MOVING, 'the nets of the last evaluation'),
    '_rates_read': (MOVING, 'the last answer of the network to a read, by its time, state and decision'),
    'sharing_notes': (MOVING, 'the notes of the sharing of the last evaluation'),
    'slopes': (MOVING, 'the slopes of the last evaluation'),
    'unpaid': (MOVING, 'the evaluations of a decision that its step has not paid for yet'),
    'recorder': (MOVING, 'the record of the run: what was, before the time of the instance'),
    'former': ((MOVING_DECLARED,), 'the problem of the last evaluation and its answer (`Former`)'),
    'trial': ((MOVING_DECLARED,), 'the answer at the last trial state of a step'),
    'prefix': ((MOVING_DECLARED,), 'the answer at the end of the accepted part of a segment'),
}
# The objects of the timeline whose methods a way calls on an attribute of its own: a method of one
# of their classes that writes its instance changes the attribute that holds it.
HELPERS = ('held.py', 'lines.py', 'family.py', 'former.py', 'region.py', 'way.py', 'sparse.py', 'declared.py')


def _self_attribute(node):
    """The attribute of `self` at the root of an expression (`self.lines.slope[s]` -> 'lines')."""
    while isinstance(node, (ast.Attribute, ast.Subscript, ast.Call, ast.Starred)):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == 'self':
            return node.attr
        node = node.func if isinstance(node, ast.Call) else node.value
    return None


def _writes(function, changing):
    """(line, attribute of self, what) of each write of a function: of an attribute of `self`, through
    any part of it."""
    found = []
    for node in ast.walk(function):
        for target in _targets(node):
            attribute = _self_attribute(target)
            if attribute is not None:
                found.append((node.lineno, attribute, ast.unparse(target)))
        if not isinstance(node, ast.Call):
            continue
        called = node.func
        if isinstance(called, ast.Attribute) and not isinstance(called.value, ast.Name):
            attribute = _self_attribute(called.value)
            if attribute is not None and called.attr in CHANGES | changing:
                found.append((node.lineno, attribute, ast.unparse(called)))
        name = called.attr if isinstance(called, ast.Attribute) else getattr(called, 'id', '')
        if name in CHANGING and node.args:
            attribute = _self_attribute(node.args[0])
            if attribute is not None:
                found.append((node.lineno, attribute, ast.unparse(called)))
    return found


def _memo(function):
    """Whether each write of a function is an entry of a table of its own, made at the first use of a
    key that it asks a table of for (`if key not in self.table`, `found = self.table.get(key)`)."""
    writes = [target for node in ast.walk(function) for target in _targets(node) if _self_attribute(target)]
    tables = {ast.unparse(target.value) for target in writes if isinstance(target, ast.Subscript)}
    asked = {
        ast.unparse(node.func.value)
        for node in ast.walk(function)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'get'
    } | {
        ast.unparse(node.comparators[0])
        for node in ast.walk(function)
        if isinstance(node, ast.Compare) and isinstance(node.ops[0], ast.NotIn)
    }
    return (
        bool(writes) and all(isinstance(target, ast.Subscript) for target in writes) and bool(tables & asked)
    )


def _changing_methods():
    """The names of the methods of the classes of the timeline that write their own instance, other
    than with an entry of a table that they keep (`_memo`)."""
    found = set()
    for name in HELPERS:
        tree = ast.parse((TIMELINE / name).read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                for child in node.body:
                    if (
                        isinstance(child, ast.FunctionDef)
                        and child.name != '__init__'
                        and _writes(child, frozenset())
                        and not _memo(child)
                    ):
                        found.add(child.name)
    return frozenset(found)


def _key(function):
    """The name of a function, and of a property's setter (`kept.setter`)."""
    for decorator in function.decorator_list:
        if isinstance(decorator, ast.Attribute) and decorator.attr == 'setter':
            return f'{function.name}.setter'
    return function.name


def _functions(cls):
    """{name: (the class that defines it, its node)}: the first definition of each function of the
    instances of `cls` through the classes that it inherits. Include base constructors too,
    since a subclass can delegate initialization to them."""
    found = {}
    for klass in cls.__mro__[:-1]:
        try:
            source = textwrap.dedent(inspect.getsource(klass))
        except (OSError, TypeError):
            continue
        (node,) = ast.parse(source).body
        for child in node.body:
            if isinstance(child, ast.FunctionDef):
                key = _key(child)
                if key == '__init__':
                    key = f'__init__.{klass.__name__}'
                found.setdefault(key, (klass.__name__, child))
    return found


def _calls(function, names):
    """The functions of `names` that a function calls on `self` or `super()`, or reads as a property."""
    found = set()
    for node in ast.walk(function):
        if not isinstance(node, ast.Attribute) or node.attr not in names:
            continue
        on = node.value
        if (isinstance(on, ast.Name) and on.id == 'self') or (
            isinstance(on, ast.Call) and isinstance(on.func, ast.Name) and on.func.id == 'super'
        ):
            found.add(node.attr)
    return found


def _initializers(trees, owners):
    """Accept a private helper only if *every* reference is a direct self call in the
    initialization chain. Any other use, including an escaped bound method or a lookup by
    name, may run after construction. Scan other classes and modules for those uses too."""
    uses = {}
    for tree in trees:
        direct = {
            statement.value.func: method.name
            for cls in tree.body
            if isinstance(cls, ast.ClassDef) and cls.name in owners
            for method in cls.body
            if isinstance(method, ast.FunctionDef)
            for statement in method.body
            if isinstance(statement, ast.Expr)
            and isinstance(statement.value, ast.Call)
            and isinstance(statement.value.func, ast.Attribute)
            and isinstance(statement.value.func.value, ast.Name)
            and statement.value.func.value.id == 'self'
        }
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr.startswith('_'):
                uses.setdefault(node.attr, set()).add(direct.get(node))
            elif isinstance(node, ast.Name) and node.id.startswith('_'):
                uses.setdefault(node.id, set()).add(None)  # a class alias, e.g. reset = _initial
            elif (
                isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.startswith('_')
            ):
                uses.setdefault(node.value, set()).add(None)
    initial = {'__init__'}
    while more := {name for name, callers in uses.items() if callers <= initial} - initial:
        initial.update(more)
    return initial - {'__init__'}


def unguarded(functions, reads, changing, undone=frozenset(), scratch=frozenset(), initial=frozenset()):
    """{name: the writes} of each function of `functions` ({name: (class name, node)}) that writes the
    state of `reads` and neither grows the course nor is excused (see the module): `undone` names
    the functions that put back what they change, `scratch` the attributes that an evaluation keeps
    for itself."""
    names = {key.partition('.')[0] for key in functions}
    calls = {key: _calls(node, names) for key, (_, node) in functions.items()}
    # The state of the reads: what they read, through the functions of the class that they call.
    read, todo = set(), [name for name in reads if name in functions]
    while todo:
        name = todo.pop()
        if name not in read:
            read.add(name)
            todo.extend(calls[name] & functions.keys())
    state = {
        node.attr
        for name in read
        for node in ast.walk(functions[name][1])
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == 'self'
    } - names
    state |= {name for name in reads if name not in functions}  # an attribute that a read takes
    # The functions that grow the course, themselves or through one that they call.
    grows = {key for key in functions if 'next_course' in calls[key] or key == 'next_course'}
    grows |= {
        key
        for key, (_, node) in functions.items()
        if any(isinstance(each, ast.Attribute) and each.attr == 'next_course' for each in ast.walk(node))
    }
    changed = True
    while changed:
        before = len(grows)
        grows |= {key for key in functions if calls[key] & grows}
        changed = len(grows) != before
    constructors = {key for key in functions if key.partition('.')[0] == '__init__'}
    excused = grows | (functions.keys() & undone)
    callers = {}
    for key, called in calls.items():
        for name in called:
            callers.setdefault(name, set()).add(key)
    changed = True
    while changed:
        before = len(excused)
        excused |= {
            key
            for key in functions
            if callers.get(key.partition('.')[0]) and callers[key.partition('.')[0]] <= excused
        }
        changed = len(excused) != before
    found = {}
    for key, (owner, node) in functions.items():
        if key in excused or key in constructors or key in initial:
            continue
        writes = [
            (line, attribute, what)
            for line, attribute, what in _writes(node, changing)
            if attribute in state and attribute not in scratch and attribute != 'course'
        ]
        if writes:
            found[f'{owner}.{key}'] = writes
    return found


def test_each_function_that_changes_what_a_read_of_an_instance_gives_grows_its_course():
    changing = _changing_methods()
    owners = {base.__name__ for cls in WAYS.values() for base in cls.__mro__[:-1]}
    initial = _initializers((ast.parse(path.read_text()) for path in (ROOT / 'napkin').rglob('*.py')), owners)
    found = {}
    for method, cls in sorted(WAYS.items()):
        undone = {name for name, (methods, _) in UNDONE.items() if method in methods}
        scratch = {name for name, (methods, _) in SCRATCH.items() if method in methods}
        found.update(
            (f'{method}: {name}', writes)
            for name, writes in unguarded(_functions(cls), READS, changing, undone, scratch, initial).items()
        )
    assert found == {}


def test_each_excuse_names_a_function_or_an_attribute_of_each_method_that_it_names():
    for name, (methods, _) in UNDONE.items():
        assert all(name in _functions(WAYS[method]) for method in methods), name
    for attribute, (methods, _) in SCRATCH.items():
        for method in methods:
            saved, derived = WAYS[method].state()
            assert attribute in {*saved, *derived}, (method, attribute)


SCAN = """
class Held:
    def __init__(self):
        self._initial()
        self.moved(0)

    def _initial(self):
        self.offset = 0

    def level_at(self, store, t):
        return self.lines.value(store, t) + self.offset

    def peek(self):
        return self.due[0]

    def update(self, t):
        self.moved(t)

    def moved(self, t):
        self.offset = t

    def bumped(self, t):
        self._shift(t)
        self.next_course()

    def _shift(self, t):
        self.lines.start(0, t)
        heapq.heappush(self.due, t)

    def booked(self, t):
        self.booked_through = t

    def queued(self, t):
        heapq.heappush(self.due, t)
"""


def test_the_scan_finds_a_function_that_changes_a_read_and_keeps_the_course():
    tree = ast.parse(SCAN)
    initial = _initializers([tree], {'Held'})
    (node,) = tree.body
    functions = {child.name: ('Held', child) for child in node.body}
    found = unguarded(functions, ('level_at', 'peek'), frozenset({'start'}), initial=initial)
    # Only the constructor calls `_initial`, but `moved` also runs during an update.
    # `bumped` grows the course, `_shift` is called only by it, and `booked` writes what no read reads.
    assert {name: [what for _, _, what in writes] for name, writes in found.items()} == {
        'Held.moved': ['self.offset'],
        'Held.queued': ['heapq.heappush'],
    }
    assert unguarded(functions, ('level_at', 'peek'), frozenset({'start'}), scratch={'offset'}) == {
        'Held.queued': found['Held.queued']
    }
    assert (
        unguarded(
            functions, ('level_at', 'peek'), frozenset({'start'}), initial=initial, undone={'queued', 'moved'}
        )
        == {}
    )


@pytest.mark.parametrize(
    'use',
    [
        'def update(held): held._initial()',
        'def update(held): getattr(held, "_initial")()',
        '    reset = _initial',
        '    def reset(self): self._initial()',
        '    def later(self): return self._initial',
        '    def reset(self): other = self; other._initial()',
        '    def prepare(self): return lambda: self._initial()',
    ],
)
def test_construction_does_not_excuse_a_write_reachable_by_a_live_instance(use):
    trees = [ast.parse(SCAN + use)] if use.startswith(' ') else [ast.parse(SCAN), ast.parse(use)]
    functions = {
        child.name: ('Held', child) for child in trees[0].body[0].body if isinstance(child, ast.FunctionDef)
    }
    found = unguarded(functions, ('level_at',), frozenset(), initial=_initializers(trees, {'Held'}))
    assert 'Held._initial' in found


def test_a_table_that_a_method_keeps_of_what_it_found_is_no_change():
    source = """
def expression(self, node):
    if node not in self._expressions:
        self._expressions[node] = make(node)
    return self._expressions[node]

def set(self, signs):
    self.signs = signs
"""
    memo, change = ast.parse(source).body
    assert _memo(memo) and not _memo(change)


UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}
# A tank whose drain turns, with a stage at each hour, and a stop at each stage.
TANK = """scenario "A tank"
    horizon 5 h
tank:
    water: L = 100 L in [0,]
    ticks: L = 0 L
    flow drain: this.water -> SINK
        request = REQUEST
    tick = event():
        after 1 h:
            this.ticks += 1 L
        after 1 h:
            this.ticks += 1 L
        after 1 h:
            this.ticks += 1 L
tank.tick.start()
"""


@pytest.mark.parametrize('method', [SPARSE, COMPONENT, LINES])
def test_reads_and_a_restore_keep_the_course(method):
    request = '10 L/h' if method == LINES else 'formula(2 L/h * sqrt(this.water / 1 L))'
    model = compile_text(TANK.replace('REQUEST', request), UNITS)
    configuration = replace(model.configuration, method=method)
    breakpoints = tuple(Breakpoint(f'tank.tick.step[{k}]') for k in range(3))
    made = Run(Plan.of(model.program, configuration), breakpoints)
    found, stops = made.run(), 0
    while isinstance(found, Checkpoint):
        stops += 1
        assert {connected.way for connected, _ in made.ways.sets.values()} == {method}
        courses = [dict(way.course) for way in made.ways.instances]  # a copy: a change grows it in place
        assert courses and all(way.course_of(key) > 0 for way in made.ways.instances for key in way.keys)
        for way in made.ways.instances:
            for name in way.stores:
                way.level_at(name, made.now)
            way.peek()
            for key in way.keys:
                way.peek_of(key)
        assert [way.course for way in made.ways.instances] == courses  # a read changes no course
        again = Run.restored(Plan.of(model.program, configuration), loads(dumps(found)))
        assert [way.course for way in again.ways.instances] == courses  # nor does a restore
        # Nor does a read of the restored run (`tests/engine/test_kept_predictions.py` shows a way that
        # decides again in a restore, at its door, at the same course).
        for way in again.ways.instances:
            for name in way.stores:
                way.level_at(name, again.now)
        assert [way.course for way in again.ways.instances] == courses
        if method != LINES:
            # A trial puts back what it changed, the course too (`Sparse.lookahead`).
            for way in made.ways.instances:
                snapshot = way._snapshot()
                way.next_course()
                way._restore(snapshot)
            assert [way.course for way in made.ways.instances] == courses
        found = made.resume()
    assert stops == 3
