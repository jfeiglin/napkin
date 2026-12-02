# Review t1: the tests, the reference interpreter and the tools

This page is the report of one reviewer of the [audit of December 2026](../README.md), as the
reviewer wrote it. The engine was at commit `3cefe5f`. The page is evidence, not a page of the
documentation: it does not follow the writing style of the project. A path that starts with
`scratch/` names a working file of the audit that the repository does not hold.

**t1-tests-tools: test suite, verification strategy, maintainer tools, process residue**

## 1. Area summary

- `tests/` holds 456 Python files, 110,454 lines and 2,952 test functions (1,023 parametrized, 49 `deep`). The catalogue adds 44 files, 5,402 lines and 118 test functions. 29,532 of these lines are helper functions, not tests.
- Verification has three legs: the exact reference interpreter in `tests/reference/` (6,421 lines, "the oracle"); a seeded corpus (`tests/engine/test_port_invariance.py`, 300 regular cases, 88,000 `deep`); and hand calculations of each package, plus pins to the retired engine.
- `tools/` is 9,392 lines of Python: `check.py` (the gate), `verify.py` and `compare.py` (two comparers of builds), `bench/` (two benchmark systems), `publish/`, `evidence/`, `catalogue.py`, `new.py`.
- There is no CI (`CONTRIBUTING.md:449` "No workflow runs on GitHub"). A person runs `tools.check`. Its default mode refuses any shared-code change (`tools/check.py:464-467`), so an engine developer chooses the scope by hand.
- I did not run the suite, as instructed. Counts come from AST scripts; a few small runs come from scratch scripts.

| Folder | py files | lines | test functions |
|---|---:|---:|---:|
| tests/engine (with solve/) | 249 | 52,275 | 1,227 |
| tests/draw | 20 | 13,015 | 347 |
| tests/reference (oracle 6,421 + own tests 4,063) | 30 | 10,484 | 179 |
| tests/language | 21 | 8,750 | 322 |
| tests/ (root) | 33 | 5,970 | 256 |
| tests/program, model, core | 47 | 11,496 | 336 |
| tests/commands, evidence, publish, dynamics | 38 | 6,726 | 258 |
| tests/acceptance, audit, release, tools | 18 | 1,738 | 27 |
| scenarios/**/tests | 44 | 5,402 | 118 |

| Tool | lines | role | who calls it |
|---|---:|---|---|
| tools/check.py | 544 | ruff, pytest, evidence gate, stored runs, publish drift, wheel | people |
| tools/verify.py | 732 | capture and compare catalogue runs of two builds | docs only; absent from the tool list at `CONTRIBUTING.md:61` |
| tools/compare.py | 293 | the migration comparison (D16) | docs only |
| tools/bench/ (measure, families, workloads) | 1,791 | `python -m tools.bench` | people |
| tools/bench/port_benchmark.py + port/ | 709 + 746 | paired benchmark against commit `6202824` | docs only |
| tools/publish/ | 1,724 | briefs, readings, dossier | check.py |
| tools/evidence/ | 2,319 | fetch, integrate, adopt, trail | people |
| tools/catalogue.py, tools/new.py | 309, 221 | the locator; a new package | all tools; people |

## 2. Top findings

### F1. Engine tests pin mechanisms, because the engine has no supported way to choose a method (A, E). VERIFIED

Evidence:
- 126 of 249 files in `tests/engine` import a submodule of `timeline`, `continuous` or `solve` (771 of 1,227 test functions, 30,213 lines). Only 74 files (271 functions) use `compile_text` and `engine.run/read` alone.
- 160 patches of napkin in 82 test files. Top targets: `plan.LIMIT` 27, `Plan.connect` 19, `stocks.LEDGER_PROBE` 5, `Instant._groups` 4, `Recorder._advance` 3. By module: plan 52, record 17, store 11, declared 10, stocks 9, integrate 8, sparse 8.
- No option selects a method, and `LIMIT` is read once (`napkin/engine/timeline/plan.py:3021`). Tests force Sparse with `monkeypatch.setattr(plan, 'LIMIT', 0 if method is Sparse else 150)` (`tests/engine/test_accepted_transfers.py:24`; the tests repeat the default 150). They force declared solvers with a wrapper of `Plan.connect` that rewrites `group.way` (`tests/engine/test_moving_placement_capacity.py:74-82`).
- 74 test files (481 functions) name a method class or the plan's choice. 52 files read `.ways.<internal>`. `tests/engine/record_history_oracle.py` reads private attributes of the recorder 33 times (`_counted`, `_histories`, `_total`, `_wanted`). Two helpers subclass engine classes (`solver_guard.py:18`, `test_port_read_sets.py:67`).
- Wording and counters: 217 `pytest.raises(match=...)`, 209 string assertions on failure text (173 in the engine tests), 26 exact call counts (`tests/engine/test_stale_rates.py:366-621`). The project's rule is "Never pin authored wording" (`CONTRIBUTING.md:354`).

Why it matters: a merge of two methods, a new name in `Ways`, another storage of the record or a reworded failure breaks about 500 test functions for reasons that are not behaviour.

Recommendation: (1) add one seam, such as `Plan.of(program, config, ways=...)`, and replace the 46 patch sites (about 30 engine lines); (2) one shared harness with a `method` parameter and one comparison with the oracle (today 11 files define their own `compare`, 431 lines); (3) give each failure a stable kind, and assert the kind; (4) mark the mechanism tests, and delete them with the mechanism.

### F2. The oracle is independent in code, not in rulings, and it specifies the known issue (B). VERIFIED

- Code: only `tests/reference/from_program.py:26-29` imports napkin (data classes). Of the 57 visible commits, 12 change `napkin/engine` or `napkin/core`; none changes an oracle module.
- Rulings: about 600 lines repeat the engine's numerical decisions in exact arithmetic: the crossing window and band groups (`run.py:548-656`), the placement corrections (`run.py:658-953`), the frozen transfers (`run.py:1049-1114`), the comparison band `max(rtol, atol_factor) * max(floor, |x|, |y|)` (`evaluate.py:801-811`) and the release constant `change * 10**12 - traffic` (`network.py:362-365`). The linear ranks of the selection order call `linprog(..., method='highs')` (`order.py:195-212`), the engine's solver. A wrong shared ruling passes both.
- The known issue "a store cannot slide on its bound" is a named stop in the oracle (`network.py:290`), in the engine (`napkin/engine/departure.py:80`) and at five test sites that require the message (`tests/engine/test_local_sharing_rule.py:99, 627, 644`, `test_local_sharing.py:151`, `test_bound_release.py:120`). `docs/scoping/sliding-bound.md:11`: "The engine and the oracle ... stop alike."

Why it matters: the issue exists because "stop" is the specified outcome in three places. The repair must change four engine files, the oracle and the tests together.

Recommendation: implement the slide in the oracle first, where it is exact, so that the oracle leads. Put the oracle's "engine rulings" in a module apart from its semantics.

### F3. What the oracle does not cover, and whether it could be the engine (A, F). VERIFIED

| Group | `NotCovered` sites (38 in all) | What stops |
|---|---|---|
| Continuous dynamics | network.py:578, 1000, 1064, 1090; evaluate.py:696; poly.py:67, 72, 98, 109 | a request that changes continuously on a limited flow; a request that reads a store in a feedback loop (no ODE); a rate that moves while its store is on a bound; a division by a moving value; a level of degree 3 or more |
| Bounds and switches | network.py:233, 290, 511, 541, 686 | rates that switch back and forth (the known issue); a ring of stores on a bound; an endpoint request on a reversible flow |
| Irrational times | run.py:565, 906, 1072, 1109 | a contact, a band edge or a frozen crossing at an irrational time |
| Operators and functions | from_program.py:163, 180, 195, 211, 228, 270, 369 | `**`; exp, expm1, ln, log1p, sqrt, erf; foreign nodes |
| Distributions | from_program.py:242; run.py:1678, 1713 | triangular, pert, loguniform, lognormal, beta, bernoulli |
| Selection order | order.py:110, 161, 212, 247, 329, 385, 405 | more than 12 positive parts; an optimum that does not resolve to exact fractions |
| Absent | none | records, fits, budgets, lag and integral reports, checkpoint text, studies, proofs, the run store |

- The catalogue never uses the oracle (0 of 31 scenario test files; 57 of 197 engine test files do). Three of four benchmark families that I tried stop: `rationing` and `priority` ("a division by a value that moves between two moments") and `instances` ("a request that changes continuously on a flow that something limits").
- Where it applies, it is not slow. On six corpus cases the oracle took 0.05 to 0.13 s for each run and the engine 0.26 to 0.37 s (3.5 times more). The engine spends this in Radau (34 steps, 883 rate evaluations) and in `record.fitted`, for motion that is piecewise polynomial. The oracle's cost is `network.assemble`, repeated at each settle (0.34 of 0.46 s).
- Size: the language semantics for piecewise-polynomial models fit in 6,421 exact lines (about 600 repeat engine rulings, 609 adapt the program). The engine's other 27,000 lines buy general ODEs, scale, float robustness and the record.

Recommendation: keep the oracle as the specification; it cannot be the engine. Consider a closed-form path for piecewise-polynomial components in the engine.

### F4. Normative sources and baselines are outside the tree (C, D). VERIFIED

- The clone is shallow (58 commits). Of 95 commit tokens in tracked text, 5 resolve (`git cat-file -e`). Unresolved: `af5428b` (the `scratch/` archive, 42 citations in 22 files), `6202824` (the benchmark baseline), `8488047` (the old catalogue), and each baseline in `docs/engine/owners.md` (96 citations) and `docs/engine/verification.md:57-76`.
- The specification is `git show af5428b:scratch/rewrite/spec.md` (`docs/design/README.md:173-180`). Ruling identifiers `R-A...` appear 43 times in napkin and 36 in tests (`plan.py:202`), and the tree does not define them. "re-audit NN" appears 12 times in napkin and 24 in tests; docs hold no such table.
- Not runnable: the phase `prototype` of `tools/bench/port_benchmark.py` (nothing identifies its builds `A` and `P`, `:68, :608`). Each phase needs a worktree of `6202824`, so `--baseline-guard-run-seconds 7498.460` pastes an old number (`verification.md:211-222`). `scenarios/docs/deviations.md:81-87` and `recovery-ports.md`, records of the finished migration, give steps that need `8488047` and `af5428b`.
- `tests/audit/README.md:18-25` gives a repaired defect as the present output ("Actual, L/h | 2 | 2"). I ran its command: the engine prints 1 L/h and 1.5 L.
- Names: `test_port_*`, `port_cases.py`, `parity_*`, `tools/bench/port/s1..s5-engine`, "waits for stage M" (`tests/draw/test_panels.py:10`).

Recommendation: copy the specification and the cited rulings into `docs/`. Keep the benchmark baseline as a result document. Delete the phase `prototype` and the shims for the old engine (`:121, :146, :182-185`). Move the 13 audit tests into `tests/engine` and delete the README. Rename `port` to `corpus`.

### F5. Migration tools and old outputs outlived the migration (C). VERIFIED

- No code calls `tools/compare.py`. Its `published()` (`:106-137`) reads only the old publisher's `results/runs.json`. It repeats `tools/verify.py` with other tolerances (1e-6 and 1e-9, against `MOVED = 1e-6` and `RELATIVE = 1e-4`) and another capture format.
- 91 tracked files of the old publisher remain (4.0 MB: `methods.md`, `runs.json`, `runs.csv`, `assumption-review.json`, `source-verification.json`). `HISTORICAL` (`tools/publish/__init__.py:33, 252-256`) keeps the retired names, and `tests/test_record_publication.py:129-146` asserts that the publisher preserves the files. `tools/new.py:98` links `results/methods.md`, which nothing writes.
- Five catalogue tests pin the engine to stored output of the retired engine, from six figures to relative 1e-10 (`scenarios/water_controls_wipe/tests/test_service_recovery.py:26`, `iv_fluid_shortage/tests/test_legacy_recovery.py:29`, `heat_wave_blackout/tests/test_briefs.py:68-77`, `cyber_learning_loop/defensive_response/tests/test_observations.py:38-45`, `cyber_learning_loop/tests/test_strategic_workforce.py:34-45`). `CONTRIBUTING.md:352-353` says that agreement of two builds is not an oracle, and nobody can make these numbers again.
- `scenarios/water_controls_wipe` has 343 tracked files: 296 in 16 city variants, 22 of a React application (`ui/`) and 4 in `historical/`. No `changed.md` is tracked.

Recommendation: keep one comparison tool (`verify.py`, with a place in CONTRIBUTING). Delete `compare.py`, the 91 files, `HISTORICAL` and the test that preserves them. Replace the legacy pins by the packages' independent calculations, or loosen them to the stated tolerance.

### F6. `check`, `verify` and pytest overlap, and no baseline is stored (A). VERIFIED

- `tools/check.py` runs ruff, pytest, the evidence gate, `store.verify` (deep only), `tools.publish --check` and the wheel (release only). `tools/verify.py` runs catalogue cases (258 in the set `all`) on two builds and compares readings with its own tolerances and its own decoder of record pieces (`:418-439`).
- A capture exists only where a person wrote it (`<OUT>/<case>.json.gz`; "the capture of `8c4cebd`", `docs/design/measurements.md:355`). `verify baseline` needs `git worktree add` (`:377`).
- `verify.py` imports the private `_engine_version` (`:325`) and reads `prototypes/`, which `.gitignore` excludes although 30 of its files are tracked.
- `conftest.py:42`: only `tests/engine`, `tests/acceptance` and `tests/model` always calculate; other tests read the run store.

Recommendation: make `verify` a stage of `check`, keep one capture for each release, and add a CI workflow for `check --all` and the wheel.

### F7. Gaps (E, F). VERIFIED, except where marked

- The docs hold 74 `scn` blocks in 14 files and no test reads them, although `CONTRIBUTING.md:495-496` requires that each compiles. The language corpus is 32 frozen copies; its guard `assert len(BLOCKS) == 32` (`tests/language/test_format.py:30-32`) counts its own folder.
- No test runs the notebook (a known issue). Only `check --release` builds the wheel. Branches for Windows exist (`tools/check.py:334`, `napkin/store.py:68-71`) and nothing runs them (SUSPECTED untested); `tests/test_spread.py:168, 184` needs Linux.
- The regular corpus gives each of 44 "transforms" 6 or 7 seeds (`test_port_invariance.py:420-424`). Only 9 transform the one model; 35 are separate test families behind an if-ladder (`:358-394`).

Recommendation: a test of the doc blocks (about 40 lines), a smoke test of the notebook, the wheel in CI, and the corpus families as ordinary parametrized tests.

### F8. One test hook lives in production code (D). VERIFIED

`stocks.LEDGER_PROBE` ("Test-only ... Zero in every real run", `napkin/engine/timeline/stocks.py:31-51`) is read in `Run.value` (`run.py:611`) and in `release_stock` (`stocks.py:694`). Five test files patch it, three of them in the catalogue. It costs one test of a global for each read, and it moves two read sites only. Priority is low. napkin has no other hook, no benchmark counter and no test-only environment variable.

## 3. Dead code and backward compatibility

| Symbol | path:line | Evidence of non-use | Who still references it | Safe to delete? |
|---|---|---|---|---|
| module `texts` (113 lines) | tools/publish/texts.py | no import in the repo; each public name has one hit | nobody | yes |
| `decimal_text` | tools/publish/formatting.py:21 | one hit | nobody | yes |
| `tests/processes.py` (17 lines) | tests/processes.py:11 | no importer | nobody | yes |
| `rest_point.py` (945 lines), among 32 `historical/` files | scenarios/cyber_learning_loop/historical/tests/ | no importer; its `oracle-inputs.json` names a path that is gone | one research note links it | yes for the script; the owner decides on the notes |
| `in_`, `marked_side`, `projection_point`, `DPS` | tests/reference/model.py:248; tests/engine/band_contacts.py:83; tests/engine/record_jumps.py:139; scenarios/tests/oracle_common.py:9 | one hit each | nobody | yes |
| phase `prototype`, tags `A` and `P` | tools/bench/port_benchmark.py:68, 469-472, 608 | nothing identifies the builds | verification.md:166 | yes |
| shims for the old engine | tools/bench/port_benchmark.py:121, 146, 182-185 | serve the baseline `6202824` only | the phases `final`, `guard` | yes, with a stored baseline |
| `HISTORICAL` and its error | tools/publish/__init__.py:33, 252-256 | retired names; the message cites `8488047` | tests/publish | yes |
| 91 old result files (4.0 MB) | scenarios/**/results/ | the publisher writes none of them | compare.py `published()`; test_record_publication.py:129-146; new.py:98 | yes (the owner decides) |
| `tools/compare.py` and `published()` | tools/compare.py:106-137 | no caller in code | 4 docs, tests/test_compare.py | merge into verify.py |
| `SC[0-9]{2}` in `PACKAGE` | tools/catalogue.py:53 | "which only the tests write" (new.py:13-14) | 663 hits in 23 test files | after a rename in the tests |
| legacy fixtures | scenarios/*/tests/legacy-*.json(.gz), recovery-readings.json | pins to the retired engine | 5 catalogue tests | replace |
| `catalogue_problems` | tools/check.py:244-262 | `main()` never calls it | 2 test files | move to catalogue.py |
| `readers_of` | tools/check.py:158-162 | a wrapper kept for monkeypatching | tests/test_check.py:95, 139, 150 | yes |
| `LEDGER_PROBE`, `probed` | napkin/engine/timeline/stocks.py:31-51 | zero in every real run | 5 test files | move behind the seam |
| the model builder of the oracle (about 450 lines) | tests/reference/model.py:92-620 | all 75 outside users go through `from_program` | 13 own test files of the oracle | keep, or build the own tests from programs |
| `tests/audit/README.md` | tests/audit/README.md | describes a repaired defect | nobody | yes |

## 4. Cross-cutting observations

- For the integrator and record areas: on models whose motion is piecewise polynomial, the engine takes 3.5 times the time of the exact oracle (Radau and the fits of the record).
- Engine code cites evidence that the tree does not hold: `napkin/engine/solve/distance.py:11, 50, 67`, `kept.py:21` and `solver.py:66` cite `scratch/` scripts, and `plan.py:202` cites `R-A4a-04`.
- By use, the wording of a failure is an interface (426 assertions on it). A stable kind for each failure removes this coupling in every area.
- The 29,532 helper lines in the tests are close to the size of the engine. Exact duplicates are few (227 lines); near duplicates are many (`compiled` in 32 files, `tank` in 26).

## 5. Not covered

- I ran no test, so I have no times and no coverage.
- I only counted `tests/draw`, `tests/evidence`, `tests/publish` and `tests/commands`. I did not read `tools/evidence/*` or `tools/publish/brief.py`. I outlined `tools/bench/measure.py` and half of `tests/reference/evaluate.py`, and I skimmed the small oracle modules.
- I did not test whether the `scn` blocks of the docs compile; they parse. The statements about Windows are static.
- Nothing is still running. Scripts: `scratch/work/t1-tests-tools/`. Notes: `scratch/notes/t1-tests-tools.md`.
