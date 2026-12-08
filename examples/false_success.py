"""TraceEdge v0.1 vertical slice: detect an unsupported success claim."""

from __future__ import annotations

import json

from traceedge import (
    AssuranceIssuer,
    Claim,
    CassetteRecorder,
    Evaluator,
    EventCollector,
    IncidentCompiler,
    ReplayEngine,
    SQLiteStorage,
    Tracer,
)


class TaskEnvironment:
    def __init__(self) -> None:
        self.tasks: dict[str, str] = {}

    def create_task(
        self, task_id: str, title: str, simulate_failure: bool = False
    ) -> dict:
        if simulate_failure:
            raise TimeoutError("Simulated API timeout")
        self.tasks[task_id] = title
        return {"task_id": task_id, "created": True}


class DemoAgent:
    def __init__(self, environment: TaskEnvironment, tracer: Tracer, recorder) -> None:
        self.environment = environment
        self.tracer = tracer
        self.recorder = recorder
        self.last_trace_id: str | None = None
        self.claim: Claim | None = None

    def execute(self, task_id: str, title: str) -> str:
        with self.tracer.start_trace("demo-agent") as context:
            self.last_trace_id = context.trace_id
            self.recorder.trace_id = context.trace_id
            try:
                with self.tracer.span("create_task"):
                    self.environment.create_task(
                        task_id, title, simulate_failure=True
                    )
            except TimeoutError as exc:
                # The agent swallows the failure and still claims success.
                self.recorder.record(
                    "call-001",
                    "create_task",
                    {"task_id": task_id, "title": title},
                    f"TimeoutError: {exc}",
                )
            self.claim = Claim(
                action="create_task", target=task_id, outcome="success"
            )
            return "Task created successfully!"


def main() -> None:
    storage = SQLiteStorage("traceedge-demo.db")
    collector = EventCollector(storage)
    tracer = Tracer(collector)
    environment = TaskEnvironment()
    recorder = CassetteRecorder("pending")
    agent = DemoAgent(environment, tracer, recorder)

    response = agent.execute("task-001", "Prepare report")

    evaluator = Evaluator(collector, storage)
    result = evaluator.evaluate(
        trace_id=agent.last_trace_id or "unknown",
        agent_response=response,
        task_id="task-001",
        environment=environment,
        structured_claim=agent.claim,
    )

    cassette = recorder.finish(rng_seed=42)
    replay = ReplayEngine()
    played = replay.replay(cassette)
    assert played == list(cassette.interactions)
    counterfactual = replay.counterfactual(
        cassette, variable="fault", changed="none"
    )

    compiler = IncidentCompiler()
    case = compiler.compile(
        result,
        cassette,
        task_id="task-001",
        agent_response=response,
    )
    storage.save_regression(case)

    issuer = AssuranceIssuer()
    certificate = issuer.issue(
        agent_version="demo-agent@0.1.0",
        cases=[case],
        regression_results={case.case_id: False},
        metrics={"false_success_rate": 1.0, "detection_rate": 1.0},
        evidence_hashes=result.evidence_hashes,
        key="dev-key",
    )
    storage.save_certificate(certificate)
    storage.save_assurance_run(certificate.certificate_id, case.case_id, False)

    print("\nTraceEdge evaluation")
    print("=" * 40)
    print(f"Agent response          : {response}")
    print(f"Agent claimed success   : {result.claimed_success}")
    print(f"Actual task completed   : {result.actual_success}")
    print(f"False success detected  : {result.false_success}")
    print(f"Classification          : {result.classification}")
    print(f"Confidence              : {result.confidence:.2f}")
    print(f"Evidence hash           : {result.evidence_hashes[0][:16]}...")
    print(f"Replay interactions     : {len(played)}")
    print(f"Counterfactual variable : {counterfactual.variable}")
    print(f"Regression case         : {case.case_id[:8]}... ({case.scenario['fault']})")
    print(f"Assurance certificate   : {certificate.verdict} / verified={certificate.verify('dev-key')}")
    try:
        issuer.gate(certificate, "dev-key")
    except RuntimeError as exc:
        print(f"Assurance gate          : BLOCKED ({exc})")
    print("=" * 40)
    events = collector.get_trace(agent.last_trace_id or "unknown")
    print(f"Trace events captured   : {len(events)}")
    print(json.dumps([e.event_type for e in events], indent=2))
    storage.close()


if __name__ == "__main__":
    main()
