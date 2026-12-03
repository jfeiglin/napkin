"""Section 3.10 of the audit: the report of a run costs more than the read of the same values.

Usage, from the root of the repository:

    python docs/audit/repro/report_cost.py [FOLDER]

The default is `scenarios/iv_fluid_shortage`. The script times the run of the default run, the
read of each named value at the horizon, and two reports of the same values at the same time: the
report that the text of `napkin run` builds, with no evidence trail, and the report with the
evidence trails, which `napkin run --json` builds. tests/audit/test_report_cost.py runs it.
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


def timed(work):
    """The result of `work()` and the time that it took, in seconds."""
    began = time.perf_counter()
    found = work()
    return found, time.perf_counter() - began


def case(folder):
    """The model of a folder, the name of its first run and the configuration of that run, the record
    of the run and the time that it took, and the values that the run names."""
    model = load_scenario(Path(folder))
    name = next(iter(study(model)))
    configuration = model.configure(name)
    record, ran = timed(lambda: Run(Plan.of(model.program, configuration)).run())
    paths = chosen(named(model, record), Offered(record, model.program), None)
    return model, name, configuration, record, ran, paths


def reported(model, name, configuration, record, paths, trails):
    """The report of the values at the end of the record, with or without the evidence trails."""
    options = options_of(model.declared, name)
    return report(
        record,
        model.program,
        configuration,
        paths,
        [record.end],
        table=model.table,
        options=options,
        trails=trails,
    )


def main(folder):
    model, name, configuration, record, ran, paths = case(folder)
    _, reads = timed(lambda: list(read(record, model.program, paths, [record.end])))
    _, text = timed(lambda: reported(model, name, configuration, record, paths, False))
    _, trails = timed(lambda: reported(model, name, configuration, record, paths, True))
    print(f'{folder}, run {name!r}: {len(paths)} values')
    print(
        f'  run {ran:.2f} s; read {reads:.3f} s; report {text:.3f} s without trails, {trails:.2f} s with trails'
    )


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'scenarios/iv_fluid_shortage')
