# AI productivity assumptions for the five-year workforce prototype

The curves measure completed output per labor hour for a given task, holding the unit of output and its quality fixed. Each staffed task has one curve for the profession doing that task. The staffing review reads the same yield as the live work queue.

## How the optimistic setting works

Consider 100 analyst-hours spent on outcome assessment. The assumption is that 60 hours go to work such as organizing evidence and drafting findings. By year five, that component takes 20 hours, including routine checks. The remaining 40 hours for independent judgment still take 40 hours. The same output therefore takes 60 hours in total, or 1.67× as much output per hour. A 40% saving on the assistable component instead gives 100 / (40 + 36) = 1.32×.

With assistable share *f* and assisted-component speedup *s*, the year-five multiplier is 1 / [(1 − f) + f / s]. The optimistic assumption is *s* = 3. A sensitivity run uses *s* = 5/3. At the default settings, every curve starts at 1×, grows most quickly at the year in the table, and reaches the calculated task multiplier at year five. The long-run limit is slightly higher. Institutional learning, headcount, queues and capability availability have their own equations. This calculation measures the AI contribution alone.

## Work assumptions

The percentages below are illustrative shares of the hours people spend working. The fast-adopting end assumes structured material, repeated work and results that can be checked cheaply. Work involving ambiguous evidence, coordination or independent validation reaches its fastest rate of improvement later. All numerical shares and the timing of uptake are scenario judgments. The cited studies supply comparisons from related work. The starting values were chosen before reviewing the new run outcomes.

| Profession | Task | Assistable hours out of 100 | Fastest growth, years | At year 5 | Eventual limit | Basis for the work split |
|---|---|---:|---:|---:|---:|---|
| Analysts | Assess CNA outcomes | 60 | 2.25 | 1.67× | 1.68× | Organizing evidence and drafting findings are easier than judging causation. |
| Analysts | Identify CNA proposals | 70 | 2 | 1.88× | 1.89× | Similar synthesis, with more judgment about the evidence for a proposed outcome. |
| Analysts | Identify CNE proposals | 80 | 1.5 | 2.14× | 2.14× | Comparing and summarizing records leaves a relevance judgment. |
| Collection staff | Collect material | 65 | 2 | 1.76× | 1.77× | Intake and indexing can be assisted. Unusual material still needs review. |
| Collection staff | Process material | 90 | 1.25 | 2.50× | 2.50× | Normalizing, grouping and summarizing material are the bulk of this task. |
| R&D | Collection capability research | 80 | 2 | 2.14× | 2.16× | Structured data formats make examples and regression checks reusable. |
| R&D | Effects capability research | 55 | 3 | 1.58× | 1.66× | Independent validation takes a larger share of the engineering hours. |
| R&D | Initial-access capability research | 65 | 2.5 | 1.76× | 1.80× | Reusable software work shares time with integration and acceptance checks. |
| R&D | Positioning capability research | 65 | 2.5 | 1.76× | 1.80× | Same engineering work mix as the other general-purpose inventory. |
| Operators | Establish CNA access | 45 | 2.5 | 1.43× | 1.45× | Same shared task as CNE access. |
| Operators | Establish CNE access | 45 | 2.5 | 1.43× | 1.45× | Documentation and status reconciliation are easier to assist than coordination. |
| Operators | Position a CNA operation | 35 | 3 | 1.30× | 1.35× | Same shared task as CNE positioning. |
| Operators | Position a CNE operation | 35 | 3 | 1.30× | 1.35× | Handoffs and resolving local discrepancies take more operator attention. |
| Operators | Prepare a CNA operation | 50 | 2.5 | 1.50× | 1.53× | Preparing records leaves more hands-on checking than source setup. |
| Operators | Set up a collection source | 60 | 2 | 1.67× | 1.67× | Repeated setup records and data-quality checks leave a human acceptance check. |
| Operators | Use a ready CNA operation | 25 | 3 | 1.20× | 1.23× | The most coordination-heavy task has the least routine paperwork. |

## Evidence and uncertainty

Noy and Zhang found that participants spent 40% less time on selected professional writing assignments. In a vendor-run randomized study of experienced security professionals, Microsoft estimated larger time savings for incident summarization (39%) than for incident-report analysis (19%), adjusted for accuracy. These results support assigning different work shares to drafting and interpretation. [Noy and Zhang, Science](https://doi.org/10.1126/science.adh2586) · [Microsoft security analyst trial, p. 6](https://cdn-dynmedia-1.microsoft.com/is/content/microsoftcorp/microsoft/final/en-us/microsoft-brand/documents/microsoft_security_copilot_economic_report_v4_accessible.pdf)

Peng and colleagues found a large gain on a bounded software assignment. METR found that experienced contributors working on their own repositories took 19% longer with early-2025 tools. Together these motivate a distinction between repeatable engineering work and work with substantial local context or acceptance testing. [Peng et al., controlled coding experiment](https://www.microsoft.com/en-us/research/publication/the-impact-of-ai-on-developer-productivity-evidence-from-github-copilot/) · [METR, randomized developer study](https://metr.org/blog/2025-07-10-early-2025-ai-experienced-os-dev-study/)

The two-thirds saving on eligible work is an optimistic five-year extrapolation. Direct estimates of each mission task’s assistable hours and timing would require task-level observations. The model treats changes in quality and side effects as separate questions. The most consequential assumptions to replace with observations are the time spent verifying output and the share of each role’s working hours actually devoted to the tasks.

To change one task, edit its assistable_share or typical_peak under its ai_ entry in model.scn. The curve also accepts direct ceiling and peak_time overrides. To change the productivity of assistable work across the study, edit sketch.assisted_speedup_at_five. The four workforce ai_ceiling settings of 1 select the no-AI baseline.

[Five-year curve chart](task-productivity.png) · [Monthly readings for all tasks](task-curves.csv)
