# Review e6: declared solvers and the solve library

This page is the report of one reviewer of the [audit of December 2026](../README.md), as the
reviewer wrote it. The engine was at commit `3cefe5f`. The page is evidence, not a page of the
documentation: it does not follow the writing style of the project. A path that starts with
`scratch/` names a working file of the audit that the repository does not hold.

Reviewer e6-declared-solve: declared solvers in the engine (`napkin/engine/timeline/declared.py`) and the solve library (`napkin/engine/solve/`).

## 1. AREA SUMMARY

- `declared.Former` forms a declared solver's problem at each instant by a symbolic walk of its expressions (`Affine`). `solve.Solver` answers by the selection order: hard rows, objectives in order (each optimum pinned through the signs of duals), fair sharing by tier (max-t programs; held claims read from duals), nearest targets (an own dual semismooth Newton method), end checks. `published` and `polished` then move the 1e-7 answer onto the exact vertex.
- `DeclaredWay` runs a set whose problem holds between moments (lines between events). `MovingDeclared` integrates a set whose problem reads moving values with SciPy's Radau: one whole solve per trial state.
- Coverage risk (no reason to remove anything): 0 of 28 shipped `.scn` files (scenarios 24, examples 3, prototypes 1) contain `solve_for`; only synthetic tests and `tools/bench/port/s5-engine/bench.py` reach this code. VERIFIED by grep.
- Method: declared.py and solve/ read completely; selection.py, continuous/highs.py, `Instant._general`, model/solvers.py 1-490 read to compare; coverage of 10 solver test files; seven scratch experiments (`scratch/work/e6-declared-solve/scripts/`).

| File | Lines | File | Lines |
|---|---|---|---|
| timeline/declared.py | 2,406 | solve/kept.py | 456 |
| solve/ (9 files) | 2,300 | solve/distance.py | 416 |
| compared: timeline/selection.py | 780 | solve/solver.py | 375 |
| compared: model/solvers.py | 674 | solve/problem.py | 335 |
| compared: continuous/highs.py | 125 | solve/fair.py | 309 |
| compared: `Instant._general` (network.py:1147-1297) | 151 | solve/ranked.py | 217 |
| | | solve/scaled.py, `__init__`.py, failures.py | 108, 44, 40 |

Outline of declared.py:

| Lines | Unit | Size | Largest methods |
|---|---|---|---|
| 1-206 | docstring, imports, constants, `Affine` | 206 | docstring 1-92 |
| 209-864 | `Former`, `_compare`, `_relations` | 656 | `problem` 259-422; `_value` 641-715; `_named` 754-802 |
| 867-1488 | `DeclaredWay` | 622 | `_settled` 1002-1052; `_face_rates` 1068-1114; `placement_relation` 1139-1225; `_moving_relation` 1227-1300; `_lines` 1357-1402 |
| 1508-2165 | `MovingDeclared` | 658 | `__init__` 1535-1612; `_select` 1630-1681; `_next` 1815-1887; `_events` 1889-1926 |
| 2168-2406 | module functions | 239 | `published` 2175-2199; `_paired_answer` 2202-2238; `polished` 2241-2323 |

## 2. TOP FINDINGS

### F1. The selection order exists twice, and so does its problem builder (A, F). VERIFIED

`Instant._general` (network.py:1147-1297) and `Former.problem` (declared.py:259-422) build the same store rows, endpoint capacities, claims, preferences and unknowns, about 150 lines each. They share only `claim_order`, `physical_capacities` and `carrying`, and already differ: one drops a request at an endpoint with a route (network.py:1220-1222), the other refuses it (declared.py:351-355). The two solvers share two functions (`farther`, `rate_rounding`, selection.py:77).

| Rank | timeline/selection.py (780 lines, dense) | solve/ and declared.py (2,300 + about 230, sparse) |
|---|---|---|
| Programs | one-shot `continuous/highs.solve`, falls back to linprog | `Kept`: one instance edited in place, basis carried by hand |
| Fair level | held by equality; one program per pending claim (308-319); `_least_room` moves levels out up to 1024 times the tolerance, then 40 halvings (129-157) | held `FIX` below the level; held claims from duals above `TAU`; second runs at `TIGHT` |
| Nearest targets | primal, then dual active set (423-558) | dual semismooth Newton and proximal point; LDL', SuperLU, QP of HiGHS |
| Fast path | `_serves_in_full` (579-598) | `_fully_served_targets` (solver.py:216-231) |
| Exactness | `_exact`, `_kept` (725-780) | `polished`, `_paired_answer`, `Answer.admits` |
| Failure | message strings | five `SolveFailure` names |

How much of declared.py repeats local sharing:

| Declared code | Lines | Counterpart | What is shared |
|---|---|---|---|
| `Former.problem` 259-422 | 164 | `Instant._general` | helper functions only |
| `_settled` 1002-1052, `_moved` 1058-1066, `MovingDeclared._settle` 1774-1813 | about 100 | `Instant.settle` | the loop itself (`departure.settle`, commit 253d2d8); these are callers that form and solve again |
| `_face_rates` 1068-1114 | 47 | `Instant.face_rate` | `departure.rates`, `departure.refined`; adds a second solve |
| `_lines` 1357-1402 | 46 | `Lines._lines` | `put_lines`, `continued_lines`, `due_through` |
| `polished`, `_served`, `_starved`, `_paired_answer` 2202-2363 | about 160 | `selection._exact`, `_kept` | `network.paired_rates` |

So owners.md:79 ("other copies of the rule ... `_through`, `_moved`, `_settled`") overstates: the release rule is one loop now. The real copies are the builder and the whole solver, with different tolerances (owners.md:85-86 names two owners of "exact enough"). That one sharing then differs at about 1e-7 between a solver and local sharing is SUSPECTED, not demonstrated; `_paired_answer` already replaces the library's answer by local sharing's closed form in one case (declared.py:2190-2192).

Recommended: first one builder (`_general` is `Former.problem` without constraints, objectives and results): about 150 lines, low risk; guards: tests/engine/test_claim_order.py, test_port_bound_sharing.py, test_connection_eligibility.py. Then one solver for both, after F2, because local sharing is tested to roundoff (test_full_local_claims.py, test_program_units.py): about 900 lines less (selection.py, continuous/highs.py).

### F2. Twenty rungs of retry and fallback come from three design choices (A, B, E). Facts VERIFIED, remedies SUSPECTED

1. A floating-point simplex does lexicographic optimization: each rank must hold exactly for the next, and is known to 1e-7. Hence the second runs at 1e-10, the `FIX` slab, the stall rule, the end checks, the candidate chain of `published`, and a second-opinion solve on a fresh `Solver` whose failure is swallowed (`except SolveFailure: rates = None`, declared.py:1316-1317).
2. The slab makes the face thin: "Each held claim has a width of about 1e-7, the dual is nearly flat outside it ... so the Newton step is huge" (distance.py:27-30). The last rung of the distance method "is not a sure answer" (distance.py:63-67).
3. A warm HiGHS instance, edited in place, depends on its path (kept.py:18-39): hence the three tries of `Kept.run`. Yet `Ways.renew()` already replaces the instance at every round, for checkpoints (moment.py:453-455, solver.py:128-137). The in-place machinery is about 270 lines (`Kept.add_*`, `delete_*` 178-279, `_renew`, `Solver._follow`, `_remember`, `_restore`, `Scaled.reordered`, saved.py:403-425, 862-884).

Rungs 2 and 3 of `Kept.run`, the change from LDL' to SuperLU and the end-check failures are reached only by fault injection (tests/engine/solve/test_failures.py:182, 242, 128-134, 141-157). The docstrings cite their evidence from `scratch/rewrite/...` "at af5428b" (solver.py:66, kept.py:21, distance.py:11, 50, 67): neither is in the repository.

Recommended, in order: (1) a fresh instance for each solve, with the basis as data: removes rung 1 and most of the 270 lines; (2) exactness as one step: levels and optima from the final basis by one refined linear solve (what `polished` and `selection._exact` do after the fact), pinned by equality: removes rungs 2, 5-7, 9, 14-17; (3) on a face of equalities the distance step is an ordinary strictly convex QP: one method for both solvers in place of 416 lines and five rungs. Speed at 30,000 places is not measured here.

| # | Rung | Where | Trigger | Reached by the tests I ran | Cause |
|---|---|---|---|---|---|
| 1 | `Kept.run`: run; fresh instance with the basis; fresh, no basis, dual simplex | kept.py:333-346 | status not stated, or an optimum that misses a row by more than `MISS` tolerances | rungs 2-3 by fault injection only | 3 |
| 2 | `ranked.exact`, `Kept.tight`: second run at 1e-10 (through rung 1 again) | ranked.py:107-125; kept.py:411-418 | a dual of the wrong sign above `TAU`, or a miss above `TIGHT` | yes (test_near_ties.py) | 1 |
| 3 | `_feasible`: a zero-cost program | ranked.py:82-84, 101-104 | HiGHS says "unbounded or infeasible" | no | HiGHS status |
| 4 | fair: unbounded under the primal simplex, run again by the default method | fair.py:137-145 | UNBOUNDED after the first program, though every t has an upper bound | yes | a false status of HiGHS |
| 5 | `_unserved`: one program per low claim, on a fresh probe at `TIGHT` | fair.py:157-170, 244-272 | level at most `FIX` | partly (264-267 no) | 1 |
| 6 | every fair program at `TIGHT`, refactorized every 100 updates | fair.py:129-133 | always | yes | 1, 3 |
| 7 | `_hold`: floor = level minus `FIX` | fair.py:217-241 | always | yes | 1 |
| 8 | Newton attempt, then a Levenberg-Marquardt retry | distance.py:219-224 | no maximum found | yes | 2 |
| 9 | stall rule: rows count as met at 1e-7, not 1e-9 | distance.py:302-303 | 10 steps that do not halve the residual | yes | 1 |
| 10 | steepest ascent step | distance.py:318-320 | slope at most zero | no | 2 |
| 11 | LDL', then SuperLU for the rest of the stage | distance.py:329-352 | factorization refused, or backward error above 1e-10 | fault injection only | 2 |
| 12 | stage: Newton with LDL'; Newton with SuperLU alone; QP of HiGHS; budget or numerical failure | distance.py:137-168 | not converged in `newton_steps` | QP yes (test_spec_answers.py:146, 216); 167-168 no | 2 |
| 13 | crossed interval: both calls of the method raise `Unconverged(0, inf)` at once, and the QP of HiGHS runs to report the failure | distance.py:177-178 | lower above upper | no | an indirect failure message |
| 14 | end checks, then NUMERICAL | solver.py:269-350 | the answer loses an optimum, a level or a row | by patching `distance.select` only | 1 |
| 15 | `published`: paired closed form; polished; clipped; raw; each if `admits` | declared.py:2175-2199 | always | last candidate (2199) no | 1 |
| 16 | `polished`: KKT by `splu`; RuntimeError gives the unpolished answer | declared.py:2241-2323 | always | 2320-2321 no | 1 |
| 17 | `_refined_answer`: second solve on a fresh `Solver`, `lsmr` correction, failure swallowed | declared.py:1082-1113, 1306-1340 | a held store whose net is at most `ANSWER` of its traffic | 1316-1317 no | 1 |
| 18 | `_settled`: last answer by signature; release loop with a whole solve per change of flags; "moves it past its bound" | declared.py:1002-1052, 1377-1383 | always | yes | release rule |
| 19 | `_jacobian`: forward difference, backward on failure | declared.py:1763-1768 | problem infeasible past a switch | yes | F3 |
| 20 | `_next`: a failed evaluation; retry to halfway; a plain segment; the next segment raises | declared.py:1849-1870 | failure inside a step | 1867-1870 no | F3 |

"No" means: not reached by the 10 solver test files that I ran under coverage, not by the whole suite.

### F3. `MOVING = 20` contradicts D3, MovingDeclared has no work budget, and its driver is a second Sparse (A, E). VERIFIED

- The check: declared.py:1537-1543 (constant: 155). D3: "The language has no size limit for this ... or stop with an explicit failure of time" (decisions.md:90-92). Change 3: "The engine refuses nothing for its size" (decisions.md:359). The check refuses a set for its size, at build, before any time is spent: a contradiction.
- The stated reason: "Radau's Jacobian by differences costs one [solve] for each store" (1527-1529). Measured on N independent stores over 10 h: N=1: 497 whole solves, 4.3 s; N=20: 448 solves, 5.4 s, 40 of them (9%) for the Jacobian; N=21: refused. The cost follows the trial states, not N. A solve of a 1-by-1 problem costs about 6 ms (about 100 `scipy.sparse` constructions; HiGHS is not near the top of the profile).
- `numerics.max_evaluations` is the budget that would give D3's failure of time. Component (component.py:276) and Sparse (sparse.py:925-926) enforce it; declared.py has no counter.
- A second refusal has the same origin: a moving solver's set runs alone (ways.py:573-581).
- About 500 of MovingDeclared's 658 lines repeat roles of Sparse: the Radau loop (`_next` 1815-1887 against `Sparse._prepare_step` 1632-1720), event location, fit and commit, snap and cut, near-copied accessors (2105-2165 against sparse.py:1907-1963). About 90 lines are its own (1696-1772). The two share the `MovingTransfers` mix-in (way.py:15-152). MovingDeclared inherits the solving core of `DeclaredWay` and overrides ten methods of the way interface (all but `retire`). Sparse gives SciPy `jac_sparsity` (sparse.py:1671); MovingDeclared a dense difference Jacobian (1838).

Recommended: now, delete the check and count each trial solve against `max_evaluations` (about 10 lines). Then let Sparse integrate a solver's set, with the solve as its rate field: about 500 lines less, both refusals gone, the feature unchanged. Guards: tests/engine/test_moving_solver_bounds.py, test_declared_switches.py, test_moving_method_cutoffs.py.

### F4. The compiler refuses unsupported forms for model text only (E, A). VERIFIED

`napkin/model/solvers.py` is called only from lowering.py:119. A strict inequality in model text gives `[solver_form]` at compile time (experiment). `Builder.finish()` (program/build.py:1032-1036) makes no such check, so the same program stops the run at t = 0 (tests/engine/test_solvers.py:386-408; two solvers in one set: 370-383). Three walkers read solver expressions: `_Decision` (compiler); `Former._value`, `_named`, `_reduced`, `_compare`, with about 20 `Unsupported` sites (run); tests/reference. The first two disagree: the compiler refuses "a relation under a condition" (model/solvers.py:243-246, 289-294, 316-319); the run accepts it when the condition is known (declared.py:685-696, 840-847). So do the docs: solver.md:106-111 ("stop the run") against flows-and-solvers.md:463-470 ("The compiler refuses"). Three checks need run-time data and stay (declared.py:351-355, 590-596, 735-736).

Recommended: move the classification to the check of a program, so that both front ends pass it, and let `Former` rely on it.

### F5. The open point of owners.md is stale, and the cache gains almost nothing (C, D). VERIFIED

owners.md:187-190 says the trial cache is keyed "by the time and the clipped stock vector". The key is `(float(t), trial.tobytes(), self.low.tobytes(), self.high.tobytes())` (declared.py:1711), already at the oldest commit of the clone (565bfac), where the open point reads the same. A read from before a change of flags cannot happen. Inputs outside the key are protected by `cut` (2087), by a rebuild of the way when a stage writes an input (experiment), and by `_select`, which returns before its clear for a set with no branch (1635-1636): convention, not construction (risk SUSPECTED low; no test targets `_cache`). Below it, `DeclaredWay.answer` already reuses the last answer by a SHA-256 of the whole problem (906-917). With the cache disabled, three scratch models give identical record digests; one takes 455 solves against 454 and forms 525 problems against 459.

Minimal fix: delete `_cache` (about 20 lines) and close the open point. It stayed open because the note leaves it to the owner and no record differs.

### F6. Five errors of the HiGHS wrapper are not named failures (E). VERIFIED by fault injection

kept.py:129, 155, 197, 221, 381 raise `ValueError('HiGHS refused ...')`. `DeclaredWay._solved` catches only `SolveFailure` (declared.py:943-946); the run catches `SimulationError`, `ExpressionError`, `ArithmeticError` (run.py:1060). With the error injected at kept.py:129, `run()` raised a bare `ValueError`, not a record with a named failure. No test I ran reaches these lines; that a real program can is SUSPECTED unlikely. Fix: raise `SolveFailure(NUMERICAL, ...)` there.

### F7. A zoo of tolerances (A). VERIFIED

31 named constants and 6 literals (table below); docs/engine/solver.md:160-174 lists 13. The tolerance of HiGHS is written as 1e-7 under four names; only continuous/highs.py:35 reads it from HiGHS. Four names have two values inside napkin/engine. Recommended: one module of solver tolerances, derived from the options of HiGHS, with distinct names.

### F8. Budgets are constants in a configuration, and `Work` is test instrumentation (D). VERIFIED

`config.Budgets` (program/config.py:83-91) and `solve.Budget` (solver.py:58-70) hold the same three defaults; the conversion is written three times (declared.py:936-939, 1311-1313; saved.py:862-866). No production path sets them: compile.py:139 builds `Configuration(Request(...), numerics=numerics)`; other values appear only in tests (tests/program/test_config.py:54, test_canonical.py:91, tests/engine/solve/). Production reads one of the 11 fields of `Work` (`fair_programs`, fair.py:135, 162); only tests read `Answer.optima`, `.work`, `.keys`, `__getitem__` and `SolveFailure.reached`. Recommended: one budget class; write `Work` and `reached` into the trace entry of a failed solve.

### Constants of declared.py and solve/

| Constant | Value | Where | What it decides |
|---|---|---|---|
| `MOVING` | 20 | declared.py:155 | the most stores of a moving solver's set |
| `ANSWER` | 1e-7 | declared.py:156 | a held store whose net is this small against its traffic gets a second solve |
| `NEAR` | 1e-6 | declared.py:160 | polish: an answer this near a bound or a row holds it exactly |
| literals | 256; sqrt(eps) max(1, abs(y)); 0.5; -1e-12; eps | declared.py:1723; 1758; 1865; 2317; 1333 | cache size; difference step; retry toward a failure; KKT regularization; `lsmr` tolerances |
| `MISS` | 10 | kept.py:66 | an optimum that misses a row by more is no answer |
| `DUAL_SIMPLEX`, `PRIMAL_SIMPLEX` | 1, 4 | kept.py:67-68 | strategy codes of HiGHS |
| `TIGHT` | 1e-10 | kept.py:70 | tolerances of a second run |
| `TAU` | 1e-9 | ranked.py:32 and fair.py:69 | a dual is not zero |
| `KEPT` | 1e-7 | ranked.py:33 | an optimum is kept |
| `NEAR` | 1e-9 | ranked.py:34 | a value rests on its bound |
| `FIX` | 1e-7 | fair.py:70 | the floor of a held claim below its level |
| `FULL` | 1e-9 | fair.py:71 | a level counts as one |
| `UPDATES` | 100 | fair.py:72 | updates before HiGHS factorizes again |
| `SMALL_GAIN` | sqrt(`TIGHT`) = 1e-5 | fair.py:73 | where a tight fractional tolerance loses digits in a rate |
| `EPS_START`, `EPS`, `SETTLED` | 1, 1e-3, 3 | distance.py:82-84 | schedule of the proximal weight |
| `TOL` | 1e-9 | distance.py:85 | a row is met |
| `FEASIBLE` | 1e-7 | distance.py:86 | a row is met once the method stalls |
| `STALL` | 10 | distance.py:87 | steps that make a stall |
| `LOOSE` | 1e-6 | distance.py:88 | a row of fixed columns holds |
| `RHO`, `DELTA` | 1e8, 1e-14 | distance.py:89-90 | weight at a bound; regularization |
| `REFINE`, `ACCURATE` | 2, 1e-10 | distance.py:91-92 | refinement of LDL'; when to leave LDL' |
| literal | 1e-14 to 1e-4 | distance.py:308 | Levenberg-Marquardt term |
| `CHECK` | 1e-6 | solver.py:54 | end checks of rows, bounds and levels |
| `ROUNDOFF` | 64 eps | solver.py:55 | a change this small is roundoff |
| `Budget` | 1,000; 500; 100,000 | solver.py:68-70 and config.py:89-91 | fair programs; Newton steps; QP iterations |

| Name or meaning | Values inside napkin/engine |
|---|---|
| `TIGHT` | 1e-10 (solve/kept.py:70); 1e-9 (timeline/selection.py:80) |
| `FEASIBLE` | 1e-7 (solve/distance.py:86); 1e-9 (selection.py:81) |
| `NEAR` | 1e-6 (declared.py:160); 1e-9 (solve/ranked.py:34) |
| `ROUNDOFF` | 64 eps (solve/solver.py:55); 32 eps (selection.py:79, from departure.py:13) |
| `TAU` | 1e-9, defined twice (ranked.py:32, fair.py:69) |
| tolerance of HiGHS, 1e-7 | written as `KEPT`, `FIX`, `FEASIBLE`, `ANSWER`; read from HiGHS only as `highs.FEASIBILITY` (continuous/highs.py:35) |

## 3. DEAD CODE / BACK-COMPAT TABLE

| Symbol | Path:line | Evidence of non-use | Who still references it | Safe to delete? |
|---|---|---|---|---|
| `still` branch of `MovingDeclared.motion` | declared.py:2143-2149 | the array is made all False and never set; the docstring's "a store held on a bound at its bound" is not done here | nobody | yes |
| `MovingDeclared._cache` | declared.py:1551, 1638, 1644, 1681, 1710-1725, 2087 | identical records without it (F5) | owners.md open point | yes |
| `Problem.column` | solve/problem.py:91 | no reference in the repository (the only `.column(` is another class, model/semantic.py:4160) | nobody | yes |
| `Problem.row`, `equal`, `at_most`, `at_least`, `positive_part`, `maximize`, `claims` | solve/problem.py:101-118, 148, 207, 221 | no caller in napkin/ or tools/ (`Former.problem` uses `unknown`, `rows`, `positive_parts`, `minimize`, `claim`) | tests/engine/solve/ | no: the library's small-problem interface, which its tests use; say so in its docstring |
| `Answer.optima`, `.work`, `.keys`, `__getitem__` | solve/solver.py:95-101 | production reads `x`, `levels`, `admits` only | tests | see F8 |
| `Work`, all fields but `fair_programs` | solve/solver.py:77-87 | written, never read in napkin/ | tests | see F8 |
| `SolveFailure.reached` | solve/failures.py:34 | the engine uses `str(failure)` (declared.py:943-946) | tests | see F8 |
| `solve.Budget` beside `config.Budgets` | solve/solver.py:58-70; program/config.py:83-91 | no production setter | tests | merge |
| defaults `Answer(checks=None)`, `placement_relation(rates=False, interval=None)` | solve/solver.py:95; declared.py:1139 | the one caller passes them (solver.py:266; stocks.py:577) | nobody | yes |
| citations of `scratch/...` "at af5428b" | solve/solver.py:66; kept.py:21; distance.py:11, 50, 67 | no `scratch/` folder; `git cat-file -t af5428b` fails | docstrings | replace by commands of tools/bench/port |
| open point "A cache of MovingDeclared" | docs/engine/owners.md:187-190 | the key holds the flags since 565bfac | nobody | close it |
| `Ways._check_continuation` (other area) | timeline/ways.py:76, 409 | set only by tests/engine/solver_guard.py:75 and test_solver_guard.py:70, 115 | tests | a test hook in production |

Checked and in use: `failures.NAMES`, `problem.KINDS`, `Kept.start_at_upper`, `Kept.fresh`, `Kept.of`, `Segment.plain`, `switch_origins`, `_Asked`, `placement_rows`. I found no reader of an old format and no version shim in this area.

## 4. CROSS-CUTTING OBSERVATIONS

- Three Radau loops: continuous/integrate.py:513, sparse.py:1663, declared.py:1833.
- Three importers of SciPy's private HiGHS binding (solve/kept.py:51, continuous/highs.py:22, timeline/saved.py:55) under a loose pin (`scipy>=1.18,<2`, pyproject.toml:10). Answers depend on the path of the instance (kept.py:18-39), so another bundled HiGHS can change which rung answers (E, VERIFIED). One wrapper module and an exact pin would settle it.
- The test oracle acts as the specification: production code defines an order and a tolerance by it ("the order in which the oracle meets the stores", declared.py:437-450; `TIGHT ... (the oracle's)`, selection.py:80).
- saved.py reads and sets private state of `Solver` and `Kept` (403-425, 862-884): the checkpoint format follows the solver's internals.
- State made on demand by `hasattr` and `getattr`: declared.py:983, 1119, 1146, 1121, 1309. `DeclaredWay.__init__` asks which subclass it is (`if self.lines:`, 881).
- Docs that the code contradicts: owners.md:187-190 (F5); owners.md:79 (F1); solver.md:160-174 (13 of 31 constants); solver.md:106-111 against flows-and-solvers.md:463-470 (F4). docs/engine/README.md:127, methods.md:246 and solver.md:263 document the limit of 20 that D3 excludes.
- Coverage risk: 5,380 lines (declared.py, solve/, model/solvers.py) are reached by synthetic tests and one benchmark only. The feature is general and stays; it needs worked models in the corpus: a solver with objectives, a moving solver, a solver beside local sharing.

## 5. NOT COVERED

- sparse.py: outlined, accessors and constructor compared; not read in full. model/solvers.py 490-674 and the solver part of program/check.py: not read.
- Coverage: 10 test files, one at a time. Not run: tests/engine/test_moving_solver_bounds.py, test_moving_placement_capacity.py, test_solver_memberships.py, test_solver_evidence_branches.py, test_random_solvers.py, tests/engine/solve/test_random.py (two longer background runs were denied by the session's permission system; not retried).
- Speed at 3,000 and 30,000 places: not measured. All timings come from scratch models of 1 to 21 stores on a loaded machine.
- A stale read of F5 through inputs outside the key: one probe found none; this is no proof.
- History: the clone holds 58 commits; nothing before 565bfac can be dated.
