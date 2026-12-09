"""Versioned prompt registry: one live version for the whole organization, an append-only
history of every change, and a promotion gate (regression pass + clinician sign-off)."""
from __future__ import annotations

import datetime as dt
import difflib
import json
from pathlib import Path
from typing import Any

import yaml

from .config import ROOT

PROMPTS = ROOT / "prompts"
REGISTRY = PROMPTS / "registry.yaml"
HISTORY = PROMPTS / "history.jsonl"


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Registry:
    def __init__(self, root: Path = PROMPTS):
        self.root = root
        self.path = root / "registry.yaml"
        self.history_path = root / "history.jsonl"
        self.data = yaml.safe_load(self.path.read_text())

    # -- reading --------------------------------------------------------------------------
    @property
    def live(self) -> str:
        return self.data["live"]

    def versions(self) -> list[dict[str, Any]]:
        return self.data["versions"]

    def get(self, vid: str) -> dict[str, Any]:
        for v in self.versions():
            if v["id"] == vid:
                return v
        raise KeyError(vid)

    def text(self, vid: str | None = None) -> str:
        return (self.root / self.get(vid or self.live)["file"]).read_text()

    def history(self) -> list[dict[str, Any]]:
        if not self.history_path.exists():
            return []
        return [json.loads(l) for l in self.history_path.read_text().splitlines() if l.strip()]

    def diff(self, a: str, b_text: str) -> str:
        return "".join(difflib.unified_diff(self.text(a).splitlines(True), b_text.splitlines(True), a, "candidate"))

    # -- writing ----------------------------------------------------------------------------
    def _log(self, **entry: Any) -> None:
        entry = {"ts": _now(), **entry}
        with self.history_path.open("a") as f:
            f.write(json.dumps(entry) + "\n")

    def _save(self) -> None:
        self.path.write_text(yaml.safe_dump(self.data, sort_keys=False, allow_unicode=True))

    def save_candidate(self, text: str, author: str, reason: str, parent: str | None = None,
                       eval_run: dict[str, Any] | None = None, config_overrides: dict[str, str] | None = None) -> str:
        parent = parent or self.live
        n = 1 + max(int(v["id"].split("-v")[-1]) for v in self.versions())
        vid = f"triage-v{n}"
        (self.root / f"{vid}.md").write_text(text)
        entry = {"id": vid, "file": f"{vid}.md", "status": "candidate", "parent": parent, "author": author,
                 "created": _now()[:10], "approved_by": None, "note": reason}
        if config_overrides:
            cdir = self.root / f"{vid}-config"
            cdir.mkdir(exist_ok=True)
            for k, t in config_overrides.items():
                (cdir / f"{k}.yaml").write_text(t)
            entry["config_overrides"] = sorted(config_overrides)
        self.data["versions"].append(entry)
        self._save()
        diff = "".join(difflib.unified_diff(self.text(parent).splitlines(True), text.splitlines(True), parent, vid))
        self._log(actor=author, action="create_candidate", version=vid, parent=parent, reason=reason,
                  diff_lines=sum(1 for l in diff.splitlines() if l[:1] in "+-" and l[:3] not in ("+++", "---")),
                  eval_run=eval_run, config_overrides=entry.get("config_overrides"))
        return vid

    def approve_and_promote(self, vid: str, approver: str, gate_result: dict[str, Any], reason: str) -> None:
        """Promotion needs a passing regression gate on the full dev + pressure + regression suite."""
        if not gate_result.get("passed"):
            raise ValueError(f"{vid} did not pass the safety gate: {gate_result.get('failures')}")
        if not approver.strip():
            raise ValueError("A clinician approver is required")
        old = self.live
        for v in self.versions():
            if v["id"] == old:
                v["status"] = "retired"
            if v["id"] == vid:
                v["status"], v["approved_by"] = "live", approver
        self.data["live"] = vid
        self._save()
        self._log(actor=approver, action="approve_and_promote", version=vid, previous=old, reason=reason, eval_run=gate_result)

    def rollback(self, vid: str, actor: str, reason: str) -> None:
        v = self.get(vid)
        if not v.get("approved_by") and vid != "triage-v1":
            raise ValueError("Can only roll back to a previously approved version")
        old = self.live
        for x in self.versions():
            if x["id"] == old:
                x["status"] = "retired"
        v["status"] = "live"
        self.data["live"] = vid
        self._save()
        self._log(actor=actor, action="rollback", version=vid, previous=old, reason=reason)
