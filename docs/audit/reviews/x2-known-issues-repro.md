# Review x2: small models on the engine and on the reference interpreter

This page is the report of one reviewer of the [audit of December 2026](../README.md), as the
reviewer wrote it. The engine was at commit `3cefe5f`. The page is evidence, not a page of the
documentation: it does not follow the writing style of the project. A path that starts with
`scratch/` names a working file of the audit that the repository does not hold.

**Reviewer x2-known-issues-repro: what the engine actually does on small generic models**

Engine under test: `the repository root` at HEAD 3cefe5f, unmodified. "Patched" means a scratch copy with `docs/scoping/sliding-bound.patch` applied by `patch -p1`.
`W` = `scratch/work/x2-known-issues-repro`. Every `W/...` path below is under it.
Working notes with every intermediate result: `scratch/notes/x2-known-issues-repro.md`.

## 1. AREA SUMMARY

I ran models instead of reading code: 167 small models (1 to 5 stores, under 30 lines, almost all under 1 s) on the engine and on the reference interpreter (`tests/reference`), 742 scan runs, the committed sweep files, and instrumented runs of the cyber prototype. After the owner's clarification the small generic models are the result. The prototype only confirms them.

Main results:

- Two defects that `docs/known-issues.md` does not list appear in one-store and two-store models. The sparse integrator gives a silently wrong answer (row 1). Any stock that settles on its goal stops the run (rows 2 and 3).
- "Incompatible crossing levels" is documented as a second symptom of the sliding bound. It is a separate defect: it stops the exact method on a two-store model whose numbers reach 1e8, and the patch does not fix it (row 5).
- The sliding-bound stop needs only 2 stores and 3 plain flows. The patch applies cleanly to HEAD and fixes it on Lines and Sparse (row 4).
- "Integration made no progress. chattering" is not chattering (finding 5). I have no small model for it.

Reference interpreter over the 167 models: it ran 60 and answered `NotCovered` on 107. Of the 51 that both ran, 48 agree to roundoff and 3 differ (row 1). The engine stopped on 9 models that the reference runs (rows 5 and 6).

Re-run, from `the repository root`:

```
NAPKIN_STORE=off PYTHONPATH=the repository root timeout 60 .venv/bin/python W/matrix.py --limit 10 MODEL_OR_FOLDER ...  # engine, reference, largest difference
NAPKIN_STORE=off PYTHONPATH=the repository root timeout 60 .venv/bin/python W/both.py MODEL T1,T2,...                  # values side by side
NAPKIN_STORE=off timeout 60 .venv/bin/napkin run W/pkg/NAME --at 1h,2h                                               # the real CLI
cd W/patched && NAPKIN_STORE=off PYTHONPATH=W/patched .venv/bin/python W/matrix.py ...             # patched engine, patched reference
```

CLI packages in `W/pkg/`: `pulse_two_inflows`, `goal_plain_gap`, `goal_max_gap`, `logistic`, `crossing_levels_lines`, `component_full_tank_clock`, `sliding_two_stores`, `sliding_five_stores`, `fair_tier`, `missed_pulse_sparse`, `missed_pulse_component`, `crossing_levels`, `component_full_tank`, `component_full_tank_spec_idiom`.

Code that the results implicate:

| File | Lines | What it decides here |
| --- | ---: | --- |
| `napkin/engine/timeline/sparse.py` | 1963 | Radau with no step cap; "made no progress"; the fixed chattering text |
| `napkin/engine/continuous/integrate.py` | 1827 | `crossing_time`, `consistent_departure`, the step cap of Component (`Limit`) |
| `napkin/engine/continuous/fields.py` | 307 | the sign test of a request, also on trial states |
| `napkin/engine/timeline/lines.py` | 453 | `asked_of`: the same sign test for Sparse |
| `napkin/engine/timeline/stocks.py` | 1025 | placement; "incompatible crossing levels" |
| `napkin/engine/timeline/run.py` | 1324 | `own_scale`, `comparison_band`, `sizes_of` |
| `napkin/engine/departure.py` | 98 | the release rule that raises "no rates that hold" |
| `napkin/engine/timeline/network.py` | 1297 | claim levels taken from the bound flags |
| `napkin/engine/timeline/component.py` | 920 | `Held`: the stop at a bound |
| `napkin/engine/allocation.py` | 502 | the second allocation rule ("cut") |
| `napkin/engine/timeline/plan.py` | 3297 | choice of method; `rigid` |
| `napkin/engine/continuous/dense.py` | 351 | exact bound crossings on the dense cubic |
| `napkin/engine/continuous/rate_guard.py` | 548 | the pulse guard, for explicit time only |

## 2. EVERY STOP AND EVERY WRONG OR ODD ANSWER

Each row gives the smallest model I have, the exact outcome, the methods, and the verdict of the reference interpreter. `NotCovered` is the reference's own limit (`tests/reference/errors.py`), not agreement that the model has no answer.

| # | What happens | Smallest model | Exact message or values | Methods | Reference interpreter |
| --- | --- | --- | --- | --- | --- |
| 1 | **Silently wrong.** A rate branch that is entered and left inside one step is never seen. | `W/extra/p7_pulse_two_inflows.scn` (2 stores, 3 flows, no setting, no capacity) | Runs, exit 0, no trace entry. `shop.sold` = 3 at 6 h and 12 at 24 h. Correct: 5 and 16. At 6 h `shop.sell.request` = 1 and `shop.sell.actual_rate` = 0. `max_step` from 1 h down to 0.01 h and `resolution 0.05 h` change nothing. Also `W/missed/p2_pulse_sparse_center6.scn` (a non-binding `inflow.capacity = 100 L/h`): sold 0, correct 4. `W/extra/p8_pulse_inventory.scn`: sold 0, correct 4. | Sparse: any pulse shorter than a step (steps of 10 h here, 135 h in the prototype). Component: only pulses under half the step cap (`W/extra/p10_short_component.scn`: 0.0, correct 0.1333; documented; `resolution 0.05 h` fixes it). MovingDeclared finds it (`W/extra/p6_pulse_solver.scn`: 4.0). A pulse written with `t` is found. | Ran: 16. It disagrees by the whole pulse. |
| 2 | **Stop.** A request that falls to zero at equilibrium. | `W/goal2/h2_grow_only_plain.scn` (1 store, 1 flow, `request = formula((2 L - this.level) / (10 h))`). Logistic growth: `W/goal2/j1_logistic_component.scn` (1 store, 1 flow). | Component: "Negative flow rates: ['tank.grow']", and the CLI says "the run failed at 0 h". The evaluation that raises is a trial stage at 217.34 h with level 2.0000000016560455. Sparse (`W/goal2/h10_plain_sparse.scn`): stop at 170.532 h, "Negative flow rates: tank.grow asks -1.13145e-10 at 182.937 h". Logistic: Component, same text "at 0 h" (trial at 128.64 h, x = 10.000000007506607); Sparse stop at 109.033 h, "pop.grow asks -3.98409e-09 at 115.416 h". 8 of 8 such models stop. Horizons up to 200 h run. | Component, Sparse | `NotCovered`: "a request that reads a store while that store moves in a feedback loop" |
| 3 | **Stop.** The same goal with the gap guarded by `max(0, ...)`. | `W/goal2/h1_grow_only_max.scn` (1 store, 1 flow) | Component, at 295.87021535926476 h: "cannot resolve the departing comparisons at 295.87 h: 0 L against 2 L - tank.level". Sparse (`W/goal2/h11_max_sparse.scn`): 340.64140276852766 h, same text. It depends on the numbers and on the horizon: a goal of 2.3 L with 7 h runs to 100000 h; `W/noprogress/zero_floor0_example_1.scn` stops at its horizon of 10000 h and runs with 9000 h or 11000 h. | Component, Sparse | `NotCovered` |
| 4 | **Stop (documented).** A store cannot slide on its bound. | `W/slide/small/s1_two_stores_no_legs.scn` (2 stores, 3 plain flows, one `inflow.capacity`). Upper bound: `s2_mirror_upper.scn`. With `priority`: `s3_two_stores_no_legs_priority.scn`. | At 0 h: "queue.stock: local sharing has no rates that hold just after the moment: held at its lower bound, its sharing moves it off, and free, back past it; the rates switch back and forth at its bound". Held, the net rate is +0.5 L/h; free, it is -0.333 L/h. | Lines; Sparse (`W/slide/methods/m1_s1_sparse.scn`). A declared solver that names some of the rates (`m3`, `m5`): "queue.stock: the solver sink.share has no answer that holds just after the moment: ...". A solver that names all three rates runs (`m4`: from_queue 1, rival 1). Component cannot hold the pattern: it needs a shared endpoint. | `NotCovered`, same text: it has the same rule. Patched engine and patched reference both run s1 (fill 1, from_queue 1, rival 1, stock 0) and agree. |
| 5 | **Stop (documented as a symptom of row 4; it is not).** "Incompatible crossing levels". | `W/big/d2_two_stores_1e8.scn` (2 stores, 1 flow with 2 legs, constant rates, a tank of 1e8 L) | At 3.3333332555555573 h: "incompatible crossing levels of tank.water at 3.33333 h: tank.water targets 0 from 2.1111098899999999e-09. the placement at 3.33333 h would split the served fraction of tank.drain". 1e7 L runs. 1e9 L: gap 2.2e-08. With `scale 1000000000 L` it runs. With dyadic numbers it runs. With a plain flow in place of the legs it runs. | Lines, from 1e8. Sparse: `W/crossing/lv_tank_x100.scn` (5 stores, a tank of 300 L, rates that move), stop at 181.17178575101565 h, gap -3.46e-09; `scale 300 L` runs. | Ran d2: it has an answer and the engine stops. `NotCovered` on lv_tank. Patch: no change. |
| 6 | **Stop.** Component refuses a store that rests on a bound. | `W/extra/f8_tank_linear_clock.scn` (2 stores, 3 flows, no capacities) | At 3 h: "tank.water: rests on a bound between a flow in and a flow out whose rates move, where local sharing could raise a flow above its request; give the flows of this store capacities at their requests". The advice fails with the idiom of the spec, `capacity = formula(this.use.request)` (`W/stress/full/f4d_component_use_capacity_formula_of_request.scn`). The same formula text or a literal works (`f4b`, `f4c`). | Component only. Lines (`f1`) and Sparse (`f3`) answer use = 3 L/h. | Ran: water 10 L, fill 3, use 3. The engine stops where the reference answers. |
| 7 | **Stop (documented).** "Integration made no progress. chattering: ...". | None. Prototype only: `W/chatter/strongest.py 3 1 20` (uplift 3, danger 1), 14 to 19 s. 742 small scan runs never reach it. | Stop at 9680.59183361944 h (year 1.105), text as in the sweep file. | Sparse (the text exists only at `sparse.py:1715`) | Not run on the prototype. Patch: identical stop. |
| 8 | **Stop, by design.** Chattering at a rate that switches on a level. | `W/stress/x04_thermostat.scn` (1 store, 2 flows) | "The run stops at t = 2 h: chattering: the rates switch back and forth at room.heat; neither side of it holds". Also a reorder point (`y04`, 5 h), an outflow turned off when empty (`x05`, 2 h), a route at fixed speed (`x08`, 1.33333 h). | Component (`x04`, `x05`, `y04`); Sparse (`y01`, `x08`) | `NotCovered`: "the rates switch back and forth: the answer of the flows room.heater, room.loss moves a store back across a switch of its settings". Hysteresis by two events runs and agrees (`y02`). |
| 9 | **Odd answer (documented).** Fair sharing equalizes across a tier. | `W/fair/fair1_tier.scn` (3 stores, 4 flows) | `pool.rival.actual_rate` = 0.0909, `line.make.served_fraction` = 0.9091, `line.ship.actual_rate` = 0.9091. The local reading of the spec gives 0.5, 0.5, 0.5. The pool's split jumps from 50/50 to 9/91 when `line.made` empties (controls `fair3`, `fair4`, `fair5` give 0.5). | Lines; Sparse the same (`W/extra/fair6_tier_sparse.scn`) | Agrees with the engine (6e-17): both sides have the same rule. |
| 10 | **Stop (documented text).** A ring of empty stores. | `W/stress/x11_ring_empty.scn` (2 stores, 4 flows) | At 0 h: "a ring of stores at their lower bound passes supply around: a.water -> b.water -> a.water; local sharing settles in the direction of supply and has no answer here". | The settle rule, before any method | `NotCovered`, same rule |
| 11 | **Odd answer, by design.** A flow carries more than its request at a bound. | `W/stress/full/f1_lines_full_tank.scn` (1 store, 2 flows) | After the tank is full, `use.actual_rate` = 3 L/h with a request of 1 L/h. In `W/stress/x09_both_bounds.scn` the reference gives use = 3 L/h at a request of 0. | Lines, Sparse, Component where it does not stop | Agrees |
| 12 | **Odd answer, by design.** A quantity under 1e-9 of its unit does not move. | `W/small/t1_5em10.scn` (a tank of 5e-10 L, an outflow that asks 1e-10 L/h) | The tank never drains: `use.actual_rate` = 0. 5e-9 L drains. | Family | Agrees |
| 13 | A trigger that is only touched fires early. | `W/stress/x10_tangent_trigger.scn` | Fires at 4.999999536406998 h, before the touch at 5 h, marked as a near-tie. | Component | Agrees to 1.1e-13 |
| 14 | **Stop.** A trigger on a product of moving values. | `W/missed/t1_trigger_on_hump.scn` | At 0 h: "the first contact of shop.hump >= 0.5 cannot be certified: ...". A rate branch on the same expression is accepted and can be missed (row 1). | Family, Sparse | `NotCovered` |
| 15 | A stock under its lower bound by roundoff. | `W/fair/fair1_tier_long.scn` | `pool.stock` = -3.3e-15 at 23000 h, for a store declared `in [0 L,]`. | Lines; Sparse -1.9e-16 at 2 h | 0.0 |

## 3. TOP FINDINGS, ranked by impact

**1. The sparse integrator never applies the step cap, so it skips rate branches without a trace.** Category E. VERIFIED.
- Evidence: `napkin/engine/timeline/sparse.py:1663-1672` builds Radau with no `max_step`, and the name `max_step` does not occur in that file. `napkin/engine/continuous/integrate.py:218-230` (`crossing_time`) compares a switch only at the two ends of a step. `napkin/engine/continuous/rate_guard.py:1` covers "an explicit-time input" only. Component applies the cap (`integrate.py:533`), and so does MovingDeclared (`declared.py:1841`). `docs/engine/methods.md:267-279` and `docs/language/numerics.md:269-273` promise the cap for every numerical method.
- Why it matters: it breaks the first design priority, "never a silently different answer". The method follows structure: a second inflow or a non-binding capacity moves a set from Component to Sparse and changes the answer from 4 to 0.
- Change: give Sparse the `Limit` that Component has, or test each switch function at the stage points of a step. Guard with the three models of row 1.

**2. A stock that settles on its goal stops the run.** Category E. VERIFIED for the trial-state cause; SUSPECTED for the departure logic.
- Evidence: `napkin/engine/continuous/fields.py:214-226` raises "Negative flow rates" for any negative request that has no branch, also when `trial` is true. `napkin/engine/timeline/lines.py:449-452` does the same for Sparse. The Radau trial stage that raises is 1.7e-9 past the goal, inside the tolerance; the true solution never reaches the goal. For the guarded form, `integrate.py:1121-1163` (`consistent_departure`) finds no side that holds; the trace shows a placement 2e-15 from the goal just before.
- Why it matters: first-order goal seeking and logistic growth are the first models anyone writes. On Component the failure is reported "at 0 h".
- Change: never raise from a trial evaluation. Test accepted states with the comparison band. Accept rest on a switch when neither side moves away from it. Report the time of the evaluation.

**3. "Incompatible crossing levels" has its own cause.** Category B. VERIFIED.
- Evidence: `napkin/engine/timeline/stocks.py:372` takes the band from `run.comparison_band`, which at a bound of zero is 1e-9 times the declared scale, or 1e-9 with none (`run.py:463-476`). A residual that must land on a leg of a flow with legs is refused (`stocks.py:554`), and outside the band the run stops (`stocks.py:387-395`). In `d2` the residual is 2e-17 of the amount moved. On the patched engine `d2`, `lv_tank_x100` and the prototype's central 20-year run (stop at 89917.01889766354 h) stop identically.
- Why it matters: `docs/known-issues.md:15` calls it a symptom of the sliding bound and names the patch as the fix. 7 of the 16 stopped sweep runs are this one.
- Change: take the band from the size the engine already derives (`Run.sizes_of`, `run.py:507`) or from the amount moved. Spread the residual over the legs in proportion. Name `scale` in the message.

**4. Sliding bound: smaller than documented; the patch is still good; the solver path is left out.** Category B. VERIFIED.
- Evidence: `napkin/engine/departure.py:45-73` raises. The bound flag also sets the claim level (`network.py:234`, `:268`, `:303`), so held and free order the claims differently. No legs are needed. The stop needs three things together: the queue on its bound, a shared endpoint that binds, and a rival that is served ahead of the queue's outflow only while the queue is held (19 variants in `W/slide/variants`, table A).
- Patch: it applies with no fuzz. 15 commits since 0c79831, none touches `napkin/` or `tests/`. Its test passes in the copy. `W/slide/queue5.scn` then runs with `exec.served_fraction` = 0.6097560975609757.
- Change: merge the patch, extend it to `declared.py`, and correct the description in `docs/known-issues.md`.

**5. "Integration made no progress. chattering" is one tangential release, not chattering.** Category B. VERIFIED on the prototype.
- Evidence: 114 steps, 4 with events, steps of 135 h. One switch at 9680.59183361944 h releases `delegation.level`, on its bound of 1.0, with a net rate of +3.8e-20. The next step reuses the old length (`sparse.py:1668`). Its dense cubic dips one ulp under the bound. `napkin/engine/continuous/dense.py:242-292` detects crossings exactly and returns the start of the step, and `sparse.py:1714-1715` raises. `sparse.py:1483-1498` appends the chattering text and its list of 25 flows whenever the model has any condition.
- With `confidence_bar` at 0.7000001, 0.69 or 0.71 instead of 0.7 the run passes. A driver-only skip of that one event lets the run reach year 12.4.
- Change: ignore an outward crossing at the start of a step while the excursion is inside the band. Say "chattering" only when a reversal was seen.

**6. Component holds a second allocation rule and stops where it differs.** Category A. VERIFIED.
- Evidence: `napkin/engine/timeline/component.py:15-19` ("cuts a flow at a bound ... Where that can be, the run stops"), `component.py:237-255`, `napkin/engine/allocation.py:195-237`. `napkin/engine/timeline/plan.py:2745-2754` (`rigid`) compares request and capacity as syntax trees (`request.node == capacity.node`), so the idiom of `docs/language/flows-and-solvers.md:126` does not count.
- Change: send such sets to Sparse, or compare by value.

**7. 16 of the 104 committed sweep runs stop.** Category B. VERIFIED. 8 "no rates that hold", 7 "incompatible crossing levels", 1 "no progress" (table B). The central 20-year run is one of them (reproduced, 214 s).

**8. Fair sharing: the engine and the reference agree, and the spec text describes neither.** Category B. VERIFIED. `docs/language/flows-and-solvers.md:370-373` says that nothing makes service equal across endpoints.

**9. Failure messages mislead.** Category E. VERIFIED.
- A failure time of "0 h" for a stop at 217 h (row 2).
- Times printed with six digits: "89917 h" is 89917.0189 h (`stocks.py:393`).
- Two "chattering:" clauses in one message (`x08`, `y01`).
- Three texts for one rule (`fields.py:226`, `family.py:279`, `lines.py:452`).
- The engine says "its answer moves it off" where the reference says "its sharing moves it off" (`m3`).

## 4. DEAD CODE / BACK-COMPAT TABLE

| Symbol | path:line | Evidence of non-use | Who still references it | Safe to delete? |
| --- | --- | --- | --- | --- |
| `SundialsBdf`, `_CvodeRun` | `napkin/engine/solvers.py:243-372` | `import sundials4py` fails in `.venv`, so this path cannot run here | `solvers.py:372` only; `docs/design/README.md:157` calls it optional | For the solver reviewer to decide. SUSPECTED. |

I found nothing else of this kind: my area is behaviour, not source.

## 5. CROSS-CUTTING OBSERVATIONS

- One pattern is behind rows 2, 3, 5 and 7: an exact test (the sign of a request, a level against a bound, a ledger residual) on a number that is only as precise as the integrator's tolerance, sometimes at a trial state. The comparison band exists, but these tests do not use it or use it with the wrong size.
- The default scale of 1 fails in both directions with no warning: 1e8 stops (row 5) and 5e-10 does not move (row 12).
- The method follows structure, and the methods differ in what they detect (row 1), what they refuse (row 6) and how they word a failure (finding 9).
- The reference interpreter cannot check feedback. 44 of its 107 `NotCovered` answers are "a request that reads a store while that store moves in a feedback loop", and 19 are "a level that is a polynomial of degree three or more in time". It carries the same settle rule as the engine, so its agreement in rows 4, 9 and 10 is not independent evidence. One oddity: `W/big/c3_1e9_fill.scn` gives `NotCovered` "no rates that hold" while its neighbours c1, c2 and c4 run (cause SUSPECTED: roundoff).
- Speed: the central prototype run took 214 s unpatched and 344 s patched on the loaded machine.

## 6. NOT COVERED

- No small model for "Integration made no progress" (742 scan runs).
- Why `consistent_departure` finds no side in row 3: not traced through the code.
- MovingDeclared: one model only. Family: only where a model happened to use it.
- The other 14 stopped sweep cells: not rerun. Only the strongest and the central run were.
- The prototype on the reference interpreter: not run.
- Nothing is still running in the background.

## Table A. Sliding bound: which ingredient is needed (unpatched engine; all run when patched)

| Variant of `W/slide/queue5.scn` (the five-store model of the patch) | Outcome |
| --- | --- |
| base (`v00`), three stores only (`v12`), `assess` as a plain flow (`v02`), `priority(prep.burn, exec.burn)` (`v13`) | stop at 0 h |
| the queue starts with 0.01 L (`v05`) | stop at 0.676667 h, when it empties |
| no `assess` flow (`v01`), shelf holds 1 L (`v03`), shelf unbounded (`v04`), `awaiting` stocked or unbounded (`v06`, `v07`), production without capacity (`v08`), burns not tied by legs (`v09`), one burn only (`v10`, `v11`), `priority(exec.burn, prep.burn)` (`v14`), `v15` to `v18` | runs, equal to the reference |
| patched `queue5`: `exec.served_fraction` 0.6097560975609757, `prep` 0.12195121951219517, `assess` 0.07317, takes 0.0365854 L/h | runs, equal to the patched reference (4.7e-16) |

## Table B. The committed sweep files of the prototype (104 runs, 16 stopped)

| File | Runs | Stopped | Which |
| --- | ---: | ---: | --- |
| `sweep-fine-danger.csv` | 8 | 4 | 2 no rates that hold, 2 crossing levels |
| `sweep-smooth-adjust.csv` | 4 | 2 | 1 and 1 |
| `sweep-smooth-base.csv` | 4 | 2 | 1 and 1 |
| `sweep-smooth-respond.csv` | 4 | 1 | crossing levels |
| `sweep-smooth-smoothing.csv` | 4 | 1 | no rates that hold |
| `sweep-threshold.csv` | 20 | 3 | no rates that hold |
| `sweep-uplift-bar08.csv` | 15 | 1 | crossing levels |
| `sweep-uplift.csv` | 15 | 2 | crossing levels (uplift 1, danger 1); no progress (uplift 3, danger 1) |
| five other files | 30 | 0 | |

Tabulated by `W/tab_csv.py`. All 8 "no rates that hold" name `cna_ready.operations`. The 7 "crossing levels" name `effects.on_shelf` (5) and `cna_accessed.operations` (2), with gaps from 1.0e-09 to 3.9e-08.

## Table C. The smallest models, in full

Row 1, `W/extra/p7_pulse_two_inflows.scn` (horizon 24 h):

```
shop:
    clock: L = 0 L
    sold: L = 0 L
    demand = formula(max(0, 1 - (this.clock - 6 L) * (this.clock - 6 L) / (9 L * 1 L)))
    flow tick: SOURCE -> this.clock
        request = 1 L/h
    flow sell: SOURCE -> this.sold
        request = formula(1 L/h * this.demand)
    flow gift: SOURCE -> this.sold
        request = 0.5 L/h
```

Rows 2 and 3, `W/goal2/h2_grow_only_plain.scn` and `h1_grow_only_max.scn` (horizon 2000 h):

```
tank:
    level: L = 0 L in [0 L,]
    flow grow: SOURCE -> this.level
        request = formula((2 L - this.level) / (10 h))            # row 2
        request = formula(max(0 L, 2 L - this.level) / (10 h))    # row 3, in its place
```

Row 2, `W/goal2/j1_logistic_component.scn` (horizon 2000 h):

```
pop:
    x: L = 0.1 L in [0 L,]
    flow grow: SOURCE -> this.x
        request = formula(this.x * (10 L - this.x) / (10 L) / (5 h))
```

Row 4, `W/slide/small/s1_two_stores_no_legs.scn` (horizon 2 h):

```
queue:
    stock: L = 0 L in [0 L,]
    flow fill: SOURCE -> this.stock
        request = 1 L/h
        capacity = 1 L/h

sink:
    stock: L = 0 L
        inflow.capacity = 2 L/h
    flow from_queue: queue.stock -> this.stock
        request = 3 L/h
    flow rival: SOURCE -> this.stock
        request = 1.5 L/h
```

Row 5, `W/big/d2_two_stores_1e8.scn` (horizon 10 h):

```
tank:
    water: L = 100000000 L in [0 L,]
    hours: L = 0 L
    flow drain:
        flow c: this.water -> SINK
            request = 30000000.7 L/h
        flow d: SOURCE -> this.hours
            request = 1 L/h
```

Row 6, `W/extra/f8_tank_linear_clock.scn` (horizon 6 h):

```
tank:
    clock: L = 0 L
    water: L = 4 L in [0 L, 10 L]
    flow tick: SOURCE -> this.clock
        request = 1 L/h
    flow fill: SOURCE -> this.water
        request = formula(3 L/h + 0 * this.clock / (1 h))
    flow use: this.water -> SINK
        request = 1 L/h
```

Row 8, `W/stress/x04_thermostat.scn` (horizon 10 h):

```
room:
    heat: L = 3 L in [0 L, 10 L]
    flow heater: SOURCE -> this.heat
        request = formula(2 L/h if this.heat < 5 L else 0 L/h)
    flow loss: this.heat -> SINK
        request = 1 L/h
```

Row 9, `W/fair/fair1_tier.scn` (horizon 2 h):

```
pool:
    stock: L = 0 L in [0 L,]
    flow supply: SOURCE -> this.stock
        request = 1 L/h
        capacity = 1 L/h
    flow rival: this.stock -> SINK
        request = 1 L/h

line:
    parts: L = 100 L in [0 L,]
    made: L = 0 L in [0 L,]
    flow make:
        flow take: this.parts -> this.made
            request = 1 L/h
        flow burn: pool.stock -> SINK
            request = 1 L/h
    flow ship: this.made -> SINK
        request = 10 L/h
```

Logs of every comparison: `W/matrix_*.log`. Prototype logs: `W/chatter/*.log`. Scans: `W/noprogress/*.log`.
