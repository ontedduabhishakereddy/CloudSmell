from __future__ import annotations

from dataclasses import asdict, dataclass

SEVERITY_ERROR = "error"
SEVERITY_WARNING = "warning"


@dataclass(frozen=True, order=True)
class Finding:
    file: str
    line: int
    rule_id: str
    message: str
    severity: str

    def to_dict(self) -> dict:
        d = asdict(self)
        return {k: d[k] for k in ("rule_id", "file", "line", "message", "severity")}
