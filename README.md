# Counsel Dispo Agent

A lightweight AI system that reads an incoming asynchronous patient message and decides how it should be routed: its **disposition**. Built for the Counsel Health *Physician AI Engineer* take-home.

**All data here is synthetic.** No real patient data is used, uploaded or referenced anywhere.

## In one minute

- **The existing labels are unsafe as ground truth.** A physician re-adjudicated all 50 messages. The existing workflow sent 4 time-critical emergencies (subarachnoid hemorrhage, cauda equina, TIA, GI bleed) to the async queue and under-triaged 11 messages in all. → [docs/current-state.md](docs/current-state.md)
- **The agent:** a model reads the message and extracts clinical facts with quotes, then picks a disposition. Deterministic, escalate-only layers sit around it (self-harm screen, red-flag registry, vital-sign thresholds, critical unknowns), and safety policy in code takes the most acute answer. Unknown or low-confidence cases go to a clinician. → [docs/design.md](docs/design.md)
- **The result:** on the locked held-out set, scored once: **0 emergency misses, 0 self-harm misses, every original under-triage fixed, 86% exact agreement** (existing workflow: 76%, with 2 emergencies missed). Haiku costs about $0.0007 a message. → [docs/evaluation.md](docs/evaluation.md)

## Dispositions

| Disposition | Meaning |
|---|---|
| `EMERGENCY` | Call 911 or go to the ED now. The patient gets the instruction in seconds. |
| `SAME_DAY` | A clinician or in-person evaluation today. |
| `ASYNC_PHYSICIAN` | A clinician decision, order or prescription within async care. |
| `SELF_CARE` | Guidance only, with return precautions. |

`EMERGENCY` and `SAME_DAY` split the brief's `URGENT_ESCALATION`, because they trigger different actions. Self-harm is flagged on top of any disposition and shows crisis resources (988, 911). Why: [docs/design.md](docs/design.md#disposition-design).

## How this answers the brief

| The brief asks | Where |
|---|---|
| Understand the current state: what works, what doesn't | [docs/current-state.md](docs/current-state.md) |
| Frame the problem, scope a V0, tradeoffs | [docs/design.md](docs/design.md): goal, approach and tradeoffs, disposition design, scope of V0 |
| Build a working V0 | `src/dispo_agent/`, `config/`, `prompts/`, demo in `app/` |
| Evaluation: how the right answer was decided, and the score | [docs/evaluation.md](docs/evaluation.md), [`eval/reference_labels.csv`](eval/reference_labels.csv), [per-case results](eval/results/2026-12-09_haiku_triage-v1.md) |
| Testing: unit tests, safety gates, eval sets, CI | [docs/testing.md](docs/testing.md) |
| Live demo | `streamlit run app/streamlit_app.py` (below) |
| What I'd do next | [Next steps](#next-steps) |

## Run it

```bash
pip install -r requirements.txt        # Python 3.10+, pinned versions
cp .env.example .env                   # set ANTHROPIC_API_KEY; without it the agent runs a labelled offline mock
set -a; source .env; set +a

streamlit run app/streamlit_app.py     # the demo
python -m pytest                       # 102 safety-layer tests, no API calls
ruff check src app tests

PYTHONPATH=src python -m dispo_agent.evaluate --split dev --model haiku
PYTHONPATH=src python -m dispo_agent.evaluate --split pressure --model haiku
PYTHONPATH=src python -m dispo_agent.evaluate --split heldout --release   # locked set
```

The model is pluggable ([`config/models.yaml`](config/models.yaml)): Claude Haiku 5.5 is the default, with Sonnet 5.5 and Opus 5.5 selectable in the app and with `--model`. Without an API key every result is marked MOCK: the mock tests the wiring, not accuracy.

### The demo

- **Triage.** A patient chat. Type a message, or switch to *Test patients* to pick a dev or pressure-set case (the held-out set is never offered). Each reply shows the disposition, the facts the model extracted (with the patient's words behind each), the rules that fired and why. Follow-up questions offer tap-to-answer buttons, and answers re-run triage.
- **Playground.** Edit the prompt and a working copy of the config side by side, run one message or a dev/pressure subset (the held-out set is blocked), compare against the live version, and save a versioned candidate.
- **Versions & history.** The prompt registry and its append-only change log.
- **Evaluation.** Per-case results against the physician reference, with the existing workflow as a baseline.

## Repo layout

```
data/             The provided synthetic dataset (50 messages)
docs/             Current-state audit, design, evaluation, testing
src/dispo_agent/  Pipeline, rule layer, model client, follow-ups, evaluation harness
config/           Clinician-owned, versioned rules and thresholds, each value with its source
prompts/          Versioned prompts, the live-version registry and the change log
eval/             Physician reference labels, splits, pressure set, results
app/              Streamlit demo
tests/            Safety-layer tests
.github/          CI: lint, tests, and the real-model safety gate
```

## Configuration status

Every clinical value in `config/` cites its source, in the order FDA label, CDC/ACIP and FDA safety communications, US society guidelines, then Cochrane, RCTs and UpToDate. Each file carries a version, and every decision records the versions it ran under.

- **Approved by the reviewing physician:** the red-flag registry, vital thresholds, self-harm screen, critical unknowns, follow-up questions, immunosuppression, high-risk refills, resolving red flags, the reference labels and the pressure set.
- **Draft, not wired into V0 routing:** location and licensure (`jurisdiction_rules.yaml`, owned by compliance) and the post-response safety net (`safety_net_criteria.yaml`).

## Testing and CI

Three levels, detailed in [docs/testing.md](docs/testing.md): 102 offline safety-layer tests, a real-model safety gate on the dev and pressure sets, and a once-per-cycle held-out release run.


Every push and pull request runs lint and the tests. When the repository has an `ANTHROPIC_API_KEY` secret, a second job runs the real model on the dev and pressure sets and fails the build on any emergency miss, self-harm miss or unfixed original under-triage. Candidate prompts are scored alongside but never gate. The held-out set runs only from a manual dispatch with `release` checked.

## Next steps

1. **Second clinician** on the reference labels, blinded, with inter-rater agreement.
2. **Run-to-run stability:** five runs per case, zero emergency misses across all of them.
3. **Structured intake and chart context** (medications, problem list) as risk modifiers, which close the known gaps: pregnancy and postpartum status, immunosuppression, anticoagulation.
4. **Shadow mode** on live messages against clinician dispositions, then assist mode, before any automation.
5. **Priority within the async queue**, so a possible TB case doesn't sit behind an acne consult.
6. **Sepsis criteria**, defined with the clinical committee.

Known limitations are listed in [docs/design.md](docs/design.md#known-limitations).
