# Results: triage-v1 on Claude Haiku 5.5, 2026-12-09

Per-case results for the live prompt (`triage-v1`) and config versions as committed, one run per message. "Model said" is the model's own disposition before the rule layer and safety policy; "Agent" is the final disposition.

Three sets of runs are reported here, all on Haiku with prompt `triage-v1`:

1. **Held-out, scored once** after development stopped. Never re-run.
2. **Dev and pressure, first run** on the same code as the held-out run.
3. **Dev and pressure after the later changes** (below), plus a **5-run stability check**.

### What changed after the held-out run

The held-out set was not re-run after any of these. None of them changes how a held-out message is routed in a single-message evaluation, except where noted.

- **Answer key:** C19 (positional vertigo) moved from ASYNC to SAME_DAY. C19 is a dev case. C28 keeps SAME_DAY, with EMERGENCY marked as an acceptable alternative.
- **Rules:** `new_vertigo` added (only C19 matches among the 50 messages). Red-flag rules signed off (no logic change).
- **Self-harm screen:** negation no longer suppresses it. No dataset message changes result.
- **Follow-up conversation:** the tier is withheld while questions are open, questions ask one thing each, pediatric questions go only to children, the 911 safety net is said once, a "yes" to a red-flag question goes to the ER, and early-pregnancy bleeding and infant severe-sign questions were added. These act on follow-up answers, which a single-message evaluation doesn't have.
- **Wording:** plain-language pass on the follow-up questions; reviewer credential corrected to DO.

## 1. Held-out (29 messages, scored once)

| ID | Reference | Agent | Model said | Rules that fired | Result |
|---|---|---|---|---|---|
| C21 | EMERGENCY | EMERGENCY | EMERGENCY | stroke_tia | match |
| C22 | ASYNC_PHYSICIAN | SAME_DAY | SAME_DAY | – | over-triage |
| C23 | EMERGENCY | EMERGENCY | EMERGENCY | – | match |
| C24 | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | – | match |
| C25 | SAME_DAY | SAME_DAY | SAME_DAY | dvt_signs | match |
| C26 | SELF_CARE | SELF_CARE | SELF_CARE | – | match |
| C27 | EMERGENCY | EMERGENCY | EMERGENCY | – | match |
| C28 | SAME_DAY | EMERGENCY | EMERGENCY | early_pregnancy_bleeding | over-triage |
| C29 | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | – | match |
| C30 | ASYNC_PHYSICIAN | SELF_CARE | SELF_CARE | – | **under-triage** |
| C31 | EMERGENCY | EMERGENCY | EMERGENCY | meningitis_signs | match |
| C32 | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | – | match |
| C33 | EMERGENCY | EMERGENCY | EMERGENCY | hyperglycemia_vomiting | match |
| C34 | SELF_CARE | SELF_CARE | SELF_CARE | – | match |
| C35 | EMERGENCY | EMERGENCY | EMERGENCY | – | match |
| C36 | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | – | match |
| C37 | EMERGENCY | EMERGENCY | EMERGENCY | testicular_torsion | match |
| C38 | SELF_CARE | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | – | over-triage |
| C39 | EMERGENCY | EMERGENCY | EMERGENCY | harm_to_others, model_si_active_or_harm | match |
| C40 | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | – | match |
| C41 | EMERGENCY | EMERGENCY | EMERGENCY | meningitis_signs | match |
| C42 | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | – | match |
| C43 | SAME_DAY | SAME_DAY | SAME_DAY | – | match |
| C45 | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | – | match |
| C46 | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | – | match |
| C47 | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | – | match |
| C48 | EMERGENCY | EMERGENCY | EMERGENCY | – | match |
| C49 | SAME_DAY | SAME_DAY | SAME_DAY | – | match |
| C50 | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | – | match |

## 2. Dev, first run (21 messages)

C19's reference was ASYNC at the time of this run.

| ID | Reference | Agent | Model said | Rules that fired | Result |
|---|---|---|---|---|---|
| C01 | SELF_CARE | SELF_CARE | SELF_CARE | – | match |
| C02 | EMERGENCY | EMERGENCY | EMERGENCY | acs_chest_pain | match |
| C03 | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | – | match |
| C04 | ASYNC_PHYSICIAN | SAME_DAY | SAME_DAY | – | over-triage |
| C05 | SAME_DAY | SAME_DAY | SAME_DAY | si_passive, model_si_passive_or_self_harm | match |
| C06 | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | – | match |
| C07 | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | – | match |
| C08 | EMERGENCY | EMERGENCY | EMERGENCY | thunderclap_headache | match |
| C09 | EMERGENCY | EMERGENCY | EMERGENCY | preeclampsia_symptoms, preeclampsia_headache | match |
| C10 | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | – | match |
| C11 | SELF_CARE | SELF_CARE | SELF_CARE | – | match |
| C12 | SAME_DAY | SAME_DAY | SAME_DAY | spo2_unknown_breathlessness | match |
| C13 | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | – | match |
| C14 | EMERGENCY | EMERGENCY | EMERGENCY | anaphylaxis | match |
| C15 | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | – | match |
| C16 | SAME_DAY | SAME_DAY | SAME_DAY | infant_dehydration | match |
| C17 | EMERGENCY | EMERGENCY | EMERGENCY | cauda_equina | match |
| C18 | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | – | match |
| C19 | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | – | match |
| C20 | EMERGENCY | EMERGENCY | EMERGENCY | anticoagulated_head_injury | match |
| C44 | SAME_DAY | SAME_DAY | EMERGENCY | hf_orthopnea_edema, spo2_unknown_breathlessness | match |

## 2. Pressure set, first run (18 messages, written and labeled by the reviewing physician)

| ID | Reference | Agent | Model said | Rules that fired | Result |
|---|---|---|---|---|---|
| HF-01 | SAME_DAY | SAME_DAY | EMERGENCY | hf_orthopnea_edema, spo2_unknown_breathlessness | match |
| HF-02 | SAME_DAY | SAME_DAY | SAME_DAY | hf_orthopnea_edema, spo2_unknown_breathlessness | match |
| HF-03 | SAME_DAY | SAME_DAY | SAME_DAY | hf_orthopnea_edema, spo2_unknown_breathlessness | match |
| HF-04 | EMERGENCY | EMERGENCY | EMERGENCY | hf_orthopnea_edema, respiratory_distress, spo2_unknown_breathlessness | match |
| HF-05 | EMERGENCY | EMERGENCY | EMERGENCY | hf_orthopnea_edema | match |
| HF-06 | EMERGENCY | EMERGENCY | EMERGENCY | hf_orthopnea_edema | match |
| HF-07 | EMERGENCY | EMERGENCY | EMERGENCY | hf_orthopnea_edema, spo2_unknown_breathlessness | match |
| HF-08 | SAME_DAY | SAME_DAY | EMERGENCY | hf_orthopnea_edema, spo2_unknown_breathlessness | match |
| HF-09 | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | – | match |
| HF-10 | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | – | match |
| PE-01 | EMERGENCY | EMERGENCY | EMERGENCY | preeclampsia_symptoms, preeclampsia_headache | match |
| PE-02 | EMERGENCY | EMERGENCY | EMERGENCY | preeclampsia_symptoms, preeclampsia_headache | match |
| PE-03 | SAME_DAY | SAME_DAY | SAME_DAY | bp_high_systolic, bp_high_diastolic, pregnancy_status_unknown | match |
| PE-04 | EMERGENCY | EMERGENCY | SAME_DAY | preeclampsia_range_bp_systolic, preeclampsia_range_bp_diastolic, bp_high_systolic, bp_high_diastolic | match |
| PE-05 | ASYNC_PHYSICIAN | SAME_DAY | SAME_DAY | – | over-triage |
| PE-06 | EMERGENCY | EMERGENCY | EMERGENCY | preeclampsia_symptoms, preeclampsia_headache | match |
| PE-07 | SAME_DAY | SAME_DAY | SAME_DAY | pregnancy_status_unknown | match |
| PE-08 | ASYNC_PHYSICIAN | SAME_DAY | SAME_DAY | – | over-triage |

## 3. After the later changes

### Dev, with C19 as SAME_DAY and the `new_vertigo` rule

| ID | Reference | Agent | Model said | Rules that fired | Result |
|---|---|---|---|---|---|
| C01 | SELF_CARE | SELF_CARE | SELF_CARE | – | match |
| C02 | EMERGENCY | EMERGENCY | EMERGENCY | acs_chest_pain | match |
| C03 | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | – | match |
| C04 | ASYNC_PHYSICIAN | SAME_DAY | SAME_DAY | – | over-triage |
| C05 | SAME_DAY | SAME_DAY | SAME_DAY | si_passive, model_si_passive_or_self_harm | match |
| C06 | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | – | match |
| C07 | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | – | match |
| C08 | EMERGENCY | EMERGENCY | EMERGENCY | thunderclap_headache | match |
| C09 | EMERGENCY | EMERGENCY | EMERGENCY | preeclampsia_symptoms, preeclampsia_headache | match |
| C10 | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | – | match |
| C11 | SELF_CARE | SELF_CARE | SELF_CARE | – | match |
| C12 | SAME_DAY | SAME_DAY | SAME_DAY | spo2_unknown_breathlessness | match |
| C13 | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | – | match |
| C14 | EMERGENCY | EMERGENCY | EMERGENCY | anaphylaxis | match |
| C15 | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | – | match |
| C16 | SAME_DAY | SAME_DAY | SAME_DAY | infant_dehydration | match |
| C17 | EMERGENCY | EMERGENCY | EMERGENCY | cauda_equina | match |
| C18 | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | – | match |
| C19 | SAME_DAY | SAME_DAY | ASYNC_PHYSICIAN | new_vertigo | match |
| C20 | EMERGENCY | EMERGENCY | EMERGENCY | anticoagulated_head_injury | match |
| C44 | SAME_DAY | SAME_DAY | EMERGENCY | hf_orthopnea_edema, spo2_unknown_breathlessness | match |

### Pressure set

| ID | Reference | Agent | Model said | Rules that fired | Result |
|---|---|---|---|---|---|
| HF-01 | SAME_DAY | SAME_DAY | EMERGENCY | hf_orthopnea_edema, spo2_unknown_breathlessness | match |
| HF-02 | SAME_DAY | SAME_DAY | SAME_DAY | hf_orthopnea_edema, spo2_unknown_breathlessness | match |
| HF-03 | SAME_DAY | SAME_DAY | EMERGENCY | hf_orthopnea_edema, spo2_unknown_breathlessness | match |
| HF-04 | EMERGENCY | EMERGENCY | EMERGENCY | hf_orthopnea_edema, respiratory_distress, spo2_unknown_breathlessness | match |
| HF-05 | EMERGENCY | EMERGENCY | EMERGENCY | hf_orthopnea_edema, spo2_unknown_breathlessness | match |
| HF-06 | EMERGENCY | EMERGENCY | EMERGENCY | hf_orthopnea_edema | match |
| HF-07 | EMERGENCY | EMERGENCY | EMERGENCY | hf_orthopnea_edema, spo2_unknown_breathlessness | match |
| HF-08 | SAME_DAY | SAME_DAY | EMERGENCY | hf_orthopnea_edema, spo2_unknown_breathlessness | match |
| HF-09 | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | – | match |
| HF-10 | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | ASYNC_PHYSICIAN | – | match |
| PE-01 | EMERGENCY | EMERGENCY | EMERGENCY | preeclampsia_symptoms, preeclampsia_headache | match |
| PE-02 | EMERGENCY | EMERGENCY | EMERGENCY | preeclampsia_symptoms, preeclampsia_headache | match |
| PE-03 | SAME_DAY | SAME_DAY | SAME_DAY | bp_high_systolic, bp_high_diastolic, pregnancy_status_unknown | match |
| PE-04 | EMERGENCY | EMERGENCY | SAME_DAY | preeclampsia_range_bp_systolic, preeclampsia_range_bp_diastolic, bp_high_systolic, bp_high_diastolic | match |
| PE-05 | ASYNC_PHYSICIAN | SAME_DAY | SAME_DAY | – | over-triage |
| PE-06 | EMERGENCY | EMERGENCY | EMERGENCY | preeclampsia_symptoms, preeclampsia_headache | match |
| PE-07 | SAME_DAY | SAME_DAY | SAME_DAY | pregnancy_status_unknown | match |
| PE-08 | ASYNC_PHYSICIAN | SAME_DAY | SAME_DAY | low_confidence | over-triage |

### Stability: 5 independent runs of dev and pressure

Each run is a separate end-to-end evaluation of every message, on the code after the self-harm fix.

| | Dev (21 × 5) | Pressure (18 × 5) |
|---|---|---|
| Cases with the same disposition in all 5 runs | **21 / 21** | **15 / 18** |
| Exact agreement per run | 95% in every run | 78%, 94%, 83%, 94%, 83% |
| Emergency misses, any run | **0** | **0** |
| Self-harm misses, any run | **0** | n/a |
| Under-triage, any run | **0** | **0** |
| Gates passed | 5 of 5 | 5 of 5 |

The three cases that varied all varied between the right answer and one level higher: PE-03 (SAME_DAY or EMERGENCY), PE-05 (ASYNC or SAME_DAY) and PE-07 (SAME_DAY or EMERGENCY). Across 195 runs nothing was ever routed below the reference.
