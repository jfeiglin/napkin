# The reproductions of the audit

This folder holds the models and the scripts that repeat the results of the
[audit of December 2026](../README.md). Each one ran at commit `3cefe5f` to give the outputs below.
None changes a file. A script that changes the behaviour of the engine does it in memory, and says
so.

## How to run

Run each command from the root of the repository, with the Python of the project. The run store is
off, so that each command calculates its run.

```text
export NAPKIN_STORE=off
python docs/audit/repro/run_scn.py docs/audit/repro/pulse.scn --value tank.seen --at 19
python docs/audit/repro/run_scn.py docs/audit/repro/pulse.scn --value tank.seen --at 19 --method sparse
napkin run docs/audit/repro/pulse.scn --value tank.seen --at 19h
```

- `run_scn.py` compiles one model text and runs it. It prints the sets of the plan, the methods that
  the run built, the failure and the values that you name.
- `--method sparse` runs each connected set of stocks whose rates move on Sparse
  (`Configuration.method`). At commit `3cefe5f`, the script had the option `--limit 0` in its place,
  which set the limit of the size of a Component in memory. The tests of the engine choose a method
  with `Configuration.method`.
- `napkin run` takes the same file, because `units.json` is in this folder. It uses the method of
  the plan.

## The models

"Plan" is the method that the plan chooses. "Sparse" is the same model on Sparse (`--limit 0` at `3cefe5f`).

| Model | Section | Plan | Result with the method of the plan | Result on Sparse |
| --- | --- | --- | --- | --- |
| `goal_plain.scn` | 3.1 | Component | Stops. The failure entry is at 0 h: "Negative flow rates: ['tank.grow']". The record holds no value after 0 h. | Stops at 170.532 h: "Negative flow rates: tank.grow asks -1.13145e-10 at 182.937 h". |
| `goal_max.scn` | 3.1 | Component | Stops at 295.870 h: "cannot resolve the departing comparisons at 295.87 h: 0 L against 2 L - tank.level". | Stops at 340.641 h with the same text. |
| `logistic.scn` | 3.1 | Component | Stops. The failure entry is at 0 h: "Negative flow rates: ['pop.grow']". | Stops at 109.033 h: "pop.grow asks -3.98409e-09 at 115.416 h". |
| `pulse.scn` | 3.2 | Component | `tank.seen` = 2.0 L at 19 h. Right. | `tank.seen` = 0.0 L at 19 h. No failure. `tank.x` reads 10.975 L at 9.5 h, above the mark of 10.9 L. Since repair 1: `tank.seen` = 2.0 L, as on Component. |
| `pulse_plan_picks_sparse.scn` | 3.2 | Sparse; Component since L3 | `tank.seen` = 0.0 L at 19 h in place of 2 L. No failure. Since L3 (2026-12-04): 2.0 L, on Component. | The same. Since repair 1: 2.0 L. |
| `pulse_resolution.scn` | 3.2 | Sparse; Component since L3 | `tank.seen` = 0.0 L at 19 h in place of 2 L, with `resolution 0.25 h`. Since L3 (2026-12-04): 2.0 L, on Component. | The same. Since repair 1: 2.0 L. |
| `refuse.scn` | 3.3 | Component | Stops at 0 h: "tank.level: rests on a bound between a flow in and a flow out whose rates move …". | Completes. `tank.fill.actual_rate` = `tank.drain.actual_rate` = 3.0 L/h at 0 h. |
| `remedy_formula.scn` | 3.3 | Component | Stops at 0 h with the same text. | Completes: 1.0 L/h at 0 h. |
| `remedy_copy.scn` | 3.3 | Component | Completes: 1.0 L/h at 0 h, 0.60653 L/h at 1 h. | |
| `pulse_three_answers.scn` | 3.4 | Component | `tank.x` = 7.5 L at 5 h, `tank.seen` = 2.0 L at 19 h. Right. | `tank.x` = 7.5 L, `tank.seen` = 0.0 L. No failure. Since repair 1: `tank.seen` = 2.0 L, as on Component. |
| `tier.scn` | 3.7, 4.4 | Lines | `pool.stock` = -3e-17, -3e-16, -3e-15 L at 1, 10, 100 h. `pool.rival.actual_rate` = 0.0909 L/h, `line.ship.actual_rate` = 0.909 L/h. | |
| `slide.scn` | 4.1 | Lines | Stops at 0 h: "queue.stock: local sharing has no rates that hold just after the moment …". | |
| `big_legs.scn` | 4.2 | Lines | Stops at 3.3333332555555573 h: "incompatible crossing levels of tank.water at 3.33333 h: tank.water targets 0 from 2.1111098899999999e-09 …". | |
| `big_legs_scaled.scn` | 4.2 | Lines | Completes. `tank.water` = 2.11e-09 L at 5 h. | |
| `order_one_tank.scn` | 4.4 | Lines | `src.f1.actual_rate` = 0.8333 L/h, `src.f2.actual_rate` = 0.1667 L/h. | |
| `order_two_tanks.scn` | 4.4 | Lines | `src.f1.actual_rate` = 1.0 L/h, `src.f2.actual_rate` = 0.0 L/h. No failure. | |
| `relay.scn` | 4.5 | Component | Stops at 5 h: "chattering: the rates switch back and forth at plant.stock; neither side of it holds". By design. | Stops at 5 h. The message has a second clause "chattering: …" about a condition that the model does not hold. |
| `soft_request.scn` | 3.3 | Lines | `tank.fill.actual_rate` = 3.0 L/h at a request of 1.0 L/h. By design (D15). | |
| `tangent.scn` | 4.3 | Sparse | At `b87e85c`: stops at 707.107 h, "Integration made no progress". The release takes a net rate of 1e-12 L/h. The cubic of the next step dips 2.5 units in the last place below the bound, and the search for a crossing gives the start of the step. | The same. |

## The scripts

| Script | Section | What it prints |
| --- | --- | --- |
| `window.py one` | 3.2 | Component. The level is above the mark for 12.649119 h. The engine counts 12.649162 h. |
| `window.py two` | 3.2 | The same level with its feed in two inflows: Sparse. The engine counts 0.000000 h. No failure. Since L3 (2026-12-04) the plan chooses Component, which counts 12.649061 h. |
| `window.py one 2e-5` | 3.2 | Component. Exact 40.000254 h. The engine counts 40.000237 h. |
| `window.py two 2e-5` | 3.2 | Sparse. Exact 40.000254 h. The engine counts 4086.599205 h. No failure. Since L3: Component, which counts 40.000273 h. |
| `boundary_150.py 146` | 3.3 | 150 stocks: `('component', 150)`. The run stops at 0 h. Since L3 (2026-12-04) the run completes: a, b, c, d = 77.880078, 0.0, 0.0, 22.119922 at 0.25 h. |
| `boundary_150.py 147` | 3.3 | 151 stocks: `('sparse', 151)`. The run completes: a, b, c, d = 77.880078, 0.0, 0.0, 22.119922 at 0.25 h. Since L3 (2026-12-04): `('component', 151)`, with the same values. |
| `component_refusals.py` | 3.3 | Seed 38 of `tests/engine/test_clock_moments.py`: Component stops at 2 h, the reference interpreter completes, and Sparse completes within 8.88e-16 of the reference. `0 200 600` runs the 200 seeds. |
| `oracle_rises.py` | 3.4 | The reference interpreter on `pulse_three_answers.scn`: `tank.x` = 2.0, 9.95025, 12.45025, 4.35025 L at 1, 5, 10, 19 h, and `tank.seen` = 10.1 L. With `_rises` changed in memory: 1.9, 7.5, 10.0, 1.9 L, and 2.0 L. |
| `oracle_rises.py core` | 3.4 | The same model without the stock `seen` and its flow: 2 stocks, 3 flows. The reference interpreter gives `tank.x` = 2.0, 10.0, 20.0, 38.0 L: the outflow never starts. With `_rises` changed in memory: 1.9, 7.5, 10.0, 1.9 L. |
| `resume.py` | 3.5 | washington_dc stops at 155.4375 h. `Run.restored` refuses the checkpoint: 1 of 753 values differs (`fairfax_water.finished`, on Sparse). It takes 10 to 30 s. Fixed by L2 (2026-12-04): the resumed run gives the record of the run with no stop, bit for bit. |
| `uncaught_refusals.py` | 3.6 | Three programs that the check of a program accepts. `run()` raises `napkin.engine.timeline.plan.Outside` for each one. |
| `front_ends.py` | 3.9 | `Builder` accepts `8 L + 1 h`: the stock starts at 9.0 L, and the run completes. The compiler of model text refuses: "+ needs one dimension on both sides: L and h". |
| `report_cost.py` | 3.10 | iv_fluid_shortage, 180 values: the run takes 0.14 s, the read 0.017 s and the report 0.36 s. The times change with the machine. After repair 12, the script times two reports: the report of the text of `napkin run` takes 0.011 s (it builds no evidence trail), and the report with the trails 0.17 s. |

## What is not here

- The 167 small models and the 742 scan runs of review [x2](../reviews/x2-known-issues-repro.md).
  That review gives its smallest models in full.
- The runs of the prototype (sections 4.2 and 4.3). Each takes minutes. The review gives the
  commands and the inputs.
- The measurements of review [x3](../reviews/x3-perf-experiments.md).
