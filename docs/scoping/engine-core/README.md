# A new engine core

**Status:** in progress. The owner agreed to the plan on 2026-12-24.

This folder goes when the core replaces the engine (stage 7). The state of each stage is in
[progress.md](../../progress.md#a-new-engine-core-2026-12-24).

## The need

The engine has 40,357 lines (`0f4d4d1`), and it spends its time on checks of what did not change. A run
of a heavy model makes 5 to 65 million Python calls for 4,000 to 14,000 evaluations of its rates.
Repairs of the present engine reach about 2 times the speed on the heaviest models, and remove about 5%
of the lines. The owner asked for much more of both, for the whole language: the models of this
repository are examples of it, and not its limit.

## The scope

One core takes the place of `napkin/engine/timeline/`, `napkin/engine/continuous/` and what only they
use. The language, the kinds of failure and the public functions stay. The core branches on the kinds of
`napkin/program/parts.py`, the operations of `napkin/core/ops.py` and properties that it has proved. It
never branches on the shape of a model.

The owner accepted these changes of what a user sees:

- A `priority(...)` by a value that moves follows that value. Members that become equal share.
- An event that a level causes is as exact as the level. An event at a time of the clock stays within
  1e-8 h.
- The `resolution` of a scenario stays the longest distance between two checks of a formula, except
  where the core has proved that nothing can hide between them.
- Some stops become answers, such as a trigger on a product of two moving levels.
- `Configuration.method` goes, because there is one method.
- The record has fewer and longer pieces, and its limit counts stored numbers. Some words of failures
  change. Old checkpoints and stored runs are made again.

## The design

1. **Cells.** Each value, setting and definition is a slot. A change of a definition points the slot at
   another one, and a reverse index marks what is out of date.
2. **One collection** for members, occurrences and flows, with its filters, keys, reductions and orders.
3. **One generator** from an expression to Python: its value, its linear form and its bounds over a step.
4. **Components.** The flows and stocks that share rates are solved together, by an explicit method that
   goes over to Radau where the set is stiff. Rates that hold give a line.
5. **One guard** for bounds, switches, keys, signs, conditions, gates and assertions. It proves that
   nothing happens in a step, finds the first change, or stops by name.
6. **One allocation** for local sharing and declared solvers. A fast answer counts only with a proof that
   it is the only one. Else the exact search decides.
7. **Moments and a log.** One agenda, stages that can be undone, and a log of steps and writes. The
   record, the reader, the report and the checkpoint are views of it.

`napkin/engine/solve/`, the exact search of `napkin/engine/sharing.py`, `chance.py` and `numerics.py`
stay.

## The switch

`napkin.engine` is the one door of the engine: the commands, the session, the store, the studies, the
dynamics, the tools and the scenarios take the engine from it, and `NAPKIN_ENGINE` chooses the engine for
the tests (`napkin/engine/__init__.py`). [internal-tests.md](internal-tests.md) lists the tests that import a
module of the present engine, what each holds, and what happens to it at the switch.

## The trial

`trial/` is one core made of the ideas below, for stage 2. It runs programs of the whole language, and what
it cannot do yet it refuses by name (`NotCovered`). Its purpose is the numbers that decide "go" or "stop". They are in
[go_or_stop/](go_or_stop/README.md). Stage 3
writes the engine anew from it.

| Part | Modules |
| --- | --- |
| Slots, state, moments and the log | `cells.py`, `state.py`, `moment.py`, `statements.py`, `watch.py`, `door.py` |
| From an expression to Python | `emit.py`, `jets.py` |
| One component: its mode, its steps | `component.py`, `flows.py`, `settle.py`, `holds.py`, `steps.py`, `lines.py`, `network.py`, `pools.py` |
| The one guard, and the proof that no peak is missed | `guards.py`, `margins.py`, `quiet.py` |
| Sharing | `allocate.py`, `arms.py` |
| Declared solvers | `problem.py`, `decide.py` |
| Rests on a switch, and orders that move | `rests.py`, `orders.py` |

**It gives wrong answers.** [round_2/](round_2/README.md) lists the faults that are known and not repaired.

Its tests are in `trial_tests/`. Run them with this folder and the root of the repository on `PYTHONPATH`. The tests of
the repository do not collect them.

## The prototypes

They are dense texts, not engine code, and none holds the whole language. `load.py` runs them.

| File | What it holds | Measured on 2026-12-24 |
| --- | --- | --- |
| `core_b.txt` | The base: a core of 844 lines | 3 to 15 times faster on the seven timing models. It refuses about 78% of random programs |
| `structure.txt` | Definitions as data | It refuses 226 of 1,000 random programs, all with a declared solver. 755 of 774 agree with the engine |
| `certified.txt` | The search of contacts with proofs | 40 independent watched parts in 3.3 s; the time grows in proportion to the parts |
| `allocation.txt` | Local sharing with proofs, routes, and the certificate of a declared solve | 39,819 proved instants, and none differs from the exact search |
| `state.txt` | State, record and resume as plain data | 3,364 stops of 815 random programs resumed, and none differs |
| `foreign.txt` | Programs of other fields, and a repair of the base that they led to | The gain on 22 kinds of program is 1.2 times to over 100 times |
| `guards_live.txt`, `compiled_live.txt` | Two repairs of the present engine | About 1.5 and 1.6 to 1.9 times, on some of the timing models |

The times are CPU times on a shared machine, most from one run. The prototypes hold fewer rules than the
engine, so their gains are upper limits. No one has joined them yet.

## The risks and the open questions

- **A silent wrong answer.** `core_b.txt` steps over a short peak of a rate that reads a level: 77.88 L,
  where the exact answer and the engine give 75.17 L.
- **The present engine is not a judge.** It gives 5.0 L where the exact answer is 3.23 L, for a rate that
  is high only while a tank passes 5.3 L. It also keeps the first order of a priority by a moving level.
- **Not prototyped:** a declared solver in the new loop, a rest on a switch, proved limits inside a
  sharing, a moving order, and shares that the fast method does not reach. Stage 2 tries each.
- **The size.** The estimate is 15,000 to 18,000 lines, and possibly more. The target follows the first
  two finished modules. No feature or document is cut to meet it.
