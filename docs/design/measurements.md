# Measurements and proofs

This page gives the proofs and the measurements that support the design. A measurement is of one
case on one machine. It shows a capability and a cost, and it is not a guarantee. The work on speed
is separate from the behavior that [decisions.md](decisions.md) settles. The words in **bold** type
have the meanings that [the terms](../language/README.md#terms) give.

[docs/engine/verification.md](../engine/verification.md) gives the tests that check the engine
today. [docs/scoping/solver-speed.md](../scoping/solver-speed.md) gives the measurements of the
declared solvers at 3,000 and 30,000 places.

## What a proof establishes

A proof of the compiler covers each permitted way in which a value can change
(`napkin/program/proofs.py`, `never_falls`). The proof is conservative: a change that it cannot
settle counts as a fall. So "never falls" is proved, and "can fall" says only that no proof showed
the opposite.

- A tally that has only additions that are not negative can have a reporting lag. A shared
  **stock** that another **occurrence** can drain needs a proof that covers that withdrawal too.
  Without a proof that the value never falls, a lag is not valid ([D10](decisions.md#d10)).
- Evidence can document separate populations, or explain why an estimate is absent. A citation
  does not prove a numeric invariant.
- A proof over a model with occurrences covers each place that can write the value. These places are
  each flow of an **entity** or of an **event**, and each statement of each **stage**. A stock that
  an event can drain never counts as a value that never falls.
- An **edit** at a **breakpoint** is one more writer of the value. An edit that breaks the proof
  withdraws the proof for the edited **run** ([change 15](decisions.md#change-15)).

**Conservation** concerns the balances of stocks. For each internal transfer, the source loses the
amount that the destination gains. Material in active occurrences still counts at the horizon. A
model can conserve each unit while a delivery waits forever, so finite completion is a different
property.

### Cannot fire, and did not fire

For a **configuration**, the compiler keeps what it can prove about which events can start
(`napkin/program/reach.py`, [D16](decisions.md#d16)). This includes conclusions from the finite
transitions of events and enum states. "This event cannot fire with the plant closed" and "this
event could fire, and did not fire in this run" answer different questions. A trace gives only the
second. The first is proof information for callers and evidence displays. Nothing prunes a run by
it.

## What the experiments established at G0

Six prototypes tested the design outside the engine before the build (gate G0, 2026-11-18). They ran
on one machine: 4 shared cores, Python 3.13, and SciPy 1.18.1 with HiGHS 1.12.0. Their results
show capabilities and costs at that time. After G0, the build added the parser, the type checker,
the engine and an independent reference interpreter (`tests/reference/`).
[docs/engine/verification.md](../engine/verification.md) gives the tests that compare them today.

The scripts and the results of the six prototypes are in `scratch/rewrite/` at commit `af5428b`
([the archive](README.md#archive)). The folders are `a1`, `a2`, `a3`, `a4a`, `a4b` and `a5`.

### The notation

A prototype parser read all 27 code blocks of the previous version of the spec and 154 pieces of
inline notation. It refused the 72 pieces that the spec refuses, each with its message. That parser
used an earlier rule for units and had no `if` in a stage. No type checker ran at G0: a person
applied the type rules to 13 small models by hand.

### The rules of execution

A small reference interpreter, in exact fractions, reproduced the numbers of 31 worked cases from
the previous version of the spec and from its review. It calculated the sharing for a whole
connected set of flows at once. The rule of G0 is local sharing at each endpoint
([change 2](decisions.md#change-2)). None of the 31 cases has two sharing endpoints in a row outside a
**solver**, so the cases do not tell the two rules apart. At G0, the two-junction example had only a
calculation by hand. The interpreter also carried an absent value through arithmetic, and gave a
stale solver result with a warning. G0 replaced both rules ([D4](decisions.md#d4),
[D5](decisions.md#d5)).

### The solver

A prototype of the selection order, on one kept instance of HiGHS, gave each expected answer of the
spec for a solver:

- the staff hours
- the pump
- the provider
- both rows of the case with two bottlenecks
- the rates and levels of the worked network in W and in kW.

| What was measured | Result |
| --- | --- |
| The fair-sharing step alone, 3,000 places, four cases with 552 to 1,880 claims short | 50 to 172 linear programs; 1.1 to 4.4 s |
| The fair-sharing step alone, 30,000 places, one case with 4,315 claims short | 467 linear programs; 128 s |
| The same size with a heavier shortage | It failed partway: a later program was infeasible |
| The final distance step after fair sharing, 3,000 places, in the prototype | 38 s with the QP algorithm of HiGHS. The algorithm of the prototype did not converge |
| The final distance step with inequality rows, 200 small random cases | It agreed with an exact reference to 7e-9 |
| The solve library of the build, the four cases at 3,000 places, the whole selection order | The final distance step after fair sharing converged in 2.1 to 5.3 s (98 to 177 Newton steps), with no fallback. The QP algorithm of HiGHS, its exact fallback, did not finish on these faces in this run |
| Flows that join and leave a kept problem: 2; then 1.5 each; then 2; then none | Each answer equal to that of a problem formed again. At 30,000 places, 300 flows joined in 0.90 s, against 6.12 s for a problem formed again |
| A flow that takes more than its **request**, in a bridge of five **routes** | Total unmet 4.65, against 9.20 with each use capped at its request |

These results show specific capabilities and costs. They do not show that each network of 30,000
places finishes in a given time. They are the reason that the two costly steps have budgets and
stop by name ([D0](decisions.md#d0), [change 4](decisions.md#change-4)).

### The scale of the engine

A layout with pools of rows, links by row id and one sparse network moved a known quantity between
two rows of one table. It put the debit and the credit on the correct two stocks, before and after a
new order of the rows. The table engine before the rewrite refused that model. With its refusals
removed, it gave a wrong answer.

The same layout ran 30,000 places and 35,000 routes to 48 hours in 1.4 s, with rates that change
only at events. For a rate that reads a moving quantity, one connected component of the engine
before the rewrite took 8 to 16 s at 200 stocks. At 600 stocks it took 683 s in one case, and it
used all of the memory in two cases. A sparse integration of 60,000 stocks reached 48 hours in 32 s
while no stock rested at a bound.

These numbers belong to one implementation. They are not limits of the language. A large valid
model can take longer, or stop with an explicit failure of time, memory or accuracy. Its size never
changes its equations or freezes a moving rate ([D3](decisions.md#d3)).

### Members that come and go

A prototype ran occurrences whose flows join and leave a shared network. It gave the numbers of the
spec for the table of current flows, the frozen request, the shared limit and the **trigger** at
hour 10. When the prototype did not treat a join as a change of what the trigger reads, the trigger
fired at hour 6. The tank then held 12 L.

The prototype kept the total of each endpoint as an exact sum. With that, each rate was equal to
that of a problem formed again, in 59 of 59 checks. A running floating-point total differed after
9,451 of 10,000 joins and leaves. In Python on a busy machine, 100,000 starts and finishes with
1,000 active occurrences took 53 s under a shared limit that does not bind. Under one that binds,
they took 118 s. At G0, the rule that a proof covers the flows of events rested on that design and
on two runs.

### The catalogue

A translator changed 6,691 of the 6,960 logical lines of the models of that time mechanically
(96.1%). Then six models had a full translation by hand. A check of meaning passed on each. It
covered each number with its unit, each text, the kind of each name, and the outputs that the old
compiler proved cumulative. The same check refused a translation that was wrong on purpose. That
translation changed the accumulated unserved volume of the water model into a formula of the present
shortfall. At G0, no translated model had run, and the translations used spellings that G0 replaced
([change 1](decisions.md#change-1)).

## Delivery experiments on the engine before the rewrite

At commit `13b0969`, the engine before the rewrite ran experiments of delivery in memory. They used
channels declared in advance, and a gate for the delayed start. Both deliveries requested 10 L/h.
The figures are litres for each delivery and hours to finish.

| Case | Delivered at 1 h, A / B | Finish, A / B |
| --- | --- | --- |
| Separate batches of 20 L | 10 / 10 L | 2 / 2 h |
| A shared supply of 40 L with a total throughput of 10 L/h | 5 / 5 L | 4 / 4 h |
| The same shared supply, with B starting at 1 h | 10 / 0 L | 3 / 4 h |

For the delayed start, the totals of A and B at hours 2, 3 and 4 were 15/5, 20/10 and 20/20 L. The
checks of conservation passed, and the traces of completion agreed. These results show delivery with
flows declared in advance. The experiment did not include flows created during a run, or the
throughput of a solver.

The proofs and the readers of the timeline of that engine assumed a fixed model structure. Its
general continuous path built a dense matrix of stocks by flows. These limits matter when a reader
compares the delivery results with the examples of flows that a run creates.

## The speed of the engine after the last audit

The last audit measured four workloads of the engine against a baseline. Each median ratio was
below the limit of 1.05.

| Workload | What is timed | Median ratio, candidate / baseline |
| --- | --- | --- |
| Sparse tanks | Run and record | 1.036 |
| Component tanks | Run and record | 0.983 |
| Events | Run and record | 0.972 |
| Declared solver | Run and record | 0.80 |
| Declared solver | Build, plan, run and record | 0.83 |

A ratio below 1 means that the candidate is faster than the baseline.

- **The baseline** is commit `6202824`. **The candidate** is commit `4b372a0`.
- **The machine** was macOS 15.1 on arm64, with Python 3.13.16 and one thread for each library of
  linear algebra.
- **The driver** is `tools/bench/port_benchmark.py` (at commit `17271d5` in the history), in its
  phase `final`. It ran three matched pairs for each workload, with the order alternating: the
  baseline first, then the candidate first, then the baseline first.
- **The ratio** of a pair is the time of the candidate divided by the time of the baseline. The table
  gives the middle of the three ratios.

The workloads are scripts in `tools/bench/port/` (at commit `17271d5` in the history):

| Workload | Script and arguments | What it calculates |
| --- | --- | --- |
| Sparse tanks | `s1-engine/bench_moving_tanks.py --tanks 12 --hours 12 --method sparse` | 12 independent tanks fill from `SOURCE` for 12 h, with a request that reads the moving water. The Sparse **method** runs each tank. The script checks each reading against the closed form. |
| Component tanks | The same, with `--method component` | The same tanks on the Component method |
| Events | `s4a-engine/bench.py 1200 48 12` | 1,200 places to 48 h. A clock starts an event at each place every few hours, and each occurrence owns a flow of 1 L/h for one hour. |
| Declared solver | `s5-engine/bench.py 3000 3500 1500` | A network of 3,000 places, 3,500 routes and 1,500 sources with one declared solver that minimizes the total unmet need. At 24 h a stage cuts the supply to 0.8, and the solver solves again. The run goes to 48 h. |

The seconds of each pair, baseline / candidate:

| Measurement | Pair 1 | Pair 2 | Pair 3 |
| --- | --- | --- | --- |
| Sparse tanks, run and record | 1.890 / 1.970 | 1.901 / 1.970 | 1.908 / 1.975 |
| Component tanks, run and record (two runs in each batch) | 1.100 / 1.081 | 1.105 / 1.095 | 1.109 / 1.075 |
| Events, run and record | 230.0 / 223.3 | 229.4 / 223.1 | 227.3 / 222.5 |
| Declared solver, run and record | 8.161 / 6.582 | 8.246 / 6.604 | 8.206 / 6.559 |
| Declared solver, build, plan, run and record | 9.376 / 7.799 | 9.459 / 7.811 | 9.424 / 7.773 |

The table of the campaign, its raw samples, schedules and calibrations are in
`scratch/rewrite/audit/owner-fixes/final/mac/` at commit `af5428b`: `final-speed.md`, and
`final-speed-raw.zip` (SHA-256
`e32c9df76d73c497db0f5f051bd2ff1791e9135db0347967ffa384064d5009cc`).

**At commit `3cefe5f`, Component is slower on the tanks.** In the table above, a run of the Component
tanks takes about 0.55 s, and a run of the Sparse tanks 1.97 s. The audit of December 2026 timed the
same script at `3cefe5f`, on a loaded machine of four cores: 1.83 to 2.09 s on Component, and 1.09 to
1.32 s on Sparse. So Component took 1.4 to 1.7 times the time of Sparse. 76% of its time was in
`record.fitted`, which evaluates the rates again at the points of the fit. Sparse uses the samples of
its own steps (review e4 of [the audit](../audit/README.md)).

## The cost of no closed form

Until 2026-12-23 a method of its own, Component, gave some segments in closed form: a positive linear
system of compartments by the exponential of its matrix, and a set whose rates hold as lines. The
owner decided that the engine has no code for a shape of a model, so the method is deleted. The rule
for rates that hold is general, and Sparse has it now ([methods.md](../engine/methods.md#sparse)).

None of the five large models that were timed took the exponential. A model made only of linear
compartments pays for the deletion. A chain of tanks, each of which drains to the next
in proportion to its level, on one thread:

| Chain | With the exponential | On Sparse |
| --- | --- | --- |
| 10 tanks | 0.14 s | 1.0 s |
| 40 tanks | 0.59 s | 2.26 s |

The levels of the two builds differ by at most about 5 × 10⁻¹¹ on a total of 1. At 300 stocks the
exponential was the slower of the two: 28 s for a chain over 24 h, and 8 s on the loop.

**A long horizon.** The exponential gave a segment of any length in one evaluation. Sparse reads its
rates at least each half hour (the step cap), so its time grows with the horizon. Two tanks that drain
into each other in proportion to their level took 0.02 s at each horizon with the exponential:

| Horizon | Evaluations on Sparse | Time |
| --- | --- | --- |
| 1,000 h | 3,098 | 1 s |
| 10,000 h | 21,217 | 4.1 s |
| 100,000 h | 201,231 | 35 s |

At 10¹² h the run stops with a failure of its evaluation budget, at 121,167 h.

## A stock at its bound

An experiment made a trigger wait for the solver to report that a stock reached its bound.
A tank started with 1 L. Its outflow rate was its remaining volume divided by 1 h. Its exact
volume stays positive at every finite time. At `rtol = 1e-6` and `atol_factor = 1e-7`, the
polynomial inside a Radau step reached zero at 24.767623278 h. The empty-tank event fired.
The exact volume at that time was 1.7521e-11 L.

The same experiment covered 24 water runs and six displayed values per run. Each absolute
tolerance factor was one tenth of the relative tolerance. At `rtol = 1e-7`, all 144 displayed
values matched the contact experiment at `rtol = 1e-9`. At `rtol = 1e-6`, eight Cape May runs
showed an economic loss of $36,000. The tight setting showed $35,000 in each run.

In another test, a stock stayed 1e-12 L above its lower bound. The trigger waited for contact.
The same comparison in a stage guard and a public formula returned true, and a flow switch let
1 L move. A design that uses bound contacts must give triggers, stage guards, solver switches
and historical readers the same answer at the same time and round.

## Joining adjacent formula fits

We tested joining fitted formula pieces across ordinary solver-step boundaries. The experiment
kept event times, contacts, jumps and previously observed starts. For each candidate it fitted
one polynomial over the combined span and checked the error on both original segments.
Both runs used the tight defaults and a disabled run store. The table gives CPU time for the
whole simulation, including checks on candidates that the recorder rejected.

| Case | Existing boundaries | With joins | Record pieces before and after |
| --- | ---: | ---: | ---: |
| Workforce prototype, 5 years | 8.904 s | 9.322 s | 45,586 → 27,882 |
| Heat wave, 200 h | 54.358 s | 58.031 s | 85,354 → 71,250 |

The traces matched in both cases. In heat wave, a change of 3.628e-12 in a fitted rate
was multiplied by about 931 people. At 39.188080006 h the stored value of
`confined_65_to_74.die_well.capacity` differed by 3.378e-9, above its 1e-10 allowance.
The public reading there was identical. The recorder retains its existing formula boundaries.

## Composing a sum of many stock histories

Revisit this design when a real model has a fixed sum over about 50 collection members.
Across 210 catalogue runs, the largest such sum had five members, in Washington DC.
All catalogue reductions together used 5.60 CPU seconds. The immediate benefit is in
the synthetic `instances` benchmark.

For each interval between input changes, express the members' recorded polynomials in the
same time coordinates. Add their coefficients in the existing pairwise sum order. When one
member changes, recompute its path to the root. Use the configured tolerance and the sum's
own scale to bound the numerical error, including cancellation. At a change or cutoff, read
the landed values with the ordinary evaluator. The evaluator also handles missing coverage
and any interval where the arithmetic cannot establish the error bound. The recorder still
owns observed starts and the piece budget.

At 100 cells, a complete run took 71.29 CPU seconds. Its record matched the reference for all
84,000 pieces and 717 trace entries. The two global sums took 25.30 CPU seconds across 292
observations in a separately instrumented run. Replaying their actual inputs took 1.68 CPU
seconds for composition, including changes to previously observed inputs. Applying the native
fitter to 1,878 affected intervals, reading 2,094 landed points and finding those intervals
added 1.22 CPU seconds. This gives a **projected whole-run saving of 31.4%**. A fallback for
an entire observation would retain 24.70 seconds of the original sum work. The interval
fallback accounts for the difference.

The engine still uses its existing sum implementation. The 31.4% figure is an external
replay estimate. A production speedup remains unverified. Before adopting the design, time
the whole engine, verify small collections and compare the first budget excess across a
checkpoint, including pieces that land exactly at the cutoff.

## Recording a moving solver at an unrelated moment

We counted incoming history writes on the 25-cell `instances` case at `367040c`. Each cell
has its own solver. The budget check before a moment asked every moving cell for its history.
This caused all 900 writes inside an open step. The other 742 writes came when a cell completed
its step. Formula assembly subsequently read those pieces.

The solver now books each incoming physical transfer at the same time as before. A reader
at a moment can use the dense solution directly. When the solver completes or retires a step,
it writes that step's history. A checkpoint takes its own copy of the accepted prefix. A terminal
failure keeps the prefix that the solver has already booked. The public record and the
checkpoint expose a curve only through the accepted cutoff.

The budget check now counts only the pieces that are already committed before each check point.
When that count exceeds the budget, the recorder completes that boundary once, in a private
projection, and cuts the record at the latest check point whose complete prefix fits. Checking
the budget does not post a second transfer or put a new boundary into the live trajectory.

The rest of this section gives the measurements of `8a0c70f`. Its budget check was different: it
first tried to prove a bound on the pieces, made an exact private record when the bound was not
sufficient, and used counts from the private record again for unchanged rows. Later changes removed
the bound and the reuse.

On the 25-cell case the solver fitted 817 whole steps and no partial step. The budget
check fitted 437 of those steps first. Each completed step reused its earlier fit.
There were no live history writes from the budget check.

On the five real piece limits, every live record was byte-identical to its own unlimited
record trimmed to that limit. In Juneau, 923 pieces covered 109.692307680 h, up from
103.2 h. The new record had 18 fewer charged starts through the later cutoff. The other
four limits stopped at the same time as before. In the occurrence-alias fixture, every
limit from 1 through 182 preserved the first excess, charged starts, trace and coverage.
At limit 51, both records were byte-identical and stopped at 1 h. The largest difference
in a curve inside a cutoff was 7.11e-15 L, in `yard.sink` immediately before 3 h.

The 5-year workforce prototype illustrates the cost of an inconclusive bound. All 103
checks with a pending step required an exact private record. Those private checks used
6.20 CPU seconds in a separate instrumented run. The isolated whole run went from
8.95 to 14.84 seconds and saved two pieces, from 45,577 to 45,575.

For the `instances` measurements, each process used one numerical-library thread and
the run store was off. Each pair gives the measurements before and after the change.
Times are in CPU seconds. The function times include their callees and overlap.

| Work | 50 cells | 100 cells | 200 cells |
| --- | ---: | ---: | ---: |
| Complete profiled run | 14.87 → 11.38 | 60.60 → 41.32 | 287.67 → 192.97 |
| Sparse solver history fit, `Sparse._record` | 5.40 → 1.16 | 20.87 → 2.62 | 78.80 → 5.94 |
| Budget check, `Recorder.check_budget` | 10.63 → 5.65 | 51.57 → 24.78 | 268.58 → 136.31 |
| Assembly of the two collection sums | 4.17 → 3.12 | 25.02 → 14.93 | 164.46 → 80.41 |
| Stored pieces | 28,013 → 21,213 | 84,000 → 56,400 | 280,007 → 168,807 |

At 200 cells, the budget check used 50.59 CPU seconds to bound the piece count in
`Recorder._fits_bound`. Complete assembly of the two sums grew 4.79× and 5.39×
with successive doublings. The solver's own history fit grew 2.26× and 2.27×.

## Evaluating only where the mathematics needs it

[Change 34](decisions.md#change-34) measured on the 5-year workforce prototype
(`prototypes/cyber_workforce_sketch/model.scn`), sampled, seed 1, on one machine of four cores.
Before is `8c4cebd`; after is `21fa815`.

| Work | Before | After |
| --- | ---: | ---: |
| Complete run | 347 s | 43 s |
| Evaluations of the sparse set's network | 107,573 | 25,351 |
| ... of them to fit the record | 82,160 | 0 |
| Calls of the general solver of local sharing (`selection.select`) | 77,548 | 0 |
| Radau steps | 2,144 | 2,146 |

- **The record.** It read every flow again at Chebyshev points after each step, about 38 times a
  step, against about 12 evaluations for the step itself. It now takes each step's pieces from the
  step's own samples (`record.collocated`).
- **The general solver.** It ran on every evaluation once a queue between two tasks was empty (from
  2.85 years), at about 2.6 ms for a part of two unknowns. The closed form of supply order now holds
  flows with legs.
- **What remains,** in a run with the logger: about 12 s in formulas, 9 s in building sets again
  (87 sets in the run), 3 s in local sharing, and the rest in Radau's algebra, triggers and books.
- **At commit `3cefe5f`, the general solver runs again.** The table holds for its sampled run at
  `21fa815` only. In the half-year run of the prototype at `3cefe5f`, the general path
  (`Instant._general`) ran 1,299 times with 6,275 programs of HiGHS: 4.97 s of 7.48 s. In the median
  run of the prototype over five years, 17,211 calls of `selection.select` took 92 s of 139 s. Each
  call solves a part in which two legs of one flow are in two groups, which the closed form does not
  hold. The audit did not find why the count changed after `21fa815` (reviews e1 and e3 of
  [the audit](../audit/README.md)).

**The verification.** `python -m tools.verify` compared the `all` set (258 cases) with the capture
of `8c4cebd`.
- **The record change (`495aeaf`, `14e8d1b`)** changed no trace entry of any case, record or
  resumed.
- **The closed form (`21fa815`)** changed 5 traces: the roundoff residual of one near-tie placement
  in the Washington DC variants (3.2e-14 against 1.8e-14 in a band of 1e-6). The time, the placement
  and every decision were the same.
- **253 of 258 cases agree numerically.** The 5 others differ where Change 34 says they may:
  - in 4 heat-wave runs, a death rate of 1.2e-8 people/h differs by 3.3e-10 between nodes, against a
    flow tolerance of 1e-10;
  - in the prototype, the served fraction of a collection cohort reads 1 instead of 0 at the instant
    at which the cohort begins to ask.

**Measured and not adopted.**
- **A rebuilt set that takes its stores' last step size.** Steps fell 17%, but evaluations rose 5%:
  after a moment, the inherited step was rejected and taken again more often than the cold start
  ramped up.
- **A write that does not change a value starts no rebuild.** 39 of the year's 466 writes were such,
  each in a moment that built the same set again for other writes.
- **A step accepted only when its opening rate is resolved,** in place of the books'
  re-integration. It would have rejected 211 of 280 steps of a year of the prototype that the books
  accept. Over a whole step, the opening's error integrates to zero.
- **Component and moving declared solvers recording from their samples.** Their records cost 0.00 to
  0.02 s in the catalogue's models.

## The savepoint of a commit

A commit of a stage takes a savepoint (`moment._Savepoint`), not a snapshot of the declared state of
the run. Z3 measured both at `fd64e77`, on the commits of one run of each of three timing cases of
`tools/verify.py`:

| Timing case | Commits of the run |
| --- | ---: |
| `prototype_5y` | 777 |
| `washington_dc` | 144 |
| `cyber_wartime` | 304 |

| What a commit takes | Microseconds for each commit |
| --- | ---: |
| A savepoint | 5 to 10 |
| A copy of only the parts that `discard` takes back | 64 to 810 |
| A snapshot of the declared state | 290 to 3,450 |

A snapshot takes 60 to 360 times as long as a savepoint. On `prototype_5y`, a run of about 9 s, the
snapshots add about 2.7 s.

## The review of 2026-12-09: where the time goes, before and after

The review sampled the stack of the engine while it ran each case, and counted the share of the
samples inside each of five regions. The regions overlap: a sample counts once for each region on its
stack. The base is `05bdea4`; the repaired engine is `f0c193d`, the end of the plan of the review
([the ledger](../progress.md#the-review-of-2026-12-09)). One run of each case, on a machine of four
cores; the shares, not the seconds, are the measurement, because the thread that samples slows the run.

| Case | Predict conditions | Read conditions in rounds | Make solver steps | Field evaluations | Build sets |
| --- | --- | --- | --- | --- | --- |
| washington_dc | 53 → 23 | 19 → 14 | 8 → 10 | 8 → 10 | 14 → 16 |
| juneau | 71 → 24 | 9 → 5 | 20 → 18 | 4 → 4 | 11 → 10 |
| heat_wave | 77 → 26 | 1 → 1 | 33 → 29 | 1 → 2 | 11 → 10 |
| cyber_wartime | 3 → 2 | 9 → 7 | 7 → 6 | 0 → 0 | 15 → 14 |
| prototype, 0.5 years | 0 → 0 | 0 → 0 | 37 → 38 | 10 → 10 | 33 → 26 |
| prototype, 1 year | 0 → 0 | 0 → 0 | 38 → 40 | 9 → 9 | 31 → 25 |
| prototype, 5 years | 0 → 0 | 0 → 0 | 39 → 38 | 10 → 10 | 28 → 26 |
| synthetic guards, size 40 | 59 → 40 | 21 → 19 | 0 → 0 | 0 → 0 | 4 → 5 |
| synthetic events, size 40 | 11 → 22 | 22 → 26 | 0 → 0 | 0 → 0 | 25 → 24 |
| synthetic formulas, size 40 | 0 → 0 | 0 → 0 | 57 → 63 | 0 → 0 | 0 → 0 |

- **The regions** are functions by their names: predict conditions is `Triggers.predict_all` and
  `Triggers.predict`; read conditions in rounds is `Triggers.conditions` and `Triggers.check`; make
  solver steps is `step` of a moving method and the solvers of `scipy.integrate`; field evaluations
  is `rates` of the engine; build sets is `Ways.build`.
- **At the base, a prediction made the next step of a way** (I5). The repaired engine makes it in
  `Run.ahead`, so a share of the predictions at the base is the work of a step.
- **The script** starts a thread that reads the stack of the main thread every half millisecond.

The paired benchmark (`python -B -m tools.bench.paired`) gives the seconds of a cold run of each case
of the timing set at `f0c193d` over those at the base, the median of three pairs, each sample in a
process of its own:

| Case | Ratio | The ratios of the pairs |
| --- | --- | --- |
| washington_dc | 0.59 | 0.62, 0.59, 0.59 |
| prototype, 1 year | 0.83 | 0.93, 0.78, 0.83 |
| prototype, 5 years | 0.89 | 0.90, 0.89, 0.82 |
| cyber_wartime | 0.95 | 1.18, 0.73, 0.95 |
| juneau | 0.95 | 0.93, 1.00, 0.95 |
| heat_wave | 0.99 | 0.99, 0.99, 1.15 |
| prototype, 0.5 years | 1.13 | 0.81, 1.13, 1.17 |

The prototype at 0.5 years is a case of 1.3 s: its 10 pairs, these 3 and 7 more (whose median is
1.07), go from 0.81 to 1.27. Its CPU time is that of the base: 8 cold runs of each build, one after the
other, take a median of 2.32 s and 2.30 s, and the least of 5 warm runs is 1.34 s and 1.39 s.

## Sharing decisions across the engine

The comparison uses `a7fa7a6a` as the baseline and `19edf6cc` as the candidate.
For Python files under `napkin/`, count each line where a statement starts once, omitting
docstrings. Count branches as `if` statements and expressions, loops, comprehensions, `try`
and `match`. These counts describe the source. The work counts below measure particular inputs.

| Measure | Baseline | Candidate |
| --- | ---: | ---: |
| Lines containing the start of a statement | 47,845 | 47,725 |
| Branches | 15,739 | 15,643 |
| Walks of parent links to the root of a connected set, counted in the source | 8 | 1 |
| Full placements and unit walks for a builder with 100 members and 100 value lookups | 2 each | 1 each |
| Calls to spell expressions in that builder | 402 | 201 |
| Collection visits in a selector query with two aliases of the same two reads | 4 | 2 |
| Definition notifications for a write and its rollback | 3 | 2 |
| Validations at an immediate edit | 2 | 1 |
| Input history searches for a formula with 128 openings | 257 | 129 |
| Additional reads of definition metadata in ten reports after the initial read | 20 | 0 |

A structural path that resolves to a particular member can still require another placement
to preserve draw numbering. A queued edit still needs validation in the restarted stage. A
failed write and its undo each advance the version, so a result computed during the failed
write cannot survive it. The recorder and reader share the fit boundaries while retaining
their respective origins for the error tolerance.

The [decision map](../engine/owners.md) names the checks for each mechanism. The builder
checks are in `tests/program/test_constant_member_keys.py`. The watch test counts visits to
`Collection.reads` and also checks that a request hides the keys of its rate. The rollback
test in `tests/engine/test_audit_after_g2.py` exercises a live restart and a restored checkpoint
at the same instant as an earlier successful commit.

### Paired timings

The paired benchmark ran on Python 3.12.14 with one linear algebra thread and the run
store off. The seconds are medians for each build. The last column is the median of the
ratios of individual pairs, so it can differ from the ratio of the two time columns.
All pairs gave identical records.

| Timing case | Pairs | Baseline (s) | Candidate (s) | Candidate / baseline per pair |
| --- | ---: | ---: | ---: | ---: |
| `heat_wave` | 3 | 6.727 | 6.758 | 0.959 |
| `washington_dc` | 3 | 16.814 | 16.119 | 0.925 |
| `juneau` | 3 | 2.700 | 2.690 | 0.964 |
| `cyber_wartime` | 3 | 0.498 | 0.503 | 1.014 |
| `prototype_0.5y` | 3 | 1.422 | 1.409 | 1.011 |
| `prototype_1y` | 3 | — | — | **1.117** |
| `prototype_5y` | 3 | 8.002 | 7.511 | 0.950 |

**Six of seven cases passed** the original three-pair comparison. The median ratio for
`prototype_1y` exceeded 1.05. The original per-build medians were not recorded here.

An exploratory extension added six pairs for that case after the result was known. Their
ratios ranged from 0.868 to 1.018. Across all nine pairs the build medians were 2.098 and
2.108 seconds and the median ratio was 1.017. Selecting the sample count after seeing the
result biases that estimate. The original failure stands.

## Finishing the eight shared rules

The baseline is `2d95be2b` and the cleanup is `5961765a`. The counts below use the same
statement and branch definitions as [the preceding comparison](#sharing-decisions-across-the-engine).
The engine directory shrank by four lines. The whole package grew, largely because of the new
exact comparison algorithm. These changes remove independent decisions without materially
reducing the volume of source.

| Python source | Lines | Statement starts | Branches |
| --- | ---: | ---: | ---: |
| Engine before | 42,023 | 23,084 | 7,237 |
| Engine after | 42,019 | 23,091 | 7,242 |
| Package before | 86,483 | 47,725 | 15,643 |
| Package after | 86,597 | 47,818 | 15,680 |

`Plan` has 135 methods in both builds. The table separates work done during a run from
the number of independent implementations in the source. Counts refer to the indicated
examples. A shared rule can still need the same number of reads.

| Decision and owner | What the check measures |
| --- | --- |
| Watched reads in `Triggers._watched_keys` | A schedule changed once. The clock and predictor together walked the roots four times before and twice after, once per definition. |
| Definition lookup in `_DefinitionHistory` | Two time indexes became one implementation. In 65 entries, five out-of-order lookups took 35 probes and a late two-interval window took 11. A captured read at the same time still sees its own writer. |
| Declared endpoints in `Settings.declared_limits` | The solver's private endpoint validator and upper-bound construction are gone. It still reads current endpoints after each stage and reads no endpoint column after a failed capacity check. |
| Family in `ConnectionSettings` | A formula request and capacity take one column read together, also used to record their raw values. Family has no separate sign policy. |
| Lines and Sparse in `Settings.checked` | Two check-and-pack procedures became one. Lines still checks the request before reading the capacity. Sparse checks the vector it already evaluated. |
| Negative trial requests in `MovingTransfers._breaches` | On the drain in `test_moving_requests.py`, both builds sampled 33 distinct times at no charge to the evaluation budget. Band setup during observation fell from 33 calls to zero on MovingDeclared and from one to zero on Sparse and Component. |
| Flow endpoints in `flow_sides` and `flow_endpoints` | Three extra direction lists were deleted. On the two-flow pump, Component and the capacity watch still make four lookups each, with different filters. |
| Comparison rows in `Comparisons.rows` | Hashes of the binding key per batch fell from 7 to 2 cold, 3 to 1 warm and 6 to 1 on the first read after an edit. All 1,000 obsolete sum bindings were released in the edit test. |

### Comparison floors

Three alternating pairs in fresh processes timed the first floor lookup with `time.process_time`.
Each binding of `a` has the 900 integer choices 1 through 900. Each binding of `b` has the
900 multiples of 900 through 810,000. The floor of `x` is one. Both operands are compared
with zero. Times are median CPU seconds, measured separately from the model timings.

| Expression | Floor | Before | After | Speedup |
| --- | ---: | ---: | ---: | ---: |
| `x * (a + b)` | 810,900 | 3.188 | 0.055 | 58× |
| `x / ((a + b) - 405900)` | 1 | 6.189 | 0.036 | 172× |

The largest cached list of choices fell from 810,000 to 900 in both cases. The inline sum
case in `tests/core/test_comparison_choices.py` takes 1,800 exact additions. Each row needs
its two extremes and, for a divisor spanning zero, the neighbours of zero. The optimization
applies at the outer binary combination. It does not bound the cost of building its operands.

### Result checks and separate fixes

The cleanup preserves the existing difference between methods on negative settings of a
direct flow. The exact comparison with `2d95be2b` covered 28 quick cases in normal mode
and again with fast-path checking, 19 audit reproductions and seven large models. Every
case matched, including the checkpoints and resumed records where applicable. The comparison
normalizes the engine identifier in checkpoints.

The subsequent commits deliberately change the following cases.

| Commit | Earlier result | Corrected result |
| --- | --- | --- |
| `0c3b924c` | A stage assigning the first capacity on an endpoint could cause a conversion of infinity to a fraction at startup. | The endpoint stays unlimited until the assignment. |
| `be566cb4` | A declared direct flow driven by a growing stock reported its final 1 L/h throughout a two-hour run. | The rate falls from 3 to 1 L/h. The solver uses the stock at each trial time. |
| `cc293e4e` | A direct flow could ignore a falling capacity that a stage introduced. | The recorded rate follows the new limit and retains the earlier unlimited interval across restoration. |
| `41e1ac43` | Negative settings on direct flows could produce a negative rate or silently give zero, depending on the method. | [Change 51](decisions.md#change-51) applies the directed sign rule to both settings. |

The same exact comparison passed on `c1c9bf5a`, including the correction that keeps
a shared endpoint as the sum of its current members. The full suite caught this regression
on both Component and Sparse. It came from the producer selection in `be566cb4`.
A 3 L/h inflow leaves at 2 h, and the direct flow copying the endpoint reads 4.5 L/h at 1.5 h and 2.5 L/h at 2.5 h, including through a checkpoint.
The follow-up run of the architecture and related engine tests passed all 816 cases.

Including those fixes, the engine has 42,051 lines, 23,112 statement starts and 7,252 branches.
The package has 86,629 lines, 47,839 statement starts and 15,690 branches.

### Full-suite results

Both runs included all scenarios. While other suites were active, the cleanup at
`65d71f18` had 20,500 passes and one failure. Austin's diagram layout took 6.54 s
against the 5 s limit. The policy run at `41e1ac43` had 20,602 passes and three failures.
El Dorado's diagram took 7.09 s, and two endpoint cases failed before the correction
in `c1c9bf5a`. Each run had six skips and three expected failures.

The catalogue check rendered all 58 committed summaries from scratch and matched
all 58 on each build. Each build also reran three stored cases and matched all three.

After the other jobs finished, the complete catalogue diagram check passed on both
builds, 19 of 19 each. The slowest whole tests took 2.04 s and 2.14 s, respectively.
The time limit covers only layout. The cleanup deep tier passed 116,014 tests with
61 skipped and one expected failure.

### Fixed nine-pair campaigns

Both campaigns compare with `development` at `a7fa7a6a` on Python 3.12.14. The
sample count and the seven models were fixed before each campaign. Each pair
alternated which build ran first. Each sample used a fresh process pinned to one
CPU, with the run store off and one linear algebra thread. The ratios below divide
candidate wall time by baseline wall time. The per-model limit is 1.05 for the
median of nine ratios. All other verification jobs were idle during sampling.

**Cleanup at `5961765a`.** All 63 pairs gave identical records. Six models passed.
The one-year prototype exceeded the limit. The campaign ended at its planned size.

| Model | Median | All nine paired ratios in order |
| --- | ---: | --- |
| `heat_wave` | 0.958 | 0.832, 1.015, 0.892, 0.969, 0.960, 0.870, 0.916, 1.370, 0.958 |
| `washington_dc` | 1.034 | 1.159, 0.994, 1.146, 1.154, 0.983, 1.034, 0.957, 1.007, 1.045 |
| `juneau` | 0.965 | 0.894, 1.113, 0.939, 0.934, 1.011, 0.897, 0.965, 1.027, 0.984 |
| `cyber_wartime` | 1.024 | 1.067, 1.100, 0.999, 0.947, 0.881, 1.079, 1.024, 0.885, 1.082 |
| `prototype_0.5y` | 0.976 | 0.945, 1.044, 1.195, 0.976, 0.911, 0.973, 0.984, 0.968, 1.110 |
| `prototype_1y` | **1.058** | 1.058, 1.120, 1.173, 1.186, 1.009, 1.060, 0.912, 0.975, 0.988 |
| `prototype_5y` | 0.999 | 1.060, 1.058, 1.011, 0.900, 0.878, 0.846, 0.999, 1.154, 0.953 |

A profile of the one-year model showed that `Comparisons.literal_sum` was checking
whether every scalar result was finite, including results of sums already known to
have a nonliteral operand. The number of finiteness checks there rose from 9,935
in development to 188,419. Returning early for cached nonliteral sums brought it
back to 9,935. The work count establishes how many checks were avoided. A difference
in wall time between campaigns cannot be attributed to that change alone.

**Revised build at `88bc7767`.** A new nine-pair campaign included the separate
correctness fixes, the direct-flow sign rule and the early return for nonliteral sums.
All seven models passed and all 63 pairs gave identical records.

| Model | Median | All nine paired ratios in order |
| --- | ---: | --- |
| `heat_wave` | 0.962 | 0.960, 0.962, 0.963, 0.938, 0.923, 1.133, 1.019, 0.850, 1.035 |
| `washington_dc` | 1.036 | 1.146, 0.957, 1.045, 1.036, 1.106, 1.076, 1.002, 1.018, 0.940 |
| `juneau` | 0.963 | 0.887, 1.004, 0.876, 0.989, 0.849, 0.957, 0.963, 1.025, 0.994 |
| `cyber_wartime` | 0.980 | 0.989, 0.980, 0.929, 1.050, 1.119, 0.970, 1.023, 0.877, 0.889 |
| `prototype_0.5y` | 0.945 | 0.994, 0.790, 0.875, 0.945, 0.895, 1.017, 1.088, 0.965, 0.823 |
| `prototype_1y` | 1.003 | 0.915, 0.873, 0.972, 1.074, 1.003, 1.232, 1.016, 0.908, 1.156 |
| `prototype_5y` | 1.022 | 1.071, 1.066, 1.004, 1.147, 0.994, 1.022, 1.266, 0.966, 1.013 |

All 960 core, architecture and evaluation-cost tests passed on the revised build.
A further 36 checks passed, including all 19 catalogue layouts, both previously
failing endpoint cases and the paired benchmark tests. The build matched
`2d95be2b` on every quick, checked, audit and large-model exact comparison. The full regular and deep counts above belong to the earlier builds.
The final package has 86,631 lines, 47,842 statement starts and 15,691 branches.
The engine directory has the same counts as `c1c9bf5a`.

### Comparison floors through literal operations

The follow-up to the cleanup carries signs, literal offsets, multiplication by a literal on
either side and division by a nonzero literal into each candidate evaluation. It preserves
the order of operations. A reciprocal of a variable or a possible overflow of an intermediate
can still require enumeration.

Let `P` be the left-associated product of four choices, one for each prime 2, 3, 5 and 7.
Each choice is that prime to an integer power from 1 through 30. With a unit floor for
`x`, the two divisor cases gave the following first-lookup CPU seconds on this machine.
Each measurement is one observation under load. The work counts are the regression test.

| Expression | Exact floor | Before | After | Largest cached choice list, before and after |
| --- | ---: | ---: | ---: | ---: |
| `x / -(P - 5)` | 1/205 | 13.033 | 0.268 | 810,000 → 27,000 |
| `x / (2 * (P - 5))` | 1/410 | 13.588 | 0.291 | 810,000 → 27,000 |

The first three factors still form all 27,000 products. For `D` factors with `N` independent
choices each, a left-associated product can retain `N^(D−1)` distinct intermediate values.
The test with ten choices per factor limits exact multiplications to 1,140. The earlier
implementation used 11,100 or 21,100 across the six wrapped expressions. A separate seeded
check (5104) compared 100,000 signed expressions against exhaustive fraction arithmetic and
found no discrepancy in either product or quotient floors.


### Completing Change 51

Each moving method now uses one sign scan per trial request vector. The three trial tests
in `test_rate_settings.py` measured two scans on `94995361`. The accepted-state check lives
in `MovingTransfers`. The same network layout supplies the raw columns for a solver step
and for a sign observation.

The directed rate that a downstream formula reads and the one that a history composes
share `Value.read_node`. A failed first settlement leaves no anchor. On the amplified
meter example the feed now reads 2 L/h and the store reaches 4 L in 2 h. A separate
pre-existing case exposed a second error inside a capacity's comparison band.
When a request moves linearly between −9×10⁻¹⁰ and 9×10⁻¹⁰ L/h in one hour, a capacity
of 10⁻¹⁰ L/h limits the meter for 4/9 h. The triangular part adds the equivalent of
1/36 h at the limit. The amplified feed gives 2.0472222222 L in either direction.
Previously it gave 2.1 L while rising and 2 L while falling.

The clock watch handles the quadratic dip at 1 h and the same dip shifted to 0.812345 h.
The latter first leaves its band at approximately 0.811345500125 h. With minima at 0.6
and 1 h, a failed history sample at 1 h used to hide the first breach. Sparse now stops
at 0.59751667 h. It also checks upstream settings if a failed allocation prevents a
downstream read. A stockless Sparse checkpoint preserves the transfer clock without
requiring stock lines.

Checking the settings before fitting the history removed two failed fits from the
square-root example in `test_rate_sample_failure.py`. It still takes one complete fit.
The one-hour and 10¹²-hour versions of the same certified compartment step both need
zero clock grids.

| Build | Engine lines | Statement starts | Branches |
| --- | ---: | ---: | ---: |
| `a7fa7a6a` | 42,262 | 23,219 | 7,334 |
| `94995361` | 42,051 | 23,112 | 7,252 |
| `88a5bd0e` | 42,199 | 23,194 | 7,282 |

This pass adds 148 engine lines, including 84 in the polynomial locator. The setting
consolidation in `d5f27363` removes 23 production lines. The package at `88a5bd0e`
has 86,786 lines, 47,931 statement starts and 15,724 branches.

### Timings after the setting and checkpoint fixes

Each campaign compares a clean build with development at `a7fa7a6a`. Each uses nine
alternating pairs per model, fixed in advance, on one pinned core with the run store
off and one linear algebra thread. The limit for the median wall-time ratio is 1.05.

**Before reusing the closed-form proof.** All 63 pairs gave identical records. Six models passed.

| Model | Median | All nine paired ratios in order |
| --- | ---: | --- |
| `heat_wave` | **1.109** | 1.210, 1.125, 0.766, 1.104, 1.109, 1.048, 1.010, 1.144, 1.380 |
| `washington_dc` | 0.977 | 1.051, 0.920, 0.965, 1.115, 1.197, 0.823, 0.977, 1.075, 0.874 |
| `juneau` | 0.974 | 0.956, 0.949, 1.054, 0.838, 1.006, 0.811, 0.974, 0.975, 0.977 |
| `cyber_wartime` | 1.012 | 1.243, 1.084, 1.012, 1.275, 0.962, 0.770, 0.961, 0.912, 1.016 |
| `prototype_0.5y` | 1.002 | 0.866, 1.002, 1.106, 0.972, 1.071, 1.075, 1.106, 0.953, 0.959 |
| `prototype_1y` | 1.028 | 1.200, 1.028, 0.883, 1.046, 1.035, 0.981, 1.057, 0.980, 0.967 |
| `prototype_5y` | 1.006 | 1.006, 1.030, 1.093, 0.981, 0.885, 1.208, 1.033, 0.919, 0.834 |

The profile of `heat_wave` showed 7,126 calls from `Sparse._valued_end` to the
network on four closed-form segments. Each raw setting held its value. Checking
that fact with the existing classifier reduced the count to four.
The work count measures the avoided evaluations. It cannot establish how much of the
wall-time difference they caused.

**With the proof, before sharing the state read.** All 63 pairs gave identical records.
Five models passed. Neither miss received more samples.

| Model | Median | All nine paired ratios in order |
| --- | ---: | --- |
| `heat_wave` | 0.983 | 1.045, 1.000, 0.786, 1.056, 0.983, 0.915, 0.915, 0.962, 1.102 |
| `washington_dc` | **1.056** | 1.105, 1.051, 1.056, 1.176, 1.003, 1.274, 0.997, 1.108, 0.893 |
| `juneau` | 0.999 | 0.999, 1.004, 1.116, 0.979, 1.257, 0.916, 1.175, 0.928, 0.903 |
| `cyber_wartime` | 0.970 | 0.991, 0.904, 0.970, 0.862, 1.097, 0.881, 1.071, 0.961, 1.041 |
| `prototype_0.5y` | **1.096** | 1.261, 1.329, 1.082, 0.949, 1.202, 0.969, 1.133, 1.004, 1.096 |
| `prototype_1y` | 0.981 | 0.916, 0.981, 0.991, 1.072, 0.925, 0.957, 1.004, 1.215, 0.970 |
| `prototype_5y` | 1.005 | 1.079, 1.304, 0.957, 0.973, 1.042, 1.005, 1.203, 0.832, 0.882 |

The full regular run of the first build found a duplicate evaluation of the state at
1 h. The setting watch now shares the read of that state with the moment. The original
one-read test in `test_step_reads.py` passes unchanged. The branch includes both corrections
in the commit that introduced the watch.

**Final engine at `f7bc026b`.** All seven models passed. All 63 pairs gave identical
records. The measurements vary between runs. The one-read correction alone does not
explain the difference between campaigns.

| Model | Median | All nine paired ratios in order |
| --- | ---: | --- |
| `heat_wave` | 1.044 | 1.005, 1.124, 0.911, 0.946, 0.956, 1.092, 1.193, 1.065, 1.044 |
| `washington_dc` | 1.023 | 0.970, 0.914, 0.896, 1.032, 1.023, 1.083, 1.064, 1.012, 1.072 |
| `juneau` | 0.961 | 0.914, 0.973, 0.913, 0.993, 0.896, 1.042, 0.965, 0.961, 0.823 |
| `cyber_wartime` | 0.985 | 0.980, 0.810, 1.014, 0.838, 0.985, 1.141, 1.057, 1.204, 0.921 |
| `prototype_0.5y` | 0.963 | 1.039, 0.879, 0.799, 0.812, 0.996, 0.875, 0.995, 1.044, 0.963 |
| `prototype_1y` | 0.954 | 1.019, 0.878, 0.791, 0.854, 0.968, 1.063, 0.954, 0.951, 1.070 |
| `prototype_5y` | 0.997 | 1.167, 0.897, 0.978, 1.017, 0.928, 1.045, 0.982, 0.997, 1.036 |

### Verification of the final engine

On `f7bc026b` all 28 quick cases, the same 28 with fast-path verification, all 19 audit
cases and all seven large models matched both `a7fa7a6a` and `94995361` exactly.
The comparisons use the records and checkpoints from `tools.verify`. Separate regressions
cover the changed outputs described above. The reference interpreter did not change.

| Test tier | Passed | Skipped | Expected failures | Failures |
| --- | ---: | ---: | ---: | ---: |
| Regular, including architecture and the catalogue | 20,757 | 6 | 3 | 0 |
| Deep | 116,014 | 61 | 1 | 0 |

The 95 diagram tests also passed in isolation. All 63 committed summaries matched a
fresh render. The publisher verified 298 samples from the declared spreads. Three
stored runs gave identical records when calculated again.

### Allocation and failure records after `e1e8410e`

These examples use the default band of 10⁻⁹ L/h for the settings shown. Times are in
hours and rates in L/h. The expected stop times allow the crossing tolerance.

**A flow that reads another flow.** In `test_followed_failure.py` a meter's request or
capacity is `(t − c)² − 10⁻⁶`. Another direct flow reads its rate plus 1. The meter first
leaves its band at `c − √(10⁻⁶ − 10⁻⁹)`. The record and the failure message now give
0.811345500125 h for `c = 0.812345`. The record used to end at 0 h. For `c = 5.812345`
it ends at 5.811345500125 h, even with a checkpoint at 3 h where the old record ended.
At `c − 0.002` the two rates remain readable as 0.000003 and 1.000003 L/h.

**A switch after a breach.** In `test_setting_dips.py` the incoming arm of
`abs(t − 2.9) − 0.1` and the capacity `2.8 − t` until 2.9 h both leave the band at
`2.8 + 10⁻⁹` h. With the request, the run used to stop at the switch at 2.9 h, and with the
capacity it used to go on to its horizon. With depth 10⁻⁶ the
direct capacity instead breaches at `2.9 − 10⁻⁶ + 10⁻⁹ = 2.899999001` h.

The same tests pin the limit of this check. A stock fills from zero at 1 L/h. A closed
drain asks for `(water − 0.0812345)² − 10⁻⁶` with water in litres. The default step cap
and a cap of 0.1 h both miss the dip and reach 0.12 h. A cap of 0.001 h samples inside
the dip at 0.081 h and locates the breach at `0.0812345 − √(10⁻⁶ − 10⁻⁹)` ≈ 0.080235 h.
The extra checks at turns of a clock polynomial do not apply to a polynomial in a level.

**A meter in a stock field.** In `test_direct_rate_reads.py` the automatic choice, Family
and Lines used zero for the meter while allocating the feed. Over three one-hour intervals,
requests of 1, 2 and 8 with capacity 3 give meter rates of 1, 2 and 3. Adding 2 gives
feed rates of 3, 4 and 5. The stock now reaches 3, 7 and 12 L, up from 2, 4 and 6 L.
With a relay that adds 1 to the first meter rate and a capacity that adds another 2,
the feed delivers `min(8, 1 + 1 + 2) = 4` L/h, up from 2 L/h.

In the [amplified meter example](#completing-change-51) the feed at 0.5 h now reads
`2 + 10⁹ × 0 = 2` L/h. A cubic across the bend could give about 2.0000174 L/h.
At the capacity the feed reads `2 + 10⁹ × 10⁻¹⁰ = 2.1` L/h. The amount over the hour
still equals `2 + 0.1 × (4/9 + 1/36)` ≈ 2.04722222 L.

**The first allocation.** In `test_first_allocation.py` a drain asking for −1 L/h
breaches the band at 0 h. Sparse and Component could accept it at a zero horizon or
let a stage replace it with 1 L/h. It now stops before that stage. No actual rate is
available, including the independent meter that Sparse could show at 2 L/h. If the
first allocation succeeded at 2 and 3 L/h and a stage then requests 4 and −1 L/h,
the record keeps the new requests and the two earlier rates. Sparse could show 4 and 3.

**A directed leg.** In `test_rate_method_parity.py` two legs run from `SOURCE` to
`SINK`. One asks for 2 L/h. With the other asking for −1 L/h, forced Sparse used to
give full service and report `1 × (−1) = −1` L/h on that leg. This changed earlier,
in `ed882ff6`. Sparse stops with `bad_setting` at 0 h, as Lines already did.

At −9 × 10⁻¹⁰ L/h the request stays in band. The leg now delivers
`1 × max(−9 × 10⁻¹⁰, 0) = 0` and its partner still delivers 2 L/h. The amplified feed
gets 2 L/h, up from `2 − 0.9 = 1.1`. The reference interpreter now accepts the request
through −10⁻⁹ L/h and rejects −1.1 × 10⁻⁹ L/h. On a one-hour ramp between ±9 × 10⁻¹⁰
in either direction, the positive half adds a triangle. The stock reaches
`2 + 0.5 × 0.5 × 0.9 = 2.225` L, up from 2 L when the two halves cancelled.

### Method interfaces and work after the corrections

The comparison for the redesign starts at `1a0bade2`, after the behavior changes above.
The three main fixes are `bb0dd757` (the readable prefix), `469528bd` (held allocations)
and `bc68e3b3` (the first breach before a switch). The reference change in `cd16422a`
uses its own exact fractions. The engine change in `27c206be` applies the floor to a leg
after selecting the branch that supplies its request.

| Build | Engine lines | Statement starts | Branches | Functions | Package lines |
| --- | ---: | ---: | ---: | ---: | ---: |
| Development `a7fa7a6a` | 42,262 | 23,219 | 7,334 | 2,340 | 86,700 |
| Before this pass `e1e8410e` | 42,199 | 23,194 | 7,282 | 2,380 | 86,786 |
| Corrected `1a0bade2` | 42,300 | 23,249 | 7,301 | 2,387 | 86,887 |
| Redesigned `0f22215e` | 42,157 | 23,207 | 7,272 | 2,392 | 86,744 |
| After merging Sparse probe storage `da4de206` | 42,149 | 23,204 | 7,272 | 2,392 | 86,736 |

From the corrected baseline to the final build, the redesign removes 151 engine lines,
45 statement starts and 29 branches, and adds five functions on balance. The complete
pass removes 50 engine lines relative to `e1e8410e` and 113 relative to development.
The code is still about the same size. Physical lines count every Python source line.
Statement starts count distinct lines per file excluding string statements. Branches
count conditionals, loops, comprehensions, try blocks and match statements in the syntax tree.

| Responsibility | Before | After |
| --- | --- | --- |
| Missing operands in a lazy read | Separate retry and cycle handling in Run and Columns | `Dependencies.evaluate` |
| Register, construct and start an instance | Three sites for each operation | One ordered pass in `Ways.build` |
| Name a numeric allocation | Five implementations of `answers_at` | One in `Way`, with totals in `Ways.publish` |
| Open an accepted rate history | Writes within the individual solvers | `Way.anchor` |
| Decide which entries to publish and record at a moment | Four separate flags | One schedule per method bound by `Ways._enrol` |
| Share declared solver work | MovingDeclared inherited the held trajectory | Both methods share only `_DeclaredSolver` and use their own trajectory |
| Advance a numerical step | Two callers of `loop.accept_step` | `MovingTransfers._advance` |
| Refine the last valid bracket | Separate searches for sign, fit, direct and fallback failures | `loop._prefix` with the placement rule of each caller |

**Work counts.** These use the timing models with the store off, counting method calls
in separate runs from the speed tests. On `heat_wave`, Sparse constructed 12,235
`_Evaluation` objects on development, 13,492 before this pass and 12,312 on each of
the corrected and redesigned builds. The 6,384 calls to `_asked` can reuse a single
evaluation for all negative columns in one probe. The setting watch took 113 samples,
up from 101 to cover incoming arms at contacts. All builds took 270 accepted-step
calls and 3,114 calls to `Run.share`. On `prototype_1y`, the corresponding evaluation
counts were 2,123, 2,127 and then 2,131 on each subsequent build. The watch went from
four samples to eight. All builds took 84 step calls and 1,148 calls to `Run.share`.

### Verification of the allocation and method changes

All three regressions failed on their respective parents. The full engine tier ran for
each correction with the store off. There were five skips and three expected failures
in each run.

| Correction | Regression cases failing before the change | Engine tests passing after it |
| --- | ---: | ---: |
| A follower retains its history | 12 | 17,583 |
| Held fields see the allocated rate | 8 | 17,595 |
| A breach before a switch ends the step | 9 | 17,606 |

The first run used the engine in `bb0dd757` before its test began comparing error kinds
and numeric timestamps independently of the wording. The next two ran on `469528bd`
and `bc68e3b3`.

The engines at `0f22215e` and `da4de206` both matched development (`a7fa7a6a`), the engine
of `e1e8410e` and the corrected baseline (`1a0bade2`) on every exact comparison. That covers 28 quick
cases, the same 28 with fast-path verification, 19 audit cases and seven timing models.
The comparison includes the records, readings and checkpoints apart from the build
version. The examples above cover changes outside these sets. All 63 committed summaries
matched a fresh render, 298 samples were checked and three stored runs replayed exactly.

Both test tiers ran on `da4de206`, including all catalogue scenarios.

| Test tier | Passed | Skipped | Expected failures | Failures |
| --- | ---: | ---: | ---: | ---: |
| Regular, including architecture | 20,906 | 6 | 3 | 0 |
| Deep | 116,014 | 61 | 1 | 0 |

An earlier run on `9de4e4fe` during other checks exceeded the five-second wall time
limit for the El Dorado drawing. Both the isolated test and a complete rerun passed
on that same commit with the original limit.

### Timing the method changes

Both campaigns used `tools.bench.paired` with development (`a7fa7a6a`) as the base.
Each ran alone on one CPU core with the store off, Python 3.12.14 and one thread
for linear algebra. Each used nine pairs per model, fixed before the run, with the
order of the builds alternating. The limit is a median candidate/base ratio of 1.05
on each model. In both campaigns all 63 pairs completed with identical record digests.

**First campaign at `9de4e4fe`.** The one-year prototype missed the limit.

| Model | Median | All nine paired ratios in order |
| --- | ---: | --- |
| `heat_wave` | 0.958 | 1.118, 0.985, 0.879, 1.000, 0.925, 0.942, 0.958, 0.934, 1.011 |
| `washington_dc` | 1.011 | 1.011, 1.228, 1.056, 1.014, 0.877, 0.903, 0.953, 1.253, 0.931 |
| `juneau` | 0.968 | 0.920, 1.024, 0.974, 0.968, 0.926, 1.041, 1.089, 0.954, 0.961 |
| `cyber_wartime` | 1.048 | 0.804, 1.048, 0.999, 1.114, 1.204, 1.062, 0.932, 1.056, 0.983 |
| `prototype_0.5y` | 0.917 | 0.866, 0.917, 0.982, 0.999, 1.093, 0.895, 0.949, 0.902, 0.903 |
| `prototype_1y` | 1.062 | 1.084, 0.998, 1.062, 1.077, 1.095, 1.010, 1.119, 0.900, 1.050 |
| `prototype_5y` | 0.947 | 1.180, 0.871, 0.968, 0.849, 1.101, 0.924, 0.954, 0.817, 0.947 |

Each Sparse probe stored its computed values in a separate dictionary that pointed
back to the probe for comparison scales. That reference cycle kept even a successful
probe's state alive until cyclic collection. `test_evaluation_cost.py` checks that the
state can be released as soon as the probe goes out of scope. It failed on `9de4e4fe`.
In `da4de206` the probe itself supplies the mapping, eliminating the back reference
and one object per probe. The test passes. The change preserves the order of reads
and the treatment of failures in untaken branches.

**Second campaign at `da4de206`.** All seven models passed. At 1.049 the one-year
prototype has very little margin. The samples vary enough that the change in timing
alone cannot establish the size of the effect of releasing the probes earlier.

| Model | Median | All nine paired ratios in order |
| --- | ---: | --- |
| `heat_wave` | 0.916 | 0.759, 1.103, 0.977, 0.896, 0.916, 0.868, 0.860, 0.981, 1.099 |
| `washington_dc` | 1.024 | 1.069, 0.904, 1.100, 1.024, 1.109, 0.855, 1.044, 0.974, 0.922 |
| `juneau` | 0.934 | 0.951, 0.932, 0.894, 0.934, 0.974, 1.026, 0.977, 0.878, 0.844 |
| `cyber_wartime` | 1.014 | 1.304, 0.853, 1.014, 1.077, 1.247, 0.950, 0.783, 0.924, 1.219 |
| `prototype_0.5y` | 0.955 | 0.948, 0.921, 0.955, 1.086, 0.954, 0.973, 1.127, 0.927, 1.032 |
| `prototype_1y` | 1.049 | 1.122, 0.970, 0.960, 1.046, 1.049, 1.096, 1.078, 1.083, 0.991 |
| `prototype_5y` | 0.971 | 0.943, 0.933, 0.922, 1.002, 1.012, 1.100, 0.867, 1.013, 0.971 |

### Time to try another assumption

On `4767d6ff` the examples took under a second each from a fresh process to the first
result. After compilation, a single run took milliseconds. A study of 1,000 samples
took from seconds to over a minute. These timings are for one core with the run store off.

| Example | First result, including startup and compilation | Median of 21 runs after compilation | 1,000 samples on one worker |
| --- | ---: | ---: | ---: |
| Piano tuners | 0.785 s | 1.9 ms | 3.65 s |
| Incident response, standard | 0.987 s | 13.3 ms | No random draw |
| Reservoir | 0.920 s | 61.9 ms | 72.05 s |

The command was `python -B -m tools.bench --example --repeats 21 --samples 1000 --jobs 1`
pinned to one core. Each first result is a single measurement. The repeated runs time
the engine alone. The study includes the central run.

A separate check varied `tuners.staff` from one to ten, ten times, on the same compiled
model after one warmup. Making the edit with `edits_for`, configuring and running the
model, then reading four values at 0, 4,380 and 8,760 h took a median of 3.1 ms.
All 100 runs agreed within 10⁻⁸ tunings with
`min(5000, staff × annual rate per tuner × hours / 8760)`. Completed and outstanding
tunings summed to 5,000 at each reading. At the median rate, three tuners complete
2,923.54 tunings in the year and six complete all 5,000.

Larger models take longer to explore. In the second paired campaign above, the median
of the nine engine times ranged from 0.507 s for `cyber_wartime` to 18.370 s for
`washington_dc`. The one-year prototype took 2.355 s. These times exclude compilation
and reporting.

## Four general methods: the final checks

The plan of 2026-12-23 ([the ledger](../progress.md#four-general-methods-2026-12-23)) goes from `51c59c1` to
the engine of `ee049e9`; the commits after it change documents only. The engine goes from 42,149 to 40,357
lines, and `tests/architecture` from 12,028 to 1,043.

**Tests on `ee049e9`.** The engine, architecture and audit tests: 13,099 passed, 5 skipped, 3 expected
failures. The rest of the regular suite, with the catalogue: 5,893 passed, 3 skipped. The deep tests: 112,012
passed, 61 skipped, 1 expected failure.

**Time of the large models.** `tools.bench.paired`, nine pairs of each model in alternating order, alone on
the machine, one thread, Python 3.13.18. A restart of the machine cut the campaign after 22 samples, and it
went on from them.

| Model | Before | After | Median ratio | The ratios in order |
| --- | ---: | ---: | ---: | --- |
| `heat_wave` | 7.52 s | 6.87 s | 0.916 | 0.961, 1.053, 0.900, 0.822, 0.977, 0.916, 0.944, 0.822, 0.731 |
| `washington_dc` | 15.64 s | 14.01 s | 0.897 | 0.725, 0.875, 0.907, 0.930, 0.822, 0.911, 0.950, 0.884, 0.897 |
| `juneau` | 2.56 s | 1.87 s | 0.742 | 0.673, 0.732, 0.742, 0.730, 0.743, 0.869, 0.759, 0.724, 0.761 |
| `cyber_wartime` | 0.50 s | 0.43 s | 0.840 | 1.037, 0.856, 0.840, 0.840, 0.859, 0.659, 0.835, 0.739, 1.075 |
| `prototype_0.5y` | 1.37 s | 1.35 s | 0.988 | 0.968, 0.981, 1.187, 1.146, 0.916, 1.057, 0.983, 1.080, 0.988 |
| `prototype_1y` | 1.96 s | 1.93 s | 0.987 | 1.001, 1.284, 0.987, 0.944, 0.780, 0.853, 1.349, 0.936, 1.003 |
| `prototype_5y` | 7.26 s | 7.43 s | 1.000 | 1.058, 0.966, 1.067, 1.000, 0.919, 0.896, 0.943, 1.137, 1.161 |

The tool passes no case whose records differ, so it passes the three prototypes alone. The records of the
other four differ as the row S1 of the ledger says: by 8.3e-9 of a value at most.

**Instructions of a run**, without the load, by `valgrind --tool=cachegrind`. They do not depend on what else
the machine does.

| Model | Before | After | Ratio |
| --- | ---: | ---: | ---: |
| `juneau` | 13,603 M | 10,635 M | 0.782 |
| `heat_wave` | 40,297 M | 37,487 M | 0.930 |
| `prototype_1y` | 13,130 M | 13,072 M | 0.996 |
| `washington_dc` | 96,144 M | 88,427 M | 0.920 |
| `cyber_wartime` | 2,606 M | 2,106 M | 0.808 |

The last two were counted on an earlier form of the last package, G3, which gives the same records.

**Synthetic models** (`tools/bench/families.py` at `ee049e9`), instructions of a warm run:

| Model | Before | After | Ratio |
| --- | ---: | ---: | ---: |
| `events`, 10 | 65.4 M | 74.8 M | 1.144 |
| `events`, 40 | 218.4 M | 258.7 M | 1.184 |
| `formulas`, 10 | 2,770 M | 2,698 M | 0.974 |
| `instances`, 10 | 9,809 M | 9,481 M | 0.967 |
| `priority`, 40 | 9,581 M | 9,120 M | 0.952 |

Each ring of `events` makes one set of one stock and one flow again. Lines makes such a set in about 0.25 ms
more than the deleted method Family did (S2). In nine pairs each, the times of these small models moved by
half or more from pair to pair, so they show no difference of this size.

**Threads.** At `51c59c1` a run of `compartments` with 120 tanks gave other bits with four threads of the linear
algebra than with one, by the exponential of its matrix. At `ee049e9` the bits are the same, and with 250 tanks
too.

## The speed by kind of work

The speed gate (`python -m tools.bench.gate`,
[verification.md](../engine/verification.md#the-speed-gate-by-kind-of-work)) measures the CPU time of
each kind of work at a small and a large size. The sizes are in `FAMILIES` of
`tools/bench/families.py`. The large size takes about 4 s to 34 s on the engine of commit `e078c98`.

**The baseline**, taken on 2026-12-26 with three repeats, one process at a time and one thread: the median CPU
seconds of the engine at `79a1759`, and of the trial core of the same commit
([engine-core](../scoping/engine-core/README.md#the-trial)). The trial is not an engine for use: it has
[known wrong answers](../scoping/engine-core/round_2/README.md).

| Kind | Sizes | Engine | Trial core |
| --- | --- | ---: | ---: |
| `smooth` | 50, 500 | 0.57, 5.26 | 0.03, 0.26 |
| `stiff` | 10, 60 | 2.14, 3.81 | 0.43, 0.79 |
| `compartments` | 20, 100 | 0.80, 3.54 | 0.14, 0.27 |
| `formulas` | 10, 150 | 0.47, 2.26 | 0.05, 0.18 |
| `dense` | 5, 24 | 0.50, 8.69 | 0.10, 2.43 |
| `coupled` | 5, 25 | 1.06, 4.58 | 0.06, 0.39 |
| `independent` | 2, 10 | 1.65, 11.04 | 0.10, 0.46 |
| `conditions` | 3, 15 | 1.48, 8.56 | 0.10, 0.54 |
| `members` | 100, 400 | 0.66, 7.62 | 0.05, 0.21 |
| `events` | 50, 300 | 0.77, 7.26 | 0.11, 0.61 |
| `occurrences` | 100, 500 | 0.41, 8.69 | 0.03, 0.14 |
| `structure` | 20, 300 | 0.43, 8.58 | 0.11, 1.98 |
| `network` | 150, 1000 | 0.44, 2.98 | 0.09, 0.53 |
| `sharing` | 10, 100 | 0.66, 6.67 | 0.08, 0.84 |
| `held_routes` | 5, 8 | 0.46, 6.53 | 0.01, 0.02 |
| `moving_routes` | 10, 60 | 1.25, 7.04 | 0.16, 1.11 |
| `buffers` | 120, 600 | 0.31, 2.47 | 0.07, 0.41 |
| `time_table` | 20, 150 | 1.10, 12.77 | 0.20, 1.50 |
| `clock` | 4, 80 | 0.38, 4.26 | 0.02, 0.28 |
| `quiet` | 2000, 30000 | 1.04, 7.49 | 0.02, 0.10 |
| `rest` | 400, 3000 | 0.35, 2.71 | 0.03, 0.03 |
| `held_solver` | 10, 300, 3000 | 0.05, 0.66, 11.05 | 0.04, 0.46, 7.21 |
| `moving_solver` | 10, 60 | 2.77, 14.07 | 0.09, 0.21 |
| `short_runs` | 4, 60 | 0.53, 8.45 | 0.08, 1.10 |
| `reading` | 200, 2000 | 0.45, 4.41 | 0.41, 4.44 |

The geometric mean of the ratios is 0.092. The trial passes the limit of the growth in 23 of the 25 kinds:
`held_solver` grows with the power 1.20 and `held_routes` with 1.23, where the limit is 1.15.

| Large model | Engine | Trial core |
| --- | ---: | ---: |
| `heat_wave` | 5.15 | 0.96 |
| `washington_dc` | 12.33 | stops at 0 h |
| `juneau` | 1.66 | stops at 0 h |
| `cyber_wartime` | 0.36 | 0.07 |
| `prototype_0.5y` | 1.16 | 0.34 |
| `prototype_1y` | 1.65 | 0.54 |
| `prototype_5y` | 6.15 | 1.92 |

The two stops are one fault of the trial (h4.1).

**What did not finish on that engine.** These sizes were tried on 2026-12-24, on a machine with other
work, so the times are rough:

| Program | Result |
| --- | --- |
| `members`, 2,000 members | Over 200 s. 500 members take about 30 s: the time grows with the square of the number |
| `moving_solver`, 300 places | Over 200 s for 0.1 h. 60 places take about 23 s |
| A ring of routes that move, with limits at its stocks | 10 stocks take over 50 s, so the family `moving_routes` has only the capacities of its routes |
| A ring of routes that hold, with limits at its stocks | 10 stocks take over 50 s. The exact search of rule E doubles with each route |
| `held_solver` with a level at each place and a rate of each route from two levels | The run stops with `solve_failed` at 300 places or more in some networks, although rates of zero satisfy each constraint. The family has no levels |
