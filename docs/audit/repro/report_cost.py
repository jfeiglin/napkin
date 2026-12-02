"""Section 3.10 of the audit: the report of a run costs more than the read of the same values.

Usage, from the root of the repository:

    python docs/audit/repro/report_cost.py [FOLDER]

The default is `scenarios/iv_fluid_shortage`. The script times the run of the default run, the
read of each named value at the horizon, and the report of the same values at the same time.
`napkin run` builds that report for each output, also for text that prints no trail.
"""

import sys
import time
from pathlib import Path

from napkin import read, report
from napkin.commands.run import Offered, chosen, named
from napkin.engine.study import study
from napkin.engine.timeline import Plan, Run
from napkin.model import load_scenario
from napkin.model.runs import options_of


def main():
    folder = sys.argv[1] if len(sys.argv) > 1 else 'scenarios/iv_fluid_shortage'
    model = load_scenario(Path(folder))
    name = next(iter(study(model)))
    configuration = model.configure(name)

    began = time.perf_counter()
    record = Run(Plan.of(model.program, configuration)).run()
    ran = time.perf_counter() - began

    paths = chosen(named(model, record), Offered(record, model.program), None)
    began = time.perf_counter()
    list(read(record, model.program, paths, [record.end]))
    reads = time.perf_counter() - began

    began = time.perf_counter()
    report(
        record,
        model.program,
        configuration,
        paths,
        [record.end],
        table=model.table,
        options=options_of(model.declared, name),
    )
    reports = time.perf_counter() - began
    print(f'{folder}, run {name!r}: {len(paths)} values')
    print(f'  run {ran:.2f} s; read {reads:.3f} s; report {reports:.2f} s')


main()
