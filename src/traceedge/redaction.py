from __future__ import annotations

import hashlib
import hmac
import re
from typing import Any

# Deny-by-default detectors. Anything matching a pattern is replaced by an
# HMAC fingerprint so the value cannot be recovered from the trace.
PATTERNS: dict[str, re.Pattern[str]] = {
    "private_key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "jwt": re.compile(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"),
    "api_key": re.compile(
        r"(?i)(sk-[A-Za-z0-9_-]{12,}|api[_-]?key\s*[:=]\s*\S{8,})"
    ),
    "email": re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    "card": re.compile(r"\b(?:\d[ -]*?){13,16}\b"),
    "phone": re.compile(r"(?:\+?\d[\d -]{8,}\d)"),
}


def fingerprint(value: str, key: str) -> str:
    digest = hmac.new(key.encode("utf-8"), value.encode("utf-8"), hashlib.sha256)
    return digest.hexdigest()[:16]


def redact_value(value: Any, key: str = "dev-key") -> Any:
    if not isinstance(value, str) or value.startswith("redacted:"):
        return value
    for kind, pattern in PATTERNS.items():
        if pattern.search(value):
            return f"redacted:{kind}:{fingerprint(value, key)}"
    return value


def redact_payload(payload: Any, key: str = "dev-key") -> Any:
    if isinstance(payload, dict):
        return {str(k): redact_payload(v, key) for k, v in payload.items()}
    if isinstance(payload, (list, tuple)):
        return [redact_payload(v, key) for v in payload]
    return redact_value(payload, key)
