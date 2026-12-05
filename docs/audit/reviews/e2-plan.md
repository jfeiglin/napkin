# Review e2: the plan

This page is the report of one reviewer of the [audit of December 2026](../README.md), as the
reviewer wrote it. The engine was at commit `3cefe5f`. The page is evidence, not a page of the
documentation: it does not follow the writing style of the project. A path that starts with
`scratch/` names a working file of the audit that the repository does not hold.

## e2-plan: the plan and collections

### 1. AREA SUMMARY

`Plan(program, configuration)` turns a checked program into what the engine runs: engine names for values of 12 kinds, flows, legs and endpoints, connected sets each with a method (`Connected.way`), triggers, declared solvers and comparison scales. `collections.py` evaluates reductions, keyed reads and dynamic collections. `region.py` holds the branch signs and the selected keyed rows of one Sparse or MovingDeclared segment.

The plan is not a finished compile product. The run adds occurrences, redefinitions, allocations, endpoints and lazily named stage expressions to it, and logs each change. Checkpoints and record readers replay that log to rebuild it.

Following the owner's clarification, code that no shipped model reaches is reported as a verification-coverage risk, not as a candidate for removal.

| File | Lines | Statements | Never run by the automatic test tier (13,509 tests) | Run by the studies of 8 shipped models |
|---|---|---|---|---|
| napkin/engine/timeline/plan.py | 3,297 | 2,132 | 131 (4 are artefacts of multi-line conditions) | 63%; 44 functions (743 lines) never entered |
| napkin/engine/timeline/collections.py | 455 | 264 | 59 | 48%; 19 functions (179 lines) never entered |
| napkin/engine/timeline/region.py | 114 | 68 | 0 | 41%; the keyed-row code is never entered |

The coverage figures come from the coordinator's data: scratch/cov/everyday.combined and the files in scratch/cov/real. The model studies only run, so reader-side code does not count against them.

`class Plan` (plan.py:511-3138) has 112 methods and 68 instance attributes. Method-body lines by responsibility: expression binding, path resolution and collections 650; dependency analysis 307; endpoints, stock discovery and priorities 306; declarations 236; run-time occurrences and replay 222; connected sets and method choice 195; constructor 128; solvers and triggers 118; keyed-read analysis 85; comparison scales 79; run-time redefinitions 73; refusals 53. The largest methods are `connect` (175 lines), `occurrence` (150) and `__init__` (128).

### 2. TOP FINDINGS

#### F1. The method decides whether a run fails, and through `LIMIT` one more stock turns a stop into an answer (E, B; VERIFIED by run)

Component has a stop that Sparse does not have. The plan sends a set to Component only up to 150 stocks. So the same equations stop at 150 stocks and give an answer at 151.

| Where | Lines | What it shows |
|---|---|---|
| napkin/engine/timeline/plan.py | 202, 3017-3024 | `LIMIT = 150  # ... (R-A4a-04)`; `len(stores) <= LIMIT` is a condition of Component. The cited ruling is not in the repository. |
| napkin/engine/timeline/component.py | 236-255 | `Held.bound_allocation` raises "rests on a bound between a flow in and a flow out whose rates move, where local sharing could raise a flow above its request". |
| scratch/work/e2-plan/limit_boundary4.py | arguments `146 0.25 150 reads` and `147 0.25 150 reads` | Model `a (100 L) -> b -> c -> d` with requests `a.water/4 h`, `a.water/2 h`, `a.water/1 h`, plus N tanks filled from outside at `a.water/8 h`. With 150 stocks: `component`, fails at 0 h with that message. With 151 stocks: `sparse`, runs; a, b, c, d = 77.880078, 0, 0, 22.119922 at 0.25 h. |
| Inline run (recorded in the notes, Checkpoint 6) | | With constant requests of 25, 50 and 100 L/h the set runs on Lines. The engine and the reference interpreter both give 50, 0, 0, 50 at 0.5 h with all three rates at 100 L/h. The language has an answer; Component refuses its moving form. |
| docs/design/decisions.md | 86-95, 354-359 | D3: "Its size never changes its equations". Change 3: "The engine refuses nothing for its size". |
| tests/engine/test_clock_moments.py | 66-68 | The suite tolerates the stop: "the engine has no answer there". |
| docs/known-issues.md | all 15 rows | No row covers it. |

Why it matters: an unrelated addition to a model changes a named failure into a result.

Change: where Component meets this stop, build the set again on Sparse; or use `Plan.rigid` (plan.py:2745-2754) in the rule so that such a set never goes to Component. Keep a size rule only if a measurement supports it as a speed crossover. Add a test at 150 and 151 stocks, and list the present behaviour in the known issues.

#### F2. A refusal of the plan is an uncaught exception, also in the middle of a run, and 56 of 59 are never exercised (E, D; VERIFIED)

The plan has three failure channels: `Outside` (59 raises, 35 labelled "(a type error)"), `self.fail` (5 calls, a `SimulationError` at the start) and `ConfigurationError` (11 raises). `run()` does not catch `Outside`. Stage expressions are bound at their first execution, so a type error can surface at any time of a run.

| Where | Lines | What it shows |
|---|---|---|
| napkin/engine/timeline/plan.py | 118-120 | The module accepts this: "type errors that the program's check lets through". |
| napkin/engine/timeline/run.py | 1060 | `Run._go` catches `(SimulationError, ExpressionError, ArithmeticError)` only. |
| napkin/commands/run.py and napkin/commands/play.py | 173; 154 | The only two places that catch `Outside`. |
| napkin/engine/timeline/occurrences.py | 119-132 | A stage expression is bound when it is first executed. |
| scratch/work/e2-plan/outside_paths.py | three programs that pass `Builder.finish()` | (1) A member formula reads a capacity that the flow leaves out: `run()` raises `Outside` from `Plan.__init__` (plan.py:2204). (2) A stage reads it: `run()` raises `Outside` at t = 1 h, with no record and no failure entry. (3) A stage assigns a collection: napkin/program/check.py:1230-1306 accepts it and plan.py:737 raises. |
| Inline run (notes, Checkpoint 7) | | The stage of (2), when another event assigns that capacity (plan.py:1301-1337), gives a recorded failure with another message: "Expression produced a nonfinite or non-real value". One statement, two channels, chosen by an unrelated statement. |
| scratch/work/e2-plan/uncovered_lines.txt | | The automatic tier executes 3 of the 59 raises (plan.py:737, 2200, 3127). It never runs `fail()` after the start (plan.py:754), 7 of the 11 `ConfigurationError` raises or 3 of the 5 `self.fail` calls. The tests hold 3 `pytest.raises(Outside`. |

Why it matters: a library caller or a study gets a traceback where the contract promises a named failure, and nothing shows which of the 56 branches are unreachable copies of the checker and which are real refusals that no test pins.

Change: bind every stage expression in `Plan.__init__`. Move type errors to the program check and delete the copies. Give what remains one channel, which `run()` returns as a named failure. Add one test for each surviving refusal.

#### F3. `Plan` is a mutable run registry and the hub of the engine (A; VERIFIED)

| Where | Lines | What it shows |
|---|---|---|
| napkin/engine/timeline/plan.py | 570; 547, 750-755; 1489-1503; 1480; 1377-1398; 1691-1840 | `self.log = []` ("What a run changes of the plan, in order, which a restored run makes again"); a `fail()` with two modes; `define()` clears four caches by hand and bumps `version`; `allocate()`; endpoints declared lazily; `occurrence()` adds values, flows and endpoints during the run. |
| scratch/work/e2-plan/plan_surface.txt | | 85 members of `Plan` are used from 27 production modules (run.py 120 references, record.py 114, sparse.py 68, moment.py 58). 13 attributes are written from outside plan.py. |
| napkin/engine/timeline/record.py; moment.py; declared.py; sparse.py; run.py (same folder) | 925; 616; 218; 614; 895 | Private members used from outside: `plan._chosen`, `plan._step`, `plan._is_rate` (twice), `plan._end_points`. |
| napkin/engine/timeline/saved.py | 710-745 | A restore replays seven kinds of log entry, in order. |
| napkin/engine/timeline/record.py | 1955-1962, 1995 | Every `Reader` builds a plan and replays the trace. |
| docs/engine/README.md | 96 | "reads the program once for each configuration". |
| napkin/engine/timeline/plan.py | 796-824, 862-868; 3077, 3107; 2059-2087, 2672-2733, 3111-3138; 957-972, 1143-1153, 1415-1425; 2029, 2306, 2415 | What this design costs: id()-keyed caches that pin their keys; invalidation by "the length changed"; three recursion-avoidance schemes; three copies of one `make()` closure; untyped tuple "points" indexed by position. |

Change: split it into an immutable compiled plan (names, values, flows, endpoints, dependency graph, every expression bound), a pure function for sets and methods, and run state (occurrences, definitions, allocations) that the run owns and a checkpoint stores directly. `plan.log`, `Plan.replay` and the replay in saved.py then go. Guards: the checkpoint and resume-parity tests and the port-invariance corpus.

#### F4. The method is decided in two places, decided again at each settle, and switched in tests by patching a production constant (A; VERIFIED)

| Where | Lines | What it shows |
|---|---|---|
| napkin/engine/timeline/plan.py and docs/engine/methods.md | 3008-3026; 20-33 | The rule in `Plan.connect` matches the documented rules one by one. |
| napkin/engine/timeline/ways.py | 561; 570-603 | `Ways.build` overrides it: `replace(connected, way=SPARSE, moves=True)`; sets that read a moving rate of another set run as one `Sparse` instance, whatever method the plan gave them. |
| docs/engine/methods.md and docs/engine/README.md | 208-209; 117-118 | The override has one sentence. The README says "The plan chooses the method from the set alone". |
| napkin/engine/timeline/moment.py and saved.py (same folder) | 943-980; 132-161 | `connect` runs in a fixpoint loop at each settle that touches a set. A checkpoint stores the method. |
| tests/engine/test_port_invariance.py | 410 | `plan.LIMIT` is patched to 0 to force Sparse, here and in 27 more places (28 in 16 files). No test sits at the boundary. |

Change: one pure function gives the method from the set, what moves and the rates of other sets, with a documented override for tests.

#### F5. One path grammar has four resolvers, and the plan derives again what the compiler knew (A, F; VERIFIED)

| Where | Lines | What it shows |
|---|---|---|
| napkin/model/semantic.py | 2151-2336 | `Resolver.step`: typed points, and fixedness for each read. |
| napkin/program/check.py | 312-387 | `Resolver.step` on the parts of a program. |
| napkin/program/proofs.py | 411-581; 582-600; 602-670; 1298; 1624-1649 | `Proofs._start` and `_step`; incidence; fixedness; what a value reads; statement walks. |
| napkin/engine/timeline/plan.py | 1998-2206; 764-805; 3161-3297; 1224, 3204 | `Plan._start`, `_step` and `_flow_step`; fixedness; statement walks; the plan also instantiates the checker's `Resolver` beside its own. |
| napkin/engine/report.py | 213-214 | A report builds a `Reader` (a plan) and a `Proofs` for the same program. |

The 35 "(a type error)" raises exist because the plan types paths again.

Change: the checker emits each path resolved for each member, with its type and fixedness, and the plan and `Proofs` read that. The 650-line binding group of plan.py and the resolver in proofs.py become lookups (roughly 800 to 1,000 lines less).

#### F6. Collections: one feature has five engine representations, and the selection rule is written three times (A; VERIFIED)

| Where | Lines | What it shows |
|---|---|---|
| napkin/engine/timeline/plan.py | 2428-2449; 855-872; 835-839; 2498-2510 | A reduction or keyed read becomes REDUCE, a FORMULA made by `guarded_reduction`, a LOOKUP chosen at plan time, a LOOKUP stepped or selected where read, or DYNAMIC. |
| napkin/engine/timeline/run.py; record.py; sparse.py (same folder) | 216-268; 1045-1060; 191-198, 243-401 | Each evaluator dispatches on the representation again: 97 lines in 10 other timeline modules name REDUCE, LOOKUP or DYNAMIC or index `plan.reductions`, `plan.keyed` or `plan.dynamic`. |
| napkin/engine/timeline/pools.py; collections.py; region.py | 86-89; 207-236; 21-44 | "Greatest key at or below, the later entry wins a tie" is written three times. |
| napkin/engine/timeline/collections.py and region.py | 270, 125, 202; 29-33 | "Which entries does the where keep" is written four times. |
| scratch/work/e2-plan/real_coverage.txt | | Coverage risk: the studies of 8 shipped models never enter `_keyed`, `_ends` (a where over flows), `_declare_solver`, `define`, `allocate`, `_flow_step`, `member_at`, `guarded_reduction` or the keyed code of region.py. Only synthetic tests reach them. |

Change: one collection object with members at a time, selection by key and reduction, and one selection function. Add a shipped example or an acceptance model with a keyed read, a where over flows and a declared solver.

#### F7. Reachable code that nothing runs: the exact history of a reduction (D, E; VERIFIED)

`Recorder._reduction` (napkin/engine/timeline/record.py:1252-1310) has one call site (line 1054). Neither the automatic tier nor the shipped models take it. So `_changes`, `exact_member`, `history_of` and `_walk` (collections.py:370-455, 86 lines) never run, and no test names them. The code is reachable: a `SOURCE -> SINK` pipe whose request reads a sum calls `history_of` (inline run, correct values).

Change: add tests of a sum, a count and a least value over such a pipe. This is a second implementation of what the fitted path at record.py:1295 produces, so the owner should decide whether the exact form is part of the contract.

#### F8. Cost: no cache and no need for one today; one quadratic loop (A, F; VERIFIED)

`Plan.of` is `return cls(program, configuration)` (plan.py:725-727). A plan is built by each run, resume and session, by every `Reader` (record.py:1995), by a second sampler `Reader` (2216), by `requested` (1540), by `stock_ledgers` (1967) and by `named()` once for each key (1917; napkin/engine/uncertainty.py:145-146). A study sample builds two or three.

Measured: 0.0004 to 0.040 s for each plan of 25 shipped models. In the study of iv_fluid_shortage, 10 plans take 0.13 s and 163 `connect` calls take 0.19 s, of 4.1 s.

`connect` is O(flows x leaves) (plan.py:2902-2904, 2939-2941). When every request reads `sum(Tank.instances.water)`, `Plan.of` takes 0.13, 0.76 and 4.24 s at 400, 800 and 1,600 tanks (scratch/work/e2-plan/plan_scaling.py, shape `sum`), and the same loop runs at each settle. Change: join each set of leaves once, not once for each flow.

### 3. DEAD CODE / BACK-COMPAT TABLE

All line numbers are in napkin/engine/timeline/plan.py unless a path is given.

| Symbol | Path:line | Evidence of non-use | Who still references it | Safe to delete? |
|---|---|---|---|---|
| `Plan.statement` | 911-915 | No caller in napkin, tests, tools or docs; never run. | Nobody. | Yes. |
| `Plan.expanded_ever` | 1561-1567 | No production caller; never run. | tests/engine/test_report_chains.py:207, 225 wraps it to count walks, so that half of its bound counts nothing. | Yes, with those test lines. |
| Defaults of the `Connected` fields | 343-349 | Both constructions pass all ten fields (plan.py:3028; napkin/engine/timeline/saved.py:150). | Nobody. | Yes. |
| `Plan.of` | 724-727 | An alias of the constructor. | 8 production sites and the tests. | Merge. |
| `collections.holds` | napkin/engine/timeline/collections.py:264-267 | A wrapper of `reads.lazily`. | collections.py:272; tests/engine/test_lazy_reads.py:244. | Inline. |
| Leftovers of the rewrite's "slices" | 729, 1165; tests/engine/test_programs.py:95, 125-136 | No message in napkin matches the test's `SLICE` pattern, so its `Outside` branch can never pass. | The test only. | Yes. |
| The citation `(R-A4a-04)` | 202 | The ruling is not in the repository. | — | Correct the comment. |
| Body of the name-collision loop | 2404-2405 | Never run. | — | SUSPECTED unreachable. |
| 56 `raise Outside` | List in scratch/work/e2-plan/uncovered_lines.txt | Never run by the automatic tier. | — | After F2 and F5: delete the unreachable ones, test the rest. |
| `fail()` after the start; an endpoint first declared during a run; a left-out capacity of a leg; the general branches of `_ends.folded` | 754; 1394-1397; 1333-1335; 2349-2362, 2365-2367 | Never run by the automatic tier. | — | No: untested general paths. They need tests. |
| `Recorder._reduction` and `history_of` with its helpers | napkin/engine/timeline/record.py:1252-1310; collections.py:370-455 | Never run by the automatic tier or the shipped models. | record.py:1054, 1276, 1293. | No: reachable (F7). |

No version shim and no reader of an old format was found in the three files.

### 4. CROSS-CUTTING OBSERVATIONS

- Coverage risk for the methods: in the plans of 25 shipped models, Sparse carries every set above 3 stocks (22 to 91 stocks) and the largest Component set has 3. Component at size, and the boundary between the two methods, rest on synthetic tests only.
- For the reviewer of Sparse: Sparse took 2.1 s for the four-tank chain of F1 to 0.25 h and 13.6 s with a chain of 80 more tanks. It did not finish 0.001 h in 55 s with a chain of 147 more.
- `MOVING = 20` (napkin/engine/timeline/declared.py:155, 1537) is a second rule that stops a run for its size.
- The checker and the plan disagree on what is legal (F2, the third program).
- `LEDGER_PROBE` (napkin/engine/timeline/stocks.py:36) is a test hook in production code, documented in docs/engine/verification.md:92.
- `Connected.way` is read outside the engine (napkin/dynamics/field.py:186, 191).

### 5. NOT COVERED

- napkin/program/parts.py and reach.py were skimmed. semantic.py was read only for its resolver.
- Only three of the 56 unexercised `Outside` branches were probed for reachability.
- The deep test tier (`-m deep`) was not measured. It may run some lines listed here as never run.
- Collections inside the reader (record.py) beyond the cited call sites.

The notes, with every checkpoint and this report, are in scratch/notes/e2-plan.md.
