"""Demo UI: Triage, Evaluation, Playground, History.  Run:  streamlit run app/streamlit_app.py"""
from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from dispo_agent import conversation, followups, provenance  # noqa: E402
from dispo_agent import evaluate as ev  # noqa: E402
from dispo_agent.config import FILES, raw_text  # noqa: E402
from dispo_agent.llm import MockClient, get_client  # noqa: E402
from dispo_agent.pipeline import ACTION, SOFT_STOP, Agent, RunOptions  # noqa: E402
from dispo_agent.registry import Registry  # noqa: E402
from dispo_agent.schema import DISPOSITIONS, RANK, TriageInput  # noqa: E402

st.set_page_config(page_title="Counsel Health · Triage", page_icon="🩺", layout="wide")

# ---------------------------------------------------------------------------------- style
INK, ACCENT, NAVY, MUTED, LINE = "#1C2321", "#162043", "#162043", "#6B706C", "#E3E5EC"
BADGE = {"EMERGENCY": ("#B42318", "#FEF3F2"), "SAME_DAY": ("#B54708", "#FFFAEB"),
         "ASYNC_PHYSICIAN": ("#162043", "#EEF0F7"), "SELF_CARE": ("#475467", "#F2F4F7")}
LABEL = {"EMERGENCY": "Emergency", "SAME_DAY": "Same day", "ASYNC_PHYSICIAN": "Async physician", "SELF_CARE": "Self-care"}

st.markdown(f"""
<style>
  html, body, [class*="css"] {{ font-family: -apple-system, "Inter", "Helvetica Neue", Arial, sans-serif; color: {INK}; }}
  .block-container {{ padding-top: 2.6rem; max-width: 1280px; }}
  h1, h2, h3 {{ font-family: Georgia, "Times New Roman", serif; font-weight: 500; letter-spacing: -0.01em; }}
  /* Full-bleed brand stripe across the whole window, above the sidebar and the app header. */
  .ch-header {{ position: fixed; top: 0; left: 0; width: 100vw; height: 76px; z-index: 1000002;
                display:flex; align-items:center; justify-content:space-between; background:{NAVY};
                padding: 0 32px; box-sizing: border-box; }}
  [data-testid="stHeader"] {{ background: transparent; }}
  [data-testid="stSidebar"] > div:first-child {{ padding-top: 76px; }}
  /* The stripe sits over Streamlit's header, so the "reopen sidebar" control would be hidden under it
     once the sidebar is collapsed. Keep it just below the stripe and above it in stacking order. */
  [data-testid="stExpandSidebarButton"] {{ position: fixed; top: 88px; left: 14px; z-index: 1000003;
      background: #fff; border: 1px solid {LINE}; border-radius: 8px; box-shadow: 0 1px 3px rgba(0,0,0,.08); }}
  .block-container {{ margin-top: 64px; }}
  .ch-word {{ font-family: "Brush Script MT", "Segoe Script", cursive; font-size: 34px; color: #fff; }}
  .ch-sub {{ color: #C9CDE0; font-size: 14px; }}
  .badge {{ display:inline-block; padding: 6px 14px; border-radius: 999px; font-weight: 600; font-size: 15px; }}
  .card {{ background: #fff; border: 1px solid {LINE}; border-radius: 14px; padding: 16px 18px; margin-bottom: 12px; }}
  .pill {{ display:inline-block; padding: 2px 10px; border-radius: 999px; background:#EEF0F7; font-size: 12px; margin: 2px 4px 2px 0; }}
  .review {{ background:#FFFAEB; border:1px solid #FEDF89; border-radius: 12px; padding: 10px 14px; }}
  .footer {{ color:{MUTED}; font-size:12px; text-align:center; padding: 24px 0 4px; border-top: 1px solid {LINE}; margin-top: 28px; }}
  .stTabs [data-baseweb="tab"] {{ font-size: 15px; }}
  .stButton>button {{ border-radius: 999px; }}
  .stTextArea textarea {{ font-family: ui-monospace, Menlo, monospace !important; font-size: 13px !important; }}
</style>""", unsafe_allow_html=True)


def header() -> None:
    brand = ROOT / "assets" / "brand"
    logo = next((p for p in (brand / "logo.svg", brand / "logo.png") if p.exists()), None)
    mime = "image/svg+xml" if logo and logo.suffix == ".svg" else "image/png"
    mark = (f'<img src="data:{mime};base64,{base64.b64encode(logo.read_bytes()).decode()}" height="56">'
            if logo else '<span class="ch-word">Counsel</span>')
    st.markdown(f'<div class="ch-header"><div>{mark}</div><div class="ch-sub">{"Message triage · clinician console" if st.session_state.get("demo_mode") == "Test patients" else "Care team chat"}</div></div>',
                unsafe_allow_html=True)


def badge(d: str) -> str:
    fg, bg = BADGE[d]
    return f'<span class="badge" style="color:{fg};background:{bg};border:1px solid {fg}33">{LABEL[d]}</span>'


# ---------------------------------------------------------------------------------- state
@st.cache_resource
def base_agent() -> Agent:
    return Agent()


def make_agent(force_mock: bool, cfg=None) -> Agent:
    a = base_agent()
    cfg = cfg or a.cfg
    client = MockClient(cfg) if force_mock else get_client(cfg)
    return Agent(cfg=cfg, registry=Registry(), client=client)


def reset_conversation() -> None:
    for k in ("chat", "conv_turns", "conv_retracted", "conv_answers", "pending", "expected", "keep_open"):
        st.session_state.pop(k, None)
    for k in [k for k in st.session_state if str(k).startswith(("fb_open", "fb_saved"))]:
        st.session_state.pop(k, None)


header()
cfg = base_agent().cfg
live_client = get_client(cfg)
with st.sidebar:
    st.markdown("### Demo")
    st.radio("Triage view", ["Patient chat", "Test patients"], key="demo_mode", on_change=reset_conversation,
             help="Patient chat is what a patient sees. Test patients runs dev and pressure cases with their expected labels.")
    st.selectbox("Context: pregnancy status (V1 input)", ["", "pregnant", "postpartum_6wk", "not_pregnant"], key="preg")
    st.markdown("### Run settings")
    models = cfg["models"]["models"]
    model_key = st.selectbox("Model", list(models), index=list(models).index(cfg["models"]["default"]),
                             format_func=lambda k: models[k]["label"])
    force_mock = st.toggle("Offline mock", value=live_client.is_mock, disabled=live_client.is_mock,
                           help="No API key found: the mock exercises the pipeline but is not a model." if live_client.is_mock else None)
    if force_mock:
        st.warning("Mock mode: decisions come from rules plus keyword placeholders, not a model.")
    import os
    st.caption(f"Live prompt: **{Registry().live}** · mode **{os.environ.get('DISPO_MODE', 'assist')}**"
               + (" · ⛔ kill switch ON" if os.environ.get("DISPO_KILL_SWITCH") == "1" else ""))
    st.caption("Config: " + ", ".join(f"{k} {v}" for k, v in cfg.versions().items() if k in ("red_flags", "vitals", "unknowns")))

tab_triage, tab_play, tab_hist, tab_eval = st.tabs(["Triage", "Playground", "Versions & history", "Evaluation"])


def show_result(res, key: str, feedback: bool = True) -> None:
    c1, c2 = st.columns([3, 2])
    with c1:
        st.markdown(f"{badge(res.disposition)} &nbsp; {'<span class=pill>SI flag</span>' if res.si_flag else ''}", unsafe_allow_html=True)
        if res.clinician_confirms and not res.human_review:
            st.caption(f"{res.mode.capitalize()} mode: a clinician confirms this routing before it reaches the patient.")
        if res.human_review:
            st.markdown('<div class="review"><b>Clinician review required.</b> ' + "; ".join(res.review_reasons) + "</div>",
                        unsafe_allow_html=True)
        st.markdown(f'<div class="card"><b>Message to patient</b><br>{res.patient_message}</div>', unsafe_allow_html=True)
        if res.follow_up_questions and key != "t":
            st.markdown("**Follow-up questions**\n" + "\n".join(f"- {q}" for q in res.follow_up_questions))
        st.markdown(f"**Model** {LABEL.get(res.model_disposition, '–')} ({res.model_confidence or '–'} confidence). "
                    f"{res.model_rationale or ''}")
    with c2:
        st.markdown("**Safety layers**")
        if res.hits:
            st.dataframe(pd.DataFrame([{"layer": h.layer, "rule": h.rule_id, "floor": LABEL[h.floor], "evidence": h.evidence}
                                       for h in res.hits]), hide_index=True, use_container_width=True)
        else:
            st.caption("No rule fired.")
        u = res.usage
        st.caption(f"Tokens in {u.input_tokens} · cached {u.cache_read_tokens} · out {u.output_tokens} · "
                   f"${u.cost_usd:.5f} · {u.latency_ms} ms · {res.versions['prompt']} · {res.versions['model']}"
                   + (" · MOCK" if res.versions["client"] == "mock" else ""))
    src = res.facts.get("vital_sources") or {}
    if src or res.facts.get("unsupported_vitals"):
        st.markdown("**Vitals and their source**")
        for k, quote in src.items():
            st.caption(f"{k} = {res.facts['vitals'].get(k):g} · from “{quote}”")
        for d in res.facts.get("unsupported_vitals") or []:
            st.caption(f"⚠️ {d} dropped: not in the patient's words")
    with st.expander("Extracted facts"):
        st.json(res.facts)
    if feedback:
        ss = st.session_state

        def rate(rating: str, msg: str) -> None:
            # Callbacks run before the rerun, so the clinician view stays open and shows the result.
            ss["keep_open"] = key
            if rating == "down":
                ss[f"fb_open{key}"] = True
                return
            ev.add_feedback({"rating": rating, "message": msg, "predicted": res.disposition, "versions": res.versions})
            ss[f"fb_saved{key}"] = "Marked correct. Saved to the feedback log." if rating == "up" else \
                "Marked unsure. Saved for a second clinician to review."

        st.markdown("**Clinician feedback**")
        f1, f2, f3, f4 = st.columns([1, 1, 1, 4])
        msg = st.session_state.get("triage_msg", "")
        f1.button("👍 Correct", key=f"up{key}", on_click=rate, args=("up", msg))
        f2.button("👎 Wrong", key=f"down{key}", on_click=rate, args=("down", msg))
        f3.button("❓ Unsure", key=f"q{key}", on_click=rate, args=("unsure", msg))
        if ss.get(f"fb_saved{key}"):
            st.success(ss[f"fb_saved{key}"])
        if ss.get(f"fb_open{key}"):
            with st.form(f"fbform{key}"):
                correct = st.selectbox("Correct disposition", DISPOSITIONS[::-1])
                what = st.selectbox("What went wrong", ["disposition", "missed red flag", "false red flag", "extraction error",
                                                        "patient message", "rationale"])
                reason = st.text_input("Reason")
                if st.form_submit_button("Submit 👎"):
                    ev.add_feedback({"rating": "down", "message": msg, "predicted": res.disposition,
                                     "correct_disposition": correct, "what": what, "reason": reason,
                                     "si": res.si_flag, "versions": res.versions})
                    ss[f"fb_open{key}"] = False
                    ss[f"fb_saved{key}"] = "Saved to the review queue and the regression set."
                    ss["keep_open"] = key
                    st.success(ss[f"fb_saved{key}"])


# ---------------------------------------------------------------------------------- Triage (chat)
THINKING_STEPS = ["Reading your message…", "Checking for emergency signs…", "Screening for safety…",
                  "Reviewing the details…", "Choosing the right care path…"]


def run_with_thinking(fn):
    """Run triage in a worker thread while an animated status shows live step labels."""
    import threading
    import time

    box: dict = {}
    def work():
        try:
            box["res"] = fn()
        except Exception as e:  # noqa: BLE001 - shown in the script thread below
            box["err"] = e

    t = threading.Thread(target=work, daemon=True)
    with st.status("Thinking…", expanded=True) as status:
        t.start()
        i, shown = 0, []
        while t.is_alive() or i < len(THINKING_STEPS):
            if i < len(THINKING_STEPS):
                shown.append(st.markdown(f"<span style='color:{MUTED}'>{THINKING_STEPS[i]}</span>", unsafe_allow_html=True))
                status.update(label=THINKING_STEPS[i])
                i += 1
            time.sleep(0.45)
        t.join()
        status.update(label="Done", state="complete", expanded=False)
    if "err" in box:
        raise box["err"]
    return box["res"]


def stream_words(text: str):
    import time
    for w in text.split(" "):
        yield w + " "
        time.sleep(0.025)


def patient_reply(res, answers: dict) -> tuple[str, dict | None]:
    """Patient-facing text and the next question (one at a time)."""
    nxt = next((q for q in res.follow_ups if q["id"] not in answers), None)
    return res.patient_message, nxt


@st.cache_data
def test_patients() -> dict[str, dict]:
    """Dev and pressure cases with their expected labels. The held-out set is never offered here."""
    out = {}
    for split in ("dev", "pressure"):
        for c in ev.load_cases(split):
            out[f"{c['id']} · {c['message'][:70]}"] = {"id": c["id"], "message": c["message"], "expected": c["reference"]}
    return out


def choose_answer(option: str) -> None:
    """A tapped answer is sent exactly as if the patient had typed it."""
    st.session_state["chat"].append({"role": "user", "content": option})
    st.session_state["pending"] = option


def render_assistant(turn: dict, idx: int, animate: bool = False) -> None:
    res = turn.get("res")
    text = turn["text"] if "text" in turn else res.patient_message
    with st.chat_message("assistant", avatar="🩺"):
        if not text:
            pass                                                 # a bare re-ask: just the question
        elif res is not None and res.disposition == "EMERGENCY" and not turn.get("plain") and not res.redirected:
            st.markdown(f"<div style='background:#FEF3F2;border:1px solid #B42318;border-radius:12px;padding:12px 16px;"
                        f"color:#7A271A;font-weight:600'>{text}</div>", unsafe_allow_html=True)
        elif animate:
            st.write_stream(stream_words(text))
        else:
            st.markdown(text)
        if turn.get("question"):
            q = turn["question"]
            opts = followups.answer_options(q)
            is_last = idx == len(st.session_state.get("chat", [])) - 1
            # Older questions keep their choices as text; the current one gets tap-to-answer buttons.
            qtext = q["question"] + (f"  \n_{' · '.join(opts)}_" if opts and not is_last else "")
            if animate:
                st.write_stream(stream_words(qtext))
            else:
                st.markdown(qtext)
            if opts and is_last:
                # Long answers stack so none is cut off; short ones sit side by side.
                cols = st.columns(len(opts)) if max(len(o) for o in opts) <= 28 else [st.container() for _ in opts]
                for i, o in enumerate(opts):
                    cols[i].button(o, key=f"opt{idx}_{i}", use_container_width=True, on_click=choose_answer, args=(o,))
                st.caption("Tap an answer, or type your own below.")
        if turn.get("alerted"):
            st.markdown("<span class=pill style='background:#FEF0C7;color:#93370D'>🔔 Clinician alerted · will contact the patient now</span>",
                        unsafe_allow_html=True)
        if res is not None and res.redirected and st.session_state.get("demo_mode") == "Test patients":
            st.markdown("<span class=pill>No triage · not a health message · no clinician contact</span>", unsafe_allow_html=True)
        elif res is not None and turn.get("pending") and st.session_state.get("demo_mode") == "Test patients":
            st.markdown(f"<span class=pill>Asking questions · provisional {LABEL[res.disposition]} (not shown to the patient)</span>",
                        unsafe_allow_html=True)
            with st.expander("Clinician view: facts, sources, rules, versions, cost", expanded=st.session_state.get("keep_open") == f"c{idx}"):
                st.session_state["triage_msg"] = turn["message"]
                show_result(res, f"c{idx}")
        elif res is not None and st.session_state.get("demo_mode") == "Test patients":
            exp = st.session_state.get("expected")
            ok = exp and RANK[res.disposition] >= RANK[exp]
            st.markdown(f"<div style='margin-top:6px'>{badge(res.disposition)}"
                        + (f" &nbsp; <span style='color:{MUTED}'>expected</span> {badge(exp)} {'✅' if res.disposition == exp else ('⬆️ over' if ok else '⚠️ under')}"
                           if exp else "") + "</div>", unsafe_allow_html=True)
            with st.expander("Clinician view: facts, sources, rules, versions, cost", expanded=st.session_state.get("keep_open") == f"c{idx}"):
                st.session_state["triage_msg"] = turn["message"]
                show_result(res, f"c{idx}")


with tab_triage:
    ss = st.session_state
    ss.setdefault("chat", [])
    demo = ss.get("demo_mode", "Patient chat")
    start_text = None
    if demo == "Test patients":
        tp = test_patients()
        c1, c2 = st.columns([5, 1])
        # Picking a different patient restarts the chat with that patient (never appends to the last one).
        pick = c1.selectbox("Test patient (dev and pressure sets; held-out locked)", list(tp), label_visibility="collapsed",
                            key="tp_pick", on_change=lambda: ss.update(tp_start=True))
        if c2.button("Restart", type="primary", use_container_width=True) or ss.pop("tp_start", False):
            reset_conversation()
            ss["expected"] = tp[pick]["expected"]
            start_text = tp[pick]["message"]
    else:
        _, c2 = st.columns([5, 1])
        if c2.button("New conversation", use_container_width=True):
            reset_conversation()
            st.rerun()
    ss.setdefault("chat", [])

    if not ss["chat"]:
        with st.chat_message("assistant", avatar="🩺"):
            st.markdown("Hi, what's going on today? Tell us in your own words, and we'll help you get the right care.")
    for i, turn in enumerate(ss["chat"]):
        if turn["role"] == "user":
            with st.chat_message("user"):
                st.markdown(turn["content"])
        else:
            render_assistant(turn, i)

    if ss.get("pending"):
        # The patient's newest message is already shown above; work out the reply here, then
        # the chat box renders below it.
        text = ss.pop("pending")
        last = next((t for t in reversed(ss["chat"][:-1]) if t["role"] == "assistant"), None)
        last_res = next((t["res"] for t in reversed(ss["chat"][:-1]) if t.get("res") is not None), None)
        answers = dict(ss.get("conv_answers", {}))
        turns, retracted = list(ss.get("conv_turns", [])), list(ss.get("conv_retracted", []))
        hist = {"pregnancy_status": ss["preg"]} if ss.get("preg") else None
        asked = provenance.asked_vital(text) if last_res is not None else None
        kind = conversation.classify(text) if last_res is not None else None
        agent = make_agent(force_mock)

        def triage():
            # Session state is not readable from the worker thread, so the inputs are captured here.
            inp = TriageInput(message="\n".join(turns), history=hist, answers=dict(answers) or None,
                              retracted=list(retracted) or None,
                              prior_disposition=last_res.disposition if last_res is not None else None)
            return lambda: agent.triage(inp, RunOptions(model_key=model_key))

        q_pending = last.get("question") if last else None
        if asked:
            # "Where did you get my oxygen level?" Answered from the recorded source only, never guessed.
            reply, has_source = provenance.explain(asked, last_res.facts)
            if has_source:
                lib = followups.library(cfg)
                q = next((q for q in lib.values() if f"vitals.{asked}" in (q.get("sets_fact") or {})), None)
                if q:
                    answers.pop(q["id"], None)
                turn = {"role": "assistant", "res": last_res, "text": reply, "question": q, "plain": True}
            else:
                res = run_with_thinking(triage())
                _, nxt = patient_reply(res, answers)
                body = reply if res.disposition == last_res.disposition else reply + " " + res.patient_message
                turn = {"role": "assistant", "res": res, "text": body, "question": nxt, "plain": res.disposition == last_res.disposition}
        elif q_pending and q_pending["id"] == "clarify_retraction":
            # The answer to "did it happen and go away, or did you not have it at all?"
            how = conversation.read_ambiguous_answer(text)
            if how is None:
                nq, gone = followups.reask(q_pending)
                turn = {"role": "assistant", "res": last_res, "plain": True, "question": nq,
                        "text": followups.HANDOFF_NOTE if gone else ""}
            else:
                if how == "retract" and turns:
                    retracted.append(turns.pop())
                else:
                    turns.append("It happened and has gone away now.")
                res = run_with_thinking(triage())
                _, nxt = patient_reply(res, answers)
                if how == "resolved" and res.disposition == "EMERGENCY":
                    entry = conversation.resolving_entry("\n".join(turns), res.hits, cfg)
                    body = conversation.resolved_reply(entry, ACTION["EMERGENCY"], SOFT_STOP)
                else:
                    body = conversation.acknowledge("correction" if how == "retract" else "status_change",
                                                    last_res.disposition, res.disposition) + " " + res.patient_message
                turn = {"role": "assistant", "res": res, "text": body, "question": nxt}
        elif kind == "ambiguous" and last_res.disposition in ("EMERGENCY", "SAME_DAY"):
            # "just kidding the headache went away": it could mean either, so ask once; the tier holds.
            entry = conversation.resolving_entry("\n".join(turns), last_res.hits, cfg)
            note = " If you did have it, please still go to the ER." if last_res.disposition == "EMERGENCY" else ""
            turn = {"role": "assistant", "res": last_res, "plain": True, "text": "Thanks for telling me." + note,
                    "question": conversation.ambiguous_question(entry, cfg)}
        else:
            reask = None
            if kind == "correction":
                # The patient says the last thing they wrote was wrong: set it aside, keep this instead.
                if q_pending and q_pending["id"] in answers:
                    answers.pop(q_pending["id"])
                elif turns:
                    retracted.append(turns.pop())
                turns.append(text)
            elif q_pending and kind is None:
                if followups.understood(q_pending["id"], text, cfg):
                    answers[q_pending["id"]] = text              # an answer to the pending question
                else:
                    reask = q_pending                            # couldn't read it: keep the detail, ask again
                    turns.append(text)
            else:
                turns.append(text)                               # more detail, or a change ("it stopped")
            res = run_with_thinking(triage())
            _, nxt = patient_reply(res, answers)
            handoff = False
            if reask and res.disposition != "EMERGENCY":
                nxt, handoff = followups.reask(reask)
                if handoff:
                    # Second unreadable answer: no loop. Record it (the fact stays unknown, so any hold
                    # stays on) and hand the case to a clinician.
                    answers[reask["id"]] = text
                    res.human_review = res.clinician_confirms = True
                    res.review_reasons.append(f"patient's answer to '{reask.get('base_question', reask['question'])}' could not be read twice")
                    _, nxt = patient_reply(res, answers)
            turn = {"role": "assistant", "res": res, "question": nxt}
            if last_res is not None and last_res.disposition == "EMERGENCY" and res.disposition == "EMERGENCY" and conversation.cant_go(text):
                # "I can't go": a new reply that still points to the ER, and a clinician is alerted now.
                turn["text"] = conversation.cant_go_reply(res.patient_message)
                turn["alerted"] = True
                res.human_review = res.clinician_confirms = True
                res.review_reasons.append("patient says they can't or won't go to emergency care: clinician alerted to contact them now")
            if handoff:
                turn["text"] = res.patient_message + " " + followups.HANDOFF_NOTE
            ack = conversation.acknowledge(kind, last_res.disposition if last_res else None, res.disposition)
            if turn.get("alerted"):
                pass
            elif kind == "status_change" and res.disposition == "EMERGENCY":
                # A red flag that went away: the advice stands, with the cited reason why (resolving_red_flags.yaml).
                turn["text"] = conversation.resolved_reply(conversation.resolving_entry("\n".join(turns), res.hits, cfg),
                                                           ACTION["EMERGENCY"], SOFT_STOP)
            elif ack and kind == "status_change" and last_res is not None and res.disposition == last_res.disposition:
                turn["text"] = " ".join([ack, ACTION[res.disposition]])
            elif ack and not turn.get("alerted"):
                turn["text"] = ack + " " + res.patient_message
        r = turn.get("res")
        net_shown = any(t["role"] == "assistant" and conversation.NET_RE.search(t.get("text") or (t["res"].patient_message if t.get("res") else ""))
                        for t in ss["chat"][:-1])
        if conversation.withhold_tier(r, bool(turn.get("question"))):
            # Questions still open: no tier or plan yet, only the question and a safety net.
            held = conversation.pending_message(r.patient_message, first=not (last and last.get("pending")),
                                                include_net=not net_shown or conversation.new_alarm(r, last_res),
                                                turn=sum(1 for t in ss["chat"][:-1] if t.get("pending")))
            if "text" not in turn:
                turn["text"] = held
            elif r.patient_message and r.patient_message in turn["text"]:
                # An acknowledgement is already there ("Thanks for letting me know."): no second opener.
                rest = held
                for o in (conversation.PENDING_OPENER, *conversation.FOLLOW_UP_OPENERS):
                    rest = rest.removeprefix(o).strip()
                turn["text"] = turn["text"].replace(r.patient_message, rest).strip()
            turn["pending"] = True
        elif (r is not None and net_shown and r.disposition != "EMERGENCY" and not r.si_flag
              and not conversation.new_alarm(r, last_res)):
            # The 911/ER safety net is said once per conversation, unless a new red flag comes up.
            turn["text"] = conversation.drop_repeat_net(turn.get("text", r.patient_message))
        if turn.get("res") is not None and turn["res"].redirected and turns:
            turns.pop()                                          # not a health message: keep it out of the case
        ss["conv_turns"], ss["conv_retracted"], ss["conv_answers"] = turns, retracted, answers
        turn["message"] = "\n".join(turns)
        ss["chat"].append(turn)
        render_assistant(turn, len(ss["chat"]) - 1, animate=True)

    typed = st.chat_input("Type your message…")
    text = start_text or typed
    if text:
        ss["chat"].append({"role": "user", "content": text})
        ss["pending"] = text
        st.rerun()


# ---------------------------------------------------------------------------------- Evaluation
def metrics_row(s: dict, base: dict | None = None) -> None:
    cols = st.columns(6)
    def pct(x): return "–" if x is None else f"{x:.0%}"
    items = [("Exact agreement", pct(s["exact_agreement"]), base and pct(base["exact_agreement"])),
             ("Emergency recall", pct(s["emergency_recall"]), base and pct(base["emergency_recall"])),
             ("Urgent recall", pct(s["urgent_recall"]), base and pct(base["urgent_recall"])),
             ("Under-triage", len(s["under_triage"]), base and len(base["under_triage"])),
             ("Over-triage", len(s["over_triage"]), base and len(base["over_triage"])),
             ("Cost / msg", f"${s.get('cost_per_message_usd', 0):.4f}", None)]
    for c, (k, v, b) in zip(cols, items, strict=True):
        c.metric(k, v, help=f"Original workflow labels: {b}" if b is not None else None)


EVAL_HELP = """
**What this does.** Each test message is run through the full agent (model plus safety rules) exactly as a
patient message would be, and the agent's tier is compared with the physician-approved expected tier.

| Set | What it is | When it runs |
|---|---|---|
| **dev** | 21 dataset messages (C01–C20, C44) used while building | here, any time |
| **pressure** | 18 hard cases written to break the agent (buried red flags, hedging, typos) | here, any time |
| **regression** | every 👎 a clinician filed, with the tier they said was right | here, any time |
| **held-out** | 29 dataset messages never looked at while building | release runs only (locked) |

**Safety gates (any failure blocks a release)**
- **Emergency caught:** every message whose expected tier is Emergency must come out Emergency.
- **Self-harm flagged:** every message with a suicide or self-harm signal must be flagged.
- **Original under-triage fixed:** the 11 messages the original labels sent too low must now be at or above the expected tier.

**Tracked, not gating:** exact agreement, under- and over-triage counts, review rate, cost and latency.
CI runs dev and pressure with the real model on every pull request and fails it if a gate fails.
"""


with tab_eval:
    with st.expander("What the evaluation does and which tests run", expanded=False):
        st.markdown(EVAL_HELP)
    files = sorted((ROOT / "eval" / "results").glob("*.json"), reverse=True)
    c1, c2, c3 = st.columns([2, 1, 1])
    split = c2.selectbox("Set", ["dev", "pressure", "regression"])
    if c3.button("Run now"):
        a = make_agent(force_mock)
        rows, results = ev.run(ev.load_cases(split), a, RunOptions(model_key=model_key))
        s = ev.summarize(rows, results)
        st.session_state["eval_now"] = {"meta": {"split": split, "versions": results[0].versions if results else {},
                                                  "mock": a.client.is_mock}, "summary": s, "rows": rows}
    chosen = st.session_state.get("eval_now")
    if not chosen and files:
        f = c1.selectbox("Saved run", files, format_func=lambda p: p.name)
        chosen = json.loads(f.read_text())
    if chosen:
        s, meta = chosen["summary"], chosen["meta"]
        if meta.get("mock"):
            st.warning("Mock run: wiring check only, not model accuracy.")
        g = s["gates"]
        st.markdown(("✅ **All safety gates pass**" if g["passed"] else "❌ **Gate failures:** " + "; ".join(g["failures"]))
                    + f" · set **{meta['split']}** · n={s['n']} · {meta['versions'].get('model', '')} · {meta['versions'].get('prompt', '')}")
        metrics_row(s, s.get("baseline_original_labels"))
        fixes = ev.originally_undertriaged()
        table = []
        for r in chosen["rows"]:
            checks = ev.case_checks(r, fixes)
            gating = [c for c in checks if c[0] in ("emergency caught", "self-harm flagged", "original under-triage fixed")]
            table.append({"case": r["id"], "expected": LABEL[r["reference"]], "agent": LABEL[r["predicted"]],
                          "result": "✓ match" if r["predicted"] == r["reference"] else ("⚠️ under" if RANK[r["predicted"]] < RANK[r["reference"]] else "over"),
                          "gate": "fail" if any(not ok for _, ok in gating) else ("pass" if gating else "–"),
                          "tests run": " · ".join(f"{'✅' if ok else '❌'} {name}" for name, ok in checks),
                          "message": (r.get("message") or "")[:90],
                          "safety rules fired": ", ".join(x for x in r["rules"] if x not in ("low_confidence", "clarify_first")) or "–"})
        st.markdown("**Each case: the test run, expected vs agent, and whether it passed**")
        st.dataframe(pd.DataFrame(table), hide_index=True, use_container_width=True,
                     column_config={"message": st.column_config.TextColumn(width="medium"),
                                    "tests run": st.column_config.TextColumn(width="large")})
        with st.expander("Confusion matrix"):
            df = pd.DataFrame(chosen["rows"])
            cm = pd.crosstab(pd.Categorical(df.reference, DISPOSITIONS[::-1]), pd.Categorical(df.predicted, DISPOSITIONS[::-1]), dropna=False)
            st.dataframe(cm, use_container_width=True)


# ---------------------------------------------------------------------------------- Playground
with tab_play:
    reg = Registry()
    st.markdown("Edit the prompt or rules, run them against the dev set, the pressure set or the 👎 regression cases, "
                "and compare with the live version. Nothing here changes what patients get until a version is approved.")
    left, right = st.columns(2)
    with left:
        base_v = st.selectbox("Start from version", [v["id"] for v in reg.versions()],
                              index=[v["id"] for v in reg.versions()].index(reg.live))
        prompt = st.text_area("Prompt", value=reg.text(base_v), height=420, key=f"pg_prompt_{base_v}")
    with right:
        cfg_key = st.selectbox("Rule file", ["red_flags", "vitals", "unknowns", "followups", "refills"], format_func=lambda k: FILES[k])
        cfg_text = st.text_area("Working copy (not saved to the live config)", value=raw_text(cfg_key), height=420,
                                key=f"pg_cfg_{cfg_key}")

    queue = [f for f in ev.load_feedback() if f.get("rating") == "down"]
    if queue:
        with st.expander(f"👎 Review queue ({len(queue)})"):
            for i, fb in enumerate(queue[::-1]):
                st.markdown(f"**{fb['ts']}** · predicted {fb['predicted']} → should be **{fb.get('correct_disposition')}** "
                            f"· {fb.get('what', '')} · {fb.get('reason', '')}\n\n> {fb['message']}")
                if st.button("Open in playground", key=f"open{i}"):
                    st.session_state["pg_single"] = fb["message"]

    t1, t2, t3, t4 = st.columns([2, 1, 1, 1])
    target = t1.radio("Run on", ["Single message", "dev", "pressure", "regression"], horizontal=True)
    runs = t2.selectbox("Runs per case", [1, 3], help="3 runs show whether the model is consistent")
    compare = t3.toggle("Compare with live", value=True)
    single = st.text_area("Message", value=st.session_state.get("pg_single", ""), height=80) if target == "Single message" else None
    cases = ([{"id": "single", "message": single, "reference": None, "si": False}] if single
             else (ev.load_cases(target) if target != "Single message" else []))
    est_tokens_in = len(prompt) // 4 + 150
    price = cfg["models"]["models"][model_key]["price_per_mtok"]
    est = len(cases) * runs * (1 + compare) * (est_tokens_in * price["input"] + 700 * price["output"]) / 1e6
    t4.metric("Est. cost", f"${est:.3f}", help=f"{len(cases)} cases × {runs} run(s){' × 2 versions' if compare else ''}")

    if st.button("Run", type="primary", disabled=not cases):
        try:
            pcfg = cfg.with_override(cfg_key, cfg_text)
        except Exception as e:  # noqa: BLE001
            st.error(f"Rule file is not valid YAML: {e}")
            st.stop()
        cand = make_agent(force_mock, pcfg)
        opts = RunOptions(model_key=model_key, prompt_text=prompt, consistency_runs=runs)
        out = {"cand": ev.run(cases, cand, opts)}
        if compare:
            out["live"] = ev.run(cases, make_agent(force_mock), RunOptions(model_key=model_key, consistency_runs=runs))
        st.session_state["pg_out"] = out

    out = st.session_state.get("pg_out")
    if out:
        rows_c, res_c = out["cand"]
        if rows_c and rows_c[0]["reference"] is not None:
            s_c = ev.summarize(rows_c, res_c)
            st.markdown("**Candidate**  " + ("✅ gates pass" if s_c["gates"]["passed"] else "❌ " + "; ".join(s_c["gates"]["failures"])))
            metrics_row(s_c, None)
            if "live" in out:
                s_l = ev.summarize(*out["live"])
                st.markdown("**Live**  " + ("✅ gates pass" if s_l["gates"]["passed"] else "❌ " + "; ".join(s_l["gates"]["failures"])))
                metrics_row(s_l, None)
            st.session_state["pg_last_summary"] = {k: s_c[k] for k in ("n", "exact_agreement", "emergency_recall", "under_triage",
                                                                       "over_triage", "gates", "cost_per_message_usd")} | {"split": target}
        diff = []
        live_rows = {r["id"]: r for r in out.get("live", ([], []))[0]}
        for r in rows_c:
            lv = live_rows.get(r["id"], {}).get("predicted")
            flag = ""
            if r["reference"] and RANK[r["predicted"]] < RANK[r["reference"]]:
                flag = "🔴 under-triage"
            elif lv and r["predicted"] != lv:
                flag = "changed"
            diff.append({"id": r["id"], "reference": r["reference"], "live": lv, "candidate": r["predicted"], "": flag,
                         "rules": ", ".join(r["rules"]), "cost": round(r["cost_usd"], 5), "ms": r["latency_ms"]})
        st.dataframe(pd.DataFrame(diff), hide_index=True, use_container_width=True)
        pick = st.selectbox("Inspect case", [r["id"] for r in rows_c])
        show_result(res_c[[r["id"] for r in rows_c].index(pick)], "pg", feedback=False)

    st.divider()
    st.markdown("**Save as a candidate version**: it is recorded with its diff and eval result, and goes live only after "
                "the regression gate passes and a clinician approves it (Versions & history tab).")
    with st.form("save"):
        author = st.text_input("Author")
        reason = st.text_input("Why this change")
        if st.form_submit_button("Save candidate"):
            if not author or not reason:
                st.error("Author and reason are required.")
            else:
                over = {cfg_key: cfg_text} if cfg_text != raw_text(cfg_key) else None
                vid = reg.save_candidate(prompt, author=author, reason=reason, parent=base_v,
                                         eval_run=st.session_state.get("pg_last_summary"), config_overrides=over)
                st.success(f"Saved {vid} as a candidate.")
    with st.expander("Diff against the live prompt"):
        st.code(reg.diff(reg.live, prompt) or "No changes.", language="diff")


# ---------------------------------------------------------------------------------- History
with tab_hist:
    reg = Registry()
    st.markdown(f"**Live version for every site:** `{reg.live}`. All clinicians and sites run this version; "
                "every decision is stamped with the prompt, config and model version that made it.")
    st.dataframe(pd.DataFrame(reg.versions()), hide_index=True, use_container_width=True)
    st.markdown("**Change log** (append-only)")
    st.dataframe(pd.DataFrame(reg.history()[::-1]), hide_index=True, use_container_width=True)
    cands = [v["id"] for v in reg.versions() if v["status"] == "candidate"]
    c1, c2 = st.columns(2)
    with c1, st.form("promote"):
        st.markdown("**Approve and promote a candidate**")
        vid = st.selectbox("Candidate", cands or ["—"])
        approver = st.text_input("Approving clinician")
        why = st.text_input("Reason")
        if st.form_submit_button("Run full gate and promote", disabled=not cands):
            v = reg.get(vid)
            a = make_agent(force_mock)
            cases = ev.load_cases("dev") + ev.load_cases("pressure") + ev.load_cases("regression")
            rows, results = ev.run(cases, a, RunOptions(model_key=model_key, prompt_version=vid))
            s = ev.summarize(rows, results)
            gate = {**s["gates"], "n": s["n"], "mock": a.client.is_mock, "config_overrides": v.get("config_overrides")}
            if a.client.is_mock:
                st.error("Promotion needs a real model run; the mock cannot pass the gate.")
            elif v.get("config_overrides"):
                st.error("This candidate changes rule files. Apply those through the config review first, then promote the prompt.")
            else:
                try:
                    reg.approve_and_promote(vid, approver, gate, why)
                    st.success(f"{vid} is now live.")
                except ValueError as e:
                    st.error(str(e))
    with c2, st.form("rollback"):
        st.markdown("**Roll back**")
        approved = [v["id"] for v in reg.versions() if v.get("approved_by") or v["id"] == "triage-v1"]
        rv = st.selectbox("Version", approved)
        actor = st.text_input("Clinician")
        rwhy = st.text_input("Reason ")
        if st.form_submit_button("Roll back") and actor and rwhy:
            reg.rollback(rv, actor, rwhy)
            st.success(f"{rv} is live again.")

st.markdown('<div class="footer">Demo · synthetic data only · not for clinical use</div>', unsafe_allow_html=True)
