"""The methods of the timeline are classes of one declared interface: `napkin/engine/timeline/way.py`.

`Way` declares the eleven operations that each method does, as abstract methods, and the one
constructor of every method. It also declares the rates at a state for a reader of the run (`rates`),
which only the methods whose rates are a function of the time and of the state of their stores do.
The registry of the methods (`ways.WAYS`) maps the name of each method to
its class: a run builds each instance through it, and a checkpoint saves an instance under that name.
A caller asks an instance what its method can do (`moves`, `lifecycle`, ...), never which
class it is. Each class declares its state (`Way.state`): the paths that a checkpoint saves, and the
attributes that its constructor, the run or `Way.restored` makes again.

The tests here fail when a method does not register or does not do an operation, when a class has
another constructor, when a module of `napkin/` other than way.py or a test asks whether an object is
of the class of a method, or a test names the class of a method (a test asks the name of the method,
`way.method`, or what it can do), when a module of the engine probes an object for an operation of a
method (`getattr(way, 'incoming_rates', None)`) instead of doing one that `Way` declares, when a method
of a class (or of a class that it inherits) assigns an attribute of its instance that the class does
not declare, and when an instance, after a run of its method, after a stop and after a restore, holds
an attribute that its class does not declare (the run, the stocks and a restore also give an instance
attributes), and when the rates at a state change the state of an instance or of its run. They also fail when a test patches the choice of a method (`plan.LIMIT`, `Plan.connect`):
a test chooses the method of a set through its configuration (`Configuration.method`), which
`plan.choose` takes.

The methods that move share a class (`MovingTransfers`). What they share has one definition there
(`SHARED`), and a method gives its own part of one at a hook: a test fails when a class of a method
that moves defines one of them again, or takes one from another class than `MovingTransfers` (a class
before it among its bases), but the one class that extends one (`MOVING_EXTENDED`) and calls the
shared definition. The methods whose values hold between moments share a class too
(`held.HeldLines`), with one definition of each operation that only reads the lines of their stores,
and of the amount of a connection (`HELD`): a test fails when a class of such a method defines one of
them or takes one from another class, but the one class that extends one (`EXTENDED`) and calls the
shared definition. The state of their lines (`held.HeldState`) reads a line with one definition of
each reader (`value`, `values`, `line`, `prune`, `peek`), which no class that derives from it defines
again or takes from another class; the arithmetic of a line (two of its value, rate and start in one
expression) has one home (`held.on_line`), which those readers call, and no other function writes it.
(That a function calls a shared operation and does not write its body again is a rule of
`tests/architecture/test_single_homes.py`.)
"""

import ast
import importlib
import importlib.util
import inspect
import textwrap
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from napkin.engine import methods_for
from napkin.engine.timeline import Plan, Run, dumps, loads
from napkin.engine.timeline.held import HeldLines, HeldState, on_line
from napkin.engine.timeline.saved import decoded, save
from napkin.engine.timeline.way import Lifecycle, MovingTransfers, Way
from napkin.engine.timeline.ways import WAYS, Ways
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint
from napkin.program.config import METHODS

ROOT = Path(__file__).resolve().parents[2]
HOME = ROOT / 'napkin' / 'engine' / 'timeline' / 'way.py'
# What a test does not patch: the choice of the method of a set, which its configuration makes.
CHOICE = {'LIMIT', 'connect'}
OPERATIONS = (
    'begin',
    'retire',
    'peek',
    'step',
    'snap',
    'cut',
    'timing_events',
    'allocation',
    'level_at',
    'rate_at',
    'linear',
)
# The operations that the methods that move share: each has one definition, in `MovingTransfers`.
SHARED = (
    '_integrator',
    '_advance_step',
    '_followed_until',
    '_breaches',
    '_test_requests',
    '_start_steps',
    '_cap_field',
    '_held_comparisons',
    '_compared',
    '_releases',
    '_failed',
    'detected_switches',
    '_clock_bounds',
    '_pending_end',
    '_pending_amounts',
    '_pending_amount',
    'incoming_level',
    '_switch_signs',
    '_cases',
    '_book',
    '_turn',
    'turn_in',
    '_drifted',
    '_record_pieces',
    'advance',
    'reached',
    'linear',
    # Whether a moment leaves the next step or segment as it is (`Sparse.cut`, `Sparse.stands`,
    # `MovingDeclared.cut`), and the plain data of the rest of a step or a segment that it keeps.
    'outlasts',
    '_event_data',
    '_event_of',
    '_output_data',
    '_output_of',
    # The last amounts of the legs that a read of the pending step or segment made (`_pending_amounts`).
    '_amounts',
)
# The one class of a method that moves which extends an operation of `SHARED`, and why: its own
# definition calls the shared one (`super()`) for what it shares.
MOVING_EXTENDED = {'linear': ('ComponentWay', 'a closed form of constant rates gives each store its line')}
# The operations of a method that only read the lines of its stores, and the amount of a connection
# on them: the methods whose values hold between moments have one definition of each, in the class
# that they share.
HELD = ('level_at', 'rate_at', 'linear', 'peek', 'timing_events', 'cut', '_transferred')
# The one class of a method that holds which extends an operation of `HELD`, and why: its own
# definition calls the shared one (`super()`) for what it shares.
EXTENDED = {'level_at': ('DeclaredWay', 'a result of the solver, which no line holds, has its value')}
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
        if cls not in found:
            found.append(cls)
            todo.extend(cls.__subclasses__())
    return found


def test_each_method_registers_its_class_under_its_name():
    assert tuple(WAYS) == METHODS
    for method, way in WAYS.items():
        assert way.method == method
        assert way.answers_at is Way.answers_at
        assert not hasattr(way, 'publish')
        assert not inspect.isabstract(way), (method, sorted(way.__abstractmethods__))


@pytest.mark.parametrize('gather', [True, False])
def test_joined_gathered_and_single_sets_use_one_installation_path(monkeypatch, gather):
    """Count the call sites exercised by a real build, including all six registered constructors."""
    from tests.engine.test_methods import MIXED

    sites = {'_register': set(), 'construct': set(), '_hold': set()}
    built = []

    def observe(name, operation):
        def traced(*args, **kwargs):
            caller = inspect.currentframe().f_back
            sites[name].add((caller.f_code, caller.f_lasti))
            result = operation(*args, **kwargs)
            if name == 'construct':
                built.append(result)
            return result

        return traced

    for name in ('_register', '_hold'):
        monkeypatch.setattr(Ways, name, observe(name, getattr(Ways, name)))
    for method, cls in WAYS.items():
        constructor = observe('construct', cls)
        constructor.moves, constructor.gathers = cls.moves, gather and cls.gathers
        monkeypatch.setitem(WAYS, method, constructor)
    model = compile_text(MIXED, UNITS)
    machine = Run(Plan.of(model.program, model.configuration))
    assert machine.run().failure is None
    assert built == machine.ways.instances
    assert {way.method for way in built} == set(METHODS)
    # Only the integrated group stays together when the registry disables gathering.
    assert [len(way.keys) for way in built if len(way.keys) > 1] == ([3, 2, 2] if gather else [3])
    assert {name: len(found) for name, found in sites.items()} == {'_register': 1, 'construct': 1, '_hold': 1}


def test_each_method_has_one_trajectory_and_both_declared_methods_share_the_solve():
    for way in WAYS.values():
        assert sum(issubclass(base, Way) for base in way.__bases__) == 1
        assert issubclass(way, HeldLines) != issubclass(way, MovingTransfers)
    held, moving = WAYS['declared'], WAYS['moving_declared']
    for operation in ('_formed', '_solved', '_values', 'physical_rates', '_face_rates'):
        assert getattr(held, operation) is getattr(moving, operation)

    saved, derived = moving.state()
    assert 'lines' not in derived and not any(path.startswith('lines.') for path in saved)


def test_each_method_has_one_schedule_for_its_publications_and_history():
    assert {name: way.lifecycle for name, way in WAYS.items()} == {
        'family': Lifecycle.HELD,
        'lines': Lifecycle.HELD,
        'declared': Lifecycle.HELD,
        'moving_declared': Lifecycle.EAGER,
        'sparse': Lifecycle.DEFERRED,
        'component': Lifecycle.DEFERRED,
    }
    for way in WAYS.values():
        assert way.moves == (way.lifecycle is not Lifecycle.HELD)


def test_way_declares_the_eleven_operations_and_each_method_does_them():
    assert {'__init__', *OPERATIONS} <= Way.__abstractmethods__
    for way in WAYS.values():
        for name in OPERATIONS:
            assert getattr(way, name) is not getattr(Way, name), (way.method, name)


def test_the_methods_whose_rates_move_with_their_state_give_them_at_a_state():
    """`Way` declares the rates at a state for a reader (`rates`) beside the eleven operations: the
    rates of the family, of the lines and of a declared solver hold between moments or come from a
    solve, and a reader does not ask for them (`engine/field.py`)."""
    assert 'rates' in vars(Way) and 'rates' not in Way.__abstractmethods__
    doing = sorted(way.method for way in WAYS.values() if way.rates is not Way.rates)
    assert doing == ['component', 'sparse']


@pytest.mark.parametrize('method', ['component', 'sparse'])
def test_the_rates_at_a_state_leave_an_instance_and_its_run_as_they_were(method):
    """A reader asks for the rates at a stop of a run (`Way.rates`): inside the bounds, the tank takes
    1 L/h and drains 2 L/h + water / 5 h. The state of the run that a checkpoint saves is the same after
    it, the same time and state give the same rates, and the run goes on to the record of a run that no
    reader read."""
    model = compile_text(dict(RUNS)[method], UNITS)
    configuration = replace(model.configuration, method=method)

    def stopped():
        machine = Run(Plan.of(model.program, configuration), (Breakpoint('tank.pause.step[0]'),))
        machine.run()
        return machine, save(machine, machine.recorder, None)

    (read, before), (unread, _) = stopped(), stopped()
    (instance,) = (way for way in read.ways.instances if way.moves)
    states = [(1.0, [5.0]), (3.0, [0.0]), (0.5, [20.0]), (2.0, [12.5])]
    found = [instance.rates(t, np.array(y)).tolist() for t, y in states]
    assert found == [[1 - (2 + y / 5)] for _, (y,) in states]
    assert [instance.rates(t, np.array(y)).tolist() for t, y in states] == found
    assert save(read, read.recorder, None) == before
    save(unread, unread.recorder, None)  # the same reads of its state as the run that a reader read had
    assert read.resume() == unread.resume()


def _home(cls, name, shared, extensions=None):
    """The class whose definition of an operation `name` a class uses: the class that extends it
    (`extensions`, else `EXTENDED`), where the class is or derives from that one, else the class that
    the methods share."""
    extended = (EXTENDED if extensions is None else extensions).get(name, (None,))[0]
    return next((each for each in cls.__mro__ if each.__name__ == extended), shared)


def _taken_elsewhere(classes, names, shared, extensions=None):
    """(class, name) of each operation of `names` that a class takes from another definition than its
    home (`_home`): what the class uses (`inspect.getattr_static`), its own definition or one of a class
    before the shared class among its bases."""
    return [
        (cls.__name__, name)
        for cls in classes
        for name in names
        if inspect.getattr_static(cls, name) is not vars(_home(cls, name, shared, extensions))[name]
    ]


def _calls_super(function, name):
    """Whether a function calls the definition of `name` of the class after its own (`super().name`)."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(function)))
    return any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == name
        and isinstance(node.func.value, ast.Call)
        and getattr(node.func.value.func, 'id', None) == 'super'
        for node in ast.walk(tree)
    )


def test_the_methods_that_move_define_each_shared_operation_one_time():
    moving = [cls for cls in _ways() if issubclass(cls, MovingTransfers)]
    methods = {way.method for way in WAYS.values() if way.moves}
    assert methods and methods == {way.method for way in WAYS.values() if way in moving}
    homes = {name: sorted(cls.__name__ for cls in moving if name in vars(cls)) for name in SHARED}
    one = MovingTransfers.__name__
    extended = {name: owner for name, (owner, _) in MOVING_EXTENDED.items()}
    assert homes == {name: sorted({one, extended.get(name, one)}) for name in SHARED}
    assert _taken_elsewhere(moving, SHARED, MovingTransfers, MOVING_EXTENDED) == []
    for name in SHARED:
        assert name not in MovingTransfers.__abstractmethods__
    for name, owner in extended.items():
        (cls,) = [cls for cls in moving if cls.__name__ == owner]
        assert _calls_super(vars(cls)[name], name), (owner, name)


def test_the_methods_that_hold_define_each_operation_that_reads_their_lines_one_time():
    holding = [cls for cls in _ways() if cls is not Way and not issubclass(cls, MovingTransfers)]
    methods = {way.method for way in WAYS.values() if not way.moves}
    assert methods and methods == {way.method for way in WAYS.values() if way in holding}
    shared = [cls for cls in holding if cls not in WAYS.values()]
    assert len(shared) == 1, 'the methods that hold share one class, which is the class of no method'
    assert all(issubclass(cls, shared[0]) for cls in holding)
    homes = {name: sorted(cls.__name__ for cls in holding if name in vars(cls)) for name in HELD}
    extended = {name: owner for name, (owner, _) in EXTENDED.items()}
    one = shared[0].__name__
    assert homes == {name: sorted({one, extended.get(name, one)}) for name in HELD}
    assert _taken_elsewhere(holding, HELD, shared[0]) == []
    for name, owner in extended.items():
        (cls,) = [cls for cls in holding if cls.__name__ == owner]
        assert _calls_super(vars(cls)[name], name), (owner, name)


def _held_states():
    """`HeldState` and each class that derives from it."""
    found, todo = [], [HeldState]
    while todo:
        cls = todo.pop()
        found.append(cls)
        todo.extend(cls.__subclasses__())
    return found


def test_the_state_of_the_lines_reads_a_line_with_one_definition_of_each_reader():
    """The arithmetic of a line and the walk of the heap of its events are in one class
    (`held.HeldState`): each class that derives from it uses its readers."""
    readers = [name for name, value in vars(HeldState).items() if inspect.isfunction(value)]
    assert {'value', 'values', 'line', 'prune', 'peek'} <= set(readers)
    states = _held_states()
    assert {cls.__name__ for cls in states} >= {'HeldState', 'LineState', '_RowLines'}
    assert _taken_elsewhere(states, readers, HeldState) == []


def _line_parts():
    """The attributes that hold the line of a store, as `HeldState.line` reads them: its value, its rate
    and the time at which it starts."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(HeldState.line)))
    return [
        node.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == 'self'
    ]


def _line_arithmetic(tree, parts):
    """(line, where) of each arithmetic expression of a module that reads two parts of the line of a
    store (`parts`): the attributes, or names that its function (or a function around it) binds to
    them. A name is bound by an assignment (also annotated, augmented or in an expression `:=`) and by
    the target of a `for`, of a comprehension or of a `with`. A line that a reader gives (`x.line(s)`,
    `x.linear(name)`) is a sequence of the parts in the order of `parts`; a tuple or a list is the
    sequence of its elements (a starred one gives its own elements); a target unpacks a sequence, and
    an index of a name bound to one reads its element. A list that a sequence is added to (`append`),
    or that is written with sequences, holds rows of them, and the target of a loop over it unpacks a
    row. A name bound to sequences of two lengths (one that grows through itself, `x = (*x, y)`) holds
    a sequence of no known length (a tuple of one set): each of its elements holds the parts of all."""
    found = []

    def at(sequence, k):
        """The parts of the element k of a sequence."""
        if isinstance(sequence, tuple):
            return sequence[0]
        return sequence[k] if -len(sequence) <= k < len(sequence) else set()

    def walk(node):
        """The nodes of an expression, but the arguments of a call of the home (`held.on_line`), whose
        value is on the line, no part of it."""
        todo = [node]
        while todo:
            each = todo.pop()
            yield each
            callee = getattr(each, 'func', None)
            if getattr(callee, 'id', getattr(callee, 'attr', None)) != on_line.__name__:
                todo.extend(ast.iter_child_nodes(each))

    def read(node, state):
        names, sequences, _ = state
        taken = set()
        for each in walk(node):
            if isinstance(each, ast.Attribute) and each.attr in parts:
                taken.add(each.attr)
            elif isinstance(each, ast.Name):
                taken |= names.get(each.id, set())
            elif (
                isinstance(each, ast.Subscript)
                and isinstance(each.value, ast.Name)
                and isinstance(each.slice, ast.Constant)
                and isinstance(each.slice.value, int)
            ):
                taken |= at(sequences.get(each.value.id, []), each.slice.value)
        return taken

    def elements(node, state):
        """The parts of each element of a sequence that an expression gives, or None."""
        if isinstance(node, ast.Call) and getattr(node.func, 'attr', None) in ('line', 'linear'):
            return [{part} for part in parts]
        if isinstance(node, ast.Tuple | ast.List):
            given, known = [], True
            for each in node.elts:
                inner = elements(each.value, state) if isinstance(each, ast.Starred) else None
                known = known and not isinstance(inner, tuple)
                given += list(inner) if inner is not None else [read(each, state)]
            return given if known else (set().union(*given),)
        if isinstance(node, ast.Name):
            return state[1].get(node.id)
        return None

    def merged(old, new):
        if old is None:
            return tuple(set(each) for each in new) if isinstance(new, tuple) else [set(each) for each in new]
        if isinstance(old, tuple) or isinstance(new, tuple) or len(old) != len(new):
            return (set().union(*old, *new),)
        return [a | b for a, b in zip(old, new, strict=True)]

    def rows_of(node, state):
        """The parts of each element of the rows that a loop over an expression takes, or None."""
        if isinstance(node, ast.Name):
            return state[2].get(node.id)
        if isinstance(node, ast.Tuple | ast.List | ast.Set):
            given = None
            for each in node.elts:
                inner = elements(each, state)
                if inner is not None:
                    given = merged(given, inner)
            return given
        if isinstance(node, ast.ListComp | ast.GeneratorExp | ast.SetComp):
            return elements(node.elt, state)
        return None

    def scalar(target, taken, state):
        if isinstance(target, ast.Starred):
            target = target.value
        if isinstance(target, ast.Name):
            state[0].setdefault(target.id, set()).update(taken)
        elif isinstance(target, ast.Tuple | ast.List):
            for each in target.elts:
                scalar(each, taken, state)

    def unpack(target, given, state):
        """Bind a target to the parts of the elements of a sequence (`given`)."""
        if isinstance(target, ast.Name):
            state[1][target.id] = merged(state[1].get(target.id), given)
            return
        if not isinstance(target, ast.Tuple | ast.List):
            return
        elts = target.elts
        if isinstance(given, tuple):
            for each in elts:
                scalar(each, given[0], state)
            return
        star = next((k for k, each in enumerate(elts) if isinstance(each, ast.Starred)), len(elts))
        tail = len(elts) - star - 1
        for k, each in enumerate(elts):
            if k < star:
                place = k
            elif k > star:
                place = len(given) - (len(elts) - k)
            else:
                scalar(each, set().union(*given[star : len(given) - tail]), state)
                continue
            scalar(each, given[place] if 0 <= place < len(given) else set(), state)

    def bind(target, value, state):
        given = elements(value, state)
        if given is not None:
            unpack(target, given, state)
        else:
            scalar(target, read(value, state), state)
        rows = rows_of(value, state)
        if rows is not None and isinstance(target, ast.Name):
            state[2][target.id] = merged(state[2].get(target.id), rows)

    def loop(target, iterated, state):
        rows = rows_of(iterated, state)
        if rows is not None:
            unpack(target, rows, state) if not isinstance(target, ast.Name) else scalar(
                target, set().union(*rows), state
            )
        else:
            scalar(target, read(iterated, state), state)

    def learn(function, state):
        for node in ast.walk(function):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    bind(target, node.value, state)
            elif isinstance(node, ast.AnnAssign | ast.AugAssign | ast.NamedExpr) and node.value is not None:
                bind(node.target, node.value, state)
            elif isinstance(node, ast.For | ast.AsyncFor | ast.comprehension):
                loop(node.target, node.iter, state)
            elif isinstance(node, ast.withitem) and node.optional_vars is not None:
                bind(node.optional_vars, node.context_expr, state)
            elif (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == 'append'
                and isinstance(node.func.value, ast.Name)
                and node.args
            ):
                inner = elements(node.args[0], state)
                if inner is not None:
                    name = node.func.value.id
                    state[2][name] = merged(state[2].get(name), inner)

    def snapshot(state):
        return [
            {
                name: sorted(value)
                if isinstance(value, set)
                else (isinstance(value, tuple), [sorted(each) for each in value])
                for name, value in table.items()
            }
            for table in state
        ]

    def bound(function, around):
        """The names that a function binds to parts, with those of the functions around it: what it
        learns from its bindings, again until it learns nothing more."""
        state = (
            {name: set(value) for name, value in around[0].items()},
            {name: [set(each) for each in value] for name, value in around[1].items()},
            {name: [set(each) for each in value] for name, value in around[2].items()},
        )
        while True:
            before = snapshot(state)
            learn(function, state)
            if snapshot(state) == before:
                return state

    def visit(node, where, state):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            where = f'{where}.{node.name}' if where else node.name
            if not isinstance(node, ast.ClassDef):
                state = bound(node, state)
        if isinstance(node, ast.BinOp):
            if len(read(node, state)) > 1:
                found.append((node.lineno, where))
            return
        for child in ast.iter_child_nodes(node):
            visit(child, where, state)

    visit(tree, '', ({}, {}, {}))
    return found


def test_the_arithmetic_of_a_line_is_in_the_readers_of_the_lines_only():
    parts = _line_parts()
    assert parts == ['y', 'slope', 'since']
    found = {}
    for path in sorted((ROOT / 'napkin' / 'engine').rglob('*.py')):
        for _, where in _line_arithmetic(ast.parse(path.read_text(encoding='utf-8')), parts):
            found.setdefault(path.relative_to(ROOT).as_posix(), []).append(where)
    assert found == {}
    for reader in (HeldState.value, HeldState.values):  # the readers ask the home of the arithmetic
        tree = ast.parse(textwrap.dedent(inspect.getsource(reader)))
        assert [node.func.id for node in ast.walk(tree) if isinstance(node, ast.Call)] == ['on_line']


# Each text writes the arithmetic of a line again, in a spelling of its own.
LINE_SPELLINGS = {
    'the value of a store on its line': 'class State:\n    def level(self, s, t):\n'
    '        return self.y[s] + self.slope[s] * (t - self.since[s])\n',
    'through names': 'def level(lines, s, t):\n    y, slope, since = lines.y, lines.slope, lines.since\n'
    '    return y[s] + slope[s] * (t - since[s])\n',
    'from the line that a reader gives': 'def level(lines, s, t):\n'
    '    value, rate, start = lines.line(s)\n    return value + rate * (t - start)\n',
    'the change over a time': 'def moved(self, s, elapsed):\n    return self.y[s] + self.slope[s] * elapsed\n',
    'a loop over rows of lines': 'def motion(ways, names, s):\n    lines = []\n    for name in names:\n'
    '        line = ways.linear(name)\n        lines.append((1.0, *line))\n    found = 0.0\n'
    '    for weight, level, rate, since in lines:\n        found += weight * (level + rate * (s - since))\n'
    '    return found\n',
    'a loop in a function inside': 'def forms(ways, names):\n'
    '    lines = [(2.0, *ways.linear(name)) for name in names]\n    def motion(s):\n'
    '        return [w * (v + r * (s - t)) for w, v, r, t in lines]\n    return motion\n',
    'a comprehension over a reader': 'def levels(state, stores, t):\n'
    '    return [v + r * (t - a) for v, r, a in (state.line(s) for s in stores)]\n',
    'an index of a line': 'def level(lines, s, t):\n    line = lines.line(s)\n'
    '    return line[0] + line[1] * (t - line[2])\n',
    'a walrus and an annotation': 'def level(self, s, t):\n    rate: float = self.slope[s]\n'
    '    if (y := self.y[s]) is not None:\n        return y + rate * t\n',
    'a line that grows through itself': 'def level(lines, s, t):\n    line = lines.line(s)\n'
    '    line = (*line, t)\n    return line[0] + line[1] * (t - line[2])\n',
}


def test_the_scan_finds_the_arithmetic_of_a_line_in_each_spelling():
    parts = _line_parts()
    missed = [name for name, text in LINE_SPELLINGS.items() if not _line_arithmetic(ast.parse(text), parts)]
    assert missed == []
    text = (
        'def f(self, s, t, start):\n    rate = self.rate[s]\n'
        '    return self.y[s] * 2, rate * (t - start), self.slope_of + self.since_last\n'
    )
    assert _line_arithmetic(ast.parse(text), parts) == []


def test_the_rules_of_the_classes_read_what_a_class_uses():
    """A class that is no way, before the shared class among the bases of a method, gives the method its
    own definition of a shared operation: the rules read what a class uses, not only what it defines.
    A definition that extends a shared one calls it."""

    class Shared:
        def level_at(self, store, t):
            return 0.0

        def rate_at(self, name, t):
            return 0.0

    class Mixin:
        def rate_at(self, name, t):
            return 1.0

    class Method(Mixin, Shared):
        pass

    class Copy(Shared):
        def level_at(self, store, t):
            return 1.0

    defined = [name for cls in (Method, Copy) for name in ('level_at', 'rate_at') if name in vars(cls)]
    assert defined == ['level_at']
    found = _taken_elsewhere([Shared, Method, Copy], ('level_at', 'rate_at'), Shared)
    assert found == [('Method', 'rate_at'), ('Copy', 'level_at')]
    assert not _calls_super(Copy.level_at, 'level_at')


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
    elif isinstance(node, ast.IfExp):
        yield from _classes(node.body)
        yield from _classes(node.orelse)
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
                yield from (
                    (node.lineno, each) for compared in node.comparators for each in _classes(compared)
                )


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


def _held(tree):
    """The expressions that a module holds as values: the items of a list, a tuple or a set, the keys and
    the values of a dict, and the operands of a comparison. A test that tells the methods apart by
    class holds a class there: as a parameter (`[ComponentWay, Sparse]`), in a table (`{Lines:
    'lines'}`), or to compare it (`method is Sparse`)."""
    for node in ast.walk(tree):
        if isinstance(node, ast.List | ast.Tuple | ast.Set):
            items = node.elts
        elif isinstance(node, ast.Dict):
            items = [each for each in (*node.keys, *node.values) if each is not None]
        elif isinstance(node, ast.Compare):
            items = [node.left, *node.comparators]
        else:
            continue
        yield from ((node.lineno, each) for item in items for each in _classes(item))


def _questions(path, tree, names, held=False):
    """Where a module asks whether an object is of the class of a method: (line, the class). With
    `held`, also where it holds a class of a method as a value (`_held`)."""
    aliases = {
        alias.asname
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
        if alias.name in names and alias.asname
    }
    found, seen = [], set()
    for line, node in [*_asked(tree), *(_held(tree) if held else ())]:
        named = node.attr if isinstance(node, ast.Attribute) else getattr(node, 'id', None)
        if named in names | aliases and id(node) not in seen:
            seen.add(id(node))
            value = _value(path, tree, node)
            if isinstance(value, type) and issubclass(value, Way):
                found.append((line, named))
    return found


def _named(tree, names):
    """Where a test names the class of a method in a text (`'Sparse'`): (line, the class)."""
    return [
        (node.lineno, node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in names
    ]


def test_no_module_but_way_py_and_no_test_asks_whether_an_object_is_of_the_class_of_a_method():
    names = {cls.__name__ for cls in _ways()}
    paths = [*sorted((ROOT / 'napkin').rglob('*.py')), *sorted((ROOT / 'tests').rglob('*.py'))]
    problems = []
    for path in paths:
        if path in (HOME, Path(__file__).resolve()):
            continue
        text = path.read_text()
        if not any(name in text for name in names):
            continue
        tree = ast.parse(text, str(path))
        name = path.relative_to(ROOT).as_posix()
        test = name.startswith('tests/')
        found = _questions(path, tree, names, held=test) + (_named(tree, names) if test else [])
        problems += [f'{name}:{line}: {named}' for line, named in found]
    assert not problems, 'ask the name of the method (`way.method`) or what it can do, not its class:\n' + (
        '\n'.join(problems)
    )


@pytest.mark.parametrize(
    ('snippet', 'found'),
    [
        ('from napkin.engine.timeline.sparse import Sparse\nassert isinstance(way, Sparse)', 1),
        ('from napkin.engine.timeline import lines\nassert type(way) is lines.Lines', 1),
        (
            'from napkin.engine.timeline.family import Family\nfrom napkin.engine.timeline.lines import Lines\n'
            'assert isinstance(way, Family if held else Lines)',
            2,
        ),
        ("assert type(way).__name__ == 'ComponentWay'", 1),
        (
            'from napkin.engine.timeline.component import ComponentWay\n'
            'from napkin.engine.timeline.sparse import Sparse\n'
            "@pytest.mark.parametrize('method', [ComponentWay, Sparse])\n"
            'def test_a_cut(method):\n'
            '    assert type(way) is method and method is not Sparse',
            3,
        ),
        ("from napkin.engine.timeline.lines import Lines\nMETHOD = {Lines: 'lines'}", 1),
        ("assert way.method == 'component' and way.moves", 0),
        ("from napkin.engine.timeline.sparse import Sparse\nmonkeypatch.setattr(Sparse, 'field', field)", 0),
        ('from napkin.engine.timeline.plan import Plan\nassert isinstance(plan, Plan)', 0),
    ],
)
def test_the_scan_finds_a_test_that_asks_the_class_of_a_method(snippet, found):
    """A second way to tell the methods apart: by the class of an instance, by a class as a value, or by
    the name of a class."""
    names = {cls.__name__ for cls in _ways()}
    tree = ast.parse(snippet)
    assert (
        len(_questions(ROOT / 'tests' / 'snippet.py', tree, names, held=True) + _named(tree, names)) == found
    )


def _probes(tree, names):
    """Where a module probes an object for an attribute of the class of a method (`getattr(way,
    'incoming_rates', None)`, `hasattr(way, 'lookahead')`): (line, the attribute)."""
    return [
        (node.lineno, node.args[1].value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and getattr(node.func, 'id', None) in ('getattr', 'hasattr')
        and len(node.args) > 1
        and isinstance(node.args[1], ast.Constant)
        and node.args[1].value in names
    ]


def test_no_module_of_the_engine_probes_a_way_for_an_operation():
    """A caller does the operations that `Way` declares, each of which a method overrides where it does
    it in its own way (`Way.incoming_rates`, `Sparse.incoming_rates`): it never probes an instance for
    an operation that only some methods have."""
    names = {name for cls in _ways() for name in vars(cls) if not name.startswith('__')}
    found = [
        f'{path.relative_to(ROOT)}:{line}: {name}'
        for path in sorted((ROOT / 'napkin' / 'engine').rglob('*.py'))
        for line, name in _probes(ast.parse(path.read_text(), str(path)), names)
    ]
    assert found == []


@pytest.mark.parametrize(
    ('snippet', 'found'),
    [
        ("incoming = getattr(way, 'incoming_rates', None)", ['incoming_rates']),
        ("if hasattr(way, 'lookahead'):\n    way.lookahead(t)", ['lookahead']),
        ('rates = way.incoming_rates(t)', []),
        ("others = getattr(levels, 'others', {})", []),
    ],
)
def test_the_scan_finds_a_probe_for_an_operation_of_a_method(snippet, found):
    names = {name for cls in _ways() for name in vars(cls) if not name.startswith('__')}
    assert [name for _, name in _probes(ast.parse(snippet), names)] == found


def _plan(node):
    """Whether an expression names the module of the plan or its class: `plan`, `timeline.plan`, `Plan`."""
    return ast.unparse(node).rpartition('.')[2] in ('plan', 'Plan')


def _patched_choice(tree):
    """Where a module patches the choice of a method (`CHOICE`): by `setattr`, `monkeypatch.setattr`,
    `patch.object`, `patch` of its dotted path, or an assignment. (line, what it patches)."""
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            called = getattr(node.func, 'attr', getattr(node.func, 'id', None))
            args = node.args
            if called in ('setattr', 'object') and len(args) > 1 and _plan(args[0]):
                if isinstance(args[1], ast.Constant) and args[1].value in CHOICE:
                    found.append((node.lineno, f'{ast.unparse(args[0])}.{args[1].value}'))
            elif called in ('patch', 'setattr') and args and isinstance(args[0], ast.Constant):
                owner, _, attribute = str(args[0].value).rpartition('.')
                if attribute in CHOICE and owner.rpartition('.')[2] in ('plan', 'Plan'):
                    found.append((node.lineno, args[0].value))
        elif isinstance(node, ast.Assign | ast.AugAssign):
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                if isinstance(target, ast.Attribute) and target.attr in CHOICE and _plan(target.value):
                    found.append((node.lineno, ast.unparse(target)))
    return found


def test_no_test_patches_the_choice_of_a_method():
    found = [
        f'{path.relative_to(ROOT)}:{line}: {what}'
        for folder in ('tests', 'scenarios')
        for path in sorted((ROOT / folder).rglob('*.py'))
        if path != Path(__file__).resolve()
        for line, what in _patched_choice(ast.parse(path.read_text(), str(path)))
    ]
    assert not found, 'choose the method of a set through its configuration (`Configuration.method`):\n' + (
        '\n'.join(found)
    )


@pytest.mark.parametrize(
    ('snippet', 'found'),
    [
        ("monkeypatch.setattr(plan, 'LIMIT', 1)", 1),
        ("with patch.object(Plan, 'connect', connect):\n    run()", 1),
        ("monkeypatch.setattr('napkin.engine.timeline.plan.LIMIT', 1)", 1),
        ("with patch('napkin.engine.timeline.plan.Plan.connect', connect):\n    run()", 1),
        ('timeline.plan.LIMIT = 1', 1),
        ("monkeypatch.setattr(evaluation, 'LIMIT', 8)", 0),
        ("configuration = replace(configuration, method='sparse')", 0),
    ],
)
def test_the_scan_finds_a_patch_of_the_choice_of_a_method(snippet, found):
    """A second rule of the choice of a method: one that a test patches into the plan."""
    assert len(_patched_choice(ast.parse(snippet))) == found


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
    return _assigned_in(ast.parse(textwrap.dedent(inspect.getsource(cls))))


def _assigned_in(tree):
    """The attributes that the methods of the classes of a tree assign on `self`."""
    for node in ast.walk(tree):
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
            if issubclass(cls, Way) or cls.__module__.startswith('napkin.'):
                undeclared = set(_assigned(cls)) - _declared(way)
                assert not undeclared, (way.method, cls.__name__, sorted(undeclared))


def test_the_scan_finds_an_attribute_that_a_class_of_a_method_does_not_declare():
    """A second state of a method: an attribute that a method of its class keeps, undeclared."""
    tree = ast.parse(
        'class Faster(Sparse):\n    def step(self, levels):\n        self.t = levels.t\n        self.cache = levels\n'
    )
    assert set(_assigned_in(tree)) - _declared(WAYS['sparse']) == {'cache'}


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
    if method == 'moving_declared':
        # Older files include the four empty held-line slots immediately after the course.
        ((_, _, data),) = dict(dict(decoded(checkpoint.saved))['ways'])['instances']
        assert data[2:6] == tuple((f'lines.{name}', None) for name in ('since', 'slope', 'version', 'due'))
    assert not _undeclared(stopped.ways.instances)
    restored = Run.restored(Plan.of(model.program, checkpoint.configuration), checkpoint)
    assert not _undeclared(restored.ways.instances)
    for machine in (stopped, restored):
        ways = machine.ways
        instance = ways.instance_of(name)
        key = instance.keys[0]
        assert (key in ways.moving_solvers) == (instance.lifecycle is Lifecycle.EAGER)
        assert (key in ways.sampled) == (instance.lifecycle is Lifecycle.DEFERRED)
        if key in ways.sampled:
            assert ways.sampled[key] == checkpoint.stop.t
    assert restored.resume() == record
    assert not _undeclared(restored.ways.instances)


@pytest.mark.parametrize(('method', 'text'), RUNS)
def test_rate_anchors_come_from_accepted_rows(monkeypatch, method, text):
    """Each method at its opening, including a moving stock at a zero horizon."""
    from napkin.engine.timeline.plan import RATE
    from napkin.engine.timeline.record import Recorder
    from napkin.program.config import Configuration, Request

    seen, writing = [], False
    anchors, add = Recorder.anchors, Recorder.add

    def opening(self, *args, **kwargs):
        nonlocal writing
        writing = True
        try:
            return anchors(self, *args, **kwargs)
        finally:
            writing = False

    def piece(self, name, t, value, slope):
        if self.plan.values[name].kind == RATE:
            assert writing
            seen.append((name, t, value))
        return add(self, name, t, value, slope)

    monkeypatch.setattr(Recorder, 'anchors', opening)
    monkeypatch.setattr(Recorder, 'add', piece)
    model = compile_text(text, UNITS)
    machine = Run(Plan.of(model.program, Configuration(Request(0), method=method)))
    assert machine.run().failure is None
    assert seen and set(seen) == {
        (flow.primary, 0, machine.published[flow.primary]) for flow in machine.plan.flows.values()
    }
