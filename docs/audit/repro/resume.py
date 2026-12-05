"""Section 3.5 of the audit: a checkpoint of a catalogue model and its saved state.

At the audit (`3cefe5f`), `Run.restored` refused the checkpoint of the default model: 1 of the 753
values of its logical state differed after the restore (`fairfax_water.finished`, on Sparse). Since L2
(2026-12-04) it accepts the checkpoint, in memory and after `dumps` and `loads`, and no value differs.

Usage, from the root of the repository (about 30 s):

    python docs/audit/repro/resume.py [FOLDER BREAKPOINT]

The default is `scenarios/water_controls_wipe/variants/washington_dc` with the breakpoint
`Utility.controls_back.step[0]`. The script runs the default run of the model to the first stop
of the breakpoint. Then it calls `Run.restored` with the checkpoint, in memory and after `dumps`
and `loads`. Then it restores the saved state without the final comparison, and prints each
value of the logical state that differs. Nothing is patched.
"""

import sys

import napkin
from napkin.engine.timeline import Plan, Run, dumps, loads
from napkin.engine.timeline import saved as saved_module
from napkin.program.checkpoint import Breakpoint, CheckpointError

FOLDER = 'scenarios/water_controls_wipe/variants/washington_dc'
BREAKPOINT = 'Utility.controls_back.step[0]'


def main():
    folder, at = (sys.argv[1], sys.argv[2]) if len(sys.argv) > 2 else (FOLDER, BREAKPOINT)
    model = napkin.load_scenario(folder)
    program, configuration = model.program, model.configuration

    first = Run(Plan.of(program, configuration), (Breakpoint(at),))
    stop = first.run()
    print(f'the run stops at {stop.stop.t!r} h, before {stop.stop.at} in {stop.stop.owner}')
    print(f'values in the logical state: {len(stop.state.values)}')

    for label, checkpoint in (('in memory', stop), ('after dumps and loads', loads(dumps(stop)))):
        try:
            Run.restored(Plan.of(program, configuration), checkpoint)
        except CheckpointError as problem:
            print(f'Run.restored ({label}) REFUSED: {problem}')
        else:
            print(f'Run.restored ({label}) accepted')

    made = Run(Plan.of(program, configuration), stop.breakpoints)
    saved_module.restore(made, stop.saved)
    found = made.breaks.state()
    differing = [
        (index, mine, theirs)
        for index, (mine, theirs) in enumerate(zip(found.values, stop.state.values))
        if mine != theirs
    ]
    print(f'values that differ after the restore: {len(differing)} of {len(found.values)}')
    for index, (name, mine), (_, theirs) in differing[:12]:
        way = made.ways.instance_of(name)
        method = type(way).__name__ if way else None
        print(f'  [{index}] {name}: restored {mine!r}, checkpoint {theirs!r}; method {method}')


main()
