# Review x3: measurements

This page is the report of one reviewer of the [audit of December 2026](../README.md), as the
reviewer wrote it. The engine was at commit `3cefe5f`. The page is evidence, not a page of the
documentation: it does not follow the writing style of the project. A path that starts with
`scratch/` names a working file of the audit that the repository does not hold.

Reviewer x3-perf-experiments: empirical measurements of the engine. All six experiments are done and no background run is still running.

**Method.** The repository was not touched; engine behaviour was changed only by monkeypatching from scripts (Component forced onto Sparse with the corpus's own `patch('napkin.engine.timeline.plan.LIMIT', 0)`, tests/engine/test_port_invariance.py:410). Load average was 4-12 all session, so comparisons use cpu seconds, A and B back to back, alternating, after a warm-up; wall times are marked. Per the owner's clarification, the census is reported as coverage, and each finding is marked GENERAL (analytic or synthetic model, or one model run both ways) or SPECIFIC (one shipped model).

## 1. AREA SUMMARY

The engine is deterministic to the bit, and two methods given the same model agree to 1e-10 or better. Its cost is not in the numerics: SciPy's Radau stepping is 0.3-4 % of the cpu of the large shipped runs; expression interpretation, trigger watching, plan queries, segment starts and the services around the ledger take the rest. Three numerical methods (Component, Sparse, MovingDeclared) do one job with three step-cap rules, three direct constructions of `scipy.integrate.Radau` (continuous/integrate.py:513, timeline/declared.py:1833, timeline/sparse.py:1663) and two recorders. The planner picks among them by structure (timeline/plan.py:3008-3026), and that choice silently changes correctness (a pulse is seen or lost) and speed (up to 25x) for the same mathematics.

Sizes (wc -l; engine total 33,496):

| file (napkin/engine/...) | lines | file | lines |
| --- | --- | --- | --- |
| timeline/plan.py | 3,297 | timeline/stocks.py | 1,025 |
| timeline/record.py | 2,489 | report.py | 925 |
| timeline/declared.py | 2,406 | timeline/component.py | 920 |
| timeline/sparse.py | 1,963 | continuous/kernels.py | 700 |
| continuous/integrate.py | 1,827 | timeline/ways.py | 661 |
| timeline/triggers.py | 1,354 | continuous/rate_guard.py | 548 |
| timeline/run.py | 1,324 | continuous/transfers.py | 506 |
| timeline/network.py | 1,297 | solve/kept.py | 456 |
| timeline/moment.py | 1,162 | solvers.py | 378 |
| timeline/saved.py | 1,086 | continuous/dense.py + fields.py | 658 |

**Coverage (EXP1): what shipped models exercise.** Wall seconds, one cold measurement each; "water" is scenarios/water_controls_wipe.

| model | compile | plan | sets at t=0: method sets/stocks | default run | ways built during the run |
| --- | --- | --- | --- | --- | --- |
| examples/piano_tuners | 0.16 | 0.000 | family 1/2 | 0.002 | Family 1 |
| examples/incident_response_tempo | 0.18 | 0.001 | family 1/2 | 0.018 | Family 6 |
| examples/reservoir | 0.22 | 0.001 | component 1/3 | 0.14 | Component 4 |
| scenarios/cyber_learning_loop/defensive_response | 0.20 | 0.001 | component 1/1 | 0.27 | Component 1 |
| scenarios/cyber_learning_loop | 0.29 | 0.002 | family 3/3, component 1/1 | 1.07 | Family 27, Component 3 |
| scenarios/iv_fluid_shortage | 0.29 | 0.004 | family 3/3, lines 3/17 | 0.18 | Family 6, Lines 11 |
| scenarios/heat_wave_blackout | 0.38 | 0.019 | family 2/4, component 2/2, sparse 1/81 | 9.0 | Sparse 26, Component 6, Family 3 |
| water variants/lumberton (default; support_recovery) | 0.74 | 0.009 | family 2/2, sparse 3/34 | 1.4; 2.7 | Sparse 24; 36 |
| water variants/los_angeles | 0.44 | 0.009 | family 2/2, sparse 3/34 | 2.4 | Sparse 24 |
| water variants/washington_dc (default; support_recovery) | 0.65 | 0.058 | family 6/6, sparse 3/127 (largest 91) | 19.3; 23.3 | Sparse 38; 49 |
| prototypes/cyber_workforce_sketch | 0.28 | 0.024 | sparse 1/67 | 83.3 | Sparse 41 |

Exercised by the shipped default runs: Family, Lines, Sparse, and Component with Affine (34 segments) and numerical (46 segments) solutions. Not exercised by any shipped model: Declared, MovingDeclared, the MatrixExponential closed form (these run only in the docs "Six methods" model, the synthetic families and tests) and a set that reads another set's rates. The planned method equalled the built class in every build. Plan time never exceeds 0.1 s. The package root `scenarios/water_controls_wipe` does not compile alone (ModelError "Local record is not used by this scenario"); its variants are the models.

## 2. TOP FINDINGS (ranked)

### F1. The step cap is three different rules; Sparse has none and silently loses a state-driven pulse
Category E, A. GENERAL. VERIFIED.

- Code: Component uses the cap as a check interval (`check=s.max_step`, continuous/integrate.py:1773; `departure`, :381). MovingDeclared uses it as a hard limit (`max_step=numerics.max_step`, timeline/declared.py:1841). Sparse never reads it: timeline/sparse.py reads only `numerics.crossing`, `max_evaluations` and `rtol` (lines 807, 926, 1152, 1669) and builds Radau without `max_step` (:1663-1672). continuous/rate_guard.py covers only "an explicit-time input" (line 1).
- Docs promise one rule (docs/engine/methods.md:267-279: "A model with such a pulse sets a `resolution` shorter than the pulse") and disagree on it: docs/language/numerics.md:269 says "The longest step of integration", methods.md:268 "It does not limit the steps of the solver".
- Measured on a one-stock decay, x' = -x/720 h, declared `in [0, 10000]` so that Component takes its numerical path (F2), with the same accuracy both ways (<= 3.7e-10 against the analytic solution):

| `resolution` | Component cpu s | Sparse cpu s (steps) |
| --- | --- | --- |
| 100 h | 0.225 | 0.170 (170) |
| 10 h | 0.412 | 0.172 (170) |
| 1 h (default) | 0.835 | 0.171 (170) |
| 0.1 h | 3.212 | 0.129 (170) |

- Measured on a Gaussian rate pulse (width parameter 0.25 h) driven by a stock, analytic amount 44.3113 L: Component gives 44.3113 L; Sparse gives 0.0 L, also with `resolution 0.1 h`, with no failure, trace entry or near-tie. The plan gives that set to Sparse as soon as an endpoint capacity is declared, binding or not. In the water run Sparse's longest accepted step is 1,000 h with `max_step` = 1 h.

Why it matters: whether a fast feature is seen depends on the planner's choice of method, and the documented remedy does nothing for Sparse. Recommended: one cap rule in one shared integration layer; until then, a trace entry when a step exceeds the cap.

### F2. Component against Sparse on the same model: only the closed form buys speed, and any finite upper bound forbids it
Category A, F. GENERAL. VERIFIED.

| model, run both ways | Component segment | Component cpu s | Sparse cpu s | result | largest difference |
| --- | --- | --- | --- | --- | --- |
| compartments n=5/10/20/40/80 | MatrixExponential | 0.114/0.101/0.153/0.261/0.634 | 0.734/0.942/1.143/2.000/5.583 | Component 6.4-9.3x faster | 1.9e-10 |
| 4 moving tanks, compartment form | MatrixExponential | 0.059 | 0.65 | Component 11x faster | error 2.4e-16 vs 7.1e-11 |
| aggregate_feedback n=5..80 | numerical | 0.626/0.648/0.743/0.945/1.422 | 0.237/0.353/0.477/0.583/1.140 | Sparse 2.6x to 1.25x faster | 2.2e-10 |
| stiff n=5/10/20 | numerical | 1.72/1.69/1.97 | 0.92/1.03/1.36 | Sparse 1.9x to 1.45x faster | 4.2e-10 |
| 4 moving tanks, numerical | numerical | 0.887 | 0.526 | Sparse 1.7x faster | same error 9.5e-11 |
| defensive_response (shipped; wall, median of 3) | numerical | 0.261 | 0.032 | Sparse 8.1x faster | 3.0e-16 relative |
| cyber_learning_loop (shipped; wall) | numerical | 0.947 | 0.208 | Sparse 4.5x faster | 3.0e-16 |
| reservoir (shipped; wall, 7 repeats) | numerical | 0.106 | 0.049 | Sparse 2.2x faster | 2.6e-14 |
| heat_wave (shipped; wall) | Affine + numerical | 8.74 | 8.66 | noise | 5.6e-9 |

- Why the numerical path is slower: one field evaluation at every half cap (defensive_response: 2,607 of 3,410 field evaluations come from `integrate.departure`; forced Sparse needs 91), and fitted recording (`record.segment` -> `fitted`, timeline/record.py:700 and :228, is 35 % of the cyber_learning_loop profile).
- The closed form's gate: continuous/kernels.py:662-663 returns None for a stock with a finite upper bound. Same decay: `in [0,]` gives MatrixExponential, 0.027 s, 10 pieces, error 7.6e-15; `in [0, 10000]`, a bound the decay cannot reach, gives the numerical path, 0.67 s, 245 pieces, error 6.6e-11.

Verdict: Component's ~5,000 lines buy 6-25x on unbounded linear compartments and cost 1.25-8x elsewhere. What its numerical path buys is the cap check that Sparse lacks (F1), not speed. Recommended: keep the closed forms as a fast path in front of one numerical integrator (integrate.py and sparse.py now do the same job), and let a bounded linear system use the closed form up to its first crossing.

### F3. The integrator is a small part of a run; interpretation and per-step services dominate
Category A, F. VERIFIED. Mechanisms GENERAL, shares SPECIFIC.

Exclusive cpu share (%) of the main labels, unprofiled run, wrapper cost removed:

| label | iv_fluid | cyber_loop | lumberton | heat_wave | washington_dc | prototype | instances n=80 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| interpreted expressions | 26.6 | 6.1 | 15.5 | 14.0 | 15.6 | 1.1 | 4 |
| Sparse settings for a field evaluation | - | - | 14.5 | 21.5 | 16.9 | 13.5 | 9 |
| triggers | 15.8 | 1.2 | 11.7 | 10.3 | 6.3 | 0.1 | 6 |
| plan queries at run time | 17.6 | 0.8 | 9.5 | 13.7 | 6.1 | 0.4 | 6 |
| Sparse segment start | - | - | 8.8 | 5.5 | 11.5 | 3.5 | 0 |
| Sparse step bookkeeping and field glue | - | - | 14.0 | 9.6 | 9.8 | 2.7 | 22 |
| local sharing: closed forms (network.Instant) | 5.1 | - | 9.6 | 4.8 | 6.2 | 8.9 | 14 |
| local sharing: HiGHS and forming its programs | - | - | 0.2 | - | 11.3 | 66.7 | - |
| ledger (Stocks) | 2.5 | 0.2 | 4.7 | 6.5 | 10.2 | 0.5 | 2 |
| recording | 5.2 | 40.9 | 1.7 | 2.1 | 0.9 | 0.5 | 6 |
| Radau step without the field | - | 39.8 (Component, with its field and checks) | 4.2 | 3.0 | 1.0 | 0.3 | 12 |
| cpu s | 0.155 | 0.919 | 2.78 | 9.39 | 18.1 | 87.8 | 9.21 |

- `Plan.expansion` (plan.py:2735-2739) is not memoized, though its callee `expanded` is (:2732): 653,212 plan calls in washington_dc, 866,844 in heat_wave.
- Trigger watching with what it calls is 48 % of cpu in lumberton and 43 % in heat_wave (`triggers._watch`, timeline/triggers.py:524).
- Prototype (SPECIFIC): 85,835 linear programs for 337 accepted Radau steps. 51.1 % of cpu (42.2 of 82.5 s) is inside the adaptive-quadrature fallback of `checked_amount` (continuous/transfers.py:352-400): 220 of 538 calls fall back, each node is a whole local-sharing solve, and 9,900 of the run's 16,915 rate evaluations happen there. Lumberton and three synthetic families have 0 fallbacks, heat_wave 6 (2.8 % of cpu), washington_dc 17 (4.2 %). A fallback costs 45 rate evaluations.
- A Sparse segment start costs 224 linear programs and 0.27 s in the prototype.

Why it matters: outside the prototype a faster integrator or solver would change little; the Python around them is the cost. Recommended, in order of yield: memoize `expansion`; compile hot expressions instead of interpreting them; bound `checked_amount` by the solver's own tolerance or integrate the legs as extra states; watch only triggers whose reads changed.

### F4. Every moment visits every set, trigger and history: cost grows as members x moments
Category A, F. GENERAL. VERIFIED.

| instances family, n | cpu s | Radau steps | bookkeeping calls | Recorder calls | trigger calls | plan-query calls | share of per-moment services |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 5 | 0.377 | 165 | 2,040 | 6,395 | 2,190 | 2,864 | 15 % |
| 20 | 1.761 | 655 | 18,705 | 46,858 | 22,691 | 24,439 | 21 % |
| 80 | 9.207 | 2,610 | 243,630 | 504,807 | 314,909 | 305,981 | 39 % |

The members are independent and Radau steps grow linearly, but service calls grow 9-15x per 4x members. `Ways.peek` scans every instance at every moment (timeline/ways.py:183-190) and `accept_incoming` commits every way (:224-232). The events family shows the same: 16x events give 18.8x cpu and 46x Recorder calls. Rationing (one Sparse set, n=5 to 40) is sublinear: 0.220 to 0.451 s. Why it matters: a model of many independent parts pays quadratically. Recommended: a queue of next-event times and dirty sets, so that a moment touches only what reads something that changed.

### F5. Deterministic to the bit; resume is a second code path that is not bit-identical for Sparse
Category B, E. VERIFIED.

- Determinism, 7 models from reservoir to heat_wave: two runs in one process give equal records and equal pickle bytes; fresh processes under PYTHONHASHSEED 0, 1, 12345 and random (0 and random for the two slowest) give the same SHA-256.
- Resume (breakpoint, `dumps`, `loads`, `resume` at every stop): 9 of 10 breakpoints on 6 models equal the uninterrupted record. Lumberton support_recovery at `support.next_batch.step[1]` (7 stops) does not: 3 of 320 histories differ from 140.4 h on, by up to 7.5e-5 scaled (0.049 USD); the trace is identical.
- Mechanism: the uninterrupted run keeps the SciPy solver and its step-size controller across windows (sparse.py:1678-1684). A checkpoint keeps only `last_step`, the last accepted and possibly truncated step (sparse.py:1746, saved.py:661), and resume rebuilds Radau with it as `first_step` (sparse.py:1668). Pieces after t=132 h: 8 h then 80 h uninterrupted; 7.15, 0.85, 0.85, 8.5 h resumed.
- The difference is inside that stock's declared tolerance (scale 1e9 USD gives 0.1 USD absolute; scenarios/water_controls_wipe/water.scn:180), so the documented promise holds.
- Records hold numpy scalars: uninterrupted `Piece(t=np.float64(7.0), ...)`, resumed `Piece(t=7.0, ...)`; equal by `==`, different pickles (8,367 against 9,356 bytes).
- A checkpoint carries the whole record so far: 8.9 MB of text mid-run for heat_wave.

Why it matters: two paths for one job, and a decision near a threshold could differ. Recommended: make continuing and resuming one path (rebuild the solver at every window from saved controller state); normalize numbers when a piece enters the record.

### F6. The report costs 0.2x to 3.3x the run
Category F. VERIFIED. Numbers SPECIFIC.

Wall seconds on the loaded machine. The report is every named value at 0 h and the horizon, the call `napkin run` makes (napkin/commands/run.py:135-137).

| model | compile | plan | run | report (values) | read of the same values |
| --- | --- | --- | --- | --- | --- |
| iv_fluid_shortage | 0.26 | 0.007 | 0.18 | 0.49 (180) | 0.011 |
| cyber_learning_loop | 0.11 | 0.003 | 1.04 | 0.21 (107) | 0.010 |
| lumberton support_recovery | 0.45 | 0.020 | 3.4 | 1.39 (304) | 0.026 |
| heat_wave_blackout | 0.32 | 0.022 | 12.9 | 6.8 (664) | 0.090 |
| washington_dc | 1.11 | 0.070 | 35.5 | 28.9 (1,092) | 0.19 |
| cyber_workforce_sketch | 0.57 | 0.096 | 216 | 707 (991) | 0.36 |

In heat_wave's report, 49 % is `proofs.reads` (napkin/program/proofs.py:1298; `_edges` runs 95,645 times for 664 values, so the read graph is walked again for each value) and 39 % is `record._fit` (timeline/record.py:2208). Recommended: build the read graph once per report and keep fitted histories.

### F7. The exact ledger's arithmetic is cheap and bounded; its cost is in reads and certified amounts
Category A. VERIFIED.

| model | horizon h | stocks | posts | exact reads (`Stocks.point`) | calls into fractions.py | largest numerator/denominator bits |
| --- | --- | --- | --- | --- | --- | --- |
| reservoir | 120 | 3 | 9 | 19 | 571 | 85/86 |
| iv_fluid_shortage | 1,440 | 23 | 112 | 1,323 | 12,043 | 16/1 |
| cyber_learning_loop | 219,000 | 4 | 80 | 81 | 5,982 | 68/52 |
| lumberton support_recovery | 2,160 | 36 | 476 | 8,464 | 262,249 | 75/54 |
| heat_wave_blackout | 1,800 | 97 | 2,045 | 37,202 | 1,133,093 | 253/254 |
| washington_dc | 2,160 | 133 | 1,717 | 46,870 | 2,767,056 | 85/66 |
| cyber_workforce_sketch | 43,800 | 67 | 2,680 | 5,050 | 2,419,761 | 79/76 |

Denominators do not grow: over cyber_learning_loop's 25 years the largest denominator per tenth of the horizon is 52, 49, ..., 49 bits; the prototype's goes from 74 to 76. The ledger's exclusive cpu is 0.2-10.2 % (F3 table). Posting is 0.1-0.3 %; the cost is exact reads (`Stocks.stock_balance`, 5-9 % inclusive) and, in one model, certifying leg amounts (F3). "Exact" means exact sums of rounded inputs: `rational` is `Fraction(float.__repr__(x))` (napkin/core/units.py:102-111). Recommended: keep it; cache a balance per stock and time within a moment.

### F8. MovingDeclared costs 7 ms per solve
Category F. VERIFIED on the docs model only (no shipped model uses it). One single-stock mover over 10 h makes 499 solves and 52,051 scipy.sparse constructions (104 per solve), about 3.4 s of that model's run. Recommended (remedy not tried): build the matrices once per segment.

### F9. cProfile's cumulative numbers are wrong on runs that call HiGHS (Python 3.13)
Category F. VERIFIED for cProfile; SUSPECTED for `tools/bench`. On the docs model the profile has no `Run.run` in its cumulative list, a total above wall time (29.0 s against 24.9 s), and `_once` (napkin/engine/solve/kept.py:387) with 4.27 s own but 0.0135 s cumulative. tools/bench/measure.py:298-301 attributes time through cProfile's caller edges. Recommended: exclusive timers at entry points (EXP3b, 200 lines).

## 3. DEAD CODE / BACK-COMPAT TABLE

| symbol | path:line | evidence of non-use | who still references it | safe to delete? |
| --- | --- | --- | --- | --- |
| adapter layer: `Step`, `Run`, `_RadauRun`, `ScipyRadau`, `Polynomial`, `_CvodeRun`, `SundialsBdf`, `ADAPTERS`, `DEFAULT` (~290 lines) | napkin/engine/solvers.py:55-93, 130-378 | engine imports only `radau_rate`, `retry_shorter` (continuous/integrate.py:18, continuous/rate_guard.py:22); all three methods build Radau directly; `sundials4py` is not installed | tests/engine/test_solver_adapters.py; file name in tests/test_api.py:73; docs/engine/verification.md:108 lists that test; docs/design/README.md:153, 157 claim the engine drives Radau through it | Yes, with its test. Or adopt it: it is the single integrator interface that F1 and F2 ask for |
| `Stocks.restore_missing` | napkin/engine/timeline/stocks.py:203-223 | "Older checkpoints posted some stocks lazily"; `resume` refuses any other engine version (timeline/__init__.py:76-79); it added 0 balances and 0 ranges in 40+ resumes | timeline/saved.py:769 | Probably (SUSPECTED: edited checkpoints not tested) |
| `Checkpoint.stops` default | napkin/program/checkpoint.py:183 | comment "older checkpoints identify only their current stop"; same refusal | none found | The default, yes; confirm with the checkpoint reviewer |
| "legacy `model` argument" of `report` | napkin/engine/report.py:193-197 | called legacy in its own docstring | tools/bench/measure.py:291; docstring example napkin/__init__.py:16 | After those callers pass `table=` |
| `LEDGER_PROBE` | napkin/engine/timeline/stocks.py:31-36, 50-51 | "Test-only ... Zero in every real run" | tests/engine/test_ledger_roundoff.py:63, test_port_invariance.py:411, three scenario tests | No; move behind a test seam |

## 4. CROSS-CUTTING OBSERVATIONS

- Docs against code: the step cap (F1) and docs/design/README.md:153 on solvers.py (table above).
- Model level, SPECIFIC: water.scn:178-182 declares scale 1e9 USD for money stocks in every variant, so small utilities (values of 4-6e3 USD) get 0.1 USD absolute tolerance, 4-5 significant digits; runs with different step sequences differ there by up to 2e-4 relative.
- The record has two shapes for one thing: Component pieces carry 9-coefficient fitted curves, Sparse pieces 4-coefficient step polynomials.
- Other reviewers' cProfile numbers on models with local sharing need the F9 caveat.

## 5. NOT COVERED

- No test suite run (by rule), no memory measurements, no `napkin sample` batches.
- Water variants other than lumberton, los_angeles and washington_dc; Declared and MovingDeclared beyond the docs model.
- The prototype's 707 s report was timed, not profiled; resume was tested without edits.
- `python -m tools.bench` itself was not run; its families module was driven directly.
- Wall times are unreliable under this load; cpu times are the evidence.

## How to re-run

Each command runs from `the repository root` as `NAPKIN_STORE=off .venv/bin/python <script> ...` (Python 3.13); every script's docstring gives its usage. Raw outputs sit beside the scripts, and the shell drivers in the same folder hold the exact command line of every batch. The small models (decay, pulse, closed-form variants, the docs model) are in the `models` subfolder, the generated families in `families`.

| experiment | script | arguments used | raw output |
| --- | --- | --- | --- |
| EXP1 census | scratch/work/x3-perf-experiments/exp1_one.py | `<model> [--named RUN] [--run-it] --out FILE` | scratch/work/x3-perf-experiments/exp1_runs.jsonl |
| EXP2 A/B on a model | scratch/work/x3-perf-experiments/exp2_ab.py | `<model> --repeats 3 --out FILE` | scratch/work/x3-perf-experiments/exp2_models.jsonl |
| EXP2 moving tanks | scratch/work/x3-perf-experiments/exp2_tanks.py | `--tanks 4 [--compartment] --repeats 3` | scratch/work/x3-perf-experiments/exp2_tanks.jsonl |
| EXP2 segment forms, field evaluations | scratch/work/x3-perf-experiments/exp2_segments.py | `<model> [--named RUN] [--profile N]` | scratch/work/x3-perf-experiments/exp2_segments_forms.txt |
| EXP2 pulse, Component against forced Sparse | scratch/work/x3-perf-experiments/exp2_pulse.py | the `pulse_time` model folder, then the `pulse_state` one | scratch/work/x3-perf-experiments/exp2_pulse.txt |
| EXP2 pulse, the plan's own choice of Sparse (no patch) | scratch/work/x3-perf-experiments/exp2_pulse_natural.py | the `pulse_state_natural` and `pulse_state_resolution` model folders | scratch/work/x3-perf-experiments/exp2_pulse_natural.txt |
| EXP3 cProfile, phases | scratch/work/x3-perf-experiments/exp3_profile.py | `<model> [--named RUN] --out PREFIX` | scratch/work/x3-perf-experiments/exp3_lumberton_recovery.txt (top 30 lists; one file per model) |
| EXP3b exclusive cpu partition | scratch/work/x3-perf-experiments/exp3b_timers.py | `<model> [--named RUN] [--limit 0] --out FILE` | scratch/work/x3-perf-experiments/exp3b_timers.jsonl |
| EXP3c who asks for the rates | scratch/work/x3-perf-experiments/exp3c_fieldcalls.py | `<model> [--named RUN] --more [--who]` | scratch/work/x3-perf-experiments/exp3c_fieldcalls.jsonl |
| EXP3d report profile | scratch/work/x3-perf-experiments/exp3d_report.py | `<model> [--named RUN]` | scratch/work/x3-perf-experiments/exp3d_report_heat_wave.txt |
| EXP3e amounts for the ledger | scratch/work/x3-perf-experiments/exp3e_amounts.py | `<model> [--named RUN]` | scratch/work/x3-perf-experiments/exp3e_amounts.jsonl |
| EXP4 ledger | scratch/work/x3-perf-experiments/exp4_ledger.py | `<model> [--named RUN]` | scratch/work/x3-perf-experiments/exp4_ledger.jsonl |
| EXP5 determinism, resume | scratch/work/x3-perf-experiments/exp5_determinism.py | `<model> [--named RUN] [--stage ORIGIN]` | scratch/work/x3-perf-experiments/exp5_lumberton_recovery.json (one file per model) |
| EXP5 resume difference | scratch/work/x3-perf-experiments/exp5_resume_diff.py | `scenarios/water_controls_wipe/variants/lumberton --named support_recovery --stage 'support.next_batch.step[1]'` | scratch/work/x3-perf-experiments/exp5_resume_diff_lumberton.txt |
| EXP5 runs with a capped Radau step | scratch/work/x3-perf-experiments/exp5_stepcap_reference.py | same model and stage, `--caps 8,2,0.5` | scratch/work/x3-perf-experiments/exp5_stepcap_reference_lumberton.log |
| EXP5 numpy scalars in records | scratch/work/x3-perf-experiments/exp5_canonical_diff.py | `examples/incident_response_tempo --stage 'attack.attempt.step[0]'` | printed |
| EXP6 scaling | scratch/work/x3-perf-experiments/exp6_one.py | `<family> <n> --out FILE` | scratch/work/x3-perf-experiments/exp6_scaling.jsonl |
| EXP7 step cap | scratch/work/x3-perf-experiments/exp7_dense.py | the `decay*` model folders | scratch/work/x3-perf-experiments/exp7_dense_resolution.txt |
| EXP7 closed-form gate | scratch/work/x3-perf-experiments/exp7_forms.py | the four `closed_*` model folders | scratch/work/x3-perf-experiments/exp7_forms.txt |

Checkpoint notes with every intermediate number: scratch/notes/x3-perf-experiments.md
