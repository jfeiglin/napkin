# Review e1: the core of the timeline

This page is the report of one reviewer of the [audit of December 2026](../README.md), as the
reviewer wrote it. The engine was at commit `3cefe5f`. The page is evidence, not a page of the
documentation: it does not follow the writing style of the project. A path that starts with
`scratch/` names a working file of the audit that the repository does not hold.

Reviewer e1-timeline-core, HEAD 3cefe5f. Read completely: the 14 files of the table below (5,183 lines).
A bare file name is in napkin/engine/timeline/ ; "R/" is the root of the repository.
Every statement is VERIFIED (read or run) unless it says SUSPECTED. Shipped models are examples of cost and of coverage only, never a reason to delete a general path.
Scripts and logs: scratch/work/e1-timeline-core/
Notes with all evidence: scratch/notes/e1-timeline-core.md

## 1. AREA SUMMARY

`run()` is `Run(Plan.of(program, configuration)).run()`. `Run.__init__` (run.py:148-195) creates nine collaborators: Recorder, Stocks, Clock, Breaks, Chance, Ways, Occurrences, Triggers and Moment. All but Clock keep `run`, so each reaches all the others. `Run.loop` (1078-1088) alternates two steps. `next_moment` (1116-1247) runs the installed methods to the next event, groups nearby stock contacts into the moment and places the contacted stocks. `Moment.rounds` (moment.py:425-474) then repeats a round: the due stages commit one by one, `settle` (918-927) rebuilds the connected sets that the round touched, then delays and conditions run. `Ways` registers and builds the installed sets, and `Way` is the base class of the six methods.

| File | Lines | Role | Verdict |
|---|---:|---|---|
| napkin/engine/timeline/run.py | 1,324 | `Run`: values, writes, lifecycle, `next_moment` | god object (F2, F5, F6) |
| napkin/engine/timeline/moment.py | 1,162 | `Clock`, `Tx`, `_Savepoint`, `Moment`, near-ties | sound core; undo by hand (F2) |
| napkin/engine/timeline/occurrences.py | 744 | live events, delays, frozen allowances, static stage effects | F7 |
| napkin/engine/timeline/ways.py | 661 | registry of sets, rebuild, deadlines | knows each class (F1, F3) |
| napkin/engine/timeline/way.py | 442 | `MovingTransfers`, `Way` | not the interface (F1) |
| napkin/engine/timeline/chance.py | 315 | draws, moments of distributions | sound |
| napkin/engine/timeline/pools.py | 93 | `Csr`, `Pool`, `Keys` | sound, used |
| napkin/engine/timeline/trees.py | 87 | `Pairwise` sum tree | sound, used |
| napkin/engine/timeline/contacts.py | 86 | contact batch, `put_bounds`, `put_lines` | writes method internals (F1) |
| napkin/engine/timeline/__init__.py | 82 | lazy exports, `run`, `resume` | sound |
| napkin/engine/timeline/reads.py | 78 | `Reads`, `lazily` | sound, used |
| napkin/engine/__init__.py | 51 | exports | sound |
| napkin/engine/timeline/rate_scope.py | 46 | `clock_rates` | sound, used |
| napkin/engine/errors.py | 12 | `SimulationError` | failures carry data as loose attributes (F2) |

## 2. TOP FINDINGS, BY IMPACT

### F1. The `Way` base class is not the interface of a method (A)

| Fact | Evidence |
|---|---|
| What all six classes implement is declared nowhere | `answers_at`, `begin`, `cut`, `level_at`, `linear`, `peek`, `rate_at`, `snap`, `step`, `timing_events`, `retire`; `__init__` has three signatures, so `Ways.build` constructs each class by name (ways.py:594-629) |
| Seven base hooks have one overrider | `records_on_arrival`, `has_unrecorded`, `record_accepted`, `observe`, `incoming_rates`, `lookahead` (Sparse); `held_region` (Component); way.py:196 says "(Sparse only)" |
| Five base hooks serve only the three moving methods | `breaks`, `commit_through`, `record_through`, `detected_switches`, `incoming_level` |
| The moving methods share members that nothing declares | `_clock_bounds`, `_pending_amount`, `drift`, `motion`, `finish`, `refresh` |
| Three classes override none of the 40 base members | Family, Lines, DeclaredWay |
| The base probes for attributes that only some subclasses set | ten times: way.py:31, 141, 231, 237, 248, 254, 299, 302, 314, 325, for example `getattr(self, 'donor', None)` |
| Callers ask which class they hold | ways.py:117, 287, 449, 655, 657; run.py:610, 1271; triggers.py:773, 1073, 1081, 1245; stocks.py:293, 464, 499, 526, 635; 16 `isinstance` checks in saved.py |
| A helper writes method internals | contacts.py:62-86 sets `way.y`, `since`, `slope`, `version` and pops `way.due` |
| The method of a set is chosen twice | `Plan.connect` (plan.py:3008-3026), then `Ways.build` turns a set into SPARSE or joins sets into one Sparse instance (ways.py:555-563, 582-603) |
| One amount carries five corrections | `raw_transferred` (way.py:230-249) |

Why it matters: the central seam of the engine has no contract. Each special case of one method becomes a hook in the base or a type check in a caller.

Change: declare the 11 operations as abstract, with one constructor signature. Move the hooks of the moving methods into `MovingTransfers`. Make the transfer ledger (about 120 lines of `Way`) an object that a method owns. Replace type checks with class attributes. Rough size: 300 lines touched, 60 removed. Guards: R/tests/engine/test_checkpoints.py and `python -m tools.verify`.

### F2. `Run` is a god object, `run.now` is a global, and the Plan is run state (A, E)

| Fact | Evidence |
|---|---|
| Size of `Run` | 1,145 lines, 47 attributes, 66 methods: 31 read values (about 500 lines), 13 write, 14 run the lifecycle, 8 keep time; five only forward (run.py:757, 793, 796, 1046, 1097) |
| Everything reaches it | about 760 `run.` references in other timeline files (moment.py 134, saved.py 122, stocks.py 92, triggers.py 83, occurrences.py 76) |
| The methods move `run.now` while they integrate ahead | ten sites: sparse.py:1623, 1625, 1643, 1685, 1778; declared.py:1472, 1829, 1881, 2031; lines.py:412. run.py:154: "also carries the time of a numerical trial for diagnostics" |
| `Run.value` depends on it | default of `t`, and `t == self.now` at run.py:589, 608, 612, 614 |
| Other state of `Run` written from outside (restore aside) | assigned: `limit` (moment.py:473), `waiting` (moment.py:939), `accepted` (occurrences.py:678), `contacts`, `bound_at` (ways.py:441, 445); changed in place: `changed`, `env`, `moved`, `published`, `scales`, `bounds`, `sizes`, `frozen`, `consumed`, `unchecked_time_rates` |
| Private reaches across objects in my files are few: the coupling is public | 5: run.py:895 `plan._end_points`; moment.py:271, 301 `recorder._wanted`; moment.py:616 `plan._step`; occurrences.py:66 imports `_statements` |
| `Ways` keeps 16 registries that must stay in step | ways.py:80-94; `retire` unpicks ten of them by hand (ways.py:472-492) |
| Run-time code mutates the Plan and logs it for a restore to replay (`plan.log`) | run.py:409, 416-419, 851-854, 882-898, 971; ways.py:426-428; moment.py:588, 616, 907; occurrences.py:131, 169, 227-228, 739-740 |
| A failed commit is undone by hand in four objects | `_Savepoint`, moment.py:258-330 (recorder, stocks, run, plan) |
| Failures carry data as loose attributes | stocks.py:396-402; occurrences.py:670-672; `_go` chooses its rollback with `hasattr` (run.py:1063-1073) |
| Broad handlers around reads through `run.value`, which runs method code | moment.py:551 (near-ties of a test) `except (ExpressionError, ArithmeticError, LookupError): near = ()`; occurrences.py:348, 714 also catch ValueError and LookupError |

The last row is a SUSPECTED risk: such a handler can turn an engine bug into a model answer. I did not demonstrate a masked bug.

Change, in this order: (1) pass the trial time, so that nothing outside Run writes `run.now`. (2) Keep the plan state that changes in an object that the run owns; the savepoint becomes a copy. (3) Move the 31 read methods to one object. (4) Give failures typed classes.

### F3. A rebuild repeats the whole start decision, often for nothing (A, F)

Path: `settle` -> `_region` (moment.py:929-981, a fixpoint that calls `plan.connect` on each pass, line 964) -> `restart_at_moment` (ways.py:406-455) -> `retire` (457-493) -> `build` (495-632, always new instances) -> `_hold` (650-661).

Example: the prototype (one Sparse set of 67 stores and 42 flows), half a year, 5 builds.

| Part of one build | ms | Share |
|---|---:|---:|
| `Plan.connect` | 3.9 | 1% |
| `Ways.retire` | 0.9 | 0% |
| `Sparse.__init__` | 27 | 6% |
| `prepare_clock_rates`, `begin` | 1.3 | 0% |
| first `publish` (ways.py:661) | 427 to 452 | 94% |
| `Ways.build`, total | 456 | 100% |

- The first `publish` runs `Sparse._start` -> `_decide` -> `_sides` -> `integrate.far_sides`: 60 to 70 evaluations of the whole network, the price of five Radau steps.
- This agrees with R/docs/design/measurements.md:352-353: 9 s for 87 builds is 103 ms a build.
- For any model: the new instance takes nothing from the retired one (flags, sides, selection), and `rounds` settles once per round (moment.py:463), so a set that two rounds touch is built twice at one instant.
- In the example, 3 of the 5 decisions were never used. Two instances were retired in the next round of the same instant, and one was built at the horizon. Nothing read their answers or asked them for a rate, a level or a step.
- The two ideas that measurements.md:368-373 records as not adopted do not touch the decision.

Change: (a) decide late. `Sparse._start` already lets the first reader decide (sparse.py:1122-1145); only `_hold` forces it. SUSPECTED safe: a model whose next round reads a rate would decide at that read. One point needs a ruling: a share that cannot be decided and that nothing reads would no longer stop the run. (b) When the membership is unchanged, start `far_sides` from the sides of the retired instance. (c) Leave construction alone (6%). Guards: R/tests/engine/test_round_rate_reads.py, test_stale_rates.py and `tools.verify`.

### F4. Placement keeps one stock level in two places; where it cannot reconcile them, the run stops (A, B)

Size: contact grouping and placement take about 474 lines of my files (run.py 166, way.py 95, contacts.py 86, ways.py 60, occurrences.py 43, moment.py 24), about 730 of the 1,025 lines of stocks.py, 120 in triggers.py and 110 in declared.py.

Mechanism: a stock has an exact ledger of posted leg amounts and a float trajectory in its method. The method locates a contact on the trajectory. `Stocks.faces` (stocks.py:284-409) then computes how far the ledger misses the target and posts a signed correction to the incident legs. stocks.py:551-552 refuses, by an exact rational comparison, a correction that is not proportional over all legs of one flow. If a refused miss is larger than the band, stocks.py:387-403 stops the run.

Known issue: this is the second symptom of "A store cannot slide on its bound". R/prototypes/cyber_workforce_sketch/sweep-uplift.csv:274 records: "incompatible crossing levels of cna_accessed.operations at 89917 h: cna_accessed.operations targets 0 from 3.7649995125676329e-09. the placement at 89917 h would split the served fraction of cna_preparation.work". Six sweep files record seven such stops, for misses of 1e-9 to 4e-8 of a unit. Change 29 says "A failure needs a material breach".

Root cause, SUSPECTED: the two representations. One setting, `rtol` = 1e-9, is both the tolerance of integration and the factor of the band (R/napkin/program/config.py:99-105; plan.py:526), so the two levels can differ by more than a band. I did not reproduce a failing run.

| Example run | Located targets | Largest miss / band | Corrections refused |
|---|---:|---:|---:|
| R/examples/reservoir | 1 | 1.9e-8 | 0 |
| R/scenarios/heat_wave_blackout | 5 | 7.5e-10 | 1 |
| R/scenarios/water_controls_wipe/variants/washington_dc | 19 | 6.8e-5 | 14, the run goes on |
| R/scenarios/iv_fluid_shortage | 5 | 0 | 0 |
| prototype sweeps (7 recorded stops) | 7 | above 1 (stocks.py:376, 387) | 7, each stops its run |

Could a simpler rule delete the machinery?
- "A contact is always its own moment" would delete about 200 lines (`coalesced_clock`, `separate_contacts`, the cutoff loop of `next_moment`, `Clock.separate`, `ContactInterval`). It contradicts the amendment of change 27: whether a contact 1e-9 h from a scheduled stage runs before or after it would depend on roundoff. Not recommended.
- "Never correct, only check the band" is wrong alone: where the two levels differ by more than a band, the correction keeps the status consistent. It becomes right after one change of design, which I propose and did not test: locate the contact on the booked level, so that a miss is roundoff by construction. The correction is then a rounding, and about 650 to 900 lines can go (`faces` and its helpers, `Way.correct`, the resting corrections, `Occurrences.placement`, the placement branch of `_go`). The contract loses nothing: change 29 calls exact placement "a preference". The tests of exact landing need new statements (R/tests/engine/test_contact_transfers.py, test_threshold_transfer_placement.py, test_resting_stock_incidence.py, test_placement_capacity.py).

### F5. One read of a stock has seven sources, chosen by ambient state (A, E)

`Run.value` (run.py:574-641) answers a stock from the writes of the stage, `written`, the ledger, `bound_at`, `opening_levels`, the trajectory or `env`. It reads the ledger only when `t == self.now == self.accepted`, no trial is open and the phase is not `settle` (608-611). So one read gives two numbers that differ in the last places, by caller and phase. stocks.py:31-36 says so: the test-only `LEDGER_PROBE` sits on this path because "The ledger and a method's trajectory agree only to the last places". Same cause as F4.

### F6. `next_moment` does three jobs and returns through attributes (A, D)

It has 132 lines. The condition `at < moment and independent and not self.clock.within(at, moment)` is written twice (1141, 1146) and twice more in variants (1133-1138, 1157-1158). The function hands 13 results to later calls through attributes, among them `clock.separate`, `arrival_through`, `arrival_limits`, `contacts`, `bound_at`, `consumed`, `opening_levels` and `arriving`. Eight functions in six files read them (`finish_arrival`, `Moment.rounds`, `restart_at_moment`, `Run.value`, `Way.accepted_level`, `Stocks.install`, `Sparse._decide`, `Clock.due`). Change: return one `Arrival` value, and split grouping, event stepping and placement.

### F7. One rule in two forms; the second runs almost only in synthetic tests (A, coverage risk)

"Which sets can a change touch" exists twice. `Moment._region` (moment.py:929-981) computes it from what a round changed. occurrences.py:381-477 (`scheduled_changes`, `condition_changes`, `_stage_effects`) and ways.py:301-356 (`schedule_deadlines`, `scheduled_sets`), about 160 lines, predict it from the text of future stages. The only reader of the prediction is sparse.py:1528, in the branch 1534-1551 that prepares a step past the next moment (`_local_trial`).

Coverage: local trials ran 0 times in 227 prepared steps (heat_wave_blackout), 0 in 51 (prototype, half a year) and 3 in 248 (washington_dc). With every scheduled change made a deadline of every set, the first two runs had the same numbers of steps, evaluations and trace entries. The tests that reach the path are R/tests/engine/test_sparse_prefix.py and test_solver_guard.py. No document mentions the deadlines or their gain.

Change: keep the path. Derive both forms from one function, add verification cases in which independent sets step at different rates, and record the gain in measurements.md.

### F8. Change 27 is implemented cleanly; only names are left over (C)

State: `Run.published`, `Ways.sampled`, `Ways.moving_solvers`. Code: `Way.publish` (way.py:417-442), `Ways.shared_value`, `opening` and `sample_at_stop` (ways.py:122-147), the branch at run.py:588-603, `_is_derived` (648) and `Occurrences.delays`. No stale-rate error of changes 25 and 26 survives. Leftovers: occurrences.py:21-24 cites change 26, and R/tests/engine/test_stale_rates.py tests change 27 under the old name.

### F9. The small modules are sound (question 6)

pools.py, trees.py, reads.py and rate_scope.py are small and used in production. chance.py is sound; `paused(record)` (248-252) does not belong in it. My files hold one hard-coded tolerance: occurrences.py:583 `brentq(excess, a, b, xtol=1e-14)`, while the other crossings use `Numerics.crossing` (1e-8 h).

## 3. DEAD CODE / BACK-COMPAT TABLE

| Symbol | Where | Evidence of non-use | Who still references it | Safe to delete? |
|---|---|---|---|---|
| `booked_through` (three properties) | way.py:124-127, 173-176; sparse.py:1411 | vulture; no reader in napkin/ | tests only: R/tests/engine/test_checkpoints.py:486, test_switch_segments.py:707, test_accepted_transfers.py:87, 92; docstrings way.py:126, 157 | Yes, with 4 test lines |
| `record` of `Way.advance` | way.py:198-202 | no caller passes it (sparse.py:1768, 1888; declared.py:2003; ways.py:465) | none | Yes |
| `incoming` of `Stepped.place` and `name_at` | run.py:133-142 | no caller passes it (record.py:1237; sparse.py:392, 1219; family.py:95; component.py:549; run.py:741) | none | Yes |
| third item of the result of `next_moment`; `met` of `Moment.at` | run.py:1180, 1247; moment.py:409-415 | always `set()`; the docstring at run.py:1118 still describes it | run.py:1087; R/tests/engine/test_solver_guard.py:145, 189, 235, 345, 353 pass the tuple on | Yes |
| `Ways._check_continuation` | ways.py:76, 409-412, 446-454 | set only by tests | R/tests/engine/solver_guard.py:75; test_solver_guard.py:70, 115 | Move into the test helper |
| fallbacks for a missing `breaks` | occurrences.py:563, 599; triggers.py:902 | `Way.breaks` is on the base (way.py:178-181) | none | Yes |
| `Ways.publish` | ways.py:119-120 | only forwards to `instance.publish` | ways.py:135, 141, 147, 661; run.py:1185 | Inline |
| `Run.held` | run.py:757-759 | returns `self.value(name)` | component.py:405 | Inline |
| `Run._given` | run.py:996-998 | copy of `Ways._given` (ways.py:398-402) without the stores | run.py:985, 992 | Merge |
| `Run.prepare(now=True)`, `_now` | run.py:942-994 | a second start that `run()` never takes | R/napkin/dynamics/field.py:181 (public API); 13 test files | No |
| error "a rate that moves, read by a set built again without its own set" | ways.py:565-568 | no test, no document; `_region` adds these producers first (moment.py:974-977) | none | SUSPECTED unreachable; make it an assertion |
| error "connected sets that read one another's actual rates" | ways.py:520-525 | reachable (scratch probe cycle_probe.py), but no test matches its text | none | Keep and test; it is a static property that the Plan could refuse |
| citation of change 26 | occurrences.py:21-24 | change 27 replaced the ruling; the rule itself stays | none | Reword |
| `LEDGER_PROBE`, `probed` | stocks.py:31-51; run.py:611 | "Test-only ... Zero in every real run" | R/tests/engine/test_ledger_roundoff.py | For the stocks reviewer |

None of the 14 files has a version shim, a reader of an old format or an alias.

## 4. CROSS-CUTTING OBSERVATIONS

- Local sharing: in the half-year run of the prototype at HEAD, `Instant._general` (network.py:1147, the way to `selection.select`) ran 1,299 times with 6,275 HiGHS programs: 4.97 s of 7.48 s. measurements.md:343 reports 0 calls at 21fa815. Since then the engine has 2 commits and the model of the prototype 18, so the published figures no longer describe HEAD. Cause not determined.
- Persistence: the 16 `isinstance` checks of saved.py are the cost of F1.
- Stocks: F4 and F5. `Stocks.install` reads `getattr(self, 'coordinates', (None, {}))` (stocks.py:277), state that `place` creates on first use.
- The sweep files of the prototype record 16 stops: 8 by "local sharing has no rates that hold", 7 by placement, 1 by "Integration made no progress".
- Two integrators run moving sets, chosen by shape and by `len(stores) <= 150` (plan.py:202, 3015-3026), and `Ways.build` can move a set into Sparse (F1). Whether one set gives the same answer on both is a question for the component and sparse reviewers.
- Tests: 13 files start a run through `Run.prepare()`, which builds the sets before the setup. A real run never starts so.
- cProfile gives wrong cumulative times here (the generator trampoline `walk.walked`). I used wrapper timers.

## 5. NOT COVERED

- The full 5-year run of the prototype. The permission system refused both attempts to start it in the background, and I did not retry. Timings come from quarter-year and half-year runs under the 60-second limit. The load of the machine doubled between my runs, so compare counts and shares, not seconds.
- I ran no test (rule of the brief).
- Why the ledger misses by more than a band in the sweep stops: this needs a run of 10 to 20 years.
- The internals of `integrate.far_sides`, of the helpers of `Stocks.faces` and of saved.py.
- ways.py:565-568: I did not prove it unreachable.
