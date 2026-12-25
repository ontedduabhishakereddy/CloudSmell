"""Loads the smell catalog (smells/catalog.yaml)."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

_PACKAGED = Path(__file__).with_name("catalog.yaml")
_REPO = Path(__file__).resolve().parents[1] / "smells" / "catalog.yaml"


@dataclass(frozen=True)
class Rule:
    id: str
    name: str
    status: str
    severity: str | None
    description: str
    fix_hint: str | None


@lru_cache(maxsize=None)
def load_catalog(path: str | None = None) -> dict[str, Rule]:
    if path is None:
        path = str(_REPO if _REPO.exists() else _PACKAGED)
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    rules = {}
    for r in data["rules"]:
        rules[r["id"]] = Rule(
            id=r["id"],
            name=r["name"],
            status=r["status"],
            severity=r.get("severity"),
            description=" ".join(r["description"].split()),
            fix_hint=" ".join(r["fix_hint"].split()) if r.get("fix_hint") else None,
        )
    return rules


def explain(rule_id: str) -> dict:
    """Plain-English description and fix hint for a rule (used by MCP and the fixer)."""
    rule = load_catalog().get(rule_id.upper())
    if rule is None:
        raise KeyError(f"unknown rule: {rule_id}")
    return {
        "rule_id": rule.id,
        "name": rule.name,
        "status": rule.status,
        "severity": rule.severity,
        "description": rule.description,
        "fix_hint": rule.fix_hint,
    }
