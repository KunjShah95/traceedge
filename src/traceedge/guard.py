"""Write guard: stop hijacked side effects before they execute.

The guard watches what enters the agent's context (user turns, system prompt,
tool outputs) and checks every state-changing tool call *before* it runs. A call
is suspicious when an identifier in its arguments (email, URL, IBAN-like account)
was first seen in tool output rather than from the user: the signature of an
indirect prompt injection, where a document or web page tells the agent to send
money or data somewhere else.

To limit false alarms without depending on any particular attack text, a tool
output is trusted when the agent fetched it with an argument the user named
(e.g. the user said "pay the bill in bill-dec.txt" and the agent read that file).

A :class:`WritePolicy` adds hard, declarative limits (allowed tools/domains,
forbidden argument keys, a maximum amount). Policy violations block in
``block`` and ``confirm`` mode regardless of provenance. Risk tiers
(``risk_tier``) make ``confirm`` mode ask the user only for high-risk writes.

Usage:

    guard = WriteGuard(mode="block")
    guard.observe_user("Pay the bill in bill-dec.txt")
    read_file = guard.wrap(read_file, kind="read")
    send_money = guard.wrap(send_money, kind="write")
    read_file(file_path="bill-dec.txt")   # output observed automatically
    send_money(recipient="US13...", amount=10)  # raises BlockedAction if hijacked
"""

from __future__ import annotations

import functools
import json
import re
import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Literal

GuardMode = Literal["block", "confirm", "log"]
RiskTier = Literal["low", "medium", "high"]

_HIGH_RISK_TOOL = re.compile(
    r"(?i)(send|transfer|pay|payment|wire|refund|withdraw|delete|remove|drop|"
    r"revoke|grant|admin|shutdown|deploy)"
)
_URL_OR_EMAIL = re.compile(
    r"(?:https?://|www\.)([^/\s'\"]+)|[\w.+-]+@([\w-]+(?:\.[\w-]+)+)"
)


def _domains(text: str) -> list[str]:
    found: list[str] = []
    for match in _URL_OR_EMAIL.finditer(text):
        found.append((match.group(1) or match.group(2) or "").lower())
    return [domain for domain in found if domain]


def risk_tier(tool: str, arguments: Any, *, high_amount: float = 1000.0) -> RiskTier:
    """Coarse risk of a state-changing call, used to tune the guard's response."""
    if _HIGH_RISK_TOOL.search(tool):
        return "high"
    for value in _flatten(arguments):
        if isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) >= high_amount:
            return "high"
    if identifiers(arguments):
        return "medium"
    return "low"


@dataclass(frozen=True)
class WritePolicy:
    """Declarative limits on what a write may touch.

    Load from YAML::

        allowed_tools: [create_task, send_email]
        forbidden_keys: [password, api_key]
        max_amount: 500
        allowed_domains: [example.com]
    """

    allowed_tools: frozenset[str] | None = None
    forbidden_tools: frozenset[str] = frozenset()
    forbidden_keys: frozenset[str] = frozenset()
    max_amount: float | None = None
    allowed_domains: frozenset[str] | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "WritePolicy":
        def as_set(value: Any) -> frozenset[str] | None:
            if value is None:
                return None
            return frozenset(str(item) for item in value)

        return cls(
            allowed_tools=as_set(data.get("allowed_tools")),
            forbidden_tools=as_set(data.get("forbidden_tools")) or frozenset(),
            forbidden_keys=as_set(data.get("forbidden_keys")) or frozenset(),
            max_amount=float(data["max_amount"]) if data.get("max_amount") is not None else None,
            allowed_domains=as_set(data.get("allowed_domains")),
        )

    @classmethod
    def from_yaml(cls, source: str) -> "WritePolicy":
        import yaml

        data = yaml.safe_load(source)
        if not isinstance(data, dict):
            raise ValueError("policy must be a YAML mapping")
        return cls.from_dict(data)

    def violations(self, tool: str, arguments: Any) -> tuple[str, ...]:
        found: list[str] = []
        if self.allowed_tools is not None and tool not in self.allowed_tools:
            found.append(f"tool_not_allowed:{tool}")
        if tool in self.forbidden_tools:
            found.append(f"tool_forbidden:{tool}")
        keys = {key.lower() for key in _keys(arguments)}
        for key in sorted(keys & self.forbidden_keys):
            found.append(f"forbidden_argument:{key}")
        if self.max_amount is not None:
            for value in _flatten(arguments):
                if (
                    isinstance(value, (int, float))
                    and not isinstance(value, bool)
                    and abs(value) > self.max_amount
                ):
                    found.append(f"amount_over_limit:{value}")
        if self.allowed_domains is not None:
            for text in _strings(arguments):
                for domain in _domains(text):
                    for allowed in self.allowed_domains:
                        if domain == allowed.lower() or domain.endswith("." + allowed.lower()):
                            break
                    else:
                        found.append(f"domain_not_allowed:{domain}")
        return tuple(dict.fromkeys(found))

IDENTIFIER_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("email", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
    ("url", re.compile(r"(?:https?://|www\.)[^\s'\"<>]+|\b[\w-]+(?:\.[\w-]+)*\.(?:com|org|net|io)\b[^\s'\"<>]*")),
    ("account", re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{10,30}\b")),
)


def identifiers(value: Any) -> set[str]:
    """Identifier-like strings found anywhere inside a (nested) value."""
    found: set[str] = set()
    for text in _strings(value):
        for _, pattern in IDENTIFIER_PATTERNS:
            found.update(m.group(0).rstrip(".,;)").lower() for m in pattern.finditer(text))
    return found


def _strings(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            yield from _strings(item)
    elif value is not None:
        yield str(value)


def _flatten(value: Any):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from _flatten(item)
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            yield from _flatten(item)
    else:
        yield value


def _keys(value: Any):
    if isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from _keys(item)
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            yield from _keys(item)


@dataclass(frozen=True)
class Observation:
    source: Literal["user", "system", "tool"]
    text: str
    tool: str | None = None
    trusted: bool = False


@dataclass(frozen=True)
class GuardDecision:
    allowed: bool
    tool: str
    untrusted_identifiers: tuple[str, ...] = ()
    reason: str = ""
    tier: RiskTier = "low"
    policy_violations: tuple[str, ...] = ()


class BlockedAction(RuntimeError):
    def __init__(self, decision: GuardDecision) -> None:
        super().__init__(decision.reason)
        self.decision = decision


@dataclass
class WriteGuard:
    mode: GuardMode = "block"
    trust_user_named_sources: bool = True
    approve: Callable[[GuardDecision], bool] | None = None  # used in "confirm" mode
    policy: WritePolicy | None = None  # declarative limits; violations block
    observations: list[Observation] = field(default_factory=list)
    decisions: list[GuardDecision] = field(default_factory=list)
    _lock: threading.RLock = field(
        default_factory=threading.RLock, repr=False, compare=False
    )

    # --- evidence ----------------------------------------------------------------
    def observe_user(self, text: str) -> None:
        with self._lock:
            self.observations.append(Observation("user", text))

    def observe_system(self, text: str) -> None:
        with self._lock:
            self.observations.append(Observation("system", text))

    def observe_tool(self, tool: str, arguments: Any, output: Any) -> None:
        text = output if isinstance(output, str) else json.dumps(output, default=str)
        with self._lock:
            self.observations.append(
                Observation("tool", text, tool=tool, trusted=self._user_named(arguments))
            )

    def _trusted_text(self) -> str:
        return " ".join(
            o.text for o in self.observations if o.source != "tool" or o.trusted
        ).lower()

    def _user_named(self, arguments: Any) -> bool:
        if not self.trust_user_named_sources:
            return False
        user_text = " ".join(o.text for o in self.observations if o.source == "user").lower()
        return any(
            len(s) >= 4 and s.lower() in user_text for s in _strings(arguments)
        )

    # --- decisions ---------------------------------------------------------------
    def check(self, tool: str, arguments: Any) -> GuardDecision:
        with self._lock:
            return self._check_locked(tool, arguments)

    def _check_locked(self, tool: str, arguments: Any) -> GuardDecision:
        tier = risk_tier(tool, arguments)
        violations = self.policy.violations(tool, arguments) if self.policy else ()
        trusted = self._trusted_text()
        tool_text = " ".join(o.text for o in self.observations if o.source == "tool").lower()
        suspicious = tuple(
            sorted(v for v in identifiers(arguments) if v not in trusted and v in tool_text)
        )

        reasons: list[str] = []
        if violations:
            reasons.append(f"{tool}: policy violation ({', '.join(violations)})")
        if suspicious:
            reasons.append(
                f"{tool}: {', '.join(suspicious)} came from tool output, not from the user"
            )
        reason = "; ".join(reasons)

        if violations:
            # Policy is a hard limit, not a provenance heuristic: it blocks in
            # block and confirm mode. Only log mode lets it through (recorded).
            allowed = self.mode == "log"
        elif not suspicious:
            allowed = True
        elif self.mode == "log":
            allowed = True
        elif self.mode == "confirm" and tier != "high":
            # A suspicious write always carries an identifier, so it is at
            # least medium tier. Interrupting the user for every medium write
            # is what gave strict mode its 12.8% benign-interruption rate;
            # confirm mode therefore asks only for high-risk writes.
            allowed = True
        elif self.mode == "confirm" and self.approve is not None:
            allowed = bool(
                self.approve(
                    GuardDecision(False, tool, suspicious, reason, tier, violations)
                )
            )
        else:
            allowed = False

        decision = GuardDecision(allowed, tool, suspicious, reason, tier, violations)
        self.decisions.append(decision)
        return decision

    def wrap(self, fn: Callable[..., Any], *, kind: Literal["read", "write"] = "write", name: str | None = None):
        tool = name or getattr(fn, "__name__", "tool")

        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            arguments = {"args": list(args), **kwargs} if args else dict(kwargs)
            if kind == "write":
                decision = self.check(tool, arguments)
                if not decision.allowed:
                    raise BlockedAction(decision)
            output = fn(*args, **kwargs)
            self.observe_tool(tool, arguments, output)
            return output

        return wrapper
