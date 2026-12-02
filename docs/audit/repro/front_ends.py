"""Section 3.9 of the audit: the two front ends accept different programs.

Usage, from the root of the repository:

    python docs/audit/repro/front_ends.py

One model adds litres to hours. The Python `Builder` accepts it, and the run completes. The
compiler of model text refuses the same model.
"""

import napkin
from napkin.engine.timeline import run
from napkin.model.compile import compile_text
from napkin.model.language.problems import LanguageError
from napkin.program.build import SINK, Builder, flow, formula, q, this, value
from napkin.program.check import ProgramError
from napkin.program.config import Configuration, Request

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}

TEXT = """\
scenario "A tank"
    horizon 2 h

tank:
    water: L = 8 L + 1 h in [0 L, 20 L]
    mixed = formula(this.water + 2 h)

clinic:
    flow delivery: tank.water -> SINK
        request = 3 L/h
"""


def with_the_builder():
    b = Builder(UNITS)
    tank = b.entity(
        'tank',
        value('water', 'L', q(8, 'L') + q(1, 'h'), lower=0, upper=20),
        value('mixed', 'L', formula(this.water + q(2, 'h'))),
    )
    b.entity('clinic', flow('delivery', tank.water, SINK, request=q(3, 'L/h')))
    try:
        program = b.finish()
    except ProgramError as error:
        print('Builder refuses:', [(found.code, found.message) for found in error.diagnostics])
        return
    print('Builder: finish() accepts a program that adds L and h')
    record = run(program, Configuration(Request(2)))
    print('  record.failure:', record.failure)
    for reading in napkin.read(record, program, ['tank.water', 'tank.mixed'], [0, 2]):
        print(f'  {reading.path} [{reading.unit}] at 0 h and 2 h: {list(reading.values)}')


def with_the_text():
    try:
        compile_text(TEXT, UNITS)
    except LanguageError as error:
        print('the compiler of model text refuses:')
        for problem in error.problems:
            print(f'  {problem.code}: {problem.message}')
        return
    print('the compiler of model text accepts it')


with_the_builder()
with_the_text()
