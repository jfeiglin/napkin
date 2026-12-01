# AI assumptions for the cyber workforce prototype

The numbers here are central placeholders for a hypothetical state, chosen from public evidence. They
are not measurements of any real organization. Step 8 of the rebuild sweeps AI strength and danger
around them; the result the model is built to show is whether the effects share breaks out or stays
trapped across that range, not any single run.

## How AI enters the model

**One curve per profession.** AI raises output per labor hour for every task of a profession on one
sigmoid in time: `1 + (ai_eventual − 1) · S(3t / ai_midpoint)`, with `S(x) = (1 − e^−x) / (1 + e^(3 − x))`.
It starts at exactly 1×, has about half its gain at the midpoint and about 95% at twice the midpoint.
For decision-makers it raises decisions per person. Inside a profession, the evidence differs between
tasks (vulnerability research is measured far better than effects), mainly because few people
outside the classified space can judge effects, not because the work differs; so the model keeps one
curve per profession.

| Profession | `ai_eventual` | `ai_midpoint` | Basis |
|---|---:|---:|---|
| Developers | 2.5× | 2 years | Vulnerability research at mass scale now [5][6][15]; exploit writing a 2026 step change, limited to the top models [5][16] |
| Operators | 2.0× | 2.5 years | AI-run access and collection in the wild [1][3], partial on test ranges [7][8], noisy [14] |
| Analysts | 3.0× | 2 years | Targeting and reporting volume up 10–100× in kinetic cases [31][34]; the largest volume effect in collection [1][14][36] |
| Decision-makers | 1.3× | 3 years | AI mostly packages material for the decision [29][30]; humans stay at the gates [1][41] |

**Every state takes all of AI's uplift, and all of its danger.** There is no reliance setting. Each
danger is its base times `1 + strength · (uplift − 1)`, where uplift is the multiplier of the
profession that drives it (`ai_danger` in model.scn):

| Danger | Driven by | Base | Strength | At full uplift | Basis |
|---|---|---:|---:|---|---|
| Exposure: the chance an operation is noticed, and the rate for live collection | the step's own profession (operators) | per step | 1 | 2× as often | "trade stealth for velocity… forensically noisy" [14]; ranges flagged more as models went further [8][9] |
| Wrong or stale targets | analysts | 10% | 1.5 | 40% | Maven's object identification about 60% accurate against 84% for humans [30]; Minab blamed on stale data through a faster pipeline [30][31]; Lavender about 10% error at about 20 seconds of review [35][U] |
| Unintended effects (miss or overshoot) | developers and operators, averaged | 15% | 1 | about 2.25× | OT range reached by a mechanism the model did not understand [9]; plans held up in only 60–74% of repeat runs [26][U] |
| Optimistic assessment: perceived success inflated by this share | analysts | 0 | 0.25 | +50% | agents overstate findings and claim success after failing [1][21][23]; a targeting AI 25% accurate at 90% confidence [30] |

Approval scrutiny needs no separate danger: as AI raises what analysts and operators send up, each
desk's pace rises past its normal rate and its catch falls (`authority`). Assessment optimism also
teaches less: an inflated assessment adds lessons only for its true part.

## Evidence by profession

Items marked [U] are unverified: single-source, anonymous, vendor-produced or not peer-reviewed.

- **Developers.** DARPA's AI Cyber Challenge found 86% of 63 planted bugs and patched 68% [15].
  Glasswing partners reported over 10,000 high or critical bugs in about a month; after triage 90.6%
  were valid, but only 62.4% kept their high or critical rating [6]. Exploit writing jumped with
  Mythos (181 working Firefox exploits against 2 for the model before it) [5]; on ExploitGym the top
  two models solve roughly ten times as many tasks as the next [16][U: counts differ in the paper].
  Effects have the thinnest evidence: AISI's operational-technology range was first completed in 3
  of 10 runs, months after the network range [7][8].
- **Operators.** In GTG-1002, AI did about 80–90% of the tactical work, with humans at a few gates
  [1][U: contested [2]]. On AISI's 32-step corporate range, Mythos completed 3 of 10 runs [7][8].
  Google's threat intelligence group finds these frameworks noisy and expects stealth-focused groups
  to avoid them inside target networks [14]; AI use inside networks is the rarest stage [4].
- **Analysts.** Israel's Gospel went from 50 targets a year to 100 a day [34]; Maven supported strikes
  on 13,000 targets in 38 days [31]. Errors per target rose and correlate [30][35][U]. AI-written
  reports can be confidently wrong [32][U: anonymous sources]. AI damage assessment from imagery
  reaches F1 0.59–0.69 [39]; for cyber effects there is no standard method [40].
- **Decision-makers.** Little direct uplift: AI drafts packages and justifications [29][30][U]. Review
  time per target fell to about 20 seconds (Lavender) [35]; CENTCOM's harm-assessment team was cut
  from 10 people to 1 [30]. Automation bias is strongest at low AI familiarity [37].

## What the evidence does not settle

- AI in legal or target review, cyber pre-positioning, and AI-run cyber damage assessment have no
  public evidence; their values are judgment.
- The magnitudes of every danger strength are placeholders that only set a direction and an order
  of magnitude; step 8 sweeps them.
- The curves assume the state has frontier models. Exploit writing and long multi-step operations are
  limited to about two models [5][16]; a state without them sits lower on every curve.

## Changing the values

Edit `ai_eventual` and `ai_midpoint` of a `workforce_*` pool, or a strength in `ai_danger`, in
model.scn. `ai_enabled = false` on all four pools gives the no-AI baseline, which holds today's split
(the opening is the steady state of that baseline; see `calibrate_opening.py`). After changing a
curve, run `python prototypes/cyber_workforce_sketch/plot_task_curves.py` from the repository root
to redraw [the curve chart](task-productivity.png) and [its monthly readings](task-curves.csv) (it
needs matplotlib).

## Sources

1. Anthropic, GTG-1002 (Nov 2025): https://assets.anthropic.com/m/ec212e6566a0d47/original/Disrupting-the-first-reported-AI-orchestrated-cyber-espionage-campaign.pdf
2. BleepingComputer, scepticism about GTG-1002: https://www.bleepingcomputer.com/news/security/anthropic-claims-of-claude-ai-automated-cyberattacks-met-with-doubt/
3. Anthropic Threat Intelligence Report (Sep 2026): https://anthropic.com/threat-intelligence-report-september-2026
4. Anthropic, analysis of 832 banned cyber accounts: https://www.anthropic.com/research/attack-navigator
5. Anthropic, Mythos Preview: https://www.anthropic.com/research/mythos-preview
6. Anthropic, Glasswing update: https://anthropic.com/research/glasswing-initial-update
7. UK AISI, cyber capability trend (May 2026): https://aisi.gov.uk/blog/how-fast-is-autonomous-ai-cyber-capability-advancing
8. UK AISI, Mythos evaluation: https://www.aisi.gov.uk/blog/our-evaluation-of-claude-mythos-previews-cyber-capabilities
9. AISI cyber ranges paper: https://arxiv.org/html/2603.11214v2
14. Google Threat Intelligence Group (Nov 2026): https://cloud.google.com/blog/topics/threat-intelligence/agentic-threat-activity-crosses-a-significant-threshold
15. DARPA AIxCC results: https://darpa.mil/news/2025/aixcc-results
16. ExploitGym: https://arxiv.org/abs/2605.11086 and https://rdi.berkeley.edu/blog/exploitgym/
21. "Hackers or Hallucinators?": https://arxiv.org/html/2604.05719 [U: preprint]
23. False success in LLM agents: https://arxiv.org/pdf/2606.09863 [U: preprint]
26. Frenos via The Register: https://www.theregister.com/a/5304297 [U: vendor]
29. Carnegie (May 2026): https://carnegieendowment.org/research/2026/05/the-unintended-consequences-of-irans-asymmetric-strategy-and-americas-ai-war
30. Military Times, Minab: https://www.militarytimes.com/news/your-military/2026/03/24/deadly-iran-school-strike-casts-shadow-over-pentagons-ai-targeting-push/
31. Breaking Defense, Maven usage: https://breakingdefense.com/2026/05/insatiable-appetite-for-ai-maven-usage-surged-for-strikes-on-iran-pentagon-ai-chief-says/
32. CNN, via Security Affairs: https://securityaffairs.com/199415/ai/ai-hallucination-nearly-triggered-a-us-china-military-confrontation.html [U: anonymous sources]
34. NPR, Gospel: https://www.npr.org/2023/12/14/1218643254/israel-is-using-an-ai-system-to-find-targets-in-gaza-experts-say-its-just-the-st
35. Opinio Juris, Lavender: https://opiniojuris.org/2024/04/26/expedient-or-reckless-reconciling-opposing-accounts-of-the-idfs-use-of-ai-in-gaza/ [U: disputed]
36. Nextgov, NSA: https://www.nextgov.com/artificial-intelligence/2026/09/nsa-looks-ai-help-analysts-sift-through-vast-data-troves/415835/
37. Horowitz & Kahn: https://arxiv.org/abs/2306.16507
39. Conflict damage detection: https://arxiv.org/html/2405.06323v1
40. MITRE, cyber mission impact: https://www.mitre.org/news-insights/publication/evaluating-impact-cyber-attacks-missions
41. Axios, Cyber Command: https://axios.com/2026/04/28/cyber-command-ai-models-pentagon-anthropic

Source numbers follow the background research report, so gaps in the numbering are sources this page
does not cite.
