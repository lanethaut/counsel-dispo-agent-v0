# Counsel Dispo Agent

An AI system that reads an incoming asynchronous patient message and decides where it should go: its **disposition**. I built it for the Counsel Health *Physician AI Engineer* interview.

**All data here is synthetic.** No real patient data is used, uploaded or referenced anywhere.

## What I set out to do

The goal is to safely dispo every patient with a zero-miss policy. No time-critical message should ever wait in an async queue. Routine work should land in the right place without a physician sorting it by hand. Every decision should show its reasoning, so a clinician can check it in seconds.

One principle shaped the whole build: **the LLM is not a physician.** The model reads the message and pulls out the clinical facts, quoting the patient's own words for each one. Then it suggests a disposition. Deterministic layers sit around it that can only raise acuity: a self-harm screen, a red-flag registry, vital-sign thresholds, and holds for missing facts that could change the answer. Safety policy in code takes the most acute result. When the model is unsure or something critical is unknown, a clinician sees the case the same day.

## Where to start

**1. The current state** ([docs/current-state.md](docs/current-state.md)). Before building anything, I re-read all 50 messages as a physician and wrote my own answer key. The existing workflow had sent four time-critical emergencies to the async queue (a thunderclap headache, cauda equina, a TIA and a GI bleed) and under-triaged 11 messages in all. Meanwhile it escalated stable refills. So I treat the provided labels as something to audit, not as ground truth.

**2. The design** ([docs/design.md](docs/design.md)). This covers what I think a dispo agent is really for, the options I weighed, and why I split `URGENT_ESCALATION` into `EMERGENCY` and `SAME_DAY`. It also covers what V0 includes and what I deliberately left out. V0 works from the message alone, with no intake form or chart history up front. Patients should be able to meet the care team before they disclose everything, so the agent responds to what they wrote first and gathers more only when the answer could change. Finally, it covers how this would roll out safely: shadow mode first, then assist, and automation only for low-risk routing.

**3. The evaluation** ([docs/evaluation.md](docs/evaluation.md)). This explains how I decided what the right answer is, and how I kept myself from fitting to it. I split the data before writing a prompt and locked 29 messages away. I also wrote a pressure set of hard cases meant to break the agent. On the locked set, scored once, the agent had **0 emergency misses, 0 self-harm misses and fixed every original under-triage, with 86% exact agreement** (the existing workflow: 76%, with 2 emergencies missed). It costs about $0.0007 a message on Haiku. Every miss is listed and explained, and the [per-case results](eval/results/2026-12-09_haiku_triage-v1.md) are in the repo.

**4. The testing** ([docs/testing.md](docs/testing.md)). There are 162 offline tests that hold the safety layers to their promises whatever the model says, plus a real-model safety gate in CI that fails the build on any emergency or self-harm miss. Many of the tests started as something I broke while testing the demo myself.

**5. The demo.** Run it with the steps below and try to break it.

## The four dispositions

| Disposition | What happens |
|---|---|
| `EMERGENCY` | The patient is told to call 911 or go to the ED now, within seconds. |
| `SAME_DAY` | A clinician or in-person visit today. |
| `ASYNC_PHYSICIAN` | A clinician decision, order or prescription within async care. |
| `SELF_CARE` | Guidance only, with clear return precautions. |

Self-harm is flagged on top of any disposition. The patient sees crisis resources (988, 911), and a clinician is alerted directly.

## Run it

```bash
pip install -r requirements.txt        # Python 3.10+, pinned versions
cp .env.example .env                   # add ANTHROPIC_API_KEY; without it the agent runs a labelled offline mock
set -a; source .env; set +a

streamlit run app/streamlit_app.py     # the demo
python -m pytest                       # 162 safety-layer tests, no API calls
ruff check src app tests

PYTHONPATH=src python -m dispo_agent.evaluate --split dev --model haiku
PYTHONPATH=src python -m dispo_agent.evaluate --split pressure --model haiku
PYTHONPATH=src python -m dispo_agent.evaluate --split heldout --release   # the locked set
```

Claude Haiku 5.5 is the default model. Sonnet 5.5 and Opus 5.5 can be picked in the app or with `--model` (see [`config/models.yaml`](config/models.yaml)). Without an API key every result is marked MOCK: the mock checks the wiring, not accuracy.

### In the demo

- **Triage** is a patient chat. Type anything, or switch to *Test patients* to pick a dev or pressure-set case. The held-out set is never offered there. If the agent needs more information, it asks one question at a time, with tap-to-answer buttons, and holds the disposition until it has the answers. When it does decide, you can see why: the facts it pulled out, the patient's words behind each one, and the rules that fired.
- **Playground** is where a clinician edits the prompt or rules, runs them on a case or a set, and compares the result with the live version. Saving creates a versioned candidate; nothing goes live without the safety gate and a physician's sign-off.
- **Versions & history** shows every prompt version and why it changed.
- **Evaluation** shows the per-case results against my answer key, with the existing workflow alongside.

## What's in the repo

```
data/             The provided synthetic dataset (50 messages)
docs/             Current state, design, evaluation, testing
src/dispo_agent/  The pipeline, rule layer, model client, follow-up questions, evaluation harness
config/           Clinician-owned rules and thresholds, versioned, each value with its source
prompts/          Versioned prompts, the live-version registry and the change log
eval/             My answer key, the splits, the pressure set, results
app/              The Streamlit demo
tests/            Safety-layer tests
.github/          CI: lint, tests and the real-model safety gate
```

Every clinical value in `config/` cites a source. I consulted them in order: FDA labels first, then CDC/ACIP and FDA safety communications, US society guidelines, and Cochrane, RCTs and UpToDate. I've signed off the red flags, vital thresholds, self-harm screen, critical unknowns, follow-up questions and the answer key. Location and licensure routing, and a post-response safety net, are designed but still draft, so they aren't wired into V0.

CI runs lint and the tests on every push. With an API key secret, it also runs the real model on the dev and pressure sets and fails on any emergency miss, self-harm miss or unfixed under-triage. The held-out set only runs from a manual release dispatch.

## What I'd do next

1. Get a second clinician to label the cases blind, and measure how often we agree.
2. Write a fresh held-out batch for the next testing cycle, and run it five times. Dev and pressure already hold across five runs with zero emergency misses.
3. Bring in structured intake and the chart (medications, problem list). That closes the known gaps around pregnancy, immunosuppression and anticoagulation.
4. Run in shadow mode on live messages against clinician dispositions, then assist mode, before automating anything.
5. Prioritize within the async queue, so a possible TB case doesn't sit behind an acne consult.
6. Define sepsis criteria with the clinical committee.

Known limitations are in [docs/design.md](docs/design.md#known-limitations).
