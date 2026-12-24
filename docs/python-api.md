# The Python API

The public Python API is the list of names in `_EXPORTS` of `napkin/__init__.py`. Each name loads
its module when a script first uses it, so `import napkin` loads no compiler, no engine, and no
numpy or scipy. Every other name of the package is internal and can change in a minor version. The
words **model**, **package**, **variant**, **input**, **run**, **named run**, **configuration**,
**record**, **reading**, **path**, **edit**, **breakpoint**, **checkpoint** and **study** have the
meanings of [the terms](language/README.md#terms).

| Name | Module | What it gives |
| --- | --- | --- |
| [`load_scenario`](#load_scenario) | `napkin.model.compile` | The compiled model of a package, of a variant or of a model file |
| [`load_package`](#load_package) | `napkin.package` | The compiled model of each variant of a package, or of its main file |
| [`run`](#run) | `napkin.engine` | The record of one run, or a checkpoint |
| [`read`](#read) | `napkin.engine` | The values of paths at times, from a record |
| [`report`](#report-and-lag) | `napkin.engine` | The values of paths at times, with units, labels, lags, evidence trails and near-ties |
| [`Lag`](#report-and-lag) | `napkin.engine` | A lag of a report |
| [`Session`](#session) | `napkin.session` | One run, stopped at breakpoints, edited, saved and resumed |
| [`study`](#study) | `napkin.engine` | The records of the named runs of a model |
| [`edits_for`](#study) | `napkin.engine` | An edit document for the revision of a model |
| [`monte_carlo`](#monte_carlo) | `napkin.engine` | A Monte Carlo study of one run of a program |
| [`spread`](#spread) | `napkin.spread` | The module of the Monte Carlo study of one run of a model |
| [`store`](#store) | `napkin.store` | The module of the run store, which keeps the record of each run between processes |
| [`instances`](#instances) | `napkin.model.views` | The members of a template, with their links |
| [`dynamics`](#dynamics) | `napkin.dynamics` | The module of the field, the equilibria, the branches, the thresholds and the sensitivity of a run |

`napkin.__version__` is the version of the package. `napkin.SCHEMA_VERSION` (`"0.0.1"`) is the
version of the edit document.

**How the names load.** One function of `napkin/__init__.py`, `_exports`, gives the names of the
package on first use. It also gives the names of `napkin.engine` and `napkin.model`. Of these, only the
names of the table above and the names that this page writes with their package
(`napkin.engine.SamplingSettings`) are public. A package file has a table of its names. The table gives
the module that defines each name, as its path in the package (`'model.compile'` for `load_scenario`). The
rules:

- A name of the table gives the object of that name in its module, and the module keeps it after the
  first use.
- The table of `napkin.engine` can give a function in place of a path. The function gives the path when a
  script first uses the name.
- A name whose path is the name itself gives the module (`spread`, `store`, `dynamics`).
- Any other name that does not start with `_` gives the module of the package of that name, if there
  is one (`napkin.paths`). Else the name is no attribute (`AttributeError`).

A test fails if a module of the package gives its names in another way
(`tests/architecture/test_exports.py`). `napkin.engine` is the one door of the engine: a module outside the
engine that takes a name from one of its modules (`napkin.engine.timeline`) fails a test
(`tests/architecture/test_door.py`).

The examples on this page ran in a folder that holds the `examples/` folder of this repository. Each
example shows the output that it printed.

## load_scenario

```text
napkin.load_scenario(path, *, run=None, edits=None)
```

`path` is a package folder, its `model.scn`, the folder or the `model.scn` of a variant, or another
model file. `run` names a named run, and `edits` is an edit document
([cli.md](cli.md#the-edit-document)). The result is a `Compiled`
([compiler.md](compiler.md#the-two-entry-points)):

| Field or function | What it gives |
| --- | --- |
| `declared` | The declared model: its scenario line, entities, members, values, options, named runs and records |
| `program` | The program that the engine runs |
| `configuration` | The configuration of the run that `run` and `edits` chose: the default run when both are None |
| `reports` | The warnings, each a `Problem` that refuses nothing |
| `model_hash` | The model hash, which an edit document names |
| `table` | The side table: the place, the label, the evidence and the title of each part |
| `configure(run=None, edits=None, options=None)` | The configuration of another run of this model |
| `artifact()` | The program with its side table, as a file keeps it |

A file that does not exist raises `FileNotFoundError`. A model that does not compile raises
`napkin.model.LanguageError`, whose `problems` hold each problem with its code and its place.

```python
import napkin

model = napkin.load_scenario('examples/incident_response_tempo')
print(model.declared.scenario.title, [item.name for item in model.declared.runs][:2])
print(model.configure('rapid_response').inputs[1])
```

```text
Attack tempo and incident response ['standard', 'rapid_response']
InputValue(member='response', name='containment_delay', value=Quantity(number=2, unit='h'))
```

## load_package

```text
napkin.load_package(path)
```

`path` is a package folder or its `model.scn`. The result is `{name: Compiled}`: `{package: model}`
for a package with no variants, else `{package:variant: model}` for each variant, in name order. One
`LanguageError` holds the problems of every model that fails. A problem of the main file shows once.

The package `demo` comes from `napkin new demo --variants east,west` ([cli.md](cli.md#napkin-new)):

```python
import napkin

for name, model in napkin.load_package('demo').items():
    record = napkin.run(model.program, model.configuration)
    (served,) = napkin.read(record, model.program, ['people_served'], [720])
    print(name, served.values, served.unit)
```

```text
demo:east (600.0,) people
demo:west (900.0,) people
```

## run

```text
napkin.run(program, configuration, breakpoints=())
```

The function runs a program under a configuration to the horizon of its request, and gives the
`Record` of the run (`napkin/program/record.py`). A run that fails gives the record up to the time at
which it stopped, with its failure. A run that one of `breakpoints` stops gives a `Checkpoint`
(`napkin/program/checkpoint.py`); [`Session`](#session) is the simple way to use breakpoints.

A part that the engine does not run stops the run with a failure of the kind `outside`. If the plan
refuses the part, the record holds no history and only the failure, at 0 h. A check of the engine
on its own work that fails raises a `napkin.engine.InternalFault`, a defect of the engine:
a run that meets it stops with a failure of the kind `internal`, also at 0 h where the plan finds
it, and `methods_for` and `napkin.dynamics` let it leave as it is. The engine refuses a
configuration that the program cannot take with `napkin.program.config.ConfigurationError`. The
failure of a record gives its kind (`record.failure.detail('kind')`, one of
`napkin.engine.KINDS`) and its words (`detail('message')`): see "When a run stops" in
[engine/README.md](engine/README.md#when-a-run-stops).

A `Record` has its `manifest`, its `histories`, its `trace` and its `failure`. `record.entries(kind)`
gives the entries of the trace, each of a kind of `napkin.program.record.KINDS`, and
`record.near_ties()` gives the decisions within the tolerance of their boundary. The manifest keeps
the numerical settings of the run (`record.manifest.numerics`), and a reader of the record works under
them: a value that the reader works out has the bands and the tolerances of the run.

A `Checkpoint` has the `program`, the `engine` that ran it, the `configuration`, the `breakpoints`, the
`stop`, the logical `state` at the stop, the `record` so far, the `edits` and the `saved` state of the
engine (bytes). `napkin.engine.dumps(checkpoint)` gives the bytes of its file, and
`napkin.engine.loads(data)` gives the checkpoint again, in this process or in another: it
makes the run again from the saved state, which gives the state and the record. A
[`Session`](#session) saves and loads with them.

```python
import napkin

model = napkin.load_scenario('examples/reservoir')
record = napkin.run(model.program, model.configuration)
print(record.manifest.horizon, record.failure)
print([(entry.t, entry.kind, entry.part) for entry in record.entries('commit')])
```

```text
120.0 None
[(40.0, 'commit', 'operator.decide.step[0]')]
```

### The method of a run

Between two moments, each connected set of a run runs on one of four methods
([engine/methods.md](engine/methods.md)). The engine chooses the method of each set. A configuration
can choose one method for the run (`Configuration.method`, from `napkin.program.config.METHODS`):

| Method | The sets that it runs |
| --- | --- |
| `lines`, `sparse` | Each set that no declared solver owns |
| `declared`, `moving_declared` | Each set of a declared solver |
| None (the default) | No set: the engine chooses the method of each set |

A set that the method does not run keeps the method that the engine chooses. If the method cannot
hold a set that it runs, the run stops with a failure of the kind `method_cannot_hold` that names the
set. The run stops at its start, or at the moment that makes the set. No other method runs that set.
A name that is not a method raises `ConfigurationError`. Two older names stay accepted: the
configuration reads `component` as `sparse` and `family` as `lines`, which run each set that the older
methods ran.

The manifest of the record keeps the method (`record.manifest.method`). A checkpoint keeps it in its
configuration, so a resumed run uses the same method.

`napkin.engine.methods_for(program, configuration)` gives the methods that can hold each connected
set at the start of a run: `{the name of the set: the methods}`. The name of a set is the name of its
first flow, or of its solver.

```python
from dataclasses import replace

import napkin
from napkin.engine import methods_for

model = napkin.load_scenario('examples/reservoir')
print(methods_for(model.program, model.configuration))
record = napkin.run(model.program, replace(model.configuration, method='sparse'))
print(record.manifest.method, record.failure)
record = napkin.run(model.program, replace(model.configuration, method='lines'))
print(record.failure.t, record.failure.detail('kind'))
print(record.failure.detail('message'))
```

```text
{'reservoir.storm': ('sparse',)}
sparse None
0.0 method_cannot_hold
reservoir.storm: the method lines, which the configuration chooses, cannot hold this connected set (docs/engine/methods.md)
```

### The limits and the budgets of a run

Four settings of a configuration bound the work of a run and the size of its record. No statement of
the language and no flag of a command sets them: the configuration of a compiled model has their
defaults, and a Python caller sets them with `dataclasses.replace`.

| Setting | Default | What it bounds | A run that passes it |
| --- | --- | --- | --- |
| `Limits` (`max_occurrences`, `max_active`, `max_rounds`) | 1,000,000; 100,000; 1,000 | The starts of one event over the run, the occurrences of one event that are active at once, and the rounds at one time ([language/events.md](language/events.md#limits-of-a-run)) | Stops with `occurrence_limit` or `round_limit`, which names the limit and the event. |
| `Budgets` (`fair_programs`, `newton_steps`, `qp_iterations`) | 1,000; 500; 100,000 | The work of one solve of a declared solver: the linear programs of its fair sharing, the Newton steps of each distance stage, and the iterations of the exact fallback of a distance stage ([engine/solver.md](engine/solver.md#budgets)) | Stops with `solve_failed`. A distance stage that passes `newton_steps` goes to its fallback. |
| `Numerics.max_evaluations` | 2,000,000 | The evaluations of the rates of one connected set over the run, on Sparse and MovingDeclared | Stops with `evaluation_budget`. |
| `Request.pieces` | 10,000,000 | The pieces of the histories that the record keeps | The record ends at the last check whose history fits, with the failure `record_budget`. |

Each is a setting because it stops a runaway run or a costly solve, not because it shapes an answer.
A run that stays within them gives the same histories and the same trace whatever they are. A run
that passes one stops with the failure of its kind, and the engine gives no other answer in its
place. Each counts work, never seconds, so a run that succeeds on one machine succeeds on another.
Each is a whole number from 1, and the configuration refuses any other value (`ConfigurationError`):
no value turns one off. A caller lowers one to stop a run sooner, or raises one for a run that
passes it. The run store keeps a run under its whole configuration, so these settings are part of
the key of a stored run.

```python
from dataclasses import replace

import napkin
from napkin.program.config import Limits

model = napkin.load_scenario('examples/reservoir')
numerics = replace(model.configuration.numerics, max_evaluations=10)
record = napkin.run(model.program, replace(model.configuration, numerics=numerics))
print(record.failure.t, record.failure.detail('kind'))
record = napkin.run(model.program, replace(model.configuration, limits=Limits(max_rounds=100)))
print(record.failure)
```

```text
0.0 evaluation_budget
None
```

### The time between two moments

`Numerics.crossing`, 1e-8 h by default, is the half width of the window of a moment. The window
of a moment at time t holds the times from t − `crossing` to t + `crossing`, both ends included. The
first time that a run tells apart from t is the first float time past t + `crossing`. A time at
exactly t + `crossing` is in the window: it is never also apart from t. Unlike the limits and the
budgets above, `crossing` shapes the answers of a run:

- A time at most `crossing` after a moment is due at that moment, so a stage or a horizon whose time
  carries the roundoff of a value computed elsewhere joins it. A contact in the window of a moment
  joins the moment where its stock is within its band of the threshold
  ([language/numerics.md](language/numerics.md#contacts-and-placement)). A change of a trigger's
  condition that the engine finds in the window of a moment, after that moment, is placed at the
  first time told apart.
- The engine places a change of a trigger's condition, and of the entry that a keyed read selects,
  to within `crossing`. It places the arrival of a stock at a bound at its root, to within 4 units of
  the float epsilon times (1 h + the time), whatever `crossing` is
  ([language/numerics.md](language/numerics.md#where-a-change-is-placed)). The record places each
  change of a yes/no that it fits to within `crossing`.
- A run whose solver takes 1,000 accepted steps in a row, each shorter than `crossing`, stops with
  `chattering`. An evaluation of the rates that fails in a step no longer than `crossing` does not
  stop the run there: the step goes on the line of the rates at its start, to the first time on that
  line at which the rates have no value. An event on the line, such as the root of a switch, ends it.
  Else the run stops at that time, with `evaluation`, and the record gives each value before it and
  `Unavailable` after it
  ([engine/README.md](engine/README.md#when-a-run-stops)).

It is a setting as the tolerances of integration are: a time that a run computes in floats carries
roundoff, so the engine tells two moments apart only from a least time, above that roundoff and below
the shortest time that a model means between two moments. No statement of the language and no flag of
a command sets it: a Python caller sets it with `dataclasses.replace` on `configuration.numerics`, as
`max_evaluations` above. A run under another `crossing` can group other moments, and so give other
answers. The run store keeps a run under its whole configuration, this setting included.

## read

```text
napkin.read(record, program, paths, times)
```

The function gives one `Reading` for each path, in order. A `Reading` has its `path`, its `key`, its
`unit` (the declared unit) and its `values`, one for each time, in order. Times are in hours.

A value comes only from what the record holds. Any other value is `Unavailable` with its reason.
These values are `Unavailable`:

- a value at a time before the run, after its horizon or after its stop;
- a value that the record does not hold;
- a value of an occurrence before its start.

A request or a capacity that is a formula is a rate: at each time it gives the value that the step of
the run used there, which a read of the rate in the run also gets. Inside the band of a switch that it
reads, it gives the side that the step held, or equal where the step read the switch on its band. A
keyed read by the time in a rate selects its entry at its key times
([numerics.md](language/numerics.md#the-band-rule)). A comparison that is written in a formula that
is no rate, as a `formula(...)` value, reads its band, and so does a keyed read in it: a keyed read
by the time selects the entry of a key time from where the time enters the band of the key time. A
formula that reads a rate gets the value of the rate.

A path that names no value of the program raises `KeyError`.

A record has one reader (`napkin.engine.Reader.of`), which the first read of the
record makes, with its plan. Every later `read` and `report` of the record shares it, so a second read
builds nothing again.

```python
import napkin

model = napkin.load_scenario('examples/piano_tuners')
record = napkin.run(model.program, model.configuration)
for reading in napkin.read(record, model.program, ['tunings_done', 'tuners.due'], [0, 4380, 8760]):
    print(reading.path, reading.unit, reading.values)
```

```text
tunings_done tunings (0.0, 1461.768743696291, 2923.537487392582)
tuners.due tunings (5000.0, 3538.231256303709, 2076.462512607418)
```

## report and Lag

```text
napkin.report(record, program, configuration, paths, times, lags=None, options=(), *, table=None,
              trails=True)
napkin.Lag(shortest, longest)
```

`report` reads the values of `paths` at `times` from one record, as `napkin run` shows them
([cli.md](cli.md#napkin-run)). Give the side table in `table` (`Compiled.table`) for the labels, the
titles and the evidence. `lags` maps a path to its `Lag`. `options` names the options of the run,
whose settings the evidence trails cite. The trails cost more time than the values: with
`trails=False`, the report builds no trail, and each `trail` and the `records` are None. A time
outside the run raises `ValueError`. A rate reads as [`read`](#read) gives it: inside the band of a
switch, its trail cites what its step read on its sides and what the comparison band read.

`Lag(shortest, longest)` is a uniform lag of a report, in hours. The value at a time t is the mean of
its history from t − `longest` to t − `shortest`. Equal ends are a fixed delay. A lag is valid only
for a number that a proof says never falls over the run. Without that proof, the value keeps its
plain read, and its `note` gives the reason. A window that starts before 0 h is `Unavailable`.

The result is a `Report`:

| Field | What it holds |
| --- | --- |
| `times` | The times of the report |
| `values` | One `Reported` for each path: its `path`, `unit`, `label`, `title`, `values`, `lag`, `note` and evidence `trail` |
| `near_ties` | Each decision within the tolerance of its boundary (`NearTie`) |
| `end`, `stopped` | The time to which the record reaches, and why it stopped there (None for a run to its horizon) |
| `records` | Each `record` declaration that a trail cites: its name, its kind and its text |

```python
import napkin

model = napkin.load_scenario('examples/piano_tuners')
record = napkin.run(model.program, model.configuration)
found = napkin.report(
    record,
    model.program,
    model.configuration,
    ['tunings_done'],
    [0, 4380, 8760],
    {'tunings_done': napkin.Lag(730, 1460)},
    table=model.table,
)
(value,) = found.values
print(value.label, value.unit, value.values[1:])
print(value.note)
print(value.values[0].reason)
```

```text
Tunings done in the year tunings (1096.3265577722182, 2558.0953014685088)
what changes it adds to what it counts or moves within it: tuners.tune of tuners
the lag of tunings_done at 0 h reads it from -1460 h, before the run starts at 0 h: the record holds no value then
```

## Session

```text
napkin.Session(program, configuration, breakpoints=(), *, table=None)
napkin.Session.load(path, program, *, configuration=None, table=None)
```

A session plays one run and stops at its breakpoints. A breakpoint is a
`napkin.program.checkpoint.Breakpoint(at, owner='')`. `at` is the origin of an event, a stage or a
statement (`operator.decide.step[0].do[1]`), and `owner` limits it to one member or one occurrence.
`Compiled.table.executable()` lists the locations of a model. `napkin play` is one client of a
session ([cli.md](cli.md#napkin-play)).

| Call or field | What it does |
| --- | --- |
| `advance()` | Go on to the next stop and give its checkpoint, or None at the end of the run |
| `view(paths=None)` | The stop as a `View`: the stop, its place in the source, what runs next, the values (each a `Shown`: `path`, `value`, `unit`, `label`, `editable`, `choices`), the edits and the draws of the stage before the stop |
| `edit(path, value)` | Give a live stored value a new value at the stop, in its declared unit. The engine checks the type and the bounds |
| `save(path)` | Write the checkpoint, with its edits, to a file |
| `Session.load(path, program, ...)` | Go on from a saved checkpoint, in this process or a fresh one |
| `checkpoint`, `record` | The present checkpoint, with the edits so far, and the record at the end |

A session refuses an unknown location and a location in the body of a trigger with
`napkin.program.checkpoint.CheckpointError`. It refuses a checkpoint of another program, another
engine or another configuration by name.

The file that `save` writes (`napkin.engine.dumps`) holds the program's file, the run's
configuration, breakpoints, stop and edits, and the saved state of the engine, each in canonical bytes
(`napkin/program/canonical.py`). It holds no copy of the record or of the logical state:
`Session.load` (`napkin.engine.loads`) makes the run again from the saved state, and the run
gives them. Nothing before the stop runs again, and a session keeps no log of its stops and edits: it
goes on from its checkpoint, and a resumed session with no further edit gives the record of the run
that did not stop, bit for bit ([numerics.md](language/numerics.md#reproducibility)). A file of
another format or of another version of the engine is refused by name.

```python
import napkin
from napkin.program.checkpoint import Breakpoint

model = napkin.load_scenario('examples/reservoir')
stop = Breakpoint('operator.decide.step[0].do[1]')
session = napkin.Session(model.program, model.configuration, [stop], table=model.table)
session.advance()
for shown in session.view(['reservoir.water', 'operator.decide#0.order']).values:
    print(shown.path, shown.value, shown.choices)
session.edit('operator.decide#0.order', 'WAIT')
session.save('stop.checkpoint')
while session.advance() is not None:
    pass
print(napkin.read(session.record, model.program, ['reservoir.gate'], [120])[0].values)
```

```text
reservoir.water 0.7 None
operator.decide#0.order OPEN ('OPEN', 'WAIT')
('CLOSED',)
```

## study

```text
napkin.study(model, runs=None, edits=None, *, jobs=1)
```

`model` is a `Compiled`. The result is `{name: record}` for each named run of `runs`, or for each
named run of the model. When the model has none, the result is `{None: record}` of the default run.
The study checks the edit document whole, in every run, before any run starts. Each run goes through
the run store when a store is active ([cli.md](cli.md#the-run-store)).

`jobs` above 1 runs the runs on that many new processes. The results come in the order of the runs.

`napkin.edits_for(model, edits=None)` gives an edit document for the model's revision. The
document has the schema version and the model hash, with the keys `set`, `options`, `runs` and
`reason` of `edits`.

```python
import napkin

model = napkin.load_scenario('examples/incident_response_tempo')
for name, record in napkin.study(model, ['standard', 'rapid_response']).items():
    print(name, napkin.read(record, model.program, ['attack.blocked'], [24])[0].values)
edits = napkin.edits_for(model, {'set': {'response.detection_delay': '5 h'}})
slower = napkin.study(model, ['rapid_response'], edits)
print(napkin.read(slower['rapid_response'], model.program, ['attack.blocked'], [24])[0].values)
```

```text
standard (4.0,)
rapid_response (6.0,)
(5.0,)
```

## monte_carlo

```text
napkin.monte_carlo(program, configuration, paths, times, settings=None, *, table=None,
                   confidence=0.95, with_scales=False, jobs=1, central=None)
```

The function reads the values of `paths` at `times` in a central run and in each sample of a run.

1. The central run is the configuration in `median` mode. It gives each value's unit, label and
   central value. If you ran it already, give its record in `central`: the study then does not run
   it again. That record can hold more values than `paths`. If that record stops before its horizon,
   the study runs the central run itself, because a record of more values can stop at its budget of
   pieces. A central run that stops refuses the study before any sample runs.
2. Each sample is the configuration in `sampled` mode, with its own seed.
   `napkin.engine.SamplingSettings(samples=200, seed=0)` gives the number of samples and
   the seed of the study.
3. A sample that stops before its horizon refuses the study. `refused` names each such sample, and
   the study has no summary.

Give the side table in `table` (`Compiled.table`) for the labels. A path that the program does not
have raises `KeyError`. A time outside the run raises `ValueError`. The result is a `MonteCarlo`:

| Field or function | What it holds |
| --- | --- |
| `settings`, `paths`, `times` | The settings and the selection of the study |
| `central` | The report of the central run |
| `samples` | Each `Sample`: its seed, its values, its draws, its number of near-ties and why it stopped |
| `spread(path, t)` | The `Spread` of a path at a time: its `unit`, its `label`, its `summary` and its `drivers` |
| `refused` | Why the study has no summary, or None |

A `summary` has `central`, `mean` (an estimate with `value`, `low` and `high`), `sd`, `sem`, `least`,
`greatest` and `percentiles`. A value that is no number in every sample has no summary, and
`reason` says why. The `drivers` are the draws in the order of their rank correlation with the value.

```python
import napkin
from napkin.engine import SamplingSettings

model = napkin.load_scenario('examples/piano_tuners')
study = napkin.monte_carlo(
    model.program,
    model.configuration,
    ['tunings_done'],
    [8760],
    SamplingSettings(samples=50, seed=1),
    table=model.table,
)
found = study.spread('tunings_done', 8760)
print(found.unit, found.summary.central, round(found.summary.mean.value, 1))
print(found.drivers)
```

```text
tunings 2923.537487392582 2900.9
(('tuners.rate.draw[0]', 'tuners', 0.9999999999999999),)
```

## spread

```text
napkin.spread.spread(model, paths, times=None, *, run=None, edits=None, samples=200, seed=0,
                     with_scales=False, jobs=1)
```

`napkin.spread` is a module. Its function `spread` is the Monte Carlo study of one run of a model, as
`napkin sample` asks for it ([cli.md](cli.md#napkin-sample)).

- `model` is a path that `load_scenario` reads, or a `Compiled`.
- `run` names a named run, and `edits` is an edit document. The function checks the document first,
  and a problem raises `LanguageError` before any run starts.
- `times` are in hours. Without them, the study reads at the horizon of the run.
- `samples` and `seed` are the settings of the study. `jobs` is the number of processes.

The result is a `MonteCarlo` ([monte_carlo](#monte_carlo)). A pool starts its processes with `spawn`,
and each process imports the main module of the script. So a script with `jobs` above 1 calls
`spread` under `if __name__ == '__main__':`.

```python
from napkin.spread import spread


def main():
    found = spread('examples/piano_tuners', ['tunings_done'], samples=100, seed=0, jobs=2)
    if found.refused is None:
        mean = found.spread('tunings_done', 8760).summary.mean
        print(round(mean.value, 1), round(mean.low, 1), round(mean.high, 1))


if __name__ == '__main__':
    main()
```

```text
2918.0 2853.5 2982.4
```

## store

```text
napkin.store.default_directory()
napkin.store.use(directory)
```

`napkin.store` is a module. The run store keeps the record of each run, so that no process runs the
same run twice ([cli.md](cli.md#the-run-store) gives its key and its size limit). A script uses no
store until it turns one on. These two functions of the module are public:

- `default_directory()` gives the folder of the store that the commands use: the folder that
  `NAPKIN_STORE` names, or None when it is `off`. Without it, `.cache/runs` in a source checkout, else
  `~/.cache/napkin/runs` (or under `XDG_CACHE_HOME`).
- `use(directory)` is a context manager. Inside its block, `study` and `run_all` keep each record in
  the store in `directory`, and read a record that the store holds. None turns the store off in the
  block. After the block, the store of the process is the one before it. The processes of a study
  with `jobs` above 1 use the store of their parent.

The other names of the module are internal.

```python
import napkin

model = napkin.load_scenario('examples/incident_response_tempo')
with napkin.store.use(napkin.store.default_directory()):
    records = napkin.study(model, ['standard'])
print(records['standard'].end)
```

```text
24.0
```

## instances

```text
napkin.instances(compiled, template)
```

The function gives `[{name, links}]` for each member of a template, in the order of creation. `links`
maps each link to the id of the member that it names.

The package `pumps` holds this model and a table `tanks.csv` with the rows `north,100` and
`south,20` under the header `id,water: L @guess`. Its `units.json` gives the unit `L`.

```scn
scenario "Pumps between tanks"
    horizon 1 day

Tank:
    "A tank."
    water: L = 100 L in [0 L,] scale 100 L @guess
        "Water in the tank"

Pump:
    "A pump that moves water from one tank to another."
    origin: Tank
    destination: Tank
    input rate: L/h = 2 L/h in [0 L/h, 10 L/h] @guess
        "Water that the pump moves in an hour"
    flow pump: this.origin.water -> this.destination.water @guess
        request = formula(this.rate)

tanks: Tank from "tanks.csv"

lift: Pump
    origin = tanks.north
    destination = tanks.south

record guess: assumption "An example value."
```

```python
import napkin

model = napkin.load_scenario('pumps')
print(napkin.instances(model, 'Tank'))
print(napkin.instances(model, 'Pump'))
```

```text
[{'name': 'tanks.north', 'links': {}}, {'name': 'tanks.south', 'links': {}}]
[{'name': 'lift', 'links': {'origin': 'tanks.north', 'destination': 'tanks.south'}}]
```

## dynamics

`napkin.dynamics` is a module. It reads the engine's own field of a run, so it analyses the equations
that the engine runs. It gives data, and it changes no program and no record.

```text
napkin.dynamics.vector_field(program, configuration, values=None)
```

`vector_field` gives the `VectorField` of a run at its start. `values` gives inputs other values:
`{path of an input: value}`, a number in the input's declared unit, a yes/no, the name of an enum
member, a text or a distribution.

- The state is the stocks of the connected sets whose rates move (`names`), in canonical units.
- `field(x, t=0.0)` gives the rates of those stocks, per hour, at the state `x` and the time `t`.
- `field.start` is the state at the start, and `field.values(x)` gives each stock in its own unit.
- The values that do not move between moments keep their values at the start. No stage runs, and no
  trigger fires.

What the module promises:

- **The equations of a run.** The field starts the run as every run starts: the values at the start,
  the checks of the setup, and the size and the bounds of each stock. Then each connected set starts
  at time 0, on the method of a run: `Configuration.method` chooses it, or the engine chooses it (see
  [The method of a run](#the-method-of-a-run)). The rates of the field are the rates that this method
  integrates in a run.
- **Inside the bounds.** No bound holds a stock, so the field is the field inside the bounds.
  Capacities, the settings of endpoints and local sharing apply.
- **Where the field has a value.** A request below zero by more than its comparison band stops a
  run. At such a state the field has no value: `field(x)` gives `OutsideDomain`, as it does where a
  formula fails. A derivative next to such a state takes the difference on the side that has a value.
- **No field.** A connected set of a declared solver whose problem moves has no field. A set whose
  rates read what a declared solver gives has no field too. `vector_field` names the set
  (`ValueError`).
- **The interface.** The module reads the engine through the names of `napkin.engine` only: the field of
  a run at its start (`Field`), the ranges of the values of a program (`ranges`), and the names that run
  and read. `Field` reads the method of each set only through the interface of the methods: the rates at a
  state (`Way.rates`). Tests make sure of this (`tests/architecture/test_door.py`, `test_dynamics.py`).

| Function | What it gives |
| --- | --- |
| `equilibria(field, *, t=0.0, starts=32, seed=0, box=None, tol=1e-10, include=())` | Each distinct equilibrium (`Equilibrium`: `state`, `eigenvalues`, `stability`, `value(name)`) |
| `equilibrium_at(field, x, t=0.0)` | The equilibrium at `x`, with its derivative and its stability |
| `continue_equilibrium(program, configuration, parameter, span, ...)` | A branch of equilibria as an input or the time `t` moves, with its folds and Hopf points |
| `fold_curve(program, configuration, parameter, span, second, grid, ...)` | The folds of the branch for each value of a second input |
| `input_threshold(program, configuration, name, low, high, classify, *, tol)` | The value of an input where the class of the run's end changes |
| `state_threshold(program, configuration, path, low, high, classify, *, tol)` | The start value of a stored value where the class of the run's end changes |
| `input_factors(program, configuration, names)`, `run_function(program, configuration, path, *, time=None)` | The ranges of inputs, and a function of their values: the value of a path at a time |
| `morris(f, factors, ...)`, `sobol(f, factors, *, samples, ...)` | Morris screening and Sobol indices of such a function |

`equilibria` searches from the state at the start and from `starts` seeded points of a box. `box`
gives the stocks their spans: `{name of a stock: (low, high)}`, in canonical units. A stock that `box`
does not name spans its value at the start plus or minus three sizes, inside its bounds. Thus the
search can miss an equilibrium far from the start. To find it, give a box that holds it, or a state
near it in `include`.

The model `room` is a waiting room. People come at a fixed rate, and a share of them leaves each hour:

```scn
scenario "A waiting room"
    horizon 2 days

room:
    "A waiting room that people enter and leave."
    input arrivals: people/h = 4 people/h in [0 people/h, 10 people/h] @guess
        "People who come in an hour"
    input leave: fraction/h = 0.1 fraction/h in [0.01 fraction/h, 1 fraction/h] @guess
        "Share of the people who leave in an hour"
    waiting: people = 10 people in [0 people,] scale 100 people @guess
        "People who wait"
    flow come: SOURCE -> this.waiting @guess
        request = formula(this.arrivals)
    flow go: this.waiting -> SINK @guess
        request = formula(this.leave * this.waiting)

record guess: assumption "An example value."
```

```python
import napkin

model = napkin.load_scenario('room')
field = napkin.dynamics.vector_field(model.program, model.configuration, {'room.arrivals': 5})
print(field.names, field(field.start))
for found in napkin.dynamics.equilibria(field):
    print(round(found.value('room.waiting'), 6), found.stability, found.eigenvalues)
```

```text
('room.waiting',) [4.]
50.0 stable [-0.1+0.j]
```

With 5 people in each hour and a share of 0.1 that leaves each hour, the room holds 50 people at
rest. The eigenvalue −0.1 per hour makes the rest state stable.
