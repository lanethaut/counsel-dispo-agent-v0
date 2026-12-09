"""Reading a patient's follow-up message in a chat: is it a correction, or a change in status?

A correction ("I typed wrong", "I meant my back") replaces what they said before, so the earlier
text is set aside and the case is re-triaged without it. A change in status ("it stopped") is new
information: it is added, and escalate-only still applies, because a symptom that has just eased
can still need urgent care (e.g. resolved chest pain, 2021 AHA/ACC chest pain guideline).
"""
from __future__ import annotations

import re

_CORRECTION = re.compile(
    r"\b(i meant|typo|typed (it |that )?wrong|wrong (thing|answer|message|one)|my mistake|mistake|my bad|scratch that|"
    r"ignore (that|my last|what i)|that'?s not (right|true|what i meant)|not what i meant|wasn'?t (true|right|correct)|"
    r"i (didn'?t|did not) mean|i never (said|had|have)|correction)\b", re.I)
_STATUS = re.compile(r"\b(no longer|not anymore|any ?more|stopped|went away|gone( now)?|resolved|better now|eased|"
                     r"subsided|has passed|is over)\b", re.I)


_AMBIGUOUS = re.compile(r"\b(just kidding|kidding|jk|j/k|joking|nvm|never ?mind)\b", re.I)


def classify(text: str) -> str | None:
    """'correction', 'ambiguous', 'status_change' or None. A reply that could mean either "it never
    happened" or "it went away" ("just kidding the headache went away") is ambiguous: ask, don't guess."""
    t = text or ""
    if _AMBIGUOUS.search(t) or (_CORRECTION.search(t) and _STATUS.search(t)):
        return "ambiguous"
    if _CORRECTION.search(t):
        return "correction"
    if _STATUS.search(text or ""):
        return "status_change"
    return None


def acknowledge(kind: str | None, prior: str | None, final: str) -> str | None:
    """A short opening that shows the patient they were heard. No clinical claim beyond the tier."""
    if kind == "correction":
        return "Thanks for correcting that. I've updated what you told me."
    if kind == "status_change":
        if prior == final and final in ("EMERGENCY", "SAME_DAY"):
            return "Thanks for letting me know. Even when it eases, this can still be serious, so my advice stays the same."
        return "Thanks for letting me know."
    return None


def resolving_entry(text: str, hits: list, cfg) -> dict | None:
    """The resolving red flag this conversation is about: a fired rule first, else its keywords."""
    entries = cfg["resolving"]["entries"]
    fired = {h.rule_id for h in hits}
    for e in entries:
        if fired & set(e.get("rule_ids") or []):
            return e
    for e in entries:
        if re.search(e["keywords"], text or "", re.I):
            return e
    return None


def resolved_reply(entry: dict | None, action: str, soft_stop: str) -> str:
    """Status change on an emergency: acknowledge, explain why the advice stands, the action, the soft stop."""
    why = entry["explanation"] if entry else "Even when it eases, this can still be serious, so my advice stays the same."
    return " ".join(["Thanks for letting me know it's gone.", why, action, soft_stop])


def ambiguous_question(entry: dict | None, cfg) -> dict:
    label = entry["label"] if entry else "that symptom"
    r = cfg["resolving"]
    return {"id": "clarify_retraction", "question": r["ambiguous_question"].format(label=label),
            "answer": {"type": "choice", "options": list(r["ambiguous_options"])}}


def read_ambiguous_answer(text: str) -> str | None:
    """'retract' (it never happened), 'resolved' (it happened and went away), or None (ask again)."""
    t = (text or "").lower()
    if re.search(r"\b(didn'?t|did not|never|wasn'?t|no,? i didn|not at all|i didn'?t have)\b", t):
        return "retract"
    if re.search(r"\b(happened|went away|gone|it did|yes|yeah|yep|real|had it)\b", t):
        return "resolved"
    return None


PENDING_OPENER = "Thanks for telling me. I have a quick question so I can point you to the right care."
PENDING_NET = "If anything gets worse in the meantime, call 911 or go to the nearest emergency room."


NET_RE = re.compile(r"\b911\b|emergency room|\bER\b", re.I)
_ALARM_LAYERS = ("red_flag", "vital", "si_screen", "follow_up")


def new_alarm(res, prior) -> bool:
    """A red flag, vital or alarming answer that the previous reply did not have."""
    def ids(r):
        return {(h.layer, h.rule_id) for h in (getattr(r, "hits", None) or []) if h.layer in _ALARM_LAYERS
                and h.floor in ("EMERGENCY", "SAME_DAY")}
    return bool(ids(res) - ids(prior)) if res is not None else False


def drop_repeat_net(text: str) -> str:
    """Safety net once per conversation: later replies drop the conditional 911/ER
    reminder ("If you get worse… call 911"). An instruction to go now is never dropped."""
    sentences = [x.strip() for x in re.split(r"(?<=[.!?])\s+", text or "") if x.strip()]
    kept = [x for x in sentences if not (NET_RE.search(x) and re.match(r"(if|and if|in an emergency)\b", x, re.I))]
    return " ".join(kept) if kept else text


# Follow-up openers rotate so the chat doesn't repeat itself turn after turn.
FOLLOW_UP_OPENERS = (
    "Got it, thank you.",
    "Thanks, that helps.",
    "Okay, good to know.",
    "Thank you. Just a little more.",
    "That's helpful, thanks.",
)


def follow_up_opener(turn: int) -> str:
    """A short, natural acknowledgement for the n-th follow-up turn (1 = the first after the opener)."""
    return FOLLOW_UP_OPENERS[(max(turn, 1) - 1) % len(FOLLOW_UP_OPENERS)]


def pending_message(full_message: str, first: bool = True, include_net: bool = True, turn: int = 1) -> str:
    """What the patient sees while follow-up questions are still open: no tier and no
    plan yet, only an opener and the safety net. A 911 warning already in the full message (e.g. the
    'may be an emergency' note for breathlessness) is kept word for word; otherwise a default net."""
    sentences = [x.strip() for x in re.split(r"(?<=[.!?])\s+", full_message or "") if x.strip()]
    net = next((x for x in sentences if "911" in x and "before then" not in x and not x.lower().startswith(("please call 911", "call 911 or go to the nearest emergency room now"))), None)
    opener = PENDING_OPENER if first else follow_up_opener(turn)
    return " ".join([opener, net or PENDING_NET]) if include_net else opener


def withhold_tier(res, has_question: bool) -> bool:
    """Hold back the tier while questions are open, except emergencies and SI screens, which the
    patient sees at once with the ER or 988 guidance."""
    return bool(has_question and res is not None and res.disposition != "EMERGENCY"
                and not res.si_flag and not getattr(res, "redirected", False))


# "I can't go" after an emergency instruction (Lane, Dec 9): the advice doesn't change, but the reply
# must. It answers the barrier, still points to emergency care, and a clinician is alerted right away
# to connect with the patient. Harm reduction: never a hard stop.
_CANT_GO = re.compile(
    r"\b(can'?t|cannot|can not|won'?t|will not|not able to|unable to|not going to|don'?t want to|refuse to) "
    r"(\w+ ){0,2}(go|get there|make it|leave|drive|call 911|call an ambulance)\b|"
    r"\b(no|don'?t have a|without a) (ride|car|way to get there)\b|"
    r"\b(can'?t|cannot) afford\b|\bnot going\b|\bi'?m not going\b", re.I)

CANT_GO_OPENER = "I hear you. Getting there can be hard, but this still needs emergency care now."
CANT_GO_AMBULANCE = "If you don't have a ride, call 911: an ambulance can come to you."
CANT_GO_ALERT = "I've alerted a clinician on our team, who will contact you right away to help."


def cant_go(text: str) -> bool:
    """The patient says they can't or won't go to emergency care (no ride, cost, refusal)."""
    return bool(_CANT_GO.search(text or ""))


def cant_go_reply(model_message: str | None) -> str:
    """A new reply for "I can't go": the barrier answered, the ER still advised, the clinician alert said
    out loud, and any specific what-to-do-now steps from the triage kept (e.g. use the epinephrine)."""
    steps = [x.strip() for x in re.split(r"(?<=[.!?])\s+", model_message or "") if x.strip()]
    keep = [x for x in steps if not re.search(r"\b911\b|emergency room|\bER\b|reply|clinician|can'?t or won'?t", x, re.I)]
    return " ".join([CANT_GO_OPENER, CANT_GO_AMBULANCE, *keep[:2], CANT_GO_ALERT])
