# Review e8: the report, the studies, the commands and `napkin.dynamics`

This page is the report of one reviewer of the [audit of December 2026](../README.md), as the
reviewer wrote it. The engine was at commit `3cefe5f`. The page is evidence, not a page of the
documentation: it does not follow the writing style of the project. A path that starts with
`scratch/` names a working file of the audit that the repository does not hold.

Reviewer e8-peripheral-leftovers. Repository at 3cefe5f, read-only. No test was run.

## 1. AREA SUMMARY

The periphery is 6,386 lines. `engine/report.py` turns a record into values with units, labels, lags and an "evidence trail" per value. `study.py`, `uncertainty.py` and `spread.py` run one program under many configurations (a spawn pool) and summarise the samples with `expectations.py` over `estimators.py`. Nine command modules wrap these. `napkin.dynamics` is a separate numerical toolkit built on the private state of a run. `model/uncertain.py` and its neighbours are remains of the old compiler. Three lazy export tables define the API. I read every assigned file completely. Each claim below was checked by a whole-repo grep or AST scan (napkin, tests, tools, scenarios, examples, prototypes, docs, the notebook) or by running code. The scripts are in the scratch folder.

**Sizes and reachability (question 1)**

| Module | Lines | Reached from |
|---|---|---|
| engine/report.py | 925 | commands `run` and `sample`; public `report`; tools (evidence/trail, publish/readings, bench/measure) |
| engine/uncertainty.py | 214 | command `sample` through `spread`; public `monte_carlo` |
| engine/study.py | 172 | command `sample` (`run_all`); public `study`; tools/catalogue.py, the notebook, prototypes |
| engine/expectations.py | 143 | command `sample` (sample.py:243, 253); uncertainty.py:181, 211 |
| engine/estimators.py | 195 | 2 of 9 names through expectations; the other 7 tests only |
| engine/sampling.py | 80 | command `sample`; tools/publish; `stream` only for dynamics |
| spread.py | 68 | command `sample`; public `spread`; tools/publish |
| distributions.py | 193 | engine/timeline/chance.py:36 uses 3 names; the rest tests only |
| package.py, paths.py | 58, 53 | commands, compiler, draw, tools; `load_package` tests only |
| __init__.py, cli.py | 96, 75 | entry points |
| commands/ (9 files) | 2,362 | the seven commands; tools import `run.named`, `run.held`, `new.title_of` |
| dynamics/ (6 files) | 1,558 | public API only; the callers are tests/dynamics alone |
| model/uncertain.py | 166 | nothing |
| model/views.py | 28 | napkin/draw/things.py:207; public `instances` has no outside caller |
| model/types.py (related) | 117 | only model/uncertain.py, so nothing |
| model/ir.py (related) | 108 | 3 names live; the rest nothing |

commands: run 561, play 386, sample 339, common 336, new 235, compile 202, draw 165, fmt 113, __init__ 25. dynamics: continuation 458, equilibria 391, field 349, sensitivity 218, basins 81, __init__ 61.

## 2. TOP FINDINGS, ranked by impact

### F1. The evidence trail is built for every value of every report, can cost more than the run, and is printed almost nowhere (A, E, F). VERIFIED

- `report()` builds `trail.of(key, read_at)` for every value unconditionally (report.py:243). The trail machinery (`_Consultations`, `_Trail`, report.py:428-925) is 494 of 925 lines.
- Consumers: `napkin run --json` (run.py:500-511, 530), tools/publish/readings.py:91 (only the truthiness of `item.exercised`) and tools/evidence/trail.py. The text form of `run` and `play` never prints a trail, yet run.py:137 builds the report before `if args.json:` (run.py:146), for every offered value (run.py:288-289).
- Measured on scenarios/iv_fluid_shortage: run 0.35 s; `read` of 180 values 0.03 s; `report` 0.96 s, of which trails 0.88 s. The text `napkin run` spends that 0.88 s (of 4.32 s) on trails it does not print. On cyber_learning_loop the report takes 0.24 s against a 2.30 s run.
- Cause: `Proofs.reads(key)` (program/proofs.py:1298-1319) walks the dependence graph afresh for each value: `found` is local and `_edges` (1314, 1358) has no memo across values. The 180 values visit 15,438 parts, of which 273 are distinct (56 visits each). Profile: `_Trail.of` is 96% of the report, `Proofs.reads` 71%.
- tools/publish/readings.py:82 calls `report()` once per reading time, and each call rebuilds `Reader`, `Proofs` and `_Trail` (report.py:213-215): 0.93 s per time on this model.
- Proportion: the median value's trail lists 132 of the model's 273 parts. The verdicts are True 20%, False 57%, unknown 23% on iv_fluid_shortage, and 59%, 0.3%, 41% on cyber_learning_loop.

Recommendation: make trails a request (`report(..., trails=True)` or a separate function) that `--json` and the two tools make; keep one memo of `_edges` per part inside a `Proofs` (SUSPECTED feasible: confirm that a part's `places` entry does not depend on where the walk started); read all times in one call in readings.py. About 30 lines touched. Guards: tests/engine/test_report.py, test_trail_order.py, test_report_chains.py.

### F2. The public API does not match what clients use: the root of the known issue "The notebook uses internal names" (B, A). VERIFIED

- There are three lazy tables: napkin/__init__.py:65-78 (12 names), napkin/engine/__init__.py:15-27 (11) and napkin/model/__init__.py:19-27 (7). The `__getattr__` and `__dir__` bodies of the last two are identical. They are lazy because `store.closure` digests the engine by following import statements (napkin/__init__.py:29-33). tests/test_api.py:196 pins the top table only; no test pins the other two.
- Exported with no caller outside tests: `instances` (only napkin/draw/things.py:207), `dynamics`, `load_package`. `Lag` and `monte_carlo` have no caller outside tests and scenario tests.
- Needed and not exported: `edits_for` (the notebook, tools/publish, 3 prototypes, 12 scenario tests), `store.use` and `store.default_directory`, `SamplingSettings` (required to call the public `monte_carlo`), `Breakpoint` (required to use the public `Session`), `commands.run.named` (4 tools), `sample_seed`, `package.entries`. The examples of docs/python-api.md import internals themselves (lines 235, 278, 327).
- docs/known-issues.md:12 and :28 plan to publish three names. The scan shows the list is longer.

Recommendation: one table in napkin/__init__.py that holds what clients need (add `edits_for`, `SamplingSettings`, `Breakpoint`, `store`); move `instances` into draw; delete the engine and model tables or share one loader. About 60 lines. Guard: tests/test_api.py.

### F3. `napkin.dynamics` ships 1,558 lines that nothing uses, bound to private engine state (A, D). VERIFIED

- It is public (napkin/__init__.py:77; docs/python-api.md:436-504) and in the wheel (pyproject.toml:33-34). Its callers are tests/dynamics (1,002 lines) only. It works: the documented "room" example reproduces its documented output.
- `_Moving.rates` (dynamics/field.py:147-169) branches on the concrete class and resets private fields (`owner.switches, owner.clock = (), None`; `instance.sides, instance.clock = (), None`), then restores `evaluations`. A DECLARED set that moves and a waiting set are refused (field.py:186-195), so it covers part of the engine.
- The engine keeps hooks only for it: `ComponentWay.refresh` (component.py:556-560) and `Run.prepare(now=True)` with `Run._now` (run.py:942-995; the engine calls `prepare(now=False)`, run.py:1043).

Recommendation (the owner's decision): move it out of the wheel, which removes about 1,600 lines and the hooks from "the engine"; or give `Run` one supported "rates at (t, y)" entry and delete the pokes. Until then every change inside Family or Component has a hidden client.

### F4. Remains of the old compiler still ship (D, C). VERIFIED

`model/uncertain.py` (166 lines, no importer, some helpers uncalled even inside it); `model/types.py` (117, imported only by it); most of `model/ir.py` (only `ModelError`, `diagnostic` and `basis_records` are used); about 80 lines of `distributions.py` (`problems`, `support`, `central`, and the `beta` and `bernoulli` families that program/check.py:472-475 refuses); an orphan fixture. ir.py:23 still says `LANGUAGE_VERSION = '0.0.1'` beside the real `'0.2.3'` (program/artifact.py:59), names a module that does not exist (`TYPED = 'napkin.model.structure'`), and registers a process-wide pickler at import (`copyreg.pickle(MappingProxyType, ...)`, ir.py:51-57). napkin/model/__init__.py:7-9 says these modules wait for "a later stage" and names `analysis/`, which does not exist. Two `FAMILIES` tables must agree (program/refs.py:38, distributions.py:34). About 450 lines can go; see the table.

### F5. `estimators.py` is mostly a test-only library, and the docs advertise it (D). VERIFIED

Only `mean_interval` and `quantile_interval` have production callers (expectations.py:76, 84). The other seven names (about 125 of 195 lines) are used by tests/engine/test_estimators.py alone. `every_path` and `weighted` need a run whose chance outcomes the caller dictates, and the timeline engine has no such entry. docs/engine/README.md:448-456 still lists "a stopping rule" and "the expectation over every path" and says the API and command docs tell how to use them; neither mentions them. Sobol sampling: `SamplingSettings` has only `samples` and `seed` (sampling.py:38-58), no command reaches it, and the briefs keep a one-valued key `method = "random"` (tools/publish/brief.py:266-270). `expectations.py` and `sampling.py` are fully used.

### F6. The legacy `model=` shape of `report()` makes the engine import the compiler (C). VERIFIED

report.py:195-201 lowers a declared model through `..model.lowering.side_table`. In an AST scan of 99 call sites, no caller in napkin/ passes a declared model: the users are tools/bench/measure.py:291, tools/evidence/trail.py:449 and 19 test calls. Meanwhile `monte_carlo(model=...)` carries a side table through the keyword that report.py calls legacy (uncertainty.py:151; spread.py:63; docs/python-api.md:311). Recommendation: one keyword, `table`, everywhere; a mechanical edit of 21 call sites removes an edge from the engine to the front end.

### F7. `progress`, `cancel` and `Cancelled` pass through four layers for no caller (D, A). VERIFIED

spread.py:47-48, uncertainty.py:128-129, study.py:87 and :99, then `_here` and `_pool` with `_stop` and `POLL = 0.25` (study.py:49-55, 107-146). Only tests pass them (tests/engine/test_monte_carlo_study.py:255, tests/test_spread.py:139); `napkin sample` passes neither (sample.py:166-175). They are probably remains of the removed web workbench (CHANGELOG.md:154).

### F8. Commands: one rule in several places, and `napkin sample` runs the central run twice (A, E). VERIFIED

- Twice: sample.py:157 `recorded(...)` runs the whole request to list paths, then uncertainty.py:147-152 runs the narrowed request. I counted two median `store.run` calls with different store keys.
- Duplicates: the `--run` and `--edits` definitions (run.py:85-86, sample.py:94-99, play.py:61-62, draw.py:46); path validation (`Offered.refused`, run.py:207-232, against `known`, play.py:172-194, with different messages); "no run of the model" (common.py:229-232, draw.py:143-148); the edit-document header (common.py:219, study.py:57-60); `ENTRY` (common.py:26, paths.py:13); `name_of` (package.py:19-23, tools/catalogue.py:136-140).
- `compile` and `new` import `napkin.draw.style` (compile.py:121; new.py:142, 211), so the 12,813-line draw package is not optional. pyproject.toml:29 calls the wheel "the engine only" and lists draw and dynamics. `fmt` needs only `model.language.format`.
- Clean results: no command parses a removed flag (grep of napkin/ and tests/), and the documented flags match argparse. Only the JSON key `rate_guard_note` (run.py:521) is missing from docs/cli.md:192-194.

## 3. DEAD CODE / BACK-COMPAT TABLE

| Symbol | Path:line | Evidence of non-use | Who still references it | Safe to delete? |
|---|---|---|---|---|
| model/uncertain.py (whole file) | napkin/model/uncertain.py:1-166 | no importer in imports.json or by grep; `_NAMED` (123) and five helpers are uncalled even inside it | the docstring of napkin/model/__init__.py:7-9 | Yes |
| model/types.py (whole file) | napkin/model/types.py:1-117 | its only importer is model/uncertain.py:27 | nothing else | Yes, with the row above |
| distribution-texts.json | tests/fixtures/ | names tests/model/test_distribution_contracts.py, which does not exist | nothing | Yes |
| `LANGUAGE_VERSION`, `EVENT_TIME_TOLERANCE_H`, `RESERVED`, `COUNT`, `TIME`, `ENTERED`, `FIRING_VALUE`, `TYPED`, `freeze`, `thaw`, `DRAWN` | napkin/model/ir.py:23-108 | `grep -w` of each name finds no user | nothing | Yes |
| `_frozen_mapping` and its `copyreg` hook | napkin/model/ir.py:51-57 | program, configuration, side table and `Compiled` of examples/piano_tuners pickle without it | a side effect of importing `napkin.model.ir` | SUSPECTED yes; run the pool tests (`jobs=2`) first |
| `problems`, `support`, `central`, `_finite`, `TOTAL_TOLERANCE`; `beta`, `bernoulli`; the categorical branch of `quantile` | napkin/distributions.py:41-42, 56-110, 169-181, 185-193 | chance.py:36 imports only `FAMILIES`, `PERT_WEIGHT`, `quantile`; check.py:472-475 refuses both families; chance.py:220-245 draws categoricals itself | tests/engine/test_distributions.py; the dead uncertain.py | Yes (about 80 lines) |
| `elif name == 'beta'` in `described` | napkin/engine/timeline/chance.py:195-197 | the family cannot pass the check | nothing | Yes |
| `replicate_interval`, `spent`, `until_narrow`, `control_variate`, `TooManyPaths`, `every_path`, `weighted` | napkin/engine/estimators.py:39-48, 88-195 | `grep -w` over the repo | tests/engine/test_estimators.py (262 lines); docs/engine/README.md:448-456 | Yes (about 125 lines), with the doc lines |
| `report(model=<declared model>)` fallback | napkin/engine/report.py:193-201 | AST scan of 99 calls: no caller in napkin/ | tools/bench/measure.py:291, tools/evidence/trail.py:449, 19 test calls | Yes, after the edit of those 21 calls |
| `progress`, `cancel`, `Cancelled`, `_stop`, `POLL` | study.py:49-55, 87-146; uncertainty.py:128-129, 163-164; spread.py:47-48, 66-67; engine/__init__.py:16 | AST scan: no command, tool, notebook or scenario passes them | tests/engine/test_monte_carlo_study.py:255, tests/test_spread.py:139 | Yes, unless an interface is planned |
| `Family.refresh`, `Lines.refresh` | engine/timeline/family.py:336-342; lines.py:273-288 | the only `.refresh(` call in the repo is dynamics/field.py:152, on a `ComponentWay` | the docstring at family.py:15 | Yes |
| `ComponentWay.refresh`; `Run.prepare(now=True)`, `Run._now` | engine/timeline/component.py:556-560; run.py:942-995 | the engine calls `prepare(now=False)` (run.py:1043) | dynamics/field.py:152, 181; 3 engine test files | Only with F3 |
| brief key `method` | tools/publish/brief.py:50, 266-270, 280; tools/publish/__init__.py:215 | only "random" is accepted | 5 brief.toml files | Yes |
| `held(program=None)` branch | napkin/commands/run.py:188-189 | every other caller passes a program | tests/engine/test_worked_out_values.py:117 | Yes |
| export `instances`, model/views.py | napkin/__init__.py:76; napkin/model/views.py | no caller outside napkin/draw/things.py:207 | a docs example; tests/test_api.py | Move into draw |
| stale texts | napkin/model/__init__.py:7-9; distributions.py:6; docs/engine/README.md:448-456; pyproject.toml:29 | they describe modules or rules that no longer exist | | Rewrite |

## 4. CROSS-CUTTING OBSERVATIONS

- program/proofs.py (1,649 lines): `never_falls` has one production consumer, the lag gate at report.py:224, and `Lag` or `--lag` has no caller outside tests and two scenario tests. `reads` serves only the trail (F1). How much of proofs.py is worth keeping depends on the decision in F1.
- `store.closure` follows import statements, which forces the lazy export tables (F2) and the function-level imports throughout the commands. A declared list of engine files would remove both.
- The store keys a record by its request, so `everything=True` and `keys=...` are separate entries (F8): a study never reuses the record that the command just made.
- The text `napkin run` on iv_fluid_shortage takes 4.32 s against 0.66 s compile, 0.35 s run and 0.96 s report. I did not investigate the other 2.3 s (imports, `named`).
- tools/evidence/trail.py:454-455 applies the options of a run in its own `evidence(...)` and does not pass `options=` to `report()`: SUSPECTED second copy of that rule.
- scenarios/water_controls_wipe/ui/ is a web interface of one scenario, although CHANGELOG.md:154 says the workbench was removed.

## 5. NOT COVERED

- napkin/draw (by instruction), the internals of proofs.py beyond `reads`, and store.py.
- Timing of heat_wave_blackout: my background run was refused by the permission system, so I measured two catalogue models in the foreground only.
- No test was run. Every deletion is argued from reference searches; the `copyreg` hook is the one I could not prove safe.
- Test coverage of each command flag, and the numerical correctness of the dynamics package.
