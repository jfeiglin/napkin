# The normative sources of the rewrite

This folder holds two files of the archive of the rewrite (`scratch/rewrite/` at commit `af5428b`,
[the archive](../README.md#archive)). The code and the tests cite them. The commits after `af5428b`
do not hold `scratch/`, and a shallow clone does not hold that commit. So these copies keep the
sources of the citations in the tree.

| File | What it holds | Copied from |
| --- | --- | --- |
| [spec.md](spec.md) | The specification of the language and of the engine, as the owner settled it at gate G0 (2026-11-18), with the later changes to 2026-11-21 | `af5428b:scratch/rewrite/spec.md` |
| [rulings.md](rulings.md) | The rulings that the prototypes proposed for gate G0, with an identifier `R-<prototype>-<nn>` for each | `af5428b:scratch/rewrite/rulings.md` |

Each file is an exact copy. It keeps the words and the form of its authors, so it does not follow
the writing style of the documentation.

## How to read them

- [decisions.md](../decisions.md) states each ruling as it applies today: D0 to D17 and the changes
  that came after them. Where a copy and decisions.md disagree, decisions.md is correct.
- rulings.md says at its start that gate G0 replaced it. It stays as the record of what each
  prototype proposed, and it defines each identifier `R-A…` that the code cites (25 identifiers).
- The other notes of the archive stay in git only: the decisions of gate G0 (`g0-decisions.md`),
  the plan (`PLAN.md`), the `FINDINGS.md` of each prototype and the scripts. In a full clone, read
  one with `git show af5428b:scratch/rewrite/<name>`.

## Lines that the code cites

The code cites lines of spec.md as it was on 2026-11-18 (commit `988732c`). Later changes to
2026-11-21 added lines, so each cited line is further down in this copy:

| Cited line | Line in this copy | The text starts with |
| ---: | ---: | --- |
| 19 | 19 | The row "Coordination" of the first table |
| 572 | 580 | "Check declared parameter types, units and entry bounds." |
| 634 | 642 | "Ordinary local initializers execute once in written order" |
| 660 | 668 | "**Retirement.**" |
| 662 | 678 | "Treat the horizon as an inclusive observation cutoff." |
| 674 | 690 | "A trigger fires when its condition first becomes true." |
| 727 | 745 | "**A finished occurrence is a stable record.**" |
| 899 | 919 | "The instantaneous transfer `move amount from source to destination`" |

A citation by the name of a section, for example "Acceptance cases" or "Time, waiting and
completion", needs no change.
