# Go or stop: the evidence

2026-12-26. The numbers that the owner reads to decide on the new engine core. The core is the trial in
`../trial/` (15,177 lines). The present engine is `napkin/engine` at `24ccf49` (40,798 lines).

## The conditions

| Condition | Result |
| --- | --- |
| No known wrong answer | **Fails.** [31 faults](../round_2/README.md), 10 of them silent, and at least 6 more kinds of false stop (below) |
| No kind of work slower, 5 times faster on average | **Holds.** 0.092 of the time over 25 kinds ([measurements](../../../design/measurements.md#the-speed-by-kind-of-work)). The seven large models: about 5.4 times, with the patch below |
| Time grows about linearly | **Fails narrowly.** `held_solver` 1.20 and `held_routes` 1.23, with a limit of 1.15 |
| Refusals on a short list | **Fails.** 14 of 335 unseen programs are refused, one of them an ordinary battery with a solar limit (`battery.scn`). The most frequent refusal has no known general proof |
| At most 25,000 lines | **Fails.** 15,801 lines stay and the core has 15,177: 30,978, before the missing parts |

## The size

The finished engine is estimated at 31,000 to 40,600 lines, most likely 33,800 to 37,900. The earlier
estimate of 22,000 to 26,000 left out the plan of a run, the reader of a record and what they need
(about 7,900 lines). The core has 27% fewer lines of code than what it replaces, and 6% more branches.

## Ordinary use

| Programs | Number | Agree | Core at fault | Refused | Only the present engine at fault | Undecided |
| --- | --- | --- | --- | --- | --- | --- |
| Cases and runs of the repository's scenarios, as the core is | 256 | 45 | 211 | 0 | 0 | 0 |
| The same with the patch | 256 | 240 | 0 | 0 | 16 | 0 |
| Unseen programs of the generators | 300 | 233 | 3 | 13 | 45 | 6 |
| Programs written as a modeller would | 35 | 23 | 4 | 1 | 7 | 0 |

- **The 211 stops have one cause**, h4.1 of round 2, which a repair after round 1 made. The scenarios and the
  large models were not run again after that repair. `paths_patch.txt` mends them in memory. It is a
  diagnosis and not a tested repair.
- Where both engines agree, no judge was asked. Of the 45, the judge confirmed the core over the whole
  horizon in 23 and over a part of it in 13. The other 9 were decided by hand.

New false stops of the core:

- `goal.scn`: a stock that approaches a goal, `(10 L - x) / (2 h)`, stops with `chattering` at 63.9 h.
- `capacity.scn`: a stage that sets a capacity that its flow did not declare stops at 0 h.

## The causes of the 31 faults

17 have a local repair. 14 need a new design or a new rule, and 10 of these are about priorities and reads by
keys that move. 21 or more were there in round 1 and were not found. The repairs after round 1 made 5 faults.

## The present engine with the two saved repairs

`../compiled_live.txt` (generated code) and `../guards_live.txt` (an index of the watched conditions), together
and in memory, twice each:

| Large model | Times faster |
| --- | --- |
| `heat_wave` | 2.16 |
| `washington_dc` | 2.05 |
| `prototype_1y` | 1.67 |
| `prototype_5y` | 1.66 |
| `prototype_0.5y` | 1.63 |
| `juneau` | 1.43 |
| `cyber_wartime` | 1.27 |

The mean is 1.67 times. On 20 programs written as a modeller would, it is 1.27, where the core gives 6.5. The
guards stop one of those programs falsely at 17.5 h, so they need a repair first. The generated code gave
the same values in every run that was compared.

`equal_keys.scn` is a wrong answer of the present engine ([known issues](../../../known-issues.md)).
