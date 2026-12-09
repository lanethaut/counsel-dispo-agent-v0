# Design

## Goal

Make sure no time-critical message waits in an async queue, move routine work to the right place, and show the reasoning behind every routing decision so a clinician can check it in seconds. Under-triage can cause harm; over-triage costs clinician time. The system is built and measured for the first, with the second tracked.

## Approach and tradeoffs

| Option | Strength | Weakness | Decision |
|---|---|---|---|
| Rules / keywords only | Deterministic, fast, auditable | Brittle to phrasing and negation; misses context like "fewer wet diapers" | Used as an escalate-only floor, not the classifier |
| One LLM prompt to a label | Quick, handles language | Opaque, variable run to run, no guardrail when wrong | The baseline the design improves on |
| Fine-tuned or embedding classifier | Cheap at scale | 50 examples whose labels are 30% wrong | Not appropriate |
| **Hybrid: rules + structured LLM extraction + safety policy in code** | Recall from rules, language from the model, every decision traceable | More to build | **Chosen** |
| Multi-turn agent | Closes missing information the way a triage nurse would | Harder to evaluate | V0 asks up to 3 follow-up questions; full dialogue is V1 |

The governing tradeoff is asymmetric cost: under-triage can kill, over-triage costs clinician minutes. The system is designed and gated on the first and tracks the second.

## Disposition design

The brief's three buckets are kept as the output, with two changes:
- **`URGENT_ESCALATION` is split** into `EMERGENCY` (call 911 / go to the ED now; the patient needs an instruction in seconds, not a ticket) and `SAME_DAY` (a clinician or in-person visit today). They trigger different actions and different patient messages.
- **Suicide and self-harm get their own pathway**, flagged on top of the disposition: crisis resources (988, 911) shown to the patient and a direct clinician alert.

`ASYNC_PHYSICIAN` and `SELF_CARE` keep their meaning. `SELF_CARE` stays visible to clinicians through audit sampling in V0.

## Inputs

```
{
  "message":  "patient's free text (required)",
  "intake":   { ...questionnaire answers... } | null,
  "history":  { "conditions": [...], "medications": [...], "allergies": [...],
                "pregnancy_status": ..., "recent_events": [...] } | null,
  "location": { "region": "US-TX", "source": "stated | intake | device | on_file" } | null
}
```

V0 is evaluated with `intake` and `history` empty, which is the text-only case. When present, they enter the prompt as labeled context with their provenance, and they feed the rule layer as risk modifiers.

## Pipeline

```
patient message
  ├─► Suicide / self-harm / harm-to-others screen   (always runs; cannot be overridden)
  ├─► Red-flag registry                             (deterministic; can only raise acuity)
  └─► LLM: extract clinical facts ─► disposition    (one structured-output call)
              │
        Vital-sign thresholds on vitals found in the text
              │
        Safety policy ─► disposition, acuity, reasons, patient message, follow-up questions
```

**Fact extraction, then disposition.** The model first fills a fixed schema: age, pregnancy or postpartum status, special population, chief complaint, onset and course, red flags present, pertinent negatives, vitals, missing critical information, mental-health risk. It then chooses a disposition from those facts with a rationale and a confidence (low / medium / high). The prompt is written from clinical triage criteria and contains no examples from the evaluation data.

**Red-flag registry** (`config/red_flags.yaml`). Known emergency patterns, each mapped to a category and a minimum acuity (for example stroke/TIA, acute coronary syndrome, subarachnoid hemorrhage, cauda equina, anaphylaxis, GI bleed, meningitis/sepsis, preeclampsia, ectopic pregnancy, torsion, anticoagulated head injury, DVT, infant dehydration). Clinicians extend it without code changes.

**Suicide and self-harm screen.** A lexicon plus the model's mental-health risk field. Any positive result routes to `URGENT_ESCALATION`, alerts the on-call clinician directly, and shows the patient 988 and 911.

**Vital-sign thresholds** (`config/vital_thresholds.yaml`). Clinician-approved cutoffs, versioned; the version is recorded on every decision.

**Safety policy.**
- The final disposition is the most acute of the screen, the registry, the thresholds and the model.
- Unknown or low-confidence cases go to immediate human review at no lower than `URGENT_ESCALATION` / `SAME_DAY`. An emergency stays an emergency. Unknown or low confidence means: low model confidence, missing information that could change acuity, disagreement across repeated runs, or a model error or timeout.
- **Critical unknowns keep a case escalated until resolved** (`config/critical_unknowns.yaml`). Some facts change acuity when they are known, for example pregnancy status for a woman of childbearing age with high blood pressure or a headache. When a trigger matches and the fact is unknown, the case is held at no lower than `SAME_DAY`, a clinician reviews it, and the patient gets one direct follow-up question. The hold is released only when the fact is known, and the case is re-triaged with it. Other gaps the model lists don't raise the tier; they become follow-up questions.
- **One de-escalation: breathlessness with no SpO2 reading** (approved by the reviewing physician, 2026-12-09). If the model says EMERGENCY only because oxygen level is unknown, it is capped at `SAME_DAY`. The cap applies only when no other layer says EMERGENCY and there is no chest pain, fainting, confusion, poor perfusion or neuro deficit. The patient is told breathing trouble can be an emergency and offered the ER (a soft stop). They are asked for an SpO2 reading and the breathlessness questions, and a clinician reviews the case. A reading below 92%, or breathlessness at rest, makes it an emergency.
- **Follow-up questions** (`config/follow_up_questions.yaml`, 18 questions approved by the reviewing physician, 2026-12-09). Never asked on an emergency. Critical-unknown bundles come first, then gaps the model tags, at most 3. Answers re-run the whole pipeline: parsed answers override facts, and routed answers can only add floors. With no answer, a critical hold stays at `SAME_DAY`.

**Patient message.** Emergencies show the safest next step first. The patient can still reach a clinician if they cannot or will not go to the ED, with practical advice for staying safe while they wait. The conversation is never ended on them.

## Scope of V0

**In V0:** message text in; the SI screen, red-flag registry, vital thresholds, critical-unknown holds and safety policy around one structured model call; up to 3 follow-up questions whose answers re-run triage; corrections and status changes in a patient chat; a prompt playground with a versioned registry; an evaluation harness with a locked held-out set; CI that runs the real-model safety gate.

**Deferred, and why:**
- *Structured intake and chart context* (medications, problem list). The schema already takes them, but there is no data to test them on, and text-only is the harder case.
- *Live clinician paging and an EHR queue.* Simulated in V0; they are integration work, not triage reasoning.
- *Location and licensure routing, and the post-response safety net.* Designed and kept as draft config (`jurisdiction_rules.yaml`, `safety_net_criteria.yaml`) pending compliance and clinical sign-off; not wired into V0 routing.
- *Fine-tuning or a trained classifier.* 50 noisy labels would teach the label errors.

## Evaluation

- **Reference standard:** physician-adjudicated labels for all 50 messages. The existing workflow's labels are scored against it as the baseline.
- **Original-dataset check:** a before/after table for every message the existing workflow mis-sorted. Every under-triaged message must now be routed at or above the reference.
- **Splits** (`eval/splits.yaml`): C01–C20 plus C44 are used for development; the other 29 messages (C21–C50 without C44) are a locked held-out set. C44 moved to development because its text was used to write a red-flag rule.
- **Pressure-test set:** must-not-miss emergency diagnoses, each written as classic, calm or minimizing, atypical, and buried-in-a-routine-request variants, plus adversarial cases and benign look-alikes. Written and labeled by the reviewing physician.
- **Clinician testing cycle:** run everything 5 times; the reviewing physician checks the outputs and tries to break the agent live; every miss gets a root cause and a fix in the registry or prompt; everything reruns as a regression suite; a fresh held-out batch is written each cycle. V0 has one reviewing physician. The same cycle scales to a core clinician group, which adds blinded double review and inter-rater agreement.
- **Metrics:** urgent recall and every miss, under-triage rate, suicide-screen recall, over-triage and urgent precision, human-review rate, accuracy, run-to-run agreement, latency, cost.
- **Exit criteria for V0:** zero emergency misses and zero suicide/self-harm misses across all runs, every originally under-triaged message fixed, and every model failure ending at same-day human review.

## Cost

- Rules run before the model and cost nothing.
- Each message makes one structured-output model call, using a short, cached system prompt and capped output.
- Repeat runs happen only for borderline cases.
- The model tier chosen is the cheapest one that passes every safety gate.
- At list prices this is roughly $0.001–$0.015 per message, depending on tier. Evaluation runs use the Batch API.

## Models

The model is pluggable: the same prompt and schema run on any configured model (`config/models.yaml`), chosen per run in the playground and the eval runner.

| Key | Model | Role |
|---|---|---|
| `haiku` | `claude-haiku-5-5` | **Default.** Lowest cost and latency. |
| `sonnet` | `claude-sonnet-5-5` | Step up if Haiku fails a safety gate. |
| `opus` | `claude-opus-5-5` | Reference run, to see what a stronger model changes. |

V0 starts on Haiku. It moves up a tier only if the pressure set or dev set shows a gate failure that the prompt cannot fix. Every decision records the model that made it. The API key is read from the `ANTHROPIC_API_KEY` environment variable only. Without a key, the agent runs a clearly labelled offline mock that exercises the pipeline but says nothing about accuracy.

## Success metrics

| Area | Metrics |
|---|---|
| Safety (blocking) | Emergency recall, suicide/self-harm recall, same-day recall, under-triage rate, fail-safe rate |
| Efficiency | URGENT precision, over-triage rate, human-review rate |
| Agreement with clinicians | Exact and lenient agreement with the physician reference, weighted kappa, rationale quality rated by a physician, run-to-run agreement |
| Operations | Time to emergency instruction, p95 decision latency, cost and tokens per message, error rate |
| Patient-facing latency | Measured from the moment the patient sends: time to first safe guidance, and time to clinician first contact, by disposition (EMERGENCY, suicide-screen positive, SAME_DAY/human review, ASYNC, SELF_CARE), p50/p90, business vs after hours. Every case that misses its clinician-contact target is reviewed. |

### Targets

| Area | Target |
|---|---|
| Safety (must pass) | Zero emergency misses and zero suicide/self-harm misses across 5 runs per case; all 11 originally under-triaged messages fixed; same-day recall ≥ 98%; no urgent case routed to self-care; under-triage ≤ 2%; 100% fail-safe on model errors; 2 consecutive testing cycles with no new emergency miss |
| Efficiency | URGENT precision ≥ 50%; over-triage ≤ 15%; human-review rate ≤ 20%; non-urgent accuracy ≥ 80% |
| Agreement with clinicians | Exact agreement ≥ 85%, lenient ≥ 95%; weighted kappa ≥ 0.80; rationale rated correct ≥ 90%; run-to-run agreement ≥ 95%; extraction accuracy ≥ 95% |
| System latency and cost | Emergency instruction < 1 s (rules) and < 10 s p95 (model); decision < 10 s p95; ≤ $0.01 and ≤ 3k/1k tokens per message; error rate < 1% |
| Patient-facing | First guidance < 10 s for every disposition; clinician contact per the SLAs below |

## Quality assurance and clinical oversight

- **Ongoing QA**
  - Clinician final dispositions are captured as labels.
  - Blinded audit samples are drawn from SELF_CARE and ASYNC routings.
  - Every miss is treated as an incident and becomes a permanent regression case. Misses come from audits, clinician overrides, complaints, and ED visits within 72 hours after a low-acuity routing.
  - Weekly drift monitoring and a monthly governance review.
- **Rollout**
  1. Offline evaluation.
  2. Shadow mode on live messages, with no effect on routing.
  3. Assist mode, where a clinician confirms every disposition.
  4. Gated automation for low-risk routing only. Emergency, suicide-screen and human-review cases always go to a clinician, and the system never lowers acuity on its own, except the clinician-approved SpO2 cap above, which still routes to a same-day clinician.
- **Governance**
  - A clinical governance owner approves gates, thresholds and patient-facing text.
  - Red flags, thresholds, prompt, model and patient text are under versioned change control, with a full regression run before every deploy.
  - Every decision logs the versions it ran under.
  - A kill switch returns all messages to the clinician queue.

## Production readiness

What V0 already has, and what a production launch would add.

| Area | In V0 | For production |
|---|---|---|
| Reproducibility | Pinned `requirements.txt`, `.env.example`, one command per task (README) | Container image, lockfile with hashes |
| CI | Lint and the safety-layer tests on every PR; the real-model safety gate (dev + pressure) runs when an API key secret is set and fails the build on any gate miss | Gate required for merge; nightly drift run |
| Safety tests | Rules only raise acuity; negation; SI screen; model error, timeout and low confidence go to review; vitals from text override the model; critical unknowns hold and release; held-out lock; kill switch | Regression set grows with every 👎 and incident |
| Fail-safe | Model error, refusal or timeout: rules still run and the case goes to a clinician at same-day or higher. Kill switch (`DISPO_KILL_SWITCH=1`) stops model calls and sends every message to the clinician queue | Alerting on error rate; automatic kill switch on gate drift |
| Rollout | `DISPO_MODE` = shadow, assist or automate. Only automate lets low-risk routings through unconfirmed, and never emergencies, SI-screen or flagged cases | Mode changes approved by clinical governance |
| Observability | One JSON decision record per message (versions, rules fired, disposition, tokens, cost, latency, mode), with a message hash instead of text | Central log store, dashboards for latency, cost, override and review rates |
| Secrets | API key from the environment only; never in code, config or logs | Secret manager, key rotation |
| PHI and security | Synthetic data only; the decision log stores no message text | HIPAA program: BAA and zero-data-retention terms with the model vendor, encryption in transit and at rest, role-based access, audit logs of every read and change, retention policy, security review and pen test |
| Change control | Versioned prompt registry, append-only history, promotion needs the gate and a named clinician | Same, with two-person review for rule and threshold changes |

## Clinician feedback loop

- **On every decision**, the clinician who handles the case can mark the output correct 👍, wrong 👎 or ambiguous ❓.
  - A 👎 records what the disposition should have been, what went wrong (disposition, missed or false red flag, extraction error, patient message, rationale) and a reason.
  - A ❓ records the alternative the clinician would accept.
  - Feedback never changes a live case. The clinician re-routes as usual.
- **A 👎 for under-triage is safety-relevant.** It is reviewed within 1 business day, and the same day for emergency or suicide-screen cases.
- **From feedback to fix:**
  1. Feedback goes into a review queue.
  2. A physician assigns a root cause: rule, prompt criteria, extraction, threshold/policy, reference label, or workflow.
  3. A fix is made at that layer. Clinicians approve every change; nothing updates automatically.
  4. Every 👎 case and its variants become permanent regression cases.
  5. The full suite reruns before a signed-off, versioned release.
  6. The clinician who gave the feedback sees what changed and in which version.
- **Patients** have "Was this helpful?" for experience feedback, which is never used as a triage label. They also have an always-visible "I'm worried / my symptoms are getting worse" option. It re-runs triage and brings in a clinician at no lower than same-day.

## Prompt playground

A tab in the Streamlit demo where a clinician can change the prompt or config, see the effect, and propose a new version. It is a workbench, not a release path: nothing it saves goes live without the regression gate and clinician sign-off.

- **Edit side by side.** The prompt (system instructions and disposition criteria) on one side; a working copy of the rule config (red flags, vital thresholds) on the other. The live versions are never edited in place.
- **Run.** On a single message (typed, or picked by ID) or a chosen subset: the dev set, the pressure set, or the regression cases built from 👎 feedback. The held-out set is blocked in code using `eval/splits.yaml`; it is scored only by the release evaluation, never in the playground. A batch shows its estimated cost before it runs. Each case can be run 3 times to show run-to-run disagreement.
- **Model tier.** Pick Haiku, Sonnet or Opus to check whether a cheaper tier passes the same cases.
- **See every layer.** For each run: the extracted facts with the quoted text behind each one, the rule and vital-threshold hits, the model's disposition and confidence, the final disposition after the safety merge, and input, cached and output tokens, cost and latency.
- **Compare with the current version.** A per-case diff of the candidate against the live prompt, with changed dispositions highlighted and any under-triage marked in red. Metric deltas cover emergency and SI recall, over-triage, the 11 originally under-triaged rows, cost per message and latency.
- **Save a candidate.** It becomes a new versioned prompt file with author, date and a change note, in status *candidate*. Promotion needs the full regression suite to pass (zero emergency misses, zero SI misses, the 11 fixes held) and clinician sign-off; then it is a versioned release.
- **Tied to the feedback loop.** Each 👎 in the review queue has "Open in playground", which loads the case and its feedback. Once fixed, the case joins the regression set.
- **Every edit is tracked.** Each saved prompt or config change records who made it, when, what changed (a diff against the previous version), why, and the eval run it was tested on (cases, metrics, cost). A history view lists the versions with their status (candidate, approved, live, retired) and who approved each one. Entries are append-only, and any approved version can be rolled back to.
- **One source of truth for the organization.** Prompt and config versions live in a single versioned registry (in V0, the repo's `prompts/` and `config/` folders, released by tag). Every clinician, site and environment runs the release the registry marks live. There are no local copies or per-site forks. Each triage result is stamped with the prompt, config and model version that produced it, so any decision can be traced back. A local difference such as licensure is expressed as reviewed config in the registry, never as a separate prompt.
- Uses synthetic data only in V0.

## Patient location and licensure

Location changes where a case is routed and what the patient is told. It never changes the disposition.

- **Capture:** the agent uses the patient's current location, not only the address on file. Sources, in order of preference: what the patient states, an intake answer, device location with consent, then the address on file (marked unconfirmed). Every decision records the location used and its source. An unknown location triggers a follow-up question.
- **Emergencies:** the instruction to call emergency services or go to the nearest emergency room shows immediately, without waiting for location. Once location is known, it is localized: emergency number and crisis line by country (911 and 988 in the US), and, from V2, nearby emergency resources (see Roadmap).
- **Jurisdiction rules** (`config/jurisdiction_rules.yaml`, owned by compliance, versioned): looked up by the patient's current US state or country. Each entry sets whether the service is offered there, which care types (async, synchronous) need a local license, which licenses count (state, compact), the local emergency number and crisis line, and the fallback. Async and synchronous routing apply the same lookup, so the system works for US-only or international service by configuration alone. The licensure policy, including care outside the US, is owned by compliance. Until compliance sets it, non-US locations get local emergency guidance and a referral to local care only.
- **Licensure:** clinician routing is restricted to clinicians whose licenses satisfy the rule for the patient's current location. If none is available within the time target:
  - **Emergency cases:** any on-call clinician may make a safety-only contact (urge emergency services, help the patient get there; no diagnosis or treatment) while a licensed backup is paged. This policy is owned by compliance.
  - **Same-day cases:** the patient is directed to local urgent care or an emergency department, and the case is logged as a breach.
  - **Async cases:** these wait for a licensed clinician, and the patient gets warning signs to watch for.

## Post-response safety net

After every clinician reply, and every later patient message, a safety-net screen reviews the conversation against defined criteria. The criteria live in `config/safety_net_criteria.yaml`, are clinician-owned and versioned, and follow the same change control as the red flags. The screen only ever escalates.

- **Criteria:**
  - a new red flag or suicide cue after routing
  - a suicide cue no reply has addressed
  - a red flag the clinician reply didn't address
  - advice that conflicts with the disposition
  - the patient getting worse or "still not better"
  - the patient asking about the same concern again
  - repeated dissatisfaction or an unmet request
  - a reply past its latency target
  - a medication-safety concern
- **Real-time vs QA.**
  - Signs that the patient may be in danger now re-run triage immediately and page on-call.
  - Everything else goes to a quality-team queue: the same day for safety-relevant items, 2 business days otherwise.
- **Cost.** Rules (red flags, suicide screen, keyword lists, message counts, timestamps) run first. The LLM screens only higher-acuity threads or threads where a rule hit. It reads the latest exchange plus a short summary and returns a small JSON verdict, off the critical path.
- **Feedback.** Each confirmed issue is assigned a root cause.
  - Agent issues go into the clinician feedback loop: fix, regression case, versioned release.
  - Clinician-reply issues go to clinician quality improvement.
  - False alarms are used to tune the criteria.

## Physician response SLAs

The clock starts when the disposition is set. A response means a licensed clinician makes direct contact with the patient and addresses the triage concern. Automated messages and acknowledged pages don't count.

| Tier | Response SLA | Escalation on breach |
|---|---|---|
| EMERGENCY | ≤ 5 min (p90), 15 min max; page acknowledged ≤ 2 min | Backup at 2 min, medical director at 10 min, care-team call at 15 min; emergency instruction re-sent at 5 min |
| Suicide/self-harm, imminent | ≤ 5 min (p90), 15 min max | As EMERGENCY, plus behavioral health on-call; crisis resources re-sent |
| Suicide/self-harm, non-imminent | ≤ 60 min (p90), always same day | Backup at 45 min, medical director at 60 min |
| SAME_DAY / human review | ≤ 2 h (p90), 4 h max in business hours; ≤ 4 h after hours. Messages after 8 PM: first-hour call next morning (by 9 AM local), and the patient is told immediately that the care team is unavailable now and advised to seek care at urgent care or an ER | Backup pool for the patient's state, then on-call lead; patient directed to local urgent care or ED if the SLA can't be met |
| ASYNC | ≤ 24 h (p90), 48 h max | Queue lead reassigns, then medical director |
| SELF_CARE sign-off | ≤ 24 h | Queue lead |

**Fallback when an SLA is missed.** The patient is never left without a next step. At every breach:
1. The case escalates up the chain (backup, then on-call lead or medical director).
2. The patient is re-messaged with safety guidance and a way to get care now (911/ER for emergency and suicide/self-harm cases; local urgent care or ER for same-day; a visit or local care for async).
3. The case is re-triaged using a "how are you now?" check-in, so worsening symptoms raise acuity.

At the hard maximum, emergency and suicide/self-harm cases get a phone call from the care team, and same-day cases are directed to local urgent care or an ER. Every fallback action and its outcome is logged.

Breaches are shown on a live board and reported weekly. Every breach on an emergency or suicide/self-harm case is reviewed as a safety event and goes through the same root-cause loop as a triage miss.

## Clinical sources

Every clinical value has a source in its config file (`source`, `source_tier`, or a `sources` block). The order to consult is: FDA labels (DailyMed, Drugs@FDA); CDC/ACIP and FDA safety communications; US society guidelines (USPSTF, AAP, ACC/AHA, ADA, ACOG, IDSA, GOLD and others); Cochrane, RCTs and UpToDate; then tertiary references. Blogs, news and social media are never cited. Each source was checked for its current version on 2026-12-09.

Values not yet backed at tiers 1–3, kept until a clinician decides:
- SpO2 < 92% as the emergency cutoff. FDA warns that pulse oximeters overestimate SpO2, more so with darker skin, and GOLD 2026 targets 88–92% in COPD.
- Adult HR > 130 or < 40 as emergencies. The nearest source is NEWS2 (UK).
- Adult fever > 104 °F for clinician review.
- Cauda equina. No US society guideline exists.

Policy choices that are more acute than the guideline:
- Preeclampsia-range BP (≥ 140/90) or headache in pregnancy goes to EMERGENCY. ACOG uses 160/110 for severe range.
- Pediatric fever tolerated only up to 103 °F.
- Immunosuppressed fever counted at a single 100.4 °F reading.

Values to revise or confirm:
- Hypertensive-emergency diastolic: 120 vs 110 in the AHA acute-care statement.
- Hyperglycemia: 300 mg/dL is not from a guideline, and an SGLT2 inhibitor can cause DKA at near-normal glucose.
- Clinician-review BP rule: `>` should be `≥` 140/90.
- PALS bands: confirm against the AHA manual.

## Known limitations

- **Pregnancy and postpartum blood pressure.** The emergency rule for preeclampsia-range BP needs two facts the message often lacks: pregnancy or postpartum status, and a BP reading. Patients may not mention that they are pregnant or recently delivered, may imply it indirectly, or may not know their BP. The rule cannot fire without both. Mitigations:
  - the patient intake asks about pregnancy and postpartum status directly;
  - preeclampsia symptoms (headache, visual changes, swelling, right-upper-abdominal pain) in a pregnant or postpartum patient escalate on their own, without a BP;
  - the model infers likely pregnancy from indirect wording, and if it is uncertain, marks it as missing critical information. That sends the case to human review at same-day or higher, with a follow-up question asking whether the patient is pregnant or recently gave birth;
  - the pressure-test set includes postpartum symptoms without a BP, indirect pregnancy, and a BP with no pregnancy mention.

- **Fever with immunosuppression.** Fever of 100.4°F or higher in a patient on chemotherapy or other immunosuppression (transplant drugs, high-dose steroids, biologics; see `config/immunosuppression.yaml`) routes to EMERGENCY. With text-only input, the rule fires only when the patient mentions the drug, treatment or condition. Medication and problem-list context (`history` input, see Roadmap) closes this gap.
- **Sepsis (for clinical committee review).** Fever thresholds alone underserve sepsis. Older infants and children, older adults and immunocompromised patients can be septic with a modest fever, no fever, or a low temperature, and early signs in a message (confusion, mottled skin, fast breathing, "worst I've ever felt", poor intake) are non-specific. V0 does not add sepsis-specific rules. The criteria and how they combine with existing red flags and vitals are for the clinical committee to define.

## Roadmap

- **V1:** structured patient intake (questionnaire answers) and past medical history from the chart as prompt context; multi-turn follow-up questions; live clinician paging; production feedback and QA dashboards.
  - **Risk modifiers:** conditions in the intake or history lower escalation thresholds or add red flags. They never raise thresholds. Examples:
    - pregnancy or chronic hypertension turns a BP or headache message into a possible preeclampsia case;
    - anticoagulation plus any head injury;
    - immunosuppression or chemotherapy plus fever;
    - heart failure plus weight gain or orthopnea;
    - diabetes plus vomiting.
  - Like red flags, risk modifiers are clinician-owned, versioned configuration.
- **V2:** location-based local resource search for emergency escalation. This shows the nearest emergency departments, urgent care and crisis centers based on the patient's current location, alongside the emergency instruction. It never delays the instruction.
