"""Every method uses the same sign checks. A moving method only samples for the shared search."""

import ast
import inspect
import textwrap
from pathlib import Path

from napkin.engine import requests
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


def test_network_settings_do_not_come_from_a_method():
    """Only the network interprets connection request signs for its three readers."""
    timeline = Path(requests.__file__).parent / 'timeline'
    for reader in ('lines', 'sparse', 'former'):
        tree = ast.parse((timeline / f'{reader}.py').read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                module = (node.module or '').split('.')[-1]
                assert module != 'lines', reader
                if module == 'requests':
                    assert 'requests' not in {name.name for name in node.names}, reader
