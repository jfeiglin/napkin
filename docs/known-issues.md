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
| **A store cannot slide on its bound.** Two stocks and three plain flows reach it: an empty queue whose outflow shares the inflow capacity of a sink with a rival. Local sharing orders the claims of the whole coupled part by the flags of the bounds (rule T). So the flag "held" also moves a claim to a later tier, and no state of the flag holds. ([Audit 4.1](audit/README.md#41-a-store-cannot-slide-on-its-bound); `slide.scn`) | The run stops by name: "local sharing has no rates that hold just after the moment … the rates switch back and forth at its bound". `slide.scn` stops at 0 h, where each flow can get 1 L/h. 8 of the 104 runs of the sweeps of the cyber prototype stop with this text. | Read the run up to its stop, or change the model so that the shared store does not empty. | E2: rule E ([change 36](design/decisions.md#change-36)). The patch of the sliding bound does not merge. |
| **A residue of roundoff stops the run.** A stock has an exact balance and a float level. At a contact, the engine corrects the balance on the legs that move the stock. It refuses a correction that splits the served fraction of a flow with legs. ([Audit 4.2](audit/README.md#42-incompatible-crossing-levels-a-residue-of-roundoff-stops-the-run); `big_legs.scn`) | The run stops by name: "incompatible crossing levels of tank.water at 3.33333 h … would split the served fraction of tank.drain". In `big_legs.scn`, a stock of 10⁸ L stops with a residue of 2 × 10⁻¹⁷ of the amount that moved. 7 of the 104 runs of the sweeps of the cyber prototype stop with this text. | Declare a `scale` near the size of the stock: with `scale 100000000 L`, `big_legs.scn` completes (`big_legs_scaled.scn`). | D2: one float level for each stock, with a checked residue ([change 37](design/decisions.md#change-37)). |
| **A crossing whose comparison band is below the roundoff of its values cannot be certified.** The engine places a crossing of a comparison within the comparison band of the compared quantity. Where that band is smaller than the roundoff of the values (a formula with no unit and a small scale, or a quotient), the residual at the crossing is larger than the band, and the run stops by name. ([Audit 4.3](audit/README.md#43-integration-can-make-no-progress-where-many-rates-chatter) had a stop of "no progress" at the same place in the prototype; package N2 fixed it, and its small model `repro/tangent.scn` completes.) | The strongest run of the cyber prototype (AI's uplift 3× its central curves, central danger) passes 9680.59 h and stops at 108,539 h, with the kind `contact_uncertified`: "the crossing of 1 and operators_cna_upkeep.max_hours / cna_upkeep.hours_needed … cannot be certified". A comparison of `clock²/mark²` with a number stops in the same way. | Read the run up to its stop. | F6: the floors of the comparison bands at compile time ([change 40](design/decisions.md#change-40)). C1: one locator of crossings. |
| **A distant stock changes a local split in a jump.** Rule T puts a claim that meets two endpoints in the later tier at both. So a stock two steps away changes a split at an endpoint, and claims that share no endpoint can end at one served fraction. ([Audit 4.4](audit/README.md#44-fair-sharing-equalizes-service-across-a-whole-tier); `tier.scn`, `order_one_tank.scn`, `order_two_tanks.scn`) | Wrong answers with no failure and no near-tie. In `tier.scn`, `rival` and `ship` share no endpoint, and each gets 1/11 of its request. `order_one_tank.scn` gives `f1` 5/6 L/h and `f2` 1/6 L/h. With a second full tank behind the first, `order_two_tanks.scn` gives 1 L/h and 0 L/h. | Nothing reliable. A declared solver can state the split that a model needs. | E2: rule E ([change 36](design/decisions.md#change-36)). |
| **A relay stops by name.** A rate switches on a level, and no side of the switch holds. Example: a flow of 3 L/h while a stock is at or below 10 L, and an outflow of 2 L/h. [numerics.md](language/numerics.md) gives this stop as the rule today. ([Audit 4.5](audit/README.md#45-a-relay-stops-by-name-by-design); `relay.scn`) | The run stops at the first contact: "chattering: the rates switch back and forth at plant.stock; neither side of it holds". A thermostat stops in the same way. | Write the switch with two levels: one level to start the flow and one to stop it. | C2: the stock rests at the level, at the average rate of Filippov, with an entry in the trace ([change 38](design/decisions.md#change-38)). |
| **A stock that is held on its bound moves through it.** The rates of a held stock come from a linear program, and they balance to roundoff only. The exact balance then integrates that residue. ([Audit 3.7](audit/README.md#37-a-stock-that-is-held-on-its-bound-moves-through-it); `tier.scn`) | `pool.stock`, in `[0 L,]`, reads -3e-17 L at 1 h, -3e-16 L at 10 h and -3e-15 L at 100 h. The drift is far inside the comparison band, so no decision changes, but the reading breaks the range. | Read a stock within its comparison band of a bound as on the bound. | D2: the level of a held stock does not move ([change 37](design/decisions.md#change-37)). |

### Interfaces of the engine

| Issue | Effect | What to do now | Fixed by |
| --- | --- | --- | --- |
| **A checkpoint of a catalogue model does not resume from its saved state.** The saved state of a run lacks `Run.opening_levels`. `saved.py` lists the state of each class field by field, and nothing reports a field that the list misses. ([Audit 3.5](audit/README.md#35-a-checkpoint-of-a-catalogue-model-does-not-resume-from-its-saved-state); `resume.py`) | `Run.restored` refuses the checkpoint of `washington_dc` at 155.4375 h: "its saved state does not make its state again". `napkin play --from`, `Session.load` and `timeline.resume` refuse it too. On a small model with a set on the Sparse method, the restored run continues. But its record differs from the record of the run that did not stop. | Continue the stopped run in its own process, or run the model again from the start. | D2 and Z1: a run resumes from its declared state only, bit for bit ([change 39](design/decisions.md#change-39)). |

### Smaller defects

[Section 3.10 of the audit](audit/README.md#310-smaller-defects) gives the evidence of each row.

| Defect | Fixed by |
| --- | --- |
| Each `read()` makes a new `Reader`, which makes a plan and replays the trace. | X1 |
| Some handlers catch each exception around reads that run method code (`moment.py`, `occurrences.py`, `integrate.py`). They can turn a fault of the engine into an answer of the model. No masked fault is known. | No package of the repair |
| A starting value that reads itself through a key or a collection passes the check of the program. Then `run()` raises an `AssertionError` (`run.py`, `_starting`), not a failure of the kind `reads_itself`. Z2 found it; `tests/engine/test_refusals.py` holds its strict `xfail`. | The owner of `run.py` (D2) |

### The notebook

| Issue | Effect | What to do now | Fixed by |
| --- | --- | --- | --- |
| **The notebook stops at its paired spreads.** `scenarios/heat_wave_blackout/results/paired-spreads.json` names an older revision of the model: the repair changed the bytes of each program, so the hash of the model. The deep test of the notebooks (`tests/test_notebooks.py`) runs the notebook, and it expects this stop (a strict `xfail`). | The notebook stops at the cell of the paired spreads: "The paired results belong to a different model revision." The cells after it do not run. | Write the paired spreads again: `python -B -m tools.publish --write --scenario heat_wave_blackout --sample-spreads`. | The refresh of the committed summaries after the last change of the programs of the repair. |

## Possible future features

A feature that needs more than a row has a page of its scope and its plan in the folder
`docs/scoping/`. Its row links to that page.

| Feature | What it gives | What it needs |
| --- | --- | --- |
| **Faster declared solvers** ([scope and plan](scoping/solver-speed.md)) | Named precision profiles (`default`, `fast`) in the identity of a run, a looser tolerance of fair sharing, and a path by an interior-point algorithm. Each keeps the books, the equal shares and the bounds exact, with a fallback by name. Answers for need x1.45 and x1.7 at 30,000 places. | Three speedups that change no answer are done. The rest needs an exact polish of an interior-point answer at scale, the approval of the profiles by the owner, and an answer for the open cases. |
| **A notebook for each other package of the catalogue** (`scenarios/<package>/explore.ipynb`) | A reader changes the inputs that the story turns on and sees the outcomes. Each notebook shows what matters for its own case, as the first one does. | One notebook at a time, written for its case. |
| **Shared helpers for the notebooks** | One copy of the code that the notebooks repeat, for example the function that runs named runs through the run store and checks that each run reached its horizon, and the table that compares two runs. | More notebooks that repeat that code first. The helpers go in `tools/`, read names from the model only, and name no package. |
| **Small spreads in a notebook** | The spread of the outcomes of a spread of the package (`spreads/<id>.json`), with fewer samples, while the reader waits. | The time of one run times the number of samples, shown before the start. The reader starts the spread. |
| **Charts of values that the model does not name** | For example, a chart of the temperature that people feel at home without power. | A named value with a label in the model first, so that the chart reads a value with its status and its evidence. |
| **The edit document as a file** | A button that saves the edit document of the settings of the notebook, for `napkin run --edits`. | A place to save it outside the checkout, so that the button adds no files to the repository. |
