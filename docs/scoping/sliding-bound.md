# A store that slides on its bound

**Status:** closed. The patch is not merged; rule E replaces it
([change 36](../design/decisions.md#change-36), package E2). Under rule E, `slide.scn` runs and
gives each flow 1 L/h. The owner, 2026-12-01: a known shortcoming, noted and not scheduled. A
prototype of the fix, checked but not merged, is [sliding-bound.patch](sliding-bound.patch), against
commit 0c79831.

## What stops

A run stops with "local sharing has no rates that hold just after the moment: held at its lower
bound, its sharing moves it off, and free, back past it; the rates switch back and forth at its
bound". The engine and the oracle (`tests/reference`) stop alike. This is
[change 10](../design/decisions.md#change-10) at work: no rates hold, so the run stops by name. It is
not a bug of either.

The pattern: two flows with legs share a store that can empty, and a queue that can empty links them.
In the cyber prototype (`prototypes/cyber_workforce_sketch`), preparation fills the ready queue and
execution empties it, and both burn effects from an empty shelf. It stops at 3.5 years with the
effects burned 10× as hard. It also stops at 14 years in the threshold sweep's runs at half danger
with decisions of 3× or more. A model of five stores stops at t = 0. Any pipeline of queues worked by
steps that draw on one consumable (a budget, parts, tools) can reach it. None of the 258 cases of
`tools.verify` does.

## Why no rates hold

- **Held at zero:** the ready queue's row holds, and preparation and execution share the effects
  equally. Preparation brings more than execution takes, so the queue would rise.
- **Free:** the queue's flag no longer orders the claims, so the supply depth of the queue after it
  drops, and assessment's claim joins the tier of preparation and execution. Fair sharing raises
  the smallest share: assessment can rise only if execution takes effects from preparation, so
  execution takes more than preparation brings, and the queue would fall.

Each net is about 10⁸ times the release threshold, so this is not roundoff. The flag of a bound does
two things at once: it adds the store's row, and it sets the supply depth that orders the claims.

## The answer that does exist

The queue slides at zero: execution executes exactly what preparation prepares. The point is unique,
and it is what the selection order gives for the free problem plus the held row.

## The prototype

**The rule.** Where a store's sharing moves it off its bound when held, and back past it when free,
the store slides. It keeps its row, and the claims take the order they have with the store free.

**What it changes:**
- a `slide` in `departure.settle`;
- a `sliding` mask in `network.Instant`;
- Sparse and Lines carry the mask;
- the same rule in the oracle;
- a test of the five-store model against the oracle.

About 60 net lines of engine and 15 of oracle.

**Checks:**
- all 8,346 engine tests pass;
- 258 of 258 verify cases agree, and runs that finish today are bit-identical;
- the stopped cyber runs run through.

**Not covered:**
- declared solvers, MovingDeclared and Component still stop;
- inside a sparse segment, a slide lasts until its row goes slack or the segment ends, a small
  hysteresis.

**To merge it:**
- the rule goes into the spec, [methods.md](../engine/methods.md) ("Release from a bound") and
  [decisions.md](../design/decisions.md);
- the owner chooses its scope across the methods.

## A related question of the spec

In the free answer above, fair sharing makes preparation and assessment equal although they share no
endpoint. The spec says that nothing makes service equal across endpoints unless a solver does it.
Which one is meant is open. Neither the stop nor the prototype changes it.
