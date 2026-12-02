# Review s1: the compiler

This page is the report of one reviewer of the [audit of December 2026](../README.md), as the
reviewer wrote it. The engine was at commit `3cefe5f`. The page is evidence, not a page of the
documentation: it does not follow the writing style of the project. A path that starts with
`scratch/` names a working file of the audit that the repository does not hold.

Reviewer `s1-model-frontend`: the model front end (`napkin/model`: lexer, parser, semantic analysis, lowering).

## 1. Area summary

The text path is: files -> `lex` -> `parse` (`nodes.File`) -> `semantic.declare` (`DeclaredModel`, a typed form) -> `lowering.lower` (drives the Python `Builder` of `program/build.py`) -> `program/check.check` -> `model/solvers.problems` -> `Program`. `compile.py` wraps it (side table, model hash, default run). An expression exists in three forms: parse node, typed form, core node with refs. Three diagnostic types are converted into one another: `Problem`, the dict `diagnostic` of `ModelError`, and `check.Diagnostic`. `semantic.py` is 43% of the area and is also the data model that `napkin/draw` reads.

Read completely: every file of `napkin/model` and `napkin/model/language` except `format.py` (skimmed), plus `program/check.py`. Read in part, to compare: `program/build.py`, `core/units.py`, `engine/timeline/declared.py`.

| File | Lines | File | Lines |
| --- | --- | --- | --- |
| semantic.py | 5,561 | compile.py | 245 |
| language/parse.py | 2,023 | support.py | 243 |
| solvers.py | 674 | language/modules.py | 186 |
| language/nodes.py | 641 | language/tables.py | 167 |
| lowering.py | 594 | uncertain.py | 166 |
| language/format.py | 481 | load.py | 159 |
| language/lex.py | 347 | types.py | 117 |
| runs.py | 313 | ir.py | 108 |
| evidence.py | 304 | language/evidence.py | 95 |
| library.py | 279 | identity, problems, views, `__init__` | 205 |
| **Total** | **12,908** | (to compare: program/check.py 1,788; build.py 1,331) | |

## 2. Top findings, ranked by impact

### F1. "One set of rules" is false: the program checker does not enforce units, types, cycles, distribution rules or solver forms (A, E; VERIFIED)

- The claim: `docs/compiler.md:294-295` "So a model text and a program that a test builds have one set of rules"; `:383-385` "`check.py` is the only place that states what an engine can rely on ... The checker refuses the same problems in a program that the builder makes."
- The code: `check_expr` (`check.py:414-433`) checks that names are bound, that no constant is `None`, and that each unit spelling exists. It compares no dimensions. The checker does own a dimensional inference (`expression_domain`, `check.py:1132-1137`, over `core/units.unit_of`), but only `lookup_key` (`:1153`) and `argument` (`:1187`) call it. `check.distribution` (`:472-500`) checks the family and the parameter count; the family rules exist only in `semantic.py:5321-5379`. Formula cycles are found only in `semantic.py` (`:2517-2531`, `Order` `:4922-5232`). `model/solvers.py` runs only from `lowering.py:119`; `Builder.finish` (`build.py:1032-1042`) runs `check.check` alone.

| Case (probe) | Text compiler | Builder + checker | Engine on the Builder program |
| --- | --- | --- | --- |
| `L + h` in a formula | refuses `unit` | accepts | runs, `failure=None` |
| initial value of another dimension | `unit` | accepts | runs, `failure=None` |
| a stage assigns `3 h` to an `L` state | `unit` | accepts | runs, `failure=None` |
| `after 3 L:` ; `exp(3 L)` | `unit` | accepts | runs, `failure=None` |
| yes/no `<` number ; `if number:` | `type` | accepts | runs, `failure=None` |
| two formulas that read each other | `cycle` | accepts | fails at run: "a formula that reads itself" |
| `uniform(5, 1)` ; `normal(5, sd -1)`, drawn | `distribution` | accepts | runs, `failure=None` |
| solver: strict `<`, `min` of an unknown, product of unknowns | `solver_form`, `nonlinear` | accepts | named failure at t=0 |
| solver constraint that reads no unknown | `participant` | accepts | runs, `failure=None` |
| request in `L` on a flow in `L/h` | `flow_units` | refuses `flow_units` | not run |

- Why it matters: about 111 test files of `tests/engine`, and `tools/bench`, make their programs with the Builder; production uses it once (`lowering.py:90`). A Builder program of the wrong dimension gives numbers with no failure, against "never a silently different answer".
- Change: make `program/check` the one owner of what an engine may rely on. (a) Call `expression_domain` with the expected domain at each expression site (about 200 lines added). (b) Move `model/solvers.py` to `program/` and call it from `Builder.finish` (674 lines moved). (c) Move the distribution rules beside `check.distribution` (60 lines moved). (d) Find formula cycles on the `Program`. Risk: medium; each Builder test that then fails is a finding. Guards: `tests/program/`, `tests/language/test_solvers.py`, and the examples whose text and Builder forms must give the same bytes (`tests/program/examples.py`).

### F2. 26 diagnostic codes are raised by both `semantic.py` and `check.py`; 92 structural refusal sites are written twice (A; VERIFIED) [question 2]

`semantic.py` has 274 refusal sites with 55 codes; `check.py` has 103 with 36. Of the 274, 181 use a code that the checker also raises; without `type`, `unit` and `unknown_name`, 92 remain.

| Rule | semantic.py | program/check.py |
| --- | --- | --- |
| names, collections, `where_live` | `path`, `name`, `step`, `keyed` :2028-2419 | `Resolver.resolve/start/step` :198-386, `fixed_test` :394-412 |
| writes (`fixed_write`, `readonly_write`, `result_write`, `assign_value`) | `assignment` :3501-3589 | `assign` :1230-1306 |
| `lifetime` | :3591-3631 | :1308-1361 |
| `local_order` (D14) | :3415-3435 | :952-963 |
| `range` | `interval`, `within` :2838-2879 | `closed_range` :655-669, `initial_range` :711-741 |
| `flow_end`, `parameter_end`, `flow_units` | `rate`, `store`, `flow` :3051-3141 | `flow`, `store`, `rate_unit` :818-900 |
| `priority_item` | `allocation` :3290-3336 | :779-798 |
| `solve_for` | `determined` :3868-3929 | :1394-1418 |
| `link_unset`, `no_value` | `complete` :4066-4094 | `member`, `value` :601-644 |
| `distribution`, `enum_member` | :2881-2973, :1512-1527 | :472-509 |
| `arguments` | `start` :3654-3679 (count only) | :1000-1013, `argument` :1182-1208 (types) |
| status fallback | :4332-4352 (code `status`) | :1433-1448 (code `status_fallback`) |
| `duplicate_name` | `check_names` :4841-4876, :3378-3386, :3745-3754 | `unique` :555-558 |
| fixed `.at(k)` member | `keyed` :2406-2418 | `lookup_key` :1143-1180 |

The cause is position: the checker speaks in origin paths, the front end in line and column. One mistake with two owners shows it (probe). A stage that assigns `3 h` to an `L` state gives "line 8 column 13: water is L, and this value is h". An argument `3 h` for an `L` parameter gives "line 10 column 0: setup[0]: the parameter amount expects L, and the argument gives time". A checker-only refusal (`two_writers`) names its second writer as `clinic.plan.step[0].do[1]`.

Can the text path keep only syntax, construction and locations? Not completely. Three things block it:
1. The language needs types to build a `Program`. `y = formula(a + b)` is legal text, while the Builder demands a type (`build.py:622-625`); a bare number takes the declared unit; an enum member is found from its place. Inference must run before construction.
2. About 850 lines handle what no `Program` holds: changes, options, runs, records, table cells, the setup scope.
3. `lowering._located` (`:213-222`) maps an origin to a line only.

What can go: once the side table carries line and column for each origin, and `_located` rewrites the origins inside a message (about 40 lines), the structural re-checks can leave `semantic.py`: about 350 to 400 lines and their message tests, plus `Order` (311 lines) if cycles move to the `Program`. A deeper merge (one inference over core nodes) would remove about 1,500 to 2,000 lines net. That figure is an estimate from reading (SUSPECTED), and the risk is high.

### F3. `semantic.py` is a god file: 5,561 lines, with one class `Resolver` of 3,560 lines and 121 methods (A; VERIFIED) [question 3]

| Responsibility, and seam | Lines | Size |
| --- | --- | --- |
| module docstring with "the full list of its rules" | 1-170 | 170 |
| data: unit table, 14 type classes, typed form, about 30 `Declared*` classes | 196-1250 | 1,050 |
| scopes, constants, set-up of the resolver, declared types | 1258-1529 | 270 |
| expression typing and unit inference | 1530-1991 | 460 |
| name and path resolution (`step`, :2151-2335, is one 185-line chain on the class of the base) | 1995-2499 | 505 |
| values, kinds, ranges, distributions | 2503-3039 | 537 |
| flows and endpoints | 3043-3371 | 329 |
| events, statements, lifetimes | 3375-3736 | 362 |
| solvers | 3740-3929 | 190 |
| members and CSV tables | 3933-4302 | 367 |
| model assembly | 4306-4453 | 148 |
| setup scope, done by rewriting the parse tree | 4457-4580 | 124 |
| changes, options, runs, names, notes | 4584-4919 | 335 |
| `Order`: the cycle graph of starting values | 4922-5232 | 311 |
| folding, cell fast path, distribution rules, messages | 5235-5561 | 327 |

- Eight modules of `napkin/draw` import the data part as their model (`notation.py:77`, `things.py:41`, `model_map.py:35`, and five more).
- Grown by repair: four separate devices against Python's recursion limit. `value`/`resolved` use `INLINE = 4` and `_Unresolved`, and resolve a value "again, from its start" (:2503-2586, "the audit's row 15"). The others are `walked` (:5235-5248), `solvers._Decision.settle` (`solvers.py:426-443`), and the chain flattening of `unary`/`binary` (:1703-1760) with the parser's depth guard (`parse.py:322-329`). Comments cite 44 rulings and audit rows.
- Change: split along the seams of the table (about 5,500 lines moved, none removed; low risk; guards `tests/language`, `tests/model`).

### F4. About 185 lines in five files recognise forms of language 0.0.1 only to refuse them (C; VERIFIED) [question 1]

| Old form | Where | Lines |
| --- | --- | --- |
| `^`, the vertical bar, `{`, `}` | lex.py:32-38, 240-244 | 12 |
| `none` | parse.py:45, 191-198, 573-574, 973-977 | 10 |
| output, let, var, versus, share, report (`RETIRED`) | parse.py:46-54, 955-960, 1140-1141 | 17 |
| `delayed(` | parse.py:61-66, 601-602 | 8 |
| `timescales` | parse.py:76-80, 1032-1033 | 7 |
| copies (`name: Template * 3`) | parse.py:93-96, 992-1002 | 15 |
| `role x` | parse.py:105-128 and five call sites | 34 |
| `is`; `within`; `size`; `chance(` | parse.py:351-354; 499-500, 1895-1898; 510-515; 595-600 | 22 |
| hyphen in a unit | parse.py:525-532, 898-902 | 13 |
| `at T:`; `assert initially` | parse.py:1445-1446; 1888-1893 | 8 |
| `sees` (parsed to a node, formatted, refused later) | parse.py:1128-1133; nodes.py:545-549; format.py:457-458; semantic.py:631-634, 4317-4318 | 22 |
| `.choose(...)`, `.diff(...)` | parse.py:70; semantic.py:625-630, 1591-1597 | 14 |

- Tests that pin them: about 30 cases, about 120 lines (`tests/language/test_parse.py:120-121, 166-180, 244-275, 356, 387-398`; `test_chance_and_actors.py:326-364`; `test_events.py:700-720`; `test_semantic.py:406`; `tests/model/test_copies_and_start.py:108-118`; `test_build.py:93-105`).
- The cover is partial. Of 42 old forms from `docs/language/changes.md`, 24 get the dedicated message and the others the generic `syntax`. `RETIRED['versus']` cannot fire on real old text: the old form ends a line with `versus manual` (`changes.md:140`), and the entry needs a line that starts with it. `let`, `var`, `versus` and `share` have no test. `parse.py:97-100` still lists `sees` as a valid line of an entity.
- Verdict. Delete what names a removed feature: about 150 lines and their tests. Keep about 30 lines as ordinary error reporting: `none` and `is` (habits from other languages), the hyphen and `^` in a unit, and `48h` (`parse.py:503-508`). The refusals are owner rulings (D4; changes 12, 15, 19, 23), so their removal needs the owner's word.
- Nothing else reads the old language. There is no reader of an old file layout, table form or edit-document shape. `SCHEMA_VERSION = '0.0.1'` (`napkin/__init__.py:61`) is a stale label; an old document is refused by its model hash (`runs.py:148-149`). The old unit notation (`a-b`, `a^n`; `core/units.py:185-188`, reached through `support.py:126-136`) lives only for evidence data: three unit files and four datum spellings in `scenarios/`, and no `.scn` file.

### F5. Dead code of the old compiler: `uncertain.py`, `types.py` and most of `ir.py`, about 360 lines (D; VERIFIED) [question 5]

Section 3 has the details. Negative results: the parser produces every node class of `nodes.py`; outside these three modules, every function and method of the files read has a production caller, except two that only tools or tests use; tests exercise all 88 diagnostic codes.

### F6. Solver rules live in three places, and the compile-time copy runs only for text (A, B, E; VERIFIED) [question 4]

`semantic.py:3740-3929` checks shape. `model/solvers.py` classifies each expression of a solver, on the lowered `Program`, as known, affine, convex or a relation, and finds two solvers in one connected set (`:483-657`). It transforms nothing. The engine refuses the same forms again at run time:

| Rule | model/solvers.py | engine/timeline/declared.py |
| --- | --- | --- |
| strict relation, `!=` | :295-298 | :848-850 |
| product of unknowns; division by one | :259-269 | :665, :669 |
| `min`, or another function, of an unknown | :340-342, :366-367 | :713-714 |
| disjunction; `not` of a relation | :314-315, :221-224 | :684, :653 |
| relation under a condition | :236-246, :289-294 | :695 |
| positive part negated, or on the large side | :225-226, :255-265, :299-307 | :590-596, :399-403 |
| lookup keyed by an unknown | :372-379 | :779, :793 |
| reads a rate that it does not determine | :471-477 | :755-760 |

- Does the compiler catch what the engine refuses? For form, yes. It cannot see a sign that only a run knows: `_sign` (`solvers.py:660-674`) reads literals. `minimize(w * max(0 h, care - outreach))` with `input weight = -1` compiles and fails at t=0 with "an objective that maximizes a positive part"; the words are wrong, since the model minimizes. The same weight in a constraint fails with "a positive part on the large side of a relation".
- The reverse gap: the engine accepts a relation under a known condition (a Builder program runs), which no text can write (`solver_form`).
- Change: F1(b); the engine then keeps only the refusals that a run alone can make. Whether a coefficient of a positive part must be a literal, or have a range from zero, is a language decision.

### F7. Origin paths are computed three times, and one rule sits in three places (A; VERIFIED)

- `lowering.py` (594 lines) copies each `Declared*` record into a `build.*` call.
- Origin names (`step[k]`, `do[k]`, `when[k]`, `case[k]`, `assert[k]`, `setup[k]`) are made independently in `semantic.py` (:3399, :3401, :3470, :3727, :4347, :4362, :4427), `build.py` (:1195-1235) and `language/evidence.py` (:65-73). `_located` joins them by string; a mismatch falls back silently to the parent part, or to line 0.
- The unit of a flow is inferred in `semantic.rate` (:3051-3066, "As the program's builder does") and in `build._flow_units` (:1159-1189), and checked in `check.rate_unit` (:883-900). The order of members is computed in `semantic.member_order` (:2424-2445) and in `Builder.table` (:976-987).
- Change: one function for origin names in `program/`, used by all three (about 40 lines saved).

### F8. Four readers of a unit spelling, in two notations (A, C; VERIFIED)

They are `semantic.Units` (:196-266), `build._compose` (:1116-1132), `core.units.UnitRegistry.factors` (old notation) and the header regex of `tables.py:31`. Change: one reader in `core`; convert the evidence data to `*` and `/`; delete the old notation (about 60 lines of `core/units.py`, and `support.py:126-136`).

### F9. Smaller items (A; VERIFIED)

- Regex readers stand beside the parser: `modules.py:27, 30` for `use` lines, and the cell fast path `semantic.py:5282-5301`. Fourteen number spellings gave the same result as the parser.
- A package has one global line number: each file is parsed behind `'\n' * offset` (`compile.py:168`). The parser stops at the first syntax problem; `semantic.py` reports all of its problems.

## 3. Dead code and backward compatibility

| Symbol | Path:line | Evidence of non-use | Who still references it | Safe to delete? |
| --- | --- | --- | --- | --- |
| module `uncertain` (166 lines) | napkin/model/uncertain.py | no import in napkin, tests, tools, scenarios, prototypes, examples | a doc string in tests/fixtures/distribution-texts.json:2; napkin/model/`__init__`.py:7-9 | yes |
| module `types` (117 lines) | napkin/model/types.py | sole importer is uncertain.py:27 | none | yes, with `uncertain` |
| fixture `distribution-texts.json` | tests/fixtures/ | names tests/model/test_distribution_contracts.py, which does not exist; no reader | none | yes |
| `LANGUAGE_VERSION = '0.0.1'` | ir.py:22 | no reference; the real one is program/artifact.py:59 (`'0.2.3'`) | none | yes |
| `EVENT_TIME_TOLERANCE_H`, `RESERVED`, `COUNT`, `TIME`, `ENTERED`, `FIRING_VALUE` | ir.py:23-27 | no reference outside ir.py | none | yes |
| `TYPED`, `freeze`, `thaw`, `DRAWN` | ir.py:61-108 | no reference; `TYPED` names a module that does not exist | none | yes |
| `copyreg.pickle(MappingProxyType, ...)` | ir.py:51-57 | `Program`, `Compiled`, `DeclaredModel` and a run record pickle without it (probe) | hidden user: `core.units.UnitRegistry` holds a mappingproxy (core/units.py:216) and does NOT pickle unless `ir` was imported (probe) | move it beside `UnitRegistry` first; I found no site that pickles one (SUSPECTED) |
| `basis_records`, `diagnostic`, `ModelError` | ir.py:30-48 | live | evidence.py, library.py, compile.py, tests | keep |
| `nodes.Sees`, its parser, writer and message | see F4 | removed feature (change 15); built only to be refused | test_chance_and_actors.py:326-364 | yes (owner ruling) |
| `CHOOSE`; `choose`, `diff` in `METHODS` | see F4 | same | test_events.py:700-703; test_semantic.py:406; test_parse.py:356 | yes (owner ruling) |
| `RETIRED` | parse.py:46-54 | `versus` unreachable for real old text; `let`, `var`, `versus`, `share` untested | test_parse.py:388-389 | yes |
| `DELAYED`, `TIMESCALES`, `COPIES`, `ROLES`, `WRAPPER`, `PICTURES`, `is_role`; `chance(`, `size`, `within`, `at T:`, `assert initially` | see F4 | removed features | the tests listed in F4 | yes (changes 12, 19, 23) |
| `GONE` for the vertical bar, `{`, `}` | lex.py:32-38, 240-244 | the generic `character` code follows at :245-247 | test_parse.py:120-121 | yes; keep `^` |
| `NONE`, `is`, hyphen and `^` in a unit | parse.py:45, 351-354, 525-532, 898-902 | ordinary error reporting | tests | keep |
| `SCHEMA_VERSION = '0.0.1'` | napkin/`__init__`.py:61; schema/edits.schema.json:8 | a label; no reader of another shape | CHANGELOG.md:124-126 | keep (not a shim) |
| old unit notation `a-b`, `a^n` | core/units.py:185-188; support.py:126-136 | no `.scn` file uses it | three unit files and four datum spellings in scenarios/ | after that data is converted |
| `unused_shared_records` | library.py:252-279 | no caller in napkin/ | scenarios/tests/test_catalogue.py:12, 122 (tests only) | move to tests |
| `catalogue_root` | library.py:50-57 | no caller in napkin/ | tools/evidence/integrate.py:61, 529 (tools only) | move to tools |

## 4. Cross-cutting observations

- **program and core.** `check.py` holds two exact folders (`self.literals`, :1175, and `_exact`, :1746-1781). `core/units.unit_of` (`core/units.py:318-548`) is a second complete dimensional inference beside `semantic.py`; `build._node_type` (:574-587) is a third, minimal one.
- **engine.** A Builder program with an invalid distribution runs with no failure, so the engine checks no distribution parameters at a draw. The engine finds formula cycles again at run time, and `Former` repeats `model/solvers.py`.
- **tests.** The engine's tests rest largely on Builder programs that no check of units or types has seen. F1 will show how many depend on that.
- **draw.** `napkin/draw` imports the typed form from `semantic.py`; a split or a cut of that form must keep it.
- **docs.** `docs/compiler.md:54-55` ("no later step makes them again") contradicts `:383-385`. `napkin/model/__init__.py:7-9` names an `analysis/` folder that no longer exists. The docstring of `support.py` defines its rule by `docs/language.md` at commit 8488047, a file that is gone. `docs/known-issues.md` has no row about the front end.
- A vulture run over `napkin`, `tests` and `tools` is in `scratch/work/s1-model-frontend/vulture.log` (most hits are in `engine/solve/kept.py` and `engine/continuous/highs.py`).

## 5. Not covered

- `language/format.py` was skimmed for dead code only. `program/build.py` lines 1-930 were outlined, not read. `program/refs.py`, `parts.py` and `proofs.py` were not read.
- The walkers of `model/evidence.py` were read, but not compared with `tools/evidence`.
- There was no coverage run. The line estimates of F2 and F4 come from reading, not from a trial deletion.
- The tests of the front end were searched, not read.
- Whether any site pickles a `UnitRegistry` was checked only by a search for `pickle` in `napkin/`.

The probe scripts (`*_probe.py`, `old_forms.py`, `codes.py`, `overlap.py`) are in `scratch/work/s1-model-frontend/`. The running notes are in `scratch/notes/s1-model-frontend.md`.
