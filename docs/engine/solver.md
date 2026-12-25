# Declared solvers in the engine

A declared solver is a `solver` that an entity owns. It sets the rates and values that it names in
`solve_for`. This page tells how the engine forms its problem, how the solve library selects the
answer, and how a solve fails. The [flows and solvers page](../language/flows-and-solvers.md) tells
how a model writes a solver.

The code:

| File | What it does |
| --- | --- |
| `napkin/engine/timeline/former.py` | Forms the problem of the set at an instant (`Former.problem`). |
| `napkin/engine/timeline/declared.py` | Runs the set between moments (`DeclaredWay`, `MovingDeclared`) and publishes the answer. |
| `napkin/engine/solve/problem.py` | The problem: unknowns, affine rows, ranked objectives and claims, in the author's units. |
| `napkin/engine/solve/solver.py` | The selection order on a fresh HiGHS instance for each program, from the basis of the last solve (`Basis`), the guard of a dropped term, and the end checks of the answer. |
| `napkin/engine/solve/scaled.py` | The working units of the problem, by powers of two. |
| `napkin/engine/solve/ranked.py` | The hard constraints and the written objectives, each optimum kept by pinning. |
| `napkin/engine/solve/fair.py` | Fair sharing, tier by tier. |
| `napkin/engine/solve/distance.py` | The two distance steps. |
| `napkin/engine/solve/account.py` | What the answer rests on, as data of its problem (`Answer.account`): the equalities of each rank, the levels of fair sharing and the claims that no answer serves. |
| `napkin/engine/solve/kept.py` | The HiGHS instance of a program, the numbers of its final basis, and the QP of HiGHS. |
| `napkin/engine/solve/exact.py` | One refined linear solve: the exact numbers of a basis and of an active set. |
| `napkin/engine/solve/highs.py` | The engine's one access to HiGHS (`highspy`): the names of the library that the solve library reads. |
| `napkin/engine/solve/failures.py` | The named failures. |

## What a solver decides

A solver decides only what it names ([change 19](../design/decisions.md#change-19)): the rates in its
`solve_for`, the stored numbers in its `solve_for`, and its own unknowns.

- A flow that shares a stock with one of its flows is in the same connected set, so that the books
  of the stock balance. If the solver does not name that flow, the flow keeps the local sharing of
  its endpoints: its rate is the rate that rule E gives it when no solver names a flow of the set,
  with the stocks on the bounds that the problem holds (`Former._kept`, `network.Instant.local`).
  The engine solves only the parts of rule E that hold such a flow. The problem holds that rate
  fixed. Where rule E gives such a part a state with a note (the greatest state, the state of one
  class at each endpoint, or the state of its sweeps past the limit of the search), the trace shows
  the note with each answer of the solver, as it does for local sharing: an entry `settle` of a flow
  of the part (`Former.kept_notes`, `_DeclaredSolver._trace_answer`). These are the notes of the problem
  of that answer. The solver can form a problem with a store released and then not answer it
  (`DeclaredWay._settled`): the trace does not show the notes of that problem (`_DeclaredSolver._formed`).
  The test of a tie of an answer at the bound of a store reads the problem of that answer too: a rate
  that this problem holds fixed is exact (`_DeclaredSolver._face_rates`). The trace shows the ties of a
  test only where the solver uses the answer that it tests (`_DeclaredSolver._tied`). Before its kept
  answer serves again, the solver tests it at the problem as formed. Where the answer serves that
  problem with the stores released that it moves off, the solver tests it again at that problem, its
  own. The answer serves only if the same stores leave; if not, the solver answers the problem as
  formed (`DeclaredWay._settled`).
- If these fixed rates leave the hard rows of the solver no answer, the run stops with the kind
  `solve_failed`. The message names the solver, each flow that it does not name with its rate, and
  the rows that those flows meet (`Former.kept_words`). If local sharing has no rate for such a
  flow, the run stops with the kind of local sharing, and the message says that the solver does
  not name every flow there. To decide those rates, the solver names them in its `solve_for`.
- A relation or an objective that reads a flow that the solver does not name stops the run by name.
  To decide who is served, the solver names those rates.
- Two solvers that meet in one connected set stop the run, with both names. One solver must own the
  joint decision.

In this package, a supply of 1 L/h reaches a junction. One outflow serves A, and the other feeds a
second junction that serves B and C. The package's `units.json` declares `L`:

```json
{"L": {"kind": "volume", "dimensions": {"volume": 1}, "scale": 1}}
```

```scn
scenario "Fair sharing"
    horizon 2 h

site:
    water: L = 0 in [0, 0]
    flow feed: SOURCE -> this.water
        capacity = 1 L/h
    flow to_a: this.water -> SINK
        request = 1 L/h
    flow onward: this.water -> other.water
        request = 1 L/h

other:
    water: L = 0 in [0, 0]
    flow to_b: this.water -> SINK
        request = 1 L/h
    flow to_c: this.water -> SINK
        request = 1 L/h

provider:
    share = solver:
        solve_for:
            site.feed.actual_rate
            site.to_a.actual_rate
            site.onward.actual_rate
            other.to_b.actual_rate
            other.to_c.actual_rate
```

| Version of the model | A (L/h) | B (L/h) | C (L/h) |
| --- | --- | --- | --- |
| As written: the solver names all five rates | 0.333333 | 0.333333 | 0.333333 |
| The solver names only `site.feed.actual_rate` | 0.5 | 0.25 | 0.25 |
| No solver: local sharing at each endpoint | 0.5 | 0.25 | 0.25 |

With no objective, the solver's fair sharing acts across all its claims. A solver that names only the
feed leaves the other flows to local sharing.

## The problem

`Former.problem` (`napkin/engine/timeline/former.py`) forms the problem of the set at an instant from
the program:

- **Unknowns.** Each flow of the set. For a directed flow, the unknown is its rate within 0 and its
  capacity. For a route, it is its signed rate within its capacity. For a flow with legs, it is its
  served fraction within 0 and 1. A flow that the solver does not name is fixed at its rate of local
  sharing. Each other result within its domain.
- **Targets.** A flow's target is its request. A served fraction's target is one when a leg asks, else
  zero. Another result's target is its reference: its initializer, or zero without one.
- **Rows.** Each stock that rests on a bound. What leaves a stock at its lower bound must also
  arrive. What arrives at a stock at its upper bound must also leave. A stock at both bounds, such
  as one held at `[0, 0]`, is one `==` row. Each endpoint's capacity. Each relation of
  `constraints`.
- **Objectives**, in written order. A `maximize` is a negated minimum.
- **Claims.** Each positive request of a flow that the solver names, and of an endpoint where a
  flow that it names can carry flow, in tiers. The `priority(...)` of the endpoints ranks the flows
  that the solver names among themselves, in layers (`network.solver_layers`): a flow is in a later
  layer than each flow that an endpoint ranks ahead of it. The claims of one layer are one tier. An
  endpoint claims its request in each layer of the flows that the solver names there, over its flows
  of that layer or an earlier one (ruling R5 of change 36).
- **The solver's junctions** (`network.solver_layers`). A stock at its lower bound passes the layers
  downstream if each of its connections that can carry flow is of a flow that the solver names. Each
  flow that leaves it is then in a layer at least as late as each flow that arrives in it, and the
  ranks among its outflows stay. So in the package above, if the first junction ranks A ahead of the
  onward pipe, the second junction gives B and C the layer of the onward pipe: they wait for A, and A
  gets 1 L/h.

The solver reads its unknowns as symbols (`Affine`). The engine accepts these forms:

- affine `==`, `<=` and `>=`, and their conjunction;
- `all(...)`, sums, and products and quotients by known numbers;
- a membership `x in [lo, hi]`;
- positive parts (`max` of an unknown) where they are convex.

The checks of every program (`program/solvers.py`,
[one set of rules](../compiler.md#one-set-of-rules)) refuse these forms before the run: a strict
relation, `!=`, `or`, `any`, `not` of a relation, a relation under a condition, a choice whose test
reads an unknown, `min` of an unknown, a product of two unknowns, a division by an unknown, a power
or a function of an unknown other than `max`, `sum(...)` and `all(...)`, a selection or a count of
members that reads an unknown, and a relation that reads a flow that the solver does not name. The
run asserts that it meets none of them. Where a condition reads no unknown, the run uses the branch
that it selects (`Former._value`, `napkin/engine/timeline/former.py`).

These forms stop the run with a diagnostic that names the solver and the form:

- `sum(...)` and `all(...)` of arguments that read an unknown, which the checks accept;
- a request or a capacity of the set that reads an unknown.

A request at an endpoint that a route meets stops the run with a message that names the endpoint and
the route (`network.no_request`, the kind `solver_language`). Its claim would maximize the positive
part of the route's signed rate, which is not convex: `nonlinear` in
[the language of a solver](../language/flows-and-solvers.md#the-language-of-a-solver).

## The ranks

The solve library selects the answer by the selection order of the language (`napkin/engine/solve/solver.py`;
[flows and solvers](../language/flows-and-solvers.md)). Each rank keeps what the ranks before it
attained.

1. **The hard constraints**: the bounds and the rows of the problem. With no objective, one linear
   program with no cost checks that they have an answer.
2. **The written objectives**, in order (`ranked.optimize`). After each objective, the engine pins its
   optimal face (next section).
3. **Fair sharing**, one priority tier after another, tier 0 first (`fair.py`). In a tier, the
   smallest served fraction rises as far as the face allows, then the next smallest. This continues
   until no claim can rise without lowering one that is no higher. A served fraction counts from 0 up
   to 1.
4. **The final distance** (`distance.select`), in two stages:
   1. the flows nearest their targets;
   2. with the flows fixed, the other unknowns nearest their references.

Ranks 1 to 3 are linear programs, each on a fresh HiGHS instance. The final distance is a convex
quadratic problem. Its criterion is strictly convex in the coordinates of each stage, so the answer is unique.

**Fair sharing in parts.** The claims of a tier often fall into parts that share no row through the
columns that the face leaves free. Each part gets its own level in one linear program, so one round
advances all the parts together. A level that a round holds fixes columns, so the parts are counted
again before each round.

**A small served fraction.** Where a part reaches a level at or below `HIGHS_FEASIBILITY`, the
solver probes each pending claim in that part. It maximizes the service of the claim alone and
checks the sign of the refined answer in working units. The probe fixes the claim's served fraction
at zero only if its maximum is zero or negative. Two pipes that each ask for a billion litres per
hour can still share a supply of 1 L/h equally at 0.5 L/h each.

**A claim below the precision of HiGHS.** A claim whose request is 10⁻⁹ or less of the largest term
of its row has a level that HiGHS cannot read: HiGHS drops the coefficient of the level in its row.
So it is no claim of fair sharing and has no level (NaN). Its unknowns keep their targets in the last
rank, and it gets what the others leave ([change 35](../design/decisions.md#change-35)).

**The distance method** is a dual semismooth Newton method. It factorizes its Newton system by
`qdldl` (LDL'). When a solve by LDL' is not accurate (backward error above 1e-10), or when LDL' refuses
a factorization, the stage continues by SuperLU. A stage that does not converge so runs again by SuperLU alone. A stage that still does not
converge within its Newton steps goes to the QP of HiGHS, the exact fallback. HiGHS holds a bound to
its primal tolerance: a coordinate of its answer past a bound by roundoff goes onto it, and one
further past stops the solve with `numerical`.

## Pinning and tolerances

After objective k, a column whose reduced cost is not zero goes to the bound that it rests on. A row
whose dual is not zero becomes an equality on the side that it rests on (`ranked.pin`). The side is
the status of the column or the row in the final basis, and the dual is that of the basis. With an
optimal dual, this is the optimal face itself, and it adds no row. A pin is an equality at a bound,
which is a number of the problem: the face holds no number that a run rounded.

### Exact numbers

HiGHS stops within its tolerance (10⁻⁷) of its answer. The library reads no number of a linear
program from HiGHS. It reads the final basis, and it calculates the numbers of that basis
(`kept.Kept._vertex`): the basic values and the duals, by one LU solve with the basis matrix, refined
against residuals in extended precision (`solve/exact.py`). The working units are powers of two,
which round no number (`scaled.power`). So these are the numbers of the author's problem: the fair
level 10/11 of `repro:tier` comes out 0.9090909090909091, the float nearest to it. At `d3743ca`, in
working units that were not powers of two, HiGHS gave 0.9090909090909103. The distance step ends with
such solves on its active set (`distance._exact`). First, a solve of the rows alone gives the
unknowns that the rows fix whatever the minimum (`distance._fixed`, by the decomposition of Dulmage
and Mendelsohn). Then one refined solve of the conditions of the minimum gives the other unknowns.
Thus a route that a held store keeps at zero is zero. (One solve of all the conditions together gave
it the roundoff of the other numbers, -4.4·10⁻⁴³ L/h, and the store moved off its bound: seed 168
with routes of `tests/engine/test_local_sharing.py`.) The method meets its rows only to
`DISTANCE_MET`, so its active set is not always that of the answer: a target 10⁻¹² past a row meets
the row at once, with no coordinate free. So where the exact answer breaks a bound or a row by more
than `EXACT_MET` (10⁻¹³) of the magnitude of its terms, the active set changes and the solves run
again, up to `DISTANCE_EXACT_ROUNDS` (8) times. So the answer meets each row and bound to the
roundoff of its terms, and at a vertex it has the numbers of the vertex. The engine publishes the
answer as it is.

Pinning is exact only with an optimal basis. So `ranked.exact` runs the program again from its basis
at HiGHS's tightest tolerance (`HIGHS_TIGHT`, 1e-10) in two cases:

- a dual of the basis has the wrong sign by more than `RANKED_DUAL`;
- the numbers of the basis miss a row or a bound by more than `HIGHS_TIGHT`, in the working units of
  the program (`missed_by`).

A basis whose numbers break a row by less than `HIGHS_TIGHT` ends that run too. Two requests that
differ by 10⁻¹² (`tests/engine/test_allocation_bound_band.py`) ended on a basis with the fair level
on its upper bound and the row of a held store broken by 10⁻¹²: the numbers of no answer. So
`ranked.exact` then compares the numbers of the basis with each row and bound of the program, to
`EXACT_MET` of the magnitude of their terms (`kept.Kept.mend`). Where a value breaks its bound,
pivots of the dual simplex, each with the exact numbers of its basis, go to a basis whose numbers meet
the program:

- the value that breaks its bound by the most leaves the basis, onto that bound;
- of the columns and rows that rest and can move that value toward its bound, the one whose dual gets
  to zero first enters (the ratio test, with the tolerance of Harris, `RANKED_DUAL`). So each dual
  keeps its sign, and the basis stays optimal.

The instance then holds the new basis. After `EXACT_PIVOTS` (16) pivots, or where no column or row can
move the value toward its bound, the solve stops with `numerical`.

**The fair levels.** A program of fair sharing holds its claims at its level t*. A part whose level
rests on its upper bound, one, serves each of its claims in full. A level below one, by however
little, holds its claims at that level: requests held in full at a t* of 1 - 10⁻¹¹ left a face that
no answer meets. Rows that make their fractions equal hold the claims of one level together, and a
claim served in full is held at its request, F_i · x ≥ 1 (`fair._Claims.hold`). On the optimal face
of the program the equal fractions
are t* (complementary slackness). So each level holds exactly in every later rank, and no rounded
level enters the face: a level held as a bound at 10/11 + 1.2e-15, the value of HiGHS, left the
distance step a face that was empty by 1.2e-15. A claim whose dual is `FAIR_DUAL` or less is not
held. A later program of the tier can raise it, and then a held claim of its part falls by that
dual times the rise, in served fraction (change 45 of `docs/design/decisions.md`).

The tolerances of the library are in `napkin/engine/numerics.py`, with the other tolerances of the
engine.

| Constant | Value | Used in | What it decides |
| --- | --- | --- | --- |
| `HIGHS_FEASIBILITY` | 1e-7 | `solve/ranked.py`, `solve/fair.py`, `timeline/declared.py` | The primal feasibility tolerance of HiGHS (its default), relative to the magnitude of the terms: the precision of an answer. An optimum is kept to this, and a net rate at a store within this of its traffic may be the roundoff of a declared solver. |
| `RANKED_DUAL` | 1e-9 | `solve/ranked.py` | A reduced cost or a dual above this is not zero. |
| `HIGHS_TIGHT` | 1e-10 | `solve/kept.py`, `solve/ranked.py` | The tight primal tolerance of HiGHS, and the most by which the numbers of a basis can miss its program before a run with it. |
| `HIGHS_MISS` | 10 | `solve/kept.py` | A run that misses its program by more than this times the primal tolerance, relative to the magnitude of its terms, is no answer: the solve stops with `numerical`. |
| `START_MARGIN` | 1e-8 | `solve/fair.py` | How far below the level that a part has reached its next program may start. |
| `FAIR_DUAL` | 1e-9 | `solve/fair.py` | A claim whose dual is above this is held at its level. |
| `DISTANCE_MET` | 1e-9 | `solve/distance.py` | A row is met when its residual is below this times one plus the magnitude of its terms. |
| `DISTANCE_EXACT_ROUNDS` | 8 | `solve/distance.py` | The most active sets that the exact answer of a distance stage tries. |
| `DISTANCE_LDL_ERROR` | 1e-10 | `solve/distance.py` | An LDL' solve with a backward error above this goes to SuperLU. |
| `EXACT_REFINEMENTS` | 2 | `solve/exact.py` | The steps of refinement of one exact solve, against residuals in extended precision. |
| `EXACT_DENSE` | 64 | `solve/exact.py`, `solve/distance.py` | A system of at most this many unknowns is factorized dense, by LAPACK; a larger one by SuperLU. |
| `EXACT_MET` | 1e-13 | `solve/kept.py`, `solve/distance.py` | An exact answer meets a row or a bound to this of the magnitude of its terms. A basis whose numbers break the program by more goes to one whose numbers meet it, and an active set of the distance step changes. |
| `EXACT_PIVOTS` | 16 | `solve/kept.py` | The most pivots from a basis whose numbers break the program to one whose numbers meet it. |
| `ANSWER_CHECK` | 1e-6 | `solve/solver.py` | The end checks of a row, a bound and a fair level, relative to the magnitude of the terms. |

**The instance of a program.** One `solve.Solver` serves each declared solver for the whole run
(`Ways.kept`). Each program of a solve gets a fresh HiGHS instance (`kept.Kept`): the objectives one instance, each fair program its
own. The one state of a solver between two solves is data: the basis of its last program, the status
of each column and row by the key of its unknown or row (`solver.Basis`). The next solve starts from
that basis where the keys stay. So an answer follows from the problem and that basis alone, and a
checkpoint that holds the basis resumes the solver as it was. A run of HiGHS that gives a status that
says nothing of the program, a basis whose matrix is singular, or numbers that miss the program,
stops the solve with `numerical` (`Kept.run`).

**The end checks.** Before the solver gives an answer, it checks each kept optimum, each claim's
served fraction against its level, and every bound and row, each to `ANSWER_CHECK` of the magnitude
of its terms. The engine publishes the answer that passes them as it is: no change of an answer
follows the solve.

## Scales

The ranks and the distance use the scales differently (`napkin/engine/solve/scaled.py`):

- **The physical ranks do not depend on a declared scale.** The hard constraints, the written
  objectives and fair sharing use physical coordinates. A flow is in its physical rate unit. A nonflow
  unknown is in its physical unit.
- **Rows and objectives are normalized** after the engine chooses these coordinates. Each row and
  each objective is over a power of two near its largest coefficient. A flow is in a power of two
  near its physical rate unit. A power of two rounds no number (`scaled.power`), so each number of
  the working problem is the author's times a power of two.
- **The flow distance** divides each flow by one canonical unit of its dimension. A served fraction
  uses the scale one. So the answer does not depend on the units in which a model writes its rates.
- **The nonflow distance uses the declared scale.** The reference scale of a nonflow unknown is its
  declared `scale`, else its finite width, else one canonical unit. Only the second distance stage
  reads it, as its metric (`distance.select`).

A value declared `level = 0 in [-30, 30]` has the reference zero in every solve. A feasible level can
differ from zero when the route equations require it.

## When a solver solves

- **Once in a round.** The engine forms the problem after the stages of a round commit. It solves
  each affected solver once, in the order of the levels of the sets. The results publish together. A
  problem equal to the one that the solver answered last is not solved again.
- **Between moments.** For Declared, the answer holds until a stock meets a bound or leaves one. For
  MovingDeclared, the engine solves at each trial state of the integration loop. These trial solves are not
  in the trace ([methods.md](methods.md#movingdeclared)).
- **In the trace.** Each solve that publishes is a `solve` entry, at its time and its round.
- **After a failure.** A failed solve publishes nothing. The run stops before a trigger or a report can
  read a partial answer.

## Budgets

The budgets count deterministic work, never seconds ([change 4](../design/decisions.md#change-4)). So
a run that succeeds on one machine succeeds on another. `Configuration.budgets` (`napkin.program.config.Budgets`)
holds them:

| Budget | Default | What it counts | Diagnostic when it runs out |
| --- | --- | --- | --- |
| `fair_programs` | 1,000 | Each fair-sharing program across all tiers of one solve, including each probe even if it is unbounded. Retries and refinements of the same program use its original charge. | `fair-sharing budget exceeded`, with the total programs used, the levels reached in the current tier and the claims still pending there. |
| `newton_steps` | 500 | The Newton steps of each distance stage, for each of its two runs (LDL', then SuperLU). | None: the stage goes to the QP of HiGHS. |
| `qp_iterations` | 100,000 | The iterations of the QP of HiGHS in the fallback of a distance stage. | `distance budget exceeded`, with the Newton steps, the residual and the iterations. |

The engine never gives another allocation when a budget runs out: a change in who is served would
change the model. With `Budgets(fair_programs=1)`, the fair sharing package above stops at 0 h with
this message:

```text
the solver provider.share cannot answer at t = 0 h: fair-sharing budget exceeded in fair sharing, tier 0: 1 levels in 1 programs, 1 claims pending (budget: 1 programs)
```

The message names the solver, the time, the failure, the step and what the step reached.

## Failure names

A solve gives the answer of the selection order, or raises a `SolveFailure` with one of these names
(`napkin/engine/solve/failures.py`). The engine stops the run with the kind `solve_failed`, whose
details give the name and the step (`detail('solve')`, `detail('step')`), and the message
`the solver <id> cannot answer at t = <T> h: <name> in <step>: <detail>`.

| Name | Cause |
| --- | --- |
| `infeasible` | The hard constraints have no answer: the bounds, the rows or both contradict one another. |
| `unbounded` | A written objective has no finite optimum over the answers that keep the earlier optima. |
| `fair-sharing budget exceeded` | Fair sharing used its budget of linear programs, with claims pending. |
| `distance budget exceeded` | The distance method did not converge within its Newton steps, and the QP of HiGHS did not finish within its iterations. |
| `dropped term` | A coefficient of the working matrix that HiGHS drops without a word: 10⁻⁹ or less of the largest of its row, and more than the roundoff of the row (`scaled.dropped`). HiGHS would solve another program. |
| `numerical` | A contradiction that the problem does not hold: a later rank found no answer on a face that an earlier rank found feasible, the answer lost a kept optimum, HiGHS gave a status that is no answer, a basis whose matrix is singular, numbers of a basis that miss the program, or an answer of its QP past a bound beyond roundoff. |

The step names are `the working units`, `the hard constraints`, `objective k`,
`fair sharing, tier k`, `distance of the flows` and `distance of the others`.

These other stops of a solver set are not `SolveFailure` names. Each stops the run with a message
that names the solver:

- an unsupported form;
- two solvers in one set.

## Reproducibility

The same run, with the same code, configuration, seed and thread settings on one machine, gives the
same answers bit for bit. One `Solver` for each declared solver of a run, and no state outside them,
make sure of this. The numbers of an
answer are those of its final basis and active set, not of the path to them: a solver that starts
from another basis and ends on the same ones gives the same answer bit for bit
(`tests/engine/solve/test_membership.py`). Anything else agrees within the tolerances of the steps
([change 11](../design/decisions.md#change-11)). Examples are a sample alone or in a batch, a
problem formed fresh against a kept one, and another platform.
There a threshold at a tolerance boundary can decide differently. Such a threshold is a dual against
`RANKED_DUAL` or `FAIR_DUAL`, a miss against `HIGHS_MISS`, or a break of a row or a bound against
`EXACT_MET`. Then the work differs and the answers agree within the tolerances.
A solve near a budget can pass in one setting and stop by name in another.

## Speed

[The solver speed plan](../scoping/solver-speed.md) holds the measurements of the solve library and
the work that is deferred. It also tells the three speedups that change no answer:

- one `==` row for a stock at both bounds;
- LDL' by `qdldl` in the distance method;
- fair sharing in parts.
