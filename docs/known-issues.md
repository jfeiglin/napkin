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
| **A crossing whose comparison band is below the roundoff of its values cannot be certified.** The engine places a crossing of a comparison within the comparison band of the compared quantity. Where that band is smaller than the roundoff of the values (a formula with no unit and a small scale, or a quotient), the residual at the crossing is larger than the band, and the run stops by name. ([Audit 4.3](audit/README.md#43-integration-can-make-no-progress-where-many-rates-chatter) had a stop of "no progress" at the same place in the prototype; package N2 fixed it, and its small model `repro/tangent.scn` completes.) | The strongest run of the cyber prototype (AI's uplift 3× its central curves, central danger) passes 9680.59 h and stops at 108,539 h, with the kind `contact_uncertified`: "the crossing of 1 and operators_cna_upkeep.max_hours / cna_upkeep.hours_needed … cannot be certified". A comparison of `clock²/mark²` with a number stops in the same way. | Read the run up to its stop. | F6: the floors of the comparison bands at compile time ([change 40](design/decisions.md#change-40)). C1: one locator of crossings. |
| **A relay stops by name.** A rate switches on a level, and no side of the switch holds. Example: a flow of 3 L/h while a stock is at or below 10 L, and an outflow of 2 L/h. [numerics.md](language/numerics.md) gives this stop as the rule today. ([Audit 4.5](audit/README.md#45-a-relay-stops-by-name-by-design); `relay.scn`) | The run stops at the first contact: "chattering: the rates switch back and forth at plant.stock; neither side of it holds". A thermostat stops in the same way. | Write the switch with two levels: one level to start the flow and one to stop it. | C2: the stock rests at the level, at the average rate of Filippov, with an entry in the trace ([change 38](design/decisions.md#change-38)). |
| **The test of one answer of rule E is not a proof on some rings and routes.** Where rates depend on one another, the engine finds the fixed point of rule E by sweeps from the least and the greatest responses of the points (`napkin/engine/sharing.py`), and two equal limits stand for one answer. On a ring of stores at their bounds, or with routes, some fixed points are no limit of the sweeps; with routes and legs, the sweeps can also go around without a limit. Where rule E has several fixed points and one of them is the greatest, the run must use it (the ruling R2 under [change 36](design/decisions.md#change-36)), and the sweeps can miss it. (Package E2; `SMALL_SWEEP_LIMITS` and `ROUTE_SWEEP_LIMITS` of `tests/engine/test_local_sharing.py`, and the tables of `test_local_sharing_rule.py` and `test_stale_rates.py`) | In 8 of about 950 random networks of the tests, the engine stops with `sharing_undetermined` where rule E has a greatest fixed point; in 2 more, it stops where the oracle has one fixed point. The deep seeds of `test_local_sharing.py` and `test_stale_rates.py` find 27 more networks: 14 such stops; 4 answers where rule E has several fixed points, none of them the greatest, and one class at each endpoint gives none; 2 answers other than the answer of the oracle; 5 stops because the sweeps end near a fixed point at zero, not on it, and so move a store past its bound; and 2 problems that are too large for the oracle. The census of rule E finds one fixed point in each problem of the cases of `tools/verify.py` (`docs/audit/rule-e-census.md`). | Name the flows of the ring or of the route in a declared solver. | E2: a method that proves the answer where the sweeps do not, and the greatest state (the ruling R2). |
| **A set of stores that reads the rate of a moving solver stops the run.** A request or a capacity of a set of stores reads an actual rate or a result of a declared solver whose answer moves between moments. The engine integrates the set of such a solver alone (`MovingDeclared`). A declared solver follows a set that moves, but a set of stores does not follow a moving solver. Two sets whose rates read one another's rates stop with the kind `rate_relation`: one declared solver must own a relation between rates. | The run stops by name, with the kind `moving_read`, where the engine builds the two sets. | Let a declared solver own the flow that reads the rate, with a `solve_for` of its `actual_rate`: its set then follows the moving solver. | No package of the repair |
| **A stock whose traffic is many orders above its own scale holds its level only to the roundoff of that traffic.** A stock has one level, a float ([change 37](design/decisions.md#change-37)). Each amount that goes in or out rounds the level to the last place of the sum, so after a traffic many orders above the scale of the stock, its level is right only to the roundoff of that traffic. A comparison of the stock at its own scale can then decide on that roundoff. | 1,000 deposits of 1 mL into a tank of 4,000,000 L each round to the last place of 4,000,000 L (4.7 × 10⁻¹⁰ L), and leave the tank 1.6 × 10⁻⁷ L above what they paid. Once the bulk and the refund of 1 L have left, those 1.6 × 10⁻⁷ L stay, and a further move of 10⁻⁷ L out of the tank goes, where exact sums refuse it. `tests/engine/test_mixed_inventory.py::test_repeated_small_deposits_pay_the_refund_and_leave_no_extra_inventory[0.001-1000]` holds it as a strict `xfail`. | Count small amounts in a stock of their own, apart from a stock that carries a bulk many orders larger. | No package of the repair: the owner decides (the final report of the repair). |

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
