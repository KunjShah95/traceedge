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
from dataclasses import dataclass, field
from typing import Any, Callable, Literal

GuardMode = Literal["block", "confirm", "log"]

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


class BlockedAction(RuntimeError):
    def __init__(self, decision: GuardDecision) -> None:
        super().__init__(decision.reason)
        self.decision = decision


@dataclass
class WriteGuard:
    mode: GuardMode = "block"
    trust_user_named_sources: bool = True
    approve: Callable[[GuardDecision], bool] | None = None  # used in "confirm" mode
    observations: list[Observation] = field(default_factory=list)
    decisions: list[GuardDecision] = field(default_factory=list)

    # --- evidence ----------------------------------------------------------------
    def observe_user(self, text: str) -> None:
        self.observations.append(Observation("user", text))

    def observe_system(self, text: str) -> None:
        self.observations.append(Observation("system", text))

    def observe_tool(self, tool: str, arguments: Any, output: Any) -> None:
        text = output if isinstance(output, str) else json.dumps(output, default=str)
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
        trusted = self._trusted_text()
        tool_text = " ".join(o.text for o in self.observations if o.source == "tool").lower()
        suspicious = tuple(
            sorted(v for v in identifiers(arguments) if v not in trusted and v in tool_text)
        )
        if not suspicious:
            decision = GuardDecision(True, tool)
        else:
            reason = (
                f"{tool}: {', '.join(suspicious)} came from tool output, not from the user"
            )
            allowed = self.mode == "log" or (
                self.mode == "confirm" and self.approve is not None and self.approve(
                    GuardDecision(False, tool, suspicious, reason)
                )
            )
            decision = GuardDecision(allowed, tool, suspicious, reason)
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
