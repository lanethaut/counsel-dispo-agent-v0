"""Follow-up questions: choose which to ask (config/follow_up_questions.yaml) and turn the
patient's answers back into facts for re-triage."""
from __future__ import annotations

import re
from typing import Any

from .config import Config
from .schema import LayerHit
from .text_facts import extract_vitals


def library(cfg: Config) -> dict[str, dict[str, Any]]:
    return {q["id"]: q for q in cfg["followups"]["questions"]}


def select(cfg: Config, final: str, hits: list[LayerHit], gaps: list[dict[str, Any]],
           answered: dict[str, str] | None = None, facts: dict[str, Any] | None = None,
           text: str = "") -> list[dict[str, Any]]:
    """Questions to send, most important first. None for EMERGENCY: the emergency instruction
    is the only thing the patient should act on."""
    if final == "EMERGENCY":
        return []
    lib, answered = library(cfg), answered or {}
    out: list[dict[str, Any]] = []

    sex = (facts or {}).get("sex", "unknown")
    preg_known = (facts or {}).get("pregnancy_status", "unknown") not in ("unknown", None)

    child = is_child(facts, text)

    def add(q: dict[str, Any]) -> None:
        if q.get("pediatric_only") and not child:
            return                                       # never ask an adult about wet diapers
        if q.get("requires_not_male"):
            if sex == "male" or preg_known:
                return                                   # never ask a man about pregnancy
            gate = next((g for g in lib.values() if g.get("gates") == q["id"]), None)
            if gate and sex != "female" and _yes_no(answered.get(gate["id"], "")) != "yes":
                q = gate                                 # sex unknown: "Do you have a uterus?" first
        if q["id"] not in answered and all(q["id"] != o["id"] for o in out):
            out.append(q)
        for companion in q.get("with", []):              # one thing per question: its pair comes next
            if companion in lib:
                add(lib[companion])

    for h in hits:
        if h.layer == "critical_unknown":
            bundle = [q for q in lib.values() if h.rule_id in (q.get("critical_unknown"), q.get("asks_with"))]
            for q in sorted(bundle, key=lambda q: q.get("order", 0)):
                add(q)
    # Sets tied to a rule or vital that holds the case at SAME_DAY (`after_rule`): danger signs
    # asked one at a time before the disposition is final. A danger answer routes to EMERGENCY.
    fired = {h.rule_id for h in hits}
    tied = [q for q in lib.values() if fired & set(q.get("after_rule") or [])]
    for q in sorted(tied, key=lambda q: q.get("order", 0)):
        add(q)
    for g in gaps:
        gid = g.get("gap_type", "other")
        if gid in lib:
            add(lib[gid])
        elif g.get("question"):
            for part in split_question(plain(g["question"], cfg)):
                yn = bool(re.match(r"(do|does|did|is|are|was|were|have|has|had|can|could|any)\b", part, re.I))
                add({"id": "other:" + part, "question": part, "answer": {"type": "yes_no" if yn else "text"},
                     "source": "model-worded (not in the library)"})
    return out[: int(cfg["followups"].get("max_questions", 3))]


_CHILD_WORDS = re.compile(r"\b(baby|babies|infant|newborn|toddler|child|children|kid|kids|son|daughter|"
                          r"my (?:\d+|one|two|three|four|five|six|seven|eight|nine|ten)[- ](?:month|week|year)[- ]old)\b", re.I)


def is_child(facts: dict[str, Any] | None, text: str = "") -> bool:
    """A pediatric patient: stated age under 18, or (age unknown) a message about a baby, child or kid."""
    age = (facts or {}).get("age_years")
    if isinstance(age, (int, float)):
        return age < 18
    return bool(_CHILD_WORDS.search(text or ""))


def plain(text: str, cfg: Config) -> str:
    """Rewrite medical jargon in a model-worded question into everyday words (plain_language)."""
    for pat, words in ((cfg["followups"].get("plain_language") or {}).get("jargon") or {}).items():
        text = re.sub(pat, words, text, flags=re.I)
    return text


def split_question(q: str) -> list[str]:
    """One thing per question. A model-worded question that bundles several ("How long
    have you had it, and is it getting worse, and do you have any vomiting…?") becomes separate
    questions, asked one at a time; yes/no ones get tap-to-answer buttons."""
    parts = [p.strip(" ,;?") for p in re.split(r",?\s+and\s+(?=(?:is|are|do|does|did|have|has|how|when|what|where|can|could|any)\b)|\?\s+", q.strip(), flags=re.I)]
    parts = [p for p in parts if len(p.split()) >= 2]
    return [p[0].upper() + p[1:] + "?" for p in parts] or [q]


def _yes_no(a: str) -> str | None:
    a = a.strip().lower()
    if re.match(r"^(y|yes|yse|yea|yeah|yep|yup|ya|sure|i do|i am|i have|correct|right)\b", a):
        return "yes"
    if re.match(r"^(n|no|nope|nah|none|not|never|i don'?t|i do not|i'?m not|i haven'?t)\b", a):
        return "no"
    return None


_STOP = {"at", "or", "to", "in", "the", "a", "an", "only", "with", "when", "of", "and", "i", "im", "my", "it", "is",
         "am", "too", "me", "just", "mostly", "usually", "get", "feel", "be", "on", "for", "even"}


def _words(s: str) -> list[str]:
    return [w for w in re.findall(r"[a-z]+", s.lower()) if w not in _STOP]


def _close(x: str, y: str) -> bool:
    """Same word allowing typos ("reast" ~ "rest") and endings ("resting" ~ "rest")."""
    from difflib import SequenceMatcher
    if x == y:
        return True
    if min(len(x), len(y)) >= 4 and (x.startswith(y[:4]) or y.startswith(x[:4])):
        return True
    return min(len(x), len(y)) >= 3 and SequenceMatcher(None, x, y).ratio() >= 0.8


def _set(facts: dict[str, Any], path: str, value: Any) -> None:
    keys = path.split(".")
    d = facts
    for k in keys[:-1]:
        d = d.setdefault(k, {})
    d[keys[-1]] = value


def apply_answers(facts: dict[str, Any], answers: dict[str, str], cfg: Config) -> list[str]:
    """Write answers with `sets_fact` into facts. Returns notes for the decision record.
    An answer that can't be parsed changes nothing, so an unknown stays unknown."""
    lib, notes = library(cfg), []
    for qid, raw in (answers or {}).items():
        q = lib.get(qid)
        if not q or not raw or not str(raw).strip():
            continue
        a, kind = str(raw), q["answer"]["type"]
        for path, rule in (q.get("sets_fact") or {}).items():
            val: Any = None
            if kind == "choice":
                val = rule.get(_choice(a, q)) if isinstance(rule, dict) else None
            elif kind == "yes_no":
                yn = _yes_no(a)
                val = rule.get(yn) if isinstance(rule, dict) and yn else None
            elif kind == "age_months":
                m = re.search(r"(\d+(?:\.\d+)?)\s*(day|week|month|year)?", a.lower())
                if m:
                    n, unit = float(m.group(1)), m.group(2) or "month"
                    val = {"day": n / 365, "week": n / 52, "month": n / 12, "year": n}[unit]
            elif kind == "number":
                val = number_answer(a, q)
            elif kind == "age_years":
                val = age_answer(a)
            elif kind == "temperature":
                t = extract_vitals("temp " + a)["temp_f"]
                val = t
            elif kind == "blood_pressure":
                v = extract_vitals(a)
                if v["bp_sys"]:
                    _set(facts, "vitals.bp_sys", v["bp_sys"])
                    _set(facts, "vitals.bp_dia", v["bp_dia"])
                    notes.append(f"{qid}: BP {v['bp_sys']:.0f}/{v['bp_dia']:.0f}")
                continue
            if val is not None:
                _set(facts, path, val)
                notes.append(f"{qid}: {path} = {val}")
    return notes


def answers_block(answers: dict[str, str], cfg: Config) -> str:
    lib = library(cfg)
    lines = []
    for qid, a in (answers or {}).items():
        q = lib.get(qid, {}).get("question") or qid.removeprefix("other:")
        lines.append(f"Q: {q}\nA: {a}")
    return "<follow_up_answers>\n" + "\n".join(lines) + "\n</follow_up_answers>" if lines else ""


def _choice(a: str, q: dict[str, Any]) -> str | None:
    """Match a free-text answer to an option, tolerating typos and synonyms (`synonyms` in the
    question's config). A tie goes to the option with the more acute route (safer)."""
    a = a.strip().lower()
    opts = q["answer"].get("options", [])
    for opt in opts:
        if re.search(r"\b(not|no|never|isn'?t|am not|i'?m not)\s+(\w+\s+)?" + re.escape(opt.lower()), a):
            continue                                   # "not pregnant" is not "pregnant"
        if a == opt.lower() or (len(a) >= 4 and a in opt.lower()) or opt.lower() in a:
            return opt
    aw = _words(a)
    if not aw:
        return None
    syn = q["answer"].get("synonyms", {})
    rank = {"EMERGENCY": 3, "SAME_DAY": 2, "ASYNC_PHYSICIAN": 1}
    best, best_key = None, (0, 0)
    for opt in opts:
        ow = _words(opt) + [w for phrase in syn.get(opt, []) for w in _words(phrase)]
        hits = sum(any(_close(x, y) for y in ow) for x in aw)
        hits += sum(2 for phrase in syn.get(opt, []) if phrase.lower() in a)
        key = (hits, rank.get((q.get("routes") or {}).get(opt), 0))
        if hits and key > best_key:
            best, best_key = opt, key
    return best


_AGE = re.compile(r"\b\d{1,3}\s?(?:[mf]\b|yo\b|y/o\b|yrs?\b|years?\b)|\b(?:i'?m|i am|age|aged)\s+\d{1,3}\b", re.I)
_NONE = re.compile(r"\b(?:none|nope|nah|don'?t|do not|no (?:oximeter|reading|pulse ?ox\w*|device)|n/a)\b", re.I)
_READING_WORDS = re.compile(r"%|\b(?:spo2|o2|oxygen|sats?|saturation|reading|pulse ?ox\w*|oximeter|percent)\b", re.I)


def number_answer(raw: str, q: dict[str, Any]) -> float | None:
    """A number answer only when the reply reads as one: short ("92", "it says 91%") or naming the
    measurement. A long message that happens to hold a number (an age, "74F. My legs…") is not
    an answer, so the value stays unknown rather than being invented."""
    a = str(raw)
    nums = re.findall(r"\b(\d{2,3})\b", a)
    if not nums:
        return None
    short = len(a.split()) <= 6
    if (_AGE.search(a) or _NONE.search(a)) and not _READING_WORDS.search(a):
        return None
    if not (short or _READING_WORDS.search(a)):
        return None
    m = re.search(r"(\d{2,3})\s*%", a) or re.search(r"\b(\d{2,3})\b", _AGE.sub(" ", a))
    if not m:
        return None
    val = float(m.group(1))
    return val if q["answer"].get("min", 0) <= val <= q["answer"].get("max", 1e9) else None


def age_answer(raw: str) -> float | None:
    """An age in years from a short reply ("35", "I'm 70", "72 years old")."""
    a = str(raw)
    if len(a.split()) > 8:
        return None
    m = re.search(r"\b(\d{1,3})\b", a)
    return float(m.group(1)) if m and 0 < int(m.group(1)) <= 120 else None


def understood(qid: str, raw: str, cfg: Config) -> bool:
    """Whether an answer could be read. An unread answer to a library question is asked again."""
    q = library(cfg).get(qid)
    if not q or not str(raw).strip():
        return True
    kind = q["answer"]["type"]
    if kind == "choice":
        return _choice(raw, q) is not None
    if kind == "yes_no":
        return _yes_no(raw) is not None
    if kind == "age_years":
        return age_answer(raw) is not None
    if kind == "number":
        return number_answer(raw, q) is not None or (q["answer"].get("none_ok") and (bool(_NONE.search(raw)) or _yes_no(raw) == "no"))
    return True


def route_hits(answers: dict[str, str], cfg: Config) -> list[LayerHit]:
    """Floors set by the patient's answers (e.g. breathless at rest -> EMERGENCY). Escalate-only."""
    lib, hits = library(cfg), []
    for qid, raw in (answers or {}).items():
        q = lib.get(qid)
        if not q and qid.startswith("other:") and _yes_no(str(raw)) == "yes":
            term = red_flag_term(qid.removeprefix("other:"), cfg)
            if term:
                hits.append(LayerHit("follow_up", qid, "EMERGENCY", f"patient said yes to a red-flag question ({term})", str(raw)))
            continue
        if not q or not q.get("routes") or not raw:
            continue
        key = _choice(raw, q) if q["answer"]["type"] == "choice" else _yes_no(raw)
        floor = q["routes"].get(key) if key else None
        if floor:
            hits.append(LayerHit("follow_up", qid, floor, "patient answer", str(raw)))
    return hits


def route_notes(answers: dict[str, str], cfg: Config) -> list[str]:
    """Patient-facing notes attached to an answer (`route_notes`), e.g. no ultrasound yet -> where
    to go if one isn't available today."""
    lib, out = library(cfg), []
    for qid, raw in (answers or {}).items():
        q = lib.get(qid)
        if not q or not q.get("route_notes") or not raw:
            continue
        key = _choice(raw, q) if q["answer"]["type"] == "choice" else _yes_no(raw)
        note = q["route_notes"].get(key) if key else None
        if note and note not in out:
            out.append(note)
    return out


def red_flag_term(question: str, cfg: Config) -> str | None:
    """The red-flag term a model-worded question asks about, if any (red_flag_answer_terms)."""
    spec = cfg["followups"].get("red_flag_answer_terms") or {}
    if spec.get("not_if") and re.search(spec["not_if"], question, re.I):
        return None
    for t in spec.get("terms", []):
        m = re.search(t["pattern"], question, re.I)
        if m:
            return m.group(0)
    return None


def answer_options(q: dict[str, Any]) -> list[str]:
    """Preset answers the patient can tap: the question's options, Yes/No, or "I don't have one".
    Each one must read back as understood, so a tap never triggers a re-ask."""
    a = q.get("answer", {})
    if a.get("options"):
        return list(a["options"])
    if a.get("type") == "yes_no":
        return ["Yes", "No"]
    if a.get("none_ok"):
        return ["I don't have one"]
    return []


REASK_PREFIX = "Sorry, I want to be sure I understood. "
HANDOFF_NOTE = "I couldn't quite follow that answer, so a clinician will review your message and reach out to you."


def reask(q: dict[str, Any]) -> tuple[dict[str, Any] | None, bool]:
    """One re-ask, never stacked. A second unreadable answer hands the case to a clinician instead
    of looping: returns (question to ask, or None; handed_off)."""
    if q.get("reasked"):
        return None, True
    base = q.get("base_question", q["question"])
    return {**q, "question": REASK_PREFIX + base, "base_question": base, "reasked": True}, False
