# The engine

The engine runs a compiled program under a configuration and gives a record. This page tells how one
run goes from the program to the record. The words that the language defines (model, stock, flow,
moment, stage, record and the others) have the meanings in
[the terms of the language](../language/README.md#terms).

| Page | What it tells |
| --- | --- |
| [methods.md](methods.md) | The six methods that calculate the stocks between moments, the bounds, the contacts and the level of a stock. |
| [solver.md](solver.md) | How a declared solver selects its answer: its ranks, tolerances, scales, budgets and failures. |
| [verification.md](verification.md) | The reference interpreter, the generated corpus, the test tiers and the speed benchmarks. |
| [owners.md](owners.md) | The one owner (file and function) of each decision of the engine, its readers and its tests. |

The code of the engine is in `napkin/engine/`. The timeline is in `timeline/`, the continuous
integration is in `continuous/`, and the solve library of declared solvers is in `solve/`.

## Engine terms

These words are the engine's own. Each has one meaning on the engine pages. The language defines
contact, near-tie, endpoint, leg and member ([terms](../language/README.md#terms)).

| Term | Meaning |
| --- | --- |
| program | The compiled form of a model (`napkin/program`). The engine reads the program and never the model text. |
| plan | What the engine makes of a program under one configuration (`Plan.of`): a name for each value, the connected sets, the events and the triggers. |
| connected set | The stocks and the flows that a flow joins: the stocks at its ends, and the moving stocks that its request or capacity reads. |
| round | One pass at one moment: the stages that are due, then the re-share, then the conditions. |
| re-share | The step of a round that calculates the rates and the solver results again, after the stages commit. |
| segment | The calculation of one connected set from one event of its method to the next. |
| switch | A time at which a rate or a formula changes its branch, because two of its operands change their order. |
| residue | What the level of a stock misses: at a contact, its target less the level of its method; over a step, the change of its level less the amounts of its legs (`napkin/engine/timeline/books.py`). |
| piece | One part of the history of a value in the record. |
| trace | The list of entries in a record: starts, finishes, commits, firings, draws, moves, solves, edits, pauses and the failure. |
| crossing tolerance | `Numerics.crossing`, 1e-8 h by default: the half width of the window of a moment. The window of a moment at time t holds the times from t − `crossing` to t + `crossing`, both ends included; the first time that the engine tells apart from t is the first float time past it (`moment.Clock`). |
| integration size | The size of a stock in the analysis of dynamics (`napkin/dynamics`): its declared `scale`, or else the largest of 1 in its unit, its start value, its finite bounds and the start values of the stocks that flows connect it to, directly or through other stocks. |

## From a program to a record

The engine does these steps in each run (`napkin/engine/timeline/run.py`):

1. It makes the plan (`Plan.of(program, configuration)`). A part that the engine does not run stops
   the plan with `Outside` and its reason, and the run stops at its start with a failure of the
   kind `outside` (see "When a run stops").
2. It evaluates the start values once: each input, draw, link, stored value and captured request or
   capacity, in the order of what each value reads. An input outside its admitted range stops the
   run. Each assertion over inputs is checked once.
3. It finds the scale and the integration size of each stock. Each stock must start within its bounds.
4. It runs round zero at 0 h: the setup commits as one stage. Then each connected set starts, and the
   flows get their first rates.
5. It goes from moment to moment until the horizon. At each moment it runs rounds. Between two
   moments, each connected set runs on its method.
6. It gives the record of the run. A run that a breakpoint stops gives a checkpoint.

```python
import napkin

model = napkin.load_scenario('examples/piano_tuners')
record = napkin.run(model.program, model.configuration)
rows = napkin.read(record, model.program, ['tunings_done'], [0, 4380, 8760])
```

`rows[0].values` is `(0.0, 1461.768743696291, 2923.537487392582)`, in `tunings`. The
[Python API](../python-api.md) tells how to compile, run and read a model. The
[command line](../cli.md) runs the same engine.

## The configuration

A configuration (`napkin.program.config.Configuration`) holds all that one run needs beside its
program. The engine reads nothing else.

| Part | What it holds | Default |
| --- | --- | --- |
| `request` | The horizon in hours (an inclusive cutoff), every value or only the `keys`, and the budget of pieces. | every value, 10,000,000 pieces |
| `inputs` | The value of each input that the run sets. A value follows the declared type. A number overrides a default draw. | none |
| `mode`, `seed` | `median` (each draw is its median, or its most likely outcome), or `sampled` with a whole-number seed. | `median`, no seed |
| `limits` | `max_occurrences` starts of one event, `max_active` occurrences of one event at one time, `max_rounds` rounds at one time. | 1,000,000; 100,000; 1,000 |
| `budgets` | The work of one solve: `fair_programs`, `newton_steps`, `qp_iterations` ([solver.md](solver.md#budgets)). | 1,000; 500; 100,000 |
| `numerics` | `rtol`, `atol_factor`, `max_step` (h), `max_evaluations`, `crossing` (h). | 1e-9; 1e-10; 1 h; 2,000,000; 1e-8 h |

A compiled model gives the configuration of its default run (`model.configuration`).
`model.configure(run, edits)` gives the configuration of a named run under an edit document. A
`resolution` line of the scenario sets `max_step`. The first of these gives an input its value:

1. an edit of the run in the edit document (`runs`);
2. an edit of one of the run's options (`options`);
3. an edit of every run (`set`);
4. an option of the run;
5. the program itself.

The edit document is one transaction. It is checked whole, in every run of the model, before any run
takes its values. It names the revision of the model that it was made for (`model_hash`). The
[Python API](../python-api.md) and the [command line](../cli.md) tell how to give one.

## The plan

The plan (`napkin/engine/timeline/plan.py`) reads the program once for each configuration.

- **Names.** Each value has an engine name, which is its key in the record: `tank.water`,
  `clinic.delivery.actual_rate`. A path is resolved once for each member that reads it.
- **Kinds.** An input is fixed for the run. A stored value starts from its initializer. A formula,
  a reduction, a keyed read, and a request or a capacity written as `formula(...)`, is evaluated at
  each read.
- **Reads of collections.** Each read of a collection is one object, a `Collection`
  (`napkin/engine/timeline/collections.py`), in `Plan.collections`. It is a reduction (`sum`,
  `count`, `min` and the others), a keyed read `.at(x)`, or a read of members that change in a run
  (the occurrences of an event, the flows at an endpoint). Each evaluator reads it in the same three
  steps: its members now (`present`), the values that a reduction reads (`asked`), and its value
  (`value`). A reduction whose `where` reads a value that can change is a formula over its members
  (`Collection.formula`). The two rules of collections have one copy each in that module:
  - which entries a `where` keeps (`where`): each entry whose test holds, and each entry with no
    test, in their order;
  - which entry a key selects (`at_or_below`): the entry with the greatest key at or below the key.
    Of equal keys, the entry created later wins. A read that is no rate compares the keys with
    their band (`Keys.find`, `key_sides`). A rate and the step of a way read a keyed read by the
    time at its key times (`Stepped`), and the natural keys of members that change in a run with no
    band (`member_at`, `at_keys`). A keyed read whose key or the keys of its members move meets each
    of its keys, the first key too, below which it has no member (`resolved`, the one place that
    says which keys a read can cross): a way meets each at its root, and a watched condition at the
    edges of its band ([methods.md](methods.md#branches-and-the-comparison-band)).
- **Stocks.** A value is a stock when a flow or a `move` touches it anywhere in the program. This
  also holds in an occurrence that did not start yet. The plan finds them from the ends of the flows
  and the targets of the moves (`Plan._declare_ends`, `Plan._stock_targets`).
- **Connected sets.** `Plan.connect` makes the connected sets and gives each one its method
  (next section). A set whose rates read the actual rates or results of another set settles after
  that set: it has a higher level.
- **Events and triggers.** Each trigger of each member is known from the start. An occurrence gets
  its values under its id, such as `tank.receive#0.remaining`.
- **Assertions.** The engine checks an assertion over inputs once at the start. It checks an
  assertion over state after each settled round and when a comparison in it changes between
  moments. This includes the settled state at the horizon.

## Connected sets and methods

Each connected set runs on one method between moments. The run gives each set its method
(`Ways.placed`) at its start and again at each moment that changes the set. When the
configuration forces a method (`Configuration.method`) that applies to the set, the set runs on that
method. When the forced method cannot hold the set, the run stops with the failure
`method_cannot_hold`. Else the engine uses its own rule (`plan.choose`):

| Method | The plan uses it for |
| --- | --- |
| Family | One directed flow with no endpoint settings, whose rates read nothing that moves. All such sets run together on arrays. |
| Lines | Any other set whose rates read nothing that moves. |
| Component | A set whose rates move, with directed flows only and no keyed read or dynamic read that moves, at any size. Each segment takes a closed form where one holds, and the integration loop of Sparse runs the others. |
| Sparse | Any other set whose rates move. |
| Declared | The set of a declared solver whose problem reads nothing that moves. |
| MovingDeclared | The set of a declared solver whose problem reads a moving stock or the time. |

An endpoint setting is a capacity or a request of an `outflow` or an `inflow`, or a stage that sets
one. [methods.md](methods.md) tells how each method calculates its stocks.

## Moments and rounds

A moment is a time at which the engine stops the continuous calculation. At each moment the engine
runs rounds (`napkin/engine/timeline/moment.py`). One round has three steps:

1. **Stages.** The stages that are due when the round begins commit one after the other. The stage of
   the occurrence that started first goes first. Each statement sees the writes before it. A stage
   commits only at its end: a failure discards the whole stage and stops the run.
2. **Re-share.** The engine builds again each connected set that the round touched, and calculates
   its rates. Each affected declared solver solves once, in the order of the levels, and publishes
   its results together.
3. **Conditions.** The engine reads the triggers, the resets and the gates on the new state, and
   checks each assertion over state. Then the firings start their events and the released gates
   continue. What they start belongs to the next round.

Another round follows at the same time while a stage is due there or a condition acted. Round zero is
the setup. More than `max_rounds` rounds at one time stop the run with the name of the limit.

**Rates read as the round began** ([change 27](../design/decisions.md#change-27)). A stage or a
firing reads the rates and the solver results of the last re-share, also through a formula. The
writes of a round reach the rates only at the re-share after its stages. A flow that joins reads zero
until then. A flow that leaves keeps its last rate until then. The setup has no rate to read. A
request or a capacity that is a formula is not shared: a read of it in the run gives the value that
the step of its flow uses then, as the record does (`Run._sides_of`;
[numerics.md](../language/numerics.md#the-band-rule)). In this package, a stage at 2 h raises the
garden's request and reads the clinic's rate:

```json
{"L": {"kind": "volume", "dimensions": {"volume": 1}, "scale": 1}}
```

```scn
scenario "Rates read as the round began"
    horizon 3 h

tank:
    water: L = 100 in [0, 100]
        outflow.capacity = 6 L/h
    flow clinic: this.water -> SINK
        request = 4 L/h
    flow garden: this.water -> SINK
        request = 2 L/h
    first: L/h = 0 L/h
    second: L/h = 0 L/h
    raise = event():
        when t >= 2 h:
            this.raise.start()
        after 0 h:
            this.garden.request = 6 L/h
            this.first = this.clinic.actual_rate
        after 0 h:
            this.second = this.clinic.actual_rate
```

The first file is `units.json` and the second is `model.scn`. The run gives these readings:

| Path | 1 h | 2 h | 3 h |
| --- | --- | --- | --- |
| `tank.first` | 0 | 4 | 4 |
| `tank.second` | 0 | 2.4 | 2.4 |
| `tank.clinic.actual_rate` | 4 | 2.4 | 2.4 |

The first stage reads 4 L/h, the rate before the round. The stage after `after 0 h:` runs in the next
round and reads 2.4 L/h, the clinic's share of 6 L/h in the ratio 4 to 6.

**The clock** (`moment.Clock`) is the one rule for when something is due. A time that a duration
makes is exact: the engine adds each duration in exact arithmetic and rounds the sum once. So 0.1 h
three times from 0 h is the float of 0.3 h. A time at most the crossing tolerance after the moment's
time is due at that moment: the end of the window, t + `crossing`, is included (`Clock.reach`). The
first time that the engine tells apart from the moment is the first float time past it
(`Clock.apart`). A delay above zero that a moment reaches is due at a later moment.

## Between moments

Between two moments each connected set runs on its method. The next moment is the earliest of:

- a stage that is due, the end of a `reset after D`, or a key time of a keyed read by the time;
- the entry of the time into the band of a key time of a keyed read by the time that a watched
  condition or assertion reads through formulas that are no rates (`Triggers.banded`,
  `Run.band_entries`), where that band lasts more than the crossing tolerance;
- the horizon;
- the first contact of a watched condition or assertion, where a key of a keyed read that it reads,
  whose key moves, enters or leaves the band of the key of a member too (`Triggers._key_atoms`);
- an event of a method (a stock that reaches a bound, the end of a segment) that changes what a
  condition or another set reads.

**How the run finds the next moment** (`Run.next_moment`, which gives a `moment.Arrival`). The run
keeps the time of the next event of each instance of a method in a queue (`Ways.peek`). After a
moment it asks each instance once, a set that follows another first (`Ways.cut_order`), and keeps
the time while it holds (`Way.holds_peek`): a method whose values hold between moments changes its
next event only by its own steps, and a method that moves holds the step or segment that it has made.
An event inside an instance before the next known moment changes only that instance: the instance
steps through it and is asked again, and the predictions of the conditions that read what it changed
are made again (`Triggers.predict`). The event is a moment of its own when another set or a watched
condition reads what it changed.

**What a moment touches.** A step of the sparse integrator or of the component method ends only at
an event of its own set and at the band of the horizon, not at the moments of other sets
(`Sparse.peek`). The first moment inside such a step books and records it through the moment's time
and keeps the rest of its span (`Sparse.cut`), with the decision of its segment: at its end the next
step starts a new solver, as a resumed run does, and goes on with that decision unless a contact
ends the step there (`Sparse.step`). A later moment inside the same step whose band holds no contact
of the set leaves the set as it stands (`Way.stands`): the moment neither books, records, cuts nor
decides it again, and reads its values on the kept step; a checkpoint there saves the step as it is
(`Sparse.kept`). A segment of the moving declared solver keeps the rest of its span by the same rule
(`MovingDeclared.cut`, `MovingTransfers.outlasts`: the segment goes on past the band of the moment,
and no contact of the set is due in that band). Each moment inside it books and records it through
the moment's time before the stages, since its record solves its problem again and a stage can
write what the problem reads; its stores stand at their levels on the segment there, and a
checkpoint there saves the rest of the segment (`MovingDeclared.kept`). No new curve starts at such
a moment, so the course of the set holds. Every other instance stands at the moment's time: each
books its transfers through it, and any other step or segment of a method that moves ends there.
The settling builds again the sets that the round touched (`Moment._region`): a stage that writes
what a set reads, a flow that joins or leaves it, or a keyed read that changes there builds the set
again, whether it stood or not. Every condition is read on the settled state of each round. Once the
rounds are done, the run keeps each prediction of
a condition whose reads did not change and whose contact did not come, and makes the others again
from the moment (`Triggers.predict_all`, `Triggers.forecasts`): a prediction holds while the stamps
of the names that it read and the course of each set of the ways that it read (`Way.course_of`)
hold, and no change of the plan reaches what it read of the plan (`kept.reached`): the members of
the collections that it read, the definitions of the names that it read, and the occurrences that
own them, which finish. A prediction is made again from the moment in the window to the next moment
that the run knows, which places each contact as before (`Triggers._of_the_moment`), where a search
from the moment can place one of its changes before that moment. Two searches of one change place it
apart by up to the crossing tolerance and the rounding of the read over the slope of the difference
(`locate.spread`), so each prediction that the run keeps holds where a search from a later time can
place each change (`Triggers._due`). A prediction does the work that the run needs to keep it (that
bound, and the stamps and the facts of what it read) only where the run can keep it: where no
contact, no event of the ways and no moment that the run knows comes before what it found, or, for a
prediction that reads nothing of the ways, where the next moment does not reach it
(`Triggers._settled`, `Triggers.begin`). A prediction whose comparisons are lines and curves, in the
window of that search, is made again from the moment only where a search from the moment can place a change in the band of
the earliest contact of the run (`Triggers._later`); a prediction of exact roots (of the time, or of a
store on its line) gives what that search gives, bit for bit (the entry of such a line into its band
is exact too, `Triggers._line_entry`). With no clock, the next moment that the
run knows is the horizon, and the others would be made again at each moment. So two parts of a model
that read nothing of each other still share their moments, but a moment of one moves the numbers of the other only where it is the first inside
one of its steps, and does not predict the conditions of the other again. A model of many
independent members still pays, at each moment of one member, for a look at each member's kept
prediction (`Triggers.predict_all`), for the books' read of each stock (`Books.step`) and for a look
at each instance's next event (`Ways.peek`).

**Where a way decides.** A set of a method that moves and that has no step at a time decides the
start of its next segment there: the flags of its bounds, the sides of its switches and its rests
(`Sparse._decide`, the trace entries `rest` and `repel`). It decides at one door only
(`Sparse.decide`), at these places:

- where the set starts (`Sparse.begin`) and where it makes its next step (`Sparse._prepare_step`);
- in each settling of a moment, after the cut of the arrival and before the settling builds again the
  sets that the round touched (`Moment.settle`, `Ways.decide`): each set that stays decides, and a
  set that the settling builds decides where it starts;
- where a checkpoint between two moments makes the sets again (`saved.restore`). At a stop at an
  arrival, the cut makes the sets again, and the settling decides;
- where the run ends at the horizon (`Sparse.finish`).

A set that follows others asks them to decide first. A read decides nothing: `rate_at`, `level_at`,
`drift` and `answers_at` read the decision that the door made. A read that finds no step and no
decision is a fault of the engine (`InternalFault`). So the place of a decision and of its entries in
the trace does not change with what the run reads or where it stops. At a horizon that is no other
moment (`Run.bare`), the settling decides too, because the conditions of the moment read the ways an
instant after the horizon. But the run ends there, so no segment starts there, and a run that goes
on has no moment there: that decision gives the trace no entry (`MovingTransfers._traced`). In a
moment that an event makes, a set whose answers a read of the moment gives publishes them after the
first settling (`Ways.sample`), where it decided, before a condition or a stage reads them.

Every surface that a step reads changes by one rule, and one locator finds where
(`napkin/engine/locate.py`, `first_change`): a stock against its bound, a switch in a rate, a
trigger's condition, the release of a held stock and the exit of a held comparison. A step that starts
on the band of a surface makes no event at its start; its event is the first exit from the band, or the
first arrival at the surface from off it ([the band rule](../language/numerics.md#the-band-rule)). The
locator reads the most exact form of the surface that the method gives: a clock time, a line, the cubic
of a Radau step, a bound on its motion over each piece, or else the reads of the step. It places an
arrival at its root, an exit at the first float time past the band, and a trigger's condition to the
crossing tolerance ([where a change is placed](../language/numerics.md#where-a-change-is-placed)). A
contact of a condition at its root puts the stock that it reads at the level of its root
(`Triggers.anchor`): where the band of the condition is below the roundoff of its values, at the
level next to the root, on the side that the run reached. A contact where the difference enters its
band more than the crossing tolerance before its root is at that entry, and the stock keeps its level
(`Triggers._entry`, [change 46](../design/decisions.md#change-46)).

A condition on a value that moves is watched step by step
([change 20](../design/decisions.md#change-20); `napkin/engine/timeline/triggers.py`). For a value on a line, the engine calculates the time of the
crossing exactly. For a value on a curve, it reads the form of the method's solution over each step:

- a piece that cannot reach the threshold costs no read;
- where the rate of the difference keeps one sign, the engine finds the crossing by bisection on the
  dense output, to the crossing tolerance;
- where the value can turn near the threshold, it halves the piece until each part is certain.

The engine never polls at fixed times. A strict comparison of a moving value has no first instant,
and a condition that the engine cannot certify stops the run with a diagnostic. A value that comes
inside the comparison band of its threshold without a crossing makes a near-tie. A trigger that fires
there, or misses there, has the detail `near` in its trace entry. The
[events page](../language/events.md) tells how a model writes triggers.

A contact joins a nearby moment only when its time and its stock both qualify (amended
[change 27](../design/decisions.md#change-27)). [methods.md](methods.md#contacts-and-moments) tells
the rule.

## The level of a stock

A stock has one level, the float of its method ([change 37](../design/decisions.md#change-37);
`napkin/engine/timeline/books.py`):

- The stock opens when it comes into existence. The engine evaluates the opening value in exact
  arithmetic when its initializer has no draw, and rounds it once (`Stocks.open`).
- A stage's `move` subtracts one float from its source and adds the same float to its destination,
  or fails whole.
- At a contact at a bound or at the root of a comparison, the engine puts the stock exactly on its
  bound or threshold. The difference from its method's level is the residue of the contact. A
  residue outside the band of the stock there stops the run (`contact_residue`). At a band entry,
  the stock keeps its level ([change 46](../design/decisions.md#change-46)).
- At each moment, the change of each level against the amounts of its legs is the residue of the
  step, which the engine checks. The record holds the total residue of each stock
  (`Manifest.residues`).
- A read of a level changes nothing. Grouping of contacts and the search for a crossing do not move
  material.
- An edit of a stock at a stop is a transfer from or to outside. The record gives it as the
  history `external` of the stock, such as `tank.water.external`.

[methods.md](methods.md#the-level-of-a-stock) tells how the methods give the levels and the amounts.

## The record

A run gives one record (`napkin/program/record.py`). It holds:

- **Histories.** Each value that the record keeps (`record.stored`) has a list of pieces in time
  order: a raw value (a stock, a flow's rate, a written value, an input, a capture), a
  source-to-sink rate, the captured spans of a redefined value, and the one frozen piece of an
  occurrence's formula after its finish. The record keeps no history of a value that its reader
  calculates: a formula, a reduction, a keyed read, a dynamic read, the time of a change. The
  manifest names these values too, and `read` gives them. A piece reads
  `value + rate * (time - t)` from its time until the next piece. A curved piece holds a
  Chebyshev series of degree 8 or less. A step of the sparse integrator gives one piece of each
  value from what the step computed, and the recorder reads no rate again
  (`record.collocated`). A stock's piece is the step's dense cubic. It is a line only where the four
  values of the step are on a line to their roundoff: the tolerance of the stock does not make a
  curve into a line. A flow's piece is the cubic through what local sharing gave at the step's
  start and at its three collocation nodes, by the same rule: the rates of the state that the step
  accepted, to the tolerance of Newton's iteration ([methods.md](methods.md)). Over the
  whole step, it moves what the step's books hold. A step that its own event ends inside the
  solver's step, and past the event of which a flow stops (a request below zero counts as zero at a
  trial state), is taken again to the event, so that its nodes read no such rate, to the tolerance of
  the solver. A flow that jumped at the start, as one does that
  begins to ask there, has the quadratic through the nodes, which the step integrated: it opens at
  what holds just after. A flow's history therefore has the precision of the integration, not of a
  separate fit. Where a stock field reads a direct rate or a leg, a contact with zero or a
  capacity can bend that rate even inside a comparison band. The step ends at the bend so
  that its cubic uses samples from one side (`MovingTransfers.turn_in`, `Recorder.rate_boundaries`).
  The [setting checks](#when-a-run-stops) can also stop a step between its nodes.
  Any other method fits a value over the accepted part of its step by reading
  it there. If the step continues through a moment, the recorder can extend that fit. Each piece
  start that the moment observed keeps its time. A stock that held its value over an observed
  interval stays held there. A stock that moved stays moving there. If a longer fit changes any of
  these conditions, the recorder keeps the earlier fit and fits the new interval separately. A
  jump starts a new piece at the same time.
- **The trace.** One entry for each start, finish, commit, firing, draw, move, solve, edit, pause and
  failure, in order. Each entry has its time, its round, its kind, its part and its owner. A `rest`
  entry gives a switch on which the state rests, with its α and the rates of change σ− and σ+ of its
  two sides: each rate is α times its rate on the lower side plus 1 − α times its rate on the upper
  side ([change 38](../design/decisions.md#change-38)). A `repel` entry gives a switch whose two sides
  move the state away from it, with σ− and σ+: the run goes on on the side that the comparison takes
  at equality. A `side` entry gives a request or a capacity of a flow, a leg or an end that a way that
  moves reads as a formula: the side of each switch that its step holds (−1, 0 for the band, or 1),
  and the entry of each keyed read that its step holds, by its engine name. The way writes one at a
  decision where these change (`MovingTransfers.note_rates`, `Recorder.note_sides`). Where no way
  that moves reads the rate any longer, a `side` entry with none ends them (`Recorder.close_sides`, at
  `Ways.restart_at_moment`).
- **Near-ties.** The detail `near` of an entry gives, for each comparison that decided within its
  band: the origin, the comparison, the difference and the tolerance. A `contact` entry gives a switch
  or a bound that joined a scheduled moment, with its located time and its signed difference in hours.
- **The manifest.** The horizon, the values that the record holds, the numerical settings of the run
  (`numerics`), the comparison settings, the times when the engine checked the piece budget, and the
  residue of each stock that has one (`residues`).
- **The failure,** when the run stopped. A value after the stop is `Unavailable`, with the reason.

**The budget of pieces.** `request.pieces` sets the limit for the requested histories that the
record keeps. The engine counts every piece of those histories, a piece at an inclusive cutoff
too, with one function (`napkin.program.record.charged`), which the run and the record share. A value
that the reader calculates uses no pieces. So a request of only such values never
stops at its budget.

If the record exceeds the budget, the engine selects the latest check time whose complete
history before that time fits the limit. It counts all pieces that start strictly before
the check time. A piece that starts exactly at that time stays outside the prefix.
When a solver publishes pieces from an earlier interval, those pieces count at their own start
times.

The first check time is 0 h. A run can also check at a moment or at an internal solver step.
An internal step supplies a check time when the moving solver groups have reached a common
recording boundary. Repeated checks at one time give one boundary. For example, suppose the
run checks at 0, 1 and 2 h. If a curve fit uses the first piece over budget at 1.4 h, the
budget stop is at 1 h.

The failure entry has round zero and gives the cutoff and the budget. The record excludes all
rounds and pieces at the cutoff. You can read values only
before the cutoff. If the full record fits the limit, it keeps its original end and all its
readings.

`Record.within(limit)` uses the check times in the manifest to give the same cutoff, trace and
pieces as a run with that limit. For a request with selected keys, the engine uses the
definitions and occurrences in the retained trace to select the required histories. A curve
keeps its original coefficients and fit length when the stop falls inside its interval.

## `read` and `report`

`napkin.read(record, program, paths, times)` gives one reading for each path, with a value for each
time, in the declared unit of the path. A value comes only from what the record holds. Any other
value is `Unavailable` with the reason: a time before 0 h or after the stop, a value that the record
does not hold. The reader calculates a formula, a reduction, a keyed read, a dynamic read and the
time of a change at each time, from the recorded values of what it reads. A request or a capacity
that is a formula is a rate: it reads the last `side` entry of its rate at or before the time, each
switch on the side that the step held and each keyed read at the entry that the step held, also
through the formulas and the collections that it reads (`Reader._evaluated`). So it gives the value
that the step in force used, also inside the band of a switch
([numerics.md](../language/numerics.md#the-band-rule)). A rate with no such entry, as one of a way
that holds its values, reads each comparison with its band, which is the side of its step there, and
each keyed read by the time at its key times, and each keyed read of members that change in a run
by their natural keys with no band, as its step does (`Reader._stepping`, `Plan.reads_at_keys`). A
comparison that is written in a formula that is no rate reads its band, and so does a keyed read in
it: a keyed read by the time selects the entry of a key time from where the time enters the band of
the key time ([numerics.md](../language/numerics.md#the-band-rule)). A record has one reader
(`Reader.of`),
which its first read makes with its plan, and every later `read`, `report` and `Reader.history` of
the record shares it.

`Reader.history(key)` gives the pieces of any value that the manifest names. For a value that the
record keeps, it gives that history. For a value that the reader calculates, it fits one curve from
the reader's own values, with the tolerances of the run (`atol_factor` and `crossing` of the
manifest's `numerics`), as the recorder fits a formula. It cuts the curve at the check times of the
manifest, at the piece starts of the kept values that it reads, at the `side` entries of the rates
that it reads, at the corners of a `min` or a `max`, and at each change of a yes/no value. A check of
the fit allows the error that the rounding of what the value reads gives there. Where the fit still misses after the cuts that the record allows, the
value keeps the pieces before the piece that missed, and is `Unavailable` from there to the end of
its stretch. A report reads these pieces for its lag windows and for the
times that a value holds. `Reader.keys()` gives every value that the manifest names, in the order of
the record.

`napkin.report(record, program, configuration, paths, times, lags=None, options=(), *, table=None,
trails=True)` reads the same values and adds the unit, the label, the status display, the evidence
trail and the near-ties of each path. A report claims nothing that the record does not show. With
`trails=False` it builds no evidence trail: the text of `napkin run` and the central run of a study
show none.

**The evidence trail** of a value lists the parts that the value can read, with the records that
each part cites. It tells whether this run exercised each part. A part is exercised when it acted:

- a flow moved material
- an event started
- a trigger fired
- a stage committed
- a solver solved
- a value was read.

A part whose use the record cannot show has no answer (`exercised` is `None`). A rate that the
reader reads on the sides of its step reaches what it read on those sides, also through its formulas
and its keyed reads, and what the comparison bands read there (`Reader.reads`, `evaluated_name`).

**A reporting lag** (`napkin.Lag(shortest, longest)`, in hours) shows the mean of the history of a
value from `longest` to `shortest` hours before each time. Equal ends make a fixed delay. A lag:

- reads the pieces of the history with five Gauss-Legendre points in each piece;
- is `Unavailable` where its window begins before 0 h ([change 22](../design/decisions.md#change-22));
- is valid only for a number that a proof says never falls. For another value, the report gives the
  plain reading and a note that tells why.

```python
found = napkin.report(
    record,
    model.program,
    model.configuration,
    ['tunings_done'],
    [0, 8760],
    lags={'tunings_done': napkin.Lag(720, 1440)},
    table=model.table,
)
```

At 0 h the lagged value is `Unavailable`, because the window starts at -1440 h. At 8760 h it is
`2563.101358809935`. On the command line, `--lag tunings_done=1month..2months` gives the same lag.

## Breakpoints, checkpoints and resume

A breakpoint names a location of the compiled program: an event, a stage or a statement
(`napkin.program.checkpoint.Breakpoint`). It applies to every occurrence, or to one member or
occurrence. The engine stops before that location and gives a checkpoint
([change 15](../design/decisions.md#change-15)).

A checkpoint holds these parts:

- the stop: why and where the run stopped, which occurrence, and what runs next;
- the logical state of the run, and the record so far;
- the edits so far, and the saved state of the engine.

Its file starts with the line `napkin checkpoint 4`. It holds the program's file, the configuration,
the breakpoints, the stop, the edits and the saved state, in canonical bytes, and no copy of the
record or of the logical state: `loads` makes the run again from the saved state, which gives them
(`timeline/checkpoints.py`).

The saved state is the state of the run, as data (`timeline/saved.py`), with what the run changed of
its own plan (`RunPlan.run_state`; the plan of the program changes nothing): each occurrence that it
made, with its arguments, its start and its references, the definitions that its commits gave, the
allocations and the connections present at its endpoints. A restore declares the occurrences again
in the order in which the run made them (`RunPlan.declare_occurrence`) and reads the rest as data:
nothing runs again
([change 39](../design/decisions.md#change-39)). A state of another shape is refused by the name of the
part or the field that differs. A reader declares the occurrences that the trace of its record starts
in the same way.

To edit a run and resume it:

1. Run the program with the breakpoints. The result is a `Checkpoint`.
2. Call `checkpoint.edit(target, value)` for each change. An edit gives a live stored value a new value.
3. To resume in another process, save the checkpoint with `dumps`. Load it there with `loads`.
4. Call `resume(program, checkpoint)`. The result is the record, or the next checkpoint.

```python
import napkin
from napkin.engine.timeline import dumps, loads, resume, run
from napkin.program.checkpoint import Breakpoint
from napkin.program.record import Key

model = napkin.load_scenario('examples/reservoir')
stopped = run(model.program, model.configuration, [Breakpoint('operator.decide.step[0]')])
edited = stopped.edit(Key('reservoir', ('gate',)), 'OPEN')
record = resume(model.program, loads(dumps(edited)))
```

This run stops at 40 h, before the stage of `operator.decide`.

**Resume.** Use the same platform, program, engine version, numerical settings and seed. If you
resume without an edit, the record is the record of the uninterrupted run, bit for bit
([Reproducibility](../language/numerics.md#reproducibility)): every solver starts again at the
same points, from the state of its step, which a checkpoint saves with the rest of a step that a
moment kept and the decision of its segment, the switches at rest included (`continuous/loop.py`,
`Sparse.cut`, `Sparse.kept`), and with the rest of a segment of a moving declared solver that a
moment kept (`MovingDeclared.kept`). A stage that stopped runs again from its start. Its draws use
the same keys, so they are the same. A checkpoint of another program or another engine version is
refused with `CheckpointError`.

If the counted pieces exceed the budget at a breakpoint, the engine returns a budget failure.
Otherwise, it returns the checkpoint. The
[Python API](../python-api.md) tells how a `Session` uses checkpoints, and the
[command line](../cli.md) tells how `napkin play` uses them.

## The run store

The run store (`napkin/store.py`) keeps the record of each run on disk, so that a command does not run
the same run twice. It reuses only an identical request ([change 28](../design/decisions.md#change-28)):

- The key of an entry is a digest of these:
  - the canonical program
  - the configuration with its request (the horizon, the selected keys and the budget of pieces)
  - the engine code
  - the versions of Python, NumPy and SciPy
  - the machine, the processor and the NumPy CPU features.
- The order of the selected keys can differ. The store gives the manifest in the caller's order.
- A different horizon, selection or budget runs again, also a shorter horizon or a smaller selection.
- An identical request that reached its budget of pieces gives the same stored failure.
- A run that raises an exception stores nothing.
- A run with edits is not stored: a session that edits a run goes on from its checkpoints.

The store is off until a caller turns it on. `napkin run` and `napkin sample` turn it on, and so do the
catalogue tests and the maintainer tools. The engine, language and acceptance unit tests never use
it. The processes of a study use the store of the process that made them.

| Setting | Effect |
| --- | --- |
| `NAPKIN_STORE` | A directory for the store, or `off`. The default is `.cache/runs` in a source checkout, and `~/.cache/napkin/runs` (or under `XDG_CACHE_HOME`) for an installed package. |
| `NAPKIN_STORE_LIMIT` | The limit of the store in gigabytes, 4 by default. The entries used least recently go first. |

Each entry has a lock. A process that needs a run that another process runs waits for it, then reads
it. The thread settings of the linear algebra are not in the key. The last digits of a result can
depend on the processor, so an entry serves only the machine that wrote it.
`python -B -m tools.check --all --deep` runs three stored runs again and compares each with the store,
bit for bit.

## Studies

A study runs one program under several configurations (`napkin/engine/study.py`). A Monte Carlo study
(`napkin.monte_carlo`, `napkin/engine/uncertainty.py`) does these steps:

1. It runs the configuration in `median` mode. A central run that stops refuses the study.
2. It runs each sample in `sampled` mode. Sample k takes its seed from the SHA-256 digest of the
   text `seed|k`, where `seed` is the seed of the study. So more samples leave the earlier seeds
   unchanged.
3. A sample that stops refuses the study, with its index, seed and reason.
4. It summarizes each value at each time. For each draw that every sample made once at one site, it
   gives the rank correlation (Spearman) of the value with the draw.

`napkin/engine/estimators.py` holds the estimators:

- the mean, with Student's interval;
- an interval of a quantile from two order statistics.

`napkin/engine/expectations.py` applies them to the samples of each value. The
[command line](../cli.md) (`napkin sample`) prints what they give.

## Tolerances and reproducibility

The numerical settings of a run (`Numerics`) set these tolerances of the engine. The comparison
factor is `Numerics.comparison_factor`, the larger of `rtol` and `atol_factor`.

| Tolerance | Value | Where it applies |
| --- | --- | --- |
| Comparison band | `max(rtol, atol_factor) × max(scale, \|a\|, \|b\|)`: by default 1e-9 times the largest of the scale and the two operands | Every comparison of two numbers, in every evaluator ([change 29](../design/decisions.md#change-29)). |
| Conservation allowance | `atol_factor × scale` | The amounts of a frozen stock. A start value and the retirement of an occurrence's stock take the band of a residue ([change 37](../design/decisions.md#change-37)). |
| Integration accuracy | `rtol`, and `atol_factor` times the scale of each stock | The numerical methods ([methods.md](methods.md#integration-tolerances)). |
| Crossing tolerance | `crossing`, 1e-8 h | The window of a moment, from `crossing` before it to `crossing` after it, both included, and the time of a change of a trigger's condition or of a keyed read. An arrival at a bound is placed closer, at its root ([where a change is placed](../language/numerics.md#where-a-change-is-placed)). |
| Step cap | `max_step`, 1 h, or the `resolution` of the scenario | The interval at which a numerical method reads its conditions, and its field, inside a long step ([methods.md](methods.md#integration-tolerances)). |

No configuration sets the tolerances and the limits of the numerical methods themselves. They are
the constants of `napkin/engine/numerics.py`, with one name and one line of text for each
meaning. No other module of the engine writes a number that is no integer, but the plain numbers
of arithmetic and the listed numbers of mathematics, or an integer that it gives SciPy as a
setting, or the roundoff of a float (`tests/architecture/test_numerics.py`).

A declared `scale` can change only three things ([change 33](../design/decisions.md#change-33)):

- the outcome of a comparison inside its band
- the accuracy of the integration
- the choice among answers of a solver that are equally optimal for its nonflow unknowns.

A change of the display units changes nothing.

The scale of a value is its declared `scale`, or else 1 in its declared unit (1 mL for a value in mL). A
literal in the model is exact: it adds no floor to a comparison band, and the relative term of the
band still applies. The
[numerics page](../language/numerics.md) tells how a model declares a scale.

**Reproducibility** ([change 11](../design/decisions.md#change-11)):

- The same run is deterministic. The same code, configuration, seed and thread settings on one
  machine give the same record, bit for bit. So does a run that resumes from a checkpoint with no
  edit ([change 39](../design/decisions.md#change-39)).
- The process does not matter. Python gives a set of names another order in each process (the seed
  of the hash of its strings, `PYTHONHASHSEED`), and a set of objects the order of their places in
  memory. No such order reaches the record (its trace and its failure included), the file of a
  checkpoint, a report or an answer: where the engine walks a set, it walks it in the order of the
  names or of the program, and a value that a checkpoint saves keeps its order through a restore.
  Two processes write the same file for one stop, the same record for one run and the same report
  of a record. A checkpoint resumed in another process gives the record of the run that did not
  stop, and writes the file of that run at each later stop (`tests/engine/test_checkpoint_bytes.py`).
- Anything else agrees within the stated tolerances, not bit for bit:
  - a sample alone or in a batch
  - another platform
  - other thread settings
  - a solver formed fresh against a kept one.
- A threshold that sits at a tolerance boundary can fire differently across those settings. The
  trace marks such a decision as a near-tie.
- A draw is keyed by the seed, its site and its owner, never by its place in a stream. The key is
  the first 64 bits of the SHA-256 of `seed|site|owner`. So a branch that is not taken, an extra
  read, a report or the step length of an integrator moves no draw.
- A sum over a list adds in a pairwise tree of a fixed shape (`napkin/engine/timeline/trees.py`). Its bits depend on
  the present values only. The language promises no order of a sum over a list.

A change of the numerical core is compared with the build before it by classes of difference.
[CONTRIBUTING.md](../../CONTRIBUTING.md) gives the rules under "Comparisons of a change of the
numerical core". A refactor that changes no arithmetic keeps the bits ("Refactor comparisons" in the
same file).
Agreement of two builds is no proof of the mathematics: [verification.md](verification.md) tells how
the tests check it.

## When a run stops

A run that cannot continue stops with a named failure. Its record holds the histories to the time of
the stop and the failure as the last trace entry. The engine never gives a different answer in place
of one that it cannot calculate.

**A run stops only at a time that it reaches.** Between moments, a method that moves evaluates its
rates at states that the run does not reach: the trial states of a step of the solver, and the states
past an event that ends the step. An evaluation that fails there does not stop the run. The loop
makes the step shorter, and a step that is not longer than the crossing tolerance goes on the line of
the rates at its start, to the first time on that line at which the rates have no value
(`loop.accept_step`). An event on that line ends the step, as on a step of the solver: a switch that
the line meets changes at its root, and at the root the switch takes the side to which the motion
goes ([the band rule](../language/numerics.md#the-band-rule)). The run stops with the kind
`evaluation` only at a time that it reaches where a formula of the side in force has no value: the
first such time, within the crossing tolerance, as for a step that no solver made
([methods.md](methods.md#sparse)). The record gives each value before that time and `Unavailable`
after it. For example, `1 L/h * sqrt((tank.level - 1000 L) / 1 L) if tank.level >= 1000 L else 0 L/h`
on a tank that falls through 1000 L takes 0 L/h from the root on, and the run goes on. The same
square root with no switch stops the run just after the root, where the level is below 1000 L. This
is also true where no step of the solver reads the formula, as in a pipe from SOURCE to SINK: a
search that reads formulas at times ahead of the run (the change of a switch, a contact, a key) sees
up to the first time at which a formula has no value, and ends the step there or before
([methods.md](methods.md#branches-and-the-comparison-band)).

**A negative setting.** A directed flow, a leg and an endpoint each have separate bands for
`request >= 0` and `capacity >= 0` ([change 48](../design/decisions.md#change-48),
[change 50](../design/decisions.md#change-50)). This includes a flow or leg from `SOURCE` to
`SINK` ([change 51](../design/decisions.md#change-51)). A route tests only its capacity.
A negative setting within its band counts as zero. A breach below the band stops the run with
`bad_setting`. For a tank rising from 0 L at 1 L/h, `(5 L - tank.level) / 1 h` as a request
with a band of 10⁻⁹ L/h breaches at 5 h + 10⁻⁹ h. As a capacity on a tank of scale 1000 L,
the same formula has a band of 10⁻⁶ L/h and breaches at 5 h + 10⁻⁶ h.

The moving methods check settings at multiples of the [step cap](methods.md#integration-tolerances)
and at the interior extrema of supported clock polynomials on the selected branch. At the first
contact of a step, the check includes the incoming branch through the contact, even on a retry.
A later switch to a valid value cannot hide an earlier breach, however close it is: a request
`(c - 5e-9 h - t) * 1 L/h / 1 h` up to a switch at the time c stops the run at c − 4 × 10⁻⁹ h. A side
of a switch that fails only where the program has already left it stops nothing. Other formulas,
including polynomials in a stock level, can dip between reads. Choose a cap shorter than the dip.

The first float time of the breach on the accepted trajectory gives the stop time. When a search reads another flow past its first invalid setting, `first_change`
limits the search to the readable interval. The run can still reach an earlier event. If the
breach stands, the record ends at the time in the failure message and keeps the earlier history.
These checks apply even when the record omits the rate.

At 0 h the run checks the first allocation before a stage or step, even at a zero horizon.
If it fails, all actual rates are unavailable. A successful zero rate reads zero.

**The rates at the time of the stop.** A record that stops at a time holds the rates of the last
complete allocation at that time, on every method. If a stage commits new settings and the next
allocation fails, the record keeps those settings, and the rates from before the stage. It keeps no
rate of the failed allocation, not even of a flow that the engine had already served. If the
allocation completes and the run stops later at the same time, the record gives its rates. For
example, a stage at 1 h raises a meter from 2 L/h to 4 L/h and sets another flow to −1 L/h. The run
stops at 1 h, where the meter requests 4 L/h and delivers 2 L/h.

The failure entry gives the words of the failure (`detail('message')`) and its kind
(`detail('kind')`): the name of the rule that stopped the run. A contact that misses its targets
(`contact_residue`) also gives what it found (`placements`), a frozen occurrence the flows that
move its stocks (`violations`), and a declared solver that cannot answer (`solve_failed`) the name
of the failure of the solve and the step that stopped (`solve`, `step`;
[solver.md](solver.md#failure-names)). In the engine, the failure is a `SimulationError`
(`napkin/engine/failures.py`) with the same kind (`kind`) and with what it found (`details`). A test
reads the kind and the details, not the words.

A part that the engine does not run is a failure too, of the kind `outside`, with the part and the
reason. Where the plan refuses the part, the run stops at 0 h, and its record holds no history and
only the failure (`run.refused`). Where the run first reads the part as it goes (a stage), the run
stops there, with the record so far. A configuration that the program cannot take is not a failure
of a run: `run()` refuses it (`ConfigurationError`).

A check of the engine on its own work that fails raises an `InternalFault`, a defect of the engine
that only the boundary of a run takes: a run that meets it stops with a failure of the kind
`internal` (`Run._go`), and `methods_for` and `napkin.dynamics` let it leave as it is. The boundary
gives a record and raises no failure of the run: where it cannot make the histories to the failure,
also where the commit of the arrival there meets a failure of its own, the record holds the failure
alone (`alone`). Where the
plan finds it (a part that the check of the program passed, but that the plan cannot read), the run
stops at 0 h, as for a part that the plan refuses (`run.refused`). The engine asserts nothing (no
`assert` and no `AssertionError`), and it raises a `ValueError` only where a public function
refuses an argument (tests/architecture/test_failures.py).

The kinds (`failures.KINDS`):

| Kind | Cause |
| --- | --- |
| `outside` | The engine does not run a part of the program, or the part has a type error that the check of the program does not find. The plan refuses it at the start, or when the run first reads it. |
| `method_cannot_hold` | A method cannot hold a connected set: the configuration chooses it for the set, or the set meets a limit of the method as the run goes. |
| `priority_flow` | A priority at an endpoint names a flow that is not a flow of that endpoint. |
| `two_writers` | Two solvers name one value in their solve_for. |
| `two_solvers` | Two solvers meet in one calculation that the check of the program does not follow: a read through a where, a by, a lookup, a rate or a setting of a flow, a read of the members of a dynamic collection, a bound of a store that a solver determines, or a flow that an occurrence connects when it starts. One solver must own the joint decision. |
| `member_twice` | A literal of a collection names one member two times. |
| `not_stored` | A read of a stored value (`elapsed`) names a path that is no stored value. |
| `rate_relation` | A request or a capacity reads a rate or a result that depends on it: a relation between rates needs a declared solver. |
| `moving_read` | A connected set of stores reads a rate or a result of a declared solver whose answer moves between moments, and the engine does not integrate the two sets together. |
| `reversed_range` | The lower end of a range is above its upper end. |
| `assertion` | An assertion of the program does not hold. |
| `reads_itself` | A value reads itself: a starting value, a formula or a comparison scale. |
| `read_too_early` | A value is read before it has a value: a rate before its flows settle, or a result before its first solve. |
| `outside_range` | A value is outside its range: at the start, after a write or after a move. |
| `past_bound` | The flows move a store past one of its bounds by more than its tolerance. |
| `not_finite` | A value, a state or the amount of a write is not a finite number. |
| `bad_setting` | A request or a capacity is below zero or is not a number, or a request is not finite. |
| `bad_amount` | A move takes an amount that is below zero or is not finite. |
| `bad_duration` | A delay or the time of a reset is not a duration of zero or more. |
| `type_error` | A statement meets a part of the wrong type as the run goes: an assignment to what is no value, or a start of what is no event. |
| `evaluation` | An expression cannot be evaluated, for example because of a division by zero, or a read of a collection finds no member: `min` or `max` of an empty collection, or a keyed read below its first key. |
| `no_moment` | A read asks for the mean or the standard deviation of a distribution that has none. |
| `no_outcome` | No eligible outcome of a categorical draw has a weight. |
| `switch_draw` | A switch draws from a distribution that is not categorical. |
| `frozen` | A write, a move or a flow changes a store of a finished occurrence, which is frozen. |
| `retirement` | An occurrence finishes while a store of its own holds more than the band of a residue of the store at zero. |
| `occurrence_limit` | An event starts more occurrences than `max_occurrences` allows, or more active occurrences than `max_active` allows. |
| `round_limit` | At one time, the run makes more rounds, or more segments of no length, than `max_rounds` allows. |
| `evaluation_budget` | A method evaluates its rates more times than `max_evaluations` allows. |
| `fit_limit` | The fit of a value over a step needs more cuts than the record allows. |
| `record_budget` | The history needs more pieces than the budget of pieces: the record stops at the last check that fits. |
| `chattering` | The rates switch back and forth at a bound: held there, they move the store off, and free, back past it; or the steps of the solver stay shorter than the crossing tolerance. |
| `sliding_undetermined` | Several switches rest at the same time, and their average rates have no unique answer: the equivalent control is not well conditioned, or one of its alphas is outside 0 to 1. |
| `integration_failed` | The integrator cannot make its next step. |
| `no_progress` | The first event of a segment of the integrator is at its start: the run cannot go on. |
| `transfer_uncertified` | The engine cannot certify the amount that a curved rate moves over an interval. |
| `contact_uncertified` | The engine cannot certify the first instant at which a comparison holds. |
| `strict_threshold` | A strict threshold on a value that changes continuously has no first instant. |
| `contact_residue` | A contact puts a store on its bound or on a threshold, and the level of its method misses that level by more than the comparison band of the store. |
| `sharing_undefined` | Local sharing has no answer that the spec defines: a request at an endpoint that a route meets. |
| `sharing_undetermined` | Rule E of local sharing has more than one answer, none of them the greatest, and one class at each endpoint gives none; or it has no answer; or a part is too large for its exact search, and its sweeps reach no state of rule E. |
| `solver_language` | The problem of a declared solver has a form that its constraint language does not have. |
| `solve_refused` | The solve library refuses the problem of a declared solver as the run makes it. |
| `solve_failed` | A declared solver cannot give the answer of its selection order. |
| `internal` | A check of the engine on its own work fails: a defect of the engine, not of the program. |
