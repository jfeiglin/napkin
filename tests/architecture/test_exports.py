"""How the names of a package load (docs/python-api.md, "How the names load"): "One function of
`napkin/__init__.py`, `_exports`, gives the names of the package on first use. It also gives the names of
`napkin.engine` and `napkin.model` [...] A test fails if a module of the package gives its names in
another way."
"""

import re
from importlib import import_module
from pathlib import Path

import pytest

import napkin

ROOT = Path(__file__).resolve().parents[2]
PACKAGES = ('napkin', 'napkin.engine', 'napkin.model')  # the packages with names on first use


def test_a_package_gives_its_names_by_the_one_function():
    found = {
        path.relative_to(ROOT).as_posix(): given
        for path in sorted((ROOT / 'napkin').rglob('*.py'))
        if (given := re.findall(r'^(?:def )?__(?:getattr|dir)__\b.*', path.read_text(), re.MULTILINE))
    }
    assert found == {
        f'{package.replace(".", "/")}/__init__.py': ['__getattr__, __dir__ = _exports(globals(), _EXPORTS)']
        for package in PACKAGES
    }


@pytest.mark.parametrize('package', PACKAGES)
def test_a_package_lists_the_names_of_its_table(package):
    module = import_module(package)
    assert set(module.__all__) == set(module._EXPORTS) and set(module._EXPORTS) <= set(dir(module))


def test_a_name_of_a_table_loads_the_object_of_its_module_and_any_other_a_module():
    """The one rule, on a package of its own: a name of the table is the object of its module, or the
    module whose path is the name; a function of the table gives the path at the first use; any other name
    is a module of the package or no attribute."""
    namespace, asked = {'__name__': 'napkin'}, []
    table = {'Lag': 'engine', 'Key': lambda name: asked.append(name) or 'program.record', 'spread': 'spread'}
    get, listed = napkin._exports(namespace, table)
    from napkin import spread
    from napkin.engine import Lag
    from napkin.program.record import Key

    assert get('Lag') is Lag and namespace['Lag'] is Lag
    assert get('Key') is Key and namespace['Key'] is Key and asked == ['Key']
    assert get('spread') is spread
    assert get('paths').__name__ == 'napkin.paths'
    for missing in ('no_such_module', '_paths'):
        with pytest.raises(AttributeError, match='no attribute'):
            get(missing)
    assert {'Lag', 'Key', 'spread', 'paths'} <= set(listed())
