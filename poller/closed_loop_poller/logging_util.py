"""JSON-lines logging with token redaction.

Every line goes through redact() before it is written, so a token that ends
up in an exception message or in fixer output is masked in the journal, the
log file, and CloudWatch Logs.
"""

import datetime
import json
import re
import sys
from typing import IO, List, Optional

REDACTED = "[REDACTED]"

_PATTERNS = [
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+"),
    # PEM private key blocks, also when JSON-escaped (\n inside the block).
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.DOTALL),
    # JSON Web Tokens such as the GitHub App JWT.
    re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]*"),
]

# Exact secret values loaded at run time (GitHub tokens, App private key, Kiro API key). They
# are masked even when they do not match a known token format.
_SECRETS: List[str] = []


def register_secret(value: Optional[str]) -> None:
    """Mask this exact value in every later log line."""
    if value and len(value) >= 8 and value not in _SECRETS:
        _SECRETS.append(value)


def clear_secrets() -> None:
    del _SECRETS[:]


def redact(text: str) -> str:
    for secret in _SECRETS:
        text = text.replace(secret, REDACTED)
    for pattern in _PATTERNS:
        text = pattern.sub(REDACTED, text)
    return text


class JsonLogger:
    """Writes one JSON object per line to stdout and, optionally, a file."""

    def __init__(self, component: str, path: Optional[str] = None, stream: Optional[IO[str]] = None):
        self.component = component
        self.path = path
        self.stream = stream if stream is not None else sys.stdout

    def log(self, level: str, event: str, **fields: object) -> None:
        record = {
            "ts": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "level": level,
            "component": self.component,
            "event": event,
        }
        record.update(fields)
        line = redact(json.dumps(record, default=str, sort_keys=False))
        self.stream.write(line + "\n")
        self.stream.flush()
        if self.path:
            with open(self.path, "a", encoding="utf-8") as handle:
                handle.write(line + "\n")

    def info(self, event: str, **fields: object) -> None:
        self.log("INFO", event, **fields)

    def warning(self, event: str, **fields: object) -> None:
        self.log("WARNING", event, **fields)

    def error(self, event: str, **fields: object) -> None:
        self.log("ERROR", event, **fields)
