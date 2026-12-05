"""One rule of local sharing: `napkin/engine/sharing.py`.

The values of the flows of a part at an instant come from `sharing.share(part)`: its fast paths (the
closed forms) and its general path are in the module, and every method calls it. The tests here fail
when a module of `napkin/` other than `sharing.py`:

- uses a name of the module other than its interface (`INTERFACE`): a closed form, or a helper of one
  (the fill of a group, the water-filling of a tier), that a caller reaches around `share`;
- defines a function that has the name of a closed form of sharing (`CLOSED_FORMS`) or of a copy that
  they replace (`COPIES`);
- holds a copy that no longer calls `share`: the functions that held the copies (`CALLERS`).

The names `alone`, `share`, `prepare` and `_fill` are not in these sets: other modules use them for
other work (`run.alone`, the fair rank `solve/fair.share`, `Run.prepare`, `Trees._fill`).
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SHARING = 'napkin/engine/sharing.py'
MODULE = 'napkin.engine.sharing'
# What a module may use of `sharing.py`: the rule, the path of a part, the capacity and the request of
# the endpoints that one connection meets, the parts, and the limits whose binding is the decision of an
# answer (`Limits`, where an integrator ends its step at a kink).
INTERFACE = {'share', 'prepare', 'lone_ends', 'Part', 'Alone', 'Downstream', 'Single', 'Limits'}
# The closed forms of sharing and their helpers, which `sharing.py` defines.
CLOSED_FORMS = {
    'water',
    'paired_rates',
    'paired',
    'groups',
    'grouped',
    'downstream',
    'general',
    'single',
    'lone_ends',
    '_tiers',
    '_fraction',
}
# The names of the copies of sharing that the closed forms replace (methods of `network.Instant`).
COPIES = {'fill', '_groups', '_grouped', '_paired', '_general'}
# The functions that held a copy of sharing, each of which calls `sharing.share`.
CALLERS = {
    'napkin/engine/timeline/family.py': {'Family._start'},
    'napkin/engine/timeline/lines.py': {'Lines._downstream'},
    'napkin/engine/timeline/network.py': {'Instant.values', 'Instant.solve'},
}


def _modules(folder='napkin'):
    """(the path, the dotted name, the tree) of each module of a folder, except `sharing.py`."""
    for path in sorted((ROOT / folder).rglob('*.py')):
        name = path.relative_to(ROOT).as_posix()
        if name != SHARING:
            yield name, _dotted(name), ast.parse(path.read_text(), filename=str(path))


def _dotted(name):
    """The dotted name of a module from its path: a package is its folder."""
    parts = name.removesuffix('.py').split('/')
    return '.'.join(parts[:-1] if parts[-1] == '__init__' else parts)


def _origin(name, dotted, node):
    """The absolute name of the module that an `import ... from` statement reads."""
    if not node.level:
        return node.module or ''
    package = dotted.split('.') if name.endswith('__init__.py') else dotted.split('.')[:-1]
    base = package[: len(package) - node.level + 1]
    return '.'.join([*base, *([node.module] if node.module else [])])


def _text(node):
    """The dotted text of a name or of a chain of attributes (`a.b.c`), else None."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        owner = _text(node.value)
        return None if owner is None else f'{owner}.{node.attr}'
    return None


def _used(name, dotted, tree):
    """The names of `sharing.py` that a module uses: the names that it imports from the module, and the
    attributes that it reads of the module, by the name that it binds to it or by its full name."""
    used, bound = set(), {MODULE}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            origin = _origin(name, dotted, node)
            if origin == MODULE:
                used.update(alias.name for alias in node.names)
            for alias in node.names:
                if f'{origin}.{alias.name}' == MODULE:
                    bound.add(alias.asname or alias.name)
        elif isinstance(node, ast.Import):
            bound.update(alias.asname for alias in node.names if alias.name == MODULE and alias.asname)
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and _text(node.value) in bound:
            used.add(node.attr)
    return used


def _functions(tree):
    """Each function of the top of a tree, by its qualified name: `f`, or `Class.f` for a method."""
    found = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            found[node.name] = node
        elif isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, ast.FunctionDef):
                    found[f'{node.name}.{item.name}'] = item
    return found


def _calls_share(function):
    """Whether a function calls `sharing.share`."""
    return any(
        isinstance(node, ast.Call) and _text(node.func) == 'sharing.share' for node in ast.walk(function)
    )


def test_a_module_reaches_sharing_through_its_interface_only():
    outside = {name: sorted(_used(name, dotted, tree) - INTERFACE) for name, dotted, tree in _modules()}
    assert not {name: names for name, names in outside.items() if names}, (
        'a module uses a closed form of sharing'
    )


def test_the_interface_and_the_closed_forms_are_those_of_sharing():
    tree = ast.parse((ROOT / SHARING).read_text())
    defined = {node.name for node in tree.body if isinstance(node, ast.FunctionDef | ast.ClassDef)}
    assert defined >= INTERFACE | CLOSED_FORMS
    assert not COPIES & defined


def _closed_forms(tree):
    """The functions of a module that have the name of a closed form of sharing or of a copy of one."""
    return {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name in CLOSED_FORMS | COPIES
    }


def test_no_module_of_the_engine_but_sharing_defines_a_closed_form_of_sharing():
    found = {(name, form) for name, _, tree in _modules('napkin/engine') for form in _closed_forms(tree)}
    assert not found, 'a closed form of sharing outside sharing.py'


def test_the_scan_finds_a_second_rule_of_sharing():
    """A module that reaches a closed form around `share`, defines one, or held a copy and no longer calls
    `share`."""
    name, dotted = 'napkin/engine/timeline/snippet.py', 'napkin.engine.timeline.snippet'
    assert _used(name, dotted, ast.parse('from ..sharing import share, water')) == {'share', 'water'}
    assert _used(name, dotted, ast.parse('from napkin.engine import sharing\nsharing.paired(a)')) == {
        'paired'
    }
    assert _closed_forms(ast.parse('class Instant:\n    def _general(self):\n        return self')) == {
        '_general'
    }
    start = 'def _start(self, part):\n    return {}\n'
    assert not _calls_share(ast.parse(start).body[0])
    assert _calls_share(ast.parse('def _start(self, part):\n    return sharing.share(part)').body[0])


def test_each_function_that_held_a_copy_of_sharing_calls_share():
    for name, wanted in CALLERS.items():
        functions = _functions(ast.parse((ROOT / name).read_text()))
        for qualified in sorted(wanted):
            assert qualified in functions, (name, qualified)
            assert _calls_share(functions[qualified]), (name, qualified)
