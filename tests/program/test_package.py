"""The program is the one contract between the compiler and the engine (`napkin/program/__init__.py`):
it imports nothing of napkin but `napkin.core`, also inside a function. So the rules that a program
holds, those of a declared solver too (`program/solvers.py`), are the program's own, and a reader of
programs needs neither the compiler nor the engine."""

import ast
from pathlib import Path

PROGRAM = Path(__file__).resolve().parents[2] / 'napkin' / 'program'


def _imported(path):
    """The modules of napkin that a module of the program imports, as absolute names."""
    found = []
    for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
        if isinstance(node, ast.ImportFrom) and node.level:
            package = ['napkin', 'program'][: 3 - node.level]
            found.append('.'.join([*package, *(node.module or '').split('.')]).rstrip('.'))
        elif isinstance(node, ast.ImportFrom) and (node.module or '').split('.')[0] == 'napkin':
            found.append(node.module)
        elif isinstance(node, ast.Import):
            found += [alias.name for alias in node.names if alias.name.split('.')[0] == 'napkin']
    return found


def test_the_program_imports_nothing_of_napkin_but_the_core():
    outside = {
        f'{path.name}: {name}'
        for path in sorted(PROGRAM.glob('*.py'))
        for name in _imported(path)
        if not name.startswith(('napkin.core', 'napkin.program'))
    }
    assert outside == set()


def test_a_module_of_the_program_that_imports_the_compiler_is_found(tmp_path):
    lazy = tmp_path / 'lazy.py'
    lazy.write_text('def finish():\n    from ..model import solvers\n    import napkin.engine\n')
    assert _imported(lazy) == ['napkin.model', 'napkin.engine']
