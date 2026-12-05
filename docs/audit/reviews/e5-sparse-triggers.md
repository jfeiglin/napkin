# Review e5: Sparse and the triggers

This page is the report of one reviewer of the [audit of December 2026](../README.md), as the
reviewer wrote it. The engine was at commit `3cefe5f`. The page is evidence, not a page of the
documentation: it does not follow the writing style of the project. A path that starts with
`scratch/` names a working file of the audit that the repository does not hold.

Reviewer e5-sparse-triggers: the Sparse method and the triggers. Every script and model named below is in
scratch/work/e5-sparse-triggers/

## 1. Area summary

`sparse.py` integrates one connected set whose rates move. The state is the levels of the set's stores. The right-hand side evaluates the settings with a private evaluator (`Vector`), shares them with `network.Instant` under per-store bound flags, and multiplies the rates by the incidence matrix. SciPy's Radau runs it one pending step at a time, with a sparsity pattern taken at the segment start (1226-1249). Bound flags and branch signs are frozen for a segment. A segment ends at the first event of a step: a store reaches or leaves a bound (`dense.bound_crossings`), a comparison changes side (`_turns`), a held equality leaves its band, or a keyed read selects another entry (`_switch`). `_decide` picks the flags (`departure.settle`) and the signs (`integrate.far_sides`) at each segment start. A step is recorded from its own four samples (`record.collocated`, no extra read) and booked from its node rates (`radau_amount`, else `checked_amount` with quadrature).

`triggers.py` reads every condition at each moment and predicts the next contact of each moving condition by walking the pieces of its operands (`_contact`: skip a far piece, let the ends decide a monotone piece, halve a piece that can turn). It also hosts the contact-grouping helpers.

| File | Lines | Largest parts |
|---|---|---|
| timeline/sparse.py | 1,963 | `Sparse` 1,425 (`__init__` 229, about 70 attributes), `Vector` 278 |
| timeline/triggers.py | 1,354 | `Triggers` 1,077 (`_contact` 121, `_next` 106) |
| timeline/way.py | 442 | `Way`, `MovingTransfers` |
| continuous/integrate.py (parts read) | 1,827 | `far_sides` 213, `crossing_time`, `consistent_departure` |
| continuous/dense.py | 351 | `_first_arrival`, `Motion` |
| departure.py | 98 | `settle` |

| Part of sparse.py | Lines | Size |
|---|---|---|
| helpers, step kinds | 89-121 | 33 |
| `Vector`, `_Environment`, `_Evaluation` (private evaluator) | 124-489 | 366 |
| `identifiable_network` | 492-536 | 45 |
| `Sparse.__init__` | 547-775 | 229 |
| keyed reads (`_selector`, `_select`, `_switch`) | 777-834 | 58 |
| field (`asked`, `_prefix`, `_asked`, `values`, `_net`, `_held`, `_side`) | 838-1004 | 167 |
| branches and start decision (`_sides`, `_turns`, `_held_root`, `_start`, `_decide`, `pattern`) | 1006-1249 | 244 |
| segments and record (`_flags`, `_record`, `commit_through`, `_count`, `_failed`) | 1253-1498 | 246 |
| way interface (`peek`, `_snapshot`, `_restore`, `_prepare_step`, `_transfer_amount`, `step`, `lookahead`, reads) | 1502-1963 | 462 |

## 2. Top findings

### F1. Sparse silently misses a condition that turns on and off inside one step (E, VERIFIED by experiment)

Model `double4.scn` (13 lines): `x = 1 + 2t - 0.1t^2` is above 10.9 L from 9 h to 11 h, and a flow asks `1 L/h if this.x > 10.9 L else 0 L/h` into `seen`.

| Run | `seen` at 19 h |
|---|---|
| Reference interpreter (moments at 9 h and 11 h) | 2.0 |
| Engine, default method (Component) | 2.0 |
| Engine, Sparse (`plan.LIMIT = 0`, as the tests force it) | 0.0, no failure, empty trace |
| Sparse with an unrelated trigger on `x` added (`double5.scn`) | 1.707 |

- With an endpoint capacity on the store (`double1.scn`) the planner picks Sparse by itself and gives 0.0. Adding `resolution 0.25 h` changes nothing (`double3.scn`).
- Mechanism: the branch is frozen in the field (sparse.py:263-274), so Radau sees a smooth problem and grows its step tenfold with no limit (logged step: 1.27 h to 12.69 h). `_turns` reads each surface at the step's two ends only (1056-1081), and `crossing_time` returns None when both ends are on the armed side (integrate.py:228-230). `max_step` appears nowhere in sparse.py. Component reads its roots every `max_step` (integrate.py:1773); MovingDeclared passes it to Radau (declared.py:1841).
- The docs say the opposite: methods.md:267-279, "At each whole cap, the engine reads the roots ... A model with such a pulse sets a `resolution` shorter than the pulse".
- `_asked`'s fallback that floors a negative "smooth continuation of max(0, x)" (865-878) patches one symptom of the same gap.
- Why it matters: the cyber prototype runs on this method with 135 h steps (x2's log). The answer depends on the method and on where unrelated moments fall, which breaks "never a silently different answer".
- Change: locate rate surfaces with the certified search that triggers already use (F5). Until then, observe `max_step` as Component does. Guard: these models as tests against the reference.

### F2. "Integration made no progress" is not chattering: four rules disagree at a tangential release (B, VERIFIED)

- The stop is raised only at sparse.py:1714-1715 (`ended and end <= self.first`). Only `dense.bound_crossings` can return the segment's start (dense.py:214, 283-284): `_turns` filters `start < at` (1084), and `_switch` and `first_outside` return later times. So the stop means that a store which the start decision left free stands exactly on a bound, and the first step's cubic goes outward.
- x2's instrumented prototype run (notes/x2-known-issues-repro.md:84-95) shows exactly this: `delegation.level` on its bound 1.0, net +3.8e-20 when held, released, then a cubic that dips 1e-15 below the bound.
- The four rules: (1) the release test is relative only, `FACTOR = 1e-12` times the traffic, with no floor (departure.py:11, 37-38); (2) the solver is accurate to `atol`, 1e-10 here; (3) the bound watch is exact to the float: `first_arrival.py` returns the step's start for a dip of 1.5e-16 and None for 5e-19; (4) an event at the start is fatal, and `_failed` appends "chattering: the rates of ... switch back and forth" from a static table of every conditioned flow (697-701, 1483-1498).
- A second way into the same stop (VERIFIED on synthetic nets, `settle_oneway.py`; not seen in a model): `settle` re-checks only the stores released in the current pass (departure.py:62-72), so interacting releases can return flags under which an earlier release moves back.
- Change, about 40 lines: do not arm the outward watch of a store released at this start until it has left by more than its tolerance (dense.py:190-217 already does so when the cubic first moves inward), or keep such a store held and let the release watch (allocation.py:100-124) free it. Make `_failed` name the store and the event. Correct known-issues.md. Guard: tests/engine/test_chattering.py, test_departure_once.py, a test from x2's state.

### F3. Mode selection is a chain of one-way heuristics, and only one kind of sliding exists (B, A; VERIFIED by reading; the fix is design-level)

- `_decide` (1162-1200) clears the branches, calls `_flags()`, then `_sides()`, then `_flags()` again "with the actual outgoing branches installed" (1199-1200). MovingDeclared uses the opposite order (declared.py:1774-1813). There is no joint fixed point and no check against the step taken.

| Case | Handling |
|---|---|
| Store on its own bound | Covered: a flag; its row becomes an inequality (network.py:1206-1208) |
| Operands equal (sign 0) | One branch's field plus a band-exit root; not a combination of the two fields |
| Attracting surface, store against a fixed limit | Detected and stopped (`far_sides` to `reversal`, integrate.py:1497-1498). The textbook tank stops at t = 0 (`chatter1.py`), with "chattering:" twice in one message |
| More than 3 disagreeing surfaces | "cannot resolve the departing comparisons" (integrate.py:1121-1163) |
| Attracting surface that is no store bound; flags and branches jointly | Not represented |
| Chatter with steps over 1e-8 h | Not caught: the stall rule needs 1,000 steps in a row each under `crossing`; the run ends in the evaluation budget |

- No sliding code exists: a search of napkin/ for "slid" or "filippov" finds nothing.
- Relation to "a store cannot slide on its bound": same owner, different mechanism. There the flag is at once a row, a claim order (`claim_order`, network.py:1262) and a capacity mode, so neither value is consistent. In F2 the flag is consistent for the sharing and the step contradicts it in the last bit. The scoping patch leaves the F2 stop unchanged (x2).
- Principled fix: one owner of the active set for all methods. Each store is free, held or sliding; each surface is on one side or held. Choose by a complementarity check on the field, verify on the first trial step, re-hold or slide on disagreement, and report chattering only when the mode sequence cycles, naming the modes. This replaces `settle`'s loop, the double `_flags()`, `reversal`, `consistent_departure`'s search, the no-progress guard and `_count`. About 400 new lines and 600 touched; high risk; guard with the reference corpus.

### F4. Three event loops repeat one contract (A, VERIFIED)

Sparse (sparse.py:1122-1203, 1464-1498, 1632-1718), Component (component.py:268-311, 580-591, `integrate.Limit`) and MovingDeclared (declared.py:1774-1937) each have their own start decision, "decide once, pay later" accounting (component.py:268-281, sparse.py:1122-1160), no-progress rule (component.py:288-289, sparse.py:1714; none in MovingDeclared), stall rule (`Limit.accepted`, `Sparse._count`; none), release location (a dense watch at held +/- atol; a rate test with `first_outside`, declared.py:1889-1926), pending shape, a dozen interface methods, and wording of chattering (`_failed`, `integrate.chattering`, `reversal_reason`). F1 exists because one loop lacks what another has. A shared base would own: decide, step, collect events, take the first, apply the progress rules, hold the pending step, commit and record. Subclasses would supply the field, the event sources and the booking. Estimate: 600 to 900 lines removed.

### F5. Eleven crossing locators with three levels of rigor (A, VERIFIED)

`integrate.crossing_time` (three searches in itself, 218-279), `first_outside`, `switch_time`, `Sparse._switch`, `Sparse._held_root`, `dense._first_arrival`, `StockFaces.contact`, `exits_of_held_comparisons`, `Triggers._bisect`, `triggers._inverse_level`, and `Triggers._exact_root` with two inline secants (triggers.py:646, 917). Bounds split the cubic at its extrema ("its endpoints alone can miss a complete excursion", dense.py:246-247). Trigger contacts are certified by motion bounds and halving (triggers.py:984-1021). Rate surfaces read two ends (F1). `_held_root` exists because a root search "lands a place or two to either side ... which side depends on the platform's arithmetic" (1091-1093). One function, "the first change of g on a step, given a bound on its motion", with the closed forms as shortcuts, would replace them and close F1.

### F6. `Sparse` is two classes, and triggers and ways know each other's insides (A, VERIFIED)

- A set with no stores runs in the same class with no solver: 17 branch sites (`if not self.stores`, `self.outputs is not None`: 597, 749, 931, 1129-1133, 1313, 1504, 1635-1648), its own recording (`fitted`, `_fit_incoming`, `_RateSample`) and its own switch search (`Triggers.switching_time`, whose single caller is sparse.py:1062).
- triggers.py:1081 and 1245 test `isinstance(instance, Family | Lines) or getattr(instance, 'lines', False)`; 1073 `hasattr(instance, 'motion')`; 773 `getattr(way, 'cap_turns', ())`.
- sparse.py:59 imports `scipy.integrate._ivp.radau.C`; 1562 and 1606-1607 copy and overwrite `vars(solver)` (as does rate_guard.py:520); 614 calls `plan._is_rate`; 750 imports `triggers._affine` inside `__init__`.
- `_snapshot` and `_restore` list 15 fields by hand (1554-1610); line 1567 needs `getattr` because `__init__` never sets `last_carried`.

### F7. Conditions are re-read and re-predicted more than needed (A, speed; reading VERIFIED, cost not measured)

- `conditions()` reads every trigger, gate and assertion in every round (336-379). `predict_all()` rebuilds every prediction at every moment (478-487, moment.py:474), although `readers` and `version` already support invalidation by name (489-510), which only internal events use (run.py:1186).
- `_next` runs `_contact` twice when the first search finds nothing (655-660). In band mode each piece end reads both sides (945-950, 991-994), so "a far piece costs no read" holds only for the difference.
- `_held_root` costs two whole-network evaluations per step with an armed store-against-threshold surface (1102-1104). `_prefix` solves the network once per earlier level per evaluation (847-856).
- `_turns` swallows any failure of a switch search: `except (ExpressionError, TypeError, ValueError, ArithmeticError, LookupError): continue` (1082-1083). A silent miss is SUSPECTED.

### F8 to F10. Smaller findings

| Finding | Evidence | Change | Status |
|---|---|---|---|
| F8 (A). Contact grouping costs about 150 lines here and more elsewhere | `separate_contacts` (789-798), `arrival_at` (800-821), `landed`, `anchor` (830-887), `_continued_root` (762-787), `_inverse_level` (1261-1288); plus way.py:362-385, contacts.py (86 lines), `Sparse.lookahead` (1784-1805), `Ways.coalesced_clock` (ways.py:192-222) and most of `Run.next_moment` (run.py:1116-1247). `anchor` answers "may this contact join the moment at t" and, given levels, solves for the store value that puts the comparison exactly on its threshold | All of it serves exact placement of several contacts inside one 1e-8 h band (change 27). Placing within the comparison band would remove `anchor`'s inverse solve, `_held_root` and `lookahead` | VERIFIED |
| F9 (speed). Caches | `Network.plans` is keyed by `Instant._structure()`, which includes float tests such as `capacity <= asked.request`, and is cleared whole above 64 entries (network.py:841-842, 859-877). `Vector.choose` drops every schedule (269); `_asked` empties and rebuilds them inside the field (865-878). The Jacobian pattern comes from the coupling at the segment's start state. Compiled formulas are safe: `evaluation.function` is an LRU by node | Evict the oldest entry instead of clearing all; measure before doing more | fragility SUSPECTED |
| F10 (D). Tests hold the internals in place | Stubs of `Sparse.field` (test_sparse_prefix.py:143), `_prepare_step` (:294), `_start` (test_departure_once.py:57), `lookahead` (test_switch_segments.py:722), `retire` (test_solver_guard.py:114), `sparse.Radau` (test_switch_segments.py:652, 689; test_chattering.py:108). Commit 7749a47 copied a new internal argument into such a stub. The stall rule is reached only with `STALLED_STEPS` set to 3 and forced short steps (test_chattering.py:98-108) | Rewrite as behaviour tests before F4 | VERIFIED |

## 3. Dead code and back-compat table

| Symbol | Path:line | Evidence of non-use | Still referenced by | Safe to delete? |
|---|---|---|---|---|
| `Vector.derived` | sparse.py:207-209 | no `.derived(` anywhere in the repo | nothing | yes |
| `Sparse.breaks` | sparse.py:1952-1954 | identical to `Way.breaks` (way.py:178-181) | callers of the base method | yes |
| `Sparse._on_contacts` | sparse.py:1835-1837 | one caller (1846) | sparse.py | inline |
| store branch `fitted(states, ...)` in `_record` | sparse.py:1308-1309 | the capture always has a start (1673-1675), so samples exist | nothing | yes |
| `if self.capture is not None` | sparse.py:1695 | always true with a solver | nothing | yes |
| `kept_stores`, `kept_flows` | sparse.py:694-695 and 19 uses | always the full range | tests/engine/test_stock_step_observation.py:238, 240 | yes, with that test |
| `Triggers.holds(band=)` and the band-off branches | triggers.py:189, 239-240, 243 | no caller passes `band`; `_truth` gets True at 191 and 358 | nothing | yes |
| `hasattr(way, 'breaks')` | triggers.py:902 | every `Way` has it | nothing | yes |
| `switches` in the Sparse checkpoint | saved.py:648, 1035 | `__init__` rebuilds it (697-701) and nothing changes it | saved.py | yes |
| `Sparse._count`, `brief`, `brief_from` | sparse.py:1464-1481 | reached only with a patched Radau | tests/engine/test_chattering.py, saved.py | SUSPECTED; goes with F3 |
| open item on the MovingDeclared cache | docs/engine/owners.md:187-190 | declared.py:1711 already keys the cache on the flags | docs | fix the doc |

These two files hold no version shims and no readers of old formats.

## 4. Cross-cutting observations

- Reference interpreter: on `double2.scn` (the store starts on its bound and the request is 0 at t = 0) it reports `down.request` 0.2, 0.4, 0.8 but `down.actual_rate` 0.0 at 1, 2 and 4 h, and x(5) = 9.95 where the engine and the formula give 7.5. It raises no NotCovered. The numbers are VERIFIED (`double_oracle2.py`); the cause is SUSPECTED.
- Method choice changes answers (F1), beyond the stop-or-run difference the coordinator found.
- Known-issues row 2 needs rewriting; the patch of row 1 does not touch it.
- `record.fitted` and `record._fitted_one` are one algorithm written twice (record.py:228-284, 373-414).
- Docs drift: the step cap in methods.md and engine/README.md:468; owners.md:187-190.

## 5. Not covered

- The numerics of `_contact`, `_forms` and `_weights` in depth; `far_sides` line by line; `rate_guard`; `region.py`.
- Timing for F7 and F9: nothing was measured.
- Whether F1 changes any catalogue or prototype result: that needs runs with a step cap added to Sparse.
- The interacting-release path of `settle` in a real model.
- Component and MovingDeclared were read only for comparison; whether MovingDeclared can miss a pulse shorter than its cap was not tested.
- No background work is still running.
