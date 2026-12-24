# How the engine is verified

A test of the engine compares the engine with something that does not depend on it. That can be an
exact interpreter, a closed form, exact fractions, or the same run in another spelling. Agreement of two
builds of the engine is no proof of the mathematics. This page tells which checks exist, how to run
them, and how to measure the speed of the engine. The engine terms (residue, crossing tolerance) are defined in
[README.md](README.md#engine-terms).

## The reference interpreter

`tests/reference/` holds the reference interpreter: a small, slow and exact interpreter of the rules of
the language. It shares no code with the evaluation of napkin. Where it cannot run a model exactly, it
raises `errors.NotCovered` with the reason, and never guesses an answer.

| Module | What it does |
| --- | --- |
| `model.py` | The description of a model as plain data. Numbers are exact fractions in one canonical unit for each dimension. |
| `from_program.py` | Reads a program of `napkin.program` as data and makes the interpreter's model. It calls no evaluation code of napkin. |
| `run.py` | Runs a model from moment to moment: the rounds, the re-share, the delays and the conditions, as the engine does. |
| `evaluate.py` | Evaluates an expression: at an instant, from a recorded frame, as symbols for a solve, or as a polynomial in time for the search of the next moment. |
| `network.py` | The rates and the solver results of one instant, by local sharing or by a declared solver. |
| `order.py` | The selection order on one small problem, by brute force. The linear ranks use `linprog`, and the interpreter turns their optima back into exact fractions. The least distance is calculated in fractions. |
| `judge.py` | The entry for a compiled program: the exact mode, or else the numerical mode run twice, with an estimate of its error. |
| `numeric.py`, `curve.py` | The numerical mode: the same timeline with implicit steps between two moments, for rates that move, rests on a switch and orders by a moving key. |
| `exact.py`, `poly.py` | Exact linear algebra on fractions, and polynomials in time with exact coefficients. |
| `stocks.py` | Finds the stocks that a declared move or flow can reach before its first transfer. |

A test runs the interpreter with `from_program.run_of(program, configuration, stops)`. It stops at
each breakpoint in turn. A test reads a value in its declared unit with
`value_at(run, program, key, t)`. The interpreter has its own tests in `tests/reference/test_*.py`.

## The generated corpus

`tests/engine/test_port_invariance.py` checks the engine on generated models. Each seed makes a small
exact model (`tests/engine/port_cases.py`), which the test writes both as model text and through the
Python builder. A transformation changes the spelling or the execution of the model, and the readings
must not change. The test compares each transformed run with the reference interpreter and with the
original run.

| Tier | Test | Cases |
| --- | --- | --- |
| Regular | `test_port_transform` | 300 seeds. Seed `s` runs the transformation `TRANSFORMS[s % 44]`, so each seed has one transformation. |
| Deep | `test_all_port_transforms` | Every transformation on each of 2,000 seeds: 88,000 pairs of a seed and a transformation. |

The nine first transformations:

| Transformation | What it changes |
| --- | --- |
| `empty_event` | Adds an event that does nothing. |
| `named` | Writes a part of a request as a named formula in place of inline. |
| `small_unit` | Writes volumes in mL in place of L, with the same physical values. |
| `split` | Splits a `move` into two statements in one stage. |
| `builder` | Builds the program through the Python builder in place of model text. |
| `artifact` | Saves the compiled artifact and loads it again. |
| `checkpoint` | Stops at a breakpoint, saves the checkpoint as text, and resumes it. |
| `sparse` | Forces Sparse for each set that no declared solver owns. |
| `invariants` | Changes nothing: the record of the model must keep the rules of every record (next section). |

The other 35 transformations each check one decision of the engine. Each family has the commit that
first recorded its failures, before the fix ([owners.md](owners.md#audit-repairs) names the owners):

| Families | Decision | Baseline |
| --- | --- | --- |
| `stage_scalar`, `stage_selection`, `stage_ordering` | S1: the definition that a statement sees. | `e449649` |
| `comparison_gap`, `comparison_range` | S2: the comparison band and the exact gap. | `caa796d` |
| `authored_units`, `authored_cells`, `authored_cli` | S6: authored numbers are exact. | `bf35dc2` |
| `switch_component`, `switch_sparse`, `switch_declared`, `switch_selection` | S3: the side of a switch by its band. | `a247a0f` |
| `stock_inventory`, `stock_capacity`, `stock_edit` | S4: the balances of the stocks and the decisions at their bounds. | `6222254` |
| `reversible_bounds`, `simultaneous_bounds` | S9: bounds inside a step. | `67e011b` |
| `cross_rate` | P1: a rate that reads the rate of another set. | `8106ca2` |
| `collection_scope`, `collection_kind`, `filter_history`, `authoring_parity` | S5: scopes, collections and the two authoring forms. | `222ee15` |
| `solver_scale`, `solver_flow_scale` | S7: the scales of a declared solver. | `0018df2` |
| `record_history`, `record_identity`, `record_numerics` | S8: a reader of a record. | `97a42db` |
| `proof_network`, `proof_solver`, `proof_arguments`, `proof_reach` | S10: the proofs and the evidence trail. | `14215ec` |
| `lag_monotonicity` | P4: the proof that a lagged value never falls. | `2a84c5f` |
| `lag_bends` | P6: a short bend in a recorded formula. | `4a5c4a2` |
| `path_selection` | P7: the order of the selected paths of a report. | `481fab1` |
| `study_request` | P5: the recording request of a study. | `f28abb4` |

**How the corpus compares two runs.** `T` is `atol_factor × scale + rtol × |reference|`:

- Each moment time must agree within the crossing tolerance.
- A point value must agree within 2 T. A value that a level or an integral gives must agree within 10 T.
- The stages, the firings and their order must agree exactly.
- A decision can differ only where the trace records a near-tie at it. The comparison then checks the
  moves of the stages before it at that time, and ends there.

## The rules of every record

A stock has one level, the float of its method ([change 37](../design/decisions.md#change-37)). Its
books balance to roundoff, not exactly, and the direction of that roundoff depends on the platform's
arithmetic (the OpenBLAS kernel, Linux or macOS). So the tests check the rules that hold whatever the
roundoff:

- The corpus transformation `invariants` runs the generated model and checks its record with the
  rules of every record (`tools.verify.invariants`): each stock inside its bounds and conserved to
  roundoff, each actual rate inside its capacity, and each served fraction in [0, 1]. `tools.verify`
  applies the same rules to each case of its sets.
- The engine checks the residue of each stock at each contact and each step, inside its band
  ([README.md](README.md#the-level-of-a-stock)).
- `tests/engine/test_gate_roundoff.py` gives the level that a gate reads at the end of a solver step a
  roundoff of each sign. The gate must open where the solver empties the stock.

## Other exact checks

| Test | What it compares |
| --- | --- |
| `tests/engine/solve/test_spec_answers.py` | Every solver answer that the language specification works out, against the selection order of the solve library. |
| `tests/engine/solve/test_random.py` | Seeded random problems against exact references: a rational simplex, brute-force fair sharing and the enumeration of active sets. |
| `tests/engine/test_random_solvers.py` | Small random programs with a declared solver, against the reference interpreter. |
| `tests/engine/test_methods_agree.py` | Small random programs of stocks, flows, solvers and events (`random_programs.py`), on each method that holds them, against the reference interpreter where it covers them. No run goes past a setting below zero, and each fourth program is also a checked run (`NAPKIN_VERIFY_FAST_PATHS=1`). |
| `tests/engine/language/` | The inventory of the language (`inventory.py`), a random generator of whole programs that can put any constructs in one program (`programs.py`), and the independent judge of each construct (`judges.py`). The test fails when a construct, or a pair of the main constructs, is not drawn. It compiles the programs and does not run them. |
| `tests/engine/relations/` | Relations between runs that hold for each legal program, and that need no reference: two programs joined, other names, other units, a longer horizon, a stop and resume, conservation. They read only the public names, on random programs and small texts. Each relation reports an engine that is broken on purpose. A strict `xfail` marks each fault that they found. |
| `tests/engine/test_restore_is_live.py` | The same random programs on each method: a run that is saved at a stop, or edited there, and loaded again gives the bytes of the live run. |
| `tests/engine/test_radau_helpers.py` | The helpers of SciPy's Radau that the methods share (`napkin/engine/solvers.py`) against closed forms. |
| `tests/engine/test_roundoff_properties.py` | Roundoff at the bounds of stocks under local sharing, against exact fractions and conservation. |

## Test tiers

The tests have two tiers. `pyproject.toml` gives pytest the option `-m 'not deep'`, so a plain run is
the regular tier. [CONTRIBUTING.md](../../CONTRIBUTING.md#the-tiers) also gives the smaller tiers of a
change: the touched tier and the gate of a package of work.

| Tier | Command | What it runs |
| --- | --- | --- |
| Regular | `.venv/bin/python -m pytest -m 'not deep'` | Every test that has no `deep` mark. The corpus runs 300 seeds. |
| Everyday | `python -m pytest -q -n 12 --ignore=scenarios/tests/test_catalogue.py` | The regular tier without the catalogue test. |
| Deep | `.venv/bin/python -m pytest -m deep` | Only the tests with the `deep` mark: detailed or slow checks. The corpus runs 88,000 pairs. |

The catalogue test (`scenarios/tests/test_catalogue.py`) runs each scenario. It uses most of the
time of the regular tier, so the everyday command leaves it out. `python -B -m tools.check --all`
and the scenario checks (`python -B -m tools.check --scenario ID`) still run it. Two regular tests
make two of its generic checks on small models:

- `tests/program/test_reach.py`: each event that a run of a generated model starts is an event that
  can start (`napkin/program/reach.py`).
- `tests/engine/test_report.py`: a report with its optional parts and its diagnostics converts to
  JSON with no NaN.

To check a change:

1. Run the tests that check the change: `python -B -m tools.check --tests PATH`. Give one
   `--tests PATH` for each test file or folder.
2. To run the matching deep tests too, add `--deep`.
3. For the complete check, run `python -B -m tools.check --all`. With `--all --deep`, the check also
   runs every deep test and runs three stored runs again, which it compares with the run store, bit
   for bit.

The deep tier is slow. Run it by hand, never in the automatic check.

## Speed benchmarks

Two tools measure speed. The paired timings have a limit for each case. The benchmark of models
asserts no time: a reader of its document judges it. The measured results are in
[the measurements page](../design/measurements.md).

### The paired timings of two builds

`python -m tools.bench.paired BASE CANDIDATE OUT` (`tools/bench/paired.py`) compares the speed of two
builds of napkin on the timing set of `tools/verify.py` (`TIMING`): `heat_wave_blackout`, the variants
`washington_dc` and `juneau` of `water_controls_wipe`, the run `wartime` of `cyber_learning_loop`, and
the prototype to 0.5, 1 and 5 years. Each build loads the case and configures the run through its own
`tools.verify` helpers. Timing covers only `run`, as in `capture_one`. Each pair compares full
record digests. Run `tools.verify check --set timing --exact` separately against the saved
baseline for the readings and invariants, which are outside the timed interval.

**The rules:**

- BASE and CANDIDATE are the folders of two clean checkouts of napkin, for example two worktrees at
  fixed commits. The tool refuses a checkout with uncommitted changes.
- A sample runs one case in a fresh process of one build, with the run store off and one thread for
  the linear algebra. It keeps the seconds of the run (not of the compile), its failure and a digest
  of its record.
- Choose the cases and number of pairs before sampling (`--pairs N`, default three). Each case
  alternates BASE then CANDIDATE with CANDIDATE then BASE. Report every scheduled pair. Changing
  the sample count in response to a result biases the measurement.
- The ratio of a case is the median of its paired ratios, CANDIDATE/BASE. The limit is 1.05 for each
  case. A case with a sample that failed does not pass.
- A pair whose two records differ fails the case. Use `tools/verify.py` to identify the difference.
- Use the same Python, the same power settings and the same machine for all samples. Run nothing
  else that loads the machine at the same time.

**To compare a candidate with a base,** give these commands from the root of a checkout:

1. Make a clean worktree of each build: `git worktree add ../napkin-base BASE_COMMIT` and
   `git worktree add ../napkin-candidate CANDIDATE_COMMIT`.
2. Take the samples and print the result:
   `python -B -m tools.bench.paired ../napkin-base ../napkin-candidate RESULTS`. The exit status is 1
   when a case does not pass.

Give `--case NAME` to limit the samples to some cases. To continue after an interruption, give the
same command again: it keeps each sample of `RESULTS/samples.jsonl`. The builds, environment,
case order, pair count and limit must match the saved campaign. The samples must form an unbroken
prefix of the planned sequence. Use a new folder for a new comparison.

This tool replaces the paired benchmark of the port (`tools/bench/port_benchmark.py` and its
workloads in `tools/bench/port/`, at commit `17271d5` in the history). Those workloads read internal
names of the engine, so a change of these names broke them.

### The speed gate by kind of work

`python -m tools.bench.gate` (`tools/bench/gate.py`) measures the CPU time of the engine by kind of
work, and not by model. A kind is a family of `tools/bench/families.py`: a function that writes a
program from a size and a seed. The kinds come from the language and from what can cost time. Examples
are stiffness, many watched conditions, a ring of routes, a declared solver, and the report of a record.
The docstring of each family says what it stresses.

| Command | What it does |
| --- | --- |
| `measure OUT [BUILD]` | Measure one build: the time of each kind at each size, the growth, and the failure of a run that stops |
| `compare OUT BASE CANDIDATE` | Measure two builds in turn, and judge the candidate: PASS or FAIL, with the worst kind first |

A build is the folder of a clean checkout. `FOLDER@MODULE` names another engine in that checkout: a
module with `run(program, configuration)`, and with its own `read` and `report` if it has them.

**The rules:**

- A sample is the CPU time of one run in a fresh process, with one thread for the linear algebra and
  the run store off. The compile is not in it. The samples of two builds alternate, as in the paired
  timings, and the same command again continues a campaign.
- Each kind has a small and a large size, and the declared solvers have three. The growth is the power
  of the work with which the time grows from one size to the next. The family says what the work of a
  size is.
- A run has a limit of CPU time (`--limit`, 120 s). A run that passes it has no time: the gate records
  "over 120 s". A candidate over the limit fails. Where the base is over it, the ratio is a bound.
- The candidate passes a kind when it finishes each size, and takes at most 1.05 times the time of the
  base at each size (`--ratio`). Its growth must also stay within the limit of the kind (`--growth`).
- The answers of the two builds must agree: the same decisions, and the same readings within the
  tolerances of `tools/verify.py`. A fast wrong answer fails.
- The seven models of the timing set are one line, with their geometric mean.
- A time with `~` has repeats that differ by more than 10%. Take that kind again on a quiet machine.
  The noise alone can be over 5% where a run takes a second or less. So before you
  believe a narrow FAIL, take the kind again with more `--repeats`.

The limits of the growth are the aim of a good engine. A build that has a slow kind fails them against
itself too, and `--growth off` compares the times alone.

`tests/tools/test_speed_gate.py` runs each kind once at its small size, so a family always compiles and
runs. The baseline is in
[the measurements page](../design/measurements.md#the-speed-by-kind-of-work).

### The benchmark of models

`python -m tools.bench` (`tools/bench/measure.py`) measures the compiler and the engine on models:

- the models of the catalogue, with `--scenario ID`;
- the examples, with `--example`;
- synthetic families made as text, with `--family NAME`, at each number of members in `--sizes`.

Three fresh processes measure each model: the cold compile, the time to the first result, and the warm
runs with their report. The warm process also shows where the time goes, by role (`analysis`,
`expressions`, `field`, `solver`, `linear_algebra`, `scheduler`, `reporting`), under cProfile. With
`--samples N` it measures a Monte Carlo study, and with `--survey` one run of each named run.

`--out FILE` writes one JSON document with the commit, the machine and the settings. Each process runs
with the run store off. A measurement that fails is a record in the document, and the harness
continues. Run `python -m tools.bench --help` for every option.
