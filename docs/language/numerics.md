# Numerics

This page tells how two numbers of a model compare and how a **scale** sets the **comparison
band**. It also tells what a declared scale can change, and which runs give the same numbers. The words in bold are the
[terms](README.md#terms) of the documentation. The methods of integration and of the solvers are in
[engine/methods.md](../engine/methods.md) and [engine/solver.md](../engine/solver.md).

## Contents

1. [The comparison band](#the-comparison-band)
2. [How a floor goes through an expression](#how-a-floor-goes-through-an-expression)
3. [Exact literals](#exact-literals)
4. [Intervals and bounds](#intervals-and-bounds)
5. [Scale hints](#scale-hints)
6. [What a scale can change](#what-a-scale-can-change)
7. [Contacts and placement](#contacts-and-placement)
8. [The band rule](#the-band-rule)
9. [Where a change is placed](#where-a-change-is-placed)
10. [Near-ties](#near-ties)
11. [Numerical settings](#numerical-settings)
12. [Reproducibility](#reproducibility)
13. [The explicit-time rate check](#the-explicit-time-rate-check)

## The comparison band

Two numeric operands `a` and `b` compare equal when their difference is inside this band:

```text
max(rtol, atol_factor) × max(scale, |a|, |b|)
```

- The default value of `rtol` is 1e-9. The default value of `atol_factor` is 1e-10.
  The larger value, 1e-9, sets the comparison factor.
- `scale` is the floor of the comparison, in the unit of the operands. The engine compares both
  operands and their floor in the canonical unit of their dimension.
- A quantity gives its declared `scale` as its floor. A quantity with no `scale` gives the size of
  one of its declared units. A value in `h` gives 1 h, and a value in `day` gives 24 h.
- Inside the band, the operands are equal. So `==`, `<=` and `>=` hold, and `<`, `>` and `!=` do
  not.
- The same band applies in every evaluator. These are a formula, a guard, a trigger, a gate, a
  reset and an assertion. They are also the ends of a membership test and the reference interpreter
  of the tests. A step between moments reads a switch in a rate by [The band rule](#the-band-rule),
  and the record of the rate and each read of the rate in the run give what the step read.

This model compares values of zero with small literals, and two literals with each other. A run
gives the readings in the table below the model.

```scn
scenario "Bands"
    horizon 1 h

record fixture: assumption "A fixture."

wait: h = 0 h  @fixture
fine: h = 0 h scale 0.001 h  @fixture
long: day = 0 day  @fixture
below = formula(wait < 0.000000001 h)
fine_below = formula(fine < 0.000000001 h)
long_below = formula(long < 0.00000001 h)
wait_below = formula(wait < 0.00000001 h)
literals = formula(1 h > 0.999999999 h)
closer = formula(1 h > 0.999999998999999999 h)
```

| Reading | Value | Why |
| --- | --- | --- |
| `below` | `false` | The gap equals the band of 1e-9 h. A gap on the edge is inside the band. |
| `fine_below` | `true` | The scale is 0.001 h. The gap of 1e-9 h exceeds the band of 1e-12 h. |
| `long_below` | `false` | One day is 24 h. The gap of 1e-8 h is inside the band of 2.4e-8 h. |
| `wait_below` | `true` | The gap of 1e-8 h exceeds the band of 1e-9 h. |
| `literals` | `false` | The larger operand is 1 h. The gap equals the band of 1e-9 h. |
| `closer` | `true` | The exact decimal gap exceeds 1e-9 h. |

## How a floor goes through an expression

A formula, inline or named, takes its floor from the quantities that it reads. The floor is in the
unit of the result.

| Expression | Its floor |
| --- | --- |
| A quantity | Its declared `scale`, or one of its declared units |
| A formula with a declared `scale` | That scale. A declared scale of a result wins. |
| An authored literal, and an expression of literals only | Zero |
| `x + 5 L`, `x - 5 L` | The floor of `x`. A literal offset leaves the floor as it is. |
| `a + b`, `a - b` | The signed contributions of each quantity are added, also through its aliases. The floor is the largest absolute contribution among independent quantities. |
| `3 * x`, `x / 3` | The floor of `x`, times or divided by the literal in canonical units |
| `k * x`, `x / k`, `x ** k`, where no quantity supplies `k` | Where `k` can take several values that the program gives, as `2 if C else 3` can, the largest floor that they give: by the largest size, by the smallest size but zero, or by each exponent. Where the run gives `k`, as a count or a test does, its size counts as one. A division by zero adds nothing. |
| `a * b`, `a / b` | The product or the quotient of the floors |
| `x ** n`, `sqrt(x)` | The floor raised to `n`, or its square root |
| `abs(x)`, `exp(x)` and the other functions of one plain number | The floor of `x` |
| `min`, `max`, `clip` | The largest floor of the quantities that contribute |
| `a if C else b` | The larger floor of its two arms, whichever arm the condition selects. An arm of literals counts with the size of its value. Nothing cancels through the choice. |
| `c.at(k).x` | The largest floor of the members that the key can select |
| `sum`, `min` and `max` of `c.where(...).x` | The largest floor of the members of `c`, whichever the test keeps |
| `sum`, `min`, `max` and `.at(k)` of a collection that grows during the run: the occurrences of an event, the flows of an endpoint | The largest floor of every member that the program can make, before the first one starts as after the last one ends |
| A value that a stage can define again | The largest floor of every definition that the program can make, the declared one included. A number that a stage puts in place of a formula counts with the size of the value's unit. |
| A parameter or a local of an event, a flow of an event and what it holds | Its declared `scale`, else the size of its declared unit, the same for each occurrence of the event: also a formula of an occurrence, while it runs and after it freezes |

No floor depends on the state of a run: a floor follows from the program and the declared scales,
once for each run. A read that can select among arms, members or definitions takes the largest of
their floors, whichever one the run selects: of every member and every definition that the program
can make, not of those that the run has made so far. A declared `scale` that reads an input is
evaluated once, before the run starts. A declared `scale` of a parameter or a local of an event
counts as the largest value that the program gives it, as `2 L if C else 3 L` gives 3 L, and with
the size of its unit where the run gives it. The `scale` of a value of an occurrence, evaluated
when the occurrence starts, is the value's own scale for its range and its stock: never its floor.

In a comparison:

- A literal threshold takes the floor of the quantity that it compares with, on either side:
  `wait < 0.000000001 h` uses the floor of `wait`.
- Two operands that the engine compares independently use the larger of their two floors.
- The relative term `factor × max(|a|, |b|)` always applies, also when both floors are zero.

When a multiplier or divisor can take several literal values, every distinct possibility counts.
For example, if the possible values of `k` are 1 through 17, the smallest magnitude of
`k - 8.125` is 0.125. The floor of `x / (k - 8.125)` is eight times the floor of `x`.
Giving this divisor its own formula leaves the floor unchanged.

## Exact literals

A number that the model writes is the exact decimal of its text. The compiler never reads it
through a float. `0.1 day` is exactly 2.4 h, and `48 people/day` is exactly 2 people/h.

- An authored literal contributes no floor to a comparison, whatever its unit. This also holds for
  an expression of literals only, and for a formula that names one.
- The compiler folds constant expressions exactly, wherever the result is rational. A range, a
  domain, the ends of a test and a fixed key use the folded value. The support of a drawn input and
  a cited datum also use it.
- The factor of a unit is exact. `0.01` in `units.json` is 1/100.
- The run calculates with the float nearest to each exact value.
- A datum of evidence is exact. A value equals its cited datum only when the two are the same
  number in the same dimension ([evidence.md](evidence.md#the-datum-rule)).

## Intervals and bounds

- An interval is reversed only when its lower end is above its upper end by more than their band.
  A reversed interval is an error of the compiler when its ends are fixed. When only the run knows
  its ends, it stops the run by name.
- The interval `[x, x]` holds the values that compare equal to `x`.
- Hard bounds that are inverted by less than their band admit one point, their midpoint.
- The ends of `clip(x, lo, hi)` are an interval, whose ends inverted by less than their band give their
  midpoint where they are at rest, at a moment, in a stage or in a read at the present, while a step
  that moves them reads the clip on the sides of `x` that it holds, as each switch
  ([The band rule](#the-band-rule), [change 49](../design/decisions.md#change-49)).
- A stock inside its own band of a bound counts as on the bound, for sharing, comparisons and
  triggers. The residual on its books stays. A stock that a step still moves toward its bound is the
  exception: it meets the bound at its root, also across a moment that does not stop or turn its
  motion ([The band rule](#the-band-rule), [change 47](../design/decisions.md#change-47)).
- A stock leaves a bound only when the net rate away from it is more than 10⁻¹² times its gross
  inflow plus outflow. Equality holds the stock on the bound. Every method uses the same rule.

## Scale hints

`scale` states the numerical size of a value. It stands after the range, or on its own row under
the declaration.

```scn
tuners:
    "The piano tuners of the town."
    input rate: tunings/(tuner * year) = pert(600, 1000, 1200).draw() in [500, 1500]
        "Tunings that one tuner does in a year"
        @assumption "The example assumes about four tunings in each working day, and a spread around it."
    input staff = 3 tuner in [1 tuner, 10 tuner]
        "Tuners in the town"
        @assumption "The example assumes three tuners."
    input need = 5000 tunings in [0 tunings, 20000 tunings]
        "Tunings that the pianos need in the year"
        @assumption "The example assumes 2500 pianos, each tuned twice in a year."
    due: tunings = this.need in [0,] scale 20000 tunings @counts
        "Tunings that the pianos still need"
```

- A scale helps the numerical calculation. It is no bound. An inventory bound limits a stock, and
  a `capacity` limits a rate.
- A bare number in a scale takes the declared unit.
- A new unknown of a solver can declare a scale: `level: 1 = 0 in [-30, 30] scale 10`.
- A formula can declare the scale of its result: `gap = formula(this.a - this.b) scale 1 L`.

With no `scale`, the engine infers the size of each stock for integration. The size is the largest
of these:

- one declared unit
- the starting value
- the starting values of the stocks that flows join to it
- its finite bounds.

A declared scale replaces that inference. Declare a scale when the inferred
size understates how large a value grows.

## What a scale can change

A declared scale is part of the model. It can change three things:

| What | How |
| --- | --- |
| A comparison inside the band | The floor of a comparison is the scale. A smaller scale makes the band narrower, so a comparison can change its result. |
| The accuracy of integration | The absolute tolerance of a stock is `atol_factor` times its size. The record keeps each step of the Radau method as the step calculated it, whatever the scale. |
| The choice among equally optimal answers of a solver | The final distance step divides each unknown that is no flow by its scale ([flows-and-solvers.md](flows-and-solvers.md#the-selection-order)). |

A scale never changes a hard rule. What moves is conserved, a stock stays inside its range, and two
equal claims get equal shares, whatever the scale.

In the solver below, `x + y == 1 h` has many answers. With no declared scale, each unknown uses the
width of its domain, 10 h, and the final step selects `x = 0.5 h` and `y = 0.5 h`. With `scale 2 h` on `x` and `scale 1 h` on `y`, it selects `x = 0.8 h`
and `y = 0.2 h`.

```scn
planner:
    split = solver:
        solve_for:
            x: h in [0 h, 10 h] scale 2 h
            y: h in [0 h, 10 h] scale 1 h
        constraints:
            x + y == 1 h
```

**Units of display never change an answer.** A display unit is the unit in which a report shows a
value, or in which a caller writes an edit or a time. The engine converts it to the canonical unit
first. The final distance step divides each flow rate by one canonical unit of its dimension. So the
unit in which a model writes a rate does not change the rates that a solver selects.

The declared unit of a value is different. It is part of the model: for a value with no `scale`,
one declared unit is the floor of its comparisons. To make the floor independent of the declared
unit, declare a `scale`.

## Contacts and placement

A **contact** is the time at which a stock reaches a bound or a threshold between two scheduled
times. The engine places it as [Where a change is placed](#where-a-change-is-placed) says: at its
root, to within 4 units of the float epsilon times (1 h + the time), and a change of a trigger's
condition to within the crossing tolerance (`crossing`, [Numerical settings](#numerical-settings)).

- A contact joins a nearby **moment** only when two tests pass. Its located time is within the
  window of the moment (`crossing`, both ends included). The stock at the time of the moment is
  within its own band of the threshold or the bound. Else the contact is a moment of its own, at its
  located time.
- The contact of a comparison of a trigger's condition is where its answer changes
  ([The band rule](#the-band-rule)). Where the difference of its sides enters its band at an edge of
  the comparison more than the crossing tolerance before its root, the contact is that entry: the
  engine places it to the crossing tolerance, and the stock stays at its level
  ([change 46](../design/decisions.md#change-46)). Else the contact is the root, where the engine
  puts the stock on its threshold. So a comparison that moves through its band in less than the
  crossing tolerance has its contact at its root. This is the same for a stock on a line and for a
  stock on a curve.
- A comparison that a moment read within its band gives no new contact until the difference of its
  sides leaves the band. A moment reads a comparison within its band and acts on it. This occurs at
  a contact that the engine placed where the difference is within the band, which can be a rounding
  before the root of that difference. It also occurs at a stage near the crossing. The root of the
  difference can come after the moment, within the band: it is no new contact. The answer of the
  comparison changes only where the difference leaves the band at an edge of the comparison: below
  for `>=`, above for `<=`, on each side for `==`. Where the answer changes, that exit is the next
  contact. Else the next contact is searched from the exit, as for a difference outside its band.
  This is the same for a stock on a line and for a stock on a curve.
- An earlier contact runs before the stages that are due. A later contact waits across those stages
  when their writes keep it.
- A stock has one level: the float of the method that moves it. A `move` takes one float from its
  source and gives the same float to its destination. A read, a group of events or a located
  crossing moves no material.
- A write that leaves a stock outside its range by no more than the band of a residue at that bound
  puts the stock on the bound: an end of a `move`, or an assignment. That band is the band of the
  stock there, or the roundoff of the arithmetic that made its level: 32 units of the float epsilon
  times the amounts of the moves of the stock in the run so far and of this write. An assignment
  writes its change, so `x -= 5 L` and `move 5 L from x to y` test `x` alike. The other end of a move
  moves by the amount, and the difference is a residue of the end. A write that leaves a stock
  outside its range by more stops the run (`outside_range`), and a move then moves nothing. A
  leftover inside the range stays.
- A start value is a write with no traffic: a stored number at the start of the run, or a local at
  the start of its occurrence, that is outside its range by no more than the band of the value at
  that bound starts on the bound. By more, it stops the run (`outside_range`). An input or a
  parameter outside its range within that band keeps its value.
- At a contact at a bound or at the root of a comparison, the engine puts the stock exactly on its
  bound or threshold. The difference from the level of its method is the **residue** of the contact.
  At a band entry, the stock keeps its level, and the contact has no residue
  ([change 46](../design/decisions.md#change-46)). A residue passes when it is within the band
  of the stock at its target, within the roundoff of the arithmetic that made the level, or within
  what the level moves in the precision of the time of the contact. The roundoff is 32 units of the
  float epsilon times the amounts that the flows of the stock carried since the engine last read it
  and the amounts of its moves. The engine locates the time of a contact to within 4 units of the
  float epsilon times (1 h + the time), and the level may move its rate times that. Else the residue
  stops the run (`contact_residue`). No correction on the legs puts a stock on a bound.
- A stock held on its bound reads its bound: while it is held, its level does not change.
- Conservation holds to roundoff, and the engine checks it. At each moment, the change of the level
  of each stock is the amount of its flows, to the residue of the step. The record holds the total
  residue of each stock.
- A run fails only when a hard rule breaks by more than its band.

A contact can reach the threshold of a condition in a rate, for example
`formula(1 L/h if this.tank > 5 L else 0 L/h)`. Let g be the left side of the comparison minus its
right side. σ− is the rate of change of g with the rates of the lower side, where g is below zero, and
σ+ the same with the rates of the upper side. Then the engine selects the side of the condition on
which the run continues ([change 38](../design/decisions.md#change-38)):

- Where σ− and σ+ have the same sign, the state crosses the switch: it continues on the side toward
  which it moves.
- Where σ− > 0 > σ+, each side moves the state onto the switch, and the state rests on it. Each rate
  is α times its rate on the lower side plus 1 − α times its rate on the upper side, with
  α = σ+ / (σ+ − σ−), so g stays at zero: the solution of Filippov. The trace records each rest with
  its α (an entry `rest`). The engine calculates α again at each evaluation of the rates. The rest
  ends where α reaches 0 or 1: there one side no longer moves the state onto the switch.
- Where σ− < 0 < σ+, each side moves the state away from the switch. The run continues on the side
  that the comparison takes at equality (`<=` and `>=` hold there, `<` and `>` do not), and the trace
  records it (an entry `repel`).
- Where σ− or σ+ is zero, the change of g over a short time on that side decides: the sign of the
  second derivative of g, and where that is zero too, of the first derivative that is not, to the
  fourth. Where the two sides give the same rates at the switch (of `min`, `max`, `clip` or `abs`),
  the run continues on the side to which the state moves, and on the threshold where it moves to
  neither side.
- Where the switch is at a bound of a stock that the bound holds, σ− and σ+ are those of the held
  stock. A side whose rates the bound keeps on the switch holds there, and the state does not rest.
  Example: the outflows of a tank are cut off at and below 0 L, and an inflow is less than what they
  ask. On its empty bound, the tank holds with the outflows open: they share what comes in.
- Where several switches rest at the same time, the engine calculates one α for each switch, so that
  each g stays at zero (the equivalent control). The answer is unique when the matrix of the
  equivalent control is well conditioned (its condition number is at most 10⁶) and each α is from 0
  to 1. Else the run stops (`sliding_undetermined`): the engine does not choose one of several
  answers. Change the model so that the switches rest one at a time.
- Switches at rest that share a supply are independent: each combination of their sides has the product
  of their parts as its weight ([change 53](../design/decisions.md#change-53)). The present engine does not
  apply this yet ([known issues](../known-issues.md)).
- A moving declared solver does not average its answers: where its state would rest on a switch, the
  run stops (`method_cannot_hold`).

**Known limit: two sides can hold.** Example: tank A fills while tank B is below its mark and drains
while B is above it, and B does the same with A. When both tanks are at their marks, "A rises and B
falls" holds, and "A falls and B rises" holds too. The engine selects one side with the rule above. It
does not tell you that the other side also holds. Each run of the model, and each resumed run, selects
the same side. If you need a different result, change the model so that only one side can hold: for
example, use different levels to start and to stop a flow, or give the flows a priority.

The engine pages give the details ([engine/README.md](../engine/README.md)).

## The band rule

A **surface** is a value whose side the run reads inside a step: a stock against its bound, the two
sides of a condition in a rate, of a trigger's condition or of a held comparison, and the level at
which a held stock is released. Each surface has a band: the comparison band of what it compares (for
a bound, the band of the stock at the bound). One rule says when a surface changes, for every surface
and every method:

- A step that starts on one side of a surface changes where it reaches the surface.
- A step that starts on the band, at the surface or past it within the band, makes no event at its
  start. Its event is the first exit from the band past the surface, or, after an exit from the band
  on its own side, the first arrival at the surface. So a value that turns by less than the band at a
  contact is no event, and no step ends where it starts.
- A step that holds one side and starts past the band on the other side reads the surface the same
  way, with the edge of the band on that side one band beyond its start. A moment that groups a switch
  holds the side after the switch from up to the crossing tolerance before its time: the step reads
  the switch again once the value comes over.
- A moment inside the band of a switch at which a rate steps (a comparison, a membership, a key of a
  keyed read or the order of two keys) keeps the side that the step before held only where the step
  after continues the motion of the step before. That is, the difference of the two sides at the
  moment is the one at the end of the step before, and it still moves toward the same side at a rate
  that is not at rest. The rate of the difference is at rest where the rates of the two sides are
  inside their comparison band: the comparison factor times the largest of the floor of the
  comparison per hour and the two rates. The step after then changes where it reaches the surface,
  as the step before would have. This is so on every method, also where the moment builds the set
  again. A stage that writes the value that is there changes nothing, so it builds no set again. An
  edit at a breakpoint calculates the rates that depend on the value again, also where it gives the
  value that is there ([Edits](events.md#edits)).
- A stock against its bound follows the same rule. A moment inside the band of a bound, before the
  bound, leaves the stock free where the step before moved it toward the bound and the step after
  continues that motion. That is, the level of the stock at the moment is the level at the end of the
  step before, and its net rate with it free still moves it toward the bound at a rate that is not at
  rest. The net rate is at rest where it is inside the comparison band of the rates of the stock and
  of the bound: the comparison factor times the larger of the scale of the stock and the size of the
  bound, per hour. The step after then meets the bound at its root, as the step before would have.
  This is so on every method, also where the moment builds the set again. Where the moment stops the
  motion or turns it, at the start of a run, and where a stage, an edit or a placement at the moment
  changed the level, the stock counts as on the bound ([Intervals and bounds](#intervals-and-bounds)).
- A branch can have no value past its switch: `1 L/h * sqrt((x - 1000 L) / 1 L) if x >= 1000 L else
  0 L/h`, where `x` falls through 1000 L. Its value does not stop the run where the run does not get:
  the step meets the switch at its root, and the switch changes there. At the root, the switch takes
  the side to which the motion goes, the side `x < 1000 L` here: the side of the square root has no
  value past the root, so no motion goes on into it ([change 38](../design/decisions.md#change-38),
  [change 47](../design/decisions.md#change-47)). The run stops with the kind `evaluation` only at a
  time that it reaches where the formula of the side in force has no value. So the same square root
  with no switch stops the run just after the root. A value at rest inside the band below 1000 L
  counts as on the threshold, so `x >= 1000 L` holds there, and the square root reads the actual
  value of `x`: the run stops there by name ([methods.md](../engine/methods.md#sparse)).
- A keyed read in a rate whose key moves is the same at its first key: below the first key it has no
  value ([Keys](values-and-types.md#collections-keys-and-projections)). The step meets each key of
  the read at its root, the first key too, and the run stops at the root of the first key with the
  kind `evaluation`, with each value before the root and none after it. A switch that guards the
  read at the first key keeps the run going.
- Where the moment stops the difference, or turns it, the step starts on the band, and the two sides
  are equal inside it. For example, a stage can set the net rate of a stock that a switch compares
  to zero, or a stage can stop a stock inside its own band of a bound, which then counts as on the
  bound ([Intervals and bounds](#intervals-and-bounds)). A switch that the step before did not hold on
  a side also starts on the band: at the start of a run, where a stage, an edit or a placement at the
  moment changed the difference, and for `==` and `!=`
  ([methods.md](../engine/methods.md#branches-and-the-comparison-band)).
- A step that holds an equality changes at the first exit from the band. When it starts out of the
  band, the edge on that side is one band beyond its start.
- A rate gives at each time the value that the step in force uses. A rate is a request or a capacity
  of a flow, a leg or an end that is a formula. Each read of a rate gets that value: a stage, its
  guard, a formula that reads the rate (directly or through other formulas), the record, `read` and
  `report`. The rate reads each switch on the side that the step holds, also inside the band, and
  each keyed read at the entry that the step holds. A keyed read by the time selects its entry at
  its key times. Where the step reads a switch on its band, the rate reads it equal. So a request
  reads what the step asks, also inside the band, between moments, at a moment and after a resume.
- At a moment, the stages of the first round read before the moment decides its sides. They read
  the side of the step into the moment. That step meets the switch where the value gets there
  ([change 47](../design/decisions.md#change-47)): before the root, the side from which the value
  comes, and from the root on, the side to which it crosses. A read after the decision (a later
  round, the step after `after 0 h:`, and a trigger's condition) gets the side that the moment
  decided. That is the side of the step after the moment: where the moment stops or turns the value
  inside the band, or a stage changes the value there, the two sides are equal.
- The actual rate of a flow is no such rate: a stage reads the result of the last sharing
  ([change 27](../design/decisions.md#change-27)). So at a root, and at a key time of a keyed read by
  the time, a stage of the first round reads the actual rate of the step into the moment and the
  request of the side to which the value crosses.
- A comparison that is written in a formula that is no rate, in a guard, in a trigger's condition or
  in an assertion reads its band: inside the band, the two sides are equal
  ([change 46](../design/decisions.md#change-46)). A read of a rate in that comparison gets the value
  of the rate, as above.
- A keyed read in a formula that is no rate compares its key with the keys of the members with their
  band, as a comparison does ([Keys](values-and-types.md#collections-keys-and-projections)). This is
  so also for a natural key: the start of an occurrence and the creation number of a flow. A keyed
  read by the time selects the entry of a key time from the entry of the time into the band of the
  key time: from the key time less its band. Each reader of the formula reads it so: a stage before
  and after a write, a guard, a formula that reads it, the record, `read` and `report`, a trigger's
  condition, a reset, a gate and an assertion. So a watched condition on it changes there too. Where
  the band of the key time lasts no more than the crossing tolerance, a watched condition on it
  changes at the key time itself, as one on the time does (below). A rate reads the same keyed read
  at its key times, and by its natural keys with no band, as its step does (above). Where a rate and
  a formula that is no rate read the same keyed read, each reads it by what it is.
- A keyed read in a formula that is no rate whose key moves between moments, such as the level of a
  tank, selects the member of a key from where its key enters the band of that key from below, and
  keeps the member until its key leaves that band below. Each reader of the formula reads it so, and
  a trigger's condition, a reset, a gate and an assertion on it change there, on every method. Where
  a condition becomes true where the key leaves a band, the change is at the first float time past
  the band ([Where a change is placed](#where-a-change-is-placed)). Past the band of the first key,
  the read has no value: a watched condition on it stops the run there with `evaluation`.

A trigger's condition changes where the difference of its sides enters or leaves its band: `x >= 5 L`
holds from `5 L` less the band. A trigger with no reset is ready again where the engine reads its
condition false: at the moment where its answer changes back.

The time has a band, as every value has ([The comparison band](#the-comparison-band)). A value in `h`
has a floor of 1 h, so the band of a comparison of the time is 1e-9 times the largest of 1 h and the
two times that it compares. There is no exception for the time. A change whose band lasts no more
than the crossing tolerance (1e-8 h) is at the time itself. Else the change is where the time enters
the band, which the engine places from the line of the time in exact arithmetic
([Where a change is placed](#where-a-change-is-placed)):

- `t >= 3 h` has a band of 3e-9 h. It holds from 3 h.
- `t >= 24 h` has a band of 2.4e-8 h. It holds from 24 h less 2.4e-8 h, and a trigger on it fires
  there, at 23.999999976 h.
- `Reading.instances.by(hour).at(t).factor`, with a reading at 1000 h, compares the time with
  1000 h, with a band of 1e-6 h. In a formula that is no rate, it reads the factor of that reading
  from 1000 h less 1e-6 h, and a trigger on the formula fires there. In a request, it reads that
  factor from 1000 h, where the step changes.
- `since(x) >= D` compares the time since `x` started with `D`. `t >= S + D`, where `x` started at
  `S`, compares the time with `S + D`. These are different values, so they have different bands, and
  they can change at different times. For `S` = 100 h and `D` = 24 h, the first holds from 124 h less
  2.4e-8 h, and the second from 124 h less 1.24e-7 h.
- `reset after D` makes a trigger ready again `D` after it fired. That time is a clock time and not a
  comparison, so it has no band. A trigger with `when t >= 2190 h` and `reset after 2190 h` fires at
  the band entry, 2.19e-6 h before 2190 h. Each later fire is 2190 h after the fire before it, so each
  fire is 2.19e-6 h before its multiple of 2190 h. The quarterly review of
  `prototypes/cyber_workforce_sketch` fires so, 2.19e-6 h before the end of each quarter.
- A trigger that counts its period from its own last fire starts each period at the fire. For
  example, `when since(this.tick) >= 2190 h:` with `this.tick.start()` fires at the band entry,
  2.19e-6 h before the end of its period. So each period is 2190 h less 2.19e-6 h, and the fires come
  earlier by 2.19e-6 h in each period: the fourth fire is 8.76e-6 h before 8760 h.

A limit of local sharing reads the same way: a capacity, a request or a floor of a flow, or a
capacity or a request of an endpoint that several flows meet. Its surface is the rates that it limits,
and its band is the comparison band of those rates. A limit binds where the rates meet it to the
roundoff of their sum. A step that starts with the rates within the band of a limit makes no event
there, and rates that stay in the band make none: a request that equals its capacity for hours ends
no step. A limit that the rates meet after they were out of its band changes which limits bind: the
rates are continuous there and have a kink, and the step ends at it. The segment goes on with its
decision ([methods.md](../engine/methods.md#sparse)).

## Where a change is placed

The engine finds the first change of a surface in a step from the most exact form that it has
(`napkin/engine/locate.py`, `first_change`):

- A closed form. A clock time: the time at which a comparison of the time reaches its threshold, in
  exact arithmetic. This is the exact form of the surface, and not an exact comparison: the change of
  the comparison is at the edge of its band ([The band rule](#the-band-rule)). A line: a stock that
  moves at a held rate reaches a level at the start of its line plus the distance over its rate, so a
  tank at 5 L that drains at 2 L/h is empty at 2.5 h exactly. The cubic of a step of the Radau
  method: the engine cuts it at its turns and decides its sign in exact arithmetic near zero, so a
  touch counts and a miss narrower than the rounding of the cubic does not.
- A bound on how the value moves over each piece of the step. A piece that cannot reach an edge of the
  band is skipped. A piece on which the value moves one way is decided by its ends. Any other piece is
  halved, up to 4096 halvings of one step; past that, the run stops (`contact_uncertified`).
- Else the reads of the step, at each multiple of the step cap inside it.
- A search can read ahead to a time when a formula has no value or a flow it reads has an
  invalid setting. It gives the first change before that time, if any. If the run reaches
  the failure, it stops there with `evaluation` for the formula or `bad_setting` for the
  setting. The record keeps the values before the stop
  ([When a run stops](../engine/README.md#when-a-run-stops)).
- For a limit of local sharing: which limits bind where the step evaluated the rates, at its start,
  at the three nodes of its Radau step and at the reads of the step cap inside a long step. Where a
  request that is a line on the clock meets a hard limit that is a line on the clock, the time of the
  kink is exact.

Once the engine knows the two times between which a surface changes, it places the change:

- the arrival at a surface at its root, within 4 units of the float epsilon times (1 h + the time),
  the precision of the time of a contact in its residue band above; closer, to adjacent float times,
  when the band of the operands is narrower;
- the exit from a band at the first float time past the band;
- a trigger's condition and the entry that a keyed read selects to the crossing tolerance, at the first
  time read past the change. The entry of a comparison of the time, or of one stock on a line against
  what holds, into its band comes from the line in exact arithmetic: it is the first float time read
  within the band. A change of a trigger's condition in the window of a moment, after the
  moment, is placed at the first time that the engine tells apart from the moment.

A change is after the start of its step: a root next to the start is placed at the first float time
past it. A step past a kink of local sharing is taken again from its start to the kink: the step ends
there, and the rates past the kink are those of the next step.

At a contact of a condition at its root, the engine puts the stock that the condition reads at the
level of its root. At a contact where the difference enters its band, the stock keeps its level: it
is within the band of the threshold ([change 46](../design/decisions.md#change-46)). Where the band of the condition is below the roundoff of its
values, no level of the stock holds the band: a quotient, or a formula with no unit and a small
scale. For example,
`(this.clock * this.clock / (4000 L * 4000 L) - 0.5) / (1 - 0.5)` has a floor of 1.25 × 10⁻⁷ and a band of
1.25 × 10⁻¹⁶ at 0, but near its root it rounds to 2.2 × 10⁻¹⁶. The contact then takes the level of the
stock next to the root, on the side that the run reached, and the run goes on.

## Near-ties

A tiny difference can change a discrete result. A trigger fires or not, a branch goes one way or
the other, a claim gets service or not. The engine does not calculate more precisely. It detects the
case and marks it.

- A decision is a near-tie when the two sides of the comparison that decides it are inside their
  band, now and at the first time that the engine tells apart from now (`crossing`,
  [Numerical settings](#numerical-settings)).
- The trace marks a near-tie with the detail `near`: the origin, the comparison, the difference and
  the tolerance, in canonical units.
- The entry `fire` of the trace marks a firing. The entry `miss` marks a trigger that came near and
  did not fire. The entry `release` marks a gate that released.
- If a trigger fires because a comparison is inside its band, the `fire` entry also has a
  `band_entry` detail. It gives the deciding comparison, its signed difference and its band.
  The firing keeps this evidence even if the value leaves the band immediately after it fires.
  For example, a draining stock can have a small positive level when its empty-stock trigger fires.
- Sides that cross through the boundary are no near-tie. The time of the crossing decides.
- `napkin run` gives a summary of the near-ties under its table ([cli.md](../cli.md)).

A threshold that sits at the edge of its band can decide differently under other settings, another
solver or another platform. The trace says where this can happen.

## Numerical settings

The configuration of a run holds its numerical settings. A model sets only the step cap, with
`resolution` on its scenario line.

| Setting | Default | What it sets |
| --- | ---: | --- |
| `rtol` | 1e-9 | Sets the relative tolerance for integration. It also affects the comparison factor. |
| `atol_factor` | 1e-10 | Sets the absolute tolerance for a stock as a fraction of its scale. It also affects the comparison factor. |
| `max_step` | 1 h | The step cap. `resolution` sets it for the default run. On Sparse and MovingDeclared it sets the spacing of checks inside a long step ([methods.md](../engine/methods.md#integration-tolerances)). The solver chooses the length of its steps. |
| `max_evaluations` | 2,000,000 | The most evaluations of the rates in one run |
| `crossing` | 1e-8 h | The half width of the window of a moment. The window of a moment at time t holds the times from t − `crossing` to t + `crossing`, both ends included. The first time that the engine tells apart from t is the first float time past t + `crossing`. A time in the window after a moment is due at the moment, and a contact in the window joins it ([Contacts and placement](#contacts-and-placement)). The engine places a change of a trigger's condition or of a keyed read to within it, and a stock's arrival at a bound closer, at its root ([Where a change is placed](#where-a-change-is-placed)). A run whose solver takes 1,000 steps in a row, each shorter than it, stops (`chattering`). |

A smaller `max_step` makes the engine check the field and the conditions more often inside a long
step. A failed check can make the solver try a shorter step.

## Reproducibility

- **The same run is deterministic.** On the same machine, repeat the run with the same code,
  configuration, seed, thread settings and breakpoints. The two records agree bit for bit.
- **Other runs agree within tolerance.** A sample alone or in a batch gives values that agree within
  the stated tolerances, not bit for bit. So do another solver and another platform.
- A threshold at the edge of its band can fire differently across those settings. The near-ties in
  the trace show where.
- If you resume from a checkpoint without an edit, the record is the record of the uninterrupted run,
  bit for bit ([change 39](../design/decisions.md#change-39)). At each moment, each set whose rates
  move books its step through the moment, and its solver stops. If the step continues past the band
  of the moment, the set keeps the rest of the step, with the side of each switch and the switches on
  which the state rests, and the next step starts a new solver at the end of that step. Else the step
  ends at the moment, and the next step starts a new solver there. The new solver starts from the
  state of the step: the time, the levels of the stores and the size of the first step. A checkpoint
  saves that state and the step that the set keeps, so a restored run starts its solvers at the same
  points and makes the same steps as the uninterrupted run.
  [Breakpoints, checkpoints and edits](events.md#breakpoints-checkpoints-and-edits).
- The file of a checkpoint holds the program's file, the run (its configuration with these settings,
  its breakpoints, its stop and its edits) and that state, in canonical bytes
  (`napkin/program/canonical.py`), each number bit for bit, and nothing else. A run resumed from the
  file in another process makes the run again from that state alone, and gives the same record.
- That state holds what the run added to its plan: each occurrence that it made, with its arguments,
  its start and the occurrences that its references name, the definitions that its commits gave, the
  allocations and the connections present at its endpoints. A restore declares the occurrences again,
  in the order in which the run made them, and reads the rest as data. Nothing before the stop runs
  again, and a session keeps no log of its edits to play again: it goes on from its checkpoint.
- A record keeps the numerical settings of its run (`record.manifest.numerics`), and its reader reads
  under them: a value that the reader works out from the record has the bands and the tolerances of
  the run, whatever the default settings.
- A checkpoint saves the number of rate evaluations that the run has used. A restored run uses the
  remaining `max_evaluations` allowance.
- A budget of a solver counts work, never seconds. A run that succeeds on one machine succeeds on
  another ([flows-and-solvers.md](flows-and-solvers.md#budgets)).
- The draws of a sampled run are keyed by the seed, the place of the draw and its owner. Another
  step size, an extra report or a skipped branch moves no draw
  ([values-and-types.md](values-and-types.md#the-run-mode)).

## The explicit-time rate check

The engine checks requests and capacities that depend on time. They can also use fixed inputs or captured parameters.
For each numerical integration step, the engine checks how much of the rate the step could miss.
It calculates an upper bound on this amount for the mathematical formula. Then it adds an
estimate of the floating-point error. The bound and the estimate apply to each part of the step
from its start. The estimate is not a proof.

If the mathematical bound exceeds the amount tolerance, or the engine cannot calculate that bound,
the engine tries a shorter step. At the crossing tolerance or the smallest possible solver step,
the engine accepts the step and marks the interval if the bound still exceeds the tolerance.
It also marks the interval if the bound is still unavailable.

If the mathematical bound is within tolerance and only the estimate exceeds the tolerance,
the engine accepts the step and marks the interval. The amount that the step could miss
in the floating-point calculation is still uncertain.

The trace records a `rate_unresolved` entry when the run accepts that part of the step.
The entry gives the setting, the accepted interval, the amount tolerance, the reason, the bound
and the estimate. Read `mathematical_bound` for the bound of the formula. Read `bound_with_roundoff`
for that bound plus the estimate of floating-point error. It is an estimate, not a bound.
A value of `null` means that the engine could not calculate a finite value.
This check applies to the rate setting before flows share the available supply or capacity.
Use `record.entries('rate_unresolved')` in Python to read these entries.

The run also reports how many time-dependent settings read state or a lookup.
The check excludes these settings, including a state that happens to hold a constant value.
Each distinct setting counts once from the first installation where it has such a dependency.
An event occurrence has its own settings. A checkpoint retains the count for occurrences that already finished.
Read `record.rate_guard_note` in Python or `rate_guard_note` in the output of `napkin run --json`.
The note is empty when the check excluded no setting.
