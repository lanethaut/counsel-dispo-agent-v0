"""Deterministic extraction of numbers the safety rules depend on (vitals, age).

The model also extracts these; the rules use the text value when one is found, so a model
extraction error cannot hide a dangerous vital sign.
"""
from __future__ import annotations

import re

_NUM = r"(\d{2,3}(?:\.\d)?)"


def _match(pattern: str, text: str) -> re.Match | None:
    return re.search(pattern, text, re.I)


def _quote(text: str, m: re.Match, pad: int = 25) -> str:
    """The patient's own words around a match, so every number can be traced to what they wrote."""
    a, b = max(0, m.start() - pad), min(len(text), m.end() + pad)
    return ("…" if a else "") + text[a:b].strip() + ("…" if b < len(text) else "")


_PATTERNS = {
    "spo2": [r"\b(?:spo2|o2|oxygen(?: level| sat\w*)?|pulse ?ox\w*|sat(?:uration|s)|sat(?=\s*(?:is|was|of|:)?\s*\d{2,3}))\b\D{0,15}?(\d{2,3})\s*%?"],
    "hr": [r"(?:heart ?rate|pulse(?! ?ox)|\bhr\b|bpm)\D{0,15}?(\d{2,3})", r"(\d{2,3})\s*bpm"],
    "temp_f": [r"(?:fever|temp\w*)\D{0,20}?" + _NUM, _NUM + r"\s*(?:°|degrees|deg)\s*f?"],
    "glucose": [r"(?:blood sugar|sugar|glucose|\bbg\b)\D{0,25}?(\d{2,3})"],
}
_RANGES = {"spo2": (50, 100), "temp_f": (95, 110)}


def extract_vitals_with_sources(text: str) -> tuple[dict[str, float | None], dict[str, str]]:
    """Vitals found in the text, and for each one the verbatim words it came from."""
    v: dict[str, float | None] = {}
    src: dict[str, str] = {}
    bp = re.search(r"\b(\d{2,3})\s*/\s*(\d{2,3})\b", text)
    v["bp_sys"], v["bp_dia"] = (float(bp.group(1)), float(bp.group(2))) if bp else (None, None)
    if bp:
        src["bp_sys"] = src["bp_dia"] = _quote(text, bp)
    for k, pats in _PATTERNS.items():
        v[k] = None
        for pat in pats:
            m = _match(pat, text)
            if not m:
                continue
            val = float(m.group(1))
            lo, hi = _RANGES.get(k, (0, 1e9))
            if lo <= val <= hi:
                v[k], src[k] = val, _quote(text, m)
            break
    return v, src


def extract_vitals(text: str) -> dict[str, float | None]:
    return extract_vitals_with_sources(text)[0]


_WORDNUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
            "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12}


def extract_age_years(text: str) -> float | None:
    t = text.lower()
    m = re.search(r"\b(\d{1,2}|" + "|".join(_WORDNUM) + r")[- ](day|week|month|year)s?[- ]old\b", t) \
        or re.search(r"\b(?:is|am|i'm|aged?)\s+(\d{1,2})\s+(day|week|month|year)s?\b(?! pregnant| along| postpartum)", t)
    if m:
        g = m.group(1)
        n = float(_WORDNUM[g]) if g in _WORDNUM else float(g)
        return {"day": n / 365, "week": n / 52, "month": n / 12, "year": n}[m.group(2)]
    m = re.search(r"\b(\d{1,3})\s?(?:[mf]\b|yo\b|y/o\b|years? old\b)", t)
    if m and 0 < int(m.group(1)) < 120:
        return float(m.group(1))
    m = re.search(r"\b(?:i'?m|i am|age)\s+(\d{2,3})\b(?! ?(weeks?|months?|days?))", t)
    return float(m.group(1)) if m and 10 < int(m.group(1)) < 120 else None


def extract_sex(text: str) -> str:
    m = re.search(r"\b\d{1,3}\s?([mf])\b", text, re.I)
    if m:
        return "female" if m.group(1).lower() == "f" else "male"
    m = re.search(r"\b(?:i'?m|i am)\s+(?:a\s+)?(male|man|guy|female|woman)\b", text, re.I)
    if m:
        return "female" if m.group(1).lower() in ("female", "woman") else "male"
    return "unknown"
