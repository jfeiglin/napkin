"""No file of `napkin/` names a model, a scenario or a case of the checks.

The package is a set of general mechanisms: what it does depends on the program that it gets, never on
which model that program is (CONTRIBUTING.md, "One module for each mechanism"). The names come from the
repository, so a new case joins the guard with no edit of this file: each folder of `scenarios/` and
`examples/` that holds a model, the prototype, the timing set and the fixtures of `tools/verify.py`, each
run that a model file declares, and each family of `tools/bench`.

A name is its words in their order (`prototype_5y`: prototype, 5, y), up to the end of a word. Many names
are words of English that the package writes in their own sense, so the kind of a name decides where the
guard finds it:

- A variant is named for a place, and a model, an example, the prototype and a case of the timing set of
  two words or more for their subject: in each spelling (joined by nothing, by an underscore, a hyphen, a
  dot, a space or a comma, in any case, in CamelCase, or as a part of a longer name).
- A run, a fixture or a family of two words or more: where a text writes it as one name, and not where a
  sentence has its words.
- A name of one word (`reservoir`, `events`): after the kind of the case (`example:reservoir`), or as a
  part of a path (`examples/reservoir`).
"""

import re
from pathlib import Path

from napkin.engine.timeline import Plan, Run
from napkin.engine.timeline.plan import METHOD_OF, applies, choose, holds
from napkin.model.compile import compile_text
from napkin.model.language import nodes
from napkin.model.language.parse import parse
from napkin.program.config import METHODS, Configuration, Request
from tools import verify
from tools.bench import families

ROOT = Path(__file__).resolve().parents[2]
# The kinds of the names (`_names`), and the kinds whose names of two words or more are their subject.
VARIANT, MODEL, EXAMPLE, PROTOTYPE, TIMING, RUN, FIXTURE, FAMILY = (
    'variant',
    'model',
    'example',
    'prototype',
    'timing',
    'run',
    'fixture',
    'family',
)
SUBJECTS = {MODEL, EXAMPLE, PROTOTYPE, TIMING}
# The joints of the words of a name: in each spelling, and in a spelling of one name.
ANY = r'(?:|_+|-+|\.|\s+|,\s*)'
ONE = r'(?:|_+|-+|\.)'
# The places where a text names a case of the checks by a name of one word.
CASE = (
    r'(?:\b(?:example|fixture|timing|repro):|\bexamples/|\bscenarios/(?:[\w.-]+/)*|\bprototypes/)',
    r'(?=/model\.scn|\.scn\b)',
)


def _words(name):
    """The words of a name, in lower case: its runs of letters and its runs of digits."""
    return re.findall(r'[a-z]+|[0-9]+', name.lower())


def _runs():
    """The names of the runs that the model files of the repository declare."""
    found = set()
    for folder in ('scenarios', 'examples', 'prototypes'):
        for path in sorted((ROOT / folder).rglob('*.scn')):
            for item in parse(path.read_text(encoding='utf-8')).items:
                if isinstance(item, nodes.Runs):
                    found |= {run.name for run in item.runs}
    return found


def _names():
    """{name: its kind} of each case that the package must not name (see the module)."""
    names = {}

    def add(name, kind):
        names.setdefault(name, kind)

    for path in (ROOT / 'scenarios').rglob('model.scn'):
        add(path.parent.name, VARIANT if path.parent.parent.name == 'variants' else MODEL)
    for path in (ROOT / 'examples').glob('*/model.scn'):
        add(path.parent.name, EXAMPLE)
    add(Path(verify.PROTOTYPE).parent.name, PROTOTYPE)
    for case in verify.TIMING:
        add(case.name.partition(':')[2], TIMING)
        if case.run is not None:
            add(case.run, RUN)
    for name in verify.FIXTURES:
        add(name, FIXTURE)
    for name in _runs():
        add(name, RUN)
    for name in families.FAMILIES:
        add(name, FAMILY)
    return names


def _edge(text, at):
    """Whether a word of a text ends or starts at the place `at` (between two characters)."""
    if at <= 0 or at >= len(text):
        return True
    before, after = text[at - 1], text[at]
    if not (before.isalnum() and after.isalnum()):
        return True
    if before.isdigit() != after.isdigit() or (before.islower() and after.isupper()):
        return True
    # The last capital of a run of capitals starts a word in CamelCase: `HTTPServer`.
    return before.isupper() and after.isupper() and at + 1 < len(text) and text[at + 1].islower()


def _mentions(text, names):
    """(name, the number of its first line) of each name that a text holds (`names`: {name: kind})."""
    found = []
    lowered = text.lower()
    for name, kind in sorted(names.items()):
        words = _words(name)
        if not all(word in lowered for word in words):
            continue  # no spelling of the name: a short way to the same answer
        if len(words) == 1 and kind != VARIANT:
            spelled = [
                rf'{CASE[0]}({re.escape(words[0])})(?![A-Za-z0-9])',
                rf'(?<![A-Za-z0-9_])({re.escape(words[0])}){CASE[1]}',
            ]
        else:
            joint = ANY if kind in SUBJECTS | {VARIANT} else ONE
            spelled = [rf'(?=({joint.join(re.escape(word) for word in words)}))']
        starts = [
            match.start(1)
            for expression in spelled
            for match in re.finditer(expression, text, re.IGNORECASE)
            if _edge(text, match.start(1)) and _edge(text, match.end(1))
        ]
        if starts:
            found.append((name, text.count('\n', 0, min(starts)) + 1))
    return found


def test_the_guard_finds_a_name_in_each_spelling_and_no_word_of_english():
    names = _names()  # the cases of the repository: an empty list would pass every file
    for text, name in {
        'WASHINGTON_DC_CAP = 3': 'washington_dc',
        "if model.title == 'Washington, DC':": 'washington_dc',
        'self._juneau = 1': 'juneau',
        'class HeatWaveBlackout:': 'heat_wave_blackout',
        'the prototype 5y': 'prototype_5y',
        'MOVES = AGGREGATE_GUARD_STEP': 'aggregate_guard',
        'if run.name == "early_cooling"': 'early_cooling',
        "napkin.load_scenario('examples/reservoir')": 'reservoir',
        "CASE = 'fixture:meter'": 'meter',
    }.items():
        assert dict(_mentions(text, names)).get(name) == 1, text
    # Words of English that the package writes in their own sense.
    text = (
        'The events of the instances of a reservoir, at a standard rate and an early time.\n'
        'Two rounds of a moment; an aggregate output of a guard; a stiff chain of compartments.\n'
        "_EDGES = {'le': ('high',)}\n"
        'METER = 1  # a meter of the draw, and juneaux\n'
    )
    assert _mentions(text, names) == []


def test_no_file_of_the_package_names_a_case():
    names = _names()
    found = []
    for path in sorted((ROOT / 'napkin').rglob('*')):
        if not path.is_file() or '__pycache__' in path.parts or path.suffix in {'.pyc', '.pyo'}:
            continue
        text = path.read_bytes().decode('utf-8')  # a file that is not text fails here: it is read
        found += [f'{path.relative_to(ROOT)}:{line}: {name}' for name, line in _mentions(text, names)]
    assert not found, 'a file of napkin/ names a case:\n' + '\n'.join(found)


# Sets of many shapes and sizes, by the two questions that choose their method: whether a declared
# solver owns the set, and whether its rates move between moments (docs/engine/methods.md).


def _shapes():
    """(name, program text, solver, moves) of each shape."""
    one = 'plant:\n    level: L = 9 L in [0 L, 20 L]\n'
    use = '    flow use: this.level -> SINK\n        request = '
    yield 'a constant request', f'{one}{use}1 L/h\n', False, False
    yield 'a constant request with a capacity', f'{one}{use}1 L/h\n        capacity = 2 L/h\n', False, False
    yield (
        'a request that names a constant',
        f'{one}    rate: L/h = 1 L/h\n{use}formula(this.rate)\n',
        False,
        False,
    )
    yield (
        'a pipe with no stock',
        '    '.join(('plant:\n', 'flow use: SOURCE -> SINK\n', '    request = 1 L/h\n')),
        False,
        False,
    )
    yield 'a drain in proportion to the level', f'{one}{use}formula(this.level / 10 h)\n', False, True
    yield 'a drain by the square root', f'{one}{use}formula(sqrt(this.level / 1 L) * 1 L/h)\n', False, True
    yield 'a drain by the time', f'{one}{use}formula(t / 1 h * 1 L/h)\n', False, True
    yield (
        'a repayment',
        f'{one}    cash: L = 3 L in [0 L, 20 L]\n{use}'
        'formula(min(this.level / 5 h, max(0 L, this.cash - 1 L) / 2 h))\n',
        False,
        True,
    )
    for size in (2, 40):
        chain = ''.join(f'    s{k}: L = {k + 1} L in [0 L, 99 L]\n' for k in range(size))
        for moves, request in ((False, '1 L/h'), (True, 'formula(this.s{k} / 10 h)')):
            flows = ''.join(
                f'    flow f{k}: this.s{k} -> this.s{k + 1}\n        request = {request.format(k=k)}\n'
                for k in range(size - 1)
            )
            yield f'a chain of {size}, moving: {moves}', f'plant:\n{chain}{flows}', False, moves
    solver = '    share = solver:\n        solve_for:\n            this.use.actual_rate\n'
    yield 'a solver', f'{one}{use}1 L/h\n{solver}', True, False
    yield 'a solver of a moving request', f'{one}{use}formula(this.level / 10 h)\n{solver}', True, True


def test_two_questions_choose_the_method_of_every_set():
    for name, text, solver, moves in _shapes():
        program = compile_text(text, {'h': {'time': 1}, 'L': {'volume': 1}}).program
        plan = Plan.of(program, Configuration(Request(1)))
        sets = Run(plan).ways.placed(plan.sets).sets
        assert {found.method for found in sets} == {METHOD_OF[solver, moves]}, name


class _TwoQuestions:
    """A connected set that answers the two questions, and no other."""

    def __init__(self, solver, moves):
        self.solver, self.moves = solver, moves

    def __getattr__(self, name):
        raise AssertionError(f'the choice of a method reads {name} of a set')


def test_the_choice_of_a_method_reads_nothing_else_of_a_set():
    assert sorted(METHOD_OF.values()) == sorted(METHODS)
    for (solver, moves), method in METHOD_OF.items():
        asked = _TwoQuestions('plant.share' if solver else None, moves)
        assert choose(asked) == method and holds(method, asked)
        for forced in METHODS:
            assert choose(asked, forced) == (forced if applies(forced, asked) else method)
            assert not holds(forced, asked) or applies(forced, asked)
