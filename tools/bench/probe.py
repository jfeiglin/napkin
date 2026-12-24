"""One measurement of the speed gate, in a process of its own (`gate.py`).

The gate runs this file by its path, `python -B -P probe.py JOB`, in the folder of the build that it
measures and with that build on PYTHONPATH. So the file is the same for each build, and it imports nothing
of the gate: it uses the public names of `napkin` and of the engine that the job names.

JOB is a JSON object:

- `path`: the model file of a program, or `case`: the name of a case of the timing set of the build's own
  `tools/verify.py`;
- `engine`: the module whose `run` (and `read` and `report`, if it has them) the measurement uses;
- `task`: what it times: one `run`, the `runs` of a study with `count` runs, or the `report` of a run at
  `count` times;
- `seed`: the seed of a sampled run, or null for a median run;
- `varies`: the member and the name of the input that the runs of a study change;
- `limit`: the seconds of CPU time after which the measurement ends;
- `answers`: the file that takes the answers of the measurement, or null.

The last line that it prints is a JSON object: `seconds`, the CPU time of the process in the timed part;
`wall`, the seconds of the clock; `stop`, the time, the kind and the message of the failure of a run that
stopped; `over`, true when the limit ended it; `counts`, the work that does not depend on the machine, as
far as a record tells it (`counted`). The compile and the answers are outside the timed part.

The answers are what two engines must agree on: the decisions of the trace, the failure, and the readings
of up to `READ` values at times that no clock of a program shares, in the shape that the comparisons of
`tools/verify.py` read.
"""

import gzip
import importlib
import json
import os
import signal
import sys
import time
from dataclasses import replace
from pathlib import Path

# The entries of a trace that are decisions, as `tools/verify.py` lists them. A test compares the two.
DECISIONS = ('start', 'finish', 'commit', 'fire', 'move', 'failure', 'draw')
READ = 120  # the most values whose readings the answers hold
TIMES = 16  # the times of the readings, beside the end of the run
SHIFT = 0.3819660112501051  # where each time lies in its part of the run: on no simple fraction of it


def measured(job):
    """The measurement of a job: what the module's text says of the line that it prints."""
    engine, model, configuration = prepared(job)
    timed = {'run': _run, 'runs': _runs, 'report': _report}[job['task']]
    begin, answer = timed(engine, model, configuration, job)
    signal.signal(signal.SIGPROF, _over)
    wall, cpu = time.perf_counter(), time.process_time()
    signal.setitimer(signal.ITIMER_PROF, job['limit'])
    try:
        made = begin()
        seconds, wall = time.process_time() - cpu, time.perf_counter() - wall
    finally:
        signal.setitimer(signal.ITIMER_PROF, 0)
    records, given = answer(made)
    stop = next((_stop(record) for record in records if record.failure is not None), None)
    if job['answers']:
        Path(job['answers']).write_bytes(gzip.compress(json.dumps(given()).encode()))
    return {'seconds': seconds, 'wall': wall, 'stop': stop, 'over': False, 'counts': counted(records)}


def _over(*_):
    """End a measurement that passed its limit. The process ends here: an exception could end in a
    handler of the engine."""
    os.write(1, (json.dumps({'seconds': None, 'stop': None, 'over': True}) + '\n').encode())
    os._exit(0)


def prepared(job):
    """(the engine, the model, the configuration) of a job. The names of the engine load here, so the
    time of a run holds no import of its modules."""
    import napkin

    engine = importlib.import_module(job['engine'])
    for name in ('run', 'read', 'report'):
        _of(engine, name)
    if job.get('case'):
        from tools import verify

        (case,) = [case for case in verify.TIMING if case.name == job['case']]
        model = verify._model(case)
        return engine, model, verify._configuration(model, case, ())
    model = napkin.load_scenario(job['path'])
    configuration = model.configuration
    if job['seed'] is not None:
        configuration = replace(configuration, mode='sampled', seed=job['seed'])
    return engine, model, configuration


def _of(engine, name):
    """A function of the engine, or that of `napkin` where the engine has none of the name."""
    import napkin

    found = getattr(engine, name, None)
    return found if callable(found) else getattr(napkin, name)


def _run(engine, model, configuration, job):
    run = _of(engine, 'run')

    def answer(record):
        return [record], lambda: [_answers(engine, model, record)]

    return lambda: run(model.program, configuration), answer


def _runs(engine, model, configuration, job):
    """The runs of a study: each has a seed of its own, and one of seven values of the input that the job
    names (`varies`, its member and its name), from half of 1 to less than 1.5."""
    from napkin.program.config import InputValue, Quantity

    run = _of(engine, 'run')
    configurations = [
        replace(
            configuration,
            seed=job['seed'] + k,
            inputs=(InputValue(*job['varies'], Quantity(0.5 + (k % 7) / 7)),),
        )
        for k in range(job['count'])
    ]

    def answer(records):
        return records, lambda: [_answers(engine, model, record) for record in records]

    return lambda: [run(model.program, each) for each in configurations], answer


def _report(engine, model, configuration, job):
    """The report of every named value of a run at `count` times, with the evidence, after a read of the
    same values."""
    record = _of(engine, 'run')(model.program, configuration)
    paths, end = _paths(model, record), float(configuration.request.horizon)
    times = [end * (k + SHIFT) / job['count'] for k in range(job['count'])]
    read, report = _of(engine, 'read'), _of(engine, 'report')

    def begin():
        rows = read(record, model.program, paths, times)
        return rows, report(record, model.program, configuration, paths, times, table=model.table)

    def answer(made):
        rows, reported = made

        def given():
            found = [
                {**_answers(engine, model, record), 'readings': _readings(paths, times, values)}
                for values in ([row.values for row in rows], [value.values for value in reported.values])
            ]
            found[1]['trails'] = [[used.origin for used in value.trail] for value in reported.values]
            return found

        return [record], given

    return begin, answer


def _paths(model, record):
    """The path of every named value of a model that a record holds."""
    from napkin.commands.run import named

    return list(named(model, record))


def _stop(record):
    found = record.failure
    return [float(found.t), str(found.detail('kind')), str(found.detail('message'))]


def counted(records):
    """The work of some runs that does not depend on the machine, from their records: the `moments` (the
    times with an entry of the trace), the entries of the `trace`, and the `pieces` of the histories. A
    record of the engine tells no accepted step and no evaluation of the rates."""
    return {
        'moments': sum(len({entry.t for entry in record.trace}) for record in records),
        'trace': sum(len(record.trace) for record in records),
        'pieces': sum(len(history.pieces) for record in records for history in record.histories),
    }


def _answers(engine, model, record):
    """The answers of one record: its decisions, its failure, the comparison scales of its values, and
    its readings, as `tools/verify.py` compares them (`numerical` and `readings`)."""
    paths = _paths(model, record)
    if len(paths) > READ:
        paths = [paths[round(k * (len(paths) - 1) / (READ - 1))] for k in range(READ)]
    end = float((record.failure.t if record.failure is not None else None) or record.manifest.horizon)
    times = [*(end * (k + SHIFT) / TIMES for k in range(TIMES)), end]
    rows = _of(engine, 'read')(record, model.program, paths, times)
    failure = record.failure
    return {
        'trace': [_entry(entry) for entry in record.trace if entry.kind in DECISIONS],
        'failure': None if failure is None else _entry(failure),
        'histories': [],
        'manifest': {'comparison_scales': [list(pair) for pair in record.manifest.comparison_scales]},
        'readings': _readings(paths, times, [row.values for row in rows]),
    }


def _entry(entry):
    """One entry of a trace. Only a draw is decided by what it says."""
    details = [[name, repr(value)] for name, value in entry.details] if entry.kind == 'draw' else []
    return {
        't': float(entry.t),
        'kind': entry.kind,
        'part': entry.part,
        'owner': entry.owner,
        'details': details,
    }


def _readings(paths, times, rows):
    return {'paths': paths, 'times': times, 'values': [[_reading(value) for value in row] for row in rows]}


def _reading(value):
    """A value that `read` gives, as JSON: a number, a yes/no, a text, or an unavailable value."""
    if value is None or isinstance(value, bool | str):
        return value
    if isinstance(value, int | float):
        return float(value)
    reason = getattr(value, 'reason', None)
    return {'unavailable': reason} if reason is not None else repr(value)


if __name__ == '__main__':
    print(json.dumps(measured(json.loads(sys.argv[1]))))
