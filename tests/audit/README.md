# The audit cases

This folder holds the tests of two audits. Each test runs a small model through the compiler, the
engine, the program file, the evidence check or the command.

Run them from the root of the checkout:

```sh
NAPKIN_STORE=off .venv/bin/python -B -m pytest -q tests/audit
NAPKIN_STORE=off .venv/bin/python -B -m pytest -q -m deep tests/audit
```

## The audit of December 2026

The [audit](../../docs/audit/README.md) gives a reproduction for each defect that it found
(`docs/audit/repro/`). These tests make each reproduction a test. Each test asserts the right answer:
a closed form, the reference interpreter, the reference of high precision
(`tests/reference/precise.py`), or a decision of the owner (decisions.md, changes 36 to 43).

| File | Reproductions |
| --- | --- |
| `test_repro_models.py` | `slide`, `order_one_tank`, `order_two_tanks`, `tier`, `big_legs`, `big_legs_scaled`, `refuse`, `remedy_formula`, `remedy_copy`, `soft_request`, `tangent` |
| `test_repro_feedback.py` | `goal_plain`, `goal_max`, `logistic`, `relay` and the four `pulse` models, against the reference of high precision |
| `test_repro_scripts.py` | `window.py`, `boundary_150.py`, `component_refusals.py`, `uncaught_refusals.py`, `front_ends.py`, `oracle_rises.py`, and a declared solver over 21 stocks that move (section 3.8) |
| `test_repro_resume.py` | `resume.py` on washington_dc (a `deep` test), `models/resume_rest.scn`, a small model with a Sparse set, and `models/resume_relay.scn`, `relay` with stops while its stock rests on the switch |

`models/` holds a copy of each model of `docs/audit/repro/`, `resume_rest.scn` and
`resume_relay.scn`. `repro.py` compiles a model and runs it with the method that the plan
chooses. No test patches the engine.

Section 6.7 of the audit lists code that models can reach and that only synthetic tests ran.
`test_reachable_code.py` runs the code of each row with a model, as text in the file. The answers come
from closed forms and from the matrix exponential of mpmath. In row 5, the models of the file do not
reach the body of `RateGuard._order`.

A test that fails today is a strict `xfail`. Its reason names the section of the audit and the
package of the repair, for example `audit 3.2; package R1`. When that package changes the answer,
the test passes, and pytest reports the strict `xfail` as a failure. Then remove the mark.

`report_cost.py` (section 3.10) measures time. A limit of time depends on the machine, so
`test_report_cost.py` runs the script and counts the work of the reports, not their time.

## The audit at 5d9409b

An earlier audit tested the branch `claude/blissful-heisenberg-5me2hn` at `5d9409b`, against the
revision `8e422da`. Its tests are the other files of this folder. Each test asserts the expected
public behavior. Several parameterizations are controls that passed at that revision.

The smallest example of a hard cap is also a scenario, in `valve/`:

```sh
NAPKIN_STORE=off .venv/bin/napkin run tests/audit/valve --at 1h,2h \
    --value plant.tap.request,plant.tap.capacity,plant.tap.actual_rate,plant.water
```

The tap opens at 0.5 h. Its capacity of 1 L/h limits it, so the water is 1.5 L at 2 h. The command
prints these values:

| Value | 1 h | 2 h |
| --- | ---: | ---: |
| Requested, L/h | 2 | 2 |
| Capacity, L/h | 1 | 1 |
| Actual, L/h | 1 | 1 |
| Water, L | 0.5 | 1.5 |

At `5d9409b` the actual rate was 2 L/h, and the water was 1 L and 3 L. That defect is repaired.

### Flow rates and inventory

- **test_gate_capacity.py**: a 1 L/h pipe receives a 2 L/h request after 0.5 h. It delivers 1.5 L
  by 2 h. At `5d9409b` the run delivered 3 L and reported an actual rate of 2 L/h with a capacity of
  1 L/h. A hard cap on the endpoint that receives the flow worked.
- **test_flow_refund.py**: a flow whose rate rises from 0 to 0.1 L/h delivers 0.05 L in one hour.
  After a stage takes the starting inventory of the pool, the pool refunds the loss of the donor. At a
  million litres, an empty event at 0.5 h decided whether the refund of 0.05 L succeeded at
  `5d9409b`. At ten million litres, the rising rate failed at `8e422da` too. A constant rate is the
  control. A stage that assigns the same constant formula at 0.25 h could make it fail.
- **test_move_all.py**: a store of an event starts at 4,000,000 L and receives 2/3 L more. At
  `5d9409b`, `move batch from batch to this.bulk` left about 1.67e-10 L, and the event did not
  finish. At `8e422da` the store became empty, and the event finished.

### Scenario authoring

- **test_stage_allocation.py**: a stage changes the priority on a stock with two competing requests,
  or it restores proportional sharing. At `5d9409b` the compiler refused the four models. They cover
  stores on an entity and stores on an occurrence. The specification
  ([spec.md](../../docs/design/spec/spec.md)) describes the restore of proportional service, and an
  allocation that changes when the flows share again. `tests/engine/test_occurrences.py` has a
  counterpart that a program builds.
- **test_indirect_capacity.py**: an event sets the capacity of the flow or the stock endpoint of
  another event at 1 h. At `5d9409b` a short reference failed at the setup, and a full lookup raised
  the exception `Outside`. A starting capacity of 5 L/h made the four controls work. The tank then
  reads 10, 8 and 7.5 L at 0, 1 and 2 h.
- **test_guards_and_edits.py**, the formula tests: a guarded stage reads a quantity inline or by
  its name. At `5d9409b` the two forms gave different decisions: in the example of days and hours,
  the inline guard skipped and the named guard fired. In the example of a subtraction with a large
  offset, it was the opposite. At `8e422da` the two forms agreed. These models use only literal
  arithmetic, with no stock that moves and no solver.
- **test_guards_and_edits.py**, the command tests: with a closed maximum of 9007199254740992, the
  command refused an edit of 9007199254740993 in JSON and accepted 9007199254740993.0. The same
  disagreement occurred above 0.6 between a bare JSON number and a quantity in a string. It occurred
  at both revisions.

### Evidence

- **test_live_flow_evidence.py**: two pipes that events own join a stock and leave it. The sum of the
  requests of the connected flows reads 1, 3, 2 and 0 L/h in the order of time. At `5d9409b` the trail
  of the sum did not hold the source of each request, with full and with selective records. A read of
  each request credits its source.
- **test_compiled_evidence.py**: two members change the meter reading of a template, and each cites
  its source. The total is 5 L and credits both. A change of the description of one source leaves the
  compiled file the same, byte for byte, and its side table too. A reader of the compiled file alone
  cannot find the citation of a member. The total stays correct.
- **test_fractional_unit_evidence.py**: with a dimension exponent of 0.1, a value of 1 in a
  registered unit and a cited datum of 1 in the same unit got different dimensions. The control with
  0.5 passes. Both passed at `8e422da`. No datum of the catalogue uses fractional dimensions.

At `5d9409b`, the 31 cases of this bundle gave 22 failed assertions and nine passing controls.
