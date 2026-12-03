# Known issues and possible future features

This page lists the known issues of the engine, the tools and the notebook of the catalogue, and the
features that could come next. Each row says what we know now. A row goes when its issue is fixed or
its feature is done. The change that does it removes the row and says so in
[CHANGELOG.md](../CHANGELOG.md).

## Known issues

[The audit of December 2026](audit/README.md) found most of the issues of the engine. Each row gives
its section of the audit. The small models of a row are in `docs/audit/repro/`. The tests in
`tests/audit/` assert the right answer of each model, and a test that fails today is a strict `xfail`.

The column "Fixed by" names the package of work of [the repair of the engine](progress.md) that fixes
the issue. The rulings that the repair applies are changes 36 to 43 of
[the decisions](design/decisions.md#change-36).

### Answers and stops of the engine

| Issue | Effect | What to do now | Fixed by |
| --- | --- | --- | --- |
| **A stock that approaches its goal through `max(0 L, …)` stops the run.** One stock and one flow whose request is `max(0 L, (2 L - level) / (10 h))`. The engine has no state at rest on the switch of the `max`. ([Audit 3.1](audit/README.md#31-a-stock-that-approaches-its-goal-stops-the-run); `goal_max.scn`) | The run stops by name: "cannot resolve the departing comparisons". | Write the request without the `max`: `(2 L - level) / (10 h)` completes, as does a logistic growth (R1 tests the sign of a request at accepted states only). | C2 adds a state at rest on a switch ([change 38](design/decisions.md#change-38)). |
| **The method decides whether a model has an answer.** An empty stock between two flows whose requests move needs a rate above its request (a request is soft). The Component method has its own sharing at a bound, which never raises a rate, so it stops. At 151 stocks in the set, the plan selects Sparse, and the run completes. ([Audit 3.3](audit/README.md#33-the-method-decides-whether-a-model-has-an-answer); `refuse.scn`, `boundary_150.py`, `component_refusals.py`) | The run stops at 0 h by name: "rests on a bound between a flow in and a flow out whose rates move". 6 of the 200 random networks of `tests/engine/test_clock_moments.py` stop in this way. | Give each flow of the stock a capacity whose text repeats its request (`remedy_copy.scn`). This makes the request hard. `capacity = formula(this.fill.request)` does not help (`remedy_formula.scn`). | L3: Component becomes a closed form in front of the one integration loop. |
| **A store cannot slide on its bound.** Two stocks and three plain flows reach it: an empty queue whose outflow shares the inflow capacity of a sink with a rival. Local sharing orders the claims of the whole coupled part by the flags of the bounds (rule T). So the flag "held" also moves a claim to a later tier, and no state of the flag holds. ([Audit 4.1](audit/README.md#41-a-store-cannot-slide-on-its-bound); `slide.scn`) | The run stops by name: "local sharing has no rates that hold just after the moment … the rates switch back and forth at its bound". `slide.scn` stops at 0 h, where each flow can get 1 L/h. 8 of the 104 runs of the sweeps of the cyber prototype stop with this text. | Read the run up to its stop, or change the model so that the shared store does not empty. | E2: rule E ([change 36](design/decisions.md#change-36)). The patch of the sliding bound does not merge. |
| **A residue of roundoff stops the run.** A stock has an exact balance and a float level. At a contact, the engine corrects the balance on the legs that move the stock. It refuses a correction that splits the served fraction of a flow with legs. ([Audit 4.2](audit/README.md#42-incompatible-crossing-levels-a-residue-of-roundoff-stops-the-run); `big_legs.scn`) | The run stops by name: "incompatible crossing levels of tank.water at 3.33333 h … would split the served fraction of tank.drain". In `big_legs.scn`, a stock of 10⁸ L stops with a residue of 2 × 10⁻¹⁷ of the amount that moved. 7 of the 104 runs of the sweeps of the cyber prototype stop with this text. | Declare a `scale` near the size of the stock: with `scale 100000000 L`, `big_legs.scn` completes (`big_legs_scaled.scn`). | D2: one float level for each stock, with a checked residue ([change 37](design/decisions.md#change-37)). |
| **A stock that leaves its bound at a tangent stops the run: "no progress".** No rate chatters. The release of a stock from its bound and the next test of a crossing use different tolerances. Both answer one question: is the stock on its bound? The message lists each flow of the set that reads a stock through a condition, not what switched. ([Audit 4.3](audit/README.md#43-integration-can-make-no-progress-where-many-rates-chatter)) | The run stops by name: "Integration made no progress. chattering: the rates of …". The strongest run of the cyber prototype (AI's uplift 3× its central curves, central danger) stops at 9680.59 h. | Read the run up to its stop. A change of an input in its seventh digit can let the run complete: 0.7000001 in place of 0.7 does it in the cyber prototype. | N2: one band for "on its bound". C1: one locator of crossings, with the rule of the band. |
| **A distant stock changes a local split in a jump.** Rule T puts a claim that meets two endpoints in the later tier at both. So a stock two steps away changes a split at an endpoint, and claims that share no endpoint can end at one served fraction. ([Audit 4.4](audit/README.md#44-fair-sharing-equalizes-service-across-a-whole-tier); `tier.scn`, `order_one_tank.scn`, `order_two_tanks.scn`) | Wrong answers with no failure and no near-tie. In `tier.scn`, `rival` and `ship` share no endpoint, and each gets 1/11 of its request. `order_one_tank.scn` gives `f1` 5/6 L/h and `f2` 1/6 L/h. With a second full tank behind the first, `order_two_tanks.scn` gives 1 L/h and 0 L/h. | Nothing reliable. A declared solver can state the split that a model needs. | E2: rule E ([change 36](design/decisions.md#change-36)). |
| **A relay stops by name.** A rate switches on a level, and no side of the switch holds. Example: a flow of 3 L/h while a stock is at or below 10 L, and an outflow of 2 L/h. [numerics.md](language/numerics.md) gives this stop as the rule today. ([Audit 4.5](audit/README.md#45-a-relay-stops-by-name-by-design); `relay.scn`) | The run stops at the first contact: "chattering: the rates switch back and forth at plant.stock; neither side of it holds". A thermostat stops in the same way. | Write the switch with two levels: one level to start the flow and one to stop it. | C2: the stock rests at the level, at the average rate of Filippov, with an entry in the trace ([change 38](design/decisions.md#change-38)). |
| **A stock that is held on its bound moves through it.** The rates of a held stock come from a linear program, and they balance to roundoff only. The exact balance then integrates that residue. ([Audit 3.7](audit/README.md#37-a-stock-that-is-held-on-its-bound-moves-through-it); `tier.scn`) | `pool.stock`, in `[0 L,]`, reads -3e-17 L at 1 h, -3e-16 L at 10 h and -3e-15 L at 100 h. The drift is far inside the comparison band, so no decision changes, but the reading breaks the range. | Read a stock within its comparison band of a bound as on the bound. | D2: the level of a held stock does not move ([change 37](design/decisions.md#change-37)). |

### Interfaces of the engine

| Issue | Effect | What to do now | Fixed by |
| --- | --- | --- | --- |
| **A checkpoint of a catalogue model does not resume from its saved state.** The saved state of a run lacks `Run.opening_levels`. `saved.py` lists the state of each class field by field, and nothing reports a field that the list misses. ([Audit 3.5](audit/README.md#35-a-checkpoint-of-a-catalogue-model-does-not-resume-from-its-saved-state); `resume.py`) | `Run.restored` refuses the checkpoint of `washington_dc` at 155.4375 h: "its saved state does not make its state again". `napkin play --from`, `Session.load` and `timeline.resume` refuse it too. On a small model with a set on the Sparse method, the restored run continues. But its record differs from the record of the run that did not stop. | Continue the stopped run in its own process, or run the model again from the start. | D2 and Z1: a run resumes from its declared state only, bit for bit ([change 39](design/decisions.md#change-39)). |
| **The two front ends accept different programs.** The program checker has no rule of units, types or cycles, so `Builder` accepts programs that the compiler refuses. ([Audit 3.9](audit/README.md#39-the-two-front-ends-accept-different-programs); `front_ends.py`) | `Builder` accepts `q(8, 'L') + q(1, 'h')`, and the run completes. Nine more probes of types, cycles, distributions and solvers run with no failure. 111 of the 249 test files of `tests/engine` build programs with `Builder`. | Check a model by its text: the compiler holds all the rules. `Builder` is not public. | F2: one program checker for both front ends. |

### Smaller defects

[Section 3.10 of the audit](audit/README.md#310-smaller-defects) gives the evidence of each row.

| Defect | Fixed by |
| --- | --- |
| `napkin run` makes the evidence trail of each reported value, also for text output that never prints it. `Proofs.reads` walks the read graph again for each value. A report of 991 values of the cyber prototype takes 707 s after a run of 216 s. | P1 |
| The key of the run store omits `qdldl`, and the store never removes a lock file. | P1 |
| `napkin sample` makes the central run two times. | P1 |
| A `Reader` fits a record with the default `Numerics`, not with those of the run. Each `read()` makes a new `Reader`, which makes a plan and replays the trace. | X1 |
| `Plan.connect` takes time in proportion to the flows times the leaves, and it runs again at each settle. `Plan.of` takes 4.24 s at 1,600 tanks. | L1 |
| Component gives the solver a Jacobian pattern that is almost dense: 19,461 of 19,600 entries at 140 stocks. | L2, which removes the numerical path of Component |
| A `UnitRegistry` pickles only after an import of `napkin.model.ir`, which registers the reducer that it needs. | F1 |
| Some handlers catch each exception around reads that run method code (`moment.py`, `occurrences.py`, `fields.py`, `integrate.py`). They can turn a fault of the engine into an answer of the model. No masked fault is known. | No package of the repair |

### The notebook

| Issue | Effect | What to do now | Fixed by |
| --- | --- | --- | --- |
| **The notebook uses internal names.** `scenarios/heat_wave_blackout/explore.ipynb` uses `napkin.store` (`store.use`, `store.default_directory`) and `napkin.engine.edits_for`. napkin has three tables of lazy exports (`napkin/__init__.py`, `napkin/engine/__init__.py`, `napkin/model/__init__.py`), and none agrees with what its users need. The public table exports names that nothing imports through it, and omits the names of the notebook. ([Audit 4.6](audit/README.md#46-the-three-rows-of-the-notebook)) | A change to these names can break the notebook, and no test finds it. | Run the notebook after a change to `napkin/store.py` or `napkin/engine/`. | Z2: one export helper, and the names of the notebook become public. |
| **No test runs the notebook.** The test system has no tier for the notebooks ([audit 5.12](audit/README.md#512-tests-the-reference-interpreter-and-the-tools)). | The notebook can fail at a path of a model that a change removed or renamed. | Run the notebook by hand after a change to its model. | Z2: the smoke test of the notebooks (below). |
| **The libraries of the notebook have no pinned versions.** Jupyter and Matplotlib are not in `requirements.lock` or `pyproject.toml`. | A new version can change how the notebook draws its chart. Without Matplotlib, the notebook prints its table and draws no chart. | Install a Jupyter host and Matplotlib, if a chart does not draw. | Z2: an optional extra `notebook` with pinned versions in a lock file. |

## Possible future features

A feature that needs more than a row has a page of its scope and its plan in the folder
`docs/scoping/`. Its row links to that page.

| Feature | What it gives | What it needs |
| --- | --- | --- |
| **Faster declared solvers** ([scope and plan](scoping/solver-speed.md)) | Named precision profiles (`default`, `fast`) in the identity of a run, a looser tolerance of fair sharing, and a path by an interior-point algorithm. Each keeps the books, the equal shares and the bounds exact, with a fallback by name. Answers for need x1.45 and x1.7 at 30,000 places. | Three speedups that change no answer are done. The rest needs an exact polish of an interior-point answer at scale, the approval of the profiles by the owner, and an answer for the open cases. |
| **A notebook for each other package of the catalogue** (`scenarios/<package>/explore.ipynb`) | A reader changes the inputs that the story turns on and sees the outcomes. Each notebook shows what matters for its own case, as the first one does. | One notebook at a time, written for its case. |
| **A public API for what the notebook uses** | `store.use`, `store.default_directory` and `edits_for` become part of the public API, so a notebook or an application uses no internal names. | Entries in [python-api.md](python-api.md), and tests of these names as public functions. |
| **A smoke test of the notebooks** | A test that finds each notebook of the catalogue, checks that the committed file has no outputs, and runs it without a browser. | nbclient and ipykernel in the requirements of the tests. |
| **Pinned libraries for the notebooks** | The same versions of Jupyter and Matplotlib for each reader. | An optional extra `notebook` in `pyproject.toml` and the versions in a lock file. |
| **Shared helpers for the notebooks** | One copy of the code that the notebooks repeat, for example the function that runs named runs through the run store and checks that each run reached its horizon, and the table that compares two runs. | More notebooks that repeat that code first. The helpers go in `tools/`, read names from the model only, and name no package. |
| **Small spreads in a notebook** | The spread of the outcomes of a spread of the package (`spreads/<id>.json`), with fewer samples, while the reader waits. | The time of one run times the number of samples, shown before the start. The reader starts the spread. |
| **Charts of values that the model does not name** | For example, a chart of the temperature that people feel at home without power. | A named value with a label in the model first, so that the chart reads a value with its status and its evidence. |
| **The edit document as a file** | A button that saves the edit document of the settings of the notebook, for `napkin run --edits`. | A place to save it outside the checkout, so that the button adds no files to the repository. |
