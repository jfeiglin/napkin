# The reviews of the audit

Each page here is the report of one reviewer of the [audit of December 2026](../README.md). The
audit report cites a review as **[R, e4]**. A review holds more detail than the audit report: each
finding with its lines of code, a table of dead code for its area, and what the reviewer did not
cover.

The pages are evidence, as the reviewers wrote them. They do not follow the writing style of the
project. The words "store" and "oracle" in them mean a stock and the reference interpreter. A path
that starts with `scratch/` names a working file of the audit that the repository does not hold.
The folder [`repro/`](../repro/README.md) holds what a reader needs to repeat the main results.

| Review | Area | Main results |
| --- | --- | --- |
| [e1](e1-timeline-core.md) | The core of the timeline | `Way` is not the interface of a method. `Run` is the hub of each part. A rebuild repeats the decision of the start. One level of a stock lives in two places. |
| [e2](e2-plan.md) | The plan | The boundary of 150 stocks. Refusals of the plan that leave `run()` as exceptions. The plan as state of the run. Four resolvers of one path grammar. |
| [e3](e3-local-sharing.md) | Local sharing | The cause of the sliding bound and of the fair sharing across a tier. Eight implementations of one rule. The cost of the general path. |
| [e4](e4-component-continuous.md) | Component and the continuous integrator | Three loops and three meanings of the step cap. Component refuses valid models. The closed forms pay, and the numerical path does not. |
| [e5](e5-sparse-triggers.md) | Sparse and the triggers | Sparse loses a condition that changes inside a step. "No progress" is no chatter. Eleven locators of a crossing. |
| [e6](e6-declared-solve.md) | Declared solvers and the solve library | Two builders and two solvers of one order. Twenty rungs of retry. The limit of 20 moving stocks. |
| [e7](e7-record-ledger-checkpoint.md) | The record, the ledger, checkpoints, the run store | A checkpoint that does not resume. Two sources of truth for a level. Shims for older checkpoints. |
| [e8](e8-peripheral-leftovers.md) | The report, the studies, the commands, `napkin.dynamics` | The cost of the report. The public API. Remains of the old compiler. |
| [s1](s1-model-frontend.md) | The compiler | Two front ends with different rules. The size of `semantic.py`. The forms of language 0.0.1. |
| [s2](s2-program-core.md) | The program and the core | The comparison band as an engine at run time. 124 functions that dispatch on the kind of a node. Settings that nothing sets. |
| [t1](t1-tests-tools.md) | The tests, the reference interpreter, the tools | No workflow runs the tests. The tests pin mechanisms. The interpreter shares the rulings and covers no feedback. |
| [x1](x1-deadcode-sweep.md) | Dead code and compatibility in the whole package | The inventory: about 1,200 lines and one schema. Hooks for tests. Parameters that no call passes. |
| [x2](x2-known-issues-repro.md) | Small models on the engine and on the reference interpreter | 167 models: each stop and each wrong answer with its smallest model. The sweep tables of the prototype. |
| [x3](x3-perf-experiments.md) | Measurements | Determinism to the bit. Component against Sparse on one model. Where the time goes. The cost of the ledger and of the report. |
