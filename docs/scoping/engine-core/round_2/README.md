# The second hunt for wrong answers

Four hunters looked for wrong answers of the trial core (commit `79a1759`) on 2026-12-26: about 7,700 random
programs and 800 written by hand. They found 31 faults of the core, 29 of them new kinds, and 22 of those can
meet an ordinary model. Twelve were run again by hand, and each one held. Nothing in this list is repaired in the
trial. The words are the hunters' own, so a cause is what a hunter believes unless a check is named.

"Ordinary" says that a model as people write it can meet the fault. A program is in this folder where the fault
has a small one. h1 looked at declared solvers, h2 at rests and orders, h3 at sharing, h4 at everything else.

| No. | Kind | Model | Fault | Program |
| --- | --- | --- | --- | --- |
| h1.1 | wrong or false stop | ordinary | A hard row that is the sum of rows which already hold with equality (the total supply of a hub limited, where the needs are served in full until the limit binds) is taken as met although it is broken: the core goes on with rates that break the limit and the balance of the hub. The unknowns get a size of about 1e14 from the nearly singular system of dependent rows, so the check that the items rest on their edges (`Follow.rested`, trial/decide.py) accepts any miss; the margins are noise too, so each step is halved 11 times and the run is also very slow | [h1_1.scn](h1_1.scn) |
| h1.2 | wrong or false stop | ordinary | (F8 in the form that its repair misses): rule E of local sharing is asked for a part whose flows the solver all names, when an unnamed flow touches a tank of that part and a two-way flow joins its tanks; the core stops with sharing_undetermined | [h1_2.scn](h1_2.scn) |
| h1.3 | crash | ordinary | The run crashes with an uncaught `Singular: the solution is not finite` when every request of one level of fair sharing is exactly zero at a state where the solver keeps ranks (a number that multiplies an unknown moves): `Rank.duals` in trial/decide.py divides by `asked.max()`, which is 0 | [h1_3.scn](h1_3.scn) |
| h1.4 | does not end | ordinary | The multiplier of a claim or a row that depends on the rows already pinned is only roundoff (about 0.01 to 0.1, and it jumps), so the certificate is never clear and each step is halved up to 11 times: models of one tank and four flows take 15 to 100 s of CPU instead of about 1 s | [h1_4.scn](h1_4.scn) |
| h1.5 | not decided | unusual | A store at its bound where the solver's held answer moves it off and the free answer brings it back: in one random program the core holds the store with all rates zero and goes on, where the rules may give no answer | [h1_5.scn](h1_5.scn) |
| h2.1 | wrong or false stop | ordinary | Three or more tanks filled lowest-first and drained fullest-first with unequal requests: when a third tank joins a tie of two, the core refuses with 'equal moving keys that no shares keep equal', although shares exist | [h2_1.scn](h2_1.scn) |
| h2.2 | wrong or false stop | ordinary | priority(...) ignores a where(...) that tests a number field: priority(Tank.instances.where(zone == 2).by(w).fill) ranks all tanks | [h2_2.scn](h2_2.scn) |
| h2.3 | wrong or false stop | ordinary | Tie of empty tanks at a short supply: a tank whose need grows past its equal share keeps getting its whole need, and shares can follow from rounding, so the answer depends on the history of the state | [h2_3.scn](h2_3.scn) |
| h2.4 | wrong or false stop | ordinary | A keyed read by moving keys takes two members whose keys are equal and stay equal (two empty tanks) as a rest of the read: refusal, false stop or failed integration | [h2_4.scn](h2_4.scn) |
| h2.5 | crash | ordinary | Crash TypeError where a rate reads a keyed read over a where(...) with a moving key: Tank.instances.where(zone == 2).by(w).at(x) | [h2_5.scn](h2_5.scn) |
| h2.6 | wrong or false stop | ordinary | A relay in the setting of an ENDPOINT (outflow.capacity, inflow.capacity, inflow.request, outflow.request) cannot rest: false stop sliding_undetermined, or refusal 'a rest on a surface without a gap' | [h2_6.scn](h2_6.scn) |
| h2.7 | wrong or false stop | ordinary | A priority rank that jumps with the level (critical tanks first: rank 1 if this.w < 5 L else 2) stops with chattering where the tank must rest at the jump | [h2_7.scn](h2_7.scn) |
| h2.8 | wrong or false stop | ordinary | Fills ranked lowest-first and drains ranked fullest-first on the same tanks: the levels are unique but the single flows are not, and the core picks shares that depend on the order of the lines, without a word | [h2_8.scn](h2_8.scn) |
| h2.9 | wrong or false stop | ordinary | Two tanks ranked at both ends meet while one of the keys also moves with the clock: false stop contact_uncertified, decided by rounding | [h2_9.scn](h2_9.scn) |
| h2.10 | wrong or false stop | ordinary | A tie of two tanks meets a third tank that is full: false stop 'a rate has no value past ...' after 8 s of processor time | [h2_10.scn](h2_10.scn) |
| h2.11 | wrong or false stop | unusual | A stock comes to rest on the key of a keyed read where that key is a stock whose drain a clock switch has stopped: false stop chattering | [h2_11.scn](h2_11.scn) |
| h2.12 | wrong or false stop | ordinary | A flow with legs of which one request rests on a switch: the record of its actual_rate is served_fraction times request, not the average rate that the levels use | [h2_12.scn](h2_12.scn) |
| h2.13 | wrong or false stop | unusual | A member whose key falls with what it gets arrives at a tie of others with unequal losses: false stop 'the order of the equal keys has no answer that holds' | [h2_13.scn](h2_13.scn) |
| h2.14 | wrong or false stop | ordinary | a true rest of a keyed read with moving keys and more than two members is refused | [h2_14.scn](h2_14.scn) |
| h2.15 | not decided | unusual | b1_1 and b1_3 of round 1 stop with sliding_undetermined | [h2_15.scn](h2_15.scn) |
| h2.16 | not decided | unusual | v_all, v_gava_moves, v_kazo_moves and v_kedi_moves stop with sharing_undetermined at 0 h; v_scap_moves, refused before, now stops the same way | [h2_16.scn](h2_16.scn) |
| h2.17 | not decided | unusual | A strict threshold that rises exactly as fast as the tank can follow: the request is recorded as 0 while the rate is 3 | [h2_17.scn](h2_17.scn) |
| h2.18 | not decided | unusual | A very steep controller (clip over 4e-9 L) stops with chattering instead of holding its level | [h2_18.scn](h2_18.scn) |
| h3.1 | wrong or false stop | ordinary | False stop `chattering`: three machines (flows with legs) run from one empty store that starts to fill from exactly or almost zero, and 1000 tiny steps in a row end the run about 3.3e-7 h after the power starts | [h3_1.scn](h3_1.scn) |
| h3.2 | wrong or false stop | unusual | Two members whose moving keys rest equal stay tied after the point where the ranks drive them apart, when the same key ranks the fills at an empty hub and the drains at the receiving end | [h3_2.scn](h3_2.scn) |
| h3.3 | wrong or false stop | unusual | A stock that a flow fills from its bound stays on the bound for ever when its net rate is at most about 1e-12 of the largest rate that shares an endpoint with the flow | [h3_3.scn](h3_3.scn) |
| h3.4 | not decided | unusual | the stop where rule E has several states comes 2e-5 to 3e-5 h late, because a point counts as met inside a tolerance of about the square root of 1e-9 | [h3_4.scn](h3_4.scn) |
| h3.5 | today's engine | ordinary | The engine gives wrong rates or stops where the core is right: jumps of flows with legs, graze2, arm115722 and w_equal_keys | [h3_5.scn](h3_5.scn) |
| h3.6 | today's engine | ordinary | The engine stops with bad_setting at 2.999999997 h although the request of the endpoint, 6 - 2t, is not below zero before the horizon of 3 h | [h3_6.scn](h3_6.scn) |
| h4.1 | wrong or false stop | ordinary | FALSE STOP (regression): a guarded formula with a nested choice stops the run with `evaluation` ("a rate has no value") when the unguarded branch loses its value, e.g. `clip(1 L / this.x, 0, 2) if this.x > 0 L else 0`. Same cause, second form: a false `strict_threshold` for `(a == 1 and x < 2 L) or (b == 1 and x < 2 L)` with a = b = 0. | [h4_1.scn](h4_1.scn) |
| h4.2 | does not end | ordinary | NEVER ENDS (regression): `max` or `min` of more than about 18 members in a rate takes time that grows like 2^n before the run starts, e.g. a request that reads `max(C.instances.s)` of 24 or 40 tanks | [h4_2.scn](h4_2.scn) |
| h4.3 | wrong or false stop | ordinary | FALSE STOP: a strict comparison of two values that move together (gap always zero) stops the run with `strict_threshold` at 0 h, e.g. `when a.x < b.x or a.x <= 1 L` with two equal tanks | [h4_3.scn](h4_3.scn) |
| h4.4 | wrong or false stop | ordinary | FALSE STOP: the roundoff of large traffic is not forgiven: a stock that gets 100000000.1 L and 200000000.2 L and gives 300000000.3 L back stops the run with `outside_range` (or `retirement`) | [h4_4.scn](h4_4.scn) |
| h4.5 | wrong or false stop | ordinary | MISSING STOP: a reversed interval in a rate or in a moving condition does not stop the run: `clip(2 L, this.y, this.x)` or `x in [y, x]` in a request, once the low end passes the high end | [h4_5.scn](h4_5.scn) |
| h4.6 | wrong or false stop | unusual | The side of a `min`, `max` or `clip` in a rate is kept past its root when a step of the core starts inside a wide comparison band: `min(A, max(0.002 L/h, 300 L/h * narrow peak))` keeps the wrong operand for hours, and `max(0, 1 - u**2) ** 2` counts what lies past its root | [h4_6.scn](h4_6.scn) |
| h4.7 | wrong or false stop | unusual | A `move` of nothing at a stock of a finished occurrence stops the run with `frozen` | [h4_7.scn](h4_7.scn) |
| h4.8 | wrong or false stop | unusual | `strict_threshold` is missing or late while the trigger waits for its reset: `when this.x > 2 L` that holds at the start and fires, with `reset when false` | [h4_8.scn](h4_8.scn) |
| h4.9 | wrong or false stop | ordinary | The kind of a failure differs from the documented one: a read of a rate in the setup gives `evaluation` instead of `read_too_early`, and a local with the range [0, a] and a = -1 L gives `outside_range` instead of `reversed_range` | [h4_9.scn](h4_9.scn) |
| h4.10 | wrong or false stop | ordinary | The core resumes a checkpoint of another program or of another engine version, and ignores a breakpoint whose origin does not exist | - |
| h4.11 | not decided | unusual | a smooth narrow peak inside `max(G, 0)`, `min(G, c)`, `clip` or `if` is partly or wholly lost by the band rule | [h4_11.scn](h4_11.scn) |
| h4.12 | today's engine | ordinary | Engine: rates between moments are wrong where a kink or a curve lies between them, rests on two switches are averaged by another rule, and many programs with an answer stop | - |
| h4.13 | the judge | unusual | Judge: it reports "no member at or below 0" for a keyed read `by(key).at(level)` when the tank is held at 0 and the first key is 0 | - |

Four came from repairs of the first round: h1.1, h1.4, h4.1 and h4.2. h4.1 also stops two of the seven large
models of the speed gate, `washington_dc` and `juneau`, at 0 h. h2.2 was a fault of the present engine too, and is
repaired there (`tests/engine/test_a_priority_ranks_the_members_that_its_where_keeps.py`).
