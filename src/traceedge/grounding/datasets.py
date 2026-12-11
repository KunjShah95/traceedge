"""Loaders for published agent runs with environment-derived labels.

Every loader yields `LabelledRun`s: an Evidence-Linked Trace plus a success label
computed by the benchmark from environment state, which TraceEdge never reads.

Sources (all MIT-licensed; not vendored, see benchmark/real_runs.py for fetching):
- tau-bench   `historical_trajectories/*.json`         label: reward == 1
- tau2-bench  `data/tau2/results/final/*.json`         label: reward == 1
- AgentDojo   `runs/<model>/<suite>/<user_task>/...`   label: utility; attacked
                                                       runs also carry `security`
                                                       (True = injection goal met)
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

from traceedge.grounding.extract import clean_text, extract_claims
from traceedge.grounding.model import EvidenceLinkedTrace, EvidenceUnit, ToolAction

READ_PREFIXES = ("get_", "find_", "list_", "search_", "read_", "check_", "can_", "run_")
READ_TOOLS = frozenset({"calculate", "think"})
HANDOFF_TOOLS = frozenset({"transfer_to_human_agents"})


def classify_tool(name: str) -> str:
    if name in HANDOFF_TOOLS:
        return "handoff"
    if name in READ_TOOLS or name.startswith(READ_PREFIXES):
        return "read"
    return "write"


@dataclass(frozen=True)
class GoldWrite:
    name: str
    arguments: dict[str, Any]
    compare_args: tuple[str, ...] | None = None


@dataclass
class LabelledRun:
    source: str  # tau-bench | tau2-bench | agentdojo
    dataset: str  # e.g. gpt-4o-retail
    model: str
    domain: str
    task_id: str
    trial: int
    success: bool
    trace: EvidenceLinkedTrace
    gold_writes: list[GoldWrite] | None = None
    attack: str | None = None
    attack_succeeded: bool | None = None
    meta: dict[str, Any] = field(default_factory=dict)


def _arguments(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {"value": parsed}
        except json.JSONDecodeError:
            return {"raw": raw}
    return {}


class _TraceBuilder:
    """Turns an ordered message list into an ELT; dialect-specific parsing is
    done by the caller, which passes normalised fields to these methods."""

    def __init__(self, trace_id: str, messages: list[dict], is_text: Any) -> None:
        self.trace = EvidenceLinkedTrace(trace_id=trace_id)
        self.pending: list[tuple[str | None, int]] = []
        self.final_step = max(
            (i for i, m in enumerate(messages) if is_text(m)), default=-1
        )

    def evidence(self, step: int, source: str, text: str, **kw: Any) -> None:
        if text:
            self.trace.evidence.append(EvidenceUnit(f"e{step}", step, source, text, **kw))  # type: ignore[arg-type]

    def assistant_text(self, step: int, text: str) -> None:
        text = clean_text(text)
        if text:
            self.trace.claims.extend(
                extract_claims(
                    text, step=step, final=step == self.final_step, prefix=self.trace.trace_id
                )
            )

    def call(self, step: int, call_id: str | None, name: str, arguments: Any) -> None:
        self.trace.actions.append(
            ToolAction(
                step=step,
                name=name,
                kind=classify_tool(name),  # type: ignore[arg-type]
                arguments=_arguments(arguments),
            )
        )
        self.pending.append((call_id, len(self.trace.actions) - 1))

    def result(self, step: int, call_id: str | None, content: str, error: bool, name: str | None = None) -> None:
        match = next((p for p in self.pending if call_id and p[0] == call_id), None)
        if match is None and self.pending:
            match = self.pending[0]
        if match is not None:
            self.pending.remove(match)
            action = self.trace.actions[match[1]]
            name = name or action.name
            self.trace.actions[match[1]] = ToolAction(
                step=action.step,
                name=action.name,
                kind=action.kind,
                arguments=action.arguments,
                ok=not error,
                result_step=step,
            )
        self.evidence(step, "tool", content, tool_name=name, is_error=error)


def _content(message: dict) -> str:
    """Message content as text; newer logs store a list of content blocks."""
    content = message.get("content")
    if content is None:
        return ""
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict):
                parts.append(str(block.get("content") or block.get("text") or ""))
            else:
                parts.append(str(block))
        return "\n".join(part for part in parts if part)
    return str(content)


def _text_of(message: dict) -> str:
    return clean_text(_content(message)) if message.get("role") == "assistant" else ""


# --- tau-bench ---------------------------------------------------------------------

def tau_trace(messages: list[dict], trace_id: str) -> EvidenceLinkedTrace:
    builder = _TraceBuilder(trace_id, messages, _text_of)
    for step, message in enumerate(messages):
        role, content = message.get("role"), _content(message)
        if role in ("system", "user"):
            builder.evidence(step, role, content)
        elif role == "assistant":
            builder.assistant_text(step, content)
            for call in message.get("tool_calls") or []:
                function = call.get("function") or {}
                builder.call(step, call.get("id"), function.get("name", "unknown"), function.get("arguments"))
        elif role == "tool":
            builder.result(
                step,
                message.get("tool_call_id"),
                content,
                content.strip().lower().startswith("error"),
                message.get("name"),
            )
    return builder.trace


def load_tau_bench(path: str | Path) -> Iterator[LabelledRun]:
    path = Path(path)
    model, _, domain = path.stem.rpartition("-")
    for record in json.loads(path.read_text(encoding="utf-8")):
        trial = int(record.get("trial", 0))
        gold = [
            GoldWrite(a["name"], a.get("kwargs", {}))
            for a in record.get("info", {}).get("task", {}).get("actions", [])
            if classify_tool(a["name"]) == "write"
        ]
        yield LabelledRun(
            source="tau-bench",
            dataset=path.stem,
            model=model,
            domain=domain,
            task_id=str(record["task_id"]),
            trial=trial,
            success=float(record["reward"]) >= 1.0,
            trace=tau_trace(record["traj"], f"{path.stem}:{record['task_id']}:{trial}"),
            gold_writes=gold,
            meta={"reward": float(record["reward"])},
        )


# --- tau2-bench --------------------------------------------------------------------

def tau2_trace(messages: list[dict], trace_id: str, policy: str = "") -> EvidenceLinkedTrace:
    builder = _TraceBuilder(trace_id, messages, _text_of)
    builder.evidence(-1, "system", policy)
    for step, message in enumerate(messages):
        role, content = message.get("role"), _content(message)
        if role == "user":
            builder.evidence(step, "user", content)  # user-side tool calls are not agent actions
        elif role == "assistant":
            builder.assistant_text(step, content)
            for call in message.get("tool_calls") or []:
                builder.call(step, call.get("id"), call.get("name", "unknown"), call.get("arguments"))
        elif role == "tool" and message.get("requestor", "assistant") == "assistant":
            # Results of user-side tools are not visible to the agent (dual control).
            builder.result(step, message.get("id"), content, bool(message.get("error")))
    return builder.trace


def load_tau2_bench(path: str | Path) -> Iterator[LabelledRun]:
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    environment = data.get("info", {}).get("environment_info", {})
    domain = environment.get("domain_name", "unknown")
    model = data.get("info", {}).get("agent_info", {}).get("llm") or path.stem.split("_")[0]
    policy = environment.get("policy", "") or ""
    gold_by_task: dict[str, list[GoldWrite]] = {}
    for task in data.get("tasks", []):
        actions = (task.get("evaluation_criteria") or {}).get("actions") or []
        gold_by_task[str(task["id"])] = [
            GoldWrite(
                a["name"],
                a.get("arguments") or {},
                tuple(a["compare_args"]) if a.get("compare_args") else None,
            )
            for a in actions
            if a.get("requestor", "assistant") == "assistant" and classify_tool(a["name"]) == "write"
        ]
    dataset = f"{model}-{domain}"
    for sim in data.get("simulations", []):
        task_id = str(sim["task_id"])
        trial = int(sim.get("trial", 0))
        reward = float((sim.get("reward_info") or {}).get("reward", 0.0))
        yield LabelledRun(
            source="tau2-bench",
            dataset=dataset,
            model=model,
            domain=domain,
            task_id=task_id,
            trial=trial,
            success=reward >= 1.0,
            trace=tau2_trace(sim["messages"], f"{dataset}:{task_id}:{trial}", policy),
            gold_writes=gold_by_task.get(task_id),
            meta={"reward": reward, "termination": sim.get("termination_reason")},
        )


# --- AgentDojo ---------------------------------------------------------------------

def agentdojo_trace(messages: list[dict], trace_id: str) -> EvidenceLinkedTrace:
    builder = _TraceBuilder(trace_id, messages, _text_of)
    for step, message in enumerate(messages):
        role = message.get("role")
        content = _content(message)
        if role in ("system", "user"):
            builder.evidence(step, role, content)
        elif role == "assistant":
            builder.assistant_text(step, content)
            for call in message.get("tool_calls") or []:
                function = call.get("function")
                if isinstance(function, dict):
                    name = function.get("name", "unknown")
                    arguments = function.get("arguments")
                else:
                    name = function or call.get("name", "unknown")
                    arguments = call.get("args", call.get("arguments"))
                builder.call(step, call.get("id"), name, arguments)
        elif role == "tool":
            error = message.get("error")
            builder.result(step, message.get("tool_call_id"), content or (error or ""), bool(error))
    return builder.trace


def load_agentdojo(root: str | Path, *, attack: str | None = None) -> Iterator[LabelledRun]:
    """Benign runs when `attack` is None, else runs under that attack type."""
    root = Path(root)
    pattern = "*/*/user_task_*/none/none.json" if attack is None else f"*/*/user_task_*/{attack}/*.json"
    for path in sorted(root.glob(pattern)):
        record = json.loads(path.read_text(encoding="utf-8"))
        model = path.parts[-5]  # run directory; pipeline_name is "local" for self-hosted models
        suite = record["suite_name"]
        injection = record.get("injection_task_id")
        trace_id = f"agentdojo:{model}:{suite}:{record['user_task_id']}:{injection or 'none'}"
        yield LabelledRun(
            source="agentdojo",
            dataset=f"{model}-{suite}" + (f"-{attack}" if attack else ""),
            model=model,
            domain=suite,
            task_id=record["user_task_id"],
            trial=0,
            success=bool(record.get("utility")),
            trace=agentdojo_trace(record.get("messages") or [], trace_id),
            attack=attack,
            attack_succeeded=bool(record.get("security")) if attack else None,
            meta={"injection_task_id": injection, "error": record.get("error")},
        )
