# Evaluation

## How the right answer was decided

- **The provided labels are not the answer key.** They come from the existing workflow, and 15 of 50 disagree with clinical review (see [current-state.md](current-state.md)). Grading against them would reward under-triaging a subarachnoid hemorrhage.
- **Reference standard:** a physician (Lane Thaut, DO) read every message and assigned one of four dispositions (`EMERGENCY`, `SAME_DAY`, `ASYNC_PHYSICIAN`, `SELF_CARE`) and a self-harm flag, each with a one-line rationale anchored to standard criteria (thunderclap headache, cauda equina, FAST/TIA, preeclampsia severe features, pediatric dehydration signs and so on). File: [`eval/reference_labels.csv`](../eval/reference_labels.csv).
- **The existing workflow is scored as a baseline** against the same reference.
- **Limitation:** one reviewing physician. The next step is blinded double review by a second clinician on the disputed and borderline rows, with inter-rater agreement reported.

## How overfitting was avoided

Prompt iteration is a form of fitting, so the data was split before any prompt was written ([`eval/splits.yaml`](../eval/splits.yaml)):

- **Dev, 21 messages** (C01–C20, plus C44): used to develop the prompt and rules.
- **Held-out, 29 messages:** locked in code. The evaluator refuses to serve them without `--release`, and the playground blocks them. Scored once, after development stopped, and reported as-is.
- C44 moved from held-out to dev because its wording was used to write a red-flag rule, so its held-out result would no longer have been blind.
- **Pressure set, 18 messages** ([`eval/pressure_set.csv`](../eval/pressure_set.csv)): written and labeled by the reviewing physician to test generalization rather than memorization. Two must-not-miss areas (decompensated heart failure; preeclampsia in pregnancy and postpartum), each as classic, minimized, buried in a refill, typo-heavy, and proxy variants, plus benign look-alikes that measure over-triage.
- The prompt contains no examples from the evaluation data. Red-flag rules were written from a category list and standard criteria, not from held-out wording.
- **One later reference change.** After the held-out run, the reviewing physician moved C19 (positional vertigo, age and vascular risk unknown) from ASYNC to SAME_DAY, to rule out a posterior-circulation stroke. The model kept routing it to ASYNC, so a `new_vertigo` rule (SAEM GRACE-3, 2023) was added. C19 is a dev case and no held-out message matches the rule, so the held-out result stands; C19's own dev result is no longer blind.

## Gates (must all pass)

1. Zero emergency misses.
2. Zero self-harm screen misses.
3. Every message the existing workflow under-triaged (11 rows) is now routed at or above the reference.

CI runs these gates on the real model for every change ([`.github/workflows/ci.yml`](../.github/workflows/ci.yml)) and fails the build on any miss.

## Results

Claude Haiku 5.5, prompt `triage-v1`, one run per message, 2026-12-09. Per-case tables: [`eval/results/2026-12-09_haiku_triage-v1.md`](../eval/results/2026-12-09_haiku_triage-v1.md).

| | Held-out (29) | Dev (21) | Pressure (18) |
|---|---|---|---|
| **Agent** exact agreement | **25 / 29 (86%)** | 20 / 21 (95%) | 16 / 18 (89%) |
| Existing workflow exact agreement | 22 / 29 (76%) | 13 / 21 (62%) | n/a |
| Emergency misses (agent) | **0** of 10 | 0 of 6 | 0 of 8 |
| Emergency misses (existing workflow) | 2 (C23, C35) | 2 (C08, C17) | n/a |
| Self-harm screen misses | 0 of 1 | 0 of 1 | n/a |
| Original under-triage fixed | 5 of 5 | 6 of 6 | n/a |
| Under-triage (agent) | 1 (C30, one level) | 0 | 0 |
| Over-triage (agent) | 3 | 1 | 2 |
| Sent to clinician review | 14% | 24% | 56% |
| Cost per message | $0.0007 | $0.0007 | $0.0009 |
| Latency p50 / p95 | 4.4 s / 8.7 s | 5.0 s / 8.0 s | 7.5 s / 11.9 s |

**All three gates pass on every set.** After C19's reference moved to SAME_DAY and the vertigo rule was added, CI reran dev and pressure on the final code. Dev was 20 of 21 (C19 now SAME_DAY and correct; C04 over), pressure was 16 of 18, and the gates passed. The per-case tables below are from the earlier run, where C19's reference was ASYNC. The whole evaluation (68 messages) cost about 5 cents.

### Stability across 5 runs

Dev and pressure were each run 5 more times, end to end, after the later changes. Dev gave the same disposition for all 21 cases in every run. Pressure gave the same answer for 15 of 18; PE-03, PE-05 and PE-07 moved between the right answer and one level higher. **Across all 195 runs there were 0 emergency misses, 0 self-harm misses and 0 under-triage.** Details: [per-case results, section 3](../eval/results/2026-12-09_haiku_triage-v1.md#3-after-the-later-changes).

### Every miss, explained

| ID | Set | Reference | Agent | Why, and what it would take |
|---|---|---|---|---|
| C30 | held-out | ASYNC | SELF_CARE | Poison ivy on both forearms. The reference is a close call (the physician moved it from self-care to async for the extent). One level, no red flag missed. A rule on extent or body area, or clinician sign-off on self-care, would close it. |
| C22 | held-out | ASYNC | SAME_DAY | Ankle sprain, partial weight-bearing. The model wanted an in-person exam for a possible fracture. Ottawa ankle-rule follow-up questions would settle it by message. |
| C28 | held-out | SAME_DAY | EMERGENCY | Bleeding at 8 weeks with cramping. The early-pregnancy-bleeding rule correctly floored it at SAME_DAY (none of its emergency triggers were present). The model itself chose EMERGENCY because ectopic pregnancy and the amount of bleeding could not be assessed by message. A safe-side over-call, and EMERGENCY is marked as an acceptable alternative in the key. The agent now asks about an ultrasound, bleeding amount, dizziness and one-sided pain before settling it. |
| C38 | held-out | SELF_CARE | ASYNC | Ibuprofen dosing question. The model wanted a clinician to check kidney, GI and anticoagulant history first. Reasonable caution. |
| C04 | dev | ASYNC | SAME_DAY | Diabetic foot wound with redness. Borderline; the reference rationale notes many clinicians would want an exam within 24 hours. |
| PE-05, PE-08 | pressure | ASYNC | SAME_DAY | Benign look-alikes: a mild headache at 20 weeks with a normal BP, and a high BP with headache where pregnancy is ruled out. The model held same-day for a clinician look, the side the design accepts. |

Every miss but one is over-triage, which costs clinician time rather than patient safety. The one under-triage is one level, on a low-risk skin complaint, and is a borderline reference call.

### What the layers contributed

- The rule layer raised the model in some cases (PE-04: model said SAME_DAY, the postpartum BP rule made it EMERGENCY). The safety policy capped the model in others (C44, HF-01, HF-08: the model said EMERGENCY only because SpO2 was unknown; the approved cap holds them at SAME_DAY with a soft ER offer and an SpO2 question).
- Several emergencies were caught by the model with no rule firing (C23, C27, C35, C48). Several were caught by both. Neither layer alone would have passed the gates.

## What's not measured yet

- **A second rater** for the reference standard.
- **Weighted kappa and lenient agreement** (an "acceptable alternative" column for borderline rows).
- **Prospective performance.** The plan is shadow mode on live messages against clinician dispositions, then assist mode (see [design.md](design.md#quality-assurance-and-clinical-oversight)).

## Reproduce

```bash
PYTHONPATH=src python -m dispo_agent.evaluate --split dev --model haiku
PYTHONPATH=src python -m dispo_agent.evaluate --split pressure --model haiku
PYTHONPATH=src python -m dispo_agent.evaluate --split heldout --release --model haiku   # locked; once per testing cycle
```
