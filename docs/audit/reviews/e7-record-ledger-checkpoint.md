# Review e7: the record, the ledger, checkpoints and the run store

This page is the report of one reviewer of the [audit of December 2026](../README.md), as the
reviewer wrote it. The engine was at commit `3cefe5f`. The page is evidence, not a page of the
documentation: it does not follow the writing style of the project. A path that starts with
`scratch/` names a working file of the audit that the repository does not hold.

**Reviewer e7-record-ledger-checkpoint. Area: the record, the exact stock ledger, checkpoints and resume, the run store, sessions.**

Paths are under ``. A bare file name such as `stocks.py` is in `napkin/engine/timeline/`. "DC" is the catalogue model `scenarios/water_controls_wipe/variants/washington_dc`. My experiment scripts and logs are in `scratch/work/e7-record-ledger-checkpoint/`. The machine was loaded during the timings (load average 10 to 13), so they show proportions only.

I judged each feature against the stated contract. Where only synthetic tests reach a path of that contract, I report a coverage risk and propose no deletion.

## 1. Area summary

- **Main result.** Resume from saved state fails on a catalogue model (finding 1, not in `docs/known-issues.md`). The lost state matters only through the layer that reconciles the exact books with the float trajectory (finding 2).
- **Coverage.** I read all eight files completely, with `napkin/commands/play.py` and the code that they call in `way.py`, `run.py`, `sparse.py` and `napkin/engine/continuous/transfers.py`.
- **Record.** It stores raw histories, the trace and a manifest. The Reader rebuilds the plan and evaluates each formula again.
- **Ledger.** Each stock has an exact rational balance beside the float trajectory of its method. About 200 lines of `stocks.py` keep the books. About 750 lines reconcile the books with the trajectory.
- **Checkpoints.** Engine state is serialized by hand, class by class. A second resume mechanism, the replay of a log, exists beside it.
- **Budget of pieces.** Its contract held in each trial that I made. Its count exists twice.
- **Session and `napkin play`.** Both are thin clients. They duplicate no engine logic, except three refusals: `napkin/session.py:156-163` repeats `timeline/__init__.py:74-81`, because `Run.restored` (`run.py:1033-1040`) checks nothing.

| File (absolute path) | Lines | Content |
|---|---|---|
| `napkin/engine/timeline/record.py` | 2,489 | `Recorder` (858 lines), `Reader` (495), fitters |
| `napkin/engine/timeline/stocks.py` | 1,025 | ledger and placement |
| `napkin/engine/timeline/saved.py` | 1,086 | save and restore of engine state |
| `napkin/engine/timeline/checkpoints.py` | 460 | breakpoints, stops, edits, engine version |
| `napkin/program/record.py` | 459 | record data, `Record.within` |
| `napkin/program/checkpoint.py` | 348 | checkpoint data and text format |
| `napkin/store.py` | 612 | run store |
| `napkin/session.py` | 394 | session, log replay |
| `napkin/commands/play.py` | 386 | presentation only |

| Measurement | Result |
|---|---|
| DC: resume from saved state at the first stop before `Utility.controls_back.step[0]` (155.4375 h) | refused with `CheckpointError` (finding 1) |
| DC checkpoint text | 1,549,087 bytes; `dumps` 543 ms; `loads` 149 ms |
| `examples/reservoir` checkpoint | 16,247 bytes; restore 8 ms; the prefix run 0.13 s; the restored, in-place and replayed records are equal |
| DC profile (63.9 s profiled): `Stocks.physical_face_net` | 3,767 calls, 9.05 s, 14.2% |
| Same profile: `Stocks.point` | 46,870 calls, 5.40 s, 8.5% |
| Same profile: `Recorder.boundary`; `check_budget` | 0.65 s (1.0%); 0.000 s |
| Budget contract: a run with a limit against `full.within(limit)` | equal records for 16 limits on five models (DC at 48 h included) |
| Ledger denominators on five models | at most 86 bits; all 133 DC balances have the form 2^a·5^b |
| DC record | 6,478 pieces, 866 with a `Fraction` value |
| DC at 48 h: one `read()` of one value | 283 ms; a new `Reader` alone costs 92 ms |
| `import napkin.store` | 0.585 s; the store's code digest 0.61 s; the checkpoint's engine hash 0.004 s |
| `.cache/runs` of this checkout | 1,535 entries and 1,535 lock files |

## 2. Top findings

### 1. Resume from saved state fails on a catalogue model; two resume mechanisms give different outcomes (E, A). VERIFIED

**Evidence.** On DC, `Run(plan, (Breakpoint('Utility.controls_back.step[0]'),)).run()` stops at 155.4375 h. `Run.restored(plan, checkpoint)` then raises: "the checkpoint does not resume: its saved state does not make its state again (values: [221]: [1]: 2.4938190029934047e-08, not 5.474051241762936e-08)". It does so in memory and after `dumps` and `loads`, in unpatched code (`checkpoint2_dc.log`; `exp_checkpoint2.py` reproduces it in about 30 s). `napkin play --from`, `Session.load` and `timeline.resume` all pass through `Run.restored` (I did not run the CLI).

**Cause.** `Run.opening_levels` is not saved. A moment sets it when it places stocks (`run.py:1236`), and `Way.accepted_level` reads it (`way.py:394-396`). The saved run section has no such field (`saved.py:270-297`). `restore` fills it only from a saved arrival (`saved.py:789-791`), and `at_stop` saves none on its short path (`saved.py:194-199`). In the live run the stock `fairfax_water.finished` has the opening level 5.474e-08, the face of its resting row, so `RestingAmounts.amount` (`stocks.py:941`) corrects two legs by about −1.5e-08 each. In the restored run `accepted_level` gives the trajectory level 9.343e-08, and the correction does not apply (`checkpoint3b_dc.log`, `checkpoint4_dc.log`).

**Why this can happen.** `saved.py` lists the state of each engine class field by field: `save` (:249-384), `_instance_fields` (:519-694, one `isinstance` branch per method), and `restore` to `_made_fields` (:710-1086). It reads private fields of the solver (:403-425) through the private import `scipy.optimize._highspy` (:55). Nothing reports a state that the list misses, except the comparison of the logical state (`checkpoints.py:393-398`).

**Two mechanisms.** A restore gives a run that differs from the uninterrupted run: other solver steps, one or two more pieces for each value, and possibly an earlier budget stop (`docs/language/numerics.md:283-298`). `Session(program, configuration, log=log)` and `play` (`napkin/session.py:125-137`, `:200-235`, `:383-391`) instead run the program again from 0 h, apply the edits of the log and check each stop (`_waits`, :237-250). That repeats the first run, and the contract says that a repeated run agrees "bit for bit" (`docs/language/numerics.md:277-278`). The engine version is a hash of every engine source file (`checkpoints.py:56-72`), so saved state never survives a change of the code.

**Recommendation.** The owner decides, because `docs/engine/README.md:365-369` names the saved state as a part of a checkpoint.
- Keep the saved state: save `opening_levels`; let each class declare its saved fields, so that a test can compare the declaration with the fields of the object; add catalogue models to the `@break` cases of `tools/verify.py:168-180`. Size: small. Risk: low.
- Or keep one mechanism: a checkpoint file holds the configuration, the log and the expected logical state, and `resume` replays it. This deletes about 880 lines of `saved.py` (all but the record projection in `at_stop`), `Run.restored`, `Breaks.restored` and the restore hooks of the methods. A resume in a new process then runs the prefix again. Size: large. Risk: medium, because the file format changes. Guard: the log tests of `tests/test_session.py`.

### 2. A stock has two sources of truth, and a subsystem reconciles them (A, B). Costs VERIFIED; the link to known issue 15 SUSPECTED

**Evidence.**
- The code says it: "The ledger and a method's trajectory agree only to the last places, and platforms round those differently" (`stocks.py:31-35`). On DC, one stock has three values at one instant: 5.47e-08 (ledger with its resting correction), 2.49e-08 (raw books) and 9.34e-08 (trajectory). All are roundoff of 698,019,971.28 − 345,181,323.39 − 352,838,647.89. Finding 1 fails on this difference.
- The first table below lists the code that only reconciles. Each way also carries reconciliation state that is read with `getattr`: `certified`, `donor`, `adjustments`, `resting`, `resting_rates` (`way.py:223-249`).
- This code runs inside the rate functions of four methods: `sparse.py:974`, `napkin/engine/continuous/fields.py:256`, `declared.py:1385` and `:1743`, `lines.py:240`. On DC it takes 14.2% of the profiled run, almost all in `_over_capacity`, which evaluates a capacity formula at each call (`stocks.py:586`). Each read of a stock sums `way.transferred` in Fractions (`stocks.py:230-251`): 8.5%.
- The amounts are exact images of approximate floats (second table below).
- `LEDGER_PROBE` (`stocks.py:36`, used at :694 and at `run.py:611`) is a global for tests in production paths. Five test files set it.
- Both messages of the second symptom of known issue 15 come from this layer: `stocks.py:392-395` and `:553-555`.

| Reconciliation code in `stocks.py` | Lines |
|---|---|
| `ContactInterval` | 54-112 |
| `faces`, `_feasibility`, `_corrects_integral` | 284-473 |
| `physical_face_net`, `admits_rates`, `_flow_limits`, `_over_capacity` | 475-623 |
| `face_shares`, `adjust` | 625-687 |
| `_failure_balance_time`, `project` | 713-755 |
| `_contact_factors` (Gaussian elimination in Fractions) | 758-783 |
| `RestingRates`, `RestingAmounts` | 786-961 |
| `_incidence_effects`, `_connected_placements` | 964-1025 |

| Source of an exact amount | Where |
|---|---|
| `rational()`: the decimal `repr` of a float | `napkin/core/units.py:102-111` |
| `Fraction.from_float` for moving amounts, a second convention | `napkin/engine/continuous/transfers.py:506` |
| `certified_amount`: a quadrature to `epsrel=1e-13`, then sums in Fractions | same file, :114-135 |
| Held amounts: a decimal context of 1,300 digits | same file, :195 |

**What exactness buys.** It buys books that balance as an identity, and stage arithmetic that is exact in decimals (changes 31 and 32). It buys neither accuracy nor independence from the platform. The denominators stayed bounded in each run that I made.

**Recommendation.** The owner decides, because change 10 keeps conservation exact and change 29 rules on placement.
- Small step, within the contract: `admits_rates` (`stocks.py:513-514`) only sees rate corrections of at most 32 units in the last place of the traffic (`:497`, `:841-845`). Let it admit them by their size. Rule 4 of change 29 allows this: "A failure needs a material breach". The capacity evaluations then leave the rate functions.
- Large step, a change of the contract: one source of truth. The level that the method holds is the balance, and the books are float sums with a recorded conservation residual. This removes the code of the first table, the hooks in four methods, `LEDGER_PROBE` and both error messages.

Risk: high, because each record with a contact changes in its last places. Build a prototype on a copy first and compare the catalogue. Guard: `tests/engine/test_ledger_roundoff.py`, `tests/engine/test_port_invariance.py`, `tools/verify.py`.

### 3. Compatibility code for formats that cannot arrive (C). VERIFIED

`timeline.resume` and `Session.restored` refuse a checkpoint of another engine hash (`timeline/__init__.py:76-79`). `loads` reads only `napkin checkpoint 2` (`napkin/program/checkpoint.py:75`, `:331-348`). A store entry of another format is a miss (`napkin/store.py:436`). The changelog calls the engine unreleased. Section 3 lists each shim. Delete them, and correct the docstring at `napkin/program/record.py:68-69`: it promises a fallback that :396-398 refuses.

### 4. The Reader rebuilds the plan at each read and fits with other tolerances than the run (A, E). VERIFIED by reading and timing; the effect of the tolerances SUSPECTED

- `read()` makes a new `Reader` at each call (`record.py:2481-2489`). A Reader makes a plan and replays the trace (`_plan_of`, :1955-1962). `_fit` makes a second Reader (:2215-2216), and `named` makes another plan (:1917). `Session.view` calls `read` for each view (`napkin/session.py:300`).
- The manifest holds only the comparison factor. `_plan_of` sets `Numerics(rtol=factor, atol_factor=factor)` (:1958). So `Reader._fit` takes the default `crossing` (:2234) and `Numerics().atol_factor` (:2248), whatever the run used. The Recorder takes the values of the run (:1378, :1429).

**Recommendation.** Put the `Numerics` of the run in the manifest, keep one plan per record, and let callers keep a Reader. Size: small. Risk: low. Guard: `tests/engine/test_elapsed_recording.py` and the readings of `tools/verify.py`.

### 5. The run store has two definitions of the engine code, and leaks (A, E). VERIFIED

| Defect | Evidence |
|---|---|
| Two definitions of "the engine code" | Checkpoints hash each `*.py` of `engine/`, `program/`, `core/` (87 files). The store follows static imports with `ast` (`napkin/store.py:202-297`, 80 files) and pays 0.6 s at each import. It leaves out seven files that one run does not import, for example `napkin/engine/study.py`, `napkin/engine/report.py` and `napkin/program/build.py` |
| A dependency is missing from the key | `qdldl` (`napkin/engine/solve/distance.py:73`) is not in `_environment` (`napkin/store.py:321-336`) |
| Lock files are never removed | `_files` (:489-497) lists entries and programs only |
| Each save reads the size of each entry | `_limit_size` at :469 |
| Entries are pickles | :428; the checkpoint format reads only listed records |
| The docstring contradicts the key | :21-22 says stops are "no part of the key"; `key` encodes them (:394); `tests/test_store.py:248` asserts it |
| `program_digest` exists twice | `napkin/store.py:353`, `checkpoints.py:83-86` |

**Recommendation.** Use one digest of the three folders for both purposes, add `qdldl`, delete a lock with its entry, and correct the docstring. About 100 lines less. Risk: low. Guard: `tests/test_store.py`.

### 6. The Recorder has three jobs and two copies of the fitter (A). VERIFIED

- `Recorder` (`record.py:620-1477`) has about 28 incremental fields. Five are made outside `__init__`. `projection()` (:668-688) copies nine of them by hand. `formula()` (:1329-1453) has 125 lines and 11 parameters.
- I count about 15 kinds of piece or fitting path. `_fitted_one` (:373-421) is a scalar copy of `fitted` (:228-284). `collocated` uses the private `scipy.integrate._ivp.radau.C` (:115).

**Recommendation.** Measure what the scalar copy saves, then keep one fitter. Separate raw storage, fitting and counting. Size: medium. Risk: low; the records of `tools/verify.py` guard it.

### 7. The budget of pieces is counted in two places, and only synthetic cases verify it (A, coverage). VERIFIED

- The contract: `Record.within(limit)` gives "the same cutoff, trace and pieces as a run with that limit" (`docs/engine/README.md:278-307`). It held in my 16 trials.
- The count exists twice. `Record.within` counts the charged pieces of the named histories (`napkin/program/record.py:389-446`). The run keeps its own count (`check_budget`, `_counted`, `_total`; `record.py:785-798`, `:931-936`, `:968-969`, `:988-992`). An assertion guards their agreement: "a committed overrun must exceed the piece budget" (`record.py:781-782`). Two more places know the rule: `checkpoints.py:193-204` and `napkin/session.py:220-230`.
- Coverage. Only Python code can set `request.pieces`: no CLI flag exists, and `napkin/model/compile.py:139` builds `Request(scenario.horizon)`. 14 test files and four fixtures of `tools/verify.py:162-177` set it. No catalogue check does.
- Its time cost on DC is small. I did not measure again the 200-cell case of `docs/design/measurements.md:320-330`.

**Recommendation.** Keep the feature. Let the run's check call the counting function of `within`, with `_total` as the cheap first test. Add the equality of the contract to the catalogue checks. Size: small. Risk: low.

## 3. Dead code and backward compatibility

| Symbol | Where | Evidence of non-use | Who still references it | Safe to delete? |
|---|---|---|---|---|
| `Stocks.restore_missing` ("Older checkpoints posted some stocks lazily") | `stocks.py:203-223` | Each ledger opens when its stock enters the run (`run.py:447-448`, `occurrences.py:176-178`), and `save` writes them all (`saved.py:281-283`). Instrumented on a reservoir round trip: one call, nothing changed | `saved.py:769`; `docs/engine/owners.md:129` | Yes |
| Default of `Checkpoint.stops`, and `checkpoint.stops or (stop,)` | `napkin/program/checkpoint.py:183`; `checkpoints.py:400` | The only constructor in the repository (`checkpoints.py:342-353`) always passes a tuple that is not empty | `napkin/session.py:176` | Yes; make the field required |
| `Manifest.check_times = None` ("Older records have no check clock") | `napkin/program/record.py:266` | The recorder always writes it (`record.py:1173-1181`); `within` raises on None | A throwaway manifest at `record.py:931`; tests | Yes, with `()` as the default |
| Fallback of `Reader._changed` ("Earlier records have only displayed pieces") | `record.py:2398-2411` | Only two tests build such a record by hand (`tests/engine/test_elapsed_recording.py:73-90`). No production code stores a record outside a checkpoint or the store | none | Not yet. SUSPECTED reachable when a record of chosen keys holds the value but not its `elapsed` (`record.py:1166`). First make that case an error |
| Tolerant reads of keys that `save` always writes | `saved.py:890-907`, `:925`, `:821`, `:903-904`, `:912` | `save` writes them at `saved.py:462` and `:501-514` | none | Yes |
| Special case for an empty `Manifest.unchecked_time_rates` | `napkin/program/checkpoint.py:293-294` | It keeps an earlier text form; no other format is read | none | Probably; check the checkpoint texts of `tools/verify.py` |
| `LEDGER_PROBE`, `probed` | `stocks.py:36`, `:48-51`, `:694`; `run.py:611` | Its own comment: "Zero in every real run" | `tests/engine/test_ledger_roundoff.py:63`, `tests/engine/test_port_invariance.py:411`, three scenario tests | No; it is a test hook that finding 2 would retire |

A whole-word search for each top-level name of the eight files found none without a production reference.

Paths of the stated contract that only synthetic cases reach (coverage risks, not candidates to delete):

| Path | Contract | Who reaches it | State |
|---|---|---|---|
| Resume from saved state | `docs/engine/README.md:365-396` | tests with small sources; four fixtures (`tools/verify.py:168-180`) | Fails on the one catalogue model that I tried |
| Budget of pieces | `docs/engine/README.md:278-307` | 14 test files; four fixtures (`tools/verify.py:162-177`) | Held in my 16 trials |
| Edited runs in the store (`log` of `key` and `run`, `napkin/store.py:377-401`, `:544-580`) | `docs/engine/README.md:414` | `tests/test_store.py:227-250`, `tests/test_session.py:378-381` | Not tried |

## 4. Cross-cutting observations

- **State that no class declares.** `stocks.py` and `saved.py` probe the concrete method with `getattr(way, 'donor' | 'declared' | 'faces' | 'arrival_rates' | 'certified' | 'adjustments', None)` (`stocks.py:293`, `:499`, `:526`, `:635`; `saved.py:494-514`). `Stocks.install` reads `self.coordinates`, which only `place` creates (`stocks.py:270`, `:277`). A serializer cannot list state that nothing declares.
- **Three canonical encoders**: `value_bytes`, `encode` in `napkin/program/checkpoint.py`, and `_encode` in `napkin/store.py:154-199`.
- **Exact values reach the public record**: `Piece.at` computes in Fractions (`napkin/program/record.py:170-194`).
- **Documents behind the code**: `napkin/store.py:21-22`, `napkin/program/record.py:68-69`, `docs/engine/owners.md:129`.
- **Private imports of SciPy** at `record.py:115` and `saved.py:55`; the project allows `scipy>=1.18,<2`.
- SUSPECTED: `admits_rates` reads a capacity at `run.now` (`stocks.py:514`), not at the time of the rate evaluation that asked.

## 5. Not covered

- I tried resume on one catalogue model at one breakpoint. I did not check the other run fields that `save` omits (`bare`, `arrival_limits`, `arrival_through`).
- I built neither step of finding 2, nor the replay format of finding 1.
- I did not show a changed result from the tolerances of the Reader, test the fallback of `Reader._changed` with chosen keys, or try to make denominators grow with shares that are not decimal.
- I read the restore hooks inside `sparse.py`, `declared.py` and `component.py` only where the area files call them.
- The search for unused methods by attribute timed out, and the shallow clone (58 commits) did not let me date the shims.
