# Changes

## Unreleased (language 0.2.4)

This release replaces the language and the engine. A model of version 0.0.1 does not compile: write
it again in the new language. [docs/language/changes.md](docs/language/changes.md) gives each removed
word and form, and what replaced it. The catalogue and the examples are in the new language.
[docs/README.md](docs/README.md) lists the new documentation.

**Recompile programs for language 0.2.4.** A value lookup now keeps its key for the comparison
settings of each run. Recompile from the model text and revalidate edits against its new hash.
Use the original engine to resume a checkpoint from an older build.

- `priority(...)` of a projection with a `where` ranks only the members that the `where` keeps, as in
  `priority(tanks.where(zone == 1).by(level).fill)`. The run ignored the `where` and ranked every member,
  without a message. A model that ranks this way has other results now.
- A declared solver no longer stops with `solve_failed` where a zero is right but for its roundoff: 0.3 less
  three times 0.1 is 3e-17, and the solver took it for a broken bound. The same holds for a zero that an exact
  solve leaves with no digit.
- A `solve_for:` that names a flow of an event is refused at compile time, with the reason. It ended with a
  Python error when the run started.
- Fair sharing in a large declared solver runs fewer programs: 32 in place of 75 at 3,000 places.
- Full stocks in a row now pass their inflow on for each request. The last digit of a request, or a first
  stock that got empty, could stop the run with `sharing_undetermined`.
- `napkin.engine` is the one public door of the engine. Import `run`, `read`, `resume`, `dumps`, `loads`,
  `report`, `study` and the other names from it ([docs/python-api.md](docs/python-api.md)). The modules
  `napkin.engine.report` and `napkin.engine.study` are now `reports` and `studies`: take their names from
  `napkin.engine`. `napkin.engine.timeline` still imports, and a later version removes it.
- Changes to formulas reach scheduled rates, assertions and proofs. Deferred delays retain the
  definitions in force at entry. Historical rate and lag reads follow the definitions in force
  at the reported time.
- A named Boolean rate condition switches at the same time as its inline expression.
- Allocation handles ties at capacities, and a small fraction of a large request can receive service.
  Each probe counts toward the fair-sharing budget.
- The Python API rejects nonfinite horizons, converts edits exactly before checking their bounds
  and accepts a single iterator of times for several requested values.
- A stage can give an endpoint its first capacity while its flow follows a changing request.
  The run now treats that endpoint as unlimited until the assignment. Previously it could
  fail at startup when converting the missing capacity to a fraction.
- Direct flows now follow a capacity introduced by a stage. Before the assignment they
  remain unlimited. Previously the recorded rate could ignore the new limit.
- A declared solver now reads a changing stock at each trial time when that stock sets the
  request or capacity of a direct flow. A rate falling from 3 to 1 L/h over two hours could
  previously be recorded as 1 L/h throughout.
- **Compatibility change for direct `SOURCE -> SINK` flows.** A negative request or capacity
  outside its comparison band now stops the run with `bad_setting` on every applicable method.
  Inside the band, it counts as zero. This closes the known issue where some methods published
  a negative rate and declared solvers could silently give zero for a negative request.
  Reversible routes still take signed requests. See [change 51](docs/design/decisions.md#change-51).

- A direct flow read by another formula now supplies its settled rate on held methods. A leg
  whose negative request is within the band carries zero. This also applies to direct legs.
- A follower probing a future invalid setting keeps the record up to the breach. Moving methods
  check the incoming arm through a clock switch and split a rate history at a clipping point.
  If the first allocation fails, none of its rates are available.
  See [the examples and arithmetic](docs/design/measurements.md#allocation-and-failure-records-after-e1e8410e).
- The record of a run that stops now gives the rates of the last complete allocation at that time,
  on every method. A stage that raised a meter from 2 L/h to 4 L/h in an allocation that then failed
  could be recorded as 4 L/h. A method that moves could lose the last complete rate at that time.
- A run that forces `moving_declared` on a solver whose rates a set of stocks reads now stops with
  the kind `method_cannot_hold`. It stopped with `moving_read`, as if the program were wrong.
- A request or a capacity that goes below zero less than 1e-8 h before a switch on the clock now stops
  the run, on every method and at the same time. A flow with a stock could miss it. The run stops at the
  first time of the breach, where it could stop up to 1e-8 h later before.
- A short dip of a setting below zero is now found where the time of the dip is a stored value, or
  another value that holds, as where it is a number in the program.
- Small random programs, run on each method and on the reference interpreter, found more wrong records:
  - A setting below zero for less than the band of the time before a switch on the clock is now found: a
    rate reads that switch with no band, so the engine reads a setting there with none too.
  - A setting that a stage gives a formula, and a later stage its number of before again, now takes that
    number in the record. The record kept the formula.
  - Where the settling of a moment fails, the record now has the level that a stage wrote at that moment,
    the rates that the legs of a flow had in the last complete sharing, and the request that the stage
    leaves in force. It had the level of before, a rate worked out from the refused request, and the
    request of the branch of before.
  - A set that is made at the horizon, where a timer of a trigger ends too, now has its values there.
  - A stock that meets its bound at the time of a switch of a pipe that reads its set now goes on from that
    level. The run could stop with an internal error, or give the level of an earlier time.
  - A request of a pipe that jumps over its capacity at a switch on the clock no longer stops the run
    with `contact_uncertified`. The pipe switches at the time of the clock, where it could switch up to the
    band of the time (1e-9 of it) before.
- A condition of several comparisons now changes its answer at the first of them. The engine could pass over
  it where a stock that the condition does not read filled or emptied before, and another comparison of
  the condition had a later time. So `when this.a <= 4 L or t >= 9 h` could fire hours late.
  This held for a trigger, a gate, a reset and an assertion.
- A flow that reads a rate now gets the rate in force where another flow of its set reads a rate that moves.
  It got zero for a rate that holds, with no message: a flow that asks `warm.actual_rate + 1 L/h` carried
  1 L/h beside a `warm` of 1 L/h. This held for a request, a capacity, a setting of an endpoint, a leg
  and a formula between them. Where the rate came from a declared solver, the run stopped with
  `read_too_early`.
- A stock now follows the served fraction of legs that touch no stock while a rate or a level that the legs
  read moves. The fraction kept its first value. A pipe that reads a declared solver that follows
  another set now moves with it too. A run that needs a declared solver that moves between two such sets
  stops with `moving_read`, where it could give a wrong record.
- A stage that writes a rank of a priority now orders its flows again at that time. The order
  stayed until something else changed the same flows.
- A run that stops between two stages of one time, which write a setting or a rank, now resumes to the record
  of the run that does not stop. It could raise a `KeyError`, or rank the flows by one new rank and one old.
- A flow that reads the rate of a flow whose capacity turns at a time, such as `abs(t - 1 h)`, no longer stops
  the program with a Python `RecursionError`.

**Four general methods.** The engine has no code for a shape of a model
([the plan](docs/progress.md#four-general-methods-2026-12-23)).

- The method Component is deleted, with its formulas for chains of compartments and for one form of
  a repayment. Sparse runs its sets. `Configuration(method='component')` still works, as an older name
  of `sparse`. A value that a formula gave can change within the accuracy of the solver: the largest
  relative change in the quick set of `tools.verify` is 8.7e-11.
  In the seven large models of its timing set it is 8.3e-9: in `juneau` the last field work ends 1.7e-8 h
  earlier, where its level enters the band of zero, as the reference interpreter has it. The formula ended it
  at zero. The others change by less than 7e-10 of the largest value of each result.
- A segment whose rates hold runs on a line, on every set of Sparse: where nothing that the rates
  read moves, and each condition that they read changes one time at most, no solver steps. The trace
  can show a contact at the end of such a segment that a step of the solver passed over before.
- A model made only of tanks that drain in proportion to their level is slower without its formula: 10
  tanks take 1.0 s in place of 0.14 s. The time now grows with the horizon
  ([measurements](docs/design/measurements.md#the-cost-of-no-closed-form)).
- A level that grows toward the largest float (1.8e308) stops the run at about a fifth of it, with the kind
  `chattering`: a sum inside the solver passes the largest float first. A formula reached it before.
- The checkpoint of a set inside a step has a new layout. Resume a checkpoint of an older build with that
  build.
- The method Family is deleted. Lines runs its sets, and `Configuration(method='family')` still works, as
  an older name of `lines`. A run gives the same values; a rate of zero can lose its minus sign. Two real
  models take 2% to 3% more time by this change alone, and synthetic groups of many copies 5% to 10%. A
  model in which most work is one small set that each event makes again takes 16% more.
- Two questions choose the method of a connected set, for each model: does a declared solver own its
  flows, and do its rates move between events ([methods](docs/engine/methods.md)).
- Sparse and MovingDeclared share one driver of a step, and a checkpoint keeps the step of each in one
  layout (`loop.Step`).
- A checkpoint has no placeholders for the fields of older builds. A long step no longer keeps the answer
  of its first read.
- The recorder fits the values of a step all at once, and Sparse finds what depends on what once for each
  schedule. The records are the same bit for bit.
- A long step of Sparse finds the settings at the times that the step cap reads together, and computes
  again only what reads a value that changed. The records are the same bit for bit; `heat_wave` takes 12%
  fewer instructions, and `juneau` 7%.
- Small random programs compare the methods with each other, with the reference interpreter and with a run
  that is saved and restored (`tests/engine/test_methods_agree.py`, `tests/engine/test_restore_is_live.py`).
- The tests of `tests/architecture` hold only rules that the documents promise. Those that fixed where code
  sits are gone, and tests that run models stand in for those that guarded kept answers.

**The language, version 0.2.4** ([docs/language/README.md](docs/language/README.md)).

- A value has a type, an owner and a lifetime. `name: unit = value` declares a stored value, and
  `formula(...)` declares a calculation that the engine does each time that it reads it.
- `input` declares a value that a named run or an edit can set. An edit follows the declared type,
  and an input can hold a distribution. `.draw()` takes one number from a distribution.
- A range is `in [low, high]`, and either end can be empty: `in [0,]`. A value with no range has no
  bound. `scale` gives the numerical size of a value.
- Units use `*` and `/`: `tunings/(tuner * year)`. `48 h/2` and `48 h / 2` are both 24 h.
- An event is a value: `repair = event(...):`. Each `.start(...)` makes an occurrence with its own
  arguments, locals, flows and stages (`after D:`), and gates (`until C`).
- A trigger (`when C:`) belongs to its event, with a `reset` rule. A trigger on a value that moves
  fires at its crossing, which the engine finds between moments.
- A stage can branch with `if`, `else` and `switch`. A random outcome is a `switch` on a draw of a
  `categorical(...)` distribution.
- A flow has a `request`, which is soft, a `capacity`, which is hard, and an `actual_rate`. A route
  (`<->`) has one signed rate and two legs. A flow can have several legs at one served fraction.
- Each endpoint shares among its own flows (`priority(...)`, `proportional()`). A declared `solver`
  owns a joint decision across endpoints, with `inputs`, `solve_for`, `constraints` and `objective`.
- Collections (`Place.instances`, `where`, `by`, `.at(...)`) hold members, rows of tables, flows and
  occurrences. A row of a table has a stable ID.
- The model has no output and no report block. A caller reads any named value at any time.
- `options` and `runs:` declare the named runs. A `change` in a variant gives a value a new
  initializer. Each setting of an option or of a `change` cites a `record` declaration.
- A member can have a `title`. No part of a model has a role: `roles.toml` and the `[role]` table of
  `style.toml` say who plays each part.

**The engine** ([docs/engine/README.md](docs/engine/README.md)).

- One timeline engine calculates each run. It reads the compiled program, which a new process can
  load without the parser ([docs/compiler.md](docs/compiler.md)).
- Each connected set of stocks runs on one of four methods: Lines, Sparse, Declared and MovingDeclared
  ([docs/engine/methods.md](docs/engine/methods.md)).
- A rate can read a value that moves between moments, at any size of model. A large model can stop
  with a named failure of time, memory or accuracy, but its equations stay the same.
- A run that cannot answer stops with a named failure. It never gives a different answer in silence.
- The same run on one machine gives the same record. A run in another process, batch or platform
  agrees within the stated tolerances.
- Two numbers compare equal inside their comparison band. The engine reports each decision inside a
  comparison band as a near-tie ([docs/language/numerics.md](docs/language/numerics.md)).
- `max_occurrences`, `max_active` and `max_rounds` limit a run that does not stop. The configuration
  of a run can change each limit.

**The repair of the engine** ([docs/progress.md](docs/progress.md)). The repair follows the
[audit](docs/audit/README.md). Each item below names its package of work.

- `Configuration(method=...)` sets the method of each connected set: `lines`, `sparse`, `declared` or
  `moving_declared`. If the method cannot hold a set that it
  applies to, the run stops with the failure kind `method_cannot_hold`.
  `napkin.engine.timeline.methods_for(program, configuration)` gives the methods that can hold each
  set (V2).
- Each failure of a run has a kind, for example `outside`, `method_cannot_hold` or `record_budget`.
  The failure entry of the record holds the kind. The module `napkin.engine.failures` replaces
  `napkin.engine.errors` ([docs/engine/README.md](docs/engine/README.md)) (V2).
- `run()` no longer raises an exception for a part that the engine does not run. The record holds a
  failure of kind `outside`, at 0 h with no history if the plan refuses the part (audit 3.6) (V2).
- The engine has one digest (`napkin/engine/digest.py`). The checkpoints and the run store use it, and
  it covers each file of `napkin/engine/`, `napkin/program/` and `napkin/core/` (V1).
- `python -m tools.verify` checks the rules of each record: bounds, conservation, capacities and served
  fractions. It has the set `repro` and the commands `digest` and `changed`.
  `python -m tools.check --touched` runs the tests that guard each changed module (V1).
- napkin depends on `highspy` 1.12, the HiGHS that SciPy 1.18 also holds. The engine no longer
  imports the private HiGHS module of SciPy ([change 41](docs/design/decisions.md#change-41)) (H1).
- `tests/engine/test_differential.py` runs each small model on each method that can hold it, and
  compares the results with each other and with the references. A known disagreement is a strict
  `xfail` that names its package (V4).
- Fixed: the Sparse method missed a change of a condition inside one step, and gave a wrong answer
  with no failure. It now reads each condition at each step cap (`resolution`) and finds the first
  change, or stops with the failure kind `contact_uncertified` (audit 3.2) (R1).
- Fixed: a stock that approaches its goal, such as `(2 L - level) / (10 h)` or a logistic growth,
  stopped the run with "Negative flow rates". The sign of a request is now tested at the accepted
  states of the integrator only, and a value inside the comparison band of zero counts as zero
  (audit 3.1). A goal through `max(0 L, …)` still stops; package C2 fixes it (R1).
- A declared solver whose set has more than 20 moving stocks no longer stops for its size. Each
  evaluation counts against `Numerics.max_evaluations`, and a run that passes it stops with the
  failure kind `evaluation_budget` (audit 3.8) (R1).
- Removed: the estimators of a study other than `mean_interval` and `quantile_interval`, and the
  distribution families `beta` and `bernoulli` ([change 42](docs/design/decisions.md#change-42)) (F1).
- Removed: the hints for text in language 0.0.1
  ([change 43](docs/design/decisions.md#change-43)). Text in an old form gets the general error, and
  `none` and `is` are no longer reserved words (F1).
- Changed: the unit registry reads a unit that the model does not declare with `*` and `/` from the
  left ([D12](docs/design/decisions.md#d12)). The notation with `-` and `^n` is removed (F1).
- Changed: `report` and `monte_carlo` take the side table as `table=` only. The keyword `model=` is
  removed (F1).
- Removed: the progress and cancel hooks of a study and `Cancelled`; `Checkpoint.edit(key=)`; the
  functions `proofs.never_falls` and `proofs.reads` (use the methods of `Proofs`);
  `report.schema.json`; the adapters of the solvers and `SolverFailure`; the helper methods of
  `Problem` (F1).
- Removed: the code that read older checkpoints and records. A checkpoint no longer has the field
  `zero_faces` (F1).
- Removed: the 91 result files of the earlier catalogue, `tools/compare.py` and the historical formats
  of the publisher. `python -m tools.verify` is the one comparison of two builds. The five catalogue
  tests that compared with the retired engine now check the calculations of their own packages (F1).
- The tolerances and numerical limits of the engine have one home, `napkin/engine/numerics.py`, each
  with its own name; a test refuses a numeric constant in another module of the engine.
  `Numerics.comparison_factor` gives the factor of the comparison band. The problem of a declared
  solver has its own module, `napkin/engine/timeline/former.py` (audit 5.10) (N1).
- The manifest of a record holds the numerical settings of its run (`numerics`), and a reader of the
  record uses them. Before, a reader used the default settings for a run with other settings
  (audit 3.10) (N1).
- Fixed: a stock that leaves its bound at a tangent stopped the run with "Integration made no
  progress … chattering", where nothing chatters. The release of a stock from its bound and the search
  for its next crossing now use one band, the comparison band of the stock. A run that makes no
  progress stops with the kind `no_progress`, and its message names the event at the start of the
  segment. `docs/audit/repro/tangent.scn` is the small model (audit 4.3) (N2).
- Every search of the engine for the time at which a surface changes is in one module,
  `napkin/engine/locate.py`: `first_change` gives the first change of a surface in a step from a
  closed form (a known time, a line, the cubic of a Radau step), a certified walk over a bound on its
  motion, or the reads of the step, by one band rule for every surface: bounds, switches, triggers, the
  releases of held stocks and the exits of holds
  ([numerics.md](docs/language/numerics.md#the-band-rule)). `tests/architecture/test_locate.py` guards
  that no other module of the engine searches a root or halves an interval. No case of
  `tools/verify.py` changes, bit for bit (audit 4.3, 5.1) (C1).
- Fixed: Sparse did not read, inside a step, a switch that the step starts past beyond its band (a
  moment that groups a switch holds the side after it from up to the crossing tolerance before its
  time), nor a held comparison that starts out of its band. It now reads both by the band rule, with
  the edge on the side of the start one band beyond it (C1).
- Fixed: a stock of Sparse whose requests are constants reaches its bound at the closed form of its
  line: `two_outflows` is empty at 2.5 h exactly, where Sparse disagreed with the other methods (C1).
- Changed: the time at which the amount of an occurrence meets its allowance is placed to the
  precision of every root, 4 units of the float epsilon times (1 h + the time), where its search
  stopped at 1e-14 h (C1).
- Fixed: a crossing whose comparison band is below the roundoff of its values no longer stops the run
  with `contact_uncertified`. The contact takes the level of the stock next to the root, on the side
  that the run reached, and a change next to the start of a step is at the first time past it. 24 of
  288 variants of a comparison of `clock²/mark²` with a number stopped; they complete, and agree with
  their closed form to 7e-11. The strongest run of the cyber prototype runs its 20 years, as before
  this change, so its row of [known issues](docs/known-issues.md) goes (audit 4.3) (C1).
- Fixed: a reading inside a step of Sparse read the line from the step's start to its end, not the
  step's curve, where that curve was within the tolerance of the value: `atol_factor` times its scale.
  For a stock with a declared scale of 1e9 USD that tolerance is 0.1 USD, and `woodbine.recovered` of
  `water_controls_wipe` read 4.8e-4 of its value too low at 6 h. The piece of a step is now its cubic,
  a line only where the values of the step are on a line to their roundoff (`record.collocated`,
  [change 34](docs/design/decisions.md#change-34)). Values at the ends of steps and the books do not change. In
  the 66 cases of `water_controls_wipe` whose readings were more than 1e-6 of the value off a converged
  run, the worst is now 5.8e-6, inside the tolerance of the run (RP).
- `python -m tools.converge` runs cases of `tools/verify.py` with their own numerics and with converged
  numerics (`rtol` 1e-12, `atol_factor` 1e-13), and gives for each case the worst difference of the
  readings, relative to the converged value and to the scale of its series. The comparison of
  `tools/verify.py`, relative to the scale of a series, cannot see an error that is large only against
  the value (RP).
- Fixed: an input or a parameter that is not finite and lies outside its range stops the run with
  `outside_range`; before, it was admitted (Z2b).
- Fixed: a starting value that reads itself through a key or a collection stops the run at its start
  with `reads_itself`; before, `run()` raised an `AssertionError`. A formula that reads itself through
  a key stops with `reads_itself` too, not `outside` (Z2b).
- Changed: `napkin run --json` and `Report` lose `attempts`, empty since change 37; `docs/cli.md` names
  `rate_guard_note`. The stop message of the integration loop writes times with the digits that tell
  them apart (`t = 5.000000000000001 h`, not `t = 5 h`), and the words of `retirement` name the band of
  a residue of the store at zero (Z2b).
- The settings that a Python caller sets, `Limits`, `Budgets`, `max_evaluations` and `Request.pieces`,
  are in [python-api.md](docs/python-api.md); values-and-types.md says which starting value outside
  its range the check refuses (audit 6.5) (Z2b).
- Tests read the kind of a failure and the method of a way, not words and class names, and a guard
  refuses a test that matches the words of a failure. New guards: the test hooks of audit 6.4 stay
  gone (`tests/architecture/test_hooks.py`), the engine holds levels as floats and reads exact
  arithmetic only in the functions that `test_levels.py` lists, tests name methods, not classes
  (`test_ways.py`), and each guard has a test that it finds what it guards against (Z2b).
- Fixed: where an event owns a flow, a read of the flows of an endpoint (its actual rate, a sum or a
  `where` over its flows, a flow of it by its key, the sum of their requests) reads members that change
  in the run. Sparse read it once, where its instance was built, and Component held it as one number
  through each segment, with no error: a flow that joins at 1 h and reads such a read of a's outflow
  counted 0 L, or 5 L/h, where it counts 10 (e^-0.5 - e^-t/2) L, and a flow there from the start did
  the same. A trigger on such a read fired at the next moment: on the sum of the requests at 4 h, not
  at 2 ln 2.5 h. Now Sparse reads it from its members at each state, a set that reads one that moves
  runs on Sparse, not on Component (`Plan.dynamic_moves`), and a watched condition reads it through its
  present members: a sum of requests fires at its crossing, and actual rates stop the run with
  `contact_uncertified`, as `a.out.actual_rate` does. No case of `tools/verify.py` changes (RP2).
- Changed: the run keeps the time of the next event of each instance in a queue (`Ways.peek`): between
  two moments it asks again only the instance that stepped. `Run.next_moment` gives the next moment as
  a value (`moment.Arrival`), one function for each job. [engine/README.md](docs/engine/README.md) says
  how the run finds the next moment and what a moment touches; `occurrences.py` cites change 27, which
  replaced change 26. No case of `tools/verify.py` changes, bit for bit (audit 5.7, 7.5) (M1).
- Changed: a run that meets a switch of a rate takes its side from the rates of change of the switch on
  its two sides (`engine/surfaces.py`, change 38). It crosses, rests at the average rate of Filippov
  (α calculated again at each evaluation, a trace entry `rest` with α), or leaves by the side rule (a
  trace entry `repel`). A switch of `min`, `max`, `clip` or `abs` takes the side to which the state
  moves. Cases that change: relay completes; tangent, heat_wave_blackout@2h and the timing case
  heat_wave read at other times, within the converged tolerance (C2).
- Changed: switches at rest at once take the α of their equivalent control, else the run stops with
  `sliding_undetermined`. MovingDeclared stops with `method_cannot_hold` where its state would rest.
  `chattering` names only a store at a bound and a stalled solver; `departure_unresolved` is gone (C2).
- Fixed: relay (audit 4.5) holds 10 L from 5 h with make = 2 L/h (α = 2/3) on each method that runs
  it; network-1311 holds its store on its bound (C2).
- Removed: `far_sides`, `consistent_departure`, `affine_departure`, `departing_branches`,
  `band_edges`, `CurvedMotion`, the edge retry of `loop.accept_step`, `loop.extend`, and the
  chattering table of `Sparse._failed` (C2).
- The release of a stock from its bound is the classification of the bound's one side in
  `engine/surfaces.py`; `engine/departure.py` is gone. Sparse keeps the branches of each formula for
  the signs of its own switches, and the schedules that probes of switches share. No answer changes
  (C2).
- Fixed: a switch at which a rate steps (a comparison, a membership, a keyed read) inside its
  comparison band but off the switch holds its band until its first exit, as its comparison does
  there; C2 had given it the side of change 38 anywhere in its band. The switch cases of the port
  transforms give their derived answers again; no case of `tools/verify.py` quick, repro or timing
  changes (C2).
- Fixed: Sparse books, and the record draws, the rates of the state that each step accepts, so the
  books of each step hold its change of the stores to the tolerance of Newton's iteration. Before, the
  first step of a solver could miss it by up to 4,000 times, and another valid side rule stopped
  prototype_5y at 17520 h with a residue of 1.18 bands. A step whose books miss reads its two inner
  nodes again, then is taken again from its stage values, then halved; books that miss in a step no
  longer than the crossing stop the run with `integration_failed`. repro:logistic and
  timing:prototype_5y read at other step times, within 1.2e-10 of the size of the stores (C3).
- Changed: two keys of a keyed read that move are equal in their band off their switch: the member
  created later ranks first until the first exit from the band. On the switch they take the order in
  which they move apart, as a comparison does (C3).
- Sparse no longer compiles the large parts of the derivatives of its switches at each start: the
  prototype over half a year takes about a quarter less CPU (C3).
- Changed: a run resumes from its saved state only (change 39). The saved state of a checkpoint holds
  what the run added to its plan, as data: each occurrence that it made with its arguments, start and
  references, the definitions that its commits gave, the allocations and the connections present at
  its endpoints (`Plan.run_state`). A restore declares the occurrences again in their order and reads
  the rest; the log of the plan (`plan.log`) and its replay are deleted. A stage's expressions and
  paths bind once, when the plan declares its occurrence; a part that the plan refuses still stops the
  run where the run first reads it. A reader declares the occurrences of its record's starts in the
  same way (`Plan.declare_occurrence`); `Plan.replay` is deleted. No record or reading changes (Z1).
- Removed: `napkin.session.Log`, `napkin.session.play`, `Session(log=)`, `Session.log` and
  `Session.stops`, and the store's runs of a log of edits (store format 7): a session goes on from its
  checkpoints, which hold its edits. `Checkpoint.stops` is deleted; a checkpoint file (format 4) holds
  its stop only. `loads` refuses a saved state of another shape by the name of the part or the field
  that differs (`CheckpointError`). No record or reading changes (Z1).
- The attributes of a `Plan` are written in its constructor only; an architecture test
  (`tests/architecture/test_state.py`) guards it, lists the functions outside `run.py` that still move
  `run.now`, and finds no module of napkin that names a replay. A stop while a switch rests on its
  surface resumes bit for bit, on Component and on Sparse, also where the checkpoint keeps the step of
  the set with its switch at rest (`tests/audit/models/resume_relay.scn`) (Z1).
- Changed: the messages of the stall rule (`chattering`), of a failed evaluation in a short step and
  of a keyed read below its first key write times with the digits that tell them apart, as the stop
  of the integration loop does (`failures.digits`) (Z2c).
- Removed: `scipy_adapter.Held`; a snapshot of a solver is the dict of its attributes. `tools/verify.py`
  reads captures of version 2 only and refuses others (Z2c).
- The tests of C1 and E2 read the kind of a failure, not its words; `assert_resume_parity` takes the
  straight and the resumed run; a new guard keeps the classification of surfaces in
  `engine/surfaces.py`. The docs say how Lines shares by rule E ([methods.md](docs/engine/methods.md)),
  what `Numerics.crossing` does ([python-api.md](docs/python-api.md)), and that a condition on a moving
  actual rate stops with `contact_uncertified` ([known-issues.md](docs/known-issues.md)). The headers of
  the audit's models say what each gives now (Z2c).
- Changed: a `Plan` is immutable once it is made: each table is a read-only mapping, a tuple or a
  frozenset. A run changes a plan of its own (`napkin.engine.timeline.plan.RunPlan`), which copies each
  table that a run changes, in its order: the run's occurrences and what they declare, the definitions
  of its commits, the allocations and connections of its endpoints, the stores that move and the
  scales that it evaluates. A restore and a reader make one too, and a checkpoint saves its state
  (`RunPlan.run_state`, formerly `Plan.run_state`). Many runs can start from one plan. No record or
  reading changes (Z1b).
- Fixed: a literal that names one member twice (`<a, b>` where `a` and `b` are the same member) stops
  the run with `member_twice` where the run first reads it. Before, a literal in a stage of an
  occurrence was ignored and its error stayed in the plan, so a later run of the same plan failed at
  0 h; a literal in a statement of a trigger stopped the run at 0 h, not when the trigger fired. A
  literal that the plan reads as it is made (an initializer, the condition or the capture of a
  trigger) still stops the run at its start (Z1b).
- An architecture test (`tests/architecture/test_state.py`) guards that only the constructors of `Plan`
  and `RunPlan` write the attributes of a plan, that no module but `plan.py` changes what a plan holds,
  and that runs, a restore and a reader leave the plan that they start from as it was made (Z1b).
- The engine uses the linear form of core (`core/linear.py`) for the rates of the compartment kernel,
  the sides of a watched comparison and the arithmetic of a declared solver, and reads the switches and
  corners of an operation from its contract. `engine/continuous/affine.py` and `walk.py` are gone.
  `tests/architecture/test_fold.py` covers the engine and names the analyses that stay there. A run of
  the timing set takes about 3% less time (F8).
- Fixed: a declared solver solves `sum(...)` and `all(...)` of its unknowns: a text constraint over 150
  terms stopped the run with `solver_language`, and a where whose test moves now selects as the linear
  program does. The compartment kernel and a watched comparison read `sum(...)` of what moves (F8).
- Fixed: a trigger on `any(...)` or `all(...)` of the occurrences of an event fires where a member first
  meets its condition, not at the next moment: a tank of 10 L that drains at 1 L/h with `low = water
  <= 3 L` fires at 7 h, not at 10 h (F8).
- Fixed: a step of Sparse that an event ends inside the solver's step, and past whose event a flow
  stops (a request below zero counts as zero at a trial state), is taken again from its start to the
  event, so that its books and its record read no rate past the event. The rates of a stock that
  empties inside a long step no longer drift there: in heat_wave_blackout (rapid_fixed_inspections)
  near 27.99 h they were off by up to 8%, and by 118% for one group; they are now within 4e-7 of a
  converged run (Z2c).
- Fixed: a step whose dense solution ends just inside a bound, and whose accepted state ends just past
  it, meets the bound at its end: the watches read the accepted state. A step taken again to its
  event could start the next step past the bound and stop the run with `contact_residue`
  (`test_port_transform`, seeds 24 and 200) (Z2c).
- Changed: the record places a change of a recorded yes/no or text with the locator
  (`locate.first_change`), within the crossing tolerance of the run, as every other change;
  `tests/architecture/test_locate.py` keeps no exemption (Z2c).
- Changed: the message of a stalled run gives the time where the run stands, the time of its failure,
  not the end of the last step (Z2c).
- Removed: the failure kind `no_member`. A read that finds no member (`max` of an empty collection, a
  keyed read below its first key) stops the run with `evaluation`, also where a declared solver reads its
  unknowns through it (Z2c).
- Changed: only `Run` moves the time of a run (`run.now`); `tests/architecture/test_state.py` finds no
  function outside `run.py` that moves it. A step that Sparse or a moving declared solver tries reads
  at the time of its trial (`Run.trial`), which gives the run its time back. A restore and the stop of
  a frozen occurrence put the run at a time that it accepted (`Run.stand_at`). No record or reading
  changes (Z1b).
- Fixed: when a run stopped, a set inside a step of its integrator (Component, Sparse), or a declared
  solver inside its segment, was recorded only to the start of that step: its record held the value
  there, or a reader followed its last piece past its end (a moving solver's tank read 0.0 where it
  held 9.98). Each way now books its step to the stop, as at a moment, so each history reaches the
  stop. The time of a failure does not change: it is the last time that the run accepted (Z1b).
- Fixed: a declared solver put the claim of an endpoint's request in its first tier, so a flow ranked
  last took a share of the request beside the flows ranked first (seed 294 of
  `tests/engine/test_claim_order.py`: f0 and f1 got 0.75 L/h each where the junction ranks f0 first;
  now 1.5 and 0 L/h). An endpoint now claims its request in each layer of the flows that the solver
  names there, over its flows of that layer or an earlier one (ruling R5 of change 36) (DP).
- Fixed: a junction of a declared solver's own gave each of its outflows the largest layer of its
  inflows after the ranks were counted, which broke the ranks among its outflows. The layers now come
  from one graph of the ranks and the passes of the junctions (ruling R6 of change 36) (DP).
- Changed: the exact search of rule E decides more sets within its limit of 5,000 steps. A face that
  nothing feeds leaves the groups, and the search prunes by the balance of each set of linked
  junctions (seed 2080 of `test_local_sharing.py`: 13,042 steps before, 888 now). No answer moves;
  two random networks that stopped with `sharing_undetermined` now answer as the reference does (DP).
- Fixed: the reference of rule E (`tests/reference`) shared a set again only when its problem changed,
  also after an edit wrote one of its stores; it now shares again, as the engine does
  ([docs/language/events.md](docs/language/events.md)) (DP).
- Known issue: a claim in a declared solver does not wait for the rank of the only pipe that carries it
  on from a junction of the solver's own (seed 608 of `test_claim_order.py`;
  [docs/known-issues.md](docs/known-issues.md)) (DP).
- Changed: every message of a failure of the engine writes its numbers with the digits that tell them
  apart (`napkin.core.errors.digits`, which moved from `failures.py`), not rounded to six digits, which
  wrote two times one rounding apart alike: frozen, outside_range, bad_duration, solve_failed,
  bad_setting, retirement and contact_residue among others; the words of the solve library; the
  reason of an occurrence that has not started; the near tie of a contact; the record's texts of its
  stop and of a time that it does not reach; and the keys of the checker's equal_keys and
  below_first_key. `tests/architecture/test_failures.py` refuses a format that rounds such a number in
  the engine. Texts only: no value changes (Z2c).
- `Way.incoming_rates` gives the rates of the legs on the incoming trajectory for every method, and
  Sparse overrides it. The books call it instead of probing a way with `getattr`, and
  `tests/architecture/test_ways.py` refuses such a probe in the engine. No record or reading changes
  (Z2c).
- Changed: a run that stops with `solve_failed` gives the name of the solve's failure and its step in
  its failure entry (`detail('solve')`, `detail('step')`). The tests read them, not the words (Z2c).
- Changed: a moment leaves a set of Sparse or Component as it stands where the step of the set goes
  past the moment and the band of the moment holds no contact of the set: the moment does not cut,
  book, record or decide the set again there (`Sparse.stands`). A step of a set with stores ends only
  at its own events and at the band of the horizon, not at the next known moment of the run. The
  first moment inside a step books and records it and keeps its rest, which a checkpoint saves
  (`Sparse.kept`). Where the rest ends with no contact, the next step goes on with its decision and
  the limit of its step cap, as a solver that no moment cut does, in a run with no stop as in a
  resumed run (change 39). Fewer pieces end at moments, and the times read move with the steps: 19
  of 28 quick cases and 6 of 7 timing cases change. At the times read before, the readings agree
  within 2.8e-8, except `idle_hours` of `prototype_5y`, max(0, available - spent), which reads 0
  where it read 1 or 2 units in the last place of 7.2e6 h. A run of 80 independent members takes
  23.5 s, from 45.5 s, and its time grows 5 times for 4 times the members, not 9 times. The timing
  set takes 6% less time (M1b).
- Changed: Component and Sparse trace a note of rule E once for a step that moments do not touch, as
  Lines does, not again at each moment inside it (M1b).
- Fixed: the notebook of `heat_wave_blackout` runs to its end. Its paired spreads
  (`results/paired-spreads.json`) are written again for the programs of the repair, and the brief of
  the scenario gives the last digits of the current engine; the sampled spreads are the same. The
  known issue of the notebook goes, and `tests/test_notebooks.py` expects no notebook to stop.
- Changed: the summaries of the catalogue are published again on the engine of the repair. The
  briefs of six variants of `water_controls_wipe` (asheville, clayton, el_dorado, juneau, minot and
  richmond) and the readings of five of them change: 82 printed numbers move in their sixth
  significant digit, by at most 8.0e-6 of the value, within the tolerance of the runs. The other
  summaries are current.
- Fixed: three rules of `water_controls_wipe` (`water.scn`).
  - A system issued its boil-water advisory when its usable stored water was used up, also when its
    plants still made what its own customers used. It issued none while its wiped pumps left its
    customers short. Now a system issues the advisory when its customers cannot get their normal use,
    and samples for clearance when their normal use comes back. A loss of water during sampling
    makes it sample again later. The system sees a change of its operation and the end of its
    stored water at once, and other changes at a check each hour (`check_interval`).
  - The hospitals stopped drawing on their reserves when emergency deliveries started, also when the
    deliveries met only part of their need. Now they draw on their reserves for the part that the
    deliveries do not meet.
  - A buyer with several sellers asked the others for the water that one seller could not fill, and
    also asked that seller for its full share. In all, it could ask for more than it needed, and the
    extra water left the seller's stored water. Now it asks each seller in proportion to what its
    connection can carry now (`Tie.open`), and never for more than it needs.
  - The summaries of the 16 variants are published again. The water that customers did not get, the
    person-days without service, the hospital hours and the economic loss do not change. The
    advisories change: the wiped pumps of a struck system that serves customers leave them short from
    the first hour, so its advisory starts then. In richmond, cape_may and lehigh, a system whose
    stored water runs out while its plants serve its customers no longer issues one. In the
    readings, 11 values of `people_under_advisory` at 0 h change, and the evidence of the hospital
    values names the reserves. In the brief of clayton, `emergency_water_deficit` moves in its sixth
    significant digit, within the tolerance of the runs.
- Fixed: a connection that cannot carry (a capacity of zero, its own or that of an endpoint that it
  meets, or a leg that asks nothing) still changed the search of rule E in a part that it did not
  belong to. In three networks of the deep tests, adding a closed pipe changed the reason of a stop at
  0 h, or stopped a run at 2.5 h that went on without the pipe. Now such a connection is in no part,
  point or group of rule E and does not count at its endpoints (`network.Instant`: `carries`,
  `counts`, `ends_of`), and the reference of rule E has the same rule. The three networks are
  everyday tests. No case of the verification sets changes (E3).
- Fixed: the record of the rate of a flow missed a kink where the sharing changes which limit binds,
  for example where a capacity that reads a moving rate meets the request of its flow, or where two
  flows together reach the capacity of their endpoint. Within about one step of such a kink, a rate
  was off its closed form by up to 2.6e-5 of its value, and 12 seeds of the deep tests of port
  invariance failed (they failed before the repair too). Now a step ends where local sharing changes
  which limit binds (`sharing.Limits`). The step finds the change at the times where it already
  evaluated the network, and the one locator puts it at its root under the band rule. A request on
  the clock that meets a hard limit on the clock is the exact case of the same rule
  (`capacity_turns`). No piece of the record of a flow spans a kink. Three cases of the timing set
  (`prototype` at 0.5, 1 and 5 years) read at moved times, because a kink near 598.38 h adds check
  times. The other cases of the verification sets do not change (K1).
- Fixed: the check of a step of the books could stop a valid run with the kind `internal` because of
  roundoff alone. After about 1e8 L through a stock, the amounts of its legs change in steps of
  1.5e-8 L. Also, the amount of a request on the clock reads the decimal of a time, and the level
  reads the float. The band of a step now covers the roundoff of the sums that the step compares and
  what its legs move within the precision of the times of its two reads (`numerics.residue_band`,
  `numerics.time_precision`). The band only gets wider, and no record changes (B1).
- Fixed: a trigger on a long chain of formulas, each of which sums the one below it, needed about
  twice the memory and the time it needed before the repair. The plan kept the expansion of every
  node that it was asked about, each holding the formulas of all the nodes below it, and the linear
  form of a trigger asked again, for each of its parts, which values the part reads. Now the plan
  keeps the expansion of a node from its second read on and copies none of the expansion of a name,
  and it finds once for each name whether a part reads a value that moves
  (`Plan.reads_none_of`). The test of a chain of 1,500 links takes 540 MB and 6.4 s, from 1,092 MB
  and about 16 s (before the repair: 606 MB and 8.3 s). The chain of 5,000 links of the deep tests,
  which ran out of memory on a machine of 16 GB, completes in 4.5 GB and 96 s (before the repair:
  5.3 GB and 126 s). A sum over 1,600 tanks that every request reads plans in 0.91 s, from 1.03 s.
  No record changes (M2).
- Each rule that refuses a program is written once. The compiler's analysis
  (`napkin/model/semantic.py`) kept its own copy of about 25 rules of the program checker
  (`napkin/program/check.py`). Now it leaves each rule to the checker, which refuses a model text at
  the same code, line and column, or, where it must refuse before the program exists, it calls the
  checker's rule. It keeps a rule of its own only where the checker cannot apply one, such as the
  inference of types and units and the resolution of names ([docs/compiler.md](docs/compiler.md)).
  A text with errors of both kinds shows the checker's refusals once the analysis's are fixed.
  `Builder` now also refuses a leg named `served_fraction`, `actual_rate`, `request` or `capacity`,
  a priority that names one flow twice, categorical weights that are all zero, and a move between
  stores of two dimensions, such as litres into grams (the checker compared the amount of a move with
  its source store but never with its destination). Some refusals
  have new words, with the same names, numbers and advice. `tests/architecture/test_front_ends.py`
  fails if the analysis refuses with a code of the checker by a rule of its own (F2b).
- A check of the engine on its own work that fails raises `InternalFault`
  (`napkin/engine/failures.py`), and the run stops with a failure of the kind `internal`, at 0 h
  where the plan meets it. About 45 such checks raised `AssertionError` or `ValueError`, which left
  `run()` as a Python exception. No handler of a failure of the model takes an `InternalFault`: no
  step is tried again, no value captures it, and no fallback hides it
  (`tests/architecture/test_failures.py`). A configuration refuses, when it is made, a setting
  that a run cannot take: a count of `Limits`, `Budgets` or `max_evaluations` must be a whole
  number from 1, and `rtol`, `atol_factor`, `max_step` and `crossing` finite and above zero.
  `Numerics(max_step=inf)` was accepted and then stopped the run with a `ValueError`.
  `napkin.dynamics` reads the rates of a method at a state through the interface of a method,
  `Way.rates`, and no longer reads the internals of a method (Z3).
- Short runs are faster, and no record changes (SP1, SP2).
  - Sparse reads only the switches that a step can move, and each side once. No change of a condition
    between two reads is missed (audit 3.2).
  - Each evaluation of Sparse's field reuses the settings that do not move, and takes the network's
    last answer again where it asks the same. The probes of a decision keep the values that do not
    move.
  - The adapter reads the solution of a Radau step at one time with less work.
  - At a moment, the triggers keep what they found out about their conditions. When the plan only
    grew, the record adds the new values to its index of values, and does not make the index again.
  - CPU time against the start of the repair (c7c23b2), the median of 2 rounds back to back on a quiet
    machine on 2026-12-06:

    | Case | Start (s) | Now (s) |
    | --- | --- | --- |
    | juneau | 1.42 | 2.19 |
    | asheville (`water_controls_wipe`) | 1.38 | 2.08 |
    | jamestown (`water_controls_wipe`) | 5.60 | 4.58 |
    | heat_wave | 8.24 | 5.91 |
    | washington_dc | 14.82 | 9.06 |
    | the timing set | 119.1 | 28.6 |

  - juneau and asheville stay slower than at the start. Most of what is left is the sharing at each
    read of the step cap ([known issues](docs/known-issues.md#speed)).
- The engine proves that a rate is zero for a segment with the one sign analysis of the core
  (`core/signs.py`), which now also proves a choice, and a min or a max with a zero argument.
  `continuous/kernels.py` keeps only the rule of the domain of a quotient and of a power (`_safe`).
  No record changes (G1).
- The rule on the number of arguments of a distribution has the code `distribution` in both front
  ends. The compiler said `arguments`. A move from a parameter has the code `parameter_end`. A model
  text said `move_end`.
- Messages write the key of a lookup as a model writes it: `.at(1 L)`, not `.at(q(1, 'L'))`. This is
  so in the messages of the checker, the plan, the proofs, the solvers and the run-time messages of a
  collection. The name of a read in a node does not change (G3).
- A handler of a failure of the model takes no plain `ValueError` or `LookupError` of the engine.
  - A number outside the domain of its function is an `evaluation.DomainError`, an `ArithmeticError`.
  - The record's signal of a value that it does not hold at a time has its own type,
    `failures.NoValue`. The record, the reader, `Plan.members_at` and the evidence of a report take
    only that type. So a `KeyError` or an `IndexError` of a defect of the engine is not read as an
    unavailable value, or as a member that is not one yet.
  - No record changes (G2).
- Fixed: `Builder` accepted programs that the compiler refuses, such as `q(8, 'L') + q(1, 'h')`. The
  program checker now holds the rules of units, types, cycles of starting values and the parameters
  of distributions, and `Builder.finish` runs it and then the rules of the declared solvers. A refusal
  of the checker in a model text comes at the line and column of its part
  ([docs/compiler.md](docs/compiler.md)) (audit 3.9) (F2).
- The program checker resolves each path that a program reads once: `check.resolved(program)` gives
  what each path names, its unit and whether it is fixed for the run. `Proofs` reads that table in
  place of its own resolver ([docs/compiler.md](docs/compiler.md)) (audit 5.1) (F3).
- Changed: local sharing that needs a linear program builds it with the builder of the declared
  solvers (`timeline/former.py`) and solves it with their solve library, so both hold the levels of a
  fair order in one way: each level exactly, and the whole solve once more, each level just below,
  only where HiGHS reports a numerical failure. `timeline/selection.py` is removed, and the HiGHS
  module moves to `napkin/engine/solve/highs.py`. The timing cases take 17% less time
  ([change 44](docs/design/decisions.md#change-44)) (audit 5.1) (S1).
- Changed: two answers move by one unit in the last place, each to the float nearest its exact value:
  `docs/audit/repro/order_one_tank.scn` gives `tanks.k` 5/6, and `tier.scn` gives `pool.rival` 1/11.
  In the three prototype cases one piece of a curve moves by 8e-10. A declared solver publishes a
  route within the feasibility tolerance of zero as zero (S1).
- Removed: `solve.Budget`, `Work`, `Answer.work`, `Answer.optima` and `Kept.iterations`. The budgets of
  a solve have one type, `Budgets` of the configuration (audit 6.4) (S1).
- The core has one walk of an expression, `napkin/core/fold.py`: one iterative driver, and `fold`,
  whose tables of handlers `ops.handlers` checks. The linear form (`core/linear.py`) and the sign
  (`core/signs.py`) are two of its handler sets, and the proofs and the rules of the declared solvers
  use them. Each operation gives where it is not smooth as data: `Operation.kinks` is one of `smooth`,
  `step`, `choice`, `corner` and `edge`, and `switches` and `linear` are new fields.
  [docs/extending.md](docs/extending.md) lists the places that remain for a new function
  (audit 5.1) (F4).
- Each method of the engine is a `Way` with one constructor and eleven operations, and the registry
  `ways.WAYS` builds it by name. A way says what it can do, and the engine asks that in place of its
  class. Each class declares the state that it saves, so a checkpoint saves and loads every method
  through one path; the saved state in a checkpoint has a new form. `Plan.expansion` is found once for
  each node, and `Plan.connect` joins each set of moving stores once: the plan of 1,600 tanks that read
  one sum takes 1.1 s in place of 2.5 s (audit 3.10 and 5.1) (L1).
- The rules of a declared solver have one definition, `napkin/program/solvers.py` (it was
  `napkin/model/solvers.py`): `Builder` and the compiler run it, and it reads the paths that the
  checker resolves. The checks of a solver now refuse, at the constraint (`solver_form`), a `where`
  test, the keys of a lookup and `count(...)` that read what the solver determines, also through its
  inputs. Before, the run refused these at its start, with other words, and let them pass where a
  selection had no member. The run asserts each form that the checks refuse (audit 5.1) (F7).
- Sparse steps on one integration loop, `napkin/engine/continuous/loop.py`, which makes the solver and
  accepts each step: the rate guard, the failure of the solver, the stall rule, the events of the
  watches and the progress rule. The helpers of the step cap move there from `integrate.py`, and
  `tests/architecture/test_loop.py` guards who makes and who steps a solver. The tests of the loops
  read answers, failure kinds and the pieces of the record in place of stubs (audit 5.1) (L2).
- Fixed: Sparse jumped over a pulse of a rate that reads a level that moves: the cell got none of its
  area, and now gets it to 1e-6. The step cap has one meaning on Component and on Sparse
  (`loop.Cap`): inside a step longer than the cap, the loop compares the field with the rate of the
  dense solution at each half of the cap, and makes the step again, shorter, where they differ. More
  steps move a few decisions of water_controls_wipe by at most 5e-8 h, and the record of the step
  cap counts its reads. The timing cases take 6% more time; the long runs of water_controls_wipe
  take 1.4 to 1.8 times as long, which the rest of the package works on (audit 3.2) (L2).
- Component has no numerical path of its own. A segment that has a closed form (the classifier, then
  `affine_segment` or `compartment_solution`) runs in closed form up to its first bound; every other
  segment runs on the integration loop with Sparse's field and local sharing. Component's copy of
  sharing at a bound (`Allocation`, `Held`), its Radau loop and `continuous/fields.py`, `bounds.py` and
  `segment.py` are deleted, about 2,500 lines. A trial state of the solver never stops a run: the loop
  takes the step again, shorter (audit 5.1) (L2).
- Fixed: the method no longer decides whether a model has an answer. `refuse.scn`,
  `remedy_formula.scn`, the set of 150 stocks of `boundary_150.py` and the refused seeds of
  `test_clock_moments.py` complete on Component, as on Sparse and in the reference interpreter
  (audit 3.3) (L2).
- Changed: on Component, the times at which the run checks its conditions are the steps of the loop,
  so readings move within tolerance. `reservoir.scn` decides at 39.99999999999999 h, one unit in the
  last place from the closed form (40 h). `goal_max.scn` still stops (audit 3.1), now at 337 h (L2).
- The reads of the step cap keep the settings that do not move in a step, and calculate again only
  those that read a store that moves, the time, a rate or a keyed read. The long runs of
  water_controls_wipe now take 1.3 to 1.7 times as long as before the cap (L2).
- MovingDeclared steps on the integration loop: the solve of its declared solver is the rate field at
  each trial state, and the step cap, the stall rule, the progress rule and the budget of the loop hold
  for it as for Sparse. Its own Radau loop, its Jacobian and its retries, its events with their copy of
  the release test, its crossings and its cache of trials are deleted. Where a held branch has no
  answer past its switch, the loop makes the step again up to the first switch on the straight path of
  the step, so the run reaches the switch (it stopped 3e-9 h before it). No case of `tools/verify.py`
  changes (audit 5.1) (L2).
- Changed: the plan gives Component each set whose rates move, whose flows are directed and that
  reads no keyed read that moves, whatever its size and its endpoint settings. The limits of 150
  stocks (`COMPONENT_MOST_STORES`), of one flow on each side of a stock and of no endpoint settings
  go: one rule decides where a segment takes a closed form. The affine form takes the rates that local
  sharing gives at its start, also where an endpoint capacity binds, while every rate and every
  endpoint setting stays constant. The compartments hold no endpoint setting, and their exponential
  moves at most 100 stocks (`EXPONENTIAL_MOST_STORES`): from about 100 stocks on, the loop is faster
  (audit 3.3) (L3).
- Fixed: Component gave a wrong answer with no failure where local sharing raises a flow that asks
  nothing, through an empty stock or the request of an endpoint: its closed form held the stock that
  the flow drains, and each rate that reads it, constant. The classifier now proves a stock constant
  only where no flow that local sharing can raise meets it (`Classifier.carriers`) (L3).
- `Plan.rigid` reads what a capacity gives, not its text: `capacity = formula(this.use.request)`
  makes a flow rigid, as a capacity that repeats the text of its request does (L3).
- The linear program of HiGHS that no part of the engine called any more (`solve/highs.py` `solve`,
  which served Component's copy of sharing) is deleted with its tests. The reproduction scripts and the
  benchmark of moving tanks choose their method with `Configuration.method` (L3).
- Changed: each solve of a declared solver makes a fresh HiGHS instance from the problem of the
  moment, starting from the basis of the last solve, which a checkpoint holds as data. The edits of
  one kept instance and their retries go (S2).
- Changed: the solve library reads no number of a linear program from HiGHS. One LU solve with the
  final basis, refined in extended precision, gives the values and the duals, so the engine publishes
  each answer as it is: the polish, the paired closed form, the clip, `Answer.admits` and the repair
  of change 44 go. `order_one_tank.scn` gives `src.f1` the float nearest 5/6, and in the three
  prototype cases each answer of local sharing is the float nearest its exact value. The timing cases
  take 9% less time ([change 45](docs/design/decisions.md#change-45)) (audit 5.1) (S2).
- Fixed: since the change above, a declared solver could give an answer that breaks a hard capacity,
  or the bound of a held store, by about 1e-12, below the feasibility tolerance of HiGHS, or stop the
  run as `past_bound`. Where the exact vertex of the final basis breaks its program, the solve library
  now moves to a basis that meets it, by dual simplex pivots in exact numbers (`Kept.mend`). Fair
  sharing serves a level in full only where the level rests on its upper bound, and the distance step
  changes its active set where its exact answer breaks a row
  ([change 45](docs/design/decisions.md#change-45)) (S2).
- Each read of a collection (a reduction, a keyed read, a dynamic read) is one `Collection` object in
  `Plan.collections`, which every evaluator reads: its members at a time, the values its reduction
  reads, its value and its comparison scale. The two rules of collections, which entries a `where`
  keeps and which entry a key selects, have one copy each in `timeline/collections.py`. The recorder
  fits each reduction from the histories of its entries, and the second, exact history of a reduction
  goes: no record changes (audit 5.1) (F5).
- Changed: the checks of a declared solver refuse a lookup that its solver keys by a field that the
  solver determines, `by(k).at(x).k`, also through an input of the solver (`solver_form`). The run
  selected the member before the solve, by the keys from before it, so the constraint could be false
  at the answer for the whole run; through an input, the run stopped on an internal assertion (F5).
- The plan reads the paths that the program checker resolves (`check.resolved`), in place of its own
  resolver, and `program/reach.py` does too. The plan's 36 refusals "(a type error)" are now
  assertions, and `tests/architecture/test_paths.py` guards that the plan and the proofs resolve no
  path themselves (audit 5.1) (F6).
- Changed: the check of a program refuses 12 forms that reached the plan's refusals "(a type error)"
  from `Builder`: a flow read as a value, the end of a flow at SOURCE, a projection of a collection,
  and others ([docs/compiler.md](docs/compiler.md)). The check of the declared solvers also refuses
  two solvers that a live read joins, which the run refused at its start ("two solvers meet") (F6).
- Changed: `sum(...)` has the sign of a sum, as `x + y` has, so a proof that a value never falls holds
  for `x += sum(a, 0)` with `a >= 0`. A refusal of a projection of a dynamic collection names the
  member (F6).
- Changed: each comparison floor comes from the program and its declared scales, once for each plan,
  and reads no value of the run; a declared scale that reads an input is evaluated once, at the start
  of the run. A read that can select among the arms of a conditional, the members of a keyed read, a
  lookup or a `where` has the largest of their floors, whichever the run selects. A value that a stage
  defines again, and a collection that grows in the run (the occurrences of an event, the flows of an
  endpoint), take the largest floor of every definition and every member that the program can make; a
  parameter or a local takes its declared scale, else the size of its unit. A number that no quantity
  supplies scales a floor by the values that the program gives it, and counts as one where the run
  gives it. The read plumbing of the floors and every clear of their cache go, and the manifest of a
  record no longer holds `comparison_factor`: readers take it from the manifest's numerics. No case of
  `tools/verify.py` changes. Where a test pinned a decision on a difference between an old floor and a
  new, larger one, the decision changes; the commits list each, with a value outside both bands that
  answers as before (decision D6; numerics.md; an amendment under change 40) (F6).
- `napkin.dynamics` reads the engine through one module, `napkin/engine/field.py`: the rates of a run
  at a state and a time (`Field`) and the start of a run (`at_start`), with the method of
  `Configuration.method`. A run starts one way (`Run.prepare`): the second start that only the analyses
  took (`prepare(now=True)`, `Run._now`) is deleted, and `tests/architecture/test_dynamics.py` guards
  that the package imports only that module and public names (audit 6.4) (DY1).
- Changed: the searches for equilibria say which box they cover by default (the value of each store at
  the start, plus or minus three sizes, inside its bounds); pass `box` or `include` to find a far
  equilibrium. A box that names no active store is refused (DY1).
- Fixed: the field of an analysis read a request below zero beyond its band as zero, where a run stops,
  so the logistic `x(10 - x)` as one flow had a false rest at 12.74 L. The field now has no value there
  (`OutsideDomain`), and its Jacobian differentiates on the side that has a value (DY1).
- Local sharing has one rule in one module, `napkin/engine/sharing.py`: `share(part)`, with the closed
  forms as its fast paths (one flow alone, one row of Family, a pair, the grouped fill, downstream) and
  the general path. The instants of local sharing, Family and Lines call it, where eight copies of the
  rule were, and `tests/architecture/test_sharing.py` guards that no other module defines a closed form
  of sharing. No answer changes (audit 5.1) (E2).
- Changed: local sharing follows rule E ([change 36](docs/design/decisions.md#change-36)): each
  endpoint shares by its own allocation, and a flow gets the least offer of its points. Where rates
  depend on one another, the engine finds the fixed point of the points by sweeps. Where rule E has
  more than one answer, the answer of one class at each endpoint is used if it holds, with a note in
  the trace; else the run stops with the new kind `sharing_undetermined`. A store on a bound stays
  there unless one solve with it held moves it off (a test of the sign) (E2).
- Fixed: `slide.scn` runs, and each flow gets 1 L/h (audit 4.1). `tier.scn` gives `rival` and
  `ship` 1/2 L/h each, and `order_one_tank.scn` and `order_two_tanks.scn` give `f1` 5/6 L/h and `f2`
  1/6 L/h (audit 4.4). A ring of stores at a bound runs where rule E has one answer. The other cases of
  `tools/verify.py` keep their answers (E2).
- Removed: the failure kinds `sharing_failed` and `sharing_scale`. Rule E has no such failure: a
  coupled part that has no state of rule E, or more than one with no rule to choose, stops with
  `sharing_undetermined`. The reference interpreter puts a contact on its target with no correction of
  the legs, as the engine does since one level (E2).
- Changed: the spec states two rules of rule E that it left open ([change 36](docs/design/decisions.md#change-36)).
  A pull or a push raises the flows on the other side of a stock only by what balances it, so at a
  junction only the side that asks less is raised. Where several states agree and one of them is the
  greatest, that state is used, with a note in the trace; only then the rule of one class at each
  endpoint, and then the stop (E2).
- Changed: local sharing proves its answer. Where the rates of a set depend on one another through a
  cycle of points or through a route, the engine finds every state of rule E by an exact search of the
  states of its points, in exact fractions of the floats of the set (`sharing._Search`). The rules
  apply in their order: the one state; else the greatest, with a note (the ruling R2); else the state
  of one class at each endpoint, with a note; else the run stops with `sharing_undetermined`. A set
  without such a cycle has one state, which the sweeps of its points reach. An endpoint with one
  connection shares with no other (E2).
- Changed: the exact search of one set has a limit of 5,000 steps (`SHARING_SEARCH`). A set that needs
  more takes the state that its sweeps reach, where each point agrees with it, with a note in the
  trace; else the run stops with `sharing_undetermined` (the ruling R3 under
  [change 36](docs/design/decisions.md#change-36)) (E2).
- Changed: where a set is past the limit of the exact search, the engine searches near the state of
  its sweeps once for each direction of its routes. Before, it searched again for each direction of
  a route at rate zero. Seed 2 of the edit test of `test_local_sharing_rule.py` takes 3.3 s in place
  of 6 s (E2).
- Fixed: the exact search of rule E is fast again where some flows of a set cannot carry. Before it
  searches the whole set, the engine removes each flow whose capacity is zero and each capacity that
  its flows cannot fill, and searches each group of the flows that are left. Where each group has one
  state, that state is the answer. Five cases of iv_fluid_shortage (subpar_persistent,
  fixed_quality_review, followup_quality_review, minimal_persistent and expedited_quality_review) took
  5 to 10 s, with a note at other_care_reserve.use that the set was past the limit of the search. Now
  they take 0.2 to 0.4 s, with the same values and no note (E2).
- Fixed: the random networks of the tests where the sweeps of rule E did not prove the answer take the
  answer of the oracle: 13 everyday cases, which were strict xfails of `test_local_sharing.py`,
  `test_local_sharing_rule.py` and `test_stale_rates.py`, and 25 of the 27 deep cases of
  `test_local_sharing.py` and `test_stale_rates.py` that disagreed with the oracle (14 stops where the
  oracle answers, 5 stops past a bound, 2 other values, and 4 answers where the oracle has none). For
  the other 2, the search of the oracle is too large, and the test skips them (E2).
- Changed: the oracle of rule E (`tests/reference/sharing.py`) keeps the solution of each problem
  that it solves, because a run of the oracle asks for the same problem at each moment where its
  sharing does not change. In the everyday tier, the solver test of `test_local_sharing_rule.py` gives
  the oracle at most 2,000 regimes for each search. Where that is not sufficient (14 of its 60 seeds),
  the test compares the other network of the seed and then skips. The deep tier gives the oracle the
  whole search, which took 470 s for seed 17 (E2).
- Changed: a declared solver holds each flow that it does not name at the rate that rule E gives it when
  no solver names a flow of the set (the ruling R4). The `priority(...)` of the endpoints ranks the
  flows that it names, and its own junctions pass these ranks downstream. So a ring of empty stores
  among those flows carries the rate that it asks for. Where those rates leave the rows of the solver
  no answer, the run stops with `solve_failed`, and the message names the solver, the flows with their
  rates and the rows that they meet (E2).
- Fixed: the trace shows the notes of rule E for the flows that a declared solver does not name, as it
  shows them for local sharing. Where rule E gives these flows its greatest state, the state of one
  class at each endpoint, or the state of its sweeps past the limit of the exact search, each answer of
  the solver has an entry `settle` with the note (E2).
- Fixed: Component and Sparse show the notes of rule E in the trace, as Lines does. Each evaluation of
  their rates makes its own instant of local sharing, and its notes did not go to the trace. Now the
  trace shows each note of the sharing at the start of each segment, with the flags that hold there:
  an entry `settle` of a flow of the part (E2).
- Fixed: each answer of a declared solver shows in the trace the branch inputs and the notes of rule E
  of its own problem. Before, it showed those of the last problem that the solver formed, which can be
  a problem with a store released that the solver did not answer (E2).
- Fixed: the test of a tie of a declared solver at the bound of a store reads the problem of the answer
  that it tests. Before, it read the last problem that the solver formed, which can be a problem with a
  store released that the solver did not answer. At the edge of the release test, the store then kept
  its bound with a tie in the trace where the values of its own problem release it (E2).
- Fixed: the trace of a declared solver shows a tie only of an answer that the solver uses. Before, the
  solver tested its kept answer at the problem as formed and put the ties of that test in the trace,
  also where that answer did not serve. Where the answer served the problem with a store released,
  that test read the problem as formed, not the problem of the answer, which decides the test exactly.
  Now a kept answer serves a released problem only where its test at that problem, its own, releases
  the same stores, and the trace shows the ties of that test (E2).
- Removed: rule T, the order of the claims across a coupled part (`network.claim_order`, `Claim`, and
  the supply and room depths of the stores), from the engine and from the reference interpreter. The
  row of docs/known-issues.md on the sweeps of rule E goes, and a row on the limit of the exact search
  replaces it (E2).
- Fixed: a checkpoint resumes bit for bit. Each moving way declares the state of its step (the time,
  the last step, the count of evaluations), and its solver starts again at each moment from that
  state, in the run with no stop as in a resumed run. A catalogue model (washington_dc) resumes from
  each stop with the record of the run with no stop, and so do the four checkpoints of
  `tools/verify.py` (audit 3.5) (L2).
- Changed: each step ends at each moment, so the record has a piece end at each moment for each
  moving way, and a budget of pieces fills sooner: the fixture of `tools/verify.py` with a budget
  that is just enough now needs 7 pieces, not 5. The times read move with the steps, and the readings
  at the times read before agree to 1.7e-7. The timing cases take 6% more time; juneau, whose way
  decides again after each cut of a step, about twice as long (L2).
- `napkin`'s prediction of the deadlines of the groups of sets, which nothing read once each step
  ends at each moment, is deleted with the effects of stages that served it (L2).
- Fixed: a step of the cap whose end the clock rounds up no longer repeats with no end. Past 64 h the
  floats are twice as far apart, so a step of 1 h could end 7e-15 h past the cap; the cap read the
  field inside it, did not use it, and the same step came again. A step that ends at the start plus the
  cap, as the solver adds them, is a step of the cap (L2).
- Changed: a declared solver whose flows read the rate of a set that moves between moments follows
  that set, step by step, and the run goes on; it stopped with `moving_read`. A set of stores that
  reads the rate of a moving declared solver still stops with `moving_read`, and two solvers that read
  one another stop with `rate_relation` ([known issues](docs/known-issues.md)) (L2).
- The parity tests of a resumed run ask for the record of the run with no stop, bit for bit (L2).
- `napkin`, `napkin.engine` and `napkin.model` export their names through one helper,
  `napkin._exports`, which `tests/architecture/test_exports.py` guards. `napkin.edits_for`,
  `napkin.store.use` and `napkin.store.default_directory`, which the notebook of heat_wave_blackout
  uses, are public ([docs/python-api.md](docs/python-api.md)) (audit 4.6) (Z2).
- Changed: each refusal of a part of a declared solver has one code and one message in the language
  and in `Builder`. An unknown that is a yes/no or a member of an enum gets the code `nonlinear`, an
  unknown of another type the code `type`; `given` of `Builder` raises `ProgramError` (`solver_input`)
  in place of `TypeError`, and the checker refuses a bound that is not an expression in place of
  failing on it (Z2).
- [docs/compiler.md](docs/compiler.md) names the joins of two solvers that only the run refuses, and
  each has a test of its kind (Z2).
- Changed: a coordinate of a distance solve past its bound by more than `EXACT_MET` stops the solve
  with `numerical`, where it was clipped onto the bound; within that band it goes onto the bound. No
  case of `tools/verify.py` reaches it. The overflow of a step below the smallest normal float is
  filtered where it starts (Z2).
- `tools/bench/paired.py` times the timing cases of `tools/verify.py` on two commits, in place of the
  benchmark that wrapped eleven methods of the engine by name (audit 6.4). The release check also runs
  the everyday tests on Python 3.12. `^n` is typeset as the model writes it. `CONTRIBUTING.md` lists
  the one module of each mechanism with its guard, the tiers of tests and the tools (Z2).
- The private parts of SciPy that the engine uses (the nodes of Radau, a snapshot and restore of a
  solver, the end of its interval, a watch on its evaluations, the error estimate of DOP853) are in one
  module, `napkin/engine/continuous/scipy_adapter.py`. Its contract test pins what each gives with the
  installed SciPy, so a release of SciPy that breaks one fails that test, and
  `tests/architecture/test_scipy.py` fails if another module of the engine uses a private part of SciPy.
  No answer changes (audit 5.11) (A1).
- Sparse and Component read their collections through the one `Collection` object of the plan, as
  every other reader does; the plan's views of the reads by kind (`Plan.reductions`, `Plan.keyed`,
  `Plan.dynamic`) are deleted. No answer changes (audit 5.1) (F5).
- Changed: each stock has one level, the float of its method: the state of its integrator, the line
  of a line method, or the closed form of Component ([change 37](docs/design/decisions.md#change-37)).
  An assignment stores a float, and a move takes one float from its source and gives it to its
  destination. The books of the stocks (`napkin/engine/timeline/books.py`) check the level. A contact
  puts it exactly on its bound or threshold, and the residue must lie within the band of the stock,
  else the run stops with `contact_residue`. The residue of each step, the change of the level against
  the amounts of the legs, must lie within the band of what went through the stock, else `internal`.
  The record holds the total residue of each stock (`Manifest.residues`), and a checkpoint saves the
  one level and the books. The hooks of the exact ledger leave the rate functions. Times read move by
  a few units in the last place. A room held on its bound reads 0, where it read up to 1.6e-10 L. At a
  cut inside a step, the dead count of heat_wave_blackout is the dense output of its step, 1.1e-8 more.
  The timing cases take 29% less time (126.3 s to 89.9 s, back to back) (D2).
- Fixed: a stock held on its bound no longer moves through it. Its rate is zero, so it reads its bound
  (audit 3.7) (D2).
- Fixed: big_legs and goal_max complete. They stopped on a residue of roundoff (`placement_refused`)
  and on an undecided departure (`departure_unresolved`). Both agree with the reference interpreter
  (audit 4.2, 3.1) (D2).
- Changed: a move or an assignment that leaves a stock outside its range by no more than the roundoff
  of its floats puts the stock on its bound, and the books record the residue; past that band the
  write fails and moves nothing, as before (change 32). A contact whose level misses its target by the
  roundoff of the stock's traffic, or of the time of the contact, goes on in the same way. The band is
  the largest of the band of the stock, the roundoff of what went through it, and its rate times the
  roundoff of the time (`numerics.residue_band`). These runs stopped with `outside_range` or
  `contact_residue` since D2; no case of `tools/verify.py` changes. The reference interpreter applies
  the same band to a move. A stock whose traffic is many orders above its own scale still holds its
  level only to the roundoff of that traffic ([known issues](docs/known-issues.md)) (D2f).
- The exact ledger is deleted: its reconciliation (`stocks.py` from 1,025 to 116 lines), the decimal
  amounts and the quadrature of the legs in `continuous/transfers.py` (one quadrature stays, for what a
  finished occurrence carries), the placement rows of declared solvers, its shapes in the record
  (`BalancePoint`, `History.charged_pieces`, the `Fraction` pieces) and its fields in the saved state of
  a checkpoint, and the test hooks `LEDGER_PROBE` and `probed()` (audit 6.4). The budget of a history
  counts every piece. The tests that probed the ledger test the rules of every record. No record
  changes (D2c).
- A stored number whose start value misses its range only by the band of the value at its bound
  starts on the bound, as a write does; past the band the run stops, as before. A local of an
  occurrence takes the same test, where any amount outside its range stopped it. An infinite start
  value outside its range now stops the run. A store of an occurrence finishes empty within the band
  of a residue at zero, the roundoff of what went through it included. The slack of an integrator
  (`Run.amount_tolerance`) is no longer a band of any test; an architecture test guards it. No case
  of `tools/verify.py` changes (D2g).
- Changed: a moment that changes no part of a moving way (no contact of its own, no edit of what it
  reads) keeps the rest of the step that its solver took past the moment, where it threw that rest away
  since a resumed run became bit for bit. The kept step is part of the saved state of the way, so a
  resumed run still gives the record of the run with no stop, bit for bit. Pieces and check times move
  back toward the steps of before; every reading stays within the tolerance of those. Back to back,
  jackson:early takes 4.1 s, from 11.0 s, and washington_dc:standard 16.5 s, from 21.9 s (SP).
- Changed: one serializer, the canonical bytes of the program file, writes every file of napkin: the
  program file, the checkpoint and the entries of the store. A checkpoint file (format 3) holds the
  program file, the run (its configuration, breakpoints, stops and edits) and the saved state, and no
  copy of the record; `napkin.engine.timeline.dumps` and `loads` write and read it. A checkpoint of an
  earlier format is refused by name. The store keeps no pickles: each stored run is calculated again
  once. The JSON of checkpoints, the second `program_digest` and the code for older formats are
  deleted. No record or reading changes (X1).
- Changed: a record has one reader, which its first `read` makes with its plan (`Reader.of`); every
  later read, report and `Reader.history` of the record shares it, where each read made a reader
  ([known issues](docs/known-issues.md)), and a fit of a value that the reader works out takes its
  samples without a second reader. `named` checks keys against one plan of the program. The recorder
  writes only the kinds of an entry of `record.KINDS`. One fitter fits each value (`record.fitted`): its
  copy for one value in floats is deleted. The run and the record count the pieces of a budget with one
  function (`record.charged`). No record or reading changes (X1).
- `napkin run` builds the evidence trails of a report only for `--json`, which prints them:
  `report(trails=False)` builds none. `Proofs` builds its read graph once. The text report of
  heat_wave_blackout takes 0.04 s in place of 3.4 s (audit 3.10) (P1).
- `napkin sample` runs its central run once and gives its record to the study
  (`monte_carlo(central=...)`) (P1).
- The key of a stored run names the versions of highspy, numpy, qdldl and scipy, so each stored run
  is calculated again once. The store removes the lock file of each entry that it removes, and the
  lock files that no entry has. `store.counts` is removed (P1).
- `tests/reference/sharing.py` gives every fixed point of a problem of local sharing under rule E
  ([change 36](docs/design/decisions.md#change-36)). [The census](docs/audit/rule-e-census.md) solved
  each sharing problem of the 258 cases of `tools/verify.py` with it: rule E changes no answer there,
  and each problem has one fixed point (E1).
- [The decisions](docs/design/decisions.md#change-36) record the owner's rulings on the audit as
  changes 36 to 43. `docs/design/spec/` holds the specification and the rulings that the code cites.
  [docs/known-issues.md](docs/known-issues.md) gives each open defect and the package that fixes it
  (V3).
- The reference interpreter of the tests no longer starves a rising outflow of a store that its
  solve releases (audit 3.4). `tests/reference/precise.py` gives answers to 30 digits for small
  models with feedback. `tests/audit/` asserts the right answer of each reproduction of the audit
  (V3).

**The review of 2026-12-09** ([docs/progress.md](docs/progress.md#the-review-of-2026-12-09)). A review
of the engine after the repair. Each item below names its package of work.

- `tests/architecture/test_general.py` fails when a file of `napkin/` names a model, a scenario or a
  case of the timing set: the package holds general mechanisms only (step 0).
- **Fixed: a closed form of Component moved a stock that its segment held on a bound.** The levels
  were right, but the segment kept the flag of the held stock, and local sharing read it at each time
  of the segment. A chain of three compartments, of which only the first holds something at the
  start, recorded the rate of its second flow 74 times too large at 100 h, with no failure. A chain
  of four stopped with `sharing_undetermined`. No closed form holds now where it moves a held stock
  (`kernels._moves_held`): the loop integrates the segment as far as the release of the stock, and
  the next segment can be a closed form. No case of the quick set, the timing set or the
  reproductions of `tools/verify.py` took such a closed form, and none changes (W1).
- **Fixed: a number that is not smooth where it stops having a value lost its values before that
  time.** The fitted history of a formula, and the kept history of a source-to-sink rate, ended a
  stretch that has a value at a time past the change, by the crossing tolerance at most. Near a
  square root that comes to zero, a logarithm or an inverse, the fit takes shorter and shorter
  pieces, one sample had no value, and the whole stretch held `Unavailable`: from the start of the
  piece of what the formula reads, which can be hours before. The stretch now ends at the first time
  that a float holds at which the number has no value (`record._numbers`). No case of the quick set
  changes (W5). This held only at the sizes of its test: at others, the fit still ran out of cuts
  near the end, and the whole stretch was still unavailable (W10).
- **Fixed: a run did not stop at the time from which a rate had no value, where no solver made the
  step.** A set with no stocks and a closed form of Component read their rates only for the record.
  Where the record fitted them from samples, each sample with no value started the fit again from
  the start of the step (25 fits and 20,173 evaluations of the network for one step of the test), the
  run stopped at the next moment, and the record gave the last polynomial of each rate far past its
  end: -8.4e67 L/h at 7.5 h for a rate that has no value from 6.93 h. Where the record composed the
  rates, the run stopped at the next moment that made the set again, or did not stop. The step now
  ends at the first time at which the network gives no rates (`Sparse._valid_end`), found one time
  by halving, and the run stops there with the kind of the failure, or the kind `evaluation` and
  the words of a failed step of the solver for an error that has no kind (`loop.rate_failure`). No
  case of the quick set changes (W2).
- **Fixed: after two targets of one stock met at one moment, the run read the level of that moment
  at each later moment.** The stock keeps the level of its method at such a tie, and the run held
  it in a table that only a restored run emptied. A later moment that read the stock got the old
  level, and the books then stopped the run (`internal`): its level did not move, and its legs did.
  This occurred on each of the six methods. The table now has the time of its arrival, and no read
  at another time takes it (`Run.opening_level`). No case of the quick set changes (W3).
- `tools/bench` says the kind of the failure of a run that stops, with its time, in the same words
  for the first result, the warm runs and the survey (`measure.stopped`): `the run stops at 1 h
  (outside_range): ...`. The words of a long failure lose their middle in the table, and the kind
  is what tells two failures apart there (W4). The paired timings still timed a run that stops,
  and the survey and a line of progress still lost part of the kind (W12).
- The reads of one time evaluate a pending step one time. A method that moves keeps the last state
  that the dense output of its step gave, by the output and the time (`MovingTransfers._dense`),
  and the last amounts of its legs (`Sparse._amounts`); a rate finds its row in a table
  (`Sparse.rate_rows`), not with a search of a list. The level of one store, the amount of one leg
  and one rate each evaluated the whole vector again: 18 evaluations for the 18 reads of the test,
  now 1. The answers are the same, bit for bit (S1). This held only in part (S11). Each read of a
  rate still evaluated the settings and the network of the set, and the answers that a set
  publishes (`answers_at`) and the state that the books take (`commit_through`) read the dense
  output beside the kept state. The kept amounts of the legs were writable. Only the last state is
  kept: at a moment that joins a step past its end, reads that change between the end of the step
  and the time of the moment evaluate the step at each change.
- A contact search of a condition does each part of its work one time (`Triggers._contact`,
  `triggers._Asked`). It read each side of the comparison again for the band and again where a root
  was tested against the band, up to four reads of one side at one time: it now reads a side one
  time at a time. It asked a way for the motion of its part at each piece, and the way made the rows
  of its stores and the weighted form of its step again each time (4, 8 and 147 times in one search
  of the three methods that move, in the test): a way now gives the function of a piece
  (`Way.motion(weights)`), a search asks it one time, and the form of a dense output is made one
  time (`dense.of_step`, `dense.of_lines`, `dense.of_exponential`). The weights of a side are kept
  from one moment to the next with their time. The run holds the nodes of the edges of an assertion
  whose two sides move (`Triggers._edges`): they were made again at each prediction, with what the
  engine keeps by node. `dense.Motion` has slots. The answers are the same, bit for bit (S2).
- An evaluation of an expression does less work beside its arithmetic. The function of a node that
  is kept is read from its table with no lock (`evaluation.function`); the table drops its oldest
  function when it is full, where it dropped the one used least recently. A read of the engine
  (`reads.lazily`) gives its node to `evaluation.checked_value`, with the same failures, and passes
  none of the checks of a source that a program writes. A registry converts a unit literal whose
  number is one constant one time for the function of a node, and keeps the number by the node of
  the literal (`UnitRegistry.literal`): the function of a node converted `0.1 cup` at each
  evaluation, through the decimal of its number. A copy of a registry has a table of its own.
  `Comparisons.literal_sum` decides one time for a node whether the operands of a sum are all
  literals, until a definition or the comparison factor changes. A vector finds the schedule of a
  list of names that it holds by the list itself, and reads no name of the list again
  (`Vector.schedule`). In the test, 1,000 evaluations of one formula converted its literal 1,000
  times and asked about its sum 1,000 times: now one time each. The answers are the same, bit for
  bit (S3). This held only in part (S8). The table found its oldest function by a walk over the
  entries that it had dropped, so at its limit each new function cost more than before. A number
  below zero (`-0.1 cup`) and a fraction (the quotient of two whole numbers) are not one constant,
  and the evaluator of many instances (`core/arrays`) used no table: these literals were still
  converted at each evaluation. A literal whose whole number is beyond the range of a float failed
  when its function was made, not where an evaluation reaches it. The reader of a record and the
  held piece of a formula did not read through `reads.lazily`.
- A long step of Sparse or Component whose settings do not move keeps the answer of the first read
  of its step cap (`Sparse._read_field`). Each later read of the step counts as an evaluation and
  leaves what a read leaves (the instant, the notes of the sharing, the last rates, the sample of
  the read), with no call of `Sparse.asked`. Before, such a later read evaluated no setting
  already: it copied the values of the settings that the first read kept (`Vector.steady`), made
  what the connections ask from them (`Sparse.asked`), and took the last answer of the network and
  the last net change again by a comparison of their bytes (`Sparse._answer`, `Sparse._net`). A
  step keeps an answer only where it is a function of the settings and the flags of the stores:
  no setting moves, the set has no values of its own at the time, and no capacity or end setting
  is below zero where a branch is installed. In the test, the 2, 26 and 68 reads of three steps
  each called `Sparse.asked`: now only the first read of each step does. With `NAPKIN_VERIFY_FAST_PATHS=1` each read is made again and
  must give what the step keeps; the switch is now `failures.FAST_PATHS_CHECKED`, for local
  sharing too. The answers, the counts of evaluations and the checkpoints are the same, bit for
  bit, with the switch and without it (S4).
- What a prediction finds of the structure of a condition is found one time, not after each moment:
  which reads move, which keyed reads move, whether a side is affine in what moves, and which
  parts hold. These answers read the plan of the run and the names that the sets hold, and no
  value. Each is kept with the facts that it read (`Triggers.kept`, `kept.Kept`): the dynamic collections
  whose members it consulted, and the names that it asked the registry of the sets for. The plan
  of a run now names each change that a method of `RunPlan` makes of it (`RunPlan.structure`), and
  the registry says when the names of its sets change (`Ways.registered`). A change that a method of
  `Plan` makes in a run (a capacity or a setting that an occurrence opens on a flow or an endpoint
  of a member, an endpoint that a read declares) was not named, and an answer about an occurrence
  stayed kept after the occurrence finished: S10 names both. A kept answer is dropped when a fact
  that it read changes, and every answer when a value gets a definition. The plan of the review
  gave one signal for every change of the plan. A measurement showed that this signal keeps 4% of
  the answers in a run in which an occurrence starts at almost every moment, because each start
  drops every answer. The record of the facts keeps 99.7% in the same run, and each of 285,000 kept
  answers was the answer that the engine found. With `NAPKIN_VERIFY_FAST_PATHS=1` each kept answer
  is found again at each use and must be the same. Three guards keep the signal complete for the
  methods of `RunPlan` (`tests/architecture/test_structure.py`); they did not read the methods of
  `Plan` that a run calls, or the flows of an endpoint (`End.flows`), until S10. The answers are the
  same, bit for bit, with the switch and without it (S5).
- A set that a moment makes again finds what depends on its structure one time, not at each build.
  The constructor of Sparse and Component found again, for each new instance, the stores that the
  settings of each flow read, the switching surfaces of the settings and of their keyed reads, the
  switches at which a rate steps, the flows that each switch decides and the layers of the
  switches; the classification then made the symbolic rate of change of each switch again
  (`surfaces.Slope`). These read the structure of the run and no value. They are now one finding
  (`Sparse._structure`) for the sets of the instance, the names of its settings and the names that
  it takes from other instances, kept with the facts that it read (`Ways.structures`), and the
  slopes are kept with it. The table of S5 is now a module of its own, which the triggers and the
  sets both use (`timeline/kept.py`). The classification of the switches at the new state runs at
  each build, as before. In a run that makes one set again 41 times, 244 slopes were made for 14
  switches: now 14, and the structure is found one time. With `NAPKIN_VERIFY_FAST_PATHS=1` each
  kept structure and each kept slope is found again and must be the same. The answers are the
  same, bit for bit, with the switch and without it (S6).
- The books and the index of the histories do not scan the trace again, and a solver that is asked
  again at the same time does not form again a problem that it has. `Books.moved` read the whole
  trace at each call to total the moves of a stock, and the index of the histories read it to find
  the occurrences that started. The recorder now keeps the total of the moves of each stock and the
  starts of each occurrence as its trace changes (`Recorder.moved`, `Recorder.started`). The trace
  changes at five methods of the recorder and at no other place in the engine: it starts empty, an
  entry joins it, a failed commit takes its last entries back (`take_back`), a checkpoint gives its
  own (`load_trace`), and a projection copies it. The total of a stock is the sum of its amounts in
  the order of the trace, so it is the number that the scan gave. A declared solver formed its whole
  problem and made its digest at each ask, to learn that the problem was the last one. A former now
  keeps the last problem with what it was formed from: the time, the flags of the stores, the
  branches of its region, the structure of the plan, and each value that it read of the run
  (`Former.same`). At the next ask at that time it reads those values again, which was one sixth of
  the cost of forming in the solver tests; where each is the same, the problem is that one. What a
  problem reads next follows from what it read before, so reads that are all the same give the same
  problem. A former reads the state of the run at one method (`Former._of_run`). Two reads that did
  not pass one place now pass it: the entries that a reduction keeps, and the reference of a result.
  In a run of a solver whose requests follow its tanks, 80 of 881 problems are not formed again.
  With `NAPKIN_VERIFY_FAST_PATHS=1` each kept problem is formed again and must be the same. Guards
  keep the doors of the trace and of the reads of a former complete
  (`tests/architecture/test_doors.py`). The answers are the same, bit for bit (S7). S9 removes two
  costs that stayed: the way of a solver that reads under a condition scanned the trace back to the
  last answer of the solver each time that its set was made again, and a kept problem served only an
  ask at the time of its forming, on its own set. Now the recorder keeps that answer, and a kept
  problem serves at each time and in the next set of its solver where what it read is the same (S9).
- A declared solver whose problem moves held its own copy of eight operations of the sparse
  integrator. Each now has one definition, in the class that the methods that move share
  (`MovingTransfers`): the comparisons that a bound holds, the rows that the step cap compares,
  the releases of a step, the words of a stop, the switches located on a step, the tests of a
  held store, the amount of a leg and the level on the incoming step. A method gives its own
  part at a hook: the flags of its held stores, whether an operand moves, the side of a switch,
  how an event names a store, the words of an event, the events of its step, the amounts of its
  legs and its incoming state. Three other places that wrote the tests of a held store by hand
  now call the one definition. The walk of the layers of the switches and the cases of their
  contacts, with five smaller operations, stayed written in both until D9. The errors of an expression that a state cannot read had five
  lists in the engine; they have one name (`failures.UNREAD`), but three longer lists that add
  an error of their own still wrote the five by hand (D8). Guards read the classes that define
  an operation (`tests/architecture/test_ways.py`) and a list of the five names exactly
  (`tests/architecture/test_single_homes.py`).
  The answers are the same, bit for bit (D1).
- The file of a checkpoint did not have the same bytes in each process. A moment that puts
  stocks on their bounds keeps the level of each one, and it kept them in the order of a set of
  names. Python gives such a set another order in each process (the seed of the hash of its
  strings), and a checkpoint saves the levels in their order. They now keep the order of the
  placement. No record changes: each read asks for a level by its name. The defect showed when
  two test runs of one commit gave different checkpoint bytes for a run that stops in a moment
  in which two tanks empty. Fresh processes of four hash seeds now write the same file for each
  checkpoint of each method of the timeline, and of a run in which eight stocks meet their
  bounds in the moment of a stop (`tests/engine/test_checkpoint_bytes.py`) (W6). Other sets of
  names still gave their order to the file and to the trace (W11).
- The family, the lines and a declared solver whose problem holds each wrote the operations that
  only read the lines of their stocks: the rate of a flow, the line of a stock, the time of the
  next event, the contacts of the lines, and a cut that commits nothing. The three now derive
  from one class (`held.HeldLines`), which has the one definition of each. The arithmetic of a
  line and the walk of the heap of its events were written two times, in the state of the lines
  and in the family; they are in one class (`held.HeldState`), and the family reads its arrays
  through a state of that class. The lines and the solver ended the restart of a line with the
  same steps (the piece of the recorder, the time of the next contact); that is one function
  (`HeldLines._restarted`). The family wrote those steps again in its own restart of a row, and the
  three methods each wrote the amount of a connection, until D9. A checkpoint has the same bytes: the saved names of each method are
  the same. The answers are the same, bit for bit (D2).
- **The registries of the ways change in one module.** The run keeps registries of its sets and
  of the instances of their methods (`timeline/ways.py` `Ways`: the instance of each set, the
  instances, the sets that follow another, the time of the last sample of an instance, the
  solver, the last answer and the references of each declared solver). Five other modules wrote
  them: the restore of a checkpoint repeated the steps of a new instance, the projection of a
  stop copied two of them, the end of an arrival replaced instances, a declared solver wrote
  its solver and its answer, the former wrote a reference, and an instance wrote the time of its
  sample when it published. Each of these changes is now a method of `Ways` (`restore_sets`,
  `restore_instance`, `restore_solvers`, `projection`, `replace`, `solver`, `answered`, `refer`,
  and the sample in `Ways.publish`), and a new instance and a restored one enter the registries
  through one function (`_enrol`). The making of a kept solver and the pair of a set with its
  instance stayed written twice in `ways.py` until D9. A rule fails when another module writes a registry of a
  `Ways` that it reaches by the name `ways` (`tests/architecture/test_single_homes.py`; D8 reads
  a `Ways` under any name). The answers are the same, bit for bit (D3).
- **One function decides a condition through its boolean structure.** The truth of a condition
  (`Triggers._truth`) and its near-ties (`moment.near_ties`) each walked a condition with the
  same rules: a name through the boolean formula that defines it, the terms of `and` and `or`
  up to the one that decides, the selected side of a choice, a membership as its chain. The walk
  is now one function (`timeline/reads.py` `decided`). The two readers give it their own reading
  of a name and of a chain of comparisons, and the near-ties give it the list that keeps the
  ties of the parts that decide the answer. A rule fails when a second function of the engine
  names the class of a boolean operation and a membership and makes no boolean operation
  (`tests/architecture/test_single_homes.py`; D8 lists each function that reads the boolean
  form). The answers are the same, bit for bit, and the time of a run with many conditions is
  the same (D4).
- **One definition says whether the rates of a set move between moments.** The class of each
  method says it (`Way.moves`). Three other spellings said it again from the names of the
  methods: a list of the methods that move in the registry of the sets, the same list in the
  field of rates (`engine/field.py`), and the join of the way of a set with its flag that makes
  the name of its method (`plan.method_of`). Two readers also read the flag of a registered set
  directly. Now `ways.moves` asks the class of the method of a set, and
  `Ways.moving_result` says whether a name is a result of a solver whose problem moves; the
  field, the registry and the triggers call them. A rule fails when a module but the plan lists
  the methods, joins the way of a set with its flag, or reads the flag of a registered set, each
  in one spelling (`tests/architecture/test_single_homes.py`; D8 reads the other spellings). The
  answers are the same, bit for bit (D5).
- **Three small mechanisms have one home each.** The count of the evaluations of the rates
  against the budget of the run was written three times (two in the sparse integrator, one in a
  declared solver whose problem moves), each with the words of the failure; it is one method
  of the methods that move (`MovingTransfers._spend`), and the failure is made at one place
  (`failures.budget_spent`). Two readers asked an error for an attribute `kind` to see whether it
  was that failure; they call `failures.is_budget`, which reads the kind as `failures.kind_of`
  gives it. Three readers asked a dense output for its attribute `Q` to see whether it was a
  step of the solver or a step of no length; they call `dense.is_step` (`scipy_adapter.fast_reads`
  asks for the exact class of the output of a step, to give it its fast reads). Rules fail when
  a second function reads the budget, when another module names the whole kind or the whole
  words of its failure, when a module asks an error for a `kind` with `getattr` or `hasattr`, and
  when a second place asks an output for `Q` with them (`tests/architecture/test_single_homes.py`;
  D8 reads the other spellings). The answers are the same, bit for bit, also those of a run that
  spends its budget (D6).
- **A function of the engine writes no tolerance as a float literal.** The rule of the numbers
  of the engine read the names at the level of a module only, so a tolerance written inside a
  function passed it. The rule now reads each function and each class: a float literal there is
  a plain number of arithmetic (0, 1/2, 1, 2), a number of a formula of mathematics that the
  rule lists with its formula (three), or it has a name in `engine/numerics.py` (a tolerance in
  another spelling passed it: D8). Thirteen new names of `numerics.py` give fourteen numbers of
  functions (the margin and the floor of the next step, the bound of the basis of the stages,
  the tolerance of the quadrature of a rate, the limit of the series of the integrals of exp and
  of a finite exp, the tolerance of the exact search of rule E, the step and the orders of the
  weights of the distance stage, the floor and the default of the tolerance of a fit, the
  roundoff of a seam of the record, the end of a series of a moment), and the confidence of an
  interval that a caller does not choose has one name (`estimators.CONFIDENCE`, written seven
  times before). The roundoff of a float is `numerics.EPSILON` in each function: four functions
  asked the float type for it (the rule read five spellings of the question). Each number has
  the value that it had: the answers are the same, bit for bit (D7).
- **The values of a run change at its doors only.** The values that a run holds between
  moments (`run.env`), the values of its finished occurrences (`run.frozen`) and the times of
  the commits that changed a value (`run.changes`) had seventeen writes in eleven functions of
  five modules, and none of them said which name took a value. They now change in four methods
  of `Run` and in no other function: `put`, `freeze`, `_changed_now` and `load_values` (the
  tables of a checkpoint, whole). Each door stamps the name that takes a value (`Run.stamps`:
  a count that grows with each value that the run gives a name), and a write of a commit to a
  value that a method of the ways holds stamps the name too. So what the engine finds from the
  value of a name can be kept until the name has a later stamp. A checkpoint does not hold the
  stamps: a run that is made again starts them again. The answers and the checkpoints are the
  same, bit for bit (F1). This held only in part (F4). The savepoint of a commit
  (`moment._Savepoint.discard`) took back `env` and `changes` through a name that a loop bound and
  through a function that it gave `run.changes`. The guard saw a write through `run`, `<x>.run` or,
  in `Run`, `self`, and through a name that a plain assignment bound to the table; not through a
  copy of the run or another name of it, a tuple, an assignment expression, a loop, `dict.update`,
  `operator.setitem`, `setattr`, `vars`, `getattr`, or a function that is given the table.
- **A read of the engine only reads.** Three reads wrote. The next event of a way (`peek`) made
  the next step of its solver, or dropped the void entries of the queue of its lines, which a
  checkpoint holds. A read of a published rate (`Ways.shared_value`) took the sample of its set at
  the first read of a moment. A prediction of a condition read the next event of each way that
  moves what it reads, so it made steps too. Now each way makes its next step at one place, between
  two moments (`Run.ahead`, `Ways.make_next`), before the predictions; each set whose answers move
  between moments publishes them once, where the run arrives at a moment (`Ways.opening`,
  `Ways.sample`); and the writers of the lines drop the void entries of the queue before they take
  its head. So the next event of a way and a read of a rate change nothing that a checkpoint
  holds, and neither do the predictions again between two moments, which keep each prediction that
  the run keeps (A1; `tests/engine/test_reads_only_read.py`), and the rules of
  `tests/architecture/test_state.py` name the functions that make a step and those that publish.
  The answers are the same, bit for bit, with one correction: at the horizon no moment follows, and
  no way makes a step there. A condition that watched a set made a step of it at the horizon before,
  and the decision of that step was an entry of the trace at the horizon (a rest, a repulsion or a
  settling of the sharing) that a run that goes on past that time does not have. Now a run that
  ends at a time and a run that goes on have one trace to that time (F2). This held only in part
  (F3). A read of a sparse set that had no step decided it (`Sparse._start`): a read of a rate, of
  the drift of its stocks or of a level after its time, and the publication of a set that follows
  it. So the place of a decision, and of its entries in the trace, depended on what the run read and
  where it stopped. The answers were not the same bit for bit outside the quick set, and F2 did not
  list the change: in a moment that an event makes, the sample of a follower decided its supplier
  inside the publication, before the settling built the supplier again, and gave its entry a time of
  numpy; after an arrival, a supplier with no step decided where the run made its next steps, where
  it had decided at the first read of a condition. The test of F2 took its state after the
  predictions of the run and predicted again, so it passed on the code before F2. And a read of a
  declared solver whose problem moves, at a trial state, changed the requests of its problem, its
  last answer and the basis of its solver, which a checkpoint holds.
- **A condition is evaluated again in a round only where what it read changed.** Each round of a
  moment read every trigger, reset, gate and assertion again, changed or not. Now a read of a round
  keeps its answer, its comparisons within tolerance and what it read: the name of each value and
  the count of the stamps then (`Run.stamps`, `Run.stamped`, F1; it kept the stamp of each name, a
  key that each read made whether a later round asked for it or not, S12), the members of each
  collection that it consulted, and whether it read a level, a rate or a result of the ways. In a
  later round of the same moment it gives the kept answer where no name that it read was stamped
  since, the ways changed nothing that it read (`Ways.version`,
  which grows where an instance publishes, is cut or observed, and where a set joins or leaves), no
  formula was frozen, and the plan of the run changed nothing but the members of collections that it
  did not consult. A read that draws is made again. The state machine of the triggers runs in every
  round. The checked mode (`NAPKIN_VERIFY_FAST_PATHS=1`) reads each condition again and stops the
  run where a kept answer differs. A rule of `tests/architecture/test_state.py` holds each change of
  what the ways give a read to its growth of `Ways.version`. On the guard family of `tools/bench` at
  size 40, the run evaluates its conditions 3,525 times instead of 5,986; on the run of a model of
  the catalogue with many conditions, 5,064 times instead of 7,486, and the run takes about 3% less
  time. The answers and the checkpoints are the same, bit for bit (A2).
- **Fixed: in the moment of a tie, a read of the stock after a write of a stage gave the level of the
  tie.** Where two targets of a stock meet at one moment, the arrival keeps the level of its method
  (`Run.opening_level`). W3 ended that table at the next moment, but in its own moment a read after
  a stage wrote the stock still took the kept level: a stage that wrote 10 L and the next stage that
  read the stock got the level of the tie, and a second write of that moment stopped the run
  (`internal`), on each of the six methods. A run stopped in that moment and resumed from its
  checkpoint read the written level, so it was not the straight run, and an edit of the stock at
  such a stop gave one level in place and another in a fresh process. The kept levels serve the
  opening stages of their moment, and now end where the arrival is committed (`Run.finish_arrival`),
  on a straight and on a restored run alike, which is where a restored run already ended them. So a
  checkpoint needs no table of them after the opening stages, and inside the settling both runs read
  the level of the way. No case of the quick set changes, bit for bit, and each of 1,584 records and
  checkpoints of 20 test files is the same (W7).
- **Fixed: a rate that loses its value at the end of a step, a run resumed before such a stop, a
  switch that guards a root, and a stage just after such a switch.** W2 left four gaps, and two more
  were found with them. (1) A step whose record is fitted was read only at
  the samples of its fit, the last at 99.24% of the step: a rate that lost its value after it stopped
  the run at the end of the step, later, and the record gave numbers in between; a side that lost its
  value before its own switch did not stop the run at all. Every step that no solver made is now
  read at its end too (`Sparse._valued_end`). (2) A set with no stocks that reads another set held
  the instance that it read in its compiled steps, and a restore of a checkpoint replaced that
  instance: a run resumed on the method `sparse` read the replaced one, and stopped where the straight
  run did not, or where a rate had a value. A step now reads the instance that the set follows at
  each evaluation (`Sparse.following`), which the restore keeps up to date. (3) From F2 on, the
  answers that a set publishes where the run arrives at a moment were evaluated there, also the side
  that the own contact of the step leaves, at that contact: a root that a switch guards stopped the
  run at its switch. The failure of such a publication is now held (`reads.Held`, `Way.publish`): a
  read of one of the answers raises it, and an answer that no read takes fails nothing, as before F2.
  (4) A composed rate took the type of the times of the histories that it read, so a run resumed from
  a checkpoint recorded the same numbers with other types; each time is now a float
  (`Recorder.formula`). (5) A switch whose contact joins a moment on the clock, a stage due less
  than the crossing tolerance after it, carries the step to the time of the stage on the side that
  it leaves. Where that side had no value there, as a root that the switch guards, the run stopped
  at the stage, also where the stage read nothing of it; where the stage read the rate, the engine
  raised an `ExpressionError` out of `Run.run` and gave no record. This was so before the review.
  That extension is the moment, not a span of the step: its record now ends such a side where it has
  a value, as at the contact itself (`Sparse._incoming_rows`). A stage that reads the rate in that
  moment reads the rate of the arrival, of the side that the switch leaves, and stops the run with
  its failure. (6) The boundary of a run gives a record and never raises a failure: where the commit
  of the arrival meets a failure of its own at the failure of a stage, the record holds the first
  failure (`Run._go`). The exit check also measures a closed form of Component that stops. No case
  of the quick set changes, bit for bit, and each of 1,584 records and checkpoints of 20 test files is
  the same (W8).
- **Fixed: a closed form of compartments gave wrong levels at a held stock whose flows local sharing
  changes.** A stock that its segment holds on a bound, whose flows cancel, keeps a row of zero, and
  W1 let the closed form take it. But the closed form takes each flow at its own form, with the
  shares of the start frozen, and local sharing gives the flows of such a stock other rates where it
  clips them, or where a pull or a push raises one to its capacity: where a flow there moves with
  the state, so do the shares. A stock held at 0 whose outflows ask w + 1, with a capped inflow
  that the pull raises to 1.5, gave the stock behind it 0.75, 3.75 and 8.25 at 1, 5 and 11 h, where
  the exact solution, 15 (ln(1 + e^(t / 10)) - ln 2) to 10 ln 2 h and then a rate of 1, gives
  0.7687, 4.2139 and 10.1505; its recorded rate was right, so its level was not the integral of its
  rate. The mirror at an upper bound, and a pull that passes through two held stocks, did the same.
  This was so before the review. No closed form of compartments holds now where local sharing gives
  a flow at a group of held stocks another rate than it asks, and a flow there moves
  (`kernels._shares_held`); the loop integrates the segment. A held stock whose flows ask what they
  carry, as a pass-through, keeps its closed form. A shape where a pull raises an inflow that has no
  capacity was right on the closed form, and goes to the loop now: its answer stays right, within
  the tolerances of the loop. The exit check also pins that a chain of compartments takes one
  closed form after its release, which no test did. No case of the quick set changes, bit for bit,
  and each of 1,584 records and checkpoints of 20 test files is the same (W9).
- **Fixed: a number that is not smooth where it stops having a value still lost its values before
  that time, at most sizes.** A logarithm or an inverse of a level less a threshold holds the level
  only to its spacing, and near the end that rounding grows without a bound: past the tolerance of
  the fit, which no fit can then hold. The fit cut its pieces until it ran out of cuts, and the
  failure dropped the pieces that it had found, so the whole stretch read `Unavailable` from the
  start of the run. A tank of 1 L that falls at 0.1/h toward 0.9 L, and one of 100,000 L that falls
  at 0.001/h toward 99,000 L, gave the logarithm and the inverse of that gap no value from 0 h,
  where they have one to 1.0536 h and 10.0503 h; 8 of the 20 cases of size and edge of the test did
  so. A check of the fit now allows `FIT_SAMPLED` times the error that the rounding of what the
  number reads gives there (`record._moved`: the larger change of the number where one read moves
  to the next float on either side), and asks it only where a check misses (`record._rounded`).
  These numbers keep their values to the end now. A fit that still runs out of cuts keeps the
  pieces that it found before the piece that missed, in the details of its failure, and the number
  is unavailable from there only (`record._numbers`): a formula that adds 1000 to the level and
  takes 1000.9 away rounds its sum to the spacing of 1000, which no read shows. Its logarithm and its
  inverse had no value from 0 h, and have one now to 1.0501 h and 0.9497 h, of 1.0536 h. No case of
  the quick set changes, bit for bit (W10).
- **Fixed: three walks of a set of names gave their order to the file of a checkpoint and to the
  trace of a record.** Python gives a set of names another order in each process. Three walks of
  such a set reached the saved state or the trace. The switches of a moving set took the order of the formulas
  that an expression reads (`integrate.surfaces_of`), and with them the signs and the kept regions
  that a checkpoint saves, and the order of the `rest` and `repel` entries of switches that rest in
  one decision. The lookups of a moving set took the order of a set of their names
  (`region.key_surfaces`). Flows that join and leave in one moment published their rates of zero in
  the order of a set (`Ways.restart_at_moment`). So two processes wrote other files for one stop:
  14 of 51 programs of a sweep of the quick set and of the families of `tools/bench`, each stopped
  at the first stages of its events, did. And where two tanks rest on their switches in one decision,
  the trace gave their `rest` entries in either order, so a checkpoint resumed in a process of
  another seed gave the trace of that process and not that of the run that did not stop. Each of the
  three walks now takes the order of the names. Fresh processes of four seeds write the same files
  and the same records, and each resumes the files of the others to the record of the run that did
  not stop, for the cases of the checkpoint tests and for a switch that two formulas read, two lookups
  whose key moves, and two flows that join and leave in one moment
  (`tests/engine/test_checkpoint_bytes.py`). No case of the quick set changes, bit for bit (W11).
  Other walks of a set still gave their order to the file, the record, a failure or a report (W13).
- **Fixed: the paired timings took a run that stops as a sample of speed.** `tools.bench.paired`,
  which the end of each track of speed uses, takes each sample through the capture of its build,
  which gives a run that stops its seconds and no error. The tool made a ratio of such samples and
  could pass the case: a run that stops on both builds passed at 1.000, and one that stops early
  only on the candidate looked faster. A sample now gives a run that stops before its horizon as a
  failure, in the words of `measure.stopped` (its time and its kind), with no seconds, and its case
  does not pass (`paired.reported`). The survey of the runs of a model gave such a run in other words
  than the first result and the warm runs, with no type of error, and no test ran it; it now gives
  the same record. A line of progress kept the first half of a long failure, and lost the end of a
  kind such as `sharing_undetermined` after a time of seven digits; a shortened text now keeps two
  thirds of its length from its start (`measure.shortened`). The tests run the survey and the
  sample of a paired timing on a run that stops (W12).
- A registry converts each unit literal one time, in each evaluator, and the table of the functions
  of nodes drops its oldest function in a constant time. A unit literal is a quantity whose unit is
  a written name and whose number reads no name: an int or a float, or a negation, a sign, a
  product or a quotient of them (`units.unit_literal`). So `-0.1 cup`, which a text and a builder
  write as the negation of `0.1`, and a fraction, which they write as the quotient of two whole
  numbers, are literals too: after S3 they were still converted at each evaluation. The function of
  a node reads the number of a literal from the table of its registry (`UnitRegistry.converted`).
  Only where the table does not have it, the code computes the number, with its checks, and the
  registry converts it and keeps it (`UnitRegistry.literal`). The evaluator of many instances
  (`core/arrays`, which the method of a family uses) does the same, and the two share the number.
  A failure is not kept. A literal is found by its structure, so nothing of it is computed when a
  function is made: a literal whose whole number is beyond the range of a float fails where an
  evaluation reaches it, as before S3. The table of functions keeps its order in an `OrderedDict`
  and drops its oldest with `popitem`, under the lock; a hit reads it with no lock and moves
  nothing, as after S3. A plain dict found its oldest by a walk over each entry that it had
  dropped: at the limit of 65,536 functions, a new function took 21.2 µs, now 12.2 µs. The reader
  of a record and the held piece of a formula read the names of a formula through `reads.lazily`.
  In the test, 1,000 evaluations of a formula with `-0.1 cup` or a fraction of a cup, by the
  function of a node or over arrays, converted the literal 1,000 times: now one time. In a run and
  in the reader of its record, a registry converted `-0.1 cup` up to 333 times: now one time. One
  evaluation of a formula with `-0.1 cup` took 2.8 µs, now 0.35 µs, and one evaluation over arrays
  11.7 µs, now 6.1 µs. The answers are the same, bit for bit (S8).
- **Fixed: what a run keeps of its structure grew with the occurrences that finished, and some
  changes of the plan of a run were not named.** A kept structure of a set (`Ways.structures`) whose
  key named a flow of an occurrence stayed kept after the occurrence finished, and so did each answer
  about the conditions of an occurrence (`Triggers.kept`). In a run in which 20 occurrences start and
  finish, each with a flow that meets a set, 23 structures stayed kept; in a run in which 40
  occurrences wait for a condition of their own, 182 answers stayed kept. A finish of an occurrence
  is now named in the plan of the run (`RunPlan.finished`). Each kept finding and each kept table has
  the occurrences that own a name that it is about (`kept.owners`), and `Kept.follow` drops them at
  the finish: now 1 structure, and 6 answers at 10 starts and at 40. The plan of a run did not name a
  change that a method of `Plan` made in a run: a capacity or a setting that an occurrence opens on a
  flow or an endpoint of a member (`_open_capacity`, `_open_end_capacity`, `_mark_set`), and an
  endpoint that a read declares once the plan is made, with its ranking (`_declare_end`,
  `_ranking`). Each now names its change through `Plan._names_change`, which `RunPlan` fills
  (`OPENED`, `LATE`, `RANKED`), and a kept table drops every finding at `OPENED` and at `LATE`. What
  the occurrence that is declared now declares of its own is new, and names nothing. A finish
  changes no table: a read of a round and the problem of a declared solver do not count it
  (`RunPlan.changed_since`). The guard of the named changes now reads each method of `Plan` and of
  `RunPlan` that can run once the plan is made, and pairs each table that it changes with the kinds
  that name a change of that table; the guard of the doors reads the flows of an endpoint
  (`End.flows`) too; the guard of the tables that the instances share with their structure reads
  `deciding`, `region.lookups`, `parts` and a write through a local. The flows of `deciding` and of
  `lookup_flows` are tuples, an instance copies `lookups`, and the structure keeps its own slopes
  (`_Structure.slope`). No case of the quick set opens a setting of a member or declares an endpoint
  late. The answers and the checkpoints are the same, bit for bit (S10).
- **Fixed: other walks of a set gave their order to the file of a checkpoint, to the record, to a
  failure and to a report.** Python gives a set of names another order in each process, and a set of
  objects the order of their places in memory. After W11, twelve walks of such a set still reached
  what a run writes. The plan consulted the dynamic reads of an expansion, and the rates of a field,
  in the order of a set (`Plan.reads_now`, `Plan.field_inputs`): it declared the ends of the flows
  that their members read in that order, and a checkpoint saves the ends in that order. A cycle
  through a wide reduction, or two cycles that the plan finds through the rates of pipes, failed at
  the formula that the order met first (`Plan._expansion_of`, `Plan.field_inputs`). The sparse
  integrator held its keyed reads by the time in the order of a set (`Sparse.select`), and kept the
  constants that it first read in a test of constants and in the walk of what a held rate reads in
  that order (`Vector._fixed`, `Sparse._holds`); a checkpoint saves both. A pipe with no stock asked
  its producers for their next steps in the order of their places in memory, and of a set of the names
  of their rates, so where two of them failed in one moment the failure named either
  (`Sparse._prepare_step`). A delay that waits for the settling captured what it reads, and made its
  draws, in the order of a set (`Occurrences._captured`): a checkpoint saved the captured values,
  and the trace gave the draws, in that order, so a run that did not stop gave another record in
  another process. Sets that read one another's rates, and a set of stocks that reads two rates of a
  moving solver, failed with the set or the rate that the order met first (`Ways.integration`). A
  restore gave the held comparisons of a segment another order than the run that did not stop had,
  so a run resumed there wrote another file at a later stop; they are now a sorted tuple where they
  are made (`MovingTransfers._held_comparisons`), which a checkpoint saves as it is. The trail of a
  report walked what the settings of a flow read in the order of a set, and a leaf with no history of
  its own in the record (a keyed read or a dynamic read, which the plan gives no key) raised an
  `AttributeError` where it came first. Such a leaf now means that the record cannot show what the
  settings read, whatever the order (`report._held_times`): the trail says of the entries that they
  read on a branch neither that the run read them nor that it did not, as it said where it did not
  fail. Each walk now takes the order of the names. Fresh processes of four seeds write the same files,
  records and reports, and each run resumed from a file writes the later files of the run that did not
  stop, for a case of each walk (`tests/engine/test_checkpoint_bytes.py`); a test in one process gives
  the ways hashes in the reverse of the order of their names, and the pipe asks its producers in the
  order of the names all the same. No case of the quick set changes, bit for bit (W13).
- A declared solver keeps more of what it found. The way of a solver that reads under a condition
  scanned the trace back to the last answer of the solver each time that its set was made again, to
  learn whether the trace already shows the branch inputs of the kept answer: a set that a recurring
  event makes again read 650 entries of the trace in 20 firings, and 60,500 in 200. The recorder now
  keeps the branch inputs of the last answer of each solver as its trace changes, at the five methods
  that change it (`Recorder.answered`), and a way that is made again, also in a run from a
  checkpoint, reads them there and reads no entry of the trace. The kept problem of a solver served
  only an ask at the time of its forming, on its own set: a solver asked at the next trial state, or
  by its set made again, with the same values formed and signed its whole problem again. A problem
  holds no time: where an expression of the problem reads the time `t`, the former now reads it at a
  door of its own (`former.CLOCK`), as one of the values that it read of the run. The kept problem
  then serves at another time where each of these values, read again at that time, is the same, and
  a problem that reads the time serves only at its own time. A former keeps the last problem of each
  kind of state, a state that the way accepts and a trial state (`Former.problems`). A set that
  leaves gives its problems to the run (`Ways.leave_problem`), and the new set of the solver that the
  same build makes takes them (`Former.adopt`) where it is made from the same set, with the same
  classes of priority at its endpoints and a region on the same defined rates, and where no change of
  the plan since the old former was made is a definition, an allocation or new members of a dynamic
  collection that the old former read. A build drops what it does not take, and a projection and a
  checkpoint hold none. A set that each of 30 firings makes again formed its problem 31 times: now 1
  time, and 2 times where the problem moves (one at an accepted state and one at a trial state,
  before 62). A solver whose capacity reads its tank through a switch formed 133 problems in 2 h: now
  8. The model of the exit check of S7 formed 122: now 113. A problem that reads the time forms 129,
  as before. Each read of the step cap of MovingDeclared asked for its problem again. Where the
  problem of a step reads nothing that moves in it (no time, no stepped value, no rate or result of
  another set, no store of another set, and no store of its set that the step moves), the first read
  now keeps its field, and a later read counts as an evaluation and leaves what a read leaves (the
  time and the requests of the former, and the mark of a request below zero), with no problem formed
  or read (`MovingDeclared._read_field`), as on Sparse (S4). In 48 h of a solver whose problem reads
  nothing that moves, the reads of the cap asked for the problem 94 times: now 7. With
  `NAPKIN_VERIFY_FAST_PATHS=1` each kept problem, also one that a set made again took, is formed
  again and each kept read of the cap is made again, and each must be the same. The answers, the
  evaluations and the checkpoints are the same, bit for bit, and a run resumed from a checkpoint is
  the run that did not stop (S9).
- **The guards of track D hold what they say, and the texts say what the code does.** Track D gave
  each mechanism of the engine one home and a rule that keeps it there. A review found that many of
  the rules passed a plain re-spelling of the step that they guard, and that some texts were false.
  The rules now read the syntax of the engine with the objects that its names are at run time, and
  each has texts of tests that write its step in other spellings, which it must find, and texts of
  other code, which it must not (`tests/architecture/test_single_homes.py`, `test_ways.py`,
  `test_numerics.py`, `test_failures.py`, `test_general.py`). The registries of the ways: a `Ways`
  under any name or attribute, each form of a binding, and each change (an assignment, a method
  that is no read, `setattr`, a call that takes a registry); an instance publishes through
  `Ways.publish`, which takes the time of its sample. The walk of a condition: each function that
  reads the boolean form of a condition is listed, with what it does with it. The methods that
  move: the name of a method in any spelling, a join of the way of a set with its flag, and a read
  of `moves`. The restart of a line: the method `reaches` taken without a call or by its name, a
  push onto the heap of the lines, and the start and the contact of a line written by hand. The
  operations that the methods that move share: the search of the exits from the bands, the tests of
  the held stores and the words of a segment that makes no progress, at their homes only. The
  classes of the methods: a class before `MovingTransfers` or `HeldLines` among the bases of a
  method gives it an operation (`inspect.getattr_static`); `level_at` is an operation of the lines,
  which `DeclaredWay` extends and calls; the readers of `HeldState` and the arithmetic of a line
  have one home (a copy of the arithmetic bound by a `for`, in `Triggers._forms`, passed the rule
  until D9). The budget of evaluations: a second count, the budget read by its name, the
  failure read by a part of its words or of its kind, and a failure made with a kind that is no
  text. The questions to an error for its kind and to a dense output for which it is: a handler of
  `AttributeError`, an attribute that only one output has, and a test of the class of an output.
  `scipy_adapter.fast_reads` asks for the exact class of the output of a step, and the docstring
  of `dense.is_step` now says so. The errors that a state cannot read: any list of classes that
  take all five. Three longer lists still wrote the five by hand (`rate_guard._UNPROVED`, a handler
  of `RateGuard`, `declared._UNREAD`); they are `(*UNREAD, ...)` now. The rule of the plain errors
  reads the classes, also through a starred or an imported list, and so it found that
  `floors.UNRESOLVED` takes plain errors with a failure of the run; it is listed with its reason.
  D9 found the reason untrue: no resolution of a definition raises those errors but by a defect of
  the engine, and they are no longer taken.
  The numbers of the engine: the value of each constant expression, in a function, a class or at
  module level (a power of ten, a string, the float type, a scaled name, an integer that SciPy
  takes as a setting), each number of mathematics by its function and by its count, and the
  roundoff of a float by its value. Fifteen numbers of five modules have fourteen new names in
  `numerics.py`, each with the value that it had. The guard of generality finds the name of a
  model, a scenario, an example, a fixture, a run or a family of the benchmark in each spelling
  (a part of a name, spaced, hyphenated, CamelCase), and no word of English that the package
  writes in its own sense; the help of the commands names `model.scn`, not an example of the
  repository, and the docstring of the savepoint gives no measured number. The touched tier
  compares with `main` by default. `docs/engine/owners.md` names the shared definitions of
  `MovingTransfers`, and the items of D1 to D7 say what their rules read. The answers are the
  same, bit for bit (D8).
- **Fixed: a setting that an occurrence wrote through a parameter that names a member had no
  effect.** In a stage of `cap = event(target: Site)`, started with `this.cap.start(a)`,
  `target.use.capacity = 5 L/h` wrote the value, and the flow went on at its request of 10 L/h, with
  no failure. `a.use.capacity = 5 L/h` took effect. The plan opens a capacity that the model leaves
  out where it resolves the path of a statement, before the run, and the set of the flow reads it
  from the start. A path from a parameter resolves only when the occurrence starts: the start opened
  the capacity in the flow, but not in the connection that the moment and the index of the settings
  read, gave it no value, and made no set read it, so its write changed no set. Now the start gives
  the capacity its value of no limit and its range, puts it in the connections, and makes the set of
  the flow or of the store again (`Run.opened`, `Plan._open_capacity`). For each setting that a
  statement writes (the capacity and the request of a flow, of a route, of a leg and of an endpoint,
  a formula of each, and the allocation of an endpoint), the run through the parameter records the
  levels and the rates of the run through the member, at each time. Each capacity was wrong before;
  the requests and the allocation were right. A run stopped after the stage resumes to the same
  record, also from its file in another process. Two forms are refused, as before, with their reasons
  now in [docs/language/events.md](docs/language/events.md#parameters): a formula that the statement
  installs must not read the parameter, and a formula that reads such a capacity has no value before
  the run. The quick set is the same (W14).
- **Fixed: a record lost the request of a flow of an occurrence that read a reduction of the
  occurrence.** `occurrence_owner` took the occurrence of a name up to the first dot after `#`. The
  name of a reduction, a where or an item of a where that an occurrence derives has its spelling
  after `|`, with dots in it: `yard.cap#0|sum(target.water.outflow.flows.request)` gave
  `yard.cap#0|sum(target`. The recorder holds a value of an occurrence from the start of its owner,
  and that owner never started: the request of a flow from SOURCE to SINK of the occurrence that read
  such a value was `Unavailable` ("Missing value") in the record while the occurrence ran, though the
  rate and the reader of the record were right. The occurrence is now that of the text before `|` and
  `@`, and `kept.owners` no longer cuts the name itself (one home). The other callers did not change
  an answer: the comparison scales of a record prefix hold only declared values, whose names have no
  `|`, and the floors set a name with `|` apart before they ask its occurrence. The quick set is the
  same (W14).
- **The tables of the values of a run change at its doors only, and a write outside them raises.**
  F1 put the writes of `env`, `frozen` and `changes` behind the doors of `Run`, and a rule of the
  syntax kept them there. The rule did not see a write through a copy or another name of the run, a
  tuple, an assignment expression, a loop, `dict.update`, `operator.setitem`, `setattr`, `vars`,
  `getattr`, or a function that is given the table. The savepoint of a commit
  (`moment._Savepoint.discard`) wrote through a loop and through a function that it gave
  `run.changes`. Two more tables had no door: the writes of the commits of a round to the stores of
  the sets (`written`), and the answers that the ways publish (`published`), which `Way.publish`,
  `Run.flow_left` and the restore wrote. Now the five tables are the run's own (`_env`, `_frozen`,
  `_changes`, `_written`, `_published`), and a reader gets a view of each (`MappingProxyType`; in
  `changes`, the times of a value are a tuple). A write through a view raises, whatever name the
  table has there. The doors are `put`, `freeze`, `_changed_now`, `write`, `settled`, `share`,
  `take_back`, `load_values` and `projected`. Each door stamps the name that takes a value, and
  `settled` now stamps each store that `written` held. `share` grows the version of the ways
  (`Ways.changed`): no kept read of a round gives a published answer of before. A commit that fails
  gets its values back through `Run.savepoint` and `Run.take_back`. The projection of a checkpoint
  (`saved.at_stop`) runs on a copy of the run that has a copy of each table and of the stamps
  (`Run.projected`), so it writes no table of the run that goes on. The rule of the syntax stays as
  a second check, and it now finds each of the forms above (`tests/architecture/test_state.py`). The
  answers, the checkpoints and the records are the same, bit for bit (F4).
- **A read of the rates of Sparse or Component evaluates the network one time for the reads of one
  time.** A moment reads one rate, the rates of the legs or the answers of a set at each read, and each
  read evaluated the settings and the network of the set again. The set now keeps the last answer,
  by the time, the state and the decision of its segment: the flags of the stores, the installed
  branches, the entries of the keyed reads, the sides of the region, and the rest and its α
  (`Sparse._read_values`). A read that takes it again counts as an evaluation and leaves what a read
  leaves (the instant, the notes of the sharing, a request below zero), and a new decision drops it.
  A set with no stores that follows another way evaluates at each read: what it reads of the other
  way can change with no change of its own key. The answers that a set publishes (`answers_at`) and
  the state that the books take (`commit_through`, also of MovingDeclared) read the kept state of
  the step (`MovingTransfers._dense`), and the kept amounts of the legs are read-only. In the test,
  three rounds of the reads of the rates of a set at one time evaluated its network 12 times: now 1;
  three reads of the rate of a set that follows the tanks evaluated the networks 9 times: now 4; the
  moment at 1 h of a stage that reads a level and a published rate evaluated the dense output at
  1 h 3 times (Sparse, Component) and 2 times (MovingDeclared): now 1. With
  `NAPKIN_VERIFY_FAST_PATHS=1` each read of the rates is made again and must give the kept answer,
  bit for bit. The answers and the checkpoints are the same, bit for bit. A declared solver whose
  problem moves still answers each read of a rate (`MovingDeclared._at`) and reads again what its
  problem reads of the run (`Former.same`); it forms and solves the problem one time (S7, S9). The
  texts of S1 and S4 that said more than the code did are corrected, and so is the comment of the
  checked switch, which said that the checked run is the run of the general paths (S11).
- **The last copies of the engine have one home, and a closed form of compartments holds at any
  size.** The walk of the layers of the switches and the cases of their contacts were written twice,
  in the sparse integrator and in a declared solver whose problem moves; they are one walk now
  (`MovingTransfers._switch_signs`, `_cases`), and each method gives its state, its field and what it
  does with a case (a rest, a repelling switch). Five smaller operations that those methods wrote
  twice have one definition there too: the books of a step (`_book`), the record of its pieces
  (`_record_pieces`), a level along the drift (`_drifted`), the words of a turn on the clock (`_turn`)
  and the line of a store on a curve (`linear`). A declared solver read the amounts of its legs from
  its state in two functions, in one spelling after S11; one reads them now
  (`MovingDeclared._transfer_amount`). The family wrote the steps of the restart of a line again; it
  calls them (`HeldLines._piece`, `_contact`, `_due`). The amount that a connection carried had three
  copies (`HeldLines._transferred`, with the row and the rate of a method: `_carried`). The
  arithmetic of a line had a copy in the motion of a search (`held.on_line`). Which boolean formula
  a name of a condition reads through was written four times (`plan.boolean_formula`). The restore
  of a checkpoint wrote again how a live run makes a kept solver and pairs a set with its instance
  (`Ways._new_solver`, `Ways._held_by`). Eight numbers that bound or scale a value were integers in
  functions: the degree to which the Gauss rule of a rate on the clock is exact (47, in two places),
  the points of that rule (24), the largest exact power (1024), the part of an allowance under which
  a series is a line (16), how far a point goes out along an open direction (1000), the shortest
  step of SciPy's Radau (10 spacings), and the points of two other rules of quadrature (5 and 64);
  each has a name in `numerics.py`, and the rule of the numbers judges an integer that bounds or
  scales a value. `floors.UNRESOLVED` took plain errors with a failure of the run, for a reason that
  no run showed: a plain error of the resolution of a definition is a defect of the engine, and it
  now leaves. A segment of Component took the exponential of its compartments only where it moved at
  most 100 stocks (`EXPONENTIAL_MOST_STORES`), a number measured on two shapes. No size of the system
  decides it now: the closed form is exact, and which way is faster depends on counts that the
  engine knows only after it makes the segment, and on the machine (docs/design/measurements.md).
  The rules of D8 and D9 find each copy in the spellings of their texts. The quick set is the same,
  bit for bit (0 of 28 cases). A program whose closed form moves more than 100 stocks takes it now,
  and its answers agree with those of the integration to the tolerance of the solver, not bit for
  bit (D9).
- **A way that has no step decides at one door, and a read decides nothing.** A sparse set that had
  no step decided the start of its next segment (its flags, its switches and its rests, the trace
  entries `rest` and `repel`) at the first place that asked for it: a read of a rate, of the drift
  of its stocks or of a level, the publication of a set that follows it, the next step, or the end
  of the run. So the place of the decision, and of its entries in the trace, changed with what the
  run read and where it stopped. In a moment that an event makes, the sample of a follower decided
  its supplier inside the publication, before the settling built the supplier again, and gave the
  entry a time of numpy. Now the set decides at one door (`Sparse.decide`): where it starts, where
  it makes its next step, in each settling of a moment after the cut of the arrival and before the
  sets that the round touched are built again (`Ways.decide`, `Moment.settle`), where a checkpoint
  between two moments makes the ways again (`saved.restore`), and where the run ends. A set that
  follows others asks them first. Where a set decides there, the version of the ways grows, so a
  kept read of a later round of the moment stays (`Triggers._read_once`). At a horizon that is no
  other moment the sets decide too, for the conditions that read them an instant after it, but the
  decision gives the trace no entry: the run ends there, and a run that goes on has no moment and
  no decision there (`Sparse._traced`). A read of a set (`rate_at`, `drift`, `answers_at`) reads the
  decision of the door; a read that finds none stops the run with an internal fault
  (`Sparse._decided`). In a moment that an event makes, the sets publish their answers after the
  first settling (`Ways.sample`), where each one decided. The time of each entry of the trace is a
  float (`Recorder.entry`). A read of a declared solver whose problem moves, at a trial state, no
  longer changes the requests of its problem, its last answer or the basis of its solver
  (`MovingDeclared._read`, `Ways.held_answer`, `Ways.answer_again`, `Solver.start_from`). The test
  of the predictions of F2 now takes its state after the next steps of the run and compares it after
  the predictions, also after an event that settles in its instance; it fails on the code before F2.
  The records change in the place of decision entries only: a decision of a moment is an entry of
  the first settling of the moment, and its time is a float. In the tests of the engine, 296 of
  20,247 records (of 203 tests) change, each only in the type of the time of entries of its trace.
  The quick set is the same bit for bit (F3).
- **A prediction is kept until what it read changes or what it found comes.** Each watched
  condition was predicted again at the end of every moment, also where nothing that it reads
  changed: a run of many ticks searched the contact of an unchanged condition once for each tick.
  The run now keeps each prediction (`Triggers.forecasts`) with what it read: the stamp of each name
  (`Run.stamps`) and the course of each instance of the ways (`Way.course`). An instance grows its
  course where what it gives for a time at or after its own can change: a step or a segment made,
  committed or cut, a decision of the start of a segment (at its door, `Sparse.decide`, once for
  each course, so a way that decides again in a restore keeps its course), a line that starts
  again, a set that leaves; a read, a restore, the rest of a step that a moment keeps and a trial
  that a way puts back change none, and `tests/architecture/test_courses.py` finds each function of
  a method that writes what a read of an instance reads and grows no course. The window of a search
  ends where what it reads can change whatever the moments before do (the next event of each way
  that it reads, the band of the next key time, the band of the horizon), not at the next moment.
  At the end of a moment a prediction is kept where nothing that it read changed, the plan changed
  no table (`RunPlan.changed_since`), no occurrence that owns a name that it read finished
  (`kept.owners`), and nothing that it found came: no root, change or band entry, the difference of
  each line is on the side of its band where it was, and each comparison of an assertion reads the
  sides of its band that it read. Where a search places a crossing depends on its origin and its
  window, so where a prediction, kept or made, gives a time up to the band of the next moment that
  the run knows, the search is made again from the moment in the window to that moment, and that
  one gives the run its contacts (`Triggers._of_the_moment`): each contact that the run acts on is
  placed as before, bit for bit. A checkpoint holds each kept prediction whole (a new part of the
  state, `predictions`, and the course of each instance), and a restore makes no prediction, so a
  resumed run keeps what the run that did not stop keeps; this keeps the whole prediction, not only
  the time from which it searched, as the plan said. With `NAPKIN_VERIFY_FAST_PATHS=1` each kept
  prediction is made again and must find the same, to within `numerics.KEPT_CONTACT`. In the test,
  2 searches of an unchanged condition for 5 and for 20 ticks (6 and 21 before), one for each step
  of the integrator on a curve (18 searches for 31 moments, 48 before), and a run stopped and
  resumed at each tick, in its process and in a fresh one, is the run straight through, bit for bit
  (`tests/engine/test_kept_predictions.py`). The records of tests/engine are the same, bit for bit
  (15851 records); a checkpoint holds the new fields. The reader of the registries of the ways
  (`tests/architecture/test_single_homes.py`, `_Holders._learn`) gave a parameter each kind that a
  call gave it, so two calls that gave one parameter two kinds made its passes go on without end
  (`Ways.note`, given an item of `set_of` and one of `result_of`): a parameter keeps its first kind
  now, as a name does (A1).
  This held only in part: each change of the plan of the run but a finish of an occurrence made
  each kept prediction again (`RunPlan.changed_since`), also where the change did not reach what
  the prediction read, and so did each formula that froze. On the guard family of `tools/bench` at
  size 40, the run kept none of its 1,681 predictions (A3). The course was of the whole instance:
  where one instance of the family or of the lines held the lines of several sets, a set that was
  made again, and an event of one set, made again the predictions that read only the other sets
  (A5).

- **A kept prediction is made again only where a change of the plan reaches what it read.** A1 keeps
  a prediction until what it read changes. But each change of the plan of the run other than a
  finish of an occurrence made every kept prediction again (`RunPlan.changed_since`): a start of an
  occurrence of any event, a change of the members of any collection, a definition of any value.
  Each formula that froze, in any occurrence, made every kept prediction again too (the count of
  `Run.frozen`). So a run whose moments start or finish occurrences kept no prediction: on the guard
  family of `tools/bench` at size 40, each moment starts and finishes one occurrence, and the run
  kept none of its 1,681 predictions, though each `t >= this.due` reads only the time and a
  constant. Four functions asked whether a change of the plan since a position can make a finding
  different, each in its own words (`Kept.follow`, `Former._unchanged`, the `serves` of the former
  and `Triggers._unchanged`). Now one rule says what a change reaches, from what a finding read
  (`kept.reached`): a change of the members of a collection reaches the findings that consulted it;
  a definition of a value, the findings that read its name; a finish of an occurrence, where its
  formulas freeze, the findings that read a name that it owns; the scales that a run evaluated, the
  findings that read their names; a restore, every finding. A setting that an occurrence opens, an
  endpoint declared late, an allocation and a store that starts to move reach the findings that
  read their tables whole; what they change of the ways, the course of each instance and the
  registry of the sets say. `kept.holds` and `kept.Since` ask the rule from a position, and
  `Kept.follow` drops by it. A kept prediction keeps what it read of the plan
  (`Triggers._consulted`): each name that its condition reads through its formulas, its dynamic
  reads and the fields of the rates (`Plan.inputs_now`), each name that these are under, each
  occurrence that owns one of them, and each collection whose members it consulted
  (`RunPlan.consulting`). The last problem of a declared solver asks the same rule where it serves
  again and where a new set takes it (`_Formed.serves`, `Former._unchanged`); it reads the
  definitions, the allocations, the settings that open and the endpoints declared late whole, as
  before. A read of a round reads each table of the plan whole, as before. `RunPlan.changed_since`
  is gone, and `tests/architecture/test_structure.py` fails where a module other than `kept.py`
  reads the changes of the plan but to keep a position. In the test
  (`tests/engine/test_changes_of_the_plan.py`), a condition on the time is searched one time for 6
  and for 18 moments that start and finish occurrences (8 and 20 times before); a count of the
  occurrences of an event, where one starts; a sum of their formulas, where one starts and where
  one finishes; for each kind of change, the prediction that reads what it changed is made again
  and the others are kept; and the problem of a solver holds through the changes that it does not
  read. On the guard family at size 40 the run keeps 1,561 of its 1,681 predictions and searches 900
  times (1,681 before); the other searches are searches of the moment (`Triggers._of_the_moment`).
  On juneau it keeps 2,044 of 2,248 predictions (223 before) and searches 1,091 times (2,909
  before); on washington_dc it keeps 65,534 of 66,376 (1,883 before). The records of tests/engine
  are the same, bit for bit (15,922 records); 55 checkpoints differ only in the kept predictions
  that they hold. The quick set and the timing set are the same, bit for bit (A3).
  This held only in part: in `opened`, the prediction on a store that the change does not touch was
  made again too (the test said so), because one instance of the family held its set and the set
  that was made again, and the course was of the whole instance (A5).

- **Fixed: a comparison that a moment read within its band made a moment at its root on a curve, and
  none where it left its band on a line; a time at the end of the window of a moment was both in it
  and apart from it.** A search places the crossing of a comparison where the difference of its sides
  is within the band of what they read (`locate.first_change`), which can be a rounding before the
  root of that difference, and a stage near a crossing reads the difference within its band too. The
  moment there fires the trigger. On a curve (the sparse integrator, a moving solver) the prediction
  made at its end found the root of the difference again after it and made a moment there at which
  nothing was due: `near(5)` (a tank that fills at 2 L/h, a trigger on
  `water >= 0.999999995 L + t * 1 L/h`, five ticks and a clock at 1 h) had moments at
  0.9999999950000018 h and 0.999999995000002 h, and a stock read half a band from 1 L at a stage
  moving at 0.02 L/h had a moment 2.5e-8 h after the stage. On a line (Family, Lines, Component,
  Declared) a comparison within its band gave no contact in its window, also where its difference
  left its band at an edge at which its answer changes: a trigger on `x >= 1 L or y >= 1 L`, with x
  falling at 0.0005 L/h through 1 L at 1 h, did not rearm where x left its band and lost its fire at
  2 h, where y reached 1 L. Now lines and curves have one rule (`Triggers._banded`): a comparison that
  the rounds of a moment read within its band gives no new contact until its difference leaves its
  band; where its answer changes there (below for `>=`, above for `<=`, either side for `==`), that
  exit is its contact, else the next contact is searched from there. The window of a moment at t
  holds the times from t − `crossing` to t + `crossing`, both ends included (`Clock.reach`), and the
  first time that the run tells apart from t is the first float time past it (`Clock.apart`). Before,
  a band exit 1.5e-9 h after a stage at 1 h was read at 1.00000001 h as a moment of its own, while a
  stage at 1.00000001 h was due at 1 h in the same run. No tolerance is added and `crossing` is the
  same. `tests/engine/test_moments_apart.py` checks each comparison on six methods, the two
  comparisons, the edge of the window, and that no two moments of a run are within the crossing
  tolerance but by a documented rule. 60 of the 15969 records of tests/engine change: 29 lose the
  empty moment, 22 gain a moment where a line leaves its band and its answer changes (the trace is
  the same), and 9 read a band exit one float time later, past the window of the moment. The quick
  set is the same bit for bit. Of the timing set, one case changes, washington_dc: the first moment
  after a fire at 195.1433821990084 h is one float time later (2.84e-14 h), at `Clock.apart` of the
  edge of that fire's window. After it the trace is the same bit for bit (2,057 entries), and 39 of
  2,339 histories cut their smooth pieces at other ends of the solver's steps, which start one float
  later: the same number of pieces, values within 0.00138 of values near 2e5 (7e-9 relative) (W17).

- **A change of one set of an instance of the ways keeps the predictions on the other sets.** One
  instance of the ways can hold the lines of several sets: the family and the lines run the sets of
  one level that a build makes in one instance (`Way.gathers`). A1 kept the course of the whole
  instance (`Way.course`), and the window of a kept prediction ended at the next event of the
  instance. So a set that was made again, and an event of one set, made again each prediction that
  read only another set of the instance: in `opened` of `tests/engine/test_changes_of_the_plan.py`
  the prediction on `yard.b` was made again where the set of `site` was made again (A3), and on the
  family `instances` of `tools/bench` at size 40, each tank that empties made again the prediction
  on each tank that had not (780 of 2,280 predictions). Now the course is of each set of the
  instance (`Way.course`, by the id of the set, read by `Way.course_of`), and one function grows it
  (`Way.next_course`): with no set named, each set of the instance (a method with one set, and the
  sets of the sparse integrator, which integrate together, move at each step and are made again
  together); the family names the set of each row that a change makes again (`Family.retire`,
  `step`, `snap`), and the lines the sets of the stores whose parts a change solves again, with each
  set that has a store that left a bound, whose part the next event of the lines, of any set, solves
  again (`Lines._reached`, `Lines.stale`). The window of a kept prediction ends at the next event
  that can change what a read of each set that it reads gives (`Way.peek_of`: the due event of the
  row, of the lines of the set, or of the lines where a store of the set left a bound); the window of
  the search of the moment is that of the instance, as before (`Triggers._window`). One reader gives
  a prediction the course of each set that it reads and compares it (`Ways.course`). A checkpoint
  holds the course of each set. In the test (`tests/engine/test_sets_of_one_instance.py`), on the
  family and on the lines, for a set made again by a stage, by a moment and at an event that settles
  in its instance, the prediction on the other set is searched one time (two times before), also in
  a run resumed from a checkpoint; a prediction on a set whose flow reads the set that changed is
  made again; on the sparse integrator the two sets change together; and each program is the run
  that makes each prediction at each moment bit for bit, also in the checked run. On the family
  `instances` at size 40 the run keeps 2,160 predictions (1,380 before) and searches 279 times (1,059
  before). On heat_wave none of the 197 predictions that a course made again came from this sharing:
  each read a set that was made again; heat_wave, juneau, washington_dc and the prototype at 1 year
  keep and search as before. The records of tests/engine are the same, bit for bit (16,582 records);
  2,955 checkpoints differ only in the course of each instance (`8` before, `{0: 8}` after) and in
  the kept predictions that they hold. The quick set and the timing set are the same, bit for bit,
  but for the course in the checkpoints of two cases of the quick set (A5).
  This held only in part: a change of the lines, of any set, grew the course of each set that had a
  store that left a bound, and the window of a prediction on such a set ended at the next event of
  the lines, although the solve of its part at that event gives it the line that it has. So where
  each store left its bound, each prediction on a store of the lines was made again at each moment
  (A6).

- **A prediction whose contact cannot be the next moment is not searched again from now.** At the
  end of each moment, a prediction that gives a time up to the band of the next moment that the run
  knows is searched again from now, in the window to that moment, so that each contact that the run
  acts on is placed by the search from the moment before it (`Triggers._of_the_moment`, A1). But the
  next moment that the run knows is the next clock, key time, stage or horizon, not the next moment.
  With no clock it is the horizon, and each prediction whose contact was still to come was searched
  again at each moment: n conditions whose contacts come one after the other made a number of
  searches that grew as n squared. On the guard family of `tools/bench` at size 40, 780 of the 900
  searches were these: each `t >= this.due` was searched again at each moment until its own. Now a
  prediction whose comparisons are lines with exact roots, none that the rounds of a moment read
  within its band, each with the window of the search from now (`Triggers._exactly`,
  `_Atom.exact`), is searched from now only where its contact can be the next moment: where it gives
  a time up to the band of the earliest contact that the run holds after the searches from now
  (`Triggers._later`). A root of the time is -b/a of the difference a t + b in exact arithmetic, and
  a root of a store on its line is a function of the line, which the course of its set holds:
  neither reads now. The run compares the end of the window of each comparison with the end of the
  window of the search from now: a kept window ends at the next event of the set (`Way.peek_of`,
  A5), and the search from now at the next event of the instance. So the search from now gives what
  the prediction gives, bit for bit (triggers.py, "A prediction of exact roots"), and the contact
  that each moment acts on is the contact that the search from the moment before it places, in the
  window that the run used before. The checked run makes the search from now of each prediction
  that the run does not search again and compares it, bit for bit. Two searches of a curve can place
  one crossing more than the time tolerance apart: in a probe of a shallow crossing, 2.2 times the
  tolerance at W17 and 5.4 times before it. No tolerance of the engine bounds that distance, so a
  prediction with a curve is searched from now as before. In the test
  (`tests/engine/test_searches_of_the_moment.py`), each of n conditions on the time is searched at
  most 4 times for 8 and for 24 conditions, on each method (9 and 25 times before); each condition
  on a store on its line (the family, the component, a declared solver) is searched from now at most
  once (7 and 23 times before); on the sparse integrator, on a curve, the search of the moment stays,
  and the test expects that failure. On the guard family at size 40 the run searches 159 times (900
  before), 39 of them from now (780 before); on heat_wave 2,839 times (2,881 before). The records of
  tests/engine are the same, bit for bit (16,740 records); 491 checkpoints differ only in the mark
  `exact` of the kept predictions that they hold. The quick set and the timing set are the same, bit
  for bit (A4).
  This held only in part: the run searched from now only a prediction whose found time was in the
  band of the earliest contact, but a search from now can place the entry into a band before the
  time that the prediction found, by up to the rounding of the read over the slope of the
  difference. Where that slope is small, a contact found after the band of the next moment was not
  searched from now in the window to that moment, which places the entry in its band: the run did
  not act on the entry at that moment, and the run that makes each prediction at each moment did.
  Two searches of a curve have a bound too: the walk gives it with each change that it places. The
  proof is now in triggers.py, "A prediction that need not be searched from now" (A7).

- **A store of the lines that left a bound keeps the predictions on its set.** On the lines, a store
  that a moment leaves flagged on a bound while its net rate moves it off has left the bound: the
  next moment of the lines, of any set, solves its part again from where it is then (`Lines.stale`).
  A5 grew the course of each set that had such a store at each change of the lines, and the window
  of a prediction on such a set ended at the next event of the lines (`Lines._reached`,
  `Lines.peek_of`). So where each store left its bound, each prediction on a store of the lines was
  made again at each moment: in `tests/engine/test_searches_of_the_moment.py`, with n tanks that
  left their bound 0 L and no clock, a condition was searched 9 times for 8 tanks and 25 times for
  24 (51 and 347 searches in all). But that solve gives the part the values that it has: the flag of
  a store that left a bound gives no value of its part another number (on the closed form of groups,
  the outflows of a store at its lower bound carry their requests within their capacities, as those
  of a free store do, `sharing.downstream`, `sharing.water`; on the general path, a store that
  couples its connections is free at once, `network.Instant.settle`, so the flag of one that left a
  bound is in no point of its part). Now a moment of the lines grows the course of the sets whose
  lines it started again, ended or put on a bound, and of the sets of the flows whose values or
  rates it changed, as the solve gives them (`Lines._moved`, `_reached`), and the window of a
  prediction ends at the next event of the lines of its set (`Lines.peek_of`). A solve that changed
  a line all the same would grow the course of its set at that moment, which the run meets before
  any time after it. In the test, a condition on a store of the lines is searched at most 4 times
  for 8 and for 24 tanks (30 and 94 searches in all), as on the family, the component and a declared
  solver; where the part of a store that left its bound is solved again at an event of another store
  of its set, which changes its line, its prediction is made again; and each program is the run that
  makes each prediction at each moment bit for bit, also in the checked run. In
  `tests/engine/test_sets_of_one_instance.py`, a store of the lines that left a bound keeps the
  prediction on its set through a moment and an event of another set (one search; two before). A
  moving declared solver still makes each prediction on a store again at each moment: each moment
  ends its segment and integrates a new one from there (`MovingDeclared.cut`, `make_next`), and the
  new curve gives other values after the moment (by 4.4e-16 L to 1.8e-15 L in a probe), so a kept
  prediction would not be the prediction that the run makes there; the test expects that failure. No
  family of `tools.bench` uses the lines or a declared solver; heat_wave, juneau and washington_dc
  search and keep as before. The records of tests/engine are the same, bit for bit (16,762
  records); of 3,123 checkpoints one differs, only in the course of one set of the lines (`2` before,
  `1` after). The quick set and the timing set are the same, bit for bit (A6). Since A8,
  a moving declared solver keeps the rest of its segment through a moment that does not touch it,
  and makes a prediction again only where its segment ends.

- **Fixed: a band entry was a contact of a curve and not of a line, and a trigger rearmed at a fixed
  time after a fire.** docs/language/numerics.md says that a trigger's condition changes where the
  difference of its sides enters or leaves its band: `x >= 5 L` holds from 5 L less the band. A line
  (Family, Lines, Component, Declared) fired at its root, or at a stage that read it within its band;
  a curve (the sparse integrator, a moving solver) fired at its band entry only where the window of a
  search ended between the entry and its root, else at its root too. With the stages of two clocks in
  the band of a stock that passes 1 L at 0.0002 L/h, `>=` fired at the first stage on a line and at
  1 h − 4.9992e-6 h on the sparse integrator. A trigger with no reset rearmed where its condition was
  false 1e-6 h after a fire (`JUST_AFTER`), which can be past the far edge of a band: `==` with two
  stages in the band of a stock at 0.02 L/h fired at both stages on a line, and three times on a
  curve. Now the contact of a comparison has one rule for a line and a curve (`Triggers._entry`):
  where its difference enters its band, at an edge at which its answer changes, more than the
  crossing tolerance before its root, that entry is the contact, and the stock keeps its level there
  (the owner's ruling, docs/design/decisions.md, change 46, which amends change 37); else the root is
  the contact, and the stock is put on the threshold. The entry of a line whose root is exact (a
  comparison of the time, or of one store on its line against what holds) comes from the line in
  exact arithmetic (`Triggers._line_entry`), so A4's prediction of exact roots still gives what a
  search from now gives, bit for bit; another line and a curve place the entry to the crossing
  tolerance. A trigger with no reset rearms where the rounds of a moment read its condition false.
  `JUST_AFTER` goes: a near-tie reads its sides now and at the first time that the run tells apart
  from now (`Clock.apart`). The time has its band as every value: `t >= 24 h` fires at
  23.999999976 h, and a quarterly review with `reset after` fires 2.19e-6 h before the end of each
  quarter. The reference interpreter (`tests/reference`) follows the same rules.
  `tests/engine/test_band_entries.py` checks 9 conditions, rising and falling, at four rates, alone
  and with stages in the band, on six methods (1764 tests; 804 fail on the base). Of the 17,179
  records of tests/engine, 408 change: 356 fire where a slow comparison enters its band, 8 lose a
  second fire in one band, 2 gain a near-tie, and 42 are of test programs that changed. 17 of the 28
  cases of the quick set and 6 of the 7 cases of the timing set change, each where a slow comparison
  enters its band (W18).

- **A moving declared solver keeps the rest of its segment through a moment that does not touch it.**
  The solver ended its segment at each moment, also at a moment that changed nothing that it reads,
  and integrated a new curve from there (`MovingDeclared.cut`, `make_next`). The new curve gives other
  values after the moment, in their last digits (by up to 4.5e-10 L in tests/engine, 9.0e-11 of the
  store), so the course of its set grew at each moment, and each prediction on its stores was made
  again there. In tests/engine, 5,313 of the 9,604 cuts inside a segment, in 70 tests, came at a
  moment that changed nothing that the solver reads. Now one rule says, for the sparse integrator and
  the moving declared solver, whether a moment leaves the next step or segment of a way as it is
  (`MovingTransfers.outlasts`): the step or the segment goes on past the band of the moment, and no
  contact of the way is due in that band. A moment that changes what the solver reads builds its set
  again, as before (`Moment._region`). The solver keeps the rest of such a segment: the moment books
  and records it through its time before its stages, as before, because its record solves its problem
  again and a stage can write what the problem reads; the stores stand at their levels on the segment;
  and the next booking, the next record and the next read of the legs start at the moment. A
  checkpoint holds the rest of a kept segment as plain data (`MovingDeclared.kept`). The rule, the
  plain data of a step of Radau and of its events, and the last amounts of the legs that a read made
  have one definition, which the sparse integrator shares (`MovingTransfers.outlasts`, `_output_data`,
  `_event_data`, `_amounts`). In `tests/engine/test_kept_segments.py`, a pond beside a tank, each with
  its own solver: where the alarms of the tank touch nothing of the pond, the pond integrates one
  segment and makes its prediction one time; where an alarm writes the valve of the pond, its segment
  ends there; and a stop at an alarm resumes, in place and from its checkpoint, to the record of the
  run that did not stop, bit for bit. In `tests/engine/test_searches_of_the_moment.py` the run makes
  23 and 71 predictions for 8 and 24 tanks, at most 3 of one condition (72 and 600, at most 9 and 25,
  before), and integrates 16 and 48 segments (72 and 600), with 968 and 4,259 evaluations of the rates
  (1,969 and 23,392). The stores of the solver move on curves, so a kept prediction is searched again
  from now at each moment (`Triggers._of_the_moment`), and a condition is still searched up to 9 and
  25 times: the two tests of these searches expect that failure, as on the sparse integrator. Of the
  20,311 records of tests/engine that both sides make, 35 change, each within the tolerance of the
  solver: the levels by 9.0e-10 L at most (1.8e-10 of the store), the fires and the solves by 3.8e-10
  h at most, but one fire that moves 1e-8 h from its band entry to its root, which is its contact (an
  entry 10 × 1e-9 h before a root at 10 h is not more than the crossing tolerance before it). Each of
  the 225 checkpoints of the solver holds the new field; 4 differ also in the course of the set, the
  evaluations and the kept predictions. No case of the quick set or the timing set uses the solver,
  and both are the same, bit for bit (A8).
  Two searches of a curve now have one bound: a kept prediction on these stores is searched from
  now only where that bound can be in the band of the earliest contact. The run makes 7 and 23
  searches of the moment for 8 and 24 tanks (28 and 276 before), at most 1 of one condition, and the
  two tests of these searches pass on the solver (A7).

- **Two searches of one change have one bound, and a prediction on a curve is searched from now only
  where its contact can be the next moment.** A search places a change where its read of the
  difference of a comparison passes an edge. Where the difference is read within the rounding of its
  values, the read does not tell its sign, and a search from another origin, or with another window,
  places the change elsewhere: before the time that this one found by up to the rounding of the read
  over the slope of the difference, which the crossing tolerance does not bound. The run searched a
  kept prediction from now only where the time that it found was in the band of the next moment that
  the run knows (A1) or of the earliest contact (A4). So where the slope is small, a contact found a
  few tolerances past that band was kept, where a search in the window to that moment places the
  entry into the band in it: the run did not act on the entry at that moment, and the run that makes
  each prediction at each moment did. In the probe, a store that fills at 3.3 L/h against a line of
  the time that rises at 3.299999998 L/h (one rounding of a side is the change of the difference
  over 22 tolerances), with a clock stage at 1.000000355 h, fired at 1.0000003881 h for 1.0000004712
  h, on the sparse integrator; the checked run saw nothing. For the same reason A4 searched each
  curve from now at each moment. Now one bound has one home (`locate.spread`): the tolerance of a
  placement and the roundoff of the read over the slope of the difference, unbounded where the slope
  is not above zero. The certified walk gives it for each edge with each change that it places, and
  for each piece that comes toward an edge or moves away from it, from its own bound of each read on
  each piece (`locate.first_change`, `early`; the proof is in locate.py, "Two searches of one
  change"). A physical root can also be where the read is within the band of its operands: its bound
  takes that band on its piece, and each piece that the walk passed before it must keep each read
  farther from the edge than that band, or bounds the root to its start. A store that a step empties
  within its roundoff (`settles`) has the bound of the roundoff of another search over the rate of
  the difference toward zero, which the walk bounds by the size of the terms of each piece and what
  it can grow (`dense.Motion.grows`). A search that is no walk and a root search that states no
  tolerance bound nothing. The search of the entry of a comparison into its band ends where the
  window of its root begins, so its bound is no later than there (`Triggers._entry`). A line gives
  the range in which a search from now finds the secant of its reads (`Triggers._line_read`,
  `_root_range`, `numerics.LINE_ROOT_ROUNDOFF`), and where its root is exact, the earliest time at
  which the run can read it within its band (`Triggers._entry_bound`). Each prediction keeps these
  bounds (`_Atom.early`, `_Atom.width`, `_Atom.stretch`; this held only in part: a prediction that
  the run cannot keep made them too, S12), and `Triggers._due` takes them, not the
  time that the prediction found: for the kept predictions, and in `Triggers._later`, which now
  holds each prediction of lines and curves with the window of the search from now, so that a curve
  too is searched from now only where its contact can be the next moment. The checked run makes the
  search from now of each prediction that the run keeps or does not search again and compares what
  the two give up to the band of the next moment or of the earliest contact, bit for bit, and each
  kept prediction made again must place each change at or after the bound of the kept one. In the
  test (`tests/engine/test_two_searches_of_one_change.py`), the store against the line of the time
  and against a second store, with the clock stage at 45 places about the contact, is the run that
  makes each prediction at each moment on each method, bit for bit, and so is the checked run (on
  the base, 11 of the 12 differed at 3 to 5 of the 45 places, and the checked run stopped at none);
  with a bound of no width, the checked run stops. Two surfaces of the walk alone pin the band of
  the operands and the settle: each search from a later start, in a window that ends no later,
  places its root (also within the band, before the piece of the root of the walk) or its settle at
  or after the bound of the walk. On the sparse integrator and on the moving declared solver, whose
  stores move on curves, each condition of `tests/engine/test_searches_of_the_moment.py` on a store
  is searched from now as many times for 8 as for 24 conditions (at most 6 and 12 before on the
  sparse integrator, 7 and 23 on the moving declared solver; 1 now), and on the moving declared
  solver it is made again and searched, in all, as many times (9 and 25 before, 4 now): the tests
  expected these failures. On the store programs of A4 the moving declared solver makes 7 and 23
  searches of the moment for 8 and 24 tanks, not 28 and 276, and the sparse integrator 6 and 21, not
  21 and 123. On washington_dc the run makes 37 searches of the moment, not 36, juneau 18, not 16,
  and heat_wave 20, not 19, and the CPU time is the CPU time of the base within the spread of the
  runs (the best of 12: washington_dc 13.09 s against 12.19 s, heat_wave 5.60 s against 5.58 s,
  juneau 2.20 s against 2.37 s). The records of tests/engine are the same, bit for bit (20,341
  records); 818 checkpoints of 26 files differ only in the fields `early`, `width` and `stretch` of
  the kept predictions that they hold. The quick set and the timing set are the same, bit for bit
  (A7).

- **Fixed: a group of directed flows gave a request that is no claim nothing, and the checked run of
  local sharing compared by the size of the answers only.** A request at or below the claim floor,
  the smallest normal float, is no claim of the selection order (`network.is_claim`), but rule E
  gives its connection up to its request, and so does the general path. The pair and a leg in a
  group sent a part with such a request to the general path; a group of directed flows, and the
  groups downstream of the stores of Lines, left it out of their tiers and gave it nothing. So one
  rule gave two answers by the shape of the part. Now one test sends each part with such a request to
  the general path (`sharing._unclaimed`). With `NAPKIN_VERIFY_FAST_PATHS=1`, local sharing finds the
  answer of each fast path again by the general path. It compared within `SHARING_AGREE` of the
  largest answer only, which is zero where each answer is zero or subnormal. So the checked run
  stopped 8 seeds of `tests/engine/test_sharing_plan.py`, where the groups gave 0 and rule E the least
  subnormal: 7 for a request that is no claim, 1 where the water filling divided a subnormal supply
  into zero. Now each part is compared within its band (`sharing._band`): `SHARING_AGREE` of the
  largest finite number that its values are made of (the requests, the capacities and the extra
  requests of its connections, and the capacities and the requests of the endpoints that they meet)
  or that they are, and the roundoff of the products and quotients that underflow. In the standard
  model of floats, such an operation is off by half the least subnormal at most
  (`numerics.UNDERFLOW_ROUNDOFF`), so the two answers differ by the least subnormal for each
  connection of the part, over the request of its leg for a served fraction. Each part of an `Alone`,
  a `Downstream` and a `Single` is checked on its own. In `tests/engine/test_bound_release.py`, the
  general path is a wrapper that gives each served fraction short by 1e-6. It also shortened the rate
  of `tick`, a directed flow that nothing couples, which the checked run gives to the general path:
  so the checked run stopped its two cases. The wrapper now shortens the flows with legs only. A fast
  path that is wrong by a part in a million still stops the checked run
  (`tests/engine/test_checked_sharing.py`). No record of tests/engine and no case of the quick set or
  of the timing set changes, bit for bit. In the checked run, no test of tests/engine stops with the
  fault of local sharing (W20).

- The tests of the examples and the scenarios, and their pages, follow the band rule of W18. 46
  tests of the everyday tier failed from W18 on. Each read an exact time or an exact zero that the
  band moves: `t >= 72 h` holds from 71.999999928 h, and a stage of work ends where its queue enters
  the band of 0 and keeps that band, 1e-6 work_h, where the event that ends the stage stops the work
  (since change 47, a queue that the work still drains there meets 0 at its root: W25). The tests now
  take each time and each level from the rule, with the documented settings
  (`tests/comparison_bands.py`: `band`, `change`, `clock`, and `changes_between`, which moves there
  from `tests/engine/band_timing.py`), and keep exact each
  order, count and balance that the band does not touch. The band breaks one tie: in
  `examples/incident_response_tempo`, `recovery_linked` with 2 h of work admits three attempts, not
  two, because its third attempt arrives at 9 h less 2.4e-8 h, before containment holds at 9 h less
  6e-9 h. Two pages change in their sixth figure, on a rounding tie: the deficit of
  `iv_fluid_shortage` (22193.75 L before, 22193.749978 L now) and the emergency water deficit of the
  Clayton variant of `water_controls_wipe` (0.01243225 Mgal, to the last bits of the float). In
  `near_ideal_persistent` of `iv_fluid_shortage`, the first fluid arrives 1.024e-6 h before the
  reserve for other care enters its band, so the reserve does not run out, and its two evidence
  items leave the page. The READMEs of the reservoir, the incident example and `iv_fluid_shortage`,
  and the transcript of `napkin play` in `docs/cli.md`, give the times of the band. No answer of the
  engine changes, and the quick set is the same bit for bit (W21).

- **A prediction and a read of a round do only the work that the run uses, and the entry of a line
  into its band is found in ratios of integers.** On the family `events` of `tools/bench` (a clock
  rings n times, and each ring sets the time of the next), the least CPU time of 10 warm runs at
  size 40 grew from 0.0324 s at the end of track S (a81c832) to 0.0551 s (efcd348). The ring comes
  true at the next moment, so the run makes its prediction again there and keeps none. But at each
  moment the run made, for that prediction, its stamps and what it read of the plan
  (`Triggers._consulted`, A1 and A3), the bound of its line and of the entry into its band
  (`_line_read`, `_entry_bound`, A7), the check at the next moment of whether it holds
  (`_unchanged`), and the test and the search from now of a prediction that is due (`_due`,
  `_of_the_moment`, `_later`, A1 and A4). The run used none of this work. Now a prediction made now
  whose window of each comparison is the window of the search from now is that search
  (`Triggers._searched`). A prediction makes its bound, its stamps and what it read of the plan only
  where the run can keep it (`_Forecast.keeps`): where no contact that the run holds, no event of
  the ways and no moment that the run knows comes before what it found (`Triggers._settled`), or,
  for a prediction that reads nothing of the ways, where the next moment does not reach it
  (`Triggers.begin`). The walk gives each step of its bound as a step to do later, which does not
  change where it places a change (`locate.first_change`, `later`), and the prediction does the
  steps only where the run can keep it (`Triggers._bound_now`, `_complete`). A checkpoint holds only
  the predictions that hold their keys. Each read of a round made a key for a later round of the
  moment: the stamp of each name that it read (`Triggers._read_once`, A2). On `events` at size 40
  the run made 203 keys (4.83 a moment), and no later round used one. Now a read keeps the names
  that it read and the count of the stamps then (`Run.stamped`), and a later round finds from these
  whether the read holds (`Triggers._holds_yet`): a name with a stamp past that count was stamped
  since. The exact arithmetic of the entry of a line into its band (W18, `Triggers._line_entry`) was
  6.5 % of the CPU time of `events` at size 40: it evaluated the sides of the line again, and it
  found the entry in fractions from all five lines of the band. Now the entry takes what the root
  read of the sides (`Triggers._exact_root`), and exact ratios of integers give its float from the
  five lines (`triggers._band_entry`), as fractions do; the checked run finds it in fractions too,
  and stops with an internal fault where the two differ. That arithmetic is now 2.4 % of `events`.
  Floats with a proven bound of their error decided none of the 325 entries of the timing set and of
  the families, and cost more than they saved, so they do not decide it. In the test
  (`tests/engine/test_work_of_the_predictions.py`), a clock that rings each hour and a tank that an
  event empties at 2 L make no key, no bound and no test of a search that is due, on each method
  (for 8 rings, on the base: 9 keys, 18 bounds of a line, 17 tests of a search that is due and 8
  checks of a prediction that the run does not keep; the tank on the sparse integrator: 67 keys and
  152 steps of the bound of a walk). Two clocks that ring each 1 h and each 0.73 h keep the 17
  predictions that they kept before, each with its keys and its bound (37 keys before, 17 now); each
  program is the run that makes each prediction at each moment, and the checked run, bit for bit.
  The reads of a round of the clock make no key (43 for 8 rings before), and a later round takes
  each of the 19 reads of the two clocks that hold, with no key (120 before). In
  `tests/engine/test_band_entries.py`, 4,000 drawn entries of the time and of a store on its line
  are the entry in fractions, and a checked run stops where the entry in ratios is one float later.
  The guard family keeps each read that a later round took (111 at size 10, 1,641 at size 40). On
  `events` the CPU time is 0.78 of the base at size 40 and 0.85 at size 10, on the guard families
  0.93 to 0.96, and on `formulas` and `stiff` the same within the spread of the runs. The records of
  tests/engine are the same, bit for bit (0 of 21,984 records change); 469 checkpoints of 15 files
  differ only in the kept predictions: they hold 608 fewer, and each of the 115 that they hold is
  the one of the base, bit for bit. The quick set and the timing set are the same, bit for bit
  (S12).

- The deep tests (`-m deep`) follow the band rule of W18. 29 deep tests failed from W18 on: each
  passes at 05bdea4 and at 6d20490, and fails at b91c468. 17 read an exact time or an exact zero
  that the band moves: a clock holds f × D before D (`since(x) >= 24 h` from 24 h less 2.4e-8 h),
  and a queue or a reserve ends where it enters the band of 0 and keeps that band (since change 47,
  only where a stage stops it there; a queue that the work still drains meets 0 at its root: W25,
  for `clearance_inspections` of `heat_wave_blackout`). One reads a sum
  of floats that change 37 closes with a residue: `crews.rework_done` is 2.9999999999999964 h in
  `fixed_inspections` of `heat_wave_blackout`, and the residue of the queue, -3.55e-15 h, balances
  the books. 11 compare the run with a reference that did not have the band. The tests now take
  each time and level from the rule with `tests/comparison_bands.py`, and keep exact each order,
  count and balance that the band does not touch. The oracle of `tests/reference`
  resolved a watched comparison at its root at once: a trigger with no reset was not ready again at
  the exit from the band, and fired later or less often in 4 programs of
  `tests/engine/test_occurrences.py` (seed 1008: at 4 h, not 1 h; seeds 696 and 1882: 3 starts, not
  7). Where the difference moves to a side at which the answer changes, the
  oracle now keeps the answer within the band up to the exit on that side, as the engine does
  (`Ev.order`), and a trigger is ready again there (`Run._stops`). The oracle also read a condition
  in a rate as tied at a moment inside its band, off its root, and so moved the change of the switch
  to the exit from the band. It now keeps the side that the step before held, and the switch changes
  at its root: the side from which the state comes, then the side to which it crossed (change 38;
  `Ev.kept_side`). `tests/reference/test_switch_band.py` pins it. The ledger of `heat_wave_blackout`
  (`tests/outage.py`) now times its clocks by the band rule, and a hold or a work order that comes
  where the switching work left is in its band adds no work, as the model's stage says.
  `tests/comparison_bands.py` reads the settings as the decimals that write them: a change whose band
  lasts the crossing tolerance, `t >= 10 h`, is at 10 h, as docs/language/numerics.md says (W21 put
  it 1e-8 h early). `scenarios/heat_wave_blackout/MIGRATION.md` and
  `scenarios/iv_fluid_shortage/README.md` give the band. No answer of the engine changes (W22).

- **Fixed: a moment inside the band of a switch or of a bound gave another answer where it built the
  set again or started a segment.** A switch at which a rate steps (a comparison, a membership, a key
  of a keyed read, the order of two keys) changes at its root, and the step before keeps its side up to
  there (change 38, the band rule). Where a moment came inside its band, off its root, and its stages
  wrote nothing that the set reads, the step went on with that side. Where a stage wrote a value that
  the set reads, even the value that was there, the moment built the set again, and the new segment
  read the switch as tied up to the exit from the band, past the root too. In the probe of W22 the
  engine differed from the oracle by 5e-7 to 2e-6 L in 12 of 16 cases. A stock that moved toward its
  bound inside the band of the bound had the same defect: where a moment built its set again or started
  a segment of its way (a stage that writes what the set reads, the contact of a trigger, the start or
  the end of an occurrence), the way held the stock inside the band, off its bound, at its level to the
  end of the run; where the moment did neither, the stock went on and met the bound at its root. Now a
  switch keeps the side that the step before held only where the step after continues the motion of
  the step before: its difference at the moment is the one at the end of that step, and it still moves
  toward the same side at a rate that is not at rest (the rates of its two sides outside their
  comparison band). A stock against its bound follows the same rule: where its level at the moment is
  the one at the end of the step before, and its net rate with it free still moves it toward the bound
  at a rate outside the comparison band of its rates, it stays free and meets the bound at its root, on
  every method, with and without a set built again. The run keeps these sides and stocks where it
  arrives at a moment or at the event of a set (`Run.hold_sides`, `Run.hold_approaches`), every method
  that decides a switch or the flags of its stocks at that time reads them (`MovingTransfers._switch_signs`
  and `_kept`, `Region.rank_members`, `surfaces.departing`, `surfaces.motion`; `surfaces.held_flags`,
  `Lines._stops`, `Family._start`), and a checkpoint saves them. Where the moment stops the motion or
  turns it (a stage that sets the net rate of what the switch compares, or of the stock, to zero or
  turns it), the step starts on the band, where the two sides are equal and the stock counts as on the
  bound, as at the start of a run. A stage that writes the value that is there changes nothing now: it
  builds no set again, so it gives the record of a write that no rate reads, bit for bit; an edit at a
  stop still calculates the rates again ("Edits"). A keyed read whose keys do not move compares them
  with their comparison band, as the oracle and every other comparison do (it took their float order
  before). `Vector.choose` keeps its own copy of the sides that it installs: a caller added the sides
  of each layer of switches to the dict that the vector held, so a layer with no contact installed
  nothing, and one run of `test_rate_guard.py` read an outer switch as a kink (14 pieces, now 4; the
  same values). The oracle (`tests/reference`) follows the same rules: it reads a key and the order of
  two keys on the side that the step before held where the motion goes on (it read them as tied
  before), it starts a stopped or turned difference on the band, and it keeps free a stock that goes on
  toward its bound inside the band (it held each such stock at each moment before).
  `tests/engine/test_a_moment_keeps_the_side_of_a_switch.py` checks the rules on each method and each
  kind of switch, and at a bound, against the rules by arithmetic and against the oracle (668
  tests; 365 fail on the base), and `tests/reference/test_switch_band.py` the oracle (28 new
  tests; 20 fail on the base). `tests/engine/test_held_stock_in_band.py`, `test_checkpoints.py` and
  `test_switch_segments.py` pinned a hold that came only from a segment that starts at the moment, or
  from a set built again; their stocks now meet their bounds at their roots (58, 1 and 2 cases), as do
  the recovery times of `examples/incident_response_tempo` (`tests/test_examples.py` and the README of
  the example) and the store of `test_gate_roundoff.py`. Of the 22,076 records of tests/engine, 119
  change: 109 in 42 tests where a stage writes the value that is there (no set is built again there, so
  a solve or a piece of length 0 is gone; a store integrated across the moment takes other steps, and
  its values move by roundoff, or on a curve by 2.8e-10 of their size at most, below `rtol`; a time
  found from another start moves by one ulp; a budget of pieces ends at another boundary), 2 whose model
  now writes another value, 6 where a stock meets its bound at its root (`test_checkpoints.py`,
  `test_gate_roundoff.py`, `test_occurrences.py`) and 1 by the copy in `Vector.choose`; 294 more are in
  tests that have other names now. None changes by a kept side or by the band of keys.
  The reservoir of `test_threshold_contacts.py` counts its 80 h at risk, as before. The owner chose
  the root for a value that still moves inside its band (change 47). (W23).
- **Fixed: a rate read a switch with its band, where the step held a side.** A request or a capacity
  that is a formula is a rate. Inside the band of a switch at which it steps (a comparison, a
  membership, a key of a keyed read, the order of two keys), a way that moves holds the side from which
  the value comes up to the root, and the side to which it crossed from the root on, as long as the
  motion goes on (change 47). The record and each read of the rate in the run evaluated the formula
  with the comparison band, so they read the two sides as equal there. So for up to 1e-6 h on each side
  of a root, `read`, `report`, a stage, a guard and a formula that reads the rate gave a request that
  was not the rate of the flow: `1 L/h if tank.level > 1000 L else 0 L/h` read 0 L/h past the root,
  where the flow took 1 L/h, and a stage half a band past the root of `<=` wrote 1 L/h where the flow
  ran at 0 L/h. A rate that reads a keyed read by the time read, inside the band before a key time, the
  entry of the key in the record (and in a stage after a write of the stage), where every method steps
  at the key time: on Family, Lines and Declared the record gave 2 L/h for up to 1e-6 h before
  1000 h, where the stock rose at 1 L/h. Each way that moves (Sparse, Component and MovingDeclared) now
  notes, at each decision where they change, the sides of the switches and the entries of the keyed
  reads that its step holds in each such rate, in a new trace entry `side` (`MovingTransfers.note_rates`,
  `Recorder.note_sides`); where no way that moves reads the rate any longer, an empty entry ends them
  (`Recorder.close_sides`). The reader reads the rate on the last such entry, also through the formulas
  and the keyed reads that it reads (`Reader._evaluated`), and cuts a fit of it at the entries; a
  report's evidence trail follows what the rate read on those sides (`record.evaluated_name`). The run
  reads a rate at the one place where it evaluates a formula (`Run._derived`, `Run._sides_of`): on the
  sides that its way holds now, and in the opening stages of a moment, before the moment decides, on
  those of the step into the moment, which meets the switch where the value gets there ("full on
  arrival"). A rate reads a keyed read by the time at its key times on every method, in the record
  (`Reader._stepping`) and in the run, also after a write of a stage. A comparison that is written in a
  formula that is no rate, a guard, a trigger's condition or an assertion keeps its band (change 46). The
  oracle does the same. `tests/engine/test_the_record_of_a_rate_gives_what_its_step_used.py` (802 tests)
  fails in 774 on the base; `tests/engine/test_a_read_of_a_rate_gives_the_side_in_force.py` (232 tests:
  stages before, inside and past the band, before and after the decision of a moment, a stage that
  stops the value or changes it inside the band, a resume inside the band, a moving declared solver, and
  on each of the six methods the record, a read and the slope of the stock agree) fails in 198 on 9d3914f;
  `tests/reference/test_switch_band.py` has 4 new tests of the oracle. The records change only by their
  new `side` entries: without them, each record and checkpoint of tests/engine and of the quick set is
  the same bit for bit, and the second commit changes no record of them. Of the reads of tests/engine,
  only those of the new tests and two of `test_moving_reads.py` change. Each case of the timing set
  gains the `side` entries of its trace (3 to 1,638 a case), and each value is the same bit for bit
  (W24).
- Three scenario tests follow change 47 (W23). They expected the residue of one band in a queue that
  the work still drains where it enters its band: in `heat_wave_blackout`,
  `test_follow_up_waits_for_real_clearance_of_the_first_work_order` (`rework_done` 1 h and 2 h less
  1e-7 h) and the case `clearance_inspections` of
  `test_named_exercises_account_for_interruption_work_in_the_time_of_service_return` (`rework_left`
  1e-7 h), and in `iv_fluid_shortage`,
  `test_product_check_posts_the_hold_and_the_reconciliation_work_in_one_stage` (`to_reconcile`
  1e-6 work_h). In each, the moment where the queue enters its band does not stop the work: the gate
  of a follow-up report only starts the next report, and `reconciled_against_product` also waits for
  the records service. So the queue meets 0 at its root, as change 47 says, and the tests now expect
  exactly 0 and exactly the work of the reports. The other residues of these tests and of
  `test_recovery_arithmetic.py` stay: in each, the event that ends a stage of work, or at which a
  reserve runs out, stops the motion inside the band, and the stock counts as on its bound (change 29,
  rule 3). Their comments now say so. Where the deliveries are empty, the arithmetic of a reserve now
  gives a stock above its band down to 0, not down to its band (no case reaches the difference), and it
  asserts that the records service is back before the product work ends. The MIGRATION page of
  `heat_wave_blackout`, and the items and the rows of W21 and W22, say that a queue keeps the band
  only where its stage stops the work. No answer of the engine changes (W25).
- **Fixed: a branch that has no value past its switch stopped the run before the switch.** A step of
  the solver evaluates the rates at states that the run does not reach: the trial states of the step
  (its nodes and the iterates of Newton's iteration), the states of the differences of its Jacobian,
  and the state ahead from which Radau selects its first step. Past the root of a switch, the branch
  that the segment holds can have no value there: `1 L/h * sqrt((tank.level - 1000 L) / 1 L) if
  tank.level >= 1000 L else 0 L/h` on a tank that falls through 1000 L. The loop made the step shorter,
  and a failure in a step no longer than the crossing tolerance stopped the run at the start of that
  step, with the kind `evaluation`: at 999.9999999976264 h, or at 999.9999996893147 h with a stage half
  a band before the root, so the run stopped before the root, at a state that had rates. The
  differences of the Jacobian (`num_jac`) next to the root, and the first step of a solver that a
  moment built again there, failed the same way, as did a moment that built the set again a fifth of a
  band past the root, and a declared solver whose limit reads such a branch (at 1000 h). Now a run
  stops with the kind `evaluation` only at a time that it reaches, where a formula of the side in force
  has no value. A step that is not longer than the crossing tolerance and still fails goes on the line
  of the rates at its start, to the first time on that line at which the rates have no value
  (`loop._line`, `locate.first_change`); its events end it as on a step of the solver, so the switch
  changes at its root. At the root, the switch takes the side to which the motion goes: the side that
  has a value moves the state away from the switch, and no motion goes on into the side that has none
  (`MovingTransfers._cases`; changes 38 and 47). The differences of the Jacobian take the side of a
  state that has a value (`scipy_adapter.Sided`); a solver whose first step Radau cannot select tries
  its whole interval, and the steps make it shorter (`loop.solver`); a decision whose program's own
  branches have no value at its start settles the flags of its bounds with the sides that it chose
  (`Sparse._decide`); a switch whose held side has no value at a moment holds none
  (`Way.held_sides`). The guarded square root now completes on every method (Sparse, Component, its
  closed form, MovingDeclared), with 0 L/h from the root and the integral of the square root in the
  box. With no switch, the run stops just after the root (1000.0000000000003 h falling,
  1000.0000000000001 h rising, on each method), with each value
  before it and `Unavailable` after it. A tank at rest inside the band below 1000 L counts as on the
  threshold, so `>=` holds and the square root of its level stops the run there by name, at the time
  of the rest, on every method (Family, Lines, Declared, Sparse, Component). A membership in a range
  from 1000 L to the level, behind the same switch, gave 1500.0000011511586 L where the oracle gives
  1500 L, because the switch left the set at the root; now it gives the oracle's value. Runs in which
  no evaluation fails give the same records bit for bit. The records of runs that stopped by a failed
  evaluation change (type A): a moving solver with no answer once a store falls below its bound stops
  at the time of that bound (5.0 h, not 4.9999999915838 h; 2.0 h, not 1.9999999960083972 h); a
  capacity that goes below zero at 400 h stops at 400.00000000000006 h, not 399.99999999949415 h; a
  rate with no value past 1.1 h stops at 1.1000000000000003 h, not 1.099999997217206 h; a store of
  1e300 e^t on Sparse, whose solver overflows in its trial states from 17.3939 h, stops by the rule of
  short steps (`chattering`) at 17.39391057487321 h, not with `evaluation` at 17.39390189958808 h; and
  the trace of a guarded square root gives the side of its `else` at the root (the values are the
  same). (W26)
- **Fixed: a formula that is no rate read a keyed read by the time at its key times, and a natural
  key with no band.** A keyed read compares its key with the keys of its members with their
  comparison band, as a comparison does. A formula that is no rate must so select the entry of a key
  time from where the time enters the band of the key time: from the key time less its band (1e-6 h
  before 1000 h). The run read a keyed read by the time over keys that the inputs fix at its key
  times, where the step of a way reads it (`Stepped`), for a stage before its writes, a guard, a
  formula that reads it, a trigger, a reset, a gate and an assertion. So for up to the band before
  each key time, these read the entry before it, where a stage after a write and the record read the
  entry of the key, and a trigger, a reset, a gate or an assertion on the formula changed at the key
  time, not at the entry into its band. A read of members that change in a run by their natural keys
  (the start of an occurrence, the creation number of a flow) compared them with no band, in the run
  and in the record. Now a read that is no rate compares the time and the natural keys with their
  band, at the one place where the run evaluates a read of a collection (`Run._evaluated`,
  `Collection.present`, `collections.member_at`), and in the record (`Reader._dynamic`). A rate and
  the step of a way read them at their keys, as before (`at_keys`, `Plan.reads_at_keys`): W24 holds.
  Where a watched condition reads a keyed read by the time through formulas that are no rates
  (`Plan.banded_steps`, `Triggers.banded`), the run makes a moment where the time enters the band of
  each key time (`Run.band_entries`, `collections.band_entry`, `Run.key_times`), and the condition
  changes there, as `t >= K` does (W18); where that band lasts no more than the crossing tolerance
  (a key time up to 10 h), at the key time. The oracle does the same for a key of a keyed read that
  a watched condition reads outside a rate (`Ev.keyed`).
  `tests/engine/test_a_formula_that_is_no_rate_reads_a_key_time_with_its_band.py` (116 tests: a
  stage before and after a write, a guard, a formula that reads the price, the record, a trigger, a
  reset, a gate and an assertion; key times of 1000 h and 1234.5678 h, rising and falling, on each
  of the six methods; times before the band, inside it, at the key time and past it; a stop and a
  resume inside the band; natural keys of occurrences and flows) fails in 101 on f9307bb, and the
  new test of `tests/reference/test_collection_keys.py` fails there in the oracle. No record of
  tests/engine, of the quick set or of the timing set changes (W27).
- **Fixed: a keyed read by a value that moves did not meet its keys: not the first key, below which
  it has no member, and, in a watched condition, no key.** `Tier.instances.by(threshold).at(tank.level)
  .price × 1 L/h`, on a tank that falls through the first key, kept the price of the first key past
  its root, and the run stopped only at the horizon, with `evaluation` (on MovingDeclared, and for a
  read of occurrences, at the exit of the band of the first key, past its root). The same occurred for a read
  at or above past its last key (`.at(c − x)` on reflected keys), and for a read of the members that
  change in a run (instances, occurrences). Now each key of a keyed read whose key or the keys of its
  members move is a switch of the rates that read it, the first key too (`region.key_surfaces`), also
  for a read of members that change in a run, which one place gives as a read of the members that it
  has now (`collections.resolved`). A rate meets each key at its root (change 47); past the root of
  the first key the read has no value, and the run stops there with `evaluation`, to the crossing
  tolerance, with each value before and none after (W2, W26). A switch that guards the read at the
  first key keeps the run going, as before (W26). So a rate by the time over occurrences
  (`occurrences.at(max(t − 1 h, 0 h))`) now steps from 2 to 8 L/h at the root of its key, 1001 h: the
  record gave 2.81, 6.15 and 8.9 L/h around it, a stage read 8 L/h where the oracle reads 2 L/h, and
  MovingDeclared stopped with a residue there. A watched condition (a trigger, a reset, a gate, an
  assertion) that reads such a read in a formula that is no rate stopped the run with
  `contact_uncertified`. Now its prediction compares the key of the read with the key of each member
  with their band, and reads the entry that the read selects now up to where one of these
  comparisons changes, a moment (`Triggers._key_atoms`, `Triggers._held`, `Run.holding`). The
  condition changes where the key enters the band of a member's key from below, or at the first float
  time past where the key leaves that band below (change 46; numerics.md, "Where a change is placed");
  past the band of the first key the read has no value, and the run stops there with `evaluation`.
  The oracle does the same (`Ev.keyed`, `run._past`).
  `tests/engine/test_every_key_of_a_keyed_read_by_a_moving_value_is_located.py` (103 tests, on each
  method) fails in 78 on b322eb5. Of the records of tests/engine that were there before, 28 note no entry of a guarded read past the root of its first key (their values are the same bit for bit), and 20 checkpoints count one evaluation less; one stop with `contact_uncertified` at 0 h names the actual rate of a moving set, where it named a side that is no sum (W28).
- **Fixed: the oracle read a rate at a moment with the band of its switch.** The oracle
  (`tests/reference`) read a request, a capacity or a limit at a moment, before the moment knew how the
  stores move after it, with the band of each switch: the first look of a settling holds the stores
  still, so a comparison inside its band had no motion, and its two sides read as equal. `(tank.level -
  1000 L) / 1 h if tank.level >= 1000 L else 0 L/h` on a tank that falls through 1000 L, with a stage a
  tenth, a fifth or a half of a band past the root, then asked a rate below zero, and the oracle stopped
  with "box.add: a request below zero", where the engine gives the `else` side, 0 L/h, and the box
  499999.9999999997 L (exact 500000 L). So did the mirror (a tank that rises through 1000 L, `<=`), and a
  moment that a trigger or a key time of a keyed read by the time puts past the root. An assertion that
  reads the request (`assert box.add.request >= 0 L/h`) stopped the oracle the same way with no stage,
  and a trigger whose condition reads a request behind `>` gave "a strict threshold on a value that
  changes continuously": the oracle read the rate's own comparisons with the rules of the condition.
  Now a look that reads the stores held still reads each switch of a rate inside its band on the side
  in force (`Ev.sided`, `Run.in_force`): before the moment decides, the side of the step into it, which
  a value that the step moved meets at its root (change 47). The settling then reads the switch again
  with the motion, and where nothing moves after the moment, it reads an answer that rests on the side
  in force again with the stores at rest, so that the band rule decides it (`Run.carried`,
  `Run.assumed`, `network._moving`, `network._trajectories`). A rate that a trigger, a
  reset, a gate or an assertion reads reads its own comparisons as its step does, and the comparison of
  the condition keeps its band (change 46) (`Ev.cell`). The engine does not change, and no record
  changes. (W29)
- **Checked: the record of a rate next to a point where its slope has no bound.** The actual rate of a
  flow at a power below 1 of a gap that goes to zero (`1 L/h * sqrt((tank.level - 1000 L) / 1 L)` behind
  its switch and with none, and `** 0.5` and `** 0.25` behind it, on a falling and a rising tank, with a
  stage half a band before the root and with none) holds the accuracy that the docs give at 1 to 1000
  half bands before the root, on each method. On the integration loop (Sparse, Component), a flow's
  piece over a step is the cubic through the rates at the step's start and its three nodes, so it
  misses the rate between the nodes by the step's interpolation error (change 34): 2 to 8 percent of
  the rate next to the root, 1.7e-5 to 2.2e-3 L/h. A moving declared solver fits its answers to the
  precision of an answer, 1e-7 of their size over the segment: the 4e-4 of the rate at 3 half bands
  before the root that the builder of W26 found is 5e-7 L/h, inside 3.16e-6 L/h. A closed form holds no
  such rate, and Lines, the family and Declared stop the run with `method_cannot_hold` where a
  configuration names them. No answer of the engine changes. (W30)
- **Fixed: a search ahead of the run stopped the run at the start of its step where a formula had no
  value past a root.** A pipe from SOURCE to SINK whose request is `1 L/h * sqrt((tank.level - 1000 L)
  / 1 L)`, with no switch, on a tank that falls through 1000 L at 1 L/h (and the mirror on a rising
  tank) stopped with `evaluation` at 0 h, at a stage half a band before the root, or at 132.13 h,
  111.21 h or 999.9999995 h on Sparse. The set of a pipe has no store, so no step of the solver reads
  its request: the search for the change of its switch (the request against the capacity,
  `Triggers.switching_time`) read the request at the end of its window, past the root, and the failure
  of that read left the search and stopped the run where it stood. numerics.md ("The band rule") and
  methods.md say that it stops just after the root, as a flow into a stock does (W26). Now each search
  of the engine that reads a formula at a time ahead of the run (a switch, a contact, a key) takes a
  time at which the formula has no value as the end of what it sees (`locate.first_change`): it gives
  the first change before that time, and else that time, so the step ends there or before, and the run
  stops with `evaluation` only at a time that it reaches. The pipe stops at 1000.0000000000001 h on the
  default method and at 1000.0000000000014 h (falling) or 1000.0000000000006 h (rising) on Sparse, and
  each value that the record holds before is the oracle's. The same holds for a switch whose side has
  no value past the root (in a pipe, and in a moving declared solver), the exit of a pipe from the band
  of its capacity, and a pipe that asks the price of a keyed read past its first key (W28), which now
  stops at the root of the key as the oracle does. (W32)
- **Docs: the tolerance of the fit of the answers of a moving declared solver.** methods.md
  ("MovingDeclared") said that a kink of the answers inside a segment is "within the tolerance of its
  fit", with no number. It now gives the rule that the code holds: the larger of the tolerance of the
  record for the answer (`atol_factor` times its own scale) and `HIGHS_FEASIBILITY` (1e-7) times the
  larger of its own scale and its size at the start of the fit; as for each value that the record
  fits, a check also allows 1e-12 of the size of the answer and the error of the spacing of a float
  time. The test of W30 cites that line. No engine code changes. (W33)
- **Changed: a request below zero stops the run where it breaches (change 48).** A request below zero
  by more than its band (the band of `request >= 0`) stopped the run at the start of the step whose
  end saw it, a time of the steps of the solver and not of the program: `(5 L - tank.level) / 1 h` on a
  tank that rises from 0 L at 1 L/h, which breaches at 5 h + 1e-9 h, stopped at 4.999985552686882 h,
  and the oracle at 10 h, the horizon. Where the request that the program writes was no longer below
  zero at the end of the step, nothing stopped the run: `(tank.level - 1000 L) / 1 h if tank.level >=
  1000 L else 0 L/h`, with a stage that puts the tank a tenth, a fifth, a half or nine tenths of a band
  before the root, completed in seven of the eight cases (falling and rising) and stopped at 500 h, the
  stage, in the eighth, while the oracle stopped at the exit of the level from the band. A declared
  solver's flow stopped at 1.1111 h for a breach at 5 h, and a spill beside a relay that rests on its
  switch at 4 h for a breach at 15 h. Now each step of a solver (Sparse, Component, a rest, and
  MovingDeclared) has a watch: where a trial state had a request below zero, it reads the requests that
  the segment holds along the step and locates the first breach to the crossing tolerance; the step
  ends there, and the run stops there with `bad_setting`. The oracle applies the band of the request,
  counts a request inside it as zero, and stops at the exact breach of a moving request. Each of these
  runs now stops at the breach, to the crossing tolerance, on every method and in the oracle. (W31)
- **Fixed: the oracle read a range whose ends move as reversed at the root.** The oracle
  (`tests/reference`) tested the ends of a membership `x in [lo, hi]` with the comparison of a rate,
  `lo > hi`. Where the ends move and meet, that comparison gives the sign of their difference at
  once, at the root, with no band. So the rate `1 L/h * (2 if 1500 L in [1000 L, tank.level] else 1)`
  on a tank that falls through 1000 L at 1000 h stopped the oracle at 1000 h with "the interval of a
  membership test is reversed", and so did the mirror (`500 L in [tank.level, 1000 L]` on a rising
  tank). The engine stops at 1000.000001 h, where the interval is reversed by more than the band of
  its ends, as numerics.md ("Intervals and bounds") says. Now the oracle finds the first time from
  which the lower end is above the upper end by more than every part of their band (`Ev.reversed_from`).
  At that time, or just after the moment, the run fails by name; a later time is a stop. It stops at
  1000 h + 1e-6 h on the falling tank, and at 1000 h / (1 - 1e-9) on the rising tank, and the engine
  stops within 1.2e-13 h of each. A membership that a trigger, a gate, a reset or an assertion reads
  no longer reads its ends as a strict threshold: before, the oracle refused such a model at 0 h with
  "a strict threshold on a value that changes continuously". The engine does not change, and no record
  changes. (W34)
- **Fixed: a watched condition whose membership became reversed between moments stopped the run only
  at its next read.** A trigger, a gate (`until`), a reset or an assertion that reads a membership
  whose ends move, as `1500 L in [1000 L, tank.level]` on a tank that falls through 1000 L at 1000 h,
  has no value from the time at which its interval is reversed beyond the band of its ends,
  1000 h + 1e-6 h. The run read the condition again only at its next moment, the horizon at 1001 h,
  where the interval was reversed by 1 L, and stopped there with `evaluation`. Now the prediction of a
  watched condition reads the ends of each membership as one more comparison, `lo <= hi` with their
  band, whose answer changes where the interval is reversed. The run makes a moment there, and the read
  of the condition there stops the run with `evaluation`, within the crossing tolerance of the first
  time at which the condition has no value, as a rate does. events.md now says this and points to
  "When a run stops" in the README. (W35)
- **Changed: the ends of a clip are an interval (change 49).** `clip(x, lo, hi)` with `lo` above `hi`
  failed by any amount, with no band, and the compiler did not test fixed ends. Now the ends are an
  interval of numerics.md "Intervals and bounds". Ends inverted by less than their band give their
  midpoint, whatever `x` is, where they are at rest: at a moment, in a stage, in a read at the present.
  Ends reversed past their band are an error of the compiler (`range`) when they are fixed, and stop the
  run with `evaluation` at the first time at which they are reversed, within the crossing tolerance,
  when only the run knows them. A step that moves the ends reads the clip on the sides of `x` that it
  holds, also inside their band, as it reads each switch. `clip(1500 L, 1000 L, tank.level)` on a tank
  that falls through 1000 L at 1000 h stopped a pipe at 1000 h, the root, and a stage that read the clip
  half a band past the root stopped the run there. Now each run stops at 1000 h + 1e-6 h, and the stage
  reads 1000 L - 2.5e-7 L, the midpoint. The reference interpreter follows. (W37)
- **Changed: a capacity below zero has the band of a request (change 50).** A capacity below zero by
  any amount stopped the run with `bad_setting`, at the first float at which the engine found it below
  zero. Now a capacity below zero inside the band of `capacity >= 0` counts as zero, and one below zero
  by more stops the run with `bad_setting` at the first time at which it is so, within the crossing
  tolerance, on every method, as a request does (change 48): the capacity of a flow, of a route, of a
  leg and of an endpoint, set by a stage or given by a formula, also on a flow that a declared solver
  names. `(5 L - tank.level) / 1 h` as a capacity, on a tank of scale 1000 L that rises from 0 L at
  1 L/h, stopped the run at 5.000000000000001 h (5 h on a route of a declared solver); now each method
  stops at 5 h + 1e-6 h. A stage that sets a capacity to -0.9e-9 L/h, inside its band of 1e-9 L/h,
  stopped the run; now the flow is closed and the run goes on. The free-pipe exception in W38 was later
  removed by change 51. The reference interpreter follows, and now also stops for an endpoint capacity below zero.
  flows-and-solvers.md and "When a run stops" in the README say this. (W38)
- **Changed: the request of an endpoint has the band of a request (change 48).** An `inflow.request` or
  `outflow.request` below zero by any amount stopped the run with `bad_setting`, at the first float at
  which the engine found it below zero, and the reference interpreter took it as no claim and went on.
  Now one below zero inside the band of `request >= 0` counts as zero, and one below zero by more stops
  the run with `bad_setting` at the first time at which it is so, within the crossing tolerance, on
  every method that holds it, also where a declared solver names the flows of the endpoint. The
  reference interpreter follows. `(5 L - tank.level) / 1 h` as the request of an endpoint, on a tank of
  scale 1000 L that rises from 0 L at 1 L/h, stopped the run at 5.000000000000001 h; now it stops at
  5 h + 1e-6 h. A stage that sets the request of an endpoint to -0.9e-9 L/h, inside its band of
  1e-9 L/h, stopped the run; now the endpoint asks nothing and the run goes on. Change 48,
  flows-and-solvers.md and "When a run stops" in the README say this. (W39)

**Breakpoints, checkpoints and edits** replace the player machinery
([docs/language/events.md](docs/language/events.md)).

- A caller stops a run at an event, a stage or a statement. At the stop, the caller reads values and
  edits stored values.
- A checkpoint saves the stop, and a new process can continue the run from it.
- A run that stops and continues with no edit gives the record of the run with no stop.
- The trace holds each edit, with its time, its stop, its target and its old and new value.
- `napkin play` and `napkin.Session` are two clients of this machinery.

**The run store** keeps the record of each run on disk
([docs/engine/README.md](docs/engine/README.md#the-run-store)). The key of a run is a digest of its
program, its configuration and its request. The key also holds the code of the engine, the machine
and the log of edits. An identical request reads the stored record. Any other request calculates a
new run. `NAPKIN_STORE=off` stops the store, and `NAPKIN_STORE=DIR` puts it in another folder.

**Exact stocks and moves** ([docs/engine/methods.md](docs/engine/methods.md#the-exact-stock-ledger)).
A stock is each value that a flow or a `move` touches. The engine keeps an exact balance for each
stock, and it posts each transfer equally at both ends. `move amount from a to b` moves exactly the
amount that it writes, or it fails and moves nothing. An assignment to a stock is exact too.

**The evidence rule** ([docs/language/evidence.md](docs/language/evidence.md)). The compiler gives
the warning `no_record` for each part that cites no `record` declaration: an input, a stored value,
a timed event, a status case, an assertion, an own value of an instance or a table column. It gives
the warning `datum` for a value that differs from the datum of the claim that it cites. A model with
these warnings still runs. `tools.check` and the publisher refuse a package of the catalogue with any
of them.

**The publisher** ([tools/publish/README.md](tools/publish/README.md)).

- `python -m tools.publish` writes `results/brief.md`, `results/readings.md` and
  `results/source-dossier.json` for each package or variant, and the source manifest of the catalogue.
- A `brief.toml` names the comparisons of two runs (`[[comparison]]`) and the pair to show first
  (`featured`). A brief shows the signed difference of each reading of a pair.
- `--sample-spreads` samples each declared spread and writes `results/paired-spreads.json`, with the
  differences of each pair of draws.
- `--model PATH` writes the readings of any model.
- The publisher no longer writes `methods.md`, `runs.csv`, `runs.json` or the review files. The files
  of the earlier studies are removed from the catalogue.

**Removed flags of the `napkin` command** ([docs/cli.md](docs/cli.md)).

| Removed flag | What to use now |
| --- | --- |
| `--option` of `run`, `sample` and `play` | A named run under `runs:` that takes the option, and `--run NAME` |
| `--set NAME=VALUE` of `run`, `sample` and `play` | An edit document with `--edits FILE`. Its level `set` edits every run. |
| `napkin run --events` | No flag. The trace of the record holds each event (`napkin.run(...).trace` in Python). |
| `napkin run --rows` | `--value` with the paths of the rows, for example `sites.clinic.water` |
| `napkin run --no-store` | `NAPKIN_STORE=off` |
| `napkin play --control` | `napkin play --break AT[@OWNER]`, and an edit at each stop |
| `napkin play --picks FILE` | `napkin play --from FILE`, from a checkpoint that `save FILE` wrote at a stop |
| `napkin play --save FILE` | `save FILE` at a stop |
| `napkin play --json` | `napkin.Session` in Python |
| `napkin compile --inputs` and `--outputs` | The summary of `napkin compile`, which lists the inputs, the stores and the formulas |

The new flags are `--value` and `--lag` of `napkin run`, `--value` of `napkin sample`, and
`--break`, `--value` and `--from` of `napkin play`.

**Removed names of the Python API** ([docs/python-api.md](docs/python-api.md)).

| Removed name | What to use now |
| --- | --- |
| `evaluate_study` | `napkin.study` for the named runs of a model, then `napkin.report` for each record |
| `sample_result` | `napkin.report` or `napkin.read` for the readings of one record |
| `evaluate_uncertainty` | `napkin.monte_carlo` for the samples of one run, or the module `napkin.spread` for a model file |
| `uncertainty_report` | The summaries that `napkin.monte_carlo` gives, or `napkin sample --json` |
| `actors` | Nothing. A model has no actors. `napkin.instances` stays. |

The new names are `run`, `read`, `report`, `Lag`, `study`, `monte_carlo` and `spread`. `Session` now
plays one run through breakpoints, checkpoints and edits.

**Edit documents.** The shape of an edit document stays at `schema_version` 0.0.1, but each document
names the model hash of its model. A document for a model of the old language names an old hash, so
the compiler refuses it. Write each saved edit document again.

## 0.0.1

The first release of napkin: a small typed language for simulation models, its engine, and the
`napkin` command. napkin comes from the package `cyber_scenarios` (releases 2.2.0 to 5.0.1). It is a
fresh start: it has no reader or schema of an earlier version, and saved edits and reports of
`cyber_scenarios` must be made again.

- **The language, version 0.0.1** (docs/language.md). A package is a folder with a `model.scn`; a
  variant is `variants/<name>/model.scn` in it, named `<package>:<name>`. `library "PATH"` names a
  folder of shared units and records. Every model has the prelude's units (`napkin/std/units.json`),
  and a composed unit such as `tunings/tuner-year` needs no entry. The model hash covers what a model
  means and reaches, and the language's version; it covers no name, path or package version.
- **The `napkin` command** (docs/cli.md): `compile`, `run`, `play`, `sample`, `draw`, `new` and
  `fmt`. `run --run`, `play` and `sample --run` check the model for the runs that they use only, and say
  so; `compile` checks every run.
- **The Python API** (docs/python-api.md): `load_scenario`, `load_package`, `evaluate_study`,
  `sample_result`, `evaluate_uncertainty`, `uncertainty_report`, `Session`, `actors`, `instances`
  and `napkin.dynamics`. Everything else is internal and can change in a later version.
- **Session and play** (docs/engine.md, "Play"): a person or a program picks the outcomes of an
  actor's decisions, and a saved log replays the run exactly.
- **`napkin draw`** (docs/draw.md): one self-contained SVG of a model, with light and dark themes,
  laid out from the model and its `style.toml`.
- **Two examples:** `examples/piano_tuners` and `examples/reservoir`.
- **The showcase catalogue** (scenarios/README.md): `iv_fluid_shortage`, `heat_wave_blackout`,
  `water_controls_wipe` (16 variants) and `cyber_learning_loop`. The other cases of
  `cyber_scenarios` left this repository.
- **Removed:** the web workbench and its front end; the research layer (`studies.json` and the
  research packages); the aggregate dossiers; the commands `python -m cyber_scenarios.try`,
  `.play` and `.new`, which the `napkin` command replaces.
- **The wheel** `napkin-sim` holds the engine only. Install it from a checkout (`pip install .`) or
  from the release wheel; PyPI's `napkin` is a different tool.
- **The tag** `v0.0.1` sorts below `v2.2.0`, `v5.0.0` and `v5.0.1`, the tags of `cyber_scenarios`,
  which stay as its history.

**Removed: the derivatives of a whole run.** The language is being rewritten, and the derivatives
that a run carried by its inputs are out of its first version; they are rebuilt later. `napkin
derivatives`, `timeline.derivatives.report`, the option `directions` of `timeline.run`,
`expectations.controlled`, `expectations.derivatives` and `estimators.tail_slopes` are gone. A run
gives the same numbers as before, bit for bit. The derivative of an expression by a name
(`napkin/core/derivatives.py`) and the derivatives of the field (`napkin.dynamics`) stay.

**A notebook to explore `heat_wave_blackout`** (`scenarios/heat_wave_blackout/explore.ipynb`). A
reader runs two pathways side by side with values of their own, and sees the outcomes, the charts of
the supply, the deaths and the status of each part, and the edit document that gives the same
pathways. It needs jupyterlab, ipywidgets and plotly beside the checkout's own requirements.

**Fixed: the supply of `heat_wave_blackout` read "Power partly restored" before any circuit was
back.** Its share restored read the crews' work done, and a solver remainder of about 1e-27 hours of
work counted as power from half an hour on. While the supply is off, the share is now 0. The
reported values stay the same at the six figures of the run table; only the model's version changes.

**Known issues and possible future features** (docs/known-issues.md): one page with a table of
each.

**Other estimators of a study** (docs/engine.md, "Estimators"). A caller asks for each by name, and
no study, report or published file changes unless it asks.

- `SamplingSettings(method='sobol')`: scrambled Sobol' points in independent blocks. The standard
  error of a summary is that of the means of the blocks. A `[[spread]]` of a brief can name the
  method.
- `napkin.engine.estimators`: the interval of a quantile from two order statistics, a rule that
  makes a study larger until that interval is narrow and keeps its confidence, the interval of
  independent blocks, and a control with a known mean.
- A run can take the outcomes of its chance events from its caller. `expectations.weighted` runs
  every path of those outcomes and adds them with their weights: the outcomes make no sampling
  error.
- `expectations.controlled`: the mean of a finished study with the linear form at the central run
  as a control, with no bias.
- `expectations.derivatives`: the derivative of the mean of each outcome by an input, with a label
  for each pair. The mean of the derivatives of the samples is given only where the structure of
  the model shows that it is the derivative of the mean; a chance that the input changes is
  weighted over the paths; each other case is named as unsupported, with its reason. The
  derivative of the chance to pass a value and of a quantile are estimated with a kernel where
  they need a density, and say that they converge more slowly.

**Fixed: an expression with many operations one inside the other.** A sum of 40 terms or more that
an author writes by hand, and a sum over 45 or more copies of a template in a model with no table,
compiled, and the report of the model failed with an error of Python. Such a model now runs and
reports. An expression can have 150 operations one inside the other; a deeper one is refused with a
diagnostic (at its line, when the author wrote it), where it ended in an error of Python before.

**The instances of a template from a table.** `name: Template from "file.csv"` makes one instance of
the template for each row of a table of the package. A header is `member`, or `member: unit`, and then
the records of its values; each cell that is not empty gives its instance what the line
`member = cell` gives. A column can also give a link or the title. The model hash covers what the
table holds, not the name of its file. No model that has no table changes its meaning, its hash or
its results (docs/language.md, §2.3).

A clearer `napkin draw` (docs/draw.md). Nothing in the language, the engine or a model's results
changes: no model hash, implementation hash or stored run changes.

- **Arrows.** Five kinds: reads, follows (a read of when an event happened), changes, fires (a line
  that makes another thing's event happen) and moves. Each kind has its own line and head, so they
  differ without colour. Reads and follows are drawn light and share one trunk from each card; the
  tracks between the columns are as few as they can be. `[arrows]` gives each kind a look (full,
  light or hidden) and names the kinds that bundle.
- **Cards.** The subtitle names the run, its options, the run that it is compared with, how long a
  run lasts and what is hidden. The thing of the start event has a ▶. A card's tooltip names its
  file and lists its connections; pointing at a card in a browser lights its arrows. `[stocks]`,
  `[layout] stocks`, `cards_per_column` and `card_width` choose its rows and the columns.
- **Events.** `[triggers]` shows, on a card, what makes its events happen, in plain words from the
  model: a count, the names, or the shortened rules, with the full rules in the tooltip.
- **Equations, symbols and references.** `[equations]` adds panels under the map: the balances, the
  rates and the formulas of the things that it names, as math from the model's own expressions; a
  table of the symbols with their values and chosen ranges; and, with `[references] show`, a
  numbered list of the sources, conventions, identities and assumptions behind them. `[symbol.<thing>]`
  and `[subscript]` set symbols. `napkin draw --latex FILE` writes the same equations as LaTeX, in a
  fragment that breaks across pages. A yes/no formula is written with ⇔, a jump names its event, and
  a start that a formula sets shows as math. A wide picture puts its panels in two columns, and
  `napkin draw` says when a picture is taller than a PDF page holds.
- **Text that fits.** Bold text is measured as bold, so a title fits its card and the picture in the
  common fonts.
- **The catalogue's pictures.** Each package and example has a new `style.toml`: columns in the order
  of the story, frames, the events of the key things, and the panels of the 1 to 3 things whose stocks
  carry the story. `water_controls_wipe` has one stylesheet for the places that differ only in their
  numbers.

**Fixed: a proof that read a branch that no state reaches.** The check of the domains of a run could
stop with `ZeroDivisionError` for an expression such as `x if x == 0 or 1 / (x + y) > 0 else 10`
when `x` and `y` are fixed at 0. The branch after `x != 0` holds no state, and the check now reads
nothing in it.

**A new engine: one timeline** (docs/engine.md). The engine holds the times at which something can
happen on one timeline, and reads a rule only when its answer can have changed. Between moments it
moves the quantities with the solver, the exact segments and the allocation that it had. When the
new engine took the place of the old one, every run, sweep and edit set of the catalogue, the
examples and the acceptance fixture had the results that it had, bit for bit. Since then the solver
takes longer steps (below): the events are the same, and each value agrees within the tolerance of
a comparison, one part in a million. Where a result has two equal peaks, the time of the peak can
be that of the other one. No model hash changes; the implementation hash changes, so stored runs
are simulated again.

- **Steps.** The step cap (1 h, or the `resolution` of the scenario) is how often the engine reads
  a numerical segment: its roots, and its rates against the solution. It no longer limits the step
  of the solver, which takes the steps that its error allows (docs/engine.md, "Steps"). A quiet
  part of a run takes far fewer steps. A value between two steps has the accuracy that the
  tolerances ask; before, the short steps made it more exact than that.

- **When a crossing is due.** At its own time: the time at which its quantity reaches its value. It
  is no longer due only because its quantity is inside its tolerance band at a moment of another
  rule, and a crossing whose time is within 1e-8 h after a moment is due in that moment, as a clock
  is (docs/engine.md, "When a crossing is due"). A model can see a shift of the time of an event by
  less than the time that the quantity takes to cross its tolerance; no model of the catalogue does.
- **The rows of a table.** The engine also reads the hybrid core of a model, which does not write
  the rows of a table out (docs/engine.md, "Tables and tiers"): its cost grows as the number of
  rows. `napkin run` runs a model with a table in this way, and its report says what it says of
  the things of a table by group: one class of rows that the engine runs together (docs/cli.md,
  "A model with a table"). `--rows` names rows that have their own lines. With `--set`, `--option`
  or `--edits` the command writes each row out, as before, and says so.
- **Derivatives.** A run can carry the derivative of each outcome by each input. `napkin
  derivatives` and `timeline.derivatives.report` give each derivative with its class (smooth,
  one-sided, undefined, unsupported, or zero by the structure of the model), the reason of the
  class, and an estimate of its numerical error (docs/engine.md, "The class of a derivative").
- **Fixed.** A stock that rests on its upper bound, with an inflow that equals its outflows but
  for roundoff, no longer stops the run. A model with a table whose quantity has a bound that
  reads an input has its run.
- **Moved.** `napkin.engine.scheduler` is gone. `SimulationError` is in `napkin.engine.errors` (and
  still in `napkin.engine.runtime`), and `initial_store` is in `napkin.engine.continuous.system`.
