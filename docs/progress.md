# The repair of the engine: progress

This page records the state of the repair that follows the [audit of December 2026](audit/README.md).
The repair fixes each defect of the audit and keeps one implementation of each mechanism of the engine.
The owner decided the rules of sharing, the level of a stock, the rest on a switch, resume, the bands of
comparisons, HiGHS, the public interfaces and the old syntax on 2026-12-03.
[The decisions](design/decisions.md) record these rulings from change 36.

## How the repair works

- Each package of work has one goal and one owner of each file.
- A package is a refactor (R) or a change of answers (A). A refactor keeps each result of
  `tools/verify.py --exact` identical. A change of answers has one commit, and that commit lists each
  changed case and the mathematics that proves the new answer.
- Up to three packages run at the same time, in one wave. A wave ends with the everyday tests and one
  run of `tools/verify.py --set all`, which also checks the invariants of each case.

## The packages

| Wave | Package | Goal | Type | State |
| --- | --- | --- | --- | --- |
| 0 | V1 | One engine digest. The tools for the repair: invariants, the list of changed cases, the tests of a change | R | Merged (e18f4c9) |
| 0 | V2 | A supported choice of method. Named failures. Each refusal of a run is a failure | R, A | Merged (6fc7008) |
| 0 | V3 | Correct references. The reproductions of the audit as tests. The rulings in the documents | Tests, docs | Merged (9a4d2ab) |
| 0 | H1 | `highspy` in place of the private parts of SciPy | R | Merged (fe30184) |
| 0 | V4 | A differential test across the methods | Tests | Merged (0cac95e) |
| 1 | R1, E1, F1 | Sparse sees each change. The reference of rule E and its census. Removal of dead code | A, tests, R | Merged: R1 (b3ca6a0), F1 (9ebce38), E1 (a06d5a0). [The census of rule E](audit/rule-e-census.md): no case of `tools/verify.py` changes, and each problem has one fixed point |
| 2 | N1, N2, P1, F2 | One module of tolerances. One band for a bound. Commands and store. One program checker | R, A | Merged: N1 (b87e85c), P1 (cf9a6b0), F2 (a77bac5), N2 (3296993) |
| 3 | L1, S1, F3 | One interface of a method. One builder of selections. One resolver of paths | R, A | Merged: F3 (75c5f29), S1 (9c08ee2), L1 (d3743ca) |
| 4 | L2, S2, F4 | One integration loop. A new HiGHS instance for each solve. One fold of the core | A, R | Merged: F4 (762caf2), S2 (bb41436, its fix 84ba108), L2 in three parts (e19cfe7: Sparse on the loop, the step cap; 4278eec: Component on the loop, the cheaper reads of the cap; 0bb6275: MovingDeclared on the loop), and its fourth (6cdc7ef): each moving way declares the state of its step, and its solver starts again from it at each moment, so a checkpoint resumes bit for bit; then its fix of the step cap (c23ba6b) and its last part (f629a6d): a declared solver follows the moving sets whose rates it reads. L2 makes the restart at each moment cheaper |
| 5 | L3, A1, F5 | Component as a closed form. One adapter of SciPy. One collection | A, R | Merged: F5 (f372be5), early; its lines of `sparse.py` and `component.py` follow L2. L3 (037f071): Component takes every directed set whose rates move, and each segment decides its closed form; the limit of 150 stocks goes. A1 (541a48e): one adapter holds the private parts of SciPy, with its contract test. F5b (2803a9c): Sparse and Component read their collections through the one Collection object, and the plan's views of the reads by kind go |
| 6 | D2, DY1, F6 | One level of a stock. `napkin.dynamics` on public interfaces. Bands at compile time | R, A | Merged: F6 in part (9b1f334, early): the plan reads checked paths; F6b (9fab52f) and F6c (5e26c2a): each floor comes from the program and its declared scales, once for each plan, and reads no value of the run. DY1 (f8ebe4a): `napkin.dynamics` reads the engine through one module. D2 (a225b15): each stock has one level, the float of its method; the books check each contact and each step, and a stock held on its bound reads its bound. Its follow-up D2f (27ca5b5): a move, an assignment or a contact that misses its bound only by the roundoff of its floats goes on, where the band of the stock alone stopped it. Its second follow-up D2g (884946c): a start value and the retirement of a store take the same band; the slack of the integrator tests no bound |
| 7 | E2, D2c, F7 | Rule E of sharing. Removal of the ledger. Rules of declared solvers once | R, A | Merged: F7 (475b434), early: it needs only F3; the first step of E2 (7dd91cc), early: every copy of local sharing calls one `share`. D2c (2558034): the exact ledger is deleted, 1,456 lines of `napkin/`. Rule E, the second step of E2 (2271a35): each point shares by its own allocation, and a claim gets the least offer of its points; the changed cases are those of the census of E1. Open: on the deep seeds of the random sharing tests, 38 of 6,000 networks disagree with the oracle at 2271a35 (28 stops where the oracle has one answer, 5 stops past a bound, 3 other values, 2 searches of the oracle); the fourth step of E2 fixes them. The third step of E2 (cf760c8) deletes what rule E left without a reader and states two rulings of rule E (the least raise, the greatest state). The fourth step of E2 runs: an exact search of the parts that are not a forest, and rule T out of the declared solvers |
| 8 | C1, X1 | One locator of crossings. One serializer and checkpoint | A, R | Merged: the first part of X1 (5f54601), one serializer (canonical bytes) for the program file, the checkpoint and the store, and a checkpoint file of the program, the run and the saved state. Running: the second part of X1 (one fitter, one reader of a record); C1, beside the last steps of E2, whose files it does not touch |
| 9 | C2, M1 | Surfaces and the rest on a switch. Moments touch only what changed | A, R | Merged early, from M1's notes: SP (cc6a98a), a moment that changes no part of a moving way keeps the rest of its step, as declared state, so a resumed run stays bit for bit; jackson:early takes 4.1 s, from 11.0 s. The rest waits |
| 10 | Z1, Z2, F8 | An immutable plan and resume without replay. Kinds, guards and documents | R | Merged: the first part of Z2 (67c7605), early: one export helper and the public names of the notebook, the contributing guide, a release check on Python 3.12, one code and one message for each refusal of a part of a solver. The rest waits |

## The checks of each wave

| Wave | Head | Everyday tests | `tools/verify.py --set all` |
| --- | --- | --- | --- |
| 0 | 30a2d3b | 13,896 passed, 4 skipped, 49 strict xfails | 258 of 258 cases agree with the start (c7c23b2). No case breaks a rule of a record. |
| 1 | 0c0aaba | 13,768 passed, 4 skipped, 37 strict xfails | 258 of 258 cases agree with wave 0 (30a2d3b). No case breaks a rule of a record. |
| 2 | 3296993 | 13,799 passed, 4 skipped, 36 strict xfails | 244 of 258 cases agree with wave 1 (0c0aaba). The other 14, `heat_wave_blackout` and its variants and `prototype@0.5y`, read their values at moved times, as the change of answers of N2 lists. No case breaks a rule of a record. |
| 3 | d3743ca | 13,892 passed, 4 skipped, 38 strict xfails. Five tests of a closed pipe failed: since S1, the message of a ring named the closed pipe as a flow of its part. Fixed in 35c800f | 257 of 258 cases agree with wave 2 (3296993). The other, `prototype@0.5y`, reads its values at moved times, as the change of answers of S1 lists. Two checkpoints save their state in the new form of L1. No case breaks a rule of a record. |
| 4, first part | bb41436 | 13,707 passed, 4 skipped, 39 strict xfails. Four tests of `test_allocation_bound_band.py` failed on the declared methods: since S2, an answer can break a hard capacity, or the bound of a held store, by 1e-12, below the feasibility tolerance of HiGHS. Fixed by S2 in 84ba108 (the solve library mends a basis whose exact vertex breaks its program): the four tests and the 4,656 tests that guard the solve library pass | 257 of 258 cases agree with the first part of L2 alone (2061a62): `prototype@0.5y` reads its values at moved times, as the change of answers of S2 lists. L2 and S2 change only their own cases. No case breaks a rule of a record. |
| 4, second part | 4278eec | 13,767 passed, 4 skipped, 16 strict xfails: the second part of L2 removed 23 (the refusals of audit 3.3, the refused seeds of `test_clock_moments.py`, the stops at the start of a step) | 238 of 258 cases agree with the first part (bb41436). The other 20, `cyber_learning_loop` and its variants, four variants of `heat_wave_blackout`, `example:reservoir` and `fixture:sparse_tank@break`, read their values at more times, since the steps of the loop are check times of the record. At the times that both read, their values agree within 1.5e-11. In `example:reservoir` the operator decides at 39.99999999999999 h, the float of the closed form 40 h. Against L2 alone (b10fd56), only the cases of S2 differ. No case breaks a rule of a record. The whole set runs in 1,576 s, from 1,748 s. |
| 5, with F6b and the third part of L2 | 0bb6275 | 13,779 passed, 4 skipped, 16 strict xfails. The catalogue: 41 passed, 1 skipped | 257 of 258 cases agree with wave 4 (4278eec). The other, `fixture:meter@break`, now takes its closed form on Component (L3): it reads its values at 67 times, not 89, and they agree within 9.6e-14. Apart from `comparison_factor`, which F6b removes from the manifest, 256 of 258 records are the same bit for bit; the other two are L3's (`meter@break`, and the saved field of the checkpoint of `budget_tank@break`). F6b and the third part of L2 change no case. No case breaks a rule of a record. |
| 4, the fourth part of L2 | d5e049e | 13,820 passed, 4 skipped, 15 strict xfails. One test failed: the bench family `stiff` at size 2 repeated a step of the cap with no end, since the fourth part of L2 moved a step of 1 h onto 64 h. Fixed by L2 in 006bf22 | 84 of 258 cases agree with wave 5 (0bb6275). The other 174 read at moved times or move an event by at most 7 units in the last place (4.3e-14 h): at the times that both read, 7,975,327 values agree within the tolerance of `tools/verify.py`. Nine cases have values beyond its rule, each explained: in `heat_wave_blackout:rapid_fixed_inspections` a rate of the record at 27.99 h differs by 7.5%, and the new value is the accurate one (the old step fitted it through a sample that the bound of a later contact clipped); in eight variants of `water_controls_wipe`, `room`, the empty space of a full storage, differs by roundoff, below one unit in the last place of the storage. Each checkpoint resumes bit for bit. No case breaks a rule of a record. The whole set runs in 2,282 s, from 1,586 s, under load; back to back, runs of `water_controls_wipe` take up to 2.9 times as long, since the solver starts again at each moment |
| 5, its end: the fix and the last part of L2, A1, F5b and the first part of Z2 | a9097ed | 13,930 passed, 4 skipped, 16 strict xfails. The catalogue: 41 passed, 1 skipped | 258 of 258 cases agree with the fourth part of L2 (d5e049e) bit for bit. No case breaks a rule of a record. The whole set runs in 2,118 s |
| 6, D2 | a225b15 | After D2f, with the catalogue | 57 of 258 cases agree with wave 5 (a9097ed). The other 201 read at moved times, or read an event that moved by at most 4.3e-14 h: a `started` read at the old time now reads before. At the times that both read, 9,058,401 values agree within 2.8e-7 of the scale of their series. Only series of roundoff differ by more, and they now read 0: a store held on its bound (`room`, audit 3.7), a stock emptied onto its bound, and `idle_hours` of the prototype, a `max(0, …)` of the last places of 6e6 h. The move of the whole of a stock in `heat_wave_blackout@selected` moves 1.2e-13 less, the difference of the float level and the exact balance. No case breaks a rule of a record. The whole set runs in 1,817 s, from 2,118 s |
| 7, D2c before its merge | 5a4f43d | The gate of D2c | 254 of 258 cases agree with D2 (a225b15) bit for bit. The other 4, the cases with a checkpoint of `tools/verify.py`, differ only in the saved state of that checkpoint, by the fields of the ledger that D2c deletes. No record changes. No case breaks a rule of a record. |
| 6 and the start of 7: D2 with D2f, D2c and the first step of E2 | 27ca5b5 | 13,912 passed, 4 skipped, 12 strict xfails (D2 and D2f removed 4). The catalogue: 41 passed, 1 skipped | D2's cases (row 6) and D2c's (row 7); D2f changes no case against D2c (97bd1c5), bit for bit |

## The defects and their packages

| Defect of the audit | Package |
| --- | --- |
| 3.1 A stock that approaches its goal stops the run | R1 (fixed: the plain goal and the logistic complete), D2 (fixed: goal_max completes), C2 (the rest on a switch) |
| 3.2 Sparse gives a wrong answer and reports no failure | R1 (fixed), L2 (fixed: a pulse of a rate that reads a level that moves) |
| 3.3 The method decides whether a model has an answer | L2 (fixed: `refuse.scn`, `remedy_formula.scn`, the set of 150 stocks and the refused seeds complete on Component), L3 (fixed: the choice of method reads the shape of a set, not its size; `rigid` reads what a capacity gives) |
| 3.4 The reference interpreter gives a wrong answer | V3 (fixed) |
| 3.5 A checkpoint does not resume from its saved state | L2 (fixed: each solver starts again at each moment from the declared state of its step, so a resumed run is the run with no stop, bit for bit), D2 (fixed: the saved state holds the one level and the books), Z1 (no replay) |
| 3.6 Refusals leave `run()` as exceptions | V2 (fixed) |
| 3.7 A stock held on its bound moves through it | D2 (fixed) |
| 3.8 MovingDeclared stops a run for its size | R1 (fixed) |
| 3.9 The two front ends accept different programs | F2 (fixed) |
| 3.10 Smaller defects | P1 (fixed: the trails, the read graph, the store, `napkin sample`), L1 (fixed: `Plan.connect` and `Plan.expansion`), X1 |
| 4.1 A store cannot slide on its bound | E2 (fixed: `slide.scn` gives 1 and 1 L/h) |
| 4.2 A residue of roundoff stops the run | D2 (fixed: big_legs completes), D2f (fixed: a move, an assignment or a contact short by roundoff) |
| 4.3 Integration makes no progress | N2 (fixed: the small model completes), C1, F6 |
| 4.4 Fair sharing across a tier | E2 (fixed: `tier.scn`, `order_one_tank.scn` and `order_two_tanks.scn` split locally) |
| 4.5 A relay stops by name | C2 |
| 4.6 The three rows of the notebook | Z2 |
