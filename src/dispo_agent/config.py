"""Loads the clinician-owned config files. Each file carries a version that is stamped on every decision."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = ROOT / "config"

FILES = {
    "red_flags": "red_flags.yaml",
    "vitals": "vital_thresholds.yaml",
    "si": "si_screen.yaml",
    "refills": "high_risk_refills.yaml",
    "immuno": "immunosuppression.yaml",
    "unknowns": "critical_unknowns.yaml",
    "followups": "follow_up_questions.yaml",
    "models": "models.yaml",
    "resolving": "resolving_red_flags.yaml",
    "head_injury": "head_injury.yaml",
}


@dataclass
class Config:
    data: dict[str, dict[str, Any]]

    def __getitem__(self, k: str) -> dict[str, Any]:
        return self.data[k]

    def versions(self) -> dict[str, str]:
        return {k: str(v.get("version", "?")) for k, v in self.data.items()}

    def with_override(self, key: str, yaml_text: str) -> "Config":
        """A copy with one file replaced by edited YAML (used by the playground; never written to disk)."""
        d = dict(self.data)
        d[key] = yaml.safe_load(yaml_text)
        return Config(d)


def load_config(config_dir: Path = CONFIG_DIR) -> Config:
    return Config({k: yaml.safe_load((config_dir / f).read_text()) for k, f in FILES.items()})


def raw_text(key: str, config_dir: Path = CONFIG_DIR) -> str:
    return (config_dir / FILES[key]).read_text()
