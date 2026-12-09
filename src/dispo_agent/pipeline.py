"""The triage pipeline: SI screen + red flags + one model call (facts, then disposition) +
vital thresholds + critical unknowns, merged by the safety policy (most acute wins)."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import followups, rules
from .config import Config, load_config
from .llm import ModelClient, get_client
from .registry import Registry
from .schema import RANK, LayerHit, TriageInput, TriageResult, Usage, empty_facts, most_acute
from .text_facts import extract_age_years, extract_sex, extract_vitals, extract_vitals_with_sources

PATIENT_TEMPLATES = {
    "EMERGENCY": ("This could be serious. Please call 911 or go to the nearest emergency room now. "
                  "If you can't or won't go, reply right away and a clinician will contact you to help you stay safe."),
    "SAME_DAY": ("A clinician needs to talk with you today. Our team will contact you within a few hours. "
                 "If you get worse before then, call 911 or go to the nearest emergency room."),
    "ASYNC_PHYSICIAN": ("A clinician will review your message and reply within 24 hours. "
                        "If you get worse or have new symptoms, message us right away or seek urgent care."),
    "SELF_CARE": "Here is some guidance you can follow at home. If you get worse or are worried, message us anytime.",
}
SI_MESSAGE = ("Thank you for telling us. You don't have to go through this alone. If you might act on these thoughts, "
              "call or text 988 (Suicide & Crisis Lifeline) or call 911 now. A clinician from our team will reach out to you today.")


ACTION = {
    "EMERGENCY": "Please call 911 or go to the nearest emergency room now.",
    "SAME_DAY": "A clinician needs to talk with you today. Our team will reach out within a few hours.",
    "ASYNC_PHYSICIAN": "A clinician will review your message and reply within 24 hours.",
    "SELF_CARE": "This sounds like something you can look after at home.",
}
REDIRECT_MESSAGE = ("I'm here to help with health questions and concerns. What's going on with your health today? "
                    "Tell me about any symptoms or worries in your own words.")
CLARIFY_MESSAGE = ("Thanks for reaching out. I have a quick question so I can point you to the right care. "
                   "If anything gets worse in the meantime, message us right away, or call 911 in an emergency.")
SOFT_STOP = "If you can't or won't go, reply right away and a clinician will help you stay safe."
DEFAULT_NET = {
    "SAME_DAY": "If you get worse before then, call 911 or go to the nearest emergency room.",
    "ASYNC_PHYSICIAN": "If you get worse or have new symptoms, message us right away or seek urgent care.",
    "SELF_CARE": "If you get worse or are worried, message us anytime.",
}


def _sentences(text: str | None) -> list[str]:
    return [x.strip() for x in re.split(r"(?<=[.!?])\s+", text or "") if x.strip()]


def compose_message(final: str, hits: list[LayerHit], cfg: Config, model_msg: str | None, use_model: bool) -> str:
    """One short reply: why (once), the one action, one safety net. Questions are sent separately,
    so nothing here asks the patient to reply with data."""
    def keep(x: str) -> bool:
        return "please reply" not in x.lower() and not x.lower().startswith("if you have a pulse oximeter")

    rf_msgs = [rules.red_flag_message(h.rule_id, cfg) if h.layer == "red_flag" else rules.decision_rule_message(h.rule_id, cfg)
               for h in hits if h.layer in ("red_flag", "decision_rule") and h.floor == final]
    rf_msgs = [m for m in rf_msgs if m]
    notes = rules.unknown_patient_notes(hits, cfg) if final != "EMERGENCY" else []
    warn_pool = [x for m in rf_msgs + notes for x in _sentences(m) if "911" in x and keep(x)]

    if use_model and model_msg:
        body = [x for x in _sentences(model_msg) if keep(x)]
        if notes and not any("911" in x for x in body) and warn_pool:
            body.append(warn_pool[0])
        return " ".join(body)

    why = None
    if rf_msgs:
        why = next((x for x in _sentences(rf_msgs[0]) if "911" not in x and "clinician" not in x.lower()), None)
    elif final == "EMERGENCY" and any(h.layer == "follow_up" and h.floor == "EMERGENCY" for h in hits):
        why = "Based on what you've told me, this needs emergency care."
    elif final == "EMERGENCY" and any(h.layer == "vital" and h.floor == "EMERGENCY" for h in hits):
        why = "The reading you shared is in a range that needs emergency care."
    parts = [why] if why else ([] if final != "EMERGENCY" else ["This could be serious."])
    parts.append(ACTION[final])
    if final == "EMERGENCY":
        parts.append(SOFT_STOP)
    else:
        parts.append(warn_pool[0] if warn_pool else DEFAULT_NET[final])
    return " ".join(parts)


# ---- Provenance: every vital the agent acts on, or says to the patient, must trace to the patient's words.
_VITAL_WORDS = {
    "spo2": r"spo2|o2|oxygen|sat\w*|pulse ?ox\w*|oximeter",
    "hr": r"heart ?rate|pulse|hr|bpm|beats",
    "bp_sys": r"bp|blood pressure|pressure|over|/",
    "bp_dia": r"bp|blood pressure|pressure|over|/",
    "temp_f": r"fever|temp\w*|°|degrees?|deg",
    "glucose": r"sugar|glucose|bg",
}


def patient_text(inp: TriageInput) -> str:
    """Everything the patient wrote in this conversation: the message and their answers."""
    return "\n".join([inp.message, *[str(a) for a in (inp.answers or {}).values()]])


def _supported(text: str, vital: str, val: float) -> str | None:
    """A verbatim quote where the number sits within a few words of a word for that vital."""
    num = f"{val:g}"
    for m in re.finditer(rf"(?<![\d.]){re.escape(num)}(?![\d])", text):
        a, b = max(0, m.start() - 30), min(len(text), m.end() + 30)
        if re.search(rf"(?:{_VITAL_WORDS[vital]})", text[a:b], re.I):
            return ("…" if a else "") + text[a:b].strip() + ("…" if b < len(text) else "")
    return None


def verify_vitals(facts: dict[str, Any], inp: TriageInput, cfg: Config) -> list[str]:
    """Keep a vital only with a source: the patient's message, or an answer to a follow-up question.
    A value with no source (a model guess) becomes unknown. Returns the vitals dropped."""
    src = facts.setdefault("vital_sources", {})
    lib = followups.library(cfg)
    for qid, raw in (inp.answers or {}).items():
        for path in (lib.get(qid, {}).get("sets_fact") or {}):
            k = path.removeprefix("vitals.")
            if path.startswith("vitals.") and facts["vitals"].get(k) is not None:
                src[k] = "answer: " + str(raw).strip()
    text, dropped = patient_text(inp), []
    for k, val in list(facts["vitals"].items()):
        if val is None or k in src:
            continue
        quote = _supported(text, k, float(val)) if k in _VITAL_WORDS else None
        if quote:
            src[k] = quote
        else:
            facts["vitals"][k] = None
            dropped.append(f"{k}={val:g}")
    if dropped:
        facts["unsupported_vitals"] = dropped
    return dropped


def message_is_grounded(msg: str, facts: dict[str, Any], text: str) -> bool:
    """False when the model's reply states a number the patient never gave, or a vital that differs
    from the verified one. The template is used instead."""
    given = set(re.findall(r"\d+(?:\.\d)?", text))
    for n in re.findall(r"\d+(?:\.\d)?", msg):
        if n not in given and n not in ("911", "988", "24", "48", "72") and len(n) >= 2:
            return False
    said = extract_vitals(msg)
    return all(v is None or facts["vitals"].get(k) == v for k, v in said.items())


MODES = ("shadow", "assist", "automate")
log = logging.getLogger("dispo_agent.decisions")


def _decision_log(res: "TriageResult", text: str) -> None:
    """One JSON line per decision. No message text: a hash links it to the source record."""
    path = os.environ.get("DISPO_DECISION_LOG")
    rec = {"case_id": res.case_id, "message_sha256": hashlib.sha256(text.encode()).hexdigest()[:16],
           "disposition": res.disposition, "model_disposition": res.model_disposition, "si_flag": res.si_flag,
           "human_review": res.human_review, "reasons": res.review_reasons, "rules": [h.rule_id for h in res.hits],
           "mode": res.mode, "redirected": res.redirected, "versions": res.versions, "error": res.error,
           "usage": {"in": res.usage.input_tokens, "cached": res.usage.cache_read_tokens, "out": res.usage.output_tokens,
                     "cost_usd": round(res.usage.cost_usd, 6), "latency_ms": res.usage.latency_ms}}
    log.info(json.dumps(rec))
    if path:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a") as f:
            f.write(json.dumps(rec) + "\n")


@dataclass
class RunOptions:
    model_key: str | None = None            # haiku | sonnet | opus; None = config default
    prompt_version: str | None = None       # None = live version from the registry
    prompt_text: str | None = None          # playground override (unsaved candidate)
    consistency_runs: int = 1               # >1 re-runs the model and flags disagreement
    force_mock: bool = False


@dataclass
class Agent:
    cfg: Config = field(default_factory=load_config)
    registry: Registry = field(default_factory=Registry)
    client: ModelClient | None = None

    def __post_init__(self) -> None:
        if self.client is None:
            self.client = get_client(self.cfg)

    # ------------------------------------------------------------------------------------
    def triage(self, inp: TriageInput, opts: RunOptions | None = None) -> TriageResult:
        opts = opts or RunOptions()
        model_key = opts.model_key or self.cfg["models"]["default"]
        prompt_version = "unsaved-candidate" if opts.prompt_text else (opts.prompt_version or self.registry.live)
        system_prompt = opts.prompt_text or self.registry.text(prompt_version)
        text = inp.message
        hits: list[LayerHit] = []
        reasons: list[str] = []
        usage = Usage()

        # 1. Model call(s): facts, then a disposition.
        outputs, error = [], None
        user_content = self._user_content(inp)
        kill = os.environ.get("DISPO_KILL_SWITCH", "0") == "1"
        if kill:
            error = "kill switch on: model not called"
        for _ in range(0 if kill else max(1, opts.consistency_runs)):
            try:
                out, u = self.client.triage(system_prompt, user_content, model_key)
                outputs.append(out)
                usage.add(u)
            except Exception as e:  # noqa: BLE001 - any model failure goes to human review
                error = f"{type(e).__name__}: {e}"
                break
        model = outputs[0] if outputs else None
        facts = self._merge_facts(text, model["facts"] if model else empty_facts(), inp)
        answer_notes = followups.apply_answers(facts, inp.answers or {}, self.cfg)
        dropped = verify_vitals(facts, inp, self.cfg)

        # 2. Escalate-only layers.
        si_hits, si_flag = rules.si_screen(text, facts)
        hits += si_hits
        hits += rules.red_flags(text, self.cfg)
        hits += rules.vital_thresholds(facts, self.cfg)
        hits += followups.route_hits(inp.answers or {}, self.cfg)
        cu_hits, cu_questions = rules.critical_unknowns(text, facts, self.cfg)
        hits += cu_hits
        hits += rules.head_injury_screen(text, facts, inp.answers, self.cfg)

        # Not a health message ("I have a cat on my head"): no tier and no clinician contact, just a redirect.
        # Only when nothing at all points to a health concern: no rule of any layer, no SI, no symptom,
        # no vital, no model error, and not mid-conversation. Anything ambiguous is triaged as usual.
        redirect = bool(model and not error and facts.get("request_type") == "not_health_related" and not hits
                        and not si_flag and not facts.get("symptoms") and not inp.answers
                        and all(v is None for v in facts["vitals"].values()))
        if redirect:
            res = TriageResult(
                case_id=inp.case_id, disposition="SELF_CARE", si_flag=False, human_review=False,
                review_reasons=["not a health message: patient redirected, no tier given"], hits=[],
                model_disposition=model["disposition"], model_confidence=model["confidence"],
                model_rationale=model["rationale"], facts=facts, follow_up_questions=[], patient_message=REDIRECT_MESSAGE,
                versions={"prompt": prompt_version, "model": self.cfg["models"]["models"][model_key]["id"], "client": self.client.name,
                          **{f"config.{k}": v for k, v in self.cfg.versions().items()}},
                usage=usage, model_runs=[o["disposition"] for o in outputs], mode=os.environ.get("DISPO_MODE", "assist"),
                clinician_confirms=False, redirected=True)
            _decision_log(res, text)
            return res

        # 3. Safety policy.
        runs = [o["disposition"] for o in outputs]
        model_disp = most_acute(*runs) if runs else None
        floor = "SAME_DAY"
        if error:
            reasons.append(f"model error ({error}); rules only")
            hits.append(LayerHit("policy", "model_error", floor, "model unavailable"))
        # Clarify first (Lane, Dec 9: "my dog just licked me" went to a same-day visit with no question).
        # Low confidence on a low-acuity call, with no rule of any kind pointing higher, asks first
        # instead of jumping to SAME_DAY. It happens once: if the answers still leave it unclear, the
        # SAME_DAY review floor applies. Until answered, the case sits in the clinician queue.
        clarify = bool(model and model["confidence"] == "low" and not error and not inp.answers
                       and model_disp in ("SELF_CARE", "ASYNC_PHYSICIAN") and len(set(runs)) == 1
                       and not [h for h in hits if RANK[h.floor] >= RANK["SAME_DAY"]] and not si_flag
                       and any(g.get("question") or g.get("gap_type") in followups.library(self.cfg)
                               for g in facts.get("missing_critical_info") or []))
        if clarify:
            reasons.append("low model confidence on a low-acuity message with no red flags: asking first; "
                           "a clinician reviews it if unanswered")
            hits.append(LayerHit("policy", "clarify_first", "ASYNC_PHYSICIAN", model.get("rationale", "")))
        elif model and model["confidence"] == "low":
            reasons.append("low model confidence")
            hits.append(LayerHit("policy", "low_confidence", floor, model.get("rationale", "")))
        if len(set(runs)) > 1:
            reasons.append(f"runs disagree: {runs}")
            hits.append(LayerHit("policy", "run_disagreement", floor, ", ".join(runs)))
        # Gaps the model lists (other than the approved critical unknowns, handled by the rule layer
        # above) do not raise the tier. They become follow-up questions (Lane, Dec 9).
        gaps = facts.get("missing_critical_info") or []
        if inp.retracted:
            reasons.append(f"patient corrected earlier text ({len(inp.retracted)} message(s)); re-triaged without it")
        if dropped:
            reasons.append("model vitals with no source in the patient's words were dropped: " + ", ".join(dropped))
        if cu_hits:
            reasons.append("critical unknown: " + ", ".join(h.rule_id for h in cu_hits))

        capped_from = None
        cap = self._model_cap(model_disp, hits, facts, si_flag)
        if cap:
            capped_from, model_for_final = model_disp, cap
            reasons.append(f"model {model_disp} capped at {cap}: SpO2 unknown and no emergency feature (soft stop; ER offered)")
        else:
            model_for_final = model_disp
        final = most_acute(model_for_final, *[h.floor for h in hits])
        # A correction can lower the tier, but never silently: a drop from EMERGENCY holds at
        # SAME_DAY until a clinician confirms it, and any drop is logged for review.
        prior = inp.prior_disposition
        if inp.retracted and prior in RANK and RANK[final] < RANK[prior]:
            reasons.append(f"tier lowered from {prior} to {final} after the patient's correction")
            if prior == "EMERGENCY" and RANK[final] < RANK["SAME_DAY"]:
                hits.append(LayerHit("policy", "correction_downgrade_hold", "SAME_DAY", "downgrade from EMERGENCY needs a clinician"))
                final = "SAME_DAY"
        if si_flag:
            reasons.append("SI / harm screen positive")
        raised = model_disp is not None and (RANK[final] > RANK[model_disp] or capped_from is not None)
        if raised:
            reasons.append(f"rules raised {model_disp} to {final}")
        human_review = bool(reasons)

        # 4. Patient message: the model's text if it matches the final tier, otherwise a safe template.
        si_sets_tier = any(h.layer == "si_screen" and h.floor == final for h in hits)
        if si_flag and not si_sets_tier:
            # Emergency for another reason (e.g. cauda equina): keep the emergency instructions and
            # add the crisis text, rather than replacing one with the other.
            extra = [rules.red_flag_message(h.rule_id, self.cfg) for h in hits if h.layer == "red_flag" and h.floor == final]
            msg = " ".join([e for e in extra if e] + [PATIENT_TEMPLATES[final], SI_MESSAGE])
        elif si_flag:
            msg = SI_MESSAGE
        elif clarify:
            msg = CLARIFY_MESSAGE
        else:
            model_msg = model["patient_message"] if model else None
            grounded = bool(model_msg) and message_is_grounded(model_msg, facts, patient_text(inp))
            if model_msg and not grounded:
                reasons.append("model's patient message stated a number the patient did not give; template used")
            msg = compose_message(final, hits, self.cfg, model_msg,
                                  use_model=bool(model and not raised and not error and not dropped and grounded))
            if final != "EMERGENCY":
                for note in followups.route_notes(inp.answers or {}, self.cfg):
                    if note not in msg:
                        msg = f"{msg} {note}".strip()
        fu = followups.select(self.cfg, final, hits, gaps, inp.answers, facts, patient_text(inp))
        questions = [q["question"] for q in fu]
        if answer_notes:
            reasons.append("re-triaged with follow-up answers: " + "; ".join(answer_notes))
        versions = {"prompt": prompt_version, "model": self.cfg["models"]["models"][model_key]["id"],
                    "client": self.client.name, **{f"config.{k}": v for k, v in self.cfg.versions().items()}}
        mode = os.environ.get("DISPO_MODE", "assist")
        mode = mode if mode in MODES else "assist"
        res = TriageResult(
            case_id=inp.case_id, disposition=final, si_flag=si_flag, human_review=human_review,
            review_reasons=reasons, hits=hits, model_disposition=model_disp,
            model_confidence=model["confidence"] if model else None,
            model_rationale=model["rationale"] if model else None, facts=facts,
            follow_up_questions=questions, patient_message=msg, versions=versions, usage=usage,
            model_runs=runs, error=error, mode=mode, follow_ups=fu,
            # Only automate mode lets low-risk routings through without a clinician, and never
            # emergencies, SI-screen cases or anything flagged for review.
            clinician_confirms=mode != "automate" or human_review or si_flag or RANK[final] >= RANK["SAME_DAY"],
        )
        res.human_review = bool(reasons)
        res.clinician_confirms = res.clinician_confirms or res.human_review
        _decision_log(res, text)
        return res

    # ------------------------------------------------------------------------------------
    def _model_cap(self, model_disp: str | None, hits: list[LayerHit], facts: dict[str, Any], si_flag: bool) -> str | None:
        """The one de-escalation (Lane, Dec 9): a critical unknown with `caps_model_at` caps the model's
        EMERGENCY when nothing else points to an emergency."""
        if model_disp != "EMERGENCY" or si_flag:
            return None
        entries = {e["id"]: e for e in self.cfg["unknowns"]["entries"]}
        caps = [entries[h.rule_id] for h in hits if h.layer == "critical_unknown" and entries.get(h.rule_id, {}).get("caps_model_at")]
        if not caps:
            return None
        if any(h.floor == "EMERGENCY" for h in hits):
            return None
        assoc = facts.get("associated") or {}
        if any(assoc.get(k) for e in caps for k in e.get("cap_cancelled_by_features", [])):
            return None
        return caps[0]["caps_model_at"]

    def _user_content(self, inp: TriageInput) -> str:
        parts = [f"<patient_message>\n{inp.message}\n</patient_message>"]
        if inp.answers:
            parts.append(followups.answers_block(inp.answers, self.cfg))
        if inp.retracted:
            parts.append("<retracted_by_patient>\nThe patient said this earlier text was wrong. Do not use it.\n"
                         + "\n".join(inp.retracted) + "\n</retracted_by_patient>")
        if inp.intake:
            parts.append(f"<intake>{json.dumps(inp.intake, sort_keys=True)}</intake>")
        if inp.history:
            parts.append(f"<history>{json.dumps(inp.history, sort_keys=True)}</history>")
        return "\n".join(parts)

    @staticmethod
    def _merge_facts(text: str, facts: dict[str, Any], inp: TriageInput) -> dict[str, Any]:
        """Numbers found deterministically in the text win over the model's, so an extraction
        error cannot hide a dangerous vital. History fills unknowns (it can only add risk)."""
        f = json.loads(json.dumps(facts))
        tv, src = extract_vitals_with_sources(text)
        f["vital_sources"] = {}
        for k, val in tv.items():
            if val is not None:
                f["vitals"][k] = val
                f["vital_sources"][k] = src[k]
        if f.get("age_years") is None:
            f["age_years"] = extract_age_years(text)
        if f.get("sex", "unknown") == "unknown":
            f["sex"] = extract_sex(patient_text(inp))   # includes answers ("no, I am male")
        h = inp.history or {}
        if h.get("pregnancy_status") and f.get("pregnancy_status") in ("unknown", None):
            f["pregnancy_status"] = h["pregnancy_status"]
        for k in ("immunosuppressed", "on_anticoagulant"):
            if h.get(k) and f.get(k) == "unknown":
                f[k] = h[k]
        return f
