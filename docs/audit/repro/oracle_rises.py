"""Section 3.4 of the audit: the reference interpreter gives a wrong answer on one small model.

Usage, from the root of the repository:

    python docs/audit/repro/oracle_rises.py [core]

The model is pulse_three_answers.scn: x = 2 t - 0.1 t^2, so x = 1.9, 7.5, 10.0, 1.9 L at
1, 5, 10, 19 h, and `seen` = 2 L at 19 h. The script runs the reference interpreter of
`tests/reference` as it is, and then with `_rises` changed in memory to read the bounds that
still hold after the release (`comp.faces - comp.released`). It changes no file.

core   runs the model without the stock `seen` and its flow: 2 stocks and 3 flows. The outflow
       then never starts in the reference interpreter as it is, and x = 2 t.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from napkin.model.compile import compile_text  # noqa: E402
from napkin.program.record import Key  # noqa: E402
from tests.reference import network  # noqa: E402
from tests.reference.from_program import run_of, value_at  # noqa: E402

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}
TEXT = (Path(__file__).parent / 'pulse_three_answers.scn').read_text(encoding='utf-8')
PATHS = (('x',), ('seen',), ('down', 'actual_rate'))
if sys.argv[1:] == ['core']:
    kept = TEXT.split('    flow mark:')[0].splitlines(keepends=True)
    TEXT = ''.join(line for line in kept if not line.startswith('    seen:'))
    PATHS = (('x',), ('down', 'actual_rate'))
TIMES = (1, 5, 10, 19)


def show(label):
    compiled = compile_text(TEXT, UNITS)
    run, failure = run_of(compiled.program, compiled.configuration)
    print(f'{label}: failure = {failure}')
    for steps in PATHS:
        values = [round(float(value_at(run, compiled.program, Key('tank', steps), at)), 6) for at in TIMES]
        print(f'  tank.{".".join(steps)} at {list(TIMES)} h: {values}')


def rises(comp, f, request):
    held = comp.faces - comp.released
    return (
        request(0) == 0
        and request.sign_after() > 0
        and (f.src, 'lo') not in held
        and (f.dst, 'hi') not in held
    )


show('the reference interpreter as it is')
network._rises = rises
show('with `_rises` changed in memory')
