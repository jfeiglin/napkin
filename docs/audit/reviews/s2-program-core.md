# Review s2: the program and the core

This page is the report of one reviewer of the [audit of December 2026](../README.md), as the
reviewer wrote it. The engine was at commit `3cefe5f`. The page is evidence, not a page of the
documentation: it does not follow the writing style of the project. A path that starts with
`scratch/` names a working file of the audit that the repository does not hold.

Reviewer `s2-program-core`. Area: `napkin/core`, `napkin/program`, `napkin/expressions.py`, `napkin/schema`. Every file of the area was read in full; the repository was not changed. Scripts and logs of the experiments (`exp1`..`exp6`, `walkers.py`, `codes.py`, `band.py`, `build_split.py`) are in `scratch/work/s2-program-core/`.

## 1. AREA SUMMARY

- `napkin/core` (4,901 lines) is the expression layer: hash-consed nodes (`expr.py`), one record for each of 32 operations (`ops.py`), a scalar evaluator that generates Python source (`evaluation.py`), a numpy evaluator (`arrays.py`), an interval prover, derivatives, units, exact literals and the comparison band (`comparisons.py`, `literals.py`).
- `napkin/program` (7,588 lines) is the contract between compiler and engine: the parts of a program (`parts.py`, `refs.py`), a Python authoring DSL (`build.py`), the checker and path resolver (`check.py`), static proofs (`proofs.py`, `reach.py`), the run configuration (`config.py`) and the formats (`canonical.py`, `artifact.py`, `checkpoint.py`, `record.py`).
- Every text model passes through `Builder.finish` and `check.check` (`napkin/model/lowering.py:116`).
- `parts.py`, `refs.py` and `canonical.py` are small and sound. The weight sits in four places: the comparison band, the second front end, the proofs, and the number of independent walkers over expressions.
- No row of `docs/known-issues.md` originates in this area.

| core/ | Lines | program/ | Lines |
| --- | --- | --- | --- |
| evaluation.py | 841 | check.py | 1,788 |
| intervals.py | 782 | proofs.py | 1,649 |
| expr.py | 749 | build.py | 1,331 |
| arrays.py | 610 | parts.py | 538 |
| comparisons.py | 595 | record.py | 459 |
| units.py | 548 | artifact.py | 370 |
| ops.py | 348 | refs.py | 362 |
| literals.py | 190 | checkpoint.py | 348 |
| faces.py | 113 | reach.py | 304 |
| derivatives.py | 110 | canonical.py | 253 |
| errors.py, `__init__.py` | 15 | config.py, `__init__.py` | 186 |
| `napkin/expressions.py` | 202 | `napkin/schema/*.json` | 1,906 (report 1,112; library 684; edits 73; scenario-units 37) |

## 2. TOP FINDINGS

### F1. The comparison band (change 29) is a run-time scale-propagation engine. Measured on the catalogue, only its simplest rule ever decided a comparison. [A, B, F] VERIFIED

- **What it is.** Each comparison finds its floor by walking both operand expressions at run time: signed contributions through aliases, the selected arm of an `if`, the selected member of a keyed read, exact literal sub-expressions (`napkin/core/comparisons.py:227-251, 320-403, 473-562, 574-595`). The generated code therefore passes operand nodes to every comparison and wraps every sum (`napkin/core/evaluation.py:306-315, 402-403`).
- **Size.** `comparisons.py` (595), `literals.py` (190), `napkin/core/arrays.py:158-317` and parts of `evaluation.py` and `intervals.py`: about 1,050 lines, 21% of core. `docs/engine/owners.md:124` lists 12 consumers that must agree. Of the 34 audit-repair rows (`owners.md:123-156`), 6 trace to it directly (S2, S6, S3, S8, lines 153 and 156) and 4 more are related.
- **Shared mutable state.** The policy object hangs on the unit registry (`napkin/core/units.py:200`) and is configured by mutation (`napkin/engine/timeline/plan.py:526-528`, `napkin/engine/timeline/run.py:414-417`). Its cache `floors` is one dictionary with six key shapes, cleared by hand at six sites (`napkin/engine/timeline/occurrences.py:228, 740`; `napkin/engine/timeline/record.py:2282`; `plan.py:1500, 1696`; `run.py:416`). A missed clear gives a silently different comparison.
- **Measurement** (`exp4_band.py`, `exp4b_band.py`, a hook on `Comparisons.ordered`). Numeric comparisons: reservoir 311, cyber_learning_loop 484, iv_fluid_shortage 250, heat_wave_blackout 57,650, water_controls_wipe/variants/washington_dc 199,300. The floor changed the outcome 22,380 times, in 12 distinct comparisons, each of one named quantity against literal zero. Nine compare a stock with zero under the stock's own unit size (`this.room > 0 Mgal`, with residuals such as 5e-324 Mgal; 22,332 times). Three are one template line of heat_wave_blackout, `leaving > 0 people`, where `leaving = private_h + private_s` takes the larger declared scale (48 times). No rule for products, quotients, powers, conditionals, keyed reads or exact literals changed an outcome. So the band is needed, and its inference is not. Scope: scalar comparisons of formulas and guards.
- **Recommendation.** Keep the band. Fix the floor of each comparison at compile time (the factor times the declared scale of the compared quantity; a formula states a scale or takes one unit) and store it in the program. The floor then prints from the compiled program, which is more defensible than a propagation that 12 consumers repeat. About 700 lines go in core, more in the engine, with `Manifest.comparison_scales` and the six clears. It amends change 29, so it needs the owner's ruling, and one scale annotation in heat_wave_blackout. Guards: `tests/comparison_bands.py`, `tests/engine/test_comparison_bands.py`, `tests/language/test_folded_comparisons.py`, the reference interpreter.

### F2. Two front ends, two rule sets; the weaker one feeds 138 test files. [A, E] VERIFIED

- The Builder is not public (`napkin/__init__.py:65-78`). Production uses its part constructors only. Its operator DSL, type inference and 25 helper functions (about 250 lines of `napkin/program/build.py`: 88-107, 189-288, 333-360, 548-587) serve tests and five bench files. 138 test files (39,779 lines) contain `Builder(`.
- `check.py` restates the compiler's rules: 26 of its 37 diagnostic codes are also raised in `napkin/model` (`codes.py`), but `unit` has 1 site against 29 and `type` 3 against 33. `check_expr` (`napkin/program/check.py:414-433`) never checks the units of arithmetic.
- **Shown** (`exp1_units.py`): `value('water', 'L', q(8, 'L') + q(1, 'h'))` passes `finish()` and runs with water = 9 L. The same text is refused: "+ needs one dimension on both sides: L and h". `docs/compiler.md:294-295, 383-385` claim one set of rules. Engine tests can therefore cover programs that no model can express.
- Machinery that keeps the two forms identical: a constant-key lookup becomes a member in `napkin/model/semantic.py:2405-2418` and again in `check.py:1143-1180`, which answers through an output argument (`selected`); `build.py:1036-1041` then rewrites the program and does not check it again. Also `MemberOrder` and `numeric_support` (`napkin/program/refs.py:49-59, 107-120`).
- A second exact evaluator, `check._exact` (`check.py:1746-1781`), reads `0.1` as its binary value; `Literals` reads the decimal. **Shown** (`exp2_keys.py`): the keys `0.1 h` and `6 min` are equal for the run, and the `equal_keys` report is silent.
- **Recommendation.** One authority for the rules. Reduce `check.py` to structural invariants, replace `_exact` with `self.literals`, and move the DSL into the tests (or let the Builder make the compiler's typed tree). Roughly 400-500 lines leave `check.py` and 250 move out of `build.py`. Risk: a large mechanical change of tests. Guards: `tests/program/test_check.py` and the `authoring_parity` cases.

### F3. The "one contract" of `ops.py` covers 4 of about 30 interpreters. [A, E] VERIFIED (the risk is SUSPECTED)

- 124 functions in 33 files dispatch on node kinds (`walkers.py`). Only the tables of `evaluation`, `arrays`, `intervals` and `units` pass the completeness check (`napkin/core/ops.py:331-348`). `docs/design/README.md:162-169` claims one handler per consumer.
- Seven separate extractors of a linear form: `napkin/program/proofs.py:1155`, `napkin/engine/timeline/declared.py:641`, `napkin/engine/timeline/triggers.py:1297`, `napkin/engine/continuous/affine.py:33`, `napkin/engine/continuous/kernels.py:507`, `napkin/engine/timeline/way.py:88`, `napkin/engine/timeline/sparse.py:492`. Four sign provers: `intervals.py`, `proofs.py:735`, `kernels.py:224`, `napkin/model/solvers.py:660`.
- Corners are hard lists (`napkin/engine/continuous/integrate.py:752-770`, `napkin/engine/timeline/record.py:424-433`), while `Operation.kinks` is prose that only `napkin/engine/continuous/rate_guard.py:188` reads. `Operation.monotone` and `.domain` are read only by `tests/core/test_ops.py`. The trampoline driver exists three times (`napkin/engine/continuous/walk.py:15`, `proofs.py:221`, `semantic.py:5235`). `docs/extending.md:91-118` lists 10 or more places for one new function.
- Where two disagree: `_exact` against `Literals` and builder units against text units (both shown in F2); `arrays` against the scalar evaluator in the last place (documented, `arrays.py:17-20`). A new operation with a corner would pass the import check and be fitted as smooth.
- **Minimum.** One fold in core with the completeness check, with handlers for value (scalar and array), interval, unit, derivative and exact literal; one linear-form and one sign analysis that read operation data (corners, monotone, linear in); the engine's own analyses (declared relations, branch selection) on top.

### F4. Proofs: 1,953 lines, and about half serves `--lag` only. [A, D] VERIFIED

- Consumers: `napkin/engine/report.py:214-224, 519, 839`; `tools/evidence/trail.py:304`; `napkin/draw/things.py:408`. `reads` (the evidence trail) runs for every report. `never_falls` (linear forms, writers, signs, fixed inputs: about 750 lines) runs only for `--lag`, which D10 requires; no catalogue package uses a lag. `reach.py` serves both, and `draw`. `Reach.states` (`napkin/program/reach.py:156-165`) is read only by tests.
- `proofs.py:386-600` is a further path resolver (13 kinds of tagged tuples) beside `check.Resolver` and the plan. The engine imports the module for the 18-line `always` (`record.py:127`, `declared.py:112`).
- **Recommendation.** Move `always` to core. Derive `reads` from the plan's resolved names. Ask the owner whether a check of the record's own history ("it did not fall in this run") meets D10; a caller would lose only the claim about runs that were not made.

### F5. Four serializers; the tolerance for older data is dead by construction. [C] VERIFIED

- Canonical bytes, checkpoint JSON (`napkin/program/checkpoint.py:274-323`), pickle (`napkin/store.py`) and the engine's saved state.
- A checkpoint of other engine code is refused (`napkin/session.py:158`; the version is the SHA-256 of every file of `engine/`, `program/` and `core/`), and store entries are keyed by the code. Still present: `checkpoint.py:183` ("older checkpoints"), the lenient decoder (`checkpoint.py:313`), `napkin/program/record.py:266-267` ("Older records"), `Stocks.restore_missing` (`napkin/engine/timeline/saved.py:769`). `record.py:68-69` documents a fallback that `record.py:396-398` refuses.
- The artifact file (`napkin/program/artifact.py:257-360`, `napkin/program/canonical.py:126-253`, about 230 lines) has no reader or writer in production. It is documented (`docs/python-api.md:51`), so it is a supported feature with no user in the repository.

### F6. `report.schema.json` (1,112 lines) describes a document that nothing produces. [C, D] VERIFIED

- It is never validated, at run time or in tests; `tests/engine/test_release.py:39-41` reads only its version. Its required keys (`admissible`, `implementation_hash`, `effective_edits`) have no producer. The output of `napkin run --json` fails it on every required key (`exp3_schema.py`). It matches only `scenarios/*/results/runs.json`, "the results that the old publisher wrote" (`tools/compare.py:16`). It is parsed at import (`napkin/model/load.py:126-128`).
- The other three schemas are validated at run time (`napkin/model/evidence.py:295`, `napkin/model/runs.py:144`, `napkin/model/library.py:194`).

### F7. Most configuration fields are constants. [D] VERIFIED

- A model sets only `max_step` (`resolution`, `napkin/model/compile.py:138`). The CLI sets none. `Limits` (3 fields), `Budgets` (3), `max_evaluations` and `crossing` are set only in tests; `pieces` by `tools/verify.py:253`; `rtol` and `atol_factor` only by the reader's reconstruction (`napkin/engine/timeline/record.py:1958`).
- `rtol` and `atol_factor` are also the comparison factor (their maximum), so `atol_factor` does not affect comparisons at its default.
- **Recommendation.** Make the unused fields module constants or expose them; they are in the configuration bytes of every store key.

### F8. Test conveniences and a retired grammar inside core. [C, D] VERIFIED

- The reader of Python text and the `Foreign` node: about 205 lines of `napkin/core/expr.py` and 85 in `evaluation`, `intervals`, `units` and `faces`. Production parses one text, `nodes.read('0')` (`integrate.py:25`); a `Foreign` cannot be in a program (`canonical.py:57` raises).
- `UnitRegistry.factors` (`units.py:223-251`) still parses `person-year` and `m^2`, which the language refuses (D12), and not `person*year` (`exp5_units.py`). Five catalogue models never reach that branch (`exp6_factors.py`).
- `napkin/expressions.py`: `compile_expression`, `Expression`, `validate_domains`, `domain_prover` and `infer` have callers in tests and one bench tool only.

## 3. DEAD CODE / BACK-COMPAT TABLE

All paths are under ``.

| Symbol | Path:line | Evidence of non-use | Who still references it | Safe to delete? |
| --- | --- | --- | --- | --- |
| `Foreign`, `foreign`, `parse`, `symbol`, `outside`, `shallow`, `_OUTSIDE`, `_foreign_level`, text branch of `read` | `napkin/core/expr.py:206-214, 295-402, 494-517, 560-590` | No production caller makes one; `canonical.py:57` refuses it | `tests/core/*` | Yes, with a test helper; replace `nodes.read('0')` by a constant |
| `_foreign` handlers | `napkin/core/evaluation.py:545-569`, `intervals.py:685-704`, `units.py:502-517`, `faces.py:85-93`, `napkin/program/proofs.py:193` | Follows the row above | tests | Yes |
| `Operation.monotone`, `Operation.domain` | `napkin/core/ops.py:73` | No reader in `napkin/` | `tests/core/test_ops.py:50-52, 191, 219` | Yes, or use them (F3) |
| `compile_expression`, `Expression`, `validate_domains`, `domain_prover`, `infer` | `napkin/expressions.py:68-202` | No production caller | tests, `tools/bench/measure.py:53-57, 299` | Move to tests |
| `prover(weights=)` | `napkin/core/intervals.py:741` | The one production call (`rate_guard.py:274`) never passes it | `tests/core/test_intervals.py` | Yes |
| `Unit.dims`, `_PARTS` | `napkin/core/units.py:40-42, 188` | No reference in `napkin/`, `tests/`, `tools/` | None | Yes |
| `spec.get('dimension')` alias | `napkin/core/units.py:203` | No file writes the key | None | Yes |
| Hyphen and power units | `napkin/core/units.py:185-187, 223-251` | Language refuses them; catalogue never reaches them | tests, `tools/evidence/adopt.py:79` | Yes, after `adopt.py` |
| `getattr(read, 'actor', None)` | `napkin/program/check.py:1474` | No read has `actor` (`refs.py:243`); actors went with change 15 | None | Yes |
| `_exact`, `_EXACT_BINARY`, `_EXACT_COMPARE` | `napkin/program/check.py:1746-1781` | Duplicate of `Literals`, wrong on decimals (F2) | `_Reports` | Replace |
| `Reach.states` | `napkin/program/reach.py:156-165` | No production reader | `tests/program/test_reach.py` | Yes |
| Functions `never_falls`, `reads` | `napkin/program/proofs.py:171, 198` | Production uses the class | tests | Yes |
| `Checkpoint.stops = ()`, lenient `_value` | `napkin/program/checkpoint.py:183, 313` | Engine hash refuses older checkpoints | None | Make required |
| `Manifest.check_times = None`, `or ()` | `napkin/program/record.py:267`; `napkin/engine/timeline/record.py:2220`; `tools/verify.py:302` | Store is keyed by the code | Tests that build a `Manifest` | Make required |
| `Manifest` case in the encoder | `napkin/program/checkpoint.py:293-294` | Serves only a diff between versions | `tools/verify.py` | Yes |
| Artifact file and decoder | `napkin/program/artifact.py:257-360`; `canonical.py:126-253` | No production caller | tests, `docs/python-api.md:51` | The owner decides |
| `report.schema.json` | `napkin/schema/report.schema.json` | No producer, no validator (F6) | `tests/engine/test_release.py:39` | Yes |
| Builder DSL | `napkin/program/build.py:88-107, 189-288, 333-360, 548-587` | Lowering uses constructors only | 138 test files, 5 bench files | Move to tests |
| `Limits`, `Budgets`, `max_evaluations`, `crossing` | `napkin/program/config.py` | Set only in tests | tests | Make constants |

## 4. CROSS-CUTTING OBSERVATIONS

- **Engine.** The six `floors.clear()` sites and `Run.units_for` belong to F1. `nodes.read(...)` in `continuous/` is the identity on nodes. `intervals.py` (782) and `derivatives.py` (110) have one production caller, `rate_guard.py:274, 287`; the worth of that guard decides 900 lines of core.
- **Tests.** 111 of 249 files of `tests/engine` build programs with the Builder, which skips the unit rules of the language (F2).
- **Compiler.** `semantic.py` and `check.py` state the same rules twice. Text models are checked twice (`lowering.py:116-118`).
- **Identity.** Canonical bytes hold class and field names (`canonical.py:87-93`), so a rename in `parts`, `refs` or `config` changes every model hash and store key.
- **Documents against code.** `docs/compiler.md:294-295, 383-385`; `docs/design/README.md:162-169`; `napkin/program/record.py:68-69`; `napkin/core/units.py:189-196` against `docs/language/values-and-types.md:229`; the list of codes in the docstring of `check.py` omits `reserved`, `type`, `unit` and `lifetime`.

## 5. NOT COVERED

- The engine's consumers of the band (`triggers.py`, `integrate.py`) were counted, not read. F1's measurement covers scalar comparisons only.
- `semantic.py` was read only where it meets this area.
- No difference between `arrays` and the scalar evaluator was produced; the F3 risk about corners is argued, not shown.
- No test suite, coverage or vulture run. The dead-code rows rest on searches of the whole repository.
- `check.Resolver` was not compared line by line with the plan's resolution.
