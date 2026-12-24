"""The engine: it runs a program under a configuration, and gives, reads and reports the record of the
run. This file is the one door of the engine. Everything outside this folder takes these names from here
and imports no module of the engine (tests/architecture/test_door.py).

- **Run**: `run` gives the record of a run, or the checkpoint of a run that a breakpoint stops. `resume`
  goes on with a checkpoint, in this process or another. `dumps` and `loads` write and read the file of a
  checkpoint, and `validate_checkpoint` says whether a program and this engine can go on with one.
  `LiveRun` is one run that stops, takes edits and goes on in place, for a session. `methods_for` gives the
  methods that can hold each connected set of a run, which `Configuration.method` chooses.
- **Read a record**: `read` gives the values of paths at times. `Reader` is the reader of one record:
  what the record lists, and the value, the history and the scale of a key. `paused` gives the entry that
  ends the record of a stopped run, and `stock_ledgers` the ledgers that a record offers. `requested`
  keeps of a record what a record of its request holds.
- **Name a value**: `key_of` and `name_of` go from a path to its record key and back. `unit_of` gives the
  unit and the scale of a key, and `declaration` what of the program declares it. `named` checks that a
  run of the program holds the key. `absent` says why the program leaves a property out.
- **Report**: `report` gives values with their units, labels, lags (`Lag`), status displays (`Shown`),
  evidence trails and near-ties. `reading_scale` gives the comparison scale of a reading.
- **Study**: `study` runs the named runs of a model, `configurations` gives their configurations,
  `run_all` runs one program under many configurations, and `edits_for` makes an edit document.
- **Sample**: `monte_carlo` samples one run under `SamplingSettings`. `sampled` gives the configuration of
  each sample, `sample_seed` its seed, and `stream` the numbers of an analysis that draws its own.
  `quantile` and `exceedance` estimate from the values of the samples.
- **Dynamics** (`napkin.dynamics`): `Field` gives the rates of a run at a state, and `ranges` the bounds of
  its values.
- **Failures**: `SimulationError` stops a run, `Outside` refuses a part of a program, and `InternalFault`
  is a defect of the engine. `KINDS` gives the kinds of a failure, and `kind_of` the kind of an error.
- **The digest**: `engine_digest` names the engine that this process runs, for the run store and for a
  checkpoint. `digest_of` is its rule for a set of files.

Each name loads its module on first use, by the rule of the names of `napkin` (`napkin._exports`). So the
import of one module of the engine loads no report, no study and no compiler. This file names each module
as text and never imports it. No module of this folder has the name of a function of the door, because the
import of that module would then hide the function.

**The choice of the engine, for tests only.** `ENGINES` gives, for each engine, the module of each name
that belongs to one engine. The environment variable `NAPKIN_ENGINE` names the engine that the door gives,
`timeline` without it (`chosen`). It lets the tests of the new core run on the old engine and on the new
one while both exist (docs/scoping/engine-core/README.md). It is no option of a user, and it goes with the
old engine. The studies, the store, the session and the commands take the engine from the door, so each of
them runs the chosen one, and the processes of a study inherit the variable.
"""

import os as _os
from functools import cache as _cache

from .. import _exports

DEFAULT = 'timeline'
# The engines: {the name of an engine: {a name of the door: the module of the package that defines it}}.
ENGINES = {
    DEFAULT: {
        'Field': 'field',
        'Lag': 'reports',
        'LiveRun': 'timeline',
        'Reader': 'timeline.record',
        'Shown': 'reports',
        'absent': 'timeline.record',
        'declaration': 'timeline.record',
        'dumps': 'timeline',
        'key_of': 'timeline.record',
        'loads': 'timeline',
        'methods_for': 'timeline',
        'name_of': 'timeline.plan',
        'named': 'timeline.record',
        'paused': 'timeline',
        'ranges': 'field',
        'read': 'timeline',
        'reading_scale': 'reports',
        'report': 'reports',
        'requested': 'timeline.record',
        'resume': 'timeline',
        'run': 'timeline',
        'stock_ledgers': 'timeline.record',
        'unit_of': 'timeline.record',
        'validate_checkpoint': 'timeline',
    },
}


@_cache
def chosen():
    """The name of the engine that the door gives (see the module). The process reads `NAPKIN_ENGINE`
    once, at the first use of the engine, so that all its names come from one engine. A name that
    `ENGINES` does not have is a ValueError."""
    name = _os.environ.get('NAPKIN_ENGINE') or DEFAULT
    if name not in ENGINES:
        raise ValueError(f'NAPKIN_ENGINE names no engine: {name!r}. The engines are {", ".join(ENGINES)}')
    return name


def _of_the_engine(name):
    """The module of the chosen engine that defines a name of the door."""
    given = ENGINES[chosen()]
    if name not in given:
        raise NotImplementedError(f'the engine {chosen()!r} gives no {name!r}')
    return given[name]


# The names of the package: {name: the module of the package that defines it, or for a name of the chosen
# engine the function that gives this module}.
_EXPORTS = {
    'InternalFault': 'failures',
    'KINDS': 'failures',
    'Outside': 'failures',
    'SamplingSettings': 'sampling',
    'SimulationError': 'failures',
    'configurations': 'studies',
    'digest_of': 'digest',
    'edits_for': 'studies',
    'engine_digest': 'digest',
    'exceedance': 'expectations',
    'kind_of': 'failures',
    'monte_carlo': 'uncertainty',
    'quantile': 'expectations',
    'run_all': 'studies',
    'sample_seed': 'sampling',
    'sampled': 'sampling',
    'stream': 'sampling',
    'study': 'studies',
    **dict.fromkeys(ENGINES[DEFAULT], _of_the_engine),
}
__all__ = list(_EXPORTS)
__getattr__, __dir__ = _exports(globals(), _EXPORTS)
