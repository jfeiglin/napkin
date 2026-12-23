# The six methods

Each connected set runs on one of six methods. A method implements the operations of
`Way` in `napkin/engine/timeline/way.py`. Every method takes the same constructor arguments
`(run, sets, values, t, keys, saved)`.

- `begin` starts the instance. `retire` removes one of its sets.
- `level_at`, `rate_at` and `linear` read a stock, a rate and a stock's line within the current window.
- `allocation` gives a numeric answer in row order. Each flow has one primary value
  (`Flow.primary` names its signed or directed rate, or its served fraction). A network with legs
  also supplies the physical rate of each connection. A declared solver supplies its results.
- `peek` gives the time of the next event. `step` commits that event. `timing_events` lists the
  contacts that the method located and `snap` puts them on their bounds.
- `cut(t)` commits a segment through the moment at t. A method that moves can keep the rest
  of a step that the moment leaves unchanged (`MovingTransfers.outlasts`).

`Way.answers_at` names the rows of an allocation. `Ways.publish` gives them and their endpoint
totals to `Run.share`. A partial update on held lines includes unchanged neighbours in those totals.
`Recorder.anchors` starts the selected rate histories at accepted allocations. A trial or a read
cannot publish a rate. For field readers outside simulation (`napkin/engine/field.py`), Sparse and
Component also give the stock derivatives at a state through `rates(t, y)`. This leaves the instance
as it was and spends no evaluation budget.

### Installation and recording

`Ways.build` installs groups in dependency order through the method registry (`ways.WAYS`).
`Ways._enrol` binds the same schedule when installing a new instance and restoring one from a
checkpoint. Each schedule determines when a moment receives its rates and history.

| Schedule | Methods | At a moment |
|---|---|---|
| `HELD` | Family, Lines, Declared | A sharing starts lines. Their rates hold until the next change. |
| `EAGER` | MovingDeclared | Solve and prepare the incoming history before a stage can change its inputs. |
| `DEFERRED` | Sparse, Component | Sample the incoming rates and book transfers. Keep the curve until the step ends or its accepted prefix is needed. |

`HeldLines` owns line reads, contacts and held transfers. `MovingTransfers` owns the producer
window, integrator setup and accepted step, including retries and the setting watch. The solver
code shared by Declared and MovingDeclared lives in `_DeclaredSolver`. Each of these two methods
uses only its own trajectory implementation. A checkpoint saves the paths declared by `Way.state`.
The codec in `timeline/saved.py` keeps the old empty line fields of moving solvers in their original
positions.

The engine terms on this page (connected set, segment, residue, switch) are defined in
[README.md](README.md#engine-terms). The other terms are in
[the terms of the language](../language/README.md#terms).

## How the plan chooses a method

`Plan.connect` (`napkin/engine/timeline/plan.py`) makes the connected sets. A rate "moves" when a
request or a capacity reads a moving stock or the time, through formulas, reductions or dynamic
reads. The method of a set depends on the other sets that it meets, so `Ways.placed`
(`napkin/engine/timeline/ways.py`) gives each set its method, by these rules, in this order:

1. A set that a declared solver owns runs on Declared. When its problem reads a moving stock or the
   time, it runs on MovingDeclared. When it reads a rate or a result of another set that moves, it
   runs on MovingDeclared too.
2. A pipe with no stock at either end runs on Sparse when its inputs move, else on Lines.
3. A set whose rates do not move runs on Family when it has one directed flow and no endpoint
   settings. Any other such set runs on Lines.
4. A set whose rates move runs on Component when all its flows are directed (no route, no flow with
   legs) and no keyed read or dynamic read that it reads moves, at any size and with any endpoint
   settings. Each of its segments takes a closed form where one holds, and the integration loop of
   Sparse runs the others ([Component](#component)). A closed form holds each read as one number
   through its segment. A dynamic read moves when what its members project moves, for example the
   actual rates of the flows of an endpoint (`Plan.dynamic_moves`).
5. Any other set whose rates move runs on Sparse.

An endpoint setting is a capacity or a request of an `outflow` or an `inflow`, or a stage statement
that sets one (`Plan.settled`).

`plan.choose` holds these rules. A configuration can choose one method for a run instead
(`Configuration.method`, [python-api.md](../python-api.md#the-method-of-a-run)). A method that the
configuration chooses may not be able to hold a set (`plan.holds`). One more limit is known only from
the sets together: MovingDeclared cannot hold a set whose rates a set of stocks reads. `Ways.placed`
gives these refusals as results. The run raises them, and `methods_for` reads them.

A moment builds a set again when one of these changes it (`ways.py`):

- a flow that joins or leaves;
- a stage that writes a value that a rate reads;
- a rate of another set that changes.

The new set can have another method. Every other set continues in its instance.

This package has one set of each method. Its `units.json` declares the litre:

```json
{"L": {"kind": "volume", "dimensions": {"volume": 1}, "scale": 1}}
```

```scn
scenario "Six methods"
    horizon 10 h

pipe:
    water: L = 20 in [0, 20]
    flow drain: this.water -> SINK
        request = 3 L/h

junction:
    water: L = 20 in [0, 20]
        outflow.capacity = 4 L/h
    flow a: this.water -> SINK
        request = 3 L/h
    flow b: this.water -> SINK
        request = 3 L/h

tank:
    water: L = 20 in [0, 40]
    flow leak: this.water -> SINK
        request = formula(this.water / (5 h))

basin:
    west: L = 20 in [0, 40]
    east: L = 0 in [0, 40]
    flow level: this.west <-> this.east
        request = formula((this.west - this.east) / (5 h))

provider:
    store: L = 30 in [0, 30]
    flow serve: this.store -> SINK
        request = 4 L/h
    plan = solver:
        solve_for:
            this.serve.actual_rate
        constraints:
            this.serve.actual_rate <= 2 L/h

mover:
    store: L = 30 in [0, 30]
    flow serve: this.store -> SINK
        request = 4 L/h
    plan = solver:
        solve_for:
            this.serve.actual_rate
        constraints:
            this.serve.actual_rate <= this.store / (10 h)
```

The plan lists each set with its method:

```python
import napkin
from napkin.engine.timeline import Plan

model = napkin.load_scenario('six')  # the folder of the package
for found in Plan.of(model.program, model.configuration).sets:
    print(found.way, found.moves, found.flows)
```

| Entity | Method | Why |
| --- | --- | --- |
| `pipe` | Family | One directed flow, a constant request, no endpoint settings. |
| `junction` | Lines | Two flows share an endpoint with a capacity. |
| `tank` | Component | The request reads the moving stock. |
| `basin` | Sparse | The request moves, and the flow is a route. |
| `provider` | Declared | A solver owns the flow, and its problem reads nothing that moves. |
| `mover` | MovingDeclared | The solver's constraint reads the moving stock. |

The `found.way` of a MovingDeclared set is `declared` with `found.moves` true.

## Family

`napkin/engine/timeline/family.py`. All sets of one directed flow whose rates do not move run
together, as rows of arrays. Such a flow asks `min(request, capacity)` from moment to moment, so its
stocks are straight lines.

- `begin()` evaluates the rates of every row as columns and starts their lines.
- `peek()` and `step()` take, in time order, each row whose stock reaches its bound. The stock is put
  exactly on the bound, and the flow stops.

A formula that the members of a template share is evaluated once over the rows. The recorder takes
exact pieces at each change of a line.

## Lines

`napkin/engine/timeline/lines.py`. A set whose rates do not move runs on one network
(`napkin/engine/timeline/network.py`), with any number of stocks. Its rates hold from moment to moment, and each
stock is a straight line.

- Local sharing at an instant (`network.Instant.settle`) gives the rates that hold just after the
  instant. A stock stays on a bound while its sharing keeps it there.
- A stock on a bound, and an endpoint of two connections or more with a capacity or a request, join
  their connections in a coupled part. Only the connections that can carry a rate at the instant
  count (`network.carrying`): a connection with a capacity of zero, its own or that of an endpoint,
  and a leg that requests zero, are in no part and carry nothing.
- A moment solves again only the coupled parts that a change reaches:
  - the flows at the stock that met its bound
  - the flows whose requests or capacities changed
  - the stocks that left a bound.
- A part has a closed form where one holds (one flow, or groups in supply order). Groups in
  supply order hold flows with legs too: such a flow meets a group through its one leg there, and
  its other legs carry the same fraction of their requests. A part with a route, with a flow
  with legs in a group that also supplies an empty stock, or with a request that is no claim (above
  zero, at or below the smallest normal float), has no closed form. Else rule E gives its
  values by its general path (`sharing.share`, `sharing.general`;
  [change 36](../design/decisions.md#change-36)): each point shares by its own allocation, and a flow
  gets the least offer of its points. Sweeps of the points reach the one fixed point of a part with
  no route and no cycle; any other part goes to an exact search of its fixed points. Where it finds
  several, the part takes the greatest, else the one that one class at each endpoint gives; a part
  too large for the search takes the state that its sweeps reach. Each of these answers has a note
  in the trace. A part with none of them stops the run by name (`sharing_undetermined`).
- Sometimes every flow is directed and rigid, and no endpoint has a capacity or a request. Then a
  moment solves only the groups downstream of the change, upstream first. A flow is rigid where its
  capacity gives at most its request at every state (`Plan.rigid`): a capacity that names the request
  (`formula(this.use.request)`) or repeats its formula, or a capacity at most the request where both
  hold between moments (captured values or inputs).

A ring of empty stocks that feed one another, or of full stocks that pass room around, can carry a
rate around it. Where its flows have a capacity, the part takes the greatest such rate, with a note in
the trace. Where they have none, any rate holds and none is the greatest: the run stops and names the
stocks and the flows (`sharing_undetermined`). A request at an endpoint that a route meets has no
answer either (`sharing_undefined`).

## Component

`napkin/engine/timeline/component.py` gives one connected set whose rates move and whose flows are
directed. It is Sparse (below), with one difference: at the start of each segment,
`kernels.Classifier` reads the structure of the segment, and where it proves one of two closed forms,
that form gives the segment, with no step of a solver (`ComponentWay._closed`):

1. **Affine.** When every rate, request and capacity stays constant through the segment, those of the
   endpoints that its flows meet too, each stock is a straight line, exactly. The rates of the line
   are those that local sharing gives at the start of the segment, so an endpoint capacity that binds
   there binds through the segment.
2. **Compartments.** When the moving stocks form a positive linear system of compartments, and no
   endpoint that the flows meet has a setting, the segment is the matrix exponential of the system
   (`kernels.MatrixExponential`), exactly. A stock whose rate reads no stock is a line. No size of
   the system decides it: the closed form holds at any number of stocks, as its mathematics does
   (its cost: docs/design/measurements.md).

A rate that reads only stocks that stay constant is constant. A stock stays constant where no flow
that meets it can carry (`Classifier.carriers`). A flow whose rate is proved zero carries nothing,
unless local sharing raises it: an empty stock passes on what its outflows ask, a full stock what its
inflows ask, and the request of an endpoint raises the flows that it meets.

A stock on a straight line can drive the rate of another stock. The sign check includes those
drivers, even when their own rates are constant. A descending driver without a bound at zero can
make a directed request negative. Where the sign cannot be proved for the segment the integration
loop checks the request along the trajectory. The proof of a zero lower bound also requires an
inward or zero rate at zero, whatever the inventory tolerance.

The exponential uses a scaled constant column and the corresponding weight in the initial vector.
A block with zero initial velocity keeps its initial levels exactly.

A closed form moves no stock that the segment holds on a bound (`kernels._moves_held`). A segment
holds a stock with a flag, and local sharing reads the flags at each time of the segment: they give
each rate of the record. A closed form that moved a held stock would have the right levels and a
flag that holds no more. The loop integrates such a segment, and ends it where the stock leaves the
band of its bound ([Sparse](#sparse)). The next segment starts with the stock free, and can be a
closed form. In a chain of linear compartments of which only the first holds something at the
start, each other stock starts on its lower bound: the loop integrates until the first of them
leaves the band of its bound, and one closed form gives the rest of the run.

A closed form of compartments takes each flow at its own form, and keeps the shares that local
sharing gave at its start. At a held stock, local sharing clips the flows, or a pull or a push
raises one to its capacity, and where a flow there moves with the state, the shares move too: the
stock keeps its level, but its flows deliver other rates. So no closed form of compartments holds
where local sharing gives a flow at a group of held stocks another rate than it asks, bit for bit,
and a flow at that group moves (`kernels._shares_held`). The held stocks that a flow joins are one
group, as a pull or a push passes through a held stock. The loop integrates such a segment. Where
each flow at the group carries what it asks, the zero rows of the group balance what its flows ask
at every state of the segment, and the closed form holds. An affine segment keeps the rates of its
start, and the flags hold a stock only where its rate is zero there, so it moves no held stock.

A closed form ends at the horizon or where a stock reaches a bound. A moment of the run that does not
change the set keeps the rest of the closed form, as it keeps the rest of a step of the loop, a later
moment inside it leaves the set as it stands, and a run resumed from such a moment does the same
(`Sparse.cut`, `Sparse.stands`, `Sparse.kept`). The next segment starts from the state at the end of
the closed form, with its decision where no contact ends the closed form there (`Sparse.step`).
Else the integration loop integrates the segment, as on Sparse: with the field of Sparse, its local
sharing at the bounds (`network.Instant.settle`), and the rules of the loop (`continuous/loop.py`).

The closed forms read the formulas of a component with one generated program
(`napkin/expressions.py` `compile_program`). Where a closed form reads a formula that has no value
there, on a side that a rate does not take, the loop integrates the segment.

## Sparse

`napkin/engine/timeline/sparse.py`. A set whose rates move runs here when it is no Component, with
any number of stocks ([change 3](../design/decisions.md#change-3)). Sets whose settings read the moving rates of
another set integrate together, level by level.

- The state is the vector of its stocks. Its rates at a time and a state are the local sharing of the
  network there (`network.Instant`).
- Where rule E gives a part a state with a note, the trace shows the note at the start of the segment,
  with the rates that the segment starts from: an entry `settle` of a flow of the part. A note that
  the trace shows at a time does not show again at that time (`Sparse._noted_sharing`). The steps
  inside the segment do not show notes. Component does the same.
- SciPy's Radau integrates it, with the sparse pattern of its Jacobian.
- The flags of the bounds hold through a segment. A segment ends where a stock reaches a bound, where
  a stock leaves a bound, or where a keyed read selects another member, or none below its first key.
- A moment or an event inside the band of a switch that the step through its time held on a side
  leaves that side to the segment that starts there where the step continues the motion of the
  switch, also where the moment builds the set again, and the switch changes at its root
  ([Branches](#branches-and-the-comparison-band), `Run.hold_sides`). Where the moment stops or turns
  the motion, the segment starts on the band. A stock that moves toward its bound inside the band of
  the bound has the same rule ([Bounds inside a step](#bounds-inside-a-step)). Component and
  MovingDeclared do the same.
- A step ends where local sharing changes which limit binds (`Sparse._kinks`): where the rates meet a
  capacity, a request or a floor of a flow, or a capacity or a request of an endpoint that several
  flows meet, after they were away from it by more than its band. The rates are continuous there and
  have a kink. The engine reads which limits bind where the step evaluated the rates (at its start, at
  its nodes and at the reads of the step cap), places the first arrival at its root
  (`locate.first_change`), and takes the step again from its start to the kink, so that no piece of
  the record of a flow spans it. The segment goes on with its decision. By the band rule, a limit
  that the rates meet at the start of a step makes no event there, and one that they meet for hours
  ends no step ([numerics.md](../language/numerics.md#the-band-rule)). Where a request that is a line
  on the clock meets a hard limit that is a line on the clock, the time is exact
  (`MovingTransfers.capacity_turns`). Component does the same on the loop.
- A failure of the solver stops the run, and so do 1,000 accepted steps in a row each shorter than
  the crossing tolerance (`chattering`).
- A trial state of a step never stops the run (`loop.accept_step`). Where the rates have no value at
  a state that the solver tries, the step is made again from its start, half as long. A step that is
  not longer than the crossing tolerance and still fails goes on the line of the rates at its start
  (`loop._line`): the state at the time t is y0 + (t − t0) f0. It ends at the first time on that line
  at which the rates have no value, which the engine halves to as for a step that no solver made
  (`locate.first_change`), or at its own end where they have a value there. No trial state of the
  solver is on the line, and its books and its record are those of the rates at its start
  (`CollocationRates.line`). Its events end it as they end a step of the solver, so a switch that
  the line meets changes at its root ([Branches](#branches-and-the-comparison-band)). Where no event
  ends the line before a time at which the rates have no value, the run arrives there, and the next
  step, which has no rates at its start, stops the run (`loop.rate_failure`): with the kind of its
  failure, `evaluation` where the failure has none. A difference of the Jacobian next to a state at
  which the rates have a value takes the side of that state that has one
  (`scipy_adapter.Sided`). Component and MovingDeclared do the same.
- A step that no solver made (a set with no stocks, a closed form of Component) ends at the first
  time at which the network gives no rates (`Sparse._valid_end`). The engine reads the rates of such a
  step only for the record. Where the record fits them from samples, the first sample that has no
  value starts the search; one read at the end of every such step does too, as the last node of a
  step of the solver is at its end, so it sees a rate that loses its value after the last sample,
  and a rate that the record composes from the histories of what it reads (`Sparse._composed`). The
  engine halves to the first time that a float holds at which the rates have no value
  (`locate.first_change`), and fits the span before it one time. The side that the own contact of the
  step leaves may have no value at that contact, which the engine knows to within the crossing
  tolerance: a failure that close to it is the contact, and the step keeps its end. A contact that
  joins a moment on the clock less than that tolerance after it carries the step to the time of the
  moment (`Clock.within`). That extension is the moment, not a span of the step: where the rates of
  the step have no value on it, the record ends them where they have one, as at the contact itself
  (`Sparse._incoming_rows`), and the next step starts at the moment, with the decisions made there.
  A stage of that moment reads the rates of the arrival, so it reads the side that the contact
  leaves, which may have no value there: a read of such a rate stops the run (see the next item),
  and a stage that reads nothing of it does not. Else the run
  arrives at the time of the failure, and the next step, which has no rates at its start, stops the
  run as a step of the solver does (`loop.rate_failure`): with the kind of its failure, `evaluation`
  where the failure has none. A rate that has no value only between two samples, or only inside a
  step that the record composes, is not seen, as between the nodes of a step of the solver.
- A set whose answers a read of the moment gives publishes them where the run arrives at a moment
  (`Ways.opening`), and, in a moment that an event makes, after the first settling, where the set
  decided (`Ways.sample`). A failure of their evaluation there is held (`reads.Held`): a read of
  one of them stops the run with it, and an answer that no read takes fails nothing, as the side that
  the own contact of a step leaves, at that contact. A checkpoint keeps the failure.
- A set that follows another (a set with no stocks that reads a rate or a level that moves) reads the
  instance that it follows at each evaluation (`Sparse.following`), which a restore of a checkpoint
  replaces (`Ways.replace`).

## Declared

`napkin/engine/timeline/declared.py`, `DeclaredWay`. A declared solver owns the set. Its problem reads
nothing that moves, so its answer holds between moments, its rates are constant and each stock is a
line. The problem is solved once in a round, after the stages commit. A problem equal to the last one
is not solved again. Each solve is a `solve` entry of the trace.

The former keeps the last problem that it formed at a state that the way accepts, and the last
that it formed at a trial state, each with what it was formed from: the flags of the stores, the
branches of its region, the structure of the plan and each value that it read of the run. A problem
holds no time: an expression of the problem that reads the time `t` reads it as one of these
values. When the way asks for a problem, the former reads those values again, at the time of the
ask (`Former.same`). Where each is the same, the problem is the last one, and it is not formed
again. So a problem that does not read the time serves at each time at which its values are the
same, and a problem that reads the time serves only at its own time. This occurs most on
MovingDeclared, whose integration loop asks for the field at each trial state.

A set that a moment makes again has a new former. A set that leaves gives its last problems to the
run (`Ways.leave_problem`), and the new set of the solver that the same build makes takes them
(`Ways.left_problem`, `Former.adopt`) where it is made from the same set: the same stores, flows and
names (`plan.Connected`), the same classes of priority at its endpoints, a region on the same
defined rates, and no change of the plan since the old former was made that can change a problem (a
definition, an allocation of an endpoint, or new members of a dynamic collection that the old former
read). The new set then asks `Former.same` as for a problem of its own. A build drops the problems
that it does not take, and a checkpoint holds none. So a set that each firing of an event makes
again, and whose problem reads nothing that the firing changes, forms its problem one time.

A stock that reaches a bound is put on it, and the problem is solved again with the row of that
bound. A stock whose answer moves it away from its bound is released at once, and the problem is
solved again without the bound (`DeclaredWay._settled`). [solver.md](solver.md) tells how the solver
selects its answer.

## MovingDeclared

`napkin/engine/timeline/declared.py`, `MovingDeclared`. The problem of the solver reads a moving stock
or the time, so its rates follow the state. The integration loop integrates the stocks
(`continuous/loop.py`), as on Sparse. Its field is the answer of the selection order at each trial
state of a step, by the solver of the set. The engine does not trace these trial solves.

- The flags of the bounds hold through a segment. A held stock moves at the rate that the departure
  comparison gives it away from its bound (`MovingDeclared._moving`). A segment ends where a stock
  reaches a bound, where a held stock leaves the band of its bound, or where a comparison changes
  branch.
- A moment of the run that does not change the set keeps the rest of the segment, by the rule of
  Sparse (`MovingTransfers.outlasts`: the segment goes on past the band of the moment, and no contact
  of the set is due in that band). The moment books and records the segment through its time before
  its stages (`Ways.accept_incoming`), since the record solves the problem again and a stage can
  write what the problem reads; the stocks stand at their levels on the segment there
  (`MovingDeclared.cut`). No new curve starts at the moment, so the course of the set holds, and a
  checkpoint there saves the rest of the segment as plain data (`MovingDeclared.kept`). A moment that
  changes what the problem reads builds the set again (`Moment._region`). The new set keeps the side
  of each switch that the segment held within its band where its motion continues, as Sparse does.
  The motion comes from the rates of the branches of the problem at the moment, which the set reads
  with the problem of the moment and puts back after (`MovingDeclared._switch_field`,
  `MovingDeclared._trial_reads`).
- The engine finds each event on the dense solution of the step, and solves the problem there with
  the new flags.
- A segment also ends where a request that is a line on the clock meets a hard limit that is a line
  on the clock (`MovingTransfers.capacity_turns`): the answers have a kink there, and the record fits
  the answers of each segment, so no piece spans it. A kink of the answers at another time is inside
  a piece, within the tolerance of its fit. The tolerance of the fit of an answer (the actual rate of
  a flow or a result of the solver) is the larger of two values: the tolerance of the record for that
  value (`atol_factor` times its own scale), and `HIGHS_FEASIBILITY` (1e-7, the precision of an answer
  of the solve library) times the larger of its own scale and its size at the start of the fit
  (`MovingDeclared._pieces`). With the default `atol_factor` (1e-10), the second is the larger. The
  record checks each answer against it between the points of each piece (`record.fitted`). As for
  each value that the record fits, the check also allows `FIT_RELATIVE` (1e-12) times the largest size
  of the answer in the piece, and the error that the spacing of a float time gives.
- The rules of the loop hold: where an evaluation fails at a trial state, the loop makes the step
  shorter, and a step not longer than the crossing tolerance goes on a line ([Sparse](#sparse)); the
  step cap reads the field inside a long step; the stall rule and the progress rule stop
  the run.
- Past its switch, a branch that the segment holds can have no answer: a limit `<= fmax(0 L/h, x)`
  held on `x`, where `x` falls below zero. At such a trial state, the program's own branches answer
  (`MovingDeclared._trial`), as the request that the program writes does past its switch. The step
  goes on, and the segment ends at the switch, which the engine finds on the step.
- The answers of the solver are not averaged: where the state would rest on a switch, the run stops
  (`method_cannot_hold`).

Each evaluation of the rates is a whole solve. The set has no limit of size: each evaluation counts
against `Numerics.max_evaluations`, as on Component and Sparse, and a run that passes it stops with the
failure kind `evaluation_budget`.

A problem that reads a rate or a result of another set that moves follows that set
(`MovingDeclared.following`):

- A segment ends at the end of the next step of each set that it follows, or before. Its trial states
  read the rates of those sets on their steps.
- Where a segment ends at the end of such a step, and at no event, the answer there is not traced. The
  next segment starts from the state there, as after a cut. The solver of the next segment starts with
  the last step of the loop (`loop.solver`).
- A set of stores that reads the rates of a moving solver stops the run with the failure kind
  `moving_read` ([known issues](../known-issues.md)).

## Integration tolerances

| Method | Absolute tolerance of a stock | Relative tolerance |
| --- | --- | --- |
| Component, Sparse, MovingDeclared | `atol_factor` times the scale of the stock | `rtol` |

The scale of a stock is its declared `scale`, or else 1 in its unit.

**The step cap** is `max_step`, 1 h by default, or the `resolution` of the scenario:

| Method | What the step cap does | Where |
| --- | --- | --- |
| Component, Sparse, MovingDeclared | The interval at which the engine reads the conditions and the field inside a long step. It does not limit the steps of the solver. | `loop.Cap`, `loop.reads` |

The control of the error of the solver decides its steps. Inside a step longer than the cap:

1. At each half of the cap, the engine compares the field with the rate of the dense solution
   (`loop.departure`). Their difference times the step must be inside the solver's tolerance. Else
   the engine does not use the step, and tries again from its start with a shorter limit. The engine
   reads at each half of the cap on the clock of the run, so a resumed run reads at the same times.
   It compares the stores that no bound holds, and each held store that the field moves off its
   bound there; on MovingDeclared, also the amount of each leg. On Component and Sparse, where no
   rate of the set reads the time and the solution does not move in the step, the field is the same
   at each half of the cap, so one read stands for all of them. There, a read calculates again only
   the settings that read a value that can move in the step (a store that moves, the time, a rate, a
   keyed or a dynamic read), also through the scale of a comparison. The other settings keep their
   values from the first read of the step (`Vector.steady`). Where no setting moves in the step, each
   read asks the same of the network: the first read keeps its answer, and a later read counts as an
   evaluation and leaves what a read leaves, with no evaluation of a setting
   (`Sparse._read_field`). On MovingDeclared, the same holds where the problem reads nothing that
   moves in the step: no time, no stepped value, no rate or result of another set, no store of
   another set, and no store of its set that the step moves. The first read keeps its field, and a
   later read counts as an evaluation and leaves what a read leaves, with no problem formed or read
   (`MovingDeclared._read_field`). Elsewhere, each read asks for the problem at the state of the
   read, which the kept problem serves where its values are the same (`Former.same`).
2. At each whole cap on the clock of the run, the engine reads the conditions. A shorter
   step that straddles such a time still checks the settings there.

The sign watch uses the field reads already made on that trajectory. It checks the raw requests,
capacities and endpoint settings, each against its own band. A negative trial request causes
a fresh search on the accepted trajectory. A failed field probe inside a long step triggers
the same retry as a failed solver evaluation. An earlier switch still takes precedence.

`rate_scope.clocked_settings` gives the settings of which only the clock moves between moments. Each
other value that they read holds for the installation: a number, a parameter, a stored value or a
rate that holds. `rate_guard.turning_times` binds the selected branch and those values. Where
`clock_primitive` can represent the result as a polynomial in time (degree at most 47),
`locate.clock_turns` supplies its interior extrema. Low degrees use the existing quadratic
and cubic calculations. Higher degrees use exact Bernstein subdivision of the derivative.
The extrema schedule reads. The settings themselves determine whether the run stops.
The same schedule covers intervals without solver nodes, including direct flows. The
engine checks these times in order before fitting the rate history. A closed form with
no clock inputs already proves the signs throughout its segment, so it needs no grid.
With clock inputs, Component can still omit the grid if the same classifier proves
that every raw setting holds its value throughout the segment.
A mixed clock and stock expression has only the regular observation guarantee.

After a fall to the cap, the solver waits before it tries a longer step again. The wait doubles with
each fall in a row, to 32 steps of the cap at most (`loop.Limit`). A pulse of a rate that lasts less
than half a cap can fall between two reads and stay unseen. A model with such a pulse sets a
`resolution` shorter than the pulse.

## Branches and the comparison band

These are the switching surfaces of a rate, when one side moves (`integrate.surfaces_of`):

- each comparison other than `==` and `!=`;
- each pair of operands of `min`, `max` and `clip`, and the operand of `abs` against zero;
- the two ends of a membership.

One step never mixes two branches:

- At the start of a segment, the engine classifies each surface by its comparison band
  (`integrate.comparison_side`). A gap inside the band is zero, else its sign.
- A segment that starts at a switch takes the side of [change 38](../design/decisions.md#change-38)
  (`surfaces.case`; the rule is in [numerics.md](../language/numerics.md)). σ− and σ+ are the changes
  of the difference of the operands over a short time, with the rates of each side
  (`surfaces.leaving`). From them the state crosses the switch, rests on it, or leaves a switch whose
  sides both move it away on the side that the comparison takes at equality (an entry `repel`). The
  method supplies the rates of each side: the rates of its allocated field, so a stock held on a bound
  uses its physical net rate. The derivative of the difference goes through the formulas that it
  reads (`surfaces.gradient`, with `core/derivatives.py`). Where the engine has no derivative of a
  value, a difference of second order along the field gives it (`surfaces.difference`).
- A side of a switch at which a rate steps can have no value along the short time: a square root past
  its root, such as `sqrt((x - 1000 L) / 1 L)` held on the side `x >= 1000 L` while `x` falls. That
  side has no σ, and no motion goes on into it. Where the other side moves the state away from the
  switch into itself, the segment takes that side (`MovingTransfers._cases`): the side to which the
  motion goes ([change 38](../design/decisions.md#change-38),
  [change 47](../design/decisions.md#change-47)). Else the switch has no case, and the segment reads
  its comparison at each state, as for a switch whose change the state cannot read. Where a rate of
  the side that a decision of a moment holds has no value at the state (a square root of a value just
  below zero, at a root that the engine locates with roundoff), the switch holds no side for the next
  segment (`Way.held_sides`), and that segment decides it as above.
- A switch at which a rate steps (a comparison, a membership or a keyed read) is at a switch only on
  it: its two sides are equal to the roundoff of their size (`surfaces.on_switch`), the step before
  located it, or the segment before rests on it. Elsewhere in its band, it keeps the side that the
  steps up to that time held where the step after continues their motion: its difference there is
  the difference at the end of those steps (no stage, edit or placement at that time changed what
  it reads), and the difference still moves toward the same side at a rate that is not at rest. The
  rate of the difference is a one-sided difference of second order along the field of the step
  (`surfaces.motion`), and it is at rest where the rates of the two sides are inside their comparison
  band (the comparison factor times the largest of the floor of the comparison per hour and the two
  rates) or inside the roundoff of the difference. The run keeps these sides, with the difference and
  the direction in which it moves, where it arrives at a moment or at the event of a set, before
  anything there changes the state (`Run.hold_sides`, from `Way.held_sides` of each set), and a
  decision reads them (`Run.held_side`, `MovingTransfers._kept`, `surfaces.departing`). The segment
  then ends at the root of the switch, as the step before would have. This is so where the same set
  decides again and where a moment builds the set again, on each method, and a checkpoint saves the
  kept sides. A stage that writes the value that is there changes nothing, so it builds no set again
  (`Run.write`); an edit at a stop calculates the rates again, also where it gives the value that is
  there ([Edits](../language/events.md#edits)). Where the moment stops the difference or turns it (a
  stage that sets the net rate of what the switch compares to zero, a stock that a way holds inside
  its band of a bound), at the start of a run, and where a stage, an edit or a placement changed what
  the switch reads, it holds its band, as its comparison does there, and the segment ends at its
  first exit from the band (the band rule in [numerics.md](../language/numerics.md)). The order of
  two keys of a keyed read that move has the same rule (`Region.rank_members`,
  `surfaces.departing`). On their switch, or where the step before located it or the run consumed
  its contact at the moment, they take the order to which they move apart along the field. Elsewhere
  in their band, they keep the order that the steps up to that time held where the step after
  continues their motion; else the two keys are equal, and the member that the model creates later
  ranks first ([values-and-types.md](../language/values-and-types.md)) to the first exit from the
  band. No segment rests on a rank.
- A keyed read whose key and the keys of its members do not move compares them with their band too
  (`collections.Keys.find`, `collections.key_sides`): a key inside the band of the key of the read is
  at or below it, and two keys inside the band of each other are equal, so the member that the model
  creates later wins. The search for the next change of a keyed read that moves takes the keys in
  their order, to the root (`Sparse._selector`). A step reads a keyed read by the time at its key
  times (`collections.Stepped`), and a keyed read of members that change in a run by their natural
  keys (the start of an occurrence, the creation number of a flow) with no band
  (`collections.member_at`, `at_keys`); a formula that is no rate reads both with their band
  ([numerics.md](../language/numerics.md#the-band-rule)).
- Each key of a keyed read whose key or the key of a member moves is a switch of the rates that read
  it, the first key too, below which the read selects no member and has no value
  (`region.key_surfaces`). One place says which keys a read can cross, also of a read of the members
  that change in a run, as a read of the members that it has now (`collections.resolved`). A segment
  holds the entry that the read selects, or none (`Region._winners`, `Sparse._select_rows`): a rate
  that reads none fails, so the step meets the first key at its root, and the run stops there with
  `evaluation` ([change 47](../design/decisions.md#change-47)). A key that the segment holds on no
  side (the first key at its root, whose side below has no value: `MovingTransfers._cases`) takes
  the side to which it moves (`Region.rank_members`, `surfaces.departing`), and holds it as it holds
  a rank, so that a moment or a set made again inside the band of the key keeps it
  (`MovingTransfers.held_sides`). A switch that guards the read at the first key takes its other
  side there, as a branch that has no value past its switch does (above). MovingDeclared holds the
  entries on its region the same way (`Former._named`). A prediction of a watched condition that
  reads such a read in a formula that is no rate compares the key of the read with the key of each
  member, `>=`, and each switch of its where, `==`, with their bands (`Triggers._keyed`,
  `Triggers._key_atoms`), and reads the entry that the read selects now up to where one of them
  changes its answer (`Triggers._held`, `Run.holding`): there the run makes a moment.
- A search of the engine reads formulas at times ahead of the run: the switches of a set with no
  stocks (`Triggers.switching_time`, with `integrate.switch_time` or the walk of a curve,
  `Triggers._contact`), the switches, the keys, the end of a rest and the kinks of a step of the
  solver (`Sparse._changes`, `MovingDeclared._switches`, `Sparse._switch`, `Sparse._rest_ends`,
  `Sparse._arrived`), the crossing of an allowance (`occurrences`) and the contacts of a watched
  condition (`Triggers._contact`). A formula that has no value at such a time is the end of what the
  search sees (`locate.first_change`): the search halves to the first time that a float holds at
  which the formula has no value, and searches again up to the time before it. It gives the first
  change that it finds there, and else that first time, so the step ends there or before. The run
  arrives there, and the next read of the formula stops the run with the kind `evaluation`, at a time
  that it reached. So a pipe from SOURCE to SINK that asks `1 L/h * sqrt((x - 1000 L) / 1 L)`, with
  no switch, stops just after the root, as a flow into a stock does. A search that reads its window
  at its end or at the horizon before it walks (`Triggers.switching_time`, `Triggers._contact`) does
  the same where that read has no value. A formula that has no value at the start of a search stops
  the run there: the run stands there.
- A switch whose rates do not step (of `min`, `max`, `clip` or `abs`) has one rate on its two sides at
  a contact, anywhere in its band: the segment takes the side to which that rate moves the state
  (`surfaces.leaving`), and where it moves to neither side, it starts on the threshold and the root at
  its band exit stays armed.
- A segment can rest on switches (`surfaces.Rest`). Each rate is the average of its rates on the two
  sides of each switch, with the α of the equivalent control, which the engine calculates again at
  each evaluation of the rates (`surfaces.control`). An entry `rest` gives each switch with its α. The
  segment ends where an α reaches 0 or 1 (`Sparse._rest_ends`, with `locate.first_change`). Switches
  whose equivalent control has no unique answer stop the run (`sliding_undetermined`).
- The sides and the flags of the bounds of a segment agree (`Sparse._decide`): the engine settles the
  flags with the program's own branches, classifies the switches, and settles the flags again with
  the sides that it chose. Where a rate of the program's own branches has no value at the start (a
  square root just past its root, on the side that the band reads, where the switch keeps the other
  side), the flags settle only with the sides that it chose. A rate that has no value with those sides
  stops the run there. A rest decided with flags that this changes is decided again with the new
  flags, so a store that its bound holds at the level of a switch moves at its held rate there. The
  trace records the rests and the repelling switches of the final decision.
- A set decides at one door (`Sparse.decide`): where it starts, where it makes its next step, in each
  settling of a moment before the sets that the round touched are built again (`Ways.decide`), where
  a checkpoint between two moments makes it again, and at the end of the run. A read of the set
  (`rate_at`, `level_at`, `drift`, `answers_at`) decides nothing: it reads the decision of the door,
  and a read that finds none stops the run with an internal fault (`Sparse._decided`). A stateful
  set decides once for each start state; the step that starts from a decision of a settling pays for
  its evaluations (`Sparse._pay_decision`). A set without stores decides again at each step, as its
  producers can move. At a horizon that is no other moment, where the run ends and a run that goes
  on has no moment, the decision gives the trace no entry (`MovingTransfers._traced`). The time of
  each entry of the trace is a float (`Recorder.entry`).
- Between switches, each formula keeps the branch that its segment departed on
  (`integrate.branch_expression`). A held zero makes the strict comparisons false and the inclusive
  comparisons true through the whole segment, also at the trial states of the solver.
- A held equality arms a root where its operands leave the band (`integrate.exits_of_held_comparisons`). A
  departed contact arms a root for a later return.
- Only a located switch changes a branch. The trial states of a moving declared solver and the
  problem that it forms read the held branches (`Run.in_region`), never a fresh decision at each time.

Component, Sparse and MovingDeclared supply the same information to these functions. Family, Lines
and Declared have no moving rate, so their branches change only at moments. No switch of their rates
moves (a set whose switch moves is not theirs: `method_cannot_hold`), so at a moment each switch of
their rates is at rest, and inside its band its two sides are equal.

## Bounds inside a step

A stock can cross a bound and come back inside one step. So the engine reads the whole step, not only
its two ends:

- **On a Radau step** (`napkin/engine/locate.py`, `bound_crossings`). The dense output is a cubic in time.
  The engine cuts each candidate cubic at its turns and finds the first outward arrival at each bound.
  An exact touch from inside counts. A stationary stock on its bound, or an inward departure, does not.
  The state that the solver accepted at the end of the step, where the next step starts, can lie past
  a bound that the cubic reaches only to its roundoff there: the stock arrives at the end of the step
  (`loop.accept_step`), so no step starts past a bound that the step before it did not meet. A step
  taken again to its event ends at the crossing, where this happens.
- **From a bound: the band.** One test tells whether a stock is on its bound: its level is in the
  comparison band of the stock at the bound, or past the bound (`numerics.on_bound`, with
  `numerics.bound_band`). The flags that `surfaces.held_flags` starts from use it
  (`StockFaces.flags`). A step that starts in the band of a bound, at the bound or past it, makes no
  event at its start. Its event is the first exit from the band past the bound, or, after an exit from
  the band on the inside, the first arrival at the bound (the band rule of `locate.first_change`). So
  a cubic that turns outward by less than the band, as a cubic fitted at a contact can, is no event. A
  stock held on its bound watches the edge of that band on the inside: past it, the stock is no longer
  on its bound (`StockFaces.armed`). Sparse, MovingDeclared and the Radau steps of Component use these
  bands.
- **Toward a bound inside its band.** Where the run arrives at a moment or at the event of a set, before
  anything there changes the state, it keeps each free stock that the step through that time moves
  toward one of its bounds inside the band of that bound, off the bound, at a rate above the
  comparison band of its rates (the comparison factor times the floor of the band of the stock at the
  bound, per hour), with its level there (`Run.hold_approaches`, from `Way.approaches` of each set,
  `StockFaces.approaching`). A set that decides its stores at that time, also one that the moment
  builds again, leaves such a stock free where its level is that level and its net rate with it free
  still moves it toward the bound by more than that band (`Run.approaching`, `surfaces.held_flags`,
  `Lines._stops`, `Family._start`). Its step starts on its side of the bound, so it meets the bound at
  its root, as the step before would have (the band rule in [numerics.md](../language/numerics.md)).
  Else the moment stops or turns it there, and it counts as on the bound; so does a stock inside the
  band at the start of a run, and one whose level a stage, an edit or a placement at the moment
  changed. A checkpoint saves the kept stocks (`saved.py`). Every method does this.
- **On a held line** (`napkin/engine/allocation.py`, `StockFaces.contact`). The time of the next
  physically distinct bound, in closed form (`locate.Line`). A residue inside the band, already on its
  bound, cannot give the same root again. Family, Lines, Declared and Component use it for a stock on
  a line. Sparse, where the requests of a segment hold, watches its stocks on the lines of their held
  rates, as its record holds them (`ArmedFaces.on_lines`): a tank at 5 L that drains at 2 L/h reaches
  empty at 2.5 h exactly.

## Release from a bound

A stock on a bound leaves it only when its net rate away from the bound is strictly more than a
limit. The limit is 10⁻¹² of its gross traffic (`surfaces.released`: the bound of a stock is a surface
with one side, `napkin/engine/surfaces.py`). The gross traffic is the sum of its incoming and outgoing
rates. Equality keeps the bound.

- Near that boundary, the engine compares the individual rates in exact arithmetic before they cancel
  (`surfaces.released_exactly`).
- When numerical uncertainty still covers the boundary, the stock keeps its bound and the trace gets
  a `settle` entry with a near-tie (`surfaces.record_tie`).
- Local sharing decides which stocks stay on their bounds by one solve with each stock held
  (`network.Instant.settle`, rule E): a stock whose net rate moves it off its bound is free just
  after the moment, and the rates stay the same. Sparse and Component (`Sparse._flags`), Declared
  (`DeclaredWay._settled`) and MovingDeclared (`MovingDeclared._settle`) use one loop
  (`surfaces.held_flags`): a store whose rates with it held move it off its bound is released, and the
  rates are found again. Where its rates with it free move it back past the bound that it left, no
  rates hold just after the moment, and the run stops by name
  ([change 10](../design/decisions.md#change-10)). A store on both of its bounds leaves only the one
  that its rate moves it off.

A stock held on its bound reads its bound: its rate of change is zero while it is held
([change 37](../design/decisions.md#change-37)). In this package an inlet of 1 L/h and an outlet of
0.999999999999 L/h meet an empty stock:

```scn
scenario "A stock that stays on its bound"
    horizon 2 h

tank:
    water: L = 0 in [0, 10]
    flow inlet: SOURCE -> this.water
        request = 1 L/h
        capacity = 1 L/h
    flow outlet: this.water -> SINK
        request = 0.999999999999 L/h
        capacity = 0.999999999999 L/h
```

Each leg carries its full rate. The net rate, 1e-12 L/h, is less than 10⁻¹² of the traffic, about
2e-12 L/h, so the stock keeps its lower bound, and it reads 0 L at 1 h and at 2 h. The 2e-12 L that
the legs carried apart from the level over the two hours is the residue of the stock (see "The level
of a stock" below), well inside its comparison band, 1e-9 L.

## Contacts and moments

A contact can fall near a scheduled moment. It joins that moment only when both tests pass (amended
[change 27](../design/decisions.md#change-27)):

1. Its located time is within the crossing tolerance of the moment's time, on either side.
2. At the moment's time, the stock on its incoming trajectory is inside its own comparison band of
   the bound or threshold (`Way.separate_contacts`).

Else the contact is a moment of its own, at its located time. An earlier contact runs before the
scheduled stages. A later contact stays pending across those stages when their writes keep its
trajectory. A run whose horizon comes before the contact ends at the horizon.

The contact of a comparison is where its answer changes ([the band
rule](../language/numerics.md#the-band-rule)). Where the difference of its two sides enters its band
at an edge of the comparison more than the crossing tolerance before the root of the difference, the
contact is that entry (`Triggers._entry`). The engine places it to the crossing tolerance, and the
stock keeps its level ([change 46](../design/decisions.md#change-46)). The entry of a line whose
root is exact (of the time, or of one store on its line against what holds) comes from the line in
exact arithmetic: it is the first float time that the run reads within the band
(`Triggers._line_entry`), and a search from each time before it, in a window that ends at the same
time, finds it, bit for bit. Exact ratios of integers give the float of the entry, as fractions do
(`triggers._band_entry`). Else the contact is the root,
and the engine puts the stock on the threshold.
A line and a curve have this one rule and one search. A trigger with no reset rearms where a moment
reads its condition false, which is the moment where its answer changes back.

A comparison that a moment read within its band gives no new contact until its difference leaves its
band (`Triggers._banded`). The search of a crossing places it where the difference of the two sides
is within the band of what they read, which can be a rounding before the root of the difference as
the run reads it. A stage near a crossing reads the difference within its band too. The moment reads
the condition within its band and acts on it. The answer of the comparison changes only where the
difference leaves its band at an edge of the comparison: below for `>=`, above for `<=`, on each side
for `==`. So the prediction made at the end of the moment, of a line or of a curve, first finds where
the difference leaves its band (`Triggers._leaves`). Where the answer changes there, that exit is the
contact. Else the next contact is searched from there. The predictions made after an event of a way
before the next moment keep this rule while the difference has not left its band. A band entry and a
change of an assertion are read at the first time that the run tells apart from the moment, or at an
earlier event of a way that they read.

A comparison can read several moving stocks. Then each stock that it reads directly must be inside
its own band of its reading at the located time (`Triggers.anchor`). The whole comparison must
qualify too. A rate that a condition reads can give a threshold, but it gives the condition no claim
on its stock. A contact that joins a moment has a `contact` entry in the trace. The entry gives the
located time and the signed difference from the moment, in hours.

In this package the stock fills at 1 L/h until its capacity, `2 - t` L/h, falls below the request at
1 h. A stage is due at 1 h, and a trigger watches 1.000000005 L:

```scn
scenario "A contact near a stage"
    horizon 1.5 h

tank:
    water: L = 0 in [0, 10]
    seen: h = 0 h
    flow fill: SOURCE -> this.water
        request = 1 L/h
        capacity = formula(2 L/h - t / (1 h) * 1 L/h)
    check = event():
        when t >= 1 h:
            this.check.start()
        after 0 h:
            this.seen = t
    full = event():
        when this.water >= 1.000000005 L:
            this.full.start()
        after 0 h:
            this.seen = t
```

| Time (h) | Trace entries |
| --- | --- |
| 1.0 | `contact` of `tank.fill` (the switch of its capacity, difference 0), then the firing and the stage of `tank.check` |
| 1.0000000050000009 | the firing and the stage of `tank.full` |

The trigger's contact is 5e-9 h after the stage, inside the crossing tolerance. But at 1 h the stock is
1 L, 5e-9 L from its threshold, outside its band of about 1e-9 L. So the contact is a moment of its own.

## Placement at a contact

At a contact at a bound or at the root of a comparison that the engine admits, it puts the stock
exactly on its bound or threshold ([change 37](../design/decisions.md#change-37), which amends rule 2
of [change 29](../design/decisions.md#change-29): no correction on the legs puts a stock there). At
a band entry, the stock keeps its level ([change 46](../design/decisions.md#change-46)). At a
placement:

1. The level of the stock's method at the contact misses the target by the **residue** of the contact
   (`Books.place`, `napkin/engine/timeline/books.py`).
2. The engine tests the residue with the band of a residue (`numerics.residue_band`): the largest of
   the band of the stock at its target, the one test of a stock on its bound (`numerics.bound_band`:
   the comparison factor times the largest of the stock's own scale, the size of the target and the
   size of the level), the roundoff of the amounts that made the level (`numerics.SUM_ROUNDOFF` times
   what its legs carried since the books last read it and the amounts of its moves, `Books.traffic`),
   and its net rate times the precision of the time of the contact (`Books.rate`). The last two are
   read only for a residue outside the band of the stock. A residue outside the band of a residue
   stops the run (`contact_residue`). Grouped contacts separate where a stock is outside the band of
   the stock (`Way.separate_contacts`), so a contact that joins a moment is inside it.
3. The stock takes its target, and its method continues from there (`contacts.put_bounds`,
   `Books.install`). The record holds the residue.
4. A stock that meets two distinct targets at one moment keeps the level of its method, which must be
   inside the band of each.

## The level of a stock

A stock has one level: the float of its method ([change 37](../design/decisions.md#change-37)). It is
the state of the integrator (Sparse, MovingDeclared), the line `(t0, level0, rate)` of Family, Lines
and Declared, or the closed form of Component. Every read of a level passes through `Run.level`: the
write of the round, the level that a contact placed, the trajectory of the method
(`Way.level_at`), or, outside a set, the value that the stock holds. A level that a contact placed,
and the level that a stock kept where two of its targets met at one moment
(`Run.opening_level`), are of the time of that arrival: no read at another time takes them. A
kept level serves the opening stages of its moment and ends where the arrival is committed
(`Run.finish_arrival`); a placed level ends where the first settling of its moment ends
(`Ways.restart_at_moment`). Both end there on a straight and on a restored run alike: from then on a
read takes the write of a stage or the level of the method.
A method that moves reads its pending step through the dense output of the step. It keeps the last
state that the output gave, by the output and the time (`MovingTransfers._dense`), and the last
amounts of its legs, by the output and the two ends (`MovingTransfers._amounts`). The answers that a
set publishes (`answers_at`) and the state that the books take (`commit_through`) read the state
there too. Sparse and Component also keep the last answer of the network to a read of the rates
(`rate_at`, `incoming_rates`, `answers_at`), by the time, the state and the decision of the segment
(`Sparse._read_values`). So the reads of one time evaluate the step one time, and the network one
time. A set with no stores that follows the steps of another way evaluates its rates at each read: what
it reads of the other way can change with no change of its own key. A declared solver whose problem
moves forms and solves its problem one time for the reads of one time, and each read reads again
what the problem reads of the run (`Former.same`).

Only the last state, the last amounts and the last answer are kept, and a read at another time
evaluates again. At a moment that joins a step past its end, `level_at` and `rate_at` read the step
at its end, and `incoming_level` and `incoming_rates` read it at the time of the moment: reads that
change between the two evaluate the step at each change. The kept values are read-only, and no
checkpoint holds them.

A method that moves gives the motion of a weighted sum of its stores as a function of a piece of its
pending step (`Way.motion(weights)`, `continuous/dense.py`). A contact search asks it one time
(`Triggers._contact`). The function makes the form of a dense output one time (the rows of the
stores, their weighted sums, the norms of a block), and a piece runs its arithmetic only. The
search reads each side of its comparison one time at a time (`triggers._Asked`).

A prediction asks four questions about the structure of a condition: which of its reads move, which
of its keyed reads move, whether a side is affine in what moves, and which parts hold. The answers
read the plan of the run and the names that the sets hold, and no value. Each answer is found one
time and kept with the facts that it read (`Triggers.kept`, `timeline/kept.py`): the dynamic collections whose
members it consulted (`RunPlan.consulting`) and the names that it asked the registry of the sets for.
The plan of a run names each change that the run makes of it (`RunPlan.structure`), and the registry
gives one object for the names that its sets hold until these names change (`Ways.registered`). A
kept answer is dropped when a fact that it read changes, and every answer when a value gets a
definition, when an occurrence opens a setting on a flow or an endpoint that was there before, or
when a read declares an endpoint of a store that was there before. A start of an occurrence drops
the answers that consulted the occurrences of its event. A finish of an occurrence drops the answers
about it, and the entries about it of the tables of the parts that hold: what is kept does not grow
with the occurrences that finished. A set that is made again with the same names drops nothing.
With `NAPKIN_VERIFY_FAST_PATHS=1` each kept answer is found again at each use and must be the same.

The run keeps each prediction too (`Triggers.forecasts`): its condition, the time from which it
searched, what it found of each comparison (the root of a line and the side of its band, the first
crossing of a curve and its first entry into the band, where the difference of a comparison that the
moment read within its band leaves it, the first change of an assertion and the sides of the band
that each of its comparisons reads), and what it read: the stamps of the names, and the course of
each set of the ways (`Way.course_of`), and what it read of the plan of the run: each name that the
condition reads through its formulas, each name that these are under, each occurrence that owns one
of them, and the dynamic collections whose members it consulted. A set grows its course where what
it gives for a time at or after the time of its instance can change, or its next event: a step or a
segment made, committed or cut, a decision of the start of a segment, a line that starts again, a
set that leaves. A read, a restore, the rest of a step or a segment that a moment keeps and a trial
that a way puts back change no course (`tests/architecture/test_courses.py`). One instance can hold
the lines of several sets (`Way.gathers`): a change of the family grows the course of the sets of
the rows that it makes again, and a change of the lines the course of the sets whose lines or rates
it changes (`Lines._reached`). The part of a stock that left a bound is solved again at the next event
of the lines, of any set (`Lines.stale`), and that solve gives it the line that it has: it reaches
no set. The sets that integrate together on the sparse integrator move at each step, and
are made again together: each change reaches each of them
(`tests/engine/test_sets_of_one_instance.py`). The window of the search is what holds whatever the
moments before its end do: the next event of each set that it reads (`Way.peek_of`), the end of the
window of the next key time of a keyed read by the time (with the entry of the time into the band
of a key time that a watched condition reads, `Run.key_times`), or the end of the window of the
horizon (`Clock.reach`). At the end of a moment a prediction is kept where nothing that it read
changed, nothing that it found came, and each comparison is within its band now where it was when
the prediction was made; else it is made again. One rule says what a change of the plan reaches
(`kept.reached`): the members of a
collection where they change, a name where it gets a definition, an occurrence where it finishes
(its formulas freeze there), and the names of the scales that a run evaluated. So a start or a
finish of an occurrence of an event that a condition does not read, and a definition of a value that
it does not read, keep its prediction. What a setting that an occurrence opens, an endpoint declared
late, an allocation and a store that starts to move change of the ways, the course of each set and
the registry of the sets say. The last problem of a declared solver and a read of a round ask
the same rule (`kept.holds`). Where a search places a crossing depends on the time from which it
searched and on its window: two searches of one change place it apart by up to the crossing
tolerance and the rounding of the read over the slope of the difference (`locate.spread`), which no
tolerance bounds. So each prediction that the run can keep keeps where a search from a later time
can place each of its changes (`_Atom.early`, `_Atom.width`), and where a search from the moment can place one up to the end
of the window of the next moment that the run knows, it is made again from the moment in the window
to that moment, and the run takes its contacts from that one (`Triggers._of_the_moment`, `_due`):
each contact that the run acts on is placed as a run that makes each prediction at each moment
places it. A prediction whose comparisons are lines and curves, in the window of that search
(`Triggers._bounded`), is made again from the moment only where a search from the moment can place a
change in the band of the earliest contact of the run (`Triggers._later`); a prediction of exact roots
(`Triggers._exactly`) gives what that search gives, bit for bit. A prediction makes that bound, its
stamps and what it read of the plan only where the run can keep it: where no contact, no event of
the ways and no moment that the run knows comes before what it found, or, for a prediction that
reads nothing of the ways, where the next moment does not reach it (`Triggers._settled`,
`Triggers.begin`); the run makes each other prediction again at the next moment. A checkpoint holds
each prediction that the run can keep whole, and a restore makes none, so a run that resumes keeps what the run that did not
stop keeps. With `NAPKIN_VERIFY_FAST_PATHS=1` each kept prediction is made again and must find the
same, to within `numerics.KEPT_CONTACT`, with each change at or after the bound of the kept one or in
the stretch at its origin (`_Atom.stretch`), and the search from the moment of each prediction that the run does not make again must give the same
up to the band of the next moment, bit for bit.

A moment that touches a set ends its instance and makes a new one. What the constructor of Sparse
and Component finds of the structure of the instance is kept the same way (`Sparse._structure`,
`Ways.structures`): the stores that the settings of each flow read, the switching surfaces of the
settings and of their keyed reads, the switches at which a rate steps, the flows that each switch
decides and the layers of the switches. It is found one time for the sets of the instance, the
names of its settings and the names that it takes from other instances, and a finish of an
occurrence drops each structure that names one of its stores, its flows or their settings. The
symbolic rate of change of a switch (`surfaces.Slope`) is kept with the structure, so a new instance
of the same structure makes none again. The classification of the switches at the new state runs at
each build, with the values of that state.

- **The legs' amounts are for the record.** Each method gives the cumulative amount that each leg
  carried from the start of its instance (`Way.transferred`): rate times time (`HeldAmounts`, for
  Family, Lines and Declared), the collocation quadrature of each leg's rate on the accepted steps of
  the integrator (`transfers.radau_amount`), or the integrals of a closed form
  (`kernels.MatrixExponential.amounts`). An amount never makes a level.
- **A step of Sparse books the rates of the state that it accepts.** Newton's iteration samples the
  rates at the stage values before its last correction, and the state takes that correction. The
  books of each accepted step hold its change of each store to the tolerance of Newton's iteration,
  in its own norm (the root mean square over atol + rtol |y| at the start of the step), beyond the
  roundoff of their sums (`CollocationRates.settle`, `Sparse._missed`). Where Newton's samples miss,
  the step reads the rates of its interior nodes again at the stage values that it accepted; where
  those still miss, the loop takes the step again at its length from those stage values, where
  Newton's iteration goes on (`scipy_adapter.restart_newton`), and then half as long
  (`loop.accept_step`). The record draws each flow through the same rates (`record.collocated`).
  A step that an event ends more than the crossing before the end of the solver's step, and at a
  node of which past the event a leg that moves at the step's start stops (a request below zero
  counts as zero at a trial state), is taken again from its start to the event; the events are those
  of the step taken again (`loop.accept_step`, `CollocationRates.stops`). Its books and its record
  then read no rate of that other kind, to the tolerance of the solver. A switch, a key and a held
  comparison keep their side through a segment, so the nodes past their change read the field
  before it, and the step is kept as it is.
  MovingDeclared integrates the amount of each leg as a part of its state, so its books hold by
  construction.
- **The residue of a step.** At each moment, before its stages, the books read each stock of a set
  (`Books.step`; also where a set leaves its instance, `Books.retire`): the change of its level since
  they last read it, apart from what a contact or a write put there, against the amount of its
  inflows less that of its outflows. The difference is the residue of the step. A residue outside
  its band is a defect of a method (`internal`). The record holds the total residue of each stock
  that has one (`Manifest.residues`), and a checkpoint the books.
- **The band of a step.** The band of the residue of a step is the largest of three values
  (`numerics.residue_band`). The first is the comparison factor times the largest of the stock's own
  scale, its two levels and the amount that went through it. The second is the roundoff of the sums
  that the step compares. It is 32 units of the float epsilon times the total size of the two levels
  and of the leg amounts at both reads. An amount is a sum from the start of the instance, so after
  1e8 L it comes in steps of 1.5e-8 L. The third is what the legs move within the precision of the
  times of the two reads.
- **The times of a step.** The amount of a request on the clock reads the decimal of a time
  (`transfers.ClockLeg`), and the level reads the float. The decimal is within half a unit in the last
  place of the float (`numerics.time_precision`): at 1e8 L/h near 1 h, 1.1e-8 L. A rate that holds or
  moves on a line over the step is at most twice its mean at either end. So the third value is twice
  the mean rate of the legs over the step, times the sum of the precisions of its two times. The
  books keep the time where they last read each stock (`Books.times`); a checkpoint does not save it.
  A restored run takes the time of its stop, which is that time or later, so its band can only be
  wider.
- **An accepted prefix only.** A reader sees only the transfers up to the accepted time of the
  method (`MovingTransfers._transferred`). A segment that went past a moment gives no credit for its
  tail.
- **A stage.** A stage sees its own earlier writes (`Moment.stage_level`). `=`, `+=` and `-=` on a
  stock calculate on its level ([change 31](../design/decisions.md#change-31), amended by change 37),
  and store a float. An assignment that misses a bound by no more than the band of a residue of the
  stock there puts the stock on the bound, and one that misses it by more stops the run: the test of
  an end of a move of the change that the assignment writes (`Moment.assigned`, `Moment.ranged`).
- **A move.** A `move` subtracts one float from its source and adds the same float to its destination
  ([change 32](../design/decisions.md#change-32), amended by change 37). It checks both results
  against the ranges of the stocks before it writes either (`Moment.ranged`). An end outside its
  range by no more than the band of a residue there goes on its bound: the other end moves the
  amount, and the commit books the difference as a residue of the end (`Books.book`). The band takes
  the roundoff of the moves of the stock in the run so far (`Books.moved`, from the trace), those of
  the stage and this one (`Moment.moved`). When a result is outside a range by more, the move fails
  and moves nothing. A move whose amount is the source stock itself moves the whole level of that
  stock.
- **A new instance.** When a set is built again, the new instance starts from the level at which the
  old one left each stock (`Ways.retire`).

## External transfers

An edit of a stock at a stop is a transfer from or to outside (`Books.external`): the signed
difference from the stock's level just before the edit, also after earlier statements of the same
stage. The record gives the sum of these transfers as the history `external` of the stock
(`tank.water.external`, in the stock's unit). The history has a piece at each edit, from the first. A
stock with no edit has no such history, and its `external` reads 0. A request can name `external`
alone.

## Retirement and frozen occurrences

When an occurrence finishes, each of its stocks that a flow or a move met must be empty, within the
band of a residue of the stock at zero (`numerics.residue_band`): the band of the stock there, or the
roundoff of the amounts that went through it (`Books.traffic`), which the engine reads only past that
band (`Occurrences.complete`). Else the run stops and names the occurrence, the stock, the amount, the
unit and the time.

A finished occurrence is frozen ([change 24](../design/decisions.md#change-24)). An assignment to it,
or a `move` of a nonzero amount into or out of its stock, stops the run (`Occurrences.writable`). For a
flow, `Occurrences.carried` adds the amounts that pass through each side of the stock after
retirement, over all connections and segments. The first amount over the allowance stops the run. The
message lists every leg that adds to the violation, by stock name, outflow before inflow, then the
order of declaration. The text names the first five and counts the rest.
