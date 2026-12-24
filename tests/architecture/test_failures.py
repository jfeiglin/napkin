"""Every kind of failure is documented, and a fault of the engine is never an answer.

docs/engine/README.md, "When a run stops": "A run that cannot continue stops with a named failure", with
the table of the kinds (`failures.KINDS`). And: "A check of the engine on its own work that fails raises
an `InternalFault`, a defect of the engine that only the boundary of a run takes [...] The engine asserts
nothing (no `assert` and no `AssertionError`), and it raises a `ValueError` only where a public function
refuses an argument."
"""

import ast
import importlib
import pickle
import re
from pathlib import Path

import pytest

from napkin.core.errors import ExpressionError
from napkin.engine import KINDS, InternalFault, SimulationError, kind_of, methods_for, run
from napkin.engine.timeline import Plan
from napkin.engine.timeline.books import Books
from napkin.engine.timeline.ways import Ways
from napkin.program import build
from napkin.program.config import Configuration, Request

ROOT = Path(__file__).resolve().parents[2]
ENGINE = ROOT / 'napkin' / 'engine'

ARGUMENT, FAULT, PLAIN = 'makes a ValueError', 'catches a fault of the engine', 'catches a plain error'
# What the scan finds and allows: (the module, where it is, what it does) -> why; `*` is the whole module.
# Any other `ValueError` is a check of the engine on its own work. Any other handler of a fault hides it,
# and any other handler that takes a failure of the model and a plain error of Python (`ValueError`,
# `LookupError`) can take a defect of the engine for an answer.
ALLOWED = {
    ('__init__.py', 'chosen', ARGUMENT): 'a NAPKIN_ENGINE that names no engine',
    ('estimators.py', 'mean_interval', ARGUMENT): 'fewer than two samples',
    ('estimators.py', 'quantile_interval', ARGUMENT): 'a quantile outside 0 to 1',
    ('failures.py', 'SimulationError.__init__', ARGUMENT): 'a kind that KINDS does not have',
    ('field.py', 'Field.__init__', ARGUMENT): 'a program whose rates the field does not read',
    ('reports.py', 'Lag.__post_init__', ARGUMENT): 'a lag that is no interval of delays',
    ('reports.py', 'report', ARGUMENT): 'a time outside the run, or a lag of a path that it does not read',
    (
        'sampling.py',
        'SamplingSettings.__post_init__',
        ARGUMENT,
    ): 'a number of samples or a seed outside its range',
    ('studies.py', 'configurations', ARGUMENT): 'runs that are a text, or that name a run two times',
    ('studies.py', 'run_all', ARGUMENT): 'a number of jobs that is no whole number from 1',
    (
        'uncertainty.py',
        'monte_carlo',
        ARGUMENT,
    ): 'a study of no path or at no time, or a time outside the run',
    ('solve/failures.py', '*', ARGUMENT): 'the solve library refuses an argument: it has failures of its own',
    ('solve/problem.py', '*', ARGUMENT): 'the solve library refuses an argument: it has failures of its own',
    ('timeline/__init__.py', 'run', FAULT): 'the boundary of a run at its plan (`run.refused`)',
    ('timeline/run.py', 'Run._go', FAULT): 'the boundary of a run',
    ('continuous/rate_guard.py', '*', PLAIN): 'a proof of a bound gives up, and the step goes on without it',
    ('timeline/declared.py', 'MovingDeclared._select.fields.slope.changes', PLAIN): (
        'a probe of a switch gives up where a side has no answer'
    ),
    ('timeline/former.py', 'Former.same', PLAIN): (
        'a kept problem that cannot be read is formed again, which raises the same error'
    ),
}


def _found(tree, scope):
    """{(where, what)} of each break of the rules in a module: a failure with no kind of KINDS, or of the
    kind `internal`, which an `InternalFault` alone has; an assertion; a `ValueError` that it makes; and
    a handler of a fault, or of a failure of the model that takes a plain error of Python too. The
    classes of a handler are those that its names hold at run time (`scope`)."""
    found = set()

    def visit(node, where):
        if isinstance(node, ast.FunctionDef | ast.ClassDef):
            where = f'{where}.{node.name}'.strip('.')
        kind = None
        if isinstance(node, ast.Call) and ast.unparse(node.func).endswith('SimulationError'):
            given = [each.value for each in node.keywords if each.arg == 'kind']
            kind = getattr(given[0], 'value', 'outside') if given else 'none'  # a name: its class tests it
        elif (
            isinstance(node, ast.Tuple)
            and len(node.elts) == 2
            and getattr(node.elts[0], 'value', 0) == 'kind'
        ):
            kind = getattr(node.elts[1], 'value', 'outside')  # an entry that a record writes itself
        if isinstance(kind, str) and (kind == 'internal' or kind not in KINDS):
            found.add((where, f'the kind {kind}'))
        if isinstance(node, ast.Assert) or getattr(node, 'id', None) == 'AssertionError':
            found.add((where, 'asserts'))
        made = node.func if isinstance(node, ast.Call) else node.exc if isinstance(node, ast.Raise) else None
        if getattr(made, 'id', None) == 'ValueError':
            found.add((where, ARGUMENT))
        if isinstance(node, ast.ExceptHandler) and node.type is not None:
            try:
                caught = eval(ast.unparse(node.type), dict(scope))
            except NameError:
                caught = ()  # an attribute of an instance, which a caller gives
            caught = tuple(
                set(caught if isinstance(caught, tuple) else (caught,)) - {Exception, BaseException}
            )
            if issubclass(InternalFault, caught):
                found.add((where, FAULT))
            if all(issubclass(each, caught) for each in (SimulationError, ExpressionError)) and any(
                issubclass(each, caught) for each in (ValueError, LookupError, KeyError)
            ):
                found.add((where, PLAIN))
        for child in ast.iter_child_nodes(node):
            visit(child, where)

    visit(tree, '')
    return found


def test_the_engine_hides_no_fault_and_each_failure_has_a_kind():
    found = set()
    for path in sorted(ENGINE.rglob('*.py')):
        name = path.relative_to(ENGINE).as_posix()
        module = '.'.join(path.relative_to(ROOT).with_suffix('').parts).removesuffix('.__init__')
        scope = vars(importlib.import_module(module))
        found |= {(name, where, what) for where, what in _found(ast.parse(path.read_text()), scope)}
    found = {
        each if each in ALLOWED else (each[0], '*', each[2]) if (each[0], '*', each[2]) in ALLOWED else each
        for each in found
    }
    assert sorted(found ^ set(ALLOWED)) == []  # an entry with nothing to allow leaves the table too


def test_the_scan_finds_each_break():
    text = """
READ = (ExpressionError, LookupError, SimulationError)
def kinds(x):
    raise SimulationError('a', kind='no such kind')
def internal(x):
    raise SimulationError('a', kind='internal')
def entry(x):
    return Entry(('kind', 'no such kind'))
def check(x):
    assert x
def argument(x):
    raise ValueError('a')
def hidden(x):
    try: f()
    except InternalFault: return None
def plain(x):
    try: f()
    except READ: return None
def right(x):
    try: raise SimulationError('a', kind='frozen')
    except (ExpressionError, SimulationError, ArithmeticError): raise InternalFault('a')
"""
    scope = {
        'ExpressionError': ExpressionError,
        'SimulationError': SimulationError,
        'InternalFault': InternalFault,
    }
    assert _found(ast.parse(text), scope | {'READ': (ExpressionError, LookupError, SimulationError)}) == {
        ('kinds', 'the kind no such kind'),
        ('internal', 'the kind internal'),
        ('entry', 'the kind no such kind'),
        ('check', 'asserts'),
        ('argument', ARGUMENT),
        ('hidden', FAULT),
        ('plain', PLAIN),
    }


def test_the_engine_docs_give_each_kind_with_its_words():
    text = (ROOT / 'docs' / 'engine' / 'README.md').read_text()
    section = text.split('\n## When a run stops\n', 1)[1].split('\n## ', 1)[0]
    rows = re.findall(r'^\| `([a-z_]+)` \| (.+) \|$', section, flags=re.MULTILINE)
    assert rows == list(KINDS.items())


def test_a_failure_needs_a_kind_of_kinds():
    with pytest.raises(TypeError):
        SimulationError('a failure')
    with pytest.raises(ValueError, match="no failure has the kind 'no such kind'"):
        SimulationError('a failure', kind='no such kind')
    error = SimulationError('a failure', kind='frozen', details={'violations': (('a', 'inflow', 'b'),)})
    assert (str(error), error.kind, error.details) == (
        'a failure',
        'frozen',
        {'violations': (('a', 'inflow', 'b'),)},
    )
    assert error.diagnostics == [{'severity': 'error', 'message': 'a failure'}]
    assert SimulationError('a failure', kind='internal').details == {}


def test_a_failure_goes_through_pickle_whole():
    """A run in a process of a pool gives its failure back through pickle (`study._pool`)."""
    error = SimulationError('a failure', [{'code': 'x'}], kind='frozen', details={'violations': ((1, 2, 3),)})
    copy = pickle.loads(pickle.dumps(error))
    assert type(copy) is SimulationError
    assert (str(copy), copy.kind, copy.details, copy.diagnostics) == (
        str(error),
        error.kind,
        error.details,
        error.diagnostics,
    )


def test_a_fault_of_the_engine_is_no_error_that_a_handler_of_the_engine_catches():
    """A fault is no failure of a run and no error that the engine catches to choose what it does next;
    it has the kind `internal`, and what a failure gives to the record and to a report; it goes
    through pickle whole (`study._pool`)."""
    fault = InternalFault('a defect')
    assert not isinstance(fault, SimulationError | ValueError | ArithmeticError | LookupError | RuntimeError)
    assert (kind_of(fault), fault.kind, fault.details) == ('internal', 'internal', {})
    assert fault.diagnostics == [{'severity': 'error', 'message': 'a defect'}]
    copy = pickle.loads(pickle.dumps(fault))
    assert type(copy) is InternalFault
    assert (str(copy), copy.kind, copy.details, copy.diagnostics) == (
        str(fault),
        fault.kind,
        fault.details,
        fault.diagnostics,
    )


def _tank():
    """A builder of a tank of 10 L, and of a pipe out of it at 3 L/h."""
    builder = build.Builder({'L': {'volume': 1}, 'h': {'time': 1}})
    builder.entity('s0', build.value('water', 'L', 10, lower=0, upper=10))
    builder.entity('a', build.flow('pipe', build.named('s0').water, build.SINK, request=build.q(3, 'L/h')))
    return builder


def test_a_fault_that_a_run_meets_stops_it_there_with_the_kind_internal(monkeypatch):
    """The boundary of a run (`Run._go`) gives a fault of the engine that the run meets as it goes as
    the failure of the run, of the kind `internal`, with the record so far."""
    program, configuration = _tank().finish(), Configuration(Request(4))
    whole = run(program, configuration)
    assert whole.failure is None
    step = Books.step

    def failing(self, t):
        if t > 0:
            raise InternalFault('the books fail')
        step(self, t)

    monkeypatch.setattr(Books, 'step', failing)
    record = run(program, configuration)
    failure = record.failure
    assert failure.t > 0 and (failure.kind, failure.detail('kind')) == ('failure', 'internal')
    assert record.histories and record.trace[-1] == failure


def test_a_check_of_the_plan_that_fails_stops_the_run_at_0_h_with_the_kind_internal():
    """A formula reads a path that names nothing: the check of a program refuses it, and a test gives
    the plan the program unchecked (`Builder.program`). The plan finds it in its check of what the
    check of the program holds: a fault of the engine, not a refusal of the plan, which leaves
    `Plan.of` as it is. A run gives it as its failure, of the kind `internal`, at 0 h with no history
    (`run.refused`), as it gives any other failure of its plan."""
    builder = _tank()
    builder.entity('m', build.value('seen', 'L', build.formula(build.named('nobody').water)))
    program, configuration = builder.program(), Configuration(Request(4))
    with pytest.raises(InternalFault) as stopped:
        Plan.of(program, configuration)
    assert 'm.seen' in str(stopped.value)
    record = run(program, configuration)
    failure = record.failure
    assert (failure.t, failure.kind, failure.detail('kind')) == (0, 'failure', 'internal')
    assert 'm.seen' in failure.detail('message')
    assert record.histories == () and record.trace == (failure,)


def test_a_check_of_the_engine_that_fails_is_no_method_that_cannot_hold_a_set(monkeypatch):
    """`methods_for` leaves out a method that cannot hold a set, as `Ways.placed` says. A fault of the
    engine is no limit of the method: it leaves `methods_for` as it is."""
    program, configuration = _tank().finish(), Configuration(Request(4))
    assert methods_for(program, configuration)['a.pipe']

    def placed(self, sets):
        raise InternalFault('a set cannot start')

    monkeypatch.setattr(Ways, 'placed', placed)
    with pytest.raises(InternalFault):
        methods_for(program, configuration)
