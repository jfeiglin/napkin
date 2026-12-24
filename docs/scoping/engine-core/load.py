"""Runs the prototypes of the new engine core from the texts beside this file.

They are trials, not engine code: dense, incomplete, and kept only until the core replaces the engine
(`README.md` here). Each function gives the namespace of one prototype. From the root of the repository:

    from importlib import util
    spec = util.spec_from_file_location('load', 'docs/scoping/engine-core/load.py')
    load = util.module_from_spec(spec); spec.loader.exec_module(load)
    Core = load.core()['Core']
    Core(program, configuration).run()
"""

import re
from functools import cache
from pathlib import Path

HERE = Path(__file__).parent


@cache
def parts(file):
    """The parts of a text by name: each starts at its line `#PART name`."""
    found = re.split(r'^#PART (\w+)\n', (HERE / f'{file}.txt').read_text(), flags=re.M)
    return dict(zip(found[1::2], found[2::2], strict=True))


def part(file, name):
    """The text of one part of a file."""
    return parts(file)[name]


def core_text():
    """The text of core B, the base of the other prototypes."""
    return (HERE / 'core_b.txt').read_text()


def _space(name, **given):
    return {'__name__': name, 'part': part, 'core_text': core_text, **given}


def _run(text, space):
    exec(compile(text, space['__name__'], 'exec'), space)
    return space


def core():
    """Core B: `Core(program, configuration).run()`."""
    return _run(core_text(), _space('core_b'))


def edge_fixed():
    """Core B with the rule that a stock which moves away from its bound is free (`foreign.txt`)."""
    space = _space('core_b', c3=core_text())
    fixed = _run(part('foreign', 'edge_fix'), {'c3': space['c3'], '__name__': 'edge_fix'})['c3']
    return _run(fixed, _space('core_b'))


def foreign():
    """Programs of other fields: `space['prey'](500)` is a text, `space['U']` its units."""
    return _run(part('foreign', 'programs'), _space('foreign'))


def structure():
    """Definitions as data: `Engine(program, configuration).run()`."""
    text = core_text()
    base = text[: text.index('class Occ:')]
    for old, new in (
        (
            'if s.atoms is not None and any(n in s.core.moving or n not in s.core.slot '
            'for q in (a, b) for n in X.names(q))',
            'if s.atoms is not None and (s.moving(a) or s.moving(b))',
        ),
        ("return f'S[{s.sides[key][0]}]'", "return f'S[c+{s.sides[key][0]}]'"),
    ):
        base = base.replace(old, new)
    space = _run(base, _space('structure'))
    space['OLD'], space['re'] = space['Comp'], re
    for name in ('link', 'comp', 'core', 'run', 'check'):
        _run(part('structure', name), space)
    return space


def certified():
    """Core B with the certified search of contacts: `build2(1).Core(program, configuration).run()`."""
    space = _space('certified', re=re)
    space['blk'] = lambda name: part('certified', name)
    _run(part('certified', 'load') + part('certified', 'boot') + part('certified', 'every'), space)
    return space


def allocator():
    """Local sharing with proofs (`Rule`), routes (`Routed`), the proof by numbers (`proof`) and the
    certificate of a declared solve (`Kept`)."""
    space = _space('allocation')
    for name in ('rule', 'routes', 'proof'):
        _run(part('allocation', name), space)
    _run(
        'import numpy as np, collections\nfrom scipy.optimize import nnls\n'
        'from napkin.engine.solve.problem import FLOW\n' + part('allocation', 'certify'),
        space,
    )
    return space


def state():
    """State, record and resume as plain data: the classes of `state.txt` on core B."""
    space = _space('state')
    space['block'] = lambda name: part('state', name)
    return _run(part('state', 'ALL3'), space)
