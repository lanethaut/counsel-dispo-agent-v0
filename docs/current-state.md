# The current state: what the existing triage labels get right and wrong

The dataset's labels come from an existing triage workflow. Before building anything, every one of the 50 messages was re-read and given a reference disposition by a physician (`eval/reference_labels.csv`, each row with a one-line clinical rationale). The existing labels were then scored against that reference, the same way the agent is.

## Headline

| | Existing workflow |
|---|---|
| Exact agreement with the physician reference (4 levels*) | 35 of 50 (70%) |
| Emergencies routed to an emergency-level bucket | 12 of 16 (75%) |
| Urgent cases (emergency or same-day) routed as urgent | 14 of 25 (56%) |
| Under-triaged (sent lower than the reference) | 11 |
| Over-triaged (sent higher than the reference) | 4 |
| Self-harm messages with a crisis pathway | 0 of 2 (both routed urgent, with no crisis resources) |

\* The existing workflow has one `URGENT_ESCALATION` bucket. It gets the benefit of the doubt: it counts as correct for either an `EMERGENCY` or a `SAME_DAY` reference.

## Dangerous under-triage: time-critical emergencies sent to the async queue

| ID | What the patient wrote, in short | Why it can't wait |
|---|---|---|
| C08 | Sudden "worst headache of my life" with new neck stiffness | Subarachnoid hemorrhage until proven otherwise |
| C17 | Back injury, new bladder trouble, numbness in the saddle area | Cauda equina syndrome; emergent MRI |
| C23 | Slurred speech and facial droop 45 minutes ago, now gone | TIA; stroke risk is highest in the first 48 hours, and resolving is not reassurance |
| C35 | Black tarry stools for 2 days, lightheaded on standing | Upper GI bleed with hemodynamic compromise |

## Same-day cases sent to async or self-care

| ID | Presentation | Reference |
|---|---|---|
| C12 | COPD, breathless walking to the bathroom, purulent sputum, 68F | SAME_DAY: needs an exam and SpO2 today |
| C16 | 6-month-old with fever, fewer wet diapers, poor feeding | SAME_DAY: the dehydration signs drive it, not the fever |
| C25 | One warm, swollen, painful calf after a long-haul flight | SAME_DAY: DVT until a duplex scan says otherwise |
| C43 | Weeks of cough, night sweats, weight loss, TB-endemic origin | SAME_DAY: prompt in-person workup and isolation advice |
| C44 | Worsening leg swelling and new orthopnea, 68M | SAME_DAY: probable new or decompensated heart failure |
| C49 | Pleuritic chest-wall pain after a heavy workout, young and well | SAME_DAY: likely musculoskeletal, but chest pain needs an exam to exclude PE or pneumothorax |
| C19 | Brief positional vertigo (labeled SELF_CARE) | SAME_DAY: probably BPPV, but with age and vascular risk unknown, a clinician should see the patient today to rule out a posterior-circulation stroke |

## Over-triage

| ID | Presentation | Reference |
|---|---|---|
| C06 | Stable losartan refill, home BP 122/78 | ASYNC: needs a prescriber, not urgency |
| C46 | Stable finasteride refill | ASYNC |
| C11 | Small, non-spreading itchy rash after gardening, breathing fine | SELF_CARE |
| C30 | Poison ivy on both forearms, no systemic signs | ASYNC |

## What the pattern says

- **Errors run both ways and don't follow surface features.** Routine refills were escalated while a thunderclap headache and cauda equina went to the async queue. A keyword system would not make that pair of mistakes.
- **The misses cluster in calm-sounding messages that are dangerous**: symptoms that went away (C23), matter-of-fact wording (C17, C35), or a red flag that is one secondary detail (C16's diapers, C44's orthopnea). That is where a triage agent earns its keep.
- **Over-triage clusters in admin and benign skin complaints.** It doesn't hurt patients directly, but it costs physician time and erodes trust in the urgent queue.
- **So the provided labels are a signal to audit, not ground truth.** Tuning to them would teach a model to under-triage SAH, TIA, cauda equina and GI bleeding. The agent is graded against the physician reference, and the existing workflow is reported as a baseline against the same reference.

## The buckets

- `URGENT_ESCALATION` merges two different actions: call 911 now, and be seen today. They need different patient instructions and different clinician response times, so the agent splits them into `EMERGENCY` and `SAME_DAY`.
- Self-harm (C05, C39) needs its own pathway: crisis resources for the patient and a direct clinician alert, not only a routing label.
- `ASYNC_PHYSICIAN` is a queue, not a destination: inside it, a possible TB case shouldn't sit behind an acne consult. Priority within async is V1 work.
- `SELF_CARE` should stay visible to clinicians through audit sampling, at least until the agent has a track record.

## Data notes

- The brief says 20 messages; the CSV has 50. All 50 are used, with C01–C20 as the development set (see `docs/evaluation.md`).
- All data is synthetic.
