# Review e4: Component and the continuous integrator

This page is the report of one reviewer of the [audit of December 2026](../README.md), as the
reviewer wrote it. The engine was at commit `3cefe5f`. The page is evidence, not a page of the
documentation: it does not follow the writing style of the project. A path that starts with
`scratch/` names a working file of the audit that the repository does not hold.

Reviewer `e4-component-continuous`, HEAD 3cefe5f. No tracked file was changed (`git status` is clean) and experiments patched process memory only. One ignored bytecode cache file was written by an import; see the end.

The two main results are outcomes that depend on the method the plan picks:

- **Sparse silently loses what Component finds** (F1). A condition true for 12.6 h or 40 h is counted as 0 h or 4,086.6 h, and a pulse 2 h wide adds nothing. No failure is reported.
- **Component refuses valid models that Sparse and the reference interpreter solve** (F2): 6 of the 200 random networks of one of the project's own tests, which skips them.

Per the owner's clarification, "no shipped model uses it" is reported as a verification risk, not as a reason to delete. Every deletion below rests on code structure: no caller, a constant value, or a second copy of a rule.

## 1. Area summary

- Component (`napkin/engine/timeline/component.py`) runs one connected set with directed flows where each store meets at most one flow per side, up to 150 stores (`plan.py:202`, `plan.py:3017-3026`).
- Per segment it tries a closed form (`kernels.py`: a line or a matrix exponential). Otherwise `integrate.numerical_segment` runs `integrate.radau`, the engine's own loop around SciPy's `Radau`.
- `fields.Field` evaluates rates, `allocation.Allocation` shares at bounds by a linear programme, and `integrate.far_sides` picks branches after a switch.
- Sparse and MovingDeclared reuse the branch code, `rate_guard`, `transfers` and `dense`, but each has its own Radau loop.
- About 3,300 lines serve only Component; about 2,500 are shared.

Lines of top-level definitions (imports and docstrings are not counted), by a reachability script with manual corrections:

| File | Lines | Component only | Shared | Tests only or unreferenced |
|---|---|---|---|---|
| `timeline/component.py` | 920 | 920 | 0 | 0 |
| `continuous/integrate.py` | 1,827 | 827 | 860 | 0 |
| `continuous/kernels.py` | 700 | 540 | 111 (a) | 6 |
| `continuous/rate_guard.py` | 548 | 0 | 504 | 0 |
| `continuous/transfers.py` | 506 | 0 | 435 | 0 |
| `engine/allocation.py` | 502 | 366 | 100 | 0 |
| `engine/solvers.py` | 378 | 0 | 21 | 273 |
| `continuous/dense.py` | 351 | 51 | 231 | 0 |
| `continuous/fields.py` | 307 | 288 | 0 | 0 |
| `napkin/expressions.py` | 202 | 50 | 28 | 59 |
| `continuous/system.py` | 169 | 107 | 19 | 0 |
| `continuous/highs.py` | 125 | 0 | 83 | 0 |
| `core/faces.py` | 113 | 95 | 0 | 0 |
| `core/derivatives.py` | 110 | 0 | 67 | 0 |
| `continuous/affine.py`, `walk.py` | 109 | 0 | 81 | 0 |
| `continuous/segment.py`, `bounds.py` | 118 | 85 | 0 | 0 |
| Total | 6,985 | 3,329 | 2,540 | 338 |

(a) `Affine`, `MatrixExponential` and `expm` are read outside Component only by the Component-specific recorder (`record.py:700-748`).

## 2. Top findings

Q1 to Q6 are the questions of my brief.

### F1. One model, different outcomes: Sparse silently loses what Component finds (E, A). VERIFIED by experiment. Q2, Q5

Three Radau loops give the step cap three meanings:

- **Component**: the solver is unlimited (`integrate.py:1778`; `solver_step` always returns `math.inf`, `system.py:43-46`). Inside a long step the loop reads the roots at each cap interval and the field at each half (`integrate.py:586-618`).
- **Sparse**: `Radau(...)` has no `max_step` (`sparse.py:1663-1672`), and `_turns` reads each gap only at the two ends of a step (`sparse.py:1056, 1067-1068`).
- **MovingDeclared**: a hard cap, `max_step=numerics.max_step` (`declared.py:1833-1842`).

A second hole: `crossing_time` returns nothing when a step starts off the held side (`if side is not None and first * side <= 0: return None`, `integrate.py:224-225`), and nothing checks a held sign against the actual side at a step end.

In each row the plan chose the method itself and `record.failure` is `None`. The default resolution is 1 h.

| Model | Method | Exact | Result |
|---|---|---|---|
| Hours while `level >= mark`; one inflow per store (`window2.py one`) | Component | 12.649119 h | 12.649162 h |
| Same mathematics, feed split into two stores (`window2.py two`) | Sparse | 12.649119 h | 0.000000 h |
| Same, lower mark | Sparse | 40.000254 h | 4086.599205 h |
| Same, lower mark | Sparse | 89.445564 h | 89.445584 h |
| First model, window below the cap | Component | 0.489898 h | 0.000000 h (the documented resolution) |
| Pulse 0.1 h wide in a rate that reads a stock running like a clock (`pulse3.py`) | Component | 0.177245385 | right to 3e-12 |
| Same pulse through two flows (`pulse4.py`) | Sparse | 0.177245385 | 0.000000000 |
| Same, pulse 2 h wide | Sparse | 3.544907702 | 0.000000000 |
| Same, pulse 10 h wide | Sparse | 17.724538509 | 17.724538509 |

The comment "Every numerical field observes declared physical resolution" (`integrate.py:1749`) is untrue for Sparse.

Recommended change:

1. One Radau loop in `continuous/` for all three methods, with Component's reading of roots and field inside long steps.
2. At each accepted step end, check every held sign against the actual side; locate the crossing or fail by name.
3. Add both models to `tests/engine/test_timeline_long_steps.py` for every method.

### F2. Component refuses valid models that Sparse and the reference solve (B, E). VERIFIED by experiment. Q1

- `Held.bound_allocation` raises "rests on a bound between a flow in and a flow out whose rates move" (`component.py:237-254`).
- `tests/engine/test_clock_moments.py:66-68, 231-232` skips such seeds: "the engine has no answer there".
- Experiment (`noanswer.py`) on that test's 200 random networks: 6 are refused (seeds 38, 105, 109, 129, 153, 189). The reference interpreter covers 5 and runs each to the end. Forced to Sparse (`plan.LIMIT = 0`), all 5 run to the end within 4.4e-15 of the reference.
- Cause: Component has its own copy of sharing at bounds (`allocation.py:137-502`, 366 lines, a linear programme), not local sharing (`network.Instant.settle`). `docs/engine/owners.md:79` calls it one of the "Other copies of the rule".
- `docs/engine/methods.md:192-194` documents the stop; `docs/known-issues.md` omits it.

Recommended change: now, plan the set as Sparse where `Held` would refuse. Later, remove `Allocation` and `Held` (F3).

### F3. Component's closed forms pay; its numerical path is a second copy of Sparse's (A, F). VERIFIED. Q1

Timings come from a loaded 4-core machine; read them as ratios.

| Case | Component | Sparse |
|---|---|---|
| `tools/bench/port/s1-engine/bench_moving_tanks.py` (numerical path) | 1.83 to 2.09 s | 1.09 to 1.32 s |
| Same with `--compartment` (closed form) | 0.157 s | 1.216 s |
| Linear chain of 10 / 40 / 100 stores (closed form) | 0.085 / 0.255 / 1.65 s | 0.754 / 1.41 / 3.13 s |
| Nonlinear chain of 10 / 40 / 140 stores (numerical) | 0.78 / 0.96 / 2.0 s | 0.66 / 1.18 / 3.25 s |

- Closed forms are 2 to 9 times faster, and exact.
- On the benchmark that `docs/design/measurements.md:161-200` cites (Component 0.54 s a run, Sparse 1.97 s), Component is now 1.4 to 1.7 times slower. 76% of its time is `record.fitted`: the Component-only recorder evaluates the field again at fit points (`record.py:700-748`), where Sparse reuses the step's samples (`record.py:312`).
- The tests treat Component as an optimisation: 15 test files and one bench tool force Sparse by patching `plan.LIMIT` to 0 and expect the same readings.

Recommended change: keep the classifier and the two kernels as a closed-form fast path (about 650 lines). Send every other segment to the single loop of F1, with Sparse's field and local sharing. This removes `numerical_segment`, `Roots`, `fields.py`, `Allocation`, `Held` and most of `system.py`: about 1,700 to 1,900 lines plus tests. Risk: high. Guards: `tests/engine/test_port_invariance.py`, `test_timeline_long_steps.py`, `tests/reference/`.

### F4. Component gives SciPy a nearly dense Jacobian pattern (E). VERIFIED

- `Field.jacobian_pattern` merges all flows that share a stock and marks every row against every dependency (`fields.py:288-305`).
- For a chain of 10, 40 and 140 stores it marks 91 of 100, 1,561 of 1,600 and 19,461 of 19,600 entries. Sparse marks 19, 79 and 279.
- At 140 stores Component needs 3,100 field evaluations, Sparse 2,081.

Recommended change: use Sparse's pattern (about 20 lines); moot after F3.

### F5. The step cap machinery is needed, but only Component has it (A, E). VERIFIED by experiment. Q5

- The machinery: `apart`, `departure`, `next_limit`, `Limit`, `AIM`, `WORTH`, `LONGEST_WAIT` (`integrate.py:361-472`) and the `check` branches of `radau` (`integrate.py:577-640`). Inside a long step it evaluates the field at each half cap and rejects the step when the dense slope disagrees.
- It patches a real hole, so trusting error control is not enough: error control sees only the three collocation points of a step.
- The rate guard (`rate_guard.py`, all three methods) closes the same hole only for rates that read the clock `t`. For a feature driven by a state, the cap check is the only defence (F1, last rows).

| Pulse in a rate that reads `t` (the project's test: 5 cells, 42 days) | Time | Relative error |
|---|---|---|
| Component, cap check and guard | 28.9 s | at most 6e-11 |
| Component, guard only (`check=None`) | 24.2 s | identical digits |
| Component, cap check only | 11.0 s | at most 7e-11 |
| Sparse, guard only | 23.0 s | identical digits |
| Sparse, neither | 0.16 s | 1.0: all five pulses missed |
| One 0.01 h pulse between two half-cap samples: Component, cap check only | 0.27 s | 1.0: missed |
| Same with the guard | 3.9 s | 7e-11 |

- The cap check is a sampling rule, not a guarantee below half the cap. It costs two field evaluations per cap interval in every long step.
- The guard is a guarantee for clock-reading rates but expensive: for one cell, 58% of 13.7 s, 409,889 interval evaluations, and 1,234 step attempts for 625 accepted steps.

Recommended change: keep the cap check, in the single loop (F1). Where the guard certifies a rate that reads only `t`, measure whether the field samples can be skipped.

### F6. Switching: a sound skeleton, numerical probes where the textbook uses a derivative, and no sliding mode (A, B). VERIFIED by reading; the link to the second known issue is SUSPECTED. Q3

| Piece (`integrate.py`) | What it does | Textbook equivalent | Verdict |
|---|---|---|---|
| `switching_surfaces`, `surfaces_of`, `switch_pairs`, `switch_layers`, `flow_switches` (712-806) | collects the comparison pairs (a, b) of the rate formulas, in dependency order | event functions g = a − b | fine |
| `comparison_side`, `band_root`, `contact_band` (306-358) | the side −1, 0 or +1, with an equality band | event with a tolerance band | fine; the band creates the band-exit code |
| `branch_expression` (1166-1262) | rewrites the formulas with the held signs, so the field is smooth in a segment | freezing the discrete mode | good; keep |
| `Root`, `Roots`, `segment_roots`, `switching_roots`, `release_root` (36-206, 687-709, 1265-1328) | Component's event functions, with three evaluators | event vector | Component only; Sparse has its own |
| `locate`, `crossing_time`, `switch_time`, `first_outside` (218-347) | root on the dense output: brentq, a relative refinement, a band refinement | event location | fine apart from F1 |
| `far_sides` (1395-1607), `starting_sides`, `clock_sides`, `departing_branches` (1017-1106), `CurvedMotion` (864-979), `affine_departure` (982-1014), `consistent_departure` (1121-1163) | chooses the mode after an event | the sign of dg/dt on each side | probes instead of a derivative (below) |
| `exits_of_held_comparisons`, `departing_ledgers`, `_outside_held_face` (1610-1724) | stocks held on a bound; ledgers that only grow | none | residual special cases |
| `reversal_reason`, `chattering`, `Limit.accepted` (1109-1118, 1661-1705, 440-450) | stops by name when both sides push back | Filippov sliding mode | missing: the run stops |

- The departure direction is found by probing: a step of `sqrt(eps)` along the drift; a walk over 8 neighbouring clock floats (`integrate.py:1078-1088`); DOP853 trials on a ladder of 1 to 32 steps; a fixed point with limit 27; a brute-force search over 3^k signs for k up to 3.
- `affine_departure` is the analytic rule, for affine operands only. `core/derivatives.py` differentiates any formula, but only `rate_guard` uses it.
- "Both sides push back" is a sliding mode, and the engine has none. That is the mechanism of the known issue "A store cannot slide on its bound", and probably of "Integration can make no progress where many rates chatter" (not reproduced).
- Verification risk, not proof of dead code: no everyday test (13,509 tests) executes `band_edges` (`integrate.py:1457-1459, 1571-1579`), either retry loop of `numerical_segment` (1787, 1794-1802), or the exits at 1135 and 1160. `docs/engine/owners.md:154` lists the float walk with "No test in tests/".

Recommended change: decide the departure from the derivative of g on each side, and treat "both sides push in" as sliding with the rate that keeps g at zero. This replaces `CurvedMotion`, the float walk and most of `departing_branches` (about 300 lines) and addresses the sliding issue. Risk: high. Guards: `tests/engine/test_switch_segments.py`, `test_chattering.py`, `test_clock_moments.py`.

### F7. `solvers.py` is a retired solver comparison; the CVODE path is dead (D). VERIFIED. Q2

- Production imports only `radau_rate` (`solvers.py:94-100`) and `retry_shorter` (`solvers.py:114-127`).
- The adapters (272 lines) serve only `tests/engine/test_solver_adapters.py` (421 lines).
- `sundials4py` is neither installed nor a dependency, so about 175 lines never run, even in tests.
- `docs/design/README.md:153` wrongly says the engine drives Radau through `solvers.py`.

Recommended change: delete about 340 lines and the test. Risk: low.

### F8. No test executes the proof behind the "coupled repayment" closed form (verification risk). VERIFIED for the everyday tier; the deep tier was not run

- `repayment_shapes` matches `min(debt / a, max(zero, cash - floor) / b)` (`kernels.py:392-430`). A certificate (`kernels.py:462-494, 541-543`) then licenses the exact kernel, and a root kind watches the surface (`integrate.py:72-74, 1279-1283`).
- No test executes the match or the certificate. The only test reference is a hand-made root (`tests/engine/test_radau.py:491`).
- A wrong certificate would give such a model a wrong closed form without warning.

Recommended change: add models of this shape and compare Component, Sparse and the reference. I do not recommend deletion on usage grounds; whether a shape-specific fast path belongs in a general engine is the owner's call.

### F9. Five evaluators of the same formulas, with silent fallbacks (A). VERIFIED by reading; disagreement SUSPECTED unlikely. Q4

- The same formulas go through: the tree interpreter (lazy `Formulas`, `system.py:120-145`); generated programs compiled in four places (`system.py:84-93`, `fields.py:81-120`, `fields.py:133-156`, `Roots`); the interval prover (`rate_guard`); exact rational polynomials (`transfers.py`); affine forms (`affine.py`).
- Fallbacks are silent: `self._program = False` after `except (SyntaxError, RecursionError, ValueError)` (`fields.py:108-109`); `return None` after `except (ArithmeticError, ValueError, TypeError, KeyError)` (`fields.py:116-117`); `except Exception: pass` (`integrate.py:164-165`).
- The program is eager and the interpreter lazy, so a formula that fails on an untaken side makes every evaluation run twice, with no note.
- No test executes the compile-failure fallbacks (`fields.py:108-109, 151-152`; `system.py:92-93`).
- Both paths come from one code writer (`core/evaluation.py`), so numerical disagreement is unlikely; not checked.

Recommended change: one compiled program per branch, shared by field and roots; note every fallback; test the compile-failure path.

### Small modules. Q4

| Module | Purpose | Production callers | Verdict |
|---|---|---|---|
| `rate_guard.py` (548) | proves with interval arithmetic that a clock-reading rate stays near its Radau stage samples; else shortens the step or notes `rate_unresolved` | `way.py:19-64`, then `sparse.py:1687`, `declared.py:1843`, `component.py:572` | needed (F5) but costly; no test executes the body of `_order` (344-375) |
| `walk.py` (40) | a trampoline against Python's recursion limit | 8 modules | needed; `core/faces.py` has a private copy (`walked_from`) |
| `system.py` (169) | Component's context: `Context`, `Formulas`, `Run`; also `step_cap`, `run_settings` | Component; `run.py:69` | goes with F3 |
| `affine.py` (69) | linear forms of formulas | `kernels.py`, `affine_departure` | needed |
| `core/derivatives.py` (110) | symbolic derivative | `rate_guard.py:287, 337, 357` only | needed; reuse it for F6 |
| `core/faces.py` (113) | proves a formula constant on the zero faces of stocks | `kernels.py:498` only, always with an empty set (`kernels.py:453-454`) | leftover: its one caller can never use what it adds |

## 3. Dead code and backward compatibility

| Symbol | Path:line | Evidence of non-use | Who still references it | Safe to delete? |
|---|---|---|---|---|
| Solver adapters (`Run`, `Step`, `ScipyRadau`, `_RadauRun`, `RadauRate`, `_Counted`, `SolverFailure`, `ADAPTERS`, `_candidates`) | `solvers.py:55-91, 103-111, 130-182, 366-377` | no production import | `tests/engine/test_solver_adapters.py` | yes, with the test |
| CVODE path (`_CvodeRun`, `SundialsBdf`, `Polynomial`, `_chebyshev`) | `solvers.py:185-363` | `sundials4py` is not a dependency and is not installed | the same test | yes |
| `DEFAULT` | `solvers.py:378` | no reference | none | yes |
| `Expression`, `compile_expression`, `infer`, `validate_domains`, `domain_prover` | `expressions.py:54-92, 143-149, 186-202` | no production import; the module is internal (`napkin/__init__.py:32-33, 65-78`) | `tests/model/test_contracts.py`, `tests/engine/test_erf.py`, `tests/test_bench.py`, `tests/core/test_ops.py`; three names as strings in `tools/bench/measure.py:52-59` | yes, after pointing the tests at `core/` |
| `kernels.Segment` | `kernels.py:64-69` | no reference in the repository | none | yes |
| `radau(check=None)` and roots given as plain callables | `integrate.py:480, 524, 530-535`; `locate` at 284 | production always passes `check=s.max_step` and a `Roots` (`integrate.py:1768, 1773`) | `tests/engine/test_radau.py` | yes, with F1 |
| `solver_step` | `system.py:43-46`; `component.py:63, 137, 143, 431`; `integrate.py:1778` | always `math.inf`; its argument is unused | a monkeypatch in `tests/engine/test_timeline_long_steps.py:138` | yes |
| `resolution_policy`, `actual_max_step_h`, `integration_segments` | `system.py:49-60`; `integrate.py:1752-1753, 1813-1820` | written and never read; the list grows with every segment | `tests/engine/test_turning_values.py:144` | yes |
| `Run.zero_faces` | `system.py:152-159`; `fields.py:162, 182-185, 231`; `allocation.py:148-173, 417, 461`; `saved.py:626, 1007` | only `.clear()` and the checkpoint restore write it; its docstring says it stays empty | the checkpoint format | yes, with the checkpoint field |
| `base`, the rates of states that are no flow | `fields.py:194-195, 248`; `allocation.py` | always zeros ("a component has none") | none | yes |
| `Advance.exact` | `segment.py:29, 55` | no reader | none | yes |
| `Network.flow_index`, `Network.horizon` | `component.py:105, 142` | no reader | none | yes |
| `getattr` defaults for `stock_at` and `integration_atol` | `integrate.py:1357, 1776` | always set (`component.py:434, 451`) | none | yes |
| `core/faces.py` and `stock_face_dependencies` | `core/faces.py`; `expressions.py:177-183` | the only caller passes an empty set | `tests/core/test_faces.py`, `tests/model/test_shared_formulas.py`, `tests/model/test_contracts.py`; a name string in `tools/bench/measure.py:53` | yes |
| State nudge from the first result of `far_sides` | `fields.py:189-191`; `sparse.py:985-986`; `declared.py:1649` | applied only when no branch is installed, and `far_sides` installs one per layer (`integrate.py:1583-1585`); no test reaches it; MovingDeclared discards it | none (Sparse's clock nudge at `sparse.py:988` is live) | SUSPECTED unreachable: assert first |
| Failure in `Allocation.check_policies` | `allocation.py:250-251` | SUSPECTED unreachable under the eligibility rule; no test reaches it | none | with F3 |
| Repayment certificate | see F8 | not dead: untested | `tests/engine/test_radau.py:491` | no; test it |

## 4. Cross-cutting observations

- **Method override**: tests can select a method only by patching `plan.LIMIT`. Add an explicit override and run the invariance tests through it.
- **SciPy private internals**, in six places: `scipy.integrate._ivp.radau.C` (`rate_guard.py:16`, `transfers.py:21`); snapshots of `vars(solver)` (`integrate.py:540`, `solvers.py:114-127`, Sparse); DOP853's `_estimate_error` (`integrate.py:860`); `scipy.optimize._highspy._core` (`highs.py:22`); replacing `solver.fun` (`transfers.py:282-289`); writing `solver.t_bound` and `status` (`sparse.py:1681-1684`).
- **Tolerances**: defaults are rtol 1e-9 and atol factor 1e-10 (`program/config.py:98-108`), against the owner's "1e-7 against 1e-10 means nothing". The tanks benchmark takes about 100 Radau steps per tank for 12 h.
- **BLAS threads**: `kernels.expm` on a 101 by 101 block took 24 s for 15 calls with default threads on the loaded machine; the whole run took 1.65 s with one thread.
- **Duplicates**: the stall counter (`integrate.py:440-450`, `sparse.py:1464-1481`); the chattering message (`integrate.py:1661-1705`, `sparse.py:1483-1498`); the evaluation-budget save and restore, six times in `component.py`.
- **Stale documentation**: `docs/design/README.md:153`; the `highs.py` docstring cites a non-existent `fields.Field._linear_program`; `docs/engine/methods.md:267-279` describes the cap as general; the Component numbers in `docs/design/measurements.md:161-200`.

## 5. Not covered

- The deep test tier and the catalogue were not run; "no test executes" means the everyday tier.
- The soundness of the interval mathematics in `rate_guard` and of the linear programme in `Allocation`.
- MovingDeclared's loop was only skimmed, and F1's models were not run on it. Sparse's keyed `_switch` (`sparse.py:797-815`) checks only the step end and probably shares the weakness (SUSPECTED).
- The chatter known issue was not reproduced.
- How checkpoints (`saved.py`) store Component's state.

Scripts: `scratch/work/e4-component-continuous/` (`window2.py`, `noanswer.py`, `pulse.py` to `pulse4w.py`, `chain2.py`, `prof_tanks.py`, `reach.py`).
Checkpoint notes with all evidence: `scratch/notes/e4-component-continuous.md`.

Side effect: `noanswer.py` imported `tests/engine/test_clock_moments.py` by path, so Python wrote the git-ignored cache file `tests/engine/__pycache__/test_clock_moments.cpython-313.pyc`. I left it in place; deleting is also outside a read-only brief.
