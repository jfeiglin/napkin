"""The models of the reproductions of the audit of December 2026 (`models/`, copies of
`docs/audit/repro/`), compiled, and run with the method that the plan chooses or with one that a test
names (`Configuration.method`)."""

from dataclasses import replace
from pathlib import Path

from napkin.engine import read
from napkin.engine.timeline import Plan, Run
from napkin.model.compile import compile_text

MODELS = Path(__file__).parent / 'models'
UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}
# The engine integrates a set whose rates move with Radau at rtol 1e-9 (docs/engine/methods.md,
# "Integration tolerances"). After many steps the error of a value is a small multiple of that. This
# tolerance is a thousand times rtol, and far below each wrong answer that the audit found.
CLOSE = {'rel': 1e-6, 'abs': 1e-6}


def compiled(name):
    """The compiled model `models/<name>.scn`: its program and its configuration."""
    return compile_text((MODELS / f'{name}.scn').read_text(encoding='utf-8'), UNITS)


def ran(name, method=None):
    """The program of a model and the record of its run, on the method that the plan chooses or on
    `method`."""
    model = compiled(name)
    configuration = model.configuration if method is None else replace(model.configuration, method=method)
    return model.program, Run(Plan.of(model.program, configuration)).run()


def values(program, record, path, times):
    """The values of `path` at `times`."""
    (reading,) = read(record, program, [path], [float(time) for time in times])
    return list(reading.values)


def message(record):
    """The message of the failure of a run, or None."""
    return None if record.failure is None else record.failure.detail('message')
