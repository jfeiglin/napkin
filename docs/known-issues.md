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
| **The exact search of rule E has a limit.** Where the rates of a set depend on one another through a cycle of points or through a route, the engine finds every state of rule E by an exact search (`napkin/engine/sharing.py`). A set that needs more than 5,000 steps (`SHARING_SEARCH` of `napkin/engine/numerics.py`) takes the state that its sweeps reach, if each point agrees with it, with a note in the trace: the engine does not prove that this state is the only one or the greatest ([flows-and-solvers.md](language/flows-and-solvers.md#rates-that-depend-on-one-another); the ruling R3 under [change 36](design/decisions.md#change-36)). | In 7 of 988 random networks of the tests, a set needs more than 5,000 steps (6 of them with routes; counted on 2026-12-05, after the search prunes by the balances of linked junctions). The search then takes at most about 0.4 s, and the check of the state of the sweeps after it up to about 0.75 s (seed 1770 with routes of `test_local_sharing.py`). In each of the 7, the sweeps reach a state that each point agrees with. The oracle gives the same state, or it has no answer (seed 125 with routes), or its own search is too large (the deep seeds 974 and 1770 with routes). A larger set can stop with `sharing_undetermined`. | Name the flows of a large set of rings or routes in a declared solver. | No package of the repair |
| **A claim into a junction of a declared solver does not wait for the rank of the pipe that carries it on.** The tiers of a declared solver pass down through its own junctions (stocks at their lower bound whose flows it all names), not up ([selection order](language/flows-and-solvers.md#the-selection-order), step 3; the rulings R4 to R6 under [change 36](design/decisions.md#change-36)). A flow into a stock held at its upper bound (a full stock, or a junction at `[0, 0]`) can claim in an early tier, and the stock then makes its outflows carry that rate, before the tier of an outflow's own rank at its other end. | Seed 608 of `tests/engine/test_claim_order.py` (pipes, a strict `xfail`): f0, first at the inflow of the junction s1, claims in the first tier. s1's only outflow f3 must carry it, and the inflow of s0 ranks f3 behind f2. So f2 gets 0.5 L/h, and 1.5 L/h when f3 is closed or no flow is named. | Leave the flows into such a junction out of the solver: they keep the local sharing of their endpoints, which ranks the outflow there (in seed 608, a solver of f2, f3 and f5 gives f2 1.5 L/h). | No package of the repair: the owner decides (the final report of the repair). |
| **A set of stores that reads the rate of a moving solver stops the run.** A request or a capacity of a set of stores reads an actual rate or a result of a declared solver whose answer moves between moments. The engine integrates the set of such a solver alone (`MovingDeclared`). A declared solver follows a set that moves, but a set of stores does not follow a moving solver. Two sets whose rates read one another's rates stop with the kind `rate_relation`: one declared solver must own a relation between rates. | The run stops by name, with the kind `moving_read`, where the engine builds the two sets. | Let a declared solver own the flow that reads the rate, with a `solve_for` of its `actual_rate`: its set then follows the moving solver. | No package of the repair |
| **A condition on a rate that moves stops the run.** A trigger, a reset or a gate (`when`, `reset when`, `until`) reads the actual rate or the served fraction of a flow of a set whose rates move between moments, or a result of a solver whose problem moves. To certify the first contact of a condition, the engine bounds how far each value that it reads moves in a step (`triggers.Triggers._forms`): a level, a time, and a sum of them with weights that hold between moments, through formulas. Sharing gives a rate anew at each state, so the engine has no such bound for it, and it never polls at fixed times ([events.md](language/events.md#when-the-engine-reads-a-condition)). | The run stops by name, with the kind `contact_uncertified`, where the condition is first watched. A tank at 10 L whose outflow asks `this.water / (2 h)` stops at 0 h with `when this.out.actual_rate <= 2 L/h`, and with `until` the same. | Compare what gives the rate: the level (`this.water <= 4 L`) or the request (`this.out.request <= 2 L/h`), which fire at 1.83 h. Or read the rate at the ticks of a clock, a trigger on `t` with `reset after D` and a test of the rate in its stage, which sees it at the next tick. | No package of the repair |
| **A stock whose traffic is many orders above its own scale holds its level only to the roundoff of that traffic.** A stock has one level, a float ([change 37](design/decisions.md#change-37)). Each amount that goes in or out rounds the level to the last place of the sum, so after a traffic many orders above the scale of the stock, its level is right only to the roundoff of that traffic. A comparison of the stock at its own scale can then decide on that roundoff. | 1,000 deposits of 1 mL into a tank of 4,000,000 L each round to the last place of 4,000,000 L (4.7 × 10⁻¹⁰ L), and leave the tank 1.6 × 10⁻⁷ L above what they paid. Once the bulk and the refund of 1 L have left, those 1.6 × 10⁻⁷ L stay, and a further move of 10⁻⁷ L out of the tank goes, where exact sums refuse it. `tests/engine/test_mixed_inventory.py::test_repeated_small_deposits_pay_the_refund_and_leave_no_extra_inventory[0.001-1000]` holds it as a strict `xfail`. | Count small amounts in a stock of their own, apart from a stock that carries a bulk many orders larger. | No package of the repair: the owner decides (the final report of the repair). |

### Smaller defects

[Section 3.10 of the audit](audit/README.md#310-smaller-defects) gives the evidence of each row.

| Defect | Fixed by |
| --- | --- |
| Some handlers catch each exception around reads that run method code (`moment.py`, `occurrences.py`, `integrate.py`). They can turn a fault of the engine into an answer of the model. No masked fault is known. | No package of the repair |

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
