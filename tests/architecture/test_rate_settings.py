"""Every method uses the same sign checks. A moving method only samples for the shared search."""

import ast
import inspect
import textwrap
from pathlib import Path

import pytest

from napkin.engine import failures, requests
from napkin.engine.continuous import loop
from napkin.engine.timeline.declared import MovingDeclared
from napkin.engine.timeline.sparse import Sparse


def test_only_the_setting_validator_rejects_a_bad_setting():
    engine = Path(requests.__file__).parent
    owners = {
        path
        for path in engine.rglob('*.py')
        for node in ast.walk(ast.parse(path.read_text()))
        if isinstance(node, ast.keyword)
        and node.arg == 'kind'
        and isinstance(node.value, ast.Constant)
        and node.value.value == 'bad_setting'
    }
    assert owners == {Path(requests.__file__)}


def test_the_request_watches_delegate_the_search_to_the_integration_loop():
    for watch in (Sparse._breaches, MovingDeclared._breaches):
        tree = ast.parse(textwrap.dedent(inspect.getsource(watch)))
        calls = {ast.unparse(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
        assert 'loop.first_breach' in calls
        assert not {'first_change', 'loop.reads'} & calls


def test_the_search_samples_each_time_once_and_names_the_first_breach():
    samples = set()

    def sample(t):
        assert t not in samples
        samples.add(t)
        if t == 1:
            raise ArithmeticError('an observation can be unavailable')
        return 'fill' if t > 1.5 else None

    ((time, name, kind),) = loop.first_breach(sample, 0, 3, 1, 1e-8)
    assert 1.5 < time <= 1.5 + 1e-8
    assert (name, kind) == ('fill', 'request')
    assert max(samples) == 2


def _independent_settings(source, registry=False):
    """A method can store request columns and read individual roles. The network owns
    the validation, whole-column sign masks and endpoint maxima. A free pipe has no exemption."""
    reserved = {'zero_or_more', 'within_band', 'REQUEST_MOST', 'free_pipe', 'free_caps', 'unbanded'}
    tree = ast.parse(source)
    modules = {
        name.asname or name.name
        for statement in ast.walk(tree)
        if isinstance(statement, (ast.Import, ast.ImportFrom))
        for name in statement.names
        if name.name.split('.')[-1] == 'requests'
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            module = (node.module or '').split('.')[-1]
            for name in node.names:
                if (
                    name.name in reserved
                    or (module == 'requests' and name.name in {'requests', '*'})
                    or (module == 'lines' and not registry and name.name != 'LineState')
                ):
                    yield node.lineno
        elif isinstance(node, (ast.Attribute, ast.Name)):
            if getattr(node, 'attr', getattr(node, 'id', None)) in reserved or (
                isinstance(node, ast.Attribute)
                and node.attr == 'requests'
                and ast.unparse(node.value) in modules
            ):
                yield node.lineno
        elif isinstance(node, ast.Call):
            if getattr(node.func, 'attr', getattr(node.func, 'id', None)) == 'requests':
                yield node.lineno
        elif isinstance(node, ast.Compare):
            names = {ast.unparse(side).split('.')[-1] for side in (node.left, *node.comparators)}
            if 'roles' in names and names & {'FORWARD', 'BACKWARD'}:
                yield node.lineno


def test_network_settings_do_not_come_from_a_method():
    timeline = Path(requests.__file__).parent / 'timeline'
    for path in timeline.rglob('*.py'):
        if path != timeline / 'network.py':
            assert not list(_independent_settings(path.read_text(), registry=path.stem == 'ways')), path.name


@pytest.mark.parametrize(
    'source',
    [
        'import napkin.engine.requests as checks; checks.requests(raw)',
        'import napkin.engine.requests as checks; verify = checks.requests; verify(raw)',
        'from ..requests import requests as verify; verify(raw)',
        'from .. import requests as checks; checks.zero_or_more(limits)',
        'from ..requests import within_band as make_band',
        'from ..numerics import REQUEST_MOST as maximum',
        'import napkin.engine.numerics as n; upper = n.REQUEST_MOST',
        'exempt = net.free_pipe',
        'positive = net.roles == FORWARD',
        'negative = constants.BACKWARD == roles',
    ],
)
def test_independent_validation_is_detected_even_behind_an_alias(source):
    assert list(_independent_settings(source))
    assert not list(_independent_settings('from .. import requests as r; r.breach(self.requests[k])'))


@pytest.mark.parametrize('method', ['family', 'lines', 'component', 'sparse', 'declared', 'moving_declared'])
def test_every_method_checks_both_columns_through_the_network(method, monkeypatch):
    """Catch a bypass even if a method inlines a replacement check under a different name."""
    from unittest.mock import Mock

    from napkin.engine import run
    from napkin.engine.timeline import network
    from napkin.model.compile import compile_text
    from napkin.program.config import Configuration, Request

    source = """plant:
    water: L = 1 L in [0,]
    flow fill: SOURCE -> this.water
        request = 2 L/h
        capacity = 1 L/h
"""
    if method in ('declared', 'moving_declared'):
        source += """    plan = solver:
        solve_for:
            this.fill.actual_rate
        constraints:
            this.fill.actual_rate <= 3 L/h
"""
    program = compile_text(source, {'h': {'time': 1}, 'L': {'volume': 1}}).program
    for check in ('requests', 'zero_or_more'):
        monkeypatch.setattr(network, check, Mock(wraps=getattr(network, check)))
    record = run(program, Configuration(Request(1), method=method))
    assert record.failure is None
    assert any('plant.fill' in call.args[2] for call in network.requests.call_args_list)
    assert any('plant.fill.capacity' in call.args[2] for call in network.zero_or_more.call_args_list)


@pytest.mark.parametrize('method', ['sparse', 'component', 'moving_declared'])
def test_a_trial_marks_a_negative_request_with_one_sign_scan(method, monkeypatch):
    from unittest.mock import Mock

    import numpy as np

    from napkin.engine.timeline import network
    from tests.engine.test_moving_requests import DRAIN, SOLVER, stopped

    declared = method == 'moving_declared'
    run, _ = stopped(DRAIN + (SOLVER if declared else ''), method, 'pause')
    way = run.ways.instance_of('yard.tank')
    state = way.former if declared else way
    scan = Mock(wraps=requests.negative)
    monkeypatch.setattr(requests, 'negative', scan)
    # Include any scan reintroduced in the network before it calls the validator.
    monkeypatch.setattr(network, 'negative', scan, raising=False)
    state.below = False
    if declared:
        state.accepted = False
        result = state.asked(6.0)
    else:
        result = way.asked(6.0, np.array([20.0])).request
    assert result.tolist() == [1, 0] and state.below
    assert scan.call_count == 1


@pytest.mark.parametrize(
    ('coverage', 'expected'),
    [
        (loop.Coverage.NONE, [0.2, 0.3, 1, 2, 2.5, 2.75]),
        (loop.Coverage.ENDS, [0.3, 1, 2, 2.5]),
        (loop.Coverage.GRID, [0.3, 1, 2.5]),
        (loop.Coverage.CONSTANT, [0.2, 2.75]),
    ],
)
def test_a_step_observes_the_missing_times_once_in_order(coverage, expected):
    samples = []
    turns = (0.1, 0.3, 1.0, 2.5, 2.75)
    assert not list(loop.first_breach(samples.append, 0.2, 2.75, 1, 1e-8, turns=turns, coverage=coverage))
    assert samples == expected
    samples.clear()
    assert loop.valued_end(samples.append, 0.2, 2.75, cap=1, turns=turns, coverage=coverage) == (2.75, None)
    assert samples == [t for t in expected if t > 0.2]


def test_a_prepared_step_checks_the_opening_only_if_the_first_interval_fails():
    seen = []

    def read(at):
        seen.append(at)
        raise ArithmeticError(at)

    at, problem = loop.valued_end(read, 0, 2, cap=1)
    assert seen == [1, 0]
    assert at == 0 and problem.args == (0,)


@pytest.mark.parametrize('known', [False, True])
def test_an_unavailable_rate_is_located_to_adjacent_floats_without_resampling(known):
    samples = {2} if known else set()

    def read(at):
        assert at not in samples
        samples.add(at)
        if at >= 1.25:
            raise ArithmeticError(at)

    at, problem = loop.valued_end(read, 1, 2, failure=ArithmeticError(2) if known else None)
    assert at == 1.25 and problem.args == (at,)


def test_a_spent_budget_never_becomes_a_missing_observation():
    def read(at):
        if at > 0:
            raise failures.budget_spent()

    with pytest.raises(failures.SimulationError) as error:
        list(loop.first_breach(read, 0, 2, 1, 1e-8))
    assert failures.is_budget(error.value)
    with pytest.raises(failures.SimulationError) as error:
        loop.valued_end(read, 0, 2)
    assert failures.is_budget(error.value)


@pytest.mark.parametrize('method', [None, 'sparse', 'moving_declared'])
def test_a_stock_field_uses_the_shared_expression_of_a_local_rate(monkeypatch, method):
    """A substitute allocation must reach the field even if its raw rate looks valid."""
    import math

    from napkin.core import expr as nodes
    from napkin.engine import read
    from napkin.engine.timeline.plan import Value
    from tests.engine.test_direct_rate_reads import compartment

    original = Value.read_node

    def substitute(value, node=None):
        return nodes.const(2.0) if value.local_rate else original(value, node)

    monkeypatch.setattr(Value, 'read_node', substitute)
    program, record = compartment(method, '1 L/h', 'this.meter.actual_rate')
    assert record.failure is None
    (water,) = read(record, program, ['plant.water'], [1])
    assert water.values == pytest.approx([math.exp(-2)])
