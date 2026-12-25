# The rulings of the owner

This page states each ruling of the owner of napkin as it applies today. Code comments cite a
ruling by its number, for example `docs/design/decisions.md, change 15` or `D5`. The numbers stay
as the owner gave them. A ruling that a later change replaced keeps its number and its entry, and
the entry says what replaced it.

| Numbers | Source | Date |
| --- | --- | --- |
| D0 to D17 | The rulings of gate G0 (`scratch/rewrite/g0-decisions.md` at commit `af5428b`) | 2026-11-18 |
| Changes 1 to 29 | "Changes after G0" in `scratch/rewrite/PLAN.md` at commit `af5428b` | 2026-11-18 to 2026-11-21 |
| Changes 30 to 35 | The decisions of the last round of the owner | after 2026-11-21 |
| Changes 36 to 43 | The rulings of the owner on the decisions that [the audit of December 2026](../audit/README.md#8-decisions-that-the-owner-must-take) asked for | 2026-12-03 |
| Change 44 | Package S1 of [the repair of the engine](../progress.md): merge 3 of the audit | 2026-12-04 |
| Change 45 | Package S2 of [the repair of the engine](../progress.md): merge 5 of the audit | 2026-12-04 |
| Change 46 | The ruling of the owner on a question of package W18 of [the repair of the engine](../progress.md) | 2026-12-10 |
| Change 47 | The ruling of the owner on a question of package W23 of [the repair of the engine](../progress.md) | 2026-12-16 |
| Change 48 | The ruling of the owner on a question of package W31 of [the repair of the engine](../progress.md) | 2026-12-17 |
| Change 49 | The ruling of the owner on a question of package W37 of [the repair of the engine](../progress.md) | 2026-12-17 |
| Change 50 | The ruling of the owner on a question of package W38 of [the repair of the engine](../progress.md) | 2026-12-17 |
| Change 51 | The owner's decision on negative settings of a direct flow from `SOURCE` to `SINK` | 2026-12-19 |
| Change 52 | The ruling of the owner on a question of [the new engine core](../progress.md#a-new-engine-core-2026-12-24) | 2026-12-24 |
| Change 53 | The ruling of the owner on a question of [the new engine core](../progress.md#a-new-engine-core-2026-12-24) | 2026-12-25 |

Each change from 36 through 50 names the package of work that applies it, in
[the repair of the engine](../progress.md). Until that package merges, the code follows the earlier
rule.

An identifier such as `R-A5-05` names a ruling of a prototype. [spec/rulings.md](spec/rulings.md)
defines each identifier that the code and this page cite. It is a copy of
`scratch/rewrite/rulings.md` at commit `af5428b`. The `FINDINGS.md` file of each prototype in
[the archive](README.md#archive) gives more. The words in **bold** type have the meanings
that [the terms](../language/README.md#terms) give. [docs/language/changes.md](../language/changes.md)
gives what replaced each word of the old language.

## The rulings of gate G0

### D0

**The selection order of a solver, and its cost.**

A declared **solver** selects its answer in one order, at every model size:

1. It applies the domains, the **capacities**, the balance of each **stock** and each declared
   hard constraint.
2. It optimizes the written objectives in their written order. It keeps each optimum that it
   reaches.
3. It applies the inherited service preferences and the preferences of the endpoints: fair sharing in
   each priority tier.
4. It selects the flow rates nearest their **requests**.
5. It selects the other unknowns nearest their declared references.

The fair-sharing step and the final distance step have budgets. If a step cannot give an answer
within its budget and its tolerances, the **run** stops with a diagnostic that names the step. The
engine never gives a different allocation in place of the answer, because a change of who is served
would change the model.

The measurements behind this ruling are in [measurements.md](measurements.md#the-solver). They show
specific capabilities and costs. They do not show that each network of 30,000 places finishes in a
given time.

**Later changes.** [Change 4](#change-4) counts each budget in deterministic work, not in seconds.
[Change 10](#change-10) makes "never a different allocation" a rule of defensibility.
[Change 18](#change-18) adds three speedups that change no answer. [Change 19](#change-19) limits a
solver to the rates that it names in `solve_for`.

### D1

**Chance is an ordinary value. The actor choice is removed.**

- A model branches on an ordinary value. For a random outcome, write
  `switch categorical(FIXED: 0.7, FAILED: 0.3).draw():`. There is no separate `chance(...)`.
- In the mode `sampled`, each draw that the run executes samples. In the mode `median`, a numeric
  distribution gives its median. A categorical distribution gives its most likely eligible outcome,
  and the first declared of them on a tie.
- The default run of a model is a `median` run.
- A read of a distribution uses no draw. A branch that the run does not take uses no draw.
- Eligibility and probability are independent. Eligibility is an ordinary guard.

At G0, this ruling also made an actor choice a second source of a value for a branch, and gave
`sees` to human playback.

**Later changes.** [Change 15](#change-15) removed the actor half of this ruling: the actor choice,
`sees` and the controllers. A caller who wants a different value stops the run at a **breakpoint**
and changes the value with an **edit**. [Change 1](#change-1) replaced the prototype translations
that used a separate `chance(...)`.

### D2

**An override of an input follows the declared type.**

- An override of an **input** has the type of the input, and it is in the admitted range of the
  input. A duration input takes a duration.
- A number that overrides an input skips the default draw of the input. For example,
  `input repair_time: h = uniform(1 h, 3 h).draw() in [1 h, 12 h]` admits an override of 5 h, and
  keeps its default distribution for a run with no override.
- To make the distribution itself configurable, declare a distribution-valued input. Override it
  with a compatible distribution, and call `.draw()` where the model needs the number.

**Later changes.** [Change 8](#change-8) states this ruling again for the build.

### D3

**Moving rates are valid at any model size.**

A rate formula can read a quantity that changes between **moments**. The language has no size
limit for this. A large model can take longer, or stop with an explicit failure of time, memory or
accuracy. Its size never changes its equations, and never freezes a moving rate. The limit of about
150 stocks in a prototype was a measurement of one implementation, not a rule of the language.

**Later changes.** [Change 3](#change-3) gives such a set the Sparse **method**.

### D4

**The language has no `none`.**

- There is no `none` value. The parser refuses `none` by name. If a model cannot estimate a value,
  leave the declaration out, and give the reason in the documentation or the evidence.
- An empty reduction has its ordinary meaning: `sum` is zero in its unit, `count` is zero, `any` is
  false and `all` is true. A read of `min` or `max` of an empty collection fails.
- A report can show that a **reading** is unavailable, with its reason. That reason is not a value
  of the model.

**Later changes.** [Change 1](#change-1) replaced the prototype translations that used `none`.
[Change 43](#change-43) amends the refusal of `none` by name.

### D5

**Stages commit in a fixed order.**

- At one time, the **stages** that are due in one round commit one after the other. The stage of the
  **occurrence** that started first goes first. Occurrences that started together go in the order
  of their `.start` statements.
- A later stage sees the direct writes of an earlier stage. A value starts at 20 g. A stage sets it
  to 8 g, and a later stage adds 4 g. The result is 12 g.
- After the stages of a round, the engine shares the flows again. It solves each affected solver
  once, in dependency order, and publishes the results of each solve together. Then it reads the
  **triggers**. New consequences can make a further round at the same time.

At G0, this ruling also made a read of a solver result an error when its inputs changed before the
solver settled again.

**Later changes.** [Change 25](#change-25) extended that error to the rate of every flow.
[Change 26](#change-26) extended it to the changes that a moment makes by itself.
[Change 27](#change-27) replaced the error of D5, of change 25 and of change 26. Each reader now
gets the rates and the results of the last new share.

### D6

**The limits of a runaway run are configurable.**

| Limit | Default | What it counts |
| --- | --- | --- |
| `max_occurrences` | 1,000,000 | The starts of one event in a run |
| `max_active` | 100,000 | The occurrences of one event that are active at one time |
| `max_rounds` | 1,000 | The rounds at one time |

A **configuration** can change each limit (`Limits`, `napkin/program/config.py`). When a run reaches
a limit, it stops with a diagnostic. The diagnostic names the limit and the event. For
`max_active`, it also names the oldest occurrence and the step at which that occurrence waits. For
`max_rounds`, it names the events that started at that time.

### D7

**A finished occurrence does not change.**

- A finished occurrence keeps its identity, its parameters, its locals and the final results of its
  formulas. A formula that read 14 at the finish reads 14 later.
- If a formula cannot give a value at the finish, the occurrence keeps the reason and finishes
  normally. A report shows the reason as `Unavailable`. A read of that frozen value in the model
  fails with the kept reason.
- A later event cannot change what a finished occurrence holds.

**Later changes.** [Change 24](#change-24) (b) makes an actual write to a finished occurrence an
error. [Change 29](#change-29) adds a conservation allowance for the computed transfers at a stock
of a finished occurrence.

### D8

**A range can have one side, and `scale` replaces `size`.**

- Either bound of a range can be empty: `in [0,]` has no upper bound, and `in [, 10 L]` has no
  lower bound. A finite end is in the range.
- A quantity with no range has no bound. A stock that must not go below zero writes its lower bound.
- The numerical hint `size` has the new name `scale`. A **scale** helps the numerical calculation. It
  is not a physical bound.

**Later changes.** [Change 29](#change-29) makes the scale of a quantity the floor of its
**comparison band**. [Change 33](#change-33) states the only things that a scale can change.

### D9

**The caller owns comparisons and publication.**

- One start of the engine gives one record, from one configuration, one mode and, in the mode
  `sampled`, one seed.
- **Named runs** can stay in the model (`runs:`).
- To compare two runs, the wrapper of a **package** starts the engine two times and compares the two
  records. The language has no `versus`.
- The repository requires no publisher, no comparison manifest, no featured pair and no shared
  convention for reports.
- To give two policies the same weather, the wrapper gives the same draws of the weather to both
  runs. Equal seeds alone do not keep later draws aligned after the two runs take different
  branches.

At G0, a run also had one set of controller choices.

**Later changes.** [Change 5](#change-5) and [change 13](#change-13) decide the place of the
publisher. [Change 11](#change-11) states what "the same run" means. [Change 15](#change-15)
removed the controller choices. [Change 28](#change-28) gives the rule of reuse of the run store.

### D10

**A caller can report any named value.**

- The caller selects the paths and the times. The language has no `output`, no output flags, no
  `cumulative` markers and no `report:` block.
- A live total is an ordinary formula, for example
  `unserved_volume = formula(sum(Utility.instances.unserved))`.
- Labels, descriptions, evidence and the texts of status cases stay with the model. A status display
  has a text for each case, because two cases can share one rating and need different texts.
- A reporting lag is a transformation that the caller selects. It is valid only for a value that a
  proof says never falls.
- The measurement clauses `distinct`, `unestimated`, `level` and `signed` are removed. Evidence,
  documentation, ranges and the proofs of the compiler do their work.

**Later changes.** [Change 7](#change-7) states this ruling again for the build.
[Change 12](#change-12) removed `delayed`: a delayed observation is an event that waits and then
writes. [Change 19](#change-19) adds a `title` for a member. [Change 22](#change-22) makes a lag
window before 0 h unavailable.

### D11

**A stage can have `if` and `else`.**

A stage can do several actions, and it can do one of them only under a condition. `after D when C:`
still puts a guard on the whole stage. An ordinary Boolean branch does not need a `switch` of two
cases.

**Later changes.** [Change 19](#change-19) lets a case of a `switch` be empty.

### D12

**Units use ordinary multiplication and division.**

- `48 h/2` and `48 h / 2` both equal `24 h`. There is no unit `h/2`.
- Write a compound unit with `*` and `/`. For example, `(3 person) * (2 year)` gives
  `6 person * year`.
- The compiler derives the dimension of each product and quotient, and checks it.
- An old product with a hyphen (`person-years`) becomes `person * year`.

### D13

**Pass a quantity for an amount, and an entity for access to its values.**

- An event parameter `amount: L` receives a number. If the caller passes the 8 L of a tank, a
  withdrawal from the parameter does not debit the tank.
- An event that must withdraw from one tank takes a typed tank **entity** as its parameter, and uses
  its `.water`.
- There is no `stock` type and no `ref` keyword. A value becomes a stock by its use.

**Later changes.** [Change 14](#change-14) applies "by use" to tallies and to the ends of a
**route**. [Change 31](#change-31) states which values are stocks.

### D14

**The initializers of an event run in written order.**

- The plain initializers of the locals of an event, and of the flow that an occurrence declares,
  run in written order. A plain `request = left / (2 h)` needs `left` above it.
- A `formula(left / (2 h))` can refer to a later declaration, because the engine calculates it when
  it reads it.
- The setup of the model keeps its dependency order: a value is initialized after the values that
  it reads, whatever the order of the file.

### D15

**A request is soft, and a capacity is hard.**

- A request is a service preference. An objective of a higher rank can make an allocation above the
  request useful, within each hard constraint.
- If a consumer cannot physically accept more than it asks for, set its capacity to its request
  too. When the request changes, use a live formula for the capacity. A plain assignment keeps only
  the number at the start.
- Each example keeps the requested rate, the permitted rate (the capacity) and the **actual rate**
  apart.

### D16

**Retire the old machinery, and keep the useful proofs.**

- The old second pass over the rules and the pickles of whole runs are removed. The **record**
  holds the histories and the traces.
- A model writes the old numeric checks of `Partition` as ordinary assertions.
- The old comparison tool kept only the checks of names, values and traces that a migration needs.
  The migration is complete, and the tool is removed: `tools/verify.py` compares two builds.
- The compiler keeps a conservative account of what can happen under a configuration, including
  conclusions from the finite transitions of events and enum states. "This event cannot fire with
  the plant closed" and "this event could fire, and did not fire in this run" answer different
  questions. A trace gives only the second.
- The proof information is for callers and evidence displays. To prune work by a proof is a
  separate optimization, with a value that a measurement can show.

**Later changes.** [Change 6](#change-6) keeps the analysis of what can start
(`napkin/program/reach.py`).

### D17

**The correction of the water example.**

`unserved_rate` can fall to zero when service returns. `unserved_volume` accumulates the unmet rate,
and keeps the loss that occurred. If service returns at hour 5, the volume at hour 6 still includes
the water that the run did not deliver through hour 5. This corrects one example. Another model can
define an instantaneous shortfall when that is its meaning.

## Flows, solvers and events at G0

The decision record of G0 also gives these rules without numbers. Later changes cite them.

- **A rule goes on the value that has the information for it.** A flow sees its source and its sink
  and gives its `actual_rate`. The source gains `outflow`, and the sink gains `inflow`. The capacity
  of a pipe is on the pipe. The shared outlet limit of a tank is on the `outflow` of the tank.
  `SOURCE` supplies a resource from outside the model, and `SINK` absorbs it.
- **Each endpoint shares locally by default.** 1 L/h reaches a junction. Two pipes each request 1 L/h.
  One serves A, and the other feeds a second junction with equal requests from B and C. A gets
  1/2 L/h, B gets 1/4 L/h and C gets 1/4 L/h. Equal service to all three needs a solver of the
  provider ([change 2](#change-2), [change 19](#change-19)).
- **One owner makes a coordinated decision.** A `solver` has `inputs`, `solve_for`, `constraints`
  and an optional `objective`. When two solvers would compete for one hard limit, one solver owns
  the joint decision.
- **The example with two bottlenecks.** Three consumers each request 6 W, with `a + b <= 4 W` and
  `b + c <= 5 W`. Fair sharing at equal priority gives `(2, 2, 3) W`. With `minimize(sum(unmet))`
  first, the answer is `(4, 0, 5) W`. A later fairness preference cannot undo an earlier objective.
- **Three forms of flow.** A directed flow has one actual rate. A route has one signed actual rate
  and two **legs**, which `priority(...)` names. A flow with several legs serves all legs at one
  `served_fraction`. Legs that request 4 L/h and 8 Wh/h at half service deliver 2 L/h and 4 Wh/h. A
  junction held at `[0, 0]` balances its inflow and its outflow at each instant. Both ends of a route
  must supply and receive, so `SOURCE` and `SINK` cannot be the end of a route. G0 also refused a
  tally there; [change 14](#change-14) removed that rule.
- **The ends of a flow show the present, and occurrences keep the history.** A flow of an occurrence
  joins the collections of its ends at the start, and leaves them at the finish. After the finish,
  it keeps its ends and its last request and capacity, and its actual rate reads zero.
- **One collection type for all members.** Instances, rows of a table, flows and occurrences share
  `where`, `by(field)`, projections and `.at(x)`.
- **A stage can write to a live occurrence.** `readonly` forbids a direct assignment, `+=` and `-=`
  included. A flow or a `move` can still transfer material into or out of a `readonly` stock.
- **A trigger fires when its condition first becomes true.** A tank starts at 11 L and drains at
  1 L/h. It reaches `water <= 10 L` at hour 1. If the engine cannot certify the first crossing, it
  stops the run by name. [Change 20](#change-20) extends this rule to a value that turns.
- **A human prompt pauses one atomic stage.** [Change 15](#change-15) removed this rule with the
  player machinery.

## Changes after G0

### Change 1

**The spec is the proposal of G0.** The prototypes and the reference interpreter used spellings that
G0 replaced: a separate `chance(...)`, `none`, a report block, `size` and `^` in units. The build made
their translations again in the language of G0 ([D1](#d1), [D4](#d4), [D8](#d8), [D10](#d10),
[D12](#d12)).

### Change 2

**Each endpoint shares locally.** Each endpoint shares among its own flows by its own allocation.
Fair sharing across several endpoints happens only inside a declared solver. The solve library
(`napkin/engine/solve/`) serves only the declared solvers. Local sharing also holds where junctions
at `[0, 0]` or full or empty stocks make several rates depend on one another
(`napkin/engine/timeline/network.py`). [docs/language/flows-and-solvers.md](../language/flows-and-solvers.md)
gives the rules of local allocation.

Amended by [change 36](#change-36) and [change 44](#change-44) (which rule E supersedes for local sharing).

### Change 3

**Moving rates at any size ([D3](#d3)).** A large connected set whose rates read moving values runs
on the Sparse method (`napkin/engine/timeline/sparse.py`). A prototype moved 60,000 stocks to 48 h in
32 s while no stock rested at a bound. To hold the rates between moments is an optimization for a
set in which nothing moves (the Lines and Family methods). The engine refuses nothing for its size.

### Change 4

**A budget counts work, not seconds ([D0](#d0)).** A budget counts deterministic work, so a run that
succeeds on one machine succeeds on another.

| Budget | Default | What it counts |
| --- | --- | --- |
| `fair_programs` | 1,000 | The linear programs of one fair-sharing step, over all its tiers |
| `newton_steps` | 500 | The Newton steps of each distance stage |
| `qp_iterations` | 100,000 | The iterations of the exact QP fallback of a distance stage |

The defaults are in `Budgets`, `napkin/program/config.py`.

### Change 5

**The repository requires no publisher ([D9](#d9)).** [Change 13](#change-13) gives the place of
`tools/publish`.

### Change 6

**The analysis of what can start is kept ([D16](#d16)).** `napkin/program/reach.py` gives which
events can start, and which values each named state can take, under a configuration. Each
conclusion has its reason. It is proof information, and nothing prunes a run by it. The analysis
came from `napkin/model/lower/starts.py` at commit `81b367b`.

### Change 7

**Reports ([D10](#d10)).** A model has no `output` and no report block. The caller selects the paths
and the times. A lag needs the proof that the value never falls.

### Change 8

**Inputs ([D2](#d2)).** An override follows the declared type. A distribution-valued input exists.

### Change 9

**Worktrees.** This rule was for the work of the rewrite: each track of stage B1 worked in the main
checkout, in its own new folders. It has no effect on the code.

### Change 10

**The priorities: defensibility, then speed, then precision.** The owner, 2026-11-19. A choice
between algorithms, tolerances and budgets follows this order.

- **Defensibility.** Each number comes from a stated rule and its evidence. The same run gives the
  same result again. A run that cannot answer stops with a named failure, and never gives a
  different answer without a word. The rule "never a different allocation" of [D0](#d0) is a rule
  of defensibility.
- **Speed.** People explore a model, run it again, sample it and change its assumptions. A run of
  20 minutes is not used.
- **Precision.** Inputs are uncertain by tens of percent, so 1e-7 against 1e-10 means nothing. The
  tolerances of the solve library and of the integration can be looser. These stay exact:
  - conservation: the books of each stock balance;
  - equal treatment: two equal claims get equal shares;
  - bounds and proofs: a stock stays in its range, and a value that a proof says never falls does
    not fall;
  - discrete outcomes: where a small difference changes a trigger, a branch or who is served, the
    engine does not calculate more precisely. It finds the near-tie and reports it, for example
    "this trigger fired within tolerance of its threshold".

Amended by [change 37](#change-37).

### Change 11

**Reproducibility.** The owner, 2026-11-19. This states what "one run" of [D9](#d9) gives again.

- The same run is deterministic: the same code, configuration, seed and thread settings on one
  machine give the same record.
- Each other case agrees within the stated tolerances, not bit for bit: a sample alone or in a
  batch, another solver, another platform.
- A threshold at the edge of a tolerance can fire differently across those cases.
- A test of the same run tests identity. A test across those cases compares within the
  tolerances.
- The run store does not put the thread settings in the key of a run (`napkin/store.py`).

This replaced the bitwise requirements of prototype A3, of the solve library and of `R-A4b-05`. An
exact sum at an endpoint stays as a way to be deterministic.

### Change 12

**The language has no `delayed`.** The owner, 2026-11-19. `delayed(x, D)` is removed. The parser
refuses it by name. A delayed observation is an event that waits (`after D:`) and then writes.
`elapsed` and the reporting lag of the caller ([D10](#d10)) stay.

Amended by [change 43](#change-43).

### Change 13

**The publisher is an optional tool.** The owner, 2026-11-19. `tools/publish` stays in the
repository as an optional tool. The migration of the catalogue (stage M) ported it to the new
record, and made its committed outputs again. No drift check is required ([D9](#d9), [change 5](#change-5)).

### Change 14

**A tally is known by its use.** The owner, 2026-11-19. A tally is a stock that nothing drains. It
has no mark. A stock at the end of a route is a stock by its use. Thus, only `SOURCE` and `SINK` are
refused at the end of a route. This revises the G0 rule that also refused a tally there
([G0](#flows-solvers-and-events-at-g0)). See also [D13](#d13) and [change 31](#change-31).

### Change 15

**Breakpoints, checkpoints and edits replace the player machinery.** The owner, 2026-11-19.

- The compiler gives a versioned program that a fresh process loads and runs without the parser
  (`napkin/program/artifact.py`). Its side table maps each location where a run can stop to its
  event, stage, statement and place in the source. It maps each value to its name, its label and
  its evidence.
- A caller sets a breakpoint at a location of the program: an event, an occurrence, a stage or a
  statement. The engine stops there and gives a **checkpoint**: why and where it stopped, which
  entity and occurrence, and what runs next. A fresh process can load the checkpoint, show it,
  apply edits and resume (`napkin/program/checkpoint.py`, `napkin/engine/timeline/checkpoints.py`).
- The edit is the action. There is no answer channel. `choose(...)`, `sees`, the controllers of
  actors and picks are removed from the language, the program, the engine and the reference. This
  revises the actor half of [D1](#d1) and the controller choices of a run in [D9](#d9). It also
  revises the G0 rule "A human prompt pauses one atomic stage" and `R-A5-14`. Eligibility is an
  ordinary guard. `readonly` applies only to the assignments of the model.
- **Resume.** Use the same platform, compiled program, engine version, numerical settings and seed.
  A run that resumes without an edit makes the same decisions in the same order, and its values
  agree within the limits in [Reproducibility](../language/numerics.md#reproducibility). The draws
  stay the same. The tests compare an uninterrupted run with two resumed runs. One continues in the
  same process. The other loads a saved checkpoint in a fresh process.
- **Edits.** An edit changes a live stored value. Types and bounds hold, and the engine calculates
  the derived rates again. A finished occurrence stays frozen. The record holds an edit of a stock
  as an external transfer. An edit that breaks a proof that a value never falls withdraws that
  proof for the edited run. The trace holds each edit: its time, its breakpoint, its target, and the
  old and the new value. Two stops in one stage do not lose the first edit and do not apply it two
  times.
- **Acceptance.** The pump dispatch case runs with no stop. It also stops before its branch. A
  fresh process loads the saved checkpoint and resumes with no edit, with the same values, draws and
  events. It also resumes with `order` changed from `WAIT` to `SEND`. The send branch then runs one
  time, the first draw stays in the history, and the edit explains the difference.
- `napkin play` and `napkin.Session` (`napkin/session.py`) are clients of these checkpoints.
  [docs/language/events.md](../language/events.md) gives breakpoints, checkpoints and edits as a
  model author uses them.

Amended by [change 39](#change-39).

### Change 16

**Evidence.** The owner, 2026-11-19. The compiler warns about each part without evidence, of the
kinds for which the compiler before the rewrite refused a model (`napkin/model/support.py`). A model
under exploration still runs. `tools.check` and the publisher refuse a package with such a warning.
A number, a Boolean or a distribution that an option or a `change` sets needs evidence. Its absence
is an error (`R-A5-05`). [docs/language/evidence.md](../language/evidence.md) gives the rule as a model
author sees it.

### Change 17

**The session of the rewrite stopped at gate G2.** The owner, 2026-11-19. The migration of the
catalogue (stage M) came after G2, in a later session. This rule has no effect on the code. The
compiler before the rewrite is at commit `8488047`.

### Change 18

**Speedups that change no answer.** The owner, 2026-11-19. Three speedups of the selection order of
[D0](#d0) give the same answers up to roundoff:

1. A stock held at `[0, 0]` is one equality row.
2. The exact distance step uses the LDL' factorization of `qdldl`.
3. Fair sharing solves independent parts together.

What trades precision or robustness for speed is deferred, with its plan, to
[docs/scoping/solver-speed.md](../scoping/solver-speed.md):

- a looser tolerance of fair sharing
- a path by an interior-point algorithm
- the precision profiles `default` and `fast`.

### Change 19

**The audit after G2.** The owner, 2026-11-19.

- **The scope of a solver.** A solver decides only the rates that it names in `solve_for`. A flow
  that it does not name keeps the local sharing of its endpoints. The solver sees that flow only through
  the limits of the flow, so that the books still balance. To decide who is served, the provider
  names those rates. In the two junctions of G0, a solver that names only the upstream feed leaves
  1/2, 1/4 and 1/4. This reverses the rule of stage S5 that put such a flow in the calculation of
  the solver. It also limits the selection order of [D0](#d0) to the rates that the solver names.
- **An empty case.** A case of a `switch` can be empty, with or without a text ([D11](#d11)).
- **Titles.** An entity, a **template** and an **instance** that the model writes out can have a
  `title`. The title is a label outside the identity of the program: no hash covers it. Reports and
  playback show it, beside the labels that [D10](#d10) keeps with the model.
- **Roles.** The model refuses the `role` of an event by name, and says where it goes: the wrapper of
  the package. [Change 23](#change-23) extends this to every part.
- **Timescales.** `timescales` is removed. The parser refuses it by name. The engine selects its own
  steps, and a run that needs finer steps sets `max_step` in its configuration.
- **Cycles.** The compiler checks cycles on the actual links of the instances. The links are fixed
  when the model compiles (`R-A1-30`). The compiler reports a real cycle as its chain.
- **Bugs.** Each bug that the audit found has its failing example as a test. The migration checker
  (`scratch/rewrite/a5/check.py` at commit `af5428b`) runs the old and the new model to the
  horizon. It fails on a difference that the `changed.md` file of the package does not list.

Amended by [change 43](#change-43).

### Change 20

**A trigger on a value that turns.** The owner, 2026-11-19. This extends the G0 rule that a trigger
fires when its condition first becomes true ([G0](#flows-solvers-and-events-at-g0)). The engine
certifies a continuous condition step by step when its value can rise and fall between moments. An example is the
`water >= level` of a reservoir that a storm fills and that a spill drains. In each integration step:

1. Far from the boundary, one comparison of the distance with the largest possible movement in the
   step clears the step.
2. Near the boundary, a step in which the rate of the value keeps one sign is certain from its ends.
   The engine finds a crossing by bracketed root search on the dense output of the integrator.
3. Where the value can turn near the boundary, the engine divides the step into halves. It reads the
   same output, with no new integration and no new rates. It continues until each part is certain or
   shorter than the time tolerance.

A value that comes within tolerance of the boundary and does not cross it is a near-tie
([change 10](#change-10)). A condition that the engine still cannot certify stops the run by name.
The engine never polls at fixed times.

### Change 21

**Fix causes, not cases.** The owner, 2026-11-19. A second audit of commit `0f78c65` found that 7 of
the 12 cases that passed had a close variant that failed. Each fix goes to the module that owns its
cause. Each fix has a test of its rule: a property test or a metamorphic test that does not depend
on the reference. [docs/engine/owners.md](../engine/owners.md) names the owner of each decision.

### Change 22

**A lag before the run.** The owner, 2026-11-19. A reporting lag shows a value as a report gives it
some hours later. A lag window that starts before 0 h has no history to read. The report gives
`Unavailable` there, with the reason, and fills in nothing (`napkin/engine/reports.py`). Before this
change, the report gave the value at 0 h, and the engine before the rewrite gave 0 ([D10](#d10)).

### Change 23

**No part of a model has a role.** The owner, 2026-11-19. An entity, a template and an event have no
`role`. The model refuses `role` by name, and says where it goes. The wrapper says who plays a part,
in `roles.toml`, which the publisher and the interface read. For the pictures, `style.toml` has a
`[role]` table beside its `[icon]`, for example `operator = ["pump", "Utility"]`. `napkin draw` takes
from it the icon of each card that `[icon]` does not name. It also takes from it the words "who
acts" and the group of the card ([change 19](#change-19)).

Amended by [change 43](#change-43).

### Change 24

**Three answers during the readiness fixes.** The owner, 2026-11-20.

- (a) [Change 28](#change-28) replaces the rule for a shorter request from a stored record.
- (b) **A finished occurrence is frozen.** The error is an actual write to it. An actual write is an
  assignment to its value, or a `move` of an amount that is not zero. It can also be a flow that
  carries a rate that is not zero into or out of its stock. A connected flow at a zero rate writes
  nothing, and the run continues ([D7](#d7)). [Change 29](#change-29) adds the allowance for
  computed transfers.
- (c) `napkin new` writes two files: `model.scn` and `style.toml`. The `[role]` of `style.toml`
  gives the picture of the starter its icon.

### Change 25

**A stale rate is an error, for every flow.** The owner, 2026-11-20. [Change 27](#change-27) replaced
this rule. Change 25 made a stage stop the run by name in one case. In that case, an earlier stage
of the same round changed what the rate of a flow depends on. The stage then read that rate before
the engine shared the flows again. It extended the read error of [D5](#d5) from the results of a
solver to local sharing.

### Change 26

**What a moment changes by itself.** The main session of the rewrite, 2026-11-20, from the answer of
the owner to change 25. [Change 27](#change-27) replaced this rule. Change 26 extended change 25, and
so the read error of [D5](#d5), to each change that no stage made and that the next share takes:

- a stock at its bound
- a keyed read by the time at its key time
- a branch on the time or on a stored value whose condition changes at the time of the moment.

### Change 27

**Rates and results read as the round began.** The owner, 2026-11-20. This replaces the read errors
of [change 25](#change-25), [change 26](#change-26) and [D5](#d5).

- Each reader gets the rates and the solver results of the last new share, also through a formula.
- Only the first round at a new time reads the incoming rate at that time.
- Writes, moves, allocations, edits, starts, finishes, bounds, switches and keyed steps reach the
  rates at the new share after the stages. A flow that joined reads zero until then. A flow that
  left keeps its share until then.
- Ordinary writes stay sequential, as D5 says.
- A firing reads the new share before it. A stage after `after 0 h:` reads the new share of the
  round before it, at the same time.
- Example: in the clinic and garden case, the stage gets 4 L/h, and the next round gets 2.4 L/h.
  The record gives 2.4 L/h from 2 h.
- The setup has no rate or result to give, and a read of one stops the setup by name.
- A delay that needs a result uses the new share. A delay that a condition reaches waits for the
  next new share.

**The amendment of the owner, 2026-11-21.** A contact of a stock joins a nearby moment only when
both distances qualify:

1. Its located time is within the crossing tolerance (in hours) of the moment.
2. At the time of the moment, the stock is within its own comparison band of the threshold or the
   bound.

Otherwise the engine processes the contact as its own moment, at its located time. An earlier
contact runs before the scheduled stages. A later contact stays pending across those stages if
their writes keep it. A run that ends before that contact ends at its horizon. An empty event, a
selection of what to record, or a checkpoint and resume must give the same decision. For a stock
that a comparison reads against another moving operand, each directly watched stock and the whole
expression must qualify. A reported rate can supply a threshold, but a read of it gives the
comparison no claim on the stock under it. A stage with its own schedule still reads its authored
guard at that time. A firing with the default reset needs a false condition before it can fire again.

Example: a request of 1 L/h and a cap of `(2 − t/h) L/h` bring the stock to 1 L at 1 h. Its
threshold of 1.000000005 L is 5 × 10⁻⁹ L away at the scheduled stage, outside its comparison band.
The engine keeps the stage at 1 h and processes the contact later, at its own located time. A
shorter run can end at 1 h. The engine adds no transfer at 1 h.

### Change 28

**The run store reuses an identical request.** The owner, 2026-11-20.

- The run store keeps each horizon, selection of recorded values and budget of pieces under its own
  key.
- The order of the selected keys can differ: the result gives them in the order of the caller.
- An identical request that reached its budget of pieces gives the same stored failure.
- A different request runs again, also a shorter horizon or a smaller selection.
- The program, the inputs and the seed stay in the identity of a run. The numerical settings, the
  processor, the engine and the log of edits also stay in it (`napkin/store.py`).

This replaces (a) of [change 24](#change-24). It applies "one record for one run" of [D9](#d9) to the
run store.

### Change 29

**Comparisons and crossings.** The owner, 2026-11-20, with amendments to 2026-11-21. The engine and
the reference interpreter apply the same rules. [docs/language/numerics.md](../language/numerics.md)
gives them as a model author sees them.

- Two numeric operands compare equal within `max(rtol, atol_factor) × max(scale, |a|, |b|)`. A
  quantity gives its declared scale ([D8](#d8)), or the size of one declared unit. The defaults are
  `rtol = 1e-9` and `atol_factor = 1e-10` (`Numerics`, `napkin/program/config.py`).
- A literal written by the author is exact (the ruling of language 0.2.3). It adds zero to the floor
  of the band, whatever its unit. This also applies to an expression of literals only, and to a
  formula that names one. The relative term of the band still applies.
- A literal threshold uses the scale of the compared quantity on either side. A formula keeps its
  comparison scale apart from its result unit. An explicit result scale wins. A literal offset
  keeps the scale.
- A sum or a difference adds the signed contributions of each quantity through its aliases, and
  takes the largest absolute contribution among independent quantities. A literal factor scales the
  contribution by its value in canonical units.
- Products, quotients, powers and square roots transform the floor in the units of the result. An
  absolute value and a dimensionless function of one argument keep the floor of the input. `min`,
  `max` and `clip` take the largest floor. A conditional takes the scale of its selected side. A
  keyed read takes the scale of its selected member. A frozen formula keeps its floor from its
  finish. Two independently compared quantities use the larger floor.
- An interval is reversed only when its lower end exceeds its upper end by more than their band.
  Two hard bounds that are inverted within the band admit one point: their midpoint.
- Authored evidence stays exact.
- For a crossing of a stock, the clock applies the time tolerance in hours. It also applies the
  comparison band of the stock in its unit. It applies both before it groups the contact
  ([change 27](#change-27)).
- A stage that writes a move of an amount that is not zero writes. The computed transfers at a
  frozen stock accumulate in each direction from its finish, against the conservation allowance of
  that stock ([D7](#d7), [change 24](#change-24)).

**The ruling on physical balances, placement and status, 2026-11-21.** This principle replaces the
separate rulings for residuals at bounds, thresholds and frozen lots.

1. **The books always balance.** Each accepted transfer posts equally at both ends. The balance of a
   stock changes only through posted transfers. A read, a group of events or the location of a
   crossing cannot move material.
2. **Exact placement is a preference.** The test of time and value of change 27 comes first. Then,
   when the flows can put a stock exactly on a bound or a threshold, the engine posts the signed
   correction. The correction goes to the legs that move the stock toward that value, in proportion
   to their rates just before the contact. If no leg moved toward the value, the legs keep the
   amounts that they carried. A connected placement applies as one. A correction can break a hard
   equation, a frozen allowance, a capacity or the limit of another stock. In that case, the engine
   keeps the amounts that the trajectories gave.
3. **The band decides the status.** This holds for comparisons, triggers and sharing. A stock within
   its own comparison band of a bound or a threshold counts as on it. The residual in its books does
   not change this. A stock on a bound leaves it only when the net flow away from it is more than a
   limit. The limit is 10⁻¹² times the sum of its incoming and outgoing traffic. Each method refines
   a decision that is numerically uncertain. When it still cannot decide, it holds and records a
   near-tie. Example: an inlet fixed at 1 L/h and an outlet fixed at 0.999999999999 L/h post 2 L and
   1.999999999998 L over two hours. The stock, empty at the start, holds the difference of
   0.000000000002 L, and stays on its bound while its balance is within its band.
4. **A failure needs a material breach.** The run fails only when it breaks a hard rule by more
   than the band of that rule. A placement can exceed a frozen allowance while the stock stays
   within its band. In that case, the engine skips the placement, keeps the accepted part and
   continues. A stock outside its target band at a nearby scheduled time keeps its located contact.
   The engine checks each affected stock and each shared allowance or cap before it posts a
   connected group of corrections.
5. **Report each tie in a fixed order.** The record keeps each affected stock, leg, direction and
   target.

The engine groups the violations of a frozen allowance at the first moment of failure within the
crossing tolerance. It lists each contributing leg by the name of its stock, outflow before inflow,
then in the order of declaration. The text names the first five and counts the rest. JSON and Python
keep the full ordered list, and the tests compare it with the independent interpreter.

Amended by [change 37](#change-37), [change 40](#change-40) and [change 47](#change-47) (rule 3: a
stock that a step still moves toward a bound, or a value that a step still moves toward the threshold
of a switch in a rate, meets it at its root).

### Change 30

**Entity and flow numbers start at 0.** The owner. The natural key of an instance is its creation
number in its template, from 0. The natural key of a flow is its creation number, from 0
(`Plan.number`, `napkin/engine/timeline/plan.py`). The reference interpreter (`tests/reference/`)
changed to match. The number of an occurrence also counts from 0: `tank.receive#0` is the first
start of `receive` on `tank`.

### Change 31

**An assignment to a stock is exact.** The owner.

- A stock is each value that is an end of a flow or of a `move` anywhere in the program. This
  includes the slots of occurrences that have not started. The engine fixes the set of stocks when
  it plans the program (`_stock_targets`, `napkin/engine/timeline/plan.py`).
- `=`, `+=` and `-=` on a stock calculate on the exact balance of the stock, the same as `move`.
- A value that only assignments change stays an ordinary value. It has no exact balance.
- An assignment that misses a bound of the stock by less than the tolerance of the stock puts the
  stock on the bound. An assignment that misses it by more stops the run
  (`napkin/engine/timeline/moment.py`).

This applies "a stock by its use" of [D13](#d13) and [change 14](#change-14).

Amended by [change 37](#change-37).

### Change 32

**A move moves exactly what it writes.** The owner.

- A `move` debits and credits exactly the amount that it writes. If the result is outside the range
  of either stock, the move fails, and it moves nothing.
- A move whose amount is the source stock itself, directly or through a live formula, moves the full
  balance of that stock.
- The engine no longer sweeps a leftover smaller than the tolerance into a move.

This applies rule 1 of the ruling on physical balances in [change 29](#change-29).

### Change 33

**What a scale can change.** The owner. A declared `scale` can change only these:

- the outcome of a comparison inside the comparison band;
- the accuracy of the integration;
- the choice among answers of a solver that are equally optimal for the unknowns that are not
  flows.

A change of the units of display changes nothing. This limits [D8](#d8) and
[change 29](#change-29).

### Change 34

**The engine evaluates only where the mathematics needs it.** The owner, 2026-11-30. This applies
the order of [change 10](#change-10): a run of 20 minutes is not used, and 1e-7 against 1e-10 means
nothing. A method books and records what its integrator computed, and it reads no rate again to
draw a history.

- **One piece of each value for each step of the sparse integrator** (`record.collocated`). A
  stock's piece is the step's dense cubic. A flow's piece is the cubic through what local sharing
  gave at the step's start and at its three collocation nodes; over the whole step it moves exactly
  what the step's books hold, because the three-node rule is exact to degree four. A flow whose
  start is further from the quadratic through its nodes than the nodes are from one another jumped
  at the start, as a flow does that begins to ask there: its piece is that quadratic, the rate that
  the step integrated, and it opens at what holds just after.
- **The history of a flow has the precision of the integration,** not a separate fit to 1e-10.
  Between the nodes a piece can miss a rate by the step's interpolation error: near a kink of local
  sharing inside a step, a rate slightly below zero, or a small rate off by a few percent of
  itself, while the amount that it moves stays within the books' tolerance.
- **A rate that fails only between the nodes is not seen.** The books never read it there either.
  The fit of the record used to sample there and stop the run, by the chance of where its samples
  fell. A set with no stores has no solver, so it still reads what the network gives on the
  interval.

The trace of a run is unchanged: each decision, each time and each near-tie is the same as before
this change. Only the histories of the sparse integrator's values change, within the tolerances of
the integration.

- **Local sharing has its closed form for flows with legs.** Groups in supply order (R-A3-09) hold a
  flow with legs through its one leg in a group, as a directed flow is held. The general solver
  (`selection.select`) is left to the parts that really couple: a flow with legs in two groups, or
  in a group and supplying an empty stock, and a route. A task of a pull line between two
  queues, one of them empty, no longer calls the solver at each evaluation. The closed form gives
  the selection order's answer up to roundoff ([change 18](#change-18)). The solver's answer is
  known only to `selection.FEASIBLE` of its size, so a near-tie that this inaccuracy alone made can
  disappear from a trace.

### Change 35

**Local sharing gives HiGHS each program in the units of its own terms, and a claim below HiGHS's
precision gets what the others leave.** The owner, 2026-12-01: the design, its two refinements (the
unit of a rate is raised to what its rows can ask of it, and a row's bound is not one of its terms),
and the threshold of 10⁻⁹ below. This applies [change 10](#change-10) and [change 18](#change-18).

HiGHS refuses a program with a coefficient of 10¹⁵ or more, and linprog reports it as a program with
no answer. It drops a coefficient of 10⁻⁹ or less without a word, and it holds each row only to an
absolute tolerance. The programs of local sharing used to read every rate in units of the part's
largest request, and every row over that size. So a small claim beside large flows came near either
end: a half-life outflow that asked 4·10⁻²⁰ L/h from a store of dust had a coefficient of 5·10²¹, and
the run stopped as if the hard rows had no answer; one that asked about 10⁻¹² of its store got a
noise from HiGHS, or no answer; and a flow with legs that paid 10⁵ an hour and took a rare item at
10⁻⁴ an hour had a term of 5·10⁻¹⁰ in the item's row, which HiGHS dropped, and it was served in full
where it could have three quarters.

The rule (`napkin/engine/timeline/selection.py`):

- A program reads each unknown in its own unit (`_units`): a rate's target, raised to what the hard
  rows that it meets can ask it to carry (the least of their largest terms at the targets), within
  its bounds; a served fraction's one. A full store asks its outflow to carry what its inflows claim,
  whatever the outflow's own request. With none of these, its bound, else the size of the part.
- Each hard row is over its largest term, so a coefficient is its term's share of its row. A bound is
  not a term: a capacity of 10¹² beside flows of 10 does not shrink them. Each claim is in served
  fractions, `a·x / request`.
- A claim whose request is 10⁻⁹ or less of the largest term that it meets (`highs.SMALLEST`, of the
  terms of its rows at their targets, or of its own row) is no claim of fair sharing or of a
  preferred route, and its unknowns keep their targets in the last rank: it gets what the others
  leave, within 10⁻⁹ of what it meets. Each other claim is known to the roundoff of what it meets
  (32 ε of those terms) over its request, and to 10⁻⁹ at least. So no coefficient of a claim reaches
  10⁹.
- A program with a coefficient that HiGHS refuses, or one that it drops while the term is more than
  the roundoff of its row (32 ε of its largest term), stops the run by name (`_check`). A term within
  that roundoff is nothing that a float tells from zero.

This replaces the units of the part (`network.Instant._general`) and the scaling of a row whose terms
were all small (`_row_units`). The answers are the same up to roundoff wherever the programs had one.

**Why 10⁻⁹ and not the roundoff.** With the line at the roundoff (32 ε), a claim between about
10⁻¹⁴ and 10⁻¹¹ of the terms that it meets had a coefficient between 10¹¹ and 10¹⁴, and HiGHS could
give no answer for it (its status "Unknown"): 9 of 161 requests of a half-life outflow beside an
empty shelf, and the cyber prototype's ×10 burns at 1.63 years. HiGHS reads a program only to its
own precision, and a served fraction below 10⁻⁹ of what the claim meets is below it, whatever the
units. So the line is HiGHS's smallest coefficient. The cost: a claim below it is not shared fairly
but gets what the others leave, an error of at most 10⁻⁹ of what it meets, the order of the engine's
tolerance on a row. A delivery of 10⁻¹³ L/h in a junction of 1 L/h gets nothing where its fair share
is 10⁻¹³ L/h (`tests/engine/test_published_answers.py`, which promised that share before).

**A known limit.** A flow with legs whose leg in a store is below that store's roundoff (say 10⁻²⁰ of
an oversubscribed store) is not limited by the store: it is served in full where the exact fraction
is less. The old programs did the same. The amount is below the roundoff of the store, so no reading
shows it, and the guard allows it.

Amended by [change 44](#change-44). Superseded by rule E ([change 36](#change-36)): since the second step
of E2 (2271a35), local sharing forms no linear program, and each share reaches the oracle's at every
scale (`tests/engine/test_program_units.py`).

### Change 36

**Rule E: each endpoint shares by its own allocation, and a flow gets the least offer of its
points.** The owner, 2026-12-03, on decision 1 of the audit. Package E2 applies it. Before that,
package E1 writes an exact reference of the rule and counts the answers that change.

- A point shares a limit among its own flows. A point is an endpoint with a capacity, a request
  on an endpoint, or a stock exactly on a bound. An empty stock shares what arrives, a full stock
  shares what leaves, and a junction at `[0, 0]` does both.
- Each point shares by its own allocation: `proportional()`, or the ranks of `priority(...)` with
  proportional shares inside a rank. After the tiers of its allocation, a point can give a flow more
  than its request ([D15](#d15)), but never more than a capacity.
- Each point offers a rate to each of its claims. A claim gets the least offer among its points. A
  flow with legs is one claim at one served fraction. A route is one signed claim.
- Points that depend on one another make a group, and the groups follow the order of dependence.
  The answer of a group is a joint fixed point: each claim gets the least offer of its points.

Examples from the audit:

- `slide.scn`: an empty queue receives 1 L/h. Its outflow shares the inflow capacity of a sink,
  2 L/h, with a rival. The queue offers its outflow 1 L/h, so the sink gives the rival the other
  1 L/h.
- `order_one_tank.scn` and `order_two_tanks.scn`: `f1` and `f2` share an outflow capacity of 1 L/h,
  and `f2` fills a full tank. The tank offers `f2` 1/6 of the 1 L/h that leaves it, beside a claim
  of 5 L/h. So `f2` gets 1/6 L/h and `f1` gets 5/6 L/h, with one full tank or with two.

The engine and the reference interpreter held rule T: one order of the claims for the whole coupled
part (`claim_order`, `napkin/engine/timeline/network.py`). Under rule T, `slide.scn` stops at 0 h,
and `order_two_tanks.scn` gives 1 L/h and 0 L/h. The patch of the sliding bound
(`docs/scoping/sliding-bound.patch`) holds rule T, so it does not merge.

**What it amends.** [Change 2](#change-2) says that each endpoint shares locally. Under rule T, a
stock two steps away changed the split at an endpoint. This change restores change 2, and adds the
rule for a flow that meets several points: the least offer.

**Why.** Rule E is the sentence "Each endpoint decides with the values that it reads" of
[flows-and-solvers.md](../language/flows-and-solvers.md#sharing-is-local). A distant stock no longer
changes a local split in a jump (sections 4.1, 4.4 and 7.6 of the audit). The flags of the bounds no
longer order the claims, so the test of a release (`settle`) becomes a test of a sign. The answers
change where a claim meets two points. Package E1 lists these cases in the catalogue and in the cases
of `tools/verify.py`.

**Rulings of the repair, 2026-12-04.** The owner sees them in the final report.

- **R1, the least raise.** "The pull of an empty stock and the push of a full stock: each raises the
  flows on the other side of the stock until the stock balances" means the least raise that balances
  it. The push raises the flows that take out only by what comes in beyond what they ask. The pull
  raises the flows that bring in only by what the flows that take out ask beyond what comes in. So at
  a stock on both bounds (a junction), at most one of the two is active: the side that asks less is
  raised to the other side. Example: 1 L/h comes into a junction. Of its two outflows, one asks for
  nothing and one asks for 3/2 L/h. The outflows ask more than what comes in, so the push raises
  nothing: they get 0 L/h and 1 L/h (seed 46 of `tests/engine/test_local_sharing.py`). Without R1,
  the push could raise the first outflow to any rate from 0 L/h to 1/4 L/h.
- **R2, the greatest state.** The spec says "a ring of stocks at their bounds can carry a rate around
  it: a flow that asks for it moves it", and "a flow carries the most that its requests, pulls and
  pushes ask". So where several states agree and one of them is the greatest, the engine uses it,
  with a note in the trace. In the greatest state, each flow carries at least as much as in every
  other state, and no flow changes its direction between the states. Only then does the rule of one
  class at each endpoint apply, and then `sharing_undetermined`. Example: a ring of an empty stock
  and two junctions can carry any rate from 0 to 1, and the engine uses 1 (seed 147 of
  `tests/engine/test_stale_rates.py`). A ring of two empty stocks with nothing else can carry any
  rate, so no state is the greatest, and the run stops.
- **R3, the limit of the exact search.** The engine finds every state of rule E of a set of rates
  that depend on one another by an exact search, in exact fractions of the floats of the set. A set
  without a route whose points and flows make no cycle has one state, which the sweeps of its points
  reach. The search of one set has a limit (`SHARING_SEARCH`, 5,000 steps, at most about a third of
  a second). A set that needs more steps takes the state that its sweeps reach, if each point
  agrees with that state within the comparison band. A note in the trace says that this state is not
  proven to be the only state or the greatest. If the sweeps reach no such state, the run stops with
  `sharing_undetermined`, and the message says that the set is too large for the search.
- **R4, the flows that a declared solver does not name.** Rule T goes from the declared solvers too.
  A flow that the solver does not name has the rate that rule E gives it when no solver names a flow
  of the set, at the bounds that the problem holds, and the problem holds that rate fixed. The
  `priority(...)` of the endpoints ranks only the flows that the solver names. A stock at its lower
  bound whose connections are all of flows that the solver names passes the ranks downstream. So
  where the first junction of [solver.md](../engine/solver.md#what-a-solver-decides) ranks A ahead of
  the onward pipe, A gets 1 L/h and B and C get nothing, as before. If the fixed rates leave the hard
  rows of the solver no answer, the run stops with `solve_failed`, and the message names the solver,
  those flows with their rates, and the rows that they meet.
- **R5, the claim of an endpoint, layer by layer** (2026-12-05). An endpoint with a request claims
  it in each layer of the flows that the solver names there and that can carry flow: in layer L,
  over its flows of layer L or an earlier one, with the flows that the solver does not name at their
  fixed rates. The last of these claims is the whole claim. Before, its one claim was in the first
  tier, so a flow ranked last took a share of it beside the flows ranked first. Example: seed 294 of
  `tests/engine/test_claim_order.py`. The junction s1 ranks f0 ahead of f1 in its outflow of
  1.5 L/h, and the inflow of s0, where f1 ends, asks 2 L/h: f0 gets 1.5 L/h and f1 nothing (the
  claim in the first tier gave each 0.75 L/h). The whole claim does not wait for the last layer of
  its flows either: a flow ranked last would then hold the claim back from the flows ranked first.
  In seed 279, the outflow of s0 ranks f2, f1 and f0 within 3 L/h, and f2 and f0 end at the inflow
  of s1, of 1.5 L/h, which asks 5 L/h and ranks f2 ahead of f0. f2 asks 1 L/h, f1 2 L/h, f0
  nothing. f2 and f1 get 1.5 L/h each. With the whole claim in the layer of f0, f2 would get 1 L/h
  and f1 2 L/h, and closing f0 would raise f2 to 1.5 L/h.
- **R6, one graph for the layers** (2026-12-05), an error of the engine. The layers of a declared
  solver come from one graph of the flows that it names: a rank puts a flow in a later layer than
  each flow ranked ahead of it, a junction of the solver's own (R4) puts each of its outflows in no
  earlier layer than each of its inflows, and the flows of a cycle that holds a rank share one layer
  (R-A2-12). The engine gave each outflow of such a junction the largest layer of its inflows after
  it counted the ranks, which broke the ranks among the outflows: in seeds 321 and 620 of
  `tests/engine/test_claim_order.py`, two outflows that the junction ranks took one layer.

### Change 37

**One float level for each stock.** The owner, 2026-12-03, on decision 2 of the audit. Package D2
applies it, and package D2c removes the exact ledger.

- The level of a stock is the float of its method: the state of Radau, a straight line, or the
  closed form of Component.
- An assignment stores a float. A `move` subtracts one float from its source and adds the same float
  to its destination.
- At a contact, the engine puts the level exactly on the bound or the threshold. The difference is
  the residue of the contact. The engine records it and checks it: a residue outside the comparison
  band stops the run with a named failure (`contact_residue`).
- The rate of change of a stock that is held on its bound is zero, so the stock reads its bound.
- The engine checks the residue of each step: the change of the level against the amounts of the
  legs. The record holds the total residue of each stock.
- The amounts of the legs are for the record only. They never make a level.
- The exact ledger goes. So do its reconciliation (`napkin/engine/timeline/stocks.py`), the decimal
  amounts and the quadrature of the legs (`napkin/engine/continuous/transfers.py`), and its hooks in
  the rate functions of four methods. One quadrature stays, for the amount that a curved rate carries
  through a finished occurrence after it retires (`certified_amount`, `Occurrences.carried`).

**What it amends.**

- [Change 10](#change-10): conservation holds to roundoff, and the engine checks it. The books of a
  stock no longer balance exactly.
- The ruling on physical balances in [change 29](#change-29). Rule 1 holds to roundoff: a contact
  moves the level by its residue, and the record holds the residue. Rule 2 goes: no correction on
  the legs puts a stock on a bound. Rules 3, 4 and 5 stay.
- [Change 31](#change-31): `=`, `+=` and `-=` on a stock calculate on its level. A stock has no exact
  balance. An assignment that misses a bound by no more than the band of a residue of the stock there
  puts it on the bound, as a move of the change that it writes does (`Moment.ranged`, the one test of
  an assignment and of the ends of a move): `x -= 5 L` and `move 5 L from x to y` test `x` alike.
- [Change 32](#change-32): a move whose result leaves an end outside its range by no more than the
  band of a residue of the stock at that bound puts the end on the bound, as an assignment does. The
  other end moves by exactly the amount. The difference is a residue of the end, which the engine
  records and checks. A move that leaves an end outside by more fails and moves nothing, and a
  leftover inside the range stays.
- The band of a residue, of a contact, of a write (an end of a move, an assignment) or of a step: the
  largest of the band of the stock at its target or over the step, the roundoff of the arithmetic
  that made the level or that the step compares, and what the level moves within the precision of the
  time of a contact or the legs of a step within the precision of its two times
  (`numerics.residue_band`). The roundoff is 32 units of the float epsilon times the
  traffic of the stock: what its flows carried since the engine last read it, its moves in the run so
  far, and the amount of the write. The traffic of a step is the size of its two levels and of the
  amounts of the legs from the start of the instance at both reads; after 1e8 L, such an amount comes
  in steps of 1.5e-8 L (the band of a step: 2026-12-05). The time of a contact is a float, located
  to within 4 units of the float epsilon times (1 h + the time): its residue may be the rate of the
  level times that. Float limits, no modeling tolerance.
- The times of a step (2026-12-05): the amount of a request on the clock reads the decimal of a time
  (`transfers.ClockLeg`), and the level reads the float. The decimal is within half a unit in the last
  place of the float (`numerics.time_precision`). A rate that holds or moves on a line over a step is
  at most twice its mean at either end. So the band of a step also covers twice the mean rate of its
  legs times that precision at each of its two times.
- A start value is a write with no traffic. A stored number that starts outside its range, at the
  start of the run or as a local at the start of its occurrence, starts on the bound within the band
  of the value there, and stops the run past it (`Run.start_ranged`). An input and a parameter are
  admitted within the comparison band and keep their value. A stock of an occurrence finishes empty
  within the band of a residue of the stock at zero, with its traffic (`Occurrences.complete`). The
  amount tolerance of a run (`atol_factor` times the scale of a stock) is the absolute tolerance of
  an integrator and the tolerance of the record, and no band.
- These rules follow rule 4 of change 29, which stays under this change: the run fails only when it
  breaks a hard rule by more than the band of that rule. They are the repair's reading of that rule,
  2026-12-04; the owner sees them in the final report.

**Why.** A stock had two levels: the exact balance of what its legs posted, and the float level of
its method. About 750 of the 1,025 lines of `stocks.py` only reconcile the two. Three defects of the
audit come from the two levels:

- A residue of 2 × 10⁻¹⁷ of the amount that moved stops a run (section 4.2).
- A stock that is held on its bound moves through it (section 3.7).
- A checkpoint of a catalogue model does not make its state again (section 3.5).

The exact ledger gave books that balance as an identity, but it gave no accuracy: each exact amount
was the exact image of a float. One level with a checked residue keeps the books defensible without
the reconciliation.

Amended by [change 46](#change-46).

### Change 38

**A switch with no side that holds: the state rests on the switch, at the average rate.** The owner,
2026-12-03, on decision 3 of the audit. Package C2 applies it, with the one locator of crossings of
package C1.

A switch is a comparison in a rate, for example `3 L/h if this.stock <= 10 L else 0 L/h`. Let g be
the left side of the comparison minus its right side. At the switch, σ− is the rate of change of g
with the rates of the lower side, where g is below zero. σ+ is the same with the rates of the upper
side.

- Where σ− > 0 > σ+, each side moves the state onto the switch. The state rests on the switch.
- At rest, each rate is α times its rate on the lower side plus 1 − α times its rate on the upper
  side. Here α = σ+ / (σ+ − σ−), so g stays at zero. This is the solution of Filippov.
- The trace records each rest, with α. The rest ends when one side no longer moves the state onto
  the switch.
- Where several switches rest at the same time, the engine calculates one α for each switch. If the
  answer is not unique, the run stops with a named failure (`sliding_undetermined`).

Example from the audit: `relay.scn` makes 3 L/h while its stock is at or below 10 L, and sells
2 L/h. The stock falls from 20 L and reaches 10 L at 5 h. There σ− = 1 L/h and σ+ = −2 L/h, so
α = 2/3. The stock rests at 10 L, and `make` runs at 2 L/h.

**What it amends.** This replaces the rule of [numerics.md](../language/numerics.md) "If no side
holds, the run stops: the rates chatter." Package C2 changes that page. No earlier ruling on this
page gives that rule.

**Why.** Some models have an answer at rest on a switch. Examples are a relay, a thermostat, and a
stock that approaches its goal through `max(0 L, …)` (sections 4.5 and 3.1 of the audit). The engine
could hold one side or the other, but no state between them, so these runs stopped. The solution of
Filippov is the standard solution of a differential equation with a discontinuous rate. The entry in
the trace tells the modeler that a rate is an average, and not one of the written branches.

### Change 39

**A run resumes from its saved state only.** The owner, 2026-12-03, on decision 4 of the audit.
Package Z1 applies it, with packages L1, L2 and X1.

- A checkpoint holds the whole state of the run. Each class of the engine declares its state. One
  serializer saves and loads each declared state.
- Nothing replays a run: not the plan, not a session, and not the reader of a record.
- The live run and the resumed run start the integrator again at the same points. So a run that
  resumes with no edit gives the record of the run that did not stop, bit for bit. A moment that
  leaves a set as it stands starts no solver of the set: the step that an earlier moment kept goes
  on to its end, where both runs start the next solver with the decision of that step unless a
  contact ends it there (`Sparse.stands`, `Sparse.step`, package M1b).
- `napkin play --from` loads a checkpoint and continues from it.

`tests/audit/test_repro_resume.py` checks the rule on a catalogue model and on a small model with a
set on the Sparse method.

**What it amends.** [Change 15](#change-15) asked a resumed run with no edit for the same decisions,
and for values within the limits of [reproducibility](../language/numerics.md#reproducibility). Now
the record is the same, bit for bit.

**Why.** Saved state resumes at once, and a replay runs the whole run again to the stop. The audit
found two faults of saved state, and this rule removes their causes:

- `napkin/engine/timeline/saved.py` listed the state of each class field by field, and it missed
  one field (section 3.5).
- The live run of Sparse kept its solver across windows, and the checkpoint kept only the last step
  (section 5.8).

### Change 40

**The compiler calculates the floor of each comparison band.** The owner, 2026-12-03, on decision 6
of the audit. Package F6 applies it.

- The compiler calculates the floor of each comparison once, from the declared scales and the sizes
  of the units. The program holds the floor.
- The engine and the reference interpreter read the floor from the program. Nothing carries a scale
  through the formulas during the run.

**What it amends.** [Change 29](#change-29) gives the floor by rules that follow the formula: sums,
products, conditionals, keyed reads and frozen formulas. The compiler now applies these rules, once
for each comparison. Three of these rules read the run. They take the selected side of a
conditional, the selected member of a keyed read, and the finish of a frozen formula. Package F6
gives their rule at compile time, in [numerics.md](../language/numerics.md).

**Why.** The floors at run time take about 1,050 lines and 12 consumers (section 5.9 of the audit).
Six places clear their cache by hand. A floor that the program shows is easier to defend than a
floor that 12 consumers calculate again.

**Amendment, 2026-12-04.** "Once" means once for each run, before it starts, and at compile time
wherever the program fixes the operands: a literal scale, a constant, the size of a unit. Where a
scale reads an input of the run, the plan evaluates the rule once, from the program and the inputs
of the run. No floor depends on the state of the run. A read that can select among the arms of a
conditional, the members of a keyed read, a lookup or a `where`, or the definitions of a value that
a stage defines again, has the largest of their floors: of every member and every definition that
the program can make, not of those that the run has made so far. A parameter or a local of an
event, and a flow of an event, has its declared scale, else the size of its declared unit, the same
for each occurrence: also a formula of an occurrence, while it runs and after it freezes. The rules
are in [numerics.md](../language/numerics.md#how-a-floor-goes-through-an-expression).

**Amendment, 2026-12-05: what the engine does.** The plan finds every floor once, when it is built,
from the program alone (`napkin/engine/timeline/floors.py`, `Plan.comparison_quantity`). A declared
scale that reads a value is evaluated once, when the run starts (`Plan.comparison_scales`). The program
file holds no floor, and the checker calculates none: one mechanism serves the floors that the program
fixes and those that read an input of the run. This replaces "The program holds the floor" above and
"at compile time wherever the program fixes the operands" in the amendment of 2026-12-04. What stays is
the aim of the decision: no floor depends on the state of the run, nothing carries a scale through the
formulas during the run, and the reference interpreter applies the same rules
(`tests/reference/evaluate.py`).

### Change 41

**napkin calls HiGHS through `highspy`.** The owner, 2026-12-03. Package H1 applies it.

- `highspy`, the public Python interface of HiGHS, is a dependency of napkin. The lock file fixes its
  version.
- It replaces the three imports of `scipy.optimize._highspy._core`, a private module of SciPy, in
  `napkin/engine/continuous/highs.py`, `napkin/engine/solve/kept.py` and
  `napkin/engine/timeline/saved.py`.

**Why.** A minor release of SciPy can change or remove a private module, and the project allows
`scipy>=1.18,<2` (section 5.11 of the audit).

### Change 42

**What stays public, and what goes.** The owner, 2026-12-03, on decision 9 of the audit.

- `napkin.dynamics` stays. Package DY1 moves it onto the public parts of the engine:
  `Configuration.method` and the rate field of the integration loop. Its hooks in the engine go
  (`Run.prepare(now=True)`, `Run._now` and the `refresh` methods).
- The program file stays (`napkin/program/artifact.py`). It becomes the program section of the
  checkpoint file. A checkpoint file then holds the program, the configuration and the declared state
  of the run ([change 39](#change-39); package X1).
- Package F1 removes the estimators that no production code uses: `replicate_interval`, `spent`,
  `until_narrow`, `control_variate`, `TooManyPaths`, `every_path` and `weighted`
  (`napkin/engine/estimators.py`). `mean_interval` and `quantile_interval` stay.
- Package F1 removes the families `beta` and `bernoulli` of `napkin/distributions.py`. The program
  checker already refuses them.

This extends [change 15](#change-15): the program file of change 15 becomes a part of each
checkpoint file.

**Why.** The audit found that only tests used each of these (sections 6.2 and 6.7). For each, it
asked for a user and a test, or for its removal.

### Change 43

**The hints for language 0.0.1 go.** The owner, 2026-12-03, on decision 8 of the audit. Package F1
applies it.

- The parser and the model recognize old forms only to refuse each with a hint that names what
  replaced it. The hints take about 185 lines in five files, with about 30 tests (section 6.3 of the
  audit). The hints and their tests go.
- Text in an old form gets the error of any text that the language does not hold. No old form
  returns to the language.
- [docs/language/changes.md](../language/changes.md) still gives what replaced each word of the old
  language.

**What it amends.** [D4](#d4), [change 12](#change-12), [change 19](#change-19) and
[change 23](#change-23) refuse a removed word by name: `none`, `delayed`, `timescales` and `role`.
Each word stays out of the language, but its refusal by name goes.

**Why.** The changelog calls the engine unreleased, so no model outside this repository is in the
old language (section 6.3 of the audit).

### Change 44

**Local sharing on the solve library: one builder of the selection program, and one fair order.**
Package S1 of [the repair of the engine](../progress.md) applies merge 3 of
[the audit](../audit/README.md#75-stage-3-merge-the-copies) (its sections 5.1, 5.3 and 5.4).

- **One builder.** Local sharing forms the problem of a coupled part that no closed form answers
  with the builder of the declared solvers, without constraints and objectives
  (`former.Sharing.program`). The solve library answers it as it answers a declared solver, and the
  engine publishes the answer the same way (`network.Instant._general`, `declared.published`). The
  answer of a part depends only on the numbers of its problem, so the network keeps the answers by
  those numbers: the parts of a large network repeat. A change of the library's answer in its
  publication (a polish, a paired answer) holds each row and bound to `SHARING_ROW` of its terms,
  the precision of local sharing (`Answer.admits`); a declared solver's holds them to
  `ANSWER_CHECK`. The library reads each problem in its own working units (`solve/scaled.py`), in
  place of the units of [change 35](#change-35). A program with a term that HiGHS drops still stops
  the run by name (`solve.scaled.dropped`, the kind `sharing_scale`), and the models of change 35
  that run (`tests/engine/test_program_units.py`) keep their answers.
- **A request at an endpoint that a route meets** has no answer of the selection order. Its claim
  would maximize the positive part of the route's signed rate, and a maximized positive part is not
  convex: it is `nonlinear` in
  [the language of a solver](../language/flows-and-solvers.md#the-language-of-a-solver). The
  reference interpreter covers no such request either. Local sharing and a declared solver stop the
  run with one message that names the endpoint and the route (`network.no_request`), with the kinds
  `sharing_undefined` and `solver_language`.
- **One fair order** (`napkin/engine/solve/fair.py`). Fair sharing holds each claim at its level
  exactly: a lower bound at the level, which is an equality in exact arithmetic, because a held
  claim cannot rise. Where a later rank has no answer on the levels held so, the solve runs once
  more with each level held `HIGHS_FEASIBILITY` below it. The engine publishes a route that an
  answer leaves near zero at zero (`declared.polished`).

**What it amends.** [Change 2](#change-2) says that the solve library serves only the declared
solvers. Local sharing now uses it for each part that needs the selection order. Each endpoint still
shares locally, by rule T (`network.claim_order`), until package E2 applies [change 36](#change-36).
The units of [change 35](#change-35) go with `selection.py`, and the engine's access to HiGHS
(`continuous/highs.py` in [change 41](#change-41)) moves into the library as `solve/highs.py`. The
guard of change 35 stays, in the library's terms: a coefficient of a working row (each row over its
largest coefficient, each rate in its own unit and each served fraction in [0, 1]) that HiGHS drops,
while it is more than the roundoff of its row.

**A known limit.** The library holds a row to the tolerance of HiGHS, 10⁻⁷ of its largest
coefficient, as it does for a declared solver. A term above what HiGHS drops and below that tolerance
does not hold its claim at the level of its row. A flow with legs that takes 2·10⁻⁹ L/h of an empty
store that 1 L/h fills, beside a use that asks 100 L/h of it, is served in full where it can have
1/(100 + 2·10⁻⁹); at 10⁻⁷ L/h it is served 0.0122 (`tests/engine/test_program_units.py`, marked
xfail). The programs of change 35 stopped that run by name up to 10⁻⁷ L/h, and from 10⁻⁶ L/h both
give the exact share. On parts written by hand, a claim of 1.4·10⁻⁹ to 1.4·10⁻⁷ of the largest flow
that it meets (the part at which the cyber prototype stopped) gets up to 5.8·10⁻⁸ of that flow more
than its share, and a leg whose capacity is 3·10⁻⁹ below its request can be served in full: rank 4
of change 35 held those rows exactly.

**Why.** The two builders already differed on a request at an endpoint with a route, and two ways
of holding a level gave two contracts of precision (sections 5.1 and 5.4 of the audit). The
evidence chose the way of holding a level:

- With each level held `HIGHS_FEASIBILITY` below it, local sharing on the library failed 28 tests
  against the reference interpreter. A share of 1/4 L/h came out 1.9·10⁻⁷ L/h short, and a route
  with no share carried 1.2·10⁻⁶ L/h (`tests/engine/test_local_sharing.py`, seed 8 with routes).
  With each level held exactly, 22 of them pass. The other 6 had a route at 10⁻¹² L/h or less
  beside a junction, which the publication now puts at zero.
- On a random network (`tests/engine/solve/test_random.py`, seed 9), the slack of 10⁻⁷ in the first
  level came out 1.15·10⁻⁶ high in a later one. The levels held exactly agree with a brute force at
  the tightest tolerances of HiGHS to 3·10⁻¹⁴.
- An equality at a computed level made a later program of 30,000 places infeasible (prototype A3).
  The second solve holds each level as the library held it before this change, `HIGHS_FEASIBILITY`
  below it, which answered there.

**The answers that change** (`tools/verify.py` against `b87e85c`, the commit before the package): no
case of `quick`. Two cases of `repro` by one rounding, each now the float nearest its exact value:
the rate k of `order_one_tank`, 5/6 (k shares the 1 L/h that leaves the full tank with f2, 5 to 1),
and the rival of `tier`, 1/11. Three cases of `timing`, the prototype: its first answers of local
sharing that differ are one rounding apart, those of `selection.py` the floats nearest the exact
values (`_rational_lp` of `tests/reference/order.py`) and those of the library one rounding from
them; the integration of the stocks carries that to a curve 8·10⁻¹⁰ apart and one check time more
or less. Each of the 434 programs of the half-year run is within 1.2·10⁻¹⁴ of its exact answer.

**Superseded for local sharing by rule E.** Since the second step of E2 (2271a35), local sharing finds
the states of rule E exactly (`napkin/engine/sharing.py`, [change 36](#change-36)) and forms no
program: `former.Sharing.program` and `network.Instant._general` are gone, and the solve library
answers only the declared solvers. What this change says of the one builder and the one fair order
holds for the declared solvers.

Amended by [change 45](#change-45).

### Change 45

**The solve library makes a fresh HiGHS instance for each program, and it calculates the numbers of
an answer from the final basis.** Package S2 of [the repair of the engine](../progress.md) applies
merge 5 of [the audit](../audit/README.md#75-stage-3-merge-the-copies) (its sections 5.4 and 7.5) and
the remedies of review e6 (`docs/audit/reviews/e6-declared-solve.md`, F2 and F6).

- **A fresh instance for each program.** Each program of a solve gets a new HiGHS instance from its
  arrays (`solve/kept.py`): the objectives one instance, each program of fair sharing its own. The
  one state of a solver between two solves is data: the basis of its last program, the status of
  each column and row by the key of its unknown or row (`solver.Basis`). A checkpoint holds it
  (`timeline/saved.py`), so a run that resumes answers as the run that did not stop
  ([change 39](#change-39)). The edits of an instance in place go: the columns and rows that it
  added and deleted, its renewal at a moment (`Ways.renew`), the copy of its working units in a new
  order (`Scaled.reordered`), and the retries of a run that only a warm instance needed.
- **Exact numbers in one step.** The library reads no number of a linear program from HiGHS. It
  reads the final basis and calculates its numbers: the basic values and the duals by one LU solve
  with the basis matrix, refined against residuals in extended precision (`solve/exact.py`,
  `kept.Kept._vertex`). The working units are powers of two (`scaled.power`), which round no number,
  so these are the numbers of the author's problem. The pins of an optimum come from the statuses
  and the duals of that basis. Fair sharing holds the claims of one level by rows that make their
  fractions equal, on the optimal face of the program, so no rounded level enters the face. The
  distance step ends with such solves on its active set (`distance._exact`): first the unknowns that
  its rows fix whatever the minimum, by a solve of those rows alone (`distance._fixed`), so that a
  route that a held store keeps at zero is zero; then the others. The engine publishes the answer as
  it is.
- **The numbers of a basis meet the program.** HiGHS ends on a basis whose values meet the program
  to its tolerance, 10⁻¹⁰ at its tightest, so the numbers of that basis can break a row by less. Two
  requests that differ by 10⁻¹² (`tests/engine/test_allocation_bound_band.py`) ended on a basis with
  the fair level on its upper bound and the row of a held store broken by 10⁻¹². Where the numbers
  of a basis break a row or a bound by more than `EXACT_MET` (10⁻¹³) of the magnitude of their terms,
  pivots of the dual simplex, each with exact numbers, now go to a basis whose numbers meet the
  program, and its duals keep their signs (`kept.Kept.mend`). A level serves its claims in full only
  on its upper bound: `FAIR_FULL` read a level within 10⁻⁹ of one as one, and requests held in full
  at a level of 1 - 10⁻¹¹ left a face that no answer meets. `FAIR_FULL` goes. The distance step
  changes its active set where its exact answer breaks a row or a bound by more than `EXACT_MET`
  (`distance._exact`): its method met a target 10⁻¹² past a row at once, with no coordinate free.
- **What goes with it.** The tight programs of fair sharing and `FAIR_BASIS_UPDATES`; the second
  solve with each level held `HIGHS_FEASIBILITY` below it (the repair of [change 44](#change-44));
  the publication of a declared solver's answer (`declared.published`: the paired closed form, the
  polish, the clip) and its rule of replacement (`Answer.admits`); the polish that put a route near
  zero at zero (change 44); the second solve of a departure (`DeclaredWay._refined_answer`), whose
  failure was swallowed: a rate at a face is now known to its own roundoff; and the rule of the
  distance method that counted its rows as met to `HIGHS_FEASIBILITY` after a stall, since the ranks
  met them only to that. `POLISH_ON_BOUND`, `RANKED_ON_BOUND`, `FAIR_BASIS_UPDATES`, `ANSWER_ROUNDOFF`
  and `DISTANCE_STALL_STEPS` go from `numerics.py`.
- **One guard of a dropped term.** A term of the working matrix that HiGHS would drop stops the
  solve with the new name `dropped term` (`scaled.dropped`), for a declared solver and for local
  sharing. Local sharing stops the run with the kind `sharing_scale`, as before.
- **A claim below the precision of HiGHS.** A claim whose request is 10⁻⁹ or less of the largest
  term of its row is no claim of fair sharing, as [change 35](#change-35) said: it has no level, and
  it gets what the others leave. HiGHS drops the coefficient of the level in its row, so its program
  reads the claim as served in full, and a level held exactly would hold that.
- **The limit of change 44 that stays.** A claim whose dual is `FAIR_DUAL` (10⁻⁹) or less is not
  held at its level. A later program of its tier can raise it, and then a held claim of its part
  falls by that dual times the rise, in served fraction. The flow with legs of change 44, which
  takes 2·10⁻⁹ or 10⁻⁷ L/h beside a use that asks 100 L/h, has a dual of 2·10⁻¹¹ or 10⁻⁹: it is
  served in full, and the use gets about 2·10⁻⁹ or 10⁻⁷ L/h less than its share (a strict xfail of
  `tests/engine/test_program_units.py` when this was written; since rule E, local sharing solves no
  program, and the test asserts the exact share). From 10⁻⁶ L/h both get the exact
  share. The duals of a basis are exact now, but HiGHS stops at a basis that is optimal to its
  tolerance, so a dual of 10⁻⁹ or less does not prove that the claim is at its level.
- **Each failure of the solve path has a name.** A singular basis, a status that says nothing of the
  program, and numbers that miss the program stop the solve with `numerical`, with the size of the
  program (`ranked.solve`).

**What it amends.** [Change 44](#change-44): its second solve with each level held below it goes,
and the library, not the publication, puts a route that a held store keeps at zero.

**Why.** A floating-point simplex gives each rank only to 10⁻⁷, and a warm instance that the solve
edits in place gives an answer that depends on the path of the instance. Twenty rungs of retry and
fallback came from these (review e6, F2). In the verify sets at `d3743ca`, `repro:tier` held a fair
level at 10/11 + 1.2·10⁻¹⁵, the value of HiGHS, and the distance step met a face that was empty by
1.2·10⁻¹⁵: its method failed, and the QP of HiGHS answered. The five-year prototype went to the
retry of the distance method 1,332 times and to the QP 334 times; now no case of the verify sets
goes to either, or to the rule of a stall.

**The answers that change** (`tools/verify.py` against `d3743ca`, the commit before the package): no
case of `quick`. One case of `repro` by one rounding: the rate of f1 in `order_one_tank` at 0 h is
now 0.8333333333333334, the float nearest its exact value 5/6 (the outflow capacity of the source,
1 L/h, less the 1/6 L/h of f2), where it was 0.8333333333333333. In `repro:tier` the level of make is
now 0.9090909090909091, the float nearest 10/11, the distance step needs no QP, and the record does
not change. Three cases of `timing`, the prototype: the first answer of local sharing that differs is
one rounding apart (`cna_access.work` beside `cna_target_development.develop`, 0.9950739822387392
before and 0.9950739822387393 now), and each value of the 636 distinct programs of the half-year run
is now the float nearest its exact value (`_rational_lp` of `tests/reference/order.py`). The
integration of the stocks carries that to a curve 8·10⁻¹⁰ apart and to the times of a few checks.

### Change 46

**At a band entry, the stock keeps its level.** The owner, 2026-12-10, on a question of package W18
of [the repair of the engine](../progress.md). Package W18 applies it.

- The contact of a comparison of a watched condition (a trigger, a reset, a gate or an assertion) is
  where its answer changes ([numerics.md](../language/numerics.md#the-band-rule)). Where the
  difference of its sides enters its band at an edge of the comparison more than the crossing
  tolerance before its root, the contact is that entry. There, each stock keeps the level of its
  method. The engine puts no stock on the threshold, and the contact has no residue.
- At a contact at the root of the difference, the engine puts the stock on its threshold, as
  [change 37](#change-37) says. At a contact at a bound, the engine puts the stock on its bound. The
  engine records the residue of each of these contacts and checks it.
- This is one rule for a stock on a line and for a stock on a curve. The reference interpreter
  (`tests/reference`) follows it.

**What it amends.** [Change 37](#change-37): "At a contact, the engine puts the level exactly on the
bound or the threshold" now applies to a contact at a root and to a contact at a bound. It does not
apply to a contact at a band entry.

**Why.** At a band entry, the stock is one band of the comparison away from its threshold. That band
is the comparison factor times the larger side of the comparison, in the units of the comparison
([numerics.md](../language/numerics.md#the-comparison-band)). The band of a residue is the
comparison factor times the sizes of the stock, in the units of the stock. The first band can be
larger than the second without limit:

- `x + 1000 L >= 1001 L`, with `x` of scale 1 L at 1 L/h: the band of the comparison is about
  1.001 × 10⁻⁶ L, and the band of a residue of `x` at 1 L is 10⁻⁹ L. The stock enters the band
  at about 0.999999 h. If the engine put it on its threshold there, it would move it by
  1.0009 × 10⁻⁶ L: about 1,000 times the band of its residue.
- `x >= level`, with `level` at 1 L and of scale 1000 L, and `x / c >= 0.001 L`, with `c` a held
  number of 1000: the stock is about 10⁻⁶ L from its threshold at the entry, against a band of
  10⁻⁹ L.

Package W18 put the stock on its threshold at each band entry in a test. Each of the six methods
then stopped these programs with `contact_residue`. A wider band of a residue would let the engine
move the stock by up to the band of the comparison: that move creates or removes an amount of the
stock that no flow carried. So a placement at a band entry would either stop runs or create
amounts. Where the floor of the comparison follows the scale of the stock (`x >= 1 L`,
`2 * x >= 2 L`, `x / 1000 >= 0.001 L`), the move fits the band of a residue, but one rule applies
to each comparison.

### Change 47

**A moving value meets a bound or a switch where it gets there.** The owner, 2026-12-16, on a question
of package W23 of [the repair of the engine](../progress.md). Package W23 applies it.

- A stock that a step moves toward its bound meets the bound at its root. A value that a step moves
  toward the threshold of a switch in a rate (a comparison, a membership, a key of a keyed read or the
  order of two keys) changes the switch at its root ([change 38](#change-38),
  [numerics.md](../language/numerics.md#the-band-rule)).
- This holds across a moment that does not stop or turn that motion, on every method, whether or not
  the moment builds a set again. A moment where nothing changes for the value changes no answer.
- Where the motion stops or turns inside the band, where a step starts with the value inside the band
  (the start of a run), and where a stage, an edit or a placement at the moment changes the value,
  rule 3 of [change 29](#change-29) applies: a stock inside its own band of a bound counts as on the
  bound, and the two sides of a switch are equal inside its band.
- A watched condition (a trigger, a reset, a gate or an assertion) still changes where the difference
  of its sides enters or leaves its band ([change 46](#change-46)).

**What it amends.** Rule 3 of [change 29](#change-29): "A stock within its own comparison band of a
bound or a threshold counts as on it" now applies to a value at rest in the band, or whose motion a
moment stops or turns, and not to a value that a step still moves toward the bound or the threshold.

**Why.** The two rules disagreed for the last band of a value that still moves: rule 3 counted it as
on the bound from the entry into the band, and the band rule of the engine let it meet the bound at
its root. The engine took one or the other by whether a moment inside the band built the set again,
so a stage that wrote a value that the set reads, even the value that was there, changed the answer
by up to 2e-6 L in the probe of package W22. The owner chose the root, which [change 38](#change-38)
already gives for a switch (a stock falling from 20 L "reaches 10 L at 5 h").

### Change 48

**A request below zero stops the run where it breaches.** The owner, 2026-12-17, on a question of
package W31 of [the repair of the engine](../progress.md). Package W31 applies it.

- A request below zero by more than its band stops the run with the kind `bad_setting` at the first
  time at which it is so, within the crossing tolerance. The band is that of the comparison
  `request >= 0` (rule 4 of [change 29](#change-29)): the comparison factor times the larger of the
  floor of the request and its size. A negative request inside its band counts as zero.
- That time is a property of the program. It is the same on every method, and it does not depend on
  the steps of a solver: a step that crosses it ends there, and the run stops there. A formula with no
  value stops the run in the same way, with the kind `evaluation`
  ([the engine](../engine/README.md#when-a-run-stops)).
- This holds for each request below zero: with a switch or with none, while a switch of its set
  rests ([change 38](#change-38)), and on a flow that a declared solver names. Up to the change of a
  switch, the request is that of the side that the step holds
  ([numerics.md](../language/numerics.md#the-band-rule)). The request of an endpoint
  (`inflow.request`, `outflow.request`) is a request, and it follows the same rule (package W39).
- The reference interpreter (`tests/reference`) follows it. It stops at the exact time at which the
  request leaves its band below zero.

**What it replaces.** Repair 3 of [the audit](../audit/README.md#31-a-stock-that-approaches-its-goal-stops-the-run)
said: "Record a failure at the time of the last accepted step". For a request below zero, the time is
now the time of the breach. A trial state still never stops a run.

**Why.** The time of the last accepted step is a property of the steps of a solver, not of the
program. Also, a test at the end of each step does not see a request that breaches inside the step,
where the request that the program writes no longer asks below zero at the end of the step (past the
exit of a switch from its band). Before package W31:

- `(5 L - tank.level) / 1 h`, on a tank that rises from 0 L at 1 L/h, breaches at 5 h + 10⁻⁹ h. The
  engine stopped at 4.999985552686882 h, the start of the step that crossed it. The reference
  interpreter stopped at 10 h, the horizon, its next moment. Now each method stops at
  5.000000005360247 h, and the reference interpreter at 5 h + 10⁻⁹ h.
- A tank falls at 1 L/h, and the box asks `(tank.level - 1000 L) / 1 h` while
  `tank.level >= 1000 L`. A stage at 500 h puts the tank 0.1, 0.2, 0.5 or 0.9 of a band (10⁻⁶ L)
  above 1000 L. The switch then holds up to the exit of the level from its band, and the request
  breaches 10⁻⁹ h past its root, inside the band. Of these four cases and the four of the mirror (a
  tank that rises, `<=`), the engine completed seven and stopped at 500 h, the time of the stage, in
  the eighth. The reference interpreter stopped at the exit from the band. Now each stops at the
  breach.
- The same request on a flow that a declared solver holds at 3 L/h at most stopped at 1.1111 h, the
  start of a step whose end, at 10.00000001 h, had the request below zero. Now it stops at
  5.000000007450581 h.
- The relay of the audit (section 4.5 of [the audit](../audit/README.md)) rests on its switch at 10 L
  from 4 h, with a spill that asks `(15 L - clock.level) / 20 h`. The request breaches at 15 h +
  10⁻⁹ h. The run stopped at 4 h, the start of the step of the rest. Now it stops at
  15.00000000745058 h.

### Change 49

**The ends of a clip are an interval.** The owner, 2026-12-17, on a question of package W37 of
[the repair of the engine](../progress.md). Package W37 applies it.

- The ends `[lo, hi]` of `clip(x, lo, hi)` are an interval of
  [numerics.md](../language/numerics.md#intervals-and-bounds): it is reversed only where `lo` is
  above `hi` by more than their band, the comparison factor times the larger of their floor and
  their sizes.
- Ends inverted by less than their band give one point, the midpoint of `lo` and `hi`, whatever `x`
  is.
- Reversed ends that are fixed when the model compiles are an error of the compiler (`range`).
  Reversed ends that only the run knows stop the run with the kind `evaluation` at the first time
  at which they are reversed, within the crossing tolerance, as a membership does
  ([the engine](../engine/README.md#when-a-run-stops)).
- The reference interpreter (`tests/reference`) follows it.

The midpoint applies where the ends are at rest inside their band: at a moment, in a stage and in a
read at the present. Inside a step that moves the ends, they are not at rest ([change 47](#change-47)).
So a rate reads the clip on the sides of `x` that its step holds, as it reads each switch
([numerics.md](../language/numerics.md#the-band-rule)), also inside the band of inverted ends, where
that gives one of the two ends, not their midpoint. The two differ by less than half the band. The
run stops at the exit of the ends from their band.

**What it replaces.** Before package W37, a clip whose lower end was above its upper end by any
amount stopped the run, with no band, and the compiler did not test fixed ends. The reference
interpreter did not test the ends.

**Why.** numerics.md gave a band to the ends of every other interval of the language: a range, a
domain and a membership. A clip whose ends move and cross, such as `clip(1500 L, 1000 L, tank.level)`
on a tank that falls through 1000 L at 1000 h, stopped the run at 1000 h, its root. The ends are
reversed only from 1000 h + 10⁻⁶ h, where the run now stops.

### Change 50

**A capacity below zero stops the run where it breaches.** The owner, 2026-12-17, on a question of
package W38 of [the repair of the engine](../progress.md). Package W38 applies it. It is the rule of
[change 48](#change-48), for a capacity.

- A capacity below zero by more than its band stops the run with the kind `bad_setting` at the first
  time at which it is so, within the crossing tolerance. The band is that of the comparison
  `capacity >= 0` (rule 4 of [change 29](#change-29)): the comparison factor times the larger of the
  floor of the capacity and its size. A negative capacity inside its band counts as zero.
- That time is the same on every method. A step that crosses it ends there, and the run stops there.
- This holds for each capacity whose sign the engine tests: of a flow (the interval `[0, capacity]`
  of its rate), of a route (the interval `[-capacity, capacity]`), of a leg, and of an endpoint
  (`inflow.capacity`, `outflow.capacity`), with a stage that sets it or a formula that gives it, and
  on a flow that a declared solver names. This decision left the sign of a free pipe's
  settings open. [Change 51](#change-51) settles that question.
- The reference interpreter (`tests/reference`) follows it, where it covers the capacity. It stops
  at the exact time at which the capacity leaves its band below zero.

**What it replaces.** Before package W38, a capacity below zero by any amount stopped the run, with
no band.

**Why.** A capacity is a hard bound of a rate: the bound of an interval of
[numerics.md](../language/numerics.md#intervals-and-bounds), whose ends have a band. A request had
that band from change 48, and a capacity did not. `(5 L - tank.level) / 1 h` as a capacity, on a
tank of scale 1000 L that rises from 0 L at 1 L/h, is below zero by more than its band of
10⁻⁶ L/h only from 5 h + 10⁻⁶ h. Before package W38, the run stopped at 5.000000000000001 h, the
first time that the engine found the capacity below zero, and at 5 h on a route that a declared
solver names. Now each method that holds the program stops at 5 h + 10⁻⁶ h, within the crossing
tolerance. A stage that sets a capacity to -0.9 × 10⁻⁹ L/h, inside its band, stopped the run. Now
the flow is closed and the run goes on.


### Change 51

**A direct flow from `SOURCE` to `SINK` follows the directed-flow sign rule.** The request
and capacity each use their own comparison band against zero, under [change 48](#change-48)
and [change 50](#change-50). A negative setting inside the band counts as zero. A breach
stops the run with `bad_setting` at the first breach, within the crossing tolerance. This
includes a flow whose rate a declared solver determines and each directed leg of a flow
with legs, even when both ends of the leg are boundaries.

The sign check preserves the written setting for a read of `request` or `capacity`.
For a leg with served fraction `f`, `actual_rate` is `f × max(request, 0)` after the
check. A small positive request keeps its value. A formula that uses the rate and a
read of the record see the same allocation.

Previously Family, Lines and Sparse could publish a negative rate on this flow. The declared
methods accepted a negative request and could silently give zero. They already rejected
negative capacities outside the band. The change removes the exception on directed flows.
A reversible route still accepts a signed request, with a nonnegative capacity.

### Change 52

**A priority by a key that moves follows the key.** The owner, 2026-12-24, on a question of the plan of
[the new engine core](../progress.md#a-new-engine-core-2026-12-24). The new core applies it. The present
engine keeps the order of the last event ([known issues](../known-issues.md)).

- `priority(tanks.by(level).fill)` ranks the members by the key at each time. The order of two members
  changes where their keys cross, as every other condition of a rate does ([change 47](#change-47)).
- Members whose keys become equal and whose ranks would drive them together share what their rank gets,
  so that their keys stay equal, as a value rests on a switch ([change 38](#change-38)). A member whose
  request or capacity cannot give the rate that this needs leaves the group.
- Members whose keys are equal and stay equal without this, such as numbers, share in proportion as before.
  So do members whose ranks would drive their equal keys apart, as with the fullest first: equal requests keep
  such a tie, and with other requests the member that gets more leads at once.

**Example.** Two tanks hold 1 L and 4 L, and a source of 3 L/h fills the emptiest first. The first tank gets
3 L/h until both hold 4 L at 1 h. Then each gets 1.5 L/h. At 10 h each holds 4 + 9 × 1.5 = 17.5 L. The
present engine gives 31 L and 4 L.

### Change 53

**Switches that rest at the same time on one supply switch independently.** The owner, 2026-12-25, on a
question of the trial of [the new engine core](../progress.md#a-new-engine-core-2026-12-24). The new core
applies it. The present engine gives another average ([known issues](../known-issues.md)).

[Change 38](#change-38) gives each switch at rest its part α of the time on each side. It does not say how
often two of them are on the same side at once, and that decides what the others get where they share a
supply that is too small.

- The switches are independent: a combination of sides has the product of their parts as its weight.
- Each rate of the sharing is the average of its rates at the combinations, with these weights. The parts are
  those that keep each switch at its threshold.

**Example.** A pipe carries 6 L/h. Two pumps ask 4 L/h each while their tank is at or below 10 L, and each
tank loses 1 L/h. A third user asks 4 L/h. With both pumps on, each of the three gets 2 L/h. With one on, it
and the third user get 3 L/h each. With both off, the third user gets 4 L/h. Let p be the part of the time that
a pump is on. Its tank holds 10 L where p (2p + 3 (1 − p)) = 1, so p = (3 − √5) / 2 = 0.382. The third user
gets 2p² + 6p (1 − p) + 4 (1 − p)² = 3.236 L/h. The present engine gives 3.333 L/h, as if the pumps took
turns.
