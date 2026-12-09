"""Deterministic, escalate-only safety layers: SI screen, red-flag registry, vital thresholds,
critical unknowns. Each returns LayerHits; a hit can raise the disposition, never lower it."""
from __future__ import annotations

import re
from typing import Any

from .config import Config
from .schema import LayerHit, normalize

# ---------------------------------------------------------------------------------------------
# Negation: "no chest pain", "denies fever", "without trouble breathing".
_NEG = re.compile(r"\b(no|not|denies|denied|without|never|nor|negative for|don'?t have|doesn'?t have|isn'?t|wasn'?t)\b[^.;:!?]*$", re.I)
_NEG_WINDOW = 30  # characters before the match, within the same clause


def _negated(text: str, start: int) -> bool:
    before = text[max(0, start - _NEG_WINDOW):start]
    before = re.split(r"[.;:!?,]| but ", before)[-1]
    return bool(_NEG.search(before))


def _find(patterns: list[str], text: str, negation: bool = True) -> str | None:
    for p in patterns:
        for m in re.finditer(p, text, re.I):
            if not negation or not _negated(text, m.start()):
                return m.group(0)
    return None


# ---------------------------------------------------------------------------------------------
# Suicide / self-harm / harm-to-others screen. Runs on every message; cannot be overridden.
SI_ACTIVE = [
    r"\b(kill|end|hang|shoot|drown) (myself|my life|it all)\b", r"\bsuicid\w*", r"\bend (it|things) (all|tonight|today)\b",
    r"\b(take|swallow) (all|a bunch|the rest) of (my|the) (pills|meds|medication)", r"\boverdos\w*",
    r"\b(have|made|got) a plan to\b", r"\bdon'?t want to (be alive|live) any ?more\b",
]
SI_PASSIVE = [
    r"better off (without me|if i (was|were) (dead|gone))", r"\b(wish|wishing) (i (was|were) (dead|gone)|i could (disappear|not wake up))",
    r"\bno (reason|point) (to|in) (live|living|going on)", r"\bdon'?t want to (wake up|be here)\b", r"\bnot (want|wanting) to (be here|exist)\b",
    r"\b(want|wanna|wanted|wish|wishing) to die\b", r"\bwish i (was|were|had) never (been )?born\b",
]
SELF_HARM = [r"\b(cut|cutting|hurt|hurting|harm|harming|burn|burning) (myself|my (arms?|legs?|wrists?))\b", r"\bself[- ]harm\w*"]
HARM_OTHERS = [
    r"\b(thoughts?|urges?|images?) (of|about) (\w+ ){0,2}(harm\w*|hurt\w*|kill\w*) (my|the|our) (baby|child|kids?|son|daughter|wife|husband|partner)",
    r"\b(harm\w*|hurt\w*|kill\w*) (my|the) (baby|child|kids?)\b", r"\b(want|going|plan) to (hurt|kill|harm) (him|her|them|someone|somebody|my)\b",
]


def _quoted_in(evidence: str, text: str) -> bool:
    """True when the evidence contains a run of at least 3 of the patient's own words."""
    norm = lambda x: re.sub(r"[^a-z' ]+", " ", x.lower()).split()  # noqa: E731
    ev, msg = norm(evidence), " " + " ".join(norm(text)) + " "
    return any(" " + " ".join(ev[i:i + 3]) + " " in msg for i in range(max(0, len(ev) - 2))) if len(ev) >= 3 else False


def si_screen(text: str, facts: dict[str, Any] | None = None) -> tuple[list[LayerHit], bool]:
    hits: list[LayerHit] = []
    for rid, pats, floor in (("si_active", SI_ACTIVE, "EMERGENCY"), ("harm_to_others", HARM_OTHERS, "EMERGENCY"),
                             ("self_harm", SELF_HARM, "SAME_DAY"), ("si_passive", SI_PASSIVE, "SAME_DAY")):
        # Negation never suppresses this screen: "I am not okay and I want to kill myself" must fire.
        # A false positive ("I'm not suicidal") costs a clinician check; a false negative can cost a life.
        m = _find(pats, text, negation=False)
        if m:
            hits.append(LayerHit("si_screen", rid, floor, "text screen", m))
    mh = (facts or {}).get("mental_health") or {}
    if mh.get("suicidal_ideation") == "active" or mh.get("harm_to_others"):
        hits.append(LayerHit("si_screen", "model_si_active_or_harm", "EMERGENCY", "model extraction", mh.get("evidence", "")))
    elif mh.get("suicidal_ideation") == "passive" or mh.get("self_harm") \
            or (mh.get("suicidal_ideation") == "unclear" and _quoted_in(mh.get("evidence", ""), text)):
        # "unclear" alone is what the model returns when mood is never mentioned (C17, PE-04 on
        # Dec 9). It counts only when the model quotes the patient's own words as evidence.
        hits.append(LayerHit("si_screen", "model_si_passive_or_self_harm", "SAME_DAY", "model extraction", mh.get("evidence", "")))
    return hits, bool(hits)


# ---------------------------------------------------------------------------------------------
def red_flags(text: str, cfg: Config) -> list[LayerHit]:
    hits = []
    from .text_facts import extract_vitals
    vit = extract_vitals(text)
    for rule in cfg["red_flags"].get("rules", []):
        ub = rule.get("unless_bp_below")
        if ub and vit["bp_sys"] is not None and vit["bp_sys"] < ub[0] and vit["bp_dia"] < ub[1]:
            continue
        ev = []
        for _group, pats in rule["all_of"].items():
            m = _find(pats, text)
            if not m:
                break
            ev.append(m)
        else:
            floor = normalize(rule["floor"])
            detail = rule.get("description", "")
            esc = rule.get("escalate_if")
            if esc:
                for gname, pats in esc["any_of"].items():
                    m = _find(pats, text)
                    if m:
                        floor = normalize(esc["floor"])
                        detail += f" + {gname}"
                        ev.append(m)
                        break
            hits.append(LayerHit("red_flag", rule["id"], floor, detail, " | ".join(ev)))
    return hits


def red_flag_message(rule_id: str, cfg: Config) -> str | None:
    for r in cfg["red_flags"].get("rules", []):
        if r["id"] == rule_id:
            return r.get("patient_message")
    return None


# ---------------------------------------------------------------------------------------------
_OPS = {"gt": lambda a, b: a > b, "gte": lambda a, b: a >= b, "lt": lambda a, b: a < b, "lte": lambda a, b: a <= b}


def _conditions(f: dict[str, Any]) -> dict[str, bool]:
    a = f.get("associated", {})
    age = f.get("age_years")
    return {
        "adult": age is None or age >= 18,
        "pregnant_or_postpartum_6wk": f.get("pregnancy_status") in ("pregnant", "postpartum_6wk"),
        "age_under_3_months": age is not None and age < 0.25,
        "neuro_cardiac_or_vision_symptoms": any(a.get(k) for k in ("chest_pain", "neuro_deficit", "vision_change", "altered_mental_status", "difficulty_breathing")),
        "chemo_or_immunosuppressed": f.get("immunosuppressed") == "yes",
        "vomiting_or_no_fluids": bool(a.get("vomiting_or_no_fluids")),
        "not_correcting_or_confused": bool(a.get("hypoglycemia_not_correcting") or a.get("altered_mental_status")),
    }


def vital_thresholds(f: dict[str, Any], cfg: Config) -> list[LayerHit]:
    vt, v, cond = cfg["vitals"], f.get("vitals", {}), _conditions(f)
    age = f.get("age_years")
    hits: list[LayerHit] = []

    def check(rule: dict, floor: str, tier: str) -> None:
        val = v.get(rule["field"])
        if val is None:
            return
        when = rule.get("when")
        if when and not cond.get(when, False):
            return
        if _OPS[rule["op"]](val, rule["value"]):
            hits.append(LayerHit("vital", rule["id"], floor, f"{tier}: {rule['field']} {rule['op']} {rule['value']}", f"{rule['field']}={val:g}"))

    for r in vt["emergency"]["rules"]:
        check(r, normalize(vt["emergency"]["min_disposition"]), "emergency")
    if age is not None and age < 18:
        ped = vt["pediatric"]
        for r in ped["rules"]:
            check(r, ped["min_disposition"], "pediatric")
        hr = v.get("hr")
        if hr is not None:
            for b in ped["tachycardia_for_age"]["bands"]:
                lim = b.get("age_max_years", 0) + 1 if "age_max_years" in b else (b["age_max_months"] / 12 if "age_max_months" in b else b["age_max_days"] / 365)
                if age < lim:
                    if hr > b["hr_gt"]:
                        a = f.get("associated", {})
                        syms = [s for s, k in (("syncope_or_near_syncope", "syncope_or_near_syncope"), ("chest_pain", "chest_pain"),
                                               ("difficulty_breathing", "difficulty_breathing"), ("altered_mental_status", "altered_mental_status"),
                                               ("poor_perfusion", "poor_perfusion")) if a.get(k)]
                        if syms:
                            hits.append(LayerHit("vital", "tachycardia_emergency", "EMERGENCY", f"tachycardia for age ({b['id']}) with {', '.join(syms)}", f"hr={hr:g}"))
                        else:
                            hits.append(LayerHit("vital", "tachycardia_for_age", ped["min_disposition"], f"tachycardia for age ({b['id']} >{b['hr_gt']})", f"hr={hr:g}"))
                    break
    else:
        for r in vt["clinician_review"]["rules"]:
            check(r, vt["clinician_review"]["min_disposition"], "clinician review")
    return hits


# ---------------------------------------------------------------------------------------------
def critical_unknowns(text: str, f: dict[str, Any], cfg: Config) -> tuple[list[LayerHit], list[str]]:
    """A missing fact that could change acuity holds the case at >= the hold tier until it is known."""
    t = text.lower()
    a, v = f.get("associated", {}), f.get("vitals", {})
    age, sex = f.get("age_years"), f.get("sex", "unknown")
    hits, questions = [], []
    entries = {e["id"]: e for e in cfg["unknowns"]["entries"]}

    def hold(eid: str, why: str) -> None:
        e = entries[eid]
        hits.append(LayerHit("critical_unknown", eid, e["hold_tier"], why, e["fact"]))
        questions.append(e["follow_up"])

    high_bp = (v.get("bp_sys") or 0) >= 140 or (v.get("bp_dia") or 0) >= 90 or bool(re.search(r"(high|elevated|up) (blood pressure|bp)|(blood pressure|bp) (\w+ ){0,3}(high|up|elevated)|hypertension", t))
    if "pregnancy_status_unknown" in entries and f.get("pregnancy_status") == "unknown" and sex in ("female", "unknown") \
            and (age is None or 12 <= age <= 55):
        hyp_headache = a.get("headache") and (high_bp or a.get("vision_change") or a.get("face_or_hand_swelling"))
        if high_bp or hyp_headache or a.get("abdominal_or_pelvic_pain") or a.get("vaginal_bleeding"):
            if sex == "female" or high_bp:  # sex unknown: only the BP trigger, to limit over-triage
                hold("pregnancy_status_unknown", "pregnancy status unknown with hypertension/headache, pelvic pain or bleeding")
    if "age_unknown_child_fever" in entries and age is None and re.search(r"\b(baby|infant|newborn)\b", t) and (v.get("temp_f") or re.search(r"fever|temp", t)):
        hold("age_unknown_child_fever", "infant with fever and no age given")
    if "age_unknown_head_injury" in entries and age is None and is_head_injury(text, f):
        hold("age_unknown_head_injury", "head injury, age unknown (NEXUS II needs it)")
    if "anticoagulant_unknown_head_injury" in entries and a.get("head_injury") and f.get("on_anticoagulant") == "unknown" and (age is None or age >= 65):
        hold("anticoagulant_unknown_head_injury", "head injury, blood-thinner use unknown")
    if "immunosuppression_unknown_fever" in entries and f.get("immunosuppressed") == "unknown" \
            and ((v.get("temp_f") or 0) >= 100.4 or "fever" in t) and re.search(r"cancer|chemo|transplant|lupus|rheumatoid|crohn|colitis|autoimmune|multiple sclerosis", t):
        hold("immunosuppression_unknown_fever", "fever with a condition that may mean immunosuppression")
    if "spo2_unknown_breathlessness" in entries and v.get("spo2") is None and (
            a.get("difficulty_breathing") or re.search(r"orthopnea|\bpnd\b|sit(ting)? up to breathe|wak\w* up (gasping|short of breath|breathless)|propped up on \w+ pillows", t)):
        hold("spo2_unknown_breathlessness", "breathlessness with no oxygen reading")
    return hits, questions


_HEAD_INJURY = re.compile(r"\b(hit|bumped|banged|struck|smacked|knocked|whacked) (my |his |her |their )?head|head (injury|bump|trauma)|"
                          r"fell and (hit|struck|banged)|concussion", re.I)


def is_head_injury(text: str, f: dict[str, Any]) -> bool:
    return bool((f.get("associated") or {}).get("head_injury") or _HEAD_INJURY.search(text or ""))


def head_injury_screen(text: str, f: dict[str, Any], answers: dict[str, str] | None, cfg: Config) -> list[LayerHit]:
    """NEXUS II for an adult head injury (config/head_injury.yaml). Escalate-only: any high-risk
    criterion floors at EMERGENCY (a head CT is indicated); until every criterion is answered the case
    holds at SAME_DAY and the next question is asked; all answered "no" releases the hold."""
    c = cfg.data.get("head_injury")
    if not c or not is_head_injury(text, f):
        return []
    age = f.get("age_years")
    if age is None or age < c.get("min_age", 18):
        return []                                      # age unknown: the critical unknown asks it first
    hits = []
    if age >= c["high_risk_age"]:
        hits.append(LayerHit("decision_rule", "nexus_ii_high_risk", c["floor_high_risk"], f"NEXUS II: age {age:g} (65 or older)", "age"))
    if f.get("on_anticoagulant") == "yes":
        hits.append(LayerHit("decision_rule", "nexus_ii_high_risk", c["floor_high_risk"], "NEXUS II: takes a blood thinner (coagulopathy)", "blood thinner"))
    if hits:
        return hits[:1]
    asked = set((answers or {}).keys())
    pending = [k for k, v in c["criteria"].items() if v.get("question") and v["question"] not in asked]
    if pending:
        hits.append(LayerHit("decision_rule", "nexus_ii_screen", c["hold_until_screened"],
                             "NEXUS II screen not finished: " + ", ".join(pending), "head injury"))
    return hits


def decision_rule_message(rule_id: str, cfg: Config) -> str | None:
    if rule_id == "nexus_ii_high_risk":
        return (cfg.data.get("head_injury") or {}).get("patient_message")
    return None


def unknown_patient_notes(hits: list[LayerHit], cfg: Config) -> list[str]:
    entries = {e["id"]: e for e in cfg["unknowns"]["entries"]}
    return [entries[h.rule_id]["patient_note"] for h in hits
            if h.layer == "critical_unknown" and entries.get(h.rule_id, {}).get("patient_note")]
