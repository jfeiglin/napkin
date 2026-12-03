# The census of rule E: rule E against the local sharing of today

Package E1, wave 1. The engine is not changed: this page says what package E2 will change.

## Method

- One run of `python -B -m tools.verify capture <tmp> --set all --jobs 2` (258 cases) at commit
  7c60fd7 (the engine of 4ccf8a0: package E1 changes tests only) with a temporary probe (never
  committed, reverted after the run). The scenarios of `tests/language/corpus` are not in the
  census: they compile, but they have no configuration to run.
- The probe records each sharing problem that the engine solves, and the answer, at these places:
  - `network.Instant._solved`: every coupled part of every way that uses `Instant` (lines, sparse,
    saved, the settle of each moment, the flows that a declared solver does not name), with the
    method (`_paired`, `_grouped`, `_general`). A part that couples nothing (`alone`) is counted only:
    rule E and rule T are the same there.
  - `network.paired_rates`: each call (the `_paired` closed form, `component._pair`, the paired copy
    in `declared._paired_answer`).
  - `lines._downstream`: the coupled part of each flow that it sets again, with the values after it.
  - `component.Held.bound_allocation`: each cut at the bounds of a component.
  - `family._start`: counted only. A family set has one flow, so rule E and rule T are the same.
- Each distinct problem of a case (the same inputs and answer) is kept once, with the number of
  calls that it stands for and the first time at which it was seen. At most 3000 problems (and
  200,000 connections) are kept for each case and place; the totals say where more were seen.
- Each kept problem is solved by the exact oracle `tests/reference/sharing.py` (commit 85635d9),
  every fixed point is checked against the definition (`check`), and the unique values are compared
  with the engine's. "Change" is the largest |today - rule E| / max(1, |today|, |rule E|) over the
  flows of the problem.

## What the probe saw

- `network.Instant._solved`: 1,296,149 calls; 40,875 distinct problems in the cases, 39,369 kept
  (two cases of `heat_wave_blackout` saw more than 3000).
- `network.paired_rates`: 118,839 calls, all from the `_paired` closed form of `Instant`; 10,394
  distinct problems in the cases, all kept.
- `family._start`: 2,415 calls.
- `lines._downstream`, the cuts of `component.Held`, `component._pair` and
  `declared._paired_answer`: no call in `--set all`. Rule E is not compared there.
- All the coupled problems come from four models: `heat_wave_blackout`, `iv_fluid_shortage`,
  `prototype` and `water_controls_wipe`. Each stock on a bound in them is empty (on its lower
  bound). No coupled part has a full stock, a junction, a route or an endpoint request; 1,761 of
  the problems compared have a priority, and 3,895 have a flow with legs. Thus `--set all` does not
  try the parts of rule E for full stocks (push), junctions, routes and endpoint requests. The
  repro models below and the tests of the oracle try them.

## Totals

- Cases: 251 make a call that the probe records; 235 have a coupled sharing problem.
- Calls by site (all cases): family 2415, instant 1296149, paired 118839.
- Problems compared (distinct in each case): 39369; the oracle gives one fixed point for 39356, more than one for 0, none for 0, and no answer (past its size, or an error) for 13.
- Rule E changes the answer (relative change above 1e-06) in 0 problems of 0 cases. The others are the same, or differ by rounding only: 16154 at most 1e-12, 840 between 1e-12 and 1e-06.
- Calls that these changed problems stand for: 0, of 1293169 calls of the problems compared.
- Changes by the method of today: none.

| Place | Calls | Problems compared | One fixed point | Several | No answer | Change |
| --- | --- | --- | --- | --- | --- | --- |
| instant | 1296149 | 39369 | 39356 | 0 | 13 | 0 |
| paired | 118839 | 10394 | 10394 | 0 | 0 | 0 |

The `paired` rows are the calls of `paired_rates`; the `_paired` parts of `instant` are the same
problems, so the totals above count them once, at `instant`.

Cases where the probe kept fewer distinct problems than it saw (the rest are not compared):

- heat_wave_blackout:clearance_inspections (instant): 3000 kept of 3348
- heat_wave_blackout:fixed_inspections (instant): 3000 kept of 4158

## Cases that change

A problem is one distinct instant of local sharing in the case (its inputs and the answer of today);
"calls" counts the evaluations that it stands for; the times are those at which each was first seen.

None.

## The largest changes

None.

## Problems with more than one fixed point

None.

## Problems that the oracle does not answer

- iv_fluid_shortage:expedited_quality_review at 1031.0 h (instant, _general): large time; 14 lines of problem
- iv_fluid_shortage:expedited_quality_review at 1248.25 h (instant, _general): large time; 14 lines of problem
- iv_fluid_shortage:expedited_quality_review at 1440.0 h (instant, _general): large time; 16 lines of problem
- iv_fluid_shortage:fixed_quality_review at 1031.0 h (instant, _general): large time; 14 lines of problem
- iv_fluid_shortage:fixed_quality_review at 1320.25 h (instant, _general): large time; 14 lines of problem
- iv_fluid_shortage:fixed_quality_review at 1440.0 h (instant, _general): large time; 16 lines of problem
- iv_fluid_shortage:followup_quality_review at 1200.25 h (instant, _general): large time; 14 lines of problem
- iv_fluid_shortage:followup_quality_review at 1440.0 h (instant, _general): large time; 16 lines of problem
- iv_fluid_shortage:minimal_persistent at 1336.25 h (instant, _general): large time; 14 lines of problem
- iv_fluid_shortage:minimal_persistent at 1440.0 h (instant, _general): large time; 16 lines of problem
- iv_fluid_shortage:subpar_persistent at 1031.0 h (instant, _general): large time; 14 lines of problem
- iv_fluid_shortage:subpar_persistent at 1248.25 h (instant, _general): large time; 14 lines of problem
- iv_fluid_shortage:subpar_persistent at 1440.0 h (instant, _general): large time; 16 lines of problem

### The three problems past the time of the oracle

The 13 rows above are three distinct problems of `iv_fluid_shortage`, the same in its cases. In each,
many points are exactly at their limits at the same time, so many sets of binding reasons give the
same values, and the search of the oracle took more than 20 s. A second run of the oracle, with no
cap of 20 s, and a hand check give the
answer of today in each:

- At 1031 h (also 1200.25 h and 1336.25 h): `other_makers.supply` puts 20 in the empty buffer, and
  `to_hospitals` (first class of `other_makers.buffer.outflow`, capacity 20) takes all 20 to the empty
  `resuscitation_reserve.stock`. The leg `resuscitation_reserve_used` of `complete_course` asks 20 at
  served fraction 1, so the reserve offers fraction 1. `resuscitation_patients.eligible.outflow`
  (capacity 12.5) has the claims 10 (the leg `timely` at fraction 1) and 2.5 (`miss_course`), and
  serves both in full. Thus `complete_course` 1 and `miss_course` 2.5; the other flows have
  capacity 0. The second run: one fixed point, the same as today (70 s).
- At 1248.25 h (also 1320.25 h): `deliveries.supply_left.outflow` (capacity 50) serves its two claims
  of 25 in full, each empty reserve passes its 25 on, `complete_course` has fraction 1 (the reserve
  offers 25 of 25, and `eligible.outflow` 12.5 of 12.5), and `elsewhere` takes the 20 of the buffer.
  The second run: one fixed point, the same as today (28.6 s).
- At 1440 h: each request and each endpoint request is 0, and no pull or push asks for more, so each
  rate is 0. The second run: one fixed point, the same as today (94 s).

## The repro models of the audit (docs/audit/repro, not in --set all)

The 18 models of `--set repro`, run once with the same probe put in at run time (no file of the
engine changed), through `tools.verify.capture_one`.

### Totals

- Cases: 8 make a call that the probe records; 8 have a coupled sharing problem.
- Calls by site (all cases): instant 11, paired 5.
- Problems compared (distinct in each case): 9; the oracle gives one fixed point for 9, more than one for 0, none for 0, and no answer (past its size, or an error) for 0.
- Rule E changes the answer (relative change above 1e-06) in 3 problems of 3 cases. The others are the same, or differ by rounding only: 1 at most 1e-12, 0 between 1e-12 and 1e-06.
- Calls that these changed problems stand for: 3, of 11 calls of the problems compared.
- Changes by the method of today: _general 3.

| Place | Calls | Problems compared | One fixed point | Several | No answer | Change |
| --- | --- | --- | --- | --- | --- | --- |
| instant | 11 | 9 | 9 | 0 | 0 | 3 |
| paired | 5 | 3 | 3 | 0 | 0 | 0 |

The `paired` rows are the calls of `paired_rates`; the `_paired` parts of `instant` are the same
problems, so the totals above count them once, at `instant`.

### Cases that change

A problem is one distinct instant of local sharing in the case (its inputs and the answer of today);
"calls" counts the evaluations that it stands for; the times are those at which each was first seen.

| Case | Problems that change | Calls | Largest change | Times (h) |
| --- | --- | --- | --- | --- |
| repro:slide | 1 | 1 | 0.5 | 0 |
| repro:tier | 1 | 1 | 0.409 | 0 |
| repro:order_two_tanks | 1 | 1 | 0.167 | 0 |

### The largest changes

#### repro:slide at 0.0 h (instant, _general; change 0.5 at sink.from_queue)

```
queue.fill: None->queue.stock r=1 u=1
sink.from_queue: queue.stock->sink.stock r=3 u=None
sink.rival: None->sink.stock r=3/2 u=None
queue.stock: empty
sink.stock.inflow: K=2 R=0 priority=[]
today:  queue.fill 1, sink.from_queue 0.5, sink.rival 1.5
rule E: queue.fill 1, sink.from_queue 1, sink.rival 1
```

#### repro:tier at 0.0 h (instant, _general; change 0.409 at pool.rival)

```
pool.supply: None->pool.stock r=1 u=1
pool.rival: pool.stock->None r=1 u=None
line.make: legs [take line.parts->line.made r=1 u=None, burn pool.stock->None r=1 u=None]
line.ship: line.made->None r=10 u=None
pool.stock: empty
line.made: empty
today:  pool.supply 1, pool.rival 0.0909091, line.make 0.909091, line.ship 0.909091
rule E: pool.supply 1, pool.rival 0.5, line.make 0.5, line.ship 0.5
```

#### repro:order_two_tanks at 0.0 h (instant, _general; change 0.167 at src.f2)

```
src.f1: src.s->None r=1 u=None
src.f2: src.s->tanks.y r=1 u=None
tanks.k: None->tanks.y r=5 u=None
tanks.g: tanks.y->tanks.z r=1 u=1
tanks.h: tanks.z->None r=1 u=1
tanks.y: full
tanks.z: full
src.s.outflow: K=1 R=0 priority=[]
today:  src.f1 1, src.f2 0, tanks.k 1, tanks.g 1, tanks.h 1
rule E: src.f1 0.833333, src.f2 0.166667, tanks.k 0.833333, tanks.g 1, tanks.h 1
```

### Problems with more than one fixed point

None.

### Problems that the oracle does not answer

None.
