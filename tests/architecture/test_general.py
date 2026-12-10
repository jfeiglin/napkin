"""No file of `napkin/` names a model, a scenario or a case of the checks.

The package is a set of general mechanisms: what it does depends on the program that it gets, never on
which model that program is. A file of the package that names a model, one of its runs or a case on
which the checks of the repository measure the engine is a sign of a rule or of a number that was made
for that one case. The measurements of a model belong in `docs/design/measurements.md`, and a test of
a mechanism is a small program written for it.

The names come from the repository, so a new case joins the guard with no edit of this file: each
folder of `scenarios/` and of `examples/` that holds a model (a variant too), the folder of the
prototype, each case of the timing set of `tools/verify.py` and its run, each fixture of
`tools/verify.py`, each run that a model file of `scenarios/`, `examples/` or `prototypes/` declares,
and each family of `tools/bench`.

A name is its words in their order (`washington_dc`: washington, dc; `prototype_5y`: prototype, 5,
y), and the guard finds it in each spelling that a text gives it: the words joined by nothing, by
underscores, by hyphens, by a dot, by spaces or by a comma, in any case, in CamelCase, alone or as a
part of a longer name (`WASHINGTON_DC_CAP`, `juneau_fast_path`, `HeatWaveBlackout`, `washington-dc`,
`heat wave`, `Washington, DC`). A name ends where a word ends: `juneaux` is not `juneau`, and two
words of two strings (`'le': ('high',)`) are no name.

Some names are words of English that the package writes in their own sense (`events`, `instances`,
`standard`, `reservoir`, an `aggregate output`, `two rounds`). The kind of a name decides where the
guard finds it:

- A variant is named for a place, and a model, an example, the prototype and a case of the timing
  set of two words or more are named for their subject: the guard finds them in each spelling.
- A run, a fixture or a family of two words or more has a name made of words of English: the guard
  finds it where a text writes it as one name (joined by nothing, by underscores, by hyphens or by a
  dot, or in CamelCase: `AGGREGATE_GUARD_STEP`, `TwoRounds`), and not where a sentence has its words.
- Any other name of one word (`reservoir`, `meter`, `standard`, `events`) is a word of English: the
  guard finds it where a text names its case, after the kind of the case (`example:reservoir`,
  `fixture:meter`) or as a part of a path (`examples/reservoir`, `reservoir/model.scn`).

A case that a text gives by its shape or its size (`a chain of 40 compartments`) has no name that a
guard of names can find.
"""

import re
from pathlib import Path

from napkin.model.language import nodes
from napkin.model.language.parse import parse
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


def test_the_names_come_from_the_cases_of_the_repository():
    """The guard reads real names: an empty list would pass every file."""
    names = _names()
    assert all(case.name.partition(':')[2] in names for case in verify.TIMING)
    assert {name for name, kind in names.items() if kind == VARIANT} >= {'juneau', 'washington_dc'}
    assert {'reservoir', 'piano_tuners', 'cyber_workforce_sketch', 'two_rounds', 'meter'} <= set(names)
    assert {'wartime', 'standard', 'early_cooling', 'support_single', 'aggregate_guard', 'events'} <= set(
        names
    )
    assert _mentions(
        'at juneau, a run\nof Juneau and of heat_wave', {'juneau': VARIANT, 'heat_wave': TIMING}
    ) == [
        ('heat_wave', 2),
        ('juneau', 1),
    ]
    assert _mentions('a prototype of juneaux', {'juneau': VARIANT}) == []


SPELLINGS = {
    'WASHINGTON_DC_CAP = 3': 'washington_dc',
    'juneau_fast_path = True': 'juneau',
    'self._juneau = 1': 'juneau',
    'LIMIT = heat_wave_blackout_cap': 'heat_wave_blackout',
    "if model.title == 'Washington, DC':": 'washington_dc',
    'a case of washington-dc': 'washington_dc',
    'faster on the heat wave': 'heat_wave',
    'class HeatWaveBlackout:': 'heat_wave_blackout',
    'the run of los angeles': 'los_angeles',
    'the prototype 5y': 'prototype_5y',
    'the run cyber wartime': 'cyber_wartime',
    "napkin.load_scenario('examples/reservoir')": 'reservoir',
    "CASE = 'fixture:meter'": 'meter',
    'PIANO_TUNERS_CAP = 2': 'piano_tuners',
    'MOVES = AGGREGATE_GUARD_STEP': 'aggregate_guard',
    'if run.name == "early_cooling"': 'early_cooling',
    'TwoRounds = 2': 'two_rounds',
}


def test_the_guard_finds_a_name_in_each_spelling():
    names = _names()
    missed = {text: name for text, name in SPELLINGS.items() if name not in dict(_mentions(text, names))}
    assert missed == {}


def test_the_guard_finds_no_word_of_english_that_the_package_writes_in_its_own_sense():
    text = (
        'The events of the instances of a reservoir, at a standard rate and an early time.\n'
        'Two rounds of a moment; an aggregate output of a guard; a stiff chain of compartments.\n'
        "_EDGES = {'le': ('high',)}\n"
        'METER = 1  # a meter of the draw, and juneaux\n'
    )
    assert _mentions(text, _names()) == []


# A number of a text, in digits (not a digit of a name: `test_g2.py`) or in words.
NUMBER = re.compile(
    r'(?<![\w.])\d+(?:\.\d+)?(?!\w)|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|twenty|thirty|forty|fifty|'
    r'sixty|seventy|eighty|ninety|hundred|thousand|million|twice|half|few|several)\b',
    re.IGNORECASE,
)


def _quoted(text):
    """The numbers of each paragraph of a text that cites the measurements of the repository
    (`docs/design/measurements.md`): (the number of its line, the number as the text writes it)."""
    found, start = [], 0
    for paragraph in re.split(r'\n[\s#]*\n', text):
        if 'measurements.md' in paragraph:
            found += [
                (text.count('\n', 0, start + m.start()) + 1, m.group()) for m in NUMBER.finditer(paragraph)
            ]
        start = text.index(paragraph, start) + len(paragraph)
    return found


def test_a_text_of_the_package_gives_no_number_of_the_measurements_that_it_cites():
    """The measurements of a case are in `docs/design/measurements.md`, with the runs that gave them: a
    text of the package that cites them gives the reason of a choice and the citation, not their
    numbers, which hold for those runs only."""
    assert _quoted('a reason\n(docs/design/measurements.md)\n\n60 times') == []
    assert _quoted('takes 60 to 360 times as long, and ten times\n(docs/design/measurements.md)') == [
        (1, '60'),
        (1, '360'),
        (1, 'ten'),
    ]
    found = [
        f'{path.relative_to(ROOT)}:{line}: {number}'
        for path in sorted((ROOT / 'napkin').rglob('*.py'))
        for line, number in _quoted(path.read_text(encoding='utf-8'))
    ]
    assert found == []


def test_no_file_of_the_package_names_a_case():
    names = _names()
    found = []
    for path in sorted((ROOT / 'napkin').rglob('*')):
        if not path.is_file() or '__pycache__' in path.parts or path.suffix in {'.pyc', '.pyo'}:
            continue
        text = path.read_bytes().decode('utf-8')  # a file that is not text fails here: it is read
        found += [f'{path.relative_to(ROOT)}:{line}: {name}' for name, line in _mentions(text, names)]
    assert not found, 'a file of napkin/ names a case:\n' + '\n'.join(found)
