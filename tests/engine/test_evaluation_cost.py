"""What one evaluation of an expression costs beside its arithmetic.

An evaluation of the engine passes the same doors each time: the function of its node
(`core/evaluation.function`), the read of its names (`timeline/reads.lazily`), the conversion of each
unit literal (`UnitRegistry.normalize`), the rounding of each sum (`Comparisons.literal_sum`) and,
for the values of a set, the schedule of its names (`Vector.schedule`). Each door did work again
that it had done:

- The function of a node that is kept took a lock and moved the node to the end of the table. It
  now takes it from the table: the table drops its oldest function when it is full, with no walk
  over the table.
- `lazily` passed the checks of a source that a program writes (a text, a number, a set of units
  that is no registry) before each evaluation. It now gives the node to `checked_value`, with the
  same failures. The reader of a record and the held piece of a formula read through it too.
- A unit literal (`0.1 cup`, `-0.1 cup`, `1/3 cup`) was converted at each evaluation, through the
  decimal of its number, by the function of a node and by the evaluator of many instances
  (`core/arrays`). A registry now converts a literal one time, and keeps the number by the node of
  the literal.
- A sum asked at each evaluation whether its operands are all literals. A registry now decides
  that one time for a node, until a definition or the comparison factor changes.
- The schedule of a fixed list of names was found by the list each time, which reads each name of
  it. A vector now finds it by the list itself.
"""

import threading
from collections import Counter
from dataclasses import replace
from weakref import ref

import numpy as np
import pytest

from napkin.core import arrays, comparisons, evaluation, expr
from napkin.core.errors import ExpressionError
from napkin.core.units import UnitRegistry, UnitSystem
from napkin.engine.timeline import Plan, Run, reads, record, sparse
from napkin.engine.timeline.record import Reader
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


def test_the_table_drops_its_oldest_function_with_no_walk(monkeypatch):
    """At its limit the table drops its oldest function for each function that it makes. A table that
    finds its oldest entry by a walk from its first walks over each entry that it dropped since it
    last grew: at the limit of 65,536 functions, up to about 109,000 for each new function, which
    costs more than to make the function."""
    walks = []

    class Walked(type(evaluation._FUNCTIONS)):
        def __iter__(self):
            walks.append(len(self))
            return super().__iter__()

    table = Walked()
    monkeypatch.setattr(evaluation, '_FUNCTIONS', table)
    monkeypatch.setattr(evaluation, 'LIMIT', 4)
    made = [texts.read(f'x.level * {k}') for k in range(2, 50)]
    for node in made:
        evaluation.function(node)
    assert walks == []
    assert list(table) == made[-4:]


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


# The numbers of a unit literal, as a text and a builder write them (`expr.written`, `build.q`), with
# their values in Python: one constant, a number below zero (`-0.1` is `-(0.1)`), and a fraction,
# the quotient of two whole numbers (as the lowering writes a decimal with more digits than its
# float). A product of constants is a unit literal too.
NUMBERS = {'0.1': 0.1, '-0.1': -0.1, '1 / 3': 1 / 3, '2 * 0.05': 2 * 0.05}


def _one_instance(node, units):
    return evaluation.checked_value(node, {'x.level': 1.0}, units)


def _many_instances(node, units):
    return arrays.values(node, {'x.level': np.array([1.0, 2.0])}, units, 2).tolist()


@pytest.mark.parametrize('number', NUMBERS, ids=list(NUMBERS))
@pytest.mark.parametrize('evaluate', [_one_instance, _many_instances], ids=['one instance', 'arrays'])
def test_a_registry_converts_a_unit_literal_one_time(monkeypatch, number, evaluate):
    """The function of a node and the evaluator of many instances (`core/arrays`, which the method
    of a family uses) each convert the literal one time for a registry, to the number that a
    conversion at each evaluation gave."""
    units = UnitSystem(CUPS)
    node = texts.read(f"x.level + q({number}, 'cup')")
    level = 1.0 if evaluate is _one_instance else np.array([1.0, 2.0])
    expected = np.add(level, UnitSystem(CUPS).normalize(NUMBERS[number], 'cup')).tolist()
    converted = counted(monkeypatch, UnitRegistry, 'normalize')
    values = [evaluate(node, units) for _ in range(1000)]
    assert all(value == expected for value in values)
    assert len(converted) == 1
    # A registry with another scale converts for itself.
    other = UnitSystem({'cup': {'dimensions': {'volume': 1}, 'scale': 5}})
    evaluate(node, other)
    assert evaluate(node, units) == expected
    assert len(converted) == 2


def test_the_two_evaluators_share_the_number_of_a_literal(monkeypatch):
    """A registry keeps one number for a literal, whichever evaluator converted it."""
    units = UnitSystem(CUPS)
    converted = counted(monkeypatch, UnitRegistry, 'normalize')
    for number in NUMBERS:
        node = texts.read(f"x.level + q({number}, 'cup')")
        first = _many_instances(node, units)
        assert [_one_instance(node, units), _many_instances(node, units)[1]] == first
    assert len(converted) == len(NUMBERS)


def test_each_literal_keeps_its_own_number():
    """Two literals whose numbers are equal are two nodes: a zero keeps its sign. A number that is no
    quantity, a unit that the registry does not have and a number whose computation fails each fail
    at each evaluation, and the registry keeps none of them."""
    units = UnitSystem(CUPS)

    def literal(number):
        return expr.call('q', (number, expr.const('cup')))

    plus = evaluation.checked_value(literal(expr.const(0.0)), {}, units)
    minus = evaluation.checked_value(literal(expr.const(-0.0)), {}, units)
    written = evaluation.checked_value(literal(expr.written(-0.0)), {}, units)
    assert (str(plus), str(minus), str(written)) == ('0.0', '-0.0', '-0.0')
    assert evaluation.checked_value(literal(expr.const(2)), {}, units) == 0.5
    for _ in range(2):
        with pytest.raises(ExpressionError):
            evaluation.checked_value(literal(expr.const(True)), {}, units)
        with pytest.raises(ExpressionError):
            evaluation.checked_value(expr.call('q', (expr.const(1), expr.const('spoon'))), {}, units)
        with pytest.raises(ExpressionError) as failure:
            evaluation.checked_value(literal(texts.read('1 / 0')), {}, units)
        assert isinstance(failure.value.__cause__, ZeroDivisionError)
    assert sorted(map(str, units.converted.values())) == ['-0.0', '-0.0', '0.0', '0.5']


def test_a_literal_is_found_by_its_structure_and_fails_where_it_is_computed():
    """The function of a node finds a unit literal by the structure of its node, and computes nothing
    of it when it is made. A number beyond the range of a float, on a side of a choice that an
    evaluation does not take, fails nothing; where an evaluation takes that side, it fails there, at
    each evaluation, and the registry keeps nothing of it."""
    units = UnitSystem(CUPS)
    far = expr.call('q', (expr.const(10**400), expr.const('cup')))
    node = expr.if_else(texts.read('x > 0'), expr.const(1.0), far)
    assert evaluation.checked_value(node, {'x': 1}, units) == 1.0
    assert evaluation.program([], [node])({'x': 1}, units) == (1.0,)
    for _ in range(2):
        with pytest.raises(ExpressionError) as failure:
            evaluation.checked_value(node, {'x': -1}, units)
        assert isinstance(failure.value.__cause__, OverflowError)
    assert units.converted == {}


RECORDED = """scenario "A tank"
    horizon 6 h
yard:
    a: L = 10 L in [0,]
    b: L = 1 L in [0,]
    c: L = 3 L in [0,]
    half = formula(this.a / 2 + -0.1 cup)
    third = formula(this.c + 0.10000000000000000000001 cup)
    flow ab: this.a -> this.b
        request = formula(this.half / (5 h))
    flow leak: SOURCE -> SINK
        request = formula(this.third / (10 h))
        capacity = 100 L/h
"""
RECORDED_UNITS = {'L': {'volume': 1}, 'cup': ({'volume': 1}, 0.25), 'h': {'time': 1}}


def _recorded():
    model = compile_text(RECORDED, RECORDED_UNITS)
    plan = Plan.of(model.program, replace(model.configuration, method='sparse'))
    # The model writes `-0.1 cup` as the negation of a number, and its decimal of 23 digits as the
    # quotient of two whole numbers.
    for name, kind in (('yard.half', expr.Unary), ('yard.third', expr.Binary)):
        (literal,) = [part for part in expr.walk(plan.values[name].node) if isinstance(part, expr.Call)]
        assert isinstance(literal.args[0], kind)
    return model, plan


def test_a_run_and_the_reader_of_its_record_convert_a_unit_literal_one_time(monkeypatch):
    """Each registry of a run and of the reader of its record converts each unit literal one time,
    however many times it evaluates the formula: the reader evaluates both formulas at 61 times."""
    model, plan = _recorded()
    converted = counted(monkeypatch, UnitRegistry, 'normalize')
    result = Run(plan).run()
    assert result.failure is None
    reader = Reader(result, model.program)
    for k in range(61):
        reader.at('yard.half', k / 10)
        reader.at('yard.third', k / 10)
    literals = Counter((id(registry), value, unit) for registry, value, unit in converted if unit == 'cup')
    assert {(value, unit) for _, value, unit in literals} == {(-0.1, 'cup'), (0.1, 'cup')}
    assert any(key[0] == id(reader.units) for key in literals)
    assert set(literals.values()) == {1}


def test_the_record_reads_a_formula_through_lazily(monkeypatch):
    """The reader of a record and the held piece of a formula of the recorder (a formula whose inputs
    all hold at its start) read the names of a formula through `reads.lazily`. They wrote its old
    body out, with the checks of a source that a program writes (`expressions.evaluate`) at each
    evaluation."""
    model, plan = _recorded()
    through = counted(monkeypatch, record, 'evaluate')
    held = counted(monkeypatch, record, '_held_formula')
    result = Run(plan).run()
    reader = Reader(result, model.program)
    for k in range(61):
        reader.at('yard.half', k / 10)
        reader.at('yard.third', k / 10)
    assert held
    assert [args for args in through if isinstance(args[0], expr.Node)] == []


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
    units.comparisons.invalidate_definitions()
    assert evaluation.checked_value(node, {'x.level': 1.0}, units) == 1.025
    assert len(decided) == 3
    units.comparisons.factor = units.comparisons.factor * 2
    assert evaluation.checked_value(node, {'x.level': 1.0}, units) == 1.025
    assert evaluation.checked_value(node, {'x.level': 1.0}, units) == 1.025
    assert len(decided) == 4


def test_a_known_nonliteral_sum_returns_without_examining_each_rounded_result(monkeypatch):
    policy = UnitSystem({}).comparisons
    node = texts.read('x.a + x.b')
    assert policy.literal_sum(node, 1.0) == 1.0
    checks = counted(monkeypatch, comparisons.math, 'isfinite')
    for result in (2.0, 0.0, -1.0, float('inf')):
        assert policy.literal_sum(node, result) is result
    assert policy.literal_sum(node, None) is None
    assert not checks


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


def test_a_successful_sparse_probe_releases_its_state_without_a_collection():
    model = compile_text(TANK, {'L': {'volume': 1}, 'h': {'time': 1}})
    run = Run(Plan.of(model.program, replace(model.configuration, method='sparse')))
    assert run.run().failure is None
    way = run.ways.instance_of('yard.a')
    state = way.y.copy()
    previous = ref(state)
    probe = sparse._Evaluation(way.vector, way.t, state)
    assert probe.value('yard.half') == way.level_at('yard.a', way.t) / 2 + way.level_at('yard.b', way.t) / 4
    del probe, state
    assert previous() is None
