"""Keep secrets out of LLM prompts.

Every text sent to the model (source code for a fix, code snippets and the
user's own messages in the chat) goes through `redact` first. A secret is
replaced by a placeholder such as REDACTED_SECRET_1; `restore` puts the
original back into the model's answer, so a patch that touches those lines
still applies to the real file. The secret itself never leaves the server.

What counts as a secret: cloud access keys, private keys, tokens of common
services, JWTs, credentials in URLs and connection strings, and values
assigned to names such as password, secret, token or api_key.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

PLACEHOLDER = "REDACTED_SECRET_{n}"

# (kind, pattern, group holding the secret: 0 = whole match)
_PATTERNS: list[tuple[str, re.Pattern, int]] = [
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"), 0),
    ("AWS access key id", re.compile(r"\b(?:AKIA|ASIA|AGPA|AIDA|AROA|ANPA|ANVA|AIPA)[0-9A-Z]{16}\b"), 0),
    ("GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})\b"), 0),
    ("Slack token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}\b"), 0),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"), 0),
    ("OpenAI-style key", re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}\b"), 0),
    ("Stripe key", re.compile(r"\b[rs]k_(?:live|test)_[A-Za-z0-9]{16,}\b"), 0),
    ("JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"), 0),
    ("Azure key in connection string",
     re.compile(r"(?i)\b(?:AccountKey|SharedAccessKey|SharedAccessSignature|Password|Pwd)=([^;\"'\s]{6,})"), 1),
    ("credentials in URL", re.compile(r"\b[a-z][a-z0-9+.-]*://[^/\s:@\"']+:([^@\s\"'/]{3,})@"), 1),
    ("AWS secret access key",
     re.compile(r"(?i)aws_?secret_?(?:access_?)?key\W{0,4}[\"']([A-Za-z0-9/+=]{40})[\"']"), 1),
    ("secret value", re.compile(
        r"(?i)\b[\w.-]*(?:password|passwd|pwd|secret|token|api_?key|apikey|access_?key|private_?key|client_?secret|"
        r"auth|credential)[\w.-]*[\"']?\s*(?::|=|=>|:=)\s*[\"']([^\"'\s]{8,})[\"']"), 1),
]
# Values that are clearly not secrets (environment lookups, placeholders, references).
_SAFE_VALUE = re.compile(r"(?i)^(?:\$\{|\$\(|\{\{|os\.environ|process\.env|env\(|<.*>$|x{4,}|\*{4,}|changeme$|example|"
                         r"your[_-]|dummy|test[_-]?(?:key|secret|token)|placeholder|REDACTED_SECRET_\d+$)")


@dataclass
class Redaction:
    text: str
    secrets: dict[str, str] = field(default_factory=dict)  # placeholder -> original
    kinds: dict[str, str] = field(default_factory=dict)    # placeholder -> kind

    @property
    def count(self) -> int:
        return len(self.secrets)

    def summary(self) -> list[str]:
        """What was removed, without the values (for the audit trail and the user)."""
        return sorted(set(self.kinds.values()))


def redact(text: str, into: Redaction | None = None) -> Redaction:
    """Replace secrets in `text`. Pass `into` to share placeholders across several texts of one request."""
    out = into or Redaction("")
    known = {v: k for k, v in out.secrets.items()}

    def placeholder(value: str, kind: str) -> str:
        if value in known:
            return known[value]
        ph = PLACEHOLDER.format(n=len(out.secrets) + 1)
        out.secrets[ph], out.kinds[ph], known[value] = value, kind, ph
        return ph

    for kind, pattern, group in _PATTERNS:
        def sub(m: re.Match, kind=kind, group=group) -> str:
            value = m.group(group)
            if not value or _SAFE_VALUE.search(value):
                return m.group(0)
            ph = placeholder(value, kind)
            if group == 0:
                return ph
            start, end = m.start(group) - m.start(0), m.end(group) - m.start(0)
            whole = m.group(0)
            return whole[:start] + ph + whole[end:]
        text = pattern.sub(sub, text)
    out.text = text
    return out


def restore(text: str, redaction: Redaction) -> str:
    """Put the original secrets back into a model answer (so patches apply to the real file)."""
    for ph in sorted(redaction.secrets, key=lambda p: -int(p.rsplit("_", 1)[1])):  # _10 before _1
        text = text.replace(ph, redaction.secrets[ph])
    return text


# Shown on the website and given to the chatbot: what is and is not sent to the LLM.
LLM_DATA_POLICY = {
    "sent": [
        "Fix: the full text of each file that has findings (so a client can be moved out of a function), the findings "
        "in it (rule, line, message), the fix guidance for those rules and worked examples. Secrets are replaced by "
        "placeholders first.",
        "Chat: the list of findings (file, line, rule, message), your messages, and when the agent needs them: the "
        "explanation of a finding with a few lines of code around it, or the diff of a generated fix. Secrets are "
        "replaced, in your messages too. Whole files are not sent in the chat.",
    ],
    "not_sent": [
        "Files without findings, waived findings, the waiver file and the configuration file.",
        "API keys, tokens, passwords, private keys and connection-string secrets found in the code (replaced by "
        "REDACTED_SECRET_n placeholders).",
        "The server's own keys (LLM key, GITHUB_TOKEN): they stay in the server's environment and are never put in "
        "a prompt or returned by the API.",
        "Your name, e-mail or GitHub account.",
    ],
    "where": "To the LLM provider set in .cloudcostguard.yml (llm.provider, llm.model). Nothing else leaves the server "
             "except GitHub API calls you start (scan by link, commit and pull request).",
    "kept": "Scan sessions stay in your browser. The server keeps fix results and the audit trail in its data folder "
            "(no secrets, no LLM keys).",
}
