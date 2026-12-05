"""Run one model text of this folder and print the methods, the failure and the values.

Usage, from the root of the repository:

    python docs/audit/repro/run_scn.py MODEL.scn [--method NAME] [--value PATHS] [--at HOURS]

--method    the method of each connected set that it applies to (`Configuration.method`, one of
            `napkin.program.config.METHODS`): `--method sparse` runs each set of stocks whose rates
            move on Sparse. The tests of the engine choose a method in this way.
--value     the paths to print, with commas: tank.level,tank.grow.actual_rate
--at        the times in hours, with commas (default: 0 and the horizon)

The command `napkin run docs/audit/repro/MODEL.scn` runs the same text with the method of the plan.
"""

import argparse
import sys
from dataclasses import replace
from pathlib import Path

import napkin
from napkin.engine.timeline import Plan, Run
from napkin.engine.timeline import ways as ways_module
from napkin.model.compile import compile_text
from napkin.program.config import METHODS

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument('model')
    parser.add_argument('--method', choices=METHODS)
    parser.add_argument('--value')
    parser.add_argument('--at')
    arguments = parser.parse_args()

    compiled = compile_text(Path(arguments.model).read_text(encoding='utf-8'), UNITS)
    program, configuration = compiled.program, compiled.configuration
    if arguments.method is not None:
        configuration = replace(configuration, method=arguments.method)

    built = []
    build = ways_module.Ways.build

    def recorded(self, sets, values, t):
        made = build(self, sets, values, t)
        built.extend(type(way).__name__ for way in made)
        return made

    ways_module.Ways.build = recorded
    try:
        plan = Plan.of(program, configuration)
        print(
            'sets of the plan:', ', '.join(f'{found.way} ({len(found.stores)} stocks)' for found in plan.sets)
        )
        record = Run(plan).run()
    except Exception as problem:
        print(f'run() raised {type(problem).__module__}.{type(problem).__name__}: {problem}')
        return 3
    print('methods that the run built:', ', '.join(sorted(set(built))) or 'none')
    failure = record.failure
    if failure is None:
        print('failure: none')
    else:
        print(f'failure at t = {float(failure.t)!r} h: {failure.detail("message")}')
    if arguments.value:
        horizon = record.manifest.horizon
        times = [float(part) for part in arguments.at.split(',')] if arguments.at else [0.0, horizon]
        for reading in napkin.read(record, program, arguments.value.split(','), times):
            print(f'  {reading.path} [{reading.unit}] at {times}: {list(reading.values)}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
