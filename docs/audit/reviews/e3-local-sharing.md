# Review e3: local sharing

This page is the report of one reviewer of the [audit of December 2026](../README.md), as the
reviewer wrote it. The engine was at commit `3cefe5f`. The page is evidence, not a page of the
documentation: it does not follow the writing style of the project. A path that starts with
`scratch/` names a working file of the audit that the repository does not hold.

Reviewer e3-local-sharing. Repository not modified (HEAD 3cefe5f). Experiments exp1 to exp8 are in scratch/work/e3-local-sharing/; no background job is still running. Paths that no shipped model reaches are reported as verification risks, not as code to delete.

## 1. AREA SUMMARY

Local sharing answers one question: which rates hold at an instant when stores on a bound, endpoint capacities and allocation rules couple the flows. `network.py` holds the network arrays, the order of the claims and `Instant`, which cuts the flows into coupled parts and solves each by one of three closed forms or by a ladder of linear programs (`selection.py`, over `highs.py`). `departure.py` decides which stores stay on a bound (`settle`). `lines.py` and `family.py` are the held-rate methods. `allocation.py` holds the test "is a store on its bound" and Component's own copy of the rule; `bounds.py` adapts `settle` for it.

| File (short name used below) | Lines | Statements | Holds |
| --- | ---: | ---: | --- |
| napkin/engine/timeline/network.py | 1297 | 731 | `Network`, claim order, `Instant` (parts, three closed forms, LP assembly, settle) |
| napkin/engine/timeline/selection.py | 780 | 470 | General solver: four ranks over HiGHS, two hand-written active-set QPs, unit scaling, snaps |
| napkin/engine/timeline/lines.py | 453 | 305 | Lines method, with its own "downstream only" path |
| napkin/engine/timeline/family.py | 435 | 293 | `Columns` evaluator (also used by Lines) and Family |
| napkin/engine/allocation.py | 502 | 294 | `StockFaces`; `Allocation` (Component's copy of the rule) |
| napkin/engine/departure.py | 98 | 51 | Release comparison and `settle` |
| napkin/engine/continuous/highs.py | 125 | 67 | HiGHS adapter |
| napkin/engine/continuous/bounds.py | 61 | 42 | Component's adapter of `settle` |
| Total | 3751 | 2253 | |

Other files cited by short name:

| Short name | Absolute path |
| --- | --- |
| declared.py, component.py, plan.py, sparse.py | napkin/engine/timeline/ (same names) |
| fair.py | napkin/engine/solve/fair.py |
| order.py, oracle network.py | tests/reference/order.py, tests/reference/network.py |
| test_*.py | tests/engine/ (same names) |

## 2. TOP FINDINGS

### F1. One (level, layer) place per claim for a whole part is the root cause of both sharing issues in known-issues.md
Category B. Mechanism and experiments VERIFIED; that the silent answers contradict the spec is my reading, SUSPECTED until the owner rules.

Evidence in network.py: `claim_level` takes the maximum over a claim's connections (273-274); depth passes from store to store (235-246), blind to a flow with legs being decided at its deepest leg (986-988: "the depths that order the groups follow connections, not flows"); `_general` puts every claim of one place into one max-min tier across the part (1261-1264). Two failure modes follow (table TE).

- (a) A claim that meets two endpoints is demoted at the shallower one: M1 stops by name; M2 and M3 run, with answers that differ from sharing endpoint by endpoint.
- (b) A consumer shares a tier with its own supplier. In QUEUE, releasing the queue drops the next store's depth from 2 to 1; assess joins the tier of prep and exec, and max-min cuts prep from 0.556 to 0.074 to lift assess from 0.067 to 0.074. The queue's net turns negative: "no rates hold".

The spec says "Each endpoint decides with the values that it reads ... Nothing makes service equal across endpoints unless a solver does it" (docs/language/flows-and-solvers.md:372-373). Under that reading the held answer of QUEUE is the answer: the queue leaves its bound and nothing slides. docs/scoping/sliding-bound.md:69-73 treats the two issues as separate; they are one. The oracle encodes the same tiers (oracle network.py `_supply_depths`; order.py:274-335), so the 258 verify cases cannot see any of this.

Why it matters: silently different answers, against the owner's first priority, and the stop of issue 1. Recommendation: rule on issue 3 first, then replace levels per claim by groups per endpoint (F2).

### F2. `settle` guesses the claim order, not a complementarity; the patch adds a third flag state
Category B, F. VERIFIED.

The store's row is already an inequality inside every solve (network.py:1205-1208, `rows.at_least(net_in, 0.0)`), so each solve already decides whether the row binds or the store leaves. The flag does four more things: part membership (713-716), depths (327-328), zeroed capacities (216-227) and recognition of the closed forms (999, 1018, 1024). `settle` (departure.py:45-73) clears flags, solves again, and stops when a released store moves back. "Held" and "free" are two different programs, so no answer need exist. The code says so: the loop "matters where a claim's level reads the bound" (declared.py:1007), and for closed forms a release "would not change" the rates (lines.py:246-248).

The patch (applied cleanly to a scratch copy of HEAD) threads a `sliding` mask through `Instant`, Lines, Sparse and the oracle, changes the return shape of `settle`, makes the closed forms give up where a store slides, and leaves Component and the declared solvers stopping as before. On QUEUE, preparation gets about a fifth of its share at its own endpoint so that another endpoint gains 10%. It repairs M1 and leaves M2 and M3 as they are. It is one more special case, and it makes F1(b) the answer of record.

A principled formulation: every store on a bound always contributes its inequality row; "binds or leaves" is an output. The constraining rows are groups (the outflow of an empty store, the inflow of a full store, a capped endpoint), taken in dependency order; groups joined by a shared claim or a cycle are merged (Tarjan is already at network.py:413-473). A single group is the existing `water` (182-198); a merged group is a joint fixed point, each claim at the least fraction that its endpoints give it. Rates then do not depend on flags, and `settle` is one sign test (table T0). Open point: a merged group with an internal supplier needs a defined rule or a named stop (plain max-min still trades across endpoints there). Answers change in coupled cases; the oracle must change in step.

### F3. Eight implementations of one rule in the engine, chosen by matching structure
Category A. VERIFIED. See table T1. They are tested to agree, not derived from one definition: tests make `Instant._groups` return None and compare with `approx(rel=1e-8, abs=1e-9)` (test_closed_form_legs.py:90-109). F7 and F8 are two measured disagreements. The closed form of groups orders by store, not by claim (network.py:1054): it already is the per-endpoint algorithm, and its bail-outs include the cases where the tier programs would answer differently.

### F4. The general path costs two thirds of a real run on parts of two unknowns, and synthetic tests alone check much of it
Category A, E. VERIFIED (cyber prototype, 5-year median run, instrumented).

17,211 calls of `selection.select`, each with 2 unknowns and 2 claims: 92 s of the run's 139 s (a busy machine; the share is approximate). 85,835 HiGHS programs, none larger than 3 by 3, each on a new solver instance with presolve on (highs.py:28, 104). The only reason these parts miss the closed form is "two legs of one flow in groups" (network.py:1043-1044). docs/design/measurements.md:343 reports 77,548 calls falling to 0; that holds for its sampled run only.

The verification risk: in the coordinator's eight real-model coverage runs, 196 of the 470 statements of selection.py never run (`_prefer`, `_dual`, `_loosened`, `_least_room`, positive parts), and `_general` meets no route, aggregate request or preference. Only synthetic tests reach these paths of the language. The 13,509 automatic tests never run the retry of `_program` (selection.py:173-186) or any message of `_failed`.

Recommendation: give a flow in two groups a group form (a fixed point in two unknowns); add cases compared with the oracle for the paths above.

### F5. Most tolerances serve one solver's absolute tolerances, and they make the answer depend on the path
Category A. VERIFIED. See table T2. In selection.py: `_units` (601-627), `_check` (230-252), the 1e-9 claim cutoff, `_least_room` with `ROOM` and `HALVINGS` (129-157), `_loosened` (325-353), the snaps with `_kept` and `_exact` (708-780). In network.py: the uncertainty chain `measure`, `rate_errors`, `uncertain`, `face_rate` (938-949, 1266-1280). The closed forms work in ratios and need none of it (F8). The language sets no limit on the size of a part, so an exact method can only be a fast path for small parts (the oracle has one: order.py:222-250). The durable repair is fewer programs (the groups of F2 are ratio arithmetic at any size) and, for the rest, one general solver with one precision contract (F6).

### F6. Three implementations of the same lexicographic order
Category A. VERIFIED. `selection._share` holds a level by an equality (selection.py:319) and then repairs the infeasibility that this causes (`_least_room`). fair.py:20-22 holds it by a lower bound, "never an equality", for that very reason. The oracle's `_maxmin` is the third, also over HiGHS. Rank 4 exists twice (`_primal` and `_dual` here; napkin/engine/solve/distance.py). `Former.problem` (declared.py:259-422) already gives the local claims of unnamed flows to the solve library. What stops reuse: the ruling of change 2 ("serves only the declared solvers", already breached by the import at selection.py:77); precision (the library answers to 1e-7 and `declared.polished` repairs it, while a departure compares at 1e-12); and the fixed cost of a library built for 30,000 places. Recommendation: one library for the order, with one way to hold a level and one precision contract.

### F7. Component's copy refuses a model that Sparse answers
Category E. VERIFIED. `Allocation` only cuts requests; `Held.bound_allocation` stops with "... where local sharing could raise a flow above its request; give the flows of this store capacities at their requests" (component.py:242-253). A chain of three directed flows planned as `component` fails at t=0; forced to `sparse`, it runs. The outcome follows the planner's choice of method (plan.py:3017-3024), not the model's meaning; test_clock_moments.py:66-68 calls it "no answer".

### F8. Closed form and programs differ on one network
Category E. VERIFIED. A store at its lower bound with outflows of 1 and 1e-13 L/h: `_grouped` gives the small one 9.99e-14 (its fair share); `_general`, forced, gives 0.0. The test accepts both (test_published_answers.py:255-256: `0 <= found <= small`, `abs=1e-9`). Which answer a model gets depends on which form its structure matches.

### F9. Dead and test-only code
Category D. See table T3. These files hold no backward-compatibility shim other than `highs.bounded`.

### F10. highs.py depends on a private SciPy module
Category E. VERIFIED. `from scipy.optimize._highspy import _core` (highs.py:22). Every status that is not optimal goes to `linprog` (107-109), so each infeasible probe is solved twice.

### TE. Experiments (rates as served fractions or L/h; engine and oracle agree in each)

| Model | Engine today | Endpoint by endpoint | With the patch |
| --- | --- | --- | --- |
| M1: flows a and b share an empty shelf; b also draws on a queue two levels deep | Held a=1, b=0; free a=b=0.5; stops by name | a=0.7, b=0.3; the queue stays on its bound | 0.7, 0.3 |
| M2: M1 with a second outflow c of the queue | 1, 0, 0.3; no failure | 0.85, 0.15, 0.15 | Unchanged |
| M3: directed flows only; f1 and f2 share an outflow capacity; f2 and k fill a full store | f1=1, f2=0, k=1; no failure | 5/6, 1/6, 5/6 | Unchanged |
| QUEUE (the patch's test): prep and exec share an empty shelf, a queue lies between them, assess follows | Held 0.556, 0.556, 0.067 (queue net +0.133); free 0.074, 0.616, 0.074 (net -0.015); stops by name | 0.556, 0.556, 0.067; the queue fills, nothing slides | 0.122, 0.610, 0.073; the queue "slides" |

### T0. What a flag-independent rule replaces (F2)

| Replaced | Where | About |
| --- | --- | --- |
| Levels: `supply_depths`, `room_depths`, `claim_level`, `_depths` | network.py:235-276, 476-512 | 80 lines |
| Four of the seven bail-outs of `_groups` (a full store, a flow in two groups, two legs in groups, a leg that supplies an empty store) | network.py:1019, 1038, 1044, 1049 | Part of 90 lines |
| `Lines._downstream` and the flags `closed`, `selected`, `stale` | lines.py:89-102, 295-347 | 60 lines |
| The re-solve loops | network.py:879-908; sparse.py:1253-1267 | 45 lines |
| The `sliding` prototype | docs/scoping/sliding-bound.patch | 60 lines not merged |
| Guards of the change | test_bound_release.py, test_closed_form_legs.py, test_closed_form_short.py, test_port_bound_sharing.py, tools.verify | - |

### T1. Implementations of "the rates that hold at an instant"

| # | Implementation | Where | Covers | Chosen by |
| --- | --- | --- | --- | --- |
| 1 | `Family._start` | family.py:291-301 | One directed flow, fixed rate | Planner (plan.py:3016) |
| 2 | `Instant.alone` | network.py:774-801 | A flow that nothing couples | `values`, `_prepare` (961-967) |
| 3 | `paired_rates`, `_paired` | network.py:131-140, 1074-1081; recognised again at declared.py:2202-2240 and component.py:495-538 | One inlet and one outlet of a store on a bound | Pattern match in `_groups` (997-1014) |
| 4 | `_grouped`, `_fill`, `water` | network.py:1083-1145, 182-198 | Groups in supply order | `_groups` gives a plan |
| 5 | `Lines._downstream`, `Instant.fill` | lines.py:306-347 | Rigid directed sets, downstream groups only | Flags `closed`, `selected`, `stale` (lines.py:295) |
| 6 | `_general`, `selection.select` | network.py:1147-1297; selection.py; highs.py | Everything else | Fall-through, by string and `getattr` (969-971) |
| 7 | `Allocation`, `Held`, `_pair` | allocation.py:137-502; component.py:230-255, 495-538 | Component; cuts only | Planner (plan.py:3017-3024) |
| 8 | `Former.problem` and the solve library | declared.py:259-422; napkin/engine/solve/ | Unnamed flows of a declared set | Planner |
| 9 | Oracle | oracle network.py, order.py | All | Tests |

With one canonical implementation no language feature goes: 2, 3, 4 and 5 become one group solver; 1 stays as a four-line fast path; 6 stays for what groups cannot express (routes, aggregate requests, preferences), best as one library with 8 (F6); 7 becomes an adapter of about 60 lines, and its named refusal goes.

### T2. Numeric constants

| Constant | Where | Value | Purpose | Only because of HiGHS? |
| --- | --- | --- | --- | --- |
| `FACTOR`, `EXACT_FACTOR` | departure.py:11-12 | 1e-12 | Release band, relative to traffic | No |
| `SUM_ERROR` (= `selection.ROUNDOFF`) | departure.py:13; literal copies at allocation.py:225, 430 | 32 eps | Roundoff of a sum | No |
| unnamed | network.py:941; sparse.py:956 | 1e-7 | Window where the measured error of the programs is read | Yes |
| `TINY` | network.py:110; derived again at selection.py:565, 616 | 2.2e-308 | Smallest claim | No |
| cache limits | network.py:609, 841 | 64 | Clear all plans | No |
| `TIGHT` | selection.py:80 | 1e-9 | A claim rises only by more than this | Yes |
| `FEASIBLE` | selection.py:81 | 1e-9 | Row tolerance; becomes the uncertainty of each rate | Yes |
| `BREAKS`, `NOISE`, `STEPS` | selection.py:82-84 | 1e-12, 1e-2, 50 | Rank-4 active-set QP | No (the QP's own) |
| `ROOM`, `HALVINGS` | selection.py:85-86 | 1024, 40 | Bisection on HiGHS's tolerance | Yes |
| unnamed | selection.py:290, 437, 448, 450, 457, 476, 500, 511, 533, 538, 712, 715 | 1e-12, 1e-13, 1e-15, 1e-20, 1e-300 | Rank tests, pivots, snaps | Mixed |
| `FEASIBILITY` | highs.py:35 | 1e-7 | HiGHS primal tolerance | Yes |
| `TOLERANCE` | highs.py:37 | 3.2e-4 | linprog's check of a result | Yes |
| `LARGEST`, `SMALLEST`, `BOUNDLESS` | highs.py:41-42 | 1e15, 1e-9, 1e20 | HiGHS's coefficient range: `_units`, `_check`, claim cutoff | Yes |
| unnamed | allocation.py:218, 350; component.py:242 | 1e-14, 1e-300, 1e-12 | Component's copy | No |

Sizes observed: 3 by 3 at most in the cyber prototype; 7 by 5 in QUEUE (4 unknowns, 8 or 9 programs for each solve). These are shipped models only; the language sets no limit on a part.

## 3. DEAD CODE / BACK-COMPAT TABLE

| Symbol | Path:line | Evidence of non-use | Who still references it | Safe to delete? |
| --- | --- | --- | --- | --- |
| `Family.refresh` | family.py:336-342 | No caller in the repository; the only `.refresh(` call (napkin/dynamics/field.py:152) is reached for a `ComponentWay` only; not run by 13,509 tests | family.py:15; docs/engine/methods.md:134 | Yes |
| `Lines.refresh` | lines.py:273-288 | Same | None | Yes |
| `Instant.rates` | network.py:951-953 | grep of the whole repository | test_rationing.py:77 only | Yes (move to the test) |
| `carries is None` branches; `carries=None` defaults | network.py:232, 331, 584-585, 598-599, 608; 235, 249, 579, 595 | Every caller passes an array; 585 and 599 not run by any test | None | Yes |
| `highs.bounded` body | highs.py:45-51 | No-op with the pinned SciPy 1.18.1; 49-50 never run | highs.py:89, 97-99 | Yes, with the pin |
| `bound_key=None` default of `Allocation.allocated` | allocation.py:154-155 | The one caller passes it (napkin/engine/continuous/fields.py:230); 155 never run | None | Yes |
| Raise in `Allocation.check_policies` | allocation.py:250-251 | The planner gives Component at most one flow per side of a store; never run; its text is in no test | None | SUSPECTED unreachable |
| Failure messages no automatic test produces | allocation.py:219, 413; selection.py:255-263, 321, 467, 557, 707; lines.py:143-149 | Coverage of 13,509 tests | Docstrings of two test files quote some of the texts | No: a verification gap; add tests |
| Hard equality rows of `select`; defaults `own_scales`, `measure` | selection.py:630 | The one production caller builds no hard equality (network.py has no call of `equal_to`) and passes both arguments (1283-1292) | test_published_answers.py:271, 288; test_full_local_claims.py:21, 48 | Not a language feature; settle it with the merge of F6 |
| Solver-only code in network.py | network.py:341-410, 413-473 | Local sharing returns at 339-340 | declared.py | Move, do not delete |
| Stale reference `fields.Field._linear_program` | highs.py:1; test_highs.py:20 | No such function; the caller is allocation.py:411 | - | Fix the text |

Vulture over the whole repository flags only false positives in these files (attributes of HiGHS objects; `_paired` and `_general`, reached through `getattr`).

## 4. CROSS-CUTTING OBSERVATIONS

- The oracle is not independent of the engine's general path: same tiers, same algorithm program by program, same solver through `linprog` (order.py:11, 195-204). It is independent of the closed forms only.
- `settle` has five adapters, each with its own `nets` callback: network.py:879-908, bounds.py:45-61, sparse.py:1253-1267, declared.py:1002-1052 and 1794. Rates that do not depend on flags would shrink all of them.
- The known issue "Integration can make no progress where many rates chatter" may share the cause of F1: rates that jump with a flag make the field discontinuous. SUSPECTED, not tested.
- Misfiled: `Columns` (family.py:52-213) also serves Lines; `StockFaces` sits beside Component's allocation.

## 5. NOT COVERED

- The second symptom of issue 1 ("incompatible crossing levels", napkin/engine/timeline/stocks.py:393, 554).
- sparse.py and declared.py beyond their `settle` adapters; the solve library beyond its constants and docstrings.
- No prototype of the formulation in F2. Unmeasured: its effect on the 258 verify cases, and which of them reach the paths of F4.
- The deep test tier (the retry of `_program` may run there); the room side beyond M3; the `Columns` evaluator, read but not audited.
