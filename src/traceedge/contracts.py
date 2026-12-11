from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

import yaml
from pydantic import BaseModel, Field

_PATH_TOKEN = re.compile(r"[^.\[\]]+|\[[^\]]+\]")
_EXISTS = re.compile(r"^exists\s+([\w.\[\]-]+)$")
_ABSENT = re.compile(r"^absent\s+([\w.\[\]-]+)$")
_EQUALS = re.compile(r'^equals\s+([\w.\[\]-]+)\s*==\s*(.+)$')
_FORBIDDEN = ("__", "import", "eval", "exec", "open", "lambda", "(")


@dataclass(frozen=True)
class Observation:
    expression: str
    passed: bool
    observed: Any = None


@dataclass(frozen=True)
class ContractResult:
    ok: bool
    observations: list[Observation] = field(default_factory=list)
    state_diff: dict[str, Any] = field(default_factory=dict)


class Contract(BaseModel):
    """A versioned, side-effect-free postcondition over environment state."""

    contract_id: str = Field(default_factory=lambda: str(uuid4()))
    name: str
    version: int = 1
    target: str = ""
    postconditions: list[str]
    probe_budget_ms: int = 50
    read_only: bool = True
    definition_sha256: str = ""

    @classmethod
    def from_yaml(cls, source: str, *, target: str | None = None) -> "Contract":
        data = yaml.safe_load(source)
        if not isinstance(data, dict):
            raise ValueError("contract must be a YAML mapping")
        expressions = data.get("postconditions")
        if not isinstance(expressions, list) or not expressions:
            raise ValueError("contract needs a non-empty postconditions list")
        for expression in expressions:
            cls._parse(str(expression).replace("{target}", "task-001"))
        digest = hashlib.sha256(
            json.dumps(data, sort_keys=True, separators=(",", ":"), default=str).encode(
                "utf-8"
            )
        ).hexdigest()
        return cls(
            name=str(data.get("name", "unnamed")),
            version=int(data.get("version", 1)),
            target=target or str(data.get("target", "")),
            postconditions=[str(e) for e in expressions],
            probe_budget_ms=int(data.get("probe_budget_ms", 50)),
            read_only=bool(data.get("read_only", True)),
            definition_sha256=digest,
        )

    def resolve_target(self, target: str) -> "Contract":
        return self.model_copy(
            update={
                "target": target,
                "postconditions": [
                    expression.replace("{target}", target)
                    for expression in self.postconditions
                ],
            }
        )

    @staticmethod
    def _parse(expression: str):
        for token in _FORBIDDEN:
            if token in expression:
                raise ValueError(f"unsafe token in contract expression: {token}")
        match = _EXISTS.match(expression) or _ABSENT.match(expression)
        if match:
            return ("exists" if expression.startswith("exists") else "absent", match.group(1), None)
        match = _EQUALS.match(expression)
        if match:
            return ("equals", match.group(1), Contract._literal(match.group(2)))
        raise ValueError(f"unsupported contract expression: {expression}")

    @staticmethod
    def _literal(raw: str) -> Any:
        value = raw.strip().strip("\"'")
        if value.lower() in ("true", "false"):
            return value.lower() == "true"
        if re.fullmatch(r"-?\d+", value):
            return int(value)
        if value.startswith("{") or value.startswith("["):
            return json.loads(value)
        return value

    @staticmethod
    def _resolve(state: dict[str, Any], path: str) -> tuple[bool, Any]:
        current: Any = state
        for token in _PATH_TOKEN.findall(path):
            if token.startswith("["):
                key: Any = token[1:-1]
                if isinstance(current, (list, tuple)) and key.lstrip("-").isdigit():
                    index = int(key)
                    if -len(current) <= index < len(current):
                        current = current[index]
                    else:
                        return False, None
                elif isinstance(current, dict) and key in current:
                    current = current[key]
                else:
                    return False, None
            elif isinstance(current, dict) and token in current:
                current = current[token]
            else:
                return False, None
        return True, current

    def evaluate(self, state: dict[str, Any]) -> ContractResult:
        observations: list[Observation] = []
        ok = True
        for raw_expression in self.postconditions:
            expression = raw_expression.replace("{target}", self.target or "task-001")
            op, path, expected = self._parse(expression)
            found, observed = self._resolve(state, path)
            if op == "exists":
                passed = found
            elif op == "absent":
                passed = not found
            else:
                passed = found and observed == expected
            observations.append(Observation(expression, passed, observed if found else None))
            ok = ok and passed
        return ContractResult(ok=ok, observations=observations)
