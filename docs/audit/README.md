# Audit of the engine, December 2026

This page is the report of an audit of the engine at commit `3cefe5f`. It answers four questions:
where the design is more complicated than it needs to be, why the known issues exist, where the code
holds dead parts or compatibility that nothing needs, and how to improve the engine and the system
around it.

The audit changed no file of `napkin/`, `tests/`, `tools/` or `scenarios/`. It added this folder, and
one row to [the list of the documentation](../README.md).

## Status after the repair

This page describes the engine at `3cefe5f`, as the audit found it, and it stays as written. The repair
that followed it ended on 2026-12-05. [The progress page](../progress.md) records each package of work
and the checks of each wave. [The decisions](../design/decisions.md#change-36) record the owner's
rulings on section 8, in changes 36 to 43.

Each defect of 1.3 is fixed. Each test of `tests/audit/` asserts the right answer of its small model,
and none is an `xfail` now.

| # | Defect (1.3) | Fixed by | The small model now |
| --- | --- | --- | --- |
| 1 | Sparse misses a change of a condition inside a step (3.2) | R1, L2 | The four `pulse` models follow their closed form, x = x0 + 2t − t²/10, with the method that the plan chooses and on Sparse |
| 2 | A stock that approaches its goal stops the run (3.1) | R1, D2, C2 | `goal_plain`, `goal_max` and `logistic` complete and agree with the reference of high precision |
| 3 | Component stops a model that Sparse calculates (3.3) | L2, L3 | `refuse.scn` and the models of `component_refusals.py` complete; the size limit of 150 stocks is gone |
| 4 | The reference interpreter gives a wrong answer (3.4) | V3 | `oracle_rises.py`: the reference and the engine agree |
| 5 | A checkpoint does not resume from its saved state (3.5) | L2, D2, Z1 | `resume.py` resumes washington_dc bit for bit, from saved state only; there is no replay |
| 6 | Refusals leave `run()` as exceptions (3.6) | V2, Z3 | `uncaught_refusals.py`: each refusal is a failure with a kind; a check of the engine on its own work that fails is a failure of the kind `internal` |
| 7 | A stock held on its bound drifts through it (3.7) | D2 | The empty pool of `tier.scn` reads 0 L for the whole run |
| 8 | MovingDeclared stops a run for its size (3.8) | R1 | A declared solver over 21 moving stocks runs |
| 9 | The two front ends accept different programs (3.9) | F2, F2b | `Builder` refuses litres plus hours, as the compiler does, and each rule of refusal is written once |
| 10 | A store cannot slide on its bound (4.1) | E2 | `slide.scn` gives 1 and 1 L/h, by rule E (change 36) |
| 11 | "Incompatible crossing levels" (4.2) | D2, D2f | `big_legs.scn` completes, with one float level (change 37) |
| 12 | "Integration made no progress" (4.3) | N2, C1 | `tangent.scn` and the variants of its small model complete |
| 13 | Fair sharing across a tier (4.4) | E2 | `tier.scn` shares by each endpoint, 1/2 L/h to each claim; `order_one_tank` and `order_two_tanks` give 5/6 and 1/6 L/h |

The relay of 4.5 rests on its switch at the average rate (change 38): `relay.scn` holds 10 L with
make = 2 L/h. P1, L1, X1 and Z3 fix the smaller defects of 3.10 but one, which stays a known issue
in a narrower form:
- A check of the engine that fails now raises `InternalFault`, which no handler of a failure of the
  model takes (Z3).
- A handler of a failure of the model takes no plain `ValueError` or `LookupError` of the engine (G2).
- An `ArithmeticError` of a defect can still be taken as a failure of the model's evaluation.
- The probes that give up a proof take plain errors, as `tests/architecture/test_failures.py` lists.

The notebook of 4.6 reads only public names (Z2) and runs to its end.

The main mechanisms of 5.1 have one implementation each now, and a test in `tests/architecture/` fails
if a second one appears: local sharing (`test_sharing.py`), the integration loop (`test_loop.py`), the
search for a crossing (`test_locate.py`), the sides of a switch and the bound of a stock
(`test_surfaces.py`), the level of a stock (`test_levels.py`), the resolution of a path of a
program (`test_paths.py`), the walks of an expression (`test_fold.py`), the read of a collection
(`test_collections.py`), the interface of a method (`test_ways.py`), failures (`test_failures.py`),
tolerances (`test_numerics.py`), the private parts of SciPy (`test_scipy.py`), the state of a run
(`test_state.py`), the rules that refuse a program (`test_front_ends.py`), the lazy names of a
package (`test_exports.py`) and the interfaces that `napkin.dynamics` reads (`test_dynamics.py`);
`test_hooks.py` fails if a hook for a test comes back (6.4). Two guards name what stays outside
them, with the reason of each: the analysis of a text keeps its own inference of types and units and
its own resolution of names, which build the program before the checker can read it
(`test_front_ends.py`), and two modules keep a walk of an expression of their own (`test_fold.py`).
[The progress page](../progress.md#what-the-repair-leaves) says which package merged which copies
and which parts of the plan the repair leaves, and [the known issues](../known-issues.md) list what a
model can still meet.

The audit did not run the deep tier of the tests (2.3). The repair ran it whole at its end, and it
found five problems that the other tiers did not, each fixed before the repair ended (the row "After
10" of [the progress page](../progress.md)): a closed pipe changed the search of rule E (E3); the
record of the rate of a flow missed a kink where the sharing changes which limit binds, by up to
2.6e-5 of the rate, in 12 seeds that failed before the repair too (K1); roundoff alone could stop a
long run with the kind `internal` (B1); a deep variant of a test of contacts still expected the books
of the old ledger (9b9efe3); and a trigger on a chain of 5,000 formulas ran out of memory, because the
plan kept the expansion of every node that it was asked about (M2). With them fixed, the deep
tests passed: the 88,000 of port invariance at b7f5a97, the 15,852 of sharing, the solvers and the
differential test at a0d2f1b, and the 12,118 others at 380c026, with the chain of 5,000 links at
b7f5a97 ([the progress page](../progress.md#the-checks-of-each-wave) gives each).

## Contents

- [Status after the repair](#status-after-the-repair)
- [1. Summary](#1-summary)
- [2. Method and limits](#2-method-and-limits)
- [3. Defects that the audit found](#3-defects-that-the-audit-found)
- [4. Why the known issues exist](#4-why-the-known-issues-exist)
- [5. Where the design is more complicated than the contract needs](#5-where-the-design-is-more-complicated-than-the-contract-needs)
- [6. Backward compatibility and dead code](#6-backward-compatibility-and-dead-code)
- [7. How to improve the engine and the system](#7-how-to-improve-the-engine-and-the-system)
- [8. Decisions that the owner must take](#8-decisions-that-the-owner-must-take)
- [9. The files of the audit](#9-the-files-of-the-audit)

## 1. Summary

### 1.1 The standard

The engine serves any model that the language can state. The shipped models are examples. So this
audit does not call a feature unnecessary because no shipped model uses it. It measures the code
against the language and the contract: [decisions.md](../design/decisions.md), the pages of
[the language](../language/README.md) and [the engine](../engine/README.md). A feature that only
synthetic tests execute is a risk of verification, not a candidate for removal. The evidence that
counts most is a small model that any modeler could write.

### 1.2 The verdict

1. **Each rule of the language is implemented several times.** Sharing at an instant has eight
   implementations and the reference interpreter. The loop that integrates a moving set has three.
   The level of a stock has two sources. The check of a program has two, and the resolution of a
   path has four (5.1). Tests keep the copies in agreement. Nothing derives them from one definition.
2. **So the method that the plan chooses decides the outcome.** One model gives a right answer on
   one method, a wrong answer with no failure on a second (3.2), and a stop on a third (3.3). One
   more stock that the model does not connect to the stop changes a failure into a result (3.3).
3. **The engine has no state at rest on a surface, and it is strict at the size of roundoff.** A
   stock that approaches its goal stops the run (3.1). A stock that would slide on its bound stops
   it (4.1). A residue of 2e-17 of the traffic stops it (4.2). One stock that leaves its bound at a
   tangent stops it (4.3).
4. **Dead code is small.** About 1.5% of the package can go, and the compatibility that nothing
   needs is about 60 lines (section 6). The cost of the engine is live code that exists twice: about
   a quarter of its 33,496 lines (7.8).
5. **The verification cannot see these defects.** No machine runs the tests. The reference
   interpreter holds the same rulings as the engine, covers no feedback, and has a wrong answer of
   its own (3.4). The tests pin mechanisms, and choose a method by a patch of a constant (5.12).
6. **The base is sound.** The engine is deterministic to the bit. Where two methods both see each
   change, they agree to 1e-10. The everyday tests pass (13,509), the catalogue test passes, and the
   documents are unusually complete. Each improvement of section 7 can go alone behind a test.

### 1.3 The defects

None of the first nine rows is in [known-issues.md](../known-issues.md).

| # | Defect | The smallest model | Section |
| --- | --- | --- | --- |
| 1 | **A wrong answer with no failure on Sparse.** A condition of a rate that changes and changes back inside one step is not seen. `resolution` has no effect on Sparse. | 2 stocks, 3 flows | 3.2 |
| 2 | **A stock that approaches its goal stops the run.** Goal seeking and logistic growth stop at a long horizon, in the plain form and with `max(0, …)`. On Component the failure is recorded at 0 h. | 1 stock, 1 flow | 3.1 |
| 3 | **Component stops a model that Sparse calculates.** The boundary is 150 stocks. The remedy of the message fails in the form that the documentation gives. | 2 stocks, 3 flows | 3.3 |
| 4 | **The reference interpreter gives a wrong answer with no failure.** One line. | 2 stocks, 3 flows | 3.4 |
| 5 | **A checkpoint of a catalogue model does not resume from its saved state.** | washington_dc | 3.5 |
| 6 | **Refusals leave `run()` as exceptions**, also in the middle of a run. | 3 programs | 3.6 |
| 7 | **A stock held on its bound drifts through it** by the roundoff of its rates. | 3 stocks | 3.7 |
| 8 | **MovingDeclared stops a run for its size** (more than 20 moving stocks). | from the code | 3.8 |
| 9 | **The two front ends accept different programs.** `Builder`, which 138 test files use, adds litres to hours. | 1 expression | 3.9 |
| 10 | Known: a stock cannot slide on its bound. It needs 2 stocks and 3 plain flows, less than the page says. | 2 stocks, 3 flows | 4.1 |
| 11 | Known as a "second symptom" of row 10: "incompatible crossing levels". It is a separate defect, on the exact method, and the patch does not repair it. | 2 stocks, 1 flow with 2 legs | 4.2 |
| 12 | Known: "integration made no progress … chattering". Nothing chatters. Two tests of "on its bound" disagree, and the message prints a static list. | `repro/tangent.scn` (found by N2) | 4.3 |
| 13 | Known: fair sharing across a tier. It has the cause of row 10, and a distant stock changes a local split in a jump. | 3 stocks, 4 flows | 4.4 |

### 1.4 The four answers in short

**Where is the design more complicated than it needs to be?** Section 5. The largest items:

- three integration loops with three meanings of the step cap, where one loop with a closed form in
  front of it does the work;
- eight implementations of sharing, where one definition with proven fast paths does;
- two levels for each stock and about 1,450 lines that reconcile them;
- a plan that is also state of the run, with a log that each read replays;
- a second, weaker front end, and four resolvers of one path grammar;
- twenty rungs of retry around a float simplex that does a lexicographic optimisation.

**Why do the known issues exist?** Section 4. One flag ("this stock is held on its bound") does five
jobs. One of them is to order the claims of the whole coupled part, so "held" and "free" are two
different programs, and sometimes neither holds. That is the sliding bound and the fair sharing
across a tier. The other two issues are tests at the size of roundoff with bands that do not match.

**Where is the dead code and the compatibility?** Section 6. About 1,200 lines of Python that no
model can reach, one orphan schema of 1,112 lines, shims for checkpoints that the engine already
refuses by their hash, hooks for tests in production modules, and 91 result files of a retired
publisher.

**How to improve?** Section 7, in five stages:

| Stage | What | Size |
| --- | --- | --- |
| 0 | Make the defects visible: known issues, failing tests for each reproduction, a supported choice of method, a differential test across methods, a workflow that runs the tests | days |
| 1 | Fifteen repairs that need no ruling | about ±500 lines |
| 2 | Remove the residue of section 6 | -3,600 lines of Python |
| 3 | Merge the copies, one at a time | -7,000 to -9,000 lines of the engine |
| 4 | Three redesigns that need a ruling: the rule of sharing, one level for a stock, a state at rest | section 8 |

### 1.5 What to do first

1. Add the defects to the known issues, and correct the three rows of the engine (step 0.1).
2. Repair Sparse so that it sees each change of a condition (repair 1). It is the one defect that
   gives a wrong number with no name.
3. Give tests a supported choice of method, and compare the methods on small models (steps 0.3 and
   0.4). This is the test that finds the next defect of this kind.
4. Rule on sharing (decision 1) before the patch of the sliding bound merges.

## 2. Method and limits

### 2.1 What was done

Fourteen reviewers each took one area. Each read its files in full, ran experiments, and wrote a
report. A coordinator read the documents of the design, ran the main claims again, and wrote this
page. The reports are in [`reviews/`](reviews/README.md).

| Reviewer | Area |
| --- | --- |
| e1 | The core of the timeline: `run`, `moment`, `ways`, `way`, `occurrences`, `contacts` |
| e2 | The plan: `plan.py`, `collections.py`, `region.py` |
| e3 | Local sharing: `network`, `selection`, `lines`, `family`, `allocation`, `departure` |
| e4 | Component and `continuous/`: the closed forms, the integrator, the switches |
| e5 | Sparse and the triggers |
| e6 | Declared solvers: `declared.py` and `solve/` |
| e7 | The record, the ledger, checkpoints, the run store, sessions |
| e8 | The report, the studies, the commands, `napkin.dynamics` |
| s1 | The compiler: `napkin/model` |
| s2 | The program and the core: `napkin/program`, `napkin/core` |
| t1 | The tests, the reference interpreter, the tools |
| x1 | Dead code and compatibility in the whole package, by an index of each definition |
| x2 | Small models: 167 models and 742 scan runs on the engine and on the reference interpreter |
| x3 | Measurements: methods on one model, profiles, the ledger, determinism, resume, scaling |

What ran:

| Run | Result |
| --- | --- |
| The everyday tier, with statement coverage | 13,509 passed, 2 skipped, 836 s on 4 cores. It executes 93.9% of the statements of `napkin/`. |
| The catalogue test | 41 passed, 1 skipped, 1,059 s on 2 workers |
| Each named run of 9 shipped models, with coverage | 54.5% of the 20,583 statements of the engine. 8,090 statements run in tests only, and 1,274 in neither. |
| The reproductions of [`repro/`](repro/README.md) | Each one ran again at the commit, from the root of the repository. That page gives the outputs. |

Sizes at the commit: `napkin/` has 77,394 lines of Python in 150 files, and the engine 33,496 of
them. `tests/` has 110,454 lines, and `tests/engine` 52,275 in 249 files. The repository holds 28
model files outside `tests/`.

### 2.2 The labels of evidence

| Label | Meaning |
| --- | --- |
| **[V]** | The coordinator ran it, or read the lines of code that the text names. |
| **[R]**, **[R, e4]** | A reviewer shows it in a report, with a script or with lines of code. The coordinator did not repeat it. |
| **[S]** | Suspected. The code permits it, and no run showed it. |

### 2.3 Limits

- **No change was tried.** Each repair and each merge of section 7 is a proposal. The numbers of
  lines that would go are estimates from the code. The one prototype is the patch of the sliding
  bound, which was in the repository before the audit.
- **`napkin/draw`** (12,813 lines) was not audited. It is no part of the engine.
- **The deep tier** of the tests was not run. A path that this page calls "executed by no test" can
  run there.
- **The machine was loaded** for the whole audit. Comparisons of speed use CPU time, in pairs that
  alternate. Wall times are marked as such in the reviews.
- **The clone is shallow** (58 commits). The audit could not read the history that the code cites,
  which is itself a finding (5.12).
- **One stop has no small model.** The "no progress" stop of 4.3 was reproduced on the prototype
  only: 742 small runs did not reach it. Package N2 found one later: `repro/tangent.scn`.
- **Reviewer evidence is labelled.** About half of the rows of sections 5 and 6 are [R]. The defects
  of section 3 and the mechanisms of section 4 are [V], except where a row says otherwise.
- **The scratch files of the audit were not kept.** The reviews name scripts in folders `scratch/…`
  that are not in the repository. What a reader needs to repeat a result of this page is in
  `repro/`.

## 3. Defects that the audit found

None of these is a row of [known-issues.md](../known-issues.md). Each has a reproduction in
[`repro/`](repro/README.md), except where the text says that it comes from the code alone.

### 3.1 A stock that approaches its goal stops the run

**What happens.** [V] The three smallest feedback models of a textbook stop. Each has one stock and
one flow. The method is the plan's choice in the first column of results, and Sparse (`--limit 0`) in
the second.

| Model (`repro/`) | Request of the one flow | Component | Sparse |
| --- | --- | --- | --- |
| `goal_plain.scn` | `(2 L - level) / (10 h)` | stops; the failure entry is at **0 h** | stops at 170.5 h |
| `goal_max.scn` | `max(0 L, 2 L - level) / (10 h)` | stops at 295.87 h | stops at 340.64 h |
| `logistic.scn` | `x * (10 L - x) / (10 L) / (5 h)` | stops; the failure entry is at **0 h** | stops at 109.03 h |

The messages:

```text
goal_plain, Component:  Negative flow rates: ['tank.grow']
goal_plain, Sparse:     Negative flow rates: tank.grow asks -1.13145e-10 at 182.937 h
goal_max:               cannot resolve the departing comparisons at 295.87 h: 0 L against 2 L - tank.level
```

- The horizon decides the outcome. `goal_plain` with a horizon of 200 h completes, and the level
  reads 1.9999999958767847 L. With a horizon of 250 h it stops.
- On Component the failure entry is at 0 h, so the record holds no reading after 0 h. The 217 h
  that the run calculated are lost. "Read the run up to its stop" is not possible.
- The plain form and the form with the guard `max(0, …)` both stop. The modeler has no form of this
  model that runs to a long horizon, except by luck of the numbers: a reviewer found that a goal of
  2.3 L with 7 h ran to 100,000 h [R, x2].
- Eight of eight models whose request goes to zero at its equilibrium stop [R, x2]. Models that go
  to zero itself, or that balance an inflow against an outflow, complete (decay, SIR, a desired
  inventory, two tanks through a route) [R, x2].
- The reference interpreter covers none of them: "a request that reads a store while that store
  moves in a feedback loop" (`NotCovered`) [V].

**Cause.** [V, from the code]

- *The plain form.* The implicit solver evaluates the rates at trial states. Near the goal, a trial
  state is above the goal by about the tolerance, and the request is about -1e-10 L/h there. The
  field stops the run for a negative request at any state, accepted or not
  (`napkin/engine/continuous/fields.py:214-226`; `napkin/engine/timeline/lines.py:452` for Sparse).
  It applies no band. The true solution never has a negative request.
- *The form with the guard.* The level comes inside the comparison band of the switch `0 L` against
  `2 L - level`. The engine must then choose the side that holds after the contact.
  `integrate.consistent_departure` tries each of the three sides and finds none that keeps itself
  (`napkin/engine/continuous/integrate.py:1121-1163`). The answer that exists is to rest on the
  switch with the rate 0. The engine has no state "at rest on a comparison".

**Why it matters.** A stock that approaches a goal is the most common structure of a stock-and-flow
model. The stop comes from two rules that are strict at the size of roundoff: no negative request at
a trial state, and no rest on a switch. Both known issues of sharing (section 4) have the same
form: an answer exists at rest on a surface, and the engine can only be on one side or the other.

**Change.** Test a request for its sign at accepted states only, and inside the comparison band.
Give a comparison a third state that a segment can hold: at rest in its band, where both branches
give one rate. Record a failure at the time of the last accepted step, never at 0 h.

**Superseded in part.** [Change 48](../design/decisions.md#change-48) replaces "Record a failure at the
time of the last accepted step" for a request below zero: the run stops at the first time at which
the request is below zero by more than its band, within the crossing tolerance. The text above stays
as the audit wrote it.

### 3.2 Sparse gives a wrong answer and reports no failure

**What happens.** A condition of a rate changes inside one step of the solver, and Sparse does not
see the change. Component sees it. The plan chooses the method, not the modeler.

| Model | Method (chosen by the plan) | Exact | Engine | Label |
| --- | --- | --- | --- | --- |
| Hours while `level >= mark`; the level rises and falls once (`repro/window.py one`) | Component | 12.649119 h | 12.649162 h | [V] |
| The same level, with its feed split into two inflows (`repro/window.py two`) | Sparse | 12.649119 h | **0.000000 h** | [V] |
| The same, lower mark (`repro/window.py two 2e-5`) | Sparse | 40.000254 h | **4086.599205 h** | [V] |
| The same lower mark, one inflow (`repro/window.py one 2e-5`) | Component | 40.000254 h | 40.000237 h | [V] |
| A rate that is 1 L/h while `x > 10.9 L`, true for 2 h (`repro/pulse.scn`) | Component | 2.0 L | 2.0 L | [V] |
| The same model on Sparse (`--limit 0`) | Sparse | 2.0 L | **0.0 L** | [V] |
| The same pulse where the plan chooses Sparse itself, because the stock has an endpoint capacity that never binds (`repro/pulse_plan_picks_sparse.scn`) | Sparse | 2.0 L | **0.0 L** | [V] |
| That model with `resolution 0.25 h` (`repro/pulse_resolution.scn`) | Sparse | 2.0 L | **0.0 L** | [V] |
| A pulse 0.1 h wide in a rate that reads a stock (reviewer e4) | Component / Sparse | 0.177245385 | right to 3e-12 / **0** | [R] |
| The smallest model: 2 stocks and 3 flows, no setting, no capacity. A demand `max(0, …)` that is positive for 6 h, on a stock with two inflows (reviewer x2, table C) | Sparse | 5 L at 6 h, 16 L at 24 h | **3 L and 12 L** | [R] |

In each row `record.failure` is `None`. In the pulse model the record itself holds `x = 10.975 L` at
9.5 h, above the mark, while the flow that the condition switches stays at zero. In the third row
Sparse finds the entry and never finds the exit, so the flow stays on to the horizon.

**Cause.** [V, from the code]

- A moving method holds each condition at one side for a segment (`branch_expression`). The method
  must find the time at which the side changes.
- `Sparse._turns` reads each condition at the two ends of a step only
  (`napkin/engine/timeline/sparse.py:1056`).
- `integrate.crossing_time` returns nothing when the end of the step is on the held side
  (`napkin/engine/continuous/integrate.py:228-229`), and nothing when the step starts off the held
  side (`:224-225`). Nothing compares the held side with the actual side at an accepted step.
- Sparse gives SciPy's `Radau` no `max_step` (`sparse.py:1663-1672`). The name `max_step` does not
  occur in `sparse.py`. So `resolution` has no effect on Sparse.
- A search for a switch that raises is skipped: `except (ExpressionError, TypeError, ValueError,
  ArithmeticError, LookupError): continue` (`sparse.py:1082-1083`).

The three moving methods give the step cap three meanings:

| Method | Step cap | Where |
| --- | --- | --- |
| Component | The solver is unlimited. The loop reads the roots at each cap and the field at each half cap. | `continuous/integrate.py:586-618` |
| Sparse | None. | `timeline/sparse.py:1663-1672` |
| MovingDeclared | A hard limit of the solver's step. | `timeline/declared.py:1841` |

[methods.md](../engine/methods.md) describes the cap of Component as the rule of "a numerical
method", and says: "A model with such a pulse sets a `resolution` shorter than the pulse." That
remedy does nothing on Sparse. The comment "Every numerical field observes declared physical
resolution" (`integrate.py:1749`) is false for Sparse.

**Why it matters.** This is the failure that the contract ranks first: a different answer with no
name. Sparse is the general method. Each set with a stock that meets two flows on one side goes to
it, and each set above 150 stocks. In the plans of 25 shipped models, Sparse carries every set above
3 stocks [R, e2].

**Change.** First, a repair in Sparse: at each accepted step, compare each held side with the actual
side, and locate the change or stop by name. Read the conditions on the dense solution at each cap,
as Component does. Then one integration loop for the three methods (section 7.5).

### 3.3 The method decides whether a model has an answer

**What happens.** Component stops a model that Sparse and the reference interpreter calculate.

| Evidence | Result | Label |
| --- | --- | --- |
| `repro/refuse.scn`: an empty stock between two flows with moving requests | Component stops at 0 h. With `--limit 0` (Sparse) the run completes, fill = drain = 3.0 L/h. | [V] |
| `repro/boundary_150.py 146` and `147`: one set, 150 and 151 stocks | 150 stocks: Component, stops at 0 h. 151 stocks: Sparse, runs; the four readings are 77.880078, 0, 0, 22.119922. | [V] |
| The 200 random networks of `tests/engine/test_clock_moments.py` (`repro/component_refusals.py`) | Component refuses 6 (seeds 38, 105, 109, 129, 153, 189). The reference interpreter covers 5 and completes each. Forced to Sparse, the 5 complete within 4.4e-15 of the reference. | [R]; seed 38 [V] |
| `tests/engine/test_clock_moments.py:66-68` | The test lists the message as `NO_ANSWER` and skips these seeds: "the engine has no answer there". | [V] |

The message is: "rests on a bound between a flow in and a flow out whose rates move, where local
sharing could raise a flow above its request; give the flows of this store capacities at their
requests" (`napkin/engine/timeline/component.py:249-253`).

**Cause.** Component does not use local sharing. It has its own copy of sharing at a bound
(`napkin/engine/allocation.py:137-502`, a linear program that only cuts rates and never raises one).
Where the language needs a rate above its request (D15: "A request is soft"), that copy has no answer.
The plan sends a set to Component by its shape and by `len(stores) <= LIMIT`, with `LIMIT = 150`
(`napkin/engine/timeline/plan.py:202`, `:3017-3024`). So one more stock that the model does not
connect to the stop changes a failure into a result. This contradicts D3 ("Its size never changes its
equations") and change 3 ("The engine refuses nothing for its size").

**The remedy in the message does not work as the documentation writes it.** [V]
[flows-and-solvers.md](../language/flows-and-solvers.md) and D15 give the form
`capacity = formula(this.fill.request)`. With that form the model still stops
(`repro/remedy_formula.scn`). It runs only when the capacity repeats the text of the request
(`repro/remedy_copy.scn`). `Plan.rigid` compares the two syntax trees
(`plan.py:2745-2754`: `request.node == capacity.node`). Of the 72 flows of the shipped models that set
a request and a capacity, 70 repeat the text.

**A second place chooses the method.** `Plan.connect` chooses it (`plan.py:3008-3026`). `Ways.build`
then changes a set to Sparse, or joins sets into one Sparse instance, when they read a moving rate of
another set (`napkin/engine/timeline/ways.py:555-563`, `:582-603`). The engine README says: "The plan
chooses the method from the set alone."

**Change.** Now: where `Held.bound_allocation` would stop, build the set on Sparse. Add a test at 150
and at 151 stocks, and remove the skip of `NO_ANSWER`. Later: remove Component's copy of sharing
(section 7.5).

### 3.4 The reference interpreter gives a wrong answer

**What happens.** [V] `repro/pulse_three_answers.scn` has a stock `x` that starts on its bound at 0,
with a constant inflow of 2 L/h and an outflow that rises from zero. The exact answer is
`x = 2t - 0.1 t²`.

| Implementation | x at 5 h | `seen` at 19 h | Failure |
| --- | --- | --- | --- |
| Exact | 7.5 | 2.0 | |
| Engine, Component (the plan's choice) | 7.5 | 2.0 | none |
| Engine, Sparse (`--limit 0`) | 7.5 | 0.0 | none |
| Reference interpreter | 9.95 | 10.1 | none, no `NotCovered` |

Three implementations give three answers, and two of them are wrong without a failure.

The stock `seen` is not needed for the defect. [V] With `clock`, `x` and their three flows only
(`repro/oracle_rises.py core`), the outflow never starts. The interpreter then gives x = 2t: 38.0 L
at 19 h in place of 1.9 L.

**Cause.** [V] `tests/reference/network.py:942-953`, `_rises`, tests `(f.src, 'lo') not in
comp.faces`. It reads the bounds that the stocks touch at the moment. It must read the bounds that
still hold after the release, `comp.faces - comp.released`, which its caller `_carried` reads some
lines below (`:1011`). A stock that sits on its bound and leaves it at that moment still "starves"
an outflow whose request is zero now and rises. With that one change, made in memory only
(`repro/oracle_rises.py`), the interpreter gives x = 1.9, 7.5, 10.0, 1.9 at 1, 5, 10, 19 h and
`seen` = 2.0.

**Why it matters.** [verification.md](../engine/verification.md) calls the interpreter "a small, slow
and exact interpreter of the rules of the language" that "never guesses an answer". The tests compare
the engine with it. Where both are wrong in the same way, or where the test trusts the interpreter,
no check reports the defect.

### 3.5 A checkpoint of a catalogue model does not resume from its saved state

**What happens.** [V] `repro/resume.py scenarios/water_controls_wipe/variants/washington_dc
'Utility.controls_back.step[0]'` stops the run at 155.4375 h and then calls `Run.restored`:

```text
Run.restored (in memory) REFUSED: the checkpoint does not resume: its saved state does not make its
state again (values: [221]: [1]: 2.4938190029934047e-08, not 5.474051241762936e-08)
values that differ after restore: 1 of 753
  [221] fairfax_water.finished: restored 2.49e-08, checkpoint 5.47e-08; way Sparse
```

The same refusal comes after `dumps` and `loads`. `napkin play --from`, `Session.load` and
`timeline.resume` all go through `Run.restored`.

**Cause.** [R, e7; the code lines V] `Run.opening_levels` is not saved. A moment sets it when it
places stocks (`run.py:1236`), `Way.accepted_level` reads it (`way.py:394-396`), the saved run
section has no such field (`saved.py:270-297`), and `restore` fills it only from a saved arrival
(`saved.py:789-791`). The deeper cause is the design of `saved.py`: it lists the state of each engine
class field by field, with one `isinstance` branch for each method (21 `isinstance` calls). Nothing
reports a field that the list misses, except the comparison that failed here.

**Change.** Section 7.3 gives the repair, and section 8 gives the decision between the two resume
mechanisms.

### 3.6 Refusals that leave `run()` as exceptions

The contract is a named failure in the record. `Run._go` catches `(SimulationError, ExpressionError,
ArithmeticError)` only (`napkin/engine/timeline/run.py:1060`).

| Exception | Where it starts | Evidence | Label |
| --- | --- | --- | --- |
| `plan.Outside` at the start | A formula reads a capacity that the flow leaves out (`plan.py:2204`). | `repro/uncaught_refusals.py`, program 1 | [V] |
| `plan.Outside` in the middle of a run | A stage reads the same thing. A stage expression is bound when it first executes (`occurrences.py:119-132`), so the exception comes at 1 h, with no record. | program 2 | [V] |
| `plan.Outside` for a program that the checker accepts | A stage assigns a collection (`plan.py:737`); `program/check.py:1230-1306` accepts it. | program 3 | [V] |
| `ValueError('HiGHS refused …')` | `napkin/engine/solve/kept.py:129, 155, 197, 221, 381`. `DeclaredWay._solved` catches `SolveFailure` only (`declared.py:940-947`). | from the code; not produced in a run | [V, code] |

The plan has 59 `raise Outside` sites. 35 of them say "(a type error)": the plan types each path
again after the checker. The everyday tests execute 3 of the 59 [R, e2]. Only the two commands
`run` and `play` catch `Outside`. A caller of the library, or a study, gets a traceback.

### 3.7 A stock that is held on its bound moves through it

[V] `repro/tier.scn`: `pool.stock` is declared `in [0 L,]` and sits on 0 for the whole run. Its
reading is -3e-17 L at 1 h, -3e-16 L at 10 h and -3e-15 L at 100 h. The rates of the held stock come
from a linear program and balance to roundoff only. The exact ledger then integrates that residue
exactly. The size is far inside the comparison band, so no comparison changes. But the reading breaks
the declared range, and the drift grows with time.

### 3.8 MovingDeclared stops a run for its size

[V, from the code] `declared.MOVING = 20` (`napkin/engine/timeline/declared.py:155`). A declared
solver whose set has more than 20 moving stocks stops (`:1535-1545`). This contradicts change 3. A
reviewer measured that the cost follows the number of trial states, not the number of stocks: 497
solves in 4.3 s at 1 stock, 448 solves in 5.4 s at 20 [R, e6]. MovingDeclared also has no
`max_evaluations` count, which Component and Sparse have.

### 3.9 The two front ends accept different programs

The compiler and the Python `Builder` both make programs. [compiler.md](../compiler.md) says: "So a
model text and a program that a test builds have one set of rules." They do not.

| Probe | Text compiler | `Builder` | Label |
| --- | --- | --- | --- |
| `q(8, 'L') + q(1, 'h')` | refuses: "+ needs one dimension on both sides: L and h" | accepts; the stock starts at 9 L and the run completes | [V] `repro/front_ends.py` |
| Nine more probes: types, cycles, rules of distributions, forms of solvers | refuses | accepts; `record.failure` is `None` | [R, s1] |

The program checker (`napkin/program/check.py`) holds no rule of units, types or cycles. `Builder` is
not public, but 138 test files use it, 111 of them in `tests/engine`. So most engine tests run
programs that pass through a weaker check than a model does. 26 of the 37 diagnostic codes of the
checker are also raised by `napkin/model/semantic.py`: the rules that both hold are written twice.

### 3.10 Smaller defects

| Defect | Evidence | Label |
| --- | --- | --- |
| `napkin run` builds the evidence trail of each reported value, also for text output that never prints it. | `napkin/commands/run.py:130-150`, `napkin/engine/report.py:236-246`. iv_fluid_shortage (`repro/report_cost.py`): the run takes 0.14 s, a read of its 180 values 0.017 s, and the report of the same values 0.36 s. Prototype: run 216 s, report 707 s for 991 values [R, x3]. | [V] |
| `Proofs.reads` walks the read graph again for each reported value. | `napkin/program/proofs.py:1298-1319`; 49% of the report of heat_wave_blackout. | [R] |
| A `Reader` fits with the default `Numerics`, not with those of the run. | The manifest holds only the comparison factor (`timeline/record.py:1958`, `:2234`, `:2248`). | [R, e7] |
| Each `read()` makes a new `Reader`, which makes a plan and replays the trace. | `timeline/record.py:2481-2489`, `:1955-1962`. | [R, e7] |
| `Plan.connect` is O(flows × leaves), and runs again at each settle. | `plan.py:2902-2904`, `:2939-2941`; `Plan.of` takes 0.13, 0.76, 4.24 s at 400, 800, 1,600 tanks. | [R, e2] |
| The key of the run store omits a dependency. | `qdldl` (`engine/solve/distance.py:73`) is not in `store._environment` (`store.py:321-336`). | [R, e7] |
| The run store never removes a lock file. | 1,535 entries and 1,535 lock files in `.cache/runs`. | [R, e7] |
| `napkin sample` runs the central run twice. | `commands/sample.py:157`, then `engine/uncertainty.py:147-152`. | [R, e8] |
| The message of the "chatter" stop names a static list, not what switched. | Section 4.3. | [V] |
| Component gives the solver a Jacobian pattern that is almost dense. | `continuous/fields.py:288-305`: 19,461 of 19,600 entries at 140 stocks; Sparse marks 279. | [R, e4] |
| `UnitRegistry` pickles only after `napkin.model.ir` is imported. | `napkin/model/ir.py:57` registers the reducer that `core/units.py:216` needs. | [V] |
| Broad handlers around reads that execute method code can turn an engine fault into a model answer. | `moment.py:551`; `occurrences.py:348, 714`; `fields.py:108-109, 116-117`; `integrate.py:164-165` (`except Exception: pass`). No masked fault was shown. | [S] |

## 4. Why the known issues exist

[known-issues.md](../known-issues.md) has three rows of the engine and three of the notebook. The
three rows of the engine hold four different mechanisms. Two of the rows describe their issue too
narrowly, and one gives a cause that is not the cause.

| Row of the page | What the audit found |
| --- | --- |
| "A store cannot slide on its bound" | Two stocks and three plain flows reach it. One flag does two jobs (4.1). |
| Its "second symptom", "incompatible crossing levels" | A different mechanism. One stock and one flow with two legs reach it, on the exact method, with large numbers only. The patch does not repair it (4.2). |
| "Integration can make no progress where many rates chatter" | No rate chatters. One stock leaves its bound, and two tests with different tolerances disagree. The message names a static list (4.3). |
| "Fair sharing equalizes service across a whole tier" | The same cause as 4.1. Answers change in jumps when a distant stock fills (4.4). |

### 4.1 "A store cannot slide on its bound"

**The smallest model.** [V] The page says that the issue needs two flows with legs, a shared stock
and a queue. It needs less: `repro/slide.scn` has two stocks and three plain flows.

```text
queue.stock   0 L in [0 L,]     fill:       SOURCE -> queue   request = capacity = 1 L/h
sink.stock    inflow.capacity = 2 L/h
                                from_queue: queue  -> sink    request 3 L/h
                                rival:      SOURCE -> sink    request 1.5 L/h
```

The run stops at 0 h: "queue.stock: local sharing has no rates that hold just after the moment … the
rates switch back and forth at its bound".

| State that the engine tries | Rates | Net rate of the queue | Verdict |
| --- | --- | --- | --- |
| The queue is held on its bound | rival 1.5, from_queue 0.5 | +0.5: it leaves the bound | refused |
| The queue is free | from_queue 1.333, rival 0.667 | -0.333: it goes through the bound | refused |
| The answer that exists | from_queue 1, rival 1 | 0 | never tried |

**The mechanism.** [V]

1. `departure.settle` guesses, for each stock on a bound, one of two states, held or free, and
   checks the guess (`napkin/engine/departure.py:45-73`).
2. Local sharing serves the claims in one order for the whole coupled part. The place of a claim is
   `(level, layer)`. The level is the depth of supply or of room, and the depths come from the flags
   "held" (`napkin/engine/timeline/network.py:235-276`, `claim_order` at `:303-410`).
3. So the flag does two jobs. It adds the row of the stock ("what leaves must also arrive"), and it
   moves each claim behind the stock to a later place. In the model above, "held" puts `from_queue`
   one level behind `rival`, and "free" puts both in one tier.
4. The row of the stock is already an inequality in the program
   (`network.py:1205-1208`: `rows.at_least(net_in, 0.0)`). The program can decide itself whether the
   row binds. The guess exists only because the flag also moves the claims.

The reference interpreter has the same rule. On this model it raises `NotCovered` with the same text
[R, x2]. So the comparison of the engine with the interpreter cannot see the issue: both stop alike.

**How far it reaches.** The prototype's committed sweep tables hold 104 runs. 16 stopped: 8 with this
text, 7 with the text of 4.2 and 1 with the text of 4.3 [R, x2, from the CSV files]. The central run
of the uplift sweep is one of them.

**The patch.** [docs/scoping/sliding-bound.patch](../scoping/sliding-bound.patch) applies to HEAD
without a conflict, and its own test passes in a patched copy [R, x2]. It keeps the row of the stock
and gives the claims their free order.

| Question | Answer | Label |
| --- | --- | --- |
| Does it repair `slide.scn` and the model of the page? | Yes. `slide.scn` gives fill 1, from_queue 1, rival 1. The patched interpreter agrees to 4.7e-16. | [R, x2] |
| Which methods does it cover? | Lines and Sparse. A set that a declared solver owns still stops. | [R, x2] |
| Does it repair 4.2 or 4.3? | No. Both stop at the same times with the patch. | [R, x2] |
| Does it settle 4.4? | No. It makes the reading "one tier for the whole part" the answer of record. On the model of the page, one flow then gets about a fifth of its share at its own endpoint, so that a flow at another endpoint gains 10%. | [R, e3] |

So the owner must rule on 4.4 before the patch merges. Section 7.6 gives the two rules and what
each one costs.

### 4.2 "Incompatible crossing levels": a residue of roundoff stops the run

The page lists this as a second symptom of 4.1. It is a different defect.

**The smallest model.** [V] `repro/big_legs.scn` runs on Lines, the method with exact rates. It has
one stock of 100,000,000 L, and one flow with two legs that empties it at 30,000,000.7 L/h.

```text
incompatible crossing levels of tank.water at 3.33333 h: tank.water targets 0 from
2.1111098899999999e-09. the placement at 3.33333 h would split the served fraction of tank.drain
```

- The residue is 2e-17 of the amount that moved.
- The reference interpreter completes this model [V].
- With `scale 100000000 L` on the stock, the run completes [V]. The message does not name `scale`.
- 1e7 L runs. 1e9 L stops with a residue of 2.2e-08, and 1e15 L with 0.0167 [R, x2].
- On Sparse, a tank with a moving rate and legs runs at 300, 3e4 and 3e6 L and stops at 3e8 L [R, x2].
- The prototype declares no `scale`. Its residues are 1e-9 to 4e-8 after 10 to 18 years [R, x2].

**The mechanism.** [V for the code lines; the reading of them R, e1, e7, x2]

1. A stock has two levels: an exact rational balance of what the legs posted (the ledger), and the
   float level that its method calculates. The time of a contact is a float.
2. At a contact, the ledger at that float time does not equal the bound. `Stocks.faces`
   (`napkin/engine/timeline/stocks.py:284-409`) calculates the difference and posts a correction to
   the legs that touch the stock.
3. A flow with legs moves all its legs at one served fraction. A correction of one leg alone "would
   split the served fraction". `stocks.py:552-555` refuses it, by an exact rational comparison.
4. A refused difference that is larger than the band stops the run (`stocks.py:387-403`).
5. The band at a bound is `1e-9 × max(scale, |bound|)` (`run.py:463-476`). At a bound of 0 with no
   declared scale, that is 1e-9 in the unit, whatever amount the stock held.

So the stop compares a residue of float arithmetic with an absolute band of 1e-9. The code applies
change 29 as it is written: "The run fails only when it breaks a hard rule by more than the band of
that rule." But the band of a bound at 0 does not see the amount that moved. Change 29 also says: "A
failure needs a material breach." A residue of 2e-17 of the traffic is not material.

**Why the machinery exists.** The design keeps one level in two places and then reconciles them.
The code that only reconciles is about 750 of the 1,025 lines of `stocks.py`, with hooks inside the
rate functions of four methods (section 5.5). The exact ledger gives books that balance as an
identity. It does not give accuracy: an exact amount is the exact image of an approximate float
(`Fraction.from_float`, or the decimal `repr` of a float, or a quadrature to 1e-13).

**Change.** Now: compare the residue with the amount that moved, not with the band at the bound, and
correct inside that tolerance without the test of the served fraction. Later: one source of truth
for a level (sections 7.6 and 8).

### 4.3 "Integration can make no progress where many rates chatter"

The page says: "Not diagnosed. It may share the cause of the store that cannot slide on its bound."
It does not share it, and nothing chatters.

**The message.** [V] `Sparse._failed` adds "chattering: the rates of {flows} read {stores} through a
condition" to *each* failure of the solver when the table `self.switches` is not empty
(`napkin/engine/timeline/sparse.py:1483-1497`). The table is made once, at the construction of the
set: each stock that a setting of the set reads through a condition (`sparse.py:697-701`). So the
message lists each such flow and stock of the set. The row of the page ("the rates of most CNA and
CNE flows switch back and forth together") repeats that list.

**The stop.** [R, x2, from a run with probes; the code lines V] The stop is `sparse.py:1714-1715`: the
first event of a new segment is at the start of the segment.

1. At 9680.59 h a branch `max(0, x)` turns on. The run had taken steps of 135 h up to there.
2. One stock, `delegation.level`, sits exactly on its lower bound of 1.
3. `settle` releases it, because its net rate with the bound held is +3.8e-20. The test of a release
   is relative to the traffic only (`departure.FACTOR = 1e-12` times the gross rate). It has no floor.
4. The stock leaves the bound at a tangent: its rate starts near zero and grows. The cubic dense
   solution of the first step is one unit in the last place below the bound, 1.35e-4 h after the start.
5. `dense.bound_crossings` compares the dense solution with the exact bound, with no band, and gives
   the start of the step as the time of a crossing
   (`napkin/engine/continuous/dense.py:242-292`).
6. An event at the start of its own segment is "no progress".

So the release accepts a rate of 4e-20, and the next test catches a dip of 4e-16. The two tests use
different tolerances for one question: is this stock on its bound?

**Evidence that it is luck of roundoff.** [R, x2] The same run with one input changed from 0.7 to
0.7000001 completes. 742 small runs of the same pattern did not reach the stop. With the one crossing
at the start of the step skipped, the run continues for 11 more years. The engine with the patch of
4.1 stops at the identical time.

**Change.** One test for "on its bound", with one band, for the release and for the next crossing.
Make the message say what the solver did, not what the table holds.

### 4.4 "Fair sharing equalizes service across a whole tier"

The page says: "No answer is known to be wrong; which reading is meant is open." The answers do
differ from the sentence of the specification, "Each endpoint decides with the values that it
reads", and they change in jumps.

| Model | What the engine gives | Label |
| --- | --- | --- |
| `repro/tier.scn`: an empty pool with 1 L/h in, shared by `rival` and one leg of `make`; `ship` empties the stock that `make` fills. | rival 0.0909, make 0.909, ship 0.909. `rival` and `ship` share no endpoint, and both get 1/11 of their request. | [V] |
| The same without `ship`, or with stock in `made` | 0.5 and 0.5 at the pool. The split at the pool moves from 50/50 to 9/91 when another stock empties. | [R, x2] |
| `repro/order_one_tank.scn`: an endpoint with `outflow.capacity` 1 L/h, shared by `f1` and `f2`; `f2` goes to a full tank. | f1 = 5/6, f2 = 1/6 | [V] |
| `repro/order_two_tanks.scn`: the same, with a second full tank behind the first and the same throughput | f1 = 1, f2 = 0. No failure, no entry of a near tie. | [V] |

The reference interpreter gives the same numbers [R, x2], because it holds the same rule.

**The cause is the cause of 4.1.** [R, e3; the code lines V] A claim has one place in one order for
the whole coupled part. `claim_level` takes the largest depth over all the connections of the claim
(`network.py:267-276`). The tiers are per place, across all endpoints of the part
(`network.py:1261-1264`). Two effects follow:

- A claim that meets two endpoints goes to the later place at both. A stock two steps away changes a
  proportional split at this endpoint (the last two rows of the table).
- A flow can share a tier with the flow that supplies it. Max-min sharing then cuts the supplier to
  lift the consumer, the stock between them changes its direction, and no state holds (4.1).

### 4.5 A relay stops by name, by design

[V] `repro/relay.scn` makes 3 L/h while the stock is at or below 10 L and sells 2 L/h. The run stops
at 5 h on both methods: "chattering: the rates switch back and forth at plant.stock; neither side of
it holds". [numerics.md](../language/numerics.md) states this rule: "If no side holds, the run stops:
the rates chatter." A thermostat stops in the same way, and the same control with a second level
(hysteresis) runs [R, x2].

This is the contract, not a defect. But it is the same gap as 3.1, 4.1 and 4.3. In each, an answer
exists at rest on a surface: a stock on its bound with what arrives equal to what leaves, or a level
at the point where a condition changes. The engine can hold one side or the other, and it has no
state between them. Section 7.6 treats the four as one design question.

### 4.6 The three rows of the notebook

The notebook uses `napkin.store` and `napkin.engine.edits_for`, which are not public. The cause is
that the package has three lazy tables of exports that do not agree with what its own users need
[R, e8]. The public table exports names that nothing imports through it (`instances`, `dynamics`,
`load_package`; in `napkin.engine`: `Cancelled`, `SimulationError`, `paused`, `resume`, `run_all`),
and omits names that the one notebook needs. The other two rows (no test, no pinned versions) are
gaps of the test system (section 5.12).

## 5. Where the design is more complicated than the contract needs

The measure here is the language and the contract, not the shipped models. A feature of the language
is not "unnecessary" because no shipped model uses it. What this section calls unnecessary is a
second copy of a rule, state that two places hold, and machinery that exists to repair an effect of
another choice.

### 5.1 One rule, several copies

This table is the main result of the audit. Each row is one rule of the language or of the engine,
and the number of places that implement it.

| Rule | Copies | Where | Label |
| --- | --- | --- | --- |
| The rates of a set at an instant (sharing) | 8, and the interpreter | `Family._start`; `Instant.alone`; `paired_rates` (recognised again at `declared.py:2202-2240` and `component.py:495-538`); `_grouped`, `_fill`, `water`; `Lines._downstream`; `Instant._general` with `selection`; `Allocation` and `Held`; `Former.problem` with the solve library | [R, e3] |
| The selection order (lexicographic, max-min) | 3 | `selection._share` holds a level by an equality and then repairs it; `solve/fair.py` holds it by a lower bound; the interpreter's `_maxmin` | [R, e3, e6] |
| The program of the selection order | 2 | `Instant._general` (`network.py:1147-1297`); `Former.problem` (`declared.py:259-422`). They already differ on an endpoint request with a route. | [R, e6] |
| The loop that integrates a moving set | 3 | `integrate.radau` (Component); Sparse; MovingDeclared. Three constructions of SciPy's `Radau`: `integrate.py:513`, `sparse.py:1663`, `declared.py:1833`. | [V] |
| The step cap | 3 meanings | Section 3.2 | [V] |
| The time of a crossing | 11 locators, three levels of rigor | [reviews/e5](reviews/e5-sparse-triggers.md) | [R, e5] |
| Sharing at a bound | 2 rules | Local sharing can raise a rate above its request. `Allocation` only cuts. | [V] |
| The level of a stock | 2, and a layer that reconciles them | The exact ledger; the float trajectory; about 750 lines of `stocks.py` | [R, e7, e1] |
| A read of a stock | 7 sources, chosen by the state of the run | `Run.value`, `run.py:574-641` | [R, e1] |
| The method of a set | 2 places | `Plan.connect`; `Ways.build` | [V] |
| The sets that a change can touch | 2 | `Moment._region` (from what changed); `occurrences.py:381-477` with `ways.py:301-356` (from the text of future stages) | [R, e1] |
| Resume | 2 mechanisms | Saved state (`saved.py`); replay of the log (`session.py`) | [R, e7] |
| The check of a program | 2 | `model/semantic.py` and `program/check.py`: 26 diagnostic codes in both, 92 structural refusals written twice | [R, s1, s2] |
| The rules of a declared solver | 3 | `semantic.py:3740-3929`; `model/solvers.py`; `timeline/declared.py` | [R, s1] |
| The resolution of a path | 4 | `semantic.py:2151-2336`; `check.py:312-387`; `proofs.py:411-670`; `plan.py:1998-2206` | [R, e2] |
| The walk of an expression | 124 functions in 33 files dispatch on the kind of a node | Only 4 tables pass the completeness check of `core/ops.py:331-348`. 7 extractors of a linear form, 4 provers of a sign, 3 trampolines. | [R, s2] |
| A collection | 5 representations | REDUCE; a guarded FORMULA; a LOOKUP at plan time; a LOOKUP at the read; DYNAMIC. "The greatest key at or below" is written 3 times, "which entries the `where` keeps" 4 times. | [R, e2] |
| Serialization | 4 serializers, 3 canonical encoders | `value_bytes`; `checkpoint.encode`; `store._encode`; the artifact file | [R, s2, e7] |
| "The code of the engine" | 2 definitions | The checkpoint hashes 87 files. The store follows imports through 80 files, and pays 0.6 s at each import. | [R, e7] |
| The count of the budget of pieces | 2 | `Record.within`; the run's own count | [R, e7] |
| The fit of a history | 2 | `record.fitted`; its scalar copy `_fitted_one` | [R, e7] |
| The budgets of a solve | 2 | `config.Budgets`; `solve.Budget`; the conversion is written 3 times | [R, e6] |
| The origin of a part | 3 calculations, joined by a string | `semantic`, `build`, `evidence`; a mismatch falls back to line 0 with no message | [R, s1] |

Tests keep the copies in agreement. Nothing derives them from one definition. Sections 3 and 4 are
what happens where a test does not look.

### 5.2 Six methods, three loops, no interface

- **The three loops repeat one contract.** Each of Sparse, Component and MovingDeclared has its own
  loop for steps, events, the stall rule and the record of amounts. About 500 of the 658 lines of
  MovingDeclared repeat the roles of Sparse [R, e6]. A shared base would remove 600 to 900 lines
  [R, e5].
- **Component is a closed form and a second integrator.** Its closed forms pay: 6 to 25 times faster
  than Sparse on linear compartments with no upper bound, and exact. Its numerical path is 1.25 to 8
  times *slower* than Sparse on each model that a reviewer ran both ways [R, x3]. The closed form
  refuses a stock with a finite upper bound, also one that the solution cannot reach
  (`continuous/kernels.py:662-663`). [measurements.md](../design/measurements.md) still gives
  Component as 3.6 times faster on a benchmark where it is now 1.4 to 1.7 times slower [R, e4].
- **About 3,300 lines serve Component only** [R, e4]: its field, its roots, its own sharing, its own
  Jacobian pattern, its own recorder.
- **`Way` is not the interface of a method.** [R, e1; spot checks V] The eleven operations that all
  six classes implement are declared nowhere. The constructors have three signatures, so
  `Ways.build` constructs each class by name. Seven hooks of the base have one overrider. The base
  reads attributes that only some subclasses set, with `getattr(self, 'donor', None)` and nine more.
  Callers ask which class they hold, in `ways.py`, `run.py`, `triggers.py`, `stocks.py` and
  `saved.py`. `contacts.py:62-86` writes the internal fields of a method.
- **Sparse is two classes.** A set with no stock goes through 17 branch sites of `sparse.py` [R, e5].
- **Tests choose a method by a patch of a constant.** `plan.LIMIT` is patched 27 times in 15 test
  files, and in one benchmark tool [V]. No supported setting chooses a method, and no test sits at
  the boundary of 150.

### 5.3 Sharing: a procedure where a definition would do

- **Eight implementations** (5.1). The closed forms are fast paths of the general path, but nothing
  proves that. Two of them already differ: for a claim of 1e-13, the closed form gives 9.99e-14 and
  the linear program gives 0.0 [R, e3].
- **The flag of a bound decides five things**: the row of the stock, the membership of the part
  (`network.py:713-716`), the depths (`:327-328`), the capacities that are set to zero (`:216-227`),
  and which closed form applies [R, e3]. Sections 4.1 and 4.4 follow from this.
- **`settle` is a loop of guesses.** It also checks again only the stocks that the current pass
  released (`departure.py:62-72`), so two releases that interact can return flags that do not agree
  [R, e5; shown on a synthetic case only].
- **A linear program solver for two unknowns.** In a 5-year run of the prototype, `selection.select`
  runs 17,211 times on parts of two unknowns. It makes 85,835 HiGHS programs, none larger than 3 by
  3, each on a new HiGHS instance with presolve. That is two thirds of the run [R, e3 and x3, two
  independent counts]. The only reason these parts miss the closed form is "two legs of one flow in
  groups" (`network.py:1043-1044`).
- **The tolerances serve the solver.** Most constants of `selection.py` (`TIGHT`, `FEASIBLE`,
  `ROOM`, `HALVINGS`) exist because HiGHS works to absolute tolerances. The closed forms work in
  ratios and need none [R, e3].
- **The rule "the solve library serves only declared solvers" (change 2) no longer holds.**
  `selection.py:77` imports from it, and `Former.problem` gives it the local claims of flows that the
  solver does not name [R, e3].

### 5.4 Declared solvers: a second builder, a second solver, twenty rungs

- The selection order and its program exist twice (5.1), with different tolerances and opposite
  repairs for one lesson: one holds a level by an equality and adds room, the other fixes it just
  below the level [R, e6].
- **Twenty rungs of retry and fallback** [R, e6] come from three choices: a float simplex does a
  lexicographic optimisation, so a rank that is known to 1e-7 must hold exactly for the next rank; the
  fixed levels make thin faces; and a warm HiGHS instance is edited in place (about 270 lines),
  although `Ways.renew()` replaces the instance at each round. Fault injection alone reaches several
  rungs.
- 31 named constants and 6 literals in `declared.py` and `solve/`; the documentation lists 13. The
  HiGHS tolerance 1e-7 has four names [R, e6].
- The compiler refuses the forms of a solver that the engine does not support, for model text only.
  A program from `Builder` stops at 0 h [R, e6, s1].
- The cache of MovingDeclared saves one solve in 455 [R, e6]. The open point about it in
  [owners.md](../engine/owners.md) is stale: the key already holds the flags (`declared.py:1711`) [V].

### 5.5 One stock, two levels

Sections 4.2 and 4.3 are effects of this choice. Its cost in code:

| Code that only reconciles the ledger with the trajectory | Lines |
| --- | --- |
| `stocks.py`: `ContactInterval`; `faces`, `_feasibility`, `_corrects_integral`; `physical_face_net`, `admits_rates`, `_flow_limits`, `_over_capacity`; `face_shares`, `adjust`; `project`; `_contact_factors` (an elimination in fractions); `RestingRates`, `RestingAmounts`; the placements | about 750 of 1,025 |
| Contact groups and placement in `run.py`, `way.py`, `contacts.py`, `ways.py`, `occurrences.py`, `moment.py` | about 474 |
| The same in `triggers.py` and `declared.py` | about 230 |
| Hooks inside the rate functions of four methods (`sparse.py:974`, `fields.py:256`, `declared.py:1385`, `:1743`, `lines.py:240`) | |

- On washington_dc, `Stocks.physical_face_net` is 14.2% of a profiled run and `Stocks.point` 8.5%
  [R, e7]. The first evaluates a capacity formula at each call.
- One stock had three values at one instant: 5.47e-08 (ledger with its correction), 2.49e-08 (the
  raw books) and 9.34e-08 (trajectory). Section 3.5 fails on that difference [R, e7].
- `Run.value` answers a stock from one of seven sources. It reads the ledger only when
  `t == self.now == self.accepted`, no trial is open and the phase is not `settle`
  (`run.py:608-611`). So one read gives two numbers that differ in the last places, by caller and by
  phase [R, e1].
- The amounts of moving legs come from a quadrature with a fallback. In the prototype, 51% of the
  run is inside that fallback (`continuous/transfers.py:352-400`): 220 of 538 calls fall back, and
  each node of the quadrature is a whole solve of local sharing [R, x3]. Held amounts use a decimal
  context of 1,300 digits (`transfers.py:195`) [V].
- The arithmetic of the ledger itself is cheap and bounded: denominators stay under 260 bits, and
  posts are 0.1 to 0.3% of a run [R, x3, e7]. The cost is the layer around it, not the fractions.
- `LEDGER_PROBE` is a global for tests on these paths (`stocks.py:36`, `run.py:611`).

### 5.6 Switches: probes where a derivative would do, and no rest state

[R, e4] The skeleton is sound: comparison pairs as event functions, a band, and a field that holds
its branches for a segment (`branch_expression`). The choice of the side after an event is not:

- a step of `sqrt(eps)` along the drift;
- a walk over 8 neighbour floats of the clock (`integrate.py:1078-1088`);
- trials of DOP853 on a ladder of 1 to 32 steps;
- a fixed point with a limit of 27, then a search over 3^k sides for k up to 3 (`:1121-1163`).

`affine_departure` is the analytic rule, for affine operands only. `core/derivatives.py` can
differentiate any formula, and only `rate_guard` uses it. The engine has no state "at rest on a
surface" (sections 3.1, 4.1, 4.3, 4.5). Sparse decides its mode as `_flags(); _sides(); _flags()`
(`sparse.py:1162-1200`), and MovingDeclared in the opposite order (`declared.py:1774-1813`). Neither
is a joint fixed point [R, e5].

### 5.7 `Run`, `Plan` and `Ways`

[R, e1, e2; spot checks V]

- **`Run`** has 1,145 lines, 47 attributes and 66 methods. Other files of the timeline hold about
  760 references to `run.`.
- **`run.now` is a global that the methods move.** Sparse, MovingDeclared and Lines assign it while
  they integrate ahead (ten sites: `sparse.py:1623, 1625, 1643, 1685, 1778`; `declared.py:1472,
  1881, 2031`; `lines.py:412`). `Run.value` depends on it. Section 3.1 shows a failure with the time
  0 h, and one "at 182.9 h" in a run that had accepted 170.5 h.
- **The plan is state of the run.** `Plan` has 112 methods and 68 attributes. The run adds
  occurrences, definitions, allocations and endpoints to it, and writes each change to `plan.log`. A
  checkpoint and each `Reader` replay that log. `define()` clears four caches by hand. 85 members of
  `Plan` are used from 27 modules, and 13 attributes are written from outside.
- **`Ways`** keeps 16 registries in step by hand; `retire` undoes ten of them.
- **A failed commit is undone by hand** in four objects (`_Savepoint`, `moment.py:258-330`).
- **A rebuild repeats the whole decision of the start.** On the prototype one build takes 456 ms, and
  94% is the first `publish`: 60 to 70 evaluations of the network. `rounds` settles once for each
  round, so a set that two rounds touch is built twice at one instant. In a run of half a year, 3 of
  5 decisions were never used.
- **Each moment visits each set, trigger and history.** For independent members, the steps of the
  solver grow in proportion, and the calls of the services grow 9 to 15 times for 4 times the members
  (`Ways.peek`, `ways.py:183-190`; `accept_incoming`, `:224-232`) [R, x3].

### 5.8 Record, reader, checkpoint and store

[R, e7]

- `saved.py` (1,086 lines) writes the state of each class field by field. It reads private fields
  of the HiGHS solver through a private import. Section 3.5 is a field that the list missed.
- The `Recorder` has three jobs (raw storage, fit, count) in 858 lines and about 28 fields that grow
  with the run. `formula()` has 125 lines and 11 parameters.
- The record has two shapes for one thing: Component writes fitted curves of 9 coefficients, Sparse
  step polynomials of 4 [R, x3]. Numbers enter the record as numpy scalars or as Python floats, by
  path, so two equal records can pickle differently [R, x3].
- A checkpoint carries the whole record up to its stop: 8.9 MB of text for heat_wave_blackout
  [R, x3].
- A resumed run of Sparse is not bit for bit the uninterrupted run. The live run keeps the solver
  and its step control across windows. The checkpoint keeps only the last step. On one catalogue
  run, 3 of 320 histories differ by up to 7.5e-5 of their scale, inside the declared tolerance
  [R, x3].
- The store holds pickles, takes the size of each entry at each save, and never removes a lock.

### 5.9 The compiler, the program and the core

- **`semantic.py` has 5,561 lines. Its class `Resolver` has 3,560 lines and 121 methods**, with four
  different devices against recursion [R, s1].
- **Two front ends, one of them weaker** (section 3.9).
- **The comparison band is a run-time engine of its own**: about 1,050 lines, 12 consumers, and a
  cache `floors` that six sites clear by hand [R, s2]. It carries a scale through products, quotients,
  `if` and keyed reads at run time. Fixing the floor of each comparison at compile time would remove
  most of it. This needs a decision, not a measurement on the shipped models.
- **`proofs.py`**: about 750 lines serve one option, `--lag` [R, s2].
- **The plan types each path again** (5.1), which is why it has 35 refusals that say "(a type error)".
- About 185 lines in five files recognise forms of language 0.0.1 only to refuse them (section 6.3).

### 5.10 Tolerances and constants

`napkin/engine` has 72 numeric constants at module level [V].

| Name | Values | Label |
| --- | --- | --- |
| `TIGHT` | 1e-9 in `selection.py`, 1e-10 in `solve/kept.py` | [V] |
| `FEASIBLE` | 1e-9 in `selection.py`, 1e-7 in `solve/distance.py` | [V] |
| `NEAR` | 1e-9 in `solve/ranked.py`, 1e-6 in `declared.py` | [V] |
| `LIMIT` | 150 in `plan.py`, 100,000 in `sampling.py` | [V] |
| "On its bound" | released at 1e-12 of the traffic with no floor; caught again with no band (4.3); held at 1e-9 of the scale (4.2) | [V] |
| `rtol` | 1e-9. It is the tolerance of integration and the factor of the comparison band (`program/config.py:99-105`, `plan.py:526`). The band is no wider than the error that it must absorb. | [R, e1] |
| Defaults | `rtol` 1e-9 and `atol` 1e-10, against the owner's "1e-7 against 1e-10 means nothing" | [R, e4] |
| One literal | `brentq(…, xtol=1e-14)` at `occurrences.py:583`; the other crossings use `Numerics.crossing`, 1e-8 h | [R, e1] |

### 5.11 Private parts of SciPy

The engine reads or writes internals of SciPy in more than a dozen places [V]: `scipy.integrate._ivp.radau.C`
(`rate_guard.py:16`, `transfers.py:21`, `sparse.py:59`, `record.py:115`); copies of `vars(solver)`
(`integrate.py:540`, `rate_guard.py:520`, `solvers.py:114-127`, `sparse.py:1562`); `_estimate_error`
of DOP853 (`integrate.py:860`);
`scipy.optimize._highspy._core` (`continuous/highs.py:22`, `solve/kept.py:51`, `saved.py:55`); a
replaced `solver.fun`
(`transfers.py:282-289`); writes of `solver.t_bound` and `status` (`sparse.py:1681-1684`). The
project allows `scipy>=1.18,<2`. A minor release of SciPy can break each of these.

### 5.12 Tests, the reference interpreter and the tools

[R, t1; counts spot-checked V]

- **No workflow runs on GitHub** ([CONTRIBUTING.md](../../CONTRIBUTING.md): "No workflow runs on
  GitHub"). The everyday tier takes 836 s on 4 cores.
- **The engine tests pin mechanisms.** 126 of the 249 files of `tests/engine` import submodules of
  the engine. 160 patches of `napkin` sit in 82 files. 426 assertions test the words of a failure.
  `Plan.connect` is patched 17 times. Each merge of section 7.5 must also rewrite such tests.
- **The interpreter shares the rulings.** It shares no code with the engine, but about 600 lines
  repeat the engine's numerical rulings, and it calls HiGHS through `scipy.optimize.linprog`
  (`tests/reference/order.py:197`). So it stops where the engine stops (4.1) and equalizes where the
  engine equalizes (4.4).
- **The interpreter covers no feedback.** It raises `NotCovered` at 38 sites. Of 167 small models,
  it ran 60 and refused 107 [R, x2]. It covers no request that reads a stock in a loop. So nothing
  outside the engine checks Component against Sparse on the models that need them. The catalogue
  tests never use the interpreter.
- **The normative sources are outside the tree.** The code cites rulings such as `(R-A4a-04)` 43
  times; no file defines them. Of 95 commit references in tracked text, 5 resolve in this clone. The
  specification is at `git show af5428b:scratch/…`.
- **Coverage.** The everyday tier executes 93.9% of the statements. A run of every named run of 9
  shipped models executes 54.5% of the 20,583 statements of the engine. 8,090 statements run only in
  tests, and 1,274 in neither [V]. The first number says that the tests are wide. The second says
  that the general paths rest on synthetic tests, written by the same hand as the code: all of
  `declared.py` and `solve/`, keyed reads, a `where` over flows, the budget of pieces.
- **Gaps.** 74 `scn` blocks of the documentation are not compiled by a test. The notebook has no
  test. The wheel is built only with `--release`. No baseline of results is stored.

### 5.13 Where the time goes

[R, x3] The numerical work is a small part of a run. SciPy's steps of Radau are 0.3 to 4% of the CPU
time of the large shipped runs. The rest is Python around them:

| Share of CPU time | iv_fluid | lumberton | heat_wave | washington_dc | prototype |
| --- | --- | --- | --- | --- | --- |
| Interpreted expressions | 26.6% | 15.5% | 14.0% | 15.6% | 1.1% |
| Settings of Sparse for an evaluation of the field | | 14.5% | 21.5% | 16.9% | 13.5% |
| Triggers | 15.8% | 11.7% | 10.3% | 6.3% | 0.1% |
| Queries of the plan at run time | 17.6% | 9.5% | 13.7% | 6.1% | 0.4% |
| Local sharing by HiGHS | | 0.2% | | 11.3% | 66.7% |
| Ledger | 2.5% | 4.7% | 6.5% | 10.2% | 0.5% |
| The step of Radau without the field | | 4.2% | 3.0% | 1.0% | 0.3% |

- `Plan.expansion` is not memoized (`plan.py:2735-2739`): 866,844 calls in heat_wave_blackout.
- The report of a run costs 0.2 to 3.3 times the run (section 3.10).
- cProfile gives wrong cumulative times on runs that call HiGHS under Python 3.13, and
  `tools/bench/measure.py` attributes time through those numbers [R, x3]. So the published profile
  tables need a check.
- The engine is deterministic to the bit: equal records and equal SHA-256 across processes and hash
  seeds on 7 models [R, x3]. Where two methods both see every branch, they agree to 1e-10 or better.

## 6. Backward compatibility and dead code

### 6.1 The size of it

A reviewer indexed all 697 tracked Python files (6,709 definitions under `napkin/`), followed each
name through the imports and the three lazy export tables, and searched the whole repository for
each item [R, x1].

| Kind | Size |
| --- | --- |
| Python that no valid model can reach through an entry point | about 1,200 lines, 1.5% of `napkin/` |
| One orphan JSON schema | 1,112 lines |
| Code for tests and benchmarks that sits in production modules | about 350 lines, and five hooks |
| Compatibility with formats that cannot arrive | about 60 lines in 8 places |
| Recognition of language 0.0.1, only to refuse it | about 185 lines, about 30 tests |
| Old tools, tests and results of the migration | about 1,060 lines of Python and 91 result files (4.1 MB) |

The package is tight. It has no star import, no live version shim, and one branch on a constant for
tests. **Dead code is not where the weight of the engine is.** The weight is the live copies of
section 5: the merges of section 7.5 remove more lines than this whole section. The larger risk is
the last table (6.7): code that models can reach and that only synthetic tests run.

### 6.2 Code that no model can reach

Each row has no caller in production. "Tests" in the last column means that a test is the only user.

| What | Where | Lines | Still used by | Label |
| --- | --- | --- | --- | --- |
| `report.schema.json`. No call validates against it, and no code makes its required keys `library_hash` and `effective_edits`. The compiler still parses it at each import. | `napkin/schema/`; `model/load.py:126-128` | 1,112 | one test of its version constant | [V] |
| The solver adapters and the SUNDIALS path. Production imports `radau_rate` and `retry_shorter` only. `sundials4py` is no dependency and is not installed, so about 175 lines never ran. | `engine/solvers.py:55-378` | 273 | `tests/engine/test_solver_adapters.py` (421 lines) | [V] |
| `uncertain.py` has no importer. `types.py` is imported by `uncertain.py` only. | `napkin/model/` | 283 | none | [V] |
| Dead names of `ir.py`: `LANGUAGE_VERSION = '0.0.1'`, `freeze`, `thaw`, `DRAWN`, `TYPED = 'napkin.model.structure'` (no such module), nine more. | `model/ir.py:22-27, 61-108` | 43 | none | [R] |
| The node kind `Foreign` and its handlers. Only the Python-text reader makes one, and `program/canonical.py:55-56` refuses it, so no program can hold one. | `core/expr.py`; `evaluation.py:545-569`; `intervals.py:677-704`; `units.py:502-517`; `faces.py:63-67, 85-92`; arms in `arrays.py:113`, `sparse.py:338`, `proofs.py:193` | 157 | about 6 test files | [R] |
| The Python-text reader of expressions. Production reads one text, `'0'` (`continuous/integrate.py:25`). | `core/expr.py:320-402, 447-451`, and helpers at `:74, 384-444` | 110 | 222 references in tests: move it under `tests/` | [R] |
| Estimators: `replicate_interval`, `spent`, `until_narrow`, `control_variate`, `TooManyPaths`, `every_path`, `weighted`. Production uses `mean_interval` and `quantile_interval`. | `engine/estimators.py:39-48, 88-195` | 108 | one test file. The changelog names them: confirm that they are no API. | [R] |
| Checks of distributions: `problems`, `support`, `central`, `_finite`, `_mass`, `TOTAL_TOLERANCE`. | `napkin/distributions.py:49-117, 185-193` | 70 | the dead `uncertain.py`, one test file | [R] |
| `Expression`, `compile_expression`, `infer`, `validate_domains`, `domain_prover`. | `napkin/expressions.py:54-92, 143-149, 186-202` | 59 | 4 test files; three names as strings in `tools/bench/measure.py:52-59` | [R] |
| `core/faces.py` and `stock_face_dependencies`. The one caller always passes an empty set. | `core/faces.py`; `continuous/kernels.py:453-454, 498` | 113 | 3 test files | [R] |
| Conveniences of `Problem`: `column` (no reference), `row`, `equal`, `at_most`, `at_least`, `positive_part`, `maximize`, `claims`. | `engine/solve/problem.py:91-230` | 44 | `tests/engine/solve` | [R] |
| Leftovers of Component: `kernels.Segment`; `solver_step` (always `math.inf`); `resolution_policy`, `actual_max_step_h` and `integration_segments` (written, never read; the list grows with each segment); `Run.zero_faces` (always empty, and a field of the checkpoint); `base` (always zeros); `Advance.exact`; `Network.flow_index`, `Network.horizon`. | `continuous/kernels.py:64-69`; `system.py:43-60, 152-159`; `segment.py:29, 55`; `component.py:105, 142` | about 60 | two monkeypatches in tests | [R] |
| Leftovers of the timeline: three `booked_through` properties; the third result of `next_moment` and the `met` of `Moment.at` (always `set()`); fallbacks for a missing `breaks`; `Plan.statement`; `Plan.expanded_ever`; the defaults of `Connected`; `Vector.derived`; `Family.refresh`, `Lines.refresh`; `Instant.rates`; the `still` branch of `MovingDeclared.motion` and its `_cache`; the body of `highs.bounded`. | `way.py:124-127, 173-176`; `sparse.py:207-209, 1411`; `run.py:1180, 1247`; `moment.py:409-415`; `occurrences.py:563, 599`; `triggers.py:902`; `plan.py:343-349, 911-915, 1561-1567`; `declared.py:2143-2149` | about 120 | a few test lines | [R] |
| Six counters of `Work` that are written and never read. | `engine/solve/solver.py:76-85` | 13 | none | [R] |
| `record.KINDS` (read by one test, enforced nowhere); two wrappers in `proofs.py`; `Checkpoint.edit(key=)` and `_key`. | `program/record.py:83-102`; `proofs.py:171, 198`; `program/checkpoint.py:185-192, 217-225` | 40 | 2 tests; `docs/engine/README.md:385` | [R] |
| Twelve parameters that no call in the repository passes: `Way.advance(record=)`, `Breaks(passing=)`, `Placements(levels=)`, `Family.begin(t=)`, `Lines.begin(t=)`, `Stepped.name_at(incoming=)`, `Triggers._atoms(positive=)`, `Classifier.proven_zero(assumptions=)`, `_fitted_one(name=)`, `record.named(plan=)`, `Plan.project(origin=)`, `store.verify(rng=)`. | `way.py:198`; `checkpoints.py:118`; `contacts.py:10`; `family.py:329`; `lines.py:259`; `run.py:140`; `triggers.py:536`; `kernels.py:205`; `record.py:373, 1909`; `plan.py:2531`; `store.py:586` | | none | [R] |
| `tools/publish/texts.py` (113 lines, no importer); `tests/processes.py`; `scenarios/cyber_learning_loop/historical/tests/rest_point.py` (945 lines). | | about 1,060 | none | [R] |

**One hidden coupling to move first.** [V] `model/ir.py:57` registers a pickle reducer for
`MappingProxyType`. `core/units.py:216` wraps the table of a `UnitRegistry` in that type. In a new
process, `pickle.dumps(UnitRegistry(...))` raises "cannot pickle 'mappingproxy' object" until
`napkin.model.ir` is imported. Move that line into `core/units.py` before the dead names of `ir.py`
go.

### 6.3 Backward compatibility

| Shim | Where | Why nothing can need it | Label |
| --- | --- | --- | --- |
| "Older checkpoints": `Stocks.restore_missing` ("Older checkpoints posted some stocks lazily"); the default of `Checkpoint.stops` and `checkpoint.stops or (stop,)`; `Manifest.check_times = None` ("Older records have no check clock"); reads that tolerate a missing key that `save` always writes; an earlier text form of an empty field | `timeline/stocks.py:203-223`; `program/checkpoint.py:183, 293-294`; `checkpoints.py:400`; `program/record.py:266`; `saved.py:821, 890-907, 912, 925` | A checkpoint names the SHA-256 of each source file of `engine/`, `program/` and `core/` (`checkpoints.py:56-75`). `resume` and `Session.restored` refuse any other value (`timeline/__init__.py:76-79`). `loads` reads `napkin checkpoint 2` only. An entry of the store in another format is a miss. So each edit of the code makes each older checkpoint unreadable. In 40 resumes, `restore_missing` added nothing [R, x3]. | [V] for the hash and the refusal |
| The legacy argument `model` of `report()` ("Older callers supply a declared model") | `engine/report.py:190-201` | No production caller passes a declared model. 2 tools and 19 tests do. The fallback imports the compiler into the engine. | [R] |
| A docstring that promises a fallback for a record with no check times, where the code raises | `program/record.py:68-69`, `:396-398` | | [R] |
| The retired forms of language 0.0.1: the tables `GONE`, `RETIRED`, `DELAYED`, `TIMESCALES`, `COPIES`, `ROLES`, and the refusals of `sees`, `choose`, `diff`, `chance(`, `size`, `within`, `at T:`, `assert initially` | `model/language/lex.py:32-38`; `parse.py:40-130`; five files, about 185 lines | They are deliberate hints for a writer of old model text. 24 of 42 old forms get a message, and `RETIRED['versus']` cannot fire on real old text. The changelog calls the engine unreleased, so no model outside this repository is in the old language. The decision is the owner's. | [V] for the tables |
| The retired notation of units (hyphens and powers) | `core/units.py:185-187, 223-251` | The language refuses it. Tests and `tools/evidence/adopt.py:79` still use it. | [R, s2] |
| `{'expr': node}`, a dict of one key, and `nodes.read(...)` on what is already a node | `timeline/component.py:396`; `integrate.py:737, 785, 1250`; `kernels.py:209, 257, 286, 403, 566` | Residue of the dict structures before the rewrite. | [R] |
| `LANGUAGE_VERSION = '0.0.1'` in `ir.py`, against `'0.2.3'` in `program/artifact.py:59` | | | [R] |
| 91 result files of the old publisher (`runs.json`, `runs.csv`, `methods.md`, `assumption-review.json`, `source-verification.json`) | `scenarios/*/results/` | The publisher no longer writes them. The changelog keeps them "as history". `tools/compare.py` still reads the old `runs.json` and has no caller. Five catalogue tests compare with outputs of the retired engine. | [V] for the count and the size |
| The docstring of `napkin/model/__init__.py`: the modules `ir`, `views`, `uncertain` and `analysis/` "hold work of the old compiler that a later stage ports" | `model/__init__.py:7-9` | `analysis/` does not exist. `views.py` is a live module. Nothing imports `uncertain.py`. | [V] |

### 6.4 Hooks for tests and benchmarks in production code

| Hook | Where | Readers |
| --- | --- | --- |
| `LEDGER_PROBE`, `probed()`: "Test-only … Zero in every real run" | `timeline/stocks.py:31-51`, `:694`; `run.py:611` | 2 engine tests, 3 scenario tests |
| `Ways._check_continuation` | `timeline/ways.py:76, 409-412, 446-454` | `tests/engine/solver_guard.py` |
| `Work.programs`, `renewals`, `superlu`, `methods`; `Answer.work`, `Answer.optima` | `engine/solve/solver.py:76-96` | `tests/engine/solve` |
| `store.counts` | `store.py:90, 575, 579` | 4 test files |
| The result of `post_stock` | `timeline/stocks.py:257-264` | `tools/bench/port_benchmark.py`, one test |
| `radau(check=None)`, and roots as plain callables | `continuous/integrate.py:480, 524, 530-535` | `tests/engine/test_radau.py` |
| `Run.prepare(now=True)`, `Run._now`, `ComponentWay.refresh`: a second start that `run()` never takes | `timeline/run.py:942-995`; `component.py:556-560` | `napkin/dynamics/field.py`; 13 test files start a run this way |
| `progress`, `cancel`, `Cancelled`, `POLL`, through four layers of the study functions | `engine/spread.py`, `uncertainty.py`, `study.py` | no production caller |

`tools/bench/port_benchmark.py:146-205` also wraps eleven methods of the engine by name.

### 6.5 Settings that nothing can set

[R, x1, s2] Of the scalar settings of `program/config.py`, production sets `Numerics.max_step` only
(from `resolution`), and `rtol` and `atol_factor` when a `Reader` replays a record. `Limits` (3
fields), `Budgets` (3), `Numerics.max_evaluations`, `Numerics.crossing` and `Request.pieces` have no
flag of a command and no statement of the language. Tests set them. These are parts of the contract
(the budget of pieces is in the engine README), so they are not dead. A user cannot reach them.
Decide for each: give it a statement or a flag, or make it a constant.

### 6.6 Documents that the code has left behind

| Document | What it says | What the code does |
| --- | --- | --- |
| `docs/engine/methods.md:267-279` | The step cap is the rule of "a numerical method"; a shorter `resolution` finds a pulse. | True for Component only (3.2). |
| `docs/language/numerics.md:269` | `max_step` is "The longest step of integration". | `methods.md:268` says that it does not limit the steps. Each is true for one method. |
| `docs/engine/README.md:117-118` | "The plan chooses the method from the set alone." | `Ways.build` changes it (3.3). |
| `docs/compiler.md:294-295` | "a model text and a program that a test builds have one set of rules" | Not so (3.9). |
| `docs/language/flows-and-solvers.md:124-126`, D15 | `capacity = formula(this.x.request)` makes a request hard. | Component needs the same text (3.3). |
| `docs/design/README.md:153` | The engine drives Radau through `napkin/engine/solvers.py`. | Each method builds `Radau` itself. |
| `docs/design/measurements.md:161-200`, `:343` | Component is 3.6 times faster on the tanks; 77,548 calls of the general path fall to 0. | Component is 1.4 to 1.7 times slower there; the half-year run of the prototype makes 1,299 calls at HEAD [R, e4, e1]. |
| `docs/engine/owners.md:187-190`, `:129` | An open point on the cache of MovingDeclared; `restore_missing`. | The key already holds the flags (`declared.py:1711`) [V]; 6.3. |
| `docs/known-issues.md` | Three rows of the engine. | Section 4, and the defects of section 3 are missing. |
| `docs/engine/solver.md:106-111` and `docs/language/flows-and-solvers.md:463-470` | Two different statements on a relation under a condition. | The compiler and the run also disagree [R, e6]. |
| `napkin/store.py:21-22` | Stops are "no part of the key". | `key` encodes them (`:394`), and a test asserts it. |
| `continuous/highs.py:1` | Cites `fields.Field._linear_program`. | No such function. |
| `timeline/occurrences.py:21-24` | Cites change 26. | Change 27 replaced it. |
| `tests/audit/README.md` | Describes a defect as current. | It is repaired [R, t1]. |
| `.gitignore` | Lists `/prototypes/`. | 30 files there are tracked. |

### 6.7 Not dead: code that models can reach and that only synthetic tests run

Do not delete these. They are the parts of the engine that the next model will reach first, and the
places where sections 3 and 4 found defects with models of a few lines.

| Path | Size | Who runs it today |
| --- | --- | --- |
| Declared solvers: `timeline/declared.py`, `engine/solve/`, `model/solvers.py`. No shipped model has the word `solver` or a route `<->`. | 5,380 lines | 83 test files, one benchmark |
| Keyed reads, a `where` over flows, tables, endpoint requests, `proportional()` | in `plan.py`, `collections.py`, `region.py` | synthetic tests |
| The exact history of a reduction: `Recorder._reduction`, `collections.history_of`. A pipe `SOURCE -> SINK` whose request reads a sum reaches it. | 142 lines | **no test and no model** |
| The certificate of the closed form "coupled repayment". A wrong certificate would give a wrong closed form with no failure. | `continuous/kernels.py:392-494` | **no test executes it** |
| `RateGuard._order`; `band_edges`; both retry loops of `numerical_segment` | `rate_guard.py:344-375`; `integrate.py:1457-1459, 1571-1579, 1787-1802` | **no everyday test** |
| 56 of the 59 refusals of the plan | `timeline/plan.py` | no test (3.6) |
| The closed form by a matrix exponential | `continuous/kernels.py` | the documentation's model and synthetic tests |
| A set that reads the rates of another set | `ways.py:555-603` | synthetic tests |
| Local trials of Sparse and the prediction that serves them. They ran 0 times in 227 prepared steps, 0 in 51 and 3 in 248 on three shipped runs. | `sparse.py:1534-1551`; `occurrences.py:381-477`; `ways.py:301-356` | two test files |
| Resume from saved state; the budget of pieces; edited runs in the store | `saved.py`; `program/record.py`; `store.py` | small sources in tests; four fixtures of `tools/verify.py` |
| `napkin.dynamics`: a public package that only tests use. The engine keeps hooks for it (6.4). | 1,558 lines | `tests/dynamics`. Decide: an API with users, or remove it with its hooks. |
| The artifact file of a program: documented, with no reader and no writer in production | `program/artifact.py:257-360`; `canonical.py:126-253` | tests |

## 7. How to improve the engine and the system

### 7.1 Principles

Each defect of sections 3 and 4 breaks one of these six rules. The plan below applies them in an
order that keeps the tests green at each step.

1. **One rule has one implementation.** A fast path is a special case of the general path, and a
   test or a check at run time proves that. It is not an independent copy.
2. **The method is a matter of speed only.** One model gives one answer, or one named failure, on
   each method that can hold its set.
3. **No different answer without a name.** Where a method cannot see a change, it stops by name.
4. **No strictness at the size of roundoff.** "On its bound" and "on its switch" have one test and
   one band each. A failure needs a material breach (change 29).
5. **An answer at rest on a surface is a state.** The engine does not need to choose a side where
   the answer is on the surface.
6. **The verification can see the defect.** Methods are compared with each other, the reference
   interpreter covers feedback, and a machine runs the tests at each push.

### 7.2 Stage 0: make the defects visible

This stage changes no answer. It takes days, and each later stage needs it.

| Step | What | Why |
| --- | --- | --- |
| 0.1 | Add the defects of section 3 to [known-issues.md](../known-issues.md), and correct its three rows of the engine (section 4). | A modeler who meets a stop today finds no row. Two rows give a wrong cause. |
| 0.2 | Add each reproduction of `docs/audit/repro/` as a test that must fail today (`xfail(strict=True)`). | Each repair then changes one test, and a repair that is lost shows at once. |
| 0.3 | A supported choice of method: one argument, for example `Plan.of(program, config, ways=…)`. Replace the 27 patches of `plan.LIMIT`. | Tests and users can then run one model on each method. About 30 lines of the engine [R, t1]. |
| 0.4 | A differential test: each small model runs on each method that can hold its set, and on the reference interpreter where it covers the model. A difference of result or of failure is a failure of the test. | This test would have found 3.1, 3.2, 3.3, 3.4 and the boundary of 150. The first models are the ones of this audit and the 200 networks of `test_clock_moments.py` with the skip of `NO_ANSWER` removed. |
| 0.5 | Repair `_rises` in the reference interpreter (one line, 3.4). | A wrong reference hides the engine's defects and blocks 0.4. |
| 0.6 | One workflow on GitHub: the everyday tier and the build of the wheel. | Today nothing runs unless a person runs it. |
| 0.7 | Copy the normative sources into `docs/`: the specification that lives at `git show af5428b:scratch/…`, and the rulings that the code cites 43 times. | A reviewer cannot check code against a ruling that no file holds. |

### 7.3 Stage 1: repairs that need no ruling

Each row is a local change. None changes an answer that is right today.

| # | Repair | Section | Where | Guard |
| --- | --- | --- | --- | --- |
| 1 | **Sparse sees each change of a condition.** At each accepted step, compare each held side with the actual side; locate the change, or stop by name. Read the conditions on the dense solution at each step cap, as Component does. | 3.2 | `sparse.py:1048-1087`, `:1663-1672` | `window.py`, `pulse*.scn` |
| 2 | **Component gives the set to Sparse where it would refuse.** Remove the skip of `NO_ANSWER`. Test at 150 and 151 stocks. | 3.3 | `component.py:237-255`, `plan.py:3017-3024` | `refuse.scn`, `boundary_150.py`, `component_refusals.py` |
| 3 | **The sign of a request is tested at accepted states, inside the band.** A trial state never stops a run. | 3.1 | `fields.py:214-226`, `lines.py:449-452` | `goal_plain.scn`, `logistic.scn` |
| 4 | **A continuous switch has no wrong side.** Where both branches of a comparison give one value on the surface (`max`, `min`, `abs`), each side holds. `consistent_departure` accepts that. | 3.1 | `integrate.py:1121-1163` | `goal_max.scn` |
| 5 | **A residue of roundoff does not stop a run.** Compare the residue of a placement with the amount that moved, spread a correction over the legs of a flow in proportion, and name `scale` in the message. | 4.2 | `stocks.py:370-403`, `:545-556`; `run.py:463-476` | `big_legs.scn` |
| 6 | **One test for "on its bound".** The release and the search for the next crossing use one band. A crossing at the start of a step inside that band is no event. | 4.3 | `departure.py:45-73`, `dense.py:242-292`, `sparse.py:1714-1715` | the prototype run of 4.3; `repro/tangent.scn` |
| 7 | **The checkpoint saves `opening_levels`.** Add a test that stops each catalogue run at each of its stops and calls `Run.restored`. | 3.5 | `saved.py:270-297`, `:789-791` | `resume.py` |
| 8 | **Each refusal is a named failure.** `Run._go` catches `Outside` and the `ValueError` of the solve library. `Plan.__init__` binds each stage expression, so that no type error starts in the middle of a run. | 3.6 | `run.py:1060`, `occurrences.py:119-132`, `solve/kept.py` | `uncaught_refusals.py` |
| 9 | **MovingDeclared has no limit of size.** Remove `MOVING`; count each trial solve against `max_evaluations`. | 3.8 | `declared.py:155`, `:1535-1545` | `tests/engine/test_moving_solver_bounds.py` |
| 10 | **A held stock reads its bound.** Record the residue of its rates as roundoff; do not integrate it. | 3.7 | `stocks.py` | `tier.scn` at 100 h |
| 11 | **Messages say what happened.** The time of a failure is the last accepted time, never 0 h for a later stop. Times print in full. One rule has one text. "Chattering" appears only when a reversal was seen. | 3.1, 4.3 | `fields.py:226`, `family.py:279`, `lines.py:452`, `sparse.py:1483-1498`, `stocks.py:393` | assertions on the kind of a failure, not on its words |
| 12 | **`napkin run` builds trails on request.** `Proofs.reads` builds its graph once for a report. | 3.10 | `commands/run.py:130-150`, `report.py:236-246`, `proofs.py:1298-1319` | `tests/engine/test_report.py` |
| 13 | **Cheap speed that changes no answer:** a memo for `Plan.expansion`; one `Reader` for a record, with the `Numerics` of the run in the manifest; `connect` without the product of flows and leaves; `napkin sample` runs the central run once. | 3.10, 5.13 | `plan.py:2735-2739`, `:2902-2941`; `record.py:2481-2489`; `commands/sample.py:157` | the records of `tools/verify.py` |
| 14 | **The store.** Add `qdldl` to the key; remove a lock file with its entry. | 3.10 | `store.py:321-336` | `tests/test_store.py` |
| 15 | **The documents.** Correct the rows of section 6.6. | 6.6 | | |

Repair 5 changes which band a placement uses. That agrees with change 29 ("A failure needs a material
breach"), but the owner should confirm the size of the band: the amount that moved, or the size that
`Run.sizes_of` already derives.

### 7.4 Stage 2: remove the residue

Section 6 is the list. The order matters in three places.

1. Move the pickle reducer from `model/ir.py:57` to `core/units.py`. Then delete the dead names of
   `ir.py`, `uncertain.py` and `types.py`.
2. Delete each row of 6.2 with the tests that test only that row. Move the Python-text reader of
   expressions under `tests/`, where its 222 users are.
3. Delete the shims of 6.3 for older checkpoints and older records. The hash of the engine code
   already refuses each older file.
4. Give `report()` one keyword, `table`, and change its 21 callers.
5. Move each hook of 6.4 behind the seam of step 0.3, or into the test that needs it.
6. Decide each setting of 6.5: a statement, a flag or a constant.
7. Remove the 91 old result files, `tools/compare.py` and `HISTORICAL`. Change the 5 catalogue tests
   that compare with the retired engine to their packages' own calculations.

The result is about 3,600 lines of Python less (with the tests that go), 1,112 lines of JSON and
4.1 MB of results. The retired forms of language 0.0.1 (185 lines) wait for the owner (section 8).

### 7.5 Stage 3: merge the copies

This is the main work. Each merge removes a row of the table in 5.1. The differential test of step
0.4 guards each one. The sizes are estimates of the reviewers from the code. Nobody made a prototype.

| # | Merge | What goes | Estimate |
| --- | --- | --- | --- |
| 1 | **One integration loop.** Sparse's loop integrates each moving set, with the step cap and the check of the held sides in one place. | The three meanings of the cap; `numerical_segment`, `Roots`, `fields.py`, `Allocation`, `Held` and most of `system.py`; the loop of MovingDeclared (the solve becomes the rate field of the loop) | -2,500 to -3,000 lines |
| 2 | **Component is a closed form in front of that loop.** Keep the classifier and the two kernels (about 650 lines). Let a linear system with bounds use the closed form up to its first crossing. | The refusal of 3.3; the gate of `kernels.py:662-663`; the second Jacobian pattern | in row 1 |
| 3 | **One builder of the selection program, then one library for the order.** `Instant._general` is `Former.problem` without constraints. One way to hold a level and one contract of precision. | `selection.py`, `continuous/highs.py`; the rule of change 2, which no longer holds | -1,050 lines |
| 4 | **A closed form for a part of two unknowns.** A flow with two legs in two groups is a fixed point in two unknowns. | 85,835 linear programs in the prototype run: two thirds of its time | + about 100 lines |
| 5 | **The fresh solver instance, exact levels in one step.** A new HiGHS instance for each solve with the basis as data; levels and optima from one refined linear solve. | Most of the twenty rungs; about 270 lines of edits in place | -400 lines or more |
| 6 | **`Way` as a declared interface.** Eleven abstract operations, one constructor, class attributes in place of `isinstance`. The transfer ledger is an object that a method owns. | The ten `getattr` probes; the construction by name; writes of method internals from `contacts.py` | 300 lines touched |
| 7 | **One check of a program for both front ends.** The checker holds units, types and cycles. It emits each path resolved, with its type. The plan and `Proofs` read that. | 3.9; the 35 refusals "(a type error)"; the binding group of `plan.py`; the resolver of `proofs.py`; 26 duplicated codes | -1,200 to -1,500 lines |
| 8 | **An immutable plan, and state that the run owns.** A pure function gives the sets and the methods. Occurrences, definitions and allocations are state of the run, and a checkpoint stores them. Pass the trial time to a read; nothing outside `Run` writes `run.now`. | `plan.log`, `Plan.replay`, the replay in `saved.py`; `_Savepoint` by hand; the failure time 0 h | several hundred lines |
| 9 | **Saved state that each class declares.** A test fails when a class holds an attribute that it does not declare as saved or as derived. One resume mechanism (section 8). | The 21 `isinstance` branches of `saved.py`; the class of defect of 3.5 | |
| 10 | **One of each small thing:** one collection object and one selection function; one locator of a crossing; one fitter; one serializer; one digest of the engine code; one module of tolerances with distinct names. | Rows of 5.1 and 5.10 | |
| 11 | **Moments touch what changed.** A queue of next-event times and of sets with a changed read. | The growth of 9 to 15 times for 4 times the members (5.7) | |
| 12 | **Tests assert kinds.** Each failure has a stable kind; a test asserts the kind. Mark the tests of a mechanism, and delete them with the mechanism. | 426 assertions on words; a part of the 160 patches | |

Order: 1 and 2 first, because they remove the largest copy and the defects of 3.2 and 3.3 at their
cause. Then 3 to 5, which need the ruling of 7.6 on sharing. Rows 6 to 9 are independent of the
numerical work and can go in parallel.

### 7.6 Stage 4: redesigns that need a ruling

**A. Sharing: one tier for the whole part, or endpoint by endpoint.** This decides 4.1 and 4.4.

| | Rule T: one tier for the part | Rule E: endpoint by endpoint |
| --- | --- | --- |
| What it is | Each claim has one place in one order for the coupled part. The code, the reference interpreter and the patch hold this rule. | Each stock on a bound always gives its row. The rows that constrain form groups in the order of dependence. Groups that a claim or a cycle joins merge, and a merged group is a joint fixed point: each claim gets the least fraction that its endpoints give it. |
| The sentence of the specification | Contradicts "Each endpoint decides with the values that it reads." | Is that sentence. |
| `slide.scn` | Stops today. With the patch: 1, 1. | 1, 1 |
| The model of the patch | With the patch: one flow gets about a fifth of its share at its own endpoint, and the queue "slides". | The answer with the queue held: the queue fills, and nothing slides. |
| `order_two_tanks.scn` | f1 = 1, f2 = 0 | f1 = 5/6, f2 = 1/6 |
| A distant stock changes a local split in a jump | Yes | No |
| The flags of the bounds | Order the claims. `settle` stays a loop of guesses, and each method needs the third state of the patch. The patch covers Lines and Sparse. | The rates do not depend on the flags. `settle` is a test of a sign. |
| Code | + the patch (60 lines, a mask through four places) | - the levels (80 lines), four of the seven exits of the closed form, `Lines._downstream`, the loops that solve again [R, e3] |
| Answers that change | None | Each case where a claim meets two endpoints. Nobody has counted them in the 258 cases of `tools/verify.py`. |
| What is open | Component and declared solvers still stop. | The rule for a merged group that holds its own supplier. No prototype exists. |

Recommendation: rule E. It is what the specification says, and it removes the cause of 4.1 where
rule T adds a state to each method. Make the prototype in the reference interpreter first, where
arithmetic is exact, and count the cases that change before the engine changes. If the prototype
model must run before that, the patch is a valid repair for Lines and Sparse. But its test then
fixes an answer of rule T in the suite.

**B. One source of truth for the level of a stock.** This decides 4.2 at its cause, and section 5.5.

| | Step 1: locate on the books | Step 2: one level |
| --- | --- | --- |
| What | Locate a contact on the booked level, not on the trajectory. A miss is then roundoff by construction, and a correction is a rounding. | The level of the method is the balance. The books are floats with a recorded residue. |
| The contract | Unchanged. Change 29 calls exact placement "a preference". | Change 10 keeps conservation exact. It becomes conservation to a stated tolerance. |
| Code | -650 to -900 lines [R, e1; not tested] | Most of the 750 lines of `stocks.py`, the hooks in four methods, the quadrature of amounts |

Recommendation: step 1, then measure. Step 2 only by a ruling.

**C. A state at rest on a surface.** This decides 3.1 in general, 4.3 and 4.5. Decide the side after
an event from the derivative of the comparison on each side; `core/derivatives.py` already
differentiates each formula. Where both sides push in, hold the comparison at zero with the rate
that keeps it there. That replaces the probes of 5.6 (about 300 lines [R, e4]).

The ruling is about a discontinuous switch. For a relay, the state at rest is an average of the two
rates, and [numerics.md](../language/numerics.md) says today that such a run stops. Three choices:
keep the stop for a discontinuous switch and accept rest elsewhere; give the average with an entry
in the trace; or let the model choose. Repair 4 of stage 1 does not wait for this.

### 7.7 What not to do

- **Do not merge the patch of the sliding bound before the ruling on sharing.** It leaves two
  methods out, and its test makes rule T the answer of record.
- **Do not add a state to each method** for each new symptom. The patch threads one mask through
  `Instant`, Lines, Sparse and the interpreter. The cause is one flag with five jobs.
- **Do not remove a feature of the language because no shipped model uses it.** Declared solvers,
  routes, keyed reads and the closed forms are what other models will use. Give them acceptance
  models instead (6.7).
- **Do not write the engine again.** The tests (13,509), the determinism to the bit, the trace and
  the documents are assets. Each merge of 7.5 can go alone behind the differential test.
- **Do not tune a tolerance until one model runs.** A change of an input from 0.7 to 0.7000001 makes
  the stop of 4.3 go. A tolerance that makes one run pass moves the stop to another run.
- **Do not make each contact its own moment** to save 200 lines. It contradicts change 27 [R, e1].
- **Do not make the integrator faster.** It is 0.3 to 4% of a run. The time is in the Python around
  it (5.13).
- **Do not trust cumulative times of cProfile** for runs that call HiGHS under Python 3.13 (5.13).

### 7.8 Rough sizes

| Stage | Change of code | Risk | Needs |
| --- | --- | --- | --- |
| 0. Visible | + tests, one workflow, one argument | low | nothing |
| 1. Repairs | about ±500 lines | low to medium | stage 0; one confirmation (repair 5) |
| 2. Residue | -3,600 lines of Python, -1,112 of JSON, -4.1 MB | low | one decision (retired forms) |
| 3. Merges | -7,000 to -9,000 of the 33,496 lines of the engine, and about -2,000 outside | medium to high, one merge at a time | stage 0; the ruling on sharing for rows 3 to 5 |
| 4. Redesigns | rule E: about -250 lines and the patch; step 1 of B: -650 to -900; C: about -300 | high | rulings, and a prototype in the interpreter first |

The numbers of stages 3 and 4 are estimates from the code, and they overlap in places. They show the
order of size: about a quarter of the engine is a second copy of something.

## 8. Decisions that the owner must take

Each row blocks work of section 7. The first three change answers or the contract.

| # | Decision | Choices | What it blocks | Recommendation |
| --- | --- | --- | --- | --- |
| 1 | **Sharing: one tier for the part, or endpoint by endpoint** (7.6 A) | Rule T, with the patch. Rule E, with a new formulation and changed answers in coupled cases. | The patch of the sliding bound; merges 3 to 5 of 7.5; the row "Fair sharing" of the known issues | Rule E. Make the prototype in the reference interpreter first, and count the answers that change. |
| 2 | **The level of a stock: two sources or one** (7.6 B) | Keep both and locate on the books (step 1). One float level with a recorded residue (step 2), which amends change 10. | The cause of 4.2; 750 lines of `stocks.py`; the cost of the amounts of legs | Step 1 now. Step 2 after a measurement. |
| 3 | **A discontinuous switch with no side that holds** (7.6 C) | Stop by name, as today. Hold the surface with the average rate and an entry in the trace. Let the model choose. | The relay of 4.5; the design of the rest state | Accept rest where the rate is continuous (repair 4). Keep the stop for a discontinuous switch until a model needs the average. |
| 4 | **Resume: saved state, replay of the log, or both** | Saved state resumes fast, and it is a second path: it failed on a catalogue model (3.5), and a resumed Sparse run is not bit for bit the first run (5.8). A replay runs the code of the first run again, and the engine is deterministic to the bit. | Merge 9 of 7.5; 1,086 lines of `saved.py`; the 8.9 MB checkpoints | Replay is the mechanism of record. Keep saved state only for a measured need of a fast resume, with fields that each class declares, and check it against a replay in the tests. |
| 5 | **The band of a placement** (repair 5 of 7.3) | The band of the bound, as today. The amount that moved. The size that `Run.sizes_of` derives. | The repair of 4.2 | The amount that moved. |
| 6 | **The floor of a comparison: carried at run time, or fixed at compile time** | Today's propagation (1,050 lines, 12 consumers). A floor in the compiled program: the factor times the declared scale of the compared quantity. This amends change 29. | About 700 lines of the core and more in the engine | Fix it at compile time. A floor that prints from the program is easier to defend than one that 12 consumers calculate again. Test it on models with products and keyed reads first. |
| 7 | **The default of a request: soft** (D15) | Keep it. Add one word for "request and capacity", so that a model does not repeat the text. | The idiom that fails on Component (3.3); 70 of 72 shipped flows with both settings repeat the request as the capacity | A language decision. The repetition in 70 flows says that the hard form is what modelers mean most of the time. |
| 8 | **The hints for language 0.0.1** (6.3) | Keep the 185 lines and their 30 tests. Remove them. | A part of stage 2 | Remove them, if no model text outside this repository is in the old language. |
| 9 | **What is API** | `napkin.dynamics` (1,558 lines, used by tests only); the seven estimators that the changelog names; the artifact file of a program; the exact history of a reduction (`Recorder._reduction`) | Hooks in the engine (6.4); rows of 6.2 and 6.7 | For each: document it with a user and a test, or remove it. |
| 10 | **The settings of 6.5** | A statement of the language, a flag of a command, or a constant | `Limits`, `Budgets`, `max_evaluations`, `crossing`, `pieces` | A model text cannot ask for more than the default today. Give `pieces` and `max_evaluations` a flag; make the rest constants. |
| 11 | **The size rule of Component** (`LIMIT = 150`) | Keep it as a measured point where the speed crosses. Remove it. | Merge 2 of 7.5 | After repair 2 the rule changes speed only. Then measure, and keep it only if it pays. |

## 9. The files of the audit

| Path | What it holds |
| --- | --- |
| [README.md](README.md) | This report. |
| [reviews/](reviews/README.md) | The reports of the fourteen reviewers. Each has the detail of its area, with the lines of code. |
| [repro/](repro/README.md) | Eighteen model texts and nine scripts that repeat the results with the label [V], and the output of each. |
