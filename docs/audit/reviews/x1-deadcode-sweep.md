# Review x1: dead code and compatibility in the whole package

This page is the report of one reviewer of the [audit of December 2026](../README.md), as the
reviewer wrote it. The engine was at commit `3cefe5f`. The page is evidence, not a page of the
documentation: it does not follow the writing style of the project. A path that starts with
`scratch/` names a working file of the audit that the repository does not hold.

## 1. Area summary

I swept `napkin/` (77.4k lines) with an AST index of all 697 tracked Python files, reachability in tiers (the `napkin` command, the public API, tools, tests) and a whole-repo `git grep -w` for every item reported. I then ran the evidence of each top finding a second time. Coverage only supplied leads.

The owner's clarification is applied: **list 1** holds what no valid model can reach through any entry point (no caller, no importer, or a branch that cannot be taken). **List 2** holds what valid models can reach but only tests reach today; it is not a delete list.

The package is tight. List 1 is about 1,200 lines of Python (1.5%) plus one 1,112-line JSON schema; 108 of those lines, the estimators, are listed in a current doc and need the owner's ruling. Only one branch tests a module-level constant (`LEDGER_PROBE`), there is no star import, and no version shim is live. The larger result is list 2.

| Sub-package | Lines | List 1 (delete candidates) | Largest items |
| --- | --- | --- | --- |
| engine | 33,496 | about 490 (108 need a ruling) | `solvers.py` 273, `estimators.py` 108, solve `Problem` 44 |
| model | 12,908 | about 330, plus 36 to move | `uncertain.py` 166, `types.py` 117, `ir.py` 43 |
| core | 4,901 | about 200, plus 72 to move | `Foreign` nodes and their handlers 157, text helpers 38 |
| top-level modules | 1,756 | about 135 | `distributions.py` 70, `expressions.py` 59 |
| program | 7,588 | about 35 | `record.KINDS` 20, `Checkpoint.edit(key=)` 12 |
| schema | JSON | 1,112 | `report.schema.json` |
| commands | 2,362 | 0 | none |
| dynamics | 1,558 | 0 | whole package is public API that only tests use (list 2) |
| draw | 12,813 | not swept | vulture leads only |

## 2. Top findings, ranked by removable lines

**F1. `napkin/schema/report.schema.json` is an orphan (1,112 lines). Category D/C. VERIFIED.**
`napkin/model/load.py:126` lists it (`SCHEMAS = ('library', 'scenario-units', 'edits', 'report')`), so lines 127-128 read and parse it at every import of the compiler. Nothing validates against it: the only `schema_errors` calls name `'library'`, `'scenario-units'` and `'edits'`. Its required keys `library_hash` and `effective_edits` occur in no file of `napkin/` or `tools/`. Two tests pin it: `tests/engine/test_release.py:37-41` checks its version constant, and `tests/evidence/test_evidence_tools.py:479-484` checks that the shipped schema files are exactly `SCHEMAS`. It describes the report document of the package before the rewrite (`CHANGELOG.md:130-133`). Delete it and its entry in `SCHEMAS`.

**F2. `napkin/engine/solvers.py`: 273 of 378 lines are an abandoned solver comparison. Category D. VERIFIED.**
Production imports two functions, `radau_rate` and `retry_shorter` (`continuous/integrate.py:18`, `continuous/rate_guard.py:22`), and builds `Radau` itself (`integrate.py:513`, `timeline/declared.py:1833`, `timeline/sparse.py:1663`). So the module's own docstring (lines 5-6) is wrong that "the engine and the comparison of solvers read every solver in one way". The adapter interface (`Step`, `Run`, `RadauRate`, `_Counted`, `_RadauRun`, `ScipyRadau`, `_candidates`, `ADAPTERS`, `SolverFailure`; 99 lines) is called only by `tests/engine/test_solver_adapters.py` (421 lines). The SUNDIALS path (`Polynomial`, `_chebyshev`, `_CvodeRun`, `SundialsBdf`; lines 185-365, 173 lines) cannot run here: `sundials4py` is not installed and is no dependency (`docs/design/README.md:157`: "An optional adapter ... It is not a dependency"), and no setting selects an adapter. `DEFAULT` (line 378) has no reference. Keep the two functions (the file shrinks from 378 lines to about 35); delete the rest with its test and the two doc lines that describe it (`docs/design/README.md:157`, `docs/engine/verification.md:108`).

**F3. Leftovers of the old compiler in `napkin/model` (326 lines), with a hidden coupling. Category D and E. VERIFIED.**
`model/uncertain.py` (166 lines) has no importer. `model/types.py` (117 lines) is imported only by `uncertain.py:27`. In `model/ir.py`, only `basis_records`, `diagnostic` and `ModelError` are used; `LANGUAGE_VERSION = '0.0.1'`, `freeze`, `thaw`, `DRAWN`, `TYPED = 'napkin.model.structure'` (a module that does not exist) and nine more names have no reference (43 lines). `model/__init__.py:7-9` still says that `ir`, `views`, `uncertain` and `analysis/` "hold work of the old compiler that a later stage ports"; `analysis/` does not exist, and `views.py` is now a live 28-line module (`napkin.instances`).
Bug risk, shown by running it: `ir.py:57`, `copyreg.pickle(MappingProxyType, ...)`, is what makes `core.units.UnitRegistry` picklable (`units.py:216` wraps its table in a `MappingProxyType`). Without importing `napkin.model.ir`, `pickle.dumps` of a registry raises `TypeError: cannot pickle 'mappingproxy' object`. Move that line into `core/units.py` before deleting anything.

**F4. `core/expr.py` keeps a Python-text reader and a `Foreign` node kind that no program can hold (about 195 lines dead, 72 to move). Category C/D. VERIFIED statically.**
The docstring (`expr.py:28-31`) says `read` reads "an expression text of today's structures" and that an unsupported part "fails when its value is asked, as it does today". A `Foreign` node is made only by `expr.foreign` (lines 295-310), which only `of_tree` calls, which only the text reader and the `Foreign` handlers call. No module of `napkin/model` or `napkin/program` calls the reader. `program/canonical.py:55-56` raises `TypeError('no node of a program: ...')` for any other node kind, so a program holding one has no bytes, no hash and no model identity.
Production reads exactly one text: `ZERO = nodes.read('0')` (`continuous/integrate.py:25`). The eight other `nodes.read(...)` calls (`integrate.py:737, 785, 1250`; `kernels.py:209, 257, 286, 403, 566`) receive nodes: `timeline/component.py:396` builds `computed[name] = {'expr': node}`, a one-key dict that is itself residue of the old dict structures. Supporting run: `napkin run` on 24 shipped models read only `'0'` and made no `Foreign` node.
Dead: `Foreign`, `foreign`, `_foreign_again`, `_tree_names`, `outside` (no reference at all), `_foreign_level` (67 lines); the handlers `evaluation._foreign` (545-569), `intervals._foreign` with `_unknown_call` (677-704; its unknown-function part is SUSPECTED), `units._foreign` (502-517) and the arms in `faces.py:63-67, 85-92`, `arrays.py:113`, `timeline/sparse.py:338`, `program/proofs.py:193` (about 90 lines). Test-only: `parse`, `parts`, `limited`, `LISTED` (38 lines). The reader itself (`symbol`, `of_tree`, `_of_text`, `_read`; 72 lines) is a test helper: tests refer to `expr.read` 222 times. Move it under `tests/`, make an unsupported form an error there, and reword `expressions.py:40`, the one message that sends a caller to `napkin.core.expr.read` (the entries of `expressions.py` already refuse a text, lines 43-46).

**F5. Functions that only unit tests call, living in production modules (about 335 lines). Category D. VERIFIED.**
No production caller exists for any of these, so no model can reach them.
- `engine/estimators.py`: `replicate_interval`, `spent`, `until_narrow`, `control_variate`, `TooManyPaths`, `every_path`, `weighted` (108 lines). Production (`expectations.py:76, 84`) uses only `mean_interval` and `quantile_interval`. `docs/engine/README.md:448-456` still lists the stopping rule and the every-path expectation and says the Python API and command pages "tell how to use them"; neither page mentions them. `replicate_interval` and `control_variate` appear only in `CHANGELOG.md:188-190`. This needs the owner's ruling: wire and document them, or delete them with `tests/engine/test_estimators.py`.
- `distributions.py`: `problems`, `support`, `central`, `_finite`, `_mass`, `TOTAL_TOLERANCE` (70 lines); used by the dead `uncertain.py` and the distribution tests.
- `expressions.py`: `Expression`, `compile_expression`, `infer`, `validate_domains`, `domain_prover` (59 lines); the module's `__all__` (lines 19-37) lists them, but nothing exports or documents them. `tools/bench/measure.py:52-59` names three of them as strings in a stale profile table.
- `engine/solve/problem.py`: `column` has no reference; `row`, `equal`, `at_most`, `at_least`, `positive_part`, `maximize`, `claims` (41 lines) are called only by `tests/engine/solve`. The one production `Problem` (`declared.py:263`) uses six other methods (`unknown`, `rows`, `positive_parts`, `minimize`, `claim`, `arrays`). Over a dozen test files build their problems with the conveniences; rewriting them is the cost.
- Small: `Plan.expanded_ever` (`plan.py:1561`), three `booked_through` properties (`way.py:124, 173`; `sparse.py:1410`), `kernels.Segment` (`kernels.py:64-69`, no reference), `Network.flow_index` (`component.py:105`, never read), `Vector.derived` (`sparse.py:207`, no caller), `record.KINDS` (`program/record.py:83-102`, read by one test, enforced nowhere), `store.current`, `runs.LEVELS`, `Unit.dims`, `units._PARTS`.

**F6. Backward-compatibility shims. Category C.**
- `engine/report.py:190-201` (VERIFIED): `report(..., model=None, options=(), *, table=None)` accepts three shapes. The docstring says "The legacy `model` argument also accepts a declared model"; the code says "Older callers supply a declared model" and imports the compiler into the engine (`from ..model.lowering import side_table`). Production still uses the legacy keyword (`spread.py:63` to `uncertainty.py:150`) but with a side table. A declared model is passed only by `tools/bench/measure.py:291`, `tools/evidence/trail.py:448` and 19 test calls. Keep `table` only.
- "Older checkpoints" (SUSPECTED dead): a checkpoint names the SHA-256 of every engine source file (`timeline/checkpoints.py:56-75`), and `timeline/__init__.py:76-79` and `session.py:158-161` refuse any other version. So `Stocks.restore_missing` (`stocks.py:203-223`, "Older checkpoints posted some stocks lazily"; lines 212 and 215-222 never ran in the everyday tests; `docs/engine/owners.md:129` still says that it "opens the ledgers of older checkpoints") and `stops = ()  # older checkpoints identify only their current stop` (`program/checkpoint.py:183`) can serve no older checkpoint.
- "Older records" (VERIFIED mismatch): `program/record.py:68-69` promises a fallback for records without check times; `record.py:396-398` raises `ValueError` instead.
- Retired words of language 0.0.1 (`lex.py:32-38` `GONE`; `parse.py:46-54` `RETIRED`, `DELAYED`, `TIMESCALES`, `COPIES`; about 60 lines) are deliberate hints, exercised by `tests/language/test_parse.py`. Delete them only if the owner no longer wants the hints.
- `CHANGELOG.md:284-285` ("still in `napkin.engine.runtime`") is clean: no such module or alias remains.

**F7. Test and benchmark hooks in production code. Category D. VERIFIED.**
See the table in section 3.

**F8. Options that nothing sets. Category D/A. VERIFIED.**
Of the scalar settings in `program/config.py`, production sets only `Numerics.max_step` (from the model's `resolution`, `model/compile.py:138`) and `rtol`/`atol_factor` when a record is replayed (`timeline/record.py:1958`). `Limits`, `Budgets`, `Numerics.max_evaluations`, `Numerics.crossing` and `Request.pieces` have no production setter, no command flag and no language statement; tests set them, and `tools/verify.py:253` sets `pieces`. The language pages present them as settings ("The configuration of a run can set each one", `docs/language/events.md:514`; `flows-and-solvers.md:582`), so they are knobs that only a Python caller can turn: a model file cannot ask for more than 1,000 rounds. One reader does not follow the setting: `timeline/record.py:2248` takes `Numerics().atol_factor`, the default, beside `self.plan.numerics.crossing` (line 2234; SUSPECTED defect). `Budgets.newton_steps` and `qp_iterations` are set through a configuration by nobody, tests included. Twelve parameters are passed by no call in the repository, tests included (table in section 3). `Checkpoint.edit(key=True)` and its helper `_key` (`program/checkpoint.py:185-192, 217-225`) appear only in `docs/engine/README.md:385`.

**F9. What only tests reach today (list 2; coverage risk, not deletion).**
- No tracked model outside `tests/` contains the word `solver` or a route `<->` (28 `.scn` files). The declared-solver way (`timeline/declared.py`, 2,406 lines) and the solve library (`engine/solve/`, 2,300 lines, imported only by `declared.py`, `saved.py` and two helpers in `selection.py`) are exercised only by synthetic tests (83 test files), as are the compiler's solver checks (`model/solvers.py`).
- Never executed by the everyday tests, although live code calls them: `Recorder._reduction` (`record.py:1252-1310`) with `collections.py:373-455` (142 lines), `RateGuard._order` with `Comparisons.band_interval` (45), `repayment_certificate` (`kernels.py:462`, 28), `commands/common.py:137 unreadable` (21), `Ways.monotone` (15).
- Public API that only tests use: `napkin.dynamics` (1,558 lines; the only caller of `refresh` on three way classes and of `sampling.stream`); the reader of the documented artifact file (`artifact.loads` and `load`, `canonical.decode`; 235 lines; `docs/compiler.md:516-561`), while the run store keeps its programs as pickles (`store.py:428, 445`); `timeline.resume`, whose three refusals `Session.restored` repeats (`session.py:156-162`); `load_package`; `proofs.never_falls` and `proofs.reads` (`docs/compiler.md:504-506`; production builds `Proofs` itself, `report.py:214`); and `progress`/`cancel`, threaded through four layers of the study functions.
- Through the command, sampling reaches a draw in two example models only: `napkin sample` printed "Its samples draw nothing" (`commands/sample.py:302`) for 21 of the 23 shipped models that it ran.
- Tools only: `store.verify` (`store.py:586-612`, 27 lines) is called by `tools/check.py:120` and `tests/test_store.py`.

## 3. Tables

### List 1: delete candidates

| Symbol | Path:line | Lines | Evidence of non-use | Who still references it | Safe to delete? |
| --- | --- | --- | --- | --- | --- |
| `report.schema.json` | `napkin/schema/` | 1,112 | no validator call | two tests | yes |
| Solver adapters and SUNDIALS | `engine/solvers.py:55-93, 103-113, 130-378` | 273 | F2 | one test file, two doc lines | yes, with the test |
| `uncertain.py`, `types.py` | `napkin/model/` | 283 | no importer | none | yes |
| `ir.py` dead names | `model/ir.py:22-27, 61-108` | 43 | no reference | none | yes, after moving line 57 |
| `Foreign` kind and handlers | `core/expr.py`, `evaluation.py:545`, `intervals.py:677`, `units.py:502`, `faces.py:63` | 157 | F4 | about 6 test files | yes |
| `expr.parse`, `parts`, `limited`, `LISTED` | `core/expr.py:74, 384-444` | 38 | tests only | tests | yes |
| Text reader | `core/expr.py:320-402, 447-451` | 72 | one literal in production | 222 references in tests | move to `tests/` |
| Estimators | `engine/estimators.py:39-48, 88-195` | 108 | tests only | `test_estimators.py`; `docs/engine/README.md:448-456` | owner's ruling (F5) |
| Distribution checks | `distributions.py:49-117, 185-193` | 70 | tests only | `test_distributions.py` | yes |
| Expression entries | `expressions.py:54-92, 143-149, 186-202` | 59 | tests only | `test_contracts.py` | yes |
| `Problem` conveniences | `engine/solve/problem.py:91-230` | 44 | tests only | `tests/engine/solve` | yes |
| Small engine items | F5 | 29 | no reference, or one test | 4 tests | yes |
| Six `Work` counters | `engine/solve/solver.py:76-85` | 13 | written, never read | none | yes |
| `record.KINDS` | `program/record.py:83-102` | 20 | read by one test, enforced nowhere | `tests/program/test_examples.py` | yes |
| `Checkpoint.edit(key=)`, `_key` | `program/checkpoint.py:185, 217` | 12 | docs only | `docs/engine/README.md:385` | yes, fix the doc |
| Legacy `model` argument | `engine/report.py:190-201` | 6 | no production declared model | 2 tools, 19 tests | yes, after updating callers |
| `catalogue_root`, `unused_shared_records` | `model/library.py:50, 252` | 36 | tools or catalogue test only | 1 tool, 1 test | move out of `napkin/` |
| `restore_missing` tail | `engine/timeline/stocks.py:212-222` | 8 to 21 | version check; never executed | none | SUSPECTED |

### Parameters that no call passes (whole repository)

`Way.advance(record=)` (`way.py:198`), `Breaks(passing=)` (`checkpoints.py:118`), `Placements(levels=)` (`contacts.py:10`), `Family.begin(t=)` (`family.py:329`), `Lines.begin(t=)` (`lines.py:259`), `Stepped.name_at(incoming=)` (`run.py:140`), `Triggers._atoms(positive=)` (`triggers.py:536`), `Classifier.proven_zero(assumptions=)` (`kernels.py:205`), `_fitted_one(name=)` (`record.py:373`), `record.named(plan=)` (`record.py:1909`), `Plan.project(origin=)` (`plan.py:2531`), `store.verify(rng=)` (`store.py:586`). `confidence=0.95` is never changed by production. `ops.handlers(unsupported=)` is passed only by a test.

### Hooks

| Hook | Path:line | Readers |
| --- | --- | --- |
| `LEDGER_PROBE`, `probed()` ("Test-only ... Zero in every real run") | `timeline/stocks.py:31-51`; called at `run.py:611`, `stocks.py:694` | 2 engine tests, 3 scenario tests; `docs/engine/verification.md:86-95` |
| `Work.programs`, `renewals`, `superlu`, `methods`; `Answer.work`, `Answer.optima` | `engine/solve/solver.py:76-96` | `tests/engine/solve` only |
| `store.counts` | `store.py:90, 575, 579` | 4 test files |
| Return value of `post_stock` | `timeline/stocks.py:257-264` | `tools/bench/port_benchmark.py:151-156`, one test; production callers ignore it |
| Environment variables | `store.py:105, 113, 335, 502` only | `NAPKIN_STORE`, `XDG_CACHE_HOME`, `NAPKIN_STORE_LIMIT`, two CPU variables |

## 4. Cross-cutting observations

- Because a checkpoint and a stored run are keyed by a hash of the engine's source, any edit invalidates both. Every "older checkpoint" or "older record" path is therefore unreachable in practice, and the owner can state that as a rule.
- Tests and the benchmark pin private names. Tests patch `plan.LIMIT` 23 times and `Plan.connect` 17 times; `tools/bench/port_benchmark.py:146-205` wraps eleven engine methods by name. This raises the cost of any refactoring.
- The engine imports the compiler in three places (`report.py:199`, `study.py:43-44`).
- `napkin.engine` exports five names through its lazy table that nothing imports through it (`Cancelled`, `SimulationError`, `paused`, `resume`, `run_all`).
- 91 committed result files (`runs.json`, `runs.csv`, `methods.md` and two review files) are no longer written by the publisher (`CHANGELOG.md:90-91`); `tools/compare.py:16, 107` still reads the old `runs.json`. `.gitignore` lists `/prototypes/` although 30 files there are tracked.

## 5. Not covered

- `napkin/draw` (12.8k lines) was not swept. Four vulture leads were checked: `Box.overlaps` (`layout.py:333`), `notation.to_json` (567) and `notation.keys_of` (668) are called only by tests; `Box.contains` (`layout.py:339`) has no caller.
- Class members with common names cannot be proven dead by name; for them there are only coverage leads.
- The parameter analysis matches calls by name, so a parameter that shares its name with a live one of another function can hide. Checked and live: `Plan._dynamic(keep=, by=)` (through star arguments), `Record.entries(part=)` (scenario tests and one benchmark), and the keywords of `departure.settle` and `Network.__init__`.
- Coverage is the everyday tier only (13,509 tests); the `deep` tests and the catalogue tests are not in it.
- The coverage run of the 25 shipped models through the command (`compile`, `run`, `draw` and `sample`; not `play`) finished: 100 commands (log: `scratch/work/x1-deadcode-sweep/prodcov.log`). The base water package prints 490 `unused_evidence` errors when it is compiled on its own, and the `run` and the `sample` of the prototype each hit the 600-second limit. 525 of the 1,481 engine functions that any run executed (8,301 of 26,335 function lines) ran only in tests. The largest shares are `timeline/declared.py` (2,035 lines) and, because `play` is not in the job, `timeline/saved.py` (933). The list is in `scratch/work/x1-deadcode-sweep/tests_only_executed.txt`.
- The overlap of `tools/compare.py` and `tools/verify.py` is suspected only.

Overflow detail is in the notes file `scratch/notes/x1-deadcode-sweep.md` (checkpoints 1 to 7) and the full inventory, 49 rows with evidence, is in `scratch/work/x1-deadcode-sweep/inventory.tsv`.
