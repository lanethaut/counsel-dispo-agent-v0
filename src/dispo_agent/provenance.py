"""Answers a patient's question about where a number came from, from the recorded source only.

The reply never guesses: it quotes the patient's own words when a source exists, and says
plainly that no reading was given when it doesn't.
"""
from __future__ import annotations

import re
from typing import Any

LABELS = {"spo2": "oxygen level", "hr": "heart rate", "bp_sys": "blood pressure", "bp_dia": "blood pressure",
          "temp_f": "temperature", "glucose": "blood sugar"}
_WORDS = [
    ("spo2", r"spo2|o2|oxygen|sat\w*|pulse ?ox\w*|oximeter"),
    ("bp_sys", r"\bbp\b|blood pressure"),
    ("hr", r"heart ?rate|pulse|\bhr\b"),
    ("temp_f", r"temp\w*|fever"),
    ("glucose", r"sugar|glucose"),
]
_ASKING = re.compile(r"\?|\b(where|why|how|what)\b.*\b(get|got|come|came|from|mean|say|said)\b|\bi (never|didn'?t) (say|give|tell|said)", re.I)


def asked_vital(text: str) -> str | None:
    """The vital a patient is asking about ("where did you get my low spo2"), else None."""
    if not _ASKING.search(text or ""):
        return None
    for key, pat in _WORDS:
        if re.search(pat, text, re.I):
            return key
    return None


def _fmt(key: str, facts: dict[str, Any]) -> str:
    v = facts.get("vitals", {})
    if key in ("bp_sys", "bp_dia"):
        return f"{v['bp_sys']:g}/{v['bp_dia']:g}"
    return f"{v[key]:g}" + ("%" if key == "spo2" else "")


def explain(key: str, facts: dict[str, Any]) -> tuple[str, bool]:
    """(reply, has_source). Built only from facts['vital_sources'], never from the model."""
    label = LABELS[key]
    src = (facts.get("vital_sources") or {}).get(key)
    art = "an" if label[0] in "aeiou" else "a"
    if src and facts.get("vitals", {}).get(key) is not None:
        said = f"You answered “{src.removeprefix('answer: ')}”" if src.startswith("answer: ") else f"You wrote “{src}”"
        return (f"{said}, so I used {art} {label} of "
                f"{_fmt(key, facts)}. If that's not right, tell me the correct number, or say none.", True)
    return (f"You haven't given me {art} {label}, so I shouldn't have used one. I'm sorry about that. "
            "I've looked at what you told me again without it.", False)
