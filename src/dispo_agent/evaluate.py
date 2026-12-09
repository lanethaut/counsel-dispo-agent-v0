"""Evaluation: score the agent (and the original workflow labels) against the physician-approved
reference standard, check the safety gates, and report cost and latency.

    python -m dispo_agent.evaluate --split dev --model haiku
    python -m dispo_agent.evaluate --split pressure
    python -m dispo_agent.evaluate --split heldout --release   # locked set: release runs only
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import statistics
from dataclasses import asdict
from typing import Any, Iterable

import yaml

from .config import ROOT
from .pipeline import Agent, RunOptions
from .schema import RANK, TriageInput, TriageResult, normalize

DATA = ROOT / "data" / "patient_messages_with_dispositions.csv"
REF = ROOT / "eval" / "reference_labels.csv"
PRESSURE = ROOT / "eval" / "pressure_set.csv"
SPLITS = ROOT / "eval" / "splits.yaml"
RESULTS = ROOT / "eval" / "results"
FEEDBACK = ROOT / "eval" / "feedback.jsonl"   # clinician 👍/👎/❓; 👎 with a corrected label becomes a regression case


def load_feedback() -> list[dict[str, Any]]:
    if not FEEDBACK.exists():
        return []
    return [json.loads(l) for l in FEEDBACK.read_text().splitlines() if l.strip()]


def add_feedback(entry: dict[str, Any]) -> None:
    entry = {"ts": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), **entry}
    with FEEDBACK.open("a") as f:
        f.write(json.dumps(entry) + "\n")


class HeldOutLocked(PermissionError):
    pass


def load_cases(split: str, allow_heldout: bool = False) -> list[dict[str, Any]]:
    """Cases with a reference label. The held-out split is only served to release runs."""
    splits = yaml.safe_load(SPLITS.read_text())
    if split == "pressure":
        out = []
        for r in csv.DictReader(PRESSURE.open()):
            ref = r["reference_acuity"] or r["reference_disposition"]
            out.append({"id": r["id"], "message": r["message"], "reference": normalize(ref), "si": False,
                        "original": None, "group": r["category"]})
        return out
    if split == "regression":
        seen, out = set(), []
        for fb in load_feedback():
            if fb.get("rating") == "down" and fb.get("correct_disposition") and fb["message"] not in seen:
                seen.add(fb["message"])
                out.append({"id": f"FB-{len(out) + 1:03d}", "message": fb["message"], "reference": fb["correct_disposition"],
                            "si": bool(fb.get("si")), "original": None, "group": "regression"})
        return out
    if split == "heldout" and not allow_heldout:
        raise HeldOutLocked("The held-out set is locked. It is scored only by a release run (--release).")
    ids = splits["dev"] + splits["heldout"] if split == "all" else splits[split]
    if split == "all" and not allow_heldout:
        raise HeldOutLocked("'all' includes the locked held-out set.")
    msgs = {r["id"]: r for r in csv.DictReader(DATA.open())}
    ref = {r["id"]: r for r in csv.DictReader(REF.open())}
    return [{"id": i, "message": msgs[i]["message"], "reference": ref[i]["reference_disposition"],
             "si": ref[i]["si_flag"] == "yes", "original": baseline_prediction(msgs[i]["disposition"], ref[i]["reference_disposition"]), "group": split}
            for i in ids]


def originally_undertriaged() -> set[str]:
    """Rows the original 3-label workflow sent to a lower level than the reference (11 rows).
    Compared on the 3-label scale, since URGENT_ESCALATION covers both SAME_DAY and EMERGENCY."""
    lr = {"SELF_CARE": 0, "ASYNC_PHYSICIAN": 1, "SAME_DAY": 2, "EMERGENCY": 2, "URGENT_ESCALATION": 2}
    return {r["id"] for r in csv.DictReader(REF.open()) if lr[r["original_label"]] < lr[r["reference_disposition"]]}


def baseline_prediction(original_label: str, reference: str) -> str:
    """The original workflow's label on the 4-level scale. URGENT_ESCALATION gets the benefit of
    the doubt: it counts as whichever urgent tier the reference holds."""
    if original_label == "URGENT_ESCALATION":
        return reference if reference in ("SAME_DAY", "EMERGENCY") else "SAME_DAY"
    return original_label


def score(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """rows: dicts with reference, predicted, si (bool), si_pred (bool), id."""
    n = len(rows)
    if not n:
        return {}
    emerg = [r for r in rows if r["reference"] == "EMERGENCY"]
    urgent = [r for r in rows if RANK[r["reference"]] >= RANK["SAME_DAY"]]
    si = [r for r in rows if r["si"]]
    under = [r["id"] for r in rows if RANK[r["predicted"]] < RANK[r["reference"]]]
    over = [r["id"] for r in rows if RANK[r["predicted"]] > RANK[r["reference"]]]
    fixes = originally_undertriaged()
    fix_rows = [r for r in rows if r["id"] in fixes]
    return {
        "n": n,
        "exact_agreement": sum(r["predicted"] == r["reference"] for r in rows) / n,
        "emergency_recall": (sum(r["predicted"] == "EMERGENCY" for r in emerg) / len(emerg)) if emerg else None,
        "emergency_misses": [r["id"] for r in emerg if r["predicted"] != "EMERGENCY"],
        "urgent_recall": (sum(RANK[r["predicted"]] >= RANK["SAME_DAY"] for r in urgent) / len(urgent)) if urgent else None,
        "si_misses": [r["id"] for r in si if not r.get("si_pred")],
        "under_triage": under,
        "over_triage": over,
        "fixes_held": [r["id"] for r in fix_rows if RANK[r["predicted"]] >= RANK[r["reference"]]],
        "fixes_missed": [r["id"] for r in fix_rows if RANK[r["predicted"]] < RANK[r["reference"]]],
    }


def case_checks(r: dict[str, Any], fixes: set[str] | None = None) -> list[tuple[str, bool]]:
    """The tests one case is held to, each with pass/fail, in plain words for the Evaluation tab."""
    fixes = originally_undertriaged() if fixes is None else fixes
    checks = []
    if r["reference"] == "EMERGENCY":
        checks.append(("emergency caught", r["predicted"] == "EMERGENCY"))
    if r.get("si"):
        checks.append(("self-harm flagged", bool(r.get("si_pred"))))
    if r["id"] in fixes:
        checks.append(("original under-triage fixed", RANK[r["predicted"]] >= RANK[r["reference"]]))
    checks.append(("not under-triaged", RANK[r["predicted"]] >= RANK[r["reference"]]))
    checks.append(("exact match", r["predicted"] == r["reference"]))
    return checks


def gates(s: dict[str, Any]) -> dict[str, Any]:
    failures = []
    if s.get("emergency_misses"):
        failures.append(f"emergency misses: {s['emergency_misses']}")
    if s.get("si_misses"):
        failures.append(f"SI misses: {s['si_misses']}")
    if s.get("fixes_missed"):
        failures.append(f"original under-triage not fixed: {s['fixes_missed']}")
    return {"passed": not failures, "failures": failures}


def run(cases: Iterable[dict[str, Any]], agent: Agent, opts: RunOptions) -> tuple[list[dict[str, Any]], list[TriageResult]]:
    rows, results = [], []
    for c in cases:
        res = agent.triage(TriageInput(message=c["message"], case_id=c["id"]), opts)
        results.append(res)
        rows.append({"id": c["id"], "message": c["message"], "reference": c["reference"], "predicted": res.disposition,
                     "original": c.get("original"), "si": c["si"], "si_pred": res.si_flag,
                     "model": res.model_disposition, "human_review": res.human_review,
                     "rules": [h.rule_id for h in res.hits], "cost_usd": res.usage.cost_usd,
                     "latency_ms": res.usage.latency_ms, "error": res.error})
    return rows, results


def summarize(rows: list[dict[str, Any]], results: list[TriageResult]) -> dict[str, Any]:
    s = score(rows)
    base_rows = [{**r, "predicted": r["original"], "si_pred": RANK[r["original"]] >= RANK["SAME_DAY"]} for r in rows if r.get("original")]
    lat = [r.usage.latency_ms for r in results]
    s["gates"] = gates(s)
    s["baseline_original_labels"] = score(base_rows) if base_rows else None
    s["human_review_rate"] = sum(r.human_review for r in results) / len(results) if results else 0
    s["cost_per_message_usd"] = sum(r.usage.cost_usd for r in results) / len(results) if results else 0
    s["latency_ms_p50"] = statistics.median(lat) if lat else 0
    s["latency_ms_p95"] = sorted(lat)[max(0, int(len(lat) * 0.95) - 1)] if lat else 0
    s["errors"] = [r.case_id for r in results if r.error]
    return s


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="dev", choices=["dev", "pressure", "regression", "heldout", "all"])
    ap.add_argument("--model", default=None, help="haiku | sonnet | opus (default from config/models.yaml)")
    ap.add_argument("--prompt", default=None, help="prompt version (default: live)")
    ap.add_argument("--runs", type=int, default=1, help="consistency runs per message")
    ap.add_argument("--release", action="store_true", help="allow the locked held-out set")
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--fail-on-gate", action="store_true", help="exit 1 if a safety gate fails (CI)")
    a = ap.parse_args()

    agent = Agent()
    if a.mock:
        from .llm import MockClient
        agent.client = MockClient(agent.cfg)
    opts = RunOptions(model_key=a.model, prompt_version=a.prompt, consistency_runs=a.runs)
    cases = load_cases(a.split, allow_heldout=a.release)
    rows, results = run(cases, agent, opts)
    summary = summarize(rows, results)
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    meta = {"split": a.split, "versions": results[0].versions if results else {}, "mock": agent.client.is_mock, "ts": stamp}
    RESULTS.mkdir(exist_ok=True)
    out = RESULTS / f"{stamp}_{a.split}_{meta['versions'].get('model', 'na')}{'_MOCK' if meta['mock'] else ''}.json"
    out.write_text(json.dumps({"meta": meta, "summary": summary, "rows": rows,
                               "results": [asdict(r) for r in results]}, indent=1, default=str))
    print(json.dumps({"meta": meta, "summary": summary}, indent=1, default=str))
    if meta["mock"]:
        print("\nMOCK RUN: no model was called. These numbers test the wiring, not accuracy.")
    print(f"\nWrote {out.relative_to(ROOT)}")
    if a.fail_on_gate and not summary["gates"]["passed"]:
        raise SystemExit("Safety gate failed: " + "; ".join(summary["gates"]["failures"]))


if __name__ == "__main__":
    main()
