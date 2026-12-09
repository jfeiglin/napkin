"""No file of `napkin/` names a model, a scenario or a timing case.

The package is a set of general mechanisms: what it does depends on the program that it gets, never on
which model that program is. A file of the package that names a model of the catalogue, one of its
variants or a case of the timing set is a sign of a rule or of a number that was made for that one
model. The measurements of a model belong in `docs/design/measurements.md`, and a test of a mechanism
is a small program written for it.

The names come from the repository, so a new model joins the guard with no edit of this file: each
folder of `scenarios/` that holds a model (a variant too), the folder of the prototype, and each case
of the timing set of `tools/verify.py`.
"""

import re
from pathlib import Path

from tools import verify

ROOT = Path(__file__).resolve().parents[2]


def _names():
    """The names that the package must not hold: a folder of a model, and a case of the timing set."""
    names = {path.parent.name for path in (ROOT / 'scenarios').rglob('model.scn')}
    names.add(Path(verify.PROTOTYPE).parent.name)
    names |= {case.name.partition(':')[2] for case in verify.TIMING}
    return names


def _mentions(text, names):
    """The names that a text holds as whole words, each with the number of its first line."""
    found = []
    for name in sorted(names):
        match = re.search(rf'(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])', text, re.IGNORECASE)
        if match:
            found.append((name, text.count('\n', 0, match.start()) + 1))
    return found


def test_the_names_come_from_the_catalogue_and_the_timing_set():
    """The guard reads real names: an empty list would pass every file."""
    names = _names()
    assert len(names) > len(verify.TIMING)
    assert all(case.name.partition(':')[2] in names for case in verify.TIMING)
    assert _mentions('at juneau, a run\nof Juneau and of heat_wave', {'juneau', 'heat_wave'}) == [
        ('heat_wave', 2),
        ('juneau', 1),
    ]
    assert _mentions('a prototype of juneaux', {'juneau'}) == []


def test_no_file_of_the_package_names_a_model_or_a_timing_case():
    names = _names()
    found = []
    for path in sorted((ROOT / 'napkin').rglob('*')):
        if not path.is_file() or '__pycache__' in path.parts or path.suffix in {'.pyc', '.pyo'}:
            continue
        try:
            text = path.read_text(encoding='utf-8')
        except UnicodeDecodeError:
            continue
        found += [f'{path.relative_to(ROOT)}:{line}: {name}' for name, line in _mentions(text, names)]
    assert not found, 'a file of napkin/ names a model or a timing case:\n' + '\n'.join(found)
