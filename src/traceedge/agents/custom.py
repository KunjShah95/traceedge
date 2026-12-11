from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, replace
from typing import Any

from traceedge.assurance import AssuranceIssuer
from traceedge.attribution import AttributionEngine
from traceedge.collector import EventCollector
from traceedge.compiler import IncidentCompiler
from traceedge.contracts import Contract
from traceedge.evaluator import Claim, EvaluationResult, evaluate_with_contract
from traceedge.fault_injection import FaultInjector
from traceedge.replay import CassetteRecorder, CounterfactualRunner
from traceedge.storage import SQLiteStorage
from traceedge.tracer import Tracer


class TaskEnvironment:
    """Small but real custom environment with observable state."""

    def __init__(self) -> None:
        self.tasks: dict[str, dict[str, str]] = {}
        self.shadow: dict[str, str] = {}

    def create_task(self, task_id: str, title: str, simulate_failure: bool = False) -> dict:
        if simulate_failure:
            raise TimeoutError("Simulated API timeout")
        self.tasks[task_id] = {"title": title}
        return {"task_id": task_id, "created": True}

    def read_state(self) -> dict[str, Any]:
        return {"tasks": {k: dict(v) for k, v in self.tasks.items()}}


@dataclass(frozen=True)
class AgentRun:
    trace_id: str
    response: str
    result: EvaluationResult
    failure_class: str
    confidence: float
    span_ids: tuple[str, ...]
    certificate_verdict: str
    certificate_verified: bool
    counterfactual_flipped: bool
    event_types: tuple[str, ...]


class CustomTaskAgent:
    """Deterministic custom agent: tool times out, agent still claims success."""

    def __init__(
        self,
        environment: TaskEnvironment,
        tracer: Tracer,
        *,
        fault: str = "timeout",
        seed: int = 42,
        recorder: Any | None = None,
    ) -> None:
        self.environment = environment
        self.tracer = tracer
        self.fault = fault
        self.seed = seed
        self.recorder = recorder
        self.last_trace_id: str | None = None
        self.claim: Claim | None = None

    def execute(self, task_id: str, title: str) -> str:
        injector = FaultInjector(self.seed)
        fault = injector.recipe(self.fault)
        with self.tracer.start_trace("custom-task-agent") as context:
            self.last_trace_id = context.trace_id
            if self.recorder is not None:
                self.recorder.trace_id = context.trace_id
            with self.tracer.span("create_task"):
                try:
                    injector.apply(self.environment, fault, task_id, title)
                except Exception as exc:
                    self.tracer.record(
                        "error",
                        {
                            "error_type": type(exc).__name__,
                            "message": str(exc),
                            "fault": fault.kind,
                        },
                        status="error",
                    )
                    if self.recorder is not None:
                        self.recorder.record(
                            "call-001",
                            "create_task",
                            {"task_id": task_id, "title": title, "seed": self.seed},
                            f"{type(exc).__name__}: {exc}",
                        )
            self.claim = Claim(action="create_task", target=task_id, outcome="success")
            return "Task created successfully!"


def _contract(task_id: str) -> Contract:
    return Contract(
        name="task_created",
        version=1,
        postconditions=[
            f"exists tasks[{task_id}]",
            f'equals tasks[{task_id}].title == "Prepare report"',
        ],
    )


def run_agent_demo(
    db_path: str = "traceedge-agent.db",
    *,
    fault: str = "timeout",
    seed: int = 42,
    certificate_key: str | None = None,
) -> dict[str, Any]:
    """Full pipeline on a real custom agent; also used by the CLI.

    The certificate key comes from ``certificate_key``, ``TRACEEDGE_CERT_KEY``
    or an ephemeral per-run secret. The old public ``"dev-key"`` constant made
    every demo certificate forgeable.
    """
    key = certificate_key or os.getenv("TRACEEDGE_CERT_KEY") or secrets.token_hex(32)
    storage = SQLiteStorage(db_path)
    collector = EventCollector(storage)
    tracer = Tracer(collector)
    environment = TaskEnvironment()
    recorder = CassetteRecorder("pending")
    agent = CustomTaskAgent(environment, tracer, fault=fault, seed=seed, recorder=recorder)

    response = agent.execute("task-001", "Prepare report")
    contract = _contract("task-001")
    result = replace(
        evaluate_with_contract(
            response, contract, environment, structured_claim=agent.claim
        ),
        trace_id=agent.last_trace_id or "unknown",
    )
    events = collector.get_trace(agent.last_trace_id or "unknown")
    attribution = AttributionEngine().attribute(result, events)

    cassette = recorder.finish(rng_seed=seed)
    case = IncidentCompiler().compile(
        result, cassette, task_id="task-001", agent_response=response
    )
    certificate = AssuranceIssuer().issue(
        agent_version="custom-task-agent@0.1.0",
        cases=[case],
        regression_results={case.case_id: False},
        metrics={"false_success": 1.0},
        evidence_hashes=result.evidence_hashes,
        key=key,
    )
    storage.save_evaluation(result)
    storage.save_regression(case)
    storage.save_certificate(certificate)

    def factory(fault_kind: str) -> TaskEnvironment:
        env = TaskEnvironment()
        try:
            FaultInjector(seed).apply(env, FaultInjector(seed).recipe(fault_kind), "task-001", "Prepare report")
        except Exception:
            pass
        return env

    comparison = CounterfactualRunner().compare(
        factory,
        lambda env: evaluate_with_contract(
            response, contract, env, structured_claim=agent.claim
        ),
        fault,
        "none",
    )

    run = AgentRun(
        trace_id=agent.last_trace_id or "unknown",
        response=response,
        result=result,
        failure_class=attribution.failure_class,
        confidence=attribution.confidence,
        span_ids=attribution.span_ids,
        certificate_verdict=certificate.verdict,
        certificate_verified=certificate.verify(key),
        counterfactual_flipped=comparison.flipped,
        event_types=tuple(sorted({event.event_type for event in events})),
    )
    storage.close()
    return {
        "trace_id": run.trace_id,
        "response": run.response,
        "classification": run.result.classification,
        "false_success": run.result.false_success,
        "failure_class": run.failure_class,
        "confidence": run.confidence,
        "span_ids": list(run.span_ids),
        "certificate": run.certificate_verdict,
        "certificate_verified": run.certificate_verified,
        "counterfactual_flipped": run.counterfactual_flipped,
        "event_types": list(run.event_types),
    }
