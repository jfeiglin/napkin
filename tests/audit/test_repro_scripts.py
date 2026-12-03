"""The scripts of the reproductions of the audit of December 2026 (`docs/audit/repro/*.py`), with their
small programs copied here: a short window above a mark (3.2), a stock on its bound in a set of any size
(3.3), refusals of the plan (3.6), the two front ends (3.9), a declared solver over many stocks that
move (3.8) and the reference interpreter on a rising outflow (3.4).

A test that fails today is a strict xfail that names the section of the audit and the package of the
repair that changes its answer. Nothing is patched: the plan chooses each method itself.
"""

import math
from fractions import Fraction

import pytest
from scipy.optimize import brentq

from napkin.engine import read, run
from napkin.model.compile import compile_text
from napkin.model.language.problems import LanguageError
from napkin.program.build import (
    SINK,
    SOURCE,
    Builder,
    after,
    assign,
    endpoint,
    event,
    flow,
    formula,
    fsum,
    group_of,
    ifelse,
    input_,
    literal,
    local,
    named,
    param,
    q,
    reset_when,
    start,
    t,
    this,
    value,
    when,
)
from napkin.program.check import ProgramError
from napkin.program.config import Configuration, Request
from napkin.program.record import Key
from tests.audit.repro import CLOSE, MODELS, UNITS, message, values
from tests.reference.from_program import run_of, value_at, values_at


def xfail(reason):
    return pytest.mark.xfail(strict=True, reason=reason)


# window.py: a level that rises and falls once, fed from one stock or from two.
ENTER, LEAVE = 0.0004, 0.00025
WINDOW = 300 * 24.0


def level(when):
    return ENTER / (LEAVE - ENTER) * (math.exp(-ENTER * when) - math.exp(-LEAVE * when))


def slope(when):
    return ENTER / (LEAVE - ENTER) * (LEAVE * math.exp(-LEAVE * when) - ENTER * math.exp(-ENTER * when))


def window(kind, mark):
    b = Builder({'h': {'time': 1}})
    common = [
        input_('mark', '', 0.3),
        value('level', '', 0, scale=1),
        value('out', '', 0, scale=1),
        value('above', '', 0, scale=1),
        flow('go', this.level, this.out, request=formula(q(LEAVE, '1/h') * this.level)),
        flow(
            'count',
            SOURCE,
            this.above,
            request=formula(ifelse(this.level >= this.mark, q(1, '1/h'), q(0, '1/h'))),
        ),
    ]
    if kind == 'one':
        feeds = [
            value('feed', '', 1, scale=1),
            flow('come', this.feed, this.level, request=formula(q(ENTER, '1/h') * this.feed)),
        ]
    else:
        feeds = [
            value('feed_a', '', 0.5, scale=1),
            value('feed_b', '', 0.5, scale=1),
            flow('come_a', this.feed_a, this.level, request=formula(q(ENTER, '1/h') * this.feed_a)),
            flow('come_b', this.feed_b, this.level, request=formula(q(ENTER, '1/h') * this.feed_b)),
        ]
    b.table('cells', b.template('Cell', *common, *feeds), [{'mark': mark}])
    return b.finish()


@pytest.mark.parametrize(
    'kind',
    ['one', pytest.param('two', marks=xfail('audit 3.2; package R1'))],
    ids=['one_inflow', 'two_inflows'],
)
@pytest.mark.parametrize('depth', [2e-6, 2e-5])
def test_the_hours_of_a_level_above_a_mark_are_counted(kind, depth):
    """window.py. The level is above a mark `depth` below its peak for 12.649119 h (2e-6) or 40.000254 h
    (2e-5), and `count` counts these hours. The count is the time between the two roots, to the band
    of the run in time at each root: the comparison band of the level (change 29) over its slope there,
    and the crossing tolerance. The level comes through one inflow (Component today) or two (Sparse
    today): the count is the same."""
    peak = math.log(LEAVE / ENTER) / (LEAVE - ENTER)
    mark = level(peak) * (1 - depth)
    over = brentq(lambda when: level(when) - mark, 0.0, peak, xtol=1e-12)
    under = brentq(lambda when: level(when) - mark, peak, WINDOW, xtol=1e-12)
    configuration = Configuration(Request(WINDOW))
    numerics = configuration.numerics
    band = max(numerics.rtol, numerics.atol_factor) * max(1.0, mark)
    allowed = sum(band / abs(slope(root)) + numerics.crossing for root in (over, under))
    made = window(kind, mark)
    record = run(made, configuration)
    assert record.failure is None, message(record)
    (counted,) = values(made, record, 'cells[0].above', [WINDOW])
    assert counted == pytest.approx(under - over, abs=allowed)


# boundary_150.py: a chain a -> b -> c -> d whose rates read a.water, and `pad` more stocks that fill
# at a rate that reads it, all in one set.
def chain(pad):
    b = Builder(UNITS)
    b.entity('a', value('water', 'L', 100, lower=0))
    previous = 'a'
    for name, hours in (('b', 4), ('c', 2), ('d', 1)):
        b.entity(
            name,
            value('water', 'L', 0, lower=0),
            flow(
                'fill', named(previous).water, this.water, request=formula(named('a').water / q(hours, 'h'))
            ),
        )
        previous = name
    for i in range(pad):
        b.entity(
            f'p{i}',
            value('water', 'L', 0, lower=0),
            flow('fill', SOURCE, this.water, request=formula(named('a').water / q(8, 'h'))),
        )
    return b.finish()


@pytest.mark.parametrize('pad', [pytest.param(146, marks=xfail('audit 3.3; package L3')), 147])
def test_a_chain_on_its_bounds_has_one_answer_at_any_size_of_its_set(pad):
    """boundary_150.py. b and c are empty between two flows whose requests read a.water. Local sharing
    raises each inflow of an empty stock to what its outflow asks (D15), so the three flows of the chain
    run at a.water / 1 h: a = 100 e^(-t) L, b = c = 0 L, d = 100 (1 - e^(-t)) L. 146 or 147 more stocks
    make a set of 150 stocks (Component today) or 151 (Sparse today): the answer is the same."""
    program = chain(pad)
    record = run(program, Configuration(Request(0.25)))
    assert record.failure is None, message(record)
    found = [values(program, record, f'{name}.water', [0.25])[0] for name in 'abcd']
    a = 100 * math.exp(-0.25)
    assert found == pytest.approx([a, 0, 0, 100 - a], **CLOSE)


FACTORS = (1, 2, 1, 3)
KEYS = (('s0', 'water'), ('s1', 'water'), ('ops', 'seen'), ('ops', 'again'), ('ops', 'noted'))


def seed_38():
    """The network of seed 38 of `tests/engine/test_clock_moments.py`, written out."""
    b = Builder(UNITS)
    readings = b.template('Reading', input_('hour', 'h', 0), input_('factor', '', 1))
    b.table('readings', readings, [{'hour': hour, 'factor': factor} for hour, factor in enumerate(FACTORS)])
    b.entity('s0', value('water', 'L', 2, lower=0, upper=10, outflow=endpoint(capacity=None)))
    b.entity('s1', value('water', 'L', 0, lower=0, upper=None, outflow=endpoint(capacity=None)))
    water = named('s1').water
    asked = formula(ifelse(water <= q(4, 'L'), q(1, 'L/h'), q(Fraction(1, 2), 'L/h')))
    b.entity('f0', flow('pipe', named('s0').water, water, request=asked))
    picked, watched, at = water.inflow.actual_rate, water.outflow.actual_rate, q(2, 'h')
    b.entity(
        'ops',
        value('seen', 'L/h', -1),
        value('again', 'L/h', -1),
        value('noted', 'L/h', -1),
        value('twice', 'L/h', formula(picked * 2)),
        event('look', after(q(3, 'h'), assign(this.seen, picked))),
        event(
            'deliver',
            flow('pipe', water, SINK, request=q(1, 'L/h')),
            after(q(1, 'h')),
            when(t >= at, start(this.deliver), reset=reset_when(False)),
        ),
        event(
            'note',
            param('copy', 'L/h'),
            after(q(0, 'h'), assign(named('ops').noted, local.copy)),
            when(t >= at, start(this.note, watched), reset=reset_when(False)),
        ),
    )
    b.setup(start(named('ops').look))
    return b.finish()


@xfail('audit 3.3; package L3')
def test_a_network_of_the_clock_moments_completes_and_agrees_with_the_reference():
    """component_refusals.py. s0 (2 L) drains into s1 at 1 L/h while s1 is at or below 4 L, so s0 is
    empty at 2 h. Then the occurrence of `deliver` drains s1 at 1 L/h for 1 h: s0 = max(0, 2 - t) L,
    and s1 = t L to 2 h, 4 - t L to 3 h, then 1 L. The run completes (the plan gives the set to
    Component today) and agrees with the reference interpreter at each quarter of an hour."""
    program, configuration = seed_38(), Configuration(Request(4))
    keys = [Key(owner, (name,)) for owner, name in KEYS]
    oracle, failed = run_of(program, configuration, [])
    assert failed is None
    record = run(program, configuration)
    assert record.failure is None, message(record)
    times = [Fraction(k, 4) for k in range(17)]
    expected = values_at(oracle, program, keys, times)
    assert expected[keys[0]] == [max(Fraction(0), 2 - time) for time in times]
    assert expected[keys[1]] == [time if time <= 2 else max(4 - time, Fraction(1)) for time in times]
    found = read(record, program, keys, [float(time) for time in times])
    for key, row in zip(keys, found, strict=True):
        wanted = [float(number) for number in expected[key]]
        assert list(row.values) == pytest.approx(wanted, **CLOSE), str(key)


# uncaught_refusals.py: three programs that the check of a program accepts and the plan refuses.
def formula_reads_a_capacity_left_out():
    b = Builder(UNITS)
    b.entity('s0', value('water', 'L', 10, lower=0, upper=10))
    b.entity('a', flow('pipe', named('s0').water, SINK, request=q(3, 'L/h')))
    b.entity('m', value('seen', 'L/h', formula(named('a').pipe.capacity)))
    return b.finish()


def stage_reads_a_capacity_left_out():
    b = Builder(UNITS)
    b.entity('s0', value('water', 'L', 10, lower=0, upper=10))
    b.entity('a', flow('pipe', named('s0').water, SINK, request=q(3, 'L/h')))
    b.entity(
        'ops',
        value('kept', 'L/h', 0),
        event('look', after(q(1, 'h'), assign(this.kept, named('a').pipe.capacity))),
    )
    b.setup(start(named('ops').look))
    return b.finish()


def stage_assigns_a_collection():
    b = Builder(UNITS)
    pump = b.template('Pump', input_('rate', 'L/h', 1))
    b.member(pump, 'p1')
    b.member(pump, 'p2')
    b.entity(
        'station',
        value('pumps', group_of('Pump'), literal(named('p1'), named('p2'))),
        value('total', 'L/h', formula(fsum(this.pumps.rate))),
        event('drop', after(q(1, 'h'), assign(this.pumps, literal(named('p1'))))),
    )
    return b.finish()


@xfail('audit 3.6; package V2')
@pytest.mark.parametrize(
    'make', [formula_reads_a_capacity_left_out, stage_reads_a_capacity_left_out, stage_assigns_a_collection]
)
def test_a_refusal_of_the_plan_is_a_failure_of_a_named_kind(make):
    """uncaught_refusals.py. The check of a program accepts each program, and the plan refuses it. The
    run ends with a recorded failure that names its kind: no exception leaves `run()`."""
    record = run(make(), Configuration(Request(4)))
    assert record.failure is not None
    assert record.failure.detail('kind')


# front_ends.py: a value that adds litres to hours.
FRONT_ENDS = """\
scenario "A tank"
    horizon 2 h

tank:
    water: L = 8 L + 1 h in [0 L, 20 L]
    mixed = formula(this.water + 2 h)

clinic:
    flow delivery: tank.water -> SINK
        request = 3 L/h
"""


@xfail('audit 3.9; package F2')
def test_the_builder_refuses_a_sum_of_litres_and_hours():
    """front_ends.py. A model text and a program that a test builds have one set of rules
    (compiler.md): `Builder.finish` refuses `8 L + 1 h` as the compiler does."""
    with pytest.raises(ProgramError):
        b = Builder(UNITS)
        tank = b.entity(
            'tank',
            value('water', 'L', q(8, 'L') + q(1, 'h'), lower=0, upper=20),
            value('mixed', 'L', formula(this.water + q(2, 'h'))),
        )
        b.entity('clinic', flow('delivery', tank.water, SINK, request=q(3, 'L/h')))
        b.finish()


def test_the_compiler_refuses_a_sum_of_litres_and_hours():
    """front_ends.py: the compiler of model text refuses `8 L + 1 h` for its units."""
    with pytest.raises(LanguageError) as refused:
        compile_text(FRONT_ENDS, UNITS)
    assert {problem.code for problem in refused.value.problems} == {'unit'}


def staffing(count):
    """A solver that gives care the sum of `count` stocks of 10 h, each drained at 1 h/h."""
    stocks = ''.join(f'    s{k}: h = 10 h in [0 h,]\n' for k in range(count))
    flows = ''.join(f'    flow leave{k}: this.s{k} -> SINK\n        request = 1 h/h\n' for k in range(count))
    total = ' + '.join(f'this.s{k}' for k in range(count))
    return compile_text(
        'scenario "A solver whose input is the sum of stocks that drain"\n'
        '    horizon 2 h\n\n'
        'clinic:\n'
        f'{stocks}{flows}'
        f'    total = formula({total})\n'
        '    staffing = solver:\n'
        '        inputs:\n'
        '            available = this.total\n'
        '        solve_for:\n'
        '            care: h in [0 h, available]\n'
        '        objective:\n'
        '            maximize(care)\n',
        UNITS,
    )


@pytest.mark.parametrize('count', [20, pytest.param(21, marks=xfail('audit 3.8; package R1'))])
def test_a_declared_solver_reads_any_number_of_stocks_that_move(count):
    """Change 3: no limit of size stops a run. The solver's problem reads `count` stocks that move
    (MovingDeclared), and gives care their sum: count (10 - t) h."""
    model = staffing(count)
    record = run(model.program, model.configuration)
    assert record.failure is None, message(record)
    care = values(model.program, record, 'clinic.staffing.care', [0, 1, 2])
    assert care == pytest.approx([count * (10 - time) for time in (0, 1, 2)], **CLOSE)


@pytest.mark.parametrize('core', [False, True], ids=['pulse_three_answers', 'core'])
def test_the_reference_interpreter_moves_a_stock_off_its_bound_with_a_rising_outflow(core):
    """oracle_rises.py. x starts on its bound of 0 L, and its inflow of 2 L/h moves it off at once.
    `down` asks 0.2 t L/h, which rises from 0: it takes from the start, so x = 2t - t^2/10 L and seen
    counts the 2 h above the mark. `core` is the model without seen and its flow."""
    text = (MODELS / 'pulse_three_answers.scn').read_text(encoding='utf-8')
    if core:
        kept = text.split('    flow mark:')[0].splitlines(keepends=True)
        text = ''.join(line for line in kept if not line.startswith('    seen:'))
    model = compile_text(text, UNITS)
    oracle, failure = run_of(model.program, model.configuration)
    assert failure is None
    times = (1, 5, 10, 19)

    def exact(*steps):
        return [value_at(oracle, model.program, Key('tank', steps), time) for time in times]

    assert exact('x') == [Fraction(19, 10), Fraction(15, 2), 10, Fraction(19, 10)]
    assert exact('down', 'actual_rate') == [Fraction(1, 5), 1, 2, Fraction(19, 5)]
    if not core:
        assert exact('seen') == [0, 0, 1, 2]
        record = run(model.program, model.configuration)
        assert values(model.program, record, 'tank.x', times) == pytest.approx(
            [float(x) for x in exact('x')], **CLOSE
        )
        assert values(model.program, record, 'tank.seen', times) == pytest.approx([0, 0, 1, 2], **CLOSE)
