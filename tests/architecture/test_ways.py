"""The methods of the timeline are classes of one declared interface: `napkin/engine/timeline/way.py`.

`Way` declares the eleven operations that each method does, as abstract methods, and the one
constructor of every method. The registry of the methods (`ways.WAYS`) maps the name of each method to
its class: a run builds each instance through it, and a checkpoint saves an instance under that name.
A caller asks an instance what its method can do (`moves`, `records_on_arrival`, ...), never which
class it is. Each class declares its state (`Way.state`): the paths that a checkpoint saves, and the
attributes that its constructor, the run or `Way.restored` makes again.

The tests here fail when a method does not register or does not do an operation, when a class has
another constructor, when a module of `napkin/` other than way.py asks whether an object is of the
class of a method, when a method of a class (or of a class that it inherits) assigns an attribute of
its instance that the class does not declare, and when an instance, after a run of its method, after
a stop and after a restore, holds an attribute that its class does not declare (the run, the stocks
and a restore also give an instance attributes).
"""

import ast
import importlib
import importlib.util
import inspect
import textwrap
from dataclasses import replace
from pathlib import Path

import pytest

from napkin.engine import methods_for
from napkin.engine.timeline import Plan, Run
from napkin.engine.timeline.way import Way
from napkin.engine.timeline.ways import WAYS
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint, dumps, loads
from napkin.program.config import METHODS

ROOT = Path(__file__).resolve().parents[2]
OPERATIONS = (
    'begin',
    'retire',
    'peek',
    'step',
    'snap',
    'cut',
    'timing_events',
    'answers_at',
    'level_at',
    'rate_at',
    'linear',
)
UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}
# A tank with a drain, which empties it: it rests on its lower bound, and an event stops it on its way
# down. With a fill, which the drain shares, it rests with the fill's rate.
TANK = """scenario "A tank"
    horizon 6 h
tank:
    water: L = 10 L in [0, 20]
{fill}    flow drain: this.water -> SINK
        request = {request}
    pause = event():
        after 1 h
tank.pause.start()
"""
FILL = """    flow fill: SOURCE -> this.water
        request = 1 L/h
"""
# The same tank, with a declared solver for its drain.
SOLVER = """scenario "A solver"
    horizon 6 h
tank:
    water: L = 10 L in [0, 20]
    flow drain: this.water -> SINK
        request = 4 L/h
    plan = solver:
        solve_for:
            this.drain.actual_rate
        constraints:
            this.drain.actual_rate <= {limit}
    pause = event():
        after 1 h
tank.pause.start()
"""
MOVING = 'formula(2 L/h + this.water / (5 h))'
# A run of each method: (the method, the text of its program).
RUNS = (
    ('family', TANK.format(fill='', request='4 L/h')),
    ('lines', TANK.format(fill=FILL, request='4 L/h')),
    ('component', TANK.format(fill=FILL, request=MOVING)),
    ('sparse', TANK.format(fill=FILL, request=MOVING)),
    ('declared', SOLVER.format(limit='3 L/h')),
    ('moving_declared', SOLVER.format(limit='this.water / (2 h)')),
)


def _ways():
    """Each class of a method, and the classes that the methods share, from `Way` on."""
    found, todo = [], [Way]
    while todo:
        cls = todo.pop()
        found.append(cls)
        todo.extend(cls.__subclasses__())
    return found


def test_each_method_registers_its_class_under_its_name():
    assert set(WAYS) == set(METHODS)
    for method, way in WAYS.items():
        assert way.method == method
        assert not inspect.isabstract(way), (method, sorted(way.__abstractmethods__))


def test_way_declares_the_eleven_operations_and_each_method_does_them():
    assert {'__init__', *OPERATIONS} <= Way.__abstractmethods__
    for way in WAYS.values():
        for name in OPERATIONS:
            assert getattr(way, name) is not getattr(Way, name), (way.method, name)


def test_each_method_has_the_one_constructor():
    one = inspect.signature(Way.__init__)
    for way in WAYS.values():
        assert inspect.signature(way.__init__) == one, way.method


def _classes(node):
    """The expressions of the classes that the second argument of isinstance or issubclass names."""
    if isinstance(node, ast.Tuple):
        for item in node.elts:
            yield from _classes(item)
    elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        yield from _classes(node.left)
        yield from _classes(node.right)
    else:
        yield node


def _asked(tree):
    """The class expressions that a module tests an object against: isinstance, issubclass, and
    `type(x) is C`."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and len(node.args) == 2:
            if node.func.id in ('isinstance', 'issubclass'):
                yield from ((node.lineno, each) for each in _classes(node.args[1]))
        elif isinstance(node, ast.Compare) and isinstance(node.left, ast.Call):
            called = node.left.func
            if isinstance(called, ast.Name) and called.id == 'type':
                yield from ((node.lineno, each) for each in node.comparators)


def _bound(tree, name):
    """The module and the name that an import of the module binds to `name`, or None."""
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if (alias.asname or alias.name) == name:
                    return node, alias.name
    return None


def _value(path, tree, node):
    """The object that a class expression of the module of `path` names, or None."""
    module = '.'.join(path.relative_to(ROOT).with_suffix('').parts)
    package = module.rpartition('.')[0]
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        owner = _value(path, tree, node.value)
        return getattr(owner, node.attr, None)
    if not isinstance(node, ast.Name):
        return None
    bound = _bound(tree, node.id)
    if bound is None:
        return getattr(importlib.import_module(module), node.id, None)
    found, name = bound
    source = importlib.util.resolve_name('.' * found.level + (found.module or ''), package)
    owner = importlib.import_module(source)
    if not hasattr(owner, name):
        return importlib.import_module(f'{source}.{name}')
    return getattr(owner, name)


def test_no_module_but_way_py_asks_whether_an_object_is_of_the_class_of_a_method():
    names = {cls.__name__ for cls in _ways()}
    home = ROOT / 'napkin' / 'engine' / 'timeline' / 'way.py'
    problems = []
    for path in sorted((ROOT / 'napkin').rglob('*.py')):
        if path == home:
            continue
        text = path.read_text()
        if not any(name in text for name in names):
            continue
        tree = ast.parse(text, str(path))
        aliases = {
            alias.asname
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom)
            for alias in node.names
            if alias.name in names and alias.asname
        }
        for line, node in _asked(tree):
            named = node.attr if isinstance(node, ast.Attribute) else getattr(node, 'id', None)
            if named not in names | aliases:
                continue
            found = _value(path, tree, node)
            if isinstance(found, type) and issubclass(found, Way):
                problems.append(f'{path.relative_to(ROOT)}:{line}: {named}')
    assert not problems, 'ask a capability of the way (way.py), not its class:\n' + '\n'.join(problems)


def _declared(way):
    """The attributes that the class of a method declares: what it saves and what it makes again."""
    saved, derived = way.state()
    return {path for path in saved if '.' not in path} | derived


def test_each_class_declares_a_path_once_and_makes_each_member_that_a_path_reaches_into():
    for way in WAYS.values():
        saved, derived = way.state()
        plain = {path for path in saved if '.' not in path}
        assert len(saved) == len(set(saved)), way.method
        assert not plain & derived, (way.method, sorted(plain & derived))
        heads = {path.partition('.')[0] for path in saved if '.' in path}
        assert heads <= derived, (way.method, sorted(heads - derived))


def _assigned(cls):
    """The attributes that the methods of a class assign on `self`."""
    for node in ast.walk(ast.parse(textwrap.dedent(inspect.getsource(cls)))):
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AugAssign | ast.AnnAssign):
            targets = [node.target]
        else:
            continue
        for target in targets:
            for each in ast.walk(target):
                if (
                    isinstance(each, ast.Attribute)
                    and isinstance(each.ctx, ast.Store)
                    and isinstance(each.value, ast.Name)
                    and each.value.id == 'self'
                ):
                    yield each.attr


def test_each_attribute_that_a_method_assigns_on_its_instance_is_declared():
    for way in WAYS.values():
        for cls in way.__mro__:
            if isinstance(cls, type) and issubclass(cls, Way):
                undeclared = set(_assigned(cls)) - _declared(way)
                assert not undeclared, (way.method, cls.__name__, sorted(undeclared))


def _undeclared(instances):
    """The attributes that each instance holds and that its class does not declare, by method."""
    return {
        instance.method: sorted(set(vars(instance)) - _declared(type(instance)))
        for instance in instances
        if set(vars(instance)) - _declared(type(instance))
    }


@pytest.mark.parametrize(('method', 'text'), RUNS, ids=[method for method, _ in RUNS])
def test_after_a_run_a_stop_and_a_restore_an_instance_holds_only_what_its_class_declares(method, text):
    model = compile_text(text, UNITS)
    ((name, listed),) = methods_for(model.program, model.configuration).items()
    assert method in listed
    configuration = replace(model.configuration, method=method)
    machine = Run(Plan.of(model.program, configuration))
    record = machine.run()
    assert record.failure is None, record.failure
    assert type(machine.ways.instance_of(name)) is WAYS[method]
    assert not _undeclared(machine.ways.instances)
    stopped = Run(Plan.of(model.program, configuration), (Breakpoint('tank.pause.step[0]'),))
    checkpoint = loads(dumps(stopped.run()))
    assert not _undeclared(stopped.ways.instances)
    restored = Run.restored(Plan.of(model.program, checkpoint.configuration), checkpoint)
    assert not _undeclared(restored.ways.instances)
    assert restored.resume().failure is None
    assert not _undeclared(restored.ways.instances)
