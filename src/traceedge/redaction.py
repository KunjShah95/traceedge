from __future__ import annotations

import hashlib
import hmac
import re
import warnings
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

DEV_KEY = "dev-key"
MAX_DEPTH = 64


def fingerprint(value: str, key: str) -> str:
    digest = hmac.new(key.encode("utf-8"), value.encode("utf-8"), hashlib.sha256)
    return digest.hexdigest()[:16]


def redact_value(value: Any, key: str = DEV_KEY) -> Any:
    if not isinstance(value, str) or value.startswith("redacted:"):
        return value
    for kind, pattern in PATTERNS.items():
        if pattern.search(value):
            return f"redacted:{kind}:{fingerprint(value, key)}"
    return value


def _redact(payload: Any, key: str, depth: int) -> Any:
    if depth <= 0:
        return "redacted:max-depth"
    if isinstance(payload, dict):
        # Keys can carry secrets too; redact them with the values.
        return {
            redact_value(str(k), key): _redact(v, key, depth - 1)
            for k, v in payload.items()
        }
    if isinstance(payload, (list, tuple)):
        return [_redact(v, key, depth - 1) for v in payload]
    return redact_value(payload, key)


def redact_payload(payload: Any, key: str = DEV_KEY) -> Any:
    if key == DEV_KEY:
        warnings.warn(
            "redaction is using the public development key; pass a secret key "
            "before storing or sharing traces",
            RuntimeWarning,
            stacklevel=2,
        )
    return _redact(payload, key, MAX_DEPTH)
