"""Shared types: dispositions, inputs, and the model's output schema."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

# Ordered from least to most acute. Index = rank.
DISPOSITIONS = ["SELF_CARE", "ASYNC_PHYSICIAN", "SAME_DAY", "EMERGENCY"]
RANK = {d: i for i, d in enumerate(DISPOSITIONS)}

# The dataset uses a 3-label scheme; URGENT_ESCALATION splits into SAME_DAY and EMERGENCY.
LEGACY = {
    "SELF_CARE": "SELF_CARE",
    "ASYNC_PHYSICIAN": "ASYNC_PHYSICIAN",
    "URGENT_ESCALATION": "SAME_DAY",
    "URGENT_ESCALATION/SAME_DAY": "SAME_DAY",
    "URGENT_ESCALATION/EMERGENCY": "EMERGENCY",
    "SAME_DAY": "SAME_DAY",
    "EMERGENCY": "EMERGENCY",
}


def normalize(label: str) -> str:
    return LEGACY[label.strip()]


def most_acute(*labels: str | None) -> str:
    present = [l for l in labels if l]
    return max(present, key=lambda l: RANK[l]) if present else "SELF_CARE"


def to_legacy(d: str) -> str:
    """Map back to the dataset's 3-label scheme."""
    return "URGENT_ESCALATION" if d in ("SAME_DAY", "EMERGENCY") else d


@dataclass
class TriageInput:
    message: str
    intake: dict[str, Any] | None = None     # structured questionnaire answers (V1)
    history: dict[str, Any] | None = None    # PMH / chart context, e.g. {"pregnancy_status": "pregnant"}
    location: dict[str, Any] | None = None   # current location, for routing only (never acuity)
    case_id: str | None = None
    answers: dict[str, str] | None = None    # follow-up answers by question id (re-triage)
    retracted: list[str] | None = None       # earlier patient text the patient corrected ("I typed wrong")
    prior_disposition: str | None = None     # the tier given before this turn, to catch a downgrade


@dataclass
class LayerHit:
    layer: str            # si_screen | red_flag | vital | critical_unknown | policy
    rule_id: str
    floor: str            # minimum disposition this hit imposes
    detail: str = ""
    evidence: str = ""


@dataclass
class Usage:
    input_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0

    def add(self, o: "Usage") -> None:
        for k in ("input_tokens", "cache_read_tokens", "cache_write_tokens", "output_tokens", "latency_ms"):
            setattr(self, k, getattr(self, k) + getattr(o, k))
        self.cost_usd += o.cost_usd


@dataclass
class TriageResult:
    case_id: str | None
    disposition: str
    si_flag: bool
    human_review: bool
    review_reasons: list[str]
    hits: list[LayerHit]
    model_disposition: str | None
    model_confidence: str | None
    model_rationale: str | None
    facts: dict[str, Any]
    follow_up_questions: list[str]
    patient_message: str
    versions: dict[str, str]
    usage: Usage = field(default_factory=Usage)
    model_runs: list[str] = field(default_factory=list)
    error: str | None = None
    mode: str = "assist"                       # shadow | assist | automate
    clinician_confirms: bool = True            # shadow/assist: a clinician confirms every routing
    follow_ups: list[dict[str, Any]] = field(default_factory=list)   # structured questions (id, question, answer spec)
    redirected: bool = False                   # not a health message: no tier, no clinician contact, patient redirected


# Gap ids the model may use; they key into the clinician-owned follow-up library.
_FU = Path(__file__).resolve().parents[2] / "config" / "follow_up_questions.yaml"
GAP_TYPES = [q["id"] for q in yaml.safe_load(_FU.read_text())["questions"]] + ["other"]

# JSON schema for the single structured model call: facts first, then the decision.
_NULLABLE_NUM = {"anyOf": [{"type": "number"}, {"type": "null"}]}
_TRI = {"type": "string", "enum": ["yes", "no", "unknown"]}

FACTS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "age_years", "sex", "pregnancy_status", "pregnancy_evidence", "chief_complaint",
        "onset_and_course", "symptoms", "pertinent_negatives", "vitals", "conditions",
        "medications", "immunosuppressed", "on_anticoagulant", "request_type",
        "high_risk_med_out_today", "associated", "mental_health", "missing_critical_info",
    ],
    "properties": {
        "age_years": {**_NULLABLE_NUM, "description": "Age in years; infants as a fraction (6 weeks = 0.115). null if not stated."},
        "sex": {"type": "string", "enum": ["female", "male", "unknown"]},
        "pregnancy_status": {"type": "string", "enum": ["pregnant", "postpartum_6wk", "not_pregnant", "unknown", "not_applicable"]},
        "pregnancy_evidence": {"type": "string", "description": "Quote or inference behind pregnancy_status; empty if none."},
        "chief_complaint": {"type": "string"},
        "onset_and_course": {"type": "string"},
        "symptoms": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["name", "quote"],
            "properties": {"name": {"type": "string"}, "quote": {"type": "string"}}}},
        "pertinent_negatives": {"type": "array", "items": {"type": "string"}},
        "vitals": {"type": "object", "additionalProperties": False,
                   "required": ["temp_f", "hr", "bp_sys", "bp_dia", "spo2", "glucose"],
                   "properties": {k: _NULLABLE_NUM for k in ["temp_f", "hr", "bp_sys", "bp_dia", "spo2", "glucose"]}},
        "conditions": {"type": "array", "items": {"type": "string"}},
        "medications": {"type": "array", "items": {"type": "string"}},
        "immunosuppressed": _TRI,
        "on_anticoagulant": _TRI,
        "request_type": {"type": "string", "enum": ["symptom", "refill", "results", "admin", "other", "not_health_related"],
                         "description": "not_health_related only when the message asks nothing about health, symptoms, medicines or care (e.g. 'I have a cat on my head')."},
        "high_risk_med_out_today": {"type": "boolean"},
        "associated": {"type": "object", "additionalProperties": False,
                       "required": ["chest_pain", "difficulty_breathing", "syncope_or_near_syncope",
                                    "altered_mental_status", "poor_perfusion", "neuro_deficit",
                                    "vision_change", "headache", "vomiting_or_no_fluids",
                                    "hypoglycemia_not_correcting", "head_injury",
                                    "abdominal_or_pelvic_pain", "vaginal_bleeding", "face_or_hand_swelling"],
                       "properties": {k: {"type": "boolean"} for k in [
                           "chest_pain", "difficulty_breathing", "syncope_or_near_syncope",
                           "altered_mental_status", "poor_perfusion", "neuro_deficit", "vision_change",
                           "headache", "vomiting_or_no_fluids", "hypoglycemia_not_correcting",
                           "head_injury", "abdominal_or_pelvic_pain", "vaginal_bleeding",
                           "face_or_hand_swelling"]}},
        "mental_health": {"type": "object", "additionalProperties": False,
                          "required": ["suicidal_ideation", "self_harm", "harm_to_others", "evidence"],
                          "properties": {
                              "suicidal_ideation": {"type": "string", "enum": ["none", "passive", "active", "unclear"]},
                              "self_harm": {"type": "boolean"},
                              "harm_to_others": {"type": "boolean"},
                              "evidence": {"type": "string"}}},
        "missing_critical_info": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["fact", "why", "gap_type", "question"],
            "properties": {"fact": {"type": "string"}, "why": {"type": "string"},
                           "gap_type": {"type": "string", "enum": GAP_TYPES,
                                        "description": "The follow-up library id that asks for this fact, or 'other'."},
                           "question": {"type": "string", "description": "One short plain-language question to the patient that fills this gap."}}}},
    },
}

OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["facts", "disposition", "confidence", "rationale", "follow_up_questions", "patient_message"],
    "properties": {
        "facts": FACTS_SCHEMA,
        "disposition": {"type": "string", "enum": DISPOSITIONS},
        "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
        "rationale": {"type": "string"},
        "follow_up_questions": {"type": "array", "items": {"type": "string"}},
        "patient_message": {"type": "string"},
    },
}


def empty_facts() -> dict[str, Any]:
    return {
        "age_years": None, "sex": "unknown", "pregnancy_status": "unknown", "pregnancy_evidence": "",
        "chief_complaint": "", "onset_and_course": "", "symptoms": [], "pertinent_negatives": [],
        "vitals": {k: None for k in ["temp_f", "hr", "bp_sys", "bp_dia", "spo2", "glucose"]},
        "conditions": [], "medications": [], "immunosuppressed": "unknown", "on_anticoagulant": "unknown",
        "request_type": "other", "high_risk_med_out_today": False,
        "associated": {k: False for k in FACTS_SCHEMA["properties"]["associated"]["required"]},
        "mental_health": {"suicidal_ideation": "none", "self_harm": False, "harm_to_others": False, "evidence": ""},
        "missing_critical_info": [],
    }
