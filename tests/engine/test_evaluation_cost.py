"""What one evaluation of an expression costs beside its arithmetic.

An evaluation of the engine passes the same doors each time: the function of its node
(`core/evaluation.function`), the read of its names (`timeline/reads.lazily`), the conversion of each
unit literal (`UnitRegistry.normalize`), the rounding of each sum (`Comparisons.literal_sum`) and,
for the values of a set, the schedule of its names (`Vector.schedule`). Each door did work again
that it had done:

- The function of a node that is kept took a lock and moved the node to the end of the table. It
  now takes it from the table: the table drops its oldest function when it is full.
- `lazily` passed the checks of a source that a program writes (a text, a number, a set of units
  that is no registry) before each evaluation. It now gives the node to `checked_value`, with the
  same failures.
- A unit literal (`0.1 cup`) was converted at each evaluation, through the decimal of its number.
  A registry now converts a literal one time, and keeps the number by the node of the literal.
- A sum asked at each evaluation whether its operands are all literals. A registry now decides
  that one time for a node, until a definition or the comparison factor changes.
- The schedule of a fixed list of names was found by the list each time, which reads each name of
  it. A vector now finds it by the list itself.
"""

import threading
from dataclasses import replace

import pytest

from napkin.core import comparisons, evaluation, expr
from napkin.core.errors import ExpressionError
from napkin.core.units import UnitRegistry, UnitSystem
from napkin.engine.timeline import Plan, Run, reads
from napkin.model.compile import compile_text
from tests import texts

CUPS = {'cup': {'dimensions': {'volume': 1}, 'scale': 0.25}}


def counted(monkeypatch, owner, name):
    """The calls of a function of a class or a module from now on: the list of their arguments."""
    calls, original = [], getattr(owner, name)

    def counting(*args, **kwargs):
        calls.append(args)
        return original(*args, **kwargs)

    monkeypatch.setattr(owner, name, counting)
    return calls


class _Lock:
    """A lock that counts how many times it is taken."""

    def __init__(self):
        self.lock, self.taken = threading.RLock(), 0

    def __enter__(self):
        self.taken += 1
        return self.lock.__enter__()

    def __exit__(self, *args):
        return self.lock.__exit__(*args)


@pytest.fixture
def functions(monkeypatch):
    """An empty table of the functions of nodes, with a lock that counts."""
    lock = _Lock()
    monkeypatch.setattr(evaluation, '_FUNCTIONS', type(evaluation._FUNCTIONS)())
    monkeypatch.setattr(evaluation, '_LOCK', lock)
    return lock


def test_the_function_of_a_kept_node_takes_no_lock_and_keeps_its_place(functions, monkeypatch):
    first, second, third = (texts.read(f'x.level * {k}') for k in (3, 5, 7))
    made = evaluation.function(first)
    evaluation.function(second)
    taken = functions.taken
    assert taken >= 2
    for _ in range(1000):
        assert evaluation.function(first) is made
    assert functions.taken == taken
    # The table keeps the order in which the functions were made, and drops the oldest at its limit.
    assert list(evaluation._FUNCTIONS) == [first, second]
    monkeypatch.setattr(evaluation, 'LIMIT', 2)
    evaluation.function(third)
    assert list(evaluation._FUNCTIONS) == [second, third]
    assert evaluation.function(first)({'x.level': 2}, UnitSystem({})) == 6


def test_a_lazy_read_gives_its_node_to_the_checked_value(monkeypatch):
    units = UnitSystem({})
    node = texts.read('1 / x.level')
    through = []
    monkeypatch.setattr(reads, 'evaluate', lambda *args: through.append(args), raising=False)
    assert reads.lazily(node, {'x.level': 4}.__getitem__, units) == 0.25
    assert through == []
    # The failures are those of `checked_value`: the expression as the model writes it.
    with pytest.raises(ExpressionError) as failure:
        reads.lazily(node, {'x.level': 0}.__getitem__, units)
    with pytest.raises(ExpressionError) as direct:
        evaluation.checked_value(node, {'x.level': 0}, units)
    assert str(failure.value) == str(direct.value)
    # A set of units that is no registry is still read as one.
    assert reads.lazily(texts.read("q(2, 'cup')"), {}.__getitem__, CUPS) == 0.5


def test_a_registry_converts_a_unit_literal_one_time(monkeypatch):
    units = UnitSystem(CUPS)
    node = texts.read("x.level + q(0.1, 'cup')")
    converted = counted(monkeypatch, UnitRegistry, 'normalize')
    values = {evaluation.checked_value(node, {'x.level': 1.0}, units) for _ in range(1000)}
    assert values == {1.025}
    assert len(converted) == 1
    # A registry with another scale converts for itself.
    other = UnitSystem({'cup': {'dimensions': {'volume': 1}, 'scale': 5}})
    assert evaluation.checked_value(node, {'x.level': 1.0}, other) == 1.5
    assert evaluation.checked_value(node, {'x.level': 1.0}, units) == 1.025
    assert len(converted) == 2


def test_each_literal_keeps_its_own_number():
    """Two literals whose numbers are equal are two nodes: a zero keeps its sign, and a number that
    is no quantity fails at each evaluation."""
    units = UnitSystem(CUPS)

    def literal(number):
        return expr.call('q', (expr.const(number), expr.const('cup')))

    plus = evaluation.checked_value(literal(0.0), {}, units)
    minus = evaluation.checked_value(literal(-0.0), {}, units)
    assert (str(plus), str(minus)) == ('0.0', '-0.0')
    assert evaluation.checked_value(literal(2), {}, units) == 0.5
    for _ in range(2):
        with pytest.raises(ExpressionError):
            evaluation.checked_value(literal(True), {}, units)
        with pytest.raises(ExpressionError):
            evaluation.checked_value(expr.call('q', (expr.const(1), expr.const('spoon'))), {}, units)


def test_a_registry_decides_one_time_whether_a_sum_is_of_literals(monkeypatch):
    units = UnitSystem(CUPS)
    node = texts.read("x.level + q(0.1, 'cup')")
    decided = counted(monkeypatch, comparisons.Comparisons, 'rounded_literal')
    for _ in range(1000):
        assert evaluation.checked_value(node, {'x.level': 1.0}, units) == 1.025
    assert len(decided) == 1
    # A sum of literals only is rounded one time, also where the names of the other sum are read.
    literal = texts.read('0.1 + 0.2')
    assert {evaluation.checked_value(literal, {}, units) for _ in range(1000)} == {0.3}
    assert len(decided) == 2
    # A new definition, or another comparison factor, can change the answer: it is asked again.
    units.comparisons.literals.clear()
    assert evaluation.checked_value(node, {'x.level': 1.0}, units) == 1.025
    assert len(decided) == 3
    units.comparisons.factor = units.comparisons.factor * 2
    assert evaluation.checked_value(node, {'x.level': 1.0}, units) == 1.025
    assert evaluation.checked_value(node, {'x.level': 1.0}, units) == 1.025
    assert len(decided) == 4


def test_a_sum_that_is_no_finite_number_is_not_asked(monkeypatch):
    units = UnitSystem({})
    decided = counted(monkeypatch, comparisons.Comparisons, 'rounded_literal')
    node = texts.read('x.a + x.b')
    assert evaluation.function(node)({'x.a': 1, 'x.b': 2}, units) == 3  # an integer is as it is
    assert decided == []


TANK = """scenario "A tank"
    horizon 6 h
yard:
    a: L = 10 L in [0,]
    b: L = 1 L in [0,]
    half = formula(this.a / 2 + this.b / 4)
    flow ab: this.a -> this.b
        request = formula(this.half / (5 h))
    flow out: this.b -> SINK
        request = formula(this.b / (2 h))
"""


class _Table(dict):
    """A table of schedules that keeps the keys that it is asked."""

    def __init__(self, *args):
        super().__init__(*args)
        self.asked = []

    def get(self, key, default=None):
        self.asked.append(key)
        return super().get(key, default)


def test_the_schedule_of_a_fixed_list_is_found_by_the_list_itself():
    model = compile_text(TANK, {'L': {'volume': 1}, 'h': {'time': 1}})
    run = Run(Plan.of(model.program, replace(model.configuration, method='sparse')))
    assert run.run().failure is None
    (way,) = {run.ways.instance_of(name) for name in ('yard.a', 'yard.b')}
    vector = way.vector
    names = ('yard.half', 'yard.ab.request', 'yard.out.request')
    values = vector.compiled(names)
    first = values(way.t, way.y)
    table = vector._schedules = _Table(vector._schedules)
    steps = vector.schedule(names)
    for _ in range(100):
        assert values(way.t, way.y).tolist() == first.tolist()
    # No read of the table hashes the names of the list again.
    assert not [key for key in table.asked if isinstance(key, tuple) and len(key) == len(names)]
    # An equal list that the vector does not hold has the same steps, and so has the list after the
    # schedules of a segment go (`forget`).
    assert vector.schedule(list(names)) is steps
    vector.forget()
    assert vector.schedule(names) == steps
    assert values(way.t, way.y).tolist() == first.tolist()
