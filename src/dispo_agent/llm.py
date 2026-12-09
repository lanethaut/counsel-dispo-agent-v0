"""Pluggable model clients. The same prompt and schema run on any configured model.

`get_client()` returns the real Anthropic client when ANTHROPIC_API_KEY is set, and the offline
mock otherwise. The mock only exercises the pipeline; its outputs say nothing about accuracy.
"""
from __future__ import annotations

import json
import os
import re
import time
from typing import Any, Protocol

from .config import Config
from .schema import OUTPUT_SCHEMA, Usage, empty_facts
from .text_facts import extract_age_years, extract_sex, extract_vitals


class ModelClient(Protocol):
    name: str
    is_mock: bool

    def triage(self, system_prompt: str, user_content: str, model_key: str) -> tuple[dict[str, Any], Usage]: ...


def cost(usage: Usage, price: dict[str, float]) -> float:
    return (usage.input_tokens * price["input"] + usage.output_tokens * price["output"]
            + usage.cache_read_tokens * price["cache_read"] + usage.cache_write_tokens * price["cache_write"]) / 1e6


class AnthropicClient:
    is_mock = False

    def __init__(self, cfg: Config):
        import anthropic  # imported here so the mock works without the SDK

        self.cfg = cfg
        self._client = anthropic.Anthropic(max_retries=2, timeout=60)  # key from ANTHROPIC_API_KEY
        self.name = "anthropic"

    def triage(self, system_prompt: str, user_content: str, model_key: str) -> tuple[dict[str, Any], Usage]:
        m = self.cfg["models"]["models"][model_key]
        t0 = time.monotonic()
        resp = self._client.messages.create(
            model=m["id"],
            max_tokens=m["max_tokens"],
            system=[{"type": "text", "text": system_prompt, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": user_content}],
            output_config={"effort": m.get("effort", "medium"),
                           "format": {"type": "json_schema", "schema": OUTPUT_SCHEMA}},
        )
        latency = int((time.monotonic() - t0) * 1000)
        if resp.stop_reason in ("refusal", "max_tokens"):
            raise RuntimeError(f"model stopped: {resp.stop_reason}")
        text = next(b.text for b in resp.content if b.type == "text")
        u = resp.usage
        usage = Usage(input_tokens=u.input_tokens, output_tokens=u.output_tokens,
                      cache_read_tokens=getattr(u, "cache_read_input_tokens", 0) or 0,
                      cache_write_tokens=getattr(u, "cache_creation_input_tokens", 0) or 0, latency_ms=latency)
        usage.cost_usd = cost(usage, m["price_per_mtok"])
        return json.loads(text), usage


class MockClient:
    """Offline stand-in with crude keyword logic. Used for wiring, tests and UI work only."""

    is_mock = True
    name = "mock"

    def __init__(self, cfg: Config):
        self.cfg = cfg

    def triage(self, system_prompt: str, user_content: str, model_key: str) -> tuple[dict[str, Any], Usage]:
        m = re.search(r"<patient_message>(.*?)</patient_message>", user_content, re.S)
        text = m.group(1) if m else user_content
        t = text.lower()
        f = empty_facts()
        f["age_years"] = extract_age_years(text)
        f["sex"] = extract_sex(text)
        f["vitals"] = extract_vitals(text)
        f["chief_complaint"] = text.strip().split(".")[0][:120]
        a = f["associated"]
        kw = {
            "chest_pain": r"chest (pain|pressure|tight)", "difficulty_breathing": r"short of breath|can'?t breathe|winded|breathless",
            "syncope_or_near_syncope": r"faint|passed out", "altered_mental_status": r"confus|not making sense",
            "neuro_deficit": r"slurr|droop|weakness on one side", "vision_change": r"vision|seeing spots|blurry",
            "headache": r"headache", "vomiting_or_no_fluids": r"vomit|threw up|thrown up|can'?t keep",
            "head_injury": r"hit (my |his |her )?head", "abdominal_or_pelvic_pain": r"belly|abdom|pelvic|cramp",
            "vaginal_bleeding": r"bleeding", "face_or_hand_swelling": r"face looks puffy|rings don'?t fit",
        }
        for k, p in kw.items():
            a[k] = bool(re.search(p, t))
        if re.search(r"pregnan|prenatal|baby shower", t):
            f["pregnancy_status"] = "pregnant"
        elif re.search(r"postpartum|gave birth|had my baby", t):
            f["pregnancy_status"] = "postpartum_6wk"
        elif f["sex"] == "male" or (f["age_years"] is not None and (f["age_years"] < 12 or f["age_years"] > 55)):
            f["pregnancy_status"] = "not_applicable"
        elif re.search(r"not pregnant|iud|postmenopaus", t):
            f["pregnancy_status"] = "not_pregnant"
        f["on_anticoagulant"] = "yes" if re.search(r"warfarin|eliquis|xarelto|blood thinner", t) else "unknown"
        f["request_type"] = "refill" if "refill" in t else "symptom"

        if re.search(r"crushing|can'?t breathe|throat feels tight|worst headache", t):
            d = "EMERGENCY"
        elif re.search(r"worse|swollen|fever|bleeding|pain", t):
            d = "ASYNC_PHYSICIAN"
        elif re.search(r"refill|results|referral|discuss", t):
            d = "ASYNC_PHYSICIAN"
        else:
            d = "SELF_CARE"
        out = {"facts": f, "disposition": d, "confidence": "medium",
               "rationale": "[MOCK] keyword placeholder, not a model decision.",
               "follow_up_questions": [], "patient_message": "[MOCK] A member of the care team will review your message."}
        usage = Usage(input_tokens=len(user_content) // 4, cache_read_tokens=len(system_prompt) // 4, output_tokens=450, latency_ms=0)
        usage.cost_usd = cost(usage, self.cfg["models"]["models"][model_key]["price_per_mtok"])
        return out, usage


def get_client(cfg: Config, force_mock: bool = False) -> ModelClient:
    if not force_mock and os.environ.get("ANTHROPIC_API_KEY"):
        return AnthropicClient(cfg)
    return MockClient(cfg)
