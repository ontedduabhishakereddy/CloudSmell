"""Project configuration (.cloudcostguard.yml) and waivers.

.cloudcostguard.yml is looked up from the scanned path upward. Example:

    rules:
      enabled: [CS-001, CS-003, CS-004]   # omit to enable every active rule
    emulator:
      command: auto                       # auto | localstack | moto
      endpoint: null                      # URL of an emulator that is already running
    llm:                                  # used by the fixer only
      provider: anthropic                 # anthropic | openai | openrouter
      model: claude-opus-5-5
      api_key_env: ANTHROPIC_API_KEY
      base_url: null
      max_attempts: 3
    waivers:                              # waiver files, relative to this file
      - cloudcostguard-waivers.yml
    verify:                               # optional: how the agent verifies a fix locally (CLI and MCP only)
      test_command: pytest -q tests       # run before and after the fix; pytest also gets API call counts
      timeout: 600                        # seconds per run
      emulator: none                      # none (tests bring their own mocks, e.g. moto's mock_aws) | moto (a local moto server)

A waiver file documents accepted exceptions. Every waiver needs a reason:

    waivers:
      - file: legacy/report.py            # glob, relative to the config file
        rule: CS-001                      # or "*"
        line: 42                          # optional
        reason: Runs once a month over < 10 items; batching is not worth it.
"""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .models import Finding

CONFIG_NAME = ".cloudcostguard.yml"
PROVIDER_DEFAULTS = {
    "anthropic": {"model": "claude-opus-5-5", "api_key_env": "ANTHROPIC_API_KEY", "base_url": None},
    "openai": {"model": None, "api_key_env": "OPENAI_API_KEY", "base_url": None},
    # OpenRouter speaks the OpenAI chat API; models are named "vendor/model".
    "openrouter": {"model": None, "api_key_env": "OPENROUTER_API_KEY", "base_url": "https://openrouter.ai/api/v1"},
}


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Waiver:
    file: str
    rule: str
    reason: str
    line: int | None = None
    source: str = ""

    def matches(self, rel_path: str, f: Finding) -> bool:
        return (
            fnmatch.fnmatch(rel_path, self.file)
            and self.rule in ("*", f.rule_id)
            and (self.line is None or self.line == f.line)
        )


@dataclass
class LLMConfig:
    provider: str = "anthropic"
    model: str | None = "claude-opus-5-5"
    api_key_env: str = "ANTHROPIC_API_KEY"
    base_url: str | None = None
    max_attempts: int = 3


@dataclass
class VerifyConfig:
    test_command: str | None = None  # None: tests are not run, verification is re-scan only
    timeout: int = 600
    emulator: str = "none"


@dataclass
class Config:
    root: Path
    path: Path | None = None
    enabled_rules: set[str] | None = None  # None = all active rules
    emulator: str = "auto"
    endpoint: str | None = None
    llm: LLMConfig = field(default_factory=LLMConfig)
    waivers: list[Waiver] = field(default_factory=list)
    verify: VerifyConfig = field(default_factory=VerifyConfig)

    def apply(self, findings: list[Finding]) -> tuple[list[Finding], list[tuple[Finding, Waiver]]]:
        """Split findings into (kept, waived), dropping rules that are not enabled."""
        kept, waived = [], []
        for f in findings:
            if self.enabled_rules is not None and f.rule_id not in self.enabled_rules:
                continue
            rel = _relative(Path(f.file), self.root)
            w = next((w for w in self.waivers if w.matches(rel, f)), None)
            if w:
                waived.append((f, w))
            else:
                kept.append(f)
        return kept, waived


def _relative(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def find_config(start: Path) -> Path | None:
    start = start.resolve()
    for d in [start, *start.parents] if start.is_dir() else [start.parent, *start.parent.parents]:
        candidate = d / CONFIG_NAME
        if candidate.is_file():
            return candidate
    return None


WAIVERS_FILE = "cloudcostguard-waivers.yml"
CONFIG_FILE = ".cloudcostguard.yml"

_WAIVERS_HEADER = """\
# Documented exceptions to cloud smell rules. Every waiver needs a reason.
# file is a glob relative to .cloudcostguard.yml; rule is a rule ID or "*";
# line is optional (omit it to waive the rule for the whole file).
"""

# A minimal .cloudcostguard.yml that makes the CLI, pre-commit hook and CI read the waiver file.
MINIMAL_CONFIG = f"# CloudCostGuard configuration (see the CloudCostGuard README).\nwaivers:\n  - {WAIVERS_FILE}\n"


def parse_waivers(text: str, source: str = WAIVERS_FILE) -> list[Waiver]:
    """Waivers from the text of a waiver file; raises ConfigError on a malformed entry."""
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        raise ConfigError(f"{source}: not valid YAML ({e})") from None
    if not isinstance(data, dict):
        raise ConfigError(f"{source}: expected a mapping with a 'waivers' list")
    waivers = []
    for i, w in enumerate(data.get("waivers") or [], 1):
        if not isinstance(w, dict) or not w.get("file") or not w.get("rule"):
            raise ConfigError(f"{source}: waiver #{i} needs 'file' and 'rule'")
        if not str(w.get("reason") or "").strip():
            raise ConfigError(f"{source}: waiver #{i} ({w['file']}, {w['rule']}) needs a 'reason'")
        waivers.append(Waiver(
            file=str(w["file"]), rule=str(w["rule"]), reason=str(w["reason"]).strip(),
            line=int(w["line"]) if w.get("line") is not None else None,
            source=source,
        ))
    return waivers


def dump_waivers(waivers: list[Waiver]) -> str:
    """The text of a waiver file holding `waivers` (inverse of parse_waivers)."""
    items = []
    for w in waivers:
        item = {"file": w.file, "rule": w.rule}
        if w.line is not None:
            item["line"] = w.line
        item["reason"] = w.reason
        items.append(item)
    body = yaml.safe_dump({"waivers": items}, sort_keys=False, allow_unicode=True, width=100)
    return _WAIVERS_HEADER + "\n" + body


def _load_waivers(path: Path, root: Path) -> list[Waiver]:
    if not path.is_file():
        raise ConfigError(f"waiver file not found: {path}")
    return parse_waivers(path.read_text(), _relative(path, root))


def load_config(start: Path | str = ".", path: Path | str | None = None) -> Config:
    """Load the config for `start` (or the explicit `path`). Defaults if none exists."""
    cfg_path = Path(path) if path else find_config(Path(start))
    if cfg_path is None:
        start = Path(start).resolve()
        return Config(root=start if start.is_dir() else start.parent)
    if not cfg_path.is_file():
        raise ConfigError(f"config file not found: {cfg_path}")
    root = cfg_path.resolve().parent
    data = yaml.safe_load(cfg_path.read_text()) or {}

    rules = (data.get("rules") or {}).get("enabled")
    emulator = data.get("emulator") or {}
    llm_data = data.get("llm") or {}
    provider = llm_data.get("provider", "anthropic")
    if provider not in PROVIDER_DEFAULTS:
        raise ConfigError(f"{cfg_path}: llm.provider must be one of {sorted(PROVIDER_DEFAULTS)}")
    defaults = PROVIDER_DEFAULTS[provider]
    llm = LLMConfig(
        provider=provider,
        model=llm_data.get("model", defaults["model"]),
        api_key_env=llm_data.get("api_key_env", defaults["api_key_env"]),
        base_url=llm_data.get("base_url") or defaults["base_url"],
        max_attempts=int(llm_data.get("max_attempts", 3)),
    )
    waivers = []
    for w in data.get("waivers") or []:
        waivers += _load_waivers(root / w, root)

    v = data.get("verify") or {}
    if not isinstance(v, dict):
        raise ConfigError(f"{cfg_path}: verify must be a mapping")
    if v.get("emulator", "none") not in ("none", "moto"):
        raise ConfigError(f"{cfg_path}: verify.emulator must be none or moto")
    verify = VerifyConfig(test_command=(str(v["test_command"]).strip() or None) if v.get("test_command") else None,
                          timeout=int(v.get("timeout", 600)), emulator=v.get("emulator", "none"))
    return Config(
        root=root,
        path=cfg_path.resolve(),
        enabled_rules=set(rules) if rules is not None else None,
        emulator=emulator.get("command", "auto"),
        endpoint=emulator.get("endpoint"),
        llm=llm,
        waivers=waivers,
        verify=verify,
    )
